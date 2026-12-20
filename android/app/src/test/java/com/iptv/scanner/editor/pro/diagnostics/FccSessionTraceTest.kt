package com.iptv.scanner.editor.pro.diagnostics

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * FCC 会话计数：player 必须按「当前 URL」单槽位记账。
 *
 * 现场问题是 4K 起播窗口里 mediaInfo/latency/player 三源同时活着，
 * player 的 active 还能到 2~3 —— 那不是真的三条播放连接，而是复用
 * loadfile 重试（同 URL 重复 open）与换台 replace（旧文件收不到 END_FILE）
 * 把计数只增不减地抬上去。这里锁住「重复 open 合并 / 替换先减后加 /
 * 过期 URL 的 close 不计数」三条规则。
 */
class FccSessionTraceTest {

    private val urlA = "http://proxy.example/rtp/239.1.1.1:5000?fcc=239.1.1.1:5000"
    private val urlB = "http://proxy.example/rtp/239.1.1.2:5000?fcc=239.1.1.2:5000"

    @Test
    fun `player 重复 open 同一 URL 不增加计数`() {
        FccSessionTrace.closePlayer("test-reset")
        FccSessionTrace.open(FccSessionTrace.SOURCE_PLAYER, urlA)
        FccSessionTrace.open(FccSessionTrace.SOURCE_PLAYER, urlA)
        assertEquals(1, FccSessionTrace.activeCount())
        FccSessionTrace.close(FccSessionTrace.SOURCE_PLAYER, urlA)
        assertEquals(0, FccSessionTrace.activeCount())
    }

    @Test
    fun `player 换台替换先减后加 计数始终为 1`() {
        FccSessionTrace.closePlayer("test-reset")
        FccSessionTrace.open(FccSessionTrace.SOURCE_PLAYER, urlA)
        // 新一路 loadfile：旧文件不会收到 END_FILE
        FccSessionTrace.open(FccSessionTrace.SOURCE_PLAYER, urlB)
        assertEquals(1, FccSessionTrace.activeCount())
        // 迟到的旧 URL END_FILE 不能把当前连接减掉
        FccSessionTrace.close(FccSessionTrace.SOURCE_PLAYER, urlA)
        assertEquals(1, FccSessionTrace.activeCount())
        FccSessionTrace.close(FccSessionTrace.SOURCE_PLAYER, urlB)
        assertEquals(0, FccSessionTrace.activeCount())
    }

    @Test
    fun `非 FCC 地址与停止释放不影响计数`() {
        FccSessionTrace.closePlayer("test-reset")
        FccSessionTrace.open(FccSessionTrace.SOURCE_PLAYER, "http://proxy.example/live/1.m3u8")
        assertEquals(0, FccSessionTrace.activeCount())

        FccSessionTrace.open(FccSessionTrace.SOURCE_PLAYER, urlA)
        FccSessionTrace.closePlayer("stop")
        assertEquals(0, FccSessionTrace.activeCount())
        // 槽位已释放：迟到的 END_FILE 不会把计数减成负数
        FccSessionTrace.close(FccSessionTrace.SOURCE_PLAYER, urlA)
        assertEquals(0, FccSessionTrace.activeCount())
    }
}
