"""
音声データの設定と管理を行うモジュール
"""
from typing import Dict, Any
from .audio_config import (
    AudioConfig, SyncConfig, SyncState, 
    FrequencyChannelState, AudioChannelState
)
from .audio_validator import AudioDataValidator


class AudioDataManager:
    """音声データ管理クラス"""
    
    def __init__(self, config: AudioConfig):
        self.config = config
        self.validator = AudioDataValidator(config)
        
        # 出力チャンネル状態（out1: ch1-2, out2: ch3-4）
        self.outputs = {
            'out1': self._create_empty_output(),
            'out2': self._create_empty_output()
        }
        
        # 同期設定
        self.sync_config = SyncConfig()
        self.sync_state = SyncState()
    
    def _create_empty_output(self) -> Dict[str, Any]:
        """空の出力チャンネルを作成"""
        return {
            'mode': None,  # 'frequency' or 'audio'
            'frequency': {
                'l': FrequencyChannelState(data=[]),
                'r': FrequencyChannelState(data=[])
            },
            'audio': {
                'lr': AudioChannelState(data=[])
            }
        }
    
    def set_audio_data(self, audio_data: Dict[str, Any]):
        """音声データを設定"""
        if not self.validator.validate_audio_data(audio_data):
            raise ValueError("無効な音声データ形式です")
        
        # 同期設定の処理
        if 'sync_config' in audio_data:
            sync_data = audio_data['sync_config']
            self.sync_config.sync_mode = sync_data.get('sync_mode', 'independent')
            self.sync_config.sync_repeat = sync_data.get('sync_repeat', False)
            self.sync_config.sync_reset_on_any_finish = sync_data.get('sync_reset_on_any_finish', False)
        
        # 同期状態をリセット
        self.sync_state.reset()
        
        # 既存のファイルハンドルをクローズ
        self._close_all_files()
        
        for out_key in ['out1', 'out2']:
            if out_key not in audio_data:
                continue
            
            out_data = audio_data[out_key]
            output = self.outputs[out_key]
            
            # モード決定（frequency優先）
            if 'frequency' in out_data:
                output['mode'] = 'frequency'
                self._setup_frequency_data(output, out_data['frequency'])
            elif 'audio' in out_data:
                output['mode'] = 'audio'
                self._setup_audio_data(output, out_data['audio'])
    
    def _setup_frequency_data(self, output: Dict[str, Any], freq_data: Dict[str, Any]):
        """周波数データのセットアップ"""
        for lr in ['l', 'r']:
            channel = output['frequency'][lr]
            
            if lr in freq_data:
                lr_data = freq_data[lr]
                
                # 有効なデータのみをフィルタリング
                valid_data = []
                for sound in lr_data['data']:
                    if (self.validator.validate_frequency(sound['hz']) and 
                        self.validator.validate_time(sound['time'])):
                        normalized_sound = sound.copy()
                        normalized_sound['vol'] = self.validator.normalize_volume(sound['vol'])
                        valid_data.append(normalized_sound)
                    else:
                        # 無効なデータの場合、時間分だけ待つためのダミーデータを追加
                        if self.validator.validate_time(sound['time']):
                            valid_data.append({'hz': 0, 'time': sound['time'], 'vol': 0})
                
                channel.data = valid_data
                channel.repeat = lr_data.get('repeat', False)
                channel.reset()
            else:
                # チャンネルデータがない場合
                channel.data = []
                channel.repeat = False
                channel.reset()
                channel.finished = True
    
    def _setup_audio_data(self, output: Dict[str, Any], audio_data: Dict[str, Any]):
        """音声ファイルデータのセットアップ"""
        lr_data = audio_data.get('lr', {})
        channel = output['audio']['lr']
        
        channel.data = lr_data.get('data', [])
        channel.repeat = lr_data.get('repeat', False)
        channel.reset()
    
    def _close_all_files(self):
        """すべての音声ファイルハンドルを閉じる"""
        for output in self.outputs.values():
            audio_channel = output['audio']['lr']
            if audio_channel.file_handle:
                audio_channel.file_handle.close()
                audio_channel.file_handle = None
    
    def get_sync_config(self) -> SyncConfig:
        """現在の同期設定を取得"""
        return self.sync_config
    
    def set_sync_config(self, sync_config: Dict[str, Any]):
        """同期設定を変更"""
        self.sync_config.sync_mode = sync_config.get('sync_mode', 'independent')
        self.sync_config.sync_repeat = sync_config.get('sync_repeat', False)
        self.sync_config.sync_reset_on_any_finish = sync_config.get('sync_reset_on_any_finish', False)
        
        # 同期状態をリセット
        self.sync_state.reset()
    
    def __del__(self):
        """デストラクタ - リソースのクリーンアップ"""
        self._close_all_files()
