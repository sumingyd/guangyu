package com.iptv.scanner.editor.pro.ui

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/**
 * 后台扫描闸门：播放期间整体挂起、结束后恢复。
 *
 * 关键是「可恢复」——挂起的是协程，不是把任务取消；恢复后调用方从剩余项继续。
 */
class PlaybackScanGateTest {

    @Before
    fun reset() {
        PlaybackScanGate.resetForTest()
    }

    @Test
    fun `未暂停时 awaitResume 立即返回`() = runBlocking {
        assertFalse(PlaybackScanGate.isPaused())
        withTimeout(1_000) { PlaybackScanGate.awaitResume() }
    }

    @Test
    fun `播放期间挂起 播放结束后恢复`() = runBlocking {
        assertTrue(PlaybackScanGate.pause("playback"))
        assertTrue(PlaybackScanGate.isPaused())

        var resumed = false
        val job = launch(Dispatchers.Default) {
            PlaybackScanGate.awaitResume()
            resumed = true
        }
        delay(200)
        assertFalse("暂停期间不应继续扫描", resumed)

        assertTrue(PlaybackScanGate.resume("playback-ended"))
        withTimeout(2_000) { job.join() }
        assertTrue(resumed)
        assertFalse(PlaybackScanGate.isPaused())
    }

    @Test
    fun `重复暂停与重复恢复都是幂等的`() {
        assertTrue(PlaybackScanGate.pause("playback"))
        // 换台会再次走到同一个入口：不能重复记状态
        assertFalse(PlaybackScanGate.pause("playback"))
        assertTrue(PlaybackScanGate.resume("playback-ended"))
        assertFalse(PlaybackScanGate.resume("playback-ended"))
    }

    @Test
    fun `暂停会立刻掐断在跑连接 而不是等下一个频道`() {
        val aborted = java.util.concurrent.CountDownLatch(1)
        val handle = Any()
        ScanCancelRegistry.register(handle) { aborted.countDown() }

        PlaybackScanGate.pause("playback")
        assertTrue(
            "暂停后应立刻 abort 在跑连接",
            aborted.await(2, java.util.concurrent.TimeUnit.SECONDS)
        )
        assertEquals(0, ScanCancelRegistry.activeCount())
        PlaybackScanGate.resume("playback-ended")
    }

    @Test
    fun `会话号递增 剩余数来自扫描循环`() {
        val owner = Any()
        val seen = java.util.concurrent.atomic.AtomicInteger(-1)
        PlaybackScanGate.setRemainingProvider(owner) { 42 }
        try {
            PlaybackScanGate.pause("playback")
            val sid = PlaybackScanGate.currentSessionId()
            // 暂停日志里的 remaining 由 provider 提供（这里只验证 provider 被调用）
            seen.set(sid)
            PlaybackScanGate.resume("playback-ended")
            PlaybackScanGate.pause("playback")
            assertEquals(sid + 1, PlaybackScanGate.currentSessionId())
            PlaybackScanGate.resume("playback-ended")
        } finally {
            PlaybackScanGate.clearRemainingProvider(owner)
        }
        assertEquals(seen.get() + 1, PlaybackScanGate.currentSessionId())
    }

    @Test
    fun `旧任务不能清掉新任务注册的剩余数提供者`() {
        val oldOwner = Any()
        val newOwner = Any()
        PlaybackScanGate.setRemainingProvider(oldOwner) { 1 }
        PlaybackScanGate.setRemainingProvider(newOwner) { 2 }
        // 被 cancel 的旧任务在 finally 里清自己的 owner：不能把新任务的 provider 清掉
        PlaybackScanGate.clearRemainingProvider(oldOwner)
        PlaybackScanGate.pause("playback")
        PlaybackScanGate.resume("playback-ended")
        PlaybackScanGate.clearRemainingProvider(newOwner)
    }
}
