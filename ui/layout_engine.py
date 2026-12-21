"""布局级主题引擎。

颜色/视觉风格只作用于 QSS；本引擎负责结构层：把「视频区 + 侧栏 + 导航栏 +
节目单形态」按 ui/layout_themes.py 的规格重新组装。

约束：
* 不碰播放链路，只搬动既有面板容器（播放列表/节目单容器、控制条 dock）；
* 切换主题时先还原结构，再按新规格重组，避免上一次的页签/处理器残留；
* 所有面板容器都来自原有 dock，切回「经典悬浮」时原样放回，功能零缺失。
"""

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QSizePolicy, QSplitter, QStackedWidget,
    QToolButton, QVBoxLayout, QWidget,
)

from core.log_manager import global_logger as logger
from ui.layout_themes import (
    CONTROL_COMPACT, EPG_FORM_DOCK, EPG_FORM_MAIN_TIMELINE, EPG_FORM_OVERLAY,
    EPG_FORM_TAB, EPG_FORM_TIMELINE, SIDEBAR_FLOATING, SIDEBAR_OVERLAY,
    SIDEBAR_TABS,
    LayoutThemeSpec, LAYOUT_CLASSIC, clamp_epg_width, epg_width_limits,
    get_layout_spec,
)
from ui.styles import AppStyles


def _tr(window, key, default):
    try:
        return window.language_manager.tr(key, default)
    except Exception:
        return default


class LayoutSidebar(QWidget):
    """窗口内侧栏：顶部页签 + 可折叠内容区。

    tabs 模式参与 splitter；overlay 模式直接盖在视频帧右侧，视频几何不变。
    内容区是 QStackedWidget，页面直接来自原有面板容器（不复制控件），
    因此频道搜索、分组、EPG 翻日等行为与悬浮面板完全一致。
    """

    COLLAPSED_WIDTH = 34

    tab_requested = Signal(str)
    collapse_changed = Signal(bool)
    width_changed = Signal(int)
    width_committed = Signal(int)

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.setObjectName("layoutSidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._tabs = []
        self._buttons = {}
        self._open_tabs = set()
        self._current = ''
        self._collapsed = False
        # 收起时保留的窄条宽度；0 = 收起后整条侧栏隐藏（皮肤可覆盖）
        self.collapsed_width = self.COLLAPSED_WIDTH
        self._icon_px = 14
        self._accent = ''
        self._overlay = False
        self._drag_start_x = 0
        self._drag_start_width = 0
        self._drag_active = False

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(6, 6, 6, 6)
        self._layout.setSpacing(4)

        self._header = QHBoxLayout()
        self._header.setContentsMargins(0, 0, 0, 0)
        self._header.setSpacing(4)
        self._layout.addLayout(self._header)

        self._stack = QStackedWidget()
        self._stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._layout.addWidget(self._stack, 1)

        self._collapse_btn = QToolButton()
        self._collapse_btn.setFixedSize(24, 22)
        self._collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._collapse_btn.clicked.connect(lambda: self.set_collapsed(not self._collapsed))
        self._header.addWidget(self._collapse_btn)
        self._layout.addStretch(0)

        # 覆盖式侧栏自己拖左边框改宽度；固定侧栏由 splitter 手柄负责
        self._resize_handle = QWidget(self)
        self._resize_handle.setObjectName("layoutSidebarHandle")
        self._resize_handle.setCursor(Qt.CursorShape.SizeHorCursor)
        self._resize_handle.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._resize_handle.hide()
        self._resize_handle.installEventFilter(self)

        self.refresh_style()
        self.set_overlay_mode(False)

    def set_overlay_mode(self, overlay, native=False):
        """overlay 表示「浮在视频上」；窗口模式的右侧列只需可拖动。

        native 仅在真正覆盖视频时开启：窗口模式把它做成原生子窗口会导致
        部分平台无法重新挂进主布局（出现侧栏不显示/窗口被撑大）。
        """
        self._overlay = bool(overlay)
        use_native = bool(native and overlay)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, use_native)
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, use_native)
        self._resize_handle.setVisible(self._overlay and not self._collapsed)
        self._position_handle()

    def _position_handle(self):
        if self._resize_handle is None:
            return
        self._resize_handle.setGeometry(0, 0, 5, max(0, self.height()))
        self._resize_handle.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_handle()

    def eventFilter(self, obj, event):
        if obj is self._resize_handle and self._overlay:
            if event.type() == QEvent.Type.MouseButtonPress:
                if event.button() == Qt.MouseButton.LeftButton:
                    self._drag_active = True
                    self._drag_start_x = int(event.globalPosition().x())
                    self._drag_start_width = self.width()
                    return True
            elif event.type() == QEvent.Type.MouseMove and self._drag_active:
                delta = int(event.globalPosition().x()) - self._drag_start_x
                width = self._drag_start_width - delta
                width = max(getattr(self, '_min_width', 220),
                            min(getattr(self, '_max_width', 560), width))
                self.resize(width, self.height())
                self.width_changed.emit(width)
                return True
            elif event.type() == QEvent.Type.MouseButtonRelease and self._drag_active:
                self._drag_active = False
                self.width_committed.emit(self.width())
                return True
        return super().eventFilter(obj, event)

    # ---- 外观 ----
    def set_accent(self, accent):
        """主题自带强调色（如 PotPlayer 橙色）；空值沿用全局强调色。"""
        self._accent = accent or ''
        self.refresh_style()

    def _skin_qss(self):
        """侧栏样式由皮肤包决定；classic 返回空串走内置绘制。"""
        try:
            from ui.skin_registry import section_qss
            return section_qss(self.window, 'sidebar')
        except Exception:
            return ''

    def _button_qss(self, icon_color, accent):
        return self._skin_qss() or AppStyles.tab_button_style(icon_color, accent)

    def refresh_style(self):
        skin_qss = self._skin_qss()
        if skin_qss:
            self.setStyleSheet(skin_qss)
            for btn in list(self._buttons.values()) + [self._collapse_btn]:
                btn.setStyleSheet(skin_qss)
            self._update_collapse_icon()
            return
        c = AppStyles._get_colors()
        r = AppStyles._get_style_border_radius()
        bg = c.get('player_panel', c.get('window', '#1e1e1e'))
        border = c.get('border_thin', c.get('mid', '#3a3a3a'))
        icon_color = AppStyles.get_color('player_panel_text')
        accent = self._accent or AppStyles.get_color('accent')
        self.setStyleSheet(
            f"QWidget#layoutSidebar {{"
            f" background-color: {bg};"
            f" border: 1px solid {border};"
            f" border-radius: {r}px;"
            f" }}"
            f"QWidget#layoutSidebarHandle {{"
            f" background-color: transparent;"
            f" border-left: 1px solid {border};"
            f" }}"
            f"QWidget#layoutSidebarHandle:hover {{"
            f" background-color: {accent or AppStyles.get_color('accent')};"
            f" }}"
        )
        for key, btn in self._buttons.items():
            btn.setStyleSheet(self._button_qss(icon_color, accent))
        self._update_collapse_icon()
        # 折叠按钮跟随主题强调色，避免 PotPlayer 橙色页签配一个蓝色按钮
        self._collapse_btn.setStyleSheet(self._button_qss(icon_color, accent))

    def _update_collapse_icon(self):
        color = AppStyles.get_color('player_panel_text')
        # 右侧栏：折叠时箭头朝右（收起来），展开时朝左（收回侧栏）
        name = 'chevron_left' if self._collapsed else 'chevron_right'
        try:
            from ui.skin_registry import skin_icon
            path = skin_icon(self.window, name, color, 14)
        except Exception:
            path = AppStyles.get_icon(name, color, 14)
        if path:
            self._collapse_btn.setIcon(QIcon(path))
            self._collapse_btn.setIconSize(QSize(14, 14))
        self._collapse_btn.setText('' if path else ('‹' if self._collapsed else '›'))

    # ---- 页签 ----
    def configure(self, tabs):
        """重建页签按钮；tabs 为有序的面板 key 列表。"""
        for btn in self._buttons.values():
            self._header.removeWidget(btn)
            btn.deleteLater()
        self._buttons = {}
        self._tabs = list(tabs)
        icon_color = AppStyles.get_color('player_panel_text')
        accent = self._accent or AppStyles.get_color('accent')

        def _label(key, default):
            return _tr(self.window, key, default)

        labels = {
            'playlist': (_label('playlist_title', '频道列表'), 'list_view'),
            'epg': (_label('epg_title', '节目单'), 'calendar'),
        }
        for key in self._tabs:
            text, icon_name = labels.get(key, (key, 'list_view'))
            btn = QToolButton()
            btn.setCheckable(True)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            try:
                from ui.skin_registry import skin_icon
                path = skin_icon(self.window, icon_name, icon_color, self._icon_px)
            except Exception:
                path = AppStyles.get_icon(icon_name, icon_color, self._icon_px)
            if path:
                btn.setIcon(QIcon(path))
            btn.setIconSize(QSize(self._icon_px, self._icon_px))
            btn.setText(text)
            btn.setFixedHeight(24)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setStyleSheet(self._button_qss(icon_color, accent))
            btn.clicked.connect(lambda checked=False, k=key: self.tab_requested.emit(k))
            # 插入到折叠按钮之前
            self._header.insertWidget(self._header.count() - 1, btn)
            self._buttons[key] = btn

    def update_open_tabs(self, open_tabs):
        self._open_tabs = set(open_tabs)
        for key, btn in self._buttons.items():
            btn.setVisible(key in self._open_tabs and not self._collapsed)
        if self._current not in self._open_tabs:
            self._current = next(iter(self._open_tabs), '')
        self._sync_view()

    def set_current(self, key):
        self._current = key if key in self._open_tabs else self._current
        self._sync_view()

    @property
    def current_tab(self):
        return self._current

    def _sync_view(self):
        for key, btn in self._buttons.items():
            btn.blockSignals(True)
            btn.setChecked(key == self._current)
            btn.setEnabled(key in self._open_tabs)
            btn.blockSignals(False)
        for key in self._tabs:
            page = self._page(key)
            if page is not None and key == self._current:
                self._stack.setCurrentWidget(page)

    def _page(self, key):
        for index in range(self._stack.count()):
            page = self._stack.widget(index)
            if page is not None and page.objectName().endswith(f"__{key}"):
                return page
        return None

    # ---- 页面容器（由引擎搬入/搬出） ----
    def add_page(self, key, widget):
        widget.setObjectName(f"layoutPage__{key}")
        self._stack.addWidget(widget)

    def remove_page(self, key):
        page = self._page(key)
        if page is None:
            return None
        self._stack.removeWidget(page)
        page.setObjectName("panelContainer")
        return page

    # ---- 折叠 ----
    def set_collapsed(self, collapsed, notify=True):
        collapsed = bool(collapsed)
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        rail = max(0, int(self.collapsed_width))
        for btn in self._buttons.values():
            btn.setVisible(not collapsed and btn.isEnabled())
        self._stack.setVisible(not collapsed)
        if collapsed:
            self.setMinimumWidth(rail)
            self.setMaximumWidth(rail)
        else:
            self.setMinimumWidth(self._min_width)
            self.setMaximumWidth(self._max_width)
        # rail=0 的皮肤（PotPlayer）收起后不保留竖向窄条：收起时立刻隐藏；
        # 展开的显示动作交给引擎（先加宽窗口再显示，否则视频列会被挤一帧）
        if rail <= 0 and collapsed:
            self.setVisible(False)
        if self._overlay:
            # 覆盖层宽度变化只改自己的几何，视频区不受影响
            self.resize(rail if collapsed else self._current_overlay_width(),
                        self.height())
        self._resize_handle.setVisible(self._overlay and not collapsed)
        self._position_handle()
        self._update_collapse_icon()
        if notify:
            self.collapse_changed.emit(collapsed)

    def _current_overlay_width(self):
        width = getattr(self, '_overlay_width', 0) or getattr(self, '_min_width', 320)
        return max(self._min_width, min(self._max_width, width))

    def set_overlay_width(self, width):
        self._overlay_width = width
        if self._overlay and not self._collapsed:
            self.resize(width, self.height())

    @property
    def collapsed(self):
        return self._collapsed

    @property
    def overlay_mode(self):
        return bool(self._overlay)

    def set_width_limits(self, min_width, max_width):
        self._min_width = min_width
        self._max_width = max_width
        if not self._collapsed:
            self.setMinimumWidth(min_width)
            self.setMaximumWidth(max_width)

    def showEvent(self, event):
        super().showEvent(event)
        if not hasattr(self, '_min_width'):
            self.set_width_limits(220, 560)


class LayoutNavRail(QWidget):
    """媒体中心式左侧图标导航栏（Jellyfin/Plex 的窄轨）。"""

    playlist_requested = Signal()
    epg_requested = Signal()
    settings_requested = Signal()
    fullscreen_requested = Signal()

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.setObjectName("layoutNavRail")
        self.setFixedWidth(52)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 8, 6, 8)
        layout.setSpacing(8)
        self._buttons = []
        for name, icon, signal, key, default in (
            ('playlist', 'list_view', self.playlist_requested, 'nav_channels', '频道'),
            ('epg', 'calendar', self.epg_requested, 'nav_guide', '节目单'),
            ('settings', 'settings', self.settings_requested, 'nav_settings', '设置'),
            ('fullscreen', 'fullscreen', self.fullscreen_requested, 'nav_fullscreen', '全屏'),
        ):
            btn = QToolButton()
            btn.setFixedSize(40, 40)
            btn.setToolTip(_tr(window, key, default))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            path = AppStyles.get_icon(icon, AppStyles.get_color('player_panel_text'), 20)
            if path:
                btn.setIcon(QIcon(path))
                btn.setIconSize(QSize(20, 20))
            else:
                btn.setText(default[:1])
            btn.clicked.connect(signal.emit)
            layout.addWidget(btn)
            self._buttons.append(btn)
        layout.addStretch(1)
        self.refresh_style()

    def refresh_style(self):
        c = AppStyles._get_colors()
        r = AppStyles._get_style_border_radius()
        self.setStyleSheet(
            f"QWidget#layoutNavRail {{"
            f" background-color: {c.get('player_panel', c.get('window', '#1e1e1e'))};"
            f" border-right: 1px solid {c.get('border_thin', c.get('mid', '#3a3a3a'))};"
            f" border-top-left-radius: {r}px; border-bottom-left-radius: {r}px;"
            f" }}"
        )
        for btn in self._buttons:
            btn.setStyleSheet(AppStyles.player_button_style())


class LayoutEngine(QObject):
    """把布局规格落到真实控件结构上。"""

    layout_theme_changed = Signal(str)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.spec: LayoutThemeSpec = get_layout_spec(LAYOUT_CLASSIC)
        self._initialized = False
        self._splitter = None
        self._sidebar = None
        self._nav_rail = None
        self._timeline = None
        self._tivimate_canvas = None
        self._top_nav = None
        self._card_band = None
        self._info_bar = None
        self._spectrum = None
        self.control_bar = None
        self.chrome = None
        self.skin = None
        # 皮肤注入过的控件 -> 注入前样式，切回 classic 时逐项还原
        self._skin_widget_styles = {}
        self._winamp_playlist_bar = None
        self._embedded = {}
        self._current_width = self.spec.sidebar_width
        # 窗口模式下侧栏为窗口增加的宽度；收起/切主题时按它精确缩回
        self._sidebar_extra = 0
        self._sidebar_overlay_active = False
        self._sidebar_setup = False
        self._pre_fullscreen_extra = 0
        self._window_filter_installed = False
        self._sidebar_sync_timer = QTimer(self)
        self._sidebar_sync_timer.setSingleShot(True)
        self._sidebar_sync_timer.setInterval(40)
        self._sidebar_sync_timer.timeout.connect(self._sync_sidebar_host)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self._persist_state)
        # 定宽定时器必须挂在引擎下：窗口销毁/测试关闭时可以显式停掉，
        # 避免回调再去访问已经析构的 splitter/sidebar。
        self._size_timer = QTimer(self)
        self._size_timer.setSingleShot(True)
        self._size_timer.setInterval(0)
        self._size_timer.timeout.connect(self._apply_splitter_sizes)
        self._size_timer_late = QTimer(self)
        self._size_timer_late.setSingleShot(True)
        self._size_timer_late.setInterval(120)
        self._size_timer_late.timeout.connect(self._apply_splitter_sizes)
        self._compact_timer = QTimer(self)
        self._compact_timer.setSingleShot(True)
        self._compact_timer.setInterval(0)
        self._compact_timer.timeout.connect(self.position_panels)
        self._compact_timer_late = QTimer(self)
        self._compact_timer_late.setSingleShot(True)
        self._compact_timer_late.setInterval(120)
        self._compact_timer_late.timeout.connect(self.position_panels)
        self._raise_timer = QTimer(self)
        self._raise_timer.setSingleShot(True)
        self._raise_timer.setInterval(0)
        self._raise_timer.timeout.connect(self._raise_overlays)
        self._shutdown = False
        self._theme_applied = False

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def initialize(self):
        if self._initialized:
            return
        self._initialized = True
        try:
            # 全屏切换只影响皮肤声明的全屏自动隐藏，窗口模式保持常驻
            self.window.installEventFilter(self)
        except RuntimeError:
            pass
        self._build_splitter()
        from ui.window_chrome import WindowChromeManager
        self.chrome = WindowChromeManager(self.window)
        self._force_native_chrome = False
        try:
            self._force_native_chrome = bool(self.window.config.load_chrome_override())
        except Exception:
            pass
        saved_theme = ''
        try:
            saved_theme = self.window.config.load_layout_theme_raw()
        except Exception as e:
            logger.debug(f"读取布局主题失败，使用经典布局: {e}")
        # `--theme classic`（或任意合法主题）只强制本次启动，不写回配置
        import os
        from ui.skin_registry import get_skin, selectable_theme_ids
        from ui.theme_startup import resolve_startup_theme
        # pop：只对本次进程生效，更新重启时不会把覆盖值带给新进程
        override = os.environ.pop('GUANGYU_STARTUP_THEME', '')
        theme_id, reason = resolve_startup_theme(
            saved_theme, override, selectable_theme_ids(), default=LAYOUT_CLASSIC)
        if reason == 'override':
            logger.info(f"启动参数指定布局主题 {theme_id}（本次启动，不写回配置）")
        elif reason == 'invalid-override':
            logger.warning(f"启动参数 --theme {override} 当前不可用，回退 classic")
        elif reason == 'invalid-saved':
            logger.warning(
                f"配置中的布局主题 {saved_theme!r} 当前不可用，已回退 classic 并修正配置")
            if get_skin(saved_theme) is None:
                # 皮肤包被删除/校验失败时给出可操作的提示，而不是只留一个坏 id
                from ui.skin_registry import skin_search_paths
                logger.warning(
                    f"皮肤 {saved_theme!r} 未加载（扫描目录: "
                    f"{', '.join(skin_search_paths())}），请检查 skin.json/样式/资源")
            try:
                self.window.config.save_layout_theme(LAYOUT_CLASSIC)
            except Exception as e:
                logger.debug(f"修正非法布局主题失败: {e}")
        self.apply_theme(theme_id, persist=False)
        if self.spec.id != theme_id:
            # 皮肤包损坏时 get_layout_spec 会回退 classic；把配置一起修正，
            # 避免每次启动都先尝试一个坏主题。
            logger.warning(f"布局主题 {theme_id!r} 已回退为 {self.spec.id!r}")
            try:
                self.window.config.save_layout_theme(self.spec.id)
            except Exception as e:
                logger.debug(f"修正回退后的布局主题失败: {e}")
        try:
            from ui.theme_manager import get_theme_manager
            get_theme_manager().theme_changed.connect(self._on_color_theme_changed)
        except Exception as e:
            logger.debug(f"布局主题订阅配色变更失败: {e}")

    def _build_splitter(self):
        w = self.window
        self._splitter = QSplitter(Qt.Orientation.Horizontal, w.central_widget)
        self._splitter.setObjectName("layoutSplitter")
        self._splitter.setChildrenCollapsible(False)
        self._splitter.setHandleWidth(5)
        self._splitter.setStyleSheet(self._splitter_style())

        host = getattr(w, 'video_host', None)
        if host is not None:
            w.top_layout.removeWidget(host)
            self._splitter.addWidget(host)
        self._ensure_sidebar()
        w.top_layout.addWidget(self._splitter, 1)
        self._splitter.splitterMoved.connect(self._on_splitter_moved)
        self._sidebar.hide()
        # 视频区尺寸会随布局主题变化，视频面/占位必须跟着撑满
        frame = getattr(w, 'video_frame', None)
        if frame is not None:
            frame.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self.window and event.type() == QEvent.Type.WindowStateChange:
            # WindowStateChange 早于状态真正生效，延后一拍再切换侧栏宿主
            self._sidebar_sync_timer.start()
            return super().eventFilter(obj, event)
        if event.type() == QEvent.Type.Resize and obj is getattr(self.window, 'video_frame', None):
            sync = getattr(self.window, '_sync_video_surface_geometry', None)
            if callable(sync):
                sync()
            if self.spec.uses_overlay_sidebar and \
                    self._sidebar_host_mode() == 'overlay':
                self._position_overlay_sidebar()
        return super().eventFilter(obj, event)

    def _splitter_style(self):
        c = AppStyles._get_colors()
        accent = c.get('accent', '#4a9eff')
        return (
            "QSplitter::handle { background: transparent; }"
            f"QSplitter::handle:hover {{ background: {accent}; }}"
            "QSplitter::handle:pressed { background: %s; }" % accent
        )

    # ------------------------------------------------------------------
    # 主题应用
    # ------------------------------------------------------------------
    @property
    def current_theme(self):
        return self.spec.id

    def panel_embedded(self, key) -> bool:
        return key in self._embedded

    def sidebar_visible(self) -> bool:
        return bool(self._sidebar is not None and self._sidebar.isVisible())

    def dock_visible(self, key) -> bool:
        """该面板在当前布局下是否仍以独立浮窗形态出现。

        侧栏页签/底部时间轴会接管节目单，直接 show() 浮窗会出现两份面板。
        """
        if key in self._embedded:
            return False
        if key == 'epg' and self.spec.epg_form in (
                EPG_FORM_TAB, EPG_FORM_TIMELINE, EPG_FORM_MAIN_TIMELINE):
            return False
        return True

    def is_compact_control(self) -> bool:
        return self.spec.control_density == CONTROL_COMPACT

    def apply_theme(self, theme_id, persist=True):
        spec = get_layout_spec(theme_id)
        # 菜单可读性兜底：当前调色板连安全黑白都达不到 4.5:1 时，
        # 不冒险套新皮肤，直接回退 classic 并说明原因。
        try:
            if not AppStyles.menu_contrast_ok():
                logger.warning(
                    f"菜单对比度校验失败（layout={theme_id}, "
                    f"color_mode={AppStyles._get_effective_color_mode()}, "
                    f"style={AppStyles._visual_style}），回退 classic")
                spec = get_layout_spec(LAYOUT_CLASSIC)
        except Exception as e:
            logger.debug(f"菜单对比度校验异常，继续使用当前主题: {e}")
        if not self._initialized:
            self.spec = spec
            return
        # 先按旧主题保存它自己的 EPG 宽度，再拆壳；新主题只读自己的宽度，
        # 避免 classic 继承 mediacenter/tivimate 等主题的历史宽度。
        if self._theme_applied:
            self._persist_epg_width()
        try:
            self._teardown()
            self.spec = spec
            self._setup()
        except Exception as e:
            logger.error(f"应用布局主题 {theme_id} 失败，回退经典布局: {e}", exc_info=True)
            self._teardown()
            self.spec = get_layout_spec(LAYOUT_CLASSIC)
            self._setup()
        self._theme_applied = True
        if persist:
            try:
                self.window.config.save_layout_theme(self.spec.id)
            except Exception as e:
                logger.debug(f"保存布局主题失败: {e}")
            self._persist_state()
            if self.spec.compact_window or getattr(self.spec, 'video_size', ()):
                self._apply_compact_window(self.spec.compact_window)
            # 显式切换布局主题时套用该主题建议的配色（如 PotPlayer 的深色中性），
            # 只在主动切换时生效一次，不覆盖重启后用户自行调整的配色。
            preferred = self.spec.preferred_color_mode
            if preferred:
                try:
                    from ui.theme_manager import get_theme_manager
                    if get_theme_manager().get_color_mode() != preferred:
                        self.window.set_color_mode(preferred)
                except Exception as e:
                    logger.debug(f"套用布局主题建议配色失败: {e}")
            # 配色切换会重刷窗口级 QSS，皮肤样式需要最后再落一次
            self._apply_skin()
        self.layout_theme_changed.emit(self.spec.id)

    def _teardown(self):
        """完整拆除上一套皮肤：移出布局 → hide → 清引用 → deleteLater。

        只 hide 不销毁时，Windows 上的原生/覆盖控件或残留容器可能继续
        拦截鼠标；这里强制整壳重建，避免旧壳盖在新壳上。
        """
        # 先撤掉窗口模式为侧栏加的宽度，再拆控件，避免旧壳消失后窗口仍偏宽
        self._release_sidebar_window_width()
        for key in list(self._embedded):
            try:
                self._detach_panel(key)
            except Exception as e:
                logger.debug(f"拆出侧栏面板 {key} 失败: {e}")
        self._embedded.clear()
        for step in (self._teardown_main_timeline, self._teardown_control_bar,
                     self._teardown_winamp_playlist):
            try:
                step()
            except Exception as e:
                logger.debug(f"拆壳步骤 {getattr(step, '__name__', step)} 失败: {e}")
        for attr in ('_top_nav', '_card_band', '_info_bar', '_spectrum',
                     '_timeline', '_nav_rail', '_tivimate_canvas', '_sidebar'):
            widget = getattr(self, attr, None)
            setattr(self, attr, None)
            self._destroy_widget(widget)
        # 兜底：按 objectName 清掉任何没有被引用到的旧皮肤控件
        self._sweep_stale_shell()
        try:
            self.window.panel_vis.clear_panel_handlers()
        except Exception:
            pass
        try:
            self.window.set_control_bar_density(False)
        except Exception:
            pass
        # 真正处理 DeferredDelete，确保下一套壳构建时旧壳已经不存在
        self._flush_deferred_deletes()

    def _destroy_widget(self, widget):
        if widget is None:
            return
        try:
            for layout in (getattr(self.window, 'content_layout', None),
                           getattr(self.window, 'top_layout', None)):
                if layout is not None and layout.indexOf(widget) >= 0:
                    layout.removeWidget(widget)
            if self._splitter is not None and self._splitter.indexOf(widget) >= 0:
                widget.setParent(None)
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        except RuntimeError:
            pass
        except Exception as e:
            logger.debug(f"销毁旧皮肤控件失败: {e}")

    def _sweep_stale_shell(self):
        """旧壳引用丢失时的兜底清理：按 objectName 找残留并销毁。"""
        names = {'layoutTopNav', 'layoutCardBand', 'layoutInfoBar',
                 'spectrumPlaceholder', 'epgTimelineStrip', 'tivimateCanvas',
                 'themeControlBar', 'layoutNavRail', 'layoutSidebar'}
        try:
            for widget in self.window.central_widget.findChildren(QWidget):
                if widget.objectName() in names:
                    self._destroy_widget(widget)
        except RuntimeError:
            pass
        except Exception as e:
            logger.debug(f"清理残留皮肤控件失败: {e}")

    @staticmethod
    def _flush_deferred_deletes():
        try:
            from PySide6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        except Exception:
            pass

    def _ensure_sidebar(self):
        if self._sidebar is not None:
            return self._sidebar
        sidebar = LayoutSidebar(self.window, self._splitter)
        # 皮肤可声明收起时保留的窄条宽度（0 = 收起后整条侧栏隐藏）
        sidebar.collapsed_width = int(getattr(
            self.spec, 'sidebar_collapsed_width', LayoutSidebar.COLLAPSED_WIDTH))
        sidebar.tab_requested.connect(self._on_tab_requested)
        sidebar.collapse_changed.connect(self._on_collapse_changed)
        sidebar.width_changed.connect(self._on_overlay_width_changed)
        sidebar.width_committed.connect(self._on_overlay_width_changed)
        self._splitter.addWidget(sidebar)
        sidebar.hide()
        self._sidebar = sidebar
        return sidebar

    def _setup(self):
        w = self.window
        spec = self.spec
        # 皮肤上下文必须先于标题栏/控制条/侧栏创建，它们按当前皮肤取 QSS
        try:
            from ui.skin_registry import set_active_skin
            set_active_skin(spec.skin_id)
        except Exception as e:
            logger.debug(f"设置活动皮肤失败: {e}")
        w.set_control_bar_density(spec.control_density == CONTROL_COMPACT)
        if not self._window_filter_installed:
            try:
                w.installEventFilter(self)
                self._window_filter_installed = True
            except RuntimeError:
                pass
        # 中央视频区必须可聚焦、可点击；启动画面只是装饰，不能挡鼠标
        frame = getattr(w, 'video_frame', None)
        if frame is not None:
            try:
                frame.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
            except RuntimeError:
                pass
        placeholder = getattr(w, 'video_placeholder', None)
        if placeholder is not None:
            try:
                placeholder.setAttribute(
                    Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            except RuntimeError:
                pass

        if spec.uses_sidebar:
            self._setup_sidebar()
        else:
            self._ensure_video_host_in_splitter()
            self._splitter.setSizes([max(1, self._splitter.width()), 0])
            if spec.sidebar_mode == SIDEBAR_FLOATING:
                # 浮动主题也要按规格决定播放列表抽屉宽度
                dock = getattr(w, 'playlist_dock', None)
                if dock is not None:
                    try:
                        dock.setFixedWidth(spec.sidebar_width)
                    except Exception:
                        pass

        if spec.top_nav:
            self._setup_top_nav()
        if spec.card_band:
            self._setup_card_band()
        if spec.nav_rail:
            self._ensure_nav_rail()
        if spec.info_bar:
            self._setup_info_bar()
        if spec.spectrum:
            self._setup_spectrum()

        if spec.epg_form == EPG_FORM_MAIN_TIMELINE:
            self._setup_main_timeline()
        elif spec.epg_form == EPG_FORM_TIMELINE:
            self._setup_timeline()
        elif spec.epg_form == EPG_FORM_OVERLAY:
            self._setup_overlay()

        self._setup_control_bar()
        self._apply_panel_defaults()
        if spec.uses_sidebar and self._sidebar is not None:
            # 默认面板可能在 setup 之后才被打开，最后再落一次默认页签，
            # 避免启动页签取决于面板可见性的打开顺序。
            default_tab = spec.sidebar_default_tab or spec.sidebar_tabs[0]
            self._sidebar.set_current(default_tab)
        if spec.epg_form == EPG_FORM_DOCK:
            # 每套主题用自己的 EPG 宽度，并在启动/切换时 clamp
            self._apply_epg_width_for_theme(spec.id)
        if spec.id == 'winamp':
            self._setup_winamp_playlist()
        if self.chrome is not None:
            self.chrome.apply(spec, force_native=self._force_native_chrome)
        self._sync_native_chrome_action()
        # 皮肤包样式最后落一次：窗口底、面板容器与面板内控件
        self._apply_skin()

        # 结构变化后按当前状态同步一次菜单勾选，再重排浮层
        try:
            w._sync_panel_actions()
        except Exception:
            pass
        w.update_floating_position()
        # 原生子窗口要等 show 之后才真正创建，下一拍再置顶
        self._raise_timer.start()

    def _setup_sidebar(self):
        w = self.window
        spec = self.spec
        sidebar = self._ensure_sidebar()
        sidebar.set_accent(spec.accent)
        sidebar.set_width_limits(spec.sidebar_min_width, spec.sidebar_max_width)
        sidebar.configure(spec.sidebar_tabs)
        for key in spec.sidebar_tabs:
            self._attach_panel(key)

        open_tabs = {k for k in spec.sidebar_tabs if w.panel_vis.get_visible(k)}
        if not open_tabs:
            open_tabs = {spec.sidebar_tabs[0]}
        current = spec.sidebar_default_tab or spec.sidebar_tabs[0]
        if current not in open_tabs:
            current = next(iter(open_tabs))

        width, collapsed = self._load_state()
        self._current_width = spec.clamp_width(width if width is not None else spec.sidebar_width)
        sidebar.set_overlay_width(self._current_width)
        sidebar.update_open_tabs(open_tabs)
        sidebar.set_current(current)
        if spec.uses_overlay_sidebar:
            # 先进入右侧列模式，避免 set_collapsed 触发的同步在 splitter 里加宽一次
            sidebar.set_overlay_mode(True, native=False)
            self._sidebar_extra = 0
            self._sidebar_overlay_active = False
        self._sidebar_setup = True
        sidebar.set_collapsed(bool(collapsed))
        self._sidebar_setup = False
        if spec.uses_overlay_sidebar:
            # 窗口模式：侧栏是新增的右侧列，窗口按侧栏宽度加宽，视频几何不变；
            # 全屏/最大化：改为覆盖在视频右侧，不动窗口几何。
            self._sync_sidebar_host()
            self._ensure_video_host_in_splitter()
        else:
            # 固定侧栏：侧栏在左（TiviMate）时插到视频前面，右侧主题仍放在末尾
            sidebar.set_overlay_mode(False)
            if sidebar.parent() is not self._splitter:
                sidebar.setParent(None)
            if spec.sidebar_side == 'left':
                self._splitter.insertWidget(0, sidebar)
            else:
                self._splitter.addWidget(sidebar)
            self._ensure_video_host_in_splitter()
        # rail=0 的皮肤收起后整条侧栏不显示，不能被这里的 show() 重新拉出来
        if not (sidebar.collapsed and int(sidebar.collapsed_width) <= 0):
            sidebar.show()

        for key in spec.sidebar_tabs:
            w.panel_vis.set_panel_handler(key, self._make_sidebar_handler(key))
        self._apply_splitter_sizes()
        self._schedule_apply_sizes()

    def _setup_timeline(self):
        w = self.window
        timeline = self._ensure_timeline()
        # 时间轴形态下不再使用左侧节目单浮窗，否则两份节目单会同时占屏
        dock = getattr(w, 'epg_dock', None)
        if dock is not None:
            dock.hide()
        visible = w.panel_vis.get_visible('epg')
        timeline.setVisible(visible)
        if visible:
            timeline.refresh()
            timeline.raise_()
        w.panel_vis.set_panel_handler('epg', self._on_epg_visibility)

    def _setup_overlay(self):
        # 极简主题沿用节目单面板，只把它重新定位成视频区覆盖卡片
        self.window.panel_vis.clear_panel_handlers()
        dock = getattr(self.window, 'epg_dock', None)
        if dock is not None:
            self._release_dock_size_limits(dock)
            if self.window.panel_vis.get_visible('epg'):
                dock.show()
            else:
                dock.hide()

    @staticmethod
    def _release_dock_size_limits(dock):
        """浮窗定位逻辑会给侧栏 dock 上固定宽/最小高，覆盖卡片形态需要先解除。"""
        try:
            dock.setMinimumWidth(0)
            dock.setMaximumWidth(16777215)
            dock.setMinimumHeight(0)
            dock.setMaximumHeight(16777215)
        except Exception:
            pass

    def _ensure_video_host_in_splitter(self):
        """保证视频宿主在横向 splitter 内，且位于侧栏的另一侧。"""
        host = getattr(self.window, 'video_host', None)
        if host is None or self._splitter is None:
            return
        index = 0
        if self._sidebar is not None and self.spec.sidebar_side == 'left' \
                and self._sidebar.parent() is self._splitter:
            index = self._splitter.indexOf(self._sidebar) + 1
        if host.parent() is not self._splitter:
            host.setParent(None)
        self._splitter.insertWidget(index, host)

    # ------------------------------------------------------------------
    # TiviMate：主区多频道时间轴 + 顶部小窗视频
    # ------------------------------------------------------------------
    def _ensure_tivimate_canvas(self):
        if self._tivimate_canvas is None:
            self._tivimate_canvas = QWidget(self.window.central_widget)
            self._tivimate_canvas.setObjectName("tivimateCanvas")
            self._tivimate_canvas.setMouseTracking(True)
            self._tivimate_canvas.installEventFilter(self)
        return self._tivimate_canvas

    def _setup_main_timeline(self):
        w = self.window
        from ui.epg_timeline_strip import MODE_MULTI
        timeline = self._ensure_timeline()
        timeline.set_mode(MODE_MULTI)
        canvas = self._ensure_tivimate_canvas()
        host = getattr(w, 'video_host', None)
        if host is not None and host.parent() is not canvas:
            host.setParent(None)
            host.setParent(canvas)
        if timeline.parent() is not canvas:
            timeline.setParent(None)
            timeline.setParent(canvas)
        if canvas.parent() is not self._splitter:
            canvas.setParent(None)
            self._splitter.addWidget(canvas)
        canvas.show()
        dock = getattr(w, 'epg_dock', None)
        if dock is not None:
            dock.hide()
        visible = w.panel_vis.get_visible('epg')
        timeline.setVisible(visible)
        if visible:
            timeline.refresh()
        w.panel_vis.set_panel_handler('epg', self._on_main_epg_visibility)
        self._schedule_apply_sizes()
        self.position_panels()

    def _teardown_main_timeline(self):
        if self._tivimate_canvas is None:
            return
        if self._timeline is not None:
            from ui.epg_timeline_strip import MODE_OVERLAY
            if self._timeline.parent() is self._tivimate_canvas:
                self._timeline.setParent(None)
            self._timeline.set_mode(MODE_OVERLAY)
        host = getattr(self.window, 'video_host', None)
        if host is not None and host.parent() is self._tivimate_canvas:
            host.setParent(None)
            self._splitter.insertWidget(0, host)
        if self._tivimate_canvas.parent() is self._splitter:
            self._tivimate_canvas.setParent(None)
        self._tivimate_canvas.hide()

    def _on_main_epg_visibility(self, visible):
        if self._timeline is not None:
            self._timeline.setVisible(bool(visible))
            if visible:
                self._timeline.refresh()
                self._timeline.raise_()
        self.position_panels()
        self.window.update_floating_position()

    # ------------------------------------------------------------------
    # 皮肤包：窗口底 / 面板容器 / 面板内控件
    # ------------------------------------------------------------------
    def _skin_apply_style(self, widget, qss):
        """记录控件原样式后注入皮肤 QSS，切回 classic 时能精确还原。"""
        if widget is None or not qss:
            return
        try:
            if widget not in self._skin_widget_styles:
                self._skin_widget_styles[widget] = widget.styleSheet()
            widget.setStyleSheet(qss)
        except RuntimeError:
            pass

    def _restore_skin_styles(self):
        for widget, old_qss in list(self._skin_widget_styles.items()):
            try:
                widget.setStyleSheet(old_qss)
            except RuntimeError:
                pass
        self._skin_widget_styles.clear()

    def _panel_container(self, key):
        """面板容器：侧栏页签形态下容器已从 dock 搬进 QStackedWidget。"""
        entry = self._embedded.get(key)
        if entry is not None:
            return entry[1]
        dock, container = self._dock_and_container(key)
        return container

    def _apply_skin(self):
        """把皮肤包样式落到窗口底、面板容器和面板内控件。

        结构（侧栏/控制条/外壳）由 _setup 负责；这里只管样式，确保换皮肤时
        列表、页签、滚动条、输入框不会残留默认浅色控件。
        """
        from ui.skin_registry import get_skin
        w = self.window
        self._restore_skin_styles()
        skin = get_skin(self.spec.skin_id) if self.spec.skin_id else None
        self.skin = skin
        palette = {}
        try:
            palette = AppStyles._get_colors()
        except Exception:
            pass
        if skin is None:
            # classic：还原框架样式，避免上一套皮肤的深色底留在面板上
            self._skin_apply_style(
                getattr(w, 'central_widget', None),
                AppStyles.player_background_style())
            for key in ('playlist', 'epg', 'floating'):
                self._skin_apply_style(
                    self._panel_container(key), AppStyles.player_panel_style())
            self._apply_skin_list_options(palette)
            return

        window_qss = skin.render('window', palette)
        if window_qss:
            self._skin_apply_style(getattr(w, 'central_widget', None), window_qss)
        panel_qss = skin.render('panel', palette)
        if panel_qss:
            for key in ('playlist', 'epg', 'floating'):
                container = self._panel_container(key)
                if container is None:
                    continue
                self._skin_apply_style(container, panel_qss)
                dock, _ = self._dock_and_container(key)
                if dock is not None:
                    self._skin_apply_style(dock, panel_qss)
                self._style_panel_children(container, panel_qss)
        self._apply_skin_list_options(palette)
        logger.debug(f"皮肤 {skin.id} 样式已应用（{skin.path}）")

    def _style_panel_children(self, container, qss):
        """面板内的列表/表格/页签/滚动区/输入框逐个套皮肤样式。

        Qt 子控件自己的样式表优先级高于父级级联，只给容器设 QSS 时这些
        控件会继续用之前主题留下的浅色样式。
        """
        from PySide6.QtWidgets import (
            QAbstractScrollArea, QComboBox, QLineEdit, QListWidget, QPushButton,
            QTabWidget, QToolButton, QTableView, QTableWidget,
        )
        types = (QListWidget, QTableView, QTableWidget, QTabWidget,
                 QAbstractScrollArea, QLineEdit, QComboBox, QPushButton,
                 QToolButton)
        try:
            children = container.findChildren(QWidget)
        except RuntimeError:
            return
        for child in children:
            if isinstance(child, types):
                self._skin_apply_style(child, qss)

    def _apply_skin_list_options(self, palette):
        """把皮肤的列表参数落到各频道列表，并重建已装饰的可见行。"""
        from ui.skin_registry import skin_list_options
        w = self.window
        opts = skin_list_options(w) if self.skin is not None else {}
        list_qss = ''
        if self.skin is not None:
            list_qss = self.skin.render('list', palette)
        names = ('sub_channel_list', 'local_channel_list',
                 'fav_channel_list', 'history_channel_list')
        for name in names:
            list_widget = getattr(w, name, None)
            if list_widget is None:
                continue
            if opts:
                list_widget._skin_row_height = int(opts.get('row_height') or 0)
                list_widget._skin_detail_row_height = int(
                    opts.get('detail_row_height') or 0)
                list_widget._skin_logo_size = tuple(opts.get('logo_size') or ())
                list_widget._skin_detail_logo_size = tuple(
                    opts.get('detail_logo_size') or ())
                list_widget._skin_show_number = bool(opts.get('show_number'))
            else:
                for attr in ('_skin_row_height', '_skin_detail_row_height'):
                    setattr(list_widget, attr, 0)
                for attr in ('_skin_logo_size', '_skin_detail_logo_size'):
                    setattr(list_widget, attr, ())
                list_widget._skin_show_number = False
            self._refresh_channel_rows(list_widget, opts)
            if list_qss:
                try:
                    children = list_widget.findChildren(QWidget)
                except RuntimeError:
                    children = []
                for child in children:
                    if child.objectName() in (
                            'channel_row', 'channel_list_name',
                            'channel_number', 'channel_detail_subtitle'):
                        self._skin_apply_style(child, list_qss)

    def _refresh_channel_rows(self, list_widget, opts):
        """皮肤行高/台标/频道号变化后重建可见行，避免旧尺寸残留。"""
        state = getattr(list_widget, '_channel_render', None)
        if not state:
            return
        controller = getattr(self.window, 'channel_ctrl', None)
        try:
            from PySide6.QtWidgets import QListWidget
            if list_widget.viewMode() == QListWidget.ViewMode.IconMode:
                if controller is not None:
                    controller.refresh_item_metrics(list_widget)
                return
        except RuntimeError:
            return
        try:
            from ui.typography import text_factor
        except Exception:
            text_factor = lambda: 1.0
        is_detail = bool(getattr(list_widget, '_channel_view_detail', False))
        row_h = int(opts.get('detail_row_height' if is_detail else 'row_height') or 0)
        if row_h <= 0:
            row_h = int(state.get('base_row_h') or (62 if is_detail else 46))
        scale = float(state.get('ui_scale') or 1.0)
        row_h = int(round(row_h * scale * max(1.0, text_factor())))
        state['row_h'] = row_h
        try:
            for index in range(list_widget.count()):
                item = list_widget.item(index)
                if item is None:
                    continue
                item.setSizeHint(QSize(0, row_h))
                if list_widget.itemWidget(item) is not None:
                    list_widget.removeItemWidget(item)
                    display_name = item.data(Qt.ItemDataRole.UserRole + 1)
                    if display_name:
                        item.setText(display_name)
        except RuntimeError:
            return
        if controller is not None:
            try:
                controller.decorate_visible_rows(list_widget)
            except Exception as e:
                logger.debug(f"皮肤切换后重建频道行失败: {e}")

    # ------------------------------------------------------------------
    # 主题控制条 / 窗口外壳
    # ------------------------------------------------------------------
    def eventFilter(self, obj, event):
        if obj is self.window and event.type() == QEvent.Type.WindowStateChange:
            self._sync_control_bar_fullscreen()
        return super().eventFilter(obj, event)

    def _sync_control_bar_fullscreen(self):
        if self.control_bar is None:
            return
        active = bool(getattr(self.window, 'is_fullscreen', False)
                      or self.window.isFullScreen())
        try:
            self.control_bar.set_fullscreen_active(active)
        except RuntimeError:
            pass

    def _setup_control_bar(self):
        w = self.window
        spec = self.spec
        style = spec.control_style
        dock = getattr(w, 'floating_dock', None)
        if style == 'floating':
            w._floating_control_suppressed = False
            w._last_control_panel_h = 0
            # 主题自带控制条期间旧底栏被隐藏，切回经典要按用户选择恢复
            if dock is not None and w.panel_vis.get_visible('floating'):
                dock.show()
            return
        w._floating_control_suppressed = True
        if dock is not None:
            dock.hide()
        from ui.theme_control_bar import ThemeControlBar
        height = spec.control_height or {
            'embedded': 46, 'embedded_potplayer': 38,
            'embedded_combined': 70, 'embedded_bevel': 56}.get(style, 46)
        bar = ThemeControlBar(
            w, style, height, spec.accent,
            icon_size=spec.control_icon_size,
            button_size=spec.control_button_size,
            fs_autohide=spec.control_fullscreen_autohide,
            autohide_ms=spec.control_autohide_ms,
            control_order=spec.control_order,
            spacing=spec.control_spacing,
            margins=spec.control_margins,
            progress=spec.control_progress,
            seek_height=spec.control_seek_height,
            volume_width=spec.control_volume_width,
            icon_color=spec.control_icon_color,
            panel_icon_color=spec.control_panel_icon_color,
            panel_side=spec.control_panel_side)
        bar.attach_controls()
        if style.startswith('embedded'):
            # 固定常驻在视频下方，不参与鼠标显隐；有右侧列的主题要收进视频列
            host = self._control_bar_host_layout()
            if host is not None:
                host.addWidget(bar)
        else:
            bar.setParent(w.central_widget)
            for target in (w.central_widget, w.video_frame):
                if target is not None:
                    target.installEventFilter(bar)
        bar.show()
        bar.refresh_style()
        self.control_bar = bar
        # 嵌入底栏会真实占用窗口高度，浮层定位要避开；覆盖式底栏不动浮层
        w._last_control_panel_h = height if style.startswith('embedded') else 0
        self._sync_control_bar_fullscreen()

    def _control_bar_host_layout(self):
        """嵌入底栏放在哪个布局里。

        PotPlayer 这类「侧栏是右侧列」的主题：底栏收进视频列容器 video_host，
        侧栏才能从顶部一直到底，底栏宽度自动等于视频列宽（展开/收起/切页签/
        全屏都由布局同步，不会残留旧宽度）。其它主题仍贴窗口内容区底部。
        """
        w = self.window
        if self.spec.uses_overlay_sidebar:
            host = getattr(w, 'video_host', None)
            layout = host.layout() if host is not None else None
            if layout is not None:
                return layout
        return getattr(w, 'content_layout', None)

    def _teardown_control_bar(self):
        bar = self.control_bar
        self.control_bar = None
        if bar is None:
            return
        try:
            bar.detach_controls()
        except Exception as e:
            logger.debug(f"还原控制行失败: {e}")
        try:
            candidates = [self.window.content_layout]
            host = getattr(self.window, 'video_host', None)
            if host is not None and host.layout() is not None:
                candidates.append(host.layout())
            for layout in candidates:
                if layout is not None and layout.indexOf(bar) >= 0:
                    layout.removeWidget(bar)
        except Exception:
            pass
        bar.hide()
        bar.setParent(None)
        bar.deleteLater()

    def epg_width_limits(self):
        return epg_width_limits(self.window.width())

    def _persist_epg_width(self):
        """退出某主题前保存它自己的 EPG 宽度（只存当前可见且合法的值）。"""
        dock = getattr(self.window, 'epg_dock', None)
        if dock is None:
            return
        try:
            if not dock.isVisible() or dock.width() <= 0:
                return
            width = clamp_epg_width(dock.width(), self.window.width())
            self.window.config.save_layout_epg_width(self.spec.id, width)
        except Exception as e:
            logger.debug(f"保存 EPG 宽度失败: {e}")

    def _apply_epg_width_for_theme(self, theme_id):
        """应用主题自己的 EPG 宽度；非法历史值丢弃并写日志。

        classic 允许读取旧版全局 epg_width 做一次迁移，其他主题不读，
        避免把 classic/其他皮肤的历史宽度带进来。
        """
        dock = getattr(self.window, 'epg_dock', None)
        if dock is None:
            return
        min_w, max_w, default_w = self.epg_width_limits()
        saved = None
        source = 'theme'
        try:
            saved = self.window.config.load_layout_epg_width(theme_id)
            if saved is None and theme_id == LAYOUT_CLASSIC:
                source = 'legacy'
                legacy = self.window.config.load_ui_settings(
                    {'epg_width': default_w}).get('epg_width', default_w)
                try:
                    saved = int(legacy)
                except (TypeError, ValueError):
                    saved = None
        except Exception as e:
            logger.debug(f"读取 EPG 宽度失败: {e}")
        width = saved
        legacy_cleanup = False
        if width is None:
            width = default_w
        elif width <= 0 or width < min_w or width > max_w:
            logger.warning(
                f"EPG 宽度 {width} 超出 [{min_w}, {max_w}]（theme={theme_id}, "
                f"source={source}），已回退默认 {default_w} 并修正配置")
            legacy_cleanup = source == 'legacy'
            width = default_w
        else:
            width = int(width)
        if source == 'legacy' and saved != width:
            legacy_cleanup = True
        try:
            dock.setMinimumWidth(min_w)
            dock.setMaximumWidth(max_w)
            dock.resize(width, dock.height())
            self.window.config.save_layout_epg_width(theme_id, width)
            if legacy_cleanup:
                # 只修正非法的旧全局 epg_width，不动其他布局配置
                self.window.config.save_ui_settings({'epg_width': width})
            logger.info(
                f"EPG 宽度: theme={theme_id} source={source} saved={saved} "
                f"applied={width} range=[{min_w},{max_w}] window={self.window.width()}")
        except Exception as e:
            logger.debug(f"应用 EPG 宽度失败: {e}")

    def apply_panel_defaults(self):
        """关闭主题要求默认收起的面板。

        除了按可见性状态走一遍，还要显式隐藏 dock：窗口换边框时会触发
        showEvent，旧的「恢复上次面板可见性」逻辑可能已经把 dock 重新
        show 出来，只改状态会留下一个孤立的浮窗（Kodi 的双底栏/多余浮窗）。
        """
        dock_map = {'playlist': 'playlist_dock', 'epg': 'epg_dock'}
        for panel in self.spec.panels_default_open:
            try:
                self.window.panel_vis.set_visible(panel, True)
            except Exception as e:
                logger.debug(f"打开主题默认面板 {panel} 失败: {e}")
        for panel in self.spec.panels_default_closed:
            try:
                self.window.panel_vis.set_visible(panel, False)
                dock = getattr(self.window, dock_map.get(panel, ''), None)
                if dock is not None and dock.isVisible():
                    dock.hide()
            except Exception as e:
                logger.debug(f"关闭主题默认面板 {panel} 失败: {e}")

    def _apply_panel_defaults(self):
        self.apply_panel_defaults()

    def _setup_winamp_playlist(self):
        w = self.window
        w.panel_vis.set_visible('playlist', True)
        dock = getattr(w, 'playlist_dock', None)
        if dock is None:
            return
        dock.setWindowTitle("播放列表")
        container = dock.widget()
        if container is None or self._winamp_playlist_bar is not None:
            return
        bar = QFrame(container)
        bar.setObjectName("winampPlaylistTitleBar")
        bar.setFixedHeight(26)
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 0, 4, 0)
        row.setSpacing(4)
        label = QLabel("WINAMP · 播放列表")
        label.setObjectName("winampPlaylistTitle")
        row.addWidget(label)
        row.addStretch(1)
        close_btn = QToolButton()
        close_btn.setText("✕")
        close_btn.setFixedSize(20, 20)
        close_btn.clicked.connect(lambda: w.panel_vis.set_visible('playlist', False))
        row.addWidget(close_btn)
        layout = container.layout()
        if layout is not None:
            layout.insertWidget(0, bar)
        accent = self.spec.accent or '#39ff6a'
        bar.setStyleSheet(
            "QFrame#winampPlaylistTitleBar {"
            f" background-color: #101010; border-bottom: 2px solid {accent};"
            "}"
            "QLabel#winampPlaylistTitle {"
            f" color: {accent}; font-size: 11px; font-weight: 700;"
            "}"
            "QToolButton { color: #cfcfcf; background: transparent; border: none; }"
            "QToolButton:hover { color: #ffffff; }"
        )
        self._winamp_playlist_bar = (container, bar)

    def _teardown_winamp_playlist(self):
        entry = self._winamp_playlist_bar
        self._winamp_playlist_bar = None
        if entry is None:
            return
        container, bar = entry
        try:
            layout = container.layout()
            if layout is not None:
                layout.removeWidget(bar)
            bar.deleteLater()
        except RuntimeError:
            pass

    def set_native_chrome(self, enabled):
        """兼容模式：强制原生窗口外壳，异常时可一键切回。"""
        self._force_native_chrome = bool(enabled)
        try:
            self.window.config.save_chrome_override(self._force_native_chrome)
        except Exception as e:
            logger.debug(f"保存窗口外壳兼容开关失败: {e}")
        if self.chrome is not None:
            self.chrome.apply(self.spec, force_native=self._force_native_chrome)
        self._sync_native_chrome_action()
        self.window.update_floating_position()

    def _sync_native_chrome_action(self):
        action = getattr(self.window, '_native_chrome_action', None)
        if action is None:
            return
        action.blockSignals(True)
        action.setChecked(bool(getattr(self, '_force_native_chrome', False)))
        action.blockSignals(False)

    # ------------------------------------------------------------------
    # Kodi：顶部导航 + 卡片带 + 底部信息条
    # ------------------------------------------------------------------
    def _setup_top_nav(self):
        w = self.window
        if self._top_nav is None:
            from ui.layout_widgets import LayoutTopNav
            nav = LayoutTopNav(w, w.central_widget)
            nav.channels_requested.connect(lambda: self._show_panel('playlist'))
            nav.guide_requested.connect(lambda: self._show_panel('epg'))
            nav.settings_requested.connect(lambda: w.player_settings())
            nav.fullscreen_requested.connect(
                lambda: w.toggle_fullscreen() if hasattr(w, 'toggle_fullscreen') else None)
            nav.menu_requested.connect(
                lambda: self.chrome.show_app_menu(nav.menu_button) if self.chrome else None)
            self._top_nav = nav
        if w.content_layout.indexOf(self._top_nav) < 0:
            w.content_layout.insertWidget(0, self._top_nav)
        else:
            w.content_layout.removeWidget(self._top_nav)
            w.content_layout.insertWidget(0, self._top_nav)
        self._top_nav.show()
        self._top_nav.refresh_style()

    def _setup_card_band(self):
        w = self.window
        if self._card_band is None:
            from ui.layout_widgets import LayoutCardBand
            band = LayoutCardBand(w, w.central_widget)
            band.channel_activated.connect(self._play_channel)
            self._card_band = band
        index = 1 if self._top_nav is not None and self._top_nav.isVisible() else 0
        if w.content_layout.indexOf(self._card_band) < 0:
            w.content_layout.insertWidget(index, self._card_band)
        else:
            w.content_layout.removeWidget(self._card_band)
            w.content_layout.insertWidget(index, self._card_band)
        self._populate_card_band()
        self._card_band.show()
        self._card_band.refresh_style()

    def _populate_card_band(self):
        if self._card_band is None:
            return
        try:
            channels = list(getattr(self.window.channel_model, 'channels', []) or [])[:10]
        except Exception:
            channels = []
        current = getattr(self.window, 'current_channel', None) or {}
        self._card_band.set_channels(channels, current.get('name', ''))

    def _play_channel(self, channel):
        try:
            self.window.play_channel(channel)
        except Exception as e:
            logger.debug(f"卡片带切换频道失败: {e}")

    def _setup_info_bar(self):
        w = self.window
        if self._info_bar is None:
            from ui.layout_widgets import LayoutInfoBar
            self._info_bar = LayoutInfoBar(w, w.video_frame)
        self._info_bar.update_info()
        self._info_bar.show()
        self._info_bar.raise_()
        self._info_bar.refresh_style()

    def _setup_spectrum(self):
        w = self.window
        if self._spectrum is None:
            from ui.layout_widgets import SpectrumPlaceholder
            self._spectrum = SpectrumPlaceholder(w, w.video_frame)
        self._spectrum.show()
        self._spectrum.raise_()

    def _video_chrome_height(self):
        """视频区之外的高度：自绘标题栏 + 底栏。取实际控件高度，底栏改高自动跟上。"""
        title_h = 0
        title = getattr(getattr(self, 'chrome', None), 'titlebar', None)
        if title is not None:
            title_h = max(0, title.height())
        if not title_h:
            title_h = int(self.spec.titlebar_height or 0)
        bar_h = 0
        if self.control_bar is not None:
            bar_h = max(0, self.control_bar.height())
        if not bar_h:
            bar_h = int(self.spec.control_height or 0)
        return title_h + bar_h

    def _default_window_size(self, fallback=None):
        """主题默认窗口尺寸（整窗）。

        皮肤声明了 window.video_size 时按「视频区 + 标题栏 + 底栏」实时推算，
        避免把底栏/标题栏算漏；否则沿用旧的 compact_window（整窗尺寸）。
        """
        extra = int(self._sidebar_extra or 0)
        video = tuple(getattr(self.spec, 'video_size', ()) or ())
        if len(video) == 2 and video[0] and video[1]:
            return (int(video[0]) + extra, int(video[1]) + self._video_chrome_height())
        size = fallback or self.spec.compact_window
        if size and len(size) == 2:
            return (int(size[0]) + extra, int(size[1]))
        return None

    def _apply_compact_window(self, size):
        w = self.window
        try:
            if w.isMaximized() or w.isFullScreen():
                return
            target = self._default_window_size(size)
            if not target:
                return
            width, height = target
            w.resize(max(640, width), max(420, height))
            # 尺寸变化后布局还没重排，下一拍再定位频谱/控制条
            self._compact_timer.start()
            self._compact_timer_late.start()
            w.update_floating_position()
        except Exception as e:
            logger.debug(f"应用紧凑窗口尺寸失败: {e}")

    def _ensure_nav_rail(self):
        w = self.window
        if self._nav_rail is None:
            rail = LayoutNavRail(w, w.central_widget)
            rail.playlist_requested.connect(lambda: self._show_panel('playlist'))
            rail.epg_requested.connect(lambda: self._show_panel('epg'))
            rail.settings_requested.connect(lambda: w.player_settings())
            rail.fullscreen_requested.connect(lambda: w.toggle_fullscreen() if hasattr(w, 'toggle_fullscreen') else None)
            self._nav_rail = rail
        if self._nav_rail.parent() is None:
            self._nav_rail.setParent(w.central_widget)
        if w.top_layout.indexOf(self._nav_rail) < 0:
            w.top_layout.insertWidget(0, self._nav_rail)
        self._nav_rail.show()

    def _ensure_timeline(self):
        if self._timeline is None:
            from ui.epg_timeline_strip import EpgTimelineStrip
            self._timeline = EpgTimelineStrip(self.window, self.window.video_frame)
            self._timeline.channel_selected.connect(self._play_channel)
        return self._timeline

    # ------------------------------------------------------------------
    # 面板搬入/搬出侧栏
    # ------------------------------------------------------------------
    def _dock_and_container(self, key):
        w = self.window
        dock = getattr(w, f'{key}_dock', None)
        if dock is None:
            dock = getattr(w, f'{key}_panel', None)
        container = dock.widget() if dock is not None else None
        return dock, container

    def _attach_panel(self, key):
        if key in self._embedded:
            return
        dock, container = self._dock_and_container(key)
        if container is None:
            return
        visible = self.window.panel_vis.get_visible(key)
        self._embedded[key] = (dock, container, visible)
        self._sidebar.add_page(key, container)
        dock.hide()

    def _detach_panel(self, key):
        entry = self._embedded.pop(key, None)
        if entry is None:
            return
        dock, container, visible = entry
        self._sidebar.remove_page(key)
        if dock is not None:
            dock.setWidget(container)
            dock.setFloating(True)
            dock.setVisible(bool(visible))

    def _make_sidebar_handler(self, key):
        def _handler(visible):
            self._on_sidebar_panel_visibility(key, visible)
        return _handler

    def _begin_sidebar_transition(self):
        """侧栏收起/展开期间冻结视频列宽度与重绘，避免露出中间帧。

        不冻结时窗口 resize 与侧栏 hide/show 之间会被布局重算一次，
        视频列先占满整窗（或被侧栏挤窄）再回到目标宽度，看起来就是闪一下。
        """
        w = self.window
        frozen = None
        host = getattr(w, 'video_host', None)
        try:
            if host is not None and host.isVisible() and host.width() > 0:
                frozen = (host, host.width())
                host.setFixedWidth(frozen[1])
            w.setUpdatesEnabled(False)
        except RuntimeError:
            frozen = None
        return frozen

    def _end_sidebar_transition(self, frozen):
        w = self.window
        try:
            if frozen is not None:
                host = frozen[0]
                host.setMinimumWidth(0)
                host.setMaximumWidth(16777215)
                host.updateGeometry()
        except RuntimeError:
            pass
        try:
            w.setUpdatesEnabled(True)
            w.update()
        except RuntimeError:
            pass

    def _on_sidebar_panel_visibility(self, key, visible):
        w = self.window
        sidebar = self._sidebar
        frozen = self._begin_sidebar_transition()
        try:
            open_tabs = set(sidebar._open_tabs)
            if visible:
                open_tabs.add(key)
                sidebar.update_open_tabs(open_tabs)
                sidebar.set_current(key)
                if sidebar.collapsed:
                    sidebar.set_collapsed(False)
                if self.spec.uses_overlay_sidebar:
                    # 由 _sync_sidebar_host 先把窗口加宽再显示侧栏，
                    # 直接 show() 会在旧窗口中把视频列挤窄一帧
                    self._sync_sidebar_host()
                else:
                    sidebar.show()
                    self._apply_splitter_sizes()
            else:
                open_tabs.discard(key)
                sidebar.update_open_tabs(open_tabs)
                if open_tabs:
                    sidebar.set_current(next(iter(open_tabs)))
                    self._apply_splitter_sizes()
                else:
                    # 先隐藏侧栏再缩窗口：反序会让视频列先占满整窗再被挤回
                    sidebar.hide()
                    if self.spec.uses_overlay_sidebar:
                        # 列表全部关掉：窗口缩回原宽，不能留一条空白列
                        self._release_sidebar_window_width()
        finally:
            self._end_sidebar_transition(frozen)
        w.update_floating_position()

    def _on_tab_requested(self, key):
        # 点页签等于「打开这个面板」：折叠状态下也展开，否则点了没反应
        if self._sidebar.collapsed:
            self._sidebar.set_collapsed(False)
        self.window.panel_vis.set_visible(key, True)
        self._sidebar.set_current(key)
        if self.spec.uses_overlay_sidebar:
            # 先加宽窗口再显示侧栏，避免视频列被挤窄一帧
            self._sync_sidebar_host()
        else:
            self._apply_splitter_sizes()

    def toggle_sidebar_panel(self, key):
        """底栏面板按钮：点一次必定切一次。

        正在展示的页签再点 → 收起（另一个页签还开着时侧栏会留在原地，
        看起来像「点了没反应」，所以一并折叠）；其余情况 → 展开并切到该页签。
        """
        sidebar = self._sidebar
        if sidebar is None:
            return self.window.panel_vis.toggle(key)
        shown = (sidebar.isVisible() and not sidebar.collapsed
                 and sidebar.current_tab == key)
        if not shown:
            self._on_tab_requested(key)
            return
        self.window.panel_vis.set_visible(key, False)
        if sidebar._open_tabs and not sidebar.collapsed:
            sidebar.set_collapsed(True)

    def _on_epg_visibility(self, visible):
        if self._timeline is not None:
            self._timeline.setVisible(bool(visible))
            if visible:
                self._timeline.refresh()
                self._timeline.raise_()
                self._raise_timer.start()
                self.position_panels()
        self.window.update_floating_position()

    def _show_panel(self, key):
        self.window.panel_vis.set_visible(key, True)

    # ------------------------------------------------------------------
    # 几何 / 持久化
    # ------------------------------------------------------------------
    def _apply_splitter_sizes(self):
        if self._shutdown or self._splitter is None or self._sidebar is None:
            return
        try:
            from shiboken6 import isValid
            if not isValid(self._splitter) or not isValid(self._sidebar):
                return
        except Exception:
            pass
        if not self._sidebar.isVisible():
            return
        if self.spec.uses_overlay_sidebar:
            # 窗口模式只加宽窗口，全屏才覆盖；两种模式都不碰视频几何
            self._sync_sidebar_host()
            return
        total = self._splitter.width()
        if total <= 0:
            return
        handle = self._splitter.handleWidth()
        rail = max(0, int(self._sidebar.collapsed_width))
        width = rail if self._sidebar.collapsed else self._current_width
        width = min(width, max(rail, total - handle - 200))
        sizes = [0] * self._splitter.count()
        sidebar_index = self._splitter.indexOf(self._sidebar)
        if sidebar_index >= 0:
            sizes[sidebar_index] = width
        video_index = -1
        for candidate in (self._tivimate_canvas,
                          getattr(self.window, 'video_host', None)):
            if candidate is not None and candidate.parent() is self._splitter:
                video_index = self._splitter.indexOf(candidate)
                break
        if video_index >= 0:
            sizes[video_index] = max(1, total - handle - width)
        self._splitter.setSizes(sizes)

    def _position_overlay_sidebar(self):
        """全屏/最大化时把侧栏覆盖在视频右侧，不改视频宿主几何。"""
        sidebar = self._sidebar
        frame = getattr(self.window, 'video_frame', None)
        if sidebar is None or frame is None or not sidebar.isVisible():
            return
        if not sidebar.overlay_mode:
            return
        try:
            from shiboken6 import isValid
            if not isValid(sidebar) or not isValid(frame):
                return
        except Exception:
            pass
        rail = max(0, int(sidebar.collapsed_width))
        width = rail if sidebar.collapsed else self._current_width
        width = min(width, max(rail, frame.width() - 160))
        height = max(1, frame.height())
        sidebar.setGeometry(max(0, frame.width() - width), 0, width, height)
        sidebar.raise_()

    # ------------------------------------------------------------------
    # 侧栏窗口宽度：窗口模式加宽窗口，全屏/最大化覆盖
    # ------------------------------------------------------------------
    def _sidebar_effective_width(self):
        sidebar = self._sidebar
        if sidebar is None:
            return 0
        return (max(0, int(sidebar.collapsed_width)) if sidebar.collapsed
                else self._current_width)

    def _window_fixed_state(self):
        try:
            return bool(self.window.isFullScreen() or self.window.isMaximized()
                        or self.window.isMinimized())
        except RuntimeError:
            return True

    def _sidebar_host_mode(self):
        """column：窗口内右侧列（加宽窗口）；overlay：全屏/最大化覆盖。"""
        return 'overlay' if self._window_fixed_state() else 'column'

    def _release_sidebar_window_width(self):
        """把窗口模式为侧栏增加的宽度缩回去；全屏/最大化不需要处理。"""
        extra = int(self._sidebar_extra or 0)
        self._sidebar_extra = 0
        self._sidebar_overlay_active = False
        if extra <= 0 or self._shutdown:
            return
        try:
            if self._window_fixed_state():
                return
            self.window.resize(max(200, self.window.width() - extra),
                               self.window.height())
        except RuntimeError:
            pass

    def _grow_window_for_sidebar(self, target):
        """窗口按侧栏宽度等量加宽；全屏/最大化时不改窗口尺寸。"""
        target = int(target)
        if self._window_fixed_state():
            self._sidebar_extra = 0
            return False
        delta = target - int(self._sidebar_extra or 0)
        if delta:
            self.window.resize(max(200, self.window.width() + delta),
                               self.window.height())
        self._sidebar_extra = target
        return True

    def _sync_sidebar_host(self):
        """按窗口状态在「右侧列（加宽窗口）」和「覆盖层（全屏）」间切换。"""
        sidebar = self._sidebar
        w = self.window
        if sidebar is None or not self.spec.uses_overlay_sidebar:
            return
        try:
            from shiboken6 import isValid
            if not isValid(sidebar):
                return
        except Exception:
            pass
        target = self._sidebar_effective_width()
        frozen = self._begin_sidebar_transition()
        try:
            self._sync_sidebar_host_body(target)
        finally:
            self._end_sidebar_transition(frozen)

    def _sync_sidebar_host_body(self, target):
        sidebar = self._sidebar
        w = self.window
        if self._sidebar_host_mode() == 'overlay':
            # 全屏/最大化：窗口几何由系统接管，侧栏覆盖在视频上
            if not bool(getattr(self, '_sidebar_overlay_active', False)):
                # 记住进入前的加宽量：退出全屏时按它校正恢复后的窗口宽度
                self._pre_fullscreen_extra = int(self._sidebar_extra or 0)
            self._sidebar_extra = 0
            self._sidebar_overlay_active = True
            frame = getattr(w, 'video_frame', None) or w.central_widget
            sidebar.set_overlay_mode(True, native=True)
            if sidebar.parent() is not frame:
                try:
                    w.top_layout.removeWidget(sidebar)
                except Exception:
                    pass
                sidebar.setParent(None)
                sidebar.setParent(frame)
            sidebar.setFixedWidth(target)
            # 先定可见性再定位：_position_overlay_sidebar 对隐藏控件直接返回
            sidebar.setVisible(target > 0)
            self._position_overlay_sidebar()
            sidebar.raise_()
            return
        # 窗口模式：侧栏是新增的右侧列，窗口加宽，视频列宽度不变
        was_overlay = bool(getattr(self, '_sidebar_overlay_active', False))
        self._sidebar_overlay_active = False
        sidebar.set_overlay_mode(True, native=False)
        if sidebar.parent() is not w.central_widget:
            sidebar.setParent(None)
            sidebar.setParent(w.central_widget)
        try:
            if w.top_layout.indexOf(sidebar) < 0:
                w.top_layout.addWidget(sidebar, 0)
        except Exception:
            pass
        if was_overlay:
            # 退出全屏后窗口恢复的是进入前（带侧栏）的宽度，先补记加宽量
            self._sidebar_extra = int(getattr(self, '_pre_fullscreen_extra', 0) or 0)
            self._pre_fullscreen_extra = 0
        # 展开（目标宽大于已加宽量）时先把窗口加宽，再让侧栏占位：
        # 反序会在旧窗口里把视频列挤窄一帧，看起来就是抖一下
        if target > self._sidebar_extra:
            self._grow_window_for_sidebar(target)
            sidebar.setFixedWidth(target)
            sidebar.setVisible(target > 0)
        else:
            sidebar.setFixedWidth(target)
            # 收起且无窄条时保持隐藏，否则窗口右端会留下一条空白列
            sidebar.setVisible(target > 0)
            self._grow_window_for_sidebar(target)

    def _on_overlay_width_changed(self, width):
        if not self.spec.uses_overlay_sidebar or self._sidebar is None:
            return
        try:
            width = int(width)
        except (TypeError, ValueError):
            return
        self._current_width = self.spec.clamp_width(width)
        self._sidebar.set_overlay_width(self._current_width)
        self._sync_sidebar_host()
        self._save_timer.start()

    def _schedule_apply_sizes(self):
        # 首帧时 splitter 宽度还是 0，布局激活后再定宽
        if self._shutdown:
            return
        self._size_timer.start()
        self._size_timer_late.start()

    def shutdown(self):
        """窗口关闭/测试销毁前停止延迟任务，避免回调访问已析构控件。"""
        self._release_sidebar_window_width()
        try:
            self._sidebar_sync_timer.stop()
        except RuntimeError:
            pass
        self._shutdown = True
        for timer in (self._save_timer, self._size_timer, self._size_timer_late,
                      self._compact_timer, self._compact_timer_late, self._raise_timer):
            try:
                timer.stop()
            except RuntimeError:
                pass
        try:
            self.window.panel_vis.clear_panel_handlers()
        except Exception:
            pass

    def _on_splitter_moved(self, pos, index):
        if self.spec.uses_overlay_sidebar:
            return
        if self._sidebar is None or not self._sidebar.isVisible():
            return
        if self._sidebar.collapsed:
            return
        width = self._sidebar.width()
        if width <= 0:
            return
        self._current_width = self.spec.clamp_width(width)
        self._save_timer.start()

    def _on_collapse_changed(self, collapsed):
        if getattr(self, '_sidebar_setup', False):
            return
        if self.spec.uses_overlay_sidebar:
            self._sync_sidebar_host()
        else:
            self._apply_splitter_sizes()
        self._save_timer.start()

    def _load_state(self):
        try:
            return self.window.config.load_layout_panel_state(self.spec.id)
        except Exception as e:
            logger.debug(f"读取布局面板状态失败: {e}")
            return None, None

    def _persist_state(self):
        if not self.spec.uses_sidebar:
            return
        try:
            width = self._current_width
            collapsed = bool(self._sidebar and self._sidebar.collapsed)
            self.window.config.save_layout_panel_state(self.spec.id, width, collapsed)
        except Exception as e:
            logger.debug(f"保存布局面板状态失败: {e}")

    def position_panels(self):
        """窗口几何变化后，定位视频区内的覆盖层（时间轴/信息条/频谱/节目单卡片）。"""
        w = self.window
        frame = getattr(w, 'video_frame', None)
        if frame is None:
            return
        sync = getattr(w, '_sync_video_surface_geometry', None)
        if callable(sync):
            sync()
        vw, vh = frame.width(), frame.height()
        control_h = getattr(w, '_last_control_panel_h', 0)
        if self._tivimate_canvas is not None and self._tivimate_canvas.parent() is self._splitter                 and self._tivimate_canvas.isVisible():
            cw, ch = self._tivimate_canvas.width(), self._tivimate_canvas.height()
            if self._timeline is not None:
                self._timeline.setGeometry(0, 0, cw, ch)
            host = getattr(w, 'video_host', None)
            if host is not None:
                preview_w = max(220, min(int(cw * 0.30), 560))
                preview_h = int(preview_w * 9 / 16)
                preview_h = min(preview_h, max(140, int(ch * 0.42)))
                host.setGeometry(cw - preview_w - 12, 12, preview_w, preview_h)
                try:
                    host.winId()
                    host.raise_()
                except RuntimeError:
                    pass
        if self.control_bar is not None and self.spec.control_style in ('overlay', 'overlay_autohide'):
            host = w.central_widget
            if host is not None:
                bar_h = self.control_bar.height()
                ratio = self.spec.compact_control_max_ratio
                bar_w = min(max(320, host.width() - 24), max(560, int(host.width() * ratio)))
                self.control_bar.setGeometry(
                    (host.width() - bar_w) // 2, max(8, host.height() - bar_h - 10), bar_w, bar_h)
                try:
                    self.control_bar.winId()
                    self.control_bar.raise_()
                except RuntimeError:
                    pass
        info_h = 0
        if self._info_bar is not None and self._info_bar.isVisible():
            info_h = self._info_bar.height()
            self._info_bar.setGeometry(
                12, max(8, vh - info_h - control_h - 12), max(200, vw - 24), info_h)
        if self._spectrum is not None and self._spectrum.isVisible():
            sh = self._spectrum.height()
            y = max(8, vh - sh - control_h - 12 - (info_h + 6 if info_h else 0))
            self._spectrum.setGeometry(12, y, max(200, vw - 24), sh)
        if self.spec.epg_form == EPG_FORM_TIMELINE and self._timeline is not None:
            if self._timeline.isVisible():
                h = self._timeline.preferred_height()
                offset = control_h + 16 + (info_h + 8 if info_h else 0)
                y = max(8, vh - h - offset)
                self._timeline.setGeometry(12, y, max(200, vw - 24), h)
        elif self.spec.epg_form == EPG_FORM_OVERLAY:
            dock = getattr(w, 'epg_dock', None)
            if dock is not None and dock.isVisible() and dock.isFloating():
                origin = frame.mapToGlobal(frame.rect().topLeft())
                ow = min(460, max(260, vw - 80))
                oh = min(420, max(240, vh - 120))
                self._release_dock_size_limits(dock)
                dock.resize(ow, oh)
                dock.move(origin.x() + (vw - ow) // 2, origin.y() + (vh - oh) // 2)
        self._apply_splitter_sizes()

    def refresh_epg_panels(self):
        """当前频道/日期变化后刷新时间轴、卡片带与底部信息条。"""
        if self._timeline is not None and self._timeline.isVisible():
            self._timeline.refresh()
        if self._card_band is not None and self._card_band.isVisible():
            self._populate_card_band()
        if self._info_bar is not None and self._info_bar.isVisible():
            self._info_bar.update_info()
        if self.control_bar is not None:
            self.control_bar.update_info()

    def refresh_styles(self):
        if self._sidebar is not None:
            self._sidebar.refresh_style()
        if self._nav_rail is not None:
            self._nav_rail.refresh_style()
        if self._splitter is not None:
            self._splitter.setStyleSheet(self._splitter_style())
        if self._timeline is not None:
            self._timeline.refresh_style()
        for widget in (self._top_nav, self._card_band, self._info_bar):
            if widget is not None:
                widget.refresh_style()
        if self.control_bar is not None:
            self.control_bar.refresh_style()
        if self.chrome is not None:
            if self.chrome.titlebar is not None:
                self.chrome.titlebar.refresh_style()
            if self.chrome.statusbar is not None:
                self.chrome.statusbar.refresh_style()
        self._apply_skin()

    def _raise_overlays(self):
        """把视频区内的原生覆盖层提到视频表面之上（下一拍执行，确保原生窗口已创建）。"""
        if self._shutdown:
            return
        for widget in (self._timeline, self._info_bar, self._spectrum, self.control_bar):
            if widget is not None and widget.isVisible():
                try:
                    # 原生子窗口必须先创建 winId，raise_() 才会进入窗口系统的 z-order
                    widget.winId()
                    widget.raise_()
                except RuntimeError:
                    pass

    def _on_color_theme_changed(self, *_args):
        self.refresh_styles()
