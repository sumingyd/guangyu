package com.iptv.scanner.editor.pro.diagnostics

import android.os.Looper
import android.os.SystemClock

/**
 * 主线程卡顿看门狗（替代 adb 抓 Choreographer "Skipped frames"）。
 *
 * 现场只有 app.log，用户不会用 adb，所以主线程卡顿必须自己落到 app.log。
 * 用 [Looper.setMessageLogging] 记录每条消息的开始/结束时刻，单条消息超过
 * [THRESHOLD_MS] 就写一行 `[main-slow]`，带耗时、callback 目标与线程名。
 *
 * 开销：每次消息分发多两次字符串比较；超过阈值的才落盘（TraceLog 是异步队列），
 * 不会反过来拖慢主线程。
 */
object MainThreadWatchdog {

    private const val THRESHOLD_MS = 200L

    /** 单条日志里 callback 目标的最大长度，避免异常长的类名刷屏 */
    private const val MAX_TARGET_CHARS = 120

    @Volatile
    private var installed = false

    private var dispatchStartMs = 0L
    private var dispatching = false
    private var currentTarget = ""

    fun install() {
        if (installed) return
        installed = true
        val looper = Looper.getMainLooper() ?: return
        looper.setMessageLogging { line ->
            if (line == null) return@setMessageLogging
            if (line.startsWith(">>>>>")) {
                dispatchStartMs = SystemClock.elapsedRealtime()
                dispatching = true
                currentTarget = extractTarget(line)
            } else if (line.startsWith("<<<<<")) {
                if (!dispatching) return@setMessageLogging
                dispatching = false
                val cost = SystemClock.elapsedRealtime() - dispatchStartMs
                if (cost >= THRESHOLD_MS) {
                    TraceLog.warn(
                        "main-slow",
                        "主线程单条消息耗时 ${cost}ms target=$currentTarget " +
                            "thread=${Thread.currentThread().name}"
                    )
                }
            }
        }
    }

    /**
     * 从 `>>>>> Dispatching to Handler (android.os.Handler) {1a2b3c} com.pkg.Foo@9f8e: 0`
     * 里取出 callback 目标 `com.pkg.Foo@9f8e`。
     */
    private fun extractTarget(line: String): String {
        val afterBrace = line.substringAfter("} ", "")
        val target = if (afterBrace.isNotEmpty()) afterBrace else line.substringAfter("to ", line)
        return target.substringBeforeLast(": ").trim().take(MAX_TARGET_CHARS)
    }
}
