"""频道列表「录制…」对话框：设置起始时间、时长或结束时间、是否立即开始。"""

from datetime import datetime, timedelta

from PySide6.QtCore import QDateTime
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateTimeEdit, QHBoxLayout, QLabel, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

from ui.floating_dialog import FloatingDialog
from ui.styles import AppStyles


class RecordingScheduleDialog(FloatingDialog):
    """为不打算观看的频道创建一次定时录制。"""

    DURATION_MODE = 'duration'
    END_TIME_MODE = 'end_time'

    def __init__(self, main_window, channel, parent=None):
        super().__init__(parent or main_window, frameless=True, stay_on_top=False)
        self.window = main_window
        self.channel = channel if isinstance(channel, dict) else {}
        tr = main_window.language_manager.tr
        self._title_text = tr('recording_schedule_title', '录制频道')
        self.setWindowTitle(self._title_text)
        self.setMinimumSize(480, 300)
        self._setup_ui()
        self._apply_theme()
        from ui.theme_manager import safe_register_window
        safe_register_window(self)

    def closeEvent(self, event):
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
            QComboBox, QDateTimeEdit, QSpinBox {{
                background-color: {c.get('player_button')};
                color: {c.get('window_text')};
                border: 1px solid {c.get('player_line')};
                border-radius: {r}px;
                padding: 3px 6px;
                min-height: 24px;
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

        name = self.channel.get('name', '') or self.channel.get('url', '')
        url = self.channel.get('url', '')
        self.info_label = QLabel(f"{name}\n{url}")
        self.info_label.setWordWrap(True)
        content.addWidget(self.info_label)

        now = datetime.now().replace(second=0, microsecond=0) + timedelta(minutes=1)
        row_start = QHBoxLayout()
        row_start.addWidget(QLabel(tr('recording_start_time', '开始时间:')))
        self.start_edit = QDateTimeEdit(QDateTime(now))
        self.start_edit.setCalendarPopup(True)
        self.start_edit.setDisplayFormat('yyyy-MM-dd HH:mm')
        row_start.addWidget(self.start_edit, 1)
        content.addLayout(row_start)

        row_mode = QHBoxLayout()
        row_mode.addWidget(QLabel(tr('recording_mode', '录制长度:')))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem(
            tr('recording_mode_duration', '按时长'), self.DURATION_MODE)
        self.mode_combo.addItem(
            tr('recording_mode_end_time', '按结束时间'), self.END_TIME_MODE)
        row_mode.addWidget(self.mode_combo, 1)
        content.addLayout(row_mode)

        row_duration = QHBoxLayout()
        row_duration.addWidget(QLabel(tr('recording_duration', '时长:')))
        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(1, 24 * 60)
        self.duration_spin.setValue(60)
        self.duration_spin.setSuffix(tr('minutes_suffix', ' 分钟'))
        row_duration.addWidget(self.duration_spin, 1)
        self._duration_row_widget = QWidget()
        self._duration_row_widget.setLayout(row_duration)
        content.addWidget(self._duration_row_widget)

        row_end = QHBoxLayout()
        row_end.addWidget(QLabel(tr('recording_end_time', '结束时间:')))
        self.end_edit = QDateTimeEdit(QDateTime(now + timedelta(hours=1)))
        self.end_edit.setCalendarPopup(True)
        self.end_edit.setDisplayFormat('yyyy-MM-dd HH:mm')
        row_end.addWidget(self.end_edit, 1)
        self._end_row_widget = QWidget()
        self._end_row_widget.setLayout(row_end)
        self._end_row_widget.hide()
        content.addWidget(self._end_row_widget)

        self.start_now_check = QCheckBox(tr('recording_start_now', '立即开始录制'))
        content.addWidget(self.start_now_check)

        self.hint_label = QLabel(tr(
            'recording_schedule_hint',
            '录制期间可以关闭主窗口最小化到托盘；完全退出程序会停止录制。'))
        self.hint_label.setWordWrap(True)
        self.hint_label.setObjectName('settingsHint')
        try:
            self.hint_label.setStyleSheet(AppStyles.settings_hint_style())
        except Exception:
            pass
        content.addWidget(self.hint_label)

        content.addStretch(1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = QPushButton(tr('cancel', '取消'))
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        ok_btn = QPushButton(tr('ok', '确定'))
        ok_btn.setDefault(True)
        ok_btn.clicked.connect(self._on_accept)
        btn_row.addWidget(ok_btn)
        content.addLayout(btn_row)

        layout.addLayout(content)

        self.mode_combo.currentIndexChanged.connect(self._sync_mode)
        self.start_now_check.toggled.connect(self._sync_mode)
        self.start_edit.dateTimeChanged.connect(self._sync_end_minimum)
        self._sync_mode()

    def _sync_mode(self, *_args):
        immediate = self.start_now_check.isChecked()
        by_end = self.mode_combo.currentData() == self.END_TIME_MODE
        self.start_edit.setEnabled(not immediate)
        self.mode_combo.setEnabled(not immediate)
        self._duration_row_widget.setVisible(not immediate and not by_end)
        self._end_row_widget.setVisible(not immediate and by_end)
        self._sync_end_minimum()

    def _sync_end_minimum(self, *_args):
        if self.mode_combo.currentData() != self.END_TIME_MODE:
            return
        minimum = self.start_edit.dateTime().addSecs(60)
        if self.end_edit.dateTime() < minimum:
            self.end_edit.setDateTime(minimum)

    def _on_accept(self):
        tr = self.window.language_manager.tr
        if self.start_now_check.isChecked():
            self.accept()
            return
        start_dt = self.start_edit.dateTime().toPython()
        if self.mode_combo.currentData() == self.END_TIME_MODE:
            end_dt = self.end_edit.dateTime().toPython()
        else:
            end_dt = start_dt + timedelta(minutes=self.duration_spin.value())
        if end_dt <= start_dt:
            self.info_label.setText(tr('recording_invalid_range', '结束时间必须晚于开始时间'))
            return
        if end_dt <= datetime.now():
            self.info_label.setText(tr('recording_time_passed', '所选时间已过去，请重新选择'))
            return
        self.accept()

    def values(self) -> dict:
        immediate = self.start_now_check.isChecked()
        if immediate:
            return {'start_now': True, 'start_ms': 0, 'end_ms': 0}
        start_dt = self.start_edit.dateTime().toPython()
        if self.mode_combo.currentData() == self.END_TIME_MODE:
            end_dt = self.end_edit.dateTime().toPython()
        else:
            end_dt = start_dt + timedelta(minutes=self.duration_spin.value())
        return {
            'start_now': False,
            'start_ms': int(start_dt.timestamp() * 1000),
            'end_ms': int(end_dt.timestamp() * 1000),
        }
