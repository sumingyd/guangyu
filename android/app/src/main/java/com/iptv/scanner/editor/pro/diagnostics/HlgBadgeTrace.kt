package com.iptv.scanner.editor.pro.diagnostics

import android.os.SystemClock
import com.iptv.scanner.editor.pro.player.ColorInferenceState

/**
 * HLG 徽章进入展示列表的一次性记录。
 *
 * 徽章列表在后台每 2 秒重建一次；这里只在「没有 → 有」时落一条，
 * 用来和 [MainThreadWatchdog] 的 `[main-anr]` / `[main-slow]` 对齐，
 * 避免每次轮询都写日志。
 */
internal object HlgBadgeTrace {

    private val shownByLayout = java.util.concurrent.ConcurrentHashMap<String, Boolean>()

    fun onBadgeListBuilt(layout: String, labels: List<String>) {
        val hlgLabel = labels.firstOrNull { it == "HLG" || it == "HLG 推断" }
        if (hlgLabel == null) {
            shownByLayout[layout] = false
            return
        }
        if (shownByLayout[layout] == true) return
        shownByLayout[layout] = true
        TraceLog.event(
            "hdr",
            "HLG 徽章进入展示列表 layout=$layout label=$hlgLabel " +
                "active=${ColorInferenceState.active} at=${SystemClock.elapsedRealtime()} " +
                "labels=${labels.joinToString("|")}"
        )
    }
}
