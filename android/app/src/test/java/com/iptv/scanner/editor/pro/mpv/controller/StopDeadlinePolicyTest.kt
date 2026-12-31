package com.iptv.scanner.editor.pro.mpv.controller

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * 停止超时判定：软期限只待确认，硬期限且期间无加载活动才判死。
 *
 * 现场的 P0 就发生在这里：换台触发的 stop 1.5s 没返回，但新会话的 loadfile
 * 已经完成（`起播 gen=6` → `loadfile gen=7`），旧逻辑照样判死。
 */
class StopDeadlinePolicyTest {

    private fun verdict(
        stopLoadGeneration: Long = 7L,
        currentLoadGeneration: Long = 7L,
        fileLoadedAfterStop: Boolean = false,
        stopReturned: Boolean = false,
        elapsedMs: Long = 1_539L,
        abandonAfterMs: Long = 10_000L,
    ) = StopDeadlinePolicy.evaluate(
        stopLoadGeneration = stopLoadGeneration,
        currentLoadGeneration = currentLoadGeneration,
        fileLoadedAfterStop = fileLoadedAfterStop,
        stopReturned = stopReturned,
        elapsedMs = elapsedMs,
        abandonAfterMs = abandonAfterMs,
    )

    @Test
    fun `停止已返回时不废弃会话`() {
        assertEquals(StopDeadlinePolicy.Verdict.RETURNED, verdict(stopReturned = true))
        // 晚于软期限才返回也算返回：慢但正常的停止不能判死
        assertEquals(
            StopDeadlinePolicy.Verdict.RETURNED,
            verdict(stopReturned = true, elapsedMs = 3_200L)
        )
    }

    @Test
    fun `期间发起新换台时不判死`() {
        // 现场：stop 发起时 loadGen=7，判死时刻新会话已 loadfile（loadGen=8）
        assertEquals(
            StopDeadlinePolicy.Verdict.SUPERSEDED,
            verdict(stopLoadGeneration = 7L, currentLoadGeneration = 8L)
        )
    }

    @Test
    fun `期间有文件加载成功时不判死`() {
        // 核心能把新文件加载完，说明它没死；此时即使代次没变也不能废弃
        assertEquals(
            StopDeadlinePolicy.Verdict.SUPERSEDED,
            verdict(fileLoadedAfterStop = true, elapsedMs = 20_000L)
        )
    }

    @Test
    fun `软期限到期只标记待确认`() {
        assertEquals(
            StopDeadlinePolicy.Verdict.PENDING,
            verdict(elapsedMs = 1_500L, abandonAfterMs = 10_000L)
        )
        assertEquals(
            StopDeadlinePolicy.Verdict.PENDING,
            verdict(elapsedMs = 9_999L, abandonAfterMs = 10_000L)
        )
    }

    @Test
    fun `硬期限仍未返回且期间无加载活动才判死`() {
        assertEquals(
            StopDeadlinePolicy.Verdict.ABANDON,
            verdict(elapsedMs = 10_000L, abandonAfterMs = 10_000L)
        )
        assertEquals(
            StopDeadlinePolicy.Verdict.ABANDON,
            verdict(elapsedMs = 283_000L, abandonAfterMs = 10_000L)
        )
    }

    @Test
    fun `已返回优先于被取代`() {
        // 返回晚于新换台：停止动作确实返回了，按真实状态收敛即可
        assertEquals(
            StopDeadlinePolicy.Verdict.RETURNED,
            verdict(
                stopReturned = true,
                stopLoadGeneration = 7L,
                currentLoadGeneration = 8L,
                fileLoadedAfterStop = true,
            )
        )
    }
}
