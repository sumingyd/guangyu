"""
设置和文件操作处理器 - 负责配置管理、文件打开/保存等
从 pyqt_player.py 提取的独立模块
"""

import os
import re
from urllib.parse import urlparse


from PySide6 import QtCore, QtGui
from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtWidgets import (

    QFileDialog,
    QMessageBox,
    QComboBox,
    QApplication,
    QCheckBox,
    QSlider,
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QLineEdit,
    QSpinBox,
    QPlainTextEdit,
    QGroupBox,
    QListWidget,
    QListWidgetItem,
    QWidget,
    QFormLayout,
    QGridLayout,
    QTextEdit,
    QFrame,
    QTabWidget,
    QScrollArea,
    QAbstractScrollArea,
)

from core.log_manager import global_logger as logger
from core.config_manager import ConfigManager
from core.subscription_manager import global_subscription_manager, normalize_epg_url
from core.application_state import app_state
from ui.styles import AppStyles
from ui.floating_dialog import FloatingDialog
from ui.theme_manager import get_theme_manager
from utils.delay_constants import DelayMs
from core.version import CURRENT_VERSION
from services.m3u_parser import load_m3u_file
from core.stream_health import resolve_timeout_profile
from services.mpv_common import AUDIO_SPDIF_MAP
from controllers.main_window_protocol import MainWindowProtocol


# 拆分后的实现模块，SettingsFileOperations 只负责组装。
from controllers.settings_dialog_layout import SettingsDialogLayoutMixin
from controllers.settings_sections_common import SettingsSectionsCommonMixin
from controllers.settings_sections_basic import SettingsBasicSectionsMixin
from controllers.settings_sections_network import SettingsNetworkSectionsMixin
from controllers.settings_sections_playback import SettingsPlaybackSectionsMixin
from controllers.settings_sections_sources import (
    SettingsSourceSectionsMixin,
    _LogoSourcesWidget,
)


class _EpgLoadThread(QThread):
    """EPG 数据加载线程（替代裸 daemon Thread，确保生命周期可管理）"""
    done = Signal(str)

    def run(self):
        last_msg = {'text': ''}

        def _status(msg):
            last_msg['text'] = msg

        try:
            ok = global_subscription_manager.load_all_epg_data(_status)
            if ok:
                app_state.epg_data = global_subscription_manager.get_epg_data_copy()
        except Exception as e:
            logger.error(f"EPG数据加载失败: {e}")
            last_msg['text'] = f"EPG 更新失败: {e}"
        finally:
            self.done.emit(last_msg['text'])


class _AutoOpenPlaylistThread(QThread):
    """启动自动打开上次播放列表的读取线程：存在性检查与解析都在后台完成。"""
    done = Signal(object)

    def __init__(self, file_path: str, parent=None):
        super().__init__(parent)
        self._file_path = file_path

    def run(self):
        result = {
            'path': self._file_path,
            'status': 'error',
            'channels': [],
            'header_attrs': {},
        }
        try:
            if not os.path.isfile(self._file_path):
                result['status'] = 'missing'
            else:
                content = load_m3u_file(self._file_path)
                from services.m3u_parser import parse_m3u_content
                channels, header_attrs = parse_m3u_content(content)
                if channels:
                    result['status'] = 'ok'
                    result['channels'] = channels
                    result['header_attrs'] = header_attrs or {}
                else:
                    result['status'] = 'empty'
        except Exception as e:
            logger.debug(f"启动自动打开上次播放列表失败: {e}")
        self.done.emit(result)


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


# 使用说明默认内容 —— 定义在模块级别便于维护
DEFAULT_USAGE_CONTENT = (
    '## 基本操作\n\n'
    '### 1. 打开频道列表\n'
    '- 点击"文件"菜单 → "打开频道列表"（Ctrl+O）\n'
    '- 支持 M3U、M3U8、TXT 格式\n'
    '- 也可将文件直接拖放到主窗口打开\n\n'
    '### 2. 播放频道\n'
    '- 在频道列表中**双击**频道开始播放\n'
    '- 底部控制面板：▶ 播放 / ▮▮ 暂停 / ■ 停止\n'
    '- 音量滑块调节音量，点击图标静音/取消静音\n'
    '- 倍速按钮切换播放速度，比例按钮切换画面比例\n'
    '- 全屏按钮或 F11 进入全屏\n'
    '- **↑ ↓** 键切换频道，**← →** 键快退/快进，**滚轮** 调整音量\n\n'
    '### 3. EPG 电子节目单\n'
    '- 左侧面板显示当前频道节目安排\n'
    '- 点击 ◀ / ▶ 切换日期查看节目\n'
    '- 进度条实时显示当前节目播放进度\n'
    '- 支持配置 EPG 数据源自动订阅更新\n'
    '- M3U 文件头中的 EPG 地址会自动加载\n\n'
    '### 4. 扫描整理\n'
    '- 工具菜单 → 扫描整理\n'
    '- 输入 IP 范围或流地址\n'
    '- 设置超时时间和线程数，支持追加扫描和重试\n'
    '- **搜索过滤**：输入框实时过滤频道名/URL/分组（Ctrl+F）\n'
    '- **右键菜单**：全选/反选/选有效/选无效/批量删除\n'
    '- 扫描完成后可使用**批量操作**：自动分类、清理名称、匹配台标\n'
    '- **Ctrl+S** 保存，**Ctrl+A** 全选，**Delete** 删除选中\n'
    '- 导出时可选择仅导出选中频道\n\n'
    '### 5. 验证频道\n'
    '- 批量检测频道有效性，显示延迟、分辨率等参数\n'
    '- 支持智能重试失败的项\n\n'
    '## 高级功能\n\n'
    '### 订阅设置\n'
    '- 工具菜单 → 订阅设置\n'
    '- 配置多个订阅源和 EPG 数据源\n\n'
    '### 频道映射\n'
    '- 工具菜单 → 频道映射管理器\n\n'
    '### 界面定制\n'
    '- **主题切换**：5 种主题即时切换\n'
    '- **语言切换**：中文 / English\n'
    '- E / L / M / Y 快捷键控制面板\n'
    '- Tab 切换 OSD 信息遮罩\n'
    '- F5 刷新界面，F11 全屏，Ctrl+Q 退出\n\n'
    '### 时移/回看\n'
    '- 支持多种回看类型：default / append / shift / flussonic / xc\n'
    '- 时间变量替换支持自定义格式和时区偏移\n'
)


class SettingsFileOperations(
    SettingsDialogLayoutMixin,
    SettingsSectionsCommonMixin,
    SettingsBasicSectionsMixin,
    SettingsNetworkSectionsMixin,
    SettingsPlaybackSectionsMixin,
    SettingsSourceSectionsMixin,
):
    """设置和文件操作 - 管理配置和文件I/O"""

    def __init__(self, main_window: MainWindowProtocol):
        self.window: MainWindowProtocol = main_window

    def _tr(self, key, default=None):
        w = self.window
        if w and w.language_manager:
            return w.language_manager.tr(key, default or key)
        return default or key

    # ==================== 文件操作 ====================

    def open_playlist(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self.window,
            self._tr("open_playlist", "Open Channel List"),
            "",
            "M3U Files (*.m3u *.m3u8);;Text Files (*.txt);;All Files (*)"
        )
        if file_path:
            self._load_playlist_file(file_path)

    def open_specific_file(self, file_path: str):
        if file_path and os.path.isfile(file_path):
            self._load_playlist_file(file_path)

    def save_as(self):
        tab = self.window.playlist_tab
        if tab and tab.currentIndex() == 1:
            channels = self.window._local_channels
        else:
            channels = self.window._sub_channels
        if not channels:
            QMessageBox.warning(
                self.window,
                self._tr("warning", "Warning"),
                self._tr("no_channels_to_save", "No channels to save")
            )
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self.window,
            self._tr("save_as", "Save As"),
            "",
            "M3U Files (*.m3u);;Text Files (*.txt);;All Files (*)"
        )
        if file_path:
            self._save_playlist_file(file_path)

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
            SettingsFileOperations._reset_playback_widget(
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
        """写入屏保开关与等待时间，并触发热更新。"""
        config = self.window.config
        if not config:
            return
        check = dialog.findChild(QCheckBox, "screensaver_enabled_check")
        combo = dialog.findChild(QComboBox, "screensaver_idle_combo")
        enabled = check.isChecked() if check else True
        minutes = combo.currentData() if combo and combo.currentData() is not None else 5
        config.set_value('ScreenSaver', 'enabled', 'true' if enabled else 'false')
        config.set_value('ScreenSaver', 'idle_minutes', str(int(minutes)))
        config.save_config()
        ctrl = getattr(self.window, 'screensaver_controller', None)
        if ctrl is not None:
            try:
                ctrl.reload_config()
            except Exception as e:
                logger.debug(f"屏保配置热更新失败: {e}")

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
        """写入 HTTP 服务设置（原独立对话框的保存逻辑，行为不变）。"""
        check = dialog.findChild(QCheckBox, "server_auto_start_check")
        spin = dialog.findChild(QSpinBox, "server_port_spin")
        combo = dialog.findChild(QComboBox, "server_host_combo")
        if check is None or spin is None or combo is None:
            return
        auto_start = check.isChecked()
        self.window.config.save_server_settings(
            enabled=auto_start,
            port=spin.value(),
            host=combo.currentData() or '127.0.0.1',
            auto_start=auto_start
        )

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

    @staticmethod
    def _check_playlist_changed(old, new, old_active_index):
        if len(old) != len(new):
            return True, SettingsFileOperations._find_active_index(new)
        new_active_index = SettingsFileOperations._find_active_index(new)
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

    # ==================== 关于 / 使用说明 ====================

    def show_about(self):
        from ui.dialogs.about_dialog import AboutDialog
        AboutDialog(self.window).exec()

    def open_log_directory(self):
        """用系统文件管理器打开日志目录（app.log / crash.log 所在位置）。"""
        import subprocess
        import sys
        from utils.app_paths import get_log_dir
        from core.log_manager import global_logger as _logger

        log_dir = get_log_dir()
        try:
            os.makedirs(log_dir, exist_ok=True)
        except OSError as e:
            _logger.warning(f"创建日志目录失败: {log_dir}: {e}")
            QMessageBox.warning(
                self.window,
                self._tr("log_directory_title", "日志目录"),
                self._tr("log_directory_create_failed",
                         "无法创建日志目录：\n{path}").format(path=log_dir))
            return

        try:
            if sys.platform == 'win32':
                subprocess.Popen(['explorer', os.path.normpath(log_dir)])
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', log_dir])
            else:
                subprocess.Popen(['xdg-open', log_dir])
        except OSError as e:
            _logger.warning(f"打开日志目录失败: {log_dir}: {e}")
            QMessageBox.information(
                self.window,
                self._tr("log_directory_title", "日志目录"),
                self._tr("log_directory_open_failed",
                         "无法自动打开文件管理器，请手动访问：\n{path}").format(path=log_dir))

    def show_usage_instructions(self):
        dialog = FloatingDialog(self.window, stay_on_top=False)
        tr = self._tr
        colors = AppStyles._get_colors()

        dialog.setWindowTitle(tr("usage_instructions_title", "Usage Instructions"))
        dialog.setMinimumSize(520, 460)
        dialog.resize(620, 560)
        dialog.setStyleSheet(AppStyles.dialog_style())

        main_layout = QVBoxLayout(dialog)
        main_layout.setContentsMargins(16, 14, 16, 12)
        main_layout.setSpacing(8)

        header_label = QLabel(tr("usage_instructions_title", "Usage Instructions"))
        header_label.setStyleSheet(
            f"font-size: 15px; font-weight: bold; color: {colors['accent']}; background-color: transparent; padding: 2px 0;"
        )
        main_layout.addWidget(header_label)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFixedHeight(1)
        sep.setStyleSheet(AppStyles.separator_line_style())
        main_layout.addWidget(sep)

        text_edit = QTextEdit()
        usage_content = tr("usage_content", "") or DEFAULT_USAGE_CONTENT
        text_edit.setHtml(self._convert_markdown_to_html(usage_content))
        text_edit.setReadOnly(True)
        text_edit.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        text_edit.setWordWrapMode(QtGui.QTextOption.WrapMode.WordWrap)
        text_edit.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        text_edit.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        text_edit.setStyleSheet(AppStyles.text_edit_info_style())
        main_layout.addWidget(text_edit, 1)

        button_layout = QHBoxLayout()
        button_layout.addStretch()
        close_btn = QPushButton(tr("close_button", "Close"))
        close_btn.setFixedSize(72, 28)
        close_btn.setStyleSheet(AppStyles.button_style())
        close_btn.clicked.connect(dialog.accept)
        button_layout.addWidget(close_btn)
        main_layout.addLayout(button_layout)

        if self.window._center_dialog_on_screen:
            self.window._center_dialog_on_screen(dialog)


        try:
            tm2 = get_theme_manager()
            tm2.register_window(dialog)
        except Exception:
            tm2 = None
        dialog.exec()
        if tm2:
            try:
                tm2.unregister_window(dialog)
            except Exception as e:
                logger.debug(f"注销窗口失败: {e}")

    @staticmethod
    def _convert_markdown_to_html(markdown):
        colors = AppStyles._get_colors()
        accent = colors['accent']
        text_color = colors['window_text']
        blocks = []
        current_list_items = []

        def flush_list():
            nonlocal current_list_items
            if current_list_items:
                items_html = ''.join(
                    f'<li>{item}</li>' for item in current_list_items
                )
                blocks.append(f'<ul>{items_html}</ul>')
                current_list_items = []

        for line in markdown.split('\n'):
            stripped = line.strip()
            if not stripped:
                flush_list()
                continue
            m = re.match(r'^## (.+)', stripped)
            if m:
                flush_list()
                blocks.append(f'<h2>{m.group(1)}</h2>')
                continue
            m = re.match(r'^### (.+)', stripped)
            if m:
                flush_list()
                blocks.append(f'<h3>{m.group(1)}</h3>')
                continue
            m = re.match(r'^- (.+)', stripped)
            if m:
                content = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', m.group(1))
                current_list_items.append(content)
                continue
            content = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', stripped)
            blocks.append(f'<p>{content}</p>')

        flush_list()

        body_html = '\n'.join(blocks)
        return f'''<html>
        <head>
            <style>
                body {{
                    font-family: {AppStyles._get_style_font_family()};
                    font-size: 13px;
                    line-height: 1.6;
                    color: {text_color};
                    background-color: transparent;
                    margin: 0;
                    padding: 0;
                }}
                h2 {{
                    color: {accent};
                    font-size: 14px;
                    font-weight: bold;
                    margin-top: 14px;
                    margin-bottom: 6px;
                    padding-bottom: 3px;
                    border-bottom: 1px solid {accent}40;
                }}
                h3 {{
                    color: {text_color};
                    font-size: 13px;
                    font-weight: bold;
                    margin-top: 8px;
                    margin-bottom: 4px;
                }}
                p {{
                    margin: 2px 0;
                }}
                ul {{
                    margin: 2px 0 2px 8px;
                    padding-left: 16px;
                }}
                li {{
                    margin: 1px 0;
                    line-height: 1.5;
                }}
                b {{
                    color: {text_color};
                }}
            </style>
        </head>
        <body>
            {body_html}
        </body>
        </html>'''

    # ==================== 窗口布局 ====================

    def save_window_layout(self):
        config = self.window.config or self.window.config_manager
        if not config:
            logger.warning("无法保存窗口布局：未找到配置管理器")
            return

        geometry = self.window.geometry()

        floating_settings: dict[str, object] = {
            'epg_visible': self.window.epg_visible,
            'playlist_visible': self.window.playlist_visible,
            'floating_visible': self.window.floating_panel_visible,
        }

        if self.window.epg_dock:
            floating_settings['epg_width'] = self.window.epg_dock.width()
        if self.window.playlist_dock:
            floating_settings['playlist_width'] = self.window.playlist_dock.width()
            # 只有用户亲手拖过宽度才值得记下来：旧版本把「页签行内容撑出来的宽度」
            # 当成用户选择存进配置，恢复后右侧栏一直偏宽（macOS 约 340px）。
            floating_settings['playlist_width_user_set'] = bool(
                getattr(self.window.playlist_dock, '_user_resized', False))
        if self.window.floating_dock:
            floating_settings['floating_width'] = self.window.floating_dock.width()

        config.save_window_layout(
            x=geometry.x(), y=geometry.y(),
            width=geometry.width(), height=geometry.height(),
            dividers=[]
        )
        config.save_ui_settings(floating_settings)

    # ==================== 内部文件 I/O ====================

    def _load_playlist_file(self, file_path: str, silent: bool = False):
        """打开本地播放列表：替换本地来源块，再重建聚合表。

        silent=True 用于启动自动打开：不切页签、不弹错误框、不自动播放。
        """
        tr = self._tr
        try:
            content = load_m3u_file(file_path)

            header_attrs = {}
            if self.window.channel_model and self.window.channel_model.load_from_file(content):
                channels = self.window.channel_model.channels
                header_attrs = getattr(self.window.channel_model, '_last_header_attrs', None) or {}
                self.window.channel_model._source_file_path = file_path
            else:
                channels = []

            self.window._apply_local_block(
                channels, file_path, header_attrs=header_attrs, silent=silent)

            self._apply_header_epg_url()

            if not silent and self.window.playlist_tab:
                self.window._switch_playlist_tab(1) if hasattr(
                    self.window, '_switch_playlist_tab') else self.window.playlist_tab.setCurrentIndex(1)

            self._ensure_epg_for_playlist_channels()

            if not silent:
                from core.config_manager import ConfigManager
                ConfigManager().add_recent_file(file_path)
                if hasattr(self.window, 'update_recent_files_menu'):
                    self.window.update_recent_files_menu()

            logger.info(f"成功加载播放列表: {file_path}, 共 {len(channels)} 个频道")
        except Exception as e:
            logger.error(f"加载播放列表失败: {e}")
            if silent:
                return
            QMessageBox.critical(
                self.window,
                tr("error", "Error"),
                tr("open_file_error", "Failed to load channel list. Please check the file format and try again.")
            )

    def _apply_header_epg_url(self) -> bool:
        """按 M3U 文件头 epg_url 登记并在后台补充加载 EPG。

        文件头地址作为「补充源」登记到订阅控制器：即使已配置 EPG 源，
        只要地址不同也会补充加载，最后按聚合频道表过滤；已配置的同地址源跳过。
        下载在后台线程执行，不阻塞界面；加载完成后由 EPG 更新回调刷新节目单。
        """
        model = getattr(self.window, 'channel_model', None)
        attrs = getattr(model, '_last_header_attrs', None) or {}
        epg_url = attrs.get('epg_url', '')
        ctrl = getattr(self.window, 'subscription_ctrl', None)
        register = getattr(ctrl, 'register_local_header_epg_url', None)
        if callable(register):
            # 换文件时整体替换本地补充源：新文件没写 epg_url 就清掉旧登记
            register(epg_url)
        if not epg_url:
            return False
        configured = {
            normalize_epg_url(src.get('url', ''))
            for src in (global_subscription_manager.get_epg_sources() or [])
        }
        if normalize_epg_url(epg_url) in configured:
            return False
        load_async = getattr(ctrl, 'load_local_header_epg_async', None)
        if not callable(load_async):
            return False
        logger.info(f"本地文件头发现EPG地址，作为补充源后台加载: {epg_url[:80]}")
        return load_async(epg_url)

    def _ensure_epg_for_playlist_channels(self):
        """频道表换成新播放列表后，确保 EPG 是按这份频道表解析的。

        冷启动时 EPG 可能还未加载，或上次解析用的是别的频道表（解析会按当时
        频道表过滤），这里交给订阅控制器在后台按当前频道表重载并刷新节目单。
        """
        ctrl = getattr(self.window, 'subscription_ctrl', None)
        ensure = getattr(ctrl, 'ensure_epg_for_current_channels', None)
        if callable(ensure):
            ensure()

    def _is_auto_open_last_playlist_enabled(self) -> bool:
        try:
            settings = self.window.config.load_playback_settings()
            if isinstance(settings, dict):
                return bool(settings.get('auto_open_last_playlist', False))
        except Exception as e:
            logger.debug(f"读取启动自动打开上次播放列表设置失败: {e}")
        return False

    def restore_last_active_tab(self):
        """按上次退出所在页签恢复。

        记录为本地页但本地块为空时，只有「自动打开上次播放列表」确实有记录
        才先停在本地页等待后台填充；否则回落到订阅页。
        命令行/双击传入文件优先，不覆盖已经打开的本地页。
        """
        if getattr(self.window, '_skip_auto_open_last_playlist', False):
            return
        tab = getattr(self.window, 'playlist_tab', None)
        if tab is None:
            return
        try:
            idx = int(self.window.config.load_last_active_tab())
        except Exception:
            idx = 0
        if idx not in (0, 1, 2, 3):
            idx = 0
        if idx == 1 and not (getattr(self.window, '_local_channels', None) or []):
            auto = self._is_auto_open_last_playlist_enabled()
            last = self.window.config.load_last_playlist().get('last_file', '')
            if not (auto and last):
                idx = 0
        switch = getattr(self.window, '_switch_playlist_tab', None)
        if callable(switch):
            switch(idx)
        else:
            tab.setCurrentIndex(idx)

    def maybe_auto_open_last_playlist(self):
        """启动时静默打开上次的本地 m3u：只准备数据，不自动播放、不切页签、不选频道。"""
        if getattr(self.window, '_skip_auto_open_last_playlist', False):
            return
        if not self._is_auto_open_last_playlist_enabled():
            return
        last_file = self.window.config.load_last_playlist().get('last_file', '')
        if not last_file:
            return
        self._auto_open_thread = _AutoOpenPlaylistThread(last_file, self.window)
        self._auto_open_thread.done.connect(self._on_auto_open_last_playlist_done)
        self._auto_open_thread.finished.connect(self._auto_open_thread.deleteLater)
        self._auto_open_thread.start()

    def _on_auto_open_last_playlist_done(self, result):
        # 线程信号回到主线程再改频道块与 UI
        from utils.thread_safety import invoke_on_thread
        invoke_on_thread(self.window, lambda: self._apply_auto_open_result(result))

    def _apply_auto_open_result(self, result):
        status = result.get('status')
        path = result.get('path', '')
        tr = self._tr
        if status == 'missing':
            info = self.window.config.record_last_playlist_miss()
            if hasattr(self.window, 'status_bar_show_message'):
                self.window.status_bar_show_message(
                    tr('last_playlist_missing',
                       '上次打开的频道列表不存在: {path}').format(path=path), 5000)
            if info.get('cleared'):
                logger.info(f"上次播放列表连续缺失，已清除记录: {path}")
            # 记录为本地但文件丢失：回落到订阅页
            ensure = getattr(self.window, '_ensure_playlist_tab_has_content', None)
            if callable(ensure):
                ensure()
            return
        if status == 'ok':
            channels = result.get('channels') or []
            header_attrs = result.get('header_attrs') or {}
            model = getattr(self.window, 'channel_model', None)
            if model is not None:
                model._source_file_path = path
                model._last_header_attrs = header_attrs
            self.window._apply_local_block(
                channels, path, header_attrs=header_attrs, silent=True)
            self._apply_header_epg_url()
            self._ensure_epg_for_playlist_channels()
            logger.info(f"启动自动打开上次播放列表: {path}, {len(channels)} 个频道")
        elif status == 'empty':
            logger.warning(f"上次播放列表解析为空: {path}")
        else:
            logger.debug(f"启动自动打开上次播放列表失败: {path}")

    def _save_playlist_file(self, file_path: str):
        tr = self._tr
        try:
            tab = self.window.playlist_tab
            if tab and tab.currentIndex() == 1:
                channels = self.window._local_channels
            else:
                channels = self.window._sub_channels
            if not channels:
                return
            if file_path.endswith('.m3u') or file_path.endswith('.m3u8'):
                self._save_as_m3u(channels, file_path)
            elif file_path.endswith('.txt'):
                self._save_as_txt(channels, file_path)
            else:
                self._save_as_m3u(channels, file_path)
            logger.info(f"成功保存播放列表: {file_path}")
        except Exception as e:
            QMessageBox.critical(
                self.window,
                tr("error", "Error"),
                tr("save_error", "Failed to save channel list. Please check the file path and permissions.")
            )

    @staticmethod
    def _save_as_m3u(channels: list, file_path: str, header_attrs: dict | None = None):
        try:
            from utils.github_proxy import load_settings, rewrite_url
            proxy_settings = load_settings()
        except Exception:
            proxy_settings = None
            rewrite_url = None
        with open(file_path, 'w', encoding='utf-8') as f:
            header = '#EXTM3U'
            attrs = header_attrs or {}
            epg_url = attrs.get('epg_url', '')
            if epg_url:
                header += f' x-tvg-url="{epg_url}"'
            for key in ('catchup', 'catchup-correction', 'catchup-source',
                        'catchup-days', 'catchup-type'):
                value = attrs.get(key, '')
                if value:
                    header += f' {key}="{value}"'
            f.write(header + '\n')
            for ch in channels:
                name = ch.get('name', '')
                url = ch.get('url', '')
                group = ch.get('group', '')
                logo = ch.get('logo', ch.get('logo_url', ''))
                if logo and proxy_settings and rewrite_url:
                    logo = rewrite_url(logo, proxy_settings.get('enabled'),
                                       proxy_settings.get('proxy'))
                tags = ch.get('_all_tags', {}) or {}
                tvg_id = ch.get('tvg_id', '')
                tvg_name = tags.get('tvg-name', '')
                tvg_chno = tags.get('tvg-chno', '')
                tvg_shift = tags.get('tvg-shift', '')
                catchup = tags.get('catchup', '') or ch.get('catchup', '')
                catchup_days = tags.get('catchup-days', '') or ch.get('catchup_days', '')
                catchup_source = ch.get('catchup_source', '')
                catchup_correction = tags.get('catchup-correction', '')
                groups = ch.get('_groups', [])

                attrs = ['#EXTINF:-1']
                if tvg_id:
                    attrs.append(f'tvg-id="{tvg_id}"')
                if tvg_name:
                    attrs.append(f'tvg-name="{tvg_name}"')
                elif name:
                    attrs.append(f'tvg-name="{name}"')
                if logo:
                    attrs.append(f'tvg-logo="{logo}"')
                if tvg_chno:
                    attrs.append(f'tvg-chno="{tvg_chno}"')
                if tvg_shift:
                    attrs.append(f'tvg-shift="{tvg_shift}"')
                if group:
                    group_value = ';'.join(groups) if groups and len(groups) > 1 else group
                    attrs.append(f'group-title="{group_value}"')
                if catchup:
                    attrs.append(f'catchup="{catchup}"')
                if catchup_days:
                    attrs.append(f'catchup-days="{catchup_days}"')
                if catchup_source:
                    attrs.append(f'catchup-source="{catchup_source}"')
                if catchup_correction:
                    attrs.append(f'catchup-correction="{catchup_correction}"')

                f.write(' '.join(attrs) + f',{name}\n')
                f.write(f'{url}\n')

    @staticmethod
    def _save_as_txt(channels: list, file_path: str):
        with open(file_path, 'w', encoding='utf-8') as f:
            for ch in channels:
                f.write(f"{ch.get('name', '')},{ch.get('url', '')}\n")

    def open_recent_file(self, file_path):
        w = self.window
        tr = w.language_manager.tr

        VIDEO_EXTS = {'.mp4', '.mkv', '.avi', '.mov', '.flv', '.wmv', '.ts', '.webm'}

        def _handle_not_found():
            w.config.remove_recent_file(file_path)
            w.update_recent_files_menu()
            w.status_bar.showMessage(tr('file_not_found', 'File not found, removed from recent list'))
            logger.warning(f"最近文件不存在，已从列表移除: {file_path}")

        def _handle_url():
            sub_ctrl = w.subscription_ctrl if hasattr(w, 'subscription_ctrl') and w.subscription_ctrl else None
            if sub_ctrl:
                content = sub_ctrl._download_subscription_content(file_path)
                if content:
                    w._pending_last_channel = None
                    w._apply_m3u_content(content, file_path)
                    w.config.add_recent_file(file_path)
                    w.update_recent_files_menu()
                else:
                    w.status_bar.showMessage(tr("download_failed", "下载失败"))
                    logger.warning(f"下载最近链接失败: {file_path}")
            else:
                w.status_bar.showMessage(tr("download_failed", "下载失败"))

        def _handle_local_video():
            if not os.path.isfile(file_path):
                _handle_not_found()
                return
            w._add_local_video_and_track(file_path)

        def _handle_local_playlist():
            try:
                content = load_m3u_file(file_path)
                w._pending_last_channel = None
                w._apply_m3u_content(content, file_path)
                w.config.add_recent_file(file_path)
                w.update_recent_files_menu()
            except FileNotFoundError:
                _handle_not_found()
            except Exception as ex:
                logger.error(f"打开最近文件失败: {str(ex)}")
                w.status_bar.showMessage(tr('file_open_failed', 'Failed to open file'), 3000)

        if file_path.startswith('http'):
            _handle_url()
        elif os.path.isdir(file_path):
            # 最近打开记录里的文件夹仍按「打开本地文件夹」流程处理
            if hasattr(w, '_open_video_path'):
                w._open_video_path(file_path)
            else:
                _handle_not_found()
        elif os.path.splitext(file_path)[1].lower() in VIDEO_EXTS:
            _handle_local_video()
        else:
            _handle_local_playlist()

    def _open_stream(self):
        """打开串流地址"""

        w = self.window
        tr = w.language_manager.tr

        dialog = FloatingDialog(w, frameless=False, stay_on_top=False)
        dialog.setWindowTitle(tr("open_stream", "打开串流"))
        dialog.setMinimumWidth(600)
        dialog.setMinimumHeight(160)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        label = QLabel(tr("open_stream_url", "请输入直播地址或串流URL:"))
        layout.addWidget(label)

        url_input = QLineEdit()
        url_input.setPlaceholderText("http://example.com/stream.m3u8")
        url_input.setMinimumHeight(32)
        layout.addWidget(url_input)

        name_label = QLabel(tr("stream_name_optional", "频道名称（可选）:"))
        layout.addWidget(name_label)

        name_input = QLineEdit()
        name_input.setPlaceholderText(tr("stream_name_hint", "留空则自动命名"))
        name_input.setMinimumHeight(32)
        layout.addWidget(name_input)

        # "作为 M3U 列表解析"复选框
        # 用户可主动选择是否将输入的 URL 作为 M3U 列表解析
        # 不勾选时，系统自动判断（下载内容后根据 #EXTM3U 等标记判断）
        parse_as_playlist_checkbox = QCheckBox(
            tr("parse_as_playlist", "作为 M3U 频道列表解析（不勾选则自动判断）")
        )
        layout.addWidget(parse_as_playlist_checkbox)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        cancel_btn = QPushButton(tr("cancel", "取消"))
        cancel_btn.setFixedWidth(80)
        cancel_btn.clicked.connect(dialog.reject)
        btn_layout.addWidget(cancel_btn)
        ok_btn = QPushButton(tr("ok", "确定"))
        ok_btn.setFixedWidth(80)
        ok_btn.clicked.connect(dialog.accept)
        ok_btn.setDefault(True)
        btn_layout.addWidget(ok_btn)
        layout.addLayout(btn_layout)

        dialog.setStyleSheet(AppStyles.popup_dialog_style())

        tm = get_theme_manager()
        tm.register_window(dialog)

        url_input.setFocus()

        if dialog.exec() == QDialog.DialogCode.Accepted:
            url = url_input.text().strip()
            if url:
                self._open_stream_by_content(
                    url, name_input.text().strip(),
                    force_as_playlist=parse_as_playlist_checkbox.isChecked()
                )
                w.config.add_recent_file(url)
                w.update_recent_files_menu()
            tm.unregister_window(dialog)
        else:
            tm.unregister_window(dialog)

    def _open_stream_by_content(self, url: str, custom_name: str = '', force_as_playlist: bool = False):
        """根据URL内容自动判断是M3U列表还是单个串流

        Args:
            force_as_playlist: 强制作为 M3U 列表解析。
                True: 强制按 M3U 列表解析，下载失败则提示用户，不回退到单流。
                False: 自动判断（默认行为）。
        """

        from services.m3u_parser import parse_m3u_content, load_m3u_from_url_data
        from urllib.parse import urlparse
        w = self.window
        tr = w.language_manager.tr

        path_lower = urlparse(url).path.lower()
        maybe_m3u = path_lower.endswith(('.m3u', '.m3u8', '.txt'))

        if maybe_m3u or force_as_playlist:
            # URL 基本格式校验：必须包含协议scheme（如 http://、https://），
            # 或者是本地文件路径（以 / 或盘符开头）。
            # 避免用户误粘贴非URL内容（如命令行）后直接报底层异常。
            if '://' not in url and not (
                    url.startswith('/') or (len(url) >= 2 and url[1] == ':' and url[0].isalpha())):
                QMessageBox.warning(
                    w, tr("open_stream", "打开串流"),
                    tr("invalid_url_prompt",
                       "输入的地址格式不正确，请检查是否包含完整的URL\n"
                       "（例如 http://example.com/playlist.m3u）")
                )
                return

            content = ''
            try:
                import requests
                from utils.http_session import get as _http_get
                config = w.config
                timeout = int(config.get_value('Network', 'timeout', '30') or 30)
                from utils.general_utils import sanitize_http_header_value
                headers = {}
                user_agent = sanitize_http_header_value(
                    config.get_value('Network', 'user_agent', ''))
                referer = sanitize_http_header_value(
                    config.get_value('Network', 'referer', ''))
                if user_agent:
                    headers['User-Agent'] = user_agent
                if referer:
                    headers['Referer'] = referer

                ssl_verify = config.get_value('Network', 'ssl_verify', 'true').lower() != 'false'
                response = _http_get(url, timeout=timeout, headers=headers,
                                        allow_redirects=True, verify=ssl_verify)
                response.raise_for_status()
                content = load_m3u_from_url_data(response.content)
            except Exception as e:
                logger.error(f"下载M3U列表失败: {e}")
                if hasattr(w, 'status_bar_show_message'):
                    w.status_bar_show_message(tr("m3u_download_failed", "M3U列表下载失败"))
                # 强制作为列表解析时，下载失败则提示用户，不回退到单流
                if force_as_playlist:
                    QMessageBox.warning(
                        w, tr("open_stream", "打开串流"),
                        tr("m3u_download_failed_prompt",
                           "无法下载列表内容，请检查网络或地址是否正确。")
                    )
                    return
                # 否则回退到作为单频道串流处理（不 return）
                # 某些 m3u8 服务器会拒绝 requests 下载（UA/token 校验），
                # 但 mpv 内部使用自己的 HTTP 客户端可以正常播放，
                # 因此下载失败时不应阻止直接交给 mpv 播放。

            if content and content.lstrip().startswith('#EXTM3U'):
                # HLS Playlist 特有标记：#EXT-X-STREAM-INF（主播放列表）或 #EXT-X-TARGETDURATION（媒体播放列表）
                # 注意：#EXTINF 不能作为 HLS 判断依据，因为普通 M3U 频道列表也包含 #EXTINF
                is_hls = '#EXT-X-STREAM-INF' in content or '#EXT-X-TARGETDURATION' in content
                if is_hls:
                    # HLS 单流（主播放列表或媒体播放列表），作为单频道处理
                    if force_as_playlist:
                        # 用户强制作为列表解析，但实际是 HLS 单流，提示用户
                        logger.info("检测到HLS Playlist，用户强制作为列表解析，提示用户并作为单流添加")
                        QMessageBox.information(
                            w, tr("open_stream", "打开串流"),
                            tr("hls_not_playlist_prompt",
                               "检测到这是 HLS 单流，不是 M3U 频道列表。\n已作为单流添加到本地列表。")
                        )
                    else:
                        logger.info("检测到HLS Playlist，作为单频道串流处理")
                    name = custom_name
                    if not name:
                        name = url.split('/')[-1][:30] if '/' in url else url[:30]
                    channel = {
                        'name': name,
                        'url': url,
                        'group': tr("temp_stream", "临时串流"),
                        '_groups': [tr("temp_stream", "临时串流")],
                    }
                    w._add_to_local_list(channel)
                    if hasattr(w, 'status_bar_show_message'):
                        w.status_bar_show_message(
                            tr("temp_stream_added", "已作为临时串流添加到本地列表"), 4000)
                    return
                else:
                    try:
                        channels, _ = parse_m3u_content(content)
                    except Exception as e:
                        logger.error(f"解析M3U列表失败: {e}")
                        return

                    if not channels:
                        logger.warning("M3U列表解析结果为空")
                        return

                    import copy
                    w.playlist_tab.setCurrentIndex(1)
                    for ch in channels:
                        w._local_channels.append(copy.deepcopy(ch))
                    w._local_channels_dirty = True
                    w._update_groups_for('local')
                    # 显式切换到"全部频道"，确保新添加的频道能全部显示
                    # （_update_groups_for 在分组未变化时会跳过 combo 更新，
                    #  若当前选中的是某个特定分组，新频道会被过滤掉而不显示）
                    all_channels_text = tr("all_channels", "All Channels")
                    w.local_group_combo.blockSignals(True)
                    if w.local_group_combo.currentText() != all_channels_text:
                        w.local_group_combo.setCurrentText(all_channels_text)
                    w.local_group_combo.blockSignals(False)
                    w._populate_channel_list_for(
                        w.local_channel_list, w._local_channels,
                        all_channels_text
                    )
                    logger.info(f"已从M3U列表加载 {len(channels)} 个频道到本地列表")
                    if hasattr(w, 'status_bar_show_message'):
                        w.status_bar_show_message(
                            tr("m3u_loaded_n_channels", "已加载 {n} 个频道").format(n=len(channels))
                        )
                    if channels:
                        w.current_channel = channels[0]
                        w.update_channel_info_on_selection()
                        w.play_channel(channels[0])
                    return

        name = custom_name
        if not name:
            name = url.split('/')[-1][:30] if '/' in url else url[:30]
        channel = {
            'name': name,
            'url': url,
            'group': tr("temp_stream", "临时串流"),
            '_groups': [tr("temp_stream", "临时串流")],
        }
        w._add_to_local_list(channel)
        if hasattr(w, 'status_bar_show_message'):
            w.status_bar_show_message(
                tr("temp_stream_added", "已作为临时串流添加到本地列表"), 4000)