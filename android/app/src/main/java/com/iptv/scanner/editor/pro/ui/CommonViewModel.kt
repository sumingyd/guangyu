package com.iptv.scanner.editor.pro.ui

import android.app.Application
import android.app.DownloadManager
import android.content.BroadcastReceiver
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.SystemClock
import android.provider.DocumentsContract
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.util.Log
import androidx.core.content.FileProvider
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.iptv.scanner.editor.pro.data.IptvChannel
import com.iptv.scanner.editor.pro.data.IptvEpgList
import com.iptv.scanner.editor.pro.data.IptvEpgProgram
import com.iptv.scanner.editor.pro.data.IptvEpgSource
import com.iptv.scanner.editor.pro.data.IptvGroup
import com.iptv.scanner.editor.pro.data.IptvRepository
import com.iptv.scanner.editor.pro.data.IptvSource
import com.iptv.scanner.editor.pro.data.IptvStatus
import com.iptv.scanner.editor.pro.data.MappingEntry
import com.iptv.scanner.editor.pro.data.ReminderItem
import com.iptv.scanner.editor.pro.data.RecentEntry
import com.iptv.scanner.editor.pro.data.ResumeItem
import com.iptv.scanner.editor.pro.data.BookmarkItem
import com.iptv.scanner.editor.pro.data.ChannelPlayerSettings
import com.iptv.scanner.editor.pro.data.MusicPlayMode
import com.iptv.scanner.editor.pro.data.AudioMetadataReader
import com.iptv.scanner.editor.pro.data.audioDisplayName
import com.iptv.scanner.editor.pro.data.cleanMediaTitle
import com.iptv.scanner.editor.pro.data.store.DvProfileRegistry
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.data.ScanResult
import com.iptv.scanner.editor.pro.data.ScanStatus
import com.iptv.scanner.editor.pro.data.SubtitleItem
import com.iptv.scanner.editor.pro.player.detectColorVerdict
import com.iptv.scanner.editor.pro.player.ColorInferenceState
import com.iptv.scanner.editor.pro.player.HlgInference
import com.iptv.scanner.editor.pro.player.HlgInferOutcome
import com.iptv.scanner.editor.pro.player.HlgPixelFormat
import com.iptv.scanner.editor.pro.player.HLG_INFER_COMPAT
import com.iptv.scanner.editor.pro.player.HLG_INFER_NEVER
import com.iptv.scanner.editor.pro.player.normalizeHlgInferMode
import com.iptv.scanner.editor.pro.player.IPTV_HLG_SDR_WHITE
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.mpv.MpvController
import com.iptv.scanner.editor.pro.mpv.controller.FilterApplyCheck
import com.iptv.scanner.editor.pro.mpv.controller.FilterApplyStatus
import com.iptv.scanner.editor.pro.player.CatchupHelper
import com.iptv.scanner.editor.pro.player.CatchupProgram
import com.iptv.scanner.editor.pro.player.ExoPlayerWrapper
import com.iptv.scanner.editor.pro.player.PlayMode
import com.iptv.scanner.editor.pro.player.SubPlayer
import com.iptv.scanner.editor.pro.player.SubPlayerState
import com.iptv.scanner.editor.pro.player.PlaybackState
import com.iptv.scanner.editor.pro.player.Player
import com.iptv.scanner.editor.pro.data.SpeedConfig
import com.iptv.scanner.editor.pro.player.PlayerCapabilities
import com.iptv.scanner.editor.pro.player.PlayerType
import com.iptv.scanner.editor.pro.player.ProgressHelper
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.GlobalScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import org.json.JSONArray
import org.json.JSONObject

internal fun AppViewModel.stopSpectrumSampling() {
    // 引用计数：仍有其他面板（分屏左列常驻频谱/音频可视化/屏保）在使用时不真正停止
    spectrumRefs = (spectrumRefs - 1).coerceAtLeast(0)
    if (spectrumRefs > 0) return
    spectrumJob?.cancel()
    spectrumJob = null
    visualizer?.enabled = false
    visualizer?.release()
    visualizer = null
    _audioSpectrum.value = FloatArray(AppViewModel.AUDIO_SPECTRUM_BANDS) { 0f }
}

internal fun AppViewModel.toggleLyricsPanel() {
    _lyricsOpen.value = !_lyricsOpen.value
    if (_lyricsOpen.value) {
        startLyricsSync()
    } else {
        stopLyricsSync()
        showControlsAutoHide()
    }
}

internal fun AppViewModel.loadLyricsFromUri(uri: String) {
    viewModelScope.launch {
        try {
            val app = getApplication<Application>()
            val content = withContext(kotlinx.coroutines.Dispatchers.IO) {
                if (uri.startsWith("content://")) {
                    app.contentResolver.openInputStream(android.net.Uri.parse(uri))?.bufferedReader()?.use { it.readText() }
                } else if (uri.startsWith("http")) {
                    java.net.URL(uri).readText()
                } else {
                    java.io.File(uri).readText()
                }
            } ?: run {
                showOsd("歌词", "无法读取文件")
                return@launch
            }
            parseLrc(content)
            lyricsOwnerUrl = currentPlaybackUrl
            showOsd("歌词", "已加载 ${_lyricsLines.value.size} 行")
        } catch (e: Exception) {
            showOsd("歌词", "加载失败: ${e.message}")
        }
    }
}

internal fun AppViewModel.parseLrc(content: String) {
    val pattern = Regex("""\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?]""")
    val timed = mutableListOf<LyricsLine>()
    content.lines().forEach { line ->
        val matches = pattern.findAll(line)
        if (matches.none()) return@forEach
        val lyricText = pattern.replace(line, "").trim()
        if (lyricText.isEmpty()) return@forEach
        matches.forEach { m ->
            val min = m.groupValues[1].toLongOrNull() ?: 0L
            val sec = m.groupValues[2].toLongOrNull() ?: 0L
            // [mm:ss.xx] 两位是厘秒、三位是毫秒（与 PC 端 parse_lrc 一致）
            val frac = m.groupValues[3]
            val ms = when (frac.length) {
                0 -> 0L
                1 -> (frac.toLongOrNull() ?: 0L) * 100
                2 -> (frac.toLongOrNull() ?: 0L) * 10
                else -> frac.take(3).toLongOrNull() ?: 0L
            }
            timed.add(LyricsLine((min * 60 + sec) * 1000 + ms, lyricText))
        }
    }
    if (timed.isNotEmpty()) {
        _lyricsUnsynced.value = false
        _lyricsLines.value = timed.sortedBy { it.time }
        _currentLyricLine.value = -1
        return
    }
    // 无时间轴歌词（ID3 USLT 等）：保留文本但不伪造时间轴，
    // 由界面整段静态展示，不再按 5 秒一行硬铺。
    val plain = content.lines()
        .map { it.trim() }
        .filter { it.isNotEmpty() }
        .map { LyricsLine(-1L, it) }
    _lyricsUnsynced.value = plain.isNotEmpty()
    _lyricsLines.value = plain
    _currentLyricLine.value = -1
}

internal fun AppViewModel.startLyricsSync() {
    // 引用计数：音乐页常驻歌词与歌词面板可能同时需要同步
    lyricsSyncRefs++
    if (lyricsSyncJob?.isActive == true) return
    lyricsSyncJob = viewModelScope.launch {
        while (true) {
            try {
                if (mpv.fileLoaded.value && _lyricsLines.value.isNotEmpty() && !_lyricsUnsynced.value) {
                    val posMs = (mpv.timePos.value * 1000).toLong()
                    val idx = _lyricsLines.value.indexOfLast { it.time <= posMs }
                    if (idx != _currentLyricLine.value) {
                        _currentLyricLine.value = idx
                    }
                }
            } catch (e: Exception) {
                // 忽略
            }
            kotlinx.coroutines.delay(200)
        }
    }
}

internal fun AppViewModel.stopLyricsSync() {
    lyricsSyncRefs = (lyricsSyncRefs - 1).coerceAtLeast(0)
    if (lyricsSyncRefs > 0) return
    lyricsSyncJob?.cancel()
    lyricsSyncJob = null
    _currentLyricLine.value = -1
}

/**
 * 音乐页自动加载歌词（与 PC 端 _auto_show_lyrics 对齐）：
 * 1) 优先读取音频内嵌歌词（mpv metadata）；
 * 2) 其次读取同目录同名 .lrc 文件；
 * 3) 已有歌词（用户手动加载）时不覆盖。
 */
internal fun AppViewModel.autoLoadLyricsForCurrentFile() {
    val url = currentPlaybackUrl
    if (url.isEmpty() || lyricsOwnerUrl == url) return
    // 换曲：先清掉上一首的歌词，避免任何情况下残留
    if (lyricsOwnerUrl.isNotEmpty() || _lyricsLines.value.isNotEmpty()) {
        resetLyricsState()
    }
    // mpv 还没切到这首时，metadata 要么仍是上一首、要么刚被清空，
    // 此时只清空显示，不占已读标记，等 FILE_LOADED 后的下一次调用再读。
    viewModelScope.launch {
        val text = withContext(kotlinx.coroutines.Dispatchers.IO) {
            // path 检查也放 IO：isMpvLoadedUrl 内部是同步 JNI getPropertyString
            if (!isMpvLoadedUrl(url)) return@withContext null
            readEmbeddedLyrics(url) ?: readSiblingLrc(url)
        }
        // 读取期间又换曲：丢弃过期结果
        if (currentPlaybackUrl != url) return@launch
        // 读不到（含 metadata 尚未就绪）不置已读标记，允许下次调用重试
        if (text.isNullOrBlank()) return@launch
        lyricsOwnerUrl = url
        parseLrc(text)
    }
}

private fun AppViewModel.resetLyricsState() {
    _lyricsLines.value = emptyList()
    _currentLyricLine.value = -1
    _lyricsUnsynced.value = false
}

/** mpv 当前真正加载的是否就是目标文件：切歌瞬间 path 仍指向上一首。 */
private fun AppViewModel.isMpvLoadedUrl(url: String): Boolean {
    // content:// 原始 URI 与 mpv 实际加载的缓存文件路径不可比，
    // 这里不拦，靠「读到内容才置已读标记」兜底。
    if (url.startsWith("content://")) return true
    val loaded = try { mpv.getPropertyString("path") } catch (_: Exception) { null }
    if (loaded.isNullOrBlank()) return false
    return normalizePlayPath(loaded) == normalizePlayPath(url)
}

private fun normalizePlayPath(path: String): String =
    path.removePrefix("file://").substringBefore('?').substringBefore('#')

/**
 * 从 mpv metadata 读取内嵌歌词（ID3 USLT / Vorbis LYRICS / MP4 ©lyr 等）。
 *
 * ffmpeg 把 ID3 的 USLT 导出成 `lyrics-<lang>`（如 lyrics-eng / lyrics-chi），
 * 裸键 `lyrics` 取不到，所以先遍历整份 metadata 做忽略大小写的 `lyrics*` 匹配，
 * 再用历史上用过的固定键兜底。
 */
private fun AppViewModel.readEmbeddedLyrics(url: String): String? {
    if (!ProgressHelper.isLocalFile(url)) return null
    val raw = try { mpv.getPropertyString("metadata") } catch (_: Exception) { null }
    if (!raw.isNullOrBlank()) {
        val obj = runCatching { JSONObject(raw) }.getOrNull()
        if (obj != null) {
            var langPrefixed: String? = null
            for (key in obj.keys()) {
                val value = obj.optString(key, "")
                if (value.isBlank()) continue
                val lower = key.lowercase(Locale.US)
                if (lower == "lyrics" || lower == "unsyncedlyrics" || lower == "synctext") {
                    return value
                }
                if (langPrefixed == null && lower.startsWith("lyrics")) langPrefixed = value
            }
            if (langPrefixed != null) return langPrefixed
        }
    }
    // mpv 的 by-key 查询本身忽略大小写，这里只留历史键名兜底
    val keys = listOf(
        "metadata/by-key/lyrics",
        "metadata/by-key/LYRICS",
        "metadata/by-key/unsyncedlyrics",
        "metadata/by-key/UNSYNCEDLYRICS"
    )
    for (key in keys) {
        val value = try { mpv.getPropertyString(key) } catch (_: Exception) { null }
        if (!value.isNullOrBlank()) return value
    }
    return null
}

/** 读取音频同目录同名 .lrc（PC 端外部歌词文件同款约定） */
private fun readSiblingLrc(url: String): String? {
    val path = url.removePrefix("file://").substringBefore('?').substringBefore('#')
    if (!path.startsWith("/")) return null
    val audio = java.io.File(path)
    val base = audio.nameWithoutExtension
    val dir = audio.parentFile ?: return null
    for (name in listOf("$base.lrc", "$base.LRC")) {
        val file = java.io.File(dir, name)
        if (file.isFile) {
            return try { file.readText() } catch (_: Exception) { null }
        }
    }
    return null
}

internal fun AppViewModel.clearLyrics() {
    resetLyricsState()
    showOsd("歌词", "已清除")
}

internal fun AppViewModel.openPlaylistFromUri(uri: String, name: String) {
    if (uri.startsWith("content://") || uri.startsWith("file://")) {
        val parsed = android.net.Uri.parse(uri)
        importPlaylist(parsed)
        return
    }
    viewModelScope.launch {
        showOsd("打开播放列表", name)
        try {
            val added = withContext(kotlinx.coroutines.Dispatchers.IO) {
                // addSource(url, name)：url 必须是内容 URI，name 是显示名
                repository.addSource(uri, name)
            }
            if (added.isSuccess) {
                addRecentFile(uri, name, "playlist")
                loadSources()
                loadChannels()
                showOsd("播放列表", "已导入: $name")
            } else {
                showOsd("播放列表", "导入失败")
            }
        } catch (e: Exception) {
            showOsd("播放列表", "错误: ${e.message}")
        }
    }
}

internal fun AppViewModel.setHdrMode(mode: HdrMode) {
    if (_hdrMode.value == mode) return
    userPrefs.setHdrMode(mode.name.lowercase())
    _hdrMode.value = mode
    // 立即应用到当前已加载的视频
    if (mpv.fileLoaded.value) {
        applyHdrOnFileLoaded()
    }
    val modeName = when (mode) {
        HdrMode.DISABLE -> "强制 SDR（不压缩高光）"
        HdrMode.TONEMAP -> "色调映射到 SDR"
        HdrMode.PASSTHROUGH -> "直通（需系统 HDR 开启）"
    }
    // 硬件直写 Surface 的 vo 没有色调映射属性，applyHdrOnFileLoaded 会直接跳过，
    // 这里不能再弹“已切换”的提示，否则用户以为生效了。
    // 用已观测的 actualVo（mpv observeProperty 回填），避免点击路径同步读 mpv 属性。
    val voUnsupported = actualVo.value == "mediacodec_embed"
    if (voUnsupported) {
        // 直写 Surface 由系统接管 HDR：直通只有在这条通路上才是真的直通
        if (mode == HdrMode.PASSTHROUGH) {
            showOsd("HDR 直通由硬解直写表面交给系统处理",
                if (isDeviceHdrSupported()) "当前屏幕支持 HDR" else "系统未声明 HDR 能力")
        } else {
            showOsd("HDR 模式：硬解直写表面不支持 GPU 色调映射", "可切换到 GPU 输出后生效")
            promptNeedsGpu("HDR 色调映射参数不生效")
        }
    } else if (mode == HdrMode.PASSTHROUGH) {
        showOsd("GPU 输出不支持真 HDR 直通", "将按色调映射输出；需要直通请用硬解直写表面")
    } else {
        showOsd("HDR 模式：$modeName")
    }
    Log.i(AppViewModel.TAG, "HDR 模式切换：$mode, voUnsupported=$voUnsupported")
}

internal fun AppViewModel.setColorCompatMode(enabled: Boolean) {
    if (_colorCompatMode.value == enabled) return
    userPrefs.setColorCompatMode(enabled)
    _colorCompatMode.value = enabled
    // 立即应用到当前已加载的视频（仅 gpu/gpu-next 生效；mediacodec_embed 没有色调映射属性）
    if (mpv.fileLoaded.value) {
        applyHdrOnFileLoaded()
    }
    showOsd("色彩兼容模式：${if (enabled) "开启" else "关闭"}")
    Log.i(AppViewModel.TAG, "色彩兼容模式切换：$enabled")
}

/**
 * 自动帧率：把「当前是直播还是点播」同步给 [com.iptv.scanner.editor.pro.player.AutoFrameRateController]。
 *
 * 只做分类同步，不主动改帧率；具体应用由 mpv 的 container-fps 观测触发。
 */
internal fun AppViewModel.startAutoFrameRateTracking() {
    if (autoFrameRateJob != null) return
    autoFrameRateJob = viewModelScope.launch {
        _playbackState.collect { state ->
            com.iptv.scanner.editor.pro.player.AutoFrameRateController.liveContent = state.mode.isLive
        }
    }
}

/**
 * 切换自动帧率（直播 / 点播各一个开关，默认关闭）。
 *
 * 打开后立即对当前内容生效（不重新 loadfile）：mpv 的 container-fps 变化会触发，
 * 这里主动补一次，避免停在旧窗口刷新率上。关掉时把窗口刷新率还原成系统默认。
 */
internal fun AppViewModel.setAutoFrameRate(live: Boolean, enabled: Boolean) {
    if (live) {
        if (_autoFrameRateLive.value == enabled) return
        userPrefs.setAutoFrameRateLive(enabled)
        _autoFrameRateLive.value = enabled
    } else {
        if (_autoFrameRateVod.value == enabled) return
        userPrefs.setAutoFrameRateVod(enabled)
        _autoFrameRateVod.value = enabled
    }
    if (mpv.fileLoaded.value) {
        com.iptv.scanner.editor.pro.player.AutoFrameRateController.liveContent = live
        mpvSingleton.refreshAutoFrameRateNow()
    }
    showOsd("自动帧率（${if (live) "直播" else "点播"}）：${if (enabled) "开启" else "关闭"}")
    Log.i(AppViewModel.TAG, "自动帧率切换：live=$live enabled=$enabled")
}

/**
 * 切换“坏包后只解关键帧”（默认关闭）。
 *
 * 关掉后由播放循环在下一个采样点把 vd-lavc-skipframe 还原成进入前的值，
 * 这里不直接写属性，避免在不知道原值（软解档位是 nonref）时写错。
 */
internal fun AppViewModel.setPacketLossSkipNonkey(enabled: Boolean) {
    if (_packetLossSkipNonkey.value == enabled) return
    userPrefs.setPacketLossSkipNonkey(enabled)
    _packetLossSkipNonkey.value = enabled
    Log.i(AppViewModel.TAG, "坏包等关键帧开关：$enabled")
}

/**
 * 切换全局 HLG 推断档位（auto / compat / never）。
 *
 * 立即对当前已加载的片源重新判定：命中就加 setparams 滤镜，取消就移除。
 */
internal fun AppViewModel.setHlgInferMode(mode: String) {
    val normalized = com.iptv.scanner.editor.pro.player.normalizeHlgInferMode(mode)
    if (_hlgInferMode.value == normalized) return
    userPrefs.setHlgInferMode(normalized)
    _hlgInferMode.value = normalized
    if (mpv.fileLoaded.value) {
        applyHdrOnFileLoaded(recheck = true)
    }
    showOsd("HLG 推断", when (normalized) {
        HLG_INFER_COMPAT -> "8 位近似（暗部可能轻微色带）"
        HLG_INFER_NEVER -> "不推断（排障）"
        else -> "自动"
    })
    Log.i(AppViewModel.TAG, "HLG 推断档位切换：$normalized")
    TraceLog.event("hdr", "HLG 推断档位切换 mode=$normalized active=${ColorInferenceState.active}")
}

/**
 * 读取 HLG 推断用的像素格式（保留原始值与属性状态）。
 *
 * 硬解时 `video-params/pixelformat` 只返回 `mediacodec`，位深在
 * `video-params/hw-pixelformat`（mpv v0.42.0 的底层硬解格式，如 p010/nv12）。
 * 只有主格式是 mediacodec 时才多读一次，软件格式保持原路径。
 *
 * `mediacodec` 是编解码器名而不是像素格式：hw-pixelformat 也拿不到时按未知处理，
 * 位深为 0，不再拿它去算位深。
 */
private fun resolveHlgPixelFormat(mpv: Player): HlgPixelFormat.Source = runCatching {
    val primary = mpv.getPropertyString("video-params/pixelformat")
    val hwRequested = primary?.trim()?.lowercase() == "mediacodec"
    val hardware = if (hwRequested) {
        mpv.getPropertyString("video-params/hw-pixelformat")
    } else {
        null
    }
    HlgPixelFormat.describe(primary, hardware, hwRequested, mpv.getPropertyString("video-format"))
}.getOrDefault(
    HlgPixelFormat.Source(
        pixelRaw = null,
        hwRaw = null,
        pixelState = HlgPixelFormat.PropState.UNAVAILABLE,
        hwState = HlgPixelFormat.PropState.NOT_REQUESTED,
        resolved = "",
    )
)

/**
 * HLG 自动推断：规则在共享 Python（utils/color_tags.py），Kotlin 只拿结论。
 *
 * 桥接调用**不再在主线程执行**：主线程只做缓存查询，未命中就转 [Dispatchers.IO]
 * 算一次，算完回主线程校验 fileLoadSeq/url 仍是当前路再重新走一遍本函数（此时命中缓存）。
 *
 * 返回 PENDING 表示结论还没算出来，调用方本次先不下结论（避免先按 SDR/WCG 应用一遍
 * 参数、结论回来再纠正，造成一段颜色错误）。
 */
internal fun AppViewModel.applyHlgInferenceIfNeeded(
    mpv: Player,
    gamma: String,
    prim: String,
    cm: String,
): HlgInferOutcome {
    val t0 = SystemClock.elapsedRealtime()
    // video-format 是编码名（hevc/h264），位深要看 video-params/pixelformat；
    // mediacodec 硬解时再退到 video-params/hw-pixelformat
    val pixelSource = resolveHlgPixelFormat(mpv)
    val pixelFormat = pixelSource.resolved
    val bitDepth = HlgPixelFormat.bitDepth(pixelFormat)
    val mode = com.iptv.scanner.editor.pro.player.normalizeHlgInferMode(_hlgInferMode.value)
    val override = currentHlgInferOverride ?: ""
    val key = hlgInferCache.keyOf(prim, cm, gamma, pixelFormat, mode, override)

    val cached = hlgInferCache.get(key)
    if (cached != null) {
        Log.i(
            AppViewModel.TAG,
            "HLG 推断: 缓存命中 key=$key applies=${cached.applies} " +
                "(读属性耗时=${SystemClock.elapsedRealtime() - t0}ms)"
        )
        TraceLog.event(
            "hdr",
            "HLG 推断 缓存命中 key=$key applies=${cached.applies} " +
                "tier=${cached.tier} 读属性耗时=${SystemClock.elapsedRealtime() - t0}ms " +
                "fileLoadSeq=${mpvLoadSeq(mpv)}"
        )
        return applyHlgDecision(mpv, cached)
    }

    // 同一个键已有请求在跑：不重复发起，本次也按 PENDING 处理
    if (hlgInferPendingKey == key) {
        Log.i(AppViewModel.TAG, "HLG 推断: 同键请求仍在后台计算，本次跳过 key=$key")
        TraceLog.event(
            "hdr",
            "HLG 推断 跳过（同键计算中） key=$key fileLoadSeq=${mpvLoadSeq(mpv)}"
        )
        return HlgInferOutcome.PENDING
    }
    hlgInferPendingKey = key
    val seq = mpvLoadSeq(mpv)
    val url = mpvPathForCurrentFile(mpv, seq)
    Log.i(AppViewModel.TAG, "HLG 推断: 缓存未命中，转后台计算 key=$key fileLoadSeq=$seq")
    TraceLog.event(
        "hdr",
        "HLG 像素格式 原始值 ${pixelSource.logText()} fileLoadSeq=$seq"
    )
    TraceLog.event(
        "hdr",
        "HLG 推断 缓存未命中 key=$key fileLoadSeq=$seq prim=$prim cm=$cm gamma=$gamma " +
            "fmt=$pixelFormat bit=$bitDepth mode=$mode"
    )
    viewModelScope.launch {
        val started = SystemClock.elapsedRealtime()
        val decision = withContext(Dispatchers.IO) {
            parseHlgInference(
                runCatching {
                    com.chaquo.python.Python.getInstance()
                        .getModule("android_bridge")
                        .callAttr(
                            "hlg_infer_decide", prim, cm, gamma, pixelFormat, mode, override,
                            bitDepth
                        )
                        .toString()
                }.getOrNull()
            )
        }
        val cost = SystemClock.elapsedRealtime() - started
        hlgInferCache.put(key, decision)
        if (hlgInferPendingKey == key) hlgInferPendingKey = null
        Log.i(
            AppViewModel.TAG,
            "HLG 推断: python 调用耗时=${cost}ms key=$key ok=${decision.ok} " +
                "applies=${decision.applies} tier=${decision.tier}"
        )
        TraceLog.event(
            "hdr",
            "HLG 推断 python 调用耗时=${cost}ms key=$key ok=${decision.ok} " +
                "applies=${decision.applies} tier=${decision.tier} fileLoadSeq=$seq",
            url
        )
        // 结论回来时校验仍是当前这一路，避免旧结论挂到新频道
        val stillCurrentSeq = mpvLoadSeq(mpv) == seq
        val stillCurrentUrl = mpvPathForCurrentFile(mpv, seq) == url
        if (!stillCurrentSeq || !stillCurrentUrl) {
            Log.i(
                AppViewModel.TAG,
                "HLG 推断: 结论已过期，丢弃 key=$key " +
                    "(seq $seq→${mpvLoadSeq(mpv)}, url 相同=$stillCurrentUrl)"
            )
            TraceLog.warn(
                "hdr",
                "HLG 推断 结论已过期丢弃 key=$key seq=$seq→${mpvLoadSeq(mpv)} " +
                    "urlSame=$stillCurrentUrl applies=${decision.applies}",
                url
            )
            return@launch
        }
        // 走一遍完整判定：这次会命中缓存，滤镜/徽章/参数只应用一次
        applyHdrOnFileLoaded(recheck = true)
    }
    return HlgInferOutcome.PENDING
}

/** 把 Python 返回的 JSON 解析成纯数据；解析失败按“桥接失败”处理 */
private fun parseHlgInference(raw: String?): HlgInference {
    if (raw.isNullOrBlank()) return HlgInference.FAILED
    return runCatching {
        val obj = org.json.JSONObject(raw)
        if (obj.has("error")) return HlgInference.FAILED
        val applies = obj.optBoolean("applies", false)
        HlgInference(
            ok = true,
            applies = applies,
            hit = obj.optBoolean("hit", false),
            tier = if (applies) obj.optString("tier", "") else "",
            mode = obj.optString("mode", ""),
            bitDepth = obj.optInt("bit_depth", 0),
            reasonText = obj.optString("reason_text", ""),
        )
    }.getOrDefault(HlgInference.FAILED)
}

/**
 * 把结论落到播放参数上（只在主线程调用）：挂/摘 HLG 滤镜、必要时改 hwdec、更新徽章。
 * 返回 true 表示已按 IPTV 推断的 HLG 接管渲染（调用方跳过 WCG/SDR 分支）。
 */
private fun AppViewModel.applyHlgDecision(mpv: Player, decision: HlgInference): HlgInferOutcome {
    val decisionStart = SystemClock.elapsedRealtime()
    val applies = decision.ok && decision.applies
    val oldActive = ColorInferenceState.active
    val loadSeq = mpvLoadSeq(mpv)
    TraceLog.event(
        "hdr",
        "HLG 应用 开始 applies=$applies ok=${decision.ok} hit=${decision.hit} " +
            "tier=${decision.tier} active=$oldActive fileLoadSeq=$loadSeq"
    )
    ColorInferenceState.active = applies
    ColorInferenceState.tier = if (applies) decision.tier else ""
    if (oldActive != applies) {
        // 徽章下一次重组才会真正出现；这里记录状态翻转时刻，便于和 [main-slow] 对齐
        TraceLog.event(
            "hdr",
            "HLG 徽章状态 active $oldActive→$applies at=${SystemClock.elapsedRealtime()} " +
                "applies=$applies tier=${decision.tier} fileLoadSeq=$loadSeq"
        )
    }
    // 没命中就清掉上一条流留下的滤镜，避免跨频道串味
    if (!applies) {
        if (hlgInferFilterActive) {
            timedHlgMpvCall(mpv, "command(vf remove $HLG_INFER_FILTER_LABEL)") {
                mpv.command(arrayOf("vf", "remove", HLG_INFER_FILTER_LABEL))
            }
            hlgInferFilterActive = false
            Log.i(AppViewModel.TAG, "HLG 推断：取消滤镜（本片源不再命中）")
        }
        val resolvedMode = decision.mode.ifEmpty { normalizeHlgInferMode(_hlgInferMode.value) }
        if (decision.hit && resolvedMode == HLG_INFER_NEVER
            && currentHlgInferOverride.isNullOrEmpty()
            && !runCatching { userPrefs.isHlgInferHintShown() }.getOrDefault(true)
        ) {
            // 只提示一次，且不修改任何播放参数
            runCatching { userPrefs.setHlgInferHintShown(true) }
            timedHlgOsd(mpv, "该流可能缺少 HLG 色彩标识") {
                showOsd("该流可能缺少 HLG 色彩标识", "可在播放器设置里把 HLG 推断改为“自动”")
            }
            Log.i(AppViewModel.TAG, "HLG 推断：检测到疑似 HLG 流，但档位为不推断（仅提示一次）")
        }
        TraceLog.event(
            "hdr",
            "HLG 应用 结束 outcome=NOT_APPLIED 总耗时=${SystemClock.elapsedRealtime() - decisionStart}ms " +
                "fileLoadSeq=$loadSeq"
        )
        return HlgInferOutcome.NOT_APPLIED
    }

    if (!hlgInferFilterActive) {
        // lavfi 滤镜需要 copy-back，原生硬解(auto)拿不到帧数据
        val hwdec = timedHlgMpvCall(mpv, "getPropertyString(hwdec)") {
            mpv.getPropertyString("hwdec") ?: ""
        }.getOrDefault("")
        if (hwdec == "auto") {
            timedHlgMpvCall(mpv, "setPropertyString(hwdec=auto-copy)") {
                mpv.setPropertyString("hwdec", "auto-copy")
            }
            Log.i(AppViewModel.TAG, "HLG 推断需要视频滤镜，硬解 auto → auto-copy")
        }
        timedHlgMpvCall(mpv, "command(vf add $HLG_INFER_FILTER)") {
            mpv.command(arrayOf("vf", "add", HLG_INFER_FILTER))
        }
        hlgInferFilterActive = true
    }
    if (decision.tier == HLG_INFER_COMPAT) {
        timedHlgOsd(mpv, "HLG（IPTV 推断·8bit 近似）") {
            showOsd("HLG（IPTV 推断·8bit 近似）", "暗部可能有轻微色带")
        }
        Log.w(AppViewModel.TAG, "HLG 推断命中 8 位近似档：${decision.reasonText}")
        TraceLog.warn(
            "hdr",
            "HLG 推断已应用 8bit 近似档 tier=${decision.tier} bit=${decision.bitDepth} " +
                "reason=${decision.reasonText} fileLoadSeq=${mpvLoadSeq(mpv)}"
        )
    } else {
        timedHlgOsd(mpv, "HLG（IPTV 推断）") {
            showOsd("HLG（IPTV 推断）")
        }
        Log.i(AppViewModel.TAG, "HLG 推断命中 ${decision.bitDepth}bit：${decision.reasonText}")
        TraceLog.event(
            "hdr",
            "HLG 推断已应用 tier=${decision.tier} bit=${decision.bitDepth} " +
                "reason=${decision.reasonText} fileLoadSeq=${mpvLoadSeq(mpv)}"
        )
    }
    TraceLog.event(
        "hdr",
        "HLG 应用 结束 outcome=APPLIED 总耗时=${SystemClock.elapsedRealtime() - decisionStart}ms " +
            "fileLoadSeq=$loadSeq"
    )
    return HlgInferOutcome.APPLIED
}

/** HLG 应用路径上的 mpv 同步调用计时；异常语义与原 runCatching 保持一致。 */
private inline fun <T> timedHlgMpvCall(
    mpv: Player,
    call: String,
    block: () -> T,
): Result<T> {
    val started = SystemClock.elapsedRealtime()
    val result = runCatching(block)
    TraceLog.event(
        "hdr",
        "HLG 应用 mpv $call 耗时=${SystemClock.elapsedRealtime() - started}ms " +
            "ok=${result.isSuccess} fileLoadSeq=${mpvLoadSeq(mpv)}"
    )
    return result
}

/** 记录 HLG 徽章/OSD 触发时刻；showOsd 本身只更新状态，实际绘制在下一帧。 */
private inline fun AppViewModel.timedHlgOsd(
    mpv: Player,
    title: String,
    block: () -> Unit,
) {
    val started = SystemClock.elapsedRealtime()
    block()
    TraceLog.event(
        "hdr",
        "HLG OSD 显示 title=$title 耗时=${SystemClock.elapsedRealtime() - started}ms " +
            "at=${SystemClock.elapsedRealtime()} fileLoadSeq=${mpvLoadSeq(mpv)}"
    )
}

internal fun AppViewModel.setVisualizerStyle(style: Int) {
    val value = style.coerceIn(0, 3)
    if (_visualizerStyle.value == value) return
    userPrefs.setMusicVisualizerStyle(value)
    _visualizerStyle.value = value
    showOsd("可视化风格", MusicVisualizerStyle.of(value).label)
    Log.i(AppViewModel.TAG, "音乐可视化风格切换：$value")
}

internal fun AppViewModel.toggleMusicPlayMode() {
    val next = if (_musicPlayMode.value == MusicPlayMode.SHUFFLE) {
        MusicPlayMode.SEQUENTIAL
    } else {
        MusicPlayMode.SHUFFLE
    }
    _musicPlayMode.value = next
    userPrefs.setMusicPlayMode(next.ordinal)
    musicShuffleHistory.clear()
    musicShuffleBackStack.clear()
    // 模式切换立即落盘：否则杀进程重进会回到上一次周期性保存时的模式与随机序
    saveMusicQueueState(force = true)
    showOsd("播放模式", next.label)
    Log.i(AppViewModel.TAG, "音乐播放模式切换：${next.label}")
}

/** 片源参数复查节奏（与 PC 端 MpvHdr._RECHECK_DELAYS_MS 保持一致） */
private val HDR_RECHECK_DELAYS_MS = longArrayOf(700, 1600, 3200)

/** HLG 推断结论缓存（进程内，避免同一片源反复跨语言调用） */
private val hlgInferCache = com.iptv.scanner.editor.pro.player.HlgInferenceCache()

/** 正在后台计算的缓存键，避免同一结论并发重复调用 */
private var hlgInferPendingKey: String? = null

/** 当前文件的 path 记忆：700/1600/3200ms 复查时不必每次再读一次 mpv 属性 */
@Volatile
private var hdrPathMemoSeq: Int = Int.MIN_VALUE

@Volatile
private var hdrPathMemo: String = ""

/** 当前加载序号：只有 MpvController 暴露，Exo 返回 -1（不参与记忆） */
private fun mpvLoadSeq(mpv: Player): Int =
    (mpv as? com.iptv.scanner.editor.pro.mpv.MpvController)?.fileLoadSeq?.value ?: -1

private fun AppViewModel.mpvPathForCurrentFile(mpv: Player, seq: Int): String {
    if (seq != -1 && hdrPathMemoSeq == seq) return hdrPathMemo
    val value = runCatching { mpv.getPropertyString("path") ?: "" }.getOrDefault("")
    if (seq != -1) {
        hdrPathMemoSeq = seq
        hdrPathMemo = value
    }
    return value
}

// 杜比视界能力三态：探测不到时是 UNKNOWN，不能当成“支持”，也不能当成“不支持”后
// 放心输出 DV；未知与不支持走同一条基础层安全路径。
internal const val DV_SUPPORTED = "supported"
internal const val DV_UNSUPPORTED = "unsupported"
internal const val DV_UNKNOWN = "unknown"

/** HLG 推断滤镜：让 mpv 按 HLG 解释没有声明传递函数的 BT.2020 片源 */
internal const val HLG_INFER_FILTER_LABEL = "@iptv_hlg"
internal const val HLG_INFER_FILTER =
    "$HLG_INFER_FILTER_LABEL:lavfi=[setparams=color_primaries=bt2020:" +
        "colorspace=bt2020nc:color_trc=arib-std-b67]"

/**
 * 屏幕链路能否把杜比视界原样送出去。
 * 只有面板声明支持 DV 才继续看输出通路是否直写，二者缺一都按不支持处理。
 */
internal fun AppViewModel.dolbyVisionPanelState(): String {
    dvPanelOverride?.let { if (it in listOf(DV_SUPPORTED, DV_UNSUPPORTED, DV_UNKNOWN)) return it }
    return try {
        val display = (getApplication() as android.app.Application)
            .getSystemService(android.content.Context.WINDOW_SERVICE)
            .let { it as? android.view.WindowManager }
            ?.defaultDisplay
        val types = display?.hdrCapabilities?.supportedHdrTypes ?: IntArray(0)
        // HDR_TYPE_DOLBY_VISION = 1
        if (types.contains(1)) DV_SUPPORTED else DV_UNSUPPORTED
    } catch (_: Throwable) {
        DV_UNKNOWN
    }
}

/** 渲染器能否把杜比视界正确转换成 PQ/SDR（与面板能力无关）。 */
internal fun dolbyVisionConvertState(vo: String): String =
    if (vo == "gpu-next") DV_SUPPORTED else DV_UNKNOWN

/**
 * 片源杜比视界 profile：开发者强制值 → 设置项 → 扫描阶段按播放地址登记的 profile。
 *
 * 内核不暴露 profile（直写路径连 DV 标记都读不到），p5 与 p8/p7 的处理差异只能靠
 * 扫描阶段的结果带进来；拿不到时返回 null，按“未知”走基础层安全路径。
 */
internal fun AppViewModel.resolveDvProfile(url: String): Int? {
    dvProfileOverride?.let { return it }
    runCatching { userPrefs.getDvProfileOverride() }.getOrNull()?.let { return it }
    DvProfileRegistry.get(url)?.let { return it }
    // 扫描阶段由 Python 验证器读出的 profile 登记在 utils.hdr_detect 里（同一进程），
    // 通过桥接取回并缓存，避免每次判定都跨语言调用
    if (url.isEmpty()) return null
    return runCatching {
        val value = com.chaquo.python.Python.getInstance()
            .getModule("android_bridge").callAttr("get_dv_profile", url).toInt()
        if (value > 0) {
            DvProfileRegistry.put(url, value)
            value
        } else null
    }.getOrNull()
}

/**
 * 参数未就绪时安排下一次复查；返回 false 表示次数已用尽，调用方按非 HDR 处理。
 */
internal fun AppViewModel.scheduleHdrRecheck(): Boolean {
    if (hdrRecheckAttempts >= HDR_RECHECK_DELAYS_MS.size) return false
    val waitMs = HDR_RECHECK_DELAYS_MS[hdrRecheckAttempts]
    hdrRecheckAttempts++
    hdrRecheckJob?.cancel()
    hdrRecheckJob = viewModelScope.launch {
        delay(waitMs)
        applyHdrOnFileLoaded(recheck = true)
    }
    Log.i(AppViewModel.TAG, "HDR 检测：片源参数未就绪，${waitMs}ms 后复查")
    return true
}

/**
 * FILE_LOADED 后一次性读取的 HDR 相关属性。
 *
 * 之前这些读取直接在 `applyHdrOnFileLoaded` 里做，而该函数会被 Compose 的
 * `doFrame` 回调调用；坏流或 4K 起播时单次读取实测 331ms，直接造成
 * 571ms 的 `[main-slow]`。现在统一在后台线程读快照，主线程只做判定与 UI。
 */
internal data class HdrProbeSnapshot(
    val vo: String,
    val colormatrix: String,
    val gamma: String,
    val primaries: String,
    val sigPeak: Double,
    val dvUrl: String,
)

private fun AppViewModel.readHdrProbeSnapshot(mpv: Player): HdrProbeSnapshot {
    val t0 = SystemClock.elapsedRealtime()
    val seq = mpvLoadSeq(mpv)
    val probe = HdrProbeSnapshot(
        vo = runCatching { mpv.getPropertyString("vo") ?: "" }.getOrDefault(""),
        colormatrix = runCatching { mpv.getPropertyString("video-params/colormatrix") ?: "" }
            .getOrDefault("").lowercase(),
        gamma = runCatching { mpv.getPropertyString("video-params/gamma") ?: "" }
            .getOrDefault("").lowercase(),
        primaries = runCatching { mpv.getPropertyString("video-params/primaries") ?: "" }
            .getOrDefault("").lowercase(),
        sigPeak = runCatching { mpv.getPropertyDouble("video-params/sig-peak") ?: 0.0 }
            .getOrDefault(0.0),
        dvUrl = mpvPathForCurrentFile(mpv, seq),
    )
    val cost = SystemClock.elapsedRealtime() - t0
    if (cost > 50) {
        TraceLog.warn(
            "hdr",
            "HDR 参数读取耗时=${cost}ms（后台线程，不阻塞主线程） fileLoadSeq=$seq"
        )
    } else {
        TraceLog.event("hdr", "HDR 参数读取耗时=${cost}ms（后台线程） fileLoadSeq=$seq")
    }
    return probe
}

/**
 * HDR 应用入口：属性读取放到 IO 线程，读完回主线程只做判定与状态更新。
 * 同一 fileLoadSeq + 模式 + recheck 的重复调用（Compose 重组）会被合并。
 */
internal fun AppViewModel.applyHdrOnFileLoaded(recheck: Boolean = false) {
    val mpv = this.mpv
    if (!mpv.fileLoaded.value) return
    val key = "${mpvLoadSeq(mpv)}|$recheck|${_hdrMode.value}|${_colorCompatMode.value}"
    if (!hdrProbeInFlight.add(key)) return
    viewModelScope.launch {
        try {
            val probe = withContext(Dispatchers.IO) { readHdrProbeSnapshot(mpv) }
            if (!mpv.fileLoaded.value) return@launch
            applyHdrOnFileLoadedWithProbe(recheck, probe)
        } finally {
            hdrProbeInFlight.remove(key)
        }
    }
}

private fun AppViewModel.applyHdrOnFileLoadedWithProbe(
    recheck: Boolean,
    probe: HdrProbeSnapshot,
) {
    val mode = _hdrMode.value
    val mpv = this.mpv
    if (!mpv.fileLoaded.value) return
    // 新一次加载（或用户切换模式）重新开始计数，避免上一次的复查预算残留
    if (!recheck) {
        hdrRecheckJob?.cancel()
        hdrRecheckAttempts = 0
        // 新片源先清掉上一条流的推断结论，避免徽标/媒体信息串台
        ColorInferenceState.active = false
        ColorInferenceState.tier = ""
    }

    val currentVo = probe.vo
    if (currentVo == "mediacodec_embed") {
        // 直写表面是唯一可能把杜比视界原样送屏的通路，这里只做能力判定与留痕。
        // FILE_LOADED 时 video-params 可能尚未就绪，和 GPU 路径一样先延时复查。
        val cmEmbed = probe.colormatrix
        // 直写路径读不到杜比标记（硬件解码只报容器矩阵），profile 只能来自扫描阶段，
        // 否则 p5 永远进不了“必须单独处理”的分支。
        val dvUrlEmbed = probe.dvUrl
        val profile = resolveDvProfile(dvUrlEmbed)
        val isDvEmbed = cmEmbed.contains("dolbyvision") || cmEmbed.contains("dovi") || profile != null
        // 直写路径不应用任何 HDR 参数，但杜比判定要拿到稳定后的 colormatrix。
        // 文件刚加载时色彩参数可能还是上一段的值/尚未就绪，按与 GPU 路径相同的节奏复查。
        if (!isDvEmbed && scheduleHdrRecheck()) {
            Log.i(AppViewModel.TAG, "杜比视界：直写路径色彩参数未就绪，延时复查")
            return
        }
        if (isDvEmbed) {
            val panel = dolbyVisionPanelState()
            val path = when {
                panel == DV_SUPPORTED -> "dv-passthrough"
                // 直写通路没有渲染器转换能力，p5 没有 HDR10 兼容基础层，只能如实告警
                profile == 5 -> "base-warn"
                else -> "base"
            }
            lastDvDecision = "profile=${profile ?: "未知"}, 面板=$panel, 转换=不适用(直写), 路径=$path"
            Log.i(AppViewModel.TAG, "杜比视界: $lastDvDecision")
            if (path == "base-warn") {
                showOsd("杜比视界 profile 5：当前设备无法正确转换，颜色可能异常")
            }
        }
        // 推断判定仍然要做：直写表面挂不了滤镜，只能标注并给出切 GPU 的入口，
        // 让用户知道“没变白是因为没推断”，而不是以为片源本身正常。
        detectHlgOnEmbed(mpv)
        Log.i(AppViewModel.TAG, "HDR 配置：跳过，vo=mediacodec_embed 不支持 GPU 色调映射属性")
        return
    }

    // 色彩兼容模式：强制保守的 SDR 参数（默认关闭，不影响现有正常用户画面）
    if (_colorCompatMode.value) {
        applyColorCompatConfig(mpv)
        Log.i(AppViewModel.TAG, "HDR 配置：色彩兼容模式 → 保守 SDR 参数（不做 HDR 直通）")
        return
    }

    try {
        // 属性已在后台线程读好（readHdrProbeSnapshot），这里只做判定
        val gamma = probe.gamma
        val prim = probe.primaries
        val cm = probe.colormatrix
        val peak = probe.sigPeak
        val dvUrl = probe.dvUrl

        // FILE_LOADED 时 video-params 可能尚未就绪（gamma 为空但 primaries 已有值时
        // 极易被误判成 WCG/SDR）。空值直接下结论会把 HDR/杜比片源按 SDR 输出，
        // 与菜单选中的模式不一致；按 PC 端同样的节奏延时复查，次数用尽才按非 HDR 处理。
        if (gamma.isEmpty() && scheduleHdrRecheck()) return
        hdrRecheckAttempts = HDR_RECHECK_DELAYS_MS.size

        // 与 PC 端 utils/color_tags.py 同一套规则：峰值 0 的 BT.2020+SDR 视为可疑
        // 标签，不再判 WCG；峰值 >1 的 BT.2020 按 HLG 兜底且渲染也走 HLG。
        val verdict = detectColorVerdict(cm, gamma, peak, prim)
        // HLG 推断：规则本体在 utils/color_tags.py（通过桥接调用），命中也只加滤镜，
        // 不改模式设置；档位为“不推断”时最多提示一次。
        // 桥接已转后台：结论未就绪时返回 PENDING，本次先不下结论，等结论回来重走一遍，
        // 避免“先按 SDR/WCG 应用一遍、再被 HLG 纠正”造成一段颜色错误。
        val hlgOutcome = applyHlgInferenceIfNeeded(mpv, gamma, prim, cm)
        if (hlgOutcome == HlgInferOutcome.PENDING) {
            Log.i(
                AppViewModel.TAG,
                "HDR 检测: HLG 推断已转后台，本次不应用参数（gamma=$gamma prim=$prim cm=$cm）"
            )
            return
        }
        val iptvHlg = hlgOutcome == HlgInferOutcome.APPLIED
        val isPq = !iptvHlg && verdict.baseTransfer == "pq"
        val isHlg = iptvHlg || verdict.baseTransfer == "hlg"
        val isHdr = iptvHlg || verdict.hdrType == "HDR10" || verdict.hdrType == "HDR10+" ||
            verdict.hdrType == "HLG" || verdict.hdrType == "DV"
        val isWcg = !iptvHlg && verdict.hdrType == "WCG"
        // 杜比视界：mpv 把 DV 片源的 colormatrix 报成 dolbyvision；有些通路读不到这个
        // 标记，此时以扫描阶段登记的 profile 为准（仅在确认是 HDR 基础层时采信，
        // 避免同一地址内容变化后旧 profile 把 SDR 误判成杜比）
        val profile = resolveDvProfile(dvUrl)
        val isDv = verdict.hdrType == "DV" || (profile != null && isHdr)

        Log.i(AppViewModel.TAG, "HDR 检测：gamma=$gamma, primaries=$prim, sig_peak=$peak, " +
            "type=${verdict.hdrType}, isHdr=$isHdr, isWcg=$isWcg, isPq=$isPq, " +
            "isHlg=$isHlg, isDv=$isDv, suspicious=${verdict.suspicious}, " +
            "iptvHlg=$iptvHlg")
        if (verdict.suspicious) {
            Log.w(AppViewModel.TAG, "色彩标签可疑：${verdict.reason}")
            showOsd("色彩标签可疑，已保留 BT.2020")
        }

        if (isDv) {
            // 双维度判定：面板能否原样送屏、渲染器能否正确转换；unknown 与 unsupported
            // 走同一条基础层安全路径，绝不“猜一把”去输出 DV
            val panel = dolbyVisionPanelState()
            val convert = dolbyVisionConvertState(currentVo)
            val path = when {
                panel == DV_SUPPORTED && (currentVo == "mediacodec_embed") -> "dv-passthrough"
                profile == 5 && convert != DV_SUPPORTED -> "base-warn"
                else -> "base"
            }
            lastDvDecision = "profile=${profile ?: "未知"}, 面板=$panel, 转换=$convert, 路径=$path"
            Log.i(AppViewModel.TAG, "杜比视界: $lastDvDecision")
            if (path == "base-warn") {
                // 无法正确转换时仍按基础层输出（避免黑屏），但必须如实告知颜色可能异常
                showOsd("杜比视界 profile 5：当前设备无法正确转换，颜色可能异常")
            }
        }

        // WCG 视频无论 hdr_mode 如何都必须收敛到 bt.709，避免向 sRGB Surface 塞 bt.2020
        if (isWcg) {
            applyWcgConfig(mpv)
            Log.i(AppViewModel.TAG, "HDR 配置：WCG 视频 → 收敛到 bt.709 + 感知映射")
            return
        }

        if (!isHdr) {
            // 非 HDR 视频也重置 SDR 参数（避免残留上次 HDR 配置）
            resetHdrParams(mpv)
            Log.i(AppViewModel.TAG, "HDR 配置：非 HDR 视频 → 重置 SDR 默认值")
            return
        }

        // disable 模式：强制 SDR 输出（与 tonemap 的区别是不压缩高光）
        when (mode) {
            HdrMode.DISABLE -> {
                applyDisableConfig(mpv)
                Log.i(AppViewModel.TAG, "HDR 配置：disable → 强制 SDR 输出 (bt.709, clip)")
            }
            HdrMode.TONEMAP -> {
                applyTonemapConfig(mpv, isPq, isHlg)
                Log.i(AppViewModel.TAG, "HDR 配置：tonemap → HDR 色调映射到 SDR (bt.709)")
            }
            HdrMode.PASSTHROUGH -> {
                // gpu/gpu-next 没有 dataspace 交付通路，真正的 HDR 直通只有
                // mediacodec_embed（上面已提前 return，由系统接管）。GPU 路径
                // 选直通时如实回退到色调映射，不能假装已直通。
                applyTonemapConfig(mpv, isPq, isHlg)
                showOsd("GPU 输出不支持真 HDR 直通，已按色调映射输出")
                Log.i(AppViewModel.TAG,
                    "HDR 配置：passthrough → GPU 无 dataspace 交付，回退色调映射")
            }
        }
        Log.i(AppViewModel.TAG, "HDR 配置：mode=$mode 应用完成")
    } catch (e: Exception) {
        Log.e(AppViewModel.TAG, "应用 HDR 设置失败", e)
    }
}

/**
 * 文件加载后应用持久化的视频增强（运动补偿 / 分辨率提升 / 着色器）。
 *
 * 与 PC 端 apply_video_eq_on_load 对齐：切台、重启后仍保持用户选择的增强项。
 * 关闭状态会显式清理，避免 mpv 跨文件保留滤镜导致面板显示与实际不一致。
 */
internal fun AppViewModel.applyVideoEnhancementsOnFileLoaded() {
    val mpv = this.mpv
    if (!mpv.fileLoaded.value) return
    val prefs = userPrefs
    // 渲染路径用缓存值判断：主线程同步 getPropertyString("vo") 会等 mpv 核心锁
    val currentVo = mpv.currentVo()
    // 直写 Surface 播放不支持 vf；不能静默跳过，否则面板仍显示「已开启」
    if (currentVo == "mediacodec_embed") {
        onEnhancementsSkippedOnEmbed(prefs.getVideoMcStrength(), prefs.getVideoSrDetail())
        return
    }

    val mcStrength = prefs.getVideoMcStrength()
    if (mcStrength == "off") {
        mpv.clearMotionCompensation()
    } else {
        mpv.setMotionCompensation(mcStrength, prefs.getVideoMcFps())
    }

    val srScale = prefs.getVideoSrScale()
    val srDetail = prefs.getVideoSrDetail()
    mpv.setSuperResolution(srScale, srDetail)

    val shader = prefs.getVideoShaderPreset()
    if (shader == "off" || shader.isEmpty()) {
        mpv.clearUserShader()
    } else {
        mpv.setUserShader(shader)
    }
}

/**
 * 挂载滤镜后回读 vf / hwdec-current 的结果处理。
 *
 * 以前 Android 侧 `vf add` 失败没有返回值也没有日志，面板会一直显示「已开启」。
 * 现在未生效时记录日志、更新面板状态，并在播放页给出需要用户确认的切换入口（不自动切）。
 */
internal fun AppViewModel.handleFilterApplyCheck(check: FilterApplyCheck) {
    val label = check.label.removePrefix("@")
    val isMc = label == "iptv_mc"
    if (!isMc && label != "iptv_sr") return

    when (check.status) {
        FilterApplyStatus.CLEARED -> clearFilterEnhancementIssue(isMc)

        FilterApplyStatus.APPLIED -> {
            clearFilterEnhancementIssue(isMc)
            if (pendingFilterSwitchVerify) {
                pendingFilterSwitchVerify = false
                showOsd("滤镜", "解码方式已切换，滤镜已生效")
                Log.i(
                    AppViewModel.TAG,
                    "filter switch verify: APPLIED label=${check.label} vo='${check.vo}' hwdec-current='${check.hwdecCurrent}'"
                )
            }
        }

        FilterApplyStatus.UNKNOWN -> {
            Log.i(
                AppViewModel.TAG,
                "filter verify: ${check.label} 状态未知（hwdec-current 为空），暂不提示"
            )
        }

        FilterApplyStatus.NOT_APPLIED -> {
            val issue = buildFilterEnhancementIssue(check, isMc)
            mergeFilterEnhancementIssue(issue)
            Log.w(
                AppViewModel.TAG,
                "filter verify: ${check.label} 实际未生效 vo='${check.vo}' " +
                    "hwdec-current='${check.hwdecCurrent}' vf=${check.vf.take(200)}"
            )
            if (pendingFilterSwitchVerify) {
                pendingFilterSwitchVerify = false
                showOsd("滤镜", "切换后滤镜仍未生效，已记录日志")
                Log.w(
                    AppViewModel.TAG,
                    "filter switch verify: NOT_APPLIED label=${check.label} vo='${check.vo}' " +
                        "hwdec-current='${check.hwdecCurrent}'"
                )
            }
            maybeShowFilterSupportPrompt(check)
        }
    }
}

private fun AppViewModel.buildFilterEnhancementIssue(
    check: FilterApplyCheck,
    isMc: Boolean
): FilterEnhancementIssue {
    val vo = check.vo.ifEmpty { actualVo.value.ifEmpty { _currentVo.value } }
    val hwdec = check.hwdecCurrent.ifEmpty { actualHwdec.value }
    val targetVo = if (vo == "mediacodec_embed") "gpu" else vo
    val targetHwdec = "auto-copy"
    val blacklisted = userPrefs.isHwdecComboBlacklisted(targetVo, targetHwdec)
    // 只有当前确实是「接不了滤镜」的路径才提供切换：
    // 直写 Surface / mediacodec 零拷贝。已经是 copy-back/软解还挂不上，是滤镜本身的问题。
    val incompatible = vo == "mediacodec_embed" || hwdec == "mediacodec"
    val switchable = !isArm32TvDevice && incompatible && !blacklisted && vo.isNotEmpty()
    return FilterEnhancementIssue(
        motionCompensation = isMc,
        detailEnhance = !isMc,
        switchable = switchable,
    )
}

private fun AppViewModel.mergeFilterEnhancementIssue(issue: FilterEnhancementIssue) {
    val current = _filterEnhancementIssue.value
    _filterEnhancementIssue.value = FilterEnhancementIssue(
        motionCompensation = (current?.motionCompensation ?: false) || issue.motionCompensation,
        detailEnhance = (current?.detailEnhance ?: false) || issue.detailEnhance,
        // 两个未生效项里只要有一个不能切，就不提供切换入口
        switchable = issue.switchable && (current?.switchable ?: true),
    )
}

private fun AppViewModel.clearFilterEnhancementIssue(isMc: Boolean) {
    val current = _filterEnhancementIssue.value ?: return
    val next = if (isMc) {
        current.copy(motionCompensation = false)
    } else {
        current.copy(detailEnhance = false)
    }
    if (next.motionCompensation || next.detailEnhance) {
        _filterEnhancementIssue.value = next
        return
    }
    _filterEnhancementIssue.value = null
    lastFilterPrompt = null
    lastFilterPromptKey = null
    // 滤镜已生效/已关闭，收起残留提示
    _filterSupportPrompt.value = null
}

private fun AppViewModel.maybeShowFilterSupportPrompt(check: FilterApplyCheck) {
    val issue = _filterEnhancementIssue.value ?: return
    val vo = check.vo.ifEmpty { actualVo.value.ifEmpty { _currentVo.value } }
    val hwdec = check.hwdecCurrent.ifEmpty { actualHwdec.value }
    val prompt = FilterSupportPrompt(
        message = buildFilterIssueMessage(vo, hwdec, issue),
        switchable = issue.switchable,
        targetVo = if (vo == "mediacodec_embed") "gpu" else vo,
        targetHwdec = "auto-copy",
    )
    lastFilterPrompt = prompt
    // 同一种解码配置只主动提示一次，避免每次换台重复弹窗；面板里的入口仍可随时打开
    val key = "$vo|$hwdec|$isArm32TvDevice"
    if (key == lastFilterPromptKey) {
        if (_filterSupportPrompt.value != null) _filterSupportPrompt.value = prompt
        return
    }
    lastFilterPromptKey = key
    _filterSupportPrompt.value = prompt
    Log.i(
        AppViewModel.TAG,
        "filter prompt: vo='$vo' hwdec-current='$hwdec' switchable=${issue.switchable} " +
            "mc=${issue.motionCompensation} detail=${issue.detailEnhance}"
    )
}

private fun AppViewModel.buildFilterIssueMessage(
    vo: String,
    hwdec: String,
    issue: FilterEnhancementIssue
): String {
    val feature = when {
        issue.motionCompensation && issue.detailEnhance -> "运动补偿和细节增强"
        issue.motionCompensation -> "运动补偿"
        else -> "细节增强"
    }
    val desc = when {
        vo == "mediacodec_embed" -> "直写 Surface（mediacodec_embed）"
        hwdec == "mediacodec" -> "零拷贝硬解（mediacodec）"
        hwdec == "no" -> "软解"
        hwdec.isEmpty() -> "当前解码方式"
        else -> hwdec
    }
    return buildString {
        append("当前解码方式为$desc，不支持${feature}滤镜，需要 copy-back 或软解。")
        when {
            isArm32TvDevice ->
                append("\n\n本机是 arm32 电视/盒子，没有可用的 copy-back 路径，无法启用${feature}。")
            hwdec == "no" ->
                append("\n\n当前已是软解，滤镜仍未挂上，请检查滤镜参数或播放内容。")
            !issue.switchable -> {
                val blocked = userPrefs.isHwdecComboBlacklisted(
                    if (vo == "mediacodec_embed") "gpu" else vo,
                    "auto-copy"
                )
                if (blocked) {
                    append("\n\n目标解码组合曾导致崩溃，已被黑名单禁用，无法切换。")
                } else {
                    append("\n\n当前解码方式下滤镜仍未挂上，请检查滤镜参数或播放内容。")
                }
            }
            vo == "mediacodec_embed" ->
                append(
                    "\n\n切换到 GPU + copy-back 会重建播放器，画面会短暂中断；" +
                        "同时会失去杜比视界直通，杜比视界内容可能变色或退到基础层；" +
                        "copy-back 下 4K 内容还可能掉帧，功耗和发热也会增加。"
                )
            else ->
                append(
                    "\n\n切换会改为 copy-back 并重建播放器，画面会短暂中断；" +
                        "解码帧要回读到 CPU 再上传 GPU，4K 内容可能掉帧，功耗和发热也会增加。"
                )
        }
    }
}

/**
 * embed 下遇到需要 GPU 参数的能力（色调映射 / 推断滤镜）时的用户确认入口。
 *
 * 电视/盒子默认 mediacodec_embed，运行中自动切 vo 会重建播放器并失去杜比直通，
 * 因此这里只复用现有滤镜提示交互，绝不自动切换。
 */
private fun AppViewModel.promptNeedsGpu(reason: String) {
    val switchable = !isArm32TvDevice && !userPrefs.isHwdecComboBlacklisted("gpu", "auto-copy")
    val message = buildString {
        append("当前为直写 Surface（mediacodec_embed），$reason。")
        when {
            isArm32TvDevice ->
                append("\n\n本机是 arm32 电视/盒子，没有可用的 copy-back 路径，无法切换。")
            !switchable ->
                append("\n\n目标解码组合曾导致崩溃，已被黑名单禁用，无法切换。")
            else ->
                append(
                    "\n\n切换到 GPU + copy-back 会重建播放器，画面会短暂中断；" +
                        "同时会失去杜比视界直通，copy-back 下 4K 内容还可能掉帧。"
                )
        }
    }
    val prompt = FilterSupportPrompt(message, switchable, "gpu", "auto-copy")
    lastFilterPrompt = prompt
    if (switchable) _filterSupportPrompt.value = prompt
    Log.i(AppViewModel.TAG, "embed 不支持 GPU 参数（$reason），switchable=$switchable")
}

/** embed 下只做推断判定与标注：不挂滤镜，也不自动切 vo */
private fun AppViewModel.detectHlgOnEmbed(mpv: Player) {
    val gamma = runCatching {
        (mpv.getPropertyString("video-params/gamma") ?: "").lowercase()
    }.getOrDefault("")
    val prim = runCatching {
        (mpv.getPropertyString("video-params/primaries") ?: "").lowercase()
    }.getOrDefault("")
    val cm = runCatching {
        (mpv.getPropertyString("video-params/colormatrix") ?: "").lowercase()
    }.getOrDefault("")
    val pixelFormat = resolveHlgPixelFormat(mpv).resolved
    val obj = runCatching {
        val raw = com.chaquo.python.Python.getInstance()
            .getModule("android_bridge")
            .callAttr(
                "hlg_infer_decide", prim, cm, gamma, pixelFormat,
                com.iptv.scanner.editor.pro.player.normalizeHlgInferMode(_hlgInferMode.value),
                currentHlgInferOverride ?: "", HlgPixelFormat.bitDepth(pixelFormat)
            ).toString()
        org.json.JSONObject(raw)
    }.getOrNull()
    if (obj == null || obj.has("error") || !obj.optBoolean("hit", false)) return
    showOsd("疑似 HLG 片源：直写表面无法挂滤镜", "切到 GPU 输出后可按 IPTV 推断处理")
    promptNeedsGpu("HLG 推断需要 copy-back 视频滤镜")
}

/** embed 路径换台时增强项无法重放：明确告知，并提供用户确认后的切换入口 */
internal fun AppViewModel.onEnhancementsSkippedOnEmbed(mcStrength: String, srDetail: Int) {
    val mc = mcStrength != "off"
    val detail = srDetail > 0
    if (!mc && !detail) {
        _filterEnhancementIssue.value = null
        lastFilterPrompt = null
        lastFilterPromptKey = null
        return
    }
    val switchable = !isArm32TvDevice && !userPrefs.isHwdecComboBlacklisted("gpu", "auto-copy")
    _filterEnhancementIssue.value = FilterEnhancementIssue(
        motionCompensation = mc,
        detailEnhance = detail,
        switchable = switchable,
    )
    val feature = when {
        mc && detail -> "运动补偿和细节增强"
        mc -> "运动补偿"
        else -> "细节增强"
    }
    val message = buildString {
        append("当前为直写 Surface（mediacodec_embed），不支持${feature}滤镜，需要 copy-back 或软解。")
        when {
            isArm32TvDevice ->
                append("\n\n本机是 arm32 电视/盒子，没有可用的 copy-back 路径，无法启用。")
            !switchable ->
                append("\n\n目标解码组合曾导致崩溃，已被黑名单禁用，无法切换。")
            else ->
                append(
                    "\n\n切换到 GPU + copy-back 会重建播放器，画面会短暂中断；" +
                        "同时会失去杜比视界直通，杜比视界内容可能变色或退到基础层；" +
                        "copy-back 下 4K 内容还可能掉帧，功耗和发热也会增加。"
                )
        }
    }
    val prompt = FilterSupportPrompt(message, switchable, "gpu", "auto-copy")
    lastFilterPrompt = prompt
    Log.i(
        AppViewModel.TAG,
        "filter verify: vo=mediacodec_embed 无法挂载滤镜（mc=$mc, detail=$detail），switchable=$switchable"
    )
    val key = "embed|$isArm32TvDevice"
    if (_filterSupportPrompt.value != null) {
        _filterSupportPrompt.value = prompt
        return
    }
    if (key == lastFilterPromptKey) return
    lastFilterPromptKey = key
    _filterSupportPrompt.value = prompt
    Log.i(AppViewModel.TAG, "filter prompt: vo=mediacodec_embed mc=$mc detail=$detail switchable=$switchable")
}

internal fun AppViewModel.dismissFilterSupportPrompt() {
    _filterSupportPrompt.value = null
}

/** 面板里的「切换解码方式」入口：复用最近一次未生效说明 */
internal fun AppViewModel.showFilterSupportPromptAgain() {
    val prompt = lastFilterPrompt ?: return
    if (!prompt.switchable) return
    _filterSupportPrompt.value = prompt
}

/**
 * 用户确认切换解码方式：持久化选择、重建播放器，等待重新加载后重挂滤镜并回读确认。
 * 只由用户点击触发，不做任何自动切换。
 */
internal fun AppViewModel.confirmFilterSwitch() {
    val prompt = _filterSupportPrompt.value ?: lastFilterPrompt ?: return
    _filterSupportPrompt.value = null
    if (!prompt.switchable) return

    val beforeVo = actualVo.value.ifEmpty {
        try { mpvSingleton.getPropertyString("vo") ?: "" } catch (_: Throwable) { "" }
    }
    val targetVo = prompt.targetVo.ifEmpty {
        if (beforeVo == "mediacodec_embed") "gpu" else beforeVo
    }
    val targetHwdec = prompt.targetHwdec.ifEmpty { "auto-copy" }
    val prefs = userPrefs
    prefs.markRenderPathUserChosen()
    prefs.setVo(targetVo)
    prefs.setHwdec(targetHwdec)
    _currentVo.value = targetVo
    _currentHwdec.value = targetHwdec
    mpvSingleton.resetVoFallbackForUser()

    val hasEnhancement = prefs.getVideoMcStrength() != "off" || prefs.getVideoSrDetail() > 0
    pendingFilterSwitchVerify = hasEnhancement
    Log.i(
        AppViewModel.TAG,
        "filter switch confirmed: vo=$beforeVo -> $targetVo, hwdec=$targetHwdec, " +
            "rebuild=${beforeVo != targetVo}, hasEnhancement=$hasEnhancement"
    )
    mpvSingleton.setVoAndHwdec(targetVo, targetHwdec)
    showOsd("滤镜", "正在切换解码方式并重新加载…")

    if (!hasEnhancement) return
    viewModelScope.launch {
        // 切 hwdec/vo 会重建 MPVView 并重新加载，等新实例就绪后再重挂滤镜
        delay(400)
        val loaded = withTimeoutOrNull(6000) {
            while (!mpvSingleton.fileLoaded.value) delay(150)
            true
        } == true
        val voNow = try { mpvSingleton.getPropertyString("vo") ?: "" } catch (_: Throwable) { "" }
        val hwNow = try { mpvSingleton.getPropertyString("hwdec-current") ?: "" } catch (_: Throwable) { "" }
        Log.i(
            AppViewModel.TAG,
            "filter switch readback: requested vo=$targetVo hwdec=$targetHwdec " +
                "actual vo='$voNow' hwdec-current='$hwNow' fileLoaded=$loaded"
        )
        if (loaded) {
            applyVideoEnhancementsOnFileLoaded()
        } else {
            pendingFilterSwitchVerify = false
            showOsd("滤镜", "切换后播放未恢复，无法确认滤镜状态（已记录日志）")
        }
    }
}

/**
 * 屏幕是否具备 HDR 输出能力（只看 display 声明）。
 *
 * 注意：具备能力不等于能做真 HDR 直通——gpu/gpu-next 没有 dataspace 交付通路，
 * 直通只在 mediacodec_embed 交系统这一条路上成立。这里仅用于提示文案。
 */
internal fun AppViewModel.isDeviceHdrSupported(): Boolean {
    return try {
        val display = (getApplication() as android.app.Application)
            .getSystemService(android.content.Context.WINDOW_SERVICE)
            .let { it as? android.view.WindowManager }
            ?.defaultDisplay
        if (display == null) return false
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.N) {
            val caps = display.hdrCapabilities ?: return false
            val types = caps.supportedHdrTypes ?: IntArray(0)
            // HDR_TYPE_DOLBY_VISION=1, HDR_TYPE_HDR10=2, HDR_TYPE_HLG=3, HDR_TYPE_HDR10_PLUS=4
            // 用户把 HDR 全关掉的清单（userDisabledHdrTypes）不是公开 API，这里只能按屏幕能力判断
            types.isNotEmpty()
        } else {
            false
        }
    } catch (e: Exception) {
        Log.w(AppViewModel.TAG, "HDR 能力检测失败: ${e.message}")
        false
    }
}

internal fun AppViewModel.safeSetProperty(mpv: Player, name: String, value: String) {
    try {
        mpv.setPropertyString(name, value)
    } catch (e: Throwable) {
        // 属性不存在或格式不支持，静默忽略（mediacodec_embed VO 不支持 GPU 色调映射属性）
        return
    }
    // 回读校验：mpv 对部分 VO/属性会静默忽略或取整，只写不读会让“已应用”
    // 与真实输出脱节，排障时看不到任何线索。
    val actual = runCatching { mpv.getPropertyString(name) }.getOrNull() ?: return
    if (actual.isEmpty()) return
    if (!actual.equals(value, ignoreCase = true)) {
        Log.w(AppViewModel.TAG, "HDR 参数回读不一致：$name 期望=$value 实际=$actual")
    }
}

internal fun AppViewModel.resetHdrParams(mpv: Player) {
    // 全部使用合法值（空字符串会让 mpv 报格式错误，实际没有重置）
    safeSetProperty(mpv, "tone-mapping", "auto")
    safeSetProperty(mpv, "hdr-compute-peak", "auto")
    safeSetProperty(mpv, "target-prim", "bt.709")
    safeSetProperty(mpv, "target-trc", "bt.1886")
    // 一并重置 target-peak，避免从直通（10000/1000）切回 SDR 后残留高亮度基准
    safeSetProperty(mpv, "target-peak", "100")
    safeSetProperty(mpv, "target-colorspace-hint", "no")
    safeSetProperty(mpv, "gamut-mapping-mode", "auto")
}

/**
 * 色彩兼容模式：强制最保守的 SDR 输出参数。
 *
 * 只对 gpu/gpu-next 生效（mediacodec_embed 没有这些属性）。
 * 默认不启用；启用后 HDR 内容统一按 clip 映射到 bt.709，牺牲观感换取稳定，
 * 用于个别设备过曝/发灰时的排障（用户本机无过曝，因此不作为默认值）。
 */
internal fun AppViewModel.applyColorCompatConfig(mpv: Player) {
    safeSetProperty(mpv, "tone-mapping", "clip")
    safeSetProperty(mpv, "hdr-compute-peak", "no")
    safeSetProperty(mpv, "video-output-levels", "auto")
    safeSetProperty(mpv, "target-prim", "bt.709")
    safeSetProperty(mpv, "target-trc", "bt.1886")
    safeSetProperty(mpv, "target-peak", "100")
    safeSetProperty(mpv, "target-colorspace-hint", "no")
    safeSetProperty(mpv, "gamut-mapping-mode", "clip")
}

/** 强制 SDR：关闭 colorspace hint，bt.709/SDR 输出，clip 曲线不压缩高光。 */
internal fun AppViewModel.applyDisableConfig(mpv: Player) {
    safeSetProperty(mpv, "tone-mapping", "clip")
    safeSetProperty(mpv, "hdr-compute-peak", "no")
    safeSetProperty(mpv, "target-prim", "bt.709")
    safeSetProperty(mpv, "target-trc", "bt.1886")
    safeSetProperty(mpv, "target-peak", "100")
    safeSetProperty(mpv, "target-colorspace-hint", "no")
    safeSetProperty(mpv, "gamut-mapping-mode", "clip")
}

internal fun AppViewModel.applyWcgConfig(mpv: Player) {
    // WCG 视频（宽色域 SDR）：SDR 输出统一收敛到 bt.709 + perceptual
    // （与 PC 端 _apply_wcg_config 对齐）。sRGB Surface 装不下 BT.2020 三角，
    // 继续下发 bt.2020 会让高饱和区域过曝或偏色。
    safeSetProperty(mpv, "tone-mapping", "auto")
    safeSetProperty(mpv, "hdr-compute-peak", "no")
    safeSetProperty(mpv, "target-prim", "bt.709")
    safeSetProperty(mpv, "target-trc", "bt.1886")
    safeSetProperty(mpv, "target-colorspace-hint", "no")
    safeSetProperty(mpv, "target-peak", IPTV_HLG_SDR_WHITE.toString())
    safeSetProperty(mpv, "gamut-mapping-mode", "perceptual")
}

internal fun AppViewModel.applyTonemapConfig(
    mpv: Player,
    isPq: Boolean,
    isHlg: Boolean = false,
) {
    // HDR→SDR 色调映射（与 PC 端 _apply_tonemap_config 对齐）
    // target-prim=bt.709：目标是真正的 SDR，广色域内容在此做色域压缩
    // target-trc=bt.1886 SDR 伽马，确保 SDR 显示正确
    // gamut-mapping-mode=perceptual 感知映射，减少色域裁剪损失
    // 注意：hint 必须关闭，否则 target-* 会被系统目标覆盖，等于没做色调映射
    if (isHlg) {
        // HLG（含 IPTV 推断）：auto (gpu-next 选 spline, 感知均匀, 保留中间调亮度)
        // hdr-compute-peak=yes: HLG 无嵌入 maxCLL, 需动态计算场景峰值
        // 避免用 bt.2390 (线性扩展段压缩中间调, 比 spline 更暗)
        safeSetProperty(mpv, "tone-mapping", "auto")
        safeSetProperty(mpv, "hdr-compute-peak", "yes")
    } else {
        safeSetProperty(mpv, "tone-mapping", "auto")
        safeSetProperty(mpv, "hdr-compute-peak", "no")
    }
    safeSetProperty(mpv, "target-prim", "bt.709")
    safeSetProperty(mpv, "target-trc", "bt.1886")
    // 显式写 SDR 峰值基准，避免从直通残留 10000/1000 导致色调映射整体变暗
    safeSetProperty(mpv, "target-peak", IPTV_HLG_SDR_WHITE.toString())
    safeSetProperty(mpv, "target-colorspace-hint", "no")
    safeSetProperty(mpv, "gamut-mapping-mode", "perceptual")
}

internal fun AppViewModel.isSafAvailable(): Boolean {
    val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
        addCategory(Intent.CATEGORY_OPENABLE)
        type = "*/*"
    }
    val pm = getApplication<Application>().packageManager
    // Android TV 系统可能注册了 frameworkpackagestubs 桩 activity，
    // 它声明能处理 ACTION_OPEN_DOCUMENT 但实际启动时会提示"没有可执行的应用"。
    // 需要排除此类 stub，只认可真实的文件管理器 activity。
    val realActivities = pm.queryIntentActivities(intent, 0).filter { ri ->
        val name = ri.activityInfo.name
        val pkg = ri.activityInfo.packageName
        val isStub = name.contains("Stub", ignoreCase = true) ||
            pkg.contains("frameworkpackagestubs", ignoreCase = true)
        !isStub
    }
    Log.i(AppViewModel.TAG, "isSafAvailable: ${realActivities.size} real activities found (filtered out stubs)")
    return realActivities.isNotEmpty()
}

private fun resolveLocalSourceName(app: Application, uri: Uri): String {
    if (uri.scheme == "content") {
        var queried: String? = null
        runCatching {
            app.contentResolver.query(
                uri,
                arrayOf(OpenableColumns.DISPLAY_NAME),
                null,
                null,
                null
            )?.use { cursor ->
                if (cursor.moveToFirst()) {
                    queried = cursor.getString(0)
                }
            }
        }
        if (!queried.isNullOrBlank()) return Uri.decode(queried)
    }
    val segment = uri.lastPathSegment ?: uri.toString()
    return Uri.decode(segment)
}

private var localAudioNameRefreshJob: Job? = null

/**
 * 本地音频列表显示名回填：旧版本保存的是文件名/缓存名，
 * 这里在频道加载后读取内嵌标题并同步数据库与当前列表。
 */
internal fun AppViewModel.refreshLocalAudioNames() {
    val candidates = _channels.value.filter {
        it.source.isEmpty() && it.url.startsWith("/") && isAudioUrl(it.url)
    }
    if (candidates.isEmpty()) return
    localAudioNameRefreshJob?.cancel()
    localAudioNameRefreshJob = viewModelScope.launch(Dispatchers.IO) {
        val renames = mutableListOf<Pair<IptvChannel, String>>()
        for (channel in candidates.take(300)) {
            val metadata = AudioMetadataReader.readLocal(channel.url) ?: continue
            val name = audioDisplayName(
                metadata,
                channel.name.ifBlank { File(channel.url).name },
                channel.group
            )
            if (name.isNotBlank() && name != channel.name) {
                renames += channel to name
            }
        }
        if (renames.isEmpty()) return@launch

        for ((channel, name) in renames) {
            val channelId = if (channel.id > 0) {
                channel.id
            } else {
                _channels.value.indexOfFirst { it.url == channel.url }
            }
            if (channelId >= 0) {
                repository.updateChannel(channelId, mapOf("name" to name))
                    .onFailure { e ->
                        Log.w(AppViewModel.TAG, "refreshLocalAudioNames update failed: ${e.message}")
                    }
            }
        }

        _channels.value = _channels.value.map { channel ->
            val renamed = renames.firstOrNull { it.first.url == channel.url }?.second
            if (renamed != null && renamed != channel.name) channel.copy(name = renamed) else channel
        }
        val current = _channels.value.getOrNull(_currentIdx.value)
        if (current != null && _channelDisplayInfo.value.isLocal) {
            val renamed = renames.firstOrNull { it.first.url == current.url }?.second
            if (renamed != null) {
                _channelDisplayInfo.value = _channelDisplayInfo.value.copy(name = renamed)
            }
        }
    }
}

internal fun AppViewModel.playLocalVideo(uri: String) {
    Log.i(AppViewModel.TAG, "playLocalVideo: $uri")

    // 检测是否为 M3U/M3U8 播放列表文件：
    // 用户通过"本地文件"按钮选择 M3U 文件时，应解析为频道列表而非当作视频播放。
    // 检测方式：MIME 类型包含 mpegurl，或文件名以 .m3u/.m3u8 结尾。
    val app = getApplication<Application>()
    val parsedUri = Uri.parse(uri)
    // 分类层：先按 MIME / 扩展名判定音频，后续起播、分组、播放页路由统一使用该结果
    val sourceMime = try { app.contentResolver.getType(parsedUri) } catch (_: Exception) { null }
    val sourceName = resolveLocalSourceName(app, parsedUri)
    val isAudioFile = isAudioMime(sourceMime) || isAudioUrl(sourceName) || isAudioUrl(uri)
    val localGroup = if (isAudioFile) "本地音乐" else "本地视频"
    val isM3u = try {
        val isM3uMime = sourceMime != null && sourceMime.contains("mpegurl", ignoreCase = true)
        val fileName = parsedUri.lastPathSegment ?: ""
        val isM3uExt = fileName.endsWith(".m3u", ignoreCase = true) ||
                       fileName.endsWith(".m3u8", ignoreCase = true)
        isM3uMime || isM3uExt
    } catch (_: Exception) {
        val fileName = parsedUri.lastPathSegment ?: ""
        fileName.endsWith(".m3u", ignoreCase = true) ||
        fileName.endsWith(".m3u8", ignoreCase = true)
    }
    if (isM3u) {
        Log.i(AppViewModel.TAG, "playLocalVideo: detected M3U/M3U8 file, redirecting to importPlaylist")
        importPlaylist(parsedUri)
        return
    }

    viewModelScope.launch {
        // 不再复制文件：content:// 交给播放内核用 fd 直接读，本地路径原样播。
        // 旧实现把整份文件拷进 cacheDir/local_media_*，大文件会占双倍空间，
        // 缓存被系统回收后频道条目还会永久失效（见 LocalMediaStreams）。
        // 外部打开（ACTION_VIEW）/本地打开优先于「启动恢复上次频道」：
        // 冷启动时主线程被 Python 初始化占住，loadfile 会被排队，
        // 若此时恢复上次频道就会把这次打开顶掉，因此记录时间戳供 restoreLastChannel 判断。
        externalMediaOpenedAt = android.os.SystemClock.elapsedRealtime()
        val playUrl = uri.removePrefix("file://")
        // 长期授权失败（通常是达到 ~128 条上限）时：本次会话仍可播，但不写入频道库，
        // 否则重启后就是一条死链，用户会以为是应用弄丢了文件。
        var persistableForLibrary = true
        if (uri.startsWith("content://")) {
            persistableForLibrary = persistLocalMediaPermission(app, parsedUri)
            if (!persistableForLibrary) {
                Log.w(AppViewModel.TAG, "playLocalVideo: persistable grant denied, not adding to library")
                showOsd("未加入频道列表", LOCAL_MEDIA_PERSIST_FULL_HINT)
                runCatching {
                    android.widget.Toast.makeText(
                        app, LOCAL_MEDIA_PERSIST_FULL_HINT, android.widget.Toast.LENGTH_LONG
                    ).show()
                }
            }
        }
        // 起播前确认来源真的可读：失效条目不写进频道库，也不进音乐队列。
        // 必须在改动播放状态之前判断，否则「文件已失效」会把正在播的音乐/频道顶掉。
        if (!ensureLocalMediaPlayable(playUrl)) {
            showOsd("播放失败", LOCAL_MEDIA_INVALID_HINT)
            toastLocalMediaInvalid()
            return@launch
        }

        _currentIdx.value = -1
        _channelDisplayInfo.value = ChannelDisplayInfo(
            name = cleanMediaTitle(sourceName).ifBlank { localGroup },
            group = localGroup,
            idx = -1,
            isLocal = true
        )
        _playbackState.value = PlaybackState(mode = PlayMode.LIVE)
        currentIsLocalFile = true

        // 续播位置：记录本地文件信息（用 content:// / 绝对路径本身，重新选择后仍能对上）
        // 分类结果直接写入播放 URL 入口：音频文件从这里开始就按音频路由
        // 音频优先读内嵌标签；无标签时用清洗后的文件名
        val audioMetadata = if (isAudioFile) {
            withContext(Dispatchers.IO) {
                if (playUrl.startsWith("content://")) {
                    AudioMetadataReader.readUri(app, Uri.parse(playUrl))
                } else {
                    AudioMetadataReader.readLocal(playUrl)
                }
            }
        } else {
            null
        }
        val displayName = if (isAudioFile) {
            audioDisplayName(audioMetadata, sourceName, localGroup)
        } else {
            sourceName
        }
        _channelDisplayInfo.value = ChannelDisplayInfo(
            name = displayName,
            group = localGroup,
            idx = -1,
            isLocal = true
        )
        updateCurrentPlaybackUrl(playUrl)
        if (isAudioFile) markAudioPlayback()
        currentPlaybackName = displayName
        refreshCurrentBookmarks()

        try {
            // 冷启动时 MPVView 还没 attach，MpvController 会直接丢弃这次 playFile
            // （日志 "MPVView not attached, skip command"），外部打开的文件就永远不会起播。
            // 只等到 View attach 再发一次 loadfile：attach 与 MPVLib.create/init 在
            // MainPlayerScreen 的同一个主线程构造块里完成，此时原生句柄一定可用。
            // 不能在这里轮询 getPath()：libmpv 未初始化时该原生查询会让进程直接退出。
            val mpvController = mpv as? com.iptv.scanner.editor.pro.mpv.MpvController
            if (mpvController == null) {
                // EXO 内核不依赖 MPVView，直接起播
                mpv.playFile(playUrl)
            } else {
                var waitedMs = 0
                while (waitedMs < 15_000 && mpvController.getMpvView() == null) {
                    kotlinx.coroutines.delay(300)
                    waitedMs += 300
                }
                if (mpvController.getMpvView() == null) {
                    Log.w(AppViewModel.TAG, "playLocalVideo: mpv view still not ready after 15s, giving up load")
                } else {
                    mpv.playFile(playUrl)
                    if (waitedMs > 0) {
                        Log.i(AppViewModel.TAG, "playLocalVideo: mpv view ready after ${waitedMs}ms, load $playUrl")
                    }
                }
            }
            showOsd(if (isAudioFile) "本地音乐" else "本地文件", currentPlaybackName)
            closeAllPanels()
            _showHome.value = false  // 切换到播放器界面

            // 保存到历史记录和本地频道列表（source='' 标记为本地）
            try {
                val fileName = displayName.ifBlank { playUrl.substringAfterLast('/') }
                val existingIdx = _channels.value.indexOfFirst { it.url == playUrl }
                if (!persistableForLibrary) {
                    // 没有长期授权：播完这次就好，不生成重启即失效的条目
                    Log.i(AppViewModel.TAG, "playLocalVideo: skip addChannel (no persistable grant)")
                } else if (existingIdx < 0) {
                    // 新文件：单独生成一条本地列表（名称取文件名），再把文件加进去
                    val localSourceName = sourceName.substringBeforeLast('.').ifBlank { sourceName }
                    val localSourceId = createLocalSourceEntry(localSourceName, "file") ?: ""
                    val addResult = repository.addChannel(playUrl, fileName, localGroup, localSourceId)
                    addResult.onSuccess { addedIdx ->
                        loadLocalSources()
                        // 直接在当前频道列表中追加，不依赖异步 loadChannels
                        val newChannel = IptvChannel(
                            name = fileName, url = playUrl, group = localGroup,
                            source = "", localSource = localSourceId,
                        )
                        _channels.value = _channels.value + newChannel
                        val newIdx = _channels.value.indexOfLast { it.url == playUrl }
                        if (newIdx >= 0) {
                            _currentIdx.value = newIdx
                            _channelDisplayInfo.value = ChannelDisplayInfo(
                                name = fileName, group = localGroup, idx = newIdx, isLocal = true
                            )

                            userPrefs.addToHistory(newIdx)
                            _history.value = userPrefs.getHistory()
                            Log.i(AppViewModel.TAG, "playLocalVideo: added local channel idx=$newIdx, name=$fileName")
                        }
                    }.onFailure { e ->
                        Log.w(AppViewModel.TAG, "playLocalVideo: addChannel failed: ${e.message}")
                        if (localSourceId.isNotEmpty()) {
                            // 没加进去就删掉刚建的空条目
                            viewModelScope.launch {
                                repository.deleteLocalSource(localSourceId)
                                loadLocalSources()
                            }
                        }
                    }
                } else {
                    userPrefs.addToHistory(existingIdx)
                    _history.value = userPrefs.getHistory()
                    _currentIdx.value = existingIdx
                    val existing = _channels.value.getOrNull(existingIdx)
                    // 旧版本保存的本地音频名可能是文件名/缓存名，读到标签后同步回列表
                    if (isAudioFile && existing != null && existing.name != displayName) {
                        val channelId = if (existing.id > 0) existing.id else existingIdx
                        repository.updateChannel(channelId, mapOf("name" to displayName))
                            .onFailure { e ->
                                Log.w(AppViewModel.TAG, "playLocalVideo: updateChannel name failed: ${e.message}")
                            }
                        _channels.value = _channels.value.toMutableList().also {
                            it[existingIdx] = existing.copy(name = displayName)
                        }
                    }
                    _channelDisplayInfo.value = ChannelDisplayInfo(
                        name = if (isAudioFile) displayName else existing?.name?.ifBlank { displayName } ?: displayName,
                        group = localGroup, idx = existingIdx, isLocal = true
                    )

                    Log.i(AppViewModel.TAG, "playLocalVideo: existing channel idx=$existingIdx")
                }
            } catch (e: Exception) {
                Log.w(AppViewModel.TAG, "playLocalVideo: failed to save history: ${e.message}")
            }
        } catch (e: Throwable) {
            Log.e(AppViewModel.TAG, "playLocalVideo mpv.playFile failed", e)
            showOsd("播放失败", com.iptv.scanner.editor.pro.player.playbackErrorHint(e.message))
        }
    }
}

/**
 * 打开本地文件夹：
 * - SAF 可用时请求宿主拉起系统目录选择器（OpenDocumentTree）；
 * - SAF 不可用时退回文件浏览器，由“播放此文件夹 / 添加此文件夹”按钮触发。
 */
internal fun AppViewModel.requestLocalFolderPicker() {
    if (!isSafAvailable()) {
        closeAllPanels()
        _fileBrowserMode.value = FileBrowserMode.MEDIA
        _fileBrowserOpen.value = true
        return
    }
    _localFolderPickerRequest.value = true
}

internal fun AppViewModel.consumeLocalFolderPickerRequest() {
    _localFolderPickerRequest.value = false
}

internal fun AppViewModel.dismissPendingLocalFolder() {
    _pendingLocalFolder.value = null
}

/** 在确认弹窗里切换「包含子文件夹」：重新扫描并更新文件数量。 */
internal fun AppViewModel.setPendingLocalFolderRecursive(recursive: Boolean) {
    val pending = _pendingLocalFolder.value ?: return
    if (pending.recursive == recursive || pending.loading) return
    _pendingLocalFolder.value = pending.copy(recursive = recursive, loading = true)
    viewModelScope.launch {
        val app = getApplication<Application>()
        val treeUri = pending.treeUri?.let { Uri.parse(it) }
        val sourcePath = pending.sourcePath
        val entries = withContext(Dispatchers.IO) {
            when {
                treeUri != null -> scanLocalFolderTree(app, treeUri, recursive)
                sourcePath != null -> scanLocalFolderPath(File(sourcePath), recursive)
                else -> pending.entries
            }
        }
        val current = _pendingLocalFolder.value ?: return@launch
        // 用户可能已取消，或切换到了另一个文件夹结果
        if (current.treeUri != pending.treeUri || current.sourcePath != pending.sourcePath) {
            return@launch
        }
        _pendingLocalFolder.value = current.copy(entries = entries, loading = false)
    }
}

/** 系统目录选择器返回后：授予持久权限并扫描当前层媒体文件。 */
internal fun AppViewModel.onLocalFolderPicked(treeUri: Uri) {
    val app = getApplication<Application>()
    try {
        app.contentResolver.takePersistableUriPermission(
            treeUri, Intent.FLAG_GRANT_READ_URI_PERMISSION
        )
    } catch (e: Exception) {
        Log.w(AppViewModel.TAG, "takePersistableUriPermission failed: ${e.message}")
    }
    viewModelScope.launch {
        val entries = withContext(Dispatchers.IO) {
            scanLocalFolderTree(app, treeUri, recursive = false)
        }
        if (entries.isEmpty()) {
            showOsd("打开文件夹", "文件夹中没有可播放的音视频文件")
            return@launch
        }
        _pendingLocalFolder.value = LocalFolderPending(
            folderName = (treeUri.lastPathSegment ?: "文件夹")
                .substringAfterLast(':')
                .substringAfterLast('/')
                .ifBlank { "文件夹" },
            entries = entries,
            treeUri = treeUri.toString(),
        )
    }
}

/** 文件浏览器（无 SAF 设备）里直接对当前目录执行播放或追加；可包含子文件夹。 */
internal fun AppViewModel.openLocalFolderFromPath(
    path: String,
    appendOnly: Boolean,
    recursive: Boolean = false,
) {
    viewModelScope.launch {
        val dir = File(path)
        val entries = withContext(Dispatchers.IO) { scanLocalFolderPath(dir, recursive) }
        if (entries.isEmpty()) {
            showOsd("打开文件夹", "文件夹中没有可播放的音视频文件")
            return@launch
        }
        if (appendOnly) {
            addLocalFolderEntries(entries, playFirst = false, folderName = dir.name)
        } else {
            _pendingLocalFolder.value = LocalFolderPending(
                folderName = dir.name,
                entries = entries,
                recursive = recursive,
                sourcePath = path,
            )
        }
    }
}

/** 用户确认文件夹打开方式：播放全部 / 添加到当前播放列表。 */
internal fun AppViewModel.confirmPendingLocalFolder(appendOnly: Boolean) {
    val pending = _pendingLocalFolder.value ?: return
    if (pending.loading || pending.entries.isEmpty()) return
    _pendingLocalFolder.value = null
    addLocalFolderEntries(pending.entries, playFirst = !appendOnly, folderName = pending.folderName)
}

/**
 * 把文件夹里的文件加入本地列表。
 * 一次打开文件夹生成一条本地列表，名称取文件夹名，条目内包含该目录扫到的文件。
 */
private fun AppViewModel.addLocalFolderEntries(
    entries: List<LocalFolderEntry>,
    playFirst: Boolean,
    folderName: String = "",
) {
    viewModelScope.launch {
        val firstUrl = entries.first().url
        var added = 0
        var localSourceId = ""
        val newChannels = mutableListOf<IptvChannel>()
        withContext(Dispatchers.IO) {
            val existingUrls = _channels.value.mapTo(mutableSetOf()) { it.url }
            for (entry in entries) {
                if (entry.url in existingUrls) continue
                // 第一条真正要新增的频道才建条目，避免空文件夹留下空条目
                if (localSourceId.isEmpty()) {
                    localSourceId = createLocalSourceEntry(
                        folderName.ifBlank { "本地文件夹" }, "folder"
                    ) ?: ""
                }
                repository.addChannel(entry.url, entry.name, entry.group, localSourceId).onSuccess {
                    added++
                    existingUrls.add(entry.url)
                    newChannels += IptvChannel(
                        name = entry.name, url = entry.url, group = entry.group, source = "",
                        localSource = localSourceId,
                    )
                }.onFailure { e ->
                    Log.w(AppViewModel.TAG, "addLocalFolderEntries failed: ${entry.url} ${e.message}")
                }
            }
            if (added == 0 && localSourceId.isNotEmpty()) {
                // 一个都没加成功：删掉刚建的空条目，不在列表里留空行
                repository.deleteLocalSource(localSourceId)
            }
        }
        loadLocalSources()
        if (newChannels.isNotEmpty()) {
            _channels.value = _channels.value + newChannels
            _groups.value = (_groups.value + newChannels.map { it.group })
                .filter { it.isNotEmpty() }
                .distinct()
            refreshLocalAudioNames()
        }
        if (!playFirst) {
            showOsd("添加到播放列表", "新增 $added 个，共 ${entries.size} 个文件")
            return@launch
        }
        val firstIdx = _channels.value.indexOfFirst { it.url == firstUrl }
        if (firstIdx >= 0) {
            playChannel(firstIdx)
        } else {
            showOsd("打开文件夹", "没有可播放的文件")
        }
    }
}

/** 递归扫描的最大目录深度，防止异常目录结构导致无限递归 */
private const val MAX_FOLDER_DEPTH = 64

/**
 * 扫描 SAF 目录；recursive=true 时递归子目录。
 * 用 documentId 去重并限制深度，防止目录循环。
 */
private fun scanLocalFolderTree(
    app: Application,
    treeUri: Uri,
    recursive: Boolean = false,
): List<LocalFolderEntry> {
    val resolver = app.contentResolver
    val treeDocId = try {
        DocumentsContract.getTreeDocumentId(treeUri)
    } catch (e: Exception) {
        Log.w(AppViewModel.TAG, "getTreeDocumentId failed: ${e.message}")
        return emptyList()
    }
    val projection = arrayOf(
        DocumentsContract.Document.COLUMN_DOCUMENT_ID,
        DocumentsContract.Document.COLUMN_DISPLAY_NAME,
        DocumentsContract.Document.COLUMN_MIME_TYPE,
    )
    val result = mutableListOf<LocalFolderEntry>()
    val visited = mutableSetOf<String>()

    fun scanDir(dirDocId: String, depth: Int) {
        if (depth > MAX_FOLDER_DEPTH || !visited.add(dirDocId)) return
        val childrenUri = DocumentsContract.buildChildDocumentsUriUsingTree(treeUri, dirDocId)
        try {
            resolver.query(childrenUri, projection, null, null, null)?.use { cursor ->
                while (cursor.moveToNext()) {
                    val childId = cursor.getString(0) ?: continue
                    val name = cursor.getString(1) ?: continue
                    val mime = cursor.getString(2)
                    if (mime == DocumentsContract.Document.MIME_TYPE_DIR) {
                        if (recursive) scanDir(childId, depth + 1)
                        continue
                    }
                    val childUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, childId)
                    buildFolderEntry(childUri.toString(), name, mime)?.let { result.add(it) }
                }
            }
        } catch (e: Exception) {
            Log.w(AppViewModel.TAG, "scanLocalFolderTree query failed: ${e.message}")
        }
    }

    scanDir(treeDocId, 0)
    return result.distinctBy { it.url }.sortedBy { it.name.lowercase() }
}

/** 扫描文件系统目录；recursive=true 时递归子目录。 */
private fun scanLocalFolderPath(dir: File, recursive: Boolean): List<LocalFolderEntry> {
    val files = if (recursive) {
        collectFolderFilesRecursive(dir)
    } else {
        dir.listFiles().orEmpty().filter { it.isFile }
    }
    val seen = mutableSetOf<String>()
    return files
        .filter { it.isFile && it.extension.lowercase() in MEDIA_FILE_EXTS }
        .sortedBy { it.absolutePath.lowercase() }
        .mapNotNull { file ->
            val key = try {
                file.canonicalPath.lowercase()
            } catch (e: Exception) {
                file.absolutePath.lowercase()
            }
            if (!seen.add(key)) {
                null
            } else {
                buildFolderEntry(file.absolutePath, file.name, null)
            }
        }
}

/**
 * 递归收集文件；用 canonicalPath 记录已访问目录，
 * 软链接/目录循环不会重复进入，同一物理文件也只保留一次。
 */
private fun collectFolderFilesRecursive(root: File): List<File> {
    val result = mutableListOf<File>()
    val visited = mutableSetOf<String>()

    fun walk(dir: File, depth: Int) {
        if (depth > MAX_FOLDER_DEPTH) return
        val key = try {
            dir.canonicalPath.lowercase()
        } catch (e: Exception) {
            dir.absolutePath.lowercase()
        }
        if (!visited.add(key)) return
        val children = try {
            dir.listFiles()
        } catch (e: Exception) {
            null
        } ?: return
        for (child in children) {
            if (child.isDirectory) walk(child, depth + 1) else result.add(child)
        }
    }

    walk(root, 0)
    return result
}

private fun buildFolderEntry(url: String, displayName: String, mime: String?): LocalFolderEntry? {
    val ext = displayName.substringAfterLast('.', "").lowercase()
    val isAudio = mime?.startsWith("audio/", ignoreCase = true) == true ||
        mime == "application/ogg" || ext in AUDIO_FILE_EXTS
    val isVideo = mime?.startsWith("video/", ignoreCase = true) == true || ext in VIDEO_FILE_EXTS
    if (!isAudio && !isVideo) return null
    val baseName = displayName.substringBeforeLast('.').ifBlank { displayName }
    return LocalFolderEntry(
        url = url,
        name = baseName,
        group = if (isAudio) "本地音乐" else "本地视频",
    )
}

internal fun AppViewModel.playUrl(url: String) {
    if (url.isBlank()) {
        showOsd("请输入 URL")
        return
    }
    Log.i(AppViewModel.TAG, "playUrl: $url")
    _channelDisplayInfo.value = ChannelDisplayInfo(
        name = url.substringAfterLast('/').takeIf { it.isNotEmpty() } ?: url,
        idx = -1, isLocal = true
    )
    // 添加到本地频道列表（如果尚未存在）
    viewModelScope.launch {
        val existing = _channels.value.find { it.url == url }
        if (existing == null) {
            val name = url.substringAfterLast('/').takeIf { it.isNotEmpty() } ?: url
            repository.addChannel(url, name, "本地").onSuccess { idx ->
                loadChannels()
                _currentIdx.value = idx
            }
        } else {
            _currentIdx.value = _channels.value.indexOfFirst { it.url == url }
        }
    }
    _playbackState.value = PlaybackState(mode = PlayMode.LIVE)
    updateCurrentPlaybackUrl(url)
    currentPlaybackName = url
    currentIsLocalFile = true
    refreshCurrentBookmarks()
    // MPV 支持全部协议，直接播放
    mpv.playFile(url)
    showOsd("网络流", url)
    closeAllPanels()
    _showHome.value = false  // 切换到播放器界面
}

/**
 * 导入结果提示的兜底通道。
 * 竖屏下 OSD 根本不渲染、横屏时又常被面板盖住，导入失败会表现成「点了没反应」，
 * 所以失败一定要补一条 Toast，不能只写 OSD。
 */
private fun AppViewModel.toastImportResult(message: String) {
    runCatching {
        android.widget.Toast.makeText(
            getApplication(), message, android.widget.Toast.LENGTH_LONG
        ).show()
    }
}

/** 导入后等界面频道列表刷新的上限：loadChannels 是异步的，日志要等它真的落地 */
private const val IMPORT_REFRESH_WAIT_MS = 15_000L

internal fun AppViewModel.importPlaylist(uri: Uri) {
    viewModelScope.launch {
        showOsd("正在导入播放列表...")
        val app = getApplication<Application>()
        // 选中的文件与显示名先落日志：事后只看日志也要能确认「导的是哪一个文件」
        val displayName = resolveLocalSourceName(app, uri)
        val uriText = uri.toString().take(200)
        val beforeCount = _channels.value.size
        val content = withContext(Dispatchers.IO) {
            try {
                app.contentResolver.openInputStream(uri)?.use {
                    it.bufferedReader().readText()
                }
            } catch (e: Exception) {
                Log.e(AppViewModel.TAG, "importPlaylist read failed: $displayName", e)
                TraceLog.error(
                    "import",
                    "播放列表读取失败 name=$displayName uri=$uriText: " +
                        "${e.javaClass.simpleName}: ${e.message?.take(200)}"
                )
                null
            }
        } ?: run {
            showOsd("导入失败", "无法读取文件")
            toastImportResult("导入失败：无法读取文件")
            return@launch
        }
        TraceLog.event(
            "import",
            "开始导入 name=$displayName 字符数=${content.length} uri=$uriText " +
                "导入前频道数=$beforeCount"
        )
        val result = repository.importChannels(content, displayName)
        result.fold(
            onSuccess = { (count, epgUrl) ->
                if (count <= 0) {
                    // Python 侧已把「解析出 0 条」判为失败，这里兜住任何漏网的 0，绝不显示导入成功
                    reportImportFailure("未解析到任何频道", displayName, content.length, beforeCount)
                } else {
                    showOsd("导入成功", "已导入 $count 个频道")
                    toastImportResult("已导入 $count 个频道")
                    setChannelsTab(ChannelTab.LOCAL)
                    loadChannels()
                    // 每次导入都会生成一条本地列表条目，刷新配置中心的条目列表
                    loadLocalSources()
                    // 刷新是异步的：等列表真的涨到「导入前 + 本次条数」再记一条，
                    // 日志才能分别对出「写进去了多少」和「界面刷新成了多少」
                    val expected = beforeCount + count
                    val refreshed = withTimeoutOrNull(IMPORT_REFRESH_WAIT_MS) {
                        channels.first { it.size >= expected }
                    }
                    val list = refreshed ?: _channels.value
                    val localCount = list.count { it.source.isEmpty() }
                    TraceLog.event(
                        "import",
                        "导入完成 name=$displayName 解析=$count " +
                            "epgUrl=${if (epgUrl.isEmpty()) "无" else "有"} " +
                            "期望频道数=$expected 刷新后频道数=${list.size} " +
                            "本地频道数=$localCount " +
                            "刷新${if (refreshed == null) "超时（可能加载失败）" else "已生效"}"
                    )
                    // 自动添加 M3U 中定义的 EPG 源
                    if (epgUrl.isNotEmpty()) {
                        addEpgSourceFromM3u(epgUrl)
                    }
                }
            },
            onFailure = { e ->
                reportImportFailure(
                    e.message ?: "未知错误", displayName, content.length, beforeCount
                )
            }
        )
    }
}

/** 导入失败的统一出口：OSD + Toast + 日志（日志带文件、长度与失败原因，绝不写正文） */
private fun AppViewModel.reportImportFailure(
    reason: String,
    displayName: String,
    contentChars: Int,
    beforeCount: Int,
) {
    showOsd("导入失败", reason)
    toastImportResult("导入失败：$reason")
    TraceLog.error(
        "import",
        "导入失败 name=$displayName 字符数=$contentChars 导入前频道数=$beforeCount " +
            "原因=${reason.take(200)}"
    )
}

/** mpv 支持的外挂字幕扩展名（按真实扩展名保存，不能一律改写成 .srt） */
private val SUPPORTED_SUBTITLE_EXTS = setOf(
    "srt", "ass", "ssa", "vtt", "sub", "idx", "sup", "ttml", "dfxp", "lrc"
)

/** 通过 SAF 查询用户所选文件的真实显示名（含真实扩展名） */
private fun querySubtitleDisplayName(
    resolver: android.content.ContentResolver,
    uri: Uri
): String? {
    return try {
        resolver.query(uri, arrayOf(android.provider.OpenableColumns.DISPLAY_NAME), null, null, null)
            ?.use { cursor -> if (cursor.moveToFirst()) cursor.getString(0) else null }
    } catch (e: Exception) {
        Log.w(AppViewModel.TAG, "querySubtitleDisplayName failed: ${e.message}")
        null
    }
}

internal fun AppViewModel.loadSubtitleFile(uri: Uri) {
    viewModelScope.launch {
        val resolver = getApplication<Application>().contentResolver
        val displayName = querySubtitleDisplayName(resolver, uri)
        // 优先用 SAF 显示名的扩展名，其次退回 URI 末段
        val rawName = displayName ?: uri.lastPathSegment ?: ""
        val ext = rawName.substringAfterLast('.', "").lowercase().trim()

        // 格式校验：扩展名不在支持列表时如实失败，不保存成 .srt 假装成功
        if (ext.isEmpty() || ext !in SUPPORTED_SUBTITLE_EXTS) {
            showOsd("字幕加载失败", if (ext.isEmpty()) "无法识别字幕格式" else "不支持的格式 .$ext")
            return@launch
        }

        // SAF 返回的 content:// URI 需要拷贝到缓存目录才能给 mpv 用；保留真实扩展名
        val subFile = withContext(Dispatchers.IO) {
            try {
                val cacheDir = getApplication<Application>().cacheDir
                val tempFile = File(cacheDir, "subtitle_${System.currentTimeMillis()}.$ext")
                resolver.openInputStream(uri)?.use { input ->
                    tempFile.outputStream().use { input.copyTo(it) }
                }
                tempFile.absolutePath
            } catch (e: Exception) {
                Log.e(AppViewModel.TAG, "loadSubtitleFile copy failed", e)
                null
            }
        } ?: run {
            showOsd("字幕加载失败", "无法读取文件")
            return@launch
        }

        // 记录 sub-add 前的轨道列表，用实际变化判断是否真的加载成功，而不是无条件提示成功
        val beforeTracks = mpv.trackListJson.value
        if (!mpv.addSubtitleFile(subFile)) {
            showOsd("字幕加载失败", "播放器未就绪")
            return@launch
        }
        val loaded = withTimeoutOrNull(2000) {
            while (mpv.trackListJson.value == beforeTracks) delay(100)
            true
        } ?: false
        if (loaded) {
            showOsd("字幕已加载", displayName ?: subFile.substringAfterLast('/'))
        } else {
            showOsd("字幕加载失败", "无法解析该字幕文件")
        }
    }
}

internal fun AppViewModel.takeScreenshot(mode: String = "video") {
    // mediacodec_embed 让解码器直接写 Surface，mpv 画面层（screenshot 命令）拿不到帧
    if (_currentVo.value == "mediacodec_embed") {
        showOsd("截图不可用", "当前为 MediaCodec 直写渲染，请先在播放器设置切回 GPU 渲染")
        return
    }
    viewModelScope.launch {
        val now = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
        val filename = "screenshot_$now.png"

        val savedPath = withContext(Dispatchers.IO) {
            try {
                val app = getApplication<Application>()
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    // Android 10+ 用 MediaStore 写到 Pictures 目录
                    val resolver = app.contentResolver
                    val values = ContentValues().apply {
                        put(MediaStore.MediaColumns.DISPLAY_NAME, filename)
                        put(MediaStore.MediaColumns.MIME_TYPE, "image/png")
                        put(MediaStore.MediaColumns.RELATIVE_PATH, "Pictures/IPTV_Screenshots")
                    }
                    val uri = resolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)
                        ?: return@withContext null
                    // mpv screenshot-to-file 需要文件路径，不能直接写 content:// URI
                    // 先截到缓存目录，再复制到 MediaStore
                    val cacheFile = File(app.cacheDir, filename)
                    // 命令由 MpvScreenshotController 投递到后台线程执行，这里只等 mpv 把
                    // 文件写完；4K 帧编 PNG 可能超过 10 秒，所以等待上限放宽到 12 秒
                    mpv.screenshotToFile(cacheFile.absolutePath, mode)
                    var retry = 0
                    while (!cacheFile.exists() && retry < 60) {
                        delay(200)
                        retry++
                    }
                    if (cacheFile.exists()) {
                        resolver.openOutputStream(uri)?.use { out ->
                            cacheFile.inputStream().use { it.copyTo(out) }
                        }
                        cacheFile.delete()
                        "Pictures/IPTV_Screenshots/$filename"
                    } else null
                } else {
                    // Android 9 及以下，直接写到公共目录
                    @Suppress("DEPRECATION")
                    val dir = File(
                        Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_PICTURES),
                        "IPTV_Screenshots"
                    )
                    if (!dir.exists()) dir.mkdirs()
                    val file = File(dir, filename)
                    // 同 Q+ 分支：命令已异步下发，等待落盘即可
                    mpv.screenshotToFile(file.absolutePath, mode)
                    var retry = 0
                    while (!file.exists() && retry < 60) {
                        delay(200)
                        retry++
                    }
                    if (file.exists()) file.absolutePath else null
                }
            } catch (e: Exception) {
                Log.e(AppViewModel.TAG, "takeScreenshot failed", e)
                null
            }
        }
        if (savedPath != null) {
            showOsd("截图已保存", savedPath)
        } else {
            showOsd("截图失败")
        }
    }
}

internal fun AppViewModel.startBurstScreenshot(intervalSec: Double, total: Int, mode: String = "video") {
    if (_burstActive.value) return
    _burstActive.value = true
    _burstCount.value = 0
    _burstTotal.value = total
    showOsd("连拍截图", "开始：间隔 ${intervalSec}s，共 $total 张")
    burstJob = viewModelScope.launch {
        for (i in 1..total) {
            if (!isActive) break
            _burstCount.value = i
            takeScreenshot(mode)
            if (i < total) {
                kotlinx.coroutines.delay((intervalSec * 1000).toLong())
            }
        }
        _burstActive.value = false
        showOsd("连拍截图", "完成：$total 张已保存到 Pictures/IPTV_Screenshots")
    }
}

internal fun AppViewModel.stopBurstScreenshot() {
    burstJob?.cancel()
    burstJob = null
    _burstActive.value = false
    showOsd("连拍截图", "已停止（已拍 ${_burstCount.value} 张）")
}

/** 是否处于「没有任何频道」状态：后端无频道且本地列表为空、且不在加载订阅源 */
internal fun AppViewModel.isZeroChannelState(): Boolean {
    val status = _iptvStatus.value ?: return false
    return status.inited && !status.sourceLoading && status.channelsTotal == 0 && _channels.value.isEmpty()
}

/** 零频道播放页按 OK：直接打开订阅源管理面板，并把初始焦点放到 URL 输入框 */
internal fun AppViewModel.openSourceManagerForAdd() {
    if (!_sourceManagerOpen.value) toggleSourceManager()
    // toggleSourceManager 打开时会重置为默认焦点，这里再置为直达 URL 输入框
    _sourceManagerFocusUrl.value = true
}

internal fun AppViewModel.toggleSourceManager() {
    _sourceManagerOpen.value = !_sourceManagerOpen.value
    if (_sourceManagerOpen.value) {
        // 普通入口（统一面板等）保持默认初始焦点
        _sourceManagerFocusUrl.value = false
        loadSources()
        loadEpgSources()
        // 刷新频道列表：用户可能通过局域网管理页面在电脑端添加了订阅源，
        // 服务器端已自动加载频道，这里同步到 Android 端
        loadChannels()
        refreshAdminServerStatus()
    } else {
        // 关闭面板时自动显示控制层；并清掉「直达 URL 输入框」标记，
        // 避免下次从统一面板进入时继承该初始焦点
        _sourceManagerFocusUrl.value = false
        showControlsAutoHide()
    }
}

internal fun AppViewModel.setSourceTab(tab: SourceTab) { _sourceTab.value = tab }

internal fun AppViewModel.togglePlayerSettings() {
    _playerSettingsOpen.value = !_playerSettingsOpen.value
    Log.i(AppViewModel.TAG, "togglePlayerSettings: open=${_playerSettingsOpen.value}")
    if (!_playerSettingsOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.setPlayerVo(vo: String) {
    // 用户手动改过渲染方式：后续默认值迁移不得覆盖
    userPrefs.markRenderPathUserChosen()
    // arm32 电视/盒子：运行中把 vo 切到 mediacodec_embed 会让 mpv 在 video-reconfig
    // 阶段直接结束进程（exit(1)，无 Java 异常）。这里只落盘选择，等重启播放器后
    // 以 init option 的形式建立直写 Surface（该路径实测可用）。
    if (vo == "mediacodec_embed" && userPrefs.isArm32TvDevice() && actualVo.value != "mediacodec_embed") {
        userPrefs.setVo(vo)
        userPrefs.setHwdec("mediacodec")
        userPrefs.setVoFallbackConfirmed(true)
        // 用户明确重选：解除黑名单，让下次冷启动再试一次直写
        userPrefs.setHwdecBlacklisted(false)
        _currentVo.value = vo
        _currentHwdec.value = "mediacodec"
        showOsd("播放器设置", "已选择直写 Surface：重启播放器后生效")
        return
    }
    userPrefs.setVo(vo)
    _currentVo.value = vo
    // 用户显式重选 vo：清掉本进程「已自动回退」记忆，允许再次尝试默认 mediacodec_embed 路径
    mpvSingleton.resetVoFallbackForUser()
    val hwdec = when {
        vo == "mediacodec_embed" -> "mediacodec"
        // arm32 电视/盒子：gpu/gpu-next 只允许软解（AImageReader 直通与 copy-back 都会崩）
        userPrefs.isTvEmbedRequired() && _currentHwdec.value != "no" -> "no"
        else -> userPrefs.getHwdec()
    }
    if (vo == "mediacodec_embed") {
        // 切换到 mediacodec_embed 时，hwdec 也应为 mediacodec
        userPrefs.setHwdec(hwdec)
        _currentHwdec.value = hwdec
        // 标记已 fallback（不需要再黑屏检测）
        userPrefs.setVoFallbackConfirmed(true)
    } else if (vo == "gpu" || vo == "gpu-next") {
        // 切换到 gpu / gpu-next 时，清除 fallback 标记，重新启用黑屏检测
        userPrefs.setVoFallbackConfirmed(false)
        if (hwdec != _currentHwdec.value) {
            userPrefs.setHwdec(hwdec)
            _currentHwdec.value = hwdec
        }
    }
    // vo 切换只在 MPV 模式下有意义（其他播放器无 vo 概念）
    val hasFile = (_player.value as? MpvController)?.setVoAndHwdec(vo, hwdec)
    val suffix = (if (hasFile != null) "，已重新加载" else "（重启后生效）") +
        if (vo == "mediacodec_embed") "；此模式不支持字幕/截图" else ""
    showOsd("播放器设置", "vo=$vo$suffix")
}

internal fun AppViewModel.setPlayerHwdec(hwdec: String, byUser: Boolean = true) {
    if (byUser) userPrefs.markRenderPathUserChosen()
    // arm32 电视/盒子：硬解只允许 mediacodec 直写 Surface；用户点「重试硬件解码」时
    // 必须带上 mediacodec_embed，不能停在 gpu + mediacodec（AImageReader 路径）。
    var vo = _currentVo.value
    if (hwdec != "no" && userPrefs.isTvEmbedRequired() && vo != "mediacodec_embed") {
        vo = "mediacodec_embed"
    }
    if (vo != _currentVo.value) {
        userPrefs.setVo(vo)
        _currentVo.value = vo
        mpvSingleton.resetVoFallbackForUser()
    }
    userPrefs.setHwdec(hwdec)
    _currentHwdec.value = hwdec
    // 用户显式选择硬解：解除崩溃黑名单 + 清会话降级，给一次干净的重试机会
    if (byUser) {
        (_player.value as? MpvController)?.confirmHardwareDecodeSelection(hwdec)
    }
    (_player.value as? MpvController)?.setVoAndHwdec(vo, hwdec)
    showOsd("播放器设置", "vo=$vo，hwdec=$hwdec")
}

internal fun AppViewModel.setRtspTransport(transport: String) {
    userPrefs.setRtspTransport(transport)
    _currentRtspTransport.value = transport
    showOsd("播放器设置", "RTSP 传输: $transport")
}

/** 切换 ExoPlayer 视频渲染视图（SurfaceView/TextureView）。
 * 播放器视图层（updatePlayerView）按 tag 比对自动重建渲染视图，播放不中断。 */
internal fun AppViewModel.setExoSurfaceView(useSurfaceView: Boolean) {
    _exoSurfaceView.value = useSurfaceView
    userPrefs.setExoSurfaceView(useSurfaceView)
}

internal fun AppViewModel.setHardwareDecode(enabled: Boolean) {
    val player = _player.value ?: return
    val success = try {
        player.setHardwareDecode(enabled)
    } catch (e: Exception) {
        Log.e(AppViewModel.TAG, "setHardwareDecode failed", e)
        false
    }
    if (success) {
        // MPV 模式下同步更新 vo/hwdec 状态（UI 显示用）
        if (player is MpvController) {
            // 电视/盒子硬解固定 mediacodec_embed + mediacodec；手机 gpu-next + mediacodec 直通；
            // 软解时 mediacodec_embed 没有解码器直渲，vo 退回 gpu。
            val newVo = userPrefs.voForHardwareDecode(enabled, _currentVo.value)
            val newHwdec = userPrefs.hwdecForHardwareDecode(enabled, _currentHwdec.value)
            userPrefs.markRenderPathUserChosen()
            if (newVo != _currentVo.value) {
                userPrefs.setVo(newVo)
                _currentVo.value = newVo
            }
            userPrefs.setHwdec(newHwdec)
            _currentHwdec.value = newHwdec
        }
        // 更新通用硬件解码状态（UI 自动响应）
        _hardwareDecode.value = enabled
        showOsd("播放器设置", if (enabled) "硬件解码" else "软件解码")
    } else {
        showOsd("播放器设置", "切换失败（当前 vo 不支持软解）")
    }
}

internal fun AppViewModel.applyVoChange(vo: String) {
    val player = _player.value ?: return
    if (player !is MpvController) return
    try {
        player.setVoAndHwdec(vo, userPrefs.getHwdec())
        _currentVo.value = vo
        userPrefs.setVo(vo)
        // 重新加载当前频道
        val url = currentPlaybackUrl
        if (url.isNotEmpty()) {
            player.playFile(url)
        }
        // 渲染路径变了就换 Surface：Realtek 系解码器在旧 Surface 上重建 VO 会 configure 失败
        requestSurfaceReset("vo-change")
        Log.i(AppViewModel.TAG, "applyVoChange: vo=$vo, reloading $url")
    } catch (e: Exception) {
        Log.e(AppViewModel.TAG, "applyVoChange failed", e)
        showOsd("播放器设置", "切换失败: ${e.message}")
    }
}

internal fun AppViewModel.isHardwareDecodeEnabled(): Boolean {
    return _player.value?.isHardwareDecodeEnabled() ?: true
}

internal fun AppViewModel.resetPlayerSettings() {
    userPrefs.resetPlayerSettings()
    _currentVo.value = userPrefs.getVo()
    _currentHwdec.value = userPrefs.getHwdec()
    _currentDeinterlace.value = userPrefs.getDeinterlace()
    _hdrMode.value = HdrMode.DISABLE
    // 恢复默认应立即生效
    (_player.value as? MpvController)?.setVoAndHwdec(_currentVo.value, _currentHwdec.value)
    (_player.value as? MpvController)?.setDeinterlace(_currentDeinterlace.value)
    // 已加载视频时立即应用重置后的 HDR 配置（disable → SDR 默认值）
    if (mpv.fileLoaded.value) {
        applyHdrOnFileLoaded()
    }
    showOsd("播放器设置", "已重置为默认值")
}

internal fun AppViewModel.exportConfig() {
    viewModelScope.launch {
        showOsd("备份", "正在导出配置...")
        val pyConfig = withContext(Dispatchers.IO) { repository.exportConfig() }
        pyConfig.fold(
            onSuccess = { pyJson ->
                viewModelScope.launch {
                    // 备份 JSON 组装（收藏/历史/队列可能上千条）、写盘、以及
                    // AppStorage.isUsingShared 的写探针都是 CPU/磁盘操作，统一放 IO 线程。
                    val (written, isShared) = withContext(Dispatchers.IO) {
                        val ok = writeBackupToFile(buildFullBackup(pyJson))
                        val app = getApplication<Application>()
                        Pair(ok, com.iptv.scanner.editor.pro.data.AppStorage.isUsingShared(app))
                    }
                    if (written) {
                        showOsd(
                            "备份",
                            if (isShared) "已导出到 /sdcard/GuangYu/exports/"
                            else "已导出到下载目录"
                        )
                    } else {
                        showOsd("备份", "导出失败：无法写入文件")
                    }
                }
            },
            onFailure = { showOsd("备份", "导出失败", it.message ?: "") }
        )
    }
}

internal fun AppViewModel.importConfig(uri: Uri) {
    viewModelScope.launch {
        showOsd("恢复", "正在导入配置...")
        val result = withContext(Dispatchers.IO) {
            val json = readBackupFromFile(uri)
                ?: return@withContext Result.failure<Unit>(Exception("读取文件失败"))
            restoreFullBackup(json)
        }
        result.fold(
            onSuccess = {
                showOsd("恢复", "配置已恢复，正在加载频道...")
                loadSources()
                loadEpgSources()
                loadChannels()
                loadUserPrefs()
            },
            onFailure = { showOsd("恢复", "恢复失败", it.message ?: "") }
        )
    }
}

internal fun AppViewModel.buildFullBackup(pyConfigJson: String): String {
    val now = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).format(Date())
    val pyConfig = JSONObject(pyConfigJson)
    val backup = JSONObject().apply {
        put("backup_version", 1)
        put("backup_time", now)
        // Python 配置（订阅源 + EPG 源）
        put("playlist_sources", pyConfig.optJSONArray("playlist_sources") ?: JSONArray())
        put("epg_sources", pyConfig.optJSONArray("epg_sources") ?: JSONArray())
        // UserPrefs 配置（收藏/历史/队列；URL 版为持久真相源，idx 版向后兼容）
        put("favorites", JSONArray(userPrefs.getFavorites().toList()))
        put("favorites_urls", JSONArray(userPrefs.getFavoriteUrls().toList()))
        put("history", JSONArray(userPrefs.getHistory()))
        put("history_urls", JSONArray(userPrefs.getHistoryUrls()))
        put("queue", JSONArray(userPrefs.getQueue()))
        put("queue_urls", JSONArray(userPrefs.getQueueUrls()))
        // 播放器设置
        put("player_vo", userPrefs.getVo())
        put("player_hwdec", userPrefs.getHwdec())
        put("player_vo_fallback", userPrefs.isVoFallbackConfirmed())
    }
    return backup.toString(2)
}

internal suspend fun AppViewModel.restoreFullBackup(json: String): Result<Unit> {
    return try {
        val backup = JSONObject(json)
        // 构造 Python import_config 需要的 JSON（只含 playlist_sources + epg_sources）
        val pyConfig = JSONObject().apply {
            put("playlist_sources", backup.optJSONArray("playlist_sources") ?: JSONArray())
            put("epg_sources", backup.optJSONArray("epg_sources") ?: JSONArray())
        }
        val pyResult = repository.importConfig(pyConfig.toString())
        if (pyResult.isFailure) return pyResult

        // 恢复 UserPrefs（URL 版优先：频道重排后仍能按 URL 匹配）
        var restoredFavoriteUrls: Set<String>? = null
        backup.optJSONArray("favorites_urls")?.let { arr ->
            val set = (0 until arr.length()).mapNotNull { arr.optString(it, "").takeIf { s -> s.isNotEmpty() } }.toSet()
            restoredFavoriteUrls = set
            userPrefs.setFavoriteUrls(set)
        }
        backup.optJSONArray("favorites")?.let { arr ->
            val set = (0 until arr.length()).mapNotNull { arr.optInt(it, -1).takeIf { i -> i >= 0 } }.toSet()
            userPrefs.setFavorites(set)
            // 旧备份只有 idx 版：用当前频道表尽力换成 URL，再写入 Python 真源
            if (restoredFavoriteUrls == null) {
                val all = _channels.value
                restoredFavoriteUrls = set.mapNotNull { all.getOrNull(it)?.url }.toSet()
            }
        }
        restoredFavoriteUrls?.let { urls ->
            val pyFav = repository.replaceFavoriteUrls(urls)
            if (pyFav.isFailure) return pyFav.map { Unit }
            userPrefs.markFavoritesMigrated()
        }
        backup.optJSONArray("history_urls")?.let { arr ->
            val list = (0 until arr.length()).mapNotNull { arr.optString(it, "").takeIf { s -> s.isNotEmpty() } }
            userPrefs.setHistoryUrls(list)
        }
        backup.optJSONArray("history")?.let { arr ->
            val list = (0 until arr.length()).mapNotNull { arr.optInt(it, -1).takeIf { i -> i >= 0 } }
            userPrefs.setHistory(list)
        }
        backup.optJSONArray("queue_urls")?.let { arr ->
            val list = (0 until arr.length()).mapNotNull { arr.optString(it, "").takeIf { s -> s.isNotEmpty() } }
            userPrefs.setQueueUrls(list)
        }
        backup.optJSONArray("queue")?.let { arr ->
            val list = (0 until arr.length()).mapNotNull { arr.optInt(it, -1).takeIf { i -> i >= 0 } }
            userPrefs.setQueue(list)
        }
        backup.optString("player_vo").takeIf { it.isNotEmpty() }?.let { userPrefs.setVo(it) }
        backup.optString("player_hwdec").takeIf { it.isNotEmpty() }?.let { userPrefs.setHwdec(it) }
        if (backup.has("player_vo_fallback")) {
            userPrefs.setVoFallbackConfirmed(backup.optBoolean("player_vo_fallback"))
        }

        Result.success(Unit)
    } catch (e: Exception) {
        Log.e(AppViewModel.TAG, "restoreFullBackup failed", e)
        Result.failure(e)
    }
}

/**
 * 把导出内容写入统一导出目录（共享目录可用时为 /sdcard/GuangYu/exports）。
 * 共享目录不可用返回 null，调用方继续走 MediaStore Downloads，保证用户仍能拿到文件。
 */
internal fun AppViewModel.writeExportFile(filename: String, bytes: ByteArray): java.io.File? {
    val app = getApplication<Application>()
    val file = com.iptv.scanner.editor.pro.data.AppStorage.exportFile(app, filename) ?: return null
    return try {
        file.writeBytes(bytes)
        file
    } catch (e: Exception) {
        Log.e(AppViewModel.TAG, "writeExportFile failed: ${file.absolutePath}", e)
        null
    }
}

internal fun AppViewModel.writeBackupToFile(json: String): Boolean {
    val now = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
    val filename = "IPTV_backup_$now.json"
    return try {
        val app = getApplication<Application>()
        val direct = writeExportFile(filename, json.toByteArray())
        if (direct != null) {
            Log.i(AppViewModel.TAG, "Backup written to ${direct.absolutePath}")
            return true
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val resolver = app.contentResolver
            val values = ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, filename)
                put(MediaStore.MediaColumns.MIME_TYPE, "application/json")
                put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
            }
            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: return false
            resolver.openOutputStream(uri)?.use { it.write(json.toByteArray()) } ?: return false
        } else {
            @Suppress("DEPRECATION")
            val dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
            if (!dir.exists()) dir.mkdirs()
            File(dir, filename).writeText(json)
        }
        Log.i(AppViewModel.TAG, "Backup written to Downloads/$filename")
        true
    } catch (e: Exception) {
        Log.e(AppViewModel.TAG, "writeBackupToFile failed", e)
        false
    }
}



internal fun AppViewModel.setLogLevel(level: String) {
if (_logLevel.value == level) return
userPrefs.setLogLevel(level)
_logLevel.value = level
// 运行时切换 MPV 日志等级（立即生效，无需重启）
mpvSingleton.setMpvLogLevel(level)
// 同步切换 Python 日志的显示级别（只影响 logcat / 应用内查看，app.log 始终全量）
viewModelScope.launch {
    withContext(Dispatchers.IO) {
        repository.setLogLevel(level)
    }
}
val levelName = when (level) {
"debug" -> "调试"
"info" -> "信息"
"warn" -> "警告"
"error" -> "错误"
else -> level
}
showOsd("播放器设置", "日志等级: $levelName")
}


internal fun AppViewModel.setPortraitTab(tab: PortraitTab) {
        _portraitTab.value = tab
    }


internal fun AppViewModel.setListSourceTab(tab: ListSourceTab) {
    _listSourceTab.value = tab
    if (tab != ListSourceTab.LOCAL) {
        _localSelectionMode.value = false
        _selectedLocalIndices.value = emptySet()
    }
}

/** 订阅 / 本地两页签的真实频道数（以实际列表数据为准，不看加载状态与缓存计数） */
internal fun AppViewModel.listSourceCounts(): Pair<Int, Int> {
    val all = _channels.value
    val local = all.count { it.source.isEmpty() }
    return (all.size - local) to local
}

/**
 * 自动校正列表页签（订阅 / 本地），与桌面端 `_ensure_playlist_tab_has_content` 一致：
 * 只有"当前页签实际为空、另一页签实际有数据"时才切换，非空页签不会被后台刷新抢走。
 *
 * 额外区分"刚刚变空"与"用户主动停在空页签"：若该页签上次校正时也为空，
 * 说明是用户手动选中的空页签，保持不动，避免刷新把用户的选择抢走。
 */
internal fun AppViewModel.reconcileListSourceTab() {
    val all = _channels.value
    if (all.isEmpty()) return
    val counts = listSourceCounts()
    val previous = listSourceTabCounts
    listSourceTabCounts = counts
    val current = _listSourceTab.value
    val currentEmpty = if (current == ListSourceTab.SUBSCRIPTION) counts.first == 0 else counts.second == 0
    val otherHasData = if (current == ListSourceTab.SUBSCRIPTION) counts.second > 0 else counts.first > 0
    if (!currentEmpty || !otherHasData) return
    val previouslyEmpty = when (current) {
        ListSourceTab.SUBSCRIPTION -> previous?.first == 0
        ListSourceTab.LOCAL -> previous?.second == 0
    }
    if (previouslyEmpty) return
    val target = if (current == ListSourceTab.SUBSCRIPTION) ListSourceTab.LOCAL else ListSourceTab.SUBSCRIPTION
    Log.i(AppViewModel.TAG, "reconcileListSourceTab: ${current.name}(空) -> ${target.name}, sub=${counts.first}, local=${counts.second}")
    _listSourceTab.value = target
}

