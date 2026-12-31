package com.iptv.scanner.editor.pro.player.probe

import android.content.Context
import android.util.Log
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.diagnostics.TraceLog

/**
 * 取帧路径的设备级策略：这台设备还要不要用 `ImageReader` 取首帧。
 *
 * 背景（一加 PKR110 / Android 16 / c2.qti 现场，四份崩溃报告同一条栈）：
 * 4 参 `ImageReader.newInstance` 没有声明 CPU 可读 usage 时，高通解码器会交出私有格式
 * 缓冲（`0x7fa30c06`），`lockAsyncYCbCr` 返回 -22，plane 指针为空但容量非零，
 * 接着 ART 在 `NewDirectByteBuffer(NULL, cap>0)` 里直接 SIGABRT——Java 侧的 `try/catch`
 * 拦不住，一次进频道页就能把进程带走。
 *
 * 因此：
 * 1. [StreamProbe] 的取帧改成声明 CPU 可读 usage 的 5 参 `newInstance`（源头避开）；
 * 2. 读到画面后仍要校验平面/缓冲，任一项不可用就按失败处理，改走不经过 `ImageReader` 的
 *    回退路径；
 * 3. 只要这台设备上确认过一次「`ImageReader` 拿不到可读画面」，就把结论持久化下来，
 *    后续所有探针直接走回退路径，不再反复试同一条路。
 *
 * 开关按进程缓存一份，避免每条探针都读一次 SharedPreferences；`init` 在
 * `IptvApplication.onCreate` 里调用，早于任何探针。
 */
object ProbeFramePolicy {

    private const val TAG = "probe"

    /** 「此设备不使用 ImageReader 取帧」开关的键（与播放器设置同一个 SharedPreferences） */
    private const val KEY_DISABLE_IMAGE_READER = "probe_frame_disable_image_reader"

    /** 记下判定原因，现场只看 prefs/app.log 也能说清为什么停用 */
    private const val KEY_DISABLE_REASON = "probe_frame_disable_reason"

    @Volatile
    private var appContext: Context? = null

    /** null = 还没读过持久化值（进程内缓存，避免每条探针都读盘） */
    @Volatile
    private var imageReaderDisabled: Boolean? = null

    fun init(context: Context) {
        appContext = context.applicationContext
        imageReaderDisabled = null
    }

    /** 这台设备是否已经确认「ImageReader 取帧不可用」 */
    fun isImageReaderDisabled(): Boolean {
        imageReaderDisabled?.let { return it }
        val value = try {
            prefs()?.getBoolean(KEY_DISABLE_IMAGE_READER, false) ?: false
        } catch (_: Throwable) {
            false
        }
        imageReaderDisabled = value
        return value
    }

    /**
     * 记住「这台设备不用 ImageReader 取帧」，并落一条现场日志。
     *
     * 只在确认是设备级不可用（解码器给出私有格式、平面/缓冲拿不到）时调用；
     * 单纯的「这条流太慢没出帧」不算，那种下次还要照常尝试。
     */
    fun disableImageReader(reason: String) {
        if (imageReaderDisabled == true) return
        imageReaderDisabled = true
        Log.w(TAG, "ImageReader frame grab disabled on this device: $reason")
        TraceLog.warn(
            "probe",
            "本机 ImageReader 取帧不可用，后续探针改用 MMR 回退（原因：$reason）"
        )
        try {
            prefs()?.edit()
                ?.putBoolean(KEY_DISABLE_IMAGE_READER, true)
                ?.putString(KEY_DISABLE_REASON, reason.take(200))
                ?.apply()
        } catch (e: Throwable) {
            Log.w(TAG, "persist ImageReader policy failed: ${e.message}")
        }
    }

    /** 仅供调试/单测：撤销本进程的缓存结论 */
    internal fun resetCacheForTest() {
        imageReaderDisabled = null
    }

    private fun prefs() =
        appContext?.getSharedPreferences(UserPrefs.PREFS_NAME, Context.MODE_PRIVATE)
}
