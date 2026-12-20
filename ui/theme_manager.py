from core.log_manager import global_logger as logger
from PySide6 import QtCore, QtWidgets
from PySide6.QtCore import QSize
from PySide6.QtGui import QGuiApplication, QIcon, QColor, QPalette
from ui.styles import AppStyles
from utils.singleton import Singleton
from utils.platform_utils import is_windows, is_macos, is_android, has_x11_compositor
import os


class ThemeManager(Singleton, QtCore.QObject):
    theme_changed = QtCore.Signal(str)
    color_mode_changed = QtCore.Signal(str)
    visual_style_changed = QtCore.Signal(str)
    # 字号档位 / 界面缩放变更：(tier, percent)
    display_changed = QtCore.Signal(str, int)

    def __init__(self):
        if self._initialized:
            return
        QtCore.QObject.__init__(self)
        self._windows = []
        from core.config_manager import ConfigManager
        self.config = ConfigManager()
        color_mode, visual_style = self.config.load_theme_settings()
        self._color_mode = color_mode if color_mode in AppStyles.AVAILABLE_COLOR_MODES else 'dark'
        self._visual_style = visual_style if visual_style in AppStyles.AVAILABLE_VISUAL_STYLES else 'flat'
        self._current_theme = f"{self._color_mode}+{self._visual_style}"
        AppStyles.set_color_mode(self._color_mode)
        AppStyles.set_visual_style(self._visual_style)
        # 字号/缩放单一真源：启动时先装载配置并应用应用级字体，
        # 这样 QSS 拦截器与未显式设 font-size 的控件都从同一档位出发。
        from ui import typography
        typography.load_from_config(self.config)
        typography.apply_application_font()
        self._system_theme_timer = None
        self._system_theme_style_hints = None
        # 全局菜单兜底：托盘/右键/子菜单等独立弹窗不会继承菜单栏 QSS，
        # 在每次 Show 时按当前主题补一次，防止深色主题落回系统白底白字。
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        if self._color_mode == 'auto':
            self._start_system_theme_watcher()
        self._initialized = True

    @staticmethod
    def _menu_qss():
        """菜单样式：皮肤包声明了菜单区域就用皮肤，否则沿用全局主题。"""
        try:
            from ui.skin_registry import active_menu_qss
            return active_menu_qss() or AppStyles.player_menu_bar_style()
        except Exception:
            return AppStyles.player_menu_bar_style()

    def eventFilter(self, obj, event):
        """任何 QMenu/QMenuBar 显示前补一次当前主题菜单样式。"""
        try:
            if event.type() == QtCore.QEvent.Type.Show:
                if isinstance(obj, QtWidgets.QMenu):
                    # 弹出菜单一律以主题菜单样式为准：不少调用点只设了
                    # 对话框 QSS（没有 QMenu 规则），在深色主题下就是白底白字。
                    obj.setStyleSheet(self._menu_qss())
                    obj.setProperty('_gyMenuManaged', True)
                elif isinstance(obj, QtWidgets.QMenuBar):
                    sheet = obj.styleSheet()
                    if obj.property('_gyMenuBarManaged') or not sheet or 'QMenuBar {' in sheet:
                        obj.setStyleSheet(self._menu_qss())
                        obj.setProperty('_gyMenuBarManaged', True)
        except RuntimeError:
            pass
        except Exception as e:
            logger.debug(f"菜单样式兜底失败: {e}")
        return super().eventFilter(obj, event)

    def _start_system_theme_watcher(self):
        if self._system_theme_timer is not None or self._system_theme_style_hints is not None:
            return
        self._last_detected_mode = AppStyles._detect_system_color_mode()
        try:
            style_hints = QGuiApplication.styleHints()
            style_hints.colorSchemeChanged.connect(self._check_system_theme_change)
            self._system_theme_style_hints = style_hints
            return
        except Exception as e:
            logger.debug(f"_start_system_theme_watcher: {e}")
        self._system_theme_timer = QtCore.QTimer(self)
        self._system_theme_timer.timeout.connect(self._check_system_theme_change)
        self._system_theme_timer.start(3000)

    def _stop_system_theme_watcher(self):
        if self._system_theme_timer is not None:
            self._system_theme_timer.stop()
            self._system_theme_timer = None
        if self._system_theme_style_hints is not None:
            try:
                self._system_theme_style_hints.colorSchemeChanged.disconnect(self._check_system_theme_change)
            except Exception as e:
                logger.debug(f"_stop_system_theme_watcher: {e}")
            self._system_theme_style_hints = None

    def _check_system_theme_change(self):
        if self._color_mode != 'auto':
            return
        detected = AppStyles._detect_system_color_mode()
        if detected != self._last_detected_mode:
            self._last_detected_mode = detected
            self._update_all_windows()
            self.theme_changed.emit(self._current_theme)

    def register_window(self, window: QtWidgets.QWidget):
        # 可见性变化（对话框复用时会反复 show/close）不应重复连接 destroyed
        if window not in self._windows:
            self._windows.append(window)
            window.destroyed.connect(lambda _=None, w=window: self.unregister_window(w))
        self._apply_theme_to_window(window)

    def unregister_window(self, window: QtWidgets.QWidget):
        if window in self._windows:
            self._windows.remove(window)

    def _update_all_windows(self):
        for window in list(self._windows):
            self._apply_theme_to_window(window)

    def _apply_theme_to_window(self, window: QtWidgets.QWidget):
        try:
            self._apply_app_level_styles()
            self._apply_window_backdrop(window)
            window.setUpdatesEnabled(False)
            window.setStyleSheet("")
            if isinstance(window, QtWidgets.QMainWindow):
                window.setStyleSheet(AppStyles.normalize_font_sizes(AppStyles.main_window_style()))
                self._update_child_widgets(window)
                self._reapply_main_window_components(window)
            elif isinstance(window, QtWidgets.QDialog):
                window.setStyleSheet(AppStyles.normalize_font_sizes(AppStyles.dialog_style()))
                self._update_child_widgets(window)
                if hasattr(window, 'reapply_styles'):
                    window.reapply_styles()
            window.setUpdatesEnabled(True)
            # 兜底：样式写好后再放宽「写死高度/宽度但装不下当前字号」的文本控件，
            # 覆盖各对话框里 setFixedHeight/setFixedWidth 的输入框与按钮。
            from ui import typography as _typography
            _typography.relax_fixed_metrics(window)
            # 布局引擎维护的窗口外壳（皮肤包 QSS/标题栏/控制条/侧栏）要最后刷一次，
            # 否则通用组件重刷会把皮肤样式覆盖回框架默认色。
            refresh_layout = getattr(
                getattr(window, 'layout_engine', None), 'refresh_styles', None)
            if callable(refresh_layout):
                refresh_layout()
            window.update()
            # 不再调用 QApplication.processEvents()：主题应用期间强制派发事件
            # 会重入正在进行的布局/绘制，导致主题切换闪烁甚至递归。
        except Exception as e:
            window.setUpdatesEnabled(True)
            logger.error(f"应用主题到窗口失败: {e}")

    def _apply_app_level_styles(self):
        """应用级样式：QToolTip 是独立顶层窗口，必须写在 QApplication 上才生效。"""
        app = QtWidgets.QApplication.instance()
        if app is None:
            return
        try:
            qss = AppStyles.tooltip_style() + AppStyles.message_box_style()
            if getattr(self, '_app_qss', None) != qss:
                self._app_qss = qss
                app.setStyleSheet(qss)
            colors = AppStyles._get_colors()
            palette = app.palette()
            base = QColor(colors.get('tooltip_base', colors.get('base', '#2b2b2b')))
            text = QColor(colors.get('tooltip_text', colors.get('window_text', '#ffffff')))
            if palette.color(QPalette.ColorRole.ToolTipBase) != base or \
                    palette.color(QPalette.ColorRole.ToolTipText) != text:
                palette.setColor(QPalette.ColorRole.ToolTipBase, base)
                palette.setColor(QPalette.ColorRole.ToolTipText, text)
                app.setPalette(palette)
        except Exception as e:
            logger.debug(f"_apply_app_level_styles: {e}")

    def _apply_window_backdrop(self, window):
        try:
            # 玻璃语义统一由 AppStyles 判定：玻璃风格必须真正启用模糊，
            # 非玻璃风格使用实色卡片，不再保留"半透明无模糊"的中间态。
            is_glass = AppStyles.is_glass_style()
            # 无合成器的 X11 上，逐像素透明顶层窗会渲染成纯黑，必须回退为不透明
            allow_translucent = has_x11_compositor()
            if not allow_translucent:
                logger.warning("未检测到 X11 合成管理器，已关闭窗口透明以避免黑底（半透明/圆角不可用）")
            if isinstance(window, QtWidgets.QMainWindow):
                if is_glass:
                    window.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, allow_translucent)
                    # 主窗口内含 mpv 的 wid 原生子窗口：系统材质（Mica）只采样壁纸，
                    # 不参与窗后视频合成，且本身不透明。这里保留逐像素 alpha，
                    # 但必须显式关闭系统材质，否则视频区永远被 Mica 挡住。
                    # macOS 没有 Mica，走 NSVisualEffectView 才是真正的玻璃，
                    # 之前的 _disable_dwm_blur 会把主窗口的毛玻璃也一并摘掉。
                    if is_macos():
                        self._enable_dwm_blur(window)
                    else:
                        self._disable_dwm_blur(window)
                else:
                    window.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, False)
                    self._disable_dwm_blur(window)
                # 对话框/dock 需要半透明才能做圆角切口；透明不等于玻璃，
                # 卡片填充色由 AppStyles.get_card_alpha() 决定（非玻璃风格 alpha=255）。
                for child in window.findChildren(QtWidgets.QDialog):
                    child.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, allow_translucent)
                    if is_glass:
                        self._enable_dwm_blur(child)
                    else:
                        self._disable_dwm_blur(child)
                for dock_attr in ('epg_dock', 'playlist_dock', 'floating_dock'):
                    dock = getattr(window, dock_attr, None)
                    if dock:
                        dock.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, allow_translucent)
                        # 通知 dock 重新解析卡片语义（模糊/实色 + mask + 背景快照）
                        refresh = getattr(dock, 'refresh_glass_surface', None)
                        if callable(refresh):
                            refresh()
                        # 悬浮面板是独立的逐像素 alpha 顶层窗口，由 DWM 把它叠在
                        # mpv 原生子窗口表面之上。Mica 是不透明的壁纸材质，一旦
                        # 叠上去就永远看不到视频，所以这里必须确保系统材质是关闭的。
                        self._disable_dwm_blur(dock)
        except Exception as e:
            logger.error(f"设置窗口背景模糊失败: {e}")

    def _enable_dwm_blur(self, window):
        if is_android():
            return
        if is_macos():
            if AppStyles.is_glass_style():
                from utils.mac_blur_helper import MacBlurHelper
                if not MacBlurHelper.apply(window, material="sidebar"):
                    window.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
            return
        if not is_windows():
            return
        try:
            import ctypes
            hwnd = int(window.winId())
            try:
                DWMWA_USE_IMMERSIVE_DARK_MODE = 20
                dark = ctypes.c_int(1 if AppStyles._get_effective_color_mode() == 'dark' else 0)
                hr = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE,
                    ctypes.byref(dark), ctypes.sizeof(dark)
                )
                logger.debug(f"_enable_dwm_blur: dark_mode={dark.value} hwnd={hwnd} hr=0x{hr & 0xffffffff:08X}")
            except Exception as e:
                logger.debug(f"_enable_dwm_blur: {e}")
            try:
                DWMWA_SYSTEMBACKDROP_TYPE = 38
                DWMSBT_MAINVIEW = 2
                value = ctypes.c_int(DWMSBT_MAINVIEW)
                hr = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, DWMWA_SYSTEMBACKDROP_TYPE,
                    ctypes.byref(value), ctypes.sizeof(value)
                )
                logger.debug(f"_enable_dwm_blur: backdrop=Mica hwnd={hwnd} hr=0x{hr & 0xffffffff:08X}")
            except Exception as e:
                logger.debug(f"_enable_dwm_blur: {e}")
        except Exception as e:
            logger.debug(f"_enable_dwm_blur: {e}")

    def _disable_dwm_blur(self, window):
        if is_android():
            return
        if is_macos():
            from utils.mac_blur_helper import MacBlurHelper
            MacBlurHelper.remove(window)
            return
        if not is_windows():
            return
        try:
            import ctypes
            hwnd = int(window.winId())
            try:
                DWMWA_SYSTEMBACKDROP_TYPE = 38
                DWMSBT_NONE = 1
                value = ctypes.c_int(DWMSBT_NONE)
                hr = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, DWMWA_SYSTEMBACKDROP_TYPE,
                    ctypes.byref(value), ctypes.sizeof(value)
                )
                logger.debug(f"_disable_dwm_blur: backdrop=NONE hwnd={hwnd} hr=0x{hr & 0xffffffff:08X}")
            except Exception as e:
                logger.debug(f"_disable_dwm_blur: {e}")
            try:
                class ACCENT_POLICY(ctypes.Structure):
                    _fields_ = [
                        ('AccentState', ctypes.c_int),
                        ('AccentFlags', ctypes.c_int),
                        ('GradientColor', ctypes.c_uint),
                        ('AnimationId', ctypes.c_int),
                    ]

                class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
                    _fields_ = [
                        ('Attrib', ctypes.c_int),
                        ('pvData', ctypes.POINTER(ACCENT_POLICY)),
                        ('cbData', ctypes.c_size_t),
                    ]
                WCA_ACCENT_POLICY = 19
                accent = ACCENT_POLICY(0, 0, 0, 0)
                data = WINDOWCOMPOSITIONATTRIBDATA(WCA_ACCENT_POLICY, ctypes.pointer(accent), ctypes.sizeof(accent))
                ctypes.windll.user32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data))
            except Exception as e:
                logger.debug(f"_disable_dwm_blur: {e}")
        except Exception as e:
            logger.debug(f"_disable_dwm_blur: {e}")


    def _reapply_main_window_components(self, window):
        """对主窗口的各区域组件逐一重刷样式，确保Dock/面板/标题栏/菜单栏都更新"""
        try:
            for attr, style_func in [
                ('_title_bar', AppStyles.title_bar_style),
                ('_title_label', AppStyles.title_label_style),
                ('_custom_menu_bar', self._menu_qss),
                ('central_widget', AppStyles.player_background_style),
                ('video_frame', AppStyles.player_background_style),
                ('video_placeholder', AppStyles.player_video_placeholder_style),
                ('status_bar', AppStyles.statusbar_style),
                ('toolbar', self._menu_qss),
            ]:
                widget = getattr(window, attr, None)
                if widget:
                    widget.setStyleSheet(AppStyles.normalize_font_sizes(style_func()))

            self._reapply_title_bar_icons(window)

            for dock_attr in ['epg_dock', 'playlist_dock', 'floating_dock']:
                panel = getattr(window, dock_attr, None)
                if panel:
                    container = panel.widget()
                    if container and hasattr(container, 'setStyleSheet'):
                        container.setStyleSheet(AppStyles.normalize_font_sizes(AppStyles.player_panel_style()))
                        container.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
                        container.setAutoFillBackground(False)
                    panel.update()

            if hasattr(window, '_reapply_floating_panel_styles'):
                window._reapply_floating_panel_styles()
            if hasattr(window, '_reapply_side_panel_styles'):
                window._reapply_side_panel_styles()
            if hasattr(window, 'reapply_styles'):
                window.reapply_styles()

            pc = getattr(window, 'player_controller', None)
            if pc and hasattr(pc, 'player') and hasattr(pc.player, 'update_osd_theme'):
                pc.player.update_osd_theme()
        except Exception as e:
            logger.error(f"重刷主窗口组件样式失败: {e}")

    def _reapply_title_bar_icons(self, window):
        """主题切换时重新生成标题栏按钮图标，使图标颜色跟随主题变化"""
        try:
            window_ctrl = getattr(window, 'window_ctrl', None)
            if not window_ctrl:
                return
            btn_color = AppStyles._get_colors().get('window_text')
            icon_size = QSize(14, 14)
            btn_style = window_ctrl._title_btn_style()

            close_btn = getattr(window_ctrl, '_close_btn', None)
            if close_btn:
                icon_path = AppStyles.get_icon('close', btn_color, 14)
                if icon_path:
                    close_btn.setIcon(QIcon(icon_path))
                close_btn.setIconSize(icon_size)
                close_btn.setStyleSheet(btn_style)

            minimize_btn = getattr(window_ctrl, '_minimize_btn', None)
            if minimize_btn:
                icon_path = AppStyles.get_icon('minimize', btn_color, 14)
                if icon_path:
                    minimize_btn.setIcon(QIcon(icon_path))
                minimize_btn.setIconSize(icon_size)
                minimize_btn.setStyleSheet(btn_style)

            maximize_btn = getattr(window_ctrl, '_maximize_btn', None)
            if maximize_btn:
                is_maximized = window.isMaximized() if hasattr(window, 'isMaximized') else False
                icon_name = 'restore' if is_maximized else 'fullscreen'
                icon_path = AppStyles.get_icon(icon_name, btn_color, 14)
                if icon_path:
                    maximize_btn.setIcon(QIcon(icon_path))
                maximize_btn.setIconSize(icon_size)
                maximize_btn.setStyleSheet(btn_style)

            stay_on_top_btn = getattr(window_ctrl, '_stay_on_top_btn', None)
            if stay_on_top_btn:
                is_on_top = getattr(window_ctrl, '_stay_on_top_active', False)
                if is_on_top:
                    icon_path = AppStyles.get_icon('pin_active', btn_color, 14)
                    accent = AppStyles._get_colors().get('accent')
                    r, g, b = int(accent[1:3], 16), int(accent[3:5], 16), int(accent[5:7], 16)
                    stay_on_top_btn.setStyleSheet(
                        btn_style.replace("}", "") +
                        f" background-color: rgba({r}, {g}, {b}, 0.25); }}"
                    )
                else:
                    icon_path = AppStyles.get_icon('pin', btn_color, 14)
                    stay_on_top_btn.setStyleSheet(btn_style)
                if icon_path:
                    stay_on_top_btn.setIcon(QIcon(icon_path))
                stay_on_top_btn.setIconSize(icon_size)

            title_icon_label = getattr(window_ctrl, '_title_icon_label', None)
            if title_icon_label:
                from utils.general_utils import get_icon_path
                ico_path = get_icon_path()
                if os.path.exists(ico_path):
                    title_icon_label.setPixmap(QIcon(ico_path).pixmap(16, 16))
                else:
                    tv_icon_path = AppStyles.get_icon('tv', AppStyles._get_colors().get('accent'), 16)
                    if tv_icon_path:
                        title_icon_label.setPixmap(QIcon(tv_icon_path).pixmap(16, 16))
        except Exception as e:
            logger.error(f"重刷标题栏图标失败: {e}")

    def _is_in_dock(self, widget):
        w = widget.parent()
        while w:
            if isinstance(w, QtWidgets.QDockWidget):
                return True
            w = w.parent()
        return False

    def _is_in_managed_widget(self, widget):
        """检查控件是否在有独立样式管理的容器内（标题栏、菜单栏）。
        Dock内控件不再跳过，因为_reapply_main_window_components已确保Dock刷新。"""
        w = widget.parent()
        while w:
            if isinstance(w, QtWidgets.QMenuBar):
                return True
            if isinstance(w, QtWidgets.QWidget) and w.objectName() == "titleBar":
                return True
            w = w.parent()
        return False

    def apply_theme_to_widgets(self, parent: QtWidgets.QWidget):
        """对后创建的页面/控件补一次按当前主题的控件样式。

        设置页改为按页签懒加载后，后建的页不在 ``register_window`` 的遍历范围里，
        需要单独补一遍；窗口级 QSS 由父级级联，不用重复设置。
        """
        try:
            self._update_child_widgets(parent)
        except Exception as e:
            logger.debug(f"apply_theme_to_widgets: {e}")

    def _update_child_widgets(self, parent: QtWidgets.QWidget):
        def _line_edit_style(w):
            # 只兜底没有自管样式的输入框；应用显式设置过的样式不能覆盖
            if w.styleSheet() and not w.property('_themeManagedInput'):
                return None
            w.setProperty('_themeManagedInput', True)
            return AppStyles.common_line_edit_style()

        def _combo_box_style(w):
            if w.property('settingsControl'):
                try:
                    min_width = int(w.property('settingsMinWidth') or 0)
                except (TypeError, ValueError):
                    min_width = 0
                return AppStyles.common_combo_box_style(min_width)
            if w.styleSheet() and not w.property('_themeManagedInput'):
                return None
            w.setProperty('_themeManagedInput', True)
            return AppStyles.common_combo_box_style()

        _SETTINGS_LABEL_ROLES = {
            'settingsHint', 'settingsFieldLabel', 'settingsSectionLabel',
        }

        def _label_style(w):
            # 设置页的文字层级由 AppStyles.settings_label_style 统一管理，
            # 主题切换时也要跟着重算，不能被“有 objectName 就跳过”漏掉。
            if w.objectName() in _SETTINGS_LABEL_ROLES:
                return AppStyles.settings_label_style(w.objectName())
            # 有 objectName / style_type / 应用自定义样式的标签由创建方自管
            if getattr(w, 'style_type', None) or w.objectName():
                return None
            if w.styleSheet() and not w.property('_themeManagedLabel'):
                return None
            w.setProperty('_themeManagedLabel', True)
            return AppStyles.label_style() if hasattr(AppStyles, 'label_style') else None

        style_map = {
            QtWidgets.QPushButton: lambda w: (
                AppStyles.settings_primary_button_style()
                if w.property('settingsPrimary')
                else AppStyles.button_style() if not hasattr(w, 'style_type') else (
                    AppStyles.apply_button_style() if w.style_type == 'apply' else
                    AppStyles.cancel_button_style() if w.style_type == 'cancel' else
                    AppStyles.button_style()
                )
            ),
            QtWidgets.QTableView: lambda w: AppStyles.list_style(),
            QtWidgets.QTableWidget: lambda w: AppStyles.list_style(),
            QtWidgets.QListWidget: lambda w: AppStyles.player_list_style(),
            QtWidgets.QStatusBar: lambda w: AppStyles.statusbar_style(),
            QtWidgets.QTabWidget: lambda w: AppStyles.tab_widget_style(),
            QtWidgets.QToolButton: lambda w: (
                None if (hasattr(w, 'style_type') or w.styleSheet())
                else AppStyles.toolbar_button_style()
            ),
            QtWidgets.QLineEdit: _line_edit_style,
            QtWidgets.QComboBox: _combo_box_style,
            QtWidgets.QLabel: _label_style,
            QtWidgets.QCheckBox: lambda w: AppStyles.common_check_box_style(),
            QtWidgets.QRadioButton: lambda w: (
                AppStyles.common_radio_button_style()
                if hasattr(AppStyles, 'common_radio_button_style') else None
            ),
            QtWidgets.QProgressBar: lambda w: AppStyles.progress_style(),
            QtWidgets.QGroupBox: lambda w: (
                AppStyles.settings_card_style()
                if w.objectName() == 'settingsCard'
                else AppStyles.common_group_box_style()
            ),
            QtWidgets.QScrollArea: lambda w: (
                AppStyles.scroll_area_style()
                if hasattr(AppStyles, 'scroll_area_style') else None
            ),
            QtWidgets.QSlider: lambda w: (
                AppStyles.player_slider_style()
                if hasattr(AppStyles, 'player_slider_style') else None
            ),
            QtWidgets.QTextEdit: lambda w: (
                AppStyles.text_edit_style()
                if hasattr(AppStyles, 'text_edit_style') else None
            ),
            QtWidgets.QPlainTextEdit: lambda w: (
                AppStyles.text_edit_style()
                if hasattr(AppStyles, 'text_edit_style') else None
            ),
            QtWidgets.QFrame: lambda w: None if hasattr(w, 'style_type') else None,
            QtWidgets.QWidget: lambda w: (
                AppStyles.settings_footer_style()
                if w.objectName() == 'settingsFooter' else None
            ),
        }
        spin_style = AppStyles.common_spin_box_style() if hasattr(AppStyles, 'common_spin_box_style') else None
        if spin_style:
            spin_style = AppStyles.normalize_font_sizes(spin_style)

        all_widgets = parent.findChildren(QtWidgets.QWidget)
        for widget in all_widgets:
            if widget.property('selfStyled'):
                continue
            if self._is_in_managed_widget(widget):
                continue
            widget_type = type(widget)
            # QSpinBox 内部的编辑框不要再当成普通输入框套一套完整边框/内边距，
            # 否则会撑高于数字框，缩放后文字被裁。
            if (widget_type is QtWidgets.QLineEdit
                    and isinstance(widget.parent(), QtWidgets.QAbstractSpinBox)):
                continue
            style_func = style_map.get(widget_type)
            if style_func:
                try:
                    style = style_func(widget)
                    if style:
                        new_style = AppStyles.normalize_font_sizes(style)
                        if widget.styleSheet() != new_style:
                            widget.setStyleSheet(new_style)
                except Exception as e:
                    logger.debug(f"_update_child_widgets: {e}")
            elif widget_type is QtWidgets.QSpinBox and (
                    widget.property('settingsControl') or spin_style):
                try:
                    style = (AppStyles.settings_spin_box_style()
                             if widget.property('settingsControl') else spin_style)
                    if widget.styleSheet() != style:
                        widget.setStyleSheet(style)
                except Exception as e:
                    logger.debug(f"_update_child_widgets: {e}")


    def get_current_theme(self) -> str:
        return self._current_theme

    def get_color_mode(self) -> str:
        return self._color_mode

    def get_visual_style(self) -> str:
        return self._visual_style

    def get_available_color_modes(self) -> list:
        return AppStyles.AVAILABLE_COLOR_MODES

    def get_available_visual_styles(self) -> list:
        return AppStyles.AVAILABLE_VISUAL_STYLES

    def set_color_mode(self, mode: str):
        if mode not in AppStyles.AVAILABLE_COLOR_MODES:
            return
        self._color_mode = mode
        AppStyles.set_color_mode(mode)
        self._current_theme = f"{self._color_mode}+{self._visual_style}"
        self.config.save_theme_settings(self._color_mode, self._visual_style)
        if mode == 'auto':
            self._start_system_theme_watcher()
        else:
            self._stop_system_theme_watcher()
        self._update_all_windows()
        self.color_mode_changed.emit(mode)
        self.theme_changed.emit(self._current_theme)

    def set_visual_style(self, style: str):
        if style not in AppStyles.AVAILABLE_VISUAL_STYLES:
            return
        self._visual_style = style
        AppStyles.set_visual_style(style)
        self._current_theme = f"{self._color_mode}+{self._visual_style}"
        self.config.save_theme_settings(self._color_mode, self._visual_style)
        self._update_all_windows()
        self.visual_style_changed.emit(style)
        self.theme_changed.emit(self._current_theme)

    def set_display_settings(self, font_tier=None, ui_scale_percent=None):
        """切换字号档位 / 界面缩放并立即生效。

        顺序很重要：先更新单一真源，再重刷 QSS（拦截器按新档位换算），
        然后重放已记录的原始 QSS（覆盖自管样式的对话框/菜单），最后让窗口
        刷新非 QSS 的固定尺寸（控制栏、频道列表、EPG 行高）。
        """
        from ui import typography
        changed = typography.set_display(font_tier, ui_scale_percent)
        tier, percent = typography.current_display()
        try:
            self.config.save_display_settings(tier, percent)
        except Exception as e:
            logger.error(f"保存字号/缩放设置失败: {e}")
        if not changed:
            return False

        typography.apply_application_font()
        self._update_all_windows()
        typography.rescale_all_widgets()
        for window in list(self._windows):
            refresh = getattr(window, 'refresh_typography', None)
            if callable(refresh):
                try:
                    refresh()
                except Exception as e:
                    logger.debug(f"刷新窗口字号尺寸失败: {e}")
            # refresh 里会重新 setFixedSize，需再放宽一次，避免覆盖兜底结果
            try:
                typography.relax_fixed_metrics(window)
            except Exception:
                pass
        self.display_changed.emit(tier, percent)
        return True

    def set_theme(self, theme_name: str):
        if theme_name in AppStyles._OLD_THEME_MAPPING:
            self._color_mode, self._visual_style = AppStyles._OLD_THEME_MAPPING[theme_name]
        elif '+' in theme_name:
            parts = theme_name.split('+')
            if len(parts) == 2:
                self._color_mode = parts[0] if parts[0] in AppStyles.AVAILABLE_COLOR_MODES else 'dark'
                self._visual_style = parts[1] if parts[1] in AppStyles.AVAILABLE_VISUAL_STYLES else 'flat'
        else:
            self._color_mode = theme_name if theme_name in AppStyles.AVAILABLE_COLOR_MODES else 'dark'
            self._visual_style = 'flat'
        AppStyles.set_color_mode(self._color_mode)
        AppStyles.set_visual_style(self._visual_style)
        self._current_theme = f"{self._color_mode}+{self._visual_style}"
        self.config.save_theme_settings(self._color_mode, self._visual_style)
        if self._color_mode == 'auto':
            self._start_system_theme_watcher()
        else:
            self._stop_system_theme_watcher()
        self._update_all_windows()
        self.theme_changed.emit(self._current_theme)

    def get_available_themes(self) -> list:
        return AppStyles.get_available_themes()


theme_manager = None


def get_theme_manager() -> ThemeManager:
    global theme_manager
    if theme_manager is None:
        theme_manager = ThemeManager()
    return theme_manager


def safe_register_window(window):
    try:
        get_theme_manager().register_window(window)
    except Exception as e:
        logger.debug(f"safe_register_window: {e}")


def safe_unregister_window(window):
    try:
        get_theme_manager().unregister_window(window)
    except Exception as e:
        logger.debug(f"safe_unregister_window: {e}")
