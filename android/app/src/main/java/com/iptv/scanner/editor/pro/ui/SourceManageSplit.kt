package com.iptv.scanner.editor.pro.ui

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.ArrowDownward
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.DeleteSweep
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.FileDownload
import androidx.compose.material.icons.filled.Language
import androidx.compose.material.icons.filled.PlaylistAdd
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Save
import androidx.compose.material.icons.filled.SettingsBackupRestore
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.data.IptvEpgSource
import com.iptv.scanner.editor.pro.data.IptvLocalSource
import com.iptv.scanner.editor.pro.data.IptvSource
import com.iptv.scanner.editor.pro.ui.theme.LocalTvRemoteInput
import com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported
import com.iptv.scanner.editor.pro.ui.theme.rememberTvFieldEditState
import com.iptv.scanner.editor.pro.ui.theme.staticGlass
import com.iptv.scanner.editor.pro.ui.theme.tvFieldEditKeys
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import com.iptv.scanner.editor.pro.ui.theme.tvTextField
import com.iptv.scanner.editor.pro.ui.tv.SourceManageBackAction
import com.iptv.scanner.editor.pro.ui.tv.SourceManageBackInput
import com.iptv.scanner.editor.pro.ui.tv.SourceManageBackPolicy
import com.iptv.scanner.editor.pro.ui.tv.requestFocusWithRetry
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * 源管理横向分栏（电视横屏 / 平板分屏）。
 *
 * 原来的源管理是一列纵向卡片：本地列表 → 订阅源 → EPG 源 → 添加表单 → 操作，
 * 电视遥控器要一路按「下」十几下才能摸到最下面的动作，横屏上尤其别扭。
 * 这里改成左右两栏：
 * - 左列（约 1/3）：三组源的条目按组排列，组内还有各自的添加入口，上下键即在条目间切换；
 * - 右列（约 2/3）：只放当前选中那一条的详情与全部操作，添加表单也落在右列，
 *   一屏之内就能看完、改完，不再往下追加内容。
 *
 * 焦点约定（与 bf94ae26 的初焦逻辑一致）：
 * - 进入页面后延时 220ms 再抢焦点（让打开页面那一下按键序列走完），落在左列当前条目；
 * - 左列每一条按「右」显式交给右列首个可操作项（[firstModifier]），右列首个可操作项按「左」回到左列当前条目；
 * - 详情里的编辑/删除确认走已有弹层，BACK 逐级退回。
 *
 * @param focusUrlInput 由「添加订阅源 / 添加 EPG 源」直达时把初焦落到右列表单的地址输入框
 * @param autoFocus 是否由本组件自己抢初焦（整页形态需要；作为首页页签内嵌时由外层决定）
 * @param registerHomeEntry 首页页签形态下把左列首条登记为底栏 UP 的落点
 */
@Composable
internal fun SourceManageSplitLayout(
    viewModel: AppViewModel,
    modifier: Modifier = Modifier,
    focusUrlInput: Boolean = false,
    autoFocus: Boolean = false,
    registerHomeEntry: Boolean = false,
) {
    val sources by viewModel.sources.collectAsState()
    val epgSources by viewModel.epgSources.collectAsState()
    val localSources by viewModel.localSources.collectAsState()
    val channels by viewModel.channels.collectAsState()
    val sourceLoading by viewModel.sourceLoading.collectAsState()
    val sourceMessage by viewModel.sourceMessage.collectAsState()
    val iptvStatus by viewModel.iptvStatus.collectAsState()
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    LaunchedEffect(Unit) {
        viewModel.loadSources()
        viewModel.loadEpgSources()
        viewModel.loadLocalSources()
    }

    // ---------------- 左列条目模型 ----------------
    val railItems = remember(localSources, sources, epgSources) {
        val items = mutableListOf<RailItem>()
        items.add(RailItem.Section(RailItem.GROUP_LOCAL, "本地列表"))
        items.add(RailItem.AddLocal)
        localSources.forEach { items.add(RailItem.Local(it)) }
        items.add(RailItem.Section(RailItem.GROUP_SUB, "订阅源"))
        items.add(RailItem.AddSub)
        sources.forEachIndexed { idx, src -> items.add(RailItem.Sub(idx, src)) }
        items.add(RailItem.Section(RailItem.GROUP_EPG, "EPG 源"))
        items.add(RailItem.AddEpg)
        epgSources.forEachIndexed { idx, src -> items.add(RailItem.Epg(idx, src)) }
        items.add(RailItem.Section(RailItem.GROUP_SERVICE, "服务"))
        items.add(RailItem.WebAdmin)
        items.add(RailItem.Backup)
        items.toList()
    }
    // 左列首行（底栏 UP 的落点）与默认选中项：有源就落在第一条源上，没源才落在导入入口
    val firstSelectableKey = remember(railItems) {
        railItems.firstOrNull { it is RailItem.AddLocal }?.key.orEmpty()
    }
    // 可聚焦的条目序列（组标题不可聚焦）：上下键按这个序列在原地切换，
    // 不交给几何焦点搜索，否则左列上行会被右列的输入框抢走（电视上实测会直接跳进输入框弹键盘）
    val railFocusKeys = remember(railItems) {
        railItems.filter { it !is RailItem.Section }.map { it.key }
    }
    val defaultSelectedKey = remember(railItems) {
        railItems.firstOrNull { it is RailItem.Local }?.key
            ?: railItems.firstOrNull { it is RailItem.Sub }?.key
            ?: railItems.firstOrNull { it is RailItem.Epg }?.key
            ?: RailItem.AddLocal.key
    }
    var selectedKey by remember {
        mutableStateOf(
            when {
                !focusUrlInput -> ""
                viewModel.sourceTab.value == SourceTab.EPG -> RailItem.AddEpg.key
                else -> RailItem.AddSub.key
            }
        )
    }
    // 数据变化后原选中条目可能已不存在（删除 / 重载）：收敛到默认条目，别让右列空着
    LaunchedEffect(railItems) {
        if (railItems.none { it.key == selectedKey && it !is RailItem.Section }) {
            selectedKey = defaultSelectedKey
        }
    }
    LaunchedEffect(selectedKey) {
        // 页签语义跟着选中项走：整页标题栏的「重载」按它决定重载订阅源还是 EPG
        when (railItems.firstOrNull { it.key == selectedKey }) {
            is RailItem.Epg, RailItem.AddEpg -> viewModel.setSourceTab(SourceTab.EPG)
            is RailItem.Sub, RailItem.AddSub -> viewModel.setSourceTab(SourceTab.PLAYLIST)
            else -> Unit
        }
    }
    // 当前选中条目落在哪一组：四个分组项据此区分选中态，加玻璃后仍看得出遥控器在哪一组
    val activeSectionKey = remember(railItems, selectedKey) {
        railItems.firstOrNull { it.key == selectedKey }?.groupKey().orEmpty()
    }

    // ---------------- 焦点 ----------------
    val rowRequesters = remember { mutableMapOf<String, FocusRequester>() }
    fun rowRequester(key: String): FocusRequester =
        rowRequesters.getOrPut(key) { FocusRequester() }
    val detailFirstFocus = remember { FocusRequester() }
    val leftTarget = rowRequester(selectedKey)
    // 焦点是否停在左列条目上（BACK 的「上一级」判据）：记录是哪一条拿着焦点，
    // 避免焦点从 A 行移到 B 行时 A 的「失去焦点」回调后到，把状态误置回未聚焦
    var railFocusedKey by remember { mutableStateOf<String?>(null) }
    // 右列「局域网管理」的就地展开区（二维码）状态：BACK 要在
    // 「展开区 → 展开它的那一行 → 左列条目」之间逐级退回，所以放在布局层而不是右列里，
    // 右列只负责渲染与回调
    var lanQrExpanded by remember { mutableStateOf(false) }
    // 展开它的那一行（信息栏里的二维码按钮）：收起后焦点回到这里，不留在被移除的展开区里
    val lanQrFocus = remember { FocusRequester() }
    val uiMode by viewModel.uiMode.collectAsState()

    val firstModifier = Modifier
        .focusRequester(detailFirstFocus)
        .focusProperties { left = leftTarget }
    // 非表单首项再加一层「左键直接回左列」：详情里的行不做光标移动，
    // 左键一律退回左侧条目，遥控器不用先摸到边缘才切得过去
    val firstModifierExitLeft = firstModifier.onPreviewKeyEvent { ev ->
        if (ev.type == KeyEventType.KeyDown && ev.key == Key.DirectionLeft) {
            leftTarget.requestFocus()
            true
        } else {
            false
        }
    }

    /** 左列条目的焦点修饰：上下按键锁在左列序列内，右键进右列详情 */
    fun railRowModifier(key: String): Modifier {
        val pos = railFocusKeys.indexOf(key)
        return Modifier
            .focusRequester(rowRequester(key))
            .focusProperties {
                right = detailFirstFocus
                if (pos > 0) up = rowRequester(railFocusKeys[pos - 1])
                if (pos >= 0 && pos < railFocusKeys.lastIndex) down = rowRequester(railFocusKeys[pos + 1])
            }
            .onFocusChanged {
                if (it.isFocused) {
                    railFocusedKey = key
                    selectedKey = key
                } else if (railFocusedKey == key) {
                    railFocusedKey = null
                }
            }
    }

    if (registerHomeEntry) {
        DisposableEffect(firstSelectableKey) {
            val requester = rowRequester(firstSelectableKey)
            HomeContentFocusEntry.register(PortraitTab.CONFIG, requester)
            onDispose { HomeContentFocusEntry.unregister(PortraitTab.CONFIG, requester) }
        }
    }
    LaunchedEffect(Unit) {
        if (!autoFocus) return@LaunchedEffect
        // 与其它整页面板一致：等打开本页那一下按键序列（含 KeyUp）走完再抢焦点
        kotlinx.coroutines.delay(220)
        val primary = if (focusUrlInput) detailFirstFocus else rowRequester(selectedKey)
        val fallback = if (focusUrlInput) rowRequester(selectedKey) else detailFirstFocus
        if (!requestFocusWithRetry(primary)) requestFocusWithRetry(fallback)
    }

    val listState = rememberLazyListState()

    // ---------------- BACK：展开区 → 展开它的那一行 → 左列条目 → 外层 ----------------
    // 这一段注册在页面内容之前：更内层注册的 BackHandler（输入框编辑态的「先收输入法」）
    // 后进返回链、优先级更高，BACK 会先被内层接住，这里只负责本页自有的这两级。
    // 不做这一层的话，展开二维码后按 BACK 会一步退出整页，回到进来源的那一屏。
    // 触屏形态没有「焦点层级」这一概念，BACK 仍由外层统一处理（返回上一屏），这里不拦
    val manageBackAction = if (!uiMode.isTV) {
        SourceManageBackAction.LeavePage
    } else {
        SourceManageBackPolicy.decide(
            SourceManageBackInput(
                inlineExpanded = lanQrExpanded,
                railFocused = railFocusedKey != null
            )
        )
    }
    BackHandler(enabled = manageBackAction != SourceManageBackAction.LeavePage) {
        when (manageBackAction) {
            SourceManageBackAction.CollapseInline -> {
                // 收起二维码展开区，焦点落回展开它的那一行（信息栏），
                // 再按一次才退回左列，不会因为展开区消失而失去焦点
                lanQrExpanded = false
                runCatching { lanQrFocus.requestFocus() }
            }
            SourceManageBackAction.BackToRail -> scope.launch {
                // 左列条目可能已滚出视口：先滚回选中项，再把焦点交过去
                val pos = railItems.indexOfFirst { it.key == selectedKey }
                if (pos >= 0) listState.scrollToItem(pos)
                requestFocusWithRetry(leftTarget)
            }
            SourceManageBackAction.LeavePage -> Unit
        }
    }

    // ---------------- 批量编辑 / 批量删除 / 导出 ----------------
    var editMode by remember { mutableStateOf(false) }
    var selectedLocalIds by remember { mutableStateOf(setOf<String>()) }
    var selectedSubKeys by remember { mutableStateOf(setOf<String>()) }
    var batchDeleteStage by remember { mutableStateOf(0) }
    var deleteLocalTarget by remember { mutableStateOf<IptvLocalSource?>(null) }
    var deleteSubIndex by remember { mutableStateOf(-1) }
    var deleteEpgIndex by remember { mutableStateOf(-1) }
    var editLocalTarget by remember { mutableStateOf<IptvLocalSource?>(null) }
    var editSubIndex by remember { mutableStateOf(-1) }
    var editEpgIndex by remember { mutableStateOf(-1) }
    var pendingExportText by remember { mutableStateOf("") }

    fun closeEditMode() {
        editMode = false
        selectedLocalIds = emptySet()
        selectedSubKeys = emptySet()
    }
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
            scope.launch {
                val ok = withContext(Dispatchers.IO) {
                    runCatching {
                        context.contentResolver.openOutputStream(uri)?.use {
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

    fun exportSources(localIds: List<String>, urls: List<String>) {
        if (localIds.isEmpty() && urls.isEmpty()) return
        scope.launch {
            val text = viewModel.buildSourcesM3uText(localIds, urls)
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

    val selectionCount = selectedLocalIds.size + selectedSubKeys.size
    val allSelected = (localSources.isNotEmpty() || sources.isNotEmpty()) &&
        localSources.all { it.localSourceId in selectedLocalIds } &&
        sources.all { subSourceKey(it) in selectedSubKeys }

    androidx.compose.runtime.CompositionLocalProvider(
        LocalLiquidGlass provides liquidGlass,
        // 遥控器形态：输入框焦点只高亮，按 OK 才进入编辑并弹输入法；触屏形态行为不变
        LocalTvRemoteInput provides uiMode.isTV
    ) {
        Column(modifier = modifier.fillMaxSize()) {
            // 刷新失败但已经用缓存频道：提示数据未丢失，占一行固定高度，不参与滚动
            val warn = iptvStatus?.sourceWarning.orEmpty()
            if (!sourceLoading && warn.isNotBlank()) {
                Surface(
                    color = tvPalette.warning.copy(alpha = 0.16f),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp)
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Icon(
                            Icons.Default.Warning,
                            contentDescription = null,
                            tint = tvPalette.warning,
                            modifier = Modifier.size(18.dp)
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        Text(
                            text = warn,
                            color = MaterialTheme.colorScheme.onSurface,
                            fontSize = 13.sp,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                }
            }
            if (sourceMessage.isNotBlank()) {
                Text(
                    text = sourceMessage,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 12.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 2.dp)
                )
            }

            Row(modifier = Modifier.fillMaxSize()) {
                // ==================== 左列：三组源的条目 ====================
                Column(modifier = Modifier.weight(0.36f).fillMaxHeight()) {
                    // 编辑态工具栏：编辑/完成 + 全选 + 批量删除 + 批量导出；平时只留刷新
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        RailChip(text = if (editMode) "完成" else "编辑") {
                            if (editMode) closeEditMode() else editMode = true
                        }
                        if (editMode) {
                            Spacer(modifier = Modifier.width(8.dp))
                            Text(
                                text = "已选 $selectionCount",
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                fontSize = 12.sp
                            )
                        }
                        Spacer(modifier = Modifier.weight(1f))
                        if (editMode) {
                            RailIconAction(
                                icon = Icons.Default.CheckCircle,
                                label = if (allSelected) "取消全选" else "全选",
                                enabled = localSources.isNotEmpty() || sources.isNotEmpty()
                            ) {
                                if (allSelected) {
                                    selectedLocalIds = emptySet()
                                    selectedSubKeys = emptySet()
                                } else {
                                    selectedLocalIds = localSources.map { it.localSourceId }.toSet()
                                    selectedSubKeys = sources.map { subSourceKey(it) }.toSet()
                                }
                            }
                            RailIconAction(
                                icon = Icons.Default.DeleteSweep,
                                label = "批量删除",
                                destructive = true,
                                enabled = selectionCount > 0
                            ) {
                                batchDeleteStage = if (selectedLocalIds.isNotEmpty()) 1 else 2
                            }
                            RailIconAction(
                                icon = Icons.Default.FileDownload,
                                label = "批量导出",
                                enabled = selectionCount > 0
                            ) {
                                exportSources(
                                    localSources.filter { it.localSourceId in selectedLocalIds }
                                        .map { it.localSourceId },
                                    sources.filter { subSourceKey(it) in selectedSubKeys }.map { it.url }
                                )
                            }
                        } else {
                            RailIconAction(
                                icon = Icons.Default.Refresh,
                                label = "刷新源与频道",
                                busy = sourceLoading
                            ) {
                                viewModel.loadSources()
                                viewModel.loadEpgSources()
                                viewModel.loadChannels()
                            }
                        }
                    }

                    LazyColumn(
                        state = listState,
                        modifier = Modifier.fillMaxSize(),
                        contentPadding = PaddingValues(start = 12.dp, end = 12.dp, bottom = 12.dp),
                        verticalArrangement = Arrangement.spacedBy(5.dp)
                    ) {
                        items(count = railItems.size, key = { railItems[it].key }) { idx ->
                            val item = railItems[idx]
                            when (item) {
                                is RailItem.Section -> RailSectionLabel(
                                    title = item.title,
                                    active = item.key == activeSectionKey
                                )
                                is RailItem.Local -> RailRow(
                                    title = item.source.name.ifEmpty { "本地列表" },
                                    subtitle = "${item.source.channelCount} 个频道",
                                    enabledState = item.source.enabled,
                                    icon = Icons.Default.PlaylistAdd,
                                    selected = selectedKey == item.key,
                                    checked = item.source.localSourceId in selectedLocalIds,
                                    editMode = editMode,
                                    modifier = railRowModifier(item.key)
                                ) {
                                    if (editMode) {
                                        selectedLocalIds = selectedLocalIds.toggle(item.source.localSourceId)
                                    } else {
                                        selectedKey = item.key
                                    }
                                }
                                is RailItem.Sub -> RailRow(
                                    title = item.source.name.ifEmpty {
                                        item.source.url.substringAfterLast('/').take(28)
                                    },
                                    subtitle = "${channels.count { it.source == item.source.url }} 个频道",
                                    enabledState = item.source.enabled,
                                    icon = Icons.Default.Language,
                                    selected = selectedKey == item.key,
                                    checked = subSourceKey(item.source) in selectedSubKeys,
                                    editMode = editMode,
                                    modifier = railRowModifier(item.key)
                                ) {
                                    if (editMode) {
                                        selectedSubKeys = selectedSubKeys.toggle(subSourceKey(item.source))
                                    } else {
                                        selectedKey = item.key
                                    }
                                }
                                is RailItem.Epg -> RailRow(
                                    title = item.source.name.ifEmpty {
                                        item.source.url.substringAfterLast('/').take(28)
                                    },
                                    subtitle = "EPG 订阅源",
                                    enabledState = null,
                                    icon = Icons.Default.SettingsBackupRestore,
                                    selected = selectedKey == item.key,
                                    checked = false,
                                    editMode = editMode,
                                    modifier = railRowModifier(item.key)
                                ) {
                                    selectedKey = item.key
                                }
                                RailItem.AddLocal, RailItem.AddSub, RailItem.AddEpg ->
                                    RailActionRow(
                                        title = when (item) {
                                            RailItem.AddLocal -> "导入本地列表"
                                            RailItem.AddSub -> "添加订阅源"
                                            else -> "添加 EPG 源"
                                        },
                                        icon = Icons.Default.Add,
                                        selected = selectedKey == item.key,
                                        modifier = railRowModifier(item.key)
                                    ) { selectedKey = item.key }
                                else -> RailActionRow(
                                    title = if (item == RailItem.WebAdmin) "局域网管理" else "备份与恢复",
                                    icon = if (item == RailItem.WebAdmin) Icons.Default.Language
                                    else Icons.Default.SettingsBackupRestore,
                                    selected = selectedKey == item.key,
                                    modifier = railRowModifier(item.key)
                                ) { selectedKey = item.key }
                            }
                        }
                    }
                }

                // ==================== 右列：选中条目的详情与操作 ====================
                Box(modifier = Modifier.weight(0.64f).fillMaxHeight()) {
                    val current = railItems.firstOrNull { it.key == selectedKey }
                    // 换条目时重建右列，避免上一条的输入/编辑状态串到这一条
                    androidx.compose.runtime.key(selectedKey) {
                        Column(
                            modifier = Modifier
                                .fillMaxSize()
                                .verticalScroll(rememberScrollState())
                                .padding(end = 12.dp, bottom = 16.dp)
                        ) {
                            when (current) {
                                is RailItem.AddSub -> AddSubDetail(firstModifier, leftTarget) { url, name ->
                                    viewModel.addSource(url, name)
                                }
                                is RailItem.AddEpg -> AddEpgDetail(firstModifier, leftTarget) { url, name ->
                                    viewModel.addEpgSource(url, name)
                                }
                                is RailItem.AddLocal -> AddLocalDetail(firstModifierExitLeft) {
                                    viewModel.openLocalPlaylistPicker()
                                }
                                is RailItem.Local -> LocalDetail(
                                    source = current.source,
                                    index = localSources.indexOfFirst {
                                        it.localSourceId == current.source.localSourceId
                                    },
                                    count = localSources.size,
                                    firstModifier = firstModifierExitLeft,
                                    onRename = { editLocalTarget = current.source },
                                    onDelete = { deleteLocalTarget = current.source },
                                    onExport = { exportSources(listOf(current.source.localSourceId), emptyList()) },
                                    // 首页页签形态保留「点条目看该源频道」：与配置页原来的点击语义一致
                                    onOpenChannels = if (registerHomeEntry) {
                                        {
                                            viewModel.setListSourceTab(ListSourceTab.LOCAL)
                                            viewModel.setPortraitTab(PortraitTab.CHANNELS)
                                        }
                                    } else null,
                                    viewModel = viewModel
                                )
                                is RailItem.Sub -> SubDetail(
                                    source = current.source,
                                    index = current.index,
                                    count = sources.size,
                                    channelCount = channels.count { it.source == current.source.url },
                                    firstModifier = firstModifierExitLeft,
                                    onEdit = { editSubIndex = current.index },
                                    onDelete = { deleteSubIndex = current.index },
                                    onExport = { exportSources(emptyList(), listOf(current.source.url)) },
                                    onOpenChannels = if (registerHomeEntry) {
                                        {
                                            viewModel.setListSourceTab(ListSourceTab.SUBSCRIPTION)
                                            viewModel.setSelectedSource(current.source.url)
                                            viewModel.setPortraitTab(PortraitTab.CHANNELS)
                                        }
                                    } else null,
                                    viewModel = viewModel
                                )
                                is RailItem.Epg -> EpgDetail(
                                    source = current.source,
                                    firstModifier = firstModifierExitLeft,
                                    onEdit = { editEpgIndex = current.index },
                                    onDelete = { deleteEpgIndex = current.index },
                                    viewModel = viewModel
                                )
                                is RailItem.WebAdmin -> WebAdminDetail(
                                    viewModel = viewModel,
                                    firstModifier = firstModifierExitLeft,
                                    qrExpanded = lanQrExpanded,
                                    onQrExpandedChange = { lanQrExpanded = it },
                                    qrToggleFocus = lanQrFocus,
                                    firstRowFocus = detailFirstFocus
                                )
                                is RailItem.Backup -> BackupDetail(viewModel, firstModifierExitLeft)
                                else -> EmptyStateView(
                                    title = "选一条源查看详情",
                                    subtitle = "左侧上下键切换条目，右键进入详情与操作",
                                    modifier = Modifier.fillMaxWidth().padding(top = 24.dp)
                                )
                            }
                        }
                    }
                }
            }
        }
    }

    // ---------------- 弹层：删除确认 / 编辑 ----------------
    deleteLocalTarget?.let { target ->
        AptvAlertDialog(
            title = "删除本地列表",
            message = "将清空 ${target.channelCount} 个列表条目并从本地列表移除，此操作不可恢复。",
            confirmText = "删除",
            dismissText = "取消",
            destructive = true,
            onConfirm = {
                viewModel.deleteLocalSource(target.localSourceId)
                deleteLocalTarget = null
            },
            onDismiss = { deleteLocalTarget = null }
        )
    }
    sources.getOrNull(deleteSubIndex)?.let { target ->
        val name = target.name.ifEmpty { target.url.substringAfterLast('/').take(28) }
        AptvAlertDialog(
            title = "删除订阅源",
            message = "删除后「$name」的频道将从列表移除，此操作不可恢复。",
            confirmText = "删除",
            dismissText = "取消",
            destructive = true,
            onConfirm = {
                viewModel.deleteSource(deleteSubIndex)
                deleteSubIndex = -1
            },
            onDismiss = { deleteSubIndex = -1 }
        )
    }
    epgSources.getOrNull(deleteEpgIndex)?.let { target ->
        val name = target.name.ifEmpty { target.url.substringAfterLast('/').take(28) }
        AptvAlertDialog(
            title = "删除 EPG 源",
            message = "删除后节目单不再更新「$name」，此操作不可恢复。",
            confirmText = "删除",
            dismissText = "取消",
            destructive = true,
            onConfirm = {
                viewModel.deleteEpgSource(deleteEpgIndex)
                deleteEpgIndex = -1
            },
            onDismiss = { deleteEpgIndex = -1 }
        )
    }
    if (batchDeleteStage == 1) {
        AptvAlertDialog(
            title = "删除本地列表",
            message = "将删除所选的 ${selectedLocalIds.size} 个本地列表及其频道，此操作不可恢复。",
            confirmText = "删除",
            dismissText = "取消",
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
            title = "删除订阅源",
            message = "将删除所选的 ${selectedSubKeys.size} 个订阅源，此操作不可恢复。",
            confirmText = "删除",
            dismissText = "取消",
            destructive = true,
            onConfirm = {
                viewModel.deleteSourcesByKeys(selectedSubKeys)
                selectedSubKeys = emptySet()
                batchDeleteStage = 0
            },
            onDismiss = { batchDeleteStage = 0 }
        )
    }
    editLocalTarget?.let { target ->
        SourceEditDialog(
            title = "重命名本地列表",
            initialUrl = "",
            initialName = target.name,
            showUrl = false,
            onDismiss = { editLocalTarget = null },
            onConfirm = { _, name ->
                viewModel.renameLocalSource(target.localSourceId, name)
                editLocalTarget = null
            }
        )
    }
    sources.getOrNull(editSubIndex)?.let { target ->
        val epgIdx = epgSources.indexOfFirst { it.name.isNotBlank() && it.name == target.name }
        SourceEditFormPanel(
            viewModel = viewModel,
            editIndex = editSubIndex,
            initialUrl = target.url,
            initialName = target.name,
            initialEpgUrl = epgSources.getOrNull(epgIdx)?.url.orEmpty(),
            epgSourceIndex = epgIdx,
            onDismiss = { editSubIndex = -1 }
        )
    }
    epgSources.getOrNull(editEpgIndex)?.let { target ->
        SourceEditDialog(
            title = "编辑 EPG 源",
            initialUrl = target.url,
            initialName = target.name,
            onDismiss = { editEpgIndex = -1 },
            onConfirm = { url, name ->
                viewModel.updateEpgSource(editEpgIndex, url, name)
                editEpgIndex = -1
            }
        )
    }
}

// -----------------------------------------------------------------
// 左列条目模型与行
// -----------------------------------------------------------------

/** 左列条目：组标题 / 三类源条目 / 各自的添加入口 / 服务入口 */
private sealed class RailItem(val key: String) {
    class Section(key: String, val title: String) : RailItem(key)
    class Local(val source: IptvLocalSource) : RailItem("local:${source.localSourceId}")
    class Sub(val index: Int, val source: IptvSource) : RailItem("sub:$index")
    class Epg(val index: Int, val source: IptvEpgSource) : RailItem("epg:$index")
    object AddLocal : RailItem("add:local")
    object AddSub : RailItem("add:sub")
    object AddEpg : RailItem("add:epg")
    object WebAdmin : RailItem("svc:web")
    object Backup : RailItem("svc:backup")

    /** 条目所属分组的 key：四个分组项据此区分选中态（哪一组里有当前选中条目） */
    fun groupKey(): String = when (this) {
        is Section -> key
        is Local, AddLocal -> GROUP_LOCAL
        is Sub, AddSub -> GROUP_SUB
        is Epg, AddEpg -> GROUP_EPG
        WebAdmin, Backup -> GROUP_SERVICE
    }

    companion object {
        const val GROUP_LOCAL = "g:local"
        const val GROUP_SUB = "g:sub"
        const val GROUP_EPG = "g:epg"
        const val GROUP_SERVICE = "g:svc"
    }
}

private fun Set<String>.toggle(key: String): Set<String> =
    if (key in this) this - key else this + key

/**
 * 左列行的玻璃底座（分组项、源条目、添加入口共用一份）。
 *
 * 玻璃开启且设备支持时走 [staticGlass]：霜层、顶部光泽、断面描边全部读
 * GlassMaterials / GlassTuning，与「编辑 / 完成」胶囊、工具栏图标按钮、右列分组卡片
 * 是同一份材质，不另写一套绘制。关闭或 API29 以下回落到 [fallback]（原来那套实底 /
 * 半透底 + 圆角裁切），观感不回退。
 *
 * @param tint 选中态的染色层：非 null 时铺在玻璃之上，加玻璃后仍一眼认出当前选中项
 */
@Composable
private fun Modifier.railGlass(shape: Shape, tint: Color?, fallback: Modifier): Modifier =
    then(
        if (LocalLiquidGlass.current && isLiquidGlassSupported()) {
            Modifier
                .staticGlass(shape)
                .then(if (tint != null) Modifier.background(tint, shape) else Modifier)
        } else {
            fallback
        }
    )

/** 组标题：玻璃条 + 组名，不可聚焦（上下键直接跨过它到下一组的条目） */
@Composable
private fun RailSectionLabel(title: String, active: Boolean) {
    val shape = RoundedCornerShape(10.dp)
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .padding(top = 6.dp, bottom = 2.dp)
            .railGlass(
                shape = shape,
                tint = if (active) tvPalette.accentFill.copy(alpha = 0.16f) else null,
                // 关闭/降级：原来就是一行灰字，不加底
                fallback = Modifier
            )
            .padding(horizontal = 10.dp, vertical = 4.dp)
    ) {
        Text(
            text = title,
            color = if (active) tvPalette.accentText else MaterialTheme.colorScheme.onSurfaceVariant,
            fontSize = 12.sp,
            fontWeight = FontWeight.Medium,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

/**
 * 左列条目行：标题 + 副标题 + 启用状态点，选中/聚焦都视觉可辨。
 * 行本身可聚焦（点击与焦点都挂在这一整行上）。行底是左列共用的玻璃底座，
 * 焦点环仍画在 `clickable` 外层（[tvFocusBorder] 位置与粗细不变）。
 */
@Composable
private fun RailRow(
    title: String,
    subtitle: String,
    enabledState: Boolean?,
    icon: ImageVector,
    selected: Boolean,
    checked: Boolean,
    editMode: Boolean,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    val shape = RoundedCornerShape(10.dp)
    val wash = tvPalette.accentFill.copy(alpha = 0.16f)
    Box(
        modifier = modifier
            .fillMaxWidth()
            .tvFocusBorder(cornerRadius = 10)
            .railGlass(
                shape = shape,
                tint = if (selected) wash else null,
                fallback = Modifier
                    .clip(shape)
                    .background(if (selected) wash else tvPalette.borderSubtle, shape)
            )
            .clickable(onClick = onClick)
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (editMode) {
                Icon(
                    Icons.Default.CheckCircle,
                    contentDescription = null,
                    tint = if (checked) tvPalette.accentGraphic
                    else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.35f),
                    modifier = Modifier.size(16.dp)
                )
                Spacer(modifier = Modifier.width(8.dp))
            }
            Icon(
                icon,
                contentDescription = null,
                tint = if (selected) tvPalette.accentGraphic else MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.size(16.dp)
            )
            Spacer(modifier = Modifier.width(8.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = title,
                    color = MaterialTheme.colorScheme.onSurface,
                    fontSize = 14.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
                Text(
                    text = subtitle,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 11.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }
            if (enabledState != null) {
                Spacer(modifier = Modifier.width(6.dp))
                Box(
                    modifier = Modifier
                        .size(7.dp)
                        .background(
                            if (enabledState) tvPalette.success
                            else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.35f),
                            RoundedCornerShape(4.dp)
                        )
                )
            }
        }
    }
}

/** 左列的「添加 / 服务」入口行：主色图标 + 主色文字，与源条目区分开 */
@Composable
private fun RailActionRow(
    title: String,
    icon: ImageVector,
    selected: Boolean,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    val shape = RoundedCornerShape(10.dp)
    val wash = tvPalette.accentFill.copy(alpha = 0.16f)
    Box(
        modifier = modifier
            .fillMaxWidth()
            .tvFocusBorder(cornerRadius = 10)
            .railGlass(
                shape = shape,
                tint = if (selected) wash else null,
                // 关闭/降级：原来未选中是透明底、选中才铺主色薄染
                fallback = Modifier
                    .clip(shape)
                    .background(if (selected) wash else Color.Transparent, shape)
            )
            .clickable(onClick = onClick)
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Icon(icon, contentDescription = null, tint = tvPalette.accentGraphic, modifier = Modifier.size(16.dp))
            Spacer(modifier = Modifier.width(8.dp))
            Text(
                text = title,
                color = tvPalette.accentText,
                fontSize = 14.sp,
                fontWeight = FontWeight.Medium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
    }
}

/** 左列工具栏的文字胶囊（编辑 / 完成） */
@Composable
private fun RailChip(text: String, onClick: () -> Unit) {
    AptvGlassChip(cornerRadius = 14.dp) {
        Text(
            text = text,
            color = tvPalette.accentText,
            fontSize = 13.sp,
            fontWeight = FontWeight.Medium,
            modifier = Modifier
                .tvFocusBorder(cornerRadius = 10)
                .clickable(onClick = onClick)
                .padding(horizontal = 12.dp, vertical = 6.dp)
        )
    }
}

/** 左列工具栏的图标动作（刷新 / 全选 / 批量删除 / 批量导出） */
@Composable
private fun RailIconAction(
    icon: ImageVector,
    label: String,
    enabled: Boolean = true,
    destructive: Boolean = false,
    busy: Boolean = false,
    onClick: () -> Unit,
) {
    if (busy) {
        androidx.compose.material3.CircularProgressIndicator(
            modifier = Modifier.size(28.dp).padding(5.dp),
            color = tvPalette.accentGraphic,
            strokeWidth = 2.dp
        )
        Spacer(modifier = Modifier.width(4.dp))
        return
    }
    val tint = when {
        !enabled -> MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.35f)
        destructive -> MaterialTheme.colorScheme.error
        else -> tvPalette.accentGraphic
    }
    // 玻璃底座：与「编辑 / 完成」胶囊及页面其它图标按钮共用同一套静态玻璃
    // （AptvGlassChip 内部即 Modifier.staticGlass + GlassMaterials / GlassTuning，跟随玻璃设置降级）
    AptvGlassChip(
        cornerRadius = 14.dp,
        modifier = Modifier
            .size(28.dp)
            .then(if (enabled) Modifier.tvFocusBorder(cornerRadius = 14) else Modifier)
            .then(if (enabled) Modifier.clickable(onClick = onClick) else Modifier)
    ) {
        Icon(
            icon,
            contentDescription = label,
            tint = tint,
            modifier = Modifier.fillMaxSize().padding(5.dp)
        )
    }
    Spacer(modifier = Modifier.width(4.dp))
}

// -----------------------------------------------------------------
// 右列：添加表单
// -----------------------------------------------------------------

/** 添加订阅源：表单就在右列，不再往页面下方追加输入行 */
@Composable
private fun AddSubDetail(
    firstModifier: Modifier,
    leftTarget: FocusRequester,
    onAdd: (url: String, name: String) -> Unit,
) {
    var url by remember { mutableStateOf(TextFieldValue("")) }
    var name by remember { mutableStateOf(TextFieldValue("")) }
    val context = LocalContext.current

    AptvSectionHeader("添加订阅源")
    AptvGroupCard {
        Column(
            modifier = Modifier.fillMaxWidth().padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            TvFormField(
                value = url,
                onValueChange = { url = it },
                placeholder = "输入 M3U 订阅源 URL",
                leftTarget = leftTarget,
                modifier = firstModifier
            )
            TvFormField(
                value = name,
                onValueChange = { name = it },
                placeholder = "名称（可选）",
                leftTarget = leftTarget
            )
            Text(
                text = "填好地址点「添加」即保存，并自动拉取该源的频道。",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 12.sp
            )
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                OutlinedButton(
                    onClick = {
                        val clipboard = context.getSystemService(android.content.Context.CLIPBOARD_SERVICE)
                            as? android.content.ClipboardManager
                        val pasted = clipboard?.primaryClip?.takeIf { it.itemCount > 0 }
                            ?.getItemAt(0)?.text?.toString()?.trim().orEmpty()
                        if (pasted.startsWith("http://", true) || pasted.startsWith("https://", true)) {
                            onAdd(pasted, name.text.trim())
                            url = TextFieldValue("")
                            name = TextFieldValue("")
                        } else {
                            url = TextFieldValue(pasted)
                        }
                    },
                    modifier = Modifier.tvFocusBorder()
                ) {
                    Text("读取剪贴板")
                }
                Spacer(modifier = Modifier.width(8.dp))
                Button(
                    onClick = {
                        if (url.text.isNotBlank()) {
                            onAdd(url.text.trim(), name.text.trim())
                            url = TextFieldValue("")
                            name = TextFieldValue("")
                        }
                    },
                    enabled = url.text.isNotBlank(),
                    modifier = Modifier.tvFocusBorder()
                ) {
                    Icon(Icons.Default.Add, contentDescription = null, tint = tvPalette.accentOn, modifier = Modifier.size(16.dp))
                    Spacer(modifier = Modifier.width(4.dp))
                    Text("添加")
                }
            }
        }
    }
}

/** 添加 EPG 源 */
@Composable
private fun AddEpgDetail(
    firstModifier: Modifier,
    leftTarget: FocusRequester,
    onAdd: (url: String, name: String) -> Unit,
) {
    var url by remember { mutableStateOf(TextFieldValue("")) }
    var name by remember { mutableStateOf(TextFieldValue("")) }

    AptvSectionHeader("添加 EPG 源")
    AptvGroupCard {
        Column(
            modifier = Modifier.fillMaxWidth().padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            TvFormField(
                value = url,
                onValueChange = { url = it },
                placeholder = "输入 EPG 订阅源 URL（XMLTV）",
                leftTarget = leftTarget,
                modifier = firstModifier
            )
            TvFormField(
                value = name,
                onValueChange = { name = it },
                placeholder = "名称（可选）",
                leftTarget = leftTarget
            )
            Text(
                text = "保存后自动重载 EPG，节目单随后更新。",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 12.sp
            )
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                Button(
                    onClick = {
                        if (url.text.isNotBlank()) {
                            onAdd(url.text.trim(), name.text.trim())
                            url = TextFieldValue("")
                            name = TextFieldValue("")
                        }
                    },
                    enabled = url.text.isNotBlank(),
                    modifier = Modifier.tvFocusBorder()
                ) {
                    Icon(Icons.Default.Add, contentDescription = null, tint = tvPalette.accentOn, modifier = Modifier.size(16.dp))
                    Spacer(modifier = Modifier.width(4.dp))
                    Text("添加")
                }
            }
        }
    }
}

/**
 * 表单输入框：光标已在最左时按遥控器左键，把焦点交回左侧条目列表。
 * 输入框会自己消费 LEFT/RIGHT 做光标移动，不加这一层的话焦点会被输入框吃住、
 * 遥控器回不到左列（电视上尤其明显）。
 *
 * 电视上聚焦只是高亮，按 OK 才进入编辑并弹出输入法；编辑态按返回先收起输入法，
 * 再按一次才离开输入框（[tvFieldEditKeys]）。手机 / 平板点进输入框即可输入。
 */
@Composable
private fun TvFormField(
    value: TextFieldValue,
    onValueChange: (TextFieldValue) -> Unit,
    placeholder: String,
    leftTarget: FocusRequester,
    modifier: Modifier = Modifier,
) {
    val edit = rememberTvFieldEditState()
    OutlinedTextField(
        value = value,
        onValueChange = onValueChange,
        placeholder = { Text(placeholder, color = MaterialTheme.colorScheme.onSurfaceVariant) },
        singleLine = true,
        readOnly = !edit.editing,
        shape = RoundedCornerShape(8.dp),
        modifier = modifier
            .fillMaxWidth()
            .tvFieldEditKeys(edit)
            .tvTextField()
            .onPreviewKeyEvent { ev ->
                if (ev.type == KeyEventType.KeyDown && ev.key == Key.DirectionLeft &&
                    value.selection.collapsed && value.selection.start == 0
                ) {
                    leftTarget.requestFocus()
                    true
                } else {
                    false
                }
            }
    )
}

/** 导入本地列表：本地条目由导入的文件/文件夹生成，入口同样放在右列 */
@Composable
private fun AddLocalDetail(firstModifier: Modifier, onImport: () -> Unit) {
    AptvSectionHeader("导入本地列表")
    AptvGroupCard {
        AptvRow(
            icon = Icons.Default.PlaylistAdd,
            title = "导入播放列表文件",
            subtitle = "选择 M3U / M3U8，导入后生成一条本地列表",
            modifier = firstModifier,
            onClick = onImport
        )
    }
    Text(
        text = "本地列表的条目、频道数、启停在左侧逐条列出，选中即可改。",
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        fontSize = 12.sp,
        modifier = Modifier.padding(start = 24.dp, top = 10.dp, end = 24.dp)
    )
}

// -----------------------------------------------------------------
// 右列：三类源的详情与操作
// -----------------------------------------------------------------

@Composable
private fun LocalDetail(
    viewModel: AppViewModel,
    source: IptvLocalSource,
    index: Int,
    count: Int,
    firstModifier: Modifier,
    onRename: () -> Unit,
    onDelete: () -> Unit,
    onExport: () -> Unit,
    onOpenChannels: (() -> Unit)? = null,
) {
    AptvSectionHeader("本地列表")
    AptvGroupCard {
        Column(modifier = Modifier.fillMaxWidth().padding(12.dp)) {
            Text(
                text = source.name.ifEmpty { "本地列表" },
                color = MaterialTheme.colorScheme.onSurface,
                fontSize = 16.sp,
                fontWeight = FontWeight.SemiBold,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis
            )
            Text(
                text = "${source.channelCount} 个频道" + if (source.kind.isNotEmpty()) " · ${source.kind}" else "",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 12.sp,
                modifier = Modifier.padding(top = 2.dp)
            )
        }
    }
    AptvSectionHeader("操作")
    AptvGroupCard {
        AptvSwitchRow(
            icon = Icons.Default.CheckCircle,
            title = if (source.enabled) "已启用" else "已停用",
            checked = source.enabled,
            onCheckedChange = { viewModel.setLocalSourceEnabled(source.localSourceId, it) },
            modifier = firstModifier
        )
        AptvRow(icon = Icons.Default.Edit, title = "重命名", onClick = onRename)
        if (onOpenChannels != null) {
            AptvRow(
                icon = Icons.Default.PlaylistAdd,
                title = "查看此源的频道",
                onClick = onOpenChannels
            )
        }
        AptvRow(
            icon = Icons.Default.ArrowUpward,
            title = "上移",
            disabled = index <= 0,
            onClick = { if (index > 0) viewModel.moveLocalSource(index, index - 1) }
        )
        AptvRow(
            icon = Icons.Default.ArrowDownward,
            title = "下移",
            disabled = index < 0 || index >= count - 1,
            onClick = { if (index in 0 until count - 1) viewModel.moveLocalSource(index, index + 1) }
        )
        AptvRow(icon = Icons.Default.FileDownload, title = "导出为 M3U", onClick = onExport)
        AptvRow(icon = Icons.Default.Delete, title = "删除", onClick = onDelete)
    }
}

@Composable
private fun SubDetail(
    viewModel: AppViewModel,
    source: IptvSource,
    index: Int,
    count: Int,
    channelCount: Int,
    firstModifier: Modifier,
    onEdit: () -> Unit,
    onDelete: () -> Unit,
    onExport: () -> Unit,
    onOpenChannels: (() -> Unit)? = null,
) {
    AptvSectionHeader("订阅源")
    AptvGroupCard {
        Column(modifier = Modifier.fillMaxWidth().padding(12.dp)) {
            Text(
                text = source.name.ifEmpty { source.url.substringAfterLast('/').take(28) },
                color = MaterialTheme.colorScheme.onSurface,
                fontSize = 16.sp,
                fontWeight = FontWeight.SemiBold,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis
            )
            Text(
                text = source.url,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 12.sp,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(top = 2.dp)
            )
            Text(
                text = "$channelCount 个频道" +
                    if (!source.lastUpdate.isNullOrEmpty()) " · 更新 ${source.lastUpdate}" else "",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 12.sp,
                modifier = Modifier.padding(top = 2.dp)
            )
        }
    }
    AptvSectionHeader("操作")
    AptvGroupCard {
        AptvSwitchRow(
            icon = Icons.Default.CheckCircle,
            title = if (source.enabled) "已启用" else "已停用",
            checked = source.enabled,
            onCheckedChange = { viewModel.toggleSourceEnabled(index, it) },
            modifier = firstModifier
        )
        AptvRow(icon = Icons.Default.Edit, title = "编辑地址与名称", onClick = onEdit)
        if (onOpenChannels != null) {
            AptvRow(
                icon = Icons.Default.Language,
                title = "查看此源的频道",
                onClick = onOpenChannels
            )
        }
        AptvRow(
            icon = Icons.Default.ArrowUpward,
            title = "上移",
            disabled = index <= 0,
            onClick = { if (index > 0) viewModel.moveSource(index, index - 1) }
        )
        AptvRow(
            icon = Icons.Default.ArrowDownward,
            title = "下移",
            disabled = index < 0 || index >= count - 1,
            onClick = { if (index in 0 until count - 1) viewModel.moveSource(index, index + 1) }
        )
        AptvRow(
            icon = Icons.Default.Refresh,
            title = "重新拉取此源",
            onClick = { viewModel.reloadSources() }
        )
        AptvRow(icon = Icons.Default.FileDownload, title = "导出为 M3U", onClick = onExport)
        AptvRow(icon = Icons.Default.Delete, title = "删除", onClick = onDelete)
    }
}

@Composable
private fun EpgDetail(
    viewModel: AppViewModel,
    source: IptvEpgSource,
    firstModifier: Modifier,
    onEdit: () -> Unit,
    onDelete: () -> Unit,
) {
    AptvSectionHeader("EPG 源")
    AptvGroupCard {
        Column(modifier = Modifier.fillMaxWidth().padding(12.dp)) {
            Text(
                text = source.name.ifEmpty { source.url.substringAfterLast('/').take(28) },
                color = MaterialTheme.colorScheme.onSurface,
                fontSize = 16.sp,
                fontWeight = FontWeight.SemiBold,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis
            )
            Text(
                text = source.url,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 12.sp,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(top = 2.dp)
            )
            if (!source.lastUpdate.isNullOrEmpty()) {
                Text(
                    text = "更新 ${source.lastUpdate}",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 12.sp,
                    modifier = Modifier.padding(top = 2.dp)
                )
            }
        }
    }
    AptvSectionHeader("操作")
    AptvGroupCard {
        AptvRow(
            icon = Icons.Default.Edit,
            title = "编辑地址与名称",
            modifier = firstModifier,
            onClick = onEdit
        )
        AptvRow(
            icon = Icons.Default.Refresh,
            title = "重新拉取节目单",
            onClick = { viewModel.reloadEpgSources() }
        )
        AptvRow(icon = Icons.Default.Delete, title = "删除", onClick = onDelete)
    }
}

// -----------------------------------------------------------------
// 右列：服务（局域网管理 / 备份与恢复）
// -----------------------------------------------------------------

/**
 * 右列：局域网管理。
 *
 * 二维码展开态由布局层持有（[qrExpanded] / [onQrExpandedChange]）：BACK 要按
 * 「展开区 → 展开它的那一行 → 左列条目」逐级退回，状态放在这里就只能二选一
 * （就地收起或直接退出整页）。这里只负责渲染与回调。
 */
@Composable
private fun WebAdminDetail(
    viewModel: AppViewModel,
    firstModifier: Modifier,
    qrExpanded: Boolean,
    onQrExpandedChange: (Boolean) -> Unit,
    qrToggleFocus: FocusRequester,
    firstRowFocus: FocusRequester,
) {
    val adminUrl by viewModel.adminServerUrl.collectAsState()
    val adminToken by viewModel.adminServerToken.collectAsState()
    val adminRunning by viewModel.adminServerRunning.collectAsState()
    val adminCountdown by viewModel.adminCountdown.collectAsState()
    var autoStop by remember { mutableStateOf(viewModel.getAdminAutoStop()) }
    // 首次进这一条时由布局的初焦逻辑决定落点，这里只在「启停切换」时补焦点
    var lastRunning by remember { mutableStateOf<Boolean?>(null) }
    LaunchedEffect(adminRunning) {
        autoStop = viewModel.getAdminAutoStop()
        if (adminRunning) onQrExpandedChange(true)
        val previous = lastRunning
        lastRunning = adminRunning
        if (previous != null && previous != adminRunning) {
            // 启停会把「启动 / 停止」这一行整块换成信息栏（或反过来），原来拿着焦点的节点
            // 随之被移出组合，遥控器焦点凭空消失、方向键全无反应。这里把焦点落到新分支的
            // 首个可操作项：启动后是二维码按钮，停止后是「启动局域网管理」行。
            requestFocusWithRetry(if (adminRunning) qrToggleFocus else firstRowFocus)
        }
    }

    AptvSectionHeader("局域网管理")
    AptvGroupCard {
        if (adminRunning && adminUrl.isNotEmpty()) {
            Column(modifier = Modifier.fillMaxWidth().padding(12.dp)) {
                LanAdminInfoBar(
                    url = adminUrl,
                    token = adminToken,
                    showQrCode = qrExpanded,
                    onToggleQr = onQrExpandedChange,
                    countdown = adminCountdown,
                    qrToggleModifier = Modifier.focusRequester(qrToggleFocus)
                )
            }
            AptvRowDivider()
            // 开关行、令牌行与卡片内其它行同一档内边距（12dp），不再贴着玻璃边缘
            Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp)) {
                SwitchRow(
                    title = "5 分钟自动关闭",
                    checked = autoStop,
                    onCheckedChange = {
                        autoStop = it
                        viewModel.setAdminAutoStop(it)
                    }
                )
            }
            AptvRowDivider()
            AptvRow(
                icon = Icons.Default.Language,
                title = "停止局域网管理",
                modifier = firstModifier,
                onClick = { viewModel.toggleAdminServer() }
            )
        } else {
            AptvRow(
                icon = Icons.Default.Language,
                title = "启动局域网管理",
                subtitle = "TV 端遥控器输入不便，启动后用手机浏览器扫码管理",
                // 这一行按下去是就地把局域网管理展开（就地出现地址与二维码），不是进入新页面：
                // 用下箭头表示可展开，避免右箭头让人以为会跳页
                expanded = false,
                modifier = firstModifier,
                onClick = { viewModel.toggleAdminServer() }
            )
            AptvRowDivider()
            Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp)) {
                LanAdminTokenInput(viewModel = viewModel)
            }
            AptvRowDivider()
            Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp)) {
                SwitchRow(
                    title = "5 分钟自动关闭",
                    checked = autoStop,
                    onCheckedChange = {
                        autoStop = it
                        viewModel.setAdminAutoStop(it)
                    }
                )
            }
        }
    }
}

@Composable
private fun BackupDetail(viewModel: AppViewModel, firstModifier: Modifier) {
    val pickFileLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocument()
    ) { uri ->
        if (uri != null) viewModel.importConfig(uri)
    }
    AptvSectionHeader("备份与恢复")
    AptvGroupCard {
        AptvRow(
            icon = Icons.Default.Save,
            title = "导出配置",
            subtitle = "订阅源、EPG 源、收藏与播放器设置导出为 JSON",
            modifier = firstModifier,
            onClick = { viewModel.exportConfig() }
        )
        AptvRowDivider()
        AptvRow(
            icon = Icons.Default.SettingsBackupRestore,
            title = "从文件恢复",
            subtitle = "重装或换机后选择备份文件恢复",
            onClick = { pickFileLauncher.launch(arrayOf("application/json")) }
        )
    }
}
