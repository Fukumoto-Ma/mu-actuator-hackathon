"""
音声データの検証を行うモジュール
"""
from typing import Dict, Any
from .audio_config import AudioConfig


class AudioDataValidator:
    """音声データの検証クラス"""
    
    def __init__(self, config: AudioConfig):
        self.config = config
    
    def validate_frequency(self, hz: float) -> bool:
        """周波数の有効性をチェック"""
        return self.config.MIN_FREQ <= hz <= self.config.MAX_FREQ
    
    def validate_time(self, time_ms: int) -> bool:
        """時間の有効性をチェック"""
        return time_ms == 0 or (self.config.MIN_TIME <= time_ms <= self.config.MAX_TIME)
    
    def normalize_volume(self, vol: float) -> float:
        """音量を正規化（範囲外の場合は1.0に設定）"""
        if 0.0 <= vol <= 1.0:
            return vol
        else:
            return 1.0
    
    def validate_audio_data(self, audio_data: Dict[str, Any]) -> bool:
        """音声データの有効性をチェック"""
        if not isinstance(audio_data, dict):
            return False
        
        for out_key in ['out1', 'out2']:
            if out_key not in audio_data:
                continue
                
            if not self._validate_output_data(audio_data[out_key]):
                return False
        
        return True
    
    def _validate_output_data(self, out_data: Dict[str, Any]) -> bool:
        """単一出力データの検証"""
        if not isinstance(out_data, dict):
            return False
        
        # frequency または audio のいずれかが存在することを確認
        has_frequency = 'frequency' in out_data
        has_audio = 'audio' in out_data
        
        if not has_frequency and not has_audio:
            return False
        
        if has_frequency and not self._validate_frequency_data(out_data['frequency']):
            return False
        
        if has_audio and not self._validate_audio_file_data(out_data['audio']):
            return False
        
        return True
    
    def _validate_frequency_data(self, freq_data: Dict[str, Any]) -> bool:
        """周波数データの検証"""
        if not isinstance(freq_data, dict):
            return False
        
        for lr in ['l', 'r']:
            if lr in freq_data:
                lr_data = freq_data[lr]
                if not isinstance(lr_data, dict):
                    return False
                if 'data' not in lr_data:
                    return False
                if not isinstance(lr_data['data'], list):
                    return False
        
        return True
    
    def _validate_audio_file_data(self, audio_data: Dict[str, Any]) -> bool:
        """音声ファイルデータの検証"""
        if not isinstance(audio_data, dict):
            return False
        
        if 'lr' in audio_data:
            lr_data = audio_data['lr']
            if not isinstance(lr_data, dict):
                return False
            if 'data' not in lr_data:
                return False
            if not isinstance(lr_data['data'], list):
                return False
        
        return True
