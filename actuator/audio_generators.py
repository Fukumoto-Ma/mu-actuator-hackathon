"""
音声信号生成を行うモジュール
"""
import numpy as np
import soundfile as sf
from typing import Tuple, Optional
from .audio_config import AudioConfig, FrequencyChannelState, AudioChannelState


class FrequencyGenerator:
    """周波数信号生成クラス"""
    
    def __init__(self, config: AudioConfig):
        self.config = config
    
    def generate_sine_wave(self, frames: int, frequency: float, volume: float, phase: float) -> Tuple[np.ndarray, float]:
        """指定周波数とボリュームの正弦波を生成"""
        if frequency == 0 or volume == 0:
            return np.zeros(frames, dtype=np.float32), phase
        
        t = np.arange(frames) / self.config.SAMPLE_RATE
        phase_array = 2 * np.pi * frequency * t + phase
        wave = np.sin(phase_array) * volume
        
        # 次の位相を計算
        next_phase = (phase + 2 * np.pi * frequency * frames / self.config.SAMPLE_RATE) % (2 * np.pi)
        
        return wave.astype(np.float32), next_phase
    
    def update_frequency_channel(self, channel: FrequencyChannelState, frames: int) -> np.ndarray:
        """周波数チャンネルの状態を更新"""
        if not channel.active or channel.finished:
            return np.zeros(frames, dtype=np.float32)
        
        if len(channel.data) == 0:
            channel.finished = True
            return np.zeros(frames, dtype=np.float32)
        
        # 現在再生中の音声データを取得
        if channel.current_index >= len(channel.data):
            if channel.repeat:
                channel.current_index = 0
                channel.loop_completed = True
            else:
                channel.finished = True
                return np.zeros(frames, dtype=np.float32)
        
        current_sound = channel.data[channel.current_index]
        
        # 残り時間の初期化（新しい音の開始時）
        if channel.remaining_time <= 0:
            if current_sound['time'] == 0:  # 無制限の場合
                channel.remaining_time = float('inf')
            else:
                channel.remaining_time = current_sound['time'] / 1000.0  # msを秒に変換
        
        # このフレームで再生する時間
        frame_duration = frames / self.config.SAMPLE_RATE
        
        if channel.remaining_time != float('inf'):
            if channel.remaining_time <= frame_duration:
                # この音の残り時間がフレーム時間より短い場合
                remaining_frames = int(channel.remaining_time * self.config.SAMPLE_RATE)
                wave, channel.phase = self.generate_sine_wave(
                    remaining_frames, current_sound['hz'], current_sound['vol'], channel.phase
                )
                
                # 残りの時間は無音
                silence = np.zeros(frames - remaining_frames, dtype=np.float32)
                full_wave = np.concatenate([wave, silence])
                
                # 次の音に進む
                channel.current_index += 1
                channel.remaining_time = 0
                
                return full_wave
            else:
                # 通常の再生
                wave, channel.phase = self.generate_sine_wave(
                    frames, current_sound['hz'], current_sound['vol'], channel.phase
                )
                channel.remaining_time -= frame_duration
                return wave
        else:
            # 無制限の場合
            wave, channel.phase = self.generate_sine_wave(
                frames, current_sound['hz'], current_sound['vol'], channel.phase
            )
            return wave


class AudioFileGenerator:
    """音声ファイル再生クラス"""
    
    def __init__(self, config: AudioConfig):
        self.config = config
    
    def update_audio_channel(self, channel: AudioChannelState, frames: int) -> np.ndarray:
        """音声ファイルチャンネルの状態を更新"""
        if not channel.active or channel.finished:
            return np.zeros((frames, 2), dtype=np.float32)
        
        if len(channel.data) == 0:
            channel.finished = True
            return np.zeros((frames, 2), dtype=np.float32)
        
        # 現在再生中の音声ファイルデータを取得
        if channel.current_index >= len(channel.data):
            if channel.repeat:
                channel.current_index = 0
                channel.loop_completed = True
                # ファイルハンドルをクローズして再開
                if channel.file_handle:
                    channel.file_handle.close()
                    channel.file_handle = None
                # 再生時間情報をリセット
                channel.elapsed_frames = 0
            else:
                channel.finished = True
                return np.zeros((frames, 2), dtype=np.float32)
        
        current_file_data = channel.data[channel.current_index]
        
        # ファイルハンドルの初期化
        if channel.file_handle is None:
            if not self._initialize_file_handle(channel, current_file_data):
                channel.current_index += 1
                return np.zeros((frames, 2), dtype=np.float32)
        
        # データ読み込み
        return self._read_audio_data(channel, frames)
    
    def _initialize_file_handle(self, channel: AudioChannelState, file_data: dict) -> bool:
        """ファイルハンドルを初期化"""
        try:
            channel.file_handle = sf.SoundFile(file_data['file'], 'r')
            
            # サンプリングレートチェック
            if channel.file_handle.samplerate != self.config.SAMPLE_RATE:
                print(f"警告: サンプリングレートが異なります ({channel.file_handle.samplerate} vs {self.config.SAMPLE_RATE})")
            
            # チャンネル数チェック
            if channel.file_handle.channels != 2:
                print(f"警告: ステレオファイルではありません ({channel.file_handle.channels}ch)")
                channel.file_handle.close()
                channel.file_handle = None
                return False
            
            # 開始位置設定
            start_time = file_data.get('start_time', 0.0)
            start_frame = int(start_time * channel.file_handle.samplerate)
            
            if start_frame >= channel.file_handle.frames:
                # 開始位置がファイル範囲外
                channel.file_handle.close()
                channel.file_handle = None
                return False
            
            channel.file_handle.seek(start_frame)
            channel.current_position = start_frame
            channel.start_position = start_frame
            
            # 再生時間設定
            duration = file_data.get('duration', 0)
            if duration > 0:
                max_frames = channel.file_handle.frames - start_frame
                duration_frames = int(duration * channel.file_handle.samplerate)
                channel.target_duration = min(duration_frames, max_frames)
            else:
                channel.target_duration = channel.file_handle.frames - start_frame
            
            # 再生時間情報を設定
            channel.total_frames = channel.target_duration
            channel.elapsed_frames = 0
            
            return True
            
        except Exception as e:
            print(f"音声ファイル読み込みエラー: {e}")
            return False
    
    def _read_audio_data(self, channel: AudioChannelState, frames: int) -> np.ndarray:
        """音声データを読み込み"""
        try:
            remaining_frames = channel.target_duration - (channel.current_position - channel.start_position)
            frames_to_read = min(frames, remaining_frames)
            
            if frames_to_read <= 0:
                # 再生終了
                channel.file_handle.close()
                channel.file_handle = None
                channel.current_index += 1
                return np.zeros((frames, 2), dtype=np.float32)
            
            data = channel.file_handle.read(frames_to_read)
            channel.current_position += frames_to_read
            
            # 再生時間情報を更新
            channel.elapsed_frames += frames_to_read
            
            # バッファサイズに満たない場合は無音で埋める
            if len(data) < frames:
                padding = np.zeros((frames - len(data), 2), dtype=np.float32)
                data = np.vstack([data, padding])
            
            return data.astype(np.float32)
            
        except Exception as e:
            print(f"音声ファイル読み込みエラー: {e}")
            if channel.file_handle:
                channel.file_handle.close()
                channel.file_handle = None
            channel.current_index += 1
            return np.zeros((frames, 2), dtype=np.float32)
