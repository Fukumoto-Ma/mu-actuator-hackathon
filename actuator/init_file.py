"""
unified_audio_player パッケージ

4チャンネル統合音声プレーヤーのモジュラー版
"""

from .dual_vibration_actuator import DualVibrationActuator
from .audio_config import AudioConfig, SyncConfig, SyncState
from .audio_validator import AudioDataValidator
from .audio_generators import FrequencyGenerator, AudioFileGenerator
from .sync_manager import SyncManager
from .status_manager import StatusManager
from .audio_data_manager import AudioDataManager

__version__ = "2.0.0"
__all__ = [
    "DualVibrationActuator",
    "AudioConfig",
    "SyncConfig", 
    "SyncState",
    "AudioDataValidator",
    "FrequencyGenerator",
    "AudioFileGenerator",
    "SyncManager",
    "StatusManager",
    "AudioDataManager"
]
