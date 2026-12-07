"""GitHub 加速代理配置与 URL 改写测试。"""

import pytest

import utils.github_proxy as gp


def _settings(enabled=True, proxy=gp.DEFAULT_PROXY):
    return {'enabled': enabled, 'proxy': proxy, 'proxies': list(gp.PROXY_LIST)}


def test_proxy_list_order_and_default():
    assert gp.DEFAULT_PROXY == 'gh-proxy.com'
    assert len(gp.PROXY_LIST) == 18
    assert gp.PROXY_LIST[0] == 'gh-proxy.com'
    assert gp.PROXY_LIST[0] == gp.DEFAULT_PROXY
    assert gp.PROXY_LIST[2] == 'cfgh.ikgy.top'
    assert gp.PROXY_LIST[10] == 'gh.noki.icu'
    assert gp.PROXY_LIST[-1] == 'proxy.yaoyaoling.net'
    assert 'gh.jïji.gv.uy' not in gp.PROXY_LIST
    # 已失效、确认不可用与同源重复项不再保留
    assert 'gh.jiji.gv.uy' not in gp.PROXY_LIST
    assert 'git.yylx.win' not in gp.PROXY_LIST
    assert 'gg.z321.cc.cd' not in gp.PROXY_LIST
    assert '777.z321.cc.cd' not in gp.PROXY_LIST
    assert 'gh.idayer.com' not in gp.PROXY_LIST
    assert 'ghfile.geekertao.top' not in gp.PROXY_LIST
    assert 'ghp.keleyaa.com' not in gp.PROXY_LIST
    assert len(set(gp.PROXY_LIST)) == len(gp.PROXY_LIST)


def test_rewrite_only_github_hosts():
    cases = [
        'https://github.com/a/b/releases/download/v1/app.apk',
        'https://api.github.com/repos/a/b/releases/latest',
        'https://raw.githubusercontent.com/a/b/main/c.json',
        'https://gist.githubusercontent.com/a/b/raw/x.csv',
        'https://objects.githubusercontent.com/x/y',
        'https://codeload.github.com/a/b/zip/main',
    ]
    for url in cases:
        assert gp.is_github_url(url) is True
        assert gp.rewrite_url(url, True, 'gh-proxy.com') == f'https://gh-proxy.com/{url}'


def test_non_github_urls_untouched():
    for url in (
        'https://example.com/playlist.m3u',
        'https://my-epg.example.org/epg.xml',
        'https://notgithub.com/a/b',
        'https://github.com.evil.example/a/b',
        'http://github.chenc.dev/https://github.com/a/b',
    ):
        assert gp.rewrite_url(url, True, 'gh-proxy.com') == url


def test_rewrite_disabled_and_already_proxied():
    url = 'https://github.com/a/b'
    assert gp.rewrite_url(url, False, 'gh-proxy.com') == url
    proxied = 'https://gh-proxy.com/https://github.com/a/b'
    assert gp.rewrite_url(proxied, True, 'gh-proxy.com') == proxied


def test_blank_proxy_does_not_prefix():
    """加速前缀为空时不加，即使代理开关开启。"""
    url = 'https://raw.githubusercontent.com/a/b/main/logo.png'
    assert gp.rewrite_url(url, True, '') == url
    assert gp.rewrite_url(url, True, '   ') == url


def test_already_proxied_by_other_proxy_not_double():
    """已带任一内置代理前缀的地址不再套一层。"""
    proxied = 'https://ghfast.top/https://github.com/a/b'
    assert gp.rewrite_url(proxied, True, 'gh-proxy.com') == proxied


def test_export_m3u_only_prefixes_logo(monkeypatch, tmp_path):
    """导出 M3U 时只改 tvg-logo，播放地址与其它字段保持原样。"""
    pytest.importorskip('PySide6')
    from controllers.settings_file_ops import SettingsFileOperations

    monkeypatch.setattr(gp, 'load_settings', lambda: _settings(True, 'gh-proxy.com'))
    channels = [{
        'name': 'CCTV-1',
        'url': 'https://raw.githubusercontent.com/a/pl/main.m3u8',
        'group': '央视',
        'tvg_id': 'CCTV1',
        'logo': 'https://raw.githubusercontent.com/a/b/main/CCTV1.png',
        'catchup_source': 'https://example.com/catchup',
    }]
    out = tmp_path / 'export.m3u'
    SettingsFileOperations._save_as_m3u(channels, str(out))
    text = out.read_text(encoding='utf-8')

    assert 'tvg-logo="https://gh-proxy.com/https://raw.githubusercontent.com/a/b/main/CCTV1.png"' in text
    # 播放地址与回看源不加前缀
    assert 'https://gh-proxy.com/https://raw.githubusercontent.com/a/pl/main.m3u8' not in text
    assert text.rstrip().endswith('https://raw.githubusercontent.com/a/pl/main.m3u8')
    assert 'catchup-source="https://example.com/catchup"' in text


def test_normalize_proxy_fallback():
    assert gp._normalize_proxy('https://GHFAST.top/') == 'ghfast.top'
    assert gp._normalize_proxy('unknown.proxy') == gp.DEFAULT_PROXY
    assert gp._normalize_proxy('') == gp.DEFAULT_PROXY


def test_http_session_rewrites_github(monkeypatch):
    import utils.http_session as hs

    captured = {}

    class FakeSession:
        def get(self, url, **kwargs):
            captured['url'] = url
            return 'ok'

    monkeypatch.setattr(hs, 'get_session', lambda: FakeSession())
    monkeypatch.setattr(gp, 'load_settings', lambda: _settings(True, 'ghfast.top'))

    assert hs.get('https://github.com/a/b') == 'ok'
    assert captured['url'] == 'https://ghfast.top/https://github.com/a/b'


def test_http_session_keeps_non_github(monkeypatch):
    import utils.http_session as hs

    captured = {}

    class FakeSession:
        def get(self, url, **kwargs):
            captured['url'] = url
            return 'ok'

    monkeypatch.setattr(hs, 'get_session', lambda: FakeSession())
    monkeypatch.setattr(gp, 'load_settings', lambda: _settings(True))

    hs.get('https://example.com/list.m3u')
    assert captured['url'] == 'https://example.com/list.m3u'
