package com.iptv.scanner.editor.pro.player

/**
 * RTSP 传输方式自适应（纯逻辑，无 Android / mpv 依赖）。
 *
 * 问题：传输方式默认写死 TCP。只能走 UDP 的 RTSP 源在 TCP 下拿不到 RTP 数据，
 * 表现为「有轨道、没画面」，并且会在旧版被误判成硬解初始化失败而拉黑默认组合。
 * 现在默认是 [MODE_AUTO]：
 *
 * 1. 首播按 [AUTO_PREFERRED]（TCP，穿透性最好）起播；
 * 2. 该 host 在本次会话里成功出过画面，就记住当时用的传输方式，同一服务器的下一个
 *    频道直接用它（这就是「按源自动选择」）；
 * 3. 传输类失败后换另一种传输方式重试一次，再判失败。[fallback] 带了
 *    每 URL 一次、会话总次数与冷却时间三道闸，避免和换源逻辑抢着重试。
 *
 * 手动选择（[MODE_TCP] / [MODE_UDP]）完全保留：手动模式下 [fallback] 恒为 null，
 * 不做任何自动翻转。
 */
object TransportPolicy {

    const val MODE_AUTO = "auto"
    const val MODE_TCP = "tcp"
    const val MODE_UDP = "udp"

    /** 自动模式首播优先用的传输方式 */
    const val AUTO_PREFERRED = MODE_TCP

    /** 两次自动翻转之间的最小间隔：避开换台/换源的重试窗口，避免和它抢流程 */
    const val FALLBACK_COOLDOWN_MS = 3_000L

    /** 每个应用会话最多自动翻转几次（防跨频道反复来回切） */
    const val MAX_FALLBACKS_PER_SESSION = 8

    /** 规整设置值：未知值一律按自动处理 */
    fun normalize(mode: String?): String = when (mode?.trim()?.lowercase()) {
        MODE_TCP -> MODE_TCP
        MODE_UDP -> MODE_UDP
        else -> MODE_AUTO
    }

    /** 只有 rtsp:// 受传输方式影响，udp://、rtp://、http:// 等不受影响 */
    fun isRtspUrl(url: String): Boolean = url.trim().lowercase().startsWith("rtsp://")

    /** 另一种传输方式 */
    fun other(transport: String): String =
        if (normalize(transport) == MODE_UDP) MODE_TCP else MODE_UDP

    /**
     * 本次加载实际写给 mpv 的传输方式（自动模式解析成具体值，不会返回 auto）。
     *
     * @param mode 用户设置（auto / tcp / udp）
     * @param remembered 同一 host 本次会话成功过的传输方式（没有就传 null）
     */
    fun resolve(mode: String?, remembered: String?): String = when (normalize(mode)) {
        MODE_TCP -> MODE_TCP
        MODE_UDP -> MODE_UDP
        else -> if (remembered != null) normalize(remembered) else AUTO_PREFERRED
    }

    /** 从 URL 取 host（用于记住可用的传输方式）；取不到返回空串 */
    fun hostOf(url: String): String {
        val s = url.trim()
        val sep = s.indexOf("://")
        if (sep < 0) return ""
        val authority = s.substring(sep + 3).substringBefore('/').substringBefore('?')
        val hostPort = authority.substringAfter('@')
        // IPv6 字面量（[::1]:554）保持方括号内的原样
        val host = if (hostPort.startsWith("[")) {
            hostPort.substringBefore(']').removePrefix("[")
        } else {
            hostPort.substringBefore(':')
        }
        return host.trim().lowercase()
    }

    /** 一次「换传输方式」判定的输入 */
    data class FallbackState(
        val mode: String?,
        /** 本次加载实际用的传输方式 */
        val usedTransport: String,
        /** 这个 URL 本次会话是否已经翻转过 */
        val alreadyTriedForUrl: Boolean,
        /** 本次会话已经自动翻转了几次 */
        val sessionFallbacks: Int,
        /** 上次自动翻转的时刻；0 表示还没翻过 */
        val lastFallbackAtMs: Long,
        val nowMs: Long,
    )

    /**
     * 失败后是否换另一种传输方式重试。
     *
     * @return 要换成的传输方式；null 表示不再重试（手动模式、次数/冷却不满足）
     */
    fun fallback(state: FallbackState): String? {
        if (normalize(state.mode) != MODE_AUTO) return null
        if (state.alreadyTriedForUrl) return null
        if (state.sessionFallbacks >= MAX_FALLBACKS_PER_SESSION) return null
        if (state.lastFallbackAtMs > 0L &&
            state.nowMs - state.lastFallbackAtMs < FALLBACK_COOLDOWN_MS
        ) {
            return null
        }
        return other(state.usedTransport)
    }
}
