"""MpvPlayback — 从 MpvPlayerController 提取的子控制器。"""

import ctypes
import os
import threading
import time

from PySide6.QtCore import QTimer
from core.log_manager import global_logger as logger
from core.stream_health import is_packet_damage_log, resolve_timeout_profile
from services.fcc_service import is_fcc_url
from services.stream_protocols import (
    classify_stream_url,
    is_http_url,
    is_network_stream_url,
)
from utils.color_tags import analyze_color_tags
from utils.general_utils import build_mpv_http_header_fields
from utils.platform_utils import (
    is_windows, is_macos, is_linux, is_android,
)
from services.mpv_common import (
    mpv_event,
    mpv_event_end_file,
    mpv_event_log_message,
    mpv_event_property,
    MPV_EVENT_NONE,
    MPV_EVENT_END_FILE,
    MPV_EVENT_FILE_LOADED,
    MPV_EVENT_PROPERTY_CHANGE,
    MPV_EVENT_LOG_MESSAGE,
    MPV_EVENT_VIDEO_RECONFIG,
    MPV_FORMAT_STRING,
    MPV_FORMAT_FLAG,
    MPV_END_FILE_REASON_EOF,
    MPV_END_FILE_REASON_ERROR,
    MPV_END_FILE_REASON_STOP,
    MPV_END_FILE_REASON_QUIT,
    get_property_string as _mpv_get_property_string,
    get_property_int as _mpv_get_property_int,
    get_property_double as _mpv_get_property_double,
    create_mpv_handle,
    initialize_mpv,
    destroy_mpv,
    terminate_destroy_mpv,
    set_property_string as _mpv_set_property_string,
    set_property_int64 as _mpv_set_property_int64,
    set_option_string as _mpv_set_option_string,
    send_command as _mpv_send_command,
    observe_property as _mpv_observe_property,
    get_property_node as _mpv_get_property_node,
    DEFAULT_USER_AGENT,
    AUDIO_SPDIF_MAP,
    effective_hwdec,
    normalize_hwdec,
)


def allowed_vo_values():
    """当前平台可用的 vo 白名单。

    libmpv 需要宿主程序自己创建 mpv render context，目前只有 macOS 实现了
    （services/mpv_gl_widget.py）。Windows/Android 上没有对应的 render context
    创建逻辑，选到 libmpv 会走到 "No render context set." 的路径，视频初始化
    必然失败、只剩声音，所以不放进白名单。direct3d 是 Windows 专用。
    """
    if is_macos():
        return ('auto', 'gpu', 'gpu-next', 'libmpv')
    if is_windows():
        return ('auto', 'gpu', 'gpu-next', 'direct3d')
    return ('auto', 'gpu', 'gpu-next')


def resolve_vo(requested):
    """把配置里的 vo 落到当前平台可用的值上；不可用时回退 auto。

    返回 (vo, 被拒绝的原始值)；原始值为空串表示配置的 vo 在当前平台可用。
    这样旧配置里存了 libmpv/direct3d 的机器升级后不会卡在无效值上。
    """
    values = allowed_vo_values()
    vo = str(requested or '').strip().lower()
    if vo not in values:
        return 'auto', vo
    return vo, ''


class MpvPlayback:
    """MpvPlayback — 通过 facade 访问 mpv 实例和播放器。"""

    def __init__(self, facade):
        self._facade = facade
        # 首帧耗时：从发起 loadfile 到首次拿到有效播放位置
        self._load_started_at = 0.0
        self._first_frame_ms = 0
        # 换台预取槽：{url, mpv_url, label, armed_at}，同一时刻最多一条
        self._prefetch_slot = None

    @staticmethod
    def _render_diag_enabled():
        """macOS 渲染诊断开关（见 services.mpv_gl_widget.render_diag_enabled）。"""
        try:
            from services.mpv_gl_widget import render_diag_enabled
            return render_diag_enabled()
        except Exception:
            return False

    def _adjust_buffer_for_content(self):
        try:
            if not self._facade.mpv_handle:
                return
            url = self._facade.current_url
            if not url:
                return
            u = url.lower()
            is_network = is_network_stream_url(u) or '.m3u8' in u
            is_net_drive = not is_network and self._facade._is_network_drive(url)
            if not is_network and not is_net_drive:
                return
            w = self._facade._get_mpv_property_int('width') or 0
            h = self._facade._get_mpv_property_int('height') or 0
            duration = self._facade._get_mpv_property_double('duration') or 0
            file_size = 0
            try:
                fs_str = self._facade._get_mpv_property_string('file-size')
                if fs_str:
                    file_size = int(fs_str)
            except Exception as _e:
                logger.debug(f"unexpected error: {_e}")
            is_4k = (w >= 3840 or h >= 2160)
            is_hdr = False
            try:
                gamma = (self._facade._get_mpv_property_string('video-params/gamma') or '').lower()
                vf = (self._facade._get_mpv_property_string('video-format') or '').lower()
                # 统一 HDR 检测（与 detect_hdr_type 对齐）
                is_hdr = ('pq' in gamma or 'smpte2084' in gamma or
                          'hlg' in gamma or 'arib-std-b67' in gamma or
                          'dovi' in vf or 'dvhe' in vf or 'dvh1' in vf or 'dav1' in vf)
            except Exception as _e:
                logger.debug(f"unexpected error: {_e}")
            is_large_file = file_size > 10 * 1024 * 1024 * 1024 or (duration > 3600 and is_4k)
            if not is_4k and not is_hdr and not is_large_file:
                return
            cache_secs = 120
            max_bytes_mib = 1024
            probesize = 50000000
            analyzeduration = 10
            if is_4k and is_hdr:
                cache_secs = 180
                max_bytes_mib = 2048
                probesize = 100000000
                analyzeduration = 15
            elif is_4k:
                cache_secs = 150
                max_bytes_mib = 1536
                probesize = 80000000
                analyzeduration = 12
            if is_large_file:
                cache_secs = max(cache_secs, 240)
                max_bytes_mib = max(max_bytes_mib, 3072)
            # 探测超时上限：避免 4K/HDR 的自动值超过用户配置的探测预算
            analyzeduration = min(
                float(analyzeduration),
                resolve_timeout_profile(self._facade._playback_settings).probe_sec,
            )
            self._facade._set_cache_param('cache-secs', str(cache_secs))
            self._facade._set_cache_param('demuxer-max-bytes', f'{max_bytes_mib}MiB')
            self._facade._set_mpv_string('demuxer-max-back-bytes', f'{max_bytes_mib // 2}MiB')
            self._facade._set_mpv_string('demuxer-lavf-probesize', str(probesize))
            self._facade._set_mpv_string('demuxer-lavf-analyzeduration', str(analyzeduration))
            self._facade.logger.info(
                f"动态缓冲调整: {w}x{h} HDR={is_hdr} large={is_large_file} "
                f"-> cache={cache_secs}s max={max_bytes_mib}MiB "
                f"probesize={probesize}"
            )
        except Exception as e:
            self._facade.logger.debug(f"动态缓冲调整失败: {e}")

    def _apply_osd_colors(self):
        if not self._facade.mpv_handle or self._facade._terminated:
            return
        try:
            from ui.styles import AppStyles
            colors = AppStyles._get_colors()
            osd_fg = colors.get('osd_text', '#ffffff')
            osd_border = colors.get('osd_border', '#000000')
            osd_shadow = colors.get('osd_shadow', '#000000')
            self._facade._set_mpv_string('osd-color', osd_fg)
            self._facade._set_mpv_string('osd-border-color', osd_border)
            self._facade._set_mpv_string('osd-shadow-color', osd_shadow)
            font_family = colors.get('font_family', "'Segoe UI', 'Microsoft YaHei', sans-serif")
            mpv_font = font_family.split(",")[0].strip("' \"")
            self._facade._set_mpv_string('osd-font', mpv_font)
        except Exception as _e:
            logger.debug(f"unexpected error: {_e}")

    def _capture_thumbnail(self):
        if not self._facade.is_playing or not self._facade.current_url:
            return
        # 纯音频频道（如电视伴音）没有视频帧，截图必然失败
        if not self._facade._has_video_track():
            self._facade.logger.debug("纯音频频道，跳过缩略图截图")
            return
        try:
            import hashlib
            from utils.app_paths import get_cache_dir
            cache_dir = os.path.join(get_cache_dir(), 'thumbnails')
            os.makedirs(cache_dir, exist_ok=True)
            url_hash = hashlib.md5(self._facade.current_url.encode('utf-8')).hexdigest()
            filepath = os.path.join(cache_dir, f"{url_hash}.png")
            if os.path.exists(filepath):
                return
            # 异步执行截图，避免在 GUI 线程阻塞 mpv 渲染管线导致播放卡顿
            import threading
            handle = self._facade.mpv_handle
            if not handle or self._facade._terminated:
                return

            def _do_screenshot():
                # 校验与调用必须在同一把锁内完成：terminate() 也在锁内销毁句柄，
                # 否则“校验通过→出锁→句柄被销毁→调用”会踩到已释放的 mpv 实例
                try:
                    from services.mpv_common import send_command as _async_send
                    with self._facade._lock:
                        if self._facade._terminated or self._facade.mpv_handle is not handle:
                            return
                        _async_send(handle, ['screenshot-to-file', filepath, 'video'])
                except Exception as _e:
                    logger.debug(f"unexpected error: {_e}")
            threading.Thread(target=_do_screenshot, daemon=True).start()
            QTimer.singleShot(1500, lambda: self._facade._check_thumbnail_saved(filepath) if not self._facade._terminated else None)
        except Exception as e:
            self._facade.logger.debug(f"缩略图截取失败: {e}")

    def _check_thumbnail_saved(self, filepath):
        try:
            if self._facade._terminated:
                return
            if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
                self._facade._safe_emit(self._facade.thumbnail_captured, self._facade.current_url)
        except Exception as _e:
            logger.debug(f"unexpected error: {_e}")

    @staticmethod
    def _detect_bdmv_path(path):
        if not path or not os.path.isdir(path):
            return None
        bdmv_dir = os.path.join(path, 'BDMV')
        if os.path.isdir(bdmv_dir):
            stream_dir = os.path.join(bdmv_dir, 'STREAM')
            if os.path.isdir(stream_dir):
                m2ts_files = [f for f in os.listdir(stream_dir) if f.lower().endswith('.m2ts')]
                if m2ts_files:
                    return path
        for item in os.listdir(path):
            sub = os.path.join(path, item)
            if os.path.isdir(sub):
                sub_bdmv = os.path.join(sub, 'BDMV')
                if os.path.isdir(sub_bdmv):
                    stream_dir = os.path.join(sub_bdmv, 'STREAM')
                    if os.path.isdir(stream_dir):
                        m2ts_files = [f for f in os.listdir(stream_dir) if f.lower().endswith('.m2ts')]
                        if m2ts_files:
                            return sub
        return None

    def _ensure_mpv_initialized(self):
        if self._facade._mpv_initialized:
            return True

        try:
            import services.mpv_common as _mpv_mod
            if not _mpv_mod._ensure_libmpv_loaded():
                error_msg = getattr(_mpv_mod, '_last_load_error', '') or "libmpv加载失败"
                self._facade.logger.error(error_msg)
                self._facade._safe_emit(self._facade.play_error, error_msg)
                return False

            if not _mpv_mod.MPV_AVAILABLE or _mpv_mod.libmpv is None:
                error_msg = getattr(_mpv_mod, '_last_load_error', '') or "libmpv加载失败"
                self._facade.logger.error(error_msg)
                self._facade._safe_emit(self._facade.play_error, error_msg)
                return False

            self._facade.mpv_handle = create_mpv_handle()
            if not self._facade.mpv_handle:
                error_msg = "创建mpv实例失败"
                self._facade.logger.error(error_msg)
                self._facade._safe_emit(self._facade.play_error, error_msg)
                return False

            self._facade.video_widget.show()
            self._facade.video_widget.repaint()

            # macOS使用vo=libmpv + render API时不需要设置wid
            _skip_wid = False
            if is_macos():
                try:
                    from services.mpv_gl_widget import MpvGLWidget
                    _skip_wid = isinstance(self._facade.video_widget, MpvGLWidget)
                except Exception as _e:
                    logger.debug(f"unexpected error: {_e}")

            if not _skip_wid:
                try:
                    from PySide6.QtWidgets import QApplication
                    QApplication.processEvents()
                except Exception as _e:
                    logger.debug(f"unexpected error: {_e}")

                if is_linux():
                    self._facade.logger.info(
                        f"Linux窗口环境: QT_QPA_PLATFORM={os.environ.get('QT_QPA_PLATFORM', '<未设置>')}, "
                        f"XDG_SESSION_TYPE={os.environ.get('XDG_SESSION_TYPE', '<未设置>')}, "
                        f"WAYLAND_DISPLAY={os.environ.get('WAYLAND_DISPLAY', '<未设置>')}"
                    )

                window_id = self._facade.video_widget.winId()
                if hasattr(window_id, 'value'):
                    window_id = window_id.value

                try:
                    window_id_int = int(window_id)
                    if window_id_int > 0:
                        ret = _mpv_set_option_string(self._facade.mpv_handle, 'wid', f"{window_id_int}")
                        if ret < 0:
                            self._facade.logger.error(f"设置wid失败，错误码: {ret}, 窗口ID: {window_id_int}")
                        else:
                            self._facade.logger.info(f"设置窗口ID成功: {window_id_int}")
                    else:
                        self._facade.logger.warning(f"窗口ID无效: {window_id_int}")
                except Exception as e:
                    self._facade.logger.error(f"设置窗口ID失败: {str(e)}")

            from services.mpv_hdr import normalize_hdr_mode
            hdr_mode = normalize_hdr_mode(
                self._facade._playback_settings.get('hdr_output_mode', 'disable'))
            self._facade._playback_settings['hdr_output_mode'] = hdr_mode

            try:
                if is_windows():
                    from utils.hdr_detect import is_windows_hdr_enabled
                    _system_hdr_enabled = is_windows_hdr_enabled()
                elif is_macos():
                    from utils.hdr_detect import is_macos_hdr_enabled
                    _system_hdr_enabled = is_macos_hdr_enabled()
                elif is_android():
                    from utils.hdr_detect import is_android_hdr_enabled
                    _system_hdr_enabled = is_android_hdr_enabled()
                elif is_linux():
                    from utils.hdr_detect import is_linux_hdr_enabled
                    _system_hdr_enabled = is_linux_hdr_enabled()
                else:
                    _system_hdr_enabled = False
            except Exception as e:
                self._facade.logger.warning(f"HDR检测失败，保守使用SDR模式: {e}")
                _system_hdr_enabled = False  # noqa: F841

            # vo 推导：auto 时始终使用 gpu-next（支持 HDR 和 SDR，gpu 不支持 HDR 信号输出）。
            # 这样无论用户启动时选什么 HDR 模式，运行时切换到 passthrough/scrgb 时，
            # vo 已经是 gpu-next，配合 target-colorspace-hint=yes 可以动态切换 swapchain。
            # vo 支持范围按平台区分：只有 macOS 真的创建了 render context，
            # libmpv 因此只在 macOS 可用；Linux/Windows 走 wid 嵌入，选到 libmpv
            # 只会黑屏。配置里残留的无效值在这里回退为 auto。
            user_vo, _rejected_vo = resolve_vo(
                self._facade._playback_settings.get('vo', 'auto'))
            if _rejected_vo:
                self._facade.logger.warning(
                    f"当前平台不支持 vo={_rejected_vo}，已回退为 auto"
                )
            if user_vo == 'auto':
                vo = 'gpu-next'
            else:
                vo = user_vo
                if hdr_mode == 'passthrough' and vo != 'gpu-next':
                    self._facade.logger.warning(
                        f"HDR直通建议使用gpu-next，但用户选了vo={vo}，HDR信号可能异常"
                    )

            # gpu-api和gpu-context必须在vo之前设置
            # 否则mpv内部锁定渲染后端后，gpu-context设置会被拒绝(错误码-7)
            # 第三阶段：支持 Vulkan GPU API，可在某些 GPU 上获得更好的性能
            gpu_api = str(self._facade._playback_settings.get('gpu_api', 'auto')).strip().lower()
            if gpu_api not in ('auto', 'opengl', 'vulkan', 'd3d11'):
                gpu_api = 'auto'
            if is_windows():
                # 用户显式选择优先，只有 auto 才走平台默认(d3d11)
                effective_api = 'd3d11' if gpu_api == 'auto' else gpu_api
                if effective_api == 'd3d11' and gpu_api == 'auto':
                    # 老显卡（如 Radeon HD 4300/4500 仅 D3D10.1）建不出 D3D11 设备，
                    # 直接按 auto 用 d3d11 会黑屏，这里探测后先用 OpenGL
                    from utils.gpu_caps import d3d11_available
                    if not d3d11_available():
                        effective_api = 'opengl'
                        self._facade.logger.warning(
                            '显卡不支持 D3D11（Feature Level < 11_0），自动改用 OpenGL 渲染')
                if effective_api == 'vulkan':
                    # 实测(mpv 0.41)：Vulkan 必须配 gpu-context=winvk；配 win(WGL) 会
                    # 报 "Failed initializing any suitable GPU context!" 直接无画面
                    _mpv_set_option_string(self._facade.mpv_handle, 'gpu-api', 'vulkan')
                    _mpv_set_option_string(self._facade.mpv_handle, 'gpu-context', 'winvk')
                    self._facade.logger.info("使用 Vulkan GPU API（用户配置）")
                elif effective_api == 'opengl':
                    _mpv_set_option_string(self._facade.mpv_handle, 'gpu-api', 'opengl')
                    _mpv_set_option_string(self._facade.mpv_handle, 'gpu-context', 'win')
                    self._facade.logger.info(
                        "使用 OpenGL GPU API" if gpu_api == 'opengl' else "使用 OpenGL GPU API（自动降级）")
                else:
                    _mpv_set_option_string(self._facade.mpv_handle, 'gpu-api', 'd3d11')
                    _mpv_set_option_string(self._facade.mpv_handle, 'd3d11-sync-interval', '1')
                    # d3d11-output-csp 控制 swapchain 的初始色彩空间和底层 DXGI 格式：
                    # - srgb → R8G8B8A8_UNORM（仅支持 sRGB，运行时无法切换到 PQ）
                    # - pq   → R10G10B10A2_UNORM（支持 PQ 和 sRGB 之间动态切换）
                    # - auto → 根据初始 target-trc 选择（默认 auto 时通常选 sRGB）
                    #
                    # 根因：d3d11-output-csp=auto 在初始化时创建了 R8G8B8A8_UNORM 格式的 swapchain，
                    # 此格式不支持 PQ 色彩空间。运行时设置 target-trc=pq 后，target-colorspace-hint=yes
                    # 会让 mpv 调用 SetColorSpace1 尝试切换到 PQ，但 R8G8B8A8_UNORM 格式不支持 PQ，
                    # 切换失败，PQ 信号在 sRGB swapchain 上显示为极暗画面（用户反馈的"HDR直通画面暗"）。
                    #
                    # 修复：直通模式设置 d3d11-output-csp=pq，让 mpv 创建
                    # R10G10B10A2_UNORM 格式的 swapchain，运行时可通过 SetColorSpace1
                    # 在 PQ 和 sRGB 之间动态切换。reinit_for_hdr_change() 切换 HDR 模式时会
                    # 重新初始化 mpv，所以根据新的 hdr_mode 设置正确的 d3d11-output-csp。
                    # 色调映射/强制SDR 模式使用 srgb，保证输出容器本身就是 SDR。
                    if hdr_mode == 'passthrough':
                        _mpv_set_option_string(self._facade.mpv_handle, 'd3d11-output-csp', 'pq')
                    else:
                        _mpv_set_option_string(self._facade.mpv_handle, 'd3d11-output-csp', 'srgb')
                # 直通模式开 hint，让系统 HDR 状态决定输出；色调映射/强制SDR 关 hint，
                # 否则 target-prim/trc/peak 会被系统覆盖，"切到 SDR"不会真正生效。
                _mpv_set_option_string(
                    self._facade.mpv_handle, 'target-colorspace-hint',
                    'yes' if hdr_mode == 'passthrough' else 'no')
                # 预设 SDR 默认值，避免 mpv auto 检测到 bt.1886（gamma≈2.4）
                # 而 _apply_tonemap_config/_reset_hdr_params 设置 srgb（gamma≈2.2）时
                # 产生 gamma 跳变（首次播放 SDR 内容偏暗）
                sdr_trc_init = self._facade._get_sdr_target_trc()
                _mpv_set_option_string(self._facade.mpv_handle, 'target-trc', sdr_trc_init)
                _mpv_set_option_string(self._facade.mpv_handle, 'target-peak', '100')
            elif is_macos():
                # macOS上mpv v0.41+的gpu-context选项不再支持wid嵌入
                # 使用vo=libmpv + render API渲染到QOpenGLWidget（IINA等播放器的标准方案）
                # 注意：即使用户在订阅设置中选了 gpu/gpu-next，macOS 也强制走 libmpv，
                # 因为 wid 嵌入在 mpv v0.41+ 已失效。这里日志提示用户其选择被覆盖。
                if vo != 'libmpv':
                    self._facade.logger.info(
                        f"macOS: 用户选择的vo={vo}被覆盖为libmpv（mpv v0.41+不再支持wid嵌入）"
                    )
                ret_vo = _mpv_set_option_string(self._facade.mpv_handle, 'vo', 'libmpv')
                if ret_vo >= 0:
                    self._facade.logger.info("macOS: 设置vo=libmpv成功，将使用render API渲染")
                    self._facade._use_render_api = True
                else:
                    self._facade.logger.warning(f"macOS: 设置vo=libmpv失败(错误码:{ret_vo})，回退wid嵌入")
                    self._facade._use_render_api = False
                    for ctx_val in ['cocoa', 'coregraphics', 'macos']:
                        ret_ctx = _mpv_set_option_string(self._facade.mpv_handle, 'gpu-context', ctx_val)
                        if ret_ctx >= 0:
                            self._facade.logger.info(f"设置gpu-context={ctx_val}成功")
                            break
                        self._facade.logger.warning(f"设置gpu-context={ctx_val}失败(错误码:{ret_ctx})")
                _mpv_set_option_string(self._facade.mpv_handle, 'force-window', 'no')
            elif is_linux():
                # 用户显式选择优先，只有 auto 才走平台默认(opengl)
                if gpu_api == 'd3d11':
                    self._facade.logger.warning(
                        "Linux 不支持 gpu-api=d3d11，已回退 opengl"
                    )
                    effective_api = 'opengl'
                else:
                    effective_api = 'opengl' if gpu_api == 'auto' else gpu_api
                if hdr_mode == 'passthrough':
                    self._facade.logger.warning(
                        f"Linux/X11 下无法输出 HDR 直通信号（hdr_output_mode={hdr_mode}），将按 SDR 渲染"
                    )
                _mpv_set_option_string(self._facade.mpv_handle, 'gpu-api', effective_api)
                if effective_api == 'vulkan':
                    # Vulkan 的 X11 上下文由 mpv 自行探测（不同版本上下文名不同），
                    # 这里不写死 gpu-context，避免因上下文与 API 不匹配导致 VO 初始化失败
                    self._facade.logger.warning(
                        "Linux 下 gpu-api=vulkan 为实验性配置，若黑屏请切回 opengl"
                    )
                else:
                    ret_ctx = _mpv_set_option_string(self._facade.mpv_handle, 'gpu-context', 'x11')
                    if ret_ctx < 0:
                        self._facade.logger.warning(f"设置gpu-context=x11失败(错误码:{ret_ctx})，尝试x11egl")
                        ret_ctx = _mpv_set_option_string(self._facade.mpv_handle, 'gpu-context', 'x11egl')
                        if ret_ctx < 0:
                            self._facade.logger.error(f"设置gpu-context=x11egl也失败(错误码:{ret_ctx})，wid嵌入可能无法工作")
                        else:
                            self._facade.logger.info("设置gpu-context=x11egl成功")
                    else:
                        self._facade.logger.info("设置gpu-context=x11成功")
                _mpv_set_option_string(self._facade.mpv_handle, 'force-window', 'no')

            # 注意：_use_render_api 保存在 facade（MpvPlayerController）上，
            # MpvPlayback 自身没有该属性。之前误用 getattr(self, ...) 恒为 False，
            # 导致 macOS 上 vo 被再次改写为非 libmpv，无画面。
            if not (is_macos() and getattr(self._facade, '_use_render_api', False)):
                _mpv_set_option_string(self._facade.mpv_handle, 'vo', vo)
            # 硬解模式：auto-copy（copy-back，vf 滤镜可用）/ auto（原生，最快但滤镜受限）/ no（软解）
            # 已保存的运动补偿或细节增强需要 lavfi 滤镜：用户选 auto 时自动改为 auto-copy，
            # 避免每次起播滤镜都被 mpv 静默禁用；两项都关时保持用户选择。
            hwdec_raw = self._facade._playback_settings.get('hwdec', 'auto-copy')
            try:
                from core.config_manager import ConfigManager
                _saved_video_eq = ConfigManager().load_video_eq()
            except Exception as _e:
                self._facade.logger.debug(f"读取视频增强配置失败，按未开启处理: {_e}")
                _saved_video_eq = {}
            hwdec = effective_hwdec(hwdec_raw, _saved_video_eq)
            if hwdec != normalize_hwdec(hwdec_raw):
                self._facade.logger.info(
                    "运动补偿/细节增强已开启，硬解自动使用 copy-back(auto-copy) 以支持滤镜"
                )
            _mpv_set_option_string(self._facade.mpv_handle, 'hwdec', hwdec)
            # 坏包处理默认用 mpv 默认值：如果上一次实例留下了 nonkey，这里必须复位，
            # 否则新实例会一直只解关键帧
            _mpv_set_property_string(
                self._facade.mpv_handle, 'vd-lavc-skipframe', 'default')
            self._facade._keyframe_skip_active = False
            _mpv_set_option_string(self._facade.mpv_handle, 'osc', 'no')
            _mpv_set_option_string(self._facade.mpv_handle, 'osd-bar', 'no')

            _mpv_set_property_string(self._facade.mpv_handle, 'osd-font-size', '18')
            _mpv_set_property_string(self._facade.mpv_handle, 'osd-border-size', '2')
            _mpv_set_property_string(self._facade.mpv_handle, 'osd-shadow-offset', '1.5')
            _mpv_set_property_string(self._facade.mpv_handle, 'osd-spacing', '0.5')
            _mpv_set_property_string(self._facade.mpv_handle, 'osd-margin-x', '24')
            _mpv_set_property_string(self._facade.mpv_handle, 'osd-margin-y', '24')
            _mpv_set_property_string(self._facade.mpv_handle, 'osd-align-x', 'left')
            _mpv_set_property_string(self._facade.mpv_handle, 'osd-align-y', 'top')
            self._facade._apply_osd_colors()
            # 按模块设置日志级别。默认只投递 warn 及以上，避免 debug 日志在 UI 线程
            # 被 100ms 的 _process_events 定时器批量解码转发导致播放卡顿
            # （demuxer/vd/ad/hwdec 的 debug 日志在播放期间会持续大量生成）。
            # 需要诊断编解码/探测问题时，设置环境变量 MPV_DEBUG_LOG=1 开启 debug 日志。
            # 注意：还需调用 mpv_request_log_messages 才能让 MPV_EVENT_LOG_MESSAGE
            # 事件被投递到事件队列，否则日志永远不会输出。
            if os.environ.get('MPV_DEBUG_LOG', '0') == '1':
                _mpv_set_property_string(
                    self._facade.mpv_handle, 'msg-level',
                    'all=fatal,demuxer=debug,vd=debug,ad=debug,hwdec=debug,vo=error,gpu=error'
                )
                _log_request_level = b'debug'
            elif self._render_diag_enabled():
                # macOS 渲染诊断：把 vo/gpu 的 info 级日志放出来，用于确认
                # VO: [libmpv] 的真实初始化结果和 gpu-api/gpu-context 取值。
                # 只在本诊断版本开启，下个版本随诊断代码一起移除。
                _mpv_set_property_string(
                    self._facade.mpv_handle, 'msg-level',
                    'all=fatal,vd=warn,ffmpeg=warn,vo=info,gpu=info')
                _log_request_level = b'info'
            else:
                # 保留 vo/gpu 的 error 日志：用于识别 D3D11 上下文初始化失败并自动降级。
                # vd/ffmpeg 的 warn：只有坏包/丢包时解码器才会输出，量很小，但是判断
                # “该只解关键帧等恢复”的唯一依据，转发时由上层做限频。
                _mpv_set_property_string(
                    self._facade.mpv_handle, 'msg-level',
                    'all=fatal,vd=warn,ffmpeg=warn,vo=error,gpu=error')
                _log_request_level = b'warn'
            try:
                # 必须通过 _mpv_mod.libmpv 访问，不能用模块级导入的 libmpv
                # （模块级导入时 libmpv 是 None，_ensure_libmpv_loaded() 后才被赋值）
                _mpv_mod.libmpv.mpv_request_log_messages(self._facade.mpv_handle, _log_request_level)
            except Exception as _e:
                self._facade.logger.debug(f"mpv_request_log_messages 调用失败: {_e}")
            _mpv_set_property_string(self._facade.mpv_handle, 'terminal', 'no')
            _mpv_set_property_string(self._facade.mpv_handle, 'no-window-dragging', 'yes')
            _mpv_set_property_string(self._facade.mpv_handle, 'window-scale', '1.0')
            _mpv_set_property_string(self._facade.mpv_handle, 'border', 'no')

            _mpv_set_property_string(self._facade.mpv_handle, 'keep-open', 'yes')
            _mpv_set_property_string(self._facade.mpv_handle, 'idle', 'yes')
            _mpv_set_property_string(self._facade.mpv_handle, 'ytdl', 'no')

            # mpv 新版废弃 video-aspect-override=-1，需用 'no' + video-aspect-mode=container
            _mpv_set_property_string(self._facade.mpv_handle, 'video-aspect-override', 'no')
            _mpv_set_property_string(self._facade.mpv_handle, 'video-aspect-mode', 'container')
            _mpv_set_property_string(self._facade.mpv_handle, 'keepaspect', 'yes')
            _mpv_set_property_string(self._facade.mpv_handle, 'panscan', '0.0')

            ua = self._facade._playback_settings.get('user_agent', DEFAULT_USER_AGENT)
            if ua:
                _mpv_set_property_string(self._facade.mpv_handle, 'user-agent', ua)

            # mpv 0.42 起 tls-verify 默认才是 yes，旧版默认 no。只写 "关闭" 分支会让
            # 用户勾选的"校验证书"在旧版 libmpv 上静默失效，因此两个方向都显式下发。
            tls_verify = bool(self._facade._playback_settings.get('tls_verify', True))
            _mpv_set_property_string(
                self._facade.mpv_handle, 'tls-verify', 'yes' if tls_verify else 'no')

            _mpv_set_property_string(self._facade.mpv_handle, 'mute', 'no')
            _mpv_set_property_string(self._facade.mpv_handle, 'audio', 'yes')
            _mpv_set_property_string(self._facade.mpv_handle, 'audio-device', 'auto')

            # 分操作超时：network-timeout 是 mpv 原生支持的“读超时”，
            # 打开/首帧由 UI 看门狗负责（见 PlaybackController._source_timeout_ms），
            # probe 由 demuxer-lavf-analyzeduration 上限约束。
            timeout_profile = resolve_timeout_profile(self._facade._playback_settings)
            _mpv_set_property_string(
                self._facade.mpv_handle, 'network-timeout',
                str(timeout_profile.read_sec))

            # 性能与卡顿优化：
            # - framedrop：视频输出慢时丢帧策略，默认 vo（VO 慢时丢帧），用户可配置
            # - cache-pause-initial=no：初始缓存阶段不暂停，避免直播流启动卡顿
            # - video-sync：音画同步基准，默认 audio（以音频时钟为基准），用户可配置
            # mpv 合法取值：no / vo / decoder / decoder+vo（yes 为 decoder+vo 的别名）。
            # 旧配置里的 insert/none/never 不是 mpv 认的值，会整条被拒绝，这里回落到默认 vo。
            framedrop_raw = str(self._facade._playback_settings.get('framedrop', 'vo')).lower()
            if framedrop_raw == 'yes':
                framedrop_raw = 'decoder+vo'
            if framedrop_raw not in ('no', 'vo', 'decoder', 'decoder+vo'):
                framedrop_raw = 'vo'
            _mpv_set_property_string(self._facade.mpv_handle, 'framedrop', framedrop_raw)
            _mpv_set_property_string(self._facade.mpv_handle, 'cache-pause-initial', 'no')
            # mpv 合法取值不含 'resample'（旧界面遗留），非法值整条被拒绝，回落 audio。
            video_sync_raw = str(self._facade._playback_settings.get('video_sync', 'audio')).lower()
            if video_sync_raw not in ('audio', 'display-resample', 'display-resample-vdrop',
                                      'display-resample-desync', 'display-tempo',
                                      'display-vdrop', 'display-adrop', 'display-desync', 'desync'):
                video_sync_raw = 'audio'
            _mpv_set_property_string(self._facade.mpv_handle, 'video-sync', video_sync_raw)

            # 反交错：
            # - auto：交给 mpv 的 deinterlace=auto，由 FFmpeg 判断帧是否隔行后再插 bwdif，
            #   逐行片源不付滤镜开销（这才是「自动」的真实语义）。
            # - yes（旧配置）：保留 yadif=mode=1（bob）滤镜，50i→50p，运动比 bwdif 帧模式更顺。
            deinterlace_raw = str(self._facade._playback_settings.get('deinterlace', 'no')).lower()
            if deinterlace_raw not in ('yes', 'no', 'auto'):
                deinterlace_raw = 'no'
            if deinterlace_raw == 'auto':
                self._facade._disable_deinterlace_filter()
                self._facade._set_mpv_string('deinterlace', 'auto')
            elif deinterlace_raw == 'yes':
                self._facade._set_mpv_string('deinterlace', 'no')
                self._facade._enable_deinterlace_filter()
            else:
                self._facade._set_mpv_string('deinterlace', 'no')

            passthrough = self._facade._playback_settings.get('audio_passthrough', 'never')
            if passthrough and passthrough != 'never':
                pt_val = AUDIO_SPDIF_MAP.get(passthrough, '')
                if pt_val:
                    _mpv_set_property_string(self._facade.mpv_handle, 'audio-spdif', pt_val)
                    self._facade.logger.info(f"音频直通已启用: {passthrough} -> {pt_val}")

            cpu_count = os.cpu_count() or 1
            threads = max(2, cpu_count // 2)
            _mpv_set_property_string(self._facade.mpv_handle, 'vd-lavc-threads', str(threads))

            if not initialize_mpv(self._facade.mpv_handle):
                error_msg = "初始化mpv失败"
                self._facade.logger.error(error_msg)
                self._facade._safe_emit(self._facade.play_error, error_msg)
                destroy_mpv(self._facade.mpv_handle)
                self._facade.mpv_handle = None
                return False

            try:
                _mpv_observe_property(self._facade.mpv_handle, 1, 'pause', MPV_FORMAT_FLAG)
            except Exception as e:
                self._facade.logger.warning(f"订阅pause属性失败: {str(e)}")
            try:
                # keep-open=yes 下直播 EOF 不产生 END_FILE，只能靠该属性感知断流
                _mpv_observe_property(self._facade.mpv_handle, 2, 'eof-reached', MPV_FORMAT_FLAG)
            except Exception as e:
                self._facade.logger.warning(f"订阅eof-reached属性失败: {str(e)}")

            self._facade.logger.info("mpv播放器初始化成功")

            if is_macos() and getattr(self._facade, '_use_render_api', False):
                try:
                    if hasattr(self._facade.video_widget, 'setup_render_context'):
                        if not self._facade.video_widget.setup_render_context(self._facade.mpv_handle):
                            self._facade.logger.error("macOS render context创建失败，视频可能无法显示")
                except Exception as e:
                    self._facade.logger.error(f"macOS render context初始化异常: {e}")

            if is_macos():
                try:
                    _ver = self._facade._get_mpv_property_string('mpv-version') or '?'
                    _vo = self._facade._get_mpv_property_string('vo') or '?'
                    _ga = self._facade._get_mpv_property_string('gpu-api') or '?'
                    _gc = self._facade._get_mpv_property_string('gpu-context') or '?'
                    self._facade.logger.info(f"macOS mpv诊断: version={_ver}, vo={_vo}, gpu-api={_ga}, gpu-context={_gc}")
                except Exception as e:
                    self._facade.logger.debug(f"macOS mpv诊断读取失败: {e}")

            try:
                _vo = self._facade._get_mpv_property_string('vo') or '?'
                _tp = self._facade._get_mpv_property_string('target-prim') or '?'
                _tt = self._facade._get_mpv_property_string('target-trc') or '?'
                _tm = self._facade._get_mpv_property_string('tone-mapping') or '?'
                _tch = self._facade._get_mpv_property_string('target-colorspace-hint') or '?'
                _ga = self._facade._get_mpv_property_string('gpu-api') or '?'
                _gc = self._facade._get_mpv_property_string('gpu-context') or '?'
                _csp = self._facade._get_mpv_property_string('d3d11-output-csp') or '?'
                _tpk = self._facade._get_mpv_property_string('target-peak') or '?'
                _gmm = self._facade._get_mpv_property_string('gamut-mapping-mode') or '?'
                self._facade.logger.info(
                    f"HDR诊断: vo={_vo}, gpu-api={_ga}, gpu-context={_gc}, "
                    f"target-prim={_tp}, target-trc={_tt}, tone-mapping={_tm}, "
                    f"target-colorspace-hint={_tch}, d3d11-output-csp={_csp}, "
                    f"target-peak={_tpk}, gamut-mapping-mode={_gmm}, "
                    f"hdr_mode={hdr_mode}"
                )
            except Exception as e:
                self._facade.logger.debug(f"HDR诊断读取失败: {e}")

            # 重建事件轮询定时器前先释放旧实例，避免 HDR 重初始化后
            # 两个定时器同时轮询同一个事件队列（重复 drain、泄漏）
            _old_event_timer = getattr(self._facade, 'event_timer', None)
            if _old_event_timer:
                try:
                    _old_event_timer.stop()
                    _old_event_timer.deleteLater()
                except Exception as _e:
                    logger.debug(f"释放旧 event_timer 失败: {_e}")
            self._facade.event_timer = QTimer()
            self._facade.event_timer.timeout.connect(self._facade._process_events)
            self._facade.event_timer.start(100)

            self._facade._mpv_initialized = True
            return True

        except Exception as e:
            error_msg = f"初始化mpv播放器失败: {str(e)}"
            self._facade.logger.error(error_msg)
            self._facade._safe_emit(self._facade.play_error, error_msg)
            if self._facade.mpv_handle:
                destroy_mpv(self._facade.mpv_handle)
                self._facade.mpv_handle = None
            return False

    def _fix_unc_path(self, path):
        if not path:
            return path
        if not is_windows():
            return path
        if path.startswith('//'):
            path = '\\\\' + path[2:]
            return path.replace('/', '\\')
        if path.startswith('\\\\'):
            return path.replace('/', '\\')
        if len(path) >= 2 and path[1] == ':':
            return path.replace('/', '\\')
        return path

    def _get_video_resolution(self):
        """获取当前视频分辨率，返回 (width, height)"""
        try:
            w = self._facade._get_mpv_property_int('width') or 0
            h = self._facade._get_mpv_property_int('height') or 0
            return w, h
        except Exception:
            return 0, 0

    def _guess_protocol(self, url):
        if not url:
            return '未知'
        u = url.lower()
        if u.startswith('bd://'):
            return 'BLURAY'
        family = classify_stream_url(url)
        if family == 'hls':
            return 'HLS'
        if family == 'dash':
            return 'DASH'
        if family == 'rtsp':
            return 'RTSP'
        if family == 'rtp':
            return 'RTP/UDP'
        if family == 'srt':
            return 'SRT'
        if family == 'http':
            return 'HTTP'
        if family == 'file':
            if MpvPlayback._is_network_drive(url):
                return 'NET-FILE'
            return 'FILE'
        return '未知'

    def _has_video_track(self):
        """检查当前播放的流是否包含真实视频轨（非 albumart）。

        用于截图前判断：纯音频频道（如电视伴音）没有视频帧，
        screenshot-to-file 会失败并产生 ERROR 日志。
        """
        try:
            track_list_str = self._facade._get_mpv_property_string('track-list') or ''
            if not track_list_str:
                return False
            import json
            tracks = json.loads(track_list_str)
            for t in tracks:
                if t.get('type') == 'video' and not t.get('albumart', False):
                    return True
            return False
        except Exception:
            return False

    def _is_4k_or_above(self) -> bool:
        """检测当前视频是否为 4K 及以上分辨率"""
        w, h = self._facade._get_video_resolution()
        return w >= 3840 or h >= 2160

    @staticmethod
    def _is_network_drive(path):
        if not is_windows():
            path_lower = path.lower()
            return path_lower.startswith('//') or path_lower.startswith('\\\\')
        try:
            path_lower = path.lower()
            if path_lower.startswith('//') or path_lower.startswith('\\\\'):
                return True
            drive = os.path.splitdrive(path)[0]
            if not drive or len(drive) != 2 or drive[1] != ':':
                return False
            kernel32 = ctypes.windll.kernel32
            DRIVE_REMOTE = 4
            return kernel32.GetDriveTypeW(drive + '\\') == DRIVE_REMOTE
        except Exception:
            return False

    def _is_network_url(self, url):
        if not url:
            return False
        return is_network_stream_url(url)

    def _normalize_url(self, url):
        if not url:
            return url
        u = url.lower()
        is_network = (is_network_stream_url(u) or u.startswith('file://') or
                      '.m3u8' in u)
        if is_network:
            return url
        if self._facade._is_network_drive(url):
            fixed = self._facade._fix_unc_path(url)
            bdmv = self._facade._detect_bdmv_path(fixed)
            if bdmv:
                self._facade.logger.info(f"检测到蓝光原盘结构: {bdmv}")
                return f'bd://{bdmv}'
            if fixed != url:
                self._facade.logger.debug(f"网络路径格式修正: {url[:80]}... -> {fixed[:80]}...")
            return fixed
        bdmv = self._facade._detect_bdmv_path(url)
        if bdmv:
            self._facade.logger.info(f"检测到蓝光原盘结构: {bdmv}")
            return f'bd://{bdmv}'
        try:
            from pathlib import Path
            path = Path(url)
            if path.is_absolute():
                normalized = path.resolve().as_uri()
                if normalized != url:
                    self._facade.logger.debug(f"本地文件路径已规范化: {url[:80]}... -> {normalized[:80]}...")
                return normalized
        except Exception as e:
            self._facade.logger.debug(f"路径规范化失败，使用原始URL: {e}")
        return url

    def _process_events(self):
        if self._facade._terminated:
            return
        with self._facade._lock:
            handle = self._facade.mpv_handle
            if not handle:
                return
        # 单次最多处理的事件数：mpv 在缓冲/日志爆发时事件可能持续到达，
        # 无上限 drain 会长时间占用 UI 线程导致画面卡顿
        max_events = 200
        processed = 0
        try:
            while not self._facade._terminated and processed < max_events:
                processed += 1
                with self._facade._lock:
                    if self._facade._terminated or self._facade.mpv_handle is not handle:
                        return
                    from services.mpv_common import libmpv as _libmpv
                    event_ptr = _libmpv.mpv_wait_event(handle, 0.0)
                    if not event_ptr:
                        return
                    event = ctypes.cast(event_ptr, ctypes.POINTER(mpv_event)).contents

                if event.event_id == MPV_EVENT_NONE:
                    return

                if event.event_id == MPV_EVENT_PROPERTY_CHANGE:
                    if event.data:
                        try:
                            import ctypes as _ctypes
                            prop = _ctypes.cast(event.data, _ctypes.POINTER(mpv_event_property)).contents
                            if prop.name:
                                name = _ctypes.cast(prop.name, _ctypes.c_char_p).value
                                if name and name.decode('utf-8', errors='ignore') == 'pause':
                                    if prop.format == MPV_FORMAT_FLAG and prop.data:
                                        val_ptr = _ctypes.cast(prop.data, _ctypes.POINTER(_ctypes.c_int)).contents
                                        new_paused = bool(val_ptr.value)
                                        if new_paused != self._facade.is_paused:
                                            self._facade.is_paused = new_paused
                                            self._facade._safe_emit(self._facade.play_state_changed, not new_paused)
                                    elif prop.format == MPV_FORMAT_STRING and prop.data:
                                        val_ptr = _ctypes.cast(prop.data, _ctypes.POINTER(_ctypes.c_char_p)).contents
                                        if val_ptr:
                                            val = val_ptr.decode('utf-8', errors='ignore')
                                            new_paused = (val == 'yes')
                                            if new_paused != self._facade.is_paused:
                                                self._facade.is_paused = new_paused
                                                self._facade._safe_emit(self._facade.play_state_changed, not new_paused)
                                elif name and name.decode('utf-8', errors='ignore') == 'eof-reached':
                                    if prop.format == MPV_FORMAT_FLAG and prop.data:
                                        val_ptr = _ctypes.cast(prop.data, _ctypes.POINTER(_ctypes.c_int)).contents
                                        if bool(val_ptr.value):
                                            self._on_live_eof()
                        except Exception as _e:
                            self._facade.logger.debug(f"处理 pause 属性变更事件失败: {_e}")

                elif event.event_id == MPV_EVENT_FILE_LOADED:
                    # 恢复播放：退避阶梯重置，但窗口内失败记录保留（预算仍生效）
                    self._facade.reconnect_budget.note_success()
                    self._facade._reconnect_count = self._facade.reconnect_budget.attempt
                    self._facade._reconnect_exhausted = self._facade.reconnect_budget.exhausted
                    self._facade._reconnect_in_progress = False
                    self._facade._last_reconnect_ts = 0.0
                    self._facade.is_connecting = False
                    self._facade._eof_notified_url = None
                    self._facade._switching_channel = False
                    self._facade.is_playing = True
                    # 只有真正 FILE_LOADED 才切到"正在播放"，避免 loadfile 后假播放
                    self._facade._safe_emit(self._facade.play_state_changed, True)
                    # 新文件加载成功后重置位置日志计数，否则计数器只增不减，
                    # 后续频道的前几次位置日志会被吞掉
                    self._facade._pos_log_count = 0
                    self._facade._schedule_media_info_start()
                    self._facade._adjust_buffer_for_content()
                    self._schedule_render_diag_capture()
                    # 新文件：重置 HDR 延时复查计数
                    self._facade._hdr_recheck_attempts = 0
                    self._facade._hdr_recheck_pending = False
                    self._facade._apply_hdr_on_file_loaded()
                    if self._facade.audio_visual:
                        self._facade.audio_visual.auto_enable_if_audio()
                    self._facade._safe_emit(self._facade.file_loaded)

                elif event.event_id == MPV_EVENT_VIDEO_RECONFIG:
                    # 首帧已配置到视频输出：mpv 0.42 起音频先起播时首帧按自身时间戳
                    # 出画，用 time-pos>0 判定会把音频起播误记成首帧（纯音频更明显）。
                    self._mark_first_frame()

                elif event.event_id == MPV_EVENT_END_FILE:
                    if event.data:
                        end_file = ctypes.cast(event.data, ctypes.POINTER(mpv_event_end_file)).contents
                        reason = end_file.reason
                        if reason == MPV_END_FILE_REASON_EOF:
                            if self._facade._user_stopped:
                                self._facade.logger.debug("END_FILE_EOF: 用户已停止，忽略")
                            elif self._facade.current_url and self._facade._is_network_url(self._facade.current_url):
                                self._facade.logger.info("END_FILE_EOF: 流播放到终点，请求续播")
                                self._facade.is_playing = False
                                self._facade.is_paused = False
                                self._facade._safe_emit(self._facade.play_state_changed, False)
                                self._facade._safe_emit(self._facade.timeshift_continue_requested)
                            else:
                                self._facade.logger.debug("END_FILE_EOF: 非网络流，正常结束")
                                ended_url = self._facade.current_url or ''
                                # 保存播放位置（用于断点续播）
                                try:
                                    pos_sec = self._facade._get_mpv_property_double('time-pos') or 0.0
                                    dur_sec = self._facade._get_mpv_property_double('duration') or 0.0
                                    if ended_url and pos_sec > 0:
                                        self._facade._safe_emit(
                                            self._facade.local_file_position_to_save,
                                            ended_url, float(pos_sec), float(dur_sec)
                                        )
                                except Exception as e:
                                    self._facade.logger.debug(f"保存播放位置失败: {e}")
                                self._facade.is_playing = False
                                self._facade.is_paused = False
                                self._facade._safe_emit(self._facade.play_state_changed, False)
                                self._facade._safe_emit(self._facade.local_file_ended, ended_url)
                        elif reason == MPV_END_FILE_REASON_ERROR:
                            if self._facade._switching_channel:
                                # 旧流被主动 stop 时产生的是 REASON_STOP，因此切换窗口内
                                # 收到的 ERROR 只可能来自新 URL 拉流失败。之前统一按
                                # "频道切换噪声"忽略，导致换台到坏源时 UI 停在假播放，
                                # 这里清除标记后继续走正常失败/重连路径。
                                self._facade._switching_channel = False
                                self._facade.logger.warning(
                                    "END_FILE错误: 换台后新源加载失败，按播放失败处理")
                            if self._facade._user_stopped:
                                self._facade.logger.debug("END_FILE错误: 用户已停止，忽略")
                            elif self._facade.current_url:
                                is_net_file = self._facade._is_network_drive(self._facade.current_url)
                                is_network_url = is_network_stream_url(
                                    self._facade.current_url)
                                if not is_net_file and not is_network_url:
                                    self._facade.logger.debug(f"END_FILE错误(本地文件)，不重连: reason={reason}")
                                    self._facade.is_playing = False
                                    self._facade.is_paused = False
                                    self._facade._safe_emit(self._facade.play_state_changed, False)
                                else:
                                    err_str = (
                                        self._facade._get_mpv_error_string(end_file.error)
                                        if hasattr(end_file, 'error')
                                        else f"error_code={reason}"
                                    )
                                    self._facade.logger.warning(
                                        f"END_FILE错误，尝试重连: {err_str}, "
                                        f"is_net_file={is_net_file}"
                                    )
                                    self._facade.is_playing = False
                                    self._facade.is_paused = False
                                    self._facade._safe_emit(self._facade.play_state_changed, False)
                                    if self._facade._reconnect_exhausted:
                                        self._facade.logger.warning(
                                            "重连预算已耗尽，忽略新的 END_FILE 错误（等待用户重试/换台）")
                                    else:
                                        decision = self._facade.reconnect_budget.note_failure(
                                            time.monotonic())
                                        if decision.reason == 'duplicate':
                                            self._facade.logger.debug(
                                                "同一失败已在其他路径处理，忽略重复重连")
                                        elif decision.exhausted:
                                            self._facade._reconnect_count = decision.attempt
                                            self._facade._reconnect_exhausted = True
                                            self._facade.logger.error(
                                                f"重连预算耗尽（窗口内 {decision.attempt} 次失败），停止重连")
                                            self._facade._safe_emit(
                                                self._facade.play_error,
                                                "重连失败，请检查网络或更换频道")
                                        else:
                                            self._facade._reconnect_count = decision.attempt
                                            self._facade._next_reconnect_delay_ms = decision.delay_ms
                                            self._facade.stream_health.note_reconnect()
                                            self._facade.logger.info(
                                                f"断线自动重连 ({decision.attempt}/"
                                                f"{self._facade._max_reconnect})，"
                                                f"{decision.delay_sec:.0f}s 后重试")
                                            self._facade._safe_emit(
                                                self._facade.reconnect_requested,
                                                self._facade.current_url)
                        elif reason in (MPV_END_FILE_REASON_STOP, MPV_END_FILE_REASON_QUIT):
                            self._facade.logger.debug(f"END_FILE: 正常停止/退出 reason={reason}")
                        else:
                            self._facade.logger.warning(f"END_FILE: 未知reason={reason}")

                elif event.event_id == MPV_EVENT_LOG_MESSAGE:
                    # 将 mpv 内部日志转发到 app logger（仅 demuxer/vd/ad/hwdec 模块的 debug 日志，
                    # 由 msg-level 和 mpv_request_log_messages 共同控制）
                    if event.data:
                        try:
                            log_msg = ctypes.cast(event.data, ctypes.POINTER(mpv_event_log_message)).contents
                            prefix = log_msg.prefix.decode('utf-8', errors='ignore') if log_msg.prefix else ''
                            level = log_msg.level.decode('utf-8', errors='ignore') if log_msg.level else ''
                            text = log_msg.text.decode('utf-8', errors='ignore').rstrip() if log_msg.text else ''
                            if not text:
                                continue
                            # 坏包判定只看视频解码模块的“宏块/切片解不动”，
                            # 起播从 GOP 中间加入的噪声不算；error/fatal 一律原样
                            # 转发，不能被关键词降级成一条 warn。
                            damage = is_packet_damage_log(text, prefix)
                            if level in ('error', 'fatal'):
                                logger.error(f"[mpv:{prefix}] {text}")
                                if damage:
                                    # 已经按 error 原样记过，这里只喂状态机
                                    self._facade.note_stream_damage(
                                        text, prefix, log=False)
                            elif damage:
                                # 坏包日志交给限频闸门统一输出，避免丢包时刷屏
                                self._facade.note_stream_damage(text, prefix)
                                continue
                            elif level == 'warn':
                                logger.warning(f"[mpv:{prefix}] {text}")
                            elif level == 'info' and self._render_diag_enabled():
                                # 诊断开启时才把 info 级落到文件：否则 vo/gpu 的初始化
                                # 行（VO: [libmpv]、gpu-api 等）会被降级成 debug 丢弃，
                                # 等于白放开 msg-level
                                logger.info(f"[mpv:{prefix}] {text}")
                            else:
                                logger.debug(f"[mpv:{prefix}] {text}")
                            self._maybe_trigger_gpu_fallback(text)
                        except Exception as _e:
                            logger.debug(f"处理 mpv 日志消息失败: {_e}")

        except Exception as e:
            self._facade.logger.error(f"处理 mpv 事件失败：{str(e)}")

    def _on_live_eof(self):
        """直播流 EOF（keep-open=yes 下不会产生 END_FILE）的统一入口。

        只在"网络直播流"上触发断流重连；网络点播（有明确时长）与本地文件
        视为正常结束，不能重连，否则会从头循环播放。
        """
        facade = self._facade
        url = facade.current_url or ''
        if facade._terminated or facade._user_stopped or not url:
            return
        if getattr(facade, '_eof_notified_url', None) == url:
            return
        is_network_url = is_network_stream_url(url)
        if not is_network_url:
            return
        facade._eof_notified_url = url
        facade.logger.info("检测到 eof-reached（播放到达流末尾），交由上层按直播/回看/点播分别处理")
        facade.is_playing = False
        facade.is_paused = True
        facade._safe_emit(facade.play_state_changed, False)
        facade._safe_emit(facade.timeshift_continue_requested)

    # GPU 上下文/ D3D11 设备初始化失败的 mpv 日志特征（小写匹配）
    _GPU_INIT_FAILURE_MARKERS = (
        'failed initializing any suitable gpu context',
        'could not create d3d11 device',
        'failed to create d3d11 device',
        'error creating d3d11 device',
        'failed to initialize d3d11',
    )

    def _maybe_trigger_gpu_fallback(self, text):
        """首次硬渲染失败时降级为 OpenGL 并重建一次渲染（仅 Windows + auto）。"""
        if not is_windows() or getattr(self._facade, '_gpu_fallback_done', False):
            return
        if str(self._facade._playback_settings.get('gpu_api', 'auto') or 'auto').lower() != 'auto':
            return
        low = text.lower()
        if not any(marker in low for marker in self._GPU_INIT_FAILURE_MARKERS):
            return
        self._facade._gpu_fallback_done = True
        self._facade.logger.warning(
            '检测到 GPU 渲染上下文初始化失败，自动降级为 OpenGL 并重建播放')
        self._facade._playback_settings['gpu_api'] = 'opengl'
        try:
            from core.config_manager import ConfigManager
            ConfigManager().save_video_eq({'gpu_api': 'opengl'})
        except Exception as e:
            self._facade.logger.debug(f"持久化 GPU 降级配置失败: {e}")
        from PySide6.QtCore import QTimer
        # 事件处理期间持有 _lock，延迟到本轮事件处理结束后再重建，避免重入
        QTimer.singleShot(0, self._apply_gpu_fallback)

    def _apply_gpu_fallback(self):
        try:
            hdr_mode = self._facade._playback_settings.get('hdr_output_mode', 'disable')
            self.reinit_for_hdr_change(hdr_mode)
        except Exception as e:
            self._facade.logger.error(f"GPU 降级重建播放失败: {e}")

    def _reset_demuxer_options(self):
        try:
            self._facade._set_mpv_string('demuxer', '')
            self._facade._set_mpv_string('demuxer-lavf-format', '')
            self._facade._set_mpv_string('demuxer-lavf-probesize', '5000000')
            self._facade._set_mpv_string('demuxer-lavf-analyzeduration', '5')
            self._facade._set_mpv_string('demuxer-lavf-buffersize', '')
            self._facade._set_mpv_string('cache', 'no')
            self._facade._set_mpv_string('cache-secs', '')
            self._facade._set_mpv_string('demuxer-max-bytes', '')
            self._facade._set_mpv_string('demuxer-max-back-bytes', '')
            self._facade._set_mpv_string('demuxer-readahead-secs', '')
            self._facade._set_mpv_string('force-seekable', '')
            self._facade._set_mpv_string('demuxer-seekable-cache', 'no')
            self._facade._set_mpv_string('demuxer-cache-wait', 'no')
            self._facade._set_mpv_string('rtsp-transport', '')
            self._facade.logger.debug("[mpv] 已重置demuxer/cache选项")
        except Exception as e:
            self._facade.logger.debug(f"重置demuxer选项失败: {e}")

    def _schedule_media_info_start(self):
        # 重入标记保存在 facade 上（play() 会把它重置为 False），
        # 之前读取 self 上的同名属性恒为 False，防重入完全失效
        if getattr(self._facade, '_media_info_scheduled', False):
            return
        self._facade._media_info_scheduled = True

        if hasattr(self._facade, '_live_info_timer') and self._facade._live_info_timer:
            self._facade._live_info_timer.stop()

        if hasattr(self._facade, '_media_info_timer') and self._facade._media_info_timer:
            try:
                self._facade._media_info_timer.stop()
                self._facade._media_info_timer.deleteLater()
            except Exception as _e:
                logger.debug(f"释放旧 media_info_timer 失败: {_e}")
        # 用真正的单次定时器（而不是对实例调用静态 singleShot），
        # 这样 stop() 才能真正取消"延迟启动 live info"的动作
        self._facade._media_info_timer = QTimer()
        self._facade._media_info_timer.setSingleShot(True)
        self._facade._media_info_timer.timeout.connect(self._facade._start_live_info_timer)
        self._facade._media_info_timer.start(1000)

        QTimer.singleShot(3000, self._facade._capture_thumbnail)

    def _schedule_render_diag_capture(self):
        """诊断：播放稳定后让 mpv 自己抓一帧，判断到底有没有画出画面。

        只受 GUANGYU_RENDER_DIAG 控制（仅 macOS），每个会话只抓一次。
        这里用 screenshot-to-file 而不是 screenshot-raw：raw 会把整帧展开成
        node 数组返回（2560x1442 约 3.5 亿字节、千万级 ctypes 遍历），代价远超收益；
        两者都是让 mpv 自己渲染抓帧，判据等价。
        """
        if not self._render_diag_enabled():
            return
        if getattr(self._facade, '_render_diag_capture_done', False):
            return
        self._facade._render_diag_capture_done = True
        QTimer.singleShot(6000, self._run_render_diag_capture)

    def _run_render_diag_capture(self):
        """把抓帧放到后台线程，避免阻塞 GUI/mpv 渲染管线。"""
        if not self._render_diag_enabled():
            return
        handle = getattr(self._facade, 'mpv_handle', None)
        if not handle or getattr(self._facade, '_terminated', False):
            return
        try:
            threading.Thread(
                target=self._render_diag_capture_worker, args=(handle,), daemon=True
            ).start()
        except Exception as e:
            logger.debug(f"[render-diag] 启动抓帧线程失败: {e}")

    def _render_diag_capture_worker(self, handle):
        """后台线程：读 vo 状态 + 让 mpv 截图，再分析是否纯黑。"""
        import tempfile
        facade = self._facade
        path = ''
        try:
            vo_conf = facade._get_mpv_property_string('vo-configured')
            current_vo = facade._get_mpv_property_string('current-vo')
            vw = facade._get_mpv_property_int('video-params/w')
            vh = facade._get_mpv_property_int('video-params/h')
            hw = facade._get_mpv_property_string('hwdec-current')
            logger.info(
                f"[render-diag] vo 状态: vo-configured={vo_conf} current-vo={current_vo} "
                f"video-params={vw}x{vh} hwdec-current={hw or '无'}"
            )
            path = os.path.join(
                tempfile.gettempdir(),
                f'guangyu-render-diag-{int(time.time() * 1000)}.png',
            )
            from services.mpv_common import send_command
            # 与缩略图线程同样的约束：句柄身份校验和调用放在同一把锁内，
            # terminate() 在锁内销毁句柄，出锁后再调就会 UAF
            with facade._lock:
                if facade._terminated or facade.mpv_handle is not handle:
                    return
                send_command(handle, ['screenshot-to-file', path, 'video'])
            # 等 mpv 把文件写出来（最多 3 秒）
            for _ in range(30):
                time.sleep(0.1)
                if os.path.exists(path) and os.path.getsize(path) > 0:
                    break
            if not (os.path.exists(path) and os.path.getsize(path) > 0):
                logger.info("[render-diag] 抓帧失败：mpv 没有输出画面（问题在 vo 侧）")
                return
            self._analyse_render_diag_capture(path)
        except Exception as e:
            logger.info(f"[render-diag] 抓帧异常: {e}")
        finally:
            if path:
                try:
                    os.remove(path)
                except OSError:
                    pass

    def _analyse_render_diag_capture(self, path):
        """分析 mpv 截下来的那一帧：尺寸 + 采样亮度，判断是否纯黑。"""
        from PySide6.QtGui import QImage
        img = QImage(path)
        if img.isNull():
            logger.info(f"[render-diag] 抓帧成功但图片无法解析: {path}")
            return
        small = img.scaled(24, 24)
        total = small.width() * small.height()
        non_black = 0
        max_luma = 0
        for y in range(small.height()):
            for x in range(small.width()):
                color = small.pixelColor(x, y)
                luma = (color.red() + color.green() + color.blue()) // 3
                if luma > 8:
                    non_black += 1
                if luma > max_luma:
                    max_luma = luma
        verdict = (
            '帧有内容 → 黑屏发生在上屏（GL 合成）环节'
            if non_black else '整帧纯黑 → 问题在 vo/解码侧'
        )
        logger.info(
            f"[render-diag] 抓帧成功 {img.width()}x{img.height()}，"
            f"采样 {total} 点非黑 {non_black}，最大亮度 {max_luma}，{verdict}"
        )

    def _setup_bluray_options(self):
        try:
            self._facade._set_mpv_string('demuxer', '')
            self._facade._set_mpv_string('demuxer-lavf-format', '')
            self._facade._set_mpv_string('demuxer-lavf-probesize', '100000000')
            self._facade._set_mpv_string('demuxer-lavf-analyzeduration', '20')
            self._facade._set_mpv_string('cache', 'yes')
            self._facade._set_cache_param('cache-secs', '180')
            self._facade._set_cache_param('demuxer-max-bytes', '2048MiB')
            self._facade._set_mpv_string('demuxer-max-back-bytes', '1024MiB')
            self._facade._set_cache_param('demuxer-readahead-secs', '60')
            self._facade._set_mpv_string('force-seekable', 'yes')
            self._facade._set_mpv_string('demuxer-seekable-cache', 'yes')
            self._facade.logger.debug("[mpv] 蓝光原盘选项已设置: cache=180s, probesize=100M, max=2048MiB")
        except Exception as e:
            self._facade.logger.debug(f"设置蓝光原盘选项失败: {e}")

    def _setup_network_drive_options(self):
        try:
            self._facade._set_mpv_string('demuxer', '')
            self._facade._set_mpv_string('demuxer-lavf-format', '')
            self._facade._set_mpv_string('demuxer-lavf-probesize', '50000000')
            self._facade._set_mpv_string('demuxer-lavf-analyzeduration', '10')
            # mpv 规定 demuxer-lavf-buffersize 最大值为 10485760（10MiB），
            # 超出会被拒绝并导致整个网络挂载盘配置失败（参考 app.log 错误：
            # "The demuxer-lavf-buffersize option must be <= 10485760"）
            self._facade._set_mpv_string('demuxer-lavf-buffersize', '10485760')
            self._facade._set_mpv_string('cache', 'yes')
            self._facade._set_cache_param('cache-secs', '60')
            self._facade._set_cache_param('demuxer-max-bytes', '512MiB')
            self._facade._set_mpv_string('demuxer-max-back-bytes', '256MiB')
            self._facade._set_cache_param('demuxer-readahead-secs', '30')
            self._facade._set_mpv_string('force-seekable', 'yes')
            self._facade._set_mpv_string('demuxer-seekable-cache', 'yes')
            self._facade.logger.debug("[mpv] 网络挂载盘选项已设置: cache=yes, probesize=50M, readahead=30s")
        except Exception as e:
            self._facade.logger.debug(f"设置网络挂载盘选项失败: {e}")

    def _apply_cache_pause(self, is_live: bool):
        """cache-pause 分档：直播关，点播开且把恢复阈值收到 1 秒。

        直播缓存见底时 mpv 默认会暂停播放，恢复后延迟一路累积（越看越落后于
        直播边缘），所以直播固定 cache-pause=no；点播需要欠载暂停，并把
        cache-pause-wait 从默认 3s 收到 1s，缓冲回来后更快恢复。
        """
        try:
            if is_live:
                self._facade._set_mpv_string('cache-pause', 'no')
            else:
                self._facade._set_mpv_string('cache-pause', 'yes')
                self._facade._set_mpv_string('cache-pause-wait', '1')
        except Exception as e:
            self._facade.logger.debug(f"设置 cache-pause 失败: {e}")

    def _setup_protocol_options(self, url, program_duration=0):
        if not self._facade.mpv_handle or not url:
            return
        u = url.lower()

        # FCC 频道检测：统一走 fcc_service.resolve_fcc 的权威口径
        # （参数大小写不敏感、位置任意，兼容 /rtp/、/udp/ 路径与直连组播）。
        # 数据到达速度快且编码通常为 H.264/H.265，可使用更小的探测参数加速首帧。
        # 非 FCC 频道保留大 probesize 以兼容 CAVS 等编码。
        is_fcc = is_fcc_url(url)

        is_network = is_network_stream_url(u) or '.m3u8' in u
        # 直播/点播只在这里判一次，缓存分支与 cache-pause 分档共用同一口径
        is_vod = ('playseek' in u or 'starttime=' in u or 'endtime=' in u or
                  'catchup' in u or 'timeshift' in u or 'playback' in u)
        # 本地文件/蓝光原盘/网络挂载盘都按点播处理
        self._apply_cache_pause(is_live=is_network and not is_vod)
        if u.startswith('bd://'):
            self._facade._setup_bluray_options()
            return
        if not is_network:
            if self._facade._is_network_drive(url):
                self._facade._setup_network_drive_options()
                return
            self._facade._reset_demuxer_options()
            return

        settings = self._facade._playback_settings
        _timeout_profile = resolve_timeout_profile(settings)

        # 用户自定义 probesize/analyzeduration 覆盖（0 表示使用各流类型的自动值）
        _probe_override = int(settings.get('probesize_override', 0) or 0)
        _analyze_override = float(settings.get('analyzeduration_override', 0) or 0)

        def _probe(probesize, analyzeduration):
            """应用用户覆盖值（如果已配置）。

            analyzeduration 同时受“探测超时”上限约束：mpv 没有独立的 probe
            timeout 选项，只能限制 lavf 分析时长，真正卡死由首帧看门狗兜底。
            """
            p = str(_probe_override) if _probe_override > 0 else str(probesize)
            if _analyze_override > 0:
                a = str(_analyze_override)
            else:
                a = str(min(float(analyzeduration), _timeout_profile.probe_sec))
            self._facade._set_mpv_string('demuxer-lavf-probesize', p)
            self._facade._set_mpv_string('demuxer-lavf-analyzeduration', a)

        def _apply_http_options(apply_proxy=True):
            """应用 Referer / 自定义 Header / UA / HTTP 代理。

            保守策略：mpegts-over-HTTP（含 FCC 代理的 /rtp/ URL）不接管
            http_proxy，避免把本应直连局域网的代理流量绕到外部代理，导致
            原本可播的频道不可播；同时显式清空，防止上一个频道的代理残留。
            """
            headers = settings.get('http_headers', '') or ''
            header_val = build_mpv_http_header_fields(headers)
            self._facade._set_mpv_string('http-header-fields', header_val)
            if header_val:
                self._facade.logger.debug("[mpv] http-headers set")

            ua = settings.get('user_agent', DEFAULT_USER_AGENT)
            if ua:
                self._facade._set_mpv_string('user-agent', ua)

            referer = settings.get('http_referer', '') or ''
            self._facade._set_mpv_string('referrer', referer)
            if referer:
                self._facade.logger.debug(f"[mpv] referrer set: {referer[:50]}")

            proxy = (settings.get('http_proxy', '') or '') if apply_proxy else ''
            self._facade._set_mpv_string('http-proxy', proxy)
            if proxy:
                self._facade.logger.debug(f"[mpv] http-proxy set: {proxy[:50]}")

        is_vod = ('playseek' in u or 'starttime=' in u or 'endtime=' in u or
                  'catchup' in u or 'timeshift' in u or 'playback' in u)

        cache_secs = max(program_duration, 3600) if program_duration > 0 else 3600
        cache_secs = min(cache_secs, 14400)
        max_bytes_mib = min(max(cache_secs * 2 // 60, 256), 4096)

        if u.startswith('rtsp://'):
            rtsp_transport = settings.get('rtsp_transport', 'tcp')
            self._facade._set_mpv_string('rtsp-transport', rtsp_transport)
            rtsp_ua = settings.get('rtsp_user_agent', 'VLC/3.0.18Libmpv')
            self._facade._set_mpv_string('user-agent', rtsp_ua)
            self._facade._set_mpv_string('cache', 'yes')
            self._facade._set_cache_param('cache-secs', str(cache_secs))
            self._facade._set_mpv_string('demuxer-lavf-format', '')
            if rtsp_transport == 'udp':
                _probe(500000, 1)
                self._facade._set_cache_param('demuxer-max-bytes', f'{max_bytes_mib}MiB')
                self._facade._set_mpv_string('demuxer-max-back-bytes', f'{max_bytes_mib}MiB')
                self._facade._set_cache_param('demuxer-readahead-secs', '5')
                self._facade._set_mpv_string('force-seekable', 'no')
                self._facade.logger.debug(f"[mpv] rtsp-udp-live cache={cache_secs} transport={rtsp_transport}")
            elif is_vod:
                _probe(5000000, 5)
                self._facade._set_mpv_string('force-seekable', 'yes')
                self._facade.logger.debug(f"[mpv] rtsp-vod cache={cache_secs} transport={rtsp_transport}")
            else:
                # 直播流需要足够的探测数据让 demuxer 识别编码格式（如 CAVS）
                # probesize=32 太少会导致 CAVS 流无法被识别（track-list 为空）
                _probe(5000000, 5)
                self._facade.logger.debug(f"[mpv] rtsp-tcp-live cache={cache_secs} transport={rtsp_transport}")
            return

        looks_ts = ('/rtp/' in u or u.endswith('.ts') or 'proto=http' in u or u.startswith('udp://'))
        if looks_ts:
            self._facade._set_mpv_string('demuxer', 'lavf')
            self._facade._set_mpv_string('demuxer-lavf-format', 'mpegts')
            if is_vod:
                _probe(5000000, 5)
                self._facade._set_mpv_string('force-seekable', 'yes')
            elif is_fcc:
                # FCC 快速换台：rtp2httpd 代理已预加入组播，流数据即时可用。
                # probesize 2MB 足够识别各种编码，analyzeduration 2s 进一步减少首帧等待。
                # （probesize 500KB 太小会导致部分频道无法识别编码 → 不出画面）
                _probe(2000000, 2)
            else:
                # 非 FCC 直播流需要足够的探测数据让 demuxer 识别编码格式（如 CAVS）
                # probesize=32 太少会导致 CAVS 流无法被识别（track-list 为空）
                _probe(5000000, 5)
            self._facade._set_mpv_string('demuxer-lavf-buffersize', '128000')
            self._facade._set_mpv_string('cache', 'yes')
            self._facade._set_mpv_string('force-seekable', 'yes')
            self._facade._set_mpv_string('demuxer-seekable-cache', 'yes')
            self._facade._set_cache_param('cache-secs', str(cache_secs))
            self._facade._set_cache_param('demuxer-max-bytes', f'{max_bytes_mib}MiB')
            self._facade._set_mpv_string('demuxer-max-back-bytes', f'{max_bytes_mib}MiB')
            self._facade._set_cache_param('demuxer-readahead-secs', '300')
            if is_http_url(u):
                # mpegts-over-HTTP（FCC 代理典型形态）也要应用 Referer/自定义 Header/UA
                _apply_http_options(apply_proxy=False)
            self._facade.logger.debug(
                f"[mpv] ts demux=mpegts cache={cache_secs}s "
                f"back={max_bytes_mib}MiB dur={program_duration}s fcc={is_fcc}"
            )
            return

        if '.m3u8' in u or 'format=hls' in u:
            self._facade._set_mpv_string('demuxer-lavf-format', '')
            self._facade._set_mpv_string('cache', 'yes')
            self._facade._set_cache_param('cache-secs', str(cache_secs))
            self._facade._set_cache_param('demuxer-max-bytes', f'{max_bytes_mib}MiB')
            self._facade._set_mpv_string('demuxer-max-back-bytes', f'{max_bytes_mib}MiB')
            self._facade._set_mpv_string('force-seekable', 'yes')
            self._facade._set_cache_param('demuxer-readahead-secs', '120')
            # HLS 流也需要设置 probesize/analyzeduration，否则使用 mpv 默认值
            # 可能导致部分 HLS 流（含损坏分片）无法正确识别编码
            _probe(5000000, 5)

            if is_http_url(u):
                # HLS 与 TS/通用分支对齐：应用 Referer/自定义 Header/UA/代理，
                # 否则冷启动直接播 HLS 时防盗链头不生效、代理永不生效
                _apply_http_options(apply_proxy=True)

            readahead = settings.get('hls_readahead_secs', 0)
            if readahead > 0:
                self._facade._set_cache_param('demuxer-readahead-secs', str(readahead))
            self._facade.logger.debug(f"[mpv] hls cache=yes seekable=yes vod={is_vod}")
            return

        self._facade._set_mpv_string('demuxer-lavf-format', '')
        if is_fcc and not is_vod:
            # FCC 频道：适度降低探测参数加速首帧（保留足够数据兼容各种编码）
            _probe(2000000, 2)
        else:
            # 显式设置 probesize/analyzeduration，确保 CAVS 等编码能被 demuxer 正确识别
            # （mpv 默认值可能因版本/平台不同而不一致）
            _probe(5000000, 5)
        self._facade._set_mpv_string('cache', 'yes')
        self._facade._set_cache_param('cache-secs', str(cache_secs))
        self._facade._set_cache_param('demuxer-max-bytes', f'{max_bytes_mib}MiB')
        self._facade._set_mpv_string('demuxer-max-back-bytes', f'{max_bytes_mib}MiB')
        self._facade._set_mpv_string('force-seekable', 'yes')
        self._facade._set_cache_param('demuxer-readahead-secs', '120')
        self._facade._set_mpv_string('demuxer-cache-wait', 'no')
        self._facade.logger.debug(f"[mpv] generic http cache=yes seekable=yes fcc={is_fcc}")

        if (u.startswith('http://') or u.startswith('https://')):
            _apply_http_options(apply_proxy=True)

    def _start_live_info_timer(self):
        if hasattr(self._facade, '_live_info_timer') and self._facade._live_info_timer:
            self._facade._live_info_timer.timeout.disconnect()
            self._facade._live_info_timer.stop()
            self._facade._live_info_timer.deleteLater()
        self._facade._static_info_counter = self._facade._STATIC_INFO_REFRESH_TICKS
        self._facade._live_info_timer = QTimer()
        self._facade._live_info_timer.timeout.connect(self._facade._update_live_info)
        self._facade._live_info_timer.start(500)

    def _stop_live_info_timer(self):
        if hasattr(self._facade, '_live_info_timer') and self._facade._live_info_timer:
            self._facade._live_info_timer.stop()

    def _update_live_info(self):
        if self._facade._terminated or not self._facade.mpv_handle:
            return

        self._facade._static_info_counter = getattr(self._facade, '_static_info_counter', 0) + 1
        if self._facade._static_info_counter >= self._facade._STATIC_INFO_REFRESH_TICKS:
            self._facade._static_info_counter = 0
            info = self._facade.get_live_media_info()
            if info:
                self._facade._safe_emit(self._facade.live_media_info_updated, info)

        if self._facade.is_playing:
            try:
                current_time = self._facade.get_current_time()
                total_time = self._facade.get_total_time()
                position = self._facade.get_position()

                self._facade._pos_log_count = getattr(self._facade, '_pos_log_count', 0) + 1
                if self._facade._pos_log_count in (1, 2, 3, 5, 10):
                    self._facade.logger.debug(
                        f"[SRC{self._facade._pos_log_count}] total={total_time} "
                        f"cur={current_time} pos={position} "
                        f"url={self._facade.current_url[:60] if self._facade.current_url else 'None'}..."
                    )

                self._facade._safe_emit(
                    self._facade.playback_position_updated,
                    int(current_time or 0),
                    int(total_time or 0),
                    float(position or 0)
                )
            except RuntimeError:
                pass

    def add_subtitle_file(self, file_path):
        try:
            if not self._facade.mpv_handle:
                return False
            return self._facade.send_command(['sub-add', file_path, 'select']) == 0
        except Exception as e:
            self._facade.logger.error(f"加载外部字幕失败: {e}")
            return False

    def chapter_next(self) -> bool:
        """跳转到下一章"""
        try:
            if not self._facade.mpv_handle or self._facade._terminated:
                return False
            return self._facade.send_command(['add', 'chapter', '1']) == 0
        except Exception as e:
            self._facade.logger.debug(f"下一章失败: {e}")
            return False

    def chapter_prev(self) -> bool:
        """跳转到上一章"""
        try:
            if not self._facade.mpv_handle or self._facade._terminated:
                return False
            return self._facade.send_command(['add', 'chapter', '-1']) == 0
        except Exception as e:
            self._facade.logger.debug(f"上一章失败: {e}")
            return False

    def ensure_ready_for_load(self):
        try:
            if not self._facade.mpv_handle or self._facade._terminated:
                return
            self._facade._set_mpv_string('pause', 'no')
            eof = self._facade._get_mpv_property_string('eof-reached')
            if eof and eof.lower() == 'yes':
                self._facade.send_command(['stop'])

        except Exception as _e:
            logger.debug(f"unexpected error: {_e}")

    def get_aspect_ratio(self) -> str:
        """读取当前画面比例（与 set_aspect_ratio 配对，用于播放设置持久化）"""
        return self._facade._current_aspect_ratio

    def get_audio_pts(self) -> float:
        """获取音频当前时间戳（秒）"""
        try:
            v = self._facade._get_mpv_property_double('audio-pts')
            return float(v) if v is not None else 0.0
        except Exception:
            return 0.0

    def get_available_seek_range(self) -> dict:
        empty = {'max_back': 0, 'max_forward': 0, 'cache_duration': 0,
                 'buffer_start': 0, 'buffer_end': 0, 'time_pos': 0}
        if self._facade._terminated or not self._facade.mpv_handle:
            return empty
        try:
            time_pos = self._facade._get_mpv_property_double('time-pos') or 0
            buffer_start = 0.0
            buffer_end = 0.0
            cache_duration = 0.0
            cache_state_str = self._facade._get_mpv_property_string('demuxer-cache-state')
            if cache_state_str:
                try:
                    import json
                    cache_state = json.loads(cache_state_str)
                    seekable_ranges = cache_state.get('seekable-ranges', [])
                    if seekable_ranges:
                        first = seekable_ranges[0]
                        buffer_start = first.get('start', 0)
                        buffer_end = first.get('end', 0)
                        cache_duration = buffer_end - buffer_start
                except Exception as _e:
                    logger.debug(f"unexpected error: {_e}")
            if cache_duration <= 0:
                cache_dur = self._facade._get_mpv_property_double('demuxer-cache-duration') or 0
                if cache_dur > 0:
                    cache_duration = cache_dur
                    buffer_start = max(0, time_pos - cache_dur)
                    buffer_end = time_pos
            max_back = int(cache_duration) if cache_duration > 0 else 0
            max_forward = min(60, max(0, int(cache_duration * 0.1)))
            return {
                'max_back': max_back,
                'max_forward': max_forward,
                'cache_duration': cache_duration,
                'buffer_start': buffer_start,
                'buffer_end': buffer_end,
                'time_pos': time_pos
            }
        except Exception as e:
            self._facade.logger.debug(f"获取可回退范围失败: {e}")
            return empty

    def get_avdiff(self) -> float:
        """获取音视频时间差（秒，float）
        - 正值表示音频落后于视频
        - 负值表示音频领先于视频
        - 接近 0 表示同步良好
        """
        try:
            v = self._facade._get_mpv_property_double('avdiff')
            return float(v) if v is not None else 0.0
        except Exception:
            return 0.0

    def get_buffer_state(self):
        try:
            if self._facade._terminated or not self._facade.mpv_handle:
                return None
            cache_state_str = self._facade._get_mpv_property_string('demuxer-cache-state')
            cache_duration = 0
            buffering = False
            if cache_state_str:
                try:
                    import json
                    cache_state = json.loads(cache_state_str)
                    seekable_ranges = cache_state.get('seekable-ranges', [])
                    if seekable_ranges:
                        first = seekable_ranges[0]
                        cache_duration = first.get('end', 0) - first.get('start', 0)
                    buffering = cache_state.get('eof', False) is False and cache_state.get('underrun', False)
                except Exception as _e:
                    logger.debug(f"unexpected error: {_e}")
            if cache_duration <= 0:
                dur = self._facade._get_mpv_property_double('demuxer-cache-duration') or 0
                if dur > 0:
                    cache_duration = dur
            paused_for_cache = self._facade._get_mpv_property_string('paused-for-cache')
            if paused_for_cache == 'yes':
                buffering = True
            # cache-buffering-state 是 0-100 的缓存填充百分比；只在 1~99 时
            # 视为未填满，0 表示当前没有缓存（例如本地文件）不能误判。
            cache_fill = self._facade._get_mpv_property_double('cache-buffering-state')
            if cache_fill is None:
                cache_fill = 100
            if 0 < cache_fill < 100:
                buffering = True
            # 流健康统计需要到达速率与码率；缓存时长拿不到时由上层按未知处理。
            return {
                'cache_duration': cache_duration,
                'cache_buffering_state': cache_fill,
                'buffering': buffering,
                'cache_speed': self._facade._get_mpv_property_double('cache-speed') or 0,
                'video_bitrate': self._facade._get_mpv_property_double('video-bitrate') or 0,
                'audio_bitrate': self._facade._get_mpv_property_double('audio-bitrate') or 0,
                'time_pos': self._facade._get_mpv_property_double('time-pos') or 0,
                'paused': self._facade.is_paused,
                'buffer_known': cache_duration > 0,
            }
        except Exception:
            return None

    def get_chapter_count(self) -> int:
        """获取章节总数"""
        try:
            v = self._facade._get_mpv_property_int('chapter-count')
            if v is None:
                v = self._facade._get_mpv_property_int('chapters')
            return int(v) if v is not None else 0
        except Exception:
            return 0

    def get_chapter_list(self):
        """获取视频内置章节列表
        返回 [{title, time}, ...]，time 为秒（float）
        失败或无章节返回 []
        """
        try:
            if self._facade._terminated or not self._facade.mpv_handle:
                return []
            raw = self._facade._get_mpv_property_string('chapter-list')
            if not raw:
                return []
            import json
            data = json.loads(raw)
            if not isinstance(data, list):
                return []
            result = []
            for i, ch in enumerate(data):
                if not isinstance(ch, dict):
                    continue
                result.append({
                    'id': ch.get('id', i),
                    'title': ch.get('title', '') or '',
                    'time': float(ch.get('time', 0.0) or 0.0),
                })
            return result
        except Exception as e:
            self._facade.logger.debug(f"获取章节列表失败: {e}")
            return []

    def get_current_chapter(self):
        """获取当前章节索引（int），无章节返回 -1"""
        try:
            v = self._facade._get_mpv_property_int('chapter')
            if v is not None:
                return v
            s = self._facade._get_mpv_property_string('chapter')
            if s and s not in ('no', ''):
                try:
                    return int(s)
                except ValueError:
                    return -1
            return -1
        except Exception:
            return -1

    def _mark_first_frame(self):
        """首个 VIDEO_RECONFIG 视为本次 loadfile 的首帧已出，记录耗时（仅诊断用）。"""
        if self._first_frame_ms or not self._load_started_at:
            return
        self._first_frame_ms = max(0, int((time.monotonic() - self._load_started_at) * 1000))

    def get_current_time(self):
        return self._read_position_ms()

    def _read_position_ms(self):
        try:
            time_seconds = self._facade._get_mpv_property_double('time-pos')
            if time_seconds is not None:
                return int(time_seconds * 1000)

            time_seconds = self._facade._get_mpv_property_double('playback-time')
            if time_seconds is not None:
                return int(time_seconds * 1000)

            percent = self._facade._get_mpv_property_double('percent-pos')
            if percent is not None:
                duration_seconds = self._facade._get_mpv_property_double('duration')
                if duration_seconds is not None:
                    time_seconds = duration_seconds * (percent / 100.0)
                    return int(time_seconds * 1000)

            return 0
        except Exception:
            return 0

    def get_current_track(self, track_type='audio'):
        try:
            if not self._facade.mpv_handle:
                return None
            # mpv 没有 "audio-track"/"sub-track" 属性（读取恒失败），轨道属性名是 aid/sid/vid
            prop = {'audio': 'aid', 'sub': 'sid', 'video': 'vid'}.get(track_type, track_type)
            result = self._facade._get_mpv_property_int(prop)
            if result is not None:
                return result
            str_val = self._facade._get_mpv_property_string(prop)
            if str_val and str_val not in ('no', ''):
                try:
                    return int(str_val)
                except ValueError:
                    return None
            return None
        except Exception:
            return None

    def get_http_proxy(self) -> str:
        try:
            return self._facade._playback_settings.get('http_proxy', '') or ''
        except Exception:
            return ''

    def get_http_referer(self) -> str:
        try:
            return self._facade._playback_settings.get('http_referer', '') or ''
        except Exception:
            return ''

    def get_live_media_info(self):
        if not self._facade.mpv_handle:
            return None
        try:
            def get_str(prop):
                return self._facade._get_mpv_property_string(prop)

            def get_int(prop):
                val = self._facade._get_mpv_property_int(prop)
                if val is not None:
                    return val
                s = get_str(prop)
                if s:
                    try:
                        return int(s)
                    except ValueError:
                        return 0
                return 0

            def get_double(prop):
                val = self._facade._get_mpv_property_double(prop)
                if val is not None:
                    return val
                s = get_str(prop)
                if s:
                    try:
                        return float(s)
                    except ValueError:
                        return 0.0
                return 0.0

            w = get_int('width')
            h = get_int('height')
            fps = get_double('container-fps')
            if fps == 0:
                fps = get_double('estimated-vf-fps')
            if fps == 0:
                fps = get_double('fps')

            hw = get_str('hwdec-current') or ''
            vcodec = get_str('video-codec') or ''
            acodec = get_str('audio-codec') or ''

            v_br = get_double('video-params/bitrate')
            demux_br = get_double('demuxer-bitrate')
            if v_br == 0 and demux_br > 0:
                v_br = demux_br
            a_br = get_double('audio-params/bitrate')
            if v_br == 0 and a_br == 0 and demux_br == 0:
                # 三条码率属性都取不到时用解复用缓存的输入速率估算。
                # 当前 libmpv 不支持按路径读 demuxer-cache-state 的子字段
                # （demuxer-cache-state/raw-input-rate 恒返回 property error），
                # 只能整体按字符串读出 JSON 再取 raw-input-rate；
                # 它的单位是字节/秒，换成比特/秒才和 video_bitrate 同口径。
                # 取不到或解析失败时保持 0，由上层决定不显示。
                import json as _json
                state_raw = get_str('demuxer-cache-state') or ''
                raw_input_rate = 0.0
                if state_raw:
                    try:
                        raw_input_rate = float(
                            (_json.loads(state_raw) or {}).get('raw-input-rate') or 0
                        )
                    except (ValueError, TypeError):
                        raw_input_rate = 0.0
                if raw_input_rate > 0:
                    v_br = raw_input_rate * 8

            container = get_str('file-format') or ''

            audio_channels = get_int('audio-params/channel-count')
            sample_rate = get_int('audio-params/samplerate')

            pix_fmt = get_str('video-params/pixelformat') or ''

            colormatrix = get_str('video-params/colormatrix') or ''
            color_primaries = get_str('video-params/primaries') or ''
            gamma = get_str('video-params/gamma') or ''
            colorlevels = get_str('video-params/colorlevels') or ''
            sig_peak = get_double('video-params/sig-peak')
            sig_avg = get_double('video-params/sig-avg')

            color_verdict = getattr(self._facade, '_last_color_verdict', None)
            if color_verdict is None:
                color_verdict = analyze_color_tags(
                    colormatrix, gamma, sig_peak, color_primaries)

            if (getattr(self._facade, '_last_info_debug', None)
                    != (w, h, vcodec, acodec)):
                self._facade._last_info_debug = (w, h, vcodec, acodec)
                self._facade.logger.debug(
                    f"媒体信息：width={w}, height={h}, vcodec='{vcodec}', "
                    f"acodec='{acodec}', fps={fps}, container='{container}'"
                )

            if not vcodec and not acodec and w == 0:
                demuxer = get_str('demuxer') or ''
                v_format = get_str('video-format') or ''
                a_format = get_str('audio-format') or ''
                self._facade.logger.info(
                    f"demuxer: {demuxer}, video-format: {v_format}, "
                    f"audio-format: {a_format} "
                    f"(demuxer probing in progress, info may update later)"
                )

                track_list_str = get_str('track-list') or ''
                if track_list_str and not getattr(self._facade, '_track_list_logged', False):
                    self._facade._track_list_logged = True
                    self._facade.logger.info(f"track-list: {track_list_str[:500]}")
                paused = get_str('pause') or ''
                core_idle = get_str('core-idle') or ''
                demuxer_cache = get_str('demuxer-cache-state') or ''
                self._facade.logger.debug(f"pause={paused}, core-idle={core_idle}, cache-state={demuxer_cache[:200]}")

            info = {
                'width': w,
                'height': h,
                'fps': fps,
                'hwdec': hw,
                'video_codec': vcodec,
                'audio_codec': acodec,
                'container': container,
                'audio_channels': audio_channels,
                'sample_rate': sample_rate,
                'pixel_format': pix_fmt,
                'video_bitrate': v_br,
                'audio_bitrate': a_br,
                'demuxer_bitrate': demux_br,
                'colormatrix': colormatrix,
                'color_primaries': color_primaries,
                'gamma': gamma,
                'colorlevels': colorlevels,
                'sig_peak': sig_peak,
                'sig_avg': sig_avg,
                'hdr_type': color_verdict.display_type,
                'color_suspicious': color_verdict.suspicious,
                'color_inferred': getattr(color_verdict, 'inferred', False),
                'color_iptv_hlg': color_verdict.hdr_type == 'IPTV_HLG',
                'color_note': color_verdict.reason_text,
                'color_note_key': color_verdict.reason_key,
                'color_source': color_verdict.source,
                'demuxer': get_str('demuxer') or '',
                'protocol': get_str('protocol') or '',
                'video_format': get_str('video-format') or '',
                'audio_format': get_str('audio-format') or '',
                'aspect_ratio': get_str('video-params/aspect') or '',
                'dwidth': get_int('dwidth'),
                'dheight': get_int('dheight'),
                'video_fps': get_double('estimated-vf-fps') or 0,
                'audio_bitrate_demux': get_double('audio-params/bitrate') or 0,
                'cache_speed': get_double('cache-speed') or 0,
                'cache_used': get_double('demuxer-cache-state/demo-range/avg') or 0,
                'buffering': get_int('cache-buffering-state') or 0,
                'video_depth': get_int('video-params/bits-per-component') or 0,
                'interlaced': get_str('video-params/interlaced') or '',
                'audio_depth': get_int('audio-params/bits-per-sample') or 0,
                'frame_drop_count': get_int('frame-drop-count') or 0,
                'decoder_frame_drop_count': get_int('decoder-frame-drop-count') or 0,
                'mistimed_frame_count': get_int('mistimed-frame-count') or 0,
                # 首帧耗时（毫秒）：本次 loadfile 到首次出画，排障时区分「源慢」与「渲染慢」
                'first_frame_ms': self._first_frame_ms or 0,
                'vo_delay': get_double('vo-delayed-frame-count') or 0,
                'cache_size': get_double('demuxer-cache-state/total-bytes') or 0,
                'cache_range_end': get_double('demuxer-cache-state/seeking-ranges/0/end') or 0,
                'video_rotate': get_int('video-params/rotate') or 0,
                'audio_layout': get_str('audio-params/channel-layout') or '',
                'egl_type': get_str('current-vo') or '',
                'current_gpu_api': get_str('current-gpu-api') or '',
                'gpu_context': get_str('gpu-context') or '',
            }
            return info
        except Exception as e:
            self._facade.logger.error(f"获取媒体信息失败：{str(e)}")
            return None

    def get_mute(self):
        try:
            val = self._facade._get_mpv_property_string('mute')
            return val == 'yes'
        except Exception:
            return False

    def get_position(self):
        try:
            percent_pos = self._facade._get_mpv_property_double('percent-pos')
            if percent_pos is not None:
                return percent_pos / 100.0
            return 0
        except Exception:
            return 0

    def get_speed(self):
        return self._facade._current_speed

    def get_thumbnail_path(self, url):
        if not url:
            return None
        import hashlib
        from utils.app_paths import get_cache_dir
        cache_dir = os.path.join(get_cache_dir(), 'thumbnails')
        filepath = os.path.join(cache_dir, f"{hashlib.md5(url.encode('utf-8')).hexdigest()}.png")
        if os.path.exists(filepath):
            return filepath
        return None

    def get_timeshift_range(self):
        try:
            if not self._facade.mpv_handle:
                return (0, 0)
            current = self._facade._get_mpv_property_double('time-pos') or 0
            return (max(0, current - 900), current)
        except Exception:
            return (0, 0)

    def get_total_time(self):
        try:
            duration_seconds = self._facade._get_mpv_property_double('duration')
            if duration_seconds is not None:
                return int(duration_seconds * 1000)

            duration_seconds = self._facade._get_mpv_property_double('length')
            if duration_seconds is not None:
                return int(duration_seconds * 1000)

            return 0
        except Exception:
            return 0

    def get_track_list(self, track_type='audio'):
        try:
            if self._facade._terminated or not self._facade.mpv_handle:
                return []
            track_list_str = self._facade._get_mpv_property_string('track-list')
            if not track_list_str:
                return []
            import json
            tracks = json.loads(track_list_str)
            result = []
            for t in tracks:
                if t.get('type') == track_type:
                    result.append({
                        'id': t.get('id', 0),
                        'lang': t.get('lang', ''),
                        'title': t.get('title', ''),
                        'default': t.get('default', False),
                        'codec': t.get('codec', ''),
                    })
            return result
        except Exception:
            return []

    def get_video_pts(self) -> float:
        """获取视频当前时间戳（秒）"""
        try:
            v = self._facade._get_mpv_property_double('video-pts')
            return float(v) if v is not None else 0.0
        except Exception:
            return 0.0

    def get_video_resolution(self):
        try:
            width = self._facade._get_mpv_property_int('width')
            height = self._facade._get_mpv_property_int('height')
            if width and height and width > 0 and height > 0:
                return f"{width}x{height}"
            return None
        except Exception:
            return None

    def get_volume(self):
        try:
            volume_value = self._facade._get_mpv_property_double('volume')
            if volume_value is not None:
                self._facade._last_volume = int(volume_value)
            return self._facade._last_volume
        except Exception:
            return self._facade._last_volume

    def is_eof_reached(self):
        try:
            eof = self._facade._get_mpv_property_string('eof-reached')
            return eof and eof.lower() == 'yes'
        except Exception:
            return False

    def pause(self):
        try:
            if self._facade.mpv_handle and not self._facade._terminated:
                with self._facade._lock:
                    if not self._facade.mpv_handle or self._facade._terminated:
                        return
                    result = _mpv_send_command(self._facade.mpv_handle, ['cycle', 'pause'])
                if result < 0:
                    self._facade.logger.error(f"切换暂停状态失败: {result}")
                    self._facade.is_paused = not self._facade.is_paused
                    self._facade.is_playing = not self._facade.is_paused
                    self._facade._safe_emit(self._facade.play_state_changed, self._facade.is_playing)
                else:
                    try:
                        actual_paused = self._facade._get_mpv_property_int('pause')
                        self._facade.is_paused = bool(actual_paused)
                    except Exception:
                        self._facade.is_paused = not self._facade.is_paused
                    self._facade.is_playing = not self._facade.is_paused

                    if self._facade.is_paused:
                        self._facade.logger.info("播放已暂停（继续缓冲中）")
                    else:
                        self._facade.logger.info("恢复播放")

                    self._facade._safe_emit(self._facade.play_state_changed, self._facade.is_playing)
        except Exception as e:
            self._facade.logger.error(f"暂停播放失败: {str(e)}")

    # ==================== 换台预取 ====================
    #
    # mpv 的 prefetch-playlist=yes 只对“播放列表里的下一条”生效，它本身不会预读
    # 任何东西：必须真的把邻居条目 append 进播放列表，否则这个开关等于没开。
    # 这里只维护一个预取槽（同一时刻最多一条），换台命中时走 playlist-next
    # 省掉一次拉流握手，未命中或校验失败立刻回退 loadfile。

    def _playlist_filenames(self) -> dict:
        """读取播放列表：{索引: 条目路径}。读取失败返回空字典。"""
        if not self._facade.mpv_handle or self._facade._terminated:
            return {}
        node = _mpv_get_property_node(self._facade.mpv_handle, 'playlist')
        if not isinstance(node, dict):
            return {}
        result = {}
        for key, entry in node.items():
            if not isinstance(entry, dict):
                continue
            try:
                index = int(key)
            except (TypeError, ValueError):
                continue
            result[index] = entry.get('filename') or ''
        return result

    def prefetch_next(self, url, label=''):
        """把下一个频道 append 进播放列表做预读（不打断当前播放）。

        返回 True 表示预取条目已就位。
        """
        facade = self._facade
        if not url or facade._terminated or not facade.mpv_handle:
            return False
        mpv_url = facade._normalize_url(url)
        if not is_network_stream_url(mpv_url.lower()):
            return False
        if mpv_url == (facade.current_url or ''):
            return False
        slot = self._prefetch_slot
        if slot and slot.get('mpv_url') == mpv_url:
            return True
        # 换目标：先摘掉旧条目，播放列表里始终只有一条预取
        self.clear_prefetch('replace')
        with facade._lock:
            if not facade.mpv_handle or facade._terminated:
                return False
            ret = _mpv_send_command(facade.mpv_handle, ['loadfile', mpv_url, 'append'])
        if ret < 0:
            facade.logger.warning(f"换台预取追加失败: ret={ret} url={mpv_url[:80]}")
            return False
        self._prefetch_slot = {
            'url': url,
            'mpv_url': mpv_url,
            'label': label or url,
            'armed_at': time.monotonic(),
        }
        # 播放列表里有下一条时，keep-open=yes 会让当前流 EOF 后自动前进到预取条目
        # （实测 mpv 0.41：8 秒片源播完直接跳到了下一条）。预取期间切成 always，
        # 让 EOF 只产生 eof-reached，交给上层走原有的断流重连，不擅自换台。
        self._facade._set_mpv_string('keep-open', 'always')
        facade.logger.info(f"换台预取: 已追加下一条 {label or ''} {mpv_url[:80]}")
        return True

    def clear_prefetch(self, reason=''):
        """清空预取条目，释放它为预读占用的那条连接。"""
        slot = self._prefetch_slot
        if not slot:
            return
        self._prefetch_slot = None
        self._restore_keep_open()
        index = self._prefetch_entry_index_for(slot)
        if index is None:
            return
        facade = self._facade
        if not facade.mpv_handle or facade._terminated:
            return
        with facade._lock:
            if not facade.mpv_handle or facade._terminated:
                return
            _mpv_send_command(facade.mpv_handle, ['playlist-remove', str(index)])
        facade.logger.debug(
            f"换台预取已清空({reason or 'unknown'}): {slot.get('label', '')}")

    def _restore_keep_open(self):
        """预取收尾：keep-open 回到普通值，恢复正常的结束语义。"""
        self._facade._set_mpv_string('keep-open', 'yes')

    def _prefetch_entry_index_for(self, slot):
        """按槽内容查播放列表索引（清空/校验时定位条目）。"""
        target = (slot or {}).get('mpv_url')
        if not target:
            return None
        pos = self._facade._get_mpv_property_int('playlist-pos')
        for index, filename in self._playlist_filenames().items():
            if index == pos:
                continue
            if filename == target:
                return index
        return None

    def match_prefetch(self, url):
        """换台目标正好落在预取槽时返回槽信息（不清槽，由 _play_prefetched 收尾）。"""
        slot = self._prefetch_slot
        if not slot:
            return None
        if slot.get('mpv_url') != self._facade._normalize_url(url):
            return None
        return slot

    def _play_prefetched(self, slot, mpv_url) -> bool:
        """用 playlist-next 切到预取条目，并校验真的切过去了。

        校验两条：目标条目必须正好是当前项的下一条，且命令执行后 playlist-pos
        前进、path 等于目标 URL。任何一条不成立都返回 False，由调用方回退 loadfile。
        """
        facade = self._facade
        pos = facade._get_mpv_property_int('playlist-pos')
        index = self._prefetch_entry_index_for(slot)
        if pos is None or index is None or index != pos + 1:
            facade.logger.info(
                f"换台预取未命中（列表已变化 pos={pos} index={index}），回退 loadfile")
            return False
        with facade._lock:
            if not facade.mpv_handle or facade._terminated:
                return False
            ret = _mpv_send_command(facade.mpv_handle, ['playlist-next'])
        if ret < 0:
            facade.logger.info(f"换台预取未命中（playlist-next 失败 ret={ret}），回退 loadfile")
            return False
        new_pos = facade._get_mpv_property_int('playlist-pos')
        # 校验用 playlist 口径：playlist-next 是同步的（pos 前进），而 path 要等
        # 新条目真正开始解码才更新，拿 path 当同步判据会把每次命中都误判成回退。
        files = self._playlist_filenames()
        if new_pos is None or new_pos <= pos or files.get(new_pos) != mpv_url:
            facade.logger.info(
                f"换台预取未命中（playlist-next 未生效 pos={pos}->{new_pos} "
                f"entry={(files.get(new_pos) or '')[:60]}），回退 loadfile")
            return False
        facade.logger.info(
            f"换台预取命中: playlist-next -> {slot.get('label', '')} "
            f"pos={pos}->{new_pos} {mpv_url[:80]}")
        # 预取条目已成为当前项，扔掉它前面的旧条目，列表保持只含当前项
        self._prefetch_slot = None
        self._restore_keep_open()
        with facade._lock:
            if facade.mpv_handle and not facade._terminated:
                _mpv_send_command(facade.mpv_handle, ['playlist-clear'])
        return True

    def play(self, url, channel_name=None, program_duration=0, **kwargs):
        self._load_started_at = time.monotonic()
        self._first_frame_ms = 0
        try:
            if not self._facade._ensure_mpv_initialized():
                self._facade.logger.error("mpv播放器初始化失败，无法播放")
                self._facade._safe_emit(self._facade.play_error, "mpv播放器初始化失败")
                return False

            # 先保存旧频道的播放位置，再更新 current_url
            # 根因修复：之前 current_url = url 在前，导致 old_url 读取的是新 URL，
            # 旧频道的播放位置被错误地保存到新频道的 URL 下
            _prev_url = self._facade.current_url
            self._facade.current_url = url
            self._facade._user_stopped = False
            self._facade._switching_channel = True
            self._facade._eof_notified_url = None
            # 换台后 HLG 推断需要按新片源重新判定，先清掉上一条滤镜的状态标记
            self._facade._hlg_infer_active = False
            # 新一次加载：坏包等待状态与限频计数都归零，并开始起播豁免计时
            # （换台从 GOP 中间加入时的解码噪声不能当坏包）
            try:
                self._facade.mark_stream_start()
            except Exception as _e:
                self._facade.logger.debug(f"重置坏包等待状态失败: {_e}")
            # 用户主动换台/重试才清除重连预算；重连自身发起的 play 必须保留计数，
            # 否则耗尽后会被重置成 0 再次进入无限循环
            if not self._facade._reconnect_in_progress:
                self._facade.reconnect_budget.reset()
                self._facade._reconnect_count = 0
                self._facade._reconnect_exhausted = False
                self._facade.stream_health.reset()
            self._facade.is_connecting = True
            self._facade.is_playing = False

            if not self._facade.mpv_handle:
                self._facade.logger.error("mpv播放器未初始化")
                self._facade._safe_emit(self._facade.play_error, "mpv播放器未初始化")
                return False

            if self._facade._terminated:
                return False

            # 换台预取：目标正好是预取槽里的下一条时优先 playlist-next，
            # 省掉一次拉流握手；任何校验不通过都立刻回退 loadfile。
            # 回看/时移（is_vod）不参与，避免和 URL 重建的冷却逻辑打架。
            is_vod = ('starttime=' in url.lower() or 'endtime=' in url.lower()
                      or 'playseek' in url.lower())
            mpv_url = self._facade._normalize_url(url)
            prefetch_slot = None if is_vod else self.match_prefetch(url)
            used_prefetch = bool(prefetch_slot) and self._play_prefetched(prefetch_slot, mpv_url)
            if not used_prefetch:
                self.clear_prefetch('switch')

            # 切换频道前显式停止当前播放，让 mpv 释放 hwdec/D3D11 解码器资源
            # 避免 keep-open=yes + idle=yes 导致旧解码器未释放，新文件 hwdec 初始化失败（黑屏）
            if (not used_prefetch
                    and (self._facade.is_playing or self._facade.is_paused)
                    and not self._facade._user_stopped):
                # 保存本地视频播放位置（stop 触发的 END_FILE reason=STOP 不会保存位置）
                old_url = _prev_url or ''
                if old_url and not self._facade._is_network_url(old_url):
                    try:
                        pos_sec = self._facade._get_mpv_property_double('time-pos') or 0.0
                        dur_sec = self._facade._get_mpv_property_double('duration') or 0.0
                        if old_url and pos_sec > 0:
                            self._facade._safe_emit(
                                self._facade.local_file_position_to_save,
                                old_url, float(pos_sec), float(dur_sec)
                            )
                            self._facade.logger.debug(
                                f"切换前保存本地视频断点: {old_url[:60]} "
                                f"pos={pos_sec:.1f}s"
                            )
                    except Exception as e:
                        self._facade.logger.debug(f"切换前保存播放位置失败: {e}")
                try:
                    with self._facade._lock:
                        if self._facade.mpv_handle and not self._facade._terminated:
                            _mpv_send_command(self._facade.mpv_handle, ['stop'])
                except Exception as e:
                    self._facade.logger.debug(f"切换前停止旧播放失败: {e}")
                # 重置内部状态，但不发 play_state_changed 信号避免 UI 闪烁
                self._facade.is_playing = False
                self._facade.is_paused = False
                self._facade.media_info = {}
                # 清理可能残留的视频滤镜（flip/crop/360），避免新文件加载时冲突
                try:
                    self._facade.clear_all_video_filters()
                except Exception as _e:
                    self._facade.logger.debug(f"清理视频滤镜失败: {_e}")

            # event_timer 保存在 facade 上；此前用 hasattr(self, 'event_timer')
            # 判断恒为 False，stop() 之后无法重新启动事件轮询（收不到 FILE_LOADED）
            if getattr(self._facade, 'event_timer', None) and not self._facade.event_timer.isActive():
                self._facade.event_timer.start(100)

            if hasattr(self._facade, '_media_info_timer') and self._facade._media_info_timer:
                self._facade._media_info_timer.stop()

            self._facade._media_info_scheduled = False
            self._facade._track_list_logged = False

            self._facade._setup_protocol_options(url, program_duration)

            if self._facade.audio_visual:
                self._facade.audio_visual.prepare_before_loadfile(url)

            # prefetch-playlist 只对播放列表里的下一条生效；直播才允许预读
            if is_vod:
                self._facade._set_mpv_string('prefetch-playlist', 'no')
            else:
                self._facade._set_mpv_string('prefetch-playlist', 'yes')

            if used_prefetch:
                # playlist-next 已经切到目标条目，不能再 loadfile（会重开一次拉流）
                result = 0
            else:
                with self._facade._lock:
                    if not self._facade.mpv_handle or self._facade._terminated:
                        return False
                    result = _mpv_send_command(self._facade.mpv_handle, ['loadfile', mpv_url])

            if result < 0:
                error_msg = f"播放失败: {result}"
                self._facade.logger.error(error_msg)
                self._facade._safe_emit(self._facade.play_error, error_msg)
                return False

            self._facade._set_mpv_string('pause', 'no')

            if self._facade._current_speed != 1.0:
                self._facade._set_mpv_string('speed', str(self._facade._current_speed))

            self._facade.is_paused = False

            # loadfile 只代表"已发出请求"，真正出流由 FILE_LOADED 事件驱动；
            # 这里必须显示"正在连接"，不能提前显示"正在播放"（假播放）。
            self._facade._safe_emit(self._facade.source_connecting, url)

            self._facade._schedule_media_info_start()

            self._facade.logger.debug(f"开始播放: {url}")
            return True
        except Exception as e:
            error_msg = f"播放失败: {str(e)}"
            self._facade.logger.error(error_msg)
            self._facade._safe_emit(self._facade.play_error, error_msg)
            return False

    def reinit_for_hdr_change(self, new_hdr_mode):
        try:
            from utils.hdr_detect import clear_hdr_cache
            clear_hdr_cache()
        except Exception as _e:
            logger.debug(f"unexpected error: {_e}")
        saved_url = self._facade.current_url
        saved_position = 0.0
        was_paused = bool(self._facade.is_paused)
        if self._facade.mpv_handle:
            try:
                saved_position = self._facade._get_mpv_property_double('time-pos') or 0.0
            except Exception as _e:
                logger.debug(f"unexpected error: {_e}")
        self._facade.stop()
        for timer_attr in ['_media_info_timer', '_live_info_timer', 'event_timer']:
            timer = getattr(self._facade, timer_attr, None)
            if timer:
                try:
                    timer.stop()
                except Exception as _e:
                    logger.debug(f"unexpected error: {_e}")
        # 在销毁旧 mpv_handle 前释放 macOS render context，避免 GL 资源泄漏
        if is_macos() and hasattr(self._facade.video_widget, 'cleanup'):
            try:
                self._facade.video_widget.cleanup()
            except Exception as e:
                self._facade.logger.debug(f"HDR切换时清理render context失败: {e}")
        with self._facade._lock:
            handle = self._facade.mpv_handle
            self._facade.mpv_handle = None
        if handle:
            try:
                _mpv_send_command(handle, ['quit'])
            except Exception as _e:
                logger.debug(f"unexpected error: {_e}")
            with self._facade._lock:
                terminate_destroy_mpv(handle)
        self._facade._mpv_initialized = False
        self._facade._terminated = False
        from services.mpv_hdr import normalize_hdr_mode
        self._facade._playback_settings['hdr_output_mode'] = normalize_hdr_mode(new_hdr_mode)
        if not self._facade._ensure_mpv_initialized():
            self._facade.logger.error("HDR模式切换后重新初始化mpv失败")
            return
        # 只要存在原 URL 就重播：暂停态下 is_playing=False，原先会被跳过，
        # 旧流已停、新实例不加载任何内容，却仍被当作直播，且没有自动恢复路径。
        if saved_url:
            from PySide6.QtCore import QTimer
            # HDR 重建会销毁旧 mpv 实例，FCC 会话可能已被代理释放；
            # 重播前强制重发 JOIN，避免留下“已退出但不通知”的空档。
            fcc_notifier = getattr(self._facade, '_fcc_notifier', None)
            if fcc_notifier is not None:
                try:
                    fcc_notifier.on_channel_change(saved_url, force=True)
                except Exception as e:
                    self._facade.logger.debug(f"HDR切换后重发FCC通知失败: {e}")
            self._facade.play(saved_url)
            pos = saved_position
            seek_retries = [0]

            def _restore_after_reload():
                if self._facade._terminated or not self._facade.mpv_handle:
                    return
                if not self._facade.is_playing:
                    return
                # 等待 file-loaded 事件后再 seek，确保播放器就绪
                file_loaded = False
                try:
                    file_loaded = self._facade._get_mpv_property_double('time-pos') is not None
                except Exception as _e:
                    logger.debug(f"unexpected error: {_e}")
                if not file_loaded:
                    if seek_retries[0] < 5:
                        seek_retries[0] += 1
                        QTimer.singleShot(500, _restore_after_reload)
                    else:
                        self._facade.logger.warning(f"HDR切换后恢复播放位置失败（重试 {seek_retries[0]} 次后放弃）")
                    return
                if pos > 0:
                    self._facade.send_command(['seek', str(pos), 'absolute'])
                # 按切换前的暂停状态恢复
                if was_paused:
                    self._facade._set_mpv_string('pause', 'yes')
                    self._facade.is_paused = True
                    self._facade.is_playing = False
                    self._facade._safe_emit(self._facade.play_state_changed, False)
            QTimer.singleShot(1500, _restore_after_reload)
        self._facade.logger.info(f"HDR模式已切换为: {new_hdr_mode}")

    def seek(self, position):
        try:
            if self._facade.mpv_handle and not self._facade._terminated:
                duration_seconds = self._facade._get_mpv_property_double('duration')
                if duration_seconds:
                    target_position = duration_seconds * position
                    result = self._facade.send_command(['seek', f'{target_position}', 'absolute'])
                    if result < 0:
                        seek_percent = position * 100.0
                        self._facade.send_command(['seek', f'{seek_percent}', 'absolute-percent'])
                else:
                    seek_percent = position * 100.0
                    self._facade.send_command(['seek', f'{seek_percent}', 'absolute-percent'])
        except Exception as e:
            self._facade.logger.error(f"设置播放位置失败: {str(e)}")

    def seek_absolute(self, target_seconds):
        try:
            if self._facade.mpv_handle and not self._facade._terminated and target_seconds >= 0:
                result = self._facade.send_command(['seek', f'{target_seconds:.3f}', 'absolute'])
                if result < 0:
                    self._facade.logger.warning(f"绝对seek到{target_seconds:.1f}秒失败，错误码: {result}")
                else:
                    self._facade.logger.info(f"绝对seek成功: {target_seconds:.1f}秒")
                return result
        except Exception as e:
            self._facade.logger.error(f"绝对seek失败: {str(e)}")
        return -1

    def seek_relative_seconds(self, seconds):
        try:
            if self._facade.mpv_handle and not self._facade._terminated and seconds != 0:
                result = self._facade.send_command(['seek', f'{seconds:.1f}', 'relative'])
                if result < 0:
                    self._facade.logger.warning(f"相对seek {seconds}秒失败，错误码: {result}")
                else:
                    self._facade.logger.debug(f"相对seek: {seconds}秒")
        except Exception as e:
            self._facade.logger.error(f"相对seek失败: {str(e)}")

    def send_command(self, cmd_args):
        if self._facade._terminated:
            return -1
        with self._facade._lock:
            if not self._facade.mpv_handle:
                return -1
            return _mpv_send_command(self._facade.mpv_handle, cmd_args)

    def set_aspect_ratio(self, ratio):
        try:
            if not self._facade.mpv_handle:
                return
            # mpv 新版废弃 video-aspect-override=-1，需用 'no' + video-aspect-mode=container 替代
            ratio_lower = ratio.lower() if ratio else 'default'
            if ratio_lower == '16:9':
                self._facade._set_mpv_string('video-aspect-override', '16:9')
                self._facade._set_mpv_string('video-aspect-mode', 'container')
                self._facade._set_mpv_string('keepaspect', 'yes')
                self._facade._set_mpv_string('panscan', '0.0')
            elif ratio_lower == '4:3':
                self._facade._set_mpv_string('video-aspect-override', '4:3')
                self._facade._set_mpv_string('video-aspect-mode', 'container')
                self._facade._set_mpv_string('keepaspect', 'yes')
                self._facade._set_mpv_string('panscan', '0.0')
            elif ratio_lower == 'stretch':
                self._facade._set_mpv_string('video-aspect-override', 'no')
                self._facade._set_mpv_string('video-aspect-mode', 'container')
                self._facade._set_mpv_string('keepaspect', 'no')
                self._facade._set_mpv_string('panscan', '0.0')
            elif ratio_lower == 'fill':
                self._facade._set_mpv_string('video-aspect-override', 'no')
                self._facade._set_mpv_string('video-aspect-mode', 'container')
                self._facade._set_mpv_string('keepaspect', 'yes')
                self._facade._set_mpv_string('panscan', '1.0')
            elif ratio_lower == 'crop':
                self._facade._set_mpv_string('video-aspect-override', 'no')
                self._facade._set_mpv_string('video-aspect-mode', 'container')
                self._facade._set_mpv_string('keepaspect', 'yes')
                self._facade._set_mpv_string('panscan', '1.0')
            else:
                self._facade._set_mpv_string('video-aspect-override', 'no')
                self._facade._set_mpv_string('video-aspect-mode', 'container')
                self._facade._set_mpv_string('keepaspect', 'yes')
                self._facade._set_mpv_string('panscan', '0.0')
            # 缓存当前比例，供 get_aspect_ratio 读出
            # 用于 PlaybackSettingsController 在切换频道前持久化播放设置
            self._facade._current_aspect_ratio = ratio_lower
            self._facade.logger.debug(f"设置画面比例: {ratio}")
        except Exception as e:
            self._facade.logger.error(f"设置画面比例失败: {str(e)}")

    def set_chapter(self, idx: int) -> bool:
        """切换到指定章节（索引从 0 开始）"""
        try:
            if not self._facade.mpv_handle or self._facade._terminated:
                return False
            current = self._facade.get_current_chapter()
            if current is not None and current == idx:
                return True
            with self._facade._lock:
                if not self._facade.mpv_handle or self._facade._terminated:
                    return False
                result = _mpv_set_property_int64(self._facade.mpv_handle, 'chapter', int(idx))
            if result < 0:
                result2 = self._facade._set_mpv_string('chapter', str(idx))
                if result2 < 0:
                    result3 = self._facade.send_command(['set', 'chapter', str(idx)])
                    if result3 == 0:
                        return True
                    self._facade.logger.debug(f"切换章节失败: chapter={idx}, int64={result}, str={result2}, cmd={result3}")
                    return False
            return True
        except Exception as e:
            self._facade.logger.error(f"切换章节失败: {e}")
            return False

    def set_http_headers(self, headers: str) -> bool:
        """设置自定义 HTTP 头（运行时下发，对下次 loadfile 起作用）"""
        try:
            self._facade._playback_settings['http_headers'] = headers or ''
            header_val = build_mpv_http_header_fields(headers)
            return self._facade._set_mpv_string('http-header-fields', header_val) >= 0
        except Exception as e:
            self._facade.logger.debug(f"设置 HTTP Headers 失败: {e}")
            return False

    def set_http_proxy(self, proxy: str) -> bool:
        """设置 HTTP/HTTPS 代理（运行时生效，对下次 loadfile 起作用）
        支持格式：
          http://host:port
          https://host:port
        注意：libmpv/ffmpeg 不支持 socks5://、socks5h://，实测会被忽略并直连。
        """
        try:
            self._facade._playback_settings['http_proxy'] = proxy or ''
            return self._facade._set_mpv_string('http-proxy', proxy or '') >= 0
        except Exception as e:
            self._facade.logger.debug(f"设置 HTTP 代理失败: {e}")
            return False

    def set_http_referer(self, referer: str) -> bool:
        """设置 HTTP Referer（运行时生效，对下次 loadfile 起作用）"""
        try:
            self._facade._playback_settings['http_referer'] = referer or ''
            return self._facade._set_mpv_string('referrer', referer or '') >= 0
        except Exception as e:
            self._facade.logger.debug(f"设置 Referer 失败: {e}")
            return False

    def set_mute(self, muted):
        try:
            if self._facade.mpv_handle and not self._facade._terminated:
                self._facade._set_mpv_string('mute', 'yes' if muted else 'no')
        except Exception as e:
            self._facade.logger.error(f"设置静音失败: {str(e)}")

    def set_property_string(self, name, value):
        self._facade._set_mpv_string(name, value)

    def set_speed(self, speed):
        try:
            self._facade._current_speed = speed
            if self._facade.mpv_handle:
                self._facade._set_mpv_string('speed', str(speed))
                self._facade.logger.debug(f"设置播放速度: {speed}x")
        except Exception as e:
            self._facade.logger.error(f"设置播放速度失败: {str(e)}")

    def set_track(self, track_type, track_id):
        try:
            if not self._facade.mpv_handle or self._facade._terminated:
                return False
            # mpv 轨道属性名是 aid/sid/vid，"audio-track"/"sub-track" 并不存在
            prop = {'audio': 'aid', 'sub': 'sid', 'video': 'vid'}.get(track_type, track_type)
            cmd_prop = prop
            track_str = str(track_id)
            current = self._facade.get_current_track(track_type)
            if current is not None and str(current) == track_str:
                return True
            # 'no'/'auto' 等非数字取值只能走字符串属性，直接 int() 会抛异常被吞掉
            if not track_str.lstrip('-').isdigit():
                with self._facade._lock:
                    if not self._facade.mpv_handle or self._facade._terminated:
                        return False
                    result = self._facade._set_mpv_string(prop, track_str)
                if result < 0:
                    result = self._facade.send_command(['set', cmd_prop, track_str])
                if result < 0:
                    self._facade.logger.error(f"切换轨道失败: {prop}={track_str}, 错误码={result}")
                    return False
                return True
            with self._facade._lock:
                if not self._facade.mpv_handle or self._facade._terminated:
                    return False
                result = _mpv_set_property_int64(self._facade.mpv_handle, prop, int(track_id))
            if result < 0:
                result2 = self._facade._set_mpv_string(prop, str(track_id))
                if result2 < 0:
                    cmd_prop = 'aid' if track_type == 'audio' else ('sid' if track_type == 'sub' else prop)
                    result3 = self._facade.send_command(['set', cmd_prop, str(track_id)])
                    if result3 == 0:
                        return True
                    self._facade.logger.error(
                        f"切换轨道失败: {prop}={track_id}, "
                        f"int64错误码={result}, string错误码={result2}, "
                        f"command错误码={result3}"
                    )
                    return False
            return True
        except Exception as e:
            self._facade.logger.error(f"切换轨道失败: {e}")
            return False

    def set_volume(self, volume):
        try:
            self._facade._last_volume = volume
            if self._facade.mpv_handle and not self._facade._terminated:
                self._facade._set_mpv_string('volume', f"{volume}")
        except Exception as e:
            self._facade.logger.error(f"设置音量失败: {str(e)}")

    def show_osd(self, text: str, duration: int = 3000):
        self._facade.send_command(['show-text', text, str(duration)])

    def stop(self):
        try:
            self._facade._user_stopped = True
            was_playing = self._facade.is_playing or self._facade.current_url

            # 先清掉预取条目：它是额外占着的一条连接，停止后必须释放
            self.clear_prefetch('stop')

            with self._facade._lock:
                if self._facade.mpv_handle and not self._facade._terminated:
                    _mpv_send_command(self._facade.mpv_handle, ['stop'])

            if hasattr(self._facade, '_media_info_timer') and self._facade._media_info_timer:
                self._facade._media_info_timer.stop()
            if hasattr(self._facade, '_live_info_timer') and self._facade._live_info_timer:
                self._facade._live_info_timer.stop()

            self._facade.is_playing = False
            self._facade.is_paused = False
            self._facade._safe_emit(self._facade.play_state_changed, False)
            self._facade.current_url = None
            self._facade.media_info = {}

            if getattr(self._facade, 'event_timer', None):
                self._facade.event_timer.stop()

            if was_playing:
                self._facade.logger.info("停止播放")
            if self._facade.audio_visual:
                self._facade.audio_visual.clear_visual()
        except Exception as e:
            self._facade.logger.error(f"停止播放失败: {str(e)}")

    def terminate(self):
        # 防止重入：终止标记在 facade 上，之前读 self 上的同名属性恒为 False，
        # 重复调用会反复执行销毁流程
        if getattr(self._facade, '_terminated', False):
            self._facade.logger.debug("terminate() 已在执行中，跳过重复调用")
            return
        try:
            self._facade._terminated = True
            self._facade.logger.info("正在终止MPV播放器...")

            if is_macos() and hasattr(self._facade.video_widget, 'cleanup'):
                try:
                    self._facade.video_widget.cleanup()
                except Exception as _e:
                    logger.debug(f"unexpected error: {_e}")

            # 定时器都挂在 facade 上，之前 getattr(self, ...) 拿到的是 None，
            # 终止时其实一个定时器都没停
            for timer_attr in ['_media_info_timer', '_live_info_timer', 'event_timer']:
                timer = getattr(self._facade, timer_attr, None)
                if timer:
                    try:
                        timer.stop()
                    except Exception as _e:
                        logger.debug(f"unexpected error: {_e}")

            with self._facade._lock:
                handle = self._facade.mpv_handle
                self._facade.mpv_handle = None

            if handle:
                try:
                    _mpv_send_command(handle, ['quit'])
                except Exception as e:
                    self._facade.logger.debug(f"发送quit命令失败（可能已关闭）: {e}")

                # 只让 Qt 处理一轮待处理事件（投递挂起的跨线程信号），
                # 不再用 150ms 的 processEvents 空转等待——mpv_handle 在进入
                # 这里之前已置 None，原循环条件第一次判断就为真，空转没有意义
                try:
                    from PySide6.QtWidgets import QApplication
                    from PySide6.QtCore import QEventLoop
                    QApplication.processEvents(
                        QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
                    )
                except Exception as _e:
                    logger.debug(f"终止前处理挂起事件失败: {_e}")

                # 销毁必须回到 _lock 内：缩略图/诊断线程的“校验句柄→调用 mpv API”
                # 都在同一把锁里完成，锁内销毁才能保证不会有调用落在已释放的实例上。
                # processEvents 不能放在锁内（会重入 Qt 事件循环），所以只包住销毁本身。
                with self._facade._lock:
                    try:
                        terminate_destroy_mpv(handle)
                    except Exception as e:
                        self._facade.logger.debug(f"销毁mpv handle失败: {e}")

            self._facade.is_playing = False
            self._facade.is_paused = False
            self._facade.current_url = None
            self._facade.media_info = {}

            # 关闭 FCC 持久化 UDP socket
            try:
                from services.fcc_service import _close_udp_socket
                _close_udp_socket()
            except Exception as _e:
                logger.debug(f"unexpected error: {_e}")

            self._facade.logger.info("MPV播放器已完全终止")
        except Exception as e:
            self._facade.logger.error(f"终止MPV播放器失败: {str(e)}")

    def update_osd_theme(self):
        self._facade._apply_osd_colors()

