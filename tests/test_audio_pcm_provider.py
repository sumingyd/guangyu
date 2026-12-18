"""音频可视化预解码回归测试：内存上限与 ffmpeg 进程回收。"""

import importlib
import io
import threading
import time

import pytest

from tests.qt_stub import ensure_qt_available

ensure_qt_available()

np = pytest.importorskip('numpy')


def _wait(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


class _FakeProc:
    """最小 ffmpeg 进程替身：按块吐 PCM，kill 后 read 返回 EOF。"""

    def __init__(self, chunk, eof_after=None, read_gate=None):
        self._chunk = chunk
        self.eof_after = eof_after
        self.read_gate = read_gate
        self.read_calls = 0
        self.killed = False
        self.waited = False
        self.stdout = self
        self.stderr = io.BytesIO(b'')

    def read(self, n):
        self.read_calls += 1
        if self.read_gate is not None:
            self.read_gate.wait(5)
        if self.killed:
            return b''
        if self.eof_after is not None and self.read_calls > self.eof_after:
            return b''
        return self._chunk

    def kill(self):
        self.killed = True
        if self.read_gate is not None:
            self.read_gate.set()

    def wait(self, timeout=None):
        self.waited = True
        return 0


@pytest.fixture
def audio_mod():
    return importlib.import_module('services.audio_visual_service')


def test_decode_stops_at_max_seconds(monkeypatch, audio_mod):
    monkeypatch.setattr(audio_mod, 'MAX_PCM_SECONDS', 2)
    chunk = b'\x01\x00' * (audio_mod.SAMPLE_RATE * audio_mod.AUDIO_CHANNELS)
    procs = []

    def fake_popen(*args, **kwargs):
        proc = _FakeProc(chunk)
        procs.append(proc)
        return proc

    monkeypatch.setattr(audio_mod.subprocess, 'Popen', fake_popen)

    provider = audio_mod.AudioPCMProvider()
    provider.start('/tmp/fake-long.flac')

    assert _wait(lambda: not provider._loading), '预解码线程没有结束'
    assert procs and procs[0].killed, '达到上限后必须主动结束 ffmpeg'
    assert procs[0].waited, '结束 ffmpeg 后必须 wait 回收'
    assert len(provider._pcm_mono) == 2 * audio_mod.SAMPLE_RATE
    assert provider._duration == pytest.approx(2.0)


def test_stop_terminates_running_ffmpeg(monkeypatch, audio_mod):
    gate = threading.Event()
    procs = []

    def fake_popen(*args, **kwargs):
        proc = _FakeProc(b'\x00\x00' * 64, read_gate=gate)
        procs.append(proc)
        return proc

    monkeypatch.setattr(audio_mod.subprocess, 'Popen', fake_popen)

    provider = audio_mod.AudioPCMProvider()
    provider.start('/tmp/fake-running.flac')
    assert _wait(lambda: procs), '没有启动 ffmpeg'

    provider.stop()

    assert procs[0].killed, 'stop() 必须结束仍在运行的 ffmpeg'
    assert _wait(lambda: procs[0].waited), 'stop() 后必须回收进程'


def test_start_terminates_previous_ffmpeg(monkeypatch, audio_mod):
    gate = threading.Event()
    procs = []

    def fake_popen(*args, **kwargs):
        if procs:
            proc = _FakeProc(b'\x00\x00' * 64, eof_after=1)
        else:
            proc = _FakeProc(b'\x00\x00' * 64, read_gate=gate)
        procs.append(proc)
        return proc

    monkeypatch.setattr(audio_mod.subprocess, 'Popen', fake_popen)

    provider = audio_mod.AudioPCMProvider()
    provider.start('/tmp/fake-a.flac')
    assert _wait(lambda: procs), '没有启动第一个 ffmpeg'

    provider.start('/tmp/fake-b.flac')

    assert procs[0].killed, '换曲时必须结束上一首的 ffmpeg'
    assert _wait(lambda: len(procs) == 2 and procs[1].killed), '第二个 ffmpeg 未被回收'
