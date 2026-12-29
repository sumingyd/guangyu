package com.iptv.scanner.editor.pro.ui

import com.iptv.scanner.editor.pro.player.probe.ProbeOutcome
import com.iptv.scanner.editor.pro.player.probe.StreamProbeResult
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/**
 * 探针批次收尾：任何一条探针卡死（阻塞原生调用收不到取消）都只能算它自己超时，
 * 不能拖住整批、更不能让调用方的 `finally` 走不到（底部进度条停在原地的现场根因）。
 */
class ProbeScanTest {

    @Before
    fun reset() {
        PlaybackScanGate.resetForTest()
    }

    /** 模拟 MediaExtractor.setDataSource：阻塞在原生调用里，协程取消进不去 */
    private fun blockingProbe(url: String, blockMs: Long = 5_000): StreamProbeResult {
        val end = System.currentTimeMillis() + blockMs
        while (System.currentTimeMillis() < end) Thread.sleep(20)
        return StreamProbeResult(url = url, outcome = ProbeOutcome.OK)
    }

    @Test
    fun `单条探针卡死时批次照样走完并推进进度`() = runBlocking {
        val items = listOf("ok-1", "stuck", "ok-2")
        val handled = mutableListOf<String>()
        var lastProgress = 0

        val probed = withTimeout(10_000) {
            forEachProbed(
                items = items,
                urlOf = { it },
                concurrency = 2,
                itemTimeoutMs = 300,
                probe = { url ->
                    if (url == "stuck") blockingProbe(url) else StreamProbeResult(url, ProbeOutcome.OK)
                },
                handle = { item, result -> handled += "$item:${result.outcome}" },
                onProgress = { done, _ -> lastProgress = done },
            )
        }

        assertEquals("卡死的探针不能吞掉后面的条目", 3, probed)
        assertEquals(listOf("ok-1:OK", "stuck:TIMEOUT", "ok-2:OK"), handled)
        assertEquals("进度必须推到结尾", 3, lastProgress)
    }

    @Test
    fun `任务取消时立刻收尾 不等卡死的探针`() = runBlocking {
        val job = launch(Dispatchers.Default) {
            forEachProbed(
                items = listOf("stuck-1", "stuck-2", "stuck-3", "stuck-4"),
                urlOf = { it },
                concurrency = 2,
                itemTimeoutMs = 60_000,
                probe = { url -> blockingProbe(url) },
                handle = { _, _ -> },
            )
        }
        delay(200)
        job.cancel()
        // 旧实现用 awaitAll 等整批：卡死的探针不返回，取消也收不到，join 会一直挂着
        withTimeout(3_000) { job.join() }
        assertTrue(job.isCancelled)
    }
}
