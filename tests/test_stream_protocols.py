"""R5：协议白名单收敛到 services.stream_protocols 后，判定结果保持不变。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.stream_protocols import (  # noqa: E402
    PROXYABLE_SCHEMES,
    ROUTABLE_SCHEMES,
    VALIDATABLE_SCHEMES,
    classify_stream_url,
    is_http_url,
    is_network_stream_url,
    is_proxyable_stream_url,
    is_routable_stream_url,
    is_validatable_stream_url,
)


def test_scheme_sets_keep_historical_scope():
    # 校验侧保持原来的 5 种协议，rtmp/srt 仍返回“跳过”
    assert VALIDATABLE_SCHEMES == {'http', 'https', 'rtsp', 'rtp', 'udp'}
    # 路由白名单与历史一致
    assert ROUTABLE_SCHEMES == {'http', 'https', 'rtsp', 'rtmp', 'rtp', 'udp', 'srt'}
    # 只有 HTTP/HTTPS 能走流代理
    assert PROXYABLE_SCHEMES == {'http', 'https'}


def test_protocol_predicates_keep_existing_allow_deny():
    assert is_validatable_stream_url('http://example.com/a.m3u8') is True
    assert is_validatable_stream_url('rtsp://example.com/live') is True
    assert is_validatable_stream_url('rtmp://example.com/live') is False
    assert is_validatable_stream_url('srt://example.com:9000') is False

    assert is_routable_stream_url('rtmp://example.com/live') is True
    assert is_routable_stream_url('srt://example.com:9000') is True
    assert is_routable_stream_url('file:///tmp/a.m3u8') is False

    assert is_proxyable_stream_url('https://example.com/a') is True
    assert is_proxyable_stream_url('rtsp://example.com/live') is False
    assert is_http_url('HTTP://example.com/a') is True
    assert is_http_url('rtsp://example.com/live') is False

    # 缺少 :// 的写法不被当作协议 URL（与旧的 startswith 判定一致）
    assert is_network_stream_url('http:foo') is False
    assert is_validatable_stream_url('http:foo') is False


def test_network_playback_scope_unchanged():
    assert is_network_stream_url('http://example.com/a') is True
    assert is_network_stream_url('rtmp://example.com/a') is True
    assert is_network_stream_url('rtsp://example.com/a') is True
    assert is_network_stream_url('rtp://239.0.0.1:1234') is True
    assert is_network_stream_url('udp://239.0.0.1:1234') is True
    # srt 在播放器的“网络流”判定里本来就不包含
    assert is_network_stream_url('srt://example.com:9000') is False


def test_classify_stream_url_matches_player_labels():
    cases = {
        'http://example.com/live.m3u8': 'hls',
        'https://example.com/live.mpd': 'dash',
        'rtsp://example.com/live': 'rtsp',
        'rtp://239.0.0.1:1234': 'rtp',
        'udp://239.0.0.1:1234': 'rtp',
        'srt://example.com:9000': 'srt',
        'https://example.com/live.ts': 'http',
        'file:///tmp/a.ts': 'file',
        'C:\\media\\a.ts': 'file',
        'ftp://example.com/a.ts': 'unknown',
    }
    for url, expected in cases.items():
        assert classify_stream_url(url) == expected, url

    from services.mpv_playback import MpvPlayback

    labels = {
        'http://example.com/live.m3u8': 'HLS',
        'https://example.com/live.mpd': 'DASH',
        'rtsp://example.com/live': 'RTSP',
        'rtp://239.0.0.1:1234': 'RTP/UDP',
        'udp://239.0.0.1:1234': 'RTP/UDP',
        'srt://example.com:9000': 'SRT',
        'https://example.com/live.ts': 'HTTP',
    }
    for url, expected in labels.items():
        assert MpvPlayback._guess_protocol(object(), url) == expected, url
