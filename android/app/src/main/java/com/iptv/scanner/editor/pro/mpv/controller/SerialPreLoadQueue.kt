package com.iptv.scanner.editor.pro.mpv.controller

import java.util.concurrent.Executor

/**
 * 换台 pre-load 任务的串行队列。
 *
 * 所有任务按提交顺序进入同一个单线程执行器；执行前再对照当前换台代次，
 * 已被更新请求取代的任务直接丢弃，避免旧频道在真正 loadfile 前复活。
 */
internal class SerialPreLoadQueue(
    private val executor: Executor,
    private val isCurrent: (Long) -> Boolean,
) {
    fun submit(gen: Long, task: (Long) -> Unit) {
        executor.execute {
            if (isCurrent(gen)) task(gen)
        }
    }
}
