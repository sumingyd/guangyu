package com.iptv.scanner.editor.pro.player.probe

import com.iptv.scanner.editor.pro.data.ThumbnailStore
import kotlinx.coroutines.runBlocking
import org.json.JSONObject

/**
 * Python（Chaquopy，同进程）调用探针的桥：扫描侧要的元数据从这里取。
 *
 * 输出字段与桌面端 `services/mpv_probe_service.py`、共用契约
 * `services/probe_contract.py` 完全一致（snake_case，三端同一套名字）：
 * `outcome` / `width` / `height` / `resolution` / `resolution_label` / `frame_rate` /
 * `video_codec` / `codec` / `audio_codec` / `sample_rate` / `audio_channels` /
 * `bitrate` / `container` / `elapsed_ms` / `first_frame_ms` / `has_frame` /
 * `degraded` / `failure_type` / `error` / `media_summary`。
 *
 * 只暴露一个**阻塞**方法：Python 的扫描线程池本来就是阻塞模型，返回 JSON 字符串可以
 * 避免在 Python 侧反射 Java 对象的字段。取帧固定关闭（扫描只看元数据）。
 *
 * 必须在后台线程调用：内部会 `runBlocking` 等一次探针跑完。
 */
object StreamProbeBridge {

    @JvmStatic
    fun probeBlocking(url: String, maxEdge: Int, timeoutMs: Int): String {
        val edge = if (maxEdge > 0) maxEdge else ThumbnailStore.MAX_EDGE
        val timeout = if (timeoutMs > 0) timeoutMs.toLong() else 8_000L
        val result = runBlocking {
            StreamProbe.probe(
                url = url,
                maxEdge = edge,
                wantFrame = false,
                timeoutMs = timeout,
                source = "scan",
            )
        }
        return JSONObject().apply {
            put("url", result.url)
            put("engine", "android")
            put("outcome", result.outcome.name.lowercase())
            put("ok", result.ok)
            put("width", result.width)
            put("height", result.height)
            put("resolution", if (result.hasVideo) "${result.width}x${result.height}" else "")
            put("resolution_label", result.resolutionLabel() ?: "")
            put("frame_rate", result.frameRate.toDouble())
            put("video_codec", result.videoCodec)
            put("codec", result.codecLabel())
            put("audio_codec", result.audioCodec)
            put("sample_rate", result.sampleRate)
            put("audio_channels", result.audioChannels)
            put("bitrate", result.bitrate)
            put("container", result.container)
            put("elapsed_ms", result.connectMs)
            put("first_frame_ms", result.firstFrameMs)
            put("has_frame", result.frame != null)
            put("degraded", result.degraded)
            put("failure_type", if (result.ok) "" else result.outcome.name.lowercase())
            put("error", result.error)
            put("media_summary", result.mediaSummary())
        }.toString()
    }
}
