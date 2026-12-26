package com.iptv.scanner.editor.pro.player

import android.os.SystemClock
import android.util.Log
import com.chaquo.python.Python
import org.json.JSONObject

/**
 * 流健康/重连/超时策略的 Kotlin 入口。
 *
 * 规则本体在 `core/stream_health.py`，与桌面端共用同一份实现；
 * Kotlin 只负责采样和展示，不在这里重复实现阈值或退避算法。
 *
 * 所有方法都是阻塞的 Chaquopy 调用，调用方应放在 IO/计算协程里，
 * 不要在 500ms 的缓冲采样循环或 Compose 重组中直接调用。
 */
object StreamGuardBridge {

    private const val TAG = "StreamGuard"
    private const val MODULE = "android_bridge"
    private const val SESSION = "android_player"

    data class HealthSnapshot(
        val bufferSec: Double = 0.0,
        val arrivalBps: Double = 0.0,
        val bitrateBps: Double = 0.0,
        val bandwidthInsufficient: Boolean = false,
        val bufferingEpisodes: Int = 0,
        val stallCount: Int = 0,
        val reconnectCount: Int = 0,
    )

    data class ReconnectSnapshot(
        val attempt: Int = 0,
        val exhausted: Boolean = false,
        val failuresInWindow: Int = 0,
        val maxFailuresInWindow: Int = 0,
    )

    data class GateDecision(
        val state: String = "normal",
        val buffering: Boolean = false,
        val stalled: Boolean = false,
        val justStalled: Boolean = false,
        val inStartupGrace: Boolean = false,
        val degradeReason: String = "",
        val health: HealthSnapshot = HealthSnapshot(),
        val reconnect: ReconnectSnapshot = ReconnectSnapshot(),
        val keyframeWait: KeyframeWait = KeyframeWait(),
    )

    /**
     * 坏包后等关键帧的状态。
     *
     * skipNonkey=true 时调用方应把 vd-lavc-skipframe 设成 nonkey；
     * 5 秒兜底（reason=fallback_deadline）或恢复（reason=recovered）时置回 default。
     */
    data class KeyframeWait(
        val waiting: Boolean = false,
        val skipNonkey: Boolean = false,
        val justReleased: Boolean = false,
        val waitedSec: Double = 0.0,
        val reason: String = "",
    )

    data class ReconnectDecision(
        val accepted: Boolean = false,
        val attempt: Int = 0,
        val delayMs: Long = 0L,
        val exhausted: Boolean = false,
        val reason: String = "",
    )

    data class TimeoutProfile(
        val openSec: Double,
        val probeSec: Double,
        val readSec: Double,
    )

    private val module: com.chaquo.python.PyObject?
        get() = try {
            Python.getInstance().getModule(MODULE)
        } catch (e: Throwable) {
            Log.w(TAG, "python module unavailable: ${e.message}")
            null
        }

    private fun nowMs(): Long = SystemClock.elapsedRealtime()

    @Synchronized
    fun reset() {
        try {
            module?.callAttr("stream_guard_reset", SESSION)
        } catch (e: Throwable) {
            Log.w(TAG, "reset failed: ${e.message}")
        }
    }

    /**
     * 只清缓冲闸门（Surface 重建/换渲染面时用）。
     *
     * 重建渲染面不是流质量问题：保留重连预算与健康统计，只把「是否在缓冲」的
     * 判定状态清空，避免重建前残留的 degrade 在重建后的第一次采样就触发换线。
     */
    @Synchronized
    fun resetGate() {
        try {
            module?.callAttr("stream_guard_reset_gate", SESSION)
        } catch (e: Throwable) {
            Log.w(TAG, "resetGate failed: ${e.message}")
        }
    }

    @Synchronized
    fun update(
        videoBufferSec: Double,
        isBuffering: Boolean,
        frameAdvancing: Boolean,
        isPaused: Boolean,
        bufferKnown: Boolean,
        arrivalBps: Double,
        bitrateBps: Double,
        damage: Boolean = false,
        enabled: Boolean = false,
    ): GateDecision? {
        return try {
            val sample = JSONObject()
                .put("video_buffer_sec", videoBufferSec)
                .put("is_buffering", isBuffering)
                .put("frame_advancing", frameAdvancing)
                .put("is_paused", isPaused)
                .put("buffer_known", bufferKnown)
                .put("arrival_bps", arrivalBps)
                .put("bitrate_bps", bitrateBps)
                .put("damage", damage)
                .put("enabled", enabled)
                .toString()
            val raw = module?.callAttr(
                "stream_guard_update", SESSION, sample, nowMs()
            )?.toString() ?: return null
            parseGateDecision(JSONObject(raw))
        } catch (e: Throwable) {
            Log.w(TAG, "update failed: ${e.message}")
            null
        }
    }

    @Synchronized
    fun noteReconnect(): ReconnectDecision? {
        return try {
            val raw = module?.callAttr(
                "stream_guard_note_reconnect", SESSION, nowMs()
            )?.toString() ?: return null
            val obj = JSONObject(raw)
            if (obj.has("error")) return null
            ReconnectDecision(
                accepted = obj.optBoolean("accepted", false),
                attempt = obj.optInt("attempt", 0),
                delayMs = obj.optLong("delay_ms", 0L),
                exhausted = obj.optBoolean("exhausted", false),
                reason = obj.optString("reason", ""),
            )
        } catch (e: Throwable) {
            Log.w(TAG, "noteReconnect failed: ${e.message}")
            null
        }
    }

    @Synchronized
    fun noteSuccess() {
        try {
            module?.callAttr("stream_guard_note_success", SESSION, nowMs())
        } catch (e: Throwable) {
            Log.w(TAG, "noteSuccess failed: ${e.message}")
        }
    }

    @Synchronized
    fun snapshot(): GateDecision? {
        return try {
            val raw = module?.callAttr(
                "stream_guard_snapshot", SESSION, nowMs()
            )?.toString() ?: return null
            val obj = JSONObject(raw)
            if (obj.has("error")) return null
            GateDecision(
                state = obj.optString("gate_state", "normal"),
                health = parseHealth(obj.optJSONObject("health")),
                reconnect = parseReconnect(obj.optJSONObject("reconnect")),
            )
        } catch (e: Throwable) {
            Log.w(TAG, "snapshot failed: ${e.message}")
            null
        }
    }

    @Synchronized
    fun resolveTimeoutProfile(
        openSec: Double,
        probeSec: Double,
        readSec: Double,
        legacySec: Double,
    ): TimeoutProfile {
        return try {
            val raw = module?.callAttr(
                "resolve_timeout_profile_json", openSec, probeSec, readSec, legacySec
            )?.toString()
            if (raw.isNullOrEmpty()) return TimeoutProfile(legacySec, 5.0, legacySec)
            val obj = JSONObject(raw)
            if (obj.has("error")) return TimeoutProfile(legacySec, 5.0, legacySec)
            TimeoutProfile(
                openSec = obj.optDouble("open_sec", legacySec),
                probeSec = obj.optDouble("probe_sec", 5.0),
                readSec = obj.optDouble("read_sec", legacySec),
            )
        } catch (e: Throwable) {
            Log.w(TAG, "resolveTimeoutProfile failed: ${e.message}")
            TimeoutProfile(legacySec, 5.0, legacySec)
        }
    }

    private var cachedTimeoutKey: String = ""
    private var cachedTimeoutProfile: TimeoutProfile = TimeoutProfile(10.0, 5.0, 10.0)

    /** 同一组设置值只跨语言调用一次，避免每次换台都走 Chaquopy */
    @Synchronized
    fun resolveTimeoutProfileCached(
        openSec: Double,
        probeSec: Double,
        readSec: Double,
        legacySec: Double,
    ): TimeoutProfile {
        val key = "$openSec|$probeSec|$readSec|$legacySec"
        if (key == cachedTimeoutKey) return cachedTimeoutProfile
        val profile = resolveTimeoutProfile(openSec, probeSec, readSec, legacySec)
        cachedTimeoutKey = key
        cachedTimeoutProfile = profile
        return profile
    }

    private fun parseGateDecision(obj: JSONObject): GateDecision {
        if (obj.has("error")) {
            return GateDecision(state = "normal")
        }
        return GateDecision(
            state = obj.optString("state", "normal"),
            buffering = obj.optBoolean("buffering", false),
            stalled = obj.optBoolean("stalled", false),
            justStalled = obj.optBoolean("just_stalled", false),
            inStartupGrace = obj.optBoolean("in_startup_grace", false),
            degradeReason = obj.optString("degrade_reason", ""),
            health = parseHealth(obj.optJSONObject("health")),
            reconnect = parseReconnect(obj.optJSONObject("reconnect")),
            keyframeWait = parseKeyframeWait(obj.optJSONObject("keyframe_wait")),
        )
    }

    private fun parseKeyframeWait(obj: JSONObject?): KeyframeWait {
        if (obj == null) return KeyframeWait()
        return KeyframeWait(
            waiting = obj.optBoolean("waiting", false),
            skipNonkey = obj.optBoolean("skip_nonkey", false),
            justReleased = obj.optBoolean("just_released", false),
            waitedSec = obj.optDouble("waited_sec", 0.0),
            reason = obj.optString("reason", ""),
        )
    }

    private fun parseHealth(obj: JSONObject?): HealthSnapshot {
        if (obj == null) return HealthSnapshot()
        return HealthSnapshot(
            bufferSec = obj.optDouble("buffer_sec", 0.0),
            arrivalBps = obj.optDouble("arrival_bps", 0.0),
            bitrateBps = obj.optDouble("bitrate_bps", 0.0),
            bandwidthInsufficient = obj.optBoolean("bandwidth_insufficient", false),
            bufferingEpisodes = obj.optInt("buffering_episodes", 0),
            stallCount = obj.optInt("stall_count", 0),
            reconnectCount = obj.optInt("reconnect_count", 0),
        )
    }

    private fun parseReconnect(obj: JSONObject?): ReconnectSnapshot {
        if (obj == null) return ReconnectSnapshot()
        return ReconnectSnapshot(
            attempt = obj.optInt("attempt", 0),
            exhausted = obj.optBoolean("exhausted", false),
            failuresInWindow = obj.optInt("failures_in_window", 0),
            maxFailuresInWindow = obj.optInt("max_failures_in_window", 0),
        )
    }
}
