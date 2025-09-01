import sounddevice as sd
import numpy as np
import threading
import soundfile as sf
import queue
from scipy.fft import rfft, rfftfreq


class DualVibrationActuator:
    def __init__(self, channels=4, samplerate=44100, device_id=None, block_size=1024, params_queue=None, volume_queue=None, loop=False):
        self.channels = channels
        self.samplerate = samplerate
        self.buffer_size = block_size
        self.stream = None
        self.lock = threading.Lock()
        self.is_running = False
        self.is_paused = False
        self.stream_thread = None
        self.device_id = device_id
        self.audio_file_path = None
        self.audio_file = None
        self.file_lock = threading.Lock()
        self.current_frame = 0
        self.loop = loop

        self.params_queue = params_queue
        self.volume_queue = volume_queue

        self.fft_size = self.buffer_size
        self.fft_freqs = rfftfreq(self.fft_size, 1 / self.samplerate)

        self.shared_vibration_params = {
            "mixer_low_l": 1.0,
            "mixer_low_r": 1.0,
            "mixer_high_l": 1.0,
            "mixer_high_r": 1.0,
            "mic_gain": 5.0,
            "sensitivity": 1.0,
            "threshold": 0.01,
            "low_freq_min": 10,
            "low_freq_max": 100,
            "high_freq_min": 100,
            "high_freq_max": 200,
            "low_actuator_hz": 70,
            "high_actuator_hz": 110,
            "loop": False
        }

    def set_audio_file(self, file_path):
        with self.file_lock:
            self.audio_file_path = file_path
            if self.audio_file:
                self.audio_file.close()
            try:
                self.audio_file = sf.SoundFile(file_path)
            except Exception as e:
                print(f"Error loading audio file: {e}")
                self.audio_file = None
            self.current_frame = 0

    def seek(self, frame_position):
        with self.file_lock:
            if self.audio_file:
                self.audio_file.seek(frame_position)
            self.current_frame = frame_position

    def _callback(self, outdata, frames, time, status):
        if self.is_running and not self.is_paused and self.audio_file:
            try:
                params = self.params_queue.get_nowait()
                self.shared_vibration_params.update(params)
                self.loop = self.shared_vibration_params.get("loop", False)
            except queue.Empty:
                pass

            data = self.audio_file.read(frames, dtype='float32')

            if len(data) < frames:
                if self.loop:
                    self.seek(0)
                    data = self.audio_file.read(frames, dtype='float32')
                else:
                    if len(data) > 0:
                        outdata[:len(data)] = np.zeros(
                            (len(data), self.channels))
                        outdata[len(data):] = np.zeros(
                            (frames - len(data), self.channels))
                    else:
                        outdata.fill(0)

                    self.is_running = False
                    self.audio_file.seek(0)
                    return

            self.current_frame = self.audio_file.tell()

            if data.ndim == 1:
                data = np.stack([data] * 2, axis=-1)

            left_channel = data[:, 0]
            right_channel = data[:, 1]

            # FFTによる周波数解析
            fft_l = rfft(left_channel * np.hanning(frames))
            fft_r = rfft(right_channel * np.hanning(frames))

            low_freq_min = self.shared_vibration_params["low_freq_min"]
            low_freq_max = self.shared_vibration_params["low_freq_max"]
            high_freq_min = self.shared_vibration_params["high_freq_min"]
            high_freq_max = self.shared_vibration_params["high_freq_max"]

            low_index_min = np.where(self.fft_freqs >= low_freq_min)[0][0]
            low_index_max = np.where(self.fft_freqs >= low_freq_max)[0][0]
            high_index_min = np.where(self.fft_freqs >= high_freq_min)[0][0]
            high_index_max = np.where(self.fft_freqs >= high_freq_max)[0][0]

            low_vol_left = np.mean(np.abs(fft_l[low_index_min:low_index_max]))
            low_vol_right = np.mean(np.abs(fft_r[low_index_min:low_index_max]))
            high_vol_left = np.mean(
                np.abs(fft_l[high_index_min:high_index_max]))
            high_vol_right = np.mean(
                np.abs(fft_r[high_index_min:high_index_max]))

            mic_gain = self.shared_vibration_params["mic_gain"]
            sensitivity = self.shared_vibration_params["sensitivity"]
            threshold = self.shared_vibration_params["threshold"]

            low_vol_left = max(
                0, (low_vol_left * mic_gain * sensitivity) - threshold)
            low_vol_right = max(
                0, (low_vol_right * mic_gain * sensitivity) - threshold)
            high_vol_left = max(
                0, (high_vol_left * mic_gain * sensitivity) - threshold)
            high_vol_right = max(
                0, (high_vol_right * mic_gain * sensitivity) - threshold)

            try:
                volumes = {
                    "low_vol_left": low_vol_left,
                    "low_vol_right": low_vol_right,
                    "high_vol_left": high_vol_left,
                    "high_vol_right": high_vol_right
                }
                self.volume_queue.put_nowait(volumes)
            except queue.Full:
                pass

            output_left_low = np.sin(2 * np.pi * self.shared_vibration_params["low_actuator_hz"] * np.arange(
                frames) / self.samplerate) * low_vol_left * self.shared_vibration_params["mixer_low_l"]
            output_right_low = np.sin(2 * np.pi * self.shared_vibration_params["low_actuator_hz"] * np.arange(
                frames) / self.samplerate) * low_vol_right * self.shared_vibration_params["mixer_low_r"]
            output_left_high = np.sin(2 * np.pi * self.shared_vibration_params["high_actuator_hz"] * np.arange(
                frames) / self.samplerate) * high_vol_left * self.shared_vibration_params["mixer_high_l"]
            output_right_high = np.sin(2 * np.pi * self.shared_vibration_params["high_actuator_hz"] * np.arange(
                frames) / self.samplerate) * high_vol_right * self.shared_vibration_params["mixer_high_r"]

            vibration_output = np.stack([
                output_left_low, output_right_low,
                output_left_high, output_right_high
            ], axis=1)

            outdata[:] = vibration_output.astype(np.float32)
        else:
            outdata.fill(0)
            if not self.is_paused:
                self.is_running = False

    def start_streaming(self):
        with self.lock:
            if self.stream is None or not self.stream.active:
                if not self.audio_file:
                    print("オーディオファイルが設定されていません。")
                    return
                self.stream = sd.OutputStream(
                    samplerate=self.samplerate,
                    channels=self.channels,
                    callback=self._callback,
                    blocksize=self.buffer_size,
                    device=self.device_id
                )
                self.stream.start()
                print("4ch統合音声ストリーミング開始")
                self.is_running = True

    def stop(self):
        with self.lock:
            if self.stream and self.stream.active:
                self.stream.stop()
                self.stream.close()
                self.stream = None
                print("4ch統合音声ストリーミング停止")
                self.is_running = False
                self.is_paused = False
                self.current_frame = 0
            if self.audio_file:
                self.audio_file.close()
                self.audio_file = None
                self.audio_file_path = None

    def pause_streaming(self):
        with self.lock:
            if self.is_running:
                print("ストリーミング一時停止")
                self.is_paused = True
                self.stream.stop()

    def resume_streaming(self):
        with self.lock:
            if self.is_paused:
                print("ストリーミング再開")
                self.is_paused = False
                if self.stream:
                    self.stream.close()
                self.stream = sd.OutputStream(
                    samplerate=self.samplerate,
                    channels=self.channels,
                    callback=self._callback,
                    blocksize=self.buffer_size,
                    device=self.device_id
                )
                self.stream.start()
                self.is_running = True

    def get_is_running(self):
        with self.lock:
            return self.is_running and not self.is_paused
