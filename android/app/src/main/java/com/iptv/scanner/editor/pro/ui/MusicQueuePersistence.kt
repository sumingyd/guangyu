package com.iptv.scanner.editor.pro.ui

import android.util.Log
import androidx.lifecycle.viewModelScope
import com.iptv.scanner.editor.pro.data.MusicPlayMode
import com.iptv.scanner.editor.pro.data.store.MusicQueueSnapshot
import com.iptv.scanner.editor.pro.data.store.MusicQueueStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/** 音乐队列落盘节流：位置每秒都在变，没必要每秒写一次 SharedPreferences */
private const val MUSIC_QUEUE_SAVE_INTERVAL_MS = 3_000L

/**
 * 音乐队列持久化：把队列顺序、随机序、当前位置存下来。
 *
 * 冷启动时按 URL 重锚定回当前音频频道（下标会随订阅重载漂移），
 * 并记住待恢复的曲目与进度；系统侧「继续播放」拿到的是同一份状态。
 * 字段语义与桌面端一致，见 [MusicQueueSnapshot]。
 */
internal fun AppViewModel.startMusicQueuePersistence() {
    if (musicQueueJob != null) return
    musicQueueJob = viewModelScope.launch(Dispatchers.Main.immediate) {
        // 频道列表就绪后再重锚定随机序，否则 URL→下标映射是空的
        runCatching { channels.first { it.isNotEmpty() } }.getOrNull() ?: return@launch
        restoreMusicQueueState()
        while (isActive) {
            saveMusicQueueState()
            delay(MUSIC_QUEUE_SAVE_INTERVAL_MS)
        }
    }
}

/** 保存当前音乐队列（节流；[force] 用于播放模式切换/退出这类必须落盘的时机） */
internal fun AppViewModel.saveMusicQueueState(force: Boolean = false) {
    // 只在音乐/音频播放时落盘：看视频时会把视频 URL 写进音乐队列，冷启动恢复就乱了
    if (!isAudioPlayback.value) return
    val now = System.currentTimeMillis()
    if (!force && now - musicQueueSavedAt < MUSIC_QUEUE_SAVE_INTERVAL_MS) return
    val all = channels.value
    val pool = musicChannelIndices()
    // 队列顺序 = 音乐页顺序播放的先后（音频频道在列表中的顺序）
    val order = pool.mapNotNull { all.getOrNull(it)?.url?.takeIf { url -> url.isNotEmpty() } }
    if (order.isEmpty()) return
    musicQueueSavedAt = now
    val currentUrl = currentPlaybackUrl
    val index = order.indexOf(currentUrl)
    userPrefs.setMusicQueueState(
        MusicQueueSnapshot(
            mode = if (_musicPlayMode.value == MusicPlayMode.SHUFFLE) {
                MusicQueueStore.MODE_SHUFFLE
            } else {
                MusicQueueStore.MODE_ALL
            },
            order = order,
            shuffleOrder = musicShuffleHistory.mapNotNull { all.getOrNull(it)?.url },
            index = index,
            currentUrl = currentUrl,
            positionMs = (mpv.timePos.value * 1000).toLong().coerceAtLeast(0L),
        )
    )
}

/** 冷启动重建：播放模式与随机序（按 URL 重锚定） */
internal fun AppViewModel.restoreMusicQueueState() {
    if (musicQueueRestored) return
    musicQueueRestored = true
    val snapshot = userPrefs.getMusicQueueState() ?: return
    val all = channels.value
    val urlToIdx = all.mapIndexedNotNull { idx, channel ->
        channel.url.takeIf { it.isNotEmpty() }?.let { it to idx }
    }.toMap()
    val pool = musicChannelIndices().toSet()

    _musicPlayMode.value = if (snapshot.mode == MusicQueueStore.MODE_SHUFFLE) {
        MusicPlayMode.SHUFFLE
    } else {
        MusicPlayMode.SEQUENTIAL
    }
    userPrefs.setMusicPlayMode(_musicPlayMode.value.ordinal)

    // 随机序只恢复仍然存在的音频频道，避免订阅重载后把视频频道混进音乐队列
    val history = snapshot.shuffleOrder.mapNotNull { urlToIdx[it] }.filter { it in pool }
    musicShuffleHistory.clear()
    musicShuffleHistory.addAll(history)
    musicShuffleBackStack.clear()

    Log.i(
        AppViewModel.TAG,
        "music queue restored: url=${snapshot.currentUrl} pos=${snapshot.positionMs}ms " +
            "index=${snapshot.index} shuffle=${history.size}"
    )
}
