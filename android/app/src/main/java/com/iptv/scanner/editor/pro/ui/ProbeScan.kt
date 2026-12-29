package com.iptv.scanner.editor.pro.ui

import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.player.probe.ProbeOutcome
import com.iptv.scanner.editor.pro.player.probe.ProbeRuntime
import com.iptv.scanner.editor.pro.player.probe.StreamProbe
import com.iptv.scanner.editor.pro.player.probe.StreamProbeResult
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.withTimeoutOrNull

/**
 * 单条探针的等待上限。
 *
 * 一条探针本身的硬时限见 `StreamProbe.execute`（建连超时 + 宽限），取帧路径还会
 * 「换一条连接重试一次」，因此这里留出两次硬时限的余量。
 * 超过这个时间还没结果，就当这条探针卡死，直接按超时记账继续往下走。
 */
internal const val PROBE_ITEM_TIMEOUT_MS = 45_000L

/**
 * 探针批处理：并发 + 播放期降级 + 同 URL 去重 + **单条等待上限**。
 *
 * 1. 并发默认 [ProbeRuntime.IDLE_CONCURRENCY]（4），播放会话期间自动降到
 *    [ProbeRuntime.PLAYBACK_CONCURRENCY]（1）——**降级而不是挂起**。电视端开机即在播，
 *    整体挂起等于预览图永远不生成（现场：13 小时日志 47 次暂停、1 次恢复、0 条探针完成）。
 * 2. [respectPlaybackGate] 为 true 的调用方（URL 扫描这类纯后台任务）仍在播放期挂起；
 *    预览图这种「要出图」的任务传 false，按降级并发继续跑。
 * 3. 同一 URL 只探一次：频道列表里同名多路流很常见，重复探测等于自己跟自己抢配额。
 * 4. 每条最多等 [itemTimeoutMs]：探针里是 `MediaExtractor` / `MediaMetadataRetriever`
 *    这类阻塞原生调用，协程取消进不去，卡死的探针会一直占着全局许可。过去这里用
 *    `awaitAll()` 等整批，只要有一条不返回，整批就永远不返回、`onProgress` 停住、
 *    调用方的 `finally` 也走不到——底部进度条就永远停在「正在读取频道信息 286/497」。
 *    现在探针跑在独立作用域里，超时就记一条 TIMEOUT 结果继续，绝不阻塞批次推进。
 *
 * @return 实际探测的条数（去重后）
 */
internal suspend fun <T> forEachProbed(
    items: List<T>,
    urlOf: (T) -> String,
    concurrency: Int = ProbeRuntime.IDLE_CONCURRENCY,
    itemTimeoutMs: Long = PROBE_ITEM_TIMEOUT_MS,
    respectPlaybackGate: Boolean = true,
    onProgress: suspend (done: Int, total: Int) -> Unit = { _, _ -> },
    probe: suspend (T) -> StreamProbeResult,
    handle: suspend (T, StreamProbeResult) -> Unit,
): Int {
    val unique = items.distinctBy { urlOf(it) }
    val total = unique.size
    if (total == 0) return 0
    if (total < items.size) {
        TraceLog.event("scan", "探针批次 URL 去重：${items.size} -> $total")
    }
    var done = 0
    // 卡死的探针（阻塞原生调用）无法被取消，挂在调用方作用域里会一直拖住它，
    // 因此单独开一个作用域：到点不再等它，任务就能照常往前走并收尾。
    val probeScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    try {
        var cursor = 0
        while (cursor < total) {
            if (respectPlaybackGate) {
                PlaybackScanGate.awaitResume(remaining = total - done)
            }
            // 每批重新取并发：播放会话可能在本批之间开始/结束，批大小跟着变，
            // 否则一批里 4 条挤在播放期的 1 个许可后面，后面的会被误判成超时
            val batchSize = ProbeRuntime.concurrency().coerceAtMost(concurrency).coerceAtLeast(1)
            val batch = unique.subList(cursor, (cursor + batchSize).coerceAtMost(total))
            cursor += batch.size
            // 同一批共用同一个等待预算：慢的那条不额外挤占后一条的时间
            val deadline = System.nanoTime() + itemTimeoutMs * 1_000_000L
            val running = batch.map { item -> item to probeScope.async { probe(item) } }
            for ((item, deferred) in running) {
                val budgetMs = ((deadline - System.nanoTime()) / 1_000_000L).coerceAtLeast(1L)
                val result = withTimeoutOrNull(budgetMs) { deferred.await() }
                    ?: StreamProbeResult(
                        url = urlOf(item),
                        outcome = ProbeOutcome.TIMEOUT,
                        error = "探针 ${itemTimeoutMs}ms 未返回",
                    )
                handle(item, result)
                done++
                onProgress(done, total)
                // 播放期间每条之间留一点间隔：降级是「放慢」，不是「一起上」
                val gap = ProbeRuntime.itemDelayMs()
                if (gap > 0 && done < total) delay(gap)
            }
        }
    } finally {
        // 被取消或已跑完：把还挂着的探针从作用域上摘掉（阻塞中的调用只能自己退出，
        // 但不再有协程等它，也不会再往调用方的进度里写东西）
        probeScope.cancel()
    }
    return done
}

/** 探针异常统一收敛成 CANCELLED 结果；协程取消必须原样上抛，否则取消后批次还会继续跑 */
internal suspend fun probeQuietly(
    url: String,
    wantFrame: Boolean,
    maxEdge: Int,
    source: String,
): StreamProbeResult = try {
    StreamProbe.probe(url = url, maxEdge = maxEdge, wantFrame = wantFrame, source = source)
} catch (e: kotlinx.coroutines.CancellationException) {
    throw e
} catch (t: Throwable) {
    StreamProbeResult(url = url, outcome = ProbeOutcome.CANCELLED, error = t.javaClass.simpleName)
}
