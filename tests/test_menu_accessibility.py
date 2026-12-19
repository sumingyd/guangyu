"""菜单可读性与启动主题回退（纯逻辑 + offscreen）。

锁定三件事：
1. 所有配色模式 × 视觉风格下，菜单正文/禁用/选中态对比度 >= 4.5:1；
2. 自绘标题栏/顶部导航弹出的系统菜单也套用主题 QSS，不会白底白字；
3. `--theme classic` 与坏主题回退的解析逻辑正确。
"""

import importlib.util

import pytest

from tests.qt_stub import qt_is_stub

if qt_is_stub():
    pytest.skip("当前使用 PySide6 替身，跳过菜单样式测试", allow_module_level=True)
if importlib.util.find_spec("PySide6.QtWidgets") is None:
    pytest.skip("未安装 PySide6，跳过菜单样式测试", allow_module_level=True)

from PySide6.QtWidgets import QApplication, QMainWindow, QMenuBar  # noqa: E402

from ui.layout_themes import available_layout_themes  # noqa: E402
from ui.styles import AppStyles  # noqa: E402
from ui.theme_startup import (  # noqa: E402
    parse_theme_argument, resolve_startup_theme, strip_theme_argument,
)


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _restore_style():
    mode = AppStyles._color_mode
    style = AppStyles._visual_style
    yield
    AppStyles.set_color_mode(mode)
    AppStyles.set_visual_style(style)


@pytest.mark.parametrize('mode', ['dark', 'light'])
def test_all_themes_menu_contrast_at_least_4_5(qapp, mode):
    AppStyles.set_color_mode(mode)
    for spec in available_layout_themes():
        for visual in AppStyles.AVAILABLE_VISUAL_STYLES:
            AppStyles.set_visual_style(visual)
            palette = AppStyles.menu_palette()
            label = f'{spec.id}/{mode}/{visual}'
            assert palette['text_ratio'] >= 4.5, (label, palette)
            assert palette['disabled_ratio'] >= 4.5, (label, palette)
            assert palette['selected_ratio'] >= 4.5, (label, palette)
            assert palette['mark_ratio'] >= 4.5, (label, palette)
            assert palette['menu_text'] != palette['menu_bg'], label
            assert AppStyles.menu_contrast_ok(), label


def test_contrast_fallback_uses_safe_black_or_white():
    fg, ratio, fixed = AppStyles._ensure_readable('#777777', '#777777')
    assert fixed is True
    assert fg in ('#000000', '#ffffff')
    assert ratio >= 4.5


def test_menu_qss_covers_all_states():
    AppStyles.set_color_mode('dark')
    AppStyles.set_visual_style('flat')
    qss = AppStyles.player_menu_bar_style()
    for token in ('QMenuBar {', 'background-color', 'QMenuBar::item:selected',
                  'QMenuBar::item:disabled', 'QMenu {', 'QMenu::item:selected',
                  'QMenu::item:disabled', 'QMenu::separator',
                  'QMenu::indicator:checked', 'QMenu::right-arrow', 'QToolBar'):
        assert token in qss, token
    common = AppStyles.common_menu_style()
    assert 'background-color' in common and 'QMenu::item:disabled' in common


def test_build_system_menu_applies_theme(qapp):
    from ui.window_chrome import build_system_menu

    window = QMainWindow()
    bar = QMenuBar(window)
    window.setMenuBar(bar)
    file_menu = bar.addMenu('文件')
    file_menu.addAction('打开')
    window._custom_menu_bar = bar

    menu = build_system_menu(window)
    assert 'background-color' in menu.styleSheet()
    assert 'QMenu {' in menu.styleSheet()
    submenus = []
    for action in menu.actions():
        submenu = action.menu()
        if submenu is not None:
            submenus.append(submenu)
    assert submenus, '系统菜单应包含应用菜单克隆'
    for submenu in submenus:
        assert 'background-color' in submenu.styleSheet()
        assert 'QMenu {' in submenu.styleSheet()


def test_theme_argument_parsing_and_stripping():
    assert parse_theme_argument(['--theme', 'classic', 'a.m3u']) == 'classic'
    assert parse_theme_argument(['--theme=winamp']) == 'winamp'
    assert parse_theme_argument(['a.m3u']) == ''
    assert strip_theme_argument(['--theme', 'classic', 'a.m3u']) == ['a.m3u']
    assert strip_theme_argument(['--theme=classic', 'a.m3u']) == ['a.m3u']


def test_resolve_startup_theme_cases():
    valid = {'classic', 'winamp'}
    assert resolve_startup_theme('winamp', 'classic', valid) == ('classic', 'override')
    assert resolve_startup_theme('winamp', '', valid) == ('winamp', 'saved')
    assert resolve_startup_theme('bad-id', '', valid) == ('classic', 'invalid-saved')
    assert resolve_startup_theme('winamp', 'bad-id', valid) == ('classic', 'invalid-override')
    assert resolve_startup_theme('', '', valid) == ('classic', 'default')


class _FakeFacade:
    def __init__(self):
        self.values = {}

    def get_value(self, section, key, default=None):
        return self.values.get((section, key), default)

    def set_value(self, section, key, value):
        self.values[(section, key)] = value

    def save_config(self):
        return True

    def _parse_bool(self, value):
        return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def test_layout_theme_raw_read_write_and_bad_value():
    from core.stores.window_layout_store import WindowLayoutStore

    facade = _FakeFacade()
    store = WindowLayoutStore(facade)
    store.save_layout_theme('winamp')
    assert store.load_layout_theme_raw() == 'winamp'
    assert store.load_layout_theme() == 'winamp'

    facade.set_value('Layout', 'current_theme', 'not-a-theme')
    assert store.load_layout_theme_raw() == 'not-a-theme'
    assert store.load_layout_theme() == 'classic'

    store.save_layout_theme('classic')
    assert store.load_layout_theme_raw() == 'classic'
