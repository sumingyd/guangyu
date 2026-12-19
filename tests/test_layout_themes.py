"""布局级主题规格与持久化（纯逻辑，不依赖 Qt）。

锁定三件事：
1. 新主题必须在「结构」上明显不同，而不是只换颜色；
2. 每个主题都要有明确的节目单形态，PotPlayer 默认落在右侧节目单页签；
3. 侧栏宽度/折叠状态按主题分别持久化，并能安全收敛到规格区间。
"""

import pytest

from ui.layout_themes import (
    CONTROL_COMPACT, DEFAULT_LAYOUT_THEME, EPG_FORM_DOCK, EPG_FORM_MAIN_TIMELINE,
    EPG_FORM_OVERLAY, EPG_FORM_TAB, EPG_FORM_TIMELINE, LAYOUT_CLASSIC, LAYOUT_KODI,
    LAYOUT_MEDIACENTER, LAYOUT_MINIMAL, LAYOUT_POTPLAYER, LAYOUT_TIVIMATE,
    LAYOUT_WINAMP, SIDEBAR_FLOATING, SIDEBAR_TABS, available_layout_themes,
    get_layout_spec,
)


def _signature(spec):
    """把结构性差异压缩成元组，用于断言主题之间不是换色。"""
    return (
        spec.sidebar_mode, spec.sidebar_side, tuple(spec.sidebar_tabs),
        spec.epg_form, spec.control_density, spec.nav_rail,
        spec.top_nav, spec.card_band, spec.info_bar, spec.spectrum,
    )


def test_theme_registry_has_all_required_themes():
    ids = [spec.id for spec in available_layout_themes()]
    assert ids == [LAYOUT_CLASSIC, LAYOUT_POTPLAYER, LAYOUT_MEDIACENTER,
                   LAYOUT_MINIMAL, LAYOUT_TIVIMATE, LAYOUT_KODI, LAYOUT_WINAMP]
    for theme_id in ids:
        assert get_layout_spec(theme_id).id == theme_id


def test_unknown_theme_falls_back_to_classic():
    assert get_layout_spec('not-a-theme').id == DEFAULT_LAYOUT_THEME


def test_new_themes_are_structurally_distinct():
    signatures = {spec.id: _signature(spec) for spec in available_layout_themes()}
    # 所有主题彼此不同，尤其新增的三套不能只是换色
    assert len({signatures[k] for k in signatures}) == len(signatures)


def test_potplayer_sidebar_contract():
    spec = get_layout_spec(LAYOUT_POTPLAYER)
    assert spec.sidebar_mode == SIDEBAR_TABS
    assert spec.sidebar_side == 'right'
    assert set(spec.sidebar_tabs) == {'playlist', 'epg'}
    # 默认落在「节目单」页签，而不是频道列表
    assert spec.sidebar_default_tab == 'epg'
    assert spec.epg_form == EPG_FORM_TAB
    assert spec.sidebar_collapsible is True
    assert spec.control_density == CONTROL_COMPACT
    # PotPlayer 主题自带深色中性配色（只在主动切换时套用一次）
    assert spec.preferred_color_mode == 'dark'


def test_mediacenter_uses_timeline_epg_and_nav_rail():
    spec = get_layout_spec(LAYOUT_MEDIACENTER)
    assert spec.nav_rail is True
    assert spec.epg_form == EPG_FORM_TIMELINE
    assert 'playlist' in spec.sidebar_tabs


def test_minimal_uses_overlay_epg_and_floating_panels():
    spec = get_layout_spec(LAYOUT_MINIMAL)
    assert spec.epg_form == EPG_FORM_OVERLAY
    assert spec.sidebar_mode in (SIDEBAR_FLOATING, SIDEBAR_TABS)
    assert 'playlist' in spec.sidebar_tabs


def test_every_theme_declares_epg_form():
    forms = {spec.epg_form for spec in available_layout_themes()}
    assert EPG_FORM_DOCK in forms
    assert EPG_FORM_TAB in forms
    assert EPG_FORM_TIMELINE in forms
    assert EPG_FORM_OVERLAY in forms
    assert EPG_FORM_MAIN_TIMELINE in forms


def test_tivimate_contract():
    spec = get_layout_spec(LAYOUT_TIVIMATE)
    assert spec.sidebar_mode == SIDEBAR_TABS
    assert spec.sidebar_side == 'left'
    assert spec.sidebar_tabs == ('playlist',)
    assert spec.sidebar_collapsible is True
    assert spec.epg_form == EPG_FORM_MAIN_TIMELINE
    # 视频只占上方一小块，其余留给多频道节目单
    assert 0.25 <= spec.video_ratio <= 0.6


def test_kodi_contract():
    spec = get_layout_spec(LAYOUT_KODI)
    assert spec.top_nav is True
    assert spec.card_band is True
    assert spec.info_bar is True
    assert spec.epg_form == EPG_FORM_TIMELINE
    assert spec.control_density == CONTROL_COMPACT


def test_winamp_contract():
    spec = get_layout_spec(LAYOUT_WINAMP)
    assert spec.spectrum is True
    assert spec.compact_window == (980, 620)
    assert spec.sidebar_mode == SIDEBAR_FLOATING
    assert spec.epg_form == EPG_FORM_OVERLAY
    assert spec.accent


@pytest.mark.parametrize('theme_id', [LAYOUT_POTPLAYER, LAYOUT_MEDIACENTER, LAYOUT_MINIMAL,
                                      LAYOUT_TIVIMATE, LAYOUT_KODI, LAYOUT_WINAMP])
def test_width_is_clamped_to_spec(theme_id):
    spec = get_layout_spec(theme_id)
    assert spec.clamp_width(10) == spec.sidebar_min_width
    assert spec.clamp_width(99999) == spec.sidebar_max_width
    assert spec.clamp_width(None) == spec.sidebar_width
    assert spec.clamp_width('abc') == spec.sidebar_width


class _FakeFacade:
    """最小配置门面：只实现 WindowLayoutStore 用到的读写接口。"""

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


def test_layout_state_roundtrip_per_theme():
    from core.stores.window_layout_store import WindowLayoutStore

    store = WindowLayoutStore(_FakeFacade())
    assert store.load_layout_theme() == DEFAULT_LAYOUT_THEME
    store.save_layout_theme(LAYOUT_POTPLAYER)
    assert store.load_layout_theme() == LAYOUT_POTPLAYER

    store.save_layout_panel_state(LAYOUT_POTPLAYER, 420, True)
    store.save_layout_panel_state(LAYOUT_MEDIACENTER, 300, False)
    assert store.load_layout_panel_state(LAYOUT_POTPLAYER) == (420, True)
    assert store.load_layout_panel_state(LAYOUT_MEDIACENTER) == (300, False)
    # 未保存过的主题返回空值，由规格给默认宽度
    assert store.load_layout_panel_state(LAYOUT_MINIMAL) == (None, None)
