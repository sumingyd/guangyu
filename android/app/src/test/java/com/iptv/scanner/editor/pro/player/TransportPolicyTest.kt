package com.iptv.scanner.editor.pro.player

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * RTSP 传输自适配的纯逻辑测试：默认值、记忆、翻转次数与冷却。
 *
 * 这里钉住的是「不能和换源逻辑打架」：每 URL 只翻一次、有冷却、有会话总次数，
 * 手选 tcp/udp 时永不自动翻转。
 */
class TransportPolicyTest {

    @Test
    fun `未知设置按自动处理`() {
        assertEquals(TransportPolicy.MODE_AUTO, TransportPolicy.normalize(null))
        assertEquals(TransportPolicy.MODE_AUTO, TransportPolicy.normalize(""))
        assertEquals(TransportPolicy.MODE_AUTO, TransportPolicy.normalize("lavf"))
        assertEquals(TransportPolicy.MODE_UDP, TransportPolicy.normalize("UDP"))
    }

    @Test
    fun `只有 rtsp 受影响`() {
        assertTrue(TransportPolicy.isRtspUrl("rtsp://10.0.0.2/live"))
        assertTrue(TransportPolicy.isRtspUrl("RTSP://10.0.0.2/live"))
        assertFalse(TransportPolicy.isRtspUrl("udp://239.0.0.1:1234"))
        assertFalse(TransportPolicy.isRtspUrl("http://host/a.ts"))
    }

    @Test
    fun `自动模式先试 TCP 手选原样返回`() {
        assertEquals(TransportPolicy.MODE_TCP, TransportPolicy.resolve("auto", null))
        assertEquals(TransportPolicy.MODE_UDP, TransportPolicy.resolve("auto", "udp"))
        assertEquals(TransportPolicy.MODE_UDP, TransportPolicy.resolve("udp", null))
        assertEquals(TransportPolicy.MODE_TCP, TransportPolicy.resolve("tcp", "udp"))
    }

    @Test
    fun `host 解析`() {
        assertEquals("10.0.0.2", TransportPolicy.hostOf("rtsp://10.0.0.2:554/live?a=1"))
        assertEquals("cam.local", TransportPolicy.hostOf("rtsp://user:pw@cam.local/live"))
        assertEquals("::1", TransportPolicy.hostOf("rtsp://[::1]:554/live"))
        assertEquals("", TransportPolicy.hostOf("/sdcard/a.ts"))
    }

    @Test
    fun `自动模式失败后换成另一种传输`() {
        val next = TransportPolicy.fallback(
            TransportPolicy.FallbackState(
                mode = "auto", usedTransport = "tcp", alreadyTriedForUrl = false,
                sessionFallbacks = 0, lastFallbackAtMs = 0L, nowMs = 10_000L,
            )
        )
        assertEquals("udp", next)
    }

    @Test
    fun `手动模式永不自动翻转`() {
        assertNull(
            TransportPolicy.fallback(
                TransportPolicy.FallbackState(
                    mode = "udp", usedTransport = "udp", alreadyTriedForUrl = false,
                    sessionFallbacks = 0, lastFallbackAtMs = 0L, nowMs = 10_000L,
                )
            )
        )
        assertNull(
            TransportPolicy.fallback(
                TransportPolicy.FallbackState(
                    mode = "tcp", usedTransport = "tcp", alreadyTriedForUrl = false,
                    sessionFallbacks = 0, lastFallbackAtMs = 0L, nowMs = 10_000L,
                )
            )
        )
    }

    @Test
    fun `同一个 URL 只翻一次`() {
        assertNull(
            TransportPolicy.fallback(
                TransportPolicy.FallbackState(
                    mode = "auto", usedTransport = "tcp", alreadyTriedForUrl = true,
                    sessionFallbacks = 1, lastFallbackAtMs = 0L, nowMs = 10_000L,
                )
            )
        )
    }

    @Test
    fun `冷却期内不翻`() {
        assertNull(
            TransportPolicy.fallback(
                TransportPolicy.FallbackState(
                    mode = "auto", usedTransport = "tcp", alreadyTriedForUrl = false,
                    sessionFallbacks = 1, lastFallbackAtMs = 10_000L,
                    nowMs = 10_000L + TransportPolicy.FALLBACK_COOLDOWN_MS - 1,
                )
            )
        )
        assertEquals(
            "udp",
            TransportPolicy.fallback(
                TransportPolicy.FallbackState(
                    mode = "auto", usedTransport = "tcp", alreadyTriedForUrl = false,
                    sessionFallbacks = 1, lastFallbackAtMs = 10_000L,
                    nowMs = 10_000L + TransportPolicy.FALLBACK_COOLDOWN_MS,
                )
            )
        )
    }

    @Test
    fun `会话总次数到顶后不再翻`() {
        assertNull(
            TransportPolicy.fallback(
                TransportPolicy.FallbackState(
                    mode = "auto", usedTransport = "tcp", alreadyTriedForUrl = false,
                    sessionFallbacks = TransportPolicy.MAX_FALLBACKS_PER_SESSION,
                    lastFallbackAtMs = 0L, nowMs = 10_000L,
                )
            )
        )
    }
}
