"""窗口外壳域：窗口几何、浮层定位、全屏、面板可见性与 Qt 事件覆写。

原先由 WindowMixin / PanelMixin / EventMixin 三个类分摊，但它们共用同一组状态
（is_fullscreen、panel_vis、三块浮层几何、_fs_menu_btn、自动隐藏定时器），
且互相直接调用：事件覆写里调用面板唤出与全屏切换，窗口重排里调用面板同步。
合并为一个协作对象后，域内调用不再跨类，外部仍只看到同一批方法名。
"""

import os
import sys

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QMessageBox, QToolButton,
)

from core.application_state import app_state
from core.log_manager import global_logger as logger
from ui.styles import AppStyles
from utils.platform_utils import is_macos, wayland_move, wayland_set_geometry, get_ui_scale
from utils.thread_safety import safe_single_shot

from .context_mixin import PlayerContextMixin


class WindowShellMixin(PlayerContextMixin):
    """窗口外壳：窗口几何/浮层定位/全屏 + 面板显隐 + Qt 事件覆写。"""

    # ---- 本域持有的窗口部件、浮层 Dock、菜单动作与拖拽/全屏状态 ----
    AUTO_HIDE_INTERVAL_MS = 5000
    video_frame = None
    video_widget = None
    video_placeholder = None
    central_widget = None
    epg_panel = None
    playlist_panel = None
    floating_panel = None
    top_layout = None
    main_layout = None
    content_layout = None
    epg_dock = None
    playlist_dock = None
    floating_dock = None
    _video_overlay_label = None
    recent_menu = None
    _global_search_shortcut = None
    _hide_floating_action = None
    _server_action = None
    _osd_menu_action = None
    _pip_menu_action = None
    _epg_menu_action = None
    _playlist_menu_action = None
    _floating_menu_action = None
    _fullscreen_menu_action = None
    _title_bar = None
    _title_label = None
    _title_icon_label = None
    _stay_on_top_btn = None
    _minimize_btn = None
    _maximize_btn = None
    _close_btn = None
    _custom_menu_bar = None
    _main_container = None
    update_timer = None
    _idle_render = None
    _screensaver_widget = None
    screensaver_controller = None
    is_fullscreen = False
    _initial_position_fixed: bool = False
    _floating_hidden: bool = False
    _osd_visible: bool = False
    _dragging = False
    _drag_offset = None
    _last_mouse_pos = None
    _scan_dialog = None
    scan_window = None

    # ---------------------------------------------------------------
    # 窗口几何、浮层定位与全屏
    # ---------------------------------------------------------------


    def eventFilter(self, obj, event):
        # 底栏实际高度会随字号/内容异步变化（布局在首帧后才定型）；
        # 只在启动时算一次会让左右浮层压住底栏，这里按 resize 触发重排。
        try:
            if event.type() == QEvent.Type.Resize and obj is getattr(self, 'floating_dock', None):
                self._schedule_dock_reposition()
            elif event.type() in (QEvent.Type.Move, QEvent.Type.Resize) and obj is getattr(self, 'video_frame', None):
                # 独立窗口模式的标识不会随父控件移动，视频区一动就同步一次
                self._sync_video_overlay_window()
        except Exception:
            pass
        return self.event_handler.eventFilter(obj, event)

    def _schedule_dock_reposition(self):
        if getattr(self, '_dock_reposition_pending', False):
            return
        self._dock_reposition_pending = True
        safe_single_shot(60, self, self._deferred_dock_reposition)

    def _deferred_dock_reposition(self):
        self._dock_reposition_pending = False
        try:
            self._position_floating_docks()
        except Exception as e:
            logger.debug(f"底栏尺寸变化后重排浮层失败: {e}")

    def update_floating_position(self):
        if not hasattr(self, 'video_frame') or self.video_frame is None:
            return

        if hasattr(self, 'video_widget') and self.video_widget:
            self.video_widget.setGeometry(0, 0, self.video_frame.width(), self.video_frame.height())

        if hasattr(self, 'video_placeholder') and self.video_placeholder:
            self.video_placeholder.setGeometry(0, 0, self.video_frame.width(), self.video_frame.height())

        # 屏保覆盖层与视频区同尺寸，窗口缩放时同步（只在其可见时调整）
        screensaver = getattr(self, '_screensaver_widget', None)
        try:
            if screensaver is not None and screensaver.isVisible():
                screensaver.setGeometry(0, 0, self.video_frame.width(), self.video_frame.height())
        except RuntimeError:
            pass

        self._update_video_overlay_position()
        self._position_floating_docks()

    def _raise_overlay_above_video(self):
        """把回看/时移标识提到视频之上。

        Windows 下标识是独立的透明工具窗口，属主关系保证它在主窗口之上；
        其余平台是视频区里的原生子控件，raise_() 即可。
        """
        if not hasattr(self, '_video_overlay_label') or not self._video_overlay_label:
            return
        overlay = self._video_overlay_label
        if overlay.isWindow():
            # 顶层窗口 raise 会压住设置等对话框；前台不是主窗口时不动 z-order
            from PySide6.QtWidgets import QApplication
            active = QApplication.activeWindow()
            if active is not None and active is not self:
                return
        overlay.raise_()

    def _sync_video_overlay_window(self):
        """独立窗口模式：把标识对齐到视频区左下角（子控件模式由父级自动跟随）。"""
        overlay = getattr(self, '_video_overlay_label', None)
        frame = getattr(self, 'video_frame', None)
        if overlay is None or frame is None:
            return
        if not overlay.isWindow():
            return
        origin = frame.mapToGlobal(frame.rect().topLeft())
        overlay.sync_position(
            origin.x() + 12,
            origin.y() + frame.height() - overlay.height() - 12,
        )

    def _update_video_overlay_position(self):
        if not hasattr(self, '_video_overlay_label') or not self._video_overlay_label:
            return
        if not hasattr(self, 'video_frame') or not self.video_frame:
            return
        overlay = self._video_overlay_label
        overlay.adjustSize()
        if overlay.isWindow():
            self._sync_video_overlay_window()
        else:
            h = overlay.height()
            overlay.setGeometry(12, self.video_frame.height() - h - 12, overlay.width(), h)
        if overlay.isVisible():
            self._raise_overlay_above_video()

    def _position_floating_docks(self):
        if getattr(self, '_dock_layout_unlocked', False):
            return
        if hasattr(self, '_main_container') and self._main_container.layout():
            self._main_container.layout().activate()

        mw = self.geometry()
        if mw.isEmpty():
            return

        mw_x, mw_y, mw_w, mw_h = mw.x(), mw.y(), mw.width(), mw.height()
        is_fullscreen = getattr(self, 'is_fullscreen', False)

        gap = 8
        # 标题栏高度按「窗口内实际可见的标题栏」计算：原生窗口（classic 回退）
        # 的标题栏在客户区之外，不能预留 32px，否则浮层会整体下沉一条空白。
        title_bar_h = 0
        if not is_fullscreen:
            old_bar = getattr(self, '_title_bar', None)
            chrome = getattr(getattr(self, 'layout_engine', None), 'chrome', None)
            theme_bar = getattr(chrome, 'titlebar', None)
            if theme_bar is not None and theme_bar.isVisible():
                title_bar_h = theme_bar.height()
            elif old_bar is not None and old_bar.isVisible():
                title_bar_h = old_bar.height() or 32
        # macOS 用系统菜单栏，窗口内不占这一行
        if is_macos():
            menu_bar_h = 0
        else:
            menu_bar_h = 28 if (hasattr(self, '_custom_menu_bar') and self._custom_menu_bar and self._custom_menu_bar.isVisible()) else 0
        fallback_panel_h = int(round(170 * get_ui_scale()))
        floating_dock = self.floating_dock
        if floating_dock:
            if floating_dock.isVisible():
                control_panel_h = floating_dock.height()
                self._last_control_panel_h = control_panel_h
            else:
                control_panel_h = getattr(self, '_last_control_panel_h', floating_dock.height() or fallback_panel_h)
        else:
            control_panel_h = fallback_panel_h
        sb = self.statusBar() if hasattr(self, 'statusBar') else None
        # 状态栏被主题隐藏时按 0 计算，避免浮层被多顶起一条空白
        status_bar_h = sb.height() if sb is not None and sb.isVisible() else 0

        side_top = mw_y + title_bar_h + menu_bar_h + gap
        side_h = mw_h - title_bar_h - menu_bar_h - control_panel_h - status_bar_h - gap * 2
        side_h = max(0, side_h)

        def _sync_side_height(dock):
            """最小高度只增不减，退出全屏时必须显式 resize 才会缩回窗口高度。"""
            dock.setMinimumHeight(side_h)
            if dock.height() > side_h:
                dock.resize(dock.width(), side_h)

        # 布局主题接管侧栏后，这两块 dock 已被隐藏/搬进窗口内，不能再按浮窗定位；
        # 极简主题的节目单是居中覆盖卡片，也由引擎自己定位。
        engine = getattr(self, 'layout_engine', None)
        layout_spec = engine.spec if engine is not None else None
        sidebar_managed = bool(layout_spec is not None and layout_spec.uses_sidebar)
        overlay_epg = bool(layout_spec is not None and layout_spec.epg_form == 'overlay')

        if hasattr(self, 'epg_dock') and self.epg_dock and not sidebar_managed and not overlay_epg:
            if not self.epg_dock.isFloating():
                self.epg_dock.setFloating(True)
            wayland_move(self.epg_dock, mw_x + gap, side_top)
            _sync_side_height(self.epg_dock)

            # 宽度按经典布局的合法区间收敛：历史配置/内容 sizeHint 不能把
            # 节目单撑成半屏；窗口缩放后重新按 42% 上限计算。
            try:
                lo, hi, _default = engine.epg_width_limits() if engine is not None \
                    else (320, 560, 340)
            except Exception:
                lo, hi, _default = 320, 560, 340
            epg_w = self.epg_dock.width()
            if epg_w <= 0:
                epg_w = _default
            epg_w = min(max(epg_w, lo), hi)
            self._epg_dock_w = epg_w
            if self.epg_dock.minimumWidth() != lo:
                self.epg_dock.setMinimumWidth(lo)
            if self.epg_dock.maximumWidth() != hi:
                self.epg_dock.setMaximumWidth(hi)
            if self.epg_dock.width() != epg_w:
                self.epg_dock.resize(epg_w, self.epg_dock.height())

        if hasattr(self, 'playlist_dock') and self.playlist_dock and not sidebar_managed:
            if not self.playlist_dock.isFloating():
                self.playlist_dock.setFloating(True)
            pl_w = self.playlist_dock.width()
            if pl_w <= 0:
                pl_w = getattr(self, '_playlist_dock_w', 0) or pl_w
            if pl_w > 0:
                self._playlist_dock_w = pl_w
                wayland_move(self.playlist_dock, mw_x + mw_w - pl_w - gap, side_top)
                _sync_side_height(self.playlist_dock)
                self.playlist_dock.setFixedWidth(pl_w)

        if hasattr(self, 'floating_dock') and self.floating_dock \
                and not getattr(self, '_floating_control_suppressed', False):
            if not self.floating_dock.isFloating():
                self.floating_dock.setFloating(True)
            avail_w = max(0, mw_w - gap * 2)
            # 底栏宽度按窗口比例与屏宽因子推导，不再写死固定像素；
            # 全屏与窗口模式同一套控件，宽度也按同一公式，否则全屏下控件会被挤掉
            scale = get_ui_scale()
            frame = getattr(self, 'video_frame', None)
            sidebar_host = bool(
                engine is not None and layout_spec is not None
                and layout_spec.uses_sidebar and engine.sidebar_visible()
            )
            if getattr(self, '_control_bar_compact', False):
                # 紧凑控制条：按主题给的最大占比收窄，两侧留出更多视频
                ratio = layout_spec.compact_control_max_ratio if layout_spec is not None else 0.6
                if sidebar_host and frame is not None:
                    # 有侧栏时只在视频区内居中，避免控制条压到侧栏上
                    avail_w = max(0, frame.width() - gap * 2)
                fl_w = max(int(round(460 * scale)), int(avail_w * ratio))
            else:
                fl_w = max(int(round(720 * scale)), int(mw_w * 0.7))
            fl_w = min(avail_w, fl_w)
            if fl_w > 0 and self.floating_dock.minimumWidth() != fl_w:
                self.floating_dock.setMinimumWidth(fl_w)
            if getattr(self, '_control_bar_compact', False) and fl_w > 0 \
                    and self.floating_dock.width() != fl_w:
                # 紧凑形态宽度由公式决定；旧宽度可能来自完整形态，必须显式收回
                self.floating_dock.resize(fl_w, self.floating_dock.height())
            # 用户之前拖宽过 / 全屏留下的宽度可能超过窗口，必须先收回来，
            # 否则底栏会伸出窗口右侧，文字看起来被硬裁。
            if self.floating_dock.width() > avail_w and avail_w > 0:
                self.floating_dock.resize(avail_w, self.floating_dock.height())
            if sidebar_host and frame is not None:
                origin = frame.mapToGlobal(frame.rect().topLeft())
                fl_x = origin.x() + (frame.width() - self.floating_dock.width()) // 2
                # TiviMate 的视频只是上方小窗，控制条要贴着小窗底部而不是窗口底部
                fl_y = origin.y() + frame.height() - control_panel_h - gap
            else:
                fl_x = mw_x + (mw_w - self.floating_dock.width()) // 2
                fl_y = mw_y + mw_h - control_panel_h - status_bar_h - gap
            wayland_move(self.floating_dock, fl_x, fl_y)
        self._remember_main_window_anchor()
        # 布局主题的窗口内覆盖层（时间轴/居中节目单）依赖窗口几何，统一在这之后定位
        engine = getattr(self, 'layout_engine', None)
        if engine is not None:
            try:
                engine.position_panels()
            except Exception as e:
                logger.debug(f"布局主题覆盖层定位失败: {e}")

    def _sync_floating_dock_width(self):
        """按当前窗口宽度把底栏收/放到目标宽度（全屏与窗口模式同一公式）。

        只允许在窗口几何已经生效后调用：退出全屏时 showNormal/setGeometry 是
        异步生效的，过早调用会读到全屏时的旧宽度，把底栏留在全屏宽度上。
        """
        dock = getattr(self, 'floating_dock', None)
        if not dock:
            return
        avail_w = max(0, self.width() - 16)
        scale = get_ui_scale()
        target_w = max(int(round(720 * scale)), int(self.width() * 0.7))
        target_w = min(avail_w, target_w)
        if target_w <= 0:
            return
        # 先同步最小宽度，否则在「最小宽度仍是全屏值」时 resize 会被约束回全屏宽度
        if dock.minimumWidth() != target_w:
            dock.setMinimumWidth(target_w)
        if dock.width() != target_w:
            dock.resize(target_w, dock.height())

    def _remember_main_window_anchor(self):
        """记录本次全量定位时的窗口基准，供拖动时的位移路径使用。"""
        self._last_main_pos = self.pos()
        self._last_main_dpr = self.devicePixelRatioF()
        self._last_main_screen = self.screen()

    def _on_main_window_moved(self):
        """主窗口拖动：只按位移平移浮层，不重排、不改尺寸。

        20Hz 节流与逐帧全量重算会让面板明显落后于窗口；这里改为逐次
        moveEvent 直接位移。跨屏或缩放比变化时基准不再有效，强制走一次
        全量重算，避免按旧像素比平移造成错位。
        """
        if getattr(self, '_dock_layout_unlocked', False):
            return
        last = getattr(self, '_last_main_pos', None)
        dpr = self.devicePixelRatioF()
        screen = self.screen()
        dpr_changed = dpr != getattr(self, '_last_main_dpr', dpr)
        screen_changed = screen is not getattr(self, '_last_main_screen', screen)
        if last is None or dpr_changed or screen_changed:
            self._position_floating_docks()
            return
        pos = self.pos()
        dx = pos.x() - last.x()
        dy = pos.y() - last.y()
        if dx == 0 and dy == 0:
            return
        self._last_main_pos = pos
        self._shift_floating_docks(dx, dy)

    def _shift_floating_docks(self, dx, dy):
        """把所有可见浮层与独立窗口形态的角标按 dx/dy 平移。"""
        for name in ('epg_dock', 'playlist_dock', 'floating_dock'):
            dock = getattr(self, name, None)
            if dock is None or not dock.isVisible() or not dock.isFloating():
                continue
            dock.move(dock.x() + dx, dock.y() + dy)
        overlay = getattr(self, '_video_overlay_label', None)
        if overlay is not None and overlay.isVisible() and overlay.isWindow():
            overlay.sync_position(overlay.x() + dx, overlay.y() + dy)

    def toggle_dock_layout_lock(self):
        self._dock_layout_unlocked = not getattr(self, '_dock_layout_unlocked', False)
        if not self._dock_layout_unlocked:
            self._position_floating_docks()

    def _show_fullscreen_menu_button(self):
        # macOS 全屏下系统菜单栏随鼠标移到顶部自动出现，不需要额外的悬浮菜单按钮
        if is_macos():
            return
        if hasattr(self, '_fs_menu_btn') and self._fs_menu_btn:
            self._position_fullscreen_menu_button()
            self._fs_menu_btn.show()
            return
        self._fs_menu_btn = QToolButton(self)
        self._fs_menu_btn.setText('≡')
        self._fs_menu_btn.setFixedSize(28, 28)
        self._fs_menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        # 独立顶层窗口是为了盖在原生视频 HWND 之上
        self._fs_menu_btn.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self._apply_fullscreen_menu_button_style()
        try:
            from ui.theme_manager import get_theme_manager
            tm = get_theme_manager()
            tm.theme_changed.connect(self._apply_fullscreen_menu_button_style)
            self._fs_menu_theme_connected = True
        except Exception as e:
            logger.debug(f"全屏菜单按钮主题订阅失败: {e}")
        self._position_fullscreen_menu_button()
        self._fs_menu_btn.show()
        self._fs_menu_btn.clicked.connect(self._toggle_fs_menu_bar)

    def _apply_fullscreen_menu_button_style(self, *_args):
        if not (hasattr(self, '_fs_menu_btn') and self._fs_menu_btn):
            return
        try:
            colors = AppStyles._get_colors()
            bg = colors.get('window', '#1e1e1e')
            fg = colors.get('window_text', '#ffffff')
            hover = colors.get('alternate_base', colors.get('mid', '#3c3c3c'))
            self._fs_menu_btn.setStyleSheet(
                "QToolButton {"
                f" background: {bg}; color: {fg};"
                " border: none; border-radius: 4px; font-size: 16px;"
                " }"
                f" QToolButton:hover {{ background: {hover}; }}"
            )
        except Exception as e:
            logger.debug(f"_apply_fullscreen_menu_button_style: {e}")

    def _position_fullscreen_menu_button(self):
        """按主窗口左上角定位，避免多显示器/非 (0,0) 起点时按钮跑到主屏角落。"""
        if not (hasattr(self, '_fs_menu_btn') and self._fs_menu_btn):
            return
        geo = self.geometry()
        self._fs_menu_btn.move(geo.x() + 4, geo.y() + 4)

    def _hide_fullscreen_menu_button(self):
        if getattr(self, '_fs_menu_theme_connected', False):
            try:
                from ui.theme_manager import get_theme_manager
                get_theme_manager().theme_changed.disconnect(self._apply_fullscreen_menu_button_style)
            except Exception as e:
                logger.debug(f"取消全屏菜单按钮主题订阅失败: {e}")
            self._fs_menu_theme_connected = False
        if hasattr(self, '_fs_menu_btn') and self._fs_menu_btn:
            try:
                self._fs_menu_btn.deleteLater()
            except Exception:
                pass
            self._fs_menu_btn = None
        if hasattr(self, '_custom_menu_bar') and self._custom_menu_bar and not is_macos():
            # macOS 的菜单栏是系统菜单栏，隐藏它会让整条菜单消失
            self._custom_menu_bar.hide()

    def _toggle_fs_menu_bar(self):
        # macOS 没有窗口内菜单栏，全屏菜单按钮也不会创建，这里保持空实现
        if is_macos():
            return
        if hasattr(self, '_custom_menu_bar') and self._custom_menu_bar:
            if self._custom_menu_bar.isVisible():
                self._custom_menu_bar.hide()
            else:
                self._custom_menu_bar.show()
                self._custom_menu_bar.raise_()

    def toggle_fullscreen(self, checked=None):
        if checked is not None and self.fullscreen_button.isCheckable():
            want_fullscreen = bool(checked)
        else:
            want_fullscreen = not self.is_fullscreen

        if want_fullscreen == self.is_fullscreen:
            logger.debug(f"toggle_fullscreen跳过: checked={checked}, is_fullscreen={self.is_fullscreen}, btn_checkable={self.fullscreen_button.isCheckable()}")
            return

        self.is_fullscreen = want_fullscreen

        if self.is_fullscreen:
            self._before_fullscreen_geo = self.geometry()
            logger.debug(f"进入全屏: 保存geometry={self._before_fullscreen_geo.getRect()}, screen={self.screen().geometry().getRect() if self.screen() else None}")
            self.panel_vis.set_auto_hide_visible()
            self.panel_vis.save_context('fullscreen')
            if hasattr(self, '_title_bar') and self._title_bar:
                self._title_bar.hide()
            if hasattr(self, '_custom_menu_bar') and self._custom_menu_bar and not is_macos():
                # macOS 的全屏仍由系统菜单栏提供菜单，隐藏它等于让菜单消失
                self._custom_menu_bar.hide()
            self._show_fullscreen_menu_button()
            if self.status_bar:
                self.status_bar.hide()
            self.showFullScreen()
            # macOS 的全屏由 NSWindow 进入独立 Space 管理，进入后 Qt 会自动把
            # 窗口铺满目标屏幕；这里再 setGeometry 会打断原生全屏动画，甚至
            # 把窗口留在错误的 Space 里，因此 macOS 跳过。
            if not is_macos():
                screen = self.screen()
                if screen:
                    geo = screen.geometry()
                    wayland_set_geometry(self, geo.x(), geo.y(), geo.width(), geo.height())
            self._position_fullscreen_menu_button()
            logger.debug(f"进入全屏后: geometry={self.geometry().getRect()}, isFullScreen={self.isFullScreen()}")
            self.unsetCursor()
            is_local = self._is_local_file() if hasattr(self, '_is_local_file') else False
            self.panel_vis.set_all_visible(is_local_file=is_local)
            # 全屏与窗口模式保持同一套底栏控件（不再精简进度条/按钮集合）
            self._update_fullscreen_button_hint()
            self._sync_floating_dock_width()
            self._sync_panel_actions()
            self._restart_auto_hide_timer()
            # 全屏切换后布局异步重算，事件循环处理完再同步视频子控件几何，
            # 否则原生 HWND（WA_NativeWindow）停留在旧尺寸导致画面区域错位
            safe_single_shot(0, self, self.update_floating_position)
            safe_single_shot(150, self, self.update_floating_position)
        else:
            self._stop_auto_hide_timer()
            self.unsetCursor()
            self._hide_fullscreen_menu_button()
            saved = self.panel_vis.restore_context('fullscreen')
            logger.debug(f"退出全屏: showNormal前geometry={self.geometry().getRect()}, isFullScreen={self.isFullScreen()}, saved_geo={getattr(self, '_before_fullscreen_geo', None)}")
            self.showNormal()
            saved_geo = getattr(self, '_before_fullscreen_geo', None)
            # 退出原生全屏时 macOS 会自行恢复进入前的窗口几何，
            # 再调 setGeometry 会与系统恢复流程打架（多屏/DPI 下位置漂移）。
            if saved_geo and not is_macos():
                wayland_set_geometry(self, saved_geo.x(), saved_geo.y(), saved_geo.width(), saved_geo.height())
            logger.debug(f"退出全屏后: geometry={self.geometry().getRect()}, isFullScreen={self.isFullScreen()}")
            if saved:
                if saved.get('title_bar', True) and hasattr(self, '_title_bar') and self._title_bar:
                    self._title_bar.show()
                if saved.get('menu_bar', True) and hasattr(self, '_custom_menu_bar') and self._custom_menu_bar:
                    self._custom_menu_bar.show()
                if saved.get('status_bar', True) and self.status_bar:
                    self.status_bar.show()
            self.panel_vis.set_auto_hide_visible()
            # 退出全屏后提示语恢复为「全屏」（控件集合两种模式本就一致）
            self._update_fullscreen_button_hint()
            # 此时窗口几何还没真正恢复，立刻按当前宽度算会拿到全屏的旧宽度；
            # 交给 update_floating_position（含 0/150ms 延迟补算）按恢复后的宽度收敛
            self._sync_panel_actions()
            self.update_floating_position()
            # showNormal/geometry 恢复后布局仍在异步重算，延迟补同步一次；
            # 底栏宽度必须等恢复后的窗口宽度生效再算，否则会残留全屏时的宽度
            safe_single_shot(0, self, self.update_floating_position)
            safe_single_shot(150, self, self.update_floating_position)
            safe_single_shot(0, self, self._sync_floating_dock_width)
            safe_single_shot(150, self, self._sync_floating_dock_width)

    def refresh_ui(self):
        self.populate_channel_list(source='auto')
        self.populate_epg_list()

    def reset_layout(self):
        self.panel_vis.reset()
        self._sync_panel_actions()
        self.resize(1280, 806)

    def open_scan_ui(self):
        try:
            from ui.dialogs.scan_channel_dialog import ScanChannelDialog
            from utils.general_utils import qt_object_alive

            dialog = getattr(self, '_scan_dialog', None)
            if qt_object_alive(dialog):
                from ui.theme_manager import safe_register_window
                safe_register_window(dialog)
                dialog.show()
                dialog.raise_()
                dialog.activateWindow()
                return

            dialog = ScanChannelDialog(self)
            self._scan_dialog = dialog

            dialog.show()

            logger.info("成功打开扫描界面")
        except Exception as ex:
            logger.error(f"打开扫描界面失败: {str(ex)}")

    def _raise_floating_panels(self):
        self.raise_()
        self.update_floating_position()
        for panel_attr in ['epg_panel', 'playlist_panel', 'floating_panel']:
            panel = getattr(self, panel_attr, None)
            if panel and panel.isVisible():
                panel.show()
                panel.raise_()
        self._raise_child_dialogs()

    def _raise_child_dialogs(self):
        for dialog in self.findChildren(QDialog):
            if getattr(dialog, '_no_auto_raise', False):
                continue
            if dialog.isVisible() and not dialog.isModal():
                dialog.raise_()

    def open_channel_mapping(self):
        try:
            from ui.dialogs.mapping_manager_dialog import MappingManagerDialog

            dialog = MappingManagerDialog(self)
            dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
            dialog.exec()

            logger.info("成功打开频道映射管理器")
        except Exception as ex:
            logger.error(f"打开频道映射管理器失败: {str(ex)}")

    def _clamp_window_position(self, x, y, width, height):
        """校正保存的窗口位置/尺寸：显示器被拔掉或分辨率变化后窗口可能完全落在屏幕外。

        要求窗口尽量完整落在某块屏幕的可用区内（含标题栏与关闭按钮），
        多屏时优先选重叠面积最大的一块，再钳制 x/y；窗口比屏幕还大时把尺寸收到屏幕内。
        返回 (x, y, width, height)。
        """
        try:
            from PySide6.QtCore import QRect
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            if app is None:
                return x, y, width, height
            screens = app.screens()
            if not screens:
                return x, y, width, height
            rect = QRect(x, y, width, height)
            best = None
            best_area = -1
            for screen in screens:
                avail = screen.availableGeometry()
                inter = avail.intersected(rect)
                area = inter.width() * inter.height() if inter.isValid() else 0
                if area > best_area:
                    best_area = area
                    best = screen
            if best is None:
                return x, y, width, height
            avail = best.availableGeometry()
            # 先收尺寸：保存值比屏幕还大时（例如侧栏加宽被反复累加）按屏幕可用区封顶
            new_w = min(int(width), avail.width())
            new_h = min(int(height), avail.height())
            if (new_w, new_h) != (width, height):
                logger.warning(
                    f"保存的窗口尺寸({width}x{height})超出屏幕可用区"
                    f"{avail.getRect()}，已收为({new_w}x{new_h})")
            rect = QRect(x, y, new_w, new_h)
            if avail.contains(rect):
                return x, y, new_w, new_h

            max_x = max(avail.x(), avail.x() + avail.width() - new_w)
            max_y = max(avail.y(), avail.y() + avail.height() - new_h)
            new_x = min(max(x, avail.x()), max_x)
            new_y = min(max(y, avail.y()), max_y)
            if (new_x, new_y) != (x, y):
                logger.warning(
                    f"保存的窗口位置({x},{y},{width}x{height})超出屏幕可用区，"
                    f"已钳制为({new_x},{new_y})，屏幕={avail.getRect()}")
            return new_x, new_y, new_w, new_h
        except Exception as e:
            logger.debug(f"校正窗口位置失败: {e}")
            return x, y, width, height

    def _center_dialog_on_screen(self, dialog):
        # 优先用主窗口所在屏幕，避免多显示器下弹到主屏
        screen = self.screen() if hasattr(self, 'screen') else None
        if screen is None:
            app = QApplication.instance()
            screen = app.primaryScreen() if app else None
        if screen:
            screen_geometry = screen.availableGeometry()
            dialog.adjustSize()
            dialog_size = dialog.size()
            x = (screen_geometry.width() - dialog_size.width()) // 2 + screen_geometry.x()
            y = (screen_geometry.height() - dialog_size.height()) // 2 + screen_geometry.y()
            wayland_move(dialog, x, y)

    def showEvent(self, event):
        if hasattr(self, 'event_handler') and self.event_handler:
            self.event_handler.showEvent(event)
        else:
            super().showEvent(event)
        self._fix_win32_drag_drop()

    def changeEvent(self, event):
        if hasattr(self, 'event_handler') and self.event_handler:
            self.event_handler.changeEvent(event)
        else:
            super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized():
            # 独立窗口模式的标识是顶层工具窗口，不会跟着主窗口最小化自动隐藏
            self._hide_video_overlay_window()

    def hideEvent(self, event):
        # 最小化到托盘/隐藏主窗口时，标识也不能留在桌面上
        self._hide_video_overlay_window()
        super().hideEvent(event)

    def _hide_video_overlay_window(self):
        """隐藏回看/时移角标：独立工具窗口和子控件两种形态都要收起。"""
        overlay = getattr(self, '_video_overlay_label', None)
        if overlay is not None and overlay.isVisible():
            overlay.hide()

    def moveEvent(self, event):
        if hasattr(self, 'event_handler') and self.event_handler:
            self.event_handler.moveEvent(event)
        else:
            super().moveEvent(event)

    def resizeEvent(self, event):
        if hasattr(self, 'event_handler') and self.event_handler:
            self.event_handler.resizeEvent(event)
        else:
            super().resizeEvent(event)

    def closeEvent(self, event):
        if getattr(self, '_is_hidden_to_tray', False):
            if hasattr(self, 'event_handler') and self.event_handler:
                self.event_handler.closeEvent(event)
            else:
                super().closeEvent(event)
            return

        if getattr(self, '_force_quit', False):
            self._force_quit = False
            try:
                from server.app import stop_server
                stop_server()
            except Exception as e:
                logger.warning(f"停止服务器失败: {e}")
            if hasattr(self, 'event_handler') and self.event_handler:
                self.event_handler.closeEvent(event)
            else:
                super().closeEvent(event)
            return

        config = self.config or self.config_manager
        if config:
            close_action = config.load_close_behavior()
            if close_action == 'minimize_tray':
                event.ignore()
                self._do_close_minimize_tray()
                return
            elif close_action == 'exit':
                try:
                    from server.app import stop_server
                    stop_server()
                except Exception as e:
                    logger.warning(f"停止服务器失败: {e}")
                if hasattr(self, 'event_handler') and self.event_handler:
                    self.event_handler.closeEvent(event)
                else:
                    super().closeEvent(event)
                return

        tr = self.language_manager.tr
        if not self._has_background_work():
            # 全新安装：既没有提醒也没有订阅源，最小化到托盘没有任何后台意义，
            # 不再用「继续接收提醒」的理由拦一次退出，直接按「直接退出」处理。
            logger.info("没有提醒/订阅等后台任务，关闭窗口直接退出（不提示托盘）")
            self._exit_app(event)
            return

        msg_box = QMessageBox(self)
        msg_box.setWindowTitle(tr('close_confirm_title', '关闭确认'))
        msg_box.setText(tr('close_confirm_text', '关闭后将无法接收节目提醒。你可以选择最小化到系统托盘，让程序继续在后台运行。'))
        msg_box.setIcon(QMessageBox.Icon.Question)
        min_btn = msg_box.addButton(tr('close_minimize_tray', '最小化到托盘'), QMessageBox.ButtonRole.YesRole)
        close_btn = msg_box.addButton(tr('close_exit', '直接退出'), QMessageBox.ButtonRole.NoRole)
        cancel_btn = msg_box.addButton(tr('cancel', '取消'), QMessageBox.ButtonRole.RejectRole)
        # 默认落在「取消」：回车不会误触最小化或退出
        msg_box.setDefaultButton(cancel_btn)
        msg_box.setEscapeButton(cancel_btn)

        remember_cb = QCheckBox(tr('close_remember_choice', '记住选择，不再询问'))
        msg_box.setCheckBox(remember_cb)

        msg_box.setStyleSheet(AppStyles.close_confirm_dialog_style())
        msg_box.exec()
        clicked = msg_box.clickedButton()
        if clicked == cancel_btn or clicked is None:
            event.ignore()
            return

        remember = remember_cb.isChecked()
        if clicked == min_btn:
            if remember and config:
                config.save_close_behavior('minimize_tray')
            event.ignore()
            self._do_close_minimize_tray()
            return
        if remember and config:
            config.save_close_behavior('exit')
        try:
            from server.app import stop_server
            stop_server()
        except Exception as e:
            logger.warning(f"停止服务器失败: {e}")
        if hasattr(self, 'event_handler') and self.event_handler:
            self.event_handler.closeEvent(event)
        else:
            super().closeEvent(event)


    def _has_background_work(self) -> bool:
        """是否存在确实需要留在后台的场景：EPG 提醒或已配置的订阅源。

        判断失败时按「有后台任务」处理，宁可多弹一次确认，也不能把用户
        正在等的提醒悄悄退掉。
        """
        try:
            reminder_ctrl = getattr(self, 'epg_reminder_ctrl', None)
            if reminder_ctrl is not None and reminder_ctrl.get_reminders():
                return True
        except Exception as e:
            logger.debug(f"读取EPG提醒失败，按有后台任务处理: {e}")
            return True
        try:
            from core.subscription_manager import global_subscription_manager
            if global_subscription_manager.get_playlist_sources():
                return True
        except Exception as e:
            logger.debug(f"读取订阅源失败，按有后台任务处理: {e}")
            return True
        return False

    def _exit_app(self, event):
        """按「直接退出」处理关闭请求（停止内置服务并走正常收尾）。"""
        try:
            from server.app import stop_server
            stop_server()
        except Exception as e:
            logger.warning(f"停止服务器失败: {e}")
        if hasattr(self, 'event_handler') and self.event_handler:
            self.event_handler.closeEvent(event)
        else:
            super().closeEvent(event)

    # ---------------------------------------------------------------
    # 面板可见性、自动隐藏与订阅刷新槽
    # ---------------------------------------------------------------


    def toggle_playlist(self, checked=None):
        if self.panel_vis.is_auto_hidden:
            self._auto_restore_panels()
            return
        if checked is None:
            self.playlist_visible = not self.playlist_panel.isVisible()
        else:
            self.playlist_visible = checked
        self._sync_panel_actions()

    def toggle_floating_panel(self, checked=None):
        if self.panel_vis.is_auto_hidden:
            self._auto_restore_panels()
            return
        if checked is None:
            self.floating_panel_visible = not self.floating_panel.isVisible()
        else:
            self.floating_panel_visible = checked
        self._sync_panel_actions()

    def toggle_hide_floating(self, checked=None):
        if self.panel_vis.manually_hidden:
            is_local = self._is_local_file() if hasattr(self, '_is_local_file') else False
            self.panel_vis.restore_from_manual_hide(is_local_file=is_local)
        else:
            if self.panel_vis.is_auto_hidden:
                _ = self.panel_vis.snapshot_auto_hide_saved()
                self.panel_vis.set_auto_hide_visible()
            self.panel_vis.hide_all()
        self._sync_panel_actions()

    def _show_floating_panels_on_enter(self):
        if self._layout_overlay_sidebar_active():
            return
        if self.panel_vis.manually_hidden:
            return
        if getattr(self, 'is_fullscreen', False):
            return
        if getattr(self, '_pip_mode', False):
            return
        # 多画面期间浮层会遮挡网格，鼠标移入也不自动唤出
        ms = getattr(self, 'multi_screen_ctrl', None)
        if ms is not None and getattr(ms, 'is_active', False):
            return
        if not self.panel_vis.is_auto_hidden:
            return
        # 主窗口不是活动窗口时不显示悬浮面板：
        # 否则鼠标扫过主窗口区域会把非焦点的主窗口抬到其它窗口（如扫描整理窗口）之上
        if not self.isActiveWindow():
            return

        is_local = self._is_local_file() if hasattr(self, '_is_local_file') else False
        self.panel_vis.restore_auto_hide_state(is_local_file=is_local)
        self._sync_panel_actions()
        self.raise_()
        if hasattr(self, '_raise_floating_panels'):
            self._raise_floating_panels()
        self._raise_child_dialogs()

    def _layout_overlay_sidebar_active(self):
        """PotPlayer 覆盖侧栏：面板常驻，不随鼠标移入/移出显隐。"""
        engine = getattr(self, 'layout_engine', None)
        spec = getattr(engine, 'spec', None)
        return bool(spec is not None and getattr(spec, 'uses_overlay_sidebar', False))

    def _delayed_hide_floating_panels(self):
        if self._layout_overlay_sidebar_active():
            return
        if self.panel_vis.manually_hidden:
            return
        if getattr(self, 'is_fullscreen', False):
            return
        if getattr(self, '_pip_mode', False):
            return
        if not self.panel_vis.is_auto_hide_visible:
            return
        cursor_pos = self.cursor().pos()
        if self.rect().contains(self.mapFromGlobal(cursor_pos)):
            return
        if hasattr(self, 'epg_panel') and self.epg_panel.isVisible() and self.epg_panel.geometry().contains(cursor_pos):
            return
        if hasattr(self, 'playlist_panel') and self.playlist_panel.isVisible() and self.playlist_panel.geometry().contains(cursor_pos):
            return
        if hasattr(self, 'floating_panel') and self.floating_panel.isVisible() and self.floating_panel.geometry().contains(cursor_pos):
            return

        self.panel_vis.auto_hide_all()
        self._sync_panel_actions()

    def _is_pointer_on_floating_widgets(self):
        """判断鼠标是否停在任意浮动面板/全屏菜单按钮上。"""
        try:
            cursor_pos = self.cursor().pos()
        except RuntimeError:
            return False
        for attr in ('epg_dock', 'playlist_dock', 'floating_dock',
                     'epg_panel', 'playlist_panel', 'floating_panel', '_fs_menu_btn'):
            widget = getattr(self, attr, None)
            if widget is None:
                continue
            try:
                if not widget.isVisible():
                    continue
                rect = widget.rect()
                rect.moveTopLeft(widget.mapToGlobal(QPoint(0, 0)))
                if rect.contains(cursor_pos):
                    return True
            except RuntimeError:
                continue
        return False

    def _is_playback_holding_panels(self) -> bool:
        """暂停、缓冲或键盘长按 seek 预览期间，底栏应保持可见。"""
        if getattr(self, '_seek_preview_active', False):
            return True
        pc = getattr(self, 'player_controller', None)
        if pc is None:
            return False
        try:
            if getattr(pc, 'is_paused', False):
                return True
            if not getattr(pc, 'is_playing', False):
                return False
            state = pc.get_buffer_state() or {}
            return bool(state.get('buffering'))
        except Exception:
            return False

    def _auto_hide_panels(self):
        if self._layout_overlay_sidebar_active():
            return
        if not getattr(self, 'is_fullscreen', False):
            return
        if self.panel_vis.manually_hidden:
            return
        if not self.panel_vis.is_auto_hide_visible:
            return

        # 弹出菜单/模态对话框打开期间不隐藏面板，否则用户正在操作的控件会突然消失
        app = QApplication.instance()
        if app is not None and (app.activePopupWidget() is not None or app.activeModalWidget() is not None):
            self._restart_auto_hide_timer()
            return
        # 鼠标停留在浮动面板或全屏菜单按钮上时同样保持显示
        if self._is_pointer_on_floating_widgets():
            self._restart_auto_hide_timer()
            return
        # 暂停/缓冲中、拖动进度条时、方向键长按 seek 预览时保持显示
        if self._is_playback_holding_panels():
            self._restart_auto_hide_timer()
            return
        slider = getattr(self, 'program_progress', None)
        if slider is not None:
            try:
                if slider.isSliderDown():
                    self._restart_auto_hide_timer()
                    return
            except RuntimeError:
                pass

        self.panel_vis.auto_hide_all()
        self.setCursor(Qt.CursorShape.BlankCursor)
        self._hide_fullscreen_menu_button_soft()
        self._sync_panel_actions()

    def _hide_fullscreen_menu_button_soft(self):
        btn = getattr(self, '_fs_menu_btn', None)
        if btn is not None:
            try:
                btn.hide()
            except RuntimeError:
                pass

    def _auto_restore_panels(self):
        if not getattr(self, 'is_fullscreen', False):
            if not self.panel_vis.manually_hidden:
                self._show_floating_panels_on_enter()
            return
        if not self.panel_vis.is_auto_hidden:
            return
        if self.panel_vis.manually_hidden:
            return

        is_local = self._is_local_file() if hasattr(self, '_is_local_file') else False
        self.panel_vis.restore_auto_hide_state(is_local_file=is_local)
        self.unsetCursor()
        btn = getattr(self, '_fs_menu_btn', None)
        if btn is not None:
            try:
                btn.show()
                btn.raise_()
            except RuntimeError:
                pass
        self._sync_panel_actions()
        self._restart_auto_hide_timer()
        self._raise_child_dialogs()

    def _restart_auto_hide_timer(self):
        if getattr(self, 'is_fullscreen', False) and not self.panel_vis.manually_hidden:
            if not hasattr(self, '_auto_hide_timer'):
                self._auto_hide_timer = QTimer(self)
                self._auto_hide_timer.setSingleShot(True)
                self._auto_hide_timer.setInterval(self.AUTO_HIDE_INTERVAL_MS)
                self._auto_hide_timer.timeout.connect(self._auto_hide_panels)
            if self.panel_vis.is_auto_hide_visible:
                self._auto_hide_timer.start()

    def _stop_auto_hide_timer(self):
        if hasattr(self, '_auto_hide_timer') and self._auto_hide_timer:
            self._auto_hide_timer.stop()

    def _on_mouse_activity(self):
        if getattr(self, 'is_fullscreen', False) and not self.panel_vis.manually_hidden:
            if self.panel_vis.is_auto_hidden:
                self._auto_restore_panels()
            elif self.panel_vis.is_auto_hide_visible:
                self._restart_auto_hide_timer()

    def _sync_panel_actions(self):
        for attr, visible in [
            ('_epg_menu_action', self.epg_visible),
            ('_playlist_menu_action', self.playlist_visible),
            ('_floating_menu_action', self.floating_panel_visible),
            ('_osd_menu_action', self._osd_visible),
            ('_fullscreen_menu_action', getattr(self, 'is_fullscreen', False)),
            ('_pip_menu_action', self.pip_ctrl.is_active if hasattr(self, 'pip_ctrl') else False),
        ]:
            action = getattr(self, attr, None)
            if action:
                action.blockSignals(True)
                action.setChecked(visible)
                action.blockSignals(False)

    def _handle_playlist_subscription(self, need_update, playlist_url, source_index=None):
        self.subscription_ctrl.handle_playlist_subscription(need_update, playlist_url, source_index)

    def start_subscription_timers(self):
        logger.debug("start_subscription_timers: 开始")
        self.subscription_ctrl.start_subscription_timers()
        logger.debug("start_subscription_timers: 完成")

    def reload_subscription(self, url: str = ''):
        if self.subscription_ctrl:
            self.subscription_ctrl.reload_subscription(url)

    def restart_refresh_timers(self):
        """按最新配置重建订阅 / EPG 刷新定时器"""
        if self.subscription_ctrl:
            self.subscription_ctrl.restart_refresh_timers()

    def update_playlist_subscription(self, source_index=None):
        self.subscription_ctrl.update_playlist_subscription(source_index)

    @Slot()
    def _do_on_playlist_updated_in_main_thread(self):
        try:
            message = getattr(self, '_pending_update_message', '')
            self._pending_update_message = None
            logger.info(f"_do_on_playlist_updated_in_main_thread: 开始更新UI, CHANNELS数量={app_state.channel_count}")
            try:
                self.populate_channel_list(source='subscription')
            except Exception as ex:
                logger.error(f"populate_channel_list失败: {ex}")
            # 订阅刷新不再无条件切回订阅页：用户停在本地页时保持不动；
            # 仅在当前页签变空且另一页签有数据时切换，避免停在空列表上。
            try:
                if hasattr(self, '_ensure_playlist_tab_has_content'):
                    self._ensure_playlist_tab_has_content()
            except Exception as ex:
                logger.error(f"同步播放列表页签失败: {ex}")
            try:
                self._populate_epg_list()
            except Exception as ex:
                logger.error(f"_populate_epg_list失败: {ex}")
            if hasattr(self, 'update_floating_position'):
                self.update_floating_position()
            self.status_bar.showMessage(message)
            logger.info("_do_on_playlist_updated_in_main_thread: UI更新完成")
        except Exception as ex:
            logger.error(f"在主线程更新UI失败: {ex}")

    @Slot()
    def _do_show_status_bar_message(self):
        msg = getattr(self, '_pending_status_bar_msg', '')
        self._pending_status_bar_msg = None
        self.status_bar_show_message(msg)

    @Slot()
    def _do_on_epg_cache(self):
        self.epg_list_updated.emit()
        self.status_bar_show_message(self.language_manager.tr("epg_using_cache", "Using cached EPG data"))

    @Slot()
    def _do_on_epg_success(self):
        self.epg_list_updated.emit()
        self.status_bar_show_message(self.language_manager.tr("epg_sub_updated", "EPG subscription updated"))

    def raise_floating_panels(self):
        self.raise_()
        self.update_floating_position()
        engine = getattr(self, 'layout_engine', None)
        allow = engine.dock_visible if engine is not None else (lambda key: True)
        if hasattr(self, 'epg_panel') and self.epg_panel and self.epg_visible and allow('epg'):
            if not self.epg_panel.isVisible():
                self.epg_panel.show()
            self.epg_panel.raise_()
        if hasattr(self, 'playlist_panel') and self.playlist_panel and self.playlist_visible and allow('playlist'):
            if not self.playlist_panel.isVisible():
                self.playlist_panel.show()
            self.playlist_panel.raise_()
        if hasattr(self, 'floating_panel') and self.floating_panel and self.floating_panel_visible \
                and not getattr(self, '_floating_control_suppressed', False):
            if not self.floating_panel.isVisible():
                self.floating_panel.show()
            self.floating_panel.raise_()
        self._raise_child_dialogs()

    def _reapply_side_panel_styles(self):
        self.ui_ctrl._reapply_side_panel_styles()

    def _reapply_floating_panel_styles(self):
        self.ui_ctrl._reapply_floating_panel_styles()


    # ---------------------------------------------------------------
    # Qt 鼠标 / 拖放 / 滚轮事件覆写
    # ---------------------------------------------------------------


    def mousePressEvent(self, event):
        """鼠标按下事件"""
        if getattr(self, 'is_fullscreen', False):
            self._on_mouse_activity()
        if self.pip_mode:
            if self.pip_ctrl.handle_mouse_press(event):
                return
        if not self.window_ctrl.handle_mouse_press_event(event):
            self.update_floating_position()
            super().mousePressEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                path = url.toLocalFile()
                if path and (os.path.isdir(path) or path.lower().endswith(self.ALL_DROP_EXTENSIONS)):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        has_media = False
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if not path:
                continue
            if os.path.isdir(path):
                self._open_video_path(path)
                event.acceptProposedAction()
                return
            if path.lower().endswith(self.PLAYLIST_EXTENSIONS):
                if hasattr(self, 'settings_ops'):
                    self.settings_ops.open_specific_file(path)
                event.acceptProposedAction()
                return
            elif path.lower().endswith(self.VIDEO_EXTENSIONS + self.AUDIO_EXTENSIONS):
                self._add_local_video_and_track(path)
                logger.info(f"拖放打开视频文件: {path}")
                has_media = True
        if has_media:
            event.acceptProposedAction()
        else:
            event.ignore()

    def _fix_win32_drag_drop(self):

        if sys.platform != 'win32':
            return
        try:
            import ctypes
            ole32 = ctypes.windll.ole32
            ole32.OleInitialize(None)
        except Exception:
            pass

    def mouseMoveEvent(self, event):
        """鼠标移动事件"""
        if getattr(self, 'is_fullscreen', False):
            self._on_mouse_activity()
        if self.pip_mode:
            if self.pip_ctrl.handle_mouse_move(event):
                return
        if not self.window_ctrl.handle_mouse_move_event(event):
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        """鼠标释放事件"""
        if self.pip_mode:
            if self.pip_ctrl.handle_mouse_release(event):
                return
        self.window_ctrl.handle_mouse_release_event(event)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        """鼠标双击事件 - 视频区域双击切换全屏，标题栏双击最大化"""
        if self.pip_mode:
            return
        if not self.window_ctrl.handle_mouse_double_click_event(event):
            if hasattr(self, 'video_widget') and self.video_widget:
                gpos = event.globalPosition().toPoint()
                vw_geo = self.video_widget.geometry()
                vw_global = self.video_widget.mapToGlobal(vw_geo.topLeft())
                if (vw_global.x() <= gpos.x() <= vw_global.x() + vw_geo.width() and
                        vw_global.y() <= gpos.y() <= vw_global.y() + vw_geo.height()):
                    self.toggle_fullscreen()
                    event.accept()
                    return
            super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event):
        """滚轮事件 - 调节音量"""
        if self.pip_mode:
            return
        if getattr(self, 'is_fullscreen', False):
            self._on_mouse_activity()
        delta = event.angleDelta().y()
        if delta != 0 and hasattr(self, 'event_handler'):
            step = 5
            self.event_handler._adjust_volume(step if delta > 0 else -step)

    def enterEvent(self, event):
        """鼠标进入窗口"""
        if self.pip_mode:
            self.pip_ctrl.show_overlay()
        elif not getattr(self, '_floating_hidden', False) and not getattr(self, 'is_fullscreen', False):
            self._show_floating_panels_on_enter()
        super().enterEvent(event)

    def leaveEvent(self, event):
        """鼠标离开窗口"""
        if self.pip_mode:
            safe_single_shot(50, self, self.pip_ctrl.delayed_hide_overlay)
        elif not getattr(self, '_floating_hidden', False) and not getattr(self, 'is_fullscreen', False):
            safe_single_shot(50, self, self._delayed_hide_floating_panels)
        super().leaveEvent(event)
