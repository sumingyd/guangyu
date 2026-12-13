"""频道列表面板最小宽度：只能由文字与写死的内边距决定。

历史问题：页签行的最小宽度取的是 QToolButton.sizeHint() 之和，含平台样式的
内边距（Windows 每个按钮约 75px，macOS 的 QMacStyle 更宽），再加上条目数文案，
右侧「频道列表」会被撑到 320~500px，与左侧节目单完全不成比例，并随配置一直
沿用。这里锁住四条：条目数不参与宽度计算；宽度不随 QStyle 的内边距膨胀；
页签行不参与容器 sizeHint；无配置文件的首次启动就是基准宽度。
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QDockWidget, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from mixins.playlist_panel_mixin import PlaylistPanelMixin

_APP_REF = QApplication.instance() or QApplication([])

_BUTTON_QSS = """
QToolButton {
    border: 2px solid transparent;
    padding: 1px 3px;
    font-size: 11px;
}
"""


class _Host(PlaylistPanelMixin):
    """只借用宽度计算，不需要完整的播放器窗口。"""


def _buttons(labels, counts=()):
    buttons = []
    pixmap = QPixmap(28, 28)
    for index, label in enumerate(labels):
        button = QToolButton()
        button.setStyleSheet(_BUTTON_QSS)
        button.setIcon(QIcon(pixmap))
        button.setIconSize(QSize(14, 14))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setFixedHeight(20)
        button._gy_base_label = label
        button.setText(f"{label} {counts[index]}" if counts else label)
        buttons.append(button)
    return buttons


def test_tab_row_width_ignores_channel_counts():
    """条目数只是辅助信息，不能让面板最小宽度跟着涨。"""
    labels = ["订阅", "本地", "收藏", "历史"]
    plain = PlaylistPanelMixin._playlist_tab_row_width(_Host(), _buttons(labels))
    counted = PlaylistPanelMixin._playlist_tab_row_width(
        _Host(), _buttons(labels, counts=(3200, 1288, 46, 512)))
    assert plain == counted


def test_tab_row_width_does_not_use_style_size_hint():
    """计算结果必须明显小于 QToolButton.sizeHint() 之和（后者含平台样式内边距）。"""
    buttons = _buttons(["订阅", "本地", "收藏", "历史"])
    row_width = PlaylistPanelMixin._playlist_tab_row_width(_Host(), buttons)
    hint_width = sum(button.sizeHint().width() for button in buttons) + 3 * 2
    assert row_width < hint_width
    # 四个两字页签在标准字号下不应超过默认面板宽度，否则又会被撑宽
    assert row_width + 16 < 280


class _PanelHost(QWidget, PlaylistPanelMixin):
    """跑真实的页签构建与宽度逻辑，不需要完整的播放器窗口。"""

    def __init__(self):
        super().__init__()
        self.playlist_layout = QVBoxLayout(self)
        self.playlist_dock = None
        self._playlist_tab_btns = []
        self._sub_channels = []
        self._local_channels = []
        self.favorites_ctrl = None

    def _switch_playlist_tab(self, index):
        self._switched_tab = index


def _tr(key, default=None):
    return default if default is not None else key


def _build_playlist_dock(host):
    """按 _create_playlist_panel 的顺序搭 dock：容器 -> 最小宽度 -> 基准宽度 -> 浮动。"""
    container = QWidget()
    layout = QVBoxLayout(container)
    layout.setContentsMargins(8, 8, 8, 8)
    layout.addLayout(host.playlist_layout.takeAt(0).layout())
    container.setMinimumWidth(host._playlist_panel_content_min_width())

    dock = QDockWidget(_tr("channel_list", "Channel List"))
    dock.setWidget(container)
    dock.setMinimumWidth(container.minimumWidth())
    dock.setMaximumWidth(600)
    host.playlist_dock = dock
    host._apply_playlist_panel_base_width(dock)
    dock.setFloating(True)
    dock.show()
    QApplication.processEvents()
    return dock


def test_tab_row_does_not_drive_container_size_hint():
    """页签按钮横向不参与 sizeHint：行宽只剩按钮间距。"""
    host = _PanelHost()
    host._create_playlist_tab_buttons(_tr)
    row = host.playlist_layout.itemAt(0).layout()
    buttons = host._playlist_tab_btns

    assert all(
        button.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Ignored
        for button in buttons)
    # 只剩 3 个按钮间距；若按 QToolButton.sizeHint() 会是 300px 上下
    assert row.sizeHint().width() <= 3 * host._TAB_ROW_GAP
    assert sum(button.sizeHint().width() for button in buttons) > 250


def test_clean_install_first_show_uses_base_width():
    """无配置文件：首次显示宽度就是基准值，加条目数不会被撑宽或夹大。"""
    host = _PanelHost()
    host._create_playlist_tab_buttons(_tr)
    dock = _build_playlist_dock(host)

    assert dock.width() == host._PLAYLIST_PANEL_WIDTH
    assert dock.width() == 280
    assert dock.minimumWidth() <= 280

    # 频道数据到位后页签带上条目数
    host._sub_channels = ["频道"] * 3200
    host._local_channels = ["频道"] * 1288
    host._update_playlist_tab_counts()
    QApplication.processEvents()

    assert "3200" in host._playlist_tab_btns[0].text()
    assert dock.width() == 280
    assert dock.minimumWidth() <= 280
    # 页签文字（含英文长标签）再宽也不能把面板最小宽度顶到基准值之上
    assert host._playlist_panel_content_min_width() <= host._PLAYLIST_PANEL_WIDTH

    dock.close()
