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
from core.subscription_manager import global_subscription_manager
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


# 设置窗口自动高度：页签栏 + 页脚 + 内容边距在 100% 下的固定开销
_SETTINGS_CHROME_HEIGHT = 92
_SETTINGS_AUTO_PAD = 8
_SETTINGS_AUTO_MIN_HEIGHT = 300
_SETTINGS_AUTO_MAX_HEIGHT = 560
_SETTINGS_AUTO_MAX_STEP = 260
_SETTINGS_AUTO_ANIM_MS = 160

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


def _fit_button_text_height(button: QPushButton) -> int:
    """按字体行高与按钮样式（QSS 上下内边距 + 边框）计算高度，避免写死数值裁掉文字。

    sizeHint().height() 已经由样式系统把 QSS 的上下内边距与边框算进去；
    再和 fontMetrics 的行高取大，字体或内边距任一变大，按钮都会跟着长高。
    """
    fm = button.fontMetrics()
    height = max(button.sizeHint().height(), fm.height() + 2)
    button.setFixedHeight(height)
    return height


def _defer_fit_button_text_height(button: QPushButton) -> None:
    """样式在对话框显示后才真正继承到位，显示后再按实际字体/内边距校正一次。"""
    # 带 context 的 singleShot：按钮提前销毁时定时器随之取消，不会留下悬空回调
    QTimer.singleShot(0, button, lambda b=button: _fit_button_text_height(b))


class _LogoSourcesWidget(QWidget):
    """台标来源行容器：每行「序号 + 勾选名称 + 上移/下移」，行序即兜底优先级。

    以前是把四行塞进 QListWidget，再在列表右侧竖排两个移动按钮；按钮和列表分离，
    既难对准当前行，也让整块显得零碎。改为每行自带移动按钮后，顺序调整和行是一体的。
    """

    def __init__(self, labels, order, checked, tr, parent=None):
        super().__init__(parent)
        self.setObjectName("logo_source_rows")
        self._labels = dict(labels)
        self._tr = tr
        self._rows = []
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(2)
        ordered = [s for s in order if s in self._labels]
        ordered += [s for s in self._labels if s not in ordered]
        for key in ordered:
            self._add_row(key, key in checked)

    def _add_row(self, key, checked):
        row = QWidget()
        row.setObjectName(f"logo_source_row_{key}")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(6)
        num = QLabel("")
        num.setObjectName("logo_source_num")
        num.setFixedWidth(16)
        num.setStyleSheet(AppStyles.settings_hint_style())
        check = QCheckBox(self._labels[key])
        check.setObjectName(f"logo_source_check_{key}")
        check.setChecked(checked)
        up = QPushButton("↑")
        up.setObjectName("logo_source_up")
        up.setToolTip(self._tr("move_up", "上移"))
        down = QPushButton("↓")
        down.setObjectName("logo_source_down")
        down.setToolTip(self._tr("move_down", "下移"))
        # 对话框全局 QSS 给 QPushButton 设了 min-width/padding，会把这几个行内小按钮撑到 90 多像素；
        # 这里用带 id 的更高优先级规则恢复成 24px 宽，并留 2px 上下内边距给字形。
        for btn, btn_name in ((up, "logo_source_up"), (down, "logo_source_down")):
            # selfStyled：主题管理器会遍历子控件重设 QPushButton 样式，
            # 不跳过的话会把这里的尺寸规则冲掉，按钮又变回 90 多像素宽。
            btn.setProperty('selfStyled', True)
            btn.setStyleSheet(
                f"QDialog QPushButton#{btn_name} {{ min-width: 24px; max-width: 24px;"
                " padding: 2px 0px; font-size: 12px; }")
            btn.setFixedWidth(24)
            _fit_button_text_height(btn)
            _defer_fit_button_text_height(btn)
        row_layout.addWidget(num)
        row_layout.addWidget(check, 1)
        row_layout.addWidget(up)
        row_layout.addWidget(down)
        info = {'widget': row, 'key': key, 'check': check,
                'up': up, 'down': down, 'num': num}
        self._rows.append(info)
        self._layout.addWidget(row)
        up.clicked.connect(lambda _=False, r=info: self._move(r, -1))
        down.clicked.connect(lambda _=False, r=info: self._move(r, 1))
        self._sync()

    def _sync(self):
        """刷新序号与首末行的移动按钮可用状态。"""
        for i, info in enumerate(self._rows):
            info['num'].setText(str(i + 1))
            info['up'].setEnabled(i > 0)
            info['down'].setEnabled(i < len(self._rows) - 1)

    def _move(self, info, delta):
        i = self._rows.index(info)
        j = i + delta
        if not 0 <= j < len(self._rows):
            return
        self._rows.insert(j, self._rows.pop(i))
        for info_row in self._rows:
            self._layout.removeWidget(info_row['widget'])
        for info_row in self._rows:
            self._layout.addWidget(info_row['widget'])
        self._sync()
        info['check'].setFocus()

    def ordered_keys(self):
        """当前勾选的来源，按行序（即兜底优先级）返回。"""
        return [r['key'] for r in self._rows if r['check'].isChecked()]

    def reset(self):
        """恢复默认：按固定顺序排列，除规则模板外全部勾选。"""
        by_key = {r['key']: r for r in self._rows}
        self._rows = [by_key[k] for k in self._labels if k in by_key]
        for info in self._rows:
            self._layout.removeWidget(info['widget'])
        for info in self._rows:
            self._layout.addWidget(info['widget'])
            info['check'].setChecked(info['key'] != 'rule')
        self._sync()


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


class SettingsFileOperations:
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

    def _settings_screen(self, dialog):
        """优先用主窗口所在屏幕，避免多显示器下按主屏尺寸计算。"""
        try:
            screen = self.window.screen() if hasattr(self.window, 'screen') else None
        except Exception:
            screen = None
        return screen or dialog.screen()

    def _load_saved_settings_size(self):
        """只在用户手动调整过尺寸时沿用旧值。

        旧版本每次关闭都会保存 1120x740 默认值，不能把它当成用户选择；
        没有手动标记、且正好等于旧默认值的记录直接忽略，交给自动高度。
        """
        cfg = self.window.config
        if not cfg:
            return None
        try:
            width = int(cfg.get_value('UI', 'settings_dialog_width') or 0)
            height = int(cfg.get_value('UI', 'settings_dialog_height') or 0)
        except (TypeError, ValueError):
            return None
        if width <= 0 or height <= 0:
            return None
        manual = str(cfg.get_value('UI', 'settings_dialog_manual_size') or '') == '1'
        if manual:
            return width, height
        from ui import typography
        # 旧版无手动标记的记录可能是自动保存的默认值。同时按当前缩放和
        # 100% 基准值判断，避免换了缩放比例后把旧的 1120x740 误当成手动尺寸。
        legacy_defaults = {(1120, 740), typography.scale_size(1120, 740)}
        if (width, height) in legacy_defaults:
            return None
        # 旧版本保存过的手动尺寸（不是旧默认值）继续沿用
        return width, height

    @staticmethod
    def _settings_page_content_height(page):
        """返回某设置页内容的布局高度；页未构建时返回 0。"""
        if page is None:
            return 0
        scroll = page.findChild(QScrollArea)
        if scroll is None:
            return 0
        content = scroll.widget()
        if content is None:
            return 0
        layout = content.layout()
        if layout is not None:
            layout.activate()
        return content.sizeHint().height()

    def _apply_initial_dialog_size(self, dialog, page=None):
        """初始尺寸：有手动尺寸就沿用，否则按当前页内容算一次合适高度。

        自动高度只决定打开瞬间和切页后的高度；宽度保持 1120 逻辑像素，
        避免窗口在页签之间横向跳动。
        """
        from ui import typography
        from utils.platform_utils import wayland_move

        min_w = max(320, dialog.minimumWidth())
        min_h = max(typography.scale_px(_SETTINGS_AUTO_MIN_HEIGHT),
                    dialog.minimumHeight())
        saved = self._load_saved_settings_size()
        auto = saved is None
        if saved:
            width, height = saved
            dialog._settings_auto_height = False
        else:
            width = typography.scale_px(1120)
            dialog._settings_auto_height = True
            height = 0

        screen = self._settings_screen(dialog)
        available = screen.availableGeometry() if screen is not None else None
        if available is not None:
            # 小屏幕 + 高缩放时最小尺寸也不能超过可用区域
            min_w = min(min_w, int(available.width() * 0.80))
            min_h = min(min_h, int(available.height() * 0.60))
            dialog.setMinimumSize(min_w, min_h)
            max_w = max(min_w, int(available.width() * 0.90))
            # 自动高度不按 80% 留白，按屏幕实际可用高度夹紧；
            # 535 左右的最高页在 544 高的小屏上也能完整放下。
            max_h = max(min_h, available.height() - typography.scale_px(4))
            if auto:
                max_h = min(max_h, max(min_h, typography.scale_px(
                    _SETTINGS_AUTO_MAX_HEIGHT)))
            width = min(max(width, min_w), max_w)
        else:
            width = max(width, min_w)
            max_h = max(min_h, typography.scale_px(_SETTINGS_AUTO_MAX_HEIGHT))

        if auto:
            # 先在目标宽度下摆一次再量内容：网络页的换行和列宽依赖真实宽度，
            # 用 680 的最小宽度量会得到偏小的高度。
            dialog.resize(width, max(min_h, typography.scale_px(740)))
            layout = dialog.layout()
            if layout is not None:
                layout.activate()
            content_h = self._settings_page_content_height(page)
            if content_h <= 0:
                content_h = typography.scale_px(440)
            height = (content_h
                      + typography.scale_px(_SETTINGS_CHROME_HEIGHT)
                      + typography.scale_px(_SETTINGS_AUTO_PAD))
            height = min(max(height, min_h), max_h)
        else:
            height = min(max(height, min_h), max_h)

        dialog.resize(width, height)
        dialog._settings_auto_target = (width, height) if auto else None
        # 阻止 FloatingDialog.showEvent 里的 adjustSize 把窗口缩回 sizeHint
        dialog._centered = True
        if available is not None:
            x = available.x() + (available.width() - width) // 2
            y = available.y() + (available.height() - height) // 2
            wayland_move(dialog, x, y)

    def _adapt_settings_dialog_height(self, dialog, page):
        """切页后把窗口平滑调整到当前页内容高度（仅自动高度模式）。"""
        if not getattr(dialog, '_settings_auto_height', False):
            return
        if not dialog.isVisible():
            return
        from ui import typography

        scroll = page.findChild(QScrollArea) if page is not None else None
        if scroll is None or scroll.widget() is None:
            return
        content_h = self._settings_page_content_height(page)
        if content_h <= 0:
            return

        anim = getattr(dialog, '_settings_height_anim', None)
        running = (anim is not None and
                   anim.state() == QtCore.QAbstractAnimation.State.Running)
        last_target = getattr(dialog, '_settings_auto_target', None)
        if not running and last_target:
            # 用户手动拖过边框后，不要再自动改他的尺寸
            if (abs(dialog.width() - last_target[0]) > 2
                    or abs(dialog.height() - last_target[1]) > 2):
                dialog._settings_auto_height = False
                return

        # 页签栏/页脚/外边距的实际开销，用当前页滚动区反推
        chrome = max(0, dialog.height() - scroll.viewport().height())
        target_h = content_h + chrome + typography.scale_px(_SETTINGS_AUTO_PAD)

        screen = self._settings_screen(dialog)
        available = screen.availableGeometry() if screen is not None else None
        max_h = typography.scale_px(_SETTINGS_AUTO_MAX_HEIGHT)
        if available is not None:
            max_h = min(max_h, max(dialog.minimumHeight(),
                                   available.height() - typography.scale_px(4)))
        target_h = min(max(target_h, dialog.minimumHeight()), max_h)
        # 单次切页的高度变化设上限；确实更高时先长到上限，剩余交给页内滚动
        if target_h > dialog.height():
            target_h = min(target_h, dialog.height()
                           + typography.scale_px(_SETTINGS_AUTO_MAX_STEP))

        if abs(target_h - dialog.height()) <= 2:
            dialog._settings_auto_target = (dialog.width(), dialog.height())
            return

        geo = dialog.geometry()
        x, y = geo.x(), geo.y()
        if available is not None:
            if y + target_h > available.bottom() + 1:
                y = available.bottom() + 1 - target_h
            y = max(y, available.top())
        end_geo = QtCore.QRect(x, y, dialog.width(), target_h)

        if anim is not None:
            anim.stop()
        new_anim = QtCore.QPropertyAnimation(dialog, b"geometry", dialog)
        new_anim.setDuration(_SETTINGS_AUTO_ANIM_MS)
        new_anim.setStartValue(dialog.geometry())
        new_anim.setEndValue(end_geo)
        new_anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)

        def _done(d=dialog, w=dialog.width(), h=target_h):
            d._settings_auto_target = (w, h)

        new_anim.finished.connect(_done)
        dialog._settings_height_anim = new_anim
        dialog._settings_auto_target = (dialog.width(), target_h)
        new_anim.start()

    def _save_settings_dialog_size(self, dialog):
        """只记住用户手动调整后的尺寸，自动高度不写入配置。"""
        cfg = self.window.config
        if not cfg:
            return
        try:
            auto = getattr(dialog, '_settings_auto_height', False)
            target = getattr(dialog, '_settings_auto_target', None)
            if auto:
                anim = getattr(dialog, '_settings_height_anim', None)
                if anim is not None:
                    was_running = (anim.state()
                                   == QtCore.QAbstractAnimation.State.Running)
                    anim.stop()
                    # 关闭时正好在动画中途：先落到目标高度，避免把中间值当成手动尺寸
                    if was_running and target:
                        dialog.resize(target[0], target[1])
                if target and (abs(dialog.width() - target[0]) <= 2
                               and abs(dialog.height() - target[1]) <= 2):
                    return
                # 自动模式下尺寸和目标不一致，说明用户手动改过
            width, height = dialog.width(), dialog.height()
            if width <= 0 or height <= 0:
                return
            flag = str(cfg.get_value('UI', 'settings_dialog_manual_size') or '')
            if (flag == '1'
                    and cfg.get_value('UI', 'settings_dialog_width') == str(width)
                    and cfg.get_value('UI', 'settings_dialog_height') == str(height)):
                return
            cfg.set_value('UI', 'settings_dialog_width', str(width))
            cfg.set_value('UI', 'settings_dialog_height', str(height))
            cfg.set_value('UI', 'settings_dialog_manual_size', '1')
            cfg.save_config()
        except Exception as e:
            logger.debug(f"保存设置窗口尺寸失败: {e}")

    def _create_settings_dialog(self):
        try:
            dialog = FloatingDialog(self.window, stay_on_top=False)
        except TypeError:
            dialog = FloatingDialog(self.window)
        dialog.setWindowTitle(self._tr("subscription_settings_title", "Subscription Settings"))
        from ui import typography
        # 只设一个小的保底最小尺寸；最终最小/初始尺寸在 player_settings 里
        # 按实际屏幕与上次关闭时的尺寸决定。
        min_w, min_h = typography.scale_size(680, 300)
        dialog.setMinimumSize(min_w, min_h)
        dialog.resize(min_w, min_h)
        return dialog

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
            "日志等级只影响日志文件与终端输出，普通使用保持「信息」即可。"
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
            "TLS 校验只作用于播放器；网络超时同时用于播放器与订阅源/EPG 下载。"
        ))
        scope_hint.setWordWrap(True)
        scope_hint.setObjectName("settingsHint")
        scope_hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addRow(scope_hint)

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

    def _build_server_section(self, tr):
        """HTTP 服务：运行状态、认证码、启动/停止、自启动、端口与监听地址。

        原先放在独立对话框里，现并入「网络」页签；配置键沿用
        Server.enabled/port/host/auto_start，老配置无需迁移。
        """
        # 服务模块（Flask 路由等）只在真正需要状态时才导入；设置窗口打开
        # 和切到本页时先显示配置里的地址，状态稍后异步补齐。
        settings = self.window.config.load_server_settings()

        group = self._settings_card(tr("server_settings", "服务设置"))
        layout = self._settings_box(group)

        status_label = QLabel(tr("server_status_loading", "正在读取服务状态…"))
        status_label.setObjectName("server_status_label")
        status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(status_label)

        auto_start_check = QCheckBox(tr("server_auto_start", "启动时自动运行服务"))
        auto_start_check.setObjectName("server_auto_start_check")
        auto_start_check.setChecked(settings.get("auto_start", False))
        layout.addWidget(auto_start_check)

        port_row = QHBoxLayout()
        port_label = QLabel(tr("server_port", "端口:"))
        port_label.setFixedWidth(70)
        port_row.addWidget(port_label)
        port_spin = QSpinBox()
        port_spin.setObjectName("server_port_spin")
        port_spin.setRange(1024, 65535)
        # 端口框保留配置值（起始端口），实际端口见上方状态；避免把顺延后的端口写回配置
        port_spin.setValue(settings.get("port", 8080))
        port_row.addWidget(port_spin, 1)
        layout.addLayout(port_row)

        host_row = QHBoxLayout()
        host_label = QLabel(tr("server_host", "监听地址:"))
        host_label.setFixedWidth(70)
        host_row.addWidget(host_label)
        host_combo = QComboBox()
        host_combo.setObjectName("server_host_combo")
        host_combo.addItem(f"0.0.0.0 ({tr('all_interfaces', '所有接口')})", "0.0.0.0")
        host_combo.addItem(f"127.0.0.1 ({tr('localhost_only', '仅本机')})", "127.0.0.1")
        host_idx = host_combo.findData(settings.get("host", "127.0.0.1"))
        if host_idx >= 0:
            host_combo.setCurrentIndex(host_idx)
        host_row.addWidget(host_combo, 1)
        layout.addLayout(host_row)

        host_hint = QLabel(tr(
            "server_host_hint",
            "仅本机：只有这台电脑能访问；所有接口：同一局域网的其他设备也能访问。"
        ))
        host_hint.setWordWrap(True)
        host_hint.setObjectName("settingsHint")
        host_hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addWidget(host_hint)

        button_row = QHBoxLayout()
        button_row.addStretch()
        toggle_button = QPushButton()
        toggle_button.setObjectName("server_toggle_button")
        toggle_button.setStyleSheet(AppStyles.common_button_style())
        button_row.addWidget(toggle_button)
        layout.addLayout(button_row)

        def _sync_menu_action(is_running):
            action = getattr(self.window, "_server_action", None)
            if action is not None:
                action.setText(tr("server_stop", "停止服务") if is_running
                               else tr("server_start", "启动服务"))

        def _refresh_status():
            from server.app import get_server
            from server.routes import get_auth_token
            server = get_server()
            is_running = server.is_running()
            configured_port = port_spin.value()
            # 运行中显示实际绑定端口：配置端口被占用时会自动顺延
            port = server.port if is_running else configured_port
            token = get_auth_token()
            if is_running:
                text = (
                    f"● {tr('server_running', '服务运行中')}\n"
                    f"  {tr('server_address', '地址')}: http://localhost:{port}\n"
                    f"  {tr('server_auth_token', '认证码')}: {token}"
                )
                if configured_port != port:
                    text += "\n  " + tr(
                        "server_port_shifted", "端口 {requested} 已被占用，已改用 {port}").format(
                        requested=configured_port, port=port)
                status_label.setStyleSheet(AppStyles.settings_status_style('ok'))
            else:
                # 未启动时也显示地址与认证码，方便先配置客户端再启动服务
                text = (
                    f"○ {tr('server_not_running', '服务未运行')}\n"
                    f"  {tr('server_address', '地址')}: http://localhost:{port}\n"
                    f"  {tr('server_auth_token', '认证码')}: {token}"
                )
                status_label.setStyleSheet(AppStyles.settings_status_style('idle'))
            status_label.setText(text)
            toggle_button.setText(tr("server_stop", "停止服务") if is_running
                                  else tr("server_start", "启动服务"))
            _sync_menu_action(is_running)

        def _on_toggle():
            try:
                from server.app import get_server, start_server, stop_server, set_main_window
                from server.routes import get_auth_token
                set_main_window(self.window)
                server = get_server()
                if server.is_running():
                    stop_server()
                    self.window.status_bar_show_message(tr("server_stopped", "服务已停止"), 3000)
                    _refresh_status()
                    return
                requested_port = port_spin.value()
                server = start_server(host=host_combo.currentData(), port=requested_port)
                if not (server is not None and server.wait_started(2.0)):
                    err = getattr(server, "start_error", "") if server is not None else ""
                    self.window.status_bar_show_message(
                        tr("server_start_failed", "服务启动失败") + (f": {err}" if err else ""), 8000)
                    logger.error(f"启动服务失败: {err or '端口未绑定成功'}")
                    _refresh_status()
                    return
                actual_port = server.port
                msg = (tr("server_started", "服务已启动") + f" http://localhost:{actual_port}  " +
                       tr("server_auth_token", "认证码") + f": {get_auth_token()}")
                if requested_port != actual_port:
                    msg += "  " + tr(
                        "server_port_shifted", "端口 {requested} 已被占用，已改用 {port}").format(
                        requested=requested_port, port=actual_port)
                self.window.status_bar_show_message(msg, 10000)
                logger.info(f"HTTP 服务器已启动: http://localhost:{actual_port}")
                _refresh_status()
            except Exception as e:
                logger.error(f"切换服务失败: {e}")
                _refresh_status()

        toggle_button.clicked.connect(_on_toggle)
        # 首屏绘制后再导入服务模块并读取状态，避免点击页签时同步等待 Flask 初始化
        QTimer.singleShot(0, _refresh_status)

        return group

    def _build_sync_section(self, tr):
        """局域网同步：开关、设备名、本机端口、已配对设备与配对入口。

        配对是「对方点一下允许」：本机输入对方 IP 发起请求，对方弹出的对话框
        里核对 6 位验证码后点允许即可；之后不再需要每次输入 PIN。
        """
        # 同步客户端的导入较重（网络/加密依赖），只在真正点击配对时再加载。
        from services.sync_service import get_sync_service

        settings = self.window.config.load_sync_settings()
        manager = get_sync_service()

        container = QWidget()
        # 两列卡片：左「本机与状态」、右「设备与配对」，两列各自内部滚动，
        # 不再把所有内容竖向堆成一长条。
        page_layout = QVBoxLayout(container)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)
        outer = QHBoxLayout()
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        page_layout.addLayout(outer)
        # 卡片按自身内容高度停在顶部，不被滚动区拉成一整屏的空白卡片
        page_layout.addStretch(1)

        group = self._settings_card(tr("lan_sync_local_status", "本机与状态"))
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 0, 8, 2)
        layout.setSpacing(6)

        enable_check = QCheckBox(tr("lan_sync_enable", "在本机开启局域网同步"))
        enable_check.setObjectName("sync_enable_check")
        enable_check.setChecked(bool(settings.get("enabled")))
        layout.addWidget(enable_check)

        form = self._settings_form()
        form.setContentsMargins(0, 0, 0, 0)
        name_edit = QLineEdit(settings.get("device_name") or "")
        name_edit.setObjectName("sync_device_name_edit")
        name_edit.setPlaceholderText(tr("lan_sync_name_hint", "留空使用计算机名"))
        form.addRow(QLabel(tr("lan_sync_device_name", "设备名称")), name_edit)

        port_spin = QSpinBox()
        port_spin.setObjectName("sync_port_spin")
        port_spin.setRange(1024, 65535)
        port_spin.setValue(int(settings.get("port") or 8787))
        port_spin.setFixedWidth(self._sx(110))
        form.addRow(QLabel(tr("lan_sync_port", "本机端口")), port_spin)
        layout.addLayout(form)

        status_label = QLabel()
        status_label.setObjectName("sync_status_label")
        status_label.setWordWrap(True)
        status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(status_label)

        conflicts_label = QLabel(tr(
            "lan_sync_conflicts",
            "最近冲突（同一字段被多台设备同时修改时按较新操作保留）："))
        conflicts_label.setWordWrap(True)
        conflicts_label.setObjectName("settingsHint")
        conflicts_label.setStyleSheet(AppStyles.settings_hint_style())
        layout.addWidget(conflicts_label)
        conflict_list = QListWidget()
        conflict_list.setObjectName("sync_conflict_list")
        conflict_list.setFixedHeight(self._sx(56))
        conflict_list.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        conflict_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(conflict_list)

        button_row = QHBoxLayout()
        sync_button = QPushButton(tr("lan_sync_now", "立即同步"))
        sync_button.setObjectName("sync_now_button")
        sync_button.setStyleSheet(AppStyles.common_button_style())
        unpair_button = QPushButton(tr("lan_sync_unpair", "取消配对"))
        unpair_button.setObjectName("sync_unpair_button")
        unpair_button.setStyleSheet(AppStyles.common_button_style())
        button_row.addWidget(sync_button)
        button_row.addWidget(unpair_button)
        button_row.addStretch(1)
        layout.addLayout(button_row)

        hint = QLabel(tr(
            "lan_sync_hint",
            "只在本机局域网生效，不经过互联网；同网段设备会自动发现，也可输入 IP 配对。"
            "配对后收藏与订阅源双向同步，启用状态一起同步。"))
        hint.setWordWrap(True)
        hint.setObjectName("settingsHint")
        hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addWidget(hint)
        outer.addWidget(group, 1)

        peers_group = self._settings_card(tr("lan_sync_peers", "已配对设备"))
        peers_layout = QVBoxLayout(peers_group)
        peers_layout.setContentsMargins(8, 0, 8, 2)
        peers_layout.setSpacing(6)
        peer_list = QListWidget()
        peer_list.setObjectName("sync_peer_list")
        peer_list.setFixedHeight(self._sx(100))
        peer_list.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        peer_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        peers_layout.addWidget(peer_list)

        discovered_label = QLabel(tr(
            "lan_sync_discovered", "同一局域网内自动发现（选中后点配对）："))
        discovered_label.setWordWrap(True)
        peers_layout.addWidget(discovered_label)
        discovered_list = QListWidget()
        discovered_list.setObjectName("sync_discovered_list")
        discovered_list.setFixedHeight(self._sx(78))
        discovered_list.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        discovered_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        peers_layout.addWidget(discovered_list)
        discovered_row = QHBoxLayout()
        discovered_row.addStretch()
        pair_discovered_button = QPushButton(
            tr("lan_sync_pair_selected", "配对选中设备"))
        pair_discovered_button.setObjectName("sync_pair_discovered_button")
        pair_discovered_button.setStyleSheet(AppStyles.common_button_style())
        discovered_row.addWidget(pair_discovered_button)
        peers_layout.addLayout(discovered_row)

        add_row = QHBoxLayout()
        ip_edit = QLineEdit()
        ip_edit.setObjectName("sync_peer_address_edit")
        ip_edit.setPlaceholderText(tr(
            "lan_sync_peer_hint", "对方设备 IP，例如 192.168.1.20 或 192.168.1.20:8787"))
        add_row.addWidget(ip_edit, 1)
        pair_button = QPushButton(tr("lan_sync_pair", "配对新设备"))
        pair_button.setObjectName("sync_pair_button")
        pair_button.setStyleSheet(AppStyles.common_button_style())
        add_row.addWidget(pair_button)
        peers_layout.addLayout(add_row)
        outer.addWidget(peers_group, 1)

        def refresh_peers():
            peer_list.clear()
            if manager is None:
                return
            for peer in manager.list_peers():
                name = peer.get("name") or tr("lan_sync_unnamed", "未命名设备")
                address = f"{peer.get('host') or ''}:{peer.get('port') or ''}"
                last = peer.get("last_sync") or tr("lan_sync_never", "尚未同步")
                item = QListWidgetItem(f"{name}  ·  {address}  ·  {last}")
                item.setData(Qt.ItemDataRole.UserRole, peer.get("device_id"))
                if peer.get("last_error"):
                    item.setToolTip(str(peer.get("last_error")))
                peer_list.addItem(item)

        def refresh_discovered():
            if manager is None or not manager.is_running():
                discovered_list.clear()
                return
            paired_ids = {peer.get("device_id") for peer in manager.list_peers()}
            devices = manager.list_discovered()
            signature = tuple(
                (device.get("device_id"), device.get("name"), device.get("host"),
                 device.get("port"), device.get("device_id") in paired_ids)
                for device in devices)
            if signature == getattr(discovered_list, "_last_signature", None):
                return
            discovered_list._last_signature = signature

            current = discovered_list.currentItem()
            selected_id = (current.data(Qt.ItemDataRole.UserRole) or {}).get(
                "device_id") if current is not None else None
            discovered_list.clear()
            for device in devices:
                name = device.get("name") or tr("lan_sync_unnamed", "未命名设备")
                address = f"{device.get('host') or ''}:{device.get('port') or ''}"
                suffix = (tr("lan_sync_already_paired", " · 已配对")
                          if device.get("device_id") in paired_ids else "")
                item = QListWidgetItem(f"{name}  ·  {address}{suffix}")
                item.setData(Qt.ItemDataRole.UserRole, dict(device))
                discovered_list.addItem(item)
                # 每秒刷新时保留用户当前选中项，避免点选后又被清空
                if device.get("device_id") == selected_id:
                    discovered_list.setCurrentItem(item)

        def refresh_conflicts():
            conflict_list.clear()
            if manager is None:
                return
            try:
                entries = manager.list_conflicts(5)
            except Exception as exc:  # noqa: BLE001
                logger.debug(f"读取同步冲突记录失败: {exc}")
                return
            from services.lan_sync.conflicts import format_conflict
            for entry in entries:
                try:
                    text = format_conflict(entry)
                except Exception:  # noqa: BLE001
                    text = str(entry)
                item = QListWidgetItem(text)
                item.setToolTip(str(entry.get("created_at") or ""))
                conflict_list.addItem(item)

        def refresh_status():
            if manager is None:
                status_label.setText(tr("lan_sync_unavailable", "同步服务不可用"))
                status_label.setStyleSheet(AppStyles.settings_status_style('error'))
                return
            status = manager.status()
            if status.get("running"):
                text = (
                    f"● {tr('lan_sync_running', '同步已开启')}  "
                    f"{tr('lan_sync_port_actual', '端口')}: {status.get('port')}  "
                    f"{tr('lan_sync_peer_count', '已配对')}: {status.get('peers', 0)}  "
                    f"{tr('lan_sync_discovered_count', '发现')}: {status.get('discovered', 0)}"
                )
                if status.get("last_sync"):
                    text += f"\n{tr('lan_sync_last', '最近同步')}: {status.get('last_sync')}"
                last_applied = int(status.get("last_applied") or 0)
                if last_applied:
                    text += f"  {tr('lan_sync_last_applied', '写回')}: {last_applied}"
                text += f"  {tr('lan_sync_conflicts_count', '冲突')}: {status.get('conflicts', 0)}"
                if status.get("syncing"):
                    text += f"  ({tr('lan_sync_syncing', '同步中…')})"
                if status.get("last_error"):
                    text += f"\n{tr('lan_sync_error', '异常')}: {status.get('last_error')}"
                status_label.setStyleSheet(AppStyles.settings_status_style(
                    'error' if status.get("last_error") else 'ok'))
            else:
                text = f"○ {tr('lan_sync_stopped', '同步未开启')}"
                if getattr(manager, "start_error", ""):
                    text += f"\n{tr('lan_sync_start_failed', '启动失败')}: {manager.start_error}"
                status_label.setStyleSheet(AppStyles.settings_status_style(
                    'error' if getattr(manager, "start_error", "") else 'idle'))
            status_label.setText(text)

        def _on_sync_now():
            if manager is None:
                return
            if not manager.is_running():
                self.window.status_bar_show_message(
                    tr("lan_sync_need_enable", "请先勾选开启并保存设置"), 5000)
                return
            manager.request_sync()
            self.window.status_bar_show_message(tr("lan_sync_triggered", "已触发同步"), 3000)

        def _on_unpair():
            if manager is None:
                return
            item = peer_list.currentItem()
            if item is None:
                return
            device_id = item.data(Qt.ItemDataRole.UserRole)
            if not device_id:
                return
            if QMessageBox.question(
                    self.window, tr("lan_sync_unpair", "取消配对"),
                    tr("lan_sync_unpair_confirm", "确定删除这台设备的配对？对方将无法再同步。"),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            manager.remove_peer(device_id)
            refresh_peers()
            refresh_status()

        def _begin_pair(host, port):
            if manager is None:
                return
            if not enable_check.isChecked():
                QMessageBox.information(self.window, tr("lan_sync_pair", "配对新设备"),
                                        tr("lan_sync_need_enable", "请先勾选开启并保存设置"))
                return
            if not manager.is_running():
                QMessageBox.information(
                    self.window, tr("lan_sync_pair", "配对新设备"),
                    tr("lan_sync_need_save", "请先点「保存」启动本机同步服务，再配对。"))
                return
            pair_button.setEnabled(False)
            pair_discovered_button.setEnabled(False)
            waiting_code = {'sas': ''}

            def _on_waiting(_hello, sas):
                waiting_code['sas'] = sas

            # 发起配对，并在等待对方确认期间展示 6 位验证码（双方应一致）
            try:
                future = manager.pair_async(host, port, on_waiting=_on_waiting)
            except Exception as exc:  # noqa: BLE001
                pair_button.setEnabled(True)
                pair_discovered_button.setEnabled(True)
                QMessageBox.warning(self.window, tr("lan_sync_pair", "配对新设备"), str(exc))
                return

            status_label.setText(tr(
                "lan_sync_waiting", "已向 {addr} 发送配对请求，请在对方设备上点「允许」。").format(
                addr=f"{host}:{port}"))
            poll = QTimer(container)
            poll.setInterval(300)

            def _check():
                if not future.done():
                    if waiting_code['sas']:
                        status_label.setText(tr(
                            "lan_sync_code",
                            "验证码 {sas}：请确认与对方屏幕一致，再由对方点「允许」。").format(
                            sas=waiting_code['sas']))
                    return
                poll.stop()
                pair_button.setEnabled(True)
                pair_discovered_button.setEnabled(True)
                try:
                    peer = future.result()
                except Exception as exc:  # noqa: BLE001
                    QMessageBox.warning(
                        self.window, tr("lan_sync_pair", "配对新设备"),
                        f"{tr('lan_sync_pair_failed', '配对失败')}: {exc}")
                else:
                    QMessageBox.information(
                        self.window, tr("lan_sync_pair", "配对新设备"),
                        tr("lan_sync_pair_ok", "已与「{name}」配对，收藏与订阅源会自动同步。").format(
                            name=peer.get("name") or str(peer.get("device_id", ""))[:8]))
                refresh_peers()
                refresh_discovered()
                refresh_status()

            poll.timeout.connect(_check)
            poll.start()

        def _on_pair():
            if manager is None:
                return
            from services.lan_sync.client import SyncError, parse_peer_address
            try:
                host, port = parse_peer_address(ip_edit.text(), 8787)
            except SyncError as exc:
                QMessageBox.warning(self.window, tr("lan_sync_pair", "配对新设备"), str(exc))
                return
            _begin_pair(host, port)

        def _on_pair_discovered():
            item = discovered_list.currentItem()
            if item is None:
                return
            device = item.data(Qt.ItemDataRole.UserRole) or {}
            device_id = device.get("device_id")
            if manager is None or not device_id:
                return
            if any(peer.get("device_id") == device_id for peer in manager.list_peers()):
                QMessageBox.information(
                    self.window, tr("lan_sync_pair", "配对新设备"),
                    tr("lan_sync_already_paired_hint", "这台设备已经配对，无需重复操作。"))
                return
            try:
                port = int(device.get("port") or 8787)
            except (TypeError, ValueError):
                port = 8787
            _begin_pair(str(device.get("host") or ""), port)

        pair_button.clicked.connect(_on_pair)
        pair_discovered_button.clicked.connect(_on_pair_discovered)
        sync_button.clicked.connect(_on_sync_now)
        unpair_button.clicked.connect(_on_unpair)

        timer = QTimer(container)
        timer.setInterval(1000)
        timer.timeout.connect(refresh_status)
        timer.timeout.connect(refresh_discovered)
        timer.timeout.connect(refresh_conflicts)
        timer.start()
        refresh_peers()
        refresh_discovered()
        refresh_conflicts()
        refresh_status()
        return container

    def _build_protocol_groups(self, tr, playback_settings):
        """回放协议相关分组。

        拆成「基础 / 高级视频 / 缓存与探测覆盖」三个分组，设置页按列排布，
        常用分辨率下一屏放下；返回三个 QGroupBox。
        """
        basic = self._settings_card(tr("protocol_settings", "Protocol Settings"))
        layout = self._settings_form(basic)

        rtsp_transport_combo = QComboBox()
        rtsp_transport_combo.setObjectName("rtsp_transport_combo")
        for display, value in [("TCP", "tcp"), ("UDP", "udp"), ("LAVF", "lavf")]:
            rtsp_transport_combo.addItem(display, value)
        rtsp_value = playback_settings.get('rtsp_transport', 'tcp')
        for i in range(rtsp_transport_combo.count()):
            if rtsp_transport_combo.itemData(i) == rtsp_value:
                rtsp_transport_combo.setCurrentIndex(i)
                break
        layout.addRow(self._form_label(tr("rtsp_transport_colon", "RTSP Transport:")),
                      rtsp_transport_combo)

        hwdec_combo = QComboBox()
        hwdec_combo.setObjectName("hwdec_combo")
        # 兼容旧配置：bool True→auto-copy，False→no；新配置直接用字符串
        hwdec_raw = playback_settings.get('hwdec', 'auto-copy')
        if isinstance(hwdec_raw, bool):
            hwdec_value = 'auto-copy' if hwdec_raw else 'no'
        else:
            hwdec_value = str(hwdec_raw) if hwdec_raw in ('auto', 'auto-copy', 'no') else 'auto-copy'
        hwdec_items = [
            (tr("hwdec_auto_copy", "HW Copy-back (filters)"), 'auto-copy'),
            (tr("hwdec_auto", "HW Native (fastest)"), 'auto'),
            (tr("hwdec_no", "Software"), 'no'),
        ]
        for display, value in hwdec_items:
            hwdec_combo.addItem(display, value)
        for i in range(hwdec_combo.count()):
            if hwdec_combo.itemData(i) == hwdec_value:
                hwdec_combo.setCurrentIndex(i)
                break
        layout.addRow(self._form_label(tr("hwdec_label", "Hardware Decoding")), hwdec_combo)

        passthrough_combo = QComboBox()
        passthrough_combo.setObjectName("audio_passthrough_combo")
        passthrough_items = [
            ('never', tr("passthrough_never", "Never (Decode)")),
            ('spdif_only', tr("passthrough_spdif", "SPDIF (AC3/EAC3/DTS)")),
            ('hd_codecs', tr("passthrough_hd", "HD + Core (AC3/EAC3/DTS/DTS-HD/TrueHD)")),
            ('lossless', tr("passthrough_lossless", "Lossless (TrueHD/DTS-HD)")),
            ('all', tr("passthrough_all", "All supported (incl. DSD)")),
        ]
        current_passthrough = playback_settings.get('audio_passthrough', 'never')
        selected_pt_idx = 0
        for i, (val, label) in enumerate(passthrough_items):
            passthrough_combo.addItem(label, val)
            if val == current_passthrough:
                selected_pt_idx = i
        passthrough_combo.setCurrentIndex(selected_pt_idx)
        layout.addRow(self._form_label(tr("audio_passthrough_colon", "Audio Pass-through:")),
                      passthrough_combo)

        hdr_combo = QComboBox()
        hdr_combo.setObjectName("hdr_output_mode_combo")
        hdr_items = [
            ('disable', tr("hdr_disable", "Force SDR (no highlight compression)")),
            ('tonemap', tr("hdr_tonemap", "Tone Map to SDR")),
            ('passthrough', tr("hdr_passthrough", "Passthrough (source metadata, requires system HDR)")),
        ]
        from services.mpv_hdr import normalize_hdr_mode
        current_hdr = normalize_hdr_mode(playback_settings.get('hdr_output_mode', 'disable'))
        selected_hdr_idx = 0
        for i, (val, label) in enumerate(hdr_items):
            hdr_combo.addItem(label, val)
            if val == current_hdr:
                selected_hdr_idx = i
        hdr_combo.setCurrentIndex(selected_hdr_idx)
        layout.addRow(self._form_label(tr("hdr_output_mode_colon", "HDR Output:")), hdr_combo)

        # HLG 自动推断：默认“自动”，只有“传递函数缺失 + BT.2020 原色/矩阵”的流才生效。
        # 8 位近似档只是估算，必须在界面上把代价说清楚；“不推断”留给排障。
        hlg_infer_combo = QComboBox()
        hlg_infer_combo.setObjectName("hlg_infer_mode_combo")
        hlg_infer_items = [
            ('auto', tr("hlg_infer_auto", "Automatic (default)")),
            ('compat', tr("hlg_infer_compat", "8-bit approximate")),
            ('never', tr("hlg_infer_never", "Never (troubleshooting)")),
        ]
        from utils.color_tags import normalize_hlg_infer_mode
        current_infer = normalize_hlg_infer_mode(
            playback_settings.get('hlg_infer_mode', 'auto'))
        selected_infer_idx = 0
        for i, (val, label) in enumerate(hlg_infer_items):
            hlg_infer_combo.addItem(label, val)
            if val == current_infer:
                selected_infer_idx = i
        hlg_infer_combo.setCurrentIndex(selected_infer_idx)
        layout.addRow(self._form_label(tr("hlg_infer_colon", "HLG Inference:")),
                      hlg_infer_combo)
        hlg_infer_hint = QLabel(tr(
            "hlg_infer_hint",
            "部分 IPTV 4K 组播流没有声明传递函数，会被当成 SDR 解码导致整片发白。"
            "默认仅在“传递函数缺失 + BT.2020 原色 + BT.2020 NCL 矩阵 + 位深大于 8”"
            "同时成立时才按 HLG 处理，并标注为“HLG（IPTV 推断）”。"
            "“8 位近似”也接受运营商转成 NV12/YUV420P 的流（只是近似，暗部可能有轻微色带）；"
            "“不推断”只用于排障，选它不会改变任何画面。也可以只对单个频道设置。"
        ))
        hlg_infer_hint.setWordWrap(True)
        hlg_infer_hint.setObjectName("settingsHint")
        hlg_infer_hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addRow(hlg_infer_hint)

        # HLG 目标峰值：紧挨 HDR 输出，自动取面板峰值，也可手动指定
        # 面板峰值探测会走 DXGI/注册表，延后到页签显示后再做，
        # 避免构建播放设置页时卡住首屏。
        panel_peak = None

        hlg_peak_combo = QComboBox()
        hlg_peak_combo.setObjectName("hlg_peak_mode_combo")
        hlg_peak_combo.addItem(tr("hlg_peak_auto", "自动（面板峰值）"), "auto")
        hlg_peak_combo.addItem(tr("hlg_peak_manual", "手动指定"), "manual")
        hlg_peak_spin = QSpinBox()
        hlg_peak_spin.setObjectName("hlg_peak_spin")
        hlg_peak_spin.setRange(100, 10000)
        hlg_peak_spin.setSingleStep(50)
        hlg_peak_spin.setSuffix(" nit")
        try:
            manual_peak = int(playback_settings.get('hlg_target_peak', 0) or 0)
        except (TypeError, ValueError):
            manual_peak = 0
        hlg_peak_spin.setValue(manual_peak if manual_peak > 0 else 700)
        hlg_peak_combo.setCurrentIndex(1 if manual_peak > 0 else 0)

        hlg_state = QLabel()
        hlg_state.setObjectName("hlg_peak_state_label")

        def _hlg_effective_text():
            if hlg_peak_combo.currentData() == 'manual':
                return tr("hlg_peak_effective_manual", "手动")
            return tr("hlg_peak_effective_auto", "自动")

        def _sync_hlg_peak():
            is_manual = hlg_peak_combo.currentData() == 'manual'
            hlg_peak_spin.setEnabled(is_manual)
            # 自动档把探测到的面板峰值显示在数字框里，旁边只留「自动」，
            # 一行放得下，不会被挤成半截。
            if not is_manual and panel_peak and panel_peak > 0:
                hlg_peak_spin.blockSignals(True)
                hlg_peak_spin.setValue(int(round(panel_peak)))
                hlg_peak_spin.blockSignals(False)
            hlg_state.setText(_hlg_effective_text())

        hlg_peak_combo.currentIndexChanged.connect(lambda _=0: _sync_hlg_peak())
        hlg_peak_spin.valueChanged.connect(lambda _=0: _sync_hlg_peak())
        _sync_hlg_peak()

        def _probe_panel_peak():
            nonlocal panel_peak
            try:
                from utils.hdr_detect import get_windows_display_peak_luminance
                panel_peak = get_windows_display_peak_luminance()
            except Exception:
                panel_peak = None
            _sync_hlg_peak()

        QTimer.singleShot(0, _probe_panel_peak)

        hlg_row = QHBoxLayout()
        hlg_row.setContentsMargins(0, 0, 0, 0)
        hlg_row.setSpacing(8)
        hlg_row.addWidget(hlg_peak_combo)
        hlg_row.addWidget(hlg_peak_spin)
        hlg_row.addWidget(hlg_state)
        hlg_row.addStretch()
        layout.addRow(self._form_label(tr("hlg_peak_mode_colon", "HLG峰值亮度:")), hlg_row)
        for combo in (rtsp_transport_combo, hwdec_combo, passthrough_combo, hdr_combo,
                      hlg_peak_combo, hlg_infer_combo):
            self._shrink_combo(combo)
        # 模式下拉与数字框给足固定宽度，避免被同一行的说明文字挤成一条缝
        hlg_peak_combo.setProperty('settingsMinWidth', 110)
        hlg_peak_spin.setFixedWidth(self._sx(120))

        advanced = self._settings_card(tr("protocol_advanced_settings", "高级视频参数"))
        layout = self._settings_form(advanced)

        # ---- 高级参数：视频输出 / 视频同步 / 丢帧策略 / 缓存 override ----
        # 这些参数原仅由播放器内部按 HDR 模式和流类型自动推导；PC 端开放给用户
        # 自定义。'auto' 保留原自动推导行为（推荐），手动选择会覆盖自动值。
        vo_combo = QComboBox()
        vo_combo.setObjectName("vo_combo")
        # 与播放侧的 vo 白名单共用同一份来源，避免两边漂移：
        # 只有 macOS 创建了 render context，libmpv 只在 macOS 提供；
        # direct3d 只在 Windows 提供；Linux/Windows 选到 libmpv 会黑屏。
        from services.mpv_playback import allowed_vo_values
        vo_labels = {
            'auto': tr("vo_auto", "Auto (Recommended - derive from HDR mode)"),
            'gpu': tr("vo_gpu", "gpu (Default cross-platform VO)"),
            'gpu-next': tr("vo_gpu_next", "gpu-next (Next-gen, HDR passthrough/scRGB)"),
            'libmpv': tr("vo_libmpv", "libmpv (Render API, macOS default)"),
            'direct3d': tr("vo_direct3d", "direct3d (Windows legacy VO)"),
        }
        vo_items = [(value, vo_labels[value]) for value in allowed_vo_values()]
        current_vo = str(playback_settings.get('vo', 'auto')).lower()
        selected_vo_idx = 0
        for i, (val, label) in enumerate(vo_items):
            vo_combo.addItem(label, val)
            if val == current_vo:
                selected_vo_idx = i
        vo_combo.setCurrentIndex(selected_vo_idx)
        self._add_form_row_with_desc(
            layout,
            tr("vo_label", "Video Output (vo):"),
            vo_combo,
            tr("vo_desc",
               "Selects the video output. 'Auto' derives vo from HDR mode (gpu/gpu-next). "
               "On macOS, vo is always forced to libmpv (mpv v0.41+ no longer supports wid embedding). "
               "gpu-next is required for HDR passthrough/scRGB on Windows. "
               "Changes take effect only after restarting the app.")
        )

        vsync_combo = QComboBox()
        vsync_combo.setObjectName("video_sync_combo")
        vsync_items = [
            ('audio', tr("vsync_audio", "audio (Default, sync to audio clock)")),
            ('display-resample', tr("vsync_display_resample", "display-resample (Resample audio to display)")),
            ('display-tempo', tr("vsync_display_tempo", "display-tempo (Tempo-scale audio)")),
            ('display-desync', tr("vsync_display_desync", "display-desync (No sync, may drop/dup)")),
            ('desync', tr("vsync_desync", "desync (Completely asynchronous)")),
        ]
        current_vsync = str(playback_settings.get('video_sync', 'audio')).lower()
        selected_vsync_idx = 0
        for i, (val, label) in enumerate(vsync_items):
            vsync_combo.addItem(label, val)
            if val == current_vsync:
                selected_vsync_idx = i
        vsync_combo.setCurrentIndex(selected_vsync_idx)
        self._add_form_row_with_desc(
            layout,
            tr("video_sync_label", "Video Sync (video-sync):"),
            vsync_combo,
            tr("video_sync_desc",
               "A/V sync timing reference. 'audio' is the safest default. "
               "'display-resample'/'display-tempo' sync to display refresh rate (smoother but may pitch-shift audio).")
        )

        framedrop_combo = QComboBox()
        framedrop_combo.setObjectName("framedrop_combo")
        fd_items = [
            ('vo', tr("framedrop_vo", "vo (Default, drop when VO is slow)")),
            ('decoder', tr("framedrop_decoder", "decoder (Drop at decoder, lower CPU)")),
            ('decoder+vo', tr("framedrop_decoder_vo", "decoder+vo (Drop at both stages)")),
            ('no', tr("framedrop_no", "no (Never drop, testing only)")),
        ]
        current_fd = str(playback_settings.get('framedrop', 'vo')).lower()
        selected_fd_idx = 0
        for i, (val, label) in enumerate(fd_items):
            framedrop_combo.addItem(label, val)
            if val == current_fd:
                selected_fd_idx = i
        framedrop_combo.setCurrentIndex(selected_fd_idx)
        self._add_form_row_with_desc(
            layout,
            tr("framedrop_label", "Framedrop (framedrop):"),
            framedrop_combo,
            tr("framedrop_desc",
               "Frame dropping strategy when video output falls behind. "
               "'vo' drops only at output stage (keeps decode quality). "
               "'decoder' drops earlier (saves CPU on weak machines).")
        )

        # 反交错：隔行扫描视频（有些频道有横纹）的反交错处理
        deinterlace_combo = QComboBox()
        deinterlace_combo.setObjectName("deinterlace_combo")
        di_items = [
            ('no', tr("deinterlace_no", "Off (No deinterlacing)")),
            ('auto', tr("deinterlace_auto", "Auto (detect interlaced frames)")),
        ]
        current_di = str(playback_settings.get('deinterlace', 'no')).lower()
        if current_di == 'yes':
            current_di = 'auto'
        selected_di_idx = 0
        for i, (val, label) in enumerate(di_items):
            deinterlace_combo.addItem(label, val)
            if val == current_di:
                selected_di_idx = i
        deinterlace_combo.setCurrentIndex(selected_di_idx)
        self._add_form_row_with_desc(
            layout,
            tr("deinterlace_label", "Deinterlace:"),
            deinterlace_combo,
            tr("deinterlace_desc",
               "Deinterlacing for interlaced video. 'Auto' lets mpv/FFmpeg detect interlaced "
               "frames and only then insert the deinterlace filter, so progressive sources pay "
               "no filtering cost. With native hardware decoding the filter may not be insertable; "
               "switch hardware decoding to copy-back (or software) if combing remains.")
        )

        # 缓存 override：留空或 0 表示保持播放器内部动态计算值（按流类型/HDR/分辨率自适应）
        for combo in (vo_combo, vsync_combo, framedrop_combo, deinterlace_combo):
            self._shrink_combo(combo)
        cache = self._settings_card(tr("protocol_cache_settings", "缓存与探测覆盖"))
        layout = self._settings_form(cache)

        cache_secs_edit = QLineEdit()
        cache_secs_edit.setObjectName("cache_secs_override_edit")
        cache_secs_edit.setPlaceholderText(
            tr("cache_secs_override_placeholder", "0 = auto (derived from stream type)")
        )
        cache_secs_val = playback_settings.get('cache_secs_override', 0)
        try:
            cache_secs_val = int(float(cache_secs_val))
        except (TypeError, ValueError):
            cache_secs_val = 0
        if cache_secs_val > 0:
            cache_secs_edit.setText(str(cache_secs_val))
        self._add_form_row_with_desc(
            layout,
            tr("cache_secs_override_label", "Cache Seconds (cache-secs):"),
            cache_secs_edit,
            tr("cache_secs_override_desc",
               "Overrides the demuxer cache duration in seconds. Leave 0 to keep "
               "the auto value (e.g. 3600s for live, 180s for Blu-ray, dynamically adjusted by resolution).")
        )

        demuxer_max_edit = QLineEdit()
        demuxer_max_edit.setObjectName("demuxer_max_bytes_override_edit")
        demuxer_max_edit.setPlaceholderText(
            tr("demuxer_max_bytes_override_placeholder", "0 = auto (MiB, derived from cache-secs)")
        )
        demuxer_max_val = playback_settings.get('demuxer_max_bytes_mib_override', 0)
        try:
            demuxer_max_val = int(float(demuxer_max_val))
        except (TypeError, ValueError):
            demuxer_max_val = 0
        if demuxer_max_val > 0:
            demuxer_max_edit.setText(str(demuxer_max_val))
        self._add_form_row_with_desc(
            layout,
            tr("demuxer_max_bytes_override_label", "Demuxer Max Bytes (MiB):"),
            demuxer_max_edit,
            tr("demuxer_max_bytes_override_desc",
               "Overrides the demuxer forward cache size in MiB. Leave 0 to keep "
               "the auto value (scales with cache-secs, capped at 4096MiB).")
        )

        readahead_edit = QLineEdit()
        readahead_edit.setObjectName("demuxer_readahead_secs_override_edit")
        readahead_edit.setPlaceholderText(
            tr("demuxer_readahead_secs_override_placeholder", "0 = auto (per stream type: HLS=120s, TS=300s, ...)")
        )
        readahead_val = playback_settings.get('demuxer_readahead_secs_override', 0)
        try:
            readahead_val = int(float(readahead_val))
        except (TypeError, ValueError):
            readahead_val = 0
        if readahead_val > 0:
            readahead_edit.setText(str(readahead_val))
        self._add_form_row_with_desc(
            layout,
            tr("demuxer_readahead_secs_override_label", "Demuxer Readahead (s):"),
            readahead_edit,
            tr("demuxer_readahead_secs_override_desc",
               "Overrides the demuxer readahead in seconds. Leave 0 to keep "
               "the auto value (120s for HLS/HTTP, 300s for TS, 30s for network drives, etc.).")
        )

        # probesize / analyzeduration 覆盖
        probesize_edit = QLineEdit()
        probesize_edit.setObjectName("probesize_override_edit")
        probesize_edit.setPlaceholderText(
            tr("probesize_override_placeholder", "0 = auto (5MB for live, 2MB for FCC, ...)")
        )
        probesize_val = playback_settings.get('probesize_override', 0)
        try:
            probesize_val = int(float(probesize_val))
        except (TypeError, ValueError):
            probesize_val = 0
        if probesize_val > 0:
            probesize_edit.setText(str(probesize_val))
        self._add_form_row_with_desc(
            layout,
            tr("probesize_override_label", "Probesize (bytes):"),
            probesize_edit,
            tr("probesize_override_desc",
               "Overrides the demuxer probe size in bytes. Leave 0 for auto "
               "(5MB for live streams, 2MB for FCC). Increase if streams "
               "fail to load with 'unspecified pixel format' warnings.")
        )

        analyzeduration_edit = QLineEdit()
        analyzeduration_edit.setObjectName("analyzeduration_override_edit")
        analyzeduration_edit.setPlaceholderText(
            tr("analyzeduration_override_placeholder", "0 = auto (5s for live, 2s for FCC, ...)")
        )
        analyzeduration_val = playback_settings.get('analyzeduration_override', 0)
        try:
            analyzeduration_val = float(analyzeduration_val)
        except (TypeError, ValueError):
            analyzeduration_val = 0
        if analyzeduration_val > 0:
            analyzeduration_edit.setText(str(analyzeduration_val))
        self._add_form_row_with_desc(
            layout,
            tr("analyzeduration_override_label", "Analyzeduration (seconds):"),
            analyzeduration_edit,
            tr("analyzeduration_override_desc",
               "Overrides the demuxer analysis duration in seconds. Leave 0 for auto "
               "(5s for live, 2s for FCC). Increase if streams take too long "
               "to load or fail with corrupt packet warnings.")
        )

        return basic, advanced, cache

    def _build_playback_extras_groups(self, tr, playback_settings):
        """播放设置页的其余分组：循环模式、片头片尾跳过、视频/音频/字幕调整。

        图像/音频/字幕参数与各自的独立对话框共用同一份配置，保存时先读取
        现有字典再合并本次字段，避免互相覆盖。
        返回 (播放行为, 图像, 音频, 字幕, 底部说明)，设置页按列排布。
        """
        behavior = self._settings_card(tr("playback_extras_settings", "播放行为"))
        layout = self._settings_form(behavior)

        queue_combo = QComboBox()
        queue_combo.setObjectName("queue_mode_combo")
        queue_items = [
            ('none', tr("playback_queue_mode_none", "不循环")),
            ('single', tr("playback_queue_mode_single", "单文件循环")),
            ('all', tr("playback_queue_mode_all", "列表循环")),
            ('shuffle', tr("playback_queue_mode_shuffle", "随机播放")),
        ]
        for value, label in queue_items:
            queue_combo.addItem(label, value)
        queue_combo.setCurrentIndex(
            max(0, queue_combo.findData(playback_settings.get('queue_mode', 'none'))))
        layout.addRow(self._form_label(tr("queue_mode_label", "循环模式:")), queue_combo)

        def _skip_row(enable_name, seconds_name, key_enable, key_seconds):
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            check = QCheckBox(tr("skip_enabled", "自动跳过"))
            check.setObjectName(enable_name)
            check.setChecked(bool(playback_settings.get(key_enable, False)))
            spin = QSpinBox()
            spin.setObjectName(seconds_name)
            spin.setRange(0, 600)
            spin.setSuffix(tr("seconds_suffix", " 秒"))
            spin.setMinimumHeight(28)
            try:
                spin.setValue(int(round(float(playback_settings.get(key_seconds, 0.0) or 0.0))))
            except (TypeError, ValueError):
                spin.setValue(0)
            spin.setEnabled(check.isChecked())
            check.toggled.connect(spin.setEnabled)
            row_layout.addWidget(check)
            row_layout.addWidget(spin, 1)
            return row

        layout.addRow(self._form_label(tr("skip_intro_label", "跳过片头:")),
                      _skip_row("auto_skip_intro_check", "skip_intro_seconds_spin",
                                "auto_skip_intro", "skip_intro_seconds"))
        layout.addRow(self._form_label(tr("skip_outro_label", "跳过片尾:")),
                      _skip_row("auto_skip_outro_check", "skip_outro_seconds_spin",
                                "auto_skip_outro", "skip_outro_seconds"))

        # 启动自动续播：与安卓端同名开关一致，关闭时启动不再自动播放上次频道
        resume_check = QCheckBox(tr("auto_resume_on_start", "启动自动续播"))
        resume_check.setObjectName("auto_resume_on_start_check")
        resume_check.setChecked(bool(playback_settings.get('auto_resume_last_channel', False)))
        resume_check.setToolTip(tr(
            "auto_resume_on_start_hint",
            "开启后，启动程序时自动播放上次关闭前的频道"
        ))
        layout.addRow('', resume_check)

        # 启动自动打开上次本地 m3u：只准备数据，不自动播放、不切页签
        auto_open_check = QCheckBox(tr("auto_open_last_playlist", "启动自动打开上次频道列表"))
        auto_open_check.setObjectName("auto_open_last_playlist_check")
        auto_open_check.setChecked(bool(playback_settings.get('auto_open_last_playlist', False)))
        auto_open_check.setToolTip(tr(
            "auto_open_last_playlist_hint",
            "开启后，启动程序时自动载入上次打开的本地 m3u，但不自动播放"
        ))
        layout.addRow('', auto_open_check)

        # 坏包后只解关键帧（默认关闭）：只有“真解码失败”才触发，且带 5 秒兜底。
        # 该选项带 UPDATE_VD，切换一次就重建一次解码器，所以默认不开。
        packet_loss_check = QCheckBox(
            tr("packet_loss_skip_nonkey", "坏包后只解关键帧（默认关闭）"))
        packet_loss_check.setObjectName("packet_loss_skip_nonkey_check")
        packet_loss_check.setChecked(
            bool(playback_settings.get('packet_loss_skip_nonkey', False)))
        packet_loss_check.setToolTip(tr(
            "packet_loss_skip_nonkey_hint",
            "开启后，只有视频解码出现宏块级真失败时才临时只解关键帧等恢复；"
            "5 秒等不到干净关键帧会自动继续解码，避免永久黑屏。"
            "该选项会让 mpv 重建解码器，可能带来一次短暂卡顿，故默认关闭。"
        ))
        layout.addRow('', packet_loss_check)

        # ---- 视频图像调整（核心参数） ----
        eq_cfg = self.window.config.load_video_eq() if self.window.config else {}
        video_box = self._settings_card(tr("video_eq_group_image", "图像参数"))
        video_fields = []
        for key in ('brightness', 'contrast', 'saturation', 'hue', 'gamma'):
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setObjectName(f"video_eq_{key}_slider")
            slider.setRange(-100, 100)
            try:
                value = int(eq_cfg.get(key, 0) or 0)
            except (TypeError, ValueError):
                value = 0
            slider.setValue(max(-100, min(100, value)))
            value_label = QLabel(str(slider.value()))
            value_label.setMinimumWidth(36)
            slider.valueChanged.connect(lambda v, lbl=value_label: lbl.setText(str(v)))
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.addWidget(slider, 1)
            row_layout.addWidget(value_label)
            video_fields.append((tr(f"video_eq_{key}", key.capitalize()), row))

        sharp_slider = QSlider(Qt.Orientation.Horizontal)
        sharp_slider.setObjectName("video_eq_sharpness_slider")
        sharp_slider.setRange(-100, 100)
        try:
            sharp_value = int(round(float(eq_cfg.get('sharpness', 0.0) or 0.0) * 100))
        except (TypeError, ValueError):
            sharp_value = 0
        sharp_slider.setValue(max(-100, min(100, sharp_value)))
        sharp_label = QLabel(f"{sharp_slider.value() / 100.0:.2f}")
        sharp_label.setMinimumWidth(42)
        sharp_slider.valueChanged.connect(
            lambda v, lbl=sharp_label: lbl.setText(f"{v / 100.0:.2f}"))
        sharp_row = QWidget()
        sharp_layout = QHBoxLayout(sharp_row)
        sharp_layout.setContentsMargins(0, 0, 0, 0)
        sharp_layout.addWidget(sharp_slider, 1)
        sharp_layout.addWidget(sharp_label)
        video_fields.append((tr("video_eq_sharpness", "锐度"), sharp_row))

        rotate_combo = QComboBox()
        rotate_combo.setObjectName("video_eq_rotate_combo")
        for label, value in [('0°', 0), ('90°', 90), ('180°', 180), ('270°', 270)]:
            rotate_combo.addItem(label, value)
        try:
            rotate_value = int(eq_cfg.get('video_rotate', 0) or 0)
        except (TypeError, ValueError):
            rotate_value = 0
        rotate_combo.setCurrentIndex(max(0, rotate_combo.findData(rotate_value)))
        reset_check = QCheckBox(tr("video_eq_reset_short", "自动重置"))
        reset_check.setObjectName("video_eq_reset_check")
        reset_check.setChecked(bool(eq_cfg.get('reset_on_new_file', False)))
        reset_check.setToolTip(tr("video_eq_reset_on_new_file", "切换文件时自动重置"))
        # 旋转下拉很短，把「自动重置」放在它右侧；翻转下拉要显示完整选项，
        # 单独占一个格子，避免两个控件把标签挤成竖排。
        rotate_reset_row = QWidget()
        rotate_reset_layout = QHBoxLayout(rotate_reset_row)
        rotate_reset_layout.setContentsMargins(0, 0, 0, 0)
        rotate_reset_layout.setSpacing(6)
        rotate_reset_layout.addWidget(rotate_combo, 1)
        rotate_reset_layout.addWidget(reset_check)
        video_fields.append((tr("video_eq_rotate", "旋转"), rotate_reset_row))

        flip_combo = QComboBox()
        flip_combo.setObjectName("video_eq_flip_combo")
        for label, value in [
            (tr("video_eq_flip_none", "无"), ''),
            (tr("video_eq_flip_horizontal", "水平翻转"), 'horizontal'),
            (tr("video_eq_flip_vertical", "垂直翻转"), 'vertical'),
            (tr("video_eq_flip_both", "双向翻转"), 'both'),
        ]:
            flip_combo.addItem(label, value)
        flip_combo.setCurrentIndex(
            max(0, flip_combo.findData(eq_cfg.get('video_flip', '') or '')))
        self._shrink_combo(flip_combo)
        self._shrink_combo(rotate_combo)
        flip_combo.setProperty('settingsMinWidth', 84)
        video_fields.append((tr("video_eq_flip", "翻转"), flip_combo))

        video_grid = self._compact_grid(video_box)
        for index, (label_text, field_widget) in enumerate(video_fields):
            grid_row, grid_col = divmod(index, 2)
            video_grid.addWidget(
                self._compact_field(label_text, field_widget), grid_row, grid_col)

        # ---- 音频调整（核心参数） ----
        audio_cfg = self.window.config.load_audio_eq() if self.window.config else {}
        audio_box = self._settings_card(tr("audio_eq_group_delay", "音频调整"))
        audio_fields = []

        delay_slider = QSlider(Qt.Orientation.Horizontal)
        delay_slider.setObjectName("audio_eq_delay_slider")
        delay_slider.setRange(-1000, 1000)
        try:
            delay_value = int(round(float(audio_cfg.get('audio_delay', 0.0) or 0.0) * 100))
        except (TypeError, ValueError):
            delay_value = 0
        delay_slider.setValue(max(-1000, min(1000, delay_value)))
        delay_label = QLabel(f"{delay_slider.value() / 100.0:+.3f}s")
        delay_label.setMinimumWidth(62)
        delay_slider.valueChanged.connect(
            lambda v, lbl=delay_label: lbl.setText(f"{v / 100.0:+.3f}s"))
        delay_row = QWidget()
        delay_layout = QHBoxLayout(delay_row)
        delay_layout.setContentsMargins(0, 0, 0, 0)
        delay_layout.addWidget(delay_slider, 1)
        delay_layout.addWidget(delay_label)
        audio_fields.append((tr("audio_eq_delay", "音频延迟"), delay_row))

        pitch_slider = QSlider(Qt.Orientation.Horizontal)
        pitch_slider.setObjectName("audio_eq_pitch_slider")
        pitch_slider.setRange(50, 200)
        try:
            pitch_value = int(round(float(audio_cfg.get('audio_pitch', 1.0) or 1.0) * 100))
        except (TypeError, ValueError):
            pitch_value = 100
        if pitch_value <= 0:
            pitch_value = 100
        pitch_slider.setValue(max(50, min(200, pitch_value)))
        pitch_label = QLabel(f"{pitch_slider.value() / 100.0:.2f}")
        pitch_label.setMinimumWidth(40)
        pitch_slider.valueChanged.connect(
            lambda v, lbl=pitch_label: lbl.setText(f"{v / 100.0:.2f}"))
        pitch_row = QWidget()
        pitch_layout = QHBoxLayout(pitch_row)
        pitch_layout.setContentsMargins(0, 0, 0, 0)
        pitch_layout.addWidget(pitch_slider, 1)
        pitch_layout.addWidget(pitch_label)
        audio_fields.append((tr("audio_eq_pitch", "音调（变调不变速）"), pitch_row))

        channels_combo = QComboBox()
        channels_combo.setObjectName("audio_eq_channels_combo")
        for value, label in [
            ('auto', 'Auto'), ('mono', 'Mono'), ('1.0', '1.0'), ('2.0', '2.0'),
            ('2.1', '2.1'), ('3.0', '3.0'), ('4.0', '4.0'), ('5.0', '5.0'),
            ('5.1', '5.1'), ('6.0', '6.0'), ('6.1', '6.1'), ('7.0', '7.0'),
            ('7.1', '7.1'),
        ]:
            channels_combo.addItem(label, value)
        channels_combo.setCurrentIndex(
            max(0, channels_combo.findData(audio_cfg.get('audio_channels', 'auto') or 'auto')))
        audio_fields.append((tr("audio_eq_channels", "声道"), channels_combo))

        eq_bands = audio_cfg.get('eq', [0.0] * 10)
        if not isinstance(eq_bands, list) or len(eq_bands) != 10:
            eq_bands = [0.0] * 10
        band_row = QWidget()
        band_layout = QHBoxLayout(band_row)
        band_layout.setContentsMargins(0, 0, 0, 0)
        band_layout.setSpacing(4)
        for i in range(10):
            slider = QSlider(Qt.Orientation.Vertical)
            slider.setObjectName(f"audio_eq_band_{i}_slider")
            slider.setRange(-12, 12)
            slider.setFixedHeight(self._sx(52))
            try:
                band_value = int(round(float(eq_bands[i])))
            except (TypeError, ValueError):
                band_value = 0
            slider.setValue(max(-12, min(12, band_value)))
            slider.setToolTip(tr("audio_eq_band_tip", "第 {n} 段").format(n=i + 1))
            band_layout.addWidget(slider, 1)

        audio_grid = self._compact_grid(audio_box)
        for index, (label_text, field_widget) in enumerate(audio_fields):
            grid_row, grid_col = divmod(index, 2)
            audio_grid.addWidget(
                self._compact_field(label_text, field_widget), grid_row, grid_col)
        eq_row = (len(audio_fields) + 1) // 2
        audio_grid.addWidget(
            self._compact_field(tr("audio_eq_group_equalizer", "均衡器"), band_row),
            eq_row, 0, 1, 2)

        # ---- 字幕样式（核心参数） ----
        sub_cfg = self.window.config.load_subtitle_style() if self.window.config else {}
        sub_box = self._settings_card(tr("sub_style_group", "字幕样式"))
        sub_fields = []

        sub_font_size = QSpinBox()
        sub_font_size.setObjectName("sub_font_size_spin")
        sub_font_size.setRange(8, 200)
        sub_font_size.setValue(int(sub_cfg.get('font_size', 55) or 55))
        sub_fields.append((tr("sub_font_size", "字体大小"), sub_font_size))

        sub_border_size = QSpinBox()
        sub_border_size.setObjectName("sub_border_size_spin")
        sub_border_size.setRange(0, 20)
        sub_border_size.setValue(int(sub_cfg.get('border_size', 3) or 0))
        sub_fields.append((tr("sub_border_size", "边框粗细"), sub_border_size))

        sub_shadow_offset = QSpinBox()
        sub_shadow_offset.setObjectName("sub_shadow_offset_spin")
        sub_shadow_offset.setRange(0, 20)
        sub_shadow_offset.setValue(int(sub_cfg.get('shadow_offset', 1) or 0))
        sub_fields.append((tr("sub_shadow_offset", "阴影偏移"), sub_shadow_offset))

        sub_font_style = QWidget()
        sub_font_style_layout = QHBoxLayout(sub_font_style)
        sub_font_style_layout.setContentsMargins(0, 0, 0, 0)
        bold_check = QCheckBox(tr("sub_bold", "加粗"))
        bold_check.setObjectName("sub_bold_check")
        bold_check.setChecked(bool(sub_cfg.get('bold', False)))
        italic_check = QCheckBox(tr("sub_italic", "斜体"))
        italic_check.setObjectName("sub_italic_check")
        italic_check.setChecked(bool(sub_cfg.get('italic', False)))
        sub_font_style_layout.addWidget(bold_check)
        sub_font_style_layout.addWidget(italic_check)
        sub_font_style_layout.addStretch()
        sub_fields.append((tr("sub_font_style", "字形"), sub_font_style))

        sub_delay = QSpinBox()
        sub_delay.setObjectName("sub_delay_spin")
        sub_delay.setRange(-300000, 300000)
        sub_delay.setSingleStep(100)
        sub_delay.setSuffix(' ms')
        sub_delay.setMinimumHeight(28)
        try:
            delay_ms = int(round(float(sub_cfg.get('sub_delay', 0.0) or 0.0) * 1000))
        except (TypeError, ValueError):
            delay_ms = 0
        sub_delay.setValue(max(-300000, min(300000, delay_ms)))
        sub_fields.append((tr("sub_delay", "字幕延迟"), sub_delay))

        sub_scale = QSpinBox()
        sub_scale.setObjectName("sub_scale_spin")
        sub_scale.setRange(10, 1000)
        sub_scale.setSingleStep(10)
        sub_scale.setSuffix(' %')
        sub_scale.setMinimumHeight(28)
        try:
            scale_percent = int(round(float(sub_cfg.get('sub_scale', 1.0) or 1.0) * 100))
        except (TypeError, ValueError):
            scale_percent = 100
        sub_scale.setValue(max(10, min(1000, scale_percent)))
        sub_fields.append((tr("sub_scale", "字幕缩放"), sub_scale))

        sub_pos = QSlider(Qt.Orientation.Horizontal)
        sub_pos.setObjectName("sub_pos_slider")
        sub_pos.setRange(0, 100)
        sub_pos.setValue(int(sub_cfg.get('sub_pos', 100) or 0))
        sub_pos_label = QLabel(str(sub_pos.value()))
        sub_pos_label.setMinimumWidth(36)
        sub_pos.valueChanged.connect(
            lambda v, lbl=sub_pos_label: lbl.setText(str(v)))
        sub_pos_row = QWidget()
        sub_pos_layout = QHBoxLayout(sub_pos_row)
        sub_pos_layout.setContentsMargins(0, 0, 0, 0)
        sub_pos_layout.addWidget(sub_pos, 1)
        sub_pos_layout.addWidget(sub_pos_label)
        sub_visibility = QCheckBox(tr("sub_visibility", "显示字幕"))
        sub_visibility.setObjectName("sub_visibility_check")
        sub_visibility.setChecked(bool(sub_cfg.get('sub_visibility', True)))
        # 与字幕位置同排，少占一行，避免本列把整页顶出滚动条
        sub_pos_layout.addWidget(sub_visibility)

        sub_grid = self._compact_grid(sub_box)
        for index, (label_text, field_widget) in enumerate(sub_fields):
            grid_row, grid_col = divmod(index, 2)
            sub_grid.addWidget(
                self._compact_field(label_text, field_widget), grid_row, grid_col)
        sub_pos_row_index = (len(sub_fields) + 1) // 2
        sub_grid.addWidget(
            self._compact_field(tr("sub_pos", "字幕位置"), sub_pos_row),
            sub_pos_row_index, 0, 1, 2)

        hint = QLabel(tr(
            "playback_extras_hint",
            "图像、音频与字幕的完整参数（运动补偿、着色器、VU 电平、颜色与预设等）"
            "仍在播放页右键的同名对话框中调整，两处共用同一份配置。"
        ))
        hint.setWordWrap(True)
        hint.setObjectName("settingsHint")
        hint.setStyleSheet(AppStyles.settings_hint_style())

        return behavior, video_box, audio_box, sub_box, hint

    def _build_playback_extras_section(self, tr, playback_settings):
        """把播放设置的各分组纵向拼成一个容器，兼容只按整块放置的调用方。"""
        behavior, video_box, audio_box, sub_box, hint = (
            self._build_playback_extras_groups(tr, playback_settings))
        container = QWidget()
        box = QVBoxLayout(container)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        for widget in (behavior, video_box, audio_box, sub_box, hint):
            box.addWidget(widget)
        return container

    @staticmethod
    def _shrink_combo(combo):
        """让下拉框的最小宽度不再由最长选项文字决定。

        协议/高级视频里不少选项说明很长（如带括号的 passthrough 说明），
        QComboBox 默认按最长项撑最小宽度，三列并排时会横向溢出；这里改成
        按最小内容长度计算，列变窄时由下拉框自身省略显示，选中值仍完整。
        """
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(0)

    @staticmethod
    def _sx(px):
        """设置页里的固定尺寸统一按界面缩放换算，125%/150% 下不挤字。"""
        from ui import typography
        return typography.scale_px(px)

    @staticmethod
    def _form_label(text):
        """表单行标签：允许换行，窄列时最小宽度可压缩。"""
        label = QLabel(text)
        label.setObjectName("settingsFieldLabel")
        label.setWordWrap(True)
        return label

    @staticmethod
    def _settings_card(title):
        """设置页统一的分组卡片（圆角、描边、标题层级由主题统一给出）。"""
        group = QGroupBox(title)
        group.setObjectName("settingsCard")
        return group

    @staticmethod
    def _settings_section_label(text):
        """卡片内的分组小标题（如「来源顺序」「规则模板」）。"""
        label = QLabel(text)
        label.setObjectName("settingsSectionLabel")
        return label

    @staticmethod
    def _settings_form(group=None):
        """设置页统一的表单布局：行距、边距、标签对齐与控件基线一致。

        传入 group 时直接作为该分组的布局；不传则返回可嵌套的子布局。
        """
        form = QFormLayout(group) if group is not None else QFormLayout()
        form.setContentsMargins(8, 0, 8, 2)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(3)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        return form

    @staticmethod
    def _settings_box(group):
        """设置页统一的分组内容布局（纵向）：紧凑但不贴边。"""
        box = QVBoxLayout(group)
        box.setContentsMargins(8, 0, 8, 2)
        box.setSpacing(4)
        return box

    @staticmethod
    def _normalize_settings_controls(page):
        """统一设置页控件高度：输入框、下拉、数字框、按钮都按同一基准。"""
        from PySide6.QtWidgets import QAbstractSpinBox
        from ui import typography
        field_h = typography.scale_px(34)
        button_h = typography.scale_px(32)
        for edit in page.findChildren(QLineEdit):
            if isinstance(edit.parent(), QAbstractSpinBox):
                continue
            edit.setFixedHeight(field_h)
        for combo in page.findChildren(QComboBox):
            combo.setProperty('settingsControl', True)
            combo.setFixedHeight(field_h)
        for spin in page.findChildren(QSpinBox):
            spin.setProperty('settingsControl', True)
            spin.setFixedHeight(field_h)
            spin.setMaximumWidth(typography.scale_px(120))
        for button in page.findChildren(QPushButton):
            if button.property('selfStyled'):
                continue
            button.setFixedHeight(button_h)

    @staticmethod
    def _combo_row(combo, max_width=240):
        """让下拉框按内容长度取宽，不再被 QFormLayout 拉满整行。

        外观页的下拉选项文字都不长，撑满整行既空又难看；这里用一段
        stretch 吃掉剩余宽度，下拉框自身保持内容宽度并设置上限。
        """
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        combo.setMaximumWidth(max_width)
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        line.addWidget(combo)
        line.addStretch(1)
        return row

    @staticmethod
    def _compact_field(label_text, control):
        """把「标签 + 控件」压成一行，供两列紧凑网格使用。"""
        field = QWidget()
        row = QHBoxLayout(field)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        label = QLabel(label_text)
        label.setObjectName("settingsFieldLabel")
        label.setWordWrap(True)
        row.addWidget(label)
        row.addWidget(control, 1)
        return field

    @staticmethod
    def _compact_grid(group):
        """两列紧凑网格：每行放两个「标签+控件」，行距压到最小。"""
        grid = QGridLayout(group)
        grid.setContentsMargins(4, 0, 4, 2)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(2)
        return grid

    @staticmethod
    def _add_form_row_with_desc(layout, label_text, widget, desc_text):
        """在 QFormLayout 中添加一行，参数说明放进 tooltip。

        过去说明文字独占一行，一个参数占两行高度，整页很容易被撑到要滚动；
        现在说明挂在标签与控件上，鼠标悬停即可看全，既不删内容也不缩小字号。
        """
        label = QLabel(label_text)
        # 允许换行后，标签的最小宽度不再等于整句话宽度，窄列也能压缩
        label.setWordWrap(True)
        if desc_text:
            widget.setToolTip(desc_text)
            label.setToolTip(desc_text)
        layout.addRow(label, widget)


    def _build_logo_section(self, tr):
        """台标来源：整行卡片。左侧有序来源行，右侧规则模板与缓存清理。"""
        from services.logo_resolver import (
            SOURCE_LABELS, SOURCE_ORDER, get_logo_resolver,
        )

        resolver = get_logo_resolver()
        settings = resolver.get_settings()
        enabled = list(settings['order'])
        template = settings['rule_template']

        group = self._settings_card(tr("logo_source_settings", "台标来源"))
        layout = QVBoxLayout()
        layout.setContentsMargins(10, 4, 10, 6)
        layout.setContentsMargins(8, 4, 8, 6)
        layout.setSpacing(4)

        hint = QLabel(tr(
            "logo_source_hint",
            "只勾一个＝固定用该来源；勾多个＝按顺序逐级兜底。"
            "本地来源读程序 img 或配置 logos 下的同名图片。"
        ))
        hint.setWordWrap(True)
        hint.setObjectName("settingsHint")
        hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addWidget(hint)

        body = QHBoxLayout()
        body.setSpacing(12)

        # 左：四行来源。上移/下移按钮放在各自行尾，和行是一体的
        left = QVBoxLayout()
        left.setSpacing(2)
        order_label = self._settings_section_label(
            tr("logo_source_order", "来源顺序（上移/下移调整兜底优先级）"))
        left.addWidget(order_label)
        rows_widget = _LogoSourcesWidget(
            labels={s: tr(f"logo_source_{s}", SOURCE_LABELS[s]) for s in SOURCE_ORDER},
            order=enabled,
            checked={s for s in enabled if s != 'rule' or bool(template.strip())},
            tr=tr,
        )
        left.addWidget(rows_widget)
        left.addStretch()

        # 右：规则模板与缓存清理
        right = QVBoxLayout()
        right.setSpacing(4)
        rule_label = self._settings_section_label(
            tr("logo_rule_template_title", "规则模板"))
        right.addWidget(rule_label)
        rule_edit = QLineEdit()
        rule_edit.setObjectName("logo_rule_template_edit")
        rule_edit.setText(template)
        rule_edit.setPlaceholderText("https://example.com/[name].png")
        right.addWidget(rule_edit)
        rule_hint = QLabel(tr(
            "logo_rule_hint",
            "[name] 会替换为频道名；404 或空内容自动切到下一级，失败会记住。"
        ))
        rule_hint.setWordWrap(True)
        rule_hint.setObjectName("settingsHint")
        rule_hint.setStyleSheet(AppStyles.settings_hint_style())
        right.addWidget(rule_hint)
        clear_btn = QPushButton(tr("clear_logo_cache", "清空台标缓存"))
        clear_btn.setObjectName("logo_clear_cache_btn")
        # 以前写死 24px，比 QSS 内边距 + 中文字形所需高度还矮，文字上下被裁；
        # 改由字体行高和样式内边距算出高度，显示后再校正一次。
        _fit_button_text_height(clear_btn)
        _defer_fit_button_text_height(clear_btn)
        right.addWidget(clear_btn, 0, Qt.AlignmentFlag.AlignLeft)
        right.addStretch()

        body.addLayout(left, 3)
        body.addLayout(right, 2)
        layout.addLayout(body)

        def _clear_cache():
            resolver.clear_cache()
            service = getattr(self.window, '_logo_cache_service', None)
            if service is not None:
                try:
                    service.clear()
                except Exception as e:
                    logger.debug(f"清空台标图片缓存失败: {e}")
            stats = resolver.cache_stats()
            self._show_logo_cache_cleared(tr, stats)

        clear_btn.clicked.connect(_clear_cache)

        group.setLayout(layout)
        return group

    def _show_logo_cache_cleared(self, tr, stats):
        message = tr(
            "logo_cache_cleared",
            "台标缓存已清空（解析记录 {channels} 条，失败地址 {failed} 个）。"
        ).format(channels=stats.get('channels', 0), failed=stats.get('failed_urls', 0))
        try:
            self.window.status_bar_show_message(message, 5000)
        except Exception:
            QMessageBox.information(self.window, tr("logo_source_settings", "台标来源"), message)

    def _build_subscription_section(self, tr, source_type, playback=True):
        if source_type == 'playlist':
            title_key = "playlist_subscription"
            title_default = "Subscription Sources"
            sources_label_key = "playlist_sources"
            sources_label_default = "Subscription sources (click to activate):"
            list_obj_name = "__settings_playlist_list__"
            interval_obj_name = "playlist_interval_combo"
            config_section = 'PlaylistSources'
            url_placeholder_key = "enter_playlist_url"
            url_placeholder_default = "Enter subscription source URL"
            widget_prefix = 'playlist_'
        else:
            title_key = "epg_subscription"
            title_default = "EPG Subscription (all sources will be merged)"
            sources_label_key = "epg_sources"
            sources_label_default = "EPG Sources:"
            list_obj_name = "__settings_epg_list__"
            interval_obj_name = "epg_interval_combo"
            config_section = 'EPGSources'
            url_placeholder_key = "enter_epg_url"
            url_placeholder_default = "Enter EPG URL"
            widget_prefix = 'epg_'

        group = self._settings_card(tr(title_key, title_default))
        layout = QVBoxLayout()
        layout.setContentsMargins(8, 4, 8, 6)
        layout.setSpacing(4)

        sources_label = QLabel(tr(sources_label_key, sources_label_default))
        # 长标签允许换行，否则它的文本宽度会顶住整列，窄窗口下把整页撑出横向滚动条
        sources_label.setWordWrap(True)
        list_widget = QListWidget()
        list_widget.setObjectName(list_obj_name)
        # 列表固定高度，内部滚动；不再按内容把整页撑高
        list_widget.setFixedHeight(self._sx(92))
        list_widget.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        add_btn = QPushButton(tr("add_source", "+ Add Source"))
        remove_btn = QPushButton(tr("remove_source", "- Remove Selected"))

        input_widget = QWidget()
        input_layout = QVBoxLayout(input_widget)
        input_layout.setContentsMargins(0, 0, 0, 0)
        input_layout.setSpacing(4)

        new_url_edit = QLineEdit()
        new_url_edit.setPlaceholderText(tr(url_placeholder_key, url_placeholder_default))
        new_name_edit = QLineEdit()
        new_name_edit.setPlaceholderText(tr("enter_source_name", "Source name (optional)"))

        # URL 与名称各占一行：以前挤在同一行，两列并排时 URL 只剩几十像素，几乎没法输入
        url_label = QLabel("URL:")
        url_label.setFixedWidth(self._sx(38))
        url_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        url_row = QHBoxLayout()
        url_row.setSpacing(4)
        url_row.addWidget(url_label)
        url_row.addWidget(new_url_edit, 1)
        name_label = QLabel(tr("source_name_short", "Name:"))
        name_label.setFixedWidth(self._sx(38))
        name_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        name_row = QHBoxLayout()
        name_row.setSpacing(4)
        name_row.addWidget(name_label)
        name_row.addWidget(new_name_edit, 1)
        input_layout.addLayout(url_row)
        input_layout.addLayout(name_row)

        interval_label = QLabel(tr("update_interval_colon", "Update interval (minutes):"))
        interval_combo = QComboBox()
        interval_combo.setObjectName(interval_obj_name)
        interval_combo.addItems(["15", "30", "60", "120", "240", "480", "720"])
        interval_combo.setFixedWidth(self._sx(76))

        if self.window.config and not playback:
            interval_value = self.window.config.get_value(config_section, 'update_interval', '60')
            idx = interval_combo.findText(interval_value)
            if idx >= 0:
                interval_combo.setCurrentIndex(idx)

        # 增删按钮贴在列表右侧竖排，既固定了操作位置，也不再横向撑宽整张卡片
        list_row = QHBoxLayout()
        list_row.setSpacing(6)
        list_row.addWidget(list_widget, 1)
        btn_col = QVBoxLayout()
        btn_col.setSpacing(4)
        btn_col.addWidget(add_btn)
        btn_col.addWidget(remove_btn)
        btn_col.addStretch(1)
        list_row.addLayout(btn_col)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(6)
        if not playback:
            bottom_row.addWidget(interval_label)
            bottom_row.addWidget(interval_combo)
        bottom_row.addStretch(1)

        layout.addWidget(sources_label)
        layout.addLayout(list_row)
        layout.addWidget(input_widget)
        layout.addLayout(bottom_row)

        group.setLayout(layout)

        self.window.__dict__[f'{widget_prefix}list_widget'] = list_widget
        self.window.__dict__[f'{widget_prefix}new_url_edit'] = new_url_edit
        self.window.__dict__[f'{widget_prefix}new_name_edit'] = new_name_edit
        self.window.__dict__[f'_{widget_prefix}add_btn'] = add_btn
        self.window.__dict__[f'_editing_{widget_prefix}index'] = -1

        return {
            'group': group,
            'list_widget': list_widget,
            'add_btn': add_btn,
            'remove_btn': remove_btn,
            'new_url_edit': new_url_edit,
            'new_name_edit': new_name_edit,
        }

    def _connect_subscription_signals(self, playlist_section, epg_section):
        ui = self.window.subscription_ui_ctrl
        if not ui:
            return

        playlist_section['add_btn'].clicked.connect(lambda: ui.add_or_update_playlist_source())
        playlist_section['remove_btn'].clicked.connect(lambda: ui.remove_selected_playlist_source())
        playlist_section['list_widget'].itemClicked.connect(lambda item: ui.activate_playlist_source(item))
        playlist_section['list_widget'].itemDoubleClicked.connect(lambda item: ui.edit_playlist_source(item))

        epg_section['add_btn'].clicked.connect(lambda: ui.add_or_update_epg_source())
        epg_section['remove_btn'].clicked.connect(lambda: ui.remove_selected_epg_source())
        epg_section['list_widget'].itemDoubleClicked.connect(lambda item: ui.edit_epg_source(item))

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

            self._apply_header_epg_url(schedule_populate=not silent)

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

    def _apply_header_epg_url(self, schedule_populate: bool = True) -> bool:
        """按 M3U 文件头 epg_url 登记并补充加载 EPG。

        文件头地址作为「补充源」登记到订阅控制器：即使已配置 EPG 源，
        只要地址不同也会补充加载，最后按聚合频道表过滤；已配置的同地址源跳过。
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
            src.get('url', '')
            for src in (global_subscription_manager.get_epg_sources() or [])
        }
        if epg_url in configured:
            return False
        logger.info(f"本地文件头发现EPG地址，作为补充源加载: {epg_url[:80]}")
        try:
            if not global_subscription_manager.load_single_epg(epg_url):
                logger.warning(f"从本地文件头加载EPG失败: {epg_url[:80]}")
                return False
            if schedule_populate and hasattr(self.window, '_populate_epg_list') \
                    and callable(self.window._populate_epg_list):
                QTimer.singleShot(DelayMs.OSD_FADE, self.window._populate_epg_list)
            return True
        except Exception as epg_err:
            logger.warning(f"从本地文件头加载EPG失败: {epg_err}")
            return False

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
            self._apply_header_epg_url(schedule_populate=False)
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