package com.iptv.scanner.editor.pro.ui.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/**
 * 数字键选台的编号解析：必须按"当前可见列表"定位，而不是全量频道表。
 */
class ChannelNumberResolverTest {

    @Test
    fun `first number maps to first visible channel`() {
        val hit = ChannelNumberResolver.resolve(1, listOf(7, 3, 9))
        assertEquals(7, hit?.channelIndex)
        assertEquals(3, hit?.candidateCount)
    }

    @Test
    fun `middle number uses visible order not global index`() {
        // 全量表里 3 号是第 2 个可见频道 —— 命中 3，而不是 3 号下标
        val hit = ChannelNumberResolver.resolve(2, listOf(7, 3, 9))
        assertEquals(3, hit?.channelIndex)
    }

    @Test
    fun `last in range is accepted`() {
        val hit = ChannelNumberResolver.resolve(3, listOf(7, 3, 9))
        assertEquals(9, hit?.channelIndex)
    }

    @Test
    fun `out of range returns null`() {
        assertNull(ChannelNumberResolver.resolve(4, listOf(7, 3, 9)))
        assertNull(ChannelNumberResolver.resolve(99, listOf(7, 3, 9)))
    }

    @Test
    fun `non positive number returns null`() {
        assertNull(ChannelNumberResolver.resolve(0, listOf(1, 2)))
        assertNull(ChannelNumberResolver.resolve(-3, listOf(1, 2)))
    }

    @Test
    fun `empty visible list returns null`() {
        assertNull(ChannelNumberResolver.resolve(1, emptyList()))
    }

    @Test
    fun `identity mapping keeps behavior for unfiltered list`() {
        val all = (0 until 5).toList()
        assertEquals(0, ChannelNumberResolver.resolve(1, all)?.channelIndex)
        assertEquals(4, ChannelNumberResolver.resolve(5, all)?.channelIndex)
    }
}
