"""HLC（混合逻辑时钟）单元测试。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.lan_sync.hlc import HLC, hlc_key, parse_hlc


def test_tick_is_strictly_increasing_with_frozen_clock():
    clock = [1_700_000_000_000]
    hlc = HLC('devA1234', now=lambda: clock[0])
    values = [hlc.tick() for _ in range(5)]
    for previous, current in zip(values, values[1:]):
        assert hlc_key(current) > hlc_key(previous)


def test_clock_rollback_cannot_go_backwards():
    clock = [1_700_000_000_000]
    hlc = HLC('devA1234', now=lambda: clock[0])
    before = hlc.tick()

    # 模拟用户把系统时间往回调 10 分钟并重启程序
    restarted = HLC('devA1234', last_hlc=before, now=lambda: clock[0] - 600_000)
    after = restarted.tick()
    assert hlc_key(after) > hlc_key(before)


def test_observe_remote_advances_local_clock():
    hlc = HLC('devA1234', now=lambda: 1_000)
    remote = '0000000002000-0000-devB5678'
    hlc.observe(remote)
    first = hlc.tick()
    assert hlc_key(first) > hlc_key(remote)
    # 观察后的写入仍然稳定递增
    second = hlc.tick()
    assert hlc_key(second) > hlc_key(first)


def test_invalid_hlc_sorts_before_valid():
    assert hlc_key('not-a-hlc') < hlc_key('0000000000001-0000-devA')
    assert parse_hlc('') is None
    assert parse_hlc('1-2-dev') == (1, 2, 'dev')
