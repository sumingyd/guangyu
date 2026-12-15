package com.iptv.scanner.editor.pro.media

/**
 * 系统媒体会话（MediaSession）对外暴露的曲目信息。
 *
 * 只做「现有播放器的投影」，不持有任何播放能力：字段由 AppViewModel 按
 * mpv 的 paused/time-pos/duration/media-title 与当前频道元数据填充。
 */
data class MusicSessionTrack(
    val url: String,
    val title: String,
    val artist: String = "",
    val album: String = "",
    val durationMs: Long = 0L,
    /** 内嵌封面原图字节；通知/锁屏由 Media3 的 BitmapLoader 解码 */
    val artwork: ByteArray? = null,
) {
    // data class 含 ByteArray 必须手写 equals/hashCode，否则 StateFlow 每次都会认为状态变化
    override fun equals(other: Any?): Boolean {
        if (this === other) return true
        if (other !is MusicSessionTrack) return false
        return url == other.url &&
            title == other.title &&
            artist == other.artist &&
            album == other.album &&
            durationMs == other.durationMs &&
            artwork.contentEquals(other.artwork)
    }

    override fun hashCode(): Int {
        var result = url.hashCode()
        result = 31 * result + title.hashCode()
        result = 31 * result + artist.hashCode()
        result = 31 * result + album.hashCode()
        result = 31 * result + durationMs.hashCode()
        result = 31 * result + (artwork?.contentHashCode() ?: 0)
        return result
    }
}

/**
 * 一次媒体会话快照。
 *
 * - [active] 为 false 时不显示通知、也不建立前台播放服务（当前不是音频播放场景）
 * - [tracks] 是音乐页可顺序前进/后退的队列（音频频道，顺序与音乐页一致）
 * - [index] 是当前曲目在 [tracks] 中的下标，-1 表示尚未起播
 */
data class MusicSessionState(
    val tracks: List<MusicSessionTrack> = emptyList(),
    val index: Int = -1,
    val playing: Boolean = false,
    val buffering: Boolean = false,
    val positionMs: Long = 0L,
    val durationMs: Long = 0L,
    val active: Boolean = false,
) {
    val currentTrack: MusicSessionTrack? get() = tracks.getOrNull(index)
}

/**
 * 会话命令落到现有播放器上的入口。
 *
 * 由 AppViewModel 实现（内部就是 nextMusic/prevMusic/togglePause/seekProgress），
 * 会话侧不另建播放状态，也不自行维护队列指针。
 */
interface MusicSessionCommandSink {
    fun onSessionPlay()
    fun onSessionPause()
    fun onSessionSeekTo(positionMs: Long)
    fun onSessionSkipTo(index: Int)
    fun onSessionNext()
    fun onSessionPrevious()
    fun onSessionStop()
}
