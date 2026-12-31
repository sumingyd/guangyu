package com.iptv.scanner.editor.pro.mpv

import android.content.Context
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.util.Log
import android.view.SurfaceView
import android.view.ViewGroup
import android.widget.FrameLayout
import `is`.xyz.mpv.MPVLib
import com.iptv.scanner.editor.pro.BuildConfig
import com.iptv.scanner.editor.pro.NativeCrashLogger
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.data.store.PlayerSettingsStore
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.mpv.controller.FilterApplyCheck
import com.iptv.scanner.editor.pro.mpv.controller.MpvAudioEqController
import com.iptv.scanner.editor.pro.mpv.controller.MpvControllerHost
import com.iptv.scanner.editor.pro.mpv.controller.MpvFilterController
import com.iptv.scanner.editor.pro.mpv.controller.MpvPlaybackController
import com.iptv.scanner.editor.pro.mpv.controller.MpvScreenshotController
import com.iptv.scanner.editor.pro.mpv.controller.MpvSubtitleController
import com.iptv.scanner.editor.pro.mpv.controller.ThumbnailResult
import com.iptv.scanner.editor.pro.mpv.controller.MpvVideoEqController
import com.iptv.scanner.editor.pro.player.Attribution
import com.iptv.scanner.editor.pro.player.FailureAttribution
import com.iptv.scanner.editor.pro.player.FailureFacts
import com.iptv.scanner.editor.pro.player.FailureKind
import com.iptv.scanner.editor.pro.player.PlaybackWatchdogLadder
import com.iptv.scanner.editor.pro.player.Player
import com.iptv.scanner.editor.pro.player.PlayerCapabilities
import com.iptv.scanner.editor.pro.player.PlayerType
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * 同一 Surface 上第 2 个及以后 4K 会话的 configure 探测结论。
 */
internal enum class SurfaceReuse4kVerdict {
    /** 复用成功：正常出画且硬解未退化，不需要重建 Surface */
    REUSED,

    /** 判定 configure 失败（no-frame / hwdec-fallback），需要重建一次 Surface */
    NEEDS_REBUILD,

    /** 原因与 Surface 无关（暂停/缓冲/EOF/换台/无视频轨），不重建 */
    INCONCLUSIVE
}

/**
 * Compose 友好的 mpv 控制器门面：单例，持有 MPVView 引用，
 * 把 MPVLib 的属性/命令包装为 StateFlow + 命令方法。
 *
 * 门面委托 6 个子控制器：
 * - MpvPlaybackController：播放控制（playFile/stop/pause/seek/volume/speed/音轨/章节/AB循环/逐帧）
 * - MpvVideoEqController：视频均衡（亮度/对比度/饱和度/色相/Gamma/反交错/旋转/翻转/裁剪/3D）
 * - MpvAudioEqController：音频均衡（延迟/10段EQ/音调/声道信息/声道监控）
 * - MpvSubtitleController：字幕（可见性/延迟/缩放/位置/样式）
 * - MpvScreenshotController：截图
 * - MpvFilterController：滤镜（360°/运动补偿/超分辨率/着色器）
 *
 * 门面保留：生命周期管理、EventObserver、StateFlow 声明、通用属性/命令 API、媒体信息。
 */
class MpvController : MPVLib.EventObserver, Player, MpvControllerHost {

    override val playerType = PlayerType.MPV

    override val capabilities = PlayerCapabilities(
        supportsBrightness = true, supportsContrast = true, supportsSaturation = true,
        supportsHue = true, supportsGamma = true, supportsVideoRotate = true,
        supportsVideoFlip = true, supportsVideoCrop = true, supportsAudioDelay = true,
        supportsAudioEq = true, supportsSubDelay = true, supportsSubScale = true,
        supportsSubPos = true, supportsAbLoop = true, supportsLoopFile = true,
        supportsFrameStep = true, supportsChapters = true, supportsScreenshot = true,
        supportsOsd = true, supportsAddSubtitleFile = true,
        supportsSpeedControl = true, supportsTrackList = true,
        supportsHardwareDecodeSwitch = true
    )

    @Volatile
    private var mpvView: MPVViewLike? = null

    // -----------------------------------------------------------------
    // StateFlow（Compose 可观察状态）
    // -----------------------------------------------------------------
    private val _timePos = MutableStateFlow(0.0)
    override val timePos: StateFlow<Double> = _timePos.asStateFlow()

    private val _duration = MutableStateFlow(0.0)
    override val duration: StateFlow<Double> = _duration.asStateFlow()

    private val _paused = MutableStateFlow(true)
    override val paused: StateFlow<Boolean> = _paused.asStateFlow()

    private val _volume = MutableStateFlow(100)
    override val volume: StateFlow<Int> = _volume.asStateFlow()

    private val _muted = MutableStateFlow(false)
    override val muted: StateFlow<Boolean> = _muted.asStateFlow()

    private val _mediaTitle = MutableStateFlow("")
    override val mediaTitle: StateFlow<String> = _mediaTitle.asStateFlow()

    private val _trackListJson = MutableStateFlow("")
    override val trackListJson: StateFlow<String> = _trackListJson.asStateFlow()

    private val _eofReached = MutableStateFlow(false)
    override val eofReached: StateFlow<Boolean> = _eofReached.asStateFlow()

    private val _fileLoaded = MutableStateFlow(false)
    override val fileLoaded: StateFlow<Boolean> = _fileLoaded.asStateFlow()

    /**
     * 每次 FILE_LOADED 自增。
     *
     * 换台走 loadfile 替换，fileLoaded 的 false→true 可能被 StateFlow 合并成一次
     * 不产生变化的 true，只靠它做 key 的副作用会漏掉后续每一次换台；
     * HDR 配置等“每个文件都要重新判定”的逻辑必须挂在这个序号上。
     */
    private val _fileLoadSeq = MutableStateFlow(0)
    val fileLoadSeq: StateFlow<Int> = _fileLoadSeq.asStateFlow()

    /** mpv 实际生效的 hwdec（hwdec-current），用于设置页展示，避免用户不知道自己在软解 */
    private val _actualHwdec = MutableStateFlow("")
    val actualHwdec: StateFlow<String> = _actualHwdec.asStateFlow()

    /** 硬解崩溃黑名单当前是否生效 */
    private val _hwdecBlacklisted = MutableStateFlow(false)
    val hwdecBlacklisted: StateFlow<Boolean> = _hwdecBlacklisted.asStateFlow()

    /** mpv 实际生效的 vo（可能与用户偏好不同：默认 mediacodec_embed 起播失败会自动回退 gpu） */
    private val _actualVo = MutableStateFlow("")
    val actualVo: StateFlow<String> = _actualVo.asStateFlow()

    /** 是否发生过 mediacodec_embed → gpu 的自动回退 */
    private val _voAutoFallback = MutableStateFlow(false)
    val voAutoFallback: StateFlow<Boolean> = _voAutoFallback.asStateFlow()

    /**
     * 自适应渲染路径原因：
     * - "subtitle"：当前内容带字幕轨，已切 GPU 路径（mpv 才能渲染字幕）
     * - "filter"：用户启用了去色带/反交错/超分等 GPU 侧滤镜，已切 GPU 路径
     * - "fallback"：默认直写路径起播失败，自动回退
     * - null：默认直写路径或用户手动选择
     */
    private val _renderPathReason = MutableStateFlow<String?>(null)
    val renderPathReason: StateFlow<String?> = _renderPathReason.asStateFlow()

    /** 本次是否因字幕/滤镜临时切到了 GPU 路径（换台时据此切回直写） */
    @Volatile
    private var adaptiveGpuPath = false

    /** 自动回退回调（UI 线程）：参数为回退后的 vo，用于同步界面与提示 */
    @Volatile
    var onVoAutoFallback: ((String) -> Unit)? = null

    /** 滤镜挂载校验回调（UI 线程）：回读 vf / hwdec-current 后同步界面状态 */
    @Volatile
    var onFilterApplyCheck: ((FilterApplyCheck) -> Unit)? = null

    /** 每个进程只做一次 mediacodec_embed 自动回退，避免黑屏判定抖动时反复切 vo */
    @Volatile
    private var voFallbackDone = false

    /** 播放链看门狗阶梯（③）：单一 runnable 驱动 1.5s / 2s / 3s / 4s / 6s / 8s 六个检查点 */
    private var ladderRunnable: Runnable? = null
    private var ladderGen = 0L
    private var ladderStartedAtMs = 0L
    private var ladderLastStage: PlaybackWatchdogLadder.Stage? = null
    private var ladderWeakArmed = false
    private var ladderReloadUsed = false
    private var ladderFallbackUsed = false
    private var ladderTerminalUsed = false

    /** 本次阶梯最近一次失败归因（TRANSPORT / DECODE / RENDER / UNKNOWN） */
    @Volatile
    private var ladderAttribution: Attribution? = null

    /**
     * 黑帧兜底：PixelCopy 抓 SurfaceView 实际像素，连续 3s 纯黑才切换。
     * 覆盖 vo=gpu（→ gpu-dumb-mode）与 vo=gpu-next（→ 原地重挂渲染面），每次会话最多切一次。
     */
    private val gpuBlackWatchdog = GpuBlackWatchdog(object : GpuBlackWatchdog.Host {
        override fun surfaceView(): SurfaceView? = mpvView?.asView() as? SurfaceView

        override fun applyGpuDumbMode(): Boolean {
            return try {
                MPVView.sessionGpuDumbMode = true
                // 先写运行期选项，rebuild 走到 initialize 时还会再写一次（新实例）
                try {
                    MPVLib.setPropertyString("options/gpu-dumb-mode", "yes")
                } catch (e: Throwable) {
                    Log.w(TAG, "gpu-black: set gpu-dumb-mode failed: ${e.message}")
                }
                val rebuilt = rebuildWithVo("gpu", _hwdecCache)
                if (!rebuilt) {
                    mpvView?.reattachSurfaceWithVo("gpu")
                    val path = try { MPVLib.getPropertyString("path") } catch (_: Throwable) { null }
                    if (!path.isNullOrEmpty()) mpvView?.playFile(path)
                }
                _voCache = "gpu"
                _actualVo.value = "gpu"
                Log.i(TAG, "gpu-black: applied vo=gpu + gpu-dumb-mode=yes, rebuilt=$rebuilt")
                true
            } catch (e: Throwable) {
                Log.e(TAG, "gpu-black: apply gpu-dumb-mode failed", e)
                false
            }
        }

        override fun applyGpuNext(): Boolean {
            return try {
                applyVoSwitch("gpu-next", _hwdecCache)
                Log.i(TAG, "gpu-black: applied vo=gpu-next")
                true
            } catch (e: Throwable) {
                Log.e(TAG, "gpu-black: apply gpu-next failed", e)
                false
            }
        }

        override fun reattachCurrentVo(): Boolean {
            return try {
                val view = mpvView ?: return false
                val vo = _actualVo.value.ifEmpty { _voCache }
                if (vo.isEmpty() || vo == "null") return false
                // 重挂：vo=null → detach → attach → 尺寸 → force-window/vo，全程在 mpv-io 上串行
                view.reattachSurfaceWithVo(vo)
                // 只换了 VO/窗口、解码链没重建：重载一次让新 VO 拿到帧
                val path = try { MPVLib.getPropertyString("path") } catch (_: Throwable) { null }
                if (!path.isNullOrEmpty()) playFile(path)
                Log.i(TAG, "gpu-black: reattached vo=$vo + reload path=$path")
                true
            } catch (e: Throwable) {
                Log.e(TAG, "gpu-black: reattachCurrentVo failed", e)
                false
            }
        }

        override fun canRun(): Boolean =
            try { !UserPrefs.getInstance().isTvEmbedRequired() } catch (_: Throwable) { true }
    })

    /** 换台首帧耗时打点任务 */
    private var firstFramePerfRunnable: Runnable? = null

    /** 4K 复用 Surface 的 configure 探测任务（见 armSurfaceReuse4kProbe） */
    @Volatile
    private var surfaceReuse4kRunnable: Runnable? = null

    private val surfaceReuseProbeGuard = SurfaceReuseProbeGuard()

    /** 换台窗口内后台采样跳过的次数，窗口结束时合并成一条日志 */
    private val switchSamplingSkips = java.util.concurrent.atomic.AtomicInteger(0)

    /**
     * mpv 属性探测专用后台线程。
     *
     * MPVLib.getProperty* 是同步 JNI 调用，内部要拿 mpv 核心锁。4K + GPU-NEXT +
     * MediaCodec 起播时解复用/解码/首帧渲染会长时间持锁，在主线程读取会把 UI
     * 直接卡住；输入事件超过 5 秒派发不出去就是 ANR。所有首帧/健康检查轮询
     * 都放到这里，只在需要操作 View 时 post 回主线程。
     */
    private val probeThread: HandlerThread by lazy {
        HandlerThread("mpv-probe").apply { start() }
    }
    private val probeHandler: Handler by lazy { Handler(probeThread.looper) }

    /** 本次起播（loadfile）的发起时间，用于把「文件就绪/首帧」耗时写进现场日志 */
    @Volatile
    private var loadStartedAtMs = 0L

    /** 本会话内“会话级软解降级”的重试次数上限，防止在坏设备上反复崩溃 */
    private var hwdecRetryCount = 0

    private val _currentChapter = MutableStateFlow(-1)
    override val currentChapter: StateFlow<Int> = _currentChapter.asStateFlow()

    private val _chapterCount = MutableStateFlow(0)
    override val chapterCount: StateFlow<Int> = _chapterCount.asStateFlow()

    private val _videoWidth = MutableStateFlow(0)
    override val videoWidth: StateFlow<Int> = _videoWidth.asStateFlow()

    private val _videoHeight = MutableStateFlow(0)
    override val videoHeight: StateFlow<Int> = _videoHeight.asStateFlow()

    @Volatile
    var onFileError: (() -> Unit)? = null

    @Volatile
    private var suppressFileErrorFlag = false

    /**
     * 最近一次 Surface 重建（surfaceCreated）的时间。
     *
     * 重建渲染面不是流质量问题：缓冲观测据此在重建后的一小段时间内不触发换线，
     * 否则重建期间缓存/帧号本来就在恢复，会被判成「持续缓冲」立刻换源。
     */
    @Volatile
    var lastSurfaceRebuiltAtMs: Long = 0L
        private set

    private val _speed = MutableStateFlow(1.0)
    override val speed: StateFlow<Double> = _speed.asStateFlow()

    @Volatile
    private var _hwdecCache: String = "auto-copy"

    @Volatile
    private var _voCache: String = "gpu"

    /**
     * 换台期间抑制 setVoAndHwdec 对**旧** URL 的二次 loadfile。
     * 由 playChannel 在应用频道 vo/hwdec 之前置位，playFile 之后释放。
     */
    @Volatile
    private var voReloadSuppressed = false

    // -----------------------------------------------------------------
    // 子控制器
    // -----------------------------------------------------------------
    private val playbackController = MpvPlaybackController(this)
    private val videoEqController = MpvVideoEqController(this)
    private val audioEqController = MpvAudioEqController(this)
    private val subtitleController = MpvSubtitleController(this)
    private val screenshotController = MpvScreenshotController(this)
    private val filterController = MpvFilterController(this)

    // -----------------------------------------------------------------
    // MpvControllerHost 实现
    // -----------------------------------------------------------------
    override fun postOnUiThread(block: () -> Unit) {
        val v = mpvView
        if (v != null) {
            v.asView().post { block() }
        } else {
            Log.w(TAG, "MPVView not attached, skip command")
        }
    }

    override fun getMpvView(): MPVViewLike? = mpvView

    override fun isFileLoaded(): Boolean = _fileLoaded.value

    override fun getCurrentVolume(): Int = _volume.value

    override fun isSwitchInProgress(): Boolean = playbackController.switchingChannel

    override fun noteSwitchSamplingSkipped() {
        switchSamplingSkips.incrementAndGet()
    }

    override fun finishSwitchSamplingWindow() {
        val skipped = switchSamplingSkips.getAndSet(0)
        if (skipped > 0) {
            TraceLog.event("playback", "换台期间跳过采样 ${skipped} 次")
        }
    }

    // -----------------------------------------------------------------
    // 生命周期
    // -----------------------------------------------------------------
    fun attach(view: MPVViewLike) {
        this.mpvView = view
        // Activity/View 重建说明上一次判死的那次停止早已过去（用户「退出应用再打开」）：
        // 复位废弃标记，否则新会话的第一个 loadfile 就被 isCoreDead 直接拒绝，
        // 表现就是重建后一直黑屏、只能杀进程。
        resetAbandonedSession("attach")
        // MPVLib.observers 允许重复加入、removeObserver 只删第一个：重建 vo 会反复
        // attach，若只 add 会累积同一 observer，导致一次事件被处理多次。先删再加，
        // 让 attach 具备幂等性。
        MPVLib.removeObserver(this)
        MPVLib.addObserver(this)
        // observeProperty 是同步 JNI：投到 mpv-io 注册，主线程不碰 mpv 核心锁
        MpvIo.enqueue {
            try {
                MpvIo.observeProperty("chapter", MPVLib.MpvFormat.MPV_FORMAT_INT64)
                MpvIo.observeProperty("chapter-count", MPVLib.MpvFormat.MPV_FORMAT_INT64)
                MpvIo.observeProperty("width", MPVLib.MpvFormat.MPV_FORMAT_INT64)
                MpvIo.observeProperty("height", MPVLib.MpvFormat.MPV_FORMAT_INT64)
                MpvIo.observeProperty("speed", MPVLib.MpvFormat.MPV_FORMAT_DOUBLE)
                MpvIo.observeProperty("path", MPVLib.MpvFormat.MPV_FORMAT_STRING)
                MpvIo.observeProperty("sub-visibility", MPVLib.MpvFormat.MPV_FORMAT_FLAG)
                MpvIo.observeProperty("hwdec-current", MPVLib.MpvFormat.MPV_FORMAT_STRING)
                // 自动帧率：内容帧率变化时重新投票（直播/点播开关在设置里）
                MpvIo.observeProperty("container-fps", MPVLib.MpvFormat.MPV_FORMAT_DOUBLE)
                // 冻结检测心跳：帧计数变化由 mpv 事件线程主动推送，检测侧不再读属性
                MpvIo.observeProperty("estimated-frame-number", MPVLib.MpvFormat.MPV_FORMAT_INT64)
                // 队列快照：demuxer-cache-state 是 NODE，MPVLib 的事件回调只支持
                // INT64/FLAG/DOUBLE/STRING，因此订阅它的标量子属性（同一份数据的投影），
                // 让看门狗能区分「解码停」与「队列空」。time-pos 已由
                // BaseMPVView.observeProperties 订阅，这里不重复注册。
                MpvIo.observeProperty("demuxer-cache-time", MPVLib.MpvFormat.MPV_FORMAT_DOUBLE)
                MpvIo.observeProperty("demuxer-cache-duration", MPVLib.MpvFormat.MPV_FORMAT_DOUBLE)
                MpvIo.observeProperty("demuxer-cache-idle", MPVLib.MpvFormat.MPV_FORMAT_FLAG)
            } catch (e: Throwable) {
                Log.w(TAG, "observeProperty failed: ${e.message}")
            }
        }

        try {
            _hwdecBlacklisted.value = UserPrefs.getInstance().isHwdecBlacklisted()
            _voAutoFallback.value = UserPrefs.getInstance().isVoAutoFallback()
            // 冷启动时 MPVView 直接用持久化的 vo/hwdec 初始化，_voCache/_hwdecCache 还是
            // 字段默认值（gpu/auto-copy）。不同步的话，超时回退与默认路径回退的门禁
            // （_voCache == "mediacodec_embed"、_voCache != prefs.getVo()）会把整条链路挡掉。
            val prefs = UserPrefs.getInstance()
            _voCache = prefs.getVo()
            _hwdecCache = prefs.getHwdec()
            Log.i(TAG, "attach: synced render path vo=$_voCache hwdec=$_hwdecCache")
        } catch (e: Throwable) {
            Log.w(TAG, "attach: read hwdec blacklist failed: ${e.message}")
        }

        // pause 状态回读是同步 JNI：放到 mpv-io，读到后回写 StateFlow（线程安全）
        MpvIo.enqueue {
            try {
                val currentPause = MpvIo.getBoolean("pause") ?: true
                _paused.value = currentPause
                Log.i(TAG, "attach: synced pause state from mpv: $currentPause")
            } catch (e: Throwable) {
                Log.w(TAG, "attach: sync pause state failed: ${e.message}")
            }
        }

        videoEqController.setDeinterlace(UserPrefs.getInstance().getDeinterlace())

        view.onInstanceRecreated = {
            Log.i(TAG, "onInstanceRecreated: re-observing properties after mpv core re-creation")
            MpvIo.enqueue {
                try {
                    MpvIo.observeProperty("chapter", MPVLib.MpvFormat.MPV_FORMAT_INT64)
                    MpvIo.observeProperty("chapter-count", MPVLib.MpvFormat.MPV_FORMAT_INT64)
                    MpvIo.observeProperty("width", MPVLib.MpvFormat.MPV_FORMAT_INT64)
                    MpvIo.observeProperty("height", MPVLib.MpvFormat.MPV_FORMAT_INT64)
                    MpvIo.observeProperty("speed", MPVLib.MpvFormat.MPV_FORMAT_DOUBLE)
                    MpvIo.observeProperty("path", MPVLib.MpvFormat.MPV_FORMAT_STRING)
                    MpvIo.observeProperty("sub-visibility", MPVLib.MpvFormat.MPV_FORMAT_FLAG)
                    MpvIo.observeProperty("hwdec-current", MPVLib.MpvFormat.MPV_FORMAT_STRING)
                    MpvIo.observeProperty("container-fps", MPVLib.MpvFormat.MPV_FORMAT_DOUBLE)
                    MpvIo.observeProperty("estimated-frame-number", MPVLib.MpvFormat.MPV_FORMAT_INT64)
                    MpvIo.observeProperty("demuxer-cache-time", MPVLib.MpvFormat.MPV_FORMAT_DOUBLE)
                    MpvIo.observeProperty("demuxer-cache-duration", MPVLib.MpvFormat.MPV_FORMAT_DOUBLE)
                    MpvIo.observeProperty("demuxer-cache-idle", MPVLib.MpvFormat.MPV_FORMAT_FLAG)
                } catch (e: Throwable) {
                    Log.w(TAG, "onInstanceRecreated: observeProperty failed: ${e.message}")
                }
            }
            videoEqController.setDeinterlace(UserPrefs.getInstance().getDeinterlace())
        }

        view.onSurfaceRebuilt = {
            cancelPendingFileError()
            clearSuppressFileError(delayMs = 1000)
            lastSurfaceRebuiltAtMs = android.os.SystemClock.elapsedRealtime()
        }

        view.onSurfaceAboutToDestroy = {
            suppressFileError()
            Log.i(TAG, "onSurfaceAboutToDestroy: suppressFileError enabled")
        }

        // 核心不可用：不再静默失败，转成播放错误交给界面（触发换源/提示/降级）
        view.onCoreUnavailable = {
            Log.e(TAG, "onCoreUnavailable: mpv core is dead, surfacing playback error")
            postOnUiThread { onFileError?.invoke() }
        }

        Log.i(TAG, "MpvController attached to MPVView")
    }

    override fun attachView(view: Any) {
        if (view is MPVViewLike) {
            attach(view)
        } else {
            Log.w(TAG, "attachView: view is not MPVViewLike (${view.javaClass.name}), ignored")
        }
    }

    override fun detach() {
        gpuBlackWatchdog.cancel()
        val v = mpvView
        if (v != null) {
            // 清空全部回调：旧 View 的 surfaceDestroyed 仍可能晚于 detach 触发，
            // 若保留 onSurfaceAboutToDestroy，会把新会话的 suppressFileErrorFlag
            // 置位，导致断流不报错、不换源。
            v.onInstanceRecreated = null
            v.onSurfaceRebuilt = null
            v.onSurfaceAboutToDestroy = null
            v.onCoreUnavailable = null
            v.asView().post {
                try {
                    // 不能在主线程同步 command：核心死锁时它永久阻塞（ANR）。
                    // 正常路径排到 mpv-io，核心已废弃时直接跳过（进程内本来也停不掉）。
                    if (MPVView.coreAbandoned) {
                        Log.w(TAG, "detach: 核心已废弃，跳过 stop")
                    } else {
                        MpvIo.enqueue("detach-stop") { v.stop() }
                    }
                } catch (e: Throwable) {
                    Log.w(TAG, "detach: stop failed: ${e.message}")
                }
            }
        }
        // removeObserver 本身只是链表操作，但它要拿 MPVLib.observers 锁；
        // 该锁由 mpv 事件线程在处理回调期间持有，而 FILE_LOADED/END_FILE 回调里会做
        // 同步 JNI（getPropertyString 等）。核心死锁时事件线程永远出不来，
        // 主线程在这里等锁就是 5 秒以上的 ANR（3744d77 现场 5116ms）。
        Thread({
            try {
                MPVLib.removeObserver(this@MpvController)
            } catch (e: Exception) {
                Log.w(TAG, "detach: removeObserver failed: ${e.message}")
            }
        }, "mpv-observer-detach").apply { isDaemon = true }.start()
        this.mpvView = null
        _fileLoaded.value = false
        _eofReached.value = false
        _timePos.value = 0.0
        _duration.value = 0.0
        _paused.value = true
        Log.i(TAG, "MpvController detached")
    }

    // -----------------------------------------------------------------
    // vo / hwdec（门面保留，涉及 _voCache/_hwdecCache 和 reattachSurfaceWithVo）
    // -----------------------------------------------------------------

    /**
     * 换台前调用：抑制紧接着的那次 setVoAndHwdec 对当前（旧）URL 的二次 loadfile。
     *
     * playChannel 的流程是「应用频道 vo/hwdec → playFile 新 URL」，如果不抑制，
     * setVoAndHwdec 会先把旧 URL 重新 loadfile，与 FCC JOIN 新组播的时序冲突。
     * 必须在 playFile 之后调用 [releaseVoReloadSuppression]，避免标记滞留影响后续手动切换。
     */
    fun suppressVoReloadOnSwitch() {
        voReloadSuppressed = true
    }

    /**
     * 释放 [suppressVoReloadOnSwitch] 的标记。投递到 UI 线程队列尾部，
     * 保证排在 setVoAndHwdec 的 UI 任务之后执行（两者共用同一个 View 的 Handler 队列）。
     */
    fun releaseVoReloadSuppression() {
        if (mpvView == null) {
            voReloadSuppressed = false
            return
        }
        postOnUiThread { voReloadSuppressed = false }
    }

    /** 用户显式重新选择 vo：清掉本进程的「已自动回退」记忆，允许再次尝试默认渲染路径 */
    fun resetVoFallbackForUser() {
        voFallbackDone = false
        _voAutoFallback.value = false
    }

    /**
     * 换台开始（T0）调用：本路重新获得一次「完整探测预算重探」的机会。
     * 4K↔1080 反复切回同一个 URL 时，旧实现只在第一轮重探，之后只能停在只有音频。
     */
    fun resetProbeBudgetForSwitch() {
        playbackController.resetProbeBudgetForSwitch()
    }

    fun setVoAndHwdec(vo: String, hwdec: String): String? {
        // arm32 电视/盒子：运行中切 vo（任一方向）都会在 video-reconfig 阶段结束进程
        // （exit(1)，无 Java 异常；实测 embed→gpu 也会崩）。这里只落盘选择，重启播放器
        // 后以 init option 形式生效。
        if (_actualVo.value != vo) {
            try {
                val p = UserPrefs.getInstance()
                if (p.isTvEmbedRequired()) {
                    p.setVo(vo)
                    p.setHwdec(hwdec)
                    p.setVoFallbackConfirmed(true)
                    Log.i(TAG, "setVoAndHwdec: arm32 TV 运行中不切 vo（$vo），已落盘，重启播放器后生效")
                    return null
                }
            } catch (_: Throwable) {
            }
        }
        // 目标组合与当前一致：什么都不做，避免无谓重建（重建在 arm32 电视上也可能崩）
        if (vo == _actualVo.value && hwdec == _hwdecCache) return null
        val hasFile = _fileLoaded.value
        TraceLog.event("render", "切换渲染路径请求 vo=$vo hwdec=$hwdec 当前vo=${_actualVo.value} 当前hwdec=$_hwdecCache")
        // 显式设置 vo（用户切换 / 重置）视为重新选择：允许再次尝试 mediacodec_embed
        voFallbackDone = false
        // 用户显式选择路径后，清掉自适应（字幕/滤镜）临时切换标记
        adaptiveGpuPath = false
        _renderPathReason.value = null
        // houdini 转译层（x86 模拟器）强制软解：硬解码器 teardown 会 SIGSEGV
        val effectiveHwdec = MPVView.sanitizeHwdec(hwdec, vo)
        // hwdec 是同步 JNI：先投到 mpv-io 写，再回主线程做 Surface 重建/重挂，
        // 既保证「先写 hwdec 再重建」的顺序，又不让主线程等 mpv 核心锁。
        MpvIo.enqueue {
            try {
                MpvIo.setString("hwdec", effectiveHwdec)
                _hwdecCache = effectiveHwdec
            } catch (e: Throwable) {
                Log.w(TAG, "setVoAndHwdec: set hwdec failed: ${e.message}")
            }
            postOnUiThread {
            try {
                // 立刻把新 hwdec 记进会话标记：硬解在一些车机上切换后几百毫秒内就会
                // SIGSEGV，等到 file-loaded 再写就来不及，下次启动会误判成「软解崩的」，
                // 于是又用崩溃值启动一次、多崩一轮才进黑名单。
                mpvView?.asView()?.context?.let {
                    NativeCrashLogger.setActiveDecode(it, vo, effectiveHwdec)
                }
                // 运行中切换 vo 必须重建 MPVView：reattachSurfaceWithVo 在 arm32 电视上
                // 切到 mediacodec_embed 会在 video-reconfig 阶段让进程静默退出。
                val rebuilt = rebuildWithVo(vo, effectiveHwdec)
                if (!rebuilt) mpvView?.reattachSurfaceWithVo(vo)
                _voCache = vo
                _actualVo.value = vo
                _voAutoFallback.value = try { UserPrefs.getInstance().isVoAutoFallback() } catch (_: Throwable) { false }

                if (rebuilt) {
                    // 重建时 MPVView.destroy() 已保存 path，新实例在 surfaceCreated 后自动恢复播放
                    Log.i(TAG, "setVoAndHwdec: rebuilt player with vo=$vo, hwdec=$effectiveHwdec")
                    Log.i(TAG, "diagnostic: ${mpvView?.getDiagnosticInfo()}")
                    return@postOnUiThread
                }

                // path 回读 / 旧 URL 重载同样不在主线程做：投递到 mpv-io 串行队列
                val suppressed = voReloadSuppressed
                val pendingUrl = playbackController.pendingLoadUrl
                MpvIo.enqueue {
                    try {
                        val path = try { MpvIo.getString("path") } catch (_: Throwable) { null }
                        // 保守处理换台时序：抑制标记，或已有新的 loadfile 在途时，
                        // 都不对旧 URL 二次 loadfile，交给随后的 playFile 一次性加载新 URL。
                        val superseded = playbackController.switchingChannel &&
                                pendingUrl.isNotEmpty() &&
                                pendingUrl != path
                        if (suppressed || superseded) {
                            Log.i(TAG, "setVoAndHwdec: 换台在途，跳过对旧 URL 的重载 (path=$path, pending=$pendingUrl)")
                        } else if (path != null && path.isNotEmpty()) {
                            MpvIo.command(arrayOf("loadfile", path))
                            MpvIo.setBoolean("pause", false)
                        }
                    } catch (e: Throwable) {
                        Log.w(TAG, "setVoAndHwdec: reload old url failed: ${e.message}")
                    }
                }
                Log.i(TAG, "setVoAndHwdec: vo=$vo, hwdec=$hwdec, hasFile=$hasFile")
                Log.i(TAG, "diagnostic: ${mpvView?.getDiagnosticInfo()}")
            } catch (e: Throwable) {
                Log.e(TAG, "setVoAndHwdec failed", e)
            }
            }
        }
        return if (hasFile) "reloaded" else null
    }

    /**
     * 如果当前处于“会话级软解降级”，解除降级并重新尝试硬解。
     *
     * 旧实现里 sessionHwdecOverride 一旦置位在进程内永不恢复，
     * 用户手动改回硬解 / 换台都救不回来（表现为“MPV 一直卡，ExoPlayer 不卡”）。
     * 这里加一个进程内重试预算，避免在真正会崩的设备上反复触发。
     */
    fun retryHardwareDecodeIfDegraded(trigger: String) {
        if (!MPVView.hasSessionHwdecOverride()) return
        if (hwdecRetryCount >= MAX_HWDEC_RETRIES_PER_SESSION) {
            Log.w(TAG, "retryHardwareDecode skipped ($trigger): retry budget exhausted ($hwdecRetryCount)")
            return
        }
        hwdecRetryCount++
        MPVView.clearSessionHwdecOverride(trigger)
        val desired = try { UserPrefs.getInstance().getHwdec() } catch (_: Throwable) { MPVView.DEFAULT_HWDEC }
        val effective = MPVView.sanitizeHwdec(desired, _voCache)
        _hwdecCache = effective
        Log.w(TAG, "retryHardwareDecode: trigger=$trigger, retry=$hwdecRetryCount, desired=$desired, effective=$effective")
        if (effective == "no") return
        MpvIo.enqueue {
            try {
                MpvIo.setString("hwdec", effective)
            } catch (e: Throwable) {
                Log.w(TAG, "retryHardwareDecode: set hwdec failed: ${e.message}")
            }
        }
    }

    /** 用户手动切换 hwdec：重置重试预算，给一次干净的重试机会 */
    fun resetHwdecRetryBudget() {
        hwdecRetryCount = 0
    }

    override fun setHardwareDecode(enabled: Boolean): Boolean {
        val prefs = try { UserPrefs.getInstance() } catch (_: Throwable) { return false }
        // 电视/盒子：硬解固定 mediacodec_embed + mediacodec（不碰 AImageReader/copy-back）；
        // 手机：gpu-next + mediacodec 直通。软解时 mediacodec_embed 无解码器直渲，退回 gpu。
        val vo = prefs.voForHardwareDecode(enabled, _voCache)
        val hwdec = prefs.hwdecForHardwareDecode(enabled, _hwdecCache)
        setVoAndHwdec(vo, hwdec)
        Log.i(TAG, "setHardwareDecode: enabled=$enabled, vo=$vo, hwdec=$hwdec")
        return true
    }

    override fun isHardwareDecodeEnabled(): Boolean {
        return try {
            val hwdec = _hwdecCache
            hwdec != "no"
        } catch (e: Throwable) { true }
    }

    override fun currentHwdec(): String = _hwdecCache

    // -----------------------------------------------------------------
    // 日志等级 / 视频信息（门面保留，依赖 StateFlow）
    // -----------------------------------------------------------------
    fun setMpvLogLevel(level: String) {
        val mpvMsgLevel = MpvLogLevelMapper.toMpvValue(level)
        postOnUiThread {
            try {
                MPVLib.setPropertyString("msg-level", mpvMsgLevel)
                Log.i(TAG, "setMpvLogLevel: level=$level → msg-level=$mpvMsgLevel")
            } catch (e: Throwable) {
                Log.e(TAG, "setMpvLogLevel failed", e)
            }
        }
    }

    fun getVideoAspectRatio(): android.util.Rational? {
        val w = _videoWidth.value
        val h = _videoHeight.value
        if (w <= 0 || h <= 0) return null
        val g = gcd(w, h)
        return try {
            android.util.Rational(w / g, h / g)
        } catch (e: Throwable) {
            null
        }
    }

    fun getVideoBoundsOnScreen(): android.graphics.Rect? {
        val view = mpvView ?: return null
        val rect = android.graphics.Rect()
        val visible = view.asView().getGlobalVisibleRect(rect)
        return if (visible) rect else null
    }

    private fun gcd(a: Int, b: Int): Int = if (b == 0) a else gcd(b, a % b)

    // -----------------------------------------------------------------
    // Surface / 文件错误抑制（门面保留，涉及 suppressFileErrorFlag 和 mpvView）
    // -----------------------------------------------------------------
    override fun refreshSurface() {
        postOnUiThread {
            try {
                val vo = _voCache
                cancelPendingFileError()
                mpvView?.reattachSurfaceWithVo(vo)
                Log.i(TAG, "refreshSurface: reattached surface with vo=$vo")
            } catch (e: Exception) {
                Log.w(TAG, "refreshSurface failed: ${e.message}")
            }
        }
    }

    fun cancelPendingFileError() {
        playbackController.pendingEndFileError?.let { mpvView?.asView()?.removeCallbacks(it) }
        playbackController.pendingEndFileError = null
    }

    fun suppressFileError() {
        suppressFileErrorFlag = true
        cancelPendingFileError()
        Log.i(TAG, "suppressFileError: enabled")
    }

    fun clearSuppressFileError(delayMs: Long = 800) {
        mpvView?.asView()?.postDelayed({
            suppressFileErrorFlag = false
            Log.i(TAG, "clearSuppressFileError: disabled after ${delayMs}ms")
        }, delayMs)
    }

    /**
     * 首帧出画耗时打点：FILE_LOADED 之后轮询 estimated-frame-number，
     * 第一次 > 0 即认为新频道首帧已经显示，输出 T5 相对 T0 的耗时。
     * 只做打点，不参与任何判定——3s 未出帧的降级/重载决策已统一到
     * [PlaybackWatchdogLadder] 的 FIRST_FRAME 一级。
     *
     * 轮询在 probeHandler 上执行：getPropertyInt 是同步 JNI，4K 起播时会等
     * mpv 核心锁，放在主线程每 16ms 读一次会把 UI 输入事件拖到 5 秒以上（ANR）。
     */
    private fun scheduleFirstFramePerf() {
        firstFramePerfRunnable?.let { probeHandler.removeCallbacks(it) }
        if (mpvView == null) return
        val gen = playbackController.switchGeneration
        val deadline = android.os.SystemClock.elapsedRealtime() + 3_000L
        val runnable = object : Runnable {
            override fun run() {
                // 已经在重探新一路（代次变化）：这一次的打点作废
                if (playbackController.switchGeneration != gen) {
                    firstFramePerfRunnable = null
                    Log.i(TAG, "first-frame perf: superseded by newer switch (gen=$gen)")
                    return
                }
                val frames = try {
                    MPVLib.getPropertyInt("estimated-frame-number") ?: 0
                } catch (_: Throwable) {
                    0
                }
                if (frames > 0) {
                    firstFramePerfRunnable = null
                    SwitchPerf.markFirstFrame()
                    // 直写 Surface 已出帧：清掉 pending 标记，下次启动不再判该组合不可用
                    try { UserPrefs.getInstance().endEmbedSession() } catch (_: Throwable) {}
                    // 这一路能出画：记住 RTSP 传输方式，同一服务器的下一个频道直接用
                    try {
                        playbackController.noteTransportSuccess(
                            playbackController.lastLoadedUrl.ifEmpty { playbackController.loadingUrl }
                        )
                    } catch (_: Throwable) {}
                    val elapsed = if (loadStartedAtMs > 0) {
                        android.os.SystemClock.elapsedRealtime() - loadStartedAtMs
                    } else {
                        -1L
                    }
                    TraceLog.event(
                        "playback",
                        "首帧已出 vo=$_voCache ${mpvMediaTraceFields(includeSize = true)} " +
                            "起播到首帧=${elapsed}ms"
                    )
                    return
                }
                if (android.os.SystemClock.elapsedRealtime() < deadline) {
                    probeHandler.postDelayed(this, 16L)
                    return
                }
                // 3s 未出帧：打点结束，判定与动作见看门狗阶梯 FIRST_FRAME
                firstFramePerfRunnable = null
            }
        }
        firstFramePerfRunnable = runnable
        probeHandler.postDelayed(runnable, 16L)
    }

    // -----------------------------------------------------------------
    // 4K 会话复用 Surface：先尝试，确认失败/超时才重建
    // -----------------------------------------------------------------

    /**
     * 在同一 Surface 上起第 2 个及以后的 4K 会话时，先观察这一路能否正常配置，
     * 不再提前拆 SurfaceView。
     *
     * 判据（全部在 probeHandler 后台线程读，主线程只做决策）：
     * - [SurfaceReuse4kVerdict.NEEDS_REBUILD] `hwdec-fallback`：出了画面但
     *   `hwdec-current` 退成 no/空（请求的是 mediacodec），即 MediaCodec configure
     *   失败后 mpv 回退软件解码——Realtek 0x80001000 的“有画但 4K 软解”表现；
     * - [SurfaceReuse4kVerdict.NEEDS_REBUILD] `no-frame`：超过 [REUSE_4K_TIMEOUT_MS]
     *   仍 `estimated-frame-number==0`（流里有视频、未暂停、未缓冲、未 EOF）。
     *   超时阈值依据：本机 4K 起播到首帧实测 1656/2554/2578/3381/3787ms，
     *   6s 约为最坏值 1.6 倍，且与 Exo 内核既有 4K 首帧看门狗一致；
     * - 暂停/缓冲/EOF/换台/无视频轨 → [SurfaceReuse4kVerdict.INCONCLUSIVE]，
     *   不把与 Surface 无关的原因算成 configure 失败。
     */
    internal fun armSurfaceReuse4kProbe(
        url: String,
        onResult: (SurfaceReuse4kVerdict, String) -> Unit
    ) {
        cancelSurfaceReuse4kProbe("new probe")
        if (mpvView == null) {
            onResult(SurfaceReuse4kVerdict.INCONCLUSIVE, "mpvView 为空")
            return
        }
        val gen = playbackController.switchGeneration
        val token = surfaceReuseProbeGuard.begin(gen)
        val deadline = android.os.SystemClock.elapsedRealtime() + REUSE_4K_TIMEOUT_MS
        Log.i(TAG, "surface-reuse-4k: 开始在原 Surface 上尝试 4K 配置 url=$url 首帧上限=${REUSE_4K_TIMEOUT_MS}ms")
        TraceLog.event(
            "render",
            "尝试复用当前 Surface 起 4K（不重建）首帧上限=${REUSE_4K_TIMEOUT_MS}ms",
            url
        )
        val runnable = object : Runnable {
            override fun run() {
                if (!isSurfaceReuseProbeActive(token)) {
                    finishSurfaceReuse4kProbe(token, this, "cancelled")
                    return
                }
                if (playbackController.switchGeneration != gen) {
                    finishSurfaceReuse4kProbe(token, this, "superseded")
                    Log.i(TAG, "surface-reuse-4k: 判定作废，已有更新的一次切换 (gen=$gen)")
                    return
                }
                // 每次 MPVLib.getProperty* 之前都检查 token：取消后即使当前 JNI
                // 调用刚刚返回，也不会再发起下一次属性读取。
                if (!isSurfaceReuseProbeActive(token)) {
                    finishSurfaceReuse4kProbe(token, this, "cancelled-before-frames")
                    return
                }
                val framesStartedAt = android.os.SystemClock.elapsedRealtime()
                val frames = try {
                    MPVLib.getPropertyInt("estimated-frame-number") ?: 0
                } catch (_: Throwable) {
                    0
                }
                val framesReadCost = android.os.SystemClock.elapsedRealtime() - framesStartedAt
                if (!isSurfaceReuseProbeActive(token)) {
                    finishSurfaceReuse4kProbe(token, this, "cancelled-after-frames")
                    return
                }
                val hwdecStartedAt = android.os.SystemClock.elapsedRealtime()
                val hwdec = try {
                    MPVLib.getPropertyString("hwdec-current") ?: ""
                } catch (_: Throwable) {
                    ""
                }
                val hwdecReadCost = android.os.SystemClock.elapsedRealtime() - hwdecStartedAt
                // 4K 起播后每 250ms 的轮询如果读到 50ms 以上，会直接表现为「刚出画面卡一下」，
                // 这里把单次属性读取耗时记下来，用于确认卡顿是否由探针抢核心锁引起。
                if (framesReadCost >= 50 || hwdecReadCost >= 50) {
                    TraceLog.warn(
                        "render",
                        "surface-reuse-4k 属性读取慢 frames读=${framesReadCost}ms " +
                            "hwdec读=${hwdecReadCost}ms frames=$frames hwdec=${hwdec.ifEmpty { "?" }}",
                        url
                    )
                }
                if (!isSurfaceReuseProbeActive(token)) {
                    finishSurfaceReuse4kProbe(token, this, "cancelled-after-hwdec")
                    return
                }
                if (frames > 0) {
                    val wantHwdec = _hwdecCache.startsWith("mediacodec")
                    val fallback = wantHwdec && (hwdec.isEmpty() || hwdec == "no")
                    val mediaFields = mpvMediaTraceFields(includeSize = true) {
                        isSurfaceReuseProbeActive(token)
                    }
                    if (!isSurfaceReuseProbeActive(token)) {
                        finishSurfaceReuse4kProbe(token, this, "cancelled-after-media-fields")
                        return
                    }
                    finishSurfaceReuse4kProbe(token, this, "done")
                    if (fallback) {
                        val detail = "hwdec-fallback(hwdec-current=${hwdec.ifEmpty { "?" }}, 请求=$_hwdecCache)"
                        Log.w(TAG, "surface-reuse-4k: 判定失败 $detail frames=$frames")
                        TraceLog.warn("render", "复用 Surface 起 4K 失败：$detail $mediaFields", url)
                        postOnUiThread { onResult(SurfaceReuse4kVerdict.NEEDS_REBUILD, "hwdec-fallback") }
                    } else {
                        Log.i(TAG, "surface-reuse-4k: 复用成功 hwdec-current=${hwdec.ifEmpty { "?" }} frames=$frames")
                        TraceLog.event("render", "复用当前 Surface 起 4K 成功 $mediaFields", url)
                        postOnUiThread { onResult(SurfaceReuse4kVerdict.REUSED, "frames=$frames hwdec=$hwdec") }
                    }
                    return
                }
                if (android.os.SystemClock.elapsedRealtime() < deadline) {
                    if (!isSurfaceReuseProbeActive(token)) {
                        finishSurfaceReuse4kProbe(token, this, "cancelled-before-repost")
                        return
                    }
                    probeHandler.postDelayed(this, REUSE_4K_POLL_MS)
                    return
                }
                // 超时：先排除与 Surface 无关的原因，再判 configure 失败。
                // 这里每个 boolProp/hasVideoTrack 都是同步 JNI，调用前也必须验 token。
                if (!isSurfaceReuseProbeActive(token)) {
                    finishSurfaceReuse4kProbe(token, this, "cancelled-before-timeout-probe")
                    return
                }
                val paused = boolProp("pause") { isSurfaceReuseProbeActive(token) }
                if (!isSurfaceReuseProbeActive(token)) {
                    finishSurfaceReuse4kProbe(token, this, "cancelled-after-pause")
                    return
                }
                val buffering = boolProp("paused-for-cache") { isSurfaceReuseProbeActive(token) }
                if (!isSurfaceReuseProbeActive(token)) {
                    finishSurfaceReuse4kProbe(token, this, "cancelled-after-buffering")
                    return
                }
                val eof = boolProp("eof-reached") { isSurfaceReuseProbeActive(token) } || !_fileLoaded.value
                if (!isSurfaceReuseProbeActive(token)) {
                    finishSurfaceReuse4kProbe(token, this, "cancelled-after-eof")
                    return
                }
                val sameUrl = playbackController.lastLoadedUrl == url ||
                    playbackController.loadingUrl == url
                if (!isSurfaceReuseProbeActive(token)) {
                    finishSurfaceReuse4kProbe(token, this, "cancelled-before-video-track")
                    return
                }
                val hasVideo = hasVideoTrack { isSurfaceReuseProbeActive(token) }
                if (!isSurfaceReuseProbeActive(token)) {
                    finishSurfaceReuse4kProbe(token, this, "cancelled-after-video-track")
                    return
                }
                val sizeKnown = videoSizeKnown { isSurfaceReuseProbeActive(token) }
                if (!isSurfaceReuseProbeActive(token)) {
                    finishSurfaceReuse4kProbe(token, this, "cancelled-after-size")
                    return
                }
                val mediaFields = mpvMediaTraceFields(includeSize = true) {
                    isSurfaceReuseProbeActive(token)
                }
                if (!isSurfaceReuseProbeActive(token)) {
                    finishSurfaceReuse4kProbe(token, this, "cancelled-after-timeout-fields")
                    return
                }
                finishSurfaceReuse4kProbe(token, this, "timeout")
                if (paused || buffering || eof || !sameUrl || !hasVideo) {
                    val detail = "skip(paused=$paused buffering=$buffering eof=$eof " +
                        "sameUrl=$sameUrl hasVideo=$hasVideo)"
                    Log.i(TAG, "surface-reuse-4k: 超时但不确定，不重建 $detail")
                    TraceLog.warn("render", "复用 Surface 起 4K 未出画面，但不判 configure 失败：$detail $mediaFields", url)
                    postOnUiThread { onResult(SurfaceReuse4kVerdict.INCONCLUSIVE, detail) }
                    return
                }
                val detail = "no-frame(${REUSE_4K_TIMEOUT_MS}ms, sizeKnown=$sizeKnown " +
                    "hwdec-current=${hwdec.ifEmpty { "?" }}, 请求=$_hwdecCache)"
                Log.w(TAG, "surface-reuse-4k: 判定失败 $detail")
                TraceLog.warn("render", "复用 Surface 起 4K 失败：$detail $mediaFields", url)
                postOnUiThread { onResult(SurfaceReuse4kVerdict.NEEDS_REBUILD, "no-frame") }
            }
        }
        surfaceReuse4kRunnable = runnable
        probeHandler.postDelayed(runnable, REUSE_4K_POLL_MS)
    }

    private fun isSurfaceReuseProbeActive(token: SurfaceReuseProbeGuard.Token): Boolean =
        surfaceReuseProbeGuard.isActive(token) &&
            playbackController.switchGeneration == token.gen

    private fun finishSurfaceReuse4kProbe(
        token: SurfaceReuseProbeGuard.Token,
        runnable: Runnable,
        reason: String
    ) {
        surfaceReuseProbeGuard.finish(token)
        if (surfaceReuse4kRunnable === runnable) {
            surfaceReuse4kRunnable = null
        }
        if (reason != "done" && reason != "timeout" && !reason.startsWith("cancelled")) {
            Log.i(TAG, "surface-reuse-4k: 停止探测 gen=${token.gen} reason=$reason")
        }
    }

    override fun cancelSurfaceReuse4kProbe(reason: String) {
        val cancelled = surfaceReuseProbeGuard.cancel()
        surfaceReuse4kRunnable?.let { probeHandler.removeCallbacks(it) }
        surfaceReuse4kRunnable = null
        if (cancelled != null) {
            TraceLog.event(
                "render",
                "surface-reuse-4k: 取消旧探测 gen=${cancelled.gen} reason=$reason"
            )
        }
    }

    private fun boolProp(name: String, canRead: () -> Boolean = { true }): Boolean {
        if (!canRead()) return false
        return try {
            MPVLib.getPropertyBoolean(name) == true
        } catch (_: Throwable) {
            false
        }
    }

    /**
     * 播放链看门狗阶梯（③）：FILE_LOADED 后单个 runnable 每
     * [PlaybackWatchdogLadder.TICK_MS] 步进一次，按
     * 1.5s VO 健康 → 2s 只有音频轨 → 3s 首帧 → 4s VO 弱判定
     * → 6s 4K 复用（探针自带轮询，梯子只登记截止点）→ 8s 终态 的顺序评估。
     *
     * 收敛前这几处是各自 `postDelayed` 的独立定时器，会重复调用
     * `retryWithFullProbeBudget`（同一路最多三次），失败时还可能各自弹提示。
     * 现在每路只允许一次完整探测重载、一次默认路径回退、一次终态动作。
     */
    private fun startPlaybackWatchdogLadder() {
        cancelPlaybackWatchdog()
        if (mpvView == null) return
        ladderGen = playbackController.switchGeneration
        ladderStartedAtMs = android.os.SystemClock.elapsedRealtime()
        ladderLastStage = null
        ladderWeakArmed = false
        ladderReloadUsed = false
        ladderFallbackUsed = false
        ladderTerminalUsed = false
        ladderAttribution = null
        scheduleLadderTick()
    }

    private fun cancelPlaybackWatchdog() {
        ladderRunnable?.let { probeHandler.removeCallbacks(it) }
        ladderRunnable = null
    }

    // -----------------------------------------------------------------
    // 冻结检测（仅诊断，不做恢复动作）
    //
    // 现场问题：4K 频道出首帧约 1s 后画面定格，但 App 仍可点击。
    // 现有看门狗阶梯只覆盖「首帧之前」，首帧之后没有任何推进检测，
    // 也不清楚是解码停了还是只是画面没更新。这里每 2s 在独立线程采样
    // estimated-frame-number / time-pos，6s 不推进就记一条 [playback-stall]，
    // 附 vo-configured / hwdec-current / paused-for-cache，供下一份日志定性。
    // 只打日志、不切线路，避免在证据不足时造成误切。
    // -----------------------------------------------------------------
    private var stallWatchFuture: java.util.concurrent.ScheduledFuture<*>? = null
    private var stallWatchGen: Long = -1
    private var stallWatchLastLogAt: Long = 0L
    private var stallWatchStartedAt = 0L

    // 冻结判定快照：由 mpv-probe 线程采样写入（见 stallSample），看门狗只读这些字段，
    // 绝不在检测线程调 getProperty（核心死锁时那会把看门狗自己一起卡死）。
    //
    // 为什么不只靠事件推送：3744d77 现场日志里 `estimated-frame-number` 的变化事件
    // 在这台设备/这版 libmpv 上根本不产生——每次 4K 起播 7.7s 后就误报「帧事件停止」，
    // 而画面其实在走。所以改成「probe 线程定时读属性更新快照 + 看门狗只读快照」。
    @Volatile private var snapFrameAt = 0L          // 帧计数最后一次变化的时刻
    @Volatile private var snapFrameValue = -1L
    @Volatile private var snapTimePosAt = 0L        // time-pos 最后一次变化的时刻
    @Volatile private var snapTimePos = 0.0
    @Volatile private var snapCacheAt = 0L          // 队列末尾时间戳最后一次变化的时刻
    @Volatile private var snapCacheTime = 0.0
    @Volatile private var snapCacheDuration = 0.0
    @Volatile private var snapCacheIdle = false
    @Volatile private var snapSampledAt = 0L        // 最近一次采样完成的时刻
    @Volatile private var snapSampleCost = 0L       // 最近一次采样耗时（ms）

    /** 采样任务（跑在 mpv-probe 线程，每 2s 一次） */
    private var stallSampleRunnable: Runnable? = null

    private val stallWatchExecutor: java.util.concurrent.ScheduledThreadPoolExecutor =
        java.util.concurrent.ScheduledThreadPoolExecutor(1) { runnable ->
            Thread(runnable, "mpv-watch").apply { isDaemon = true }
        }

    private fun startStallWatch() {
        if (!BuildConfig.DIAG_ENABLED) return
        stopStallWatch()
        val now = android.os.SystemClock.elapsedRealtime()
        stallWatchGen = playbackController.switchGeneration
        stallWatchStartedAt = now
        snapFrameAt = now
        snapTimePosAt = now
        snapCacheAt = now
        snapSampledAt = now
        snapFrameValue = -1L
        stallWatchLastLogAt = 0L
        // 采样在 mpv-probe 线程：心跳属性不产生变化事件（见快照字段注释），
        // 只能主动读；检测线程（mpv-watch）仍然只读快照。
        val sampler = object : Runnable {
            override fun run() {
                try {
                    stallSample()
                } catch (_: Throwable) {
                }
                if (stallSampleRunnable === this) probeHandler.postDelayed(this, STALL_SAMPLE_INTERVAL_MS)
            }
        }
        stallSampleRunnable = sampler
        probeHandler.postDelayed(sampler, STALL_SAMPLE_INTERVAL_MS)
        stallWatchFuture = stallWatchExecutor.scheduleWithFixedDelay(
            { try { stallWatchTick() } catch (_: Throwable) { } },
            2000L,
            2000L,
            java.util.concurrent.TimeUnit.MILLISECONDS
        )
    }

    private fun stopStallWatch() {
        stallWatchFuture?.cancel(false)
        stallWatchFuture = null
        val sampler = stallSampleRunnable
        stallSampleRunnable = null
        if (sampler != null) probeHandler.removeCallbacks(sampler)
    }

    /**
     * 采样一次，只在 mpv-probe 线程执行。
     *
     * 读到的值写进内存快照，供 [stallWatchTick] 判定。核心死锁时这里会卡住，
     * 表现是 `采样=Xms前` 越来越大——这本身就是「核心锁被 native 长期持有」的证据，
     * 但卡住的是 probe 线程，不会拖累看门狗与主线程。
     */
    private fun stallSample() {
        if (mpvView == null || !_fileLoaded.value) return
        val t0 = android.os.SystemClock.elapsedRealtime()
        val frames = try { MPVLib.getPropertyInt("estimated-frame-number") } catch (_: Throwable) { null }
        val pos = try { MPVLib.getPropertyDouble("time-pos") } catch (_: Throwable) { null }
        val cacheTime = try { MPVLib.getPropertyDouble("demuxer-cache-time") } catch (_: Throwable) { null }
        val cacheDur = try { MPVLib.getPropertyDouble("demuxer-cache-duration") } catch (_: Throwable) { null }
        val cacheIdle = try { MPVLib.getPropertyBoolean("demuxer-cache-idle") } catch (_: Throwable) { null }
        val now = android.os.SystemClock.elapsedRealtime()
        snapSampleCost = now - t0
        snapSampledAt = now
        if (frames != null && frames.toLong() != snapFrameValue) {
            snapFrameValue = frames.toLong()
            snapFrameAt = now
        }
        if (pos != null && pos != snapTimePos) {
            snapTimePos = pos
            snapTimePosAt = now
        }
        if (cacheTime != null && cacheTime != snapCacheTime) {
            snapCacheTime = cacheTime
            snapCacheAt = now
        }
        if (cacheDur != null) snapCacheDuration = cacheDur
        if (cacheIdle != null) snapCacheIdle = cacheIdle
    }

    /**
     * 冻结判定：**只读内存快照，不读任何 mpv 属性**。
     *
     * 之前用 getBoolean("pause")/getInt("estimated-frame-number") 采样，
     * 而核心死锁时这些同步 JNI 自己也会被卡住，导致 32 秒定格一次都没落日志。
     * 现在三个信号全部来自 mpv 事件线程的 onProperty 推送：
     * - `estimated-frame-number`：画面是否还在出帧（帧计数变化）；
     * - `time-pos`：解复用/时钟是否还在推进；
     * - `demuxer-cache-time` / `demuxer-cache-duration` / `demuxer-cache-idle`：
     *   队列是否还有数据（`demuxer-cache-state` 是 NODE，JNI 事件回调不支持，
     *   这里订阅它的标量子属性，语义等价）。
     *
     * 判定口径：
     * - 队列空 + 缓存太少 → 源头没数据（断流/FCC 被抢/网络卡），**不是解码问题**；
     * - time-pos 还在推进 → 解复用与音频时钟正常，卡在视频解码或渲染；
     * - 两者都停 → 解码停（或整个管线停）。
     */
    private fun stallWatchTick() {
        if (mpvView == null || playbackController.switchGeneration != stallWatchGen || !_fileLoaded.value) {
            stopStallWatch()
            return
        }
        val now = android.os.SystemClock.elapsedRealtime()
        // 暂停状态来自 pause 属性观察（事件推送），不额外读 mpv
        if (_paused.value) {
            snapFrameAt = now
            snapTimePosAt = now
            return
        }
        val sinceFrame = now - snapFrameAt
        if (sinceFrame < STALL_FREEZE_MS) return
        if (stallWatchLastLogAt != 0L && now - stallWatchLastLogAt < STALL_LOG_INTERVAL_MS) return
        stallWatchLastLogAt = now
        val sinceTimePos = now - snapTimePosAt
        val sinceCache = now - snapCacheAt
        val verdict = when {
            snapCacheIdle || (sinceCache >= STALL_FREEZE_MS && snapCacheDuration < QUEUE_EMPTY_CACHE_SECONDS) ->
                "队列空（解复用拿不到数据）"
            sinceTimePos < STALL_SAMPLE_INTERVAL_MS * 3 / 2 -> "解码/渲染停（time-pos 仍在推进）"
            else -> "解码停（时钟也不走了）"
        }
        val busy = MpvIo.runningTaskInfo()
        TraceLog.warn(
            "playback",
            "[playback-stall] 画面停止 ${sinceFrame}ms 判定=$verdict " +
                "time-pos=${fmt1(snapTimePos)}(${sinceTimePos}ms 未变) " +
                "缓存=${fmt1(snapCacheDuration)}s cache-time=${fmt1(snapCacheTime)}(${sinceCache}ms 未变) " +
                "cache-idle=$snapCacheIdle " +
                "采样=${now - snapSampledAt}ms前(耗时${snapSampleCost}ms) " +
                "mpv-io=${busy?.let { "${it.first} 已执行 ${it.second}ms" } ?: "idle"} " +
                "自起播=${now - stallWatchStartedAt}ms gen=$stallWatchGen"
        )
    }

    private fun fmt1(v: Double): String = String.format(java.util.Locale.US, "%.1f", v)

    private fun scheduleLadderTick() {
        val runnable = Runnable { ladderTick() }
        ladderRunnable = runnable
        probeHandler.postDelayed(runnable, PlaybackWatchdogLadder.TICK_MS)
    }

    /** 一次阶梯评估：属性全在 probe 线程读，主线程只执行界面/播放动作。 */
    private fun ladderTick() {
        ladderRunnable = null
        if (mpvView == null) return
        if (playbackController.switchGeneration != ladderGen) {
            Log.i(TAG, "watchdog ladder: stale gen=$ladderGen -> ${playbackController.switchGeneration}, stop")
            return
        }
        val elapsed = android.os.SystemClock.elapsedRealtime() - ladderStartedAtMs
        val frames = try { MPVLib.getPropertyInt("estimated-frame-number") ?: 0 } catch (_: Throwable) { 0 }
        // 1.5s 之前只读帧计数；之后才按需读健康判定所需的属性，避免每 tick 一堆 JNI
        val detail = elapsed >= PlaybackWatchdogLadder.Stage.VO_HEALTH.atMs && frames <= 0
        val voConfigured = if (detail) {
            try { MPVLib.getPropertyBoolean("vo-configured") } catch (_: Throwable) { null }
        } else null
        val sizeKnown = detail && videoSizeKnown()
        val hasVideoTrack = detail && hasVideoTrack()
        val audioBitrate = if (detail) {
            try { MPVLib.getPropertyDouble("audio-bitrate") ?: 0.0 } catch (_: Throwable) { 0.0 }
        } else 0.0
        val pausedForCache = if (detail) {
            try { MPVLib.getPropertyBoolean("paused-for-cache") ?: false } catch (_: Throwable) { false }
        } else false
        val videoFormat = if (detail) {
            try { MPVLib.getPropertyString("video-format") ?: "" } catch (_: Throwable) { "" }
        } else ""
        val tracks = if (detail) trackTypeSummary() else ""
        val url = playbackController.lastLoadedUrl.ifEmpty { playbackController.loadingUrl }
        // 归因只在首帧没出来时算：把「3s 无帧 + 尺寸未知」拆成传输/解码/渲染/未知，
        // 只有 DECODE 才允许写硬解黑名单（见 FailureAttribution）。
        if (detail) {
            ladderAttribution = attributeFailure(
                sizeKnown = sizeKnown,
                hasVideoTrack = hasVideoTrack,
                audioBitrate = audioBitrate,
                pausedForCache = pausedForCache,
                voConfigured = voConfigured,
            )
        }
        val decision = PlaybackWatchdogLadder.decide(
            PlaybackWatchdogLadder.Progress(
                generation = ladderGen,
                currentGeneration = playbackController.switchGeneration,
                elapsedMs = elapsed,
                frames = frames,
                voConfigured = voConfigured,
                sizeKnown = sizeKnown,
                hasVideoTrack = hasVideoTrack,
                audioAlive = audioBitrate > 0,
                pausedForCache = pausedForCache,
                embedPath = _voCache == "mediacodec_embed",
                // 有帧就已经 HEALTHY 收工，这里只是时序兜底
                everDecodedFrame = false,
                attribution = ladderAttribution,
                transportRetryAvailable = playbackController.canFallbackTransport(url),
                lastDone = ladderLastStage,
                weakCheckArmed = ladderWeakArmed,
                // 4K 复用探针可能在 FILE_LOADED 之后才武装，这里按实时状态判断
                surfaceReusePending = surfaceReuse4kRunnable != null,
                reloadUsed = ladderReloadUsed,
                fallbackUsed = ladderFallbackUsed,
                terminalUsed = ladderTerminalUsed,
            )
        )
        applyLadderDecision(decision, elapsed, frames, sizeKnown, hasVideoTrack, audioBitrate, videoFormat, tracks)
    }

    /**
     * 执行一次阶梯结论。日志只在真正有动作时写，正常起播路径不会每 250ms 刷一行。
     */
    private fun applyLadderDecision(
        decision: PlaybackWatchdogLadder.Decision,
        elapsedMs: Long,
        frames: Int,
        sizeKnown: Boolean,
        hasVideoTrack: Boolean,
        audioBitrate: Double,
        videoFormat: String,
        tracks: String,
    ) {
        val url = playbackController.lastLoadedUrl.ifEmpty { playbackController.loadingUrl }
        when (decision.action) {
            PlaybackWatchdogLadder.Action.WAIT -> scheduleLadderTick()

            PlaybackWatchdogLadder.Action.HEALTHY,
            PlaybackWatchdogLadder.Action.DONE -> {
                Log.i(TAG, "watchdog ladder: ${decision.reason} at ${elapsedMs}ms")
            }

            PlaybackWatchdogLadder.Action.NONE,
            PlaybackWatchdogLadder.Action.DEFER_SURFACE_REUSE -> {
                if (decision.armWeakCheck) ladderWeakArmed = true
                decision.stage?.let { ladderLastStage = it }
                Log.i(TAG, "watchdog ladder: ${decision.stage} ${decision.reason} (frames=$frames)")
                // 每路最多 3~4 行，写进 app.log 便于没有 adb 时复核阶梯走向
                TraceLog.event(
                    "playback",
                    "看门狗阶梯 t=${elapsedMs}ms stage=${decision.stage} -> ${decision.action} " +
                        "(${decision.reason}) frames=$frames sizeKnown=$sizeKnown",
                    url,
                )
                scheduleLadderTick()
            }

            PlaybackWatchdogLadder.Action.RETRY_FULL_PROBE -> {
                ladderReloadUsed = true
                decision.stage?.let { ladderLastStage = it }
                logLadderAction(decision, elapsedMs, frames, sizeKnown, hasVideoTrack, audioBitrate, videoFormat, tracks)
                postOnUiThread {
                    if (playbackController.switchGeneration != ladderGen) return@postOnUiThread
                    if (playbackController.retryWithFullProbeBudget(url)) {
                        cancelPlaybackWatchdog()
                    } else {
                        // 预算已经用过：保级继续走下一级，不再重复重载
                        scheduleLadderTick()
                    }
                }
            }

            PlaybackWatchdogLadder.Action.FALLBACK_RENDER_PATH -> {
                ladderFallbackUsed = true
                decision.stage?.let { ladderLastStage = it }
                logLadderAction(decision, elapsedMs, frames, sizeKnown, hasVideoTrack, audioBitrate, videoFormat, tracks)
                postOnUiThread {
                    if (playbackController.switchGeneration != ladderGen) return@postOnUiThread
                    val fellBack = maybeFallbackFromDefaultPath(
                        "watchdog ${decision.stage}: ${decision.reason}"
                    )
                    if (fellBack) cancelPlaybackWatchdog() else scheduleLadderTick()
                }
            }

            PlaybackWatchdogLadder.Action.REBUILD_VO -> {
                ladderTerminalUsed = true
                logLadderAction(decision, elapsedMs, frames, sizeKnown, hasVideoTrack, audioBitrate, videoFormat, tracks)
                val path = try { MPVLib.getPropertyString("path") } catch (_: Throwable) { null }
                postOnUiThread {
                    if (playbackController.switchGeneration != ladderGen) return@postOnUiThread
                    suppressFileError()
                    mpvView?.reattachSurfaceWithVo(_voCache)
                    if (!path.isNullOrEmpty()) mpvView?.playFile(path)
                    clearSuppressFileError(1200)
                }
            }

            PlaybackWatchdogLadder.Action.RETRY_TRANSPORT -> {
                decision.stage?.let { ladderLastStage = it }
                logLadderAction(decision, elapsedMs, frames, sizeKnown, hasVideoTrack, audioBitrate, videoFormat, tracks)
                postOnUiThread {
                    if (playbackController.switchGeneration != ladderGen) return@postOnUiThread
                    // 同一个 URL、只换传输方式（TCP↔UDP）：不消耗换线预算，也不动 hwdec
                    if (playbackController.retryWithAlternateTransport(url)) {
                        cancelPlaybackWatchdog()
                    } else {
                        scheduleLadderTick()
                    }
                }
            }

            PlaybackWatchdogLadder.Action.DEGRADE_HWDEC -> {
                ladderTerminalUsed = true
                logLadderAction(decision, elapsedMs, frames, sizeKnown, hasVideoTrack, audioBitrate, videoFormat, tracks)
                val attribution = ladderAttribution
                    ?: Attribution(FailureKind.UNKNOWN, "no-attribution")
                val detail = "no frames in ${elapsedMs}ms (video size unknown, tracks=$tracks)"
                postOnUiThread {
                    if (playbackController.switchGeneration != ladderGen) return@postOnUiThread
                    triggerEmbedHwdecFailure(detail, attribution)
                }
            }

            PlaybackWatchdogLadder.Action.NOTIFY_USER -> {
                ladderTerminalUsed = true
                logLadderAction(decision, elapsedMs, frames, sizeKnown, hasVideoTrack, audioBitrate, videoFormat, tracks)
                postOnUiThread {
                    if (playbackController.switchGeneration != ladderGen) return@postOnUiThread
                    playbackController.showOsd(terminalOsdText(), 5000)
                }
            }
        }
    }

    /** 终态提示文案按归因区分「网络/传输」与「渲染/解码」，避免把网络问题说成画面问题 */
    private fun terminalOsdText(): String = when (ladderAttribution?.kind) {
        FailureKind.TRANSPORT -> "网络或传输方式取不到画面，可在设置里换一种传输方式"
        FailureKind.RENDER -> "画面输出无法建立，已尝试重新挂载渲染面"
        else -> "当前渲染方式无法出画，已尝试全部可用方式"
    }

    /** 阶梯动作的现场日志（与收敛前的日志字段保持一致，便于对照历史 app.log）。 */
    private fun logLadderAction(
        decision: PlaybackWatchdogLadder.Decision,
        elapsedMs: Long,
        frames: Int,
        sizeKnown: Boolean,
        hasVideoTrack: Boolean,
        audioBitrate: Double,
        videoFormat: String,
        tracks: String,
    ) {
        Log.w(
            TAG,
            "watchdog ladder: ${decision.stage} -> ${decision.action} (${decision.reason}) " +
                "t=${elapsedMs}ms vo=$_voCache frames=$frames size-known=$sizeKnown " +
                "has-video=$hasVideoTrack audio-bitrate=${audioBitrate.toInt()} tracks=$tracks"
        )
        TraceLog.warn(
            "playback",
            "看门狗阶梯 t=${elapsedMs}ms stage=${decision.stage} -> ${decision.action} " +
                "(${decision.reason}) vo=$_voCache format=${videoFormat.ifEmpty { "?" }} " +
                "sizeKnown=$sizeKnown hwdec-current=${_actualHwdec.value.ifEmpty { "?" }} " +
                "audioBitrate=${audioBitrate.toInt()} tracks=$tracks " +
                "归因=${ladderAttribution?.kind ?: "?"}(${ladderAttribution?.reason ?: "?"})",
            playbackController.lastLoadedUrl.ifEmpty { playbackController.loadingUrl }
        )
    }

    /**
     * ABI 默认渲染路径起播失败时自动回退，并写盘记住。
     *
     * 覆盖两类默认路径：
     * - 电视/盒子默认 mediacodec_embed + mediacodec（直写 Surface）
     * - 手机默认 gpu-next + mediacodec（MediaCodec 直通）
     * 回退目标：手机/平板回 gpu + auto-copy；arm32 TV 回 gpu + 软解
     * （该机型不允许 AImageReader/copy-back）。
     *
     * 只对「用户没有显式选过 vo」的 ABI 默认值生效：手选的 vo 永不被自动回退覆盖。
     * 每个进程只回退一次，避免在坏流上反复切 vo 抖动。
     *
     * @return true 表示本次已执行回退
     */
    private fun maybeFallbackFromDefaultPath(reason: String): Boolean {
        if (voFallbackDone) return false
        val prefs = try { UserPrefs.getInstance() } catch (_: Throwable) { return false }
        if (prefs.hasExplicitVo()) {
            Log.i(TAG, "vo auto-fallback skipped: user explicitly selected vo=${prefs.getVo()}")
            return false
        }
        // 只在当前实际跑的正是设备默认路径时回退（已回退过/手选过都不再动）
        if (_voCache == "gpu" || _voCache != prefs.getVo()) return false
        voFallbackDone = true
        prefs.setVoAutoFallback(true)
        _voAutoFallback.value = true
        _renderPathReason.value = "fallback"
        // 直写/直通专用的 hwdec=mediacodec 在 gpu 上不再适用，按设备安全值回退
        val fallbackHwdec = if (prefs.isTvEmbedRequired()) "no" else "auto-copy"
        try { prefs.setHwdec(fallbackHwdec) } catch (_: Throwable) {}
        _voCache = "gpu"
        _hwdecCache = fallbackHwdec
        _actualVo.value = "gpu"
        Log.w(TAG, "vo auto-fallback: ${reason}, vo=gpu, hwdec=$fallbackHwdec")
        TraceLog.warn("render", "默认渲染路径回退: ${reason} -> vo=gpu hwdec=$fallbackHwdec")
        suppressFileError()
        MpvIo.enqueue {
            try {
                MpvIo.setString("hwdec", fallbackHwdec)
            } catch (e: Throwable) {
                Log.w(TAG, "vo auto-fallback: set hwdec failed: ${e.message}")
            }
            postOnUiThread {
            try {
                // arm32 电视运行中切 vo 必崩：只落盘，下次启动以 gpu + 软解 起播
                if (isTvEmbedDevice()) {
                    try {
                        val p = UserPrefs.getInstance()
                        p.setVo("gpu"); p.setHwdec(fallbackHwdec); p.setVoAutoFallback(true)
                    } catch (_: Throwable) {
                    }
                    Log.i(TAG, "vo auto-fallback: arm32 TV 只落盘，重启播放器后生效")
                    onVoAutoFallback?.invoke("gpu")
                    return@postOnUiThread
                }
                val rebuilt = rebuildWithVo("gpu", fallbackHwdec)
                if (!rebuilt) {
                    mpvView?.reattachSurfaceWithVo("gpu")
                    // 用已记录的上一次加载 URL 重放，避免主线程再同步读 mpv 的 path
                    val path = playbackController.lastLoadedUrl
                    if (path.isNotEmpty()) mpvView?.playFile(path)
                }
                Log.i(TAG, "vo auto-fallback applied: vo=gpu, hwdec=$fallbackHwdec, rebuilt=$rebuilt")
            } catch (e: Throwable) {
                Log.e(TAG, "vo auto-fallback apply failed", e)
            }
            onVoAutoFallback?.invoke("gpu")
            }
        }
        clearSuppressFileError(1500)
        return true
    }

    /**
     * 首帧没出来时的失败归因。
     *
     * 所有事实都来自已有只读属性，不新增埋点：
     * - 传输：`demuxer-cache-duration/time` 不涨（解复用没数据）、`idle-active`、
     *   `paused-for-cache`；
     * - 解码：有轨道、有缓存数据但从未出帧，且 `hwdec-current` 掉回 no/空；
     * - 渲染：Surface 未 attach，或 `vo-configured=false` 但内容/音频已知。
     *
     * 只在 probe 线程、首帧之前调用，避免每 tick 多读 JNI。
     */
    private fun attributeFailure(
        sizeKnown: Boolean,
        hasVideoTrack: Boolean,
        audioBitrate: Double,
        pausedForCache: Boolean,
        voConfigured: Boolean?,
    ): Attribution {
        val cacheDuration = try {
            MPVLib.getPropertyDouble("demuxer-cache-duration") ?: 0.0
        } catch (_: Throwable) { 0.0 }
        val cacheTime = try {
            MPVLib.getPropertyDouble("demuxer-cache-time") ?: 0.0
        } catch (_: Throwable) { 0.0 }
        val hwdecCurrent = _actualHwdec.value.ifEmpty {
            try { MPVLib.getPropertyString("hwdec-current") ?: "" } catch (_: Throwable) { "" }
        }
        return FailureAttribution.attribute(
            FailureFacts(
                hasVideoTrack = hasVideoTrack,
                sizeKnown = sizeKnown,
                everDecodedFrame = false,
                audioAlive = audioBitrate > 0,
                voConfigured = voConfigured,
                surfaceAttached = mpvView?.isSurfaceValid == true,
                demuxOutflow = cacheDuration > 0.05 || cacheTime > 0.0,
                bufferingStuck = pausedForCache,
                idleActive = boolProp("idle-active"),
                hardwarePath = _voCache == "mediacodec_embed" || _hwdecCache != "no",
                hwdecRequested = _hwdecCache,
                hwdecCurrent = hwdecCurrent,
            )
        )
    }

    /** 容器里是否存在视频轨（区分纯音频电台与解码链没起来） */
    private fun hasVideoTrack(canRead: () -> Boolean = { true }): Boolean {
        if (!canRead()) return false
        return try {
            val count = MPVLib.getPropertyInt("track-list/count") ?: 0
            (0 until count).any { i ->
                if (!canRead()) return false
                MPVLib.getPropertyString("track-list/$i/type") == "video"
            }
        } catch (_: Throwable) {
            false
        }
    }

    /**
     * 视频尺寸是否已知。
     *
     * 用它判断“视频链是否真的建起来”：探测没拿到 SPS/PPS 时，mpv 仍会报告
     * video-format=h264/hevc，但 width/height 是 0、一帧都解不出来。
     * 注：这个 mpv 版本的 video-codec 属性实测恒为空，不能用作判据。
     */
    private fun videoSizeKnown(canRead: () -> Boolean = { true }): Boolean {
        if (!canRead()) return false
        return try {
            val w = MPVLib.getPropertyInt("width") ?: 0
            if (!canRead()) return false
            val h = MPVLib.getPropertyInt("height") ?: 0
            w > 0 && h > 0
        } catch (_: Throwable) {
            false
        }
    }

    /** 轨道摘要（仅日志/取证用） */
    private fun trackTypeSummary(): String = try {
        val count = MPVLib.getPropertyInt("track-list/count") ?: 0
        (0 until count).joinToString(",") { i ->
            "${MPVLib.getPropertyString("track-list/$i/type")}:${MPVLib.getPropertyString("track-list/$i/codec")}"
        }
    } catch (_: Throwable) {
        "?"
    }

    /**
     * 直写 Surface 硬解初始化失败的收口（**唯一**的「拉黑默认组合」入口）。
     *
     * 只有归因为 [FailureKind.DECODE] 才允许落盘：传输类（拿不到 RTP、HTTP 4xx/5xx、
     * 解复用没出流）与证据不足的情况一律直接返回，只写日志。历史上这里只有
     * 「3s 无帧 + 尺寸未知」一条判据，导致只能走 UDP 的 RTSP 源在默认 TCP 下失败时
     * 把 mediacodec_embed|mediacodec 永久拉黑，后面所有频道都用不上默认组合。
     *
     * 触发时机：首帧 3s 超时且视频尺寸始终未知，且归因确认是解码器没产出。
     */
    private fun triggerEmbedHwdecFailure(reason: String, attribution: Attribution) {
        if (attribution.kind != FailureKind.DECODE) {
            Log.w(
                TAG,
                "embed hwdec failure not blacklisted: attribution=${attribution.kind} " +
                    "(${attribution.reason}) $reason"
            )
            TraceLog.warn(
                "render",
                "未写硬解黑名单：归因=${attribution.kind}（${attribution.reason}），" +
                    "按传输/渲染/证据不足处理: $reason"
            )
            return
        }
        if (voFallbackDone) return
        voFallbackDone = true
        val prefs = try { UserPrefs.getInstance() } catch (_: Throwable) { return }
        Log.w(
            TAG,
            "embed hwdec failure: $reason (attribution=${attribution.reason}), " +
                "blacklist mediacodec_embed|mediacodec -> gpu + software"
        )
        TraceLog.warn(
            "render",
            "直写 Surface 硬解不可用（归因=${attribution.reason}），" +
                "拉黑 mediacodec_embed|mediacodec 并回退 gpu+软解: $reason"
        )
        try {
            // 一次原子落盘：黑名单组合 + gpu + 软解 + 自动回退标记；
            // 证据标记为 decode，与原生崩溃（native）、上次未出帧（pending）区分开
            prefs.markEmbedComboUnusable(PlayerSettingsStore.HWDEC_EVIDENCE_DECODE)
        } catch (e: Throwable) {
            Log.w(TAG, "embed hwdec failure: persist failed: ${e.message}")
        }
        _hwdecBlacklisted.value = true
        _voAutoFallback.value = true
        _renderPathReason.value = "fallback"
        _voCache = "gpu"
        _hwdecCache = "no"
        _actualVo.value = "gpu"
        suppressFileError()
        MpvIo.enqueue {
            try {
                MpvIo.setString("hwdec", "no")
            } catch (e: Throwable) {
                Log.w(TAG, "embed hwdec failure: set hwdec failed: ${e.message}")
            }
            postOnUiThread {
            try {
                // 不在运行中重建 MPVView：销毁旧 View 会在 MTK/arm32 上触发
                // vo_mediacodec_embed preinit 断言（WinID=0）直接 SIGABRT。
                // 改用“原地 detach → vo=null → attach → vo=gpu”并重放当前 URL。
                mpvView?.reattachSurfaceWithVo("gpu")
                // 用已记录的上一次加载 URL 重放，避免主线程再同步读 mpv 的 path
                val path = playbackController.lastLoadedUrl
                if (path.isNotEmpty()) mpvView?.playFile(path)
                Log.i(TAG, "embed hwdec failure: fallback applied, vo=gpu, hwdec=no, replay=$path")
            } catch (e: Throwable) {
                Log.e(TAG, "embed hwdec failure: apply failed", e)
            }
            onVoAutoFallback?.invoke("gpu")
            }
        }
        clearSuppressFileError(1500)
    }

    // -----------------------------------------------------------------
    // 自适应渲染路径：直写 Surface 无法渲染字幕/滤镜，需要时自动切 GPU
    // -----------------------------------------------------------------

    /**
     * 当前内容/设置需要 mpv 画面层（GPU）时，自动从 mediacodec_embed 切到 GPU 路径。
     * 由字幕/滤镜入口调用（用户显式操作，允许立即切换）。
     */
    fun ensureGpuPathForFeatures(reason: String) {
        val prefs = try { UserPrefs.getInstance() } catch (_: Throwable) { return }
        if (_voCache != "mediacodec_embed") {
            _renderPathReason.value = reason
            return
        }
        adaptiveGpuPath = true
        _renderPathReason.value = reason
        val hwdec = gpuPathHwdec(prefs)
        Log.i(TAG, "adaptive render path -> gpu, reason=$reason, hwdec=$hwdec")
        postOnUiThread { applyVoSwitch("gpu", hwdec) }
    }

    /** GPU 路径下安全可用的 hwdec（arm32 TV 不允许 copy-back，手机走 AImageReader 直通） */
    private fun gpuPathHwdec(prefs: UserPrefs): String = when {
        prefs.isTvEmbedRequired() -> "no"
        prefs.isHandheldDevice() -> "mediacodec"
        else -> "auto-copy"
    }

    /** arm32 电视/盒子：运行中切 vo 必崩，只能靠重启生效 */
    private fun isTvEmbedDevice(): Boolean =
        try { UserPrefs.getInstance().isTvEmbedRequired() } catch (_: Throwable) { false }

    /** 立即切换 vo/hwdec（调用方保证在 UI 线程） */
    private fun applyVoSwitch(vo: String, hwdec: String) {
        try {
            if (hwdec != _hwdecCache) {
                MpvIo.enqueue { MpvIo.setString("hwdec", hwdec) }
                _hwdecCache = hwdec
            }
            if (_voCache != vo || mpvView == null) {
                // arm32 电视运行中切 vo 必崩，这里直接放弃本次切换（自适应字幕/滤镜同理），
                // 由换台前的 adaptivePreSwitchPlan 或下次冷启动生效。
                if (vo != _voCache && isTvEmbedDevice()) {
                    Log.i(TAG, "applyVoSwitch: arm32 TV 运行中不切 vo（$vo），跳过")
                    return
                }
                mpvView?.asView()?.context?.let { NativeCrashLogger.setActiveDecode(it, vo, hwdec) }
                val rebuilt = rebuildWithVo(vo, hwdec)
                if (!rebuilt) mpvView?.reattachSurfaceWithVo(vo)
                _voCache = vo
                _actualVo.value = vo
                if (rebuilt) {
                    Log.i(TAG, "applyVoSwitch: rebuilt player with vo=$vo, hwdec=$hwdec")
                    return
                }
            }
            Log.i(TAG, "applyVoSwitch: vo=$vo, hwdec=$hwdec")
        } catch (e: Throwable) {
            Log.w(TAG, "applyVoSwitch failed: ${e.message}")
        }
    }

    /**
     * 运行中切换渲染路径：销毁当前 MPVView，按新 vo/hwdec 重建并恢复播放。
     *
     * 不能再用 reattachSurfaceWithVo：在 Sony/MTK 的 arm32 电视上，运行中把 vo 切到
     * mediacodec_embed，mpv 会在 video-reconfig 阶段静默退出（进程 exit(1)，无 Java
     * 异常、无 tombstone）。重建走的是启动时同一套初始化流程（vo 在 surfaceCreated
     * 里首次建立），绕开运行中重建 VO 模块这条失败路径。
     *
     * @return true=已完成重建（调用方不要再自己 reattach / 重载 URL）
     */
    private fun rebuildWithVo(newVo: String, newHwdec: String): Boolean {
        val old = mpvView ?: return false
        val oldView = old.asView()
        val parent = oldView.parent as? ViewGroup ?: return false
        val ctx: Context = oldView.context
        val index = parent.indexOfChild(oldView)
        return try {
            Log.i(TAG, "rebuildWithVo: vo=$newVo, hwdec=$newHwdec")
            // 旧 View 正在被替换：先摘掉回调，避免 removeView 触发的 surfaceDestroyed
            // 清掉新实例的错误抑制标记，也避免旧 View 继续影响新会话。
            old.onInstanceRecreated = null
            old.onSurfaceRebuilt = null
            old.onSurfaceAboutToDestroy = null
            old.onCoreUnavailable = null
            // 先移除旧 View（触发 surfaceDestroyed → detach），再销毁实例
            parent.removeView(oldView)
            old.destroy()
            val newView = MPVView(ctx)
            newView.initialize(
                ctx.getDir("mpv_config", Context.MODE_PRIVATE).absolutePath,
                ctx.cacheDir.absolutePath,
                newVo,
                newHwdec
            )
            attach(newView)
            parent.addView(
                newView.asView(),
                index,
                FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.MATCH_PARENT
                )
            )
            _voCache = newVo
            _hwdecCache = MPVView.sanitizeHwdec(newHwdec, newVo)
            _actualVo.value = newVo
            Log.i(TAG, "rebuildWithVo: done, vo=$newVo, hwdec=$newHwdec")
            true
        } catch (e: Throwable) {
            Log.e(TAG, "rebuildWithVo failed, fallback to reattach", e)
            false
        }
    }

    /** 起播前判定：有滤镜 → GPU；上一台因字幕/滤镜切过 GPU，本台无需求则切回直写 */
    private fun adaptivePreSwitchPlan(): Pair<String, String>? {
        val prefs = try { UserPrefs.getInstance() } catch (_: Throwable) { return null }
        if (prefs.hasExplicitVo()) return null
        val filterReason = gpuOnlyFilterReason()
        if (filterReason != null) {
            _renderPathReason.value = filterReason
            if (_voCache == "gpu" || _voCache == "gpu-next") return null
            adaptiveGpuPath = true
            return "gpu" to gpuPathHwdec(prefs)
        }
        if (adaptiveGpuPath) {
            adaptiveGpuPath = false
            _renderPathReason.value = null
            if (prefs.getVo() == "mediacodec_embed" && _voCache != "mediacodec_embed") {
                return "mediacodec_embed" to "mediacodec"
            }
        }
        return null
    }

    /** 当前是否启用了只能在 GPU 画面层生效的滤镜（去色带/反交错/超分等） */
    private fun gpuOnlyFilterReason(): String? = try {
        when {
            UserPrefs.getInstance().getDeinterlace() != "no" -> "filter"
            MPVLib.getPropertyString("deband") == "yes" -> "filter"
            !MPVLib.getPropertyString("glsl-shaders").isNullOrBlank() -> "filter"
            !MPVLib.getPropertyString("vf").isNullOrBlank() -> "filter"
            else -> null
        }
    } catch (_: Throwable) {
        null
    }

    /** 当前文件是否带可用字幕轨（直写 Surface 无法显示） */
    private fun hasSubtitleTrack(): Boolean = try {
        val count = MPVLib.getPropertyInt("track-list/count") ?: 0
        (0 until count).any { i ->
            MPVLib.getPropertyString("track-list/$i/type") == "sub" &&
                MPVLib.getPropertyString("track-list/$i/albumart") != "yes"
        }
    } catch (_: Throwable) {
        false
    }

    /**
     * 用户在设置页显式选择了硬解：解除崩溃黑名单并给一次干净的重试机会。
     * 若该机型真的会崩，NativeCrashLogger 会在下次启动重新写入黑名单。
     */
    fun confirmHardwareDecodeSelection(hwdec: String) {
        if (hwdec == "no") return
        hwdecRetryCount = 0
        MPVView.confirmHardwareDecodeByUser()
        MPVView.clearSessionHwdecOverride("user selected hwdec=$hwdec")
        try {
            if (UserPrefs.getInstance().isHwdecBlacklisted()) {
                UserPrefs.getInstance().setHwdecBlacklisted(false)
                Log.w(TAG, "user selected hwdec=$hwdec, crash blacklist cleared")
            }
            _hwdecBlacklisted.value = false
        } catch (e: Throwable) {
            Log.w(TAG, "confirmHardwareDecodeSelection failed: ${e.message}")
        }
    }

    fun forceRecreate() = postOnUiThread {
        // 核心已死锁：view-force-recreate 会在 mpv-io 上永久阻塞
        // （915a38c 现场阻塞 608,952ms 直到 force-stop），这里直接放弃
        if (isCoreDead()) {
            Log.w(TAG, "forceRecreate: 核心已废弃，跳过（避免 mpv-io 永久阻塞）")
            TraceLog.warn("playback", "[playback] 核心已废弃，跳过 force-recreate")
            return@postOnUiThread
        }
        mpvView?.forceRecreate()
    }

    /**
     * 设置页切换自动帧率开关后主动应用一次（不重新 loadfile）。
     *
     * 只读取当前 container-fps 并重新投票；开关关闭时由
     * AutoFrameRateController 还原窗口刷新率。
     */
    fun refreshAutoFrameRateNow() {
        postOnUiThread { mpvView?.refreshAutoFrameRate() }
    }

    // -----------------------------------------------------------------
    // 播放控制（委托 MpvPlaybackController）
    // -----------------------------------------------------------------
    /** 音频焦点助手：绑定到 attach 的 View 上下文后生效（见 ensureAudioFocus） */
    private var audioFocusHelper: com.iptv.scanner.editor.pro.player.AudioFocusHelper? = null

    /** 用户主动 stop 标记：抑制 stop 触发的 END_FILE 被误判为播放错误 */
    @Volatile
    private var userStopped = false

    /** 连续加载失败次数（用于硬解会话级降级） */
    @Volatile
    private var consecutiveLoadFailures = 0

    private fun ensureAudioFocus(): com.iptv.scanner.editor.pro.player.AudioFocusHelper? {
        if (audioFocusHelper == null) {
            val ctx = mpvView?.asView()?.context?.applicationContext ?: return null
            audioFocusHelper =
                com.iptv.scanner.editor.pro.player.AudioFocusHelper(ctx).also { h ->
                    h.onPause = { playbackController.setPause(true) }
                    h.onResume = { playbackController.setPause(false) }
                    h.isPaused = { paused.value }
                }
        }
        return audioFocusHelper
    }

    override fun playFile(url: String) {
        // 新一次加载：停掉上一路的黑帧采样，避免换台黑场被计入连续黑帧
        gpuBlackWatchdog.cancel()
        if (isCoreDead()) {
            Log.e(TAG, "playFile: mpv core is dead, refusing loadfile $url")
            TraceLog.error("playback", "起播失败：mpv 核心已终止，拒绝 loadfile", url)
            postOnUiThread { onFileError?.invoke() }
            return
        }
        userStopped = false
        // 上一次会话废弃时把画面隐藏了，重新起播要恢复可见
        postOnUiThread {
            try { mpvView?.asView()?.visibility = android.view.View.VISIBLE } catch (_: Throwable) {}
        }
        loadStartedAtMs = android.os.SystemClock.elapsedRealtime()
        TraceLog.event(
            "playback",
            "${if (_fileLoaded.value) "换台起播" else "起播"} player=mpv vo=${_voCache} hwdec=$_hwdecCache " +
                "gen=${playbackController.switchGeneration}",
            url
        )
        // 新一次加载立即把播放位置归零：mpv 在换文件后要过一小段时间才发出新的 time-pos，
        // 期间若沿用上一首的位置，歌词高亮会按旧时间轴错位。
        _timePos.value = 0.0
        // 从发起加载起就标记「播放中」：硬解崩溃可能发生在 FILE_LOADED 之前的解码器初始化阶段，
        // 等到 FILE_LOADED 再写会漏判成后台回收，导致黑名单兜底失效。
        reportPlaybackState(true)
        ensureAudioFocus()?.onUserResume()
        // 起播前判定自适应渲染路径（有滤镜/上一台因字幕切过 GPU）：在 loadfile 之前切换，避免起播闪断
        val plan = adaptivePreSwitchPlan()
        if (plan != null && mpvView != null) {
            val (targetVo, targetHwdec) = plan
            if (Looper.myLooper() == Looper.getMainLooper()) {
                applyVoSwitch(targetVo, targetHwdec)
                playbackController.playFile(url)
            } else {
                postOnUiThread {
                    applyVoSwitch(targetVo, targetHwdec)
                    playbackController.playFile(url)
                }
            }
        } else {
            playbackController.playFile(url)
        }
    }

    /**
     * 停止超时后的「会话废弃」标记。
     *
     * 死锁在 native 里，Java 侧无法解锁；为避免后续 loadfile 再排到死锁任务后
     * 造成无限等待，这里把核心整体判为不可用（与 isCoreDead 同义），
     * 由上层提示用户重开应用，而不是继续假装还能播。
     *
     * 退出应用再打开（Activity/View 重建）会经 [resetAbandonedSession] 复位：
     * 这个标记只代表「上一次停止没回来」，不能让用户必须杀掉进程。
     */
    @Volatile
    private var sessionAbandoned: Boolean = false

    /** mpv 核心是否已终止（进程内不可恢复） */
    override fun isCoreDead(): Boolean = sessionAbandoned || mpvView?.isCoreDead == true

    /**
     * 复位「会话废弃」标记：Activity 重建 / 新建 native 实例时调用。
     *
     * 原来的实现没有任何复位路径，判死一次就只能杀进程；而现场真正的原因是
     * 停止超时误判，核心其实一直活着。现在给新会话一次重新尝试的机会：
     * 只清「停止超时判死」这一层，[MpvInstanceState.nativeCoreDead]（核心真的
     * terminate 过）仍然由 MPVView 自己把关，不会在死句柄上重新 init。
     */
    fun resetAbandonedSession(reason: String) {
        val sessionWas = sessionAbandoned
        val coreWas = MPVView.coreAbandoned
        sessionAbandoned = false
        MPVView.coreAbandoned = false
        if (sessionWas || coreWas) {
            TraceLog.eventBlocking(
                "playback",
                "[playback] 播放会话自愈：复位废弃标记 session=$sessionWas core=$coreWas reason=$reason"
            )
            Log.i(TAG, "resetAbandonedSession: session=$sessionWas core=$coreWas reason=$reason")
        }
    }

    /** 向界面暴露「播放器核心不可用」（转成播放错误，由上层提示/降级） */
    override fun notifyPlaybackUnavailable() {
        postOnUiThread { onFileError?.invoke() }
    }

    /**
     * 停止超时：执行器已重置、核心已判死。
     * 立刻把门面状态收敛到「已停止」，让 UI 不再等待，并走既有的播放错误通道提示。
     */
    override fun onPlaybackSessionAbandoned() {
        if (sessionAbandoned) return
        sessionAbandoned = true
        // 核心锁已被 native 侧永久持有：主线程上任何要抢这个锁的调用
        // （detachSurface / command）都会变成 ANR，这里统一置位让它们跳过。
        MPVView.coreAbandoned = true
        _fileLoaded.value = false
        // 停掉所有还在跑的播放侧定时器：阶梯看门狗到期会 reload/换源，
        // 核心已死时只会继续制造「起播失败」（915a38c 现场轮台 10 分钟）
        cancelPlaybackWatchdog()
        stopStallWatch()
        TraceLog.errorBlocking(
            "playback",
            "[stop-timeout] 播放会话已废弃：核心标记不可用，后续起播将直接报错" +
                "（native 锁无法从 Java 释放，需完全退出应用后重新打开；新 View 会复位废弃标记）"
        )
        // 立即清掉残留画面并通知上层收敛状态：不能等下一次换台失败（现场要 12s）
        postOnUiThread {
            try { mpvView?.asView()?.visibility = android.view.View.INVISIBLE } catch (_: Throwable) {}
            onPlaybackAbandoned?.invoke()
        }
    }

    /** 会话废弃回调（核心死锁、执行器已重置）：上层需立刻停止换台/重连并提示用户 */
    var onPlaybackAbandoned: (() -> Unit)? = null

    /** 透传滤镜回读校验结果，由 AppViewModel 决定提示/切换入口 */
    override fun notifyFilterApplyChecked(check: FilterApplyCheck) {
        onFilterApplyCheck?.invoke(check)
    }

    override fun currentSwitchGeneration(): Long = playbackController.switchGeneration

    /**
     * 硬解失败后的会话级降级。
     *
     * 只靠 houdini/arm32 设备判定不足以覆盖历史出问题的车机（判定不成立时仍走
     * MediaCodec teardown 崩溃路径）。这里在连续加载/播放失败后把 hwdec 降级为软解，
     * 并同步到 MPVView 的会话覆盖值，后续换台不再使用硬解。
     */
    private fun degradeHwdecOnLoadFailure() {
        // 读 hwdec-current / 写 hwdec 都是同步 JNI，全部放到 mpv-io，避免主线程等核心锁
        MpvIo.enqueue {
            try {
                // 用 hwdec-current（实际生效值）判断：hwdec 是“期望值”，
                // 在已被降级/被黑名单接管时仍是 auto-copy，会导致降级逻辑重复执行。
                val current = try { MpvIo.getString("hwdec-current") } catch (_: Throwable) { null }
                    ?: MpvIo.getString("hwdec") ?: ""
                if (current.isEmpty() || current == "no") return@enqueue
                consecutiveLoadFailures++
                Log.w(TAG, "playback failure #$consecutiveLoadFailures (hwdec-current=$current)")
                if (consecutiveLoadFailures < 2) return@enqueue
                consecutiveLoadFailures = 0
                MPVView.forceSoftwareDecodeForSession("repeated playback failures with hwdec-current=$current")
                MpvIo.setString("hwdec", "no")
                _hwdecCache = "no"
            } catch (e: Throwable) {
                Log.w(TAG, "degrade hwdec runtime apply failed: ${e.message}")
            }
        }
    }

    fun markNeedPreStop() = playbackController.markNeedPreStop()
    fun getPath(): String = playbackController.getPath()

    /**
     * 异步读当前帧号（estimated-frame-number）。
     *
     * 旋转兜底要判断「是否还在出帧」，但这个属性只能在 mpv-io 上读；
     * 主线程同步读会在核心被坏流卡住时直接 ANR，所以走投递 + 回调。
     */
    fun probeFrameNumber(onResult: (Int) -> Unit) {
        MpvIo.submit("probe-frame-number", null, null) {
            val frames = try {
                MPVLib.getPropertyInt("estimated-frame-number") ?: -1
            } catch (_: Throwable) {
                -1
            }
            onResult(frames)
        }
    }
    override fun stop() {
        // 细粒度计时锚点：stopPlay() → 这里 → playbackController.stop() 之间
        // 现场出现过 9.5s 空档（自然定格点停止），分段打点定位到底卡在哪一段
        TraceLog.eventBlocking("playback", "[stop-entry] MpvController.stop 进入")
        // 用户主动停止：随后的 END_FILE 不应被当作播放错误
        userStopped = true
        gpuBlackWatchdog.cancel()
        firstFramePerfRunnable?.let { probeHandler.removeCallbacks(it) }
        firstFramePerfRunnable = null
        cancelPlaybackWatchdog()
        stopStallWatch()
        SwitchPerf.markAbort("user-stop")
        audioFocusHelper?.abandon()
        // 停止后标记空闲：按 Home/退出播放页再被系统回收，不再误判成硬解崩溃
        reportPlaybackState(false)
        playbackController.stop()
    }

    /**
     * 上报「播放中 / 已停止」：崩溃标记与探针降级共用这一个入口。
     *
     * 过去只有扫描闸门在播放 URL 变化时写探针的播放态，播放器自己起播/停止不写，
     * 两边一旦不同步，探针就会在全速档（4 路）继续和播放抢 FCC 配额。
     */
    private fun reportPlaybackState(active: Boolean) {
        com.iptv.scanner.editor.pro.player.probe.ProbeRuntime.setPlaybackSessionActive(active)
        mpvView?.asView()?.context?.applicationContext?.let {
            NativeCrashLogger.setPlaybackActive(it, active)
        }
    }
    override fun togglePause() {
        // 记录用户意图：暂停后焦点恢复不得覆盖；恢复播放时重新申请音频焦点
        if (paused.value) ensureAudioFocus()?.onUserResume() else ensureAudioFocus()?.onUserPause()
        playbackController.togglePause()
    }

    override fun setPause(p: Boolean) {
        if (p) ensureAudioFocus()?.onUserPause() else ensureAudioFocus()?.onUserResume()
        playbackController.setPause(p)
    }
    override fun seekTo(seconds: Double) = playbackController.seekTo(seconds)
    override fun seekRelative(seconds: Double) = playbackController.seekRelative(seconds)
    override fun seekAbsolute(seconds: Double) = playbackController.seekAbsolute(seconds)
    override fun setVolume(v: Int) = playbackController.setVolume(v)
    override fun adjustVolume(delta: Int) = playbackController.adjustVolume(delta)
    override fun toggleMute() = playbackController.toggleMute()
    override fun setMute(m: Boolean) = playbackController.setMute(m)
    override fun setSpeed(s: Double) = playbackController.setSpeed(s)
    override fun cycleAudio() = playbackController.cycleAudio()
    override fun cycleSub() = playbackController.cycleSub()
    override fun setAudioTrack(id: Int) = playbackController.setAudioTrack(id)
    override fun setSubTrack(id: Int) = playbackController.setSubTrack(id)
    override fun addSubtitleFile(path: String): Boolean {
        // 字幕只能由 mpv 画面层渲染：直写 Surface 时先切回 GPU 路径
        ensureGpuPathForFeatures("subtitle")
        return playbackController.addSubtitleFile(path)
    }
    override fun setChapter(idx: Int): Boolean = playbackController.setChapter(idx)
    override fun chapterNext(): Boolean = playbackController.chapterNext()
    override fun chapterPrev(): Boolean = playbackController.chapterPrev()
    override fun setAbLoopA(): Boolean = playbackController.setAbLoopA()
    override fun setAbLoopB(): Boolean = playbackController.setAbLoopB()
    override fun clearAbLoop() = playbackController.clearAbLoop()
    override fun setLoopFile(mode: String): Boolean = playbackController.setLoopFile(mode)
    override fun setLoopPlaylist(mode: String): Boolean = playbackController.setLoopPlaylist(mode)
    override fun frameStep(): Boolean = playbackController.frameStep()
    override fun frameBackStep(): Boolean = playbackController.frameBackStep()
    override fun showOsd(text: String, durationMs: Int) = playbackController.showOsd(text, durationMs)

    // -----------------------------------------------------------------
    // 视频均衡（委托 MpvVideoEqController）
    // -----------------------------------------------------------------
    fun setDeinterlace(value: String) {
        if (value != "no") ensureGpuPathForFeatures("filter")
        videoEqController.setDeinterlace(value)
    }
    override fun setBrightness(v: Int): Boolean = videoEqController.setBrightness(v)
    override fun setContrast(v: Int): Boolean = videoEqController.setContrast(v)
    override fun setSaturation(v: Int): Boolean = videoEqController.setSaturation(v)
    override fun setHue(v: Int): Boolean = videoEqController.setHue(v)
    override fun setGamma(v: Int): Boolean = videoEqController.setGamma(v)
    override fun setVideoRotate(degree: Int): Boolean = videoEqController.setVideoRotate(degree)
    override fun setVideoFlip(mode: String): Boolean = videoEqController.setVideoFlip(mode)
    override fun setVideoCrop(x: Int, y: Int, w: Int, h: Int): Boolean = videoEqController.setVideoCrop(x, y, w, h)
    override fun clearVideoCrop() = videoEqController.clearVideoCrop()
    override fun setVideoStereoMode(mode: String): Boolean = videoEqController.setVideoStereoMode(mode)
    override fun getVideoStereoMode(): String? = videoEqController.getVideoStereoMode()

    // -----------------------------------------------------------------
    // 音频均衡（委托 MpvAudioEqController）
    // -----------------------------------------------------------------
    override fun setAudioDelay(delaySec: Double): Boolean = audioEqController.setAudioDelay(delaySec)
    override fun adjustAudioDelay(delta: Double): Boolean = audioEqController.adjustAudioDelay(delta)
    override fun setAudioEq(gains: List<Float>): Boolean = audioEqController.setAudioEq(gains)
    override fun resetAudioEq(): Boolean = audioEqController.resetAudioEq()
    override fun setAudioPitch(pitch: Double): Boolean = audioEqController.setAudioPitch(pitch)
    override fun getAudioChannelInfo(): Map<String, Any> = audioEqController.getAudioChannelInfo()
    override fun startChannelMonitor(): Boolean = audioEqController.startChannelMonitor()
    override fun stopChannelMonitor() = audioEqController.stopChannelMonitor()
    override fun getChannelLevels(): Map<Int, Float> = audioEqController.getChannelLevels()

    // -----------------------------------------------------------------
    // 字幕（委托 MpvSubtitleController）
    // -----------------------------------------------------------------
    override fun setSubVisibility(v: Boolean) = subtitleController.setSubVisibility(v)
    override fun toggleSubVisibility() = subtitleController.toggleSubVisibility()
    override fun setSubDelay(delaySec: Double) = subtitleController.setSubDelay(delaySec)
    override fun adjustSubDelay(delta: Double) = subtitleController.adjustSubDelay(delta)
    override fun setSubScale(scale: Double) = subtitleController.setSubScale(scale)
    override fun setSubPos(pos: Int) = subtitleController.setSubPos(pos)
    fun applySubStyle(style: Map<String, String>) = subtitleController.applySubStyle(style)

    // -----------------------------------------------------------------
    // 截图（委托 MpvScreenshotController）
    // -----------------------------------------------------------------
    override fun screenshotToFile(path: String, mode: String): Boolean = screenshotController.screenshotToFile(path, mode)

    /** 小尺寸缩略图（grabThumbnail + 编码落盘），调用方需在 IO 线程执行。 */
    fun saveThumbnail(
        path: String,
        maxDimension: Int,
        debugLabel: String = "",
        switchGen: Long = -1L,
        currentSwitchGen: () -> Long = { -1L },
    ): ThumbnailResult = screenshotController.saveThumbnail(
        path, maxDimension, debugLabel, switchGen, currentSwitchGen
    )

    /** 当前换台代次：每次 playFile/换台自增，用于判断 VO 是否还在重建。 */
    val switchGeneration: Long get() = playbackController.switchGeneration

    /**
     * 抓帧前的就绪判定：VO 已接管 Surface 且已出过帧。
     *
     * 同步读 mpv 属性，必须在子线程调用；用于避开 4K→4K 换台时
     * 「SurfaceView 重建 + VO 重新初始化」的黑屏窗口。
     */
    fun isVoReadyForCapture(): Boolean {
        val configured = try {
            MPVLib.getPropertyBoolean("vo-configured")
        } catch (_: Throwable) {
            null
        }
        if (configured != true) return false
        val frames = try {
            MPVLib.getPropertyInt("estimated-frame-number") ?: 0
        } catch (_: Throwable) {
            0
        }
        return frames > 0
    }

    // -----------------------------------------------------------------
    // 滤镜（委托 MpvFilterController）
    // -----------------------------------------------------------------
    override fun clearAllVideoFilters() = filterController.clearAllVideoFilters()
    override fun set360View(yaw: Double, pitch: Double, roll: Double, projection: String): Boolean {
        ensureGpuPathForFeatures("filter")
        return filterController.set360View(yaw, pitch, roll, projection)
    }
    override fun clear360Filter() = filterController.clear360Filter()
    override fun setMotionCompensation(strength: String, targetFps: Int): Boolean {
        // 不做自动切换：滤镜能否挂上由子控制器回读 vf/hwdec-current 后上报，
        // 界面再交给用户确认是否切换到 copy-back / GPU
        return filterController.setMotionCompensation(strength, targetFps)
    }
    override fun clearMotionCompensation() = filterController.clearMotionCompensation()
    override fun setSuperResolution(scaleAlgo: String, detailEnhance: Int): Boolean {
        // 同上：细节增强不再自动切 vo
        return filterController.setSuperResolution(scaleAlgo, detailEnhance)
    }
    override fun clearSuperResolution() = filterController.clearSuperResolution()
    override fun setUserShader(preset: String): Boolean {
        ensureGpuPathForFeatures("filter")
        return filterController.setUserShader(preset)
    }
    override fun clearUserShader() = filterController.clearUserShader()

    // -----------------------------------------------------------------
    // 通用 API
    //
    // 规则：主线程不碰 MPVLib。写操作/命令一律投递到 mpv-io 串行执行器；
    // 读操作只能从后台线程发起（主线程调用会被 MpvIo 守卫记 [mpv-main-violation]）。
    // -----------------------------------------------------------------
    override fun setPropertyString(name: String, value: String) =
        MpvIo.enqueue { MpvIo.setString(name, value) }

    override fun setPropertyInt(name: String, value: Int) =
        MpvIo.enqueue { MpvIo.setInt(name, value) }

    override fun setPropertyDouble(name: String, value: Double) =
        MpvIo.enqueue { MpvIo.setDouble(name, value) }

    override fun setPropertyBoolean(name: String, value: Boolean) =
        MpvIo.enqueue { MpvIo.setBoolean(name, value) }

    override fun getPropertyString(name: String): String? =
        if (mpvView != null) { try { MpvIo.getString(name) } catch (e: Throwable) { null } } else null

    override fun getPropertyInt(name: String): Int? =
        if (mpvView != null) { try { MpvIo.getInt(name) } catch (e: Throwable) { null } } else null

    override fun getPropertyDouble(name: String): Double? =
        if (mpvView != null) { try { MpvIo.getDouble(name) } catch (e: Throwable) { null } } else null

    override fun getPropertyBoolean(name: String): Boolean? =
        if (mpvView != null) { try { MpvIo.getBoolean(name) } catch (e: Throwable) { null } } else null

    override fun command(args: Array<String>) = MpvIo.enqueue { MpvIo.command(args) }

    /** 渲染路径缓存值（不读 mpv，主线程安全） */
    override fun currentVo(): String = _voCache

    // -----------------------------------------------------------------
    // 媒体信息
    // -----------------------------------------------------------------
    override fun getMediaInfo(): Map<String, String?> {
        if (mpvView == null) return emptyMap()
        val startedNs = System.nanoTime()
        val timings = ArrayList<Pair<String, Long>>(32)
        fun timedGet(key: String, prop: String): String? {
            val s = System.nanoTime()
            val v = safeGet(prop)
            timings.add(key to (System.nanoTime() - s) / 1000)
            return v
        }
        fun timedGetDouble(key: String, prop: String): String? {
            val s = System.nanoTime()
            val v = safeGetDouble(prop)
            timings.add(key to (System.nanoTime() - s) / 1000)
            return v
        }
        val result = try {
            mapOf(
                "videoCodec" to timedGet("videoCodec", "video-format"),
                "audioCodec" to timedGet("audioCodec", "audio-codec-name"),
                "videoRes" to "${_videoWidth.value}x${_videoHeight.value}",
                "fps" to timedGet("fps", "container-fps"),
                "displayFps" to timedGetDouble("displayFps", "display-fps"),
                "bitrate" to timedGet("bitrate", "video-bitrate"),
                "audioBitrate" to timedGet("audioBitrate", "audio-bitrate"),
                "cacheDuration" to timedGet("cacheDuration", "demuxer-cache-duration"),
                "avdiff" to timedGet("avdiff", "total-avsync-change"),
                "containerFormat" to timedGet("containerFormat", "file-format"),
                "hwdec" to timedGet("hwdec", "hwdec-current"),
                "vo" to timedGet("vo", "vo"),
                "videoPrimaries" to timedGet("videoPrimaries", "video-params/primaries"),
                "videoGamma" to timedGet("videoGamma", "video-params/gamma"),
                "videoColormatrix" to timedGet("videoColormatrix", "video-params/colormatrix"),
                "videoSigPeak" to timedGetDouble("videoSigPeak", "video-params/sig-peak"),
                "videoColorRange" to timedGet("videoColorRange", "video-params/color-range"),
                // 颜色管线诊断：当前色调映射算法 / 输出范围 / 是否发生色调映射，
                // 用户反馈「过曝/发灰」时对号用（信息面板可只读该字段，无需改播放侧）
                "videoToneMapping" to timedGet("videoToneMapping", "tone-mapping"),
                "videoOutputLevels" to timedGet("videoOutputLevels", "video-output-levels"),
                "videoHdrComputePeak" to timedGet("videoHdrComputePeak", "hdr-compute-peak"),
                // 扩展信息：音频细节、像素格式、实际渲染性能、流元数据
                "audioSampleRate" to timedGet("audioSampleRate", "audio-params/samplerate"),
                "audioChannels" to timedGet("audioChannels", "audio-params/channel-layout"),
                "pixelFormat" to timedGet("pixelFormat", "video-params/pixelformat"),
                "colorspace" to timedGet("colorspace", "video-params/colorspace"),
                "renderFps" to timedGetDouble("renderFps", "estimated-vf-fps"),
                "droppedFrames" to timedGet("droppedFrames", "decoder-frame-drop-count"),
                "cacheSpeed" to timedGetDouble("cacheSpeed", "cache-speed"),
                "mediaTitle" to timedGet("mediaTitle", "media-title"),
                "serviceName" to timedGet("serviceName", "metadata/by-key/service_name"),
                "serviceProvider" to timedGet("serviceProvider", "metadata/by-key/service_provider"),
                "trackCount" to timedGet("trackCount", "track-list/count")
            )
        } catch (e: Throwable) {
            Log.w(TAG, "getMediaInfo failed: ${e.message}")
            emptyMap()
        }
        // 逐属性耗时仅在调试时输出：adb shell setprop log.tag.MpvController VERBOSE
        // 用于确认「切台徽章读取是否占用 UI 线程并推迟首帧」。
        if (Log.isLoggable(TAG, Log.VERBOSE)) {
            val totalUs = (System.nanoTime() - startedNs) / 1000
            val detail = timings.joinToString(", ") { "${it.first}=${it.second}us" }
            Log.v(TAG, "getMediaInfo ${result.size} props total=${totalUs}us thread=${Thread.currentThread().name} [$detail]")
        }
        return result
    }

    // 注意：不要在这里“记住失败过的属性”。切台刚 FILE_LOADED 时 video-format /
    // audio-codec-name / hwdec-current 可能还不可用，一次读取失败不代表该属性永远取不到；
    // 一旦缓存成黑名单，本次播放期间徽章与信息面板会一直显示为空。
    private fun safeGet(name: String): String? =
        try { MPVLib.getPropertyString(name) } catch (_: Throwable) { null }

    private fun safeGetDouble(name: String): String? =
        try {
            val v = MPVLib.getPropertyDouble(name)
            if (v != null && v > 0) String.format("%.1f", v) else null
        } catch (_: Throwable) { null }

    // -----------------------------------------------------------------
    // HDR 重建协调
    // -----------------------------------------------------------------
    override fun savePlaybackState(): Pair<String, Double>? {
        return try {
            val url = MPVLib.getPropertyString("path") ?: return null
            if (url.isEmpty()) return null
            val time = MPVLib.getPropertyDouble("time-pos") ?: 0.0
            url to time
        } catch (e: Throwable) {
            Log.w(TAG, "savePlaybackState failed (MPVLib not initialized?): ${e.message}")
            null
        }
    }

    override fun restorePlaybackState(url: String, timePosSec: Double) {
        postOnUiThread {
            val v = mpvView
            if (v != null) {
                if (timePosSec > 0) {
                    v.pendingResumePos = timePosSec
                }
                v.playFile(url)
            } else {
                MPVLib.command(arrayOf("loadfile", url))
                if (timePosSec > 0) {
                    MPVLib.command(arrayOf("seek", timePosSec.toString(), "absolute", "exact"))
                }
                MPVLib.setPropertyBoolean("pause", false)
            }
        }
    }

    // -----------------------------------------------------------------
    // EventObserver 实现
    // -----------------------------------------------------------------
    override fun eventProperty(property: String) {
        // 换文件时 mpv 会把 time-pos 置为不可用：此时旧值已经失效，必须归零，
        // 否则新歌词会按上一首的位置去索引。
        if (property == "time-pos") _timePos.value = 0.0
    }

    override fun eventProperty(property: String, value: Long) {
        when (property) {
            // 帧计数推进 = 画面还在出帧；只更新时间戳，检测线程不再读属性
            "estimated-frame-number" -> snapFrameAt = android.os.SystemClock.elapsedRealtime()
            "volume" -> _volume.value = value.toInt()
            "chapter" -> _currentChapter.value = value.toInt()
            "chapter-count" -> _chapterCount.value = value.toInt()
            "width" -> _videoWidth.value = value.toInt()
            "height" -> _videoHeight.value = value.toInt()
        }
    }

    override fun eventProperty(property: String, value: Boolean) {
        when (property) {
            "pause" -> _paused.value = value
            "mute" -> _muted.value = value
            "eof-reached" -> _eofReached.value = value
            // 队列空：解复用没有数据可读（源头断流/FCC 被抢），不是解码问题
            "demuxer-cache-idle" -> snapCacheIdle = value
            "sub-visibility" -> { }
        }
    }

    override fun eventProperty(property: String, value: Double) {
        when (property) {
            "time-pos" -> {
                _timePos.value = value
                // 时钟推进 = 解复用与音频管线还活着，用于区分「解码停」与「队列卡」
                snapTimePos = value
                snapTimePosAt = android.os.SystemClock.elapsedRealtime()
            }
            "duration" -> _duration.value = value
            "speed" -> _speed.value = value
            // 队列末尾时间戳/缓冲时长：只在推送时更新快照
            "demuxer-cache-time" -> {
                snapCacheTime = value
                snapCacheAt = android.os.SystemClock.elapsedRealtime()
            }
            "demuxer-cache-duration" -> snapCacheDuration = value
            // 自动帧率：片源帧率一到就按开关投票（Surface API 30+ / 窗口 display mode）
            "container-fps" -> applyAutoFrameRate(value)
        }
    }

    /** 按当前内容帧率应用自动帧率；fps<=0 时回读 mpv 属性兜底 */
    private fun applyAutoFrameRate(fps: Double) {
        val effective = if (fps > 0) fps else {
            try { MPVLib.getPropertyDouble("container-fps") ?: 0.0 } catch (_: Throwable) { 0.0 }
        }
        if (effective <= 0) return
        postOnUiThread { mpvView?.refreshAutoFrameRate() }
    }

    override fun eventProperty(property: String, value: String) {
        when (property) {
            "media-title" -> _mediaTitle.value = value
            "track-list" -> _trackListJson.value = value
            "path" -> { _eofReached.value = false }
            "hwdec-current" -> _actualHwdec.value = value
        }
    }

    override fun event(eventId: Int) {
        when (eventId) {
            MPVLib.MpvEvent.MPV_EVENT_FILE_LOADED -> {
                _fileLoaded.value = true
                _fileLoadSeq.value = _fileLoadSeq.value + 1
                // 首帧之后的冻结检测（仅诊断日志）
                startStallWatch()
                consecutiveLoadFailures = 0
                userStopped = false
                val loadedUrl = try { MPVLib.getPropertyString("path") ?: "" } catch (_: Throwable) { "" }
                playbackController.onFileLoaded(loadedUrl)
                // 自动帧率：文件加载完成后按最终帧率再投一次票（观测事件可能早于 Surface 就绪）
                postOnUiThread { mpvView?.refreshAutoFrameRate() }
                SwitchPerf.markFileLoaded()
                scheduleFirstFramePerf()
                _eofReached.value = false

                try {
                    val w = MPVLib.getPropertyInt("width") ?: 0
                    val h = MPVLib.getPropertyInt("height") ?: 0
                    // 预算固定 16MiB/4MiB：直播场景足够，低内存设备不易 OOM；
                    // 不再按 4K 抬到 128MiB（大缓存对直播无收益，只会放大坏流破坏面）
                    MPVLib.setPropertyString("demuxer-max-bytes", MpvProtocolConstants.DEMUXER_MAX_BYTES_DEFAULT)
                    MPVLib.setPropertyString("demuxer-max-back-bytes", MpvProtocolConstants.DEMUXER_MAX_BACK_BYTES)
                    Log.i(TAG, "buffer: ${MpvProtocolConstants.DEMUXER_MAX_BYTES_DEFAULT}/${MpvProtocolConstants.DEMUXER_MAX_BACK_BYTES} (video=${w}x$h)")
                } catch (e: Throwable) {
                    Log.w(TAG, "buffer adjust failed: ${e.message}")
                }

                // 记录实际生效的 hwdec（设置页展示，避免用户不知道自己在软解）
                try {
                    _actualHwdec.value = MPVLib.getPropertyString("hwdec-current") ?: ""
                    Log.i(TAG, "hwdec-current=${_actualHwdec.value}")
                } catch (e: Throwable) {
                    TraceLog.warn("playback", "读取 hwdec-current 失败: ${e.message}")
                }

                // 实际生效的 vo（默认 mediacodec_embed 起播失败会自动回退 gpu，设置页以此为准）
                try {
                    val voNow = MPVLib.getPropertyString("vo") ?: ""
                    if (voNow.isNotEmpty()) _actualVo.value = voNow
                    Log.i(TAG, "vo-current=$voNow")
                } catch (e: Throwable) {
                    TraceLog.warn("playback", "读取 vo 失败: ${e.message}")
                }

                // 文件就绪：把解码/渲染的实际生效值一次性写进现场日志
                try {
                    val w = MPVLib.getPropertyInt("width") ?: 0
                    val h = MPVLib.getPropertyInt("height") ?: 0
                    val videoFormat = MPVLib.getPropertyString("video-format") ?: ""
                    val elapsed = if (loadStartedAtMs > 0) {
                        android.os.SystemClock.elapsedRealtime() - loadStartedAtMs
                    } else {
                        -1L
                    }
                    TraceLog.event(
                        "playback",
                        "文件就绪 video=${w}x$h format=${videoFormat.ifEmpty { "?" }} " +
                            "hwdec-current=${_actualHwdec.value.ifEmpty { "?" }} " +
                            "vo=${_actualVo.value.ifEmpty { "?" }} 起播耗时=${elapsed}ms " +
                            "tracks=${trackTypeSummary()}",
                        loadedUrl
                    )
                } catch (e: Throwable) {
                    TraceLog.warn("playback", "文件就绪信息采集失败: ${e.message}", loadedUrl)
                }

                // 自适应：当前内容带字幕轨时，直写 Surface 无法显示字幕 → 起播阶段切回 GPU 路径
                try {
                    val prefs = UserPrefs.getInstance()
                    if (_voCache == "mediacodec_embed" && !prefs.hasExplicitVo() && hasSubtitleTrack()) {
                        adaptiveGpuPath = true
                        _renderPathReason.value = "subtitle"
                        val hwdec = gpuPathHwdec(prefs)
                        Log.i(TAG, "adaptive render path -> gpu (subtitle track), hwdec=$hwdec")
                        postOnUiThread { applyVoSwitch("gpu", hwdec) }
                    }
                } catch (e: Throwable) {
                    Log.w(TAG, "adaptive render path check failed: ${e.message}")
                }

                // 看门狗阶梯：1.5s VO 健康 / 2s 只有音频轨 / 3s 首帧 / 4s VO 弱判定 / 8s 终态
                // 统一由一条 runnable 驱动，不再各自 postDelayed
                startPlaybackWatchdogLadder()
                // vo=gpu 黑帧兜底：只看屏幕侧像素，不依赖 mpv 日志/属性
                gpuBlackWatchdog.start()

                mpvView?.let { v ->
                    val pos = v.pendingResumePos
                    if (pos > 0) {
                        v.pendingResumePos = -1.0
                        postOnUiThread {
                            try {
                                MPVLib.command(arrayOf("seek", pos.toString(), "absolute"))
                            } catch (e: Throwable) {
                                Log.w(TAG, "resume seek after surface rebuild failed: ${e.message}")
                            }
                        }
                    }
                }
            }
            MPVLib.MpvEvent.MPV_EVENT_START_FILE -> {
                _fileLoaded.value = false
                _eofReached.value = false
                userStopped = false
                // 新文件开始加载即视为播放中（解码器初始化阶段的硬解崩溃要能被黑名单捕获）
                reportPlaybackState(true)
                playbackController.onStartFile()
                SwitchPerf.markStartFile()
                cancelPendingFileError()
                Log.i(TAG, "MPV_EVENT_START_FILE: loadingUrl=${playbackController.loadingUrl}")
            }
            MPVLib.MpvEvent.MPV_EVENT_END_FILE -> {
                val wasLoaded = _fileLoaded.value
                _fileLoaded.value = false
                _videoWidth.value = 0
                _videoHeight.value = 0
                // END_FILE 归属判定：不再依赖全局 path。
                // loadfile replace 时 path 很可能已经指向新 URL，用它判断归属会失真。
                // 现在用「上一次真正 FILE_LOADED 的 URL」+「换台代次」记账。
                val switching = playbackController.switchingChannel
                val hadPendingLoad = playbackController.pendingLoadUrl.isNotEmpty()
                val endedUrl = playbackController.lastLoadedUrl.ifEmpty { playbackController.loadingUrl }
                val wasPlaying = wasLoaded || playbackController.lastLoadedUrl.isNotEmpty()
                val gen = playbackController.switchGeneration

                // END_FILE 是解码/流异常的唯一切入点：过去只有 Log.i（logcat），
                // 用户导出的 app.log 里完全看不到，这里统一落一条再看分支处理。
                com.iptv.scanner.editor.pro.diagnostics.FccSessionTrace.close(
                    com.iptv.scanner.editor.pro.diagnostics.FccSessionTrace.SOURCE_PLAYER,
                    endedUrl
                )
                TraceLog.event(
                    "playback",
                    "END_FILE wasLoaded=$wasLoaded switching=$switching eof=${_eofReached.value} " +
                        "gen=$gen hwdec-current=${_actualHwdec.value.ifEmpty { "?" }} url=$endedUrl",
                    endedUrl
                )

                cancelPendingFileError()
                cancelPlaybackWatchdog()

                if (suppressFileErrorFlag) {
                    Log.i(TAG, "MPV_EVENT_END_FILE: suppressed (surface rebuilding), wasLoaded=$wasLoaded")
                    playbackController.clearSwitchingState()
                } else if (userStopped) {
                    Log.i(TAG, "MPV_EVENT_END_FILE: suppressed (user stopped playback)")
                    userStopped = false
                    playbackController.clearSwitchingState()
                    playbackController.clearPendingLoadUrl()
                } else if (switching) {
                    // 换台在途：END_FILE 可能属于被替换的旧流，也可能属于目标流。
                    // 需求：换台进行中一律不弹「频道断流 尝试重连」；
                    // 目标流失败由 MpvController 的超时换源逻辑负责，不在这里误报。
                    Log.i(TAG, "MPV_EVENT_END_FILE: suppressed (channel switching in progress, " +
                        "gen=$gen, lastLoaded=${playbackController.lastLoadedUrl}, pending=${playbackController.pendingLoadUrl})")
                    playbackController.clearSwitchingState()
                } else if (!wasPlaying) {
                    Log.w(TAG, "MPV_EVENT_END_FILE: file '$endedUrl' failed to load, notifying error")
                    TraceLog.warn("playback", "播放失败：文件未能加载（END_FILE 早于 FILE_LOADED）", endedUrl)
                    // 换台失败：必须清理切换标志，否则后续错误回调全部被当成「换台中」跳过
                    playbackController.clearSwitchingState()
                    playbackController.clearPendingLoadUrl()
                    // 传输自适配：RTSP 的 TCP/UDP 可能要换一种才通，先换传输方式重载一次
                    if (playbackController.retryWithAlternateTransport(endedUrl)) {
                        Log.w(TAG, "transport fallback: reload '$endedUrl' with alternate rtsp transport")
                    } else if (playbackController.retryWithFullProbeBudget(endedUrl)) {
                        // 探测预算回退：1MB/0.5s 探测失败时用 5MB/5s 重载一次，成功则不再报错
                        Log.w(TAG, "probe budget fallback: reload '$endedUrl' with full 5M/5s")
                    } else {
                        // 一点数据都没到（尺寸未知）说明是传输/源问题，不降级会话解码方式
                        val attribution = FailureAttribution.attribute(
                            FailureFacts(
                                sizeKnown = false,
                                audioAlive = false,
                                demuxOutflow = false,
                                idleActive = boolProp("idle-active"),
                                hardwarePath = _hwdecCache != "no",
                                hwdecRequested = _hwdecCache,
                                hwdecCurrent = _actualHwdec.value,
                            )
                        )
                        TraceLog.warn(
                            "playback",
                            "文件未加载归因=${attribution.kind}（${attribution.reason}）",
                            endedUrl
                        )
                        if (attribution.kind == FailureKind.DECODE) degradeHwdecOnLoadFailure()
                        postOnUiThread { onFileError?.invoke() }
                    }
                } else if (wasPlaying && !_eofReached.value) {
                    Log.i(TAG, "MPV_EVENT_END_FILE: stream '$endedUrl' ended mid-stream (wasLoaded=$wasLoaded), delayed error check 300ms (gen=$gen)")
                    val runnable = Runnable {
                        // 300ms 检查绑定换台代次：期间已经开始新一次换台就作废，避免误报
                        if (playbackController.switchGeneration != gen) {
                            Log.i(TAG, "MPV_EVENT_END_FILE: 300ms check skipped, generation changed " +
                                "($gen -> ${playbackController.switchGeneration})")
                            return@Runnable
                        }
                        if (!_fileLoaded.value) {
                            Log.w(TAG, "MPV_EVENT_END_FILE: stream ended mid-stream, no FILE_LOADED followed, notifying error (gen=$gen)")
                            TraceLog.warn(
                                "playback",
                                "播放中断：流已结束且 300ms 内无 FILE_LOADED（gen=$gen，" +
                                    "hwdec-current=${_actualHwdec.value.ifEmpty { "?" }}）",
                                endedUrl
                            )
                            playbackController.clearSwitchingState()
                            playbackController.clearPendingLoadUrl()
                            degradeHwdecOnLoadFailure()
                            postOnUiThread { onFileError?.invoke() }
                        }
                    }
                    playbackController.pendingEndFileError = runnable
                    mpvView?.asView()?.postDelayed(runnable, 300)
                } else {
                    Log.i(TAG, "MPV_EVENT_END_FILE: stream '$endedUrl' ended normally (wasLoaded=$wasLoaded, eof=${_eofReached.value})")
                    // 直播流「正常 EOF」= 数据中断（断网/丢包/源端停止），不是播完。
                    // 过去这条分支只写 logcat，用户侧零观测：画面静止、无 stall、无提示、
                    // 不重连（915a38c 现场断流 33s/70s/3min 全部静默）。
                    if (wasPlaying && endedUrl.isNotEmpty()) {
                        val now = android.os.SystemClock.elapsedRealtime()
                        TraceLog.warn(
                            "playback",
                            "[playback-stall] 判定=数据中断（eof） 画面停止=${now - snapFrameAt}ms " +
                                "time-pos=${fmt1(snapTimePos)}(${now - snapTimePosAt}ms 未变) " +
                                "缓存=${fmt1(snapCacheDuration)}s cache-idle=$snapCacheIdle " +
                                "采样=${now - snapSampledAt}ms前 gen=$gen",
                            endedUrl
                        )
                        playbackController.clearSwitchingState()
                        playbackController.clearPendingLoadUrl()
                        // 交给上层的既有错误通道：提示 + 重连/换源（VOD/回看在那里自行判定）
                        postOnUiThread { onFileError?.invoke() }
                    }
                }
                playbackController.onEndFile()
                // 文件已结束且没有在途换台：若随后按 Home 被系统回收，不应算作硬解崩溃。
                // 换台时保留「播放中」，由新文件的 START_FILE/FILE_LOADED 继续维持。
                // Surface 重建期间（suppressFileErrorFlag）也不能清：这次 END_FILE 只是
                // VO 拆掉重来，播放马上继续，清成「空闲」会让随后真正的硬解崩溃漏判。
                if (!switching && !hadPendingLoad && !suppressFileErrorFlag) {
                    reportPlaybackState(false)
                    SwitchPerf.markAbort("end-file")
                }
            }
            MPVLib.MpvEvent.MPV_EVENT_SHUTDOWN -> {
                Log.w(TAG, "MPV_EVENT_SHUTDOWN: mpv core has shut down, marking instance as dead")
                // 核心终止后所有播放请求都无法执行：若当时正在播放/加载，必须把错误暴露给界面，
                // 否则后续 playFile 会永久静默 return，用户只看到黑屏无任何提示
                val wasActive = _fileLoaded.value || playbackController.loadingUrl.isNotEmpty()
                _fileLoaded.value = false
                _eofReached.value = true
                cancelPlaybackWatchdog()
                playbackController.clearSwitchingState()
                playbackController.clearPendingLoadUrl()
                mpvView?.markInstanceDead()
                if (wasActive) {
                    playbackController.clearSwitchingState()
                    postOnUiThread { onFileError?.invoke() }
                }
            }
        }
    }

    companion object {
        private const val TAG = "MpvController"

        /** 首帧之后画面/时钟连续不推进多久算冻结（诊断日志） */
        private const val STALL_FREEZE_MS = 6_000L

        /** 冻结日志重复间隔 */
        private const val STALL_LOG_INTERVAL_MS = 6_000L

        /** 队列缓冲低于该秒数且长时间不更新，判定为「队列空」而不是解码停 */
        private const val QUEUE_EMPTY_CACHE_SECONDS = 0.5

        /** 冻结判定采样间隔（跑在 mpv-probe 线程，主动读属性更新快照） */
        private const val STALL_SAMPLE_INTERVAL_MS = 2_000L

        // 1.5s VO 健康 / 2s 只有音频轨 / 3s 首帧 / 4s VO 弱判定 / 6s 4K 复用 / 8s 终态
        // 的阈值与顺序见 PlaybackWatchdogLadder，这里不再各自维护延时常量。

        /**
         * 复用 Surface 起 4K 的首帧上限。
         *
         * 依据：本机 4K 起播到首帧实测 1656 / 2524 / 2554 / 2578 / 3381 / 3577 / 3787ms
         * （含 VO 重建后再起播），取 6s ≈ 最坏值 1.6 倍；同时与 Exo 内核既有的
         * 4K 首帧看门狗（FIRST_FRAME_TIMEOUT_MS=6s）保持一致。
         * 误判代价上限 = 现状（现状是每次 4K→4K 无条件重建一次 Surface）。
         */
        private const val REUSE_4K_TIMEOUT_MS = 6_000L

        /** 探测轮询间隔：与首帧打点同量级，够密以尽早判定成功 */
        private const val REUSE_4K_POLL_MS = 250L

        /** 进程内允许的“会话级软解降级”恢复重试次数 */
        private const val MAX_HWDEC_RETRIES_PER_SESSION = 3

        @Volatile
        private var INSTANCE: MpvController? = null

        fun getInstance(): MpvController =
            INSTANCE ?: synchronized(this) {
                INSTANCE ?: MpvController().also { INSTANCE = it }
            }

        val CHANNEL_LAYOUT_MAP get() = MpvAudioEqController.CHANNEL_LAYOUT_MAP
        val CHANNEL_DISPLAY get() = MpvAudioEqController.CHANNEL_DISPLAY
    }
}
