package com.iptv.scanner.editor.pro.diagnostics

import android.app.ActivityManager
import android.app.UiModeManager
import android.content.Context
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.media.MediaCodecInfo
import android.media.MediaCodecList
import android.os.Build
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.mpv.MPVView
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 设备能力快照（每次进程启动记录一行）。
 *
 * 目的：现场日志里没有机型/ABI/GLES/硬解能力，遇到「疑似容器/转译层」或
 * 「硬解初始化失败」时无法判断是设备能力问题还是代码问题。这里把判定所需的
 * 最小集合一次性落盘：机型指纹、ABI、GLES 版本、houdini 转译层、UI 模式、
 * 当前 vo/hwdec 默认值、常见视频 MIME 的硬件解码器。
 *
 * 只记录一次，且不包含任何用户隐私数据（无账号、无播放地址）。
 */
object DeviceProfile {
    private val logged = AtomicBoolean(false)

    private val VIDEO_MIMES = listOf(
        "video/avc", "video/hevc", "video/av01", "video/x-vnd.on2.vp9", "video/mp4v-es"
    )

    fun logOnce(context: Context) {
        if (!logged.compareAndSet(false, true)) return
        val app = context.applicationContext
        Thread({
            try {
                TraceLog.event("device", summary(app))
            } catch (t: Throwable) {
                TraceLog.warn("device", "设备能力采集失败: ${t.javaClass.simpleName}: ${t.message}")
            }
        }, "device-profile").start()
    }

    private fun summary(context: Context): String {
        val sb = StringBuilder()
        sb.append("${Build.MANUFACTURER} ${Build.MODEL}")
        sb.append(" device=${Build.DEVICE} product=${Build.PRODUCT} hardware=${Build.HARDWARE} board=${Build.BOARD}")
        sb.append(" android=${Build.VERSION.RELEASE}(API ${Build.VERSION.SDK_INT})")
        sb.append(" abis=${Build.SUPPORTED_ABIS.joinToString(",")}")
        sb.append(" fingerprint=${Build.FINGERPRINT}")
        sb.append(" gles=${glEsVersion(context)}")
        sb.append(" ui=${uiMode(context)}")
        sb.append(" screen=${screenSizeDp(context)}dp")
        sb.append(" houdini=${runCatching { MPVView.isHoudiniTranslation() }.getOrDefault(false)}")
        sb.append(" vo=${runCatching { UserPrefs.getInstance().getVo() }.getOrDefault("?")}")
        sb.append(" hwdec=${runCatching { UserPrefs.getInstance().getHwdec() }.getOrDefault("?")}")
        sb.append(" hwDecoders=${hardwareDecoders()}")
        return sb.toString()
    }

    private fun glEsVersion(context: Context): String = try {
        val am = context.getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager
        am?.deviceConfigurationInfo?.glEsVersion ?: "?"
    } catch (t: Throwable) {
        "?"
    }

    private fun uiMode(context: Context): String = try {
        val mode = (context.getSystemService(Context.UI_MODE_SERVICE) as? UiModeManager)?.currentModeType
        when (mode) {
            Configuration.UI_MODE_TYPE_TELEVISION -> "tv"
            Configuration.UI_MODE_TYPE_CAR -> "car"
            Configuration.UI_MODE_TYPE_DESK -> "desk"
            else -> if (context.packageManager.hasSystemFeature(PackageManager.FEATURE_TOUCHSCREEN)) "touch" else "other"
        }
    } catch (t: Throwable) {
        "?"
    }

    private fun screenSizeDp(context: Context): String {
        val c = context.resources.configuration
        return "${c.screenWidthDp}x${c.screenHeightDp}@${c.densityDpi}"
    }

    /** 是否硬件解码器：API 29+ 有 isHardwareAccelerated，Android 8.0/9 只能按编解码器名判断 */
    private fun isHardwareCodec(info: MediaCodecInfo): Boolean {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) return info.isHardwareAccelerated
        val name = info.name.lowercase()
        return !name.startsWith("omx.google.") && !name.startsWith("c2.android.") &&
            !name.contains(".sw.") && !name.contains("software")
    }

    /** 每种常见视频 MIME 的硬件解码器名；none 表示该机型没有硬解（容器里常见） */
    private fun hardwareDecoders(): String = try {
        val infos = MediaCodecList(MediaCodecList.REGULAR_CODECS).codecInfos
        VIDEO_MIMES.joinToString(";") { mime ->
            val names = infos
                .filter { info ->
                    !info.isEncoder && isHardwareCodec(info) &&
                        info.supportedTypes.any { it.equals(mime, ignoreCase = true) }
                }
                .map { it.name }
                .distinct()
            "${mime.substringAfter('/')}=${if (names.isEmpty()) "none" else names.joinToString(",")}"
        }
    } catch (t: Throwable) {
        "probe_failed(${t.javaClass.simpleName})"
    }
}
