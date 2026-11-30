"""Android 局域网同步桥接测试：设置启停、状态 JSON 与配对确认队列。"""

import importlib.util
import json
import os
import sys
import threading
import time
from concurrent.futures import Future

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_SPEC = importlib.util.spec_from_file_location(
    'android_bridge_under_test',
    os.path.join(ROOT, 'android', 'app', 'src', 'main', 'python', 'android_bridge.py'))
bridge = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(bridge)


class _FakeConfig:
    def __init__(self):
        self.sync = {'enabled': False, 'device_name': '', 'port': 8787}
        self.flushed = 0

    def load_sync_settings(self):
        return dict(self.sync)

    def save_sync_settings(self, enabled=False, device_name='', port=8787):
        self.sync = {'enabled': bool(enabled), 'device_name': device_name, 'port': int(port)}
        return True

    def flush(self):
        self.flushed += 1
        return True


class _FakeContext:
    def __init__(self, config):
        self._config = config

    def get_config(self):
        return self._config


class _FakeManager:
    def __init__(self):
        self.running = False
        self.configured = None
        self.stopped = 0
        self.removed = []
        self.pair_future = None

    def configure(self, enabled=True, port=None, device_name=None):
        self.running = bool(enabled)
        self.configured = (port, device_name)
        return True

    def stop(self):
        self.running = False
        self.stopped += 1

    def is_running(self):
        return self.running

    def status(self):
        return {
            'running': self.running,
            'port': 8787,
            'device_name': '手机',
            'device_id': 'dev-phone',
            'peers': 1,
            'discovered': 2,
            'conflicts': 1,
            'syncing': False,
            'last_sync': '2026-01-01T00:00:00',
            'last_error': '',
        }

    def list_peers(self):
        return [{'device_id': 'dev-pc', 'name': '客厅电脑', 'host': '192.168.1.2', 'port': 8787}]

    def list_discovered(self):
        return [{'device_id': 'dev-pc', 'name': '客厅电脑', 'host': '192.168.1.2', 'port': 8787}]

    def list_conflicts(self, limit=20):
        return [{
            'id': 1, 'entity': 'favorite', 'key': 'http://live/1.m3u8', 'field': 'name',
            'winner': 'local', 'local_value': '本机名', 'remote_value': '对方名',
            'local_hlc': '0000000002000-0000-deva', 'remote_hlc': '0000000001000-0000-devb',
            'device': 'devb', 'created_at': '2026-01-01 00:00:00',
        }]

    def request_sync(self):
        self.synced = True

    def remove_peer(self, device_id):
        self.removed.append(device_id)
        return True

    def pair_async(self, host, port, on_waiting=None):
        if on_waiting is not None:
            on_waiting({'device_id': 'dev-pc'}, '654321')
        self.pair_future = Future()
        return self.pair_future


def _install(monkeypatch):
    config = _FakeConfig()
    manager = _FakeManager()
    monkeypatch.setattr(bridge, '_get_ctx', lambda: _FakeContext(config))
    monkeypatch.setattr(bridge, '_get_favorites_service', lambda: object())
    monkeypatch.setattr(bridge, '_sync_manager', manager)
    monkeypatch.setattr(bridge, '_sync_pending_pair', None)
    monkeypatch.setattr(bridge, '_sync_pair_requests', {})
    monkeypatch.setattr(bridge, '_sync_revision', 0)
    return config, manager


def _loads(raw):
    data = json.loads(raw)
    assert 'error' not in data, data
    return data


def test_set_sync_settings_persists_and_starts(monkeypatch):
    config, manager = _install(monkeypatch)

    data = _loads(bridge.set_sync_settings('true', '我的手机', '9000'))
    assert config.sync == {'enabled': True, 'device_name': '我的手机', 'port': 9000}
    assert manager.configured == (9000, '我的手机')
    assert data['running'] is True
    assert data['peers'] == 1

    raw = _loads(bridge.set_sync_settings('false', '我的手机', '9000'))
    assert manager.stopped == 1
    assert raw['running'] is False


def test_status_includes_peers_discovered_and_settings(monkeypatch):
    config, manager = _install(monkeypatch)
    config.sync = {'enabled': True, 'device_name': '我的手机', 'port': 8787}
    manager.running = True

    data = _loads(bridge.get_sync_status_json())
    assert data['enabled'] is True
    assert data['running'] is True
    assert data['peers'] == 1 and data['discovered'] == 2
    assert data['device_id'] == 'dev-phone'
    assert data['conflicts'] == 1
    assert data['pairing']['active'] is False

    assert _loads(bridge.get_sync_peers_json())[0]['device_id'] == 'dev-pc'
    assert _loads(bridge.get_sync_discovered_json())[0]['host'] == '192.168.1.2'
    conflict = _loads(bridge.get_sync_conflicts_json('5'))[0]
    assert '保留本机' in conflict['summary']
    assert conflict['created_at'] == '2026-01-01 00:00:00'


def test_pairing_request_is_exposed_and_resolved(monkeypatch):
    _install(monkeypatch)
    result = {}

    def _wait_confirm():
        result['approved'] = bridge._sync_pair_confirm(
            {'device_id': 'dev-pc', 'name': '客厅电脑'}, '123456')

    worker = threading.Thread(target=_wait_confirm, daemon=True)
    worker.start()

    deadline = time.time() + 3
    request = None
    while time.time() < deadline:
        payload = _loads(bridge.get_sync_pairing_request_json())
        if payload.get('pending'):
            request = payload
            break
        time.sleep(0.02)

    assert request is not None
    assert request['sas'] == '123456'
    assert request['name'] == '客厅电脑'

    assert _loads(bridge.resolve_sync_pairing(request['id'], 'true'))['resolved'] is True
    worker.join(3)
    assert result['approved'] is True


def test_pair_sync_device_reports_completion(monkeypatch):
    _install(monkeypatch)
    bridge._sync_manager.running = True

    started = _loads(bridge.pair_sync_device('192.168.1.2', '8787'))
    assert started['started'] is True

    bridge._sync_manager.pair_future.set_result({'device_id': 'dev-pc', 'name': '客厅电脑'})
    deadline = time.time() + 3
    pairing = None
    while time.time() < deadline:
        data = _loads(bridge.get_sync_status_json())
        if data['pairing']['done']:
            pairing = data['pairing']
            break
        time.sleep(0.02)

    assert pairing is not None
    assert pairing['ok'] is True
    assert pairing['name'] == '客厅电脑'
    assert pairing['sas'] == '654321'
