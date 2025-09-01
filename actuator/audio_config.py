"""
オーディオプレーヤーの設定と定数定義
"""
from dataclasses import dataclass
from typing import Dict, Any, Optional


@dataclass
class AudioConfig:
    """オーディオプレーヤーの基本設定"""
    SAMPLE_RATE: int = 44100
    BLOCK_SIZE: int = 1024
    MIN_FREQ: float = 40
    MAX_FREQ: float = 20000
    MIN_TIME: int = 0
    MAX_TIME: int = 600000  # 10分（ms）
    CHANNELS: int = 4


@dataclass
class SyncConfig:
    """同期設定"""
    sync_mode: str = 'independent'  # "independent" | "wait_for_both" | "wait_for_out1" | "wait_for_out2"
    sync_repeat: bool = False
    sync_reset_on_any_finish: bool = False


@dataclass
class SyncState:
    """同期状態"""
    out1_finished: bool = False
    out2_finished: bool = False
    waiting_for_sync: bool = False
    global_repeat_needed: bool = False

    def reset(self):
        """同期状態をリセット"""
        self.out1_finished = False
        self.out2_finished = False
        self.waiting_for_sync = False
        self.global_repeat_needed = False


@dataclass
class ChannelState:
    """チャンネル状態の基底クラス"""
    data: list
    repeat: bool = False
    current_index: int = 0
    active: bool = False
    finished: bool = False
    loop_completed: bool = False

    def reset(self):
        """チャンネル状態をリセット"""
        self.current_index = 0
        self.active = len(self.data) > 0
        self.finished = False
        self.loop_completed = False


@dataclass
class FrequencyChannelState(ChannelState):
    """周波数チャンネル状態"""
    phase: float = 0.0
    remaining_time: float = 0.0

    def reset(self):
        super().reset()
        self.phase = 0.0
        self.remaining_time = 0.0


@dataclass
class AudioChannelState(ChannelState):
    """音声ファイルチャンネル状態"""
    file_handle: Optional[Any] = None
    current_position: int = 0
    target_duration: int = 0
    start_position: int = 0
    total_frames: int = 0
    elapsed_frames: int = 0

    def reset(self):
        super().reset()
        if self.file_handle:
            self.file_handle.close()
        self.file_handle = None
        self.current_position = 0
        self.target_duration = 0
        self.start_position = 0
        self.total_frames = 0
        self.elapsed_frames = 0
