package com.iptv.scanner.editor.pro.data

/** 音乐播放页的播放模式；只作用于音频频道，不会把下一首切到视频。 */
enum class MusicPlayMode(val label: String) {
    SEQUENTIAL("顺序播放"),
    SHUFFLE("随机播放"),
}
