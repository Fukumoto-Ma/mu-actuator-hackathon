import sounddevice as sd
import numpy as np
import threading
import queue
from scipy.fft import rfft, rfftfreq


class MicActuator:
    def __init__(self, vibration_channels=4, mic_channels=2, samplerate=44100, vibration_device_id=None, mic_device_id=None, block_size=1024, params_queue=None, volume_queue=None):
        self.vibration_channels = vibration_channels
        self.mic_channels = mic_channels
        self.samplerate = samplerate
        self.buffer_size = block_size
        self.input_stream = None
        self.output_stream = None
        self.lock = threading.Lock()
        self.is_running = False
        self.is_paused = False
        self.vibration_device_id = vibration_device_id
        self.mic_device_id = mic_device_id

        self.audio_queue = queue.Queue()

        self.params_queue = params_queue
        self.volume_queue = volume_queue

        self.fft_size = self.buffer_size
        self.fft_freqs = rfftfreq(self.fft_size, 1 / self.samplerate)

        self.shared_vibration_params = {
            "mixer_low_l": 1.0, "mixer_low_r": 1.0,
            "mixer_high_l": 1.0, "mixer_high_r": 1.0,
            "mic_gain": 5.0, "sensitivity": 1.0, "threshold": 0.01,
            "low_freq_min": 10, "low_freq_max": 100,
            "high_freq_min": 100, "high_freq_max": 200,
            "low_actuator_hz": 70, "high_actuator_hz": 110
        }

    def _input_callback(self, indata, frames, time, status):
        """マイク入力ストリーム用のコールバック関数"""
        if self.is_running and not self.is_paused:
            self.audio_queue.put(indata.copy())

    def _output_callback(self, outdata, frames, time, status):
        """振動出力ストリーム用のコールバック関数"""
        if not self.is_running or self.is_paused:
            outdata.fill(0)
            return

        try:
            params = self.params_queue.get_nowait()
            self.shared_vibration_params.update(params)
        except queue.Empty:
            pass

        try:
            indata = self.audio_queue.get_nowait()
        except queue.Empty:
            outdata.fill(0)
            return

        if indata.ndim == 1:
            indata = np.stack([indata] * 2, axis=-1)

        left_channel = indata[:, 0]
        right_channel = indata[:, 1]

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
        high_vol_left = np.mean(np.abs(fft_l[high_index_min:high_index_max]))
        high_vol_right = np.mean(np.abs(fft_r[high_index_min:high_index_max]))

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

    def start_streaming(self):
        with self.lock:
            if not self.is_running:
                # 入力ストリームを開始
                self.input_stream = sd.InputStream(
                    samplerate=self.samplerate,
                    channels=self.mic_channels,
                    callback=self._input_callback,
                    blocksize=self.buffer_size,
                    device=self.mic_device_id
                )
                self.input_stream.start()

                # 出力ストリームを開始
                self.output_stream = sd.OutputStream(
                    samplerate=self.samplerate,
                    channels=self.vibration_channels,
                    callback=self._output_callback,
                    blocksize=self.buffer_size,
                    device=self.vibration_device_id
                )
                self.output_stream.start()

                print("マイク入力によるストリーミング開始")
                self.is_running = True

    def stop(self):
        with self.lock:
            if self.is_running:
                if self.input_stream and self.input_stream.active:
                    self.input_stream.stop()
                    self.input_stream.close()
                if self.output_stream and self.output_stream.active:
                    self.output_stream.stop()
                    self.output_stream.close()
                self.input_stream = None
                self.output_stream = None
                print("マイク入力ストリーミング停止")
                self.is_running = False
                self.is_paused = False
                while not self.audio_queue.empty():
                    self.audio_queue.get()

    def pause_streaming(self):
        with self.lock:
            if self.is_running:
                print("ストリーミング一時停止")
                self.is_paused = True
                if self.input_stream:
                    self.input_stream.stop()
                if self.output_stream:
                    self.output_stream.stop()

    def resume_streaming(self):
        with self.lock:
            if self.is_paused:
                print("ストリーミング再開")
                self.is_paused = False
                if self.input_stream:
                    self.input_stream.start()
                if self.output_stream:
                    self.output_stream.start()

    def get_is_running(self):
        with self.lock:
            return self.is_running and not self.is_paused
