package com.iptv.scanner.editor.pro.media

import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player
import androidx.media3.common.SimpleBasePlayer
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture

/**
 * 把现有 mpv 播放器投影成 Media3 的 [Player]。
 *
 * 关键约束：这里不产生任何播放状态，只做两件事——
 * 1. 读 [MusicSessionHub.state] 组装 [State]（曲目/进度/播放中），供通知、锁屏、蓝牙取用；
 * 2. 把系统侧的播放/暂停/seek/上下曲回调翻译成 [MusicSessionHub] 命令，
 *    由 AppViewModel 落到既有的 nextMusic/prevMusic/togglePause 上。
 */
class MusicSessionPlayer(
    private val appLooper: Looper = Looper.getMainLooper(),
) : SimpleBasePlayer(appLooper) {

    companion object {
        private const val TAG = "MusicSessionPlayer"
    }

    private val handler = Handler(appLooper)

    private val hubStateListener: () -> Unit = {
        if (Looper.myLooper() == appLooper) {
            invalidateState()
        } else {
            handler.post { invalidateState() }
        }
    }

    init {
        MusicSessionHub.addStateListener(hubStateListener)
    }

    // -----------------------------------------------------------------
    // 状态投影
    // -----------------------------------------------------------------

    override fun getState(): State {
        val snapshot = MusicSessionHub.state.value
        val builder = State.Builder()

        val commands = Player.Commands.Builder()
            .add(Player.COMMAND_PLAY_PAUSE)
            .add(Player.COMMAND_PREPARE)
            .add(Player.COMMAND_STOP)
            .add(Player.COMMAND_GET_CURRENT_MEDIA_ITEM)
            .add(Player.COMMAND_GET_TIMELINE)
            .add(Player.COMMAND_GET_METADATA)
            .add(Player.COMMAND_SEEK_IN_CURRENT_MEDIA_ITEM)
            .add(Player.COMMAND_SEEK_BACK)
            .add(Player.COMMAND_SEEK_FORWARD)
        if (snapshot.tracks.size > 1) {
            commands.add(Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM)
            commands.add(Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM)
            commands.add(Player.COMMAND_SEEK_TO_NEXT)
            commands.add(Player.COMMAND_SEEK_TO_PREVIOUS)
        }
        builder.setAvailableCommands(commands.build())

        val playlist = snapshot.tracks.mapIndexed { idx, track ->
            MediaItemData.Builder("$idx:${track.url}")
                .setMediaItem(
                    MediaItem.Builder()
                        .setUri(track.url)
                        .setMediaMetadata(track.toMediaMetadata())
                        .build()
                )
                .setMediaMetadata(track.toMediaMetadata())
                .setDurationUs(if (track.durationMs > 0) track.durationMs * 1000 else C.TIME_UNSET)
                .setIsSeekable(true)
                .build()
        }
        builder.setPlaylist(playlist)
        if (playlist.isNotEmpty()) {
            builder.setCurrentMediaItemIndex(snapshot.index.coerceIn(0, playlist.lastIndex))
        }

        val playbackState = when {
            !snapshot.active || playlist.isEmpty() -> Player.STATE_IDLE
            snapshot.buffering -> Player.STATE_BUFFERING
            else -> Player.STATE_READY
        }
        builder.setPlaybackState(playbackState)
        builder.setPlayWhenReady(snapshot.playing, Player.PLAYBACK_SUPPRESSION_REASON_NONE)
        // media3 的 State 断言：IDLE/ENDED 时 isLoading 必须为 false。
        // 队列为空（本地音乐文件已被删除/缓存被清理）时状态是 IDLE，但 mpv 尚未加载文件，
        // buffering 为 true；直接透传会让 MediaSession 构造期间抛 IllegalArgumentException 崩溃。
        builder.setIsLoading(playbackState == Player.STATE_BUFFERING)
        builder.setContentPositionMs(snapshot.positionMs.coerceAtLeast(0L))
        builder.setSeekBackIncrementMs(10_000L)
        builder.setSeekForwardIncrementMs(10_000L)
        // 上一首/下一首都不做「回到开头」的语义，统一按队列切曲
        builder.setMaxSeekToPreviousPositionMs(0L)
        builder.setVolume(1f)
        // 音频用途/音乐内容类型：蓝牙与车机的 AVRCP 元数据按这个口径上报；
        // 焦点仍由 AudioFocusHelper 持有（会话侧 handleAudioFocus 默认 false）
        builder.setAudioAttributes(
            AudioAttributes.Builder()
                .setUsage(C.USAGE_MEDIA)
                .setContentType(C.AUDIO_CONTENT_TYPE_MUSIC)
                .build()
        )
        return builder.build()
    }

    private fun MusicSessionTrack.toMediaMetadata(): MediaMetadata {
        val metaBuilder = MediaMetadata.Builder()
            .setTitle(title.ifBlank { url.substringAfterLast('/') })
            .setArtist(artist.takeIf { it.isNotBlank() })
            .setAlbumTitle(album.takeIf { it.isNotBlank() })
            .setIsBrowsable(false)
            .setIsPlayable(true)
        artwork?.takeIf { it.isNotEmpty() }?.let {
            metaBuilder.setArtworkData(it, MediaMetadata.PICTURE_TYPE_FRONT_COVER)
        }
        return metaBuilder.build()
    }

    // -----------------------------------------------------------------
    // 命令处理（系统侧 → 现有播放器）
    // -----------------------------------------------------------------

    override fun handleSetPlayWhenReady(playWhenReady: Boolean): ListenableFuture<*> {
        if (playWhenReady) MusicSessionHub.play() else MusicSessionHub.pause()
        return Futures.immediateVoidFuture()
    }

    override fun handlePrepare(): ListenableFuture<*> = Futures.immediateVoidFuture()

    override fun handleStop(): ListenableFuture<*> {
        MusicSessionHub.stop()
        return Futures.immediateVoidFuture()
    }

    override fun handleRelease(): ListenableFuture<*> {
        MusicSessionHub.removeStateListener(hubStateListener)
        return Futures.immediateVoidFuture()
    }

    override fun handleSeek(
        mediaItemIndex: Int,
        positionMs: Long,
        seekCommand: Int,
    ): ListenableFuture<*> {
        val snapshot = MusicSessionHub.state.value
        if (mediaItemIndex != snapshot.index) {
            when (seekCommand) {
                Player.COMMAND_SEEK_TO_NEXT,
                Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM -> MusicSessionHub.next()
                Player.COMMAND_SEEK_TO_PREVIOUS,
                Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM -> MusicSessionHub.previous()
                else -> MusicSessionHub.skipTo(mediaItemIndex)
            }
            return Futures.immediateVoidFuture()
        }
        if (positionMs != C.TIME_UNSET && positionMs >= 0) {
            MusicSessionHub.seekTo(positionMs)
        }
        return Futures.immediateVoidFuture()
    }

    override fun handleSetVolume(volume: Float): ListenableFuture<*> {
        Log.d(TAG, "handleSetVolume ignored: volume is owned by mpv ($volume)")
        return Futures.immediateVoidFuture()
    }
}
