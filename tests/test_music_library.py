"""本地音乐库：增量扫描、挂起/恢复、批量让出与进度节流。"""

import os
import shutil
import time
import wave

import pytest

from tests.qt_stub import ensure_qt_available, qt_is_stub

ensure_qt_available()

mutagen = pytest.importorskip('mutagen')
from mutagen.id3 import TALB, TIT2, TPE1  # noqa: E402
from mutagen.wave import WAVE  # noqa: E402

# 真实 Qt 下需要事件循环才能投递跨线程信号（扫描让出/进度回报）
try:
    if not qt_is_stub():
        from PySide6.QtWidgets import QApplication
        _APP_REF = QApplication.instance() or QApplication([])
    else:
        _APP_REF = None
except Exception:  # 无显示环境：退化为不投递（让出仍受 15ms 上限保护）
    _APP_REF = None

from services.music_library import (  # noqa: E402
    SCAN_BATCH,
    YIELD_EVERY_ITEMS,
    MusicLibraryService,
    read_track_metadata,
)


def _make_wav(path: str, title: str, artist: str = '', album: str = '', seconds: float = 0.1):
    frames = int(8000 * seconds)
    with wave.open(path, 'wb') as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(b'\x00\x00' * frames)
    audio = WAVE(path)
    if audio.tags is None:
        audio.add_tags()
    audio.tags.add(TIT2(encoding=3, text=[title]))
    if artist:
        audio.tags.add(TPE1(encoding=3, text=[artist]))
    if album:
        audio.tags.add(TALB(encoding=3, text=[album]))
    audio.save()


def _build_library(root: str, count: int, album: str = '专辑A') -> list:
    paths = []
    for index in range(count):
        sub = os.path.join(root, f'cd{index // 50:02d}')
        os.makedirs(sub, exist_ok=True)
        path = os.path.join(sub, f'track_{index:04d}.wav')
        _make_wav(path, f'曲目{index}', artist='歌手A', album=album)
        paths.append(path)
    return paths


def _pump_events():
    """有真实 Qt 时把排队信号投递出来；替身环境直接返回。"""
    if _APP_REF is None:
        return
    try:
        _APP_REF.processEvents()
    except Exception:
        pass


def _wait_scan(service: MusicLibraryService, timeout: float = 120.0) -> dict:
    summary = {}
    if not qt_is_stub():
        service.scan_finished.connect(lambda payload: summary.update(payload))
    service.start_scan()
    deadline = time.time() + timeout
    while service.is_scanning() and time.time() < deadline:
        _pump_events()
        time.sleep(0.01)
    for _ in range(100):
        if summary:
            break
        _pump_events()
        time.sleep(0.01)
    return summary


@pytest.fixture()
def library_env(tmp_path):
    music_root = tmp_path / 'music'
    music_root.mkdir()
    service = MusicLibraryService(db_path=str(tmp_path / 'music_library.db'))
    assert service.add_root(str(music_root))
    yield service, str(music_root)
    service.shutdown()


def test_read_track_metadata_reads_id3(tmp_path):
    path = str(tmp_path / 'one.wav')
    _make_wav(path, '标题', artist='艺术家', album='专辑')
    meta = read_track_metadata(path)
    assert meta['title'] == '标题'
    assert meta['artist'] == '艺术家'
    assert meta['album'] == '专辑'
    assert meta['duration'] > 0


def test_scan_is_incremental(library_env):
    service, root = library_env
    _build_library(root, 260)

    first = _wait_scan(service)
    assert service.count_tracks() == 260
    assert first.get('unchanged', 0) == 0 if first else True

    second = _wait_scan(service)
    assert service.count_tracks() == 260
    if second:
        # 二次扫描：只有 0 条需要重读
        assert second['unchanged'] == 260
        assert second['added'] == 0
        assert second['updated'] == 0

    rows = service.query_tracks(limit=300)
    assert len(rows) == 260
    assert rows[0]['title'].startswith('曲目')
    assert rows[0]['album'] == '专辑A'
    assert rows[0]['cover_key']


def test_scan_updates_changed_and_removes_missing(library_env):
    service, root = library_env
    paths = _build_library(root, 40)
    _wait_scan(service)
    assert service.count_tracks() == 40

    # 改动一条（大小变化），删除一条
    with open(paths[0], 'ab') as handle:
        handle.write(b'\x00' * 64)
    os.remove(paths[1])

    summary = _wait_scan(service)
    assert service.count_tracks() == 39
    if summary:
        assert summary['updated'] == 1
        assert summary['removed'] == 1
        assert summary['unchanged'] == 38


def test_offline_root_moves_tracks_to_pending_and_recovers(library_env, tmp_path):
    service, root = library_env
    _build_library(root, 30)
    _wait_scan(service)
    assert service.count_tracks() == 30

    # 模拟外接盘拔掉：根目录整个消失
    offline = str(tmp_path / 'music_offline')
    os.rename(root, offline)
    summary = _wait_scan(service)
    assert service.count_tracks() == 0
    assert service.pending_count() == 30
    if summary:
        assert summary['pending'] == 30
        assert summary['removed'] == 0
        assert summary['offline_roots'] == [root]
    assert service.recover_offline_roots() == []

    # 插回：定时检查自动恢复，条目回到库里且挂起清空
    os.rename(offline, root)
    assert service.recover_offline_roots() == [root]
    deadline = time.time() + 60
    while service.is_scanning() and time.time() < deadline:
        time.sleep(0.02)
    assert service.count_tracks() == 30
    assert service.pending_count() == 0


def test_scan_yields_main_loop_and_throttles_progress(library_env):
    service, root = library_env
    _build_library(root, YIELD_EVERY_ITEMS + 60)

    pump_calls = []
    service.set_event_pump(lambda max_ms: pump_calls.append(max_ms))
    progress = []
    finished = []
    if not qt_is_stub():
        service.scan_progress.connect(lambda payload: progress.append(payload))
        service.scan_finished.connect(lambda summary: finished.append(summary))
    _wait_scan(service)

    assert service.count_tracks() == YIELD_EVERY_ITEMS + 60
    assert pump_calls, '扫描过程中必须让出主循环'
    assert all(ms <= 15 for ms in pump_calls)
    if not qt_is_stub():
        assert progress, '至少要有一次进度回报'
        # 1 秒节流：几百个文件的扫描不会产生成百上千条进度信号
        assert len(progress) <= 5
        assert finished and finished[0]['scanned'] == YIELD_EVERY_ITEMS + 60


def test_pending_rows_keep_metadata_for_fast_recovery(library_env, tmp_path):
    service, root = library_env
    _build_library(root, 5)
    _wait_scan(service)
    offline = str(tmp_path / 'gone')
    os.rename(root, offline)
    _wait_scan(service)

    import sqlite3
    conn = sqlite3.connect(service.db_path)
    try:
        rows = conn.execute("SELECT title, album, mtime, size FROM pending").fetchall()
    finally:
        conn.close()
    assert len(rows) == 5
    assert rows[0][0].startswith('曲目')
    assert rows[0][1] == '专辑A'
    assert rows[0][3] > 0


def test_scan_batch_size_is_stable():
    assert SCAN_BATCH == 200
    assert YIELD_EVERY_ITEMS == 200


def test_remove_root_clears_index(library_env):
    service, root = library_env
    _build_library(root, 10)
    _wait_scan(service)
    assert service.count_tracks() == 10
    removed = service.remove_root(root)
    assert removed == 10
    assert service.count_tracks() == 0
    assert service.roots() == []


def test_shutdown_stops_background_scan(library_env):
    service, root = library_env
    _build_library(root, 30)
    service.start_scan()
    service.shutdown()
    assert not service.is_scanning()
