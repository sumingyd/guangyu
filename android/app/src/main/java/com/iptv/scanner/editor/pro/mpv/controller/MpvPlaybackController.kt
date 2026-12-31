package com.iptv.scanner.editor.pro.mpv.controller

import android.os.SystemClock
import android.util.Log
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.data.store.formatHttpHeaderFields
import com.iptv.scanner.editor.pro.data.store.isValidHttpProxy
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.mpv.MpvIo
import com.iptv.scanner.editor.pro.mpv.MpvProtocolConstants
import com.iptv.scanner.editor.pro.mpv.SwitchPerf
import com.iptv.scanner.editor.pro.player.FccHelper
import com.iptv.scanner.editor.pro.player.StreamGuardBridge
import com.iptv.scanner.editor.pro.player.TransportPolicy

/**
 * 播放控制子控制器：playFile/stop/pause/seek/volume/mute/speed/音轨字幕切换/章节/AB循环/逐帧。
 *
 * 持有频道切换状态（needPreStop/switchingChannel/pendingLoadUrl/loadingUrl/lastLoadedUrl/pendingEndFileError），
 * 这些字段为 public var 供 MpvController 门面的 event() 事件观察者访问。
 */
class MpvPlaybackController(private val host: MpvControllerHost) {

    @Volatile
    var needPreStop = false
        private set

    @Volatile
    var switchingChannel = false
        private set

    @Volatile
    var pendingLoadUrl: String = ""
        private set

    @Volatile
    var loadingUrl: String = ""
        private set

    var lastLoadedUrl: String = ""
        private set

    /**
     * 换台代次：每次 playFile 自增。
     * END_FILE 的延迟检查（300ms）与 VO 健康检查都绑定代次，
     * 代次变化说明已经开始新一次换台，旧检查必须作废。
     */
    @Volatile
    var switchGeneration: Long = 0
        private set

    /**
     * 加载代次：只有 [playFile] 会自增（[stop] 不自增）。
     *
     * 停止超时判死必须能回答「这期间是不是已经发起了新的加载」：现场 gen 6→7
     * 的那次误判里，`switchGeneration` 被 stop 自己也推进过，无法区分「新的换台」
     * 与「又一次停止」，所以单独用这个只由加载推进的代次做判据。
     */
    @Volatile
    var loadGeneration: Long = 0
        private set

    /**
     * 最近一次 FILE_LOADED 的单调时刻（0=本进程还没成功加载过）。
     * 停止超时期间只要有文件加载成功，就说明核心没死，不能判死。
     */
    @Volatile
    private var lastFileLoadedAtMs: Long = 0L

    /**
     * 旧换台任务在属性写入之间发现代次已变化时抛出，直接放弃后续写入与 loadfile。
     */
    private class SwitchSupersededException : RuntimeException()

    @Volatile
    var pendingEndFileError: Runnable? = null

    fun playFile(url: String) {
        // 核心已终止（shutdown 后无法重建）：不再静默 return，
        // 交给上层向界面暴露错误并降级到备用内核
        if (host.isCoreDead()) {
            Log.e(TAG, "playFile: mpv core is dead, cannot load $url")
            host.notifyPlaybackUnavailable()
            return
        }
        // P0：新的换台入口先取消上一路 4K 探测，避免旧探测继续读 mpv 属性。
        host.cancelSurfaceReuse4kProbe("new playFile")
        // 旧换台窗口的跳过采样计数先结账，再开启新窗口。
        host.finishSwitchSamplingWindow()
        switchGeneration++
        val gen = switchGeneration
        // 加载代次与换台代次一起推进：停止超时据此判断「期间是否已有新加载」
        loadGeneration++
        clearPendingEndFileError()
        loadingUrl = url
        pendingLoadUrl = url
        switchingChannel = true
        // 主线程只做状态登记；pre-load → loadfile → pause 全部在 mpv-io 串行执行。
        MpvIo.submit("preload+loadfile gen=$gen", gen, { switchGeneration }) {
            val needPreStopSnapshot = needPreStop
            val fileLoadedSnapshot = host.isFileLoaded()
            val preLoadStart = SystemClock.elapsedRealtime()
            try {
                if (needPreStopSnapshot) {
                    try {
                        MpvIo.command(arrayOf("stop"))
                        MpvIo.command(arrayOf("playlist-clear"))
                        Log.i(TAG, "playFile: pre-stop + playlist-clear (recovering from error)")
                    } catch (e: Throwable) {
                        Log.w(TAG, "playFile: pre-stop failed: ${e.message}")
                    }
                    needPreStop = false
                }
                if (fileLoadedSnapshot) {
                    TraceLog.event(
                        "playback",
                        "playFile: 跳过换台前冗余写入 demuxer-max-bytes=" +
                            "${MpvProtocolConstants.DEMUXER_MAX_BYTES_DEFAULT}（初始化已设，FILE_LOADED 后仍会再设）",
                        url
                    )
                }
                // setupProtocolOptions 的所有同步属性写入都在 mpv-io 完成。
                setupProtocolOptions(url, gen, logProperties = gen > 1)
            } catch (e: SwitchSupersededException) {
                TraceLog.event(
                    "playback",
                    "playFile: pre-load 放弃，已被新换台取代 gen=$gen now=$switchGeneration",
                    url
                )
                return@submit
            } catch (e: Throwable) {
                Log.w(TAG, "playFile: pre-load failed: ${e.message}")
            }
            if (switchGeneration != gen) {
                TraceLog.event(
                    "playback",
                    "playFile: pre-load 完成但已被新换台取代 gen=$gen now=$switchGeneration",
                    url
                )
                return@submit
            }
            val preLoadCost = SystemClock.elapsedRealtime() - preLoadStart
            if (gen > 1) {
                TraceLog.event("playback", "playFile: pre-load 完成 耗时=${preLoadCost}ms gen=$gen", url)
            }
            // 同一个串行任务里接着 loadfile + pause：顺序与 pre-load 严格一致，
            // 且不再回到主线程。
            doLoadFile(url, gen)
        }
    }

    /**
     * loadfile / pause 在 mpv-io 线程执行（由 [playFile] 的串行任务调用）。
     * load 前再次校验代次，旧频道不会在最后一步被加载进来。
     */
    private fun doLoadFile(url: String, gen: Long) {
        if (switchGeneration != gen) {
            Log.i(TAG, "playFile: skipped loadfile, superseded (gen=$gen, now=$switchGeneration)")
            return
        }
        val started = SystemClock.elapsedRealtime()
        try {
            // SAF content:// → fd://（零拷贝）；其它 URL 原样交给 mpv。
            // 注意：loadingUrl/pendingLoadUrl 仍保留原始 URL，用于换台竞态与续播比较。
            val loadUrl = com.iptv.scanner.editor.pro.player.LocalMediaStreams.mpvUrl(url)
            if (!url.startsWith("content://")) {
                // 切到本地路径/网络流时上一路的 SAF fd 已不再需要：
                // 退役并延迟关闭（8s 宽限，mpv 已 finish 用旧 fd），
                // 否则这个 fd 会一直挂到下次打开 content:// 或 stop 才释放。
                com.iptv.scanner.editor.pro.player.LocalMediaStreams.retireActive()
            }
            // FCC 会话诊断：播放本身也是一条连接，便于与缩略图/探测对比并发数
            com.iptv.scanner.editor.pro.diagnostics.FccSessionTrace.open(
                com.iptv.scanner.editor.pro.diagnostics.FccSessionTrace.SOURCE_PLAYER,
                url
            )
            MpvIo.command(arrayOf("loadfile", loadUrl))
            val loadCost = SystemClock.elapsedRealtime() - started
            MpvIo.setBoolean("pause", false)
            val totalCost = SystemClock.elapsedRealtime() - started
            Log.i(TAG, "playFile: loadfile $loadUrl (from $url, surface=${host.getMpvView()?.isSurfaceValid})")
            TraceLog.event(
                "playback",
                "playFile: loadfile gen=$gen loadfile耗时=${loadCost}ms " +
                    "pause耗时=${totalCost - loadCost}ms 合计=${totalCost}ms load=$loadUrl",
                url
            )
        } catch (e: Throwable) {
            Log.w(TAG, "playFile: loadfile failed: ${e.message}")
            TraceLog.warn(
                "playback",
                "playFile: loadfile 失败 gen=$gen 耗时=${SystemClock.elapsedRealtime() - started}ms err=${e.message}",
                url
            )
        }
    }

    fun markNeedPreStop() {
        needPreStop = true
        Log.i(TAG, "markNeedPreStop: next playFile will pre-stop before loadfile")
    }

    fun getPath(): String {
        return try {
            MpvIo.getString("path") ?: ""
        } catch (e: Throwable) {
            Log.w(TAG, "getPath failed: ${e.message}")
            ""
        }
    }

    /**
     * 停止播放 —— 不再等待可能已经死锁的 mpv 核心。
     *
     * 现场（北京卫视-4K）：核心卡死后点「停止播放」，`view-stop` 在 mpv-io 上
     * 阻塞 283s 不返回，再点一次就把主线程拖住 4.6s 弹 ANR。
     * 3744d77 复测仍然晚 10.7~11.2s 才落盘，原因有两层：
     * 1) `view-stop` 排在前面的 mpv-io 任务（pre-load / 截图）之后，停止动作本身被队列吃掉；
     * 2) 判定日志和主线程 64KB 全线程栈 dump 共用写锁。
     * 因此：
     * 1) 计时锚点在**本方法入口**同步落一条 `[stop-request]`，与任务何时被调度无关；
     * 2) 停止动作走 [MpvIo.requestStop] 直达通道，不排在共享队列之后；
     * 3) 到期只做「待确认」，真死由 [StopDeadlinePolicy] 在硬期限后判定（见 [watchStopDeadline]）。
     *
     * P0（换台时被判死）：`stop` 是同步 JNI，这台设备上稳定 >1.5s 才返回。原来
     * 1.5s 一到就判死并废弃会话，可这 1.5s 里用户已经换台、新会话的 loadfile 也
     * 完成了（现场 `起播 gen=6` → `loadfile gen=7` → 1539ms 判死），结果把刚重建
     * 的新会话一起打死，整段 0 条「首帧已出」。现在到期先校验代次与加载证据，
     * 期间有新的加载就只记录、不判死、不重置执行器、不通知会话废弃。
     */
    fun stop() {
        val requestedAt = SystemClock.elapsedRealtime()
        val busy = MpvIo.runningTaskInfo()
        // 计时锚点：下一份日志可以直接量「点击 → [stop-timeout]」的真实间隔
        TraceLog.eventBlocking(
            "playback",
            "[stop-request] 收到停止请求 mpv-io=" +
                (busy?.let { "${it.first} 已执行 ${it.second}ms" } ?: "idle") +
                " stopInFlight=${MpvIo.isStopInFlight()}"
        )
        // 停止播放时清理切换标志，否则下次换台失败时错误会被永久抑制
        clearSwitchingState()
        clearPendingLoadUrl()
        // player 槽位主动释放：停止/废弃都不保证还能收到 END_FILE
        com.iptv.scanner.editor.pro.diagnostics.FccSessionTrace.closePlayer("stop")
        // 作废所有在途换台任务：停止不再排在 loadfile 之后，
        // 若不换代次，已排队的 pre-load 会在 stop 之后把文件重新加载进来。
        switchGeneration++
        // 判死只对这一代加载有效：之后只要发起过新的加载，超时就与核心死没死无关
        val stopLoadGen = loadGeneration

        val stopReturnedAt = java.util.concurrent.atomic.AtomicLong(0L)
        val returnedLatch = java.util.concurrent.CountDownLatch(1)

        // 停止动作走直达通道：不排在 pre-load / 缩略图 / 媒体信息任务之后
        val accepted = MpvIo.requestStop {
            try {
                host.getMpvView()?.stop()
            } finally {
                val returnedAt = SystemClock.elapsedRealtime()
                stopReturnedAt.set(returnedAt)
                returnedLatch.countDown()
                // 真实耗时就是判据本身：返回了说明核心没死锁，按真实状态收敛即可
                TraceLog.eventBlocking(
                    "playback",
                    "[stop-return] 停止动作已返回 耗时=${returnedAt - requestedAt}ms（自点击），不废弃会话"
                )
            }
        }
        if (!accepted) {
            // 上一次停止还在 native 里阻塞：不再排队，也不新起一份计时。
            // 那一次自己的 [watchStopDeadline] 仍在跑，由它按硬期限收敛；
            // 这里若也跟着 1.5s 判死，等于用第二次点击的时间戳去判一个更早发起的停止。
            TraceLog.eventBlocking(
                "playback",
                "[stop-request] 上一次停止仍在 native 中执行，本次不再投递" +
                    "（由那一次的计时器在 ${STOP_ABANDON_MS}ms 硬期限后按真实状态收敛）"
            )
            return
        }
        watchStopDeadline(requestedAt, stopLoadGen, stopReturnedAt, returnedLatch)
    }

    /**
     * 停止超时的两段判定：软期限只标记待确认，硬期限才判死。
     *
     * 同步 `stop` 在真机上经常 1.5s 以上才返回，单纯拿一个阈值判「核心死锁」
     * 会把慢但正常的停止也算进去。所以：
     * - [STOP_DEADLINE_MS]：只落一条待确认日志，继续等真实返回值；
     * - [STOP_ABANDON_MS]：仍未返回且期间没有新的加载/加载成功 → 才判死；
     * - 期间一旦返回、或被新换台取代，直接退出，不碰执行器与会话状态。
     */
    private fun watchStopDeadline(
        requestedAt: Long,
        stopLoadGen: Long,
        stopReturnedAt: java.util.concurrent.atomic.AtomicLong,
        returnedLatch: java.util.concurrent.CountDownLatch,
    ) {
        Thread({
            try {
                Thread.sleep(STOP_DEADLINE_MS)
            } catch (_: InterruptedException) {
                return@Thread
            }
            // 软期限内已经返回：正常停止，直接退出（这份日志留给 [stop-return]）
            val returnedAt = stopReturnedAt.get()
            if (returnedAt != 0L && returnedAt - requestedAt < STOP_DEADLINE_MS) return@Thread
            var pendingLogged = false
            while (true) {
                val elapsed = SystemClock.elapsedRealtime() - requestedAt
                val verdict = StopDeadlinePolicy.evaluate(
                    stopLoadGeneration = stopLoadGen,
                    currentLoadGeneration = loadGeneration,
                    fileLoadedAfterStop = lastFileLoadedAtMs > requestedAt,
                    stopReturned = stopReturnedAt.get() != 0L,
                    elapsedMs = elapsed,
                    abandonAfterMs = STOP_ABANDON_MS,
                )
                when (verdict) {
                    StopDeadlinePolicy.Verdict.RETURNED -> {
                        // 停止其实已经返回，只是晚于软期限：按真实状态收敛
                        TraceLog.eventBlocking(
                            "playback",
                            "[stop-confirm] 停止动作在 ${stopReturnedAt.get() - requestedAt}ms 返回，待确认解除，不废弃会话"
                        )
                        return@Thread
                    }
                    StopDeadlinePolicy.Verdict.SUPERSEDED -> {
                        TraceLog.eventBlocking(
                            "playback",
                            "[stop-timeout] 停止 ${elapsed}ms 未返回，但期间已发起新换台/加载" +
                                "（loadGen=$stopLoadGen→$loadGeneration），不判死、不重置执行器"
                        )
                        return@Thread
                    }
                    StopDeadlinePolicy.Verdict.ABANDON -> {
                        TraceLog.errorBlocking(
                            "playback",
                            "[stop-timeout] 停止播放 ${elapsed}ms 未返回（自点击），" +
                                "期间无新加载也无加载成功，判定 mpv 核心死锁，废弃当前播放会话"
                        )
                        MpvIo.resetExecutor("stop-timeout")
                        host.onPlaybackSessionAbandoned()
                        return@Thread
                    }
                    StopDeadlinePolicy.Verdict.PENDING -> {
                        if (!pendingLogged) {
                            pendingLogged = true
                            // 软期限不判死：现场这台设备正常停止也要 1.5s 上下
                            TraceLog.eventBlocking(
                                "playback",
                                "[stop-confirm] 停止播放 ${elapsed}ms 未返回（自点击），" +
                                    "标记待确认并继续等待；到 ${STOP_ABANDON_MS}ms 仍未返回才废弃会话"
                            )
                        }
                        try {
                            returnedLatch.await(STOP_CONFIRM_POLL_MS, java.util.concurrent.TimeUnit.MILLISECONDS)
                        } catch (_: InterruptedException) {
                            return@Thread
                        }
                    }
                }
            }
        }, "mpv-stop-reaper").apply { isDaemon = true }.start()
    }

    fun togglePause() = MpvIo.enqueue { MpvIo.command(arrayOf("cycle", "pause")) }
    fun setPause(p: Boolean) = MpvIo.enqueue { MpvIo.setBoolean("pause", p) }

    fun seekTo(seconds: Double) =
        MpvIo.enqueue { MpvIo.setDouble("time-pos", seconds) }

    fun seekRelative(seconds: Double) =
        MpvIo.enqueue { MpvIo.command(arrayOf("seek", seconds.toString(), "relative")) }

    fun seekAbsolute(seconds: Double) =
        MpvIo.enqueue { MpvIo.command(arrayOf("seek", seconds.toString(), "absolute")) }

    fun setVolume(v: Int) =
        MpvIo.enqueue { MpvIo.setInt("volume", v.coerceIn(0, 130)) }

    fun adjustVolume(delta: Int) {
        val cur = host.getCurrentVolume()
        setVolume(cur + delta)
    }

    fun toggleMute() = MpvIo.enqueue { MpvIo.command(arrayOf("cycle", "mute")) }
    fun setMute(m: Boolean) = MpvIo.enqueue { MpvIo.setBoolean("mute", m) }

    fun setSpeed(s: Double) =
        MpvIo.enqueue { MpvIo.setDouble("speed", s.coerceIn(0.01, 100.0)) }

    fun cycleAudio() = MpvIo.enqueue { MpvIo.command(arrayOf("cycle", "audio")) }
    fun cycleSub() = MpvIo.enqueue { MpvIo.command(arrayOf("cycle", "sub")) }

    fun setAudioTrack(id: Int) = MpvIo.enqueue {
        try {
            MpvIo.setInt("aid", id)
        } catch (e: Exception) {
            MpvIo.command(arrayOf("set", "aid", id.toString()))
        }
    }

    fun setSubTrack(id: Int) = MpvIo.enqueue {
        try {
            MpvIo.setInt("sid", id)
        } catch (e: Exception) {
            MpvIo.command(arrayOf("set", "sid", id.toString()))
        }
    }

    /**
     * 加载外挂字幕。
     * @return false 表示核心不可用或当前没有加载文件，此时 sub-add 不会生效，调用方不得谎报成功
     */
    fun addSubtitleFile(path: String): Boolean {
        if (host.isCoreDead()) {
            Log.w(TAG, "addSubtitleFile: mpv core is dead, skip sub-add $path")
            return false
        }
        if (!host.isFileLoaded()) {
            Log.w(TAG, "addSubtitleFile: no file loaded, skip sub-add $path")
            return false
        }
        MpvIo.enqueue { MpvIo.command(arrayOf("sub-add", path, "select")) }
        return true
    }

    fun setChapter(idx: Int): Boolean {
        MpvIo.enqueue {
            try {
                MpvIo.setInt("chapter", idx)
            } catch (e: Exception) {
                MpvIo.command(arrayOf("set", "chapter", idx.toString()))
            }
        }
        return true
    }

    fun chapterNext(): Boolean {
        MpvIo.enqueue { MpvIo.command(arrayOf("add", "chapter", "1")) }
        return true
    }

    fun chapterPrev(): Boolean {
        MpvIo.enqueue { MpvIo.command(arrayOf("add", "chapter", "-1")) }
        return true
    }

    fun setAbLoopA(): Boolean {
        MpvIo.enqueue {
            val t = MpvIo.getDouble("time-pos") ?: 0.0
            MpvIo.setDouble("ab-loop-a", t)
        }
        return true
    }

    fun setAbLoopB(): Boolean {
        MpvIo.enqueue {
            val t = MpvIo.getDouble("time-pos") ?: 0.0
            MpvIo.setDouble("ab-loop-b", t)
        }
        return true
    }

    fun clearAbLoop() {
        MpvIo.enqueue {
            MpvIo.setString("ab-loop-a", "no")
            MpvIo.setString("ab-loop-b", "no")
        }
    }

    fun setLoopFile(mode: String): Boolean {
        MpvIo.enqueue { MpvIo.setString("loop-file", mode) }
        return true
    }

    fun setLoopPlaylist(mode: String): Boolean {
        MpvIo.enqueue { MpvIo.setString("loop-playlist", mode) }
        return true
    }

    fun frameStep(): Boolean {
        MpvIo.enqueue { MpvIo.command(arrayOf("frame-step")) }
        return true
    }

    fun frameBackStep(): Boolean {
        MpvIo.enqueue { MpvIo.command(arrayOf("frame-back-step")) }
        return true
    }

    fun showOsd(text: String, durationMs: Int) {
        MpvIo.enqueue { MpvIo.command(arrayOf("show-text", text, durationMs.toString())) }
    }

    /** 由 event() 在 FILE_LOADED 事件中调用，更新 lastLoadedUrl */
    fun onFileLoaded(url: String) {
        lastLoadedUrl = url
        // 停止超时的判据之一：这期间有文件加载成功 → 核心没死
        lastFileLoadedAtMs = SystemClock.elapsedRealtime()
        // 只有「刚加载完成的文件」就是当前待加载目标时，才清空换台状态。
        // 上一路的 FILE_LOADED 可能晚于新一轮 playFile 到达（事件线程与主线程交错），
        // 若无条件清空，会把新请求的 pendingLoadUrl 抹掉，START_FILE 拿不到归属 URL，
        // 甚至让新请求被误判成「被取代」而丢加载。
        if (pendingLoadUrl.isNotEmpty() && !loadedMatchesPending(url)) {
            Log.i(TAG, "FILE_LOADED for previous load ($url), keep pending=$pendingLoadUrl")
            return
        }
        loadingUrl = ""
        switchingChannel = false
        pendingLoadUrl = ""
        host.finishSwitchSamplingWindow()
        // FILE_LOADED 已到：取消 300ms 断流误报检查
        clearPendingEndFileError()
    }

    /**
     * FILE_LOADED 里的 path 是 mpv 实际加载的地址：content:// 来源会变成 fd://N，
     * 需要映射回原始 URL 再与 pendingLoadUrl 比较。
     */
    private fun loadedMatchesPending(loadedUrl: String): Boolean {
        val pending = pendingLoadUrl
        if (pending.isEmpty()) return true
        if (loadedUrl.isEmpty()) return false
        if (loadedUrl == pending) return true
        val source = com.iptv.scanner.editor.pro.player.LocalMediaStreams.sourceUrlOf(loadedUrl)
        return source != null && source == pending
    }

    /** 由 event() 在 START_FILE 事件中调用 */
    fun onStartFile() {
        loadingUrl = pendingLoadUrl
    }

    /** 由 event() 在 END_FILE 事件中调用 */
    fun onEndFile() {
        loadingUrl = ""
    }

    /**
     * 清理换台/加载态标志（不清 pendingLoadUrl）。
     *
     * 换台失败时 END_FILE 不会走到 FILE_LOADED，如果不显式清理，
     * switchingChannel 会永久为 true，导致后续所有错误回调被当作
     * 「换台中」静默吞掉，只能等超时换源。
     *
     * 注意：pendingLoadUrl 必须保留到 START_FILE 之后，
     * 否则 onStartFile 拿不到真实 URL，loadingUrl 永远为空，
     * END_FILE 归属判断会退化回全局 path。
     */
    fun clearSwitchingState() {
        switchingChannel = false
        loadingUrl = ""
        host.finishSwitchSamplingWindow()
    }

    /** 显式丢弃待加载 URL（用户 stop / 换台失败确认后调用） */
    fun clearPendingLoadUrl() {
        pendingLoadUrl = ""
    }

    /** 取消 300ms 断流误报检查（新换台开始 / FILE_LOADED 到达时调用） */
    fun clearPendingEndFileError() {
        pendingEndFileError?.let { host.getMpvView()?.asView()?.removeCallbacks(it) }
        pendingEndFileError = null
    }

    // -----------------------------------------------------------------
    // RTSP 传输方式自适应
    // -----------------------------------------------------------------

    /** 本次会话里各 host 成功出过画面的 RTSP 传输方式（不落盘：网络环境会变） */
    private val transportByHost = java.util.concurrent.ConcurrentHashMap<String, String>()

    /** 自动翻转只对「哪个 URL」生效：换到别的频道不再继承这次的 udp/tcp */
    private var transportOverrideUrl = ""

    private var transportOverrideTransport = ""

    /** 本次会话已经翻过传输方式的 URL（每 URL 只翻一次） */
    private var transportTriedUrl = ""

    private var transportFallbacks = 0

    private var transportLastFallbackAt = 0L

    /**
     * 本次加载实际写给 mpv 的 RTSP 传输方式。
     *
     * 自动模式：优先用同 host 本次会话成功过的值，否则先试 TCP；失败翻转后的
     * 覆盖值只对同一个 URL 生效。手动模式原样返回。
     */
    fun resolveRtspTransport(url: String): String {
        val mode = try { UserPrefs.getInstance().getRtspTransport() } catch (_: Throwable) {
            TransportPolicy.AUTO_PREFERRED
        }
        if (TransportPolicy.normalize(mode) == TransportPolicy.MODE_AUTO &&
            transportOverrideUrl == url && transportOverrideTransport.isNotEmpty()
        ) {
            return transportOverrideTransport
        }
        return TransportPolicy.resolve(mode, transportByHost[TransportPolicy.hostOf(url)])
    }

    /** 当前是否还允许为这个 URL 换另一种传输方式（供看门狗阶梯判定） */
    fun canFallbackTransport(url: String): Boolean = fallbackTransportFor(url) != null

    /**
     * 传输类失败后换另一种传输方式重载一次。
     *
     * 与换源逻辑的分工：这里只重载同一个 URL、不消耗换线预算、不触发切换频道；
     * 每 URL 一次、会话内有总次数与冷却（见 [TransportPolicy]）。
     *
     * @return true 表示已经发起了换传输方式的重载
     */
    fun retryWithAlternateTransport(url: String): Boolean {
        if (!TransportPolicy.isRtspUrl(url)) return false
        val next = fallbackTransportFor(url) ?: return false
        val used = resolveRtspTransport(url)
        transportTriedUrl = url
        transportOverrideUrl = url
        transportOverrideTransport = next
        transportFallbacks++
        transportLastFallbackAt = SystemClock.elapsedRealtime()
        Log.w(TAG, "rtsp transport: $used 取不到画面，换 $next 重试 url=$url")
        TraceLog.warn(
            "playback",
            "RTSP 传输自适配：$used 下没有画面，自动换 $next 重载一次" +
                "（本次会话第 $transportFallbacks 次，不写硬解黑名单）",
            url
        )
        playFile(url)
        return true
    }

    /** 首帧出画：记住这个 host 可用的传输方式，同一服务器的下一个频道直接用 */
    fun noteTransportSuccess(url: String) {
        if (!TransportPolicy.isRtspUrl(url)) return
        val host = TransportPolicy.hostOf(url)
        if (host.isEmpty()) return
        val used = resolveRtspTransport(url)
        if (transportByHost.put(host, used) != used) {
            Log.i(TAG, "rtsp transport: 记住 host=$host 可用 $used")
        }
    }

    private fun fallbackTransportFor(url: String): String? {
        if (!TransportPolicy.isRtspUrl(url)) return null
        val mode = try { UserPrefs.getInstance().getRtspTransport() } catch (_: Throwable) { null }
        return TransportPolicy.fallback(
            TransportPolicy.FallbackState(
                mode = mode,
                usedTransport = resolveRtspTransport(url),
                alreadyTriedForUrl = transportTriedUrl == url,
                sessionFallbacks = transportFallbacks,
                lastFallbackAtMs = transportLastFallbackAt,
                nowMs = SystemClock.elapsedRealtime(),
            )
        )
    }

    /**
     * 已经用完整探测预算重试过的 URL（同一 URL 只回退一次）。
     * setupProtocolOptions 按 URL 比对，避免换台时把回退预算误用到别的频道。
     */
    @Volatile
    private var fullProbeBudgetUrl = ""

    /**
     * 直播探测预算回退：1MB / 0.5s 探测失败或识别不出编码时，
     * 用原来的 5MB / 5s 重新加载一次。同一 URL 只回退一次，避免死循环。
     *
     * @return true 表示已经发起重载，调用方不要再走错误/降级流程
     */
    fun retryWithFullProbeBudget(url: String): Boolean {
        if (url.isEmpty()) return false
        if (!isLiveProbeBudgetUrl(url)) return false
        if (fullProbeBudgetUrl == url) return false
        fullProbeBudgetUrl = url
        Log.w(TAG, "probe budget: retry with full 5M/5s url=$url")
        SwitchPerf.markAbort("probe-fallback-reload")
        playFile(url)
        return true
    }

    /**
     * 换台开始（T0）调用：清掉「这一路已经用完整预算重探过」的记忆。
     *
     * 原来 fullProbeBudgetUrl 只在同一 URL 上永久生效，4K↔1080 来回切回同一个
     * 4K 频道时，第二轮就不会再重探，只能停在“只有声音没有画面”。
     */
    fun resetProbeBudgetForSwitch() {
        fullProbeBudgetUrl = ""
    }

    /** 是否是使用 1MB/0.5s 探测预算的直播流（TS / RTSP / RTP / FCC），排除 VOD/HLS */
    private fun isLiveProbeBudgetUrl(url: String): Boolean {
        val u = url.lowercase()
        if (".m3u8" in u || "format=hls" in u) return false
        if (isVodLikeUrl(u)) return false
        val path = u.substringBefore('?')
        return u.startsWith("rtsp://") || u.startsWith("rtp://") || u.startsWith("udp://") ||
            path.endsWith(".ts") || "/rtp/" in u
    }

    private fun setupProtocolOptions(url: String, gen: Long, logProperties: Boolean) {
        ensureCurrent(gen)
        if (url.isEmpty()) return
        fun set(name: String, value: String) = setProtocolString(gen, name, value, logProperties)
        val u = url.lowercase()
        val isNetwork = u.startsWith("http://") || u.startsWith("https://") ||
                u.startsWith("rtsp://") || u.startsWith("rtp://") || u.startsWith("udp://") ||
                u.startsWith("rtmp://") || ".m3u8" in u
        if (!isNetwork) {
            // 本地文件不参与网络协议调优，但必须复位上一频道（可能是 FCC/TS 流）留下的
            // demuxer 与零超时参数，否则会继承 mpegts 强制解封装或永不超时的行为
            resetProtocolOptions(gen, logProperties)
            return
        }

        // FCC 判定统一走 FccHelper.resolve：调优与代理通知共用同一结果。
        // 不允许这里再单独做字符串匹配，否则会出现“调优生效但通知静默”的分叉。
        val fccPlan = FccHelper.resolve(url)
        // 回看/时移是单播点播流，不得套用 FCC 的零超时与探针参数
        val isVod = isVodLikeUrl(u)
        val isFcc = fccPlan.isFcc && !isVod
        if (fccPlan.isFcc && isVod) {
            Log.i(TAG, "setupProtocolOptions: VOD/catchup 流，跳过 FCC 调优 url=$url")
        }
        try {
            // 直播探测预算：常规 1MB/0.5s；该 URL 探测失败后的回退轮使用 5MB/5s。
            //
            // 硬件解码（mediacodec）必须首播就给完整预算：探测不完整时 lavf 的 mpegts
            // 解封装拿不到 VPS/SPS/PPS，codecpar.extradata 为空，随后 ffmpeg 的
            // mediacodec_decode_init() 会直接调用 ff_hevc_decode_extradata(NULL, 0)，
            // 在 bytestream.h:141 断言 abort（实测电视 4K HEVC + FCC 首播必崩，堆栈
            // mediacodec_decode_init+0x1b8 → ff_hevc_decode_extradata+0x4f8）。
            // 这个崩溃点发生在解码器初始化内部，App 侧没有任何回调窗口可以事先拦截，
            // 唯一确定的做法是不把参数不完整的流交给硬解。软解没有这条路径，
            // 保持 1MB/0.5s 的低延迟。
            val hwDecode = runCatching { host.currentHwdec() != "no" }.getOrDefault(true)
            val fullProbe = url == fullProbeBudgetUrl || hwDecode
            if (!u.startsWith("rtsp://")) {
                set("user-agent", MpvProtocolConstants.USER_AGENT)
            }
            // 探测/读超时统一由共享解析逻辑给出（与桌面端同一份规则）；
            // 这版 libmpv 没有独立 probe 超时，只能把 probe 上限落到
            // demuxer-lavf-analyzeduration，真正卡死由首帧看门狗兜底。
            val prefs = UserPrefs.getInstance()
            val timeoutProfile = StreamGuardBridge.resolveTimeoutProfileCached(
                prefs.getTimeoutMs() / 1000.0,
                prefs.getProbeTimeoutMs() / 1000.0,
                prefs.getReadTimeoutMs() / 1000.0,
                prefs.getTimeoutMs() / 1000.0,
            )
            fun probeDur(auto: String): String =
                minOf(auto.toDouble(), timeoutProfile.probeSec).toString()

            // 慢源放弃：这版 libmpv 没有 source-timeout / stream-open-timeout /
            // demuxer-read-timeout（实测启动 rc=-5），只能用 network-timeout
            // 加 lavf 的 rw_timeout（微秒，读不到数据即放弃）。
            // FCC 流给 30s：代理要先向 FCC 服务器取关键帧再回填；
            // 其余网络流用共享 read 超时。
            val rwTimeoutUs = if (isFcc) {
                MpvProtocolConstants.FCC_RW_TIMEOUT_US
            } else {
                (timeoutProfile.readSec * 1_000_000).toLong()
            }
            set("stream-lavf-o", "verify=1,rw_timeout=$rwTimeoutUs")
            set("network-timeout", timeoutProfile.readSec.toString())
            applyHttpSettings(gen, logProperties)
            if (isFcc) {
                Log.i(TAG, "FCC stream: rw_timeout=${rwTimeoutUs}us, network-timeout=${timeoutProfile.readSec}s")
            }
            when {
                ".m3u8" in u || "format=hls" in u -> {
                    set("demuxer-lavf-format", "")
                    set("cache", "yes")
                    set("force-seekable", "yes")
                    set("demuxer-readahead-secs", "120")
                    set("cache-secs", "3600")
                    set("prefetch-playlist", "yes")
                    Log.i(TAG, "HLS options: readahead=120s, cache-secs=3600, prefetch=yes")
                }
                u.startsWith("rtsp://") -> {
                    // 自动模式在这里解析成具体的 tcp/udp（含「同 host 上次成功过」的记忆），
                    // 不再把用户设置里的 auto 直接写进 mpv。
                    val transport = resolveRtspTransport(url)
                    set("rtsp-transport", transport)
                    set("user-agent", MpvProtocolConstants.FCC_USER_AGENT)
                    set("cache", "yes")
                    set("demuxer-lavf-format", "")
                    set("cache-secs", "60")
                    if (transport == "udp") {
                        set("demuxer-lavf-probesize", if (fullProbe) "5000000" else "1000000")
                        set("demuxer-lavf-analyzeduration", probeDur(if (fullProbe) "5" else "0.5"))
                        set("demuxer-readahead-secs", "5")
                        set("force-seekable", "no")
                        Log.i(TAG, "RTSP-UDP options: probesize=${if (fullProbe) "5M" else "1M"}, " +
                            "analyzeduration=${if (fullProbe) "5s" else "0.5s"}, readahead=5s")
                    } else {
                        set("demuxer-lavf-probesize", if (fullProbe) "5000000" else "1000000")
                        set("demuxer-lavf-analyzeduration", probeDur(if (fullProbe) "5" else "0.5"))
                        set("demuxer-readahead-secs", "4")
                        Log.i(TAG, "RTSP-TCP options: probesize=${if (fullProbe) "5M" else "1M"}, " +
                            "analyzeduration=${if (fullProbe) "5s" else "0.5s"}, readahead=4s")
                    }
                }
                u.endsWith(".ts") || u.startsWith("udp://") || "/rtp/" in u || u.startsWith("rtp://") -> {
                    set("demuxer", "lavf")
                    set("demuxer-lavf-format", "mpegts")
                    set("demuxer-lavf-buffersize", "128000")
                    set("demuxer-lavf-probesize", if (fullProbe) "5000000" else "1000000")
                    set("demuxer-lavf-analyzeduration", probeDur(if (fullProbe) "5" else "0.5"))
                    // FCC 流缓冲更短，减少换台后首帧等待
                    set("demuxer-readahead-secs", if (isFcc) "4" else "15")
                    set("cache-secs", if (isFcc) "60" else "120")
                    set("cache", "yes")
                    set("force-seekable", "yes")
                    set("demuxer-seekable-cache", "yes")
                    Log.i(TAG, "TS/UDP/RTP options: probesize=${if (fullProbe) "5M" else "1M"}, " +
                        "analyzeduration=${if (fullProbe) "5s" else "0.5s"}, readahead=${if (isFcc) 4 else 15}s, " +
                        "fcc=$isFcc, hwdec=$hwDecode")
                }
                else -> {
                    set("demuxer-lavf-format", "")
                    if (isFcc && !fullProbe) {
                        set("demuxer-lavf-probesize", "1000000")
                        set("demuxer-lavf-analyzeduration", probeDur("0.5"))
                        set("demuxer-readahead-secs", "4")
                        set("cache-secs", "60")
                    } else {
                        set("demuxer-lavf-probesize", "5000000")
                        set("demuxer-lavf-analyzeduration", probeDur("5"))
                        set("demuxer-readahead-secs", "15")
                        set("cache-secs", "120")
                    }
                    set("cache", "yes")
                    set("force-seekable", "yes")
                    Log.i(TAG, "Generic stream options: probesize=${if (isFcc && !fullProbe) "1M" else "5M"}, " +
                        "analyzeduration=${probeDur(if (isFcc && !fullProbe) "0.5" else "5")}s, " +
                        "readahead=${if (isFcc && !fullProbe) "10s" else "15s"}, fcc=$isFcc, hwdec=$hwDecode")
                }
            }
        } catch (e: SwitchSupersededException) {
            throw e
        } catch (e: Throwable) {
            Log.w(TAG, "setupProtocolOptions failed: ${e.message}")
        }
    }

    /**
     * 回看 / 时移 / 点播类 URL 判定，与 PC 端 is_vod 关键字保持一致。
     * 这类流是单播点播，不能套用 FCC 的零超时参数。
     */
    private fun isVodLikeUrl(lowerUrl: String): Boolean =
        "playseek" in lowerUrl || "starttime=" in lowerUrl || "endtime=" in lowerUrl ||
                "timeshift" in lowerUrl || "catchup" in lowerUrl || "playback" in lowerUrl

    /**
     * 复位 [setupProtocolOptions] 会改写的协议/超时参数，避免本地文件或
     * 新协议流继承上一频道的 demuxer 与零超时设置。
     */
    private fun resetProtocolOptions(gen: Long, logProperties: Boolean) {
        ensureCurrent(gen)
        fun set(name: String, value: String) = setProtocolString(gen, name, value, logProperties)
        try {
            val prefs = UserPrefs.getInstance()
            val profile = StreamGuardBridge.resolveTimeoutProfileCached(
                prefs.getTimeoutMs() / 1000.0,
                prefs.getProbeTimeoutMs() / 1000.0,
                prefs.getReadTimeoutMs() / 1000.0,
                prefs.getTimeoutMs() / 1000.0,
            )
            set(
                "stream-lavf-o",
                "verify=1,rw_timeout=${(profile.readSec * 1_000_000).toLong()}"
            )
            set("network-timeout", profile.readSec.toString())
            // demuxer 是纯字符串选项，空串表示恢复默认的自动探测。
            // 不能写 "auto"：这版 libmpv 只认具体解复用器名，会被判定为不存在，
            // 导致本地文件报 "Demuxer auto does not exist" 而无法播放。
            set("demuxer", "")
            set("demuxer-lavf-format", "")
        } catch (e: SwitchSupersededException) {
            throw e
        } catch (e: Throwable) {
            Log.w(TAG, "resetProtocolOptions failed: ${e.message}")
        }
    }

    /**
     * 每次加载前把偏好里的 Referer / HTTP 代理 / 自定义请求头写回 mpv。
     *
     * 设置面板点「应用」时也会写一次，但 mpv 实例是进程级的：如果不在这里
     * 重新下发，冷启动后这些设置就静默丢失（PC 端是每次播放都下发）。
     */
    private fun applyHttpSettings(gen: Long, logProperties: Boolean) {
        ensureCurrent(gen)
        fun set(name: String, value: String) = setProtocolString(gen, name, value, logProperties)
        val prefs = UserPrefs.getInstance()
        set("referrer", prefs.getHttpReferer().trim())
        val proxy = prefs.getHttpProxy().trim()
        set("http-proxy", if (isValidHttpProxy(proxy)) proxy else "")
        set("http-header-fields", formatHttpHeaderFields(prefs.getHttpHeaders()))
    }

    /**
     * 换台 pre-load 的唯一属性写入口。
     *
     * - 每次写入前校验代次，旧任务在属性之间被取代后不会再继续写；
     * - 换台时逐条记录属性名 + 耗时，超过 50ms 用 WARN，便于下一份日志直接定位；
     * - 首播不记录，避免启动日志膨胀。
     */
    private fun setProtocolString(gen: Long, name: String, value: String, logProperties: Boolean) {
        ensureCurrent(gen)
        val start = SystemClock.elapsedRealtime()
        MpvIo.setString(name, value)
        val cost = SystemClock.elapsedRealtime() - start
        if (logProperties) {
            val message = "setupProtocolOptions 属性=$name 耗时=${cost}ms gen=$gen"
            if (cost >= 50L) TraceLog.warn("playback", message) else TraceLog.event("playback", message)
        }
    }

    private fun ensureCurrent(gen: Long) {
        if (switchGeneration != gen) throw SwitchSupersededException()
    }

    companion object {
        private const val TAG = "MpvController"

        /**
         * 停止播放的软期限：到期只标记「待确认」，不判死。
         *
         * 这台设备上同步 `stop` 正常也要 1.5s 上下才返回（现场 1539ms），
         * 拿它当死锁判据会把正常的慢停止误判成核心死。
         */
        private const val STOP_DEADLINE_MS = 1500L

        /**
         * 硬期限：软期限之后继续等到这里，仍未返回且这期间没有任何加载活动，
         * 才判定核心真死锁。真死锁实测 283s / 608s 从未返回，10s 足够区分
         * 「慢但会返回」与「永远不返回」，又不会让界面等太久。
         */
        private const val STOP_ABANDON_MS = 10_000L

        /** 待确认期间的复查间隔：既等停止返回，也复查「是否已被新换台取代」 */
        private const val STOP_CONFIRM_POLL_MS = 250L
    }
}

/**
 * 停止超时的判定规则（纯逻辑，便于单测）。
 *
 * 判死的前提是「停止一直没回来」且「期间没有任何加载活动」，
 * 两者缺一都不能废弃会话 —— 这正是现场把刚重建的新会话判死的原因。
 */
internal object StopDeadlinePolicy {

    enum class Verdict {
        /** 停止已经返回：按真实状态收敛，不废弃会话 */
        RETURNED,

        /** 期间已发起新换台/新 loadfile，或有文件加载成功：超时作废，不判死 */
        SUPERSEDED,

        /** 还没到硬期限：继续等真实结果 */
        PENDING,

        /** 核心确已死锁：废弃会话 */
        ABANDON,
    }

    /**
     * @param stopLoadGeneration stop 发起时刻的加载代次（只有 playFile 推进）
     * @param currentLoadGeneration 当前加载代次
     * @param fileLoadedAfterStop 停止请求之后是否有文件加载成功（核心活着的最硬证据）
     * @param stopReturned 同步 stop 是否已经返回
     * @param elapsedMs 自点击停止起的耗时
     * @param abandonAfterMs 硬期限
     */
    fun evaluate(
        stopLoadGeneration: Long,
        currentLoadGeneration: Long,
        fileLoadedAfterStop: Boolean,
        stopReturned: Boolean,
        elapsedMs: Long,
        abandonAfterMs: Long,
    ): Verdict = when {
        stopReturned -> Verdict.RETURNED
        currentLoadGeneration != stopLoadGeneration -> Verdict.SUPERSEDED
        fileLoadedAfterStop -> Verdict.SUPERSEDED
        elapsedMs >= abandonAfterMs -> Verdict.ABANDON
        else -> Verdict.PENDING
    }
}