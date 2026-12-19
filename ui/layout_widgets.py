"""布局主题专用控件：十尺导航/卡片带/底部信息条/频谱占位。

这些控件只在对应布局主题下创建和显示，不参与其它主题，也不改播放逻辑。
"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QToolButton,
    QVBoxLayout, QWidget,
)

from ui.styles import AppStyles


def _tr(window, key, default):
    try:
        return window.language_manager.tr(key, default)
    except Exception:
        return default


def _text_color():
    return AppStyles.get_color('player_panel_text')


class LayoutTopNav(QWidget):
    """十尺界面的顶部横向导航：大字号、大点击区、强焦点态。"""

    channels_requested = Signal()
    guide_requested = Signal()
    settings_requested = Signal()
    fullscreen_requested = Signal()
    menu_requested = Signal()

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.setObjectName("layoutTopNav")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(64)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 8, 18, 8)
        layout.setSpacing(10)

        title = QLabel("GuangYu")
        title.setObjectName("topNavTitle")
        layout.addWidget(title)
        layout.addSpacing(18)

        self._buttons = []
        for text, signal, key in (
            (_tr(window, 'nav_channels', '频道'), self.channels_requested, 'nav_channels'),
            (_tr(window, 'nav_guide', '节目单'), self.guide_requested, 'nav_guide'),
            (_tr(window, 'nav_settings', '设置'), self.settings_requested, 'nav_settings'),
            (_tr(window, 'nav_fullscreen', '全屏'), self.fullscreen_requested, 'nav_fullscreen'),
        ):
            btn = QToolButton()
            btn.setText(text)
            btn.setObjectName("topNavButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            btn.setMinimumHeight(44)
            btn.setMinimumWidth(96)
            btn.clicked.connect(signal.emit)
            layout.addWidget(btn)
            self._buttons.append(btn)
        layout.addStretch(1)
        # 顶部导航也是菜单入口：保留一个「更多」按钮打开完整应用菜单
        self.menu_button = QToolButton()
        self.menu_button.setObjectName("topNavButton")
        self.menu_button.setText(_tr(window, 'nav_more', '菜单'))
        self.menu_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.menu_button.setMinimumHeight(44)
        self.menu_button.setMinimumWidth(88)
        self.menu_button.clicked.connect(self.menu_requested.emit)
        layout.addWidget(self.menu_button)
        self.refresh_style()

    def refresh_style(self):
        c = AppStyles._get_colors()
        accent = c.get('accent', '#4a9eff')
        text = _text_color()
        self.setStyleSheet(
            "QWidget#layoutTopNav {"
            f" background-color: {c.get('player_panel', c.get('window', '#1e1e1e'))};"
            f" border-bottom: 2px solid {accent};"
            "}"
            "QLabel#topNavTitle {"
            f" color: {accent}; font-size: 24px; font-weight: 700;"
            "}"
            "QToolButton#topNavButton {"
            f" color: {text};"
            " background: transparent; font-size: 18px; font-weight: 600;"
            " border: 2px solid transparent; border-radius: 10px;"
            " padding: 6px 18px;"
            "}"
            "QToolButton#topNavButton:hover, QToolButton#topNavButton:focus {"
            f" color: #ffffff; background-color: {accent}; border-color: {accent};"
            "}"
        )


class LayoutCardBand(QWidget):
    """横向滚动的大卡片内容带，卡片来自当前频道列表（不复制频道数据）。"""

    channel_activated = Signal(dict)

    CARD_WIDTH = 216
    CARD_HEIGHT = 128

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.setObjectName("layoutCardBand")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(self.CARD_HEIGHT + 28)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 6, 14, 6)
        layout.setSpacing(4)

        caption = QLabel(_tr(window, 'card_band_title', '继续观看 / 热门频道'))
        caption.setObjectName("cardBandCaption")
        layout.addWidget(caption)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._container = QWidget()
        self._row = QHBoxLayout(self._container)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(10)
        self._row.addStretch(1)
        self._scroll.setWidget(self._container)
        layout.addWidget(self._scroll, 1)
        self._cards = []
        self.refresh_style()

    def refresh_style(self):
        c = AppStyles._get_colors()
        accent = c.get('accent', '#4a9eff')
        text = _text_color()
        border = c.get('border_thin', c.get('mid', '#3a3a3a'))
        self.setStyleSheet(
            "QWidget#layoutCardBand {"
            f" background-color: {c.get('window', '#1e1e1e')};"
            "}"
            "QLabel#cardBandCaption {"
            f" color: {text}; font-size: 15px; font-weight: 600;"
            "}"
            "QToolButton#channelCard {"
            f" color: {text}; text-align: left;"
            f" background-color: {c.get('player_panel', c.get('window', '#1e1e1e'))};"
            f" border: 2px solid {border}; border-radius: 12px;"
            " padding: 12px; font-size: 16px; font-weight: 600;"
            "}"
            "QToolButton#channelCard:hover, QToolButton#channelCard:focus {"
            f" border-color: {accent}; background-color: {accent}; color: #ffffff;"
            "}"
        )

    def set_channels(self, channels, current_name=''):
        for card in self._cards:
            self._row.removeWidget(card)
            card.deleteLater()
        self._cards = []
        for channel in channels:
            name = channel.get('name', '') or _tr(self.window, 'unnamed', '未命名')
            group = channel.get('group', '') or ''
            chno = channel.get('tvg_chno', '') or ''
            prefix = f"{chno}  " if chno else ''
            card = QToolButton()
            card.setObjectName("channelCard")
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            card.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            card.setFixedSize(self.CARD_WIDTH, self.CARD_HEIGHT)
            suffix = '  ● 正在播放' if name == current_name else ''
            card.setText(f"{prefix}{name}\n{group}{suffix}")
            card.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            card.clicked.connect(lambda checked=False, ch=channel: self.channel_activated.emit(ch))
            self._row.insertWidget(self._row.count() - 1, card)
            self._cards.append(card)
        self.refresh_style()


class LayoutInfoBar(QFrame):
    """十尺界面底部信息条：频道、当前节目、时间。"""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.setObjectName("layoutInfoBar")
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        # 纯展示信息条：不能拦截视频区鼠标（尤其 Windows 原生子窗口）
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedHeight(54)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 4, 16, 4)
        layout.setSpacing(14)

        self._channel = QLabel('')
        self._channel.setObjectName("infoBarChannel")
        layout.addWidget(self._channel)
        self._program = QLabel('')
        self._program.setObjectName("infoBarProgram")
        layout.addWidget(self._program, 1)
        self._clock = QLabel('')
        self._clock.setObjectName("infoBarClock")
        layout.addWidget(self._clock)

        self._timer = QTimer(self)
        self._timer.setInterval(30000)
        self._timer.timeout.connect(self.update_info)
        self.refresh_style()

    def refresh_style(self):
        c = AppStyles._get_colors()
        accent = c.get('accent', '#4a9eff')
        text = _text_color()
        self.setStyleSheet(
            "QFrame#layoutInfoBar {"
            f" background-color: {c.get('player_panel', c.get('window', '#1e1e1e'))};"
            f" border-top: 1px solid {c.get('border_thin', c.get('mid', '#3a3a3a'))};"
            "}"
            "QLabel#infoBarChannel {"
            f" color: {accent}; font-size: 18px; font-weight: 700;"
            "}"
            "QLabel#infoBarProgram {"
            f" color: {text}; font-size: 15px;"
            "}"
            "QLabel#infoBarClock {"
            f" color: {text}; font-size: 16px; font-weight: 600;"
            "}"
        )

    def update_info(self):
        import datetime
        channel = getattr(self.window, 'current_channel', None) or {}
        name = channel.get('name', '') or _tr(self.window, 'no_channel_selected', '未选择频道')
        self._channel.setText(name)
        try:
            from ui.epg_timeline_strip import current_program_title
            title = current_program_title(self.window)
        except Exception:
            title = ''
        self._program.setText(title or _tr(self.window, 'no_program', '暂无节目信息'))
        self._clock.setText(datetime.datetime.now().strftime('%H:%M'))

    def showEvent(self, event):
        super().showEvent(event)
        self.update_info()
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)


class SpectrumPlaceholder(QWidget):
    """Winamp 风格的状态/频谱占位：静态柱状图，不接真实音频分析。"""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.setObjectName("spectrumPlaceholder")
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        # 纯装饰频谱：鼠标穿透，避免盖住控制条/视频
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setMinimumHeight(34)
        self.setMaximumHeight(42)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        green = QColor('#39ff6a')
        dim = QColor('#1f7a3d')
        rect = self.rect()
        bars = max(8, rect.width() // 9)
        bar_w = max(2, rect.width() // bars - 2)
        heights = [0.35, 0.6, 0.45, 0.8, 0.5, 0.9, 0.65, 0.4, 0.75, 0.55,
                   0.85, 0.3, 0.7, 0.95, 0.45, 0.6]
        baseline = rect.bottom() - 4
        for i in range(bars):
            ratio = heights[i % len(heights)]
            h = int((rect.height() - 10) * ratio)
            x = 4 + i * (bar_w + 2)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(green if i % 3 else dim)
            painter.drawRect(x, baseline - h, bar_w, h)
        painter.setPen(QPen(QColor('#8affb0')))
        font = QFont()
        font.setPixelSize(10)
        painter.setFont(font)
        painter.drawText(rect.adjusted(6, 0, -6, 0),
                         Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                         'SPECTRUM')
        painter.end()
