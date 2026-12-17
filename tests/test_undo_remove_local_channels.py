"""PC-M13：删除频道的撤销命令。

覆盖：
- RemoveChannelCommand.undo 能把频道放回原位置（旧实现调用了不存在的
  beginResetRows/endResetRows，异常被吞后频道留在末尾）；
- RemoveLocalChannelsCommand 对本地列表的删除/恢复；
- push_applied 不会重复执行已经完成的界面删除。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.stores.channel_store import ChannelStore  # noqa: E402
from services.undo_stack import (  # noqa: E402
    RemoveChannelCommand,
    RemoveLocalChannelsCommand,
    UndoStack,
)


class _LocalWindow:
    """带 ChannelStore 的最小窗口：_local_channels 是 store 的只读视图。"""

    def __init__(self, channels):
        self.channel_store = ChannelStore()
        self.channel_store.replace('local', list(channels))

    @property
    def _local_channels(self):
        return self.channel_store.local_channels


class _Model:
    def __init__(self, channels):
        self.channels = [dict(ch) for ch in channels]

    def remove_channel(self, row):
        self.channels.pop(row)
        return True

    def add_channel(self, channel, is_from_file=False):
        self.channels.append(dict(channel))
        return True


def test_remove_channel_undo_restores_original_position():
    model = _Model([{'url': 'a'}, {'url': 'b'}, {'url': 'c'}])
    stack = UndoStack()

    assert stack.push(RemoveChannelCommand(model, 1)) is True
    assert [ch['url'] for ch in model.channels] == ['a', 'c']

    assert stack.undo() is True
    assert [ch['url'] for ch in model.channels] == ['a', 'b', 'c']


def test_remove_local_channels_command_round_trip():
    window = _LocalWindow([
        {'name': 'A', 'url': 'a'},
        {'name': 'B', 'url': 'b'},
        {'name': 'C', 'url': 'c'},
    ])
    changed = []

    command = RemoveLocalChannelsCommand(
        window, [(1, {'name': 'B', 'url': 'b'})],
        on_changed=lambda: changed.append('refresh'))

    assert command.execute() is True
    assert [ch['url'] for ch in window._local_channels] == ['a', 'c']

    assert command.undo() is True
    assert [ch['url'] for ch in window._local_channels] == ['a', 'b', 'c']
    assert changed == ['refresh', 'refresh']


def test_push_applied_does_not_execute_again():
    window = _LocalWindow([
        {'name': 'A', 'url': 'a'},
        {'name': 'B', 'url': 'b'},
    ])
    stack = UndoStack()
    command = RemoveLocalChannelsCommand(window, [(1, {'name': 'B', 'url': 'b'})])

    stack.push_applied(command)

    # 界面已经删过，push_applied 不能再次执行删除
    assert [ch['url'] for ch in window._local_channels] == ['a', 'b']
    assert stack.can_undo() is True


def test_favorites_delete_registers_undo(monkeypatch, tmp_path):
    """界面删除本地频道后，Ctrl+Z 能把条目恢复到原位置并写回文件。"""
    import controllers.favorites_controller as favorites_controller
    from tests.test_local_channel_delete import _channels, _confirm_all, _make_window

    path = tmp_path / 'local.m3u'
    path.write_text('#EXTM3U\n', encoding='utf-8')
    window = _make_window(_channels(), str(path))
    window.undo_stack = UndoStack()
    controller = favorites_controller.FavoritesController(window)
    _confirm_all(monkeypatch)

    controller._do_delete_local_channels([1])
    assert [ch['url'] for ch in window._local_channels] == [
        'http://live/1.m3u8', 'http://live/3.m3u8']

    assert window.undo_stack.undo() is True
    assert [ch['url'] for ch in window._local_channels] == [
        'http://live/1.m3u8', 'http://live/2.m3u8', 'http://live/3.m3u8']
    assert 'http://live/2.m3u8' in path.read_text(encoding='utf-8')

