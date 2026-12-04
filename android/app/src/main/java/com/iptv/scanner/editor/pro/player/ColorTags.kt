package com.iptv.scanner.editor.pro.player

/**
 * 色彩标签判定（与 PC 端 utils/color_tags.py 保持同一套规则）。
 *
 * 优先级：杜比视界 → PQ(HDR10) → HLG → WCG → SDR。
 * - BT.2020 原色 + SDR/未知传递函数 + 峰值为 0：视为可疑标签，不判 WCG。
 * - BT.2020 原色 + 峰值 > 1 且传递函数缺失：按 HLG 兜底，渲染也走 HLG，
 *   避免出现“显示 HLG、实际按 SDR 渲染”的不一致。
 */
data class ColorVerdict(
    val hdrType: String,      // DV / HDR10 / HDR10+ / HLG / WCG / SDR
    val baseTransfer: String, // pq / hlg / sdr
    val suspicious: Boolean,
    val reason: String
)

private const val TRANSFER_PQ = "pq"
private const val TRANSFER_HLG = "hlg"
private const val TRANSFER_SDR = "sdr"
private const val TRANSFER_BT2020_SDR = "bt2020-sdr"
private const val TRANSFER_UNKNOWN = "unknown"

internal fun normalizeTransferTag(gamma: String): String {
    val g = gamma.trim().lowercase()
    if (g.isEmpty()) return TRANSFER_UNKNOWN
    if (g == "16" || g == "pq" || g.contains("smpte2084") || g.contains("st2084")) {
        return TRANSFER_PQ
    }
    if (g == "18" || g == "hlg" || g.contains("arib-std-b67")) {
        return TRANSFER_HLG
    }
    if (g == "14" || g == "15" || g.contains("bt2020-10") || g.contains("bt2020-12") ||
        g.contains("bt.2020-10") || g.contains("bt.2020-12") ||
        g.contains("bt2100-10") || g.contains("bt2100-12")
    ) {
        return TRANSFER_BT2020_SDR
    }
    if (g == "1" || g == "4" || g == "5" || g == "6" || g == "7" || g == "8" ||
        g == "13" || g.contains("bt709") || g.contains("bt.709") ||
        g.contains("bt1886") || g.contains("bt.1886") || g.contains("srgb") ||
        g.contains("gamma22") || g.contains("gamma28")
    ) {
        return TRANSFER_SDR
    }
    if (g == "0" || g == "2" || g == "3" || g == "auto" || g.contains("reserved") ||
        g.contains("unknown") || g.contains("unspecified")
    ) {
        return TRANSFER_UNKNOWN
    }
    return TRANSFER_UNKNOWN
}

fun detectColorVerdict(
    colormatrix: String,
    gamma: String,
    sigPeak: Double,
    primaries: String
): ColorVerdict {
    val cm = colormatrix.trim().lowercase()
    val prim = primaries.trim().lowercase()
    val transfer = normalizeTransferTag(gamma)
    val isBt2020 = cm.contains("bt.2020") || cm.contains("bt2020") ||
        cm.contains("bt.2100") || cm.contains("bt2100") ||
        prim.contains("bt.2020") || prim.contains("bt2020") ||
        prim.contains("bt.2100") || prim.contains("bt2100")
    val isDv = cm.contains("dolbyvision") || cm.contains("dovi")

    if (isDv) {
        val base = if (transfer == TRANSFER_HLG) TRANSFER_HLG else TRANSFER_PQ
        return ColorVerdict("DV", base, false, "")
    }
    if (transfer == TRANSFER_PQ) {
        return ColorVerdict("HDR10", TRANSFER_PQ, false, "")
    }
    if (transfer == TRANSFER_HLG) {
        return ColorVerdict("HLG", TRANSFER_HLG, false, "")
    }
    if (isBt2020) {
        // mpv 对正常 SDR 也报 sig_peak=0；这组标签既可能是 WCG，也可能是被
        // SEI 覆盖的 HLG。先按可疑 WCG 保留 BT.2020，不能降成 SDR 压到 bt.709。
        if ((transfer == TRANSFER_SDR || transfer == TRANSFER_UNKNOWN) && sigPeak <= 0.0) {
            return ColorVerdict("WCG", TRANSFER_SDR, true, "color_tag_bt2020_sdr_peak0")
        }
        if (sigPeak <= 1.0) {
            return ColorVerdict("WCG", TRANSFER_SDR, false, "")
        }
        return ColorVerdict("HLG", TRANSFER_HLG, true, "color_tag_bt2020_unknown_peak")
    }
    return ColorVerdict("SDR", TRANSFER_SDR, false, "")
}
