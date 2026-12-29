package com.iptv.scanner.editor.pro.player

/**
 * 播放失败归因（纯逻辑，无 Android / mpv 依赖）。
 *
 * 背景：原来「3s 无帧 + 视频尺寸未知」这**一条**判据直接当成硬解初始化失败，
 * 落盘把 `mediacodec_embed|mediacodec` 拉黑并永久回退 gpu + 软解。网络/传输问题
 * （典型是只能走 UDP 的 RTSP 源在默认 TCP 下拿不到 RTP 数据）因此会污染解码黑名单，
 * 后面所有频道都用不上默认组合。
 *
 * 这里把判据拆成四类，只有 [FailureKind.DECODE] 允许写硬解黑名单：
 *
 * | 类别 | 判定事实（全部是可读属性） | 动作 |
 * | --- | --- | --- |
 * | TRANSPORT | 解复用完全没出流（`demuxer-cache-duration/time` 不涨）、
 * |           | `width/height` 未知、从未出帧；或 mpv 已回 idle；或 HTTP 4xx/5xx | 换传输重试一次 / 换源，不写黑名单 |
 * | DECODE    | 解复用出流正常（缓存有数据、轨道已知）但从未解出一帧，
 * |           | 且请求的是硬解而 `hwdec-current` 掉回 `no`/空，或硬解路径始终无输出 | 写硬解黑名单 |
 * | RENDER    | Surface 未 attach，或 `vo-configured=false` 而内容/尺寸已知 | 重建渲染面，不动 hwdec |
 * | UNKNOWN   | 以上都不成立 | 只重载一次，不写黑名单 |
 *
 * 所有输入都来自 mpv 的只读属性与视图状态，不引入新埋点。
 */
enum class FailureKind {
    /** 解码器没产出：只有这一类允许写硬解黑名单 */
    DECODE,

    /** 数据没到：网络/传输方式/源问题 */
    TRANSPORT,

    /** 数据到了、解码也出了，但画面没能上屏：渲染面/vo 问题 */
    RENDER,

    /** 证据不足：只重载，不惩罚任何组合 */
    UNKNOWN,
}

/** 归因结果：类别 + 一句话证据（进日志，便于事后复核为什么没拉黑） */
data class Attribution(val kind: FailureKind, val reason: String) {
    val transportSuspect: Boolean get() = kind == FailureKind.TRANSPORT
}

/**
 * 归因输入。全部字段都是「失败发生那一刻可读到的现场事实」，默认值即「不知道/没发生」，
 * 缺失的事实按不成立处理，宁可落到 [FailureKind.UNKNOWN] 也不写黑名单。
 */
data class FailureFacts(
    /** 容器里是否有视频轨（有轨道只说明解复用读到了头，不代表数据在流） */
    val hasVideoTrack: Boolean = false,
    /** `width/height` 是否 > 0（拿到 SPS/PPS，视频链真的建起来了） */
    val sizeKnown: Boolean = false,
    /** 本次会话这一路是否解出过帧（`estimated-frame-number > 0`） */
    val everDecodedFrame: Boolean = false,
    /** 音频是否在解码（`audio-bitrate > 0`） */
    val audioAlive: Boolean = false,
    /** `vo-configured`；null 表示没读到 */
    val voConfigured: Boolean? = null,
    /** 视频 Surface 是否 attach 成功 */
    val surfaceAttached: Boolean = true,
    /** 解复用是否出过数据（缓存时长/缓存时间戳 > 0） */
    val demuxOutflow: Boolean = false,
    /** `paused-for-cache`：解复用活着但喂不满缓存 */
    val bufferingStuck: Boolean = false,
    /** `idle-active`：mpv 已回到空闲（文件根本没能起来） */
    val idleActive: Boolean = false,
    /** 当前是不是硬解/直写 Surface 路径（决定 DECODE 是否有资格写硬解黑名单） */
    val hardwarePath: Boolean = false,
    /** 请求的 hwdec（含 auto / mediacodec / auto-copy 等） */
    val hwdecRequested: String = "",
    /** `hwdec-current`：mpv 实际生效的解码方式，掉回 no/空说明它自己放弃了硬解 */
    val hwdecCurrent: String = "",
    /** 已知的 HTTP 状态码（当前 libmpv 没有暴露，留接口给 END_FILE 侧） */
    val httpStatus: Int? = null,
)

object FailureAttribution {

    /** 这些状态码不是解码能救的，直接算传输类 */
    private val TRANSPORT_HTTP_STATUS = setOf(401, 403, 404, 410)

    /**
     * 依据现场事实给出归因。判定顺序即证据强弱顺序：
     * 传输强证据 → 渲染面 → 解码 → 未知。
     */
    fun attribute(f: FailureFacts): Attribution {
        // 1) 传输层强证据：鉴权/地址失效
        val status = f.httpStatus
        if (status != null && (status in TRANSPORT_HTTP_STATUS || status >= 500)) {
            return Attribution(FailureKind.TRANSPORT, "http-$status")
        }
        // 2) 解复用一点数据都没出来：TCP 下 RTSP 拿不到 RTP 的典型形态
        if (!f.everDecodedFrame && !f.sizeKnown && !f.demuxOutflow) {
            return Attribution(
                FailureKind.TRANSPORT,
                if (f.idleActive) "idle-no-media" else "no-demux-output"
            )
        }
        // 3) 解复用活着但缓存喂不满：仍然是数据供给问题，不是解码器坏
        if (!f.everDecodedFrame && !f.sizeKnown && f.bufferingStuck) {
            return Attribution(FailureKind.TRANSPORT, "buffering-stuck")
        }
        // 4) 渲染面：数据/解码都有，但 Surface 或 vo 没建起来
        if (!f.surfaceAttached) {
            return Attribution(FailureKind.RENDER, "surface-detached")
        }
        if (f.voConfigured == false && (f.sizeKnown || f.everDecodedFrame || f.audioAlive)) {
            return Attribution(FailureKind.RENDER, "vo-not-configured")
        }
        // 5) 解码：只有硬解路径、且确实有数据可解时才允许归到解码
        if (f.hardwarePath && !f.everDecodedFrame) {
            if (f.hwdecRequested.isHardware() && !f.hwdecCurrent.isHardware()) {
                return Attribution(FailureKind.DECODE, "hwdec-fell-back")
            }
            if (f.hasVideoTrack && f.demuxOutflow) {
                return Attribution(FailureKind.DECODE, "no-decode-output")
            }
        }
        // 6) 证据不足：不惩罚任何组合
        return Attribution(
            FailureKind.UNKNOWN,
            when {
                !f.hasVideoTrack && f.audioAlive -> "audio-only"
                else -> "insufficient-evidence"
            }
        )
    }

    /** hwdec 值是否代表「硬件解码请求」（no / 空 之外都算请求了硬解） */
    private fun String.isHardware(): Boolean =
        isNotEmpty() && !equals("no", ignoreCase = true)
}
