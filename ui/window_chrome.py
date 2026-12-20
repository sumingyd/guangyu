"""窗口级皮肤：无边框外壳 + 自绘标题栏。

设计原则：
* 只有窗口边框/标题栏/系统按钮由这里接管，菜单栏、状态栏仍由现有对象控制；
* 原生模式完全回退到 Qt 默认窗口，不做任何自绘，异常时可直接切回；
* 拖动/缩放优先调用 Qt 的系统级实现（startSystemMove/startSystemResize），
  多显示器与 DPI 变化不缓存像素坐标。
"""

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QAction, QCursor, QIcon
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMenu, QToolButton, QWidget

from core.log_manager import global_logger as logger
from ui.styles import AppStyles


def _menu_qss():
    """菜单样式：皮肤包声明了菜单区域就用皮肤，否则沿用全局主题。"""
    try:
        from ui.skin_registry import active_menu_qss
        return active_menu_qss() or AppStyles.player_menu_bar_style()
    except Exception:
        return AppStyles.player_menu_bar_style()


def _section_qss(window, section):
    """取窗口当前皮肤的某个区域样式；classic 返回空串。"""
    try:
        from ui.skin_registry import section_qss
        return section_qss(window, section)
    except Exception:
        return ''


def build_system_menu(window, parent=None):
    """窗口系统菜单 + 应用菜单的克隆，供自绘标题栏和顶部导航共用。"""
    menu = QMenu(parent or window)
    # 标题栏/顶部导航的系统菜单是独立 QMenu，不会继承 QMenuBar 样式；
    # 必须显式套当前主题，否则深色主题下会落回系统白底白字。
    menu.setStyleSheet(_menu_qss())
    restore = QAction("还原", menu)
    restore.triggered.connect(window.showNormal)
    menu.addAction(restore)
    minimize = QAction("最小化", menu)
    minimize.triggered.connect(window.showMinimized)
    menu.addAction(minimize)
    maximize = QAction("最大化", menu)
    maximize.triggered.connect(window.showMaximized)
    menu.addAction(maximize)
    menu.addSeparator()
    close = QAction("关闭", menu)
    close.triggered.connect(window.close)
    menu.addAction(close)
    menubar = getattr(window, '_custom_menu_bar', None)
    clones = []
    if menubar is not None:
        menu.addSeparator()
        for action in menubar.actions():
            submenu = action.menu()
            if submenu is not None:
                clone = menu.addMenu(action.text())
                clone.setStyleSheet(_menu_qss())
                clone.addActions(submenu.actions())
                clones.append(clone)
    # PySide 对 addMenu(str) 返回的 QMenu 可能按 Python 引用计数回收；
    # 必须由父菜单持住引用，否则菜单关闭后子菜单对象会先被销毁。
    menu._cloned_submenus = clones
    return menu


class SimpleTitleBar(QWidget):
    """自绘标题栏：拖动区 + 双击最大化 + 最小化/最大化/关闭 + 汉堡菜单。"""

    def __init__(self, window, height=32, autohide=False, show_menu=True):
        super().__init__(window)
        self.window = window
        self.setObjectName("themeTitleBar")
        # 自定义 QWidget 默认不绘制样式表背景，主窗口底色是浅色时会露出白条
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(height)
        self._autohide = bool(autohide)
        self._drag_offset = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 6, 0)
        layout.setSpacing(6)

        self.menu_button = None
        if show_menu:
            self._create_menu_button()

        self.title_label = QLabel("")
        self.title_label.setObjectName("titleBarTitle")
        self.title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.title_label)
        layout.addStretch(1)

        self.min_button = self._make_button("—", window.showMinimized, "最小化")
        self.max_button = self._make_button("□", self._toggle_maximize, "最大化")
        self.close_button = self._make_button("✕", window.close, "关闭")
        for btn in (self.min_button, self.max_button, self.close_button):
            layout.addWidget(btn)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(2500)
        self._hide_timer.timeout.connect(self._maybe_hide)
        self.refresh_style()
        self.update_title()

    def _create_menu_button(self):
        """汉堡菜单入口：菜单栏隐藏时仍能进入全部应用菜单。"""
        if self.menu_button is not None:
            return
        button = QToolButton()
        button.setObjectName("titleBarMenu")
        button.setText("☰")
        button.setFixedSize(26, 24)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(self._show_system_menu)
        self.layout().insertWidget(0, button)
        self.menu_button = button

    def set_menu_visible(self, visible):
        if visible:
            self._create_menu_button()
            self.menu_button.show()
        elif self.menu_button is not None:
            self.menu_button.hide()

    def _make_button(self, text, slot, tip):
        btn = QToolButton()
        btn.setObjectName("titleBarButton")
        btn.setText(text)
        btn.setToolTip(tip)
        btn.setFixedSize(34, 24)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.clicked.connect(slot)
        return btn

    def update_title(self):
        try:
            title = self.window.windowTitle() or "GuangYu"
            theme = getattr(getattr(self.window, 'layout_engine', None), 'spec', None)
            if theme is not None:
                title = f"{title}  ·  {theme.name_default}"
            self.title_label.setText(title)
        except Exception:
            self.title_label.setText(self.window.windowTitle())

    def refresh_style(self):
        skin_qss = _section_qss(self.window, 'titlebar')
        if skin_qss:
            self.setStyleSheet(skin_qss)
            return
        c = AppStyles._get_colors()
        accent = c.get('accent', '#4a9eff')
        text = AppStyles.get_color('player_panel_text')
        self.setStyleSheet(
            "QWidget#themeTitleBar {"
            f" background-color: {c.get('player_panel', c.get('window', '#1e1e1e'))};"
            f" border-bottom: 1px solid {c.get('border_thin', c.get('mid', '#3a3a3a'))};"
            "}"
            "QLabel#titleBarTitle {"
            f" color: {text}; font-size: 13px; font-weight: 600; padding-left: 2px;"
            "}"
            "QToolButton#titleBarMenu {"
            f" color: {text}; background: transparent; border: none; font-size: 15px;"
            "}"
            "QToolButton#titleBarMenu:hover {"
            f" background-color: {c.get('hover_bg', accent)}; border-radius: 5px;"
            "}"
            "QToolButton#titleBarButton {"
            f" color: {text}; background: transparent; border: none; font-size: 14px;"
            "}"
            "QToolButton#titleBarButton:hover {"
            f" background-color: {c.get('hover_bg', accent)}; border-radius: 5px;"
            "}"
        )

    # ------------------------------------------------------------------
    def _toggle_maximize(self):
        if self.window.isMaximized():
            self.window.showNormal()
        else:
            self.window.showMaximized()
        self.update_max_button()

    def update_max_button(self):
        self.max_button.setText("❐" if self.window.isMaximized() else "□")

    def _show_system_menu(self):
        menu = build_system_menu(self.window, self)
        menu.exec(self.menu_button.mapToGlobal(self.menu_button.rect().bottomLeft()))

    # ------------------------------------------------------------------
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window.windowHandle()
            if handle is not None:
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):
        # 右键标题栏 = 系统菜单；顶部导航主题没有汉堡按钮时也能用
        menu = build_system_menu(self.window, self)
        menu.exec(event.globalPos())
        event.accept()

    def enterEvent(self, event):
        self.show_temporarily()
        super().enterEvent(event)

    def show_temporarily(self):
        if not self._autohide:
            return
        self.show()
        self.raise_()
        self._hide_timer.start()

    def _maybe_hide(self):
        if not self._autohide:
            return
        self.hide()


class SimpleStatusBar(QWidget):
    """主题自绘状态栏：用于没有原生状态栏的皮肤（如 Winamp 的 LED 条）。"""

    def __init__(self, window, height=22):
        super().__init__(window)
        self.window = window
        self.setObjectName("themeStatusBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(height)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(8)
        self.left_label = QLabel("READY")
        self.left_label.setObjectName("themeStatusLeft")
        self.right_label = QLabel("")
        self.right_label.setObjectName("themeStatusRight")
        layout.addWidget(self.left_label)
        layout.addStretch(1)
        layout.addWidget(self.right_label)

    def update_info(self):
        engine = getattr(self.window, 'layout_engine', None)
        theme = getattr(engine, 'spec', None)
        name = getattr(theme, 'name_default', '') if theme is not None else ''
        self.left_label.setText(f"READY · {name}" if name else "READY")
        # 右侧显示当前状态栏文字（播放状态/分辨率由主窗口维护时自动跟随）
        try:
            native = self.window.statusBar()
            self.right_label.setText(native.currentMessage() if native is not None else '')
        except RuntimeError:
            self.right_label.setText('')

    def refresh_style(self):
        skin_qss = _section_qss(self.window, 'statusbar')
        if skin_qss:
            self.setStyleSheet(skin_qss)
            return
        c = AppStyles._get_colors()
        accent = c.get('accent', '#39ff6a')
        text = AppStyles.get_color('player_panel_text')
        self.setStyleSheet(
            "QWidget#themeStatusBar {"
            " background-color: #0d0d0d;"
            f" border-top: 1px solid {accent};"
            "}"
            "QLabel#themeStatusLeft {"
            f" color: {accent}; font-size: 10px; font-weight: 700; letter-spacing: 1px;"
            "}"
            "QLabel#themeStatusRight {"
            f" color: {text}; font-size: 10px;"
            "}"
        )


class WindowChromeManager(QObject):
    """按布局主题应用窗口外壳，并提供原生回退。"""

    RESIZE_MARGIN = 6

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.titlebar = None
        self.statusbar = None
        self.frameless = False
        self._statusbar_style = 'native'
        self._applied = False
        window.installEventFilter(self)
        central = getattr(window, 'central_widget', None)
        if central is not None:
            central.setMouseTracking(True)
            central.installEventFilter(self)
        # 鼠标在视频面上时也要能触发极简标题栏与边缘缩放
        for name in ('video_frame', 'video_widget'):
            widget = getattr(window, name, None)
            if widget is not None:
                try:
                    widget.setMouseTracking(True)
                    widget.installEventFilter(self)
                except RuntimeError:
                    pass
        self._cursor = Qt.CursorShape.ArrowCursor

    # ------------------------------------------------------------------
    def apply(self, spec, force_native=False):
        """应用主题外壳；force_native 时强制回退原生窗口。"""
        try:
            use_frameless = (spec.window_chrome == 'frameless') and not force_native
            self._ensure_titlebar(spec)
            if use_frameless:
                self._apply_frameless(spec)
            else:
                self._restore_native()
            # 强制原生外壳是兼容模式：主题的汉堡/顶部导航会随自绘标题栏一起
            # 失效，此时必须回退到经典菜单栏 + 原生状态栏，否则用户没有入口。
            if force_native:
                self._apply_menu('classic')
                self._apply_statusbar('native')
            else:
                self._apply_menu(spec.menu_style)
                self._apply_statusbar(spec.statusbar_style)
            self._applied = True
        except Exception as e:
            logger.error(f"应用窗口外壳失败，回退原生窗口: {e}", exc_info=True)
            try:
                self._restore_native()
            except Exception:
                pass

    def _ensure_titlebar(self, spec):
        height = getattr(spec, 'titlebar_height', 0) or {
            'minimal': 30, 'winamp': 30, 'tivimate': 34}.get(spec.id, 36)
        autohide = spec.titlebar == 'custom_autohide'
        show_menu = spec.menu_style in ('hamburger', 'hidden')
        if self.titlebar is None:
            self.titlebar = SimpleTitleBar(self.window, height, autohide, show_menu)
        else:
            self.titlebar.setFixedHeight(height)
            self.titlebar._autohide = autohide
            self.titlebar.set_menu_visible(show_menu)
        self.titlebar.refresh_style()
        self.titlebar.update_title()

    def _apply_frameless(self, spec):
        win = self.window
        if not win.windowFlags() & Qt.WindowType.FramelessWindowHint:
            was_max = win.isMaximized()
            win.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
            win.show()
            if was_max:
                win.showMaximized()
        self.frameless = True
        old_bar = getattr(win, '_title_bar', None)
        if old_bar is not None:
            old_bar.hide()
        self._install_titlebar(spec)
        if self.titlebar is not None:
            self.titlebar.setVisible(spec.titlebar != 'custom_autohide')
            self.titlebar.raise_()
            if spec.titlebar == 'custom_autohide':
                self.titlebar.hide()

    def _install_titlebar(self, spec):
        bar = self.titlebar
        if bar is None:
            return
        main_layout = getattr(self.window, 'main_layout', None)
        if main_layout is not None:
            if main_layout.indexOf(bar) < 0:
                bar.setParent(self.window.central_widget)
                main_layout.insertWidget(0, bar)
        bar.show()
        bar.update_title()

    def _restore_native(self):
        win = self.window
        if win.windowFlags() & Qt.WindowType.FramelessWindowHint:
            was_max = win.isMaximized()
            win.setWindowFlag(Qt.WindowType.FramelessWindowHint, False)
            win.show()
            if was_max:
                win.showMaximized()
        self.frameless = False
        old_bar = getattr(win, '_title_bar', None)
        if old_bar is not None:
            # 原生窗口自带系统标题栏，旧的自绘标题栏必须隐藏，避免双标题栏
            old_bar.hide()
        if self.titlebar is not None:
            self.titlebar.hide()
            main_layout = getattr(self.window, 'main_layout', None)
            if main_layout is not None and main_layout.indexOf(self.titlebar) >= 0:
                main_layout.removeWidget(self.titlebar)

    def _apply_menu(self, menu_style):
        menubar = getattr(self.window, '_custom_menu_bar', None)
        if menubar is None:
            return
        visible = menu_style in ('classic',)
        menubar.setVisible(visible)
        if self.titlebar is not None and self.titlebar.menu_button is not None:
            self.titlebar.menu_button.setVisible(menu_style in ('hamburger', 'hidden'))

    def _apply_statusbar(self, style):
        self._statusbar_style = style
        bar = self.window.statusBar() if hasattr(self.window, 'statusBar') else None
        if bar is not None:
            bar.setVisible(style == 'native')
        if style != 'custom':
            if self.statusbar is not None:
                self.statusbar.hide()
            return
        if self.statusbar is None:
            self.statusbar = SimpleStatusBar(self.window)
            layout = getattr(self.window, 'main_layout', None)
            if layout is not None:
                layout.addWidget(self.statusbar)
        self.statusbar.refresh_style()
        self.statusbar.update_info()
        self.statusbar.setVisible(True)

    def show_app_menu(self, anchor):
        """在指定按钮下方弹出系统/应用菜单（顶部导航的「更多」入口）。"""
        menu = build_system_menu(self.window, self.window)
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def is_frameless(self):
        return self.frameless

    # ------------------------------------------------------------------
    def eventFilter(self, obj, event):
        win = self.window
        try:
            if obj is win and event.type() == QEvent.Type.WindowStateChange:
                if self.titlebar is not None:
                    self.titlebar.update_max_button()
                    if win.isFullScreen():
                        self.titlebar.hide()
                    elif self.frameless and self.titlebar._autohide:
                        self.titlebar.hide()
                    elif self.frameless:
                        self.titlebar.show()
                if self.statusbar is not None:
                    if win.isFullScreen():
                        self.statusbar.hide()
                    elif self._statusbar_style == 'custom':
                        self.statusbar.show()
            if obj is win and event.type() == QEvent.Type.ScreenChangeInternal:
                if self.titlebar is not None:
                    self.titlebar.update_title()
            if self.frameless and not win.isFullScreen() and event.type() in (
                    QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress):
                if self._handle_edge_event(obj, event):
                    return True
            if self.frameless and event.type() == QEvent.Type.MouseMove:
                # 极简主题：鼠标靠近顶部时临时显示标题栏
                if self.titlebar is not None and self.titlebar._autohide:
                    if event.globalPosition().y() - win.frameGeometry().top() <= 8:
                        self.titlebar.show_temporarily()
        except RuntimeError:
            pass
        return super().eventFilter(obj, event)

    def _handle_edge_event(self, obj, event):
        """无边框缩放：靠近窗口边缘时改用系统缩放。"""
        pos = event.globalPosition().toPoint()
        geo = self.window.frameGeometry()
        margin = self.RESIZE_MARGIN
        edges = Qt.Edge(0)
        if pos.x() - geo.left() <= margin:
            edges |= Qt.Edge.LeftEdge
        if geo.right() - pos.x() <= margin:
            edges |= Qt.Edge.RightEdge
        if pos.y() - geo.top() <= margin:
            edges |= Qt.Edge.TopEdge
        if geo.bottom() - pos.y() <= margin:
            edges |= Qt.Edge.BottomEdge
        if event.type() == QEvent.Type.MouseMove:
            cursor = Qt.CursorShape.ArrowCursor
            if edges in (Qt.Edge.LeftEdge, Qt.Edge.RightEdge):
                cursor = Qt.CursorShape.SizeHorCursor
            elif edges in (Qt.Edge.TopEdge, Qt.Edge.BottomEdge):
                cursor = Qt.CursorShape.SizeVerCursor
            elif edges:
                cursor = Qt.CursorShape.SizeFDiagCursor
            if cursor != self._cursor:
                self._cursor = cursor
                QApplication.setOverrideCursor(QCursor(cursor))
            return False
        if event.type() == QEvent.Type.MouseButtonPress and edges:
            handle = self.window.windowHandle()
            if handle is not None and event.button() == Qt.MouseButton.LeftButton:
                QApplication.restoreOverrideCursor()
                self._cursor = Qt.CursorShape.ArrowCursor
                return handle.startSystemResize(edges)
        return False
