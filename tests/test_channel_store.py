"""ChannelStore 单元测试：唯一存储 + 只读派生视图。"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.stores.channel_store import ChannelStore, LOCAL, SUBSCRIPTION  # noqa: E402


def _ch(url, name, **extra):
    channel = {'url': url, 'name': name}
    channel.update(extra)
    return channel


def test_blocks_and_aggregate_are_read_only_views():
    store = ChannelStore()
    store.replace(LOCAL, [_ch('http://a/1', 'A')])
    store.replace(SUBSCRIPTION, [_ch('http://a/2', 'B')])

    local = store.local_channels
    sub = store.subscription_channels
    aggregate = store.channels

    assert list(local) == [_ch('http://a/1', 'A')]
    assert list(sub) == [_ch('http://a/2', 'B')]
    assert aggregate == []
    for view in (local, sub, aggregate):
        assert not hasattr(view, 'append')


def test_rebuild_derives_aggregate_and_keeps_block_duplicates():
    store = ChannelStore()
    store.replace(LOCAL, [_ch('http://dup/1', 'L')])
    store.replace(SUBSCRIPTION, [_ch('http://dup/1', 'S-dup'), _ch('http://s/2', 'S2')])

    rebuilt = store.rebuild()

    assert [c['name'] for c in rebuilt] == ['L', 'S2']
    assert [c['name'] for c in store.subscription_channels] == ['S-dup', 'S2']


def test_commands_only_touch_the_single_storage():
    store = ChannelStore()
    store.replace(LOCAL, [_ch('http://a/1', 'A'), _ch('http://a/2', 'B')])

    store.append(LOCAL, _ch('http://a/3', 'C'))
    store.insert(LOCAL, 1, _ch('http://a/4', 'D'))
    store.update_at(LOCAL, 0, {'name': 'A2'})
    store.set_at(LOCAL, 1, _ch('http://a/5', 'E'))
    store.remove_at(LOCAL, 2)
    store.sort(LOCAL, key=lambda ch: ch['name'])

    assert [c['name'] for c in store.local_channels] == ['A2', 'C', 'E']


def test_remove_indices_deletes_descending_without_offset():
    store = ChannelStore()
    store.replace(LOCAL, [_ch(f'http://a/{i}', str(i)) for i in range(5)])

    store.remove_indices(LOCAL, [1, 3])

    assert [c['name'] for c in store.local_channels] == ['0', '2', '4']


def test_clear_scope_and_clear_all():
    store = ChannelStore()
    store.replace(LOCAL, [_ch('http://a/1', 'A')])
    store.replace(SUBSCRIPTION, [_ch('http://a/2', 'B')])
    store.rebuild()

    store.clear(LOCAL)
    assert list(store.local_channels) == []
    assert list(store.subscription_channels) == [_ch('http://a/2', 'B')]

    store.clear()
    assert list(store.subscription_channels) == []
    assert list(store.channels) == []


def test_snapshot_and_get_channel_are_isolated_copies():
    store = ChannelStore()
    store.replace(LOCAL, [_ch('http://a/1', 'A')])
    store.rebuild()

    snapshot = store.snapshot()
    snapshot[0]['name'] = 'MUTATED'
    indexed = store.get_channel_by_index(0)
    indexed['name'] = 'MUTATED'

    assert store.channels[0]['name'] == 'A'


def test_unknown_scope_is_rejected():
    store = ChannelStore()
    with pytest.raises(ValueError):
        store.replace('unknown', [])
