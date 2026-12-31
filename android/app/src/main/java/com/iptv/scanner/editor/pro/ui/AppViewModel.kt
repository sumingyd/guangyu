package com.iptv.scanner.editor.pro.ui

import android.app.Application
import android.app.DownloadManager
import android.content.BroadcastReceiver
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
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
import com.iptv.scanner.editor.pro.ui.tv.TvOverlay
import com.iptv.scanner.editor.pro.ui.tv.TvOverlayState
import com.iptv.scanner.editor.pro.ui.tv.TvOverlays
import com.iptv.scanner.editor.pro.data.GithubProxy
import com.iptv.scanner.editor.pro.data.GithubChannelTarget
import com.iptv.scanner.editor.pro.data.GithubProxySettings
import com.iptv.scanner.editor.pro.data.IptvEpgList
import com.iptv.scanner.editor.pro.data.IptvEpgProgram
import com.iptv.scanner.editor.pro.data.IptvEpgSource
import com.iptv.scanner.editor.pro.data.IptvGroup
import com.iptv.scanner.editor.pro.data.IptvRepository
import com.iptv.scanner.editor.pro.data.IptvSource
import com.iptv.scanner.editor.pro.data.IptvLocalSource
import com.iptv.scanner.editor.pro.data.IptvStatus
import com.iptv.scanner.editor.pro.data.LogoFallbackBus
import com.iptv.scanner.editor.pro.data.MappingEntry
import com.iptv.scanner.editor.pro.data.MusicPlayMode
import com.iptv.scanner.editor.pro.data.ReminderItem
import com.iptv.scanner.editor.pro.data.RecentEntry
import com.iptv.scanner.editor.pro.data.ResumeItem
import com.iptv.scanner.editor.pro.data.BookmarkItem
import com.iptv.scanner.editor.pro.data.ChannelPlayerSettings
import com.iptv.scanner.editor.pro.data.ScanResult
import com.iptv.scanner.editor.pro.data.ScanStatus
import com.iptv.scanner.editor.pro.data.SubtitleItem
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.mpv.MpvController
import com.iptv.scanner.editor.pro.mpv.SurfaceReuse4kVerdict
import com.iptv.scanner.editor.pro.player.CatchupHelper
import com.iptv.scanner.editor.pro.player.CatchupProgram
import com.iptv.scanner.editor.pro.player.ExoPlayerWrapper
import com.iptv.scanner.editor.pro.player.FccService
import com.iptv.scanner.editor.pro.player.PlayMode
import com.iptv.scanner.editor.pro.player.StreamGuardBridge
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

data class ChannelDisplayInfo(
    val name: String = "",
    val logo: String = "",
    val group: String = "",
    val idx: Int = -1,
    val isLocal: Boolean = false
)

sealed class InitState {
    object Idle : InitState()
    object Initializing : InitState()
    data class Ready(val status: IptvStatus) : InitState()
    data class Failed(val message: String) : InitState()
}

enum class ChannelTab { SUB, LOCAL, FAV, HIST }

// 顺序即底栏顺序：频道 / 收藏 / 配置 / 工具 / 设置（配置承载本地/订阅源/EPG 源）
enum class PortraitTab { CHANNELS, FAVORITES, CONFIG, TOOLS, SETTINGS }

enum class ListViewMode { LIST, THUMBNAIL }

/** 首页频道视图模式：频道列表 / 电视节目单 / 音乐播放 */
enum class HomeChannelView(val key: String, val label: String) {
    CHANNELS("channels", "频道列表"),
    EPG("epg", "电视节目单"),
    MUSIC("music", "音乐播放");

    companion object {
        fun fromKey(key: String): HomeChannelView = entries.firstOrNull { it.key == key } ?: CHANNELS
    }
}

enum class ListSourceTab { SUBSCRIPTION, LOCAL }

data class OsdInfo(val title: String, val subtitle: String = "", val extra: String = "")

data class LyricsLine(val time: Long, val text: String)

enum class FileBrowserMode { PLAYLIST, MEDIA }

enum class SourceTab { PLAYLIST, EPG }

/** 播放页下半部分页签索引（订阅频道模式）：0=分类 1=频道 2=节目 3=信息 */
internal const val PLAYER_PANEL_TAB_CHANNEL = 1

sealed class UpdateState {
    object Idle : UpdateState()
    object Checking : UpdateState()
    /**
     * digest 来自加速通道或直连的资产摘要 / `.apk.sha256` 资产；
     * 取不到时为 null。[digestViaProxy] 为 true 表示经加速通道取得，安装前额外比对签名。
     */
    data class UpdateAvailable(
        val latestVersion: String,
        val downloadUrl: String,
        val releaseUrl: String,
        val digest: String?,
        val digestViaProxy: Boolean = false
    ) : UpdateState()
    object UpToDate : UpdateState()
    data class Error(val message: String) : UpdateState()
}

sealed class ApkDownloadState {
    object Idle : ApkDownloadState()
    data class Downloading(val progress: Int) : ApkDownloadState()  // 0-100
    object Completed : ApkDownloadState()
    data class Error(val message: String) : ApkDownloadState()
}

enum class EpgTimelineRange { ALL, FAVORITES, CURRENT_GROUP }

data class EpgTimelineRow(
    val channelIdx: Int,
    val channelName: String,
    /** 显示名：同名多路流追加分辨率后缀（channelName 仍是身份兜底用的原始名称） */
    val displayName: String = "",
    val programs: List<IptvEpgProgram>,
    /** 节目数据是否已加载（懒加载骨架行=false，可见窗口内由 ensureEpgTimelineRowsLoaded 填充） */
    val programsLoaded: Boolean = true
)

enum class SearchScope { ALL, CHANNELS, PROGRAMS }

sealed class SearchResult {
    data class ChannelResult(val idx: Int, val channel: IptvChannel) : SearchResult()
    data class ProgramResult(
        val channelIdx: Int,
        val channelName: String,
        val program: IptvEpgProgram
    ) : SearchResult()
}

enum class HdrMode { DISABLE, TONEMAP, PASSTHROUGH }

/** 运动补偿/细节增强在回读校验后被证实未生效的状态 */
data class FilterEnhancementIssue(
    val motionCompensation: Boolean = false,
    val detailEnhance: Boolean = false,
    /** 是否允许给用户提供「切换解码方式」入口（arm32 电视/黑名单/已是软解时为 false） */
    val switchable: Boolean = false,
)

/** 播放页的滤镜未生效提示；targetVo/targetHwdec 是用户确认后要切换到的组合 */
data class FilterSupportPrompt(
    val message: String,
    val switchable: Boolean,
    val targetVo: String,
    val targetHwdec: String,
)

class AppViewModel(app: Application) : AndroidViewModel(app) {

    internal val repository = IptvRepository.getInstance()
    internal val userPrefs = UserPrefs.getInstance().also { it.init(app) }
    internal val fccService = FccService()

// 播放器架构：MPV / ExoPlayer 两内核可切换，每种内核都支持硬解/软解
//
// - mpvSingleton：MpvController 单例（MPVLib.create 只能调一次，需复用）
// - exoWrapper：ExoPlayerWrapper 实例（通过 setHardwareDecode 切换硬解/软解）
// - mpv：公共字段（类型为 Player 接口），当前活跃的播放器实例
// - playerType：当前播放器类型（MPV / EXO）
// - playerCapabilities：当前播放器能力（UI 据此决定哪些功能面板可用）
//
// 切换播放器类型时：
// 1. 停止当前播放器并 detach View
// 2. 切换 _player 到新播放器实例
// 3. MainPlayerScreen 根据 playerType 创建对应的 View（MPVView / PlayerView）
// 4. 新 View 的 factory 中调用 player.attachView(view) 绑定
    internal val mpvSingleton: MpvController = MpvController.getInstance()
    internal var exoWrapper: ExoPlayerWrapper? = null

    internal val _playerType = MutableStateFlow(
        PlayerType.fromName(userPrefs.getPlayerType())
    )
    val playerType: StateFlow<PlayerType> = _playerType.asStateFlow()

    /** 内核切换后待播放的 URL（延迟播放机制：等 Compose 重建视图后再 playFile） */
    internal val _pendingSwitchPlayUrl = MutableStateFlow("")
    val pendingSwitchPlayUrl: StateFlow<String> = _pendingSwitchPlayUrl.asStateFlow()

    /**
     * Surface 重置令牌：自增后 MainPlayerScreen 丢弃当前播放器 View，重建一个新的
     * SurfaceView（新的 Surface / BufferQueue）。
     *
     * 触发场景（Realtek 系解码器实测）：
     * - 同一 Surface 上连续两次 4K 会话，MediaCodec configure 返回 0x80001000
     * - 切换渲染路径（vo）与屏幕旋转后复用旧 Surface
     */
    internal val _surfaceResetToken = MutableStateFlow(0)
    val surfaceResetToken: StateFlow<Int> = _surfaceResetToken.asStateFlow()

    /** 当前 SurfaceView 上已经开始的 4K 会话数（Surface 重建后清零） */
    private var surface4kSessions = 0

    /** 已记录的 4K 会话标识，避免同一会话内 fileLoaded/尺寸抖动反复触发判定 */
    private var surface4kSessionKey: String? = null

    /** 当前 Surface 上「判定失败后重建」的机会是否已用掉（每个 Surface 至多一次） */
    private var surface4kRebuildUsed = false

    /** 重建后的复检也未通过：说明重建救不了这台机器，后续不再重建，避免来回重建 */
    private var surface4kRebuildDisabled = false

    /** 下一次 4K 会话是「重建后的复检」而不是普通换台 */
    private var surface4kVerifyPending = false

    /** 请求重建 SurfaceView（重建后 4K 会话计数清零，新 Surface 从头计数） */
    fun requestSurfaceReset(reason: String) {
        surface4kSessions = 0
        surface4kSessionKey = null
        surface4kRebuildUsed = false
        surface4kVerifyPending = false
        _surfaceResetToken.value = _surfaceResetToken.value + 1
        Log.w(TAG, "requestSurfaceReset: reason=$reason token=${_surfaceResetToken.value}")
    }

    /**
     * 记录一次 4K 会话（sessionKey 通常取「内核:播放地址」）。
     *
     * 旧策略是「同一 Surface 上第二次 4K 会话就直接拆 SurfaceView 重建」，代价是
     * 每次 4K→4K 换台都先闪一下新台画面、再黑约 1.5s。新策略改为**先尝试**：
     * 正常换台沿用原 Surface，只有明确失败（无首帧超时 / 硬解退化成软解）才重建一次，
     * 重建后自动重新 loadfile，并复检结果；复检再失败就停手（不再来回重建）。
     *
     * 1080P 会话不参与（由 MainPlayerScreen 用 videoHeight>=2160 过滤），
     * Exo 内核沿用原策略（其自身另有 4K 首帧看门狗）。
     */
    fun noteSurface4kSession(sessionKey: String) {
        if (sessionKey.isEmpty() || sessionKey == surface4kSessionKey) return
        surface4kSessionKey = sessionKey
        surface4kSessions++
        val url = sessionKey.substringAfter(':', sessionKey)

        if (_playerType.value != PlayerType.MPV) {
            // Exo 内核：无法用 mpv 属性判定 configure 成败，保持原有的提前重建策略
            if (surface4kSessions >= 2 && !surface4kRebuildDisabled) {
                Log.w(TAG, "noteSurface4kSession: Exo 同 Surface 第 ${surface4kSessions} 次 4K，重建 SurfaceView")
                requestSurfaceReset("consecutive-4k-session")
            }
            return
        }

        val controller = _player.value as? MpvController
        if (controller == null) {
            Log.w(TAG, "noteSurface4kSession: 播放器不是 MpvController，跳过复用判定")
            return
        }

        if (surface4kVerifyPending) {
            surface4kVerifyPending = false
            Log.i(TAG, "surface-reuse-4k: 重建后复检开始 url=$url")
            controller.armSurfaceReuse4kProbe(url) { verdict, detail ->
                when (verdict) {
                    SurfaceReuse4kVerdict.REUSED ->
                        Log.i(TAG, "surface-reuse-4k: 重建后复检通过（$detail）")
                    SurfaceReuse4kVerdict.NEEDS_REBUILD -> {
                        surface4kRebuildDisabled = true
                        Log.w(TAG, "surface-reuse-4k: 重建后仍未正常出画（$detail），后续不再重建")
                    }
                    SurfaceReuse4kVerdict.INCONCLUSIVE ->
                        Log.i(TAG, "surface-reuse-4k: 重建后复检不确定，不再重建（$detail）")
                }
            }
            return
        }

        if (surface4kSessions == 1) {
            Log.i(TAG, "surface-reuse-4k: 本 Surface 首次 4K 会话，直接沿用当前 Surface")
            return
        }
        if (surface4kRebuildDisabled) {
            Log.i(TAG, "surface-reuse-4k: 已判定重建无效，本 Surface 第 ${surface4kSessions} 次 4K 不再重建")
            return
        }
        if (surface4kRebuildUsed) {
            Log.i(TAG, "surface-reuse-4k: 本 Surface 已重建过一次，不再重建")
            return
        }

        Log.i(
            TAG,
            "surface-reuse-4k: 本 Surface 第 ${surface4kSessions} 次 4K 会话，" +
                "先在原 Surface 上尝试配置（不再提前重建）"
        )
        controller.armSurfaceReuse4kProbe(url) { verdict, detail ->
            when (verdict) {
                SurfaceReuse4kVerdict.REUSED ->
                    Log.i(TAG, "surface-reuse-4k: 复用成功，无需重建（$detail）")
                SurfaceReuse4kVerdict.NEEDS_REBUILD -> {
                    surface4kRebuildUsed = true
                    Log.w(TAG, "surface-reuse-4k: 判定失败（$detail），重建 Surface 并重试 loadfile")
                    requestSurfaceReset("4k-reuse-$detail")
                    // 重建后新 Surface 的第一路 4K 用于复检（requestSurfaceReset 已清标记，这里重新置位）
                    surface4kVerifyPending = true
                }
                SurfaceReuse4kVerdict.INCONCLUSIVE ->
                    Log.i(TAG, "surface-reuse-4k: 结论不确定，本次不重建（$detail）")
            }
        }
    }

internal val _player = MutableStateFlow<Player>(
when (_playerType.value) {
PlayerType.MPV -> mpvSingleton
PlayerType.EXO -> {
ExoPlayerWrapper(getApplication()).also {
exoWrapper = it
// 4K 首帧看门狗：SurfaceView 不吐首帧时切 TextureView（仅同一次进程请求一次）
it.onRequestTextureViewFallback = {
    if (exoSurfaceView.value) {
        showOsd("画面输出已切换", "4K 首帧超时，已改用 TextureView 输出")
        setExoSurfaceView(false)
    }
}
// MP2 等音频链路在 EXO 下可能只有画面没有声音：回调此前从未赋值，
// 导致该兜底是死代码。收到后切回 MPV 内核（回调在主线程 Handler 上触发）。
it.onStalledAudio = {
    if (_playerType.value == PlayerType.EXO) {
        showOsd("音频异常", "音频无法解码，已切换到 MPV 内核")
        switchPlayerType(PlayerType.MPV)
    }
}
}
}
}
)

    /** 当前播放器实例（Player 接口类型，UI 用 mpv.xxx 调用 Player 接口方法） */
    val mpv: Player get() = _player.value

    val playerCapabilities: StateFlow<PlayerCapabilities> =
        _player.map { it.capabilities }
            .stateIn(viewModelScope, SharingStarted.Eagerly, mpvSingleton.capabilities)

    // UI 模式（手机触摸 / 平板触摸 / TV 遥控器）
    internal val _uiMode = MutableStateFlow(UiModeDetector.detect(app))
    val uiMode: StateFlow<UiMode> = _uiMode.asStateFlow()

    /** 设置页「界面模式」：自动 / 手机 / 平板 / TV */
    internal val _uiModePref = MutableStateFlow(
        UiModePreference.fromStorage(userPrefs.getUiModePreference())
    )
    val uiModePref: StateFlow<UiModePreference> = _uiModePref.asStateFlow()

    /**
     * 切换界面模式：持久化后立即重算布局，不用重启。
     * 同时清理旧布局的悬浮层，避免侧边栏/底栏状态残留到新布局。
     */
    fun setUiModePreference(pref: UiModePreference) {
        _uiModePref.value = pref
        userPrefs.setUiModePreference(pref.storageValue)
        val old = _uiMode.value
        val next = UiModeDetector.detect(getApplication())
        if (old == next) return
        _uiMode.value = next
        closeAllPanels()
        _landscapeSidebarVisible.value = false
        _stylePickerOpen.value = false
        _stylePreview.value = null
        _controlsVisible.value = false
        _controlsPinned.value = false
        // 切换界面模式等于换一套布局：全屏态按新模式的默认档位重新开始，不带上旧状态
        _fullscreenActive.value = false
        fullscreenOrigin = FullscreenOrigin.NONE
        landscapeSplitPref = userPrefs.getLandscapeSplitMode()
        if (next == UiMode.TV) {
            // TV 无独立首页，且不允许进入分屏
            _landscapeSplitMode.value = false
            _showHome.value = false
        } else {
            _landscapeSplitMode.value = userPrefs.getLandscapeSplitMode()
            // 未选台时回到触摸布局首页；正在播放则停留在播放页
            if (_currentIdx.value < 0) _showHome.value = true
        }
        Log.i("AppViewModel", "uiMode ${old.name} -> ${next.name} (pref=${pref.storageValue})")
    }

    // 初始化状态

    internal val _initState = MutableStateFlow<InitState>(InitState.Idle)
    val initState: StateFlow<InitState> = _initState.asStateFlow()

    internal val _iptvStatus = MutableStateFlow<IptvStatus?>(null)
    val iptvStatus: StateFlow<IptvStatus?> = _iptvStatus.asStateFlow()

    /** 进程启动时间（毫秒）：EPG 自动刷新在启动阶段不介入，避免与 Python 启动期下载并发 */
    internal val processStartedAt = System.currentTimeMillis()

    // 所有属性初始化完成后再启动初始化（Kotlin 按声明顺序初始化，init 块必须在所有 StateFlow 声明之后）
    init {
        startInitialization()
    }

    internal var statusPollJob: Job? = null

    /** 订阅源重载单飞 Job：并发请求直接合并，避免重载风暴 */
    internal var sourceReloadJob: Job? = null

    /** 最近一次「自动」订阅源重载时间戳（毫秒）：残留检测自触发重载必须有冷却 */
    internal var lastAutoSourceReloadAt = 0L

    /** 本次进程内自动重载已执行次数：上限 1 次，防止「残留→重载→仍残留」死循环 */
    internal var autoSourceReloadCount = 0

    /** 最近一次按刷新策略触发的订阅源自动刷新时间戳（毫秒）：冷却用 */
    internal var lastSourceAutoRefreshAt = 0L

    /** EPG 重载单飞 Job：同一时刻只允许一个 reloadEpg 在跑，期间请求合并 */
    internal var epgReloadJob: Job? = null

    /** 最近一次「自动」EPG 刷新时间戳（毫秒）：EPG 数据变旧触发的刷新必须有冷却 */
    internal var lastAutoEpgReloadAt = 0L

    // 频道列表
    internal val _channels = MutableStateFlow<List<IptvChannel>>(emptyList())
    val channels: StateFlow<List<IptvChannel>> = _channels.asStateFlow()

    // 频道批量选择：任意页签可用，进入/退出由长按菜单、页签操作条或返回键控制。
    // 选择状态只在退出时清空，切换页签不保留（各入口自己负责退出）。
    internal val _selectionMode = MutableStateFlow(false)
    val selectionMode: StateFlow<Boolean> = _selectionMode.asStateFlow()
    internal val _selectedChannelIndices = MutableStateFlow<Set<Int>>(emptySet())
    val selectedChannelIndices: StateFlow<Set<Int>> = _selectedChannelIndices.asStateFlow()

    // 频道卡片长按上下文菜单的目标下标：-1=未打开
    internal val _channelMenuIdx = MutableStateFlow(-1)
    val channelMenuIdx: StateFlow<Int> = _channelMenuIdx.asStateFlow()
    // 当前这张菜单是否允许「进入批量模式」：播放页的列表只用来换台，
    // 批量/编辑属于频道列表页，从播放页长按开菜单时不提供该入口。
    internal val _channelMenuAllowSelection = MutableStateFlow(true)
    val channelMenuAllowSelection: StateFlow<Boolean> = _channelMenuAllowSelection.asStateFlow()

    internal val _groups = MutableStateFlow<List<String>>(emptyList())
    val groups: StateFlow<List<String>> = _groups.asStateFlow()

    internal val _currentIdx = MutableStateFlow(-1)
    val currentIdx: StateFlow<Int> = _currentIdx.asStateFlow()

    val currentChannel: StateFlow<IptvChannel?> = combine(_currentIdx, _channels) { idx, channels ->
        channels.getOrNull(idx)
    }.stateIn(viewModelScope, SharingStarted.Eagerly, null)

    internal val _channelDisplayInfo = MutableStateFlow(ChannelDisplayInfo())
    val channelDisplayInfo: StateFlow<ChannelDisplayInfo> = _channelDisplayInfo.asStateFlow()

    // 多画面状态（TV 端多画面功能）
    //
    // 主画面（index=0）用 MPV（单例）。
    // 副画面（index=1+）用 ExoPlayer（SubPlayer），支持多实例同时播放。
    internal val _multiViewState = MutableStateFlow(MultiViewState())
    val multiViewState: StateFlow<MultiViewState> = _multiViewState.asStateFlow()

    /** 进入多画面前 mpv 的静音状态（退出多画面时恢复，避免残留静音或误取消用户静音） */
    internal var mpvMutedBeforeMultiView: Boolean? = null

    /** 副画面播放器实例池（key=视口索引，value=SubPlayer） */
    internal val subPlayers = mutableMapOf<Int, SubPlayer>()

    /** 副画面播放器状态流（UI 观察用，key=视口索引） */
    internal val _subPlayerStates = MutableStateFlow<Map<Int, SubPlayerState>>(emptyMap())
    val subPlayerStates: StateFlow<Map<Int, SubPlayerState>> = _subPlayerStates.asStateFlow()

    // 频道列表面板状态

/** 竖屏底部 Tab（首页/列表/工具/设置） */

/** 列表页视图模式 */

/** 列表页数据源 */

internal val _portraitTab = MutableStateFlow(PortraitTab.CHANNELS)
val portraitTab: StateFlow<PortraitTab> = _portraitTab.asStateFlow()

/** 列表页视图模式：列表 / 缩略图 */
internal val _listViewMode = MutableStateFlow(ListViewMode.THUMBNAIL)
val listViewMode: StateFlow<ListViewMode> = _listViewMode.asStateFlow()

/** 首页频道视图模式（频道列表 / 电视节目单 / 音乐播放），持久化 */
internal val _homeChannelView = MutableStateFlow(
    HomeChannelView.fromKey(userPrefs.getHomeChannelViewMode())
)
val homeChannelView: StateFlow<HomeChannelView> = _homeChannelView.asStateFlow()

/** 频道卡片信息开关（设置 - 频道显示），默认全开 */
internal val _channelShowLatency = MutableStateFlow(userPrefs.isChannelShowLatency())
val channelShowLatency: StateFlow<Boolean> = _channelShowLatency.asStateFlow()

internal val _channelShowResolution = MutableStateFlow(userPrefs.isChannelShowResolution())
val channelShowResolution: StateFlow<Boolean> = _channelShowResolution.asStateFlow()

internal val _channelShowGroupBadge = MutableStateFlow(userPrefs.isChannelShowGroupBadge())
val channelShowGroupBadge: StateFlow<Boolean> = _channelShowGroupBadge.asStateFlow()

internal val _channelShowThumbnail = MutableStateFlow(userPrefs.isChannelShowThumbnail())
val channelShowThumbnail: StateFlow<Boolean> = _channelShowThumbnail.asStateFlow()

/** 首页频道视图模式切换（持久化，重启后保留） */
internal fun setHomeChannelView(view: HomeChannelView) {
    _homeChannelView.value = view
    userPrefs.setHomeChannelViewMode(view.key)
}

/** 列表页数据源：订阅 / 本地 */
internal val _listSourceTab = MutableStateFlow(ListSourceTab.SUBSCRIPTION)
val listSourceTab: StateFlow<ListSourceTab> = _listSourceTab.asStateFlow()

/** 上次校正页签时的（订阅数, 本地数）；null=本次进程尚未校正过（冷启动） */
internal var listSourceTabCounts: Pair<Int, Int>? = null

/** 竖屏首页/播放器模式切换：true=首页（浏览），false=播放器界面
 * 初始始终为 true：竖屏先显示首页，横屏/TV 分支不检查 showHome 不受影响 */
internal val _showHome = MutableStateFlow(true)
val showHome: StateFlow<Boolean> = _showHome.asStateFlow()

/** 播放页下半部分页签（竖屏）与分屏右栏共用同一份状态：0=分类 1=频道 2=节目 3=信息。
 *  放在 ViewModel 而不是组合内 remember：从外部选中频道进入播放页时统一回到「频道」，
 *  之后手动切换的选择不会被换台、重组或全屏/分屏切换重置。
 *  本地文件模式的页签（信息/最近文件）语义不同，仍在各自组合内单独持有。 */
internal val _playerPanelTab = MutableStateFlow(PLAYER_PANEL_TAB_CHANNEL)
val playerPanelTab: StateFlow<Int> = _playerPanelTab.asStateFlow()

/** 手动切换播放页页签（订阅频道模式，索引 0..3） */
internal fun setPlayerPanelTab(tab: Int) {
    if (_playerPanelTab.value != tab) _playerPanelTab.value = tab
}

/** 从外部（频道列表/收藏/搜索/菜单）选中频道进入播放页：页签回到「频道」 */
internal fun resetPlayerPanelTabForEntry() {
    _playerPanelTab.value = PLAYER_PANEL_TAB_CHANNEL
}

/** 切换到播放器界面（选择频道/打开文件后调用） */

/** 切换回首页（播放器界面的返回按钮调用，视频继续播放） */

// MPV 旋转修复代理方法（供 MainPlayerScreen 的 LaunchedEffect 调用）

/** 获取当前播放路径（供旋转后检查播放状态使用） */

/** 切换列表视图模式 */

/**
 * 预览图任务开关。
 *
 * 默认 true：进频道页会自动分批补预览图（是否真的显示由 [channelShowThumbnail] 决定）。
 * 「停止获取预览图」「清除预览图」会把它置 false，本次会话不再自动补图；
 * 「开始获取预览图」「刷新预览图」重新置 true。
 */
internal val _thumbnailEnabled = MutableStateFlow(true)
val thumbnailEnabled: StateFlow<Boolean> = _thumbnailEnabled.asStateFlow()

/** 频道媒体信息缓存：url -> (width, height, fps, bitrate, audioChannels) */
internal val _mediaInfoMap = MutableStateFlow<Map<String, String>>(emptyMap())
val mediaInfoMap: StateFlow<Map<String, String>> = _mediaInfoMap.asStateFlow()

/** 实时测量的网络延迟：url -> latency(ms)，在获取预览图/媒体信息时同时测量 */
internal val _liveLatencyMap = MutableStateFlow<Map<String, Int>>(emptyMap())
val liveLatencyMap: StateFlow<Map<String, Int>> = _liveLatencyMap.asStateFlow()

/** 探针健康结论：url -> 可播放/超时/连不上/无媒体（只消费探针已有结果，不改判定口径） */
internal val _probeHealth = MutableStateFlow<Map<String, ChannelHealth>>(emptyMap())
internal val probeHealth: StateFlow<Map<String, ChannelHealth>> = _probeHealth.asStateFlow()

/**
 * 任务进度提示：频道数据与节目单各自一个归属槽位，可以同时在跑，
 * 界面上合并成同一条窄提示（见 [TaskProgressChip]），不会叠成两条。
 */
internal val _taskProgress = MutableStateFlow<List<TaskProgress>>(emptyList())
internal val taskProgress: StateFlow<List<TaskProgress>> = _taskProgress.asStateFlow()

/**
 * 每个归属的占用者、最近更新时刻与静默看门狗，见 [publishTaskProgress]。
 *
 * 进度更新来自探针回调（IO 线程），收尾与看门狗在主线程，因此用并发容器：
 * 槽位是「按归属取或建」，两边同时读写普通 Map 会写坏结构。
 */
internal val taskProgressSlots =
    java.util.concurrent.ConcurrentHashMap<TaskScope, TaskProgressSlot>()

/** 预览图批量任务的进度条 owner（关闭预览图/取消时用它收掉底部条） */
internal var thumbnailTaskOwner: Any? = null

/** 刷新所有预览图：清除旧的并强制重新获取 */

/** 清除所有预览图，回退到台标 */

/** 切换列表数据源 */

    /** 获取指定频道的缓存 EPG 当前节目（用于频道列表显示） */

/** 打开 EPG 面板（不重载视频） */

    /** 频道信息详情面板 */
    internal val _channelInfoOpen = MutableStateFlow(false)
    val channelInfoOpen: StateFlow<Boolean> = _channelInfoOpen.asStateFlow()

    /** 详情弹窗要展示的频道下标：-1=跟随当前播放频道（长按菜单可指定任意频道） */
    internal val _channelInfoIdx = MutableStateFlow(-1)
    val channelInfoIdx: StateFlow<Int> = _channelInfoIdx.asStateFlow()

    /** 判断指定频道是否已收藏 */

    internal val _channelsTab = MutableStateFlow(ChannelTab.SUB)
    val channelsTab: StateFlow<ChannelTab> = _channelsTab.asStateFlow()

    internal val _searchQuery = MutableStateFlow("")
    val searchQuery: StateFlow<String> = _searchQuery.asStateFlow()

    internal val _selectedGroup = MutableStateFlow("")
    val selectedGroup: StateFlow<String> = _selectedGroup.asStateFlow()

    /**
     * 竖屏频道页标题行的搜索框是否展开。
     * 放在 ViewModel 里是因为返回键统一走 MainPlayerScreen 的 BackHandler 链：
     * 频道页自己注册的 BackHandler 在 Crossfade 子组合里优先级低于外层，收不到 BACK。
     */
    internal val _channelSearchExpanded = MutableStateFlow(false)
    val channelSearchExpanded: StateFlow<Boolean> = _channelSearchExpanded.asStateFlow()

    // 收藏 / 历史 / 队列
    internal val _favorites = MutableStateFlow<Set<Int>>(emptySet())
    val favorites: StateFlow<Set<Int>> = _favorites.asStateFlow()

    /** 收藏与 Python 真源的收敛是否在进行中（避免启动期重复触发） */
    internal var favoritesConvergeInFlight: Boolean = false

    /** 本地收藏写入代数：收敛读到旧快照时据此放弃覆盖本地缓存 */
    internal var favoritesWriteGeneration: Long = 0

    internal val _history = MutableStateFlow<List<Int>>(emptyList())
    val history: StateFlow<List<Int>> = _history.asStateFlow()

    internal val _queue = MutableStateFlow<List<Int>>(emptyList())
    val queue: StateFlow<List<Int>> = _queue.asStateFlow()

    // 超时换源 / 断线重连 / 倍速控制（与侧边栏对齐）

    /** 超时换源定时器：播放超时后自动切到下一个源 */
    internal var timeoutSwitchJob: Job? = null
internal var switchPlayJob: Job? = null

    internal var consecutiveTimeoutCount = 0

    /** 核心废弃后的「停止自动换台」提示只弹一次 */
    @Volatile
    internal var coreDeadNoticeShown = false

    /** 最近一次成功出帧的时间（单调时钟毫秒，0=本次换台还没成功过）；RecoveryPolicy 影子运行用 */
    internal var lastHealthyAtMs = 0L

    /** 超时换源档位（0-5），0=5s ... 5=30s */
    internal val _timeoutSwitchSource = MutableStateFlow(userPrefs.getTimeoutSwitchSource())
    val timeoutSwitchSource: StateFlow<Int> = _timeoutSwitchSource.asStateFlow()

    /** 断线重连定时器 */
    internal var reconnectJob: Job? = null

    internal var fileErrorSwitchJob: Job? = null

    // ---------------- 换台代次 / 同名备用线路 / 持续缓冲降级 ----------------

    /**
     * 换台代次：每次真正发起一次加载（用户换台 / 自动换线 / 断线重连）都自增。
     * 所有延迟回调与超时看门狗先比对代次，过期回调直接退出，
     * 避免快速连续换台时旧请求把新频道状态覆盖掉。
     */
    internal var playAttemptGeneration: Long = 0L

    /** 本次换台已尝试过的播放地址：同名备用线路与自动降级共用，避免在线路之间来回打转 */
    internal val attemptedUrlsThisSwitch = LinkedHashSet<String>()

    /** 本次换台已自动切换线路的次数（含失败后继线路），上限见 MAX_AUTO_FAILOVER_PER_SWITCH */
    internal var autoFailoverCount: Int = 0

    /** 最近一次自动切换线路的时间（单调时钟毫秒），用于滞回冷却 */
    internal var lastAutoFailoverAtMs: Long = 0L

    /** 持续缓冲观测 Job（起播成功后启动，换台/停止时取消） */
    internal var bufferWatchJob: Job? = null

    /** 22 秒窗口内的缓冲事件时间戳（单调时钟毫秒） */
    internal val bufferingEventTimes = ArrayDeque<Long>()

    /** 连续缓冲开始时间（0=当前未处于连续缓冲） */
    internal var continuousBufferingSinceMs: Long = 0L

    /** 上一次记为一次「新缓冲事件」的时间，避免同一次缓冲被重复计数 */
    internal var lastBufferingEventAtMs: Long = 0L

    /** 断线重连档位（0-5），0=关闭 ... 5=20s */
    internal val _reconnectIndex = MutableStateFlow(userPrefs.getReconnectIndex())
    val reconnectIndex: StateFlow<Int> = _reconnectIndex.asStateFlow()

    /** 探测超时档位（0=自动 ... 5=15s） */
    internal val _probeTimeoutIndex = MutableStateFlow(userPrefs.getProbeTimeoutIndex())
    val probeTimeoutIndex: StateFlow<Int> = _probeTimeoutIndex.asStateFlow()

    /** 中途读超时档位（0=自动 ... 5=30s） */
    internal val _readTimeoutIndex = MutableStateFlow(userPrefs.getReadTimeoutIndex())
    val readTimeoutIndex: StateFlow<Int> = _readTimeoutIndex.asStateFlow()

    /** 倍速双步进配置 */
    internal val _speedConfig = MutableStateFlow(userPrefs.getSpeedConfig())
    val speedConfig: StateFlow<SpeedConfig> = _speedConfig.asStateFlow()

    // 时移 URL 重建冷却（与 PC 端 catchup_controller.URL_REBUILD_COOLDOWN 对齐）
    /** URL 重建冷却时间（秒），防止频繁重建导致服务器拒绝 */
    internal val urlRebuildCooldown = 3.0

    /** 上次 URL 重建的时间戳（System.nanoTime 转秒） */
    internal var lastUrlRebuildTime: Double = 0.0

    // TV 方向键按住加速 seek：单击 ±15s，按住 0.5s 后加速预览，松手一次性提交
    internal var tvSeekHoldJob: Job? = null
    /** 按住方向：-1 快退，1 快进，0 未按住 */
    internal var tvSeekHoldDirection: Int = 0
    /** 按住期间额外累积的秒数（不含按下时立即生效的 15s） */
    internal var tvSeekHoldAccumulated: Double = 0.0
    /** 上一次刷新 seek 预览 OSD 的时间，节流用 */
    internal var tvSeekHoldLastOsdAtMs: Long = 0L

    /** 是否有待执行的冷却后 seek */
    internal var urlRebuildPending: Boolean = false

    /** 冷却后待执行的 seek 百分比（0-100） */
    internal var pendingSeekAfterCooldown: Double? = null

    /** 冷却定时器 Job */
    internal var cooldownJob: Job? = null

    /** 时移续播 Job */
    internal var continueTimeshiftJob: Job? = null

    // Shuffle 模式（与 PC 端 FileQueueController.toggle_shuffle 对齐）
    /** shuffle 开关：开启后 nextChannel 随机选择（避免短期重复） */
    internal val _shuffleMode = MutableStateFlow(false)
    val shuffleMode: StateFlow<Boolean> = _shuffleMode.asStateFlow()

    /** shuffle 历史栈：记录已播放索引，避免短期重复（与 PC 端 _shuffle_history 对齐） */
    internal val shuffleHistory = mutableListOf<Int>()
    internal val shuffleHistoryMax = 50
    /** shuffle 撤销栈：prevChannel 时弹出，用于回到上一个随机播放的频道 */
    internal val shuffleBackStack = mutableListOf<Int>()

    // EPG
    /** key=channel idx, value=EPG 节目列表。懒加载在 IO 线程写、主线程读，需并发容器。 */
    internal val epgCache = java.util.concurrent.ConcurrentHashMap<Int, List<IptvEpgProgram>>()

    /** EPG 缓存版本号，每次更新缓存时递增，用于触发 UI 刷新 */
    internal val _epgCacheVersion = MutableStateFlow(0)
    val epgCacheVersion: StateFlow<Int> = _epgCacheVersion.asStateFlow()

    internal val _currentEpg = MutableStateFlow<List<IptvEpgProgram>>(emptyList())
    val currentEpg: StateFlow<List<IptvEpgProgram>> = _currentEpg.asStateFlow()

    /** key=channel idx, value=该频道 EPG 的匹配来源（信息弹窗展示"匹配到哪个源/哪个频道"） */
    internal val epgMetaCache =
        java.util.concurrent.ConcurrentHashMap<Int, com.iptv.scanner.editor.pro.data.EpgMatchMeta>()

    internal val _currentEpgMeta = MutableStateFlow<com.iptv.scanner.editor.pro.data.EpgMatchMeta?>(null)
    val currentEpgMeta: StateFlow<com.iptv.scanner.editor.pro.data.EpgMatchMeta?> =
        _currentEpgMeta.asStateFlow()

    internal val _epgLoading = MutableStateFlow(false)
    val epgLoading: StateFlow<Boolean> = _epgLoading.asStateFlow()

    /**
     * Python 侧 EPG 是否仍在下载/解析（整体状态，不是单个频道的查询状态）。
     * 为 true 时节目单区显示「加载中」，而不是「该频道暂无节目单」。
     */
    internal val _epgDataLoading = MutableStateFlow(false)
    val epgDataLoading: StateFlow<Boolean> = _epgDataLoading.asStateFlow()

    /** TV 统一面板中焦点频道的 EPG（独立于当前播放频道的 EPG） */
    internal val _focusedEpg = MutableStateFlow<List<IptvEpgProgram>>(emptyList())
    val focusedEpg: StateFlow<List<IptvEpgProgram>> = _focusedEpg.asStateFlow()

    internal val _focusedEpgLoading = MutableStateFlow(false)
    val focusedEpgLoading: StateFlow<Boolean> = _focusedEpgLoading.asStateFlow()

    // -----------------------------------------------------------------
    // 单频道 EPG 请求控制（换台去重 / 取消 / 负缓存）
    // -----------------------------------------------------------------

    /**
     * key=channel idx，value=该频道在途的 EPG 请求任务。
     *
     * 当前频道（起播后 fetchEpgForCurrent）、右侧聚焦频道（fetchEpgForChannel）、
     * 预热（preloadEpgForChannels）和分屏节目块都会为同一个频道发起查询。以前各自
     * 独立 launch，同一频道会被并发请求多次，旧频道的请求（含 3 秒后的重试）也不会
     * 被取消，快速连切时全部叠在 Python 桥和主线程上。现在同一频道只保留一个在途
     * 任务，其余调用方 join 它复用同一份结果。
     */
    internal val epgFetchJobs = java.util.concurrent.ConcurrentHashMap<Int, Job>()

    /** EPG 整表预热的单飞任务：首页/侧栏/播放页会同时触发，只跑一份 */
    internal var epgPreloadJob: Job? = null

    /**
     * 频道列表代次：只有列表内容真的变了（增删频道、订阅源刷新后数据变化）才自增。
     * 与 [epgPreloadDoneForGeneration] 一起构成「整表预热一次会话只跑一次」的判定。
     */
    internal var channelListGeneration = 0

    /** 上一代频道列表的内容指纹（见 channelListFingerprint()），用来判断列表是否真的变了 */
    internal var lastChannelListFingerprint = 0

    /**
     * 已经为哪一代频道列表做过整表预热；-1 表示本会话还没做过。
     *
     * 切页签、切视图、横竖屏切换会让竖屏列表页、横屏首页、播放页重新进入组合树，
     * 它们的 LaunchedEffect 会再次触发预热——只靠「在途任务单飞」拦不住
     * （跑完之后再触发就是新的一轮），所以这里再加一道按代次的会话级门禁。
     */
    internal var epgPreloadDoneForGeneration = -1

    /**
     * key=channel idx，value=记录时间：已确认「该频道没有节目单」。
     *
     * 没有匹配到 EPG 的频道以前每切到它就重走一次桥接 + 3 秒后的重试，来回切十次
     * 就是二十次请求。EPG 数据更新/重载/换时区时整表清空，过期后也允许重试，
     * 不会为了省请求把节目单永久留白。
     */
    internal val epgEmptyAtMs = java.util.concurrent.ConcurrentHashMap<Int, Long>()

    // 播放状态（catchup/timeshift 状态机）
    internal val _playbackState = MutableStateFlow(PlaybackState())
    val playbackState: StateFlow<PlaybackState> = _playbackState.asStateFlow()

    /** 退出 catchup 按钮是否显示（catchup/timeshift 模式时显示） */
    val showExitCatchup: StateFlow<Boolean> = _playbackState.map { it.mode.isCatchupOrTimeshift }
        .stateIn(viewModelScope, SharingStarted.Eagerly, false)

    // OSD（顶部反馈信息）

/** 歌词行（与 PC 端 LyricsWidget 对齐） */

    internal val _osd = MutableStateFlow<OsdInfo?>(null)
    val osd: StateFlow<OsdInfo?> = _osd.asStateFlow()

    /** OSD 持久模式（菜单触发时启用，不自动隐藏，再次选中 OSD 时关闭） */
    internal val _osdPinned = MutableStateFlow(false)
    val osdPinned: StateFlow<Boolean> = _osdPinned.asStateFlow()

    internal var osdHideJob: Job? = null

    /** 切台时右上角频道号显示（3秒自动隐藏） */
    internal val _channelNumDisplay = MutableStateFlow("")
    val channelNumDisplay: StateFlow<String> = _channelNumDisplay.asStateFlow()
    internal var channelNumHideJob: Job? = null

    // 面板开关（手机模式：抽屉式；TV 模式：全屏覆盖式）
    internal val _channelsPanelOpen = MutableStateFlow(false)
    val channelsPanelOpen: StateFlow<Boolean> = _channelsPanelOpen.asStateFlow()

    internal val _epgPanelOpen = MutableStateFlow(false)
    val epgPanelOpen: StateFlow<Boolean> = _epgPanelOpen.asStateFlow()

    internal val _menuPanelOpen = MutableStateFlow(false)
    val menuPanelOpen: StateFlow<Boolean> = _menuPanelOpen.asStateFlow()

    /** 主菜单内的「全屏底栏样式」选择弹窗：BACK 键需优先只关它而不关整个菜单 */
    internal val _stylePickerOpen = MutableStateFlow(false)
    val stylePickerOpen: StateFlow<Boolean> = _stylePickerOpen.asStateFlow()
    fun setStylePickerOpen(value: Boolean) { _stylePickerOpen.value = value }

    /** 底栏样式实时预览：非 null 时底栏按该样式渲染并跟随弹窗焦点切换，null=用已确定样式 */
    internal val _stylePreview = MutableStateFlow<Int?>(null)
    val stylePreview: StateFlow<Int?> = _stylePreview.asStateFlow()
    fun setStylePreview(value: Int?) { _stylePreview.value = value }

    /** 文件浏览器面板（SAF 不可用时的替代方案，浏览本地 M3U/媒体文件） */
    internal val _fileBrowserOpen = MutableStateFlow(false)
    val fileBrowserOpen: StateFlow<Boolean> = _fileBrowserOpen.asStateFlow()

    /** 文件浏览器模式：PLAYLIST（选择 M3U 导入）/ MEDIA（选择音视频文件播放） */
    internal val _fileBrowserMode = MutableStateFlow(FileBrowserMode.PLAYLIST)
    val fileBrowserMode: StateFlow<FileBrowserMode> = _fileBrowserMode.asStateFlow()

    /** 请求宿主 Activity 拉起系统文件夹选择器（由 MainPlayerScreen 统一持有 launcher） */
    internal val _localFolderPickerRequest = MutableStateFlow(false)
    val localFolderPickerRequest: StateFlow<Boolean> = _localFolderPickerRequest.asStateFlow()

    /**
     * 请求宿主 Activity 拉起系统文件选择器导入播放列表（非 null 即请求一次，值为 MIME 过滤）。
     * 空态引导等深层页面不必自己持有 launcher：根界面统一消费这个请求。
     */
    internal val _playlistPickerRequest = MutableStateFlow<Array<String>?>(null)
    val playlistPickerRequest: StateFlow<Array<String>?> = _playlistPickerRequest.asStateFlow()

    /** 请求宿主 Activity 拉起系统文件选择器打开本地音视频（持久授权，值为 MIME 过滤） */
    internal val _mediaPickerRequest = MutableStateFlow<Array<String>?>(null)
    val mediaPickerRequest: StateFlow<Array<String>?> = _mediaPickerRequest.asStateFlow()

    /** 文件夹扫描完成、等待用户选择播放全部或添加到列表 */
    internal val _pendingLocalFolder = MutableStateFlow<LocalFolderPending?>(null)
    internal val pendingLocalFolder: StateFlow<LocalFolderPending?> = _pendingLocalFolder.asStateFlow()

    /** TV 端统一面板（三列：模式切换 + 频道列表/主菜单 + EPG 节目单） */
    internal val _tvUnifiedPanelOpen = MutableStateFlow(false)
    val tvUnifiedPanelOpen: StateFlow<Boolean> = _tvUnifiedPanelOpen.asStateFlow()

    internal val _controlsVisible = MutableStateFlow(true)
    val controlsVisible: StateFlow<Boolean> = _controlsVisible.asStateFlow()

    /** 电视端「只留进度」模式：左右键 seek 唤醒时只画一条进度条，不铺整条控制层（第 18C 条） */
    internal val _tvProgressOnly = MutableStateFlow(false)
    val tvProgressOnly: StateFlow<Boolean> = _tvProgressOnly.asStateFlow()

    /** 横屏沉浸侧边栏可见性 */
    internal val _landscapeSidebarVisible = MutableStateFlow(false)
    val landscapeSidebarVisible: StateFlow<Boolean> = _landscapeSidebarVisible.asStateFlow()

    /** 控制层持久模式（菜单 OSD 按钮触发，不自动隐藏，再次选中关闭） */
    internal val _controlsPinned = MutableStateFlow(false)
    val controlsPinned: StateFlow<Boolean> = _controlsPinned.asStateFlow()

    /** TV 端控制面板自动隐藏定时器（几秒后自动隐藏） */
    internal var tvControlsAutoHideJob: kotlinx.coroutines.Job? = null

    // 订阅源管理
    internal val _sources = MutableStateFlow<List<IptvSource>>(emptyList())
    val sources: StateFlow<List<IptvSource>> = _sources.asStateFlow()

    // 本地列表（多条本地源，与订阅源同构的条目）
    internal val _localSources = MutableStateFlow<List<IptvLocalSource>>(emptyList())
    val localSources: StateFlow<List<IptvLocalSource>> = _localSources.asStateFlow()

    internal val _sourceLoading = MutableStateFlow(false)
    val sourceLoading: StateFlow<Boolean> = _sourceLoading.asStateFlow()

    internal val _sourceMessage = MutableStateFlow("")
    val sourceMessage: StateFlow<String> = _sourceMessage.asStateFlow()

    internal val _sourceManagerOpen = MutableStateFlow(false)
    val sourceManagerOpen: StateFlow<Boolean> = _sourceManagerOpen.asStateFlow()

    /** 订阅源管理面板初始焦点是否直接落到 URL 输入框（仅零频道播放页直达时为 true） */
    internal val _sourceManagerFocusUrl = MutableStateFlow(false)
    val sourceManagerFocusUrl: StateFlow<Boolean> = _sourceManagerFocusUrl.asStateFlow()

    // EPG 订阅源
    internal val _epgSources = MutableStateFlow<List<IptvEpgSource>>(emptyList())
    val epgSources: StateFlow<List<IptvEpgSource>> = _epgSources.asStateFlow()

    // 订阅源管理 Tab
    internal val _sourceTab = MutableStateFlow(SourceTab.PLAYLIST)
    val sourceTab: StateFlow<SourceTab> = _sourceTab.asStateFlow()

    /** 频道缩略图路径缓存：url -> file_path */
    internal val _thumbnailPaths = MutableStateFlow<Map<String, String>>(emptyMap())
    val thumbnailPaths: StateFlow<Map<String, String>> = _thumbnailPaths.asStateFlow()

    /**
     * 缩略图写入版本号：每次成功抓到并回填一张缩略图就加一。
     *
     * 缩略图文件路径是 md5(url) 稳定的，Coil 的缓存键默认就是路径本身，
     * 文件被重写后会继续命中旧图（历史版本写进去的黑图/坏图就是这样一直不更新）。
     * UI 把版本号拼进 memoryCacheKey，保证新写入的图一定会重新解码。
     */
    internal val _thumbnailEpoch = MutableStateFlow(0L)
    val thumbnailEpoch: StateFlow<Long> = _thumbnailEpoch.asStateFlow()

    /** 缩略图生成进度：null=未在生成, Pair(current, total)=正在生成 */
    internal val _thumbnailGenProgress = MutableStateFlow<Pair<Int, Int>?>(null)
    val thumbnailGenProgress: StateFlow<Pair<Int, Int>?> = _thumbnailGenProgress.asStateFlow()

    /** 当前选中的订阅源 URL（空=全部） */
    /** 播放工具 push 面板（截图/切片/EPG时间轴/搜索等播放相关工具） */
    internal val _playerToolsOpen = MutableStateFlow(false)
    val playerToolsOpen: StateFlow<Boolean> = _playerToolsOpen.asStateFlow()

    internal val _selectedSource = MutableStateFlow("")
    val selectedSource: StateFlow<String> = _selectedSource.asStateFlow()

    // 播放器设置面板（主菜单 → 设置 → 播放器设置）
    // 兜底方案：当黑屏检测不可靠时（如 estimated-vfps 仍有值但渲染黑屏），
    // 用户可手动切换 vo（gpu / mediacodec_embed），立即生效并持久化
    internal val _playerSettingsOpen = MutableStateFlow(false)
    val playerSettingsOpen: StateFlow<Boolean> = _playerSettingsOpen.asStateFlow()

    // 当前播放器 vo/hwdec（从 UserPrefs 读取，供 UI 显示当前选择）
    internal val _currentVo = MutableStateFlow(userPrefs.getVo())
    val currentVo: StateFlow<String> = _currentVo.asStateFlow()

    /** arm32 电视/盒子：设置页隐藏 copy-back（auto-copy/auto）选项 */
    val isArm32TvDevice: Boolean = userPrefs.isArm32TvDevice()

    /** 手机/平板（arm64 手持）：GPU 路径默认走 mediacodec 直通 */
    val isHandheldDevice: Boolean = userPrefs.isHandheldDevice()

    /** 自适应渲染路径原因：subtitle / filter / fallback，null=默认或手动选择 */
    val renderPathReason: StateFlow<String?> get() = mpvSingleton.renderPathReason

    internal val _currentHwdec = MutableStateFlow(userPrefs.getHwdec())
    val currentHwdec: StateFlow<String> = _currentHwdec.asStateFlow()

    // 滤镜回读校验结果（vf / hwdec-current）：null=当前没有未生效项
    internal val _filterEnhancementIssue = MutableStateFlow<FilterEnhancementIssue?>(null)
    val filterEnhancementIssue: StateFlow<FilterEnhancementIssue?> = _filterEnhancementIssue.asStateFlow()

    // 播放页「滤镜未生效」提示；用户确认切换后才改解码方式
    internal val _filterSupportPrompt = MutableStateFlow<FilterSupportPrompt?>(null)
    val filterSupportPrompt: StateFlow<FilterSupportPrompt?> = _filterSupportPrompt.asStateFlow()

    /** 同配置只提示一次，避免每次换台都弹窗 */
    internal var lastFilterPromptKey: String? = null
    /** 面板里的「切换解码方式」入口复用最近一次提示内容 */
    internal var lastFilterPrompt: FilterSupportPrompt? = null
    /** 用户确认切换后，等待下一次回读校验做结果提示 */
    internal var pendingFilterSwitchVerify: Boolean = false

    // mpv 实际生效的硬解（hwdec-current）：可能因黑名单/会话降级/arm32 而不同于用户选择
    val actualHwdec: StateFlow<String> get() = mpvSingleton.actualHwdec
    // 当前设备是否处于硬解崩溃黑名单
    val hwdecBlacklisted: StateFlow<Boolean> get() = mpvSingleton.hwdecBlacklisted
    // mpv 实际生效的 vo（arm64 TV 默认 mediacodec_embed，起播失败会自动回退 gpu）
    val actualVo: StateFlow<String> get() = mpvSingleton.actualVo
    // 是否发生过 mediacodec_embed → gpu 的自动回退
    val voAutoFallback: StateFlow<Boolean> get() = mpvSingleton.voAutoFallback

    // RTSP 传输协议（tcp/udp），供 UI 显示和切换
    internal val _currentRtspTransport = MutableStateFlow(userPrefs.getRtspTransport())
    val currentRtspTransport: StateFlow<String> = _currentRtspTransport.asStateFlow()

    // ExoPlayer 视频渲染视图（true=SurfaceView, false=TextureView）
    internal val _exoSurfaceView = MutableStateFlow(userPrefs.getExoSurfaceView())
    val exoSurfaceView: StateFlow<Boolean> = _exoSurfaceView.asStateFlow()

// 反交错（no/auto），供 UI 显示和切换
internal val _currentDeinterlace = MutableStateFlow(userPrefs.getDeinterlace())
val currentDeinterlace: StateFlow<String> = _currentDeinterlace.asStateFlow()

// 日志等级（debug/info/warn/error），与 PC 端 core/log_manager.py 对齐
internal val _logLevel = MutableStateFlow(userPrefs.getLogLevel())
val logLevel: StateFlow<String> = _logLevel.asStateFlow()

    /** 当前是否使用硬件解码（所有播放器内核通用，UI 通过 collectAsState 自动响应） */
    internal val _hardwareDecode = MutableStateFlow(userPrefs.getHwdec() != "no")

    init {
// 管道型 content:// 来源（少数云盘 provider）fd 不可 seek：只提示一次，不阻止顺序播放
viewModelScope.launch {
    com.iptv.scanner.editor.pro.player.LocalMediaStreams.unseekableEvents.collect { url ->
        if (url != unseekableHintedUrl) {
            unseekableHintedUrl = url
            Log.w(TAG, "local media unseekable: $url")
            showOsd("提示", LOCAL_MEDIA_UNSEEKABLE_HINT)
            runCatching {
                android.widget.Toast.makeText(
                    getApplication(), LOCAL_MEDIA_UNSEEKABLE_HINT, android.widget.Toast.LENGTH_SHORT
                ).show()
            }
        }
    }
}
// 存量配置里的 mediacodec-copy 已被移除并迁移（电视→直写硬解，手机→直通/软解），提示一次
if (userPrefs.consumeHwdecCopybackNotice()) {
    showOsd("解码方式已更新", "copy-back（mediacodec-copy）已移除，已改为当前设备可用的解码方式")
}
// 默认渲染路径（TV 的 mediacodec_embed / 手机的 gpu-next 直通）起播失败自动回退时，同步界面状态并提示用户
mpvSingleton.onVoAutoFallback = { vo ->
    _currentVo.value = vo
    showOsd("画面输出已切换", "当前渲染方式：$vo（原默认渲染路径不可用）")
}
// 滤镜挂载后回读 vf / hwdec-current：没挂上时提示用户，并由用户确认是否切换解码方式
mpvSingleton.onFilterApplyCheck = { check ->
    handleFilterApplyCheck(check)
}
// 核心死锁被判定废弃（stop 超时）：立刻收敛 UI，取消换台/重连/轮台，
// 否则会停在上一频道残留帧、12 秒后才报「核心已终止」，用户以为还在播。
mpvSingleton.onPlaybackAbandoned = {
    fileErrorSwitchJob?.cancel()
    fileErrorSwitchJob = null
    reconnectJob?.cancel()
    reconnectJob = null
    // 超时换源看门狗也必须停：核心已废，它到期后还会 nextChannel() 继续轮台
    timeoutSwitchJob?.cancel()
    timeoutSwitchJob = null
    playChannelDebounceJob?.cancel()
    playChannelDebounceJob = null
    consecutiveTimeoutCount = 0
    playAttemptGeneration++
    updateCurrentPlaybackUrl("")
    _playbackState.value = PlaybackState(mode = PlayMode.IDLE)
    showOsd("播放器无响应", "已停止播放，请完全退出应用后重新打开恢复")
}

// 注册文件加载错误回调：当 mpv 报告文件加载失败时换源，
// 添加短暂延迟避免坏流导致 mpv 核心状态未清理就加载下一个流。
mpvSingleton.onFileError = {
// 停止态守卫：stopPlay 在 mpv.stop() 前已清空 currentPlaybackUrl，停止后
// mpv.stop() 触发的 END_FILE(error) 到达时无流可处理，直接跳过。
// 不能用 mode==IDLE 判断：播放本地视频时 mode 可能仍为 IDLE。
// 注意 stale 检查在此场景会失效——停止后 mpv getPath() 返回空串，
// 而 stale 分支要求 mpvPath.isNotEmpty() 才跳过，导致穿透到自动换台逻辑。
if (currentPlaybackUrl.isEmpty()) {
    Log.i(TAG, "onFileError: skipped, playback stopped (currentPlaybackUrl empty)")
} else if (mpv.isCoreDead()) {
    // 内核已终止：换源/重连都不可能成功，明确提示用户切换内核，避免静默失效
    Log.e(TAG, "onFileError: player core is dead, aborting auto-switch")
    consecutiveTimeoutCount = 0
    showOsd("播放器内核异常", "mpv 核心已退出，请切换播放器内核")
} else if (mpv.fileLoaded.value) {
    Log.i(TAG, "onFileError: skipped, file already loaded (stale callback)")
} else if (playChannelDebounceJob?.isActive == true) {
    Log.i(TAG, "onFileError: skipped, channel switch in progress (debounce job active)")
} else {
    val mpvPath = try { mpvSingleton.getPath() } catch (_: Throwable) { "" }
    // 本地 content:// 交给 mpv 后 path 是 fd://N，需映射回原始 URL 再比对，
    // 否则每次本地文件加载失败都会被当成「上一个频道的陈旧事件」直接跳过，
    // 失效条目就永远不会走到换台/提示逻辑。
    val effectiveMpvUrl = com.iptv.scanner.editor.pro.player.LocalMediaStreams.sourceUrlOf(mpvPath)
        ?: mpvPath
    if (effectiveMpvUrl.isNotEmpty() && effectiveMpvUrl != currentPlaybackUrl) {
        Log.i(TAG, "onFileError: skipped, mpv path='$mpvPath' ($effectiveMpvUrl) != currentUrl='$currentPlaybackUrl' (stale END_FILE from previous channel)")
    } else if (_playbackState.value.mode.isCatchup || _playbackState.value.mode.isTimeshift) {
Log.w(TAG, "onFileError: in catchup/timeshift mode, skipping auto-switch")
showOsd("回看失败", "该节目可能无法回看或已过期")
_playbackState.value = PlaybackState(mode = PlayMode.LIVE)
val curIdx = _currentIdx.value
if (curIdx >= 0) {
val ch = _channels.value.getOrNull(curIdx)
if (ch != null) mpv.playFile(ch.url)
}
} else {
Log.w(TAG, "onFileError: file failed to load, triggering switch after delay")
mpvSingleton.markNeedPreStop()
timeoutSwitchJob?.cancel()
fileErrorSwitchJob?.cancel()
consecutiveTimeoutCount++
// 影子运行：只记录 RecoveryPolicy 的结论，下面的重连/换线分支保持原样
shadowRecovery(
    reason = "load-error",
    generation = playAttemptGeneration,
    httpStatus = null,
    attempt = consecutiveTimeoutCount,
    backupAvailable = sameNameBackupChannels(_currentIdx.value, preferLower = false).isNotEmpty(),
)
val maxConsecutive = minOf(10, maxOf(3, _channels.value.size / 3))
if (consecutiveTimeoutCount > maxConsecutive) {
    Log.w(TAG, "onFileError: stopped after $consecutiveTimeoutCount consecutive errors")
    consecutiveTimeoutCount = 0
    showOsd("自动换源已停止", "连续加载失败，请检查网络或切换播放器内核")
} else {
    // 同址重连的间隔与预算统一走共享 ReconnectBudget（1/2/4/8/15 秒），
    // 不再固定 800ms、也不再单独维护“<=3 次”的第二套计数。
    val reconnectDecision = if (currentPlaybackUrl.isNotEmpty()) {
        StreamGuardBridge.noteReconnect()
    } else null
    if (reconnectDecision?.accepted == true) {
        val delayMs = reconnectDecision.delayMs.takeIf { it > 0 } ?: 800L
        showOsd(
            "重新连接",
            "频道断流，${delayMs / 1000}s 后重连 (${reconnectDecision.attempt})"
        )
        val retryUrl = currentPlaybackUrl
        val retryIdx = _currentIdx.value
        val retryGen = playAttemptGeneration
        fileErrorSwitchJob = viewModelScope.launch {
            delay(delayMs)
            if (retryGen != playAttemptGeneration) {
                Log.i(TAG, "onFileError: skipped reconnect, generation $retryGen -> $playAttemptGeneration")
                return@launch
            }
            if (mpv.fileLoaded.value) {
                Log.i(TAG, "onFileError: skipped reconnect, file already loaded")
                return@launch
            }
            Log.i(TAG, "onFileError: reconnecting to same channel: $retryUrl")
            if (retryIdx >= 0) {
                // 同址重连时 onChannelChange 会因端点相同早退，必须强制重发 JOIN，
                // 让代理重新把组播数据推给新连接
                fccService.resendJoin(retryUrl)
                playChannel(retryIdx, silent = true, origin = SwitchOrigin.RECONNECT)
            } else {
                fccService.resendJoin(retryUrl)
                mpv.playFile(retryUrl)
            }
        }
    } else if (reconnectDecision?.exhausted == true) {
        consecutiveTimeoutCount = 0
        showOsd("自动重连已停止", "短时间内失败过多，请检查网络或切换线路")
        if (tryPlaybackFailover(
                _currentIdx.value, playAttemptGeneration, "reconnect-budget", preferLower = false
            )
        ) {
            Log.i(TAG, "onFileError: reconnect budget exhausted, switched to backup line")
        } else {
            nextChannel()
        }
    } else if (tryPlaybackFailover(
            _currentIdx.value, playAttemptGeneration, "load-error", preferLower = false
        )) {
        // 同频道还有别的线路：直接换线，不换台、不重建播放器，旧画面保留到新线路首帧
        Log.i(TAG, "onFileError: switched to backup line of the same channel")
    } else {
        showOsd("加载失败", "当前频道所有线路均失败，自动切换下一频道")
        val switchGen = playAttemptGeneration
        fileErrorSwitchJob = viewModelScope.launch {
            delay(1000)
            if (switchGen != playAttemptGeneration) {
                Log.i(TAG, "onFileError: skipped auto-switch, stale generation $switchGen -> $playAttemptGeneration")
                return@launch
            }
            if (mpv.fileLoaded.value) {
                Log.i(TAG, "onFileError: skipped auto-switch, file already loaded (user manually switched)")
                return@launch
            }
            if (_playerType.value == PlayerType.MPV) {
                Log.w(TAG, "onFileError: forcing mpv state reset before switch")
                mpvSingleton.forceRecreate()
                mpvSingleton.markNeedPreStop()
                delay(500)
                // 重置核心期间用户可能已经换了台，重建后再校验一次代次
                if (switchGen != playAttemptGeneration) return@launch
            }
            nextChannel()
        }
    }
}
}
}
    }
}

    init {
    // 时移 EOF 自动续播：监听 mpv eofReached，在时移模式下自动重建 URL 续播
    // （与 PC 端 catchup_controller.continue_timeshift 对齐）
    viewModelScope.launch {
        mpvSingleton.eofReached.collect { eof ->
            if (eof && _playbackState.value.mode.isTimeshift) {
                Log.i(TAG, "eofReached in timeshift mode, triggering continueTimeshift")
                continueTimeshiftJob?.cancel()
                continueTimeshiftJob = viewModelScope.launch {
                    delay(500) // 短暂延迟避免与 end-file 事件竞态
                    if (_playbackState.value.mode.isTimeshift) {
                        continueTimeshift()
                    }
                }
            }
        }
    }
    }

    val hardwareDecode: StateFlow<Boolean> = _hardwareDecode.asStateFlow()

    // 局域网管理服务器
    internal val _adminServerUrl = MutableStateFlow("")
    val adminServerUrl: StateFlow<String> = _adminServerUrl.asStateFlow()

    internal val _adminServerToken = MutableStateFlow("")
    val adminServerToken: StateFlow<String> = _adminServerToken.asStateFlow()

    internal val _adminServerRunning = MutableStateFlow(false)
    val adminServerRunning: StateFlow<Boolean> = _adminServerRunning.asStateFlow()

    /** 自动停止倒计时（秒），0 表示无倒计时。启动后 5 分钟自动停止，避免长时间占用端口和电量 */
    internal val _adminCountdown = MutableStateFlow(0)

/** 遥控器数字键输入缓冲（如输入 "1","2","3" → 切换到频道 123） */
internal var _channelInputBuffer: String? = null
internal var _channelInputJob: kotlinx.coroutines.Job? = null
    val adminCountdown: StateFlow<Int> = _adminCountdown.asStateFlow()
    internal var adminCountdownJob: Job? = null

    /** 虚拟遥控器命令轮询协程 */
    internal var remotePollJob: Job? = null
    internal var playerStatusJob: Job? = null

    // 更多功能面板（主菜单 → 播放 → 视频/音频/字幕/播放/截图/视图/关于）
    // 与 PC 端 controllers 对齐，直接调 MpvController，不走 Python
    internal val _videoSettingsOpen = MutableStateFlow(false)
    val videoSettingsOpen: StateFlow<Boolean> = _videoSettingsOpen.asStateFlow()

    internal val _audioSettingsOpen = MutableStateFlow(false)
    val audioSettingsOpen: StateFlow<Boolean> = _audioSettingsOpen.asStateFlow()

    internal val _subtitleSettingsOpen = MutableStateFlow(false)
    val subtitleSettingsOpen: StateFlow<Boolean> = _subtitleSettingsOpen.asStateFlow()

    // 字幕在线搜索面板
    internal val _subtitleSearchOpen = MutableStateFlow(false)
    val subtitleSearchOpen: StateFlow<Boolean> = _subtitleSearchOpen.asStateFlow()
    internal val _subtitleSearching = MutableStateFlow(false)
    val subtitleSearching: StateFlow<Boolean> = _subtitleSearching.asStateFlow()
    internal val _subtitleSearchResults = MutableStateFlow<List<SubtitleItem>>(emptyList())
    val subtitleSearchResults: StateFlow<List<SubtitleItem>> = _subtitleSearchResults.asStateFlow()
    internal val _subtitleSearchError = MutableStateFlow("")
    val subtitleSearchError: StateFlow<String> = _subtitleSearchError.asStateFlow()
    internal val _subtitleDownloading = MutableStateFlow(false)
    val subtitleDownloading: StateFlow<Boolean> = _subtitleDownloading.asStateFlow()

    internal val _playbackPanelOpen = MutableStateFlow(false)
    val playbackPanelOpen: StateFlow<Boolean> = _playbackPanelOpen.asStateFlow()

    internal val _screenshotPanelOpen = MutableStateFlow(false)
    val screenshotPanelOpen: StateFlow<Boolean> = _screenshotPanelOpen.asStateFlow()

    internal val _viewSettingsOpen = MutableStateFlow(false)
    val viewSettingsOpen: StateFlow<Boolean> = _viewSettingsOpen.asStateFlow()

    internal val _aboutPanelOpen = MutableStateFlow(false)
    val aboutPanelOpen: StateFlow<Boolean> = _aboutPanelOpen.asStateFlow()

    /** 设置页「全屏底栏样式」独立选择页（横竖屏同一套弹窗），点选即生效并返回 */
    internal val _bottomBarStylePickerOpen = MutableStateFlow(false)
    val bottomBarStylePickerOpen: StateFlow<Boolean> = _bottomBarStylePickerOpen.asStateFlow()

    /** 当前实际使用的数据目录（由 Python get_storage_info 返回，路径以真实结果为准） */
    internal val _storageInfo = MutableStateFlow<com.iptv.scanner.editor.pro.data.StorageInfo?>(null)
    val storageInfo: StateFlow<com.iptv.scanner.editor.pro.data.StorageInfo?> =
        _storageInfo.asStateFlow()

    /** 首次启动的存储权限说明弹窗（Android 11+ 未授权时展示） */
    internal val _storagePermissionDialogOpen = MutableStateFlow(false)
    val storagePermissionDialogOpen: StateFlow<Boolean> =
        _storagePermissionDialogOpen.asStateFlow()

    // 版本检查（与 PC 端 UpdateController 对齐）
    /** 版本检查状态 */

    internal val _updateState = MutableStateFlow<UpdateState>(UpdateState.Idle)
    val updateState: StateFlow<UpdateState> = _updateState.asStateFlow()

    /** 更新提示对话框是否显示 */
    internal val _updateDialogOpen = MutableStateFlow(false)
    val updateDialogOpen: StateFlow<Boolean> = _updateDialogOpen.asStateFlow()

    // GitHub 加速代理（配置存 config.ini，与 PC 端共用同一份设置）
    internal val _githubProxyEnabled = MutableStateFlow(true)
    val githubProxyEnabled: StateFlow<Boolean> = _githubProxyEnabled.asStateFlow()

    internal val _githubProxySelected = MutableStateFlow(GithubProxy.DEFAULT_PROXY)
    val githubProxySelected: StateFlow<String> = _githubProxySelected.asStateFlow()

    internal val _githubProxyOptions = MutableStateFlow(GithubProxy.PROXY_LIST)
    val githubProxyOptions: StateFlow<List<String>> = _githubProxyOptions.asStateFlow()

    /** 配置是否已从 Python 侧读过；未读到时按默认（开启 + 默认代理）处理 */
    @Volatile
    internal var githubProxyReady: Boolean = false

    // 应用内 APK 下载更新（替代浏览器跳转，TV 端友好）
    /** 下载状态：空闲 / 下载中 / 下载完成 / 下载失败 */

    internal val _apkDownloadState = MutableStateFlow<ApkDownloadState>(ApkDownloadState.Idle)
    val apkDownloadState: StateFlow<ApkDownloadState> = _apkDownloadState.asStateFlow()

    /** 当前下载任务的 DownloadManager ID（用于取消/查询） */
    @Volatile
    internal var apkDownloadId: Long = -1L

    /**
     * 本次下载对应的 SHA-256（来自加速通道或直连的资产摘要 / `.apk.sha256`）。
     * 为 null 表示没取到摘要，安装前退化为校验 APK 签名与已安装版本一致。
     */
    @Volatile
    internal var apkExpectedDigest: String? = null

    /**
     * 安装前是否必须比对 APK 签名与已安装版本：摘要缺失，或摘要经加速通道取得时为 true，
     * 保证换通道不放宽校验。
     */
    @Volatile
    internal var apkRequireSignatureCheck: Boolean = true

    /** 下载通道计划：加速优先、直连兜底，失败按顺序换下一条 */
    @Volatile
    internal var apkDownloadPlan: List<GithubChannelTarget> = emptyList()

    /** 当前正在下载的通道 */
    @Volatile
    internal var apkDownloadTarget: GithubChannelTarget? = null

    /** 下载完成 BroadcastReceiver 实例（用于注销） */
    @Volatile
    internal var apkDownloadReceiver: BroadcastReceiver? = null

    /** 下载进度轮询协程 Job */
    @Volatile
    internal var apkProgressJob: Job? = null

    /** 退出确认对话框是否显示（BACK 键退出时提示：立即退出 / 进入 PiP） */
    internal val _exitConfirmOpen = MutableStateFlow(false)
    val exitConfirmOpen: StateFlow<Boolean> = _exitConfirmOpen.asStateFlow()

    /** 打开网络流 URL 输入对话框 */
    internal val _openUrlDialogOpen = MutableStateFlow(false)
    val openUrlDialogOpen: StateFlow<Boolean> = _openUrlDialogOpen.asStateFlow()

    // 频道映射面板
    internal val _mappingPanelOpen = MutableStateFlow(false)
    val mappingPanelOpen: StateFlow<Boolean> = _mappingPanelOpen.asStateFlow()

    /** 映射列表（远程 + 用户） */
    internal val _mappingList = MutableStateFlow<List<MappingEntry>>(emptyList())
    val mappingList: StateFlow<List<MappingEntry>> = _mappingList.asStateFlow()

    /** 映射加载中 */
    internal val _mappingLoading = MutableStateFlow(false)
    val mappingLoading: StateFlow<Boolean> = _mappingLoading.asStateFlow()

    /** 映射刷新状态文本 */
    internal val _mappingStatusText = MutableStateFlow("")
    val mappingStatusText: StateFlow<String> = _mappingStatusText.asStateFlow()

    // A/V 同步监控面板
    internal val _avSyncPanelOpen = MutableStateFlow(false)
    val avSyncPanelOpen: StateFlow<Boolean> = _avSyncPanelOpen.asStateFlow()

    /** A/V 差值（秒，正值=音频领先，负值=视频领先） */
    internal val _avDiff = MutableStateFlow(0.0)
    val avDiff: StateFlow<Double> = _avDiff.asStateFlow()

    /** 音频 PTS（秒） */
    internal val _audioPts = MutableStateFlow(0.0)
    val audioPts: StateFlow<Double> = _audioPts.asStateFlow()

    /** 视频 PTS（秒） */
    internal val _videoPts = MutableStateFlow(0.0)
    val videoPts: StateFlow<Double> = _videoPts.asStateFlow()

    /** 当前音频延迟（秒） */
    internal val _currentAudioDelay = MutableStateFlow(0.0)
    val currentAudioDelay: StateFlow<Double> = _currentAudioDelay.asStateFlow()

    /** avdiff 历史采样（用于波形图，最多 200 点） */
    internal val _avDiffHistory = MutableStateFlow<List<Float>>(emptyList())
    val avDiffHistory: StateFlow<List<Float>> = _avDiffHistory.asStateFlow()

    /** 字幕自动同步开关 */
    internal val _subSyncEnabled = MutableStateFlow(false)
    val subSyncEnabled: StateFlow<Boolean> = _subSyncEnabled.asStateFlow()

    /** 字幕自动同步采样协程 */
    internal var avSyncJob: Job? = null
    internal var subSyncJob: Job? = null

    // 网络增强面板
    internal val _networkPanelOpen = MutableStateFlow(false)
    val networkPanelOpen: StateFlow<Boolean> = _networkPanelOpen.asStateFlow()

    // 局域网同步面板（独立入口，不再埋在「网络增强」底部）
    internal val _lanSyncPanelOpen = MutableStateFlow(false)
    val lanSyncPanelOpen: StateFlow<Boolean> = _lanSyncPanelOpen.asStateFlow()

    // GitHub 加速代理设置面板（设置 → 网络）
    internal val _githubProxyPanelOpen = MutableStateFlow(false)
    val githubProxyPanelOpen: StateFlow<Boolean> = _githubProxyPanelOpen.asStateFlow()

    // 工具面板
    internal val _toolsPanelOpen = MutableStateFlow(false)
    val toolsPanelOpen: StateFlow<Boolean> = _toolsPanelOpen.asStateFlow()

    // URL 范围扫描面板（与 PC 端 controllers/scan_controller.py 对齐，后端为 StandaloneScanner）
    internal val _scanPanelOpen = MutableStateFlow(false)
    val scanPanelOpen: StateFlow<Boolean> = _scanPanelOpen.asStateFlow()
    internal val _scanStatus = MutableStateFlow<ScanStatus?>(null)
    val scanStatus: StateFlow<ScanStatus?> = _scanStatus.asStateFlow()
    internal val _scanResults = MutableStateFlow<List<ScanResult>>(emptyList())
    val scanResults: StateFlow<List<ScanResult>> = _scanResults.asStateFlow()
    internal val _scanLoading = MutableStateFlow(false)
    val scanLoading: StateFlow<Boolean> = _scanLoading.asStateFlow()
    internal val _scanError = MutableStateFlow("")
    val scanError: StateFlow<String> = _scanError.asStateFlow()
    internal var scanPollJob: Job? = null

    // 节目提醒（与 PC 端 services/epg_reminder_service.py 对齐）
    //
    // - 启动时从 UserPrefs 加载
    // - 10 秒间隔轮询检查，60 秒提前触发弹窗
    // - 触发后通过 _triggeredReminder 暴露给 UI 显示弹窗
    // - 用户点击"切换频道"切到目标频道；点击"稍后"关闭弹窗
    // - 节目结束超过 1 小时自动清理
    internal val _reminderPanelOpen = MutableStateFlow(false)
    val reminderPanelOpen: StateFlow<Boolean> = _reminderPanelOpen.asStateFlow()
    internal val _reminders = MutableStateFlow<List<ReminderItem>>(emptyList())
    val reminders: StateFlow<List<ReminderItem>> = _reminders.asStateFlow()
    internal val _triggeredReminder = MutableStateFlow<ReminderItem?>(null)
    val triggeredReminder: StateFlow<ReminderItem?> = _triggeredReminder.asStateFlow()
    internal var reminderCheckJob: Job? = null
    /** 已通知过的提醒 ID 集合，避免同一节目重复弹窗 */
    internal val notifiedReminderIds = mutableSetOf<String>()

    // 续播位置（与 PC 端 controllers/resume_playback_controller.py 对齐）
    //
    // - 启动时从 UserPrefs 加载
    // - 自动保存：每 10 秒检查（仅 VOD/本地视频，跳过直播流）
    // - 自动恢复：fileLoaded 时延迟 400ms seek
    // - skipNextResume：队列/书签切换时跳过下次自动恢复
    internal val _resumePanelOpen = MutableStateFlow(false)
    val resumePanelOpen: StateFlow<Boolean> = _resumePanelOpen.asStateFlow()
    internal val _resumeList = MutableStateFlow<List<ResumeItem>>(emptyList())
    val resumeList: StateFlow<List<ResumeItem>> = _resumeList.asStateFlow()
    internal var resumeSaveJob: Job? = null
/** 当前正在播放的 URL（用于自动保存） */
internal var currentPlaybackUrl: String = ""
internal var currentPlaybackName: String = ""
/**
 * 最近一次「打开本地媒体」的时间戳（SystemClock.elapsedRealtime）。
 * 冷启动经 ACTION_VIEW 打开文件时，主线程还在跑 Python 初始化，loadfile 会被排队；
 * 若此时启动恢复逻辑去播上次频道，就会把外部打开顶掉。restoreLastChannel 用这个
 * 时间戳跳过恢复，保证外部传入的媒体真正起播。
 */
@Volatile
internal var externalMediaOpenedAt: Long = 0L

/** 已经提示过「不可拖动进度」的来源，避免每次 seek 都弹 */
private var unseekableHintedUrl: String = ""
/** 当前播放是否为本地视频文件（UI 据此显示暂停按钮等） */
internal val _isLocalVideoPlaying = MutableStateFlow(false)
val isLocalVideoPlaying: StateFlow<Boolean> = _isLocalVideoPlaying.asStateFlow()
internal var currentIsLocalFile: Boolean
    get() = _isLocalVideoPlaying.value
    set(value) { _isLocalVideoPlaying.value = value }

/**
 * 当前播放内容是否为音频（分类层在起播时确定，播放页据此直接路由到音乐页，
 * 而不是先进入视频播放页再叠加音乐界面）。
 */
internal val _isAudioPlayback = MutableStateFlow(false)
val isAudioPlayback: StateFlow<Boolean> = _isAudioPlayback.asStateFlow()

/** 切换播放 URL 的唯一入口：同步刷新音频/视频分类 */
internal fun updateCurrentPlaybackUrl(url: String) {
    currentPlaybackUrl = url
    _isAudioPlayback.value = isAudioUrl(url)
    // 播放会话边界：有 URL = 正在起播/播放（含起播阶段），空 URL = 已停止/已废弃。
    // 后台扫描（缩略图/媒体信息/延迟）整体挂起，避免播放期间再对其它频道建
    // ?fcc= 连接抢单播配额；播放页退到后台但仍播放时这里不会被置空，因此不恢复。
    if (url.isNotEmpty()) {
        PlaybackScanGate.pause("playback")
    } else {
        PlaybackScanGate.resume("playback-ended")
    }
    // 探针让路要按主机判定：同一条 FCC 来源上除了正在播的那一条，其它频道也得让开
    com.iptv.scanner.editor.pro.player.probe.ProbeRuntime.setPlayingUrl(url)
}

/** 播放内核确认纯音频（无扩展名的电台流等）后回填分类 */
internal fun markAudioPlayback() {
    _isAudioPlayback.value = true
}

/**
 * 系统媒体会话（音乐后台播放/锁屏/蓝牙车机）相关状态。
 *
 * - [musicSessionJob]：投影协程（把曲目/进度推给 MediaSession）
 * - [musicSessionSink]：会话命令回落到现有播放器
 * - [musicSessionMetaCache]：本地音频内嵌标签/封面缓存（按 URL）
 */
internal var musicSessionJob: Job? = null
internal var musicSessionSink: com.iptv.scanner.editor.pro.media.MusicSessionCommandSink? = null
internal val musicSessionMetaCache =
    mutableMapOf<String, com.iptv.scanner.editor.pro.media.MusicSessionTrack>()

/**
 * 音乐队列持久化状态（顺序/随机序/当前位置）。
 *
 * - [musicQueueJob]：周期性保存 + 冷启动重建的反向恢复协程
 * - [musicQueueSavedAt]：保存节流时间戳
 * - [musicQueueRestored]：本次进程是否已从磁盘恢复过（避免重复覆盖运行时随机序）
 */
internal var musicQueueJob: kotlinx.coroutines.Job? = null
internal var musicQueueSavedAt: Long = 0L
internal var musicQueueRestored: Boolean = false

    /** 跳过下次自动恢复（队列/书签切换时设置） */
    internal var skipNextResumeFlag: Boolean = false

    // 书签（与 PC 端 controllers/bookmark_controller.py 对齐）
    //
    // - 以 URL 分组，同 URL 0.5s 容差内覆盖
    // - 当前 URL 书签列表 + 全部书签列表（"当前文件/所有文件"视图切换）
    // - 跳转时若跨 URL，调用 skipNextResume 避免续播位置覆盖书签位置
    internal val _bookmarkPanelOpen = MutableStateFlow(false)
    val bookmarkPanelOpen: StateFlow<Boolean> = _bookmarkPanelOpen.asStateFlow()
    /** 视图模式：true=当前文件，false=所有文件 */
    internal val _bookmarkShowCurrent = MutableStateFlow(true)
    val bookmarkShowCurrent: StateFlow<Boolean> = _bookmarkShowCurrent.asStateFlow()
    /** 当前 URL 的书签列表 */
    internal val _currentBookmarks = MutableStateFlow<List<BookmarkItem>>(emptyList())
    val currentBookmarks: StateFlow<List<BookmarkItem>> = _currentBookmarks.asStateFlow()
    /** 所有书签列表（按 createdAt 降序） */
    internal val _allBookmarks = MutableStateFlow<List<BookmarkItem>>(emptyList())
    val allBookmarks: StateFlow<List<BookmarkItem>> = _allBookmarks.asStateFlow()

    // EPG 时间线视图（与 PC 端 EpgTimelineDialog + Web 端 renderEpgTimeline 对齐）
    //
    // 多频道 × 24h 横向网格，Canvas 自绘，支持：
    // - 频道范围筛选（全部/收藏/当前分组）
    // - 日期切换（±7 天）
    // - 当前时间竖线 + 自动滚动到当前时间
    // - 节目块点击：过去→回看，当前/未来→提醒

    /** 时间线频道范围（与 Web 端 select 一致） */

    /** 时间线单行数据（一个频道 + 当日节目列表） */

    internal val _epgTimelineOpen = MutableStateFlow(false)
    val epgTimelineOpen: StateFlow<Boolean> = _epgTimelineOpen.asStateFlow()

    internal val _epgTimelineLoading = MutableStateFlow(false)
    val epgTimelineLoading: StateFlow<Boolean> = _epgTimelineLoading.asStateFlow()

    internal val _epgTimelineRows = MutableStateFlow<List<EpgTimelineRow>>(emptyList())
    val epgTimelineRows: StateFlow<List<EpgTimelineRow>> = _epgTimelineRows.asStateFlow()

    /** EPG 时间线按行懒加载：进行中的行索引（防同窗口重复并发加载） */
    internal val epgTimelinePendingRows = mutableSetOf<Int>()

    /** EPG 时间线数据代次：范围/日期切换时递增，使仍在途的旧懒加载结果失效 */
    internal var epgTimelineGeneration = 0

    internal val _epgTimelineRange = MutableStateFlow(EpgTimelineRange.ALL)
    val epgTimelineRange: StateFlow<EpgTimelineRange> = _epgTimelineRange.asStateFlow()

    /** 日期偏移（0=今天，-1=昨天，1=明天，范围 ±7） */
    internal val _epgTimelineDateOffset = MutableStateFlow(0)
    val epgTimelineDateOffset: StateFlow<Int> = _epgTimelineDateOffset.asStateFlow()

    /** 时间线加载状态文本（用于 UI 显示） */
    internal val _epgTimelineStatus = MutableStateFlow("")
    val epgTimelineStatus: StateFlow<String> = _epgTimelineStatus.asStateFlow()

    // 全局搜索（与 PC 端 UnifiedSearchDialog + Web 端 search 面板对齐）
    //
    // 搜索范围：
    // - 频道：name / group / url（与 PC 端一致）
    // - 节目：title / desc（与 EpgPanel 局部搜索一致，比 PC 端多搜 desc）
    //
    // 节目搜索异步遍历 epgCache（已加载的频道），上限 200 条（与 PC 端一致）。

    /** 搜索范围 */

    /** 搜索结果（密封类：频道 / 节目） */

    internal val _searchPanelOpen = MutableStateFlow(false)
    val searchPanelOpen: StateFlow<Boolean> = _searchPanelOpen.asStateFlow()

    internal val _searchResults = MutableStateFlow<List<SearchResult>>(emptyList())
    val searchResults: StateFlow<List<SearchResult>> = _searchResults.asStateFlow()

    internal val _searchLoading = MutableStateFlow(false)
    val searchLoading: StateFlow<Boolean> = _searchLoading.asStateFlow()

    internal val _searchScope = MutableStateFlow(SearchScope.ALL)
    val searchScope: StateFlow<SearchScope> = _searchScope.asStateFlow()

    internal var searchJob: Job? = null

    // 流质量检测（与 PC 端 get_live_media_info + Web 端 stream_quality 面板对齐）
    //
    // 详细展示 mpv 实时流信息：视频/音频/网络/缓存/丢帧/硬件解码。
    // 数据来源：mpv.getPropertyString/Int/Double（只读，无需持久化）。

    internal val _streamQualityPanelOpen = MutableStateFlow(false)
    val streamQualityPanelOpen: StateFlow<Boolean> = _streamQualityPanelOpen.asStateFlow()

    // 新增功能面板（与 PC 端功能对齐）

    /** 主题模式：dark / light / system */
    internal val _themeMode = MutableStateFlow(userPrefs.getThemeMode())
    val themeMode: StateFlow<String> = _themeMode.asStateFlow()

    /** 液态玻璃效果开关（Android 12+ 生效，低版本降级为纯色） */
    internal val _liquidGlass = MutableStateFlow(userPrefs.getLiquidGlass())
    val liquidGlass: StateFlow<Boolean> = _liquidGlass.asStateFlow()

    fun setLiquidGlass(enabled: Boolean) {
        _liquidGlass.value = enabled
        userPrefs.setLiquidGlass(enabled)
    }

    /**
     * 液态玻璃边缘折射开关（默认开启）。
     * 玻璃组件分散在大量面板里，通过全局状态下发，避免把开关值逐层穿过各布局。
     */
    internal val _glassRefraction = MutableStateFlow(userPrefs.getGlassRefraction())
    val glassRefraction: StateFlow<Boolean> = _glassRefraction.asStateFlow()

    fun setGlassRefraction(enabled: Boolean) {
        _glassRefraction.value = enabled
        com.iptv.scanner.editor.pro.ui.theme.GlassRefractionSettings.enabled = enabled
        userPrefs.setGlassRefraction(enabled)
    }

    init {
        com.iptv.scanner.editor.pro.ui.theme.GlassRefractionSettings.enabled = _glassRefraction.value
        // 玻璃效果各项：浅色 / 深色各读一套，未改过设置时即调优后的最终取值
        listOf(false, true).forEach { dark ->
            com.iptv.scanner.editor.pro.ui.theme.GlassTuning.set(
                dark,
                com.iptv.scanner.editor.pro.ui.theme.GlassParams(
                    opacity = userPrefs.getGlassOpacity(dark),
                    frost = userPrefs.getGlassFrost(dark),
                    gloss = userPrefs.getGlassGloss(dark),
                    tintStrength = userPrefs.getGlassTint(dark),
                    border = userPrefs.getGlassBorder(dark),
                    depth = userPrefs.getGlassDepth(dark),
                    blur = userPrefs.getGlassBlur(dark),
                    refraction = userPrefs.getGlassRefractionStrength(dark),
                    rimWidth = userPrefs.getGlassRimWidth(dark),
                    scrim = userPrefs.getGlassScrim(dark),
                    sampledTier = userPrefs.getGlassSampleTier(dark),
                    dispersion = userPrefs.getGlassDispersion(dark),
                    tintTone = userPrefs.getGlassTintTone(dark)
                )
            )
        }
    }

    /**
     * 写入某主题那套玻璃参数（全部一起存）：调整即重绘所有玻璃层，无需重启或重进页面。
     * [dark] 是「正在编辑哪一套」，与当前界面主题无关。
     */
    fun setGlassParams(dark: Boolean, params: com.iptv.scanner.editor.pro.ui.theme.GlassParams) {
        com.iptv.scanner.editor.pro.ui.theme.GlassTuning.set(dark, params)
        userPrefs.setGlassOpacity(dark, params.opacity)
        userPrefs.setGlassFrost(dark, params.frost)
        userPrefs.setGlassGloss(dark, params.gloss)
        userPrefs.setGlassTint(dark, params.tintStrength)
        userPrefs.setGlassBorder(dark, params.border)
        userPrefs.setGlassDepth(dark, params.depth)
        userPrefs.setGlassBlur(dark, params.blur)
        userPrefs.setGlassRefractionStrength(dark, params.refraction)
        userPrefs.setGlassRimWidth(dark, params.rimWidth)
        userPrefs.setGlassScrim(dark, params.scrim)
        userPrefs.setGlassSampleTier(dark, params.sampledTier)
        userPrefs.setGlassDispersion(dark, params.dispersion)
        userPrefs.setGlassTintTone(dark, params.tintTone)
        syncGlassRefractionSwitch()
    }

    /** 两套里只要有一套折射强度 > 0 就保留实时折射能力，0 视为关闭 */
    private fun syncGlassRefractionSwitch() {
        val tuning = com.iptv.scanner.editor.pro.ui.theme.GlassTuning
        val on = tuning.light.refraction > 0 || tuning.dark.refraction > 0
        if (_glassRefraction.value != on) {
            _glassRefraction.value = on
            com.iptv.scanner.editor.pro.ui.theme.GlassRefractionSettings.enabled = on
            userPrefs.setGlassRefraction(on)
        }
    }

    /** 恢复默认：只还原当前选中的这套（浅色 / 深色） */
    fun resetGlassTuning(dark: Boolean) {
        setGlassParams(dark, com.iptv.scanner.editor.pro.ui.theme.GlassParams())
    }

    // 侧边栏风格显示设置开关项
    internal val _osdShowTime = MutableStateFlow(userPrefs.isOsdShowTime())
    val osdShowTime: StateFlow<Boolean> = _osdShowTime.asStateFlow()
    internal val _perChannelSettingsEnabled = MutableStateFlow(userPrefs.isPerChannelPlayerSettings())
    internal val _osdShowNetSpeed = MutableStateFlow(userPrefs.isOsdShowNetSpeed())
    val osdShowNetSpeed: StateFlow<Boolean> = _osdShowNetSpeed.asStateFlow()
    internal val _osdHideChannelNum = MutableStateFlow(userPrefs.isOsdHideChannelNum())
    val osdHideChannelNum: StateFlow<Boolean> = _osdHideChannelNum.asStateFlow()
    internal val _osdDisableEpg = MutableStateFlow(userPrefs.isOsdDisableEpg())
    val osdDisableEpg: StateFlow<Boolean> = _osdDisableEpg.asStateFlow()
    internal val _osdDisableFavorite = MutableStateFlow(userPrefs.isOsdDisableFavorite())
    val osdDisableFavorite: StateFlow<Boolean> = _osdDisableFavorite.asStateFlow()
    internal val _osdShowListIcon = MutableStateFlow(userPrefs.isOsdShowListIcon())
    val osdShowListIcon: StateFlow<Boolean> = _osdShowListIcon.asStateFlow()
    internal val _osdShowBottomIcon = MutableStateFlow(userPrefs.isOsdShowBottomIcon())
    val osdShowBottomIcon: StateFlow<Boolean> = _osdShowBottomIcon.asStateFlow()

    /** 最近打开文件面板 */
    internal val _recentPanelOpen = MutableStateFlow(false)
    val recentPanelOpen: StateFlow<Boolean> = _recentPanelOpen.asStateFlow()
    internal val _recentFiles = MutableStateFlow<List<RecentEntry>>(emptyList())
    val recentFiles: StateFlow<List<RecentEntry>> = _recentFiles.asStateFlow()

    /** 切片导出面板 */
    internal val _clipExportPanelOpen = MutableStateFlow(false)
    val clipExportPanelOpen: StateFlow<Boolean> = _clipExportPanelOpen.asStateFlow()
    internal val _clipExportProgress = MutableStateFlow(0)
    val clipExportProgress: StateFlow<Int> = _clipExportProgress.asStateFlow()
    internal val _clipExportStatus = MutableStateFlow("")
    val clipExportStatus: StateFlow<String> = _clipExportStatus.asStateFlow()

    /** 音频可视化面板 */
    internal val _audioVisualizerOpen = MutableStateFlow(false)
    val audioVisualizerOpen: StateFlow<Boolean> = _audioVisualizerOpen.asStateFlow()
    /** 频谱数据（0-1 归一化，64 个频段） */
    internal val _audioSpectrum = MutableStateFlow(FloatArray(AppViewModel.AUDIO_SPECTRUM_BANDS) { 0f })
    val audioSpectrum: StateFlow<FloatArray> = _audioSpectrum.asStateFlow()
    /** 频谱不可用原因（空=正常）。真频谱失败时给用户明确提示，绝不提供模拟数据 */
    internal val _audioSpectrumError = MutableStateFlow("")
    val audioSpectrumError: StateFlow<String> = _audioSpectrumError.asStateFlow()
    fun setAudioSpectrumError(msg: String) {
        _audioSpectrumError.value = msg
    }

    // ---------------- 空闲停绘（C） ----------------
    // 判定：连续 [IDLE_TIMEOUT_MS] 无用户输入 + 最近 2s 无音频能量 + 无任何面板打开 + 屏保未激活。
    // 处于空闲时，频谱回调不再向 UI 推送新数据（停止重绘与重组），音频恢复或用户按键时立刻恢复。
    internal val _idle = MutableStateFlow(false)
    val idle: StateFlow<Boolean> = _idle.asStateFlow()

    /** 屏保激活标志（D 使用）。屏保需要自己的动画，激活期间不算空闲 */
    internal val _screenSaverActive = MutableStateFlow(false)

    // ---------------- 屏保（D） ----------------
    /** 屏保是否正在显示 */
    internal val _screenSaverVisible = MutableStateFlow(false)
    val screenSaverVisible: StateFlow<Boolean> = _screenSaverVisible.asStateFlow()

    /** 屏保开关（设置项，持久化到 UserPrefs） */
    internal val _screenSaverEnabled = MutableStateFlow(userPrefs.isScreenSaverEnabled())
    val screenSaverEnabled: StateFlow<Boolean> = _screenSaverEnabled.asStateFlow()

    /** 进入屏保前的等待时间（分钟） */
    internal val _screenSaverTimeoutMinutes = MutableStateFlow(userPrefs.getScreenSaverTimeoutMinutes())
    val screenSaverTimeoutMinutes: StateFlow<Int> = _screenSaverTimeoutMinutes.asStateFlow()

    /** 应用是否在前台（后台不进入屏保） */
    @Volatile
    internal var appForeground: Boolean = true

    fun setScreenSaverEnabled(enabled: Boolean) {
        _screenSaverEnabled.value = enabled
        userPrefs.setScreenSaverEnabled(enabled)
        if (!enabled) dismissScreenSaver("disabled")
        Log.i(TAG, "[SS] enabled=$enabled")
    }

    fun setScreenSaverTimeoutMinutes(minutes: Int) {
        val v = minutes.coerceIn(1, 60)
        _screenSaverTimeoutMinutes.value = v
        userPrefs.setScreenSaverTimeoutMinutes(v)
        Log.i(TAG, "[SS] timeout=${v}min")
    }

    fun noteAppForeground(foreground: Boolean) {
        appForeground = foreground
        if (!foreground) dismissScreenSaver("background")
    }

    fun dismissScreenSaver(reason: String = "input") {
        if (!_screenSaverVisible.value) return
        _screenSaverVisible.value = false
        _screenSaverActive.value = false
        lastUserInputAt = android.os.SystemClock.elapsedRealtime()
        Log.i(TAG, "[SS] dismiss reason=$reason")
    }

    private fun evaluateScreenSaver() {
        if (!_screenSaverEnabled.value) return
        if (!appForeground) return
        if (_screenSaverVisible.value) return
        val playing = _playbackState.value.mode.isPlaying && !_player.value.paused.value
        val timeoutMs = _screenSaverTimeoutMinutes.value * 60_000L
        val now = android.os.SystemClock.elapsedRealtime()
        val idleFor = now - lastUserInputAt
        if (!playing && !anyPanelOpen && idleFor >= timeoutMs) {
            _screenSaverVisible.value = true
            _screenSaverActive.value = true
            Log.i(
                TAG,
                "[SS] show idleFor=${idleFor}ms timeout=${_screenSaverTimeoutMinutes.value}min" +
                    " playing=$playing panelsOpen=${anyPanelOpen}"
            )
        }
    }

    @Volatile
    internal var lastUserInputAt: Long = android.os.SystemClock.elapsedRealtime()

    @Volatile
    internal var lastAudioAt: Long = 0L

    /** 观测点：进入空闲次数 / 空闲期间丢弃的频谱帧数 */
    internal val idleEnterCount = java.util.concurrent.atomic.AtomicInteger()
    internal val spectrumFramesDropped = java.util.concurrent.atomic.AtomicInteger()

    /** 记录一次用户操作（按键/触摸），立即退出空闲与屏保 */
    fun noteUserInput() {
        lastUserInputAt = android.os.SystemClock.elapsedRealtime()
        if (_screenSaverVisible.value) dismissScreenSaver("user-input")
        if (_idle.value) {
            _idle.value = false
            Log.i(TAG, "[IDLE] exit reason=user-input enterCount=${idleEnterCount.get()} droppedFrames=${spectrumFramesDropped.get()}")
        }
    }

    private fun evaluateIdle() {
        val now = android.os.SystemClock.elapsedRealtime()
        val silentFor = now - lastAudioAt
        val inputIdleFor = now - lastUserInputAt
        val panelsOpen = anyPanelOpen
        val shouldIdle = silentFor > AUDIO_SILENCE_MS &&
            inputIdleFor >= IDLE_TIMEOUT_MS && !panelsOpen && !_screenSaverActive.value
        if (shouldIdle && !_idle.value) {
            _idle.value = true
            idleEnterCount.incrementAndGet()
            Log.i(
                TAG,
                "[IDLE] enter after ${inputIdleFor}ms no-input / ${silentFor}ms silent" +
                    " enterCount=${idleEnterCount.get()}"
            )
        } else if (!shouldIdle && _idle.value) {
            _idle.value = false
            Log.i(
                TAG,
                "[IDLE] exit reason=" + when {
                    _screenSaverActive.value -> "screensaver"
                    panelsOpen -> "panel-open"
                    silentFor <= AUDIO_SILENCE_MS -> "audio"
                    else -> "input"
                } + " droppedFrames=${spectrumFramesDropped.get()}"
            )
        }
    }

    init {
        // 每 1s 评估一次空闲状态（廉价定时器，空闲后视觉侧不再产生新帧）
        viewModelScope.launch {
            while (true) {
                delay(1_000L)
                evaluateIdle()
                evaluateScreenSaver()
            }
        }
        // 台标加载失败后由 Python 重新解析，这里把新地址写回频道列表并触发重组
        viewModelScope.launch {
            LogoFallbackBus.updates.collect { updates ->
                if (updates.isEmpty()) return@collect
                val byIndex = updates.associate { it.index to it.logo }
                _channels.value = _channels.value.mapIndexed { index, channel ->
                    val replacement = byIndex[index]
                    if (replacement != null && channel.logo != replacement) {
                        channel.copy(logo = replacement)
                    } else {
                        channel
                    }
                }
                val info = _channelDisplayInfo.value
                byIndex[info.idx]?.let { replacement ->
                    if (info.logo != replacement) {
                        _channelDisplayInfo.value = info.copy(logo = replacement)
                    }
                }
            }
        }
    }

    /** 歌词面板 */
    internal val _lyricsOpen = MutableStateFlow(false)
    val lyricsOpen: StateFlow<Boolean> = _lyricsOpen.asStateFlow()
    /** 当前歌词行列表 */
    internal val _lyricsLines = MutableStateFlow<List<LyricsLine>>(emptyList())
    val lyricsLines: StateFlow<List<LyricsLine>> = _lyricsLines.asStateFlow()
    /** 当前歌词是否没有时间轴（纯文本内嵌歌词）：不做逐行高亮 */
    internal val _lyricsUnsynced = MutableStateFlow(false)
    val lyricsUnsynced: StateFlow<Boolean> = _lyricsUnsynced.asStateFlow()
    /** 当前高亮的歌词行索引 */
    internal val _currentLyricLine = MutableStateFlow(-1)
    val currentLyricLine: StateFlow<Int> = _currentLyricLine.asStateFlow()

    // DLNA 投屏状态流（需在 anyPanelOpenFlow 组合之前初始化）
    internal val _dlnaPanelOpen = MutableStateFlow(false)
    val dlnaPanelOpen: StateFlow<Boolean> = _dlnaPanelOpen.asStateFlow()
    internal val _dlnaScanning = MutableStateFlow(false)
    val dlnaScanning: StateFlow<Boolean> = _dlnaScanning.asStateFlow()
    internal val _dlnaDevices = MutableStateFlow<List<com.iptv.scanner.editor.pro.player.DlnaDevice>>(emptyList())
    val dlnaDevices: StateFlow<List<com.iptv.scanner.editor.pro.player.DlnaDevice>> = _dlnaDevices.asStateFlow()
    /** 当前投播中的设备（null=未投屏） */
    internal val _dlnaConnected = MutableStateFlow<com.iptv.scanner.editor.pro.player.DlnaDevice?>(null)
    val dlnaConnected: StateFlow<com.iptv.scanner.editor.pro.player.DlnaDevice?> = _dlnaConnected.asStateFlow()

    val anyPanelOpenFlow: StateFlow<Boolean> = combine(
        _channelsPanelOpen, _epgPanelOpen, _menuPanelOpen, _tvUnifiedPanelOpen,
        _fileBrowserOpen, _sourceManagerOpen, _playerSettingsOpen, _videoSettingsOpen,
        _audioSettingsOpen, _subtitleSettingsOpen, _subtitleSearchOpen, _playbackPanelOpen,
        _screenshotPanelOpen, _viewSettingsOpen, _aboutPanelOpen, _mappingPanelOpen,
        _avSyncPanelOpen, _networkPanelOpen, _lanSyncPanelOpen, _githubProxyPanelOpen, _toolsPanelOpen, _scanPanelOpen,
        _reminderPanelOpen, _resumePanelOpen, _bookmarkPanelOpen, _epgTimelineOpen,
        _searchPanelOpen, _streamQualityPanelOpen, _recentPanelOpen, _clipExportPanelOpen,
        _audioVisualizerOpen, _lyricsOpen, _exitConfirmOpen, _channelInfoOpen,
        _dlnaPanelOpen, _bottomBarStylePickerOpen,
        _openUrlDialogOpen, _updateDialogOpen, _landscapeSidebarVisible, _playerToolsOpen
    ) { arr -> arr.any { it } }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5000), false)

    /**
     * PiP / 全屏切换回调（Activity 注入，ViewModel 不能直接调用 Activity 方法）。
     *
     * 必须持有强引用：lambda 只被 WeakReference 引用时，除注入那一刻外没有任何强引用，
     * 下一次 GC 就会被回收，之后点击画中画、双击视频、点全屏按钮全部静默失效。
     * ViewModel 生命周期不超出宿主 Activity，在 Activity.onDestroy 中置空即可避免泄漏。
     */
    var onEnterPip: (() -> Unit)? = null

    var onToggleFullscreen: (() -> Unit)? = null

    /** 退出「竖屏进入的横屏全屏」回调（Activity 注入，负责解锁方向并转回竖屏） */
    var onExitPortraitFullscreen: (() -> Unit)? = null

    fun toggleFullscreen() {
        onToggleFullscreen?.invoke()
    }

    /**
     * 应用内强制横屏布局。
     *
     * 大屏设备（sw>=600dp，Android 12L+）系统会忽略 Activity 的
     * requestedOrientation 请求，导致「点击全屏按钮屏幕不旋转」。
     * 该状态让 UI 在物理方向不变时也渲染横屏播放布局（应用内伪全屏），
     * 与系统旋转成功时（configuration 变为横屏）的效果对齐。
     */
    internal val _forceLandscapeLayout = MutableStateFlow(false)
    val forceLandscapeLayout: StateFlow<Boolean> = _forceLandscapeLayout.asStateFlow()
    fun setForceLandscapeLayout(value: Boolean) {
        _forceLandscapeLayout.value = value
    }

    // ------------------------------------------------------------------
    // DLNA 投屏：搜索局域网电视/盒子，把当前频道流推给电视播放
    // ------------------------------------------------------------------
    fun toggleDlnaPanel() {
        _dlnaPanelOpen.value = !_dlnaPanelOpen.value
        if (_dlnaPanelOpen.value) scanDlna()
    }

    fun dismissDlnaPanel() {
        _dlnaPanelOpen.value = false
    }

    /**
     * SSDP 搜索局域网 DLNA 设备。
     * @param host 非空时向该 IP 发单播 M-SEARCH（组播被路由器/模拟器 NAT 拦截时的兜底）
     */
    fun scanDlna(host: String? = null) {
        if (_dlnaScanning.value) return
        _dlnaScanning.value = true
        _dlnaDevices.value = emptyList()
        viewModelScope.launch {
            val devices = try {
                if (host.isNullOrBlank()) {
                    com.iptv.scanner.editor.pro.player.DlnaCast.search(getApplication())
                } else {
                    com.iptv.scanner.editor.pro.player.DlnaCast.searchHost(getApplication(), host.trim())
                }
            } catch (e: Exception) {
                Log.e(TAG, "scanDlna failed", e)
                emptyList()
            }
            _dlnaDevices.value = devices
            _dlnaScanning.value = false
            if (devices.isEmpty()) {
                showOsd(
                    "投屏",
                    if (host.isNullOrBlank()) "未发现设备，请确认电视与本机在同一网络"
                    else "未发现设备，请确认电视 IP 是否正确且已开启投屏"
                )
            }
        }
    }

    /** 投播当前频道到指定设备 */
    fun castToDevice(device: com.iptv.scanner.editor.pro.player.DlnaDevice) {
        val url = getCurrentPlaybackUrl()
        if (url.isEmpty()) {
            showOsd("投屏", "请先选择要播放的频道")
            return
        }
        val chName = channels.value.getOrNull(_currentIdx.value)?.name ?: "IPTV"
        showOsd("投屏中", "正在连接 ${device.name}")
        viewModelScope.launch {
            val ok = try {
                com.iptv.scanner.editor.pro.player.DlnaCast.cast(device, url, chName)
            } catch (e: Exception) {
                Log.e(TAG, "castToDevice failed", e)
                false
            }
            if (ok) {
                _dlnaConnected.value = device
                _dlnaPanelOpen.value = false
                showOsd("投屏成功", "正在 ${device.name} 上播放")
            } else {
                showOsd("投屏失败", "设备无响应，请重试")
            }
        }
    }

    /** 停止电视端播放并断开投屏 */
    fun stopDlnaCast() {
        val device = _dlnaConnected.value ?: return
        viewModelScope.launch {
            try {
                com.iptv.scanner.editor.pro.player.DlnaCast.stop(device)
            } catch (_: Exception) {
            }
            _dlnaConnected.value = null
            showOsd("投屏已断开", device.name)
        }
    }

    /** 刷新 UI 状态 */
    internal val _refreshing = MutableStateFlow(false)
    val refreshing: StateFlow<Boolean> = _refreshing.asStateFlow()

    // HDR 输出模式（与 PC 端 hdr_output_mode 对齐）
    //
    // 模式：disable / tonemap / passthrough
    // Android 端不改变 vo（保持用户选择），只在文件加载时应用 HDR 配置。

    /** HDR 输出模式（历史 auto/scrgb 与 passthrough 等价，读取时归一） */
    internal val _hdrMode = MutableStateFlow(
        when (userPrefs.getHdrMode().lowercase()) {
            "auto", "scrgb", "passthrough" -> HdrMode.PASSTHROUGH
            "tonemap" -> HdrMode.TONEMAP
            else -> HdrMode.DISABLE
        }
    )
    val hdrMode: StateFlow<HdrMode> = _hdrMode.asStateFlow()

    /**
     * HLG 自动推断档位（auto / compat / never，默认 auto）。
     *
     * 只在“传递函数缺失 + BT.2020 原色 + BT.2020 NCL 矩阵 + 位深足够”同时成立时
     * 才按 HLG 处理；单频道可以在频道级设置里覆盖。
     */
    internal val _hlgInferMode = MutableStateFlow(
        com.iptv.scanner.editor.pro.player.normalizeHlgInferMode(
            userPrefs.getHlgInferMode())
    )
    val hlgInferMode: StateFlow<String> = _hlgInferMode.asStateFlow()

    /**
     * 坏包后只解关键帧（默认关闭）。
     *
     * 开关只决定“要不要真的下发 vd-lavc-skipframe=nonkey”；该选项带 UPDATE_VD，
     * 切换一次就重建一次解码器，误触发本身就是卡顿，所以默认关闭、关着只统计。
     */
    internal val _packetLossSkipNonkey = MutableStateFlow(userPrefs.getPacketLossSkipNonkey())
    val packetLossSkipNonkey: StateFlow<Boolean> = _packetLossSkipNonkey.asStateFlow()

    /** 单频道 HLG 推断覆盖（null/inherit=跟随全局），由频道级设置带入 */
    internal var currentHlgInferOverride: String? = null
    /** HLG 推断滤镜当前是否已下发；换台/重新加载后必须复位 */
    internal var hlgInferFilterActive: Boolean = false

    /**
     * 片源参数延时复查（与 PC 端 _RECHECK_DELAYS_MS 对齐）。
     *
     * FILE_LOADED 时 video-params/gamma 可能还没就绪，空值直接判“非 HDR”会把
     * HDR 片源当成 SDR 处理，菜单显示与实际输出不一致。这里按固定节奏重试，
     * 次数用尽仍无参数才按非 HDR 处理。
     */
    internal var hdrRecheckJob: Job? = null
    internal var hdrRecheckAttempts = 0

    /**
     * HDR 属性快照请求去重：Compose 重组可能在同一个 fileLoadSeq 上反复调用
     * applyHdrOnFileLoaded，同键请求只保留一个后台读取。
     */
    internal val hdrProbeInFlight: MutableSet<String> =
        java.util.Collections.synchronizedSet(mutableSetOf())

    /** 每次 FILE_LOADED 递增：换台时 fileLoaded 可能不变，HDR 配置需要按它重新应用 */
    internal val fileLoadSeq: StateFlow<Int> get() = mpvSingleton.fileLoadSeq

    /** 开发者自检入口：强制杜比面板能力 / 片源 profile，用来验证三态各分支 */
    internal var dvPanelOverride: String? = null
    internal var dvProfileOverride: Int? = null
    /** 最近一次杜比视界判定：探测原始值 + 实际路径，供诊断面板展示 */
    internal var lastDvDecision: String = ""

    /** 色彩兼容模式（默认关闭；开启后强制保守 SDR 参数，仅 gpu/gpu-next 生效） */
    internal val _colorCompatMode = MutableStateFlow(
        runCatching { userPrefs.isColorCompatMode() }.getOrDefault(false)
    )
    val colorCompatMode: StateFlow<Boolean> = _colorCompatMode.asStateFlow()

    /**
     * 自动帧率：直播 / 点播各自一个开关，默认关闭。
     *
     * 开启后按片源帧率匹配屏幕刷新率（50Hz 片源在 50Hz 面板不再 3:2 抖动）；
     * 默认关是因为切换显示模式会让 HDMI 重新握手，个别设备会黑屏一下。
     */
    internal val _autoFrameRateLive = MutableStateFlow(
        runCatching { userPrefs.isAutoFrameRateLive() }.getOrDefault(false)
    )
    val autoFrameRateLive: StateFlow<Boolean> = _autoFrameRateLive.asStateFlow()
    internal val _autoFrameRateVod = MutableStateFlow(
        runCatching { userPrefs.isAutoFrameRateVod() }.getOrDefault(false)
    )
    val autoFrameRateVod: StateFlow<Boolean> = _autoFrameRateVod.asStateFlow()

    /** 直播/点播分类跟随播放状态，自动帧率按它选对应开关 */
    internal var autoFrameRateJob: Job? = null

    /** 音乐播放页全屏可视化风格：0=极光频谱 1=环形脉冲 2=粒子流体 3=流动极光 */
    internal val _visualizerStyle = MutableStateFlow(
        runCatching { userPrefs.getMusicVisualizerStyle() }.getOrDefault(3)
    )
    val visualizerStyle: StateFlow<Int> = _visualizerStyle.asStateFlow()

    /** 音乐播放模式：只作用于音频列表，持久化后重启仍保留 */
    internal val _musicPlayMode = MutableStateFlow(
        MusicPlayMode.entries.getOrElse(
            runCatching { userPrefs.getMusicPlayMode() }.getOrDefault(0)
        ) { MusicPlayMode.SEQUENTIAL }
    )
    val musicPlayMode: StateFlow<MusicPlayMode> = _musicPlayMode.asStateFlow()
    internal val musicShuffleHistory = mutableListOf<Int>()
    internal val musicShuffleBackStack = mutableListOf<Int>()
    internal val musicShuffleHistoryMax = 50

    // 初始化流程

    // 频道列表加载

    /** 加载所有频道和分组 */

    /** 删除指定索引的频道（本地列表管理） */

    /** 清空所有本地频道（source 为空的频道） */

    /** 加载用户偏好（收藏/历史/队列/提醒/续播位置/书签） */

    // 频道列表面板状态

    // 频道播放

    internal var playChannelDebounceJob: Job? = null

    internal var uiUpdateJob: kotlinx.coroutines.Job? = null

    // 超时换源 / 断线重连 / 倍速控制 setter

    /** 设置超时换源档位（0-5） */

    /** 设置断线重连档位（0-5） */

    /** 倍速恢复 1.0x */

    /** 设置倍速参数字符串（格式：min,max,slowStep,fastStep,fastStep2,threshold） */

    // EPG 时区偏移（与侧边栏 TIME_ZONE_SELECT 对齐）

    /** EPG 时区偏移档位（0-25） */
    internal val _epgTimezoneOffset = MutableStateFlow(userPrefs.getEpgTimezoneOffset())
    val epgTimezoneOffset: StateFlow<Int> = _epgTimezoneOffset.asStateFlow()

    /** 设置 EPG 时区偏移档位 */

    // EPG 缓存定时策略（与侧边栏 EPGCACHE_SELECT 对齐）

    /** EPG 缓存定时档位（0-11） */
    internal val _epgCacheSchedule = MutableStateFlow(userPrefs.getEpgCacheSchedule())
    val epgCacheSchedule: StateFlow<Int> = _epgCacheSchedule.asStateFlow()

    /** 设置 EPG 缓存定时档位 */

    // 画面锁定 / 换源不黑屏（与侧边栏 EYE_PROTECTION 对齐）

    /** 画面锁定开关（true=换源保持画面，false=换源黑屏） */
    internal val _screenLock = MutableStateFlow(userPrefs.getScreenLock())
    val screenLock: StateFlow<Boolean> = _screenLock.asStateFlow()

    /** 设置画面锁定 */

    // 分屏模式（手机端：视频+频道列表并排显示）

    /** 分屏模式开关（仅 PHONE 模式生效） */
    internal val _splitMode = MutableStateFlow(userPrefs.getSplitMode())
    val splitMode: StateFlow<Boolean> = _splitMode.asStateFlow()

    /** 切换分屏模式 */

    // 横屏分屏模式（TV/横屏播放页：左视频+控制条，右常驻面板；关闭=传统全屏）

    /**
     * 横屏分屏开关（默认开启；全屏按钮切换）。
     * TV 端不进分屏布局，恒为全屏页面（手机横屏行为不变）。
     */
    internal val _landscapeSplitMode =
        MutableStateFlow(_uiMode.value != UiMode.TV && userPrefs.getLandscapeSplitMode())
    val landscapeSplitMode: StateFlow<Boolean> = _landscapeSplitMode.asStateFlow()

    /** 用户持久化的横屏分屏偏好：全屏进出只临时改布局档位，不改写这份偏好 */
    private var landscapeSplitPref = userPrefs.getLandscapeSplitMode()

    /**
     * 统一全屏状态：竖屏播放页、手机横屏分屏、平板分屏点「全屏」都落到这一个状态。
     *
     * 之前横屏分屏入口直接改 landscapeSplitMode，竖屏入口另走 portraitFullscreen 覆盖，
     * 两条路径各自记账：竖屏进来时先渲染一帧分屏页，全屏态再按按钮也会被当成「还没进全屏」。
     * 现在进入统一走 [enterFullscreen]，退出统一走 [exitFullscreen]，按进入前的档位还原布局。
     */
    internal val _fullscreenActive = MutableStateFlow(false)
    val fullscreenActive: StateFlow<Boolean> = _fullscreenActive.asStateFlow()

    /** 进入全屏前的布局档位，决定退出全屏回到哪一页 */
    private enum class FullscreenOrigin { NONE, PORTRAIT, SPLIT }
    private var fullscreenOrigin = FullscreenOrigin.NONE

    /**
     * 是否处于「竖屏点全屏/双击进入的横屏全屏」。
     *
     * 竖屏全屏与普通横屏的区别：普通横屏默认落分屏播放页（landscapeSplitMode 默认 true），
     * 而竖屏点全屏的意图是看全屏视频，必须落传统全屏页；退出时（BACK / 返回分屏按钮）
     * 也要回到竖屏播放页，而不是留在横屏。
     *
     * 该标记只作为布局覆盖层（TvPlayerLayout 里 `!portraitFullscreen` 才进分屏），
     * 不改写、不落盘 landscapeSplitMode，退出竖屏后用户的横屏分屏偏好原样保留。
     */
    internal val _portraitFullscreen = MutableStateFlow(false)
    val portraitFullscreen: StateFlow<Boolean> = _portraitFullscreen.asStateFlow()

    /**
     * 进入视频全屏（全屏唯一入口）。
     *
     * @param fromPortrait 竖屏播放页进入：方向切换与伪横屏由 Activity 负责，这里只置标记，
     *   让横屏落地时直接进全屏布局而不是分屏页；横屏分屏页进入：只把布局档位临时收到全屏。
     */
    fun enterFullscreen(fromPortrait: Boolean) {
        if (_fullscreenActive.value) return
        if (fromPortrait) {
            fullscreenOrigin = FullscreenOrigin.PORTRAIT
            _portraitFullscreen.value = true
            _fullscreenActive.value = true
            return
        }
        // 已经是全屏档（用户关掉了分屏偏好）时没有可退的下一层，保持原样
        if (!_landscapeSplitMode.value) return
        fullscreenOrigin = FullscreenOrigin.SPLIT
        applyLandscapeSplitLayout(false)
        _fullscreenActive.value = true
    }

    /**
     * 退出全屏：回到进入前的布局（竖屏入口转回竖屏播放页，分屏入口回分屏播放页）。
     * 已经不在全屏时是空操作，按钮连点不会多退一层。
     */
    fun exitFullscreen() {
        if (!_fullscreenActive.value) return
        // 竖屏进入的全屏连屏幕方向一起转回竖屏，复用既有解锁流程
        if (_portraitFullscreen.value) {
            exitPortraitFullscreen()
            return
        }
        val origin = fullscreenOrigin
        _fullscreenActive.value = false
        fullscreenOrigin = FullscreenOrigin.NONE
        if (origin == FullscreenOrigin.SPLIT) applyLandscapeSplitLayout(landscapeSplitPref)
    }

    /**
     * 退出竖屏进入的横屏全屏：转回竖屏。
     *
     * 这里先不清标记：横屏转竖屏有几百毫秒过渡，提前清掉会让界面先闪一下分屏页。
     * 等竖屏布局真正生效后由 [onPortraitLayoutVisible] 清除。
     */
    fun exitPortraitFullscreen() {
        if (!_portraitFullscreen.value) return
        _fullscreenActive.value = false
        fullscreenOrigin = FullscreenOrigin.NONE
        _forceLandscapeLayout.value = false
        onExitPortraitFullscreen?.invoke()
    }

    /** 竖屏布局已生效：移除竖屏全屏标记，恢复横屏分屏偏好 */
    fun onPortraitLayoutVisible() {
        if (_portraitFullscreen.value && !_forceLandscapeLayout.value) {
            _portraitFullscreen.value = false
            _fullscreenActive.value = false
            fullscreenOrigin = FullscreenOrigin.NONE
        }
    }

    /**
     * 全屏页的「退出全屏 / 返回分屏」按钮（底栏、播放工具、视频层退出按钮共用）：
     * 先退出全屏回进入前的布局；本来就不在全屏时才进分屏。
     */
    fun exitFullscreenOrSplit() {
        if (_fullscreenActive.value) {
            exitFullscreen()
            return
        }
        if (_portraitFullscreen.value) {
            exitPortraitFullscreen()
            return
        }
        setLandscapeSplitMode(true)
    }

    /**
     * 分屏播放页"焦点归零"重置信号：Compose 焦点系统无活跃焦点节点时（初焦被异步
     * 加载重组清掉、或电视端时序异常），方向键会一路落到 Activity.onKeyDown 兜底。
     * 此时递增此 tick，LandscapeSplitLayout 监听到后把焦点重新请求到视频区。
     */
    internal val _splitFocusResetTick = MutableStateFlow(0L)
    val splitFocusResetTick: StateFlow<Long> = _splitFocusResetTick.asStateFlow()

    /**
     * 分屏焦点树当前是否持有活跃焦点（TvSplitLayout 根 Row 的 onFocusChanged 同步维护，
     * 仅主线程读写）。Activity 的 DPAD 兜底用它区分两种情况：
     * - false：焦点树真无活跃焦点（初焦被重组清掉等），需要归零回视频区；
     * - true：焦点仍在树内、只是方向键几何搜索到边缘无候选——必须原地保持焦点，
     *   若也无差别归零，用户每次按到边缘焦点都会跳回视频区（"切着切着焦点消失"的根源）。
     */
    var splitTreeHasFocus: Boolean = false

    /**
     * 平板模式焦点归零兜底：DPAD 一路落到 Activity 的 super.dispatchKeyEvent 仍未被消费，
     * 说明当前焦点树没有活跃焦点节点（初焦被重组清掉、或从别的页面返回后焦点丢失）。
     * 页面监听到该 tick 后把焦点重新请求到自己的主入口，避免"整页按键无响应"。
     */
    internal val _tabletFocusResetTick = MutableStateFlow(0L)
    val tabletFocusResetTick: StateFlow<Long> = _tabletFocusResetTick.asStateFlow()

    fun requestTabletFocusReset() {
        _tabletFocusResetTick.value++
    }

    /**
     * 首页宫格焦点树当前是否持有活跃焦点（LandscapeHomeScreen 根 Row 的
     * onFocusChanged 同步维护，仅主线程读写）。判据与 [splitTreeHasFocus] 一致：
     * - false：焦点树真无活跃焦点 → 归零到宫格首卡；
     * - true：只是方向键几何搜索到边缘无候选 → 原地保持，不要拽回首卡。
     */
    var homeGridTreeHasFocus: Boolean = false

    /**
     * 首页宫格"焦点归零"重置信号：DPAD 未被任何节点消费、且焦点树确实为空时递增，
     * LandscapeHomeScreen 监听到后把焦点重新请求到宫格首卡。
     */
    internal val _homeFocusResetTick = MutableStateFlow(0L)
    val homeFocusResetTick: StateFlow<Long> = _homeFocusResetTick.asStateFlow()

    fun requestHomeFocusReset() {
        _homeFocusResetTick.value++
    }

    /** 设置横屏分屏模式（用户偏好，落盘；TV 端禁止进入分屏，直接保持全屏页面） */
    fun setLandscapeSplitMode(value: Boolean) {
        if (_uiMode.value == UiMode.TV && value) return
        landscapeSplitPref = value
        // 进入分屏即离开全屏态：全屏/分屏是同一组互斥档位，不能只切布局留下旧的全屏状态
        if (value) {
            _fullscreenActive.value = false
            fullscreenOrigin = FullscreenOrigin.NONE
        }
        userPrefs.setLandscapeSplitMode(value)
        applyLandscapeSplitLayout(value)
    }

    /**
     * 只切换横屏布局档位，不改写分屏偏好（全屏进出用）。
     * 进入分屏：全屏专属悬浮层（左右侧边栏/主菜单/全屏底栏/样式预览弹窗）全部收起。
     * 这些悬浮窗仅在全屏布局可呼出，若状态残留会导致分屏内 anyPanelOpen=true
     * 拦截 DPAD 切台/seek，表现为分屏页方向键失灵。
     */
    private fun applyLandscapeSplitLayout(value: Boolean) {
        if (_uiMode.value == UiMode.TV && value) return
        _landscapeSplitMode.value = value
        if (value) {
            _landscapeSidebarVisible.value = false
            _menuPanelOpen.value = false
            _stylePickerOpen.value = false
            _stylePreview.value = null
            _controlsVisible.value = false
            _controlsPinned.value = false
        }
    }

    // 全屏播放页 TV 底栏布局样式（0..11，名称与结构见 TvLayout.TV_BOTTOM_BAR_STYLES 单一数据源）
    internal val _bottomBarStyle = MutableStateFlow(userPrefs.getBottomBarStyle())
    val bottomBarStyle: StateFlow<Int> = _bottomBarStyle.asStateFlow()

    /** 设置底栏布局样式（设置页/样式弹窗切换，0..TV_BOTTOM_BAR_STYLES.size-1） */
    fun setBottomBarStyle(value: Int) {
        _bottomBarStyle.value = value.coerceIn(0, TV_BOTTOM_BAR_STYLES.size - 1)
        userPrefs.setBottomBarStyle(value)
    }

    // 二级分组模式（与侧边栏 GROUP_PARS_SET_SELECT 对齐）

    /** 分组模式（0-3） */
    internal val _groupMode = MutableStateFlow(userPrefs.getGroupMode())
    val groupMode: StateFlow<Int> = _groupMode.asStateFlow()

    /** 设置分组模式 */

    // 开机自启动（与侧边栏 BOOT_START 对齐）

    /** 开机自启动开关 */
    internal val _bootStart = MutableStateFlow(userPrefs.getBootStart())
    val bootStart: StateFlow<Boolean> = _bootStart.asStateFlow()

    /** 设置开机自启动 */

    /** 启动自动续播开关 */
    internal val _autoResume = MutableStateFlow(userPrefs.isAutoResumeOnStart())
    val autoResume: StateFlow<Boolean> = _autoResume.asStateFlow()

    /** 设置启动自动续播 */

    // 数字选台（与侧边栏 CHANNEL_NUMBER 对齐）

    /** 当前数字选台输入缓存 */
    internal val _channelNumberInput = MutableStateFlow("")
    val channelNumberInput: StateFlow<String> = _channelNumberInput.asStateFlow()

    /** 数字选台超时定时器 */
    internal var channelNumberJob: Job? = null

    /** 从 URL 中提取主机名（用于 DNS 预解析） */

    // 频道级播放器设置（per-channel override）
    //
    // 开启"频道记忆"后，每个频道可独立记忆播放器内核 / vo / hwdec / HDR 模式。
    // 切换频道时自动应用该频道的设置，实现不同频道用不同最佳配置。

    /** 自动保存当前播放器设置到指定频道（频道记忆开启时，切换频道前自动调用） */

    /** 清除指定频道的专属播放器设置 */

    /** 查询指定频道是否有专属设置 */

    // 多画面控制
    //
    // 主画面（index=0）用当前播放器（MPV）
    // 副画面（index=1+）用 ExoPlayer（SubPlayer），支持多实例同时播放

    /** 上一频道 */

    /** 停止播放 */

    // Catchup / Timeshift

    // EPG

    internal var thumbnailJob: Job? = null

    /**
     * 媒体信息（分辨率/帧率/编码/码率）探测任务。
     *
     * 与 [thumbnailJob] 分开：两者都从「进列表页」这条路径触发，共用一个 Job 引用时
     * 后触发的会 cancel 前一个，预览图永远跑不完（现场：每次切回频道页都会把正在
     * 补图的批次掐掉，重开一轮媒体信息探测）。
     */
    internal var mediaInfoJob: Job? = null

    /**
     * 媒体信息探测的失败退避：url -> 连续失败次数 / 下次可再探时刻。
     *
     * 探测失败的频道不会进 [_mediaInfoMap]，以前每进一次列表页就把这些频道全量重探
     * 一遍（497 条里实测 216 条超时，每条 12~18s、全局并发 4，一轮要十几分钟），
     * 进度条就在同一段数字上反复回退。
     */
    internal val mediaInfoBackoff = mutableMapOf<String, MediaInfoBackoff>()

    /** [loadThumbnailPaths] 上次加载对应的频道集合签名：同一份列表不重复走桥调用 */
    internal var thumbnailPathsLoadedSignature: String? = null

    /**
     * 当前频道的 mpv 抓帧任务（截图走已建立的播放连接，不新开 HTTP）。
     *
     * 与 [thumbnailJob]（后台 MMR 扫描）分开：播放中切换频道会抓帧，
     * 若共用同一个 Job 引用就会把正在「播放期间挂起」的扫描任务一起 cancel，
     * 退出播放后就没有可恢复的进度了。
     */
    internal var thumbCaptureJob: Job? = null

    /** 获取当前正在播放的 EPG 节目（用于控制面板第二行显示） */

    /** EPG 面板展开时获取完整（未裁剪）的 EPG 数据 */

    /** 计算当前进度条信息（用于 UI 进度条渲染） */

    // 收藏 / 历史 / 队列

    /** 切换当前频道收藏状态，返回是否已收藏 */

    /** 添加频道到队列 */

    /** 从队列移除 */

    /** 清空历史 */

    /** 清空队列 */

    // OSD

    /** 显示 OSD（5 秒后自动隐藏，持久模式下不自动隐藏） */

    /** 隐藏 OSD（同时清除持久模式） */

    // 面板控制

    /** TV 端统一面板切换（打开时关闭其他面板，关闭时恢复控制层） */

    val anyPanelOpen: Boolean
        get() = _playerToolsOpen.value || _landscapeSidebarVisible.value ||
                _channelsPanelOpen.value || _epgPanelOpen.value ||
                _menuPanelOpen.value || _tvUnifiedPanelOpen.value || _fileBrowserOpen.value ||
                _sourceManagerOpen.value ||
                _playerSettingsOpen.value ||
                _videoSettingsOpen.value || _audioSettingsOpen.value ||
                _subtitleSettingsOpen.value || _subtitleSearchOpen.value || _playbackPanelOpen.value ||
                _screenshotPanelOpen.value || _viewSettingsOpen.value ||
                _aboutPanelOpen.value || _updateDialogOpen.value || _exitConfirmOpen.value || _openUrlDialogOpen.value ||
                _mappingPanelOpen.value || _avSyncPanelOpen.value ||
                _networkPanelOpen.value || _lanSyncPanelOpen.value || _githubProxyPanelOpen.value || _toolsPanelOpen.value || _scanPanelOpen.value ||
                _reminderPanelOpen.value || _resumePanelOpen.value || _bookmarkPanelOpen.value ||
                _epgTimelineOpen.value || _searchPanelOpen.value ||
                _streamQualityPanelOpen.value ||
                _recentPanelOpen.value || _clipExportPanelOpen.value ||
                _audioVisualizerOpen.value || _lyricsOpen.value ||
                _bottomBarStylePickerOpen.value ||
                _stylePickerOpen.value

    /**
     * TV 覆盖层快照（只读派生，不新增状态源）。
     *
     * [TvOverlayState.otherPanelOpen] = anyPanelOpen 去掉被单独建模的那几类，
     * 保证"面板型覆盖层"与 anyPanelOpen 完全等价。
     */
    val tvOverlayState: TvOverlayState
        get() = TvOverlayState(
            exitConfirmOpen = _exitConfirmOpen.value,
            stylePickerOpen = _stylePickerOpen.value,
            menuPanelOpen = _menuPanelOpen.value,
            sidebarVisible = _landscapeSidebarVisible.value,
            unifiedPanelOpen = _tvUnifiedPanelOpen.value,
            otherPanelOpen = anyPanelOpen &&
                !_exitConfirmOpen.value && !_stylePickerOpen.value &&
                !_menuPanelOpen.value && !_landscapeSidebarVisible.value &&
                !_tvUnifiedPanelOpen.value,
            controlsVisible = _controlsVisible.value,
            multiViewActive = multiViewState.value.active,
            catchupOrTimeshift = playbackState.value.mode.isCatchupOrTimeshift,
            portraitFullscreen = _portraitFullscreen.value,
            showHome = showHome.value,
            splitMode = landscapeSplitMode.value
        )

    /** 当前最上层覆盖层。TV 分支改读它；手机/平板路径继续用原来的布尔。 */
    val tvOverlay: TvOverlay
        get() = TvOverlays.map(tvOverlayState)

    /** 面板型覆盖层是否打开：与 anyPanelOpen 等价，供 TV 分支使用。 */
    val tvPanelOpen: Boolean
        get() = tvOverlay.blocksPanelKeys()

    /** 打开文件浏览器面板（SAF 不可用时的替代方案） */
    /** 打开应用内文件浏览器选择音视频文件播放（SAF 不可用时的兜底） */

    // 更多功能面板切换（主菜单 → 播放 → 各子面板）

    /** 打开/关闭字幕在线搜索面板 */

    // 版本检查（与 PC 端 UpdateController 对齐）

    /** 获取当前应用版本号（从 PackageManager 读取，与 build.gradle versionName 一致） */

    /** 获取编译日期（从 APK 的 lastUpdateTime 提取） */

    /** 关闭更新提示对话框 */

    /** 注销 APK 下载 BroadcastReceiver（如已注册） */

    /** 显示退出确认对话框 */

    /** 关闭退出确认对话框 */

    /** 比较版本号（与 PC 端 _is_newer_version 对齐），判断 latest 是否比 current 新 */

    // URL 范围扫描（与 PC 端扫描功能对齐，后端 StandaloneScanner）

    /** 打开/关闭 URL 范围扫描面板 */

    /** 停止扫描 */

    /** 单次刷新状态（打开面板时用，若仍在运行则启动轮询） */

    /** 加载扫描结果缓存（用于频道列表显示延迟标识） */

    /** 测量单个频道的 HTTP 延迟(ms)，超时3秒 */

    /** 批量获取频道媒体信息 */

    /** 启动扫描状态轮询（800ms 间隔，扫描中实时加载结果，扫描结束后自动停止轮询） */

    /** 停止扫描状态轮询（不停止扫描本身） */

    /** 清空所有扫描结果（仅前端列表） */

    // 频道网络验证（#5）

    /** 启动频道网络验证 */

    // 批量编辑（#4）

    /** 批量编辑频道，成功后刷新频道列表 */

    // 单条频道编辑（#6）

    /** 更新单条频道字段，成功后刷新频道列表 */

    // 节目提醒管理（与 PC 端 controllers/epg_reminder_controller.py 对齐）
    //
    // 入口：
    // - toggleReminder(program, channel)：EPG 点击当前/未来节目时调用
    // - toggleReminderPanel()：工具菜单 → 提醒管理
    // - acceptTriggeredReminder() / dismissTriggeredReminder()：弹窗按钮
    //
    // 定时检查：
    // - startReminderCheck()：启动后每 10 秒检查一次
    // - checkReminders()：60 秒提前触发；节目结束超 1 小时清理

    /** 检查某节目提醒是否已存在（UI 显示状态用） */

    /** 打开/关闭提醒管理面板 */

    /** 删除指定提醒 */

    /** 清空全部提醒 */

    /** 用户点击"切换频道"：切到提醒对应频道并关闭弹窗 */

    /** 用户点击"稍后"：仅关闭弹窗，不切台 */

    /** 启动定时检查（10 秒间隔，对齐 PC 端 QTimer） */

    /** 停止定时检查 */

    // 续播位置管理（与 PC 端 controllers/resume_playback_controller.py 对齐）
    //
    // 入口：
    // - toggleResumePanel()：工具菜单 → 续播位置
    // - playResume(item)：从断点列表恢复指定项
    // - removeResume(url) / clearResumeList()：列表管理
    //
    // 自动保存：startResumeAutoSave() 每 10 秒检查
    // 自动恢复：onFileLoaded 时调用 tryRestoreResume
    // 跳过下次恢复：skipNextResume()（队列/书签切换时设置）

    /** 打开/关闭续播位置面板 */

    /** 删除指定 URL 的断点 */

    /** 清空全部断点 */

    /** 获取当前播放 URL（供 UI 层 LaunchedEffect 触发恢复用） */

    /** 格式化秒为 mm:ss 或 hh:mm:ss */

    // 书签管理（与 PC 端 controllers/bookmark_controller.py 对齐）
    //
    // 入口：
    // - toggleBookmarkPanel()：工具菜单 → 书签
    // - addBookmark(name)：在当前位置添加书签
    // - gotoBookmark(item)：跳转到书签位置（跨 URL 时切台 + skipNextResume）
    // - deleteBookmark(item) / clearCurrentBookmarks() / clearAllBookmarks()
    // - setBookmarkShowCurrent(show)：切换"当前文件/所有文件"视图

    /** 打开/关闭书签面板 */

    /** 切换视图：true=当前文件，false=所有文件 */

    /** 删除指定书签 */

    /** 清除当前 URL 的所有书签 */

    /** 清除所有书签 */

    /** 刷新当前 URL 的书签（playChannel/playLocalVideo 后调用） */

    // EPG 时间线视图（与 PC 端 EpgTimelineDialog + Web 端 renderEpgTimeline 对齐）
    //
    // 多频道 × 24h 横向网格，复用 epgCache 避免重复加载，最多 30 频道。

    /** 打开/关闭 EPG 时间线视图 */

    /** 切换频道范围并重新加载 */

    /** 切换日期（offset 范围 ±7 天） */

    /** 时间解析辅助（与 EpgPanel.kt parseTimeToMs 对齐，避免私有函数跨文件可见性问题） */

    // 全局搜索（与 PC 端 UnifiedSearchDialog + Web 端 search 面板对齐）
    //
    // 频道搜索本地过滤，节目搜索异步遍历 epgCache，上限 200 条。

    /** 打开/关闭全局搜索面板 */

    /** 切换搜索范围 */

    // 流质量检测（与 PC 端 get_live_media_info + Web 端 stream_quality 面板对齐）
    //
    // 详细展示 mpv 实时流信息，数据只读无需持久化。

    /** 打开/关闭流质量检测面板 */

    // 画中画 (PiP) — 与 PC 端 PipController 对齐

    /**
     * PiP 小窗是否激活。
     *
     * 激活期间播放页只组合视频层：界面骨架、控制层、底栏、侧栏、弹层、加载浮层全部不渲染，
     * 否则小窗里会显示整个应用界面（系统只按小窗尺寸缩放整个任务窗口）。
     */
    internal val _inPip = MutableStateFlow(false)
    val inPip: StateFlow<Boolean> = _inPip.asStateFlow()

    /** 进入 PiP 前的控制层可见性，退出时按进入前的状态恢复，不无条件拉起 */
    private var controlsVisibleBeforePip = false

    /**
     * 切换 PiP 状态：所有进入入口（控制层按钮 / 主菜单 / 退出确认弹窗 / Home 自动进入）
     * 都经这里收口，保证小窗里只剩下视频、退出后界面按进入前恢复。
     */
    fun setPipMode(active: Boolean) {
        if (_inPip.value == active) return
        if (active) {
            controlsVisibleBeforePip = _controlsVisible.value
            // closeAllPanels 内部会顺手拉起控制条，紧接着收掉，避免退出后控制层状态错位
            closeAllPanels()
            hideControls()
        } else if (controlsVisibleBeforePip) {
            showControls()
        } else {
            hideControls()
        }
        _inPip.value = active
        Log.i(TAG, "PiP mode=$active restoreControls=$controlsVisibleBeforePip")
    }

    /** 手动进入 PiP 模式（由 Activity 的 enterPipManual() 实现） */

    // 主题模式切换 — 与 PC 端 ThemeManager color_mode 对齐

    /** 设置主题模式：dark / light / system */

    // 最近打开 — 与 PC 端 recent_menu 对齐

    /** 从最近打开列表中恢复播放 */

    // 另存为 — 导出频道列表为 M3U（与 PC 端 save_as 对齐）

    /** 导出当前频道列表为 M3U 文件，写入下载目录 */

    // 刷新 UI — 重新加载频道/EPG（与 PC 端 F5 refresh 对齐）

    // 画面比例切换 — 循环：默认 → 16:9 → 4:3 → 拉伸 → 默认

    internal val aspectRatioModes = listOf("默认" to null, "16:9" to "16:9", "4:3" to "4:3", "拉伸" to "stretch")
    internal val _aspectRatioIdx = MutableStateFlow(0)
    val aspectRatioIdx: StateFlow<Int> = _aspectRatioIdx.asStateFlow()

    /** 循环切换画面比例 */

    // 切片导出 — 利用 ffmpeg（与 PC 端 ClipExportDialog 对齐）

    // 音频可视化 — 频谱波形（与 PC 端 audio_visual 对齐）

    internal var spectrumJob: kotlinx.coroutines.Job? = null
    internal var visualizer: android.media.audiofx.Visualizer? = null
    // 频谱采样引用计数：分屏左列常驻频谱与右侧信息 Tab/音频可视化面板可同时存活，
    // 只有最后一个使用方退出时才真正停掉 Visualizer
    internal var spectrumRefs = 0

    // 歌词 — 加载/显示/同步（与 PC 端 LyricsWidget 对齐）

    internal var lyricsSyncJob: kotlinx.coroutines.Job? = null
    // 同步引用计数：音乐页常驻歌词与歌词面板可同时存活，最后一个使用方退出才停止
    internal var lyricsSyncRefs = 0
    // 当前歌词所属的播放 URL：换曲时据此清空并重新加载，避免沿用上一首歌词
    internal var lyricsOwnerUrl: String = ""

    /** 从文件 URI 加载 LRC 歌词 */

    /** 解析 LRC 格式歌词 [mm:ss.xx]文本 */

    /** 清除当前歌词 */

    // 从 URI 打开播放列表（文件关联入口）

    /** 从外部 URI 导入播放列表 */

    // HDR 模式切换（与 PC 端 _apply_hdr_on_file_loaded / _set_hdr_mode 对齐）
    //
    // Android 端 4 种模式：DISABLE / AUTO / TONEMAP / PASSTHROUGH
    // - 不改变 vo（保持用户持久化选择），只在文件加载时应用 HDR 配置
    // - PASSTHROUGH 使用 target-colorspace-hint 让 Android 系统自动切换 HDR 显示模式
    // - AUTO 模式：检测设备 HDR 能力，支持则直通，不支持则色调映射
    // - 支持 HDR10/HDR10+/HLG/杜比视界（8.1 版本兼容）

    // 文件操作（打开播放列表 / 打开网络流 / 打开本地视频）
    // 与 PC 端 文件 菜单组对齐

    // 连拍截图（与 PC 端 BurstScreenshotDialog 对齐）
    // 按可配置间隔定时截图，复用 takeScreenshot()

    internal val _burstActive = MutableStateFlow(false)
    val burstActive: StateFlow<Boolean> = _burstActive.asStateFlow()

    internal val _burstCount = MutableStateFlow(0)
    val burstCount: StateFlow<Int> = _burstCount.asStateFlow()

    internal val _burstTotal = MutableStateFlow(0)
    val burstTotal: StateFlow<Int> = _burstTotal.asStateFlow()

    internal var burstJob: kotlinx.coroutines.Job? = null

    /** 停止连拍截图 */

    // 订阅源管理（主菜单 → 文件 → 订阅源管理）

/** 设置当前选中的订阅源（空=全部） */

/** 加载频道缩略图路径 */

/** 播放时自动截取缩略图（延迟几秒让画面加载，切台时自动取消上一个截图任务） */

    // 播放器设置（vo / hwdec）
    //
    // 兜底方案：当黑屏检测不可靠时（如 estimated-vfps 仍有值但渲染黑屏），
    // 用户可手动切换 vo（gpu / mediacodec_embed），立即生效并持久化。

    /** 切换 VO（gpu/gpu-next/mediacodec_embed），切换后重新加载当前频道 */

    /** 查询当前播放器是否使用硬件解码 */

    // 备份与恢复（订阅源 + EPG 源 + 收藏/历史/队列 + 播放器设置）
    //
    // 解决卸载重装数据丢失问题：
    // - 导出：完整配置打包写入 Downloads/IPTV_backup_YYYYMMDD_HHmmss.json
    // - 导入：从备份文件恢复所有配置，触发 reload 加载频道

    /** 导出完整配置到下载目录 */

    /** 从指定 URI 恢复配置（由 SAF 文件选择器回调触发） */

    /** 构建完整备份 JSON：Python 配置 + UserPrefs */

    /** 恢复完整备份：Python 配置 + UserPrefs */

    /** 写入备份文件到下载目录（Android 10+ 用 MediaStore，旧版本用公共目录） */

    /** 从指定 URI 读取备份文件 */

    /** 轮询订阅源加载状态，完成后自动刷新频道列表 */

    // 局域网管理服务器（TV 端遥控器输入不便，手机浏览器扫码管理）

    /** 设置局域网管理是否自动关闭 */

    /** 获取局域网管理是否自动关闭 */

    /** 停止虚拟遥控器命令轮询 */

    /** 收集当前播放状态并上报到 Python 端 */

    /** 设置自定义访问令牌（仅在服务器未运行时生效） */

    // 频道映射 CRUD（通过 IptvRepository 调用 Python bridge）

    // A/V 同步监控（仅 MPV 播放器支持，其他播放器属性返回 null）

    internal var subSyncWindow = ArrayDeque<Float>()

    // 网络增强（HTTP Referer / Proxy / Headers，仅 MPV 播放器支持）

    /** 加载持久化的网络设置（面板打开时调用） */

    /** 保存网络设置到持久化存储 + 应用 */

    /** 清除所有网络设置 */

    // ViewModel 生命周期

    override fun onCleared() {
        super.onCleared()
        // 退出前保存最后一次播放位置。必须在 mpv stop/detach 之前读：
        // detach 会把 timePos/duration 清 0，放到后面等于这条保存永远不生效
        // （退出前最后 10 秒内的进度以及刚起播就退出的进度都会丢）。
        try { autoSaveResume() } catch (_: Exception) {}
        // 退出前把音乐队列的当前位置落盘，下次冷启动从这一首这一段继续
        try { saveMusicQueueState(force = true) } catch (_: Throwable) {}
        // 会话先解绑并撤掉通知：随后 mpv 会被 stop/detach，避免通知停在「播放中」
        try { stopMusicSessionBridge() } catch (_: Throwable) {}
        statusPollJob?.cancel()
        osdHideJob?.cancel()
        avSyncJob?.cancel()
        subSyncJob?.cancel()
        reminderCheckJob?.cancel()
        resumeSaveJob?.cancel()
        bufferWatchJob?.cancel()
        // 关闭 FCC：先同步向旧端点补发 LEAVE，再关闭持久化 UDP socket
        try { fccService.shutdown() } catch (_: Throwable) {}
        // 清理主播放器（MPV 需要 stop + detach，避免 native 资源泄漏）
        // Activity.onDestroy 已先调用一次，这里兜底确保释放
        try {
            val p = _player.value
            p.stop()
            p.detach()
        } catch (_: Throwable) {}
        // 清理副画面播放器（ExoPlayer 实例）
        try {
            releaseAllSubPlayers()
        } catch (_: Throwable) {}
        // 清理 APK 下载资源（避免 receiver 泄漏）
        try {
            apkProgressJob?.cancel()
            apkProgressJob = null
            if (apkDownloadId > 0) {
                val app = getApplication<Application>()
                val dm = app.getSystemService(Context.DOWNLOAD_SERVICE) as? DownloadManager
                dm?.remove(apkDownloadId)
                unregisterApkDownloadReceiver(app)
            }
        } catch (_: Throwable) {}
        // 停止局域网管理服务器（避免退出后端口/socket 残留）
        // viewModelScope 已取消，用后台线程同步调用 Python 端 stop_admin_server
        try {
            adminCountdownJob?.cancel()
            stopRemoteCommandPolling()
            // 使用 GlobalScope 非阻塞启动，避免 runBlocking 反模式
            GlobalScope.launch(Dispatchers.IO) {
                try {
                    withTimeoutOrNull(3000L) {
                        repository.stopAdminServer()
                    }
                } catch (_: Throwable) {}
            }
        } catch (_: Throwable) {}
    }

    // 工具函数

    /** 类似 Kotlin 的 takeIf 但用于 if-else 表达式 */
    internal fun <T> T.ifElse(other: T, predicate: () -> Boolean): T =
        if (predicate()) this else other

    companion object {
        internal const val TAG = "AppViewModel"
        internal const val GITHUB_LATEST_API = "https://api.github.com/repos/sumingyd/guangyu/releases/latest"
        /** 频谱频段数（可视化面板/信息 Tab 等所有界面共用） */
        internal const val AUDIO_SPECTRUM_BANDS = 64

        /** 空闲停绘：连续无操作多久进入空闲（60s） */
        internal const val IDLE_TIMEOUT_MS = 60_000L

        /** 最近多久没有音频能量即视为静音（2s） */
        internal const val AUDIO_SILENCE_MS = 2_000L

        /** 频谱能量阈值：超过即视为有声音（0-1 归一化） */
        internal const val AUDIO_ACTIVE_THRESHOLD = 0.02f

        // ---------------- 持续缓冲降级（第 5 条） ----------------
        /** 起播窗口：起播成功后先观察 6 秒再判定卡顿，避免把正常起播缓冲当成持续缓冲 */
        internal const val BUFFER_WATCH_STARTUP_GRACE_MS = 6_000L
        /** 缓冲事件统计窗口：22 秒 */
        internal const val BUFFER_EVENT_WINDOW_MS = 22_000L
        /** 两次缓冲事件的最小间隔：同一次缓冲不重复计数 */
        internal const val BUFFER_EVENT_MIN_GAP_MS = 700L
        /** 窗口内达到该次数才判定为「频繁缓冲」 */
        internal const val BUFFER_EVENT_COUNT = 3
        /** 单次连续缓冲达到该时长就降级 */
        internal const val BUFFER_CONTINUOUS_MS = 9_000L
        /** 缓冲状态轮询间隔 */
        internal const val BUFFER_POLL_MS = 500L

        /** Surface 重建后的观察窗口：这段时间内不因缓冲判定换线 */
        internal const val SURFACE_REBUILD_FAILOVER_GUARD_MS = 1_500L

        // ---------------- 同名备用线路（第 4 条） ----------------
        /** 同一次换台最多自动切换线路次数 */
        internal const val MAX_AUTO_FAILOVER_PER_SWITCH = 2
        /** 两次自动切换线路之间的最小间隔，避免线路之间来回跳 */
        internal const val FAILOVER_COOLDOWN_MS = 20_000L

        // ---------------- TV 方向键按住加速 seek（第 1 条） ----------------
        /** 单击步长：与桌面端一致 */
        internal const val TV_SEEK_STEP_SECONDS = 15.0
        /** 按住多久开始加速 */
        internal const val TV_SEEK_HOLD_DELAY_MS = 500L
        /** 加速计时 tick */
        internal const val TV_SEEK_HOLD_TICK_MS = 100L
        /** 加速起始速率（秒/秒） */
        internal const val TV_SEEK_HOLD_RATE_START = 30.0
        /** 每秒增加的速率（秒/秒²） */
        internal const val TV_SEEK_HOLD_RATE_ACCEL = 30.0
        /** 加速封顶速率（秒/秒） */
        internal const val TV_SEEK_HOLD_RATE_MAX = 240.0

        fun factory(app: Application): ViewModelProvider.AndroidViewModelFactory =
            object : ViewModelProvider.AndroidViewModelFactory(app) {}
    }
}
