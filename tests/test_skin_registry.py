"""皮肤包扫描/校验/回退（纯逻辑 + 样式模板）。

用户要求：``skins/`` 下放一个文件夹就能被扫描、加载、切换；非法或缺少
文件时回退 classic 并写日志，不能白屏。这里锁定包格式契约与失败路径。
"""

import importlib.util
import json
import os

import pytest

from tests.qt_stub import qt_is_stub

if qt_is_stub():
    pytest.skip("当前使用 PySide6 替身，跳过皮肤样式测试", allow_module_level=True)
if importlib.util.find_spec("PySide6.QtWidgets") is None:
    pytest.skip("未安装 PySide6，跳过皮肤样式测试", allow_module_level=True)

from core.stores.window_layout_store import WindowLayoutStore  # noqa: E402
from ui import skin_registry  # noqa: E402
from ui.layout_themes import (  # noqa: E402
    LAYOUT_CLASSIC, SIDEBAR_OVERLAY, get_layout_spec, is_layout_theme_selectable,
    selectable_layout_themes,
)
from ui.skin_registry import (  # noqa: E402
    SkinError, get_skin, get_skin_spec, load_skin, menu_contrast, scan_skins,
)
from ui.theme_startup import resolve_startup_theme  # noqa: E402

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_DEFAULT_LAYOUT = {
    'sidebar': {
        'mode': 'overlay', 'side': 'right', 'tabs': ['playlist', 'epg'],
        'default_tab': 'playlist', 'width': 300, 'min_width': 220,
        'max_width': 520, 'collapsible': True,
    },
    'epg_form': 'tab',
    'control': {'style': 'embedded_potplayer', 'density': 'compact', 'height': 36},
    'window': {
        'chrome': 'frameless', 'titlebar': 'custom', 'menu': 'hamburger',
        'statusbar': 'hidden', 'titlebar_height': 32, 'size': [1280, 720],
        'color_mode': 'dark',
    },
    'panels': {'default_open': ['playlist'], 'default_closed': ['epg']},
    'flags': {},
}

_DEFAULT_STYLES = {
    'window': 'QWidget#contentArea { background-color: {{bg}}; }\n',
    'titlebar': 'QWidget#themeTitleBar { background-color: {{panel_bg}}; }\n',
    'menu': ('QMenu { background-color: {{panel_bg}}; color: {{text}}; }\n'
             'QMenu::item:selected { background-color: {{accent}}; color: {{accent_text}}; }\n'),
    'controlbar': ('QFrame#themeControlBar { background-color: {{panel_bg}}; }\n'
                   'QToolButton { color: {{muted}}; }\n'),
    'sidebar': ('QWidget#layoutSidebar { background-color: {{panel_bg}}; }\n'
                'QListWidget { color: {{text}}; }\n'),
}


def _write_skin(base, skin_id, *, manifest=None, layout=None, styles=None,
                icons=None):
    path = os.path.join(base, skin_id)
    os.makedirs(path, exist_ok=True)
    data = {
        'schema': 1,
        'id': skin_id,
        'name': skin_id.title(),
        'description': '测试皮肤',
        'version': '1.0.0',
        'accent': '#22ccaa',
        'color_mode': 'dark',
        'layout': layout or json.loads(json.dumps(_DEFAULT_LAYOUT)),
        'styles': {},
        'icons': icons or {},
    }
    data.update(manifest or {})
    if styles is None:
        styles = dict(_DEFAULT_STYLES)
    for section, text in styles.items():
        rel = f'styles/{section}.qss'
        os.makedirs(os.path.join(path, 'styles'), exist_ok=True)
        with open(os.path.join(path, rel), 'w', encoding='utf-8') as f:
            f.write(text)
        data['styles'][section] = rel
    with open(os.path.join(path, 'skin.json'), 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    return path


@pytest.fixture(autouse=True)
def _fresh_registry(monkeypatch):
    monkeypatch.delenv('GUANGYU_SKINS_DIR', raising=False)
    skin_registry.reset_skin_cache()
    yield
    skin_registry.reset_skin_cache()


def test_extended_schema_drives_control_list_and_epg(tmp_path):
    """新增 schema 字段：底栏尺寸/全屏隐藏、列表密度、节目单配色。"""
    package = load_skin(os.path.join(_REPO_ROOT, 'skins', 'potplayer'))
    spec = get_skin_spec('potplayer')
    assert spec.control_icon_size == 18
    assert spec.control_button_size == (41, 40)
    assert spec.control_spacing == 0
    assert spec.control_progress == 'bottom'
    assert spec.control_seek_height == 20
    assert spec.control_volume_width == 70
    assert spec.control_icon_color == '#e6e6e6'
    assert spec.control_panel_icon_color == '#f2c14e'
    assert spec.control_panel_side == 'right'
    assert spec.control_fullscreen_autohide is True
    assert spec.control_autohide_ms == 3000
    assert spec.control_order == (
        'play', 'stop', 'prev', 'next', 'volume', 'progress',
        'volume_slider', 'more', 'fullscreen')
    assert spec.list_row_height == 40
    assert spec.list_detail_row_height == 58
    assert spec.list_logo_size == (40, 28)
    assert spec.list_detail_logo_size == (52, 38)
    assert spec.list_show_number is True
    assert dict(spec.epg_colors)['catchup'] == '#ff8a2b'
    assert dict(spec.epg_colors)['live'] == '#ff4d4f'
    # 行样式/图标都来自皮肤包
    assert 'QLabel#channel_number' in package.render('list')
    for name in ('play', 'pause', 'prev', 'next', 'stop', 'volume', 'more',
                 'fullscreen'):
        assert package.icon(name, '#ffffff'), name
    # 右键菜单与设置页样式也来自皮肤包，且资源齐全
    menu_qss = package.render('menu')
    assert 'QMenu::separator' in menu_qss
    assert 'QMenu::item:selected' in menu_qss
    assert 'indicator:checked' in menu_qss
    settings_qss = package.render('settings')
    assert 'settingsCategoryNav' in settings_qss
    assert 'QCheckBox::indicator' in settings_qss
    assert 'QScrollBar::handle' in settings_qss
    for asset in ('check', 'radio_dot', 'arrow_down', 'arrow_right'):
        path = os.path.join(package.path, 'assets', 'icons', f'{asset}.svg')
        assert os.path.isfile(path), asset


def test_extended_schema_defaults_do_not_leak_into_classic(tmp_path):
    package = load_skin(_write_skin(str(tmp_path), 'plain'))
    spec = skin_registry.spec_from_skin(package)
    assert spec.control_icon_size == 0
    assert spec.control_button_size == ()
    assert spec.control_fullscreen_autohide is False
    assert spec.list_row_height == 0
    assert spec.list_logo_size == ()
    assert spec.list_show_number is False
    assert spec.epg_colors == ()
    classic = get_layout_spec(LAYOUT_CLASSIC)
    assert classic.control_fullscreen_autohide is False
    assert classic.list_row_height == 0
    assert classic.epg_colors == ()


def test_extended_schema_rejects_bad_values(tmp_path):
    cases = []
    layout = json.loads(json.dumps(_DEFAULT_LAYOUT))
    layout['control'].update({'icon_size': 4})
    cases.append(('bad_icon_size', layout, 'control.icon_size'))
    layout = json.loads(json.dumps(_DEFAULT_LAYOUT))
    layout['control'].update({'button_size': [8, 24]})
    cases.append(('bad_button_size', layout, 'control.button_size'))
    layout = json.loads(json.dumps(_DEFAULT_LAYOUT))
    layout['control'].update({'fullscreen_autohide': 'yes'})
    cases.append(('bad_autohide_flag', layout, 'fullscreen_autohide'))
    layout = json.loads(json.dumps(_DEFAULT_LAYOUT))
    layout['control'].update({'autohide_ms': 200})
    cases.append(('bad_autohide_ms', layout, 'autohide_ms'))
    layout = json.loads(json.dumps(_DEFAULT_LAYOUT))
    layout['list'] = {'row_height': 6}
    cases.append(('bad_row_height', layout, 'list.row_height'))
    layout = json.loads(json.dumps(_DEFAULT_LAYOUT))
    layout['list'] = {'logo_size': [0, 28]}
    cases.append(('bad_logo_size', layout, 'list.logo_size'))
    layout = json.loads(json.dumps(_DEFAULT_LAYOUT))
    layout['list'] = {'show_number': 'yes'}
    cases.append(('bad_show_number', layout, 'show_number'))
    layout = json.loads(json.dumps(_DEFAULT_LAYOUT))
    layout['epg'] = {'live': 'red'}
    cases.append(('bad_epg_color', layout, 'epg.live'))

    for skin_id, layout, message in cases:
        with pytest.raises(SkinError, match=message):
            load_skin(_write_skin(str(tmp_path), skin_id, layout=layout))


def test_bundled_potplayer_skin_is_valid_and_drives_structure():
    path = os.path.join(_REPO_ROOT, 'skins', 'potplayer')
    package = load_skin(path)
    assert package.id == 'potplayer'
    # 样式区域覆盖窗口/标题栏/菜单/控制条/侧栏/面板，不是只换颜色
    for section in ('window', 'titlebar', 'menu', 'controlbar', 'sidebar',
                    'panel', 'statusbar'):
        assert package.render(section), section
    # 图标资源来自皮肤包目录
    icon = package.icon('list_view', '#ff8a2b')
    assert icon and os.path.isfile(icon)
    assert os.path.abspath(path) in os.path.abspath(icon) or 'skins/potplayer' in icon

    spec = get_skin_spec('potplayer')
    assert spec is not None
    assert spec.skin_id == 'potplayer'
    assert spec.sidebar_mode == SIDEBAR_OVERLAY
    assert spec.sidebar_tabs == ('playlist', 'epg')
    # PotPlayer 收起后不留 34px 窄条，整条侧栏隐藏
    assert spec.sidebar_collapsed_width == 0
    assert spec.control_style == 'embedded_potplayer'
    assert spec.control_height == 61
    assert spec.titlebar_height == 30
    # 皮肤只声明视频区尺寸，整窗尺寸由引擎按「视频区 + 标题栏 + 底栏」推算
    assert spec.video_size == (1280, 720)
    assert spec.compact_window == ()
    assert spec.window_chrome == 'frameless'
    assert spec.menu_style == 'hamburger'
    assert spec.accent == '#ff8a2b'
    # 通过统一入口拿到的是皮肤规格
    assert get_layout_spec('potplayer').skin_id == 'potplayer'


def test_scan_skips_invalid_packages_and_keeps_valid(tmp_path, monkeypatch):
    root = tmp_path / 'skins'
    root.mkdir()
    _write_skin(str(root), 'neon')
    # 1) JSON 坏了
    broken = root / 'broken'
    broken.mkdir()
    (broken / 'skin.json').write_text('{not json', encoding='utf-8')
    # 2) 缺 skin.json
    (root / 'empty').mkdir()
    # 3) 缺 layout 文件
    missing_layout = root / 'missing_layout'
    missing_layout.mkdir()
    (missing_layout / 'skin.json').write_text(json.dumps({
        'schema': 1, 'id': 'missing_layout', 'name': '缺布局',
        'layout': 'layout.json', 'styles': {'window': 'w.qss'},
    }), encoding='utf-8')
    # 4) 缺必需样式区域
    _write_skin(str(root), 'no_style', styles={'window': 'QWidget { color: {{text}}; }\n'})
    # 5) id 和目录名不一致
    _write_skin(str(root), 'wrong_id', manifest={'id': 'other'})

    monkeypatch.setenv('GUANGYU_SKINS_DIR', str(root))
    skins = scan_skins(force=True)
    assert set(skins) == {'neon'}
    errors = {os.path.basename(item['path']): item['error']
              for item in skin_registry.skin_errors()}
    assert {'broken', 'empty', 'missing_layout', 'no_style', 'wrong_id'} <= set(errors)
    assert 'JSON' in errors['broken'] or 'json' in errors['broken']
    assert 'skin.json' in errors['empty']
    assert 'layout' in errors['missing_layout']
    assert '样式' in errors['no_style']
    assert '目录名' in errors['wrong_id']


def test_classic_id_is_reserved_for_builtin_fallback(tmp_path):
    path = _write_skin(str(tmp_path), 'classic')
    with pytest.raises(SkinError, match='保留'):
        load_skin(path)


def test_missing_files_and_unknown_tokens_are_rejected(tmp_path):
    path = _write_skin(str(tmp_path), 'bad_token',
                       styles={'window': 'QWidget { color: {{nope}}; }\n',
                               'titlebar': _DEFAULT_STYLES['titlebar'],
                               'menu': _DEFAULT_STYLES['menu'],
                               'controlbar': _DEFAULT_STYLES['controlbar'],
                               'sidebar': _DEFAULT_STYLES['sidebar']})
    with pytest.raises(SkinError, match='占位符'):
        load_skin(path)

    escape = _write_skin(
        str(tmp_path), 'escape',
        styles=dict(_DEFAULT_STYLES, window='QWidget { border-image: url({{asset:../../etc/passwd}}); }\n'))
    with pytest.raises(SkinError, match='越界'):
        load_skin(escape)


def test_bad_layout_values_are_rejected(tmp_path):
    layout = json.loads(json.dumps(_DEFAULT_LAYOUT))
    layout['control']['style'] = 'not-a-style'
    with pytest.raises(SkinError, match='control.style'):
        load_skin(_write_skin(str(tmp_path), 'bad_control', layout=layout))

    layout = json.loads(json.dumps(_DEFAULT_LAYOUT))
    layout['sidebar']['width'] = 900
    layout['sidebar']['max_width'] = 500
    with pytest.raises(SkinError, match='min<=width<=max'):
        load_skin(_write_skin(str(tmp_path), 'bad_width', layout=layout))


class _FakeFacade:
    def __init__(self):
        self.values = {}

    def get_value(self, section, key, default=None):
        return self.values.get((section, key), default)

    def set_value(self, section, key, value):
        self.values[(section, key)] = value

    def save_config(self):
        return True

    def _parse_bool(self, value):
        return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def test_saved_invalid_skin_falls_back_to_classic(monkeypatch, tmp_path):
    root = tmp_path / 'skins'
    root.mkdir()
    _write_skin(str(root), 'neon')
    monkeypatch.setenv('GUANGYU_SKINS_DIR', str(root))
    skin_registry.reset_skin_cache()

    store = WindowLayoutStore(_FakeFacade())
    store.save_layout_theme('ghost')
    assert store.load_layout_theme() == LAYOUT_CLASSIC
    store.save_layout_theme('neon')
    assert store.load_layout_theme() == 'neon'

    valid = skin_registry.selectable_theme_ids()
    assert 'neon' in valid
    assert resolve_startup_theme('ghost', '', valid) == (LAYOUT_CLASSIC, 'invalid-saved')
    assert resolve_startup_theme('neon', '', valid) == ('neon', 'saved')


def test_skin_appears_in_menu_and_can_be_disabled(tmp_path, monkeypatch):
    root = tmp_path / 'skins'
    root.mkdir()
    _write_skin(str(root), 'neon')
    monkeypatch.setenv('GUANGYU_SKINS_DIR', str(root))
    skin_registry.reset_skin_cache()

    ids = [spec.id for spec in selectable_layout_themes()]
    assert ids[0] == LAYOUT_CLASSIC
    assert 'neon' in ids
    assert is_layout_theme_selectable('neon')

    # 坏包从菜单消失，内置 classic 仍在
    bad = root / 'broken'
    bad.mkdir()
    (bad / 'skin.json').write_text('not json', encoding='utf-8')
    skin_registry.reset_skin_cache()
    ids = [spec.id for spec in selectable_layout_themes()]
    assert 'broken' not in ids
    assert ids[0] == LAYOUT_CLASSIC


def test_render_substitutes_all_tokens_and_icons(tmp_path, monkeypatch):
    root = tmp_path / 'skins'
    root.mkdir()
    icon_dir = root / 'neon' / 'assets'
    icon_dir.mkdir(parents=True)
    (icon_dir / 'dot.svg').write_text(
        '<svg xmlns="http://www.w3.org/2000/svg">'
        '<circle fill="{{icon_color}}"/></svg>', encoding='utf-8')
    path = _write_skin(str(root), 'neon',
                       icons={'dot': 'assets/dot.svg'})
    monkeypatch.setenv('GUANGYU_SKINS_DIR', str(root))
    skin_registry.reset_skin_cache()
    package = load_skin(path)

    for section in package.styles:
        rendered = package.render(section)
        assert '{{' not in rendered, (section, rendered)
    assert '#22ccaa' in package.render('menu')

    icon = package.icon('dot', '#123456')
    assert os.path.isfile(icon)
    with open(icon, 'r', encoding='utf-8') as f:
        assert '#123456' in f.read()


def test_manifest_layout_controls_structure(tmp_path):
    """皮肤包的 layout.json 决定结构，不是只换颜色。"""
    layout = json.loads(json.dumps(_DEFAULT_LAYOUT))
    layout['sidebar'] = {
        'mode': 'tabs', 'side': 'left', 'tabs': ['playlist'],
        'default_tab': 'playlist', 'width': 260, 'min_width': 200,
        'max_width': 400, 'collapsible': True,
    }
    layout['control'] = {'style': 'embedded_combined', 'density': 'compact',
                         'height': 64}
    layout['window'] = {'chrome': 'native', 'titlebar': 'native',
                        'menu': 'classic', 'statusbar': 'native'}
    layout['epg_form'] = 'timeline'
    layout['panels'] = {'default_open': ['playlist'], 'default_closed': ['epg']}
    package = load_skin(_write_skin(str(tmp_path), 'lefty', layout=layout))
    spec = skin_registry.spec_from_skin(package)
    assert spec.sidebar_mode == 'tabs'
    assert spec.sidebar_side == 'left'
    assert spec.sidebar_tabs == ('playlist',)
    assert spec.sidebar_width == 260
    assert spec.control_style == 'embedded_combined'
    assert spec.control_height == 64
    assert spec.epg_form == 'timeline'
    assert spec.window_chrome == 'native'
    assert spec.titlebar == 'native'
    assert spec.panels_default_closed == ('epg',)
    assert spec.skin_id == 'lefty'


def test_broken_packaged_skin_falls_back_to_classic(tmp_path, monkeypatch):
    root = tmp_path / 'skins'
    (root / 'potplayer').mkdir(parents=True)
    (root / 'potplayer' / 'skin.json').write_text('{oops', encoding='utf-8')
    monkeypatch.setenv('GUANGYU_SKINS_DIR', str(root))
    skin_registry.reset_skin_cache()
    assert get_skin('potplayer') is None
    # 目录存在但包非法：不能拿内置规格凑合，必须回退 classic
    assert get_layout_spec('potplayer').id == LAYOUT_CLASSIC
    assert get_layout_spec('classic').id == LAYOUT_CLASSIC


def test_skin_menu_colors_are_readable(tmp_path, monkeypatch):
    root = tmp_path / 'skins'
    root.mkdir()
    _write_skin(str(root), 'neon')
    monkeypatch.setenv('GUANGYU_SKINS_DIR', str(root))
    skin_registry.reset_skin_cache()
    package = get_skin('neon')
    contrast = menu_contrast(package, {
        'window': '#101010', 'player_panel': '#1b1b1b',
        'player_panel_text': '#eeeeee', 'player_panel_secondary': '#c9c9c9',
    })
    assert contrast['text_ratio'] >= 4.5
    assert contrast['muted_ratio'] >= 4.5
    assert contrast['selected_ratio'] >= 4.5
    assert contrast['menu_text'] != contrast['menu_bg']
