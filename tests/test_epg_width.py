"""经典布局节目单宽度：启动 clamp、历史非法值清理、主题间不继承。"""

import importlib.util
import os
import shutil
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
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
import pyqt_player
from pyqt_player import IPTVPlayer
from core.config_manager import ConfigManager
for name in ('_check_for_updates_async', '_auto_start_server', 'start_subscription_timers'):
    if hasattr(IPTVPlayer, name):
        setattr(IPTVPlayer, name, lambda self, *a, **k: None)

def make_window(theme_id='classic'):
    # 显式写入启动主题：不依赖「隔离后的配置默认就是 classic」这条隐含前提，
    # 断言只检验 EPG 宽度规则本身
    ConfigManager().save_layout_theme(theme_id)
    window = IPTVPlayer()
    window.show()
    app.processEvents(); app.processEvents()
    window._initial_position_fixed = True
    window.resize(1280, 800)
    app.processEvents(); app.processEvents()
    window.update_floating_position()
    app.processEvents()
    assert window.layout_engine.current_theme == theme_id, (
        window.layout_engine.current_theme, theme_id)
    return window
'''

_LEGACY_WIDE_SCRIPT = _COMMON + r'''
cfg = ConfigManager()
# 旧版全局 epg_width 被撑到 900，应被识别为非法并回退
cfg.save_ui_settings({'epg_width': 900})

window = make_window('classic')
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
cfg = ConfigManager()
window = make_window('classic')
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


def _run(script, work_dir):
    """在用例专属的临时目录里跑子进程，完全不碰真实的用户配置目录。

    Windows 上 HOME/XDG_* 都不生效，只靠它们会读写真实 %APPDATA%\\GuangYu；
    这里给出 IPTV_CONFIG_DIR（app_paths 的配置目录开关）挡住真实配置，再用
    LOCALAPPDATA 把缓存也挪进 work_dir。APPDATA 保持原值：Windows 的用户级
    site-packages 由它推导，改掉会让装在用户目录里的 PySide6 在子进程里找不到。
    """
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'offscreen'
    env['PYTHONPATH'] = _REPO_ROOT + os.pathsep + env.get('PYTHONPATH', '')
    home = os.path.join(work_dir, 'home')
    config_dir = os.path.join(work_dir, 'config')
    for path in (home, config_dir):
        os.makedirs(path, exist_ok=True)
    # 预置一个空 config.ini：migrate_legacy_data 只在配置目录没有该文件时
    # 才从程序目录复制旧配置，留空即断开对仓库根/真实配置的依赖
    with open(os.path.join(config_dir, 'config.ini'), 'w', encoding='utf-8'):
        pass
    env['HOME'] = home
    env['XDG_CONFIG_HOME'] = os.path.join(home, '.config')
    env['XDG_CACHE_HOME'] = os.path.join(home, '.cache')
    env['LOCALAPPDATA'] = os.path.join(home, 'AppData', 'Local')
    env['IPTV_CONFIG_DIR'] = config_dir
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


def test_legacy_wide_epg_width_is_clamped_and_cleaned(tmp_path):
    work_dir = str(tmp_path / 'legacy')
    try:
        stdout = _run(_LEGACY_WIDE_SCRIPT, work_dir)
        assert 'LEGACY OK' in stdout, stdout[-4000:]
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def test_classic_does_not_inherit_other_theme_epg_width(tmp_path):
    work_dir = str(tmp_path / 'per_theme')
    try:
        stdout = _run(_PER_THEME_SCRIPT, work_dir)
        assert 'PER THEME OK' in stdout, stdout[-4000:]
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
