package com.iptv.scanner.editor.pro.ui.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 退出确认弹窗「再按一次 BACK 即退出」的时间窗行为。
 *
 * 覆盖用户反馈的三种情形：窗口内第二下直退、窗口外重新计时（不直退）、
 * 弹窗取消后复位；另加同一次按键的抬起被吞掉，否则弹出弹窗的那一下就会把自己退掉。
 */
class ExitConfirmBackGateTest {

    /** 可推进的假时钟 */
    private class Clock(var ms: Long = 1_000L)
    private fun gate(clock: Clock) = ExitConfirmBackGate { clock.ms }

    @Test
    fun `second back inside window exits`() {
        val clock = Clock()
        val gate = gate(clock)
        gate.show()
        clock.ms += 1_000L
        assertEquals(ExitConfirmBack.ExitNow, gate.onBack())
    }

    @Test
    fun `second back right at window edge still exits`() {
        val clock = Clock()
        val gate = gate(clock)
        gate.show()
        clock.ms += ExitConfirmBackGate.EXIT_WINDOW_MS
        assertEquals(ExitConfirmBack.ExitNow, gate.onBack())
    }

    @Test
    fun `second back after window restarts timing instead of exiting`() {
        val clock = Clock()
        val gate = gate(clock)
        gate.show()
        clock.ms += ExitConfirmBackGate.EXIT_WINDOW_MS + 1
        assertEquals(ExitConfirmBack.RestartWindow, gate.onBack())
        // 重新计时后，窗口内的下一按才直退——不会被"曾经弹过一次"永久解锁
        clock.ms += 1_000L
        assertEquals(ExitConfirmBack.ExitNow, gate.onBack())
    }

    @Test
    fun `restart keeps dialog window closed for the whole restarted window`() {
        val clock = Clock()
        val gate = gate(clock)
        gate.show()
        clock.ms += 5_000L
        assertEquals(ExitConfirmBack.RestartWindow, gate.onBack())
        // 刚重新计时就再按（仍是同一次连按的间隔内）：不能直退
        clock.ms += 100L
        assertEquals(ExitConfirmBack.Ignore, gate.onBack())
    }

    @Test
    fun `dismiss resets the window so the next show starts fresh`() {
        val clock = Clock()
        val gate = gate(clock)
        gate.show()
        clock.ms += 1_000L
        gate.dismiss()
        assertFalse(gate.isInWindow())
        // 取消后立刻来一下 BACK：不能直退（弹窗早已关掉，这里只验证计时已作废）
        assertEquals(ExitConfirmBack.RestartWindow, gate.onBack())
        clock.ms += 500L
        assertEquals(ExitConfirmBack.ExitNow, gate.onBack())
    }

    @Test
    fun `every show restarts the window`() {
        val clock = Clock()
        val gate = gate(clock)
        gate.show()
        clock.ms += 1_500L
        // 再次弹出（前一次窗口作废）：起点从这次弹出算
        gate.show()
        clock.ms += 1_200L
        assertEquals(ExitConfirmBack.ExitNow, gate.onBack())
    }

    @Test
    fun `release of the same press is ignored and does not restart the window`() {
        val clock = Clock()
        val gate = gate(clock)
        gate.show()
        // 抬起事件在按下后几十毫秒到达：吞掉，且不能把已开始的计时清零
        clock.ms += 120L
        assertEquals(ExitConfirmBack.Ignore, gate.onBack())
        clock.ms += 600L
        assertEquals(ExitConfirmBack.ExitNow, gate.onBack())
    }

    @Test
    fun `isInWindow mirrors the exit decision used by the back policy`() {
        val clock = Clock()
        val gate = gate(clock)
        assertFalse(gate.isInWindow())
        gate.show()
        assertFalse("武装延时内还不算窗口内", gate.isInWindow())
        clock.ms += 600L
        assertTrue(gate.isInWindow())
        clock.ms += ExitConfirmBackGate.EXIT_WINDOW_MS
        assertFalse(gate.isInWindow())
    }
}
