"""主题自带控制条：复用原控制行，保证每套主题只有一条底栏。

原浮动控制面板里的 control_row 已接好播放/进度/音量逻辑，这里只搬家：
* embedded/embedded_potplayer/embedded_combined/embedded_bevel：停靠在主窗口底部；
  embedded_potplayer 是 PotPlayer 的扁平紧凑深色底栏，常驻不自动隐藏；
* overlay/overlay_autohide：浮在视频上，后者自动隐藏；
* floating（classic）：不创建，继续用原浮动控制面板。
"""

from datetime import datetime

from PySide6.QtCore import QEvent, QSize, QTimer, Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QSizePolicy, QSlider, QSpacerItem,
    QToolButton, QVBoxLayout, QWidget,
)

from core.log_manager import global_logger as logger
from ui.styles import AppStyles


def _skin_section(window):
    """控制条样式由皮肤包驱动；classic/无皮肤时返回空串走内置绘制。"""
    try:
        from ui.skin_registry import section_qss
        return section_qss(window, 'controlbar')
    except Exception:
        return ''


def _iter_widgets(layout):
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item is None:
            continue
        widget = item.widget()
        if widget is not None:
            yield widget
        elif item.layout() is not None:
            yield from _iter_widgets(item.layout())


class ThemeControlBar(QFrame):
    # 皮肤包可覆盖的传输按钮图标：属性名 -> 逻辑图标名
    _TRANSPORT_ICONS = (
        ('prev_ch_button', 'prev'),
        ('next_ch_button', 'next'),
        ('stop_button', 'stop'),
        ('volume_button', 'volume'),
        ('more_button', 'more'),
        ('fullscreen_button', 'fullscreen'),
    )

    def __init__(self, window, style='embedded', height=46, accent='',
                 icon_size=0, button_size=(), fs_autohide=False, autohide_ms=3000,
                 control_order=(), spacing=0, margins=(), progress='inline',
                 seek_height=3, volume_width=0, icon_color='',
                 panel_icon_color='', panel_side='left'):
        super().__init__(window)
        self.window = window
        self.setObjectName("themeControlBar")
        self._style = style
        if style.startswith('overlay'):
            # 视频是原生 mpv 子窗口，覆盖式控制条也要原生 + 置顶
            self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
            self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self._accent = accent
        self._attached = False
        self._row_index = -1
        self._dragging = False
        self._saved_styles = {}
        self._saved_icons = {}
        self._saved_row_spacing = None
        self._progress_moved = False
        self._progress_spacer = None
        self._progress_lead = None
        self._volume_moved = False
        self._volume_icon = None
        self._volume_gap = None
        self._volume_icon_gap = None
        self._time_sep = None
        self._time_names = {}
        self._chips_moved = False
        self._chips_max_lines = None
        self._panel_side = panel_side
        self._icon_size = int(icon_size or 0)
        self._button_size = tuple(button_size or ())
        self._control_order = tuple(control_order or ())
        self._saved_row_order = None
        # None = 未声明，保持控制行原间距；0 = 按钮格紧贴
        self._spacing = None if spacing is None else int(spacing)
        self._margins = tuple(margins or ())
        self._progress_mode = progress or 'inline'
        self._seek_height = int(seek_height or 3)
        self._volume_width = int(volume_width or 0)
        self._saved_volume_size = None
        self._icon_color = icon_color or ''
        self._panel_icon_color = panel_icon_color or ''
        # 全屏自动隐藏：窗口模式常驻，只有皮肤声明且进入全屏才启用
        self._fs_autohide = bool(fs_autohide)
        self._fs_autohide_ms = int(autohide_ms or 3000)
        self._fullscreen_active = False
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        outer = QVBoxLayout(self)
        if style == 'embedded_potplayer':
            outer.setContentsMargins(*(self._margins or (8, 0, 8, 0)))
            outer.setSpacing(0)
        else:
            outer.setContentsMargins(10, 4, 10, 4)
            outer.setSpacing(2)

        self._info_row = None
        if style == 'embedded_combined':
            self._info_row = QHBoxLayout()
            self._info_row.setSpacing(12)
            self._channel_label = QLabel('')
            self._channel_label.setObjectName("barChannel")
            self._program_label = QLabel('')
            self._program_label.setObjectName("barProgram")
            self._clock_label = QLabel('')
            self._clock_label.setObjectName("barClock")
            self._info_row.addWidget(self._channel_label)
            self._info_row.addWidget(self._program_label, 1)
            self._info_row.addWidget(self._clock_label)
            outer.addLayout(self._info_row)

        # PotPlayer 式细进度线：贴在视频下沿、按钮行之上，时间仍留在控制行里
        self._seek_host = None
        self._seek_layout = None
        if style == 'embedded_potplayer' and self._progress_mode == 'bottom':
            self._seek_host = QWidget(self)
            self._seek_host.setObjectName("themeControlSeek")
            self._seek_layout = QHBoxLayout(self._seek_host)
            # 原版进度线比按钮格再内缩一点，两侧留白比按钮行更宽
            inset = 6 if self._margins else 0
            left = (self._margins[0] if self._margins else 0) + inset
            right = (self._margins[2] if len(self._margins) > 2 else 0) + inset
            self._seek_layout.setContentsMargins(left, 0, right, 0)
            self._seek_layout.setSpacing(0)
            self._seek_host.setFixedHeight(self._seek_height)
            outer.addWidget(self._seek_host, 0)

        self._controls_host = QWidget(self)
        self._controls_host.setObjectName("themeControlRow")
        self._controls_layout = QHBoxLayout(self._controls_host)
        self._controls_layout.setContentsMargins(0, 0, 0, 0)
        self._controls_layout.setSpacing(4)
        outer.addWidget(self._controls_host, 1)

        self._status_label = None
        if style == 'embedded_bevel':
            self._status_label = QLabel('STATUS: PLAYING')
            self._status_label.setObjectName("winampStatus")
            self._status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._controls_layout.addWidget(self._status_label)

        self._panel_buttons = []
        # 面板按钮 = (面板 key, 图标名, 按钮)；状态色跟随面板实际可见性
        self._panel_items = []
        self._panel_active = {}
        self._panel_hooked = False
        if style in ('embedded', 'embedded_potplayer'):
            self._add_panel_button('playlist', 'list_view', '频道列表')
            self._add_panel_button('epg', 'calendar', '节目单')

        self._info_timer = QTimer(self)
        self._info_timer.setInterval(30000)
        self._info_timer.timeout.connect(self.update_info)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(3000)
        self._hide_timer.timeout.connect(self._maybe_hide)
        self._autohide = style == 'overlay_autohide'
        # 全屏隐藏定时器与窗口模式完全隔离：窗口模式永不启动
        self._fs_hide_timer = QTimer(self)
        self._fs_hide_timer.setSingleShot(True)
        self._fs_hide_timer.setInterval(self._fs_autohide_ms)
        self._fs_hide_timer.timeout.connect(self._maybe_hide_fullscreen)
        if self._fs_autohide and style == 'embedded_potplayer':
            # 过滤器只装一次：全屏里靠它感知鼠标移动恢复底栏
            for target in (window, getattr(window, 'central_widget', None),
                           getattr(window, 'video_frame', None)):
                if target is not None:
                    try:
                        target.installEventFilter(self)
                    except RuntimeError:
                        pass
        self.refresh_style()

    def _icon_rgb(self, panel=False):
        """皮肤声明的图标颜色；未声明时跟随面板文字色。"""
        color = self._panel_icon_color if panel else self._icon_color
        return color or AppStyles.get_color('player_panel_text')

    # ------------------------------------------------------------------
    def _add_panel_button(self, panel, icon_name, tip):
        btn = QToolButton()
        btn.setObjectName("barPanelButton")
        btn.setToolTip(tip)
        compact = self._style == 'embedded_potplayer'
        if self._button_size:
            btn.setFixedSize(int(self._button_size[0]), int(self._button_size[1]))
        else:
            btn.setFixedSize(22 if compact else 26, 22 if compact else 24)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._apply_panel_icon(btn, icon_name, False)
        btn.clicked.connect(lambda _checked=False, key=panel: self._toggle_panel(key))
        self._controls_layout.addWidget(btn)
        self._panel_buttons.append(btn)
        self._panel_items.append((panel, icon_name, btn))

    def _apply_panel_icon(self, btn, icon_name, active):
        """面板按钮图标：展开态用皮肤高亮色，收起态与底栏其它按钮同色。"""
        color = self._icon_rgb(panel=active)
        try:
            from ui.skin_registry import skin_icon
            path = skin_icon(self.window, icon_name, color, 15)
        except Exception:
            path = AppStyles.get_icon(icon_name, color, 15)
        if path:
            from PySide6.QtGui import QIcon
            btn.setIcon(QIcon(path))
            btn.setText('')
        else:
            btn.setText('☰')

    def _panel_shown(self, panel):
        """面板此刻是否真的展开着：页签打开、侧栏未折叠、且是当前页签。"""
        try:
            if not self.window.panel_vis.get_visible(panel):
                return False
        except Exception:
            return False
        sidebar = getattr(getattr(self.window, 'layout_engine', None),
                          '_sidebar', None)
        if sidebar is None or not sidebar.isVisible():
            return True
        if sidebar.collapsed:
            return False
        current = getattr(sidebar, 'current_tab', '')
        return (not current) or current == panel

    def sync_panel_buttons(self):
        """按钮显示状态与面板实际可见性对齐（外部开关面板也要跟上）。"""
        for panel, icon_name, btn in self._panel_items:
            active = self._panel_shown(panel)
            if self._panel_active.get(panel) == active:
                continue
            self._panel_active[panel] = active
            try:
                self._apply_panel_icon(btn, icon_name, active)
            except RuntimeError:
                pass

    def _toggle_panel(self, panel):
        """点一次切一次：展开的页签再点收起，其余情况展开并切到该页签。"""
        engine = getattr(self.window, 'layout_engine', None)
        toggle = getattr(engine, 'toggle_sidebar_panel', None)
        if callable(toggle):
            toggle(panel)
        else:
            self.window.panel_vis.toggle(panel)
        self.sync_panel_buttons()

    def _on_panel_state_changed(self, *_args):
        self.sync_panel_buttons()

    def _hook_panel_state(self):
        """面板显隐 / 侧栏折叠 / 页签切换都要同步按钮状态，只挂一次。"""
        if self._panel_hooked:
            return
        vis = getattr(self.window, 'panel_vis', None)
        if vis is not None:
            try:
                vis.add_listener(self._on_panel_state_changed)
            except Exception:
                pass
        sidebar = getattr(getattr(self.window, 'layout_engine', None),
                          '_sidebar', None)
        if sidebar is not None:
            for name in ('collapse_changed', 'tab_requested'):
                signal = getattr(sidebar, name, None)
                if signal is None:
                    continue
                try:
                    signal.connect(self._on_panel_state_changed)
                except Exception:
                    pass
        self._panel_hooked = True

    def _unhook_panel_state(self):
        if not self._panel_hooked:
            return
        vis = getattr(self.window, 'panel_vis', None)
        if vis is not None:
            try:
                vis.remove_listener(self._on_panel_state_changed)
            except Exception:
                pass
        sidebar = getattr(getattr(self.window, 'layout_engine', None),
                          '_sidebar', None)
        if sidebar is not None:
            for name in ('collapse_changed', 'tab_requested'):
                signal = getattr(sidebar, name, None)
                if signal is None:
                    continue
                try:
                    signal.disconnect(self._on_panel_state_changed)
                except Exception:
                    pass
        self._panel_hooked = False

    # ------------------------------------------------------------------
    def attach_controls(self):
        if self._attached:
            return
        row = getattr(self.window, 'control_row', None)
        floating = getattr(self.window, 'floating_layout', None)
        if row is None or floating is None:
            return
        self._row_index = -1
        for index in range(floating.count()):
            item = floating.itemAt(index)
            if item is not None and item.layout() is row:
                self._row_index = index
                break
        if self._row_index >= 0:
            floating.removeItem(row)
        old_parent = None
        dock = getattr(self.window, 'floating_dock', None)
        if dock is not None:
            old_parent = dock.widget()
        if old_parent is not None:
            for widget in _iter_widgets(row):
                widget.setParent(self._controls_host)
        self._controls_layout.addLayout(row)
        self._attached = True
        if self._spacing is not None and self._saved_row_spacing is None:
            self._saved_row_spacing = row.spacing()
            row.setSpacing(self._spacing)
        self._apply_control_order()
        self._apply_transport_icons()
        self._apply_progress_mode()
        self._attach_time_separator()
        self._attach_media_chips()
        self._apply_panel_side()
        self._apply_volume_width()
        self._hook_panel_state()
        self.sync_panel_buttons()

    def _apply_progress_mode(self):
        """把进度滑块搬到视频下沿的细线里（PotPlayer）或留在控制行内。

        原版这条细线上右边还有音量条，一起搬过去；音量喇叭按钮仍留在按钮格。
        音量条与进度线之间留出间隔并补一个喇叭图标，避免两条轨道首尾相接
        看成一条长线。
        """
        slider = getattr(self.window, 'program_progress', None)
        group = getattr(self.window, 'progress_group', None)
        if slider is None or group is None or self._seek_layout is None:
            return
        if self._progress_moved:
            return
        group.removeWidget(slider)
        self._seek_layout.addWidget(slider, 1)
        volume = getattr(self.window, 'volume_slider', None)
        if volume is not None:
            # 进度线与音量条之间的空白（原版同样断开，不连成一条）
            self._volume_gap = QSpacerItem(
                14, 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
            self._seek_layout.addItem(self._volume_gap)
            self._volume_icon = self._make_volume_icon()
            if self._volume_icon is not None:
                self._seek_layout.addWidget(self._volume_icon, 0)
                self._volume_icon_gap = QSpacerItem(
                    4, 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
                self._seek_layout.addItem(self._volume_icon_gap)
            # 音量条走独立的 QSS 规则（轨道更暗、非强调色填充），与进度线区分
            volume.setObjectName('barVolumeSlider')
            volume.setStyleSheet(volume.styleSheet())
            self._seek_layout.addWidget(volume, 0)
            self._volume_moved = True
        # 滑块搬走后两个时间标签会被行的拉伸撑到半条底栏，补一个弹簧收回右侧
        if self._progress_spacer is None:
            self._progress_spacer = QSpacerItem(
                0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            group.addItem(self._progress_spacer)
        # 原版时间文字与最后一个按钮格之间留了一段空隙
        if self._progress_lead is None:
            self._progress_lead = QSpacerItem(
                12, 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
            group.insertItem(0, self._progress_lead)
        self._progress_moved = True

    def _make_volume_icon(self):
        """音量条左端的小喇叭：只做视觉锚点，不接管点击（按钮格里的喇叭仍可用）。"""
        if self._seek_host is None:
            return None
        color = self._icon_rgb()
        try:
            from ui.skin_registry import skin_icon
            path = skin_icon(self.window, 'volume', color, 13)
        except Exception:
            path = AppStyles.get_icon('volume', color, 13)
        if not path:
            return None
        from PySide6.QtGui import QPixmap
        label = QLabel(self._seek_host)
        label.setObjectName("themeControlVolumeIcon")
        label.setFixedSize(14, self._seek_height)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setPixmap(QPixmap(path))
        return label

    def _attach_time_separator(self):
        """时间显示成「当前 / 总长」：两个既有时间标签中间插一个斜杠。

        两个标签保留各自更新链路，宽度按 8 字符（--:--:--）固定，
        时长位数变化时不会左右跳动；起止标签分别右/左对齐，斜杠居中不漂移。
        """
        group = getattr(self.window, 'progress_group', None)
        start = getattr(self.window, 'progress_start', None)
        end = getattr(self.window, 'progress_end', None)
        if group is None or start is None or end is None or self._time_sep is not None:
            return
        sep = QLabel('/')
        sep.setObjectName("barTimeSep")
        sep.setAlignment(Qt.AlignmentFlag.AlignCenter)
        index = group.indexOf(end)
        group.insertWidget(index if index >= 0 else group.count(), sep)
        self._time_sep = sep
        from PySide6.QtGui import QFontMetrics
        for label, name in ((start, 'barTimeStart'), (end, 'barTimeEnd')):
            self._time_names[label] = label.objectName()
            label.setObjectName(name)
            label.setMinimumWidth(
                QFontMetrics(label.font()).horizontalAdvance('--:--:--') + 2)
        start.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        end.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    def _restore_time_separator(self):
        if self._time_sep is None:
            return
        group = getattr(self.window, 'progress_group', None)
        if group is not None:
            group.removeWidget(self._time_sep)
        self._time_sep.deleteLater()
        self._time_sep = None
        for label, name in list(self._time_names.items()):
            try:
                label.setObjectName(name)
                label.setMinimumWidth(0)
                label.setAlignment(
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            except RuntimeError:
                pass
        self._time_names.clear()

    def _attach_media_chips(self):
        """把媒体徽章行（硬解/编码/分辨率/HDR…）搬进底栏：时间之后、右侧图标组之前。

        紧凑密度主题原本会把徽章行藏起来（浮动面板被压成一条细控制条），
        收进底栏后要显式显示，否则底栏只剩时间、没有任何状态信息。
        """
        chips = getattr(self.window, 'media_chips', None)
        group = getattr(self.window, 'progress_group', None)
        if chips is None or group is None or self._chips_moved:
            return
        row = getattr(self.window, 'media_row', None)
        if row is not None:
            row.removeWidget(chips)
        chips.setParent(self._controls_host)
        # 底栏只有一行高度，禁止徽章行折成两行把控制行撑高
        self._chips_max_lines = getattr(chips, 'MAX_LINES', 2)
        chips.MAX_LINES = 1
        # 徽章行自己会占满剩余宽度：留着弹簧会让它只分到一部分宽，
        # 放不下就弹出「…」溢出徽章，看起来像多余的占位
        if self._progress_spacer is not None:
            group.removeItem(self._progress_spacer)
        # 紧凑内联：去掉胶囊底与「…」溢出提示
        chips.set_compact(True)
        # 不带对齐参数，否则布局不会让徽章行横向撑开（只会拿到 sizeHint 宽）
        group.addWidget(chips, 0)
        chips.setVisible(True)
        chips.relayout()
        self._chips_moved = True

    def _restore_media_chips(self):
        chips = getattr(self.window, 'media_chips', None)
        if chips is None or not self._chips_moved:
            return
        group = getattr(self.window, 'progress_group', None)
        if group is not None:
            group.removeWidget(chips)
            # 徽章行搬走后把弹簧还给时间行，时间仍靠左
            if self._progress_spacer is not None:
                group.addItem(self._progress_spacer)
        row = getattr(self.window, 'media_row', None)
        if row is not None:
            row.insertWidget(0, chips, 1)
        if self._chips_max_lines is not None:
            chips.MAX_LINES = self._chips_max_lines
            self._chips_max_lines = None
        chips.set_compact(False)
        chips.setVisible(not bool(getattr(self.window, '_control_bar_compact', False)))
        self._chips_moved = False

    def _restore_progress_mode(self):
        slider = getattr(self.window, 'program_progress', None)
        group = getattr(self.window, 'progress_group', None)
        if not self._progress_moved or slider is None or group is None:
            return
        try:
            self._seek_layout.removeWidget(slider)
            # 先拆掉斜杠，恢复「开始 / 滑块 / 结束」的原始下标
            self._restore_time_separator()
            if self._progress_spacer is not None:
                group.removeItem(self._progress_spacer)
                self._progress_spacer = None
            if self._progress_lead is not None:
                group.removeItem(self._progress_lead)
                self._progress_lead = None
            # 原控制行顺序：开始时间、滑块、结束时间
            group.insertWidget(1, slider, 1)
            if self._volume_moved:
                volume = getattr(self.window, 'volume_slider', None)
                row = getattr(self.window, 'control_row', None)
                if volume is not None:
                    self._seek_layout.removeWidget(volume)
                    # 音量条恢复常规样式（objectName 决定 QSS 规则）
                    volume.setObjectName('')
                    volume.setStyleSheet(volume.styleSheet())
                self._drop_volume_decorations()
                if volume is not None and row is not None:
                    # 音量条回到音喇叭按钮右边
                    btn = getattr(self.window, 'volume_button', None)
                    idx = row.indexOf(btn) if btn is not None else -1
                    if idx >= 0:
                        row.insertWidget(idx + 1, volume)
                    else:
                        row.addWidget(volume)
                self._volume_moved = False
        except RuntimeError:
            pass
        self._progress_moved = False

    def _drop_volume_decorations(self):
        """移除音量条前的间隔与喇叭图标，切回其它主题时不留残余控件。"""
        if self._seek_layout is None:
            return
        if self._volume_icon is not None:
            self._seek_layout.removeWidget(self._volume_icon)
            self._volume_icon.deleteLater()
            self._volume_icon = None
        for name in ('_volume_gap', '_volume_icon_gap'):
            item = getattr(self, name, None)
            if item is not None:
                self._seek_layout.removeItem(item)
                setattr(self, name, None)

    def _apply_volume_width(self):
        """PotPlayer 音量条很短，宽度由皮肤声明；切回 classic 时还原。"""
        slider = getattr(self.window, 'volume_slider', None)
        if slider is None or self._volume_width <= 0 or self._saved_volume_size:
            return
        self._saved_volume_size = (
            slider.minimumWidth(), slider.maximumWidth(), slider.width())
        slider.setFixedWidth(self._volume_width)

    def _restore_volume_width(self):
        slider = getattr(self.window, 'volume_slider', None)
        if slider is None or not self._saved_volume_size:
            return
        min_w, max_w, width = self._saved_volume_size
        try:
            slider.setMinimumWidth(min_w)
            slider.setMaximumWidth(max_w)
            if width > 0:
                slider.resize(width, slider.height())
        except RuntimeError:
            pass
        self._saved_volume_size = None

    def _apply_panel_side(self):
        """面板按钮放到控制行右侧（PotPlayer 的列表/节目单入口在右边）。"""
        if not self._panel_buttons or self._panel_side != 'right':
            return
        for btn in self._panel_buttons:
            self._controls_layout.removeWidget(btn)
            self._controls_layout.addWidget(btn, 0)
        # 「更多」跟着图标组贴到最右端：原版这里是最右的菜单键，
        # 留在徽章后面会被看成「徽章溢出提示」。
        row = getattr(self.window, 'control_row', None)
        more = getattr(self.window, 'more_button', None)
        if row is not None and more is not None:
            row.removeWidget(more)
            self._controls_layout.addWidget(more, 0)

    def _restore_more_button(self):
        """「更多」回到控制行内：切回经典主题时排布/控件归属与原布局一致。"""
        row = getattr(self.window, 'control_row', None)
        more = getattr(self.window, 'more_button', None)
        if row is None or more is None:
            return
        if more.parent() is self._controls_host:
            self._controls_layout.removeWidget(more)
            row.addWidget(more, 0)

    def _control_targets(self):
        """底栏逻辑名 -> (kind, 控件/布局)，供皮肤重排使用。"""
        w = self.window
        return {
            'prev': ('widget', getattr(w, 'prev_ch_button', None)),
            'play': ('widget', getattr(w, 'play_button', None)),
            'next': ('widget', getattr(w, 'next_ch_button', None)),
            'stop': ('widget', getattr(w, 'stop_button', None)),
            'progress': ('layout', getattr(w, 'progress_group', None)),
            'volume': ('widget', getattr(w, 'volume_button', None)),
            'volume_slider': ('widget', getattr(w, 'volume_slider', None)),
            'more': ('widget', getattr(w, 'more_button', None)),
            'fullscreen': ('widget', getattr(w, 'fullscreen_button', None)),
        }

    def _row_order(self):
        row = getattr(self.window, 'control_row', None)
        if row is None:
            return ()
        targets = self._control_targets()
        keys = []
        for index in range(row.count()):
            item = row.itemAt(index)
            for key, (kind, obj) in targets.items():
                if obj is None:
                    continue
                if kind == 'layout' and item.layout() is obj:
                    keys.append(key)
                    break
                if kind == 'widget' and item.widget() is obj:
                    keys.append(key)
                    break
        return tuple(keys)

    def _reorder_row(self, order):
        row = getattr(self.window, 'control_row', None)
        if row is None:
            return
        targets = self._control_targets()
        items = {}
        leftovers = []
        while row.count():
            item = row.takeAt(0)
            matched = None
            for key, (kind, obj) in targets.items():
                if obj is None:
                    continue
                if kind == 'layout' and item.layout() is obj:
                    matched = key
                    break
                if kind == 'widget' and item.widget() is obj:
                    matched = key
                    break
            if matched and matched not in items:
                items[matched] = item
            elif item.widget() is not None or item.layout() is not None:
                leftovers.append(item)
        for key in order:
            item = items.pop(key, None)
            if item is None:
                continue
            if item.widget() is not None:
                row.addWidget(item.widget(), 0)
            elif item.layout() is not None:
                row.addLayout(item.layout(), 1 if key == 'progress' else 0)
        for item in list(items.values()) + leftovers:
            if item.widget() is not None:
                row.addWidget(item.widget(), 0)
            elif item.layout() is not None:
                row.addLayout(item.layout(), 1 if item.layout() is targets['progress'][1] else 0)

    def _apply_control_order(self):
        """皮肤声明的按钮排布；未声明时保持主程序默认排布。"""
        if not self._control_order:
            return
        if self._saved_row_order is None:
            self._saved_row_order = self._row_order()
        self._reorder_row(self._control_order)

    def _restore_control_order(self):
        if self._saved_row_order:
            self._reorder_row(self._saved_row_order)

    def _apply_transport_icons(self):
        """传输按钮图标/尺寸优先由皮肤包决定，缺资源时保留原图标。"""
        try:
            from PySide6.QtGui import QIcon
            from ui.skin_registry import skin_icon
        except Exception:
            return
        color = self._icon_rgb()
        targets = list(self._TRANSPORT_ICONS)
        try:
            pc = getattr(self.window, 'player_controller', None)
            play_name = AppStyles.play_icon_name(
                bool(getattr(pc, 'is_playing', False)),
                bool(getattr(pc, 'is_paused', False)))
        except Exception:
            play_name = 'play'
        targets.append(('play_button', play_name))
        for attr, name in targets:
            btn = getattr(self.window, attr, None)
            if btn is None:
                continue
            if btn not in self._saved_icons:
                # 皮肤图标/尺寸是临时覆盖，切回 classic 必须还原原按钮
                self._saved_icons[btn] = (
                    btn.icon(), btn.iconSize(),
                    btn.minimumSize(), btn.maximumSize())
            path = skin_icon(self.window, name, color, self._icon_size or 16)
            if path:
                btn.setIcon(QIcon(path))
            if self._icon_size:
                btn.setIconSize(QSize(self._icon_size, self._icon_size))
            if self._button_size:
                btn.setFixedSize(int(self._button_size[0]),
                                 int(self._button_size[1]))

    def detach_controls(self):
        if not self._attached:
            return
        self._unhook_panel_state()
        self.set_fullscreen_active(False)
        self._fs_hide_timer.stop()
        # 先把「更多」放回控制行，再按保存的顺序重排，否则会漏掉它
        self._restore_more_button()
        self._restore_control_order()
        self._restore_media_chips()
        self._restore_progress_mode()
        self._restore_volume_width()
        row = getattr(self.window, 'control_row', None)
        if row is not None and self._saved_row_spacing is not None:
            try:
                row.setSpacing(self._saved_row_spacing)
            except RuntimeError:
                pass
            self._saved_row_spacing = None
        floating = getattr(self.window, 'floating_layout', None)
        dock = getattr(self.window, 'floating_dock', None)
        container = dock.widget() if dock is not None else None
        self._controls_layout.removeItem(row)
        if container is not None:
            for widget in _iter_widgets(row):
                widget.setParent(container)
        self._restore_saved_styles()
        if floating is not None and row is not None:
            index = self._row_index if self._row_index >= 0 else floating.count()
            floating.insertLayout(index, row)
        self._attached = False

    def _restore_saved_styles(self):
        for widget, qss in list(self._saved_styles.items()):
            try:
                widget.setStyleSheet(qss)
            except RuntimeError:
                pass
        self._saved_styles.clear()
        for widget, (icon, icon_size, min_size, max_size) in list(
                self._saved_icons.items()):
            try:
                widget.setIcon(icon)
                widget.setIconSize(icon_size)
                widget.setMinimumSize(min_size)
                widget.setMaximumSize(max_size)
            except RuntimeError:
                pass
        self._saved_icons.clear()

    # ------------------------------------------------------------------
    def refresh_style(self):
        self._apply_bar_style()
        # 皮肤/配色变了，按钮图标要按新的高亮色重画
        self._panel_active.clear()
        self.sync_panel_buttons()

    def _apply_bar_style(self):
        skin_qss = _skin_section(self.window)
        if skin_qss:
            self._apply_skin_style(skin_qss)
            self._apply_transport_icons()
            return
        c = AppStyles._get_colors()
        accent = self._accent or c.get('accent', '#4a9eff')
        text = AppStyles.get_color('player_panel_text')
        if self._style == 'embedded_potplayer':
            self._apply_potplayer_style(c, accent)
            return
        radius = 10 if self._style in ('overlay', 'overlay_autohide') else 0
        border = '1px solid %s' % c.get('border_thin', c.get('mid', '#3a3a3a'))
        if self._style == 'embedded_bevel':
            border = '2px solid %s' % accent
        self.setStyleSheet(
            "QFrame#themeControlBar {"
            f" background-color: {c.get('player_panel', c.get('window', '#1e1e1e'))};"
            f" border: {border}; border-radius: {radius}px;"
            "}"
            "QLabel#barChannel {"
            f" color: {accent}; font-size: 15px; font-weight: 700;"
            "}"
            "QLabel#barProgram {"
            f" color: {text}; font-size: 13px;"
            "}"
            "QLabel#barClock {"
            f" color: {text}; font-size: 13px; font-weight: 600;"
            "}"
            "QLabel#winampStatus {"
            f" color: {accent}; font-size: 11px; font-family: monospace; padding-right: 4px;"
            "}"
        )
        if self._style == 'embedded_bevel':
            self.setStyleSheet(self.styleSheet() + (
                "QFrame#themeControlBar QToolButton {"
                f" background-color: {c.get('window', '#1e1e1e')};"
                f" border: 2px outset {accent}; border-radius: 3px;"
                "}"
                "QFrame#themeControlBar QToolButton:pressed { border-style: inset; }"
            ))
        for btn in self._panel_buttons:
            btn.setStyleSheet(AppStyles.player_button_style())

    def _apply_skin_style(self, qss):
        """皮肤包控制的底栏样式：同一份 QSS 落到容器与控件行。

        Qt 的子控件样式会覆盖父级级联，因此进度条/按钮必须各自套一遍，
        否则皮肤里的 QToolButton/QSlider 规则会被旧的 per-widget 样式顶掉。
        """
        self.setStyleSheet(qss)
        # 进度滑块/音量条可能已被搬到细线带里，整条底栏的子孙控件都套一遍
        for widget in self.findChildren(QWidget):
            if widget not in self._saved_styles:
                self._saved_styles[widget] = widget.styleSheet()
            widget.setStyleSheet(qss)
        for btn in self._panel_buttons:
            if btn not in self._saved_styles:
                self._saved_styles[btn] = btn.styleSheet()
            btn.setStyleSheet(qss)

    def _apply_potplayer_style(self, c, accent):
        """PotPlayer 扁平紧凑底栏：小图标、无圆角大块、细进度条。"""
        panel_bg = c.get('player_panel', c.get('window', '#1e1e1e'))
        text = c.get('player_panel_secondary', c.get('player_panel_text', '#cfcfcf'))
        self.setStyleSheet(
            "QFrame#themeControlBar {"
            f" background-color: {panel_bg}; border: none;"
            " border-top: 1px solid #303030; border-radius: 0px;"
            "}"
        )
        button_qss = (
            "QToolButton {"
            " background: transparent; border: none; border-radius: 3px;"
            f" color: {text}; padding: 0px; margin: 0px;"
            "}"
            "QToolButton:hover { background-color: rgba(255,255,255,0.12); }"
            "QToolButton:pressed { background-color: rgba(255,255,255,0.22); }"
            "QToolButton:checked {"
            f" background-color: {accent}; color: #111111;"
            "}"
            "QToolButton:focus { border: none; }"
        )
        slider_qss = (
            "QSlider { background: transparent; }"
            "QSlider::groove:horizontal {"
            f" background: {c.get('player_slider_track', '#3a3a3a')};"
            " height: 3px; border: none; border-radius: 1px;"
            "}"
            "QSlider::sub-page:horizontal {"
            f" background: {accent}; height: 3px; border-radius: 1px;"
            "}"
            "QSlider::handle:horizontal {"
            " background: #e8e8e8; width: 8px; height: 8px;"
            " margin: -3px 0; border: none; border-radius: 4px;"
            "}"
        )
        label_qss = (
            "QLabel {"
            f" color: {text}; font-size: 11px; background: transparent;"
            " padding: 0px 2px;"
            "}"
        )
        # 遍历整条底栏：进度滑块/音量条可能已被搬到细线带里
        for widget in self.findChildren(QWidget):
            if widget not in self._saved_styles:
                self._saved_styles[widget] = widget.styleSheet()
            if isinstance(widget, QToolButton):
                widget.setStyleSheet(button_qss)
            elif isinstance(widget, QSlider):
                widget.setStyleSheet(slider_qss)
            elif isinstance(widget, QLabel):
                widget.setStyleSheet(label_qss)
        for btn in self._panel_buttons:
            btn.setStyleSheet(button_qss)

    # ------------------------------------------------------------------
    def update_info(self):
        if self._info_row is None:
            return
        channel = getattr(self.window, 'current_channel', None) or {}
        self._channel_label.setText(channel.get('name', '') or '未选择频道')
        try:
            from ui.epg_timeline_strip import current_program_title
            title = current_program_title(self.window)
        except Exception:
            title = ''
        self._program_label.setText(title or '暂无节目信息')
        self._clock_label.setText(datetime.now().strftime('%H:%M'))

    def set_overlay_geometry(self, x, y, w, h):
        if self._style not in ('overlay', 'overlay_autohide'):
            return
        self.setGeometry(int(x), int(y), int(w), int(h))

    def show_temporarily(self):
        if not self._autohide:
            return
        self.show()
        self.raise_()
        self._hide_timer.start()

    def _maybe_hide(self):
        if self._autohide and not self.underMouse():
            self.hide()

    # ------------------------------------------------------------------
    # 全屏自动隐藏（仅皮肤声明启用；窗口模式始终常驻）
    # ------------------------------------------------------------------
    def set_fullscreen_active(self, active):
        if not self._fs_autohide or self._style != 'embedded_potplayer':
            return
        active = bool(active)
        if active == self._fullscreen_active:
            return
        self._fullscreen_active = active
        if active:
            self.show()
            self._fs_hide_timer.start()
        else:
            self._fs_hide_timer.stop()
            self.show()

    def show_fullscreen_controls(self):
        if not self._fullscreen_active:
            return
        self.show()
        self._fs_hide_timer.start()

    def _maybe_hide_fullscreen(self):
        if not self._fullscreen_active:
            return
        if self.underMouse():
            self._fs_hide_timer.start()
            return
        self.hide()

    # ------------------------------------------------------------------
    def eventFilter(self, obj, event):
        if self._fullscreen_active and event.type() in (
                QEvent.Type.MouseMove, QEvent.Type.Enter):
            self.show_fullscreen_controls()
        if self._autohide and event.type() in (QEvent.Type.MouseMove, QEvent.Type.Enter):
            self.show_temporarily()
        return super().eventFilter(obj, event)

    def enterEvent(self, event):
        self.show_temporarily()
        if self._fullscreen_active:
            self.show_fullscreen_controls()
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self._autohide:
            self._hide_timer.start()
        if self._fullscreen_active:
            self._fs_hide_timer.start()
        super().leaveEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self._info_row is not None:
            self.update_info()
            self._info_timer.start()
        if self._autohide:
            self._hide_timer.start()

    def hideEvent(self, event):
        self._info_timer.stop()
        super().hideEvent(event)
