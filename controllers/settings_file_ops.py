"""设置和文件操作的对外入口（原 4.8k 行单文件按职责拆分后的门面）。

真正的实现分散在 controllers 下几个 mixin 模块里：

* settings_dialog_layout：设置窗口尺寸计算与记忆
* settings_sections_*：设置页各页签的界面搭建
* settings_save_apply：设置页读值/保存/应用
* settings_help：关于、日志目录、使用说明
* playlist_file_ops：播放列表与单流文件的打开/保存

这里只保留入口方法（设置对话框总装、外观预览回滚、保存并关闭、
语言/主题切换）以及被测试直接打桩的运行时参数应用逻辑，
对外仍通过 SettingsFileOperations 一个类使用。
"""

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.log_manager import global_logger as logger
from core.config_manager import ConfigManager
from core.subscription_manager import global_subscription_manager
from core.stream_health import resolve_timeout_profile
from core.version import CURRENT_VERSION
from services.mpv_common import AUDIO_SPDIF_MAP
from ui.styles import AppStyles
from ui.theme_manager import get_theme_manager
from controllers.main_window_protocol import MainWindowProtocol

# 拆分后的实现模块。SettingsFileOperations 只是把它们组装起来，
# 原有方法名与导入路径保持不变；下面同时再导出原先定义在本模块的
# 模块级名字（默认值表、两个线程类、台标行控件、使用说明正文），
# 避免既有导入语句失效。
from controllers.settings_dialog_layout import SettingsDialogLayoutMixin
from controllers.settings_sections_common import SettingsSectionsCommonMixin
from controllers.settings_sections_basic import SettingsBasicSectionsMixin
from controllers.settings_sections_network import SettingsNetworkSectionsMixin
from controllers.settings_sections_playback import SettingsPlaybackSectionsMixin
from controllers.settings_sections_sources import (
    SettingsSourceSectionsMixin,
    _LogoSourcesWidget,
)
from controllers.settings_save_apply import (
    SettingsSaveApplyMixin,
    _PLAYBACK_DEFAULT_WIDGETS,
)
from controllers.settings_help import DEFAULT_USAGE_CONTENT, SettingsHelpMixin
from controllers.playlist_file_ops import (
    PlaylistFileOpsMixin,
    _AutoOpenPlaylistThread,
    _EpgLoadThread,
)


class SettingsFileOperations(
    SettingsDialogLayoutMixin,
    SettingsSectionsCommonMixin,
    SettingsBasicSectionsMixin,
    SettingsNetworkSectionsMixin,
    SettingsPlaybackSectionsMixin,
    SettingsSourceSectionsMixin,
    SettingsSaveApplyMixin,
    SettingsHelpMixin,
    PlaylistFileOpsMixin,
):
    """设置和文件操作 - 管理配置和文件I/O"""

    def __init__(self, main_window: MainWindowProtocol):
        self.window: MainWindowProtocol = main_window

    def _tr(self, key, default=None):
        w = self.window
        if w and w.language_manager:
            return w.language_manager.tr(key, default or key)
        return default or key

    # ==================== 设置对话框 ====================

    def player_settings(self, focus: str | None = None):
        dialog = self._create_settings_dialog()
        tr = self._tr

        playback_settings = self.window.config.load_playback_settings() if self.window.config else {}

        main_layout = QVBoxLayout(dialog)
        main_layout.setContentsMargins(8, 8, 8, 8)

        # 使用 Tab 分页，避免单页内容过长。
        # 各页内容按需构建（懒加载）：打开设置时只构建首屏页，重模块导入、
        # 设备探测和大量控件的主题计算都推迟到用户真正切到该页时。
        tab_widget = QTabWidget()
        tab_widget.setObjectName("settings_tab_widget")
        main_layout.addWidget(tab_widget, 1)

        tab_specs = [
            ('general', 'general_settings_tab', '常规'),
            ('playback', 'playback_settings_tab', '播放设置'),
            ('network', 'network_settings_tab', '网络'),
            ('subscription', 'subscription_sources_tab', '订阅源管理'),
            ('appearance', 'appearance_settings_tab', '外观'),
            ('sync', 'lan_sync_tab', '同步'),
        ]
        page_layouts = {}
        page_widgets = {}
        for key, title_key, title_default in tab_specs:
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)
            tab_widget.addTab(page, tr(title_key, title_default))
            page_layouts[key] = page_layout
            page_widgets[key] = page

        built = set()
        built_refs = {}

        def _make_scroll(content):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(content)
            return scroll

        def _build_general():
            general_content = QWidget()
            general_content_layout = QHBoxLayout(general_content)
            general_content_layout.setContentsMargins(0, 0, 0, 0)
            general_content_layout.setSpacing(8)
            screensaver_section = self._build_screensaver_section(tr)
            general_left = QVBoxLayout()
            general_left.setSpacing(6)
            general_left.addWidget(self._build_general_app_section(tr))
            general_left.addWidget(self._build_close_behavior_section(tr))
            general_left.addStretch()
            general_right = QVBoxLayout()
            general_right.setSpacing(6)
            general_right.addWidget(screensaver_section)
            general_right.addStretch()
            general_content_layout.addLayout(general_left, 1)
            general_content_layout.addLayout(general_right, 1)
            scroll = _make_scroll(general_content)
            page_layouts['general'].addWidget(scroll)
            return {'scroll': scroll, 'screensaver': screensaver_section}

        def _build_playback():
            playback_content = QWidget()
            playback_content_layout = QHBoxLayout(playback_content)
            playback_content_layout.setContentsMargins(0, 0, 0, 0)
            playback_content_layout.setSpacing(8)
            protocol_basic, protocol_advanced, protocol_cache = (
                self._build_protocol_groups(tr, playback_settings))
            behavior_group, video_group, audio_group, subtitle_group, extras_hint = (
                self._build_playback_extras_groups(tr, playback_settings))
            # 三列：协议 / 缓存+播放行为 / 图像+音频+字幕
            playback_col1 = QVBoxLayout()
            playback_col1.setSpacing(2)
            playback_col1.addWidget(protocol_basic)
            playback_col1.addWidget(protocol_advanced)
            playback_col1.addWidget(extras_hint)
            playback_col1.addStretch()
            playback_col2 = QVBoxLayout()
            playback_col2.setSpacing(2)
            playback_col2.addWidget(protocol_cache)
            playback_col2.addWidget(behavior_group)
            playback_col2.addStretch()
            playback_col3 = QVBoxLayout()
            playback_col3.setSpacing(2)
            playback_col3.addWidget(video_group)
            playback_col3.addWidget(audio_group)
            playback_col3.addWidget(subtitle_group)
            playback_col3.addStretch()
            playback_content_layout.addLayout(playback_col1, 1)
            playback_content_layout.addLayout(playback_col2, 1)
            playback_content_layout.addLayout(playback_col3, 1)
            scroll = _make_scroll(playback_content)
            page_layouts['playback'].addWidget(scroll)
            return {'scroll': scroll}

        def _build_network():
            network_content = QWidget()
            network_content_layout = QHBoxLayout(network_content)
            network_content_layout.setContentsMargins(0, 0, 0, 0)
            network_content_layout.setSpacing(8)
            stream_section = self._build_network_stream_section(tr, playback_settings)
            server_section = self._build_server_section(tr)
            # 两列：连接+流媒体请求 / 加速代理+服务设置
            network_left = QVBoxLayout()
            network_left.setSpacing(6)
            network_left.addWidget(self._build_connection_section(tr, playback_settings))
            network_left.addWidget(stream_section)
            network_left.addStretch()
            network_right = QVBoxLayout()
            network_right.setSpacing(6)
            network_right.addWidget(self._build_github_proxy_section(tr))
            network_right.addWidget(server_section)
            network_right.addStretch()
            network_content_layout.addLayout(network_left, 1)
            network_content_layout.addLayout(network_right, 1)
            scroll = _make_scroll(network_content)
            page_layouts['network'].addWidget(scroll)
            return {'scroll': scroll,
                    'stream_section': stream_section,
                    'server_section': server_section}

        def _build_subscription():
            playlist_section = self._build_subscription_section(tr, 'playlist', playback=False)
            epg_section = self._build_subscription_section(tr, 'epg', playback=False)
            subscription_content = QWidget()
            subscription_content_layout = QVBoxLayout(subscription_content)
            subscription_content_layout.setContentsMargins(0, 0, 0, 0)
            subscription_content_layout.setSpacing(8)
            # 分两层：上层两个订阅源列表并排（同类信息，等宽），
            # 下层台标来源整行铺开。
            sources_row = QHBoxLayout()
            sources_row.setSpacing(8)
            sources_row.addWidget(playlist_section['group'], 1)
            sources_row.addWidget(epg_section['group'], 1)
            subscription_content_layout.addLayout(sources_row)
            subscription_content_layout.addWidget(self._build_logo_section(tr))
            subscription_content_layout.addStretch()
            scroll = _make_scroll(subscription_content)
            page_layouts['subscription'].addWidget(scroll)

            self._connect_subscription_signals(playlist_section, epg_section)
            if self.window.subscription_ui_ctrl:
                self.window.subscription_ui_ctrl.load_subscription_sources_to_ui(
                    pl_widget=playlist_section['list_widget'],
                    epg_widget=epg_section['list_widget']
                )
            return {'scroll': scroll}

        def _build_appearance():
            # 外观页：单独成页，用户反馈「字小」时第一眼就能在 Tab 上看到。
            appearance_content = QWidget()
            appearance_content_layout = QVBoxLayout(appearance_content)
            appearance_content_layout.setContentsMargins(0, 0, 0, 0)
            self._build_appearance_section(tr, appearance_content_layout)
            scroll = _make_scroll(appearance_content)
            page_layouts['appearance'].addWidget(scroll)
            return {'scroll': scroll}

        def _build_sync():
            sync_section = self._build_sync_section(tr)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(sync_section)
            page_layouts['sync'].addWidget(scroll)
            return {'scroll': scroll}

        builders = {
            'general': _build_general,
            'playback': _build_playback,
            'network': _build_network,
            'subscription': _build_subscription,
            'appearance': _build_appearance,
            'sync': _build_sync,
        }
        key_by_index = {index: spec[0] for index, spec in enumerate(tab_specs)}

        def ensure_tab(key):
            if key in built:
                return built_refs.get(key)
            builder = builders.get(key)
            if builder is None:
                return None
            refs = builder()
            built.add(key)
            built_refs[key] = refs
            # 下拉框按内容收缩（通用样式 min-width:120px 会让三列布局出横向滚动条），
            # 并把输入框/下拉/数字框/按钮统一到同一高度
            self._normalize_settings_controls(page_widgets[key])
            # 对话框已经显示后再构建的页不在 register_window 的遍历范围里，
            # 这里只补本页的控件样式，窗口级 QSS 由父级级联。
            if dialog.isVisible():
                try:
                    get_theme_manager().apply_theme_to_widgets(page_widgets[key])
                except Exception as e:
                    logger.debug(f"设置页应用主题失败: {e}")
            return refs

        def _on_tab_changed(index):
            key = key_by_index.get(index)
            ensure_tab(key)
            if (getattr(dialog, '_settings_auto_height', False)
                    and dialog.isVisible()):
                # 等新页布局完成后再量内容高度，避免拿到旧页的几何
                QTimer.singleShot(
                    0, dialog,
                    lambda p=page_widgets.get(key): self._adapt_settings_dialog_height(dialog, p))

        tab_widget.currentChanged.connect(_on_tab_changed)

        def _ensure_all_tabs():
            for key, _title_key, _title_default in tab_specs:
                ensure_tab(key)

        # 记录打开对话框时的订阅配置，作为「保存」时判断是否需要重新下载的基线
        dialog._old_playlist_sources = [
            dict(s) for s in global_subscription_manager.get_playlist_sources()]
        dialog._old_epg_sources = [
            dict(s) for s in global_subscription_manager.get_epg_sources()]
        dialog._old_active_playlist_index = (
            global_subscription_manager.get_active_playlist_source_index())
        # 「恢复默认」需要改到所有页的控件，先确保各页都已构建
        dialog._ensure_all_tabs = _ensure_all_tabs

        # 底部操作栏固定落脚点：左「恢复默认」，右「取消 / 保存」，保存为主按钮
        footer = QWidget()
        footer.setObjectName("settingsFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 4, 12, 4)
        footer_layout.setSpacing(8)

        reset_button = QPushButton(tr("reset_defaults", "恢复默认"))
        reset_button.setObjectName("settings_reset_button")
        reset_button.setMinimumHeight(self._sx(32))
        reset_button.clicked.connect(lambda: self._reset_settings_defaults(dialog))

        cancel_button = QPushButton(tr("cancel_button", "Cancel"))
        cancel_button.setMinimumHeight(self._sx(32))
        save_button = QPushButton(tr("save_button", "Save"))
        save_button.setProperty('settingsPrimary', True)
        save_button.setMinimumHeight(self._sx(32))
        save_button.clicked.connect(lambda: self._save_and_close_settings(dialog))
        # 外观是即时预览：取消时回到打开对话框前的档位，避免"改完未保存却已生效"
        from ui import typography
        initial_display = typography.current_display()
        dialog._settings_saved = False
        dialog._display_preview_rolled_back = False
        cancel_button.clicked.connect(lambda: self._cancel_settings(dialog, initial_display))
        # Esc / Alt+F4 / 标题栏关闭都会发出 rejected，与“取消”按钮共用同一套回滚
        self._bind_display_rollback(dialog, initial_display)

        footer_layout.addWidget(reset_button)
        footer_layout.addStretch(1)
        footer_layout.addWidget(cancel_button)
        footer_layout.addWidget(save_button)
        main_layout.addWidget(footer)

        # 首屏只构建「常规」；指定入口时再构建目标页。
        ensure_tab('general')

        if focus == 'screensaver':
            # 屏保在「常规」页签（索引 0），打开后滚动到屏保分组
            tab_widget.setCurrentIndex(0)
            general_refs = built_refs.get('general') or {}
            general_scroll = general_refs.get('scroll')
            screensaver_section = general_refs.get('screensaver')

            def _reveal_screensaver():
                # 等对话框真正显示、滚动区几何确定后再定位，避免打开后停在顶部
                if (dialog.isVisible() and general_scroll is not None
                        and screensaver_section is not None):
                    general_scroll.ensureWidgetVisible(screensaver_section, 0, 0)

            QTimer.singleShot(0, _reveal_screensaver)

        elif focus in ('network', 'network_stream'):
            # HTTP 服务 / 流媒体请求设置已并入「网络」页签（索引 2）
            network_refs = ensure_tab('network') or {}
            tab_widget.setCurrentIndex(2)
            network_scroll = network_refs.get('scroll')
            target = (network_refs.get('stream_section')
                      if focus == 'network_stream'
                      else network_refs.get('server_section'))

            def _reveal_target():
                if (dialog.isVisible() and network_scroll is not None
                        and target is not None):
                    network_scroll.ensureWidgetVisible(target, 0, 0)

            QTimer.singleShot(0, _reveal_target)

        # 先套主题再量内容高度：说明文字/控件的样式会改变 sizeHint，
        # 量早了会把网络页算矮 70 多像素。
        try:
            tm = get_theme_manager()
            tm.register_window(dialog)
        except Exception:
            tm = None
        self._apply_initial_dialog_size(dialog, tab_widget.currentWidget())
        dialog.exec()
        self._save_settings_dialog_size(dialog)
        if tm:
            try:
                tm.unregister_window(dialog)
            except Exception as e:
                logger.debug(f"注销窗口失败: {e}")

    # ==================== 外观预览与回滚 ====================

    def _apply_display_settings(self, tier, percent):
        """把档位写入单一真源并触发全局重刷（QSS + 固定尺寸）。"""
        try:
            get_theme_manager().set_display_settings(tier, percent)
        except Exception as e:
            logger.error(f"应用字号/缩放设置失败: {e}")

    def _bind_display_rollback(self, dialog, initial_display):
        """把对话框的 rejected 信号接到字号/缩放回滚。

        Esc、Alt+F4 和标题栏关闭都走 rejected；只连接取消按钮会漏掉这些路径。
        """
        dialog.rejected.connect(
            lambda: self._rollback_display_preview(dialog, initial_display))

    def _rollback_display_preview(self, dialog, initial_display):
        """回滚打开设置页之前的字号/缩放预览。

        只回滚即时预览的外观项；其余设置本来就只在“保存”时落盘。
        保存成功后的关闭带 _settings_saved 标记，不能再回滚。
        """
        if getattr(dialog, '_settings_saved', False):
            return
        if getattr(dialog, '_display_preview_rolled_back', False):
            return
        dialog._display_preview_rolled_back = True
        try:
            get_theme_manager().set_display_settings(*initial_display)
        except Exception as e:
            logger.debug(f"回滚字号/缩放设置失败: {e}")

    def _cancel_settings(self, dialog, initial_display):
        """取消外观预览：恢复到打开对话框前的档位并关闭。"""
        self._rollback_display_preview(dialog, initial_display)
        dialog.close()

    # ==================== 保存与关闭 ====================

    def _save_and_close_settings(self, dialog):
        try:
            # 代理协议校验：Socks5 等 mpv 不支持的协议不允许保存成功，
            # 否则用户会以为已生效（实际 mpv 会忽略）。
            proxy_edit = dialog.findChild(QLineEdit, "http_proxy_edit")
            if isinstance(proxy_edit, QLineEdit):
                bad_proxy = self._invalid_proxy_text(proxy_edit.text())
                if bad_proxy:
                    QMessageBox.warning(
                        dialog,
                        self._tr("warning", "警告"),
                        self._tr(
                            "invalid_proxy_url",
                            "代理地址只支持 http:// 或 https://（当前为：{url}）。\n"
                            "socks5:// 不被 mpv 支持，请先在本机转成本地 HTTP 代理端口。"
                        ).format(url=bad_proxy)
                    )
                    proxy_edit.setFocus()
                    return

            # 台标来源优先级先校验并落盘；失败时保持对话框打开，避免其它设置被半保存
            if not self._save_logo_settings(dialog):
                return

            # 订阅源在对话框内只改列表，因此用「打开对话框时」的配置做对比基线；
            # 保存时再读配置会拿到已改动后的值，导致改 URL 后不触发重新下载。
            old_playlist = getattr(dialog, '_old_playlist_sources', None)
            old_epg = getattr(dialog, '_old_epg_sources', None)
            old_active_index = getattr(dialog, '_old_active_playlist_index', None)
            if old_playlist is None:
                old_playlist = global_subscription_manager.get_playlist_sources()
            if old_epg is None:
                old_epg = global_subscription_manager.get_epg_sources()
            if old_active_index is None:
                old_active_index = global_subscription_manager.get_active_playlist_source_index()

            # 订阅页未打开过时列表控件不存在，此时沿用打开对话框时的基线，
            # 避免「只在别的页改了设置」把订阅源清空。
            new_playlist = self._extract_sources_from_ui('playlist', fallback=old_playlist)
            new_epg = self._extract_sources_from_ui('epg', fallback=old_epg)
            new_playback = self._extract_playback_settings(dialog)

            # 无条件写入：删光订阅源也要能保存为空
            global_subscription_manager._config.save_playlist_sources(new_playlist)
            global_subscription_manager._config.save_epg_sources(new_epg)

            self._save_intervals(dialog)
            # 更新间隔改动后立即重建定时器，不用重启程序
            self._apply_refresh_interval_changes()
            self._save_close_behavior(dialog)
            self._save_screensaver_settings(dialog)
            self._save_github_proxy_settings(dialog)
            self._save_server_settings(dialog)
            self._save_sync_settings(dialog)
            self._save_detailed_media_settings(dialog)
            self._apply_playback_settings(new_playback)
            self._save_theme_choices(dialog)

            playlist_changed, new_active_index = self._check_playlist_changed(old_playlist, new_playlist, old_active_index)
            if playlist_changed:
                self._reload_playlist_async(new_playlist, new_active_index)
                self._notify_sync_sources_changed()

            if self._check_epg_changed(old_epg, new_epg):
                epg_thread = _EpgLoadThread(self.window)
                epg_thread.done.connect(self._on_epg_reload_done)
                epg_thread.finished.connect(epg_thread.deleteLater)
                epg_thread.start()

            # 语言切换会重建菜单与界面文案，放到其余配置落盘之后
            self._save_general_app_settings(dialog)

            self._apply_logo_settings_change(dialog)
            # 保存成功后 close() 也会发 rejected，标记后跳过外观回滚
            dialog._settings_saved = True
            dialog.close()
            try:
                self.window.status_bar_show_message(self._tr("settings_saved", "设置已保存"), 3000)
            except Exception:
                pass
        except Exception as e:
            logger.error(f"保存订阅设置失败: {e}")
            dialog.close()

    @staticmethod
    def _apply_runtime_playback_params(pc, old_playback, new_playback):
        """即时应用可运行时修改的播放参数到 mpv。

        参数分类（基于 mpv 文档与项目代码）：
        - 运行时可改 property（framedrop/video-sync/hwdec/tls-verify/
          network-timeout/audio-passthrough）：直接 set_property_string 即时生效
        - 下次切台即生效（rtsp-transport/cache-secs/demuxer-*）：
          在 _setup_protocol_options 中每次播放时重新应用，无需此处处理
        - 必须重启 mpv 的 option（vo）：运行时改不生效，记录日志提示用户
        """
        if not hasattr(pc, 'set_property_string'):
            return

        # 运行时可改属性映射：(配置键, mpv属性名)
        runtime_props = [
            ('framedrop', 'framedrop'),
            ('video_sync', 'video-sync'),
            ('hwdec', 'hwdec'),
        ]
        for cfg_key, mpv_prop in runtime_props:
            old_val = old_playback.get(cfg_key)
            new_val = new_playback.get(cfg_key)
            if old_val == new_val or new_val is None:
                continue
            try:
                # hwdec 需要 bool 兼容处理（与 _ensure_mpv_initialized 一致）
                if cfg_key == 'hwdec':
                    if isinstance(new_val, bool):
                        new_val = 'auto-copy' if new_val else 'no'
                    else:
                        hwdec_str = str(new_val).lower()
                        if hwdec_str in ('auto', 'auto-copy', 'no'):
                            pass
                        elif hwdec_str in ('true', '1', 'yes'):
                            new_val = 'auto-copy'
                        else:
                            new_val = 'no'
                    # 运动补偿/细节增强开启时，原生硬解接不上滤镜，按需保持 copy-back
                    if hasattr(pc, 'resolve_hwdec_setting'):
                        new_val = pc.resolve_hwdec_setting(new_val)
                elif cfg_key == 'framedrop':
                    # 旧配置可能残留 insert/none/never（mpv 不认），即时应用时一并纠正
                    fd = str(new_val).lower()
                    if fd == 'yes':
                        fd = 'decoder+vo'
                    new_val = fd if fd in ('no', 'vo', 'decoder', 'decoder+vo') else 'vo'
                elif cfg_key == 'video_sync':
                    vs = str(new_val).lower()
                    if vs not in ('audio', 'display-resample', 'display-resample-vdrop',
                                  'display-resample-desync', 'display-tempo',
                                  'display-vdrop', 'display-adrop', 'display-desync', 'desync'):
                        vs = 'audio'
                    new_val = vs
                pc.set_property_string(mpv_prop, str(new_val))
            except Exception as e:
                logger.debug(f"即时应用 {mpv_prop}={new_val} 失败: {e}")

        # TLS 校验：mpv 支持运行时写入 tls-verify（已实测），不必重启
        old_tls = old_playback.get('tls_verify')
        new_tls = new_playback.get('tls_verify')
        if old_tls != new_tls and new_tls is not None:
            try:
                pc.set_property_string('tls-verify', 'yes' if new_tls else 'no')
            except Exception as e:
                logger.debug(f"即时应用 tls-verify={new_tls} 失败: {e}")

        # 网络超时：分操作超时后，运行中的 mpv 只能即时更新“中途读超时”
        # （network-timeout）；open/probe 在下一次 loadfile 时生效。
        old_profile = resolve_timeout_profile(old_playback)
        new_profile = resolve_timeout_profile(new_playback)
        if old_profile.read_sec != new_profile.read_sec:
            try:
                pc.set_property_string('network-timeout', str(new_profile.read_sec))
            except Exception as e:
                logger.debug(f"即时应用 network-timeout={new_profile.read_sec} 失败: {e}")
        if (old_profile.open_sec != new_profile.open_sec or
                old_profile.probe_sec != new_profile.probe_sec):
            logger.info("打开/探测超时已更改，将在下一次起播时生效")

        # 反交错：auto 用 mpv 的 deinterlace=auto（FFmpeg 检测到隔行帧才插滤镜），
        # yes（旧配置）仍用 yadif bob 滤镜。
        old_di = old_playback.get('deinterlace', 'no')
        new_di = new_playback.get('deinterlace', 'no')
        if old_di != new_di:
            try:
                di_val = str(new_di).lower()
                if di_val == 'auto':
                    pc._disable_deinterlace_filter()
                    pc.set_property_string('deinterlace', 'auto')
                elif di_val == 'yes':
                    pc.set_property_string('deinterlace', 'no')
                    pc._enable_deinterlace_filter()
                else:
                    pc.set_property_string('deinterlace', 'no')
                    pc._disable_deinterlace_filter()
            except Exception as e:
                logger.debug(f"即时应用 deinterlace={new_di} 失败: {e}")

        # audio_passthrough 需要特殊处理（映射到 audio-spdif）
        old_pt = old_playback.get('audio_passthrough', 'never')
        new_pt = new_playback.get('audio_passthrough', 'never')
        if old_pt != new_pt:
            try:
                pt_val = AUDIO_SPDIF_MAP.get(new_pt, '') if new_pt else ''
                pc.set_property_string('audio-spdif', pt_val)
            except Exception as e:
                logger.debug(f"即时应用 audio-passthrough={new_pt} 失败: {e}")

        # 必须重启 mpv 的 option 变化记录日志（tls-verify/network-timeout 已改为运行时生效）
        restart_required_keys = ('vo',)
        for key in restart_required_keys:
            if old_playback.get(key) != new_playback.get(key):
                logger.info(
                    f"播放参数 {key} 已更改，将在下次重启播放器后完全生效"
                )
                break

    # ==================== 语言 / 主题 ====================

    def set_language(self, language: str):
        try:
            self.window.language_manager.set_language(language)
            ConfigManager().save_language_settings(language)

            current_version = CURRENT_VERSION
            tr = self.window.language_manager.tr
            new_title = f"{tr('app_title', 'ISEP')} v{current_version}"
            self.window.setWindowTitle(new_title)
            if self.window._title_label:
                self.window._title_label.setText(new_title)

            if hasattr(self.window, 'setup_menu_bar'):
                self.window.setup_menu_bar()

            self.window.language_manager.update_ui_texts(self.window)

            if hasattr(self.window, 'status_bar_show_message'):
                self.window.status_bar_show_message(tr("language_changed", "Language changed"))
        except Exception as e:
            logger.error(f"切换语言失败: {e}")
            if hasattr(self.window, 'status_bar_show_message'):
                fallback = getattr(self.window.language_manager, 'tr', lambda x, y: x) if self.window.language_manager else lambda x, y: x
                self.window.status_bar_show_message(fallback("language_change_failed", "Failed"))

    def set_theme(self, theme: str):
        get_theme_manager().set_theme(theme)

    def set_color_mode(self, mode: str):
        get_theme_manager().set_color_mode(mode)

    def set_visual_style(self, style: str):
        get_theme_manager().set_visual_style(style)

    def set_layout_theme(self, theme: str):
        """应用布局主题：结构由 LayoutEngine 负责，这里只做入口与错误兜底。"""
        engine = getattr(self.window, 'layout_engine', None)
        if engine is None:
            logger.debug("布局主题引擎尚未初始化，跳过切换")
            return
        engine.apply_theme(theme)

    def set_native_chrome(self, enabled: bool):
        engine = getattr(self.window, 'layout_engine', None)
        if engine is not None:
            engine.set_native_chrome(enabled)

    def _reapply_all_styles(self):
        w = self.window
        w.setStyleSheet(AppStyles.main_window_style())

        for attr, style_func in [
            ('_title_bar', AppStyles.title_bar_style),
            ('_title_label', AppStyles.title_label_style),
            ('_custom_menu_bar', AppStyles.player_menu_bar_style),
            ('central_widget', AppStyles.player_background_style),
            ('video_frame', AppStyles.player_background_style),
            ('video_placeholder', AppStyles.player_video_placeholder_style),
            ('status_bar', AppStyles.statusbar_style),
            ('toolbar', AppStyles.player_menu_bar_style),
        ]:
            widget = getattr(w, attr, None)
            if widget:
                widget.setStyleSheet(style_func())

        for dock_attr in ['epg_dock', 'playlist_dock', 'floating_dock']:
            panel = getattr(w, dock_attr, None)
            if panel:
                container = panel.widget()
                if container and hasattr(container, 'setStyleSheet'):
                    container.setStyleSheet(AppStyles.player_panel_style())
                panel.update()

        if hasattr(w, '_reapply_floating_panel_styles'):
            w._reapply_floating_panel_styles()
        if hasattr(w, '_reapply_side_panel_styles'):
            w._reapply_side_panel_styles()

        w.update()
        QApplication.processEvents()
