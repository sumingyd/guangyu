"""布局主题冒烟：在独立进程里真实构建主窗口，逐套切换并打开播放列表/节目单。

为什么用子进程：完整 IPTVPlayer 的析构会连带 mpv / 原生视频窗口一起销毁，
如果在 pytest 主进程里跑，随后依赖 Qt 的其它测试会偶发段错误。子进程跑完
直接退出，既不污染进程级 Qt 状态，也能真实验证「启动 + 切主题 + 开关面板」。

依赖真实 PySide6；缺失或用替身时跳过。
"""

import os
import subprocess
import sys
import importlib.util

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
home = tempfile.mkdtemp(prefix='gy_layout_smoke_')
os.environ['HOME'] = home
os.environ['XDG_CONFIG_HOME'] = os.path.join(home, '.config')
os.environ['XDG_CACHE_HOME'] = os.path.join(home, '.cache')

from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])

import pyqt_player
from pyqt_player import IPTVPlayer

# 拦截启动期的联网/后台任务，冒烟只关心界面结构
for name in ('_check_for_updates_async', '_auto_start_server', 'start_subscription_timers'):
    if hasattr(IPTVPlayer, name):
        setattr(IPTVPlayer, name, lambda self, *a, **k: None)

window = IPTVPlayer()
app.processEvents()
engine = window.layout_engine
assert engine is not None, '布局主题引擎未初始化'

def open_panels():
    window.panel_vis.set_visible('playlist', True)
    window.panel_vis.set_visible('epg', True)
    app.processEvents()

# --- PotPlayer：右侧页签侧栏 ---
window.set_color_mode('light')
app.processEvents()
window.set_layout_theme('potplayer')
app.processEvents()
assert window._theme_manager.get_color_mode() == 'dark', 'PotPlayer 应套用深色配色'
open_panels()
assert engine.current_theme == 'potplayer'
assert engine.panel_embedded('playlist') and engine.panel_embedded('epg')
sidebar = engine._sidebar
assert sidebar.isVisible()
assert sidebar.current_tab == 'epg', 'PotPlayer 默认应停在节目单页签'
spec = engine.spec
assert spec.sidebar_min_width <= sidebar.width() <= spec.sidebar_max_width, sidebar.width()
assert not window.playlist_dock.isVisible()
assert window._control_bar_compact is True
playlist_container = engine._embedded['playlist'][1]
assert sidebar.isAncestorOf(playlist_container)

# 折叠/展开
sidebar.set_collapsed(True)
app.processEvents()
assert sidebar.collapsed
assert sidebar.width() <= sidebar.COLLAPSED_WIDTH + 2
sidebar.set_collapsed(False)
app.processEvents()
assert sidebar.width() > sidebar.COLLAPSED_WIDTH

# 关闭节目单页签后侧栏仍保留播放列表
window.panel_vis.set_visible('epg', False)
app.processEvents()
assert 'epg' not in sidebar._open_tabs and 'playlist' in sidebar._open_tabs
assert sidebar.isVisible()
window.panel_vis.set_visible('epg', True)
app.processEvents()

# --- 媒体中心：导航栏 + 右侧频道侧栏 + 底部时间轴 ---
window.set_layout_theme('mediacenter')
app.processEvents()
open_panels()
assert engine.current_theme == 'mediacenter'
assert engine.panel_embedded('playlist')
assert engine._nav_rail is not None and engine._nav_rail.isVisible()
assert engine._timeline is not None and engine._timeline.isVisible()
assert not window.epg_dock.isVisible(), '时间轴形态下不应再显示节目单浮窗'
window.panel_vis.set_visible('epg', False)
app.processEvents()
assert not engine._timeline.isVisible()
window.panel_vis.set_visible('epg', True)
app.processEvents()
assert engine._timeline.isVisible()

# --- 极简：节目单为居中覆盖卡片 ---
window.set_layout_theme('minimal')
app.processEvents()
open_panels()
assert engine.current_theme == 'minimal'
assert not engine.panel_embedded('playlist')
assert window.epg_dock.isVisible()
app.processEvents()
frame = window.video_frame
origin = frame.mapToGlobal(frame.rect().topLeft())
dock = window.epg_dock
expect_x = origin.x() + (frame.width() - dock.width()) // 2
expect_y = origin.y() + (frame.height() - dock.height()) // 2
assert abs(dock.x() - expect_x) <= 40, (dock.x(), expect_x)
assert abs(dock.y() - expect_y) <= 40, (dock.y(), expect_y)

# --- 切回经典：两块 dock 恢复悬浮，控制条回到完整形态 ---
window.set_layout_theme('classic')
app.processEvents()
open_panels()
assert engine.current_theme == 'classic'
assert not engine.panel_embedded('playlist') and not engine.panel_embedded('epg')
assert window.playlist_dock.isVisible() and window.epg_dock.isVisible()
for name in ('playlist_dock', 'epg_dock'):
    d = getattr(window, name)
    c = d.widget()
    assert c is not None and c.parent() is d, name
    assert c.layout() is not None and c.layout().count() > 0, name
assert window._control_bar_compact is False
assert not engine._sidebar.isVisible()
assert window.config.load_layout_theme() == 'classic'

print('SMOKE OK')
import sys as _sys
_sys.stdout.flush()
# 完整窗口析构会连带 mpv/原生视频窗口，子进程里直接退出最稳
os._exit(0)
'''


def test_layout_themes_smoke():
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'offscreen'
    env['PYTHONPATH'] = _REPO_ROOT + os.pathsep + env.get('PYTHONPATH', '')
    result = subprocess.run(
        [sys.executable, '-c', _SMOKE_SCRIPT],
        cwd=_REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, (
        f"布局主题冒烟进程退出码 {result.returncode}\n"
        f"--- stdout ---\n{result.stdout[-4000:]}\n"
        f"--- stderr ---\n{result.stderr[-8000:]}"
    )
    assert 'SMOKE OK' in result.stdout, result.stdout[-4000:]
