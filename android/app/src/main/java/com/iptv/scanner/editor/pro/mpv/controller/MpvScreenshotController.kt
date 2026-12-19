package com.iptv.scanner.editor.pro.mpv.controller

import android.graphics.Bitmap
import android.os.SystemClock
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.mpv.mpvMediaTraceFields
import `is`.xyz.mpv.MPVLib
import java.io.File
import java.io.FileOutputStream
import java.util.concurrent.Executors

/** 抓帧结果：用于区分「拿不到帧 / 拿到全黑帧 / 尺寸异常 / 落盘失败」，便于日志定位。 */
enum class ThumbnailResult {
    OK,
    NO_FRAME,
    BLACK_FRAME,
    BAD_SIZE,
    IO_ERROR,
}

/**
 * 截图子控制器：screenshot-to-file 命令封装。
 *
 * MPVLib.command 是同步 JNI 调用，要等 mpv 把整帧编码落盘才返回。4K 帧编 PNG 在
 * mpv worker 线程上要数秒，原先放在主线程会卡在 mp_waiter_wait，触发
 * Input dispatching timed out（ANR），因此命令一律投递到后台单线程执行。
 */
class MpvScreenshotController(private val host: MpvControllerHost) {

    private val worker = Executors.newSingleThreadExecutor { r ->
        Thread(r, "mpv-screenshot").apply { isDaemon = true }
    }

    fun screenshotToFile(path: String, mode: String): Boolean {
        worker.execute { MPVLib.command(arrayOf("screenshot-to-file", path, mode)) }
        return true
    }

    /**
     * 频道卡片缩略图：抓当前帧并直接缩到 [maxDimension]，再编码成 PNG 写盘。
     *
     * 不走 screenshot-to-file，避免把 3840x2160 原图交给 PNG(zlib) 编码器——
     * 4K 单帧编 PNG 在本机要 7~10 秒，缩到 480 后只需几十毫秒。
     * 调用方需在 IO 线程执行（内部是同步的取帧 + 校验 + 编码 + 落盘）。
     *
     * 拿不到帧、拿到全黑帧或尺寸异常时**不写文件**，直接把原因返回给调用方。
     */
    fun saveThumbnail(
        path: String,
        maxDimension: Int,
        debugLabel: String = "",
        switchGen: Long = -1L,
        currentSwitchGen: () -> Long = { -1L },
    ): ThumbnailResult {
        val totalStart = SystemClock.elapsedRealtime()
        TraceLog.event(
            "thumb",
            "grabThumbnail 开始 max=$maxDimension switchGen=$switchGen $debugLabel"
        )
        val grabStart = SystemClock.elapsedRealtime()
        val bitmap: Bitmap? = MPVLib.grabThumbnail(maxDimension)
        val mediaFields = mpvMediaTraceFields()
        TraceLog.event(
            "thumb",
            "grabThumbnail 结束 耗时=${SystemClock.elapsedRealtime() - grabStart}ms " +
                "bitmap=${bitmap?.width ?: 0}x${bitmap?.height ?: 0} max=$maxDimension " +
                "switchGen=$switchGen currentGen=${currentSwitchGen()} " +
                "overlap=${currentSwitchGen() != switchGen} $mediaFields $debugLabel"
        )
        if (bitmap == null) {
            TraceLog.warn(
                "thumb",
                "saveThumbnail 完成 result=${ThumbnailResult.NO_FRAME} " +
                    "总耗时=${SystemClock.elapsedRealtime() - totalStart}ms " +
                    "switchGen=$switchGen currentGen=${currentSwitchGen()} " +
                    "overlap=${currentSwitchGen() != switchGen} $mediaFields $debugLabel"
            )
            return ThumbnailResult.NO_FRAME
        }
        var result = ThumbnailResult.IO_ERROR
        val bitmapSize = "${bitmap.width}x${bitmap.height}"
        try {
            result = when {
                bitmap.width != maxDimension || bitmap.height != maxDimension -> ThumbnailResult.BAD_SIZE
                // VO 刚重建/未接管时 grabThumbnail 会返回一张全黑图，写进去会把频道卡片刷成黑块
                isBlackFrame(bitmap) -> ThumbnailResult.BLACK_FRAME
                else -> {
                    FileOutputStream(path).use { bitmap.compress(Bitmap.CompressFormat.PNG, 80, it) }
                    if (File(path).length() > 0) ThumbnailResult.OK else ThumbnailResult.IO_ERROR
                }
            }
        } catch (_: Exception) {
            File(path).delete()
            result = ThumbnailResult.IO_ERROR
        } finally {
            bitmap.recycle()
            TraceLog.event(
                "thumb",
                "saveThumbnail 完成 result=$result 总耗时=${SystemClock.elapsedRealtime() - totalStart}ms " +
                    "bitmap=$bitmapSize switchGen=$switchGen currentGen=${currentSwitchGen()} " +
                    "overlap=${currentSwitchGen() != switchGen} $mediaFields $debugLabel"
            )
        }
        return result
    }

    /** 缩到 16x16 采样，最大亮度低于阈值即判定为全黑（亮度按 BT.601 加权）。 */
    private fun isBlackFrame(bitmap: Bitmap): Boolean {
        val size = 16
        val sample = Bitmap.createScaledBitmap(bitmap, size, size, false)
        return try {
            val pixels = IntArray(size * size)
            sample.getPixels(pixels, 0, size, 0, 0, size, size)
            var maxLuma = 0
            for (p in pixels) {
                val luma = (((p shr 16) and 0xFF) * 299 +
                    ((p shr 8) and 0xFF) * 587 +
                    (p and 0xFF) * 114) / 1000
                if (luma > maxLuma) maxLuma = luma
            }
            maxLuma < 8
        } finally {
            if (sample !== bitmap) sample.recycle()
        }
    }
}
