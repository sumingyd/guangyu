"""离线补齐与设备间转发测试：全量快照经中间设备传播，重启后补回离线改动。"""

import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.favorites_service import FavoritesService
from services.lan_sync.manager import SyncManager

URL_A = 'http://live/a.m3u8'
URL_B = 'http://live/b.m3u8'
URL_C = 'http://live/c.m3u8'
SRC_A = 'http://live/src-a.m3u'
SRC_B = 'http://live/src-b.m3u'
SRC_C = 'http://live/src-c.m3u'


class _FakeConfig:
    def __init__(self):
        self.values = {}
        self.sources = []
        self._lock = threading.RLock()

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

    def load_playlist_sources(self):
        with self._lock:
            return [dict(source) for source in self.sources]

    def save_playlist_sources(self, sources):
        with self._lock:
            self.sources = [dict(source) for source in sources]
        return True


def _source(source_id, url):
    return {'source_id': source_id, 'url': url, 'name': source_id,
            'enabled': True, 'last_update': None}


def _wait(predicate, timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


class _Device:
    def __init__(self, tmp_path, name):
        self.config = _FakeConfig()
        self.favorites = FavoritesService(_FakeConfig())
        self.manager = SyncManager(
            self.favorites, str(tmp_path / f'{name}_cfg'), str(tmp_path / f'{name}_data'),
            port=0, sync_interval=2, config_manager=self.config)

    def source_urls(self):
        return [source['url'] for source in self.config.load_playlist_sources()]


def _pair(initiator, target):
    status = target.manager.status()
    initiator.manager.pair('127.0.0.1', status['port'], timeout=20)


def test_changes_are_relayed_through_middle_device(tmp_path):
    a = _Device(tmp_path, 'a')
    b = _Device(tmp_path, 'b')
    c = _Device(tmp_path, 'c')
    b.manager.pair_confirm = lambda info, sas: True
    try:
        assert a.manager.start() and b.manager.start() and c.manager.start()
        _pair(a, b)
        _pair(c, b)
        assert _wait(lambda: len(b.manager.list_peers()) == 2)

        # A 与 C 没有直接配对，改动要经 B 转发
        a.favorites.add_to_favorites({'url': URL_A, 'name': 'A 收藏'})
        a.config.sources = [_source('src-a', SRC_A)]
        a.manager.request_sync()
        assert _wait(lambda: c.favorites.get_favorite_urls() == [URL_A])
        assert _wait(lambda: c.source_urls() == [SRC_A])

        c.favorites.add_to_favorites({'url': URL_C, 'name': 'C 收藏'})
        c.config.sources = c.config.load_playlist_sources() + [_source('src-c', SRC_C)]
        c.manager.request_sync()
        assert _wait(lambda: sorted(a.favorites.get_favorite_urls()) == sorted([URL_A, URL_C]))
        assert _wait(lambda: sorted(a.source_urls()) == sorted([SRC_A, SRC_C]))

        assert [peer['device_id'] for peer in a.manager.list_peers()] == [
            b.manager.status()['device_id']]
        assert len(c.manager.list_peers()) == 1
    finally:
        for device in (a, b, c):
            device.manager.stop()


def test_offline_changes_catch_up_after_restart(tmp_path):
    a = _Device(tmp_path, 'a')
    b = _Device(tmp_path, 'b')
    b.manager.pair_confirm = lambda info, sas: True
    try:
        assert a.manager.start() and b.manager.start()
        _pair(a, b)
        assert _wait(lambda: len(a.manager.list_peers()) == 1)

        # A 离线期间，B 改了收藏与订阅源；A 自己也改了，但同步服务没运行
        a.manager.stop()
        b.favorites.add_to_favorites({'url': URL_B, 'name': 'B 收藏'})
        b.config.sources = [_source('src-b', SRC_B)]
        b.manager.request_sync()

        a.favorites.add_to_favorites({'url': URL_A, 'name': 'A 离线收藏'})
        a.config.sources = [_source('src-a', SRC_A)]

        # A 重新上线：启动时捕获离线改动，并补齐 B 期间的改动
        assert a.manager.start()
        assert _wait(lambda: sorted(b.favorites.get_favorite_urls()) == sorted([URL_A, URL_B]))
        assert _wait(lambda: sorted(b.source_urls()) == sorted([SRC_A, SRC_B]))
        assert _wait(lambda: sorted(a.favorites.get_favorite_urls()) == sorted([URL_A, URL_B]))
        assert _wait(lambda: sorted(a.source_urls()) == sorted([SRC_A, SRC_B]))
        assert _wait(lambda: int(a.manager.status().get('last_applied') or 0) >= 1)
    finally:
        a.manager.stop()
        b.manager.stop()
