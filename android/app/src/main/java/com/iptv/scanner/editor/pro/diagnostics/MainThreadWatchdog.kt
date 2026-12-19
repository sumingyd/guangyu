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
 * 另外起一条独立守护线程轮询当前消息已执行时长：
 * - 超过 [STUCK_DUMP_MS] 落一次主线程栈（`[main-anr]`）；
 * - 超过 [FULL_DUMP_MS] 再落一次全线程栈。
 *
 * 这两次落盘都走 TraceLog 的同步写路径，不经过主线程，确保主线程真卡死时也能落盘。
 */
object MainThreadWatchdog {

    private const val THRESHOLD_MS = 200L

    /** 主线程消息超过该时长，dump 主线程栈 */
    private const val STUCK_DUMP_MS = 2_000L

    /** 主线程消息超过该时长，dump 全线程栈 */
    private const val FULL_DUMP_MS = 5_000L

    /** 守护线程轮询间隔；只做时间比较，开销可忽略 */
    private const val POLL_INTERVAL_MS = 500L

    /** 单条日志里 callback 目标的最大长度，避免异常长的类名刷屏 */
    private const val MAX_TARGET_CHARS = 120

    /** 全线程栈最多保留的线程/帧数，避免 5 秒 dump 把 app.log 撑爆 */
    private const val MAX_DUMP_THREADS = 120
    private const val MAX_DUMP_FRAMES = 80

    @Volatile
    private var installed = false

    @Volatile
    private var dispatchStartMs = 0L

    @Volatile
    private var dispatching = false

    /** 每次主线程消息开始自增，用于去重：同一条消息只 dump 一次 2s、一次 5s */
    @Volatile
    private var dispatchSeq = 0L

    @Volatile
    private var currentTarget = ""

    @Volatile
    private var monitorThread: Thread? = null

    fun install() {
        if (installed) return
        installed = true
        val looper = Looper.getMainLooper() ?: return
        startMonitorThread()
        looper.setMessageLogging { line ->
            if (line == null) return@setMessageLogging
            if (line.startsWith(">>>>>")) {
                currentTarget = extractTarget(line)
                dispatchStartMs = SystemClock.elapsedRealtime()
                dispatching = true
                dispatchSeq++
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

    private fun startMonitorThread() {
        if (monitorThread != null) return
        monitorThread = Thread({ monitorLoop() }, "main-anr-watchdog").apply {
            isDaemon = true
            start()
        }
    }

    private fun monitorLoop() {
        var lastMainDumpSeq = -1L
        var lastFullDumpSeq = -1L
        while (true) {
            try {
                Thread.sleep(POLL_INTERVAL_MS)
                val seq = dispatchSeq
                if (!dispatching || seq == 0L) continue
                val elapsed = SystemClock.elapsedRealtime() - dispatchStartMs
                if (elapsed < STUCK_DUMP_MS) continue
                if (lastMainDumpSeq != seq) {
                    lastMainDumpSeq = seq
                    dumpMainThread(seq, elapsed)
                }
                if (elapsed >= FULL_DUMP_MS && lastFullDumpSeq != seq) {
                    lastFullDumpSeq = seq
                    dumpAllThreads(seq, elapsed)
                }
            } catch (_: InterruptedException) {
                return
            } catch (t: Throwable) {
                // 看门狗自身不能因为取证失败而退出
                TraceLog.errorBlocking("main-anr", "主线程看门狗取证失败: ${t.javaClass.name}: ${t.message}")
            }
        }
    }

    private fun dumpMainThread(seq: Long, elapsed: Long) {
        val mainThread = Looper.getMainLooper()?.thread
        val stack = mainThread?.stackTrace ?: emptyArray()
        val text = buildString {
            append("主线程消息超过 ${elapsed}ms 未结束 seq=$seq")
            append(" target=$currentTarget")
            append(" thread=${mainThread?.name ?: "main"}")
            append('\n')
            append(formatThread(mainThread?.name ?: "main", mainThread?.state, stack))
        }
        TraceLog.blockingDump("main-anr", text)
    }

    private fun dumpAllThreads(seq: Long, elapsed: Long) {
        val allStacks = Thread.getAllStackTraces()
        val dump = allStacks
            .entries
            // main 必须排第一：日志截断时先保主线程
            .sortedWith(compareBy({ it.key.name != "main" }, { it.key.name }))
            .take(MAX_DUMP_THREADS)
            .joinToString("\n") { (thread, stack) ->
                formatThread(thread.name, thread.state, stack)
            }
        val text = buildString {
            append("主线程消息超过 ${elapsed}ms 未结束 seq=$seq")
            append(" target=$currentTarget")
            append(" 全线程栈 threads=${allStacks.size}")
            append('\n')
            append(dump)
        }
        TraceLog.blockingDump("main-anr", text)
    }

    private fun formatThread(name: String, state: Thread.State?, stack: Array<StackTraceElement>): String {
        val header = "\"$name\" state=${state ?: "UNKNOWN"}"
        if (stack.isEmpty()) return header
        return buildString {
            append(header)
            stack.take(MAX_DUMP_FRAMES).forEach { frame ->
                append("\n  at ").append(frame)
            }
            if (stack.size > MAX_DUMP_FRAMES) {
                append("\n  ...(").append(stack.size - MAX_DUMP_FRAMES).append(" frames truncated)")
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
