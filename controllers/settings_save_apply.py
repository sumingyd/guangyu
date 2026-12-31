"""设置页的读值、保存与应用：从控件提取值、写回配置、应用运行时参数。

包含“恢复默认”用的 _PLAYBACK_DEFAULT_WIDGETS 表。
"""

from urllib.parse import urlparse

from PySide6 import QtCore
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSlider,
    QSpinBox,
)

from core.log_manager import global_logger as logger
from ui.theme_manager import get_theme_manager

from controllers.settings_sections_sources import _LogoSourcesWidget

# 播放设置配置键 -> (控件类型, 控件名)。“恢复默认”按这张表统一遍历，
# 避免手工白名单漏掉 UA、缓存/探测覆盖等键；默认值本身只从
# core.config_manager.PLAYBACK_SETTINGS_DEFAULTS 读取。
_PLAYBACK_DEFAULT_WIDGETS = {
    'hwdec': ('combo', 'hwdec_combo'),
    'user_agent': ('line', 'user_agent_edit'),
    'tls_verify': ('check', 'tls_check'),
    'http_headers': ('plain', 'http_headers_edit'),
    'rtsp_transport': ('combo', 'rtsp_transport_combo'),
    'network_timeout_sec': ('combo', 'network_timeout_combo'),
    'open_timeout_sec': ('combo', 'open_timeout_combo'),
    'probe_timeout_sec': ('combo', 'probe_timeout_combo'),
    'read_timeout_sec': ('combo', 'read_timeout_combo'),
    'audio_passthrough': ('combo', 'audio_passthrough_combo'),
    'hdr_output_mode': ('combo', 'hdr_output_mode_combo'),
    'hlg_infer_mode': ('combo', 'hlg_infer_mode_combo'),
    'queue_mode': ('combo', 'queue_mode_combo'),
    'http_referer': ('line', 'http_referer_edit'),
    'http_proxy': ('line', 'http_proxy_edit'),
    'auto_skip_intro': ('check', 'auto_skip_intro_check'),
    'skip_intro_seconds': ('spin', 'skip_intro_seconds_spin'),
    'auto_skip_outro': ('check', 'auto_skip_outro_check'),
    'skip_outro_seconds': ('spin', 'skip_outro_seconds_spin'),
    'auto_resume_last_channel': ('check', 'auto_resume_on_start_check'),
    'auto_open_last_playlist': ('check', 'auto_open_last_playlist_check'),
    'packet_loss_skip_nonkey': ('check', 'packet_loss_skip_nonkey_check'),
    'vo': ('combo', 'vo_combo'),
    'video_sync': ('combo', 'video_sync_combo'),
    'framedrop': ('combo', 'framedrop_combo'),
    'cache_secs_override': ('line', 'cache_secs_override_edit'),
    'demuxer_readahead_secs_override': ('line', 'demuxer_readahead_secs_override_edit'),
    'demuxer_max_bytes_mib_override': ('line', 'demuxer_max_bytes_override_edit'),
    'probesize_override': ('line', 'probesize_override_edit'),
    'analyzeduration_override': ('line', 'analyzeduration_override_edit'),
    'deinterlace': ('combo', 'deinterlace_combo'),
}


class SettingsSaveApplyMixin:
    """设置页读值/保存/应用，由 SettingsFileOperations 继承。"""

    def _reset_settings_defaults(self, dialog):
        """把当前设置页的控件恢复为默认值（仍需要点「保存」才落盘）。"""
        # 设置页按需构建；恢复默认要覆盖所有页，先把未构建的页补齐。
        ensure_all = getattr(dialog, '_ensure_all_tabs', None)
        if callable(ensure_all):
            ensure_all()
        from core.config_manager import PLAYBACK_SETTINGS_DEFAULTS

        def pick(name, value):
            combo = dialog.findChild(QComboBox, name)
            if combo is not None:
                idx = combo.findData(value)
                if idx >= 0:
                    combo.setCurrentIndex(idx)

        pick('font_size_tier_combo', 'standard')
        pick('ui_scale_combo', 100)
        # 播放相关项统一按配置键遍历默认值表；新增默认值时不需要再改这里
        for key, (kind, widget_name) in _PLAYBACK_DEFAULT_WIDGETS.items():
            SettingsSaveApplyMixin._reset_playback_widget(
                dialog, kind, widget_name, PLAYBACK_SETTINGS_DEFAULTS.get(key))
        # HLG 峰值 0 表示“自动”，不是固定档位
        pick('hlg_peak_mode_combo',
             'auto' if not PLAYBACK_SETTINGS_DEFAULTS.get('hlg_target_peak') else 'manual')
        hlg_spin = dialog.findChild(QSpinBox, "hlg_peak_spin")
        if hlg_spin is not None:
            hlg_spin.setValue(700)
        pick('close_behavior_combo', 'ask')
        pick('screensaver_idle_combo', 5)
        pick('github_proxy_combo', 'gh-proxy.com')
        pick('server_host_combo', '127.0.0.1')

        spin = dialog.findChild(QSpinBox, "server_port_spin")
        if spin is not None:
            spin.setValue(8080)

        check = dialog.findChild(QCheckBox, "server_auto_start_check")
        if check is not None:
            check.setChecked(False)
        check = dialog.findChild(QCheckBox, "screensaver_enabled_check")
        if check is not None:
            check.setChecked(True)
        check = dialog.findChild(QCheckBox, "github_proxy_enabled_check")
        if check is not None:
            check.setChecked(True)

        # 常规：语言与日志等级
        pick('language_combo', 'zh')
        pick('log_level_combo', 'INFO')
        # 外观：颜色模式与视觉风格
        pick('color_mode_combo', 'dark')
        pick('visual_style_combo', 'flat')
        pick('layout_theme_combo', 'classic')
        # 台标来源：恢复默认顺序并全部勾选，规则模板清空
        rows_widget = dialog.findChild(_LogoSourcesWidget, "logo_source_rows")
        if rows_widget is not None:
            rows_widget.reset()
        logo_rule = dialog.findChild(QLineEdit, "logo_rule_template_edit")
        if logo_rule is not None:
            logo_rule.clear()
        # 播放行为中不在默认值表里的视觉/字幕项
        for check_name in ('video_eq_reset_check', 'sub_bold_check', 'sub_italic_check'):
            check = dialog.findChild(QCheckBox, check_name)
            if check is not None:
                check.setChecked(False)
        check = dialog.findChild(QCheckBox, "sub_visibility_check")
        if check is not None:
            check.setChecked(True)

        # 播放页：视频/音频/字幕参数
        for key in ('brightness', 'contrast', 'saturation', 'hue', 'gamma'):
            slider = dialog.findChild(QSlider, f"video_eq_{key}_slider")
            if slider is not None:
                slider.setValue(0)
        slider = dialog.findChild(QSlider, "video_eq_sharpness_slider")
        if slider is not None:
            slider.setValue(0)
        pick('video_eq_rotate_combo', 0)
        pick('video_eq_flip_combo', '')
        slider = dialog.findChild(QSlider, "audio_eq_delay_slider")
        if slider is not None:
            slider.setValue(0)
        slider = dialog.findChild(QSlider, "audio_eq_pitch_slider")
        if slider is not None:
            slider.setValue(100)
        pick('audio_eq_channels_combo', 'auto')
        for i in range(10):
            slider = dialog.findChild(QSlider, f"audio_eq_band_{i}_slider")
            if slider is not None:
                slider.setValue(0)

        from core.stores.video_eq_store import VideoEqStore

        sub_defaults = VideoEqStore.SUBTITLE_STYLE_DEFAULTS
        spin = dialog.findChild(QSpinBox, "sub_font_size_spin")
        if spin is not None:
            spin.setValue(int(sub_defaults.get('font_size', 55)))
        spin = dialog.findChild(QSpinBox, "sub_border_size_spin")
        if spin is not None:
            spin.setValue(int(sub_defaults.get('border_size', 3)))
        spin = dialog.findChild(QSpinBox, "sub_shadow_offset_spin")
        if spin is not None:
            spin.setValue(int(sub_defaults.get('shadow_offset', 1)))
        spin = dialog.findChild(QSpinBox, "sub_delay_spin")
        if spin is not None:
            spin.setValue(int(round(float(sub_defaults.get('sub_delay', 0.0)) * 1000)))
        spin = dialog.findChild(QSpinBox, "sub_scale_spin")
        if spin is not None:
            spin.setValue(int(round(float(sub_defaults.get('sub_scale', 1.0)) * 100)))
        slider = dialog.findChild(QSlider, "sub_pos_slider")
        if slider is not None:
            slider.setValue(int(sub_defaults.get('sub_pos', 100)))

    @staticmethod
    def _reset_playback_widget(dialog, kind, widget_name, value):
        """按控件类型把单个播放设置控件恢复为默认值。"""
        if kind == 'combo':
            combo = dialog.findChild(QComboBox, widget_name)
            if combo is not None:
                idx = combo.findData(value)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
            return
        if kind == 'check':
            check = dialog.findChild(QCheckBox, widget_name)
            if check is not None:
                check.setChecked(bool(value))
            return
        if kind == 'spin':
            spin = dialog.findChild(QSpinBox, widget_name)
            if spin is not None:
                try:
                    spin.setValue(int(round(float(value or 0))))
                except (TypeError, ValueError):
                    spin.setValue(0)
            return
        if kind == 'line':
            edit = dialog.findChild(QLineEdit, widget_name)
            if edit is not None:
                text = '' if value in (None, '', 0, 0.0, False) else str(value)
                edit.setText(text)
            return
        if kind == 'plain':
            edit = dialog.findChild(QPlainTextEdit, widget_name)
            if edit is not None:
                edit.setPlainText('' if value in (None, '') else str(value))

    def _save_logo_settings(self, dialog) -> bool:
        """保存台标来源顺序与规则模板；校验失败返回 False 并保持对话框。"""
        rows_widget = dialog.findChild(_LogoSourcesWidget, "logo_source_rows")
        rule_edit = dialog.findChild(QLineEdit, "logo_rule_template_edit")
        if not isinstance(rows_widget, _LogoSourcesWidget):
            return True
        from services.logo_resolver import get_logo_resolver
        if not isinstance(rule_edit, QLineEdit):
            rule_edit = None

        order = rows_widget.ordered_keys()
        if not order:
            QMessageBox.warning(
                dialog,
                self._tr("logo_source_settings", "台标来源"),
                self._tr("logo_source_need_one", "请至少勾选一个台标来源。"),
            )
            return False

        template = rule_edit.text().strip() if rule_edit is not None else ''
        if 'rule' in order:
            if '[name]' not in template:
                QMessageBox.warning(
                    dialog,
                    self._tr("logo_source_settings", "台标来源"),
                    self._tr(
                        "logo_rule_need_name",
                        "规则地址需要包含 [name] 占位符，例如 https://example.com/[name].png。",
                    ),
                )
                if rule_edit is not None:
                    rule_edit.setFocus()
                return False
            if not template.lower().startswith(('http://', 'https://')):
                QMessageBox.warning(
                    dialog,
                    self._tr("logo_source_settings", "台标来源"),
                    self._tr("logo_rule_invalid", "规则地址只支持 http:// 或 https://。"),
                )
                if rule_edit is not None:
                    rule_edit.setFocus()
                return False

        resolver = get_logo_resolver()
        before = resolver.get_settings()
        resolver.save_settings(order, template)
        after = resolver.get_settings()
        dialog._logo_settings_changed = (before != after)
        return True

    def _apply_logo_settings_change(self, dialog):
        """来源顺序变化后按新规则重算可见台标；规则模板变化同理。"""
        if getattr(dialog, '_logo_settings_changed', False) is not True:
            return
        pairs = (
            (getattr(self.window, 'sub_channel_list', None),
             getattr(self.window, '_sub_channels', None)),
            (getattr(self.window, 'local_channel_list', None),
             getattr(self.window, '_local_channels', None)),
        )
        try:
            for list_widget, _channels in pairs:
                if list_widget is not None:
                    self.window.channel_ctrl.reset_visible_logo_pixmaps(list_widget)
            self.window.populate_channel_list('auto')
            for list_widget, channels in pairs:
                if list_widget is not None and channels:
                    self.window._load_visible_icons(list_widget, channels)
        except Exception as e:
            logger.debug(f"刷新频道列表以应用台标来源失败: {e}")
        try:
            self.window.channel_ctrl.update_channel_info_on_selection()
            favorites = getattr(self.window, 'favorites_ctrl', None)
            if favorites is not None and hasattr(favorites, 'populate_favorites_tab'):
                favorites.populate_favorites_tab()
        except Exception as e:
            logger.debug(f"应用台标来源后刷新界面失败: {e}")

    @staticmethod
    def _invalid_proxy_text(text: str) -> str:
        """返回不合法的代理地址原文；合法或留空时返回空串。"""
        if not isinstance(text, str):
            return ''
        text = text.strip()
        if not text:
            return ''
        parsed = urlparse(text)
        if parsed.scheme.lower() not in ('http', 'https') or not parsed.netloc:
            return text
        return ''

    def _extract_sources_from_ui(self, source_type, fallback=None):
        widget = getattr(self.window, f'{source_type}_list_widget', None)
        if not widget:
            return list(fallback or [])
        sources = []
        for i in range(widget.count()):
            item = widget.item(i)
            source_data = item.data(QtCore.Qt.ItemDataRole.UserRole)
            if source_data:
                if source_type == 'playlist':
                    source_data['enabled'] = item.checkState() == QtCore.Qt.CheckState.Checked
                sources.append(source_data)
        return sources

    def _extract_playback_settings(self, dialog):
        settings = {}
        combo = dialog.findChild(QComboBox, "rtsp_transport_combo")
        if combo:
            settings['rtsp_transport'] = combo.currentData() or combo.currentText().lower()
        combo = dialog.findChild(QComboBox, "hwdec_combo")
        if combo:
            settings['hwdec'] = combo.currentData() if combo.currentData() else 'auto-copy'
        check = dialog.findChild(QCheckBox, "tls_check")
        if check:
            settings['tls_verify'] = check.isChecked()
        combo = dialog.findChild(QComboBox, "network_timeout_combo")
        if combo:
            settings['network_timeout_sec'] = combo.currentData() if combo.currentData() is not None else 0
        for key, widget_name in (
            ('open_timeout_sec', 'open_timeout_combo'),
            ('probe_timeout_sec', 'probe_timeout_combo'),
            ('read_timeout_sec', 'read_timeout_combo'),
        ):
            combo = dialog.findChild(QComboBox, widget_name)
            if combo:
                settings[key] = combo.currentData() if combo.currentData() is not None else 0
        combo = dialog.findChild(QComboBox, "audio_passthrough_combo")
        if combo:
            settings['audio_passthrough'] = combo.currentData() if combo.currentData() is not None else 'never'
        combo = dialog.findChild(QComboBox, "hdr_output_mode_combo")
        if combo:
            settings['hdr_output_mode'] = combo.currentData() if combo.currentData() is not None else 'disable'
        combo = dialog.findChild(QComboBox, "hlg_infer_mode_combo")
        if combo is not None:
            settings['hlg_infer_mode'] = combo.currentData() or 'auto'
        combo = dialog.findChild(QComboBox, "hlg_peak_mode_combo")
        spin = dialog.findChild(QSpinBox, "hlg_peak_spin")
        if combo is not None:
            use_manual = (combo.currentData() == 'manual'
                          and spin is not None and spin.value() > 0)
            settings['hlg_target_peak'] = int(spin.value()) if use_manual else 0

        # 高级参数（vo / video-sync / framedrop / 缓存 override）
        combo = dialog.findChild(QComboBox, "vo_combo")
        if combo:
            settings['vo'] = combo.currentData() if combo.currentData() else 'auto'
        combo = dialog.findChild(QComboBox, "video_sync_combo")
        if combo:
            settings['video_sync'] = combo.currentData() if combo.currentData() else 'audio'
        combo = dialog.findChild(QComboBox, "framedrop_combo")
        if combo:
            settings['framedrop'] = combo.currentData() if combo.currentData() else 'vo'
        combo = dialog.findChild(QComboBox, "deinterlace_combo")
        if combo:
            settings['deinterlace'] = combo.currentData() if combo.currentData() else 'no'

        # 网络页「流媒体请求」
        edit = dialog.findChild(QLineEdit, "http_proxy_edit")
        if edit is not None:
            settings['http_proxy'] = edit.text().strip()
        edit = dialog.findChild(QLineEdit, "http_referer_edit")
        if edit is not None:
            settings['http_referer'] = edit.text().strip()
        edit = dialog.findChild(QPlainTextEdit, "http_headers_edit")
        if edit is not None:
            settings['http_headers'] = edit.toPlainText().strip()
        edit = dialog.findChild(QLineEdit, "user_agent_edit")
        if edit is not None:
            settings['user_agent'] = edit.text().strip()

        # 播放页「播放行为」
        combo = dialog.findChild(QComboBox, "queue_mode_combo")
        if combo is not None:
            settings['queue_mode'] = combo.currentData() or 'none'
        check = dialog.findChild(QCheckBox, "auto_skip_intro_check")
        if check is not None:
            settings['auto_skip_intro'] = check.isChecked()
        spin = dialog.findChild(QSpinBox, "skip_intro_seconds_spin")
        if spin is not None:
            settings['skip_intro_seconds'] = float(spin.value())
        check = dialog.findChild(QCheckBox, "auto_skip_outro_check")
        if check is not None:
            settings['auto_skip_outro'] = check.isChecked()
        spin = dialog.findChild(QSpinBox, "skip_outro_seconds_spin")
        if spin is not None:
            settings['skip_outro_seconds'] = float(spin.value())
        check = dialog.findChild(QCheckBox, "auto_resume_on_start_check")
        if check is not None:
            settings['auto_resume_last_channel'] = check.isChecked()
        check = dialog.findChild(QCheckBox, "auto_open_last_playlist_check")
        if check is not None:
            settings['auto_open_last_playlist'] = check.isChecked()
        check = dialog.findChild(QCheckBox, "packet_loss_skip_nonkey_check")
        if check is not None:
            settings['packet_loss_skip_nonkey'] = check.isChecked()

        def _parse_positive_int(edit_name):
            edit = dialog.findChild(QLineEdit, edit_name)
            if not edit:
                return 0
            text = edit.text().strip()
            if not text:
                return 0
            try:
                v = int(float(text))
                return v if v > 0 else 0
            except (TypeError, ValueError):
                return 0

        # 播放设置页可能尚未构建；未构建时不要把这些覆盖值清成 0。
        if dialog.findChild(QLineEdit, "cache_secs_override_edit") is not None:
            settings['cache_secs_override'] = _parse_positive_int("cache_secs_override_edit")
            settings['demuxer_max_bytes_mib_override'] = _parse_positive_int("demuxer_max_bytes_override_edit")
            settings['demuxer_readahead_secs_override'] = _parse_positive_int("demuxer_readahead_secs_override_edit")
            settings['probesize_override'] = _parse_positive_int("probesize_override_edit")
            analyzeduration_edit = dialog.findChild(QLineEdit, "analyzeduration_override_edit")
            if analyzeduration_edit:
                text = analyzeduration_edit.text().strip()
                try:
                    settings['analyzeduration_override'] = float(text) if text else 0
                except (TypeError, ValueError):
                    settings['analyzeduration_override'] = 0
            else:
                settings['analyzeduration_override'] = 0
        return settings

    def _save_intervals(self, dialog):
        for prefix, section in [('playlist', 'PlaylistSources'), ('epg', 'EPGSources')]:
            combo = dialog.findChild(QComboBox, f"{prefix}_interval_combo")
            if combo and self.window.config:
                self.window.config.set_value(section, 'update_interval', combo.currentText())

    def _save_close_behavior(self, dialog):
        combo = dialog.findChild(QComboBox, "close_behavior_combo")
        if combo and self.window.config:
            action = combo.currentData()
            if action == 'ask':
                self.window.config.clear_close_behavior()
            else:
                self.window.config.save_close_behavior(action)

    def _save_screensaver_settings(self, dialog):
        """写入屏保开关与等待时间，并触发热更新。

        「通用」页是按需构建的：用户只在别的分类里改设置时，这里拿不到控件，
        此时必须跳过而不是写默认值——否则关掉屏保的用户只要保存一次别的
        设置，屏保就会被打回「开启 / 5 分钟」。
        """
        config = self.window.config
        if not config:
            return
        check = dialog.findChild(QCheckBox, "screensaver_enabled_check")
        combo = dialog.findChild(QComboBox, "screensaver_idle_combo")
        if check is None and combo is None:
            return
        changed = False
        if check is not None:
            config.set_value(
                'ScreenSaver', 'enabled', 'true' if check.isChecked() else 'false')
            changed = True
        if combo is not None and combo.currentData() is not None:
            config.set_value('ScreenSaver', 'idle_minutes', str(int(combo.currentData())))
            changed = True
        if not changed:
            return
        config.save_config()
        ctrl = getattr(self.window, 'screensaver_controller', None)
        if ctrl is not None:
            try:
                ctrl.reload_config()
            except Exception as e:
                logger.debug(f"屏保配置热更新失败: {e}")

    def _save_recording_settings(self, dialog):
        """保存「播放 → 录制」设置并热更新录制服务。

        录制页未构建时控件不存在，此时一项都不写，保留已存配置，
        避免只在别的分类改了设置就把录制参数打回默认值。
        """
        config = getattr(self.window, 'config', None)
        if config is None:
            return
        from services.recording_service import load_recording_settings, save_recording_settings
        edit = dialog.findChild(QLineEdit, "recording_dir_edit")
        # 用 isinstance 而不是 is None：测试替身/Mock 也会被 findChild 返回，
        # 直接取 .value() 会拿到 Mock 并让整个保存流程中断
        if not isinstance(edit, QLineEdit):
            return
        current = load_recording_settings(config)
        settings = dict(current)
        settings['dir'] = edit.text().strip()

        def _spin_value(name: str, fallback: int) -> int:
            spin = dialog.findChild(QSpinBox, name)
            return spin.value() if isinstance(spin, QSpinBox) else fallback

        settings['pre_roll_sec'] = _spin_value(
            'recording_pre_roll_spin', int(current.get('pre_roll_sec', 30)))
        settings['post_roll_sec'] = _spin_value(
            'recording_post_roll_spin', int(current.get('post_roll_sec', 120)))
        settings['max_concurrency'] = max(1, _spin_value(
            'recording_concurrency_spin', int(current.get('max_concurrency', 1))))
        settings['max_disk_mb'] = max(0, _spin_value(
            'recording_max_disk_spin', int(current.get('max_disk_mb', 0))))
        keep = dialog.findChild(QCheckBox, "recording_keep_tray_check")
        if isinstance(keep, QCheckBox):
            settings['keep_in_tray'] = keep.isChecked()
        save_recording_settings(config, settings)
        ctrl = getattr(self.window, 'recording_ctrl', None)
        service = getattr(ctrl, 'service', None)
        if service is not None:
            try:
                service.update_settings(settings)
            except Exception as e:
                logger.debug(f"热更新录制设置失败: {e}")

    def _save_download_network_settings(self, dialog):
        """写入订阅源 / M3U / EPG 的下载超时与下载证书校验。

        这三项都在「网络 → 连接」分组：下载超时与扫描整理共用 Network.timeout，
        EPG 用 Network.epg_timeout，证书校验用 Network.ssl_verify。下载请求在
        每次发起时读配置，因此保存后下一次下载立即生效。控件不存在（网络页
        未构建）时一项都不写，保留已存配置。
        """
        config = self.window.config
        if not config:
            return
        pairs = (
            ('download_timeout_combo', 'Network', 'timeout'),
            ('epg_timeout_combo', 'Network', 'epg_timeout'),
        )
        changed = False
        for widget_name, section, key in pairs:
            combo = dialog.findChild(QComboBox, widget_name)
            if combo is None or combo.currentData() is None:
                continue
            config.set_value(section, key, str(int(combo.currentData())))
            changed = True
        check = dialog.findChild(QCheckBox, "download_ssl_verify_check")
        if check is not None:
            config.set_value('Network', 'ssl_verify', 'true' if check.isChecked() else 'false')
            changed = True
        if changed:
            config.save_config()

    def _save_github_proxy_settings(self, dialog):
        """写入 GitHub 加速代理开关与代理地址，立即生效（下次请求即按新配置改写）。"""
        check = dialog.findChild(QCheckBox, "github_proxy_enabled_check")
        combo = dialog.findChild(QComboBox, "github_proxy_combo")
        if check is None and combo is None:
            return
        from utils import github_proxy
        current = github_proxy.load_settings()
        enabled = check.isChecked() if check is not None else current['enabled']
        proxy = combo.currentData() if combo is not None and combo.currentData() else current['proxy']
        github_proxy.save_settings(enabled, proxy)

    def _save_server_settings(self, dialog):
        """写入 HTTP 服务设置（原独立对话框的保存逻辑，行为不变）。

        服务只在启动时读取端口/监听地址：运行中改这两项若只落盘，用户会以为
        已经生效。这里在检测到变化时按新地址重启一次服务，并把实际端口回报
        到状态栏。
        """
        check = dialog.findChild(QCheckBox, "server_auto_start_check")
        spin = dialog.findChild(QSpinBox, "server_port_spin")
        combo = dialog.findChild(QComboBox, "server_host_combo")
        if check is None or spin is None or combo is None:
            return
        auto_start = check.isChecked()
        port = spin.value()
        host = combo.currentData() or '127.0.0.1'
        previous = self.window.config.load_server_settings() if self.window.config else {}
        self.window.config.save_server_settings(
            enabled=auto_start,
            port=port,
            host=host,
            auto_start=auto_start
        )
        self._restart_server_if_endpoint_changed(previous, port, host)

    def _restart_server_if_endpoint_changed(self, previous, port, host):
        """服务运行中且端口/监听地址变化时，按新地址重启服务并回报结果。"""
        if not isinstance(previous, dict):
            return
        if previous.get('port') == port and previous.get('host') == host:
            return
        try:
            from server.app import get_server, set_main_window, start_server, stop_server
        except Exception as e:  # noqa: BLE001
            logger.debug(f"服务模块不可用，跳过端口热重启: {e}")
            return
        if not get_server().is_running():
            # 未运行：下次启动服务时自然按新配置绑定，无需提示
            return
        set_main_window(self.window)
        stop_server()
        server = start_server(host=host, port=port)
        started = server is not None and server.wait_started(2.0)
        if started:
            actual_port = server.port
            msg = self._tr(
                "server_restarted_new_endpoint",
                "服务已按新地址重启: http://localhost:{port}"
            ).format(port=actual_port)
            if actual_port != port:
                msg += "  " + self._tr(
                    "server_port_shifted", "端口 {requested} 已被占用，已改用 {port}"
                ).format(requested=port, port=actual_port)
            logger.info(f"服务已按新地址重启: http://{host}:{actual_port}")
        else:
            err = getattr(server, 'start_error', '') if server is not None else ''
            msg = self._tr(
                "server_restart_failed",
                "服务已停止，但新端口启动失败{reason}；请到「网络 → 服务设置」手动启动。"
            ).format(reason=f"（{err}）" if err else "")
            logger.error(f"按新端口重启服务失败: {err or '端口未绑定成功'}")
        try:
            self.window.status_bar_show_message(msg, 8000)
        except Exception as e:  # noqa: BLE001
            logger.debug(f"提示服务重启结果失败: {e}")

    def _save_sync_settings(self, dialog):
        """写入局域网同步设置并立即生效（开启/关闭监听、端口变更重启）。"""
        check = dialog.findChild(QCheckBox, "sync_enable_check")
        name_edit = dialog.findChild(QLineEdit, "sync_device_name_edit")
        port_spin = dialog.findChild(QSpinBox, "sync_port_spin")
        if check is None:
            return
        self.window.config.save_sync_settings(
            enabled=check.isChecked(),
            device_name=(name_edit.text().strip() if name_edit is not None else ""),
            port=(port_spin.value() if port_spin is not None else 8787),
        )
        try:
            from services.sync_service import apply_sync_settings
            apply_sync_settings(self.window.config)
        except Exception as e:
            logger.warning(f"应用局域网同步设置失败: {e}")

    def _save_general_app_settings(self, dialog):
        """写入常规页的语言与日志等级。"""
        import logging

        combo = dialog.findChild(QComboBox, "language_combo")
        lm = getattr(self.window, 'language_manager', None)
        if combo is not None and lm is not None:
            lang = combo.currentData()
            if lang and lang != getattr(lm, 'current_language', None):
                self.set_language(lang)

        combo = dialog.findChild(QComboBox, "log_level_combo")
        if combo is not None and self.window.config:
            name = combo.currentData() or 'INFO'
            levels = {
                'DEBUG': logging.DEBUG,
                'INFO': logging.INFO,
                'WARNING': logging.WARNING,
                'ERROR': logging.ERROR,
            }
            level = levels.get(name, logging.INFO)
            logger.set_level(level)
            self.window.config.set_value('UI', 'log_level', name)
            self.window.config.save_config()

    def _save_theme_choices(self, dialog):
        """写入外观页的颜色模式与视觉风格。"""
        theme_manager = get_theme_manager()
        combo = dialog.findChild(QComboBox, "color_mode_combo")
        if combo is not None and combo.currentData():
            mode = combo.currentData()
            if mode != theme_manager.get_color_mode():
                self.set_color_mode(mode)
        combo = dialog.findChild(QComboBox, "visual_style_combo")
        if combo is not None and combo.currentData():
            style = combo.currentData()
            if style != theme_manager.get_visual_style():
                self.set_visual_style(style)
        combo = dialog.findChild(QComboBox, "layout_theme_combo")
        if combo is not None and combo.currentData():
            layout_id = combo.currentData()
            engine = getattr(self.window, 'layout_engine', None)
            if engine is not None and layout_id != engine.current_theme:
                self.set_layout_theme(layout_id)
        combo = dialog.findChild(QComboBox, "window_chrome_combo")
        if combo is not None and combo.currentData():
            engine = getattr(self.window, 'layout_engine', None)
            want_native = combo.currentData() == "native"
            if engine is not None and want_native != bool(getattr(engine, '_force_native_chrome', False)):
                self.set_native_chrome(want_native)

    def _save_detailed_media_settings(self, dialog):
        """保存播放页的视频/音频/字幕参数。

        独立对话框可能持有旧 UI，保存后清掉缓存实例，下次打开会重新读取配置。
        """
        config = self.window.config
        if not config:
            return
        pc = self.window.player_controller

        def _slider(name):
            widget = dialog.findChild(QSlider, name)
            return widget.value() if widget is not None else None

        def _combo(name, cast=None):
            widget = dialog.findChild(QComboBox, name)
            if widget is None:
                return None
            value = widget.currentData()
            return cast(value) if cast is not None and value is not None else value

        def _spin_int(name):
            widget = dialog.findChild(QSpinBox, name)
            return widget.value() if widget is not None else None

        values = {
            key: _slider(f"video_eq_{key}_slider")
            for key in ('brightness', 'contrast', 'saturation', 'hue', 'gamma')
        }
        sharp_value = _slider("video_eq_sharpness_slider")
        rotate_value = _combo("video_eq_rotate_combo")
        flip_value = _combo("video_eq_flip_combo")
        reset_value = dialog.findChild(QCheckBox, "video_eq_reset_check")
        if any(v is not None for v in values.values()) or sharp_value is not None:
            video_cfg = config.load_video_eq()
            for key, value in values.items():
                if value is not None:
                    video_cfg[key] = int(value)
            if sharp_value is not None:
                video_cfg['sharpness'] = round(sharp_value / 100.0, 3)
            if rotate_value is not None:
                video_cfg['video_rotate'] = int(rotate_value)
            if flip_value is not None:
                video_cfg['video_flip'] = flip_value or ''
            if reset_value is not None:
                video_cfg['reset_on_new_file'] = reset_value.isChecked()
            config.save_video_eq(video_cfg)
            if pc is not None:
                try:
                    if hasattr(pc, 'apply_video_eq'):
                        pc.apply_video_eq(video_cfg)
                    if hasattr(pc, 'set_video_rotate'):
                        pc.set_video_rotate(int(video_cfg.get('video_rotate', 0) or 0))
                    if hasattr(pc, 'set_video_flip'):
                        pc.set_video_flip(video_cfg.get('video_flip', '') or '')
                except Exception as e:
                    logger.debug(f"应用视频调整失败: {e}")
            self.window._video_eq_dialog = None

        delay_value = _slider("audio_eq_delay_slider")
        pitch_value = _slider("audio_eq_pitch_slider")
        channels_value = _combo("audio_eq_channels_combo")
        band_values = [_slider(f"audio_eq_band_{i}_slider") for i in range(10)]
        if delay_value is not None or pitch_value is not None or channels_value is not None:
            audio_cfg = config.load_audio_eq()
            if delay_value is not None:
                audio_cfg['audio_delay'] = round(delay_value / 100.0, 3)
            if pitch_value is not None:
                audio_cfg['audio_pitch'] = round(pitch_value / 100.0, 3)
            if channels_value is not None:
                audio_cfg['audio_channels'] = channels_value or 'auto'
            if all(v is not None for v in band_values):
                audio_cfg['eq'] = [float(v) for v in band_values]
            config.save_audio_eq(audio_cfg)
            if pc is not None:
                try:
                    if hasattr(pc, 'apply_audio_eq'):
                        pc.apply_audio_eq(audio_cfg)
                except Exception as e:
                    logger.debug(f"应用音频调整失败: {e}")
            self.window._audio_eq_dialog = None

        font_size = _spin_int("sub_font_size_spin")
        border_size = _spin_int("sub_border_size_spin")
        shadow_offset = _spin_int("sub_shadow_offset_spin")
        sub_delay_ms = _spin_int("sub_delay_spin")
        sub_scale_percent = _spin_int("sub_scale_spin")
        sub_pos = _slider("sub_pos_slider")
        if any(v is not None for v in (font_size, border_size, shadow_offset,
                                       sub_delay_ms, sub_scale_percent, sub_pos)):
            sub_cfg = config.load_subtitle_style()
            if font_size is not None:
                sub_cfg['font_size'] = int(font_size)
            if border_size is not None:
                sub_cfg['border_size'] = int(border_size)
            if shadow_offset is not None:
                sub_cfg['shadow_offset'] = int(shadow_offset)
            bold = dialog.findChild(QCheckBox, "sub_bold_check")
            if bold is not None:
                sub_cfg['bold'] = bold.isChecked()
            italic = dialog.findChild(QCheckBox, "sub_italic_check")
            if italic is not None:
                sub_cfg['italic'] = italic.isChecked()
            if sub_delay_ms is not None:
                sub_cfg['sub_delay'] = round(sub_delay_ms / 1000.0, 3)
            if sub_scale_percent is not None:
                sub_cfg['sub_scale'] = round(sub_scale_percent / 100.0, 3)
            if sub_pos is not None:
                sub_cfg['sub_pos'] = int(sub_pos)
            visible = dialog.findChild(QCheckBox, "sub_visibility_check")
            if visible is not None:
                sub_cfg['sub_visibility'] = visible.isChecked()
            config.save_subtitle_style(sub_cfg)
            if pc is not None:
                try:
                    if hasattr(pc, 'apply_sub_style'):
                        pc.apply_sub_style(sub_cfg)
                    for setter, key in (
                        ('set_sub_delay', 'sub_delay'),
                        ('set_sub_scale', 'sub_scale'),
                        ('set_sub_pos', 'sub_pos'),
                        ('set_sub_visibility', 'sub_visibility'),
                    ):
                        if hasattr(pc, setter):
                            getattr(pc, setter)(sub_cfg.get(key))
                except Exception as e:
                    logger.debug(f"应用字幕样式失败: {e}")
            self.window._subtitle_style_dialog = None

    def _apply_playback_settings(self, new_playback):
        if not new_playback or not self.window.config:
            return
        old_playback = self.window.config.load_playback_settings()
        # 只覆盖本次界面涉及的键，保留用户通过独立对话框改过的未暴露键
        merged = dict(old_playback)
        merged.update(new_playback)
        self.window.config.save_playback_settings(merged)

        if 'queue_mode' in new_playback:
            qc = getattr(self.window, 'file_queue_ctrl', None)
            if qc is not None and new_playback['queue_mode'] != qc.queue_mode:
                try:
                    qc.set_queue_mode(new_playback['queue_mode'])
                except Exception as e:
                    logger.debug(f"同步循环模式失败: {e}")

        changed = any(old_playback.get(k) != v for k, v in new_playback.items())
        if changed and self.window.player_controller:
            try:
                pc = self.window.player_controller
                if pc and hasattr(pc, '_playback_settings'):
                    old_hdr = pc._playback_settings.get('hdr_output_mode', 'disable')
                    new_hdr = new_playback.get('hdr_output_mode', 'disable')
                    pc._playback_settings.update(new_playback)

                    # HDR 变化需要重新初始化 mpv（会中断当前播放并恢复）
                    if old_hdr != new_hdr and hasattr(pc, 'reinit_for_hdr_change'):
                        pc.reinit_for_hdr_change(new_hdr)
                        # HDR 重建完成后继续应用同一次保存中的其余运行时参数，
                        # 不能提前返回导致后者被静默跳过

                    # HLG 峰值变化：即时下发给正在播放的 HLG，不用重新加载
                    if ('hlg_target_peak' in new_playback
                            and old_playback.get('hlg_target_peak')
                            != new_playback.get('hlg_target_peak')
                            and hasattr(pc, '_hdr')):
                        try:
                            pc._hdr.refresh_hlg_target_peak()
                        except Exception as e:
                            logger.debug(f"即时应用 HLG 峰值失败: {e}")

                    # HLG 推断档位变化：按新档位重新判定当前片源（命中加滤镜/取消去滤镜）
                    if ('hlg_infer_mode' in new_playback
                            and old_playback.get('hlg_infer_mode')
                            != new_playback.get('hlg_infer_mode')
                            and hasattr(pc, '_hdr')):
                        try:
                            pc._hdr._apply_hdr_on_file_loaded()
                        except Exception as e:
                            logger.debug(f"即时应用 HLG 推断失败: {e}")

                    # 即时应用可运行时修改的参数（无需重启 mpv）
                    self._apply_runtime_playback_params(pc, old_playback, new_playback)
            except Exception as e:
                logger.debug(f"更新播放设置失败: {e}")

    @staticmethod
    def _check_playlist_changed(old, new, old_active_index):
        if len(old) != len(new):
            return True, SettingsSaveApplyMixin._find_active_index(new)
        new_active_index = SettingsSaveApplyMixin._find_active_index(new)
        if old_active_index != new_active_index:
            return True, new_active_index
        for old_s, new_s in zip(old, new):
            if old_s.get('url') != new_s.get('url') or old_s.get('enabled') != new_s.get('enabled'):
                return True, new_active_index
        return False, old_active_index

    @staticmethod
    def _find_active_index(sources):
        for i, s in enumerate(sources):
            if s.get('enabled'):
                return i
        return 0 if sources else -1

    @staticmethod
    def _check_epg_changed(old, new):
        if len(old) != len(new):
            return True
        return any(old_s.get('url') != new_s.get('url') for old_s, new_s in zip(old, new))

    def _reload_playlist_async(self, new_sources, new_active_index):
        """保存订阅源后按顺序强制刷新所有启用源，结果聚合后刷新界面"""
        ctrl = getattr(self.window, 'subscription_ctrl', None)
        if not ctrl:
            return
        try:
            ctrl.refresh_enabled_sources(force=True)
        except Exception as e:
            logger.error(f"重新加载播放列表失败: {e}")

    def _notify_sync_sources_changed(self):
        """订阅源改完后立即唤醒一轮局域网同步，让其它在线设备尽快看到。"""
        try:
            from services.sync_service import get_sync_service
            manager = get_sync_service()
            if manager is not None and manager.is_running():
                manager.request_sync()
        except Exception as e:
            logger.debug(f"通知局域网同步订阅源变更失败: {e}")

    def _apply_refresh_interval_changes(self):
        """更新间隔保存后立即重建订阅 / EPG 定时器"""
        ctrl = getattr(self.window, 'subscription_ctrl', None)
        if not ctrl:
            return
        try:
            ctrl.restart_refresh_timers()
        except Exception as e:
            logger.warning(f"重建订阅/EPG刷新定时器失败: {e}")

    def _on_epg_reload_done(self, message: str):
        """设置页 EPG 源变更后的加载完成回调：立刻重绘节目单

        信号由工作线程发出，必须切回主线程再碰控件。
        """
        def _refresh():
            try:
                if hasattr(self.window, '_populate_epg_list'):
                    self.window._populate_epg_list()
                if message and ('失败' in message or '为空' in message):
                    self.window.status_bar_show_message(message, 8000)
            except Exception as e:
                logger.error(f"EPG更新后刷新界面失败: {e}", exc_info=True)

        from utils.thread_safety import invoke_on_thread
        invoke_on_thread(self.window, _refresh)
