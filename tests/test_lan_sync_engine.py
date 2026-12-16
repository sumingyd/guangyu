"""收藏同步引擎测试：捕获、合并、写回、墓碑与幂等。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.favorites_service import FavoritesService
from services.lan_sync.engine import FavoritesSyncEngine, is_local_media_url
from services.lan_sync.hlc import HLC, parse_hlc
from services.lan_sync.store import SyncStore

URL = 'http://live/1.m3u8'
LOCAL_URLS = (
    'content://com.android.externalstorage.documents/tree/primary%3AMovies/v.mp4',
    'file:///D:/media/a.mp4',
    'D:\\media\\a.mp4',
    '/storage/emulated/0/Movies/a.mp4',
    'cache/local_media_1798765432',
    'cache/local_folder_media/a.mp4',
)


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
    def __init__(self, tmp_path, name):
        self.service = FavoritesService(_FakeConfig())
        self.store = SyncStore(str(tmp_path / f'{name}.db'))
        self.hlc = HLC(name)
        self.engine = FavoritesSyncEngine(self.store, self.service, self.hlc)


def _bump(hlc_text, device='devZ', delta=1_000):
    ms, counter, _ = parse_hlc(hlc_text)
    return f'{ms + delta:013d}-{counter:04d}-{device}'


def test_capture_merge_apply_roundtrip_and_idempotent(tmp_path):
    a = _Device(tmp_path, 'aaa')
    b = _Device(tmp_path, 'bbb')
    a.service.set_favorite(
        {'url': URL, 'name': 'CCTV-1', 'logo': '1.png', 'group': '央视'}, True)

    assert a.engine.capture_local() >= 2
    snapshot = a.engine.snapshot()
    assert b.engine.merge(snapshot) >= 2
    # 重复合并同一批记录不产生新的写入
    assert b.engine.merge(snapshot) == 0
    assert b.engine.apply() >= 1

    assert b.service.get_favorite_urls() == [URL]
    favorite = b.service.get_favorites()[0]
    assert favorite['name'] == 'CCTV-1' and favorite['group'] == '央视'


def test_delete_writes_tombstone_and_does_not_resurrect(tmp_path):
    a = _Device(tmp_path, 'aaa')
    b = _Device(tmp_path, 'bbb')
    a.service.set_favorite({'url': URL, 'name': 'CCTV-1'}, True)
    a.engine.capture_local()
    initial = a.engine.snapshot()
    b.engine.merge(initial)
    b.engine.apply()
    assert b.service.get_favorite_urls() == [URL]

    b.service.remove_from_favorites({'url': URL})
    b.engine.capture_local()
    assert a.engine.merge(b.engine.snapshot()) >= 1
    a.engine.apply()
    assert a.service.get_favorite_urls() == []

    # 再把最初「已收藏」的快照合并回来，不能把删除抵消掉
    assert a.engine.merge(initial) == 0
    a.engine.apply()
    assert a.service.get_favorite_urls() == []

    # 删除后再重新收藏，新的收藏状态仍然可以传播
    b.service.set_favorite({'url': URL, 'name': 'CCTV-1'}, True)
    b.engine.capture_local()
    assert a.engine.merge(b.engine.snapshot()) >= 1
    a.engine.apply()
    assert a.service.get_favorite_urls() == [URL]


def test_newer_field_value_wins_per_field(tmp_path):
    a = _Device(tmp_path, 'aaa')
    a.service.set_favorite({'url': URL, 'name': 'Old', 'group': '央视'}, True)
    a.engine.capture_local()
    rows = {row['field']: row for row in a.engine.snapshot()}

    a.engine.merge([
        {'entity': 'favorite', 'key': URL, 'field': 'name', 'value': 'New',
         'hlc': _bump(rows['name']['hlc'])},
    ])
    a.engine.apply()
    favorite = a.service.get_favorites()[0]
    # 只更新名称，分组不受影响
    assert favorite['name'] == 'New'
    assert favorite['group'] == '央视'


def test_empty_metadata_does_not_overwrite_existing(tmp_path):
    a = _Device(tmp_path, 'aaa')
    b = _Device(tmp_path, 'bbb')
    a.service.set_favorite({'url': URL, 'name': 'CCTV-1'}, True)
    a.engine.capture_local()

    # B 只知道 URL、名称未知：不应生成空的 name 记录
    b.service.set_favorite({'url': URL}, True)
    b.engine.capture_local()
    fields = {row['field'] for row in b.engine.snapshot()}
    assert fields == {'present'}

    a.engine.merge(b.engine.snapshot())
    a.engine.apply()
    assert a.service.get_favorites()[0]['name'] == 'CCTV-1'


def test_change_listener_fires_on_local_write():
    service = FavoritesService(_FakeConfig())
    calls = []
    service.set_change_listener(lambda: calls.append(1))
    service.set_favorite({'url': URL}, True)
    assert calls


# --------------------------------------------------------- 本地媒体条目过滤

def test_is_local_media_url_covers_every_import_shape():
    for url in LOCAL_URLS:
        assert is_local_media_url(url), url
    for url in (URL, 'https://live/2.m3u8', 'rtp://239.0.0.1:1234',
                'udp://239.0.0.1:1234', '', None, '  '):
        assert not is_local_media_url(url), url


def test_local_media_favorites_never_enter_snapshot(tmp_path):
    a = _Device(tmp_path, 'aaa')
    for url in LOCAL_URLS:
        a.service.set_favorite({'url': url, 'name': '本地视频'}, True)
    a.service.set_favorite({'url': URL, 'name': 'CCTV-1'}, True)

    a.engine.capture_local()
    assert {row['key'] for row in a.engine.snapshot()} == {URL}

    # 本机收藏不受同步轮次影响：本地媒体条目原样保留，网络收藏照常
    assert a.engine.apply() == 0
    assert set(a.service.get_favorite_urls()) == {*LOCAL_URLS, URL}


def test_local_media_favorite_survives_remote_delete(tmp_path):
    a = _Device(tmp_path, 'aaa')
    a.service.set_favorite({'url': LOCAL_URLS[2], 'name': '本地视频'}, True)
    a.service.set_favorite({'url': URL, 'name': 'CCTV-1'}, True)
    a.engine.capture_local()

    rows = {row['key']: row for row in a.engine.snapshot()
            if row['field'] == 'present'}
    a.engine.merge([
        {'entity': 'favorite', 'key': URL, 'field': 'present', 'value': False,
         'hlc': _bump(rows[URL]['hlc'])},
    ])
    a.engine.apply()
    # 网络收藏按远端删除，本地媒体收藏不能被同步逻辑顺手删掉
    assert a.service.get_favorite_urls() == [LOCAL_URLS[2]]


def test_remote_local_media_favorite_record_is_dropped(tmp_path):
    b = _Device(tmp_path, 'bbb')
    legacy = [
        {'entity': 'favorite', 'key': LOCAL_URLS[0], 'field': 'present',
         'value': True, 'hlc': '0000000000001-0000-legacy'},
        {'entity': 'favorite', 'key': LOCAL_URLS[0], 'field': 'name',
         'value': '本地视频', 'hlc': '0000000000001-0000-legacy'},
    ]
    assert b.engine.merge(legacy) == 0
    assert b.engine.apply() == 0
    assert b.service.get_favorites() == []


def test_legacy_local_favorite_record_is_not_broadcast(tmp_path):
    # 修复前的老版本已经把本地媒体收藏写进了 sync.db
    b = _Device(tmp_path, 'bbb')
    b.engine._store.merge_records([
        {'entity': 'favorite', 'key': LOCAL_URLS[4], 'field': 'present',
         'value': True, 'hlc': '0000000000001-0000-legacy'},
        {'entity': 'favorite', 'key': LOCAL_URLS[4], 'field': 'name',
         'value': '本地音乐', 'hlc': '0000000000001-0000-legacy'},
    ])

    assert b.engine.snapshot() == []
    # 也不会因为这条历史记录在本机反向落地出一条死链收藏
    assert b.engine.apply() == 0
    assert b.service.get_favorites() == []

