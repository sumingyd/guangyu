"""布局级主题的规格表（纯数据，不依赖 Qt）。

颜色模式 × 视觉风格只决定「长什么样」，这里决定「怎么排」：
侧栏在哪一侧、承载哪些页签、节目单用什么形态、控制条多紧凑、有没有导航栏。
引擎（ui/layout_engine.py）按本表切换结构，播放逻辑不参与。

新增主题有两条路径：
* 内置规格：在 LAYOUT_THEMES 里补一条（无需 Qt / 资源目录）；
* 皮肤包：在 ``skins/<id>/`` 放 skin.json + layout.json + QSS + 资源，
  ui/skin_registry.py 扫描后会生成同样的 LayoutThemeSpec，并在菜单/设置里出现。
"""

from dataclasses import dataclass

# 主题 id
LAYOUT_CLASSIC = 'classic'
LAYOUT_POTPLAYER = 'potplayer'
LAYOUT_MEDIACENTER = 'mediacenter'
LAYOUT_MINIMAL = 'minimal'
LAYOUT_TIVIMATE = 'tivimate'
LAYOUT_KODI = 'kodi'
LAYOUT_WINAMP = 'winamp'

# 侧栏形态
SIDEBAR_NONE = 'none'          # 沿用三块悬浮面板
SIDEBAR_TABS = 'tabs'          # 窗口内右侧/左侧固定侧栏，页签承载面板
SIDEBAR_OVERLAY = 'overlay'    # 覆盖在视频右侧上方，不参与主布局
SIDEBAR_FLOATING = 'floating'  # 面板保持悬浮，由引擎重新定位

# 节目单形态
EPG_FORM_DOCK = 'dock'        # 悬浮/停靠面板（原形态）
EPG_FORM_TAB = 'tab'          # 侧栏页签
EPG_FORM_TIMELINE = 'timeline'  # 视频区底部时间轴覆盖层
EPG_FORM_OVERLAY = 'overlay'   # 视频区中部覆盖卡片
EPG_FORM_MAIN_TIMELINE = 'main_timeline'  # 主区多频道时间轴（视频缩到上方）

# 控制条密度
CONTROL_FULL = 'full'
CONTROL_COMPACT = 'compact'


@dataclass(frozen=True)
class LayoutThemeSpec:
    id: str
    name_key: str
    name_default: str
    description_key: str
    description_default: str
    reference: str
    sidebar_mode: str = SIDEBAR_NONE
    sidebar_side: str = 'right'
    sidebar_tabs: tuple = ()
    sidebar_default_tab: str = ''
    sidebar_width: int = 320
    sidebar_min_width: int = 220
    sidebar_max_width: int = 560
    sidebar_collapsible: bool = False
    sidebar_collapsed: bool = False
    # 收起时保留的窄条宽度；34 = 保留展开按钮窄条，0 = 收起后整条侧栏隐藏
    sidebar_collapsed_width: int = 34
    epg_form: str = EPG_FORM_DOCK
    control_density: str = CONTROL_FULL
    nav_rail: bool = False
    compact_control_max_ratio: float = 0.7
    # 十尺界面 / TiviMate / Winamp 的结构开关
    top_nav: bool = False
    card_band: bool = False
    info_bar: bool = False
    spectrum: bool = False
    video_ratio: float = 0.45
    compact_window: tuple = ()
    # 视频区（画面）宽高：声明后窗口默认尺寸 = 视频区 + 标题栏 + 底栏，调底栏高度会自动跟上
    video_size: tuple = ()
    # 仅用于主题自带控件的强调色（不改全局调色板）
    accent: str = ''
    # 窗口级皮肤：边框/标题栏/菜单/状态栏/控制条形态
    window_chrome: str = 'native'      # native / frameless
    titlebar: str = 'native'           # native / custom / custom_autohide
    menu_style: str = 'classic'        # classic / hamburger / topnav / hidden
    statusbar_style: str = 'native'    # native / custom / hidden
    control_style: str = 'floating'    # floating / embedded / embedded_potplayer / embedded_combined / embedded_bevel / overlay / overlay_autohide
    panels_default_closed: tuple = ()
    panels_default_open: tuple = ()
    # 显式选择该布局主题时建议的配色（空表示沿用用户当前配色）。
    # 只在用户主动切换布局时套用一次，重启恢复布局不会覆盖用户后来改的配色。
    preferred_color_mode: str = ''
    # 来自皮肤包时记录包 id；内置经典回退为空串
    skin_id: str = ''
    # 皮肤包显式声明的控制条/标题栏高度（0 表示按 control_style 取默认值）
    control_height: int = 0
    # 底栏排布/间距/进度条形态（皮肤包可覆盖，classic 用默认值）
    # None = 皮肤没声明，保持控制行原间距；声明 0 表示按钮格紧贴
    control_spacing: int = None
    control_margins: tuple = ()
    control_progress: str = 'inline'
    control_seek_height: int = 3
    control_volume_width: int = 0
    control_icon_color: str = ''
    control_panel_icon_color: str = ''
    control_panel_side: str = 'left'
    titlebar_height: int = 0
    # 皮肤驱动的底栏图标/按钮尺寸与全屏自动隐藏（窗口模式不受影响）
    control_icon_size: int = 0
    control_button_size: tuple = ()
    control_fullscreen_autohide: bool = False
    control_autohide_ms: int = 3000
    control_order: tuple = ()
    # 频道列表行高/台标尺寸/频道号开关（0/空表示沿用内置默认）
    list_row_height: int = 0
    list_detail_row_height: int = 0
    list_logo_size: tuple = ()
    list_detail_logo_size: tuple = ()
    list_show_number: bool = False
    # 节目单状态徽标颜色（空表示沿用全局配色）
    epg_colors: tuple = ()

    @property
    def uses_sidebar(self) -> bool:
        return self.sidebar_mode in (SIDEBAR_TABS, SIDEBAR_OVERLAY)

    @property
    def uses_overlay_sidebar(self) -> bool:
        """覆盖式侧栏：只盖在视频上，不占主布局、不改变视频几何。"""
        return self.sidebar_mode == SIDEBAR_OVERLAY

    def clamp_width(self, width) -> int:
        """侧栏宽度收敛到规格区间；非法值回落到默认宽度。"""
        try:
            width = int(width)
        except (TypeError, ValueError):
            width = self.sidebar_width
        return max(self.sidebar_min_width,
                   min(self.sidebar_max_width, width))


LAYOUT_THEMES = {
    LAYOUT_CLASSIC: LayoutThemeSpec(
        id=LAYOUT_CLASSIC,
        name_key='layout_theme_classic',
        name_default='经典悬浮',
        description_key='layout_theme_classic_desc',
        description_default='沿用三块可自由拖动的悬浮面板，节目单在左侧。',
        reference='重构前的既有布局',
        window_chrome='native',
        titlebar='native',
        menu_style='classic',
        statusbar_style='native',
        control_style='floating',
        # 经典布局是回退形态：切回来时恢复三块悬浮面板
        panels_default_open=('playlist', 'epg', 'floating'),
    ),
    LAYOUT_POTPLAYER: LayoutThemeSpec(
        id=LAYOUT_POTPLAYER,
        name_key='layout_theme_potplayer',
        name_default='PotPlayer 侧栏',
        description_key='layout_theme_potplayer_desc',
        description_default='左侧视频、右侧覆盖式页签侧栏，宽度可拖动、可折叠；紧凑底栏。',
        reference='PotPlayer',
        sidebar_mode=SIDEBAR_OVERLAY,
        sidebar_side='right',
        sidebar_tabs=('playlist', 'epg'),
        sidebar_default_tab='playlist',
        sidebar_width=320,
        sidebar_min_width=240,
        sidebar_max_width=560,
        sidebar_collapsible=True,
        epg_form=EPG_FORM_TAB,
        control_density=CONTROL_COMPACT,
        compact_window=(1280, 720),
        accent='#ff8a2b',
        preferred_color_mode='dark',
        window_chrome='frameless',
        titlebar='custom',
        menu_style='hamburger',
        statusbar_style='hidden',
        control_style='embedded_potplayer',
        panels_default_open=('playlist', 'epg'),
        panels_default_closed=(),
    ),
    LAYOUT_MEDIACENTER: LayoutThemeSpec(
        id=LAYOUT_MEDIACENTER,
        name_key='layout_theme_mediacenter',
        name_default='媒体中心',
        description_key='layout_theme_mediacenter_desc',
        description_default='左侧图标导航栏 + 右侧频道侧栏，节目单是视频区底部时间轴。',
        reference='Jellyfin / Plex',
        sidebar_mode=SIDEBAR_FLOATING,
        sidebar_side='right',
        sidebar_tabs=('playlist',),
        sidebar_default_tab='playlist',
        sidebar_width=320,
        sidebar_min_width=240,
        sidebar_max_width=520,
        sidebar_collapsible=False,
        epg_form=EPG_FORM_TIMELINE,
        control_density=CONTROL_COMPACT,
        nav_rail=False,
        compact_control_max_ratio=0.78,
        top_nav=True,
        card_band=True,
        info_bar=True,
        window_chrome='frameless',
        titlebar='custom',
        menu_style='topnav',
        statusbar_style='hidden',
        control_style='overlay',
        panels_default_closed=('playlist',),
    ),
    LAYOUT_MINIMAL: LayoutThemeSpec(
        id=LAYOUT_MINIMAL,
        name_key='layout_theme_minimal',
        name_default='极简浮动',
        description_key='layout_theme_minimal_desc',
        description_default='视频铺满，悬浮控制条 + 右侧抽屉式频道列表，节目单是居中覆盖卡片。',
        reference='IINA / macOS 播放器',
        sidebar_mode=SIDEBAR_FLOATING,
        sidebar_side='right',
        sidebar_tabs=('playlist',),
        sidebar_default_tab='playlist',
        sidebar_width=300,
        sidebar_min_width=220,
        sidebar_max_width=480,
        epg_form=EPG_FORM_OVERLAY,
        control_density=CONTROL_COMPACT,
        compact_control_max_ratio=0.62,
        window_chrome='frameless',
        titlebar='custom_autohide',
        menu_style='hidden',
        statusbar_style='hidden',
        control_style='overlay_autohide',
        panels_default_closed=('playlist', 'epg'),
    ),
    LAYOUT_TIVIMATE: LayoutThemeSpec(
        id=LAYOUT_TIVIMATE,
        name_key='layout_theme_tivimate',
        name_default='TiviMate 节目单',
        description_key='layout_theme_tivimate_desc',
        description_default='左侧频道列表，右侧上方小窗视频、下方多频道节目单时间轴。',
        reference='TiviMate（IPTV 专用）',
        sidebar_mode=SIDEBAR_TABS,
        sidebar_side='left',
        sidebar_tabs=('playlist',),
        sidebar_default_tab='playlist',
        sidebar_width=300,
        sidebar_min_width=230,
        sidebar_max_width=460,
        sidebar_collapsible=True,
        epg_form=EPG_FORM_MAIN_TIMELINE,
        control_density=CONTROL_COMPACT,
        compact_control_max_ratio=0.58,
        video_ratio=0.42,
        preferred_color_mode='dark',
        window_chrome='frameless',
        titlebar='custom',
        menu_style='hamburger',
        statusbar_style='hidden',
        control_style='overlay',
        # 节目单主画布：左频道列表 + 右时间轴默认同时展示
        panels_default_open=('playlist', 'epg'),
    ),
    LAYOUT_KODI: LayoutThemeSpec(
        id=LAYOUT_KODI,
        name_key='layout_theme_kodi',
        name_default='Kodi 十尺',
        description_key='layout_theme_kodi_desc',
        description_default='顶部横向导航、大卡片内容带、底部信息条，大字号强焦点态。',
        reference='Kodi（十尺界面）',
        sidebar_mode=SIDEBAR_FLOATING,
        sidebar_side='right',
        sidebar_tabs=('playlist',),
        sidebar_default_tab='playlist',
        sidebar_width=320,
        sidebar_min_width=240,
        sidebar_max_width=520,
        epg_form=EPG_FORM_TIMELINE,
        control_density=CONTROL_COMPACT,
        compact_control_max_ratio=0.72,
        top_nav=True,
        card_band=True,
        info_bar=False,
        preferred_color_mode='dark',
        window_chrome='frameless',
        titlebar='custom',
        menu_style='topnav',
        statusbar_style='hidden',
        control_style='embedded_combined',
        panels_default_closed=('playlist',),
    ),
    LAYOUT_WINAMP: LayoutThemeSpec(
        id=LAYOUT_WINAMP,
        name_key='layout_theme_winamp',
        name_default='Winamp 紧凑',
        description_key='layout_theme_winamp_desc',
        description_default='小窗形态：视频 + 独立播放列表面板、窄底栏与频谱占位。',
        reference='Winamp（经典紧凑播放器）',
        sidebar_mode=SIDEBAR_FLOATING,
        sidebar_side='right',
        sidebar_tabs=('playlist',),
        sidebar_default_tab='playlist',
        sidebar_width=260,
        sidebar_min_width=200,
        sidebar_max_width=360,
        sidebar_collapsible=False,
        epg_form=EPG_FORM_OVERLAY,
        control_density=CONTROL_COMPACT,
        compact_control_max_ratio=0.55,
        spectrum=True,
        compact_window=(980, 620),
        accent='#39ff6a',
        preferred_color_mode='dark',
        window_chrome='frameless',
        titlebar='custom',
        menu_style='hamburger',
        statusbar_style='custom',
        control_style='embedded_bevel',
        panels_default_closed=('epg',),
    ),
}

DEFAULT_LAYOUT_THEME = LAYOUT_CLASSIC

# 当前允许用户在菜单/设置里选择的内置主题：
# classic 作为原生回退形态，potplayer 是完整重做后的侧栏形态。
# 皮肤包（skins/<id>/）会在 selectable_layout_themes() 里追加。
SELECTABLE_LAYOUT_THEMES = (LAYOUT_CLASSIC, LAYOUT_POTPLAYER)


def get_layout_spec(theme_id: str) -> LayoutThemeSpec:
    """按 id 取规格：优先皮肤包，其次内置规格，未知 id 回落经典布局。

    皮肤目录里存在同名包但校验失败时严格回退 classic，避免出现“只换了一
    半皮肤”的界面；完全未知的 id 同样回退 classic，保证配置残留不阻断启动。
    """
    theme_id = theme_id or ''
    try:
        from ui.skin_registry import get_skin_spec, has_skin_dir
        skin_spec = get_skin_spec(theme_id)
        if skin_spec is not None:
            return skin_spec
        if has_skin_dir(theme_id):
            # 皮肤包存在但校验失败：严格回退 classic，而不是拿内置规格
            # 拼出一个“只有一半皮肤”的界面。扫描阶段已记录具体错误。
            return LAYOUT_THEMES[DEFAULT_LAYOUT_THEME]
    except Exception:
        # 皮肤注册表异常不能影响内置主题可用性
        pass
    return LAYOUT_THEMES.get(theme_id, LAYOUT_THEMES[DEFAULT_LAYOUT_THEME])


def available_layout_themes():
    """按固定顺序返回全部内置规格（含暂时下架的皮肤，供代码/测试使用）。"""
    order = (LAYOUT_CLASSIC, LAYOUT_POTPLAYER, LAYOUT_MEDIACENTER, LAYOUT_MINIMAL,
             LAYOUT_TIVIMATE, LAYOUT_KODI, LAYOUT_WINAMP)
    return [LAYOUT_THEMES[key] for key in order]


def selectable_layout_themes():
    """菜单与设置下拉实际展示的主题：内置可选主题 + 已加载皮肤包。"""
    specs = []
    seen = set()
    for key in SELECTABLE_LAYOUT_THEMES:
        spec = get_layout_spec(key)
        if spec.id in seen:
            continue
        specs.append(spec)
        seen.add(spec.id)
    try:
        from ui.skin_registry import selectable_skin_specs
        for spec in selectable_skin_specs():
            if spec.id in seen:
                continue
            specs.append(spec)
            seen.add(spec.id)
    except Exception:
        # 皮肤扫描失败时至少保留内置主题
        pass
    return specs


def is_layout_theme_selectable(theme_id) -> bool:
    if theme_id in SELECTABLE_LAYOUT_THEMES:
        return True
    try:
        from ui.skin_registry import get_skin
        return get_skin(theme_id) is not None
    except Exception:
        return False


# 经典悬浮/停靠布局的节目单宽度约束。
# 固定像素上下限 + 窗口占比上限双保险，避免历史配置或内容 sizeHint
# 把节目单撑成半屏，视频区被挤没。
EPG_WIDTH_MIN = 320
EPG_WIDTH_MAX = 560
EPG_WIDTH_DEFAULT = 340


def epg_width_limits(window_width):
    """返回 (min, max, default)，随窗口宽度收敛到 28%–42% 区间。"""
    try:
        width = int(window_width)
    except (TypeError, ValueError):
        width = 0
    max_w = EPG_WIDTH_MAX
    if width > 0:
        max_w = min(EPG_WIDTH_MAX, max(EPG_WIDTH_MIN, int(width * 0.42)))
    min_w = min(EPG_WIDTH_MIN, max_w)
    default = min(max(EPG_WIDTH_DEFAULT, min_w), max_w)
    return min_w, max_w, default


def clamp_epg_width(width, window_width):
    """把宽度收进合法区间；非数字/非正值返回默认值。"""
    min_w, max_w, default = epg_width_limits(window_width)
    try:
        value = int(width)
    except (TypeError, ValueError):
        return default
    if value <= 0:
        return default
    return min(max(value, min_w), max_w)
