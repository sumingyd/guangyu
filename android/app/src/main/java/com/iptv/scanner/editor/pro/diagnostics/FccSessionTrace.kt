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
 *
 * `source=player` 单独用「单槽位」语义记账：mpv 同一时刻只可能加载一路流，
 * 而 loadfile 重试会重复 open、换台 replace 又不会给旧文件发 END_FILE。
 * 按「当前 URL」而不是按次数记账，player 的 active 才不会凭空涨到 2~3。
 */
object FccSessionTrace {

    const val SOURCE_PLAYER = "player"

    private val active = AtomicInteger()

    /** 来源 -> 当前活跃连接数，便于定位是谁在并发 */
    private val activeBySource = ConcurrentHashMap<String, AtomicInteger>()

    /** player 当前真正在加载/播放的 FCC URL（null 表示没有） */
    @Volatile
    private var playerUrl: String? = null

    fun isFccUrl(url: String): Boolean = url.contains("fcc=", ignoreCase = true)

    /** 连接建立（或即将建立）时调用；非 FCC URL 直接忽略。 */
    fun open(source: String, url: String) {
        if (!isFccUrl(url)) return
        if (source == SOURCE_PLAYER) {
            val prev = playerUrl
            if (prev == url) {
                // 同一 URL 重复 open（重试/二次 loadfile）：不再加计数
                TraceLog.event(
                    "fcc",
                    "FCC 会话重复 open 已合并 source=player active=${active.get()} " +
                        "sourceActive=${perSource(source)}",
                    url
                )
                return
            }
            if (prev != null) {
                // 上一次播放会话没有等到 END_FILE（loadfile replace 旧文件不发 END_FILE）
                decrement(SOURCE_PLAYER)
                TraceLog.warn(
                    "fcc",
                    "FCC 会话被替换（上一次未收到结束） source=player 旧=${TraceLog.redactUrl(prev)}",
                    prev
                )
            }
            playerUrl = url
        }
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
        if (source == SOURCE_PLAYER) {
            val cur = playerUrl
            if (cur != null && cur != url) {
                // END_FILE 归属于上一个文件：当前这路播放连接仍然活着，不能减计数
                TraceLog.event(
                    "fcc",
                    "FCC 会话结束忽略（不是当前播放的连接） source=player active=${active.get()} " +
                        "当前=${TraceLog.redactUrl(cur)}",
                    url
                )
                return
            }
            playerUrl = null
        }
        val total = decrement(source)
        TraceLog.event(
            "fcc",
            "FCC 会话结束 source=$source active=$total sourceActive=${perSource(source)} " +
                "url=${TraceLog.redactUrl(url)}",
            url
        )
    }

    /**
     * 主动释放 player 槽位（用户停止播放、会话废弃）。
     *
     * 这两条路径都不保证收到 END_FILE（核心死锁时事件线程已经出不来），
     * 不清槽位会让下一路播放被误记成「替换」。
     */
    fun closePlayer(reason: String) {
        val cur = playerUrl ?: return
        playerUrl = null
        val total = decrement(SOURCE_PLAYER)
        TraceLog.event(
            "fcc",
            "FCC 会话结束 source=player reason=$reason active=$total url=${TraceLog.redactUrl(cur)}",
            cur
        )
    }

    /** 当前总活跃数（给其它埋点引用，避免各自维护计数） */
    fun activeCount(): Int = active.get()

    private fun perSource(source: String): Int = activeBySource[source]?.get() ?: 0

    private fun decrement(source: String): Int {
        val total = active.updateAndGet { if (it > 0) it - 1 else 0 }
        activeBySource[source]?.updateAndGet { if (it > 0) it - 1 else 0 }
        return total
    }
}
