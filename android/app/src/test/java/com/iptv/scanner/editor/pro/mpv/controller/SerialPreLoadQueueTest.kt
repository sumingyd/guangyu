package com.iptv.scanner.editor.pro.mpv.controller

import org.junit.Assert.assertEquals
import org.junit.Test
import java.util.ArrayDeque
import java.util.concurrent.Executor

/**
 * 换台 pre-load 队列：串行顺序不变，过期代次任务在真正执行前丢弃。
 */
class SerialPreLoadQueueTest {

    private class ManualExecutor : Executor {
        private val tasks = ArrayDeque<Runnable>()

        override fun execute(command: Runnable) {
            tasks.addLast(command)
        }

        fun runAll() {
            while (tasks.isNotEmpty()) tasks.removeFirst().run()
        }
    }

    @Test
    fun `任务按提交顺序串行执行`() {
        val executor = ManualExecutor()
        var currentGen = 2L
        val queue = SerialPreLoadQueue(executor) { it == currentGen }
        val order = mutableListOf<String>()

        queue.submit(2L) { order.add("first") }
        queue.submit(2L) { order.add("second") }
        executor.runAll()

        assertEquals(listOf("first", "second"), order)
    }

    @Test
    fun `过期代次任务在 load 前被丢弃`() {
        val executor = ManualExecutor()
        var currentGen = 2L
        val queue = SerialPreLoadQueue(executor) { it == currentGen }
        val loaded = mutableListOf<Long>()

        queue.submit(1L) { loaded.add(it) }
        currentGen = 3L
        executor.runAll()

        assertEquals(emptyList<Long>(), loaded)
    }

    @Test
    fun `连续换台只执行最新代次任务`() {
        val executor = ManualExecutor()
        var currentGen = 3L
        val queue = SerialPreLoadQueue(executor) { it == currentGen }
        val loaded = mutableListOf<Long>()

        queue.submit(1L) { loaded.add(it) }
        queue.submit(2L) { loaded.add(it) }
        queue.submit(3L) { loaded.add(it) }
        executor.runAll()

        assertEquals(listOf(3L), loaded)
    }
}
