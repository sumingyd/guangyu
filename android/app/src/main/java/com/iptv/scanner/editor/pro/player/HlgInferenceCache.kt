package com.iptv.scanner.editor.pro.player

/**
 * HLG 推断结论（与 Python/Chaquopy 解耦的纯数据，便于放缓存与单测）。
 */
internal data class HlgInference(
    /** Python 调用是否成功拿到结论；false 表示桥接失败，按“不接管”处理 */
    val ok: Boolean,
    /** 是否按 IPTV 推断的 HLG 接管渲染 */
    val applies: Boolean,
    /** 规则是否认为这是疑似 HLG 流（与档位无关） */
    val hit: Boolean,
    /** normal / compat */
    val tier: String,
    /** 规则实际使用的档位（可能是 override 生效后的值） */
    val mode: String,
    val bitDepth: Int,
    val reasonText: String,
) {
    companion object {
        val FAILED = HlgInference(
            ok = false,
            applies = false,
            hit = false,
            tier = "",
            mode = "",
            bitDepth = 0,
            reasonText = "bridge-failed",
        )
    }
}

/** 一次 HLG 推断请求的三种结果 */
internal enum class HlgInferOutcome {
    /** 命中且已接管（挂了滤镜/改了 hwdec） */
    APPLIED,

    /** 未命中或桥接失败，调用方按非 HLG 处理 */
    NOT_APPLIED,

    /** 结论还没算出来（已转后台），调用方本次先不下结论 */
    PENDING,
}

/**
 * 进程内 HLG 推断缓存（LRU）。
 *
 * 键必须覆盖所有会影响结论的输入：primaries / colormatrix / gamma / pixelFormat /
 * 当前档位 / 开发者覆盖值。少任何一个都会让不同片源串用彼此的结论。
 */
internal class HlgInferenceCache(private val capacity: Int = 64) {

    private val entries = object : LinkedHashMap<String, HlgInference>(capacity, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, HlgInference>?): Boolean =
            size > capacity
    }

    /** 归一化（去空格、转小写）后拼键，避免 "BT2020" 与 "bt2020 " 被当成两个键 */
    fun keyOf(
        primaries: String,
        colormatrix: String,
        gamma: String,
        pixelFormat: String,
        mode: String,
        override: String,
    ): String = listOf(primaries, colormatrix, gamma, pixelFormat, mode, override)
        .joinToString("|") { it.trim().lowercase() }

    operator fun get(key: String): HlgInference? = entries[key]

    fun put(key: String, value: HlgInference) {
        entries[key] = value
    }

    val size: Int get() = entries.size

    fun clear() = entries.clear()
}
