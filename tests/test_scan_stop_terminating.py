"""BE-M2：停止扫描/验证时不能被重试路径提前清掉终止标记。

_still_running 为真时会重新排队等待，此时必须保持 _terminating=True；
只有确认所有 worker 都已退出后才允许 reset_terminating()。
"""

import os
import queue
import sys
import threading
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.qt_stub import ensure_qt_available  # noqa: E402

ensure_qt_available()

import ui.dialogs.scan_channel_dialog as scan_dialog  # noqa: E402


class _Validator:
    terminated = 0
    destroyed = 0
    resets = 0

    @classmethod
    def terminate_all(cls):
        cls.terminated += 1

    @classmethod
    def destroy_all_handles(cls):
        cls.destroyed += 1

    @classmethod
    def reset_terminating(cls):
        cls.resets += 1

    @classmethod
    def reset_counters(cls):
        cls.terminated = cls.destroyed = cls.resets = 0


class _Scanner:
    def __init__(self, alive):
        self.stop_event = threading.Event()
        self.scan_queue = queue.Queue()
        self.validation_queue = queue.Queue()
        self.workers = [types.SimpleNamespace(is_alive=lambda: alive)]
        self._mapping_executor = None
        self.flushed = False

    def _flush_pending_channels(self):
        self.flushed = True


def _host(alive):
    return types.SimpleNamespace(
        scanner=_Scanner(alive),
        _get_validator_class=lambda: _Validator,
        progress_manager=types.SimpleNamespace(complete_progress=lambda *a, **k: None),
        language_manager=types.SimpleNamespace(tr=lambda key, default='': default),
        stats_label=types.SimpleNamespace(setText=lambda *a, **k: None),
        _refresh_failure_reason_entry=lambda: None,
        _set_browse_model=lambda: None,
    )


def _noop_single_shot(monkeypatch):
    monkeypatch.setattr(
        scan_dialog, 'QtCore',
        types.SimpleNamespace(QTimer=types.SimpleNamespace(
            singleShot=lambda *a, **k: None)))


def test_stop_scan_keeps_terminating_while_workers_alive(monkeypatch):
    _Validator.reset_counters()
    _noop_single_shot(monkeypatch)
    host = _host(alive=True)

    scan_dialog.ScanChannelDialog._finalize_stop_scan(host)

    assert _Validator.terminated == 1
    assert _Validator.resets == 0


def test_stop_scan_resets_after_workers_exit(monkeypatch):
    _Validator.reset_counters()
    _noop_single_shot(monkeypatch)
    host = _host(alive=False)

    scan_dialog.ScanChannelDialog._finalize_stop_scan(host)

    assert _Validator.destroyed == 1
    assert _Validator.resets == 1


def test_stop_validation_keeps_terminating_while_workers_alive(monkeypatch):
    _Validator.reset_counters()
    _noop_single_shot(monkeypatch)
    host = _host(alive=True)

    scan_dialog.ScanChannelDialog._finalize_stop_validation(host)

    assert _Validator.terminated == 1
    assert _Validator.resets == 0


def test_stop_validation_resets_after_workers_exit(monkeypatch):
    _Validator.reset_counters()
    _noop_single_shot(monkeypatch)
    host = _host(alive=False)

    scan_dialog.ScanChannelDialog._finalize_stop_validation(host)

    assert _Validator.destroyed == 1
    assert _Validator.resets == 1
