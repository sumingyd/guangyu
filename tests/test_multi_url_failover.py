"""一个标题多地址：播放换线顺序

先在本频道自己的线路里按顺序换，全部试过才退到同名备用线路；
同名备用频道自己有多条线路时也取它还没试过的那一条。
加载失败换线与持续缓冲降级共用这同一套顺序。
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

from tests.qt_stub import ensure_qt_available

ensure_qt_available()

from controllers.playback_controller import PlaybackController
from services.channel_dedup_service import channel_line_label


class _Host:
    def __init__(self, channels):
        self.channel_model = SimpleNamespace(channels=channels)
        self.language_manager = SimpleNamespace(tr=lambda _k, d='': d)
        self.current_channel = None
        self.play_state = SimpleNamespace(is_live=True, is_idle=False,
                                          is_catchup_or_timeshift=False)
        self.player_controller = SimpleNamespace(is_playing=True,
                                                 get_buffer_state=lambda: {})
        self.messages = []

    def status_bar_show_message(self, message, timeout=0):
        self.messages.append(message)


def _controller(channels):
    ctrl = PlaybackController(_Host(channels))
    ctrl._buffer_watch_timer.stop()
    return ctrl


def test_failover_tries_own_lines_in_order_then_same_name_backup():
    channel = {'name': 'CCTV-1', 'url': 'http://a/1',
               'urls': ['http://a/1', 'http://a/2', 'http://a/3']}
    same_name = {'name': 'CCTV-1', 'url': 'http://b/1'}
    ctrl = _controller([channel, same_name])

    first = ctrl._next_line_channel(channel)
    assert first['url'] == 'http://a/2'
    assert channel_line_label(first) == '2/3'

    ctrl._tried_urls.update({'http://a/1', 'http://a/2'})
    second = ctrl._next_line_channel(channel)
    assert second['url'] == 'http://a/3'

    ctrl._tried_urls.add('http://a/3')
    assert ctrl._next_line_channel(channel) is None

    # 自己的线路试完才退到同名备用线路
    backup = ctrl._find_backup_channel(channel)
    assert backup['url'] == 'http://b/1'


def test_backup_channel_uses_its_untried_line():
    current = {'name': 'CCTV-1', 'url': 'http://a/1'}
    backup = {'name': 'CCTV-1', 'url': 'http://b/1', 'urls': ['http://b/1', 'http://b/2']}
    ctrl = _controller([current, backup])
    ctrl._tried_urls.update({'http://a/1', 'http://b/1'})

    found = ctrl._find_backup_channel(current)

    assert found['url'] == 'http://b/2'


# ==================== 持续缓冲降级：先本频道线路，后同名低分辨率 ====================


def test_buffering_degrade_tries_own_lines_in_order():
    channel = {'name': 'CCTV-1', 'url': 'http://a/1', 'resolution': '1920x1080',
               'urls': ['http://a/1', 'http://a/2', 'http://a/3']}
    lower = {'name': 'CCTV-1', 'url': 'http://b/1', 'resolution': '720x576'}
    ctrl = _controller([channel, lower])
    ctrl.play_channel = MagicMock()

    ctrl._degrade_on_buffering(channel)

    switched = ctrl.play_channel.call_args.args[0]
    assert switched['url'] == 'http://a/2'
    assert channel_line_label(switched) == '2/3'
    assert ctrl.play_channel.call_args.kwargs == {'auto': True}
    # 状态栏写明是第几条线路
    assert any('2/3' in msg for msg in ctrl.window.messages)


def test_buffering_degrade_uses_next_line_then_same_name_lower():
    channel = {'name': 'CCTV-1', 'url': 'http://a/1', 'resolution': '1920x1080',
               'urls': ['http://a/1', 'http://a/2']}
    lower = {'name': 'CCTV-1', 'url': 'http://b/1', 'resolution': '720x576'}
    ctrl = _controller([channel, lower])
    ctrl.play_channel = MagicMock()

    ctrl._degrade_on_buffering(channel)
    second_line = ctrl.play_channel.call_args.args[0]
    assert second_line['url'] == 'http://a/2'

    # 第二条线路也频繁缓冲：本频道线路用尽，才退到同名低分辨率频道
    ctrl.play_channel.reset_mock()
    ctrl._degrade_on_buffering(second_line)

    fallback = ctrl.play_channel.call_args.args[0]
    assert fallback['url'] == 'http://b/1'


def test_buffering_degrade_keeps_current_when_nothing_left():
    channel = {'name': 'CCTV-1', 'url': 'http://a/1',
               'urls': ['http://a/1', 'http://a/2']}
    ctrl = _controller([channel])
    ctrl.play_channel = MagicMock()
    ctrl._tried_urls.update({'http://a/2'})

    ctrl._degrade_on_buffering(channel)

    ctrl.play_channel.assert_not_called()
