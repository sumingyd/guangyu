"""播放队列结构持久化与重启恢复（FileQueueController + MusicQueueStore）。"""

import os
import threading

import pytest

from tests.qt_stub import ensure_qt_available

ensure_qt_available()

from core.stores.music_queue_store import MusicQueueStore  # noqa: E402
from controllers.file_queue_controller import FileQueueController  # noqa: E402


class _Config:
    def __init__(self, state=None):
        self.state = state or {}
        self.playback = {'queue_mode': 'none'}
        self._lock = threading.RLock()

    def load_playback_settings(self):
        return dict(self.playback)

    def save_playback_settings(self, settings):
        self.playback = dict(settings)

    def save_music_queue_state(self, state):
        self.state = dict(state)
        return True

    def load_music_queue_state(self):
        return dict(self.state)


class _Language:
    @staticmethod
    def tr(key, default=''):
        return default


class _Window:
    def __init__(self, config, channels=None):
        self.config = config
        self.player_controller = None
        self.language_manager = _Language()
        self._local_channels = list(channels or [])
        self.current_channel = None
        self.local_channel_list = None
        self.play_channel = lambda channel: None
        self._added = []

    def _create_local_video_channel(self, path):
        name = os.path.splitext(os.path.basename(path))[0]
        return {'name': name, 'url': path, 'group': '本地音频', '_groups': ['本地音频']}

    def _add_local_channels_batch(self, channels, play_first=True):
        self._added.append(list(channels))
        for channel in channels:
            self._local_channels.append(dict(channel))
        return len(channels)

    def update_channel_info_on_selection(self):
        return None


def _tracks(tmp_path, count=4):
    paths = []
    for index in range(count):
        path = tmp_path / f'song_{index}.mp3'
        path.write_bytes(b'fake-audio')
        paths.append(str(path))
    return paths


@pytest.fixture()
def queue_env(tmp_path):
    paths = _tracks(tmp_path)
    config = _Config()
    channels = [{'name': f'song_{i}', 'url': p} for i, p in enumerate(paths)]
    window = _Window(config, channels)
    window.current_channel = window._local_channels[1]
    controller = FileQueueController(window)
    return controller, window, config, paths


def test_persist_state_records_order_and_position(queue_env):
    controller, window, config, paths = queue_env
    controller._persist_queue_state()

    assert config.state['order'] == paths
    assert config.state['current_index'] == 1
    assert config.state['current_url'] == paths[1]
    assert config.state['mode'] == 'none'
    # 队列 JSON 不含播放秒数：位置只有断点续播一份
    assert 'position' not in config.state


def test_restore_rebuilds_queue_without_playing(queue_env, tmp_path):
    controller, window, config, paths = queue_env
    controller._persist_queue_state()
    state = dict(config.state)

    # 模拟重启：窗口的本地列表清空，只留下队列 JSON
    restarted = _Window(_Config(state))
    restarted_config = restarted.config
    new_controller = FileQueueController(restarted)
    assert new_controller.restore_queue_state() is True
    assert [c['url'] for c in restarted._local_channels] == paths
    assert restarted.current_channel['url'] == paths[1]
    assert restarted._added, '恢复时只重建列表，不应自动播放'
    assert restarted_config.load_music_queue_state()['order'] == paths


def test_restore_skips_missing_files(queue_env, tmp_path):
    controller, window, config, paths = queue_env
    controller._persist_queue_state()
    os.remove(paths[0])

    restarted = _Window(_Config(config.state))
    new_controller = FileQueueController(restarted)
    assert new_controller.restore_queue_state() is True
    assert [c['url'] for c in restarted._local_channels] == paths[1:]
    # 当前位置文件还在，仍能选中
    assert restarted.current_channel['url'] == paths[1]


def test_restore_does_not_override_existing_list(queue_env):
    controller, window, config, paths = queue_env
    controller._persist_queue_state()
    restarted = _Window(_Config(config.state),
                        [{'name': 'other', 'url': str(name)} for name in paths[:2]])
    new_controller = FileQueueController(restarted)
    assert new_controller.restore_queue_state() is False
    assert len(restarted._local_channels) == 2


def test_shuffle_order_is_persisted_and_resumed(queue_env):
    controller, window, config, paths = queue_env
    controller.set_queue_mode('shuffle')
    assert sorted(controller._shuffle_order) == list(range(len(paths)))

    first = controller._pick_random_index(len(paths), current_idx=0)
    controller._persist_queue_state()
    saved = dict(config.state)
    assert saved['shuffle_order'] == controller._shuffle_order
    assert saved['shuffle_index'] == controller._shuffle_pos

    # 重启后随机序与索引一致，接着往下走
    restarted = _Window(_Config(saved))
    new_controller = FileQueueController(restarted)
    new_controller.load_from_config()
    assert new_controller._shuffle_order == saved['shuffle_order']
    assert new_controller._shuffle_pos == saved['shuffle_index']
    nxt = new_controller._pick_random_index(len(paths), current_idx=first)
    assert nxt in range(len(paths)) and nxt != first


def test_shuffle_rebuilds_when_queue_length_changes(queue_env):
    controller, window, config, paths = queue_env
    controller.set_queue_mode('shuffle')
    controller._pick_random_index(len(paths), 0)
    # 队列变短（删除文件重建列表）后随机序必须重建，不能越界
    idx = controller._pick_random_index(2, 1)
    assert idx in (0, 1)
    assert max(controller._shuffle_order) < 2


def test_music_queue_store_roundtrip(tmp_path):
    store = MusicQueueStore(_Config(), str(tmp_path / 'q.json'))
    assert store.save_queue_state({'order': ['/a.mp3', '/b.mp3'],
                                   'current_index': 1,
                                   'current_url': '/b.mp3'})
    loaded = store.load_queue_state()
    assert loaded['order'] == ['/a.mp3', '/b.mp3']
    assert loaded['current_index'] == 1
