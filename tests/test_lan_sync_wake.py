"""同步循环的唤醒不丢失：轮次进行中收到的请求会立即补跑一轮。"""

import asyncio
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.favorites_service import FavoritesService
from services.lan_sync.manager import SyncManager


class _FakeConfig:
    def get_value(self, section, key, default=None):
        return default

    def set_value(self, section, key, value):
        return None

    def remove_option(self, section, key):
        return None

    def save_config(self, immediate=False):
        return True

    def flush(self):
        return True


def _wait(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def test_request_sync_during_round_triggers_immediate_follow_up(tmp_path):
    manager = SyncManager(
        FavoritesService(_FakeConfig()), str(tmp_path / 'cfg'), str(tmp_path / 'data'),
        port=0, sync_interval=30, discovery_port=None)
    rounds = []
    started = threading.Event()
    release = threading.Event()

    async def fake_round():
        rounds.append(time.monotonic())
        if len(rounds) == 1:
            started.set()
            # 模拟一轮耗时同步，期间本地发生变更并请求同步
            await asyncio.get_running_loop().run_in_executor(
                None, release.wait, 5)
        return {'peers': 0, 'applied': 0}

    manager._sync_round = fake_round
    try:
        assert manager.start()
        assert started.wait(5)

        for _ in range(5):
            manager.request_sync()
        release.set()

        # 周期是 30 秒，能在 3 秒内看到第二轮说明唤醒没有丢
        assert _wait(lambda: len(rounds) >= 2, 3)
        # 排队中的重复请求会合并，只补一轮
        time.sleep(0.6)
        assert len(rounds) == 2
    finally:
        release.set()
        manager.stop()
