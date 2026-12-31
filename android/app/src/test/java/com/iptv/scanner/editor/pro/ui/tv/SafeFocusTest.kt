package com.iptv.scanner.editor.pro.ui.tv

import com.iptv.scanner.editor.pro.data.IptvEpgProgram
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 焦点兜底判据：必须区分"焦点树真空"和"边缘无候选"。
 *
 * 两者混为一谈时，用户在面板/网格边缘按方向键会被强行拉回视频区 ——
 * "切着切着焦点消失"的根源。
 */
class SafeFocusTest {

    @Test
    fun `empty focus tree with dpad resets to primary`() {
        val action = FocusRecovery.decide(
            FocusRecoveryInput(treeHasFocus = false, directionalOrConfirm = true)
        )
        assertEquals(FocusRecoveryAction.RESET_TO_PRIMARY, action)
    }

    @Test
    fun `edge without candidate keeps focus`() {
        val action = FocusRecovery.decide(
            FocusRecoveryInput(treeHasFocus = true, directionalOrConfirm = true)
        )
        assertEquals(FocusRecoveryAction.KEEP_FOCUS, action)
    }

    @Test
    fun `non directional key never resets focus`() {
        val action = FocusRecovery.decide(
            FocusRecoveryInput(treeHasFocus = false, directionalOrConfirm = false)
        )
        assertEquals(FocusRecoveryAction.KEEP_FOCUS, action)
    }

    @Test
    fun `non directional key keeps focus even when tree alive`() {
        val action = FocusRecovery.decide(
            FocusRecoveryInput(treeHasFocus = true, directionalOrConfirm = false)
        )
        assertEquals(FocusRecoveryAction.KEEP_FOCUS, action)
    }

    @Test
    fun `only the empty tree combination resets`() {
        val resets = mutableListOf<Pair<Boolean, Boolean>>()
        for (directional in listOf(false, true)) {
            for (hasFocus in listOf(false, true)) {
                if (FocusRecovery.decide(FocusRecoveryInput(hasFocus, directional)) ==
                    FocusRecoveryAction.RESET_TO_PRIMARY
                ) {
                    resets += hasFocus to directional
                }
            }
        }
        assertEquals(listOf(false to true), resets)
    }

    // -----------------------------------------------------------------
    // 分组列返回落点：从哪个分组进去，返回就落回哪个分组
    // -----------------------------------------------------------------

    @Test
    fun `return to source group lands on that row`() {
        val idx = resolveGroupReturnIndex(
            groups = listOf("新闻", "体育", "电影"),
            selectedGroup = "体育"
        )
        // 「全部」占第 0 项，体育是第 2 项
        assertEquals(2, idx)
    }

    @Test
    fun `return from all group lands on all row`() {
        assertEquals(0, resolveGroupReturnIndex(listOf("新闻", "体育"), ""))
    }

    @Test
    fun `source group missing from list falls back to all`() {
        // 切到本地页签后订阅分组被过滤掉，分组列里已经没有它：回到「全部」
        assertEquals(0, resolveGroupReturnIndex(listOf("本地"), "体育"))
        assertEquals(0, resolveGroupReturnIndex(emptyList(), "体育"))
    }

    // -----------------------------------------------------------------
    // 节目单列进入落点：直播落当前节目，回看落正在回看的节目
    // -----------------------------------------------------------------

    private val nowMs = 1_700_000_000_000L // 固定时刻，避免跨天抖动

    private fun program(title: String, startMs: Long, stopMs: Long, startText: String = "") =
        IptvEpgProgram(
            title = title,
            start = startText.ifEmpty { "prog-$startMs" },
            stop = "stop-$stopMs",
            startTs = startMs / 1000L,
            stopTs = stopMs / 1000L
        )

    @Test
    fun `live state lands on ongoing program`() {
        val programs = listOf(
            program("早间新闻", nowMs - 3 * 3600_000L, nowMs - 2 * 3600_000L),
            program("正在播出", nowMs - 600_000L, nowMs + 600_000L),
            program("接下来", nowMs + 600_000L, nowMs + 1800_000L)
        )
        assertEquals(1, resolveEpgLandingIndex(programs, nowMs))
    }

    @Test
    fun `catchup state lands on replayed program not the live one`() {
        val replayed = program("昨天的球赛", nowMs - 26 * 3600_000L, nowMs - 25 * 3600_000L)
        val programs = listOf(
            replayed,
            program("早间新闻", nowMs - 3 * 3600_000L, nowMs - 2 * 3600_000L),
            program("正在播出", nowMs - 600_000L, nowMs + 600_000L)
        )
        assertEquals(0, resolveEpgLandingIndex(programs, nowMs, replayed))
    }

    @Test
    fun `catchup program matched by start time when title text differs`() {
        // EPG 重拉后同一节目的 start 串被规整，靠开始时间戳仍然要能找到它
        val replayed = IptvEpgProgram(
            title = "电影 A",
            start = "2023-11-14T20:00:00+08:00",
            startTs = (nowMs - 30 * 3600_000L) / 1000L,
            stopTs = (nowMs - 28 * 3600_000L) / 1000L
        )
        val programs = listOf(
            program("早间新闻", nowMs - 3 * 3600_000L, nowMs - 2 * 3600_000L),
            IptvEpgProgram(
                title = "电影 A",
                start = "2023-11-14 20:00",
                startTs = (nowMs - 30 * 3600_000L) / 1000L,
                stopTs = (nowMs - 28 * 3600_000L) / 1000L
            )
        )
        assertEquals(1, resolveEpgLandingIndex(programs, nowMs, replayed))
    }

    @Test
    fun `catchup program missing from list falls back to live`() {
        val replayed = program("已下架节目", nowMs - 50 * 3600_000L, nowMs - 49 * 3600_000L)
        val programs = listOf(
            program("早间新闻", nowMs - 3 * 3600_000L, nowMs - 2 * 3600_000L),
            program("正在播出", nowMs - 600_000L, nowMs + 600_000L)
        )
        assertEquals(1, resolveEpgLandingIndex(programs, nowMs, replayed))
    }

    @Test
    fun `no matching program has no landing`() {
        assertEquals(-1, resolveEpgLandingIndex(emptyList(), nowMs))
        assertEquals(
            -1,
            resolveEpgLandingIndex(
                listOf(program("全部结束", nowMs - 5 * 3600_000L, nowMs - 4 * 3600_000L)),
                nowMs
            )
        )
    }

    // -----------------------------------------------------------------
    // 节目单覆盖范围：源里有没有"今天之前"的节目
    // -----------------------------------------------------------------

    @Test
    fun `only today programs detected as no earlier coverage`() {
        val programs = listOf(
            program("今天 00:00 起", startOfDayMs(nowMs), startOfDayMs(nowMs) + 1800_000L),
            program("今天稍后", nowMs, nowMs + 1800_000L)
        )
        assertFalse(epgHasProgramBeforeToday(programs, nowMs))
    }

    @Test
    fun `yesterday program counts as earlier coverage`() {
        val programs = listOf(
            program("昨天", startOfDayMs(nowMs) - 3600_000L, startOfDayMs(nowMs)),
            program("今天", nowMs, nowMs + 1800_000L)
        )
        assertTrue(epgHasProgramBeforeToday(programs, nowMs))
    }

    @Test
    fun `empty epg has no earlier coverage`() {
        assertFalse(epgHasProgramBeforeToday(emptyList(), nowMs))
    }
}
