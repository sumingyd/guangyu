"""录制任务窗口：查看任务、停止/删除、打开所在文件夹、转换为 MP4。"""

from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget,
)

from services.recording_planner import (
    STATUS_COMPLETED, STATUS_FAILED, STATUS_PENDING, STATUS_QUEUED,
    STATUS_RECORDING, STATUS_STOPPED, format_duration,
)
from ui.floating_dialog import FloatingDialog
from ui.styles import AppStyles
from utils.thread_safety import invoke_on_thread

_STATUS_KEYS = {
    STATUS_PENDING: ('recording_status_pending', '等待中'),
    STATUS_QUEUED: ('recording_status_queued', '排队中'),
    STATUS_RECORDING: ('recording_status_recording', '录制中'),
    STATUS_COMPLETED: ('recording_status_completed', '已完成'),
    STATUS_STOPPED: ('recording_status_stopped', '已停止'),
    STATUS_FAILED: ('recording_status_failed', '失败'),
}


def _format_size(size: int) -> str:
    value = float(max(0, int(size or 0)))
    if value >= 1024 ** 3:
        return f"{value / 1024 ** 3:.2f} GB"
    if value >= 1024 ** 2:
        return f"{value / 1024 ** 2:.1f} MB"
    if value >= 1024:
        return f"{value / 1024:.0f} KB"
    return f"{int(value)} B"


class RecordingTasksDialog(FloatingDialog):
    """照提醒管理窗口的结构展示录制任务。"""

    def __init__(self, main_window, parent=None):
        super().__init__(parent or main_window, frameless=True, stay_on_top=False)
        self.window = main_window
        tr = main_window.language_manager.tr
        self._title_text = tr('recording_tasks_title', '录制任务')
        self.setWindowTitle(self._title_text)
        self.setMinimumSize(640, 440)
        self._setup_ui()
        self._apply_theme()
        self.reload()
        from ui.theme_manager import safe_register_window
        safe_register_window(self)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.refresh_progress)
        self._timer.start()

    def closeEvent(self, event):
        try:
            self._timer.stop()
        except Exception:
            pass
        from ui.theme_manager import safe_unregister_window
        safe_unregister_window(self)
        super().closeEvent(event)

    def reapply_styles(self):
        self._apply_theme()

    def _apply_theme(self):
        c = AppStyles._get_colors()
        r = AppStyles._get_style_border_radius()
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {c.get('window')};
                color: {c.get('window_text')};
            }}
            QLabel {{
                color: {c.get('window_text')};
                background-color: transparent;
            }}
            QListWidget {{
                background-color: transparent;
                color: {c.get('window_text')};
                border: none;
                outline: none;
            }}
            QListWidget::item {{
                padding: 4px 6px;
                min-height: 42px;
                border: 1px solid transparent;
                border-radius: {r}px;
            }}
            QListWidget::item:selected {{
                border: 1px solid {c.get('accent')};
                background-color: {c.get('highlight')};
            }}
            QPushButton {{
                background-color: {c.get('player_button')};
                color: {c.get('window_text')};
                border: 1px solid {c.get('player_line')};
                border-radius: {r}px;
                padding: 4px 12px;
                min-height: 24px;
            }}
            QPushButton:hover {{
                background-color: {c.get('accent')};
                color: {c.get('on_accent', '#ffffff')};
            }}
        """)

    def _setup_ui(self):
        tr = self.window.language_manager.tr
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 0, 8, 8)
        layout.setSpacing(0)
        layout.addWidget(FloatingDialog.create_dialog_title_bar(self._title_text, self))

        content = QVBoxLayout()
        content.setContentsMargins(12, 12, 12, 12)
        content.setSpacing(8)

        self.info_label = QLabel(tr('recording_tasks_hint', '录制任务按计划时间执行，完全退出程序会停止录制。'))
        self.info_label.setWordWrap(True)
        content.addWidget(self.info_label)

        self.task_list = QListWidget()
        self.task_list.setSpacing(2)
        self.task_list.itemDoubleClicked.connect(lambda _item: self._open_folder())
        content.addWidget(self.task_list, 1)

        btn_row = QHBoxLayout()
        self.stop_btn = QPushButton(tr('recording_stop', '停止'))
        self.stop_btn.clicked.connect(self._on_stop)
        btn_row.addWidget(self.stop_btn)

        self.remove_btn = QPushButton(tr('recording_remove', '删除'))
        self.remove_btn.clicked.connect(self._on_remove)
        btn_row.addWidget(self.remove_btn)

        self.open_btn = QPushButton(tr('recording_open_folder', '打开所在文件夹'))
        self.open_btn.clicked.connect(self._open_folder)
        btn_row.addWidget(self.open_btn)

        self.mp4_btn = QPushButton(tr('recording_to_mp4', '转换为 MP4'))
        self.mp4_btn.clicked.connect(self._on_convert_mp4)
        btn_row.addWidget(self.mp4_btn)

        btn_row.addStretch(1)
        close_btn = QPushButton(tr('close', '关闭'))
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        content.addLayout(btn_row)
        layout.addLayout(content)

    # ---------- 数据 ----------
    @property
    def _ctrl(self):
        return getattr(self.window, 'recording_ctrl', None)

    def _selected_task(self):
        item = self.task_list.currentItem()
        if item is None:
            return None
        task_id = item.data(Qt.ItemDataRole.UserRole)
        ctrl = self._ctrl
        if not ctrl or not ctrl.service or not task_id:
            return None
        return ctrl.service.get_task(task_id)

    def reload(self):
        self.task_list.clear()
        ctrl = self._ctrl
        tasks = ctrl.get_tasks() if ctrl else []
        tr = self.window.language_manager.tr
        if not tasks:
            empty_item = QListWidgetItem(tr(
                'recording_tasks_empty', '暂无录制任务，可在频道或节目上设置录制'))
            empty_item.setFlags(Qt.ItemFlag.NoItemFlags)
            empty_item.setForeground(QColor(AppStyles._get_colors().get('placeholder')))
            self.task_list.addItem(empty_item)
            self.info_label.setText(tr(
                'recording_tasks_hint', '录制任务按计划时间执行，完全退出程序会停止录制。'))
            return
        tasks = sorted(tasks, key=lambda t: int(t.start_ms or 0), reverse=True)
        for task in tasks:
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, 56))
            item.setData(Qt.ItemDataRole.UserRole, task.id)
            self.task_list.addItem(item)
            self.task_list.setItemWidget(item, self._build_row(task))
        active = sum(1 for t in tasks if t.status == STATUS_RECORDING)
        self.info_label.setText(tr(
            'recording_tasks_count', '共 {count} 个任务，录制中 {active} 个 | 完全退出程序会停止录制'
        ).replace('{count}', str(len(tasks))).replace('{active}', str(active)))

    def _build_row(self, task) -> QWidget:
        tr = self.window.language_manager.tr
        colors = AppStyles._get_colors()
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(6, 3, 6, 3)
        layout.setSpacing(2)

        title = QLabel(f"{task.channel_name} · {task.program_name}")
        title.setStyleSheet(f"color: {colors.get('window_text')}; background: transparent;")
        layout.addWidget(title)

        key, fallback = _STATUS_KEYS.get(task.status, ('recording_status_pending', '等待中'))
        status_text = tr(key, fallback)
        if task.error and task.status in (STATUS_FAILED, STATUS_STOPPED):
            status_text = f"{status_text}：{task.error}"
        detail = (f"{self._format_time(task)}  |  {status_text}  |  "
                  f"{format_duration(task.recorded_seconds)}  |  {_format_size(task.file_size)}")
        sub = QLabel(detail)
        sub.setStyleSheet(
            f"color: {colors.get('player_panel_secondary', colors.get('window_text'))};"
            f" background: transparent;")
        sub.setWordWrap(False)
        layout.addWidget(sub)
        return widget

    @staticmethod
    def _format_time(task) -> str:
        from datetime import datetime
        try:
            start = datetime.fromtimestamp(int(task.start_ms) / 1000).strftime('%m-%d %H:%M')
        except (OSError, OverflowError, ValueError):
            start = '--'
        if not task.end_ms:
            return start
        try:
            end = datetime.fromtimestamp(int(task.end_ms) / 1000).strftime('%H:%M')
        except (OSError, OverflowError, ValueError):
            return start
        return f"{start}-{end}"

    def refresh_progress(self):
        """只刷新进度文本：整表重建会让选中项与滚动位置每秒跳动。"""
        if not self.isVisible():
            return
        ctrl = self._ctrl
        if not ctrl or not ctrl.service:
            return
        for row in range(self.task_list.count()):
            item = self.task_list.item(row)
            if item is None:
                continue
            task = ctrl.service.get_task(item.data(Qt.ItemDataRole.UserRole))
            if task is None:
                continue
            widget = self.task_list.itemWidget(item)
            if widget is None or widget.layout() is None or widget.layout().count() < 2:
                continue
            key, fallback = _STATUS_KEYS.get(task.status, ('recording_status_pending', '等待中'))
            status_text = self.window.language_manager.tr(key, fallback)
            if task.error and task.status in (STATUS_FAILED, STATUS_STOPPED):
                status_text = f"{status_text}：{task.error}"
            label = widget.layout().itemAt(1).widget()
            if label is not None:
                label.setText(
                    f"{self._format_time(task)}  |  {status_text}  |  "
                    f"{format_duration(task.recorded_seconds)}  |  {_format_size(task.file_size)}")

    # ---------- 操作 ----------
    def _on_stop(self):
        task = self._selected_task()
        ctrl = self._ctrl
        if task is None or not ctrl or not ctrl.service:
            return
        ctrl.service.stop_task(task.id, '用户停止')
        self.reload()

    def _on_remove(self):
        task = self._selected_task()
        ctrl = self._ctrl
        if task is None or not ctrl or not ctrl.service:
            return
        ctrl.service.remove_task(task.id)
        self.reload()

    def _open_folder(self):
        ctrl = self._ctrl
        if not ctrl:
            return
        ctrl.open_output_folder(self._selected_task())

    def _on_convert_mp4(self):
        task = self._selected_task()
        ctrl = self._ctrl
        tr = self.window.language_manager.tr
        if task is None or not ctrl or not ctrl.service:
            return
        if not task.file_path:
            self.info_label.setText(tr('recording_no_file', '该任务还没有录制文件'))
            return
        self.info_label.setText(tr('recording_converting', '正在转换为 MP4（不重新编码）…'))

        def _done(success, message):
            def _apply():
                if success:
                    self.info_label.setText(
                        tr('recording_convert_done', '已转换: {path}').replace('{path}', message))
                else:
                    self.info_label.setText(
                        tr('recording_convert_failed', '转换失败: {err}').replace('{err}', message))
            invoke_on_thread(self, _apply)

        ctrl.service.convert_to_mp4(task.id, _done)
