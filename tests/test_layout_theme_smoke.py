"""窗口级主题冒烟：在独立进程里真实构建主窗口，逐套切换全部布局主题。

为什么用子进程：完整 IPTVPlayer 的析构会连带 mpv / 原生视频窗口一起销毁，
如果在 pytest 主进程里跑，随后依赖 Qt 的其它测试会偶发段错误。子进程跑完
直接退出，既不污染进程级 Qt 状态，也能真实验证「启动 + 切主题 + 开关面板」。

本轮验收的是窗口级皮肤，逐套断言：
* 无边框标志与主题规格一致，原生主题不带 FramelessWindowHint；
* 无边框主题有自绘标题栏、拖动区与最小化/最大化/关闭按钮；
* 菜单、状态栏按主题切换（经典菜单栏 / 汉堡 / 顶部导航 / 隐藏 / 自绘）；
* 每套主题只有一条控制条，旧悬浮底栏在主题自带控制条时必须隐藏；
* PotPlayer 默认右侧 320px 页签侧栏、Kodi 无重复底栏、TiviMate 节目单面积大于视频、
  Winamp 有独立播放列表窗；
* 原生外壳兼容开关可来回切换。
"""

import importlib.util
import os
import subprocess
import sys

import pytest

from tests.qt_stub import qt_is_stub

if qt_is_stub():
    pytest.skip("当前使用 PySide6 替身，跳过依赖真实 Qt 的布局冒烟测试", allow_module_level=True)

if importlib.util.find_spec("PySide6.QtWidgets") is None:
    pytest.skip("未安装 PySide6，跳过布局冒烟测试", allow_module_level=True)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_SMOKE_SCRIPT = r'''
import os
import tempfile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
home = tempfile.mkdtemp(prefix='gy_chrome_smoke_')
os.environ['HOME'] = home
os.environ['XDG_CONFIG_HOME'] = os.path.join(home, '.config')
os.environ['XDG_CACHE_HOME'] = os.path.join(home, '.cache')
# Windows 下配置写在 %APPDATA%，一起重定向，避免冒烟测试写坏真实配置
os.environ['APPDATA'] = os.path.join(home, 'appdata')
os.environ['LOCALAPPDATA'] = os.path.join(home, 'localappdata')
os.makedirs(os.environ['APPDATA'], exist_ok=True)
os.makedirs(os.environ['LOCALAPPDATA'], exist_ok=True)

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget
app = QApplication.instance() or QApplication([])

import pyqt_player
from pyqt_player import IPTVPlayer
from ui.window_chrome import SimpleTitleBar
from ui.theme_control_bar import ThemeControlBar

# 拦截启动期的联网/后台任务，冒烟只关心界面结构
for name in ('_check_for_updates_async', '_auto_start_server', 'start_subscription_timers'):
    if hasattr(IPTVPlayer, name):
        setattr(IPTVPlayer, name, lambda self, *a, **k: None)

window = IPTVPlayer()
app.processEvents()
engine = window.layout_engine
assert engine is not None, '布局主题引擎未初始化'
# 真实运行时首帧定位只做一次；冒烟直接标记完成，避免启动延迟覆盖主题默认值
window._initial_position_fixed = True

# 注入几个频道，让卡片带/多频道时间轴有真实行数据
channels = [{
    'name': f'测试频道{i}', 'url': f'http://example.invalid/{i}', 'group': '测试分组',
    'tvg_id': f'test{i}', 'tvg_chno': str(i + 1), 'logo': '', '_all_tags': {},
    '_raw_extinf': f'#EXTINF:-1,测试频道{i}',
} for i in range(5)]
store = getattr(window.channel_model, '_channel_store', None)
if store is not None:
    store.replace_all(channels)
    store.rebuild()
app.processEvents()


def is_frameless():
    return bool(window.windowFlags() & Qt.WindowType.FramelessWindowHint)


def visible(widget):
    return widget is not None and widget.isVisible()


def count_control_bars():
    """主题控制条 + 旧悬浮底栏，同一时刻必须只有一条。"""
    return int(visible(engine.control_bar)) + int(visible(window.floating_dock))


def switch(theme_id):
    window.set_layout_theme(theme_id)
    app.processEvents(); app.processEvents()
    assert engine.current_theme == theme_id, (engine.current_theme, theme_id)
    return engine.spec


def assert_titlebar_contract(spec):
    bar = engine.chrome.titlebar
    assert isinstance(bar, SimpleTitleBar), spec.id
    assert type(bar).mousePressEvent is not QWidget.mousePressEvent, '标题栏必须有拖动区'
    for attr in ('min_button', 'max_button', 'close_button', 'title_label'):
        widget = getattr(bar, attr)
        assert widget is not None, f'{spec.id} 缺少 {attr}'
    # 菜单栏隐藏的主题必须从标题栏汉堡按钮进入菜单，否则没有任何入口
    if spec.menu_style in ('hamburger', 'hidden'):
        assert bar.menu_button is not None, f'{spec.id} 缺少汉堡菜单按钮'
        if bar.isVisible():
            assert bar.menu_button.isVisible()
    else:
        assert bar.menu_button is None or not bar.menu_button.isVisible()
    if spec.titlebar == 'custom_autohide':
        assert not bar.isVisible(), '自动隐藏标题栏不应常驻'
    else:
        assert bar.isVisible(), f'{spec.id} 自绘标题栏应可见'
        assert bar.min_button.isVisible() and bar.max_button.isVisible()
        assert bar.close_button.isVisible()


def assert_menu_and_status(spec):
    menubar = getattr(window, '_custom_menu_bar', None)
    native_status = window.statusBar()
    if spec.menu_style == 'classic':
        assert visible(menubar), '经典主题应显示菜单栏'
    else:
        assert not visible(menubar), f'{spec.id} 不应显示经典菜单栏'
    if spec.statusbar_style == 'native':
        assert visible(native_status), '原生状态栏应可见'
        assert not visible(engine.chrome.statusbar)
    elif spec.statusbar_style == 'custom':
        assert not visible(native_status), '自绘状态栏时原生状态栏应隐藏'
        assert visible(engine.chrome.statusbar), '自绘状态栏应可见'
    else:
        assert not visible(native_status), '隐藏状态栏主题不应显示原生状态栏'
        assert not visible(engine.chrome.statusbar)


def assert_single_control_bar(spec):
    assert count_control_bars() == 1, f'{spec.id} 底栏数量={count_control_bars()}'
    if spec.control_style == 'floating':
        assert engine.control_bar is None
        assert visible(window.floating_dock)
    else:
        assert isinstance(engine.control_bar, ThemeControlBar)
        assert not visible(window.floating_dock), f'{spec.id} 旧悬浮底栏应隐藏'
        host = engine.control_bar.findChild(QWidget, 'themeControlRow')
        assert host is not None, '主题控制条应承载原控制行'
        assert host.layout() is not None and host.layout().indexOf(window.control_row) >= 0, \
            '控制行应已搬入主题控制条'


# --- 逐套主题：窗口外壳、标题栏、菜单、状态栏、控制条、面板默认形态 ---
first_pass = {}
for theme_id in ('classic', 'potplayer', 'mediacenter', 'minimal',
                 'tivimate', 'kodi', 'winamp'):
    spec = switch(theme_id)
    first_pass[theme_id] = {
        'frameless': is_frameless(),
        'bars': count_control_bars(),
    }
    expect_frameless = spec.window_chrome == 'frameless'
    assert is_frameless() is expect_frameless, (theme_id, is_frameless(), expect_frameless)
    if expect_frameless:
        assert_titlebar_contract(spec)
        assert not visible(getattr(window, '_title_bar', None)), '旧标题栏必须隐藏'
    else:
        assert not visible(getattr(window, '_title_bar', None))
        assert not visible(engine.chrome.titlebar)
    assert_menu_and_status(spec)
    assert_single_control_bar(spec)

    if theme_id == 'classic':
        assert window.playlist_dock.isVisible() and window.epg_dock.isVisible()
        assert window.panel_vis.get_visible('playlist')
        assert window.panel_vis.get_visible('epg')
        assert window.panel_vis.get_visible('floating')
    elif theme_id == 'potplayer':
        # 真正的 PotPlayer 形态：左视频 + 右侧覆盖式页签侧栏，默认 320px
        assert window.panel_vis.get_visible('playlist')
        assert window.panel_vis.get_visible('epg')
        assert not window.playlist_dock.isVisible()
        assert not window.epg_dock.isVisible()
        assert engine.sidebar_visible()
        assert engine.control_bar.height() == 61
        assert engine.control_bar._panel_buttons, 'PotPlayer 控制条应有面板按钮'
        assert engine.control_bar.isVisible(), 'PotPlayer 底栏应常驻显示'
        sidebar = engine._sidebar
        assert sidebar.current_tab == 'playlist'
        assert 240 <= sidebar.width() <= 560, sidebar.width()
        assert sidebar.width() <= window.width() // 2, '侧栏不能占半屏'
        # 窗口模式的右侧列：参与窗口宽度，但不参与 splitter
        assert sidebar.parent() is window.central_widget
        assert window.top_layout.indexOf(sidebar) >= 0
        assert engine._splitter.indexOf(sidebar) < 0
        # 控制条收在视频列容器里，只铺视频宽度（侧栏满高到底）
        assert engine.control_bar.parent() is window.video_host
        assert abs(engine.control_bar.width() - window.video_host.width()) <= 1
        # 折叠/展开只改窗口宽度，视频区几何与底栏都不变
        video_before = window.video_frame.geometry().getRect()
        width_before = window.width()
        sidebar.set_collapsed(True)
        app.processEvents()
        assert sidebar.collapsed
        # PotPlayer 收起后不留窄条：整条侧栏隐藏
        assert not sidebar.isVisible()
        assert window.width() < width_before, '折叠侧栏后窗口未缩回'
        assert count_control_bars() == 1
        sidebar.set_collapsed(False)
        app.processEvents()
        assert not sidebar.collapsed
        assert window.width() == width_before, '展开侧栏后窗口未恢复'
        assert window.video_frame.geometry().getRect() == video_before
        assert count_control_bars() == 1

        # 深色皮肤覆盖菜单/标题栏/控制条/侧栏，不能残留默认浅色控件
        from ui.window_chrome import build_system_menu
        potplayer_menu = build_system_menu(window)
        assert 'QMenu {' in potplayer_menu.styleSheet()
        assert 'background-color' in potplayer_menu.styleSheet()
        for widget, label in ((engine.chrome.titlebar, '标题栏'),
                              (engine.control_bar, '控制条'),
                              (sidebar, '侧栏')):
            assert 'background-color' in widget.styleSheet(), f'{label}缺少深色皮肤'

        # 侧栏宽度按主题独立保存并 clamp：classic 的 250 不能带进 potplayer，
        # 历史超大值 700 读回后收敛到 560。
        window.config.save_layout_panel_state('classic', 250, False)
        window.config.save_layout_panel_state('potplayer', 700, False)
        switch('classic')
        switch('potplayer')
        assert engine._current_width == 560, engine._current_width
        assert 520 <= engine._sidebar.width() <= 560, engine._sidebar.width()
        assert engine._sidebar.width() != 250
    elif theme_id == 'mediacenter':
        assert not window.panel_vis.get_visible('playlist')
        assert not engine.sidebar_visible()
        assert engine._top_nav is not None and engine._top_nav.isVisible()
        assert engine._card_band is not None and engine._card_band.isVisible()
        assert engine._info_bar is not None and engine._info_bar.isVisible()
        assert engine._nav_rail is None or not engine._nav_rail.isVisible()
    elif theme_id == 'minimal':
        assert not window.panel_vis.get_visible('playlist')
        assert not window.panel_vis.get_visible('epg')
        assert not visible(engine.chrome.titlebar), '极简标题栏应自动隐藏'
        assert engine.control_bar._autohide is True, '极简控制条应自动隐藏'
        assert not visible(window.statusBar())
    elif theme_id == 'tivimate':
        assert window.panel_vis.get_visible('playlist')
        assert window.panel_vis.get_visible('epg')
        assert engine.sidebar_visible()
        timeline = engine._timeline
        video = window.video_host
        assert timeline is not None and timeline.isVisible()
        assert timeline.mode == 'multi'
        assert timeline.width() * timeline.height() > video.width() * video.height(), \
            f'节目单面积应大于视频: {timeline.size()} vs {video.size()}'
        assert engine._sidebar.x() == 0
        assert engine._sidebar.mapToGlobal(engine._sidebar.rect().topLeft()).x() < \
            video.mapToGlobal(video.rect().topLeft()).x(), '频道列表应在视频左侧'
        assert len(timeline.timeline._channels) >= 2, '多频道时间轴应有多个频道行'
        engine._sidebar.set_collapsed(True)
        app.processEvents()
        assert engine._sidebar.collapsed
        engine._sidebar.set_collapsed(False)
        app.processEvents()
    elif theme_id == 'kodi':
        # Kodi 只允许「信息 + 控制」合一的一条底栏
        assert not window.panel_vis.get_visible('playlist')
        assert not window.playlist_dock.isVisible()
        assert not visible(engine._info_bar), 'Kodi 不应再显示独立信息条'
        assert engine.control_bar.height() == 70
        assert engine._top_nav is not None and engine._top_nav.isVisible()
        assert engine._card_band is not None and engine._card_band.isVisible()
        assert engine.control_bar._info_row is not None, 'Kodi 底栏应含信息行'
    elif theme_id == 'winamp':
        assert window.panel_vis.get_visible('playlist')
        assert window.playlist_dock.isVisible(), 'Winamp 独立播放列表窗应可见'
        assert window.playlist_dock.isFloating()
        assert window.playlist_dock.windowTitle() == '播放列表'
        playlist_bar = engine._winamp_playlist_bar
        assert playlist_bar is not None, '播放列表窗应有自己的标题栏'
        assert window.playlist_dock.widget().isAncestorOf(playlist_bar[1])
        assert engine._spectrum is not None and engine._spectrum.isVisible()
        assert engine.control_bar.height() == 56
        assert window.width() <= 1000 and window.height() <= 640
        # 汉堡菜单必须带主题 QSS，深色主题不能白底白字
        from ui.window_chrome import build_system_menu
        system_menu = build_system_menu(window)
        assert 'background-color' in system_menu.styleSheet()
        assert 'QMenu {' in system_menu.styleSheet()

# 每套主题都至少有一条且只有一条控制条/底栏
assert all(item['bars'] == 1 for item in first_pass.values()), first_pass

# --- 再走一遍，验证结构可重复进出 ---
for theme_id in ('tivimate', 'kodi', 'winamp', 'minimal', 'mediacenter',
                 'potplayer', 'classic'):
    switch(theme_id)
    assert count_control_bars() == 1, f'{theme_id} 二次进入底栏数量异常'

# --- 原生外壳兼容开关：无边框异常时可切回，再恢复 ---
switch('potplayer')
assert is_frameless()
window.set_native_chrome(True)
app.processEvents()
assert not is_frameless(), '兼容模式应关闭无边框'
assert not visible(engine.chrome.titlebar)
assert visible(window._custom_menu_bar), '兼容模式应恢复经典菜单栏'
assert visible(window.statusBar()), '兼容模式应恢复原生状态栏'
window.set_native_chrome(False)
app.processEvents(); app.processEvents()
assert is_frameless(), '关闭兼容模式应恢复主题无边框'
assert visible(engine.chrome.titlebar)
assert not visible(window._custom_menu_bar)

# --- 菜单对比度失败：自动回退 classic 并写日志 ---
from unittest.mock import patch
from ui.styles import AppStyles
with patch.object(AppStyles, 'menu_contrast_ok', classmethod(lambda cls: False)):
    window.set_layout_theme('winamp')
    app.processEvents()
    assert engine.current_theme == 'classic', '菜单对比度失败应回退 classic'

# 回到经典，确认回退形态可用
switch('classic')
assert not is_frameless()
assert window.playlist_dock.isVisible() and window.epg_dock.isVisible()
assert window.config.load_layout_theme() == 'classic'
assert 'QMenuBar {' in window._custom_menu_bar.styleSheet()
assert 'background-color' in window._custom_menu_bar.styleSheet()

print('SMOKE OK')
import sys as _sys
_sys.stdout.flush()
# 完整窗口析构会连带 mpv/原生视频窗口，子进程里直接退出最稳
os._exit(0)
'''


def _run_child(script, timeout=300):
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'offscreen'
    env['PYTHONPATH'] = _REPO_ROOT + os.pathsep + env.get('PYTHONPATH', '')
    result = subprocess.run(
        [sys.executable, '-c', script],
        cwd=_REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    assert result.returncode == 0, (
        f"子进程退出码 {result.returncode}\n"
        f"--- stdout ---\n{result.stdout[-5000:]}\n"
        f"--- stderr ---\n{result.stderr[-10000:]}"
    )
    return result.stdout


def test_layout_themes_smoke():
    stdout = _run_child(_SMOKE_SCRIPT)
    assert 'SMOKE OK' in stdout, stdout[-5000:]


_STARTUP_COMMON = r'''
import os, sys, tempfile
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
home = tempfile.mkdtemp(prefix='gy_start_theme_')
os.environ['HOME'] = home
os.environ['XDG_CONFIG_HOME'] = os.path.join(home, '.config')
os.environ['XDG_CACHE_HOME'] = os.path.join(home, '.cache')
# Windows 下配置写在 %APPDATA%，一起重定向，避免测试写坏真实配置
os.environ['APPDATA'] = os.path.join(home, 'appdata')
os.environ['LOCALAPPDATA'] = os.path.join(home, 'localappdata')
os.makedirs(os.environ['APPDATA'], exist_ok=True)
os.makedirs(os.environ['LOCALAPPDATA'], exist_ok=True)
'''

_OVERRIDE_SCRIPT = _STARTUP_COMMON + r'''
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from core.config_manager import ConfigManager
cfg = ConfigManager()
cfg.save_layout_theme('winamp')
os.environ['GUANGYU_STARTUP_THEME'] = 'classic'

import pyqt_player
from pyqt_player import IPTVPlayer
for name in ('_check_for_updates_async', '_auto_start_server', 'start_subscription_timers'):
    if hasattr(IPTVPlayer, name):
        setattr(IPTVPlayer, name, lambda self, *a, **k: None)
window = IPTVPlayer()
app.processEvents()
assert window.layout_engine.current_theme == 'classic', window.layout_engine.current_theme
assert cfg.load_layout_theme_raw() == 'winamp', '--theme 不应写回配置'
# 用户主动切换后必须立即持久化到 [Layout] current_theme
window.set_layout_theme('kodi')
app.processEvents()
assert cfg.load_layout_theme_raw() == 'kodi', cfg.load_layout_theme_raw()
assert cfg.load_layout_theme() == 'kodi', cfg.load_layout_theme()
print('OVERRIDE OK')
import sys as _sys
_sys.stdout.flush()
os._exit(0)
'''

_BAD_THEME_SCRIPT = _STARTUP_COMMON + r'''
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from core.config_manager import ConfigManager
cfg = ConfigManager()
cfg.set_value('Layout', 'current_theme', 'not-a-theme')
cfg.save_config()

import pyqt_player
from pyqt_player import IPTVPlayer
for name in ('_check_for_updates_async', '_auto_start_server', 'start_subscription_timers'):
    if hasattr(IPTVPlayer, name):
        setattr(IPTVPlayer, name, lambda self, *a, **k: None)
window = IPTVPlayer()
app.processEvents()
assert window.layout_engine.current_theme == 'classic', window.layout_engine.current_theme
assert cfg.load_layout_theme_raw() == 'classic', '坏主题应被修正为 classic'
print('BAD THEME OK')
import sys as _sys
_sys.stdout.flush()
os._exit(0)
'''


def test_theme_override_does_not_persist():
    stdout = _run_child(_OVERRIDE_SCRIPT)
    assert 'OVERRIDE OK' in stdout, stdout[-4000:]


def test_bad_saved_theme_falls_back_to_classic():
    stdout = _run_child(_BAD_THEME_SCRIPT)
    assert 'BAD THEME OK' in stdout, stdout[-4000:]


_HIDDEN_THEME_SCRIPT = _STARTUP_COMMON + r'''
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from core.config_manager import ConfigManager
cfg = ConfigManager()
# 旧版本保存的非 classic 主题：代码仍在，但当前不可选，应自动回退
cfg.save_layout_theme('minimal')

import pyqt_player
from pyqt_player import IPTVPlayer
for name in ('_check_for_updates_async', '_auto_start_server', 'start_subscription_timers'):
    if hasattr(IPTVPlayer, name):
        setattr(IPTVPlayer, name, lambda self, *a, **k: None)
window = IPTVPlayer()
app.processEvents()
assert window.layout_engine.current_theme == 'classic', window.layout_engine.current_theme
assert cfg.load_layout_theme_raw() == 'classic', '下架主题应被修正为 classic'
assert window._custom_menu_bar.isVisible(), '回退 classic 后菜单应可见'
print('HIDDEN THEME OK')
import sys as _sys
_sys.stdout.flush()
os._exit(0)
'''


def test_hidden_saved_theme_falls_back_to_classic():
    stdout = _run_child(_HIDDEN_THEME_SCRIPT)
    assert 'HIDDEN THEME OK' in stdout, stdout[-4000:]
