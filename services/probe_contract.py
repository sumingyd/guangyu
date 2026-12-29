"""离屏探针的共用契约：输入参数、输出字段、三档判定，三端只认这一份。

三份实现共用同一定义，避免「扫描说 1080P、列表说 720P」这类两端各写一套判据：

- 桌面端：``services/mpv_probe_service.py``（Python + libmpv，独立的 vo=null 实例，
  不与播放实例混用）；
- 独立模式 / 网页端扫描：``server/context.py`` 按平台选用桌面 mpv 探针或安卓桥；
- 安卓端：``player/probe/StreamProbe.kt``（MediaExtractor + MediaCodec 一条连接，
  经 ``StreamProbeBridge`` 把 JSON 交回 Python）。

字段命名三端统一为 snake_case（Kotlin 桥的 JSON key 也用这套名字）。

输入
----
``url``         必填；http/https/rtsp/rtp/udp/file
``timeout``     整次探测上限（秒）
``want_frame``  是否取首帧（安卓可解帧；桌面 vo=null 取不了帧）
``max_edge``    取帧长边上限（像素），<=0 表示不限制
``headers``     额外请求头
``concurrency`` 并发上限（硬上限见 ``probe_runtime.MAX_CONCURRENCY``）

输出（``make_result`` 产出的 dict，字段恒定存在，取不到给 0 / 空串）
------------------------------------------------------------------
``url`` / ``ok`` / ``outcome`` / ``engine``
``width`` / ``height`` / ``resolution``（"1920x1080"） / ``resolution_label``（"1080P"）
``frame_rate`` / ``video_codec`` / ``codec``（"H.264"） / ``audio_codec``
``sample_rate`` / ``audio_channels`` / ``bitrate`` / ``container``
``elapsed_ms``（建连到拿到轨道）/ ``first_frame_ms`` / ``has_frame`` / ``degraded``
``failure_type`` / ``error`` / ``media_summary``

判定口径
--------
``outcome`` 只有七种，映射到三档（``services/validity_tiers.py``）是唯一的：

- ``ok``          → valid      确证有效（解析出音视频轨道）
- ``no_media``    → suspected  连上了、容器也读了，但没有可播轨道（空流/鉴权页/HTML）
- ``unsupported`` → suspected  协议不支持探针（udp/rtp 等在安卓侧），判不了不冤杀
- ``unreachable`` → invalid    拒连 / DNS / TLS / HTTP 错误 / 播放失败
- ``timeout``     → invalid    建连或读取超时
- ``cancelled``   → 跳过       播放会话抢占 / 任务取消
- ``unavailable`` → 跳过       当前环境没有可用探针（调用方回退到别的引擎）
"""
from services.validity_tiers import INVALID, SUSPECTED, VALID

# ---------------------------------------------------------------- 输入默认值

DEFAULT_TIMEOUT = 8

# 取帧默认长边：与安卓预览图 480 一致
DEFAULT_MAX_EDGE = 480

# ---------------------------------------------------------------- outcome

OK = 'ok'
NO_MEDIA = 'no_media'
UNSUPPORTED = 'unsupported'
UNREACHABLE = 'unreachable'
TIMEOUT = 'timeout'
CANCELLED = 'cancelled'
UNAVAILABLE = 'unavailable'

ALL_OUTCOMES = (OK, NO_MEDIA, UNSUPPORTED, UNREACHABLE, TIMEOUT, CANCELLED, UNAVAILABLE)

# outcome → 三档。None 表示「跳过、不改动频道原有结论」
TIER_BY_OUTCOME = {
    OK: VALID,
    NO_MEDIA: SUSPECTED,
    UNSUPPORTED: SUSPECTED,
    UNREACHABLE: INVALID,
    TIMEOUT: INVALID,
    CANCELLED: None,
    UNAVAILABLE: None,
}

# 中文状态文案（扫描结果 / 频道状态列共用）
_STATUS_BY_OUTCOME = {
    OK: '有效',
    NO_MEDIA: '已连接但没有音视频轨道',
    UNSUPPORTED: '该协议不支持离屏探针',
    UNREACHABLE: '连接失败',
    TIMEOUT: '探测超时',
    CANCELLED: '探测被取消',
    UNAVAILABLE: '离屏探针不可用',
}

# 探针结论里可以写回频道的字段：扫描器只按这份清单取值，不各写一份
CHANNEL_FIELDS = (
    'resolution', 'resolution_label', 'codec', 'bitrate',
    'frame_rate', 'width', 'height', 'video_codec', 'audio_codec',
    'sample_rate', 'audio_channels', 'container',
)

# 校验器返回结构里的新增字段（与上面共用同一批名字）
VALIDATE_FIELDS = CHANNEL_FIELDS + (
    'latency', 'elapsed_ms', 'first_frame_ms', 'has_frame',
    'probe_engine', 'media_summary', 'degraded', 'status',
)

# ---------------------------------------------------------------- 字段派生


def resolution_label(width: int, height: int) -> str:
    """分辨率分档。口径与安卓 ``StreamProbeResult.resolutionLabel`` 完全一致。"""
    try:
        width, height = int(width), int(height)
    except (TypeError, ValueError):
        return ''
    if width <= 0 or height <= 0:
        return ''
    if width >= 3800:
        return '4K'
    if width >= 1900:
        return '1080P'
    if width >= 1200:
        return '720P'
    return f'{height}P'


def codec_label(raw: str) -> str:
    """把各端原始编码名压成统一写法（H.264 / H.265 / AV1 / MPEG-4 …）。

    安卓给的是 MIME（``video/avc``），mpv 给的是名字（``h264``）或
    ``h264 (High)``，两种都能认。
    """
    low = str(raw or '').lower()
    if not low:
        return ''
    if 'hevc' in low or 'h265' in low or 'h.265' in low:
        return 'H.265'
    if 'avc' in low or 'h264' in low or 'h.264' in low:
        return 'H.264'
    if 'av01' in low or 'av1' in low:
        return 'AV1'
    if 'mp4v' in low or 'mpeg4' in low:
        return 'MPEG-4'
    if 'mpeg2' in low:
        return 'MPEG-2'
    if 'aac' in low or 'mp4a' in low or 'latm' in low:
        return 'AAC'
    if 'ac3' in low or 'ac-3' in low:
        return 'AC-3'
    if 'eac3' in low or 'e-ac-3' in low:
        return 'E-AC-3'
    if 'opus' in low:
        return 'Opus'
    if 'mp3' in low or 'mpga' in low:
        return 'MP3'
    if '/' in low:
        return low.split('/')[-1].upper()
    return low.split(' ')[0].upper()


def container_label(raw: str, url: str = '') -> str:
    """容器标签。mpv 给 ``file-format``，安卓给轨道 MIME，识别不了按地址后缀兜底。"""
    low = str(raw or '').lower()
    if 'mp2t' in low or 'mpegts' in low or 'mpeg-ts' in low:
        return 'TS'
    if 'matroska' in low or 'mkv' in low:
        return 'MKV'
    if 'webm' in low:
        return 'WEBM'
    if 'mp4' in low or 'mov' in low:
        return 'MP4'
    if 'avi' in low:
        return 'AVI'
    if 'flv' in low:
        return 'FLV'
    low_url = str(url or '').lower().split('?')[0]
    for suffix, label in (
        ('.m3u8', 'HLS'), ('.ts', 'TS'), ('.mkv', 'MKV'), ('.mp4', 'MP4'),
        ('.webm', 'WEBM'), ('.avi', 'AVI'), ('.flv', 'FLV'),
    ):
        if low_url.endswith(suffix):
            return label
    return ''


def media_summary(result: dict) -> str:
    """把探针元数据压成一行展示串：``1080P 50FPS H.264 AAC 2ch/48kHz``。"""
    if not result:
        return ''
    parts = []
    label = result.get('resolution_label') or resolution_label(
        result.get('width') or 0, result.get('height') or 0)
    if label:
        parts.append(str(label))
    fps = result.get('frame_rate') or 0
    try:
        fps_val = float(fps)
    except (TypeError, ValueError):
        fps_val = 0.0
    if fps_val > 0:
        parts.append(f'{int(fps_val + 0.5)}FPS')
    vcodec = result.get('codec') or codec_label(result.get('video_codec') or '')
    if vcodec:
        parts.append(str(vcodec))
    acodec = codec_label(result.get('audio_codec') or '')
    if acodec:
        channels = int(result.get('audio_channels') or 0)
        rate = int(result.get('sample_rate') or 0)
        if channels and rate:
            acodec += f' {channels}ch/{rate // 1000}kHz'
        parts.append(acodec)
    return ' '.join(parts)


# ---------------------------------------------------------------- 结果构造


def make_result(
    url: str,
    outcome: str,
    *,
    engine: str = '',
    width: int = 0,
    height: int = 0,
    frame_rate: float = 0.0,
    video_codec: str = '',
    audio_codec: str = '',
    sample_rate: int = 0,
    audio_channels: int = 0,
    bitrate: int = 0,
    container: str = '',
    elapsed_ms: int = 0,
    first_frame_ms: int = 0,
    has_frame: bool = False,
    degraded: bool = False,
    error: str = '',
    failure_type: str | None = None,
) -> dict:
    """构造一份字段齐全的探针结果。

    派生字段（resolution / resolution_label / codec / media_summary）统一在这里算，
    各端实现只负责把原始数据填进来，不再自己拼字符串。
    """
    width = int(width or 0)
    height = int(height or 0)
    result = {
        'url': url or '',
        'outcome': outcome if outcome in TIER_BY_OUTCOME else UNREACHABLE,
        'engine': engine or '',
        'ok': outcome == OK,
        'width': width,
        'height': height,
        'resolution': f'{width}x{height}' if width > 0 and height > 0 else '',
        'resolution_label': resolution_label(width, height),
        'frame_rate': _safe_float(frame_rate),
        'video_codec': str(video_codec or ''),
        'codec': codec_label(video_codec),
        'audio_codec': str(audio_codec or ''),
        'sample_rate': int(sample_rate or 0),
        'audio_channels': int(audio_channels or 0),
        'bitrate': int(bitrate or 0),
        'container': container_label(container, url),
        'elapsed_ms': int(elapsed_ms or 0),
        'first_frame_ms': int(first_frame_ms or 0),
        'has_frame': bool(has_frame),
        'degraded': bool(degraded),
        'failure_type': (failure_type or outcome) if outcome != OK else (failure_type or None),
        'error': str(error or ''),
    }
    result['media_summary'] = media_summary(result)
    return result


def _safe_float(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------- 判定

def tier_for(outcome: str) -> str | None:
    """探针结论 → 三档；None 表示跳过（不改动频道原值）。"""
    return TIER_BY_OUTCOME.get(str(outcome or '').lower())


def is_skip(outcome: str) -> bool:
    """该结论是否属于「本轮跳过、下一轮再测」。"""
    return tier_for(outcome) is None


def status_text(result: dict) -> str:
    """扫描结果/频道状态列用的一句话结论。"""
    outcome = str((result or {}).get('outcome') or '').lower()
    summary = (result or {}).get('media_summary') or ''
    if outcome == OK:
        return summary or _STATUS_BY_OUTCOME[OK]
    error = str((result or {}).get('error') or '').strip()
    base = _STATUS_BY_OUTCOME.get(outcome, _STATUS_BY_OUTCOME[UNREACHABLE])
    if error and outcome in (UNREACHABLE, NO_MEDIA):
        return f'{base}（{error[:60]}）'
    return base


def to_validate_result(
    probe: dict,
    *,
    service_name: str | None = None,
    hdr_type: str | None = None,
) -> dict:
    """把探针结果转成扫描器/校验器统一返回结构。

    三端的 ``validate_stream`` 都用这一份，字段与判定不再分叉：
    老字段（valid/validity/latency/resolution/codec/bitrate）照旧可用，
    新字段（frame_rate/sample_rate/container/elapsed_ms…）供扫描结果与列表徽章使用。
    """
    probe = probe or {}
    outcome = str(probe.get('outcome') or UNREACHABLE).lower()
    tier = tier_for(outcome)
    result = {
        'url': probe.get('url') or '',
        'valid': tier == VALID,
        'validity': tier or INVALID,
        'skipped': is_skip(outcome),
        'latency': probe.get('elapsed_ms') or None,
        'error': probe.get('error') or None,
        'error_type': probe.get('failure_type') or outcome,
        'service_name': service_name,
        'resolution': probe.get('resolution') or None,
        'codec': probe.get('codec') or None,
        'bitrate': probe.get('bitrate') or None,
        'hdr_type': hdr_type,
        'status': status_text(probe),
        'probe_engine': probe.get('engine') or '',
        'frame_rate': probe.get('frame_rate') or 0,
        'width': probe.get('width') or 0,
        'height': probe.get('height') or 0,
        'resolution_label': probe.get('resolution_label') or '',
        'video_codec': probe.get('video_codec') or '',
        'audio_codec': probe.get('audio_codec') or '',
        'sample_rate': probe.get('sample_rate') or 0,
        'audio_channels': probe.get('audio_channels') or 0,
        'container': probe.get('container') or '',
        'elapsed_ms': probe.get('elapsed_ms') or 0,
        'first_frame_ms': probe.get('first_frame_ms') or 0,
        'has_frame': bool(probe.get('has_frame')),
        'degraded': bool(probe.get('degraded')),
        'media_summary': probe.get('media_summary') or '',
    }
    if tier is None:
        # 跳过：不给有效/无效判断，调用方保持频道原值
        result['valid'] = False
        result['validity'] = None
    return result


def channel_patch(validate_result: dict) -> dict:
    """从校验结果里取出可以直接写回频道的字段（只取有值的）。"""
    if not validate_result:
        return {}
    patch = {}
    for key in CHANNEL_FIELDS:
        value = validate_result.get(key)
        if value not in (None, '', 0):
            patch[key] = value
    latency = validate_result.get('latency')
    if latency is not None:
        patch['latency'] = latency
    return patch
