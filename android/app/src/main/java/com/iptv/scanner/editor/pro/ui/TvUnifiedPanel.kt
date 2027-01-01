package com.iptv.scanner.editor.pro.ui

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ExitToApp
import androidx.compose.material.icons.automirrored.filled.ListAlt
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.ClosedCaption
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.RadioButtonUnchecked
import androidx.compose.material.icons.filled.Equalizer
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.FileOpen
import androidx.compose.material.icons.filled.GraphicEq
import androidx.compose.material.icons.filled.GridView
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Link
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.Movie
import androidx.compose.material.icons.filled.PlayCircle
import androidx.compose.material.icons.filled.Public
import androidx.compose.material.icons.filled.Save
import androidx.compose.material.icons.filled.ScreenshotMonitor
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.SyncAlt
import androidx.compose.material.icons.filled.Tune
import androidx.compose.material.icons.filled.VideoLibrary
import androidx.compose.material.icons.filled.VideoSettings
import androidx.compose.material.icons.filled.ViewInAr
import androidx.compose.material.icons.filled.ViewModule
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material.icons.filled.Web
import androidx.compose.material3.Divider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.blur
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.data.IptvChannel
import com.iptv.scanner.editor.pro.data.IptvEpgProgram
import com.iptv.scanner.editor.pro.player.ProgressHelper
import com.iptv.scanner.editor.pro.ui.ChannelTab
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import com.iptv.scanner.editor.pro.ui.theme.tvGlassSelected
import com.iptv.scanner.editor.pro.ui.theme.GlassPanel
import com.iptv.scanner.editor.pro.ui.theme.DarkOverlayTheme
import com.iptv.scanner.editor.pro.ui.theme.LiquidGlassSurface
import com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported
import com.iptv.scanner.editor.pro.ui.tv.buildEpgItemKeys
import com.iptv.scanner.editor.pro.ui.tv.epgHasProgramBeforeToday
import com.iptv.scanner.editor.pro.ui.tv.indexOfEpgProgram
import com.iptv.scanner.editor.pro.ui.tv.requestFocusWithRetry
import com.iptv.scanner.editor.pro.ui.tv.resolveChannelLandingIndex
import com.iptv.scanner.editor.pro.ui.tv.resolveEpgLandingIndex
import com.iptv.scanner.editor.pro.ui.tv.resolveGroupReturnIndex
import java.util.Locale

// 侧边栏风格配色（主色统一为竖屏 APTV 蓝 AptvAccent）
// 注意：顶层 val 会在类初始化时求值一次，若捕获 tvPalette 会永久停留在当时的主题配色，
// 导致浅色主题下仍是深色 token，因此改为随重组求值的 Composable getter。
private val ACCENT_CYAN: Color @Composable get() = tvPalette.info
private val ICON_BG: Color @Composable get() = tvPalette.borderSubtle

/** 面板可读性底色：玻璃霜层上垫深色底，避免亮色视频背景下文字看不清 */
// 玻璃面板不再叠加实底 scrim：深色可读性由玻璃材质 overlayDark 暗玻璃霜层提供
/** 栏间分隔条颜色 */
private val TV_DIVIDER: Color @Composable get() = tvPalette.borderSubtle

/**
 * TV 端统一面板：五列布局（控制层 + 分组 + 频道列表 + 节目单 + 节目描述）。
 *
 * 设计目的：
 * - 解决 TV 端遥控器上下键被切频道占用、无法快速打开列表的问题
 * - MENU 键打开统一面板，默认焦点在频道列表，快速切换频道
 *
 * 五列布局（频道列表模式）：
 * - 第一列（72dp）：控制层（订阅 / 本地 / 菜单 / OSD）
 * - 第二列（200dp）：分组列表（纵向）
 * - 第三列（300dp）：频道列表
 * - 第四列（weight 1f）：当前频道的节目单
 * - 第五列（300dp）：选中节目描述
 *
 * 菜单模式：
 * - 第一列（菜单高亮）+ 第二列（MenuColumn）+ 第三~五列占位
 *
 * 焦点导航：
 * - 默认焦点在第三列（频道列表）
 * - DPAD LEFT/RIGHT：在列之间切换焦点（Compose 焦点系统自动处理）
 * - DPAD UP/DOWN：在当前列内导航
 * - BACK：关闭面板
 * - CENTER/ENTER：确认（播放频道 / 打开菜单项 / 选择节目）
 *
 * 与内存规则对齐：
 * - TV remote DPAD navigation: when any panel is open, direction keys + CENTER/ENTER are handled by Compose focus system
 */
@Composable
fun TvUnifiedPanel(viewModel: AppViewModel) {
    val currentIdx by viewModel.currentIdx.collectAsState()
    val channels by viewModel.channels.collectAsState()
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    val favorites by viewModel.favorites.collectAsState()
    val isFavorite = currentIdx >= 0 && favorites.contains(currentIdx)

    // EPG 加载态（数据本身按频道从完整缓存里取，见下方 columnEpg）
    val focusedEpgLoading by viewModel.focusedEpgLoading.collectAsState()
    // EPG 整体是否仍在下载/解析：用来区分「加载中」与「本来就没有节目单」
    val epgDataLoading by viewModel.epgDataLoading.collectAsState()
    val controlsPinned by viewModel.controlsPinned.collectAsState()
    val epgCacheVersion by viewModel.epgCacheVersion.collectAsState()
    val osdHideChannelNum by viewModel.osdHideChannelNum.collectAsState()
    val osdDisableFavorite by viewModel.osdDisableFavorite.collectAsState()
    val osdDisableEpg by viewModel.osdDisableEpg.collectAsState()
    // 频道行的健康角标：直接消费探针结果
    val probeHealth by viewModel.probeHealth.collectAsState()

    // 主题 / 界面模式：侧边栏补齐这两个入口后需要在本层弹单选窗
    // （纯 UI 状态，不能放进 ViewModel）
    val themeMode by viewModel.themeMode.collectAsState()
    val uiModePref by viewModel.uiModePref.collectAsState()
    var showThemePicker by remember { mutableStateOf(false) }
    var showUiModePicker by remember { mutableStateOf(false) }

    // 订阅源加载态：服务端状态 + 本地重载标志，任一为真即视为加载中。
    // 频道列空态必须依赖真实加载状态，不能用「列表为空」反推。
    val iptvStatus by viewModel.iptvStatus.collectAsState()
    val localSourceLoading by viewModel.sourceLoading.collectAsState()

    // 多画面状态（多画面模式下点击频道添加到副画面，而非切换主画面）
    val multiViewState by viewModel.multiViewState.collectAsState()

    // 频道列表 tab 与分组（第一列控制层使用）
    val channelsTab by viewModel.channelsTab.collectAsState()
    val allGroups by viewModel.groups.collectAsState()
    // 根据 channelsTab 过滤分组：
    // - SUB tab：显示所有频道的分组（订阅频道 + 本地频道，但本地频道通常无分组或分组独立）
    // - LOCAL tab：只显示本地文件频道的分组，避免显示订阅分组误导用户
    // 根因：viewModel.groups 是从所有频道提取的，未根据 tab 过滤，
    // 导致 LOCAL tab 下仍显示订阅分组。
    val groups = remember(allGroups, channels, channelsTab) {
        if (channelsTab == ChannelTab.LOCAL) {
            channels
                .filter { it.source.isEmpty() || ProgressHelper.isLocalFile(it.url) }
                .map { it.group }
                .filter { it.isNotEmpty() }
                .distinct()
        } else {
            allGroups
        }
    }
    val selectedGroup by viewModel.selectedGroup.collectAsState()

    // 频道批量选择：TV 侧边栏复用竖屏/平板同一套选择状态与确认弹窗（任意页签可用）
    val selectionMode by viewModel.selectionMode.collectAsState()
    val selectedChannelIndices by viewModel.selectedChannelIndices.collectAsState()
    var showClearLocalConfirm by remember { mutableStateOf(false) }
    var showBatchDeleteConfirm by remember { mutableStateOf(false) }
    var pendingDeleteIdx by remember { mutableStateOf<Int?>(null) }

    // 订阅源列表（多源时显示切换列）
    val sources by viewModel.sources.collectAsState()
    val selectedSource by viewModel.selectedSource.collectAsState()
    val enabledSources = remember(sources) { sources.filter { it.enabled } }

    // 统一面板状态
    var unifiedMode by remember { mutableStateOf(UnifiedMode.CHANNELS) }
    var selectedProgram by remember { mutableStateOf<IptvEpgProgram?>(null) }


    // 焦点频道索引（频道列表中当前聚焦的频道，用于 EPG 跟随显示）
    var focusedChannelIdx by remember { mutableStateOf(currentIdx) }
    // EPG 跟随的频道索引：未聚焦/停止播放后（currentIdx=-1）回退到第一个频道，
    // 保证 EPG 列始终显示节目单（否则显示"请选择频道"占位，无法点节目进入回看）
    val epgChannelIdx = if (focusedChannelIdx >= 0) focusedChannelIdx else 0
    val focusedChannel = remember(epgChannelIdx, channels) {
        channels.getOrNull(epgChannelIdx)
    }

    // 节目单列的节目数据：读**未裁剪**的完整节目单，而且只读本列正在显示的那个频道自己的。
    // 以前缓存未命中时回退到 focusedEpg（播放区那份裁剪投影），而那份投影在切频道后
    // 要等防抖 + 请求落地才换过来，于是同一个频道有时显示自己的节目、有时显示上一个
    // 聚焦频道的节目——这正是「节目单偶尔错乱」的来源。投影本身也裁掉了要回看的更早
    // 节目，对回看毫无帮助，所以这里只认完整缓存，没命中就按「还在加载」处理。
    val columnEpg = remember(epgChannelIdx, epgCacheVersion) {
        viewModel.getFullEpgForChannel(epgChannelIdx)
    }

    // 回看/时移态：只有"节目单列正在看的频道"就是"正在回看的频道"时才算，
    // 浏览别的频道节目单时不能把回看节目当成本列的高亮项
    val playbackState by viewModel.playbackState.collectAsState()
    val replayProgram = remember(playbackState, epgChannelIdx, currentIdx) {
        if (playbackState.mode.isCatchupOrTimeshift && epgChannelIdx == currentIdx) {
            playbackState.catchupProgram?.program
        } else {
            null
        }
    }
    val replayLabel = if (playbackState.mode.isTimeshift) "时移中" else "回看中"

    // 焦点管理：初始焦点在第三列（频道列表）
    val sidebarVisible by viewModel.landscapeSidebarVisible.collectAsState()

    // 面板关闭时退出多选，避免选择状态残留到下一次打开。
    // 批量选择现在任意页签可用，切页签不再强制退出（顶栏有「退出」按钮，返回键也先退批量）。
    LaunchedEffect(sidebarVisible) {
        if (!sidebarVisible) viewModel.exitSelection()
    }

    // EPG 列延迟加载：侧边栏打开 300ms 后才显示 EPG 列和描述列，减少首次渲染开销
    var epgColumnsReady by remember { mutableStateOf(false) }
    LaunchedEffect(sidebarVisible) {
        if (sidebarVisible) {
            epgColumnsReady = false
            kotlinx.coroutines.delay(300)
            epgColumnsReady = true
        } else {
            epgColumnsReady = false
        }
    }

    // 分组列落点请求：从频道列按左返回、或面板呼出时未选频道，由 GroupColumn 自己算
    // 「来源分组」并请求焦点（0 表示不请求）
    var groupFocusRequest by remember { mutableIntStateOf(0) }
    // 节目单列落点请求：从频道列按右进入时，由 EpgListColumn 落到当前直播/正在回看的节目上
    var epgFocusRequest by remember { mutableIntStateOf(0) }
    // 频道列落点请求：从分组列按右、或从节目单列按左回来时，由 ChannelsColumn 落回当前聚焦的频道
    var channelFocusRequest by remember { mutableIntStateOf(0) }
    LaunchedEffect(sidebarVisible) {
        if (sidebarVisible) {
            kotlinx.coroutines.delay(300)
            // 自动聚焦当前播放频道，使EPG列显示
            if (focusedChannelIdx < 0 && currentIdx >= 0) {
                focusedChannelIdx = currentIdx
            }
            // 有正在播放的频道时不在这里对整列请求焦点：整列请求会落到视口第一条，
            // 把 ChannelsColumn 已经放到播放频道上的焦点又拽回列表顶部。
            // 落点由 ChannelsColumn 自己算（含"播放频道不在当前列表里"的回退）。
            if (currentIdx < 0) {
                // 未选择频道：默认聚焦「全部」分组（分组筛选保持默认全部）
                if (selectedGroup.isNotEmpty()) viewModel.setSelectedGroup("")
                groupFocusRequest++
            }
        }
    }

    // 焦点频道变化时刷新 EPG（防抖 300ms，避免快速滚动时大量 EPG 请求堆积导致卡死）
    // 节目单列只认本频道的完整缓存，所以这段防抖窗口里数据确实"还没到"：
    // 标成加载中，避免切到未缓存的频道时先闪一下「还没有节目单数据」。
    var epgPending by remember { mutableStateOf(false) }
    LaunchedEffect(epgChannelIdx, channels) {
        selectedProgram = null
        if (epgChannelIdx >= 0 && channels.getOrNull(epgChannelIdx) != null) {
            // 防抖：快速滚动时 LaunchedEffect 会被下次焦点变化取消，
            // 只有停留超过 300ms 的频道才会真正触发 EPG 请求
            epgPending = true
            kotlinx.coroutines.delay(300)
            viewModel.fetchEpgForChannel(epgChannelIdx)
            epgPending = false
        }
    }

    // 文件选择器（主菜单模式使用）
    val playlistLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri: Uri? ->
        if (uri != null) viewModel.importPlaylist(uri)
    }
    // 本地音视频：持久化授权，避免重启后 content:// 条目失效
    val videoLauncher = rememberLauncherForActivityResult(
        OpenDocumentPersistable()
    ) { uri: Uri? ->
        if (uri != null) viewModel.playLocalVideo(uri.toString())
    }

    /**
     * 打开全屏覆盖子面板，同时关闭统一面板。
     *
     * 关键：必须关闭统一面板（_landscapeSidebarVisible 和 _tvUnifiedPanelOpen），
     * 让 TvUnifiedPanel 从 Compose 树中移除。
     * - 正常 TV 模式：TvUnifiedPanel 由 _landscapeSidebarVisible 控制渲染（在 TvPlayerLayout 的 AnimatedVisibility 内）
     * - 多画面模式：TvUnifiedPanel 由 _tvUnifiedPanelOpen 控制渲染（在 MainPlayerScreen 顶层）
     * 两种模式都要关闭，确保子面板的 focusGroup() 不被下层 TvUnifiedPanel 的菜单项干扰
     * （底部功能图标在分组列底部，按OK键触发模式切换）。
     *
     * 子面板关闭后回到播放界面，用户按 MENU 键可重新打开主菜单。
     */
    fun openOverlay(action: () -> Unit) {
        viewModel.setLandscapeSidebarVisible(false)
        action()
        viewModel.closeTvUnifiedPanel()
    }


    Surface(
        color = Color.Transparent,
        modifier = Modifier.fillMaxSize()
    ) {
        Row(modifier = Modifier.fillMaxSize().systemBarsPadding()) {
            when (unifiedMode) {
                UnifiedMode.CHANNELS -> {
                    // 是否显示分组列和节目单/描述列
                    val showGroups = groups.isNotEmpty()
                    val showEpg = !osdDisableEpg

                    // -----------------------------------------------------------------
                    // 第0列：快捷菜单列（侧边栏风格竖向图标列）
                    // -----------------------------------------------------------------
                    QuickMenuColumn(
                        channelsTab = channelsTab,
                        controlsPinned = controlsPinned,
                        liquidGlass = liquidGlass,
                        onTabChange = { tab ->
                            viewModel.setChannelsTab(tab)
                            unifiedMode = UnifiedMode.CHANNELS
                            selectedProgram = null
                            focusedChannelIdx = -1
                        },
                        onModeChange = { newMode ->
                            unifiedMode = newMode
                            selectedProgram = null
                        },
                        onOsd = { viewModel.toggleControlsPinned() },
                        modifier = Modifier.width(48.dp)
                    )

                    // -----------------------------------------------------------------
                    // 订阅源切换列（多源时显示，侧边栏风格）
                    // -----------------------------------------------------------------
                    if (enabledSources.size > 1) {
                        SourceSwitchColumn(
                            sources = enabledSources,
                            selectedSource = selectedSource,
                            liquidGlass = liquidGlass,
                            onSourceSelected = { url ->
                                viewModel.setSelectedSource(url)
                                viewModel.refreshUi()
                            },
                            modifier = Modifier.width(72.dp)
                        )
                    }

                    // -----------------------------------------------------------------
                    // 分组+频道+EPG 合并为一个圆角矩形
                    // -----------------------------------------------------------------
                    GlassPanel(
                        liquidGlass = liquidGlass,
                        cornerRadius = 10.dp,
                        overlayDark = true,
                        modifier = Modifier.fillMaxHeight()
                    ) {
                        // 玻璃材质自带暗色霜层（overlayDark），不再叠加实底 scrim ——
                        // 叠加深色底衬会盖住磨砂/光斑/噪点，让玻璃退化成"只有透明度"的观感
                        Row(
                            modifier = Modifier.fillMaxHeight()
                        ) {
                            // 第一列：分组列表
                            if (showGroups) {
                                GroupColumn(
                                    groups = groups,
                                    selectedGroup = selectedGroup,
                                    onGroupSelected = { viewModel.setSelectedGroup(it) },
                                    onEnterChannels = if (channels.isNotEmpty()) {
                                        { channelFocusRequest++ }
                                    } else {
                                        null
                                    },
                                    modifier = Modifier.width(180.dp),
                                    focusRequest = groupFocusRequest
                                )
                            }

                            // 栏间分隔条
                            if (showGroups) {
                                Box(modifier = Modifier.width(1.dp).fillMaxHeight().background(TV_DIVIDER))
                            }

                            // 第二列：频道列表
                            ChannelsColumn(
                                channels = channels,
                                currentIdx = currentIdx,
                                favorites = favorites,
                                channelsTab = channelsTab,
                                selectedGroup = selectedGroup,
                                getCachedCurrentProgram = { idx ->
                                    viewModel.getCachedCurrentProgram(idx)
                                },
                                epgCacheVersion = epgCacheVersion,
                                hideChannelNum = osdHideChannelNum,
                                disableFavorite = osdDisableFavorite,
                                disableEpg = osdDisableEpg,
                                probeHealth = probeHealth,
                                onChannelClick = { idx ->
                                    // 触屏点击不走焦点系统（clickable 不触发焦点回调），
                                    // 必须手动同步 EPG 跟随频道，否则 EPG 列停留在旧频道节目单
                                    focusedChannelIdx = idx
                                    if (multiViewState.active) {
                                        viewModel.addChannelToMultiView(idx)
                                    } else {
                                        viewModel.playChannel(idx)
                                    }
                                },
                                onFocusedChannelChange = { idx -> focusedChannelIdx = idx },
                                sourceLoading = iptvStatus?.sourceLoading == true || localSourceLoading,
                                sourceWarning = iptvStatus?.sourceWarning.orEmpty(),
                                onAddSource = { viewModel.toggleSourceManager() },
                                onRefresh = { viewModel.reloadSources() },
                                focusedChannelIdx = focusedChannelIdx,
                                selectionMode = selectionMode,
                                selectedIndices = selectedChannelIndices,
                                onToggleSelect = { viewModel.toggleSelection(it) },
                                onEnterSelection = { viewModel.enterSelection() },
                                onExitSelection = { viewModel.exitSelection() },
                                onSelectAll = { indices -> viewModel.selectAllChannels(indices) },
                                onDeleteSelected = { showBatchDeleteConfirm = true },
                                onClearAll = { showClearLocalConfirm = true },
                                onDeleteChannel = { pendingDeleteIdx = it },
                                onFavoriteSelected = { viewModel.setFavoriteBulk(selectedChannelIndices, true) },
                                onUnfavoriteSelected = { viewModel.setFavoriteBulk(selectedChannelIndices, false) },
                                onRefreshSelectedThumbnails = {
                                    viewModel.refreshChannelThumbnails(
                                        selectedChannelIndices.mapNotNull { channels.getOrNull(it) }
                                    )
                                },
                                onLongPressChannel = { viewModel.openChannelMenu(it) },
                                onExitToGroups = if (showGroups) { { groupFocusRequest++ } } else null,
                                onEnterEpg = if (showEpg) { { epgFocusRequest++ } } else null,
                                focusRequest = channelFocusRequest,
                                modifier = Modifier.width(260.dp)
                            )

                            // 栏间分隔条
                            Box(modifier = Modifier.width(1.dp).fillMaxHeight().background(TV_DIVIDER))

                            // 第三列：节目单
                            if (showEpg) {
                                if (focusedChannel != null) {
                                    EpgListColumn(
                                        channel = focusedChannel,
                                        epg = columnEpg,
                                        loading = focusedEpgLoading || epgPending,
                                        epgDataLoading = epgDataLoading,
                                        selectedProgram = selectedProgram,
                                        onProgramSelect = { program -> selectedProgram = program },
                                        onProgramClick = { program ->
                                            val nowSec = System.currentTimeMillis() / 1000L
                                            val isLive = program.startTs <= nowSec && program.stopTs >= nowSec
                                            val isPast = program.stopTs < nowSec
                                            // 用 epgChannelIdx 而非 focusedChannelIdx：
                                            // 未聚焦/停止后 EPG 列回退显示第一个频道，
                                            // 此时 focusedChannelIdx=-1，直接用它会导致播放失败
                                            when {
                                                isLive -> viewModel.playChannel(epgChannelIdx)
                                                isPast -> {
                                                    // 直接以 epgChannelIdx 进入回看。不能先 playChannel：
                                                    // 它会加载直播流，与 startCatchup 的回看流形成
                                                    // 双 loadfile 竞态，回看可能被 superseded 跳过播成直播
                                                    openOverlay { viewModel.startCatchup(program, epgChannelIdx) }
                                                }
                                                else -> viewModel.toggleReminder(
                                                    program, focusedChannel, epgChannelIdx
                                                )
                                            }
                                        },
                                        isReminderSet = { program ->
                                            viewModel.isReminderSet(program, epgChannelIdx)
                                        },
                                        replayProgram = replayProgram,
                                        replayLabel = replayLabel,
                                        focusRequest = epgFocusRequest,
                                        onExitToChannels = { channelFocusRequest++ },
                                        modifier = Modifier.width(260.dp)
                                    )
                                } else {
                                    Box(
                                        modifier = Modifier.width(260.dp).fillMaxHeight(),
                                        contentAlignment = Alignment.Center
                                    ) {
                                        Text(
                                            "请选择频道",
                                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            fontSize = 14.sp
                                        )
                                    }
                                }
                            }
                        }

                    }
                }
                UnifiedMode.MENU -> {
                    // -----------------------------------------------------------------
                    // 菜单模式：第二列显示 MenuColumn，第三~五列占位
                    // -----------------------------------------------------------------
                    MenuColumn(
                        viewModel = viewModel,
                        host = MenuHost(
                            kind = MenuHostKind.TV_SIDEBAR,
                            closeHost = {
                                viewModel.setLandscapeSidebarVisible(false)
                                viewModel.closeTvUnifiedPanel()
                            },
                            launchPlaylist = {
                                // SAF launcher 注册在 TvUnifiedPanel 内，必须在结果返回时保持面板存活。
                                // SAF 是系统级浮层会覆盖面板，保持面板打开让 launcher 存活；
                                // FileBrowser 路径才需要关闭统一面板（FileBrowser 在统一面板之后渲染会被遮挡）。
                                if (!viewModel.isSafAvailable()) {
                                    viewModel.setLandscapeSidebarVisible(false)
                                    viewModel.showFileBrowser()
                                } else {
                                    playlistLauncher.launch(arrayOf(
                                        "application/x-mpegurl", "application/vnd.apple.mpegurl",
                                        "audio/x-mpegurl", "video/x-mpegurl",
                                        "text/plain", "application/octet-stream"
                                    ))
                                }
                            },
                            launchVideo = {
                                // 同 launchPlaylist：SAF 路径保持面板打开，FileBrowser 路径关闭面板
                                if (!viewModel.isSafAvailable()) {
                                    viewModel.setLandscapeSidebarVisible(false)
                                    viewModel.showMediaFileBrowser()
                                } else {
                                    videoLauncher.launch(arrayOf("video/*", "audio/*", "application/x-matroska", "application/octet-stream"))
                                }
                            },
                            launchFolder = {
                                // 目录选择器由根界面统一持有，可安全关闭当前面板后再拉起
                                viewModel.setLandscapeSidebarVisible(false)
                                viewModel.closeTvUnifiedPanel()
                                viewModel.requestLocalFolderPicker()
                            },
                            openThemePicker = { showThemePicker = true },
                            openUiModePicker = { showUiModePicker = true }
                        ),
                        modifier = Modifier.width(360.dp)
                    )
                    // 第三~五列占位
                    Spacer(modifier = Modifier.width(300.dp))
                    Spacer(modifier = Modifier.weight(1f))
                    Spacer(modifier = Modifier.width(300.dp))
                }
            }
        }
    }

    // 侧边栏补齐主题 / 界面模式入口：与右侧菜单共用同一组单选弹窗
    if (showThemePicker) {
        ThemePickerDialog(
            current = themeMode,
            onPick = { mode ->
                showThemePicker = false
                viewModel.setThemeMode(mode)
            },
            onDismiss = { showThemePicker = false }
        )
    }
    if (showUiModePicker) {
        UiModePickerDialog(
            current = uiModePref,
            onPick = { pref ->
                showUiModePicker = false
                if (pref != uiModePref) {
                    viewModel.setUiModePreference(pref)
                    // 形态切换会重建布局，关闭侧边栏避免停在旧形态的树上
                    viewModel.setLandscapeSidebarVisible(false)
                }
            },
            onDismiss = { showUiModePicker = false }
        )
    }

    // 本地频道删除/清空确认：复用竖屏与平板的同一套弹窗
    if (showClearLocalConfirm) {
        val localCount = channels.count { it.source.isEmpty() }
        val fileCount = countLocalFiles(channels)
        DestructiveConfirmDialog(
            title = "清空本地频道",
            text = "将清空 $localCount 个列表条目并从本地列表移除，此操作不可恢复。" +
                "勾选「同时删除本地文件」会一并删除最多 $fileCount 个属于应用管理目录的文件。",
            confirmText = "清空",
            onDismiss = { showClearLocalConfirm = false },
            onConfirm = {},
            checkboxLabel = "同时删除本地文件",
            checkedHint = "仅删除应用管理目录内的文件；超出范围的文件会跳过。",
            onConfirmChecked = { checked ->
                showClearLocalConfirm = false
                viewModel.clearLocalChannels(checked)
            }
        )
    }
    if (showBatchDeleteConfirm) {
        val fileCount = countLocalFiles(channels, selectedChannelIndices)
        DestructiveConfirmDialog(
            title = "删除选中频道",
            text = "将删除 ${selectedChannelIndices.size} 个列表条目，此操作不可恢复。" +
                "勾选「同时删除本地文件」会一并删除最多 $fileCount 个属于应用管理目录的文件。",
            confirmText = "删除",
            onDismiss = { showBatchDeleteConfirm = false },
            onConfirm = {},
            checkboxLabel = "同时删除本地文件",
            checkedHint = "仅删除应用管理目录内的文件；超出范围的文件会跳过。",
            onConfirmChecked = { checked ->
                showBatchDeleteConfirm = false
                viewModel.deleteSelectedChannels(checked)
            }
        )
    }
    pendingDeleteIdx?.let { idx ->
        val name = channels.getOrNull(idx)?.name.orEmpty()
        val fileCount = countLocalFiles(channels, listOf(idx))
        DestructiveConfirmDialog(
            title = "删除频道",
            text = "将删除「$name」这个列表条目，此操作不可恢复。" +
                "勾选「同时删除本地文件」会一并删除该条目对应的 $fileCount 个本地文件。",
            confirmText = "删除",
            onDismiss = { pendingDeleteIdx = null },
            onConfirm = {},
            checkboxLabel = "同时删除本地文件",
            checkedHint = "仅删除应用管理目录内的文件；超出范围的文件会跳过。",
            onConfirmChecked = { checked ->
                pendingDeleteIdx = null
                viewModel.deleteChannel(idx, checked)
            }
        )
    }
}

// =====================================================================
// 模式枚举
// =====================================================================

enum class UnifiedMode { CHANNELS, MENU }

// =====================================================================
// 分组列表列
// =====================================================================

// =====================================================================
// 订阅源切换列（侧边栏风格，多源时显示）
// =====================================================================

@Composable
private fun SourceSwitchColumn(
    sources: List<com.iptv.scanner.editor.pro.data.IptvSource>,
    selectedSource: String,
    liquidGlass: Boolean,
    onSourceSelected: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    LiquidGlassSurface(
        enabled = liquidGlass && isLiquidGlassSupported(),
        cornerRadius = 10.dp,
        staticGlass = true,
        overlayDark = true,
        fallbackColor = tvPalette.panelBackground.copy(alpha = 0.90f),
        modifier = modifier.fillMaxHeight()
    ) {
        DarkOverlayTheme {
            // 轻量单层玻璃：不额外垫深色底衬，避免双层叠加观感
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = androidx.compose.foundation.layout.PaddingValues(vertical = 8.dp)
            ) {
            items(items = sources, key = { it.url }) { src ->
                val isSelected = src.url == selectedSource
                val sourceName = src.name.ifEmpty { src.url.substringAfterLast('/').take(6) }
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .then(if (isSelected) Modifier.tvGlassSelected(8) else Modifier)
                        .tvFocusBorder(8)
                        .clickable { onSourceSelected(src.url) }
                        .padding(horizontal = 6.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Box(
                        modifier = Modifier
                            .size(5.dp)
                            .clip(CircleShape)
                            .background(if (isSelected) AptvAccent else MaterialTheme.colorScheme.outline)
                    )
                    Spacer(modifier = Modifier.width(5.dp))
                    Text(
                        text = sourceName,
                        color = if (isSelected) MaterialTheme.colorScheme.onSurface
                        else MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 11.sp,
                        fontWeight = if (isSelected) FontWeight.Medium else FontWeight.Normal,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
            }
            }
        }
    }
}

// =====================================================================
// 分组列
// =====================================================================

@Composable
private fun GroupColumn(
    groups: List<String>,
    selectedGroup: String,
    onGroupSelected: (String) -> Unit,
    modifier: Modifier = Modifier,
    /** 按右进入频道列：由频道列落回当前聚焦的频道；为空表示没有频道列 */
    onEnterChannels: (() -> Unit)? = null,
    /** 落点请求次数（>0 时执行一次「滚到来源分组 + 请求焦点」），0 表示不请求 */
    focusRequest: Int = 0
) {
    Surface(
        color = Color.Transparent,
        modifier = modifier.fillMaxHeight()
    ) {
        Column(modifier = Modifier.fillMaxSize()) {
            if (groups.isEmpty()) {
                Box(
                    modifier = Modifier.fillMaxSize(),
                    contentAlignment = Alignment.Center
                ) {
                    Text(
                        text = "暂无分组",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 13.sp,
                        lineHeight = 20.sp,
                        textAlign = androidx.compose.ui.text.style.TextAlign.Center
                    )
                }
            } else {
                val listState = rememberLazyListState()
                // 来源分组：「全部」固定第 0 项，各分组从第 1 项开始。
                // 频道列表就是按 selectedGroup 过滤出来的，所以它就是"从哪个分组进去的"。
                val returnIndex = remember(groups, selectedGroup) {
                    resolveGroupReturnIndex(groups, selectedGroup)
                }
                val returnFocus = remember { FocusRequester() }
                LaunchedEffect(focusRequest) {
                    if (focusRequest <= 0) return@LaunchedEffect
                    if (returnIndex !in 0..groups.size) return@LaunchedEffect
                    listState.scrollToItem(returnIndex)
                    requestFocusWithRetry(returnFocus)
                }
                LazyColumn(
                    state = listState,
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = androidx.compose.foundation.layout.PaddingValues(vertical = 8.dp)
                ) {
                    // "全部" 项
                    item(key = "__all__") {
                        GroupItemRow(
                            label = "全部",
                            selected = selectedGroup.isEmpty(),
                            onClick = { onGroupSelected("") },
                            onEnterChannels = onEnterChannels,
                            focusRequester = if (returnIndex == 0) returnFocus else null
                        )
                    }
                    // 各分组
                    itemsIndexed(items = groups, key = { _, group -> group }) { index, group ->
                        GroupItemRow(
                            label = group,
                            selected = selectedGroup == group,
                            onClick = { onGroupSelected(group) },
                            onEnterChannels = onEnterChannels,
                            focusRequester = if (returnIndex == index + 1) returnFocus else null
                        )
                    }
                }
            }
        }
    }
}

// =====================================================================
// 快捷菜单列（侧边栏风格竖向图标列）
// =====================================================================

@Composable
private fun QuickMenuColumn(
    channelsTab: ChannelTab,
    controlsPinned: Boolean,
    liquidGlass: Boolean,
    onTabChange: (ChannelTab) -> Unit,
    onModeChange: (UnifiedMode) -> Unit,
    onOsd: () -> Unit,
    modifier: Modifier = Modifier
) {
    // 玻璃化：替换原 0x80222222 实底（与统一面板玻璃卡片同材质）
    LiquidGlassSurface(
        enabled = liquidGlass && isLiquidGlassSupported(),
        cornerRadius = 10.dp,
        staticGlass = true,
        overlayDark = true,
        fallbackColor = tvPalette.panelBackground.copy(alpha = 0.90f),
        modifier = modifier.fillMaxHeight()
    ) {
        DarkOverlayTheme {
            // 轻量单层玻璃：不额外垫深色底衬，避免双层叠加观感
            // （fallbackColor 已提供底色，图标为白色高对比，可读性足够）
            // fillMaxWidth：占满玻璃条宽度，否则 Box 内内容默认靠左上，图标列整体偏左不居中
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .fillMaxHeight()
                    .padding(vertical = 16.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(16.dp, Alignment.CenterVertically)
            ) {
                QuickMenuIcon(Icons.Default.Web, "订阅", channelsTab == ChannelTab.SUB) { onTabChange(ChannelTab.SUB) }
                QuickMenuIcon(Icons.Default.VideoLibrary, "本地", channelsTab == ChannelTab.LOCAL) { onTabChange(ChannelTab.LOCAL) }

                QuickMenuIcon(
                    if (controlsPinned) Icons.Default.Visibility else Icons.Default.VisibilityOff,
                    "OSD", controlsPinned, onOsd
                )
            }
        }
    }
}

@Composable
private fun QuickMenuIcon(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    label: String,
    isSelected: Boolean,
    onClick: () -> Unit
) {
    // 固定宽度 + 内容居中排列：玻璃选中块尺寸稳定，图标/文字严格居中不偏移
    // （旧写法 wrap 内容 + Text 行高 descent，导致玻璃块内视觉偏移）
    Column(
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
        modifier = Modifier
            .width(40.dp)
            .clip(RoundedCornerShape(8.dp))
            .then(if (isSelected) Modifier.tvGlassSelected(8) else Modifier)
            .tvFocusBorder(8)
            .clickable { onClick() }
            .padding(vertical = 8.dp)
    ) {
        Icon(
            imageVector = icon,
            contentDescription = label,
            tint = if (isSelected) MaterialTheme.colorScheme.onSurface
            else MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.size(24.dp)
        )
        Spacer(modifier = Modifier.height(3.dp))
        Text(
            text = label,
            color = if (isSelected) MaterialTheme.colorScheme.onSurface
            else MaterialTheme.colorScheme.onSurfaceVariant,
            fontSize = 9.sp,
            lineHeight = 10.sp
        )
    }
}

@Composable
private fun GroupItemRow(
    label: String,
    selected: Boolean,
    onClick: () -> Unit,
    /** 按右：进入频道列（由频道列落回当前聚焦的频道） */
    onEnterChannels: (() -> Unit)? = null,
    focusRequester: FocusRequester? = null
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .then(if (focusRequester != null) Modifier.focusRequester(focusRequester) else Modifier)
            .onPreviewKeyEvent { event ->
                // 按右进频道列：几何焦点搜索会落到"最近的一格"甚至没有候选（事件不消费），
                // 电视上表现为「在分组列按右毫无反应」，所以改成由频道列按来源落点。
                if (event.type == KeyEventType.KeyDown && event.key == Key.DirectionRight &&
                    onEnterChannels != null
                ) {
                    onEnterChannels.invoke()
                    true
                } else {
                    false
                }
            }
            .then(if (selected) Modifier.tvGlassSelected(8) else Modifier)
            .tvFocusBorder(8)
            .clickable { onClick() }
            .padding(horizontal = 12.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        // 选中指示点（主色蓝）
        Box(
            modifier = Modifier
                .size(6.dp)
                .clip(CircleShape)
                .background(if (selected) AptvAccent else MaterialTheme.colorScheme.outline)
        )
        Spacer(modifier = Modifier.width(8.dp))
        Text(
            text = label,
            color = MaterialTheme.colorScheme.onSurface,
            fontSize = 13.sp,
            fontWeight = if (selected) FontWeight.Medium else FontWeight.Normal,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

// =====================================================================
// 第三列：频道列表
// =====================================================================

@Composable
private fun ChannelsColumn(
    channels: List<IptvChannel>,
    currentIdx: Int,
    favorites: Set<Int>,
    channelsTab: ChannelTab,
    selectedGroup: String,
    getCachedCurrentProgram: (Int) -> IptvEpgProgram?,
    epgCacheVersion: Int,
    hideChannelNum: Boolean,
    disableFavorite: Boolean,
    disableEpg: Boolean,
    /** 探针健康结论：url -> 可播放/超时/连不上/无媒体 */
    probeHealth: Map<String, ChannelHealth> = emptyMap(),
    onChannelClick: (Int) -> Unit,
    onFocusedChannelChange: (Int) -> Unit,
    sourceLoading: Boolean,
    sourceWarning: String,
    onAddSource: () -> Unit,
    onRefresh: () -> Unit,
    focusedChannelIdx: Int = -1,
    selectionMode: Boolean = false,
    selectedIndices: Set<Int> = emptySet(),
    onToggleSelect: (Int) -> Unit = {},
    onEnterSelection: () -> Unit = {},
    onExitSelection: () -> Unit = {},
    onSelectAll: (List<Int>) -> Unit = {},
    onDeleteSelected: () -> Unit = {},
    onClearAll: () -> Unit = {},
    onDeleteChannel: (Int) -> Unit = {},
    onFavoriteSelected: () -> Unit = {},
    onUnfavoriteSelected: () -> Unit = {},
    onRefreshSelectedThumbnails: () -> Unit = {},
    onLongPressChannel: (Int) -> Unit = {},
    /** 按左返回分组列：由分组列自己落回来源分组；为空表示没有分组列 */
    onExitToGroups: (() -> Unit)? = null,
    /** 按右进入节目单列：由节目单列落到当前直播/正在回看的节目；为空表示没有节目单列 */
    onEnterEpg: (() -> Unit)? = null,
    /** 落点请求次数（>0 时执行一次「滚到当前聚焦的频道 + 请求焦点」），0 表示不请求 */
    focusRequest: Int = 0,
    modifier: Modifier = Modifier
) {
    val localTab = channelsTab == ChannelTab.LOCAL
    // 根据 tab 和分组过滤频道
    // - SUB：全部频道
    // - LOCAL：仅本地文件协议频道
    val filteredChannels = remember(channels, selectedGroup, channelsTab) {
        val all = channels.mapIndexed { idx, c -> c to idx }
        val tabbed = if (channelsTab == ChannelTab.LOCAL) {
            all.filter { (c, _) -> c.source.isEmpty() || ProgressHelper.isLocalFile(c.url) }
        } else {
            all
        }
        if (selectedGroup.isEmpty()) tabbed else tabbed.filter { it.first.group == selectedGroup }
    }

    // 列表 key：以频道 URL 作为稳定身份，频道增删/分组过滤后组合状态与焦点不会错位
    val channelItemKeys = remember(filteredChannels) { buildChannelItemKeys(filteredChannels) }

    // 同名多路流（同一频道的高清/标清等不同码流）在名称后追加分辨率后缀，否则完全看不出区别
    val duplicateNames = remember(filteredChannels) {
        duplicateChannelNames(filteredChannels.map { it.first })
    }

    // 滚动状态：用于面板打开时自动滚动到落点频道
    val listState = rememberLazyListState()
    // 落点条目的焦点请求器（呼出面板 / 从别的列进来时把 DPAD 焦点直接放到目标那条上）。
    // 行下标放状态里而不是每行各挂一个请求器：落点会随场景变（呼出时是在播的那条，
    // 从分组列/节目单列进来时是当前聚焦的那条），单槽位不会出现"请求器挂在别行、
    // 请求落空"的互相覆盖。
    val rowFocus = remember { FocusRequester() }
    var focusRowIndex by remember { mutableIntStateOf(-1) }
    // 整列兜底焦点：当前页签/分组下一条频道都没有时没有落点条目可挂，
    // 退到整列请求，焦点仍然留在面板里（否则遥控器进不了这个面板）
    val columnFocus = remember { FocusRequester() }
    // 呼出落点：正在播的那条；被当前分组/搜索挡掉时退到同分组首条（见 resolveChannelLandingIndex）
    val landingIndex = remember(filteredChannels, currentIdx) {
        resolveChannelLandingIndex(
            itemIndices = filteredChannels.map { it.second },
            itemGroups = filteredChannels.map { it.first.group },
            currentIdx = currentIdx,
            currentGroup = channels.getOrNull(currentIdx)?.group.orEmpty()
        )
    }

    // 呼出 / 频道或列表变化时：先滚到落点（居中显示），再把焦点请求到落点这一条。
    // 焦点必须在这里按条目请求：外层 LaunchedEffect(sidebarVisible) 是对整列请求的，
    // 整列请求会落到"当前视口里的第一条"，正是呼出后焦点不在播放频道上的原因。
    LaunchedEffect(landingIndex, filteredChannels) {
        if (landingIndex < 0) {
            if (currentIdx >= 0) {
                kotlinx.coroutines.delay(80)
                requestFocusWithRetry(columnFocus)
            }
            return@LaunchedEffect
        }
        // 第一阶段：先跳到目标位置（无动画），强制列表布局更新
        listState.scrollToItem(landingIndex)
        kotlinx.coroutines.delay(50)
        // 第二阶段：根据视口高度和列表项高度计算居中偏移
        val layoutInfo = listState.layoutInfo
        val viewportHeight = layoutInfo.viewportSize.height
        val itemHeight = layoutInfo.visibleItemsInfo.firstOrNull()?.size ?: 56
        val visibleCount = if (itemHeight > 0) viewportHeight / itemHeight else 7
        val centeredPos = (landingIndex - visibleCount / 2).coerceAtLeast(0)
        if (centeredPos != landingIndex) listState.scrollToItem(centeredPos)
        // 第三阶段：将焦点移到落点条目。
        // 没有正在播放的频道时不抢焦点——那种情况下初始焦点按外层逻辑落在「全部」分组上。
        if (currentIdx >= 0) {
            kotlinx.coroutines.delay(30)
            focusRowIndex = landingIndex
            requestFocusWithRetry(rowFocus)
        }
    }

    // 从分组列按右、或从节目单列按左回来时的落点：落回当前聚焦的那个频道
    // （不在当前列表里时退首条，见 resolveChannelLandingIndex）。
    // 落点由本列自己算，不看 EPG 加载到哪一步，也不会把用户已经移到的行挪走。
    LaunchedEffect(focusRequest) {
        if (focusRequest <= 0) return@LaunchedEffect
        if (filteredChannels.isEmpty()) {
            // 一条频道都没有（本地页签为空等）：焦点仍然要进得来，落在空态的操作按钮上，
            // 不能把按键吃掉——那正是「按右没反应」的观感来源。
            requestFocusWithRetry(columnFocus)
            return@LaunchedEffect
        }
        val target = resolveChannelLandingIndex(
            itemIndices = filteredChannels.map { it.second },
            itemGroups = filteredChannels.map { it.first.group },
            currentIdx = focusedChannelIdx,
            currentGroup = ""
        )
        if (target < 0) return@LaunchedEffect
        listState.scrollToItem(target)
        focusRowIndex = target
        requestFocusWithRetry(rowFocus)
    }

    Surface(
        color = Color.Transparent,
        modifier = modifier.fillMaxHeight()
    ) {
        // focusRequester 挂在整列上：请求时落到列内第一个可聚焦节点（列表为空时的兜底）
        Column(modifier = Modifier.fillMaxSize().focusRequester(columnFocus)) {

            // 本地频道操作条：多选/清空（与竖屏、平板保持同一套操作语义）
            // 批量选择顶栏：「退出 / 当前列表名 / 操作 N 项 / 全选」；
            // 非批量时保留本地页签的删除/多选/清空操作条
            if (selectionMode) {
                ChannelSelectionTopBar(
                    listName = if (localTab) "本地频道" else "全部频道",
                    selectedCount = selectedIndices.size,
                    totalCount = filteredChannels.size,
                    onExit = onExitSelection,
                    onSelectAll = { onSelectAll(filteredChannels.map { it.second }) },
                    compact = true
                )
                Divider(color = tvPalette.borderSubtle)
            } else if (localTab && filteredChannels.isNotEmpty()) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 2.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = "本地频道",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 12.sp
                    )
                    Spacer(modifier = Modifier.weight(1f))
                    // 遥控器只能把焦点停在行节点上，行内 X 无法进入；
                    // TV 端用“删除当前”按钮处理单条删除，按钮本身可聚焦。
                    if (focusedChannelIdx >= 0) {
                        TextButton(
                            onClick = { onDeleteChannel(focusedChannelIdx) },
                            contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 6.dp),
                            modifier = Modifier.tvFocusBorder(cornerRadius = 8)
                        ) {
                            Text("删除", fontSize = 12.sp, color = MaterialTheme.colorScheme.error)
                        }
                    }
                    TextButton(
                        onClick = onEnterSelection,
                        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 6.dp),
                        modifier = Modifier.tvFocusBorder(cornerRadius = 8)
                    ) {
                        Text("批量选择", fontSize = 12.sp)
                    }
                    TextButton(
                        onClick = onClearAll,
                        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 6.dp),
                        modifier = Modifier.tvFocusBorder(cornerRadius = 8)
                    ) {
                        Text("清空", fontSize = 12.sp, color = MaterialTheme.colorScheme.error)
                    }
                }
            }

            // 频道列表
            if (filteredChannels.isEmpty()) {
                ChannelEmptyState(
                    tab = channelsTab,
                    loading = sourceLoading,
                    sourceWarning = sourceWarning,
                    groupName = if (channelsTab == ChannelTab.SUB) selectedGroup else "",
                    onAddSource = onAddSource,
                    onRefresh = onRefresh
                )
            } else {
                LazyColumn(
                    state = listState,
                    modifier = Modifier.fillMaxWidth().weight(1f),
                    contentPadding = androidx.compose.foundation.layout.PaddingValues(vertical = 8.dp)
                ) {
                    itemsIndexed(
                        items = filteredChannels,
                        key = { index, _ -> channelItemKeys[index] }
                    ) { index, (channel, idx) ->
                        // 当前节目名按频道 URL 缓存：同一频道换位置时不重复取 EPG
                        val currentEpgTitle = remember(epgCacheVersion, channel.url) {
                            if (disableEpg) "" else getCachedCurrentProgram(idx)?.title ?: ""
                        }
                        TvChannelItem(
                            channel = channel,
                            displayName = channelDisplayName(channel, duplicateNames),
                            channelIdx = idx,
                            isPlaying = idx == currentIdx,
                            isFavorite = !disableFavorite && favorites.contains(idx),
                            currentEpgTitle = currentEpgTitle,
                            hideChannelNum = hideChannelNum,
                            health = probeHealth[channel.url],
                            focusRequester = if (index == focusRowIndex) rowFocus else null,
                            selectionMode = selectionMode,
                            selected = selectedIndices.contains(idx),
                            onToggleSelect = { onToggleSelect(idx) },
                            // TV 行内 X 无法被遥控器聚焦，单条删除统一走顶部“删除”按钮
                            canDelete = false,
                            onDelete = { onDeleteChannel(idx) },
                            onClick = { onChannelClick(idx) },
                            onLongPress = { onLongPressChannel(idx) },
                            onExitToGroups = onExitToGroups,
                            onEnterEpg = onEnterEpg,
                            onFocusChange = { isFocused ->
                                if (isFocused) onFocusedChannelChange(idx)
                            }
                        )
                    }
                }
            }

            // 批量操作条：收藏 / 取消收藏 / 刷新预览图 / 删除（仅本地页签）
            if (selectionMode) {
                ChannelSelectionActionBar(
                    selectedCount = selectedIndices.size,
                    canDelete = localTab,
                    onFavorite = onFavoriteSelected,
                    onUnfavorite = onUnfavoriteSelected,
                    onRefreshThumbnails = onRefreshSelectedThumbnails,
                    onDelete = onDeleteSelected,
                    compact = true,
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 6.dp, vertical = 4.dp)
                )
            }
        }
    }
}

/**
 * TV 端分组过滤器（横向滚动 chip 行）。
 * DPAD 左右切换分组，OK 选择分组。
 * "全部" chip 在最前，后面跟各分组名。
 *
 * 注意：此组件保留用于其他面板（如 ChannelsPanel），TvUnifiedPanel 已改用 GroupColumn 纵向显示分组。
 */
@Composable
private fun TvGroupFilterRow(
    groups: List<String>,
    selectedGroup: String,
    onGroupSelected: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    LazyRow(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 8.dp, vertical = 4.dp),
        horizontalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(6.dp)
    ) {
        // "全部" chip
        item(key = "__all__") {
            TvGroupChip(
                label = "全部",
                selected = selectedGroup.isEmpty(),
                onClick = { onGroupSelected("") }
            )
        }
        // 各分组 chip
        items(items = groups, key = { it }) { group ->
            TvGroupChip(
                label = group,
                selected = selectedGroup == group,
                onClick = { onGroupSelected(group) }
            )
        }
    }
}

@Composable
private fun TvGroupChip(
    label: String,
    selected: Boolean,
    onClick: () -> Unit
) {
    val bg = if (selected) MaterialTheme.colorScheme.secondary else MaterialTheme.colorScheme.surfaceVariant
    val fg = if (selected) MaterialTheme.colorScheme.onSecondary else MaterialTheme.colorScheme.onSurfaceVariant
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(6.dp))
            .background(bg)
            .clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 4.dp)
    ) {
        Text(
            text = label,
            color = fg,
            fontSize = 12.sp,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun TvChannelItem(
    channel: IptvChannel,
    displayName: String,
    channelIdx: Int,
    isPlaying: Boolean,
    isFavorite: Boolean,
    currentEpgTitle: String = "",
    hideChannelNum: Boolean = false,
    /** 探针健康结论：只印失败态（超时/连不上/无媒体） */
    health: ChannelHealth? = null,
    selectionMode: Boolean = false,
    selected: Boolean = false,
    onToggleSelect: () -> Unit = {},
    canDelete: Boolean = false,
    onDelete: () -> Unit = {},
    onClick: () -> Unit,
    /** 长按 / 菜单键：打开频道上下文菜单（触屏长按与遥控器长按 OK 都走这里） */
    onLongPress: () -> Unit = {},
    /** 按左：返回分组列（由分组列落回来源分组，不用几何最近项） */
    onExitToGroups: (() -> Unit)? = null,
    /** 按右：进入节目单列（落到当前直播/正在回看的节目） */
    onEnterEpg: (() -> Unit)? = null,
    onFocusChange: (Boolean) -> Unit = {},
    focusRequester: FocusRequester? = null
) {
    // 遥控器长按 OK 已弹菜单时，要吃掉松手的那次 KeyUp，
    // 否则菜单弹出的同时又触发一次点击把频道播出去
    var longPressFired by remember { mutableStateOf(false) }
    // Compose 1.7 起 KeyEvent 不再暴露 nativeKeyEvent.repeatCount，
    // 用「确认键是否仍处于按下状态」判定长按重复派发
    var confirmKeyHeld by remember { mutableStateOf(false) }
    // 删除按钮必须是行节点的“兄弟”而不是子节点：父 Row 的 clickable 会合并语义，
    // 放在行内部时遥控器 RIGHT 无法把焦点移进去。
    Box(modifier = Modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .then(if (focusRequester != null) Modifier.focusRequester(focusRequester) else Modifier)
                .onFocusChanged { onFocusChange(it.isFocused) }
                .tvFocusBorder()
                // 选中项优先高亮；当前播放频道仍用主色蓝（竖屏同款 12~16% 底）
                .then(
                    when {
                        selected -> Modifier.background(
                            AptvAccent.copy(alpha = 0.20f),
                            RoundedCornerShape(10.dp)
                        )
                        isPlaying -> Modifier.background(
                            AptvAccent.copy(alpha = 0.16f),
                            RoundedCornerShape(10.dp)
                        )
                        else -> Modifier
                    }
                )
                .onPreviewKeyEvent { event ->
                    val confirmKey = event.key == Key.DirectionCenter || event.key == Key.Enter
                    when {
                        // 左右键进入/退出列：几何焦点搜索会落到"最近的一格"（分组列里是
                        // 焦点附近的分组、节目单里是视口顶端），必须由目标列按来源落点。
                        event.type == KeyEventType.KeyDown && event.key == Key.DirectionLeft &&
                            onExitToGroups != null -> {
                            onExitToGroups.invoke()
                            true
                        }
                        event.type == KeyEventType.KeyDown && event.key == Key.DirectionRight &&
                            onEnterEpg != null -> {
                            onEnterEpg.invoke()
                            true
                        }
                        // 遥控器菜单键：直接给当前聚焦频道弹上下文菜单
                        event.type == KeyEventType.KeyDown && event.key == Key.Menu -> {
                            onLongPress()
                            true
                        }
                        // 长按 OK：按住确认键时系统会重复派发 KeyDown，第二次 KeyDown 即视为长按
                        event.type == KeyEventType.KeyDown && confirmKey && confirmKeyHeld -> {
                            longPressFired = true
                            onLongPress()
                            true
                        }
                        event.type == KeyEventType.KeyDown && confirmKey -> {
                            confirmKeyHeld = true
                            false
                        }
                        event.type == KeyEventType.KeyUp && confirmKey && longPressFired -> {
                            confirmKeyHeld = false
                            longPressFired = false
                            true
                        }
                        event.type == KeyEventType.KeyUp && confirmKey -> {
                            confirmKeyHeld = false
                            false
                        }
                        else -> false
                    }
                }
                .combinedClickable(
                    onClick = { if (selectionMode) onToggleSelect() else onClick() },
                    onLongClick = onLongPress
                )
                .padding(
                    start = 12.dp,
                    top = 10.dp,
                    bottom = 10.dp,
                    end = if (selectionMode || canDelete) 40.dp else 12.dp
                ),
            verticalAlignment = Alignment.CenterVertically
        ) {
        // 侧边栏风格：序号显示（圆角矩形背景）
        if (!hideChannelNum) {
            Surface(
                color = if (isPlaying) MaterialTheme.colorScheme.primary.copy(alpha = 0.2f) else ICON_BG,
                shape = RoundedCornerShape(4.dp)
            ) {
                Text(
                    text = "${channelIdx + 1}",
                    color = if (isPlaying) MaterialTheme.colorScheme.onSurface
                    else MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 12.sp,
                    modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                )
            }
            Spacer(modifier = Modifier.width(8.dp))
        }
        // 侧边栏风格：频道台标（logo）：有 logo 显示图片，无 logo 显示首字
        Box(
            modifier = Modifier.size(40.dp).clip(RoundedCornerShape(4.dp)).background(ICON_BG),
            contentAlignment = Alignment.Center
        ) {
            if (channel.logo.isNotEmpty()) {
                coil.compose.AsyncImage(
                    model = channel.logo,
                    contentDescription = channel.name,
                    modifier = Modifier.fillMaxSize().padding(3.dp),
                    contentScale = androidx.compose.ui.layout.ContentScale.Fit
                )
            } else {
                Text(
                    text = channel.name.take(1).ifEmpty { "·" },
                    color = MaterialTheme.colorScheme.onSurface,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.Bold
                )
            }
        }
        Spacer(modifier = Modifier.width(12.dp))
        // 频道名 + 当前节目 + 分组
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = displayName,
                color = MaterialTheme.colorScheme.onSurface,
                fontSize = 17.sp,
                fontWeight = if (isPlaying) FontWeight.Medium else FontWeight.Normal,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
            // 侧边栏风格：当前节目名，EPG为空时显示"精彩节目"
            Text(
                text = currentEpgTitle.ifEmpty { "精彩节目" },
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 11.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
        // 健康角标：超时 / 连不上 / 无媒体（可播放不占位，保持列表行距干净）
        val healthValue = health
        if (healthValue != null && healthValue.isFailure) {
            Spacer(modifier = Modifier.width(8.dp))
            ChannelHealthBadge(
                health = healthValue,
                latency = null,
                showLatency = false,
                fontSize = 11.sp
            )
        }
        // 收藏星标
        if (isFavorite) {
            Icon(
                imageVector = Icons.Default.Favorite,
                contentDescription = "收藏",
                tint = tvPalette.favorite,
                modifier = Modifier.size(14.dp)
            )
        }
        }

        // 多选勾选态；作为行兄弟节点，遥控器 RIGHT 可以把焦点走到选择钮上并直接切换
        if (selectionMode) {
            Icon(
                imageVector = if (selected) Icons.Default.CheckCircle else Icons.Default.RadioButtonUnchecked,
                contentDescription = if (selected) "已选中" else "未选中",
                tint = if (selected) AptvAccent else MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier
                    .align(Alignment.CenterEnd)
                    .padding(end = 10.dp)
                    .size(22.dp)
                    .tvFocusBorder(cornerRadius = 11)
                    .clickable { onToggleSelect() }
            )
        } else if (canDelete) {
            Icon(
                imageVector = Icons.Default.Close,
                contentDescription = "删除",
                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier
                    .align(Alignment.CenterEnd)
                    .padding(end = 8.dp)
                    .size(20.dp)
                    .tvFocusBorder(cornerRadius = 8)
                    .clickable { onDelete() }
            )
        }
    }
}

// =====================================================================
// 第二列（菜单模式）：主菜单
// =====================================================================

@Composable
private fun MenuColumn(
    viewModel: AppViewModel,
    host: MenuHost,
    modifier: Modifier = Modifier
) {
    val currentIdx by viewModel.currentIdx.collectAsState()
    val favorites by viewModel.favorites.collectAsState()
    val multiViewState by viewModel.multiViewState.collectAsState()
    val actualVo by viewModel.actualVo.collectAsState()
    val perChannelEnabled by viewModel.perChannelSettingsEnabled.collectAsState()
    val hasChannelSettings = remember(currentIdx, perChannelEnabled) {
        currentIdx >= 0 && viewModel.hasChannelSettings(currentIdx)
    }
    // 补齐右侧独有条目后，动态文案与开关态需要同一份运行时状态
    val themeMode by viewModel.themeMode.collectAsState()
    val uiModePref by viewModel.uiModePref.collectAsState()
    val bottomBarStyle by viewModel.bottomBarStyle.collectAsState()
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    val glassRefraction by viewModel.glassRefraction.collectAsState()
    val osdShowTime by viewModel.osdShowTime.collectAsState()
    val osdShowNetSpeed by viewModel.osdShowNetSpeed.collectAsState()
    val osdHideChannelNum by viewModel.osdHideChannelNum.collectAsState()
    val osdDisableEpg by viewModel.osdDisableEpg.collectAsState()
    val osdDisableFavorite by viewModel.osdDisableFavorite.collectAsState()
    val osdShowListIcon by viewModel.osdShowListIcon.collectAsState()
    val osdShowBottomIcon by viewModel.osdShowBottomIcon.collectAsState()
    val sources by viewModel.sources.collectAsState()
    val selectedSource by viewModel.selectedSource.collectAsState()
    val githubProxyEnabled by viewModel.githubProxyEnabled.collectAsState()
    val githubProxySelected by viewModel.githubProxySelected.collectAsState()
    val autoResume by viewModel.autoResume.collectAsState()
    val bootStart by viewModel.bootStart.collectAsState()
    val screenSaverEnabled by viewModel.screenSaverEnabled.collectAsState()
    val screenSaverTimeout by viewModel.screenSaverTimeoutMinutes.collectAsState()

    // 与右侧菜单共用同一份条目定义，只保留侧边栏渲染面可见的条目
    val state = MenuRuntimeState(
        surfaceDirect = actualVo == "mediacodec_embed",
        hasChannel = currentIdx >= 0,
        isFavorite = currentIdx >= 0 && favorites.contains(currentIdx),
        themeMode = themeMode,
        uiModeLabel = uiModePref.label,
        bottomBarStyleLabel = TV_BOTTOM_BAR_STYLES.firstOrNull { it.first == bottomBarStyle }?.second
            ?: "信息详情式",
        liquidGlass = liquidGlass,
        glassRefraction = glassRefraction,
        showTime = osdShowTime,
        showNetSpeed = osdShowNetSpeed,
        hideChannelNum = osdHideChannelNum,
        disableEpg = osdDisableEpg,
        disableFavorite = osdDisableFavorite,
        showListIcon = osdShowListIcon,
        showBottomIcon = osdShowBottomIcon,
        sources = sources,
        selectedSource = selectedSource,
        multiViewLayout = if (multiViewState.active) multiViewState.layout else null,
        multiViewAudioPinnedIndex = multiViewState.audioPinnedIndex,
        multiViewFocusedIndex = multiViewState.focusedIndex,
        perChannelEnabled = perChannelEnabled,
        hasChannelSettings = hasChannelSettings,
        githubProxyEnabled = githubProxyEnabled,
        githubProxySelected = githubProxySelected,
        autoResume = autoResume,
        bootStart = bootStart,
        screenSaverEnabled = screenSaverEnabled,
        screenSaverTimeout = screenSaverTimeout
    )
    val entries = MenuCatalog.sections(state, MenuSurface.SIDEBAR_ONLY).flatMap { it.entries }

    // 侧边栏用真实焦点（不是手绘焦点）。焦点变化时若目标项已完全可见就不动，
    // 只在超出视口时才滚动，避免每一步都跳。
    val listState = rememberLazyListState()
    var focusedIdx by remember { mutableStateOf(-1) }
    fun isFullyVisible(index: Int): Boolean {
        val item = listState.layoutInfo.visibleItemsInfo.firstOrNull { it.index == index } ?: return false
        val start = listState.layoutInfo.viewportStartOffset
        val end = listState.layoutInfo.viewportEndOffset
        return item.offset >= start && item.offset + item.size <= end
    }
    LaunchedEffect(focusedIdx, entries.size) {
        if (focusedIdx in entries.indices && !isFullyVisible(focusedIdx)) {
            listState.animateScrollToItem(focusedIdx)
        }
    }

    Surface(
        color = Color.Transparent,
        modifier = modifier.fillMaxHeight()
    ) {
        // 玻璃质感由外层 GlassPanel（overlayDark 暗玻璃）提供，此处不再叠加实底 scrim
        Column(
            modifier = Modifier.fillMaxSize()
        ) {
            Text(
                text = "主菜单",
                color = MaterialTheme.colorScheme.onSurface,
                fontSize = 14.sp,
                fontWeight = FontWeight.SemiBold,
                modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp)
            )
            Divider(color = tvPalette.borderSubtle)

            LazyColumn(
                state = listState,
                modifier = Modifier.fillMaxSize(),
                contentPadding = androidx.compose.foundation.layout.PaddingValues(vertical = 8.dp)
            ) {
                itemsIndexed(
                    items = entries,
                    // 条目 id 在数据层唯一（含动态源列表），直接用作 key
                    key = { _, item -> item.id }
                ) { idx, item ->
                    TvMenuItemRow(
                        item = item,
                        onClick = { item.action?.let { viewModel.dispatchMenuAction(it, host) } },
                        onFocused = { focusedIdx = idx }
                    )
                }
            }
        }
    }
}

@Composable
private fun TvMenuItemRow(
    item: MenuEntryModel,
    onClick: () -> Unit,
    onFocused: () -> Unit
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .tvFocusBorder()
            .alpha(if (item.enabled) 1f else 0.38f)
            .clickable(enabled = item.enabled, onClick = onClick)
            .onFocusChanged { if (it.isFocused) onFocused() }
            .padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(
            imageVector = item.icon,
            contentDescription = null,
            tint = if (item.highlight) AptvAccent else MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.size(20.dp)
        )
        Spacer(modifier = Modifier.width(10.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = item.title,
                color = if (item.highlight) AptvAccentText else MaterialTheme.colorScheme.onSurface,
                fontSize = 14.sp,
                fontWeight = if (item.highlight) FontWeight.Medium else FontWeight.Normal,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
            Text(
                text = if (!item.enabled && item.disabledReason.isNotEmpty()) item.disabledReason else item.subtitle,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 11.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
        // 开关项状态点：与右侧菜单一致，避免补进来的开关只能盲切
        if (item.isToggle) {
            Spacer(modifier = Modifier.width(8.dp))
            Box(
                modifier = Modifier
                    .size(8.dp)
                    .clip(CircleShape)
                    .background(if (item.toggleValue) AptvAccent else tvPalette.borderSubtle)
            )
        }
    }
}

// =====================================================================
// 第四列：EPG 节目单
// =====================================================================

@Composable
private fun EpgListColumn(
    channel: IptvChannel,
    epg: List<IptvEpgProgram>,
    loading: Boolean,
    epgDataLoading: Boolean,
    selectedProgram: IptvEpgProgram?,
    onProgramSelect: (IptvEpgProgram) -> Unit,
    onProgramClick: (IptvEpgProgram) -> Unit,
    isReminderSet: (IptvEpgProgram) -> Boolean,
    /** 正在回看/时移的节目：与"当前时间播出的那条"是两种状态，要高亮在它自己身上 */
    replayProgram: IptvEpgProgram? = null,
    /** 回看态角标文案（回看中 / 时移中） */
    replayLabel: String = "回看中",
    /** 落点请求次数（>0 时执行一次「滚到落点 + 请求焦点」），0 表示不请求 */
    focusRequest: Int = 0,
    /** 按左：回到频道列（由频道列落回当前聚焦的频道） */
    onExitToChannels: (() -> Unit)? = null,
    modifier: Modifier = Modifier
) {
    val listState = rememberLazyListState()

    // 每秒刷新 now，确保 LIVE 徽章和过去节目灰显随时间自动更新
    var now by remember { mutableStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) {
        while (true) {
            kotlinx.coroutines.delay(5_000L)
            now = System.currentTimeMillis()
        }
    }

    // 列内落点：直播落当前播出那条；回看落正在回看的那条（详见 resolveEpgLandingIndex）
    val landingIndex = remember(epg, replayProgram) {
        resolveEpgLandingIndex(epg, System.currentTimeMillis(), replayProgram)
    }
    // 挂焦点请求器的那一条：就是落点这条；落点算不出来（整份节目单都不覆盖当前时间）
    // 时退到首条——不能一条都不挂，否则按右进来时焦点无处可落，按键看起来像没反应。
    val entryIndex = if (epg.isEmpty()) -1 else landingIndex.coerceAtLeast(0)
    // 正在回看的那条（与"当前时间在播"分开：回看历史节目时不能高亮到当前时段那条）
    val replayIndex = remember(epg, replayProgram) {
        indexOfEpgProgram(epg, replayProgram)
    }
    // 列表 key 用节目身份而非下标：数据整批刷新时保留行的组合状态与焦点，见 buildEpgItemKeys
    val itemKeys = remember(epg) { buildEpgItemKeys(epg) }
    val landingFocus = remember { FocusRequester() }
    // 已经满足过的「按右进入」请求：同一个请求只落一次
    var handledFocusRequest by remember { mutableIntStateOf(0) }
    // 源里有没有今天之前的节目：没有时在列表上方说明一句，避免被当成数据缺失
    val hasEarlierPrograms = remember(epg) {
        epgHasProgramBeforeToday(epg, System.currentTimeMillis())
    }

    // 落位与抢焦点只在两种情况下执行：换了频道，或用户从频道列按右进来。
    // 键里放 `epg.isNotEmpty()` 而不是 `epg` 本身：节目单晚到时补做一次落位，
    // 但同一份数据的后续刷新（后台预载、缓存换代）不再把用户已经移动到的位置拽回去。
    // 以前的键是整份 epg + 落点下标，任何一次数据变化都会重跑并滚回落点，
    // 用户按下去的位置和焦点就这样被反复重置。
    LaunchedEffect(channel, focusRequest, epg.isNotEmpty()) {
        if (epg.isEmpty()) return@LaunchedEffect
        val targetIdx = (if (landingIndex >= 0) landingIndex else 0).coerceIn(0, epg.lastIndex)
        // 第一阶段：先跳到目标项（无动画），同时强制列表完成一次布局
        listState.scrollToItem(targetIdx)
        // 第二阶段：按视口高度把落点挪到中间，别贴在栏顶
        val layoutInfo = listState.layoutInfo
        val viewportHeight = layoutInfo.viewportSize.height
        val itemHeight = layoutInfo.visibleItemsInfo.firstOrNull()?.size ?: 64
        val visibleCount = if (itemHeight > 0) viewportHeight / itemHeight else 5
        val centeredIdx = (targetIdx - visibleCount / 2).coerceAtLeast(0)
        if (centeredIdx != targetIdx) listState.scrollToItem(centeredIdx)
        // 从频道列按右进来：焦点直接落到落点这条；节目单还没到位时上面的 return 会等
        // 数据到达后重跑（键里有 isNotEmpty），请求不会因为数据晚到被丢掉
        if (focusRequest > handledFocusRequest) {
            handledFocusRequest = focusRequest
            requestFocusWithRetry(landingFocus)
        }
    }

    Surface(
        color = Color.Transparent,
        modifier = modifier.fillMaxHeight()
    ) {
        Column(modifier = Modifier.fillMaxSize()) {

            when {
                loading -> {
                    EmptyStateView(
                        title = "正在加载节目单",
                        subtitle = "节目数据来自 EPG 订阅源",
                        loading = true,
                        modifier = Modifier.fillMaxSize()
                    )
                }
                epg.isEmpty() -> {
                    // 还在下载/解析时不能说成「暂无节目单」，否则用户会以为源没配好
                    if (epgDataLoading) {
                        EmptyStateView(
                            title = "节目单还在加载",
                            subtitle = "节目数据正在从订阅源同步",
                            loading = true,
                            modifier = Modifier.fillMaxSize()
                        )
                    } else {
                        EmptyStateView(
                            title = "还没有节目单数据",
                            subtitle = "在「文件 > EPG 订阅源」添加订阅源后会自动匹配",
                            modifier = Modifier.fillMaxSize()
                        )
                    }
                }
                else -> {
                    // 源里本来就没有今天之前的节目时，直接说明原因：
                    // 否则列表看起来只有当天一条，用户会以为回看坏了/数据缺了
                    if (!hasEarlierPrograms) {
                        Text(
                            text = "该 EPG 源只有今天及以后的节目，无法回看更早的日期",
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            fontSize = 10.sp,
                            lineHeight = 14.sp,
                            modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp)
                        )
                    }
                    LazyColumn(
                        state = listState,
                        modifier = Modifier.fillMaxSize(),
                        contentPadding = androidx.compose.foundation.layout.PaddingValues(vertical = 8.dp)
                    ) {
                        itemsIndexed(
                            items = epg,
                            key = { index, _ -> itemKeys[index] }
                        ) { index, program ->
                            TvEpgItem(
                                program = program,
                                isCurrent = program.startTs * 1000L <= now && now <= program.stopTs * 1000L,
                                isPast = program.stopTs * 1000L < now,
                                isReplay = index == replayIndex,
                                replayLabel = replayLabel,
                                isSelected = selectedProgram == program,
                                hasReminder = isReminderSet(program),
                                onClick = { onProgramClick(program) },
                                onSelect = { onProgramSelect(program) },
                                onExitToChannels = onExitToChannels,
                                focusRequester = if (index == entryIndex) landingFocus else null
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun TvEpgItem(
    program: IptvEpgProgram,
    isCurrent: Boolean,
    isPast: Boolean,
    isSelected: Boolean,
    hasReminder: Boolean,
    onClick: () -> Unit,
    onSelect: () -> Unit,
    /** 正在回看/时移的正是这一条：压过「当前时段在播」那一条的高亮 */
    isReplay: Boolean = false,
    replayLabel: String = "回看中",
    /** 按左：回到频道列（由频道列落回当前聚焦的频道） */
    onExitToChannels: (() -> Unit)? = null,
    focusRequester: FocusRequester? = null
) {
    // 高亮优先级：正在回看的这条 > 当前时间在播的那条。
    // 回看历史节目时当前时段的节目仍然挂着「直播」角标，但不再是"正在看的"，底色要退掉。
    val highlight = isReplay || isCurrent
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .then(if (focusRequester != null) Modifier.focusRequester(focusRequester) else Modifier)
            .onPreviewKeyEvent { event ->
                // 按左回频道列：几何焦点搜索在本列经常没有候选（列内条目高度与频道行不对齐），
                // 事件不被消费就成了「按左完全没反应」，所以和频道列拦右一样，由目标列按来源落点。
                if (event.type == KeyEventType.KeyDown && event.key == Key.DirectionLeft &&
                    onExitToChannels != null
                ) {
                    onExitToChannels.invoke()
                    true
                } else {
                    false
                }
            }
            // 正在回看 / 当前直播：主色蓝高亮底
            .then(
                if (highlight) Modifier.background(
                    AptvAccent.copy(alpha = if (isReplay) 0.20f else 0.14f),
                    RoundedCornerShape(8.dp)
                ) else Modifier
            )
            .tvFocusBorder(8)
            .clickable {
                onSelect()
                onClick()
            }
            .padding(horizontal = 12.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        // 左侧主色边条（正在回看 / 当前节目）
        if (highlight) {
            Box(
                modifier = Modifier
                    .width(3.dp)
                    .height(36.dp)
                    .background(AptvAccent)
            )
            Spacer(modifier = Modifier.width(8.dp))
        }

        Column(modifier = Modifier.weight(1f)) {
            // 时间行
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = "${formatTime(program.start)} - ${formatTime(program.stop)}",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 12.sp
                )
            }
            Spacer(modifier = Modifier.height(2.dp))
            // 节目标题
            Text(
                text = program.title,
                color = when {
                    isReplay -> AptvAccentText
                    isPast -> MaterialTheme.colorScheme.onSurfaceVariant
                    isCurrent -> AptvAccentText
                    else -> MaterialTheme.colorScheme.onSurface
                },
                fontSize = 13.sp,
                fontWeight = if (highlight) FontWeight.Medium else FontWeight.Normal,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
        // 侧边栏风格：回看中/直播/回看/预约标签
        if (isReplay) {
            // 正在看的这条：实心主色角标，与「直播」角标一眼能分开
            Surface(color = AptvAccent.copy(alpha = 0.9f), shape = RoundedCornerShape(3.dp)) {
                Text(
                    replayLabel,
                    color = MaterialTheme.colorScheme.onPrimary,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                )
            }
        } else if (isPast) {
            Surface(color = ACCENT_CYAN.copy(alpha = 0.2f), shape = RoundedCornerShape(3.dp)) {
                Text("回看", color = ACCENT_CYAN, fontSize = 10.sp, modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp))
            }
        } else if (isCurrent) {
            Surface(color = tvPalette.danger.copy(alpha = 0.2f), shape = RoundedCornerShape(3.dp)) {
                Text("直播", color = tvPalette.danger, fontSize = 10.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp))
            }
        } else {
            if (hasReminder) {
                Surface(color = AptvAccent.copy(alpha = 0.2f), shape = RoundedCornerShape(3.dp)) {
                    Text("已预约", color = AptvAccentText, fontSize = 10.sp, modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp))
                }
            } else {
                Surface(color = tvPalette.borderSubtle, shape = RoundedCornerShape(3.dp)) {
                    Text("预约", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 10.sp, modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp))
                }
            }
        }
    }
}


// =====================================================================
// 辅助函数
// =====================================================================

private fun formatTime(iso: String): String {
    if (iso.isEmpty()) return ""
    val ms = parseTimeToMs(iso)
    if (ms <= 0) return iso
    val cal = java.util.Calendar.getInstance().apply { timeInMillis = ms }
    return String.format(Locale.US, "%02d:%02d", cal.get(java.util.Calendar.HOUR_OF_DAY), cal.get(java.util.Calendar.MINUTE))
}

/** 解析 ISO 8601 时间字符串为毫秒时间戳（与 EpgPanel.parseTimeToMs 对齐） */
private fun parseTimeToMs(iso: String): Long {
    if (iso.isEmpty()) return 0
    return try {
        // 支持 "2026-07-02T12:30:00" 和 "20260702123000" 两种格式
        val cleaned = iso.replace(" ", "T").substringBefore("+").substringBefore("Z")
        if (cleaned.length >= 15 && !cleaned.contains("-")) {
            // "20260702123000" 格式
            val year = cleaned.substring(0, 4).toInt()
            val month = cleaned.substring(4, 6).toInt() - 1
            val day = cleaned.substring(6, 8).toInt()
            val hour = cleaned.substring(8, 10).toInt()
            val minute = cleaned.substring(10, 12).toInt()
            val second = if (cleaned.length >= 14) cleaned.substring(12, 14).toInt() else 0
            java.util.Calendar.getInstance().apply {
                clear()
                set(year, month, day, hour, minute, second)
            }.timeInMillis
        } else {
            // "2026-07-02T12:30:00" 格式
            val parts = cleaned.split("T")
            val dateParts = parts[0].split("-")
            val timeParts = if (parts.size > 1) parts[1].split(":") else listOf("0", "0", "0")
            java.util.Calendar.getInstance().apply {
                clear()
                set(
                    dateParts[0].toInt(),
                    dateParts[1].toInt() - 1,
                    dateParts[2].toInt(),
                    timeParts.getOrElse(0) { "0" }.toInt(),
                    timeParts.getOrElse(1) { "0" }.toInt(),
                    timeParts.getOrElse(2) { "0" }.substring(0, 2).toInt()
                )
            }.timeInMillis
        }
    } catch (e: Exception) {
        0
    }
}
