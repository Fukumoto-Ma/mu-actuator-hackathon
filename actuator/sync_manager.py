"""
音声出力の同期制御を行うモジュール
"""
from typing import Dict, Any
from .audio_config import SyncConfig, SyncState, FrequencyChannelState, AudioChannelState


class SyncManager:
    """同期制御クラス"""
    
    def __init__(self, sync_config: SyncConfig, sync_state: SyncState):
        self.sync_config = sync_config
        self.sync_state = sync_state
    
    def check_sync_status(self, outputs: Dict[str, Any]):
        """同期状態をチェックし、必要に応じて制御を行う"""
        # 各出力の終了状態を確認（リピート考慮版）
        out1_finished = self._is_output_finished_for_sync(outputs['out1'])
        out2_finished = self._is_output_finished_for_sync(outputs['out2'])
        
        self.sync_state.out1_finished = out1_finished
        self.sync_state.out2_finished = out2_finished
        
        # sync_reset_on_any_finish の処理
        if self.sync_config.sync_reset_on_any_finish:
            if out1_finished or out2_finished:
                self._reset_all_outputs(outputs)
                return
        
        # 同期モードに応じた処理
        if self.sync_config.sync_mode == 'independent':
            # 独立モード：各出力は個別にリピート
            return
        
        elif self.sync_config.sync_mode == 'wait_for_both':
            self._handle_wait_for_both(outputs, out1_finished, out2_finished)
        
        elif self.sync_config.sync_mode == 'wait_for_out1':
            self._handle_wait_for_out1(outputs, out1_finished, out2_finished)
        
        elif self.sync_config.sync_mode == 'wait_for_out2':
            self._handle_wait_for_out2(outputs, out1_finished, out2_finished)
    
    def _handle_wait_for_both(self, outputs: Dict[str, Any], out1_finished: bool, out2_finished: bool):
        """wait_for_both モードの処理"""
        if out1_finished and out2_finished:
            if self.sync_config.sync_repeat:
                self._reset_all_outputs(outputs)
            else:
                # 両方終了、リピートなし → 両方を停止状態に
                self._pause_output(outputs['out1'])
                self._pause_output(outputs['out2'])
        elif out1_finished or out2_finished:
            # どちらか一方が終了：先に終了した方を待機状態にする
            if out1_finished:
                self._pause_output(outputs['out1'])
            if out2_finished:
                self._pause_output(outputs['out2'])
            self.sync_state.waiting_for_sync = True
    
    def _handle_wait_for_out1(self, outputs: Dict[str, Any], out1_finished: bool, out2_finished: bool):
        """wait_for_out1 モードの処理"""
        if out1_finished:
            if self.sync_config.sync_repeat:
                # out1が1周完了したらout2もリセット（out1に同期）
                self._reset_all_outputs(outputs)
            else:
                # out1が終了したらout2も停止（out1に同期）
                self._pause_output(outputs['out1'])
                self._pause_output(outputs['out2'])
        else:
            # out1がまだ再生中の場合
            if out2_finished and not out1_finished:
                # out2が先に終了した場合、out2を待機状態にする
                self._pause_output(outputs['out2'])
                self.sync_state.waiting_for_sync = True
    
    def _handle_wait_for_out2(self, outputs: Dict[str, Any], out1_finished: bool, out2_finished: bool):
        """wait_for_out2 モードの処理"""
        if out2_finished:
            if self.sync_config.sync_repeat:
                # out2が1周完了したらout1もリセット（out2に同期）
                self._reset_all_outputs(outputs)
            else:
                # out2が終了したらout1も停止（out2に同期）
                self._pause_output(outputs['out1'])
                self._pause_output(outputs['out2'])
        else:
            # out2がまだ再生中の場合
            if out1_finished and not out2_finished:
                # out1が先に終了した場合、out1を待機状態にする
                self._pause_output(outputs['out1'])
                self.sync_state.waiting_for_sync = True
    
    def _is_output_finished_for_sync(self, output: Dict[str, Any]) -> bool:
        """同期制御用の終了判定（リピート設定を考慮）"""
        if output['mode'] == 'frequency':
            # 両チャンネルが1回以上完了したかチェック
            l_completed = self._is_frequency_channel_completed(output['frequency']['l'])
            r_completed = self._is_frequency_channel_completed(output['frequency']['r'])
            return l_completed and r_completed
            
        elif output['mode'] == 'audio':
            # 音声ファイルが1回以上完了したかチェック
            return self._is_audio_channel_completed(output['audio']['lr'])
        
        return True
    
    def _is_frequency_channel_completed(self, channel: FrequencyChannelState) -> bool:
        """周波数チャンネルが1回完了したかチェック"""
        if not channel.active or len(channel.data) == 0:
            return True
        
        # リピート設定がない場合は通常の終了判定
        if not channel.repeat:
            return channel.finished
        
        # リピート設定がある場合：最低1回は全データを再生したかチェック
        if channel.current_index == 0 and channel.remaining_time == 0:
            # 最初のデータがまだ開始されていない場合は未完了
            return False
        
        # 最低1回はループが回ったかどうかをチェック
        return channel.current_index == 0 and channel.loop_completed
    
    def _is_audio_channel_completed(self, channel: AudioChannelState) -> bool:
        """音声チャンネルが1回完了したかチェック"""
        if not channel.active or len(channel.data) == 0:
            return True
        
        # リピート設定がない場合は通常の終了判定
        if not channel.repeat:
            return channel.finished
        
        # リピート設定がある場合：最低1回は全データを再生したかチェック
        return channel.loop_completed
    
    def _pause_output(self, output: Dict[str, Any]):
        """指定された出力を一時停止状態にする"""
        if output['mode'] == 'frequency':
            output['frequency']['l'].active = False
            output['frequency']['r'].active = False
        elif output['mode'] == 'audio':
            output['audio']['lr'].active = False
    
    def _resume_output(self, output: Dict[str, Any]):
        """指定された出力を再開状態にする"""
        if output['mode'] == 'frequency':
            # データがある場合のみ再開
            if len(output['frequency']['l'].data) > 0:
                output['frequency']['l'].active = True
            if len(output['frequency']['r'].data) > 0:
                output['frequency']['r'].active = True
        elif output['mode'] == 'audio':
            # データがある場合のみ再開
            if len(output['audio']['lr'].data) > 0:
                output['audio']['lr'].active = True
    
    def _reset_all_outputs(self, outputs: Dict[str, Any]):
        """すべての出力をリセット（リピート用）"""
        for output in outputs.values():
            if output['mode'] == 'frequency':
                for channel in [output['frequency']['l'], output['frequency']['r']]:
                    if len(channel.data) > 0:
                        channel.reset()
            elif output['mode'] == 'audio':
                channel = output['audio']['lr']
                if len(channel.data) > 0:
                    channel.reset()
        
        # 同期状態をリセット
        self.sync_state.reset()
