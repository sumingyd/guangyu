"""PC 本地列表删除/清空的持久化测试。

覆盖三种本地列表来源的写回行为：
- .m3u/.m3u8：写回完整 EXTINF，并保留头部 EPG 等属性；
- .txt：按 name,url 两列写回；
- http(s)：远端列表不落本地文件，只记录一次跳过日志。
"""

import os
import sys
import types
from unittest.mock import MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.qt_stub import ensure_qt_available

ensure_qt_available()

import controllers.favorites_controller as favorites_controller  # noqa: E402
from controllers.settings_file_ops import SettingsFileOperations  # noqa: E402
from core.stores.channel_store import ChannelStore  # noqa: E402


class _Window:
    """带 ChannelStore 的最小窗口：_local_channels 是 store 的只读视图。"""

    def __init__(self, channels, path, header_attrs=None):
        self.channel_store = ChannelStore()
        self.channel_store.replace('local', list(channels))
        self._local_playlist_path = path
        self.settings_ops = _fake_ops()
        self.channel_model = types.SimpleNamespace(
            _last_header_attrs=header_attrs or {})
        self.language_manager = types.SimpleNamespace(
            tr=lambda key, default='': default)
        self.playback_settings_ctrl = None
        self.local_channel_list = MagicMock()
        self.local_group_combo = MagicMock()
        self.local_group_combo.currentText.return_value = ''
        self.status_bar_show_message = MagicMock()

    @property
    def _local_channels(self):
        return self.channel_store.local_channels


def _fake_ops():
    """只提供删除流程需要的两个写文件方法（均为静态方法）。"""
    return types.SimpleNamespace(
        _save_as_m3u=SettingsFileOperations._save_as_m3u,
        _save_as_txt=SettingsFileOperations._save_as_txt,
    )


def _make_window(channels, path, header_attrs=None):
    return _Window(channels, path, header_attrs)


def _confirm_all(monkeypatch):
    """确认框直接返回 Yes，「同时删除本地文件」保持不勾选。"""
    box_cls = MagicMock(name='QMessageBox')
    yes = MagicMock(name='Yes')
    box_cls.StandardButton.Yes = yes
    box_cls.return_value.exec.return_value = yes
    checkbox = MagicMock()
    checkbox.isChecked.return_value = False
    monkeypatch.setattr(favorites_controller, 'QMessageBox', box_cls)
    monkeypatch.setattr(favorites_controller, 'QCheckBox', lambda *a, **k: checkbox)


def _channels():
    return [
        {'name': 'CCTV-1', 'url': 'http://live/1.m3u8', 'group': '央视'},
        {'name': 'CCTV-2', 'url': 'http://live/2.m3u8', 'group': '央视'},
        {'name': '湖南卫视', 'url': 'http://live/3.m3u8', 'group': '卫视'},
    ]


def test_delete_writes_back_m3u_and_keeps_header(tmp_path, monkeypatch):
    """删除单条后写回 m3u：条目消失、其余保留、头部属性不丢。"""
    path = tmp_path / 'local.m3u'
    path.write_text('#EXTM3U\n', encoding='utf-8')
    header_attrs = {'epg_url': 'http://epg.example/e.xml', 'catchup': 'append'}
    window = _make_window(_channels(), str(path), header_attrs)
    ctrl = favorites_controller.FavoritesController(window)
    _confirm_all(monkeypatch)

    ctrl._do_delete_local_channels([1])

    assert [c['name'] for c in window._local_channels] == ['CCTV-1', '湖南卫视']
    text = path.read_text(encoding='utf-8')
    assert text.startswith('#EXTM3U x-tvg-url="http://epg.example/e.xml" catchup="append"')
    assert 'http://live/2.m3u8' not in text
    assert 'http://live/1.m3u8' in text
    assert 'http://live/3.m3u8' in text

    # 重新解析写回后的文件（等价于重启后自动打开列表），被删条目不应再出现
    from services.m3u_parser import parse_m3u_content
    parsed, _ = parse_m3u_content(text)
    assert [ch['name'] for ch in parsed] == ['CCTV-1', '湖南卫视']


def test_delete_writes_back_txt_as_name_and_url(tmp_path, monkeypatch):
    """删除单条后按 name,url 两列写回 .txt 列表。"""
    path = tmp_path / 'local.txt'
    path.write_text(
        'CCTV-1,http://live/1.m3u8\nCCTV-2,http://live/2.m3u8\n',
        encoding='utf-8')
    window = _make_window(_channels()[:2], str(path))
    ctrl = favorites_controller.FavoritesController(window)
    _confirm_all(monkeypatch)

    ctrl._do_delete_local_channels([0])

    assert [c['name'] for c in window._local_channels] == ['CCTV-2']
    assert path.read_text(encoding='utf-8') == 'CCTV-2,http://live/2.m3u8\n'


def test_remote_playlist_is_not_written_back(tmp_path, monkeypatch):
    """http(s) 来源只跳过写回并记录一次日志，不把它当本地路径写文件。"""
    messages = []
    monkeypatch.setattr(
        favorites_controller.logger, 'info',
        lambda message, *args, **kwargs: messages.append(str(message)))
    url = 'https://example.com/list.m3u'
    window = _make_window(_channels(), url)
    ctrl = favorites_controller.FavoritesController(window)

    ctrl._persist_local_playlist()
    ctrl._persist_local_playlist()

    assert window._local_channels == _channels()
    skipped = [m for m in messages if '跳过文件写回' in m]
    assert len(skipped) == 1
    assert list(tmp_path.iterdir()) == []


def test_clear_empties_m3u_but_keeps_header(tmp_path, monkeypatch):
    """清空后文件里没有任何频道，但 EXTINF 头部属性完整保留。"""
    path = tmp_path / 'local.m3u'
    path.write_text('#EXTM3U\n', encoding='utf-8')
    header_attrs = {'epg_url': 'http://epg.example/e.xml', 'catchup-days': '7'}
    window = _make_window(_channels(), str(path), header_attrs)
    ctrl = favorites_controller.FavoritesController(window)
    _confirm_all(monkeypatch)

    ctrl._do_clear_local_channels()

    assert window._local_channels == []
    assert path.read_text(encoding='utf-8') == (
        '#EXTM3U x-tvg-url="http://epg.example/e.xml" catchup-days="7"\n'
    )
