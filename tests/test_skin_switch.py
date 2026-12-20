"""皮肤切换验收（offscreen 子进程）。

用户要求：切换皮肤要完整重建外壳、旧壳销毁，控件样式/配色真的变化，
classic 仍是回退形态；选择结果持久化，重启后恢复。窗口在子进程里真实
构造，避免 mpv/Qt 析构影响 pytest 主进程。
"""

import importlib.util
import os
import subprocess
import sys

import pytest

from tests.qt_stub import qt_is_stub

if qt_is_stub():
    pytest.skip("当前使用 PySide6 替身，跳过皮肤切换测试", allow_module_level=True)
if importlib.util.find_spec("PySide6.QtWidgets") is None:
    pytest.skip("未安装 PySide6，跳过皮肤切换测试", allow_module_level=True)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_PREAMBLE = r'''
import os, tempfile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
home = os.environ.get('GY_TEST_HOME') or tempfile.mkdtemp(prefix='gy_skin_')
os.environ['HOME'] = home
os.environ['XDG_CONFIG_HOME'] = os.path.join(home, '.config')
os.environ['XDG_CACHE_HOME'] = os.path.join(home, '.cache')

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFrame, QWidget

app = QApplication.instance() or QApplication([])
import pyqt_player
from pyqt_player import IPTVPlayer
for name in ('_check_for_updates_async', '_auto_start_server', 'start_subscription_timers'):
    if hasattr(IPTVPlayer, name):
        setattr(IPTVPlayer, name, lambda self, *a, **k: None)

window = IPTVPlayer()
window._initial_position_fixed = True
window.show()
app.processEvents(); app.processEvents()
engine = window.layout_engine

def pump(n=4):
    for _ in range(n):
        app.processEvents()

def visible_bars():
    return [w for w in window.central_widget.findChildren(QFrame)
            if w.objectName() == 'themeControlBar' and w.isVisible()]

SHELL_NAMES = {'themeControlBar', 'layoutSidebar'}

def shell_names():
    return {w.objectName() for w in window.central_widget.findChildren(QWidget)
            if w.objectName() in SHELL_NAMES}
'''

_SWITCH_SCRIPT = _PREAMBLE + r'''
from shiboken6 import isValid
from ui.skin_registry import active_menu_qss, get_skin, skin_icon
from ui.window_chrome import build_system_menu

# classic 基线：没有主题控制条，悬浮底栏是唯一底栏
assert engine.current_theme == 'classic', engine.current_theme
assert engine.control_bar is None
assert window.floating_dock.isVisible()
list_widget = window.channel_list
base_list_qss = list_widget.styleSheet() if list_widget is not None else ''
base_central_qss = window.central_widget.styleSheet()

window.set_layout_theme('potplayer')
pump(6)

# 1) 皮肤包被真正加载，结构由清单驱动
assert engine.current_theme == 'potplayer'
package = get_skin('potplayer')
assert package is not None
assert engine.skin is not None and engine.skin.id == 'potplayer'
assert engine.spec.skin_id == 'potplayer'
assert engine.spec.control_height == 38

# 2) 只有一条常驻底栏，高度/位置来自皮肤清单
bars = visible_bars()
assert len(bars) == 1, f'PotPlayer 可见底栏数量={len(bars)}'
assert bars[0] is engine.control_bar
assert bars[0].height() == 38, bars[0].height()
assert not window.floating_dock.isVisible(), '经典悬浮底栏仍然可见'
assert engine.control_bar.isVisible()

# 3) 标题栏/菜单/控制条/侧栏/面板都换成了皮肤 QSS（不只是配色变化）
titlebar = engine.chrome.titlebar
assert titlebar is not None and titlebar.isVisible()
title_qss = titlebar.styleSheet()
assert '#ff8a2b' in title_qss and '{{' not in title_qss, title_qss[:200]
menu_qss = active_menu_qss()
assert 'QMenu {' in menu_qss and '#ff8a2b' in menu_qss and '{{' not in menu_qss
system_menu = build_system_menu(window)
assert 'QMenu {' in system_menu.styleSheet()

bar_qss = engine.control_bar.styleSheet()
assert '#ff8a2b' in bar_qss and 'QSlider::groove:horizontal' in bar_qss

sidebar = engine._sidebar
assert sidebar is not None and sidebar.isVisible()
sidebar_qss = sidebar.styleSheet()
assert '#ff8a2b' in sidebar_qss and 'QScrollBar:vertical' in sidebar_qss

container = engine._panel_container('playlist')
assert container is not None
panel_qss = container.styleSheet()
assert '#ff8a2b' in panel_qss and 'QListWidget' in panel_qss, panel_qss[:200]
if list_widget is not None:
    assert list_widget.styleSheet() != base_list_qss, '频道列表仍是旧样式'
    assert 'QListWidget' in list_widget.styleSheet()

# 4) 图标来自皮肤包 assets（存在且按强调色渲染）
icon_path = skin_icon(window, 'list_view', '#ff8a2b')
assert 'skins/potplayer' in icon_path.replace('\\', '/'), icon_path
assert os.path.isfile(icon_path)
assert not sidebar._buttons['playlist'].icon().isNull()

# 5) 切换回 classic：旧壳销毁、皮肤样式还原
old_sidebar, old_bar = sidebar, engine.control_bar
window.set_layout_theme('classic')
pump(6)
assert engine.current_theme == 'classic'
assert engine.control_bar is None
assert not isValid(old_sidebar), '旧侧栏只隐藏未销毁'
assert not isValid(old_bar), '旧控制条只隐藏未销毁'
assert shell_names() == set(), shell_names()
assert window.floating_dock.isVisible(), 'classic 应恢复悬浮底栏'
assert not titlebar.isVisible(), 'classic 仍显示自绘标题栏'
container = engine._panel_container('playlist')
assert container is not None and '#ff8a2b' not in container.styleSheet()
if list_widget is not None:
    assert list_widget.styleSheet() == base_list_qss, '列表样式未还原'
assert window.central_widget.styleSheet() == base_central_qss, '窗口底色未还原'

# 6) 连续来回切换：不能累积旧壳，样式每次都要跟着变
for _ in range(3):
    window.set_layout_theme('potplayer')
    pump(4)
    assert shell_names() == {'themeControlBar', 'layoutSidebar'}, shell_names()
    assert len(visible_bars()) == 1
    assert '#ff8a2b' in engine.chrome.titlebar.styleSheet()
    window.set_layout_theme('classic')
    pump(4)
    assert shell_names() == set(), shell_names()
    assert len(visible_bars()) == 0, 'classic 不应保留主题控制条'
    assert window.floating_dock.isVisible()

window.set_layout_theme('potplayer')
pump(4)
assert window.config.load_layout_theme() == 'potplayer'
# 配置写入有 0.5s 合并窗口，os._exit 前必须落盘，否则重启读到的是旧值
window.config.flush()
assert window.config.load_layout_theme() == 'potplayer'
print('SKIN SWITCH OK')
import sys as _sys
_sys.stdout.flush()
os._exit(0)
'''

_RESTART_SCRIPT = _PREAMBLE + r'''
# 重启恢复：配置里的 potplayer 是皮肤包，启动后结构/样式都要回来
assert engine.current_theme == 'potplayer', engine.current_theme
assert engine.skin is not None and engine.skin.id == 'potplayer'
bars = visible_bars()
assert len(bars) == 1, f'重启后可见底栏数量={len(bars)}'
assert bars[0].height() == 38
assert not window.floating_dock.isVisible()
titlebar = engine.chrome.titlebar
assert titlebar is not None and titlebar.isVisible()
assert '#ff8a2b' in titlebar.styleSheet()
assert '#ff8a2b' in engine.control_bar.styleSheet()
assert engine._sidebar is not None and engine._sidebar.isVisible()
print('SKIN RESTART OK')
import sys as _sys
_sys.stdout.flush()
os._exit(0)
'''

_FALLBACK_SCRIPT = _PREAMBLE + r'''
# 非法皮肤 id：回退 classic，界面必须完整可用（底栏/面板都在）
assert engine.current_theme == 'classic', engine.current_theme
assert engine.skin is None
assert engine.control_bar is None
assert window.floating_dock.isVisible(), '回退后悬浮底栏不可见'
assert window.video_frame.isVisible()
assert window.config.load_layout_theme() == 'classic', window.config.load_layout_theme()
print('SKIN FALLBACK OK')
import sys as _sys
_sys.stdout.flush()
os._exit(0)
'''


def _run(script, home, extra_env=None, timeout=300):
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'offscreen'
    env['PYTHONPATH'] = _REPO_ROOT + os.pathsep + env.get('PYTHONPATH', '')
    env['GY_TEST_HOME'] = home
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, '-c', script],
        cwd=_REPO_ROOT, env=env, capture_output=True, text=True, timeout=timeout,
    )


def test_skin_switch_rebuilds_shell_and_persists(tmp_path):
    home = str(tmp_path / 'home')
    os.makedirs(home, exist_ok=True)
    first = _run(_SWITCH_SCRIPT, home)
    assert first.returncode == 0, (
        f"皮肤切换退出码 {first.returncode}\n"
        f"--- stdout ---\n{first.stdout[-6000:]}\n"
        f"--- stderr ---\n{first.stderr[-12000:]}"
    )
    assert 'SKIN SWITCH OK' in first.stdout, first.stdout[-4000:]

    second = _run(_RESTART_SCRIPT, home)
    assert second.returncode == 0, (
        f"重启恢复退出码 {second.returncode}\n"
        f"--- stdout ---\n{second.stdout[-6000:]}\n"
        f"--- stderr ---\n{second.stderr[-12000:]}"
    )
    assert 'SKIN RESTART OK' in second.stdout, second.stdout[-4000:]


def test_invalid_saved_skin_falls_back_to_classic_window(tmp_path):
    home = str(tmp_path / 'home_fallback')
    config_dir = str(tmp_path / 'config_fallback')
    os.makedirs(config_dir, exist_ok=True)
    with open(os.path.join(config_dir, 'config.ini'), 'w', encoding='utf-8') as f:
        f.write('[Layout]\ncurrent_theme = ghost-skin\n')
    result = _run(_FALLBACK_SCRIPT, home, {'IPTV_CONFIG_DIR': config_dir})
    assert result.returncode == 0, (
        f"非法皮肤回退退出码 {result.returncode}\n"
        f"--- stdout ---\n{result.stdout[-6000:]}\n"
        f"--- stderr ---\n{result.stderr[-12000:]}"
    )
    assert 'SKIN FALLBACK OK' in result.stdout, result.stdout[-4000:]
