package com.iptv.scanner.editor.pro.player.probe

import android.graphics.Bitmap
import android.graphics.ImageFormat
import android.hardware.HardwareBuffer
import android.media.Image
import android.media.ImageReader
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMetadataRetriever
import android.os.Build
import android.os.SystemClock
import android.util.Log
import com.iptv.scanner.editor.pro.diagnostics.FccSessionTrace
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.ui.ScanCancelRegistry
import com.iptv.scanner.editor.pro.ui.formatBitrateCompact
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import java.io.IOException
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference
import javax.net.ssl.SSLException
import kotlin.math.max
import kotlin.math.roundToInt

/**
 * 一次探针的可打断句柄。
 *
 * 把这条探针建出来的 `MediaExtractor` / `MediaCodec` / `MediaMetadataRetriever` 登记进来，
 * 硬超时（[StreamProbe] 的 `execute`）或看门狗到点时在外部线程上统一释放，
 * 让阻塞在原生调用里的那条连接尽快退出。
 */
private class ProbeAbort {

    private val closers = CopyOnWriteArrayList<() -> Unit>()

    /**
     * 本次打断是不是「被外面叫停」（播放会话抢占 / 任务取消），而不是探针自己超时。
     *
     * 两者在结果上都是「连接被 release、原生调用抛异常」，但对调用方的含义完全不同：
     * 叫停不该记成这条频道的失败（否则会白吃一次退避，下次还要等 30s 才重试）。
     */
    @Volatile
    var aborted: Boolean = false
        private set

    fun onAbort(closer: () -> Unit) {
        closers.add(closer)
    }

    /** 外部叫停：登记「这是取消」，再释放连接 */
    fun cancel() {
        aborted = true
        abort()
    }

    fun abort() {
        for (closer in closers) runCatching { closer() }
    }
}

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
 * 徽章用分辨率：一个频道只给一种分辨率表达。
 *
 * 能归进标准档（4K / 1080P / 720P / 576P / 480P，按短边判定，宽高比在 0.9~1.9 之间）时只给档位；
 * 归不进标准档（竖屏、超宽、1440P 这类非标短边）时给原始「宽×高」，不硬塞一个不准确的档位。
 *
 * 与 [StreamProbeResult.resolutionLabel]（探针写回的数据口径，要跟 PC 端契约保持一致）分开：
 * 徽章只印一句，频道卡、播放页信息条、分屏与 TV 底栏共用这一份判定，同一个频道不会同时出现
 * 「1080P」和「1920×1080」两个信息等价的徽章。
 */
internal fun resolutionBadgeLabel(width: Int, height: Int): String? {
    if (width <= 0 || height <= 0) return null
    val shortEdge = minOf(width, height)
    val aspect = maxOf(width, height).toFloat() / shortEdge
    val tier = when {
        shortEdge >= 2000 -> "4K"
        shortEdge in 1000..1120 -> "1080P"
        shortEdge in 700..800 -> "720P"
        shortEdge in 560..620 -> "576P"
        shortEdge in 460..520 -> "480P"
        else -> null
    }
    return if (tier != null && aspect in 0.9f..1.9f) tier else "${width}×${height}"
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
    /** 动态范围：HLG / HDR10（PQ）；流里没有色彩元数据时为空，徽章不为此占位 */
    val dynamicRange: String = "",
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
        resolutionBadgeLabel(width, height)?.let { parts.add(it) }
        if (dynamicRange.isNotEmpty()) parts.add(dynamicRange)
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
 * 3. [ImageReader] 必须声明 CPU 可读 usage（见 [newImageReader]）：不声明时部分 SoC 会交出
 *    私有格式缓冲，`image.planes` 在 ART 里直接 abort，Java 侧拦不住；
 * 4. 个别设备/流上 `MediaCodec -> ImageReader` 仍然不可行（解码器坚持输出私有格式、平面校验
 *    不过、configure 抛错或始终不出图），此时才回退 [MediaMetadataRetriever] 单独取帧——
 *    这是**失败路径**，正常路径不会多开连接；设备级不可用会被 [ProbeFramePolicy] 记住，
 *    后续直接走回退路径；
 * 5. 全局并发上限 [ProbeRuntime.IDLE_CONCURRENCY]（4），播放会话期间降到
 *    [ProbeRuntime.PLAYBACK_CONCURRENCY]（1）并加间隔——降级而不是停止；
 * 6. 取帧失败（解码没出图 / 连不上 / 没有媒体）时换一条新连接重试一次，
 *    再把最终失败态交给调用方落库退避，避免死链每轮都重来；
 * 7. WebP 编码不在这里做（位图交回调用方，编码必须在 IO 线程完成）。
 */
object StreamProbe {

    private const val TAG = "probe"
    private const val DEFAULT_TIMEOUT_MS = 12_000L

    /**
     * 首帧等待窗口。
     *
     * 实测（Sony BRAVIA + 本地 FCC 代理，1920x1080 h264 直播 TS）：新建一条连接后
     * 到解出第一帧要 1.6~4.7s（含 TS 头解析 + 等到最近一个 IDR）。原值 1800ms 只够
     * 一条顺畅的连接，稍有抖动就整条探针「有媒体但没帧」，被当成失败退避掉。
     */
    private const val FRAME_WAIT_MS = 4_000L
    private const val LOOP_SLICE_US = 4_000

    /** 单条探针的硬时限在 [DEFAULT_TIMEOUT_MS] 之外的宽限（取帧 + MMR 兜底 + 收尾） */
    private const val HARD_DEADLINE_GRACE_MS = 6_000L

    /** 失败重试一次之前的间隔：给 FCC 会话一点释放时间，立刻重连常打在同一个失败上 */
    private const val RETRY_DELAY_MS = 250L

    /** 全局并发闸门：探针 = 一条真实媒体连接，上限必须有限（历史坑：并发抢 FCC 单播配额） */
    private val permits = Semaphore(ProbeRuntime.IDLE_CONCURRENCY)

    /** 播放会话期间额外收紧到 1：降级而不是挂起 */
    private val playbackGate = Semaphore(ProbeRuntime.PLAYBACK_CONCURRENCY)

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
        // 播放中让路：同一 host:port 上再开连接，抢的是播放同一条 FCC 单播配额，
        // 所以不只是跳过「正在播放的那一条」。让路记成取消，不算这条频道失败。
        if (ProbeRuntime.sharesHostWithPlaying(url)) {
            // 播放中整批都会撞上这条：按类型合并成一条，别把 app.log 刷满
            TraceLog.warnThrottled(TAG, "probe-yield-playing-host", "播放中同一主机，探针让路（同类 60s 内合并）")
            return StreamProbeResult(
                url = url,
                outcome = ProbeOutcome.CANCELLED,
                error = "正在播放同一主机，本次让路",
            )
        }
        val degraded = ProbeRuntime.playbackActive
        // 降级只作用于「并发」；播放期间照样取帧，否则电视端永远补不齐预览图
        val grabFrame = wantFrame && ProbeRuntime.allowFrameGrab()
        val first = permits.withPermit {
            if (degraded) playbackGate.withPermit { execute(url, maxEdge, grabFrame, timeoutMs, source, headers, degraded) }
            else execute(url, maxEdge, grabFrame, timeoutMs, source, headers, degraded)
        }
        // 需要首帧却没拿到（或明确失败）：换一条新连接重试一次。
        // 只重试一次、只重试取帧路径：批量扫描只要元数据，重试会把整批时间翻倍。
        if (!needsRetry(first, grabFrame)) return first
        TraceLog.warn(
            TAG,
            "首次探测没拿到首帧（outcome=${first.outcome}），换一条连接重试一次",
            url
        )
        delay(RETRY_DELAY_MS)
        val retryDegraded = ProbeRuntime.playbackActive
        val second = permits.withPermit {
            if (retryDegraded) {
                playbackGate.withPermit { execute(url, maxEdge, grabFrame, timeoutMs, source, headers, retryDegraded) }
            } else {
                execute(url, maxEdge, grabFrame, timeoutMs, source, headers, retryDegraded)
            }
        }
        // 重试仍无帧：保留第一次的元数据（第二次可能是纯连接失败），把帧失败如实带回
        return when {
            second.frame != null -> second
            first.ok && !second.ok -> first
            else -> second
        }
    }

    /** 是否需要「换连接重试一次」：只有取帧路径需要，取消/不支持不重试 */
    private fun needsRetry(result: StreamProbeResult, grabFrame: Boolean): Boolean {
        if (!grabFrame) return false
        if (result.outcome == ProbeOutcome.CANCELLED) return false
        if (result.outcome == ProbeOutcome.UNSUPPORTED) return false
        return result.frame == null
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
        // 单条探针的硬时限。runProbe 里的看门狗只能「尽力打断」（release 一条正阻塞在
        // setDataSource 上的 extractor/MMR 并不保证调用会返回），而阻塞中的协程既收不到
        // 取消、也不会自己退出：它会一直占着全局探针许可，把后面整批探针和进度条一起拖死
        // （现场：底部条停在「正在读取频道信息 286/497」不再动）。
        // 所以探针放到独立线程上跑，到点就不再等它，主动断开在跑连接后按超时返回，
        // 许可一定归还给下一批。
        val hardDeadlineMs = timeoutMs + HARD_DEADLINE_GRACE_MS
        val abort = ProbeAbort()
        val holder = AtomicReference<StreamProbeResult?>(null)
        val worker = Thread({
            holder.set(runProbeSafely(url, maxEdge, wantFrame, timeoutMs, source, headers, abort))
        }, "probe-worker").apply {
            isDaemon = true
            start()
        }
        try {
            worker.join(hardDeadlineMs)
        } catch (_: InterruptedException) {
            Thread.currentThread().interrupt()
        }
        val raw = holder.get() ?: run {
            TraceLog.warn(TAG, "探测硬超时 ${hardDeadlineMs}ms 未返回，放弃等待并归还许可", url)
            abort.abort()
            StreamProbeResult(
                url = url,
                outcome = ProbeOutcome.TIMEOUT,
                error = "硬超时 ${hardDeadlineMs}ms",
            )
        }
        val result = raw.copy(degraded = degraded)
        TraceLog.event(
            TAG,
            "探测完成 outcome=${result.outcome} ${result.width}x${result.height} " +
                "fps=${result.frameRate} codec=${result.videoCodec} bitrate=${result.bitrate} " +
                "audio=${result.audioCodec}/${result.sampleRate}/${result.audioChannels} " +
                "connect=${result.connectMs}ms frame=${result.firstFrameMs}ms " +
                "frameBitmap=${result.frame != null} degraded=$degraded " +
                "aborted=${abort.aborted} 总耗时=${SystemClock.elapsedRealtime() - started}ms",
            url
        )
        // 被外部叫停（播放会话抢占 / 任务取消）：连接是被 release 掉的，抛出来的异常
        // 与「真的连不上」长得一样，这里必须以取消为准，否则会白记一次失败退避。
        if (abort.aborted && result.outcome != ProbeOutcome.CANCELLED) {
            result.copy(outcome = ProbeOutcome.CANCELLED, error = "探针被取消（播放会话抢占/任务取消）")
        } else {
            result
        }
    }

    private fun runProbeSafely(
        url: String,
        maxEdge: Int,
        wantFrame: Boolean,
        timeoutMs: Long,
        source: String,
        headers: Map<String, String>,
        abort: ProbeAbort,
    ): StreamProbeResult = try {
        runProbe(url, maxEdge, wantFrame, timeoutMs, source, headers, abort)
    } catch (t: Throwable) {
        Log.w(TAG, "probe 异常 url=${TraceLog.redactUrl(url)}: ${t.javaClass.simpleName} ${t.message}")
        StreamProbeResult(url, classify(t), error = t.toString())
    }

    private fun runProbe(
        url: String,
        maxEdge: Int,
        wantFrame: Boolean,
        timeoutMs: Long,
        source: String,
        headers: Map<String, String>,
        abort: ProbeAbort,
    ): StreamProbeResult {
        val t0 = SystemClock.elapsedRealtime()
        val extractor = MediaExtractor()
        val codecRef = AtomicReference<MediaCodec?>(null)
        val retrieverRef = AtomicReference<MediaMetadataRetriever?>(null)
        val finished = AtomicBoolean(false)
        val timedOut = AtomicBoolean(false)
        // 硬超时与看门狗都在别的线程上打断这条连接：先把三个句柄登记好
        abort.onAbort { runCatching { extractor.release() } }
        abort.onAbort { codecRef.get()?.let { runCatching { it.stop() } } }
        abort.onAbort { retrieverRef.get()?.let { runCatching { it.release() } } }
        val watchdog = startWatchdog(timeoutMs, finished, timedOut, abort)
        // 登记在跑连接：播放会话开始时 PlaybackScanGate.abortAll() 会立刻 release，
        // 而不是等这条探针自然跑完（与改造前的 MMR 登记同一语义）。
        // 走 cancel()：release 引发的异常要记成「被叫停」，不能记成这条频道的失败。
        ScanCancelRegistry.register(extractor) { abort.cancel() }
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
            // 动态范围取容器里的传输特性：TS 多数不带这份元数据，取不到就留空，
            // 由调用方决定「没有就不显示」，不要在这里编一个默认值
            val dynamicRange = when (videoFormat?.intOrNull(MediaFormat.KEY_COLOR_TRANSFER)) {
                MediaFormat.COLOR_TRANSFER_HLG -> "HLG"
                MediaFormat.COLOR_TRANSFER_ST2084 -> "HDR10"
                else -> ""
            }
            val videoBitrate = videoFormat?.longOrNull(MediaFormat.KEY_BIT_RATE) ?: 0L
            val audioBitrate = audioFormat?.longOrNull(MediaFormat.KEY_BIT_RATE) ?: 0L
            val bitrate = if (videoBitrate > 0) videoBitrate else audioBitrate

            var result = StreamProbeResult(
                url = url,
                outcome = ProbeOutcome.OK,
                width = width,
                height = height,
                frameRate = fps,
                dynamicRange = dynamicRange,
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
            val frame = bitmap ?: fallbackFrame(url, maxEdge, retrieverRef)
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
     *
     * 取帧前后各有一道防线：建 [ImageReader] 时声明 CPU 可读 usage（见 [newImageReader]），
     * 拿到 image 之前再看一眼解码器输出色彩格式、拿到之后校验平面与缓冲。任何一道发现
     * 这台设备拿不到可读画面，就记住「本机不用 ImageReader」，返回 null 交给 MMR 回退路径，
     * 绝不允许走到 `image.planes` 才发现拿不到——那条路径失败时 ART 直接 abort，Java 侧拦不住。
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
        if (ProbeFramePolicy.isImageReaderDisabled()) {
            // 这台设备上已经确认过 ImageReader 取帧不可用：直接回退，不再赌一次
            Log.d(TAG, "本机已停用 ImageReader 取帧，走 MMR 回退")
            return null
        }

        val reader = try {
            newImageReader(cropWidth, cropHeight)
        } catch (t: Throwable) {
            ProbeFramePolicy.disableImageReader(
                "ImageReader.newInstance 失败: ${t.javaClass.simpleName} ${t.message?.take(80)}"
            )
            return null
        }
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
                val outIndex = codec.dequeueOutputBuffer(info, LOOP_SLICE_US.toLong())
                if (outIndex == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    // 私有色彩格式的缓冲拿不到可读 YUV 平面：在 acquireImage 之前就放弃
                    val reason = unreadableOutputFormat(codec)
                    if (reason != null) {
                        ProbeFramePolicy.disableImageReader(reason)
                        return null
                    }
                } else if (outIndex >= 0) {
                    // 首帧可能 `size == 0`（部分解码器只写 surface），因此一律释放渲染
                    codec.releaseOutputBuffer(outIndex, true)
                    acquireFrameBitmap(reader, maxEdge, deadline)?.let { return it }
                    if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) break
                }
                if (inputEos) {
                    val bitmap = acquireFrameBitmap(
                        reader, maxEdge, minOf(deadline, SystemClock.elapsedRealtime() + 250)
                    )
                    if (bitmap != null) return bitmap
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

    /**
     * 建 [ImageReader]，API 29 起显式声明 CPU 可读 usage。
     *
     * 4 参版本不声明 usage，部分解码器（现场 c2.qti）会按 GPU 私有格式出图，随后
     * `image.planes` 在 ART 里 abort；5 参版本从源头要求 CPU 可读，避开这条路径。
     * 只申请 CPU 可读、不申请 GPU 采样：这里的画面只用来转 ARGB，不参与渲染。
     */
    private fun newImageReader(width: Int, height: Int): ImageReader =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ImageReader.newInstance(
                width,
                height,
                ImageFormat.YUV_420_888,
                2,
                HardwareBuffer.USAGE_CPU_READ_OFTEN,
            )
        } else {
            // API 26~28 没有带 usage 的重载，只能沿用旧写法
            ImageReader.newInstance(width, height, ImageFormat.YUV_420_888, 2)
        }

    /**
     * 解码器输出色彩格式自检：拿 image 之前的最后一道闸。
     *
     * 私有（厂商）格式的图形缓冲拿不到 YUV plane：`lockAsyncYCbCr` 失败后 plane 指针为空、
     * 容量非零，`image.planes` 随即在 ART 里 `NewDirectByteBuffer(NULL, cap>0)` abort。
     * 只要能看出是私有格式，就不要去取 image。
     *
     * @return 判定原因；返回 null 表示没看出问题（格式里没有 color-format 时不做判断）
     */
    private fun unreadableOutputFormat(codec: MediaCodec): String? {
        val colorFormat = try {
            val out = codec.outputFormat
            if (!out.containsKey(MediaFormat.KEY_COLOR_FORMAT)) return null
            out.getInteger(MediaFormat.KEY_COLOR_FORMAT)
        } catch (_: Throwable) {
            return null
        }
        if (!isVendorPrivateColorFormat(colorFormat)) return null
        return "解码器输出私有色彩格式 0x${colorFormat.toString(16)}"
    }

    /** 厂商私有色彩格式（0x7F000000 起，弹性 YUV 420 除外） */
    private fun isVendorPrivateColorFormat(colorFormat: Int): Boolean =
        colorFormat >= 0x7F00_0000 &&
            colorFormat != MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Flexible

    /**
     * 取一帧并转成位图；没有 image 返回 null（这条流的问题）。
     *
     * 平面/缓冲不可读是设备级问题：记住这台设备不用 ImageReader，再按失败返回，
     * 由调用方走不经过 ImageReader 的回退路径。
     */
    private fun acquireFrameBitmap(reader: ImageReader, maxEdge: Int, deadline: Long): Bitmap? {
        val image = acquireImage(reader, deadline) ?: return null
        return try {
            image.use { imageToBitmap(it, maxEdge) }
        } catch (t: UnreadableImageException) {
            Log.w(TAG, "ImageReader 画面不可读（${t.reason}），本机改用 MMR 取帧")
            ProbeFramePolicy.disableImageReader(t.reason)
            null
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

    /** `ImageReader` 交出来的画面拿不到可读平面/缓冲：设备级问题，同一条路不能再试 */
    private class UnreadableImageException(val reason: String) : Exception(reason)

    /**
     * YUV_420_888 → ARGB，按 [maxEdge] 直接采样，不做整帧转换。
     *
     * 取平面前先逐项校验「平面数、平面对象、缓冲、容量、步长」：任何一项不成立就抛
     * [UnreadableImageException]，由调用方停用这台设备的 ImageReader 路径，改走 MMR。
     * 不能等 `getPlanes()` 自己失败——那条路径失败时 ART 直接 abort，Java 侧拦不住。
     */
    private fun imageToBitmap(image: Image, maxEdge: Int): Bitmap {
        val srcWidth = image.width
        val srcHeight = image.height
        if (srcWidth <= 0 || srcHeight <= 0) {
            throw UnreadableImageException("画面尺寸 ${srcWidth}x${srcHeight}")
        }
        if (image.format != ImageFormat.YUV_420_888) {
            throw UnreadableImageException("画面格式 ${image.format}（非 YUV_420_888）")
        }
        val planes = try {
            image.planes
        } catch (t: Throwable) {
            throw UnreadableImageException("读取平面失败: ${t.javaClass.simpleName}")
        }
        if (planes.size < 3) throw UnreadableImageException("平面数 ${planes.size} < 3")
        val yPlane = planes[0] ?: throw UnreadableImageException("Y 平面为空")
        val uPlane = planes[1] ?: throw UnreadableImageException("U 平面为空")
        val vPlane = planes[2] ?: throw UnreadableImageException("V 平面为空")
        val yBuf = yPlane.buffer ?: throw UnreadableImageException("Y 缓冲为空")
        val uBuf = uPlane.buffer ?: throw UnreadableImageException("U 缓冲为空")
        val vBuf = vPlane.buffer ?: throw UnreadableImageException("V 缓冲为空")
        val chromaWidth = (srcWidth + 1) / 2
        val chromaHeight = (srcHeight + 1) / 2
        validatePlane("Y", yBuf.capacity(), yPlane.rowStride, yPlane.pixelStride, srcWidth, srcHeight)
        validatePlane("U", uBuf.capacity(), uPlane.rowStride, uPlane.pixelStride, chromaWidth, chromaHeight)
        validatePlane("V", vBuf.capacity(), vPlane.rowStride, vPlane.pixelStride, chromaWidth, chromaHeight)

        val longest = max(srcWidth, srcHeight)
        val scale = if (maxEdge in 1 until longest) maxEdge.toFloat() / longest else 1f
        val outWidth = max(1, (srcWidth * scale).roundToInt())
        val outHeight = max(1, (srcHeight * scale).roundToInt())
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

    /** 平面步长与缓冲容量自检：容量不够时按采样坐标取字节会越界，同样按不可读处理 */
    private fun validatePlane(
        name: String,
        capacity: Int,
        rowStride: Int,
        pixelStride: Int,
        width: Int,
        height: Int,
    ) {
        if (capacity <= 0) throw UnreadableImageException("$name 缓冲容量 $capacity")
        if (rowStride <= 0 || pixelStride <= 0) {
            throw UnreadableImageException("$name 步长异常 row=$rowStride pixel=$pixelStride")
        }
        val required = (height - 1) * rowStride + (width - 1) * pixelStride + 1
        if (capacity < required) {
            throw UnreadableImageException("$name 缓冲容量 $capacity < 需要 $required")
        }
    }

    private fun clamp8(value: Int): Int = if (value < 0) 0 else if (value > 255) 255 else value

    /**
     * 失败路径兜底：只在 `MediaCodec -> ImageReader` 失败时才多开一条 MMR 连接。
     * 正常路径不会走到这里，所以「每频道一条连接」的目标不受影响。
     *
     * [retrieverRef] 把这条连接交给硬超时句柄：MMR 的 `setDataSource` 同样没有超时参数，
     * 卡死时只能从外部 release 把它打断，否则它会一直占着探针许可。
     */
    private fun fallbackFrame(
        url: String,
        maxEdge: Int,
        retrieverRef: AtomicReference<MediaMetadataRetriever?>? = null,
    ): Bitmap? {
        val retriever = MediaMetadataRetriever()
        retrieverRef?.set(retriever)
        return try {
            retriever.setDataSource(url, emptyMap<String, String>())
            retriever.getFrameAtTime(0, MediaMetadataRetriever.OPTION_CLOSEST_SYNC)
                ?: retriever.frameAtTime
        } catch (t: Throwable) {
            Log.d(TAG, "MMR 兜底取帧失败: ${t.javaClass.simpleName}")
            null
        } finally {
            retrieverRef?.compareAndSet(retriever, null)
            runCatching { retriever.release() }
        }
    }

    private fun startWatchdog(
        timeoutMs: Long,
        finished: AtomicBoolean,
        timedOut: AtomicBoolean,
        abort: ProbeAbort,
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
        abort.abort()
        TraceLog.warn(TAG, "探测超时 ${timeoutMs}ms，已打断")
    }, "probe-watchdog").apply {
        isDaemon = true
        start()
    }

    /**
     * 异常 → 结论。
     *
     * 之前所有异常一律归到 UNREACHABLE，现场只能看到「连不上」，分不清是超时、
     * 协议不支持还是真的拒连；这三类的重试价值完全不同（超时值得重试一次，
     * 协议不支持重试也没用），因此按异常类型与消息分开记。
     */
    private fun classify(t: Throwable): ProbeOutcome = when (t) {
        is SocketTimeoutException -> ProbeOutcome.TIMEOUT
        is UnsupportedOperationException -> ProbeOutcome.UNSUPPORTED
        is UnknownHostException -> ProbeOutcome.UNREACHABLE
        is ConnectException -> ProbeOutcome.UNREACHABLE
        is SSLException -> ProbeOutcome.UNREACHABLE
        is IOException -> {
            val message = (t.message ?: "").lowercase()
            when {
                message.contains("timed out") || message.contains("timeout") -> ProbeOutcome.TIMEOUT
                message.contains("unsupport") -> ProbeOutcome.UNSUPPORTED
                else -> ProbeOutcome.UNREACHABLE
            }
        }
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
