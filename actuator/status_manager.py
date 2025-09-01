"""
ステータス管理とキャッシュを行うモジュール
"""
import time
import threading
from typing import Dict, Any, Optional, Callable
from .audio_config import SyncConfig, SyncState


class StatusManager:
    """ステータス管理クラス"""
    
    def __init__(self, sample_rate: int):
        self.sample_rate = sample_rate
        
        # ステータス情報のキャッシュ（読み取り専用、atomic操作）
        self.status_cache = {
            "status": "stopped",
            "outputs": {},
            "last_update": time.time()
        }
        
        # 進捗通知コールバック
        self.progress_callback: Optional[Callable] = None
    
    def set_progress_callback(self, callback: Callable):
        """進捗通知コールバックを設定"""
        self.progress_callback = callback
    
    def update_status_cache(self, outputs: Dict[str, Any], sync_config: SyncConfig, 
                          sync_state: SyncState, is_playing: bool):
        """ステータスキャッシュを更新（audio_callback内で呼び出し）"""
        try:
            outputs_snapshot = {}
            for out_key, output in outputs.items():
                mode = output['mode']
                out_data = {"mode": mode, "finished": False}
                
                if mode == 'frequency':
                    freq_l = output['frequency']['l']
                    freq_r = output['frequency']['r']
                    out_data["frequency"] = {
                        "l": {
                            "active": freq_l.active,
                            "finished": freq_l.finished,
                            "current_index": freq_l.current_index,
                            "data_length": len(freq_l.data),
                            "remaining_time": freq_l.remaining_time
                        },
                        "r": {
                            "active": freq_r.active,
                            "finished": freq_r.finished,
                            "current_index": freq_r.current_index,
                            "data_length": len(freq_r.data),
                            "remaining_time": freq_r.remaining_time
                        }
                    }
                    out_data["finished"] = freq_l.finished and freq_r.finished
                
                elif mode == 'audio':
                    audio_lr = output['audio']['lr']
                    
                    # 再生時間情報を計算
                    current_time_seconds = 0.0
                    total_time_seconds = 0.0
                    progress_percent = 0.0
                    
                    if audio_lr.total_frames > 0:
                        current_time_seconds = audio_lr.elapsed_frames / self.sample_rate
                        total_time_seconds = audio_lr.total_frames / self.sample_rate
                        progress_percent = (audio_lr.elapsed_frames / audio_lr.total_frames) * 100
                    
                    out_data["audio"] = {
                        "lr": {
                            "active": audio_lr.active,
                            "finished": audio_lr.finished,
                            "current_index": audio_lr.current_index,
                            "data_length": len(audio_lr.data),
                            # 再生時間情報を追加
                            "current_time_seconds": current_time_seconds,
                            "total_time_seconds": total_time_seconds,
                            "progress_percent": progress_percent,
                            "elapsed_frames": audio_lr.elapsed_frames,
                            "total_frames": audio_lr.total_frames
                        }
                    }
                    out_data["finished"] = audio_lr.finished
                
                outputs_snapshot[out_key] = out_data
            
            # 同期情報を追加
            sync_info = {
                "sync_config": {
                    "sync_mode": sync_config.sync_mode,
                    "sync_repeat": sync_config.sync_repeat,
                    "sync_reset_on_any_finish": sync_config.sync_reset_on_any_finish
                },
                "sync_state": {
                    "out1_finished": sync_state.out1_finished,
                    "out2_finished": sync_state.out2_finished,
                    "waiting_for_sync": sync_state.waiting_for_sync,
                    "global_repeat_needed": sync_state.global_repeat_needed
                }
            }
            
            # atomic操作でキャッシュを更新
            self.status_cache = {
                "status": "playing" if is_playing else "stopped",
                "outputs": outputs_snapshot,
                "sync_info": sync_info,
                "last_update": time.time()
            }
            
        except Exception as e:
            # エラーが発生してもコールバックを止めない
            print(f"ステータスキャッシュ更新エラー: {e}")
    
    def get_status(self, stream_active: bool = False, stop_flag: bool = False) -> Dict[str, Any]:
        """現在のステータスを取得（ロックフリー・キャッシュから取得）"""
        try:
            # atomic操作でキャッシュを読み取り
            cached_status = self.status_cache.copy()
            
            # 現在の基本状態を追加
            cached_status["stream_active"] = stream_active
            cached_status["stop_flag"] = stop_flag
            
            return cached_status
            
        except Exception as e:
            # キャッシュアクセスに失敗した場合の最小限の情報
            return {
                "status": "error",
                "outputs": {},
                "error": f"Status cache unavailable: {str(e)}",
                "last_update": time.time()
            }
    
    def get_basic_status(self, is_playing: bool, stop_flag: bool, stream_active: bool) -> Dict[str, Any]:
        """最小限の情報のみを取得（最も安全）"""
        return {
            "status": "playing" if is_playing else "stopped",
            "stop_flag": stop_flag,
            "stream_active": stream_active,
            "timestamp": time.time()
        }
    
    def notify_progress(self):
        """進捗通知"""
        if self.progress_callback:
            self.progress_callback()
    
    def is_finished(self, is_playing: bool, stream_active: bool) -> bool:
        """すべての出力の再生が終了したかチェック"""
        if not is_playing:
            return True
        
        # ストリーム開始直後はfalseを返す
        if not stream_active:
            return False
        
        try:
            cached_status = self.status_cache
            # キャッシュが空または初期状態の場合は未完了とみなす
            if not cached_status["outputs"] or cached_status["status"] == "stopped":
                return False
                
            for output in cached_status["outputs"].values():
                if not output.get("finished", False):
                    return False
            return True
        except:
            return False  # エラー時は未完了とみなす