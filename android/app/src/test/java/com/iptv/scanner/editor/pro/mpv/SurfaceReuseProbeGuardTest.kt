package com.iptv.scanner.editor.pro.mpv

import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 4K Surface 复用探测的取消门闩：取消后探测循环不得再读取 mpv 属性。
 */
class SurfaceReuseProbeGuardTest {

    @Test
    fun `取消后 token 不再 active，后续探测步骤不会执行`() {
        val guard = SurfaceReuseProbeGuard()
        val token = guard.begin(gen = 1)
        var mpvReads = 0

        fun probeStep() {
            if (!guard.isActive(token)) return
            mpvReads++
        }

        probeStep()
        guard.cancel()
        probeStep()
        probeStep()

        assertFalse(guard.isActive(token))
        assertTrue(mpvReads == 1)
    }

    @Test
    fun `新的探测代次会让旧 token 失效`() {
        val guard = SurfaceReuseProbeGuard()
        val oldToken = guard.begin(gen = 1)
        val newToken = guard.begin(gen = 2)

        assertFalse(guard.isActive(oldToken))
        assertTrue(guard.isActive(newToken))
        assertTrue(oldToken.cancelled)
    }

    @Test
    fun `取消没有活动探测时返回 null`() {
        val guard = SurfaceReuseProbeGuard()
        assertNull(guard.cancel())
    }

    @Test
    fun `正常结束清理当前 token，之后取消不会误报`() {
        val guard = SurfaceReuseProbeGuard()
        val token = guard.begin(gen = 3)
        guard.finish(token)

        assertFalse(guard.isActive(token))
        assertNull(guard.cancel())
    }
}
