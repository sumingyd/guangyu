package com.iptv.scanner.editor.pro.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 任务进度提示的两条判定：按页面归属过滤，以及把频道数据 / 节目单合并成一条。
 *
 * 这两条都在界面之外就能验证，所以固化成用例：
 * - 归属决定「看不看得见」，播放页 / 全屏一律不给显示；
 * - 两个归属同时在跑时合成一条，各自计数都要在、都要能分清是谁的；
 * - 合并后的进度线只在两边都有确定进度时才给分数。
 */
class TaskProgressChipTest {

    private fun channel(done: Int, total: Int) = TaskProgress(
        title = "正在读取频道信息",
        scope = TaskScope.CHANNEL_LIST,
        done = done,
        total = total,
    )

    private fun epg(done: Int, total: Int) = TaskProgress(
        title = "正在加载节目单数据",
        scope = TaskScope.EPG,
        done = done,
        total = total,
    )

    @Test
    fun `channel list page allows both scopes`() {
        val chip = taskProgressChip(listOf(channel(12, 50), epg(3, 7)), TaskProgressPage.CHANNEL_LIST)
        assertEquals(2, chip.items.size)
    }

    @Test
    fun `epg panel only shows the epg task`() {
        val chip = taskProgressChip(listOf(channel(12, 50), epg(3, 7)), TaskProgressPage.EPG_PANEL)
        assertEquals(listOf(TaskScope.EPG), chip.items.map { it.scope })
    }

    @Test
    fun `player fullscreen and other pages show nothing`() {
        val all = listOf(channel(12, 50), epg(3, 7))
        assertTrue(taskProgressChip(all, TaskProgressPage.HIDDEN).isEmpty)
        assertTrue("没有任务时也不该有内容", taskProgressChip(emptyList(), TaskProgressPage.CHANNEL_LIST).isEmpty)
    }

    @Test
    fun `single task keeps its full title`() {
        val chip = taskProgressChip(listOf(channel(12, 50)), TaskProgressPage.CHANNEL_LIST)
        assertEquals("正在读取频道信息 12/50", chip.text)
    }

    @Test
    fun `merged text keeps both counts and both scope labels`() {
        val chip = taskProgressChip(listOf(channel(12, 50), epg(3, 7)), TaskProgressPage.CHANNEL_LIST)
        assertEquals("频道 12/50 · 节目单 3/7", chip.text)
        // 合并后不能再摆两条完整标题，否则最窄屏放不下
        assertFalse(chip.text.contains("正在"))
    }

    @Test
    fun `merged text is ordered by scope`() {
        val chip = taskProgressChip(listOf(epg(3, 7), channel(12, 50)), TaskProgressPage.CHANNEL_LIST)
        assertEquals(listOf(TaskScope.CHANNEL_LIST, TaskScope.EPG), chip.items.map { it.scope })
    }

    @Test
    fun `merged fraction is the sum of both tasks`() {
        val chip = taskProgressChip(listOf(channel(12, 50), epg(3, 7)), TaskProgressPage.CHANNEL_LIST)
        assertEquals(15f / 57f, chip.fraction!!, 0.0001f)
    }

    @Test
    fun `merged fraction needs both tasks to be determinate`() {
        // 节目单只回了「加载中」（total=0）：合并后不再给分数，只转小圈
        val chip = taskProgressChip(listOf(channel(12, 50), epg(0, 0)), TaskProgressPage.CHANNEL_LIST)
        assertNull(chip.fraction)
        assertTrue(chip.spinning)
        assertEquals("频道 12/50 · 节目单 …", chip.text)
    }

    @Test
    fun `failed task exposes retry and drops the fraction`() {
        val failed = TaskProgress(
            title = "预览图获取失败",
            scope = TaskScope.CHANNEL_LIST,
            done = 20,
            total = 50,
            failed = true,
            retry = TaskRetry.THUMBNAIL,
        )
        val chip = taskProgressChip(listOf(failed), TaskProgressPage.CHANNEL_LIST)
        assertEquals(TaskRetry.THUMBNAIL, chip.retry)
        assertNull(chip.fraction)
        assertFalse("失败态不转圈，等用户点重试", chip.spinning)
        assertEquals("预览图获取失败", chip.text)
    }

    @Test
    fun `merge keeps the scope label when the failed task is merged with another`() {
        val failed = TaskProgress(
            title = "预览图获取失败",
            scope = TaskScope.CHANNEL_LIST,
            done = 20,
            total = 50,
            failed = true,
            retry = TaskRetry.THUMBNAIL,
        )
        val chip = taskProgressChip(listOf(failed, epg(3, 7)), TaskProgressPage.CHANNEL_LIST)
        assertEquals("频道 失败 · 节目单 3/7", chip.text)
        assertEquals(TaskRetry.THUMBNAIL, chip.retry)
    }
}
