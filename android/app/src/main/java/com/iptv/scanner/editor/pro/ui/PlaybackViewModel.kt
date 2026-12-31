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
import android.provider.MediaStore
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
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.data.ResumeItem
import com.iptv.scanner.editor.pro.data.BookmarkItem
import com.iptv.scanner.editor.pro.data.ChannelPlayerSettings
import com.iptv.scanner.editor.pro.data.ScanResult
import com.iptv.scanner.editor.pro.data.ScanStatus
import com.iptv.scanner.editor.pro.data.SubtitleItem
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.mpv.MpvController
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
import com.iptv.scanner.editor.pro.player.RecoveryPolicy
import com.iptv.scanner.editor.pro.ui.tv.ChannelNumberResolver
import com.iptv.scanner.editor.pro.player.StreamGuardBridge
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

internal fun AppViewModel.clearPendingSwitchPlayUrl() {
    _pendingSwitchPlayUrl.value = ""
}

internal fun AppViewModel.consumePendingRestore(): Pair<String, Double>? = null

/**
 * 释放旧播放器 View（切换播放器类型时由 MainPlayerScreen onRelease 调用）。
 * 对于 ExoPlayer 需要真正 detach；MPV 单例只 detach 不销毁。
 */
internal fun AppViewModel.detachOldPlayer() {
    // 由 MainPlayerScreen onRelease 回调中调用
    // ExoPlayer 的 View 销毁时需要 detach
    if (_playerType.value != PlayerType.MPV) {
        _player.value.detach()
    }
}

internal fun AppViewModel.getCachedCurrentProgram(idx: Int): IptvEpgProgram? {
    val programs = epgCache[idx] ?: return null
    return ProgressHelper.findCurrentProgram(programs, System.currentTimeMillis())
}

/**
 * 当前节目的下一档（节目单模式每行「当前 + 下一档」用）。
 * 取当前节目结束之后的第一个节目；没有当前节目时取最近一个尚未结束的节目。
 */
internal fun AppViewModel.getCachedNextProgram(idx: Int): IptvEpgProgram? {
    val programs = epgCache[idx] ?: return null
    val nowMs = System.currentTimeMillis()
    val current = ProgressHelper.findCurrentProgram(programs, nowMs)
    if (current != null) {
        val currentEnd = parseEpgTimeMs(current.end.ifEmpty { current.stop }, current.stopTs)
        return programs.firstOrNull { p ->
            p !== current && parseEpgTimeMs(p.start, p.startTs) >= currentEnd
        }
    }
    return programs.firstOrNull { p ->
        parseEpgTimeMs(p.end.ifEmpty { p.stop }, p.stopTs) > nowMs
    }
}

internal fun AppViewModel.toggleChannelInfo(idx: Int = -1) {
    // 指定频道时（长按菜单的「查看频道详情」）先记下目标下标，弹窗按它渲染；
    // 关闭时不带参数地再次调用，复位为「跟随当前播放频道」。
    if (!_channelInfoOpen.value && idx >= 0) _channelInfoIdx.value = idx
    _channelInfoOpen.value = !_channelInfoOpen.value
    if (!_channelInfoOpen.value) _channelInfoIdx.value = -1
}

internal fun AppViewModel.isChannelFavorite(idx: Int): Boolean = _favorites.value.contains(idx)

/** 切换指定频道收藏状态（统一走 Python 真源写入口） */
internal fun AppViewModel.toggleFavoriteByIndex(idx: Int): Boolean = toggleFavoriteChannel(idx)

internal fun AppViewModel.setLandscapeSidebarVisible(visible: Boolean) {
    _landscapeSidebarVisible.value = visible
    if (visible) {
        _controlsVisible.value = true
    }
}

internal fun AppViewModel.setOsdShowTime(enabled: Boolean) { _osdShowTime.value = enabled; userPrefs.setOsdShowTime(enabled) }

internal fun AppViewModel.setOsdShowNetSpeed(enabled: Boolean) { _osdShowNetSpeed.value = enabled; userPrefs.setOsdShowNetSpeed(enabled) }

internal fun AppViewModel.setOsdHideChannelNum(enabled: Boolean) { _osdHideChannelNum.value = enabled; userPrefs.setOsdHideChannelNum(enabled) }

internal fun AppViewModel.setOsdDisableEpg(enabled: Boolean) { _osdDisableEpg.value = enabled; userPrefs.setOsdDisableEpg(enabled) }

internal fun AppViewModel.setOsdDisableFavorite(enabled: Boolean) { _osdDisableFavorite.value = enabled; userPrefs.setOsdDisableFavorite(enabled) }

internal fun AppViewModel.setOsdShowListIcon(enabled: Boolean) { _osdShowListIcon.value = enabled; userPrefs.setOsdShowListIcon(enabled) }

internal fun AppViewModel.setOsdShowBottomIcon(enabled: Boolean) { _osdShowBottomIcon.value = enabled; userPrefs.setOsdShowBottomIcon(enabled) }

internal fun AppViewModel.startInitialization() {
    if (_initState.value is InitState.Initializing ||
        _initState.value is InitState.Ready
    ) return

    _initState.value = InitState.Initializing
    viewModelScope.launch {
        try {
            // 首次启动时给 ART 一点时间完成初始类加载和 JIT 编译，
            // 避免 Python native 库加载与 JIT 线程冲突导致偶发 SIGSEGV
            delay(300)

            // 协程恢复时 AppViewModel 构造已完成：此时再启动媒体会话投影与自动帧率跟踪。
            // 不能在 init 里同步启动——这些状态流声明在 init 之后，构造期还是 null。
            startMusicSessionBridge()
            startAutoFrameRateTracking()

            // 1. 初始化 Python + ServerContext 单例（在 IO 线程执行，减少主线程压力）
            // 传递 Android 存储路径给 Python：共享目录（需所有文件访问权限）优先，
            // Python 侧会再写探针验证，不可写时自动回退到私有目录。
            val app = getApplication<Application>()
            val extFilesDir = app.getExternalFilesDir(null)?.absolutePath ?: ""
            val filesDir = app.filesDir.absolutePath
            val nativeLibDir = app.applicationInfo.nativeLibraryDir
            val publicRoot = com.iptv.scanner.editor.pro.data.AppStorage.publicRoot().absolutePath
            val privateRoot = com.iptv.scanner.editor.pro.data.AppStorage.privateRoot(app).absolutePath
            val logLevel = userPrefs.getLogLevel()
            val initResult = withContext(Dispatchers.IO) {
                repository.initContext(
                    extFilesDir, filesDir, logLevel, nativeLibDir, publicRoot, privateRoot
                )
            }
            if (initResult.isFailure) {
                val msg = initResult.exceptionOrNull()?.message ?: "初始化失败"
                Log.e(AppViewModel.TAG, "initContext failed: $msg")
                _initState.value = InitState.Failed(msg)
                TraceLog.error("startup", "Python/ServerContext 初始化失败: $msg")
                return@launch
            }
            Log.i(AppViewModel.TAG, "initContext OK, start polling status")
            TraceLog.event("startup", "Python/ServerContext 初始化完成")

            // 上次已开启局域网同步：进程启动后恢复前台服务；是否真正起同步由 Python 设置决定
            if (repository.getSyncSettings().getOrNull()?.enabled == true) {
                com.iptv.scanner.editor.pro.sync.SyncService.start(getApplication())
            }

            // 记录 Python 回报的真实数据目录，并在首次启动时提示申请共享存储权限
            refreshStorageInfo()
            maybeShowStoragePermissionDialog()

            // 1.2 复制内置 GLSL 着色器文件到 filesDir/shaders/
            withContext(Dispatchers.IO) {
                copyBuiltinShaders(app)
            }

            // 1.5 设置应用版本信息（供 Web 界面使用）
            val version = getCurrentVersion()
            val buildDate = getBuildDate()
            withContext(Dispatchers.IO) {
                repository.setAppInfo(version, buildDate)
            }

            // 2. 轮询 getStatus（最长 60 秒）
            val maxWaitMs = 60_000L
            val intervalMs = 1_000L
            val startTime = System.currentTimeMillis()

            while (isActive) {
                val elapsed = System.currentTimeMillis() - startTime
                if (elapsed > maxWaitMs) {
                    _initState.value = InitState.Failed("初始化超时（60 秒）")
                    TraceLog.error("startup", "初始化超时(60s)：Python 已就绪但状态轮询未返回 inited")
                    return@launch
                }

                val statusResult = repository.getStatus()
                statusResult.fold(
                    onSuccess = { status ->
                        _iptvStatus.value = status
                        Log.d(AppViewModel.TAG, "status: inited=${status.inited} loading=${status.sourceLoading} total=${status.channelsTotal}")

                        // 判断是否完成：
                        // - inited=true 即放行进入主界面，不等订阅源加载完成。
                        //   大体积内嵌 EPG 或网络不佳时 source_loading 可能持续数分钟，
                        //   若在此阻塞会触发 60 秒初始化超时导致无法进入 App。
                        //   订阅源后台加载完成后由 startBackgroundStatusRefresh 检测
                        //   channels_total 变化并自动重载频道列表。
                        if (status.inited) {
                            _initState.value = InitState.Ready(status)
                            startBackgroundStatusRefresh()
                            // 加载频道列表和用户偏好
                            loadChannels()
                            loadUserPrefs()
                            loadEpgSources()
                            loadGithubProxySettings()
                            // 初始化完成后延迟 5 秒自动检查更新（避免影响启动性能）
                            viewModelScope.launch {
                                delay(5000)
                                checkForUpdates(auto = true)
                            }
                            return@launch
                        }
                    },
                    onFailure = { e ->
                        Log.w(AppViewModel.TAG, "getStatus failed (will retry): ${e.message}")
                    }
                )
                delay(intervalMs)
            }
        } catch (e: CancellationException) {
            // 协程被取消（如 Activity 销毁），不修改状态
            throw e
        } catch (e: Throwable) {
            // 捕获所有异常（包括 Chaquopy 首次启动时的资源解压错误），避免崩溃
            Log.e(AppViewModel.TAG, "startInitialization crashed", e)
            _initState.value = InitState.Failed(e.message ?: "未知错误")
            TraceLog.errorBlocking("startup", "启动初始化异常", e)
        }
    }
}

internal fun AppViewModel.startBackgroundStatusRefresh() {
    statusPollJob?.cancel()
    statusPollJob = viewModelScope.launch {
        var lastTotal = _iptvStatus.value?.channelsTotal ?: 0
        var lastEpgUpdatedAt = _iptvStatus.value?.epgUpdatedAt ?: ""
        while (isActive) {
            delay(3_000L)
            repository.getStatus().fold(
                onSuccess = { status ->
                    _iptvStatus.value = status
                    // 订阅源加载完成导致频道数变化时，自动重载频道列表
                    if (status.channelsTotal != lastTotal) {
                        Log.i(AppViewModel.TAG, "channels total changed: $lastTotal → ${status.channelsTotal}, reload")
                        lastTotal = status.channelsTotal
                        loadChannels()
                        // 扫描入库/本地列表增删都会改变频道数，条目列表一并刷新
                        loadLocalSources()
                    }
                    // EPG 换了一份（启动期后台下载完成/手动重载）：Kotlin 侧的 epgCache
                    // 与 _currentEpg 是旧快照，不重建的话左侧列表和底栏会一直显示
                    // 「精彩节目」，而右侧节目单每次现取所以看起来正常。
                    //
                    // 多源 EPG 会每合并完一个源就发布一次快照（epg_loading 仍为 true）：
                    // 这时只补还没有节目单的频道，用户先看到第一个源的节目单，
                    // 又不会因为每次发布都整表重建而反复闪。
                    _epgDataLoading.value = status.epgLoading
                    if (status.epgUpdatedAt != lastEpgUpdatedAt) {
                        Log.i(
                            AppViewModel.TAG,
                            "EPG data updated: '$lastEpgUpdatedAt' → '${status.epgUpdatedAt}', " +
                                "rebuild epg state (loading=${status.epgLoading})"
                        )
                        lastEpgUpdatedAt = status.epgUpdatedAt
                        onEpgDataRefreshed(partial = status.epgLoading)
                    }
                    // Android 端原本只在进程启动时检查一次 EPG 是否过期；电视长期不退出时，
                    // EPG 源只覆盖往后几天，过了窗口所有频道都匹配不到"当前节目"，
                    // 左侧列表和底栏就永远显示「精彩节目」。这里在运行期补上过期刷新。
                    if (shouldAutoRefreshEpg(status)) {
                        lastAutoEpgReloadAt = System.currentTimeMillis()
                        Log.i(
                            AppViewModel.TAG,
                            "EPG data stale (age=${status.epgAgeSeconds}s), request reload"
                        )
                        viewModelScope.launch {
                            withContext(Dispatchers.IO) { repository.reloadEpg() }
                        }
                    }
                    // 订阅源刷新策略（配置页订阅源表单）：开启后按设置间隔自动重载，默认关闭
                    if (shouldAutoRefreshSources()) {
                        lastSourceAutoRefreshAt = System.currentTimeMillis()
                        Log.i(
                            AppViewModel.TAG,
                            "subscription sources stale (interval=${getSourceRefreshIntervalMinutes()}min), request reload"
                        )
                        reloadSources(auto = true)
                    }
                },
                onFailure = { /* 静默忽略 */ }
            )
        }
    }
}

/**
 * 运行期 EPG 是否已旧到需要重新下载。
 *
 * - 只在配置了 EPG 源、且没有手动重载在跑时介入；
 * - 启动 10 分钟内不介入，避开 Python 启动期的缓存加载/下载；
 * - 触发后冷却 30 分钟，避免下载/解析期间每 3 秒重复发起；
 * - 没有 EPG 数据时按冷却重试；有数据时超过设置里的「缓存」档位（默认 4h）才刷新，
 *   该档位为 0（关闭）时不做自动刷新。
 */
private fun AppViewModel.shouldAutoRefreshEpg(status: IptvStatus): Boolean {
    if (_epgSources.value.isEmpty()) return false
    if (epgReloadJob?.isActive == true) return false
    val intervalHours = userPrefs.getEpgRefreshIntervalHours()
    if (intervalHours <= 0) return false
    val now = System.currentTimeMillis()
    if (now - processStartedAt < 10 * 60_000L) return false
    if (now - lastAutoEpgReloadAt < 30 * 60_000L) return false
    if (!status.epgHasData) return true
    return status.epgAgeSeconds >= intervalHours * 3600L
}

/**
 * 订阅源是否到了「刷新策略」设定的自动刷新时间。
 *
 * - 开关默认关闭，关闭时永远不介入（保持手动重载的旧行为）；
 * - 只按已启用、且能解析出上次更新时间的源判断，取最旧的一个；
 * - 启动 10 分钟内不介入，避开 Python 启动首刷；触发后冷却 10 分钟，
 *   避免下载期间每 3 秒重复发起；
 * - 所有源都没有上次更新时间（从未成功刷新）时刷新一次。
 */
private fun AppViewModel.shouldAutoRefreshSources(): Boolean {
    if (!isSourceAutoRefresh()) return false
    val intervalMinutes = getSourceRefreshIntervalMinutes()
    if (intervalMinutes <= 0) return false
    val enabledSources = _sources.value.filter { it.enabled && it.url.isNotBlank() }
    if (enabledSources.isEmpty()) return false
    val now = System.currentTimeMillis()
    if (now - processStartedAt < 10 * 60_000L) return false
    if (now - lastSourceAutoRefreshAt < 10 * 60_000L) return false
    val stamps = enabledSources.map { parseSourceUpdateTime(it.lastUpdate) }.filter { it > 0L }
    if (stamps.isEmpty()) return true
    return now - stamps.min() >= intervalMinutes * 60_000L
}

/** 解析订阅源 last_update（Python 侧 datetime.isoformat()，无时区），失败返回 0 表示未知 */
private fun parseSourceUpdateTime(value: String?): Long {
    if (value.isNullOrBlank()) return 0L
    return runCatching {
        java.time.LocalDateTime.parse(value)
            .atZone(java.time.ZoneId.systemDefault())
            .toInstant()
            .toEpochMilli()
    }.getOrDefault(0L)
}

internal fun AppViewModel.loadChannels() {
    viewModelScope.launch {
        // 分页拉取全部频道（bridge 端有单页上限，逐页取完以便本地过滤；
        // 翻页展示由 UI 的 LazyColumn 处理）
        val loaded = mutableListOf<IptvChannel>()
        var pageNo = 1
        var total = Int.MAX_VALUE
        var failed = false
        while (loaded.size < total) {
            repository.getChannels(page = pageNo, size = 1_000).fold(
                onSuccess = { page ->
                    total = page.total
                    loaded.addAll(page.channels)
                    if (page.channels.isEmpty()) {
                        // 空页兜底：服务端 total 与实际不一致时防死循环
                        total = loaded.size
                    }
                    pageNo++
                },
                onFailure = { e ->
                    Log.e(AppViewModel.TAG, "loadChannels failed: ${e.message}")
                    failed = true
                }
            )
            if (failed) break
        }
        if (!failed) {
            // 保存当前播放的 URL，防止频道列表更新后 currentChannel 变 null
            val savedUrl = currentPlaybackUrl
            val savedIdx = _currentIdx.value
            // 频道列表代次：只有内容真的变了（增删频道、订阅源刷新后数据变化）才推进，
            // 整表 EPG 预热据此判断「这一代是不是已经预热过」。
            val fingerprint = channelListFingerprint(loaded)
            val listChanged = fingerprint != lastChannelListFingerprint
            if (listChanged) {
                lastChannelListFingerprint = fingerprint
                channelListGeneration++
                // 上一代列表的预热队列按下标建的，换代后作废，由下面的预热重新排
                epgPreloadJob?.cancel()
                epgPreloadJob = null
                // 节目单缓存同样按下标记账：列表内容一变（排序/改名/增删/订阅刷新）下标
                // 就会整体漂移，留着旧条目会把上一代频道的节目单显示到别的频道上
                // （相邻频道最容易看出「CCTV-5 与 CCTV-5+ 节目单互换」）。
                epgCache.clear()
                epgMetaCache.clear()
                _currentEpg.value = emptyList()
                _currentEpgMeta.value = null
                clearEpgRequestState()
                _epgCacheVersion.value++
                Log.i(
                    AppViewModel.TAG,
                    "loadChannels: channel list changed -> epg preload generation=$channelListGeneration"
                )
            }
            _channels.value = loaded
            // 如果当前正在播放，尝试在新列表中找到对应频道
            if (savedIdx >= 0 && savedUrl.isNotEmpty()) {
                val newIdx = loaded.indexOfFirst { it.url == savedUrl }
                if (newIdx >= 0 && newIdx != savedIdx) {
                    _currentIdx.value = newIdx
                    Log.i(AppViewModel.TAG, "loadChannels: current idx updated $savedIdx -> $newIdx")
                } else if (newIdx < 0) {
                    // URL 不在新列表中，保持原 idx 不变（避免显示未选择频道）
                    Log.w(AppViewModel.TAG, "loadChannels: current channel URL not found in new list, keeping idx $savedIdx")
                }
            }
            // 缓存已按新列表整表作废：当前频道的节目单要重新拉一次，否则播放页会停在空态
            if (listChanged) fetchEpgForCurrent()
            // 提取分组（保持 M3U 顺序，去重）
            val groupList = loaded
                .map { it.group }
                .filter { it.isNotEmpty() }
                .distinct()
            _groups.value = groupList
            // 本地音频优先显示内嵌标题：后台回填旧频道名，不阻塞列表展示
            refreshLocalAudioNames()
            // 本地条目有效性：后台批量校验（不阻塞 UI），并顺手清掉旧版本遗留的媒体副本
            validateLocalMediaChannels()
            sweepLegacyLocalMediaCopies()
            Log.i(AppViewModel.TAG, "Loaded ${loaded.size} channels, ${groupList.size} groups")
            // 残留检测：历史版本删除订阅源时不清理频道缓存，分组列会残留已删源的分组。
            // 频道 source 不属于任何现有源 → 判定为残留，自动重载订阅源（桥端按现有源重建频道缓存）
            //
            // 注意：本地缓存保留的频道（历史订阅源残留）本身就带旧 source，重载失败/进行中时
            // 它们会一直存在，若每轮检测都触发重载就形成「残留→重载→仍残留」的自触发风暴
            // （实测启动期 10 秒内 5 轮、每轮重下 8MB EPG）。因此自动重载必须
            // 单飞 + 冷却 + 进程内次数上限。
            if (loaded.any { it.source.isNotEmpty() }) {
                val knownUrls = withContext(Dispatchers.IO) { repository.getSources() }
                    .getOrNull()?.map { it.url }?.toSet() ?: emptySet()
                if (knownUrls.isNotEmpty() && loaded.any { it.source !in knownUrls }) {
                    val now = System.currentTimeMillis()
                    val throttled = now - lastAutoSourceReloadAt < 60_000L
                    if (autoSourceReloadCount >= 1 || throttled) {
                        Log.w(AppViewModel.TAG,
                            "loadChannels: stale channels detected but auto reload skipped " +
                                    "(count=$autoSourceReloadCount, sinceLast=${
                                        (now - lastAutoSourceReloadAt) / 1000}s)")
                    } else {
                        lastAutoSourceReloadAt = now
                        autoSourceReloadCount++
                        Log.w(AppViewModel.TAG, "loadChannels: stale channels from removed sources detected, auto reload")
                        reloadSources(auto = true)
                    }
                }
            }
            // 收藏/历史/队列按 URL 重锚定（订阅重载后 idx 漂移会错位）
            reanchorUserListsToChannels()
            // 重锚定后再与 Python 真源收敛：此时旧的 idx 收藏已转成 URL 收藏
            convergeFavoritesWithPython()
            // 列表数据变化（冷启动/订阅刷新/本地增删）后校正页签：
            // 当前页签实际为空而另一页签有数据时切过去，避免停在空列表上
            reconcileListSourceTab()
            // 整表预热统一从这里发起（不依赖界面重新进入组合树）：
            // 首次加载跑一次；列表内容变化推新一代再跑一次；其余情况被代次门禁挡掉。
            preloadEpgForAllChannels()
        }
    }
}

/**
 * 按 URL 重锚定收藏/历史/队列的 idx。
 *
 * URL 版存储是持久真相源（订阅源更新/频道增删后仍可匹配）；
 * idx 版 StateFlow 仅作展示缓存。旧数据只有 idx 版时一次性迁移
 * （用当前列表尽力转换），此后每次切换频道/收藏都会双写 URL 版。
 */
internal fun AppViewModel.reanchorUserListsToChannels() {
    val all = _channels.value
    if (all.isEmpty()) return
    val urlToIdx = HashMap<String, Int>(all.size * 2)
    all.forEachIndexed { i, c -> urlToIdx.putIfAbsent(c.url, i) }

    // 1) 收藏
    val favUrls = userPrefs.getFavoriteUrls().toMutableSet()
    val legacyFavIdxs = userPrefs.getFavorites()
    if (favUrls.isEmpty() && legacyFavIdxs.isNotEmpty()) {
        legacyFavIdxs.forEach { idx -> all.getOrNull(idx)?.let { favUrls.add(it.url) } }
        userPrefs.setFavoriteUrls(favUrls)
    }
    _favorites.value = all.mapIndexed { i, c -> if (c.url in favUrls) i else null }
        .filterNotNull().toSet()

    // 2) 历史（保持时间倒序：URL 列表本身就是倒序）
    val histUrls = userPrefs.getHistoryUrls().toMutableList()
    val legacyHist = userPrefs.getHistory()
    if (histUrls.isEmpty() && legacyHist.isNotEmpty()) {
        legacyHist.forEach { idx -> all.getOrNull(idx)?.let { histUrls.add(it.url) } }
        userPrefs.setHistoryUrls(histUrls)
    }
    _history.value = histUrls.mapNotNull { urlToIdx[it] }

    // 3) 队列
    val queueUrls = userPrefs.getQueueUrls().toMutableList()
    val legacyQueue = userPrefs.getQueue()
    if (queueUrls.isEmpty() && legacyQueue.isNotEmpty()) {
        legacyQueue.forEach { idx -> all.getOrNull(idx)?.let { queueUrls.add(it.url) } }
        userPrefs.setQueueUrls(queueUrls)
    }
    _queue.value = queueUrls.mapNotNull { urlToIdx[it] }
}

/**
 * 把 Kotlin 侧收藏缓存与 Python 真源收敛。
 *
 * - 未迁移过：Python 已有收藏则以 Python 为准；Python 为空而本地有 URL 收藏，
 *   则把本地 URL 整体导入 Python（能匹配到时补齐名称/台标），再标记迁移完成。
 * - 已迁移：一律以 Python 为准，本地只做展示缓存，避免出现两份互不相同的收藏。
 */
internal fun AppViewModel.convergeFavoritesWithPython() {
    if (favoritesConvergeInFlight || _channels.value.isEmpty()) return
    favoritesConvergeInFlight = true
    viewModelScope.launch {
        try {
            val generation = favoritesWriteGeneration
            val localUrls = userPrefs.getFavoriteUrls()
            repository.getFavorites().onSuccess { data ->
                // 收敛期间用户改过收藏：Python 已是最新，放弃用旧快照覆盖本地缓存
                if (generation != favoritesWriteGeneration) return@onSuccess
                val pythonUrls = data.urls.map { it.trim() }.filter { it.isNotEmpty() }.toSet()
                if (!userPrefs.isFavoritesMigrated()) {
                    if (pythonUrls.isEmpty() && localUrls.isNotEmpty()) {
                        repository.replaceFavoriteUrls(localUrls).onSuccess {
                            userPrefs.markFavoritesMigrated()
                            Log.i(AppViewModel.TAG, "favorites migrated to python: ${localUrls.size}")
                        }.onFailure { e ->
                            Log.w(AppViewModel.TAG, "favorites migration failed: ${e.message}")
                        }
                    } else {
                        userPrefs.setFavorites(emptySet())
                        userPrefs.setFavoriteUrls(pythonUrls)
                        userPrefs.markFavoritesMigrated()
                    }
                } else {
                    userPrefs.setFavorites(emptySet())
                    userPrefs.setFavoriteUrls(pythonUrls)
                }
                reanchorUserListsToChannels()
            }.onFailure { e ->
                Log.w(AppViewModel.TAG, "load python favorites failed: ${e.message}")
            }
        } finally {
            favoritesConvergeInFlight = false
        }
    }
}

internal fun AppViewModel.deleteChannel(idx: Int, deleteFiles: Boolean = false) {
    // 删除前先留列表快照：提醒按频道下标绑定，删完要按旧下标重排（见 reanchorRemindersAfterChannelDelete）
    val snapshot = _channels.value
    viewModelScope.launch {
        val result = repository.deleteChannel(idx, deleteFiles)
        result.fold(
            onSuccess = { r ->
                reanchorRemindersAfterChannelDelete(snapshot, listOf(idx))
                exitSelection()
                showOsd("已删除频道", localDeleteFileHint(r.filesDeleted, r.filesSkipped, deleteFiles))
                loadChannels()
            },
            onFailure = { e ->
                showOsd("删除失败", e.message ?: "")
            }
        )
    }
}

internal fun AppViewModel.clearLocalChannels(deleteFiles: Boolean = false) {
    // 清空前留列表快照：本地频道（source 为空）的旧下标用于重排提醒
    val snapshot = _channels.value
    val localIndices = snapshot.indices.filter { snapshot[it].source.isEmpty() }
    viewModelScope.launch {
        val result = repository.clearLocalChannels(deleteFiles)
        result.fold(
            onSuccess = { r ->
                reanchorRemindersAfterChannelDelete(snapshot, localIndices)
                exitSelection()
                val hint = localDeleteFileHint(r.filesDeleted, r.filesSkipped, deleteFiles)
                showOsd("已清空", listOf("删除 ${r.cleared} 个本地频道", hint).filter { it.isNotBlank() }
                    .joinToString("，"))
                loadChannels()
            },
            onFailure = { e ->
                showOsd("清空失败", e.message ?: "")
            }
        )
    }
}

/** 删除结果里的本地文件提示：未勾选时为空，勾选后说明删除/跳过数量。 */
private fun localDeleteFileHint(deleted: Int, skipped: Int, requested: Boolean): String {
    if (!requested) return ""
    return buildString {
        if (deleted > 0) append("同时删除 $deleted 个本地文件")
        if (skipped > 0) {
            if (isNotEmpty()) append("；")
            append("$skipped 个文件不在应用管理目录，已跳过")
        }
        if (isEmpty()) append("没有可删除的本地文件")
    }
}

internal fun AppViewModel.enterSelection(idx: Int = -1) {
    _selectionMode.value = true
    if (idx >= 0) _selectedChannelIndices.value = setOf(idx)
}

internal fun AppViewModel.toggleSelection(idx: Int) {
    if (idx < 0) return
    val current = _selectedChannelIndices.value
    _selectedChannelIndices.value = if (idx in current) current - idx else current + idx
}

internal fun AppViewModel.selectAllChannels(indices: List<Int>) {
    _selectionMode.value = true
    _selectedChannelIndices.value = indices.toSet()
}

internal fun AppViewModel.exitSelection() {
    _selectionMode.value = false
    _selectedChannelIndices.value = emptySet()
}

/**
 * 打开频道长按上下文菜单；批量模式下不弹菜单（点击即勾选）。
 * [allowSelection] 为 false 时不提供「进入批量模式」（播放页的列表只用于换台）。
 */
internal fun AppViewModel.openChannelMenu(idx: Int, allowSelection: Boolean = true) {
    if (idx < 0) return
    _channelMenuAllowSelection.value = allowSelection
    _channelMenuIdx.value = idx
}

internal fun AppViewModel.closeChannelMenu() {
    _channelMenuIdx.value = -1
}

internal fun AppViewModel.deleteSelectedChannels(deleteFiles: Boolean = false) {
    val indices = _selectedChannelIndices.value.sorted()
    if (indices.isEmpty()) return
    // 删除前留列表快照：旧下标用于重排提醒
    val snapshot = _channels.value
    viewModelScope.launch {
        val result = repository.deleteChannels(indices, deleteFiles)
        result.fold(
            onSuccess = { r ->
                reanchorRemindersAfterChannelDelete(snapshot, indices)
                exitSelection()
                val hint = localDeleteFileHint(r.filesDeleted, r.filesSkipped, deleteFiles)
                showOsd("已删除", listOf("删除 ${r.deleted} 个本地频道", hint).filter { it.isNotBlank() }
                    .joinToString("，"))
                loadChannels()
            },
            onFailure = { e ->
                showOsd("删除失败", e.message ?: "")
            }
        )
    }
}

internal fun AppViewModel.restoreLastChannel(autoPlayFirstFallback: Boolean) {
    if (_currentIdx.value >= 0) {
        // 已经在播放（可能被其他逻辑触发），不重复恢复
        return
    }
    // 刚通过 ACTION_VIEW/本地文件入口发起过播放：外部请求优先，
    // 否则冷启动时这里会抢先把上次频道 loadfile，把用户点开的文件顶掉。
    val externalAt = externalMediaOpenedAt
    if (externalAt > 0 && android.os.SystemClock.elapsedRealtime() - externalAt < 20_000L) {
        Log.i(
            AppViewModel.TAG,
            "restoreLastChannel: external local media opened ${
                android.os.SystemClock.elapsedRealtime() - externalAt
            }ms ago, skip restore"
        )
        return
    }
    // 外部标志文件：如果存在则跳过自动播放（用于测试/调试）
    try {
        val app = getApplication<Application>()
        val flags = listOf(
            // 新布局：<root>/data/skip_auto_resume（共享或私有目录）
            java.io.File(com.iptv.scanner.editor.pro.data.AppStorage.dataDir(app), "skip_auto_resume"),
            // 旧版路径，保留兼容
            java.io.File(
                android.os.Environment.getExternalStorageDirectory(),
                "Android/data/com.iptv.scanner.editor.pro/files/ISEP/skip_auto_resume"
            )
        )
        if (flags.any { it.exists() }) {
            Log.i(AppViewModel.TAG, "restoreLastChannel: skip_auto_resume flag file exists, skipping")
            return
        }
    } catch (e: Exception) {
        // 忽略文件检查错误
    }
    val channels = _channels.value
    if (channels.isEmpty()) return

    // 启动自动续播关闭：竖屏停留首页，不自动播放（由用户自行选台）。
    // 横屏/TV 没有独立首页，关闭续播仍要回退播放第一个频道，否则启动即黑屏，
    // 只能看到「按 OK 打开频道列表」的提示。
    val autoResume = userPrefs.isAutoResumeOnStart()
    if (!autoResume && !autoPlayFirstFallback) {
        Log.i(AppViewModel.TAG, "restoreLastChannel: auto resume disabled, skip startup autoplay")
        return
    }

    // 开启了自动续播且能找到上次频道 → 恢复上次频道
    val lastUrl = if (autoResume) userPrefs.getLastChannelUrl() else ""
    if (lastUrl.isNotEmpty()) {
        val lastIdx = channels.indexOfFirst { it.url == lastUrl }
        if (lastIdx >= 0) {
            Log.i(AppViewModel.TAG, "restoreLastChannel: restoring '$lastUrl' at idx=$lastIdx")
            // 恢复的频道可能属于另一页签（订阅为空、上次播放的是本地频道等），
            // 先切到该频道实际所属的页签，保证列表里能看到并高亮
            val targetTab = if (channels[lastIdx].source.isEmpty()) ListSourceTab.LOCAL else ListSourceTab.SUBSCRIPTION
            if (_listSourceTab.value != targetTab) {
                Log.i(AppViewModel.TAG, "restoreLastChannel: switch list tab to ${targetTab.name}")
                _listSourceTab.value = targetTab
            }
            playChannel(lastIdx, silent = true)
            // 横屏（TV 风格）：后台恢复播放但停留在首页（Mini 播放条可见），由用户点击进入播放页
            // TV 无独立首页：直接进入全屏播放
            if (autoPlayFirstFallback && _uiMode.value != UiMode.TV) _showHome.value = true
            return
        }
        Log.i(AppViewModel.TAG, "restoreLastChannel: last URL '$lastUrl' not found in ${channels.size} channels, playing first")
    }
    // 无上次频道（或未开启续播）：仅横屏（TV 风格）默认播放第一个频道，
    // 避免黑屏等待；竖屏停留在频道列表首页，由用户自行选台进入播放页
    // （playChannel 会将 showHome 置 false，竖屏自动播放会直接跳进播放页，体验突兀）
    if (!autoPlayFirstFallback) {
        Log.i(AppViewModel.TAG, "restoreLastChannel: portrait startup, skip auto-play fallback")
        return
    }
    playChannel(0, silent = true)
    // 横屏（TV 风格）：后台播放但停留在首页（Mini 播放条可见），由用户点击进入播放页
    // TV 无独立首页：直接进入全屏播放
    if (_uiMode.value != UiMode.TV) _showHome.value = true
}

internal fun AppViewModel.loadUserPrefs() {
    _favorites.value = userPrefs.getFavorites()
    _history.value = userPrefs.getHistory()
    _queue.value = userPrefs.getQueue()
    _reminders.value = userPrefs.getReminders()
    _resumeList.value = userPrefs.getResumeList()
    _allBookmarks.value = userPrefs.getAllBookmarks()
    // 频道列表若已就绪则按 URL 重锚定（loadChannels 与本函数异步竞态，
    // 两个方向都要兜底保证最终一致）
    reanchorUserListsToChannels()
    convergeFavoritesWithPython()
    // 启动提醒定时检查（与 PC 端 QTimer 10 秒间隔对齐）
    startReminderCheck()
    // 启动续播位置自动保存（10 秒间隔，与 Web 端 autoSaveResume 对齐）
    startResumeAutoSave()
    // 音乐队列（顺序/随机序/当前位置）冷启动重建 + 周期性保存
    startMusicQueuePersistence()
}

internal fun AppViewModel.setChannelsTab(tab: ChannelTab) {
    _channelsTab.value = tab
    _selectedGroup.value = ""  // 切换 tab 时重置分组筛选
}

internal fun AppViewModel.setSearchQuery(query: String) {
    _searchQuery.value = query
}

internal fun AppViewModel.setSelectedGroup(group: String) {
    _selectedGroup.value = group
}

internal fun AppViewModel.getFilteredChannels(): List<Pair<IptvChannel, Int>> {
    val all = _channels.value
    val query = _searchQuery.value.lowercase()
    val group = _selectedGroup.value
    val tab = _channelsTab.value

    val filtered: List<Pair<IptvChannel, Int>> = when (tab) {
        ChannelTab.SUB -> all.mapIndexed { idx, c -> c to idx }
        ChannelTab.LOCAL -> all.mapIndexed { idx, c -> c to idx }
            .filter { (c, _) -> c.source.isEmpty() || ProgressHelper.isLocalFile(c.url) }
        ChannelTab.FAV -> all.mapIndexed { idx, c -> c to idx }
            .filter { (c, idx) -> _favorites.value.contains(idx) }
        ChannelTab.HIST -> _history.value.mapNotNull { idx ->
            all.getOrNull(idx)?.let { it to idx }
        }
    }

    return filtered.filter { (c, _) ->
        // 分组筛选（仅 SUB/LOCAL tab 应用）
        val groupMatch = tab != ChannelTab.SUB && tab != ChannelTab.LOCAL ||
                group.isEmpty() || c.group == group
        // 搜索筛选
        val searchMatch = query.isEmpty() ||
                c.name.lowercase().contains(query) ||
                c.group.lowercase().contains(query)
        groupMatch && searchMatch
    }
}

/** 换台来源：决定是否重置换台内的已试线路与连续失败计数 */
internal enum class SwitchOrigin {
    /** 用户主动换台（含列表点击、上下键、数字选台） */
    USER,
    /** 系统自动切到同名备用线路 / 更低分辨率线路 */
    FAILOVER,
    /** 断流后原地重连同一地址 */
    RECONNECT,
}

internal fun AppViewModel.playChannel(
    idx: Int,
    silent: Boolean = false,
    origin: SwitchOrigin = SwitchOrigin.USER,
    lineUrl: String? = null,
) {
    // 核心已废弃：loadfile 必被拒绝，任何自动换台/超时换源都会变成 15s/台无限轮台
    if (blockPlaybackIfCoreDead("playChannel")) return
    val channel = _channels.value.getOrNull(idx) ?: return
    // 多线路频道换线时只换地址，频道身份（idx/名称/节目单）不变
    val playUrl = lineUrl ?: channel.url
    // 本地条目先做一次廉价校验：失效条目不进播放器，也不再触发 Media3/mpv 的空内容断言
    if (isLocalMediaUrl(playUrl)) {
        if (isLocalMediaInvalid(playUrl)) {
            Log.w(AppViewModel.TAG, "playChannel: local media invalid, abort: $playUrl")
            showOsd("无法播放", LOCAL_MEDIA_INVALID_HINT)
            toastLocalMediaInvalid()
            return
        }
        if (!canOpenLocalMediaSync(playUrl)) {
            Log.w(AppViewModel.TAG, "playChannel: local file missing, abort: $playUrl")
            markLocalMediaInvalid(playUrl, true)
            showOsd("无法播放", LOCAL_MEDIA_INVALID_HINT)
            toastLocalMediaInvalid()
            return
        }
    }
    if (currentPlaybackUrl == playUrl && mpv.fileLoaded.value && _currentIdx.value == idx) {
        // 相同频道已在播：不重复起播，但要离开首页进入播放页
        // （此前直接 return 导致横屏首页点击正在播的频道时只停留在 Mini 播放条，
        //   与「点击频道应进入分屏播放页」的预期不符）
        Log.i(AppViewModel.TAG, "playChannel: same URL already playing, leave home only")
        // 从外部（首页列表/收藏/搜索）点频道进入播放页：下半部分页签回到「频道」。
        // 播放页内换台时 showHome 已是 false，不会走到这里，手动切到节目后换台不被拉回。
        if (_showHome.value) resetPlayerPanelTabForEntry()
        _showHome.value = false
        return
    }
    // 换台前先把正在播的本地文件位置落盘：换台后 URL 就变了，
    // 自动保存（10 秒一次）不会再写这条记录，最多会丢掉最后 10 秒的进度
    if (currentPlaybackUrl.isNotEmpty() && currentPlaybackUrl != playUrl) {
        runCatching { autoSaveResume() }
    }
    // 用户主动换台或切到另一个频道号时，重连预算属于上一条流，必须清空；
    // 同一频道的换线与原地重连保留预算，避免在线路之间无限循环。
    val channelChanged = idx != _currentIdx.value
    if (origin == SwitchOrigin.USER || channelChanged) {
        attemptedUrlsThisSwitch.clear()
        autoFailoverCount = 0
        lastAutoFailoverAtMs = 0L
        StreamGuardBridge.reset()
    }
    attemptedUrlsThisSwitch.add(playUrl)
    // 代次自增：在途的超时看门狗 / 延迟回调据此判定自己是否已过期
    val generation = ++playAttemptGeneration
    // 新一次加载：连续健康计时从零开始，失败恢复（RecoveryPolicy 影子）按新的预算走
    lastHealthyAtMs = 0L
    stopBufferWatch()
    cancelTvSeekHold()
    Log.i(
        AppViewModel.TAG,
        "playChannel: ${channel.name} ($playUrl${channel.lineLabel().let { if (it.isEmpty()) "" else " 线路 $it" }}) " +
            "origin=$origin gen=$generation"
    )
    com.iptv.scanner.editor.pro.mpv.SwitchPerf.markRequest(channel.name, playUrl)

    val oldIdx = _currentIdx.value
    if (oldIdx != idx) {
        // 旧频道的节目单请求（含 3 秒后的重试）随换台作废：快速连切时它们会一起
        // 压在 Python 桥与主线程上，越切越卡
        cancelEpgFetch(oldIdx)
        // 切台瞬间把节目区切到"查询中/暂无节目"的中间态：新频道的节目要等 loadfile
        // 完成后 fetchEpgForCurrent 才取，期间若保留上一个频道的 _currentEpg，
        // EPG 未匹配的台会一直显示别人的节目。缓存命中则直接填充，避免多闪一次空白；
        // 已知没有节目单的台也不必再摆出「正在加载」。
        val cachedPrograms = epgCache[idx]
        val knownEmpty = isEpgKnownEmpty(idx)
        _currentEpg.value = cachedPrograms?.let { trimEpgNearNow(it) } ?: emptyList()
        _currentEpgMeta.value = if (cachedPrograms != null || knownEmpty) {
            epgMetaCache[idx] ?: com.iptv.scanner.editor.pro.data.EpgMatchMeta()
        } else {
            null
        }
        _epgLoading.value = cachedPrograms == null && !knownEmpty
    }
    val displayName = channelDisplayName(channel, duplicateChannelNames(_channels.value))
    _channelDisplayInfo.value = ChannelDisplayInfo(
        // 与频道列表同口径：同名多路流补分辨率后缀，OSD/控制栏/分屏标题不再显示同一个名字
        // 新频道还没有出首帧：标题先标记「加载中」，首帧到达后恢复真实名称（不销毁页面）
        name = "$displayName（加载中）",
        logo = channel.logo, group = channel.group, idx = idx,
        isLocal = channel.source.isEmpty() || ProgressHelper.isLocalFile(playUrl)
    )
    _currentIdx.value = idx
    _playbackState.value = PlaybackState(mode = PlayMode.LIVE)
    // 从外部（首页列表/收藏/搜索/TV 菜单）点频道进入播放页：下半部分页签回到「频道」；
    // 播放页内换台时 showHome 已是 false，页签保持用户手动选择的那一个。
    if (_showHome.value) resetPlayerPanelTabForEntry()
    _showHome.value = false
    updateCurrentPlaybackUrl(playUrl)
    // content:// 本地音频常常没有扩展名：按分组名兜底保持音频路由，
    // 否则从列表重播时会掉进视频页面、音乐会话也拿不到这一首
    if (channel.group == LOCAL_MUSIC_GROUP) markAudioPlayback()
    currentPlaybackName = channel.name
    currentIsLocalFile = false

    // 切台时显示频道号（右上角，3秒自动隐藏）
    _channelNumDisplay.value = String.format("%03d", idx + 1)
    channelNumHideJob?.cancel()
    channelNumHideJob = viewModelScope.launch {
        delay(3_000L)
        _channelNumDisplay.value = ""
    }

    fileErrorSwitchJob?.cancel()
    fileErrorSwitchJob = null
    // 断线重连保留连续失败计数，第 3 次失败后才升级到备用线路；其余来源重新计数
    if (origin != SwitchOrigin.RECONNECT) consecutiveTimeoutCount = 0

    uiUpdateJob?.cancel()
    uiUpdateJob = viewModelScope.launch(kotlinx.coroutines.Dispatchers.IO) {
        // FCC 通知必须在 loadfile 之前发送：
        // 直连组播（rtp://、udp://）时 mpv 自己建组播会话，先发 JOIN 让代理预加入组播，
        // mpv 连接时流已就绪，实现秒开换台。
        // 代理形态（http(s)://代理/rtp/...?fcc=）不在这里发通知：组播与 FCC 都由代理完成，
        // 本机再发 LEAVE/JOIN 帮不上忙（见 FccHelper.FccPlan.proxyOwned）。
        fccService.onChannelChange(playUrl)
        com.iptv.scanner.editor.pro.mpv.SwitchPerf.markFccJoined()
        // 先应用频道专属设置（vo/hwdec），避免 loadfile 后再重建 VO 触发二次 loadfile。
        // 换台期间抑制 setVoAndHwdec 对旧 URL 的重载：否则会把旧流重新 loadfile，
        // 与「先 JOIN 新组播、再加载新 URL」的 FCC 时序冲突（L6）。
        (_player.value as? MpvController)?.suppressVoReloadOnSwitch()
        // 换台时给硬解一次恢复机会：旧实现里会话级软解降级一旦触发就永不恢复，
        // 用户看到的是“换台后一直卡、改回硬解也没用”。
        (_player.value as? MpvController)?.retryHardwareDecodeIfDegraded("channel switch")
        applyChannelSettingsIfNeeded(idx)
        com.iptv.scanner.editor.pro.mpv.SwitchPerf.markBeforeLoad(
            userPrefs.getVo(), userPrefs.getHwdec()
        )
        // 新一次换台重新获得一次完整探测预算：4K↔1080 反复切回同一个 URL 时，
        // 不能因为第一轮已经重探过就永久失去“探测失败自动重探”的机会
        (_player.value as? MpvController)?.resetProbeBudgetForSwitch()
        // 本地条目二次确认（content:// 的授权可能在列表加载后被撤销）；
        // 失效时不再向播放器 loadfile，避免几轮无效重连后静默跳台
        if (!ensureLocalMediaPlayable(playUrl)) {
            Log.w(AppViewModel.TAG, "playChannel: local media not readable, abort load: $playUrl")
            withContext(kotlinx.coroutines.Dispatchers.Main) {
                showOsd("无法播放", LOCAL_MEDIA_INVALID_HINT)
            }
            return@launch
        }
        mpv.playFile(playUrl)
        (_player.value as? MpvController)?.releaseVoReloadSuppression()
        // 超时换源必须在等待加载前启动：加载成功后定时器到点检查
        // fileLoaded 为 true 自动空转；卡死时才能触发换源
        startTimeoutSwitchSource(idx, generation)
        mpv.fileLoaded.first { it }
        // 代次已过期说明用户又换了台：这次加载的后续副作用全部丢弃（第 27 条）
        if (generation != playAttemptGeneration) {
            Log.i(AppViewModel.TAG, "playChannel: stale callbacks dropped (gen=$generation -> $playAttemptGeneration)")
            return@launch
        }
        // 首帧已出：把标题从「加载中」恢复成真实名称，并开始持续缓冲观测
        StreamGuardBridge.noteSuccess()
        lastHealthyAtMs = android.os.SystemClock.elapsedRealtime()
        withContext(kotlinx.coroutines.Dispatchers.Main) {
            _channelDisplayInfo.value = _channelDisplayInfo.value.copy(name = displayName)
        }
        startBufferWatch(idx, generation)

        if (!silent && !_landscapeSidebarVisible.value) {
            withContext(kotlinx.coroutines.Dispatchers.Main) {
                closeAllPanelsExceptSidebar()
            }
        }
        if (!silent) {
            withContext(kotlinx.coroutines.Dispatchers.Main) {
                if (uiMode.value.isTV) showControlsAutoHide()
            }
        }

        if (userPrefs.isPerChannelPlayerSettings() && oldIdx >= 0 && oldIdx != idx) {
            autoSaveCurrentSettingsToChannel(oldIdx)
        }
        refreshCurrentBookmarks()

        loadPlaybackSettingsFromStore(playUrl)
        userPrefs.addToHistory(idx)
        // 双写 URL 版本：订阅重载后按 URL 重锚定，idx 漂移不会错位
        userPrefs.addToHistoryUrl(playUrl)
        _history.value = userPrefs.getHistory()
        userPrefs.setLastChannelUrl(playUrl)
        fetchEpgForCurrent()
        prefetchAdjacentChannels(idx)
        // TV 布局下不自动抓缩略图（既有设计：电视端没有卡片式频道墙，抓了也不会显示，
        // 反而在起播期抢 CPU）。保留行为，但要把跳过原因写进日志，否则现场无法区分
        // “没调用”和“调用了但没抓到”。
        if (uiMode.value != UiMode.TV) {
            captureChannelThumbnail()
        } else {
            Log.i(
                AppViewModel.TAG,
                "captureChannelThumbnail: 跳过，当前是 TV 布局 (uiMode=${uiMode.value})"
            )
            TraceLog.event(
                "thumb",
                "跳过抓帧：当前是 TV 布局 uiMode=${uiMode.value}",
                playUrl
            )
        }
    }
}

internal fun AppViewModel.startTimeoutSwitchSource(
    idx: Int,
    generation: Long = playAttemptGeneration,
) {
    timeoutSwitchJob?.cancel()
    timeoutSwitchJob = viewModelScope.launch {
        // 核心已废弃时不再排看门狗：15s 后必然「未 fileLoaded」→ nextChannel → 无限轮台
        if (blockPlaybackIfCoreDead("timeout-watchdog")) return@launch
        val configuredTimeout = userPrefs.getTimeoutMs()
        // 三类超时统一走共享解析：打开/首帧 = 超时换源档位，
        // probe/read 为设置在 python 侧解析，避免 Kotlin 再写一套阈值规则。
        val profile = withContext(Dispatchers.IO) {
            StreamGuardBridge.resolveTimeoutProfile(
                configuredTimeout / 1000.0,
                userPrefs.getProbeTimeoutMs() / 1000.0,
                userPrefs.getReadTimeoutMs() / 1000.0,
                configuredTimeout / 1000.0,
            )
        }
        // EXO 的 fileLoaded 在 STATE_READY（完成首段缓冲）才置位，冷启动常超过
        // MPV 秒开级别的配置超时（默认 5s）——直接套用会把正在正常缓冲的流
        // stop 并切台，表现为"停在第一帧不播放"。EXO 超时窗口加下限保护。
        val timeoutMs = if (_playerType.value == PlayerType.EXO) {
            maxOf((profile.openSec * 1000).toLong(), 20_000L)
        } else {
            (profile.openSec * 1000).toLong()
        }
        delay(timeoutMs)
        // 代次已过期（期间用户又换了台）：本看门狗作废，绝不能动新频道（第 27 条）
        if (generation != playAttemptGeneration) {
            Log.i(AppViewModel.TAG, "Timeout watchdog: stale gen=$generation -> $playAttemptGeneration, ignored")
            return@launch
        }
        // 超时后检查是否已加载
        if (!mpv.fileLoaded.value) {
            consecutiveTimeoutCount++
            Log.w(AppViewModel.TAG, "Timeout switch source: idx=$idx not loaded in ${timeoutMs}ms (consecutive=$consecutiveTimeoutCount)")
            TraceLog.warn(
                "playback",
                "打开超时（${timeoutMs}ms 未 fileLoaded）idx=$idx consecutive=$consecutiveTimeoutCount " +
                    "player=${_playerType.value}",
                currentPlaybackUrl
            )
            // 影子运行：只记录策略结论，下面的真实恢复流程保持原样
            shadowRecovery(
                reason = "timeout",
                generation = generation,
                httpStatus = null,
                attempt = consecutiveTimeoutCount,
                backupAvailable = sameNameBackupChannels(idx, preferLower = false).isNotEmpty(),
            )

            // 关键修复：连续超时 >= 1 次时，stop 命令已无法清除卡死的 demuxer，
            // 必须强制重建 mpv 核心才能恢复播放。
            // 场景：坏流的 demuxer 线程卡在网络读取上（如 TLS 握手失败），
            // stop 命令虽然被接受，但无法真正中断阻塞的 I/O 调用。
            // 后续 loadfile 命令在旧 demuxer 未释放时被发送，
            // 新流也无法加载——导致所有后续频道都无法播放。
            // forceRecreate() 通过 stop + playlist-clear 重置 mpv 内部状态（不终止核心），
            // 下次 playFile() 时 ensureInstanceAlive() 检测到 forceRecreatePending 标志后
            // 直接返回（核心仍存活，idle=yes 保证不会自动 shutdown）。
            // 第 4 条：同频道还有备用线路时先换线——不停播放器、不重建核心，
            // 旧画面保留到新线路首帧（第 16 条：不黑屏、不跳页）
            if (idx >= 0 && tryPlaybackFailover(idx, generation, "timeout", preferLower = false)) {
                return@launch
            }

            if (consecutiveTimeoutCount >= 1 && _playerType.value == PlayerType.MPV) {
                Log.w(AppViewModel.TAG, "Timeout switch: forcing mpv state reset (consecutive=$consecutiveTimeoutCount)")
                mpvSingleton.forceRecreate()
                mpvSingleton.markNeedPreStop()
                delay(500)
            } else {
                mpv.stop()
            }

            // 连续超时保护：如果连续多次超时换源（超过频道总数的 1/3，最多 10 次），
            // 说明可能是网络故障或播放器核心问题，停止自动换源避免死循环。
            // 用户可以手动切台或切换播放器内核来恢复。
            val maxConsecutive = minOf(10, maxOf(3, _channels.value.size / 3))
            if (consecutiveTimeoutCount > maxConsecutive) {
                Log.w(AppViewModel.TAG, "Timeout switch source: stopped after $consecutiveTimeoutCount consecutive timeouts")
                TraceLog.warn("playback", "自动换源已停止：连续 $consecutiveTimeoutCount 次超时（上限 $maxConsecutive）")
                showOsd("自动换源已停止", "连续 ${consecutiveTimeoutCount} 次超时，请检查网络或切换播放器内核")
                consecutiveTimeoutCount = 0
                return@launch
            }

            showOsd("超时换源", "当前源加载超时，自动切换")
            // 等待期间核心可能已经被判定废弃：这时换台只会继续轮
            if (blockPlaybackIfCoreDead("timeout-next")) return@launch
            nextChannel()
        }
    }
}

internal fun AppViewModel.startReconnect() {
    // 0=关闭：保持用户显式关闭重连的意图
    if (userPrefs.getReconnectDelayMs() <= 0) return
    if (_playbackState.value.mode != PlayMode.LIVE) return  // 仅直播重连
    // 核心已废弃：重连必然被拒，只会把「反复起播失败」再演一遍
    if (blockPlaybackIfCoreDead("reconnect")) return

    val decision = StreamGuardBridge.noteReconnect()
    if (decision != null && !decision.accepted) {
        if (decision.exhausted) {
            showOsd("重连已停止", "短时间内失败过多，请检查网络或切换线路")
            TraceLog.warn("playback", "重连已停止：短时间内失败次数超限")
        }
        return
    }
    val delayMs = decision?.delayMs?.takeIf { it > 0 } ?: userPrefs.getReconnectDelayMs()

    reconnectJob?.cancel()
    reconnectJob = viewModelScope.launch {
        Log.i(AppViewModel.TAG, "Reconnect in ${delayMs}ms (attempt=${decision?.attempt ?: 1})")
        TraceLog.warn("playback", "断线重连计划: ${delayMs}ms 后重试 attempt=${decision?.attempt ?: 1}")
        delay(delayMs)
        val url = currentPlaybackUrl
        if (url.isNotEmpty() && _playbackState.value.mode == PlayMode.LIVE) {
            Log.i(AppViewModel.TAG, "Reconnecting: $url")
            mpv.playFile(url)
            showOsd("正在重连...")
            // 重连成功也要重置退避阶梯，否则下一次断流直接跳到更长间隔
            val loaded = withTimeoutOrNull(15_000) { mpv.fileLoaded.first { it } }
            if (loaded == true) StreamGuardBridge.noteSuccess()
        }
    }
}

internal fun AppViewModel.setTimeoutSwitchSource(value: Int) {
    _timeoutSwitchSource.value = value
    userPrefs.setTimeoutSwitchSource(value)
}

internal fun AppViewModel.setReconnectIndex(value: Int) {
    _reconnectIndex.value = value
    userPrefs.setReconnectIndex(value)
}

internal fun AppViewModel.setProbeTimeoutIndex(value: Int) {
    _probeTimeoutIndex.value = value
    userPrefs.setProbeTimeoutIndex(value)
}

internal fun AppViewModel.setReadTimeoutIndex(value: Int) {
    _readTimeoutIndex.value = value
    userPrefs.setReadTimeoutIndex(value)
}

internal fun AppViewModel.speedUp() {
    val config = _speedConfig.value
    val newSpeed = config.speedUp(mpv.speed.value)
    mpv.setSpeed(newSpeed)
    showOsd("倍速 ${"%.2f".format(newSpeed)}x")
}

internal fun AppViewModel.speedDown() {
    val config = _speedConfig.value
    val newSpeed = config.speedDown(mpv.speed.value)
    mpv.setSpeed(newSpeed)
    showOsd("倍速 ${"%.2f".format(newSpeed)}x")
}

internal fun AppViewModel.speedReset() {
    mpv.setSpeed(1.0)
    showOsd("倍速 1.00x")
}

internal fun AppViewModel.setSpeedParams(params: String) {
    userPrefs.setSpeedParams(params)
    _speedConfig.value = userPrefs.getSpeedConfig()
}

internal fun AppViewModel.setEpgTimezoneOffset(value: Int) {
    _epgTimezoneOffset.value = value
    userPrefs.setEpgTimezoneOffset(value)
    // 清除 EPG 缓存，下次获取时使用新时区
    epgCache.clear()
    epgMetaCache.clear()
    clearEpgRequestState()
    _currentEpg.value = emptyList()
    _currentEpgMeta.value = null
    fetchEpgForCurrent()
}

internal fun AppViewModel.adjustEpgTimestamp(ts: Long): Long {
    val offsetHours = userPrefs.getEpgTimezoneOffsetHours()
    if (offsetHours == 0) return ts
    return ts + offsetHours * 3600_000L
}

internal fun AppViewModel.setEpgCacheSchedule(value: Int) {
    _epgCacheSchedule.value = value
    userPrefs.setEpgCacheSchedule(value)
}

internal fun AppViewModel.setScreenLock(enabled: Boolean) {
    _screenLock.value = enabled
    userPrefs.setScreenLock(enabled)
    // 对 MPV：通过 keep-open 属性控制
    if (_playerType.value == PlayerType.MPV) {
        mpvSingleton.setPropertyBoolean("keep-open", enabled)
    }
}

internal fun AppViewModel.toggleSplitMode() {
    _splitMode.value = !_splitMode.value
    userPrefs.setSplitMode(_splitMode.value)
    if (_splitMode.value) {
        // 开启分屏时关闭频道抽屉（分屏模式下频道列表始终可见）
        _channelsPanelOpen.value = false
    }
    showControlsAutoHide()
}

internal fun AppViewModel.setGroupMode(value: Int) {
    _groupMode.value = value
    userPrefs.setGroupMode(value)
}

internal fun AppViewModel.setBootStart(enabled: Boolean) {
    _bootStart.value = enabled
    userPrefs.setBootStart(enabled)
}

internal fun AppViewModel.setAutoResume(enabled: Boolean) {
    _autoResume.value = enabled
    userPrefs.setAutoResumeOnStart(enabled)
}

internal fun AppViewModel.inputChannelNumber(digit: Int) {
    val current = _channelNumberInput.value
    // 最多 4 位数
    val newInput = if (current.length >= 4) digit.toString() else current + digit.toString()
    _channelNumberInput.value = newInput
    showOsd("选台: $newInput")

    // 重启 2 秒超时定时器
    channelNumberJob?.cancel()
    channelNumberJob = viewModelScope.launch {
        delay(2000)
        commitChannelNumber()
    }
}

internal fun AppViewModel.commitChannelNumber(): Boolean {
    val input = _channelNumberInput.value
    if (input.isEmpty()) return false

    channelNumberJob?.cancel()
    _channelNumberInput.value = ""

    val targetNum = input.toIntOrNull() ?: return false
    if (targetNum <= 0) return false

    // 按"当前可见列表"定位：侧栏可能是 LOCAL 页签或某个分组过滤后的子集，
    // 用户看到的第 N 个就是这个子集里的第 N 个；此前直接查全量 _channels，
    // 会与列表显示的序号错位（看到的第 5 个 ≠ 按 5 切到的频道）。
    val visible = numberingChannelIndices()
    // 可见列表为空（例如 LOCAL 页签下没有任何本地频道）时退回全量，
    // 避免数字键在这种页签下完全失灵。
    val candidates = if (visible.isEmpty()) _channels.value.indices.toList() else visible

    val hit = ChannelNumberResolver.resolve(targetNum, candidates)
    if (hit != null) {
        Log.i(
            AppViewModel.TAG,
            "commitChannelNumber: n=$targetNum -> idx=${hit.channelIndex}" +
                " candidates=${hit.candidateCount} tab=${_channelsTab.value}" +
                " group=${_selectedGroup.value.ifEmpty { "*" }}" +
                " fallbackToAll=${visible.isEmpty()}"
        )
        playChannel(hit.channelIndex)
        return true
    }
    Log.i(
        AppViewModel.TAG,
        "commitChannelNumber: n=$targetNum out of range, candidates=${candidates.size}" +
            " tab=${_channelsTab.value} group=${_selectedGroup.value.ifEmpty { "*" }}"
    )
    showOsd("频道 $targetNum 不存在")
    return false
}

/**
 * 数字选台的编号范围：与统一面板/侧栏的可见列表口径一致
 * （LOCAL 页签只留本地文件与空 source 的频道，再按当前分组过滤）。
 */
internal fun AppViewModel.numberingChannelIndices(): List<Int> {
    val all = _channels.value
    val tabFiltered = if (_channelsTab.value == ChannelTab.LOCAL) {
        all.indices.filter { i ->
            val c = all[i]
            c.source.isEmpty() || ProgressHelper.isLocalFile(c.url)
        }
    } else {
        all.indices.toList()
    }
    val group = _selectedGroup.value
    return if (group.isEmpty()) tabFiltered else tabFiltered.filter { all[it].group == group }
}

internal fun AppViewModel.prefetchAdjacentChannels(currentIdx: Int) {
    val channels = _channels.value
    if (channels.size <= 1) return

    val adjacentUrls = mutableListOf<String>()
    for (delta in intArrayOf(1, -1)) {
        val adjIdx = currentIdx + delta
        if (adjIdx in channels.indices) {
            val url = channels[adjIdx].url
            if (url.isNotEmpty()) adjacentUrls.add(url)
        }
    }
    if (adjacentUrls.isEmpty()) return

    viewModelScope.launch(Dispatchers.IO) {
        for (url in adjacentUrls) {
            try {
                val host = extractHost(url) ?: continue
                // DNS 预解析：InetAddress.getByName 会缓存结果到系统 DNS 缓存
                java.net.InetAddress.getByName(host)
                Log.d(AppViewModel.TAG, "DNS prefetch: $host (from $url)")
            } catch (e: Exception) {
                // DNS 预解析失败不影响正常播放
                Log.d(AppViewModel.TAG, "DNS prefetch failed for $url: ${e.message}")
            }
        }
    }
}

internal fun AppViewModel.extractHost(url: String): String? {
    return try {
        val uri = android.net.Uri.parse(url)
        uri.host
    } catch (e: Exception) {
        null
    }
}

internal fun AppViewModel.applyChannelSettingsIfNeeded(idx: Int) {
    if (!userPrefs.isPerChannelPlayerSettings()) return
    val settings = userPrefs.getChannelSettings(idx) ?: return
    // 频道级 HLG 推断覆盖：null 表示跟随全局；旧值 off/strict 归到自动
    currentHlgInferOverride = settings.hlgInferMode
        ?.trim()?.lowercase()
        ?.takeIf { it.isNotEmpty() && it != "inherit" }
        ?.let { com.iptv.scanner.editor.pro.player.normalizeHlgInferMode(it) }

    // 1. 应用 vo/hwdec（会触发 mpv 重新加载，随后 playFile 加载新频道）
    settings.vo?.let { vo ->
        if (_currentVo.value != vo) setPlayerVo(vo)
    }
    settings.hwdec?.let { hwdec ->
        val actualHwdec = if (settings.vo == "mediacodec_embed") "mediacodec" else hwdec
        if (_currentHwdec.value != actualHwdec) setPlayerHwdec(actualHwdec, byUser = false)
    }

    // 2. 应用 HDR 模式（只更新状态，由 applyHdrOnFileLoaded 在文件加载后应用）
    settings.hdrMode?.let { modeName ->
        try {
            // 历史值 auto/scrgb 与 passthrough 等价
            val normalized = when (modeName.lowercase()) {
                "auto", "scrgb", "passthrough" -> "passthrough"
                "tonemap" -> "tonemap"
                else -> "disable"
            }
            val mode = HdrMode.valueOf(normalized.uppercase())
            if (_hdrMode.value != mode) {
                userPrefs.setHdrMode(normalized)
                _hdrMode.value = mode
            }
        } catch (e: Exception) {
            Log.w(AppViewModel.TAG, "applyChannelSettings: invalid hdrMode=$modeName")
        }
    }

    if (settings.vo != null || settings.hwdec != null || settings.hdrMode != null) {
        Log.i(AppViewModel.TAG, "applyChannelSettings: idx=$idx, settings=$settings")
    }
}

internal fun AppViewModel.autoSaveCurrentSettingsToChannel(idx: Int) {
    val settings = ChannelPlayerSettings(
        playerType = PlayerType.MPV.name,
        vo = _currentVo.value,
        hwdec = _currentHwdec.value,
        hdrMode = _hdrMode.value.name.lowercase(),
        hlgInferMode = currentHlgInferOverride
    )
    userPrefs.setChannelSettings(idx, settings)
    Log.i(AppViewModel.TAG, "autoSaveCurrentSettingsToChannel: idx=$idx, settings=$settings")

    // 同时保存到 PlaybackSettingsStore（按 URL 持久化，#24）
    savePlaybackSettingsToStore(idx)
}

internal fun AppViewModel.savePlaybackSettingsToStore(idx: Int) {
    val channel = _channels.value.getOrNull(idx) ?: return
    val url = channel.url.ifEmpty { return }
    val settings = mutableMapOf<String, String>()
    // 音轨
    val aid = mpv.getPropertyString("aid") ?: ""
    if (aid.isNotEmpty()) settings["aid"] = aid
    // 字幕轨
    val sid = mpv.getPropertyString("sid") ?: ""
    if (sid.isNotEmpty()) settings["sid"] = sid
    // 音量
    settings["volume"] = mpv.volume.value.toInt().toString()
    // 画面比例：UI 写的是 video-aspect-override（video-aspect 在新版 mpv 已废弃）
    val aspect = mpv.getPropertyString("video-aspect-override") ?: ""
    if (aspect.isNotEmpty()) settings["video-aspect-override"] = aspect
    // 翻转
    val flip = mpv.getPropertyString("vf") ?: ""
    if (flip.isNotEmpty()) settings["vf"] = flip
    // 旋转
    val rotate = mpv.getPropertyString("video-rotate") ?: ""
    if (rotate.isNotEmpty() && rotate != "0") settings["video-rotate"] = rotate
    // 倍速
    val speed = mpv.speed.value
    if (speed != 1.0) settings["speed"] = speed.toString()

    if (settings.isNotEmpty()) {
        viewModelScope.launch {
            val jsonStr = buildJsonObject {
                settings.forEach { (k, v) -> put(k, JsonPrimitive(v)) }
            }.toString()
            repository.savePlaybackSettings(url, jsonStr, channel.name)
            Log.d(AppViewModel.TAG, "savePlaybackSettingsToStore: url=$url, settings=$settings")
        }
    }
}

internal fun AppViewModel.loadPlaybackSettingsFromStore(url: String) {
    if (url.isEmpty()) return
    viewModelScope.launch {
        val result = repository.loadPlaybackSettings(url)
        result.onSuccess { resp ->
            val settings = resp.settings
            if (settings.isEmpty()) return@onSuccess
            Log.d(AppViewModel.TAG, "loadPlaybackSettingsFromStore: url=$url, settings=$settings")
            // 等待文件加载后再应用轨道设置
            settings["aid"]?.let { aid ->
                if (aid.isNotEmpty()) {
                    kotlinx.coroutines.delay(500)
                    mpv.setPropertyString("aid", aid)
                }
            }
            settings["sid"]?.let { sid ->
                if (sid.isNotEmpty()) {
                    kotlinx.coroutines.delay(500)
                    mpv.setPropertyString("sid", sid)
                }
            }
            settings["volume"]?.toIntOrNull()?.let { vol ->
                mpv.setVolume(vol)
            }
            settings["video-aspect-override"]?.let { aspect ->
                if (aspect.isNotEmpty()) mpv.setPropertyString("video-aspect-override", aspect)
            }
            settings["video-rotate"]?.toIntOrNull()?.let { rotate ->
                if (rotate != 0) mpv.setPropertyString("video-rotate", rotate.toString())
            }
            settings["speed"]?.toDoubleOrNull()?.let { speed ->
                if (speed != 1.0) mpv.setSpeed(speed)
            }
        }.onFailure { e ->
            Log.w(AppViewModel.TAG, "loadPlaybackSettingsFromStore failed: ${e.message}")
        }
    }
}

internal fun AppViewModel.clearChannelSettings(idx: Int) {
    userPrefs.removeChannelSettings(idx)
    showOsd("频道设置", "已清除该频道的专属设置")
    Log.i(AppViewModel.TAG, "clearChannelSettings: idx=$idx")
}

internal fun AppViewModel.hasChannelSettings(idx: Int): Boolean = userPrefs.getChannelSettings(idx) != null

/** 频道记忆开关 */
internal val AppViewModel.perChannelSettingsEnabled: StateFlow<Boolean>
    get() = _perChannelSettingsEnabled.asStateFlow()

internal fun AppViewModel.setPerChannelSettingsEnabled(enabled: Boolean) {
    userPrefs.setPerChannelPlayerSettings(enabled)
    _perChannelSettingsEnabled.value = enabled
    showOsd("频道记忆", if (enabled) "已开启 — 每个频道将记忆各自的播放器设置" else "已关闭 — 所有频道使用全局设置")
}

internal fun AppViewModel.enterMultiView(layout: MultiViewLayout = MultiViewLayout.DUAL) {
    if (_multiViewState.value.active) {
        switchMultiViewLayout(layout)
        return
    }
    val primaryIdx = _currentIdx.value
    val primaryName = currentChannel.value?.name ?: ""
    if (primaryIdx < 0) {
        showOsd("多画面", "请先选择一个频道")
        return
    }
    // 记录进入前的 mpv 静音状态：进入后声音归主画面（必须解除静音，否则 UI 显示有声但实际无声），退出时还原
    mpvMutedBeforeMultiView = _player.value.muted.value
    _multiViewState.value = MultiViewState.create(layout, primaryIdx, primaryName)
    applyMultiViewAudio()
    closeAllPanels()
    // 隐藏控制层，让多画面网格完整可见（用户按 CENTER 可重新显示控制层）
    hideControls()
    showOsd("多画面", "已进入${layout.displayName}模式")
}

internal fun AppViewModel.exitMultiView() {
    if (!_multiViewState.value.active) return
    releaseAllSubPlayers()
    _multiViewState.value = MultiViewState()
    _subPlayerStates.value = emptyMap()
    // 还原进入前的 mpv 静音状态：多画面里可能把声音固定到副画面而静音了主画面
    val restoreMute = mpvMutedBeforeMultiView
    mpvMutedBeforeMultiView = null
    if (restoreMute != null) {
        try {
            _player.value.setMute(restoreMute)
        } catch (e: Throwable) {
            Log.w(AppViewModel.TAG, "exitMultiView: restore mute failed: ${e.message}")
        }
    }
    // 退出多画面后显示控制层（自动隐藏），让用户看到操作选项
    showControlsAutoHide()
    showOsd("多画面", "已退出多画面模式")
}

internal fun AppViewModel.switchMultiViewLayout(layout: MultiViewLayout) {
    val current = _multiViewState.value
    if (!current.active || current.layout == layout) return
    // 缩小布局时，释放超出范围的副画面播放器
    if (layout.count < current.layout.count) {
        for (i in layout.count until current.layout.count) {
            releaseSubPlayer(i)
        }
    }
    val newViewports = (0 until layout.count).map { i ->
        current.viewports.getOrNull(i) ?: MultiViewport(index = i)
    }
    _multiViewState.value = current.copy(
        layout = layout,
        viewports = newViewports,
        focusedIndex = current.focusedIndex.coerceIn(0, layout.count - 1),
        // 锁定视口被裁掉时回到跟随焦点
        audioPinnedIndex = current.audioPinnedIndex?.takeIf { it < layout.count }
    )
    applyMultiViewAudio()
    showOsd("多画面", "已切换到${layout.displayName}")
}

internal fun AppViewModel.addChannelToMultiView(channelIdx: Int): Int {
    val state = _multiViewState.value
    if (!state.active) return -1
    val channel = _channels.value.getOrNull(channelIdx) ?: return -1

    val focused = state.focusedViewport
    val targetViewport = if (focused != null && !focused.isPrimary) {
        focused
    } else {
        state.firstEmptyViewport ?: run {
            showOsd("多画面", "画面已满，请先关闭一个画面")
            return -1
        }
    }
    val targetIdx = targetViewport.index

    // 主画面的频道切换走 playChannel
    if (targetIdx == 0) {
        playChannel(channelIdx)
        return 0
    }

    // 副画面：创建/复用 SubPlayer 并播放
    try {
        // 副画面基于 ExoPlayer，不支持 udp/rtp 组播源（主画面的 mpv 才支持）；
        // 提前拦截给出明确提示，而不是让用户看到无解释的"播放错误"
        val scheme = channel.url.trim().lowercase().substringBefore("://")
        if (scheme in setOf("udp", "rtp", "igmp")) {
            showOsd("多画面", "副画面不支持组播源(udp/rtp)，请用 http/https 频道")
            Log.w(AppViewModel.TAG, "addChannelToMultiView: multicast url rejected: ${channel.url}")
            return -1
        }
        val subPlayer = getOrCreateSubPlayer(targetIdx)
        Log.i(AppViewModel.TAG, "addChannelToMultiView: targetIdx=$targetIdx, subPlayer=${subPlayer.hashCode()}, exoPlayer=${subPlayer.getExoPlayer()?.hashCode()}")
        subPlayer.play(channel.url)

        // 更新 _subPlayerStates 触发 Compose 重组（让 SubViewportContent 重新获取 SubPlayer）
        _subPlayerStates.value = _subPlayerStates.value.toMutableMap().apply {
            put(targetIdx, subPlayer.state.value)
        }

        // 更新视口状态。静音状态不能直接写死：该格可能正是音频归属视口，
        // 且复用的 SubPlayer 可能仍处于上一频道的非静音音量，统一交给 applyMultiViewAudio 同步
        _multiViewState.value = state.copy(
            viewports = state.viewports.map {
                if (it.index == targetIdx) it.copy(
                    channelIdx = channelIdx,
                    channelName = channel.name
                ) else it
            }
        )
        applyMultiViewAudio()
        showOsd("多画面", "${channel.name} → 画面 ${targetIdx + 1}")

        return targetIdx
    } catch (e: Throwable) {
        Log.e(AppViewModel.TAG, "addChannelToMultiView: failed to play on viewport $targetIdx", e)
        showOsd("多画面", "副画面播放失败: ${e.message}")
        return -1
    }
}

/**
 * 把多画面的声音归属同步到播放器：归属视口取消静音，其余视口静音。
 *
 * 只改音量，不停播、不重建播放器；没有频道的视口不创建播放器。
 */
internal fun AppViewModel.applyMultiViewAudio(state: MultiViewState = _multiViewState.value) {
    if (!state.active) return
    val owner = state.audioOwnerIndex
    // 同步 UI 静音标记，保证喇叭图标与实际出声一致
    val synced = state.viewports.map { vp ->
        val shouldMute = vp.index != owner
        if (vp.isMuted == shouldMute) vp else vp.copy(isMuted = shouldMute)
    }
    if (synced != state.viewports) {
        _multiViewState.value = state.copy(viewports = synced)
    }
    synced.forEach { vp ->
        try {
            if (vp.index == 0) {
                _player.value.setMute(vp.isMuted)
            } else {
                subPlayers[vp.index]?.setMuted(vp.isMuted)
            }
        } catch (e: Throwable) {
            Log.w(AppViewModel.TAG, "applyMultiViewAudio: viewport=${vp.index}, failed: ${e.message}")
        }
    }
}

/**
 * 每格喇叭按钮：把声音切到该格并固定；对当前音频归属格再点一次则恢复跟随焦点。
 */
internal fun AppViewModel.toggleMultiViewMute(viewportIndex: Int) {
    val state = _multiViewState.value
    if (!state.active) return
    val viewport = state.viewports.getOrNull(viewportIndex) ?: return
    if (viewport.isEmpty) return  // 空画面无需静音

    val newPin = if (state.audioPinnedIndex == viewportIndex) null else viewportIndex
    _multiViewState.value = state.copy(audioPinnedIndex = newPin)
    applyMultiViewAudio()

    Log.i(AppViewModel.TAG, "toggleMultiViewMute: viewport=$viewportIndex, pinned=$newPin")
    showOsd(
        "多画面",
        if (newPin == null) "声音跟随焦点"
        else "声音固定到画面 ${viewportIndex + 1}"
    )
}

/**
 * 遥控器可达的音频开关：未固定时把声音固定到当前焦点格；已固定时恢复跟随焦点。
 */
internal fun AppViewModel.toggleMultiViewAudioPin() {
    val state = _multiViewState.value
    if (!state.active) return
    val newPin = if (state.audioPinnedIndex != null) null else state.focusedIndex
    _multiViewState.value = state.copy(audioPinnedIndex = newPin)
    applyMultiViewAudio()
    Log.i(AppViewModel.TAG, "toggleMultiViewAudioPin: pinned=$newPin, focus=${state.focusedIndex}")
    showOsd(
        "多画面",
        if (newPin == null) "声音跟随焦点"
        else "声音固定到画面 ${newPin + 1}"
    )
}

internal fun AppViewModel.removeFromMultiView(viewportIndex: Int) {
    val state = _multiViewState.value
    if (!state.active || viewportIndex == 0) return
    // 释放对应副画面播放器
    releaseSubPlayer(viewportIndex)
    val newViewports = state.viewports.map { vp ->
        if (vp.index == viewportIndex) MultiViewport(index = viewportIndex) else vp
    }
    _multiViewState.value = state.copy(
        viewports = newViewports,
        // 关闭的是焦点格/锁定格时回到主画面，避免声音归属指向空画面导致全部静音
        focusedIndex = if (state.focusedIndex == viewportIndex) 0 else state.focusedIndex,
        audioPinnedIndex = state.audioPinnedIndex?.takeIf { it != viewportIndex }
    )
    applyMultiViewAudio()
}

internal fun AppViewModel.getSubPlayer(viewportIndex: Int): SubPlayer? {
    return subPlayers[viewportIndex]
}

internal fun AppViewModel.getOrCreateSubPlayer(viewportIndex: Int): SubPlayer {
    val existing = subPlayers[viewportIndex]
    Log.i(AppViewModel.TAG, "getOrCreateSubPlayer: viewportIndex=$viewportIndex, existing=${existing != null}, currentCount=${subPlayers.size}, keys=${subPlayers.keys}")
    return subPlayers.getOrPut(viewportIndex) {
        val app = getApplication<Application>()
        Log.i(AppViewModel.TAG, "getOrCreateSubPlayer: creating NEW SubPlayer for viewportIndex=$viewportIndex")
        SubPlayer(app).also { it.init() }
    }
}

internal fun AppViewModel.releaseSubPlayer(viewportIndex: Int) {
    subPlayers.remove(viewportIndex)?.release()
    _subPlayerStates.value = _subPlayerStates.value.toMutableMap().apply { remove(viewportIndex) }
}

internal fun AppViewModel.releaseAllSubPlayers() {
    subPlayers.values.forEach { it.release() }
    subPlayers.clear()
}

internal fun AppViewModel.setFocusedViewport(viewportIndex: Int) {
    val state = _multiViewState.value
    if (!state.active) return
    if (viewportIndex !in state.viewports.indices) return
    if (state.focusedIndex == viewportIndex) return
    _multiViewState.value = state.copy(focusedIndex = viewportIndex)
    // 未锁定时声音跟随焦点；已锁定时焦点移动不改声音
    if (state.audioPinnedIndex == null) applyMultiViewAudio()
}



internal fun AppViewModel.setDeinterlace(value: String) {
if (_currentDeinterlace.value == value) return
userPrefs.setDeinterlace(value)
_currentDeinterlace.value = value
(_player.value as? MpvController)?.setDeinterlace(value)
showOsd("播放器设置", "反交错: ${if (value == "auto") "自动" else "关闭"}")
}


internal fun AppViewModel.hideControls() {
        _controlsVisible.value = false
        _controlsPinned.value = false
        _tvProgressOnly.value = false
        tvControlsAutoHideJob?.cancel()
    }


internal fun AppViewModel.mpvGetPath(): String {
return if (mpvSingleton == _player.value) mpvSingleton.getPath() else ""
}

/**
 * 当前帧号（estimated-frame-number）；读不到返回 -1。
 *
 * 旋转兜底用它判断「是否还在出帧」：宽高在换 Surface 期间一直是上一条流的值，
 * 拿它当判据既不会触发兜底、也分不清「没画面」与「还没读到尺寸」。
 */
internal suspend fun AppViewModel.mpvFrameNumber(timeoutMs: Long = 400): Int {
    val controller = mpvSingleton
    if (controller != _player.value) return -1
    val deferred = kotlinx.coroutines.CompletableDeferred<Int>()
    controller.probeFrameNumber { deferred.complete(it) }
    return withTimeoutOrNull(timeoutMs) { deferred.await() } ?: -1
}


internal fun AppViewModel.mpvRefreshSurface() {
if (mpvSingleton == _player.value) mpvSingleton.refreshSurface()
}


internal fun AppViewModel.mpvClearSuppressFileError(delayMs: Long = 800) {
if (mpvSingleton == _player.value) mpvSingleton.clearSuppressFileError(delayMs)
}


internal fun AppViewModel.mpvSuppressFileError() {
if (mpvSingleton == _player.value) mpvSingleton.suppressFileError()
}


internal fun AppViewModel.showHomeScreen() {
    // TV 无独立首页：全屏即主页，打开自带的频道列表侧边栏
    if (_uiMode.value == UiMode.TV) {
        _landscapeSidebarVisible.value = true
        return
    }
_showHome.value = true
// 播放器被移除渲染，需要暂停播放（避免后台播放占用资源）
// 如果需要后台继续播放音频，注释掉这行
// mpv.setPause(true)
}


internal fun AppViewModel.showPlayerScreen() {
    _showHome.value = false
    // 重新打开播放页时重试一次硬解：清除会话级软解降级，避免一次偶发失败导致本轮永久软解
    (_player.value as? MpvController)?.retryHardwareDecodeIfDegraded("reopen player")
    // 播放器固定位置后 Surface 不被销毁，通常无需 refreshSurface。
    // 但作为安全网：若文件已加载则刷新 surface，否则重新加载。
    val url = currentPlaybackUrl
    viewModelScope.launch {
        delay(200)
        if (mpv.fileLoaded.value) {
            mpv.refreshSurface()
        } else if (url.isNotEmpty()) {
            mpv.playFile(url)
        }
    }
}


// ---------------------------------------------------------------------------
// 同名备用线路 / 持续缓冲降级（对齐报告第 4、5 条）
// ---------------------------------------------------------------------------

/** 分辨率高度（1920x1080 → 1080）；解析不出返回 0 */
internal fun channelResolutionHeight(channel: IptvChannel): Int {
    val resolution = channel.resolution.trim().lowercase()
    if (resolution.isEmpty()) return 0
    return resolution.substringAfterLast('x', "").filter { it.isDigit() }.toIntOrNull() ?: 0
}

/**
 * 频道的全部线路：首选线路 url 在前，其余按解析顺序跟在后面。
 * 旧缓存/旧配置没有 urls 字段时就是单线路 [url]。
 */
internal fun IptvChannel.playableUrls(): List<String> {
    val out = LinkedHashSet<String>()
    if (url.isNotBlank()) out.add(url)
    urls.forEach { if (it.isNotBlank()) out.add(it) }
    return out.toList()
}

/** 当前线路在频道内的位置，形如 2/3；单线路返回空串 */
internal fun IptvChannel.lineLabel(): String = lineLabelFor(url)

/** 指定线路在频道内的位置，形如 2/3；单线路返回空串 */
internal fun IptvChannel.lineLabelFor(lineUrl: String): String {
    val lines = playableUrls()
    if (lines.size <= 1) return ""
    // 位置按频道记录的线路顺序算：换线后 url 是当前那条，但原始位置不变
    val index = urls.indexOfFirst { it.trim() == lineUrl.trim() }
    return "${if (index < 0) 1 else index + 1}/${lines.size}"
}

/**
 * 本频道内下一条还没试过的线路；单线路或都已试过时返回 null。
 * 与同名备用线路不同，这条只是同一个频道的另一个地址，不换台、不换节目单。
 */
internal fun AppViewModel.nextOwnLineUrl(idx: Int): String? {
    val channel = _channels.value.getOrNull(idx) ?: return null
    return channel.playableUrls().firstOrNull { it !in attemptedUrlsThisSwitch }
}

/**
 * 同频道的其他线路：名称相同、地址不同，且本次换台还没试过。
 * preferLower=true 时优先挑分辨率更低的线路（持续缓冲降级），没有更低档才回退到任意备用线路。
 */
internal fun AppViewModel.sameNameBackupChannels(
    idx: Int,
    preferLower: Boolean,
): List<Pair<Int, IptvChannel>> {
    val current = _channels.value.getOrNull(idx) ?: return emptyList()
    val name = current.name.trim()
    if (name.isEmpty()) return emptyList()
    val currentHeight = channelResolutionHeight(current)
    val candidates = _channels.value.mapIndexedNotNull { i, channel ->
        if (i == idx) return@mapIndexedNotNull null
        if (channel.name.trim() != name) return@mapIndexedNotNull null
        if (channel.url.isBlank() || channel.url == current.url) return@mapIndexedNotNull null
        if (channel.url in attemptedUrlsThisSwitch) return@mapIndexedNotNull null
        i to channel
    }
    if (!preferLower || currentHeight <= 0) return candidates
    val lower = candidates.filter { channelResolutionHeight(it.second) in 1 until currentHeight }
    return lower.ifEmpty { candidates }
}

/**
 * RecoveryPolicy 影子运行（②）：按现场状态算出「新策略会怎么做」并写进 app.log，
 * 不执行任何动作，现网恢复逻辑保持原样。
 *
 * 日志格式固定为 `[recovery-shadow]`，字段：触发原因 / 代次 / 状态码 / 已尝试次数 /
 * 有无备用线路 / 连续健康时长 → 策略结论。等真机日志里影子结论与现网动作一致后，
 * 再由后续提交让策略接管决策。
 */
internal fun AppViewModel.shadowRecovery(
    reason: String,
    generation: Long,
    httpStatus: Int?,
    attempt: Int,
    backupAvailable: Boolean,
) {
    val now = android.os.SystemClock.elapsedRealtime()
    val healthyForMs = if (lastHealthyAtMs > 0L) (now - lastHealthyAtMs).coerceAtLeast(0L) else 0L
    val decision = RecoveryPolicy.decide(
        RecoveryPolicy.Input(
            generation = generation,
            currentGeneration = playAttemptGeneration,
            httpStatus = httpStatus,
            attempt = attempt,
            backupAvailable = backupAvailable,
            healthyForMs = healthyForMs,
        )
    )
    TraceLog.event(
        "playback",
        "[recovery-shadow] reason=$reason gen=$generation cur=$playAttemptGeneration " +
            "http=${httpStatus ?: "-"} attempt=$attempt backup=$backupAvailable healthy=${healthyForMs}ms " +
            "-> action=${decision.action} next=${decision.nextAttempt} reset=${decision.resetBudget} " +
            "(${decision.reason})",
        currentPlaybackUrl,
    )
}

/**
 * 在当前频道失败（超时 / 加载错误）或持续缓冲时换线。
 * 先在本频道自己的线路里按顺序换一条，全部试过再退到同名备用线路。
 * 加载失败与持续缓冲走同一套顺序：缓冲降级只是退到同名频道时优先挑更低分辨率那一档。
 * 换线不跳页、不销毁播放器，旧画面保留到新线路首帧（第 16 条）。
 *
 * @return true 表示已发起换线；false 表示无线路可切或本次换台已达到切换上限。
 */
internal fun AppViewModel.tryPlaybackFailover(
    idx: Int,
    generation: Long,
    reason: String,
    preferLower: Boolean,
): Boolean {
    if (generation != playAttemptGeneration) {
        Log.i(AppViewModel.TAG, "failover($reason): stale gen=$generation -> $playAttemptGeneration, ignored")
        return false
    }
    if (idx < 0) return false
    if (_playbackState.value.mode != PlayMode.LIVE) return false
    if (autoFailoverCount >= AppViewModel.MAX_AUTO_FAILOVER_PER_SWITCH) return false
    val now = android.os.SystemClock.elapsedRealtime()
    if (autoFailoverCount > 0 &&
        now - lastAutoFailoverAtMs < AppViewModel.FAILOVER_COOLDOWN_MS
    ) {
        return false
    }
    // 先在本频道自己的其他线路里按顺序试一轮（加载失败与持续缓冲都一样）：
    // 这一轮都试过仍不行，才退到同名备用频道。
    val ownLine = nextOwnLineUrl(idx)
    if (ownLine != null) {
        autoFailoverCount++
        lastAutoFailoverAtMs = now
        val label = _channels.value.getOrNull(idx)?.lineLabelFor(ownLine) ?: ""
        Log.w(
            AppViewModel.TAG,
            "failover($reason): idx=$idx -> 同频道线路 $label ($ownLine) count=$autoFailoverCount"
        )
        showOsd(
            if (preferLower) "持续缓冲" else "线路不可用",
            "已切换到该频道的另一条线路（$label）"
        )
        playChannel(idx, silent = true, origin = SwitchOrigin.FAILOVER, lineUrl = ownLine)
        return true
    }
    // 失败换线优先挑分辨率更高的备用线路；持续缓冲降级则挑更低一档
    val candidates = sameNameBackupChannels(idx, preferLower)
    val target = if (preferLower) {
        candidates.minByOrNull { channelResolutionHeight(it.second).takeIf { h -> h > 0 } ?: Int.MAX_VALUE }
    } else {
        candidates.maxByOrNull { channelResolutionHeight(it.second) }
    } ?: return false
    autoFailoverCount++
    lastAutoFailoverAtMs = now
    val label = channelDisplayName(target.second, duplicateChannelNames(_channels.value))
    Log.w(
        AppViewModel.TAG,
        "failover($reason): idx=$idx -> ${target.first} ($label) count=$autoFailoverCount"
    )
    showOsd(
        if (preferLower) "持续缓冲" else "线路不可用",
        "已切换到备用线路：$label"
    )
    playChannel(target.first, silent = true, origin = SwitchOrigin.FAILOVER)
    return true
}

/** 当前是否处于卡顿缓冲：mpv 看 paused-for-cache，ExoPlayer 看 STATE_BUFFERING */
internal fun AppViewModel.isBufferingNow(): Boolean = try {
    when (val player = _player.value) {
        is MpvController -> player.getPropertyBoolean("paused-for-cache") == true
        is ExoPlayerWrapper -> player.buffering.value
        else -> false
    }
} catch (_: Throwable) {
    false
}

internal fun AppViewModel.stopBufferWatch() {
    bufferWatchJob?.cancel()
    bufferWatchJob = null
    bufferingEventTimes.clear()
    continuousBufferingSinceMs = 0L
    lastBufferingEventAtMs = 0L
}

/** 一次缓冲采样结果：由后台线程读取 mpv 属性后回传，主线程只做判定。 */
private data class BufferSampleState(
    val buffering: Boolean,
    val paused: Boolean,
    val pos: Double,
    val advancing: Boolean,
    val bufferSec: Double,
    val bufferKnown: Boolean,
    val arrivalBps: Double,
    val bitrateBps: Double,
    val decoderDrops: Double,
    val damage: Boolean,
)

/** mpv 侧采样：全部 getProperty* 在 Default 线程执行，避免主线程等 mpv 核心锁。 */
private suspend fun AppViewModel.sampleMpvBufferState(
    player: MpvController,
    lastPos: Double,
    lastDecoderDrops: Double,
): BufferSampleState = withContext(Dispatchers.Default) {
    var buffering = player.getPropertyBoolean("paused-for-cache") == true
    val paused = player.paused.value
    val pos = player.getPropertyDouble("time-pos") ?: player.timePos.value
    val advancing = paused || pos > lastPos + 0.001

    val bufferSec = player.getPropertyDouble("demuxer-cache-duration") ?: 0.0
    val bufferKnown = bufferSec > 0.0 || buffering
    // cache-speed 是字节/秒，健康统计统一用 bit/s
    val arrivalBps = (player.getPropertyDouble("cache-speed") ?: 0.0) * 8
    val bitrateBps = (player.getPropertyDouble("video-bitrate") ?: 0.0) +
        (player.getPropertyDouble("audio-bitrate") ?: 0.0)
    // 0-100 缓存填充百分比；0=当前无缓存，1~99 才算未填满
    val fill = player.getPropertyDouble("cache-buffering-state") ?: 100.0
    if (fill > 0 && fill < 100) buffering = true
    // 坏包近似信号：Android 侧拿不到解码日志，用“解码器丢帧计数增长且画面没有前进”
    // 做代理——单纯掉帧不代表解码失败，只有连画面都推不动时才值得只解关键帧。
    val drops = (player.getPropertyDouble("decoder-frame-drop-count") ?: 0.0) +
        (player.getPropertyDouble("mistimed-frame-count") ?: 0.0)
    val damage = drops > lastDecoderDrops + 0.5 && !paused && !advancing

    BufferSampleState(
        buffering = buffering,
        paused = paused,
        pos = pos,
        advancing = advancing,
        bufferSec = bufferSec,
        bufferKnown = bufferKnown,
        arrivalBps = arrivalBps,
        bitrateBps = bitrateBps,
        decoderDrops = drops,
        damage = damage,
    )
}

/** ExoPlayer 侧采样：getter 必须在播放器所在线程（主线程）调用，不做线程切换。 */
private fun AppViewModel.sampleExoBufferState(
    player: Player,
    lastPos: Double,
    lastDecoderDrops: Double,
): BufferSampleState {
    val paused = player.paused.value
    val pos = player.timePos.value
    val advancing = paused || pos > lastPos + 0.001
    val exo = player as? ExoPlayerWrapper
    return BufferSampleState(
        buffering = exo?.buffering?.value ?: false,
        paused = paused,
        pos = pos,
        advancing = advancing,
        bufferSec = exo?.bufferedSeconds() ?: 0.0,
        bufferKnown = exo != null,
        arrivalBps = exo?.bandwidthEstimateBps() ?: 0.0,
        bitrateBps = exo?.currentBitrateBps() ?: 0.0,
        decoderDrops = lastDecoderDrops,
        damage = false,
    )
}

/**
 * 持续缓冲观测（第 5 条）：起播窗口后每 500ms 采样一次，交给共享 BufferGate 判定。
 * 闸门内部做双水位滞回（直播进入 0.3s 且连续两次采样 / 退出 3s）、8 秒起播宽限与
 * 5 秒无出帧断流判定，连续缓冲 9 秒或 22 秒内 3 次缓冲才触发降级。
 * 换 Surface 后闸门会先重置，且 1.5 秒内不换线（重建不是流质量问题）。
 */
internal fun AppViewModel.startBufferWatch(idx: Int, generation: Long) {
    stopBufferWatch()
    if (_playbackState.value.mode != PlayMode.LIVE) return
    if (currentIsLocalFile) return
    bufferWatchJob = viewModelScope.launch {
        var lastPos = -1.0
        var lastDecoderDrops = 0.0
        var keyframeSkipActive = false
        // 进入“只解关键帧”前的 vd-lavc-skipframe 原值，恢复时按它还原
        var keyframeSkipPrev: String? = null
        // 已处理过的 Surface 重建时间 / 已触发过换线的降级原因（只在跃迁时动作一次）
        var handledSurfaceRebuildAt = 0L
        var handledDegradeReason = ""
        while (isActive) {
            delay(AppViewModel.BUFFER_POLL_MS)
            if (generation != playAttemptGeneration) return@launch

            val player = _player.value
            if (player == null) continue
            // 重建渲染面（旋转/换 Surface）不是流质量问题：先清掉闸门里残留的缓冲状态，
            // 本轮采样作废。否则重建前的 degrade 会在重建后第一拍就触发换线。
            if (player is MpvController) {
                val rebuiltAt = player.lastSurfaceRebuiltAtMs
                if (rebuiltAt != 0L && rebuiltAt != handledSurfaceRebuildAt) {
                    handledSurfaceRebuildAt = rebuiltAt
                    withContext(Dispatchers.IO) { StreamGuardBridge.resetGate() }
                    Log.i(AppViewModel.TAG, "Buffer gate: surface rebuilt, gate reset")
                    continue
                }
                // 重建后 1.5s 内不换线：这段时间缓存与帧号本来就在恢复
                if (rebuiltAt != 0L &&
                    android.os.SystemClock.elapsedRealtime() - rebuiltAt <
                    AppViewModel.SURFACE_REBUILD_FAILOVER_GUARD_MS
                ) {
                    continue
                }
            }
            // 换台窗口内不读任何 mpv 属性：旧探测/旧解码可能正持核心锁，
            // 此时每 500ms 的缓冲采样会排队并放大争用。换台结束后恢复。
            if (player is MpvController && player.isSwitchInProgress()) {
                player.noteSwitchSamplingSkipped()
                continue
            }
            // mpv 的属性读取放到 Default 线程：本循环跑在 viewModelScope（Main），
            // 原来每 500ms 在主线程同步读 9 个 mpv 属性（time-pos / cache-duration /
            // cache-speed / bitrate / 丢帧计数…）。4K 起播或解码持锁时这些 JNI 调用
            // 会一起排队，点击事件 5 秒派发不出去即 ANR。
            // ExoPlayer 的 getter 有线程约束（必须在其创建线程），仍留在主线程读。
            val sample = if (player is MpvController) {
                sampleMpvBufferState(player, lastPos, lastDecoderDrops)
            } else {
                sampleExoBufferState(player, lastPos, lastDecoderDrops)
            }
            lastPos = sample.pos
            lastDecoderDrops = sample.decoderDrops
            val buffering = sample.buffering
            val paused = sample.paused
            val advancing = sample.advancing
            val bufferSec = sample.bufferSec
            val bufferKnown = sample.bufferKnown
            val arrivalBps = sample.arrivalBps
            val bitrateBps = sample.bitrateBps
            // 坏包近似信号：Android 侧拿不到 mpv 日志，用解码器丢帧计数增长做代理，
            // 真实判定（含 5 秒兜底）在共享的 core/stream_health.py 里
            val damage = sample.damage

            val skipNonkeyEnabled = packetLossSkipNonkey.value
            val decision = withContext(Dispatchers.IO) {
                StreamGuardBridge.update(
                    videoBufferSec = bufferSec,
                    isBuffering = buffering,
                    frameAdvancing = advancing,
                    isPaused = paused,
                    bufferKnown = bufferKnown,
                    arrivalBps = arrivalBps,
                    bitrateBps = bitrateBps,
                    damage = damage,
                    enabled = skipNonkeyEnabled,
                )
            } ?: continue

            // 坏包等关键帧：只在开关开启且确实解不动时才下发；5 秒等不到干净关键帧
            // 就恢复默认解码（避免永久黑屏）。bridge 在关着时始终返回 skip_nonkey=false。
            val kf = decision.keyframeWait
            if (skipNonkeyEnabled && kf.skipNonkey && !keyframeSkipActive) {
                // 记住进入前的值：软解档位本来可能就是 nonref，恢复时要还原而不是写死 default
                keyframeSkipPrev = runCatching {
                    player.getPropertyString("vd-lavc-skipframe")
                }.getOrNull()
                player.setPropertyString("vd-lavc-skipframe", "nonkey")
                keyframeSkipActive = true
                Log.i(AppViewModel.TAG, "坏包处理：只解码关键帧等待恢复")
            } else if ((!skipNonkeyEnabled || !kf.skipNonkey) && keyframeSkipActive) {
                val restore = keyframeSkipPrev?.takeIf { it.isNotBlank() } ?: "default"
                player.setPropertyString("vd-lavc-skipframe", restore)
                keyframeSkipPrev = null
                keyframeSkipActive = false
                if (kf.justReleased && kf.reason == "fallback_deadline") {
                    Log.w(
                        AppViewModel.TAG,
                        "坏包后 ${kf.waitedSec}s 仍无干净关键帧，恢复默认解码以免永久黑屏"
                    )
                }
            }

            if (decision.justStalled) {
                Log.w(AppViewModel.TAG, "Buffer gate: stalled >5s, try failover")
                showOsd("流已中断", "超过 5 秒没有画面，尝试切换")
                if (!tryPlaybackFailover(idx, generation, "stall", preferLower = false)) {
                    startReconnect()
                }
                return@launch
            }
            if (decision.degradeReason.isNotEmpty()) {
                // 只在状态跃迁时动作一次：闸门锁在 BUFFERING 时会一直返回同一个原因，
                // 每 500ms 重试换线既刷日志，也会在冷却/无备用线路时反复弹提示。
                if (decision.degradeReason != handledDegradeReason) {
                    handledDegradeReason = decision.degradeReason
                    Log.i(AppViewModel.TAG, "Buffer gate: degrade=${decision.degradeReason}")
                    if (tryPlaybackFailover(
                            idx, generation, "buffer-${decision.degradeReason}",
                            preferLower = true,
                        )
                    ) {
                        return@launch
                    }
                }
            } else {
                handledDegradeReason = ""
            }
        }
    }
}

internal fun AppViewModel.switchPlayerType(newType: PlayerType) {
if (_playerType.value == newType) return
Log.i(AppViewModel.TAG, "switchPlayerType: ${_playerType.value} -> $newType")

        // 保存当前播放状态
        val savedUrl = currentPlaybackUrl
        val savedIdx = _currentIdx.value

        // 取消所有定时器
        timeoutSwitchJob?.cancel()
        timeoutSwitchJob = null
        reconnectJob?.cancel()
        reconnectJob = null
        switchPlayJob?.cancel()
        switchPlayJob = null
        consecutiveTimeoutCount = 0

        // 1. 先停止当前播放器（同步停止，防止旧播放器继续播放声音）
        _player.value.stop()
        _player.value.detach()

        // 2. 先更新 _playerType，触发 Compose 重组
        //    key(playerType) 会销毁旧 View（触发 onRelease）并创建新 View（触发 factory + attachView）
        _playerType.value = newType

        // 3. 创建新播放器实例
        val newPlayer: Player = when (newType) {
            PlayerType.MPV -> {
                // MPV 单例已被 detach，attachView 时会重新绑定
                mpvSingleton
            }
PlayerType.EXO -> {
// 每次都重建 ExoPlayer wrapper，确保渲染器配置正确
exoWrapper?.detach()
exoWrapper = ExoPlayerWrapper(getApplication()).also {
// 继承当前的硬解/软解、音量、静音设置
it.setHardwareDecode(_hardwareDecode.value)
it.setVolume(mpv.volume.value)
it.setMute(mpv.muted.value)
// 与初始创建保持一致：音频链路起不来时切回 MPV
it.onStalledAudio = {
    if (_playerType.value == PlayerType.EXO) {
        showOsd("音频异常", "音频无法解码，已切换到 MPV 内核")
        switchPlayerType(PlayerType.MPV)
    }
}
}
exoWrapper!!
}
        }
        _player.value = newPlayer
        userPrefs.setPlayerType(newType.name)

        showOsd("播放器已切换到 ${newType.displayName}")

        // 设置待播放 URL，由 MainPlayerScreen 的 update 回调在 attachView 后播放
        if (savedIdx >= 0 && savedUrl.isNotEmpty()) {
            _pendingSwitchPlayUrl.value = savedUrl
        }
    }

