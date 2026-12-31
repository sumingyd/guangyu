package com.iptv.scanner.editor.pro.ui.tv

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 零频道空态判据。
 *
 * 两个结论要同时成立：
 * 1) 引导卡片只在"后端确认确实没有频道"时出现，加载中不误报；
 * 2) 底栏等 chrome 覆盖的范围更大——启动还没拿到任何频道的那段时间也要让位，
 *    否则底栏会先组合出来再随自动隐藏收起（空态里"闪一下"的来源）；
 * 3) 已经加载到频道条目时一律不让位，"有频道但分组/搜索为空"不能被当成零频道。
 */
class TvZeroChannelTest {

    private val coldStart = TvZeroChannelInput()

    private val initedZeroChannels = TvZeroChannelInput(
        statusKnown = true,
        inited = true,
        channelsTotal = 0
    )

    private val sourceLoadingNoChannel = TvZeroChannelInput(
        statusKnown = true,
        inited = true,
        sourceLoading = true,
        channelsTotal = 0
    )

    private val channelsReady = TvZeroChannelInput(
        statusKnown = true,
        inited = true,
        channelsTotal = 12,
        loadedChannels = 12
    )

    /** 有频道，只是当前分组 / 搜索词过滤后列表为空：loadedChannels 仍是完整列表的条数 */
    private val emptyGroupWithChannels = TvZeroChannelInput(
        statusKnown = true,
        inited = true,
        channelsTotal = 12,
        loadedChannels = 12
    )

    @Test
    fun `cold start before status hides chrome but not guide`() {
        assertTrue(TvZeroChannel.shouldHidePlayerChrome(coldStart))
        assertFalse(TvZeroChannel.shouldShowGuide(coldStart))
    }

    @Test
    fun `inited without any channel shows guide and hides chrome`() {
        assertTrue(TvZeroChannel.shouldShowGuide(initedZeroChannels))
        assertTrue(TvZeroChannel.shouldHidePlayerChrome(initedZeroChannels))
    }

    @Test
    fun `source loading without channel hides chrome but keeps guide off`() {
        assertFalse(TvZeroChannel.shouldShowGuide(sourceLoadingNoChannel))
        assertTrue(TvZeroChannel.shouldHidePlayerChrome(sourceLoadingNoChannel))
    }

    @Test
    fun `channels ready restores normal chrome`() {
        assertFalse(TvZeroChannel.shouldShowGuide(channelsReady))
        assertFalse(TvZeroChannel.shouldHidePlayerChrome(channelsReady))
    }

    @Test
    fun `empty group with channels is not zero channel state`() {
        assertFalse(TvZeroChannel.shouldShowGuide(emptyGroupWithChannels))
        assertFalse(TvZeroChannel.shouldHidePlayerChrome(emptyGroupWithChannels))
    }

    @Test
    fun `chrome stays visible when channels arrived while source still loading`() {
        val input = TvZeroChannelInput(
            statusKnown = true,
            inited = true,
            sourceLoading = true,
            channelsTotal = 12,
            loadedChannels = 12
        )
        assertFalse(TvZeroChannel.shouldHidePlayerChrome(input))
    }

    @Test
    fun `not inited yet keeps chrome hidden`() {
        val input = TvZeroChannelInput(statusKnown = true, inited = false, channelsTotal = 0)
        assertTrue(TvZeroChannel.shouldHidePlayerChrome(input))
        assertFalse(TvZeroChannel.shouldShowGuide(input))
    }
}
