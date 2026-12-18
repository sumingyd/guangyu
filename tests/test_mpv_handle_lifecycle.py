"""mpv 句柄生命周期回归测试。

覆盖两类 UAF 风险：
- 缩略图/诊断线程：校验句柄身份与调用 mpv API 必须在同一把锁内；
- terminate()：mpv_terminate_destroy 必须在同一把锁内，否则“校验通过→出锁→销毁→调用”
  会踩到已释放的 mpv 实例。
"""

import threading

import services.mpv_playback as mpv_playback


class _RecordingLock:
    """记录锁持有深度的可重入锁替身，用于断言 mpv 调用是否发生在锁内。"""

    def __init__(self):
        self.depth = 0
        self._lock = threading.RLock()

    def __enter__(self):
        self._lock.acquire()
        self.depth += 1
        return self

    def __exit__(self, exc_type, exc, tb):
        self.depth -= 1
        self._lock.release()
        return False


class _NoopTimer:
    @staticmethod
    def singleShot(*args, **kwargs):
        return None


class _Facade:
    def __init__(self, handle):
        self._lock = _RecordingLock()
        self.mpv_handle = handle
        self._terminated = False
        self.is_playing = True
        self.is_paused = False
        self.current_url = 'http://example.test/thumb.m3u8'
        self.media_info = {}
        self.logger = _NullLogger()
        self.video_widget = object()

    def _has_video_track(self):
        return True

    def _safe_emit(self, *args):
        return None


class _NullLogger:
    def info(self, *args, **kwargs):
        pass

    def debug(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass


def _prepare_thumbnail(monkeypatch, tmp_path, facade):
    """把缓存目录、定时器与线程替身都收进测试进程内。"""
    import utils.app_paths as app_paths

    monkeypatch.setattr(app_paths, 'get_cache_dir', lambda: str(tmp_path))
    monkeypatch.setattr(mpv_playback, 'QTimer', _NoopTimer)


def test_thumbnail_send_happens_while_holding_lock(monkeypatch, tmp_path):
    handle = object()
    facade = _Facade(handle)
    _prepare_thumbnail(monkeypatch, tmp_path, facade)

    sent = []
    send_done = threading.Event()

    def fake_send(h, cmd):
        sent.append((h, list(cmd), facade._lock.depth))
        send_done.set()
        return 0

    import services.mpv_common as mpv_common
    monkeypatch.setattr(mpv_common, 'send_command', fake_send)

    playback = mpv_playback.MpvPlayback(facade)
    playback._capture_thumbnail()

    assert send_done.wait(2), '缩略图线程没有发出截图命令'
    assert sent and sent[0][0] is handle
    assert sent[0][2] == 1, '截图命令必须在持有 _lock 时发出'


def test_thumbnail_skips_when_handle_was_replaced(monkeypatch, tmp_path):
    old_handle = object()
    facade = _Facade(old_handle)
    _prepare_thumbnail(monkeypatch, tmp_path, facade)

    captured = {}

    class _InlineThread:
        def __init__(self, target=None, daemon=None, name=None, args=(), kwargs=None):
            captured['target'] = target

        def start(self):
            # 手动控制执行时机：模拟线程被调度前句柄已被换掉
            pass

    monkeypatch.setattr(mpv_playback.threading, 'Thread', _InlineThread)

    sent = []

    def fake_send(h, cmd):
        sent.append(h)
        return 0

    import services.mpv_common as mpv_common
    monkeypatch.setattr(mpv_common, 'send_command', fake_send)

    playback = mpv_playback.MpvPlayback(facade)
    playback._capture_thumbnail()
    facade.mpv_handle = object()  # 换台/终止后旧句柄已失效
    captured['target']()

    assert sent == [], '句柄被替换后不应再用旧句柄发命令'


def test_terminate_destroys_handle_while_holding_lock(monkeypatch):
    handle = object()
    facade = _Facade(handle)
    playback = mpv_playback.MpvPlayback(facade)

    quit_calls = []
    destroyed = []

    def fake_send(h, cmd):
        quit_calls.append((h, list(cmd), facade._lock.depth))
        return 0

    def fake_destroy(h):
        destroyed.append((h, facade._lock.depth))

    monkeypatch.setattr(mpv_playback, '_mpv_send_command', fake_send)
    monkeypatch.setattr(mpv_playback, 'terminate_destroy_mpv', fake_destroy)

    playback.terminate()

    assert facade.mpv_handle is None
    assert facade._terminated is True
    assert destroyed == [(handle, 1)], 'mpv_terminate_destroy 必须在持有 _lock 时调用'
    assert quit_calls and quit_calls[0][1] == ['quit']
