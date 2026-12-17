"""桌面端频道批量/单条写回与隐藏无效频道的回归测试。"""
import asyncio
import threading
from types import SimpleNamespace

import server.routes as routes
import utils.thread_safety as thread_safety
from core.stores.channel_store import ChannelStore
from models.channel_model import ChannelListModel
from services.channel_dedup_service import merge_channel_blocks_with_origin


class _Req:
    def __init__(self, match=None, body=None, query=None):
        self.match_info = match or {}
        self._body = body or {}
        self.rel_url = SimpleNamespace(query=query or {})

    async def json(self):
        return self._body


class _FakeCtx:
    def __init__(self, channels):
        self._channels = channels
        self._channels_lock = threading.Lock()
        self.saved = False

    def get_all_channels(self):
        return [dict(c) for c in self._channels]

    def _save_channels_to_cache(self):
        self.saved = True


class _FakeMW:
    def __init__(self, local, sub):
        self.channel_store = ChannelStore()
        self.channel_store.replace('local', local)
        self.channel_store.replace('subscription', sub)
        self.rebuilt = 0

    @property
    def _local_channels(self):
        return self.channel_store.local_channels

    @property
    def _sub_channels(self):
        return self.channel_store.subscription_channels

    def _rebuild_channel_aggregation(self):
        self.rebuilt += 1


def _install_fakes(monkeypatch, mw, ctx):
    monkeypatch.setattr(routes, 'get_main_window', lambda: mw)
    monkeypatch.setattr(routes, 'get_context', lambda: ctx)
    monkeypatch.setattr(routes, 'get_channel_model', lambda: None)
    monkeypatch.setattr(thread_safety, 'invoke_on_thread', lambda owner, fn: fn())


def test_update_uses_aggregate_origin_when_subscription_block_has_duplicates(monkeypatch):
    local = [{'url': 'http://a/x', 'name': 'A'}]
    sub = [
        {'url': 'http://a/y', 'name': 'B'},
        {'url': 'http://a/x', 'name': 'C'},  # 与本地重复，聚合时被去掉
        {'url': 'http://a/z', 'name': 'D'},
    ]
    mw = _FakeMW(local, sub)
    ctx = _FakeCtx(local + sub)
    _install_fakes(monkeypatch, mw, ctx)

    resp = asyncio.run(routes.handle_channel_update(
        _Req(match={'id': '2'}, body={'name': 'D2'})
    ))

    assert resp.status == 200
    assert sub[2]['name'] == 'D2'
    assert sub[1]['name'] == 'C', '不能把去重后下标的偏移错加到重复条目上'
    assert mw.rebuilt == 1


def test_delete_uses_aggregate_origin_when_subscription_block_has_duplicates(monkeypatch):
    local = [{'url': 'http://a/x', 'name': 'A'}]
    sub = [
        {'url': 'http://a/y', 'name': 'B'},
        {'url': 'http://a/x', 'name': 'C'},
        {'url': 'http://a/z', 'name': 'D'},
    ]
    mw = _FakeMW(local, sub)
    ctx = _FakeCtx(local + sub)
    _install_fakes(monkeypatch, mw, ctx)

    resp = asyncio.run(routes.handle_channel_delete(_Req(match={'id': '2'})))

    assert resp.status == 200
    assert [c['name'] for c in mw.channel_store.subscription_channels] == ['B', 'C']
    assert mw.rebuilt == 1


def test_batch_writeback_mutates_desktop_blocks_not_only_snapshot(monkeypatch):
    local = [{'url': 'http://a/1', 'name': 'A  B'}]
    mw = _FakeMW(local, [])
    ctx = _FakeCtx(local)
    _install_fakes(monkeypatch, mw, ctx)

    rules = {
        'remove_spaces': True,
        'remove_hd': False,
        'remove_brackets': False,
        'remove_channel_suffix': False,
        'normalize_cctv': False,
    }
    resp = asyncio.run(routes.handle_channels_batch(
        _Req(body={'action': 'clean_names', 'rules': rules})
    ))

    assert resp.status == 200
    assert local[0]['name'] == 'AB'
    assert mw.rebuilt == 1
    assert ctx.saved is False, '桌面端不应写独立模式缓存'


def test_import_writes_to_desktop_local_block(monkeypatch):
    local = []
    mw = _FakeMW(local, [])
    ctx = _FakeCtx([])
    _install_fakes(monkeypatch, mw, ctx)

    content = '#EXTM3U\n#EXTINF:-1,CCTV1\nhttp://a/1\n'
    resp = asyncio.run(routes.handle_channels_import(_Req(body={'content': content})))

    assert resp.status == 200
    assert len(mw.channel_store.local_channels) == 1
    assert mw.channel_store.local_channels[0]['url'] == 'http://a/1'
    assert mw.rebuilt == 1


def test_merge_origins_match_aggregate_order_without_side_effects():
    local = [{'url': 'http://a/x', 'name': 'A'}]
    sub = [
        {'url': 'http://a/y', 'name': 'B'},
        {'url': 'http://a/x', 'name': 'C'},
        {'url': 'http://a/z', 'name': 'D'},
    ]
    merged, origins = merge_channel_blocks_with_origin(local, sub, fill_missing=False)
    assert [c['name'] for c in merged] == ['A', 'B', 'D']
    assert origins == [('local', 0), ('subscription', 0), ('subscription', 2)]
    assert sub[1]['name'] == 'C'


def test_hide_invalid_keeps_changes_made_while_hidden():
    model = ChannelListModel()
    model.channels = [
        {'url': 'http://a/1', 'name': 'a', 'validity': 'valid'},
        {'url': 'http://a/2', 'name': 'b', 'validity': 'invalid'},
        {'url': 'http://a/3', 'name': 'c', 'validity': 'invalid'},
    ]
    model.hide_invalid()
    assert [c['name'] for c in model.channels] == ['a']

    # 隐藏期间编辑可见频道、追加新频道
    model.channels[0]['name'] = 'a2'
    model.channels.append({'url': 'http://a/4', 'name': 'd', 'validity': 'valid'})
    model.show_all()

    assert [c['name'] for c in model.channels] == ['a2', 'b', 'c', 'd']


def test_update_channel_by_url_does_not_emit_full_layout_change():
    model = ChannelListModel()
    model.channels = [
        {'url': 'http://a/1', 'name': 'a'},
        {'url': 'http://a/2', 'name': 'b'},
    ]
    layout_changes = []
    data_changes = []
    model.layoutChanged.connect(lambda: layout_changes.append(1))
    model.dataChanged.connect(lambda *a: data_changes.append(1))

    assert model.update_channel_by_url('http://a/2', {'name': 'b2'})
    assert model.channels[1]['name'] == 'b2'
    assert data_changes
    assert layout_changes == []
