package com.iptv.scanner.editor.pro.diagnostics

import android.os.SystemClock
import com.iptv.scanner.editor.pro.player.ColorInferenceState

/**
 * HLG 徽章可见性记录。
 *
 * 徽章有三种布局三套实现：
 * - TV 布局：TvLayout 的角标列表
 * - 分屏布局：LandscapeSplitLayout 的角标列表
 * - 触摸布局：InfoPanelDialogs 信息面板里的 MediaBadge（此前完全没有埋点，
 *   所以现场“看到了 HLG 徽章”但日志里查不到）
 *
 * 两种来源必须区分：
 * - `source-meta`：片源元数据 `video-params/gamma=hlg` 直接显示「HLG」
 * - `inferred`：IPTV 推断应用后显示「HLG 推断」
 *
 * 徽章列表/面板会频繁重组，这里按 layout 去重，只在「没有 → 有」「有 → 无」
 * 「标签变化」时落一条 `[hdr]`，避免刷屏。
 */
internal object HlgBadgeTrace {

    private const val LABEL_SOURCE = "HLG"
    private const val LABEL_INFERRED = "HLG 推断"

    /** layout → 当前已展示的标签；null/缺省表示无 HLG 徽章 */
    private val shownByLayout = java.util.concurrent.ConcurrentHashMap<String, String>()

    /**
     * 角标列表构建完成时调用（TV / 分屏）。
     *
     * @param gamma 片源传输特性（video-params/gamma），用于区分来源
     * @param active 推断滤镜是否处于激活状态
     */
    fun onBadgeListBuilt(
        layout: String,
        labels: List<String>,
        gamma: String? = null,
        active: Boolean = ColorInferenceState.active,
    ) {
        val label = labels.firstOrNull { it == LABEL_SOURCE || it.contains("HLG 推断") }
        onBadgeShown(layout, label, gamma, active, labels)
    }

    /**
     * 徽章「进入可见」时调用（包括触摸布局信息面板）。
     *
     * @param label 实际展示的标签（null 表示当前没有 HLG 徽章）
     */
    fun onBadgeShown(
        layout: String,
        label: String?,
        gamma: String?,
        active: Boolean,
        labels: List<String> = emptyList(),
    ) {
        val previous = shownByLayout[layout]
        if (previous == label) return
        if (label == null) {
            shownByLayout.remove(layout)
            TraceLog.event(
                "hdr",
                "HLG 徽章隐藏 layout=$layout active=$active gamma=${gamma ?: "-"} " +
                    "at=${SystemClock.elapsedRealtime()}"
            )
            return
        }
        shownByLayout[layout] = label
        val source = if (label.contains("推断")) "inferred" else "source-meta"
        TraceLog.event(
            "hdr",
            "HLG 徽章可见 layout=$layout label=$label source=$source " +
                "gamma=${gamma ?: "-"} active=$active at=${SystemClock.elapsedRealtime()} " +
                (if (labels.isEmpty()) "" else "labels=${labels.joinToString("|")}")
        )
    }

    /** 当前各布局的徽章状态，启动 `[diag]` 时可用于确认埋点生效 */
    fun snapshot(): String =
        shownByLayout.entries.joinToString(",") { "${it.key}:${it.value}" }.ifEmpty { "none" }
}
