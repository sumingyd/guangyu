"""音乐封面优先级链、目录缓存与磁盘缓存（键 = 路径哈希 + 尺寸档）。"""

import io
import os
import time

import pytest

from tests.qt_stub import ensure_qt_available

ensure_qt_available()

pytest.importorskip('mutagen')
image_module = pytest.importorskip('PIL.Image')
from mutagen.id3 import APIC  # noqa: E402
from mutagen.wave import WAVE  # noqa: E402

from services import music_cover_service as cover_mod  # noqa: E402
from services.music_cover_service import (  # noqa: E402
    COVER_SIZE_THUMB,
    MusicCoverService,
    cover_cache_path,
    cover_candidate_rank,
    find_cover_in_dir,
    find_folder_cover,
    normalize_size,
    read_embedded_cover,
)


def _write_image(path: str, color='red', size=(120, 120)):
    image_module.new('RGB', size, color).save(path)


def _write_wav(path: str, with_cover: bool = False):
    import wave
    with wave.open(path, 'wb') as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(b'\x00\x00' * 800)
    audio = WAVE(path)
    if audio.tags is None:
        audio.add_tags()
    if with_cover:
        buffer = io.BytesIO()
        image_module.new('RGB', (60, 60), 'blue').save(buffer, format='PNG')
        audio.tags.add(APIC(encoding=3, mime='image/png', type=3, desc='cover',
                            data=buffer.getvalue()))
    audio.save()


def test_candidate_rank_prefers_positive_words_and_excludes_negative():
    assert cover_candidate_rank('front.jpg')[0] == 0
    assert cover_candidate_rank('cover.png')[0] == 0
    assert cover_candidate_rank('jacket.jpeg')[0] == 0
    assert cover_candidate_rank('AlbumArt.jpg')[0] == 0
    # front 优先于 cover
    assert cover_candidate_rank('front.jpg') < cover_candidate_rank('cover.jpg')
    # 负词一律排除
    assert cover_candidate_rank('back.jpg') is None
    assert cover_candidate_rank('inlay.jpg') is None
    assert cover_candidate_rank('inside_cover.jpg') is None
    # 非图片排除
    assert cover_candidate_rank('front.txt') is None


def test_find_folder_cover_searches_own_dir_then_known_subdirs(tmp_path):
    directory = tmp_path / 'album'
    directory.mkdir()
    _write_image(str(directory / 'back.jpg'))
    _write_image(str(directory / 'front.jpg'))
    _write_image(str(directory / 'cover.png'))
    assert os.path.basename(find_cover_in_dir(str(directory))) == 'front.jpg'

    bare = tmp_path / 'album2'
    (bare / 'scans').mkdir(parents=True)
    _write_image(str(bare / 'scans' / 'cover.jpg'))
    assert find_folder_cover(str(bare)) == str(bare / 'scans' / 'cover.jpg')

    empty = tmp_path / 'album3'
    empty.mkdir()
    _write_image(str(empty / 'inside.jpg'))
    assert find_folder_cover(str(empty)) is None


def test_cache_key_uses_path_hash_and_size_bucket(tmp_path):
    service = MusicCoverService(cache_dir=str(tmp_path / 'covers'))
    track = str(tmp_path / 'a.wav')
    _write_wav(track)
    path_96 = cover_cache_path(track, 96, service.cache_dir())
    path_97 = cover_cache_path(track, 97, service.cache_dir())
    assert path_96 == path_97  # 归一到同一尺寸档
    assert os.path.basename(path_96).endswith('_96.jpg')
    assert normalize_size(1000) == 600
    assert normalize_size(1) == COVER_SIZE_THUMB
    assert service.get_cached(track, 96) is None


def test_embedded_cover_wins_over_folder_image(tmp_path):
    service = MusicCoverService(cache_dir=str(tmp_path / 'covers'))
    track = str(tmp_path / 'song.wav')
    _write_wav(track, with_cover=True)
    _write_image(str(tmp_path / 'cover.jpg'), color='green')

    assert read_embedded_cover(track)
    cached = service.resolve_now(track, 96)
    assert cached and os.path.isfile(cached)
    assert service.get_cached(track, 96) == cached
    with image_module.open(cached) as image:
        assert max(image.size) <= 96


def test_folder_cover_used_when_no_embedded(tmp_path):
    service = MusicCoverService(cache_dir=str(tmp_path / 'covers'))
    album = tmp_path / 'album'
    album.mkdir()
    track = str(album / 'song.wav')
    _write_wav(track)
    _write_image(str(album / 'front.jpg'))

    cached = service.resolve_now(track, 160)
    assert cached and os.path.isfile(cached)


def test_album_cover_search_runs_once_per_directory(tmp_path, monkeypatch):
    service = MusicCoverService(cache_dir=str(tmp_path / 'covers'))
    album = tmp_path / 'album'
    album.mkdir()
    _write_image(str(album / 'cover.jpg'))
    tracks = []
    for index in range(6):
        path = str(album / f'song_{index}.wav')
        _write_wav(path)
        tracks.append(path)

    calls = []
    original = cover_mod.find_folder_cover

    def _counting(directory):
        calls.append(directory)
        return original(directory)

    monkeypatch.setattr(cover_mod, 'find_folder_cover', _counting)
    results = [service.resolve_now(track, 96) for track in tracks]

    assert all(results)
    assert calls[0] == str(album)
    assert len(calls) == 1, '同一专辑只搜索一次'


def test_request_queue_fills_cache_without_render_thread_decode(tmp_path):
    service = MusicCoverService(cache_dir=str(tmp_path / 'covers'))
    track = str(tmp_path / 'song.wav')
    _write_wav(track, with_cover=True)

    assert service.get_cached(track, 96) is None
    assert service.request(track, 96) is True
    # 已在队列里不重复入队
    assert service.request(track, 96) is False
    deadline = time.time() + 20
    while not service.get_cached(track, 96) and time.time() < deadline:
        time.sleep(0.02)
    assert service.get_cached(track, 96)
    service.shutdown()


def test_no_cover_returns_none(tmp_path):
    service = MusicCoverService(cache_dir=str(tmp_path / 'covers'))
    album = tmp_path / 'plain'
    album.mkdir()
    track = str(album / 'song.wav')
    _write_wav(track)
    assert service.resolve_now(track, 96) is None
    assert service.get_cached(track, 96) is None
