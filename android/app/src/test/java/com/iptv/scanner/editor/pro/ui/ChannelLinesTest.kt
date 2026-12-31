package com.iptv.scanner.editor.pro.ui

import com.iptv.scanner.editor.pro.data.IptvChannel
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * 一个标题多地址（多线路）在安卓侧的纯逻辑：
 * 线路列表的顺序、去重、旧数据兼容，以及「线路 i/n」的位置标签。
 */
class ChannelLinesTest {

    @Test
    fun `旧数据没有线路字段时按单线路处理`() {
        val legacy = IptvChannel(name = "CCTV-1", url = "http://a/1")

        assertEquals(listOf("http://a/1"), legacy.playableUrls())
        assertEquals("", legacy.lineLabel())
    }

    @Test
    fun `线路顺序与字段一致且不发散`() {
        val channel = IptvChannel(
            name = "CCTV-1",
            url = "http://a/1",
            urls = listOf("http://a/1", "http://a/2", "http://a/3"),
        )

        assertEquals(listOf("http://a/1", "http://a/2", "http://a/3"), channel.playableUrls())
    }

    @Test
    fun `首选线路不在线路表里时补在最前`() {
        val channel = IptvChannel(name = "CCTV-1", url = "http://a/1",
            urls = listOf("http://a/2", "http://a/3"))

        assertEquals(listOf("http://a/1", "http://a/2", "http://a/3"), channel.playableUrls())
    }

    @Test
    fun `线路位置标签按原始顺序计算`() {
        val channel = IptvChannel(name = "CCTV-1", url = "http://a/1",
            urls = listOf("http://a/1", "http://a/2", "http://a/3"))

        assertEquals("1/3", channel.lineLabel())
        // 换到第二条线路后（url 已换成该线路），位置仍是 2/3
        assertEquals("2/3", channel.lineLabelFor("http://a/2"))
        assertEquals("3/3", channel.lineLabelFor("http://a/3"))
    }

    @Test
    fun `单线路不显示线路标签`() {
        val channel = IptvChannel(name = "CCTV-1", url = "http://a/1",
            urls = listOf("http://a/1"))

        assertEquals("", channel.lineLabel())
        assertEquals("", channel.lineLabelFor("http://a/1"))
    }
}
