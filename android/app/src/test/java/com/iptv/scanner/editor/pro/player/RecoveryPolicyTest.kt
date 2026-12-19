package com.iptv.scanner.editor.pro.player

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * RecoveryPolicy 影子运行的纯逻辑测试。
 *
 * 三块必须锁死的行为：错误码分派、连续健康 30s 才清预算、代次防旧定时器。
 * 影子阶段这些结论只写日志，但判定错了会误导后续接管，因此按行为固化。
 */
class RecoveryPolicyTest {

    private fun input(
        generation: Long = 5L,
        currentGeneration: Long = 5L,
        httpStatus: Int? = null,
        attempt: Int = 0,
        backupAvailable: Boolean = false,
        healthyForMs: Long = 0L,
    ) = RecoveryPolicy.Input(
        generation = generation,
        currentGeneration = currentGeneration,
        httpStatus = httpStatus,
        attempt = attempt,
        backupAvailable = backupAvailable,
        healthyForMs = healthyForMs,
    )

    // ---------------- 错误码分派 ----------------

    @Test
    fun `鉴权与地址失效类状态码走刷新源`() {
        for (status in listOf(401, 403, 404, 410)) {
            val decision = RecoveryPolicy.decide(input(httpStatus = status, attempt = 2))
            assertEquals("status=$status", RecoveryPolicy.Action.REFRESH, decision.action)
            assertEquals("status=$status 不消耗预算", 0, decision.nextAttempt)
            assertEquals("status=$status", "http-$status", decision.reason)
        }
    }

    @Test
    fun `其他状态码按尝试次数升级`() {
        // 500 / 408 / 空（mpv END_FILE 拿不到状态码）都走同一条阶梯
        for (status in listOf(500, 408, 0, null)) {
            assertEquals(
                "status=$status attempt=0",
                RecoveryPolicy.Action.RELOAD,
                RecoveryPolicy.decide(input(httpStatus = status, attempt = 0)).action,
            )
            assertEquals(
                "status=$status attempt=1",
                RecoveryPolicy.Action.LIVE_EDGE,
                RecoveryPolicy.decide(input(httpStatus = status, attempt = 1)).action,
            )
            assertEquals(
                "status=$status attempt=2",
                RecoveryPolicy.Action.SWITCH,
                RecoveryPolicy.decide(input(httpStatus = status, attempt = 2, backupAvailable = true)).action,
            )
            assertEquals(
                "status=$status attempt=3",
                RecoveryPolicy.Action.STOP,
                RecoveryPolicy.decide(input(httpStatus = status, attempt = 3, backupAvailable = true)).action,
            )
        }
    }

    @Test
    fun `没有备用线路时换线降级为停手`() {
        val decision = RecoveryPolicy.decide(input(attempt = 2, backupAvailable = false))
        assertEquals(RecoveryPolicy.Action.STOP, decision.action)
        assertEquals("no-backup", decision.reason)
        assertEquals(2, decision.nextAttempt)
    }

    @Test
    fun `梯子不越级`() {
        assertEquals(1, RecoveryPolicy.decide(input(attempt = 0)).nextAttempt)
        assertEquals(2, RecoveryPolicy.decide(input(attempt = 1)).nextAttempt)
        assertEquals(3, RecoveryPolicy.decide(input(attempt = 2, backupAvailable = true)).nextAttempt)
    }

    // ---------------- 连续健康 30s 才清预算 ----------------

    @Test
    fun `健康不足 30 秒不清预算`() {
        val decision = RecoveryPolicy.decide(
            input(attempt = 2, backupAvailable = true, healthyForMs = 29_999L)
        )
        assertFalse(decision.resetBudget)
        // 预算仍按原次数走：第 2 次仍应换线，而不是从头 RELOAD
        assertEquals(RecoveryPolicy.Action.SWITCH, decision.action)
    }

    @Test
    fun `连续健康满 30 秒清空预算回到第一步`() {
        val decision = RecoveryPolicy.decide(
            input(attempt = 2, backupAvailable = true, healthyForMs = 30_000L)
        )
        assertTrue(decision.resetBudget)
        assertEquals(RecoveryPolicy.Action.RELOAD, decision.action)
        assertEquals(1, decision.nextAttempt)
    }

    @Test
    fun `健康满 30 秒也不会把已到顶的停手改成重试`() {
        // 例外：状态码仍然是刷新类时，健康判定不改变刷新结论
        val decision = RecoveryPolicy.decide(
            input(httpStatus = 404, attempt = 3, healthyForMs = 60_000L)
        )
        assertTrue(decision.resetBudget)
        assertEquals(RecoveryPolicy.Action.REFRESH, decision.action)
    }

    // ---------------- generation 防旧定时器 ----------------

    @Test
    fun `代次过期一律忽略`() {
        for (attempt in 0..3) {
            val decision = RecoveryPolicy.decide(
                input(generation = 4L, currentGeneration = 5L, attempt = attempt, backupAvailable = true)
            )
            assertEquals("attempt=$attempt", RecoveryPolicy.Action.IGNORE, decision.action)
            assertFalse(decision.resetBudget)
            assertEquals("过期不改预算", attempt, decision.nextAttempt)
        }
    }

    @Test
    fun `代次过期时连状态码也不处理`() {
        val decision = RecoveryPolicy.decide(
            input(generation = 1L, currentGeneration = 2L, httpStatus = 404, attempt = 0)
        )
        assertEquals(RecoveryPolicy.Action.IGNORE, decision.action)
        assertEquals("stale-generation", decision.reason)
    }
}
