"""局域网自动发现测试：UDP 广播互相发现，并可直接用发现结果完成配对。"""

import asyncio
import os
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.favorites_service import FavoritesService
from services.lan_sync.discovery import DiscoveryService
from services.lan_sync.identity import DeviceIdentity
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


def _free_udp_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]
    finally:
        sock.close()


def _wait(predicate, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_two_discovery_services_find_each_other(tmp_path):
    identity_a = DeviceIdentity.load_or_create(str(tmp_path / 'a.json'), '设备A')
    identity_b = DeviceIdentity.load_or_create(str(tmp_path / 'b.json'), '设备B')
    port_a = _free_udp_port()
    port_b = _free_udp_port()

    async def run():
        service_a = DiscoveryService(
            identity_a, listen_port=port_a,
            targets=[('127.0.0.1', port_b)], interval=0.5)
        service_b = DiscoveryService(
            identity_b, listen_port=port_b,
            targets=[('127.0.0.1', port_a)], interval=0.5)
        await service_a.start(9101)
        await service_b.start(9102)
        try:
            deadline = time.time() + 5
            while time.time() < deadline:
                if service_a.devices() and service_b.devices():
                    break
                await asyncio.sleep(0.05)

            found_a = {device['device_id']: device for device in service_a.devices()}
            found_b = {device['device_id']: device for device in service_b.devices()}
            assert identity_b.device_id in found_a
            assert identity_a.device_id in found_b
            assert found_a[identity_b.device_id]['host'] == '127.0.0.1'
            assert found_a[identity_b.device_id]['port'] == 9102
            assert found_a[identity_b.device_id]['name'] == '设备B'
        finally:
            await service_a.stop()
            await service_b.stop()

    asyncio.run(run())


def test_manager_discovers_and_pairs_without_manual_ip(tmp_path):
    service_a = FavoritesService(_FakeConfig())
    service_b = FavoritesService(_FakeConfig())
    udp_a = _free_udp_port()
    udp_b = _free_udp_port()
    manager_a = SyncManager(
        service_a, str(tmp_path / 'a_cfg'), str(tmp_path / 'a_data'),
        port=0, sync_interval=30,
        discovery_port=udp_a, discovery_targets=[('127.0.0.1', udp_b)],
        discovery_interval=0.5)
    manager_b = SyncManager(
        service_b, str(tmp_path / 'b_cfg'), str(tmp_path / 'b_data'),
        port=0, sync_interval=30,
        discovery_port=udp_b, discovery_targets=[('127.0.0.1', udp_a)],
        discovery_interval=0.5)
    manager_b.pair_confirm = lambda info, sas: True

    try:
        assert manager_a.start()
        assert manager_b.start()
        status_b = manager_b.status()

        assert _wait(lambda: any(
            device['device_id'] == status_b['device_id']
            for device in manager_a.list_discovered()))
        device = next(item for item in manager_a.list_discovered()
                      if item['device_id'] == status_b['device_id'])
        assert device['host'] == '127.0.0.1'
        assert device['port'] == status_b['port']
        assert manager_a.status()['discovered'] >= 1

        # 直接用发现结果配对，等效于原来手动输入 IP
        manager_a.pair(device['host'], device['port'], timeout=20)
        assert _wait(lambda: len(manager_b.list_peers()) == 1)

        service_a.add_to_favorites({'url': URL, 'name': 'CCTV-1'})
        assert _wait(lambda: service_b.get_favorite_urls() == [URL])
    finally:
        manager_a.stop()
        manager_b.stop()
