"""桌面端离屏探针：Python + libmpv，**独立实例、不占播放器**。

与 APTV 原生层 ``nativeCreateProbe`` 的定位一致：探针是另一个 mpv 实例
（``vo=null`` / ``ao=null``），有自己的播放链，不碰播放器的 surface、句柄与事件循环，
所以扫描和播放互不阻塞。

字段与判定全部走 ``services/probe_contract.py``，安卓端 ``StreamProbe.kt``
产出同一套字段，扫描侧不需要分辨数据来自哪端。

能取到什么、取不到什么（都是 libmpv 的能力边界，不编造）：

- 能取：宽高、源帧率（``container-fps``）、视频/音频编码、采样率、声道、码率、
  容器、建连到解析出轨道的耗时、失败类型；
- 取不到：**首帧位图**。``vo=null`` 没有视频输出，``screenshot-raw`` 无帧可取，
  所以 ``has_frame`` 恒为 False、``first_frame_ms`` 恒为 0。桌面预览图仍由
  ``services/thumbnail_service.py``（ffmpeg）负责，元数据这种要几千次的东西交给探针。
"""
import json
import threading
import time

from core.log_manager import global_logger
from services import probe_contract as contract
from services import probe_runtime
from services.network_context import NetworkContext, build_network_context
from services.mpv_common import (
    MPV_END_FILE_REASON_EOF,
    MPV_END_FILE_REASON_ERROR,
    MPV_END_FILE_REASON_STOP,
    MPV_EVENT_END_FILE,
    MPV_EVENT_FILE_LOADED,
    MPV_EVENT_SHUTDOWN,
    MPV_EVENT_VIDEO_RECONFIG,
    get_property_int as _get_int,
    get_property_string as _get_str,
    mpv_event_end_file,
    send_command as _send_command,
    set_property_string as _set_property_string,
    terminate_destroy_mpv,
    wait_for_event,
    wait_for_specific_event,
)
# 轻量 mpv 实例的创建参数（代理/TLS/UA/请求头/缓存）只维护一份：
# 探针与 mpv 校验器共用同一套网络上下文，不再各写一遍选项
from services.mpv_validator_service import (
    _create_lightweight_mpv,
    _is_mpv_available,
    _try_get_hdr_type,
)

ENGINE = 'libmpv'

# 轨道出现后再等一会儿：VIDEO_RECONFIG 之前 width/height 可能还是 0
_TRACK_SETTLE_SEC = 0.6

# 属性读取的短重试：刚 reconfigure 完个别字段还没就位
_PROP_RETRIES = 3
_PROP_RETRY_INTERVAL = 0.1

# 播放会话被抢 / 应用退出时置位，探针据此尽快收尾
_terminating = False

# mpv 错误码：-16 NOTHING_TO_PLAY / -17 UNKNOWN_FORMAT。
# 这两个意味着「连上了、读到了数据，但内容不是可播媒体」，与「连不上」要分开
_NO_MEDIA_ERRORS = (-16, -17)


class _Slots:
    """探针并发闸门（硬上限 + 播放期间降到串行）。

    不用 ``Semaphore``：并发上限需要运行期调整（用户改线程数、播放会话开始/结束），
    重建信号量会让已在飞行的 acquire/release 数量对不上，这里用计数 + 条件变量。
    """

    def __init__(self, limit: int):
        self._cond = threading.Condition()
        self._limit = max(1, min(int(limit or 1), probe_runtime.MAX_CONCURRENCY))
        self._active = 0

    def set_limit(self, limit: int) -> None:
        with self._cond:
            self._limit = max(1, min(int(limit or 1), probe_runtime.MAX_CONCURRENCY))

    def acquire(self, deadline: float) -> bool:
        with self._cond:
            while True:
                if _terminating:
                    return False
                limit = 1 if probe_runtime.playback_active() else self._limit
                if self._active < limit:
                    self._active += 1
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(min(remaining, 0.2))

    def release(self) -> None:
        with self._cond:
            if self._active > 0:
                self._active -= 1
            self._cond.notify()


_slots = _Slots(probe_runtime.DEFAULT_CONCURRENCY)

# 句柄 -> 创建它的线程：跨线程销毁会导致崩溃，只允许属主线程或属主已退出时销毁
_handles_lock = threading.Lock()
_active_handles: list = []
_handle_owners: dict = {}


def set_max_concurrent(value: int) -> None:
    """设置并发上限（会被压到 ``probe_runtime.MAX_CONCURRENCY``）。"""
    _slots.set_limit(value)


def terminate() -> None:
    """标记终止并清理属主已退出的句柄。"""
    global _terminating
    _terminating = True
    destroy_all_handles()


def reset_terminating() -> None:
    global _terminating
    _terminating = False


def destroy_all_handles() -> None:
    """只销毁属主线程已退出的句柄；仍在使用的交给其工作线程自己销毁。"""
    current = threading.current_thread()
    to_destroy = []
    with _handles_lock:
        for handle in list(_active_handles):
            owner = _handle_owners.get(handle)
            if owner is None or owner is current or not owner.is_alive():
                _active_handles.remove(handle)
                _handle_owners.pop(handle, None)
                to_destroy.append(handle)
    for handle in to_destroy:
        try:
            terminate_destroy_mpv(handle)
        except Exception as exc:
            global_logger.debug(f"destroy_all_handles: {exc}")


def is_available() -> bool:
    """当前环境能否用桌面探针（libmpv 是否可用）。"""
    return _is_mpv_available()


def probe_stream(
    url: str,
    timeout: int = contract.DEFAULT_TIMEOUT,
    want_frame: bool = False,
    max_edge: int = contract.DEFAULT_MAX_EDGE,
    ctx: NetworkContext | None = None,
    source: str = 'probe',
    want_hdr: bool = False,
) -> dict:
    """跑一次离屏探针，返回 ``probe_contract`` 定义的结果 dict。

    Args:
        want_frame: 桌面端取不到首帧（``vo=null`` 无视频输出），仅为接口对齐保留；
            实际永远返回 ``has_frame=False``。
        want_hdr: 是否顺带读一次 HDR 类型（扫描写回频道用），结果放在附加字段
            ``hdr_type``，安卓侧没有这个能力，固定为 None。
    """
    url = str(url or '').strip()
    timeout = int(timeout or contract.DEFAULT_TIMEOUT)
    if not url:
        return contract.make_result('', contract.UNSUPPORTED, engine=ENGINE, error='空地址')
    if not _is_mpv_available():
        return contract.make_result(url, contract.UNAVAILABLE, engine=ENGINE,
                                    error='libmpv 不可用')

    started = time.monotonic()
    deadline = started + timeout
    if not _slots.acquire(deadline):
        # 并发槽位不足不代表频道无效：本轮跳过，下一轮再测
        return contract.make_result(
            url, contract.CANCELLED, engine=ENGINE,
            error='并发数超限（本轮跳过）', failure_type='concurrency_limit')

    degraded = probe_runtime.playback_active()
    if ctx is None:
        ctx = build_network_context(connect_timeout=timeout)

    handle = None
    try:
        handle = _create_lightweight_mpv(ctx)
        if not handle:
            return contract.make_result(url, contract.UNAVAILABLE, engine=ENGINE,
                                        error='创建 mpv 实例失败',
                                        degraded=degraded)
        with _handles_lock:
            _active_handles.append(handle)
            _handle_owners[handle] = threading.current_thread()
        return _run_probe(url, handle, deadline, want_hdr, degraded, source)
    except Exception as exc:
        global_logger.debug(f"探针异常 {url}: {exc}")
        return contract.make_result(url, contract.UNREACHABLE, engine=ENGINE,
                                    elapsed_ms=int((time.monotonic() - started) * 1000),
                                    error=str(exc), degraded=degraded)
    finally:
        if handle:
            with _handles_lock:
                was_active = handle in _active_handles
                if was_active:
                    _active_handles.remove(handle)
                _handle_owners.pop(handle, None)
            if was_active:
                try:
                    terminate_destroy_mpv(handle)
                except Exception as exc:
                    global_logger.debug(f"探针句柄销毁失败: {exc}")
        _slots.release()


def _run_probe(url, handle, deadline, want_hdr, degraded, source) -> dict:
    """在已建好的探针实例上拉流并读属性。"""
    started = time.monotonic()
    _configure_for_url(handle, url)
    _send_command(handle, ['loadfile', url])

    tracks = []
    event_id = 0
    event_data = None
    tracks_at = 0.0
    while time.monotonic() < deadline:
        if _terminating:
            return contract.make_result(url, contract.CANCELLED, engine=ENGINE,
                                        elapsed_ms=_elapsed(started), error='验证器正在关闭',
                                        degraded=degraded)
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
        if not tracks:
            tracks = _read_tracks(handle)
            if tracks:
                tracks_at = time.monotonic()
        elif time.monotonic() - tracks_at > _TRACK_SETTLE_SEC:
            # 轨道已经出现且稳定：不必等 FILE_LOADED（直播流可能迟迟不发）
            break

    has_video = any(_track_type(t) == 'video' for t in tracks)
    has_audio = any(_track_type(t) == 'audio' for t in tracks)

    if not tracks:
        # 结束时再确认一次：有的源 END_FILE 与 track-list 更新有先后
        tracks = _read_tracks(handle)
        has_video = any(_track_type(t) == 'video' for t in tracks)
        has_audio = any(_track_type(t) == 'audio' for t in tracks)

    elapsed = _elapsed(started)
    if has_video:
        # 等一次 VIDEO_RECONFIG，宽高/帧率才可靠
        wait_for_specific_event(
            handle, min(1.5, max(0.0, deadline - time.monotonic())),
            {MPV_EVENT_VIDEO_RECONFIG, MPV_EVENT_END_FILE})
        props = _read_props(handle, url)
        result = _ok_result(url, props, elapsed, degraded)
        if want_hdr:
            try:
                result['hdr_type'] = _try_get_hdr_type(handle, retries=1, interval=0.1)
            except Exception:
                result['hdr_type'] = None
        _log_result(source, url, result)
        return result

    if has_audio:
        # 纯音频频道：没有视频轨，但确实是可播的流
        props = _read_props(handle, url)
        result = _ok_result(url, props, elapsed, degraded)
        _log_result(source, url, result)
        return result

    if event_id == MPV_EVENT_FILE_LOADED:
        return _finish(url, contract.NO_MEDIA, elapsed, degraded, source,
                       error='已连接但没有音视频轨道')
    if event_id == MPV_EVENT_END_FILE:
        reason, end_error = _end_file_meta(event_data)
        if reason in (MPV_END_FILE_REASON_EOF, MPV_END_FILE_REASON_STOP):
            return _finish(url, contract.NO_MEDIA, elapsed, degraded, source,
                           error='流已结束但没有音视频轨道')
        if reason == MPV_END_FILE_REASON_ERROR:
            if end_error in _NO_MEDIA_ERRORS:
                # -16 无内容可播 / -17 格式无法识别：连上了、也读到了数据，
                # 但内容不是可播的媒体（空流、鉴权页、HTML 错误页、占位地址）
                return _finish(url, contract.NO_MEDIA, elapsed, degraded, source,
                               error=f'已连接但没有可播的媒体（错误码 {end_error}）',
                               failure_type='no_streams')
            return _finish(url, contract.UNREACHABLE, elapsed, degraded, source,
                           error=f'拉流失败（错误码 {end_error}）', failure_type='play_error')
        return _finish(url, contract.UNREACHABLE, elapsed, degraded, source,
                       error=f'流结束（reason={reason}）')
    return _finish(url, contract.TIMEOUT, elapsed, degraded, source,
                   error=f'超时（{int(elapsed / 1000)}s）')


def _ok_result(url, props, elapsed, degraded) -> dict:
    return contract.make_result(
        url,
        contract.OK,
        engine=ENGINE,
        width=props.get('width') or 0,
        height=props.get('height') or 0,
        frame_rate=props.get('frame_rate') or 0,
        video_codec=props.get('video_codec') or '',
        audio_codec=props.get('audio_codec') or '',
        sample_rate=props.get('sample_rate') or 0,
        audio_channels=props.get('audio_channels') or 0,
        bitrate=props.get('bitrate') or 0,
        container=props.get('container') or '',
        elapsed_ms=elapsed,
        degraded=degraded,
    )


def _finish(url, outcome, elapsed, degraded, source, error='', failure_type=None) -> dict:
    result = contract.make_result(
        url, outcome, engine=ENGINE, elapsed_ms=elapsed,
        degraded=degraded, error=error, failure_type=failure_type)
    _log_result(source, url, result)
    return result


def _log_result(source, url, result) -> None:
    if result.get('ok'):
        global_logger.debug(
            f"[{source}] 探针 {result.get('media_summary')} "
            f"容器={result.get('container')} 码率={result.get('bitrate')} "
            f"耗时={result.get('elapsed_ms')}ms {url}")
    else:
        global_logger.debug(
            f"[{source}] 探针 {result.get('outcome')} "
            f"耗时={result.get('elapsed_ms')}ms {result.get('error')} {url}")


def _configure_for_url(handle, url: str) -> None:
    """按协议补 demuxer / rtsp 传输参数（与播放侧历史行为一致）。"""
    low = (url or '').lower()
    looks_ts = '/rtp/' in low or low.endswith('.ts') or 'proto=http' in low
    if low.startswith('rtsp://'):
        transport = 'tcp'
        try:
            from core.config_manager import ConfigManager
            transport = ConfigManager().load_playback_settings().get('rtsp_transport', 'tcp')
        except Exception:
            pass
        _set_prop(handle, 'rtsp-transport', transport)
        _set_prop(handle, 'demuxer', 'lavf')
        _set_prop(handle, 'force-seekable', 'yes')
    elif looks_ts:
        _set_prop(handle, 'demuxer', 'lavf')
        _set_prop(handle, 'demuxer-lavf-format', 'mpegts')
        _set_prop(handle, 'force-seekable', 'yes')
    elif low.startswith('http://') or low.startswith('https://'):
        _set_prop(handle, 'force-seekable', 'yes')


def _set_prop(handle, name: str, value: str) -> None:
    try:
        _set_property_string(handle, name, str(value))
    except Exception:
        pass


def _read_tracks(handle) -> list:
    """读 ``track-list``；读不到或解析失败按「还没有轨道」处理。"""
    raw = _get_str(handle, 'track-list')
    if not raw or '"id"' not in raw:
        return []
    try:
        tracks = json.loads(raw)
    except (ValueError, TypeError):
        return []
    return tracks if isinstance(tracks, list) else []


def _track_type(track) -> str:
    try:
        return str(track.get('type') or '').lower()
    except AttributeError:
        return ''


def _read_props(handle, url: str = '') -> dict:
    """读一次元数据；宽高/帧率做短重试，其余读不到就给 0。"""
    width = height = 0
    for _ in range(_PROP_RETRIES):
        width = _get_int(handle, 'width') or 0
        height = _get_int(handle, 'height') or 0
        if width > 0 and height > 0:
            break
        time.sleep(_PROP_RETRY_INTERVAL)

    frame_rate = _get_float(handle, 'container-fps')
    if frame_rate <= 0:
        frame_rate = _get_float(handle, 'estimated-vf-fps')

    video_codec = _get_str(handle, 'video-codec-name') or ''
    if not video_codec:
        # video-codec 带档次描述（h264 (High)），只在拿不到名字时兜底
        video_codec = _get_str(handle, 'video-codec') or ''

    bitrate = _read_bitrate(handle, url)

    return {
        'width': width,
        'height': height,
        'frame_rate': frame_rate,
        'video_codec': video_codec,
        'audio_codec': _get_str(handle, 'audio-codec-name') or '',
        'sample_rate': _get_int(handle, 'audio-params/samplerate') or 0,
        'audio_channels': _get_int(handle, 'audio-params/channel-count') or 0,
        'bitrate': bitrate,
        'container': _get_str(handle, 'file-format') or '',
    }


def _read_bitrate(handle, url: str) -> int:
    """码率：优先用轨道头里的 ``video/audio-bitrate``，拿不到再按输入速率估算。

    直播 TS / HLS 的 PMT 往往不写码率，此时用 mpv 自己统计的
    ``demuxer-cache-state.raw-input-rate``（字节/秒）折算。这个估算只对**网络源**
    有意义：本地文件的读取速度是磁盘速度，算出来是假码率，宁可给 0。
    正常探测都不下载数据，所以这段不产生额外连接。
    """
    bitrate = _get_int(handle, 'video-bitrate') or 0
    if bitrate <= 0:
        bitrate = _get_int(handle, 'audio-bitrate') or 0
    if bitrate > 0 or not _is_network_url(url):
        return bitrate
    raw = _get_str(handle, 'demuxer-cache-state')
    if not raw:
        return 0
    try:
        state = json.loads(raw)
    except (ValueError, TypeError):
        return 0
    if not isinstance(state, dict):
        return 0
    try:
        return int(float(state.get('raw-input-rate') or 0) * 8)
    except (TypeError, ValueError):
        return 0


def _is_network_url(url: str) -> bool:
    low = str(url or '').lower()
    return low.startswith(('http://', 'https://', 'rtsp://', 'rtp://', 'udp://', 'rtmp://'))


def _get_float(handle, name: str) -> float:
    raw = _get_str(handle, name)
    if not raw:
        return 0.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


def _end_file_meta(event_data):
    """取 END_FILE 的 reason 与错误码。"""
    if not event_data:
        return None, 0
    try:
        import ctypes as _ctypes
        end_file = _ctypes.cast(event_data, _ctypes.POINTER(mpv_event_end_file)).contents
        return end_file.reason, end_file.error
    except Exception:
        return None, 0


def _elapsed(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


class MpvProbeValidator:
    """与 ffprobe / mpv / 安卓探针同接口的桌面探针验证器。

    扫描器只认这一层：``validity`` 三档、``status`` 文案、分辨率/帧率/编码等字段
    全部由 ``probe_contract`` 统一产出。
    """

    _scan_context: NetworkContext | None = None
    _user_agent: str | None = None
    _referer: str | None = None

    def __init__(self, main_window=None):
        self.main_window = main_window
        self.logger = global_logger

    # ---- 扫描器接口 ----

    @classmethod
    def set_scan_context(cls, ctx: NetworkContext | None):
        cls._scan_context = ctx

    @classmethod
    def clear_scan_context(cls):
        cls._scan_context = None

    @classmethod
    def set_user_agent(cls, value: str):
        cls._user_agent = value or None

    @classmethod
    def get_user_agent(cls) -> str | None:
        return cls._user_agent

    @classmethod
    def set_referer(cls, value: str):
        cls._referer = value or None

    @classmethod
    def get_referer(cls) -> str | None:
        return cls._referer

    @classmethod
    def set_max_concurrent(cls, value):
        set_max_concurrent(value)

    @classmethod
    def reset_terminating(cls):
        reset_terminating()

    @classmethod
    def terminate(cls):
        terminate()

    @classmethod
    def terminate_all(cls):
        # 与其他验证器同名的别名（扫描对话框用这个名字收尾）
        terminate()

    @classmethod
    def set_terminating(cls):
        global _terminating
        _terminating = True

    @classmethod
    def destroy_all_handles(cls):
        destroy_all_handles()

    # ---- 单条验证 ----

    def validate_stream(self, url: str, raw_channel_name: str | None = None,
                        timeout: int = 10, **_kwargs) -> dict:
        ctx = type(self)._scan_context
        if ctx is None:
            ctx = build_network_context(
                connect_timeout=timeout,
                user_agent=type(self)._user_agent,
                referer=type(self)._referer,
            )
        probe = probe_stream(url, timeout=timeout, want_frame=False, ctx=ctx,
                             source='scan', want_hdr=True)
        service_name = None
        try:
            from models.channel_mappings import extract_channel_name_from_url
            service_name = extract_channel_name_from_url(url)
        except Exception:
            service_name = None
        result = contract.to_validate_result(
            probe, service_name=service_name, hdr_type=probe.get('hdr_type'))
        return result
