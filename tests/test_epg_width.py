"""经典布局节目单宽度：启动 clamp、历史非法值清理、主题间不继承。"""

import importlib.util
import os
import subprocess
import sys

import pytest

from tests.qt_stub import qt_is_stub

if qt_is_stub():
    pytest.skip("当前使用 PySide6 替身，跳过 EPG 宽度测试", allow_module_level=True)
if importlib.util.find_spec("PySide6.QtWidgets") is None:
    pytest.skip("未安装 PySide6，跳过 EPG 宽度测试", allow_module_level=True)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_COMMON = r'''
import os, tempfile
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
home = tempfile.mkdtemp(prefix='gy_epg_width_')
os.environ['HOME'] = home
os.environ['XDG_CONFIG_HOME'] = os.path.join(home, '.config')
os.environ['XDG_CACHE_HOME'] = os.path.join(home, '.cache')

from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
import pyqt_player
from pyqt_player import IPTVPlayer
for name in ('_check_for_updates_async', '_auto_start_server', 'start_subscription_timers'):
    if hasattr(IPTVPlayer, name):
        setattr(IPTVPlayer, name, lambda self, *a, **k: None)

def make_window():
    window = IPTVPlayer()
    window.show()
    app.processEvents(); app.processEvents()
    window._initial_position_fixed = True
    window.resize(1280, 800)
    app.processEvents(); app.processEvents()
    window.update_floating_position()
    app.processEvents()
    return window
'''

_LEGACY_WIDE_SCRIPT = _COMMON + r'''
from core.config_manager import ConfigManager
cfg = ConfigManager()
# 旧版全局 epg_width 被撑到 900，应被识别为非法并回退
cfg.save_ui_settings({'epg_width': 900})

window = make_window()
engine = window.layout_engine
lo, hi, default = engine.epg_width_limits()
width = window.epg_dock.width()
assert lo <= width <= hi, (width, lo, hi)
# 窗口恢复尺寸现在会按屏幕可用区封顶，启动时应用的是「当时窗口宽度」算出的默认值；
# 之后把窗口放大不会把面板宽度改成新默认（面板宽度是持久值），只要仍在合法区间即可
assert width != 900, width
saved = cfg.load_layout_epg_width('classic')
assert saved is not None and lo <= saved <= hi, saved
legacy = cfg.load_ui_settings({'epg_width': default})['epg_width']
assert lo <= int(legacy) <= hi, legacy
print('LEGACY OK', width, lo, hi)
import sys as _sys
_sys.stdout.flush()
os._exit(0)
'''

_PER_THEME_SCRIPT = _COMMON + r'''
from core.config_manager import ConfigManager
cfg = ConfigManager()
window = make_window()
engine = window.layout_engine
lo, hi, default = engine.epg_width_limits()

# classic 用户宽度 520（1280 窗口允许）
window.epg_dock.setMaximumWidth(hi)
window.epg_dock.resize(min(520, hi), window.epg_dock.height())
app.processEvents()
classic_w = window.epg_dock.width()
assert classic_w == min(520, hi), classic_w

# 切到其他主题：classic 宽度应被独立保存，不被新主题覆盖
window.set_layout_theme('minimal')
app.processEvents(); app.processEvents()
assert cfg.load_layout_epg_width('classic') == classic_w

# 模拟其他主题历史宽度很大
cfg.save_layout_epg_width('minimal', 900)

# 切回 classic：必须用自己的宽度，而不是 minimal 的 900
window.set_layout_theme('classic')
app.processEvents(); app.processEvents()
window.update_floating_position(); app.processEvents()
width = window.epg_dock.width()
assert width == classic_w, (width, classic_w)
assert width != 900
assert lo <= width <= hi

# 再切一轮，宽度仍稳定
window.set_layout_theme('minimal'); app.processEvents()
window.set_layout_theme('classic'); app.processEvents(); app.processEvents()
window.update_floating_position(); app.processEvents()
assert window.epg_dock.width() == classic_w
print('PER THEME OK', width, classic_w)
import sys as _sys
_sys.stdout.flush()
os._exit(0)
'''


def _run(script):
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'offscreen'
    env['PYTHONPATH'] = _REPO_ROOT + os.pathsep + env.get('PYTHONPATH', '')
    result = subprocess.run(
        [sys.executable, '-c', script], cwd=_REPO_ROOT, env=env,
        capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0, (
        f"EPG 宽度子进程退出码 {result.returncode}\n"
        f"--- stdout ---\n{result.stdout[-5000:]}\n"
        f"--- stderr ---\n{result.stderr[-12000:]}"
    )
    return result.stdout


def test_legacy_wide_epg_width_is_clamped_and_cleaned():
    stdout = _run(_LEGACY_WIDE_SCRIPT)
    assert 'LEGACY OK' in stdout, stdout[-4000:]


def test_classic_does_not_inherit_other_theme_epg_width():
    stdout = _run(_PER_THEME_SCRIPT)
    assert 'PER THEME OK' in stdout, stdout[-4000:]
