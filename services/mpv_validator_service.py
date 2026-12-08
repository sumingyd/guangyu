import json
import os
import threading
import time
from typing import Dict
from core.log_manager import global_logger
from utils.general_utils import build_mpv_http_header_fields
from services.network_context import (
    PROBESIZE_BYTES,
    NetworkContext,
    build_network_context,
)
from services.validity_tiers import INVALID, SUSPECTED, VALID
from services.mpv_common import (
    MPV_EVENT_FILE_LOADED,
    MPV_EVENT_END_FILE,
    MPV_EVENT_VIDEO_RECONFIG,
    MPV_EVENT_SHUTDOWN,
    MPV_END_FILE_REASON_EOF,
    MPV_END_FILE_REASON_STOP,
    MPV_END_FILE_REASON_ERROR,
    mpv_event_end_file,
    create_mpv_handle,
    initialize_mpv,
    destroy_mpv,
    terminate_destroy_mpv,
    set_property_string as _mpv_set_property_string,
    set_option_string as _mpv_set_option_string,
    send_command as _mpv_send_command,
    DEFAULT_NETWORK_TIMEOUT_SEC,
    wait_for_specific_event,
    wait_for_event,
    get_property_string as _mpv_get_property_string,
    get_property_int as _mpv_get_property_int,
    _is_mpv_available,
)


def get_optimal_thread_count():
    cpu = os.cpu_count() or 4
    return min(max(cpu, 4), 32)


def _create_lightweight_mpv(ctx: NetworkContext | None = None):
    """创建轻量探测用 mpv 实例。

    网络相关选项（TLS 校验、代理、UA、请求头）统一来自 NetworkContext，
    不再写死 ``tls-verify=no``。
    """
    if not _is_mpv_available():
        return None
    try:
        handle = create_mpv_handle()
        if not handle:
            return None
        _mpv_set_option_string(handle, 'vo', 'null')
        _mpv_set_option_string(handle, 'ao', 'null')
        _mpv_set_option_string(handle, 'hwdec', 'no')
        _mpv_set_option_string(handle, 'osc', 'no')
        _mpv_set_option_string(handle, 'osd-bar', 'no')
        _mpv_set_option_string(handle, 'idle', 'yes')
        _mpv_set_option_string(handle, 'ytdl', 'no')
        _mpv_set_option_string(handle, 'keep-open', 'yes')
        _mpv_set_option_string(handle, 'log-level', 'fatal')
        _mpv_set_option_string(handle, 'config', 'no')
        _mpv_set_option_string(handle, 'demuxer-lavf-probesize', str(PROBESIZE_BYTES))
        analyze_secs = ctx.analyze_timeout if ctx else 10
        _mpv_set_option_string(handle, 'demuxer-lavf-analyzeduration', str(analyze_secs))
        _mpv_set_option_string(handle, 'cache', 'yes')
        _mpv_set_option_string(handle, 'cache-secs', '10')
        _mpv_set_option_string(handle, 'demuxer-max-bytes', '16MiB')
        _mpv_set_option_string(handle, 'demuxer-max-back-bytes', '8MiB')

        try:
            from core.config_manager import ConfigManager
            playback = ConfigManager().load_playback_settings()
        except Exception:
            playback = {}

        net_timeout = playback.get('network_timeout_sec', 0)
        if not net_timeout or net_timeout <= 0:
            net_timeout = DEFAULT_NETWORK_TIMEOUT_SEC
        _mpv_set_option_string(handle, 'network-timeout', str(net_timeout))

        if ctx is not None:
            # 跟随用户设置：默认不校验（与播放侧一致），开启后才校验
            _mpv_set_option_string(handle, 'tls-verify', 'yes' if ctx.tls_verify else 'no')
            if ctx.user_agent:
                _mpv_set_option_string(handle, 'user-agent', ctx.user_agent)
            if ctx.proxy:
                _mpv_set_option_string(handle, 'http-proxy', ctx.proxy)
            header_val = build_mpv_http_header_fields(ctx.raw_headers, ctx.referer)
            if header_val:
                _mpv_set_option_string(handle, 'http-header-fields', header_val)
        else:
            _mpv_set_option_string(handle, 'tls-verify', 'no')

        if not initialize_mpv(handle):
            destroy_mpv(handle)
            return None
        return handle
    except Exception:
        return None


def _try_get_resolution_and_codec(handle, retries=3, interval=0.3):
    resolution = None
    codec = None
    for _ in range(retries):
        w = _mpv_get_property_int(handle, 'width')
        h = _mpv_get_property_int(handle, 'height')
        if w and h and w > 0 and h > 0:
            resolution = f"{w}x{h}"
            break
        time.sleep(interval)
    codec = _mpv_get_property_string(handle, 'video-codec') or None
    return resolution, codec


def _try_get_hdr_type(handle, retries=3, interval=0.3):
    """从 mpv 属性提取 HDR 类型（与 detect_hdr_type 统一逻辑）。

    mpv 运行时无法检测 HDR10+（ST.2094-40 不暴露为属性），
    统一返回 HDR10。HDR10+ 仅在 ffprobe 扫描阶段通过 side_data 检测。
    """
    for _ in range(retries):
        gamma = _mpv_get_property_string(handle, 'video-params/gamma') or ''
        if gamma:
            break
        time.sleep(interval)
    cm = _mpv_get_property_string(handle, 'video-params/colormatrix') or ''
    prim = _mpv_get_property_string(handle, 'video-params/primaries') or ''
    vf = _mpv_get_property_string(handle, 'video-format') or ''
    try:
        sig_peak = float(_mpv_get_property_string(handle, 'video-params/sig-peak') or '0')
    except (ValueError, TypeError):
        sig_peak = 0.0
    # 复用统一的 detect_hdr_type 逻辑
    from services.mpv_player_service import MpvPlayerController
    return MpvPlayerController.detect_hdr_type(cm, gamma, sig_peak, vf, prim)


class MpvStreamValidator:
    _semaphore: threading.Semaphore = threading.Semaphore(get_optimal_thread_count())
    _user_agent: str | None = None
    _referer: str | None = None
    _headers_lock = threading.Lock()
    _active_handles: list = []
    # 句柄 -> 创建/使用它的线程；跨线程销毁是崩溃来源，只有属主线程或属主已退出才能销毁
    _handle_owners: dict = {}
    _handles_lock = threading.Lock()
    _terminating = False
    # 整轮扫描开始时快照一次；本轮内改设置不生效，结束后由扫描器丢弃
    _scan_context: NetworkContext | None = None

    @classmethod
    def set_scan_context(cls, ctx: NetworkContext | None):
        cls._scan_context = ctx

    @classmethod
    def clear_scan_context(cls):
        cls._scan_context = None

    @classmethod
    def _get_semaphore(cls) -> threading.Semaphore:

        return cls._semaphore

    def __init__(self, main_window=None):
        self.logger = global_logger
        self.main_window = main_window

    def validate_stream(self, url: str, raw_channel_name: str | None = None, timeout: int = 3) -> Dict:
        result = {
            'url': url,
            'valid': False,
            'validity': INVALID,
            'latency': None,
            'error': None,
            'error_type': None,
            'service_name': None,
            'resolution': None,
            'codec': None,
            'bitrate': None,
            'hdr_type': None,
            'skipped': False,
        }

        if not _is_mpv_available():
            result['error'] = 'mpv不可用'
            result['error_type'] = 'mpv_unavailable'
            return result

        if self._terminating:
            result['error'] = '验证器正在关闭'
            result['error_type'] = 'terminating'
            return result

        sem = self._get_semaphore()
        acquired = False
        for _ in range(60):
            if self._terminating:
                result['error'] = '验证器正在关闭'
                result['error_type'] = 'terminating'
                return result
            acquired = sem.acquire(timeout=0.5)
            if acquired:
                break

        if not acquired:
            # 并发槽位不足不代表频道无效：交给扫描器本轮跳过、下一轮再测
            result['error'] = '并发数超限（本轮跳过）'
            result['error_type'] = 'concurrency_limit'
            result['skipped'] = True
            return result

        handle = None
        try:
            ctx = type(self)._scan_context
            if ctx is None:
                ctx = build_network_context(
                    connect_timeout=timeout,
                    user_agent=self.get_user_agent(),
                    referer=self.get_referer(),
                )
            handle = _create_lightweight_mpv(ctx)
            if not handle:
                result['error'] = '创建mpv实例失败'
                result['error_type'] = 'mpv_create_failed'
                return result

            # 创建后立即登记属主线程，避免在 loadfile 前后出现无人认领的窗口
            with self._handles_lock:
                self._active_handles.append(handle)
                self._handle_owners[handle] = threading.current_thread()

            u = url.lower()
            looks_ts = '/rtp/' in u or u.endswith('.ts') or 'proto=http' in u or u.startswith('udp://')
            if u.startswith('rtsp://'):
                rtsp_transport = 'tcp'
                try:
                    from core.config_manager import ConfigManager
                    cfg = ConfigManager()
                    playback = cfg.load_playback_settings()
                    rtsp_transport = playback.get('rtsp_transport', 'tcp')
                except Exception as e:
                    global_logger.debug(f"validate_stream: {e}")
                _mpv_set_property_string(handle, 'rtsp-transport', rtsp_transport)
                _mpv_set_property_string(handle, 'demuxer', 'lavf')
                _mpv_set_property_string(handle, 'force-seekable', 'yes')
            elif looks_ts:
                _mpv_set_property_string(handle, 'demuxer', 'lavf')
                _mpv_set_property_string(handle, 'demuxer-lavf-format', 'mpegts')
                _mpv_set_property_string(handle, 'force-seekable', 'yes')
            elif u.startswith('http://') or u.startswith('https://'):
                _mpv_set_property_string(handle, 'force-seekable', 'yes')

            start_time = time.time()

            _mpv_send_command(handle, ['loadfile', url])

            found_tracks = False
            found_tracks_time = 0.0
            event_id = 0
            event_data = None
            deadline = time.time() + timeout
            while time.time() < deadline:
                if self._terminating:
                    result['error'] = '验证器正在关闭'
                    result['error_type'] = 'terminating'
                    break
                evt = wait_for_event(handle, 0.05)
                if evt:
                    eid = evt.event_id
                    if eid in (MPV_EVENT_FILE_LOADED, MPV_EVENT_END_FILE):
                        event_id = eid
                        event_data = evt.data
                        break
                    if eid == MPV_EVENT_SHUTDOWN:
                        event_id = MPV_EVENT_SHUTDOWN
                        break
                if not found_tracks:
                    try:
                        tl = _mpv_get_property_string(handle, 'track-list')
                        if tl and '"id"' in tl:
                            tracks = json.loads(tl)
                            if len(tracks) > 0:
                                found_tracks = True
                                found_tracks_time = time.time()
                    except Exception as e:
                        global_logger.debug(f"validate_stream: {e}")
                else:
                    if found_tracks_time > 0 and (time.time() - found_tracks_time) > 1.5:
                        break

            latency = int((time.time() - start_time) * 1000)

            if found_tracks:
                result['valid'] = True
                result['validity'] = VALID
                result['latency'] = latency
                wait_for_specific_event(
                    handle, 2.0,
                    {MPV_EVENT_VIDEO_RECONFIG, MPV_EVENT_END_FILE}
                )
                res, codec = _try_get_resolution_and_codec(handle)
                if res:
                    result['resolution'] = res
                if codec:
                    result['codec'] = codec
                result['hdr_type'] = _try_get_hdr_type(handle)
                try:
                    from models.channel_mappings import extract_channel_name_from_url
                    result['service_name'] = extract_channel_name_from_url(url)
                except Exception:
                    result['service_name'] = ''

            elif event_id == MPV_EVENT_FILE_LOADED:
                # 文件能打开但没解析出轨道：只算弱证据
                result['valid'] = False
                result['validity'] = SUSPECTED
                result['error'] = '已连接但未解析出媒体流'
                result['error_type'] = 'no_streams'
                result['latency'] = latency

                wait_for_specific_event(
                    handle, min(timeout, 3),
                    {MPV_EVENT_VIDEO_RECONFIG, MPV_EVENT_END_FILE}
                )

                res, codec = _try_get_resolution_and_codec(handle)
                if res:
                    result['resolution'] = res
                if codec:
                    result['codec'] = codec
                result['hdr_type'] = _try_get_hdr_type(handle)

                try:
                    from models.channel_mappings import extract_channel_name_from_url
                    result['service_name'] = extract_channel_name_from_url(url)
                except Exception:
                    result['service_name'] = ''

            elif event_id == MPV_EVENT_END_FILE:
                result['latency'] = latency
                end_reason = None
                end_error = 0
                if event_data:
                    try:
                        import ctypes as _ctypes
                        end_file = _ctypes.cast(event_data, _ctypes.POINTER(mpv_event_end_file)).contents
                        end_reason = end_file.reason
                        end_error = end_file.error
                    except Exception as e:
                        global_logger.debug(f"validate_stream: {e}")

                if end_reason in (MPV_END_FILE_REASON_EOF, MPV_END_FILE_REASON_STOP):
                    # 能连到并读到 EOF，但没有轨道：按疑似处理
                    result['valid'] = False
                    result['validity'] = SUSPECTED
                    result['error'] = '流已结束但未解析出媒体流'
                    result['error_type'] = 'no_streams'
                    res, codec = _try_get_resolution_and_codec(handle, retries=2, interval=0.2)
                    if res:
                        result['resolution'] = res
                    if codec:
                        result['codec'] = codec
                elif end_reason == MPV_END_FILE_REASON_ERROR:
                    if found_tracks:
                        result['valid'] = True
                        result['validity'] = VALID
                        result['error'] = f'播放警告(vo=null,END_FILE错误码:{end_error})'
                        result['error_type'] = 'playback_warning'
                        res, codec = _try_get_resolution_and_codec(handle, retries=2, interval=0.2)
                        if res:
                            result['resolution'] = res
                        if codec:
                            result['codec'] = codec
                    else:
                        try:
                            tl = _mpv_get_property_string(handle, 'track-list')
                            if tl and '"id"' in tl:
                                tracks = json.loads(tl)
                                if len(tracks) > 0:
                                    found_tracks = True
                        except Exception as e:
                            global_logger.debug(f"validate_stream: {e}")
                        if found_tracks:
                            result['valid'] = True
                            result['validity'] = VALID
                            result['error'] = f'播放警告(vo=null,END_FILE错误码:{end_error})'
                            result['error_type'] = 'playback_warning'
                            res, codec = _try_get_resolution_and_codec(handle, retries=2, interval=0.2)
                            if res:
                                result['resolution'] = res
                            if codec:
                                result['codec'] = codec
                        else:
                            result['valid'] = False
                            result['validity'] = INVALID
                            result['error'] = f'播放失败(错误码:{end_error})'
                            result['error_type'] = 'playback_failed'
                else:
                    result['valid'] = False
                    result['validity'] = SUSPECTED
                    if end_reason is not None:
                        result['error'] = f'流结束(reason:{end_reason})'
                        result['error_type'] = 'stream_ended'
                    else:
                        result['error'] = '流结束'
                        result['error_type'] = 'stream_ended'

            else:
                result['valid'] = False
                result['latency'] = latency
                result['error'] = f'超时({timeout}秒)'
                result['error_type'] = 'timeout'

        except Exception as e:
            global_logger.debug(f"mpv 验证未知异常: {e}")
            result['error'] = '内部错误'
            result['error_type'] = 'unknown_error'
        finally:
            if handle:
                with self._handles_lock:
                    was_active = handle in self._active_handles
                    if was_active:
                        self._active_handles.remove(handle)
                    self._handle_owners.pop(handle, None)
                if was_active:
                    try:
                        terminate_destroy_mpv(handle)
                    except Exception as e:
                        global_logger.debug(f"validate_stream: {e}")
            sem.release()

        if not result.get('valid', False):
            global_logger.debug(
                f"验证无效: {url} | "
                f"latency={result.get('latency', 0)}ms | "
                f"error_type={result.get('error_type', 'unknown')} | "
                f"error={result.get('error', '')}"
            )

        return result

    @classmethod
    def set_max_concurrent(cls, max_count):
        cls._semaphore = threading.Semaphore(max(1, max_count))

    @classmethod
    def set_user_agent(cls, user_agent: str):
        with cls._headers_lock:
            cls._user_agent = user_agent if user_agent else None

    @classmethod
    def set_referer(cls, referer: str):
        with cls._headers_lock:
            cls._referer = referer if referer else None

    @classmethod
    def get_headers(cls) -> dict:
        with cls._headers_lock:
            headers = {}
            if cls._user_agent:
                headers['user-agent'] = cls._user_agent
            if cls._referer:
                headers['referer'] = cls._referer
            return headers

    @classmethod
    def get_user_agent(cls) -> str | None:
        with cls._headers_lock:
            return cls._user_agent

    @classmethod
    def get_referer(cls) -> str | None:
        with cls._headers_lock:
            return cls._referer

    @classmethod
    def _destroy_abandoned_handles(cls, caller: str):
        """只销毁属主线程已退出的句柄。

        仍在验证中的句柄由其工作线程在 finally 里销毁；主线程/其他线程
        此时强行 terminate_destroy 会与 mpv_wait_event 竞争，导致崩溃。
        """
        current = threading.current_thread()
        to_destroy = []
        with cls._handles_lock:
            for handle in list(cls._active_handles):
                owner = cls._handle_owners.get(handle)
                if owner is None or owner is current or not owner.is_alive():
                    cls._active_handles.remove(handle)
                    cls._handle_owners.pop(handle, None)
                    to_destroy.append(handle)
            abandoned = len(cls._active_handles)
        for handle in to_destroy:
            try:
                terminate_destroy_mpv(handle)
            except Exception as e:
                global_logger.debug(f"{caller}: {e}")
        if abandoned:
            global_logger.debug(
                f"{caller}: {abandoned} 个句柄仍由工作线程使用，交由其自行销毁"
            )

    @classmethod
    def terminate_all(cls):
        cls._terminating = True
        cls._destroy_abandoned_handles('terminate_all')

    @classmethod
    def set_terminating(cls):
        """仅设置终止标志，不销毁句柄（用于安全停止）"""
        cls._terminating = True

    @classmethod
    def destroy_all_handles(cls):
        """销毁属主线程已退出的句柄（工作线程退出后才会真正清理全部）"""
        cls._destroy_abandoned_handles('destroy_all_handles')

    @classmethod
    def reset_terminating(cls):
        cls._terminating = False
