package com.iptv.scanner.editor.pro.player

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * ProgressHelper 的纯逻辑测试：本地文件判定与直播缓冲区间判定
 * 直接决定「进度条能不能 seek」，错了会把直播 seek 打到缓冲外。
 */
class ProgressHelperTest {

    @Test
    fun `网络与组播地址不是本地文件`() {
        assertFalse(ProgressHelper.isLocalFile("http://192.168.50.18:20231/rtp/239.21.2.152:5002"))
        assertFalse(ProgressHelper.isLocalFile("rtp://239.21.2.152:5002"))
        assertFalse(ProgressHelper.isLocalFile("udp://239.0.0.1:1234"))
        assertFalse(ProgressHelper.isLocalFile(""))
    }

    @Test
    fun `file 与 content 协议视为本地文件`() {
        assertTrue(ProgressHelper.isLocalFile("file:///storage/emulated/0/GuangYu/a.mkv"))
        assertTrue(ProgressHelper.isLocalFile("content://com.android.providers.media.documents/x"))
        assertTrue(ProgressHelper.isLocalFile("/storage/emulated/0/GuangYu/a.mkv"))
    }

    @Test
    fun `缓冲区间覆盖当前播放点及其前后容差`() {
        assertTrue(ProgressHelper.isInBufferRange(100.0, 10.0, 90.0, 100.0))
        assertTrue(ProgressHelper.isInBufferRange(100.0, 10.0, 90.0, 95.0))
        assertFalse(ProgressHelper.isInBufferRange(100.0, 10.0, 90.0, 200.0))
    }

    @Test
    fun `缓冲不足两秒时不认为目标位置在缓冲内`() {
        assertFalse(ProgressHelper.isInBufferRange(100.0, 1.5, 90.0, 100.0))
    }

    @Test
    fun `seek 目标不会小于零且落在缓冲内时被标记`() {
        val (target, inBuffer) = ProgressHelper.computeSeekTarget(
            offsetSec = 30,
            mpvTimePos = 10.0,
            cacheDuration = 60.0,
            cacheTime = 0.0,
        )
        assertEquals(0.0, target, 0.0001)
        assertTrue(inBuffer)
    }
}
