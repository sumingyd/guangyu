package com.iptv.scanner.editor.pro.mpv.controller

import android.util.Log
import com.iptv.scanner.editor.pro.mpv.MpvIo

/**
 * 视频均衡子控制器：亮度/对比度/饱和度/色相/Gamma/反交错/旋转/翻转/裁剪/3D立体模式。
 */
class MpvVideoEqController(private val host: MpvControllerHost) {

    fun setDeinterlace(value: String) {
        // auto 必须原样交给 mpv：deinterlace=auto 才由 FFmpeg 检测隔行帧后再插滤镜；
        // 旧实现把 auto 映射成 yes，会导致逐行片源也被强制反交错。
        val mpvValue = when (value) {
            "auto" -> "auto"
            "yes" -> "yes"
            else -> "no"
        }
        MpvIo.enqueue {
            try {
                MpvIo.setString("deinterlace", mpvValue)
                Log.i(TAG, "setDeinterlace: value=$value → mpv=$mpvValue")
            } catch (e: Throwable) {
                Log.e(TAG, "setDeinterlace failed", e)
            }
        }
    }

    fun setBrightness(v: Int): Boolean {
        MpvIo.enqueue { MpvIo.setInt("brightness", v.coerceIn(-100, 100)) }
        return true
    }

    fun setContrast(v: Int): Boolean {
        MpvIo.enqueue { MpvIo.setInt("contrast", v.coerceIn(-100, 100)) }
        return true
    }

    fun setSaturation(v: Int): Boolean {
        MpvIo.enqueue { MpvIo.setInt("saturation", v.coerceIn(-100, 100)) }
        return true
    }

    fun setHue(v: Int): Boolean {
        MpvIo.enqueue { MpvIo.setInt("hue", v.coerceIn(-100, 100)) }
        return true
    }

    fun setGamma(v: Int): Boolean {
        MpvIo.enqueue { MpvIo.setInt("gamma", v.coerceIn(-100, 100)) }
        return true
    }

    fun setVideoRotate(degree: Int): Boolean {
        MpvIo.enqueue { MpvIo.setInt("video-rotate", degree) }
        return true
    }

    fun setVideoFlip(mode: String): Boolean {
        MpvIo.enqueue {
            MpvIo.command(arrayOf("vf", "remove", "@iptv_flip"))
            val filters = when (mode) {
                "horizontal" -> listOf("hflip")
                "vertical" -> listOf("vflip")
                "both" -> listOf("hflip", "vflip")
                else -> emptyList()
            }
            if (filters.isNotEmpty()) {
                val expr = "lavfi=[" + filters.joinToString(",") + "]"
                MpvIo.command(arrayOf("vf", "add", "@iptv_flip:$expr"))
            }
        }
        return true
    }

    fun setVideoCrop(x: Int, y: Int, w: Int, h: Int): Boolean {
        MpvIo.enqueue {
            MpvIo.command(arrayOf("vf", "remove", "@iptv_crop"))
            if (w > 0 && h > 0) {
                MpvIo.command(arrayOf("vf", "add", "@iptv_crop:crop=$w:$h:$x:$y"))
            }
        }
        return true
    }

    fun clearVideoCrop() {
        MpvIo.enqueue { MpvIo.command(arrayOf("vf", "remove", "@iptv_crop")) }
    }

    fun setVideoStereoMode(mode: String): Boolean {
        MpvIo.enqueue { MpvIo.setString("video-stereo-mode", mode) }
        return true
    }

    fun getVideoStereoMode(): String? {
        return MpvIo.getString("video-stereo-mode")
    }

    companion object {
        private const val TAG = "MpvController"
    }
}