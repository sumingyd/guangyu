"""录制控制器：把录制服务接到右键菜单、控制条、状态栏、托盘与对话框。

录制本身不在这里实现：调度与状态机在 ``services.recording_service``，
采集在 ``services.recording_capture``。本类只做界面入口与状态展示，
避免把录制逻辑塞进播放控制类。
"""

from typing import Any, Dict, List, Optional

from core.log_manager import global_logger as logger


class RecordingController:
    """录制功能对外的界面门面。"""

    def __init__(self, main_window):
        self.window = main_window
        self._service = None
        self._tasks_dialog = None

    # ---------- 初始化 ----------
    def init_service(self, config_manager):
        from services.recording_service import RecordingService
        self._service = RecordingService(config_manager, parent=self.window)
        self._service.tasks_changed.connect(self._refresh_indicators)
        self._service.tick.connect(self._on_tick)
        self._refresh_indicators()
        logger.info("录制服务已初始化")

    @property
    def service(self):
        return self._service

    @property
    def tr(self):
        try:
            return self.window.language_manager.tr
        except Exception:
            return lambda key, default: default

    def shutdown(self):
        if self._service is not None:
            try:
                self._service.shutdown()
            except Exception as e:
                logger.error(f"停止录制服务失败: {e}")

    # ---------- 当前频道 ----------
    def _current_channel(self) -> Optional[Dict[str, Any]]:
        channel = getattr(self.window, 'current_channel', None)
        return channel if isinstance(channel, dict) else None

    def current_recording_task(self):
        """当前频道正在录制的任务；没有则返回 None。"""
        if self._service is None:
            return None
        channel = self._current_channel()
        url = str((channel or {}).get('url', ''))
        if not url:
            return None
        for task in self._service.active_tasks():
            if task.url == url:
                return task
        return None

    def is_recording_current(self) -> bool:
        return self.current_recording_task() is not None

    def toggle_current(self):
        if self.is_recording_current():
            self.stop_current()
        else:
            self.start_current()

    def start_current(self):
        channel = self._current_channel()
        if not channel or not channel.get('url'):
            self._notify(self.tr('recording_no_channel', '当前没有可录制的频道'), 4000)
            return
        self.start_instant(channel)

    def stop_current(self):
        task = self.current_recording_task()
        if task is None:
            self._notify(self.tr('recording_not_running', '当前频道未在录制'), 3000)
            return
        if self._service is not None and self._service.stop_task(task.id):
            self._notify(self.tr('recording_stopped', '已停止录制'), 3000)

    # ---------- 任务入口 ----------
    def start_instant(self, channel: Optional[Dict[str, Any]] = None):
        if self._service is None:
            return False
        channel = channel or self._current_channel()
        if not channel:
            self._notify(self.tr('recording_no_channel', '当前没有可录制的频道'), 4000)
            return False
        ok, message = self._service.add_instant_task(channel)
        self._notify(self._translate_message(message), 5000 if ok else 8000)
        return ok

    def schedule_program(self, channel: Optional[Dict[str, Any]], program: Dict[str, Any],
                         record_from_now: bool = False):
        """EPG 节目右键「预约录制」/「录制本节目」。"""
        if self._service is None:
            return False
        channel = channel or self._current_channel()
        if not channel:
            self._notify(self.tr('recording_no_channel', '当前没有可录制的频道'), 4000)
            return False
        ok, message = self._service.add_epg_task(channel, program, record_from_now=record_from_now)
        self._notify(self._translate_message(message), 5000 if ok else 8000)
        self._refresh_epg_marks()
        return ok

    def cancel_scheduled_for(self, channel: Optional[Dict[str, Any]], program: Dict[str, Any]):
        if self._service is None:
            return False
        from services.recording_service import iso_to_ms
        channel = channel or self._current_channel()
        if not channel or not isinstance(program, dict):
            return False
        ok = self._service.cancel_scheduled(
            str(channel.get('name', '')), str(program.get('title', '') or ''),
            iso_to_ms(program.get('start')))
        if ok:
            self._notify(self.tr('recording_cancelled', '已取消预约录制'), 3000)
        self._refresh_epg_marks()
        return ok

    def schedule_channel(self, channel: Dict[str, Any]):
        """频道列表右键「录制…」：弹窗设置起始时间、时长/结束时间。"""
        if self._service is None or not channel:
            return
        from ui.dialogs.recording_schedule_dialog import RecordingScheduleDialog
        dialog = RecordingScheduleDialog(self.window, channel, parent=self.window)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        values = dialog.values()
        start_ms = values.get('start_ms', 0)
        if values.get('start_now'):
            self.start_instant(channel)
            return
        end_ms = values.get('end_ms', 0)
        ok, message = self._service.add_scheduled_task(channel, start_ms, end_ms)
        self._notify(self._translate_message(message), 5000 if ok else 8000)

    def has_scheduled_for(self, channel_name: str, program: Dict[str, Any]) -> bool:
        """EPG 列表给已预约节目打可见标记。"""
        if self._service is None or not isinstance(program, dict):
            return False
        from services.recording_service import iso_to_ms
        return self._service.has_scheduled(
            channel_name, str(program.get('title', '') or ''), iso_to_ms(program.get('start')))

    def get_tasks(self) -> List:
        return self._service.get_tasks() if self._service is not None else []

    def open_tasks_dialog(self):
        from ui.dialogs.recording_tasks_dialog import RecordingTasksDialog
        from ui.theme_manager import safe_register_window
        dialog = self._tasks_dialog
        try:
            if dialog is None:
                dialog = RecordingTasksDialog(self.window, parent=self.window)
                self._tasks_dialog = dialog
            else:
                dialog.reload()
        except RuntimeError:
            dialog = RecordingTasksDialog(self.window, parent=self.window)
            self._tasks_dialog = dialog
        safe_register_window(dialog)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def open_output_folder(self, task=None):
        """打开录制文件所在文件夹；任务窗口与托盘都能调用。"""
        import os
        import subprocess
        from utils.platform_utils import get_subprocess_creation_flags, is_windows
        path = ''
        if task is not None and getattr(task, 'file_path', ''):
            path = os.path.dirname(task.file_path)
        if not path and self._service is not None:
            path = self._service.store.recordings_dir
        if not path or not os.path.isdir(path):
            self._notify(self.tr('recording_folder_missing', '录制目录尚未创建'), 4000)
            return
        try:
            if is_windows():
                os.startfile(path)  # noqa: S606 - 仅打开用户自己的录制目录
            else:
                subprocess.Popen(['xdg-open', path], creationflags=get_subprocess_creation_flags())
        except Exception as e:
            logger.warning(f"打开录制目录失败: {e}")
            self._notify(self.tr('recording_open_folder_failed', '无法打开录制目录'), 4000)

    # ---------- 状态展示 ----------
    def _on_tick(self):
        if self._service is not None and self._service.active_count():
            self._refresh_indicators()
        if self._tasks_dialog is not None:
            try:
                if self._tasks_dialog.isVisible():
                    self._tasks_dialog.refresh_progress()
            except RuntimeError:
                self._tasks_dialog = None

    def _refresh_indicators(self):
        service = self._service
        active = service.active_count() if service is not None else 0
        elapsed = service.elapsed_seconds() if service is not None else 0.0
        for name in ('_update_record_button', '_update_recording_status', '_update_tray_recording'):
            method = getattr(self.window, name, None)
            if callable(method):
                try:
                    method(active, elapsed)
                except Exception as e:
                    logger.debug(f"刷新录制指示({name})失败: {e}")
        self.window_status_hint(active, elapsed)

    def window_status_hint(self, active: int, elapsed: float):
        """标题栏常驻提示：录制中显示「● 录制中 HH:MM:SS」。"""
        window = self.window
        base_title = getattr(window, '_window_title', '') or ''
        if not base_title:
            return
        from services.recording_planner import format_duration
        if active:
            title = f"{base_title}  ● {self.tr('recording_title', '录制中')} {format_duration(elapsed)}"
        else:
            title = base_title
        try:
            if window.windowTitle() != title:
                window.setWindowTitle(title)
        except Exception as e:
            logger.debug(f"更新窗口标题失败: {e}")

    def _refresh_epg_marks(self):
        populate = getattr(self.window, 'populate_epg_list', None)
        if callable(populate):
            try:
                populate()
            except Exception as e:
                logger.debug(f"刷新 EPG 录制标记失败: {e}")

    # ---------- 工具 ----------
    def _notify(self, message: str, timeout: int = 4000):
        if not message:
            return
        try:
            self.window.status_bar_show_message(message, timeout)
        except Exception:
            pass

    def _translate_message(self, message: str) -> str:
        """服务层返回的中文原因原样展示；成功提示走翻译键。"""
        if not message:
            return ''
        if message == '已加入录制任务':
            return self.tr('recording_task_added', '已加入录制任务')
        return message
