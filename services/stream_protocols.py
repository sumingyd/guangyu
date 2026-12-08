"""流媒体协议分类与能力判定的唯一来源。

历史上播放器、服务端流校验与流代理路由各自维护协议字符串列表，口径如下：
- 流校验：http / https / rtsp / rtp / udp，其余静默跳过；
- 流代理路由：http / https / rtsp / rtmp / rtp / udp / srt；
- 播放器：识别 srt，并把 http(s) / rtsp / rtmp / rtp / udp 视为网络流。

本模块只把“协议 -> 能力”收敛到一处，各调用方仍按原有能力取集合，
因此放行/拒绝结果与收敛前完全一致。
"""

from urllib.parse import urlsplit

# HTTP 系协议
HTTP_SCHEMES = frozenset({'http', 'https'})

# 可被流代理转发（aiohttp 只支持 HTTP/HTTPS）
PROXYABLE_SCHEMES = HTTP_SCHEMES

# 服务端流校验：保持历史行为，rtmp/srt 仍跳过
VALIDATABLE_SCHEMES = frozenset({'http', 'https', 'rtsp', 'rtp', 'udp'})

# 服务端允许的流媒体协议（解析/路由白名单）
ROUTABLE_SCHEMES = frozenset({'http', 'https', 'rtsp', 'rtmp', 'rtp', 'udp', 'srt'})

# 播放器判定为“网络流”的协议；与历史判定一致，不含 srt
NETWORK_PLAYBACK_SCHEMES = frozenset({'http', 'https', 'rtsp', 'rtmp', 'rtp', 'udp'})


def scheme_of(url) -> str:
    """返回小写协议名；没有明确 ``://`` 或无法解析时返回空串。

    保持历史判定：``http:foo`` 这类缺少 ``://`` 的写法不参与协议判定。
    """
    try:
        text = str(url or '').strip()
        if '://' not in text:
            return ''
        return (urlsplit(text).scheme or '').lower()
    except Exception:
        return ''


def is_http_url(url) -> bool:
    return scheme_of(url) in HTTP_SCHEMES


def is_proxyable_stream_url(url) -> bool:
    return scheme_of(url) in PROXYABLE_SCHEMES


def is_validatable_stream_url(url) -> bool:
    return scheme_of(url) in VALIDATABLE_SCHEMES


def is_routable_stream_url(url) -> bool:
    return scheme_of(url) in ROUTABLE_SCHEMES


def is_network_stream_url(url) -> bool:
    return scheme_of(url) in NETWORK_PLAYBACK_SCHEMES


def classify_stream_url(url) -> str:
    """把 URL 归类为播放器使用的协议族。

    返回值与播放器原有的 _guess_protocol 判定保持一致：
    hls / dash / rtsp / rtp / srt / http / file / unknown。
    """
    if not url:
        return 'unknown'
    text = str(url).strip()
    low = text.lower()
    if '.m3u8' in low or low.startswith('hls+'):
        return 'hls'
    if '.mpd' in low or low.startswith('dash+'):
        return 'dash'
    scheme = scheme_of(text)
    if scheme == 'rtsp':
        return 'rtsp'
    if scheme in ('rtp', 'udp'):
        return 'rtp'
    if scheme == 'srt':
        return 'srt'
    if scheme in HTTP_SCHEMES:
        return 'http'
    if scheme == 'file' or '://' not in text:
        return 'file'
    return 'unknown'
