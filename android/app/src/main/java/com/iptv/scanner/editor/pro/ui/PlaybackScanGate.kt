package com.iptv.scanner.editor.pro.ui

import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.player.probe.ProbeRuntime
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

    /** 暂停会话编号：pause 自增，供 pause/resume 两条日志逐次对齐 */
    @Volatile private var sessionId: Int = 0

    /** 当前扫描任务的剩余数量提供者（由扫描循环注册，暂停日志用） */
    @Volatile private var remainingProvider: (() -> Int)? = null

    /** 提供者归属：旧任务被 cancel 后它的 finally 不能清掉新任务注册的 provider */
    @Volatile private var remainingOwner: Any? = null

    /** 当前是否处于播放会话（后台扫描应挂起） */
    fun isPaused(): Boolean = pausedState.value

    fun currentSessionId(): Int = sessionId

    fun setRemainingProvider(owner: Any, provider: () -> Int) {
        remainingOwner = owner
        remainingProvider = provider
    }

    fun clearRemainingProvider(owner: Any) {
        if (remainingOwner === owner) {
            remainingOwner = null
            remainingProvider = null
        }
    }

    /**
     * 进入播放会话。重复调用只记一次日志。
     * @return true 表示本次调用真的从「运行」切到「暂停」
     */
    fun pause(reason: String): Boolean {
        if (pausedState.value) return false
        pausedState.value = true
        // 探针降级信号：播放期间只取元数据、不建解码器（不走闸门的零散调用也受这条约束）
        ProbeRuntime.setPlaybackSessionActive(true)
        sessionId++
        val remaining = try {
            remainingProvider?.invoke() ?: -1
        } catch (_: Throwable) {
            -1
        }
        TraceLog.event("scan", "后台扫描暂停 reason=$reason remaining=$remaining sid=$sessionId")
        // 掐断正在跑的 MMR/HEAD：只挂起不中断的话，暂停瞬间那条会话会一直跑到
        // 自然结束（现场 2s），恢复后又立刻重建。放到一次性 daemon 线程执行，
        // 避免在调用方（可能是主线程）上做 release/disconnect。
        Thread({
            ScanCancelRegistry.abortAll()
        }, "scan-abort").apply { isDaemon = true }.start()
        return true
    }

    /**
     * 退出播放会话。重复调用只记一次日志。
     * @return true 表示本次调用真的从「暂停」切到「运行」
     */
    fun resume(reason: String): Boolean {
        if (!pausedState.value) return false
        pausedState.value = false
        ProbeRuntime.setPlaybackSessionActive(false)
        // 与 [pause] 配对；remaining 由扫描循环在真正继续时补一条带 sid 的记录，
        // 没有存活的扫描任务时这里就是唯一一条恢复记录。
        TraceLog.event("scan", "后台扫描恢复信号 reason=$reason sid=$sessionId")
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

    /**
     * 需要在恢复时补一条带剩余数量的日志（与 pause 那条逐次对齐）时用这个重载。
     * 未暂停时立即返回 false，不产生任何日志。
     */
    suspend fun awaitResume(remaining: Int): Boolean {
        if (!pausedState.value) return false
        awaitResume()
        TraceLog.event("scan", "后台扫描恢复 remaining=$remaining sid=$sessionId")
        return true
    }

    /** 仅供单测：把状态复位成「运行中」 */
    internal fun resetForTest() {
        pausedState.value = false
        ProbeRuntime.setPlaybackSessionActive(false)
    }
}
