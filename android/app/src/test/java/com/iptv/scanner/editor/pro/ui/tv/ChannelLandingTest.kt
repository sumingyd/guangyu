package com.iptv.scanner.editor.pro.ui.tv

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * 呼出频道列表时的落点：必须停在正在播的那条，挡掉时退到同分组位置，而不是无关的顶部。
 */
class ChannelLandingTest {

    @Test
    fun `playing channel lands on its own row`() {
        val landing = resolveChannelLandingIndex(
            itemIndices = listOf(5, 6, 7, 8),
            itemGroups = listOf("", "", "", ""),
            currentIdx = 7,
            currentGroup = ""
        )
        assertEquals(2, landing)
    }

    @Test
    fun `exact match wins over same group fallback`() {
        val landing = resolveChannelLandingIndex(
            itemIndices = listOf(1, 2, 3, 4),
            itemGroups = listOf("体育", "体育", "体育", "体育"),
            currentIdx = 3,
            currentGroup = "体育"
        )
        assertEquals(2, landing)
    }

    @Test
    fun `playing channel filtered out falls back to same group`() {
        // 搜索词把正在播的那条挡掉，但同分组的其他条目还在结果里：落到同分组第一条
        val landing = resolveChannelLandingIndex(
            itemIndices = listOf(0, 1, 9, 10),
            itemGroups = listOf("新闻", "体育", "体育", "电影"),
            currentIdx = 2,
            currentGroup = "体育"
        )
        assertEquals(1, landing)
    }

    @Test
    fun `playing channel in another group falls back to current group top`() {
        // 当前列表是「新闻」分组，播放频道在「体育」：列表里没有同分组条目，回到顶部
        val landing = resolveChannelLandingIndex(
            itemIndices = listOf(0, 1, 2),
            itemGroups = listOf("新闻", "新闻", "新闻"),
            currentIdx = 8,
            currentGroup = "体育"
        )
        assertEquals(0, landing)
    }

    @Test
    fun `ungrouped playing channel does not match stray empty groups`() {
        val landing = resolveChannelLandingIndex(
            itemIndices = listOf(0, 1, 2),
            itemGroups = listOf("", "", ""),
            currentIdx = 9,
            currentGroup = ""
        )
        assertEquals(0, landing)
    }

    @Test
    fun `no playback starts from top`() {
        val landing = resolveChannelLandingIndex(
            itemIndices = listOf(3, 4, 5),
            itemGroups = listOf("体育", "体育", "体育"),
            currentIdx = -1,
            currentGroup = ""
        )
        assertEquals(0, landing)
    }

    @Test
    fun `empty list has no landing`() {
        val landing = resolveChannelLandingIndex(
            itemIndices = emptyList(),
            itemGroups = emptyList(),
            currentIdx = 2,
            currentGroup = "体育"
        )
        assertEquals(-1, landing)
    }
}
