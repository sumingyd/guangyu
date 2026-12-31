"""录制调度纯逻辑测试：开录/停止时机、错过处理、并发排队与磁盘判定。"""

from services.recording_planner import (
    ACTION_FAIL,
    ACTION_QUEUE,
    ACTION_START,
    ACTION_STOP,
    DEFAULT_POST_ROLL_SEC,
    DEFAULT_PRE_ROLL_SEC,
    KIND_INSTANT,
    REASON_APP_EXIT,
    REASON_MISSED,
    RecordingPlanner,
    RecordingTask,
    STATUS_PENDING,
    STATUS_QUEUED,
    STATUS_RECORDING,
    evaluate_disk,
    format_duration,
)

MIN_MS = 60 * 1000
NOW = 1_700_000_000_000


def _task(task_id='t1', start_ms=NOW, end_ms=NOW + 30 * MIN_MS, **kwargs):
    return RecordingTask(
        id=task_id,
        channel_name=kwargs.pop('channel_name', 'CCTV1'),
        url=kwargs.pop('url', 'http://example.com/live.ts'),
        program_name=kwargs.pop('program_name', '新闻联播'),
        start_ms=start_ms,
        end_ms=end_ms,
        created_ms=kwargs.pop('created_ms', start_ms - MIN_MS),
        **kwargs,
    )


def _actions(decisions):
    return [(d.action, d.task_id, d.reason) for d in decisions]


def test_waits_before_pre_roll_window():
    planner = RecordingPlanner(DEFAULT_PRE_ROLL_SEC, DEFAULT_POST_ROLL_SEC, 1)
    task = _task(start_ms=NOW + 10 * MIN_MS)
    assert planner.plan([task], at_ms=NOW) == []


def test_starts_at_pre_roll_boundary():
    planner = RecordingPlanner(30, 120, 1)
    start = NOW + 10 * MIN_MS
    task = _task(start_ms=start)
    # 距离开播还有 31 秒：继续等
    assert planner.plan([task], at_ms=start - 31_000) == []
    # 距离开播 30 秒：前置留白到点，开录
    assert _actions(planner.plan([task], at_ms=start - 30_000)) == [(ACTION_START, 't1', '')]


def test_stops_after_post_roll():
    planner = RecordingPlanner(30, 120, 1)
    end = NOW + 30 * MIN_MS
    task = _task(status=STATUS_RECORDING, started_ms=NOW)
    assert planner.plan([task], at_ms=end + 119_000) == []
    assert _actions(planner.plan([task], at_ms=end + 120_000)) == [(ACTION_STOP, 't1', '')]


def test_missed_task_is_failed_with_reason():
    planner = RecordingPlanner(30, 120, 1)
    task = _task(start_ms=NOW - 60 * MIN_MS, end_ms=NOW - 30 * MIN_MS)
    assert _actions(planner.plan([task], at_ms=NOW)) == [(ACTION_FAIL, 't1', REASON_MISSED)]


def test_recover_interrupted_recording_and_missed_waiting():
    planner = RecordingPlanner(30, 120, 1)
    recording = _task('a', status=STATUS_RECORDING, started_ms=NOW - MIN_MS)
    missed = _task('b', start_ms=NOW - 60 * MIN_MS, end_ms=NOW - 10 * MIN_MS)
    future = _task('c', start_ms=NOW + 10 * MIN_MS, end_ms=NOW + 40 * MIN_MS)
    assert _actions(planner.recover([recording, missed, future], at_ms=NOW)) == [
        (ACTION_FAIL, 'a', REASON_APP_EXIT),
        (ACTION_FAIL, 'b', REASON_MISSED),
    ]


def test_recover_does_not_resume_unstarted_instant_task():
    planner = RecordingPlanner(30, 120, 1)
    instant = _task('a', kind=KIND_INSTANT, start_ms=NOW - 5 * MIN_MS, end_ms=0)
    assert _actions(planner.recover([instant], at_ms=NOW)) == [
        (ACTION_FAIL, 'a', REASON_APP_EXIT),
    ]


def test_concurrency_queues_extra_tasks_and_starts_after_slot_frees():
    planner = RecordingPlanner(30, 120, 1)
    first = _task('a', start_ms=NOW - MIN_MS, end_ms=NOW + 10 * MIN_MS)
    second = _task('b', start_ms=NOW - MIN_MS, end_ms=NOW + 30 * MIN_MS)
    decisions = planner.plan([first, second], at_ms=NOW)
    assert _actions(decisions) == [
        (ACTION_START, 'a', ''),
        (ACTION_QUEUE, 'b', '排队等待空闲录制通道'),
    ]

    # 第一路结束后，排队任务获得通道
    first.status = STATUS_RECORDING
    second.status = STATUS_QUEUED
    decisions = planner.plan([first, second], at_ms=NOW + 20 * MIN_MS)
    assert _actions(decisions) == [
        (ACTION_STOP, 'a', ''),
        (ACTION_START, 'b', ''),
    ]


def test_queued_tasks_stay_queued_without_slot():
    planner = RecordingPlanner(30, 120, 1)
    running = _task('a', status=STATUS_RECORDING, started_ms=NOW, end_ms=NOW + 30 * MIN_MS)
    queued = _task('b', status=STATUS_QUEUED, start_ms=NOW - MIN_MS, end_ms=NOW + 30 * MIN_MS)
    assert _actions(planner.plan([running, queued], at_ms=NOW)) == [
        (ACTION_QUEUE, 'b', '排队等待空闲录制通道'),
    ]


def test_disk_low_blocks_start_and_stops_active():
    planner = RecordingPlanner(30, 120, 1)
    waiting = _task('a', start_ms=NOW, end_ms=NOW + 30 * MIN_MS)
    running = _task('b', status=STATUS_RECORDING, started_ms=NOW - MIN_MS,
                    start_ms=NOW - MIN_MS, end_ms=NOW + 30 * MIN_MS)
    decisions = planner.plan(
        [running, waiting], at_ms=NOW, disk_ok=False, disk_reason='剩余磁盘空间不足')
    assert _actions(decisions) == [
        (ACTION_STOP, 'b', '剩余磁盘空间不足'),
        (ACTION_FAIL, 'a', '剩余磁盘空间不足'),
    ]


def test_instant_task_never_auto_stops():
    planner = RecordingPlanner(30, 120, 1)
    task = _task('a', kind=KIND_INSTANT, start_ms=NOW, end_ms=0,
                 status=STATUS_RECORDING, started_ms=NOW)
    assert planner.plan([task], at_ms=NOW + 10 * 3600 * 1000) == []


def test_evaluate_disk_thresholds():
    assert evaluate_disk(10 ** 12, 0).ok
    low = evaluate_disk(100 * 1024 * 1024, 0)
    assert not low.ok and '剩余磁盘空间不足' in low.reason
    quota = evaluate_disk(10 ** 12, 5 * 1024 ** 3, max_used_bytes=5 * 1024 ** 3)
    assert not quota.ok and '上限' in quota.reason
    assert evaluate_disk(10 ** 12, 5 * 1024 ** 3, max_used_bytes=0).ok


def test_task_dict_roundtrip_keeps_snapshot_url():
    task = _task('a', status=STATUS_PENDING, tvg_id='cctv1.hd')
    restored = RecordingTask.from_dict(task.to_dict())
    assert restored.to_dict() == task.to_dict()
    assert restored.url == 'http://example.com/live.ts'
    assert restored.tvg_id == 'cctv1.hd'


def test_from_dict_tolerates_bad_values():
    restored = RecordingTask.from_dict({
        'id': 'x', 'start_ms': 'bad', 'status': 'unknown', 'kind': 'weird'})
    assert restored.start_ms == 0
    assert restored.status == STATUS_PENDING
    assert restored.kind == 'scheduled'


def test_format_duration():
    assert format_duration(0) == '00:00:00'
    assert format_duration(754) == '00:12:34'
    assert format_duration(-5) == '00:00:00'
