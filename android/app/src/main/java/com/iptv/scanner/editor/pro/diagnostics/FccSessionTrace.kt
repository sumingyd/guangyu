package com.iptv.scanner.editor.pro.diagnostics

import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger

/**
 * FCC 会话计数（诊断用）。
 *
 * 现场背景：rtp2httpd 日志在 19:49:31 同一秒出现 5 次
 * `RTP reorder: Init complete`（同一路流），随后缓冲池打满并降级组播。
 * 若客户端同时用同一个 `?fcc=` URL 开了多条 HTTP 连接（播放 + 缩略图 +
 * 延迟探测 + 媒体信息），会抢 FCC 单播配额，表现却是「画面定格、不报错」。
 *
 * 这里只做计数与日志：每条连接的 open/close 带来源标签，
 * 现场可直接数 `active=N` 判断是否存在并发会话。
 */
object FccSessionTrace {

    private val active = AtomicInteger()

    /** 来源 -> 当前活跃连接数，便于定位是谁在并发 */
    private val activeBySource = ConcurrentHashMap<String, AtomicInteger>()

    fun isFccUrl(url: String): Boolean = url.contains("fcc=", ignoreCase = true)

    /** 连接建立（或即将建立）时调用；非 FCC URL 直接忽略。 */
    fun open(source: String, url: String) {
        if (!isFccUrl(url)) return
        val total = active.incrementAndGet()
        val perSource = activeBySource.getOrPut(source) { AtomicInteger() }.incrementAndGet()
        TraceLog.event(
            "fcc",
            "FCC 会话开始 source=$source active=$total sourceActive=$perSource url=${TraceLog.redactUrl(url)}",
            url
        )
    }

    /** 连接释放时调用（必须与 [open] 成对，放在 finally）。 */
    fun close(source: String, url: String) {
        if (!isFccUrl(url)) return
        val total = active.updateAndGet { if (it > 0) it - 1 else 0 }
        val perSource = activeBySource[source]?.updateAndGet { if (it > 0) it - 1 else 0 } ?: 0
        TraceLog.event(
            "fcc",
            "FCC 会话结束 source=$source active=$total sourceActive=$perSource url=${TraceLog.redactUrl(url)}",
            url
        )
    }

    /** 当前总活跃数（给其它埋点引用，避免各自维护计数） */
    fun activeCount(): Int = active.get()
}
