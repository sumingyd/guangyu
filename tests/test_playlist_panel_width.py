"""频道列表面板最小宽度：只能由文字与写死的内边距决定。

历史问题：页签行的最小宽度取的是 QToolButton.sizeHint() 之和，含平台样式的
内边距（Windows 每个按钮约 75px，macOS 的 QMacStyle 更宽），再加上条目数文案，
右侧「频道列表」会被撑到 320~500px，与左侧节目单完全不成比例，并随配置一直
沿用。这里锁住两条：条目数不参与宽度计算；宽度不随 QStyle 的内边距膨胀。
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QToolButton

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
