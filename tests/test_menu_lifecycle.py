"""菜单栏重建后的 Qt 对象生命周期测试。

macOS 上启动期菜单栏会被重新挂到主容器，切换语言也会整块重建菜单；
旧实现把 QMenu 缓存在 window.recent_menu 里，重建后继续 clear() 会抛
RuntimeError（Internal C++ object already deleted）。这里用 offscreen
环境确定性地销毁旧菜单/菜单栏，验证修复后能重新解析或重建，且条目正确。
"""

import os
import gc

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from unittest.mock import MagicMock

import pytest
import shiboken6
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QMainWindow

from controllers.ui_controller import UIController
from mixins.channel_browser_mixin import ChannelBrowserMixin

# 模块级强引用：PySide6 在 Python 包装对象被回收时会销毁底层 QApplication
_APP_REF = QApplication.instance() or QApplication([])

RECENT_FILES = ["/media/a.mkv", "/media/b.mp4"]


class _FakeLanguageManager:
    def __init__(self):
        self.current_language = "zh"

    def tr(self, key, default=""):
        return default


class _FakeThemeManager:
    def get_available_color_modes(self):
        return ["dark", "light"]

    def get_color_mode(self):
        return "dark"

    def get_available_visual_styles(self):
        return ["default"]

    def get_visual_style(self):
        return "default"


class _FakeConfigManager:
    def get_value(self, *args, **kwargs):
        return "INFO"

    def set_value(self, *args, **kwargs):
        pass

    def save_config(self):
        pass


class _MenuWindow(QMainWindow, ChannelBrowserMixin):
    """只保留菜单相关依赖的最小窗口，避免拉起完整播放器。

    不提供 _main_container/main_layout：PySide6 6.7 在本机 offscreen 下
    对"已挂进布局的菜单栏"做 removeWidget/setParent 会崩溃（与本次修复无关），
    菜单生命周期本身不依赖布局，因此测试里保持菜单栏独立存在。
    """

    def __init__(self, recent_files):
        super().__init__()
        self._main_container = None
        self.main_layout = None
        self.language_manager = _FakeLanguageManager()
        self.config = MagicMock()
        self.config.load_recent_files.return_value = list(recent_files)
        self._theme_manager = _FakeThemeManager()
        self._custom_menu_bar = None
        self.recent_menu = None
        self._global_search_shortcut = None
        self._redo_shortcut = None
        self.epg_visible = False
        self.playlist_visible = False
        self.floating_panel_visible = False
        self._osd_visible = False
        self.ui_ctrl = UIController(self)

    def __getattr__(self, name):
        # 菜单构建会引用大量与菜单无关的窗口能力（播放控制、面板开关等），
        # 测试里统一给可调用的替身，避免为每个方法写样板。
        if name.startswith("__"):
            raise AttributeError(name)
        value = MagicMock(name=name)
        setattr(self, name, value)
        return value

    def setup_menu_bar(self, skip_recent_files=False):
        self.ui_ctrl.setup_menu_bar(skip_recent_files)


def _is_bound_to_menu_bar(window, menu) -> bool:
    """菜单是否仍挂在当前菜单栏的某个子菜单下。"""
    menu_bar = window._custom_menu_bar
    if menu_bar is None or not shiboken6.isValid(menu_bar):
        return False
    for top_action in menu_bar.actions():
        top_menu = top_action.menu()
        if top_menu is None or not shiboken6.isValid(top_menu):
            continue
        for sub_action in top_menu.actions():
            if sub_action.menu() is menu:
                return True
    return False


def _action_texts(menu):
    return [action.text() for action in menu.actions()]


def _process_deferred_deletes():
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_menu_bar_is_attached_before_menus_are_built(menu_window, monkeypatch):
    """菜单栏必须先挂进布局再创建菜单，否则 macOS 上换父对象会销毁新建菜单。"""
    calls = []
    controller = menu_window.ui_ctrl
    original_attach = controller._attach_menu_bar
    original_add = controller._add_submenu

    def _record_attach(menu_bar):
        calls.append("attach")
        return original_attach(menu_bar)

    def _record_add(parent_menu, title):
        calls.append("add_submenu")
        return original_add(parent_menu, title)

    monkeypatch.setattr(controller, "_attach_menu_bar", _record_attach)
    monkeypatch.setattr(controller, "_add_submenu", _record_add)

    controller.setup_menu_bar(skip_recent_files=True)

    assert calls[0] == "attach"
    assert "add_submenu" in calls


@pytest.fixture
def menu_window(monkeypatch):
    # 避免读真实用户配置（菜单里的日志等级项会访问 ConfigManager）
    monkeypatch.setattr("core.config_manager.ConfigManager", _FakeConfigManager)
    window = _MenuWindow(RECENT_FILES)
    try:
        yield window
    finally:
        window.close()


def test_menus_survive_garbage_collection(menu_window):
    """addMenu(str) 返回的 QMenu 是 Python 侧持有：GC 后 C++ 对象会被销毁。

    这与 macOS 启动期崩溃一致——菜单创建后函数返回，引用消失，随后一次
    垃圾回收就会把 QMenu 连同子菜单删掉。显式指定父菜单后必须能存活。
    """
    menu_window.setup_menu_bar(skip_recent_files=True)
    gc.collect()

    menu = menu_window.recent_menu
    assert shiboken6.isValid(menu)
    assert _is_bound_to_menu_bar(menu_window, menu)


def test_startup_update_recovers_when_recent_menu_destroyed(menu_window):
    """启动路径：旧 QMenu 被 Qt 销毁后，更新最近打开不应抛 RuntimeError。"""
    menu_window.setup_menu_bar(skip_recent_files=True)
    stale_menu = menu_window.recent_menu
    assert stale_menu is not None and shiboken6.isValid(stale_menu)

    # 模拟 macOS 上菜单栏换父对象后旧子菜单的 C++ 对象被销毁
    shiboken6.delete(stale_menu)
    assert not shiboken6.isValid(stale_menu)

    menu_window.update_recent_files_menu()

    menu = menu_window.recent_menu
    assert shiboken6.isValid(menu)
    assert menu is not stale_menu
    assert _is_bound_to_menu_bar(menu_window, menu)
    assert _action_texts(menu) == RECENT_FILES


def test_update_rebuilds_menu_bar_when_it_was_destroyed(menu_window):
    """菜单栏本身失效时也要能重建，而不是对旧对象调用方法。"""
    menu_window.setup_menu_bar(skip_recent_files=True)
    stale_bar = menu_window._custom_menu_bar
    shiboken6.delete(stale_bar)

    menu_window.update_recent_files_menu()

    assert shiboken6.isValid(menu_window._custom_menu_bar)
    assert menu_window._custom_menu_bar is not stale_bar
    assert _is_bound_to_menu_bar(menu_window, menu_window.recent_menu)
    assert _action_texts(menu_window.recent_menu) == RECENT_FILES


def test_second_setup_keeps_recent_menu_live(menu_window):
    """切语言等二次重建后，缓存的 recent_menu 必须指向新菜单。"""
    menu_window.setup_menu_bar(skip_recent_files=True)
    first_menu = menu_window.recent_menu

    menu_window.setup_menu_bar(skip_recent_files=True)
    second_menu = menu_window.recent_menu

    assert shiboken6.isValid(second_menu)
    assert second_menu is not first_menu

    _process_deferred_deletes()
    assert not shiboken6.isValid(first_menu)

    menu_window.update_recent_files_menu()
    assert _is_bound_to_menu_bar(menu_window, menu_window.recent_menu)
    assert _action_texts(menu_window.recent_menu) == RECENT_FILES


def test_setup_without_skip_populates_recent_files(menu_window):
    """非 skip 路径（切语言）重建后应直接填充「最近打开」。"""
    menu_window.setup_menu_bar()

    menu = menu_window.recent_menu
    assert shiboken6.isValid(menu)
    assert _is_bound_to_menu_bar(menu_window, menu)
    assert _action_texts(menu) == RECENT_FILES


def test_cached_menu_actions_are_rebound_on_rebuild(menu_window):
    """菜单栏重建后，其他缓存的 QAction 也要指向当前菜单里的新对象。"""
    menu_window.setup_menu_bar(skip_recent_files=True)
    first_epg_action = menu_window._epg_menu_action
    menu_window.setup_menu_bar(skip_recent_files=True)

    epg_action = menu_window._epg_menu_action
    assert shiboken6.isValid(epg_action)
    assert epg_action is not first_epg_action

    view_menu = next(
        (action.menu() for action in menu_window._custom_menu_bar.actions()
         if action.menu() is not None and action.menu().title() == "View"),
        None,
    )
    assert view_menu is not None
    assert epg_action in view_menu.actions()


def test_macos_rebuild_path_does_not_raise(menu_window, monkeypatch):
    """macOS 专属的菜单后处理在二次重建后仍应正常执行。"""
    monkeypatch.setattr("controllers.ui_controller.is_macos", lambda: True)
    menu_window.setup_menu_bar(skip_recent_files=True)
    menu_window.setup_menu_bar()

    menu = menu_window.recent_menu
    assert shiboken6.isValid(menu)
    assert _is_bound_to_menu_bar(menu_window, menu)
    assert _action_texts(menu) == RECENT_FILES
