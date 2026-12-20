package com.iptv.scanner.editor.pro.ui

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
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
}
