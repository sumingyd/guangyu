"""桌面端界面层审查修复的回归测试（offscreen）。

覆盖：QMessageBox 应用级样式、字号兜底不撑高非文本控件、返回上个频道
按当前页签解析、打开视频过滤器语义、托盘隐藏非模态工具窗。
"""

import os
import re

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QDialog, QLabel, QListWidget, QListWidgetItem, QMainWindow,
    QProgressBar,
)

_APP_REF = None


@pytest.fixture(scope="module")
def qapp():
    global _APP_REF
    _APP_REF = QApplication.instance() or QApplication([])
    return _APP_REF


def test_message_box_style_has_background_and_text(qapp):
    from ui.styles import AppStyles

    AppStyles.set_color_mode("dark")
    style = AppStyles.message_box_style()
    colors = AppStyles._get_colors()
    assert "QMessageBox" in style
    assert f"background-color: {colors['player_panel']}" in style
    assert "QMessageBox QLabel" in style
    assert f"color: {colors['window_text']}" in style
    AppStyles.set_color_mode("dark")


def test_relax_fixed_metrics_skips_progress_bar(qapp):
    from ui import typography

    typography.set_display("large", 150)
    try:
        root = QLabel("root")
        bar = QProgressBar(root)
        bar.setFixedHeight(4)
        text = QLabel("x", root)
        text.setFixedHeight(4)
        typography.relax_fixed_metrics(root)
        # 非文本控件保持 4px，文本控件按字号放宽
        assert bar.minimumHeight() == 4
        assert bar.maximumHeight() == 4
        assert text.maximumHeight() == 16777215
        assert text.minimumHeight() > 4
    finally:
        typography.set_display("standard", 100)


class _BackHost:
    def __init__(self):
        self._previous_channel = {"url": "u2"}
        self.sub_channel_list = QListWidget()
        self.local_channel_list = QListWidget()
        self.fav_channel_list = QListWidget()
        self.history_channel_list = QListWidget()
        self.channel_list = self.sub_channel_list  # 收藏页签不会更新它
        self.active_channel_list = self.local_channel_list
        self._sub_channels = [{"url": "u1"}]
        self._local_channels = [{"url": "u2"}]
        for i in range(2):
            item = QListWidgetItem(str(i))
            item.setData(Qt.ItemDataRole.UserRole, i)
            self.local_channel_list.addItem(item)
        self.selected = None

    def select_channel(self, item, source_list=None):
        self.selected = (self.local_channel_list.row(item), source_list is self.local_channel_list)


def test_previous_channel_uses_active_local_list(qapp):
    from mixins.channel_browser_mixin import ChannelBrowserMixin

    host = _BackHost()
    ChannelBrowserMixin.switch_to_previous_channel(host)
    assert host.selected == (0, True)
    assert host._previous_channel is None


def test_previous_channel_uses_favorites_service(qapp):
    from mixins.channel_browser_mixin import ChannelBrowserMixin

    class _Service:
        def get_favorites(self):
            return [{"url": "f1"}, {"url": "f2"}]

        def get_play_history(self):
            return []

    class _FavoritesCtrl:
        _service = _Service()

        def __init__(self):
            self.called = None

        def on_favorite_item_clicked(self, item):
            self.called = item.data(Qt.ItemDataRole.UserRole)

    host = _BackHost()
    host.active_channel_list = host.fav_channel_list
    host._previous_channel = {"url": "f2"}
    for i in range(2):
        item = QListWidgetItem(str(i))
        item.setData(Qt.ItemDataRole.UserRole, i)
        host.fav_channel_list.addItem(item)
    host.favorites_ctrl = _FavoritesCtrl()

    ChannelBrowserMixin.switch_to_previous_channel(host)
    assert host.favorites_ctrl.called == 1
    assert host.selected is None


def test_video_open_filter_modes_are_distinct(qapp):
    from ui.dialogs.video_open_dialog import VideoOpenDialog, _VIDEO_EXTS, _AUDIO_EXTS

    dialog = VideoOpenDialog(None)
    try:
        dialog._on_filter_changed(0)
        assert (dialog._media_only, dialog._show_video_only, dialog._show_audio_only) == (True, False, False)
        dialog._on_filter_changed(1)
        assert (dialog._media_only, dialog._show_video_only, dialog._show_audio_only) == (False, True, False)
        dialog._on_filter_changed(2)
        assert (dialog._media_only, dialog._show_video_only, dialog._show_audio_only) == (False, False, True)
        dialog._on_filter_changed(3)
        assert (dialog._media_only, dialog._show_video_only, dialog._show_audio_only) == (False, False, False)
        assert ".mp4" in _VIDEO_EXTS and ".mp3" in _AUDIO_EXTS
    finally:
        dialog.close()


class _TrayHost(QMainWindow):
    pass


def test_tray_hides_and_restores_non_modal_dialogs(qapp, monkeypatch):
    from mixins.app_services_mixin import AppServicesMixin

    class _Host(AppServicesMixin, _TrayHost):
        pass

    host = _Host()
    tool = QDialog(host)
    tool.show()
    modal = QDialog(host)
    modal.setModal(True)
    modal.show()
    qapp.processEvents()

    host._hide_tray_tool_windows()
    assert tool.isHidden()
    assert modal.isVisible()  # 模态窗不归托盘流程处理

    host._restore_tray_tool_windows()
    assert tool.isVisible()

    modal.close()
    tool.close()
    host.close()


def test_close_confirm_checked_indicator_has_image():
    from ui.styles import AppStyles

    style = AppStyles.close_confirm_dialog_style()
    block = re.search(r"QCheckBox::indicator:checked\s*\{[^}]*\}", style)
    assert block is not None
    assert "image: url(" in block.group(0)


def test_dialog_hover_sets_readable_text_color():
    from ui.styles import AppStyles

    style = AppStyles.close_confirm_dialog_style()
    hover = re.search(r"QPushButton:hover\s*\{[^}]*\}", style)
    assert hover is not None
    assert "color:" in hover.group(0)
