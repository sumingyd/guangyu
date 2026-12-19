"""主题自带控制条：复用原控制行，保证每套主题只有一条底栏。

原浮动控制面板里的 control_row 已接好播放/进度/音量逻辑，这里只搬家：
* embedded/embedded_combined/embedded_bevel：停靠在主窗口底部；
* overlay/overlay_autohide：浮在视频上，后者自动隐藏；
* floating（classic）：不创建，继续用原浮动控制面板。
"""

from datetime import datetime

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from core.log_manager import global_logger as logger
from ui.styles import AppStyles


def _iter_widgets(layout):
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item is None:
            continue
        widget = item.widget()
        if widget is not None:
            yield widget
        elif item.layout() is not None:
            yield from _iter_widgets(item.layout())


class ThemeControlBar(QFrame):
    def __init__(self, window, style='embedded', height=46, accent=''):
        super().__init__(window)
        self.window = window
        self.setObjectName("themeControlBar")
        self._style = style
        if style.startswith('overlay'):
            # 视频是原生 mpv 子窗口，覆盖式控制条也要原生 + 置顶
            self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
            self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self._accent = accent
        self._attached = False
        self._row_index = -1
        self._dragging = False
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 4, 10, 4)
        outer.setSpacing(2)

        self._info_row = None
        if style == 'embedded_combined':
            self._info_row = QHBoxLayout()
            self._info_row.setSpacing(12)
            self._channel_label = QLabel('')
            self._channel_label.setObjectName("barChannel")
            self._program_label = QLabel('')
            self._program_label.setObjectName("barProgram")
            self._clock_label = QLabel('')
            self._clock_label.setObjectName("barClock")
            self._info_row.addWidget(self._channel_label)
            self._info_row.addWidget(self._program_label, 1)
            self._info_row.addWidget(self._clock_label)
            outer.addLayout(self._info_row)

        self._controls_host = QWidget(self)
        self._controls_host.setObjectName("themeControlRow")
        self._controls_layout = QHBoxLayout(self._controls_host)
        self._controls_layout.setContentsMargins(0, 0, 0, 0)
        self._controls_layout.setSpacing(4)
        outer.addWidget(self._controls_host, 1)

        self._status_label = None
        if style == 'embedded_bevel':
            self._status_label = QLabel('STATUS: PLAYING')
            self._status_label.setObjectName("winampStatus")
            self._status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._controls_layout.addWidget(self._status_label)

        self._panel_buttons = []
        if style == 'embedded':
            self._add_panel_button('playlist', 'list_view', '频道列表')
            self._add_panel_button('epg', 'calendar', '节目单')

        self._info_timer = QTimer(self)
        self._info_timer.setInterval(30000)
        self._info_timer.timeout.connect(self.update_info)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(3000)
        self._hide_timer.timeout.connect(self._maybe_hide)
        self._autohide = style == 'overlay_autohide'
        self.refresh_style()

    # ------------------------------------------------------------------
    def _add_panel_button(self, panel, icon_name, tip):
        btn = QToolButton()
        btn.setObjectName("barPanelButton")
        btn.setToolTip(tip)
        btn.setFixedSize(26, 24)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        path = AppStyles.get_icon(icon_name, AppStyles.get_color('player_panel_text'), 15)
        if path:
            from PySide6.QtGui import QIcon
            btn.setIcon(QIcon(path))
        else:
            btn.setText('☰')
        btn.clicked.connect(lambda: self.window.panel_vis.toggle(panel))
        self._controls_layout.addWidget(btn)
        self._panel_buttons.append(btn)

    # ------------------------------------------------------------------
    def attach_controls(self):
        if self._attached:
            return
        row = getattr(self.window, 'control_row', None)
        floating = getattr(self.window, 'floating_layout', None)
        if row is None or floating is None:
            return
        self._row_index = -1
        for index in range(floating.count()):
            item = floating.itemAt(index)
            if item is not None and item.layout() is row:
                self._row_index = index
                break
        if self._row_index >= 0:
            floating.removeItem(row)
        old_parent = None
        dock = getattr(self.window, 'floating_dock', None)
        if dock is not None:
            old_parent = dock.widget()
        if old_parent is not None:
            for widget in _iter_widgets(row):
                widget.setParent(self._controls_host)
        self._controls_layout.addLayout(row)
        self._attached = True

    def detach_controls(self):
        if not self._attached:
            return
        row = getattr(self.window, 'control_row', None)
        floating = getattr(self.window, 'floating_layout', None)
        dock = getattr(self.window, 'floating_dock', None)
        container = dock.widget() if dock is not None else None
        self._controls_layout.removeItem(row)
        if container is not None:
            for widget in _iter_widgets(row):
                widget.setParent(container)
        if floating is not None and row is not None:
            index = self._row_index if self._row_index >= 0 else floating.count()
            floating.insertLayout(index, row)
        self._attached = False

    # ------------------------------------------------------------------
    def refresh_style(self):
        c = AppStyles._get_colors()
        accent = self._accent or c.get('accent', '#4a9eff')
        text = AppStyles.get_color('player_panel_text')
        radius = 10 if self._style in ('overlay', 'overlay_autohide') else 0
        border = '1px solid %s' % c.get('border_thin', c.get('mid', '#3a3a3a'))
        if self._style == 'embedded_bevel':
            border = '2px solid %s' % accent
        self.setStyleSheet(
            "QFrame#themeControlBar {"
            f" background-color: {c.get('player_panel', c.get('window', '#1e1e1e'))};"
            f" border: {border}; border-radius: {radius}px;"
            "}"
            "QLabel#barChannel {"
            f" color: {accent}; font-size: 15px; font-weight: 700;"
            "}"
            "QLabel#barProgram {"
            f" color: {text}; font-size: 13px;"
            "}"
            "QLabel#barClock {"
            f" color: {text}; font-size: 13px; font-weight: 600;"
            "}"
            "QLabel#winampStatus {"
            f" color: {accent}; font-size: 11px; font-family: monospace; padding-right: 4px;"
            "}"
        )
        if self._style == 'embedded_bevel':
            self.setStyleSheet(self.styleSheet() + (
                "QFrame#themeControlBar QToolButton {"
                f" background-color: {c.get('window', '#1e1e1e')};"
                f" border: 2px outset {accent}; border-radius: 3px;"
                "}"
                "QFrame#themeControlBar QToolButton:pressed { border-style: inset; }"
            ))
        for btn in self._panel_buttons:
            btn.setStyleSheet(AppStyles.player_button_style())

    # ------------------------------------------------------------------
    def update_info(self):
        if self._info_row is None:
            return
        channel = getattr(self.window, 'current_channel', None) or {}
        self._channel_label.setText(channel.get('name', '') or '未选择频道')
        try:
            from ui.epg_timeline_strip import current_program_title
            title = current_program_title(self.window)
        except Exception:
            title = ''
        self._program_label.setText(title or '暂无节目信息')
        self._clock_label.setText(datetime.now().strftime('%H:%M'))

    def set_overlay_geometry(self, x, y, w, h):
        if self._style not in ('overlay', 'overlay_autohide'):
            return
        self.setGeometry(int(x), int(y), int(w), int(h))

    def show_temporarily(self):
        if not self._autohide:
            return
        self.show()
        self.raise_()
        self._hide_timer.start()

    def _maybe_hide(self):
        if self._autohide and not self.underMouse():
            self.hide()

    # ------------------------------------------------------------------
    def eventFilter(self, obj, event):
        if self._autohide and event.type() in (QEvent.Type.MouseMove, QEvent.Type.Enter):
            self.show_temporarily()
        return super().eventFilter(obj, event)

    def enterEvent(self, event):
        self.show_temporarily()
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self._autohide:
            self._hide_timer.start()
        super().leaveEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self._info_row is not None:
            self.update_info()
            self._info_timer.start()
        if self._autohide:
            self._hide_timer.start()

    def hideEvent(self, event):
        self._info_timer.stop()
        super().hideEvent(event)
