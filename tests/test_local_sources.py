"""本地列表（多条本地源）：迁移、启停过滤与删除链路的最小验证。

用真实的 ServerContext / core.local_sources 逻辑跑，不依赖 Qt 与网络。
"""

import importlib.util
import json
import os
import threading
import time

import pytest

from core.local_sources import (
    DEFAULT_LOCAL_SOURCE_ID,
    count_channels_by_local_source,
    normalize_local_channel_sources,
    partition_local_channels,
)
from server.context import ServerContext


class FakeConfig:
    """只实现本地列表与订阅源读取的配置替身，config_dir 指向临时目录。"""

    def __init__(self, config_dir, local_sources=None, playlist_sources=None):
        self.config_dir = str(config_dir)
        self._local_sources = [dict(s) for s in (local_sources or [])]
        self._playlist_sources = list(playlist_sources or [])
        self.save_calls = 0

    def load_local_sources(self):
        return [dict(s) for s in self._local_sources]

    def save_local_sources(self, sources):
        self._local_sources = [dict(s) for s in sources]
        self.save_calls += 1

    def load_playlist_sources(self):
        return list(self._playlist_sources)


def _channel(name, source='', local_source=None, url=None):
    data = {
        'name': name,
        'url': url or f'http://example.com/{name}.m3u8',
        'group': '测试',
        'source': source,
    }
    if local_source is not None:
        data['local_source'] = local_source
    return data


def _write_cache(config_dir, channels):
    with open(config_dir / 'channels_cache.json', 'w', encoding='utf-8') as f:
        json.dump({'channels': channels}, f, ensure_ascii=False)


def _read_cache(config_dir):
    with open(config_dir / 'channels_cache.json', 'r', encoding='utf-8') as f:
        return json.load(f)['channels']


def _make_context(tmp_path, local_sources, cache_channels, playlist_sources=None):
    """构造一个只跑本地列表逻辑的 ServerContext（不启动网络线程）。"""
    _write_cache(tmp_path, cache_channels)
    ctx = ServerContext.__new__(ServerContext)
    ctx._main_window = None
    ctx._config = FakeConfig(tmp_path, local_sources, playlist_sources)
    ctx._channels = []
    ctx._channels_lock = threading.Lock()
    ctx._sources = []
    ctx._sources_lock = threading.Lock()
    ctx._epg_data = {}
    ctx._standalone = True
    # 防止 reload_if_needed 在空列表时触发真实的订阅源重载线程
    ctx._last_load_time = time.time()
    ctx._standalone_scanner = None
    ctx._epg_parser = None
    ctx._local_sources = [dict(s) for s in local_sources]
    ctx._local_sources_lock = threading.RLock()
    ctx._parked_local_channels = []
    ctx._load_channels_from_cache()
    return ctx


def _local_source(source_id, name, enabled=True, kind='import'):
    return {
        'local_source_id': source_id,
        'name': name,
        'enabled': enabled,
        'kind': kind,
        'created_at': '',
    }


def test_legacy_local_channels_migrate_to_default_entry(tmp_path):
    """旧缓存只有 source=''：迁到默认条目「本地频道」，频道数不变。"""
    legacy = [_channel('c1'), _channel('c2'), _channel('c3')]
    ctx = _make_context(tmp_path, [], legacy)

    assert len(ctx.get_all_channels()) == 3
    assert [s['local_source_id'] for s in ctx.get_local_sources()] == [DEFAULT_LOCAL_SOURCE_ID]
    entry = ctx.get_local_sources()[0]
    assert entry['name'] == '本地频道'
    assert entry['enabled'] is True
    assert entry['channel_count'] == 3
    # 旧语义不变：source 仍为空，仍是本地频道
    assert all(c['source'] == '' for c in ctx.get_all_channels())
    assert all(c['local_source'] == DEFAULT_LOCAL_SOURCE_ID for c in ctx.get_all_channels())
    # 迁移结果落盘 + 配置已回写
    cached = _read_cache(tmp_path)
    assert len(cached) == 3
    assert all(c['local_source'] == DEFAULT_LOCAL_SOURCE_ID for c in cached)
    assert ctx._config.save_calls >= 1


def test_channel_with_deleted_local_source_falls_back_to_default(tmp_path):
    """指向已删除条目的 local_source 也按无归属处理，归默认条目。"""
    channels = [_channel('c1', local_source='gone')]
    ctx = _make_context(tmp_path, [], channels)

    assert len(ctx.get_all_channels()) == 1
    assert ctx.get_all_channels()[0]['local_source'] == DEFAULT_LOCAL_SOURCE_ID


def test_disabled_local_source_hides_channels_but_keeps_data(tmp_path):
    sources = [_local_source('ls-a', 'A 列表'), _local_source('ls-b', 'B 列表', enabled=False)]
    channels = [
        _channel('a1', local_source='ls-a'),
        _channel('a2', local_source='ls-a'),
        _channel('b1', local_source='ls-b'),
        _channel('b2', local_source='ls-b'),
    ]
    ctx = _make_context(tmp_path, sources, channels)

    # 停用条目 B 的频道不出现在本地列表里，但缓存里仍有 4 条
    assert [c['name'] for c in ctx.get_all_channels()] == ['a1', 'a2']
    assert len(_read_cache(tmp_path)) == 4
    counts = ctx.get_local_channel_counts()
    assert counts == {'ls-a': 2, 'ls-b': 2}

    # 重新启用 B：频道回到列表
    assert ctx.set_local_source_enabled('ls-b', True) is True
    assert [c['name'] for c in ctx.get_all_channels()] == ['a1', 'a2', 'b1', 'b2']

    # 再停用 A：只剩 B 的频道
    assert ctx.set_local_source_enabled('ls-a', False) is True
    assert [c['name'] for c in ctx.get_all_channels()] == ['b1', 'b2']
    assert len(_read_cache(tmp_path)) == 4


def test_disabled_local_source_does_not_touch_subscription_channels(tmp_path):
    """订阅频道即使带了同名字段也不受本地列表启停影响。"""
    sources = [_local_source('ls-a', 'A 列表', enabled=False)]
    channels = [
        _channel('sub1', source='http://example.com/sub.m3u', local_source='ls-a'),
        _channel('a1', local_source='ls-a'),
    ]
    ctx = _make_context(
        tmp_path, sources, channels,
        playlist_sources=[{'url': 'http://example.com/sub.m3u', 'name': 'sub', 'enabled': True}],
    )
    assert [c['name'] for c in ctx.get_all_channels()] == ['sub1']
    # source 非空仍然是订阅频道（source_filter=sub 语义不变）
    assert ctx.get_all_channels()[0]['source'] == 'http://example.com/sub.m3u'


def test_delete_local_source_removes_only_its_channels(tmp_path):
    sources = [_local_source('ls-a', 'A 列表'), _local_source('ls-b', 'B 列表')]
    channels = [
        _channel('a1', local_source='ls-a'),
        _channel('b1', local_source='ls-b'),
        _channel('b2', local_source='ls-b'),
    ]
    ctx = _make_context(tmp_path, sources, channels)

    removed = ctx.delete_local_source('ls-a')

    assert removed == 1
    assert [c['name'] for c in ctx.get_all_channels()] == ['b1', 'b2']
    assert [s['local_source_id'] for s in ctx.get_local_sources()] == ['ls-b']
    cached = _read_cache(tmp_path)
    assert [c['name'] for c in cached] == ['b1', 'b2']


def test_delete_last_channel_prunes_empty_entry(tmp_path):
    sources = [_local_source('ls-a', 'A 列表')]
    ctx = _make_context(tmp_path, sources, [_channel('a1', local_source='ls-a')])

    assert ctx.delete_channel(0) is True

    assert ctx.get_all_channels() == []
    assert ctx.get_local_sources() == []


def test_clear_local_channels_drops_entries_and_parked(tmp_path):
    sources = [_local_source('ls-a', 'A 列表'), _local_source('ls-b', 'B 列表', enabled=False)]
    channels = [_channel('a1', local_source='ls-a'), _channel('b1', local_source='ls-b')]
    ctx = _make_context(tmp_path, sources, channels)

    removed = ctx.remove_all_local_channels()

    assert sorted(c['name'] for c in removed) == ['a1', 'b1']
    assert ctx.get_all_channels() == []
    assert ctx._parked_local_channels == []
    assert ctx.get_local_sources() == []
    assert _read_cache(tmp_path) == []


def test_pure_helpers_keep_legacy_empty_source_local():
    """纯函数层面：空 source 仍是本地；空 local_source 归默认条目。"""
    sources = []
    channels = [_channel('c1'), _channel('sub', source='http://example.com/a.m3u')]

    sources_changed, channels_changed = normalize_local_channel_sources(channels, sources)

    assert sources_changed is True and channels_changed is True
    assert channels[0]['local_source'] == DEFAULT_LOCAL_SOURCE_ID
    assert 'local_source' not in channels[1]
    visible, parked = partition_local_channels(channels, sources)
    assert visible == channels and parked == []
    assert count_channels_by_local_source(channels) == {DEFAULT_LOCAL_SOURCE_ID: 1}


def test_config_persists_local_sources(tmp_path, monkeypatch):
    """本地源定义落盘在 config.ini 的 [LocalSources] 段并能读回。"""
    import core.config_manager as config_manager_module
    from core.config_manager import ConfigManager

    monkeypatch.setattr(config_manager_module, 'get_config_dir', lambda: str(tmp_path))
    ConfigManager.reset_instance()
    try:
        manager = ConfigManager()
        manager.save_local_sources([
            _local_source('ls-a', 'A 列表'),
            _local_source('ls-b', 'B 列表', enabled=False, kind='scan'),
        ])
        manager.save_config(immediate=True)

        loaded = ConfigManager().load_local_sources()
        assert [s['local_source_id'] for s in loaded] == ['ls-a', 'ls-b']
        assert loaded[0]['name'] == 'A 列表'
        assert loaded[1]['enabled'] is False
        assert loaded[1]['kind'] == 'scan'

        # 删掉一条后计数键也要收缩，不留残留
        manager.save_local_sources([_local_source('ls-b', 'B 列表')])
        manager.save_config(immediate=True)
        assert manager.config.has_option('LocalSources', 'id_1') is False
        assert [s['local_source_id'] for s in manager.load_local_sources()] == ['ls-b']
    finally:
        ConfigManager.reset_instance()


def _load_android_bridge():
    bridge_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'android', 'app', 'src', 'main', 'python', 'android_bridge.py',
    )
    spec = importlib.util.spec_from_file_location('android_bridge_local_sources', bridge_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_bridge_local_source_api_round_trip(tmp_path, monkeypatch):
    """Kotlin 调用的 bridge 接口：导入建条目、启停隐藏、整条删除、手动添加归默认。"""
    ctx = _make_context(tmp_path, [], [])
    bridge = _load_android_bridge()
    monkeypatch.setattr(bridge, '_get_ctx', lambda: ctx)

    content = '#EXTM3U\n#EXTINF:-1,频道A\nhttp://example.com/a.m3u8\n'
    imported = json.loads(bridge.import_channels(content, '我的列表.m3u'))
    assert imported['imported'] == 1

    sources = json.loads(bridge.get_local_sources_json())
    assert len(sources) == 1
    assert sources[0]['name'] == '我的列表'
    assert sources[0]['channel_count'] == 1
    source_id = sources[0]['local_source_id']
    channel = ctx.get_all_channels()[0]
    assert channel['source'] == ''
    assert channel['local_source'] == source_id

    # 停用：频道从列表消失，但条目计数与缓存都还在
    assert json.loads(bridge.set_local_source_enabled(source_id, 'false'))['ok'] is True
    assert ctx.get_all_channels() == []
    assert json.loads(bridge.get_local_sources_json())[0]['channel_count'] == 1
    assert len(_read_cache(tmp_path)) == 1

    # 重新启用：频道回到列表
    assert json.loads(bridge.set_local_source_enabled(source_id, 'true'))['ok'] is True
    assert len(ctx.get_all_channels()) == 1

    # 整条删除：只删该条目的频道，条目也消失
    assert json.loads(bridge.delete_local_source(source_id))['deleted'] == 1
    assert ctx.get_all_channels() == []
    assert json.loads(bridge.get_local_sources_json()) == []

    # 手动添加频道：归默认条目「本地频道」
    assert json.loads(bridge.add_channel('http://example.com/manual.m3u8', '手动频道', ''))['idx'] == 0
    sources = json.loads(bridge.get_local_sources_json())
    assert [s['name'] for s in sources] == ['本地频道']
    assert sources[0]['channel_count'] == 1
    assert ctx.get_all_channels()[0]['local_source'] == sources[0]['local_source_id']

    # 清空本地频道：条目一起清掉
    cleared = json.loads(bridge.clear_local_channels(False))
    assert cleared['cleared'] == 1
    assert ctx.get_all_channels() == []
    assert json.loads(bridge.get_local_sources_json()) == []
