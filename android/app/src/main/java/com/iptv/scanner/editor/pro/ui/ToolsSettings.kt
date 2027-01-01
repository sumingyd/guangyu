package com.iptv.scanner.editor.pro.ui

import android.content.Context
import android.content.res.Configuration
import android.util.Log
import androidx.compose.runtime.key
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.blur
import androidx.compose.ui.draw.shadow
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.AspectRatio
import androidx.compose.material.icons.filled.Bedtime
import androidx.compose.material.icons.filled.Brightness4
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.CropFree
import androidx.compose.material.icons.filled.Devices
import androidx.compose.material.icons.filled.Image
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.LockOpen
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.PictureInPicture
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material.icons.filled.VideoLibrary
import androidx.compose.material.icons.filled.VolumeOff
import androidx.compose.material.icons.filled.VolumeUp
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.RadioButton
import androidx.activity.compose.BackHandler
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.movableContentOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.style.TextAlign
import com.iptv.scanner.editor.pro.R
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import coil.compose.AsyncImage
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import com.iptv.scanner.editor.pro.data.ReminderItem
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.data.IptvChannel
import com.iptv.scanner.editor.pro.data.IptvEpgSource
import com.iptv.scanner.editor.pro.data.IptvLocalSource
import com.iptv.scanner.editor.pro.data.IptvSource
import com.iptv.scanner.editor.pro.mpv.MPVView
import com.iptv.scanner.editor.pro.mpv.MPVViewLike
import com.iptv.scanner.editor.pro.player.PlayerType
import com.iptv.scanner.editor.pro.player.ProgressHelper
import com.iptv.scanner.editor.pro.ui.ChannelTab
import com.iptv.scanner.editor.pro.ui.theme.PlayerOverlayColors
import com.iptv.scanner.editor.pro.ui.theme.rememberPlayerOverlayColors
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import com.iptv.scanner.editor.pro.ui.theme.tvTextField
import androidx.media3.ui.PlayerView
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.DeleteSweep
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.gestures.detectDragGesturesAfterLongPress
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.layout.offset
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.asComposeRenderEffect
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.zIndex
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.material3.Checkbox
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.FileDownload
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.ArrowDownward
import kotlin.math.roundToInt
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.foundation.layout.PaddingValues
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import android.net.Uri
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.material.icons.filled.FileOpen
import androidx.compose.material.icons.filled.Movie
import androidx.compose.material.icons.filled.PlayCircle
import androidx.compose.material.icons.filled.Link
import androidx.compose.material.icons.filled.Web
import androidx.compose.material.icons.filled.Radar
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.GridView
import androidx.compose.material.icons.filled.ViewList
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.BlurOn
import androidx.compose.material.icons.filled.PowerSettingsNew
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.items as gridItems
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.luminance
import dev.chrisbanes.haze.HazeState
import com.iptv.scanner.editor.pro.ui.theme.GlassDialogCard
import com.iptv.scanner.editor.pro.ui.theme.LiquidGlassSurface
import com.iptv.scanner.editor.pro.ui.theme.LocalHazeState
import com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported
import com.iptv.scanner.editor.pro.ui.theme.liquidGlassSource
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import com.iptv.scanner.editor.pro.player.CatchupHelper
import android.content.Intent
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.SheetState
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Cloud
import androidx.compose.material.icons.filled.PlaylistAdd
import androidx.compose.material.icons.filled.PhotoCamera
import androidx.compose.material.icons.filled.ContentCut
import androidx.compose.material.icons.filled.GraphicEq
import androidx.compose.material.icons.filled.Save
import androidx.compose.material.icons.filled.Schedule
import androidx.compose.material.icons.filled.WifiTethering
import androidx.compose.material.icons.filled.Replay
import androidx.compose.material.icons.filled.Bookmarks
import androidx.compose.material.icons.filled.AvTimer
import androidx.compose.material.icons.filled.DarkMode
import androidx.compose.material.icons.filled.SystemUpdate
import androidx.compose.material.icons.filled.Language
import androidx.compose.material.icons.filled.Restore
import androidx.compose.material.icons.filled.Tv
import androidx.compose.material.icons.filled.Subtitles
import androidx.compose.material.icons.filled.Tune
import androidx.compose.material.icons.filled.Bookmark
import androidx.compose.material.icons.filled.Analytics
import androidx.compose.material.icons.automirrored.filled.Backspace
import androidx.compose.material.icons.filled.Wallpaper
import androidx.compose.material.icons.filled.CloudSync
import androidx.compose.material.icons.filled.CompareArrows
import androidx.compose.material.icons.filled.Wifi
import androidx.compose.material.icons.filled.SyncAlt
import androidx.compose.material.icons.filled.Speed
import androidx.compose.material.icons.filled.HighQuality
import androidx.compose.material.icons.filled.Label
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.SwapHoriz
import java.io.File

// -----------------------------------------------------------------

// 配置页（APTV 配置中心式：本地 / 订阅源 / EPG 源 三组源管理）
// -----------------------------------------------------------------

@Composable
internal fun PortraitConfigScreen(
    viewModel: AppViewModel,
    playlistLauncher: androidx.activity.result.ActivityResultLauncher<Array<String>>
) {
    val sources by viewModel.sources.collectAsState()
    val epgSources by viewModel.epgSources.collectAsState()
    val localSources by viewModel.localSources.collectAsState()
    val channels by viewModel.channels.collectAsState()
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    // 文案在 composable 内取好，供 clickable 等非 composable 回调复用
    val localListFallbackName = stringResource(R.string.aptv_local_list)

    LaunchedEffect(Unit) {
        viewModel.loadSources()
        viewModel.loadEpgSources()
        viewModel.loadLocalSources()
    }

    // 底栏 TAB 的 UP 需要落点：把配置页首项（本地列表首行 / 导入行）注册为内容区焦点入口
    val entryFocus = remember { FocusRequester() }
    DisposableEffect(Unit) {
        HomeContentFocusEntry.register(PortraitTab.CONFIG, entryFocus)
        onDispose { HomeContentFocusEntry.unregister(PortraitTab.CONFIG, entryFocus) }
    }

    // 与设置页一致：玻璃卡片组件读取 LocalLiquidGlass，需在本页提供开关值
    androidx.compose.runtime.CompositionLocalProvider(LocalLiquidGlass provides liquidGlass) {
    // 编辑模式（APTV 配置中心：编辑态支持全选、批量删除与批量导出）
    var editMode by remember { mutableStateOf(false) }
    // 编辑态选中的本地源 id / 订阅源稳定键（批量操作只覆盖本地与订阅源）
    var selectedLocalIds by remember { mutableStateOf(setOf<String>()) }
    var selectedSubKeys by remember { mutableStateOf(setOf<String>()) }
    // 当前左滑露出动作的行（同一时间只开一行）
    var revealedRow by remember { mutableStateOf<String?>(null) }
    // 批量删除分类型确认：1=本地列表，2=订阅源，0=无
    var batchDeleteStage by remember { mutableStateOf(0) }
    // 单条删除目标
    var deleteTargetIdx by remember { mutableStateOf(-1) }
    var deleteLocalSourceId by remember { mutableStateOf("") }
    var deleteLocalSourceName by remember { mutableStateOf("") }
    var deleteLocalSourceCount by remember { mutableStateOf(0) }
    var deleteEpgIdx by remember { mutableStateOf(-1) }
    // 编辑弹窗目标
    var editLocalSource by remember { mutableStateOf<IptvLocalSource?>(null) }
    var editSubSource by remember { mutableStateOf<Pair<Int, IptvSource>?>(null) }
    var editEpgSource by remember { mutableStateOf<Pair<Int, IptvEpgSource>?>(null) }
    // 导出：先把文本取回来，再让用户选择保存位置
    var pendingExportText by remember { mutableStateOf("") }
    // 新增订阅源：走三段式全屏表单（替代原先的卡片内联两行输入）
    var showSourceForm by remember { mutableStateOf(false) }
    var showEpgAddForm by remember { mutableStateOf(false) }
    var newEpgUrl by remember { mutableStateOf("") }
    var newEpgName by remember { mutableStateOf("") }
    val configScrollState = rememberScrollState()
    val exportScope = rememberCoroutineScope()
    val appContext = LocalContext.current

    val selectionCount = selectedLocalIds.size + selectedSubKeys.size
    val allSelected = (localSources.isNotEmpty() || sources.isNotEmpty()) &&
        localSources.all { it.localSourceId in selectedLocalIds } &&
        sources.all { subSourceKey(it) in selectedSubKeys }

    fun closeEditMode() {
        editMode = false
        selectedLocalIds = emptySet()
        selectedSubKeys = emptySet()
        revealedRow = null
    }

    fun toggleLocalSelection(id: String) {
        selectedLocalIds = if (id in selectedLocalIds) selectedLocalIds - id
        else selectedLocalIds + id
    }

    fun toggleSubSelection(key: String) {
        selectedSubKeys = if (key in selectedSubKeys) selectedSubKeys - key
        else selectedSubKeys + key
    }

    fun toggleSelectAll() {
        if (allSelected) {
            selectedLocalIds = emptySet()
            selectedSubKeys = emptySet()
        } else {
            selectedLocalIds = localSources.map { it.localSourceId }.toSet()
            selectedSubKeys = sources.map { subSourceKey(it) }.toSet()
        }
    }

    // 选中项随源列表变化自动收敛，避免删完后残留不可见的选中态
    LaunchedEffect(localSources) {
        val ids = localSources.map { it.localSourceId }.toSet()
        if (selectedLocalIds.any { it !in ids }) selectedLocalIds = selectedLocalIds intersect ids
    }
    LaunchedEffect(sources) {
        val keys = sources.map { subSourceKey(it) }.toSet()
        if (selectedSubKeys.any { it !in keys }) selectedSubKeys = selectedSubKeys intersect keys
    }

    val exportLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument("audio/x-mpegurl")
    ) { uri ->
        val text = pendingExportText
        pendingExportText = ""
        if (uri != null && text.isNotBlank()) {
            exportScope.launch {
                val ok = withContext(Dispatchers.IO) {
                    runCatching {
                        appContext.contentResolver.openOutputStream(uri)?.use {
                            it.write(text.toByteArray(Charsets.UTF_8))
                        } != null
                    }.getOrDefault(false)
                }
                viewModel.showOsd(
                    if (ok) "导出完成" else "导出失败",
                    if (ok) "M3U 已保存到所选位置" else "无法写入所选位置"
                )
            }
        }
    }

    fun exportSources(localIds: List<String>, sourceUrls: List<String>) {
        if (localIds.isEmpty() && sourceUrls.isEmpty()) return
        exportScope.launch {
            val text = viewModel.buildSourcesM3uText(localIds, sourceUrls)
            if (text.isBlank()) {
                viewModel.showOsd("导出", "所选源没有可导出的频道")
                return@launch
            }
            pendingExportText = text
            val stamp = java.text.SimpleDateFormat("yyyyMMdd_HHmmss", java.util.Locale.US)
                .format(java.util.Date())
            exportLauncher.launch("GuangYu_export_$stamp.m3u")
        }
    }

    // EPG 表单展开后「添加」按钮会落到悬浮底部 Tab 栏下面，不滑动点不到：
    // 展开时等布局完成再把页面滚到底（内容底部已让出 Tab 栏高度，按钮会停在 Tab 栏上沿之上）
    LaunchedEffect(showEpgAddForm) {
        if (showEpgAddForm) {
            kotlinx.coroutines.delay(100)
            configScrollState.animateScrollTo(configScrollState.maxValue)
        }
    }

    Box(modifier = Modifier.fillMaxSize()) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            // 底部让出悬浮 Tab 栏的高度：滚到末尾时最后一行正好停在 Tab 栏上沿，
            // 不再在内容末尾塞占位 Spacer，滚到底不会出现多余空白
            .padding(bottom = 96.dp)
            // 不铺不透明底：透出内容区的环境画布（深/浅渐变+光斑）
            .verticalScroll(configScrollState)
    ) {
        // 头部：编辑/完成（左） + 编辑态批量操作或刷新（右）
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            // 编辑/完成：玻璃胶囊按钮（与右侧刷新钮同风格）
            AptvGlassChip(cornerRadius = 16.dp) {
                Text(
                    text = if (editMode) "完成" else stringResource(R.string.settings_edit),
                    color = tvPalette.accentText,
                    fontSize = 14.sp,
                    fontWeight = FontWeight.Medium,
                    modifier = Modifier
                        .tvFocusBorder(cornerRadius = 12)
                        .clickable {
                            if (editMode) closeEditMode() else {
                                editMode = true
                                revealedRow = null
                            }
                        }
                        .padding(horizontal = 14.dp, vertical = 7.dp)
                )
            }
            if (editMode) {
                Spacer(modifier = Modifier.width(10.dp))
                Text(
                    text = stringResource(R.string.aptv_selected_count, selectionCount),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 13.sp
                )
            }
            Spacer(modifier = Modifier.weight(1f))
            if (editMode) {
                // 全选 / 取消全选（本地 + 订阅源）
                Text(
                    text = if (allSelected) stringResource(R.string.aptv_unselect_all)
                    else stringResource(R.string.aptv_select_all),
                    color = tvPalette.accentText,
                    fontSize = 14.sp,
                    fontWeight = FontWeight.Medium,
                    modifier = Modifier
                        .tvFocusBorder(cornerRadius = 12)
                        .clickable { toggleSelectAll() }
                        .padding(horizontal = 10.dp, vertical = 7.dp)
                )
                Spacer(modifier = Modifier.width(6.dp))
                Icon(
                    Icons.Default.DeleteSweep,
                    contentDescription = stringResource(R.string.aptv_action_delete),
                    tint = if (selectionCount > 0) MaterialTheme.colorScheme.error
                    else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.4f),
                    modifier = Modifier
                        .size(30.dp)
                        .tvFocusBorder(cornerRadius = 15, focusedScale = 1.15f)
                        .clickable(enabled = selectionCount > 0) {
                            batchDeleteStage = if (selectedLocalIds.isNotEmpty()) 1 else 2
                        }
                        .padding(5.dp)
                )
                Spacer(modifier = Modifier.width(6.dp))
                Icon(
                    Icons.Default.FileDownload,
                    contentDescription = "批量导出",
                    tint = if (selectionCount > 0) tvPalette.accentGraphic
                    else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.4f),
                    modifier = Modifier
                        .size(30.dp)
                        .tvFocusBorder(cornerRadius = 15, focusedScale = 1.15f)
                        .clickable(enabled = selectionCount > 0) {
                            exportSources(
                                localSources.filter { it.localSourceId in selectedLocalIds }
                                    .map { it.localSourceId },
                                sources.filter { subSourceKey(it) in selectedSubKeys }
                                    .map { it.url }
                            )
                        }
                        .padding(5.dp)
                )
            } else {
                // 刷新源与频道：玻璃圆形按钮
                AptvGlassChip(cornerRadius = 16.dp, modifier = Modifier.size(32.dp).tvFocusBorder(cornerRadius = 16, focusedScale = 1.18f)) {
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .clickable {
                                viewModel.loadSources()
                                viewModel.loadEpgSources()
                                viewModel.loadChannels()
                            },
                        contentAlignment = Alignment.Center
                    ) {
                        Icon(
                            Icons.Default.Refresh,
                            contentDescription = "刷新源与频道",
                            tint = tvPalette.accentGraphic,
                            modifier = Modifier.size(18.dp)
                        )
                    }
                }
            }

        }
        Text(
            text = stringResource(R.string.aptv_config_center),
            color = MaterialTheme.colorScheme.onBackground,
            fontSize = 26.sp,
            fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(horizontal = 16.dp)
        )


        // 本地卡片（与订阅源、EPG 源同款：本地列表条目 + 导入入口）
        AptvSectionHeader(stringResource(R.string.aptv_group_local))
        AptvGroupCard {
            if (localSources.isEmpty()) {
                Text(
                    text = stringResource(R.string.aptv_no_local_sources),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 13.sp,
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp)
                )
            }
            localSources.forEachIndexed { idx, src ->
                val rowKey = "local:${src.localSourceId}"
                val deletedName = src.name.ifEmpty { localListFallbackName }
                key(src.localSourceId) {
                    var menuOpen by remember { mutableStateOf(false) }
                    ConfigSwipeRow(
                        rowKey = rowKey,
                        revealedRow = revealedRow,
                        onRevealedChange = { revealedRow = it },
                        enabled = !editMode,
                        actions = listOf(
                            ConfigRowAction(
                                label = "编辑",
                                icon = Icons.Default.Edit,
                                tint = Color.White,
                                background = tvPalette.accentFill
                            ) { editLocalSource = src },
                            ConfigRowAction(
                                label = "更多",
                                icon = Icons.Default.MoreVert,
                                tint = MaterialTheme.colorScheme.onSurface,
                                background = MaterialTheme.colorScheme.surfaceVariant
                            ) { menuOpen = true },
                            ConfigRowAction(
                                label = "删除",
                                icon = Icons.Default.Delete,
                                tint = Color.White,
                                background = MaterialTheme.colorScheme.error
                            ) {
                                deleteLocalSourceId = src.localSourceId
                                deleteLocalSourceName = deletedName
                                deleteLocalSourceCount = src.channelCount
                            }
                        )
                    ) {
                        ConfigReorderRow(
                            index = idx,
                            count = localSources.size,
                            enabled = !editMode,
                            onMove = { from, to -> viewModel.moveLocalSource(from, to) }
                        ) {
                            Row(
                                modifier = Modifier
                                    .then(if (idx == 0) Modifier.focusRequester(entryFocus) else Modifier)
                                    .fillMaxWidth()
                                    .tvFocusBorder(cornerRadius = 10)
                                    .clickable {
                                        when {
                                            editMode -> toggleLocalSelection(src.localSourceId)
                                            revealedRow != null -> revealedRow = null
                                            else -> {
                                                viewModel.setListSourceTab(ListSourceTab.LOCAL)
                                                viewModel.setPortraitTab(PortraitTab.CHANNELS)
                                            }
                                        }
                                    }
                                    .padding(start = 12.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                if (editMode) {
                                    Checkbox(
                                        checked = src.localSourceId in selectedLocalIds,
                                        onCheckedChange = { toggleLocalSelection(src.localSourceId) },
                                        modifier = Modifier.tvFocusBorder(cornerRadius = 14, focusedScale = 1.15f)
                                    )
                                    Spacer(modifier = Modifier.width(4.dp))
                                }
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        src.name.ifEmpty { localListFallbackName },
                                        color = MaterialTheme.colorScheme.onSurface,
                                        fontSize = 15.sp,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Text(
                                            stringResource(R.string.aptv_channels_count, src.channelCount),
                                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            fontSize = 12.sp
                                        )
                                        Spacer(modifier = Modifier.width(8.dp))
                                        Icon(
                                            Icons.Default.CheckCircle,
                                            contentDescription = null,
                                            tint = if (src.enabled) tvPalette.success
                                            else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.4f),
                                            modifier = Modifier.size(13.dp)
                                        )
                                    }
                                }
                                if (!editMode) {
                                    // 启停开关：关掉后该条目的频道不出现在本地列表里，数据保留
                                    CompactSwitch(
                                        checked = src.enabled,
                                        onCheckedChange = { viewModel.setLocalSourceEnabled(src.localSourceId, it) },
                                        modifier = Modifier.padding(end = 4.dp)
                                    )
                                    SourceMoreButton(
                                        expanded = menuOpen,
                                        onExpandedChange = { menuOpen = it }
                                    ) {
                                        DropdownMenuItem(
                                            text = { Text("编辑") },
                                            leadingIcon = { Icon(Icons.Default.Edit, contentDescription = null) },
                                            onClick = { menuOpen = false; editLocalSource = src }
                                        )
                                        DropdownMenuItem(
                                            text = { Text(if (src.enabled) "停用" else "启用") },
                                            leadingIcon = { Icon(Icons.Default.PowerSettingsNew, contentDescription = null) },
                                            onClick = {
                                                menuOpen = false
                                                viewModel.setLocalSourceEnabled(src.localSourceId, !src.enabled)
                                            }
                                        )
                                        DropdownMenuItem(
                                            text = { Text("上移") },
                                            leadingIcon = { Icon(Icons.Default.ArrowUpward, contentDescription = null) },
                                            enabled = idx > 0,
                                            onClick = { menuOpen = false; viewModel.moveLocalSource(idx, idx - 1) }
                                        )
                                        DropdownMenuItem(
                                            text = { Text("下移") },
                                            leadingIcon = { Icon(Icons.Default.ArrowDownward, contentDescription = null) },
                                            enabled = idx < localSources.lastIndex,
                                            onClick = { menuOpen = false; viewModel.moveLocalSource(idx, idx + 1) }
                                        )
                                        DropdownMenuItem(
                                            text = { Text("导出为 M3U") },
                                            leadingIcon = { Icon(Icons.Default.FileDownload, contentDescription = null) },
                                            onClick = {
                                                menuOpen = false
                                                exportSources(listOf(src.localSourceId), emptyList())
                                            }
                                        )
                                        DropdownMenuItem(
                                            text = { Text("删除", color = MaterialTheme.colorScheme.error) },
                                            leadingIcon = {
                                                Icon(
                                                    Icons.Default.Delete,
                                                    contentDescription = null,
                                                    tint = MaterialTheme.colorScheme.error
                                                )
                                            },
                                            onClick = {
                                                menuOpen = false
                                                deleteLocalSourceId = src.localSourceId
                                                deleteLocalSourceName = deletedName
                                                deleteLocalSourceCount = src.channelCount
                                            }
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
            // 导入本地列表（原「打开播放列表」入口，卡片底部行）
            Row(
                modifier = Modifier
                    // 没有任何条目时由导入行充当内容区焦点入口，避免 UP 落点丢失
                    .then(if (localSources.isEmpty()) Modifier.focusRequester(entryFocus) else Modifier)
                    .fillMaxWidth()
                    .tvFocusBorder(cornerRadius = 10)
                    .clickable {
                        if (!viewModel.isSafAvailable()) viewModel.showFileBrowser()
                        else playlistLauncher.launch(arrayOf(
                            "application/x-mpegurl", "application/vnd.apple.mpegurl",
                            "audio/x-mpegurl", "video/x-mpegurl",
                            "text/plain", "application/octet-stream"
                        ))
                    }
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(
                    Icons.Default.PlaylistAdd,
                    contentDescription = null,
                    tint = tvPalette.accentGraphic,
                    modifier = Modifier.size(18.dp)
                )
                Spacer(modifier = Modifier.width(8.dp))
                Text(
                    stringResource(R.string.aptv_import_local),
                    color = tvPalette.accentText,
                    fontSize = 14.sp,
                    fontWeight = FontWeight.Medium
                )
            }
        }

        // 订阅源卡片（APTV 配置中心样式：名称/频道数/启停/删除）
        AptvSectionHeader(stringResource(R.string.aptv_group_sources))
        AptvGroupCard {
            if (sources.isEmpty()) {
                Text(
                    text = stringResource(R.string.aptv_no_sources),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 13.sp,
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp)
                )
            }
            sources.forEachIndexed { idx, s ->
                val name = s.name.ifEmpty { s.url.substringAfterLast('/').take(28) }
                val count = channels.count { it.source == s.url }
                val sourceKey = subSourceKey(s)
                key(sourceKey) {
                    var menuOpen by remember { mutableStateOf(false) }
                    ConfigSwipeRow(
                        rowKey = "sub:$sourceKey",
                        revealedRow = revealedRow,
                        onRevealedChange = { revealedRow = it },
                        enabled = !editMode,
                        actions = listOf(
                            ConfigRowAction(
                                label = "编辑",
                                icon = Icons.Default.Edit,
                                tint = Color.White,
                                background = tvPalette.accentFill
                            ) { editSubSource = idx to s },
                            ConfigRowAction(
                                label = "更多",
                                icon = Icons.Default.MoreVert,
                                tint = MaterialTheme.colorScheme.onSurface,
                                background = MaterialTheme.colorScheme.surfaceVariant
                            ) { menuOpen = true },
                            ConfigRowAction(
                                label = "删除",
                                icon = Icons.Default.Delete,
                                tint = Color.White,
                                background = MaterialTheme.colorScheme.error
                            ) { deleteTargetIdx = idx }
                        )
                    ) {
                        ConfigReorderRow(
                            index = idx,
                            count = sources.size,
                            enabled = !editMode,
                            onMove = { from, to -> viewModel.moveSource(from, to) }
                        ) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .tvFocusBorder(cornerRadius = 10)
                                    .clickable {
                                        when {
                                            editMode -> toggleSubSelection(sourceKey)
                                            revealedRow != null -> revealedRow = null
                                            else -> {
                                                viewModel.setListSourceTab(ListSourceTab.SUBSCRIPTION)
                                                viewModel.setSelectedSource(s.url)
                                                viewModel.setPortraitTab(PortraitTab.CHANNELS)
                                            }
                                        }
                                    }
                                    .padding(start = 12.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                if (editMode) {
                                    Checkbox(
                                        checked = sourceKey in selectedSubKeys,
                                        onCheckedChange = { toggleSubSelection(sourceKey) },
                                        modifier = Modifier.tvFocusBorder(cornerRadius = 14, focusedScale = 1.15f)
                                    )
                                    Spacer(modifier = Modifier.width(4.dp))
                                }
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        name,
                                        color = MaterialTheme.colorScheme.onSurface,
                                        fontSize = 15.sp,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Text(
                                            stringResource(R.string.aptv_channels_count, count),
                                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            fontSize = 12.sp
                                        )
                                        Spacer(modifier = Modifier.width(8.dp))
                                        Icon(
                                            Icons.Default.CheckCircle,
                                            contentDescription = null,
                                            tint = if (s.enabled) tvPalette.success
                                            else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.4f),
                                            modifier = Modifier.size(13.dp)
                                        )
                                    }
                                }
                                if (!editMode) {
                                    // 启停开关（APTV 配置的启停语义）
                                    CompactSwitch(
                                        checked = s.enabled,
                                        onCheckedChange = { viewModel.toggleSourceEnabled(idx, it) },
                                        modifier = Modifier.padding(end = 4.dp)
                                    )
                                    SourceMoreButton(
                                        expanded = menuOpen,
                                        onExpandedChange = { menuOpen = it }
                                    ) {
                                        DropdownMenuItem(
                                            text = { Text("编辑") },
                                            leadingIcon = { Icon(Icons.Default.Edit, contentDescription = null) },
                                            onClick = { menuOpen = false; editSubSource = idx to s }
                                        )
                                        DropdownMenuItem(
                                            text = { Text(if (s.enabled) "停用" else "启用") },
                                            leadingIcon = { Icon(Icons.Default.PowerSettingsNew, contentDescription = null) },
                                            onClick = {
                                                menuOpen = false
                                                viewModel.toggleSourceEnabled(idx, !s.enabled)
                                            }
                                        )
                                        DropdownMenuItem(
                                            text = { Text("上移") },
                                            leadingIcon = { Icon(Icons.Default.ArrowUpward, contentDescription = null) },
                                            enabled = idx > 0,
                                            onClick = { menuOpen = false; viewModel.moveSource(idx, idx - 1) }
                                        )
                                        DropdownMenuItem(
                                            text = { Text("下移") },
                                            leadingIcon = { Icon(Icons.Default.ArrowDownward, contentDescription = null) },
                                            enabled = idx < sources.lastIndex,
                                            onClick = { menuOpen = false; viewModel.moveSource(idx, idx + 1) }
                                        )
                                        DropdownMenuItem(
                                            text = { Text("导出为 M3U") },
                                            leadingIcon = { Icon(Icons.Default.FileDownload, contentDescription = null) },
                                            onClick = {
                                                menuOpen = false
                                                exportSources(emptyList(), listOf(s.url))
                                            }
                                        )
                                        DropdownMenuItem(
                                            text = { Text("删除", color = MaterialTheme.colorScheme.error) },
                                            leadingIcon = {
                                                Icon(
                                                    Icons.Default.Delete,
                                                    contentDescription = null,
                                                    tint = MaterialTheme.colorScheme.error
                                                )
                                            },
                                            onClick = { menuOpen = false; deleteTargetIdx = idx }
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
            // 添加订阅源（与 EPG 源统一：卡片内底部行）：打开三段式全屏表单
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .tvFocusBorder(cornerRadius = 10)
                    .clickable { showSourceForm = true }
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(
                    Icons.Default.Add,
                    contentDescription = null,
                    tint = tvPalette.accentGraphic,
                    modifier = Modifier.size(18.dp)
                )
                Spacer(modifier = Modifier.width(8.dp))
                Text(
                    "添加订阅源",
                    color = tvPalette.accentText,
                    fontSize = 14.sp,
                    fontWeight = FontWeight.Medium
                )
            }
        }

        // EPG 源（APTV 配置中心：订阅 EPG 的增删）
        AptvSectionHeader(stringResource(R.string.aptv_group_epg))
        AptvGroupCard {
            if (epgSources.isEmpty()) {
                Text(
                    text = stringResource(R.string.aptv_no_epg_sources),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 13.sp,
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp)
                )
            }
            epgSources.forEachIndexed { idx, e ->
                val name = e.name.ifEmpty { e.url.substringAfterLast('/').take(28) }
                key("epg:${e.url}:$idx") {
                    var menuOpen by remember { mutableStateOf(false) }
                    ConfigSwipeRow(
                        rowKey = "epg:$idx",
                        revealedRow = revealedRow,
                        onRevealedChange = { revealedRow = it },
                        enabled = !editMode,
                        actions = listOf(
                            ConfigRowAction(
                                label = "编辑",
                                icon = Icons.Default.Edit,
                                tint = Color.White,
                                background = tvPalette.accentFill
                            ) { editEpgSource = idx to e },
                            ConfigRowAction(
                                label = "更多",
                                icon = Icons.Default.MoreVert,
                                tint = MaterialTheme.colorScheme.onSurface,
                                background = MaterialTheme.colorScheme.surfaceVariant
                            ) { menuOpen = true },
                            ConfigRowAction(
                                label = "删除",
                                icon = Icons.Default.Delete,
                                tint = Color.White,
                                background = MaterialTheme.colorScheme.error
                            ) { deleteEpgIdx = idx }
                        )
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(start = 12.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    name,
                                    color = MaterialTheme.colorScheme.onSurface,
                                    fontSize = 15.sp,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                                Text(
                                    text = (e.lastUpdate ?: stringResource(R.string.aptv_epg_not_updated))
                                        .take(24),
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    fontSize = 12.sp
                                )
                            }
                            if (editMode) {
                                Icon(
                                    Icons.Default.Delete,
                                    contentDescription = "删除 EPG 源",
                                    tint = MaterialTheme.colorScheme.error,
                                    modifier = Modifier
                                        .size(22.dp)
                                        .tvFocusBorder(cornerRadius = 11, focusedScale = 1.25f)
                                        .clickable { deleteEpgIdx = idx }
                                )
                            } else {
                                SourceMoreButton(
                                    expanded = menuOpen,
                                    onExpandedChange = { menuOpen = it }
                                ) {
                                    DropdownMenuItem(
                                        text = { Text("编辑") },
                                        leadingIcon = { Icon(Icons.Default.Edit, contentDescription = null) },
                                        onClick = { menuOpen = false; editEpgSource = idx to e }
                                    )
                                    DropdownMenuItem(
                                        text = { Text("刷新节目单") },
                                        leadingIcon = { Icon(Icons.Default.Refresh, contentDescription = null) },
                                        onClick = { menuOpen = false; viewModel.reloadEpgSources() }
                                    )
                                    DropdownMenuItem(
                                        text = { Text("删除", color = MaterialTheme.colorScheme.error) },
                                        leadingIcon = {
                                            Icon(
                                                Icons.Default.Delete,
                                                contentDescription = null,
                                                tint = MaterialTheme.colorScheme.error
                                            )
                                        },
                                        onClick = { menuOpen = false; deleteEpgIdx = idx }
                                    )
                                }
                            }
                        }
                    }
                }
            }
            // 内联添加 EPG 源
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .tvFocusBorder(cornerRadius = 10)
                    .clickable { showEpgAddForm = !showEpgAddForm }
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(
                    Icons.Default.Add,
                    contentDescription = null,
                    tint = tvPalette.accentGraphic,
                    modifier = Modifier.size(18.dp)
                )
                Spacer(modifier = Modifier.width(8.dp))
                Text(
                    stringResource(R.string.aptv_add_epg),
                    color = tvPalette.accentText,
                    fontSize = 14.sp,
                    fontWeight = FontWeight.Medium
                )
            }
            if (showEpgAddForm) {
                androidx.compose.material3.TextField(
                    value = newEpgUrl,
                    onValueChange = { newEpgUrl = it },
                    placeholder = { Text(stringResource(R.string.aptv_epg_url_hint), fontSize = 14.sp) },
                    singleLine = true,
                    colors = androidx.compose.material3.TextFieldDefaults.colors(
                        focusedContainerColor = Color.Transparent,
                        unfocusedContainerColor = Color.Transparent,
                        focusedIndicatorColor = Color.Transparent,
                        unfocusedIndicatorColor = Color.Transparent,
                        cursorColor = tvPalette.accentText
                    ),
                    textStyle = androidx.compose.ui.text.TextStyle(
                        color = MaterialTheme.colorScheme.onSurface, fontSize = 14.sp
                    ),
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp).tvTextField()
                )
                androidx.compose.material3.TextField(
                    value = newEpgName,
                    onValueChange = { newEpgName = it },
                    placeholder = { Text(stringResource(R.string.aptv_epg_name_hint), fontSize = 14.sp) },
                    singleLine = true,
                    colors = androidx.compose.material3.TextFieldDefaults.colors(
                        focusedContainerColor = Color.Transparent,
                        unfocusedContainerColor = Color.Transparent,
                        focusedIndicatorColor = Color.Transparent,
                        unfocusedIndicatorColor = Color.Transparent,
                        cursorColor = tvPalette.accentText
                    ),
                    textStyle = androidx.compose.ui.text.TextStyle(
                        color = MaterialTheme.colorScheme.onSurface, fontSize = 14.sp
                    ),
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp).tvTextField()
                )
                Row(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp),
                    horizontalArrangement = Arrangement.End
                ) {
                    Text(
                        text = stringResource(R.string.aptv_action_add),
                        color = tvPalette.accentText,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.Medium,
                        modifier = Modifier
                            .tvFocusBorder(cornerRadius = 12)
                            .clickable {
                                viewModel.addEpgSource(newEpgUrl.trim(), newEpgName.trim())
                                newEpgUrl = ""
                                newEpgName = ""
                                showEpgAddForm = false
                            }
                            .padding(horizontal = 12.dp, vertical = 6.dp)
                    )
                }
            }
        }

        // WEB 管理端：本机起管理服务，用浏览器管理频道与订阅源。
        // 与频道列表空态里的「WEB 管理端」走同一条链路（openWebAdminPanel：开订阅源管理 + 起服务）。
        AptvSectionHeader("WEB 管理")
        AptvGroupCard {
            AptvRow(
                icon = Icons.Default.Language,
                title = "打开 WEB 管理端",
                subtitle = "在浏览器里管理频道与订阅源",
                onClick = { viewModel.openWebAdminPanel() }
            )
        }

    }

    // 删除确认（订阅源 / 本地列表 / EPG 源）：统一「删除后无法恢复」口径，取消在前
    val deleteSubSource = sources.getOrNull(deleteTargetIdx)
    if (deleteTargetIdx >= 0 && deleteSubSource != null) {
        val displayName = deleteSubSource.name.ifEmpty {
            deleteSubSource.url.substringAfterLast('/').take(28)
        }
        AptvAlertDialog(
            title = stringResource(R.string.aptv_delete_source_title),
            message = stringResource(R.string.aptv_delete_source_confirm, displayName),
            confirmText = stringResource(R.string.aptv_action_delete),
            dismissText = stringResource(R.string.aptv_action_cancel),
            destructive = true,
            onConfirm = {
                viewModel.deleteSource(deleteTargetIdx)
                deleteTargetIdx = -1
            },
            onDismiss = { deleteTargetIdx = -1 }
        )
    }
    if (deleteLocalSourceId.isNotEmpty()) {
        AptvAlertDialog(
            title = stringResource(R.string.aptv_delete_local_title),
            message = stringResource(
                R.string.aptv_delete_local_source_confirm,
                deleteLocalSourceName,
                deleteLocalSourceCount
            ),
            confirmText = stringResource(R.string.aptv_action_delete),
            dismissText = stringResource(R.string.aptv_action_cancel),
            destructive = true,
            onConfirm = {
                viewModel.deleteLocalSource(deleteLocalSourceId)
                deleteLocalSourceId = ""
            },
            onDismiss = { deleteLocalSourceId = "" }
        )
    }
    val deleteEpgSource = epgSources.getOrNull(deleteEpgIdx)
    if (deleteEpgIdx >= 0 && deleteEpgSource != null) {
        val displayName = deleteEpgSource.name.ifEmpty {
            deleteEpgSource.url.substringAfterLast('/').take(28)
        }
        AptvAlertDialog(
            title = stringResource(R.string.aptv_delete_epg_title),
            message = stringResource(R.string.aptv_delete_epg_confirm, displayName),
            confirmText = stringResource(R.string.aptv_action_delete),
            dismissText = stringResource(R.string.aptv_action_cancel),
            destructive = true,
            onConfirm = {
                viewModel.deleteEpgSource(deleteEpgIdx)
                deleteEpgIdx = -1
            },
            onDismiss = { deleteEpgIdx = -1 }
        )
    }

    // 批量删除：按类型分别确认（先本地列表，再订阅源）
    if (batchDeleteStage == 1) {
        AptvAlertDialog(
            title = stringResource(R.string.aptv_delete_local_title),
            message = stringResource(
                R.string.aptv_batch_delete_local_confirm,
                selectedLocalIds.size
            ),
            confirmText = stringResource(R.string.aptv_action_delete),
            dismissText = stringResource(R.string.aptv_action_cancel),
            destructive = true,
            onConfirm = {
                viewModel.deleteLocalSources(selectedLocalIds.toList())
                selectedLocalIds = emptySet()
                batchDeleteStage = if (selectedSubKeys.isNotEmpty()) 2 else 0
            },
            onDismiss = { batchDeleteStage = 0 }
        )
    }
    if (batchDeleteStage == 2) {
        AptvAlertDialog(
            title = stringResource(R.string.aptv_delete_source_title),
            message = stringResource(
                R.string.aptv_batch_delete_source_confirm,
                selectedSubKeys.size
            ),
            confirmText = stringResource(R.string.aptv_action_delete),
            dismissText = stringResource(R.string.aptv_action_cancel),
            destructive = true,
            onConfirm = {
                viewModel.deleteSourcesByKeys(selectedSubKeys)
                selectedSubKeys = emptySet()
                batchDeleteStage = 0
            },
            onDismiss = { batchDeleteStage = 0 }
        )
    }

    // 编辑弹窗
    editLocalSource?.let { target ->
        SourceEditDialog(
            title = "重命名本地列表",
            initialUrl = "",
            initialName = target.name,
            showUrl = false,
            onDismiss = { editLocalSource = null },
            onConfirm = { _, name ->
                viewModel.renameLocalSource(target.localSourceId, name)
                editLocalSource = null
            }
        )
    }
    editSubSource?.let { (idx, source) ->
        // 节目单地址：该订阅源按名称绑定的 EPG 源（没有则为空，保存时新建）
        val boundEpgIdx = epgSources.indexOfFirst { it.name.isNotBlank() && it.name == source.name }
        SourceEditFormPanel(
            viewModel = viewModel,
            editIndex = idx,
            initialUrl = source.url,
            initialName = source.name,
            initialEpgUrl = epgSources.getOrNull(boundEpgIdx)?.url.orEmpty(),
            epgSourceIndex = boundEpgIdx,
            onDismiss = { editSubSource = null }
        )
    }
    if (showSourceForm) {
        SourceEditFormPanel(
            viewModel = viewModel,
            onDismiss = { showSourceForm = false }
        )
    }
    editEpgSource?.let { (idx, source) ->
        SourceEditDialog(
            title = "编辑 EPG 源",
            initialUrl = source.url,
            initialName = source.name,
            onDismiss = { editEpgSource = null },
            onConfirm = { url, name ->
                viewModel.updateEpgSource(idx, url, name)
                editEpgSource = null
            }
        )
    }
    }   // Column / Box 闭合
    }   // CompositionLocalProvider（液态玻璃开关）闭合
}


// -----------------------------------------------------------------
// 配置页源卡片：左滑动作、长按拖拽排序、更多操作菜单、编辑弹窗
// -----------------------------------------------------------------

/** 左滑露出的单个动作 */
private data class ConfigRowAction(
    val label: String,
    val icon: androidx.compose.ui.graphics.vector.ImageVector,
    val tint: Color,
    val background: Color,
    val onClick: () -> Unit,
)

/**
 * APTV 式左滑动作行：动作条垫在行内容下方，横向拖动露出；同一时间只允许一行展开。
 * 横向拖拽只消费水平位移，不会和页面纵向滚动抢手势。
 */
@Composable
private fun ConfigSwipeRow(
    rowKey: String,
    revealedRow: String?,
    onRevealedChange: (String?) -> Unit,
    enabled: Boolean,
    actions: List<ConfigRowAction>,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit,
) {
    val density = LocalDensity.current
    val actionsWidthPx = with(density) { (64.dp * actions.size).toPx() }
    var dragOffset by remember { mutableFloatStateOf(0f) }
    val revealed = enabled && revealedRow == rowKey
    val base by animateFloatAsState(
        targetValue = if (revealed) -actionsWidthPx else 0f,
        label = "configSwipeOffset"
    )
    LaunchedEffect(enabled) {
        if (!enabled) dragOffset = 0f
    }

    Box(modifier = modifier.fillMaxWidth()) {
        // 动作条：垫在行内容下面，内容左移后露出
        Row(
            modifier = Modifier.matchParentSize(),
            horizontalArrangement = Arrangement.End
        ) {
            actions.forEach { action ->
                Column(
                    modifier = Modifier
                        .width(64.dp)
                        .fillMaxHeight()
                        .background(action.background)
                        .clickable {
                            onRevealedChange(null)
                            action.onClick()
                        },
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.Center
                ) {
                    Icon(
                        action.icon,
                        contentDescription = action.label,
                        tint = action.tint,
                        modifier = Modifier.size(18.dp)
                    )
                    Spacer(modifier = Modifier.height(2.dp))
                    Text(action.label, color = action.tint, fontSize = 11.sp)
                }
            }
        }
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .offset {
                    IntOffset(
                        (base + dragOffset).coerceIn(-actionsWidthPx, 0f).roundToInt(),
                        0
                    )
                }
                // 不透明行底：左滑时遮住下面的动作条
                .background(MaterialTheme.colorScheme.surface)
                .then(
                    if (!enabled) Modifier
                    else Modifier.draggable(
                        state = rememberDraggableState { delta ->
                            dragOffset = (dragOffset + delta).coerceIn(-actionsWidthPx, 0f)
                        },
                        orientation = Orientation.Horizontal,
                        onDragStopped = {
                            val open = (base + dragOffset) < -actionsWidthPx / 2f
                            dragOffset = 0f
                            onRevealedChange(if (open) rowKey else null)
                        }
                    )
                )
        ) {
            content()
        }
    }
}

/**
 * 长按拖拽排序容器：拖起后行跟随手指，松手按位移换算目标下标并回调。
 * 竖屏触屏用拖拽；TV 遥控器用「更多操作」里的上移/下移，二者等价。
 */
@Composable
private fun ConfigReorderRow(
    index: Int,
    count: Int,
    enabled: Boolean,
    onMove: (Int, Int) -> Unit,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit,
) {
    var dragDy by remember { mutableFloatStateOf(0f) }
    var dragging by remember { mutableStateOf(false) }
    var rowHeight by remember { mutableIntStateOf(0) }
    val currentIndex by rememberUpdatedState(index)
    val currentCount by rememberUpdatedState(count)
    val currentOnMove by rememberUpdatedState(onMove)

    Box(
        modifier = modifier
            .zIndex(if (dragging) 1f else 0f)
            .graphicsLayer { translationY = dragDy }
            .onSizeChanged { rowHeight = it.height }
            .pointerInput(enabled, index) {
                if (!enabled) return@pointerInput
                detectDragGesturesAfterLongPress(
                    onDragStart = {
                        dragging = true
                        dragDy = 0f
                    },
                    onDrag = { change, amount ->
                        change.consume()
                        dragDy += amount.y
                    },
                    onDragEnd = {
                        val step = if (rowHeight > 0) rowHeight.toFloat() else 1f
                        val shift = (dragDy / step).roundToInt()
                        val target = (currentIndex + shift)
                            .coerceIn(0, (currentCount - 1).coerceAtLeast(0))
                        dragging = false
                        dragDy = 0f
                        if (target != currentIndex) currentOnMove(currentIndex, target)
                    },
                    onDragCancel = {
                        dragging = false
                        dragDy = 0f
                    }
                )
            }
    ) {
        content()
    }
}

/** 行尾「更多操作」入口：遥控器/无障碍用户的等价显式入口 */
@Composable
private fun SourceMoreButton(
    expanded: Boolean,
    onExpandedChange: (Boolean) -> Unit,
    menu: @Composable androidx.compose.foundation.layout.ColumnScope.() -> Unit,
) {
    Box {
        Icon(
            Icons.Default.MoreVert,
            contentDescription = "更多操作",
            tint = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier
                .size(30.dp)
                .tvFocusBorder(cornerRadius = 15, focusedScale = 1.15f)
                .clickable { onExpandedChange(true) }
                .padding(5.dp)
        )
        DropdownMenu(
            expanded = expanded,
            onDismissRequest = { onExpandedChange(false) }
        ) {
            menu()
        }
    }
}

/** 源编辑弹窗：订阅源/EPG 源改 URL 与名称，本地列表只改名称 */
@Composable
internal fun SourceEditDialog(
    title: String,
    initialUrl: String,
    initialName: String,
    showUrl: Boolean = true,
    onDismiss: () -> Unit,
    onConfirm: (url: String, name: String) -> Unit,
) {
    var url by remember { mutableStateOf(initialUrl) }
    var name by remember { mutableStateOf(initialName) }
    val canSave = if (showUrl) url.isNotBlank() else name.isNotBlank()
    // 同窗口浮层（原为独立 Dialog 窗口 + 不透明 Surface）：卡片换成玻璃，
    // 宿主存在时能采样背景；无宿主时退回平台 Dialog
    GlassDialog(
        onDismiss = onDismiss,
        cardModifier = Modifier.fillMaxWidth().padding(horizontal = 32.dp),
        platformDefaultWidth = true
    ) {
        GlassDialogCard(
            cornerRadius = 16.dp,
            contentPadding = androidx.compose.foundation.layout.PaddingValues(20.dp),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(modifier = Modifier.fillMaxWidth()) {
                Text(
                    text = title,
                    fontSize = 17.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = MaterialTheme.colorScheme.onSurface
                )
                Spacer(modifier = Modifier.height(12.dp))
                if (showUrl) {
                    OutlinedTextField(
                        value = url,
                        onValueChange = { url = it },
                        label = { Text("URL") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().tvTextField()
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                }
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it },
                    label = { Text("名称") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth().tvTextField()
                )
                Spacer(modifier = Modifier.height(16.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.End,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = stringResource(R.string.aptv_action_cancel),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 15.sp,
                        modifier = Modifier
                            .clickable(onClick = onDismiss)
                            .padding(horizontal = 12.dp, vertical = 8.dp)
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                    Text(
                        text = "保存",
                        color = if (canSave) tvPalette.accentText
                        else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.4f),
                        fontSize = 15.sp,
                        fontWeight = FontWeight.Medium,
                        modifier = Modifier
                            .clickable(enabled = canSave) { onConfirm(url.trim(), name.trim()) }
                            .padding(horizontal = 12.dp, vertical = 8.dp)
                    )
                }
            }
        }
    }
}


// -----------------------------------------------------------------
// 工具页（频道工具 / 文件 / 播放工具 三组；源管理已迁到「配置」页）
// -----------------------------------------------------------------

@Composable
internal fun PortraitToolsScreen(
    viewModel: AppViewModel,
    videoLauncher: androidx.activity.result.ActivityResultLauncher<Array<String>>
) {
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    // 横屏（TV/平板）首页：面板入口走右侧详情路由（master-detail），竖屏走弹窗
    val isLandscape = androidx.compose.ui.platform.LocalConfiguration.current.orientation ==
        android.content.res.Configuration.ORIENTATION_LANDSCAPE
    // 底栏 TAB 的 UP 落点：源管理搬走后，工具页首项是「频道工具」的第一行
    val entryFocus = remember { FocusRequester() }
    DisposableEffect(Unit) {
        HomeContentFocusEntry.register(PortraitTab.TOOLS, entryFocus)
        onDispose { HomeContentFocusEntry.unregister(PortraitTab.TOOLS, entryFocus) }
    }

    // 与设置页一致：玻璃卡片组件读取 LocalLiquidGlass，需在本页提供开关值
    androidx.compose.runtime.CompositionLocalProvider(LocalLiquidGlass provides liquidGlass) {
    Box(modifier = Modifier.fillMaxSize()) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            // 底部让出悬浮 Tab 栏高度，滚到末尾不留占位空白
            .padding(bottom = 96.dp)
            // 不铺不透明底：透出内容区的环境画布（深/浅渐变+光斑）
            .verticalScroll(rememberScrollState())
    ) {
        Text(
            text = stringResource(R.string.tab_tools),
            color = MaterialTheme.colorScheme.onBackground,
            fontSize = 26.sp,
            fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp)
        )

        // 频道工具（扫描/导出等与频道内容相关的操作）
        AptvSectionHeader(stringResource(R.string.aptv_group_channel_tools))
        AptvGroupCard {
            AptvRow(Icons.Default.WifiTethering, stringResource(R.string.tools_url_scan), stringResource(R.string.tools_url_scan_desc), modifier = Modifier.focusRequester(entryFocus)) {
                splitDetailOrToggle(isLandscape, viewModel.scanPanelOpen, { ScanPanel(viewModel = viewModel) }) { viewModel.toggleScanPanel() }
            }
            AptvRow(Icons.Default.Save, stringResource(R.string.tools_save_as_m3u), stringResource(R.string.tools_save_as_m3u_desc)) {
                viewModel.saveAsM3u()
            }
            AptvRow(Icons.Default.CompareArrows, stringResource(R.string.settings_mapping), stringResource(R.string.settings_mapping_desc)) {
                splitDetailOrToggle(isLandscape, viewModel.mappingPanelOpen, { MappingPanel(viewModel = viewModel) }) { viewModel.toggleMappingPanel() }
            }
            AptvRow(Icons.Default.Wifi, stringResource(R.string.settings_network), stringResource(R.string.settings_network_desc)) {
                splitDetailOrToggle(isLandscape, viewModel.networkPanelOpen, { NetworkPanel(viewModel = viewModel) }) { viewModel.toggleNetworkPanel() }
            }
        }

        // 文件分组（原工具功能保留，入口移到此处）
        AptvSectionHeader(stringResource(R.string.tools_file))
        AptvGroupCard {
            AptvRow(Icons.Default.VideoLibrary, stringResource(R.string.tools_open_local_file), subtitle = LOCAL_MEDIA_IMPORT_HINT) {
                if (!viewModel.isSafAvailable()) viewModel.showMediaFileBrowser()
                else videoLauncher.launch(arrayOf("video/*", "audio/*", "application/x-matroska", "application/octet-stream"))
            }
            AptvRow(Icons.Default.Folder, stringResource(R.string.tools_open_local_folder), stringResource(R.string.tools_open_local_folder_desc)) {
                viewModel.requestLocalFolderPicker()
            }
            AptvRow(Icons.Default.Link, stringResource(R.string.tools_open_network_stream), stringResource(R.string.tools_open_network_stream_desc)) {
                splitDetailOrToggle(isLandscape, viewModel.openUrlDialogOpen, { OpenUrlPanelContent(viewModel) }) { viewModel.toggleOpenUrlDialog() }
            }
            AptvRow(Icons.Default.History, stringResource(R.string.tools_recent), stringResource(R.string.tools_recent_desc)) {
                splitDetailOrToggle(isLandscape, viewModel.recentPanelOpen, { RecentFilesPanel(viewModel = viewModel) }) { viewModel.toggleRecentPanel() }
            }
        }

        // 播放工具（唯一实现在播放工具面板里：这里只留入口，不再把同一批条目抄一份）
        AptvSectionHeader(stringResource(R.string.aptv_group_player_tools))
        AptvGroupCard {
            AptvRow(
                Icons.Default.PlayCircle,
                stringResource(R.string.aptv_player_tools),
                subtitle = "EPG 时间线 / 搜索 / 续播 / 书签 / 提醒 / 切片 / 歌词"
            ) {
                splitDetailOrToggle(
                    isLandscape,
                    viewModel.playerToolsOpen,
                    { PlayerToolsPanel(viewModel = viewModel) }
                ) { viewModel.togglePlayerToolsPanel() }
            }
        }
    }
    }   // Column / Box 闭合
    }   // CompositionLocalProvider（液态玻璃开关）闭合
}


// -----------------------------------------------------------------
// 设置内容（竖屏 Tab，APTV/iOS 分组卡片式）
@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun PortraitSettingsContent(viewModel: AppViewModel) {
    val themeMode by viewModel.themeMode.collectAsState()
    val autoResume by viewModel.autoResume.collectAsState()
    val playerType by viewModel.playerType.collectAsState()
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    val bootStart by viewModel.bootStart.collectAsState()
    val bottomBarStyle by viewModel.bottomBarStyle.collectAsState()
    val screenSaverEnabled by viewModel.screenSaverEnabled.collectAsState()
    val screenSaverTimeout by viewModel.screenSaverTimeoutMinutes.collectAsState()
    val githubProxyEnabled by viewModel.githubProxyEnabled.collectAsState()
    val githubProxySelected by viewModel.githubProxySelected.collectAsState()
    val logLevel by viewModel.logLevel.collectAsState()
    val uiModePref by viewModel.uiModePref.collectAsState()
    val currentUiMode by viewModel.uiMode.collectAsState()
    // 频道显示开关（首页频道卡片信息，默认全开）
    val channelShowLatency by viewModel.channelShowLatency.collectAsState()
    val channelShowResolution by viewModel.channelShowResolution.collectAsState()
    val channelShowGroupBadge by viewModel.channelShowGroupBadge.collectAsState()
    val channelShowThumbnail by viewModel.channelShowThumbnail.collectAsState()
    // 版本号：安卓 versionName 由 core/version.py 的 CURRENT_VERSION 生成，二者一致
    val appVersion = remember { viewModel.getCurrentVersion() }
    val updateState by viewModel.updateState.collectAsState()
    // 项目主页等跳转用（在组合内取一次，供非组合回调复用）
    val appContext = LocalContext.current
    val isMpv = playerType == PlayerType.MPV
    // 横屏（TV/平板）首页：面板入口走右侧详情路由（master-detail），竖屏走弹窗
    val isLandscape = androidx.compose.ui.platform.LocalConfiguration.current.orientation ==
        android.content.res.Configuration.ORIENTATION_LANDSCAPE

    // 底栏 TAB 的 UP 落点 + 详情关闭后的焦点回归：设置列表每一行都挂 FocusRequester。
    // - 底栏居中悬浮、正上方是 Mini 播放条，几何 UP 永远只会回到播放条，入口必须显式注册；
    // - BACK 关闭右侧详情后，焦点回到「进入详情前那一行」，而不是永远回第一项。
    val rowFocuses = remember { List(29) { FocusRequester() } }
    val rowBrings = remember { List(29) { BringIntoViewRequester() } }
    var showLogoSourcePanel by remember { mutableStateOf(false) }
    // 竖屏二级页状态：必须提到滚动列之外，整页页层才能铺满内容区；
    // 放在设置行内部时会被设置卡片的布局约束裁住（整页只占一行高度）。
    var showUiModePage by remember { mutableStateOf(false) }
    var showScreenSaverPage by remember { mutableStateOf(false) }
    var showLogLevelPage by remember { mutableStateOf(false) }
    var showGlassPage by remember { mutableStateOf(false) }
    // 恢复所有设置：二次确认（只重置播放相关偏好，不动频道/订阅源/收藏）
    var showResetSettingsConfirm by remember { mutableStateOf(false) }
    var lastFocusedRow by remember { mutableStateOf(0) }
    val scrollScope = rememberCoroutineScope()
    // 行序号与 PC 端三页签对齐：
    // 0-4 外观（主题/界面模式/全屏底栏样式/液态玻璃/玻璃效果），
    // 5-10 通用（续播/自启/屏保/屏保等待/日志等级/关于），
    // 11-14 频道显示（延迟/分辨率帧率/分组角标/预览图），
    // 15-21 播放设置（播放器/视频/音频/字幕/播放设置/截图/视图），
    // 22-24 网络（网络增强/局域网同步/GitHub 加速代理），
    // 25 台标，
    // 26-28 关于与支持（检查更新/项目主页/恢复所有设置）
    // 显式接管上下键：目标行在可视区外时几何焦点搜索命中不了（整列滚动的视口外节点），
    // 只靠 bringIntoView 会「先要焦点再滚动」形成死锁，到了「视图设置」就停住。
    fun moveRowFocus(from: Int, dir: Int) {
        scrollScope.launch {
            var target = from + dir
            while (target in rowFocuses.indices) {
                val moved = runCatching {
                    rowBrings[target].bringIntoView()
                    rowFocuses[target].requestFocus()
                }.isSuccess
                if (moved) return@launch
                target += dir
            }
        }
    }
    fun rowModifier(index: Int): Modifier = Modifier
        .focusRequester(rowFocuses[index])
        .bringIntoViewRequester(rowBrings[index])
        .onFocusChanged {
            if (it.isFocused) {
                lastFocusedRow = index
                // 行比窗口高时，方向键移动后把该行滚进可视区
                scrollScope.launch { rowBrings[index].bringIntoView() }
            }
        }
        .onPreviewKeyEvent { ev ->
            if (ev.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
            val dir = when (ev.key) {
                Key.DirectionDown -> 1
                Key.DirectionUp -> -1
                else -> return@onPreviewKeyEvent false
            }
            if (index + dir !in rowFocuses.indices) return@onPreviewKeyEvent false
            moveRowFocus(index, dir)
            true
        }
    var contentHasFocus by remember { mutableStateOf(false) }
    var detailWasOpen by remember { mutableStateOf(false) }
    val entryFocus = rowFocuses[0]
    DisposableEffect(Unit) {
        HomeContentFocusEntry.register(PortraitTab.SETTINGS, entryFocus)
        onDispose { HomeContentFocusEntry.unregister(PortraitTab.SETTINGS, entryFocus) }
    }
    // 右侧详情面板关闭后把焦点还回进入前那一行；已有聚焦项时不抢占
    val detailOpen = LandscapeSplitDetail.stack.isNotEmpty()
    LaunchedEffect(detailOpen) {
        if (detailOpen) {
            detailWasOpen = true
            return@LaunchedEffect
        }
        if (!detailWasOpen) return@LaunchedEffect
        detailWasOpen = false
        // 详情关闭会移除焦点节点、焦点被清空；节点回收有延迟，多次重试避免单次 requestFocus 落空
        delay(60)
        if (contentHasFocus) return@LaunchedEffect
        repeat(10) { attempt ->
            if (attempt > 0) delay(80)
            if (runCatching { rowFocuses[lastFocusedRow].requestFocus() }.isSuccess) {
                return@LaunchedEffect
            }
        }
    }

    androidx.compose.runtime.CompositionLocalProvider(LocalLiquidGlass provides liquidGlass) {
    // 用整列滚动而不是 LazyColumn：设置行数固定（22 行），一次性组合能保证分组之间
    // 没有「尚未组合的间隙」，遥控器 UP/DOWN 可在整列中连续移动；LazyColumn 跨 item
    // 的焦点搜索在未组合区域会断裂，焦点会从「开机自启」直接逃逸到底栏。
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .onFocusChanged { contentHasFocus = it.hasFocus }
    ) {
        Text(
            text = stringResource(R.string.tab_settings),
            color = MaterialTheme.colorScheme.onBackground,
            fontSize = 26.sp,
            fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp)
        )

        // ===== 外观：主题、界面形态与玻璃材质 =====
        AptvSectionHeader("外观")
        AptvGroupCard {
                val themeLabel = when (themeMode) { "light" -> stringResource(R.string.settings_theme_light); "system" -> stringResource(R.string.settings_theme_system); else -> stringResource(R.string.settings_theme_dark) }
                AptvRow(
                    Icons.Default.DarkMode,
                    stringResource(R.string.settings_theme),
                    value = themeLabel,
                    modifier = rowModifier(0)
                ) {
                    val next = when (themeMode) { "dark" -> "light"; "light" -> "system"; else -> "dark" }
                    viewModel.setThemeMode(next)
                }
                // 界面模式：点开进二级页选「自动 / 手机 / 平板 / TV」，不再弹小窗
                AptvRow(
                    Icons.Default.Devices,
                    "界面模式",
                    value = if (uiModePref == UiModePreference.AUTO)
                        "自动 · 当前${currentUiMode.displayName}"
                    else "手动 · 强制${uiModePref.label.removePrefix("强制")}",
                    modifier = rowModifier(1)
                ) {
                    openSettingsSecondaryPage(isLandscape, { showUiModePage = it }) { onBack ->
                        UiModePage(viewModel = viewModel, current = uiModePref, onBack = onBack)
                    }
                }
                // 横屏全屏播放页底栏布局样式：本行只显示当前样式名，
                // 点击进选择页（横屏推右侧详情区、竖屏整页，与其它设置面板同一套路由）
                AptvRow(
                    Icons.Default.AspectRatio,
                    "全屏底栏样式",
                    value = TV_BOTTOM_BAR_STYLES.firstOrNull { it.first == bottomBarStyle }?.second
                        ?: "信息详情式",
                    modifier = rowModifier(2)
                ) {
                    splitDetailOrToggle(
                        isLandscape,
                        viewModel.bottomBarStylePickerOpen,
                        { BottomBarStylePanel(viewModel = viewModel) }
                    ) { viewModel.toggleBottomBarStylePicker() }
                }
                AptvSwitchRow(Icons.Default.AutoAwesome, "液态玻璃", checked = liquidGlass, onCheckedChange = { viewModel.setLiquidGlass(it) }, modifier = rowModifier(3))
                // 玻璃效果：材质各项（透明度/霜层/高光/描边/厚度/模糊/折射/衬底等）的二级页入口
                AptvRow(
                    Icons.Default.BlurOn,
                    "玻璃效果",
                    value = if (com.iptv.scanner.editor.pro.ui.theme.GlassTuning.light.isDefault &&
                        com.iptv.scanner.editor.pro.ui.theme.GlassTuning.dark.isDefault
                    ) "默认" else "已调整",
                    modifier = rowModifier(4)
                ) {
                    openSettingsSecondaryPage(isLandscape, { showGlassPage = it }) { onBack ->
                        GlassEffectPage(viewModel = viewModel, onBack = onBack)
                    }
                }
            }

        // ===== 通用：启动、屏保与日志（与 PC「常规」页签一致）=====
        AptvSectionHeader("通用")
        AptvGroupCard {
                AptvRow(Icons.Default.Replay, stringResource(R.string.settings_auto_resume), value = if (autoResume) stringResource(R.string.settings_enabled) else stringResource(R.string.settings_disabled), modifier = rowModifier(5)) {
                    viewModel.setAutoResume(!autoResume)
                }
                AptvSwitchRow(Icons.Default.PowerSettingsNew, "开机自启动", checked = bootStart, onCheckedChange = { viewModel.setBootStart(it) }, modifier = rowModifier(6))
                AptvSwitchRow(
                    Icons.Default.Bedtime,
                    "屏保",
                    checked = screenSaverEnabled,
                    onCheckedChange = { viewModel.setScreenSaverEnabled(it) },
                    modifier = rowModifier(7)
                )
                // 屏保等待：多个候选取值，进二级页按列表选（不再点击循环）
                AptvRow(
                    Icons.Default.Schedule,
                    "屏保等待",
                    value = "$screenSaverTimeout 分钟",
                    disabled = !screenSaverEnabled,
                    modifier = rowModifier(8)
                ) {
                    openSettingsSecondaryPage(isLandscape, { showScreenSaverPage = it }) { onBack ->
                        ScreenSaverTimeoutPage(
                            current = screenSaverTimeout,
                            onPick = { viewModel.setScreenSaverTimeoutMinutes(it) },
                            onBack = onBack
                        )
                    }
                }
                // 日志等级：同样进二级页选
                AptvRow(Icons.Default.Tune, stringResource(R.string.settings_log_level), value = when (logLevel) {
                    "debug" -> "调试"
                    "warn" -> "警告"
                    "error" -> "错误"
                    else -> "信息"
                }, modifier = rowModifier(9)) {
                    openSettingsSecondaryPage(isLandscape, { showLogLevelPage = it }) { onBack ->
                        LogLevelPage(
                            current = logLevel,
                            onPick = { viewModel.setLogLevel(it) },
                            onBack = onBack
                        )
                    }
                }
                AptvRow(
                    Icons.Default.Info,
                    stringResource(R.string.settings_about),
                    value = "v$appVersion",
                    modifier = rowModifier(10)
                ) {
                    splitDetailOrToggle(isLandscape, viewModel.aboutPanelOpen, { AboutPanel(viewModel = viewModel) }) { viewModel.toggleAboutPanel() }
                }
            }

        // ===== 频道显示：首页频道卡片的信息开关（关掉后对应信息整块不占位）=====
        AptvSectionHeader("频道显示")
        AptvGroupCard {
            AptvSwitchRow(
                Icons.Default.Speed,
                "显示延迟",
                checked = channelShowLatency,
                onCheckedChange = { viewModel.setChannelShowLatency(it) },
                modifier = rowModifier(11)
            )
            AptvSwitchRow(
                Icons.Default.HighQuality,
                "显示分辨率与帧率",
                checked = channelShowResolution,
                onCheckedChange = { viewModel.setChannelShowResolution(it) },
                modifier = rowModifier(12)
            )
            AptvSwitchRow(
                Icons.Default.Label,
                "显示分组角标",
                checked = channelShowGroupBadge,
                onCheckedChange = { viewModel.setChannelShowGroupBadge(it) },
                modifier = rowModifier(13)
            )
            AptvSwitchRow(
                Icons.Default.Image,
                "显示预览图",
                checked = channelShowThumbnail,
                onCheckedChange = { viewModel.setChannelShowThumbnail(it) },
                modifier = rowModifier(14)
            )
        }

        // ===== 播放设置：与 PC「播放设置」页签一致 =====
        AptvSectionHeader(stringResource(R.string.settings_group_playback))
        AptvGroupCard {
            AptvRow(Icons.Default.PlayCircle, stringResource(R.string.settings_player), value = playerType.displayName, modifier = rowModifier(15)) {
                splitDetailOrToggle(isLandscape, viewModel.playerSettingsOpen, { PlayerSettingsPanel(viewModel = viewModel) }) { viewModel.togglePlayerSettings() }
            }
            AptvRow(Icons.Default.Tv, stringResource(R.string.settings_video), modifier = rowModifier(16)) {
                splitDetailOrToggle(isLandscape, viewModel.videoSettingsOpen, { VideoSettingsPanel(viewModel = viewModel) }) { viewModel.toggleVideoSettings() }
            }
            AptvRow(Icons.Default.VolumeUp, stringResource(R.string.settings_audio), modifier = rowModifier(17)) {
                splitDetailOrToggle(isLandscape, viewModel.audioSettingsOpen, { AudioSettingsPanel(viewModel = viewModel) }) { viewModel.toggleAudioSettings() }
            }
            AptvRow(Icons.Default.Subtitles, stringResource(R.string.settings_subtitle), disabled = !isMpv, modifier = rowModifier(18)) {
                splitDetailOrToggle(isLandscape, viewModel.subtitleSettingsOpen, { SubtitleSettingsPanel(viewModel = viewModel) }) { viewModel.toggleSubtitleSettings() }
            }
            AptvRow(Icons.Default.Tune, stringResource(R.string.settings_playback_settings), modifier = rowModifier(19)) {
                splitDetailOrToggle(isLandscape, viewModel.playbackPanelOpen, { PlaybackPanel(viewModel = viewModel) }) { viewModel.togglePlaybackPanel() }
            }
            AptvRow(Icons.Default.PhotoCamera, stringResource(R.string.settings_screenshot), disabled = !isMpv, modifier = rowModifier(20)) {
                splitDetailOrToggle(isLandscape, viewModel.screenshotPanelOpen, { ScreenshotPanel(viewModel = viewModel) }) { viewModel.toggleScreenshotPanel() }
            }
            AptvRow(Icons.Default.Wallpaper, stringResource(R.string.settings_view), modifier = rowModifier(21)) {
                splitDetailOrToggle(isLandscape, viewModel.viewSettingsOpen, { ViewSettingsPanel(viewModel = viewModel) }) { viewModel.toggleViewSettings() }
            }
        }

        // ===== 网络：连接/代理/同步相关（与 PC「网络」页签一致；频道映射入口在工具页）=====
        AptvSectionHeader(stringResource(R.string.settings_group_network))
        AptvGroupCard {
            AptvRow(Icons.Default.Wifi, stringResource(R.string.settings_network), modifier = rowModifier(22)) {
                splitDetailOrToggle(isLandscape, viewModel.networkPanelOpen, { NetworkPanel(viewModel = viewModel) }) { viewModel.toggleNetworkPanel() }
            }
            AptvRow(
                Icons.Default.SyncAlt,
                "局域网同步",
                "收藏与订阅源 / 多端同步",
                modifier = rowModifier(23)
            ) {
                splitDetailOrToggle(
                    isLandscape,
                    viewModel.lanSyncPanelOpen,
                    { LanSyncPanel(viewModel = viewModel) }
                ) { viewModel.toggleLanSyncPanel() }
            }
            AptvRow(
                Icons.Default.CloudSync,
                "GitHub 加速代理",
                value = if (githubProxyEnabled) "已开启 · $githubProxySelected" else "已关闭",
                modifier = rowModifier(24)
            ) {
                splitDetailOrToggle(
                    isLandscape,
                    viewModel.githubProxyPanelOpen,
                    { GithubProxyPanel(viewModel = viewModel) }
                ) { viewModel.toggleGithubProxyPanel() }
            }
        }

        // ===== 台标：来源选择与兜底顺序（配置与 PC 端互通）=====
        AptvSectionHeader("台标")
        AptvGroupCard {
            AptvRow(
                Icons.Default.Image,
                "台标来源",
                value = "本地 / M3U / EPG / 规则",
                modifier = rowModifier(25)
            ) {
                openSettingsSecondaryPage(isLandscape, { showLogoSourcePanel = it }) { onBack ->
                    LogoSourcePanel(viewModel = viewModel, onClose = onBack)
                }
            }
        }

        // ===== 关于与支持：版本检查 / 项目主页 / 恢复所有设置 =====
        AptvSectionHeader("关于与支持")
        AptvGroupCard {
            val updateLabel = when (val st = updateState) {
                is UpdateState.Checking -> "检查中…"
                is UpdateState.UpToDate -> "已是最新"
                is UpdateState.UpdateAvailable -> "发现 v${st.latestVersion}"
                is UpdateState.Error -> "检查失败"
                else -> "点击检查"
            }
            AptvRow(
                Icons.Default.SystemUpdate,
                "检查更新",
                value = updateLabel,
                modifier = rowModifier(26)
            ) {
                viewModel.checkForUpdates(auto = false)
            }
            AptvRowDivider()
            AptvRow(
                Icons.Default.Language,
                "项目主页",
                value = "GitHub",
                modifier = rowModifier(27)
            ) {
                runCatching {
                    appContext.startActivity(
                        Intent(
                            Intent.ACTION_VIEW,
                            Uri.parse("https://github.com/sumingyd/guangyu")
                        )
                    )
                }.onFailure { viewModel.showOsd("打不开项目主页", "请检查是否安装了浏览器") }
            }
            AptvRowDivider()
            // 恢复所有设置：红字行 + 二次确认（只重置偏好，不动频道数据）
            Row(
                modifier = rowModifier(28)
                    .fillMaxWidth()
                    .tvFocusBorder()
                    .clickable { showResetSettingsConfirm = true }
                    .padding(horizontal = 12.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Box(
                    modifier = Modifier
                        .size(28.dp)
                        .clip(RoundedCornerShape(7.dp))
                        .background(MaterialTheme.colorScheme.error.copy(alpha = 0.16f)),
                    contentAlignment = Alignment.Center
                ) {
                    Icon(
                        Icons.Default.Restore,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.error,
                        modifier = Modifier.size(16.dp)
                    )
                }
                Spacer(modifier = Modifier.width(12.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "恢复所有设置",
                        color = MaterialTheme.colorScheme.error,
                        fontSize = 15.sp
                    )
                    Text(
                        text = "重置播放相关偏好，频道与订阅源不受影响",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 12.sp
                    )
                }
            }
        }
        // 悬浮底栏遮挡预留（原 LazyColumn contentPadding(bottom = 130.dp)）
        Spacer(modifier = Modifier.height(130.dp))
    }
    }

    if (showResetSettingsConfirm) {
        AptvAlertDialog(
            title = "恢复所有设置",
            message = "将把播放相关偏好重置为默认值（画质、解码、字幕、播放器参数等）。" +
                "不会删除频道、订阅源、EPG 源、收藏与历史记录。",
            confirmText = "恢复",
            dismissText = "取消",
            destructive = true,
            onConfirm = {
                showResetSettingsConfirm = false
                viewModel.resetPlayerSettings()
            },
            onDismiss = { showResetSettingsConfirm = false }
        )
    }

    // 竖屏二级页：渲染在滚动列之外，整页铺满内容区（与一级界面同一窗口、状态栏沿用一级外观）
    if (showUiModePage) {
        SettingsFullPage(onDismiss = { showUiModePage = false }) {
            UiModePage(viewModel = viewModel, current = uiModePref, onBack = { showUiModePage = false })
        }
    }
    if (showScreenSaverPage) {
        SettingsFullPage(onDismiss = { showScreenSaverPage = false }) {
            ScreenSaverTimeoutPage(
                current = screenSaverTimeout,
                onPick = { viewModel.setScreenSaverTimeoutMinutes(it) },
                onBack = { showScreenSaverPage = false }
            )
        }
    }
    if (showLogLevelPage) {
        SettingsFullPage(onDismiss = { showLogLevelPage = false }) {
            LogLevelPage(
                current = logLevel,
                onPick = { viewModel.setLogLevel(it) },
                onBack = { showLogLevelPage = false }
            )
        }
    }
    if (showGlassPage) {
        SettingsFullPage(onDismiss = { showGlassPage = false }) {
            GlassEffectPage(viewModel = viewModel, onBack = { showGlassPage = false })
        }
    }

    if (showLogoSourcePanel) {
        SettingsFullPage(onDismiss = { showLogoSourcePanel = false }) {
            LogoSourcePanel(viewModel = viewModel, onClose = { showLogoSourcePanel = false })
        }
    }
}

// ============================================================
// 全屏底栏样式选择页（设置页入口）
// ============================================================

/**
 * 全屏底栏样式选择页：替代设置行的「点击循环切换」。
 *
 * - 逐项列出 [TV_BOTTOM_BAR_STYLES]（与底栏渲染、主菜单弹窗同一份数据），行尾带缩微预览
 * - 当前生效样式带「当前」标记与实心单选点，其余为空心单选点
 * - 点选（触控或遥控器 OK）立即写入偏好并关闭本页，回到设置页
 * - 遥控器上下键可在选项间逐项移动（首次按下即进入列表），BACK 关闭本页回设置页
 */
@OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
@Composable
internal fun BottomBarStylePanel(viewModel: AppViewModel) {
    val current by viewModel.bottomBarStyle.collectAsState()
    val styleCount = TV_BOTTOM_BAR_STYLES.size
    val rowFocuses = remember(styleCount) { List(styleCount) { FocusRequester() } }
    val rowBrings = remember(styleCount) { List(styleCount) { BringIntoViewRequester() } }
    // PanelScaffold 打开 220ms 后会把焦点抢到关闭按钮；这里等它抢完再把焦点落到当前样式行，
    // 遥控器一进选择页就停在已选项上，直接上下键即可逐项比较。
    // 两个请求分开 runCatching：节点尚未 attach 时 bringIntoView 会抛异常，
    // 放在同一个块里会连带跳过 requestFocus（焦点就留在关闭按钮上）。
    LaunchedEffect(Unit) {
        delay(450)
        val idx = TV_BOTTOM_BAR_STYLES.indexOfFirst { it.first == current }.coerceAtLeast(0)
        runCatching { rowFocuses[idx].requestFocus() }
        runCatching { rowBrings[idx].bringIntoView() }
    }
    PanelScaffold(
        title = "全屏底栏样式",
        subtitle = "共 $styleCount 种 · 点选后立即生效",
        onClose = { viewModel.toggleBottomBarStylePicker() }
    ) {
        SettingsGroup("样式") {
            TV_BOTTOM_BAR_STYLES.forEachIndexed { index, entry ->
                val (style, name) = entry
                val isCurrent = style == current
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .focusRequester(rowFocuses[index])
                        .bringIntoViewRequester(rowBrings[index])
                        .tvFocusBorder(cornerRadius = 8)
                        .clickable {
                            if (!isCurrent) viewModel.setBottomBarStyle(style)
                            // 点选即生效并返回：关闭选择页，设置行显示新样式名
                            viewModel.toggleBottomBarStylePicker()
                        }
                        .padding(horizontal = 10.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    // 当前选中标记：实心单选点 + 「当前」，未选中为空心圆
                    Box(
                        modifier = Modifier
                            .size(16.dp)
                            .clip(CircleShape)
                            .then(
                                if (isCurrent) Modifier.background(tvPalette.accentGraphic)
                                else Modifier.border(
                                    1.5.dp,
                                    MaterialTheme.colorScheme.onSurfaceVariant,
                                    CircleShape
                                )
                            ),
                        contentAlignment = Alignment.Center
                    ) {
                        if (isCurrent) {
                            Box(
                                modifier = Modifier
                                    .size(6.dp)
                                    .clip(CircleShape)
                                    .background(MaterialTheme.colorScheme.onSurface)
                            )
                        }
                    }
                    Spacer(modifier = Modifier.width(10.dp))
                    Text(
                        text = name,
                        color = if (isCurrent) MaterialTheme.colorScheme.onSurface
                        else MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 15.sp,
                        fontWeight = if (isCurrent) FontWeight.Medium else FontWeight.Normal,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f)
                    )
                    if (isCurrent) {
                        Text(text = "当前", color = tvPalette.accentText, fontSize = 11.sp)
                        Spacer(modifier = Modifier.width(8.dp))
                    }
                    BottomBarStyleMiniPreview(style, modifier = Modifier.width(104.dp))
                }
            }
        }
        Spacer(modifier = Modifier.height(24.dp))
    }
}

// ============================================================
// 设置页的二级页（横屏推右侧详情区，竖屏整页）
// ============================================================

/**
 * 设置行的二级页入口：
 * - 横屏/分屏/TV：清空详情栈后把页推到右侧详情区（BACK 逐级返回）
 * - 竖屏：置位本地状态，由 [PortraitPanelDialog] 以整页形式呈现
 *
 * 只有确认类操作（删除 / 退出 / 清空）继续用弹窗，多值选择一律走这里。
 */
private fun openSettingsSecondaryPage(
    isLandscape: Boolean,
    showPortrait: (Boolean) -> Unit,
    page: @Composable (onBack: () -> Unit) -> Unit
) {
    if (isLandscape) {
        LandscapeSplitDetail.clear()
        LandscapeSplitDetail.push({ page { LandscapeSplitDetail.pop() } }, null)
    } else {
        showPortrait(true)
    }
}

/** 界面模式：自动 / 强制手机 / 强制平板 / 强制 TV */
@Composable
private fun UiModePage(viewModel: AppViewModel, current: UiModePreference, onBack: () -> Unit) {
    SettingsOptionPage(
        title = "界面模式",
        subtitle = "「自动」按屏幕尺寸与设备特征判断；手动选择会强制按所选形态渲染",
        options = UiModePreference.values().map { it.name to it.label },
        selectedKey = current.name,
        onSelect = { name -> viewModel.setUiModePreference(UiModePreference.valueOf(name)) },
        onBack = onBack
    )
}

/** 屏保等待时长：1 / 5 / 10 / 30 / 60 分钟 */
@Composable
private fun ScreenSaverTimeoutPage(current: Int, onPick: (Int) -> Unit, onBack: () -> Unit) {
    SettingsOptionPage(
        title = "屏保等待",
        subtitle = "无操作多久后进入屏保",
        options = listOf(1, 5, 10, 30, 60).map { it.toString() to "$it 分钟" },
        selectedKey = current.toString(),
        onSelect = { onPick(it.toInt()) },
        onBack = onBack
    )
}

/** 日志等级：调试 / 信息 / 警告 / 错误 */
@Composable
private fun LogLevelPage(current: String, onPick: (String) -> Unit, onBack: () -> Unit) {
    SettingsOptionPage(
        title = "日志等级",
        subtitle = "调试日志更详细，长期开启会多占一些空间",
        options = listOf("debug" to "调试", "info" to "信息", "warn" to "警告", "error" to "错误"),
        selectedKey = current,
        onSelect = onPick,
        onBack = onBack
    )
}

/**
 * 玻璃效果：材质微调页（外观 → 玻璃效果）。
 *
 * - 连续量是 0~100 滑块，档位量是二级页单选行，浅色 / 深色各存一套；
 * - 默认值就是改动后的原有观感（透明度 35、高光与描边 50、厚度 0、其余 100；
 *   采样中、色散标准、染色跟随材质），不动的人观感不变；
 * - 每项端点都按字面语义：0 = 该项完全没有，100 = 完全呈现（描边与高光比默认更宽更亮）；
 * - 调整直接写全局 [GlassTuning] + 偏好，绘制层读快照状态，实时生效；
 * - 能力分级：模糊半径仅 API31+、折射强度与边缘宽度仅 API33+，低版本置灰并写明原因。
 */
@Composable
private fun GlassEffectPage(viewModel: AppViewModel, onBack: () -> Unit) {
    val blurSupported = android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S
    val refractionSupported =
        android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.TIRAMISU
    // 正在编辑哪一套：默认跟随当前界面主题；切换后滑块与预览立即换成那一套
    val appDark = MaterialTheme.colorScheme.surface.luminance() < 0.5f
    var editDark by remember { mutableStateOf(appDark) }
    val params = com.iptv.scanner.editor.pro.ui.theme.GlassTuning.params(editDark)
    fun apply(transform: (com.iptv.scanner.editor.pro.ui.theme.GlassParams) ->
        com.iptv.scanner.editor.pro.ui.theme.GlassParams) {
        viewModel.setGlassParams(editDark, transform(params))
    }
    PanelScaffold(
        title = "玻璃效果",
        // 原先标题栏下面那句说明挪到预览区里（见 GlassPreview 下方的说明文字），
        // 页顶直接进「浅色/深色 → 预览」，不再先占一行
        scrollable = false,
        onClose = onBack
    ) {
        Column(modifier = Modifier.fillMaxSize()) {
            // 浅色 / 深色两套参数各自独立：切换只换编辑对象，不影响另一套
            GlassThemeSegments(
                editDark = editDark,
                onSelect = { editDark = it }
            )
            Spacer(modifier = Modifier.height(8.dp))
            GlassPreview(dark = editDark)
            // 预览自带的说明：紧贴预览底部，属于预览区而不是页顶的独立说明行
            Text(
                text = "只调整玻璃绘制层；文字颜色与视频画面本身不受影响，调节即时生效。",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 11.sp,
                lineHeight = 15.sp,
                modifier = Modifier.padding(start = 2.dp, top = 6.dp)
            )
            if (!LocalLiquidGlass.current) {
                Text(
                    text = "「液态玻璃」已关闭，预览按实底渲染；开启后这些参数才会生效。",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 11.sp,
                    modifier = Modifier.padding(start = 2.dp, top = 4.dp)
                )
            }
            GlassCapabilityBadges()
            Spacer(modifier = Modifier.height(6.dp))
            Column(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState())
            ) {
            // ---------------- 材质 ----------------
            GlassSectionTitle("材质")
            CompactSlider(
                label = "整体透明度",
                value = params.opacity.toFloat(),
                range = 0f..100f,
                valueText = "${params.opacity}%",
                hint = "0 完全不透、100 完全透明；35 为默认观感。",
                onValueChange = { v -> apply { it.copy(opacity = v.roundToInt()) } }
            )
            if (params.opacity >= 85) {
                Text(
                    text = "过度透明会影响文字可读性。",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 11.sp,
                    modifier = Modifier.padding(start = 2.dp, top = 2.dp)
                )
            }
            CompactSlider(
                label = "霜层强度",
                value = params.frost.toFloat(),
                range = 0f..100f,
                valueText = "${params.frost}%",
                hint = "磨砂霜层的浓度。0 时霜层与采样路径的雾面都不画，100 为最浓。",
                onValueChange = { v -> apply { it.copy(frost = v.roundToInt()) } }
            )
            CompactSlider(
                label = "顶部高光强度",
                value = params.gloss.toFloat(),
                range = 0f..100f,
                valueText = "${params.gloss}%",
                hint = "面板上沿那层受光高光的强度。0 时一条高光都没有，默认 50% 是原有光泽，" +
                    "100% 比默认更亮。",
                onValueChange = { v -> apply { it.copy(gloss = v.roundToInt()) } }
            )
            CompactSlider(
                label = "染色浓淡",
                value = params.tintStrength.toFloat(),
                range = 0f..100f,
                valueText = "${params.tintStrength}%",
                hint = "玻璃染色层的浓度。0 时完全不染色（不采样时霜层也随之消失）。",
                onValueChange = { v -> apply { it.copy(tintStrength = v.roundToInt()) } }
            )
            SettingsChoiceRow(
                title = "染色色值",
                options = GLASS_TINT_TONES,
                selectedKey = params.tintTone.toString(),
                hint = "染色用什么颜色。「跟随材质」沿用当前主题自带的染色基色。",
                pageSubtitle = "只换染色颜色，浓淡由上面的滑块控制",
                onSelect = { key -> apply { it.copy(tintTone = key.toInt()) } }
            )
            // ---------------- 边缘 ----------------
            GlassSectionTitle("边缘")
            CompactSlider(
                label = "描边强度",
                value = params.border.toFloat(),
                range = 0f..100f,
                valueText = "${params.border}%",
                hint = "玻璃边缘受光描边、顶/底沿回光与内侧高光的强度。0 时完全不画描边与高光，" +
                    "默认 50% 是原有 1dp 细线，100% 线更宽也更亮。",
                onValueChange = { v -> apply { it.copy(border = v.roundToInt()) } }
            )
            CompactSlider(
                label = "厚度与内圈暗边",
                value = params.depth.toFloat(),
                range = 0f..100f,
                valueText = "${params.depth}%",
                hint = "上沿/下沿那条厚度暗带与紧贴外沿的内圈暗线。0 时两者都不画（默认），" +
                    "100 时最厚。",
                onValueChange = { v -> apply { it.copy(depth = v.roundToInt()) } }
            )
            CompactSlider(
                label = "折射强度",
                value = params.refraction.toFloat(),
                range = 0f..100f,
                valueText = "${params.refraction}%",
                hint = "玻璃边缘把背景弯折出厚度的强度。0 时不弯折、不位移，并关闭实时折射采样。",
                enabled = refractionSupported,
                onValueChange = { v -> apply { it.copy(refraction = v.roundToInt()) } }
            )
            if (!refractionSupported) {
                Text(
                    text = "本机系统低于 Android 13，不支持边缘折射，此项置灰。",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 11.sp,
                    modifier = Modifier.padding(start = 2.dp, top = 2.dp)
                )
            }
            CompactSlider(
                label = "折射边缘宽度",
                value = params.rimWidth.toFloat(),
                range = 0f..100f,
                valueText = "${params.rimWidth}%",
                hint = "边缘弯折环带有多宽。100 为默认的 40dp 基准，0 时环带宽度为 0，等同不做位移。",
                enabled = refractionSupported,
                onValueChange = { v -> apply { it.copy(rimWidth = v.roundToInt()) } }
            )
            SettingsChoiceRow(
                title = "RGB 色散",
                options = GLASS_DISPERSION_TIERS,
                selectedKey = params.dispersion.toString(),
                disabled = !refractionSupported,
                hint = "边缘折射时三原色分开的程度。「关」时三通道用同一个采样偏移。",
                pageSubtitle = "只在边缘折射生效时可见",
                onSelect = { key -> apply { it.copy(dispersion = key.toInt()) } }
            )
            // ---------------- 背景采样 ----------------
            GlassSectionTitle("背景采样")
            CompactSlider(
                label = "模糊半径",
                value = params.blur.toFloat(),
                range = 0f..100f,
                valueText = "${params.blur}%",
                hint = "背景实时模糊的半径。0 时完全不模糊，背后的内容清晰可见。" +
                    "只有能采到背景的浮层、底栏与上方预览会模糊，卡片走静态玻璃。",
                enabled = blurSupported,
                onValueChange = { v -> apply { it.copy(blur = v.roundToInt()) } }
            )
            if (!blurSupported) {
                Text(
                    text = "本机系统低于 Android 12，无法实时模糊背景，此项置灰。",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 11.sp,
                    modifier = Modifier.padding(start = 2.dp, top = 2.dp)
                )
            }
            SettingsChoiceRow(
                title = "低清采样分辨率",
                options = GLASS_SAMPLE_TIERS,
                selectedKey = params.sampledTier.toString(),
                disabled = !blurSupported,
                hint = "背景栅格化到多高再模糊。越低越省电，越高越细腻。",
                pageSubtitle = "只影响采样清晰度与开销，不影响模糊强弱",
                onSelect = { key -> apply { it.copy(sampledTier = key.toInt()) } }
            )
            // ---------------- 衬底 ----------------
            GlassSectionTitle("衬底")
            CompactSlider(
                label = "衬底遮罩强度",
                value = params.scrim.toFloat(),
                range = 0f..100f,
                valueText = "${params.scrim}%",
                hint = "玻璃下面那层垫底遮罩的浓度。0 时完全不铺衬底。",
                onValueChange = { v -> apply { it.copy(scrim = v.roundToInt()) } }
            )
            Spacer(modifier = Modifier.height(18.dp))
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .tvFocusBorder(cornerRadius = 10)
                    .clickable { viewModel.resetGlassTuning(editDark) }
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(
                    Icons.Default.Restore,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.size(16.dp)
                )
                Spacer(modifier = Modifier.width(8.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = if (editDark) "恢复默认（仅深色）" else "恢复默认（仅浅色）",
                        color = MaterialTheme.colorScheme.primary,
                        fontSize = 14.sp
                    )
                    Text(
                        text = "透明度 35%、高光与描边 50%、厚度 0，其余 100%；采样中、色散标准、染色跟随材质",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 11.sp
                    )
                }
            }
                Spacer(modifier = Modifier.height(140.dp))
            }
        }
    }
}

/** 玻璃效果页的小节标题：材质 / 边缘 / 背景采样 / 衬底 */
@Composable
private fun GlassSectionTitle(text: String) {
    Text(
        text = text,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        fontSize = 11.sp,
        fontWeight = FontWeight.Medium,
        modifier = Modifier.padding(start = 2.dp, top = 10.dp, bottom = 2.dp)
    )
}

/** 染色色值档：0 跟随材质，其余为固定预设色（不做自由拾色器） */
private val GLASS_TINT_TONES = listOf(
    com.iptv.scanner.editor.pro.ui.theme.GlassTuning.TINT_TONE_MATERIAL.toString() to "跟随材质",
    com.iptv.scanner.editor.pro.ui.theme.GlassTuning.TINT_TONE_WHITE.toString() to "白",
    com.iptv.scanner.editor.pro.ui.theme.GlassTuning.TINT_TONE_SLATE.toString() to "灰蓝",
    com.iptv.scanner.editor.pro.ui.theme.GlassTuning.TINT_TONE_INK.toString() to "墨黑"
)

/** 低清采样分辨率档：最长边 256 / 384 / 512px */
private val GLASS_SAMPLE_TIERS = listOf(
    com.iptv.scanner.editor.pro.ui.theme.GlassTuning.SAMPLE_TIER_LOW.toString() to "低",
    com.iptv.scanner.editor.pro.ui.theme.GlassTuning.SAMPLE_TIER_MEDIUM.toString() to "中",
    com.iptv.scanner.editor.pro.ui.theme.GlassTuning.SAMPLE_TIER_HIGH.toString() to "高"
)

/** RGB 色散档：关 / ±8% / ±15%（默认）/ ±30% */
private val GLASS_DISPERSION_TIERS = listOf(
    com.iptv.scanner.editor.pro.ui.theme.GlassTuning.DISPERSION_OFF.toString() to "关",
    com.iptv.scanner.editor.pro.ui.theme.GlassTuning.DISPERSION_WEAK.toString() to "弱",
    com.iptv.scanner.editor.pro.ui.theme.GlassTuning.DISPERSION_STANDARD.toString() to "标准",
    com.iptv.scanner.editor.pro.ui.theme.GlassTuning.DISPERSION_STRONG.toString() to "强"
)

/**
 * 浅色 / 深色两套参数的分段切换：只换编辑对象，不直接改界面主题。
 * 选中态用主色描边 + 淡主色底，与页面里其它玻璃控件同一套观感。
 */
@Composable
private fun GlassThemeSegments(editDark: Boolean, onSelect: (Boolean) -> Unit) {
    val options = listOf(false to "浅色", true to "深色")
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(MaterialTheme.colorScheme.onSurface.copy(alpha = 0.06f))
            .padding(3.dp),
        horizontalArrangement = Arrangement.spacedBy(3.dp)
    ) {
        options.forEach { (dark, label) ->
            val selected = dark == editDark
            Box(
                modifier = Modifier
                    .weight(1f)
                    .clip(RoundedCornerShape(8.dp))
                    .background(
                        if (selected) MaterialTheme.colorScheme.primary.copy(alpha = 0.18f)
                        else Color.Transparent
                    )
                    .then(if (selected) Modifier.tvFocusBorder(cornerRadius = 8) else Modifier)
                    .clickable { onSelect(dark) }
                    .padding(vertical = 7.dp),
                contentAlignment = Alignment.Center
            ) {
                Text(
                    text = label,
                    color = if (selected) MaterialTheme.colorScheme.primary
                    else MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 13.sp,
                    fontWeight = if (selected) FontWeight.Medium else FontWeight.Normal
                )
            }
        }
    }
}

/**
 * 玻璃效果页顶部的实时预览：示例背景（真实采样源）+ 一块真实玻璃面板。
 *
 * 走的是应用内同一条玻璃绘制路径（LiquidGlassSurface + Haze 采样），
 * 所以透明度 / 霜层 / 描边 / 模糊 / 折射都是当前参数的真实结果，
 * 低版本不支持的能力按降级后的实际表现渲染，不做伪造。
 */
@Composable
private fun GlassPreview(dark: Boolean) {
    val hazeState = remember { HazeState() }
    val glassOn = LocalLiquidGlass.current
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .height(168.dp)
            .clip(RoundedCornerShape(16.dp))
    ) {
        Box(modifier = Modifier.matchParentSize().liquidGlassSource(hazeState)) {
            GlassPreviewBackdrop(dark = dark)
        }
        androidx.compose.runtime.CompositionLocalProvider(
            LocalHazeState provides hazeState,
            com.iptv.scanner.editor.pro.ui.theme.LocalGlassDarkOverride provides dark
        ) {
            LiquidGlassSurface(
                enabled = glassOn && isLiquidGlassSupported(),
                cornerRadius = 12.dp,
                fallbackColor = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.55f),
                modifier = Modifier
                    .align(Alignment.Center)
                    .padding(horizontal = 26.dp)
                    .fillMaxWidth()
                    .height(104.dp)
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(horizontal = 16.dp, vertical = 12.dp),
                    verticalArrangement = Arrangement.Center
                ) {
                    Text(
                        text = "示例标题",
                        color = if (dark) Color.White else Color(0xFF10131A),
                        fontSize = 15.sp,
                        fontWeight = FontWeight.Medium
                    )
                    Spacer(modifier = Modifier.height(4.dp))
                    Text(
                        text = "正文示例：这段文字叠在玻璃上，用来看透明度和可读性。",
                        color = if (dark) Color.White.copy(alpha = 0.86f)
                        else Color(0xFF1B2231).copy(alpha = 0.86f),
                        fontSize = 12.sp,
                        lineHeight = 16.sp
                    )
                }
            }
        }
    }
}

/** 预览区底图：渐变 + 两个色块，深浅主题各一套，方便看出玻璃透出多少背景 */
@Composable
private fun GlassPreviewBackdrop(dark: Boolean) {
    val colors = if (dark) {
        listOf(Color(0xFF2A2350), Color(0xFF13344F), Color(0xFF47203C))
    } else {
        listOf(Color(0xFFE9EEFF), Color(0xFFCFE8FF), Color(0xFFF8DCEA))
    }
    val circleA = if (dark) Color(0xFF6C4CF0).copy(alpha = 0.55f)
    else Color(0xFF7C6CFF).copy(alpha = 0.32f)
    val circleB = if (dark) Color(0xFF13C2C2).copy(alpha = 0.45f)
    else Color(0xFF22B8C9).copy(alpha = 0.28f)
    val bar = if (dark) Color(0xFFFF8A65).copy(alpha = 0.55f)
    else Color(0xFFFF8A65).copy(alpha = 0.40f)
    Box(modifier = Modifier.fillMaxSize().background(Brush.linearGradient(colors))) {
        Box(
            modifier = Modifier
                .align(Alignment.TopStart)
                .padding(start = 20.dp, top = 16.dp)
                .size(72.dp)
                .background(circleA, CircleShape)
        )
        Box(
            modifier = Modifier
                .align(Alignment.CenterEnd)
                .padding(end = 18.dp)
                .size(56.dp)
                .background(circleB, CircleShape)
        )
        Box(
            modifier = Modifier
                .align(Alignment.BottomStart)
                .padding(start = 90.dp, bottom = 12.dp)
                .size(width = 130.dp, height = 18.dp)
                .background(bar, RoundedCornerShape(4.dp))
        )
    }
}

/** 预览区下方的能力档位标注：与置灰项的理由保持一致 */
@Composable
private fun GlassCapabilityBadges() {
    val blurOk = android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S
    val refractionOk =
        android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.TIRAMISU
    Column(modifier = Modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            GlassCapabilityBadge(
                name = "模糊",
                available = blurOk,
                modifier = Modifier.weight(1f)
            )
            GlassCapabilityBadge(
                name = "折射",
                available = refractionOk,
                modifier = Modifier.weight(1f)
            )
        }
        if (!blurOk || !refractionOk) {
            Text(
                text = "不可用项需要 Android 12（模糊）/ Android 13（折射）及以上，预览按降级后的真实表现渲染。",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 11.sp,
                modifier = Modifier.padding(top = 4.dp)
            )
        }
    }
}

@Composable
private fun GlassCapabilityBadge(
    name: String,
    available: Boolean,
    modifier: Modifier = Modifier
) {
    val color = if (available) MaterialTheme.colorScheme.primary
    else MaterialTheme.colorScheme.onSurfaceVariant
    Text(
        text = if (available) "$name：可用" else "$name：不可用",
        color = color,
        fontSize = 11.sp,
        maxLines = 1,
        textAlign = TextAlign.Center,
        modifier = modifier
            .clip(RoundedCornerShape(6.dp))
            .background(color.copy(alpha = 0.10f))
            .padding(horizontal = 8.dp, vertical = 4.dp)
    )
}

// ============================================================
// 竖屏新布局 V2 组件
