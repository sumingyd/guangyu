"""设置对话框的播放分区：协议分组、画面/音频等附加播放选项。

分区控件多、默认值表长，独立成模块便于对照 core.config_manager 的键。
"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ui.styles import AppStyles


class SettingsPlaybackSectionsMixin:
    """设置对话框的播放分区，由 SettingsFileOperations 继承。"""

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

    def _build_recording_section(self, tr):
        """「播放」页签里的录制设置：目录、留白、并发、占用上限与托盘常驻。"""
        from services.recording_service import load_recording_settings
        config = getattr(getattr(self, 'window', None), 'config', None)
        settings = load_recording_settings(config)
        group = self._settings_card(tr('recording_settings', '录制'))
        layout = self._settings_form(group)

        dir_row = QWidget()
        dir_layout = QHBoxLayout(dir_row)
        dir_layout.setContentsMargins(0, 0, 0, 0)
        dir_layout.setSpacing(6)
        dir_edit = QLineEdit()
        dir_edit.setObjectName('recording_dir_edit')
        dir_edit.setText(str(settings.get('dir', '') or ''))
        dir_edit.setPlaceholderText(tr(
            'recording_dir_placeholder', '留空则使用导出目录下的 recordings'))
        dir_layout.addWidget(dir_edit, 1)
        browse_btn = QPushButton(tr('browse', '浏览…'))
        browse_btn.setObjectName('recording_dir_browse')
        browse_btn.clicked.connect(lambda: self._pick_recording_dir(dir_edit))
        dir_layout.addWidget(browse_btn)
        layout.addRow(self._form_label(tr('recording_dir_label', '保存目录:')), dir_row)

        pre_spin = QSpinBox()
        pre_spin.setObjectName('recording_pre_roll_spin')
        pre_spin.setRange(0, 600)
        pre_spin.setSuffix(tr('seconds_suffix', ' 秒'))
        pre_spin.setValue(int(settings.get('pre_roll_sec', 30) or 0))
        layout.addRow(self._form_label(tr('recording_pre_roll_label', '开始前留白:')), pre_spin)

        post_spin = QSpinBox()
        post_spin.setObjectName('recording_post_roll_spin')
        post_spin.setRange(0, 3600)
        post_spin.setSuffix(tr('seconds_suffix', ' 秒'))
        post_spin.setValue(int(settings.get('post_roll_sec', 120) or 0))
        layout.addRow(self._form_label(tr('recording_post_roll_label', '结束后延后:')), post_spin)

        concurrency_spin = QSpinBox()
        concurrency_spin.setObjectName('recording_concurrency_spin')
        concurrency_spin.setRange(1, 3)
        concurrency_spin.setValue(max(1, int(settings.get('max_concurrency', 1) or 1)))
        concurrency_spin.setToolTip(tr(
            'recording_concurrency_hint',
            '默认只同时录一路，其余任务排队等待；调高会同时占用更多带宽与磁盘'))
        layout.addRow(self._form_label(tr('recording_concurrency_label', '并发录制上限:')),
                      concurrency_spin)

        disk_spin = QSpinBox()
        disk_spin.setObjectName('recording_max_disk_spin')
        disk_spin.setRange(0, 1000000)
        disk_spin.setSingleStep(1024)
        disk_spin.setSuffix(' MB')
        disk_spin.setSpecialValueText(tr('recording_max_disk_unlimited', '不限制'))
        disk_spin.setValue(max(0, int(settings.get('max_disk_mb', 0) or 0)))
        disk_spin.setToolTip(tr(
            'recording_max_disk_hint',
            'recordings 目录占用达到上限后不再开新录制；0 表示不限制'))
        layout.addRow(self._form_label(tr('recording_max_disk_label', '录制占用上限:')),
                      disk_spin)

        keep_check = QCheckBox(tr('recording_keep_in_tray', '最小化到托盘时继续录制'))
        keep_check.setObjectName('recording_keep_tray_check')
        keep_check.setChecked(bool(settings.get('keep_in_tray', True)))
        layout.addRow('', keep_check)

        hint = QLabel(tr(
            'recording_exit_hint',
            '应用完全退出后录制会停止：关闭窗口时请选择「最小化到托盘」，'
            '或在录制任务窗口确认任务已结束。'))
        hint.setWordWrap(True)
        hint.setObjectName('settingsHint')
        hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addRow(hint)
        return group

    def _pick_recording_dir(self, edit):
        path = QFileDialog.getExistingDirectory(
            getattr(self, 'window', None), self._tr('recording_dir_label', '保存目录:'))
        if path:
            edit.setText(path)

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

        # 启动自动续播：与安卓端同名开关一致，默认打开（缺键按打开，显式关过的为 False）
        resume_check = QCheckBox(tr("auto_resume_on_start", "启动自动续播"))
        resume_check.setObjectName("auto_resume_on_start_check")
        resume_check.setChecked(bool(playback_settings.get('auto_resume_last_channel', True)))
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
