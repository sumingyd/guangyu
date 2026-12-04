"""订阅源同步测试：稳定键合并、删除墓碑、改名/删除并发与全局唯一启用源。"""

import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.favorites_service import FavoritesService
from services.lan_sync.engine import SyncEngine
from services.lan_sync.hlc import HLC, parse_hlc
from services.lan_sync.manager import SyncManager
from services.lan_sync.store import SyncStore

URL1 = 'http://live/one.m3u'
URL2 = 'http://live/two.m3u'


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


def _source(source_id, url, name, enabled=False, last_update=None):
    return {
        'source_id': source_id,
        'url': url,
        'name': name,
        'enabled': enabled,
        'last_update': last_update,
    }


def _device(tmp_path, name, sources):
    config = _FakeConfig()
    config.sources = [dict(source) for source in sources]
    store = SyncStore(str(tmp_path / f'{name}.db'))
    hlc = HLC(name)
    engine = SyncEngine(store, hlc, favorites_service=FavoritesService(_FakeConfig()),
                        config_manager=config)
    return config, engine


def _bump(hlc_text, device='devZ', delta=1_000):
    ms, counter, _ = parse_hlc(hlc_text)
    return f'{ms + delta:013d}-{counter:04d}-{device}'


def _enabled_ids(config):
    return [s['source_id'] for s in config.load_playlist_sources() if s.get('enabled')]


def test_source_roundtrip_keeps_ids_and_enabled_flags(tmp_path):
    config_a, engine_a = _device(tmp_path, 'aaa', [
        _source('id-1', URL1, '源一', enabled=True),
        _source('id-2', URL2, '源二'),
    ])
    config_b, engine_b = _device(tmp_path, 'bbb', [])

    assert engine_a.capture_local() >= 4
    snapshot = engine_a.snapshot()
    assert engine_b.merge(snapshot) >= 4
    assert engine_b.merge(snapshot) == 0  # 幂等
    assert engine_b.apply() >= 1
    assert engine_b.sources_changed == 2
    assert engine_b.apply() == 0  # 再写一次不应产生变化

    sources_b = config_b.load_playlist_sources()
    assert [s['source_id'] for s in sources_b] == ['id-1', 'id-2']
    assert [s['url'] for s in sources_b] == [URL1, URL2]
    assert [s['name'] for s in sources_b] == ['源一', '源二']
    assert _enabled_ids(config_b) == ['id-1']


def test_same_url_from_different_migrations_converges_to_one_id(tmp_path):
    # 两台设备升级前各有同一个地址，但各自的 source_id 不同
    config_a, engine_a = _device(tmp_path, 'aaa', [_source('a-1', URL1, '源一', True)])
    config_b, engine_b = _device(tmp_path, 'bbb', [_source('b-1', URL1, '源一', True)])
    engine_a.capture_local()
    engine_b.capture_local()

    engine_b.merge(engine_a.snapshot())
    engine_b.apply()
    sources_b = config_b.load_playlist_sources()
    assert len(sources_b) == 1 and sources_b[0]['source_id'] == 'a-1'

    # B 把落选的 ID 写成墓碑，A 合并后也只剩规范 ID
    engine_b.capture_local()
    engine_a.merge(engine_b.snapshot())
    engine_a.apply()
    sources_a = config_a.load_playlist_sources()
    assert [s['source_id'] for s in sources_a] == ['a-1']

    engine_a.capture_local()
    engine_b.merge(engine_a.snapshot())
    engine_b.apply()
    assert [s['source_id'] for s in config_b.load_playlist_sources()] == ['a-1']


def test_source_delete_tombstone_does_not_resurrect(tmp_path):
    config_a, engine_a = _device(tmp_path, 'aaa', [_source('id-1', URL1, '源一', True)])
    config_b, engine_b = _device(tmp_path, 'bbb', [])

    engine_a.capture_local()
    initial = engine_a.snapshot()
    engine_b.merge(initial)
    engine_b.apply()
    assert len(config_b.load_playlist_sources()) == 1

    config_b.sources = []
    engine_b.capture_local()
    assert engine_a.merge(engine_b.snapshot()) >= 1
    engine_a.apply()
    assert config_a.load_playlist_sources() == []

    # 旧快照里的「存在」不能把删除抵消掉
    assert engine_a.merge(initial) == 0
    engine_a.apply()
    assert config_a.load_playlist_sources() == []


def test_source_rename_and_delete_concurrent_newer_wins(tmp_path):
    config, engine = _device(tmp_path, 'aaa', [_source('id-1', URL1, '旧名称', True)])
    engine.capture_local()
    rows = {row['field']: row for row in engine.snapshot()}
    present_hlc = rows['present']['hlc']
    delete_hlc = _bump(present_hlc, delta=1_000)

    engine.merge([
        {'entity': 'playlist_source', 'key': 'id-1', 'field': 'present',
         'value': False, 'hlc': delete_hlc},
    ])
    engine.apply()
    assert config.load_playlist_sources() == []

    # 改名比删除更晚：改名时同时刷新 present，源应重新出现并使用新名称
    rename_hlc = _bump(delete_hlc, delta=1_000)
    engine.merge([
        {'entity': 'playlist_source', 'key': 'id-1', 'field': 'name',
         'value': '新名称', 'hlc': rename_hlc},
        {'entity': 'playlist_source', 'key': 'id-1', 'field': 'present',
         'value': True, 'hlc': rename_hlc},
    ])
    engine.apply()
    sources = config.load_playlist_sources()
    assert len(sources) == 1 and sources[0]['name'] == '新名称'
    assert _enabled_ids(config) == ['id-1']

    # 删除比改名更晚：删除胜出
    later_delete = _bump(rename_hlc, delta=1_000)
    engine.merge([
        {'entity': 'playlist_source', 'key': 'id-1', 'field': 'present',
         'value': False, 'hlc': later_delete},
    ])
    engine.apply()
    assert config.load_playlist_sources() == []


def test_enabled_state_syncs_per_source_and_allows_multiple(tmp_path):
    config_a, engine_a = _device(tmp_path, 'aaa', [
        _source('id-1', URL1, '源一', True),
        _source('id-2', URL2, '源二', True),
    ])
    config_b, engine_b = _device(tmp_path, 'bbb', [])

    engine_a.capture_local()
    engine_b.merge(engine_a.snapshot())
    engine_b.apply()
    # 两个源同时启用，不会被收敛成一个
    assert _enabled_ids(config_b) == ['id-1', 'id-2']

    # B 只关掉其中一个：A 合并后按该条源自己的 HLC 更新，另一个保持启用
    sources_b = config_b.load_playlist_sources()
    for source in sources_b:
        if source['source_id'] == 'id-1':
            source['enabled'] = False
    config_b.save_playlist_sources(sources_b)
    engine_b.capture_local()
    engine_a.merge(engine_b.snapshot())
    engine_a.apply()
    assert _enabled_ids(config_a) == ['id-2']
    assert _enabled_ids(config_b) == ['id-2']


def test_enabled_field_merge_is_per_source_lww(tmp_path):
    config, engine = _device(tmp_path, 'aaa', [
        _source('id-1', URL1, '源一', True),
        _source('id-2', URL2, '源二', False),
    ])
    engine.capture_local()
    rows = {(row['key'], row['field']): row for row in engine.snapshot()}

    # 不同源各自的启用记录独立合并，互不覆盖
    engine.merge([
        {'entity': 'playlist_source', 'key': 'id-1', 'field': 'enabled',
         'value': False, 'hlc': _bump(rows[('id-1', 'enabled')]['hlc'], delta=1_000)},
        {'entity': 'playlist_source', 'key': 'id-2', 'field': 'enabled',
         'value': True, 'hlc': _bump(rows[('id-2', 'enabled')]['hlc'], delta=1_000)},
    ])
    engine.apply()
    assert _enabled_ids(config) == ['id-2']

    # 同一源并发切换时按 HLC 取较新者
    engine.merge([
        {'entity': 'playlist_source', 'key': 'id-2', 'field': 'enabled',
         'value': False,
         'hlc': _bump(rows[('id-2', 'enabled')]['hlc'], delta=3_000)},
    ])
    engine.apply()
    assert _enabled_ids(config) == []


def _wait(predicate, timeout=40.0, retry=None):
    """轮询等待条件成立；条件未成立时可按需重新触发同步。

    不依赖一次固定等待：超时前一直轮询明确的成功条件，超时后由调用方的
    断言给出具体失败信息；retry 用于唤醒可能已在同步轮次中丢失的后台请求。
    """
    deadline = time.time() + timeout
    while True:
        if predicate():
            return True
        if time.time() >= deadline:
            return False
        if retry is not None:
            retry()
        time.sleep(0.2)


def _wait_sync(manager, predicate, timeout=40.0):
    """等待后台同步把目标状态带到对端；轮询期间持续请求同步。

    sync_interval 是 30 秒，只在条件不成立时重新请求一次，避免唤醒消息
    恰好落在同步轮次中间而只能等下一轮定时同步。
    """
    return _wait(predicate, timeout=timeout, retry=manager.request_sync)


def test_two_managers_sync_sources_and_enabled_flags(tmp_path):
    config_a = _FakeConfig()
    config_a.sources = [_source('id-1', URL1, '源一', True)]
    config_b = _FakeConfig()
    config_b.sources = [_source('id-1', URL1, '源一', True)]

    manager_a = SyncManager(
        FavoritesService(_FakeConfig()), str(tmp_path / 'a_cfg'), str(tmp_path / 'a_data'),
        port=0, sync_interval=30, config_manager=config_a)
    manager_b = SyncManager(
        FavoritesService(_FakeConfig()), str(tmp_path / 'b_cfg'), str(tmp_path / 'b_data'),
        port=0, sync_interval=30, config_manager=config_b)
    manager_b.pair_confirm = lambda info, sas: True

    try:
        assert manager_a.start() and manager_b.start()
        status_b = manager_b.status()
        manager_a.pair('127.0.0.1', status_b['port'], timeout=20)
        assert _wait(lambda: len(manager_b.list_peers()) == 1)
        # 先等配对后的首轮同步真正完成，再改本地配置，避免和唤醒轮交叉
        assert _wait_sync(manager_a, lambda: bool(manager_a.status().get('last_sync')))

        # A 新增第二个源：B 应拿到同名同 ID 的源，且 last_update 不跟着传播
        config_a.sources = [
            _source('id-1', URL1, '源一', True),
            _source('id-2', URL2, '源二', last_update='2026-01-01T00:00:00'),
        ]
        manager_a.request_sync()
        assert _wait_sync(manager_a,
                          lambda: [s['source_id'] for s in config_b.load_playlist_sources()]
                          == ['id-1', 'id-2'])
        by_id_b = {s['source_id']: s for s in config_b.load_playlist_sources()}
        assert by_id_b['id-2']['name'] == '源二'
        assert by_id_b['id-2']['last_update'] is None

        # B 改名并把两个源都启用：A 同步到同名，两个源同时启用（可聚合播放）
        renamed = [dict(s) for s in config_b.load_playlist_sources()]
        for source in renamed:
            source['name'] = '源二改' if source['source_id'] == 'id-2' else source['name']
            source['enabled'] = True
        config_b.save_playlist_sources(renamed)
        manager_b.request_sync()
        assert _wait_sync(manager_b, lambda: len(_enabled_ids(config_a)) == 2)
        by_id_a = {s['source_id']: s for s in config_a.load_playlist_sources()}
        assert by_id_a['id-2']['name'] == '源二改'
        assert _enabled_ids(config_a) == ['id-1', 'id-2']
        assert _enabled_ids(config_b) == ['id-1', 'id-2']

        # B 只关闭第一个源：A 保留第二个源启用，不会误关其它源
        toggled = [dict(s) for s in config_b.load_playlist_sources()]
        for source in toggled:
            if source['source_id'] == 'id-1':
                source['enabled'] = False
        config_b.save_playlist_sources(toggled)
        manager_b.request_sync()
        assert _wait_sync(manager_b, lambda: _enabled_ids(config_a) == ['id-2'])
        assert _enabled_ids(config_b) == ['id-2']

        # B 删除第一个源：A 也只剩一个源，不会出现串名
        config_b.save_playlist_sources([
            s for s in config_b.load_playlist_sources() if s['source_id'] != 'id-1'])
        manager_b.request_sync()
        assert _wait_sync(manager_b,
                          lambda: [s['source_id'] for s in config_a.load_playlist_sources()]
                          == ['id-2'])
        assert config_a.load_playlist_sources()[0]['name'] == '源二改'
    finally:
        manager_a.stop()
        manager_b.stop()
