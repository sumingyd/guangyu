package com.iptv.scanner.editor.pro.player

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.view.Surface
import android.view.WindowManager
import com.iptv.scanner.editor.pro.data.UserPrefs

/**
 * 自动帧率：让屏幕刷新率跟随片源帧率（50Hz 内容落在 50Hz 模式下，消除 3:2 抖动）。
 *
 * 两条路径：
 * - API 30+：`Surface.setFrameRate()`，由系统合成器按内容帧率选 mode，不需要应用切窗口；
 * - 老设备：窗口级 `preferredDisplayModeId` 切到刷新率匹配的 display mode。
 *
 * 默认关闭（直播/点播各一个开关）：切 display mode 会让 HDMI 重新握手，
 * 个别电视/功放会黑屏一下，只有用户明确需要时才打开。
 *
 * 开启后会记录「切模式 → 画面重新出帧」的耗时（握手黑屏时长），便于用户反馈与排障。
 */
object AutoFrameRateController {

    private const val TAG = "AutoFrameRate"

    /** 面板刷新率与内容帧率允许的匹配误差（50.00 与 49.98 视为同一档） */
    private const val RATE_MATCH_TOLERANCE = 0.02

    /** 握手黑屏探测的最长观察窗口 */
    private const val BLACKOUT_PROBE_TIMEOUT_MS = 5_000L

    private val mainHandler = Handler(Looper.getMainLooper())

    /** 当前内容是否直播（true=直播，false=回看/时移/本地文件），由 AppViewModel 同步 */
    @Volatile
    var liveContent: Boolean = true

    private var lastSurfaceRate = Float.NaN
    private var lastAppliedModeId = -1
    private var blackoutProbeActive = false

    /**
     * 按当前内容帧率应用自动帧率。
     *
     * @param surface mpv 渲染用的 Surface（API 30+ 路径用）
     * @param context 用于向上找 Activity 窗口（老设备 display mode 路径用）
     * @param fpsHz 内容帧率（mpv container-fps），<=0 视为未知，不做任何切换
     * @param frameProbe 用于测量握手黑屏的帧号探针（mpv estimated-frame-number）
     */
    fun apply(
        surface: Surface?,
        context: Context?,
        fpsHz: Double,
        frameProbe: (() -> Int)? = null,
    ) {
        if (fpsHz.isNaN() || fpsHz <= 0.0 || fpsHz > 240.0) return
        val enabled = isEnabledForCurrentContent()
        if (!enabled) {
            reset(surface, context)
            return
        }
        val rate = fpsHz.toFloat()

        if (Build.VERSION.SDK_INT >= 31 && surface != null) {
            if (!lastSurfaceRate.isNaN() && kotlin.math.abs(lastSurfaceRate - rate) < RATE_MATCH_TOLERANCE) return
            try {
                // ALWAYS：即使面板需要重新握手也要切到内容帧率（用户已显式开启）
                surface.setFrameRate(
                    rate,
                    Surface.FRAME_RATE_COMPATIBILITY_FIXED_SOURCE,
                    Surface.CHANGE_FRAME_RATE_ALWAYS,
                )
                lastSurfaceRate = rate
                Log.i(TAG, "Surface.setFrameRate($rate, FIXED_SOURCE, ALWAYS) ok (live=$liveContent)")
            } catch (e: Throwable) {
                Log.w(TAG, "Surface.setFrameRate($rate) failed: ${e.message}")
            }
            return
        }
        if (Build.VERSION.SDK_INT >= 30 && surface != null) {
            if (!lastSurfaceRate.isNaN() && kotlin.math.abs(lastSurfaceRate - rate) < RATE_MATCH_TOLERANCE) return
            try {
                surface.setFrameRate(rate, Surface.FRAME_RATE_COMPATIBILITY_FIXED_SOURCE)
                lastSurfaceRate = rate
                Log.i(TAG, "Surface.setFrameRate($rate, FIXED_SOURCE) ok (live=$liveContent)")
            } catch (e: Throwable) {
                Log.w(TAG, "Surface.setFrameRate($rate) failed: ${e.message}")
            }
            return
        }
        // 老设备：窗口级 display mode 切换
        applyDisplayMode(context, rate, frameProbe)
    }

    /** 关闭开关/停止播放时恢复系统默认刷新率选择 */
    fun reset(surface: Surface?, context: Context?) {
        if (Build.VERSION.SDK_INT >= 30 && surface != null && !lastSurfaceRate.isNaN()) {
            try {
                surface.setFrameRate(0f, Surface.FRAME_RATE_COMPATIBILITY_DEFAULT)
                Log.i(TAG, "Surface.clearFrameRate()")
            } catch (_: Throwable) {
            }
        }
        lastSurfaceRate = Float.NaN
        if (lastAppliedModeId != -1) {
            val activity = findActivity(context)
            if (activity != null) {
                mainHandler.post {
                    try {
                        val attrs = activity.window.attributes
                        attrs.preferredDisplayModeId = 0
                        activity.window.attributes = attrs
                        Log.i(TAG, "display mode restored to system default")
                    } catch (e: Throwable) {
                        Log.w(TAG, "restore display mode failed: ${e.message}")
                    }
                }
            }
            lastAppliedModeId = -1
        }
    }

    private fun isEnabledForCurrentContent(): Boolean = try {
        val prefs = UserPrefs.getInstance()
        if (liveContent) prefs.isAutoFrameRateLive() else prefs.isAutoFrameRateVod()
    } catch (_: Throwable) {
        false
    }

    /**
     * 老设备兼容路径：把窗口切到刷新率与内容一致的 display mode。
     *
     * preferredDisplayModeId 会让显示控制器重新配置一次模式（HDMI 会重新握手），
     * 因此这里记录请求时间，并用帧号探针测量画面恢复所需时间。
     */
    private fun applyDisplayMode(context: Context?, targetHz: Float, frameProbe: (() -> Int)?) {
        val activity = findActivity(context) ?: return
        mainHandler.post {
            try {
                val windowManager = activity.windowManager
                // 本分支只在 API 30 以下执行（API 30+ 走 Surface.setFrameRate）：
                // Activity.getDisplay() 是 API 30 才有的方法，Android 8.0/9 上调用会
                // NoSuchMethodError，这里统一用 8.0 起就有的 defaultDisplay。
                @Suppress("DEPRECATION")
                val display = windowManager.defaultDisplay
                val modes = display.supportedModes ?: return@post
                val target = modes
                    .filter { it.refreshRate > 0f && refreshMatchesContent(it.refreshRate, targetHz) }
                    .minByOrNull { kotlin.math.abs(it.refreshRate - targetHz) }
                    ?: run {
                        val closest = modes.minByOrNull { kotlin.math.abs(it.refreshRate - targetHz) }
                        Log.i(
                            TAG,
                            "no matching display mode for ${targetHz}Hz " +
                                "(closest ${closest?.refreshRate}Hz), skip"
                        )
                        return@post
                    }
                // 当前刷新率已经匹配就不切模式：切一次就要重新握手，没必要多黑一次
                if (refreshMatchesContent(display.refreshRate, targetHz)) {
                    Log.i(TAG, "display already at ${display.refreshRate}Hz, skip mode switch")
                    return@post
                }
                val currentModeId = activity.window.attributes.preferredDisplayModeId
                if (currentModeId == target.modeId) return@post
                if (lastAppliedModeId == target.modeId) return@post
                val before = frameProbe?.invoke() ?: -1
                val startedAt = SystemClock.elapsedRealtime()
                val attrs = activity.window.attributes
                attrs.preferredDisplayModeId = target.modeId
                activity.window.attributes = attrs
                lastAppliedModeId = target.modeId
                Log.i(
                    TAG,
                    "display mode -> id=${target.modeId} ${target.physicalWidth}x${target.physicalHeight}" +
                        "@${target.refreshRate}Hz (target ${targetHz}Hz, live=$liveContent)"
                )
                probeBlackout(startedAt, before, frameProbe)
            } catch (e: Throwable) {
                Log.w(TAG, "applyDisplayMode failed: ${e.message}")
            }
        }
    }

    /**
     * 测量握手黑屏：从请求切 mode 到帧号重新增长的时间。
     *
     * 只做日志（用户可在反馈里带上），不改任何播放行为；最多观察 5 秒。
     */
    private fun probeBlackout(startedAt: Long, framesBefore: Int, frameProbe: (() -> Int)?) {
        val probe = frameProbe ?: return
        if (framesBefore < 0 || blackoutProbeActive) return
        blackoutProbeActive = true
        val runnable = object : Runnable {
            override fun run() {
                val now = SystemClock.elapsedRealtime() - startedAt
                val frames = try {
                    probe()
                } catch (_: Throwable) {
                    -1
                }
                if (frames > framesBefore) {
                    blackoutProbeActive = false
                    Log.i(TAG, "mode switch blackout ${now}ms (frames $framesBefore -> $frames)")
                    return
                }
                if (now >= BLACKOUT_PROBE_TIMEOUT_MS) {
                    blackoutProbeActive = false
                    Log.w(TAG, "mode switch blackout >${now}ms (frames $framesBefore -> $frames)")
                    return
                }
                mainHandler.postDelayed(this, 100L)
            }
        }
        mainHandler.postDelayed(runnable, 100L)
    }

    /**
     * 面板刷新率是否适配内容帧率。
     *
     * 允许整数倍：25fps 片源接 50Hz 面板正好 2:2，30fps 接 60Hz 正好 2:2；
     * 24fps 接 60Hz（2.5 倍）不算匹配，因为那正是 3:2 抖动的来源。
     */
    private fun refreshMatchesContent(panelHz: Float, contentHz: Float): Boolean {
        if (contentHz <= 0f) return false
        if (kotlin.math.abs(panelHz - contentHz) <= contentHz * RATE_MATCH_TOLERANCE) return true
        val ratio = panelHz / contentHz
        val rounded = Math.round(ratio)
        return rounded in 2..4 &&
            kotlin.math.abs(ratio - rounded) <= RATE_MATCH_TOLERANCE * rounded
    }

    private fun findActivity(context: Context?): Activity? {        var ctx = context
        while (ctx is ContextWrapper) {
            if (ctx is Activity) return ctx
            ctx = ctx.baseContext
        }
        return null
    }
}
