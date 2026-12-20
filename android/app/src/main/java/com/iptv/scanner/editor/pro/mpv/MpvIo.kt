package com.iptv.scanner.editor.pro.mpv

import android.os.Looper
import android.util.Log
import com.iptv.scanner.editor.pro.BuildConfig
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import `is`.xyz.mpv.MPVLib
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.ScheduledThreadPoolExecutor
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

/**
 * 可替换的任务调度器。
 *
 * 生产用单线程 [ScheduledThreadPoolExecutor]（线程名 mpv-io）；单测用手动队列，
 * 以便确定性地验证「提交顺序」「代次过期丢弃」「连续换台只执行最新」。
 */
internal interface MpvTaskScheduler {
    fun execute(task: Runnable)
    fun schedule(delayMs: Long, task: Runnable)
}

/**
 * 播放链路唯一的 mpv I/O 串行执行器。
 *
 * 规则：主线程不再同步调用 `MPVLib.getProperty* / setProperty* / command`。
 * 所有会等 mpv 核心锁的调用都投递到这里，按提交顺序串行执行
 * （pre-load → loadfile → pause → 滤镜挂载/校验），主线程只接收结果并更新 UI。
 *
 * 同时提供 debug 构建下的「主线程违规调用」守卫：任何仍然从主线程进来的
 * 同步调用都会记一条 `[mpv-main-violation]` + 调用栈（全局限量，避免刷屏），
 * 下一份现场日志据此抓漏网调用。
 */
internal class MpvIo(
    @Volatile
    private var scheduler: MpvTaskScheduler,
    private val mainThreadProbe: () -> Boolean = { false },
    private val violationSink: (String) -> Unit = {},
    private val stallSink: (String) -> Unit = {},
    private val guardEnabled: Boolean = false,
) {
    private val swapCount = AtomicInteger()

    /**
     * 核心死锁时换一条干净的 mpv-io 线程。
     *
     * 死锁的 JNI 调用无法取消，旧线程会永久阻塞；因此最多换 [maxSwaps] 次
     * （默认 1 次），避免无限拉起新线程/泄漏旧实例。换线程后新任务不再排在
     * 死锁任务后面，但共享的 mpv 核心仍可能是死锁的 —— 由调用方标记核心不可用。
     */
    fun replaceScheduler(next: MpvTaskScheduler, maxSwaps: Int = 1): Boolean {
        if (swapCount.get() >= maxSwaps) return false
        swapCount.incrementAndGet()
        scheduler = next
        return true
    }

    private val violationTotal = AtomicInteger()
    private val violationPerApi = ConcurrentHashMap<String, AtomicInteger>()

    /** 当前正在执行的 mpv 任务名/起始时刻（System.nanoTime），供卡死看门狗采样 */
    @Volatile
    private var runningTask: String? = null

    @Volatile
    private var runningSinceNanos: Long = 0L

    @Volatile
    private var lastStallLogNanos: Long = 0L

    /** 是否有任务正在执行以及已执行多久（毫秒）；空闲返回 null。 */
    fun runningTaskInfo(): Pair<String, Long>? {
        val task = runningTask ?: return null
        val since = runningSinceNanos
        if (since <= 0L) return null
        val elapsedMs = (System.nanoTime() - since) / 1_000_000
        return task to elapsedMs
    }

    /**
     * mpv-io 卡死看门狗：同步 JNI 没有超时，核心锁被 native 侧长期持有时
     * 整个播放链会永久排队（界面还活着但没有新 loadfile）。这里只记录不恢复，
     * 供现场日志确认「卡在哪个任务、已经多久」。
     */
    fun checkStall(thresholdMs: Long = STALL_THRESHOLD_MS) {
        val info = runningTaskInfo() ?: return
        if (info.second < thresholdMs) return
        val now = System.nanoTime()
        if (lastStallLogNanos != 0L && (now - lastStallLogNanos) < STALL_LOG_INTERVAL_NANOS) return
        lastStallLogNanos = now
        stallSink(
            "[mpv-io-stall] task=${info.first} 已阻塞=${info.second}ms " +
                "thread=${Thread.currentThread().name}"
        )
    }

    fun isOnMainThread(): Boolean = try {
        mainThreadProbe()
    } catch (_: Throwable) {
        false
    }

    /**
     * 主线程违规守卫。只报「当前确实在主线程」的同步 mpv 调用；
     * 全局最多 [MAX_VIOLATIONS] 条、每个 API 最多 [MAX_PER_API] 条，
     * 保证漏网调用被记录但不会刷满 app.log。
     */
    fun checkThread(api: String) {
        if (!guardEnabled) return
        if (!isOnMainThread()) return
        if (violationTotal.get() >= MAX_VIOLATIONS) return
        val perApi = violationPerApi.computeIfAbsent(api) { AtomicInteger() }
        if (perApi.get() >= MAX_PER_API) return
        perApi.incrementAndGet()
        val seq = violationTotal.incrementAndGet()
        val frames = Thread.currentThread().stackTrace
            .dropWhile { it.className.contains("MpvIo") }
            .take(MAX_STACK_FRAMES)
            .joinToString("\n") { "    at $it" }
        violationSink(
            "[mpv-main-violation] api=$api thread=${Thread.currentThread().name} " +
                "n=$seq/$MAX_VIOLATIONS\n$frames"
        )
    }

    /** 无代次语义的投递（滤镜、音量、字幕等）。 */
    fun enqueue(name: String = "task", block: () -> Unit) = submit(name, null, null, block)

    /**
     * 投递到 mpv-io。带 [gen] + [currentGen] 时，执行前再校验一次代次，
     * 已被更新换台取代的任务直接丢弃（与原来的 pre-load 队列语义一致）。
     *
     * @param name 任务名，卡死看门狗会把它写进 [mpv-io-stall]
     */
    fun submit(name: String, gen: Long?, currentGen: (() -> Long)?, block: () -> Unit) {
        scheduler.execute {
            if (gen != null && currentGen != null && currentGen() != gen) return@execute
            runTask(name, block)
        }
    }

    /** 延迟投递（滤镜 1.5s 复查等），仍在 mpv-io 线程上按到期顺序执行。 */
    fun schedule(
        delayMs: Long,
        name: String = "delayed",
        gen: Long? = null,
        currentGen: (() -> Long)? = null,
        block: () -> Unit,
    ) {
        scheduler.schedule(delayMs) {
            if (gen != null && currentGen != null && currentGen() != gen) return@schedule
            runTask(name, block)
        }
    }

    private fun runTask(name: String, block: () -> Unit) {
        runningTask = name
        runningSinceNanos = System.nanoTime()
        try {
            runGuarded(block)
        } finally {
            runningTask = null
            runningSinceNanos = 0L
        }
    }

    private fun runGuarded(block: () -> Unit) {
        try {
            block()
        } catch (t: Throwable) {
            // 任务失败不能拖垮执行器；日志本身也可能在单测环境不可用
            runCatching { Log.w(TAG, "mpv-io task failed: ${t.message}", t) }
        }
    }

    // -----------------------------------------------------------------
    // 同步原语：只允许在 mpv-io 线程调用，主线程调用会被守卫记录。
    // -----------------------------------------------------------------
    fun command(args: Array<out String>) {
        checkThread("command")
        MPVLib.command(args)
    }

    fun observeProperty(name: String, format: Int) {
        checkThread("observeProperty")
        MPVLib.observeProperty(name, format)
    }

    fun getString(name: String): String? {
        checkThread("getPropertyString")
        return MPVLib.getPropertyString(name)
    }

    fun getInt(name: String): Int? {
        checkThread("getPropertyInt")
        return MPVLib.getPropertyInt(name)
    }

    fun getDouble(name: String): Double? {
        checkThread("getPropertyDouble")
        return MPVLib.getPropertyDouble(name)
    }

    fun getBoolean(name: String): Boolean? {
        checkThread("getPropertyBoolean")
        return MPVLib.getPropertyBoolean(name)
    }

    fun setString(name: String, value: String) {
        checkThread("setPropertyString")
        MPVLib.setPropertyString(name, value)
    }

    fun setInt(name: String, value: Int) {
        checkThread("setPropertyInt")
        MPVLib.setPropertyInt(name, value)
    }

    fun setDouble(name: String, value: Double) {
        checkThread("setPropertyDouble")
        MPVLib.setPropertyDouble(name, value)
    }

    fun setBoolean(name: String, value: Boolean) {
        checkThread("setPropertyBoolean")
        MPVLib.setPropertyBoolean(name, value)
    }

    companion object {
        private const val TAG = "MpvIo"
        private const val MAX_VIOLATIONS = 20
        private const val MAX_PER_API = 3
        private const val MAX_STACK_FRAMES = 14

        /** 单条 mpv 任务超过该时长记为卡死（同步 JNI 无超时，只能观测） */
        private const val STALL_THRESHOLD_MS = 3000L

        /** 卡死日志重复间隔，避免刷屏 */
        private const val STALL_LOG_INTERVAL_NANOS = 5_000_000_000L

        private fun newProductionScheduler(): MpvTaskScheduler = object : MpvTaskScheduler {
            private val executor: ScheduledExecutorService =
                ScheduledThreadPoolExecutor(1) { runnable ->
                    Thread(runnable, "mpv-io").apply { isDaemon = true }
                }

            override fun execute(task: Runnable) = executor.execute(task)

            override fun schedule(delayMs: Long, task: Runnable) {
                executor.schedule(task, delayMs, TimeUnit.MILLISECONDS)
            }
        }

        private fun defaultMainThreadProbe(): Boolean {
            val looper = Looper.myLooper() ?: return false
            return looper == Looper.getMainLooper()
        }

        private fun defaultViolationSink(text: String) {
            Log.w(TAG, text)
            TraceLog.warn("playback", text)
        }

        private fun defaultStallSink(text: String) {
            Log.w(TAG, text)
            TraceLog.warn("playback", text)
        }

        val shared = MpvIo(
            scheduler = newProductionScheduler(),
            mainThreadProbe = ::defaultMainThreadProbe,
            violationSink = ::defaultViolationSink,
            stallSink = ::defaultStallSink,
            guardEnabled = BuildConfig.DIAG_ENABLED,
        )

        /**
         * 重置 mpv-io 执行器（只换队列，不动 mpv 核心）。
         * @return false 表示已经换过，不再重复拉起线程
         */
        fun resetExecutor(reason: String): Boolean {
            val ok = shared.replaceScheduler(newProductionScheduler())
            TraceLog.errorBlocking(
                "playback",
                "mpv-io 执行器重置 ok=$ok reason=$reason（旧线程永久阻塞，最多重置一次）"
            )
            return ok
        }

        /** 当前正在执行的 mpv 任务（名, 已执行毫秒），空闲为 null；纯字段读，不碰 mpv */
        fun runningTaskInfo(): Pair<String, Long>? = shared.runningTaskInfo()

        // -----------------------------------------------------------------
        // 停止直达通道
        // -----------------------------------------------------------------

        private val stopLaneBusy = java.util.concurrent.atomic.AtomicBoolean(false)

        /**
         * 停止专用直达通道：新开一条线程立即执行，不排在 mpv-io 的任何任务之后。
         *
         * 现场（3744d77）：点「停止」后 `view-stop` 排在 pre-load / 截图等任务后面，
         * `[stop-timeout]` 虽然从点击起算 1500ms，但停止动作本身被队列吃掉约 9 秒。
         * 停止是最高优先级操作，因此不再走共享串行队列（缩略图/媒体信息任务
         * 既不可取消也不该有机会挡在它前面）。
         *
         * 同一时刻只允许一次停止尝试：上一次还在 native 里阻塞时**直接拒绝**，
         * 既不排队也不无限拉起线程（与 [resetExecutor] 只换一次队列同思路）。
         *
         * @return false 表示已有一次停止仍在执行（本次被拒绝）
         */
        fun requestStop(block: () -> Unit): Boolean {
            if (!stopLaneBusy.compareAndSet(false, true)) return false
            Thread({
                try {
                    block()
                } catch (t: Throwable) {
                    runCatching { Log.w(TAG, "mpv-stop lane failed: ${t.message}", t) }
                } finally {
                    stopLaneBusy.set(false)
                }
            }, "mpv-stop").apply { isDaemon = true }.start()
            return true
        }

        /** 是否已有一次停止仍在 native 里执行（入口据此拒绝重复停止） */
        fun isStopInFlight(): Boolean = stopLaneBusy.get()

        private val watchdogThread = Thread({
            while (true) {
                try {
                    Thread.sleep(1000)
                } catch (_: InterruptedException) {
                    return@Thread
                }
                try {
                    shared.checkStall()
                } catch (_: Throwable) {
                    // 看门狗自身不能影响播放
                }
            }
        }, "mpv-io-watch").apply { isDaemon = true }

        init {
            if (BuildConfig.DIAG_ENABLED) watchdogThread.start()
        }

        fun enqueue(name: String = "task", block: () -> Unit) = shared.enqueue(name, block)

        fun submit(name: String, gen: Long?, currentGen: (() -> Long)?, block: () -> Unit) =
            shared.submit(name, gen, currentGen, block)

        fun schedule(
            delayMs: Long,
            name: String = "delayed",
            gen: Long? = null,
            currentGen: (() -> Long)? = null,
            block: () -> Unit,
        ) = shared.schedule(delayMs, name, gen, currentGen, block)

        fun command(args: Array<out String>) = shared.command(args)
        fun observeProperty(name: String, format: Int) = shared.observeProperty(name, format)
        fun getString(name: String): String? = shared.getString(name)
        fun getInt(name: String): Int? = shared.getInt(name)
        fun getDouble(name: String): Double? = shared.getDouble(name)
        fun getBoolean(name: String): Boolean? = shared.getBoolean(name)
        fun setString(name: String, value: String) = shared.setString(name, value)
        fun setInt(name: String, value: Int) = shared.setInt(name, value)
        fun setDouble(name: String, value: Double) = shared.setDouble(name, value)
        fun setBoolean(name: String, value: Boolean) = shared.setBoolean(name, value)
    }
}
