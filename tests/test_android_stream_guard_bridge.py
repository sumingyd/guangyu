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


def test_bridge_hlg_infer_decide_uses_shared_rules():
    """Android 侧的 HLG 推断必须走共享规则，不能各写一份。"""
    auto = _call('hlg_infer_decide', 'bt2020', 'bt.2020nc', 'unknown',
                 'yuv420p10', 'auto', '', 0)
    assert auto['hit'] is True
    assert auto['applies'] is True
    assert auto['tier'] == 'auto'
    assert auto['bit_depth'] == 10
    assert auto['hdr_type'] == 'IPTV_HLG'
    assert auto['source'] == 'inferred'

    # 8 位流只有“8 位近似”档才生效
    compat = _call('hlg_infer_decide', 'bt2020', 'bt.2020nc', 'unknown',
                   'nv12', 'auto', '', 0)
    assert compat['hit'] is True
    assert compat['applies'] is False
    assert compat['tier'] == 'compat'
    compat_on = _call('hlg_infer_decide', 'bt2020', 'bt.2020nc', 'unknown',
                      'nv12', 'compat', '', 0)
    assert compat_on['applies'] is True

    # 不推断档一律不下发
    never = _call('hlg_infer_decide', 'bt2020', 'bt.2020nc', 'unknown',
                  'yuv420p10', 'never', '', 0)
    assert never['hit'] is True
    assert never['applies'] is False

    # 旧值 off/strict 按“自动”处理（老配置一次性迁移的兜底）
    legacy = _call('hlg_infer_decide', 'bt2020', 'bt.2020nc', 'unknown',
                   'yuv420p10', 'off', '', 0)
    assert legacy['mode'] == 'auto'
    assert legacy['applies'] is True

    # 单频道覆盖优先于全局
    override = _call('hlg_infer_decide', 'bt2020', 'bt.2020nc', 'unknown',
                     'yuv420p10', 'never', 'auto', 0)
    assert override['applies'] is True

    # bt2020-10/12 视为“未声明”，仍可推断
    bt2020_sdr = _call('hlg_infer_decide', 'bt2020', 'bt.2020nc', 'bt2020-10',
                       'yuv420p10', 'auto', '', 0)
    assert bt2020_sdr['hit'] is True
    assert bt2020_sdr['applies'] is True

    # 显式声明过 PQ / 明确 BT.709 的流不推断
    pq = _call('hlg_infer_decide', 'bt2020', 'bt2020nc', 'pq', 'yuv420p10', 'compat', '', 0)
    assert pq['hit'] is False
    bt709 = _call('hlg_infer_decide', 'bt2020', 'bt.2020nc', 'bt709', 'yuv420p10', 'auto', '', 0)
    assert bt709['hit'] is False


def test_bridge_keyframe_wait_has_five_second_fallback():
    """坏包等关键帧：起播豁免 + 命中门槛 + 5 秒兜底都在共享状态机里。"""
    _call('stream_guard_reset', 'kf-test')
    base = {
        'video_buffer_sec': 4.0,
        'is_buffering': False,
        'frame_advancing': False,
        'buffer_known': True,
    }

    # 起播豁免期内（会话前 8 秒）即使连续坏包也不进入
    early = _call('stream_guard_update', 'kf-test',
                  json.dumps(dict(base, damage=True, enabled=True)), 1_000)
    assert early['keyframe_wait']['skip_nonkey'] is False
    assert early['keyframe_wait']['ignored_in_grace'] >= 1

    # 豁免结束、首帧已到达后，凑够 3 条命中才进入
    entered = None
    for ts in (10_000, 10_100, 10_200):
        entered = _call('stream_guard_update', 'kf-test', json.dumps(
            dict(base, frame_advancing=True, damage=True, enabled=True)), ts)
    assert entered['keyframe_wait']['waiting'] is True
    assert entered['keyframe_wait']['skip_nonkey'] is True

    # 开关关闭时即使状态机仍在等待也绝不下发
    off = _call('stream_guard_update', 'kf-test',
                json.dumps(dict(base, enabled=False)), 11_000)
    assert off['keyframe_wait']['skip_nonkey'] is False
    assert off['keyframe_wait']['enabled'] is False

    # 一直等不到干净关键帧：5 秒后必须释放，交给 Kotlin 还原 skipframe
    late = _call('stream_guard_update', 'kf-test',
                 json.dumps(dict(base, enabled=True)), 15_400)
    assert late['keyframe_wait']['skip_nonkey'] is False
    assert late['keyframe_wait']['just_released'] is True
    assert late['keyframe_wait']['reason'] == 'fallback_deadline'

    snapshot = _call('stream_guard_snapshot', 'kf-test', 15_500)
    assert snapshot['keyframe_wait']['state'] == 'idle'
    assert snapshot['keyframe_wait']['fallbacks'] == 1
    _call('stream_guard_reset', 'kf-test')


def test_clear_cache_epg_actually_deletes_cache_file(tmp_path, monkeypatch):
    """「清空 EPG 缓存」必须删掉真实缓存文件（曾经删的是不存在的 <cache>/epg_cache 目录）。"""
    from core.subscription_manager import SubscriptionManager

    cache_root = tmp_path / 'cache-root'
    real_dir = cache_root / 'cache'
    real_dir.mkdir(parents=True)
    cache_file = real_dir / 'epg_cache.json'
    cache_file.write_text('{"epg_data": {}}', encoding='utf-8')
    (real_dir / 'epg_deadbeef.http.json').write_text('{}', encoding='utf-8')

    monkeypatch.setattr(android_bridge, '_get_ctx', lambda: object())
    monkeypatch.setattr('utils.app_paths.get_cache_dir', lambda: str(cache_root))
    monkeypatch.setattr(SubscriptionManager, '_get_cache_dir', lambda self: str(real_dir))

    result = _call('clear_cache', 'epg')

    assert result['ok'] is True
    assert result['deleted_count'] == 2
    assert not cache_file.exists()
    assert not (real_dir / 'epg_deadbeef.http.json').exists()
