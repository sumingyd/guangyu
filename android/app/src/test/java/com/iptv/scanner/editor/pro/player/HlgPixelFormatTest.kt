package com.iptv.scanner.editor.pro.player

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * HLG 推断的像素格式解析测试。
 *
 * `video-format` 是编码名（hevc/h264），拿它算位深会得到 0，
 * 于是未声明 HDR 的 10bit 流永远不会命中自动推断。这里锁定两条规则：
 * 优先取 `video-params/pixelformat`，以及位深映射与 Python 侧保持一致。
 */
class HlgPixelFormatTest {

    @Test
    fun `10bit 像素格式识别为 10`() {
        assertEquals(10, HlgPixelFormat.bitDepth("yuv420p10"))
        assertEquals(10, HlgPixelFormat.bitDepth("p010"))
        assertEquals(10, HlgPixelFormat.bitDepth("p210"))
        assertEquals(10, HlgPixelFormat.bitDepth("gray10"))
    }

    @Test
    fun `8bit 像素格式识别为 8`() {
        assertEquals(8, HlgPixelFormat.bitDepth("nv12"))
        assertEquals(8, HlgPixelFormat.bitDepth("yuv420p"))
        assertEquals(8, HlgPixelFormat.bitDepth("yuvj420p"))
    }

    @Test
    fun `带端序后缀的高位深格式`() {
        assertEquals(12, HlgPixelFormat.bitDepth("yuv444p12le"))
        assertEquals(16, HlgPixelFormat.bitDepth("p016"))
        assertEquals(10, HlgPixelFormat.bitDepth("yuv420p10be"))
    }

    @Test
    fun `编码名无法给出位深`() {
        // 旧实现把 video-format 直接传下去，hevc 会被算成 0 导致推断不命中
        assertEquals(0, HlgPixelFormat.bitDepth("hevc"))
        assertEquals(0, HlgPixelFormat.bitDepth("h264"))
        assertEquals(0, HlgPixelFormat.bitDepth(""))
        assertEquals(0, HlgPixelFormat.bitDepth(null))
    }

    @Test
    fun `优先取 pixelformat 而非编码名`() {
        assertEquals("yuv420p10", HlgPixelFormat.resolve("yuv420p10", "hevc"))
        assertEquals("p010", HlgPixelFormat.resolve(" P010 ", "hevc"))
    }

    @Test
    fun `pixelformat 缺失时退回 video-format`() {
        assertEquals("hevc", HlgPixelFormat.resolve("", "hevc"))
        assertEquals("hevc", HlgPixelFormat.resolve(null, " HEVC "))
        assertEquals("", HlgPixelFormat.resolve(null, null))
        assertEquals("", HlgPixelFormat.resolve("", "  "))
    }

    @Test
    fun `10bit 流组合解析后位深为 10`() {
        // 模拟真实链路：pixelformat 与 video-format 一起读，最终要把 10 传给 Python
        val fmt = HlgPixelFormat.resolve("yuv420p10", "hevc")
        assertEquals(10, HlgPixelFormat.bitDepth(fmt))
    }

    @Test
    fun `8bit 流组合解析后位深为 8`() {
        val fmt = HlgPixelFormat.resolve("nv12", "h264")
        assertEquals(8, HlgPixelFormat.bitDepth(fmt))
    }

    @Test
    fun `pixelformat 缺失的 10bit 流仍退回 0 而不是误判 8`() {
        // 只有编码名时不能猜：保持 0，让 Python 侧按“未知位深”走保守分支
        val fmt = HlgPixelFormat.resolve("", "hevc")
        assertEquals("hevc", fmt)
        assertEquals(0, HlgPixelFormat.bitDepth(fmt))
    }

    @Test
    fun `mediacodec 硬解时用 hw-pixelformat 识别位深`() {
        val tenBit = HlgPixelFormat.resolve("mediacodec", "p010", "hevc")
        assertEquals("p010", tenBit)
        assertEquals(10, HlgPixelFormat.bitDepth(tenBit))

        val eightBit = HlgPixelFormat.resolve(" MEDIACODEC ", " NV12 ", "h264")
        assertEquals("nv12", eightBit)
        assertEquals(8, HlgPixelFormat.bitDepth(eightBit))
    }

    @Test
    fun `软件像素格式优先于 hw-pixelformat`() {
        val fmt = HlgPixelFormat.resolve("yuv420p10", "p010", "hevc")
        assertEquals("yuv420p10", fmt)
        assertEquals(10, HlgPixelFormat.bitDepth(fmt))
    }

    @Test
    fun `主像素格式缺失时可用 hw-pixelformat`() {
        val fmt = HlgPixelFormat.resolve("", "p010", "hevc")
        assertEquals("p010", fmt)
        assertEquals(10, HlgPixelFormat.bitDepth(fmt))
    }

    @Test
    fun `mediacodec 没有 hw-pixelformat 时保持未知`() {
        val fmt = HlgPixelFormat.resolve("mediacodec", null, "hevc")
        // mediacodec 是编解码器名而不是像素格式：拿不到底层格式就按未知处理
        assertEquals("", fmt)
        assertEquals(0, HlgPixelFormat.bitDepth(fmt))
    }

    @Test
    fun `describe 区分属性不可用与读到空值`() {
        val unavailable = HlgPixelFormat.describe(
            pixelFormatProp = null,
            hwPixelFormatProp = null,
            hwRequested = true,
            videoFormatProp = "hevc",
        )
        assertEquals(HlgPixelFormat.PropState.UNAVAILABLE, unavailable.pixelState)
        assertEquals(HlgPixelFormat.PropState.UNAVAILABLE, unavailable.hwState)
        assertTrue(unavailable.logText().contains("unavailable"))

        val empty = HlgPixelFormat.describe(
            pixelFormatProp = "mediacodec",
            hwPixelFormatProp = "",
            hwRequested = true,
            videoFormatProp = "hevc",
        )
        assertEquals(HlgPixelFormat.PropState.OK, empty.pixelState)
        assertEquals(HlgPixelFormat.PropState.EMPTY, empty.hwState)
        assertTrue(empty.logText().contains("hwPixel=''(empty)"))
        assertTrue(empty.logText().contains("fmt=''"))

        val notRequested = HlgPixelFormat.describe(
            pixelFormatProp = "yuv420p10",
            hwPixelFormatProp = null,
            hwRequested = false,
            videoFormatProp = "hevc",
        )
        assertEquals(HlgPixelFormat.PropState.NOT_REQUESTED, notRequested.hwState)
        assertEquals("yuv420p10", notRequested.resolved)
    }
}
