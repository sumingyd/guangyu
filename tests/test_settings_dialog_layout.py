"""离屏设置页验收：左分类导航 + 右选项页、固定窗口、右栏滚动、保存仍生效。

与其它窗口级测试一样在子进程里构造真实窗口，避免完整析构 mpv/Qt 影响
pytest 主进程。断言的都是用户能感知的行为：

* 逐个分类切换时窗口宽高完全不变（左栏/窗口不跳动）；
* 内容超长的分类只滚动右栏，窗口和左栏尺寸不动；
* 在某个分类改值后点保存，配置仍然写入（保存逻辑未被布局改造破坏）；
* 窗口最小尺寸 == 最大尺寸，尺寸不会随内容变化。
"""

import importlib.util
import os
import subprocess
import sys

import pytest

from tests.qt_stub import qt_is_stub

if qt_is_stub():
    pytest.skip("当前使用 PySide6 替身，跳过设置页离屏测试", allow_module_level=True)
if importlib.util.find_spec("PySide6.QtWidgets") is None:
    pytest.skip("未安装 PySide6，跳过设置页离屏测试", allow_module_level=True)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_SETTINGS_SCRIPT = r'''
import os, tempfile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
home = tempfile.mkdtemp(prefix='gy_settings_')
os.environ['HOME'] = home
os.environ['XDG_CONFIG_HOME'] = os.path.join(home, '.config')
os.environ['XDG_CACHE_HOME'] = os.path.join(home, '.cache')

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QListWidget, QScrollArea, QSpinBox, QStackedWidget, QWidget,
)

app = QApplication.instance() or QApplication([])
import pyqt_player
from pyqt_player import IPTVPlayer
for name in ('_check_for_updates_async', '_auto_start_server', 'start_subscription_timers'):
    if hasattr(IPTVPlayer, name):
        setattr(IPTVPlayer, name, lambda self, *a, **k: None)

from ui.floating_dialog import FloatingDialog
from controllers.settings_file_ops import SettingsFileOperations

window = IPTVPlayer()
window._initial_position_fixed = True
app.processEvents()

holder = {}
_orig_create = SettingsFileOperations._create_settings_dialog


def _create(self):
    dialog = _orig_create(self)
    holder['dialog'] = dialog
    return dialog


SettingsFileOperations._create_settings_dialog = _create


def _run_checks(dialog):
    app.processEvents()
    nav = dialog.findChild(QListWidget, 'settingsCategoryNav')
    stack = dialog.findChild(QStackedWidget, 'settingsPageStack')
    assert nav is not None, '缺少左侧分类导航'
    assert stack is not None, '缺少右侧分类页容器'
    assert nav.count() == 6, f'分类数量应为 6，实际 {nav.count()}'
    assert stack.count() == nav.count(), '分类导航与内容页数量不一致'
    for row in range(nav.count()):
        key = nav.item(row).data(Qt.ItemDataRole.UserRole)
        assert key, f'第 {row} 个分类缺少 key'

    # 窗口固定：最小 == 最大，不随内容变化
    assert dialog.minimumSize() == dialog.maximumSize(), \
        f'窗口应固定尺寸: {dialog.minimumSize()} / {dialog.maximumSize()}'

    base = dialog.size()
    scroll_rows = []
    for row in range(nav.count()):
        nav.setCurrentRow(row)
        app.processEvents()
        assert stack.currentIndex() == row, f'分类 {row} 未切到对应页'
        assert dialog.size() == base, \
            f'切到分类 {row} 后窗口尺寸变化: {base} -> {dialog.size()}'
        assert nav.width() > 0
        page = stack.currentWidget()
        scroll = page.findChild(QScrollArea) if page is not None else None
        assert scroll is not None, f'分类 {row} 缺少滚动区'
        assert scroll.widgetResizable()
        # 右栏内部滚动：内容高时出现纵向滚动条，且不撑大窗口
        bar = scroll.verticalScrollBar()
        if bar.maximum() > 0:
            scroll_rows.append(row)
        assert dialog.width() == base.width()
        assert dialog.height() == base.height()

    assert scroll_rows, '至少应有一个分类内容超出可视高度、产生右栏滚动'

    # 保存逻辑仍然生效：网络分类端口改值后保存
    nav.setCurrentRow(4)
    app.processEvents()
    assert nav.currentItem().data(Qt.ItemDataRole.UserRole) == 'network'
    spin = dialog.findChild(QSpinBox, 'server_port_spin')
    assert spin is not None, '网络分类缺少服务端口设置'
    spin.setValue(18082)
    dialog._ensure_all_tabs()
    window.settings_ops._save_and_close_settings(dialog)
    app.processEvents()
    assert window.config.load_server_settings().get('port') == 18082, \
        '设置保存后端口未写入配置'
    assert dialog._settings_saved is True


def _fake_exec(self):
    _run_checks(self)
    return 0


FloatingDialog.exec = _fake_exec
window.settings_ops.player_settings()
app.processEvents()
assert 'dialog' in holder
# 固定尺寸不写入“用户手动尺寸”，避免污染下次打开
assert str(window.config.get_value('UI', 'settings_dialog_manual_size') or '') != '1'

print('SETTINGS OK')
import sys as _sys
_sys.stdout.flush()
os._exit(0)
'''


def test_settings_dialog_categories_fixed_size_scroll_and_save():
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'offscreen'
    env['PYTHONPATH'] = _REPO_ROOT + os.pathsep + env.get('PYTHONPATH', '')
    result = subprocess.run(
        [sys.executable, '-c', _SETTINGS_SCRIPT],
        cwd=_REPO_ROOT, env=env, capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0, (
        f"设置页离屏检查退出码 {result.returncode}\n"
        f"--- stdout ---\n{result.stdout[-6000:]}\n"
        f"--- stderr ---\n{result.stderr[-12000:]}"
    )
    assert 'SETTINGS OK' in result.stdout, result.stdout[-6000:]
