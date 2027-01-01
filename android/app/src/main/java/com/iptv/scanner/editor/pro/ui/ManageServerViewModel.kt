package com.iptv.scanner.editor.pro.ui

import android.app.Application
import android.app.DownloadManager
import android.content.BroadcastReceiver
import android.media.MediaMetadataRetriever
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.Log
import androidx.core.content.FileProvider
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.iptv.scanner.editor.pro.data.AppStorage
import com.iptv.scanner.editor.pro.data.IptvChannel
import com.iptv.scanner.editor.pro.data.GithubProxy
import com.iptv.scanner.editor.pro.data.GithubChannelResult
import com.iptv.scanner.editor.pro.data.GithubChannelTarget
import com.iptv.scanner.editor.pro.data.channelFailureHint
import com.iptv.scanner.editor.pro.data.fetchThroughChannels
import com.iptv.scanner.editor.pro.data.githubChannelPlan
import com.iptv.scanner.editor.pro.data.GithubProxySettings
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
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.mpv.MpvController
import com.iptv.scanner.editor.pro.player.CatchupHelper
import com.iptv.scanner.editor.pro.player.CatchupProgram
import com.iptv.scanner.editor.pro.player.ExoPlayerWrapper
import com.iptv.scanner.editor.pro.player.MpvSpecificPlayer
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
import com.iptv.scanner.editor.pro.ui.tv.ExitConfirmBack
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

internal fun AppViewModel.showChannelsPanel() { _channelsPanelOpen.value = true }

internal fun AppViewModel.showEpgPanel() { _epgPanelOpen.value = true }

internal fun AppViewModel.showFileBrowser() {
    closeAllPanels()
    _fileBrowserMode.value = FileBrowserMode.PLAYLIST
    _fileBrowserOpen.value = true
}

internal fun AppViewModel.showMediaFileBrowser() {
    closeAllPanels()
    _fileBrowserMode.value = FileBrowserMode.MEDIA
    _fileBrowserOpen.value = true
}

internal fun AppViewModel.toggleFileBrowser() {
    _fileBrowserOpen.value = !_fileBrowserOpen.value
    if (!_fileBrowserOpen.value) showControlsAutoHide()
}

/** 本地音视频入口的类型：只决定文件选择器的 MIME 过滤，播放链路与「打开本地文件」完全一致 */
internal enum class LocalMediaPickKind { AUDIO, VIDEO }

/** 播放列表文件（M3U/M3U8）的 MIME 过滤：与配置页「导入本地列表」保持同一份 */
private val PLAYLIST_PICK_MIMES = arrayOf(
    "application/x-mpegurl", "application/vnd.apple.mpegurl",
    "audio/x-mpegurl", "video/x-mpegurl",
    "text/plain", "application/octet-stream"
)

private val AUDIO_PICK_MIMES = arrayOf("audio/*")

private val VIDEO_PICK_MIMES = arrayOf(
    "video/*", "application/x-matroska", "application/octet-stream"
)

/**
 * 导入播放列表：SAF 可用时请求根界面拉起系统文件选择器，
 * 不可用时退回应用内文件浏览器（同一份实现，不另造入口）。
 */
internal fun AppViewModel.openLocalPlaylistPicker() {
    if (!isSafAvailable()) {
        showFileBrowser()
        return
    }
    _playlistPickerRequest.value = PLAYLIST_PICK_MIMES
}

/** 播放本地音乐 / 打开本地视频：打开后仍走 playLocalVideo（音频自动归到「本地音乐」） */
internal fun AppViewModel.openLocalMediaPicker(kind: LocalMediaPickKind) {
    if (!isSafAvailable()) {
        showMediaFileBrowser()
        return
    }
    _mediaPickerRequest.value = if (kind == LocalMediaPickKind.AUDIO) AUDIO_PICK_MIMES else VIDEO_PICK_MIMES
}

/** 根界面消费一次播放列表选择请求（消费后置空，避免重组时重复拉起） */
internal fun AppViewModel.consumePlaylistPickerRequest() {
    _playlistPickerRequest.value = null
}

/** 根界面消费一次音视频选择请求 */
internal fun AppViewModel.consumeMediaPickerRequest() {
    _mediaPickerRequest.value = null
}

internal fun AppViewModel.importPlaylistFromFile(path: String) {
viewModelScope.launch {
showOsd("正在导入播放列表...")
val content = withContext(Dispatchers.IO) {
try {
File(path).readText(charset = Charsets.UTF_8)
} catch (e: Exception) {
Log.e(AppViewModel.TAG, "importPlaylistFromFile read failed: $path", e)
null
}
} ?: run {
showOsd("导入失败", "无法读取文件")
return@launch
}
val result = repository.importChannels(content, File(path).name)
result.fold(
onSuccess = { (count, epgUrl) ->
showOsd("导入成功", "已导入 $count 个频道")
setChannelsTab(ChannelTab.LOCAL)
loadChannels()
loadLocalSources()
// 自动添加 M3U 中定义的 EPG 源
if (epgUrl.isNotEmpty()) {
addEpgSourceFromM3u(epgUrl)
}
},
onFailure = { e ->
showOsd("导入失败", e.message ?: "")
}
)
}
}

internal fun AppViewModel.showControls() { showControlsAutoHide() }

internal fun AppViewModel.showControlsAutoHide() {
    _controlsVisible.value = true
    if (!_controlsPinned.value) {
        tvControlsAutoHideJob?.cancel()
        tvControlsAutoHideJob = viewModelScope.launch {
            delay(4_000L)
            // 底栏样式选择弹窗打开期间：底栏作为实时预览保持显示，不自动隐藏
            if (_stylePickerOpen.value) return@launch
            // 暂停或缓冲中保持显示：用户暂停后底栏突然消失会找不到继续播放入口
            val current = mpv
            if (current.paused.value) return@launch
            // paused-for-cache 是同步 JNI：自动隐藏定时器跑在 Main，
            // 放到 Default 读，避免底栏自动收起时和 4K 解码抢主线程。
            val pausedForCache = withContext(Dispatchers.Default) {
                (current as? MpvSpecificPlayer)?.getPropertyBoolean("paused-for-cache") == true
            }
            if (pausedForCache) return@launch
            _controlsVisible.value = false
            // 进度模式与底栏一起收起，下次唤醒回到常规底栏
            _tvProgressOnly.value = false
        }
    }
}

internal fun AppViewModel.toggleControlsPinned() {
    if (_controlsPinned.value) {
        _controlsPinned.value = false
        _controlsVisible.value = false
        tvControlsAutoHideJob?.cancel()
    } else {
        _controlsPinned.value = true
        _controlsVisible.value = true
        tvControlsAutoHideJob?.cancel()
    }
}

internal fun AppViewModel.toggleVideoSettings() {
    _videoSettingsOpen.value = !_videoSettingsOpen.value
    if (!_videoSettingsOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.toggleAudioSettings() {
    _audioSettingsOpen.value = !_audioSettingsOpen.value
    if (!_audioSettingsOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.toggleSubtitleSettings() {
    _subtitleSettingsOpen.value = !_subtitleSettingsOpen.value
    if (!_subtitleSettingsOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.toggleSubtitleSearchPanel() {
    _subtitleSearchOpen.value = !_subtitleSearchOpen.value
    if (!_subtitleSearchOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.searchSubtitles(query: String, language: String = "all") {
    if (query.isBlank()) {
        showOsd("字幕搜索", "请输入搜索关键词")
        return
    }
    viewModelScope.launch {
        _subtitleSearching.value = true
        _subtitleSearchError.value = ""
        _subtitleSearchResults.value = emptyList()
        val result = repository.searchSubtitles(query = query, language = language)
        _subtitleSearching.value = false
        result.onSuccess { response ->
            _subtitleSearchResults.value = response.subtitles
            _subtitleSearchError.value = response.lastError
            if (response.subtitles.isEmpty()) {
                showOsd("字幕搜索", "未找到匹配字幕")
            } else {
                showOsd("字幕搜索", "找到 ${response.subtitles.size} 条结果")
            }
        }.onFailure { e ->
            _subtitleSearchError.value = e.message ?: "搜索失败"
            showOsd("字幕搜索", "搜索失败: ${e.message}")
        }
    }
}

internal fun AppViewModel.downloadAndLoadSubtitle(item: SubtitleItem) {
    viewModelScope.launch {
        _subtitleDownloading.value = true
        val destDir = File(getApplication<Application>().cacheDir, "subtitles").apply { mkdirs() }
        val result = repository.downloadSubtitle(
            downloadLink = item.downloadLink,
            destDir = destDir.absolutePath,
            fileName = item.fileName.ifBlank { "subtitle_${System.currentTimeMillis()}" },
            language = item.languageId.ifBlank { item.language }
        )
        _subtitleDownloading.value = false
        result.onSuccess { path ->
            // 只有命令真正提交给播放器才提示成功，避免播放器未就绪时谎报「已加载」
            if (mpv.addSubtitleFile(path)) {
                showOsd("字幕已加载", path.substringAfterLast('/'))
            } else {
                showOsd("字幕加载失败", "播放器未就绪")
            }
        }.onFailure { e ->
            showOsd("字幕下载失败", e.message ?: "未知错误")
        }
    }
}

internal fun AppViewModel.togglePlaybackPanel() {
    _playbackPanelOpen.value = !_playbackPanelOpen.value
    if (!_playbackPanelOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.toggleScreenshotPanel() {
    _screenshotPanelOpen.value = !_screenshotPanelOpen.value
    if (!_screenshotPanelOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.toggleViewSettings() {
    _viewSettingsOpen.value = !_viewSettingsOpen.value
    if (!_viewSettingsOpen.value) showControlsAutoHide()
}

/** 设置页「全屏底栏样式」选择页开关（点选样式后由选择页自己调用关闭） */
internal fun AppViewModel.toggleBottomBarStylePicker() {
    _bottomBarStylePickerOpen.value = !_bottomBarStylePickerOpen.value
    if (!_bottomBarStylePickerOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.toggleAboutPanel() {
    _aboutPanelOpen.value = !_aboutPanelOpen.value
    if (_aboutPanelOpen.value) refreshStorageInfo() else showControlsAutoHide()
}

// ---------------------------------------------------------------------
// 存储目录与权限
// ---------------------------------------------------------------------

/** 读取 Python 端解析出的真实数据目录（设置/关于页展示用） */
internal fun AppViewModel.refreshStorageInfo() {
    val app = getApplication<Application>()
    val granted = AppStorage.hasStoragePermission(app)
    // 权限可能刚在系统设置里授予（没有回调，也没触发回前台）：刷新前先补一次切换判定，
    // 否则「关于」会一直显示旧的私有目录，用户以为授权没生效
    Log.i(AppViewModel.TAG, "refreshStorageInfo: permission=$granted shared=${_storageInfo.value?.shared}")
    if (granted && _storageInfo.value?.shared == false) {
        switchToSharedStorage(force = true)
        return
    }
    viewModelScope.launch {
        repository.getStorageInfo()
            .onSuccess { _storageInfo.value = it }
            .onFailure {
                // 存储路径解析失败会让用户看到错误的目录/权限状态，必须留痕
                TraceLog.warn("storage", "读取存储信息失败: ${it.javaClass.simpleName}: ${it.message?.take(200)}")
            }
    }
}

/**
 * 首次启动检查：未获得共享存储权限时弹一次说明，
 * 已询问过则不再自动打扰（用户仍可从关于页手动打开）。
 */
internal fun AppViewModel.maybeShowStoragePermissionDialog() {
    val app = getApplication<Application>()
    if (!AppStorage.hasStoragePermission(app) && !userPrefs.isStoragePermissionAsked()) {
        userPrefs.setStoragePermissionAsked()
        _storagePermissionDialogOpen.value = true
    }
}

internal fun AppViewModel.openStoragePermissionDialog() {
    _storagePermissionDialogOpen.value = true
}

internal fun AppViewModel.dismissStoragePermissionDialog() {
    _storagePermissionDialogOpen.value = false
}

/** 上一次回到前台时看到的存储权限状态；null 表示还没判定过 */
private var storagePermissionGranted: Boolean? = null

/** 本次授权是否已经尝试过切换数据目录（避免每次回前台都重复迁移/弹提示） */
private var storageSwitchAttempted = false

/**
 * 存储权限结果回调：运行时授权（Android 10 及以下的 WRITE_EXTERNAL_STORAGE）
 * 返回后立刻切目录，不再让用户自己去重启应用。
 */
internal fun AppViewModel.onStoragePermissionResult(granted: Boolean) {
    if (!granted) {
        showOsd("继续使用私有目录", "文件管理器中看不到数据，卸载应用会一并删除")
        return
    }
    switchToSharedStorage()
}

/**
 * 回到前台时补一次判定：Android 11+ 的「所有文件访问权限」是在系统设置页授予的，
 * 没有任何回调，只能在这里发现"刚才没权限、现在有了"，然后真正把数据目录切过去。
 */
internal fun AppViewModel.checkStoragePermissionOnResume() {
    if (_initState.value !is InitState.Ready) return
    val app = getApplication<Application>()
    val granted = AppStorage.hasStoragePermission(app)
    val previous = storagePermissionGranted
    storagePermissionGranted = granted
    if (!granted) {
        // 权限被撤销：下次再授予时允许重新尝试一次切换
        storageSwitchAttempted = false
        return
    }
    if (storageSwitchAttempted) return
    // 刚授予（false→true），或者权限本来就有但数据还落在私有目录：都要切换一次
    val stillPrivate = _storageInfo.value?.shared == false
    if (previous == false || stillPrivate) switchToSharedStorage()
}

/**
 * 把数据目录切到共享目录：Python 侧重新解析根目录、迁移旧数据、重定向日志与配置，
 * 成功后「关于」里的路径与「当前使用共享目录」立刻变成新结果。
 *
 * [force] 为 true 时忽略「本次已尝试过」标记：用户主动点「刷新」/打开「关于」时
 * 应当重新判定一次（权限可能是刚用 adb 或系统设置授予的，没有回调也没有回前台）。
 */
internal fun AppViewModel.switchToSharedStorage(force: Boolean = false) {
    if (storageSwitchAttempted && !force) return
    storageSwitchAttempted = true
    val app = getApplication<Application>()
    val publicRoot = AppStorage.publicRoot().absolutePath
    val privateRoot = AppStorage.privateRoot(app).absolutePath
    viewModelScope.launch {
        Log.i(AppViewModel.TAG, "switchToSharedStorage: request root switch public=$publicRoot")
        TraceLog.event("storage", "检测到存储权限已授予，尝试把数据目录切到共享目录")
        repository.refreshStorageRoot(publicRoot, privateRoot).fold(
            onSuccess = { info ->
                Log.i(AppViewModel.TAG, "switchToSharedStorage: result root=${info.root} shared=${info.shared}")
                _storageInfo.value = info
                if (info.shared) {
                    showOsd("已切换到共享目录", "数据现在保存到 ${info.root}，文件管理器可直接查看")
                    // 数据根目录变了：频道缓存与本地列表按新目录重新加载一次
                    loadChannels()
                    loadLocalSources()
                } else {
                    // 权限拿到了但共享目录仍不可写（个别 ROM 的挂载限制）：明确告知，不静默
                    val reason = info.degraded.firstOrNull().orEmpty()
                    showOsd(
                        "仍使用私有目录",
                        reason.ifBlank { "共享目录不可写：${publicRoot}" }
                    )
                    TraceLog.warn(
                        "storage",
                        "权限已授予但共享目录不可写: ${publicRoot} ${reason}"
                    )
                }
            },
            onFailure = { e ->
                TraceLog.warn("storage", "切换数据目录失败: ${e.javaClass.simpleName}: ${e.message?.take(200)}")
                showOsd("切换目录失败", e.message ?: "请在关于页点「刷新」重试")
            }
        )
    }
}

internal fun AppViewModel.getCurrentVersion(): String {
    return try {
        val app = getApplication<Application>()
        val packageInfo = app.packageManager.getPackageInfo(app.packageName, 0)
        packageInfo.versionName ?: "0.0.0.0"
    } catch (e: Exception) {
        Log.e(AppViewModel.TAG, "getCurrentVersion failed", e)
        "0.0.0.0"
    }
}

internal fun AppViewModel.getBuildDate(): String {
    return try {
        val app = getApplication<Application>()
        val packageInfo = app.packageManager.getPackageInfo(app.packageName, 0)
        val date = java.text.SimpleDateFormat("yyyy-MM-dd", java.util.Locale.US)
        date.format(java.util.Date(packageInfo.lastUpdateTime))
    } catch (e: Exception) {
        Log.w(AppViewModel.TAG, "getBuildDate failed", e)
        "unknown"
    }
}

internal fun AppViewModel.checkForUpdates(auto: Boolean = false) {
    if (_updateState.value is UpdateState.Checking) return
    _updateState.value = UpdateState.Checking
    viewModelScope.launch {
        try {
            val currentVersion = getCurrentVersion()
            val proxySettings = withContext(Dispatchers.IO) { fetchGithubProxySettings() }
            val release = withContext(Dispatchers.IO) {
                fetchLatestRelease(proxySettings)
            }
            val latestVersion = release.version
            if (latestVersion.isNullOrEmpty()) {
                if (!auto) {
                    _updateState.value = UpdateState.Error("获取版本信息失败")
                } else {
                    _updateState.value = UpdateState.Idle
                }
            } else if (isNewerVersion(currentVersion, latestVersion)) {
                _updateState.value = UpdateState.UpdateAvailable(
                    latestVersion,
                    release.downloadUrl ?: "",
                    release.releaseUrl ?: "",
                    release.digest,
                    release.digestViaProxy
                )
                _updateDialogOpen.value = true
                showOsd("发现新版本", "v$latestVersion（当前 v$currentVersion）")
            } else {
                if (!auto) {
                    _updateState.value = UpdateState.UpToDate
                } else {
                    _updateState.value = UpdateState.Idle
                }
            }
        } catch (e: Exception) {
            Log.e(AppViewModel.TAG, "checkForUpdates failed", e)
            if (!auto) {
                _updateState.value = UpdateState.Error(e.message ?: "检查更新失败")
            } else {
                _updateState.value = UpdateState.Idle
            }
        }
    }
}

internal fun AppViewModel.dismissUpdateDialog() {
    _updateDialogOpen.value = false
}

internal fun AppViewModel.downloadAndInstallApk(
    url: String,
    digest: String?,
    digestViaProxy: Boolean = false
) {
    if (url.isBlank()) {
        _apkDownloadState.value = ApkDownloadState.Error("下载地址为空")
        return
    }
    // 安全：校验 URL 协议和域名，防止恶意 APK 下载
    val parsedUrl = try {
        android.net.Uri.parse(url)
    } catch (e: Exception) {
        _apkDownloadState.value = ApkDownloadState.Error("无效的下载地址")
        return
    }
    val scheme = parsedUrl.scheme?.lowercase()
    if (scheme != "https" || !GithubProxy.isGithubUrl(url)) {
        _apkDownloadState.value = ApkDownloadState.Error("仅允许从 GitHub 下载更新")
        Log.w(AppViewModel.TAG, "downloadAndInstallApk: blocked non-GitHub URL: $url")
        return
    }
    // 摘要可能来自加速通道或直连；取不到时不中止下载，退化到安装前「签名与已安装版本一致」校验。
    // 走加速通道拿到的摘要再叠加一次签名比对，换通道不放宽校验。
    val expectedDigest = normalizeSha256Digest(digest)
    apkRequireSignatureCheck = expectedDigest == null || digestViaProxy
    if (expectedDigest == null) {
        Log.w(
            AppViewModel.TAG,
            "downloadAndInstallApk: no sha256 digest, will verify APK signature instead before install"
        )
        TraceLog.warn("update", "更新包未取得 SHA-256 校验值，下载后改为校验签名是否与已安装版本一致")
    } else if (digestViaProxy) {
        Log.i(
            AppViewModel.TAG,
            "downloadAndInstallApk: digest came from proxy channel, will also verify APK signature"
        )
        TraceLog.warn("update", "校验值经加速通道取得，安装前额外比对 APK 签名")
    }
    if (_apkDownloadState.value is ApkDownloadState.Downloading) {
        Log.w(AppViewModel.TAG, "downloadAndInstallApk: already downloading, ignored")
        return
    }
    apkExpectedDigest = expectedDigest

    val app = getApplication<Application>()
    val downloadManager = app.getSystemService(Context.DOWNLOAD_SERVICE) as? DownloadManager
    if (downloadManager == null) {
        _apkDownloadState.value = ApkDownloadState.Error("下载服务不可用")
        return
    }

    // 清理旧的下载任务（如有）
    cancelApkDownload()

    // 下载同样加速优先：先排好通道，失败再换下一条
    apkDownloadPlan = githubChannelPlan(
        url,
        _githubProxyEnabled.value,
        _githubProxySelected.value
    )
    startNextApkChannelAttempt()
}

/** 按排好的通道顺序发起一次下载；失败时由 [handleApkDownloadFailure] 换下一条通道 */
internal fun AppViewModel.startNextApkChannelAttempt() {
    val app = getApplication<Application>()
    val downloadManager = app.getSystemService(Context.DOWNLOAD_SERVICE) as? DownloadManager
    if (downloadManager == null) {
        _apkDownloadState.value = ApkDownloadState.Error("下载服务不可用")
        return
    }
    val plan = apkDownloadPlan
    if (plan.isEmpty()) {
        _apkDownloadState.value = ApkDownloadState.Error(
            "更新下载失败：加速通道与直连都连不上 GitHub，可在设置里换一个加速地址后重试"
        )
        TraceLog.error("update", "APK 下载所有通道均失败")
        return
    }
    val target = plan.first()
    apkDownloadPlan = plan.drop(1)
    apkDownloadTarget = target

    // 注册下载完成广播接收器
    registerApkDownloadReceiver(app)

    // 准备下载目录：app 专属外部存储（无需存储权限，卸载自动清理）
    val updateDir = File(app.getExternalFilesDir(null), "update").apply {
        if (!exists()) mkdirs()
    }
    val apkFile = File(updateDir, "isep-update.apk")
    // 删除旧文件避免 DownloadManager 报错 FILE_ALREADY_EXISTS
    if (apkFile.exists()) apkFile.delete()

    Log.i(
        AppViewModel.TAG,
        "downloadAndInstallApk: starting download via ${target.channel.label} channel, " +
            "url=${target.url}, target=${apkFile.absolutePath}"
    )

    // 构建下载请求
    val request = try {
        DownloadManager.Request(Uri.parse(target.url)).apply {
            setTitle("光屿 更新")
            setDescription("正在下载最新版 APK...")
            setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE)
            setDestinationUri(Uri.fromFile(apkFile))
            // 允许在移动网络和漫游下下载（更新包通常不大，且用户主动触发）
            setAllowedNetworkTypes(DownloadManager.Request.NETWORK_WIFI or DownloadManager.Request.NETWORK_MOBILE)
            setAllowedOverRoaming(true)
        }
    } catch (e: Exception) {
        Log.e(AppViewModel.TAG, "downloadAndInstallApk: create request failed", e)
        _apkDownloadState.value = ApkDownloadState.Error("创建下载请求失败：${e.message}")
        unregisterApkDownloadReceiver(app)
        return
    }

    try {
        apkDownloadId = downloadManager.enqueue(request)
    } catch (e: Exception) {
        Log.e(AppViewModel.TAG, "downloadAndInstallApk: enqueue failed", e)
        _apkDownloadState.value = ApkDownloadState.Error("下载服务异常：${e.message}")
        unregisterApkDownloadReceiver(app)
        return
    }
    _apkDownloadState.value = ApkDownloadState.Downloading(0)
    showOsd("应用更新", "开始下载 APK...")

    // 启动进度轮询协程
    apkProgressJob = viewModelScope.launch {
        while (isActive) {
            delay(500)  // 每 500ms 查询一次进度
            try {
                val query = DownloadManager.Query().setFilterById(apkDownloadId)
                val cursor = downloadManager.query(query)
                if (cursor != null && cursor.moveToFirst()) {
                    val status = cursor.getInt(cursor.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS))
                    when (status) {
                        DownloadManager.STATUS_RUNNING -> {
                            val downloaded = cursor.getLong(cursor.getColumnIndexOrThrow(DownloadManager.COLUMN_BYTES_DOWNLOADED_SO_FAR))
                            val total = cursor.getLong(cursor.getColumnIndexOrThrow(DownloadManager.COLUMN_TOTAL_SIZE_BYTES))
                            if (total > 0) {
                                val progress = ((downloaded * 100) / total).toInt().coerceIn(0, 100)
                                _apkDownloadState.value = ApkDownloadState.Downloading(progress)
                            }
                        }
                        DownloadManager.STATUS_PAUSED -> {
                            // 暂停（等待网络等），UI 仍显示下载中
                        }
                        DownloadManager.STATUS_PENDING -> {
                            // 等待开始
                        }
                        DownloadManager.STATUS_FAILED -> {
                            val reason = cursor.getInt(cursor.getColumnIndexOrThrow(DownloadManager.COLUMN_REASON))
                            cursor.close()
                            handleApkDownloadFailure("错误码 $reason")
                            return@launch
                        }
                    }
                }
                cursor?.close()
            } catch (e: Throwable) {
                Log.w(AppViewModel.TAG, "downloadAndInstallApk: progress poll error: ${e.message}")
            }
        }
    }
}

/** 当前通道失败：有下一条就换通道重试，全部失败才给出用户能看懂的原因 */
internal fun AppViewModel.handleApkDownloadFailure(reason: String) {
    val target = apkDownloadTarget
    val channelLabel = target?.channel?.label ?: "当前"
    apkProgressJob?.cancel()
    apkProgressJob = null
    unregisterApkDownloadReceiver(getApplication())
    apkDownloadId = -1L
    Log.w(
        AppViewModel.TAG,
        "APK download failed on $channelLabel channel ($reason), remaining=${apkDownloadPlan.size}"
    )
    // 更新下载失败是用户会主动反馈的问题：错误码要能落到 app.log
    TraceLog.error("update", "APK ${channelLabel}通道下载失败: $reason，剩余通道 ${apkDownloadPlan.size}")
    if (apkDownloadPlan.isNotEmpty()) {
        _apkDownloadState.value = ApkDownloadState.Downloading(0)
        startNextApkChannelAttempt()
        return
    }
    _apkDownloadState.value = ApkDownloadState.Error(
        "更新下载失败：加速通道与直连都连不上 GitHub（$reason），可在设置里换一个加速地址后重试"
    )
}

internal fun AppViewModel.installDownloadedApk() {
    val app = getApplication<Application>()
    val apkFile = File(app.getExternalFilesDir(null), "update/isep-update.apk")
    if (!apkFile.exists()) {
        _apkDownloadState.value = ApkDownloadState.Error("下载文件不存在")
        return
    }

    // 安装前校验：有摘要先比对摘要；摘要缺失或经加速通道取得时，再比对签名与已安装版本是否一致
    val expected = apkExpectedDigest
    if (expected != null) {
        val actual = sha256Hex(apkFile)
        if (!actual.equals(expected, ignoreCase = true)) {
            apkFile.delete()
            Log.e(
                AppViewModel.TAG,
                "installDownloadedApk: digest mismatch, expected=$expected actual=$actual"
            )
            TraceLog.error("update", "APK 摘要校验失败，安装中止 expected=${expected.take(16)}... actual=${actual.take(16)}...")
            _apkDownloadState.value = ApkDownloadState.Error("APK 校验失败，安装已中止")
            return
        }
    }
    if (apkRequireSignatureCheck) {
        if (!apkSignerMatchesInstalled(app, apkFile)) {
            // 摘要缺失或经加速通道取得时的兜底：签名证书必须与当前安装包一致，否则一律不装
            apkFile.delete()
            Log.e(AppViewModel.TAG, "installDownloadedApk: signer mismatch, aborted")
            TraceLog.error("update", "APK 签名与已安装版本不一致，安装中止")
            _apkDownloadState.value = ApkDownloadState.Error("更新包签名与已安装版本不一致，已中止安装")
            return
        }
        Log.i(
            AppViewModel.TAG,
            "installDownloadedApk: signature matches installed app, continue " +
                "(digest=${if (expected != null) "via proxy" else "missing"})"
        )
        TraceLog.warn("update", "更新包签名与已安装版本一致，继续安装")
    }

    try {
        val authority = "${app.packageName}.fileprovider"
        val uri = FileProvider.getUriForFile(app, authority, apkFile)
        val intent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, "application/vnd.android.package-archive")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        // Android 8+ 需要检查未知来源安装权限
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.O &&
            !app.packageManager.canRequestPackageInstalls()
        ) {
            Log.w(AppViewModel.TAG, "installDownloadedApk: no install permission, opening settings")
            _apkDownloadState.value = ApkDownloadState.Error("请先允许「安装未知应用」权限")
            // 引导用户到设置页面授权
            val settingsIntent = Intent(
                android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:${app.packageName}")
            ).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            try {
                app.startActivity(settingsIntent)
            } catch (e: Exception) {
                Log.e(AppViewModel.TAG, "installDownloadedApk: cannot open unknown sources settings", e)
            }
            return
        }
        app.startActivity(intent)
        Log.i(AppViewModel.TAG, "installDownloadedApk: install intent launched, uri=$uri")
        // 安装界面已弹出，关闭更新对话框
        _updateDialogOpen.value = false
    } catch (e: Throwable) {
        Log.e(AppViewModel.TAG, "installDownloadedApk failed", e)
        _apkDownloadState.value = ApkDownloadState.Error("启动安装失败：${e.message}")
    }
}

internal fun AppViewModel.registerApkDownloadReceiver(context: Context) {
    unregisterApkDownloadReceiver(context)
    val receiver = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context?, intent: Intent?) {
            val id = intent?.getLongExtra(DownloadManager.EXTRA_DOWNLOAD_ID, -1L) ?: -1L
            if (id != apkDownloadId) return  // 不是我们的下载任务
            Log.i(AppViewModel.TAG, "APK download complete, id=$id")
            apkProgressJob?.cancel()
            apkProgressJob = null

            val downloadManager = context?.getSystemService(Context.DOWNLOAD_SERVICE) as? DownloadManager
            if (downloadManager == null) {
                _apkDownloadState.value = ApkDownloadState.Error("下载服务不可用")
                unregisterApkDownloadReceiver(context)
                return
            }

            // 查询下载结果
            val query = DownloadManager.Query().setFilterById(id)
            val cursor = downloadManager.query(query)
            if (cursor != null && cursor.moveToFirst()) {
                val status = cursor.getInt(cursor.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS))
                if (status == DownloadManager.STATUS_SUCCESSFUL) {
                    cursor.close()
                    unregisterApkDownloadReceiver(context)
                    apkDownloadId = -1L
                    _apkDownloadState.value = ApkDownloadState.Completed
                    showOsd("应用更新", "下载完成，正在启动安装...")
                    // 稍延迟启动安装（让 UI 先更新）
                    viewModelScope.launch {
                        delay(300)
                        installDownloadedApk()
                    }
                    return
                }
                val reason = cursor.getInt(cursor.getColumnIndexOrThrow(DownloadManager.COLUMN_REASON))
                cursor.close()
                // 加速通道下完不成时自动换直连，全部失败才报错
                handleApkDownloadFailure("错误码 $reason")
                return
            }
            cursor?.close()
            _apkDownloadState.value = ApkDownloadState.Error("下载结果查询失败")
            unregisterApkDownloadReceiver(context)
            apkDownloadId = -1L
        }
    }
    context.registerReceiver(
        receiver,
        IntentFilter(DownloadManager.ACTION_DOWNLOAD_COMPLETE)
    )
    apkDownloadReceiver = receiver
}

internal fun AppViewModel.unregisterApkDownloadReceiver(context: Context) {
    apkDownloadReceiver?.let {
        try {
            context.unregisterReceiver(it)
        } catch (e: Throwable) {
            Log.w(AppViewModel.TAG, "unregisterApkDownloadReceiver: ${e.message}")
        }
        apkDownloadReceiver = null
    }
}

internal fun AppViewModel.cancelApkDownload() {
    val app = getApplication<Application>()
    apkProgressJob?.cancel()
    apkProgressJob = null
    if (apkDownloadId > 0) {
        try {
            val dm = app.getSystemService(Context.DOWNLOAD_SERVICE) as? DownloadManager
            dm?.remove(apkDownloadId)
        } catch (e: Throwable) {
            Log.w(AppViewModel.TAG, "cancelApkDownload: remove failed: ${e.message}")
        }
        apkDownloadId = -1L
    }
    unregisterApkDownloadReceiver(app)
    apkDownloadPlan = emptyList()
    apkDownloadTarget = null
    _apkDownloadState.value = ApkDownloadState.Idle
}

internal fun AppViewModel.showExitConfirm() {
    _exitConfirmOpen.value = true
    // 每次弹出都从现在重新计时：时间窗只属于「这一次弹窗」，上一次的时间戳不延续，
    // 否则「取消后过一会儿再按 BACK」会一弹出来就处在可直退的状态
    exitConfirmBackGate.show()
}

internal fun AppViewModel.dismissExitConfirm() {
    _exitConfirmOpen.value = false
    // 弹窗被取消 / 关闭：计时一并作废
    exitConfirmBackGate.dismiss()
}

/**
 * 退出确认弹窗里的 BACK：三个入口（Activity 按键链、平板分发分支、弹窗内 BackHandler）
 * 共用这一份判定，避免同一按键在不同焦点状态下表现不同。
 *
 * - 时间窗内：直接退出；
 * - 时间窗外：弹窗保持、重新计时（等同于再弹一次），绝不一按就退；
 * - 同一次按键的抬起事件：吞掉。
 */
internal fun AppViewModel.onExitConfirmBack(activity: android.app.Activity?): ExitConfirmBack {
    val decision = exitConfirmBackGate.onBack()
    when (decision) {
        ExitConfirmBack.ExitNow -> exitAppNow(activity)
        ExitConfirmBack.RestartWindow -> showExitConfirm()
        ExitConfirmBack.Ignore -> Unit
    }
    return decision
}

/**
 * 检查更新 + 读取版本信息：一次 Release API 请求完成两件事，加速优先、直连兜底。
 * 全部通道失败时抛异常，消息是用户能看懂的原因，由 [checkForUpdates] 显示。
 */
internal fun AppViewModel.fetchLatestRelease(
    proxy: GithubProxySettings? = null
): LatestReleaseInfo {
    val proxyEnabled = proxy?.enabled ?: _githubProxyEnabled.value
    val proxyHost = proxy?.proxy ?: _githubProxySelected.value
    val plan = githubChannelPlan(AppViewModel.GITHUB_LATEST_API, proxyEnabled, proxyHost)
    val result = fetchThroughChannels(plan) { target ->
        val body = httpGetText(target.url)
        // 加速域名不一定覆盖 API 路径：解析不出 tag_name 就当作该通道失败，换下一条
        val tag = JSONObject(body).optString("tag_name", "")
        if (tag.isBlank()) throw IllegalStateException("返回内容不是发布信息")
        body
    }
    logChannelResult("检查更新与版本信息", result)
    val json = result.body ?: throw java.io.IOException(channelFailureHint(plan, result))
    val release = JSONObject(json)
    val tagName = release.optString("tag_name", "").removePrefix("v")
    val releaseUrl = release.optString("html_url", "")

    val assets = release.optJSONArray("assets")
    var downloadUrl = releaseUrl
    var assetName: String? = null
    var sha256AssetUrl: String? = null
    if (assets != null) {
        val androidApks = mutableListOf<Pair<String, String>>() // (name, url)
        val sha256Assets = mutableMapOf<String, String>() // apk 名 → .sha256 下载地址
        for (i in 0 until assets.length()) {
            val asset = assets.optJSONObject(i) ?: continue
            val name = asset.optString("name", "")
            val url = asset.optString("browser_download_url", "")
            // 每个 APK 同级都有 <apk>.sha256，命名跟着 APK 走，换版本也不会失效
            if (name.endsWith(".apk.sha256", ignoreCase = true)) {
                sha256Assets[name.dropLast(".sha256".length)] = url
                continue
            }
            if (name.contains("Android", ignoreCase = true) &&
                name.endsWith(".apk", ignoreCase = true)
            ) {
                androidApks.add(name to url.ifBlank { releaseUrl })
            }
        }

        val picked = pickAndroidApk(androidApks, android.os.Build.SUPPORTED_ABIS.toList())
            ?: androidApks.firstOrNull()?.also {
                Log.w(
                    AppViewModel.TAG,
                    "fetchLatestRelease: no asset matched device ABIs=" +
                        "${android.os.Build.SUPPORTED_ABIS.toList()}, fallback to ${it.first}"
                )
            }
        if (picked != null) {
            assetName = picked.first
            downloadUrl = picked.second
            sha256AssetUrl = sha256Assets[picked.first]
        } else {
            Log.w(AppViewModel.TAG, "fetchLatestRelease: no Android APK asset found")
        }
    }
    // 校验值同样加速优先；拿不到时用同 Release 的 <apk>.sha256 资产，仍没有则不阻断更新
    val digestInfo = resolveApkDigest(assetName, sha256AssetUrl, proxyEnabled, proxyHost)
    Log.i(
        AppViewModel.TAG,
        "Latest release: $tagName, downloadUrl=$downloadUrl, " +
            "digest=${digestInfo?.digest?.take(16) ?: "missing"}" +
            (if (digestInfo != null) ", digestViaProxy=${digestInfo.viaProxy}" else "")
    )
    return LatestReleaseInfo(
        tagName,
        downloadUrl,
        releaseUrl,
        digestInfo?.digest,
        digestInfo?.viaProxy ?: false
    )
}

/** GitHub Release 信息；digest 为可信渠道拿到的 APK SHA-256，取不到时保持 null */
internal data class LatestReleaseInfo(
    val version: String?,
    val downloadUrl: String?,
    val releaseUrl: String?,
    val digest: String?,
    /** digest 是否经加速通道取得；为 true 时安装前额外比对 APK 签名 */
    val digestViaProxy: Boolean = false
)

/** 取到的校验值及其来源：viaProxy=true 表示经加速通道取得，只算完整性与签名双重校验 */
internal data class ApkDigestInfo(val digest: String, val viaProxy: Boolean)

/** 单次 HTTPS GET；非 200、空内容由调用方按通道失败处理 */
internal fun httpGetText(url: String): String {
    val conn = java.net.URL(url).openConnection() as java.net.HttpURLConnection
    try {
        conn.requestMethod = "GET"
        conn.setRequestProperty("User-Agent", "GuangYu")
        conn.setRequestProperty("Accept", "application/vnd.github+json, application/octet-stream")
        conn.connectTimeout = 10_000
        conn.readTimeout = 15_000
        val code = conn.responseCode
        if (code != 200) throw java.io.IOException("HTTP $code")
        val body = conn.inputStream.bufferedReader().use { it.readText() }
        if (body.isBlank()) throw java.io.IOException("返回内容为空")
        return body
    } finally {
        conn.disconnect()
    }
}

/** 逐条记录通道尝试结果：走了加速还是直连、失败原因都进日志 */
internal fun logChannelResult(step: String, result: GithubChannelResult) {
    result.attempts.forEach { attempt ->
        if (attempt.error == null) {
            Log.i(AppViewModel.TAG, "$step: ${attempt.channel.label}通道成功 url=${attempt.url}")
        } else {
            Log.w(
                AppViewModel.TAG,
                "$step: ${attempt.channel.label}通道失败(${attempt.error}) url=${attempt.url}"
            )
        }
    }
    if (!result.attempts.any { it.error == null }) {
        TraceLog.error("update", "$step: 加速与直连均失败 -> ${result.failureSummary()}")
    }
}

/**
 * 经通道读取 Release API 里该资产的 digest（加速优先、直连兜底）。
 * 加速域名未必覆盖 api.github.com，返回内容解析不出资产时按该通道失败处理。
 */
internal fun fetchAssetDigestByChannel(
    assetName: String,
    proxyEnabled: Boolean,
    proxyHost: String
): ApkDigestInfo? {
    val plan = githubChannelPlan(AppViewModel.GITHUB_LATEST_API, proxyEnabled, proxyHost)
    val result = fetchThroughChannels(plan) { target ->
        val assets = JSONObject(httpGetText(target.url)).optJSONArray("assets")
            ?: throw IllegalStateException("返回内容没有资产列表")
        for (i in 0 until assets.length()) {
            val asset = assets.optJSONObject(i) ?: continue
            if (asset.optString("name") != assetName) continue
            val digest = normalizeSha256Digest(asset.optString("digest", ""))
                ?: throw IllegalStateException("资产 $assetName 没有 sha256 摘要")
            return@fetchThroughChannels digest
        }
        throw IllegalStateException("资产列表里没有 $assetName")
    }
    logChannelResult("读取 APK 校验值(API)", result)
    val digest = result.body ?: return null
    return ApkDigestInfo(digest, result.viaProxy)
}

/** 规范化 GitHub API 的 digest 字段（"sha256:<hex>"），格式不合法返回 null */
internal fun normalizeSha256Digest(digest: String?): String? {
    val value = digest?.trim()?.lowercase() ?: return null
    if (!value.startsWith("sha256:")) return null
    val hex = value.removePrefix("sha256:")
    if (hex.length != 64 || hex.any { it !in '0'..'9' && it !in 'a'..'f' }) return null
    return hex
}

/**
 * 取本次更新的 APK 摘要，两步都走「加速优先、直连兜底」：
 * 1. Release API 的资产 digest（与检查更新同一套通道设置）；
 * 2. 取不到或该加速域名不转发 API 时，读同 Release 的 `<apk>.sha256` 资产；
 * 3. 都取不到返回 null，安装前退化为「签名与已安装版本一致」校验，不阻断更新。
 */
internal fun resolveApkDigest(
    assetName: String?,
    sha256AssetUrl: String?,
    proxyEnabled: Boolean,
    proxyHost: String
): ApkDigestInfo? {
    if (assetName == null) {
        Log.w(AppViewModel.TAG, "resolveApkDigest: no matched APK asset, skip digest")
        return null
    }
    val fromApi = fetchAssetDigestByChannel(assetName, proxyEnabled, proxyHost)
    if (fromApi != null) return fromApi
    if (sha256AssetUrl.isNullOrBlank()) {
        Log.w(AppViewModel.TAG, "resolveApkDigest: no .sha256 asset for $assetName")
        return null
    }
    val fromAsset = fetchReleaseSha256(sha256AssetUrl, proxyEnabled, proxyHost)
    if (fromAsset != null) {
        Log.i(AppViewModel.TAG, "resolveApkDigest: fallback to release .sha256 asset for $assetName")
    } else {
        Log.w(AppViewModel.TAG, "resolveApkDigest: .sha256 asset unavailable for $assetName")
    }
    return fromAsset
}

/**
 * 读取 Release 里 `<apk>.sha256` 资产的内容（首列 64 位十六进制），加速优先、直连兜底。
 * 该资产与 APK 同级发布、按「APK 名 + .sha256」命名，换版本或换 ABI 命名都自动跟随。
 */
internal fun fetchReleaseSha256(
    sha256AssetUrl: String,
    proxyEnabled: Boolean,
    proxyHost: String
): ApkDigestInfo? {
    if (!GithubProxy.isGithubUrl(sha256AssetUrl)) {
        Log.w(AppViewModel.TAG, "fetchReleaseSha256: not a GitHub url: $sha256AssetUrl")
        return null
    }
    val plan = githubChannelPlan(sha256AssetUrl, proxyEnabled, proxyHost)
    val result = fetchThroughChannels(plan) { target ->
        val hex = httpGetText(target.url).trim().split(Regex("\\s+")).firstOrNull()?.lowercase()
        if (hex == null || hex.length != 64 || hex.any { it !in '0'..'9' && it !in 'a'..'f' }) {
            throw IllegalStateException("校验文件格式不正确")
        }
        hex
    }
    logChannelResult("读取 APK 校验值(.sha256)", result)
    val hex = result.body ?: return null
    return ApkDigestInfo(hex, result.viaProxy)
}

/**
 * 从 Release 资产里挑出与设备 ABI 匹配的 Android APK。
 *
 * 命名规则：`GuangYu-Android-<版本>-<abi>.apk`（历史版本还有 `-arm64-v8a.apk` 等写法），
 * 通用包为 `GuangYu-Android.apk` / `GuangYu-Android-universal.apk`（无 ABI 后缀）。
 * 先选通用包，再按设备 ABI 优先顺序匹配；都不匹配返回 null，由调用方决定兜底。
 */
internal fun pickAndroidApk(
    apks: List<Pair<String, String>>,
    deviceAbis: List<String>
): Pair<String, String>? {
    if (apks.isEmpty()) return null
    apks.firstOrNull { (name, _) -> abiOfAsset(name) == null }?.let { return it }
    for (abi in deviceAbis) {
        apks.firstOrNull { (name, _) -> abiOfAsset(name) == abi }?.let { return it }
    }
    return null
}

/** 从 APK 文件名解析它服务的 ABI；无 ABI 后缀（通用包）返回 null */
internal fun abiOfAsset(assetName: String): String? {
    val name = assetName.lowercase()
    return when {
        // 顺序敏感：x86_64 必须早于 x86，arm64 必须早于 arm32
        name.contains("-x86_64") || name.contains("-x64") -> "x86_64"
        name.contains("-x86") -> "x86"
        name.contains("-arm64") || name.contains("-aarch64") -> "arm64-v8a"
        name.contains("-armeabi-v7a") || name.contains("-arm32") || name.contains("-armv7") ->
            "armeabi-v7a"
        else -> null
    }
}

/**
 * 没有可用摘要时的兜底校验：APK 的签名证书必须与当前安装包一致。
 * 签名不一致的包系统也装不上（不同签名的覆盖安装会被拒绝），这里提前拦下并给出原因。
 */
@Suppress("DEPRECATION")
internal fun apkSignerMatchesInstalled(app: Application, apkFile: File): Boolean {
    return try {
        val pm = app.packageManager
        val flags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            PackageManager.GET_SIGNING_CERTIFICATES
        } else {
            PackageManager.GET_SIGNATURES
        }
        val archive = pm.getPackageArchiveInfo(apkFile.absolutePath, flags) ?: run {
            Log.w(AppViewModel.TAG, "apkSignerMatchesInstalled: cannot parse apk")
            return false
        }
        val archiveSigners = signerSha256Set(archive)
        val installedSigners = signerSha256Set(pm.getPackageInfo(app.packageName, flags))
        Log.i(
            AppViewModel.TAG,
            "apkSignerMatchesInstalled: archive=${archiveSigners.size} installed=${installedSigners.size} " +
                "matched=${archiveSigners.any { it in installedSigners }}"
        )
        archiveSigners.isNotEmpty() && installedSigners.isNotEmpty() &&
            archiveSigners.any { it in installedSigners }
    } catch (e: Exception) {
        Log.w(AppViewModel.TAG, "apkSignerMatchesInstalled failed: ${e.message}")
        false
    }
}

@Suppress("DEPRECATION")
internal fun signerSha256Set(info: PackageInfo): Set<String> {
    val digests = mutableSetOf<String>()
    fun add(sig: android.content.pm.Signature?) {
        if (sig == null) return
        val md = java.security.MessageDigest.getInstance("SHA-256")
        digests.add(md.digest(sig.toByteArray()).joinToString("") { "%02x".format(it) })
    }
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
        info.signingInfo?.let { signing ->
            signing.apkContentsSigners?.forEach { add(it) }
            signing.signingCertificateHistory?.forEach { add(it) }
        }
    } else {
        info.signatures?.forEach { add(it) }
    }
    return digests
}

/** 计算文件 SHA-256（小写十六进制） */
internal fun sha256Hex(file: File): String {
    val digest = java.security.MessageDigest.getInstance("SHA-256")
    file.inputStream().use { input ->
        val buffer = ByteArray(8192)
        while (true) {
            val read = input.read(buffer)
            if (read <= 0) break
            digest.update(buffer, 0, read)
        }
    }
    return digest.digest().joinToString("") { "%02x".format(it) }
}

internal fun AppViewModel.isNewerVersion(current: String, latest: String): Boolean {
    return try {
        // 清理版本号中的非数字前缀（如 v1.0.0）
        val cleanCurrent = current.trim().trimStart('v', 'V')
        val cleanLatest = latest.trim().trimStart('v', 'V')
        val currentParts = cleanCurrent.split(".").map { it.toIntOrNull() ?: 0 }
        val latestParts = cleanLatest.split(".").map { it.toIntOrNull() ?: 0 }
        val maxLen = maxOf(currentParts.size, latestParts.size)
        val c = currentParts + List(maxLen - currentParts.size) { 0 }
        val l = latestParts + List(maxLen - latestParts.size) { 0 }
        for (i in 0 until maxLen) {
            if (l[i] > c[i]) return true
            if (l[i] < c[i]) return false
        }
        false
    } catch (e: Exception) {
        Log.w(AppViewModel.TAG, "Version comparison failed: current=$current latest=$latest")
        false
    }
}

internal fun AppViewModel.toggleOpenUrlDialog() {
    _openUrlDialogOpen.value = !_openUrlDialogOpen.value
    if (!_openUrlDialogOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.toggleMappingPanel() {
    _mappingPanelOpen.value = !_mappingPanelOpen.value
    if (_mappingPanelOpen.value) {
        loadMappings()
    } else {
        showControlsAutoHide()
    }
}

internal fun AppViewModel.toggleAvSyncPanel() {
    _avSyncPanelOpen.value = !_avSyncPanelOpen.value
    if (_avSyncPanelOpen.value) {
        startAvSyncSampling()
    } else {
        stopAvSyncSampling()
        stopSubSync()
        showControlsAutoHide()
    }
}

internal fun AppViewModel.toggleNetworkPanel() {
    _networkPanelOpen.value = !_networkPanelOpen.value
    if (!_networkPanelOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.toggleLanSyncPanel() {
    _lanSyncPanelOpen.value = !_lanSyncPanelOpen.value
    if (!_lanSyncPanelOpen.value) showControlsAutoHide()
}

/**
 * 打开 WEB 管理端：入口就在「订阅源管理」面板顶部那一排（局域网管理 / 二维码），
 * 这里复用同一条链路——打开面板，服务没跑就顺手启动，面板里直接出现访问地址与二维码。
 */
internal fun AppViewModel.openWebAdminPanel() {
    if (!_sourceManagerOpen.value) toggleSourceManager()
    if (!_adminServerRunning.value) toggleAdminServer()
}

internal fun AppViewModel.toggleGithubProxyPanel() {
    _githubProxyPanelOpen.value = !_githubProxyPanelOpen.value
    if (!_githubProxyPanelOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.toggleToolsPanel() {
    _toolsPanelOpen.value = !_toolsPanelOpen.value
    if (!_toolsPanelOpen.value) showControlsAutoHide()
}

internal fun AppViewModel.toggleScanPanel() {
    _scanPanelOpen.value = !_scanPanelOpen.value
    if (!_scanPanelOpen.value) {
        // 关闭面板时停止轮询（扫描本身仍在后台继续）
        stopScanPolling()
        showControlsAutoHide()
    } else {
        // 打开面板时刷新一次状态（若仍在运行则启动轮询）
        refreshScanStatusOnce()
    }
}

internal fun AppViewModel.startScan(
    baseUrl: String, timeout: Int = 10, threads: Int = 4,
    engine: String = "probe", retry: Boolean = false, append: Boolean = false
) {
    if (baseUrl.isBlank()) {
        showOsd("扫描", "请输入基础 URL")
        return
    }
    viewModelScope.launch {
        _scanLoading.value = true
        _scanError.value = ""
        if (!append) _scanResults.value = emptyList()
        val result = repository.startScan(baseUrl, timeout, threads, engine, retry, append)
        _scanLoading.value = false
        result.onSuccess { started ->
            if (started) {
                showOsd("扫描", "已启动")
                startScanPolling()
            } else {
                _scanError.value = "扫描已在运行"
                showOsd("扫描", "扫描已在运行")
            }
        }.onFailure { e ->
            _scanError.value = e.message ?: "启动失败"
            showOsd("扫描", "启动失败: ${e.message}")
        }
    }
}

internal fun AppViewModel.stopScan() {
    viewModelScope.launch {
        val result = repository.stopScan()
        result.onSuccess {
            showOsd("扫描", "已停止")
        }.onFailure { e ->
            showOsd("扫描", "停止失败: ${e.message}")
        }
    }
}

internal fun AppViewModel.refreshScanStatusOnce() {
    viewModelScope.launch {
        val status = repository.getScanStatus().getOrNull()
        if (status == null) return@launch
        _scanStatus.value = status
        if (status.running) {
            startScanPolling()
        } else if (status.scanned > 0 && _scanResults.value.isEmpty()) {
            // 已完成的扫描但结果未加载，加载结果
            repository.getScanResults().onSuccess { _scanResults.value = it }
        }
    }
}

internal fun AppViewModel.loadScanResultsCache() {
    if (_scanResults.value.isEmpty()) {
        viewModelScope.launch {
            repository.getScanResults().onSuccess { results ->
                if (results.isNotEmpty()) {
                    _scanResults.value = results
                }
            }
        }
    }
}

/** 媒体信息探测失败退避记录：连续失败次数 + 下次可再探时刻 */
internal data class MediaInfoBackoff(val attempts: Int, val nextAt: Long)

/**
 * 媒体信息（分辨率/帧率/编码/码率/响应耗时）：改用离屏探针。
 *
 * 改造前每个频道要开三条连接：MMR 取帧（预览图那条）、MMR 读元数据、HEAD 测延迟。
 * 现在一条探针连接一次拿全——建连耗时即响应耗时，不再单独发 HEAD；
 * 同 URL 去重与并发上限由 [forEachProbed] 统一兜住，播放会话期间整体挂起。
 *
 * 这个函数会被三个入口在「进页面」时各调一次（竖屏频道页、横屏首页、播放页），
 * 因此必须满足两条：
 * 1. **单飞**：已有任务在跑就直接合并，绝不 cancel 重来；
 * 2. **记住失败**：探测失败的频道不进 [_mediaInfoMap]，若不单独记退避，
 *    每进一次页面就把同样几百条重新探一遍——一轮十几分钟，进度条在同一段
 *    数字上反复回退，看起来就是「卡在 N/497 不动」。
 */
internal fun AppViewModel.fetchMediaInfoForChannels(channelsToFetch: List<IptvChannel>) {
    if (mediaInfoJob?.isActive == true) {
        Log.i(AppViewModel.TAG, "fetchMediaInfoForChannels: 已有任务在跑，本次触发合并")
        return
    }
    mediaInfoJob = viewModelScope.launch {
        val now = System.currentTimeMillis()
        // 正在播放/正在起播的同一 URL 不另开连接：mpv 正在建 FCC 会话，再开一条会抢单播配额；
        // 已拿到徽章的、以及还在失败退避期内的都不再重探
        val todo = channelsToFetch.filter { ch ->
            ch.url.isNotEmpty() && ch.url != currentPlaybackUrl &&
                // 本地条目：content:// 没有路径可交给探针，已判定失效的也不必再探。
                // 这两类探下去只会得到一次假失败（连不上），本地可读性由 LocalMediaValidity 判定
                isProbeCandidate(ch.url) && !isLocalMediaInvalid(ch.url) &&
                !_mediaInfoMap.value.containsKey(ch.url) &&
                (mediaInfoBackoff[ch.url]?.nextAt ?: 0L) <= now &&
                // 主机正在熔断期：这一批不必把它排进来，等冷却后再在别的批次里补
                !ProbeHostBreaker.isTripped(ch.url)
        }
        if (todo.isEmpty()) {
            Log.i(
                AppViewModel.TAG,
                "fetchMediaInfoForChannels: 无需探测，${channelsToFetch.size} 条全部命中缓存或在退避期"
            )
            return@launch
        }
        val progressOwner = Any().also { thumbnailTaskOwner = it }
        var done = 0
        val total = todo.size
        _thumbnailGenProgress.value = Pair(0, total)
        publishTaskProgress(progressOwner, TaskScope.CHANNEL_LIST, "正在读取频道信息", 0, total)
        val scanOwner = Any()
        PlaybackScanGate.setRemainingProvider(scanOwner) { (total - done).coerceAtLeast(0) }
        try {
            forEachProbed(
                items = todo,
                urlOf = { it.url },
                // 只要元数据：不建解码器、不取帧，成本远低于预览图那条
                probe = { ch ->
                    probeQuietly(ch.url, wantFrame = false, maxEdge = 0, source = "mediainfo")
                },
                handle = { ch, result ->
                    // 本地条目不记「响应耗时」：本机文件打开耗时不是网络延迟
                    if (result.connectMs > 0 && !isLocalMediaUrl(ch.url)) {
                        _liveLatencyMap.value = _liveLatencyMap.value.toMutableMap().apply {
                            put(ch.url, result.connectMs.toInt())
                        }
                    }
                    // 健康角标直接消费探针结论：可播放 / 超时 / 连不上 / 无媒体；
                    // 本地条目不印网络结论（见 probeHealthOf）
                    probeHealthOf(ch.url, result.outcome)?.let { health ->
                        if (_probeHealth.value[ch.url] != health) {
                            _probeHealth.value = _probeHealth.value.toMutableMap().apply { put(ch.url, health) }
                        }
                    }
                    val badges = result.mediaInfoBadges()
                    if (badges.isNotEmpty()) {
                        _mediaInfoMap.value = _mediaInfoMap.value.toMutableMap().apply {
                            put(ch.url, badges)
                        }
                        mediaInfoBackoff.remove(ch.url)
                    } else if (result.outcome.shouldBackoff()) {
                        // 连不上 / 连上但无媒体：不进徽章缓存，但要记住这次失败并按次数退避，
                        // 否则下一次进页面又会把这批死链全量重探一遍
                        val attempts = (mediaInfoBackoff[ch.url]?.attempts ?: 0) + 1
                        val waitMs = mediaInfoBackoffMs(attempts)
                        mediaInfoBackoff[ch.url] = MediaInfoBackoff(attempts, System.currentTimeMillis() + waitMs)
                        TraceLog.event(
                            "mediainfo",
                            "探测无元数据 outcome=${result.outcome} 连续第 ${attempts} 次，" +
                                "${waitMs / 1000}s 内不再重探",
                            ch.url
                        )
                    }
                },
                onProgress = { progress, _ ->
                    done = progress
                    _thumbnailGenProgress.value = Pair(done, total)
                    publishTaskProgress(progressOwner, TaskScope.CHANNEL_LIST, "正在读取频道信息", done, total)
                },
            )
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w(AppViewModel.TAG, "fetchMediaInfoForAll: 批次异常 ${e.message}")
        } finally {
            PlaybackScanGate.clearRemainingProvider(scanOwner)
            _thumbnailGenProgress.value = null
            finishTaskProgress(progressOwner)
            if (thumbnailTaskOwner === progressOwner) thumbnailTaskOwner = null
            Log.i(AppViewModel.TAG, "fetchMediaInfoForAll: done, $done/$total")
        }
    }
}

/** 媒体信息探测失败退避：1min → 5min → 30min 封顶（同一批死链不必每轮重探） */
private fun mediaInfoBackoffMs(attempts: Int): Long = when {
    attempts <= 1 -> 60_000L
    attempts == 2 -> 300_000L
    else -> 1_800_000L
}

/**
 * 这条结论该不该记进退避。
 *
 * CANCELLED（播放抢占/任务收尾/熔断跳过）说明这条频道根本没跑完，不能算失败：
 * 记进退避会让几百条正常频道被误标成「超时」并在屏幕上挂 60s 不退。
 * UNSUPPORTED（udp/rtp 无连接协议）重探也不会变好，同样不记。
 */
private fun ProbeOutcome.shouldBackoff(): Boolean = when (this) {
    ProbeOutcome.TIMEOUT, ProbeOutcome.UNREACHABLE, ProbeOutcome.NO_MEDIA -> true
    else -> false
}

internal fun AppViewModel.startScanPolling() {
    scanPollJob?.cancel()
    scanPollJob = viewModelScope.launch {
        while (isActive) {
            delay(800)
            val statusResult = repository.getScanStatus()
            val status = statusResult.getOrNull()
            if (status == null) {
                _scanError.value = statusResult.exceptionOrNull()?.message ?: "状态查询失败"
                break
            }
            _scanStatus.value = status
            // 每次轮询都获取最新结果（实时显示，不需等扫描结束）
            repository.getScanResults().onSuccess { _scanResults.value = it }
            if (!status.running) {
                // 校验已有频道时结果写回频道列表，需要刷新一次
                if (status.mode == "validate") {
                    loadChannels()
                }
                showOsd(
                    "扫描",
                    "完成: 共 ${status.total}，有效 ${status.valid}，" +
                        "疑似 ${status.suspected}，无效 ${status.invalid}"
                )
                break
            }
        }
    }
}

internal fun AppViewModel.stopScanPolling() {
    scanPollJob?.cancel()
    scanPollJob = null
}

internal fun AppViewModel.deleteScanResult(url: String) {
    _scanResults.value = _scanResults.value.filterNot { it.url == url }
}

internal fun AppViewModel.clearScanResults() {
    _scanResults.value = emptyList()
}

internal fun AppViewModel.startValidate(
    timeout: Int = 10,
    threads: Int = 4,
    engine: String = "auto"
) {
    viewModelScope.launch {
        _scanLoading.value = true
        _scanError.value = ""
        val result = repository.startValidate(timeout, threads, engine)
        _scanLoading.value = false
        result.onSuccess { started ->
            if (started) {
                showOsd("验证", "已启动频道验证")
                startScanPolling()
            } else {
                _scanError.value = "扫描/验证已在进行中"
                showOsd("验证", "扫描/验证已在进行中")
            }
        }.onFailure { e ->
            _scanError.value = e.message ?: "启动失败"
            showOsd("验证", "启动失败: ${e.message}")
        }
    }
}

internal fun AppViewModel.updateChannel(idx: Int, fields: Map<String, String>) {
    viewModelScope.launch {
        val result = repository.updateChannel(idx, fields)
        result.onSuccess {
            showOsd("编辑", "已保存")
            loadChannels()
        }.onFailure { e ->
            showOsd("编辑", "保存失败: ${e.message}")
        }
    }
}

internal fun AppViewModel.exportScanResultsAsM3u() {
    val validResults = _scanResults.value.filter { it.valid }
    if (validResults.isEmpty()) {
        showOsd("导出", "无有效频道可导出")
        return
    }

    viewModelScope.launch {
        try {
            val channelCount = validResults.size
            val ts = java.text.SimpleDateFormat("yyyyMMdd_HHmmss", java.util.Locale.CHINA)
                .format(java.util.Date())
            val filename = "scan_$ts.m3u"
            // M3U 拼装与写盘都是 CPU/磁盘操作：整个导出流程放到 IO 线程，
            // 导出大量扫描结果时不再卡住主线程。
            val (written, direct) = withContext(Dispatchers.IO) {
                // 直接从前端 scanResults 构造 M3U 内容，不依赖后端 getM3uText
                val m3uText = buildString {
                    appendLine("#EXTM3U")
                    for (result in validResults) {
                        val name = result.name.ifBlank { result.url }
                        val group = result.group.ifBlank { "扫描结果" }
                        appendLine("#EXTINF:-1 tvg-name=\"$name\" group-title=\"$group\",$name")
                        appendLine(result.url)
                    }
                }
                val app = getApplication<Application>()
                val exported = writeExportFile(filename, m3uText.toByteArray())
                val ok = if (exported != null) {
                    true
                } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    val resolver = app.contentResolver
                    val values = ContentValues().apply {
                        put(MediaStore.MediaColumns.DISPLAY_NAME, filename)
                        put(MediaStore.MediaColumns.MIME_TYPE, "audio/x-mpegurl")
                        put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
                    }
                    val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                    if (uri == null) false
                    else {
                        resolver.openOutputStream(uri)?.use { it.write(m3uText.toByteArray()) } ?: false
                        true
                    }
                } else {
                    @Suppress("DEPRECATION")
                    val dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
                    if (!dir.exists()) dir.mkdirs()
                    File(dir, filename).writeText(m3uText)
                    true
                }
                Pair(ok, exported)
            }
            if (written) {
                val where = direct?.absolutePath ?: "Downloads/$filename"
                showOsd("导出", "已保存到 $where（$channelCount 个频道）")
                Log.i(AppViewModel.TAG, "Scan results exported to $where ($channelCount channels)")
            } else {
                showOsd("导出", "保存失败")
            }
        } catch (e: Exception) {
            Log.e(AppViewModel.TAG, "exportScanResultsAsM3u failed", e)
            showOsd("导出", "导出失败: ${e.message}")
        }
    }
}

internal fun AppViewModel.importScanResultsToChannels(includeSuspected: Boolean = false) {
    // 默认只收确证有效；用户勾选「含疑似」后把疑似档一并导入
    val usableResults = _scanResults.value.filter {
        if (includeSuspected) it.isUsable else it.isConfirmed
    }
    if (usableResults.isEmpty()) {
        // OSD 在竖屏不渲染、面板打开时也可能被盖住，这里同时写面板内错误位并补 Toast，
        // 避免用户点了导入完全没有任何反馈。
        val msg = if (includeSuspected) "无可导入频道" else "无有效频道可导入（疑似频道需先勾选「含疑似」）"
        _scanError.value = msg
        showOsd("导入", msg)
        toastScanImport(msg)
        return
    }

    viewModelScope.launch {
        _scanLoading.value = true
        _scanError.value = ""
        try {
            // 扫描结束时后端已把有效频道并入频道列表，这里按归一化地址剔除已存在项，
            // 避免「扫描自动入库 + 导入」产生重复条目
            val existingKeys = fetchChannelUrlKeys()
            val seenKeys = HashSet<String>()
            val pending = mutableListOf<ScanResult>()
            for (result in usableResults) {
                val key = normalizeScanUrl(result.url)
                if (key.isEmpty() || !seenKeys.add(key) || key in existingKeys) continue
                pending.add(result)
            }
            if (pending.isEmpty()) {
                val msg = "扫描结果已在频道列表中，无需重复导入"
                _scanError.value = msg
                showOsd("导入", msg)
                toastScanImport(msg)
                return@launch
            }

            // 构造 M3U 格式内容
            val m3uContent = buildString {
                appendLine("#EXTM3U")
                for (result in pending) {
                    val name = result.name.ifBlank { result.url }
                    val group = result.group.ifBlank { "扫描结果" }
                    appendLine("#EXTINF:-1 tvg-name=\"$name\" group-title=\"$group\",$name")
                    appendLine(result.url)
                }
            }

            // 扫描结果单独一条本地列表，名称带导入时间便于区分多次导入
            val stamp = SimpleDateFormat("MM-dd HH:mm", java.util.Locale.getDefault()).format(java.util.Date())
            val importResult = repository.importChannels(m3uContent, "扫描结果 $stamp")
            importResult.onSuccess { (count, _) ->
                // 刷新频道列表，并切到「本地」页签（导入的扫描频道 source 为空，只出现在本地页签）
                loadChannels()
                loadLocalSources()
                setChannelsTab(ChannelTab.LOCAL)
                showOsd("导入", "已导入 $count 个频道到播放列表")
                Log.i(AppViewModel.TAG, "importScanResultsToChannels: imported $count channels")
            }.onFailure { e ->
                showOsd("导入", "导入失败: ${e.message}")
                Log.e(AppViewModel.TAG, "importScanResultsToChannels failed", e)
            }
        } catch (e: Exception) {
            Log.e(AppViewModel.TAG, "importScanResultsToChannels failed", e)
            showOsd("导入", "导入失败: ${e.message}")
        } finally {
            _scanLoading.value = false
        }
    }
}

/** 导入扫描结果时的可见提示：OSD 在竖屏不渲染、面板内也容易被盖住，补一条 Toast */
private fun AppViewModel.toastScanImport(message: String) {
    runCatching {
        android.widget.Toast.makeText(
            getApplication(), message, android.widget.Toast.LENGTH_SHORT
        ).show()
    }
}

/** 与 Python 端 services/channel_dedup_service.normalize_stream_url 同口径的地址归一化 */
private fun normalizeScanUrl(raw: String): String {
    var u = raw.trim()
    if (u.contains('$')) u = u.substringBefore('$')
    u = u.trimEnd(',', ' ').trim()
    if (u.isEmpty()) return ""
    val schemeEnd = u.indexOf("://")
    if (schemeEnd <= 0) return u.lowercase()
    val scheme = u.substring(0, schemeEnd).lowercase()
    var rest = u.substring(schemeEnd + 3)
    val hash = rest.indexOf('#')
    if (hash >= 0) rest = rest.substring(0, hash)
    val authorityEnd = rest.indexOfFirst { it == '/' || it == '?' }
    val authority = (if (authorityEnd >= 0) rest.substring(0, authorityEnd) else rest).lowercase()
    if (authority.isEmpty()) return u.lowercase()
    val tail = if (authorityEnd >= 0) rest.substring(authorityEnd) else ""
    return "$scheme://$authority$tail"
}

/** 拉取 Python 侧当前频道列表的所有播放地址归一化键（扫描结束会直接入库，必须以服务端为准） */
private suspend fun AppViewModel.fetchChannelUrlKeys(): Set<String> {
    val keys = HashSet<String>()
    var page = 1
    var fetched = 0
    var total = Int.MAX_VALUE
    while (fetched < total) {
        val loaded = repository.getChannels(page = page, size = 1_000).getOrNull() ?: break
        if (loaded.channels.isEmpty()) break
        total = loaded.total
        fetched += loaded.channels.size
        for (c in loaded.channels) {
            val key = normalizeScanUrl(c.url)
            if (key.isNotEmpty()) keys.add(key)
        }
        page++
    }
    return keys
}



internal fun AppViewModel.setSelectedSource(source: String) {
    _selectedSource.value = source
    _selectedGroup.value = ""  // 切换订阅源时重置分组
}

