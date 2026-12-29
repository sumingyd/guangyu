package com.iptv.scanner.editor.pro.ui

import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.player.probe.ProbeOutcome
import com.iptv.scanner.editor.pro.player.probe.ProbeRuntime
import com.iptv.scanner.editor.pro.player.probe.StreamProbe
import com.iptv.scanner.editor.pro.player.probe.StreamProbeResult
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope

/**
 * 探针批处理：低并发 + 播放会话挂起 + 同 URL 去重。
 *
 * 三条约束都在这里兜住，调用方（预览图、媒体信息）不用各写一遍：
 * 1. 并发 [ProbeRuntime.MAX_CONCURRENCY]（2）：一次只跑两条真实媒体连接；
 *    FCC 代理对同一 URL 的单播配额是有限的，多开连接会让起播变慢（历史现场坑）。
 * 2. 播放会话期间 [PlaybackScanGate] 整体挂起：只挂起协程，不阻塞线程，
 *    已完成的缓存与进度都保留，播放结束后从剩余项继续。
 * 3. 同一 URL 只探一次：频道列表里同名多路流很常见，重复探测等于自己跟自己抢配额。
 *
 * @return 实际探测的条数（去重后）
 */
internal suspend fun <T> forEachProbed(
    items: List<T>,
    urlOf: (T) -> String,
    concurrency: Int = ProbeRuntime.MAX_CONCURRENCY,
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
    coroutineScope {
        for (batch in unique.chunked(concurrency.coerceAtLeast(1))) {
            PlaybackScanGate.awaitResume(remaining = total - done)
            val results = batch
                .map { item -> async { item to probe(item) } }
                .awaitAll()
            for ((item, result) in results) {
                handle(item, result)
                done++
                onProgress(done, total)
            }
        }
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
