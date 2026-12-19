package com.iptv.scanner.editor.pro.mpv

import `is`.xyz.mpv.MPVLib

/**
 * 低频媒体状态字段，供花屏定位复用现有 `[thumb]` / `surface-reuse-4k` / 首帧日志。
 *
 * 只在已有事件行上追加字段，不新增日志条数。调用方应位于后台线程；
 * getProperty* 是同步 JNI，避免放到主线程。
 */
internal fun mpvMediaTraceFields(
    includeSize: Boolean = false,
    canRead: (() -> Boolean)? = null,
): String {
    fun allowed(): Boolean = canRead?.invoke() != false

    fun text(name: String): String = if (!allowed()) {
        "?"
    } else {
        runCatching {
            MPVLib.getPropertyString(name)
        }.getOrNull().orEmpty().ifBlank { "?" }
    }

    fun number(name: String): Int = if (!allowed()) {
        0
    } else {
        runCatching {
            MPVLib.getPropertyInt(name)
        }.getOrNull() ?: 0
    }

    val voConfigured = if (!allowed()) {
        "?"
    } else {
        runCatching {
            MPVLib.getPropertyBoolean("vo-configured")
        }.getOrNull()?.toString() ?: "?"
    }

    val base = "pixel=${text("video-params/pixelformat")} " +
        "hwPixel=${text("video-params/hw-pixelformat")} " +
        "hwdec=${text("hwdec-current")} voConfigured=$voConfigured"
    if (!includeSize) return base

    val width = number("width")
    val height = number("height")
    return "$base size=${width}x$height"
}
