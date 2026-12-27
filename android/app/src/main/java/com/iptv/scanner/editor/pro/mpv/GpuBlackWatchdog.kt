package com.iptv.scanner.editor.pro.mpv

import android.graphics.Bitmap
import android.graphics.Rect
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.view.PixelCopy
import android.view.SurfaceView
import android.view.View
import `is`.xyz.mpv.MPVLib

/**
 * vo=gpu 黑帧兜底（手机 Mali-G76 等 GPU 上实测：mpv 在出帧、SurfaceFlinger 呈现也在走，
 * 但整块视频区是黑的）。
 *
 * 判定只看屏幕侧像素：用 PixelCopy 抓 SurfaceView 的**实际内容**。
 * 不能用 mpv 的 screenshot-raw（读的是解码后帧，gpu 渲黑时仍是非黑），
 * 也不能用 vo health check 之类的属性回读（只能证明 VO 配置成功）。
 *
 * 节奏与阈值（抗误伤）：
 * - FILE_LOADED 后先等 1.5s（首帧 + 换台黑场）；
 * - 每 500ms 采一次，连续 6 次（=3s）非黑占比都低于 5% 才判黑；
 * - 每次采样要求：前台有焦点、Surface 有效、未暂停、未缓冲、未 seek、未 EOF、
 *   且 time-pos 仍在前进；任一不满足就跳过本次，不计入连续计数；
 * - 连续 3 次采样确认有画面则本路停止采样，避免长时间空转。
 *
 * 动作（每次会话只做一次，不来回切）：
 * 1. vo=gpu-next：先原地重挂渲染面（detach → attach → vo=null → vo=gpu-next + 重载），
 *    这条路径能修好「VO 建在旧窗口/旧尺寸上」导致的纯黑；
 * 2. vo=gpu → vo=gpu + gpu-dumb-mode=yes（实测该组合能让这台机器恢复画面）；
 * 3. 仍黑或组合不可用 → vo=gpu-next（或再退 gpu + dumb mode）；
 * 4. 每次切换后重新用像素校验，成功/失败都落日志。
 */
internal class GpuBlackWatchdog(private val host: Host) {

    interface Host {
        fun surfaceView(): SurfaceView?

        /** 切到 vo=gpu + gpu-dumb-mode=yes；返回是否已发起（成败由像素校验判定） */
        fun applyGpuDumbMode(): Boolean

        /** 退回 vo=gpu-next；返回是否已发起 */
        fun applyGpuNext(): Boolean

        /** 原地重挂当前 vo 的渲染面（detach → attach → vo=null → vo）并重载；返回是否已发起 */
        fun reattachCurrentVo(): Boolean

        /** 设备/会话是否允许运行（arm32 电视运行中切 vo 会退出进程，不启用） */
        fun canRun(): Boolean
    }

    private enum class Phase { IDLE, SETTLE, SAMPLE, VERIFY, DONE }

    private val handler = Handler(Looper.getMainLooper())

    /** 每次 start/cancel 自增；异步回调据此丢弃过期结果 */
    private var token = 0
    private var phase = Phase.IDLE

    /** 本会话已经触发过切换：不再重复判定/切换 */
    private var doneThisSession = false

    private var blackStreak = 0
    private var healthyStreak = 0
    private var sampleCount = 0
    private var lastPos = Double.NaN

    /** 上次跳过采样的原因：只在原因变化时打一条日志，避免暂停/缓冲期间每秒刷屏 */
    private var lastSkipReason: String? = null

    private var verifyAction = ""
    private var verifyOkStreak = 0
    private var verifyBlackStreak = 0
    private var verifyDeadline = 0L

    /** 启动时的实际 vo（gpu / gpu-next），采样与动作都按它分支 */
    private var startVo = "gpu"

    fun start() {
        if (doneThisSession) return
        if (!host.canRun()) {
            log("skip: host says watchdog disabled on this device")
            return
        }
        val vo = readString("vo")
        if (vo != null && vo != "gpu" && vo != "gpu-next") {
            log("skip: vo=$vo (only vo=gpu / vo=gpu-next)")
            return
        }
        cancelInternal()
        token++
        startVo = vo ?: "gpu"
        phase = Phase.SETTLE
        blackStreak = 0
        healthyStreak = 0
        sampleCount = 0
        lastPos = Double.NaN
        lastSkipReason = null
        val myToken = token
        log("start: vo=$startVo, settle=${SETTLE_MS}ms before sampling")
        handler.postDelayed({
            if (myToken != token) return@postDelayed
            // 稳定期后再读一次实际 vo：只对启动时那条 VO 生效
            val now = readString("vo")
            if (now != startVo) {
                log("stop: vo=$now (launched with $startVo)")
                phase = Phase.IDLE
                return@postDelayed
            }
            phase = Phase.SAMPLE
            sample(myToken, verify = false)
        }, SETTLE_MS)
    }

    fun cancel() {
        cancelInternal()
    }

    private fun cancelInternal() {
        token++
        phase = Phase.IDLE
        handler.removeCallbacksAndMessages(null)
    }

    // -----------------------------------------------------------------
    // 采样
    // -----------------------------------------------------------------

    private fun sample(myToken: Int, verify: Boolean) {
        if (myToken != token) return
        val sv = host.surfaceView()
        if (sv == null || !sv.isAttachedToWindow || !sv.isShown ||
            sv.windowVisibility != View.VISIBLE || !sv.hasWindowFocus()
        ) {
            skipAndReschedule(myToken, verify, "surface/focus unavailable")
            return
        }
        if (!isPlaybackActive()) {
            skipAndReschedule(myToken, verify, "not playing (pause/cache/eof/seek/idle/no-progress)")
            return
        }
        if (!verify && readString("vo") != startVo) {
            log("stop: vo changed to ${readString("vo")} during sampling")
            phase = Phase.IDLE
            return
        }
        val frame = try { sv.holder.surfaceFrame } catch (_: Throwable) { null }
        if (frame == null || frame.width() <= 0 || frame.height() <= 0) {
            skipAndReschedule(myToken, verify, "surface frame unavailable")
            return
        }
        // 只采中间 70%：避开圆角/黑边，尽量落在真实画面区域
        val w = frame.width()
        val h = frame.height()
        val cw = (w * 0.7f).toInt().coerceAtLeast(1)
        val ch = (h * 0.7f).toInt().coerceAtLeast(1)
        val rect = Rect(
            frame.left + (w - cw) / 2,
            frame.top + (h - ch) / 2,
            frame.left + (w + cw) / 2,
            frame.top + (h + ch) / 2
        )
        val bitmap = Bitmap.createBitmap(SAMPLE_W, SAMPLE_H, Bitmap.Config.ARGB_8888)
        try {
            PixelCopy.request(sv, rect, bitmap, { result ->
                if (myToken != token) {
                    bitmap.recycle()
                    return@request
                }
                if (result != PixelCopy.SUCCESS) {
                    bitmap.recycle()
                    log("pixelcopy failed: result=$result")
                    skipAndReschedule(myToken, verify, "pixelcopy error")
                    return@request
                }
                val stats = analyze(bitmap)
                bitmap.recycle()
                onStats(myToken, stats, verify)
            }, handler)
        } catch (e: Throwable) {
            bitmap.recycle()
            log("pixelcopy exception: ${e.message}")
            skipAndReschedule(myToken, verify, "pixelcopy exception")
        }
    }

    private fun onStats(myToken: Int, stats: Stats, verify: Boolean) {
        if (myToken != token) return
        val pos = readDouble("time-pos")
        if (verify) {
            sampleCount++
            log(
                "verify[$verifyAction] sample=$sampleCount nonblack=${pct(stats.nonBlack)} " +
                    "meanLuma=${fmt(stats.meanLuma)} colorful=${pct(stats.colorful)} pos=${fmt(pos)}"
            )
            if (stats.nonBlack >= BLACK_RATIO) {
                verifyOkStreak++
                verifyBlackStreak = 0
                if (verifyOkStreak >= VERIFY_OK_STREAK) {
                    log("verify OK: $verifyAction recovered picture (nonblack>=$THRESHOLD_DESC)")
                    finish()
                    return
                }
            } else {
                verifyBlackStreak++
                verifyOkStreak = 0
            }
            if (verifyBlackStreak >= VERIFY_BLACK_LIMIT) {
                failVerify(myToken)
                return
            }
            handler.postDelayed({ sample(myToken, verify = true) }, SAMPLE_INTERVAL_MS)
            return
        }

        val isBlack = stats.nonBlack < BLACK_RATIO &&
            stats.colorful < COLORFUL_RATIO &&
            stats.meanLuma < MEAN_LUMA_MAX
        lastSkipReason = null
        sampleCount++
        log(
            "sample=$sampleCount vo=$startVo black=$isBlack nonblack=${pct(stats.nonBlack)} " +
                "meanLuma=${fmt(stats.meanLuma)} colorful=${pct(stats.colorful)} pos=${fmt(pos)} " +
                "streak=$blackStreak/$BLACK_STREAK"
        )
        if (isBlack) {
            blackStreak++
            healthyStreak = 0
            if (blackStreak >= BLACK_STREAK) {
                trigger(myToken, stats)
                return
            }
        } else {
            blackStreak = 0
            healthyStreak++
            if (healthyStreak >= HEALTHY_STREAK) {
                log("healthy: $healthyStreak consecutive non-black samples, stop sampling this source")
                phase = Phase.IDLE
                return
            }
        }
        handler.postDelayed({ sample(myToken, verify = false) }, SAMPLE_INTERVAL_MS)
    }

    // -----------------------------------------------------------------
    // 动作
    // -----------------------------------------------------------------

    private fun trigger(myToken: Int, stats: Stats) {
        doneThisSession = true
        phase = Phase.VERIFY
        sampleCount = 0
        // gpu-next 没有 dumb-mode：先原地重挂渲染面（修「VO 建在旧窗口/旧尺寸上」的纯黑），
        // gpu 仍走原来验证过的 dumb-mode 组合。
        val action = if (startVo == "gpu-next") "reattach-vo" else "gpu-dumb-mode"
        log(
            "TRIGGER: vo=$startVo black=${blackStreak}/${BLACK_STREAK} " +
                "(nonblack=${pct(stats.nonBlack)}<5%, meanLuma=${fmt(stats.meanLuma)}<12, " +
                "colorful=${pct(stats.colorful)}<2%) -> action=$action"
        )
        if (startVo == "gpu-next") {
            val applied = try { host.reattachCurrentVo() } catch (e: Throwable) {
                log("reattachCurrentVo failed: ${e.message}")
                false
            }
            if (!applied) {
                log("reattach unavailable, fallback to gpu + dumb-mode")
                switchToGpuDumbMode(myToken)
                return
            }
            beginVerify(myToken, "reattach-vo")
            return
        }
        val applied = try { host.applyGpuDumbMode() } catch (e: Throwable) {
            log("applyGpuDumbMode failed: ${e.message}")
            false
        }
        if (!applied) {
            log("gpu-dumb-mode unavailable, fallback to gpu-next")
            switchToGpuNext(myToken)
            return
        }
        beginVerify(myToken, "gpu-dumb-mode")
    }

    private fun beginVerify(myToken: Int, action: String) {
        phase = Phase.VERIFY
        verifyAction = action
        verifyOkStreak = 0
        verifyBlackStreak = 0
        sampleCount = 0
        verifyDeadline = SystemClock.elapsedRealtime() + VERIFY_TIMEOUT_MS
        val delay = maxOf(VERIFY_SETTLE_MS, 0L)
        log("verify scheduled: action=$action, settle=${delay}ms, timeout=${VERIFY_TIMEOUT_MS}ms")
        handler.postDelayed({ sample(myToken, verify = true) }, delay)
    }

    private fun failVerify(myToken: Int) {
        when (verifyAction) {
            "gpu-dumb-mode" -> {
                log("verify FAILED: still black after gpu-dumb-mode")
                switchToGpuNext(myToken)
            }
            "reattach-vo" -> {
                log("verify FAILED: still black after reattach-vo")
                switchToGpuDumbMode(myToken)
            }
            else -> {
                log("verify FAILED: still black after $verifyAction, no more fallback")
                finish()
            }
        }
    }

    /** 退到 vo=gpu + gpu-dumb-mode=yes（这台 Mali 机器上实测能恢复画面的组合） */
    private fun switchToGpuDumbMode(myToken: Int) {
        val applied = try { host.applyGpuDumbMode() } catch (e: Throwable) {
            log("applyGpuDumbMode failed: ${e.message}")
            false
        }
        if (!applied) {
            log("gpu-dumb-mode unavailable, give up")
            finish()
            return
        }
        beginVerify(myToken, "gpu-dumb-mode")
    }

    private fun switchToGpuNext(myToken: Int) {
        val applied = try { host.applyGpuNext() } catch (e: Throwable) {
            log("applyGpuNext failed: ${e.message}")
            false
        }
        if (!applied) {
            log("gpu-next switch unavailable, give up")
            finish()
            return
        }
        beginVerify(myToken, "gpu-next")
    }

    private fun skipAndReschedule(myToken: Int, verify: Boolean, reason: String) {
        if (myToken != token) return
        if (verify) {
            if (SystemClock.elapsedRealtime() > verifyDeadline) {
                log("verify aborted: $reason")
                finish()
                return
            }
            handler.postDelayed({ sample(myToken, verify = true) }, SAMPLE_INTERVAL_MS)
            return
        }
        blackStreak = 0
        // 判定阶段遇到暂停/缓冲：不计数，继续等状态恢复；暂停久了也只是低频轮询
        if (reason != lastSkipReason) {
            lastSkipReason = reason
            log("skip sample: $reason (not counted as black)")
        }
        handler.postDelayed({ sample(myToken, verify = false) }, GUARD_RETRY_MS)
    }

    private fun finish() {
        phase = Phase.DONE
        handler.removeCallbacksAndMessages(null)
    }

    // -----------------------------------------------------------------
    // 状态读取/像素分析
    // -----------------------------------------------------------------

    private fun isPlaybackActive(): Boolean {
        fun flag(name: String): Boolean = try {
            MPVLib.getPropertyBoolean(name) == true
        } catch (_: Throwable) {
            false
        }
        if (flag("pause") || flag("paused-for-cache") || flag("eof-reached") ||
            flag("seeking") || flag("idle-active")
        ) return false
        if (try { MPVLib.getPropertyBoolean("vo-configured") != true } catch (_: Throwable) { true }) {
            return false
        }
        val pos = readDouble("time-pos") ?: return false
        if (pos <= 0.0) return false
        val advanced = !lastPos.isNaN() && pos > lastPos + 0.05
        lastPos = pos
        return advanced
    }

    private fun readString(name: String): String? = try {
        MPVLib.getPropertyString(name)
    } catch (_: Throwable) {
        null
    }

    private fun readDouble(name: String): Double? = try {
        MPVLib.getPropertyDouble(name)
    } catch (_: Throwable) {
        null
    }

    private data class Stats(val nonBlack: Double, val colorful: Double, val meanLuma: Double)

    private fun analyze(bitmap: Bitmap): Stats {
        val w = bitmap.width
        val h = bitmap.height
        val pixels = IntArray(w * h)
        bitmap.getPixels(pixels, 0, w, 0, 0, w, h)
        var nonBlack = 0
        var colorful = 0
        var lumaSum = 0.0
        for (p in pixels) {
            val r = (p shr 16) and 0xFF
            val g = (p shr 8) and 0xFF
            val b = p and 0xFF
            val luma = 0.299 * r + 0.587 * g + 0.114 * b
            lumaSum += luma
            if (luma > 24.0) nonBlack++
            val max = maxOf(r, maxOf(g, b))
            val min = minOf(r, minOf(g, b))
            if (max - min > 18) colorful++
        }
        val total = pixels.size.toDouble()
        return Stats(nonBlack / total, colorful / total, lumaSum / total)
    }

    private fun pct(v: Double): String = String.format("%.1f%%", v * 100)

    private fun fmt(v: Double?): String = if (v == null || v.isNaN()) "n/a" else String.format("%.2f", v)

    private fun log(msg: String) {
        Log.i(TAG, msg)
    }

    companion object {
        private const val TAG = "GpuBlackWatchdog"

        private const val SAMPLE_W = 96
        private const val SAMPLE_H = 54
        private const val SAMPLE_INTERVAL_MS = 500L
        private const val GUARD_RETRY_MS = 1000L
        private const val SETTLE_MS = 1500L
        private const val HEALTHY_STREAK = 3

        /** 连续 6 次 × 500ms = 3s 纯黑；短于换台黑场，长于单帧异常 */
        private const val BLACK_STREAK = 6
        private const val BLACK_RATIO = 0.05
        private const val COLORFUL_RATIO = 0.02
        private const val MEAN_LUMA_MAX = 12.0

        private const val VERIFY_SETTLE_MS = 2000L
        private const val VERIFY_OK_STREAK = 2
        private const val VERIFY_BLACK_LIMIT = 3
        private const val VERIFY_TIMEOUT_MS = 8000L

        private const val THRESHOLD_DESC = "5%"
    }
}
