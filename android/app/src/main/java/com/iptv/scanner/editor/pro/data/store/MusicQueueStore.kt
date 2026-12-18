package com.iptv.scanner.editor.pro.data.store

import android.content.SharedPreferences
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import org.json.JSONArray
import org.json.JSONObject

/**
 * 音乐队列快照。
 *
 * 字段语义与桌面端一致（controllers/file_queue_controller.py 的 queue_mode +
 * 本地文件列表 + shuffle 历史）：
 * - [mode]：`all` 顺序播放 / `shuffle` 随机播放（对应桌面 queue_mode 的 all 与 shuffle）；
 * - [order]：队列顺序，按用户看到的列表先后排列的 URL；
 * - [shuffleOrder]：随机播放的实际先后（桌面用 shuffle_history 表达同一语义）；
 * - [index]：当前曲目在 [order] 中的下标（0 基，-1 表示未起播）；
 * - [currentUrl] / [positionMs]：恢复时从这一首这一段继续。
 *
 * 只用 URL 不用频道下标：订阅重载后下标会漂移，URL 是稳定身份。
 */
data class MusicQueueSnapshot(
    val mode: String,
    val order: List<String>,
    val shuffleOrder: List<String> = emptyList(),
    val index: Int = -1,
    val currentUrl: String = "",
    val positionMs: Long = 0L,
)

/**
 * 音乐队列持久化：顺序、随机序、当前位置。
 *
 * 与 QueueStore（通用频道队列，idx + URL 两套）并存：QueueStore 服务“播放队列”功能，
 * 本存储只服务音乐页的连续播放，冷启动与系统“继续播放”时据此重建。
 */
class MusicQueueStore(private val prefs: SharedPreferences) {

    fun load(): MusicQueueSnapshot? {
        val raw = prefs.getString(KEY_STATE, "") ?: ""
        if (raw.isEmpty()) return null
        return try {
            val obj = JSONObject(raw)
            MusicQueueSnapshot(
                mode = obj.optString("mode", MODE_ALL).ifEmpty { MODE_ALL },
                order = parseArray(obj.optJSONArray("order")),
                shuffleOrder = parseArray(obj.optJSONArray("shuffle_order")),
                index = obj.optInt("index", -1),
                currentUrl = obj.optString("current_url", ""),
                positionMs = obj.optLong("position_ms", 0L).coerceAtLeast(0L),
            )
        } catch (_: Throwable) {
            TraceLog.warnThrottled(
                "store", "parse:music_queue",
                "音乐队列快照解析失败，按无快照处理"
            )
            null
        }
    }

    fun save(snapshot: MusicQueueSnapshot) {
        try {
            val obj = JSONObject()
                .put("mode", snapshot.mode)
                .put("order", JSONArray(snapshot.order))
                .put("shuffle_order", JSONArray(snapshot.shuffleOrder))
                .put("index", snapshot.index)
                .put("current_url", snapshot.currentUrl)
                .put("position_ms", snapshot.positionMs)
                .put("updated_at", System.currentTimeMillis())
            prefs.edit().putString(KEY_STATE, obj.toString()).apply()
        } catch (e: Throwable) {
            // 原先完全静默：队列保存失败时用户只看到"下次启动队列没了"
            TraceLog.warnThrottled(
                "store", "save:music_queue",
                "音乐队列保存失败: ${e.javaClass.simpleName}: ${e.message?.take(200)}"
            )
        }
    }

    fun clear() {
        prefs.edit().remove(KEY_STATE).apply()
    }

    private fun parseArray(arr: JSONArray?): List<String> {
        if (arr == null) return emptyList()
        return (0 until arr.length()).mapNotNull { idx ->
            arr.optString(idx, "").takeIf { it.isNotEmpty() }
        }
    }

    companion object {
        const val MODE_ALL = "all"
        const val MODE_SHUFFLE = "shuffle"

        private const val KEY_STATE = "music_queue_state"
    }
}
