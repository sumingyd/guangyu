"""设置对话框的基础分区：外观、通用、关闭行为、屏保、GitHub 代理、连接、网络流。

只负责搭界面，读值写值仍由 SettingsSaveApplyMixin 里的方法完成。
"""

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
)

from ui.styles import AppStyles
from ui.theme_manager import get_theme_manager


class SettingsBasicSectionsMixin:
    """设置对话框的基础分区，由 SettingsFileOperations 继承。"""

    def _build_appearance_section(self, tr, parent_layout):
        """构建「外观」分组：字号档位 + 界面缩放。

        两者共用 ui/typography.py 这一份真源：
        * 界面缩放整体等比（文字/图标/间距/行高）；
        * 字号档位只在缩放基础上再偏文字。
        改动即时生效并写入配置，取消时由 _cancel_settings 回滚。
        """
        from ui import typography

        group = self._settings_card(tr("appearance_settings", "外观"))
        layout = self._settings_form(group)

        tier_combo = QComboBox()
        tier_combo.setObjectName("font_size_tier_combo")
        for key in ('small', 'standard', 'large', 'xlarge'):
            tier_info = typography.FONT_TIERS[key]
            text = tr(f"font_size_{key}", f"{tier_info['zh']}（{tier_info['pt']:g}pt）")
            tier_combo.addItem(text, key)

        scale_combo = QComboBox()
        scale_combo.setObjectName("ui_scale_combo")
        for percent in typography.UI_SCALE_OPTIONS:
            scale_combo.addItem(f"{percent}%", percent)

        tier, percent = typography.current_display()
        tier_combo.setCurrentIndex(max(0, tier_combo.findData(tier)))
        scale_combo.setCurrentIndex(max(0, scale_combo.findData(percent)))

        layout.addRow(self._form_label(tr("font_size_label", "字体大小:")),
                      self._combo_row(tier_combo))
        layout.addRow(self._form_label(tr("ui_scale_label", "界面缩放:")),
                      self._combo_row(scale_combo))

        theme_manager = get_theme_manager()
        color_combo = QComboBox()
        color_combo.setObjectName("color_mode_combo")
        for mode in theme_manager.get_available_color_modes():
            color_combo.addItem(tr(f"color_mode_{mode}", mode), mode)
        color_combo.setCurrentIndex(max(0, color_combo.findData(theme_manager.get_color_mode())))
        layout.addRow(self._form_label(tr("color_mode_label", "颜色模式:")),
                      self._combo_row(color_combo))

        style_combo = QComboBox()
        style_combo.setObjectName("visual_style_combo")
        for style in theme_manager.get_available_visual_styles():
            style_combo.addItem(tr(f"visual_style_{style}", style), style)
        style_combo.setCurrentIndex(max(0, style_combo.findData(theme_manager.get_visual_style())))
        layout.addRow(self._form_label(tr("visual_style_label", "视觉风格:")),
                      self._combo_row(style_combo))

        from ui.layout_themes import selectable_layout_themes
        layout_combo = QComboBox()
        layout_combo.setObjectName("layout_theme_combo")
        engine = getattr(self.window, 'layout_engine', None)
        try:
            current_layout = engine.current_theme if engine is not None \
                else self.window.config.load_layout_theme()
        except Exception:
            current_layout = 'classic'
        for spec in selectable_layout_themes():
            layout_combo.addItem(tr(spec.name_key, spec.name_default), spec.id)
        layout_combo.setCurrentIndex(max(0, layout_combo.findData(current_layout)))
        layout.addRow(self._form_label(tr("layout_theme_label", "布局主题:")),
                      self._combo_row(layout_combo))

        chrome_combo = QComboBox()
        chrome_combo.setObjectName("window_chrome_combo")
        chrome_combo.addItem(tr("chrome_mode_theme", "跟随主题"), "theme")
        chrome_combo.addItem(tr("chrome_mode_native", "始终原生窗口"), "native")
        force_native = bool(getattr(engine, '_force_native_chrome', False))
        chrome_combo.setCurrentIndex(1 if force_native else 0)
        layout.addRow(self._form_label(tr("chrome_mode_label", "窗口外壳:")),
                      self._combo_row(chrome_combo))

        hint = QLabel(tr(
            "appearance_hint",
            "界面缩放会等比放大文字、图标与间距；字体大小只调整文字，"
            "适合只想看清文字、不想减少可视内容的情况。修改后立即生效；"
            "颜色模式与视觉风格点「保存」后生效。"
        ))
        hint.setWordWrap(True)
        hint.setObjectName("settingsHint")
        hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addRow(hint)

        def _apply(*_args):
            self._apply_display_settings(tier_combo.currentData(), scale_combo.currentData())

        tier_combo.currentIndexChanged.connect(_apply)
        scale_combo.currentIndexChanged.connect(_apply)

        parent_layout.addWidget(group)
        parent_layout.addStretch()
        return tier_combo, scale_combo

    def _build_general_app_section(self, tr):
        """常规页的应用级设置：界面语言与日志等级。"""
        group = self._settings_card(tr("general_app_settings", "应用"))
        layout = self._settings_form(group)

        lang_combo = QComboBox()
        lang_combo.setObjectName("language_combo")
        lm = getattr(self.window, 'language_manager', None)
        languages = getattr(lm, 'available_languages', {}) if lm is not None else {}
        for code in ('zh', 'en'):
            if code in languages:
                lang_combo.addItem(languages[code].get('display_name', code), code)
        for code, info in (languages or {}).items():
            if code in ('zh', 'en'):
                continue
            lang_combo.addItem(info.get('display_name', code), code)
        current_lang = getattr(lm, 'current_language', 'zh') if lm is not None else 'zh'
        idx = lang_combo.findData(current_lang)
        if idx >= 0:
            lang_combo.setCurrentIndex(idx)
        layout.addRow(tr("language_label", "界面语言:"), lang_combo)

        log_combo = QComboBox()
        log_combo.setObjectName("log_level_combo")
        log_levels = [
            ('DEBUG', tr("log_level_debug", "调试")),
            ('INFO', tr("log_level_info", "信息")),
            ('WARNING', tr("log_level_warning", "警告")),
            ('ERROR', tr("log_level_error", "错误")),
        ]
        for name, label in log_levels:
            log_combo.addItem(label, name)
        raw_level = ''
        if self.window.config:
            raw_level = str(self.window.config.get_value('UI', 'log_level', 'INFO') or 'INFO')
        current_level = raw_level.upper()
        idx = log_combo.findData(current_level)
        if idx < 0:
            idx = log_combo.findData('INFO')
        log_combo.setCurrentIndex(max(0, idx))
        layout.addRow(tr("log_level_label", "日志等级:"), log_combo)

        hint = QLabel(tr(
            "general_app_hint",
            "日志等级只影响控制台输出（从命令行启动时可见）；"
            "日志文件 app.log 始终记录全部等级（含调试）。"
        ))
        hint.setWordWrap(True)
        hint.setObjectName("settingsHint")
        hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addRow(hint)

        return group

    def _build_close_behavior_section(self, tr):
        group = self._settings_card(tr("close_behavior_settings", "关闭行为"))
        layout = self._settings_form(group)

        close_combo = QComboBox()
        close_combo.setObjectName("close_behavior_combo")
        close_combo.addItem(tr("close_behavior_ask", "每次询问"), "ask")
        close_combo.addItem(tr("close_minimize_tray", "最小化到托盘"), "minimize_tray")
        close_combo.addItem(tr("close_exit", "直接退出"), "exit")

        config = self.window.config
        if config:
            saved = config.load_close_behavior()
            if saved == 'minimize_tray':
                close_combo.setCurrentIndex(1)
            elif saved == 'exit':
                close_combo.setCurrentIndex(2)
            else:
                close_combo.setCurrentIndex(0)

        layout.addRow(tr("close_action_label", "关闭窗口时:"), close_combo)
        return group

    def _build_screensaver_section(self, tr):
        """屏保分组：开关 + 等待时间（关闭开关时等待时间置灰）。"""
        # 这里只解析两个配置值。不再 import screensaver_controller，避免为了
        # 一个开关把手势/音频回环频谱整套依赖拉进设置窗口的打开路径。
        def _parse_enabled(value, default=True):
            if isinstance(value, bool):
                return value
            if value is None:
                return default
            text = str(value).strip().lower()
            if text in ('1', 'true', 'yes', 'on'):
                return True
            if text in ('0', 'false', 'no', 'off'):
                return False
            return default

        def _parse_minutes(value, default=5):
            try:
                minutes = int(float(str(value).strip()))
            except (TypeError, ValueError):
                return default
            return minutes if minutes in (1, 5, 10, 30, 60) else default

        group = self._settings_card(tr("screensaver_settings", "屏保"))
        layout = self._settings_form(group)

        enabled_check = QCheckBox(tr("screensaver_enabled", "启用屏保"))
        enabled_check.setObjectName("screensaver_enabled_check")

        idle_combo = QComboBox()
        idle_combo.setObjectName("screensaver_idle_combo")
        for minutes in (1, 5, 10, 30, 60):
            idle_combo.addItem(tr(f"screensaver_wait_{minutes}", f"{minutes} 分钟"), minutes)

        enabled, minutes = True, 5
        config = self.window.config
        if config:
            enabled = _parse_enabled(config.get_value('ScreenSaver', 'enabled', 'true'), True)
            minutes = _parse_minutes(config.get_value('ScreenSaver', 'idle_minutes', '5'), 5)

        enabled_check.setChecked(enabled)
        for i in range(idle_combo.count()):
            if idle_combo.itemData(i) == minutes:
                idle_combo.setCurrentIndex(i)
                break
        idle_combo.setEnabled(enabled)
        enabled_check.toggled.connect(idle_combo.setEnabled)

        layout.addRow(enabled_check)
        layout.addRow(tr("screensaver_wait_label", "等待时间:"), idle_combo)
        return group

    def _build_github_proxy_section(self, tr):
        """GitHub 加速代理：启用开关 + 代理地址列表。

        只影响 GitHub 域名的请求；用户自己的订阅源/EPG 源等非 GitHub 地址不受影响。
        """
        from utils import github_proxy

        group = self._settings_card(tr("github_proxy_settings", "GitHub 加速代理"))
        layout = self._settings_form(group)

        enabled_check = QCheckBox(tr("github_proxy_enabled", "启用 GitHub 加速代理"))
        enabled_check.setObjectName("github_proxy_enabled_check")

        proxy_combo = QComboBox()
        proxy_combo.setObjectName("github_proxy_combo")
        for proxy in github_proxy.PROXY_LIST:
            proxy_combo.addItem(proxy, proxy)

        settings = github_proxy.load_settings()
        enabled_check.setChecked(settings['enabled'])
        index = proxy_combo.findData(settings['proxy'])
        proxy_combo.setCurrentIndex(max(0, index))
        proxy_combo.setEnabled(settings['enabled'])
        enabled_check.toggled.connect(proxy_combo.setEnabled)

        layout.addRow(enabled_check)
        layout.addRow(QLabel(tr("github_proxy_label", "代理地址:")), proxy_combo)

        hint = QLabel(tr(
            "github_proxy_hint",
            "仅加速检查更新、在线更新、远程映射、订阅源与 EPG 的 GitHub 请求；"
            "其他地址不受影响。修改后立即生效。"
        ))
        hint.setWordWrap(True)
        hint.setObjectName("settingsHint")
        hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addRow(hint)

        return group

    def _build_connection_section(self, tr, playback_settings):
        """连接相关设置：TLS 校验与网络超时。

        配置键与原来保持一致（Playback.tls_verify / Playback.network_timeout_sec），
        仅界面位置从「播放设置」迁到「网络」，老配置无需迁移。
        """
        group = self._settings_card(tr("connection_settings", "连接"))
        layout = self._settings_form(group)

        tls_check = QCheckBox(tr("tls_verify_label", "TLS Verify"))
        tls_check.setObjectName("tls_check")
        tls_check.setChecked(playback_settings.get('tls_verify', False))
        layout.addRow(tls_check)

        timeout_combo = QComboBox()
        timeout_combo.setObjectName("network_timeout_combo")
        timeout_items = [
            (0, tr("auto_timeout", "Auto (10s)")),
            (5, "5s"), (10, "10s"), (15, "15s"), (20, "20s"),
            (30, "30s"), (45, "45s"), (60, "60s"), (90, "90s"), (120, "120s"),
        ]
        current_timeout = playback_settings.get('network_timeout_sec', 0)
        selected_idx = 0
        for i, (val, label) in enumerate(timeout_items):
            timeout_combo.addItem(label, val)
            if val == current_timeout:
                selected_idx = i
        timeout_combo.setCurrentIndex(selected_idx)
        layout.addRow(tr("network_timeout_colon", "Network Timeout:"), timeout_combo)

        # 分操作超时：0 = 跟随上面的 network_timeout（兼容旧配置）。
        # open 用于连接/首帧看门狗，probe 用于 demuxer 探测，read 用于中途读超时。
        split_items = [
            (0, tr("auto_follow_network", "Auto (follow above)")),
            (3, "3s"), (5, "5s"), (8, "8s"), (10, "10s"),
            (15, "15s"), (20, "20s"), (30, "30s"), (45, "45s"), (60, "60s"),
        ]

        def _add_split_timeout(key: str, widget_name: str,
                               label_key: str, label_default: str):
            combo = QComboBox()
            combo.setObjectName(widget_name)
            current = int(playback_settings.get(key, 0) or 0)
            selected = 0
            for i, (val, text) in enumerate(split_items):
                combo.addItem(text, val)
                if val == current:
                    selected = i
            combo.setCurrentIndex(selected)
            layout.addRow(tr(label_key, label_default), combo)

        _add_split_timeout('open_timeout_sec', 'open_timeout_combo',
                           'open_timeout_colon', 'Open / First Frame:')
        _add_split_timeout('probe_timeout_sec', 'probe_timeout_combo',
                           'probe_timeout_colon', 'Probe Timeout:')
        _add_split_timeout('read_timeout_sec', 'read_timeout_combo',
                           'read_timeout_colon', 'Read Timeout:')

        timeout_hint = QLabel(tr(
            "split_timeout_hint",
            "打开/首帧与中途读超时分开生效；探测超时用于限制 demuxer 分析耗时，"
            "播放器不支持的项由首帧看门狗与“位置长时间不前进”兜底。"
        ))
        timeout_hint.setWordWrap(True)
        timeout_hint.setObjectName("settingsHint")
        timeout_hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addRow(timeout_hint)

        scope_hint = QLabel(tr(
            "connection_scope_hint",
            "以上 TLS Verify 与超时用于播放器；订阅源 / M3U / EPG 下载用下面两项超时与"
            "「下载时校验 TLS 证书」。"
        ))
        scope_hint.setWordWrap(True)
        scope_hint.setObjectName("settingsHint")
        scope_hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addRow(scope_hint)

        # 下载侧参数：订阅源 / M3U 超时与「扫描整理 → 网络参数」共用
        # Network.timeout（两处显示同一个值）；EPG 单列 Network.epg_timeout，
        # 默认 120s，避免弱网下 EPG 跟着订阅源的短超时一起失败。
        download_timeout_items = [
            (5, "5s"), (10, "10s"), (15, "15s"), (20, "20s"),
            (30, "30s"), (45, "45s"), (60, "60s"), (90, "90s"), (120, "120s"),
        ]
        epg_timeout_items = [
            (30, "30s"), (60, "60s"), (90, "90s"), (120, "120s"),
            (180, "180s"), (300, "300s"),
        ]

        def _add_download_timeout(config_key, widget_name, label_key, label_default,
                                  default_value, items):
            combo = QComboBox()
            combo.setObjectName(widget_name)
            current = default_value
            if self.window.config:
                try:
                    current = int(
                        self.window.config.get_value(
                            'Network', config_key, str(default_value)) or default_value)
                except (TypeError, ValueError):
                    current = default_value
            selected = -1
            for i, (val, text) in enumerate(items):
                combo.addItem(text, val)
                if val == current:
                    selected = i
            if selected < 0:
                # 手改过配置里的非标准值也照实显示，不要静默换成近似档位
                combo.addItem(f"{current}s", current)
                selected = combo.count() - 1
            combo.setCurrentIndex(selected)
            layout.addRow(tr(label_key, label_default), combo)

        _add_download_timeout('timeout', 'download_timeout_combo',
                              'download_timeout_label', '订阅源 / M3U 下载超时:', 30,
                              download_timeout_items)
        _add_download_timeout('epg_timeout', 'epg_timeout_combo',
                              'epg_timeout_label', 'EPG 下载超时:', 120,
                              epg_timeout_items)

        download_tls_check = QCheckBox(tr(
            "download_tls_verify_label", "下载时校验 TLS 证书"))
        download_tls_check.setObjectName("download_ssl_verify_check")
        verify_enabled = True
        if self.window.config:
            verify_enabled = str(
                self.window.config.get_value('Network', 'ssl_verify', 'true')
            ).strip().lower() != 'false'
        download_tls_check.setChecked(verify_enabled)
        layout.addRow(download_tls_check)

        download_hint = QLabel(tr(
            "download_scope_hint",
            "订阅源 / M3U 下载超时与「扫描整理 → 网络参数」里的超时是同一个值；"
            "EPG 下载超时只作用于 EPG 下载。关闭「下载时校验 TLS 证书」只影响订阅源 / M3U / EPG "
            "下载（自签证书、企业代理抓包时需要），播放器的证书校验仍由上面的 TLS Verify 控制。"
            "保存后下一次下载即按新设置执行。"
        ))
        download_hint.setWordWrap(True)
        download_hint.setObjectName("settingsHint")
        download_hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addRow(download_hint)

        return group

    def _build_network_stream_section(self, tr, playback_settings):
        """流媒体请求参数：HTTP 代理 / Referer / 自定义请求头。

        原「网络增强」对话框的三项已完整并入本分组，配置键沿用
        Playback.http_proxy / http_referer / http_headers。
        """
        group = self._settings_card(tr("network_stream_settings", "流媒体请求"))
        layout = self._settings_form(group)

        proxy_edit = QLineEdit()
        proxy_edit.setObjectName("http_proxy_edit")
        proxy_edit.setPlaceholderText("http://127.0.0.1:8080")
        proxy_edit.setText(playback_settings.get('http_proxy', '') or '')
        layout.addRow(tr("network_enhance_proxy", "代理 URL"), proxy_edit)

        ua_edit = QLineEdit()
        ua_edit.setObjectName("user_agent_edit")
        ua_edit.setPlaceholderText("Mozilla/5.0 ...")
        ua_edit.setText(playback_settings.get('user_agent', '') or '')
        layout.addRow(tr("network_user_agent_label", "User-Agent"), ua_edit)

        referer_edit = QLineEdit()
        referer_edit.setObjectName("http_referer_edit")
        referer_edit.setPlaceholderText("https://example.com/")
        referer_edit.setText(playback_settings.get('http_referer', '') or '')
        layout.addRow(tr("network_enhance_referer", "Referer"), referer_edit)

        headers_edit = QPlainTextEdit()
        headers_edit.setObjectName("http_headers_edit")
        headers_edit.setPlaceholderText("Key: Value\nKey2: Value2")
        headers_edit.setFixedHeight(self._sx(64))
        headers_edit.setPlainText(playback_settings.get('http_headers', '') or '')
        layout.addRow(tr("network_enhance_group_headers", "HTTP 请求头"), headers_edit)

        hint = QLabel(tr(
            "network_stream_hint",
            "代理仅支持 http(s)。Referer 与自定义请求头用于播放器及订阅源/EPG 下载；"
            "User-Agent 仅用于播放器，下载 UA 在「扫描整理 → 网络参数」设置。"
            "修改在切换频道或重新打开后生效。"
        ))
        hint.setWordWrap(True)
        hint.setObjectName("settingsHint")
        hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addRow(hint)

        return group
