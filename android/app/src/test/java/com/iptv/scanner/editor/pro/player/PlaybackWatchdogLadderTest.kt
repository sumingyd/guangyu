package com.iptv.scanner.editor.pro.player

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 看门狗阶梯的纯逻辑测试：每一级迁移、每个终态、以及"每路只允许一次"的预算。
 * 这些阈值/顺序就是现网起播行为，改错会直接表现为黑屏不报或乱弹提示。
 */
class PlaybackWatchdogLadderTest {

    private fun progress(
        generation: Long = 7L,
        currentGeneration: Long = 7L,
        elapsedMs: Long = 0L,
        frames: Int = 0,
        voConfigured: Boolean? = null,
        sizeKnown: Boolean = false,
        hasVideoTrack: Boolean = false,
        audioAlive: Boolean = false,
        pausedForCache: Boolean = false,
        embedPath: Boolean = false,
        attribution: Attribution? = null,
        transportRetryAvailable: Boolean = false,
        lastDone: PlaybackWatchdogLadder.Stage? = null,
        weakCheckArmed: Boolean = false,
        surfaceReusePending: Boolean = false,
        reloadUsed: Boolean = false,
        fallbackUsed: Boolean = false,
        terminalUsed: Boolean = false,
    ) = PlaybackWatchdogLadder.Progress(
        generation = generation,
        currentGeneration = currentGeneration,
        elapsedMs = elapsedMs,
        frames = frames,
        voConfigured = voConfigured,
        sizeKnown = sizeKnown,
        hasVideoTrack = hasVideoTrack,
        audioAlive = audioAlive,
        pausedForCache = pausedForCache,
        embedPath = embedPath,
        attribution = attribution,
        transportRetryAvailable = transportRetryAvailable,
        lastDone = lastDone,
        weakCheckArmed = weakCheckArmed,
        surfaceReusePending = surfaceReusePending,
        reloadUsed = reloadUsed,
        fallbackUsed = fallbackUsed,
        terminalUsed = terminalUsed,
    )

    // ---------------- 收工条件 ----------------

    @Test
    fun `首帧未出前先等待`() {
        val decision = PlaybackWatchdogLadder.decide(progress(elapsedMs = 500L))
        assertEquals(PlaybackWatchdogLadder.Action.WAIT, decision.action)
        assertNull(decision.stage)
        assertFalse(decision.stop)
    }

    @Test
    fun `首帧已出整梯收工`() {
        val decision = PlaybackWatchdogLadder.decide(progress(elapsedMs = 400L, frames = 1))
        assertEquals(PlaybackWatchdogLadder.Action.HEALTHY, decision.action)
        assertTrue(decision.stop)
    }

    @Test
    fun `代次过期一律收工`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(generation = 6L, currentGeneration = 7L, elapsedMs = 3_500L)
        )
        assertEquals(PlaybackWatchdogLadder.Action.DONE, decision.action)
        assertEquals("stale-generation", decision.reason)
        assertTrue(decision.stop)
    }

    @Test
    fun `终态动作只允许一次`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(elapsedMs = 8_500L, terminalUsed = true)
        )
        assertEquals(PlaybackWatchdogLadder.Action.DONE, decision.action)
        assertEquals("terminal-used", decision.reason)
    }

    // ---------------- 1.5s VO 健康 ----------------

    @Test
    fun `VO 已配置继续走下一级`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(elapsedMs = 1_500L, voConfigured = true, sizeKnown = true)
        )
        assertEquals(PlaybackWatchdogLadder.Action.NONE, decision.action)
        assertEquals(PlaybackWatchdogLadder.Stage.VO_HEALTH, decision.stage)
        assertEquals("vo-ok", decision.reason)
        assertFalse(decision.stop)
    }

    @Test
    fun `VO 未配置先重载一次`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(elapsedMs = 1_500L, voConfigured = false)
        )
        assertEquals(PlaybackWatchdogLadder.Action.RETRY_FULL_PROBE, decision.action)
        assertTrue(decision.stop)
    }

    @Test
    fun `重载过就回退默认渲染路径`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(elapsedMs = 1_500L, voConfigured = false, reloadUsed = true)
        )
        assertEquals(PlaybackWatchdogLadder.Action.FALLBACK_RENDER_PATH, decision.action)
        assertTrue(decision.stop)
    }

    @Test
    fun `重载与回退都用过后尺寸未知则武装弱判定`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 1_500L, voConfigured = false, sizeKnown = false,
                reloadUsed = true, fallbackUsed = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.NONE, decision.action)
        assertTrue(decision.armWeakCheck)
        assertFalse(decision.stop)
    }

    @Test
    fun `重载与回退都用过后尺寸已知则重建 VO`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 1_500L, voConfigured = false, sizeKnown = true,
                reloadUsed = true, fallbackUsed = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.REBUILD_VO, decision.action)
        assertTrue(decision.terminal)
        assertTrue(decision.stop)
    }

    // ---------------- 2s 只有音频轨 ----------------

    @Test
    fun `没有视频链时重载一次`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 2_000L, lastDone = PlaybackWatchdogLadder.Stage.VO_HEALTH,
                voConfigured = true, sizeKnown = false, audioAlive = true, hasVideoTrack = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.RETRY_FULL_PROBE, decision.action)
        assertEquals(PlaybackWatchdogLadder.Stage.NO_VIDEO_TRACK, decision.stage)
    }

    @Test
    fun `探测预算已用完则保持现有播放`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 2_000L, lastDone = PlaybackWatchdogLadder.Stage.VO_HEALTH,
                sizeKnown = false, reloadUsed = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.NONE, decision.action)
        assertEquals("keep-current", decision.reason)
        assertFalse(decision.stop)
    }

    // ---------------- 3s 首帧 ----------------

    @Test
    fun `直写 Surface 无帧先重载`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 3_000L,
                lastDone = PlaybackWatchdogLadder.Stage.NO_VIDEO_TRACK,
                embedPath = true, sizeKnown = false, hasVideoTrack = true, audioAlive = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.RETRY_FULL_PROBE, decision.action)
        assertEquals("embed-no-frame", decision.reason)
    }

    @Test
    fun `直写 Surface 重载后仍无帧就软解回退`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 3_000L,
                lastDone = PlaybackWatchdogLadder.Stage.NO_VIDEO_TRACK,
                embedPath = true, sizeKnown = false, hasVideoTrack = true, audioAlive = true,
                reloadUsed = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.DEGRADE_HWDEC, decision.action)
        assertTrue(decision.terminal)
        assertTrue(decision.stop)
    }

    @Test
    fun `纯音频流不降级硬解`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 3_000L,
                lastDone = PlaybackWatchdogLadder.Stage.NO_VIDEO_TRACK,
                embedPath = true, sizeKnown = false, hasVideoTrack = false, audioAlive = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.NONE, decision.action)
        assertEquals("audio-only", decision.reason)
    }

    // ---------------- 4s VO 弱判定 ----------------

    @Test
    fun `未武装时不走弱判定`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 4_000L,
                lastDone = PlaybackWatchdogLadder.Stage.FIRST_FRAME,
                weakCheckArmed = false, hasVideoTrack = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.WAIT, decision.action)
    }

    @Test
    fun `弱判定三级升级到唯一的终态提示`() {
        val base = progress(
            elapsedMs = 4_000L,
            lastDone = PlaybackWatchdogLadder.Stage.FIRST_FRAME,
            weakCheckArmed = true, hasVideoTrack = true, frames = 0,
        )
        val retry = PlaybackWatchdogLadder.decide(base)
        assertEquals(PlaybackWatchdogLadder.Action.RETRY_FULL_PROBE, retry.action)
        assertEquals("weak-no-frame", retry.reason)

        val fallback = PlaybackWatchdogLadder.decide(base.copy(reloadUsed = true))
        assertEquals(PlaybackWatchdogLadder.Action.FALLBACK_RENDER_PATH, fallback.action)

        val notify = PlaybackWatchdogLadder.decide(
            base.copy(reloadUsed = true, fallbackUsed = true)
        )
        assertEquals(PlaybackWatchdogLadder.Action.NOTIFY_USER, notify.action)
        assertTrue(notify.terminal)
        assertTrue(notify.stop)
    }

    @Test
    fun `弱判定条件不成立时继续步进`() {
        // 没有视频轨（纯音频）：弱判定不该触发回退/提示
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 4_000L,
                lastDone = PlaybackWatchdogLadder.Stage.FIRST_FRAME,
                weakCheckArmed = true, hasVideoTrack = false, frames = 0, sizeKnown = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.NONE, decision.action)
        assertEquals("weak-ok", decision.reason)
    }

    // ---------------- 6s 4K 复用 / 8s 终态 ----------------

    @Test
    fun `4K 复用探针在途时只登记截止点`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 6_000L,
                lastDone = PlaybackWatchdogLadder.Stage.WEAK_VO,
                surfaceReusePending = true, sizeKnown = true, hasVideoTrack = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.DEFER_SURFACE_REUSE, decision.action)
        assertEquals(PlaybackWatchdogLadder.Stage.SURFACE_REUSE_4K, decision.stage)
        assertFalse(decision.stop)
    }

    @Test
    fun `探针不在途时跳过 4K 这一级`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 6_000L,
                lastDone = PlaybackWatchdogLadder.Stage.WEAK_VO,
                surfaceReusePending = false, sizeKnown = true, hasVideoTrack = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.WAIT, decision.action)
    }

    @Test
    fun `总预算用尽给出唯一终态提示`() {
        val decision = PlaybackWatchdogLadder.decide(progress(elapsedMs = 8_000L))
        assertEquals(PlaybackWatchdogLadder.Action.NOTIFY_USER, decision.action)
        assertEquals(PlaybackWatchdogLadder.Stage.TERMINAL, decision.stage)
        assertTrue(decision.terminal)
        assertTrue(decision.stop)
    }

    // ---------------- 顺序与去重 ----------------

    @Test
    fun `按 deadline 顺序逐级推进且不回头`() {
        // 已评估 VO_HEALTH：1.5s 之后先到 2s 的 NO_VIDEO_TRACK，而不是再评一次 1.5s
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 2_100L,
                lastDone = PlaybackWatchdogLadder.Stage.VO_HEALTH,
                voConfigured = true, sizeKnown = true, audioAlive = true, hasVideoTrack = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Stage.NO_VIDEO_TRACK, decision.stage)
    }

    @Test
    fun `一次换台最多一次重载`() {
        // 2s 用掉重载后，3s 不再给重载，直接走下一档（这里没有可做的动作）
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 3_000L,
                lastDone = PlaybackWatchdogLadder.Stage.NO_VIDEO_TRACK,
                embedPath = false, sizeKnown = true, hasVideoTrack = true, audioAlive = true,
                reloadUsed = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.NONE, decision.action)
        assertFalse(decision.stop)
    }

    // ---------------- 归因分派 ----------------

    private val transport = Attribution(FailureKind.TRANSPORT, "no-demux-output")
    private val decode = Attribution(FailureKind.DECODE, "hwdec-fell-back")
    private val render = Attribution(FailureKind.RENDER, "vo-not-configured")

    @Test
    fun `传输可疑且没有轨道时先换传输方式`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 1_500L, voConfigured = false, hasVideoTrack = false,
                attribution = transport, transportRetryAvailable = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.RETRY_TRANSPORT, decision.action)
        assertEquals("transport-no-demux-output", decision.reason)
        assertTrue(decision.stop)
        assertFalse(decision.terminal)
    }

    @Test
    fun `传输可疑但重试预算用完时不写黑名单`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 3_000L,
                lastDone = PlaybackWatchdogLadder.Stage.NO_VIDEO_TRACK,
                embedPath = true, sizeKnown = false, hasVideoTrack = true, audioAlive = true,
                attribution = transport, transportRetryAvailable = false, reloadUsed = true,
            )
        )
        // 旧版这里会 DEGRADE_HWDEC 拉黑默认组合
        assertEquals(PlaybackWatchdogLadder.Action.NONE, decision.action)
        assertEquals("transport-no-retry", decision.reason)
    }

    @Test
    fun `解码归因才允许降级硬解`() {
        val retry = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 3_000L,
                lastDone = PlaybackWatchdogLadder.Stage.NO_VIDEO_TRACK,
                embedPath = true, sizeKnown = false, hasVideoTrack = true,
                attribution = decode,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.RETRY_FULL_PROBE, retry.action)

        val degrade = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 3_000L,
                lastDone = PlaybackWatchdogLadder.Stage.NO_VIDEO_TRACK,
                embedPath = true, sizeKnown = false, hasVideoTrack = true,
                attribution = decode, reloadUsed = true,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.DEGRADE_HWDEC, degrade.action)
        assertEquals("decode-hwdec-fell-back", degrade.reason)
    }

    @Test
    fun `渲染归因重建渲染面且不动硬解`() {
        val decision = PlaybackWatchdogLadder.decide(
            progress(
                elapsedMs = 3_000L,
                lastDone = PlaybackWatchdogLadder.Stage.NO_VIDEO_TRACK,
                embedPath = true, sizeKnown = true, hasVideoTrack = true,
                attribution = render,
            )
        )
        assertEquals(PlaybackWatchdogLadder.Action.REBUILD_VO, decision.action)
        assertTrue(decision.terminal)
        assertTrue(decision.stop)
    }
}
