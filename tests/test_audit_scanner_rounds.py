"""扫描重启轮次隔离回归测试。

复现：上一轮工作线程未在 stop_scan 的等待时间内退出，start_scan 清空共享
stop_event 后，旧线程会继续从新一轮队列取 URL，造成重复探测/结果串轮。
"""
import threading
import time

from services.scanner_service import ScannerController


class _FakeValidator:
    @classmethod
    def set_max_concurrent(cls, value):
        pass

    @classmethod
    def reset_terminating(cls):
        pass

    @classmethod
    def set_terminating(cls):
        pass

    @classmethod
    def set_user_agent(cls, value):
        pass

    @classmethod
    def set_referer(cls, value):
        pass

    @classmethod
    def destroy_all_handles(cls):
        pass

    @classmethod
    def set_scan_context(cls, ctx):
        pass

    @classmethod
    def clear_scan_context(cls):
        pass


class _FakeModel:
    def add_channels(self, channels):
        pass

    def update_view(self):
        pass

    def update_channel_by_url(self, url, info):
        return True


def _make_scanner():
    scanner = ScannerController(_FakeModel())
    scanner.scan_id = f'test-rounds-{id(scanner)}'
    scanner._get_validator_class = lambda: _FakeValidator
    scanner._run_on_main = lambda func, *args: None
    scanner._snapshot_network_context = lambda *a, **k: None
    scanner._clear_network_context = lambda: None
    scanner._handle_channel_add = lambda info: None
    scanner._start_async_mapping_check = lambda info: None
    scanner._flush_pending_channels = lambda: None
    scanner._build_channel_info = lambda url, valid, latency, resolution, result: {
        'url': url, 'name': url, 'valid': valid, 'latency': latency,
    }
    return scanner


def test_restart_does_not_let_old_worker_consume_new_queue():
    scanner = _make_scanner()
    first_started = threading.Event()
    release_first = threading.Event()
    second_started = threading.Event()
    release_second = threading.Event()
    calls = []

    def fake_check(url):
        calls.append((url, threading.get_ident()))
        if url == 'u1':
            first_started.set()
            release_first.wait(timeout=5)
        elif url == 'u2':
            second_started.set()
            release_second.wait(timeout=5)
        return {'valid': False, 'validity': 'invalid', 'latency': 1, 'resolution': ''}

    scanner._check_channel = fake_check

    try:
        scanner.start_scan_from_urls(['u1'], thread_count=1, timeout=1)
        assert first_started.wait(timeout=3)

        # 旧线程仍卡在 u1 的检测里，stop_scan 会在 2 秒后放弃等待
        scanner.start_scan_from_urls(['u2', 'u3'], thread_count=1, timeout=1)
        second_round = scanner._current_round
        assert second_round is not None
        second_worker_ids = {t.ident for t in second_round.workers}
        assert second_started.wait(timeout=2)

        # 放行旧线程：它只能退出，不能从新一轮队列里取 u3
        release_first.set()
        time.sleep(0.4)
        release_second.set()

        deadline = time.time() + 3
        while time.time() < deadline:
            if any(url == 'u3' for url, _ident in calls):
                break
            time.sleep(0.05)

        u3_callers = {ident for url, ident in calls if url == 'u3'}
        assert u3_callers
        assert u3_callers <= second_worker_ids, (
            f'u3 被旧轮次线程处理: {u3_callers} 不在 {second_worker_ids}'
        )
        assert scanner._current_round is second_round
    finally:
        release_first.set()
        release_second.set()
        scanner.stop_scan()


def test_start_scan_uses_new_stop_event_without_clearing_old():
    scanner = _make_scanner()
    scanner._check_channel = lambda url: {
        'valid': False, 'validity': 'invalid', 'latency': 1, 'resolution': ''
    }
    try:
        scanner.start_scan_from_urls(['a'], thread_count=1, timeout=1)
        first_round = scanner._current_round
        first_event = first_round.stop_event

        scanner.start_scan_from_urls(['b'], thread_count=1, timeout=1)
        second_round = scanner._current_round

        assert second_round is not first_round
        assert second_round.stop_event is not first_event
        assert first_event.is_set(), '旧轮次停止事件不能被新一轮清空'
        assert not second_round.stop_event.is_set()
    finally:
        scanner.stop_scan()
