"""色彩标签判定与 HEVC SPS 解析的回归测试。

172 流的 SPS 原始 transfer_characteristics=18(HLG)，但被一条
preferred_transfer_characteristics=0 的 alternative transfer characteristics
SEI 覆盖成 reserved；这里用真实 extradata 固定住纠偏行为。
"""

from utils.color_tags import (
    analyze_color_tags,
    parse_extradata_bytes,
    parse_extradata_hexdump,
    parse_hevc_sps_color,
)

# 来自 172/184 同源 HEVC 流的 ffprobe -show_data extradata
SPS_172_HEXDUMP = """00000000: 0000 0140 010c 01ff ff01 6000 0003 0090  ...@......`.....
00000010: 0000 0300 0003 00b4 ac0c 0000 0fa0 0001  ................
00000020: 86a1 4000 0000 0142 0101 0160 0000 0300  ..@....B...`....
00000030: 9000 0003 0000 0300 b4a0 01e0 2002 1c59  ............ ..Y
00000040: 6b92 4c9a e59e 02d4 2448 2410 0000 3e80  k.L.....$H$...>.
00000050: 0006 1a80 8000 0000 0144 01e0 76b0 2640  .........D..v.&@
00000060: 00                                       ."""


def test_parse_172_sps_color():
    tags = parse_hevc_sps_color(SPS_172_HEXDUMP)
    assert tags is not None
    assert tags['primaries'] == 'bt2020'
    assert tags['transfer'] == 'hlg'
    assert tags['matrix'] == 'bt2020nc'
    assert tags['full_range'] is False


def test_hexdump_bytes_roundtrip():
    data = parse_extradata_hexdump(SPS_172_HEXDUMP)
    assert data and data.startswith(b'\x00\x00\x01')
    assert parse_extradata_bytes(data)['transfer'] == 'hlg'


def test_172_without_sps_is_suspicious_wcg_not_sdr():
    # mpv 对正常 SDR 也报 sig_peak=0，不能据此降成 SDR（会把 BT.2020 压到 bt.709）
    verdict = analyze_color_tags(
        'bt.2020nc', 'bt.1886', 0.0, 'bt.2020')
    assert verdict.hdr_type == 'WCG'
    assert verdict.base_transfer == 'sdr'
    assert verdict.suspicious is True
    assert verdict.reason_key == 'color_tag_bt2020_sdr_peak0'


def test_172_with_sps_is_hlg():
    tags = parse_hevc_sps_color(SPS_172_HEXDUMP)
    verdict = analyze_color_tags(
        'bt.2020nc', 'bt.1886', 0.0, 'bt.2020', recovered=tags)
    assert verdict.hdr_type == 'HLG'
    assert verdict.base_transfer == 'hlg'
    assert verdict.suspicious is False
    assert verdict.source == 'sps'


def test_184_hlg_unchanged():
    verdict = analyze_color_tags(
        'bt.2020nc', 'hlg', 4.926, 'bt.2020')
    assert verdict.hdr_type == 'HLG'
    assert verdict.base_transfer == 'hlg'
    assert verdict.suspicious is False


def test_genuine_wcg():
    verdict = analyze_color_tags(
        'bt.2020nc', 'bt.1886', 1.0, 'bt.2020')
    assert verdict.hdr_type == 'WCG'
    assert verdict.base_transfer == 'sdr'
    assert verdict.suspicious is False


def test_sps_confirmed_sdr_is_not_suspicious():
    verdict = analyze_color_tags(
        'bt.2020nc', 'bt.1886', 0.0, 'bt.2020',
        recovered={'transfer': 'sdr', 'primaries': 'bt2020'})
    assert verdict.hdr_type == 'WCG'
    assert verdict.source == 'sps'
    assert verdict.suspicious is False


def test_bt2020_sdr_transfer_is_wcg():
    verdict = analyze_color_tags(
        'bt.2020nc', 'bt2020-10', 0.0, 'bt.2020')
    assert verdict.hdr_type == 'WCG'


def test_unknown_transfer_with_peak_falls_back_to_hlg():
    verdict = analyze_color_tags(
        'bt.2020nc', '', 5.0, 'bt.2020')
    assert verdict.hdr_type == 'HLG'
    assert verdict.base_transfer == 'hlg'
    assert verdict.suspicious is True


def test_h264_extradata_returns_none():
    # H.264 SPS（NAL type 7）不是 HEVC，解析器应安全返回 None
    h264 = bytes.fromhex('000000016742001e95a8280f0044fcb80000030008')
    assert parse_extradata_bytes(h264) is None
