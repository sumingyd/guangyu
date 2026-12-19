package com.iptv.scanner.editor.pro.player

/**
 * HLG 推断用的像素格式解析。
 *
 * `video-format` 返回的是编码名（hevc/h264），不可用于位深判断；
 * 真正解码后的像素格式在 `video-params/pixelformat`（yuv420p10 / p010 / nv12 …）。
 * 之前把 `video-format` 当像素格式传给 `hlg_infer_decide`，Python 侧
 * `bit_depth_from_pixfmt("hevc")` 返回 0（不猜），导致未声明 HDR 的 10bit 流
 * 永远推断不命中。
 *
 * 这里的判定规则与 `utils/color_tags.py::bit_depth_from_pixfmt` 保持一致。
 */
object HlgPixelFormat {

    /** 明确给出位深的常见格式（无后缀，正则认不出）。 */
    private val PIXFMT_DEPTH = mapOf(
        "nv12" to 8, "nv21" to 8, "yuv420p" to 8, "yuv422p" to 8, "yuv444p" to 8,
        "yuvj420p" to 8, "yuvj422p" to 8, "yuvj444p" to 8,
        "p010" to 10, "p016" to 16, "p210" to 10, "p410" to 10,
        "gray" to 8, "gray8" to 8, "gray10" to 10,
    )

    private val DEPTH_SUFFIX = Regex("(?:p|yuv|gbr|rgb|bgr)?(9|10|12|14|16)(?:le|be)?$")

    private val EIGHT_BIT_PREFIX = Regex("^(yuv|nv|uyvy|yuyv|yvyu|rgb|bgr|gray)")

    /**
     * 取真正的像素格式：优先 `video-params/pixelformat`，为空时才退回 `video-format`。
     * 两者都为空返回空串（调用方按"未知"处理）。
     */
    fun resolve(pixelFormatProp: String?, videoFormatProp: String?): String =
        resolve(pixelFormatProp, null, videoFormatProp)

    /**
     * 硬解时 `video-params/pixelformat` 只返回 `mediacodec`，位深要看
     * `video-params/hw-pixelformat`（mpv 文档中的底层硬解像素格式，如 p010/nv12）。
     * 软件格式仍优先用 `video-params/pixelformat`，避免被底层格式覆盖。
     */
    fun resolve(
        pixelFormatProp: String?,
        hwPixelFormatProp: String?,
        videoFormatProp: String?,
    ): String {
        val pixel = (pixelFormatProp ?: "").trim().lowercase()
        val hwPixel = (hwPixelFormatProp ?: "").trim().lowercase()
        if (pixel.isNotEmpty() && pixel != "mediacodec") return pixel
        if (hwPixel.isNotEmpty()) return hwPixel
        if (pixel.isNotEmpty()) return pixel
        return (videoFormatProp ?: "").trim().lowercase()
    }

    /** 从像素格式推断位深；认不出返回 0（不猜），与 Python 行为一致。 */
    fun bitDepth(pixelFormat: String?): Int {
        val text = (pixelFormat ?: "").trim().lowercase()
        if (text.isEmpty()) return 0
        PIXFMT_DEPTH[text]?.let { return it }
        DEPTH_SUFFIX.find(text)?.let { return it.groupValues[1].toInt() }
        if (EIGHT_BIT_PREFIX.containsMatchIn(text)) return 8
        return 0
    }
}
