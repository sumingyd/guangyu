package com.iptv.scanner.editor.pro.mpv

import android.content.Context
import android.graphics.PixelFormat
import android.util.AttributeSet
import android.util.Log
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import `is`.xyz.mpv.MPVLib
import com.iptv.scanner.editor.pro.NativeCrashLogger
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.diagnostics.TraceLog

/**
 * 基于 SurfaceView 的 MPV 视频渲染视图。
 *
 * 生命周期策略（keep-alive）：
 * - MPVLib.create() 只在进程首次使用 MPV 时调用一次
 * - MPVLib.destroy() **永远不调用**（进程退出时 OS 自动回收）
 * - 切换播放器时：destroy() 只做 stop + playlist-clear + detachSurface
 * - 切回 MPV 时：initialize() 复用实例，surfaceCreated() 重新 attachSurface + 设置 vo
 *
 * 根因：MPVLib.destroy() 在部分设备（如华为 Kirin arm64）上会 SIGSEGV，
 * 即使已先调用 stop() + detachSurface()。mpv 内部线程的清理时机不可控，
 * destroy() 可能在线程仍持有锁/资源时释放底层结构，导致 use-after-free。
 * keep-alive 策略从根本上避免 destroy() 调用，以内存换稳定性。
 *
 * 状态重置（防止多次复用后状态累积残留）：
 * - destroy() 中：stop + playlist-clear + vo=null + force-window=no + detachSurface
 * - surfaceCreated() 中：attachSurface + force-window=yes + vo=voInUse
 * - playlist-clear 清除 mpv 内部播放列表，防止旧 path 残留导致双重 loadfile
 * - vo=null → vo=voInUse 的切换强制 vo 模块重新初始化，防止渲染状态累积
 */
class MPVView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null
) : SurfaceView(context, attrs), SurfaceHolder.Callback, MPVViewLike {

    /** mpv 实例状态（共享单例，所有 MPVView/MPVTextureView 引用同一份） */
    val instanceState = sharedState

    /** 公共逻辑委托 */
    private val delegate = BaseMPVViewDelegate(instanceState)

    // 保存初始化参数，用于 mpv 核心 shutdown 后重新创建实例
    private var savedConfigDir: String? = null
    private var savedCacheDir: String? = null
    private var savedHwdec: String = DEFAULT_HWDEC

    /**
     * Surface 是否当前已 attach 到 mpv。
     * 防止 double detachSurface 导致 native 崩溃：
     * surfaceDestroyed 和 destroy() 都会调用 detachSurface()，
     * 用此标志确保只 detach 一次。
     */
    @Volatile
    private var surfaceAttached = false

    /**
     * VO 延迟创建标志：surfaceCreated 时若拿不到有效尺寸，
     * 不建立 VO，等 surfaceChanged 提供真实尺寸后再创建，
     * 避免“先在 0x0 窗口上建 VO、再改尺寸”导致只有声音没画面。
     */
    @Volatile
    private var pendingVoUntilSize = false

    /**
     * 布局 nudge：新建的 SurfaceView 要等窗口真正 layout 一次才会拿到 surface。
     * 冷启动与深链换台时父容器可能已经"稳定"，不再触发 layout，surfaceCreated 就一直不来
     * （表现为只有声音没画面）。这里按 100ms 间隔最多推 30 次 requestLayout + invalidate，
     * surface 一到位就停。
     */
    private val nudgeHandler = android.os.Handler(android.os.Looper.getMainLooper())
    private var nudgeTries = 0
    private val nudgeRunnable = object : Runnable {
        override fun run() {
            if (surfaceAttached || isSurfaceValid) {
                Log.i(TAG, "surfaceNudge: surface 已就绪，停止（tries=$nudgeTries）")
                return
            }
            if (nudgeTries >= SURFACE_NUDGE_MAX) {
                Log.w(TAG, "surfaceNudge: ${SURFACE_NUDGE_MAX} 次后仍无 surface，等待系统回调")
                return
            }
            nudgeTries++
            requestLayout()
            invalidate()
            nudgeHandler.postDelayed(this, SURFACE_NUDGE_INTERVAL_MS)
        }
    }

    private fun startSurfaceNudge(reason: String) {
        nudgeHandler.removeCallbacks(nudgeRunnable)
        nudgeTries = 0
        Log.i(TAG, "surfaceNudge: start ($reason)")
        nudgeHandler.post(nudgeRunnable)
    }

    private fun stopSurfaceNudge() {
        nudgeHandler.removeCallbacks(nudgeRunnable)
    }

    /**
     * mpv 核心重建回调。当 ensureInstanceAlive() 重新创建 mpv 实例后调用，
     * 让外部（MpvController）能重新注册 observeProperty 和同步状态。
     */
    override var onInstanceRecreated: (() -> Unit)? = null

/** 核心已不可用回调（shutdown 后无法重建，需上层降级到备用内核） */
override var onCoreUnavailable: (() -> Unit)? = null

/** Surface 重建回调（surfaceCreated 后触发） */
override var onSurfaceRebuilt: (() -> Unit)? = null

/** Surface 即将销毁回调（surfaceDestroyed 前触发） */
override var onSurfaceAboutToDestroy: (() -> Unit)? = null

    override fun asView(): View = this

    /**
     * 自动帧率：读 mpv 的 container-fps，按直播/点播开关决定是否跟随内容帧率。
     *
     * Surface 路径（API 30+）与窗口 display mode 路径（老设备）都在
     * [com.iptv.scanner.editor.pro.player.AutoFrameRateController] 里，
     * 这里只提供当前的 Surface、上下文与帧号探针。
     */
    override fun refreshAutoFrameRate() {
        val fps = try {
            MPVLib.getPropertyDouble("container-fps") ?: 0.0
        } catch (_: Throwable) {
            0.0
        }
        com.iptv.scanner.editor.pro.player.AutoFrameRateController.apply(
            surface = holder.surface,
            context = context,
            fpsHz = fps,
            frameProbe = {
                try { MPVLib.getPropertyInt("estimated-frame-number") ?: 0 } catch (_: Throwable) { 0 }
            },
        )
    }

    override fun initialize(
        configDir: String,
        cacheDir: String,
        vo: String,
        hwdec: String
    ) {
        // 核心已 terminate：nativeHandleCreated 仍为 true，但句柄指向已终止的核心。
        // 此时调用 setOptionString/init 会在死句柄上执行并 native 崩溃（SIGABRT/SIGSEGV），
        // 因此禁止再初始化，改为向上层报告核心不可用，由上层降级到备用内核。
        if (instanceState.nativeCoreDead) {
            Log.e(TAG, "initialize: mpv core already terminated in this process, " +
                "refusing to init on dead handle (avoid native crash)")
            TraceLog.error("render", "mpv 核心已终止，拒绝在死句柄上重新初始化（降级到备用内核）")
            instanceState.nativeInstanceCreated = false
            instanceState.nativeInstanceAlive = false
            onCoreUnavailable?.invoke()
            return
        }
        voInUse = vo
        savedConfigDir = configDir
        savedCacheDir = cacheDir
        // 直写 Surface 起播兜底：初始化前打 pending 标记，首帧出来后清除；
        // 下次启动若标记还在，说明该组合在这台设备上起播即崩，由启动流程拉黑并回退。
        if (vo == "mediacodec_embed") {
            try { UserPrefs.getInstance().beginEmbedSession() } catch (_: Throwable) {}
        }
        // houdini 转译层（x86 模拟器）强制软解：硬解码器 teardown 会 SIGSEGV
        val effectiveHwdec = sanitizeHwdec(hwdec, vo)
        savedHwdec = effectiveHwdec
        myGeneration = ++instanceState.activeGeneration
        Log.i(TAG, "initialize: generation=$myGeneration, vo=$vo, hwdec=$hwdec")
        TraceLog.event(
            "render",
            "mpv 初始化 generation=$myGeneration vo=$vo 请求hwdec=$hwdec 生效hwdec=$effectiveHwdec"
        )

        if (instanceState.nativeInstanceCreated) {
            // 复用现有 native mpv 实例（不 destroy + create）
            Log.i(TAG, "initialize: reusing existing native mpv instance (generation=$myGeneration)")
            try {
                // 运行时更新 hwdec（vo 由 surfaceCreated 设置，此时 surface 还没创建）
                MPVLib.setPropertyString("hwdec", effectiveHwdec)
                // 会话内从硬解切到软解时，补开跳过类优化（init 阶段未设置）。
                // 这两项是 --vd-lavc-* **选项**，不是属性：init 之后只能用
                // options/<name> 的形式写入，直接写裸名在这版 libmpv 上会报
                // property not found（与 demuxer-read-timeout 同一类问题）。
                if (effectiveHwdec == "no") {
                    MPVLib.setPropertyString("options/vd-lavc-skiploopfilter", "all")
                    MPVLib.setPropertyString("options/vd-lavc-skipframe", "nonref")
                    Log.i(TAG, "initialize: runtime soft-decode skip options applied via options/ prefix")
                }
                // 更新日志等级（运行时可切换）
                updateLogLevel()
            } catch (e: Throwable) {
                Log.w(TAG, "initialize: reuse setPropertyString failed: ${e.message}")
            }
            // 本会话已判定 vo=gpu 黑帧：重建时让 gpu VO 以 dumb mode（直接渲染，
            // 跳过 ra_gl 的离屏 FBO 合成）重新初始化。只在内存里，不落盘。
            if (sessionGpuDumbMode && vo == "gpu") {
                try {
                    MPVLib.setPropertyString("options/gpu-dumb-mode", "yes")
                    Log.i(
                        TAG,
                        "initialize: reuse with gpu-dumb-mode=yes " +
                            "(readback=${MPVLib.getPropertyString("options/gpu-dumb-mode")})"
                    )
                } catch (e: Throwable) {
                    Log.w(TAG, "initialize: set gpu-dumb-mode failed: ${e.message}")
                }
            }
            // 清除 filePath，防止 surfaceCreated 走 filePath 分支加载旧路径
            filePath = null
            // 恢复旋转前的播放路径：destroy() 时保存了 path，
            // 新 MPVView 创建后 surfaceCreated 时自动恢复播放
            val savedPath = instanceState.savedPlaybackPath
            if (savedPath != null) {
                filePath = savedPath
                instanceState.savedPlaybackPath = null
                Log.i(TAG, "initialize: restored saved playback path=$savedPath, will play on surfaceCreated")
            }
            // 标记实例为活跃（surfaceDestroyed/destroy 会设为 false）
            instanceState.nativeInstanceAlive = true
            // 新 View 复用旧核心：上一次会话的「核心已废弃」不再适用。
            // 不复位的话重建后的 Surface 会一直被 surfaceCreated 跳过 attach（黑屏），
            // 用户「退出应用再打开」也救不回来，只能杀进程。
            coreAbandoned = false
            holder.setFormat(PixelFormat.RGBA_8888)
            holder.addCallback(this)
            startSurfaceNudge("reuse")
            return
        }

        // 首次创建或 shutdown 后重建：MPVLib.create + 完整初始化
        // 关键：如果 native 句柄已存在（keep-alive 策略下 destroy 永不调用），
        // 跳过 create() 直接 init()，避免 "mpv is already initialized" 错误导致 native 崩溃。
        // 场景：mpv 核心 shutdown 后 markInstanceDead() 重置 nativeInstanceCreated=false，
        // 但 native 句柄仍然存在，ensureInstanceAlive() 走重建路径时需要跳过 create()。
        if (instanceState.nativeHandleCreated) {
            Log.i(TAG, "initialize: native handle already exists, skipping create() (init only)")
        } else {
            Log.i(TAG, "initialize: creating new native mpv instance")
            try {
                MPVLib.create(context)
            } catch (e: UnsatisfiedLinkError) {
                // 容器/裁剪 ROM 常见：libmpv.so、libplayer.so 加载失败。
                // 原行为是直接抛到上层，这里只补现场记录，不改变控制流。
                TraceLog.errorBlocking("render", "libmpv/libplayer 加载失败（ABI 或 so 缺失）", e)
                throw e
            }
            instanceState.nativeHandleCreated = true
        }

        setOptionChecked("config", "yes")
        setOptionChecked("config-dir", configDir)
        for (opt in arrayOf("gpu-shader-cache-dir", "icc-cache-dir"))
            setOptionChecked(opt, cacheDir)

        setOptionChecked("vo", vo)
        setOptionChecked("hwdec", effectiveHwdec)
        // 所有编解码器都允许走 MediaCodec：避免 mpv 因个别 codec 不在默认清单里
        // 直接回落软解（低端电视上软解 1080i/4K 必掉帧）。
        setOptionChecked("hwdec-codecs", "all")
        // gpu / gpu-next 路径启用 PBO 上传：减少每帧 glTexImage2D 的同步拷贝开销。
        if (vo == "gpu" || vo == "gpu-next") {
            setOptionChecked("opengl-pbo", "yes")
        }
        // vo=gpu 黑帧兜底：本会话已判黑时，直接以 dumb mode 初始化
        if (sessionGpuDumbMode && vo == "gpu") {
            setOptionChecked("gpu-dumb-mode", "yes")
        }
        // 记录本次会话实际生效的 hwdec：进程若因硬解 teardown native 崩溃，
        // 下次启动据此把该设备加入硬解黑名单
        NativeCrashLogger.setActiveDecode(context, vo, effectiveHwdec)
        // keep-open=always：stop 期间也保留最后一帧，避免换台黑屏闪烁。
        // 与 PC 端不同，Android 端在 loadfile 前会发送 stop（对齐 PC 端 play_file 的逻辑），
        // 用 always 确保 stop → loadfile 之间画面不消失。
        // yes 只在 EOF 时保留，stop 会清空画面；always 在 stop 时也保留。
        setOptionChecked("keep-open", "always")
        setOptionChecked("keepaspect", "yes")
        setOptionChecked("keepaspect-window", "no")
        // FBO 格式：根据 HDR 模式选择。
        // rgba16hf（16-bit 半浮点）允许 HDR 内容以高色深渲染，但很多 GPU（尤其
        // 电视盒子如 Homatics、部分 Mali/Adreno）不支持 16-bit 浮点帧缓冲，
        // EGL 初始化成功但 FBO 创建失败 → 黑屏（无画面）。
        // 默认用 rgba8（8-bit，全设备兼容），仅在 HDR 模式非 disable 时使用 rgba16hf。
        val hdrMode = UserPrefs.getInstance().getHdrMode().lowercase().let {
            if (it == "auto" || it == "scrgb") "passthrough" else it
        }
        val isPassthrough = hdrMode == "passthrough"
        // 色彩兼容模式：强制 8-bit FBO，避免 16F 帧缓冲在个别电视盒子上过曝/偏色
        val colorCompat = try { UserPrefs.getInstance().isColorCompatMode() } catch (_: Throwable) { false }
        val fboFormat = if (isPassthrough && !colorCompat) "rgba16hf" else "rgba8"
        setOptionChecked("fbo-format", fboFormat)
        // 颜色管线保守默认（init 阶段只设安全值，SDR/HDR 分档在文件加载后按内容应用）：
        // - video-output-levels=auto：交给 VO 决定，不强行 limited/full
        // - tone-mapping=auto：gpu 用 spline、gpu-next 用 spline/bt.2390，保持现有画面不变
        // - hdr-compute-peak=no：避免动态峰值计算带来亮度跳变（HDR 直通时由 applyTonemapConfig 再覆盖）
        setOptionChecked("video-output-levels", "auto")
        setOptionChecked("tone-mapping", if (colorCompat) "clip" else "auto")
        setOptionChecked("hdr-compute-peak", "no")
        // 4K 安全选项：降低 GPU 渲染负担
        // - dither-depth：限制抖动深度为 8-bit，避免 4K 时 GPU 过载
        // - gpu-texture-resolution：限制 GPU 纹理分辨率（0=自动, 1=最高, 2=高, 3=中）
        setOptionChecked("dither-depth", "8")
        // target-colorspace-hint：仅直通模式启用，由系统切换 HDR 显示；
        // 色调映射/强制 SDR 必须关闭，否则 target-* 会被系统目标覆盖，无法真正输出 SDR。
        // 部分设备显示控制器无法处理 colorspace 切换信号，会导致黑屏。
        if (isPassthrough && !colorCompat) {
            setOptionChecked("target-colorspace-hint", "yes")
        }

        // mpv 合法值：no/vo/decoder/decoder+vo；'all' 会被 option 解析拒绝并退回默认
        setOptionChecked("framedrop", "decoder+vo")
        setOptionChecked("video-sync", "audio")
        setOptionChecked("cache-pause-initial", "no")

        // 缓存大小：Android TV 内存有限（通常 1-2GB），过大的 demuxer 缓存在播放坏流时
        // 会导致 native 内存耗尽 → malloc 返回 null → SIGABRT 崩溃。
        // 16MiB 前向 + 4MiB 后向 + 4s 预读：直播场景足够，且不会在低内存设备上 OOM。
        // 4K 不再单独抬到 128MiB（大缓存只会放大坏流的破坏面，且换台时释放更慢）。
        setOptionChecked("demuxer-max-bytes", MpvProtocolConstants.DEMUXER_MAX_BYTES_DEFAULT)
        setOptionChecked("demuxer-max-back-bytes", MpvProtocolConstants.DEMUXER_MAX_BACK_BYTES)
        setOptionChecked("demuxer-readahead-secs", MpvProtocolConstants.DEMUXER_READAHEAD_SECS.toString())
        setOptionChecked("demuxer-seekable-cache", "yes")
        setOptionChecked("force-seekable", "yes")
        // 不等待缓存填满就开始播放，实现秒开（与 PC 端 cache-pause-initial=no 配合）
        setOptionChecked("demuxer-cache-wait", "no")

        // 网络无响应超时与 lavf rw_timeout：统一取共享的分操作超时（read），
        // 不再固定在 8 秒。坏流卡死仍由 startTimeoutSwitchSource 的 stop 中断。
        // 注意：这版 libmpv 不认识 source-timeout / stream-open-timeout /
        // demuxer-read-timeout（实测启动日志 rc=-5），不要指望它们；
        // 真正生效的两项是这里的 network-timeout 和 loadfile 前的
        // stream-lavf-o=rw_timeout（见 MpvPlaybackController.setupProtocolOptions）。
        val timeoutProfile = try {
            val prefs = UserPrefs.getInstance()
            com.iptv.scanner.editor.pro.player.StreamGuardBridge.resolveTimeoutProfileCached(
                prefs.getTimeoutMs() / 1000.0,
                prefs.getProbeTimeoutMs() / 1000.0,
                prefs.getReadTimeoutMs() / 1000.0,
                prefs.getTimeoutMs() / 1000.0,
            )
        } catch (_: Throwable) {
            com.iptv.scanner.editor.pro.player.StreamGuardBridge.TimeoutProfile(10.0, 5.0, 10.0)
        }
        setOptionChecked("network-timeout", timeoutProfile.readSec.toString())
        setOptionChecked(
            "stream-lavf-o",
            "verify=1,rw_timeout=${(timeoutProfile.readSec * 1_000_000).toLong()}"
        )
        setOptionChecked("tls-verify", "yes")

        // 不再覆盖 vd-lavc-threads：交回 mpv 按 CPU 核数自动决定，
        // 避免在 2 核盒子上线程过多、在 4 核电视上线程过少。
        //
        // 仅在“确实会走软解”的低算力分支上开启跳过类优化；硬解时这些选项无效，
        // 但开启会牺牲画质，因此不做无条件设置。
        if (effectiveHwdec == "no") {
            setOptionChecked("vd-lavc-skiploopfilter", "all")
            setOptionChecked("vd-lavc-skipframe", "nonref")
        }

        // force-window 和 idle 必须在 init() 之前设置！
        // libmpv 的 mpv_set_option_string() 只在 mpv_initialize() 之前有效，
        // init() 之后调用会静默失败（返回错误码但代码未检查），导致选项从未生效。
        // - force-window=no：无文件时不创建视频窗口（避免空窗口占用 GPU 资源）
        // - idle=yes：mpv 核心永不自动退出，即使文件加载失败也保持存活。
        //   原来用 idle=once，但文件加载失败后核心会自动 shutdown（触发
        //   MPV_EVENT_SHUTDOWN），而 keep-alive 策略下无法重新 create() 或
        //   init()（native 句柄已存在且无法被 destroy），导致应用崩溃。
        //   idle=yes 确保核心在任何情况下都不会自动关闭，从根本上避免
        //   需要重建核心的场景。
        setOptionChecked("force-window", "no")
        setOptionChecked("idle", "yes")

        MPVLib.init()

        updateLogLevel()

        instanceState.nativeInstanceAlive = true
        instanceState.nativeInstanceCreated = true
        // 新核心实例已就绪：上一次会话的「核心已废弃」不再适用，
        // 否则重建后的 Surface 会被误跳过 attach（黑屏）。
        coreAbandoned = false

        holder.setFormat(PixelFormat.RGBA_8888)
        holder.addCallback(this)
        observeProperties()
        startSurfaceNudge("create")
    }

    /**
     * 更新 mpv 日志等级（运行时切换）。
     * 通过 setPropertyString("msg-level", ...) 实现，无需重启。
     */
    private fun updateLogLevel() = delegate.updateLogLevel()

    /**
     * 写入 mpv 选项并检查返回值（0 = 成功）。
     *
     * libmpv 在 init() 之后调用 mpv_set_option_string() 会返回错误码，
     * 原实现忽略返回值，导致选项静默失效后无从排查。
     */
    private fun setOptionChecked(name: String, value: String) {
        val rc = try {
            MPVLib.setOptionString(name, value)
        } catch (e: Throwable) {
            Log.e(TAG, "setOption $name=$value FAILED", e)
            return
        }
        if (rc != 0) {
            Log.e(TAG, "setOption $name=$value rejected by mpv (rc=$rc)")
        }
    }

    override fun destroy() {
        stopSurfaceNudge()
        cancelSurfaceProbes()
        holder.removeCallback(this)
        if (myGeneration != instanceState.activeGeneration) {
            Log.i(TAG, "destroy: skipped (myGen=$myGeneration, activeGen=$instanceState.activeGeneration)")
            return
        }
        // 保存当前播放路径，供新 MPVView 恢复播放（旋转时 AndroidView 可能被销毁重建）
        // 核心已废弃时不读：getPropertyString 会抢核心锁，主线程上就是 ANR
        val currentPath = if (coreAbandoned) null else {
            try { MPVLib.getPropertyString("path") } catch (_: Exception) { null }
        }
        if (!currentPath.isNullOrEmpty()) {
            instanceState.savedPlaybackPath = currentPath
            Log.i(TAG, "destroy: saved playback path=$currentPath")
        }
        // keep-alive：不调用 MPVLib.destroy()，只做状态重置
        pendingVoUntilSize = false
        if (instanceState.nativeInstanceAlive) {
            // mpv 命令走 mpv-io：退出播放页/重建视图时若核心被坏流卡住，
            // 主线程执行 stop 会直接 ANR。
            // 带代次门控：新 MPVView 的 initialize() 会自增 activeGeneration，
            // 排队期间若已被新 View 接管，这几个命令会直接丢弃，不会把新会话的
            // VO / loadfile 拆掉（多画面切换会在同帧重建 View）。
            MpvIo.submit(
                "view-destroy",
                myGeneration.toLong(),
                { instanceState.activeGeneration.toLong() }
            ) {
                try {
                    MPVLib.command(arrayOf("stop"))
                    MPVLib.command(arrayOf("playlist-clear"))
                    MPVLib.setPropertyString("force-window", "no")
                    // detach 也放进这条任务：必须先 vo=null 再删 Surface 全局引用，
                    // 且不能与 surfaceCreated 的 attach 交错（旋转时那条路径会让
                    // mpv 的 vo 线程读到已删除引用，CheckJNI abort）
                    MPVLib.setPropertyString("vo", "null")
                    synchronized(coreSurfaceLock) {
                        if (surfaceAttached && !coreAbandoned) {
                            MPVLib.detachSurface()
                            coreSurface = null
                        }
                    }
                    surfaceAttached = false
                } catch (e: Throwable) {
                    Log.w(TAG, "destroy: reset failed: ${e.message}")
                }
            }
            instanceState.nativeInstanceAlive = false
            Log.i(TAG, "destroy: instance kept alive, state reset (gen=$myGeneration)")
        }
    }

    private fun observeProperties() = delegate.observeProperties()

    private var filePath: String? = null
    private var voInUse: String = DEFAULT_VO

    /** Surface 重建后的补帧探测任务（窗口内帧号不前进才重载一次），主线程 Handler */
    private var surfaceReloadProbe: Runnable? = null

    /** attachSurface 失败后的一次补绑任务（主线程 Handler，400ms 后重试） */
    private var bindRetry: Runnable? = null

    /** bind 成功后 800ms 的「VO 已建但渲染面不在屏幕上」诊断任务 */
    private var voVisibilityProbe: Runnable? = null

    @Volatile
    private var myGeneration: Int = 0

    @Volatile
    override var pendingResumePos: Double = -1.0

    override fun setVoInUse(vo: String) {
        voInUse = vo
    }

    override val isSurfaceValid: Boolean
        get() = holder.surface != null && holder.surface.isValid

    /** 核心是否已终止（进程内不可恢复） */
    override val isCoreDead: Boolean
        get() = instanceState.nativeCoreDead

    /**
     * 运行时强制重新初始化 VO 模块（detach → vo=null → reattach → vo=newVo）。
     *
     * 根因：仅 setPropertyString("vo", newVo) 在部分设备上不会真正释放旧 VO 模块
     * 并初始化新 VO。例如从 gpu（EGL）切换到 mediacodec_embed（Surface 直渲），
     * mpv 可能仍使用旧 gpu VO 导致黑屏。
     *
     * 本方法通过完整的 detach/reattach 循环强制 VO 模块重建：
     * 1. force-window=no + vo=null + detachSurface → 释放旧 VO 资源
     * 2. attachSurface + force-window=yes + vo=newVo → 初始化新 VO
     *
     * 调用后需重新 loadfile 触发新 VO 渲染。
     */
    override fun reattachSurfaceWithVo(vo: String) {
        if (coreAbandoned) {
            Log.w(TAG, "reattachSurfaceWithVo: 核心已废弃，跳过（避免主线程等死锁）")
            return
        }
        voInUse = vo
        // Surface 与尺寸在调用线程取快照，真正操作都投到 mpv-io 串行队列：
        // 「vo=null → detach → attach → 尺寸 → force-window/vo」整段不可被
        // surfaceCreated/surfaceDestroyed 的任务插队，避免 vo 线程读到已删除的
        // Surface 引用（CheckJNI abort）。调用方后续的 loadfile 也在同一队列，
        // 提交顺序保证 reattach 先于新的 loadfile。
        val surface = holder.surface
        val size = surfaceSizeString(holder)
        Log.i(TAG, "reattachSurfaceWithVo: switching to vo=$vo")
        MpvIo.submit(
            "view-reattach-vo",
            myGeneration.toLong(),
            { instanceState.activeGeneration.toLong() }
        ) {
            try {
                // Step 1: 释放当前 VO 模块
                MPVLib.setPropertyString("force-window", "no")
                MPVLib.setPropertyString("vo", "null")
                synchronized(coreSurfaceLock) {
                    if (surfaceAttached) {
                        MPVLib.detachSurface()
                        coreSurface = null
                        surfaceAttached = false
                    }
                }
                Log.i(TAG, "reattachSurfaceWithVo: detached old VO")

                // Step 2: 重新 attach surface 并设置新 VO
                if (surface != null && surface.isValid) {
                    MPVLib.attachSurface(surface)
                    surfaceAttached = true
                    coreSurface = surface
                    // 与 surfaceCreated 保持一致：尺寸先于 VO 写入
                    if (size != null) {
                        MPVLib.setPropertyString("android-surface-size", size)
                    }
                    if (vo == "gpu" || vo == "gpu-next") {
                        MPVLib.setPropertyString("opengl-pbo", "yes")
                    }
                    MPVLib.setPropertyString("force-window", "yes")
                    MPVLib.setPropertyString("vo", vo)
                    Log.i(TAG, "reattachSurfaceWithVo: attached surface with vo=$vo, surface=${size ?: "unknown"}")
                } else {
                    // Surface 不可用：只设置 vo，等 surfaceCreated 回调时 attach
                    MPVLib.setPropertyString("vo", vo)
                    Log.w(TAG, "reattachSurfaceWithVo: surface not valid, vo set without reattach")
                }
            } catch (e: Throwable) {
                Log.e(TAG, "reattachSurfaceWithVo failed", e)
            }
        }
    }

    /**
     * 诊断信息：返回当前 VO、hwdec、surface 状态、视频尺寸等。
     * 用于日志输出和用户报告问题时的诊断。
     */
    override fun getDiagnosticInfo(): String {
        val vo = try { MPVLib.getPropertyString("vo") ?: "unknown" } catch (_: Throwable) { "error" }
        val hwdec = try { MPVLib.getPropertyString("hwdec") ?: "unknown" } catch (_: Throwable) { "error" }
        val hwdecCurrent = try { MPVLib.getPropertyString("hwdec-current") ?: "none" } catch (_: Throwable) { "error" }
        val videoFormat = try { MPVLib.getPropertyString("video-format") ?: "none" } catch (_: Throwable) { "error" }
        val width = try { MPVLib.getPropertyInt("width") ?: 0 } catch (_: Throwable) { -1 }
        val height = try { MPVLib.getPropertyInt("height") ?: 0 } catch (_: Throwable) { -1 }
        val surfaceValid = holder.surface?.isValid ?: false
        return "vo=$vo, hwdec=$hwdec, hwdec-current=$hwdecCurrent, " +
            "video-format=$videoFormat, ${width}x${height}, " +
            "surfaceValid=$surfaceValid, voInUse=$voInUse"
    }


    override fun playFile(path: String) {
        // 显式播放新地址（换台/回看/打开文件）时，丢弃 destroy()/initialize() 为
        // “旋转恢复”保存的旧路径，避免渲染路径重建后 surfaceCreated 又用旧 URL
        // loadfile，与新地址竞争导致画面停留在上一个频道。
        instanceState.savedPlaybackPath = null
        filePath = null
        // 新地址进来：上一颗 Surface 的补帧探测不能再用旧 path 重载
        cancelSurfaceProbes()
        // 确保 mpv 核心存活：如果核心已 shutdown，先重新创建
        if (!ensureInstanceAlive()) {
            Log.e(TAG, "playFile: mpv instance not alive, cannot play")
            // 不再静默失败：让上层把「核心不可用」暴露给界面并触发降级
            onCoreUnavailable?.invoke()
            return
        }
        // SAF content:// → 用文件描述符直接交给 mpv，不再整份复制到 cacheDir。
        // fd 的关闭由 LocalMediaStreams 统一延迟处理；filePath 仍保存原始 URI，
        // Surface 重建/旋转恢复时还能重新打开同一个来源。
        val loadUrl = if (path.startsWith("content://")) {
            com.iptv.scanner.editor.pro.player.LocalMediaStreams.open(context, path) ?: run {
                Log.e(TAG, "playFile: openFileDescriptor failed, fallback to raw uri: $path")
                path
            }
        } else {
            path
        }
        val s = holder.surface
        if (s != null && s.isValid) {
            MPVLib.command(arrayOf("loadfile", loadUrl))
            MPVLib.setPropertyBoolean("pause", false)
        } else {
            filePath = path
        }
    }

    /**
     * 标记 native mpv 实例已死亡（由 MPV_EVENT_SHUTDOWN 触发）。
     *
     * mpv 核心在某些坏流场景下会自动 shutdown（如加载无法解析的 m3u8），
     * shutdown 后所有 MPVLib 命令都发到已死的实例上，静默失败。
     * 此方法重置 instanceState.nativeInstanceCreated 标志，使下次 initialize/ensureInstanceAlive
     * 能重新创建 mpv 实例。
     */
    override fun markInstanceDead() = delegate.markInstanceDead()

    /**
     * 确保 mpv 核心存活。如果核心已 shutdown，使用保存的参数重新创建。
     *
     * @return true 如果核心存活（原本就活着或成功重建），false 如果无法重建
     */
    private fun ensureInstanceAlive(): Boolean {
        // 核心已 terminate 且句柄未释放：进程内无法安全重建（destroy 会 SIGSEGV，
        // 在死句柄上 init 会 native 崩溃），直接返回 false 让上层降级。
        if (instanceState.nativeCoreDead) {
            Log.e(TAG, "ensureInstanceAlive: mpv core terminated in-process, cannot recreate")
            return false
        }
        // 检查强制重建标志：forceRecreate() 已通过 stop+playlist-clear 重置状态
        if (instanceState.forceRecreatePending) {
            instanceState.forceRecreatePending = false
            Log.i(TAG, "ensureInstanceAlive: instanceState.forceRecreatePending=true, state already reset by forceRecreate()")
            // idle=yes 确保核心仍然存活，forceRecreate 只做了状态重置（stop + playlist-clear），
            // 不需要重建核心。如果核心确实已 shutdown（极端情况），下面的检查会处理。
        }
        // 核心存活检查：如果核心已创建且活跃，直接返回
        if (instanceState.nativeInstanceCreated && instanceState.nativeInstanceAlive) {
            return true
        } else if (instanceState.nativeInstanceCreated && !instanceState.nativeHandleCreated) {
            // nativeInstanceCreated=true 但 nativeInstanceAlive=false 且无 native 句柄：
            // 实例存在但未活跃（destroy() 后状态），surfaceCreated 会恢复
            return true
        } else if (instanceState.nativeInstanceCreated) {
            // nativeInstanceCreated=true + nativeHandleCreated=true 但 nativeInstanceAlive=false：
            // mpv 核心已 shutdown（markInstanceDead），native 句柄仍存在（keep-alive）。
            // idle=yes 下核心不应 shutdown，但若发生，返回 false 防止在已死句柄上操作。
            Log.w(TAG, "ensureInstanceAlive: instance created but not alive (core shutdown?), returning false")
            return false
        }
        // 核心 shutdown 后需要重建（idle=yes 下不应发生，此处为安全兜底）
        // 安全检查：如果 native 句柄已存在（keep-alive），不要尝试在已终止的句柄上
        // 调用 setOptionString/init —— libmpv 的 mpv_initialize() 只能调用一次，
        // 在已终止的句柄上调用会导致 native 崩溃（SIGABRT）。
        // 此时返回 false，让 playFile 跳过本次播放，避免崩溃。
        if (instanceState.nativeHandleCreated) {
            Log.e(TAG, "ensureInstanceAlive: core has shutdown but native handle still exists (keep-alive). " +
                "Cannot safely re-initialize. Returning false to avoid native crash.")
            return false
        }
        val configDir = savedConfigDir ?: return false
        val cacheDir = savedCacheDir ?: return false
        Log.i(TAG, "ensureInstanceAlive: re-creating mpv instance after shutdown")
        try {
            // instanceState.nativeInstanceCreated 为 false（首次创建或 native 句柄不存在），
            // 走完整初始化路径：create() + setOptionString + init() + observeProperties()。
            initialize(configDir, cacheDir, vo = voInUse, hwdec = savedHwdec)
            // 重新 attach surface（initialize 中已 addCallback，但 surface 可能已存在）
            val s = holder.surface
            if (s != null && s.isValid) {
                MPVLib.attachSurface(s)
                // 记账：延迟 detach 的「核心当前 Surface 身份」校验依赖它
                coreSurface = s
                surfaceAttached = true
                MPVLib.setPropertyString("force-window", "yes")
                MPVLib.setPropertyString("vo", voInUse)
                Log.i(TAG, "ensureInstanceAlive: surface re-attached")
            }
            // 通知外部（MpvController）核心已重建，重新注册 observeProperty
            onInstanceRecreated?.invoke()
            return true
        } catch (e: Throwable) {
            Log.e(TAG, "ensureInstanceAlive: re-create failed", e)
            // 恢复状态：重建失败时标记为死亡，下次 playFile 会再次尝试
            instanceState.nativeInstanceCreated = false
            instanceState.nativeInstanceAlive = false
            return false
        }
    }

    override fun stop() {
        cancelSurfaceProbes()
        delegate.stop()
    }

    // ---- SurfaceHolder.Callback ----

    override fun surfaceCreated(holder: SurfaceHolder) {
        // surface 已到位，布局 nudge 不再需要
        stopSurfaceNudge()
        if (!instanceState.nativeInstanceCreated || !instanceState.nativeInstanceAlive) {
            Log.w(TAG, "surfaceCreated: skipped, instanceState.nativeInstanceCreated=$instanceState.nativeInstanceCreated, instanceState.nativeInstanceAlive=$instanceState.nativeInstanceAlive")
            return
        }
        if (coreAbandoned) {
            // 核心已死锁：attachSurface / VO 属性全都要抢核心锁，在主线程上就是 ANR。
            // 这里直接放弃绑定（核心本来也出不了画），等进程重开或核心重建。
            Log.w(TAG, "surfaceCreated: 核心已废弃，跳过 attachSurface 与 VO 建立")
            TraceLog.warn("render", "surfaceCreated 跳过 attachSurface：mpv 核心已废弃（避免 ANR）")
            return
        }
        Log.i(TAG, "surfaceCreated: attaching surface (vo=$voInUse)")
        // attach / 尺寸 / force-window / vo 全部压进 mpv-io 的一条代次任务，
        // 与 surfaceDestroyed、destroy() 的 detach 任务排同一条串行队列。
        enqueueBindSurface(holder.surface, surfaceSizeString(holder), "surfaceCreated")

        // 通知 MpvController 取消 pendingEndFileError，防止旋转后误报断流
        onSurfaceRebuilt?.invoke()
        // 新 Surface 需要重新投票帧率（Surface.setFrameRate 绑定在具体 Surface 上）
        refreshAutoFrameRate()
    }

    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {
        if (width <= 0 || height <= 0) {
            Log.w(TAG, "surfaceChanged: invalid size ${width}x$height, VO state unchanged")
            return
        }
        if (coreAbandoned) {
            // 现场（21:00:27）主线程卡在 MPVLib.setPropertyString 5.2s：
            // 废弃后换台仍会走到这里，尺寸写入要抢核心锁。核心已死就不再写。
            Log.w(TAG, "surfaceChanged: 核心已废弃，跳过 android-surface-size 写入（避免 ANR）")
            return
        }
        val size = "${width}x$height"
        val surface = holder.surface
        MpvIo.submit(
            "view-surface-size",
            myGeneration.toLong(),
            { instanceState.activeGeneration.toLong() }
        ) {
            // 按核心当前 Surface 身份校验：旧 View 的尺寸回调不能写进新 View 的会话。
            // 但「VO 仍待建」时不能直接放弃：bind 可能因 Surface 失效被跳过、
            // coreSurface 还停在旧值，此时这条 surfaceChanged 是建 VO 的唯一机会。
            if (coreSurface !== surface) {
                if (!pendingVoUntilSize) {
                    Log.i(TAG, "surfaceChanged: 核心当前 Surface 已更换，跳过尺寸写入($size)")
                    return@submit
                }
                Log.w(TAG, "surfaceChanged: 核心 Surface 身份不匹配但 VO 仍待建，按当前 Surface 补 bind($size)")
                if (!attachSurfaceOnIo(surface, "surfaceChanged-rebind")) {
                    pendingVoUntilSize = false
                    return@submit
                }
            }
            MPVLib.setPropertyString("android-surface-size", size)
            // pendingVoUntilSize 在 mpv-io 上读：此时 surfaceCreated 的 bind 任务
            // 一定已经先执行完（同一串行队列），不会漏建 VO
            if (pendingVoUntilSize) {
                pendingVoUntilSize = false
                Log.i(TAG, "surfaceChanged: 尺寸就绪($size)，现在建立 VO")
                createVoNow(size)
                loadPendingPathAfterSurface()
                scheduleVoVisibilityDiagnostic("surfaceChanged/size=$size")
            }
        }
    }

    /**
     * 把「attach Surface → 写尺寸 → force-window/vo → 恢复播放」压成 mpv-io 上的
     * 一条代次任务。
     *
     * 旋转/重建 View/多画面切布局时，detach 与随后的 attach 原先分属两条线程，
     * 中间还会插进 vo / force-window 写入；mpv 的 vo 线程会在「Surface 全局引用
     * 已删除、新窗口尚未 attach」之间读到失效引用，调 ANativeWindow_fromSurface
     * 时被 CheckJNI 判成 use of deleted global → SIGABRT。放同一条串行队列后，
     * detach（先 vo=null）与 attach（成功后才写 vo）不会互相交错。
     */
    private fun enqueueBindSurface(
        surface: android.view.Surface,
        size: String?,
        reason: String,
        allowRetry: Boolean = true,
    ) {
        MpvIo.submit(
            "view-bind-surface",
            myGeneration.toLong(),
            { instanceState.activeGeneration.toLong() }
        ) {
            bindSurfaceOnIo(surface, size, reason, allowRetry)
        }
    }

    /**
     * mpv-io 上的实际绑定动作（attach → 尺寸 → VO → 恢复播放）。
     *
     * attach 失败不再「短路后无人负责」：失败时复位 pendingVoUntilSize 并在主线程
     * 400ms 后拿当前 holder.surface 再绑一次（代次门控仍在 submit 里），
     * 两次都失败才落错误日志。
     */
    private fun bindSurfaceOnIo(
        surface: android.view.Surface,
        size: String?,
        reason: String,
        allowRetry: Boolean,
    ) {
        if (!surface.isValid) {
            Log.w(TAG, "bindSurface($reason): Surface 已失效，跳过 attach")
            pendingVoUntilSize = false
            return
        }
        if (!attachSurfaceOnIo(surface, reason)) {
            // attach 失败必须短路：mpv 侧没有有效窗口时继续写尺寸/vo，会让 vo 线程
            // 拿上一颗已被删除的 Surface 引用重建 VO（CheckJNI 直接 abort）。
            // 但「短路」不能等于「永远不补」：延迟一次重试，仍失败才放弃。
            pendingVoUntilSize = false
            if (allowRetry) scheduleBindRetry(reason) else {
                TraceLog.error("render", "Surface 绑定重试仍失败（只有声音没画面的原因之一）: $reason")
            }
            return
        }

        // 关键顺序：android-surface-size 必须先于 VO 建立写入。
        //
        // 旧实现是 vo=null → force-window=yes → vo=voInUse，而尺寸要等后面的
        // surfaceChanged 才写入。VO 因此在“尺寸未知（0x0）”的窗口上完成初始化，
        // 部分 GPU/驱动此后不会重连 BufferQueue，表现为只有声音没有画面；
        // 只有再完整重建一次 VO（用户切一次 VO / 旋转）才恢复。
        //
        // 现在：有尺寸就“先写尺寸再建 VO”；拿不到尺寸就完全推迟到 surfaceChanged。
        if (size != null) {
            MPVLib.setPropertyString("android-surface-size", size)
            createVoNow(size)
            loadPendingPathAfterSurface()
            scheduleVoVisibilityDiagnostic("$reason/size=$size")
        } else {
            pendingVoUntilSize = true
            Log.i(TAG, "bindSurface($reason): 尺寸未知，VO 延迟到 surfaceChanged 建立")
        }
    }

    /** 在 mpv-io 上 attach + 记账（与延迟 detach 共用锁，保证是原子步骤） */
    private fun attachSurfaceOnIo(surface: android.view.Surface, reason: String): Boolean = try {
        synchronized(coreSurfaceLock) {
            MPVLib.attachSurface(surface)
            coreSurface = surface
            surfaceAttached = true
        }
        true
    } catch (e: Throwable) {
        Log.e(TAG, "bindSurface($reason): attachSurface FAILED", e)
        TraceLog.error(
            "render",
            "Surface 绑定失败（只有声音没画面的常见原因）: ${e.javaClass.simpleName}: ${e.message}"
        )
        false
    }

    /**
     * attach 失败后的一次补绑：主线程取当前 Surface 快照（holder 只能在主线程读），
     * 再投回 mpv-io。代次门控在 enqueueBindSurface 的 submit 里。
     */
    private fun scheduleBindRetry(reason: String) {
        bindRetry?.let { nudgeHandler.removeCallbacks(it) }
        val gen = myGeneration
        val retry = Runnable {
            bindRetry = null
            if (gen != myGeneration) return@Runnable
            if (!isSurfaceValid) {
                Log.w(TAG, "bindRetry($reason): Surface 已不可用，放弃重试")
                return@Runnable
            }
            val surface = holder.surface ?: return@Runnable
            Log.i(TAG, "bindRetry($reason): ${BIND_RETRY_DELAY_MS}ms 后重新 attachSurface")
            enqueueBindSurface(surface, surfaceSizeString(holder), "$reason-retry", allowRetry = false)
        }
        bindRetry = retry
        nudgeHandler.postDelayed(retry, BIND_RETRY_DELAY_MS)
    }

    /**
     * VO 已建立但渲染面不在屏幕上（被上层窗口遮挡 / 整层被裁掉）的现场诊断。
     *
     * mpv 侧 vo-configured=true、帧号也在前进，唯独 View 不可见时，
     * 屏幕上就是「只有声音没有画面」。这类现场过去只能靠 dumpsys SurfaceFlinger 才能看出来，
     * 因此在这里把两侧证据同时落到 app.log。
     */
    private fun scheduleVoVisibilityDiagnostic(reason: String) {
        voVisibilityProbe?.let { nudgeHandler.removeCallbacks(it) }
        val gen = myGeneration
        val probe = Runnable {
            voVisibilityProbe = null
            if (gen != myGeneration) return@Runnable
            val attached = isAttachedToWindow
            val shown = isShown
            val rect = android.graphics.Rect()
            val hasRect = getGlobalVisibleRect(rect) && rect.width() > 0 && rect.height() > 0
            MpvIo.submit(
                "view-vo-visibility",
                gen.toLong(),
                { instanceState.activeGeneration.toLong() }
            ) {
                val configured = try {
                    MPVLib.getPropertyBoolean("vo-configured")
                } catch (_: Throwable) {
                    null
                }
                val vo = try { MPVLib.getPropertyString("vo") } catch (_: Throwable) { null }
                val frames = try {
                    MPVLib.getPropertyInt("estimated-frame-number")
                } catch (_: Throwable) {
                    null
                }
                val detail = "vo-configured=$configured vo=$vo attached=$attached shown=$shown " +
                    "visibleRect=${if (hasRect) rect.flattenToString() else "none"} " +
                    "frames=$frames gen=$gen reason=$reason"
                if (configured == true && (!shown || !hasRect)) {
                    Log.w(TAG, "VO 可见性异常: $detail")
                    TraceLog.error(
                        "render",
                        "VO 已建立但渲染面不在屏幕上（只有声音没画面的典型现场）: $detail"
                    )
                } else {
                    Log.i(TAG, "VO 可见性正常: $detail")
                }
            }
        }
        voVisibilityProbe = probe
        nudgeHandler.postDelayed(probe, VO_VISIBILITY_PROBE_MS)
    }

    /** 当前 Surface 的有效尺寸；拿不到返回 null（0x0 视为无效） */
    private fun surfaceSizeString(holder: SurfaceHolder): String? = try {
        val frame = holder.surfaceFrame
        if (frame != null && frame.width() > 0 && frame.height() > 0) {
            "${frame.width()}x${frame.height()}"
        } else {
            null
        }
    } catch (_: Throwable) {
        null
    }

    /**
     * 在当前 Surface 上建立 VO（尺寸已先写入）。
     * 不再使用 vo=null 的写法，避免在尺寸未知时创建 VO。
     */
    private fun createVoNow(size: String) {
        try {
            if (voInUse == "gpu" || voInUse == "gpu-next") {
                MPVLib.setPropertyString("opengl-pbo", "yes")
            }
            MPVLib.setPropertyString("force-window", "yes")
            MPVLib.setPropertyString("vo", voInUse)
            Log.i(TAG, "createVoNow: vo=$voInUse, surface=$size")
            TraceLog.event("render", "VO 属性已写入 vo=$voInUse surface=$size（是否真正接管见 vo-configured）")
        } catch (e: Throwable) {
            Log.e(TAG, "createVoNow FAILED vo=$voInUse", e)
            TraceLog.error("render", "VO 建立失败 vo=$voInUse surface=$size: ${e.javaClass.simpleName}: ${e.message}")
        }
    }

    /**
     * Surface 就绪后的收尾：默认不重新 loadfile，只有确实没有画面时才补一次。
     *
     * 过去这里无条件 `loadfile` 恢复渲染，旋转一次就把整条流拆掉重连
     * （START_FILE → 首帧实测 250~500ms），用户看到的就是每次旋转闪黑/重新缓冲。
     * VO 已经在 `enqueueBindSurface` 里重建到新 Surface 上，mpv 会把下一帧直接送到
     * 新窗口，不需要重建解码链。
     *
     * 例外：`mediacodec_embed` 直写与硬解（Surface 与解码器绑定）仍必须重载；
     * 其余路径给 [SURFACE_RELOAD_PROBE_MS] 的观察窗口，一帧都没解出来才重载一次。
     */
    private fun loadPendingPathAfterSurface() {
        if (coreAbandoned) {
            Log.w(TAG, "loadPendingPathAfterSurface: 核心已废弃，跳过 loadfile（避免主线程等死锁）")
            return
        }
        val pending = filePath
        filePath = null
        val path = pending ?: try {
            MPVLib.getPropertyString("path")
        } catch (_: Throwable) {
            null
        }
        if (path.isNullOrEmpty()) {
            Log.i(TAG, "loadPendingPathAfterSurface: 无待播路径，等待外部 playFile")
            return
        }
        if (requiresReloadOnSurfaceRebuild()) {
            Log.i(TAG, "loadPendingPathAfterSurface: 重载 $path（vo=$voInUse 为 Surface 直写解码，需重建解码链）")
            reloadForSurface(path)
            return
        }
        // 暂停中不补帧：帧号本来就不前进，重载只会把暂停的流拆掉重建一次
        val wasPaused = try { MPVLib.getPropertyBoolean("pause") } catch (_: Exception) { false }
        if (wasPaused == true) {
            Log.i(TAG, "loadPendingPathAfterSurface: 已暂停，跳过帧号探测")
            return
        }
        val baseline = try {
            MPVLib.getPropertyInt("estimated-frame-number") ?: 0
        } catch (_: Throwable) {
            0
        }
        cancelSurfaceReloadProbe()
        val gen = myGeneration
        val probe = Runnable {
            surfaceReloadProbe = null
            MpvIo.submit(
                "view-surface-frame-probe",
                gen.toLong(),
                { instanceState.activeGeneration.toLong() }
            ) {
                val frames = try {
                    MPVLib.getPropertyInt("estimated-frame-number")
                } catch (_: Throwable) {
                    null
                }
                if (frames != null && frames > baseline) {
                    Log.i(TAG, "loadPendingPathAfterSurface: 新 Surface 已出帧($baseline→$frames)，不重载")
                } else {
                    Log.w(TAG, "loadPendingPathAfterSurface: ${SURFACE_RELOAD_PROBE_MS}ms 内帧号未前进($baseline→$frames)，重载一次 $path")
                    reloadForSurface(path)
                }
            }
        }
        surfaceReloadProbe = probe
        nudgeHandler.postDelayed(probe, SURFACE_RELOAD_PROBE_MS)
    }

    /**
     * Surface 与解码器绑定的路径：换 Surface 后必须重建解码链，否则不出画。
     * - vo=mediacodec_embed：解码器直写显示 Surface，换面后必须重载；
     * - hwdec-current 是非 copy 的硬件解码（如 mediacodec）：解码输出同样绑定 Surface。
     * copy-back 与软解的输出不绑 Surface，靠 VO 重建就能接管下一帧。
     */
    private fun requiresReloadOnSurfaceRebuild(): Boolean {
        if (voInUse == "mediacodec_embed") return true
        val current = try {
            MPVLib.getPropertyString("hwdec-current") ?: ""
        } catch (_: Throwable) {
            ""
        }
        return current.isNotEmpty() && current != "no" && !current.contains("copy")
    }

    /** 重载并保留用户的暂停意图（pause 是核心属性，跨 loadfile 保持） */
    private fun reloadForSurface(path: String) {
        try {
            val wasPaused = try { MPVLib.getPropertyBoolean("pause") } catch (_: Exception) { false }
            MPVLib.command(arrayOf("loadfile", path))
            MPVLib.setPropertyBoolean("pause", wasPaused == true)
        } catch (e: Throwable) {
            Log.w(TAG, "reloadForSurface failed: ${e.message}")
        }
    }

    private fun cancelSurfaceReloadProbe() {
        surfaceReloadProbe?.let { nudgeHandler.removeCallbacks(it) }
        surfaceReloadProbe = null
    }

    /** 取消这颗 Surface 上所有未执行的探测/重试任务（销毁、换台、停止、Surface 失效时） */
    private fun cancelSurfaceProbes() {
        cancelSurfaceReloadProbe()
        bindRetry?.let { nudgeHandler.removeCallbacks(it) }
        bindRetry = null
        voVisibilityProbe?.let { nudgeHandler.removeCallbacks(it) }
        voVisibilityProbe = null
    }

    override fun surfaceDestroyed(holder: SurfaceHolder) {
        if (!instanceState.nativeInstanceAlive) {
            Log.i(TAG, "surfaceDestroyed: native instance not active, skipping")
            return
        }
        // Surface 即将销毁：把窗口刷新率还原成系统默认，避免界面页停留在视频帧率上
        com.iptv.scanner.editor.pro.player.AutoFrameRateController.reset(holder.surface, context)
        // 通知 MpvController 提前设置 suppressFileErrorFlag，
        // 防止 surfaceCreated 重新 loadfile 触发的 END_FILE 事件误报断流
        onSurfaceAboutToDestroy?.invoke()
        // 这颗 Surface 的补帧探测作废：新的 surfaceCreated 会重新安排
        cancelSurfaceProbes()
        pendingVoUntilSize = false
        Log.i(TAG, "surfaceDestroyed: detaching surface")
        if (!surfaceAttached) return
        surfaceAttached = false
        if (coreAbandoned) {
            // 核心已被判定死锁（stop 超时废弃）：detachSurface 要抢 mpv 核心锁，
            // 在主线程上就是 5 秒以上阻塞 → 系统 ANR 弹窗（3744d77 现场 5116ms）。
            // Surface 即将销毁、死掉的核心不会再往上画帧，这里直接放弃 detach，
            // 把「必然卡住主线程」换成「一次性不复用这个 Surface」。
            Log.w(TAG, "surfaceDestroyed: 核心已废弃，跳过同步 detachSurface（避免主线程等死锁）")
            TraceLog.warn("render", "surfaceDestroyed 跳过 detachSurface：mpv 核心已废弃（避免 ANR）")
            return
        }
        // 正常路径也不在主线程等核心锁：detach 只是把 Surface 从 VO 摘掉，
        // mpv 侧持有 ANativeWindow 引用，延后几毫秒执行不会用到已销毁的 buffer。
        val destroyedSurface = holder.surface
        MpvIo.enqueue("view-detach-surface") {
            // detach 被延后执行期间可能已经有新 Surface 被 attach（旋转/重建 View/
            // 多画面换布局都走 destroy + 新建）。mpv 核心与它的窗口是进程内唯一一份，
            // 而 surfaceAttached 是**每个 View 实例各一份**：新 View 接管后旧实例的
            // 该标志永远为 false，用它判断会把新窗口一并摘掉（黑屏或原生崩溃）。
            // 因此按「核心当前 Surface 身份」比对，不是自己那颗就跳过。
            synchronized(coreSurfaceLock) {
                if (coreSurface !== destroyedSurface) {
                    Log.i(TAG, "surfaceDestroyed: 核心当前 Surface 已更换，跳过延迟 detach")
                    return@enqueue
                }
                try {
                    // 先摘 vo 再 detach：让 mpv 的 vo 线程在 Surface 全局引用被删除前
                    // 完成 VO 释放，避免它随后重建 VO 时读到已删除引用（CheckJNI abort）
                    MPVLib.setPropertyString("vo", "null")
                    MPVLib.detachSurface()
                    coreSurface = null
                } catch (e: Throwable) {
                    Log.w(TAG, "surfaceDestroyed: detachSurface failed: ${e.message}")
                }
            }
        }
    }

    companion object {
        private const val TAG = "MPVView"

        const val DEFAULT_VO = "gpu"
        const val DEFAULT_HWDEC = "auto-copy"

        /** 布局 nudge：最多推 30 次、每次间隔 100ms（surface 到位即停） */
        private const val SURFACE_NUDGE_MAX = 30
        private const val SURFACE_NUDGE_INTERVAL_MS = 100L

        /**
         * Surface 重建后观察帧号是否前进的窗口。500~600ms 内一帧都没解出来
         * （帧号不前进）才补一次 loadfile；正常路径靠 VO 重建接管下一帧，不重载。
         */
        private const val SURFACE_RELOAD_PROBE_MS = 550L

        /** attachSurface 失败后的补绑延迟：留一帧以上给旧 Surface 引用彻底失效 */
        private const val BIND_RETRY_DELAY_MS = 400L

        /** bind 成功后多久采一次「VO 已建但渲染面不可见」的诊断 */
        private const val VO_VISIBILITY_PROBE_MS = 800L

        /**
         * 本会话已判定 vo=gpu 黑帧（PixelCopy 判据），之后重建的 gpu VO 都带
         * gpu-dumb-mode=yes。只在内存里，不写配置，下次启动重新按像素判定。
         */
        @Volatile
        var sessionGpuDumbMode: Boolean = false

        /**
         * 核心已被上层判定废弃（stop 超时 / native 死锁，进程内不可恢复）。
         *
         * 置位后所有「需要抢 mpv 核心锁」的主线程调用都要跳过：
         * 对死锁的核心调 detachSurface/command 会永久阻塞，表现就是系统 ANR。
         */
        @Volatile
        var coreAbandoned: Boolean = false

        /**
         * attach/detach 共用锁：延迟 detach 在 mpv-io 线程上执行，attach 在主线程，
         * 两者必须互斥，否则可能摘掉对方刚装上的窗口。
         */
        private val coreSurfaceLock = Any()

        /**
         * 核心当前 attach 的 Surface（进程内唯一，所有 MPVView 共用一份）。
         *
         * 延迟 detach 只按这个身份比对：不是自己那一个 Surface 就跳过。
         * 不能用各实例的 `surfaceAttached` 判断 —— 新 View 接管后旧实例的该标志
         * 永远是 false，会把新窗口一起摘掉。
         */
        @Volatile
        private var coreSurface: android.view.Surface? = null

        internal val sharedState = MpvInstanceState()

        /** houdini 检测结果缓存 */
        @Volatile
        private var houdiniDetected: Boolean? = null

        /**
         * 是否运行在 houdini ARM 转译层上（x86 模拟器执行 arm64 libmpv）。
         * 转译层下 MediaCodec 硬解码器的销毁（切台 stop / loadfile replace /
         * mpv_terminate_destroy 均触发）会 SIGSEGV 空指针（fault addr 0x48，
         * backtrace 全在 libhoudini.so 内部），唯一规避是禁用硬解走软解。
         * 真机（原生 arm64）不存在 houdini，不受影响。
         */
        fun isHoudiniTranslation(): Boolean {
            val cached = houdiniDetected
            if (cached != null) return cached
            val detected = try {
                java.io.File("/system/vendor/lib64/libhoudini.so").exists() ||
                    java.io.File("/system/lib64/libhoudini.so").exists() ||
                    java.io.File("/system/lib/libhoudini.so").exists() ||
                    android.os.Build.HARDWARE.contains("ranchu")
            } catch (_: Throwable) {
                false
            }
            houdiniDetected = detected
            return detected
        }

        /** 本会话内的硬解降级（软解）：一旦置位，所有 sanitizeHwdec 都返回 "no" */
        @Volatile
        private var sessionHwdecOverride: String? = null

        /**
         * 用户在设置页显式选择硬解：本次进程内允许越过崩溃黑名单，
         * 给一次“解除黑名单”的机会（若仍崩溃，NativeCrashLogger 会重新写入）。
         * 注意：arm32 TV / houdini 的设备级强制软解不受此标志影响。
         */
        @Volatile
        private var userForcedHardwareDecode = false

        fun confirmHardwareDecodeByUser() {
            userForcedHardwareDecode = true
            Log.w(TAG, "hwdec: user explicitly selected hardware decode, blacklist override enabled for this session")
        }

        /**
         * 硬解失败后的会话级降级：本次进程内强制软解，避免继续走同一条
         * MediaCodec teardown 路径（历史出问题的车机在设备判定不成立时仍会崩溃）。
         */
        fun forceSoftwareDecodeForSession(reason: String) {
            if (sessionHwdecOverride == "no") return
            sessionHwdecOverride = "no"
            Log.w(TAG, "hwdec: session-level downgrade to software decode ($reason)")
            TraceLog.warn("render", "会话内降级软解（后续换台不再硬解）: $reason")
        }

        /** 是否处于会话级软解降级 */
        fun hasSessionHwdecOverride(): Boolean = sessionHwdecOverride != null

        /**
         * 解除会话级软解降级，允许重新尝试硬解。
         *
         * 由“换台 / 重新打开播放页 / 用户手动修改 hwdec”触发，
         * 避免一次坏流导致的降级在进程内永久生效（用户看到的症状是
         * “选回硬解也还是卡”）。
         */
        fun clearSessionHwdecOverride(reason: String) {
            if (sessionHwdecOverride == null) return
            sessionHwdecOverride = null
            Log.w(TAG, "hwdec: session-level software downgrade cleared ($reason)")
            TraceLog.event("render", "解除会话级软解降级，允许重试硬解: $reason")
        }

        /**
         * 返回应生效的 hwdec 值：会话降级 / houdini 转译 / 崩溃黑名单（按 vo+hwdec 组合）强制软解。
         *
         * @param vo 本次要应用的视频输出。崩溃黑名单只针对上次真正崩溃的那一组 vo+hwdec，
         *           旧 auto-copy 崩溃不会继续挡住新的 mediacodec_embed 直写路径。
         */
        fun sanitizeHwdec(hwdec: String, vo: String? = null): String {
            if (hwdec == "no") return hwdec
            if (sessionHwdecOverride != null) return sessionHwdecOverride!!
            // arm32 TV：copy-back 类 hwdec（含按频道保存的旧值）统一纠正为 mediacodec 直写
            val requested = try {
                UserPrefs.getInstance().normalizeHwdecForDevice(hwdec)
            } catch (_: Throwable) {
                hwdec
            }
            // 设备黑名单：上次会话该 vo+hwdec 组合异常退出（native 崩溃）后本进程强制软解。
            // 覆盖按频道保存的 hwdec（频道设置不走 PlayerSettingsStore），
            // 避免历史出问题的车机因设备判定不成立而再次走到硬解 teardown 崩溃路径。
            // 用户显式选择硬解时允许越过黑名单（见 confirmHardwareDecodeByUser）。
            val blacklisted = try {
                UserPrefs.getInstance().isHwdecComboBlacklisted(vo ?: "", requested)
            } catch (e: Exception) {
                false
            }
            return when {
                blacklisted && !userForcedHardwareDecode -> {
                    Log.w(TAG, "hwdec: combo ${vo ?: "?"}+$requested in crash blacklist -> force software decode")
                    "no"
                }
                isHoudiniTranslation() -> {
                    Log.w(TAG, "hwdec: houdini=true -> force software decode (translation layer SIGSEGV)")
                    "no"
                }
                else -> requested
            }
        }
    }

    /**
     * 强制重置 mpv 核心状态（不终止核心）。
     *
     * 用于连续超时换源场景：当 stop 命令无法清除卡死的 demuxer 时，
     * 通过 stop + playlist-clear + vo 重置来强制清除内部状态。
     *
     * 关键变更：不再发送 quit 命令！
     * 原实现发送 quit 终止 mpv 核心，然后尝试通过 ensureInstanceAlive() 重建。
     * 但 keep-alive 策略下 native 句柄无法被 destroy()（会 SIGSEGV），
     * 而 MPVLib.create() 检测到句柄已存在会拒绝创建（"mpv is already initialized"），
     * 导致 init() 在已终止的句柄上执行 → native 崩溃。
     *
     * 配合 idle=yes，mpv 核心永不自动关闭，forceRecreate 只需重置状态而非重建核心。
     * 卡死的 demuxer 由 stop 强制中断（mpv 这版没有 demuxer-read-timeout 可依赖）。
     */
    override fun forceRecreate() = delegate.forceRecreate()
}
