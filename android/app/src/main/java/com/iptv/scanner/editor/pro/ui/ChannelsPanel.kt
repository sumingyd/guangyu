package com.iptv.scanner.editor.pro.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.ExperimentalFoundationApi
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.runtime.collectAsState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.RadioButtonUnchecked
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Divider
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.data.IptvChannel
import com.iptv.scanner.editor.pro.player.ProgressHelper
import com.iptv.scanner.editor.pro.ui.ChannelTab
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder

/**
 * 频道列表面板：4 个 tab + 搜索 + 分组过滤 + LazyColumn。
 *
 * 与 PC 端 panelChannels 对齐：
 * - 4 个 tab：订阅/本地/收藏/历史
 * - 搜索框：输入即过滤（name/group 包含关键字）
 * - 分组过滤器（仅 SUB/LOCAL tab 显示）
 * - 列表项：圆点 + 名称 + 分组 meta + 当前播放高亮
 * - 点击列表项 → playChannel(idx)
 *
 * 布局：右侧抽屉（380dp 宽），双列（左分组 + 右频道）。
 * TV 模式也可从统一面板菜单进入此面板（DPAD 焦点导航）。
 */
@Composable
fun ChannelsPanel(viewModel: AppViewModel, inline: Boolean = false, compact: Boolean = false, noSearch: Boolean = false) {
    val tab by viewModel.channelsTab.collectAsState()
    val searchQuery by viewModel.searchQuery.collectAsState()
    val selectedGroup by viewModel.selectedGroup.collectAsState()
    val allGroups by viewModel.groups.collectAsState()
    val channels by viewModel.channels.collectAsState()
    val currentIdx by viewModel.currentIdx.collectAsState()
    val favorites by viewModel.favorites.collectAsState()
    val history by viewModel.history.collectAsState()
    val selectionMode by viewModel.selectionMode.collectAsState()
    val selectedChannelIndices by viewModel.selectedChannelIndices.collectAsState()
    var showClearLocalConfirm by remember { mutableStateOf(false) }
    var showBatchDeleteConfirm by remember { mutableStateOf(false) }
    var pendingDeleteIdx by remember { mutableStateOf<Int?>(null) }

    // 订阅源加载态：服务端状态 + 本地重载标志，任一为真即视为加载中
    val iptvStatus by viewModel.iptvStatus.collectAsState()
    val localSourceLoading by viewModel.sourceLoading.collectAsState()
    // 已失效的本地条目（文件被删 / 授权被撤销）：列表里直接标出来，避免点进去才发现
    val invalidLocalMedia by viewModel.localMediaInvalid.collectAsState()
    // 探针健康结论：频道行右侧的健康角标直接消费它
    val probeHealthMap by viewModel.probeHealth.collectAsState()

    val closeFocusRequester = remember { FocusRequester() }
    LaunchedEffect(Unit) {
        kotlinx.coroutines.delay(50)
        kotlin.runCatching { closeFocusRequester.requestFocus() }
    }

    // 搜索框与频道列表之间的焦点桥：
    // 电视端搜索框一旦聚焦就弹软键盘，而软键盘窗口会抢走方向键（按 下/右 焦点跑到键盘格栅里），
    // 所以 TV 上搜索框默认只读（不弹键盘）：方向键正常在面板内导航，
    // 需要输入时按 OK 才切成可编辑并唤出键盘；列表按 BACK 把焦点交回搜索框。
    val searchFocusRequester = remember { FocusRequester() }
    var listFocusSignal by remember { mutableStateOf(0) }
    val focusManager = LocalFocusManager.current
    val keyboardController = LocalSoftwareKeyboardController.current
    val uiMode by viewModel.uiMode.collectAsState()
    // 仅 TV 且用户按过 OK 时才允许输入，避免聚焦即弹键盘
    var searchTyping by remember { mutableStateOf(false) }

    // 批量选择状态跨页签保留：切页签不强制退出（顶栏有「退出」，返回键也先退批量）

    // 根据 tab 过滤分组（与 TvUnifiedPanel 对齐）：
    // - LOCAL tab：只显示本地频道的分组，避免显示订阅分组误导用户
    // - SUB tab：显示所有分组
    val groups = remember(allGroups, channels, tab) {
        if (tab == ChannelTab.LOCAL) {
            channels
                .filter { it.source.isEmpty() || ProgressHelper.isLocalFile(it.url) }
                .map { it.group }
                .filter { it.isNotEmpty() }
                .distinct()
        } else {
            allGroups
        }
    }

    val showGroups = (tab == ChannelTab.SUB || tab == ChannelTab.LOCAL) && groups.isNotEmpty()

    val filteredChannels = remember(tab, searchQuery, selectedGroup, channels, favorites, history) {
        viewModel.getFilteredChannels()
    }

    // compact 模式：横屏抽屉，宽度 1/4，无标题无搜索
    // inline 模式：竖屏内联，填满父容器，无标题有搜索
    // 默认模式：全屏抽屉，有标题有搜索
    val surfaceModifier = when {
        compact -> Modifier
            .fillMaxHeight()
            .fillMaxWidth(0.25f)
        inline -> Modifier.fillMaxSize()
        else -> Modifier
            .fillMaxHeight()
            .fillMaxWidth(0.92f)
            .widthIn(max = 380.dp)
    }

    Surface(
        color = MaterialTheme.colorScheme.surface,
        modifier = surfaceModifier
    ) {
        Column(modifier = Modifier.fillMaxSize().then(if (inline || compact) Modifier else Modifier.systemBarsPadding())) {
            // -----------------------------------------------------------------
            // 标题栏：compact 和 inline 模式不显示标题
            // -----------------------------------------------------------------
            if (!inline && !compact) {
                PanelHeader(
                    title = "频道列表",
                    subtitle = "${channels.size} 个频道",
                    onClose = { viewModel.toggleChannelsPanel() },
                    closeFocusRequester = closeFocusRequester
                )
            }

            // -----------------------------------------------------------------
            // 5 个 Tab
            // -----------------------------------------------------------------
            ChannelTabsRow(
                currentTab = tab,
                onTabSelected = { viewModel.setChannelsTab(it) }
            )

            // -----------------------------------------------------------------
            // 搜索框（compact 和 noSearch 模式不显示）
            // -----------------------------------------------------------------
            if (!compact && !noSearch) {
                OutlinedTextField(
                    value = searchQuery,
                    onValueChange = { viewModel.setSearchQuery(it) },
                    readOnly = uiMode == UiMode.TV && !searchTyping,
                    placeholder = { Text("搜索频道...", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 13.sp) },
                    leadingIcon = { Icon(Icons.Default.Search, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant) },
                    trailingIcon = {
                        if (searchQuery.isNotEmpty()) {
                            IconButton(onClick = { viewModel.setSearchQuery("") }, modifier = Modifier.tvFocusBorder()) {
                                Icon(Icons.Default.Close, contentDescription = "清空", tint = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                    },
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 12.dp, vertical = 6.dp)
                        .focusRequester(searchFocusRequester)
                        .onFocusChanged { if (!it.isFocused) searchTyping = false }
                        // 搜索框自己会消费方向键，这里显式接管：
                        // 下/右进右侧列表、上回上一行、OK 切成可编辑并唤出软键盘
                        .onPreviewKeyEvent { event ->
                            if (event.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                            when (event.key) {
                                Key.DirectionDown, Key.DirectionRight -> {
                                    // 输入态下键盘窗口会吃掉方向键，能走到这里的按键一定不在输入态，
                                    // 直接退出输入态并把焦点交给列表
                                    searchTyping = false
                                    // 不能依赖 moveFocus 的几何搜索：搜索框横跨整行，
                                    // 右/下会先命中上方的 tab 行，而不是右侧频道列表
                                    if (filteredChannels.isNotEmpty()) {
                                        listFocusSignal++
                                        true
                                    } else {
                                        val direction =
                                            if (event.key == Key.DirectionDown) FocusDirection.Down
                                            else FocusDirection.Right
                                        focusManager.moveFocus(direction)
                                        true
                                    }
                                }
                                Key.DirectionUp -> {
                                    searchTyping = false
                                    focusManager.moveFocus(FocusDirection.Up)
                                    true
                                }
                                Key.DirectionCenter, Key.Enter -> {
                                    if (uiMode == UiMode.TV && !searchTyping) {
                                        searchTyping = true
                                        keyboardController?.show()
                                        true
                                    } else {
                                        false
                                    }
                                }
                                else -> false
                            }
                        },
                    shape = RoundedCornerShape(8.dp),
                    singleLine = true
                )
            }

            Divider(color = MaterialTheme.colorScheme.surfaceVariant)

            // 批量选择顶栏：「退出 / 当前列表名 / 操作 N 项 / 全选」；
            // 非批量时保留页签操作条（批量选择任意页签可用，清空只针对本地）
            val tabTitle = when (tab) {
                ChannelTab.LOCAL -> "本地频道"
                ChannelTab.FAV -> "收藏"
                ChannelTab.HIST -> "历史"
                else -> "订阅频道"
            }
            if (selectionMode) {
                ChannelSelectionTopBar(
                    listName = tabTitle,
                    selectedCount = selectedChannelIndices.size,
                    totalCount = filteredChannels.size,
                    onExit = { viewModel.exitSelection() },
                    onSelectAll = { viewModel.selectAllChannels(filteredChannels.map { it.second }) },
                    compact = true
                )
            } else if (filteredChannels.isNotEmpty()) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 2.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = tabTitle,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 12.sp
                    )
                    Spacer(modifier = Modifier.weight(1f))
                    TextButton(
                        onClick = { viewModel.enterSelection() },
                        contentPadding = PaddingValues(horizontal = 6.dp),
                        modifier = Modifier.tvFocusBorder(cornerRadius = 8)
                    ) {
                        Text("批量选择", fontSize = 12.sp)
                    }
                    if (tab == ChannelTab.LOCAL) {
                        TextButton(
                            onClick = { showClearLocalConfirm = true },
                            contentPadding = PaddingValues(horizontal = 6.dp),
                            modifier = Modifier.tvFocusBorder(cornerRadius = 8)
                        ) {
                            Text("清空", fontSize = 12.sp, color = MaterialTheme.colorScheme.error)
                        }
                    }
                }
            }

            // -----------------------------------------------------------------
            // 主体区域：左列分组 + 右列频道（双列布局）
            // 收藏/历史 tab 无分组数据，直接全宽显示频道列表
            // -----------------------------------------------------------------
            Box(modifier = Modifier.weight(1f)) {
                if (showGroups) {
                    Row(modifier = Modifier.fillMaxSize()) {
                        // 左列：分组列表
                        GroupListColumn(
                            groups = groups,
                            selectedGroup = selectedGroup,
                            onGroupSelected = { viewModel.setSelectedGroup(it) },
                            modifier = Modifier.weight(0.38f)
                        )

                        // 分隔线
                        Box(
                            modifier = Modifier
                                .fillMaxHeight()
                                .width(1.dp)
                                .background(MaterialTheme.colorScheme.surfaceVariant)
                        )

                        // 右列：频道列表
                        ChannelListContent(
                            filteredChannels = filteredChannels,
                            currentIdx = currentIdx,
                            favorites = favorites,
                            tab = tab,
                            selectedGroup = selectedGroup,
                            sourceLoading = iptvStatus?.sourceLoading == true || localSourceLoading,
                            sourceWarning = iptvStatus?.sourceWarning.orEmpty(),
                            onAddSource = { viewModel.toggleSourceManager() },
                            onRefresh = { viewModel.reloadSources() },
                            onPlay = { viewModel.playChannel(it) },
                            selectionMode = selectionMode,
                            selectedIndices = selectedChannelIndices,
                            onToggleSelect = { viewModel.toggleSelection(it) },
                            onLongPress = { viewModel.openChannelMenu(it) },
                            canDelete = tab == ChannelTab.LOCAL,
                            onDelete = { pendingDeleteIdx = it },
                            focusSignal = listFocusSignal,
                            backToSearchFocus = if (!compact && !noSearch) searchFocusRequester else null,
                            invalidUrls = invalidLocalMedia,
                            searchQuery = searchQuery,
                            probeHealth = probeHealthMap,
                            modifier = Modifier.weight(0.62f)
                        )
                    }
                } else {
                    ChannelListContent(
                        filteredChannels = filteredChannels,
                        currentIdx = currentIdx,
                        favorites = favorites,
                        tab = tab,
                        selectedGroup = selectedGroup,
                        sourceLoading = iptvStatus?.sourceLoading == true || localSourceLoading,
                        sourceWarning = iptvStatus?.sourceWarning.orEmpty(),
                        onAddSource = { viewModel.toggleSourceManager() },
                        onRefresh = { viewModel.reloadSources() },
                        onPlay = { viewModel.playChannel(it) },
                        selectionMode = selectionMode,
                        selectedIndices = selectedChannelIndices,
                        onToggleSelect = { viewModel.toggleSelection(it) },
                        onLongPress = { viewModel.openChannelMenu(it) },
                        canDelete = tab == ChannelTab.LOCAL,
                        onDelete = { pendingDeleteIdx = it },
                        focusSignal = listFocusSignal,
                        backToSearchFocus = if (!compact && !noSearch) searchFocusRequester else null,
                        invalidUrls = invalidLocalMedia,
                        searchQuery = searchQuery,
                        probeHealth = probeHealthMap
                    )
                }
            }

            if (selectionMode) {
                // 收藏/取消收藏/刷新预览图对所有页签开放，删除只对本地条目开放
                ChannelSelectionActionBar(
                    selectedCount = selectedChannelIndices.size,
                    canDelete = tab == ChannelTab.LOCAL,
                    onFavorite = { viewModel.setFavoriteBulk(selectedChannelIndices, true) },
                    onUnfavorite = { viewModel.setFavoriteBulk(selectedChannelIndices, false) },
                    onRefreshThumbnails = {
                        viewModel.refreshChannelThumbnails(
                            selectedChannelIndices.mapNotNull { channels.getOrNull(it) }
                        )
                    },
                    onDelete = { showBatchDeleteConfirm = true },
                    compact = true,
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp)
                )
            }
        }
    }

    // 删除/清空确认：复用统一确认弹窗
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

/**
 * 频道列表分页加载常量。
 *
 * 频道列表超过 PAGINATION_THRESHOLD 条时启用分页加载：
 * - 初始加载 INITIAL_LOAD 条
 * - 滚动到底部时预取 PREFETCH_SIZE 条
 * - 平滑增量加载，避免一次性渲染数千项导致卡顿
 */
private const val PAGINATION_THRESHOLD = 1000
private const val INITIAL_LOAD = 200
private const val PREFETCH_SIZE = 100

/**
 * 频道列表内容（空态 + LazyColumn）。
 *
 * 分页加载优化：频道超过 1000 条时，初始只渲染 200 条，
 * 滚动到底部时预取下一批 100 条，避免一次性渲染全部项。
 */
@Composable
private fun ChannelListContent(
    filteredChannels: List<Pair<IptvChannel, Int>>,
    currentIdx: Int,
    favorites: Set<Int>,
    tab: ChannelTab,
    selectedGroup: String,
    sourceLoading: Boolean,
    sourceWarning: String,
    onAddSource: () -> Unit,
    onRefresh: () -> Unit,
    onPlay: (Int) -> Unit,
    selectionMode: Boolean = false,
    selectedIndices: Set<Int> = emptySet(),
    onToggleSelect: (Int) -> Unit = {},
    /** 长按：打开频道上下文菜单 */
    onLongPress: (Int) -> Unit = {},
    canDelete: Boolean = false,
    onDelete: (Int) -> Unit = {},
    /** 搜索框按 下/右 时递增：把焦点落到当前可见的第一条频道 */
    focusSignal: Int = 0,
    /** 非空时列表按 BACK 把焦点交回搜索框（面板不关闭） */
    backToSearchFocus: FocusRequester? = null,
    /** 已失效的本地条目 URL（文件被删 / 授权被撤销） */
    invalidUrls: Set<String> = emptySet(),
    /** 搜索词：用于区分「搜索无结果」与「本来就没有频道」 */
    searchQuery: String = "",
    /** 探针健康结论：url -> 可播放/超时/连不上/无媒体 */
    probeHealth: Map<String, ChannelHealth> = emptyMap(),
    modifier: Modifier = Modifier
) {
    if (filteredChannels.isEmpty()) {
        ChannelEmptyState(
            tab = tab,
            loading = sourceLoading,
            sourceWarning = sourceWarning,
            searchQuery = searchQuery,
            groupName = if (tab == ChannelTab.SUB || tab == ChannelTab.LOCAL) selectedGroup else "",
            onAddSource = onAddSource,
            onRefresh = onRefresh,
            modifier = modifier
        )
    } else {
        // 分页加载：频道数超过阈值时启用增量加载
        val usePagination = filteredChannels.size > PAGINATION_THRESHOLD
        var visibleCount by remember(filteredChannels.size) {
            mutableStateOf(if (usePagination) INITIAL_LOAD else filteredChannels.size)
        }
        val listState = rememberLazyListState()

        // 监听滚动位置，接近底部时加载更多
        LaunchedEffect(listState, filteredChannels.size) {
            snapshotFlow {
                val lastVisible = listState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0
                lastVisible >= visibleCount - 5
            }.collect { nearEnd ->
                if (nearEnd && visibleCount < filteredChannels.size) {
                    // 加载下一批
                    visibleCount = minOf(visibleCount + PREFETCH_SIZE, filteredChannels.size)
                }
            }
        }

        val displayedChannels = if (usePagination) {
            filteredChannels.take(visibleCount)
        } else {
            filteredChannels
        }

        // 列表 key：以频道 URL 作为稳定身份，分页追加/过滤切换时不会错位
        val channelItemKeys = remember(displayedChannels) { buildChannelItemKeys(displayedChannels) }
        // 同名多路流（同一频道的高清/标清等不同码流）在名称后追加分辨率后缀，
        // 否则两条同名频道看起来完全一样，像少了一条
        val duplicateNames = remember(filteredChannels) {
            duplicateChannelNames(filteredChannels.map { it.first })
        }

        // 搜索框把焦点交进来时，落在“当前可见的第一条”上，而不是每次跳回列表顶部
        val rowFocusRequester = remember { FocusRequester() }
        var focusRowIndex by remember { mutableStateOf(-1) }
        LaunchedEffect(focusSignal) {
            if (focusSignal > 0 && displayedChannels.isNotEmpty()) {
                focusRowIndex = listState.firstVisibleItemIndex
                    .coerceIn(0, displayedChannels.lastIndex)
                // 等这一帧重组把 focusRequester 挂到目标行上，否则 requestFocus 会抛
                // "FocusRequester is not initialized" 且焦点留在原处
                androidx.compose.runtime.withFrameNanos { }
                kotlin.runCatching { rowFocusRequester.requestFocus() }
            }
        }

        // 连按上键三次回顶：长列表里不用一路按上去
        var upBurst by remember { mutableStateOf(0) }
        var lastUpAt by remember { mutableStateOf(0L) }
        var topSignal by remember { mutableStateOf(0) }

        LaunchedEffect(topSignal) {
            if (topSignal > 0 && displayedChannels.isNotEmpty()) {
                listState.animateScrollToItem(0)
                focusRowIndex = 0
                androidx.compose.runtime.withFrameNanos { }
                kotlin.runCatching { rowFocusRequester.requestFocus() }
            }
        }

        LazyColumn(
            state = listState,
            modifier = modifier
                .fillMaxSize()
                .onPreviewKeyEvent { event ->
                    if (event.type == KeyEventType.KeyDown && event.key == Key.DirectionUp) {
                        val now = System.currentTimeMillis()
                        upBurst = if (now - lastUpAt <= 600) upBurst + 1 else 1
                        lastUpAt = now
                        if (upBurst >= 3) {
                            upBurst = 0
                            topSignal += 1
                            return@onPreviewKeyEvent true
                        }
                    }
                    // BACK 从列表回到搜索框（消费掉事件，Activity 就不会关面板）
                    if (backToSearchFocus != null &&
                        event.type == KeyEventType.KeyDown && event.key == Key.Back
                    ) {
                        kotlin.runCatching { backToSearchFocus.requestFocus() }
                        true
                    } else {
                        false
                    }
                },
            // 上下留 8dp：焦点放大是绘制缩放，首末行贴边时需要余量，否则焦点环被列表视口裁掉
            contentPadding = PaddingValues(vertical = 8.dp)
        ) {
            itemsIndexed(
                items = displayedChannels,
                key = { index, _ -> channelItemKeys[index] }
            ) { index, (channel, idx) ->
                ChannelListItem(
                    channel = channel,
                    displayName = channelDisplayName(channel, duplicateNames),
                    isPlaying = idx == currentIdx,
                    isFavorite = favorites.contains(idx),
                    showGroupMeta = tab == ChannelTab.SUB || tab == ChannelTab.LOCAL,
                    selectionMode = selectionMode,
                    selected = selectedIndices.contains(idx),
                    onToggleSelect = { onToggleSelect(idx) },
                    onLongPress = { onLongPress(idx) },
                    canDelete = canDelete,
                    onDelete = { onDelete(idx) },
                    invalid = channel.url in invalidUrls,
                    health = probeHealth[channel.url],
                    onClick = { if (selectionMode) onToggleSelect(idx) else onPlay(idx) },
                    modifier = if (index == focusRowIndex) Modifier.focusRequester(rowFocusRequester) else Modifier
                )
            }
            // 分页加载指示器
            if (usePagination && visibleCount < filteredChannels.size) {
                item {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(16.dp),
                        contentAlignment = Alignment.Center
                    ) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(24.dp),
                            strokeWidth = 2.dp
                        )
                    }
                }
            }
        }
    }
}

/**
 * 左列：分组纵向滚动列表。
 * 使用 tvFocusBorder 确保 TV 模式下 DPAD 焦点可见。
 */
@Composable
private fun GroupListColumn(
    groups: List<String>,
    selectedGroup: String,
    onGroupSelected: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val allItems = remember(groups) { listOf("") + groups }

    Surface(
        color = MaterialTheme.colorScheme.surfaceVariant,
        modifier = modifier.fillMaxHeight()
    ) {
        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            // 上下留 8dp：焦点放大是绘制缩放，首末行贴边时需要余量，否则焦点环被列表视口裁掉
            contentPadding = PaddingValues(vertical = 8.dp)
        ) {
            items(allItems, key = { it }) { group ->
                val isSelected = selectedGroup == group
                val label = if (group.isEmpty()) "全部" else group
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .tvFocusBorder()
                        .clickable { onGroupSelected(group) }
                        .padding(horizontal = 10.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    // 左侧选中指示条
                    Box(
                        modifier = Modifier
                            .width(3.dp)
                            .height(16.dp)
                            .clip(RoundedCornerShape(2.dp))
                            .background(if (isSelected) MaterialTheme.colorScheme.primary else Color.Transparent)
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                    Text(
                        text = label,
                        color = if (isSelected) MaterialTheme.colorScheme.secondary else MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 12.sp,
                        fontWeight = if (isSelected) FontWeight.Medium else FontWeight.Normal,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
            }
        }
    }
}

/**
 * 面板标题栏（统一组件）。
 *
 * @param closeFocusRequester 可选的 FocusRequester，绑定到关闭按钮。
 *        TV 模式下面板打开时需要初始焦点，否则 DPAD 无法操作。
 *        传入时关闭按钮会绑定此 requester，调用方用 LaunchedEffect 请求焦点。
 */
@Composable
fun PanelHeader(
    title: String,
    subtitle: String = "",
    onClose: () -> Unit,
    closeFocusRequester: FocusRequester? = null
) {
    Surface(
        color = MaterialTheme.colorScheme.surfaceVariant,
        modifier = Modifier.fillMaxWidth()
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = title,
                    style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onSurface,
                    fontWeight = FontWeight.SemiBold
                )
                if (subtitle.isNotEmpty()) {
                    Text(
                        text = subtitle,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
            IconButton(
                onClick = onClose,
                modifier = Modifier
                    .tvFocusBorder()
                    .then(
                        if (closeFocusRequester != null) Modifier.focusRequester(closeFocusRequester)
                        else Modifier
                    )
            ) {
                Icon(Icons.Default.Close, contentDescription = "关闭", tint = MaterialTheme.colorScheme.onSurface)
            }
        }
    }
}

/**
 * 4 个 Tab 行（订阅/本地/收藏/历史）。
 */
@Composable
fun ChannelTabsRow(
    currentTab: ChannelTab,
    onTabSelected: (ChannelTab) -> Unit
) {
    val tabs = listOf(
        ChannelTab.SUB to "订阅",
        ChannelTab.LOCAL to "本地",
        ChannelTab.FAV to "收藏",
        ChannelTab.HIST to "历史"
    )
    Surface(
        color = MaterialTheme.colorScheme.surfaceVariant,
        modifier = Modifier.fillMaxWidth()
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp, vertical = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(4.dp)
        ) {
            tabs.forEach { (tab, label) ->
                val isSelected = currentTab == tab
                FilterChip(
                    selected = isSelected,
                    onClick = { onTabSelected(tab) },
                    label = { Text(label, fontSize = 12.sp) },
                    // FilterChip 自身不参与焦点反馈，遥控器落到页签上看不出落点；
                    // 补一层与其它 TV 控件一致的描边+轻微放大（1.04 避免相邻页签互相压住）
                    modifier = Modifier.weight(1f).tvFocusBorder(focusedScale = 1.04f),
                    colors = androidx.compose.material3.FilterChipDefaults.filterChipColors(
                        selectedContainerColor = MaterialTheme.colorScheme.primary,
                        selectedLabelColor = MaterialTheme.colorScheme.onSurface,
                        containerColor = Color.Transparent,
                        labelColor = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                )
            }
        }
    }
}

/**
 * 频道列表项。
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ChannelListItem(
    channel: IptvChannel,
    displayName: String,
    isPlaying: Boolean,
    isFavorite: Boolean,
    showGroupMeta: Boolean,
    selectionMode: Boolean = false,
    selected: Boolean = false,
    onToggleSelect: () -> Unit = {},
    onLongPress: () -> Unit = {},
    canDelete: Boolean = false,
    onDelete: () -> Unit = {},
    invalid: Boolean = false,
    /** 探针健康结论：只印失败态（超时/连不上/无媒体），可播放不占位保持行距干净 */
    health: ChannelHealth? = null,
    onClick: () -> Unit,
    modifier: Modifier = Modifier
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .then(modifier)
            .tvFocusBorder()
            .then(
                if (selected) Modifier.background(
                    MaterialTheme.colorScheme.primary.copy(alpha = 0.16f),
                    RoundedCornerShape(8.dp)
                ) else Modifier
            )
            .combinedClickable(onClick = onClick, onLongClick = onLongPress)
            .padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        // 圆点（playing 时高亮蓝色，否则灰色）
        Box(
            modifier = Modifier
                .size(8.dp)
                .clip(CircleShape)
                .background(if (isPlaying) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outline)
        )

        Spacer(modifier = Modifier.width(10.dp))

        // 频道名 + 分组 meta
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = displayName,
                color = if (isPlaying) MaterialTheme.colorScheme.secondary else MaterialTheme.colorScheme.onSurface,
                fontSize = 14.sp,
                fontWeight = if (isPlaying) FontWeight.Medium else FontWeight.Normal,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
            if (showGroupMeta && channel.group.isNotEmpty()) {
                Text(
                    text = channel.group,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 11.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }
        }

        // 健康角标：超时 / 连不上 / 无媒体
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

        // 失效标记：文件被删或 SAF 授权被撤销，条目仍在但播不了；
        // 文案落到本地文件本身（文件不存在 / 无法读取），不借用「连不上」这类网络结论
        if (invalid) {
            Spacer(modifier = Modifier.width(8.dp))
            Text(
                text = localMediaInvalidLabel(channel.url),
                color = MaterialTheme.colorScheme.error,
                fontSize = 11.sp
            )
        }

        // 收藏标记
        if (isFavorite) {
            Spacer(modifier = Modifier.width(8.dp))
            Text("★", color = MaterialTheme.colorScheme.tertiary, fontSize = 12.sp)
        }
        if (selectionMode) {
            Spacer(modifier = Modifier.width(6.dp))
            ChannelSelectionDot(
                selected = selected,
                onToggle = onToggleSelect,
                modifier = Modifier.size(22.dp)
            )
        } else if (canDelete) {
            Spacer(modifier = Modifier.width(6.dp))
            Icon(
                imageVector = Icons.Default.Close,
                contentDescription = "删除",
                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier
                    .size(16.dp)
                    .tvFocusBorder(cornerRadius = 8)
                    .clickable { onDelete() }
            )
        }
    }
}


