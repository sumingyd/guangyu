"""片源色彩标签解析与判定（PC / Android 共用同一套规则）。

判定输入优先使用解码器/容器报出的原色、传递函数、矩阵和 sig-peak；
当传输特性明显无效（reserved / unknown / 被 SEI 覆盖成 SDR）时，允许用
HEVC SPS 的原始 VUI 值纠偏——真实片源里 SPS 往往仍保留正确值，
只是被一条无效的 alternative transfer characteristics SEI 覆盖了。

本模块不依赖 Qt / mpv / ffmpeg，方便单测和 Android 侧对照实现。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# 归一化后的传递函数
TRANSFER_PQ = 'pq'
TRANSFER_HLG = 'hlg'
TRANSFER_SDR = 'sdr'
TRANSFER_BT2020_SDR = 'bt2020-sdr'
TRANSFER_UNKNOWN = 'unknown'

# 可疑原因（UI 用 i18n key + 中文兜底文案）
REASON_BT2020_SDR_PEAK0 = 'color_tag_bt2020_sdr_peak0'
REASON_BT2020_UNKNOWN_PEAK = 'color_tag_bt2020_unknown_peak'
REASON_BT2020_MATRIX_MISMATCH = 'color_tag_bt2020_matrix_mismatch'

# HLG 自动推断（默认关闭）：传递函数没声明时，只有“原色/矩阵都是 BT.2020 且
# 位深足够”这一组标签才敢按 HLG 处理，其余一律不动。
HLG_INFER_OFF = 'off'
HLG_INFER_STRICT = 'strict'
HLG_INFER_COMPAT = 'compat'
HLG_INFER_MODES = (HLG_INFER_OFF, HLG_INFER_STRICT, HLG_INFER_COMPAT)
HLG_INFER_INHERIT = 'inherit'

REASON_HLG_INFER_10BIT = 'color_tag_hlg_inferred_10bit'
REASON_HLG_INFER_8BIT = 'color_tag_hlg_inferred_8bit'

_REASON_TEXT = {
    REASON_BT2020_SDR_PEAK0: 'BT.2020 原色配 SDR 传递函数且峰值为 0，标签可疑，按 WCG 保留 BT.2020',
    REASON_BT2020_UNKNOWN_PEAK: 'BT.2020 原色缺少有效传递函数但峰值大于 1，按 HLG 兜底',
    REASON_BT2020_MATRIX_MISMATCH: 'BT.2020 矩阵与原色不一致，标签可疑',
    REASON_HLG_INFER_10BIT: '传递函数缺失但原色/矩阵为 BT.2020 且位深大于 8，已按 HLG 推断处理',
    REASON_HLG_INFER_8BIT: ('传递函数缺失，原色/矩阵为 BT.2020 但已被转成 8 位；'
                            '按 HLG 近似处理，暗部可能有轻微色带'),
}


@dataclass(frozen=True)
class ColorVerdict:
    """一次色彩判定的结果。"""

    hdr_type: str            # DV / HDR10 / HLG / WCG / SDR
    base_transfer: str       # pq / hlg / sdr，渲染分支直接用它，避免再按 gamma 猜
    suspicious: bool
    reason_key: str
    transfer: str            # 归一化后的传递函数
    primaries: str           # 归一化后的原色
    source: str              # tags / sps
    raw_transfer: str        # 原始标签，便于日志排查
    # 该判定是否来自“HLG 自动推断”（片源没有声明传递函数时的推测，不是片源元数据）
    inferred: bool = False

    @property
    def reason_text(self) -> str:
        return _REASON_TEXT.get(self.reason_key, '')


def normalize_primaries(value: str) -> str:
    text = (value or '').strip().lower()
    if not text:
        return TRANSFER_UNKNOWN
    if 'bt.2020' in text or 'bt2020' in text or 'bt.2100' in text or 'bt2100' in text:
        return 'bt2020'
    if 'bt.709' in text or 'bt709' in text:
        return 'bt709'
    if 'display-p3' in text or 'p3' in text:
        return 'p3'
    return text


def normalize_transfer(value) -> str:
    text = str(value or '').strip().lower()
    if not text:
        return TRANSFER_UNKNOWN
    if text in ('16', 'pq', 'smpte2084', 'st2084', 'smpte-st-2084'):
        return TRANSFER_PQ
    if text in ('18', 'hlg', 'arib-std-b67', 'arib_std_b67'):
        return TRANSFER_HLG
    if text in ('14', '15', 'bt2020-10', 'bt2020-12', 'bt.2020-10', 'bt.2020-12',
                'bt2100-10', 'bt2100-12'):
        return TRANSFER_BT2020_SDR
    if text in ('1', '4', '5', '6', '7', '8', '13', 'bt709', 'bt.709',
                'bt1886', 'bt.1886', 'srgb', 'gamma22', 'gamma28',
                'iec61966-2-1', 'sdr'):
        return TRANSFER_SDR
    if text == 'bt2020-sdr':
        return TRANSFER_BT2020_SDR
    if text in ('0', '2', '3', 'reserved', 'unknown', 'unspecified', 'auto'):
        return TRANSFER_UNKNOWN
    if 'pq' in text or 'smpte2084' in text:
        return TRANSFER_PQ
    if 'hlg' in text or 'arib-std-b67' in text:
        return TRANSFER_HLG
    if 'bt.2020' in text or 'bt2020' in text or 'bt.2100' in text:
        return TRANSFER_BT2020_SDR
    if 'bt.1886' in text or 'bt.709' in text or 'srgb' in text:
        return TRANSFER_SDR
    return TRANSFER_UNKNOWN


def analyze_color_tags(
    colormatrix: str,
    gamma: str,
    sig_peak,
    primaries: str,
    recovered: dict | None = None,
) -> ColorVerdict:
    """统一判定 SDR / WCG / HLG / HDR10 / DV。

    recovered 为 SPS 解析结果（parse_hevc_sps_color 的返回值）。只有在当前
    传递函数为 SDR/未知、且 SPS 明确是 PQ/HLG 时才采用 SPS，避免把正常
    SDR 片源误改成 HDR。
    """
    cm = (colormatrix or '').strip().lower()
    prim = normalize_primaries(primaries)
    transfer = normalize_transfer(gamma)
    raw_transfer = (gamma or '').strip()
    source = 'tags'

    cm_bt2020 = ('bt.2020' in cm or 'bt2020' in cm or 'bt.2100' in cm or
                 'bt2100' in cm)
    is_bt2020 = cm_bt2020 or prim == 'bt2020'

    confirmed_sdr = False
    if recovered:
        recovered_transfer = normalize_transfer(recovered.get('transfer'))
        recovered_prim = normalize_primaries(recovered.get('primaries'))
        if (recovered_transfer in (TRANSFER_PQ, TRANSFER_HLG,
                                   TRANSFER_BT2020_SDR, TRANSFER_SDR)
                and transfer in (TRANSFER_SDR, TRANSFER_UNKNOWN)
                and (is_bt2020 or recovered_prim == 'bt2020')):
            transfer = recovered_transfer
            source = 'sps'
            # SPS 明确写了 SDR / BT.2020-SDR，说明不是被 SEI 覆盖坏的 HDR，
            # 不再标记为可疑。
            confirmed_sdr = recovered_transfer in (TRANSFER_SDR,
                                                   TRANSFER_BT2020_SDR)

    try:
        peak = float(sig_peak or 0)
    except (TypeError, ValueError):
        peak = 0.0

    is_dv = 'dolbyvision' in cm or 'dovi' in cm
    if is_dv:
        base = TRANSFER_HLG if transfer == TRANSFER_HLG else TRANSFER_PQ
        return ColorVerdict('DV', base, False, '', transfer, prim, source, raw_transfer)

    if transfer == TRANSFER_PQ:
        return ColorVerdict('HDR10', TRANSFER_PQ, False, '', transfer, prim, source,
                            raw_transfer)
    if transfer == TRANSFER_HLG:
        return ColorVerdict('HLG', TRANSFER_HLG, False, '', transfer, prim, source,
                            raw_transfer)

    if is_bt2020:
        # BT.2020 原色 + 显式 SDR/未知传递函数 + 峰值 0：mpv 对 SDR 片源
        # 本来就会报 sig_peak=0，所以这组标签既可能是正常 WCG SDR，也可能是
        # 被 SEI 覆盖坏的 HLG。不能直接降成 SDR（会把 BT.2020 压到 bt.709），
        # 先按可疑 WCG 保留广色域；拿到 SPS 原始描述后再升级为 HLG/PQ。
        if transfer in (TRANSFER_SDR, TRANSFER_UNKNOWN) and peak <= 0:
            reason = REASON_BT2020_SDR_PEAK0
            return ColorVerdict('WCG', TRANSFER_SDR, not confirmed_sdr, reason,
                                transfer, prim, source, raw_transfer)
        if peak <= 1.0:
            return ColorVerdict('WCG', TRANSFER_SDR, False, '', transfer, prim,
                                source, raw_transfer)
        # 传递函数缺失但峰值 > 1：按 HLG 兜底，并且渲染分支也按 HLG 走，
        # 不再出现“显示 HLG、实际按 SDR 渲染”的不一致。
        return ColorVerdict('HLG', TRANSFER_HLG, True, REASON_BT2020_UNKNOWN_PEAK,
                            transfer, prim, source, raw_transfer)

    return ColorVerdict('SDR', TRANSFER_SDR, False, '', transfer, prim, source,
                        raw_transfer)


# ==================== HLG 自动推断 ====================

# 像素格式 → 位深。mpv 的 video-format 常用 mpv 自己的命名（yuv420p10 / p010），
# 这里只做保守映射：认不出来的格式返回 0，交给调用方按“未知位深”处理。
_PIXFMT_DEPTH = {
    'nv12': 8, 'nv21': 8, 'yuv420p': 8, 'yuv422p': 8, 'yuv444p': 8,
    'yuvj420p': 8, 'yuvj422p': 8, 'yuvj444p': 8,
    'p010': 10, 'p016': 16, 'p210': 10, 'p410': 10,
    'gray': 8, 'gray8': 8, 'gray10': 10,
}

_DEPTH_SUFFIX_RE = re.compile(r'(?:p|yuv|gbr|rgb|bgr)?(9|10|12|14|16)(?:le|be)?$')


def bit_depth_from_pixfmt(pixel_format) -> int:
    """从解码后的像素格式推断位深；认不出返回 0（不猜）。"""
    text = str(pixel_format or '').strip().lower()
    if not text:
        return 0
    if text in _PIXFMT_DEPTH:
        return _PIXFMT_DEPTH[text]
    match = _DEPTH_SUFFIX_RE.search(text)
    if match:
        return int(match.group(1))
    # 常见 8 位平面/打包格式没有位深后缀，明确按 8 位返回
    if re.match(r'^(yuv|nv|uyvy|yuyv|yvyu|rgb|bgr|gray)', text):
        return 8
    return 0


def normalize_matrix(value) -> str:
    """矩阵归一化：BT.2020 NCL / CL 与 BT.709 分开判断。"""
    text = (str(value or '').strip().lower()
            .replace('.', '').replace('-', '').replace('_', ''))
    if not text:
        return TRANSFER_UNKNOWN
    if 'bt2020nc' in text or 'bt2020ncl' in text:
        return 'bt2020nc'
    if 'bt2020c' in text or 'bt2020cl' in text:
        return 'bt2020c'
    if 'bt2100' in text or 'bt2020' in text:
        # mpv 只写 bt.2020 时按非恒定亮度（NCL）理解，这也是 VUI 里最常用的值
        return 'bt2020nc'
    if 'bt709' in text:
        return 'bt709'
    return text


@dataclass(frozen=True)
class HlgInferResult:
    """HLG 推断结果：hit 为 False 时其余字段无意义。"""

    hit: bool
    tier: str        # '' / strict（>8bit）/ compat（8bit 近似）
    bit_depth: int
    reason_key: str

    @property
    def reason_text(self) -> str:
        return _REASON_TEXT.get(self.reason_key, '')


_MISS = HlgInferResult(False, '', 0, '')


def infer_hlg(primaries, colormatrix, transfer, bit_depth,
              *, declared: bool = False) -> HlgInferResult:
    """按四个条件推断 HLG：传递函数缺失 + BT.2020 原色 + BT.2020 NCL + 位深。

    四个条件同时成立才返回 hit；``declared`` 为 True 表示片源明确声明过传递
    函数（例如 SPS 里写了 bt.1886），此时不再推断，避免把正常 SDR 片源改成 HDR。

    位深 8 位（运营商转成 NV12/YUV420P 的流）单独给 ``compat`` 档：只是近似，
    暗部可能有轻微色带，必须由调用方在提示里说明。
    """
    if declared:
        return _MISS
    try:
        depth = int(bit_depth or 0)
    except (TypeError, ValueError):
        depth = 0
    if normalize_primaries(primaries) != 'bt2020':
        return HlgInferResult(False, '', depth, '')
    if normalize_matrix(colormatrix) != 'bt2020nc':
        return HlgInferResult(False, '', depth, '')
    # 传递函数“缺失”有两种表现：完全没给（unknown/空），或直接落到了 SDR 回退值
    # （bt.1886 / gamma2.2）。显式声明成 bt2020-10/12 的 SDR 不算缺失。
    if normalize_transfer(transfer) not in (TRANSFER_UNKNOWN, TRANSFER_SDR):
        return HlgInferResult(False, '', depth, '')
    if depth > 8:
        return HlgInferResult(True, HLG_INFER_STRICT, depth, REASON_HLG_INFER_10BIT)
    if depth == 8:
        return HlgInferResult(True, HLG_INFER_COMPAT, depth, REASON_HLG_INFER_8BIT)
    return HlgInferResult(False, '', depth, '')


def normalize_hlg_infer_mode(mode) -> str:
    value = str(mode or '').strip().lower()
    if value in HLG_INFER_MODES:
        return value
    # 兼容布尔写法（老配置/命令行只写 on/off 时按严格档处理）
    if value in ('on', '1', 'true', 'yes'):
        return HLG_INFER_STRICT
    return HLG_INFER_OFF


def resolve_hlg_infer_mode(global_mode, per_url_mode=None) -> str:
    """全局默认 + 单频道覆盖；单频道 ``inherit``/空表示跟随全局。"""
    per_url = str(per_url_mode or '').strip().lower()
    if per_url and per_url != HLG_INFER_INHERIT:
        return normalize_hlg_infer_mode(per_url)
    return normalize_hlg_infer_mode(global_mode)


def hlg_infer_applies(mode, result: HlgInferResult) -> bool:
    """当前档位是否应该对这次推断结果生效。"""
    if not result.hit:
        return False
    mode = normalize_hlg_infer_mode(mode)
    if mode == HLG_INFER_COMPAT:
        return True
    if mode == HLG_INFER_STRICT:
        return result.tier == HLG_INFER_STRICT
    return False


# ==================== HEVC SPS 解析 ====================


class _BitReader:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0
        self.bits = len(data) * 8

    def read(self, count: int) -> int:
        if count < 0 or self.pos + count > self.bits:
            raise ValueError('read past end')
        value = 0
        for _ in range(count):
            byte = self.data[self.pos >> 3]
            bit = (byte >> (7 - (self.pos & 7))) & 1
            value = (value << 1) | bit
            self.pos += 1
        return value

    def skip(self, count: int) -> None:
        if count < 0 or self.pos + count > self.bits:
            raise ValueError('skip past end')
        self.pos += count

    def ue(self) -> int:
        zeros = 0
        while self.read(1) == 0:
            zeros += 1
            if zeros > 32:
                raise ValueError('bad ue')
        return (1 << zeros) - 1 + (self.read(zeros) if zeros else 0)

    def se(self) -> int:
        value = self.ue()
        return (value + 1) // 2 if value % 2 else -(value // 2)


def _strip_emulation_prevention(data: bytes) -> bytes:
    out = bytearray()
    zeros = 0
    for byte in data:
        if zeros >= 2 and byte == 0x03:
            zeros = 0
            continue
        out.append(byte)
        zeros = zeros + 1 if byte == 0 else 0
    return bytes(out)


def _iter_annexb_nals(data: bytes):
    i = 0
    size = len(data)
    while i + 3 <= size:
        if data[i:i + 3] == b'\x00\x00\x01':
            start = i + 3
        elif data[i:i + 4] == b'\x00\x00\x00\x01':
            start = i + 4
        else:
            i += 1
            continue
        j = start
        while j + 3 <= size:
            if data[j:j + 3] == b'\x00\x00\x01' or data[j:j + 4] == b'\x00\x00\x00\x01':
                break
            j += 1
        yield data[start:j]
        i = j


def _iter_hvcc_nals(data: bytes):
    """hvcC（MP4 extradata）里的 SPS/PPS。"""
    if len(data) < 23 or data[0] != 1:
        return
    num_arrays = data[22]
    pos = 23
    for _ in range(num_arrays):
        if pos + 3 > len(data):
            return
        nal_type = data[pos] & 0x3f
        num_nalus = (data[pos + 1] << 8) | data[pos + 2]
        pos += 3
        for _ in range(num_nalus):
            if pos + 2 > len(data):
                return
            length = (data[pos] << 8) | data[pos + 1]
            pos += 2
            if pos + length > len(data):
                return
            nal = data[pos:pos + length]
            pos += length
            if nal_type == 33:
                yield nal


def _skip_profile_tier_level(br: _BitReader, max_sub_layers_minus1: int) -> None:
    br.skip(2)   # general_profile_space
    br.skip(1)   # general_tier_flag
    br.skip(5)   # general_profile_idc
    br.skip(32)  # general_profile_compatibility_flags
    br.skip(1)   # general_progressive_source_flag
    br.skip(1)   # general_interlaced_source_flag
    br.skip(1)   # general_non_packed_constraint_flag
    br.skip(1)   # general_frame_only_constraint_flag
    br.skip(44)  # general_reserved_zero_44bits
    br.skip(8)   # general_level_idc

    profile_present = [0] * max_sub_layers_minus1
    level_present = [0] * max_sub_layers_minus1
    for i in range(max_sub_layers_minus1):
        profile_present[i] = br.read(1)
        level_present[i] = br.read(1)
    if max_sub_layers_minus1 > 0:
        for _ in range(max_sub_layers_minus1, 8):
            br.skip(2)  # reserved_zero_2bits
    for i in range(max_sub_layers_minus1):
        if profile_present[i]:
            br.skip(2 + 1 + 5 + 32 + 1 + 1 + 1 + 1 + 44)
        if level_present[i]:
            br.skip(8)


def _skip_scaling_list(br: _BitReader) -> None:
    for size_id in range(4):
        matrix_count = 2 if size_id == 3 else 6
        for _ in range(matrix_count):
            if br.read(1):
                coef_num = 64 if size_id == 2 else min(64, 1 << (4 + (size_id << 1)))
                if size_id > 1:
                    br.se()
                for _ in range(coef_num):
                    br.se()
            else:
                br.ue()


def _skip_short_term_ref_pic_sets(br: _BitReader, count: int) -> None:
    num_delta_pocs = []
    for idx in range(count):
        inter_pred = br.read(1) if idx != 0 else 0
        if inter_pred:
            if idx == count:
                br.ue()  # delta_idx_minus1
            br.skip(1)   # delta_rps_sign
            br.ue()      # abs_delta_rps_minus1
            ref_idx = idx - 1
            ref_count = num_delta_pocs[ref_idx] if 0 <= ref_idx < len(num_delta_pocs) else 0
            kept = 0
            for _ in range(ref_count + 1):
                used = br.read(1)
                if not used:
                    br.read(1)  # use_delta_flag
                else:
                    kept += 1
            num_delta_pocs.append(kept)
        else:
            neg = br.ue()
            pos = br.ue()
            for _ in range(neg):
                br.ue()      # delta_poc_s0_minus1
                br.skip(1)   # used_by_curr_pic_s0_flag
            for _ in range(pos):
                br.ue()      # delta_poc_s1_minus1
                br.skip(1)   # used_by_curr_pic_s1_flag
            num_delta_pocs.append(neg + pos)


def _sps_color_from_nal(nal: bytes) -> dict | None:
    if len(nal) < 3:
        return None
    nal_type = (nal[0] >> 1) & 0x3f
    if nal_type != 33:
        return None
    rbsp = _strip_emulation_prevention(nal[2:])
    br = _BitReader(rbsp)

    br.read(4)  # sps_video_parameter_set_id
    max_sub_layers_minus1 = br.read(3)
    br.skip(1)  # sps_temporal_id_nesting_flag
    _skip_profile_tier_level(br, max_sub_layers_minus1)

    br.ue()  # sps_seq_parameter_set_id
    chroma_format_idc = br.ue()
    if chroma_format_idc == 3:
        br.skip(1)  # separate_colour_plane_flag
    br.ue()  # pic_width_in_luma_samples
    br.ue()  # pic_height_in_luma_samples
    if br.read(1):  # conformance_window_flag
        br.ue()
        br.ue()
        br.ue()
        br.ue()
    br.ue()  # bit_depth_luma_minus8
    br.ue()  # bit_depth_chroma_minus8
    log2_max_poc_lsb_minus4 = br.ue()
    sub_layer_ordering_info_present = br.read(1)
    start = 0 if sub_layer_ordering_info_present else max_sub_layers_minus1
    for _ in range(start, max_sub_layers_minus1 + 1):
        br.ue()
        br.ue()
        br.ue()
    for _ in range(6):
        br.ue()
    if br.read(1):  # scaling_list_enabled_flag
        if br.read(1):  # sps_scaling_list_data_present_flag
            _skip_scaling_list(br)
    br.skip(1)  # amp_enabled_flag
    br.skip(1)  # sample_adaptive_offset_enabled_flag
    if br.read(1):  # pcm_enabled_flag
        br.skip(4)
        br.skip(4)
        br.ue()
        br.ue()
        br.skip(1)
    num_st_rps = br.ue()
    _skip_short_term_ref_pic_sets(br, num_st_rps)
    if br.read(1):  # long_term_ref_pics_present_flag
        num_long_term = br.ue()
        for _ in range(num_long_term):
            br.skip(log2_max_poc_lsb_minus4 + 4)
            br.skip(1)
    br.skip(1)  # sps_temporal_mvp_enabled_flag
    br.skip(1)  # strong_intra_smoothing_enabled_flag
    if not br.read(1):  # vui_parameters_present_flag
        return None

    # vui_parameters()
    if br.read(1):  # aspect_ratio_info_present_flag
        aspect_ratio_idc = br.read(8)
        if aspect_ratio_idc == 255:
            br.skip(16)
            br.skip(16)
    if br.read(1):  # overscan_info_present_flag
        br.skip(1)
    if not br.read(1):  # video_signal_type_present_flag
        return None
    br.skip(3)  # video_format
    full_range = bool(br.read(1))
    if not br.read(1):  # colour_description_present_flag
        return None
    primaries = br.read(8)
    transfer = br.read(8)
    matrix = br.read(8)
    return {
        'primaries_value': primaries,
        'transfer_value': transfer,
        'matrix_value': matrix,
        'primaries': _primaries_name(primaries),
        'transfer': _transfer_name(transfer),
        'matrix': _matrix_name(matrix),
        'full_range': full_range,
        'source': 'sps',
    }


def _primaries_name(value: int) -> str:
    return {1: 'bt709', 9: 'bt2020', 12: 'display-p3'}.get(value, str(value))


def _transfer_name(value: int) -> str:
    if value == 16:
        return TRANSFER_PQ
    if value == 18:
        return TRANSFER_HLG
    if value in (14, 15):
        return TRANSFER_BT2020_SDR
    if value in (1, 4, 5, 6, 7, 8, 13):
        return TRANSFER_SDR
    return TRANSFER_UNKNOWN


def _matrix_name(value: int) -> str:
    return {1: 'bt709', 9: 'bt2020nc', 10: 'bt2020c'}.get(value, str(value))


def parse_extradata_bytes(data: bytes) -> dict | None:
    """从 Annex B 或 hvcC 格式的 extradata 里取 HEVC SPS 色彩描述。"""
    if not data:
        return None
    try:
        # MP4 的 hvcC 以 0x01 开头，先按 hvcC 解析，避免把长度前缀里的
        # 00 00 01 误当成 Annex B 起始码。
        if data[0] == 1 and len(data) > 23:
            for nal in _iter_hvcc_nals(data):
                result = _sps_color_from_nal(nal)
                if result:
                    return result
        for nal in _iter_annexb_nals(data):
            result = _sps_color_from_nal(nal)
            if result:
                return result
    except (ValueError, IndexError):
        return None
    return None


def parse_extradata_hexdump(text) -> bytes | None:
    """解析 ffprobe -show_data 输出的 hexdump 字符串。"""
    if not text:
        return None
    if isinstance(text, bytes):
        return text
    raw = str(text)
    chunks = []
    for line in raw.replace('\\n', '\n').splitlines():
        match = re.match(r'^\s*[0-9a-fA-F]+:\s*(.*)$', line)
        if not match:
            continue
        hex_part = match.group(1).split('  ', 1)[0]
        hex_part = re.sub(r'\s+', '', hex_part)
        if not hex_part or len(hex_part) % 2:
            continue
        if re.fullmatch(r'[0-9a-fA-F]+', hex_part):
            chunks.append(hex_part)
    if not chunks:
        return None
    try:
        return bytes.fromhex(''.join(chunks))
    except ValueError:
        return None


def parse_hevc_sps_color(text) -> dict | None:
    """对外入口：ffprobe extradata 字符串/字节 → SPS 色彩描述。"""
    data = parse_extradata_hexdump(text)
    if not data:
        return None
    return parse_extradata_bytes(data)
