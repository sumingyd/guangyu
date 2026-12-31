package com.iptv.scanner.editor.pro.ui

import androidx.compose.animation.Crossfade
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.DeleteSweep
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.SwapHoriz
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.R
import com.iptv.scanner.editor.pro.ui.theme.LocalHazeState
import com.iptv.scanner.editor.pro.ui.theme.liquidGlassSource
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import com.iptv.scanner.editor.pro.ui.theme.tvTextField
import com.iptv.scanner.editor.pro.ui.tv.requestFocusWithRetry
import dev.chrisbanes.haze.HazeState
import java.io.File

/**
 * TV/横屏首页（左右双屏，参考图1）：
 * - 顶部：迷你播放条（有播放时）——玻璃底座
 * - 内容区（频道 tab）：左 1/3 宫格频道卡片（复用竖屏 ChannelThumbnailPanel）
 *   + 右 2/3 EPG 时间轴（复用 EpgTimelinePanel）
 * - 收藏/配置/工具/设置 tab：复用竖屏对应页面（画布模式自适应）
 * - 底部：竖屏同款玻璃悬浮 TAB 栏（PortraitBottomTabBar，复用 portraitTab 状态）
 *
 * 画布模式：整页统一渐变+光斑背景，玻璃卡片只做磨砂透出（与竖屏首页一致）。
 */
@Composable
internal fun LandscapeHomeScreen(
    viewModel: AppViewModel,
    playlistLauncher: androidx.activity.result.ActivityResultLauncher<Array<String>>,
    videoLauncher: androidx.activity.result.ActivityResultLauncher<Array<String>>,
    hazeState: HazeState
) {
    val liquidGlass by viewModel.liquidGlass.collectAsState()

    // 平板/电视遥控器：每次回到首页（含从播放页 BACK 回来）以及 Activity 判定焦点归零时，
    // 把焦点请求到当前页签的内容入口（宫格首卡 / 工具首行 / 设置首行）。
    // 之前只在「首次进入且频道非空」请求一次，返回首页后焦点树为空，方向键整页无响应。
    val homeVisible by viewModel.showHome.collectAsState()
    val homeTabState by viewModel.portraitTab.collectAsState()
    val tabletFocusTick by viewModel.tabletFocusResetTick.collectAsState()
    LaunchedEffect(homeVisible, tabletFocusTick) {
        if (!homeVisible) return@LaunchedEffect
        // 频道列表/EPG 异步加载会重组成新的焦点树，单次 requestFocus 容易落空：
        // 小步重试到注册的入口真正接受焦点为止。
        repeat(10) { attempt ->
            if (attempt > 0) kotlinx.coroutines.delay(150)
            if (HomeContentFocusEntry.request(homeTabState)) return@LaunchedEffect
        }
        // 收藏页暂未注册入口：退回频道页首卡，至少保证方向键有落点
        HomeContentFocusEntry.request(PortraitTab.CHANNELS)
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .systemBarsPadding()
    ) {
        Column(modifier = Modifier.fillMaxSize()) {
            val fileLoaded2 by viewModel.mpv.fileLoaded.collectAsState()
            val currentCh by viewModel.currentChannel.collectAsState()
            val displayInfo by viewModel.channelDisplayInfo.collectAsState()
            val paused2 by viewModel.mpv.paused.collectAsState()
            val hasMini = fileLoaded2 && (currentCh != null || displayInfo.name.isNotEmpty())
            // 环境色柔光跟随当前台标；没有台标时回落到主题光斑
            val ambientColors = rememberAmbientColors(currentCh?.logo ?: displayInfo.logo)
            val spotA = ambientColors?.primary ?: tvPalette.spotBlue
            val spotB = ambientColors?.secondary ?: tvPalette.spotPurple

            // 内容区（玻璃采样源挂固定内容层，不挂视频层）
            // Mini 播放条不再占布局行：改为顶部居中悬浮胶囊 overlay（悬浮在 0~48dp 带），
            // 内容（Crossfade）整体下移避让，胶囊不再遮挡 EPG 头部
            // 注意：必须 fillMaxWidth —— Column 子项默认 wrap 宽度，唯一子项 matchParentSize
            // 不贡献尺寸，缺 fillMaxWidth 会导致整个内容区宽度折叠为 0 而不可见
            Box(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
            ) {
                Box(
                    modifier = Modifier
                        .matchParentSize()
                        .liquidGlassSource(hazeState)
                ) {
                    // 环境画布：深/浅主题渐变底 + 三色光斑（与竖屏首页一致）
                    // 光斑按尺寸/取色缓存为 Brush，避免每帧新建渐变 Shader；滚动中只画渐变底
                    val canvasDark = MaterialTheme.colorScheme.background.luminance() < 0.5f
                    Box(
                        modifier = Modifier
                            .matchParentSize()
                            .drawWithCache {
                                val g = if (canvasDark) 0.32f else 0.24f
                                val backdrop = Brush.verticalGradient(
                                    listOf(tvPalette.canvasStart, tvPalette.canvasEnd)
                                )
                                val centerA = Offset(size.width * 0.15f, size.height * 0.12f)
                                val centerB = Offset(size.width * 0.95f, size.height * 0.52f)
                                val centerC = Offset(size.width * 0.2f, size.height * 0.95f)
                                val radiusA = size.width * 0.85f
                                val radiusB = size.width * 0.75f
                                val radiusC = size.width * 0.7f
                                val glowA = Brush.radialGradient(
                                    listOf(spotA.copy(alpha = g), Color.Transparent),
                                    center = centerA,
                                    radius = radiusA
                                )
                                val glowB = Brush.radialGradient(
                                    listOf(spotB.copy(alpha = g * 0.85f), Color.Transparent),
                                    center = centerB,
                                    radius = radiusB
                                )
                                val glowC = Brush.radialGradient(
                                    listOf(tvPalette.spotGreen.copy(alpha = g * 0.7f), Color.Transparent),
                                    center = centerC,
                                    radius = radiusC
                                )
                                onDrawBehind {
                                    drawRect(backdrop)
                                    if (GridScrollActive.value) return@onDrawBehind
                                    drawCircle(brush = glowA, radius = radiusA, center = centerA)
                                    drawCircle(brush = glowB, radius = radiusB, center = centerB)
                                    drawCircle(brush = glowC, radius = radiusC, center = centerC)
                                }
                            }
                    ) {}

                    androidx.compose.runtime.CompositionLocalProvider(
                        LocalAptvStyle provides true,
                        LocalLiquidGlass provides liquidGlass,
                        com.iptv.scanner.editor.pro.ui.theme.LocalGlassOnCanvas provides true
                    ) {
                        val aptvScheme = MaterialTheme.colorScheme.copy(
                            // primary 驱动 Switch/单选点等图形（≥3.0）；容器内文字用 accentText（≥4.5）
                            primary = tvPalette.accentGraphic,
                            onPrimary = tvPalette.accentOn,
                            primaryContainer = tvPalette.accentFill.copy(alpha = 0.15f),
                            onPrimaryContainer = tvPalette.accentText,
                            onSurfaceVariant = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.78f)
                        )
                        MaterialTheme(colorScheme = aptvScheme) {
                            val homeTab = viewModel.portraitTab.collectAsState().value
                            // EPG 范围随 tab 联动：收藏页→仅收藏，其他页→全部频道
                            // 切 tab 时清掉右侧详情面板（详情仅在同一 tab 内有效）
                            LaunchedEffect(homeTab) {
                                LandscapeSplitDetail.clear()
                                viewModel.setEpgTimelineRange(
                                    if (homeTab == PortraitTab.FAVORITES) EpgTimelineRange.FAVORITES
                                    else EpgTimelineRange.ALL
                                )
                            }
                            Crossfade(
                                targetState = homeTab,
                                animationSpec = tween(durationMillis = 200),
                                label = "landscapeHomeTab",
                                // 内容下移避让顶部悬浮 Mini 胶囊（48dp 高 + 4dp 间距）
                                modifier = Modifier
                                    .fillMaxSize()
                                    .padding(top = if (hasMini) 54.dp else 0.dp)
                            ) { tab ->
                                when (tab) {
                                    PortraitTab.CHANNELS -> LandscapeChannelSplitContent(viewModel = viewModel)
                                    // 其余 4 个 tab 统一左右分屏：左 1/3 原页面内容 + 右 2/3 详情面板
                                    PortraitTab.FAVORITES -> LandscapeSplitScaffold(
                                        right = { EpgTimelinePanel(viewModel = viewModel, glassContainer = true) }
                                    ) {
                                        PortraitFavoritesScreen(
                                            viewModel = viewModel,
                                            playlistLauncher = playlistLauncher,
                                            videoLauncher = videoLauncher
                                        )
                                    }
                                    // 配置：本地 / 订阅源 / EPG 源（源管理独立成一级）
                                    // 分屏把配置页压进左 1/3 窄列，页底的「添加订阅源 / 添加 EPG 源」
                                    // 要一路滚到底才看得到：右栏顶部补一条常驻入口
                                    PortraitTab.CONFIG -> LandscapeSplitScaffold(
                                        right = {
                                            Column(modifier = Modifier.fillMaxSize()) {
                                                LandscapeConfigAddEntries(viewModel = viewModel)
                                                Box(modifier = Modifier.weight(1f)) {
                                                    SplitDetailHost(viewModel = viewModel)
                                                }
                                            }
                                        }
                                    ) {
                                        PortraitConfigScreen(
                                            viewModel = viewModel,
                                            playlistLauncher = playlistLauncher
                                        )
                                    }
                                    PortraitTab.TOOLS -> LandscapeSplitScaffold(
                                        right = { SplitDetailHost(viewModel = viewModel) }
                                    ) {
                                        PortraitToolsScreen(
                                            viewModel = viewModel,
                                            videoLauncher = videoLauncher
                                        )
                                    }
                                    PortraitTab.SETTINGS -> LandscapeSplitScaffold(
                                        right = { SplitDetailHost(viewModel = viewModel) }
                                    ) {
                                        PortraitSettingsContent(viewModel = viewModel)
                                    }
                                }
                            }
                        }
                    }
                }

                // 顶部居中悬浮 Mini 播放胶囊：按内容收缩宽度，overlay 不占布局行
                if (hasMini) {
                    androidx.compose.runtime.CompositionLocalProvider(LocalLiquidGlass provides liquidGlass) {
                        Box(modifier = Modifier.align(Alignment.TopCenter)) {
                            MiniPlayerBar(
                                viewModel = viewModel,
                                // displayInfo.name 已带同名多路流的分辨率后缀，优先用它
                                channelName = displayInfo.name.ifEmpty { currentCh?.name ?: "" },
                                channelLogo = currentCh?.logo ?: "",
                                groupName = currentCh?.group ?: "",
                                isPaused = paused2,
                                onClick = { viewModel.showPlayerScreen() },
                                onPlayPause = { viewModel.mpv.togglePause() },
                                floating = true
                            )
                        }
                    }
                }

                // 底部悬浮玻璃 TAB 栏：overlay 在内容区之上（不占布局行），真模糊取景下方内容
                androidx.compose.runtime.CompositionLocalProvider(LocalHazeState provides hazeState) {
                    PortraitBottomTabBar(
                        viewModel = viewModel,
                        modifier = Modifier.align(Alignment.BottomCenter),
                        centered = true
                    )
                }
            }
        }
    }
}

/**
 * 频道 tab 的左右分屏内容：左 1/3 宫格频道（分组入口+搜索+卡片）+ 右 2/3 EPG 时间轴。
 */
@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
private fun LandscapeChannelSplitContent(viewModel: AppViewModel) {
    val channels by viewModel.channels.collectAsState()
    val currentIdx by viewModel.currentIdx.collectAsState()
    val fileLoaded by viewModel.mpv.fileLoaded.collectAsState()
    val favorites by viewModel.favorites.collectAsState()
    val selectedGroup by viewModel.selectedGroup.collectAsState()
    val listSourceTab by viewModel.listSourceTab.collectAsState()
    // 空态使用真实加载/告警状态（与 ChannelSidebar 一致），不用「列表为空」反推
    val iptvStatus by viewModel.iptvStatus.collectAsState()
    val localSourceLoading by viewModel.sourceLoading.collectAsState()
    val epgCacheVersion by viewModel.epgCacheVersion.collectAsState()
    val sources by viewModel.sources.collectAsState()
    val selectedSource by viewModel.selectedSource.collectAsState()
    val thumbnailPaths by viewModel.thumbnailPaths.collectAsState()
    val scanResults by viewModel.scanResults.collectAsState()
    val liveLatencyMap by viewModel.liveLatencyMap.collectAsState()
    val thumbnailEnabled by viewModel.thumbnailEnabled.collectAsState()
    val mediaInfoMap by viewModel.mediaInfoMap.collectAsState()
    val selectionMode by viewModel.selectionMode.collectAsState()
    val selectedChannelIndices by viewModel.selectedChannelIndices.collectAsState()
    var showClearLocalConfirm by remember { mutableStateOf(false) }
    var showBatchDeleteConfirm by remember { mutableStateOf(false) }
    var pendingDeleteIdx by remember { mutableStateOf<Int?>(null) }

    // 预加载（缩略图/EPG/媒体信息，与竖屏列表页一致）
    LaunchedEffect(channels.size) {
        if (channels.isNotEmpty()) {
            viewModel.preloadEpgForAllChannels()
            viewModel.loadThumbnailPaths()
            viewModel.loadScanResultsCache()
            viewModel.autoBackfillThumbnails(channels)
            kotlinx.coroutines.delay(3000)
            viewModel.fetchMediaInfoForChannels(channels)
        }
    }

    val latencyMap = remember(scanResults, liveLatencyMap) {
        val merged = mutableMapOf<String, Int>()
        scanResults.forEach { if (it.latency > 0) merged[it.url] = it.latency }
        liveLatencyMap.forEach { (url, lat) -> if (lat > 0) merged[url] = lat }
        merged
    }

    // 数据源过滤 + 分组 + 搜索（与竖屏 PortraitListScreen 一致）
    val filteredChannels = remember(channels, listSourceTab, selectedSource) {
        when (listSourceTab) {
            ListSourceTab.SUBSCRIPTION -> {
                val sub = channels.filter { it.source.isNotEmpty() }
                if (selectedSource.isNotEmpty()) sub.filter { it.source == selectedSource } else sub
            }
            ListSourceTab.LOCAL -> channels.filter { it.source.isEmpty() }
        }
    }
    val groupList = remember(filteredChannels) {
        val groupOrder = filteredChannels.map { it.group.ifEmpty { "未分组" } }.distinct()
        val groupCounts = filteredChannels.groupingBy { it.group.ifEmpty { "未分组" } }.eachCount()
        groupOrder.map { it to (groupCounts[it] ?: 0) }
    }
    val displayChannels = remember(filteredChannels, selectedGroup) {
        if (selectedGroup.isEmpty()) filteredChannels
        else filteredChannels.filter { it.group == selectedGroup }
    }
    // TV 遥控器初始焦点：只在「首次进入首页宫格」且当前焦点树上确实没有任何焦点时，才请求到宫格入口卡。
    // 入口卡由 ChannelThumbnailPanel 挂在"落点"上（正在播的频道；没有在播时才是首卡），
    // 因此从播放页返回首页时焦点落在正在播的那条，而不是列表顶部。
    // - 用一次性标记代替 Boolean key：频道列表从空变非空不再重新触发，避免在播放/其它区域时焦点被拽走；
    // - 600ms 内用户可能已把焦点移到别的卡片或面板，请求前先确认宫格焦点树没有焦点，有则不抢。
    val firstCardFocus = remember { androidx.compose.ui.focus.FocusRequester() }
    val initialFocusApplied = remember { mutableStateOf(false) }
    // 宫格区域是否已持有焦点（Root Row 的 onFocusChanged 同步维护），用于判断是否还需要初始抢焦点
    var gridTreeHasFocus by remember { mutableStateOf(false) }
    LaunchedEffect(displayChannels.isNotEmpty()) {
        if (displayChannels.isEmpty() || initialFocusApplied.value) return@LaunchedEffect
        kotlinx.coroutines.delay(600)
        if (gridTreeHasFocus) {
            initialFocusApplied.value = true
            return@LaunchedEffect
        }
        // SafeFocus 统一重试：单次 requestFocus 在异步加载/重组时序下会静默落空，
        // 表现为"首页进来方向键没反应"。重试次数与分屏初焦保持同一档。
        requestFocusWithRetry(firstCardFocus, attempts = 6)
        initialFocusApplied.value = true
    }

    // 焦点归零兜底：Activity 判定 DPAD 未被任何节点消费且焦点树确实为空时递增 tick，
    // 这里把焦点请求回宫格首卡（判据与分屏一致，见 FocusRecovery）。
    val homeFocusResetTick by viewModel.homeFocusResetTick.collectAsState()
    LaunchedEffect(homeFocusResetTick) {
        if (homeFocusResetTick <= 0L) return@LaunchedEffect
        requestFocusWithRetry(firstCardFocus, attempts = 8)
    }
    var searchQuery by remember { mutableStateOf("") }
    // 无触屏设备（电视/盒子切到平板模式）：搜索框默认只读，避免平台输入框吞掉方向键
    val homeCtx = androidx.compose.ui.platform.LocalContext.current
    val homeRemoteOnly = remember(homeCtx) {
        !homeCtx.packageManager.hasSystemFeature(android.content.pm.PackageManager.FEATURE_TOUCHSCREEN)
    }
    var searchTyping by remember { mutableStateOf(false) }
    val searchedChannels = remember(displayChannels, searchQuery) {
        if (searchQuery.isBlank()) displayChannels
        else displayChannels.filter { it.name.contains(searchQuery.trim(), ignoreCase = true) }
    }
    // 频道→原始下标映射，供多选“全选”换算删除索引
    val channelIndexMap = remember(channels) {
        HashMap<com.iptv.scanner.editor.pro.data.IptvChannel, Int>(channels.size * 2).apply {
            channels.forEachIndexed { index, ch -> if (!containsKey(ch)) put(ch, index) }
        }
    }

    // 底栏「频道」TAB 的 UP 落点：按当前渲染形态注册内容区焦点入口。
    // 空态与宫格互斥渲染：宫格存在时指向首卡，空态带按钮时指向主按钮，
    // 两者都没有时不注册（交给几何搜索），避免入口指向已被移除的宫格首卡。
    val emptyActionFocus = remember { androidx.compose.ui.focus.FocusRequester() }
    // 搜索框的横向出口：只读搜索框会把 LEFT/RIGHT 吞在输入框里（横向没有几何候选），
    // 遥控器进去以后只能靠 BACK。给它一个明确的「上层入口」——顶栏分组胶囊。
    val headerFocus = remember { androidx.compose.ui.focus.FocusRequester() }
    val emptyLoading = iptvStatus?.sourceLoading == true || localSourceLoading
    val emptyHasActions = searchedChannels.isEmpty() && searchQuery.isBlank() && !emptyLoading &&
        (iptvStatus?.sourceWarning.orEmpty().isNotBlank() || listSourceTab == ListSourceTab.SUBSCRIPTION)
    DisposableEffect(searchedChannels.isEmpty(), emptyHasActions) {
        val entry = when {
            searchedChannels.isNotEmpty() -> firstCardFocus
            emptyHasActions -> emptyActionFocus
            else -> null
        }
        if (entry != null) {
            HomeContentFocusEntry.register(PortraitTab.CHANNELS, entry)
            onDispose { HomeContentFocusEntry.unregister(PortraitTab.CHANNELS, entry) }
        } else {
            onDispose { }
        }
    }

    // onFocusChanged 只用于判断宫格区域是否已有焦点：用户在 600ms 内移走焦点时不再强行拽回第一张卡
    Row(
        modifier = Modifier
            .fillMaxSize()
            .onFocusChanged {
                gridTreeHasFocus = it.hasFocus
                // 同步给 Activity：DPAD 兜底需要区分"焦点树为空"与"边缘无候选"
                viewModel.homeGridTreeHasFocus = it.hasFocus
            }
    ) {
        // ==================== 左列（约1/3）：宫格频道 ====================
        Column(
            modifier = Modifier
                .weight(0.34f)
                .fillMaxHeight()
                .padding(start = 8.dp, top = 4.dp, bottom = 4.dp)
        ) {
            // 头部：分组入口 + 源切换 + 刷新（玻璃胶囊，图1左上角样式）
            var showGroupSheet by remember { mutableStateOf(false) }
            var showSourceSheet by remember { mutableStateOf(false) }
            // 批量选择时顶栏整条换成「退出 / 当前列表名 / 操作 N 项 / 全选」
            if (selectionMode) {
                ChannelSelectionTopBar(
                    listName = if (listSourceTab == ListSourceTab.LOCAL) "本地频道" else "全部频道",
                    selectedCount = selectedChannelIndices.size,
                    totalCount = searchedChannels.size,
                    onExit = { viewModel.exitSelection() },
                    onSelectAll = {
                        viewModel.selectAllChannels(searchedChannels.mapNotNull { channelIndexMap[it] })
                    },
                    compact = true
                )
            } else {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 4.dp, vertical = 2.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                AptvGlassChip(cornerRadius = 14.dp) {
                    Text(
                        text = if (selectedGroup.isEmpty()) "全部频道" else selectedGroup,
                        color = tvPalette.accentText,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.Medium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier
                            // TV 遥控器焦点高亮（clickable 外层，确保收到焦点事件）；小元素用更大倍数
                            .tvFocusBorder(cornerRadius = 10, focusedScale = 1.12f)
                            .focusRequester(headerFocus)
                            .clickable { showGroupSheet = true }
                            .padding(horizontal = 10.dp, vertical = 6.dp)
                    )
                }
                Spacer(modifier = Modifier.weight(1f))
                AptvGlassChip(cornerRadius = 20.dp, modifier = Modifier.size(36.dp).tvFocusBorder(cornerRadius = 20, focusedScale = 1.18f)) {
                    IconButton(onClick = { showSourceSheet = true }, modifier = Modifier.size(36.dp)) {
                        Icon(Icons.Default.SwapHoriz, "切换订阅源", tint = tvPalette.accentGraphic, modifier = Modifier.size(18.dp))
                    }
                }
                Spacer(modifier = Modifier.width(6.dp))
                AptvGlassChip(cornerRadius = 20.dp, modifier = Modifier.size(36.dp).tvFocusBorder(cornerRadius = 20, focusedScale = 1.18f)) {
                    IconButton(onClick = { viewModel.loadChannels() }, modifier = Modifier.size(36.dp)) {
                        Icon(Icons.Default.Refresh, "刷新频道", tint = tvPalette.accentGraphic, modifier = Modifier.size(18.dp))
                    }
                }
                if (listSourceTab == ListSourceTab.LOCAL && filteredChannels.isNotEmpty()) {
                    Spacer(modifier = Modifier.width(6.dp))
                    AptvGlassChip(cornerRadius = 20.dp, modifier = Modifier.size(36.dp).tvFocusBorder(cornerRadius = 20, focusedScale = 1.18f)) {
                        IconButton(
                            onClick = {
                                if (selectionMode) viewModel.exitSelection()
                                else viewModel.enterSelection()
                            },
                            modifier = Modifier.size(36.dp)
                        ) {
                            Icon(
                                Icons.Default.CheckCircle,
                                if (selectionMode) "退出多选" else "多选删除",
                                tint = tvPalette.accentGraphic,
                                modifier = Modifier.size(18.dp)
                            )
                        }
                    }
                    Spacer(modifier = Modifier.width(6.dp))
                    AptvGlassChip(cornerRadius = 20.dp, modifier = Modifier.size(36.dp).tvFocusBorder(cornerRadius = 20, focusedScale = 1.18f)) {
                        IconButton(onClick = { showClearLocalConfirm = true }, modifier = Modifier.size(36.dp)) {
                            Icon(Icons.Default.DeleteSweep, "清空本地频道", tint = MaterialTheme.colorScheme.error, modifier = Modifier.size(18.dp))
                        }
                    }
                }
            }
            // 搜索框（玻璃底座）
            AptvGlassChip(
                cornerRadius = 10.dp,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 4.dp, vertical = 4.dp)
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 0.dp)
                ) {
                    Icon(Icons.Default.Search, null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(18.dp))
                    Spacer(modifier = Modifier.width(8.dp))
                    TextField(
                        value = searchQuery,
                        onValueChange = { searchQuery = it },
                        // 无触屏设备（电视上切平板）：搜索框默认只读，方向键交给 Compose 焦点系统；
                        // 按 OK 才进入输入态。可编辑的输入框会由平台 EditText 直接吃掉方向键，
                        // 遥控器会一直卡在搜索框里出不来。
                        readOnly = homeRemoteOnly && !searchTyping,
                        placeholder = { Text("搜索频道", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 13.sp) },
                        singleLine = true,
                        colors = TextFieldDefaults.colors(
                            focusedContainerColor = Color.Transparent,
                            unfocusedContainerColor = Color.Transparent,
                            focusedIndicatorColor = Color.Transparent,
                            unfocusedIndicatorColor = Color.Transparent,
                            cursorColor = AptvAccent
                        ),
                        textStyle = TextStyle(color = MaterialTheme.colorScheme.onSurface, fontSize = 13.sp),
                        // TV 焦点导航：搜索框内按 UP/DOWN 直接移出焦点（否则方向键被输入框吞掉，遥控器切不出来）
                        // 平板/电视上 DOWN 显式落到宫格首卡：几何搜索在输入框内会失败，
                        // 之前焦点会一直卡在搜索框，整页方向键看起来"没反应"。
                        modifier = Modifier
                            .fillMaxWidth()
                            .onFocusChanged { if (!it.isFocused) searchTyping = false }
                            // 预览键事件由外层先收到：显式 DOWN 必须先于 tvTextField 的 moveFocus(Down)，
                            // 否则焦点的几何搜索在输入框内失败，事件被吞在搜索框里出不来。
                            .onPreviewKeyEvent { e ->
                                if (e.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                                when (e.key) {
                                    Key.DirectionDown -> {
                                        kotlin.runCatching { firstCardFocus.requestFocus() }
                                        true
                                    }
                                    // 只读搜索框横向没有几何候选，LEFT/RIGHT 会被吞在输入框里。
                                    // 遥控器（无触屏）且未进入输入态时，横向也交给顶栏分组入口，
                                    // 保证「焦点进去了还能自己出来」；进入输入态后左右留给光标移动。
                                    Key.DirectionLeft, Key.DirectionRight -> {
                                        if (!homeRemoteOnly || searchTyping) return@onPreviewKeyEvent false
                                        kotlin.runCatching { headerFocus.requestFocus() }
                                        true
                                    }
                                    Key.DirectionCenter, Key.Enter -> {
                                        // 只读态按 OK 进入输入（仅无触屏设备需要）
                                        if (homeRemoteOnly) { searchTyping = true; true } else false
                                    }
                                    else -> false
                                }
                            }
                            .tvTextField()
                    )
                }
            }
            }

            // 宫格频道卡（复用竖屏缩略图宫格：2列玻璃卡）
            if (searchedChannels.isEmpty()) {
                // 统一空态：加载中 / 搜索无结果 / 订阅源告警 / 订阅为空 / 分组为空 等分支与 CTA 均由
                // ChannelEmptyState 提供；其内部自带 fillMaxSize + 居中 + 24dp 内边距，与原 Box 布局约束一致。
                ChannelEmptyState(
                    tab = if (listSourceTab == ListSourceTab.LOCAL) ChannelTab.LOCAL else ChannelTab.SUB,
                    loading = iptvStatus?.sourceLoading == true || localSourceLoading,
                    sourceWarning = iptvStatus?.sourceWarning.orEmpty(),
                    searchQuery = searchQuery,
                    groupName = selectedGroup,
                    onAddSource = { viewModel.toggleSourceManager() },
                    onRefresh = { viewModel.reloadSources() },
                    // 横屏首页首启：与竖屏频道页同一份引导入口
                    guideActions = rememberEmptyGuideActions(viewModel),
                    // 底栏 UP / 焦点回归的落点：主按钮获得焦点的入口
                    firstActionFocusRequester = if (emptyHasActions) emptyActionFocus else null
                )
            } else {
                Box(modifier = Modifier.fillMaxSize()) {
                    // 批量选择在任意页签可用；删除只对本地条目开放
                    val selecting = selectionMode
                    ChannelThumbnailPanel(
                        displayChannels = searchedChannels,
                        channels = channels,
                        currentIdx = currentIdx,
                        fileLoaded = fileLoaded,
                        favorites = favorites,
                        thumbnailPaths = thumbnailPaths,
                        thumbnailEnabled = thumbnailEnabled,
                        viewModel = viewModel,
                        showDelete = listSourceTab == ListSourceTab.LOCAL,
                        onDelete = { idx -> pendingDeleteIdx = idx },
                        selectionMode = selecting,
                        selectedIndices = selectedChannelIndices,
                        onToggleSelect = { idx -> viewModel.toggleSelection(idx) },
                        onLongPress = { idx -> viewModel.openChannelMenu(idx) },
                        latencyMap = latencyMap,
                        groupList = groupList,
                        mediaInfoMap = mediaInfoMap,
                        // 横屏 TAB 悬浮于内容之上，底部预留让最后一张卡可滚出遮挡区
                        bottomContentPadding = if (selecting) 120.dp else 64.dp,
                        // TV 遥控器：首页组合后把初始焦点请求到宫格落点卡（正在播的那条），
                        // 方向键即可直接在卡片间导航（否则首焦点会落到顶栏按钮上）
                        firstCardFocusRequester = firstCardFocus
                    )
                    if (selecting) {
                        ChannelSelectionActionBar(
                            selectedCount = selectedChannelIndices.size,
                            canDelete = listSourceTab == ListSourceTab.LOCAL,
                            onFavorite = { viewModel.setFavoriteBulk(selectedChannelIndices, true) },
                            onUnfavorite = { viewModel.setFavoriteBulk(selectedChannelIndices, false) },
                            onRefreshThumbnails = {
                                viewModel.refreshChannelThumbnails(
                                    selectedChannelIndices.mapNotNull { channels.getOrNull(it) }
                                )
                            },
                            onDelete = {
                                if (selectedChannelIndices.isNotEmpty()) showBatchDeleteConfirm = true
                            },
                            modifier = Modifier
                                .align(Alignment.BottomCenter)
                                .padding(horizontal = 12.dp, vertical = 8.dp)
                        )
                    }
                }
            }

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

            // 分组选择弹窗（与竖屏同款静态玻璃底部弹窗）
            if (showGroupSheet) {
                val sheetState = rememberModalBottomSheetState()
                ModalBottomSheet(
                    onDismissRequest = { showGroupSheet = false },
                    sheetState = sheetState,
                    containerColor = Color.Transparent
                ) {
                    com.iptv.scanner.editor.pro.ui.theme.LiquidGlassSurface(
                        enabled = LocalLiquidGlass.current && com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported(),
                        cornerRadius = 28.dp,
                        staticGlass = true,
                        fallbackColor = MaterialTheme.colorScheme.surface,
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(28.dp))
                            .background(com.iptv.scanner.editor.pro.ui.theme.glassPanelScrim(0.78f))
                    ) {
                        androidx.compose.foundation.lazy.LazyColumn(
                            modifier = Modifier.fillMaxWidth().padding(bottom = 24.dp),
                            horizontalAlignment = Alignment.CenterHorizontally
                        ) {
                            item {
                                Text(
                                    "选择分组",
                                    fontSize = 16.sp,
                                    fontWeight = FontWeight.SemiBold,
                                    color = MaterialTheme.colorScheme.onSurface,
                                    modifier = Modifier.padding(vertical = 8.dp)
                                )
                            }
                            item {
                                Surface(
                                    color = if (selectedGroup.isEmpty()) AptvAccent.copy(alpha = 0.12f) else Color.Transparent,
                                    shape = RoundedCornerShape(8.dp),
                                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 2.dp).clickable {
                                        viewModel.setSelectedGroup("")
                                        showGroupSheet = false
                                    }
                                ) {
                                    Row(modifier = Modifier.padding(horizontal = 16.dp, vertical = 12.dp).fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                        Text("全部频道", fontSize = 15.sp, color = MaterialTheme.colorScheme.onSurface)
                                        Text("${filteredChannels.size}", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    }
                                }
                            }
                            items(groupList) { (group, count) ->
                                Surface(
                                    color = if (selectedGroup == group) AptvAccent.copy(alpha = 0.12f) else Color.Transparent,
                                    shape = RoundedCornerShape(8.dp),
                                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 2.dp).clickable {
                                        viewModel.setSelectedGroup(group)
                                        showGroupSheet = false
                                    }
                                ) {
                                    Row(modifier = Modifier.padding(horizontal = 16.dp, vertical = 12.dp).fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                        Text(group, fontSize = 15.sp, color = MaterialTheme.colorScheme.onSurface, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                                        Text("$count", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // 订阅源切换弹窗
            if (showSourceSheet) {
                val sourceSheetState = rememberModalBottomSheetState()
                val sourceChannelCounts = remember(channels, sources) {
                    sources.associate { src -> src.url to channels.count { it.source == src.url } }
                }
                ModalBottomSheet(
                    onDismissRequest = { showSourceSheet = false },
                    sheetState = sourceSheetState,
                    containerColor = Color.Transparent
                ) {
                    com.iptv.scanner.editor.pro.ui.theme.LiquidGlassSurface(
                        enabled = LocalLiquidGlass.current && com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported(),
                        cornerRadius = 28.dp,
                        staticGlass = true,
                        fallbackColor = MaterialTheme.colorScheme.surface,
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(28.dp))
                            .background(com.iptv.scanner.editor.pro.ui.theme.glassPanelScrim(0.78f))
                    ) {
                        androidx.compose.foundation.lazy.LazyColumn(
                            modifier = Modifier.fillMaxWidth().padding(bottom = 24.dp),
                            horizontalAlignment = Alignment.CenterHorizontally
                        ) {
                            item {
                                Text(
                                    "切换源",
                                    fontSize = 16.sp,
                                    fontWeight = FontWeight.SemiBold,
                                    color = MaterialTheme.colorScheme.onSurface,
                                    modifier = Modifier.padding(vertical = 8.dp)
                                )
                            }
                            item {
                                Surface(
                                    color = if (selectedSource.isEmpty() && listSourceTab == ListSourceTab.SUBSCRIPTION) AptvAccent.copy(alpha = 0.12f) else Color.Transparent,
                                    shape = RoundedCornerShape(8.dp),
                                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 2.dp).clickable {
                                        viewModel.setListSourceTab(ListSourceTab.SUBSCRIPTION)
                                        viewModel.setSelectedSource("")
                                        showSourceSheet = false
                                    }
                                ) {
                                    Column(modifier = Modifier.padding(horizontal = 16.dp, vertical = 10.dp).fillMaxWidth()) {
                                        Text("全部订阅", fontSize = 15.sp, color = MaterialTheme.colorScheme.onSurface)
                                        Text("${channels.count { it.source.isNotEmpty() }} 个频道", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    }
                                }
                            }
                            item {
                                Surface(
                                    color = if (listSourceTab == ListSourceTab.LOCAL) AptvAccent.copy(alpha = 0.12f) else Color.Transparent,
                                    shape = RoundedCornerShape(8.dp),
                                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 2.dp).clickable {
                                        viewModel.setListSourceTab(ListSourceTab.LOCAL)
                                        showSourceSheet = false
                                    }
                                ) {
                                    Column(modifier = Modifier.padding(horizontal = 16.dp, vertical = 10.dp).fillMaxWidth()) {
                                        Text("本地频道", fontSize = 15.sp, color = MaterialTheme.colorScheme.onSurface)
                                        Text("${channels.count { it.source.isEmpty() }} 个频道", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    }
                                }
                            }
                            items(sources) { src ->
                                val name = src.name.ifEmpty { src.url.substringAfterLast("/").take(30) }
                                val count = sourceChannelCounts[src.url] ?: 0
                                Surface(
                                    color = if (selectedSource == src.url && listSourceTab == ListSourceTab.SUBSCRIPTION) AptvAccent.copy(alpha = 0.12f) else Color.Transparent,
                                    shape = RoundedCornerShape(8.dp),
                                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 2.dp).clickable {
                                        viewModel.setListSourceTab(ListSourceTab.SUBSCRIPTION)
                                        viewModel.setSelectedSource(src.url)
                                        showSourceSheet = false
                                    }
                                ) {
                                    Column(modifier = Modifier.padding(horizontal = 16.dp, vertical = 10.dp).fillMaxWidth()) {
                                        Text(name, fontSize = 15.sp, color = MaterialTheme.colorScheme.onSurface, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                        Text("$count 个频道", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // ==================== 右列（约2/3）：EPG 时间轴 ====================
        Column(
            modifier = Modifier
                .weight(0.66f)
                .fillMaxHeight()
                .padding(start = 4.dp, end = 8.dp, top = 4.dp, bottom = 68.dp)
        ) {
            // 首次组合自动加载：竖屏流程由 toggleEpgTimelinePanel 触发首次加载，
            // 横屏首页为直接嵌入面板，不走 toggle，需在此自行触发。
            // 冷启动时频道列表晚于首页组合到达，原先「固定延迟 300ms + 只跑一次」在频道
            // 还没加载时就把状态写成「无频道数据」，之后没人再触发，时间线永久空白。
            // 改为跟随频道数量重试：频道到齐且行骨架仍为空时再建一次骨架。
            val channels by viewModel.channels.collectAsState()
            LaunchedEffect(channels.size) {
                if (channels.isNotEmpty() && viewModel.epgTimelineRows.value.isEmpty()) {
                    viewModel.loadEpgTimeline()
                }
            }
            EpgTimelinePanel(viewModel = viewModel, glassContainer = true)
        }
    }
}

/**
 * 收藏/配置/工具/设置 tab 的统一左右分屏骨架：
 * 左 1/3 放原竖屏页面内容（窄列自适应），右 2/3 放信息面板。
 * 右列底部预留悬浮 TAB 高度，避免最后一行被遮挡。
 */
@Composable
private fun LandscapeSplitScaffold(
    right: @Composable () -> Unit,
    left: @Composable () -> Unit
) {
    Row(modifier = Modifier.fillMaxSize()) {
        Column(
            modifier = Modifier
                .weight(0.34f)
                .fillMaxHeight()
                .padding(start = 8.dp, top = 4.dp, bottom = 4.dp)
        ) {
            left()
        }
        Column(
            modifier = Modifier
                .weight(0.66f)
                .fillMaxHeight()
                .padding(start = 4.dp, end = 8.dp, top = 4.dp, bottom = 68.dp)
        ) {
            right()
        }
    }
}

/**
 * 分屏右栏顶部的配置入口：添加订阅源 / 添加 EPG 源。
 *
 * 分屏骨架把配置页原样放进左 1/3 窄列，这两行在「本地 / 订阅源 / EPG 源」三组之后，
 * 窄列里要滚到页面最底才看得到，等于没有入口。这里在右栏顶部给两条常驻入口，
 * 点击走已有的添加流程（订阅源管理页对应页签的添加行；订阅源仍是同一张三段式全屏表单），
 * 不另起一套表单。
 */
@Composable
private fun LandscapeConfigAddEntries(viewModel: AppViewModel) {
    AptvGroupCard(modifier = Modifier.padding(top = 4.dp, bottom = 2.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 6.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            ConfigAddEntry(
                label = "添加订阅源",
                modifier = Modifier.weight(1f),
                onClick = {
                    // 管理页的页签是持久状态，入口按自己的类型显式切一次
                    viewModel.setSourceTab(SourceTab.PLAYLIST)
                    viewModel.openSourceManagerForAdd()
                }
            )
            ConfigAddEntry(
                label = "添加 EPG 源",
                modifier = Modifier.weight(1f),
                onClick = {
                    viewModel.setSourceTab(SourceTab.EPG)
                    viewModel.openSourceManagerForAdd()
                }
            )
        }
    }
}

/** 分屏配置入口的单条胶囊行：与分组卡片同一套焦点框、图标与主色文字 */
@Composable
private fun ConfigAddEntry(
    label: String,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    Row(
        modifier = modifier
            .heightIn(min = 34.dp)
            .tvFocusBorder(cornerRadius = 12)
            .clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(
            Icons.Default.Add,
            contentDescription = null,
            tint = tvPalette.accentGraphic,
            modifier = Modifier.size(16.dp)
        )
        Spacer(modifier = Modifier.width(6.dp))
        Text(
            text = label,
            color = tvPalette.accentText,
            fontSize = 13.sp,
            fontWeight = FontWeight.Medium,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

/**
 * 工具/设置 tab 的右侧信息面板：系统概览（统计宫格 + 当前播放）。
 * 与竖屏工具页同款玻璃卡片风格（AptvGroupCard）。
 */
@Composable
private fun LandscapeSystemOverviewPanel(viewModel: AppViewModel) {
    val channels by viewModel.channels.collectAsState()
    val sources by viewModel.sources.collectAsState()
    val epgSources by viewModel.epgSources.collectAsState()
    val favorites by viewModel.favorites.collectAsState()
    val currentCh by viewModel.currentChannel.collectAsState()
    val currentEpgList by viewModel.currentEpg.collectAsState()
    val currentIdxOverview by viewModel.currentIdx.collectAsState()
    val currentEpgProgram = remember(currentEpgList, currentIdxOverview) {
        viewModel.getCachedCurrentProgram(currentIdxOverview)
    }
    val groupCount = remember(channels) {
        channels.map { it.group.ifEmpty { "未分组" } }.distinct().size
    }
    // 同名多路流补分辨率后缀，与频道列表口径一致
    val overviewDupNames = remember(channels) { duplicateChannelNames(channels) }

    // ==================== 运行日志（app.log 尾部，5 秒自动刷新） ====================
    val context = androidx.compose.ui.platform.LocalContext.current
    val appLogFile = remember(context) {
        // 与 Python 端目录解析一致：共享目录/私有目录的 logs/app.log，
        // 保留旧版 ISEP 路径作为只读兜底（未迁移成功时仍能看到历史日志）
        listOf(
            com.iptv.scanner.editor.pro.data.AppStorage.logFile(context),
            java.io.File("/sdcard/ISEP/app.log"),
            context.getExternalFilesDir(null)?.let { java.io.File(it, "ISEP/app.log") },
            java.io.File(context.filesDir, "ISEP/app.log")
        ).firstOrNull { it != null && it.exists() }
    }
    var logTick by remember { mutableStateOf(0) }
    var logText by remember { mutableStateOf("正在加载日志...") }
    // 日志等级只做“应用内查看”的显示过滤：app.log 始终写入全部等级
    val logLevel by viewModel.logLevel.collectAsState()
    LaunchedEffect(logTick, logLevel) {
        while (true) {
            // readLogTail 最多读 32KB，必须离开主线程，避免日志页每 5 秒卡顿一次
            logText = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                readLogTail(appLogFile, minLevel = logLevel)
            }
            kotlinx.coroutines.delay(5000)
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(2.dp)
    ) {
        Text(
            text = "系统概览",
            color = MaterialTheme.colorScheme.onBackground,
            fontSize = 20.sp,
            fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(start = 12.dp, top = 2.dp, bottom = 4.dp)
        )

        // 统计 2x2 宫格
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(2.dp)
        ) {
            Box(modifier = Modifier.weight(1f)) { OverviewStatCard("频道总数", "${channels.size}") }
            Box(modifier = Modifier.weight(1f)) { OverviewStatCard("分组数", "$groupCount") }
        }
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(2.dp)
        ) {
            Box(modifier = Modifier.weight(1f)) { OverviewStatCard("收藏频道", "${favorites.size}") }
            Box(modifier = Modifier.weight(1f)) { OverviewStatCard("订阅源", "${sources.size}") }
        }

        Spacer(modifier = Modifier.height(6.dp))

        // 当前播放卡
        AptvGroupCard {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 12.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Box(
                    modifier = Modifier
                        .size(36.dp)
                        .clip(RoundedCornerShape(9.dp))
                        .background(tvPalette.accentFill),
                    contentAlignment = Alignment.Center
                ) {
                    Icon(
                        Icons.Filled.PlayArrow,
                        contentDescription = null,
                        tint = tvPalette.accentOn,
                        modifier = Modifier.size(19.dp)
                    )
                }
                Spacer(modifier = Modifier.width(14.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "正在播放",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 11.sp
                    )
                    Text(
                        text = currentCh?.let { channelDisplayName(it, overviewDupNames) }
                            ?: "未在播放",
                        color = MaterialTheme.colorScheme.onSurface,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.Medium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    if (currentEpgProgram != null) {
                        Text(
                            text = currentEpgProgram.title,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            fontSize = 11.sp,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                }
            }
        }

        // ==================== 订阅源状态 ====================
        if (sources.isNotEmpty()) {
            AptvSectionHeader("订阅源状态")
            AptvGroupCard {
                Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp)) {
                    sources.forEachIndexed { i, src ->
                        Row(
                            modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            // 启停状态点：绿=启用 灰=停用
                            Box(
                                modifier = Modifier
                                    .size(8.dp)
                                    .clip(androidx.compose.foundation.shape.CircleShape)
                                    .background(
                                        if (src.enabled) tvPalette.success
                                        else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.45f)
                                    )
                            )
                            Spacer(modifier = Modifier.width(10.dp))
                            Text(
                                text = src.name.ifEmpty { "订阅源 ${i + 1}" },
                                color = MaterialTheme.colorScheme.onSurface,
                                fontSize = 13.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f)
                            )
                            Text(
                                text = if (src.enabled) "启用中" else "已停用",
                                color = if (src.enabled) tvPalette.success
                                        else MaterialTheme.colorScheme.onSurfaceVariant,
                                fontSize = 11.sp
                            )
                        }
                        if (i != sources.lastIndex) {
                            HorizontalDivider(
                                color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.12f),
                                thickness = 0.5.dp
                            )
                        }
                    }
                }
            }
        }

        // EPG 源
        if (epgSources.isNotEmpty()) {
            AptvSectionHeader("EPG 源")
            AptvGroupCard {
                Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp)) {
                    epgSources.forEachIndexed { i, src ->
                        Row(
                            modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(8.dp)
                                    .clip(androidx.compose.foundation.shape.CircleShape)
                                    .background(Color(0xFF8CFFDA).copy(alpha = 0.85f))
                            )
                            Spacer(modifier = Modifier.width(10.dp))
                            Text(
                                text = src.name.ifEmpty { "EPG 源 ${i + 1}" },
                                color = MaterialTheme.colorScheme.onSurface,
                                fontSize = 13.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f)
                            )
                            Text(
                                text = "当前频道 ${currentEpgList.size} 节目",
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                fontSize = 11.sp
                            )
                        }
                        if (i != epgSources.lastIndex) {
                            HorizontalDivider(
                                color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.12f),
                                thickness = 0.5.dp
                            )
                        }
                    }
                }
            }
        }

        // ==================== 运行日志 ====================
        AptvSectionHeader("运行日志")
        AptvGroupCard {
            Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        text = "app.log 尾部 · 每 5 秒自动刷新 · 显示 ${logLevelLabel(logLevel)} 及以上",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 11.sp,
                        modifier = Modifier.weight(1f)
                    )
                    IconButton(onClick = { logTick++ }, modifier = Modifier.size(28.dp)) {
                        Icon(
                            Icons.Default.Refresh,
                            contentDescription = "刷新日志",
                            tint = tvPalette.accentGraphic,
                            modifier = Modifier.size(16.dp)
                        )
                    }
                }
                Text(
                    text = logText,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 10.sp,
                    lineHeight = 14.sp,
                    fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace,
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(max = 280.dp)
                        .verticalScroll(rememberScrollState())
                )
            }
        }
    }
}

/** 读取日志文件尾部（最多 32KB / 200 行），按显示级别过滤；文件不存在或读取失败返回提示文本 */
private fun readLogTail(
    file: java.io.File?,
    maxBytes: Int = 32 * 1024,
    maxLines: Int = 200,
    minLevel: String = "debug",
): String {
    if (file == null || !file.exists()) return "暂无日志（app.log 尚未生成）"
    return try {
        val raf = java.io.RandomAccessFile(file, "r")
        val len = raf.length()
        val start = (len - maxBytes).coerceAtLeast(0)
        raf.seek(start)
        val buf = ByteArray((len - start).toInt())
        raf.readFully(buf)
        raf.close()
        val text = String(buf, Charsets.UTF_8)
        val lines = text.lines()
        // 从文件中部截断时丢弃可能不完整的首行
        val body = if (start > 0 && lines.isNotEmpty()) lines.drop(1) else lines
        val filtered = filterLogByLevel(body, minLevel)
        val tail = filtered.takeLast(maxLines)
        if (tail.isEmpty()) "暂无日志" else tail.joinToString("\n")
    } catch (e: Exception) {
        "读取日志失败: ${e.message}"
    }
}

/** 日志等级序号：debug=0, info=1, warn=2, error=3；无法识别的行返回 -1（始终保留） */
private fun logLevelRank(level: String): Int = when (level.lowercase()) {
    "debug", "trace", "verbose" -> 0
    "info" -> 1
    "warn", "warning" -> 2
    "error", "critical", "fatal" -> 3
    else -> -1
}

private fun logLevelLabel(level: String): String = when (level.lowercase()) {
    "debug" -> "调试"
    "warn" -> "警告"
    "error" -> "错误"
    else -> "信息"
}

/** 从 app.log 的一行里提取等级序号；没有等级标记（堆栈续行）返回 -1 */
private fun logLineRank(line: String): Int = when {
    line.contains(" - CRITICAL - ") -> 4
    line.contains(" - ERROR - ") -> 3
    line.contains(" - WARNING - ") -> 2
    line.contains(" - INFO - ") -> 1
    line.contains(" - DEBUG - ") -> 0
    else -> -1
}

/**
 * 按显示级别过滤日志行。
 *
 * app.log 的格式是 `时间 - logger - LEVEL - 内容`；多行异常栈的续行没有等级
 * 标记，必须跟随上一条记录保留，否则过滤后只剩孤立的堆栈片段。
 */
private fun filterLogByLevel(lines: List<String>, minLevel: String): List<String> {
    val minRank = logLevelRank(minLevel).coerceAtLeast(0)
    val out = ArrayList<String>(lines.size)
    var keepContinuation = true
    for (line in lines) {
        val rank = logLineRank(line)
        if (rank < 0) {
            // 续行（堆栈等）跟随上一条日志；文件开头的无等级行默认保留
            if (keepContinuation) out.add(line)
        } else {
            keepContinuation = rank >= minRank
            if (keepContinuation) out.add(line)
        }
    }
    return out
}

/** 系统概览统计卡：数值 + 标签 */
@Composable
private fun OverviewStatCard(label: String, value: String) {
    AptvGroupCard {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 14.dp)
        ) {
            Text(
                text = value,
                color = tvPalette.accentText,
                fontSize = 22.sp,
                fontWeight = FontWeight.Bold
            )
            Spacer(modifier = Modifier.height(2.dp))
            Text(
                text = label,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 12.sp
            )
        }
    }
}

// -----------------------------------------------------------------
// 分屏详情路由（master-detail）
// -----------------------------------------------------------------

/**
 * 分屏详情宿主内渲染标记：面板据此省去整块玻璃底座（让 SettingsGroup 分组卡片直接呈现），
 * 二级工具项点击时路由到第三列（splitDetailPush）而非弹窗。
 */
internal val LocalSplitDetailEmbedded = androidx.compose.runtime.compositionLocalOf { false }

/**
 * 横屏分屏详情路由（栈结构）：设置/工具页点击左侧项 → 子面板内容渲染到右侧详情区，
 * 而不是弹中央 Dialog；竖屏仍走 PortraitPanelDialog 弹窗。
 * 二级入口（面板内工具项）push 到栈顶 → 宿主渲染三列（左列表 + 中一级面板 + 右子面板）。
 * 关闭时机：BACK（逐级 pop）/ 切 tab（homeTab effect 清栈）/
 * 面板内 X（open 流变 false，SplitDetailHost 联动移除该级及其后条目）。
 */
internal object LandscapeSplitDetail {
    class Entry(
        val panel: @Composable () -> Unit,
        /** 关联的 open 状态流（面板内 X → toggle → false → 宿主联动移除）；无则仅 BACK 关闭 */
        val openFlow: kotlinx.coroutines.flow.StateFlow<Boolean>?,
        /**
         * 该级被 BACK / 切 tab 关闭时同步收起对应的面板开关（幂等：已经关闭时不动作）。
         * 缺了它，BACK 只把条目弹出栈、面板开关仍是 true，anyPanelOpen 恒真：
         * 底栏不再抢焦点、OK 也不再开侧栏，下一次 BACK 还要先关一个看不见的面板。
         */
        val close: (() -> Unit)? = null
    )
    val stack = androidx.compose.runtime.mutableStateListOf<Entry>()

    fun push(
        panel: @Composable () -> Unit,
        openFlow: kotlinx.coroutines.flow.StateFlow<Boolean>?,
        close: (() -> Unit)? = null
    ) {
        stack.add(Entry(panel, openFlow, close))
    }

    /** 弹出栈顶（BACK 返回上一级） */
    fun pop() {
        if (stack.isNotEmpty()) stack.removeAt(stack.lastIndex).close?.invoke()
    }

    /** 移除指定索引及其后的所有条目（面板 X 关闭联动） */
    fun removeFrom(index: Int) {
        while (stack.size > index) stack.removeAt(stack.lastIndex).close?.invoke()
    }

    fun clear() {
        while (stack.isNotEmpty()) stack.removeAt(stack.lastIndex).close?.invoke()
    }
}

/**
 * 面板入口点击分流（一级入口）：横屏（真实横屏布局的首页）→ 清栈后压入右侧详情路由
 * （并确保 open=true，使面板内 X 的 toggle 能正确翻转为关闭）；竖屏/伪横屏 → 原弹窗 toggle。
 */
internal fun splitDetailOrToggle(
    isLandscape: Boolean,
    openFlow: kotlinx.coroutines.flow.StateFlow<Boolean>,
    panel: @Composable () -> Unit,
    toggle: () -> Unit
) {
    if (!isLandscape) {
        toggle()
        return
    }
    LandscapeSplitDetail.clear()
    // close 用幂等写法：只有当前确实为打开态时才 toggle，宿主联动的重复关闭不会把它又打开
    LandscapeSplitDetail.push(panel, openFlow) { if (openFlow.value) toggle() }
    if (!openFlow.value) toggle()
}

/**
 * 面板内二级入口（三列展开）：不清栈，把子面板压入第三列。
 * 子面板 open 流当前为 false 时先调 ensureOpen 置 true，保证 X 关闭联动正确。
 */
internal fun splitDetailPush(
    openFlow: kotlinx.coroutines.flow.StateFlow<Boolean>,
    panel: @Composable () -> Unit,
    ensureOpen: () -> Unit
) {
    LandscapeSplitDetail.push(panel, openFlow)
    if (!openFlow.value) ensureOpen()
}

/**
 * 设置/工具页右侧详情宿主：栈空显示系统概览；
 * 1 级详情渲染单列；≥2 级渲染三列（中列 = 前一级面板，右列 = 最后压入的子面板）。
 * 面板内 X 关闭（open→false）时自动移除该级及其后条目，回落概览。
 */
@Composable
private fun SplitDetailHost(viewModel: AppViewModel) {
    val stack = LandscapeSplitDetail.stack
    // open 联动：任一级面板内 X 关闭（open→false）→ 移除该级及其后的所有条目
    stack.forEachIndexed { idx, entry ->
        val flow = entry.openFlow ?: return@forEachIndexed
        val open by flow.collectAsState()
        androidx.compose.runtime.LaunchedEffect(open, idx, stack.size) {
            if (!open) LandscapeSplitDetail.removeFrom(idx)
        }
    }
    if (stack.isEmpty()) {
        LandscapeSystemOverviewPanel(viewModel = viewModel)
        return
    }
    // 不包整块玻璃底座：面板内 SettingsGroup 在 APTV 作用域下已自动分组卡片化，
    // 整块玻璃会把卡片底衬盖平（观感 = 一大块板），此处透出画布让分组卡片「一块一块」呈现
    androidx.compose.runtime.CompositionLocalProvider(LocalSplitDetailEmbedded provides true) {
        if (stack.size == 1) {
            Box(modifier = Modifier.fillMaxSize()) { stack[0].panel() }
        } else {
            // 三列：中列 = 前一级面板（点击二级项的面板），右列 = 最后压入的子面板
            Row(modifier = Modifier.fillMaxSize()) {
                Box(modifier = Modifier.weight(0.46f).fillMaxHeight()) {
                    stack[stack.size - 2].panel()
                }
                Spacer(modifier = Modifier.width(10.dp))
                Box(modifier = Modifier.weight(0.54f).fillMaxHeight()) {
                    stack.last().panel()
                }
            }
        }
    }
}
