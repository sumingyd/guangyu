"""布局级主题规格与持久化（纯逻辑，不依赖 Qt）。

本轮验收的是「窗口级皮肤」：每套主题至少要在窗口边框、标题栏、菜单、
状态栏、控制条、面板默认形态这六项里，有四到六项与经典布局不同；
只搬面板位置不算换皮肤。这里锁定规格契约，真实控件行为由
tests/test_layout_theme_smoke.py 的 offscreen 冒烟覆盖。
"""

import pytest

from ui.layout_themes import (
    CONTROL_COMPACT, DEFAULT_LAYOUT_THEME, EPG_FORM_DOCK, EPG_FORM_MAIN_TIMELINE,
    EPG_FORM_OVERLAY, EPG_FORM_TAB, EPG_FORM_TIMELINE, LAYOUT_CLASSIC, LAYOUT_KODI,
    LAYOUT_MEDIACENTER, LAYOUT_MINIMAL, LAYOUT_POTPLAYER, LAYOUT_TIVIMATE,
    LAYOUT_WINAMP, SIDEBAR_FLOATING, SIDEBAR_OVERLAY, SIDEBAR_TABS,
    available_layout_themes,
    clamp_epg_width, epg_width_limits, get_layout_spec,
    is_layout_theme_selectable, selectable_layout_themes,
)

VALID_CHROME = ('native', 'frameless')
VALID_TITLEBARS = ('native', 'custom', 'custom_autohide')
VALID_MENUS = ('classic', 'hamburger', 'topnav', 'hidden')
VALID_STATUSBARS = ('native', 'custom', 'hidden')
VALID_CONTROLS = ('floating', 'embedded', 'embedded_potplayer',
                  'embedded_combined', 'embedded_bevel',
                  'overlay', 'overlay_autohide')


def _skin_signature(spec):
    """六项窗口级皮肤特征；用于断言主题不是只挪面板。"""
    return (
        spec.window_chrome,
        spec.titlebar,
        spec.menu_style,
        spec.statusbar_style,
        spec.control_style,
        (
            spec.sidebar_mode,
            spec.epg_form,
            tuple(spec.panels_default_open),
            tuple(spec.panels_default_closed),
        ),
    )


def test_theme_registry_has_all_required_themes():
    ids = [spec.id for spec in available_layout_themes()]
    assert ids == [LAYOUT_CLASSIC, LAYOUT_POTPLAYER, LAYOUT_MEDIACENTER,
                   LAYOUT_MINIMAL, LAYOUT_TIVIMATE, LAYOUT_KODI, LAYOUT_WINAMP]
    for theme_id in ids:
        assert get_layout_spec(theme_id).id == theme_id


def test_unknown_theme_falls_back_to_classic():
    assert get_layout_spec('not-a-theme').id == DEFAULT_LAYOUT_THEME


def test_classic_and_potplayer_are_selectable_others_are_parked():
    # 本轮只开放 classic 与完整重做的 potplayer，其余皮肤代码保留但不下发
    assert [spec.id for spec in selectable_layout_themes()] == [
        LAYOUT_CLASSIC, LAYOUT_POTPLAYER]
    assert is_layout_theme_selectable(LAYOUT_CLASSIC)
    assert is_layout_theme_selectable(LAYOUT_POTPLAYER)
    for spec in available_layout_themes():
        if spec.id not in (LAYOUT_CLASSIC, LAYOUT_POTPLAYER):
            assert not is_layout_theme_selectable(spec.id), spec.id
            # 规格仍在，后续插件化重做后可逐个放回
            assert get_layout_spec(spec.id).id == spec.id


def test_every_spec_uses_valid_window_skin_values():
    for spec in available_layout_themes():
        assert spec.window_chrome in VALID_CHROME, spec.id
        assert spec.titlebar in VALID_TITLEBARS, spec.id
        assert spec.menu_style in VALID_MENUS, spec.id
        assert spec.statusbar_style in VALID_STATUSBARS, spec.id
        assert spec.control_style in VALID_CONTROLS, spec.id
        # 无边框主题必须有自绘标题栏；原生主题不应再自绘标题栏
        if spec.window_chrome == 'frameless':
            assert spec.titlebar != 'native', spec.id
        else:
            assert spec.titlebar == 'native', spec.id


def test_every_theme_differs_from_classic_in_at_least_four_skin_items():
    classic = _skin_signature(get_layout_spec(LAYOUT_CLASSIC))
    for spec in available_layout_themes():
        if spec.id == LAYOUT_CLASSIC:
            continue
        signature = _skin_signature(spec)
        diff = sum(1 for lhs, rhs in zip(signature, classic) if lhs != rhs)
        assert diff >= 4, f"{spec.id} 与经典布局只有 {diff} 项窗口级差异: {signature}"


def test_classic_keeps_native_window_as_fallback():
    spec = get_layout_spec(LAYOUT_CLASSIC)
    assert spec.window_chrome == 'native'
    assert spec.titlebar == 'native'
    assert spec.menu_style == 'classic'
    assert spec.statusbar_style == 'native'
    assert spec.control_style == 'floating'
    # 经典回退形态：三块悬浮面板默认都打开
    assert set(spec.panels_default_open) == {'playlist', 'epg', 'floating'}
    assert spec.panels_default_closed == ()


def test_only_classic_uses_the_old_floating_control_bar():
    # 每套主题只有一条控制条；旧悬浮底栏只在 classic 保留
    for spec in available_layout_themes():
        if spec.id == LAYOUT_CLASSIC:
            continue
        assert spec.control_style != 'floating', spec.id


def test_potplayer_window_skin_contract():
    spec = get_layout_spec(LAYOUT_POTPLAYER)
    # 无边框 + 自绘标题栏 + 汉堡菜单 + 隐藏原生状态栏
    assert spec.window_chrome == 'frameless'
    assert spec.titlebar == 'custom'
    assert spec.menu_style == 'hamburger'
    assert spec.statusbar_style == 'hidden'
    # 真正的 PotPlayer 形态：覆盖式侧栏承载播放列表与节目单，默认展开、可折叠
    assert spec.control_style == 'embedded_potplayer'
    assert spec.sidebar_mode == SIDEBAR_OVERLAY
    assert spec.uses_overlay_sidebar is True
    assert spec.sidebar_side == 'right'
    assert spec.sidebar_tabs == ('playlist', 'epg')
    assert spec.sidebar_default_tab == 'playlist'
    assert spec.epg_form == EPG_FORM_TAB
    assert spec.sidebar_collapsible is True
    assert spec.sidebar_width == 320
    # 默认约 320px，不能占半屏
    assert spec.sidebar_max_width <= 560
    assert spec.sidebar_min_width <= spec.sidebar_width <= spec.sidebar_max_width
    assert set(spec.panels_default_open) == {'playlist', 'epg'}
    assert spec.panels_default_closed == ()
    # 皮肤声明的是视频区尺寸，整窗尺寸由引擎补标题栏+底栏
    assert spec.video_size == (1280, 720)
    assert spec.compact_window == ()
    assert spec.accent
    assert spec.preferred_color_mode == 'dark'


def test_mediacenter_window_skin_contract():
    spec = get_layout_spec(LAYOUT_MEDIACENTER)
    assert spec.window_chrome == 'frameless'
    assert spec.control_style == 'overlay'
    assert spec.menu_style == 'topnav'
    assert spec.top_nav is True
    assert spec.card_band is True
    assert spec.info_bar is True
    # 去掉左右双栏：不再用左侧图标导航窄轨，频道列表默认收起
    assert spec.nav_rail is False
    assert spec.sidebar_mode == SIDEBAR_FLOATING
    assert 'playlist' in spec.panels_default_closed


def test_minimal_is_frameless_with_autohide_chrome():
    spec = get_layout_spec(LAYOUT_MINIMAL)
    assert spec.window_chrome == 'frameless'
    assert spec.titlebar == 'custom_autohide'
    assert spec.menu_style == 'hidden'
    assert spec.statusbar_style == 'hidden'
    assert spec.control_style == 'overlay_autohide'
    assert set(spec.panels_default_closed) == {'playlist', 'epg'}


def test_tivimate_window_skin_and_main_timeline():
    spec = get_layout_spec(LAYOUT_TIVIMATE)
    assert spec.window_chrome == 'frameless'
    assert spec.titlebar == 'custom'
    assert spec.control_style == 'overlay'
    assert spec.sidebar_mode == SIDEBAR_TABS
    assert spec.sidebar_side == 'left'
    assert spec.sidebar_tabs == ('playlist',)
    assert spec.epg_form == EPG_FORM_MAIN_TIMELINE
    # 视频缩成角落小预览，节目单占主画布
    assert 0.2 <= spec.video_ratio <= 0.45
    # 默认同时打开频道列表与节目单主画布
    assert set(spec.panels_default_open) == {'playlist', 'epg'}


def test_kodi_has_single_combined_bottom_bar():
    spec = get_layout_spec(LAYOUT_KODI)
    assert spec.window_chrome == 'frameless'
    assert spec.titlebar == 'custom'
    assert spec.menu_style == 'topnav'
    assert spec.statusbar_style == 'hidden'
    # 信息 + 控制合一的一条底栏；不再额外显示 info_bar，避免双底栏
    assert spec.control_style == 'embedded_combined'
    assert spec.info_bar is False
    assert spec.top_nav is True
    assert spec.card_band is True
    assert 'playlist' in spec.panels_default_closed


def test_winamp_is_classic_dual_window():
    spec = get_layout_spec(LAYOUT_WINAMP)
    assert spec.window_chrome == 'frameless'
    assert spec.titlebar == 'custom'
    assert spec.menu_style == 'hamburger'
    # Winamp 用自绘 LED 状态栏，而不是原生状态栏
    assert spec.statusbar_style == 'custom'
    assert spec.control_style == 'embedded_bevel'
    assert spec.spectrum is True
    assert spec.compact_window == (980, 620)
    # 独立播放列表窗保留，只有节目单默认收起
    assert spec.sidebar_mode == SIDEBAR_FLOATING
    assert spec.panels_default_closed == ('epg',)
    assert spec.accent


def test_every_theme_declares_epg_form():
    valid = {EPG_FORM_DOCK, EPG_FORM_TAB, EPG_FORM_TIMELINE, EPG_FORM_OVERLAY,
             EPG_FORM_MAIN_TIMELINE}
    forms = {spec.epg_form for spec in available_layout_themes()}
    assert forms <= valid
    # 主流形态全部有主题覆盖：悬浮面板、侧栏页签、底部时间轴、覆盖卡片、主区多频道时间轴
    assert EPG_FORM_DOCK in forms
    assert EPG_FORM_TAB in forms
    assert EPG_FORM_TIMELINE in forms
    assert EPG_FORM_OVERLAY in forms
    assert EPG_FORM_MAIN_TIMELINE in forms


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


def test_epg_width_limits_and_clamp():
    # 1024 窗口：上限按 42% 收敛到 430，默认 340
    lo, hi, default = epg_width_limits(1024)
    assert (lo, hi, default) == (320, 430, 340)
    assert clamp_epg_width(900, 1024) == hi
    assert clamp_epg_width(100, 1024) == lo
    assert clamp_epg_width(400, 1024) == 400
    assert clamp_epg_width('bad', 1024) == default
    # 大窗口仍不超过 560
    assert epg_width_limits(3840)[1] == 560
    assert clamp_epg_width(900, 3840) == 560


def test_layout_store_epg_width_is_per_theme():
    from core.stores.window_layout_store import WindowLayoutStore

    store = WindowLayoutStore(_FakeFacade())
    assert store.load_layout_epg_width('classic') is None
    store.save_layout_epg_width('classic', 360)
    store.save_layout_epg_width('minimal', 900)
    assert store.load_layout_epg_width('classic') == 360
    assert store.load_layout_epg_width('minimal') == 900
    # 不存在的主题不读写
    store.save_layout_epg_width('not-a-theme', 400)
    assert store.load_layout_epg_width('not-a-theme') is None


def test_native_chrome_override_roundtrip():
    from core.stores.window_layout_store import WindowLayoutStore

    store = WindowLayoutStore(_FakeFacade())
    assert store.load_chrome_override() is False
    store.save_chrome_override(True)
    assert store.load_chrome_override() is True
    store.save_chrome_override(False)
    assert store.load_chrome_override() is False
