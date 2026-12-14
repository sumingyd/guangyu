"""流健康纯逻辑单测：滞回、起播宽限、断流、退避预算与超时拆分。"""

from core.stream_health import (
    BufferGate,
    BufferGateConfig,
    BufferSample,
    ReconnectBudget,
    StreamHealthTracker,
    resolve_timeout_profile,
)


def test_timeout_profile_keeps_legacy_behavior():
    profile = resolve_timeout_profile({'network_timeout_sec': 30})
    assert profile.open_sec == 30
    assert profile.read_sec == 30
    assert profile.probe_sec == 5
    assert profile.first_frame_sec == 30


def test_timeout_profile_auto_and_split_override():
    auto = resolve_timeout_profile({})
    assert auto.open_sec == 10
    assert auto.read_sec == 10
    assert auto.probe_sec == 5

    split = resolve_timeout_profile({
        'network_timeout_sec': 30,
        'open_timeout_sec': 8,
        'probe_timeout_sec': 3,
        'read_timeout_sec': 20,
    })
    assert (split.open_sec, split.probe_sec, split.read_sec) == (8, 3, 20)
    assert split.first_frame_sec == 8


def _gate(**overrides):
    config = BufferGateConfig(**overrides)
    return BufferGate(config)


def test_buffer_gate_hysteresis_does_not_flap_at_threshold():
    gate = _gate(startup_grace_sec=0.0, enter_hold_sec=0.0, exit_hold_sec=0.0)
    now = 100.0
    # 进入低水位
    decision = gate.update(now, BufferSample(video_buffer_sec=0.5))
    assert decision.state == BufferGate.BUFFERING
    # 回到 1.5s：高于进入阈值但低于退出阈值，应保持缓冲态（滞回）
    decision = gate.update(now + 1, BufferSample(video_buffer_sec=1.5))
    assert decision.state == BufferGate.BUFFERING
    assert not decision.just_recovered
    # 超过退出阈值才恢复
    decision = gate.update(now + 2, BufferSample(video_buffer_sec=3.2))
    assert decision.state == BufferGate.NORMAL
    assert decision.just_recovered


def test_buffer_gate_respects_startup_grace():
    gate = _gate(startup_grace_sec=8.0)
    decision = gate.update(100.0, BufferSample(video_buffer_sec=0.0, is_buffering=True))
    assert decision.in_startup_grace
    assert decision.state == BufferGate.NORMAL
    decision = gate.update(109.0, BufferSample(video_buffer_sec=0.0, is_buffering=True))
    assert not decision.in_startup_grace
    assert decision.state == BufferGate.NORMAL
    decision = gate.update(109.6, BufferSample(video_buffer_sec=0.0, is_buffering=True))
    assert decision.state == BufferGate.BUFFERING


def test_buffer_gate_stall_detection_after_five_seconds():
    gate = _gate(startup_grace_sec=0.0)
    gate.update(100.0, BufferSample(video_buffer_sec=5.0, frame_advancing=False))
    decision = gate.update(104.0, BufferSample(video_buffer_sec=5.0, frame_advancing=False))
    assert decision.state == BufferGate.NORMAL
    decision = gate.update(105.1, BufferSample(video_buffer_sec=5.0, frame_advancing=False))
    assert decision.just_stalled
    assert decision.state == BufferGate.STALLED


def test_buffer_gate_pause_does_not_count_as_stall():
    gate = _gate(startup_grace_sec=0.0)
    gate.update(100.0, BufferSample(video_buffer_sec=5.0, frame_advancing=False, is_paused=True))
    decision = gate.update(110.0, BufferSample(video_buffer_sec=5.0, frame_advancing=False, is_paused=True))
    assert decision.state == BufferGate.NORMAL


def test_buffer_gate_degrade_after_continuous_buffering():
    gate = _gate(startup_grace_sec=0.0)
    for offset in (0, 1, 2, 3, 4, 5, 6, 7, 8):
        decision = gate.update(100.0 + offset, BufferSample(video_buffer_sec=0.2))
    assert decision.state == BufferGate.BUFFERING
    assert gate.should_degrade(108.0) is None
    assert gate.should_degrade(110.1) == 'continuous'


def test_buffer_gate_degrade_after_frequent_episodes():
    gate = _gate(startup_grace_sec=0.0, exit_hold_sec=0.0)
    now = 100.0
    for _ in range(3):
        gate.update(now, BufferSample(video_buffer_sec=0.1))
        gate.update(now + 0.6, BufferSample(video_buffer_sec=0.1))
        gate.update(now + 1.2, BufferSample(video_buffer_sec=10.0))
        now += 3.0
    assert gate.should_degrade(now) == 'frequent'


def test_reconnect_budget_uses_increasing_delays():
    budget = ReconnectBudget()
    delays = [budget.note_failure(100 + i * 10).delay_sec for i in range(5)]
    assert delays == [1.0, 2.0, 4.0, 8.0, 15.0]


def test_reconnect_budget_exhausts_within_window_and_blocks():
    budget = ReconnectBudget(max_failures_in_window=3, window_sec=120)
    assert budget.note_failure(100).accepted
    assert budget.note_failure(110).accepted
    assert budget.note_failure(120).accepted
    decision = budget.note_failure(130)
    assert not decision.accepted
    assert decision.exhausted
    assert budget.exhausted
    decision = budget.note_failure(200)
    assert not decision.accepted
    assert decision.reason == 'budget_exhausted'


def test_reconnect_budget_window_prunes_old_failures():
    budget = ReconnectBudget(max_failures_in_window=2, window_sec=30)
    assert budget.note_failure(100).accepted
    assert budget.note_failure(110).accepted
    # 130 时 100 已滑出 30 秒窗口，允许继续尝试
    decision = budget.note_failure(140)
    assert decision.accepted
    assert budget.failures_in_window == 2


def test_reconnect_budget_dedupes_duplicate_paths():
    budget = ReconnectBudget(dedupe_sec=3.0)
    first = budget.note_failure(100)
    assert first.accepted
    duplicate = budget.note_failure(101.5)
    assert not duplicate.accepted
    assert duplicate.reason == 'duplicate'
    assert budget.attempt == 1
    # 去重窗口外重新计数
    assert budget.note_failure(104).accepted
    assert budget.attempt == 2


def test_reconnect_budget_success_resets_ladder_but_keeps_budget():
    budget = ReconnectBudget(max_failures_in_window=3, window_sec=120)
    budget.note_failure(100)
    budget.note_failure(110)
    assert budget.attempt == 2
    budget.note_success(115)
    assert budget.attempt == 0
    # 窗口内仍有 2 次失败，第三次失败即耗尽
    assert budget.note_failure(120).accepted
    decision = budget.note_failure(130)
    assert not decision.accepted and decision.exhausted


def test_stream_health_tracker_reports_stats():
    tracker = StreamHealthTracker()
    tracker.note_reconnect()
    tracker.note_stall()
    tracker.update(100, buffer_sec=2.0, arrival_bps=1_000_000,
                   bitrate_bps=4_000_000, buffering=True)
    tracker.update(101, buffer_sec=2.5, arrival_bps=1_000_000,
                   bitrate_bps=4_000_000, buffering=True)
    tracker.update(102, buffer_sec=4.0, arrival_bps=1_000_000,
                   bitrate_bps=4_000_000, buffering=False)
    snapshot = tracker.snapshot(now=103)
    assert snapshot['reconnect_count'] == 1
    assert snapshot['stall_count'] == 1
    assert snapshot['buffering_episodes'] == 1
    assert snapshot['buffering_total_sec'] >= 2.0
    assert snapshot['arrival_bps'] == 1_000_000
    assert snapshot['bandwidth_insufficient'] is True

    tracker.reset()
    empty = tracker.snapshot()
    assert empty['reconnect_count'] == 0
    assert empty['buffer_sec'] == 0


# ==================== 坏包等关键帧 + 日志限频 ====================

from core.stream_health import (  # noqa: E402
    KeyframeWaitConfig,
    KeyframeWaitGate,
    RateLimitedLogger,
    is_packet_damage_log,
)


def test_keyframe_wait_waits_then_recovers():
    gate = KeyframeWaitGate()
    assert gate.state == KeyframeWaitGate.IDLE

    assert gate.note_damage(10.0) is True
    first = gate.update(10.0, frame_advancing=False)
    assert first.waiting is True
    assert first.skip_nonkey is True
    assert first.reason == 'waiting'

    # 刚坏包就前进也不算恢复：必须安静够 quiet_recover_sec
    assert gate.update(11.0, frame_advancing=True).waiting is True
    recovered = gate.update(12.2, frame_advancing=True)
    assert recovered.just_released is True
    assert recovered.reason == 'recovered'
    assert recovered.skip_nonkey is False
    assert gate.state == KeyframeWaitGate.IDLE


def test_keyframe_wait_falls_back_after_five_seconds():
    """5 秒等不到干净关键帧必须继续解码，否则就是永久黑屏。"""
    gate = KeyframeWaitGate(KeyframeWaitConfig(max_wait_sec=5.0))
    gate.note_damage(0.0)
    # 帧一直不前进（典型“等关键帧”卡住），到点必须释放
    for t in (1.0, 3.0, 4.9):
        assert gate.update(t, frame_advancing=False).waiting is True
    released = gate.update(5.0, frame_advancing=False)
    assert released.just_released is True
    assert released.reason == 'fallback_deadline'
    assert released.skip_nonkey is False
    assert gate.snapshot(5.0)['fallbacks'] == 1


def test_keyframe_wait_cooldown_prevents_flapping():
    gate = KeyframeWaitGate(KeyframeWaitConfig(max_wait_sec=5.0, rearm_cooldown_sec=5.0))
    gate.note_damage(0.0)
    gate.update(5.0, frame_advancing=False)
    # 释放后的冷却期内不再反复进入等待
    assert gate.note_damage(6.0) is False
    assert gate.update(6.0, frame_advancing=False).waiting is False
    # 冷却结束后可以再次进入
    assert gate.note_damage(11.0) is True
    assert gate.update(11.0, frame_advancing=False).waiting is True


def test_keyframe_wait_repeated_damage_does_not_extend_deadline():
    gate = KeyframeWaitGate(KeyframeWaitConfig(max_wait_sec=5.0))
    gate.note_damage(0.0)
    gate.note_damage(3.0)
    gate.note_damage(4.0)
    # 起点仍是第一次坏包，5 秒到点就兜底
    assert gate.update(5.0, frame_advancing=False).reason == 'fallback_deadline'


def test_keyframe_gate_reset():
    gate = KeyframeWaitGate()
    gate.note_damage(0.0)
    gate.reset()
    snap = gate.snapshot(1.0)
    assert snap['state'] == KeyframeWaitGate.IDLE
    assert snap['damage_events'] == 0


def test_is_packet_damage_log_classification():
    assert is_packet_damage_log('Invalid NAL unit size')
    assert is_packet_damage_log('error while decoding MB 12 34')
    assert is_packet_damage_log('Packet corrupt (stream = 0, dts = 1)')
    assert is_packet_damage_log('Could not find ref with POC 8')
    assert is_packet_damage_log('non-existing PPS 0 referenced')
    # 正常日志/环境问题不能被当成坏包
    assert not is_packet_damage_log('VO: [gpu] 3840x2160 yuv420p')
    assert not is_packet_damage_log('Failed to create D3D11 device')
    assert not is_packet_damage_log('')


def test_rate_limited_logger_limits_and_reports_suppressed():
    limiter = RateLimitedLogger(interval_sec=5.0)
    assert limiter.allow('decode', 0.0) == (True, 0)
    for t in (0.5, 1.0, 2.0):
        assert limiter.allow('decode', t) == (False, 0)
    # 窗口到点放行，并带上被抑制的条数，日志里能看出丢了多少
    assert limiter.allow('decode', 5.0) == (True, 3)
    # 不同 key 互不影响
    assert limiter.allow('other', 5.1)[0] is True
    limiter.reset()
    assert limiter.allow('decode', 5.2) == (True, 0)
