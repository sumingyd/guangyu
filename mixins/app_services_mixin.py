"""应用集成域：本地服务、系统托盘、更新检查与设置入口。

原先由 ServerMixin / TrayMixin / UpdateMixin / SettingsMixin 四个类分摊。它们没有
自己的一份域内状态，全部是「把主窗口接到外部能力上」的薄封装：服务与更新只碰
config 和各自的控制器，托盘与设置只碰窗口生命周期与设置门面。合并成一个协作
对象后，平台/系统集成只有一个入口，主类少 3 个基类。
"""

from PySide6.QtCore import Qt, QThread, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QDialog, QMenu, QSystemTrayIcon

from core.log_manager import global_logger as logger
from services.stream_protocols import is_network_stream_url
from ui.styles import AppStyles
from utils.platform_utils import is_android, is_macos

from .context_mixin import PlayerContextMixin



class AppServicesMixin(PlayerContextMixin):
    """应用集成：服务 / 托盘 / 更新 / 设置入口。"""

    # ---------------------------------------------------------------
    # HTTP 服务启停与 Web API
    # ---------------------------------------------------------------

    """从 IPTVPlayer 提取的 Server 管理职责"""

    def _auto_start_server(self):
        try:
            from server.app import set_main_window, start_server, get_server
            from server.routes import get_auth_token
            set_main_window(self)
            settings = self.config.load_server_settings()
            if not settings.get('auto_start', False):
                logger.info("HTTP 服务器未启动（默认关闭，可在“设置 > 网络 > 服务设置”中开启）")
                return
            port = settings.get('port', 8080)
            host = settings.get('host', '0.0.0.0')
            server = start_server(host=host, port=port)
            if not (server is not None and server.wait_started(2.0)):
                err = getattr(server, 'start_error', '') if server is not None else ''
                tr = getattr(self, 'language_manager', None)
                tr = tr.tr if tr is not None else (lambda key, default: default)
                self.status_bar_show_message(
                    tr('server_start_failed', '服务启动失败') + (f': {err}' if err else ''), 8000)
                logger.error(f"HTTP 服务器自动启动失败: {err or '端口未绑定成功'}")
                return
            tr = self.language_manager.tr
            token = get_auth_token()
            # server.port 是绑定成功后的实际端口：配置端口被占用时会自动顺延
            actual_port = server.port
            msg = (tr('server_started', '服务已启动') + f' http://localhost:{actual_port}  ' +
                   tr('server_auth_token', '认证码') + f': {token}')
            if server.requested_port != actual_port:
                msg += '  ' + tr('server_port_shifted', '端口 {requested} 已被占用，已改用 {port}').format(
                    requested=server.requested_port, port=actual_port)
            self.status_bar_show_message(msg, 10000)
            logger.info(f"HTTP 服务器已按用户设置启动: http://{host}:{actual_port}（认证码见服务设置）")
            if self._server_action is not None:
                self._server_action.setText(tr('server_stop', '停止服务'))
        except Exception as e:
            logger.error(f"自动启动服务失败: {e}")

    def _toggle_server(self):
        try:
            from server.app import get_server, start_server, stop_server, set_main_window
            from server.routes import get_auth_token
            set_main_window(self)
            server = get_server()
            tr = self.language_manager.tr
            if server.is_running():
                stop_server()
                self.status_bar_show_message(tr('server_stopped', '服务已停止'))
                self._server_action.setText(tr('server_start', '启动服务'))
            else:
                settings = self.config.load_server_settings()
                port = settings.get('port', 8080)
                host = settings.get('host', '0.0.0.0')
                server = start_server(host=host, port=port)
                if not (server is not None and server.wait_started(2.0)):
                    err = getattr(server, 'start_error', '') if server is not None else ''
                    self.status_bar_show_message(
                        tr('server_start_failed', '服务启动失败') + (f': {err}' if err else ''), 8000)
                    logger.error(f"启动服务失败: {err or '端口未绑定成功'}")
                    return
                token = get_auth_token()
                actual_port = server.port
                msg = (tr('server_started', '服务已启动') + f' http://localhost:{actual_port}  ' +
                       tr('server_auth_token', '认证码') + f': {token}')
                if server.requested_port != actual_port:
                    msg += '  ' + tr(
                        'server_port_shifted', '端口 {requested} 已被占用，已改用 {port}').format(
                        requested=server.requested_port, port=actual_port)
                self.status_bar_show_message(msg, 10000)
                self._server_action.setText(tr('server_stop', '停止服务'))
        except Exception as e:
            logger.error(f"切换服务失败: {e}")

    def _open_server_api(self):
        try:
            from server.app import get_server
            from server.routes import get_auth_token
            server = get_server()
            if not server or not server.is_running():
                tr = self.language_manager.tr
                self.status_bar_show_message(
                    tr('server_not_running_hint', '服务未运行，请先在“工具 > 服务”中启动服务'), 5000
                )
                return
            port = server.port
            token = get_auth_token()
            import webbrowser
            webbrowser.open(f'http://localhost:{port}/?token={token}')
        except Exception as e:
            logger.error(f"打开Server API失败: {e}")

    def _show_server_settings(self):
        """服务设置已并入「网络」页签，入口直接打开主设置对话框并定位到该分组。"""
        self.player_settings('network')


    # ---------------------------------------------------------------
    # 系统托盘、Dock 恢复与最小化到托盘
    # ---------------------------------------------------------------


    def _setup_system_tray(self):
        if is_macos():
            self._setup_macos_dock_restore()
        if is_android():
            self._system_tray = None
            self._tray_menu = None
            self._tray_record_action = None
            self._tray_available = False
            self._is_hidden_to_tray = False
            return
        if not QSystemTrayIcon.isSystemTrayAvailable():
            # GNOME 默认没有托盘/AppIndicator，此时隐藏主窗口会让程序"消失"且
            # 无法从托盘找回（静默失败），改为不创建托盘并降级为最小化。
            self._system_tray = None
            self._tray_menu = None
            self._tray_record_action = None
            self._tray_available = False
            self._is_hidden_to_tray = False
            logger.warning("当前桌面环境没有可用的系统托盘，关闭窗口时将改为最小化到任务栏")
            return
        self._tray_available = True
        import os
        project_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        icon_candidates = []
        if is_macos():
            icon_candidates.append(os.path.join(project_dir, 'resources', 'logo.icns'))
            icon_candidates.append(os.path.join(project_dir, 'resources', 'logo.png'))
        icon_candidates.append(os.path.join(project_dir, 'resources', 'logo.ico'))
        icon_path = None
        for p in icon_candidates:
            if os.path.exists(p):
                icon_path = p
                break
        icon = QIcon(icon_path) if icon_path else QIcon()
        self._system_tray = QSystemTrayIcon(icon, self)
        # 菜单必须挂父对象并由本对象持引用：QSystemTrayIcon::setContextMenu 不接管
        # 所有权，只用局部变量持有的话，函数返回后 Python 引用归零，PySide 会销毁
        # 这个 QMenu，托盘里留下悬空的菜单指针（macOS 上会在退出析构时崩）。
        tray_menu = QMenu(self)
        # 托盘菜单是独立弹窗，必须显式套主题，避免深色主题下白底白字
        try:
            from ui.styles import AppStyles
            tray_menu.setStyleSheet(AppStyles.player_menu_bar_style())
        except Exception:
            pass
        self._tray_menu = tray_menu
        tr = self.language_manager.tr
        show_action = tray_menu.addAction(tr('tray_show', '显示主窗口'))
        show_action.triggered.connect(self._tray_show_window)
        tray_menu.addSeparator()

        play_pause_action = tray_menu.addAction(tr('tray_play_pause', '播放/暂停'))
        play_pause_action.triggered.connect(self._tray_play_pause)
        prev_ch_action = tray_menu.addAction(tr('tray_prev', '上一频道'))
        prev_ch_action.triggered.connect(self._tray_prev_channel)
        next_ch_action = tray_menu.addAction(tr('tray_next', '下一频道'))
        next_ch_action.triggered.connect(self._tray_next_channel)
        mute_action = tray_menu.addAction(tr('tray_mute', '静音'))
        mute_action.triggered.connect(self._tray_toggle_mute)

        tray_menu.addSeparator()
        # 录制状态常驻托盘：未录制时也可点击进入录制任务窗口
        self._tray_record_action = tray_menu.addAction(tr('tray_recording_none', '未在录制'))
        self._tray_record_action.triggered.connect(self._open_recording_tasks)

        tray_menu.addSeparator()
        quit_action = tray_menu.addAction(tr('tray_quit', '退出程序'))
        quit_action.triggered.connect(self._tray_quit)
        self._system_tray.setContextMenu(tray_menu)
        self._system_tray.activated.connect(self._on_tray_activated)
        self._is_hidden_to_tray = False

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._tray_show_window()

    def _setup_macos_dock_restore(self):
        """macOS 上最小化到托盘后，点击 Dock 图标应恢复窗口。

        macOS 没有 Windows 那样的托盘双击习惯，用户会点 Dock 图标。
        Qt 在 Dock 重新激活应用时会给 QApplication 投递 ApplicationActivate /
        ApplicationStateChange 事件，这里据此把隐藏的主窗口找回来。
        """
        if getattr(self, '_mac_dock_restore_filter', None) is not None:
            return
        try:
            from PySide6.QtCore import QEvent, QObject, QTimer
            from PySide6.QtWidgets import QApplication
        except ImportError as e:
            logger.debug(f"安装 macOS Dock 恢复监听失败: {e}")
            return

        owner = self

        class _DockRestoreFilter(QObject):
            def eventFilter(self, obj, event):
                etype = event.type()
                if etype == QEvent.Type.ApplicationActivate:
                    QTimer.singleShot(0, owner._restore_from_dock_if_hidden)
                elif etype == QEvent.Type.ApplicationStateChange:
                    try:
                        if event.applicationState() == Qt.ApplicationState.ApplicationActive:
                            QTimer.singleShot(0, owner._restore_from_dock_if_hidden)
                    except Exception:
                        pass
                return False

        app = QApplication.instance()
        if app is None:
            return
        dock_filter = _DockRestoreFilter(app)
        app.installEventFilter(dock_filter)
        self._mac_dock_restore_filter = dock_filter

    def _restore_from_dock_if_hidden(self):
        if getattr(self, '_is_hidden_to_tray', False) and not self.isVisible():
            logger.info("检测到 Dock 重新激活，恢复隐藏到托盘的主窗口")
            self._tray_show_window()

    def _tray_show_window(self):
        self._is_hidden_to_tray = False
        self.show()
        self.activateWindow()
        self.raise_()
        for dock_name in getattr(self, '_tray_hidden_docks', []):
            dock = getattr(self, dock_name, None)
            if dock:
                dock.show()
                dock.setFloating(True)
        self._restore_tray_tool_windows()
        # 隐藏到托盘时若正在播放而暂停，恢复窗口后继续播放
        if getattr(self, '_was_playing_before_tray', False):
            pc = getattr(self, 'player_controller', None)
            if pc:
                pc.play()
            self._was_playing_before_tray = False

    def _tray_quit(self):
        self._force_quit = True
        self._is_hidden_to_tray = False
        self.close()

    def _tray_play_pause(self):
        pc = getattr(self, 'player_controller', None)
        if pc:
            if pc.is_playing and not pc.is_paused:
                pc.pause()
            else:
                pc.play()

    def _tray_prev_channel(self):
        if hasattr(self, '_switch_channel_safe'):
            self._switch_channel_safe(-1)

    def _tray_next_channel(self):
        if hasattr(self, '_switch_channel_safe'):
            self._switch_channel_safe(1)

    def _tray_toggle_mute(self):
        if hasattr(self, 'toggle_mute'):
            self.toggle_mute()

    def _open_recording_tasks(self):
        ctrl = getattr(self, 'recording_ctrl', None)
        if ctrl is not None:
            ctrl.open_tasks_dialog()

    def _update_recording_status(self, active: int, elapsed: float):
        """状态栏常驻录制提示；与控制条红点、托盘文案保持同一状态。"""
        label = getattr(self, '_status_record_label', None)
        if label is None:
            return
        from services.recording_planner import format_duration
        tr = self.language_manager.tr
        if active:
            text = tr('recording_status_bar', '● 录制中 {time}').replace(
                '{time}', format_duration(elapsed))
            if active > 1:
                text += f" ×{active}"
            label.setText(text)
            label.show()
        else:
            label.setText('')
            label.hide()

    def _update_tray_recording(self, active: int, elapsed: float):
        action = getattr(self, '_tray_record_action', None)
        tr = self.language_manager.tr
        from services.recording_planner import format_duration
        if action is not None:
            if active:
                text = tr('tray_recording_n', '录制中（{n}）').replace('{n}', str(active))
                action.setText(f"{text} {format_duration(elapsed)}")
            else:
                action.setText(tr('tray_recording_none', '未在录制'))
        tray = getattr(self, '_system_tray', None)
        if tray is not None:
            title = tr('app_title', 'GuangYu')
            if active:
                tray.setToolTip(
                    f"{title} · {tr('recording_title', '录制中')} {active} "
                    f"{format_duration(elapsed)}")
            else:
                tray.setToolTip(title)

    def _recording_keep_in_tray(self) -> bool:
        ctrl = getattr(self, 'recording_ctrl', None)
        service = getattr(ctrl, 'service', None)
        if service is None:
            return True
        return bool(service.settings.get('keep_in_tray', True))

    def _stop_recordings_for_tray(self):
        """用户关掉「托盘常驻保持录制」时，最小化到托盘前停止所有录制。"""
        ctrl = getattr(self, 'recording_ctrl', None)
        service = getattr(ctrl, 'service', None)
        if service is None:
            return
        for task in service.active_tasks():
            service.stop_task(task.id, '已最小化到托盘，录制停止')

    def _do_close_minimize_tray(self):
        tray = getattr(self, '_system_tray', None)
        if tray is None or not getattr(self, '_tray_available', True):
            # 没有托盘时隐藏窗口会让程序无法找回，降级为最小化到任务栏
            self._is_hidden_to_tray = False
            self.showMinimized()
            return
        tr = self.language_manager.tr
        self._is_hidden_to_tray = True
        if not self._recording_keep_in_tray():
            self._stop_recordings_for_tray()
        pc = self.player_controller
        if pc and pc.is_playing and not pc.is_paused:
            pc.pause()
            self._was_playing_before_tray = True
        else:
            self._was_playing_before_tray = False
        self._tray_hidden_docks = []
        for dock_name in ('epg_dock', 'playlist_dock', 'floating_dock'):
            dock = getattr(self, dock_name, None)
            if dock and dock.isVisible():
                self._tray_hidden_docks.append(dock_name)
                dock.blockSignals(True)
                dock.setFloating(False)
                dock.blockSignals(False)
        self._hide_tray_tool_windows()
        self.hide()
        tray = self._system_tray
        if tray:
            tray.show()
            tray.setToolTip(tr('app_title', 'GuangYu'))

    def _hide_tray_tool_windows(self):
        """隐藏父窗口不会连带隐藏 Qt.Window 子窗口，进入托盘前统一收起来。"""
        self._tray_hidden_tool_windows = []
        find_children = getattr(self, 'findChildren', None)
        if not callable(find_children):
            return
        for dialog in find_children(QDialog):
            try:
                if not dialog.isVisible() or dialog.isModal():
                    continue
                self._tray_hidden_tool_windows.append(dialog)
                dialog.hide()
            except RuntimeError:
                continue

    def _restore_tray_tool_windows(self):
        for dialog in getattr(self, '_tray_hidden_tool_windows', []):
            try:
                dialog.show()
            except RuntimeError:
                continue
        self._tray_hidden_tool_windows = []


    # ---------------------------------------------------------------
    # 检查更新与跨线程投递
    # ---------------------------------------------------------------

    """从 IPTVPlayer 提取的更新检查职责"""

    def _check_for_updates_async(self):
        if QThread.currentThread() != self.thread():
            from utils.thread_safety import invoke_on_thread
            invoke_on_thread(self, self._do_check_for_updates_async)
            return
        self._do_check_for_updates_async()

    @Slot()
    def _do_check_for_updates_async(self):
        self.update_ctrl.check_for_updates()

    @Slot(str, str, str)
    def _on_update_found(self, latest_version, current_version, download_url=""):
        self.update_ctrl._on_update_found(latest_version, current_version, download_url)

    def _manual_check_for_updates(self):
        """帮助 → 检查更新：绕过"本次已检查过"的短路，并给出可见反馈。"""
        try:
            self.status_bar_show_message(self.language_manager.tr('checking_update', '正在检查更新…'), 3000)
            self.update_ctrl.check_for_updates(force=True)
        except Exception as e:
            from core.log_manager import global_logger as logger
            logger.warning(f"手动检查更新失败: {e}")

    @Slot(bool, str)
    def _on_update_check_completed(self, success, message):
        self.update_ctrl._on_update_check_completed(success, message)


    # ---------------------------------------------------------------
    # 设置/主题/语言入口与源超时兜底
    # ---------------------------------------------------------------

    """从 IPTVPlayer 提取的设置/主题/语言/对话框职责"""

    def set_language(self, language: str):
        self.settings_ops.set_language(language)

    def set_theme(self, theme: str):
        self.settings_ops.set_theme(theme)

    def set_color_mode(self, mode: str):
        self.settings_ops.set_color_mode(mode)

    def set_visual_style(self, style: str):
        self.settings_ops.set_visual_style(style)

    def set_layout_theme(self, theme: str):
        """切换布局级主题（结构层），与颜色/视觉风格相互独立。"""
        self.settings_ops.set_layout_theme(theme)

    def set_native_chrome(self, enabled: bool):
        """窗口外壳兼容模式：异常时强制回退原生窗口。"""
        self.settings_ops.set_native_chrome(enabled)

    def show_about(self):
        self.settings_ops.show_about()

    def open_log_directory(self):
        self.settings_ops.open_log_directory()

    def player_settings(self, focus: str | None = None):
        self.settings_ops.player_settings(focus)

    def _toggle_file_association(self):
        from ui.dialogs.file_association_dialog import FileAssociationDialog
        dialog = FileAssociationDialog(self)
        dialog.exec()

    def _reset_statusbar_style(self):
        self.status_bar.setStyleSheet(AppStyles.statusbar_style())

    def _cancel_source_timeout(self):
        timer = getattr(self, '_source_timeout_timer', None)
        if timer is None:
            return
        try:
            timer.stop()
        except RuntimeError:
            # C++ 对象已销毁（退出流程），清掉引用避免反复报错
            self._source_timeout_timer = None

    def _on_source_timeout(self, channel=None):
        """loadfile 超过网络超时仍未出流时的兜底：走与 END_FILE(ERROR) 相同的失败分支。"""
        pc = getattr(self, 'player_controller', None)
        if pc is None or getattr(pc, '_user_stopped', False):
            return
        # FILE_LOADED 后已正常出流（定时器可能尚未取消），不判定失败
        if getattr(pc, 'is_playing', False):
            return
        if getattr(self, 'play_state', None) is not None and self.play_state.is_catchup_or_timeshift:
            return
        url = getattr(pc, 'current_url', '') or ''
        if not url:
            return
        name = (channel or getattr(self, 'current_channel', None) or {}).get('name', '')
        u = url.lower()
        is_network = (is_network_stream_url(u)
                      or pc._is_network_drive(url))
        if not is_network:
            logger.warning(f"源超时（本地/网络盘文件，不重连）: {name} url={url}")
            return

        logger.warning(f"源超时：loadfile 后超过网络超时仍未出流，按失败重连: {name} url={url}")
        # 与 END_FILE(ERROR)/直播 EOF 使用同一断流入口，保证计数与终态一致
        playback_ctrl = getattr(self, 'playback_ctrl', None)
        if playback_ctrl is not None and hasattr(playback_ctrl, 'on_live_disconnect'):
            playback_ctrl.on_live_disconnect(url, reason='source_timeout')
            return
        # 兜底：无控制器时保持原行为
        pc.is_playing = False
        pc.is_paused = False
        pc._safe_emit(pc.play_state_changed, False)
        # 兜底：无控制器时也必须走同一份退避预算，避免出现第二套重连计数
        from core.stream_health import ReconnectBudget
        from time import monotonic
        budget = getattr(pc, 'reconnect_budget', None)
        if budget is None:
            budget = ReconnectBudget()
            pc.reconnect_budget = budget
        decision = budget.note_failure(monotonic())
        if decision.reason == 'duplicate':
            return
        pc._reconnect_count = decision.attempt
        if decision.accepted:
            pc._next_reconnect_delay_ms = decision.delay_ms
            try:
                pc.stream_health.note_reconnect()
            except AttributeError:
                pass
            logger.info(f"断线自动重连 ({decision.attempt}/{pc._max_reconnect})，"
                        f"{decision.delay_sec:.0f}s 后重试")
            pc._safe_emit(pc.reconnect_requested, url)
        else:
            logger.error("重连预算耗尽，停止重连")
            pc._reconnect_exhausted = True
            tr = getattr(getattr(self, 'language_manager', None), 'tr', None)
            message = (tr('reconnect_failed', '重连失败，请检查网络或更换频道')
                       if tr else '重连失败，请检查网络或更换频道')
            pc._safe_emit(pc.play_error, message)
