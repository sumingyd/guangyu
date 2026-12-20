package com.iptv.scanner.editor.pro.ui

import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first

/**
 * 后台扫描闸门：播放会话期间整体挂起，结束后恢复。
 *
 * 背景（3744d77 现场）：4K 播放窗口里 `source=mediainfo` / `source=latency`
 * 以每秒 1 次以上的速度对**其它频道**建 `?fcc=` 连接，与 player 抢 FCC
 * 单播配额；只跳过「当前播放 URL」压不住，因为扫描的目标本来就不是当前台。
 *
 * 策略（产品确定）：播放期间暂停缩略图生成 / 媒体信息获取 / 延迟探测，
 * 退出播放后继续；播放页退到后台但仍在播放时不恢复。
 *
 * 实现要点：
 * - 用 [MutableStateFlow] 做挂起信号，扫描协程 `awaitResume()` 时是**挂起**
 *   （不阻塞线程、不占主线程、不新开连接），已完成的结果留在原有缓存里，
 *   恢复后从剩余项继续，串行/限速逻辑不变；
 * - 暂停状态是全局单例：缩略图任务与媒体信息任务互斥共用同一份状态，
 *   不会出现「一个恢复、另一个还在跑」；
 * - 日志 `[scan] 后台扫描暂停 reason=…` / `[scan] 后台扫描恢复 remaining=N`
 *   供现场核对（remaining 由扫描循环在真正恢复时打印）。
 */
internal object PlaybackScanGate {

    private val pausedState = MutableStateFlow(false)

    /** 当前是否处于播放会话（后台扫描应挂起） */
    fun isPaused(): Boolean = pausedState.value

    /**
     * 进入播放会话。重复调用只记一次日志。
     * @return true 表示本次调用真的从「运行」切到「暂停」
     */
    fun pause(reason: String): Boolean {
        if (pausedState.value) return false
        pausedState.value = true
        TraceLog.event("scan", "后台扫描暂停 reason=$reason")
        return true
    }

    /**
     * 退出播放会话。重复调用只记一次日志。
     * @return true 表示本次调用真的从「暂停」切到「运行」
     */
    fun resume(reason: String): Boolean {
        if (!pausedState.value) return false
        pausedState.value = false
        // 与 [pause] 配对；remaining 由扫描循环在真正继续时补一条，
        // 没有存活的扫描任务时这里就是唯一一条恢复记录。
        TraceLog.event("scan", "后台扫描恢复信号 reason=$reason")
        return true
    }

    /**
     * 播放期间挂起，恢复后返回。
     *
     * 只挂起**协程**，不阻塞任何线程；调用方在每次处理下一个频道前调用即可，
     * 迭代进度（done 计数）与已完成的频道缓存都保持不变。
     */
    suspend fun awaitResume() {
        if (!pausedState.value) return
        pausedState.first { !it }
    }

    /** 仅供单测：把状态复位成「运行中」 */
    internal fun resetForTest() {
        pausedState.value = false
    }
}
