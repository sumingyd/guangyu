"""mpv 校验句柄归属回归测试。

复现：主线程 terminate_all/destroy_all_handles 销毁仍被工作线程 wait_for_event
使用的句柄，跨线程销毁会导致崩溃。
"""
import threading
import time

import services.mpv_validator_service as mod
from services.mpv_validator_service import MpvStreamValidator


class _FakeHandle:
    pass


def test_destroy_skips_handle_owned_by_live_worker(monkeypatch):
    handle = _FakeHandle()
    release = threading.Event()
    destroyed = []

    monkeypatch.setattr(mod, '_is_mpv_available', lambda: True)
    monkeypatch.setattr(mod, '_create_lightweight_mpv', lambda ctx: handle)
    monkeypatch.setattr(mod, '_mpv_set_property_string', lambda *a, **k: 0)
    monkeypatch.setattr(mod, '_mpv_send_command', lambda *a, **k: 0)
    monkeypatch.setattr(mod, '_mpv_get_property_string', lambda *a, **k: None)
    monkeypatch.setattr(mod, 'wait_for_event', lambda *a, **k: release.wait(5) and None)
    monkeypatch.setattr(mod, 'terminate_destroy_mpv', lambda h: destroyed.append(h))

    MpvStreamValidator._active_handles = []
    MpvStreamValidator._handle_owners = {}
    MpvStreamValidator._terminating = False
    MpvStreamValidator._semaphore = threading.Semaphore(1)

    validator = MpvStreamValidator()
    result_holder = {}

    def run():
        result_holder['result'] = validator.validate_stream('http://example.test/a.ts', timeout=5)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()

    deadline = time.time() + 3
    while time.time() < deadline and handle not in MpvStreamValidator._active_handles:
        time.sleep(0.02)
    assert handle in MpvStreamValidator._active_handles

    # 工作线程还活着：主线程不能销毁句柄
    MpvStreamValidator.destroy_all_handles()
    assert destroyed == []
    assert handle in MpvStreamValidator._active_handles

    # 通知退出并放行等待，句柄应由工作线程自己销毁
    MpvStreamValidator.set_terminating()
    release.set()
    worker.join(timeout=5)

    assert not worker.is_alive()
    assert destroyed == [handle]
    assert handle not in MpvStreamValidator._active_handles
    assert handle not in MpvStreamValidator._handle_owners
