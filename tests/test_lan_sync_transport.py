"""同步传输层测试：真实 aiohttp 服务 + 客户端，本机回环完成配对与同步。"""

import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.favorites_service import FavoritesService
from services.lan_sync import crypto
from services.lan_sync.client import SyncClient, SyncError, parse_peer_address
from services.lan_sync.engine import FavoritesSyncEngine
from services.lan_sync.hlc import HLC
from services.lan_sync.identity import DeviceIdentity
from services.lan_sync.peers import PeerStore
from services.lan_sync.server import SyncServer
from services.lan_sync.store import SyncStore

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


class _Device:
    def __init__(self, tmp_path, name, confirm=None):
        self.identity = DeviceIdentity.generate(name)
        self.peers = PeerStore(str(tmp_path / f'{name}_peers.json'))
        self.service = FavoritesService(_FakeConfig())
        self.store = SyncStore(str(tmp_path / f'{name}.db'))
        self.engine = FavoritesSyncEngine(self.store, self.service, HLC(self.identity.device_id))
        self.server = SyncServer(
            self.engine, self.identity, self.peers, pair_confirm=confirm)

    async def close(self):
        await self.server.stop()
        self.store.close()


def test_parse_peer_address():
    assert parse_peer_address('192.168.1.20') == ('192.168.1.20', 8787)
    assert parse_peer_address('192.168.1.20:9000') == ('192.168.1.20', 9000)
    assert parse_peer_address('http://192.168.1.20:8787/x') == ('192.168.1.20', 8787)
    assert parse_peer_address('[fe80::1]:8787') == ('fe80::1', 8787)
    with pytest.raises(SyncError):
        parse_peer_address('')
    with pytest.raises(SyncError):
        parse_peer_address('192.168.1.20:99999')


def test_pair_and_sync_over_localhost(tmp_path):
    async def scenario():
        b = _Device(tmp_path, 'bbb', confirm=lambda info, sas: True)
        port_b = await b.server.start(0)
        a = _Device(tmp_path, 'aaa')
        client = SyncClient(a.identity, a.peers)

        hello = await client.hello('127.0.0.1', port_b)
        assert hello['device_id'] == b.identity.device_id
        assert hello['protocol'] == 1

        peer = await client.pair('127.0.0.1', port_b, my_port=0)
        assert peer['device_id'] == b.identity.device_id
        assert b.peers.get(a.identity.device_id) is not None

        # A 新增收藏并推送；B 合并后写回自己的收藏
        a.service.set_favorite({'url': URL, 'name': 'CCTV-1', 'group': '央视'}, True)
        a.engine.capture_local()
        data = await client.sync(peer, a.engine.snapshot())
        assert data['applied'] >= 2
        a.engine.merge(data['records'])
        a.engine.apply()
        assert b.service.get_favorite_urls() == [URL]
        assert b.service.get_favorites()[0]['name'] == 'CCTV-1'

        # B 删除收藏后，下一轮同步必须删除 A 的收藏（墓碑生效）
        b.service.remove_from_favorites({'url': URL})
        data2 = await client.sync(peer, a.engine.snapshot())
        a.engine.merge(data2['records'])
        a.engine.apply()
        assert b.service.get_favorite_urls() == []
        assert a.service.get_favorite_urls() == []

        # 配对密钥被破坏时，服务端拒绝解密
        bad_peer = dict(peer)
        bad_peer['key'] = crypto.b64e(os.urandom(32))
        with pytest.raises(SyncError):
            await client.sync(bad_peer, a.engine.snapshot())

        # 未配对设备一律 401
        stranger = DeviceIdentity.generate('ccc')
        stranger_peers = PeerStore(str(tmp_path / 'ccc_peers.json'))
        stranger_client = SyncClient(stranger, stranger_peers)
        with pytest.raises(SyncError):
            await stranger_client.sync(
                {'host': '127.0.0.1', 'port': port_b, 'key': crypto.b64e(os.urandom(32))},
                a.engine.snapshot())

        await b.close()

    asyncio.run(scenario())


def test_pair_rejected_by_user(tmp_path):
    async def scenario():
        b = _Device(tmp_path, 'bbb', confirm=lambda info, sas: False)
        port_b = await b.server.start(0)
        a = _Device(tmp_path, 'aaa')
        client = SyncClient(a.identity, a.peers)
        with pytest.raises(SyncError, match='拒绝'):
            await client.pair('127.0.0.1', port_b)
        assert a.peers.all() == []
        assert b.peers.all() == []
        await b.close()

    asyncio.run(scenario())
