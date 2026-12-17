"""局域网同步启停不得阻塞调用方的回归测试。"""

import threading
import time

import services.sync_service as sync_service


class _FakeConfig:
    def __init__(self, settings):
        self._settings = settings

    def load_sync_settings(self):
        return dict(self._settings)


class _FakeManager:
    start_error = ''

    def __init__(self, block=False):
        self.calls = []
        self._block = block
        self.configure_started = threading.Event()
        self.release = threading.Event()

    def stop(self):
        self.calls.append(('stop',))

    def configure(self, enabled=True, port=None, device_name=None):
        self.calls.append(('configure', enabled, port, device_name))
        if self._block:
            self.configure_started.set()
            self.release.wait(5)
        return True


def _wait(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_apply_sync_settings_returns_without_waiting(monkeypatch):
    manager = _FakeManager(block=True)
    monkeypatch.setattr(sync_service, '_manager', manager)

    started_at = time.monotonic()
    sync_service.apply_sync_settings(
        _FakeConfig({'enabled': True, 'port': 9001, 'device_name': '书房'}))
    elapsed = time.monotonic() - started_at

    assert elapsed < 0.5, f'设置保存不应等待同步服务启动，实际耗时 {elapsed:.2f}s'
    assert manager.configure_started.wait(2), '后台没有执行 configure'

    manager.release.set()
    assert _wait(lambda: manager.calls), '后台 configure 没有返回'
    assert manager.calls[0] == ('configure', True, 9001, '书房')


def test_disable_runs_stop_in_background(monkeypatch):
    manager = _FakeManager()
    monkeypatch.setattr(sync_service, '_manager', manager)

    sync_service.apply_sync_settings(_FakeConfig({'enabled': False}))

    assert _wait(lambda: manager.calls == [('stop',)]), '关闭同步没有在后台执行 stop'


def test_lifecycle_tasks_do_not_overlap(monkeypatch):
    manager = _FakeManager(block=True)
    monkeypatch.setattr(sync_service, '_manager', manager)

    sync_service.apply_sync_settings(_FakeConfig({'enabled': True, 'port': 8787}))
    assert manager.configure_started.wait(2)

    sync_service.apply_sync_settings(_FakeConfig({'enabled': False}))
    time.sleep(0.2)
    assert manager.calls == [('configure', True, 8787, '')], \
        '上一轮启动还没结束，后面的 stop 不能插队'

    manager.release.set()
    assert _wait(lambda: len(manager.calls) == 2 and manager.calls[1] == ('stop',))


def test_shutdown_waits_for_in_flight_start(monkeypatch):
    manager = _FakeManager(block=True)
    monkeypatch.setattr(sync_service, '_manager', manager)

    sync_service.apply_sync_settings(_FakeConfig({'enabled': True, 'port': 8787}))
    assert manager.configure_started.wait(2)

    stopper = threading.Thread(target=sync_service.shutdown_sync_service)
    stopper.start()
    time.sleep(0.2)
    assert stopper.is_alive(), '仍在启动时 shutdown 必须等它结束'
    assert ('stop',) not in manager.calls

    manager.release.set()
    stopper.join(3)
    assert not stopper.is_alive()
    assert ('stop',) in manager.calls
