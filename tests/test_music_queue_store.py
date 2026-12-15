"""音乐队列持久化：JSON 结构、随机序索引、与断点续播的分工。"""

import json
import os
import threading

import pytest

from tests.qt_stub import ensure_qt_available

ensure_qt_available()

from core.stores.music_queue_store import MusicQueueStore  # noqa: E402


class _Facade:
    def __init__(self):
        self._lock = threading.RLock()


@pytest.fixture()
def store(tmp_path):
    return MusicQueueStore(_Facade(), str(tmp_path / 'music_queue.json'))


def test_roundtrip_keeps_order_shuffle_and_position(store):
    state = {
        'mode': 'shuffle',
        'order': ['/m/a.mp3', '/m/b.mp3', '/m/c.mp3'],
        'shuffle_order': [2, 0, 1],
        'shuffle_index': 1,
        'current_index': 0,
        'current_url': '/m/a.mp3',
    }
    assert store.save_queue_state(state)
    loaded = store.load_queue_state()
    assert loaded['order'] == state['order']
    assert loaded['shuffle_order'] == [2, 0, 1]
    assert loaded['shuffle_index'] == 1
    assert loaded['current_index'] == 0
    assert loaded['current_url'] == '/m/a.mp3'
    assert loaded['mode'] == 'shuffle'
    assert loaded['version'] == 1


def test_file_is_plain_json_on_disk(store):
    store.save_queue_state({'order': ['/m/a.mp3'], 'current_url': '/m/a.mp3'})
    with open(store.queue_file, 'r', encoding='utf-8') as handle:
        raw = json.load(handle)
    assert raw['order'] == ['/m/a.mp3']
    # 队列文件里不放播放秒数：位置只有 resume_positions.json 一份
    assert 'position' not in raw


def test_invalid_state_is_rejected_and_cleared(store):
    assert store.save_queue_state({}) is False
    assert store.load_queue_state() == {}
    assert store.save_queue_state({'order': ['/m/a.mp3']})
    assert store.clear_queue_state()
    assert store.load_queue_state() == {}


def test_sanitize_drops_out_of_range_indices(store):
    data = store.sanitize({
        'order': ['/m/a.mp3', '/m/b.mp3'],
        'shuffle_order': [0, 5, 'x', 1],
        'shuffle_index': 'bad',
        'current_index': 99,
        'current_url': 123,
    })
    assert data['shuffle_order'] == [0, 1]
    assert data['shuffle_index'] == -1
    assert data['current_index'] == -1
    assert data['current_url'] == '123'


def test_corrupted_file_is_ignored(store):
    os.makedirs(os.path.dirname(store.queue_file), exist_ok=True)
    with open(store.queue_file, 'w', encoding='utf-8') as handle:
        handle.write('{not json')
    assert store.load_queue_state() == {}
