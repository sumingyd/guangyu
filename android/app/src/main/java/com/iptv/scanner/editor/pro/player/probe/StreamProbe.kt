package com.iptv.scanner.editor.pro.player.probe

import android.graphics.Bitmap
import android.media.Image
import android.media.ImageReader
import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMetadataRetriever
import android.os.SystemClock
import android.util.Log
import com.iptv.scanner.editor.pro.diagnostics.FccSessionTrace
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.ui.ScanCancelRegistry
import com.iptv.scanner.editor.pro.ui.formatBitrateCompact
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import java.io.IOException
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference
import javax.net.ssl.SSLException
import kotlin.math.max
import kotlin.math.roundToInt

/**
 * 探针结论。关键是**把「连不上」和「连上但无媒体」分开**：
 * 前者是网络/地址问题，后者是地址活着但没有可播的流（空 TS、鉴权页、HTML 错误页等）。
 */
enum class ProbeOutcome {
    /** 拿到轨道信息；[StreamProbeResult.frame] 可能为空（纯音频源、解码失败退化为无帧） */
    OK,

    /** 连上了、也读到了容器，但没有音频/视频轨道 */
    NO_MEDIA,

    /** 连不上：DNS/拒连/TLS/HTTP 错误 */
    UNREACHABLE,

    /** 建连或读取超时 */
    TIMEOUT,

    /** 该协议本探针不支持（udp/rtp 等无连接协议） */
    UNSUPPORTED,

    /** 调用方取消（播放会话抢占、任务取消） */
    CANCELLED,
}

/**
 * 一次探针的完整结果：首帧 + 元数据 + 耗时。
 *
 * 字段口径与播放页徽章一致（分辨率分档、码率紧凑写法），扫描结果与列表徽章共用同一份数据，
 * 避免「扫描说 1080P、列表说 720P」这种两套判据。
 */
data class StreamProbeResult(
    val url: String,
    val outcome: ProbeOutcome,
    val width: Int = 0,
    val height: Int = 0,
    val frameRate: Float = 0f,
    val videoCodec: String = "",
    val audioCodec: String = "",
    val sampleRate: Int = 0,
    val audioChannels: Int = 0,
    val bitrate: Long = 0L,
    val container: String = "",
    /** 建连到拿到轨道信息的耗时（替代原先 HEAD 探测的延迟） */
    val connectMs: Long = 0L,
    /** 建连到解出首帧的耗时；未取帧为 0 */
    val firstFrameMs: Long = 0L,
    val frame: Bitmap? = null,
    val degraded: Boolean = false,
    val error: String = "",
) {
    val ok: Boolean get() = outcome == ProbeOutcome.OK

    /** 有视频轨（决定这条频道该不该有预览图） */
    val hasVideo: Boolean get() = width > 0 && height > 0

    fun resolutionLabel(): String? = when {
        width <= 0 || height <= 0 -> null
        width >= 3800 -> "4K"
        width >= 1900 -> "1080P"
        width >= 1200 -> "720P"
        else -> "${height}P"
    }

    fun codecLabel(): String = when {
        videoCodec.contains("hevc") || videoCodec.contains("h265") -> "H.265"
        videoCodec.contains("avc") || videoCodec.contains("h264") -> "H.264"
        videoCodec.contains("av01") || videoCodec.contains("av1") -> "AV1"
        videoCodec.contains("mp4v") -> "MPEG-4"
        videoCodec.contains("mpeg2") -> "MPEG-2"
        videoCodec.isEmpty() -> ""
        else -> videoCodec.substringAfter('/').uppercase()
    }

    /**
     * 列表徽章串（与改造前同一套书写口径，只是数据来源从 MMR 换成探针）。
     * 编码与音频参数不进徽章：徽章位宽有限，编码在扫描结果与信息弹窗里展示。
     */
    fun mediaInfoBadges(): String {
        if (outcome != ProbeOutcome.OK) return ""
        val parts = mutableListOf<String>()
        resolutionLabel()?.let { parts.add(it) }
        if (container.isNotEmpty()) parts.add(container)
        if (frameRate > 0f) parts.add("${frameRate.roundToInt()}FPS")
        if (bitrate > 0) parts.add(formatBitrateCompact(bitrate))
        val proto = url.substringBefore("://").lowercase()
        when (proto) {
            "http" -> parts.add("HTTP")
            "https" -> parts.add("HTTPS")
            "rtsp" -> parts.add("RTSP")
            "udp" -> parts.add("UDP")
            "rtp" -> parts.add("RTP")
        }
        return parts.joinToString(" ")
    }

    /**
     * 媒体摘要：`1080P 50FPS H.264 AAC 2ch/48kHz`。
     *
     * 与 Python 契约 `media_summary` 同一口径（同一套分档、编码标签与音频写法），
     * 扫描结果、信息弹窗与桌面端显示的是同一句话。
     */
    fun mediaSummary(): String {
        if (outcome != ProbeOutcome.OK) return ""
        val parts = mutableListOf<String>()
        resolutionLabel()?.let { parts.add(it) }
        if (frameRate > 0f) parts.add("${frameRate.roundToInt()}FPS")
        codecLabel().takeIf { it.isNotEmpty() }?.let { parts.add(it) }
        audioCodecLabel().takeIf { it.isNotEmpty() }?.let { label ->
            parts.add(
                if (audioChannels > 0 && sampleRate > 0) {
                    "$label ${audioChannels}ch/${sampleRate / 1000}kHz"
                } else {
                    label
                }
            )
        }
        return parts.joinToString(" ")
    }

    /** 音频编码标签（MIME → AAC / AC-3 …），与 Python `codec_label` 一致 */
    fun audioCodecLabel(): String {
        val mime = audioCodec.lowercase()
        return when {
            mime.contains("eac3") -> "E-AC-3"
            mime.contains("ac3") -> "AC-3"
            // 安卓的 AAC MIME 是 audio/mp4a-latm
            mime.contains("aac") || mime.contains("mp4a") || mime.contains("latm") -> "AAC"
            mime.contains("opus") -> "Opus"
            mime.contains("mp3") || mime.contains("mpeg") -> "MP3"
            mime.isEmpty() -> ""
            else -> mime.substringAfter('/').uppercase()
        }
    }
}

/**
 * 安卓端「离屏探针」：**不占播放器 surface、不碰 mpv 单例**，一条连接同时产出首帧与元数据。
 *
 * 为什么不是 mpv 探针（与 APTV 的 nativeCreateProbe 对照后的结论）：
 * 本仓库的 `libplayer.so` 是预编译产物，源码不在仓库里，导出的 JNI 入口只有
 * `create/init/destroy/attachSurface/detachSurface/command/…Property/grabThumbnail/observeProperty`
 * （见 `llvm-nm -D` 结果），并且 `mpv_MPVLib` 是进程内**单个**全局 mpv 句柄，
 * `grabThumbnail` 用的是 `mpv_command_node("screenshot-raw")`，读的是当前播放实例的
 * 视频链当前帧。也就是说：
 *   1) 没有 `nativeCreateProbe` 之类的多实例入口，造不出独立探针实例；
 *   2) 唯一的实例就是播放器本身，拿它做扫描等于打断播放，且必须等 VO 出图（换台黑窗期拿不到帧）。
 * 因此 mpv 侧只能服务「当前正在播放的频道」（仍走 [com.iptv.scanner.editor.pro.mpv.controller.MpvScreenshotController]），
 * 批量预览图与扫描改用这里的系统解封装 + 解码路径。
 *
 * 实现要点：
 * 1. [MediaExtractor] 打开一次 URL（**一条连接**）：轨道格式直接给出宽高、帧率、编码、
 *    码率、采样率、声道，用于扫描判据与列表徽章；
 * 2. 需要首帧时在同一条连接上继续用 [MediaCodec] 解一帧到 [ImageReader]，按目标长边
 *    直接采样成 ARGB，避免整帧 ARGB 分配；
 * 3. 个别设备/流上 `MediaCodec -> ImageReader` 组合会失败（configure 抛错或始终不出图），
 *    此时才回退 [MediaMetadataRetriever] 单独取帧——这是**失败路径**，正常路径不会多开连接；
 * 4. 全局并发上限 [ProbeRuntime.MAX_CONCURRENCY]（2），播放会话期间降级为只取元数据；
 * 5. WebP 编码不在这里做（位图交回调用方，编码必须在 IO 线程完成）。
 */
object StreamProbe {

    private const val TAG = "probe"
    private const val DEFAULT_TIMEOUT_MS = 12_000L
    private const val FRAME_WAIT_MS = 1_800L
    private const val LOOP_SLICE_US = 4_000

    /** 全局并发闸门：探针 = 一条真实媒体连接，上限必须低（历史坑：并发抢 FCC 单播配额） */
    private val permits = Semaphore(ProbeRuntime.MAX_CONCURRENCY)

    /** 播放会话期间额外收紧到 1：降级而不是放开 */
    private val playbackGate = Semaphore(1)

    suspend fun probe(
        url: String,
        maxEdge: Int = 480,
        wantFrame: Boolean = true,
        timeoutMs: Long = DEFAULT_TIMEOUT_MS,
        source: String = "probe",
        headers: Map<String, String> = emptyMap(),
    ): StreamProbeResult {
        if (url.isBlank()) {
            return StreamProbeResult(url, ProbeOutcome.UNSUPPORTED, error = "空地址")
        }
        val degraded = ProbeRuntime.playbackActive
        // 降级只作用于「取帧」；元数据探测仍然串行排队，不会因为播放而放开并发
        val grabFrame = wantFrame && ProbeRuntime.allowFrameGrab()
        return permits.withPermit {
            // 播放会话期间再串一层单槽：并发从 2 降到 1，不与播放器抢带宽
            if (degraded) playbackGate.withPermit { execute(url, maxEdge, grabFrame, timeoutMs, source, headers, degraded) }
            else execute(url, maxEdge, grabFrame, timeoutMs, source, headers, degraded)
        }
    }

    private suspend fun execute(
        url: String,
        maxEdge: Int,
        wantFrame: Boolean,
        timeoutMs: Long,
        source: String,
        headers: Map<String, String>,
        degraded: Boolean,
    ): StreamProbeResult = withContext(Dispatchers.IO) {
        val started = SystemClock.elapsedRealtime()
        val raw = try {
            runProbe(url, maxEdge, wantFrame, timeoutMs, source, headers)
        } catch (t: Throwable) {
            Log.w(TAG, "probe 异常 url=${TraceLog.redactUrl(url)}: ${t.javaClass.simpleName} ${t.message}")
            StreamProbeResult(url, classify(t), error = t.toString())
        }
        val result = raw.copy(degraded = degraded)
        TraceLog.event(
            TAG,
            "探测完成 outcome=${result.outcome} ${result.width}x${result.height} " +
                "fps=${result.frameRate} codec=${result.videoCodec} bitrate=${result.bitrate} " +
                "audio=${result.audioCodec}/${result.sampleRate}/${result.audioChannels} " +
                "connect=${result.connectMs}ms frame=${result.firstFrameMs}ms " +
                "frameBitmap=${result.frame != null} degraded=$degraded " +
                "总耗时=${SystemClock.elapsedRealtime() - started}ms",
            url
        )
        result
    }

    private fun runProbe(
        url: String,
        maxEdge: Int,
        wantFrame: Boolean,
        timeoutMs: Long,
        source: String,
        headers: Map<String, String>,
    ): StreamProbeResult {
        val t0 = SystemClock.elapsedRealtime()
        val extractor = MediaExtractor()
        val codecRef = AtomicReference<MediaCodec?>(null)
        val finished = AtomicBoolean(false)
        val timedOut = AtomicBoolean(false)
        val watchdog = startWatchdog(timeoutMs, finished, timedOut, extractor, codecRef)
        // 登记在跑连接：播放会话开始时 PlaybackScanGate.abortAll() 会立刻 release，
        // 而不是等这条探针自然跑完（与改造前的 MMR 登记同一语义）
        ScanCancelRegistry.register(extractor) { runCatching { extractor.release() } }
        FccSessionTrace.open(source, url)
        try {
            try {
                extractor.setDataSource(url, headers)
            } catch (t: Throwable) {
                val outcome = if (timedOut.get()) ProbeOutcome.TIMEOUT else classify(t)
                return StreamProbeResult(url, outcome, error = describe(t))
            }
            val connectMs = SystemClock.elapsedRealtime() - t0

            var videoIndex = -1
            var audioIndex = -1
            var videoFormat: MediaFormat? = null
            var audioFormat: MediaFormat? = null
            val trackCount = try {
                extractor.trackCount
            } catch (t: Throwable) {
                return StreamProbeResult(url, classify(t), connectMs = connectMs, error = describe(t))
            }
            for (i in 0 until trackCount) {
                val fmt = try {
                    extractor.getTrackFormat(i)
                } catch (_: Throwable) {
                    continue
                }
                val mime = fmt.stringOrNull(MediaFormat.KEY_MIME) ?: continue
                when {
                    mime.startsWith("video/") && videoIndex < 0 -> {
                        videoIndex = i
                        videoFormat = fmt
                    }
                    mime.startsWith("audio/") && audioIndex < 0 -> {
                        audioIndex = i
                        audioFormat = fmt
                    }
                }
            }

            if (videoIndex < 0 && audioIndex < 0) {
                // 连上了、容器也读了，但没有可播轨道：空流 / 鉴权页 / HTML 错误页
                return StreamProbeResult(
                    url, ProbeOutcome.NO_MEDIA, container = containerLabel(null, url),
                    connectMs = connectMs, error = "无音频/视频轨道（tracks=$trackCount）"
                )
            }

            val width = videoFormat?.intOrNull(MediaFormat.KEY_WIDTH) ?: 0
            val height = videoFormat?.intOrNull(MediaFormat.KEY_HEIGHT) ?: 0
            val fps = videoFormat?.floatOrNull(MediaFormat.KEY_FRAME_RATE)
                ?: videoFormat?.floatOrNull(KEY_FRAME_RATE_FLOAT) ?: 0f
            val videoBitrate = videoFormat?.longOrNull(MediaFormat.KEY_BIT_RATE) ?: 0L
            val audioBitrate = audioFormat?.longOrNull(MediaFormat.KEY_BIT_RATE) ?: 0L
            val bitrate = if (videoBitrate > 0) videoBitrate else audioBitrate

            var result = StreamProbeResult(
                url = url,
                outcome = ProbeOutcome.OK,
                width = width,
                height = height,
                frameRate = fps,
                videoCodec = videoFormat?.stringOrNull(MediaFormat.KEY_MIME).orEmpty(),
                audioCodec = audioFormat?.stringOrNull(MediaFormat.KEY_MIME).orEmpty(),
                sampleRate = audioFormat?.intOrNull(MediaFormat.KEY_SAMPLE_RATE) ?: 0,
                audioChannels = audioFormat?.intOrNull(MediaFormat.KEY_CHANNEL_COUNT) ?: 0,
                bitrate = bitrate,
                container = containerLabel(videoFormat?.stringOrNull(MediaFormat.KEY_MIME), url),
                connectMs = connectMs,
            )

            if (!wantFrame || videoIndex < 0 || videoFormat == null) return result

            val frameStart = SystemClock.elapsedRealtime()
            val bitmap = try {
                decodeFirstFrame(
                    extractor = extractor,
                    trackIndex = videoIndex,
                    format = videoFormat,
                    maxEdge = maxEdge,
                    deadline = frameStart + minOf(FRAME_WAIT_MS, timeoutMs),
                    codecRef = codecRef,
                )
            } catch (t: Throwable) {
                Log.d(TAG, "MediaCodec 取帧失败，改用 MMR 兜底: ${t.javaClass.simpleName} ${t.message}")
                null
            }
            val frame = bitmap ?: fallbackFrame(url, maxEdge)
            if (frame != null) {
                result = result.copy(frame = frame, firstFrameMs = SystemClock.elapsedRealtime() - frameStart)
            }
            return result
        } finally {
            finished.set(true)
            watchdog.interrupt()
            ScanCancelRegistry.unregister(extractor)
            runCatching { extractor.release() }
            codecRef.get()?.let { codec ->
                runCatching { codec.stop() }
                runCatching { codec.release() }
            }
            FccSessionTrace.close(source, url)
        }
    }

    /**
     * 在同一条 extractor 连接上解出首帧。
     *
     * 输出到 [ImageReader] 后按目标长边**采样**成 ARGB：1080P 一帧整转 ARGB 要 8MB 分配 +
     * 2M 次循环，采样到 480 长边只有 13 万次，几十毫秒内完成，也不会在低内存设备上抖动。
     */
    private fun decodeFirstFrame(
        extractor: MediaExtractor,
        trackIndex: Int,
        format: MediaFormat,
        maxEdge: Int,
        deadline: Long,
        codecRef: AtomicReference<MediaCodec?>,
    ): Bitmap? {
        val mime = format.stringOrNull(MediaFormat.KEY_MIME) ?: return null
        val cropWidth = format.intOrNull(MediaFormat.KEY_WIDTH) ?: return null
        val cropHeight = format.intOrNull(MediaFormat.KEY_HEIGHT) ?: return null
        if (cropWidth <= 0 || cropHeight <= 0) return null

        val reader = ImageReader.newInstance(cropWidth, cropHeight, android.graphics.ImageFormat.YUV_420_888, 2)
        var codec: MediaCodec? = null
        try {
            codec = MediaCodec.createDecoderByType(mime)
            codecRef.set(codec)
            format.setInteger(MediaFormat.KEY_CROP_LEFT, 0)
            format.setInteger(MediaFormat.KEY_CROP_TOP, 0)
            format.setInteger(MediaFormat.KEY_CROP_RIGHT, cropWidth - 1)
            format.setInteger(MediaFormat.KEY_CROP_BOTTOM, cropHeight - 1)
            codec.configure(format, reader.surface, null, 0)
            codec.start()
            extractor.selectTrack(trackIndex)

            val info = MediaCodec.BufferInfo()
            var inputEos = false
            while (SystemClock.elapsedRealtime() < deadline) {
                if (!inputEos) {
                    val inIndex = codec.dequeueInputBuffer(LOOP_SLICE_US.toLong())
                    if (inIndex >= 0) {
                        val buffer = codec.getInputBuffer(inIndex)
                        val size = if (buffer == null) -1 else extractor.readSampleData(buffer, 0)
                        if (size < 0) {
                            codec.queueInputBuffer(
                                inIndex, 0, 0, 0,
                                MediaCodec.BUFFER_FLAG_END_OF_STREAM
                            )
                            inputEos = true
                        } else {
                            codec.queueInputBuffer(inIndex, 0, size, extractor.sampleTime, 0)
                            extractor.advance()
                        }
                    }
                }
                when (val outIndex = codec.dequeueOutputBuffer(info, LOOP_SLICE_US.toLong())) {
                    MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> Unit
                    MediaCodec.INFO_TRY_AGAIN_LATER -> Unit
                    MediaCodec.INFO_OUTPUT_BUFFERS_CHANGED -> Unit
                    else -> {
                        if (outIndex >= 0) {
                            // 首帧可能 `size == 0`（部分解码器只写 surface），因此一律释放渲染
                            codec.releaseOutputBuffer(outIndex, true)
                            val image = acquireImage(reader, deadline)
                            if (image != null) {
                                return image.use { imageToBitmap(it, maxEdge) }
                            }
                            if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) break
                        }
                    }
                }
                if (inputEos) {
                    val image = acquireImage(reader, minOf(deadline, SystemClock.elapsedRealtime() + 250))
                    if (image != null) return image.use { imageToBitmap(it, maxEdge) }
                }
            }
            return null
        } finally {
            codecRef.set(null)
            runCatching { codec?.stop() }
            runCatching { codec?.release() }
            runCatching { reader.close() }
        }
    }

    private fun acquireImage(reader: ImageReader, deadline: Long): Image? {
        while (SystemClock.elapsedRealtime() < deadline) {
            val image = try {
                reader.acquireLatestImage()
            } catch (_: Throwable) {
                null
            }
            if (image != null) return image
            try {
                Thread.sleep(6)
            } catch (_: InterruptedException) {
                return null
            }
        }
        return null
    }

    /** YUV_420_888 → ARGB，按 [maxEdge] 直接采样，不做整帧转换。 */
    private fun imageToBitmap(image: Image, maxEdge: Int): Bitmap? {
        val srcWidth = image.width
        val srcHeight = image.height
        if (srcWidth <= 0 || srcHeight <= 0) return null
        val longest = max(srcWidth, srcHeight)
        val scale = if (maxEdge in 1 until longest) maxEdge.toFloat() / longest else 1f
        val outWidth = max(1, (srcWidth * scale).roundToInt())
        val outHeight = max(1, (srcHeight * scale).roundToInt())
        val yPlane = image.planes[0]
        val uPlane = image.planes[1]
        val vPlane = image.planes[2]
        val yBuf = yPlane.buffer
        val uBuf = uPlane.buffer
        val vBuf = vPlane.buffer
        val pixels = IntArray(outWidth * outHeight)
        for (y in 0 until outHeight) {
            val srcY = y * srcHeight / outHeight
            val yRow = srcY * yPlane.rowStride
            val uvRow = (srcY / 2) * uPlane.rowStride
            val pixelBase = y * outWidth
            for (x in 0 until outWidth) {
                val srcX = x * srcWidth / outWidth
                val yv = yBuf.get(yRow + srcX * yPlane.pixelStride).toInt() and 0xFF
                val uIndex = uvRow + (srcX / 2) * uPlane.pixelStride
                val uv = uBuf.get(uIndex).toInt() and 0xFF
                val vv = vBuf.get(uvRow + (srcX / 2) * vPlane.pixelStride).toInt() and 0xFF
                // BT.601 limited range → RGB
                val c = (if (yv < 16) 16 else yv) - 16
                val d = uv - 128
                val e = vv - 128
                val r = clamp8((298 * c + 409 * e + 128) shr 8)
                val g = clamp8((298 * c - 100 * d - 208 * e + 128) shr 8)
                val b = clamp8((298 * c + 516 * d + 128) shr 8)
                pixels[pixelBase + x] = (0xFF shl 24) or (r shl 16) or (g shl 8) or b
            }
        }
        return Bitmap.createBitmap(pixels, outWidth, outHeight, Bitmap.Config.ARGB_8888)
    }

    private fun clamp8(value: Int): Int = if (value < 0) 0 else if (value > 255) 255 else value

    /**
     * 失败路径兜底：只在 `MediaCodec -> ImageReader` 失败时才多开一条 MMR 连接。
     * 正常路径不会走到这里，所以「每频道一条连接」的目标不受影响。
     */
    private fun fallbackFrame(url: String, maxEdge: Int): Bitmap? {
        val retriever = MediaMetadataRetriever()
        return try {
            retriever.setDataSource(url, emptyMap<String, String>())
            retriever.getFrameAtTime(0, MediaMetadataRetriever.OPTION_CLOSEST_SYNC)
                ?: retriever.frameAtTime
        } catch (t: Throwable) {
            Log.d(TAG, "MMR 兜底取帧失败: ${t.javaClass.simpleName}")
            null
        } finally {
            runCatching { retriever.release() }
        }
    }

    private fun startWatchdog(
        timeoutMs: Long,
        finished: AtomicBoolean,
        timedOut: AtomicBoolean,
        extractor: MediaExtractor,
        codecRef: AtomicReference<MediaCodec?>,
    ): Thread = Thread({
        try {
            Thread.sleep(timeoutMs)
        } catch (_: InterruptedException) {
            return@Thread
        }
        if (finished.get()) return@Thread
        timedOut.set(true)
        // MediaExtractor.setDataSource 是阻塞的原生调用，没有超时参数：
        // 超时只能靠 release 打断，让阻塞中的 read 立刻返回异常
        runCatching { extractor.release() }
        runCatching { codecRef.get()?.stop() }
        TraceLog.warn(TAG, "探测超时 ${timeoutMs}ms，已打断")
    }, "probe-watchdog").apply {
        isDaemon = true
        start()
    }

    private fun classify(t: Throwable): ProbeOutcome = when (t) {
        is SocketTimeoutException -> ProbeOutcome.TIMEOUT
        is UnknownHostException -> ProbeOutcome.UNREACHABLE
        is ConnectException -> ProbeOutcome.UNREACHABLE
        is SSLException -> ProbeOutcome.UNREACHABLE
        is IOException -> ProbeOutcome.UNREACHABLE
        else -> ProbeOutcome.UNREACHABLE
    }

    private fun describe(t: Throwable): String = "${t.javaClass.simpleName}: ${t.message ?: ""}"

    private fun containerLabel(mime: String?, url: String): String {
        val m = (mime ?: "").lowercase()
        return when {
            m.contains("mp2t") || m.contains("mpegts") -> "TS"
            m.contains("matroska") -> "MKV"
            m.contains("mp4") -> "MP4"
            m.contains("webm") -> "WEBM"
            m.contains("avi") -> "AVI"
            m.contains("flv") -> "FLV"
            else -> ""
        }
    }

    private const val KEY_FRAME_RATE_FLOAT = "frame-rate-float"

    private fun MediaFormat.stringOrNull(key: String): String? = try {
        if (containsKey(key)) getString(key) else null
    } catch (_: Throwable) {
        null
    }

    private fun MediaFormat.intOrNull(key: String): Int? = try {
        if (containsKey(key)) getInteger(key) else null
    } catch (_: Throwable) {
        null
    }

    /** 码率统一按 Int 读：直播流码率不可能超过 2Gbps，getLong 是 API 29 才有的 */
    private fun MediaFormat.longOrNull(key: String): Long? = intOrNull(key)?.toLong()

    private fun MediaFormat.floatOrNull(key: String): Float? {
        if (!containsKey(key)) return null
        return try {
            getFloat(key)
        } catch (_: Throwable) {
            try {
                getInteger(key).toFloat()
            } catch (_: Throwable) {
                null
            }
        }
    }
}
