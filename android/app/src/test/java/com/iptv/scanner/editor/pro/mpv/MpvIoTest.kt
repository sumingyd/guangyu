package com.iptv.scanner.editor.pro.mpv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.ArrayDeque
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * mpv-io 串行执行器：顺序、代次丢弃、连续换台只执行最新、延迟复查与主线程守卫。
 */
class MpvIoTest {

    /** 手动调度器：立刻执行的任务与延迟任务分开排队，由测试决定何时推进。 */
    private class ManualScheduler : MpvTaskScheduler {
        private val immediate = ArrayDeque<Runnable>()
        private val delayed = mutableListOf<Pair<Long, Runnable>>()
        private var now = 0L

        override fun execute(task: Runnable) {
            immediate.addLast(task)
        }

        override fun schedule(delayMs: Long, task: Runnable) {
            delayed.add(now + delayMs to task)
        }

        fun runPending() {
            while (immediate.isNotEmpty()) immediate.removeFirst().run()
        }

        fun advance(ms: Long) {
            now += ms
            val due = delayed.filter { it.first <= now }.sortedBy { it.first }
            delayed.removeAll(due)
            due.forEach { it.second.run() }
        }
    }

    private fun newIo(
        scheduler: MpvTaskScheduler = ManualScheduler(),
        onMain: Boolean = false,
        violations: MutableList<String>? = null,
        guardEnabled: Boolean = true,
    ) = MpvIo(
        scheduler = scheduler,
        mainThreadProbe = { onMain },
        violationSink = { violations?.add(it) },
        guardEnabled = guardEnabled,
    )

    @Test
    fun `任务按提交顺序串行执行`() {
        val scheduler = ManualScheduler()
        val io = newIo(scheduler)
        val order = mutableListOf<String>()

        io.enqueue { order.add("preload") }
        io.enqueue { order.add("loadfile") }
        io.enqueue { order.add("pause") }
        io.enqueue { order.add("filter-verify") }
        scheduler.runPending()

        assertEquals(listOf("preload", "loadfile", "pause", "filter-verify"), order)
    }

    @Test
    fun `任务内再投递排在当前队列之后`() {
        val scheduler = ManualScheduler()
        val io = newIo(scheduler)
        val order = mutableListOf<String>()

        io.enqueue {
            order.add("outer")
            io.enqueue { order.add("inner") }
        }
        io.enqueue { order.add("next") }
        scheduler.runPending()
        scheduler.runPending()

        assertEquals(listOf("outer", "next", "inner"), order)
    }

    @Test
    fun `过期代次任务在执行前被丢弃`() {
        val scheduler = ManualScheduler()
        val io = newIo(scheduler)
        var currentGen = 2L
        val ran = mutableListOf<Long>()

        io.submit("t1", 1L, { currentGen }) { ran.add(1L) }
        currentGen = 3L
        scheduler.runPending()

        assertEquals(emptyList<Long>(), ran)
    }

    @Test
    fun `连续换台只执行最新代次任务`() {
        val scheduler = ManualScheduler()
        val io = newIo(scheduler)
        val currentGen = 3L
        val ran = mutableListOf<Long>()

        io.submit("t1", 1L, { currentGen }) { ran.add(1L) }
        io.submit("t2", 2L, { currentGen }) { ran.add(2L) }
        io.submit("t3", 3L, { currentGen }) { ran.add(3L) }
        scheduler.runPending()

        assertEquals(listOf(3L), ran)
    }

    @Test
    fun `延迟复查到期才执行且代次过期丢弃`() {
        val scheduler = ManualScheduler()
        val io = newIo(scheduler)
        var currentGen = 5L
        val ran = mutableListOf<String>()

        io.schedule(1500, "retry", 5L, { currentGen }) { ran.add("retry") }
        io.schedule(1500, "stale", 4L, { currentGen }) { ran.add("stale-retry") }
        scheduler.advance(1499)
        assertEquals(emptyList<String>(), ran)

        scheduler.advance(1)
        assertEquals(listOf("retry"), ran)
        currentGen = 6L
    }

    @Test
    fun `任务抛异常不打断后续任务`() {
        val scheduler = ManualScheduler()
        val io = newIo(scheduler)
        val order = mutableListOf<String>()

        io.enqueue { order.add("before") }
        io.enqueue { throw IllegalStateException("boom") }
        io.enqueue { order.add("after") }
        scheduler.runPending()

        assertEquals(listOf("before", "after"), order)
    }

    @Test
    fun `mpv-io 任务超时可被卡死看门狗记录`() {
        val stalls = mutableListOf<String>()
        val executor = Executors.newSingleThreadScheduledExecutor()
        val scheduler = object : MpvTaskScheduler {
            override fun execute(task: Runnable) = executor.execute(task)
            override fun schedule(delayMs: Long, task: Runnable) {
                executor.schedule(task, delayMs, TimeUnit.MILLISECONDS)
            }
        }
        val io = MpvIo(
            scheduler = scheduler,
            stallSink = { stalls.add(it) },
            guardEnabled = false,
        )
        val started = CountDownLatch(1)
        val release = CountDownLatch(1)
        try {
            io.submit("loadfile gen=9", null, null) {
                started.countDown()
                release.await()
            }
            assertTrue(started.await(2, TimeUnit.SECONDS))
            Thread.sleep(5)
            io.checkStall(thresholdMs = 0)
        } finally {
            release.countDown()
            executor.shutdownNow()
        }
        assertEquals(1, stalls.size)
        assertTrue(stalls[0].startsWith("[mpv-io-stall] task=loadfile gen=9"))
    }

    @Test
    fun `主线程同步调用被守卫记录且限量`() {
        val violations = mutableListOf<String>()
        val io = newIo(
            scheduler = ManualScheduler(),
            onMain = true,
            violations = violations,
        )

        repeat(10) { io.checkThread("command") }
        repeat(10) { io.checkThread("getPropertyString") }

        // 每个 API 最多 3 条，且消息里带上 api 与调用栈头
        assertEquals(6, violations.size)
        assertTrue(violations.all { it.startsWith("[mpv-main-violation] api=") })
    }

    @Test
    fun `非主线程或守卫关闭时不产生违规日志`() {
        val offMain = mutableListOf<String>()
        newIo(scheduler = ManualScheduler(), onMain = false, violations = offMain)
            .checkThread("command")
        assertEquals(emptyList<String>(), offMain)

        val disabled = mutableListOf<String>()
        newIo(
            scheduler = ManualScheduler(),
            onMain = true,
            violations = disabled,
            guardEnabled = false,
        ).checkThread("command")
        assertEquals(emptyList<String>(), disabled)
    }

    @Test
    fun `停止直达通道不排队且重复停止被拒绝`() {
        val started = CountDownLatch(1)
        val release = CountDownLatch(1)
        try {
            // 第一次停止立刻执行，不等任何队列
            assertTrue(MpvIo.requestStop {
                started.countDown()
                release.await()
            })
            assertTrue(started.await(2, TimeUnit.SECONDS))
            // 上一次还在 native 里阻塞：第二次直接拒绝（不排队、不新建线程）
            assertFalse(MpvIo.requestStop { })
        } finally {
            release.countDown()
        }
        val deadline = System.currentTimeMillis() + 2_000
        while (MpvIo.isStopInFlight() && System.currentTimeMillis() < deadline) Thread.sleep(5)
        assertFalse(MpvIo.isStopInFlight())

        // 释放后仍可用
        val done = CountDownLatch(1)
        assertTrue(MpvIo.requestStop { done.countDown() })
        assertTrue(done.await(2, TimeUnit.SECONDS))
    }
}
