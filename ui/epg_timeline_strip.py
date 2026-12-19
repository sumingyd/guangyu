"""节目单的布局形态控件。

两种用法：
* overlay：媒体中心/极简主题的视频区底部单频道时间轴，高度随一行收缩；
* multi：TiviMate 主题的主区多频道时间轴，频道行纵向排列、时间轴横向滚动，
  当前时间线与所有频道行共用同一坐标。

时间轴数据只读取 EPG 解析器的内存缓存，不发网络请求。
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

MODE_OVERLAY = 'overlay'
MODE_MULTI = 'multi'


def _tr(window, key, default):
    try:
        return window.language_manager.tr(key, default)
    except Exception:
        return default


def channel_detail_row(window, channel):
    """把频道字典转成 EpgTimelineWidget 需要的行数据（含当天节目）。"""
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
    parser = getattr(window, 'epg_parser', None)
    if parser is not None and hasattr(parser, 'get_channel_epg_detail'):
        try:
            programs, _meta = parser.get_channel_epg_detail(
                name, tvg_id, tvg_name=tvg_name, comma_name=comma_name)
        except Exception as e:
            logger.debug(f"时间轴获取频道 {name} 节目失败: {e}")
    target = getattr(window, 'current_epg_date', None) or date.today()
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


def channel_rows(window, limit=8):
    """取当前频道附近的若干频道，供多频道时间轴/卡片带使用。"""
    try:
        channels = list(getattr(window.channel_model, 'channels', []) or [])
    except Exception:
        channels = []
    if not channels:
        current = getattr(window, 'current_channel', None)
        channels = [current] if current else []
    current = getattr(window, 'current_channel', None)
    current_name = current.get('name', '') if current else ''
    start = 0
    for index, channel in enumerate(channels):
        if channel.get('name', '') == current_name:
            start = max(0, index - 1)
            break
    rows = []
    for channel in channels[start:start + limit]:
        row = channel_detail_row(window, channel)
        if row is not None:
            rows.append(row)
    return rows


def current_program_title(window):
    """当前频道正在播出的节目名；取不到时返回空串。"""
    channel = getattr(window, 'current_channel', None)
    if not channel:
        return ''
    row = channel_detail_row(window, channel)
    if not row:
        return ''
    now = datetime.now()
    for program in row.get('programs') or []:
        try:
            start = datetime.fromisoformat(program.get('start', ''))
            end = datetime.fromisoformat(program.get('end', ''))
        except (ValueError, TypeError):
            continue
        if start <= now < end:
            return program.get('title', '') or ''
    return ''


class EpgTimelineStrip(QFrame):
    """时间轴条：单频道覆盖层或多频道主区共用同一控件。"""

    channel_selected = Signal(dict)

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.setObjectName("epgTimelineStrip")
        # 视频区可能是原生 mpv 子窗口；时间轴用原生子控件并 raise_()，
        # 才能稳定压在视频表面之上（与回看/时移角标同一策略）。
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self._mode = MODE_OVERLAY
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
    def set_mode(self, mode):
        """切换单频道覆盖层 / 多频道主区两种排布。"""
        if mode == self._mode:
            return
        self._mode = mode
        if mode == MODE_MULTI:
            self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self._scroll.setMinimumHeight(0)
            self.setMinimumHeight(120)
            self._title.setText(_tr(self.window, 'epg_channel_timeline', '频道节目单'))
        else:
            self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self._title.setText(_tr(self.window, 'epg_timeline', 'EPG时间轴'))

    @property
    def mode(self):
        return self._mode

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
        return channel_detail_row(self.window, getattr(self.window, 'current_channel', None))

    def refresh(self):
        if self._refreshing or not self.isVisible():
            return
        self._refreshing = True
        try:
            if self._mode == MODE_MULTI:
                rows = channel_rows(self.window, limit=8)
                self._subtitle.setText(
                    _tr(self.window, 'epg_channel_count', '{count} 个频道').replace(
                        '{count}', str(len(rows))))
            else:
                row = self._current_channel_row()
                if row is None:
                    self._subtitle.setText(_tr(self.window, 'no_channel_selected', '未选择频道'))
                    rows = []
                else:
                    self._subtitle.setText(row['name'])
                    rows = [row]
            self.timeline.set_data(rows, None)
            row_h = self.timeline.ROW_HEIGHT * max(1, len(rows)) + 8
            self.timeline.setFixedHeight(row_h)
            if self._mode == MODE_OVERLAY:
                # 覆盖层尽量薄：跟随单行高度
                self._scroll.setFixedHeight(row_h + 2)
            else:
                # 主区形态让滚动区自适应，行数多时纵向滚动
                self._scroll.setMinimumHeight(row_h + 2)
                self._scroll.setMaximumHeight(16777215)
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
