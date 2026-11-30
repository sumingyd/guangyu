"""同步管理器端到端测试：两台桌面设备在本机回环配对并双向同步收藏。"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.favorites_service import FavoritesService
from services.lan_sync.manager import SyncManager

URL = 'http://live/1.m3u8'


class _FakeConfig:
    def __init__(self):
        self.values = {}

    def get_value(self, section, key, default=None):
        return self.values.get((section, key), default)

    def set_value(self, section, key, value):
        self.values[(section, key)] = value

    def remove_option(self, section, key):
        self.values.pop((section, key), None)

    def save_config(self, immediate=False):
        return True

    def flush(self):
        return True


def _wait(predicate, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_two_managers_pair_and_sync_favorites(tmp_path):
    service_a = FavoritesService(_FakeConfig())
    service_b = FavoritesService(_FakeConfig())
    manager_a = SyncManager(
        service_a, str(tmp_path / 'a_cfg'), str(tmp_path / 'a_data'),
        port=0, sync_interval=30)
    manager_b = SyncManager(
        service_b, str(tmp_path / 'b_cfg'), str(tmp_path / 'b_data'),
        port=0, sync_interval=30)
    manager_b.pair_confirm = lambda info, sas: True

    try:
        assert manager_a.start()
        assert manager_b.start()
        status_a = manager_a.status()
        status_b = manager_b.status()
        assert status_a['port'] and status_b['port']
        assert status_a['device_id'] and status_a['device_id'] != status_b['device_id']

        peer = manager_a.pair('127.0.0.1', status_b['port'], timeout=20)
        assert peer['device_id'] == status_b['device_id']
        assert _wait(lambda: len(manager_b.list_peers()) == 1)

        service_a.add_to_favorites({'url': URL, 'name': 'CCTV-1'})
        assert _wait(lambda: service_b.get_favorite_urls() == [URL])

        service_b.remove_from_favorites({'url': URL})
        assert _wait(lambda: service_a.get_favorite_urls() == [])

        # 再手动同步一轮也不会把已删除的收藏复活
        manager_a.sync_all(timeout=20)
        assert _wait(lambda: service_a.get_favorite_urls() == [] and
                     service_b.get_favorite_urls() == [])
    finally:
        manager_a.stop()
        manager_b.stop()


def test_manager_keeps_device_identity_across_restart(tmp_path):
    service = FavoritesService(_FakeConfig())
    config_dir = str(tmp_path / 'cfg')
    data_dir = str(tmp_path / 'data')

    first = SyncManager(service, config_dir, data_dir, port=0)
    assert first.start()
    device_id = first.status()['device_id']
    first.stop()

    second = SyncManager(service, config_dir, data_dir, port=0)
    assert second.start()
    try:
        assert second.status()['device_id'] == device_id
    finally:
        second.stop()
