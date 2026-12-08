"""PC-H4：设置页取消（Esc/Alt+F4）时回滚字号与缩放预览。

这里只测回滚边界，不构建完整设置对话框：
- rejected 会触发一次回滚；
- 保存成功后的关闭带 _settings_saved 标记，不再回滚；
- 取消按钮与 rejected 共用回滚，不会重复恢复。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

import controllers.settings_file_ops as settings_file_ops  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _ops():
    return object.__new__(settings_file_ops.SettingsFileOperations)


def test_rejected_rolls_back_once(monkeypatch, qapp):
    calls = []

    class _ThemeManager:
        def set_display_settings(self, *args):
            calls.append(args)

    monkeypatch.setattr(settings_file_ops, 'get_theme_manager', lambda: _ThemeManager())
    dialog = QDialog()
    dialog._settings_saved = False
    dialog._display_preview_rolled_back = False

    _ops()._bind_display_rollback(dialog, ('standard', 100))

    dialog.reject()
    assert calls == [('standard', 100)]
    # 再触发一次不应重复恢复
    dialog.reject()
    assert calls == [('standard', 100)]


def test_saved_dialog_does_not_roll_back(monkeypatch, qapp):
    calls = []

    class _ThemeManager:
        def set_display_settings(self, *args):
            calls.append(args)

    monkeypatch.setattr(settings_file_ops, 'get_theme_manager', lambda: _ThemeManager())
    dialog = QDialog()
    dialog._settings_saved = True
    dialog._display_preview_rolled_back = False

    _ops()._bind_display_rollback(dialog, ('large', 125))
    dialog.reject()

    assert calls == []


def test_cancel_button_rolls_back_and_closes(monkeypatch):
    calls = []

    class _ThemeManager:
        def set_display_settings(self, *args):
            calls.append(args)

    class _Dialog:
        _settings_saved = False
        _display_preview_rolled_back = False

        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    monkeypatch.setattr(settings_file_ops, 'get_theme_manager', lambda: _ThemeManager())
    dialog = _Dialog()

    _ops()._cancel_settings(dialog, ('standard', 100))

    assert calls == [('standard', 100)]
    assert dialog.closed is True
    assert dialog._display_preview_rolled_back is True
