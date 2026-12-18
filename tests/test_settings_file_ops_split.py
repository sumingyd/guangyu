"""拆分 controllers/settings_file_ops.py 前的行为基线。

settings_file_ops.py 会按职责拆到多个模块，但对外仍只暴露
SettingsFileOperations 这一个类。这里先固定两类东西：

1. 能脱离真实 Qt 运行的纯逻辑行为（播放列表差异判断、代理校验、M3U/TXT 导出、
   使用说明 Markdown 转换、设置窗口尺寸记忆）；
2. 对外导入路径（SettingsFileOperations / DEFAULT_USAGE_CONTENT /
   模块级控件类）以及各职责方法的可达性。

拆分后这些断言必须原样通过，用来证明行为没有变化。
"""

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.qt_stub import ensure_qt_available  # noqa: E402

ensure_qt_available()

import pytest  # noqa: E402

import controllers.settings_file_ops as settings_file_ops  # noqa: E402
from controllers.settings_file_ops import SettingsFileOperations  # noqa: E402


def _ops(**attrs):
    """不跑 __init__ 直接拿实例：被测方法都不依赖构造期状态。"""
    ops = object.__new__(SettingsFileOperations)
    for key, value in attrs.items():
        setattr(ops, key, value)
    return ops


class _Config:
    def __init__(self, values=None):
        self.values = dict(values or {})
        self.saved = 0

    def get_value(self, section, key, default=None):
        return self.values.get(f'{section}/{key}', default)

    def set_value(self, section, key, value):
        self.values[f'{section}/{key}'] = value

    def save_config(self):
        self.saved += 1


# ==================== 播放列表差异判断 ====================


def test_find_active_index_returns_first_enabled():
    sources = [{'url': 'a', 'enabled': False}, {'url': 'b', 'enabled': True}]
    assert SettingsFileOperations._find_active_index(sources) == 1


def test_find_active_index_defaults_and_empty():
    assert SettingsFileOperations._find_active_index([{'url': 'a'}]) == 0
    assert SettingsFileOperations._find_active_index([]) == -1


def test_check_playlist_changed_on_length_and_url():
    ops = SettingsFileOperations
    assert ops._check_playlist_changed([], [{'url': 'a'}], 0) == (True, 0)
    changed, index = ops._check_playlist_changed(
        [{'url': 'a', 'enabled': True}], [{'url': 'b', 'enabled': True}], 0)
    assert (changed, index) == (True, 0)


def test_check_playlist_changed_on_enabled_flag():
    changed, index = SettingsFileOperations._check_playlist_changed(
        [{'url': 'a', 'enabled': True}, {'url': 'b', 'enabled': False}],
        [{'url': 'a', 'enabled': False}, {'url': 'b', 'enabled': True}],
        0,
    )
    assert (changed, index) == (True, 1)


def test_check_playlist_unchanged_keeps_old_index():
    sources = [{'url': 'a', 'enabled': False}, {'url': 'b', 'enabled': True}]
    assert SettingsFileOperations._check_playlist_changed(
        sources, [dict(s) for s in sources], 1) == (False, 1)


def test_check_epg_changed_only_compares_urls():
    ops = SettingsFileOperations
    assert ops._check_epg_changed([{'url': 'a'}], [{'url': 'a'}]) is False
    assert ops._check_epg_changed([], [{'url': 'a'}]) is True
    assert ops._check_epg_changed([{'url': 'a'}], [{'url': 'b'}]) is True


# ==================== 代理地址校验 ====================


def test_invalid_proxy_text_accepts_http_and_blank():
    ops = SettingsFileOperations
    assert ops._invalid_proxy_text('') == ''
    assert ops._invalid_proxy_text('   ') == ''
    assert ops._invalid_proxy_text('http://127.0.0.1:7890') == ''
    assert ops._invalid_proxy_text('HTTPS://proxy.example:443') == ''


def test_invalid_proxy_text_rejects_other_schemes_and_empty_host():
    ops = SettingsFileOperations
    assert ops._invalid_proxy_text('socks5://127.0.0.1:1080') == 'socks5://127.0.0.1:1080'
    assert ops._invalid_proxy_text('127.0.0.1:7890') == '127.0.0.1:7890'
    assert ops._invalid_proxy_text('http://') == 'http://'
    assert ops._invalid_proxy_text(None) == ''


# ==================== M3U / TXT 导出 ====================


@pytest.fixture
def no_github_proxy(monkeypatch):
    import utils.github_proxy

    monkeypatch.setattr(utils.github_proxy, 'load_settings',
                        lambda: {'enabled': False, 'proxy': ''})


def test_save_as_m3u_writes_header_attrs_and_channels(tmp_path, no_github_proxy):
    path = tmp_path / 'out.m3u'
    channels = [
        {
            'name': 'CCTV1',
            'url': 'http://a/1.m3u8',
            'group': '央视',
            'logo': 'http://img/1.png',
            'tvg_id': 'cctv1',
            '_all_tags': {'tvg-name': 'CCTV-1', 'tvg-chno': '1', 'catchup': 'append'},
        },
        {'name': 'NoLogo', 'url': 'http://a/2.m3u8'},
    ]
    SettingsFileOperations._save_as_m3u(
        channels, str(path), {'epg_url': 'http://epg/x.xml', 'catchup-type': 'append'})

    lines = path.read_text(encoding='utf-8').splitlines()
    assert lines[0] == '#EXTM3U x-tvg-url="http://epg/x.xml" catchup-type="append"'
    assert lines[1] == ('#EXTINF:-1 tvg-id="cctv1" tvg-name="CCTV-1" '
                        'tvg-logo="http://img/1.png" tvg-chno="1" '
                        'group-title="央视" catchup="append",CCTV1')
    assert lines[2] == 'http://a/1.m3u8'
    assert lines[3] == '#EXTINF:-1 tvg-name="NoLogo",NoLogo'
    assert lines[4] == 'http://a/2.m3u8'
    assert len(lines) == 5


def test_save_as_m3u_uses_multi_groups_when_present(tmp_path, no_github_proxy):
    path = tmp_path / 'out.m3u'
    SettingsFileOperations._save_as_m3u(
        [{'name': 'X', 'url': 'u', 'group': 'g1', '_groups': ['g1', 'g2']}], str(path))
    assert 'group-title="g1;g2"' in path.read_text(encoding='utf-8')


def test_save_as_txt_writes_name_comma_url(tmp_path):
    path = tmp_path / 'out.txt'
    SettingsFileOperations._save_as_txt(
        [{'name': 'A', 'url': 'http://a'}, {'url': 'http://b'}], str(path))
    assert path.read_text(encoding='utf-8') == 'A,http://a\n,http://b\n'


# ==================== 使用说明 Markdown 转换 ====================


def test_convert_markdown_to_html_builds_headings_list_and_bold():
    ops = SettingsFileOperations
    html = ops._convert_markdown_to_html('## 标题\n### 小节\n- **粗体**项\n正文 **强调**')
    assert '<h2>标题</h2>' in html
    assert '<h3>小节</h3>' in html
    assert '<ul><li><b>粗体</b>项</li></ul>' in html
    assert '<p>正文 <b>强调</b></p>' in html
    assert html.startswith('<html>') and html.rstrip().endswith('</html>')


def test_convert_markdown_to_html_uses_theme_colors():
    from ui.styles import AppStyles

    colors = AppStyles._get_colors()
    html = SettingsFileOperations._convert_markdown_to_html('## T')
    assert colors['accent'] in html
    assert colors['window_text'] in html


def test_default_usage_content_keeps_documented_sections():
    content = settings_file_ops.DEFAULT_USAGE_CONTENT
    assert content.startswith('## 基本操作')
    for section in ('### 1. 打开频道列表', '### 2. 播放频道',
                    '### 3. EPG 电子节目单', '## 高级功能'):
        assert section in content


# ==================== 设置窗口尺寸记忆 ====================


def test_load_saved_settings_size_without_config_returns_none():
    assert _ops(window=SimpleNamespace(config=None))._load_saved_settings_size() is None


def test_load_saved_settings_size_uses_manual_flag():
    cfg = _Config({'UI/settings_dialog_width': '1280',
                   'UI/settings_dialog_height': '800',
                   'UI/settings_dialog_manual_size': '1'})
    ops = _ops(window=SimpleNamespace(config=cfg))
    assert ops._load_saved_settings_size() == (1280, 800)


def test_load_saved_settings_size_ignores_legacy_default():
    cfg = _Config({'UI/settings_dialog_width': '1120',
                   'UI/settings_dialog_height': '740'})
    assert _ops(window=SimpleNamespace(config=cfg))._load_saved_settings_size() is None


def test_load_saved_settings_size_keeps_legacy_manual_size():
    cfg = _Config({'UI/settings_dialog_width': '1000',
                   'UI/settings_dialog_height': '600'})
    assert _ops(window=SimpleNamespace(config=cfg))._load_saved_settings_size() == (1000, 600)


def test_load_saved_settings_size_ignores_broken_values():
    cfg = _Config({'UI/settings_dialog_width': 'abc',
                   'UI/settings_dialog_height': '600'})
    assert _ops(window=SimpleNamespace(config=cfg))._load_saved_settings_size() is None
    cfg_zero = _Config({'UI/settings_dialog_width': '0',
                        'UI/settings_dialog_height': '600'})
    assert _ops(window=SimpleNamespace(config=cfg_zero))._load_saved_settings_size() is None


def test_settings_screen_prefers_window_screen():
    screen = object()
    window = SimpleNamespace(screen=lambda: screen)
    assert _ops(window=window)._settings_screen(SimpleNamespace(screen=lambda: None)) is screen


def test_settings_screen_falls_back_to_dialog_screen():
    fallback = object()
    window = SimpleNamespace(screen=lambda: None)
    dialog = SimpleNamespace(screen=lambda: fallback)
    assert _ops(window=window)._settings_screen(dialog) is fallback


# ==================== 对外接口与职责方法可达性 ====================


def test_public_names_stay_importable():
    assert isinstance(settings_file_ops.DEFAULT_USAGE_CONTENT, str)
    for name in ('_EpgLoadThread', '_AutoOpenPlaylistThread', '_LogoSourcesWidget'):
        assert hasattr(settings_file_ops, name)


def test_responsibility_methods_remain_on_class():
    expected = {
        # 文件操作
        'open_playlist', 'open_specific_file', 'save_as', 'open_recent_file',
        '_load_playlist_file', '_save_playlist_file', '_save_as_m3u', '_save_as_txt',
        '_open_stream', '_open_stream_by_content',
        # 设置对话框骨架
        'player_settings', '_create_settings_dialog', '_apply_initial_dialog_size',
        '_adapt_settings_dialog_height', '_save_settings_dialog_size',
        # 设置分区
        '_build_appearance_section', '_build_general_app_section',
        '_build_close_behavior_section', '_build_screensaver_section',
        '_build_github_proxy_section', '_build_connection_section',
        '_build_network_stream_section', '_build_server_section',
        '_build_sync_section', '_build_protocol_groups',
        '_build_playback_extras_groups', '_build_playback_extras_section',
        '_build_logo_section', '_build_subscription_section',
        # 保存与应用
        '_reset_settings_defaults', '_save_and_close_settings',
        '_extract_playback_settings', '_apply_playback_settings',
        '_apply_runtime_playback_params', '_save_logo_settings',
        # 语言 / 主题 / 帮助 / 布局
        'set_language', 'set_theme', 'set_color_mode', 'set_visual_style',
        'show_about', 'show_usage_instructions', 'save_window_layout',
    }
    missing = {name for name in expected if not hasattr(SettingsFileOperations, name)}
    assert not missing


def test_static_helpers_stay_static():
    import inspect

    for name in ('_find_active_index', '_check_playlist_changed',
                 '_check_epg_changed', '_invalid_proxy_text',
                 '_save_as_m3u', '_save_as_txt', '_convert_markdown_to_html',
                 '_settings_page_content_height'):
        assert isinstance(inspect.getattr_static(SettingsFileOperations, name),
                          staticmethod), name
