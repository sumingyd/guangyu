"""面板域：底部控制台与两侧面板的构建和尺寸维护。

原先由 ControlPanelMixin / PlaylistPanelMixin 两个类分摊，但它们都是同一类作业：
创建 QDockWidget、按字号/缩放刷新固定尺寸、维护 floating_dock 的宽度与高度链路，
并共享 CTRL_BUTTON_* / CHANNEL_LOGO_* / PROGRAM_DESC_HEIGHT 等尺寸基线常量。
合并后「三块面板的构建与度量」由同一协作对象负责。
"""

from PySide6.QtCore import QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QComboBox, QDockWidget, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QMenu, QPushButton,
    QSizePolicy, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)
try:
    from shiboken6 import isValid as _shiboken_isvalid
except ImportError:
    _shiboken_isvalid = None

from core.application_state import app_state
from core.log_manager import global_logger as logger
from ui.elided_label import ElidedLabel
from ui.empty_state import EmptyStateLabel
from ui.media_chips import MediaChips
from ui.styles import AppStyles
from ui.volume_slider import VolumeSlider
from utils.delay_constants import DelayMs
from utils.platform_utils import is_android

from .context_mixin import PlayerContextMixin



class DockPanelMixin(PlayerContextMixin):
    """面板域：底栏控制台 + EPG/频道列表侧栏的构建与度量。"""

    # ---- 本域持有的面板尺寸基线、底栏控件、EPG/频道面板控件与编辑态下标 ----
    PROGRAM_DESC_HEIGHT = 48
    CHANNEL_LOGO_WIDTH = 100
    CHANNEL_LOGO_HEIGHT = 36
    CTRL_BUTTON_WIDTH = 30
    CTRL_BUTTON_HEIGHT = 26
    channel_name = None
    channel_logo = None
    video_info = None
    audio_info = None
    network_info = None
    buffer_info = None
    current_program = None
    program_desc = None
    time_label = None
    remain_label = None
    catchup_indicator = None
    program_progress = None
    progress_start = None
    progress_end = None
    play_button = None
    volume_slider = None
    volume_button = None
    speed_button = None
    exit_catchup_button = None
    audio_track_button = None
    sub_track_button = None
    aspect_button = None
    pip_button = None
    fullscreen_button = None
    stop_button = None
    prev_ch_button = None
    next_ch_button = None
    epg_content = None
    epg_empty_label = None
    epg_date_label = None
    epg_title = None
    epg_prev_day = None
    epg_next_day = None
    playlist_title = None
    playlist_tab = None
    playlist_list_widget = None
    epg_list_widget = None
    playlist_new_url_edit = None
    playlist_new_name_edit = None
    epg_new_url_edit = None
    epg_new_name_edit = None
    _playlist_add_btn = None
    _epg_add_btn = None
    _editing_playlist_index = -1
    _editing_epg_index = -1
    # 紧凑控制条会临时隐藏这些行，需保留引用以便切回完整形态时恢复
    _media_sep = None
    _info_sep = None
    _control_bar_compact = False

    # ---------------------------------------------------------------
    # 底部控制台：媒体徽章、节目信息与控制行
    # ---------------------------------------------------------------

    """从 IPTVPlayer 提取的底部控制面板UI构建职责"""

    def _create_bottom_panel(self, show=True):
        """创建底部悬浮控制面板"""

        self._create_panel(show=show)


    def _create_panel(self, show=True):
        """创建底部控制面板（QDockWidget 停靠底部）"""
        tr = self.language_manager.tr

        floating_container = QWidget()
        floating_container.setObjectName("panelContainer")
        floating_container.setStyleSheet("background-color: transparent; border: none;")
        floating_container.setMinimumHeight(120)
        floating_container.setMinimumWidth(360)
        floating_container.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.floating_layout = QVBoxLayout(floating_container)
        self.floating_layout.setContentsMargins(8, 8, 8, 8)
        self.floating_layout.setSpacing(3)

        self._create_media_row()

        from ui.floating_dialog import FloatingDockWidget
        self.floating_dock = FloatingDockWidget(tr("control_panel", "Control Panel"), self)
        self.floating_dock.setWidget(floating_container)
        self.floating_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable | QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.floating_dock.setObjectName("floating_dock")
        if hasattr(self, 'floating_panel'):
            self.floating_panel = None
        self.floating_panel = self.floating_dock

        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.floating_dock)
        self.floating_dock.setFloating(True)
        # 构造期徽章行可能已按两行定高，但底栏这时才存在：补一次高度同步
        self._on_media_chips_height_changed(self.media_chips.height())
        if not show:
            self.floating_dock.hide()


    def _control_panel_ui_metrics(self):
        """控制栏尺寸基线：逻辑屏宽因子 × 用户界面缩放档位。

        QSS 内的字号/内边距由 ui/typography 的统一拦截器换算；这里负责
        setFixedSize / setIconSize 这类样式表管不到的固定尺寸，两处不能重复乘。
        """
        from utils.platform_utils import get_effective_ui_scale
        from ui.typography import text_factor
        scale = get_effective_ui_scale()
        # 只有字号档位偏大时才用字体实际高度兜底；标准档保持既有观感不变，
        # 避免「字号设置」本身把默认界面改高。
        try:
            text_h = self.fontMetrics().height()
        except Exception:
            text_h = 18
        min_text_h = (text_h + 12) if text_factor() > 1.0 else 0
        return {
            'scale': scale,
            'button_w': max(25, int(round(self.CTRL_BUTTON_WIDTH * scale))),
            'button_h': max(22, int(round(self.CTRL_BUTTON_HEIGHT * scale)), min_text_h),
            'icon': max(14, int(round(16 * scale))),
            'info_h': max(16, int(round(22 * scale)), min_text_h),
            'logo_w': max(40, int(round(self.CHANNEL_LOGO_WIDTH * scale))),
            'logo_h': max(20, int(round(self.CHANNEL_LOGO_HEIGHT * scale))),
            'volume_w': max(64, int(round(90 * scale))),
            'spacing': max(4, int(round(6 * scale))),
        }

    def refresh_control_panel_metrics(self):
        """字号/缩放在运行期变更后重算控制栏与信息行的固定尺寸。"""
        metrics = self._control_panel_ui_metrics()
        icon_size = QSize(metrics['icon'], metrics['icon'])
        for name in (
            'prev_ch_button', 'play_button', 'next_ch_button', 'stop_button',
            'record_button', 'volume_button', 'more_button', 'fullscreen_button',
        ):
            btn = getattr(self, name, None)
            if btn is None:
                continue
            btn.setIconSize(icon_size)
            btn.setFixedSize(metrics['button_w'], metrics['button_h'])
        slider = getattr(self, 'volume_slider', None)
        if slider is not None:
            slider.setFixedWidth(metrics['volume_w'])
        for name in ('video_info', 'audio_info', 'network_info', 'buffer_info'):
            label = getattr(self, name, None)
            if label is not None:
                # 各段宽度由徽章行统一分配，这里只同步行高，
                # 避免「特大」字号 + 高 DPI 时文字被面板右边界硬裁。
                label.setFixedHeight(metrics['info_h'])
        chips = getattr(self, 'media_chips', None)
        if chips is not None:
            chips.set_item_height(metrics['info_h'])
        desc = getattr(self, 'program_desc', None)
        if desc is not None:
            desc.setFixedHeight(self._scaled_program_desc_height())
        if chips is not None:
            chips.relayout()
        logo = getattr(self, 'channel_logo', None)
        if logo is not None:
            logo.setFixedSize(metrics['logo_w'], metrics['logo_h'])
        row = getattr(self, 'control_row', None)
        if row is not None and not is_android():
            row.setSpacing(metrics['spacing'])
        # 录制按钮按状态会变宽（红点 + 计时），统一重算后按当前状态恢复
        ctrl = getattr(self, 'recording_ctrl', None)
        service = getattr(ctrl, 'service', None)
        if service is not None:
            try:
                self._update_record_button(service.active_count(), service.elapsed_seconds())
            except Exception as e:
                logger.debug(f"刷新录制按钮尺寸失败: {e}")

    def set_control_bar_density(self, compact: bool):
        """切换控制条密度：紧凑形态隐藏媒体徽章行与简介行，只留频道信息与控制行。

        布局主题（PotPlayer/媒体中心/极简）用它把底栏压成一条细控制条；
        控件本身不销毁，切回经典主题时原样恢复。
        """
        compact = bool(compact)
        if getattr(self, '_control_bar_compact', False) == compact:
            return
        self._control_bar_compact = compact
        chips = getattr(self, 'media_chips', None)
        if chips is not None:
            chips.setVisible(not compact)
        for name in ('_media_sep', '_info_sep'):
            sep = getattr(self, name, None)
            if sep is not None:
                sep.setVisible(not compact)
        desc = getattr(self, 'program_desc', None)
        if desc is not None:
            desc.setVisible(not compact)
        layout = getattr(self, 'floating_layout', None)
        if layout is not None:
            layout.setContentsMargins(*((4, 4, 4, 4) if compact else (8, 8, 8, 8)))
            layout.setSpacing(2 if compact else 3)
        dock = getattr(self, 'floating_dock', None)
        container = dock.widget() if dock is not None else None
        if container is not None:
            container.setMinimumHeight(0 if compact else 120)
        row = getattr(self, 'control_row', None)
        if row is not None:
            row.setSpacing(4 if compact else (8 if is_android() else 6))
        self._on_media_chips_height_changed(0)
        try:
            self.update_floating_position()
        except Exception as e:
            logger.debug(f"切换控制条密度后重排失败: {e}")

    def _on_media_chips_height_changed(self, height):
        """徽章行从一行变两行（或反过来）时，浮动底栏要跟着长/缩。

        底栏是独立浮动窗口，内容尺寸变化不会自动改变窗口高度；
        不跟就会把第二行徽章裁掉。这里延后一帧，等布局把新高度算进去。
        """
        if getattr(self, '_chips_dock_sync_pending', False):
            return
        self._chips_dock_sync_pending = True
        from utils.thread_safety import safe_single_shot
        safe_single_shot(0, self, self._sync_media_chips_dock_height)

    def _sync_media_chips_dock_height(self, attempt=0):
        self._chips_dock_sync_pending = False
        dock = getattr(self, 'floating_dock', None)
        if dock is None:
            return
        container = dock.widget()
        if container is None:
            return
        try:
            layout = container.layout()
            if layout is not None:
                layout.invalidate()
                layout.activate()
            # 底栏窗口的 sizeHint 会晚一帧才反映子控件新高度，
            # 直接按容器内容高度 + 原有边框补，避免第二行刚出现时被裁一下
            content_h = container.sizeHint().height()
            frame = max(0, dock.height() - container.height())
            target = max(content_h + frame, dock.sizeHint().height())
            if target > 0 and dock.height() != target:
                dock.resize(dock.width(), target)
            # 首帧布局可能还没算完，再看一次；只重试一次，避免反复触发
            if attempt < 1:
                from utils.thread_safety import safe_single_shot
                safe_single_shot(
                    60, self,
                    lambda: self._sync_media_chips_dock_height(attempt + 1),
                )
        except Exception as e:
            logger.debug(f"调整底栏高度失败: {e}")

    def _create_media_row(self):
        """创建媒体信息行（每项一枚低对比小胶囊）"""
        tr = self.language_manager.tr
        info_h = self._control_panel_ui_metrics()['info_h']

        self.media_row = QHBoxLayout()
        self.media_row.setSpacing(6)

        self.media_chips = MediaChips()
        self.media_chips.set_item_height(info_h)
        self.media_chips.heightChanged.connect(self._on_media_chips_height_changed)

        # 沿用旧控件名：setText 会被拆成一组独立徽章
        self.video_info = self.media_chips.group('video')
        self.video_info.setToolTip(tr('tooltip_video_info', '视频信息'))
        self.video_info.setText(tr('not_playing', 'Not playing'))

        self.hdr_badge = self.media_chips.hdr_chip
        self.hdr_badge.setToolTip(tr('tooltip_hdr', 'HDR状态'))
        self.hdr_badge.hide()

        self.audio_info = self.media_chips.group('audio')
        self.audio_info.setToolTip(tr('tooltip_audio_info', '音频信息'))
        self.audio_info.setText("--")

        self.network_info = self.media_chips.group('network')
        self.network_info.setToolTip(tr('tooltip_network_info', '网络信息'))
        self.network_info.setText("--")

        self.buffer_info = self.media_chips.buffer_chip
        self.buffer_info.setToolTip(tr('tooltip_buffer_info', '缓冲信息'))
        self.buffer_info.hide()

        self.media_row.addWidget(self.media_chips, 1)
        self.floating_layout.addLayout(self.media_row)

        line1 = QFrame()
        line1.setFrameShape(QFrame.Shape.HLine)
        line1.setStyleSheet(AppStyles.player_line_style())
        self._media_sep = line1
        self.floating_layout.addWidget(line1)

        self._create_info_row()


    def _scaled_program_desc_height(self):
        """简介行高度按两行实际行高计算，随字号档位放大，避免第二行被裁。"""
        try:
            line_h = self.fontMetrics().lineSpacing()
            return max(self.PROGRAM_DESC_HEIGHT, line_h * 2 + 4)
        except Exception:
            return self.PROGRAM_DESC_HEIGHT

    def _create_info_row(self):
        """创建节目信息行"""
        tr = self.language_manager.tr

        info_layout = QHBoxLayout()
        info_layout.setSpacing(12)

        self.channel_logo = QLabel()
        self.channel_logo.setStyleSheet(AppStyles.player_channel_logo_style())
        self.channel_logo.setFixedSize(
            self._control_panel_ui_metrics()['logo_w'],
            self._control_panel_ui_metrics()['logo_h'],
        )
        self.channel_logo.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignHCenter)
        from utils.general_utils import set_default_channel_logo
        logo_metrics = self._control_panel_ui_metrics()
        set_default_channel_logo(
            self.channel_logo,
            max(60, int(round(100 * logo_metrics['scale']))),
            max(24, int(round(36 * logo_metrics['scale']))),
        )
        info_layout.addWidget(self.channel_logo, 0, Qt.AlignmentFlag.AlignVCenter)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        text_layout.setContentsMargins(0, 0, 0, 0)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.channel_name = ElidedLabel(tr("no_channel_selected", "No channel selected"), full_text_hint=True)
        self.channel_name.setObjectName("channel_name")
        self.channel_name.setStyleSheet(AppStyles.player_channel_name_style())
        # 不再写死最大宽度：按完整文本参与布局，只有整行真的放不下时才省略（保留 tooltip）
        row1.addWidget(self.channel_name, 0)
        self.current_program = ElidedLabel("")
        self.current_program.setObjectName("current_program")
        self.current_program.setStyleSheet(AppStyles.player_program_style())
        self.current_program.setAutoFillBackground(False)
        self.current_program.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.current_program.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        row1.addWidget(self.current_program, 1)
        self.time_label = QLabel("--:-- - --:--")
        self.time_label.setStyleSheet(AppStyles.player_time_badge_style())
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row1.addWidget(self.time_label, 0)
        self.catchup_indicator = QLabel("")
        self.catchup_indicator.setStyleSheet(AppStyles.player_catchup_indicator_style())
        self.catchup_indicator.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.catchup_indicator.hide()
        row1.addWidget(self.catchup_indicator, 0)
        self.remain_label = QLabel(tr("waiting_to_play", "Waiting to play..."))
        self.remain_label.setStyleSheet(AppStyles.player_status_badge_style())
        self.remain_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.remain_label.setMinimumWidth(70)
        # 字号放大后「播放中...」的宽度会超过旧的 70px 下限，行内空间不足时
        # QLabel 默认会被压到 minimumWidth。改为 Minimum 横向策略，让省略发生在
        # channel_name / current_program 上，状态徽标始终按 sizeHint 显示完整文字。
        self.remain_label.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        row1.addWidget(self.remain_label, 0)
        text_layout.addLayout(row1)

        self.program_desc = QLabel(tr("open_playlist_or_import", "Open a channel list file or import channels to start watching"))
        self.program_desc.setObjectName("program_desc")
        self.program_desc.setStyleSheet(AppStyles.player_program_desc_style())
        self.program_desc.setWordWrap(True)
        self.program_desc.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.program_desc.setFixedHeight(self._scaled_program_desc_height())
        self.program_desc.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        # 空态引导 CTA：文案为引导语时可点击打开订阅；业务描述更新无需感知
        self.program_desc.setCursor(Qt.CursorShape.PointingHandCursor)
        self.program_desc.setToolTip(tr("tooltip_open_playlist_cta", "点击打开订阅文件"))
        self.program_desc.mousePressEvent = self._on_program_desc_clicked
        self.program_desc.enterEvent = self._on_program_desc_enter
        text_layout.addWidget(self.program_desc, 0, Qt.AlignmentFlag.AlignTop)

        info_layout.addLayout(text_layout)

        info_widget = QWidget()
        info_widget.setLayout(info_layout)
        info_widget.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.floating_layout.addWidget(info_widget)

        line2 = QFrame()
        line2.setFrameShape(QFrame.Shape.HLine)
        line2.setStyleSheet(AppStyles.player_line_style())
        self._info_sep = line2
        self.floating_layout.addWidget(line2)

        self._create_control_row()


    def _create_control_row(self):
        """创建控制行"""
        tr = self.language_manager.tr

        self.control_row = QHBoxLayout()
        # 间距随按钮一起收紧（Windows 桌面）；Android/TV 保持原间距
        self.control_row.setSpacing(6 if not is_android() else 8)

        btn_color = AppStyles.get_color('player_panel_text')
        # 按「逻辑屏宽 × 用户界面缩放」分级：按钮、图标与全屏精简模式统一套用
        metrics = self._control_panel_ui_metrics()
        btn_w = metrics['button_w']
        btn_h = metrics['button_h']
        btn_icon_size = QSize(metrics['icon'], metrics['icon'])
        if is_android():
            btn_icon_size = QSize(28, 28)
            btn_w = max(btn_w, 48)
            btn_h = max(btn_h, 48)
        self.prev_ch_button = QToolButton()
        self.prev_ch_button.setIcon(QIcon(AppStyles.get_icon('prev', btn_color)))  # type: ignore[arg-type]
        self.prev_ch_button.setIconSize(btn_icon_size)
        self.prev_ch_button.setFixedSize(btn_w, btn_h)
        self.prev_ch_button.setStyleSheet(AppStyles.player_button_style())
        self.prev_ch_button.clicked.connect(lambda: self._switch_channel_safe(-1))
        self.prev_ch_button.setToolTip(tr("panel_prev_ch", "上一频道"))
        self.control_row.addWidget(self.prev_ch_button)

        self.play_button = QToolButton()
        self.play_button.setIcon(QIcon(AppStyles.get_icon(AppStyles.play_icon_name(False, False), btn_color)))  # type: ignore[arg-type]
        self.play_button.setIconSize(btn_icon_size)
        self.play_button.setFixedSize(btn_w, btn_h)
        self.play_button.setStyleSheet(AppStyles.player_button_style())
        self.play_button.clicked.connect(self.toggle_play)
        self.play_button.setToolTip(tr("panel_play", "播放/暂停"))
        self.control_row.addWidget(self.play_button)

        self.next_ch_button = QToolButton()
        self.next_ch_button.setIcon(QIcon(AppStyles.get_icon('next', btn_color)))  # type: ignore[arg-type]
        self.next_ch_button.setIconSize(btn_icon_size)
        self.next_ch_button.setFixedSize(btn_w, btn_h)
        self.next_ch_button.setStyleSheet(AppStyles.player_button_style())
        self.next_ch_button.clicked.connect(lambda: self._switch_channel_safe(1))
        self.next_ch_button.setToolTip(tr("panel_next_ch", "下一频道"))
        self.control_row.addWidget(self.next_ch_button)

        self.stop_button = QToolButton()
        self.stop_button.setIcon(QIcon(AppStyles.get_icon('stop', btn_color)))  # type: ignore[arg-type]
        self.stop_button.setIconSize(btn_icon_size)
        self.stop_button.setFixedSize(btn_w, btn_h)
        self.stop_button.setStyleSheet(AppStyles.player_button_style())
        self.stop_button.clicked.connect(self.stop_playback)
        self.stop_button.setToolTip(tr("panel_stop", "停止"))
        self.control_row.addWidget(self.stop_button)

        # 录制按钮：常态是红点，录制中显示计时；点击停止当前频道的录制
        self.record_button = QToolButton()
        self.record_button.setIcon(QIcon(AppStyles.get_icon(
            'record', AppStyles._get_colors().get('error', '#f44336'))))  # type: ignore[arg-type]
        self.record_button.setIconSize(btn_icon_size)
        self.record_button.setFixedSize(btn_w, btn_h)
        self.record_button.setStyleSheet(AppStyles.player_button_style())
        self.record_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.record_button.clicked.connect(self._on_record_button_clicked)
        self.record_button.setToolTip(tr("recording_start_hint", "开始录制当前频道"))
        self.control_row.addWidget(self.record_button)

        self.progress_group = QHBoxLayout()
        self.progress_group.setSpacing(4)

        self.progress_start = QLabel("--:--:--")
        self.progress_start.setStyleSheet(AppStyles.player_progress_label_style())
        self.progress_group.addWidget(self.progress_start)

        from ui.cache_progress_slider import CacheProgressSlider
        self.program_progress = CacheProgressSlider(Qt.Orientation.Horizontal)
        self.program_progress.setRange(0, 3600)
        self.program_progress.setValue(0)
        self.program_progress.setSingleStep(1)
        self.program_progress.setPageStep(30)
        self.program_progress.setStyleSheet(AppStyles.player_slider_style())
        self.program_progress.set_cache_color(AppStyles._get_colors().get('player_cache_bar', 'rgba(106,158,255,0.4)'))
        self.program_progress.set_tooltip_formatter(self._format_preview_text)
        self.program_progress.sliderReleased.connect(self.on_progress_slider_released)
        self.program_progress.sliderPressed.connect(self._on_progress_slider_pressed)
        self.program_progress.seek_blocked.connect(self._on_progress_seek_blocked)
        self.program_progress.preview_position_changed.connect(self._on_progress_preview)
        self._progress_total_seconds = 3600
        self.progress_group.addWidget(self.program_progress, 1)

        self.progress_end = QLabel("--:--:--")
        self.progress_end.setStyleSheet(AppStyles.player_progress_label_style())
        self.progress_group.addWidget(self.progress_end)

        self.control_row.addLayout(self.progress_group, 1)

        self.volume_button = QToolButton()
        self.volume_button.setIcon(QIcon(AppStyles.get_icon('volume', btn_color)))  # type: ignore[arg-type]
        self.volume_button.setIconSize(btn_icon_size)
        self.volume_button.setFixedSize(btn_w, btn_h)
        self.volume_button.setStyleSheet(AppStyles.player_button_style())
        self.volume_button.clicked.connect(self.toggle_mute)
        self.volume_button.setToolTip(tr("panel_volume", "音量"))
        self.control_row.addWidget(self.volume_button)

        self.volume_slider = VolumeSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(80)
        self.volume_slider.setFixedWidth(metrics['volume_w'])
        self.volume_slider.setStyleSheet(AppStyles.player_volume_slider_style())
        self.volume_slider.setToolTip(tr("panel_volume_slider", "音量调节"))
        self.volume_slider.set_bubble_parent(getattr(self, 'floating_panel', None))
        self.volume_slider.valueChanged.connect(self.set_volume)
        self.control_row.addWidget(self.volume_slider)

        # speed/aspect/exit_catchup 已全部收入“更多”菜单，不再实例化隐藏控件；
        # 类属性保留为 None，旧引用按可选控件处理。

        self._create_more_menu()

        self.more_button = QToolButton()
        self.more_button.setIcon(QIcon(AppStyles.get_icon('more', btn_color)))  # type: ignore[arg-type]
        self.more_button.setIconSize(btn_icon_size)
        self.more_button.setFixedSize(btn_w, btn_h)
        self.more_button.setStyleSheet(AppStyles.player_button_style())
        self.more_button.clicked.connect(self._show_more_menu)
        self.more_button.setToolTip(tr("panel_more", "更多"))
        self.control_row.addWidget(self.more_button)

        self.fullscreen_button = QToolButton()
        self.fullscreen_button.setIcon(QIcon(AppStyles.get_icon('fullscreen', btn_color)))  # type: ignore[arg-type]
        self.fullscreen_button.setIconSize(btn_icon_size)
        self.fullscreen_button.setFixedSize(btn_w, btn_h)
        self.fullscreen_button.setStyleSheet(AppStyles.player_button_style())
        self.fullscreen_button.clicked.connect(self.toggle_fullscreen)
        self.fullscreen_button.setToolTip(tr("panel_fullscreen", "全屏"))
        self.control_row.addWidget(self.fullscreen_button)

        self.floating_layout.addLayout(self.control_row)

    def _on_record_button_clicked(self):
        ctrl = getattr(self, 'recording_ctrl', None)
        if ctrl is not None:
            ctrl.toggle_current()

    def _update_record_button(self, active: int, elapsed: float):
        """按录制状态刷新控制条红点：录制中显示「00:12:34」，停止后回到单图标。"""
        btn = getattr(self, 'record_button', None)
        if btn is None:
            return
        from services.recording_planner import format_duration
        metrics = self._control_panel_ui_metrics()
        btn_h = metrics['button_h']
        btn_w = metrics['button_w']
        tr = self.language_manager.tr
        if active:
            red = AppStyles._get_colors().get('error', '#f44336')
            text = format_duration(elapsed)
            btn.setIcon(QIcon(AppStyles.get_icon('record', red)))  # type: ignore[arg-type]
            btn.setText(f" {text}")
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            btn.setToolTip(tr("recording_stop_hint", "录制中 {time}，点击停止").replace('{time}', text))
            extra = QFontMetrics(btn.font()).horizontalAdvance(text) + 10
            btn.setFixedSize(btn_w + extra, btn_h)
        else:
            btn.setIcon(QIcon(AppStyles.get_icon(
                'record', AppStyles._get_colors().get('error', '#f44336'))))  # type: ignore[arg-type]
            btn.setText('')
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            btn.setToolTip(tr("recording_start_hint", "开始录制当前频道"))
            btn.setFixedSize(btn_w, btn_h)

    def _update_fullscreen_button_hint(self):
        """全屏按钮的提示语跟随状态（全屏时提示退出全屏）。

        只改提示文案，不再像旧的全屏精简模式那样隐藏进度条与部分按钮：
        窗口模式与全屏模式的底栏控件集合必须保持一致。
        """
        btn = getattr(self, 'fullscreen_button', None)
        if btn is None:
            return
        tr = self.language_manager.tr
        if getattr(self, 'is_fullscreen', False):
            btn.setToolTip(tr("panel_exit_fullscreen", "退出全屏"))
        else:
            btn.setToolTip(tr("panel_fullscreen", "全屏"))


    def _create_more_menu(self):
        """创建“更多”菜单：收纳次级控制按钮（倍速/比例/音轨/字幕/画中画/退出回看）"""

        self._more_menu = QMenu(self)
        self._more_menu.setStyleSheet(AppStyles.player_menu_bar_style())
        mc = self.media_ctrl
        for key, fallback, slot in (
            ("panel_speed", "播放速度", mc.show_speed_menu),
            ("panel_aspect", "画面比例", mc.show_aspect_menu),
            ("panel_audio_track", "音轨", mc.show_audio_track_menu),
            ("panel_subtitle", "字幕", mc.show_sub_track_menu),
            ("panel_pip", "画中画", self.pip_ctrl.toggle),
        ):
            act = self._more_menu.addAction(self.language_manager.tr(key, fallback), slot)
            # 记录 (key, fallback) 供语言切换时刷新文案
            act.setData((key, fallback))
        self._more_menu.addSeparator()
        self._more_catchup_action = self._more_menu.addAction(
            self.language_manager.tr("panel_exit_catchup", "退出回看"), self.exit_catchup
        )
        self._more_catchup_action.setData(("panel_exit_catchup", "退出回看"))
        self._more_catchup_action.setVisible(False)

    def _show_more_menu(self):
        """弹出“更多”菜单（向上弹出，避免被屏幕底部裁剪）"""

        menu = self._more_menu
        btn = self.more_button
        menu.adjustSize()
        top_left = btn.mapToGlobal(btn.rect().topLeft())
        y = top_left.y() - menu.height() - 4
        if y < 0:
            y = btn.mapToGlobal(btn.rect().bottomLeft()).y()
        menu.exec(QPoint(top_left.x(), y))

    def _set_exit_catchup_visible(self, visible: bool, text: str = None):
        """回看/时移模式切换时同步“更多”菜单中的退出项。

        退出回看已完全收入“更多”菜单（不再有独立按钮），
        菜单项的可见性与文案是唯一事实来源。
        """
        action = getattr(self, '_more_catchup_action', None)
        if action is not None:
            action.setVisible(visible)
            if text is not None:
                action.setText(text)

    def _is_program_desc_cta(self) -> bool:
        """节目描述当前是否为空态引导文案（与语言切换无关，直接比较 tr 结果）"""
        if not hasattr(self, 'program_desc'):
            return False
        cta_text = self.language_manager.tr(
            "open_playlist_or_import", "Open a channel list file or import channels to start watching"
        )
        return self.program_desc.text() == cta_text

    def _on_program_desc_clicked(self, event):
        """空态引导文案可点击：打开订阅选择；业务描述文本走 QLabel 默认行为"""
        if event.button() == Qt.MouseButton.LeftButton and self._is_program_desc_cta():
            event.accept()
            self.open_playlist()
            return
        QLabel.mousePressEvent(self.program_desc, event)

    def _on_program_desc_enter(self, event):
        """悬停时按文案判断手型光标与提示，避免业务描述残留 CTA 交互暗示"""
        if self._is_program_desc_cta():
            self.program_desc.setCursor(Qt.CursorShape.PointingHandCursor)
            self.program_desc.setToolTip(self.language_manager.tr("tooltip_open_playlist_cta", "点击打开订阅文件"))
        else:
            self.program_desc.setCursor(Qt.CursorShape.ArrowCursor)
            self.program_desc.setToolTip("")
        QLabel.enterEvent(self.program_desc, event)


    # ---------------------------------------------------------------
    # EPG 侧栏与频道列表面板、页签与视图按钮
    # ---------------------------------------------------------------

    """从 IPTVPlayer 提取的播放列表面板和EPG面板UI构建职责"""

    # 页签按钮除图标与文字外的固定开销，与 AppStyles.tab_button_style 一一对应：
    # 图标与文字间距 4px、padding 1px 3px、边框 2px。
    _TAB_ICON_GAP = 4
    _TAB_CHROME = _TAB_ICON_GAP + 3 * 2 + 2 * 2
    _TAB_ROW_GAP = 2
    _PLAYLIST_PANEL_MIN_W = 200
    # 频道列表面板基准宽度：首次显示、没有用户设置时都用它，各平台一致。
    _PLAYLIST_PANEL_WIDTH = 280

    def _playlist_tab_row_width(self, buttons):
        """页签行所需宽度：只按文字宽度与写死的内边距算，不经过 QStyle。

        QToolButton.sizeHint() 内含平台样式的内边距：同样四个两字页签，
        Windows 上每个约 75px（文字本身只有 22px），macOS 的 QMacStyle 更宽。
        拿它当面板最小宽度，会让「频道列表」被样式推着变宽（实测 Windows
        322px、macOS 约 340px），与左侧节目单完全不成比例，还会被存进配置
        一直沿用。这里改成「文字 + 图标 + QSS 里写死的 padding/边框」，
        各平台同一套换算。

        条目数只是辅助信息，不参与计算：面板窄了让按钮自己省略文字，
        而不是反过来把面板撑宽。
        """
        total = 3 * self._TAB_ROW_GAP
        for btn in buttons or []:
            try:
                text = getattr(btn, '_gy_base_label', '') or btn.text()
                total += btn.fontMetrics().horizontalAdvance(text)
                total += btn.iconSize().width() + self._TAB_CHROME
            except RuntimeError:
                continue
        return total

    def _playlist_panel_content_min_width(self):
        """面板最小宽度：页签行放不下时靠省略文字，绝不超过基准宽度。

        否则英文界面或放大字号下，四个页签的宽度又会让频道列表比节目单宽一倍。
        """
        row_min = getattr(self, '_playlist_tab_row_min', 0)
        return min(self._PLAYLIST_PANEL_WIDTH,
                   max(self._PLAYLIST_PANEL_MIN_W, row_min + 16))

    def _apply_playlist_panel_base_width(self, dock):
        """首次显示前按基准宽度定宽，返回最终宽度。

        QDockWidget 第一次 show 会按容器 sizeHint 开窗。页签行、频道列表的
        sizeHint 都比基准宽度大（干净安装也会），所以宽度不能等首次布局自己
        算，必须在显示前显式定一次；之后用户拖拽仍以新宽度为准。
        """
        dock.resize(self._PLAYLIST_PANEL_WIDTH, dock.height())
        return dock.width()

    def _create_epg_panel(self, show=True):
        """创建EPG面板（QDockWidget 停靠左侧）"""
        logger.debug("_create_epg_panel: 开始")
        tr = self.language_manager.tr

        epg_container = QWidget()
        epg_container.setObjectName("panelContainer")
        epg_container.setStyleSheet("background-color: transparent; border: none;")
        # 与频道面板一致：字号/缩放变大时同步放宽 EPG 面板，给时间列和状态徽标留空间
        from utils.platform_utils import get_effective_ui_scale
        from ui.typography import text_factor
        epg_scale = get_effective_ui_scale() * max(1.0, text_factor())
        epg_min_w = max(200, int(round(200 * epg_scale)))
        epg_icon_px = max(16, int(round(16 * get_effective_ui_scale())))
        epg_container.setMinimumWidth(epg_min_w)
        self.epg_layout = QVBoxLayout(epg_container)
        self.epg_layout.setContentsMargins(0, 0, 0, 0)
        self.epg_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        epg_title_row = QHBoxLayout()
        epg_title_row.setSpacing(6)
        epg_title_row.setContentsMargins(8, 4, 8, 0)
        epg_icon_color = AppStyles.get_color('player_panel_text')
        self.epg_title_icon = QLabel()
        self.epg_title_icon.setFixedSize(epg_icon_px, epg_icon_px)
        self.epg_title_icon.setStyleSheet("background: transparent; border: none;")
        epg_icon_path = AppStyles.get_icon('calendar', epg_icon_color, epg_icon_px)
        if epg_icon_path:
            self.epg_title_icon.setPixmap(QPixmap(epg_icon_path))
        epg_title_row.addWidget(self.epg_title_icon)
        self.epg_title = QLabel(tr('epg_title', 'Program Guide'))
        self.epg_title.setStyleSheet(AppStyles.player_epg_title_style())
        epg_title_row.addWidget(self.epg_title, 1)
        epg_title_row.addStretch()
        self.epg_layout.addLayout(epg_title_row)

        date_layout = QHBoxLayout()
        date_layout.setContentsMargins(8, 4, 8, 4)
        date_layout.setSpacing(8)

        date_icon_color = AppStyles.get_color('player_panel_text')
        day_btn_px = max(24, int(round(24 * get_effective_ui_scale())))
        day_icon_px = max(12, int(round(12 * get_effective_ui_scale())))
        self.epg_prev_day = QPushButton()
        self.epg_prev_day.setIcon(QIcon(AppStyles.get_icon('chevron_left', date_icon_color, day_icon_px)))  # type: ignore[arg-type]
        self.epg_prev_day.setIconSize(QSize(day_icon_px, day_icon_px))
        self.epg_prev_day.setFixedSize(day_btn_px, day_btn_px)
        self.epg_prev_day.setCursor(Qt.CursorShape.PointingHandCursor)
        self.epg_prev_day.setStyleSheet(AppStyles.player_date_button_style())
        self.epg_prev_day.clicked.connect(self.epg_ctrl.on_prev_day)
        self.epg_prev_day.setToolTip(tr("tooltip_prev_day", "前一天"))
        date_layout.addWidget(self.epg_prev_day)

        self.epg_date_label = QLabel(tr("today", "Today"))
        self.epg_date_label.setStyleSheet(AppStyles.player_date_label_style())
        self.epg_date_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        date_layout.addWidget(self.epg_date_label, 1)

        self.epg_next_day = QPushButton()
        self.epg_next_day.setIcon(QIcon(AppStyles.get_icon('chevron_right', date_icon_color, day_icon_px)))  # type: ignore[arg-type]
        self.epg_next_day.setIconSize(QSize(day_icon_px, day_icon_px))
        self.epg_next_day.setFixedSize(day_btn_px, day_btn_px)
        self.epg_next_day.setCursor(Qt.CursorShape.PointingHandCursor)
        self.epg_next_day.setStyleSheet(AppStyles.player_date_button_style())
        self.epg_next_day.clicked.connect(self.epg_ctrl.on_next_day)
        self.epg_next_day.setToolTip(tr("tooltip_next_day", "后一天"))
        date_layout.addWidget(self.epg_next_day)

        self.epg_layout.addLayout(date_layout)

        # EPG 匹配来源说明：当前频道的节目单来自哪个 EPG 源、哪个 epg 频道、走哪一级命中。
        # 只有一行低对比度小字，没有当前频道/旧版解析器时隐藏，不额外占位。
        self.epg_match_label = ElidedLabel('')
        self.epg_match_label.setStyleSheet(AppStyles.player_epg_match_label_style())
        # 横向设为 Ignored：文本再长也不会把节目单面板撑宽，只在现有宽度内省略
        self.epg_match_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.epg_match_label.hide()
        self.epg_layout.addWidget(self.epg_match_label)

        self.epg_content = QListWidget()
        self.epg_content.setToolTip(tr('epg_content_tooltip', '节目单列表，双击可播放对应频道'))
        self.epg_content.setStyleSheet(AppStyles.player_list_style())
        self.epg_content.setSpacing(2)
        self.epg_content.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.epg_content.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # 悬停才显示「可回看」徽标，需要鼠标跟踪才能收到 hover 状态
        self.epg_content.setMouseTracking(True)
        from controllers.epg_controller import EPGItemDelegate
        self.epg_content.setItemDelegate(EPGItemDelegate(self.epg_content))
        self.epg_content.addItem(self.language_manager.tr("loading", "Loading..."))
        self.epg_content.itemClicked.connect(self.on_epg_item_clicked)
        self.epg_content.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.epg_content.customContextMenuRequested.connect(self._on_epg_context_menu)
        self.epg_layout.addWidget(self.epg_content, 1)

        self.epg_empty_label = EmptyStateLabel(
            self.epg_content, tr("no_epg_data", "No program information")
        )
        # 空态 CTA：动作由 EPG 控制器按空态原因设置（无订阅源/无频道/无节目）
        self.epg_empty_action = 'open_playlist'
        self.epg_empty_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.epg_empty_label.setToolTip(tr("tooltip_open_playlist_cta", "点击打开订阅文件"))

        def _on_epg_empty_clicked(event):
            if event.button() == Qt.MouseButton.LeftButton:
                event.accept()
                action = getattr(self, 'epg_empty_action', 'open_playlist')
                if action == 'manage_sources':
                    settings_ops = getattr(self, 'settings_ops', None)
                    if settings_ops is not None:
                        settings_ops.player_settings()
                    else:
                        self.open_playlist()
                elif action == 'open_playlist':
                    self.open_playlist()

        self.epg_empty_label.mousePressEvent = _on_epg_empty_clicked

        from ui.floating_dialog import FloatingDockWidget
        self.epg_dock = FloatingDockWidget(tr("epg_title", "Program Guide"), self)
        self.epg_dock.setWidget(epg_container)
        self.epg_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable | QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.epg_dock.setObjectName("epg_dock")
        self.epg_dock.setMinimumWidth(epg_min_w)
        if hasattr(self, 'epg_panel'):
            self.epg_panel = None
        self.epg_panel = self.epg_dock

        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.epg_dock)
        self.epg_dock.setFloating(True)
        if not show:
            self.epg_dock.hide()

        logger.debug("_create_epg_panel: 完成")

    def _create_playlist_panel(self, show=True):
        """创建播放列表面板（双标签：订阅 + 本地）"""
        logger.debug("_create_playlist_panel: 开始")
        tr = self.language_manager.tr

        playlist_container = QWidget()
        playlist_container.setObjectName("panelContainer")
        playlist_container.setStyleSheet("background-color: transparent; border: none;")
        playlist_container.setMinimumWidth(self._PLAYLIST_PANEL_MIN_W)
        self.playlist_layout = QVBoxLayout(playlist_container)
        self.playlist_layout.setContentsMargins(8, 8, 8, 8)

        self.playlist_title = QLabel(tr('playlist_title', 'Channel List'))
        self.playlist_title.setStyleSheet(AppStyles.player_playlist_title_style())
        self.playlist_layout.addWidget(self.playlist_title)

        self._create_playlist_empty_tip(tr)
        self._create_playlist_tab_buttons(tr)
        playlist_container.setMinimumWidth(self._playlist_panel_content_min_width())
        self.playlist_tab = QTabWidget()
        self.playlist_tab.setStyleSheet(AppStyles.player_tab_style())
        self.playlist_tab.tabBar().hide()

        sub_tab = self._create_sub_tab(tr)
        local_tab = self._create_local_tab(tr)
        fav_tab = self._create_fav_tab(tr)
        history_tab = self._create_history_tab(tr)

        self.playlist_tab.addTab(sub_tab, tr("subscription_tab", "Subscription"))
        self.playlist_tab.addTab(local_tab, tr("local_tab", "Local"))
        self.playlist_tab.addTab(fav_tab, tr("favorites_tab", "Favorites"))
        self.playlist_tab.addTab(history_tab, tr("history_tab", "History"))

        self.playlist_tab.currentChanged.connect(self._on_playlist_tab_changed)
        self.playlist_layout.addWidget(self.playlist_tab)

        self.channel_list = self.sub_channel_list
        self.group_combo = self.sub_group_combo
        self.channel_empty_label = self.sub_empty_label
        # 当前页签对应的频道列表（含收藏/历史），供上下键切台使用
        self.active_channel_list = self.sub_channel_list

        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self._deferred_single_click)
        self._pending_click_item = None
        self._pending_click_source = None

        # 面板重建时频道状态从唯一存储整体重置
        app_state.channels_store.clear()
        self._local_channels_dirty = False
        self._sub_groups = [tr("all_channels", "All Channels")]
        self._local_groups = [tr("all_channels", "All Channels")]
        self._update_playlist_tab_counts()

        from ui.floating_dialog import FloatingDockWidget
        self.playlist_dock = FloatingDockWidget(tr("channel_list", "Channel List"), self)
        self.playlist_dock.setWidget(playlist_container)
        self.playlist_dock.setMinimumWidth(playlist_container.minimumWidth())
        self.playlist_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable | QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.playlist_dock.setObjectName("playlist_dock")
        # 必须在 setFloating(True)（会触发首次 show）之前定宽：
        # 否则 QDockWidget 按容器 sizeHint 开窗，干净安装下也会被页签行/列表撑宽。
        self.playlist_dock.setMaximumWidth(600)
        self._apply_playlist_panel_base_width(self.playlist_dock)
        if hasattr(self, 'playlist_panel'):
            self.playlist_panel = None
        self.playlist_panel = self.playlist_dock

        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.playlist_dock)
        self.playlist_dock.setFloating(True)
        if not show:
            self.playlist_dock.hide()

        logger.debug("_create_playlist_panel: 完成")

    def _create_playlist_empty_tip(self, tr):
        """列表顶部的首次启动提示条：点它聚焦订阅地址输入框，关掉后不再出现。"""
        tip = QFrame()
        tip.setObjectName('playlistEmptyTip')
        tip.setStyleSheet(AppStyles.player_empty_state_card_style())
        row = QHBoxLayout(tip)
        row.setContentsMargins(10, 8, 8, 8)
        row.setSpacing(6)

        label = QLabel(tr(
            "channel_empty_tip",
            "还没有频道，粘贴订阅地址或打开本地列表文件即可开始，也可以在浏览器里管理"))
        label.setWordWrap(True)
        label.setStyleSheet(AppStyles.player_empty_state_hint_style())
        label.setCursor(Qt.CursorShape.PointingHandCursor)
        label.setToolTip(tr("channel_empty_tip_action", "点击输入订阅地址"))

        def _on_tip_clicked(event):
            if event.button() == Qt.MouseButton.LeftButton:
                event.accept()
                self._focus_subscription_url_input()

        label.mousePressEvent = _on_tip_clicked
        row.addWidget(label, 1)

        close_btn = QToolButton(tip)
        close_btn.setText("×")
        close_btn.setAutoRaise(True)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setToolTip(tr("dismiss", "关闭"))
        close_btn.setStyleSheet(AppStyles.player_button_style())
        close_btn.clicked.connect(self._dismiss_playlist_empty_tip)
        row.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignTop)

        self._playlist_empty_tip = tip
        self.playlist_layout.addWidget(tip)
        self._sync_playlist_empty_tip()

    def _playlist_empty_tip_dismissed(self):
        """提示条是否已被用户关掉（关掉一次后写进配置，不再出现）。"""
        try:
            value = self.config.get_value('UI', 'channel_empty_tip_dismissed', 'false')
        except Exception as e:
            logger.debug(f"读取空列表提示条状态失败: {e}")
            return True
        return str(value).strip().lower() in ('1', 'true', 'yes', 'on')

    def _sync_playlist_empty_tip(self):
        """没有频道且用户没关过提示条时才显示（有关联频道后自动收起）。"""
        tip = getattr(self, '_playlist_empty_tip', None)
        if tip is None:
            return
        empty = not (getattr(self, '_sub_channels', None) or getattr(self, '_local_channels', None))
        try:
            tip.setVisible(empty and not self._playlist_empty_tip_dismissed())
        except RuntimeError:
            pass

    def _dismiss_playlist_empty_tip(self):
        tip = getattr(self, '_playlist_empty_tip', None)
        if tip is not None:
            tip.hide()
        try:
            self.config.set_value('UI', 'channel_empty_tip_dismissed', 'true')
            self.config.save_config()
        except Exception as e:
            logger.debug(f"保存空列表提示条状态失败: {e}")

    def _focus_subscription_url_input(self):
        """提示条点击：切回订阅页签并把焦点落到空态卡片的地址输入框。"""
        self._switch_playlist_tab(0)
        label = getattr(self, 'sub_empty_label', None)
        if label is not None:
            label.focus_url_input()

    def _create_playlist_tab_buttons(self, tr):
        tab_switch_row = QHBoxLayout()
        tab_switch_row.setContentsMargins(0, 0, 0, 0)
        tab_switch_row.setSpacing(2)
        tab_icon_color = AppStyles.get_color('player_panel_text')
        from utils.platform_utils import get_effective_ui_scale
        from ui.typography import text_factor
        tab_scale = get_effective_ui_scale()
        tab_icon_px = max(14, int(round(14 * tab_scale)))
        btn_icon_size = QSize(tab_icon_px, tab_icon_px)
        try:
            text_h = self.fontMetrics().height()
        except Exception:
            text_h = 18
        min_text_h = (text_h + 12) if text_factor() > 1.0 else 0
        tab_btn_height = max(20, int(round(20 * tab_scale)), min_text_h)

        self._playlist_tab_btns = []
        tab_configs = [
            ('signal', tr("subscription_tab", "Subscription"), 0),
            ('folder', tr("local_tab", "Local"), 1),
            ('favorite', tr("favorites_tab", "Favorites"), 2),
            ('history', tr("history_tab", "History"), 3),
        ]
        for icon_name, tooltip, tab_idx in tab_configs:
            btn = QToolButton()
            btn.style_type = 'tab_switch'
            btn._gy_icon_name = icon_name
            icon_path = AppStyles.get_icon(icon_name, tab_icon_color, tab_icon_px)
            if icon_path:
                btn.setIcon(QIcon(icon_path))
            btn.setIconSize(btn_icon_size)
            btn.setText(tooltip)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            btn.setFixedHeight(tab_btn_height)
            # 横向 Ignored：按钮的 sizeHint 不参与页签行/容器的 sizeHint，
            # 否则四个按钮会按平台样式的内边距把面板最小宽度撑到 320px 以上。
            # 文字放不下时由 QToolButton 自己省略，而不是反过来撑宽面板。
            btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            btn.setStyleSheet(AppStyles.tab_button_style(tab_icon_color, AppStyles.get_color('accent')))
            btn.setToolTip(tooltip)
            btn.setCheckable(True)
            btn.setChecked(tab_idx == 0)
            btn.clicked.connect(lambda checked, idx=tab_idx: self._switch_playlist_tab(idx))
            btn._gy_base_label = tooltip
            # 等分页签行宽度：Ignored 策略下不会按 sizeHint 挤占，靠 stretch 分配
            tab_switch_row.addWidget(btn, 1)
            self._playlist_tab_btns.append(btn)
        self.playlist_layout.addLayout(tab_switch_row)
        # 页签行所需宽度（文字 + 图标 + 内边距），只用于确定面板下限与日志；
        # 面板宽度以 _PLAYLIST_PANEL_WIDTH 为准，放不下的文字由按钮省略。
        self._playlist_tab_row_min = self._playlist_tab_row_width(self._playlist_tab_btns)

    def _update_playlist_tab_counts(self):
        """在页签按钮上显示各自条目数，频道多时可一眼判断规模。"""
        buttons = getattr(self, '_playlist_tab_btns', None)
        if not buttons:
            return
        counts = [
            len(getattr(self, '_sub_channels', None) or []),
            len(getattr(self, '_local_channels', None) or []),
        ]
        fav_ctrl = getattr(self, 'favorites_ctrl', None)
        try:
            counts.append(len(fav_ctrl.get_favorites()) if fav_ctrl else 0)
        except Exception:
            counts.append(0)
        try:
            counts.append(len(fav_ctrl.get_play_history()) if fav_ctrl else 0)
        except Exception:
            counts.append(0)

        for btn, count in zip(buttons, counts):
            base = getattr(btn, '_gy_base_label', '') or btn.text()
            text = f"{base} {count}" if count else base
            if btn.text() != text:
                btn.setText(text)
        self._resize_playlist_tab_row(buttons)

    def _resize_playlist_tab_row(self, buttons):
        """条目数变化后重算页签行的最小宽度（条目数不参与计算）。"""
        row_min = self._playlist_tab_row_width(buttons)
        self._playlist_tab_row_min = row_min
        dock = getattr(self, 'playlist_dock', None)
        container = dock.widget() if dock is not None else None
        if container is None:
            return
        min_w = self._playlist_panel_content_min_width()
        container.setMinimumWidth(min_w)
        dock.setMinimumWidth(min_w)

    def refresh_playlist_tab_metrics(self):
        """字号/缩放变更后重算频道面板页签按钮与最小宽度。"""
        from utils.platform_utils import get_effective_ui_scale
        from ui.typography import text_factor
        scale = get_effective_ui_scale()
        icon_px = max(14, int(round(14 * scale)))
        color = AppStyles.get_color('player_panel_text')
        buttons = getattr(self, '_playlist_tab_btns', [])
        for btn in buttons:
            name = getattr(btn, '_gy_icon_name', '')
            path = AppStyles.get_icon(name, color, icon_px) if name else ''
            if path:
                btn.setIcon(QIcon(path))
            btn.setIconSize(QSize(icon_px, icon_px))
            try:
                btn_text_h = btn.fontMetrics().height()
            except Exception:
                btn_text_h = 18
            min_text_h = (btn_text_h + 12) if text_factor() > 1.0 else 0
            btn.setFixedHeight(max(20, int(round(20 * scale)), min_text_h))
            btn.setStyleSheet(AppStyles.tab_button_style(color, AppStyles.get_color('accent')))
        dock = getattr(self, 'playlist_dock', None)
        container = dock.widget() if dock is not None else None
        if buttons and container is not None:
            row_min = self._playlist_tab_row_width(buttons)
            min_w = min(self._PLAYLIST_PANEL_WIDTH,
                        max(int(round(self._PLAYLIST_PANEL_MIN_W * scale)), row_min + 16))
            container.setMinimumWidth(min_w)
            dock.setMinimumWidth(min_w)
            if dock.width() < min_w:
                dock.resize(min_w, dock.height())

        self._refresh_epg_panel_metrics(scale)

    def _refresh_epg_panel_metrics(self, scale):
        """同步 EPG 侧栏的宽度、标题图标与翻日按钮尺寸。"""
        epg_dock = getattr(self, 'epg_dock', None)
        if epg_dock is None:
            return
        from ui.typography import text_factor
        # 面板宽度跟随「界面缩放 × 字号档位」，否则最大档下时间列会被徽标挤到省略
        epg_min_w = max(200, int(round(200 * scale * max(1.0, text_factor()))))
        epg_container = epg_dock.widget()
        if epg_container is not None:
            epg_container.setMinimumWidth(epg_min_w)
        epg_dock.setMinimumWidth(epg_min_w)
        if epg_dock.width() < epg_min_w:
            # 窗口整体布局会把浮停宽度固定住，变宽时需要一起抬高上限
            epg_dock.setFixedWidth(epg_min_w)

        icon_px = max(16, int(round(16 * scale)))
        icon = getattr(self, 'epg_title_icon', None)
        if icon is not None:
            icon.setFixedSize(icon_px, icon_px)
            path = AppStyles.get_icon('calendar', AppStyles.get_color('player_panel_text'), icon_px)
            if path:
                icon.setPixmap(QPixmap(path))
        day_px = max(24, int(round(24 * scale)))
        day_icon_px = max(12, int(round(12 * scale)))
        color = AppStyles.get_color('player_panel_text')
        for name, icon_name in (('epg_prev_day', 'chevron_left'), ('epg_next_day', 'chevron_right')):
            btn = getattr(self, name, None)
            if btn is None:
                continue
            btn.setFixedSize(day_px, day_px)
            btn.setIconSize(QSize(day_icon_px, day_icon_px))
            path = AppStyles.get_icon(icon_name, color, day_icon_px)
            if path:
                btn.setIcon(QIcon(path))

    def _create_channel_list_widget(self, style_type='player', on_click=None, on_double_click=None, on_context_menu=None):
        from ui.multi_screen_widget import DraggableChannelListWidget
        widget = DraggableChannelListWidget()
        widget.style_type = style_type
        widget.setStyleSheet(AppStyles.player_list_style())
        widget.setSpacing(2)
        widget.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if on_click:
            widget.itemClicked.connect(on_click)
        if on_double_click:
            widget.itemDoubleClicked.connect(on_double_click)
        if on_context_menu:
            widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            widget.customContextMenuRequested.connect(on_context_menu)
        return widget

    def _create_channel_search_row(self, tr, view_icon_color, search_handler, view_scope):
        from ui.typography import scaled_icon, scale_px
        btn_icon = QSize(scaled_icon(14), scaled_icon(14))
        btn_size = (scale_px(24), scale_px(20))
        search_row = QHBoxLayout()
        search_row.setContentsMargins(0, 0, 0, 0)
        search_row.setSpacing(4)

        search_input = QLineEdit()
        search_input.setPlaceholderText(tr("search_channel", "搜索频道..."))
        search_input.setClearButtonEnabled(True)
        search_input.setStyleSheet(AppStyles.player_search_input_style())
        search_input.setToolTip(tr("search_channel", "搜索频道"))
        search_input.textChanged.connect(search_handler)
        search_row.addWidget(search_input, 1)

        list_btn = QToolButton()
        list_btn.setIcon(QIcon(AppStyles.get_icon('list_view', view_icon_color)))
        list_btn.setIconSize(btn_icon)
        list_btn.setFixedSize(*btn_size)
        list_btn.setStyleSheet(AppStyles.player_button_style())
        list_btn.setCheckable(True)
        list_btn.setChecked(True)
        list_btn.setToolTip(tr("list_view", "列表视图"))
        list_btn.clicked.connect(lambda: self._set_channel_view_mode('list', view_scope))
        search_row.addWidget(list_btn)

        grid_btn = QToolButton()
        grid_btn.setIcon(QIcon(AppStyles.get_icon('grid_view', view_icon_color)))
        grid_btn.setIconSize(btn_icon)
        grid_btn.setFixedSize(*btn_size)
        grid_btn.setStyleSheet(AppStyles.player_button_style())
        grid_btn.setCheckable(True)
        grid_btn.setToolTip(tr("grid_view", "网格视图"))
        grid_btn.clicked.connect(lambda: self._set_channel_view_mode('grid', view_scope))
        search_row.addWidget(grid_btn)

        detail_btn = QToolButton()
        detail_btn.setIcon(QIcon(AppStyles.get_icon('detail_view', view_icon_color)))
        detail_btn.setIconSize(btn_icon)
        detail_btn.setFixedSize(*btn_size)
        detail_btn.setStyleSheet(AppStyles.player_button_style())
        detail_btn.setCheckable(True)
        detail_btn.setToolTip(tr("detail_view", "详情视图"))
        detail_btn.clicked.connect(lambda: self._set_channel_view_mode('detail', view_scope))
        search_row.addWidget(detail_btn)

        view_group = QButtonGroup(self)
        view_group.setExclusive(True)
        view_group.addButton(list_btn, 0)
        view_group.addButton(grid_btn, 1)
        view_group.addButton(detail_btn, 2)

        return search_row, search_input, list_btn, grid_btn, detail_btn, view_group

    def _create_sub_tab(self, tr):
        sub_tab = QWidget()
        sub_layout = QVBoxLayout(sub_tab)
        sub_layout.setContentsMargins(4, 4, 4, 4)
        sub_layout.setSpacing(4)

        self.sub_group_combo = QComboBox()
        # 不直接复制 app_state._channel_groups：其值在模块导入时（语言未加载）已固化为英文，
        # 播放列表为空时不会触发 _update_groups_for 重建，需按当前语言取翻译
        self.sub_group_combo.addItems([tr("all_channels", "全部频道")])
        self.sub_group_combo.setStyleSheet(AppStyles.player_group_combo_style())
        self.sub_group_combo.setToolTip(tr("channel_group", "频道分组"))
        self.sub_group_combo.currentTextChanged.connect(self.on_sub_group_changed)
        sub_layout.addWidget(self.sub_group_combo)

        view_icon_color = AppStyles.get_color('player_panel_text')
        search_row, self.sub_search_input, self.sub_view_list_btn, self.sub_view_grid_btn, \
            self.sub_view_detail_btn, self._sub_view_group = \
            self._create_channel_search_row(tr, view_icon_color, self._on_sub_search_changed, 'sub')
        sub_layout.addLayout(search_row)

        self.sub_channel_list = self._create_channel_list_widget(
            on_click=self._on_channel_single_click,
            on_double_click=self._on_channel_double_clicked,
            on_context_menu=self._on_sub_channel_context_menu,
        )
        self.sub_channel_list.setToolTip(tr('sub_channel_list_tooltip', '订阅频道列表，单击播放，右键打开菜单'))
        sub_layout.addWidget(self.sub_channel_list, 1)

        self.sub_empty_label = EmptyStateLabel(
            self.sub_channel_list, tr("no_channels", "No channels")
        )
        # 空态卡片：地址输入在最前，主操作与引导小字跟在后面，三处共用同一张卡片
        self.sub_empty_label.set_url_form(
            tr("subscription_url_placeholder", "粘贴订阅地址"),
            tr("add_subscription", "添加"),
            self._on_empty_state_add_subscription,
        )
        self.sub_empty_label.set_actions([
            (tr("open_local_playlist_file", "打开本地列表文件"),
             lambda: self.open_playlist()),
            (tr("open_channel_file_m3u", "打开频道文件（m3u）"),
             lambda: self.open_playlist("M3U Files (*.m3u *.m3u8)")),
        ])
        # 次级入口：一行小字链接，权重低于上面的主操作，面板变窄时自动换行
        self.sub_empty_label.set_links([
            (tr("empty_state_local_music", "本地音乐"),
             lambda: self.media_ctrl._show_music_library_dialog()),
            (tr("empty_state_local_video", "本地视频"), self._open_video_file),
            (tr("empty_state_sync_peer", "设备同步"),
             lambda: self.player_settings('sync')),
            (tr("empty_state_web_admin", "网页管理"), self._open_server_api),
        ])
        self.sub_empty_label.set_hint(
            tr("empty_state_hint", "订阅地址添加后会自动下载并刷新频道列表"),
        )

        self._restore_channel_view_mode('sub')
        return sub_tab

    def _on_empty_state_add_subscription(self, url):
        """空态卡片里提交订阅地址：复用订阅控制器已有的添加逻辑。"""
        url = (url or '').strip()
        if not url:
            return
        ctrl = getattr(self, 'subscription_ui_ctrl', None)
        add = getattr(ctrl, 'add_playlist_source_url', None)
        if callable(add):
            add(url)
        else:
            logger.warning("空态添加订阅源失败：subscription_ui_ctrl 不可用")

    def _create_local_tab(self, tr):
        local_tab = QWidget()
        local_layout = QVBoxLayout(local_tab)
        local_layout.setContentsMargins(4, 4, 4, 4)
        local_layout.setSpacing(4)

        self.local_group_combo = QComboBox()
        self.local_group_combo.addItems([tr("all_channels", "All Channels")])
        self.local_group_combo.setStyleSheet(AppStyles.player_group_combo_style())
        self.local_group_combo.setToolTip(tr("channel_group", "频道分组"))
        self.local_group_combo.currentTextChanged.connect(self.on_local_group_changed)
        local_layout.addWidget(self.local_group_combo)

        view_icon_color = AppStyles.get_color('player_panel_text')
        search_row, self.local_search_input, self.local_view_list_btn, self.local_view_grid_btn, \
            self.local_view_detail_btn, self._local_view_group = \
            self._create_channel_search_row(tr, view_icon_color, self._on_local_search_changed, 'local')
        local_layout.addLayout(search_row)

        self.local_channel_list = self._create_channel_list_widget(
            on_click=self._on_channel_single_click,
            on_double_click=self._on_channel_double_clicked,
            on_context_menu=self._on_local_channel_context_menu,
        )
        self.local_channel_list.setToolTip(tr('local_channel_list_tooltip', '本地频道列表，单击播放，Ctrl/Shift 多选，右键打开菜单'))
        # 本地列表允许 Ctrl/Shift 多选，右键菜单可对选中项批量删除
        self.local_channel_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        local_layout.addWidget(self.local_channel_list, 1)

        self.local_empty_label = EmptyStateLabel(
            self.local_channel_list, tr("no_local_channels", "本地列表还没有频道")
        )
        self.local_empty_label.set_actions([
            (tr("open_local_playlist_file", "打开本地列表文件"),
             lambda: self.open_playlist()),
        ])

        self._restore_channel_view_mode('local')
        return local_tab

    def _create_fav_tab(self, tr):
        fav_tab = QWidget()
        fav_layout = QVBoxLayout(fav_tab)
        fav_layout.setContentsMargins(4, 4, 4, 4)
        fav_layout.setSpacing(4)

        self.fav_channel_list = self._create_channel_list_widget(
            on_double_click=self.favorites_ctrl.on_favorite_item_clicked,
            on_context_menu=self.favorites_ctrl.show_favorites_context_menu,
        )
        self.fav_channel_list.setToolTip(tr('fav_channel_list_tooltip', '收藏频道列表，双击播放，右键管理收藏'))
        fav_layout.addWidget(self.fav_channel_list, 1)

        self.fav_empty_label = EmptyStateLabel(
            self.fav_channel_list, tr("no_favorites", "No favorites")
        )

        return fav_tab

    def _create_history_tab(self, tr):
        history_tab = QWidget()
        history_layout = QVBoxLayout(history_tab)
        history_layout.setContentsMargins(4, 4, 4, 4)
        history_layout.setSpacing(4)

        self.history_channel_list = self._create_channel_list_widget(
            on_double_click=self.favorites_ctrl.on_history_item_clicked,
            on_context_menu=self.favorites_ctrl.show_history_context_menu,
        )
        self.history_channel_list.setToolTip(tr('history_channel_list_tooltip', '播放历史列表，双击播放，右键管理历史'))
        history_layout.addWidget(self.history_channel_list, 1)

        self.history_empty_label = EmptyStateLabel(
            self.history_channel_list, tr("no_history", "No play history")
        )

        return history_tab

    def _switch_playlist_tab(self, idx):
        self.playlist_tab.setCurrentIndex(idx)
        for i, btn in enumerate(self._playlist_tab_btns):
            btn.blockSignals(True)
            btn.setChecked(i == idx)
            btn.blockSignals(False)

    def _ensure_playlist_tab_has_content(self):
        """当前页签为空而另一个页签有数据时切换过去。

        只处理订阅/本地两页：不抢用户正在看的非空页签，也不在没有数据的
        情况下反复切页。收藏/历史页签交给各自控制器维护。
        """
        tab = getattr(self, 'playlist_tab', None)
        if tab is None:
            return
        index = tab.currentIndex()
        if index not in (0, 1):
            return
        sub_count = len(getattr(self, '_sub_channels', []) or [])
        local_count = len(getattr(self, '_local_channels', []) or [])
        if index == 0 and sub_count == 0 and local_count > 0:
            self._switch_playlist_tab(1)
        elif index == 1 and local_count == 0 and sub_count > 0:
            self._switch_playlist_tab(0)

    def _on_playlist_tab_changed(self, index):
        """播放列表标签页切换"""

        for i, btn in enumerate(self._playlist_tab_btns):
            btn.blockSignals(True)
            btn.setChecked(i == index)
            btn.blockSignals(False)
        if index == 0:
            self.channel_list = self.sub_channel_list
            self.group_combo = self.sub_group_combo
            self.channel_empty_label = self.sub_empty_label
            self.active_channel_list = self.sub_channel_list
        elif index == 1:
            self.channel_list = self.local_channel_list
            self.group_combo = self.local_group_combo
            self.channel_empty_label = self.local_empty_label
            self.active_channel_list = self.local_channel_list
        elif index == 2:
            fav_list = getattr(self, 'fav_channel_list', None)
            if fav_list is not None:
                self.active_channel_list = fav_list
            self.favorites_ctrl.populate_favorites_tab()
            return
        elif index == 3:
            history_list = getattr(self, 'history_channel_list', None)
            if history_list is not None:
                self.active_channel_list = history_list
            self.favorites_ctrl.populate_history_tab()
            return

        if self.channel_list.viewMode() == QListWidget.ViewMode.IconMode:
            tab = 'sub' if index == 0 else 'local'
            QTimer.singleShot(DelayMs.STYLE_REAPPLY, lambda: None if (_shiboken_isvalid and not _shiboken_isvalid(self)) else self._capture_visible_thumbnails(tab))

        # 每个页签的空态各自按本页签数据判断，不能只换引用
        self._sync_channel_empty_state(index)

    def _sync_channel_empty_state(self, index):
        """按目标页签自己的列表内容重新判断空态显隐。

        空态标签各自挂在自己的列表上：切页签只是换了 ``channel_empty_label``
        的引用，不会触发新页签的显隐判断，「本地」页签因此整块空白。
        这里按当前页签的列表条目数同步，并顺带同步顶部提示条。
        """
        attr = {0: 'sub_empty_label', 1: 'local_empty_label'}.get(index)
        if not attr:
            return
        label = getattr(self, attr, None)
        if label is None:
            return
        try:
            has_items = int(self.channel_list.count()) > 0
            if has_items:
                label.hide()
            else:
                label.show()
                label.relayout()
        except (TypeError, ValueError, RuntimeError) as e:
            logger.debug(f"同步频道页签空态失败: {e}")
        self._sync_playlist_empty_tip()

    def on_sub_group_changed(self, group_name):
        """订阅标签分组切换"""
        self._populate_channel_list_for(self.sub_channel_list, self._sub_channels, group_name)
        if self.sub_channel_list.viewMode() == QListWidget.ViewMode.IconMode:
            QTimer.singleShot(DelayMs.STYLE_REAPPLY, lambda: None if (_shiboken_isvalid and not _shiboken_isvalid(self)) else self._capture_visible_thumbnails('sub'))

    def on_local_group_changed(self, group_name):
        """本地标签分组切换"""
        self._populate_channel_list_for(self.local_channel_list, self._local_channels, group_name)
        if self.local_channel_list.viewMode() == QListWidget.ViewMode.IconMode:
            QTimer.singleShot(DelayMs.STYLE_REAPPLY, lambda: None if (_shiboken_isvalid and not _shiboken_isvalid(self)) else self._capture_visible_thumbnails('local'))
