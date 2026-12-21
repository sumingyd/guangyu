"""皮肤包注册表：扫描 ``skins/``，校验清单，生成布局规格与控件样式。

皮肤包就是一个目录（``skins/<id>/``），结构：

* ``skin.json``：清单，声明 id/名称/强调色/配色模式，以及 layout、styles、icons；
* ``layout.json``：结构声明（侧栏、节目单形态、控制条、窗口外壳、面板默认值）；
* ``styles/*.qss``：各区域样式模板，支持 ``{{token}}`` 占位符；
* ``assets/``：图标等资源，SVG 里的 ``{{icon_color}}`` 会按当前文字色替换。

约束：
* 本模块不依赖 Qt，启动早期（配置校验）也能安全调用；
* 任何非法包只记录错误并跳过，绝不让主界面白屏或无法点击；
* ``classic`` 是内置回退形态，不允许被皮肤包覆盖。
"""

import hashlib
import json
import os
import re
from dataclasses import dataclass, field

from core.log_manager import global_logger as logger

SKIN_MANIFEST = 'skin.json'
SKIN_SCHEMA = 1

# classic 是内置回退：皮肤包不能占用这个 id，避免坏包连回退都打不开
RESERVED_SKIN_IDS = frozenset({'classic'})

SKIN_ID_RE = re.compile(r'^[a-z][a-z0-9_-]{1,31}$')
ACCENT_RE = re.compile(r'^#[0-9a-fA-F]{6}$')
TOKEN_RE = re.compile(r'\{\{\s*([A-Za-z0-9_:/.\-]+)\s*\}\}')

VALID_SIDEBAR_MODES = ('none', 'tabs', 'overlay', 'floating')
VALID_SIDES = ('left', 'right')
VALID_EPG_FORMS = ('dock', 'tab', 'timeline', 'overlay', 'main_timeline')
VALID_CONTROL_STYLES = ('floating', 'embedded', 'embedded_potplayer',
                        'embedded_combined', 'embedded_bevel',
                        'overlay', 'overlay_autohide')
VALID_CONTROL_ORDER = ('prev', 'play', 'next', 'stop', 'progress',
                       'volume', 'volume_slider', 'more', 'fullscreen')
VALID_DENSITIES = ('full', 'compact')
VALID_CHROME = ('native', 'frameless')
VALID_TITLEBARS = ('native', 'custom', 'custom_autohide')
VALID_MENUS = ('classic', 'hamburger', 'topnav', 'hidden')
VALID_STATUSBARS = ('native', 'custom', 'hidden')
VALID_COLOR_MODES = ('', 'dark', 'light')
VALID_PANELS = frozenset({'playlist', 'epg', 'floating'})

# 样式模板可用的基础 token；manifest 的 "tokens" 可以覆盖
BASE_TOKENS = {
    'bg': '#141414',
    'panel_bg': '#1f1f1f',
    'panel_alt': '#191919',
    'text': '#e8e8e8',
    'muted': '#c8c8c8',
    'border': '#333333',
    'hover': '#2d2d2d',
    'selection': '#3a3a3a',
    'track': '#3a3a3a',
    'scroll': '#4a4a4a',
    'accent': '#ff8a2b',
    'accent_text': '#111111',
    'radius': '0',
    'font': "'Segoe UI', 'Microsoft YaHei', sans-serif",
    'font_size': '12',
    'caption_size': '11',
    'control_height': '38',
}

# AppStyles._get_colors() 的键 -> 皮肤 token
_PALETTE_TO_TOKEN = {
    'window': 'bg',
    'player_panel': 'panel_bg',
    'base': 'panel_alt',
    'player_panel_text': 'text',
    'player_panel_secondary': 'muted',
    'border_thin': 'border',
    'hover_bg': 'hover',
    'selection_bg': 'selection',
    'player_slider_track': 'track',
    'mid': 'scroll',
}

_cache = None
_errors = []
_active_skin_id = ''


class SkinError(Exception):
    """皮肤包校验失败（消息直接面向用户/日志）。"""


@dataclass(frozen=True)
class SkinPackage:
    """一个通过校验的皮肤包。"""

    id: str
    name: str
    description: str
    version: str
    author: str
    path: str
    accent: str
    color_mode: str
    order: int
    layout: dict = field(default_factory=dict)
    styles: dict = field(default_factory=dict)
    icons: dict = field(default_factory=dict)
    tokens: dict = field(default_factory=dict)

    # ---- 样式 ----
    def tokens_for(self, palette=None):
        tokens = dict(BASE_TOKENS)
        palette = palette or {}
        for key, token in _PALETTE_TO_TOKEN.items():
            value = palette.get(key)
            if value:
                tokens[token] = str(value)
        tokens['accent'] = self.accent or str(
            palette.get('accent') or tokens['accent'])
        font = palette.get('font_family')
        if font:
            tokens['font'] = str(font)
        # 圆角默认跟随当前视觉风格；manifest 显式写 tokens.radius 时以皮肤为准
        tokens['radius'] = str(_radius_token(palette))
        tokens.update({str(k): str(v) for k, v in self.tokens.items()})
        return tokens

    def render(self, section, palette=None):
        """渲染某个区域的 QSS；区域不存在或文件读不到时返回空串。"""
        rel = self.styles.get(section)
        if not rel:
            return ''
        try:
            with open(os.path.join(self.path, rel), 'r', encoding='utf-8') as f:
                text = f.read()
        except OSError as e:
            logger.warning(f"皮肤 {self.id} 样式 {rel} 读取失败: {e}")
            return ''
        return _render_template(text, self.tokens_for(palette), self)

    # ---- 图标 ----
    def icon(self, name, color=''):
        """返回可直接交给 QIcon 的图标路径；无该图标返回空串。"""
        rel = self.icons.get(str(name))
        if not rel:
            return ''
        path = os.path.join(self.path, rel)
        if not os.path.isfile(path):
            return ''
        if not path.lower().endswith('.svg'):
            return path.replace('\\', '/')
        try:
            with open(path, 'r', encoding='utf-8') as f:
                text = f.read()
        except OSError as e:
            logger.debug(f"皮肤 {self.id} 图标 {rel} 读取失败: {e}")
            return path.replace('\\', '/')
        resolved = color or self.tokens_for().get('text', '#e8e8e8')
        text = text.replace('{{icon_color}}', resolved)
        digest = hashlib.sha1(
            f'{self.id}:{name}:{resolved}:{text}'.encode('utf-8')).hexdigest()[:12]
        try:
            from utils.app_paths import get_cache_dir
            out_dir = os.path.join(get_cache_dir(), 'skins', self.id)
            os.makedirs(out_dir, exist_ok=True)
            out = os.path.join(out_dir, f'{name}_{digest}.svg')
            if not os.path.isfile(out):
                tmp = out + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    f.write(text)
                os.replace(tmp, out)
            return out.replace('\\', '/')
        except OSError as e:
            logger.debug(f"皮肤 {self.id} 图标缓存失败: {e}")
            return path.replace('\\', '/')


def _radius_token(palette):
    """圆角 token：跟随当前视觉风格，皮肤可用 tokens.radius 覆盖。"""
    try:
        from ui.styles import AppStyles
        return AppStyles._get_style_border_radius()
    except Exception:
        return 0


def _render_template(text, tokens, package):
    def _replace(match):
        key = match.group(1)
        if key in tokens:
            return str(tokens[key])
        if key.startswith('icon:'):
            name = key.split(':', 1)[1]
            return package.icon(name, tokens.get('text', ''))
        if key.startswith('asset:'):
            rel = key.split(':', 1)[1]
            path = os.path.join(package.path, rel.replace('/', os.sep))
            return path.replace('\\', '/') if os.path.isfile(path) else ''
        return match.group(0)

    return TOKEN_RE.sub(_replace, text)


# ----------------------------------------------------------------------
# 扫描目录
# ----------------------------------------------------------------------
def skin_search_paths():
    """皮肤搜索路径：内置 ``skins/`` + PyInstaller 解包目录 + 用户目录。

    ``GUANGYU_SKINS_DIR``（路径分隔符分隔）可覆盖，便于测试与便携版。
    用户目录允许直接放皮肤包，无需重新打包。
    """
    override = os.environ.get('GUANGYU_SKINS_DIR', '').strip()
    if override:
        return [p for p in override.split(os.pathsep) if p]
    import sys
    from utils.app_paths import get_config_dir
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    paths = [os.path.join(root, 'skins')]
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        paths.append(os.path.join(meipass, 'skins'))
    if getattr(sys, 'frozen', False):
        paths.append(os.path.join(os.path.dirname(sys.executable), 'skins'))
    paths.append(os.path.join(get_config_dir(), 'skins'))
    result = []
    seen = set()
    for path in paths:
        key = os.path.abspath(path)
        if key in seen:
            continue
        seen.add(key)
        result.append(path)
    return result


def reset_skin_cache():
    """清空扫描缓存（测试/安装新皮肤后调用）。"""
    global _cache, _errors
    _cache = None
    _errors = []


def skin_errors():
    """最近一次扫描中被跳过的皮肤包：``[{'path':..., 'error':...}]``。"""
    scan_skins()
    return list(_errors)


def scan_skins(force=False):
    """扫描并返回 ``{id: SkinPackage}``；非法包跳过并写日志。"""
    global _cache, _errors
    if _cache is not None and not force:
        return _cache
    skins = {}
    errors = []
    for root in skin_search_paths():
        if not os.path.isdir(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError as e:
            logger.warning(f"皮肤目录 {root} 读取失败: {e}")
            errors.append({'path': root, 'error': f'目录不可读: {e}'})
            continue
        for name in names:
            if name.startswith(('.', '_')):
                continue
            path = os.path.join(root, name)
            if not os.path.isdir(path):
                continue
            try:
                package = load_skin(path)
            except SkinError as e:
                logger.warning(f"皮肤包 {path} 校验失败，已跳过: {e}")
                errors.append({'path': path, 'error': str(e)})
                continue
            except Exception as e:  # 防御：任何意外都不能阻断启动
                logger.warning(f"皮肤包 {path} 加载异常，已跳过: {e}")
                errors.append({'path': path, 'error': f'加载异常: {e}'})
                continue
            if package.id in skins:
                logger.warning(
                    f"皮肤 id {package.id!r} 重复（{path}），保留先扫描到的包")
                errors.append({'path': path, 'error': 'id 重复'})
                continue
            skins[package.id] = package
    _cache = skins
    _errors = errors
    return skins


def load_skin(path):
    """校验单个皮肤目录；失败抛 SkinError（消息可直接展示）。"""
    base = os.path.abspath(path)
    dir_name = os.path.basename(base.rstrip(os.sep))
    manifest_path = os.path.join(base, SKIN_MANIFEST)
    if not os.path.isfile(manifest_path):
        raise SkinError(f'缺少 {SKIN_MANIFEST}')
    try:
        with open(manifest_path, 'r', encoding='utf-8') as f:
            manifest = json.load(f)
    except OSError as e:
        raise SkinError(f'{SKIN_MANIFEST} 读取失败: {e}')
    except ValueError as e:
        raise SkinError(f'{SKIN_MANIFEST} 不是合法 JSON: {e}')
    if not isinstance(manifest, dict):
        raise SkinError(f'{SKIN_MANIFEST} 顶层必须是对象')

    schema = manifest.get('schema', SKIN_SCHEMA)
    if not isinstance(schema, int) or schema != SKIN_SCHEMA:
        raise SkinError(f'不支持的 schema: {schema!r}（需要 {SKIN_SCHEMA}）')

    skin_id = manifest.get('id') or dir_name
    if not isinstance(skin_id, str) or not SKIN_ID_RE.match(skin_id):
        raise SkinError(f'非法皮肤 id: {skin_id!r}')
    if skin_id != dir_name:
        raise SkinError(f'id {skin_id!r} 与目录名 {dir_name!r} 不一致')
    if skin_id in RESERVED_SKIN_IDS:
        raise SkinError(f'id {skin_id!r} 为内置回退保留')

    name = manifest.get('name')
    if not isinstance(name, str) or not name.strip():
        raise SkinError('缺少 name')

    accent = manifest.get('accent') or ''
    if accent and not ACCENT_RE.match(str(accent)):
        raise SkinError(f'accent 必须是 #rrggbb: {accent!r}')

    color_mode = manifest.get('color_mode') or ''
    if color_mode not in VALID_COLOR_MODES:
        raise SkinError(f'color_mode 非法: {color_mode!r}')

    order = manifest.get('order', 100)
    try:
        order = int(order)
    except (TypeError, ValueError):
        raise SkinError(f'order 必须是整数: {order!r}')

    layout = _load_layout(base, manifest.get('layout'))
    layout = _validate_layout(layout)

    styles = manifest.get('styles') or {}
    if not isinstance(styles, dict):
        raise SkinError('styles 必须是 {区域: 相对路径} 对象')
    styles = _validate_styles(base, styles, layout)

    icons = manifest.get('icons') or {}
    if not isinstance(icons, dict):
        raise SkinError('icons 必须是 {名称: 相对路径} 对象')
    icons = _validate_icons(base, icons)

    tokens = manifest.get('tokens') or {}
    if not isinstance(tokens, dict):
        raise SkinError('tokens 必须是对象')
    tokens = {str(k): str(v) for k, v in tokens.items() if str(k).isidentifier()}

    package = SkinPackage(
        id=skin_id,
        name=name.strip(),
        description=str(manifest.get('description') or '').strip(),
        version=str(manifest.get('version') or ''),
        author=str(manifest.get('author') or ''),
        path=base,
        accent=accent,
        color_mode=color_mode,
        order=order,
        layout=layout,
        styles=styles,
        icons=icons,
        tokens=tokens,
    )
    _validate_templates(package)
    return package


def _relative_path(base, value, what):
    rel = str(value or '').replace('\\', '/')
    if not rel:
        raise SkinError(f'{what} 路径为空')
    if os.path.isabs(rel) or '..' in rel.split('/'):
        raise SkinError(f'{what} 路径越界: {rel!r}')
    full = os.path.abspath(os.path.join(base, rel.replace('/', os.sep)))
    try:
        if os.path.commonpath([base, full]) != base:
            raise SkinError(f'{what} 路径越界: {rel!r}')
    except ValueError:
        raise SkinError(f'{what} 路径越界: {rel!r}')
    if not os.path.isfile(full):
        raise SkinError(f'{what} 文件不存在: {rel}')
    return rel


def _load_layout(base, declared):
    if isinstance(declared, dict):
        return declared
    if isinstance(declared, str) and declared.strip():
        rel = _relative_path(base, declared, 'layout')
        try:
            with open(os.path.join(base, rel.replace('/', os.sep)),
                      'r', encoding='utf-8') as f:
                data = json.load(f)
        except ValueError as e:
            raise SkinError(f'layout 不是合法 JSON: {e}')
        except OSError as e:
            raise SkinError(f'layout 读取失败: {e}')
        if not isinstance(data, dict):
            raise SkinError('layout 顶层必须是对象')
        return data
    raise SkinError('缺少 layout（对象或相对路径）')


def _enum(value, allowed, what):
    if value not in allowed:
        raise SkinError(f'{what} 非法: {value!r}（可选 {", ".join(allowed)}）')
    return value


def _int(value, what, minimum, maximum):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise SkinError(f'{what} 必须是整数: {value!r}')
    if not minimum <= number <= maximum:
        raise SkinError(f'{what} 超出范围 [{minimum}, {maximum}]: {number}')
    return number


def _size_pair(value, what, minimum=8, maximum=160, allow_zero=True):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise SkinError(f'{what} 必须是 [宽, 高]')
    width = _int(value[0], f'{what}[0]', 0 if allow_zero else minimum, maximum)
    height = _int(value[1], f'{what}[1]', 0 if allow_zero else minimum, maximum)
    if (width == 0) != (height == 0):
        raise SkinError(f'{what} 宽高要么都为 0，要么都为正数')
    if width and width < minimum:
        raise SkinError(f'{what} 宽高不能小于 {minimum}: {width}x{height}')
    return (width, height) if width else ()


def _hex_color(value, what):
    value = str(value or '').strip()
    if not value:
        return ''
    if not ACCENT_RE.match(value):
        raise SkinError(f'{what} 必须是 #rrggbb: {value!r}')
    return value


def _validate_layout(layout):
    if not isinstance(layout, dict):
        raise SkinError('layout 必须是对象')
    side = layout.get('sidebar') or {}
    if not isinstance(side, dict):
        raise SkinError('layout.sidebar 必须是对象')
    mode = _enum(side.get('mode', 'none'), VALID_SIDEBAR_MODES, 'sidebar.mode')
    side_name = _enum(side.get('side', 'right'), VALID_SIDES, 'sidebar.side')
    tabs = side.get('tabs') or []
    if not isinstance(tabs, list) or any(str(t) not in ('playlist', 'epg') for t in tabs):
        raise SkinError('sidebar.tabs 只能包含 playlist/epg')
    tabs = [str(t) for t in tabs]
    if mode in ('tabs', 'overlay') and not tabs:
        raise SkinError('sidebar.mode 需要至少一个页签')
    width = _int(side.get('width', 320), 'sidebar.width', 120, 2000)
    min_w = _int(side.get('min_width', 220), 'sidebar.min_width', 80, 2000)
    max_w = _int(side.get('max_width', 560), 'sidebar.max_width', 120, 2000)
    if not min_w <= width <= max_w:
        raise SkinError(
            f'sidebar 宽度需满足 min<=width<=max: {min_w}/{width}/{max_w}')
    # 收起窄条：未声明时沿用内置 34px；0 表示收起后整条侧栏隐藏
    collapsed_width = _int(
        side.get('collapsed_width', 34), 'sidebar.collapsed_width', 0, 60)

    control = layout.get('control') or {}
    if not isinstance(control, dict):
        raise SkinError('layout.control 必须是对象')
    control_style = _enum(
        control.get('style', 'floating'), VALID_CONTROL_STYLES, 'control.style')
    density = _enum(control.get('density', 'full'), VALID_DENSITIES, 'control.density')
    control_height = control.get('height', 0)
    control_height = 0 if control_height in (None, '', 0) else _int(
        control_height, 'control.height', 24, 160)
    # spacing 显式声明 0 也要生效（按钮格紧贴），未声明则不动控制行默认间距
    raw_spacing = control.get('spacing', None)
    spacing = None if raw_spacing is None else _int(
        raw_spacing, 'control.spacing', 0, 24)
    seek_height = _int(control.get('seek_height', 3), 'control.seek_height', 2, 40)
    volume_width = control.get('volume_width', 0)
    volume_width = 0 if volume_width in (None, '', 0) else _int(
        volume_width, 'control.volume_width', 40, 220)
    progress = _enum(control.get('progress', 'inline'),
                     ('inline', 'bottom'), 'control.progress')
    panel_side = _enum(control.get('panel_side', 'left'),
                       ('left', 'right'), 'control.panel_side')
    margins = control.get('margins') or [0, 0, 0, 0]
    if not isinstance(margins, (list, tuple)) or len(margins) != 4:
        raise SkinError('control.margins 必须是 [左, 上, 右, 下]')
    margins = [_int(v, 'control.margins', 0, 40) for v in margins]
    icon_color = str(control.get('icon_color') or '')
    if icon_color and not ACCENT_RE.match(icon_color):
        raise SkinError(f'control.icon_color 必须是 #rrggbb: {icon_color!r}')
    panel_icon_color = str(control.get('panel_icon_color') or '')
    if panel_icon_color and not ACCENT_RE.match(panel_icon_color):
        raise SkinError(
            f'control.panel_icon_color 必须是 #rrggbb: {panel_icon_color!r}')
    icon_size = control.get('icon_size', 0)
    icon_size = 0 if icon_size in (None, '', 0) else _int(
        icon_size, 'control.icon_size', 10, 48)
    button_size = _size_pair(control.get('button_size') or (0, 0),
                             'control.button_size', 18, 96)
    fs_autohide = control.get('fullscreen_autohide', False)
    if not isinstance(fs_autohide, bool):
        raise SkinError('control.fullscreen_autohide 必须是布尔值')
    autohide_ms = _int(control.get('autohide_ms', 3000),
                       'control.autohide_ms', 800, 20000)
    order = control.get('order') or []
    if not isinstance(order, list) or any(str(v) not in VALID_CONTROL_ORDER for v in order):
        raise SkinError('control.order 只能包含 ' + '/'.join(VALID_CONTROL_ORDER))
    if len(set(str(v) for v in order)) != len(order):
        raise SkinError('control.order 不能有重复项')
    order = tuple(str(v) for v in order)

    window = layout.get('window') or {}
    if not isinstance(window, dict):
        raise SkinError('layout.window 必须是对象')
    chrome = _enum(window.get('chrome', 'native'), VALID_CHROME, 'window.chrome')
    titlebar = _enum(window.get('titlebar', 'native'), VALID_TITLEBARS, 'window.titlebar')
    menu = _enum(window.get('menu', 'classic'), VALID_MENUS, 'window.menu')
    statusbar = _enum(window.get('statusbar', 'native'), VALID_STATUSBARS, 'window.statusbar')
    if chrome == 'frameless' and titlebar == 'native':
        raise SkinError('frameless 窗口必须声明自绘 titlebar')
    if chrome == 'native' and titlebar != 'native':
        raise SkinError('native 窗口不应再声明自绘 titlebar')
    titlebar_height = window.get('titlebar_height', 0)
    titlebar_height = 0 if titlebar_height in (None, '', 0) else _int(
        titlebar_height, 'window.titlebar_height', 24, 80)
    size = window.get('size') or [0, 0]
    if not isinstance(size, (list, tuple)) or len(size) != 2:
        raise SkinError('window.size 必须是 [宽, 高]')
    # video_size 描述视频区（画面）宽高，窗口尺寸由引擎按标题栏+底栏补齐，
    # 这样以后只调底栏高度时默认窗口尺寸会自动跟上
    video_size = window.get('video_size') or [0, 0]
    if not isinstance(video_size, (list, tuple)) or len(video_size) != 2:
        raise SkinError('window.video_size 必须是 [宽, 高]')
    video_size = tuple(_int(v, 'window.video_size', 0, 10000) for v in video_size)
    if bool(video_size[0]) != bool(video_size[1]):
        raise SkinError('window.video_size 宽高要么都为 0，要么都为正数')
    size = [_int(size[0], 'window.size[0]', 0, 7680),
            _int(size[1], 'window.size[1]', 0, 4320)]
    if (size[0] == 0) != (size[1] == 0):
        raise SkinError('window.size 宽高要么都为 0，要么都为正数')
    color_mode = window.get('color_mode', '')
    if color_mode not in VALID_COLOR_MODES:
        raise SkinError(f'window.color_mode 非法: {color_mode!r}')

    epg_form = _enum(layout.get('epg_form', 'dock'), VALID_EPG_FORMS, 'epg_form')

    panels = layout.get('panels') or {}
    if not isinstance(panels, dict):
        raise SkinError('layout.panels 必须是对象')
    for key in ('default_open', 'default_closed'):
        values = panels.get(key) or []
        if not isinstance(values, list) or any(str(v) not in VALID_PANELS for v in values):
            raise SkinError(f'panels.{key} 只能包含 playlist/epg/floating')

    list_opts = layout.get('list') or {}
    if not isinstance(list_opts, dict):
        raise SkinError('layout.list 必须是对象')
    row_height = list_opts.get('row_height', 0)
    row_height = 0 if row_height in (None, '', 0) else _int(
        row_height, 'list.row_height', 24, 120)
    detail_row_height = list_opts.get('detail_row_height', 0)
    detail_row_height = 0 if detail_row_height in (None, '', 0) else _int(
        detail_row_height, 'list.detail_row_height', 24, 140)
    logo_size = _size_pair(list_opts.get('logo_size') or (0, 0),
                           'list.logo_size', 12, 120)
    detail_logo_size = _size_pair(list_opts.get('detail_logo_size') or (0, 0),
                                  'list.detail_logo_size', 12, 140)
    show_number = list_opts.get('show_number', False)
    if not isinstance(show_number, bool):
        raise SkinError('list.show_number 必须是布尔值')

    epg_opts = layout.get('epg') or {}
    if not isinstance(epg_opts, dict):
        raise SkinError('layout.epg 必须是对象')
    epg_colors = {}
    for key in ('live', 'catchup', 'past', 'past_text'):
        epg_colors[key] = _hex_color(epg_opts.get(key, ''), f'epg.{key}')
    flags = layout.get('flags') or {}
    if not isinstance(flags, dict):
        raise SkinError('layout.flags 必须是对象')
    video_ratio = flags.get('video_ratio', 0.45)
    try:
        video_ratio = float(video_ratio)
    except (TypeError, ValueError):
        raise SkinError(f'flags.video_ratio 必须是数字: {video_ratio!r}')
    if not 0.2 <= video_ratio <= 0.9:
        raise SkinError(f'flags.video_ratio 超出 [0.2, 0.9]: {video_ratio}')

    normalized = {
        'sidebar': {
            'mode': mode, 'side': side_name, 'tabs': tabs,
            'default_tab': str(side.get('default_tab') or (tabs[0] if tabs else '')),
            'width': width, 'min_width': min_w, 'max_width': max_w,
            'collapsible': bool(side.get('collapsible', False)),
            'collapsed': bool(side.get('collapsed', False)),
            'collapsed_width': collapsed_width,
        },
        'epg_form': epg_form,
        'control': {
            'style': control_style, 'density': density,
            'height': control_height, 'icon_size': icon_size,
            'button_size': tuple(button_size),
            'fullscreen_autohide': fs_autohide, 'autohide_ms': autohide_ms,
            'order': order, 'spacing': spacing, 'margins': tuple(margins),
            'progress': progress, 'seek_height': seek_height,
            'volume_width': volume_width,
            'icon_color': icon_color, 'panel_icon_color': panel_icon_color,
            'panel_side': panel_side,
        },
        'window': {
            'chrome': chrome, 'titlebar': titlebar, 'menu': menu,
            'statusbar': statusbar, 'titlebar_height': titlebar_height,
            'size': tuple(size) if size[0] else (),
            'video_size': video_size if video_size[0] else (),
            'color_mode': color_mode,
        },
        'panels': {
            'default_open': [str(v) for v in (panels.get('default_open') or [])],
            'default_closed': [str(v) for v in (panels.get('default_closed') or [])],
        },
        'list': {
            'row_height': row_height,
            'detail_row_height': detail_row_height,
            'logo_size': tuple(logo_size),
            'detail_logo_size': tuple(detail_logo_size),
            'show_number': show_number,
        },
        'epg': epg_colors,
        'flags': {k: bool(v) for k, v in flags.items()
                  if k != 'video_ratio'} | {'video_ratio': video_ratio},
    }
    if normalized['sidebar']['default_tab'] not in tabs and tabs:
        normalized['sidebar']['default_tab'] = tabs[0]
    return normalized


def _validate_styles(base, styles, layout):
    result = {}
    for section, rel in styles.items():
        section = str(section)
        if not re.match(r'^[a-z][a-z0-9_]*$', section):
            raise SkinError(f'非法样式区域名: {section!r}')
        result[section] = _relative_path(base, rel, f'styles.{section}')
    required = {'window'}
    if layout['sidebar']['mode'] != 'none':
        required.add('sidebar')
    if layout['control']['style'] != 'floating':
        required.add('controlbar')
    if layout['window']['titlebar'] != 'native':
        required.add('titlebar')
    if layout['window']['menu'] not in ('classic', 'hidden'):
        required.add('menu')
    missing = sorted(required - set(result))
    if missing:
        raise SkinError(f'缺少必需样式区域: {", ".join(missing)}')
    return result


def _validate_icons(base, icons):
    result = {}
    for name, rel in icons.items():
        name = str(name)
        if not re.match(r'^[a-z][a-z0-9_]*$', name):
            raise SkinError(f'非法图标名: {name!r}')
        rel = _relative_path(base, rel, f'icons.{name}')
        if not rel.lower().endswith(('.svg', '.png')):
            raise SkinError(f'图标只支持 svg/png: {rel}')
        result[name] = rel
    return result


def _validate_templates(package):
    """样式模板里的占位符必须能在 tokens/assets/icons 里解析。

    提前失败比运行期留下 ``{{accent}}`` 这种半成品 QSS 安全：Qt 解析到
    未知值会静默丢弃整条规则，界面就会退回默认浅色控件。
    """
    known = set(BASE_TOKENS) | set(package.tokens)
    for section, rel in package.styles.items():
        try:
            with open(os.path.join(package.path, rel), 'r', encoding='utf-8') as f:
                text = f.read()
        except OSError as e:
            raise SkinError(f'样式 {rel} 读取失败: {e}')
        if not text.strip():
            raise SkinError(f'样式 {rel} 为空')
        for name in TOKEN_RE.findall(text):
            if name in known:
                continue
            if name.startswith('icon:'):
                if name.split(':', 1)[1] not in package.icons:
                    raise SkinError(f'{section} 引用了未声明的图标: {name}')
                continue
            if name.startswith('asset:'):
                _relative_path(package.path, name.split(':', 1)[1], f'{section} 资源')
                continue
            raise SkinError(f'{section} 使用了未知占位符: {{{{{name}}}}}')


# ----------------------------------------------------------------------
# 对外查询
# ----------------------------------------------------------------------
def get_skin(theme_id):
    if not theme_id:
        return None
    return scan_skins().get(str(theme_id))


def has_skin_dir(theme_id):
    """该 id 是否在皮肤目录里有对应文件夹（哪怕校验失败）。"""
    if not theme_id:
        return False
    for root in skin_search_paths():
        if os.path.isdir(os.path.join(root, str(theme_id))):
            return True
    return False


def get_skin_spec(theme_id):
    """返回该皮肤包对应的布局规格；不是皮肤/加载失败返回 None。"""
    package = get_skin(theme_id)
    if package is None:
        return None
    return spec_from_skin(package)


def spec_from_skin(package):
    """把皮肤清单转换成 LayoutThemeSpec（结构与样式的唯一入口）。"""
    from ui.layout_themes import (CONTROL_COMPACT, CONTROL_FULL, EPG_FORM_DOCK,
                                  SIDEBAR_NONE, LayoutThemeSpec)
    layout = package.layout
    side = layout['sidebar']
    control = layout['control']
    window = layout['window']
    panels = layout['panels']
    list_opts = layout.get('list') or {}
    epg_colors = layout.get('epg') or {}
    flags = layout.get('flags') or {}
    density = control['density']
    return LayoutThemeSpec(
        id=package.id,
        name_key=f'skin_{package.id}_name',
        name_default=package.name,
        description_key=f'skin_{package.id}_desc',
        description_default=package.description,
        reference=f'skin:{os.path.basename(package.path)}',
        sidebar_mode=side['mode'] or SIDEBAR_NONE,
        sidebar_side=side['side'],
        sidebar_tabs=tuple(side['tabs']),
        sidebar_default_tab=side['default_tab'],
        sidebar_width=side['width'],
        sidebar_min_width=side['min_width'],
        sidebar_max_width=side['max_width'],
        sidebar_collapsible=side['collapsible'],
        sidebar_collapsed=side['collapsed'],
        sidebar_collapsed_width=side['collapsed_width'],
        epg_form=layout['epg_form'] or EPG_FORM_DOCK,
        control_density=CONTROL_COMPACT if density == 'compact' else CONTROL_FULL,
        control_height=control['height'],
        control_icon_size=control['icon_size'],
        control_button_size=tuple(control['button_size']),
        control_fullscreen_autohide=control['fullscreen_autohide'],
        control_autohide_ms=control['autohide_ms'],
        control_order=tuple(control.get('order') or ()),
        control_spacing=control['spacing'],
        control_margins=tuple(control['margins']),
        control_progress=control['progress'],
        control_seek_height=control['seek_height'],
        control_volume_width=control['volume_width'],
        control_icon_color=control['icon_color'],
        control_panel_icon_color=control['panel_icon_color'],
        control_panel_side=control['panel_side'],
        list_row_height=list_opts.get('row_height', 0),
        list_detail_row_height=list_opts.get('detail_row_height', 0),
        list_logo_size=tuple(list_opts.get('logo_size') or ()),
        list_detail_logo_size=tuple(list_opts.get('detail_logo_size') or ()),
        list_show_number=bool(list_opts.get('show_number', False)),
        epg_colors=tuple((k, v) for k, v in epg_colors.items() if v),
        top_nav=bool(flags.get('top_nav', False)),
        card_band=bool(flags.get('card_band', False)),
        info_bar=bool(flags.get('info_bar', False)),
        spectrum=bool(flags.get('spectrum', False)),
        nav_rail=bool(flags.get('nav_rail', False)),
        video_ratio=float(flags.get('video_ratio', 0.45) or 0.45),
        compact_window=tuple(window['size']),
        video_size=tuple(window['video_size']),
        accent=package.accent,
        preferred_color_mode=window['color_mode'] or package.color_mode,
        window_chrome=window['chrome'],
        titlebar=window['titlebar'],
        menu_style=window['menu'],
        statusbar_style=window['statusbar'],
        control_style=control['style'],
        titlebar_height=window['titlebar_height'],
        panels_default_open=tuple(panels['default_open']),
        panels_default_closed=tuple(panels['default_closed']),
        skin_id=package.id,
    )


def selectable_skin_specs():
    """菜单/设置可选的皮肤规格：按 order、id 排序。"""
    packages = sorted(scan_skins().values(), key=lambda p: (p.order, p.id))
    return [spec_from_skin(p) for p in packages]


def selectable_theme_ids():
    """启动校验用的可选 id：内置可选主题 + 已加载皮肤。"""
    from ui.layout_themes import SELECTABLE_LAYOUT_THEMES
    ids = [str(key) for key in SELECTABLE_LAYOUT_THEMES]
    seen = set(ids)
    for package in sorted(scan_skins().values(), key=lambda p: (p.order, p.id)):
        if package.id not in seen:
            seen.add(package.id)
            ids.append(package.id)
    return tuple(ids)


def valid_theme_ids():
    """配置校验用的合法 id：全部内置主题 + 已加载皮肤（含暂未下发的内置主题）。"""
    from ui.layout_themes import LAYOUT_THEMES
    ids = set(LAYOUT_THEMES)
    ids.update(scan_skins())
    return ids


def set_active_skin(theme_id):
    global _active_skin_id
    _active_skin_id = str(theme_id or '')


def active_skin_id():
    return _active_skin_id


def active_skin():
    return get_skin(_active_skin_id)


# ----------------------------------------------------------------------
# Qt 侧辅助：按窗口当前规格取皮肤/QSS/图标
# ----------------------------------------------------------------------
def window_skin(window):
    engine = getattr(window, 'layout_engine', None)
    spec = getattr(engine, 'spec', None)
    return get_skin(getattr(spec, 'skin_id', '') or '')


def _palette():
    try:
        from ui.styles import AppStyles
        palette = dict(AppStyles._get_colors())
        # 字体/圆角不在调色板里，单独补进 token，皮肤模板才能跟随界面字体
        palette.setdefault('font_family', AppStyles._get_style_font_family())
        return palette
    except Exception:
        return {}


def section_qss(window, section, palette=None):
    """窗口当前皮肤的某个区域样式；classic 或无皮肤返回空串。"""
    package = window_skin(window)
    if package is None:
        return ''
    return package.render(section, palette if palette is not None else _palette())


def active_menu_qss():
    """当前激活皮肤的菜单样式；没有皮肤时返回空串，由 AppStyles 兜底。"""
    package = active_skin()
    if package is None:
        return ''
    return package.render('menu', _palette())


def skin_icon(window, name, color='', size=16):
    """优先用皮肤包内图标，其次回退 AppStyles 生成的矢量图标。"""
    package = window_skin(window)
    if package is not None:
        path = package.icon(name, color)
        if path:
            return path
    from ui.styles import AppStyles
    return AppStyles.get_icon(name, color, size)


def skin_list_options(window):
    """窗口当前皮肤的列表参数（行高/台标/频道号）；无皮肤返回空 dict。"""
    engine = getattr(window, 'layout_engine', None)
    spec = getattr(engine, 'spec', None)
    if spec is None or not getattr(spec, 'skin_id', ''):
        return {}
    return {
        'row_height': int(getattr(spec, 'list_row_height', 0) or 0),
        'detail_row_height': int(getattr(spec, 'list_detail_row_height', 0) or 0),
        'logo_size': tuple(getattr(spec, 'list_logo_size', ()) or ()),
        'detail_logo_size': tuple(getattr(spec, 'list_detail_logo_size', ()) or ()),
        'show_number': bool(getattr(spec, 'list_show_number', False)),
    }


def active_epg_colors():
    """当前激活皮肤的节目单徽标颜色；未声明返回空 dict。"""
    package = active_skin()
    if package is None:
        return {}
    return dict(package.layout.get('epg') or {})


def menu_contrast(package, palette=None):
    """皮肤菜单样式的对比度摘要（测试/日志用）。"""
    from ui.styles import AppStyles
    tokens = package.tokens_for(palette if palette is not None else _palette())

    def ratio(fg, bg):
        try:
            return AppStyles.contrast_ratio(fg, bg)
        except Exception:
            return 0.0

    return {
        'text_ratio': ratio(tokens['text'], tokens['panel_bg']),
        'muted_ratio': ratio(tokens['muted'], tokens['panel_bg']),
        'selected_ratio': ratio(tokens['accent_text'], tokens['accent']),
        'menu_text': tokens['text'],
        'menu_bg': tokens['panel_bg'],
    }
