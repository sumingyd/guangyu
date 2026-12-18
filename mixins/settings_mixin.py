
from core.log_manager import global_logger as logger
from services.stream_protocols import is_network_stream_url
from ui.styles import AppStyles

from .context_mixin import PlayerContextMixin


class SettingsMixin(PlayerContextMixin):
    """从 IPTVPlayer 提取的设置/主题/语言/对话框职责"""

    def set_language(self, language: str):
        self.settings_ops.set_language(language)

    def set_theme(self, theme: str):
        self.settings_ops.set_theme(theme)

    def set_color_mode(self, mode: str):
        self.settings_ops.set_color_mode(mode)

    def set_visual_style(self, style: str):
        self.settings_ops.set_visual_style(style)

    def show_about(self):
        self.settings_ops.show_about()

    def open_log_directory(self):
        self.settings_ops.open_log_directory()

    def player_settings(self, focus: str | None = None):
        self.settings_ops.player_settings(focus)

    def _toggle_file_association(self):
        from ui.dialogs.file_association_dialog import FileAssociationDialog
        dialog = FileAssociationDialog(self)
        dialog.exec()

    def _reset_statusbar_style(self):
        self.status_bar.setStyleSheet(AppStyles.statusbar_style())

    def _cancel_source_timeout(self):
        timer = getattr(self, '_source_timeout_timer', None)
        if timer is None:
            return
        try:
            timer.stop()
        except RuntimeError:
            # C++ 对象已销毁（退出流程），清掉引用避免反复报错
            self._source_timeout_timer = None

    def _on_source_timeout(self, channel=None):
        """loadfile 超过网络超时仍未出流时的兜底：走与 END_FILE(ERROR) 相同的失败分支。"""
        pc = getattr(self, 'player_controller', None)
        if pc is None or getattr(pc, '_user_stopped', False):
            return
        # FILE_LOADED 后已正常出流（定时器可能尚未取消），不判定失败
        if getattr(pc, 'is_playing', False):
            return
        if getattr(self, 'play_state', None) is not None and self.play_state.is_catchup_or_timeshift:
            return
        url = getattr(pc, 'current_url', '') or ''
        if not url:
            return
        name = (channel or getattr(self, 'current_channel', None) or {}).get('name', '')
        u = url.lower()
        is_network = (is_network_stream_url(u)
                      or pc._is_network_drive(url))
        if not is_network:
            logger.warning(f"源超时（本地/网络盘文件，不重连）: {name} url={url}")
            return

        logger.warning(f"源超时：loadfile 后超过网络超时仍未出流，按失败重连: {name} url={url}")
        # 与 END_FILE(ERROR)/直播 EOF 使用同一断流入口，保证计数与终态一致
        playback_ctrl = getattr(self, 'playback_ctrl', None)
        if playback_ctrl is not None and hasattr(playback_ctrl, 'on_live_disconnect'):
            playback_ctrl.on_live_disconnect(url, reason='source_timeout')
            return
        # 兜底：无控制器时保持原行为
        pc.is_playing = False
        pc.is_paused = False
        pc._safe_emit(pc.play_state_changed, False)
        # 兜底：无控制器时也必须走同一份退避预算，避免出现第二套重连计数
        from core.stream_health import ReconnectBudget
        from time import monotonic
        budget = getattr(pc, 'reconnect_budget', None)
        if budget is None:
            budget = ReconnectBudget()
            pc.reconnect_budget = budget
        decision = budget.note_failure(monotonic())
        if decision.reason == 'duplicate':
            return
        pc._reconnect_count = decision.attempt
        if decision.accepted:
            pc._next_reconnect_delay_ms = decision.delay_ms
            try:
                pc.stream_health.note_reconnect()
            except AttributeError:
                pass
            logger.info(f"断线自动重连 ({decision.attempt}/{pc._max_reconnect})，"
                        f"{decision.delay_sec:.0f}s 后重试")
            pc._safe_emit(pc.reconnect_requested, url)
        else:
            logger.error("重连预算耗尽，停止重连")
            pc._reconnect_exhausted = True
            tr = getattr(getattr(self, 'language_manager', None), 'tr', None)
            message = (tr('reconnect_failed', '重连失败，请检查网络或更换频道')
                       if tr else '重连失败，请检查网络或更换频道')
            pc._safe_emit(pc.play_error, message)
