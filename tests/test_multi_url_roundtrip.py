"""一个标题多地址：导出往返

导出仍是一个 #EXTINF 带多行地址，解析回来的线路与顺序完全一致，
不会散成多条独立条目。
"""
import pytest

from services.m3u_parser import parse_m3u_content

MULTI_URL_M3U = '''#EXTM3U x-tvg-url="http://epg.example/e.xml"
#EXTINF:-1 tvg-id="cctv1" tvg-name="CCTV1" tvg-logo="http://logo.example/1.png" group-title="央视",CCTV-1 综合
http://a.example/cctv1-1.m3u8
http://b.example/cctv1-2.m3u8
http://c.example/cctv1-3.m3u8
#EXTINF:-1 group-title="卫视",湖南卫视
http://d.example/hunan.m3u8
'''


@pytest.fixture
def no_github_proxy(monkeypatch):
    import utils.github_proxy

    monkeypatch.setattr(utils.github_proxy, 'load_settings',
                        lambda: {'enabled': False, 'proxy': ''})


def test_export_round_trip_keeps_multi_url_structure(tmp_path, no_github_proxy):
    from controllers.settings_file_ops import SettingsFileOperations

    channels, _ = parse_m3u_content(MULTI_URL_M3U)
    path = tmp_path / 'out.m3u'
    SettingsFileOperations._save_as_m3u(channels, str(path))

    text = path.read_text(encoding='utf-8')
    # 一个标题只出现一次，它的三条地址各占一行
    assert text.count('CCTV-1 综合') == 1
    assert text.count('#EXTINF') == 2

    reparsed, _ = parse_m3u_content(text)
    assert len(reparsed) == 2
    assert reparsed[0]['urls'] == channels[0]['urls']
    assert reparsed[1]['urls'] == channels[1]['urls']


def test_export_writes_all_lines_of_one_title(tmp_path, no_github_proxy):
    from controllers.settings_file_ops import SettingsFileOperations

    channels = [{'name': 'A', 'url': 'http://a/1',
                 'urls': ['http://a/1', 'http://a/2', 'http://a/3']}]
    path = tmp_path / 'out.m3u'
    SettingsFileOperations._save_as_m3u(channels, str(path))

    body = path.read_text(encoding='utf-8').splitlines()
    assert body[1] == '#EXTINF:-1 tvg-name="A" group-title="A",A' or body[1].startswith('#EXTINF')
    assert body[2:] == ['http://a/1', 'http://a/2', 'http://a/3']
