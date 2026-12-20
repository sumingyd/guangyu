"""PotPlayer 皮肤下的设置页：深色样式必须覆盖所有控件，布局/保存不变。

真实设置对话框在子进程构建，避免影响测试主进程的 Qt 状态。
"""

import importlib.util
import os
import subprocess
import sys

import pytest

from tests.qt_stub import qt_is_stub

if qt_is_stub():
    pytest.skip("当前使用 PySide6 替身，跳过设置页皮肤测试", allow_module_level=True)
if importlib.util.find_spec("PySide6.QtWidgets") is None:
    pytest.skip("未安装 PySide6，跳过设置页皮肤测试", allow_module_level=True)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_SCRIPT = r'''
import os, tempfile
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
home = os.environ.get('GY_TEST_HOME') or tempfile.mkdtemp(prefix='gy_skin_settings_')
os.environ['HOME'] = home
os.environ['XDG_CONFIG_HOME'] = os.path.join(home, '.config')
os.environ['XDG_CACHE_HOME'] = os.path.join(home, '.cache')

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QGroupBox, QLineEdit, QListWidget,
    QPushButton, QScrollArea, QSpinBox, QStackedWidget,
)

app = QApplication.instance() or QApplication([])
from pyqt_player import IPTVPlayer
for name in ('_check_for_updates_async', '_auto_start_server', 'start_subscription_timers'):
    if hasattr(IPTVPlayer, name):
        setattr(IPTVPlayer, name, lambda self, *a, **k: None)

window = IPTVPlayer()
window._initial_position_fixed = True
window.show()
for _ in range(4):
    app.processEvents()

window.set_layout_theme('potplayer')
for _ in range(6):
    app.processEvents()

from ui.floating_dialog import FloatingDialog
from controllers.settings_file_ops import SettingsFileOperations

holder = {}
_orig_create = SettingsFileOperations._create_settings_dialog

def _create(self):
    dialog = _orig_create(self)
    holder['dialog'] = dialog
    return dialog

SettingsFileOperations._create_settings_dialog = _create


def _run_checks(dialog):
    app.processEvents()
    from ui.skin_registry import get_skin
    package = get_skin('potplayer')
    assert package is not None
    expected = package.render('settings')
    assert expected and '{{' not in expected

    dialog_qss = dialog.styleSheet()
    assert '#1e1e1e' in dialog_qss, dialog_qss[:200]
    assert '{{' not in dialog_qss

    nav = dialog.findChild(QListWidget, 'settingsCategoryNav')
    stack = dialog.findChild(QStackedWidget, 'settingsPageStack')
    assert nav is not None and stack is not None
    assert 'settingsCategoryNav' in nav.styleSheet()
    assert '#ff8a2b' in nav.styleSheet(), '分类导航未使用皮肤强调色'

    # 固定尺寸 + 切分类不跳动
    assert dialog.minimumSize() == dialog.maximumSize()
    base = dialog.size()
    for row in range(nav.count()):
        nav.setCurrentRow(row)
        app.processEvents()
        assert stack.currentIndex() == row
        assert dialog.size() == base, f'分类 {row} 切换后设置窗口尺寸变化'

    # 分类/卡片/勾选/输入框/下拉/按钮/滚动条都套了皮肤 QSS
    checks = [
        (QGroupBox, 'QGroupBox'),
        (QCheckBox, 'QCheckBox'),
        (QLineEdit, 'QLineEdit'),
        (QComboBox, 'QComboBox'),
        (QPushButton, 'QPushButton'),
        (QScrollArea, 'QScrollBar'),
        (QSpinBox, 'QSpinBox'),
    ]
    found = {}
    for cls, marker in checks:
        child = dialog.findChild(cls)
        if child is None:
            continue
        found[cls.__name__] = True
        sheet = child.styleSheet()
        assert sheet and '{{' not in sheet, f'{cls.__name__} 未套皮肤样式'
        assert marker in sheet, f'{cls.__name__} 样式缺少 {marker}'
        assert '#1a1a1a' in sheet or '#1e1e1e' in sheet or '#232323' in sheet

    assert found.get('QCheckBox') and found.get('QComboBox') and found.get('QPushButton'), found

    # 保存逻辑仍生效
    nav.setCurrentRow(4)
    app.processEvents()
    spin = dialog.findChild(QSpinBox, 'server_port_spin')
    assert spin is not None
    spin.setValue(18083)
    dialog._ensure_all_tabs()
    window.settings_ops._save_and_close_settings(dialog)
    app.processEvents()
    assert window.config.load_server_settings().get('port') == 18083


def _fake_exec(self):
    _run_checks(self)
    return 0

FloatingDialog.exec = _fake_exec
window.settings_ops.player_settings()
app.processEvents()
assert 'dialog' in holder
print('SKIN SETTINGS OK')
import sys as _sys
_sys.stdout.flush()
os._exit(0)
'''


def test_potplayer_settings_dialog_uses_skin(tmp_path):
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'offscreen'
    env['PYTHONPATH'] = _REPO_ROOT + os.pathsep + env.get('PYTHONPATH', '')
    env['GY_TEST_HOME'] = str(tmp_path / 'home')
    os.makedirs(env['GY_TEST_HOME'], exist_ok=True)
    result = subprocess.run(
        [sys.executable, '-c', _SCRIPT],
        cwd=_REPO_ROOT, env=env, capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0, (
        f"设置页皮肤检查退出码 {result.returncode}\n"
        f"--- stdout ---\n{result.stdout[-6000:]}\n"
        f"--- stderr ---\n{result.stderr[-12000:]}"
    )
    assert 'SKIN SETTINGS OK' in result.stdout, result.stdout[-4000:]
