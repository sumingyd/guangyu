"""频道状态单一真源的回归测试。

频道状态原先同时存在三份：``app_state.channels``（聚合表）、
``ChannelListModel.channels``（Qt 模型）和窗口上的 ``_local_channels`` /
``_sub_channels``（两个来源块）。这些用例固定住三份数据在各类写入后的
可观察行为，后续把它们收敛到 ChannelStore 时不允许发生漂移。
"""

import os
import sys
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.qt_stub import ensure_qt_available

ensure_qt_available()

from core.application_state import app_state  # noqa: E402
from core.stores.channel_store import ChannelStore  # noqa: E402
from controllers.subscription_controller import SubscriptionController  # noqa: E402
from mixins.channel_browser_mixin import ChannelBrowserMixin  # noqa: E402
from models.channel_model import ChannelListModel  # noqa: E402
from tests.conftest import MockMainWindow  # noqa: E402


class _ChannelStateHost(MockMainWindow, ChannelBrowserMixin):
    """只提供频道状态相关依赖的最小窗口。"""

    def __init__(self):
        super().__init__()
        self.channel_model = ChannelListModel()
        self.subscription_ctrl = MagicMock()
        self.channel_ctrl = MagicMock()
        self.sub_channel_list = MagicMock()
        self.local_channel_list = MagicMock()
        self.sub_group_combo = MagicMock()
        self.sub_group_combo.currentText.return_value = ''
        self.local_group_combo = MagicMock()
        self.local_group_combo.currentText.return_value = ''


class _FakeSubscriptionController:
    """借用真实的 _apply_subscription_block，只替换通知出口。"""

    def __init__(self, window):
        self.window = window
        self.notified = 0

    _apply_subscription_block = SubscriptionController._apply_subscription_block

    def _notify_channels_updated(self):
        self.notified += 1


@pytest.fixture(autouse=True)
def _restore_app_state():
    original = app_state.channels
    app_state.channels = []
    try:
        yield
    finally:
        app_state.channels = original


def _local(url, name, **extra):
    channel = {'url': url, 'name': name}
    channel.update(extra)
    return channel


def _aggregate_names():
    return [c.get('name') for c in app_state.channels]


def _model_names(host):
    return [c.get('name') for c in host.channel_model.channels]


def test_apply_local_block_dedups_and_rebuilds_aggregate_and_model():
    host = _ChannelStateHost()
    host._sub_channels = [_local('http://s/1', 'S1')]

    host._apply_local_block(
        [_local('http://l/1', 'L1'), _local('http://l/1', 'L1-dup')],
        '/tmp/local.m3u',
    )

    assert [c['name'] for c in host._local_channels] == ['L1']
    assert host._local_channels[0]['source'] == ''
    # 聚合表：本地块在前、订阅块在后
    assert _aggregate_names() == ['L1', 'S1']
    assert _model_names(host) == ['L1', 'S1']
    # 页签数据源不受聚合顺序影响，订阅块原样保留
    assert [c['name'] for c in host._sub_channels] == ['S1']


def test_apply_subscription_block_preserves_local_and_carries_state():
    host = _ChannelStateHost()
    host._local_channels = [_local('http://l/1', 'L1')]
    host._sub_channels = [
        {'url': 'http://s/1', 'name': 'S1', 'validity': 'valid', 'status': '有效'},
    ]

    ctrl = _FakeSubscriptionController(host)
    ctrl._apply_subscription_block([
        _local('http://s/1', 'S1-new'),
        _local('http://s/2', 'S2'),
        _local('http://s/2', 'S2-dup'),
    ])

    assert ctrl.notified == 1
    assert [c['name'] for c in host._sub_channels] == ['S1-new', 'S2']
    # 同 URL 的检测结果重载后保留
    assert host._sub_channels[0]['validity'] == 'valid'
    assert host._sub_channels[0]['status'] == '有效'
    # 本地块不被订阅刷新影响
    assert [c['name'] for c in host._local_channels] == ['L1']
    assert _aggregate_names() == ['L1', 'S1-new', 'S2']
    assert _model_names(host) == ['L1', 'S1-new', 'S2']


def test_aggregate_dedups_cross_block_and_keeps_local_first():
    host = _ChannelStateHost()
    host._sub_channels = [
        _local('http://dup/1', 'SUB-dup', group='订阅组'),
        _local('http://s/2', 'S2'),
    ]
    host._apply_local_block([_local('http://dup/1', 'LOCAL')], '/tmp/local.m3u')

    names = _aggregate_names()
    assert names == ['LOCAL', 'S2'], '跨块重复地址只保留本地块条目'
    # 订阅块自身仍保留重复条目，页签显示与聚合表口径不同
    assert [c['name'] for c in host._sub_channels] == ['SUB-dup', 'S2']
    # 聚合时订阅条目的缺失元数据会补到保留下来的本地条目上
    assert host._local_channels[0]['group'] == '订阅组'
    assert _model_names(host) == names


def test_app_state_channels_returns_isolated_copy():
    host = _ChannelStateHost()
    host._apply_local_block([_local('http://l/1', 'L1')], '/tmp/local.m3u')

    snapshot = app_state.channels
    snapshot[0]['name'] = 'MUTATED'
    snapshot.append(_local('http://x/1', 'X'))

    assert [c['name'] for c in host._local_channels] == ['L1']
    assert _aggregate_names() == ['L1']


def test_rebuild_is_idempotent_for_same_blocks():
    host = _ChannelStateHost()
    host._sub_channels = [_local('http://s/1', 'S1')]
    host._apply_local_block([_local('http://l/1', 'L1')], '/tmp/local.m3u')

    first = host._rebuild_channel_aggregation()
    second = host._rebuild_channel_aggregation()

    assert [c['name'] for c in first] == ['L1', 'S1']
    assert [c['name'] for c in second] == ['L1', 'S1']
    assert _aggregate_names() == ['L1', 'S1']


def test_bound_model_is_read_only_view_of_store():
    store = ChannelStore()
    model = ChannelListModel()
    model.bind_store(store)
    store.replace('local', [_local('http://l/1', 'L1')])
    store.rebuild()

    assert [c['name'] for c in model.channels] == ['L1']

    # store 变化后模型立即读到新聚合表，不需要再复制一份
    store.append('local', _local('http://l/2', 'L2'))
    store.rebuild()
    assert [c['name'] for c in model.channels] == ['L1', 'L2']

    with pytest.raises(RuntimeError):
        model.channels = []
