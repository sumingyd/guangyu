package com.iptv.scanner.editor.pro.ui

import android.util.Log
import androidx.lifecycle.viewModelScope
import com.iptv.scanner.editor.pro.data.AudioMetadataReader
import com.iptv.scanner.editor.pro.media.MusicSessionCommandSink
import com.iptv.scanner.editor.pro.media.MusicSessionHub
import com.iptv.scanner.editor.pro.media.MusicSessionState
import com.iptv.scanner.editor.pro.media.MusicSessionTrack
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * 系统媒体会话与现有播放器之间的桥。
 *
 * - 上行（播放器 → 会话）：把音乐页当前曲目、队列、进度、播放状态投影成
 *   [MusicSessionState] 推给 [MusicSessionHub]，通知/锁屏/蓝牙只读这份投影；
 * - 下行（会话 → 播放器）：通知/耳机/车机的播放、暂停、上下曲、拖动都落到
 *   现有的 nextMusic/prevMusic/setPause/seekTo 上，不新建播放器、不另存队列指针。
 */
internal class AppMusicSessionSink(private val vm: AppViewModel) : MusicSessionCommandSink {

    override fun onSessionPlay() {
        if (!vm.isAudioPlayback.value) return
        vm.mpv.setPause(false)
    }

    override fun onSessionPause() {
        vm.mpv.setPause(true)
    }

    override fun onSessionSeekTo(positionMs: Long) {
        if (!vm.isAudioPlayback.value) return
        vm.mpv.seekTo(positionMs.coerceAtLeast(0L) / 1000.0)
    }

    override fun onSessionSkipTo(index: Int) {
        val pool = vm.musicChannelIndices()
        val channelIdx = pool.getOrNull(index) ?: return
        vm.playChannelDebounced(channelIdx)
    }

    override fun onSessionNext() {
        if (vm.isAudioPlayback.value) vm.nextMusic() else vm.nextChannel()
    }

    override fun onSessionPrevious() {
        if (vm.isAudioPlayback.value) vm.prevMusic() else vm.prevChannel()
    }

    override fun onSessionStop() {
        vm.stopPlay()
    }
}

/**
 * 启动媒体会话投影（幂等）。
 *
 * 进入音乐/音频播放时建立会话服务（通知 + 锁屏 + 蓝牙元数据），
 * 切到视频或停止播放时撤掉服务与通知。
 */
internal fun AppViewModel.startMusicSessionBridge() {
    if (musicSessionJob != null) return
    val sink = AppMusicSessionSink(this)
    musicSessionSink = sink
    MusicSessionHub.attachSink(sink)

    musicSessionJob = viewModelScope.launch(Dispatchers.Main.immediate) {
        // 离散事件：任一变化立即重新投影（Hub 内部有相等性判断，不会重复刷新通知）
        launch { isAudioPlayback.collect { publishMusicSessionState() } }
        launch { mpv.paused.collect { publishMusicSessionState() } }
        launch { mpv.fileLoaded.collect { publishMusicSessionState() } }
        launch { mpv.mediaTitle.collect { publishMusicSessionState() } }
        launch { mpv.duration.collect { publishMusicSessionState() } }
        launch { currentIdx.collect { publishMusicSessionState() } }
        launch { fileLoadSeq.collect { publishMusicSessionState() } }
        launch { channels.collect { publishMusicSessionState() } }
        // 进度：通知/锁屏只需要秒级精度，避免每帧都重建通知
        launch {
            while (isActive) {
                publishMusicSessionState()
                delay(1_000L)
            }
        }
    }
    Log.i(AppViewModel.TAG, "music session bridge started")
}

internal fun AppViewModel.stopMusicSessionBridge() {
    musicSessionJob?.cancel()
    musicSessionJob = null
    musicSessionSink?.let { MusicSessionHub.detachSink(it) }
    musicSessionSink = null
    MusicSessionHub.stopService(getApplication())
    MusicSessionHub.publish(MusicSessionState())
}

/** 把当前音乐播放状态投影到会话（只读现有状态，不改播放行为） */
internal fun AppViewModel.publishMusicSessionState() {
    val app = getApplication<android.app.Application>()
    val audioActive = isAudioPlayback.value && currentPlaybackUrl.isNotEmpty()

    if (!audioActive) {
        MusicSessionHub.stopService(app)
        MusicSessionHub.publish(MusicSessionState())
        return
    }

    val pool = musicChannelIndices()
    val all = channels.value
    val currentUrl = currentPlaybackUrl
    val currentChannelIdx = currentIdx.value
    val index = pool.indexOf(currentChannelIdx).let { if (it >= 0) it else pool.indexOfFirst { i -> all.getOrNull(i)?.url == currentUrl } }

    val tracks = pool.map { idx ->
        val channel = all.getOrNull(idx)
        val url = channel?.url ?: ""
        val displayName = if (channel != null) {
            channelDisplayName(channel, duplicateChannelNames(all))
        } else {
            url.substringAfterLast('/')
        }
        // 当前曲目附加内嵌标签/封面（异步补齐），其余只给频道名，避免整队列读标签
        musicSessionMetaCache[url]?.copy(
            title = musicSessionMetaCache[url]?.title?.takeIf { it.isNotBlank() } ?: displayName,
            durationMs = musicSessionMetaCache[url]?.durationMs?.takeIf { it > 0 } ?: 0L,
        ) ?: MusicSessionTrack(url = url, title = displayName.ifBlank { "正在播放" })
    }

    val currentTrack = tracks.getOrNull(index)
    if (currentTrack != null) ensureMusicSessionMetadata(currentTrack.url)

    val durationMs = when {
        musicSessionMetaCache[currentUrl]?.durationMs?.let { it > 0 } == true ->
            musicSessionMetaCache[currentUrl]!!.durationMs
        else -> (mpv.duration.value * 1000).toLong()
    }
    val state = MusicSessionState(
        tracks = tracks,
        index = index,
        playing = !mpv.paused.value && mpv.fileLoaded.value,
        buffering = !mpv.fileLoaded.value,
        positionMs = (mpv.timePos.value * 1000).toLong().coerceAtLeast(0L),
        durationMs = durationMs,
        active = true,
    )
    MusicSessionHub.publish(state)
    MusicSessionHub.startService(app)
}

/** 读取当前曲目的内嵌标签与封面（本地文件才有），完成后重新投影一次 */
internal fun AppViewModel.ensureMusicSessionMetadata(url: String) {
    if (url.isBlank() || musicSessionMetaCache.containsKey(url)) return
    val cached = musicSessionMetaCache[url]
    if (cached != null) return
    // 先占位，防止同一曲目在读取期间被重复拉起
    musicSessionMetaCache[url] = MusicSessionTrack(url = url, title = "")
    viewModelScope.launch(Dispatchers.IO) {
        val path = url.removePrefix("file://")
        // 本地音乐现在以 content:// 入列表（不再复制到私有目录），
        // 标签/封面直接用 Uri 读取，绝对路径沿用原逻辑
        val meta = when {
            path.startsWith("content://") ->
                AudioMetadataReader.readUri(getApplication(), android.net.Uri.parse(url), includeCover = true)
            path.startsWith("/") -> AudioMetadataReader.readLocal(path, includeCover = true)
            else -> null
        }
        val track = MusicSessionTrack(
            url = url,
            title = meta?.title?.takeIf { it.isNotBlank() } ?: "",
            artist = meta?.artist.orEmpty(),
            album = meta?.album.orEmpty(),
            durationMs = meta?.durationMs ?: 0L,
            artwork = meta?.embeddedCover,
        )
        withContext(Dispatchers.Main.immediate) {
            // 占位被清空标题时保留频道名（投影阶段会兜底）
            musicSessionMetaCache[url] = track
            publishMusicSessionState()
        }
    }
}
