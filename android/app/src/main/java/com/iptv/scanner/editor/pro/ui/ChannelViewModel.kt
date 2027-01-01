package com.iptv.scanner.editor.pro.ui

import android.app.Application
import android.app.DownloadManager
import android.content.BroadcastReceiver
import android.media.MediaMetadataRetriever
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.SystemClock
import android.provider.MediaStore
import android.util.Log
import androidx.core.content.FileProvider
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.iptv.scanner.editor.pro.data.IptvChannel
import com.iptv.scanner.editor.pro.data.MusicPlayMode
import com.iptv.scanner.editor.pro.data.EpgMatchMeta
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
import com.iptv.scanner.editor.pro.data.ScanResult
import com.iptv.scanner.editor.pro.data.ScanStatus
import com.iptv.scanner.editor.pro.data.SubtitleItem
import com.iptv.scanner.editor.pro.data.ThumbnailMemoryCache
import com.iptv.scanner.editor.pro.data.ThumbnailStore
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.mpv.MpvController
import com.iptv.scanner.editor.pro.mpv.controller.ThumbnailResult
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
import com.iptv.scanner.editor.pro.player.probe.ProbeOutcome
import com.iptv.scanner.editor.pro.player.probe.StreamProbeResult
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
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

internal fun AppViewModel.moveMultiViewFocus(direction: Int): Boolean {
    val state = _multiViewState.value
    if (!state.active) return false
    val current = state.focusedIndex
    val newIdx = when (state.layout) {
        MultiViewLayout.DUAL -> when (direction) {
            0, 2 -> if (current == 0) 1 else 0  // 左右切换
            else -> return false  // 双画面不支持上下
        }
        MultiViewLayout.QUAD -> {
            // 2x2 网格：0 1
            //          2 3
            val row = current / 2
            val col = current % 2
            when (direction) {
                0 -> if (col == 0) return false else current - 1  // 左
                1 -> if (row == 0) return false else current - 2  // 上
                2 -> if (col == 1) return false else current + 1  // 右
                3 -> if (row == 1) return false else current + 2  // 下
                else -> return false
            }
        }
        MultiViewLayout.NINE -> {
            // 3x3 网格：0 1 2
            //          3 4 5
            //          6 7 8
            val cols = 3
            val row = current / cols
            val col = current % cols
            when (direction) {
                0 -> if (col == 0) return false else current - 1  // 左
                1 -> if (row == 0) return false else current - cols  // 上
                2 -> if (col == cols - 1) return false else current + 1  // 右
                3 -> if (row == cols - 1) return false else current + cols  // 下
                else -> return false
            }
        }
        MultiViewLayout.SINGLE -> return false
    }
    if (newIdx !in state.viewports.indices) return false
    setFocusedViewport(newIdx)
    return true
}

internal fun AppViewModel.toggleShuffleMode(): Boolean {
    val newValue = !_shuffleMode.value
    _shuffleMode.value = newValue
    shuffleHistory.clear()
    shuffleBackStack.clear()
    showOsd(if (newValue) "随机播放：开" else "随机播放：关")
    return newValue
}

internal fun AppViewModel.prevChannel() {
    // 音频页只允许在音乐之间切换，任何入口都不能把上一首切到视频
    if (_isAudioPlayback.value) {
        prevMusic()
        return
    }
    val cur = _currentIdx.value
    val all = _channels.value
    // 停止播放后 _currentIdx=-1：此时播放页只剩黑底，方向键不能变成“无响应”，
    // 直接起播最后一个频道（有频道时），让用户能靠遥控器回到播放状态
    if (cur < 0) {
        if (all.isNotEmpty()) playChannelDebounced(all.lastIndex)
        return
    }
    if (_shuffleMode.value && shuffleBackStack.isNotEmpty()) {
        cur.let { shuffleHistory.add(it) }
        val prev = shuffleBackStack.removeAt(shuffleBackStack.lastIndex)
        playChannelDebounced(prev)
        return
    }
    val channels = _channels.value
    if (channels.isEmpty()) return
    if (channels.size <= 1) return
    // 触屏（手机/车机）：到第一条就停住，不做首尾回绕 —— 回绕会让右侧频道列表
    // 从顶部瞬移到底部，用户分不清列表的头和尾；TV 遥控器保留回绕方便连续换台。
    val wrap = uiMode.value.isTV
    val next = stepPlayableChannelIdx(cur, -1, wrap)
    if (next >= 0 && next != cur) playChannelDebounced(next)
}

/**
 * 核心已废弃（stop 超时 / native 死锁）后的硬闸。
 *
 * 现场（915a38c）：核心终止后 loadfile 被拒绝，但 `打开超时 15000ms` 看门狗
 * 仍在跑 → nextChannel → 再超时 → 再 nextChannel，15s/台转了 10 分 48 秒，
 * 只有 am force-stop 能停。凡是「自动」推进播放的入口都必须先过这道闸：
 * 起播被拒绝后没有任何恢复路径，继续重试只会把同一个失败再演一遍。
 *
 * @return true 表示已拦截，调用方应直接 return
 */
internal fun AppViewModel.blockPlaybackIfCoreDead(action: String): Boolean {
    if (!mpv.isCoreDead()) {
        // 会话已自愈（退出应用再打开复位了废弃标记）：允许下一次判死再提示一次
        coreDeadNoticeShown = false
        return false
    }
    if (!coreDeadNoticeShown) {
        coreDeadNoticeShown = true
        TraceLog.errorBlocking(
            "playback",
            "[playback] 核心已废弃，已停止自动换台 action=$action（需完全退出应用后重新打开）"
        )
        showOsd("播放器内核异常", "mpv 核心无响应，已停止自动换台，请完全退出应用后重新打开")
    }
    return true
}

internal fun AppViewModel.nextChannel() {
    // 核心已废弃：起播必被拒，自动轮台会退化成 15s/台的死循环（915a38c 现场 10 分 48 秒）
    if (blockPlaybackIfCoreDead("nextChannel")) return
    // 同上：音频模式下的下一首/自动连播必须保持音频路由
    if (_isAudioPlayback.value) {
        nextMusic()
        return
    }
    val cur = _currentIdx.value
    val all = _channels.value
    // 同上：未选台（停止后 idx=-1）时按“下一个”起播第一个频道，避免黑屏下按键看似失效
    if (cur < 0) {
        val first = stepPlayableChannelIdx(-1, 1, wrap = false)
        if (first >= 0) playChannelDebounced(first)
        return
    }
    if (_shuffleMode.value) {
        val next = pickRandomChannelIdx(cur)
        if (next >= 0 && next != cur) {
            shuffleBackStack.add(cur)
            if (shuffleBackStack.size > shuffleHistoryMax) {
                shuffleBackStack.removeAt(0)
            }
        }
        if (next in _channels.value.indices) playChannelDebounced(next)
        return
    }
    val next = stepPlayableChannelIdx(cur, 1, wrap = uiMode.value.isTV)
    if (next >= 0 && next != cur) playChannelDebounced(next)
}

/**
 * 线性换台：从 [from] 出发按 [step] 找下一条可播放频道。
 * 已判定失效的本地条目（文件被删 / content:// 授权被撤销）会被跳过，
 * 全部失效时返回 -1，避免自动连播在死条目上反复重连。
 */
private fun AppViewModel.stepPlayableChannelIdx(from: Int, step: Int, wrap: Boolean): Int {
    val all = _channels.value
    if (all.isEmpty()) return -1
    var idx = from
    var guard = 0
    while (guard <= all.size) {
        idx += step
        if (idx !in all.indices) {
            if (!wrap) return from
            idx = if (step > 0) 0 else all.lastIndex
        }
        val url = all[idx].url
        if (!isLocalMediaInvalid(url) && canOpenLocalMediaSync(url)) return idx
        guard++
    }
    return -1
}

/**
 * 当前音乐列表：只包含音频 URL 的频道，视频永远不会进入候选。
 *
 * 本地条目额外要求文件仍然存在：本地音乐以绝对路径入列表，文件被删/缓存被清后
 * 这条会变成“切过去就停住”的死条目，既污染上/下一首，也会被队列持久化写进磁盘。
 */
internal fun AppViewModel.musicChannelIndices(): List<Int> {
    val all = _channels.value
    return all.indices.filter { idx ->
        val channel = all[idx]
        // content:// 的 SAF URI 往往没有扩展名，isAudioUrl 会漏判；
        // 起播时按 MIME 归到「本地音乐」分组的条目同样算音频
        (isAudioUrl(channel.url) || channel.group == LOCAL_MUSIC_GROUP) &&
            isPlayableMusicChannel(channel)
    }
}

/** 本地音频频道要求文件仍然可读；网络频道直接放过 */
private fun isPlayableMusicChannel(channel: com.iptv.scanner.editor.pro.data.IptvChannel): Boolean {
    if (channel.source.isNotEmpty()) return true
    val url = channel.url
    // 启动批量校验/播放前探测判定失效的条目，一律不进音乐队列
    if (isLocalMediaMarkedInvalid(url)) return false
    // content:// 的有效性由 openFileDescriptor 探测维护（见 LocalMediaValidity），
    // 这里不做同步 IO；未探测过的先按有效处理
    if (url.startsWith("content://")) return true
    if (!url.startsWith("/")) return true
    return try {
        java.io.File(url).exists()
    } catch (_: Throwable) {
        true
    }
}

internal fun AppViewModel.nextMusic() {
    val cur = _currentIdx.value
    val pool = musicChannelIndices()
    if (pool.isEmpty()) return
    if (cur < 0) {
        playChannelDebounced(pool.first())
        return
    }
    if (_musicPlayMode.value == MusicPlayMode.SHUFFLE) {
        var candidates = pool.filter { it != cur && it !in musicShuffleHistory }
        if (candidates.isEmpty()) candidates = pool.filter { it != cur }
        val picked = candidates.randomOrNull() ?: return
        musicShuffleHistory.add(picked)
        if (musicShuffleHistory.size > musicShuffleHistoryMax) {
            repeat(musicShuffleHistory.size - musicShuffleHistoryMax / 2) {
                musicShuffleHistory.removeAt(0)
            }
        }
        musicShuffleBackStack.add(cur)
        if (musicShuffleBackStack.size > musicShuffleHistoryMax) {
            musicShuffleBackStack.removeAt(0)
        }
        playChannelDebounced(picked)
        return
    }
    val pos = pool.indexOf(cur)
    val next = if (pos >= 0) pool[(pos + 1) % pool.size] else pool.first()
    if (next != cur) playChannelDebounced(next)
}

internal fun AppViewModel.prevMusic() {
    val cur = _currentIdx.value
    val pool = musicChannelIndices()
    if (pool.isEmpty()) return
    if (cur < 0) {
        playChannelDebounced(pool.last())
        return
    }
    if (_musicPlayMode.value == MusicPlayMode.SHUFFLE && musicShuffleBackStack.isNotEmpty()) {
        val prev = musicShuffleBackStack.removeAt(musicShuffleBackStack.lastIndex)
        if (prev in pool) {
            musicShuffleHistory.add(cur)
            if (musicShuffleHistory.size > musicShuffleHistoryMax) {
                musicShuffleHistory.removeAt(0)
            }
            playChannelDebounced(prev)
            return
        }
        // 频道列表增删后旧索引可能指向视频，丢弃并回退到顺序上一首
    }
    val pos = pool.indexOf(cur)
    val prev = if (pos >= 0) pool[(pos - 1 + pool.size) % pool.size] else pool.last()
    if (prev != cur) playChannelDebounced(prev)
}

internal fun AppViewModel.playChannelDebounced(idx: Int) {
    val channel = _channels.value.getOrNull(idx) ?: return
    // 所有自动换台的统一入口（超时换源 / 断源换源 / 按键切台）：核心废弃后直接拦掉
    if (blockPlaybackIfCoreDead("playChannelDebounced")) return
    // 不要在这里提前写 _currentIdx：playChannel 需要用它取得 oldIdx 做
    // “上一频道设置保存 / EPG 中间态清理”，提前写入会让 oldIdx == idx，
    // 两步都被跳过。_currentIdx 由 playChannel 真正起播时更新。
    _channelDisplayInfo.value = ChannelDisplayInfo(
        // 显示名带分辨率后缀：同名多路流在 OSD/控制栏/分屏标题等其他展示位
        // 也要能区分，否则只有频道列表加了后缀，其它地方仍是两个一样的名字
        name = channelDisplayName(channel, duplicateChannelNames(_channels.value)),
        logo = channel.logo, group = channel.group, idx = idx,
        isLocal = channel.source.isEmpty() || ProgressHelper.isLocalFile(channel.url)
    )
    if (uiMode.value.isTV) {
        playChannel(idx, silent = true)
        showControlsAutoHide()
        return
    }
    playChannelDebounceJob?.cancel()
    playChannelDebounceJob = viewModelScope.launch {
        delay(250)
        playChannel(idx, silent = true)
        showOsd(channel.name, channel.group)
    }
}

internal fun AppViewModel.pickRandomChannelIdx(currentIdx: Int): Int {
    // 优先从当前过滤后的可见频道中随机（与用户视角一致）
    val visibleIdxList = getFilteredChannels().map { it.second }.distinct()
    val total = visibleIdxList.size
    if (total <= 1) return currentIdx

    // 清理过长的历史（保留最近一半）
    if (shuffleHistory.size > shuffleHistoryMax) {
        repeat(shuffleHistory.size - shuffleHistoryMax / 2) { shuffleHistory.removeAt(0) }
    }

    // 候选 = 可见频道中排除当前和近期历史的
    var candidates = visibleIdxList.filter { it != currentIdx && it !in shuffleHistory }
    if (candidates.isEmpty()) {
        candidates = visibleIdxList.filter { it != currentIdx }
    }
    if (candidates.isEmpty()) return currentIdx

    val picked = candidates.random()
    shuffleHistory.add(picked)
    return picked
}

internal fun AppViewModel.stopPlay() {
    Log.i(AppViewModel.TAG, "stopPlay")
    // 计时锚点 1：点击处理进入。这一条同步落盘（不经队列），
    // 用来区分「点击没走到这里」和「走到了但在下面某段排队」
    TraceLog.eventBlocking("playback", "[stop-tap] stopPlay 进入")
    fccService.onStop()
    TraceLog.eventBlocking("playback", "[stop-tap] fccService.onStop 完成")
    // 停止超时换源定时器
    timeoutSwitchJob?.cancel()
    timeoutSwitchJob = null
    // 停止文件加载错误自动换源
    fileErrorSwitchJob?.cancel()
    fileErrorSwitchJob = null
    // 停止重连定时器
    reconnectJob?.cancel()
    reconnectJob = null
    // 重置连续超时计数器
    consecutiveTimeoutCount = 0
    // 令所有在途的超时看门狗/延迟回调失效，并停止缓冲观测
    playAttemptGeneration++
    stopBufferWatch()
    cancelTvSeekHold()
    // 停止前先把本地文件的当前位置落盘：updateCurrentPlaybackUrl("") 之后
    // autoSaveResume 拿不到 URL，停止动作会吃掉自动保存周期内的最后一段进度
    runCatching { autoSaveResume() }
    // 清除当前播放 URL，防止 mpv.stop() 触发的 onFileError 回调自动重连
    updateCurrentPlaybackUrl("")
    // 先置 IDLE 再 stop：确保 mpv.stop() 触发的任何同步事件都能看到已停止状态
    _playbackState.value = PlaybackState(mode = PlayMode.IDLE)
    // 停止时不等待抓帧：抓帧任务可能正阻塞在死锁的 mpv 上，
    // 不取消会拖慢 stop 的日志落盘（现场表现为 stop-timeout 晚 11s 才出现）。
    // 注意只取消「当前频道抓帧」，不动后台 MMR 扫描任务——它正挂在
    // PlaybackScanGate 上等播放结束，取消它就丢失剩余进度了。
    thumbCaptureJob?.cancel()
    thumbCaptureJob = null
    TraceLog.eventBlocking("playback", "[stop-tap] 投递 mpv.stop()")
    mpv.stop()
    // 本地 fd 来源随播放停止退役，宽限期后关闭，避免反复开关泄漏 fd
    com.iptv.scanner.editor.pro.player.LocalMediaStreams.releaseAll()
    _currentIdx.value = -1
    _currentEpg.value = emptyList()
    _currentEpgMeta.value = null
    showOsd("已停止")
}

internal fun AppViewModel.startCatchup(program: IptvEpgProgram, channelIdx: Int = Int.MIN_VALUE) {
    // channelIdx：节目单显示的频道与当前播放频道不一致时（统一面板 EPG 列回退/聚焦跟随），
    // 由调用方显式指定回看目标频道；默认仍取当前播放频道
    val idx = if (channelIdx != Int.MIN_VALUE) channelIdx else _currentIdx.value
    if (idx < 0) {
        showOsd("回看", "无当前频道")
        return
    }
    val channel = _channels.value.getOrNull(idx) ?: return
    // 指定频道进入回看时同步 currentIdx（EPG/OSD/切台基准与回看频道保持一致）
    if (idx != _currentIdx.value) _currentIdx.value = idx

    // 检查频道是否支持回看
    if (!CatchupHelper.isCatchupEnabled(channel)) {
        showOsd("回看", "该频道不支持回看")
        return
    }

    // 提取节目时间戳
    val (startMs, endMs) = CatchupHelper.extractProgramTimestamps(program)
    if (startMs <= 0 || endMs <= startMs) {
        showOsd("回看", "节目时间无效")
        return
    }

    // 构建 catchup URL
    val catchupUrl = CatchupHelper.buildCatchupUrl(channel, startMs, endMs)
    if (catchupUrl.isNullOrEmpty()) {
        showOsd("回看", "无法构建回看 URL")
        return
    }

    // 进入 catchup 状态
    val catchupProgram = CatchupProgram(program, startMs, endMs)
    _playbackState.value = _playbackState.value.enterCatchup(channel, catchupProgram, PlayMode.CATCHUP)

    // 关键：取消所有延迟换源/超时定时器，避免 catchup URL 加载期间被干扰
    // 1. fileErrorSwitchJob：onFileError 延迟换源（已在 onFileError 中通过 isCatchup 判断跳过，双保险）
    fileErrorSwitchJob?.cancel()
    fileErrorSwitchJob = null
    // 2. timeoutSwitchJob：直播频道的超时换源定时器仍在运行！
    //    场景：用户在直播频道上点击过去节目 → startCatchup 播放 catchup URL →
    //    catchup URL 加载需要时间 → 直播频道的 timeoutSwitchJob 到期 →
    //    检查 fileLoaded=false（catchup 还没加载完）→ 调用 nextChannel() 切到下一个直播频道。
    //    这就是"点击回看后视频断了一下又接着直播播放"的根因。
    timeoutSwitchJob?.cancel()
    timeoutSwitchJob = null

    // 回看是单播点播流：向旧 FCC 端点补发 LEAVE，避免代理继续推送直播组播
    fccService.onStop()

    // 播放 catchup URL
    mpv.playFile(catchupUrl)

    // 显示 OSD（不调用 closeAllPanels，避免干扰播放器模式下的动态内容区域）
    showOsd("回看", program.title.ifEmpty { channel.name })

    Log.i(AppViewModel.TAG, "startCatchup: ${program.title} ($startMs-$endMs) → $catchupUrl")
}

internal fun AppViewModel.startLiveTimeshift(sliderSec: Double): Boolean {
    val idx = _currentIdx.value
    if (idx < 0) return false
    val channel = _channels.value.getOrNull(idx) ?: return false

    // 检查频道是否支持回看（时移需要 catchup_source）
    if (!CatchupHelper.isCatchupEnabled(channel)) {
        showOsd("时移", "该频道不支持时移")
        return false
    }

    // 计算目标墙钟时间
    val now = System.currentTimeMillis()
    val currentProgram = ProgressHelper.findCurrentProgram(_currentEpg.value, now)
    val hasEpg = currentProgram != null
    val programStartMs = if (currentProgram != null) {
        CatchupHelper.extractProgramTimestamps(currentProgram).first
    } else 0L
    val hourStartMs = CatchupHelper.currentHourStartMs()

    val targetWallclock = CatchupHelper.computeTimeshiftTarget(
        programStartMs, hourStartMs, sliderSec, hasEpg
    )
    if (targetWallclock <= 0) {
        showOsd("时移", "目标时间无效")
        return false
    }

    // 计算 endMs（节目结束 or now+30min）
    val endMs = if (currentProgram != null) {
        val (_, pEnd) = CatchupHelper.extractProgramTimestamps(currentProgram)
        if (pEnd > now) pEnd else now + 30 * 60 * 1000L
    } else {
        hourStartMs + 3600_000L
    }

    // 构建 catchup URL
    val catchupUrl = CatchupHelper.buildCatchupUrl(channel, targetWallclock, endMs)
    if (catchupUrl.isNullOrEmpty()) {
        showOsd("时移", "无法构建时移 URL")
        return false
    }

    // 进入 timeshift 状态
    val offsetSec = ((now - targetWallclock) / 1000).coerceAtLeast(0L)
    val catchupProgram = if (currentProgram != null) {
        CatchupProgram(currentProgram, programStartMs.ifElse(hourStartMs) { programStartMs > 0 }, endMs)
    } else {
        // 无 EPG 时构造一个占位 program
        val placeholder = IptvEpgProgram(title = channel.name, start = "", stop = "")
        CatchupProgram(placeholder, hourStartMs, endMs)
    }
    _playbackState.value = _playbackState.value.enterCatchup(channel, catchupProgram, PlayMode.TIMESHIFT)
        .copy(liveTimeshiftSeconds = offsetSec)

    // 取消所有延迟换源/超时定时器（与 startCatchup 一致）
    fileErrorSwitchJob?.cancel()
    fileErrorSwitchJob = null
    timeoutSwitchJob?.cancel()
    timeoutSwitchJob = null

    // 时移同样是单播点播流：向旧 FCC 端点补发 LEAVE
    fccService.onStop()

    // 播放 timeshift URL
    mpv.playFile(catchupUrl)

    // 显示 OSD
    showOsd("时移", "落后 ${offsetSec} 秒")

    Log.i(AppViewModel.TAG, "startLiveTimeshift: offset=${offsetSec}s target=$targetWallclock → $catchupUrl")
    return true
}

internal fun AppViewModel.exitCatchup() {
    val state = _playbackState.value
    if (!state.mode.isCatchupOrTimeshift) {
        showOsd("回看", "未在回看模式")
        return
    }

    // 清除回看状态（退出后是直播，与 PC 端 exit_catchup 一致）
    _playbackState.value = state.clearCatchup(PlayMode.LIVE)

    // 恢复原始频道直播：走完整的 playChannel 流程
    val idx = _currentIdx.value
    if (idx >= 0) {
        // 先停止 mpv 当前播放（回看 URL 可能已出错/EOF，不 stop 直接 loadfile 可能无法恢复）
        // 与项目约束一致："切换频道前必须先停止 mpv，否则资源泄漏/黑屏"
        mpv.stop()
        playChannel(idx, silent = true)
        showOsd("回看", "已退出，恢复直播")
    } else {
        showOsd("回看", "已退出")
    }
}

internal fun AppViewModel.seekProgress(percent: Float) {
    val state = _playbackState.value
    val channel = currentChannel.value

    when (state.mode) {
        PlayMode.CATCHUP -> {
            // 回看模式：基于 mpv timePos 直接 seek
            val program = state.catchupProgram ?: return
            val targetSec = (percent / 100f * program.durationSec).toDouble()
            mpv.seekAbsolute(targetSec)
        }
        PlayMode.TIMESHIFT, PlayMode.LIVE -> {
            // 无频道（网络流）或本地文件（本地视频/音乐）：没有时移概念，按 duration 直接 seek
            // 本地音频已被加入频道列表，不能因为 channel 非空就走 handleLiveSeek（会提示不支持时移）
            if (channel == null || ProgressHelper.isLocalFile(currentPlaybackUrl)) {
                val duration = mpv.duration.value
                if (duration > 0) {
                    mpv.seekAbsolute((percent / 100f * duration).toDouble())
                }
                return
            }
            // 时移/直播模式：根据缓冲判断走 mpv seek 还是重建 URL
            handleLiveSeek(percent, state, channel)
        }
        PlayMode.IDLE -> { /* 无播放，忽略 */ }
    }
}

internal fun AppViewModel.handleLiveSeek(percent: Float, state: PlaybackState, channel: IptvChannel) {
    val now = System.currentTimeMillis()
    val currentProgram = ProgressHelper.findCurrentProgram(_currentEpg.value, now)
    val hasEpg = currentProgram != null

    // 计算 targetWallclock
    val (startMs, endMs) = if (currentProgram != null) {
        CatchupHelper.extractProgramTimestamps(currentProgram)
    } else {
        val hourStart = CatchupHelper.currentHourStartMs()
        hourStart to hourStart + 3600_000L
    }
    if (startMs <= 0 || endMs <= startMs) return

    val totalSec = ((endMs - startMs) / 1000).coerceAtLeast(1L)
    val sliderSec = (percent / 100f * totalSec).toLong()
    val targetWallclock = (startMs + sliderSec * 1000).coerceAtMost(now - 2_000L)
    val offsetSec = ((now - targetWallclock) / 1000).coerceAtLeast(0L)

    // 缓冲边界判断
    val mpvTimePos = mpv.timePos.value
    val cacheDuration = mpv.getPropertyDouble("demuxer-cache-duration") ?: 0.0
    val cacheTime = mpv.getPropertyDouble("demuxer-cache-time") ?: 0.0
    val (targetPos, inBuffer) = ProgressHelper.computeSeekTarget(offsetSec, mpvTimePos, cacheDuration, cacheTime)

    if (inBuffer && offsetSec <= 2) {
        // 目标在缓冲区内且接近直播：直接 mpv seek，清空 timeshift
        mpv.seekAbsolute(targetPos)
        if (state.mode.isTimeshift) {
            _playbackState.value = state.copy(mode = PlayMode.LIVE, liveTimeshiftSeconds = 0L)
        }
    } else if (inBuffer) {
        // 目标在缓冲区内但有时移偏移：mpv seek + 设置 timeshift 状态
        mpv.seekAbsolute(targetPos)
        if (!state.mode.isTimeshift) {
            _playbackState.value = state.switchToTimeshift(offsetSec)
        } else {
            _playbackState.value = state.copy(liveTimeshiftSeconds = offsetSec)
        }
        showOsd("时移", "落后 ${offsetSec} 秒")
    } else {
        // 目标超出缓冲区：需要重建 catchup URL
        if (!CatchupHelper.isCatchupEnabled(channel)) {
            showOsd("提示", "该频道不支持时移回看")
            return
        }

        // URL 重建冷却检查（与 PC 端 catchup_controller.seek_catchup 对齐）
        val nowSec = System.nanoTime() / 1_000_000_000.0
        if (urlRebuildPending) {
            val elapsed = nowSec - lastUrlRebuildTime
            if (elapsed < urlRebuildCooldown) {
                // 冷却中：保存待执行的 seek 百分比，等冷却结束后执行
                pendingSeekAfterCooldown = percent.toDouble()
                Log.i(AppViewModel.TAG, "时移seek延迟: URL重建后冷却中(${"%.1f".format(elapsed)}s/${urlRebuildCooldown}s)")
                ensureCooldownTimer()
                showOsd("时移", "冷却中，请稍候...")
                return
            } else {
                urlRebuildPending = false
            }
        }

        startLiveTimeshift(sliderSec.toDouble())

        // 记录重建时间，设置 pending 标记
        lastUrlRebuildTime = System.nanoTime() / 1_000_000_000.0
        urlRebuildPending = true
        pendingSeekAfterCooldown = null
        cooldownJob?.cancel()
        cooldownJob = null
    }
}

internal fun AppViewModel.ensureCooldownTimer() {
    if (cooldownJob?.isActive == true) return
    val nowSec = System.nanoTime() / 1_000_000_000.0
    val remaining = ((urlRebuildCooldown - (nowSec - lastUrlRebuildTime)) * 1000).toLong().coerceAtLeast(200)
    cooldownJob = viewModelScope.launch {
        delay(remaining)
        cooldownJob = null
        val pos = pendingSeekAfterCooldown
        pendingSeekAfterCooldown = null
        if (pos != null) {
            val elapsed = System.nanoTime() / 1_000_000_000.0 - lastUrlRebuildTime
            if (elapsed < urlRebuildCooldown) {
                ensureCooldownTimer()
                return@launch
            }
            Log.i(AppViewModel.TAG, "冷却期结束，执行延迟的时移seek: percent=${"%.1f".format(pos)}")
            seekProgress(pos.toFloat())
        }
    }
}

internal fun AppViewModel.continueTimeshift() {
    val state = _playbackState.value
    if (!state.mode.isTimeshift) {
        Log.d(AppViewModel.TAG, "continueTimeshift: not in timeshift mode, skipping")
        return
    }
    val program = state.catchupProgram ?: run {
        Log.w(AppViewModel.TAG, "时移续播失败: 缺少节目信息")
        return
    }
    val channel = state.originalChannel ?: currentChannel.value ?: run {
        Log.w(AppViewModel.TAG, "时移续播失败: 缺少频道信息")
        return
    }

    val programStartMs = program.startMs
    val programEndMs = program.endMs
    val now = System.currentTimeMillis()

    // 计算新的起始时间：基于上次的 catchupStartProgressSec + 实际播放时长
    val elapsedSinceStart = state.catchupStartProgressSec
    val newStartMs = if (elapsedSinceStart > 0) {
        val elapsedReal = now - state.catchupStartMs
        programStartMs + (elapsedSinceStart * 1000).toLong() + elapsedReal
    } else {
        now - 5_000L
    }

    var adjustedStartMs = newStartMs.coerceAtLeast(programStartMs)
    if (adjustedStartMs >= now) {
        adjustedStartMs = now - 5_000L
    }

    val endMs = if (programEndMs > now) programEndMs else now + 30 * 60 * 1000L

    val catchupUrl = CatchupHelper.buildCatchupUrl(channel, adjustedStartMs, endMs)
    if (catchupUrl.isNullOrEmpty()) {
        Log.w(AppViewModel.TAG, "时移续播: 无法构建 URL")
        showOsd("时移", "续播失败")
        return
    }

    Log.i(AppViewModel.TAG, "时移续播 -> new_start=$adjustedStartMs, end=$endMs, url=$catchupUrl")

    // 更新冷却状态
    lastUrlRebuildTime = System.nanoTime() / 1_000_000_000.0
    urlRebuildPending = true

    // 更新 playback state
    _playbackState.value = state.copy(
        catchupStartMs = System.currentTimeMillis(),
        catchupStartProgressSec = 0.0
    )

    mpv.playFile(catchupUrl)
}

/**
 * 当前内容是否真的可 seek（左右键快退/快进的唯一判据）。
 *
 * 判定依据：
 * 1) 回看 / 时移：播放地址是带时间窗的单播点播流（playseek/starttime/endtime），天然可 seek；
 * 2) 无频道（本地文件 / 在线点播）：mpv 的 duration 有限且 > 0；
 * 3) 直播：mpv 配置了 force-seekable=yes，`seekable` 属性恒为 true，不能作为判据；
 *    只有频道本身支持时移（有 catchup_source）且解复用器已建立缓冲
 *    （duration 有效或 demuxer-cache-time > 0）时才允许 seek。
 * 纯直播（不支持回看/时移）一律判定为不可 seek，左右键只弹提示，不拉流、不空转。
 */
internal fun AppViewModel.canSeekCurrent(): Boolean {
    val state = _playbackState.value
    if (state.mode.isCatchupOrTimeshift) return true

    val duration = mpv.duration.value
    val hasDuration = duration.isFinite() && duration > 0.0

    val idx = _currentIdx.value
    if (idx < 0) return hasDuration

    val channel = _channels.value.getOrNull(idx) ?: return false
    if (!CatchupHelper.isCatchupEnabled(channel)) return false

    val cacheTime = mpv.getPropertyDouble("demuxer-cache-time") ?: 0.0
    return hasDuration || cacheTime > 0.0
}

internal fun AppViewModel.seekLiveRelative(seconds: Double) {
    val state = _playbackState.value
    val mpvTimePos = mpv.timePos.value
    val cacheTime = mpv.getPropertyDouble("demuxer-cache-time") ?: 0.0

    // 缓冲区信息不可用（刚切换频道，缓冲未建立）
    if (mpvTimePos <= 0 || cacheTime <= 0) {
        if (seconds < 0) {
            showOsd("提示", "缓冲中，请稍候")
        }
        return
    }

    val currentOffset = (cacheTime - mpvTimePos).coerceAtLeast(0.0)

    if (seconds < 0) {
        // 快退：seek 后偏移增大
        mpv.seekRelative(seconds)
        val newOffset = (currentOffset + (-seconds)).toLong()
        if (newOffset > 2) {
            if (!state.mode.isTimeshift) {
                _playbackState.value = state.switchToTimeshift(newOffset)
            } else {
                _playbackState.value = state.copy(liveTimeshiftSeconds = newOffset)
            }
            showOsd("时移", "落后 ${newOffset} 秒")
        }
    } else {
        // 快进
        if (state.mode.isTimeshift) {
            val newOffset = (currentOffset - seconds).toLong().coerceAtLeast(0L)
            if (newOffset <= 2) {
                // 追赶到直播前沿：seek 到前沿并切回 LIVE
                mpv.seekAbsolute(cacheTime - 1)
                _playbackState.value = state.copy(mode = PlayMode.LIVE, liveTimeshiftSeconds = 0L)
                showOsd("直播", "已恢复实时播放")
            } else {
                mpv.seekRelative(seconds)
                _playbackState.value = state.copy(liveTimeshiftSeconds = newOffset)
                showOsd("时移", "落后 ${newOffset} 秒")
            }
        } else {
            // 已在直播前沿，无法快进
            showOsd("提示", "已是最新直播")
        }
    }
}

// ---------------------------------------------------------------------------
// TV 方向键按住加速 seek（与桌面端一致：单击 ±15s、按住 0.5s 后加速、松手提交一次）
// ---------------------------------------------------------------------------

/** 按当前播放模式执行一次相对 seek：回看/本地文件直接 seek，直播走时移逻辑 */
private fun AppViewModel.applyTvSeek(seconds: Double) {
    if (seconds == 0.0) return
    val mode = _playbackState.value.mode
    if (mode.isCatchup || currentChannel.value == null) {
        mpv.seekRelative(seconds)
    } else {
        seekLiveRelative(seconds)
    }
}

private fun AppViewModel.showTvSeekOsd(direction: Int, seconds: Double, holding: Boolean) {
    val total = kotlin.math.abs(seconds).toLong()
    showOsd(
        if (direction > 0) "快进" else "快退",
        "$total 秒" + if (holding) "（按住加速中，松开确认）" else ""
    )
}

/** 清空按住状态并取消加速计时（不提交任何 seek） */
internal fun AppViewModel.cancelTvSeekHold() {
    tvSeekHoldJob?.cancel()
    tvSeekHoldJob = null
    tvSeekHoldDirection = 0
    tvSeekHoldAccumulated = 0.0
}

/**
 * 方向键按下：先按单击语义立即 seek ±15s，并启动按住加速计时。
 * 按住超过 0.5s 后按 30→240 秒/秒 线性加速，期间只更新 OSD 预览，不发 seek。
 *
 * @return true 表示已接管该按键；false 表示当前内容不可 seek（已提示用户）。
 */
internal fun AppViewModel.beginTvSeekHold(direction: Int): Boolean {
    if (!canSeekCurrent()) {
        showOsd("时移", "该频道不支持时移")
        return false
    }
    cancelTvSeekHold()
    tvSeekHoldDirection = direction
    tvSeekHoldAccumulated = 0.0
    tvSeekHoldLastOsdAtMs = android.os.SystemClock.elapsedRealtime()
    applyTvSeek(direction * AppViewModel.TV_SEEK_STEP_SECONDS)
    showTvSeekOsd(direction, AppViewModel.TV_SEEK_STEP_SECONDS, holding = false)
    tvSeekHoldJob = viewModelScope.launch {
        // 0.5s 内松开＝单击：只保留已经生效的 ±15s
        delay(AppViewModel.TV_SEEK_HOLD_DELAY_MS)
        var lastTickAt = android.os.SystemClock.elapsedRealtime()
        val holdStartAt = lastTickAt
        while (isActive) {
            delay(AppViewModel.TV_SEEK_HOLD_TICK_MS)
            val now = android.os.SystemClock.elapsedRealtime()
            val dtSec = (now - lastTickAt) / 1000.0
            lastTickAt = now
            val heldSec = (now - holdStartAt) / 1000.0
            val rate = (AppViewModel.TV_SEEK_HOLD_RATE_START +
                AppViewModel.TV_SEEK_HOLD_RATE_ACCEL * heldSec)
                .coerceAtMost(AppViewModel.TV_SEEK_HOLD_RATE_MAX)
            tvSeekHoldAccumulated += rate * dtSec
            // OSD 预览按 5Hz 刷新，避免每 100ms 重组一次
            if (now - tvSeekHoldLastOsdAtMs >= 200L) {
                tvSeekHoldLastOsdAtMs = now
                showTvSeekOsd(
                    direction,
                    AppViewModel.TV_SEEK_STEP_SECONDS + tvSeekHoldAccumulated,
                    holding = true
                )
            }
        }
    }
    return true
}

/**
 * 方向键松开：把按住期间累积的额外秒数一次性提交。
 * 单击（0.5s 内松开）没有累积，不重复 seek。
 */
internal fun AppViewModel.endTvSeekHold() {
    val direction = tvSeekHoldDirection
    val extra = tvSeekHoldAccumulated
    cancelTvSeekHold()
    if (direction == 0 || extra <= 0.0) return
    applyTvSeek(direction * extra)
    showTvSeekOsd(
        direction,
        AppViewModel.TV_SEEK_STEP_SECONDS + extra,
        holding = false
    )
}

internal fun AppViewModel.trimEpgNearNow(programs: List<IptvEpgProgram>): List<IptvEpgProgram> {
    if (programs.size <= 30) return programs
    val now = System.currentTimeMillis()
    val pastMs = 2 * 3600_000L
    val futureMs = 12 * 3600_000L
    val hasTimestamps = programs.any { it.startTs > 0 || it.stopTs > 0 }
    val firstWithTs = programs.firstOrNull { it.startTs > 0 }
    val tsScale = if (firstWithTs != null && firstWithTs.startTs > 1_000_000_000_000L) 1L else 1000L
    val trimmed = if (hasTimestamps) {
        programs.filter { p ->
            val start = if (p.startTs > 0) p.startTs * tsScale else 0L
            val stop = if (p.stopTs > 0) p.stopTs * tsScale else Long.MAX_VALUE
            stop > now - pastMs && start < now + futureMs
        }
    } else {
        val centerIdx = programs.indexOfFirst { p ->
            p.start.isNotEmpty() && p.stop.isNotEmpty()
        }.coerceAtLeast(0)
        val from = (centerIdx - 5).coerceAtLeast(0)
        val to = (centerIdx + 25).coerceAtMost(programs.size)
        programs.subList(from, to)
    }
    var result = if (trimmed.isNotEmpty()) trimmed else programs
    if (result.size > 50 && hasTimestamps) {
        val currentIdx = result.indexOfFirst { p ->
            val s = if (p.startTs > 0) p.startTs * tsScale else 0L
            val e = if (p.stopTs > 0) p.stopTs * tsScale else Long.MAX_VALUE
            s <= now && e > now
        }.coerceAtLeast(0)
        val from = (currentIdx - 5).coerceAtLeast(0)
        val to = (currentIdx + 45).coerceAtMost(result.size)
        result = result.subList(from, to)
    }
    Log.d(AppViewModel.TAG, "trimEpgNearNow: ${programs.size} -> ${result.size}")
    return result
}

/**
 * 「该频道已确认没有节目单」的负缓存有效期。
 * 过期后允许重新请求：EPG 源补录、匹配表更新后不会永久停在空白。
 */
private const val EPG_EMPTY_TTL_MS = 60_000L

/** 该频道是否在负缓存有效期内（已知没有节目单，不必再打桥接） */
internal fun AppViewModel.isEpgKnownEmpty(idx: Int): Boolean {
    val at = epgEmptyAtMs[idx] ?: return false
    if (System.currentTimeMillis() - at < EPG_EMPTY_TTL_MS) return true
    epgEmptyAtMs.remove(idx)
    return false
}

/**
 * 取某频道 EPG 的唯一入口：同一频道只保留一个在途请求，重复调用复用同一份结果。
 *
 * 结果统一写入 [AppViewModel.epgCache]（成功且非空时）与 [AppViewModel.epgMetaCache]；
 * 确认无节目单时写负缓存，桥接失败不写（下次换台仍可重试）。
 * 调用方只需 join 这个任务，再自行把缓存投影到自己的 StateFlow。
 */
private fun AppViewModel.ensureChannelEpgJob(idx: Int, channel: IptvChannel): Job {
    epgFetchJobs[idx]?.let { return it }
    // LAZY：先登记再启动，避免任务体里的 finally 移除抢在登记之前完成
    val job = viewModelScope.launch(
        context = Dispatchers.IO,
        start = kotlinx.coroutines.CoroutineStart.LAZY,
    ) {
        try {
            requestAndStoreChannelEpg(idx, channel)
        } finally {
            val self = coroutineContext[Job]
            if (self != null) epgFetchJobs.remove(idx, self)
        }
    }
    val existing = epgFetchJobs.putIfAbsent(idx, job)
    if (existing != null) {
        job.cancel()
        return existing
    }
    job.start()
    return job
}

/**
 * 请求某频道节目单并落到共享缓存（在 IO 线程执行）。
 *
 * 空结果/失败仍保留一次 3 秒后的重试（EPG 可能还在后台解析），但这套重试只挂在
 * 这一份共享任务上：同一频道不会并发重试，换台后旧任务会被取消，不再叠请求。
 */
private suspend fun AppViewModel.requestAndStoreChannelEpg(idx: Int, channel: IptvChannel) {
    val first = requestEpgOnce(idx, channel)
    var programs = first
    if (first == null || first.isEmpty()) {
        delay(3000L)
        if (!epgCache.containsKey(idx)) {
            val retry = requestEpgOnce(idx, channel)
            if (retry != null) programs = retry
        } else {
            programs = epgCache[idx]
        }
    }
    // 确认无节目单（且 EPG 整体已不在下载期）才记负缓存：下载期要留给后续重试
    if (programs != null && programs.isEmpty() && !_epgDataLoading.value) {
        epgEmptyAtMs[idx] = System.currentTimeMillis()
        Log.i(AppViewModel.TAG, "epg: no programs for ${channel.name}, cached as empty")
    }
}

/**
 * 打一次桥接取节目单（命中缓存直接返回）。返回 null 表示请求失败，不是"没有节目单"。
 *
 * channelName 与 commaName 都传**频道原名**：4K/8K/HDR 这类变体后缀由 Python 侧
 * 统一处理（原名匹配不到时才用剥后缀的弱名回退一次），入口不再自行剥名，
 * 否则「CCTV16-4K」会被当成「CCTV16」直接顶掉 4K 那一路的节目单。
 * 节目单页（EpgViewModel）走的是同一套参数，两端结果不再分叉。
 */
private suspend fun AppViewModel.requestEpgOnce(
    idx: Int,
    channel: IptvChannel,
): List<IptvEpgProgram>? {
    epgCache[idx]?.let { return it }
    return repository.getEpg(
        channelName = channel.name,
        tvgId = channel.tvgId,
        tvgName = channel.tvgName,
        commaName = channel.name
    ).fold(
        onSuccess = { epgList ->
            epgMetaCache[idx] = EpgMatchMeta.from(epgList)
            val programs = epgList.programmes
            if (programs.isNotEmpty()) {
                epgCache[idx] = programs
                epgEmptyAtMs.remove(idx)
                Log.i(AppViewModel.TAG, "epg: ${programs.size} programs for ${channel.name}")
            }
            programs
        },
        onFailure = { e ->
            Log.w(AppViewModel.TAG, "epg request failed for ${channel.name}: ${e.message}")
            null
        }
    )
}

internal fun AppViewModel.fetchEpgForCurrent() {
    val idx = _currentIdx.value
    if (idx < 0) {
        _currentEpg.value = emptyList()
        _currentEpgMeta.value = null
        _epgLoading.value = false
        return
    }
    val channel = _channels.value.getOrNull(idx) ?: run {
        _currentEpgMeta.value = null
        return
    }
    // 本地条目没有节目单：直接给空态，不发起 EPG 请求（否则会挂「正在加载节目单」）
    if (!isEpgApplicable(channel)) {
        _currentEpg.value = emptyList()
        _currentEpgMeta.value = null
        _epgLoading.value = false
        return
    }

    // 优先用缓存（裁剪后给UI，缓存保留完整数据供EPG面板展开用）
    epgCache[idx]?.let { cached ->
        _currentEpg.value = trimEpgNearNow(cached)
        _currentEpgMeta.value = epgMetaCache[idx] ?: EpgMatchMeta()
        _epgLoading.value = false
        return
    }
    // 已知该频道没有节目单：直接给空态，不再每次切到它都重拉一遍桥接 + 重试
    if (isEpgKnownEmpty(idx)) {
        _currentEpg.value = emptyList()
        _currentEpgMeta.value = epgMetaCache[idx] ?: EpgMatchMeta()
        _epgLoading.value = false
        return
    }
    _epgLoading.value = true
    // 缓存未命中时先把节目区清空：新频道的节目要等桥接返回，期间若保留上一个
    // 频道的 _currentEpg，EPG 未匹配的台会长时间显示别的频道的节目。
    _currentEpg.value = emptyList()
    _currentEpgMeta.value = null
    val job = ensureChannelEpgJob(idx, channel)
    viewModelScope.launch {
        job.join()
        // 3 秒内用户可能已换台：过期结果不覆盖当前频道节目区与加载态
        if (idx != _currentIdx.value) return@launch
        val programs = epgCache[idx]
        _epgLoading.value = false
        _currentEpgMeta.value = epgMetaCache[idx] ?: EpgMatchMeta()
        _currentEpg.value = trimEpgNearNow(programs ?: emptyList())
        if (programs != null) _epgCacheVersion.value++
    }
}

internal fun AppViewModel.getCurrentProgram(): IptvEpgProgram? {
    return ProgressHelper.findCurrentProgram(_currentEpg.value, System.currentTimeMillis())
}

internal fun AppViewModel.getFullEpgForCurrent(): List<IptvEpgProgram> {
    val idx = _currentIdx.value
    if (idx < 0) return emptyList()
    return epgCache[idx] ?: _currentEpg.value
}

/**
 * 取某频道**未裁剪**的完整节目单（含今天之前的节目）。
 *
 * 播放区用的 [_currentEpg] / [_focusedEpg] 都经过 [trimEpgNearNow]：超过 30 条时
 * 只保留"结束于 2 小时内"之后的节目，昨天、前天的条目会被裁掉。回看列表要能
 * 翻到更早的日期，所以节目单列必须读这份完整数据，不能读裁剪后的投影。
 */
internal fun AppViewModel.getFullEpgForChannel(idx: Int): List<IptvEpgProgram> =
    epgCache[idx] ?: emptyList()

internal fun AppViewModel.fetchEpgForChannel(idx: Int) {
    val channel = _channels.value.getOrNull(idx) ?: run {
        _focusedEpg.value = emptyList()
        _focusedEpgLoading.value = false
        return
    }
    // 本地条目没有节目单：不请求，直接收起加载态
    if (!isEpgApplicable(channel)) {
        _focusedEpg.value = emptyList()
        _focusedEpgLoading.value = false
        return
    }
    // 优先用缓存（裁剪后给UI）
    epgCache[idx]?.let { cached ->
        _focusedEpg.value = trimEpgNearNow(cached)
        _focusedEpgLoading.value = false
        return
    }
    if (isEpgKnownEmpty(idx)) {
        _focusedEpg.value = emptyList()
        _focusedEpgLoading.value = false
        return
    }
    _focusedEpgLoading.value = true
    // 与当前频道共用同一份在途请求：同一频道不会因为「起播 + 打开面板」被打两次
    val job = ensureChannelEpgJob(idx, channel)
    viewModelScope.launch {
        job.join()
        _focusedEpg.value = trimEpgNearNow(epgCache[idx] ?: emptyList())
        _focusedEpgLoading.value = false
        // 这一频道的节目单确实落到了缓存里：自增版本号通知按频道读完整缓存的 UI
        // （电视节目单列）。没有这一步时，面板打开后数据到位也不会重组，列里一直空着。
        if (epgCache.containsKey(idx)) _epgCacheVersion.value++
    }
}

/** 单次预加载上限：只补齐当前频道附近的一段，避免上千频道全量请求与无上限缓存。 */
private const val EPG_PRELOAD_LIMIT = 120

/**
 * 换台时作废旧频道仍在途的 EPG 请求。
 *
 * 旧频道的节目单已经不需要，它的 3 秒重试更不该继续跑：快速连切时这些请求会一起
 * 压在 Python 桥（GIL + EPG 锁）与主线程反序列化上，表现为换台越来越卡。
 */
internal fun AppViewModel.cancelEpgFetch(idx: Int) {
    if (idx < 0) return
    epgFetchJobs.remove(idx)?.cancel()
}

/** EPG 数据换了一份（重载/重建/换时区）：清掉在途请求与负缓存，下次按新数据重取 */
internal fun AppViewModel.clearEpgRequestState() {
    epgEmptyAtMs.clear()
    epgFetchJobs.values.forEach { it.cancel() }
    epgFetchJobs.clear()
    epgPreloadJob?.cancel()
    epgPreloadJob = null
    // epgCache 已被整表清空：这一代频道列表的预热结果作废，需要重新预热
    epgPreloadDoneForGeneration = -1
}

/** 频道列表内容指纹：url + 名称累计哈希，用来识别「新一代列表是否真的变了」 */
internal fun channelListFingerprint(channels: List<IptvChannel>): Int {
    var acc = 17
    for (ch in channels) {
        acc = acc * 31 + ch.url.hashCode()
        acc = acc * 31 + ch.name.hashCode()
    }
    return acc * 31 + channels.size
}

/** 手动刷新（用户显式点刷新）：允许对同一份频道列表再整表预热一次 */
internal fun AppViewModel.invalidateEpgPreload() {
    epgPreloadDoneForGeneration = -1
    epgPreloadJob?.cancel()
    epgPreloadJob = null
}

internal fun AppViewModel.preloadEpgForAllChannels() {
    val channels = _channels.value
    if (channels.isEmpty()) return
    // 会话级门禁：同一份频道列表只做一次整表预热。
    // 切页签/切视图/横竖屏切换会让竖屏列表页、横屏首页、播放页重新进入组合树，
    // 三个入口的 LaunchedEffect 会再调一次这里——以前只做了「并发单飞」，
    // 跑完之后再进来就是全新一轮，用户看到的是底部进度条已经跑完、切个 TAB 回来又跑一遍。
    if (epgPreloadDoneForGeneration == channelListGeneration) {
        Log.i(
            AppViewModel.TAG,
            "preloadEpgForAllChannels: skip, generation=$channelListGeneration already preloaded"
        )
        return
    }
    // 同一代列表的并发触发仍然合并（三处入口同时进来时只跑一份）
    if (epgPreloadJob?.isActive == true) {
        Log.i(AppViewModel.TAG, "preloadEpgForAllChannels: already running, request merged")
        return
    }
    val currentIdx = _currentIdx.value
    // 只预加载当前频道附近、尚未缓存的频道：全量预加载会让首屏数分钟内持续
    // 重组、CPU/网络与内存随频道数线性增长（大 M3U 必现）。
    // 已预热过（epgCache 命中）与已知无节目单的频道不再进队列；
    // 本地文件/本地视频没有节目单概念，不参与预载（否则「只有本地条目」时也会挂进度条）
    val uncachedIdxs = channels.indices
        .filter {
            !epgCache.containsKey(it) && !isEpgKnownEmpty(it) && isEpgApplicable(channels[it])
        }
        .sortedBy { idx -> if (currentIdx >= 0) kotlin.math.abs(idx - currentIdx) else idx }
        .take(EPG_PRELOAD_LIMIT)
    // 先记「这一代已预热」：队列已定，后面再触发的入口一律跳过；
    // 本次失败或超出上限的频道由按需路径（换台/面板/EPG 更新后的增量重建）补。
    epgPreloadDoneForGeneration = channelListGeneration
    if (uncachedIdxs.isEmpty()) return
    epgPreloadJob = preloadEpgForChannels(uncachedIdxs)
}

/**
 * 预加载指定频道的 EPG（增量重建时只补仍缺节目单的频道）。
 * 单次仍受 [EPG_PRELOAD_LIMIT] 限制，避免一次拉太多。
 *
 * 每个频道走 [ensureChannelEpgJob]：与当前频道/聚焦频道的请求共用同一份在途任务，
 * 不会因为「刚起播的台正好也在预热队列里」被打两次。已知没有节目单的频道跳过。
 */
internal fun AppViewModel.preloadEpgForChannels(missingIdxs: List<Int>): Job? {
    val channels = _channels.value
    if (channels.isEmpty()) return null
    val uncachedIdxs = missingIdxs
        .filter { idx ->
            val channel = channels.getOrNull(idx)
            channel != null && isEpgApplicable(channel) &&
                !epgCache.containsKey(idx) && !isEpgKnownEmpty(idx)
        }
        .take(EPG_PRELOAD_LIMIT)
    if (uncachedIdxs.isEmpty()) return null
    Log.i(AppViewModel.TAG, "preloadEpgForChannels: ${uncachedIdxs.size} channels need EPG preload")
    return viewModelScope.launch {
        // 底部进度条：「正在加载节目单数据 3/7」——多频道逐批拉取时用户能知道还要等多久
        val progressOwner = Any()
        var loaded = 0
        val total = uncachedIdxs.size
        publishTaskProgress(progressOwner, TaskScope.EPG, "正在加载节目单数据", 0, total)
        try {
            // 分批并发，每批 5 个；批次内全部完成后再自增一次版本号，
            // 避免每条成功都触发列表重组。
            uncachedIdxs.chunked(5).forEach { batch ->
                val loadedAny = kotlinx.coroutines.coroutineScope {
                    batch.map { idx ->
                        async {
                            val channel = channels.getOrNull(idx) ?: return@async false
                            val hadCache = epgCache.containsKey(idx)
                            ensureChannelEpgJob(idx, channel).join()
                            !hadCache && epgCache.containsKey(idx)
                        }
                    }.awaitAll()
                }
                if (loadedAny.any { it }) _epgCacheVersion.value++
                loaded += batch.size
                publishTaskProgress(progressOwner, TaskScope.EPG, "正在加载节目单数据", loaded, total)
                kotlinx.coroutines.delay(200)
            }
        } finally {
            finishTaskProgress(progressOwner)
        }
    }
}

internal fun AppViewModel.showCurrentOsd() {
    // 如果 OSD 已开启且为持久模式，则关闭
    if (_osdPinned.value) {
        hideOsd()
        return
    }
    val channel = currentChannel.value
    if (channel != null) {
        val prog = getCurrentProgram()
        val subtitle = if (prog != null && prog.title.isNotEmpty()) prog.title else channel.group
        // 菜单触发的 OSD 设为持久模式（不自动隐藏，直至再次选中 OSD 关闭）
        _osdPinned.value = true
        _osd.value = OsdInfo(channel.name, subtitle)
        osdHideJob?.cancel()
    }
}

internal fun AppViewModel.computeProgress(): ProgressHelper.ProgressInfo {
    return ProgressHelper.computeProgress(
        state = _playbackState.value,
        channel = currentChannel.value,
        currentProgram = getCurrentProgram(),
        mpvTimePos = mpv.timePos.value,
        mpvDuration = mpv.duration.value,
    )
}

internal fun AppViewModel.toggleFavorite(): Boolean {
    val idx = _currentIdx.value
    if (idx < 0) return false
    return toggleFavoriteChannel(idx)
}

/**
 * 切换频道收藏。
 *
 * Python 侧 FavoritesService 是唯一真源：先写 Python，成功后再更新 Kotlin
 * 侧展示缓存（URL 缓存 + idx 缓存），失败时保持原状并提示，避免两端分叉。
 */
internal fun AppViewModel.toggleFavoriteChannel(idx: Int): Boolean {
    val channel = _channels.value.getOrNull(idx) ?: return false
    // 首次升级：先把本地存量收藏迁入 Python 真源，再执行本次切换，
    // 否则本次切换会让 Python 出现非空收藏，导致后续收敛把本地存量当成过期数据丢掉。
    // 注意：迁移里的 readFavoriteUrlsSync/replaceFavoriteUrlsSync 是阻塞的 Chaquopy
    // 调用，必须在 IO 线程执行。之前放在 launch 之前会在主线程同步跑，首次启动
    // Python 正忙于加载频道/EPG 时点收藏会把 UI 卡到 ANR。
    val target = !userPrefs.isFavoriteUrl(channel.url)
    // Chaquopy 调用是同步阻塞的：放到 IO 线程执行，避免点收藏时卡住主线程
    // （Python 正在扫描/解析时可到数百毫秒甚至数秒）。
    viewModelScope.launch {
        val ok = withContext(Dispatchers.IO) {
            ensureFavoritesMigrated() && repository.setFavoriteSync(
                channel.url, target, channel.name, channel.logo, channel.group, channel.tvgId
            )
        }
        if (!ok) {
            showOsd("收藏失败", "本地保存失败，请重试")
            return@launch
        }
        favoritesWriteGeneration++
        userPrefs.setFavoriteUrl(channel.url, target)
        userPrefs.setFavorite(idx, target)
        _favorites.value = _favorites.value.toMutableSet().apply {
            if (target) add(idx) else remove(idx)
        }
        showOsd(if (target) "已收藏" else "已取消收藏")
    }
    // 返回值仅用于调用方即时反馈，实际结果以协程内 Python 写入为准。
    return target
}

/**
 * 确保 Kotlin 侧收藏已经并入 Python 真源（只做一次）。
 * Python 已有收藏时以 Python 为准；Python 为空而本地有 URL 收藏时整体导入。
 */
private fun AppViewModel.ensureFavoritesMigrated(): Boolean {
    if (userPrefs.isFavoritesMigrated()) return true
    val pythonUrls = repository.readFavoriteUrlsSync() ?: return false
    val localUrls = userPrefs.getFavoriteUrls().toMutableSet()
    // 极早期点击收藏时 reanchor 可能还没跑：先把旧的 idx 收藏按 URL 转换
    val legacyIdxs = userPrefs.getFavorites()
    if (localUrls.isEmpty() && legacyIdxs.isNotEmpty()) {
        legacyIdxs.forEach { i -> _channels.value.getOrNull(i)?.let { localUrls.add(it.url) } }
        userPrefs.setFavoriteUrls(localUrls)
    }
    if (pythonUrls.isEmpty() && localUrls.isNotEmpty()) {
        if (!repository.replaceFavoriteUrlsSync(localUrls)) return false
    } else if (pythonUrls != localUrls) {
        userPrefs.setFavorites(emptySet())
        userPrefs.setFavoriteUrls(pythonUrls)
    }
    userPrefs.markFavoritesMigrated()
    return true
}

internal fun AppViewModel.addToQueue(idx: Int) {
    userPrefs.addToQueue(idx)
    // 双写 URL 版本（与收藏/历史同一重锚定机制）
    _channels.value.getOrNull(idx)?.let { userPrefs.addToQueueUrl(it.url) }
    _queue.value = userPrefs.getQueue()
    showOsd("已加入队列")
}

internal fun AppViewModel.removeFromQueue(idx: Int) {
    userPrefs.removeFromQueue(idx)
    _channels.value.getOrNull(idx)?.let { userPrefs.removeFromQueueUrl(it.url) }
    _queue.value = userPrefs.getQueue()
}

internal fun AppViewModel.clearHistory() {
    userPrefs.clearHistory()
    userPrefs.setHistoryUrls(emptyList())
    _history.value = emptyList()
    showOsd("历史已清空")
}

internal fun AppViewModel.clearQueue() {
    userPrefs.clearQueue()
    userPrefs.setQueueUrls(emptyList())
    _queue.value = emptyList()
    showOsd("队列已清空")
}

/**
 * 电视端「只留进度」模式（第 18C 条）：左右键 seek 唤醒 OSD 时，
 * 只显示一条进度条与播放状态，不铺整条控制层，避免遮挡画面。
 */
internal fun AppViewModel.showTvProgressOnly() {
    _tvProgressOnly.value = true
    showControlsAutoHide()
}

/** 退出「只留进度」模式：按其他任意键恢复常规底栏路由 */
internal fun AppViewModel.exitTvProgressOnly() {
    _tvProgressOnly.value = false
}

internal fun AppViewModel.showOsd(title: String, subtitle: String = "", extra: String = "") {
    _osd.value = OsdInfo(title, subtitle, extra)
    // 普通触发的 OSD 清除持久模式
    _osdPinned.value = false
    osdHideJob?.cancel()
    osdHideJob = viewModelScope.launch {
        delay(5_000L)
        _osd.value = null
    }
}

internal fun AppViewModel.hideOsd() {
    osdHideJob?.cancel()
    _osdPinned.value = false
    _osd.value = null
}

internal fun AppViewModel.toggleChannelsPanel() {
    _channelsPanelOpen.value = !_channelsPanelOpen.value
    // 关闭面板时自动显示控制层（避免面板关闭后控制层不显示）
    if (!_channelsPanelOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.toggleEpgPanel() {
    _epgPanelOpen.value = !_epgPanelOpen.value
    if (!_epgPanelOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.toggleMenuPanel() {
    _menuPanelOpen.value = !_menuPanelOpen.value
    if (!_menuPanelOpen.value) {
        // 菜单关闭时同步收起菜单内的底栏样式选择弹窗，避免下次打开菜单时残留
        _stylePickerOpen.value = false
        _stylePreview.value = null
        showControlsAutoHide()
    }
}

internal fun AppViewModel.toggleTvUnifiedPanel() {
    _tvUnifiedPanelOpen.value = !_tvUnifiedPanelOpen.value
    if (_tvUnifiedPanelOpen.value) {
        _channelsPanelOpen.value = false
        _epgPanelOpen.value = false
        _menuPanelOpen.value = false
    } else {
        showControlsAutoHide()
    }
}

internal fun AppViewModel.closeTvUnifiedPanel() {
    _tvUnifiedPanelOpen.value = false
}

internal fun AppViewModel.toggleControls() {
    if (_controlsVisible.value) hideControls() else showControls()
}

internal fun AppViewModel.resetAllPanelStates() {
    val wasPlayerSettingsOpen = _playerSettingsOpen.value
    androidx.compose.runtime.snapshots.Snapshot.withMutableSnapshot {
        _channelsPanelOpen.value = false
        _epgPanelOpen.value = false
        _menuPanelOpen.value = false
        _stylePickerOpen.value = false
        _stylePreview.value = null
        _tvUnifiedPanelOpen.value = false
        _fileBrowserOpen.value = false
        _sourceManagerOpen.value = false
        _sourceManagerFocusUrl.value = false
        _playerSettingsOpen.value = false
        _videoSettingsOpen.value = false
        _audioSettingsOpen.value = false
        _subtitleSettingsOpen.value = false
        _subtitleSearchOpen.value = false
        _playbackPanelOpen.value = false
        _screenshotPanelOpen.value = false
        _viewSettingsOpen.value = false
        _aboutPanelOpen.value = false
        _bottomBarStylePickerOpen.value = false
        _updateDialogOpen.value = false
        // 走 dismissExitConfirm 而不是直接置 false：换台/换页会一次性收掉所有层，
        // 退出确认的「再按一次即退出」计时也必须跟着作废
        dismissExitConfirm()
        _dlnaPanelOpen.value = false
        _openUrlDialogOpen.value = false
        _mappingPanelOpen.value = false
        _avSyncPanelOpen.value = false
        _networkPanelOpen.value = false
        _lanSyncPanelOpen.value = false
        _githubProxyPanelOpen.value = false
        _toolsPanelOpen.value = false
        _playerToolsOpen.value = false
        _scanPanelOpen.value = false
        _reminderPanelOpen.value = false
        _resumePanelOpen.value = false
        _bookmarkPanelOpen.value = false
        _epgTimelineOpen.value = false
        _searchPanelOpen.value = false
        _streamQualityPanelOpen.value = false
        _recentPanelOpen.value = false
        _clipExportPanelOpen.value = false
        _audioVisualizerOpen.value = false
        _lyricsOpen.value = false
        // anyPanelOpen 含 channelInfo，若遗漏这里会永久卡住 anyPanelOpen=true，
        // 表现为 BACK 每按一次都被“关闭面板”吞掉、方向键/OK 全部无响应
        _channelInfoOpen.value = false
        // 详情弹窗的指定频道与长按菜单也随面板一起复位，避免下次打开串台
        _channelInfoIdx.value = -1
        _channelMenuIdx.value = -1
    }
    if (wasPlayerSettingsOpen) {
        Log.w(AppViewModel.TAG, "resetAllPanelStates: closed playerSettings panel!")
    }
}

internal fun AppViewModel.closeAllPanelsExceptSidebar() {
    resetAllPanelStates()
    stopScanPolling()
    stopAvSyncSampling()
    stopSubSync()
    if (!_landscapeSidebarVisible.value) {
        showControlsAutoHide()
    }
}

internal fun AppViewModel.closeAllPanels() {
    resetAllPanelStates()
    _landscapeSidebarVisible.value = false
    stopScanPolling()
    stopAvSyncSampling()
    stopSubSync()
    showControlsAutoHide()
}

internal fun AppViewModel.closeAnyPanel(): Boolean {
    val hadOpen = anyPanelOpen
    // 仅在有面板打开时执行关闭：
    // closeAllPanels 的副作用（showControlsAutoHide 拉起控制条）会让 BACK 键
    // 随即被 controlsVisible 判断消费（拉起→收起），导致退出确认弹窗永远弹不出
    if (hadOpen) {
        closeAllPanels()
    }
    return hadOpen
}



internal fun AppViewModel.generateMissingThumbnails(channelsToGen: List<IptvChannel>, limit: Int = Int.MAX_VALUE) {
    // 单飞：进列表页会自动补图，手动「开始获取预览图」也可能按下；
    // 已有任务在跑就合并请求，不 cancel 重来（重来会让进度一直停在起点）
    if (thumbnailJob?.isActive == true) {
        Log.i(AppViewModel.TAG, "generateMissingThumbnails: 已有任务在跑，本次触发合并")
        return
    }
    val existingPaths = _thumbnailPaths.value
    // 路径表来自 index.tsv（启动只读一份索引），这里不再逐个 File.exists() 做磁盘 stat：
    // 几千个频道逐条 stat 会直接在打开列表时卡住主线程 I/O。
    // 本地 content:// 源没有路径可交探针，已失效的本地条目也读不了：都不排进探针批
    val missing = channelsToGen.filter { ch ->
        ch.url.isNotEmpty() && existingPaths[ch.url] == null &&
            isProbeCandidate(ch.url) && !isLocalMediaInvalid(ch.url)
    }
    startThumbnailGeneration(channelsToGen, missing, limit)
}

/**
 * 进列表页时自动补齐预览图（不需要用户先点「开始获取预览图」）。
 *
 * 只补「索引里没有可用图、且不在失败退避期」的频道，单次最多 [AUTO_THUMBNAIL_BACKFILL_LIMIT] 条：
 * 一次探完整表要十几分钟（死链每条 12~18s、全局并发 4），分批补能很快看到第一批图，
 * 也不会让底部进度条长时间挂着。多次进页面（或同一页多次触发）会继续往后补。
 */
internal fun AppViewModel.autoBackfillThumbnails(channels: List<IptvChannel>) {
    // 用户在设置里关掉了「显示预览图」，或点过「停止获取/清除预览图」，就不再自动补
    if (!_channelShowThumbnail.value || !_thumbnailEnabled.value) return
    if (thumbnailJob?.isActive == true) return
    generateMissingThumbnails(channels, AUTO_THUMBNAIL_BACKFILL_LIMIT)
}

/** 自动补图的单批上限：约 1~3 分钟能跑完，超出的留给下一次进页面 */
private const val AUTO_THUMBNAIL_BACKFILL_LIMIT = 40

private fun AppViewModel.startThumbnailGeneration(
    channelsToGen: List<IptvChannel>,
    missing: List<IptvChannel>,
    limit: Int = Int.MAX_VALUE,
) {
    if (missing.isEmpty()) {
        Log.i(AppViewModel.TAG, "generateMissingThumbnails: no missing thumbnails")
        // 即使没有缺失缩略图，也获取媒体信息
        if (_mediaInfoMap.value.isEmpty()) {
            fetchMediaInfoForChannels(channelsToGen)
        }
        return
    }

    Log.i(AppViewModel.TAG, "generateMissingThumbnails: ${missing.size} channels need thumbnails")

    // 如果当前正在播放的频道也缺缩略图，触发截图
    val currentChannel = _channels.value.getOrNull(_currentIdx.value)
    if (currentChannel != null && missing.any { it.url == currentChannel.url }) {
        Log.i(AppViewModel.TAG, "generateMissingThumbnails: capturing current channel thumbnail")
        captureChannelThumbnail()
    }

    // 后台预览图生成：改用离屏探针（一条连接同时拿首帧 + 元数据），WebP 落盘 + index 索引
    thumbnailJob = viewModelScope.launch {
        val app = getApplication<Application>()
        val dir = ThumbnailStore.dir(app)
        // 只读 index.tsv：不 listFiles、不逐个 stat
        val index = withContext(Dispatchers.IO) {
            dir.mkdirs()
            ThumbnailStore.load(dir)
        }
        // 索引自愈：标记成功、但文件其实不存在的条目必须清掉。
        // 旧版本在「有媒体轨但没解出帧」时写的是 outcome=ok、rev=0（文件从未生成），
        // 结果 shouldProbe 认为这条已完成、列表还拿到一个打不开的路径：
        // 既不出图，也永远不会重新探测——这正是「大量频道一直空白」的根源之一。
        val lostFiles = index.entries
            .filter { it.value.isOk && !ThumbnailStore.fileFor(dir, it.value.md5, it.value.rev).exists() }
            .map { it.key }
            .toSet()
        if (lostFiles.isNotEmpty()) {
            lostFiles.forEach { index.remove(it) }
            _thumbnailPaths.value = _thumbnailPaths.value - lostFiles
            TraceLog.warn("thumb", "索引自愈：${lostFiles.size} 条成功记录的文件已丢失，重新排队")
        }
        // index 里已经可用的图先回填，避免重复探测（上次启动留下的）
        val cached = index.entries
            .filter { it.value.isOk }
            .associate { (url, entry) ->
                url to ThumbnailStore.fileFor(dir, entry.md5, entry.rev).absolutePath
            }
        if (cached.isNotEmpty()) {
            _thumbnailPaths.value = _thumbnailPaths.value + cached
        }
        // 本次要补的清单 = 调用方算出的缺失 + 刚被清掉索引的那些
        val pending = if (lostFiles.isEmpty()) {
            missing
        } else {
            (missing + channelsToGen.filter { it.url in lostFiles }).distinctBy { it.url }
        }
        val now = System.currentTimeMillis()
        // 退避期内的失败条目本次不再探测（死链不反复重扫），也不计入本轮进度：
        // 进度按「这一批真正要探的条数」算，否则退避中的死链会把总数永久抬高、进度条永远走不满
        val todo = pending
            .filter { ch ->
                // 正在播放/起播的频道不另开连接：mpv 正在建 FCC 会话，再开一条会抢单播配额；
                // 这一路的预览图由 captureChannelThumbnail（播放器抓帧）负责。
                // 主机正在熔断期的也先跳过：否则这一批 40 条会全被跳过、白占一次配额。
                ch.url != currentPlaybackUrl &&
                    // 同一主机上的其它频道也让路：抢的是同一份 FCC 单播配额，
                    // 只精确跳过当前那一条压不住（这条来源上的探针会把正在播的画面拖卡）
                    !com.iptv.scanner.editor.pro.player.probe.ProbeRuntime.sharesHostWithPlaying(ch.url) &&
                    ThumbnailStore.shouldProbe(index[ch.url], now) &&
                    !ProbeHostBreaker.isTripped(ch.url)
            }
            .take(limit)
        if (todo.isEmpty()) {
            // 自愈/清空索引的变化也要落盘，但不必挂底部条
            withContext(kotlinx.coroutines.NonCancellable + Dispatchers.IO) { ThumbnailStore.save(dir, index) }
            _thumbnailEpoch.value = _thumbnailEpoch.value + 1
            _thumbnailGenProgress.value = null
            Log.i(
                AppViewModel.TAG,
                "generateMissingThumbnails: 本轮没有可探的频道（${pending.size} 条待补，全在退避期或正在播放）"
            )
            return@launch
        }
        var done = 0
        val total = todo.size
        _thumbnailGenProgress.value = Pair(done, total)
        // 底部进度条：预览图批量生成可能跑几十秒，OSD 在竖屏不渲染，只能用底部条反馈
        val progressOwner = Any().also { thumbnailTaskOwner = it }
        var taskFailed = false
        publishTaskProgress(progressOwner, TaskScope.CHANNEL_LIST, "正在获取预览图", done, total)
        // 暂停日志里的 remaining 由这里提供，便于与恢复时的 remaining 逐次对齐
        val scanOwner = Any()
        PlaybackScanGate.setRemainingProvider(scanOwner) { (total - done).coerceAtLeast(0) }
        try {
            forEachProbed(
                items = todo,
                urlOf = { it.url },
                // 预览图是「要出结果」的任务：播放期间按降级并发继续跑，不整体挂起
                respectPlaybackGate = false,
                probe = { ch ->
                    probeQuietly(
                        url = ch.url,
                        wantFrame = true,
                        maxEdge = ThumbnailStore.MAX_EDGE,
                        source = "thumb",
                    )
                },
                handle = { ch, result -> applyProbeResult(app, dir, index, ch, result) },
                onProgress = { progress, _ ->
                    done = progress
                    _thumbnailGenProgress.value = Pair(done, total)
                    publishTaskProgress(progressOwner, TaskScope.CHANNEL_LIST, "正在获取预览图", done, total)
                    // 每 10 条落一次索引：进程被杀也不会丢掉已生成的图（写盘在 IO 线程）
                    if (progress % 10 == 0) {
                        withContext(Dispatchers.IO) { ThumbnailStore.save(dir, index) }
                    }
                },
            )
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w(AppViewModel.TAG, "generateMissingThumbnails: 批次异常 ${e.message}")
            taskFailed = true
        } finally {
            withContext(kotlinx.coroutines.NonCancellable + Dispatchers.IO) {
                ThumbnailStore.save(dir, index)
            }
            PlaybackScanGate.clearRemainingProvider(scanOwner)
            _thumbnailEpoch.value = _thumbnailEpoch.value + 1
            _thumbnailGenProgress.value = null
            // 失败时保留带「重试」的底部条；成功（或只被取消）直接收起
            if (taskFailed) {
                publishTaskProgress(
                    progressOwner,
                    TaskScope.CHANNEL_LIST,
                    "预览图获取失败",
                    done,
                    total,
                    failed = true,
                    retry = TaskRetry.THUMBNAIL,
                )
            } else {
                finishTaskProgress(progressOwner)
            }
            if (thumbnailTaskOwner === progressOwner) thumbnailTaskOwner = null
            Log.i(AppViewModel.TAG, "generateMissingThumbnails: batch done, $done/$total")
        }
    }
}

/**
 * 把一次探针的结果落到三处状态：延迟、媒体徽章、预览图文件。
 *
 * WebP 编码与位图处理全部在 IO 线程：480 长边的 WebP 编码在主线程要几十毫秒，
 * 一屏十几张就会掉帧。
 */
private suspend fun AppViewModel.applyProbeResult(
    app: Application,
    dir: java.io.File,
    index: MutableMap<String, ThumbnailStore.Entry>,
    ch: IptvChannel,
    result: StreamProbeResult,
) {
    val url = ch.url
    // 本地条目不记「响应耗时」：本机文件打开耗时不是网络延迟，印成延迟会误导
    if (result.connectMs > 0 && !isLocalMediaUrl(url)) {
        _liveLatencyMap.value = _liveLatencyMap.value.toMutableMap().apply {
            put(url, result.connectMs.toInt())
        }
    }
    // 本地条目不印网络结论：探针读的是本机文件，失败只说明文件读不了（见 probeHealthOf）
    probeHealthOf(url, result.outcome)?.let { health ->
        if (_probeHealth.value[url] != health) {
            _probeHealth.value = _probeHealth.value.toMutableMap().apply { put(url, health) }
        }
    }
    val badges = result.mediaInfoBadges()
    if (badges.isNotEmpty() && _mediaInfoMap.value[url] != badges) {
        _mediaInfoMap.value = _mediaInfoMap.value.toMutableMap().apply { put(url, badges) }
    }
    val previous = index[url]
    val frame = result.frame
    if (result.ok && frame != null) {
        val md5 = ThumbnailStore.md5(url)
        val rev = System.currentTimeMillis()
        val file = ThumbnailStore.fileFor(dir, md5, rev)
        val written = withContext(Dispatchers.IO) { ThumbnailStore.writeWebp(file, frame) }
        frame.recycle()
        if (written) {
            index[url] = ThumbnailStore.Entry(
                md5 = md5,
                rev = rev,
                width = result.width,
                height = result.height,
                outcome = ThumbnailStore.OUTCOME_OK,
            )
            // 同一 URL 的新图换了文件名：旧文件删掉，不留孤儿
            if (previous != null && (previous.md5 != md5 || previous.rev != rev)) {
                withContext(Dispatchers.IO) {
                    ThumbnailStore.fileFor(dir, previous.md5, previous.rev).delete()
                }
            }
            _thumbnailPaths.value = _thumbnailPaths.value.toMutableMap().apply {
                put(url, file.absolutePath)
            }
            TraceLog.event(
                "thumb",
                "预览图生成 ${result.width}x${result.height} $badges " +
                    "connect=${result.connectMs}ms frame=${result.firstFrameMs}ms",
                url
            )
        } else {
            markThumbFailure(index, url, previous, "io_error")
        }
    } else {
        when {
            // 被取消（播放会话抢占 / 批次收尾）：这条根本没跑完，不能算失败。
            // 记成失败会白吃一次退避，下次要等 30s 才重试。
            result.outcome == ProbeOutcome.CANCELLED -> Unit
            // 有媒体轨但没解出帧：不能写成「成功」。之前这里落库的是 outcome=ok + rev=0，
            // 而对应文件从未生成，于是 shouldProbe 判定「已完成」、列表拿到打不开的路径，
            // 频道图永远是空白且再也不重试。这里单独记成 no_frame，进正常退避重试。
            result.ok -> markThumbFailure(index, url, previous, "no_frame")
            // 区分连不上 / 连上但无媒体 / 超时：三种都会退避，但状态文案不同
            else -> markThumbFailure(index, url, previous, result.outcome.name.lowercase())
        }
    }
}

private fun markThumbFailure(
    index: MutableMap<String, ThumbnailStore.Entry>,
    url: String,
    previous: ThumbnailStore.Entry?,
    outcome: String,
) {
    // 已有可用图的条目不做降级：探测只在缺图时发起，这里兜住并发/自愈的异常路径
    if (previous?.isOk == true) return
    val attempts = (previous?.attempts ?: 0) + 1
    index[url] = ThumbnailStore.Entry(
        md5 = previous?.md5 ?: ThumbnailStore.md5(url),
        rev = previous?.rev ?: 0L,
        width = previous?.width ?: 0,
        height = previous?.height ?: 0,
        outcome = outcome,
        attempts = attempts,
        nextAt = System.currentTimeMillis() + ThumbnailStore.backoffMs(attempts),
    )
    // 失败原因按类型合并成一条：现场能看出「大部分失败是哪一类」，又不会刷爆 app.log
    if (attempts == 1) {
        TraceLog.warnThrottled("thumb", "thumb-fail:$outcome", "预览图探测失败 reason=$outcome（同类型 60s 内合并）")
    }
}


/** 频道卡片缩略图的最长边（像素）：抓帧时就按这个尺寸取，避免 4K 原图编码。 */
private const val THUMBNAIL_MAX_DIMENSION = 480

/** switchGeneration 需连续稳定的时长：覆盖 4K→4K 换台的 SurfaceView 重建 + VO 重初始化窗口。 */
private const val THUMBNAIL_GEN_STABLE_MS = 1200L

/** VO 就绪后再等一小段，避开重建后刚接管、还没稳定出图的瞬间。 */
private const val THUMBNAIL_SETTLE_MS = 500L

/** 等待 VO 稳定的总上限，超时放弃本次抓帧（不循环重试）。 */
private const val THUMBNAIL_WAIT_TIMEOUT_MS = 12_000L

private const val THUMBNAIL_POLL_MS = 120L

/** 抓帧失败后唯一一次重试的间隔。 */
private const val THUMBNAIL_RETRY_DELAY_MS = 800L

/**
 * 等本次换台的 VO 稳定后再允许抓帧。
 *
 * 换台先走 loadfile，4K→4K 还会触发 SurfaceView 重建并让 [MpvController.switchGeneration]
 * 自增（旧 VO 先出一帧、随后被拆掉重来）。固定 delay(3000) 正好落在这段黑窗里，
 * grabThumbnail 会拿到空帧或全黑图。这里改为：
 *  1. 等这一路 FILE_LOADED（[MpvController.fileLoadSeq] 前进）；
 *  2. 等 switchGeneration 连续 [THUMBNAIL_GEN_STABLE_MS] 不再变化，期间再变化就重新计时；
 *  3. 确认 vo-configured 为真且已出过帧。
 */
private suspend fun MpvController.awaitThumbnailCaptureWindow(): Boolean {
    val deadline = SystemClock.elapsedRealtime() + THUMBNAIL_WAIT_TIMEOUT_MS
    val startSeq = fileLoadSeq.value
    while (fileLoadSeq.value == startSeq && SystemClock.elapsedRealtime() < deadline) {
        delay(THUMBNAIL_POLL_MS)
    }
    var lastGen = switchGeneration
    var stableSince = SystemClock.elapsedRealtime()
    while (SystemClock.elapsedRealtime() < deadline) {
        delay(THUMBNAIL_POLL_MS)
        val gen = switchGeneration
        if (gen != lastGen) {
            lastGen = gen
            stableSince = SystemClock.elapsedRealtime()
            continue
        }
        if (SystemClock.elapsedRealtime() - stableSince < THUMBNAIL_GEN_STABLE_MS) continue
        if (withContext(Dispatchers.IO) { isVoReadyForCapture() }) return true
    }
    return false
}

internal fun AppViewModel.captureChannelThumbnail() {
    val idx = _currentIdx.value
    if (idx < 0) {
        Log.i(AppViewModel.TAG, "captureChannelThumbnail: 跳过，当前没有频道 (idx=$idx)")
        TraceLog.event("thumb", "跳过抓帧：当前没有频道 idx=$idx")
        return
    }
    val channel = _channels.value.getOrNull(idx)
    if (channel == null) {
        Log.i(AppViewModel.TAG, "captureChannelThumbnail: 跳过，频道列表里没有 idx=$idx")
        TraceLog.event("thumb", "跳过抓帧：频道列表里没有 idx=$idx")
        return
    }
    val url = channel.url
    if (url.isEmpty()) {
        Log.i(AppViewModel.TAG, "captureChannelThumbnail: 跳过，频道地址为空 (${channel.name})")
        TraceLog.event("thumb", "跳过抓帧：频道地址为空 name=${channel.name}")
        return
    }
    val switchGen = playAttemptGeneration
    Log.i(AppViewModel.TAG, "captureChannelThumbnail: 进入 name=${channel.name} url=$url gen=$switchGen")
    TraceLog.event("thumb", "进入抓帧 name=${channel.name} idx=$idx switchGen=$switchGen", url)

    // 只取消上一次抓帧，不动后台 MMR 扫描任务（它可能在「播放期间挂起」等恢复）
    thumbCaptureJob?.cancel()
    thumbCaptureJob = viewModelScope.launch {
        // 已有可用缩略图就不再抓：每次换台都截一张会让抓帧/编码反复抢占起播期的 CPU
        val existingPath = _thumbnailPaths.value[url]
        if (existingPath != null && withContext(Dispatchers.IO) { File(existingPath).exists() }) {
            Log.i(
                AppViewModel.TAG,
                "captureChannelThumbnail: 跳过，已有有效缩略图 $existingPath url=$url"
            )
            TraceLog.event("thumb", "跳过抓帧：已有有效缩略图 $existingPath", url)
            return@launch
        }
        if (existingPath != null) {
            Log.w(
                AppViewModel.TAG,
                "captureChannelThumbnail: 缓存路径存在但文件已丢失，重新抓取 $existingPath url=$url"
            )
            TraceLog.warn("thumb", "缓存路径存在但文件已丢失，重新抓取 $existingPath", url)
        }
        val controller = mpv as? MpvController
        if (controller == null) {
            Log.w(
                AppViewModel.TAG,
                "captureChannelThumbnail: 跳过，当前内核不是 mpv (${mpv.javaClass.simpleName}) url=$url"
            )
            TraceLog.warn("thumb", "跳过抓帧：当前内核不是 mpv (${mpv.javaClass.simpleName})", url)
            return@launch
        }
        if (!controller.awaitThumbnailCaptureWindow()) {
            Log.w(
                AppViewModel.TAG,
                "captureChannelThumbnail: VO 未在 ${THUMBNAIL_WAIT_TIMEOUT_MS}ms 内稳定，跳过 $url"
            )
            TraceLog.warn("thumb", "VO 未在 ${THUMBNAIL_WAIT_TIMEOUT_MS}ms 内稳定，跳过抓帧", url)
            return@launch
        }
        delay(THUMBNAIL_SETTLE_MS)
        try {
            val app = getApplication<Application>()
            val cacheFile = File(app.cacheDir, "thumb_${System.currentTimeMillis()}.png")
            val debugLabel = "idx=$idx switchGen=$switchGen"
            // saveThumbnail 是同步的（抓帧 + 校验 + 缩放 + 编码 + 落盘），返回时文件已写好
            val grabStart = SystemClock.elapsedRealtime()
            var grab = withContext(Dispatchers.IO) {
                controller.saveThumbnail(
                    cacheFile.absolutePath,
                    THUMBNAIL_MAX_DIMENSION,
                    debugLabel,
                    switchGen,
                ) { playAttemptGeneration }
            }
            TraceLog.event(
                "thumb",
                "抓帧返回 result=$grab 耗时=${SystemClock.elapsedRealtime() - grabStart}ms " +
                    "idx=$idx switchGen=$switchGen currentGen=$playAttemptGeneration " +
                    "overlap=${playAttemptGeneration != switchGen}",
                url
            )
            if (grab != ThumbnailResult.OK) {
                // 空帧/全黑/尺寸异常都不写文件；只重试一次，不循环
                Log.w(AppViewModel.TAG, "captureChannelThumbnail: 抓帧失败($grab)，重试一次 $url")
                TraceLog.warn("thumb", "抓帧失败($grab)，重试一次 $debugLabel", url)
                delay(THUMBNAIL_RETRY_DELAY_MS)
                val retryStart = SystemClock.elapsedRealtime()
                grab = withContext(Dispatchers.IO) {
                    controller.saveThumbnail(
                        cacheFile.absolutePath,
                        THUMBNAIL_MAX_DIMENSION,
                        debugLabel,
                        switchGen,
                    ) { playAttemptGeneration }
                }
                TraceLog.event(
                    "thumb",
                    "抓帧重试返回 result=$grab 耗时=${SystemClock.elapsedRealtime() - retryStart}ms " +
                        "idx=$idx switchGen=$switchGen currentGen=$playAttemptGeneration " +
                        "overlap=${playAttemptGeneration != switchGen}",
                    url
                )
            }
            if (grab != ThumbnailResult.OK) {
                cacheFile.delete()
                Log.w(AppViewModel.TAG, "captureChannelThumbnail: 放弃本次抓帧($grab) $url")
                TraceLog.warn("thumb", "放弃本次抓帧($grab)", url)
                return@launch
            }
            Log.i(
                AppViewModel.TAG,
                "captureChannelThumbnail: 抓帧成功 $grab 尺寸=${cacheFile.length()}B 文件=$cacheFile"
            )
            TraceLog.event("thumb", "抓帧成功 $grab 字节数=${cacheFile.length()} 文件=$cacheFile", url)
            // 上传截图到服务器（服务器保存到 cache/thumbnails/ 目录）
            val uploaded = repository.captureThumbnail(url, cacheFile.absolutePath)
            cacheFile.delete()
            if (uploaded.isFailure) {
                Log.w(
                    AppViewModel.TAG,
                    "captureChannelThumbnail: 上传失败 ${uploaded.exceptionOrNull()?.message} $url"
                )
                TraceLog.warn("thumb", "上传失败 ${uploaded.exceptionOrNull()?.message}", url)
                return@launch
            }
            Log.i(AppViewModel.TAG, "captureChannelThumbnail: 上传成功 url=$url")
            TraceLog.event("thumb", "上传成功", url)
            // 上传后从服务器刷新路径：频道列表读的是 thumbnailPaths(StateFlow)，回填后才会重绘
            val refreshed = repository.getThumbnailPaths(listOf(url)).getOrNull()?.get(url)
            if (refreshed.isNullOrBlank()) {
                Log.w(AppViewModel.TAG, "captureChannelThumbnail: 上传成功但未返回缩略图路径，列表不会刷新 $url")
                TraceLog.warn("thumb", "上传成功但未返回缩略图路径，列表不会刷新", url)
                return@launch
            }
            val merged = _thumbnailPaths.value.toMutableMap().apply { put(url, refreshed) }
            _thumbnailPaths.value = merged
            // 路径是 md5(url) 稳定的，文件内容变了也要让 Coil 重新解码
            _thumbnailEpoch.value = _thumbnailEpoch.value + 1
            Log.i(
                AppViewModel.TAG,
                "captureChannelThumbnail: saved for $url -> $refreshed " +
                    "(thumbnailPaths=${merged.size} 项, epoch=${_thumbnailEpoch.value})"
            )
            TraceLog.event(
                "thumb",
                "saved for url=$url -> $refreshed " +
                    "thumbnailPaths=${merged.size} epoch=${_thumbnailEpoch.value}",
                url
            )
        } catch (e: CancellationException) {
            // 换台时主动取消后台抓帧是正常流程，不是异常，降为 DEBUG 避免刷 WARN
            Log.d(AppViewModel.TAG, "captureChannelThumbnail cancelled")
            TraceLog.event("thumb", "抓帧任务已取消（换台/切走，正常）", url)
            throw e
        } catch (e: Exception) {
            Log.w(AppViewModel.TAG, "captureChannelThumbnail failed: ${e.message}")
            TraceLog.warn("thumb", "抓帧链路异常 ${e.javaClass.simpleName}: ${e.message}", url)
        }
    }
}


internal fun AppViewModel.loadThumbnailPaths() {
    val urls = _channels.value.map { it.url }.filter { it.isNotEmpty() }
    if (urls.isEmpty()) return
    // 同一份频道列表只加载一次：竖屏频道页与横屏首页每次进 composition 都会调这里，
    // 以前每次都重走「读 index.tsv + 桥调用取服务端路径」并把整张 paths 表重写，
    // 列表因此整屏重组——这就是「每次切回频道页都像重新加载了一遍」。
    val signature = "${urls.size}:${urls.first()}:${urls.last()}"
    if (signature == thumbnailPathsLoadedSignature) return
    thumbnailPathsLoadedSignature = signature
    viewModelScope.launch {
        try {
            val app = getApplication<Application>()
            val dir = ThumbnailStore.dir(app)
            // 只读 index.tsv：不再 listFiles + 逐文件 stat（几千频道会卡住打开列表）
            val localPaths = withContext(Dispatchers.IO) {
                val index = ThumbnailStore.load(dir)
                val local = mutableMapOf<String, String>()
                for (url in urls) {
                    val entry = index[url] ?: continue
                    if (!entry.isOk) continue
                    // 索引说成功、文件却不在（旧版本「有媒体但没解出帧」会写成 ok/rev=0）：
                    // 不能把这条路径交给列表，否则卡片永远是一张打不开的图
                    val file = ThumbnailStore.fileFor(dir, entry.md5, entry.rev)
                    if (!file.exists()) continue
                    local[url] = file.absolutePath
                }
                local
            }
            // 再从服务器加载（播放器抓帧上传的那一份，优先级高于本地扫描）
            val result = repository.getThumbnailPaths(urls)
            result.onSuccess { serverPaths ->
                _thumbnailPaths.value = localPaths.apply { putAll(serverPaths) }
                Log.i(AppViewModel.TAG, "loadThumbnailPaths: loaded ${localPaths.size} local + ${serverPaths.size} server thumbnails")
            }.onFailure {
                _thumbnailPaths.value = localPaths
                Log.i(AppViewModel.TAG, "loadThumbnailPaths: loaded ${localPaths.size} local thumbnails (server failed)")
            }
        } catch (e: Exception) {
            Log.w(AppViewModel.TAG, "loadThumbnailPaths failed: ${e.message}")
        }
    }
}


internal fun AppViewModel.playChannelAndShowEpg(idx: Int) {
    fetchEpgForChannel(idx)
    showEpgPanel()
}


internal fun AppViewModel.clearAllThumbnails() {
    viewModelScope.launch {
        // 先停掉在跑的回填，否则它会在收尾时把索引/图片重新写回来
        thumbnailJob?.cancel()
        thumbnailJob = null
        thumbnailTaskOwner?.let { finishTaskProgress(it) }
        thumbnailTaskOwner = null
        _thumbnailGenProgress.value = null
        // 删除缩略图目录（含 index.tsv）是磁盘 I/O，放到 IO 线程
        withContext(Dispatchers.IO) {
            val app = getApplication<Application>()
            val thumbDir = ThumbnailStore.dir(app)
            if (thumbDir.exists()) {
                thumbDir.listFiles()?.forEach { it.delete() }
            }
        }
        ThumbnailMemoryCache.clear()
        _thumbnailPaths.value = emptyMap()
        _thumbnailEnabled.value = false
    }
}


internal fun AppViewModel.refreshMissingThumbnails() {
    val channels = _channels.value
    viewModelScope.launch {
        // 显式刷新：先取消在跑的回填，避免它把刚删掉的索引又写回去
        thumbnailJob?.cancel()
        thumbnailJob = null
        thumbnailTaskOwner?.let { finishTaskProgress(it) }
        thumbnailTaskOwner = null
        _thumbnailGenProgress.value = null
        // 清除本地缓存的缩略图文件与索引（磁盘 I/O，放 IO 线程）
        withContext(Dispatchers.IO) {
            val app = getApplication<Application>()
            val thumbDir = ThumbnailStore.dir(app)
            if (thumbDir.exists()) {
                thumbDir.listFiles()?.forEach { it.delete() }
            }
        }
        ThumbnailMemoryCache.clear()
        _thumbnailPaths.value = emptyMap()
        // 清除媒体信息和延迟缓存，强制重新获取（失败退避也一并清掉）
        _mediaInfoMap.value = emptyMap()
        _liveLatencyMap.value = emptyMap()
        _probeHealth.value = emptyMap()
        mediaInfoBackoff.clear()
        // 显式刷新要全量补，不受自动补图的单批上限约束
        _thumbnailEnabled.value = true
        delay(300)
        generateMissingThumbnails(channels)
    }
}


internal fun AppViewModel.setThumbnailEnabled(enabled: Boolean) {
    _thumbnailEnabled.value = enabled
    if (!enabled) {
        thumbnailJob?.cancel()
        _thumbnailGenProgress.value = null
        thumbnailTaskOwner?.let { finishTaskProgress(it) }
        thumbnailTaskOwner = null
    }
}


/**
 * 刷新指定频道的预览图（长按菜单/批量操作）。
 *
 * 与 [refreshMissingThumbnails] 的区别：只作废这些频道的索引条目与图片文件，
 * 然后按整批重新探测。整表清空会让整页宫格同时重新解码，而这里只影响选中的几张。
 */
internal fun AppViewModel.refreshChannelThumbnails(targets: List<IptvChannel>) {
    val distinct = targets.distinctBy { it.url }.filter { it.url.isNotEmpty() }
    if (distinct.isEmpty()) return
    val urls = distinct.map { it.url }.toSet()
    // 关掉预览图开关时后台任务会被 cancel，这里显式打开，否则「刷新」看起来没反应
    _thumbnailEnabled.value = true
    viewModelScope.launch {
        // 显式刷新这几条：先停掉在跑的后台回填，避免同一份 index 被两个任务同时改
        thumbnailJob?.cancel()
        thumbnailJob = null
        withContext(Dispatchers.IO) {
            val app = getApplication<Application>()
            val dir = ThumbnailStore.dir(app)
            val index = ThumbnailStore.load(dir)
            urls.forEach { url ->
                index.remove(url)?.let { entry ->
                    ThumbnailStore.fileFor(dir, entry.md5, entry.rev).delete()
                }
            }
            ThumbnailStore.save(dir, index)
        }
        // 路径表里去掉旧图，列表立刻回到「无预览」占位，等待新图回填
        _thumbnailPaths.value = _thumbnailPaths.value - urls
        // 新图写盘会换 rev（文件名变化），Coil 缓存键自然失效，不需要清整表内存缓存
        startThumbnailGeneration(distinct, distinct)
    }
}


/**
 * 批量收藏 / 取消收藏（与 [toggleFavoriteChannel] 同一真源：先写 Python，成功后更新本地缓存）。
 */
internal fun AppViewModel.setFavoriteBulk(indices: Collection<Int>, favorite: Boolean) {
    val targets = indices.distinct().mapNotNull { idx ->
        _channels.value.getOrNull(idx)?.let { idx to it }
    }
    if (targets.isEmpty()) return
    viewModelScope.launch {
        val ok = withContext(Dispatchers.IO) {
            if (!ensureFavoritesMigrated()) return@withContext false
            var allOk = true
            targets.forEach { (_, channel) ->
                val written = repository.setFavoriteSync(
                    channel.url, favorite, channel.name, channel.logo, channel.group, channel.tvgId
                )
                if (!written) allOk = false
            }
            allOk
        }
        if (!ok) {
            showOsd("操作失败", "本地保存失败，请重试")
            return@launch
        }
        favoritesWriteGeneration++
        val next = _favorites.value.toMutableSet()
        targets.forEach { (idx, channel) ->
            userPrefs.setFavoriteUrl(channel.url, favorite)
            userPrefs.setFavorite(idx, favorite)
            if (favorite) next.add(idx) else next.remove(idx)
        }
        _favorites.value = next
        showOsd(if (favorite) "已收藏 ${targets.size} 个频道" else "已取消收藏 ${targets.size} 个频道")
    }
}


internal fun AppViewModel.setListViewMode(mode: ListViewMode) {
    _listViewMode.value = mode
}

internal fun AppViewModel.setChannelShowLatency(enabled: Boolean) {
    _channelShowLatency.value = enabled
    userPrefs.setChannelShowLatency(enabled)
}

internal fun AppViewModel.setChannelShowResolution(enabled: Boolean) {
    _channelShowResolution.value = enabled
    userPrefs.setChannelShowResolution(enabled)
}

internal fun AppViewModel.setChannelShowGroupBadge(enabled: Boolean) {
    _channelShowGroupBadge.value = enabled
    userPrefs.setChannelShowGroupBadge(enabled)
}

internal fun AppViewModel.setChannelShowThumbnail(enabled: Boolean) {
    _channelShowThumbnail.value = enabled
    userPrefs.setChannelShowThumbnail(enabled)
}

