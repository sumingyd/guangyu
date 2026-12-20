package com.iptv.scanner.editor.pro.ui

import android.util.Log

/**
 * 后台扫描的「在跑连接」登记表：播放暂停时可以立刻掐断，而不是等下一个频道。
 *
 * 背景（8d5a3d4 现场）：扫描循环只在「处理下一个频道前」检查闸门，
 * 于是暂停瞬间正在跑的那条 MMR / HEAD 会一直跑到自然结束
 * （23:37:33 暂停，两条 mediainfo 到 23:37:35 才结束），恢复后又立刻重建。
 *
 * 这里把**正在进行**的 `MediaMetadataRetriever` 与 `HttpURLConnection`
 * 登记进来，暂停时统一 release/disconnect，让阻塞中的调用立刻返回失败，
 * 协程随后走到闸门挂起；不会把旧会话带到恢复之后。
 *
 * 线程约束：`abortAll()` 由 [PlaybackScanGate] 放在一次性 daemon 线程执行，
 * 不会在调用方（可能是主线程）上做 release/disconnect。
 */
internal object ScanCancelRegistry {

    private val closing = java.util.concurrent.ConcurrentHashMap<Any, () -> Unit>()

    /** 登记一个在跑连接；[closer] 必须幂等且能中断阻塞中的调用 */
    fun register(owner: Any, closer: () -> Unit) {
        closing[owner] = closer
    }

    fun unregister(owner: Any) {
        closing.remove(owner)
    }

    /** 掐断当前所有在跑连接（线程安全，可在任意线程调用） */
    fun abortAll() {
        if (closing.isEmpty()) return
        val owners = closing.keys.toList()
        for (owner in owners) {
            val closer = closing.remove(owner) ?: continue
            try {
                closer()
            } catch (t: Throwable) {
                Log.w("ScanCancel", "abort failed: ${t.message}")
            }
        }
    }

    fun activeCount(): Int = closing.size
}
