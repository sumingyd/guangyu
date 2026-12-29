"""离屏探针契约的回归测试。

这里只测「三端必须一致」的部分：字段派生、三档判定、写回字段、桥接 JSON 解析。
真实拉流的黑盒行为由探针实现自己测（桌面 libmpv / 安卓 MediaExtractor），
单测不联网。
"""
import json

from services import android_probe_service, probe_contract as contract
from services.validity_tiers import INVALID, SUSPECTED, VALID


def test_outcome_to_tier_is_single_source():
    assert contract.tier_for(contract.OK) == VALID
    assert contract.tier_for(contract.NO_MEDIA) == SUSPECTED
    assert contract.tier_for(contract.UNSUPPORTED) == SUSPECTED
    assert contract.tier_for(contract.UNREACHABLE) == INVALID
    assert contract.tier_for(contract.TIMEOUT) == INVALID
    # 跳过类结论不改动频道原值
    assert contract.tier_for(contract.CANCELLED) is None
    assert contract.tier_for(contract.UNAVAILABLE) is None
    assert contract.is_skip(contract.CANCELLED)
    assert not contract.is_skip(contract.NO_MEDIA)


def test_make_result_derives_display_fields():
    result = contract.make_result(
        'http://a/x.ts', contract.OK, engine='android',
        width=1920, height=1080, frame_rate=50.0,
        video_codec='video/avc', audio_codec='audio/mp4a-latm',
        sample_rate=48000, audio_channels=2, container='mpegts',
    )
    assert result['ok'] is True
    assert result['resolution'] == '1920x1080'
    assert result['resolution_label'] == '1080P'
    assert result['codec'] == 'H.264'
    assert result['container'] == 'TS'
    assert result['media_summary'] == '1080P 50FPS H.264 AAC 2ch/48kHz'
    assert result['failure_type'] is None


def test_resolution_label_matches_android_thresholds():
    assert contract.resolution_label(3840, 2160) == '4K'
    assert contract.resolution_label(1920, 1080) == '1080P'
    assert contract.resolution_label(1280, 720) == '720P'
    assert contract.resolution_label(720, 576) == '576P'
    assert contract.resolution_label(0, 0) == ''


def test_to_validate_result_skips_instead_of_judging():
    probe = contract.make_result('http://a/x.ts', contract.CANCELLED,
                                 engine='libmpv', error='并发数超限（本轮跳过）',
                                 failure_type='concurrency_limit')
    result = contract.to_validate_result(probe, service_name='CCTV1')
    assert result['skipped'] is True
    assert result['validity'] is None
    assert result['valid'] is False
    assert result['service_name'] == 'CCTV1'
    assert result['error_type'] == 'concurrency_limit'


def test_to_validate_result_ok_carries_all_fields():
    probe = contract.make_result(
        'http://a/x.ts', contract.OK, engine='libmpv',
        width=1280, height=720, frame_rate=25.0, video_codec='h264',
        audio_codec='aac', sample_rate=44100, audio_channels=6,
        bitrate=3_000_000, container='mpegts', elapsed_ms=210,
    )
    result = contract.to_validate_result(probe, service_name='CCTV1',
                                         hdr_type='SDR')
    assert result['validity'] == VALID and result['valid'] is True
    assert result['latency'] == 210
    assert result['bitrate'] == 3_000_000
    assert result['frame_rate'] == 25.0
    assert result['audio_channels'] == 6
    assert result['hdr_type'] == 'SDR'
    patch = contract.channel_patch(result)
    assert patch['resolution'] == '1280x720'
    assert patch['resolution_label'] == '720P'
    assert patch['codec'] == 'H.264'
    # 空值不写回，避免把已有数据清掉
    empty = contract.to_validate_result(
        contract.make_result('http://a/x.ts', contract.NO_MEDIA))
    assert 'resolution' not in contract.channel_patch(empty)


def test_android_bridge_json_parses_into_contract(monkeypatch):
    """桥回传的 JSON 字段名必须能直接喂给契约（三端同一套 snake_case）。"""
    payload = {
        'url': 'http://a/x.ts',
        'engine': 'android',
        'outcome': 'ok',
        'width': 1920,
        'height': 1080,
        'frame_rate': 50.0,
        'video_codec': 'video/hevc',
        'audio_codec': 'audio/mp4a-latm',
        'sample_rate': 48000,
        'audio_channels': 2,
        'bitrate': 8_000_000,
        'container': 'TS',
        'elapsed_ms': 96,
        'first_frame_ms': 140,
        'has_frame': True,
        'degraded': False,
        'failure_type': '',
        'error': '',
    }

    class _Bridge:
        @staticmethod
        def probeBlocking(url, max_edge, timeout_ms):
            return json.dumps(payload)

    monkeypatch.setattr(android_probe_service, '_get_bridge', lambda: _Bridge)
    result = android_probe_service.probe_stream('http://a/x.ts', timeout=8)
    assert result['outcome'] == contract.OK
    assert result['codec'] == 'H.265'
    assert result['media_summary'] == '1080P 50FPS H.265 AAC 2ch/48kHz'
    assert result['has_frame'] is True
    assert result['elapsed_ms'] == 96
    assert contract.tier_for(result['outcome']) == VALID


def test_android_probe_unavailable_is_skip(monkeypatch):
    monkeypatch.setattr(android_probe_service, '_get_bridge', lambda: None)
    result = android_probe_service.probe_stream('http://a/x.ts')
    assert result['outcome'] == contract.UNAVAILABLE
    validate = android_probe_service.AndroidProbeValidator().validate_stream(
        'http://a/x.ts', timeout=5)
    assert validate['skipped'] is True
    assert validate['validity'] is None
