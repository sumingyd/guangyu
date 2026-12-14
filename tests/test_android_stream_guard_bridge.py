"""安卓 Python bridge 的流健康/重连入口测试（与桌面端共用 core 逻辑）。"""

import importlib.util
import json
import os

_ANDROID_BRIDGE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'android', 'app', 'src', 'main', 'python', 'android_bridge.py',
)
_spec = importlib.util.spec_from_file_location('android_bridge_under_test', _ANDROID_BRIDGE)
android_bridge = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(android_bridge)


def _call(name, *args):
    return json.loads(getattr(android_bridge, name)(*args))


def test_bridge_buffer_gate_and_timeout_profile():
    _call('stream_guard_reset', 'unit-test')
    # 起播宽限期内不进入缓冲
    first = _call('stream_guard_update', 'unit-test', json.dumps({
        'video_buffer_sec': 0.2,
        'is_buffering': True,
        'frame_advancing': True,
    }), 100_000)
    assert first['state'] == 'normal'
    assert first['in_startup_grace'] is True

    # 宽限期后进入缓冲，并给出健康快照
    _call('stream_guard_update', 'unit-test', json.dumps({
        'video_buffer_sec': 0.2,
        'is_buffering': True,
        'frame_advancing': True,
    }), 110_000)
    second = _call('stream_guard_update', 'unit-test', json.dumps({
        'video_buffer_sec': 0.2,
        'is_buffering': True,
        'frame_advancing': True,
        'arrival_bps': 1_000_000,
        'bitrate_bps': 4_000_000,
    }), 110_600)
    assert second['state'] == 'buffering'
    assert second['health']['buffering_episodes'] == 1
    assert second['health']['bandwidth_insufficient'] is True

    profile = _call('resolve_timeout_profile_json', 8, 3, 20, 30)
    assert (profile['open_sec'], profile['probe_sec'], profile['read_sec']) == (8, 3, 20)


def test_bridge_reconnect_budget_sequence_and_exhaustion():
    _call('stream_guard_reset', 'unit-reconnect')
    delays = []
    for i in range(5):
        decision = _call('stream_guard_note_reconnect', 'unit-reconnect', 100_000 + i * 10_000)
        assert decision['accepted'] is True
        delays.append(decision['delay_sec'])
    assert delays == [1.0, 2.0, 4.0, 8.0, 15.0]

    exhausted = _call('stream_guard_note_reconnect', 'unit-reconnect', 150_000)
    assert exhausted['accepted'] is False
    assert exhausted['exhausted'] is True
    assert exhausted['reason'] == 'budget_exhausted'
