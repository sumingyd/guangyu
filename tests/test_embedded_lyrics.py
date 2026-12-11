"""内嵌歌词读取与切歌状态回归测试。

覆盖两类用户反馈的问题：
  1. 内嵌歌词"有时显示有时不显示"：ID3 的 USLT/SYLT 实际存储键带
     ``::lang[:desc]`` 后缀（如 ``USLT::eng``），裸键 ``in tags`` 判断恒为
     False，导致带 USLT/SYLT/TXXX 歌词的 MP3、带 ©lyr 的 M4A 全部读不到；
  2. 切歌后歌词错位/残留：自动路径 ``_auto_show_lyrics`` 在新歌读不到歌词时
     直接 return，上一首的歌词继续挂在屏上；手动路径 ``_refresh_lyrics`` 在
     读取失败时因为 ``has_lyrics()`` 为真而跳过占位，同样残留旧内容。

测试用仓库自带 ffmpeg 生成最小真实音频样本（找不到 ffmpeg 时跳过）。
"""

import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PySide6.QtWidgets')
pytest.importorskip('mutagen')

from mutagen.flac import FLAC  # noqa: E402
from mutagen.id3 import ID3, Encoding, SYLT, TXXX, USLT  # noqa: E402
from mutagen.mp4 import MP4  # noqa: E402

from services.audio_visual_service import (  # noqa: E402
    AudioVisualService,
    extract_lyrics,
)

LRC = '[00:01.00]第一句歌词\n[00:05.00]第二句歌词'


def _find_ffmpeg():
    repo_ffmpeg = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'ffmpeg', 'ffmpeg.exe')
    if os.path.isfile(repo_ffmpeg):
        return repo_ffmpeg
    return shutil.which('ffmpeg')


_FFMPEG = _find_ffmpeg()


def _gen_silent(tmp_path, name):
    if not _FFMPEG:
        pytest.skip('缺少 ffmpeg，无法生成音频样本')
    path = tmp_path / name
    args = [_FFMPEG, '-y', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1',
            '-loglevel', 'error']
    if name.endswith('.m4a'):
        args += ['-c:a', 'aac']
    args.append(str(path))
    subprocess.run(args, check=True)
    return str(path)


# ---------------------------------------------------------------------------
# extract_lyrics：标签差异导致读不出
# ---------------------------------------------------------------------------

def test_extract_lyrics_mp3_uslt(tmp_path):
    path = _gen_silent(tmp_path, 'uslt.mp3')
    tags = ID3()
    tags.add(USLT(encoding=Encoding.UTF8, lang='eng', desc='', text=LRC))
    tags.save(path)
    assert extract_lyrics(path) == LRC


def test_extract_lyrics_mp3_uslt_with_desc(tmp_path):
    path = _gen_silent(tmp_path, 'uslt_desc.mp3')
    tags = ID3()
    tags.add(USLT(encoding=Encoding.UTF8, lang='chi', desc='歌词', text=LRC))
    tags.save(path)
    assert extract_lyrics(path) == LRC


def test_extract_lyrics_mp3_sylt(tmp_path):
    path = _gen_silent(tmp_path, 'sylt.mp3')
    tags = ID3()
    tags.add(SYLT(encoding=Encoding.UTF8, lang='eng', format=2, type=1,
                  text=[(LRC, 1000)]))
    tags.save(path)
    assert extract_lyrics(path) == LRC


def test_extract_lyrics_mp3_txxx(tmp_path):
    path = _gen_silent(tmp_path, 'txxx.mp3')
    tags = ID3()
    tags.add(TXXX(encoding=Encoding.UTF8, desc='LYRICS', text=[LRC]))
    tags.save(path)
    assert extract_lyrics(path) == LRC


def test_extract_lyrics_m4a_lyr(tmp_path):
    path = _gen_silent(tmp_path, 'lyr.m4a')
    audio = MP4(path)
    audio['\xa9lyr'] = [LRC]
    audio.save()
    assert extract_lyrics(path) == LRC


def test_extract_lyrics_flac_lyrics_case_insensitive(tmp_path):
    for name, key in (('lyrics_lower.flac', 'lyrics'), ('lyrics_upper.flac', 'LYRICS')):
        path = _gen_silent(tmp_path, name)
        audio = FLAC(path)
        audio[key] = LRC
        audio.save()
        assert extract_lyrics(path) == LRC


def test_extract_lyrics_no_tags_returns_none(tmp_path):
    path = _gen_silent(tmp_path, 'notag.mp3')
    assert extract_lyrics(path) is None


def test_extract_lyrics_missing_file_returns_none(tmp_path):
    assert extract_lyrics(str(tmp_path / 'missing.mp3')) is None


# ---------------------------------------------------------------------------
# 切歌状态残留：自动路径（音频可视化触发）
# ---------------------------------------------------------------------------

class _RecordingLyricsWidget:
    def __init__(self):
        self.calls = []
        self.stopped = False
        self.shown = False
        self.hidden = False

    def set_lyrics(self, text, is_lrc=True, source='embedded'):
        self.calls.append((text, is_lrc, source))

    def has_lyrics(self):
        return bool(self.calls and self.calls[-1][0])

    def get_lyrics_source(self):
        return self.calls[-1][2] if self.calls else ''

    def setGeometry(self, *a, **k):
        pass

    def show(self):
        self.shown = True

    def hide(self):
        self.hidden = True

    def raise_(self):
        pass

    def start(self):
        pass

    def stop(self):
        self.stopped = True


class _FakeVisualWidget:
    def __init__(self, parent):
        self._parent = parent

    def parent(self):
        return self._parent


class _FakeMainWindow:
    def __init__(self):
        self.player_controller = SimpleNamespace()
        self.video_frame = None
        self._lyrics_widget = _RecordingLyricsWidget()


def _make_service(window):
    svc = AudioVisualService(player_controller=None)
    svc._widget = _FakeVisualWidget(parent=window)
    return svc


def test_auto_show_lyrics_switch_to_song_without_lyrics_clears_old(tmp_path):
    song_a = _gen_silent(tmp_path, 'a.mp3')
    tags = ID3()
    tags.add(USLT(encoding=Encoding.UTF8, lang='eng', desc='', text=LRC))
    tags.save(song_a)
    song_b = _gen_silent(tmp_path, 'b.mp3')

    window = _FakeMainWindow()
    svc = _make_service(window)

    svc.prepare_before_loadfile(song_a)
    svc._auto_show_lyrics()
    assert window._lyrics_widget.calls[-1] == (LRC, True, 'embedded')

    # 切到没有内嵌歌词的歌：必须显示占位，不允许残留上一首内容
    svc.prepare_before_loadfile(song_b)
    svc._auto_show_lyrics()
    text, _is_lrc, source = window._lyrics_widget.calls[-1]
    assert source == 'placeholder'
    assert '第一句歌词' not in text


def test_auto_hide_lyrics_clears_content(tmp_path):
    song_a = _gen_silent(tmp_path, 'a.mp3')
    tags = ID3()
    tags.add(USLT(encoding=Encoding.UTF8, lang='eng', desc='', text=LRC))
    tags.save(song_a)

    window = _FakeMainWindow()
    svc = _make_service(window)
    svc.prepare_before_loadfile(song_a)
    svc._auto_show_lyrics()

    svc._auto_hide_lyrics()
    text, _is_lrc, source = window._lyrics_widget.calls[-1]
    assert text == '' and source == ''
    assert window._lyrics_widget.stopped and window._lyrics_widget.hidden


# ---------------------------------------------------------------------------
# 切歌状态残留：手动路径（LyricsController._refresh_lyrics）
# ---------------------------------------------------------------------------

def _make_facade(widget):
    return SimpleNamespace(window=SimpleNamespace(
        _lyrics_widget=widget,
        current_channel={'url': ''},
        language_manager=SimpleNamespace(tr=lambda key, default='': default),
        video_frame=None,
    ))


def test_refresh_lyrics_switch_channel_without_lyrics_shows_placeholder(tmp_path):
    from controllers.lyrics_controller import LyricsController

    song_a = _gen_silent(tmp_path, 'a.mp3')
    tags = ID3()
    tags.add(USLT(encoding=Encoding.UTF8, lang='eng', desc='', text=LRC))
    tags.save(song_a)
    song_b = _gen_silent(tmp_path, 'b.mp3')

    widget = _RecordingLyricsWidget()
    ctrl = LyricsController(_make_facade(widget))
    ctrl._facade.window.current_channel = {'url': song_a}

    ctrl._refresh_lyrics()
    assert widget.calls[-1] == (LRC, True, 'embedded')

    ctrl._facade.window.current_channel = {'url': song_b}
    ctrl._refresh_lyrics()
    text, _is_lrc, source = widget.calls[-1]
    assert source == 'placeholder'
    assert '第一句歌词' not in text

    # 同一频道重复刷新：已抽取过且有内容，不再重复提取
    n = len(widget.calls)
    ctrl._refresh_lyrics()
    assert len(widget.calls) == n


def test_refresh_lyrics_external_cleared_on_channel_switch(tmp_path):
    from controllers.lyrics_controller import LyricsController

    song_a = _gen_silent(tmp_path, 'a.mp3')
    song_b = _gen_silent(tmp_path, 'b.mp3')

    widget = _RecordingLyricsWidget()
    widget.set_lyrics('外部歌词内容', is_lrc=False, source='external')
    ctrl = LyricsController(_make_facade(widget))
    ctrl._external_lyrics_url = song_a
    ctrl._facade.window.current_channel = {'url': song_a}

    # 同频道：外部歌词优先，不被内嵌覆盖
    ctrl._refresh_lyrics()
    assert widget.calls[-1] == ('外部歌词内容', False, 'external')

    # 换频道：外部歌词必须清掉，显示本频道占位而非旧外部歌词
    ctrl._facade.window.current_channel = {'url': song_b}
    ctrl._refresh_lyrics()
    text, _is_lrc, source = widget.calls[-1]
    assert source == 'placeholder'
    assert '外部歌词内容' not in text


# ---------------------------------------------------------------------------
# LyricsWidget 状态复位
# ---------------------------------------------------------------------------

@pytest.fixture(scope='module')
def qt_app():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


def test_lyrics_widget_set_lyrics_resets_state(qt_app, tmp_path):
    from ui.lyrics_widget import LyricsWidget

    lw = LyricsWidget(None)
    lw.set_lyrics(LRC, is_lrc=True, source='embedded')
    assert lw.has_lyrics()
    lw.update_time(6.0)
    assert lw._current_idx >= 0

    # 清空后索引必须复位，update_time 不得再推进
    lw.set_lyrics('', is_lrc=False, source='')
    assert not lw.has_lyrics()
    assert lw.get_lyrics_source() == ''
    assert lw._current_idx == -1
    lw.update_time(10.0)
    assert lw._current_idx == -1


def test_lyrics_widget_placeholder_counts_as_content(qt_app):
    from ui.lyrics_widget import LyricsWidget

    lw = LyricsWidget(None)
    lw.set_lyrics('未找到内嵌歌词', is_lrc=False, source='placeholder')
    assert lw.has_lyrics()
    assert lw.get_lyrics_source() == 'placeholder'
