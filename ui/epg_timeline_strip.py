"""节目单的布局形态控件。

媒体中心主题用底部时间轴覆盖层（EpgTimelineStrip）：只展示当前频道，
按当前时间横向定位；完整多频道时间轴仍可从面板里的「时间轴」入口打开。
"""

from datetime import date, datetime

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QScrollArea, QToolButton, QVBoxLayout,
)

from core.log_manager import global_logger as logger
from ui.epg_timeline_widget import EpgTimelineWidget, EpgTimeHeaderWidget, epg_metrics
from ui.styles import AppStyles


def _tr(window, key, default):
    try:
        return window.language_manager.tr(key, default)
    except Exception:
        return default


class EpgTimelineStrip(QFrame):
    """视频区底部的单频道时间轴：标题 + 时间刻度 + 当前频道节目。"""

    channel_selected = Signal(dict)

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.setObjectName("epgTimelineStrip")
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(60000)
        self._refresh_timer.timeout.connect(self.refresh)
        self._refreshing = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 8)
        layout.setSpacing(4)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        self._title = QLabel(_tr(window, 'epg_timeline', 'EPG时间轴'))
        self._title.setStyleSheet(AppStyles.player_epg_title_style())
        header.addWidget(self._title)
        self._subtitle = QLabel('')
        self._subtitle.setStyleSheet(AppStyles.player_epg_match_label_style())
        header.addWidget(self._subtitle, 1)

        self._full_btn = QToolButton()
        self._full_btn.setToolTip(_tr(window, 'epg_timeline_open_full', '打开完整时间轴'))
        self._full_btn.setFixedSize(24, 22)
        self._full_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._full_btn.clicked.connect(self._open_full_timeline)
        header.addWidget(self._full_btn)

        self._close_btn = QToolButton()
        self._close_btn.setToolTip(_tr(window, 'close', '关闭'))
        self._close_btn.setFixedSize(24, 22)
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.clicked.connect(self._close_panel)
        header.addWidget(self._close_btn)
        layout.addLayout(header)

        metrics = epg_metrics()
        self._time_scroll = QScrollArea()
        self._time_scroll.setWidgetResizable(True)
        self._time_scroll.setFixedHeight(metrics['header_height'])
        self._time_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._time_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._time_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._time_header = EpgTimeHeaderWidget()
        self._time_header.setFixedHeight(metrics['header_height'])
        self._time_scroll.setWidget(self._time_header)
        layout.addWidget(self._time_scroll)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.timeline = EpgTimelineWidget()
        self.timeline.channel_double_clicked.connect(self.channel_selected.emit)
        self._scroll.setWidget(self.timeline)
        layout.addWidget(self._scroll, 1)

        self._scroll.horizontalScrollBar().valueChanged.connect(
            self._time_scroll.horizontalScrollBar().setValue)
        self.refresh_style()

    # ------------------------------------------------------------------
    def refresh_style(self):
        c = AppStyles._get_colors()
        r = AppStyles._get_style_border_radius()
        bg = c.get('player_panel', c.get('window', '#1e1e1e'))
        border = c.get('border_thin', c.get('mid', '#3a3a3a'))
        self.setStyleSheet(
            f"QFrame#epgTimelineStrip {{"
            f" background-color: {bg};"
            f" border: 1px solid {border};"
            f" border-radius: {r}px;"
            f" }}"
        )
        color = AppStyles.get_color('player_panel_text')
        for btn, icon in ((self._full_btn, 'calendar'), (self._close_btn, 'close')):
            path = AppStyles.get_icon(icon, color, 14)
            if path:
                btn.setIcon(QIcon(path))
                btn.setIconSize(QSize(14, 14))
            btn.setStyleSheet(AppStyles.player_button_style())

    def preferred_height(self):
        return max(92, epg_metrics()['header_height'] + self.timeline.ROW_HEIGHT + 46)

    # ------------------------------------------------------------------
    def _current_channel_row(self):
        w = self.window
        channel = getattr(w, 'current_channel', None)
        if not channel:
            return None
        name = channel.get('name', '')
        tvg_id = channel.get('tvg_id', '')
        all_tags = channel.get('_all_tags', {}) or {}
        tvg_name = all_tags.get('tvg-name', '')
        comma_name = ''
        raw = channel.get('_raw_extinf', '')
        if raw and ',' in raw:
            comma_name = raw.split(',', 1)[-1].strip().strip('"')
        programs = []
        parser = getattr(w, 'epg_parser', None)
        if parser is not None and hasattr(parser, 'get_channel_epg_detail'):
            try:
                programs, _meta = parser.get_channel_epg_detail(
                    name, tvg_id, tvg_name=tvg_name, comma_name=comma_name)
            except Exception as e:
                logger.debug(f"时间轴覆盖层获取节目失败: {e}")
        target = getattr(w, 'current_epg_date', None) or date.today()
        filtered = []
        for program in programs or []:
            try:
                start = datetime.fromisoformat(program.get('start', ''))
                if start.date() == target:
                    filtered.append(program)
            except (ValueError, TypeError):
                continue
        return {
            'name': name,
            'channel': channel,
            'logo': all_tags.get('tvg-logo', ''),
            'programs': filtered,
        }

    def refresh(self):
        if self._refreshing or not self.isVisible():
            return
        self._refreshing = True
        try:
            row = self._current_channel_row()
            if row is None:
                self._subtitle.setText(_tr(self.window, 'no_channel_selected', '未选择频道'))
                rows = []
            else:
                self._subtitle.setText(row['name'])
                rows = [row]
            self.timeline.set_data(rows, None)
            # 单行时间轴不需要 200px 的最小高度，固定成一行高度让覆盖层尽量薄
            row_h = self.timeline.ROW_HEIGHT * max(1, len(rows)) + 8
            self.timeline.setFixedHeight(row_h)
            self._scroll.setFixedHeight(row_h + 2)
            self._time_header.set_start_hour(self.timeline._start_hour)
            QTimer.singleShot(0, self._scroll_to_now)
        except Exception as e:
            logger.debug(f"刷新节目单时间轴失败: {e}")
        finally:
            self._refreshing = False

    def _scroll_to_now(self):
        try:
            now_x = self.timeline.get_current_time_x()
            viewport = self._scroll.viewport().width()
            self._scroll.horizontalScrollBar().setValue(max(0, int(now_x - viewport / 2)))
        except Exception:
            pass

    def _open_full_timeline(self):
        ui_ctrl = getattr(self.window, 'ui_ctrl', None)
        if ui_ctrl is not None and hasattr(ui_ctrl, '_show_epg_timeline'):
            ui_ctrl._show_epg_timeline()

    def _close_panel(self):
        try:
            self.window.panel_vis.set_visible('epg', False)
        except Exception:
            self.hide()

    # ------------------------------------------------------------------
    def showEvent(self, event):
        super().showEvent(event)
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()
        QTimer.singleShot(0, self.refresh)

    def hideEvent(self, event):
        self._refresh_timer.stop()
        super().hideEvent(event)
