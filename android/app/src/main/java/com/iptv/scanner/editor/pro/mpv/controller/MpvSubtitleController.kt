package com.iptv.scanner.editor.pro.mpv.controller

import com.iptv.scanner.editor.pro.mpv.MpvIo

/**
 * 字幕子控制器：字幕可见性/延迟/缩放/位置/批量样式应用。
 */
class MpvSubtitleController(private val host: MpvControllerHost) {

    fun setSubVisibility(v: Boolean) =
        MpvIo.enqueue { MpvIo.setBoolean("sub-visibility", v) }

    fun toggleSubVisibility() =
        MpvIo.enqueue { MpvIo.command(arrayOf("cycle", "sub-visibility")) }

    fun setSubDelay(delaySec: Double) =
        MpvIo.enqueue { MpvIo.setDouble("sub-delay", delaySec) }

    fun adjustSubDelay(delta: Double) = MpvIo.enqueue {
        val cur = try { MpvIo.getDouble("sub-delay") ?: 0.0 } catch (_: Throwable) { 0.0 }
        MpvIo.setDouble("sub-delay", (cur + delta).coerceIn(-10.0, 10.0))
    }

    fun setSubScale(scale: Double) =
        MpvIo.enqueue { MpvIo.setDouble("sub-scale", scale.coerceIn(0.1, 10.0)) }

    fun setSubPos(pos: Int) =
        MpvIo.enqueue { MpvIo.setInt("sub-pos", pos.coerceIn(0, 100)) }

    fun applySubStyle(style: Map<String, String>) = MpvIo.enqueue {
        style.forEach { (k, v) -> MpvIo.setString("sub-$k", v) }
    }
}