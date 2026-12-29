"""扫描窗口的界面搭建：输入区、扫描选项、频道列表、工具栏与编辑区。

从 ui/dialogs/scan_channel_dialog.py 原样搬出，由 ScanChannelDialog 继承。
"""

import os

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtGui import QIcon

from models.channel_model import ChannelListModel
from ui.quality_bar import QualityBarDelegate
from ui.styles import AppStyles
from .scan_dialog_widgets import UrlRangeInputWidget


class ScanDialogUiMixin:
    """扫描窗口的界面搭建，由 ScanChannelDialog 继承。"""

    def _connect_input_signals(self):
        """在_load_config加载完所有值后，再连接输入控件的保存信号"""
        self.ip_range_input.editingFinished.connect(self._save_network_settings)
        self.user_agent_input.editingFinished.connect(self._save_network_settings)
        self.referer_input.editingFinished.connect(self._save_network_settings)
        self.timeout_input.editingFinished.connect(self._save_network_settings)
        self.threads_input.editingFinished.connect(self._save_network_settings)

    def _init_ui(self):
        """初始化用户界面"""
        tr = self.language_manager.tr
        self.setWindowTitle(tr("scan_window_title", "IPTV Scanner"))
        from utils.general_utils import get_icon_path
        ico_path = get_icon_path()
        if os.path.exists(ico_path):
            self.setWindowIcon(QIcon(ico_path))
        from utils.platform_utils import is_wayland
        if is_wayland():
            self.setWindowFlags(QtCore.Qt.WindowType.Window)
        else:
            self.setWindowFlags(QtCore.Qt.WindowType.FramelessWindowHint | QtCore.Qt.WindowType.Window)
            self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground)
        # 确保窗口可以接收鼠标事件
        self.setMouseTracking(True)
        # 确保窗口保持活动状态
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)

        # 根据屏幕尺寸动态计算窗口大小：高度优先用满可用区，宽度由高度推导保持方正
        screen = QtWidgets.QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            max_w = int(avail.width() * 0.92)
            h = min(660, int(avail.height() * 0.92))
            w = min(1600, max_w, int(h * 2.4))
            self.resize(w, h)
        else:
            self.resize(1400, 640)

        # 先设置窗口样式，避免闪烁
        self.setStyleSheet(AppStyles.popup_dialog_style())

        # 扫描频道窗口不需要状态栏
        # 创建进度条用于显示扫描进度
        self.progress_indicator = QtWidgets.QProgressBar()
        self.progress_indicator.setRange(0, 100)
        self.progress_indicator.setValue(0)
        self.progress_indicator.setTextVisible(True)
        self.progress_indicator.setMinimumWidth(150)
        self.progress_indicator.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Fixed
        )
        # 初始隐藏进度条，开始扫描后再显示
        self.progress_indicator.hide()

        # 创建统计信息标签用于显示扫描状态
        self.stats_label = QtWidgets.QLabel(tr("ready", "Ready"))
        self.stats_label.setStyleSheet(AppStyles.common_label_style())

        # 独立的失败原因入口：stats_label 会被扫描结束的最终统计覆盖，
        # 聚合明细放在这个按钮里，不影响原有统计文案
        self.failure_reason_btn = QtWidgets.QPushButton(
            tr('failure_reason_button', '失败原因({count})').format(count=0)
        )
        self.failure_reason_btn.setStyleSheet(AppStyles.common_button_style())
        self.failure_reason_btn.setFixedHeight(24)
        self.failure_reason_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.failure_reason_btn.setToolTip(tr(
            'failure_reason_button_tooltip',
            '按 URL 去重统计；点击查看本轮失败原因明细'
        ))
        self.failure_reason_btn.clicked.connect(self._show_failure_reasons_dialog)
        self.failure_reason_btn.hide()

        # 主布局
        main_widget = QtWidgets.QWidget()
        # 主布局 - 使用水平布局替代分割器
        main_layout = QtWidgets.QHBoxLayout(main_widget)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(0)

        # ========== 左侧边栏：扫描设置 (弹性宽度随界面缩放) ==========
        from utils.platform_utils import get_effective_ui_scale
        from ui.typography import text_factor
        _scan_scale = get_effective_ui_scale() * max(1.0, text_factor())
        self.left_panel = QtWidgets.QWidget()
        self.left_panel.setMinimumWidth(max(240, int(round(240 * _scan_scale))))
        self.left_panel.setMaximumWidth(max(320, int(round(320 * _scan_scale))))
        self.left_panel.setStyleSheet(AppStyles.side_panel_style())
        left_layout = QtWidgets.QVBoxLayout(self.left_panel)
        left_layout.setContentsMargins(12, 12, 12, 12)
        left_layout.setSpacing(8)

        # 左侧标题栏
        self.left_title = QtWidgets.QLabel(tr('scan_settings_title', 'Scan Settings'))
        self.left_title.setStyleSheet(AppStyles.section_title_style())
        left_layout.addWidget(self.left_title)

        # 扫描设置内容
        self.scan_scroll = QtWidgets.QScrollArea()
        self.scan_scroll.setWidgetResizable(True)
        self.scan_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scan_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        scan_widget = QtWidgets.QWidget()
        scan_layout = QtWidgets.QVBoxLayout(scan_widget)
        scan_layout.setContentsMargins(0, 0, 0, 0)
        scan_layout.setSpacing(8)
        self._setup_scan_panel(scan_layout)

        self.scan_scroll.setWidget(scan_widget)
        left_layout.addWidget(self.scan_scroll, 1)


        main_layout.addWidget(self.left_panel)

        # 中间间隔
        main_layout.addSpacing(12)

        # ========== 中间区域：频道列表 (自适应宽度) ==========
        self.center_panel = QtWidgets.QWidget()
        self.center_panel.setStyleSheet(AppStyles.side_panel_style())
        center_layout = QtWidgets.QVBoxLayout(self.center_panel)
        center_layout.setContentsMargins(12, 12, 12, 12)
        center_layout.setSpacing(10)

        # 频道列表标题栏（包含操作按钮）
        list_header = QtWidgets.QHBoxLayout()
        self.list_title = QtWidgets.QLabel(tr('channel_list_title', 'Channel List'))
        self.list_title.setStyleSheet(AppStyles.section_title_style())
        list_header.addWidget(self.list_title)
        list_header.addStretch()

        # 搜索过滤框
        self.search_input = QtWidgets.QLineEdit()
        self.search_input.setPlaceholderText(tr("search_filter_hint", "搜索频道名/URL/分组..."))
        self.search_input.setFixedHeight(28)
        self.search_input.setFixedWidth(180)
        self.search_input.setStyleSheet(AppStyles.common_line_edit_style())
        self.search_input.setClearButtonEnabled(True)
        list_header.addWidget(self.search_input)

        # 将工具栏按钮移到标题栏
        self._setup_list_toolbar(list_header)
        center_layout.addLayout(list_header)

        # 频道列表
        self._setup_channel_list(center_layout)

        # 底部状态栏
        status_layout = QtWidgets.QHBoxLayout()
        status_layout.setContentsMargins(0, 5, 0, 0)
        self.progress_indicator.setFixedHeight(24)
        status_layout.addWidget(self.progress_indicator)
        status_layout.addWidget(self.stats_label)
        status_layout.addSpacing(8)
        status_layout.addWidget(self.failure_reason_btn)
        status_layout.addStretch()
        center_layout.addLayout(status_layout)

        main_layout.addWidget(self.center_panel, 1)

        # 中间间隔
        main_layout.addSpacing(12)

        # ========== 右侧边栏：频道编辑 (弹性宽度随界面缩放) ==========
        from utils.platform_utils import get_effective_ui_scale
        _scale = get_effective_ui_scale()
        self.right_panel = QtWidgets.QWidget()
        self.right_panel.setMinimumWidth(max(200, int(round(200 * _scale))))
        self.right_panel.setMaximumWidth(max(280, int(round(280 * _scale))))
        self.right_panel.setStyleSheet(AppStyles.side_panel_style())
        right_layout = QtWidgets.QVBoxLayout(self.right_panel)
        right_layout.setContentsMargins(12, 12, 12, 12)
        right_layout.setSpacing(8)

        # 右侧标题
        self.right_title = QtWidgets.QLabel(tr('channel_edit_title', 'Channel Edit'))
        self.right_title.setStyleSheet(AppStyles.section_title_style())
        right_layout.addWidget(self.right_title)

        # 频道编辑内容
        self._setup_channel_edit(right_layout)

        main_layout.addWidget(self.right_panel)

        # QDialog使用setLayout直接设置布局
        self.setLayout(main_layout)

    def _setup_scan_panel(self, parent: QtWidgets.QLayout) -> None:
        """配置扫描面板（简化版，不含GroupBox）"""
        scan_layout = QtWidgets.QVBoxLayout()
        scan_layout.setContentsMargins(0, 0, 0, 0)
        scan_layout.setSpacing(8)

        # 设置扫描按钮
        self._setup_scan_buttons()

        # 添加所有控件到布局
        self._add_scan_controls_to_layout(scan_layout)

        parent.addLayout(scan_layout)

    def _setup_scan_inputs(self):
        """设置扫描输入控件"""
        self.ip_range_input = UrlRangeInputWidget()
        self.ip_range_input.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.ip_range_input.text_edit.installEventFilter(self._home_on_focus_out)

        self._setup_user_agent_input()

        self._setup_referer_input()

        self._setup_timeout_threads_input()

    def _setup_user_agent_input(self):
        """设置User-Agent输入控件"""
        tr = self.language_manager.tr
        user_agent_layout = QtWidgets.QHBoxLayout()
        user_agent_label = QtWidgets.QLabel("User-Agent:")
        user_agent_label.setStyleSheet(AppStyles.small_label_style())
        self.user_agent_label = user_agent_label
        user_agent_layout.addWidget(user_agent_label)
        self.user_agent_input = QtWidgets.QLineEdit()
        self.user_agent_input.setPlaceholderText(tr("optional_default_input", "Optional, use default if empty"))
        self.user_agent_input.setFixedHeight(28)
        self.user_agent_input.installEventFilter(self._home_on_focus_out)
        user_agent_layout.addWidget(self.user_agent_input)
        self.user_agent_layout = user_agent_layout

    def _setup_referer_input(self):
        """设置Referer输入控件"""
        tr = self.language_manager.tr
        referer_layout = QtWidgets.QHBoxLayout()
        referer_label = QtWidgets.QLabel("Referer:")
        referer_label.setStyleSheet(AppStyles.small_label_style())
        self.referer_label = referer_label
        referer_layout.addWidget(referer_label)
        self.referer_input = QtWidgets.QLineEdit()
        self.referer_input.setPlaceholderText(tr("optional_not_used_input", "Optional, not used if empty"))
        self.referer_input.setFixedHeight(28)
        self.referer_input.installEventFilter(self._home_on_focus_out)
        referer_layout.addWidget(self.referer_input)
        self.referer_layout = referer_layout

    def _setup_timeout_threads_input(self):
        """设置超时和线程数输入控件（一行布局）"""
        tr = self.language_manager.tr

        timeout_threads_layout = QtWidgets.QHBoxLayout()
        timeout_threads_layout.setSpacing(6)

        timeout_label = QtWidgets.QLabel(tr("scan_timeout", "Timeout(s):"))
        timeout_label.setStyleSheet(AppStyles.small_label_style())
        self.timeout_label = timeout_label
        timeout_threads_layout.addWidget(timeout_label)
        self.timeout_input = QtWidgets.QLineEdit("10")
        self.timeout_input.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.timeout_input.setPlaceholderText("1-60")
        self.timeout_input.setFixedHeight(28)
        timeout_threads_layout.addWidget(self.timeout_input)

        threads_label = QtWidgets.QLabel(tr("scan_threads", "Threads:"))
        threads_label.setStyleSheet(AppStyles.small_label_style())
        self.threads_label = threads_label
        timeout_threads_layout.addWidget(threads_label)
        self.threads_input = QtWidgets.QLineEdit("8")
        self.threads_input.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.threads_input.setPlaceholderText("1-32")
        self.threads_input.setToolTip(tr(
            "scan_threads_hint",
            "并发探测线程数（1-32）。默认 8；超过 24 后源站可能排队、收益很小。"
        ))
        self.threads_input.setFixedHeight(28)
        timeout_threads_layout.addWidget(self.threads_input)

        self.timeout_threads_layout = timeout_threads_layout

        self._load_timeout_threads_settings()

    def _setup_scan_engine_options(self):
        """设置扫描引擎选项"""
        tr = self.language_manager.tr
        engine_layout = QtWidgets.QHBoxLayout()
        engine_label = QtWidgets.QLabel(f"{tr('scan_engine', 'Scan Engine')}：")
        engine_label.setStyleSheet(AppStyles.small_label_style())
        # 标签按内容占宽，避免缩放后与下拉框挤在一起
        engine_label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Preferred
        )
        self.scan_engine_label = engine_label
        engine_layout.addWidget(engine_label)

        self.scan_engine_combo = QtWidgets.QComboBox()
        # 离屏探针：libmpv 独立实例，一条连接拿分辨率/帧率/编码/码率/耗时
        self.scan_engine_combo.addItem(
            tr('scan_engine_probe', '离屏探针（真实分辨率/帧率/编码）'), "probe"
        )
        self.scan_engine_combo.addItem(tr('scan_engine_ffprobe', 'ffprobe (Detailed)'), "ffprobe")
        self.scan_engine_combo.addItem(tr('scan_engine_mpv', 'mpv (Lightweight)'), "mpv")
        # 快速嗅探：只看状态码与内容特征，适合几万个候选的批量扫描
        self.scan_engine_combo.addItem(
            tr('scan_engine_fast', '快速嗅探（仅状态码+内容特征）'), "fast"
        )
        self.scan_engine_combo.setFixedHeight(28)
        self.scan_engine_combo.setToolTip(
            tr("scan_engine_tooltip", "Select the core engine for scanning and validation")
        )
        engine_layout.addWidget(self.scan_engine_combo, 1)

        self.scan_engine_combo.currentIndexChanged.connect(
            lambda: self._save_scan_engine_settings()
        )

        self._load_scan_engine_settings()

        self.scan_engine_layout = engine_layout

    def _setup_scan_retry_options(self):
        """设置扫描重试选项"""
        tr = self.language_manager.tr
        retry_layout = QtWidgets.QHBoxLayout()
        retry_label = QtWidgets.QLabel(f"{tr('scan_retry_options', 'Scan Retry Options')}：")
        retry_label.setStyleSheet(AppStyles.small_label_style())
        self.retry_label = retry_label
        retry_layout.addWidget(retry_label)

        # 是否启用智能重试扫描（基于失败原因，自动循环直到无新频道）
        self.enable_retry_checkbox = QtWidgets.QCheckBox(tr("enable_smart_retry", "Enable Smart Retry"))
        self.enable_retry_checkbox.setToolTip(
            tr("smart_retry_tooltip", "Smart retry based on failure reasons")
        )
        self.enable_retry_checkbox.setChecked(False)
        retry_layout.addWidget(self.enable_retry_checkbox)

        # 疑似复核：扫描结束后对「疑似」项用低并发 + 更长超时再测一次
        self.enable_suspected_recheck_checkbox = QtWidgets.QCheckBox(
            tr("recheck_suspected", "复核疑似（低并发 + 更长超时）")
        )
        self.enable_suspected_recheck_checkbox.setToolTip(tr(
            "recheck_suspected_tooltip",
            "扫描结束后，仅对判为「疑似」的地址用 4 个线程、更长超时再测一遍；默认关闭。"
        ))
        self.enable_suspected_recheck_checkbox.setChecked(False)
        retry_layout.addWidget(self.enable_suspected_recheck_checkbox)
        retry_layout.addStretch()

        # 连接复选框状态变化信号，保存设置
        self.enable_retry_checkbox.stateChanged.connect(
            lambda: self._save_scan_retry_settings()
        )
        self.enable_suspected_recheck_checkbox.stateChanged.connect(
            lambda: self._save_suspected_recheck_settings()
        )

        # 加载保存的重试扫描设置
        self._load_scan_retry_settings()
        self._load_suspected_recheck_settings()

        self.retry_layout = retry_layout

    def _setup_mapping_options(self):
        """设置映射功能选项"""
        tr = self.language_manager.tr
        mapping_layout = QtWidgets.QHBoxLayout()
        mapping_label = QtWidgets.QLabel(f"{tr('mapping_options', 'Mapping Options')}：")
        mapping_label.setStyleSheet(AppStyles.small_label_style())
        self.mapping_label = mapping_label
        mapping_layout.addWidget(mapping_label)

        # 是否启用频道映射
        self.enable_mapping_checkbox = QtWidgets.QCheckBox(tr("enable_channel_mapping", "Enable Channel Mapping"))
        self.enable_mapping_checkbox.setToolTip(
            tr("mapping_tooltip", "When enabled, scanned channels will auto-match from mapping file")
        )
        self.enable_mapping_checkbox.setChecked(True)
        mapping_layout.addWidget(self.enable_mapping_checkbox)
        mapping_layout.addStretch()

        # 连接复选框状态变化信号，保存设置
        self.enable_mapping_checkbox.stateChanged.connect(
            lambda: self._save_mapping_settings()
        )

        # 加载保存的映射设置
        self._load_mapping_settings()

        self.mapping_layout = mapping_layout

    def _setup_scan_buttons(self):
        """设置扫描按钮"""
        tr = self.language_manager.tr
        # 扫描控制按钮
        self.btn_scan = QtWidgets.QPushButton(tr("full_scan", "Full Scan"))
        self.btn_scan.setStyleSheet(AppStyles.common_button_style())
        self.btn_scan.setMinimumHeight(32)
        self.btn_scan.setAutoDefault(False)
        self.btn_scan.setToolTip(tr("full_scan_tooltip", "扫描所有URL并验证有效性"))

        # 新增追加扫描按钮
        self.btn_append_scan = QtWidgets.QPushButton(tr("append_scan", "Append Scan"))
        self.btn_append_scan.setStyleSheet(AppStyles.common_button_style())
        self.btn_append_scan.setMinimumHeight(32)  # 减少按钮高度
        self.btn_append_scan.setToolTip(
            tr("append_scan_tooltip",
               "Append valid channels to existing list without clearing")
        )
        self.btn_append_scan.setAutoDefault(False)

        # 新增直接生成列表按钮
        self.btn_generate = QtWidgets.QPushButton(tr("generate_list", "Generate List"))
        self.btn_generate.setStyleSheet(AppStyles.common_button_style())
        self.btn_generate.setMinimumHeight(32)
        self.btn_generate.setToolTip(tr("generate_list_tooltip", "仅生成URL列表不验证"))

    def _add_scan_controls_to_layout(self, scan_layout):
        """添加扫描控件到布局（优化版，适合窄边栏）"""
        tr = self.language_manager.tr
        # 先设置所有输入控件
        self._setup_scan_inputs()

        # 设置扫描重试选项
        self._setup_scan_retry_options()

        # 设置映射功能选项
        self._setup_mapping_options()

        # 设置扫描引擎选项
        self._setup_scan_engine_options()

        # 地址设置（简化标题）
        address_section = QtWidgets.QVBoxLayout()
        address_section.setSpacing(8)

        address_example_label = QtWidgets.QLabel(
            tr("address_format_hint", "Format: http://ip:port/rtp/...")
        )
        self.address_example_label = address_example_label
        address_example_label.setWordWrap(True)
        address_example_label.setStyleSheet(AppStyles.hint_label_style())

        address_section.addWidget(address_example_label)
        # 地址输入框固定3行高度，内容多时内部滚动
        self.ip_range_input.setFixedHeight(72)
        self.ip_range_input.text_edit.setStyleSheet(AppStyles.url_range_input_style())
        _scope_hint = tr(
            "scan_address_scope_hint",
            "此处只填单条流地址或范围；M3U 列表请用「打开串流」导入。"
        )
        self.ip_range_input.setToolTip(_scope_hint)
        self.ip_range_input.text_edit.setToolTip(_scope_hint)
        address_section.addWidget(self.ip_range_input)

        scan_layout.addLayout(address_section)
        scan_layout.addSpacing(12)

        # 扫描设置（简化标题）
        scan_settings_section = QtWidgets.QVBoxLayout()
        scan_settings_section.setSpacing(8)

        # User-Agent（标签与输入框同一行）
        scan_settings_section.addLayout(self.user_agent_layout)

        # Referer（标签与输入框同一行）
        scan_settings_section.addLayout(self.referer_layout)

        scan_scope_hint = QtWidgets.QLabel(tr(
            "scan_network_scope_hint",
            "这里的 User-Agent / Referer 用于扫描以及订阅源、EPG 等下载请求，不影响播放器；"
            "播放器的 UA / Referer 请在「设置 → 网络」中配置。"
        ))
        scan_scope_hint.setWordWrap(True)
        scan_scope_hint.setStyleSheet(AppStyles.hint_label_style())
        scan_settings_section.addWidget(scan_scope_hint)

        # 超时和线程数
        if hasattr(self, 'timeout_threads_layout'):
            scan_settings_section.addLayout(self.timeout_threads_layout)

        scan_layout.addLayout(scan_settings_section)
        scan_layout.addSpacing(12)

        # 选项（简化）
        options_section = QtWidgets.QVBoxLayout()
        options_section.setSpacing(8)
        if hasattr(self, 'scan_engine_layout'):
            options_section.addLayout(self.scan_engine_layout)
        self.enable_retry_checkbox.setFixedHeight(24)
        options_section.addWidget(self.enable_retry_checkbox)
        self.enable_mapping_checkbox.setFixedHeight(24)
        options_section.addWidget(self.enable_mapping_checkbox)

        scan_layout.addLayout(options_section)
        scan_layout.addStretch()

        # 扫描按钮 + 关闭按钮（2行每行2个）
        button_section = QtWidgets.QVBoxLayout()
        button_section.setSpacing(6)
        button_row1 = QtWidgets.QHBoxLayout()
        button_row1.setSpacing(6)
        button_row2 = QtWidgets.QHBoxLayout()
        button_row2.setSpacing(6)
        self.btn_scan.setFixedHeight(36)
        button_row1.addWidget(self.btn_scan)
        self.btn_append_scan.setFixedHeight(36)
        button_row1.addWidget(self.btn_append_scan)
        self.btn_generate.setFixedHeight(36)
        button_row2.addWidget(self.btn_generate)
        self.close_btn = QtWidgets.QPushButton(tr('close_button', 'Close'))
        self.close_btn.setStyleSheet(AppStyles.common_button_style())
        self.close_btn.setFixedHeight(36)
        self.close_btn.clicked.connect(self.close)
        button_row2.addWidget(self.close_btn)
        button_section.addLayout(button_row1)
        button_section.addLayout(button_row2)

        scan_layout.addLayout(button_section)

    def _setup_channel_list(self, parent: QtWidgets.QBoxLayout) -> None:
        """配置频道列表（简化版，不含工具栏和GroupBox）"""
        # 频道列表视图
        self.channel_list = QtWidgets.QTableView()
        self.channel_list.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.channel_list.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.channel_list.verticalHeader().setVisible(False)
        # 启用水平滚动条
        self.channel_list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.channel_list.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        # 确保模型存在并正确设置到视图中
        if not hasattr(self, 'model') or not self.model:
            self.model = ChannelListModel()
            # 设置语言管理器
            if hasattr(self, 'language_manager') and self.language_manager:
                self.model.set_language_manager(self.language_manager)

        # 关键：始终将模型设置到视图中，确保连接正确
        self.channel_list.setModel(self.model)

        # 设置搜索过滤代理模型
        self._filter_proxy = QtCore.QSortFilterProxyModel(self)
        self._filter_proxy.setSourceModel(self.model)
        self._filter_proxy.setFilterCaseSensitivity(QtCore.Qt.CaseSensitivity.CaseInsensitive)
        self._filter_proxy.setFilterKeyColumn(-1)
        self.channel_list.setModel(self._filter_proxy)

        # 使用与主窗口一致的列表样式
        self.channel_list.setStyleSheet(AppStyles.list_style())

        # 设置表头
        self.header = self.channel_list.horizontalHeader()
        self.header.setStretchLastSection(False)  # 禁用最后列自动拉伸
        self.header.setMinimumSectionSize(30)  # 最小列宽
        self.header.setMaximumSectionSize(1000)  # 最大列宽

        # 设置表头属性
        self.header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Interactive)
        self.header.setDefaultSectionSize(100)

        # 各列默认列宽
        _col_widths = {
            ChannelListModel.COL_INDEX: 65,          # 序号（保证4位数完整显示）
            ChannelListModel.COL_NAME: 140,          # 频道名称（变窄）
            ChannelListModel.COL_RESOLUTION: 95,     # 分辨率（加宽，可完整显示1920*1080）
            ChannelListModel.COL_URL: 200,           # URL
            ChannelListModel.COL_GROUP: 90,          # 分组
            ChannelListModel.COL_LOGO: 80,           # 台标（加宽以完整显示标题"Logo地址"）
            ChannelListModel.COL_STATUS: 72,         # 状态（足够容纳“待检测”，避免被省略号压字）
            ChannelListModel.COL_LATENCY: 75,        # 延迟（加宽以完整显示标题"延迟(ms)"）
            ChannelListModel.COL_TVG_ID: 70,         # TVG-ID（窄）
            ChannelListModel.COL_TVG_CHNO: 60,       # TVG频道号（窄）
            ChannelListModel.COL_TVG_SHIFT: 60,      # TVG时移（窄）
            ChannelListModel.COL_CATCHUP: 60,        # 回看
            ChannelListModel.COL_CATCHUP_DAYS: 60,   # 回看天数（窄）
            ChannelListModel.COL_CATCHUP_SOURCE: 100, # 回看源
        }
        for col, width in _col_widths.items():
            self.header.resizeSection(col, width)

        # 启用表头点击排序
        self.header.setSectionsClickable(True)
        self.header.setSortIndicatorShown(True)
        self.header.setSortIndicator(-1, QtCore.Qt.SortOrder.AscendingOrder)  # 初始无排序
        self.header.sectionClicked.connect(self._on_header_clicked)

        # 在频道名称列挂载质量评分条 delegate（红→黄→绿渐变）
        # COL_NAME 在默认配置下不隐藏，逻辑列号 = 1
        self._quality_delegate = QualityBarDelegate(self.channel_list)
        self.channel_list.setItemDelegateForColumn(ChannelListModel.COL_NAME, self._quality_delegate)

        self.channel_list.doubleClicked.connect(self._on_channel_double_clicked)

        # 启用拖放排序功能 - 改进拖拽体验
        self.channel_list.setDragEnabled(True)
        self.channel_list.setAcceptDrops(True)
        self.channel_list.setDragDropOverwriteMode(False)
        self.channel_list.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.InternalMove)
        self.channel_list.setDefaultDropAction(QtCore.Qt.DropAction.MoveAction)
        self.channel_list.setDropIndicatorShown(True)  # 显示拖拽指示器

        # 添加右键菜单
        self.channel_list.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.channel_list.customContextMenuRequested.connect(self._show_channel_context_menu)

        # 连接选择事件
        self.channel_list.selectionModel().selectionChanged.connect(self._on_channel_selected)

        # 空状态提示标签（使用QStackedWidget切换列表/提示）
        tr_local = self.language_manager.tr
        self._empty_hint = QtWidgets.QLabel(tr_local("empty_list_hint", "输入地址后点击扫描，或打开已有列表"))
        self._empty_hint.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self._empty_hint.setStyleSheet(AppStyles.hint_label_style() + "font-size: 14px; padding: 40px;")
        self._empty_hint.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._empty_stack = QtWidgets.QStackedWidget()
        self._empty_stack.addWidget(self.channel_list)
        self._empty_stack.addWidget(self._empty_hint)
        parent.addWidget(self._empty_stack, 1)
        self.model.rowsInserted.connect(lambda *_: self._update_empty_hint())
        self.model.rowsRemoved.connect(lambda *_: self._update_empty_hint())
        self.model.modelReset.connect(self._update_empty_hint)
        self._update_empty_hint()

    def _setup_list_toolbar(self, toolbar_layout):
        """设置频道列表的工具栏按钮（用于标题栏）"""
        tr = self.language_manager.tr
        # 打开列表按钮
        self.btn_open_list = QtWidgets.QPushButton(tr("open_list", "Open List"))
        self.btn_open_list.setStyleSheet(AppStyles.common_button_style())
        self.btn_open_list.setFixedHeight(32)
        self.btn_open_list.setMinimumWidth(60)
        self.btn_open_list.setToolTip(tr("open_list_tooltip", "Import M3U file to channel list for validation"))

        self.btn_validate = QtWidgets.QPushButton(tr("validate_button", "Validate"))
        self.btn_validate.setStyleSheet(AppStyles.common_button_style())
        self.btn_validate.setFixedHeight(32)
        self.btn_validate.setMinimumWidth(55)
        self.btn_validate.setToolTip(tr("validate_tooltip", "Validate channel effectiveness"))

        self.btn_hide_invalid = QtWidgets.QPushButton(tr("hide_invalid_button", "Hide Invalid"))
        self.btn_hide_invalid.setStyleSheet(AppStyles.common_button_style())
        self.btn_hide_invalid.setFixedHeight(32)
        self.btn_hide_invalid.setMinimumWidth(70)
        self.btn_hide_invalid.setEnabled(False)

        self.btn_save_m3u = QtWidgets.QPushButton(tr("save_m3u", "Save M3U"))
        self.btn_save_m3u.setStyleSheet(AppStyles.common_button_style())
        self.btn_save_m3u.setFixedHeight(32)
        self.btn_save_m3u.setMinimumWidth(65)
        self.btn_save_m3u.setToolTip(tr("save_m3u_tooltip", "Save channel list as M3U format"))

        self.btn_save_txt = QtWidgets.QPushButton(tr("save_txt", "Save TXT"))
        self.btn_save_txt.setStyleSheet(AppStyles.common_button_style())
        self.btn_save_txt.setFixedHeight(32)
        self.btn_save_txt.setMinimumWidth(65)
        self.btn_save_txt.setToolTip(tr("save_txt_tooltip", "Save channel list as TXT format"))

        toolbar_layout.addWidget(self.btn_open_list)
        toolbar_layout.addSpacing(6)
        toolbar_layout.addWidget(self.btn_validate)
        toolbar_layout.addSpacing(6)
        toolbar_layout.addWidget(self.btn_hide_invalid)
        toolbar_layout.addSpacing(6)
        toolbar_layout.addWidget(self.btn_save_m3u)
        toolbar_layout.addSpacing(6)
        toolbar_layout.addWidget(self.btn_save_txt)
        toolbar_layout.addSpacing(6)

        self.btn_batch_ops = QtWidgets.QPushButton(tr("batch_ops", "Batch Ops"))
        self.btn_batch_ops.setStyleSheet(AppStyles.common_button_style())
        self.btn_batch_ops.setFixedHeight(32)
        self.btn_batch_ops.setMinimumWidth(70)
        self.btn_batch_ops.setToolTip(tr("batch_ops_tooltip", "Batch operations for channels"))
        self.btn_batch_ops.setMenu(self._create_batch_menu())
        toolbar_layout.addWidget(self.btn_batch_ops)

    def _create_batch_menu(self) -> QtWidgets.QMenu:
        tr = self.language_manager.tr
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(AppStyles.common_menu_style())

        auto_classify_action = QtGui.QAction(tr("auto_classify", "Auto Classify"), self)
        auto_classify_action.triggered.connect(self._show_auto_classify_dialog)
        menu.addAction(auto_classify_action)

        clean_names_action = QtGui.QAction(tr("clean_names", "Clean Names"), self)
        clean_names_action.triggered.connect(self._show_clean_names_dialog)
        menu.addAction(clean_names_action)

        assign_fields_action = QtGui.QAction(tr("assign_fields", "Assign Fields"), self)
        assign_fields_action.triggered.connect(self._show_assign_fields_dialog)
        menu.addAction(assign_fields_action)

        match_logo_action = QtGui.QAction(tr("match_logo", "Match Logo"), self)
        match_logo_action.triggered.connect(self._auto_match_logo)
        menu.addAction(match_logo_action)

        menu.addSeparator()

        clear_params_action = QtGui.QAction(tr("clear_params", "Clear Params"), self)
        clear_params_action.triggered.connect(self._show_clear_params_dialog)
        menu.addAction(clear_params_action)

        sort_by_group_action = QtGui.QAction(tr("sort_by_group", "Sort by Group"), self)
        sort_by_group_action.triggered.connect(self._sort_by_group)
        menu.addAction(sort_by_group_action)

        return menu

    def _setup_channel_edit(self, parent: QtWidgets.QLayout) -> None:
        """配置频道编辑区域（简化版，不含GroupBox）"""
        tr = self.language_manager.tr
        # 使用垂直布局替代网格布局，更适合窄边栏
        edit_layout = QtWidgets.QVBoxLayout()
        edit_layout.setContentsMargins(0, 0, 0, 0)
        edit_layout.setSpacing(10)

        # 频道名称
        name_layout = QtWidgets.QVBoxLayout()
        name_layout.setSpacing(4)
        self.edit_name_label = QtWidgets.QLabel(f"{tr('channel_name', 'Channel Name')}:")
        self.edit_name_label.setStyleSheet(AppStyles.common_label_style())
        self.edit_name = QtWidgets.QLineEdit()
        self.edit_name.setStyleSheet(AppStyles.common_line_edit_style())
        self.edit_name.setFixedHeight(34)
        name_layout.addWidget(self.edit_name_label)
        name_layout.addWidget(self.edit_name)
        edit_layout.addLayout(name_layout)

        # 频道分组
        group_layout = QtWidgets.QVBoxLayout()
        group_layout.setSpacing(4)
        self.edit_group_label = QtWidgets.QLabel(f"{tr('channel_group', 'Channel Group')}:")
        self.edit_group_label.setStyleSheet(AppStyles.common_label_style())
        self.edit_group = QtWidgets.QLineEdit()
        self.edit_group.setStyleSheet(AppStyles.common_line_edit_style())
        self.edit_group.setFixedHeight(34)
        group_layout.addWidget(self.edit_group_label)
        group_layout.addWidget(self.edit_group)
        edit_layout.addLayout(group_layout)

        # 频道URL
        url_layout = QtWidgets.QVBoxLayout()
        url_layout.setSpacing(4)
        self.edit_url_label = QtWidgets.QLabel(f"{tr('channel_url', 'Channel URL')}:")
        self.edit_url_label.setStyleSheet(AppStyles.common_label_style())
        self.edit_url = QtWidgets.QLineEdit()
        self.edit_url.setStyleSheet(AppStyles.common_line_edit_style())
        self.edit_url.setFixedHeight(34)
        self.edit_url.installEventFilter(self._home_on_focus_out)
        url_layout.addWidget(self.edit_url_label)
        url_layout.addWidget(self.edit_url)
        edit_layout.addLayout(url_layout)

        # TVG-ID
        tvg_layout = QtWidgets.QVBoxLayout()
        tvg_layout.setSpacing(4)
        self.edit_tvg_id_label = QtWidgets.QLabel("TVG-ID:")
        self.edit_tvg_id_label.setStyleSheet(AppStyles.common_label_style())
        self.edit_tvg_id = QtWidgets.QLineEdit()
        self.edit_tvg_id.setStyleSheet(AppStyles.common_line_edit_style())
        self.edit_tvg_id.setFixedHeight(34)
        tvg_layout.addWidget(self.edit_tvg_id_label)
        tvg_layout.addWidget(self.edit_tvg_id)
        edit_layout.addLayout(tvg_layout)

        # Logo URL
        logo_layout = QtWidgets.QVBoxLayout()
        logo_layout.setSpacing(4)
        self.edit_logo_label = QtWidgets.QLabel(f"{tr('logo_address', 'Logo Address')}:")
        self.edit_logo_label.setStyleSheet(AppStyles.common_label_style())
        self.edit_logo = QtWidgets.QLineEdit()
        self.edit_logo.setStyleSheet(AppStyles.common_line_edit_style())
        self.edit_logo.setFixedHeight(34)
        self.edit_logo.installEventFilter(self._home_on_focus_out)
        logo_layout.addWidget(self.edit_logo_label)
        logo_layout.addWidget(self.edit_logo)
        edit_layout.addLayout(logo_layout)

        # Catchup Source
        catchup_layout = QtWidgets.QVBoxLayout()
        catchup_layout.setSpacing(4)
        self.edit_catchup_label = QtWidgets.QLabel(f"{tr('catchup_source', 'Catchup Source')}:")
        self.edit_catchup_label.setStyleSheet(AppStyles.common_label_style())
        self.edit_catchup = QtWidgets.QLineEdit()
        self.edit_catchup.setStyleSheet(AppStyles.common_line_edit_style())
        self.edit_catchup.setFixedHeight(34)
        self.edit_catchup.installEventFilter(self._home_on_focus_out)
        catchup_layout.addWidget(self.edit_catchup_label)
        catchup_layout.addWidget(self.edit_catchup)
        edit_layout.addLayout(catchup_layout)

        # 增加一些垂直空间，让内容分布更均匀
        edit_layout.addStretch(1)

        # 保存按钮
        self.btn_save_channel = QtWidgets.QPushButton(tr("save_changes", "Save Changes"))
        self.btn_save_channel.setStyleSheet(AppStyles.common_button_style())
        self.btn_save_channel.setFixedHeight(40)
        self.btn_save_channel.setDefault(True)
        self.btn_save_channel.clicked.connect(self._on_save_channel)
        edit_layout.addWidget(self.btn_save_channel)

        parent.addLayout(edit_layout)

    def _setup_shortcuts(self):
        """设置快捷键

        注意：Ctrl+S/Ctrl+F/Ctrl+A/Delete 不使用 QShortcut，
        因为 QShortcut 会在文本控件之前消费按键事件，导致编辑框无法输入。
        改用 keyPressEvent 处理，让文本控件优先处理按键。
        """
        pass

    def _style_sub_dialog(self, dialog):
        """为子对话框内部控件统一设置样式"""
        for cb in dialog.findChildren(QtWidgets.QCheckBox):
            cb.setStyleSheet(AppStyles.common_check_box_style())
        for rb in dialog.findChildren(QtWidgets.QRadioButton):
            rb.setStyleSheet(AppStyles.common_check_box_style())
        for btn in dialog.findChildren(QtWidgets.QPushButton):
            btn.setStyleSheet(AppStyles.common_button_style())
        for le in dialog.findChildren(QtWidgets.QLineEdit):
            le.setStyleSheet(AppStyles.common_line_edit_style())
        for combo in dialog.findChildren(QtWidgets.QComboBox):
            combo.setStyleSheet(AppStyles.common_combo_box_style())
        for tw in dialog.findChildren(QtWidgets.QTableWidget):
            tw.setStyleSheet(AppStyles.list_style())
            tw.horizontalHeader().setStyleSheet(AppStyles.list_style())
        for lbl in dialog.findChildren(QtWidgets.QLabel):
            if lbl.objectName() != 'dialogTitleBar':
                lbl.setStyleSheet(AppStyles.common_label_style())

    def _exec_themed_dialog(self, dialog):
        """执行对话框并注册/注销ThemeManager"""
        self._style_sub_dialog(dialog)
        from ..theme_manager import get_theme_manager
        tm = None
        try:
            tm = get_theme_manager()
            tm.register_window(dialog)
        except Exception:
            tm = None
        dialog.exec()
        if tm:
            try:
                tm.unregister_window(dialog)
            except Exception as e:
                logger.debug(f"_exec_themed_dialog: {e}")

    def _update_empty_hint(self):
        """更新空列表提示可见性

        空列表有两种原因：还没扫描/打开列表，或「只看有效」把疑似与无效都滤掉了。
        后者要让用户知道数据还在、只是被筛选隐藏。
        """
        if not hasattr(self, '_empty_stack'):
            return
        if self.model.rowCount() == 0:
            tr = self.language_manager.tr
            if getattr(self.model, '_is_hiding_invalid', False):
                self._empty_hint.setText(tr(
                    "empty_list_valid_only_hint",
                    "当前筛选下没有确证有效的频道；再点一次「显示全部」恢复完整列表",
                ))
            else:
                self._empty_hint.setText(tr(
                    "empty_list_hint", "输入地址后点击扫描，或打开已有列表"
                ))
            self._empty_stack.setCurrentIndex(1)
        else:
            self._empty_stack.setCurrentIndex(0)

    def _reset_cursor_to_home(self):
        """将所有URL输入框的光标移到开头，使长文本从起始位置显示"""
        for widget in (self.user_agent_input, self.referer_input,
                       getattr(self, 'edit_url', None), getattr(self, 'edit_logo', None)):
            if widget and isinstance(widget, QtWidgets.QLineEdit):
                widget.setCursorPosition(0)
        self.ip_range_input.setCursorPosition(0)
