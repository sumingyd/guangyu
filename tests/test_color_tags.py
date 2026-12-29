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


def test_172_without_sps_is_hlg_not_sdr():
    # mpv 对正常 SDR 也报 sig_peak=0；这类 BT.2020 + bt.1886 的流本身就是
    # 没写传输特性的 HLG，不能降成 SDR（会把 BT.2020 压到 bt.709、发灰发暗）
    verdict = analyze_color_tags(
        'bt.2020nc', 'bt.1886', 0.0, 'bt.2020')
    assert verdict.hdr_type == 'HLG'
    assert verdict.base_transfer == 'hlg'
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


def test_bt2020_with_sdr_transfer_and_small_peak_is_hlg():
    verdict = analyze_color_tags(
        'bt.2020nc', 'bt.1886', 1.0, 'bt.2020')
    assert verdict.hdr_type == 'HLG'
    assert verdict.base_transfer == 'hlg'
    assert verdict.suspicious is False


def test_sps_confirmed_sdr_is_not_suspicious():
    verdict = analyze_color_tags(
        'bt.2020nc', 'bt.1886', 0.0, 'bt.2020',
        recovered={'transfer': 'sdr', 'primaries': 'bt2020'})
    assert verdict.hdr_type == 'HLG'
    assert verdict.source == 'sps'
    assert verdict.suspicious is False


def test_bt2020_sdr_transfer_is_hlg():
    verdict = analyze_color_tags(
        'bt.2020nc', 'bt2020-10', 0.0, 'bt.2020')
    assert verdict.hdr_type == 'HLG'
    assert verdict.base_transfer == 'hlg'


def test_unknown_transfer_with_peak_falls_back_to_hlg():
    verdict = analyze_color_tags(
        'bt.2020nc', '', 5.0, 'bt.2020')
    assert verdict.hdr_type == 'HLG'
    assert verdict.base_transfer == 'hlg'
    assert verdict.suspicious is True


def test_four_category_verdict_table():
    """只有四类：SDR / HLG / PQ(HDR10) / 杜比视界，没有单独的宽色域类别。"""
    cases = [
        # 矩阵, 传递函数, sig_peak, 原色, 期望类型, 期望基础层
        ('bt.2020nc', 'bt.1886', 0.0, 'bt.2020', 'HLG', 'hlg'),
        ('bt.2020nc', '', 0.0, 'bt.2020', 'HLG', 'hlg'),
        ('bt.2020nc', 'bt2020-10', 0.0, 'bt.2020', 'HLG', 'hlg'),
        ('bt.2020nc', 'pq', 1000.0, 'bt.2020', 'HDR10', 'pq'),
        ('bt.2020nc', 'smpte2084', 5.0, 'bt.2020', 'HDR10', 'pq'),
        ('bt.2020nc', 'hlg', 4.926, 'bt.2020', 'HLG', 'hlg'),
        ('bt.2020nc', 'arib-std-b67', 0.0, 'bt.2020', 'HLG', 'hlg'),
        ('bt.709', 'bt.1886', 0.0, 'bt.709', 'SDR', 'sdr'),
        ('dolbyvision', 'pq', 0.0, 'bt.2020', 'DV', 'pq'),
    ]
    for cm, gamma, peak, prim, hdr_type, base in cases:
        verdict = analyze_color_tags(cm, gamma, peak, prim)
        assert verdict.hdr_type == hdr_type, (cm, gamma, peak, prim)
        assert verdict.base_transfer == base, (cm, gamma, peak, prim)
        assert verdict.hdr_type in ('SDR', 'HLG', 'HDR10', 'DV')


def test_h264_extradata_returns_none():
    # H.264 SPS（NAL type 7）不是 HEVC，解析器应安全返回 None
    h264 = bytes.fromhex('000000016742001e95a8280f0044fcb80000030008')
    assert parse_extradata_bytes(h264) is None


# ==================== HLG 自动推断 ====================

from utils.color_tags import (  # noqa: E402
    HLG_INFER_AUTO,
    HLG_INFER_COMPAT,
    HLG_INFER_NEVER,
    IPTV_HLG,
    IPTV_HLG_ASSUMED_PEAK,
    IPTV_HLG_SDR_WHITE,
    analyze_color_tags,
    bit_depth_from_pixfmt,
    hlg_infer_applies,
    infer_hlg,
    mark_iptv_hlg,
    normalize_hlg_infer_mode,
    normalize_matrix,
    resolve_hlg_infer_mode,
    transfer_declared,
)


def test_bit_depth_from_pixfmt():
    assert bit_depth_from_pixfmt('yuv420p10') == 10
    assert bit_depth_from_pixfmt('p010') == 10
    assert bit_depth_from_pixfmt('yuv420p10le') == 10
    assert bit_depth_from_pixfmt('nv12') == 8
    assert bit_depth_from_pixfmt('yuv420p') == 8
    assert bit_depth_from_pixfmt('') == 0
    # 认不出的格式不猜位深
    assert bit_depth_from_pixfmt('unknown-fmt') == 0


def test_normalize_matrix_split_ncl_and_cl():
    assert normalize_matrix('bt.2020nc') == 'bt2020nc'
    assert normalize_matrix('bt.2020ncl') == 'bt2020nc'
    assert normalize_matrix('bt.2020c') == 'bt2020c'
    assert normalize_matrix('bt.709') == 'bt709'


def test_infer_hlg_hits_when_all_four_conditions_hold():
    result = infer_hlg('bt2020', 'bt.2020nc', 'unknown', 10)
    assert result.hit is True
    assert result.tier == HLG_INFER_AUTO
    assert result.bit_depth == 10
    assert result.reason_key == 'color_tag_hlg_inferred_10bit'


def test_infer_hlg_requires_each_condition():
    # 原色不是 BT.2020
    assert infer_hlg('bt709', 'bt.2020nc', 'unknown', 10).hit is False
    # 矩阵不是 BT.2020 NCL
    assert infer_hlg('bt2020', 'bt709', 'unknown', 10).hit is False
    assert infer_hlg('bt2020', 'bt.2020c', 'unknown', 10).hit is False
    # 传递函数已声明（PQ/HLG）不再是“缺失”
    assert infer_hlg('bt2020', 'bt2020nc', 'pq', 10).hit is False
    assert infer_hlg('bt2020', 'bt2020nc', 'hlg', 10).hit is False
    # 位深不足 8 位不推断
    assert infer_hlg('bt2020', 'bt2020nc', 'unknown', 0).hit is False


def test_infer_hlg_treats_bt2020_sdr_transfer_as_missing():
    # 运营商流常见的 bt2020-10/12 只是容器默认值，不能当成真实声明
    for transfer in ('bt2020-10', 'bt2020-12', 'bt.2020-10', 'bt2100-12'):
        result = infer_hlg('bt2020', 'bt2020nc', transfer, 10)
        assert result.hit is True, transfer
        assert result.tier == HLG_INFER_AUTO
    assert infer_hlg('bt2020', 'bt2020nc', 'bt2020-10', 10, declared=True).hit is False


def test_infer_hlg_sdr_fallback_transfer_counts_as_missing():
    # VUI 缺失时播放器会落到 bt.1886，这种回退值要算“缺失”
    result = infer_hlg('bt2020', 'bt2020nc', 'bt1886', 10)
    assert result.hit is True
    assert result.tier == HLG_INFER_AUTO


def test_infer_hlg_8bit_goes_to_compat_tier():
    result = infer_hlg('bt2020', 'bt2020nc', 'unknown', 8)
    assert result.hit is True
    assert result.tier == HLG_INFER_COMPAT
    assert result.reason_key == 'color_tag_hlg_inferred_8bit'
    assert '色带' in result.reason_text


def test_infer_hlg_respects_declared_transfer():
    # SPS 明确写过传递函数时不允许推断
    assert infer_hlg('bt2020', 'bt2020nc', 'bt1886', 10, declared=True).hit is False


def test_transfer_declared_only_accepts_pq_hlg_and_explicit_bt709():
    assert transfer_declared('pq') is True
    assert transfer_declared('smpte2084') is True
    assert transfer_declared('hlg') is True
    assert transfer_declared('arib-std-b67') is True
    assert transfer_declared('bt709') is True
    assert transfer_declared('bt.709') is True
    # 回退值与容器默认值都不算声明
    assert transfer_declared('') is False
    assert transfer_declared('unknown') is False
    assert transfer_declared('bt1886') is False
    assert transfer_declared('bt2020-10') is False
    assert transfer_declared('bt2020-12') is False


def test_mark_iptv_hlg_rewrites_verdict_as_separate_category():
    base = analyze_color_tags('bt2020nc', 'bt2020-10', 0, 'bt2020')
    assert base.hdr_type == 'HLG'
    result = infer_hlg(base.primaries, 'bt2020nc', base.transfer, 10)
    verdict = mark_iptv_hlg(base, result)
    assert verdict.hdr_type == IPTV_HLG
    assert verdict.display_type == 'HLG'
    assert verdict.base_transfer == 'hlg'
    assert verdict.source == 'inferred'
    assert verdict.inferred is True
    assert verdict.suspicious is False
    assert verdict.reason_key == 'color_tag_hlg_inferred_10bit'
    # 固定假设不能被改动，渲染侧直接引用这两个常量
    assert IPTV_HLG_ASSUMED_PEAK == 1000
    assert IPTV_HLG_SDR_WHITE == 100


def test_hlg_infer_mode_gating():
    auto_tier = infer_hlg('bt2020', 'bt2020nc', 'unknown', 10)
    compat = infer_hlg('bt2020', 'bt2020nc', 'unknown', 8)
    assert hlg_infer_applies(HLG_INFER_NEVER, auto_tier) is False
    assert hlg_infer_applies(HLG_INFER_AUTO, auto_tier) is True
    assert hlg_infer_applies(HLG_INFER_COMPAT, auto_tier) is True
    # 8 位近似只在兼容档生效
    assert hlg_infer_applies(HLG_INFER_AUTO, compat) is False
    assert hlg_infer_applies(HLG_INFER_COMPAT, compat) is True
    assert hlg_infer_applies(HLG_INFER_NEVER, compat) is False


def test_hlg_infer_mode_resolution_and_normalization():
    # 默认“自动”；旧值 off/strict/on 一律归到自动，不给用户留失效的旧档位
    assert normalize_hlg_infer_mode('') == HLG_INFER_AUTO
    assert normalize_hlg_infer_mode('off') == HLG_INFER_AUTO
    assert normalize_hlg_infer_mode('strict') == HLG_INFER_AUTO
    assert normalize_hlg_infer_mode('On') == HLG_INFER_AUTO
    assert normalize_hlg_infer_mode('compat') == HLG_INFER_COMPAT
    assert normalize_hlg_infer_mode('8bit') == HLG_INFER_COMPAT
    assert normalize_hlg_infer_mode('never') == HLG_INFER_NEVER
    assert resolve_hlg_infer_mode('auto') == HLG_INFER_AUTO
    assert resolve_hlg_infer_mode('auto', 'compat') == HLG_INFER_COMPAT
    assert resolve_hlg_infer_mode('never', 'inherit') == HLG_INFER_NEVER
    assert resolve_hlg_infer_mode('auto', '') == HLG_INFER_AUTO
