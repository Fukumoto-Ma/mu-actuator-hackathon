import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import threading
import time
import sounddevice as sd
import soundfile as sf
import numpy as np
import queue
import os
import shutil

# actuatorディレクトリから各モジュールをインポート
from actuator.file_actuator import FileActuator
from actuator.mic_actuator import MicActuator

try:
    from pydub import AudioSegment
except ImportError as e:
    messagebox.showerror(
        "ライブラリ不足", f"pydubライブラリのインポートに失敗しました。\n詳細: {e}\n`pip install pydub` と `pip install ffmpeg` を実行してください。")
    print(
        f"pydubライブラリのインポートに失敗しました。\n詳細: {e}\n`pip install pydub` と `pip install ffmpeg` を実行してください。")
    exit()


class VibrationApp:
    def __init__(self, master):
        self.master = master
        master.title("リアルタイム振動制御アプリ")
        master.protocol("WM_DELETE_WINDOW", self.on_closing)

        self.input_devices_map = {}
        self.output_devices_map = {}

        self.params_lock = threading.Lock()
        self.shared_vibration_params = {
            "low_vol_left": 0.0,
            "low_vol_right": 0.0,
            "high_vol_left": 0.0,
            "high_vol_right": 0.0,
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
        }

        self.vibration_options = {
            "NONE": "NONE",
            "Low L": "low_vol_left",
            "Low R": "low_vol_right",
            "High L": "high_vol_left",
            "High R": "high_vol_right",
        }

        self.output_mapping_vars = {}
        self.low_l_vol_var = tk.DoubleVar(value=0.0)
        self.low_r_vol_var = tk.DoubleVar(value=0.0)
        self.high_l_vol_var = tk.DoubleVar(value=0.0)
        self.high_r_vol_var = tk.DoubleVar(value=0.0)
        self.vol_vars = {
            "Low L": self.low_l_vol_var,
            "Low R": self.low_r_vol_var,
            "High L": self.high_l_vol_var,
            "High R": self.high_r_vol_var,
        }

        # スライダーとラベルの初期化
        self.low_freq_min_label = None
        self.low_freq_max_label = None
        self.high_freq_min_label = None
        self.high_freq_max_label = None
        self.low_actuator_hz_label = None
        self.high_actuator_hz_label = None
        self.time_label = None
        self.seek_slider = None
        self.file_path_var = None

        # ここから追加：ミキサースライダーの初期化
        self.low_l_slider = None
        self.low_r_slider = None
        self.high_l_slider = None
        self.high_r_slider = None
        # ここまで追加

        self.is_playing = False
        self.is_paused = False
        self.total_frames = 0
        self.current_frame = 0
        self.file_duration = 0
        self.seek_position = None
        self.seek_lock = threading.Lock()
        self.is_seeking = False

        self.loop_var = tk.BooleanVar(value=False)
        self.seek_entry_var = tk.StringVar(value="0")
        self.pc_volume_var = tk.DoubleVar(value=1.0)
        self.pc_volume_entry_var = tk.StringVar(value="1.0")
        self.mic_gain_entry_var = tk.StringVar(value="5.0")
        self.sensitivity_entry_var = tk.StringVar(value="1.0")
        self.threshold_entry_var = tk.StringVar(value="0.01")
        self.low_l_mixer_entry_var = tk.StringVar(value="1.0")
        self.low_r_mixer_entry_var = tk.StringVar(value="1.0")
        self.high_l_mixer_entry_var = tk.StringVar(value="1.0")
        self.high_r_mixer_entry_var = tk.StringVar(value="1.0")
        self.low_freq_min_entry_var = tk.StringVar(value="10")
        self.low_freq_max_entry_var = tk.StringVar(value="100")
        self.high_freq_min_entry_var = tk.StringVar(value="100")
        self.high_freq_max_entry_var = tk.StringVar(value="200")
        self.low_actuator_hz_entry_var = tk.StringVar(value="70")
        self.high_actuator_hz_entry_var = tk.StringVar(value="110")

        self.create_widgets()
        self.actuator = None
        self.pc_output_stream = None
        self.vibration_file = None
        self.pc_audio_file = None
        self.audio_thread = None
        self.dual_output_thread = None
        self.stop_event = threading.Event()
        self.samplerate = 44100
        self.block_size = 1024
        self.audio_file_path = None
        self.temp_wav_path = None
        self.audio_data_in_memory = None
        self.is_mp3 = False
        self.update_ui_timer = None

        self.params_queue = queue.Queue()
        self.volume_queue = queue.Queue()

    def get_devices(self):
        try:
            raw_devices = sd.query_devices()

            self.input_devices_map = {
                f"{d['name']} ({d['hostapi']})": d for d in raw_devices if d['max_input_channels'] > 0
            }
            self.output_devices_map = {
                f"{d['name']} ({d['hostapi']})": d for d in raw_devices if d['max_output_channels'] > 0
            }

            input_device_names = list(self.input_devices_map.keys())
            output_device_names = list(self.output_devices_map.keys())

            if input_device_names:
                self.mic_device_combobox['values'] = input_device_names
                self.mic_device_combobox.set(input_device_names[0])

            if output_device_names:
                self.pc_output_device_combobox['values'] = output_device_names
                self.pc_output_device_combobox.set(output_device_names[0])

                vibration_devices = {
                    name: d for name, d in self.output_devices_map.items() if d['max_output_channels'] >= 4
                }
                vibration_device_names = list(vibration_devices.keys())

                if vibration_device_names:
                    self.vibration_device_combobox['values'] = vibration_device_names
                    self.vibration_device_combobox.set(
                        vibration_device_names[0])
                else:
                    self.vibration_device_combobox.set(
                        "--- 振動デバイスが見つかりません ---")
                    messagebox.showerror(
                        "エラー", "4チャンネル出力に対応した振動デバイスが見つかりませんでした。")
        except Exception as e:
            messagebox.showerror("デバイスエラー", f"デバイス情報の取得に失敗しました。\n詳細: {e}")

    def create_widgets(self):
        self.mainframe = ttk.Frame(self.master, padding="10")
        self.mainframe.pack(fill=tk.BOTH, expand=True)

        # デバイス選択フレーム
        device_frame = ttk.LabelFrame(
            self.mainframe, text="デバイス選択", padding="10")
        device_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(device_frame, text="マイクデバイス:").grid(
            row=0, column=0, sticky=tk.W, padx=(0, 5))
        self.mic_device_combobox = ttk.Combobox(
            device_frame, state="readonly", width=40)
        self.mic_device_combobox.grid(
            row=0, column=1, columnspan=3, sticky=(tk.W, tk.E))

        ttk.Label(device_frame, text="PC出力デバイス:").grid(
            row=1, column=0, sticky=tk.W, padx=(0, 5), pady=(5, 0))
        self.pc_output_device_combobox = ttk.Combobox(
            device_frame, state="readonly", width=40)
        self.pc_output_device_combobox.grid(
            row=1, column=1, columnspan=3, sticky=(tk.W, tk.E), pady=(5, 0))

        ttk.Label(device_frame, text="PC出力音量:").grid(
            row=2, column=0, sticky=tk.W, padx=(0, 5), pady=(5, 0))
        self.pc_volume_slider = ttk.Scale(
            device_frame, from_=0.0, to=2.0, orient=tk.HORIZONTAL, variable=self.pc_volume_var)
        self.pc_volume_slider.grid(
            row=2, column=1, sticky=(tk.W, tk.E), pady=(5, 0))
        ttk.Entry(device_frame, textvariable=self.pc_volume_entry_var,
                  width=5).grid(row=2, column=2, padx=(5, 0))
        ttk.Button(device_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.pc_volume_slider, self.pc_volume_entry_var)).grid(row=2, column=3, padx=(5, 0))

        ttk.Label(device_frame, text="振動出力デバイス:").grid(
            row=3, column=0, sticky=tk.W, padx=(0, 5), pady=(5, 0))
        self.vibration_device_combobox = ttk.Combobox(
            device_frame, state="readonly", width=40)
        self.vibration_device_combobox.grid(
            row=3, column=1, columnspan=3, sticky=(tk.W, tk.E), pady=(5, 0))

        self.get_devices()
        device_frame.grid_columnconfigure(1, weight=1)

        # 入力ソース選択フレーム
        source_frame = ttk.LabelFrame(
            self.mainframe, text="入力ソース選択", padding="10")
        source_frame.pack(fill=tk.X, pady=(0, 10))
        self.input_source_var = tk.StringVar(value="mic")

        # マイク入力のセクション
        mic_frame = ttk.LabelFrame(source_frame, text="マイク入力", padding="10")
        mic_frame.pack(fill=tk.X, pady=(0, 5))
        ttk.Radiobutton(mic_frame, text="マイク入力を使用",
                        variable=self.input_source_var, value="mic").pack(anchor=tk.W)
        mic_button_frame = ttk.Frame(mic_frame)
        mic_button_frame.pack(fill=tk.X, pady=(5, 0))
        self.mic_play_pause_button = tk.Button(
            mic_button_frame, text="マイク再生", command=self.toggle_play_pause)
        self.mic_play_pause_button.pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 5))
        self.mic_stop_button = tk.Button(
            mic_button_frame, text="停止", command=self.stop_vibration, state=tk.DISABLED)
        self.mic_stop_button.pack(side=tk.LEFT, expand=True, fill=tk.X)

        # 音声ファイルのセクション
        file_frame = ttk.LabelFrame(source_frame, text="音声ファイル", padding="10")
        file_frame.pack(fill=tk.X, pady=(5, 0))
        ttk.Radiobutton(file_frame, text="音声ファイルを使用",
                        variable=self.input_source_var, value="file").pack(anchor=tk.W)
        self.file_path_var = tk.StringVar(value="ファイルが選択されていません")
        ttk.Entry(file_frame, textvariable=self.file_path_var, state="readonly",
                  width=50).pack(pady=(5, 0), side=tk.LEFT, expand=True, fill=tk.X)
        ttk.Button(file_frame, text="選択",
                   command=self.select_audio_file).pack(pady=(5, 0), side=tk.RIGHT)

        self.seek_slider = ttk.Scale(
            file_frame, from_=0, to=100, orient=tk.HORIZONTAL, command=self.on_seek_slider_move)
        self.seek_slider.pack(fill=tk.X, pady=(5, 0))
        self.seek_slider.set(0)
        self.seek_slider.config(state=tk.DISABLED)
        self.time_label = ttk.Label(file_frame, text="00:00 / 00:00")
        self.time_label.pack(fill=tk.X, pady=(0, 5))

        seek_input_frame = ttk.Frame(file_frame)
        seek_input_frame.pack(fill=tk.X, pady=(5, 0))
        ttk.Label(seek_input_frame, text="シーク (秒):").pack(side=tk.LEFT)
        ttk.Entry(seek_input_frame, textvariable=self.seek_entry_var,
                  width=10).pack(side=tk.LEFT)
        ttk.Button(seek_input_frame, text="シーク", command=self.seek_by_text_input).pack(
            side=tk.LEFT, padx=(5, 0))

        file_button_frame = ttk.Frame(file_frame)
        file_button_frame.pack(fill=tk.X, pady=(5, 0))
        self.file_play_pause_button = tk.Button(
            file_button_frame, text="ファイル再生", command=self.toggle_file_play_pause)
        self.file_play_pause_button.pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 5))
        self.file_stop_button = tk.Button(
            file_button_frame, text="停止", command=self.stop_vibration, state=tk.DISABLED)
        self.file_stop_button.pack(side=tk.LEFT, expand=True, fill=tk.X)

        self.loop_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(file_frame, text="リピート再生", variable=self.loop_var).pack(
            anchor=tk.W, pady=(5, 0))

        # ゲイン調整フレーム
        gain_frame = ttk.LabelFrame(self.mainframe, text="ゲイン調整", padding="10")
        gain_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(gain_frame, text="増幅率:").grid(row=0, column=0, sticky=tk.W)
        self.mic_gain_slider = ttk.Scale(
            gain_frame, from_=0.0, to=20.0, orient=tk.HORIZONTAL, command=self.update_gain)
        self.mic_gain_slider.set(self.shared_vibration_params["mic_gain"])
        self.mic_gain_slider.grid(row=0, column=1, sticky=(tk.W, tk.E))
        ttk.Entry(gain_frame, textvariable=self.mic_gain_entry_var,
                  width=5).grid(row=0, column=2, padx=(5, 0))
        ttk.Button(gain_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.mic_gain_slider, self.mic_gain_entry_var)).grid(row=0, column=3, padx=(5, 0))

        ttk.Label(gain_frame, text="感度:").grid(
            row=1, column=0, sticky=tk.W, pady=(5, 0))
        self.sensitivity_slider = ttk.Scale(
            gain_frame, from_=0.1, to=10.0, orient=tk.HORIZONTAL, command=self.update_sensitivity)
        self.sensitivity_slider.set(
            self.shared_vibration_params["sensitivity"])
        self.sensitivity_slider.grid(
            row=1, column=1, sticky=(tk.W, tk.E), pady=(5, 0))
        ttk.Entry(gain_frame, textvariable=self.sensitivity_entry_var,
                  width=5).grid(row=1, column=2, padx=(5, 0))
        ttk.Button(gain_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.sensitivity_slider, self.sensitivity_entry_var)).grid(row=1, column=3, padx=(5, 0))

        ttk.Label(gain_frame, text="しきい値:").grid(
            row=2, column=0, sticky=tk.W, pady=(5, 0))
        self.threshold_slider = ttk.Scale(
            gain_frame, from_=0.0, to=0.1, orient=tk.HORIZONTAL, command=self.update_threshold)
        self.threshold_slider.set(self.shared_vibration_params["threshold"])
        self.threshold_slider.grid(
            row=2, column=1, sticky=(tk.W, tk.E), pady=(5, 0))
        ttk.Entry(gain_frame, textvariable=self.threshold_entry_var,
                  width=5).grid(row=2, column=2, padx=(5, 0))
        ttk.Button(gain_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.threshold_slider, self.threshold_entry_var)).grid(row=2, column=3, padx=(5, 0))

        gain_frame.grid_columnconfigure(1, weight=1)

        # 音量ミキサーフレーム
        mixer_frame = ttk.LabelFrame(
            self.mainframe, text="音量ミキサー", padding="10")
        mixer_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(mixer_frame, text="Low L").grid(row=0, column=0)
        self.low_l_slider = ttk.Scale(
            mixer_frame, from_=0.0, to=1.0, orient=tk.HORIZONTAL)
        self.low_l_slider.set(1.0)
        self.low_l_slider.grid(
            row=0, column=1, sticky=(tk.W, tk.E), padx=(5, 0))
        ttk.Entry(mixer_frame, textvariable=self.low_l_mixer_entry_var,
                  width=5).grid(row=0, column=2, padx=(5, 0))
        ttk.Button(mixer_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.low_l_slider, self.low_l_mixer_entry_var)).grid(row=0, column=3, padx=(5, 0))

        ttk.Label(mixer_frame, text="Low R").grid(row=1, column=0)
        self.low_r_slider = ttk.Scale(
            mixer_frame, from_=0.0, to=1.0, orient=tk.HORIZONTAL)
        self.low_r_slider.set(1.0)
        self.low_r_slider.grid(
            row=1, column=1, sticky=(tk.W, tk.E), padx=(5, 0))
        ttk.Entry(mixer_frame, textvariable=self.low_r_mixer_entry_var,
                  width=5).grid(row=1, column=2, padx=(5, 0))
        ttk.Button(mixer_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.low_r_slider, self.low_r_mixer_entry_var)).grid(row=1, column=3, padx=(5, 0))

        ttk.Label(mixer_frame, text="High L").grid(row=2, column=0)
        self.high_l_slider = ttk.Scale(
            mixer_frame, from_=0.0, to=1.0, orient=tk.HORIZONTAL)
        self.high_l_slider.set(1.0)
        self.high_l_slider.grid(
            row=2, column=1, sticky=(tk.W, tk.E), padx=(5, 0))
        ttk.Entry(mixer_frame, textvariable=self.high_l_mixer_entry_var,
                  width=5).grid(row=2, column=2, padx=(5, 0))
        ttk.Button(mixer_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.high_l_slider, self.high_l_mixer_entry_var)).grid(row=2, column=3, padx=(5, 0))

        ttk.Label(mixer_frame, text="High R").grid(row=3, column=0)
        self.high_r_slider = ttk.Scale(
            mixer_frame, from_=0.0, to=1.0, orient=tk.HORIZONTAL)
        self.high_r_slider.set(1.0)
        self.high_r_slider.grid(
            row=3, column=1, sticky=(tk.W, tk.E), padx=(5, 0))
        ttk.Entry(mixer_frame, textvariable=self.high_r_mixer_entry_var,
                  width=5).grid(row=3, column=2, padx=(5, 0))
        ttk.Button(mixer_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.high_r_slider, self.high_r_mixer_entry_var)).grid(row=3, column=3, padx=(5, 0))

        # すべてのスライダーが作成された後で、commandをバインドする
        self.low_l_slider.config(command=self.update_mixer)
        self.low_r_slider.config(command=self.update_mixer)
        self.high_l_slider.config(command=self.update_mixer)
        self.high_r_slider.config(command=self.update_mixer)

        mixer_frame.grid_columnconfigure(1, weight=1)

        # 周波数設定フレーム
        freq_frame = ttk.LabelFrame(self.mainframe, text="周波数設定", padding="10")
        freq_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(freq_frame, text="低音（解析）範囲:").grid(
            row=0, column=0, sticky=tk.W, pady=2)
        self.low_freq_min_slider = ttk.Scale(
            freq_frame, from_=0, to=200, orient=tk.HORIZONTAL, command=self.update_freq_low_min)
        self.low_freq_min_slider.set(
            self.shared_vibration_params["low_freq_min"])
        self.low_freq_min_slider.grid(
            row=0, column=1, sticky=(tk.W, tk.E), padx=(5, 0))
        self.low_freq_min_label = ttk.Label(
            freq_frame, text=f'{int(self.shared_vibration_params["low_freq_min"])} Hz')
        self.low_freq_min_label.grid(row=0, column=2, sticky=tk.W)
        ttk.Entry(freq_frame, textvariable=self.low_freq_min_entry_var,
                  width=5).grid(row=0, column=3, padx=(5, 0))
        ttk.Button(freq_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.low_freq_min_slider, self.low_freq_min_entry_var, is_int=True)).grid(row=0, column=4, padx=(5, 0))

        self.low_freq_max_slider = ttk.Scale(
            freq_frame, from_=0, to=200, orient=tk.HORIZONTAL, command=self.update_freq_low_max)
        self.low_freq_max_slider.set(
            self.shared_vibration_params["low_freq_max"])
        self.low_freq_max_slider.grid(
            row=1, column=1, sticky=(tk.W, tk.E), padx=(5, 0))
        self.low_freq_max_label = ttk.Label(
            freq_frame, text=f'{int(self.shared_vibration_params["low_freq_max"])} Hz')
        self.low_freq_max_label.grid(row=1, column=2, sticky=tk.W)
        ttk.Entry(freq_frame, textvariable=self.low_freq_max_entry_var,
                  width=5).grid(row=1, column=3, padx=(5, 0))
        ttk.Button(freq_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.low_freq_max_slider, self.low_freq_max_entry_var, is_int=True)).grid(row=1, column=4, padx=(5, 0))

        ttk.Label(freq_frame, text="高音（解析）範囲:").grid(
            row=2, column=0, sticky=tk.W, pady=2)
        self.high_freq_min_slider = ttk.Scale(
            freq_frame, from_=0, to=300, orient=tk.HORIZONTAL, command=self.update_freq_high_min)
        self.high_freq_min_slider.set(
            self.shared_vibration_params["high_freq_min"])
        self.high_freq_min_slider.grid(
            row=2, column=1, sticky=(tk.W, tk.E), padx=(5, 0))
        self.high_freq_min_label = ttk.Label(
            freq_frame, text=f'{int(self.shared_vibration_params["high_freq_min"])} Hz')
        self.high_freq_min_label.grid(row=2, column=2, sticky=tk.W)
        ttk.Entry(freq_frame, textvariable=self.high_freq_min_entry_var,
                  width=5).grid(row=2, column=3, padx=(5, 0))
        ttk.Button(freq_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.high_freq_min_slider, self.high_freq_min_entry_var, is_int=True)).grid(row=2, column=4, padx=(5, 0))

        self.high_freq_max_slider = ttk.Scale(
            freq_frame, from_=0, to=300, orient=tk.HORIZONTAL, command=self.update_freq_high_max)
        self.high_freq_max_slider.set(
            self.shared_vibration_params["high_freq_max"])
        self.high_freq_max_slider.grid(
            row=3, column=1, sticky=(tk.W, tk.E), padx=(5, 0))
        self.high_freq_max_label = ttk.Label(
            freq_frame, text=f'{int(self.shared_vibration_params["high_freq_max"])} Hz')
        self.high_freq_max_label.grid(row=3, column=2, sticky=tk.W)
        ttk.Entry(freq_frame, textvariable=self.high_freq_max_entry_var,
                  width=5).grid(row=3, column=3, padx=(5, 0))
        ttk.Button(freq_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.high_freq_max_slider, self.high_freq_max_entry_var, is_int=True)).grid(row=3, column=4, padx=(5, 0))

        ttk.Label(freq_frame, text="振動（低音）周波数:").grid(
            row=4, column=0, sticky=tk.W, pady=2)
        self.low_actuator_hz_slider = ttk.Scale(
            freq_frame, from_=10, to=200, orient=tk.HORIZONTAL, command=self.update_actuator_low_hz)
        self.low_actuator_hz_slider.set(
            self.shared_vibration_params["low_actuator_hz"])
        self.low_actuator_hz_slider.grid(
            row=4, column=1, sticky=(tk.W, tk.E), padx=(5, 0))
        self.low_actuator_hz_label = ttk.Label(
            freq_frame, text=f'{int(self.shared_vibration_params["low_actuator_hz"])} Hz')
        self.low_actuator_hz_label.grid(row=4, column=2, sticky=tk.W)
        ttk.Entry(freq_frame, textvariable=self.low_actuator_hz_entry_var,
                  width=5).grid(row=4, column=3, padx=(5, 0))
        ttk.Button(freq_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.low_actuator_hz_slider, self.low_actuator_hz_entry_var, is_int=True)).grid(row=4, column=4, padx=(5, 0))

        ttk.Label(freq_frame, text="振動（高音）周波数:").grid(
            row=5, column=0, sticky=tk.W, pady=2)
        self.high_actuator_hz_slider = ttk.Scale(
            freq_frame, from_=10, to=200, orient=tk.HORIZONTAL, command=self.update_actuator_high_hz)
        self.high_actuator_hz_slider.set(
            self.shared_vibration_params["high_actuator_hz"])
        self.high_actuator_hz_slider.grid(
            row=5, column=1, sticky=(tk.W, tk.E), padx=(5, 0))
        self.high_actuator_hz_label = ttk.Label(
            freq_frame, text=f'{int(self.shared_vibration_params["high_actuator_hz"])} Hz')
        self.high_actuator_hz_label.grid(row=5, column=2, sticky=tk.W)
        ttk.Entry(freq_frame, textvariable=self.high_actuator_hz_entry_var,
                  width=5).grid(row=5, column=3, padx=(5, 0))
        ttk.Button(freq_frame, text="設定", command=lambda: self.update_slider_by_text(
            self.high_actuator_hz_slider, self.high_actuator_hz_entry_var, is_int=True)).grid(row=5, column=4, padx=(5, 0))

        freq_frame.grid_columnconfigure(1, weight=1)

        # 振動出力マッピングフレーム
        mapping_frame = ttk.LabelFrame(
            self.mainframe, text="振動出力マッピング", padding="10")
        mapping_frame.pack(fill=tk.X, pady=(0, 10))

        output_labels = ["出力1", "出力2", "出力3", "出力4"]
        option_values = list(self.vibration_options.keys())

        for i, label_text in enumerate(output_labels):
            row_frame = ttk.Frame(mapping_frame)
            row_frame.grid(row=i, column=0, sticky=(tk.W, tk.E), pady=2)

            ttk.Label(row_frame, text=f"{label_text}:").pack(
                side=tk.LEFT, padx=(0, 5))

            default_key = ""
            if i == 0:
                default_key = "Low L"
            elif i == 1:
                default_key = "Low R"
            elif i == 2:
                default_key = "High L"
            elif i == 3:
                default_key = "High R"
            self.output_mapping_vars[f"output_{i+1}"] = tk.StringVar(
                value=default_key)
            combobox = ttk.Combobox(row_frame, state="readonly", values=option_values,
                                    textvariable=self.output_mapping_vars[f"output_{i+1}"])
            combobox.pack(side=tk.LEFT, fill=tk.X, expand=True)
            combobox.bind("<<ComboboxSelected>>", self.on_mapping_change)

            progressbar_var = self.vol_vars.get(default_key, tk.DoubleVar())
            progressbar = ttk.Progressbar(
                row_frame, orient=tk.HORIZONTAL, length=100, mode='determinate', variable=progressbar_var)
            progressbar.pack(side=tk.LEFT, padx=(5, 0))

        mapping_frame.grid_columnconfigure(0, weight=1)

        self.asmr_mode_var = tk.IntVar()
        ttk.Checkbutton(self.mainframe, text="ASMRモード", variable=self.asmr_mode_var).pack(
            anchor=tk.W, pady=(0, 0))

        # ステータスラベル
        self.status_label = tk.Label(
            self.mainframe, text="待機中...", bd=1, relief=tk.SUNKEN, anchor=tk.W)
        self.status_label.pack(fill=tk.X, pady=(10, 0))

    def update_slider_by_text(self, slider_widget, entry_var, is_int=False):
        try:
            val_str = entry_var.get()
            if is_int:
                new_value = int(val_str)
            else:
                new_value = float(val_str)

            min_val = slider_widget['from']
            max_val = slider_widget['to']

            if min_val <= new_value <= max_val:
                slider_widget.set(new_value)
            else:
                messagebox.showerror(
                    "入力エラー", f"値は {min_val} から {max_val} の範囲で入力してください。")
        except ValueError:
            messagebox.showerror("入力エラー", "無効な数値です。数値を入力してください。")

    def on_mapping_change(self, event):
        for i in range(1, 5):
            key = self.output_mapping_vars[f"output_{i}"].get()
            progressbar_var = self.vol_vars.get(key)
            try:
                progressbar = event.widget.master.children["!progressbar"]
            except KeyError:
                continue

            if progressbar_var:
                progressbar.config(variable=progressbar_var)
            else:
                progressbar_var = tk.DoubleVar(value=0.0)
                progressbar.config(variable=progressbar_var)

    def update_gain(self, value):
        if self.mic_gain_slider is None:
            return
        with self.params_lock:
            self.shared_vibration_params["mic_gain"] = float(
                self.mic_gain_slider.get())
        self.mic_gain_entry_var.set(f"{float(self.mic_gain_slider.get()):.2f}")

    def update_sensitivity(self, value):
        if self.sensitivity_slider is None:
            return
        with self.params_lock:
            self.shared_vibration_params["sensitivity"] = float(
                self.sensitivity_slider.get())
        self.sensitivity_entry_var.set(
            f"{float(self.sensitivity_slider.get()):.2f}")

    def update_threshold(self, value):
        if self.threshold_slider is None:
            return
        with self.params_lock:
            self.shared_vibration_params["threshold"] = float(
                self.threshold_slider.get())
        self.threshold_entry_var.set(
            f"{float(self.threshold_slider.get()):.2f}")

    def update_mixer(self, value):
        if self.low_l_slider is None or self.low_r_slider is None or self.high_l_slider is None or self.high_r_slider is None:
            return
        with self.params_lock:
            self.shared_vibration_params["mixer_low_l"] = float(
                self.low_l_slider.get())
            self.shared_vibration_params["mixer_low_r"] = float(
                self.low_r_slider.get())
            self.shared_vibration_params["mixer_high_l"] = float(
                self.high_l_slider.get())
            self.shared_vibration_params["mixer_high_r"] = float(
                self.high_r_slider.get())
        self.low_l_mixer_entry_var.set(f"{float(self.low_l_slider.get()):.2f}")
        self.low_r_mixer_entry_var.set(f"{float(self.low_r_slider.get()):.2f}")
        self.high_l_mixer_entry_var.set(
            f"{float(self.high_l_slider.get()):.2f}")
        self.high_r_mixer_entry_var.set(
            f"{float(self.high_r_slider.get()):.2f}")

    def update_freq_low_min(self, value):
        if self.low_freq_min_slider is None or self.low_freq_min_label is None:
            return
        with self.params_lock:
            self.shared_vibration_params["low_freq_min"] = int(
                self.low_freq_min_slider.get())
        self.low_freq_min_label.config(
            text=f'{int(self.low_freq_min_slider.get())} Hz')
        self.low_freq_min_entry_var.set(
            f"{int(self.low_freq_min_slider.get())}")

    def update_freq_low_max(self, value):
        if self.low_freq_max_slider is None or self.low_freq_max_label is None:
            return
        with self.params_lock:
            self.shared_vibration_params["low_freq_max"] = int(
                self.low_freq_max_slider.get())
        self.low_freq_max_label.config(
            text=f'{int(self.low_freq_max_slider.get())} Hz')
        self.low_freq_max_entry_var.set(
            f"{int(self.low_freq_max_slider.get())}")

    def update_freq_high_min(self, value):
        if self.high_freq_min_slider is None or self.high_freq_min_label is None:
            return
        with self.params_lock:
            self.shared_vibration_params["high_freq_min"] = int(
                self.high_freq_min_slider.get())
        self.high_freq_min_label.config(
            text=f'{int(self.high_freq_min_slider.get())} Hz')
        self.high_freq_min_entry_var.set(
            f"{int(self.high_freq_min_slider.get())}")

    def update_freq_high_max(self, value):
        if self.high_freq_max_slider is None or self.high_freq_max_label is None:
            return
        with self.params_lock:
            self.shared_vibration_params["high_freq_max"] = int(
                self.high_freq_max_slider.get())
        self.high_freq_max_label.config(
            text=f'{int(self.high_freq_max_slider.get())} Hz')
        self.high_freq_max_entry_var.set(
            f"{int(self.high_freq_max_slider.get())}")

    def update_actuator_low_hz(self, value):
        if self.low_actuator_hz_slider is None or self.low_actuator_hz_label is None:
            return
        with self.params_lock:
            self.shared_vibration_params["low_actuator_hz"] = int(
                self.low_actuator_hz_slider.get())
        self.low_actuator_hz_label.config(
            text=f'{int(self.low_actuator_hz_slider.get())} Hz')
        self.low_actuator_hz_entry_var.set(
            f"{int(self.low_actuator_hz_slider.get())}")

    def update_actuator_high_hz(self, value):
        if self.high_actuator_hz_slider is None or self.high_actuator_hz_label is None:
            return
        with self.params_lock:
            self.shared_vibration_params["high_actuator_hz"] = int(
                self.high_actuator_hz_slider.get())
        self.high_actuator_hz_label.config(
            text=f'{int(self.high_actuator_hz_slider.get())} Hz')
        self.high_actuator_hz_entry_var.set(
            f"{int(self.high_actuator_hz_slider.get())}")

    def select_audio_file(self):
        file_path = filedialog.askopenfilename(
            filetypes=[("Audio files", "*.wav *.mp3")])
        if file_path:
            self.audio_file_path = file_path
            self.file_path_var.set(os.path.basename(file_path))
            self.is_mp3 = file_path.lower().endswith('.mp3')
            self.seek_slider.config(state=tk.NORMAL)
            self.update_time_label(0)
            self.seek_slider.set(0)

            try:
                if self.is_mp3:
                    audio = AudioSegment.from_mp3(file_path)
                    self.samplerate = audio.frame_rate
                    self.file_duration = audio.duration_seconds
                else:
                    with sf.SoundFile(file_path, 'r') as f:
                        self.file_duration = f.frames / f.samplerate

                self.seek_slider.config(to=self.file_duration)
            except Exception as e:
                messagebox.showerror(
                    "ファイルエラー", f"音声ファイルの読み込みに失敗しました。\n詳細: {e}")

    # 以降のメソッドは省略（変更なし）
    # ...

    def on_seek_slider_move(self, value):
        if self.is_playing or self.is_paused:
            seek_time = float(value)
            self.update_time_label(seek_time)
            seek_frame = int(seek_time * self.samplerate)

            with self.seek_lock:
                self.seek_position = seek_frame

            if self.actuator:
                self.actuator.seek(seek_frame)
            if self.pc_audio_file:
                self.pc_audio_file.seek(seek_frame)

    def seek_by_text_input(self):
        try:
            seek_time = float(self.seek_entry_var.get())
            if 0 <= seek_time <= self.file_duration:
                self.on_seek_slider_move(seek_time)
            else:
                messagebox.showerror(
                    "エラー", f"シーク値は0から{int(self.file_duration)}の範囲で入力してください。")
        except ValueError:
            messagebox.showerror("エラー", "無効なシーク値です。数値を入力してください。")

    def update_time_label(self, current_time):
        total_time = self.file_duration
        current_minutes = int(current_time // 60)
        current_seconds = int(current_time % 60)
        total_minutes = int(total_time // 60)
        total_seconds = int(total_time % 60)
        self.time_label.config(
            text=f"{current_minutes:02d}:{current_seconds:02d} / {total_minutes:02d}:{total_seconds:02d}")

    def _pc_audio_callback(self, outdata, frames, time, status):
        if self.pc_audio_file:
            try:
                data = self.pc_audio_file.read(frames, dtype='float32')
                if len(data) < frames:
                    outdata[:len(data)] = data
                    outdata[len(data):] = np.zeros(
                        (frames - len(data), self.pc_audio_file.channels))
                else:
                    outdata[:] = data
                outdata[:] *= self.pc_volume_var.get()
            except Exception as e:
                print(f"PC audio stream error: {e}")
                outdata[:] = np.zeros_like(outdata)
        else:
            outdata[:] = np.zeros_like(outdata)

    def toggle_play_pause(self):
        """マイク入力の再生/一時停止ボタンのロジック"""
        if self.is_playing and self.input_source_var.get() == "mic":
            self.pause_vibration()
        elif self.is_paused and self.input_source_var.get() == "mic":
            self.resume_vibration()
        else:
            self.start_vibration("mic")

    def toggle_file_play_pause(self):
        """ファイル入力の再生/一時停止ボタンのロジック"""
        if self.is_playing and self.input_source_var.get() == "file":
            self.pause_vibration()
        elif self.is_paused and self.input_source_var.get() == "file":
            self.resume_vibration()
        else:
            self.start_vibration("file")

    def start_vibration(self, source):
        # 既に再生中の場合は停止
        if self.is_playing:
            self.stop_vibration()
            # 停止処理が完了するまで待機
            time.sleep(0.1)

        vibration_device_name = self.vibration_device_combobox.get()
        pc_output_device_name = self.pc_output_device_combobox.get()
        mic_device_name = self.mic_device_combobox.get()

        if vibration_device_name == "--- 振動デバイスが見つかりません ---":
            messagebox.showerror("エラー", "4チャンネル出力に対応した振動デバイスを選択してください。")
            return

        vibration_device_info = self.output_devices_map.get(
            vibration_device_name)
        pc_output_device_info = self.output_devices_map.get(
            pc_output_device_name)
        mic_device_info = self.input_devices_map.get(mic_device_name)

        if not vibration_device_info or not pc_output_device_info:
            messagebox.showerror("エラー", "選択されたデバイスが見つかりません。")
            return

        if source == "mic" and not mic_device_info:
            messagebox.showerror("エラー", "選択されたマイクデバイスが見つかりません。")
            return

        vibration_device_id = vibration_device_info['index']
        pc_output_device_id = pc_output_device_info['index']
        mic_device_id = mic_device_info['index'] if mic_device_info else None

        self.status_label.config(text="解析と振動を開始しました...")
        self.is_playing = True
        self.is_paused = False

        if source == "file":
            self.mic_play_pause_button.config(state=tk.DISABLED)
            self.file_play_pause_button.config(text="一時停止", state=tk.NORMAL)
            self.file_stop_button.config(state=tk.NORMAL)
            if self.file_path_var.get() == "ファイルが選択されていません" or not os.path.exists(self.audio_file_path):
                messagebox.showerror("エラー", "有効な音声ファイルが選択されていません。")
                self.stop_vibration()
                return

            try:
                if self.is_mp3:
                    self.status_label.config(text="MP3ファイルを変換しています...")
                    self.master.update()
                    audio = AudioSegment.from_mp3(self.audio_file_path)
                    self.temp_wav_path = os.path.join(
                        os.path.dirname(self.audio_file_path), "temp_audio.wav")
                    audio.export(self.temp_wav_path, format="wav")
                    file_to_play = self.temp_wav_path
                else:
                    file_to_play = self.audio_file_path

                self.vibration_file = sf.SoundFile(file_to_play, 'r')
                self.pc_audio_file = sf.SoundFile(file_to_play, 'r')

            except Exception as e:
                messagebox.showerror(
                    "ファイルエラー", f"音声ファイルの読み込みまたは変換に失敗しました。\n詳細: {e}")
                self.stop_vibration()
                return

            self.actuator = FileActuator(
                device_id=vibration_device_id,
                samplerate=self.samplerate,
                block_size=self.block_size,
                params_queue=self.params_queue,
                volume_queue=self.volume_queue,
                loop=self.loop_var.get()
            )
            self.actuator.set_audio_file(file_to_play)
            self.actuator.start_streaming()

            pc_channels = 2
            self.pc_output_stream = sd.OutputStream(
                samplerate=self.samplerate,
                channels=pc_channels,
                callback=self._pc_audio_callback,
                blocksize=self.block_size,
                device=pc_output_device_id
            )
            self.pc_output_stream.start()

        elif source == "mic":
            self.file_play_pause_button.config(state=tk.DISABLED)
            self.file_stop_button.config(state=tk.DISABLED)
            self.mic_play_pause_button.config(text="一時停止", state=tk.NORMAL)
            self.mic_stop_button.config(state=tk.NORMAL)
            self.actuator = MicActuator(
                vibration_device_id=vibration_device_id,
                mic_device_id=mic_device_id,
                samplerate=self.samplerate,
                block_size=self.block_size,
                params_queue=self.params_queue,
                volume_queue=self.volume_queue
            )
            self.actuator.start_streaming()

        if self.update_ui_timer is not None:
            self.master.after_cancel(self.update_ui_timer)
        self.update_ui_timer = self.master.after(100, self._update_ui)

    def pause_vibration(self):
        if not self.is_playing:
            return
        self.is_playing = False
        self.is_paused = True

        if self.actuator:
            self.actuator.pause_streaming()
        if self.pc_output_stream:
            self.pc_output_stream.stop()

        self.status_label.config(text="一時停止中...")
        if self.input_source_var.get() == "mic":
            self.mic_play_pause_button.config(text="再開", state=tk.NORMAL)
        elif self.input_source_var.get() == "file":
            self.file_play_pause_button.config(text="再開", state=tk.NORMAL)

    def resume_vibration(self):
        if not self.is_paused:
            return
        self.is_playing = True
        self.is_paused = False

        if self.actuator:
            self.actuator.resume_streaming()
        if self.pc_output_stream:
            self.pc_output_stream.start()

        self.status_label.config(text="解析と振動を再開しました...")
        if self.input_source_var.get() == "mic":
            self.mic_play_pause_button.config(text="一時停止", state=tk.NORMAL)
        elif self.input_source_var.get() == "file":
            self.file_play_pause_button.config(text="一時停止", state=tk.NORMAL)

    def stop_vibration(self):
        if self.actuator:
            self.actuator.stop()
            self.actuator = None
        if self.pc_output_stream:
            self.pc_output_stream.stop()
            self.pc_output_stream.close()
            self.pc_output_stream = None
        if self.vibration_file:
            self.vibration_file.close()
            self.vibration_file = None
        if self.pc_audio_file:
            self.pc_audio_file.close()
            self.pc_audio_file = None
        if self.temp_wav_path and os.path.exists(self.temp_wav_path):
            os.remove(self.temp_wav_path)
            self.temp_wav_path = None

        self.is_playing = False
        self.is_paused = False
        self.current_frame = 0

        if self.update_ui_timer is not None:
            self.master.after_cancel(self.update_ui_timer)
            self.update_ui_timer = None

        self.mic_play_pause_button.config(text="マイク再生", state=tk.NORMAL)
        self.mic_stop_button.config(state=tk.DISABLED)
        self.file_play_pause_button.config(text="ファイル再生", state=tk.NORMAL)
        self.file_stop_button.config(state=tk.DISABLED)

        self.seek_slider.set(0)
        self.update_time_label(0)
        self.update_progress_bars(
            {"low_vol_left": 0, "low_vol_right": 0, "high_vol_left": 0, "high_vol_right": 0})
        self.status_label.config(text="待機中...")
        self.mic_play_pause_button.config(state=tk.NORMAL)
        self.file_play_pause_button.config(state=tk.NORMAL)

    def on_closing(self):
        self.stop_vibration()
        self.master.destroy()

    def _update_ui(self):
        if self.actuator and self.actuator.is_running:
            try:
                volumes = self.volume_queue.get_nowait()
                self.update_progress_bars(volumes)
            except queue.Empty:
                pass

            source = self.input_source_var.get()
            if source == "file":
                current_time = self.actuator.current_frame / self.samplerate
                self.update_time_label(current_time)
                self.seek_slider.set(current_time)
                self.seek_entry_var.set(f"{current_time:.2f}")

            try:
                with self.params_lock:
                    params_to_send = {
                        "mixer_low_l": float(self.low_l_slider.get()),
                        "mixer_low_r": float(self.low_r_slider.get()),
                        "mixer_high_l": float(self.high_l_slider.get()),
                        "mixer_high_r": float(self.high_r_slider.get()),
                        "mic_gain": float(self.mic_gain_slider.get()),
                        "sensitivity": float(self.sensitivity_slider.get()),
                        "threshold": float(self.threshold_slider.get()),
                        "low_freq_min": int(self.low_freq_min_slider.get()),
                        "low_freq_max": int(self.low_freq_max_slider.get()),
                        "high_freq_min": int(self.high_freq_min_slider.get()),
                        "high_freq_max": int(self.high_freq_max_slider.get()),
                        "low_actuator_hz": int(self.low_actuator_hz_slider.get()),
                        "high_actuator_hz": int(self.high_actuator_hz_slider.get()),
                        "loop": self.loop_var.get()
                    }
                    self.params_queue.put_nowait(params_to_send)
            except queue.Full:
                pass

            self.update_ui_timer = self.master.after(100, self._update_ui)
        elif self.actuator and not self.actuator.is_running and not self.is_paused:
            self.stop_vibration()
        elif not self.actuator and self.is_playing:
            self.stop_vibration()

    def update_progress_bars(self, volumes):
        self.low_l_vol_var.set(volumes.get("low_vol_left", 0) * 100)
        self.low_r_vol_var.set(volumes.get("low_vol_right", 0) * 100)
        self.high_l_vol_var.set(volumes.get("high_vol_left", 0) * 100)
        self.high_r_vol_var.set(volumes.get("high_vol_right", 0) * 100)


if __name__ == "__main__":
    root = tk.Tk()
    app = VibrationApp(root)
    root.mainloop()
