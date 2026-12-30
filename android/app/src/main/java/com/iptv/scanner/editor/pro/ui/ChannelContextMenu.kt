package com.iptv.scanner.editor.pro.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.RadioButtonUnchecked
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.data.IptvChannel
import com.iptv.scanner.editor.pro.player.ProgressHelper
import com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import kotlinx.coroutines.delay

/**
 * 频道卡片长按菜单 + 批量选择的顶栏/操作条。
 *
 * 三种形态（手机竖屏、平板横屏、TV）共用这一套：
 * - 长按任意页签的频道卡片 → [ChannelContextMenuHost] 弹出同一张浮动卡片菜单；
 * - 批量选择状态放在 AppViewModel 里，任意页签都能进入，卡片上的圆形选择钮与顶栏同一套样式。
 */

/** 本地频道判定：与各页签的过滤口径一致（订阅频道 source 非空，不允许删除） */
internal fun IptvChannel.isLocalEntry(): Boolean =
    source.isEmpty() || ProgressHelper.isLocalFile(url)

/**
 * 频道长按上下文菜单。
 *
 * 全局只挂一份（MainPlayerScreen 顶层）：菜单状态在 ViewModel 里，
 * 若每个列表各挂一份，多个列表同时存在时会弹出多张菜单。
 */
@Composable
internal fun ChannelContextMenuHost(viewModel: AppViewModel) {
    val menuIdx by viewModel.channelMenuIdx.collectAsState()
    val channels by viewModel.channels.collectAsState()
    val favorites by viewModel.favorites.collectAsState()
    val channel = channels.getOrNull(menuIdx)

    // 菜单打开期间列表可能被刷新（删除 / 换源）：目标失效就直接收起，避免弹出空菜单
    LaunchedEffect(menuIdx, channel) {
        if (menuIdx >= 0 && channel == null) viewModel.closeChannelMenu()
    }
    if (menuIdx < 0 || channel == null) return

    var showDeleteConfirm by remember(menuIdx) { mutableStateOf(false) }
    val context = LocalContext.current
    val isFav = favorites.contains(menuIdx)

    if (showDeleteConfirm) {
        DestructiveConfirmDialog(
            title = "删除频道",
            text = "将删除「${channel.name}」这个列表条目，此操作不可恢复。",
            confirmText = "删除",
            onDismiss = {
                showDeleteConfirm = false
                viewModel.closeChannelMenu()
            },
            onConfirm = {},
            checkboxLabel = "同时删除本地文件",
            checkedHint = "仅删除应用管理目录内的文件；超出范围的文件会跳过。",
            onConfirmChecked = { checked ->
                showDeleteConfirm = false
                viewModel.closeChannelMenu()
                viewModel.deleteChannel(menuIdx, checked)
            }
        )
        return
    }

    // 菜单项按现有能力裁剪；订阅频道不允许删除，删除项置灰保留（让用户看到限制在哪）
    // 「进入批量模式」只属于频道列表页：播放页长按打开时（allowSelection=false）不提供。
    val allowSelection by viewModel.channelMenuAllowSelection.collectAsState()
    val items = buildList {
        add(ChannelMenuItem("查看频道详情") { viewModel.toggleChannelInfo(menuIdx) })
        if (allowSelection) {
            add(ChannelMenuItem("进入批量模式") { viewModel.enterSelection(menuIdx) })
        }
        add(
            ChannelMenuItem(if (isFav) "取消收藏" else "添加到收藏") {
                viewModel.toggleFavoriteChannel(menuIdx)
            }
        )
        add(ChannelMenuItem("刷新预览图") { viewModel.refreshChannelThumbnails(listOf(channel)) })
        add(
            ChannelMenuItem("拷贝频道链接") {
                copyChannelUrl(context, channel.url)
                viewModel.showOsd("已复制频道链接", channel.name)
            }
        )
        add(
            ChannelMenuItem(
                label = "删除频道",
                enabled = channel.isLocalEntry(),
                destructive = true
            ) { showDeleteConfirm = true }
        )
    }

    // 打开时把焦点落到第一项：菜单是同一 window 内的覆盖层（不是 Dialog），
    // 这样才能用遥控器方向键走到各项。首帧 focus target 可能还没挂上，这里重试几次。
    val itemRequesters = remember(menuIdx) { List(items.size) { FocusRequester() } }
    var focusedIndex by remember(menuIdx) { mutableStateOf(0) }
    LaunchedEffect(menuIdx, items.size) {
        delay(60)
        com.iptv.scanner.editor.pro.ui.tv.requestFocusWithRetry(
            itemRequesters.first(),
            attempts = 20,
            delayMs = 60
        )
    }

    // 返回键先退菜单（批量态由 MainPlayerScreen 的 BackHandler 处理）
    BackHandler(enabled = true) { viewModel.closeChannelMenu() }

    Box(
        modifier = Modifier
            .fillMaxSize()
            // 与信息弹窗同一档蒙层：视频背景太亮时卡片里的文字会看不清
            .background(
                androidx.compose.ui.graphics.Color.Black.copy(
                    alpha = if (com.iptv.scanner.editor.pro.ui.theme.isDarkTheme()) 0.62f else 0.42f
                )
            )
            // 蒙层只用触摸关闭，不参与焦点
            .pointerInput(Unit) { detectTapGestures { viewModel.closeChannelMenu() } },
        contentAlignment = Alignment.Center
    ) {
        com.iptv.scanner.editor.pro.ui.theme.LiquidGlassSurface(
            enabled = LocalLiquidGlass.current && isLiquidGlassSupported(),
            cornerRadius = 20.dp,
            staticGlass = true,
            fallbackColor = MaterialTheme.colorScheme.surface,
            modifier = Modifier
                .widthIn(max = 360.dp)
                .fillMaxWidth(0.88f)
                // 卡片底：玻璃在视频上方采不到背景（静态玻璃几乎透明），
                // 不加这层实底的话菜单文字会直接叠在画面上
                .clip(RoundedCornerShape(20.dp))
                .background(MaterialTheme.colorScheme.surfaceContainerHigh.copy(alpha = 0.9f))
                // 点菜单内部不穿透到蒙层，避免一碰卡片就把菜单关掉
                .pointerInput(Unit) { detectTapGestures { } }
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 8.dp)
                    // 方向键只在菜单内部移动：几何焦点搜索会跑到下层频道列表上，
                    // 这里显式按焦点下标移动并吃掉左右键，把焦点留在菜单里
                    .onPreviewKeyEvent { event ->
                        if (event.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                        when (event.key) {
                            Key.DirectionDown -> {
                                focusedIndex = (focusedIndex + 1).coerceAtMost(items.lastIndex)
                                runCatching { itemRequesters[focusedIndex].requestFocus() }
                                true
                            }
                            Key.DirectionUp -> {
                                focusedIndex = (focusedIndex - 1).coerceAtLeast(0)
                                runCatching { itemRequesters[focusedIndex].requestFocus() }
                                true
                            }
                            Key.DirectionLeft, Key.DirectionRight -> true
                            else -> false
                        }
                    }
            ) {
                Text(
                    text = channel.name,
                    color = MaterialTheme.colorScheme.onSurface,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 20.dp, vertical = 10.dp)
                )
                HorizontalDivider(
                    color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.3f),
                    modifier = Modifier.padding(horizontal = 12.dp)
                )
                items.forEachIndexed { index, item ->
                    MenuRow(
                        item = item,
                        focusRequester = itemRequesters[index],
                        onFocus = { focusedIndex = index },
                        onRun = {
                            if (item.enabled) {
                                // 删除要先留在菜单里弹确认，其余动作先关菜单再执行
                                if (!item.destructive) viewModel.closeChannelMenu()
                                item.action()
                            }
                        }
                    )
                }
            }
        }
    }
}

private data class ChannelMenuItem(
    val label: String,
    val enabled: Boolean = true,
    val destructive: Boolean = false,
    val action: () -> Unit
)

@Composable
private fun MenuRow(
    item: ChannelMenuItem,
    focusRequester: FocusRequester?,
    onFocus: () -> Unit,
    onRun: () -> Unit
) {
    val color = when {
        !item.enabled -> MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.45f)
        item.destructive -> MaterialTheme.colorScheme.error
        else -> MaterialTheme.colorScheme.onSurface
    }
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 12.dp, vertical = 2.dp)
            .clip(RoundedCornerShape(10.dp))
            .tvFocusBorder(cornerRadius = 10)
            // focusRequester 必须在 clickable（焦点目标）之前，放在后面抢不到焦点
            .then(if (focusRequester != null) Modifier.focusRequester(focusRequester) else Modifier)
            .onFocusChanged { if (it.isFocused) onFocus() }
            .clickable(enabled = item.enabled) { onRun() }
            .padding(horizontal = 12.dp, vertical = 13.dp)
    ) {
        Text(text = item.label, color = color, fontSize = 15.sp)
    }
}

/** 复制频道链接到剪贴板 */
internal fun copyChannelUrl(context: Context, url: String) {
    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return
    clipboard.setPrimaryClip(ClipData.newPlainText("频道链接", url))
}

/**
 * 批量选择顶栏：退出 / 当前列表名 / 操作 N 项 / 全选。
 *
 * 进入批量模式后各页面用它替换原来的标题栏，退出后恢复原样。
 */
@Composable
internal fun ChannelSelectionTopBar(
    listName: String,
    selectedCount: Int,
    totalCount: Int,
    onExit: () -> Unit,
    onSelectAll: () -> Unit,
    modifier: Modifier = Modifier,
    compact: Boolean = false
) {
    val fontSize = if (compact) 12.sp else 14.sp
    val buttonPadding = PaddingValues(horizontal = if (compact) 4.dp else 8.dp)
    Row(
        modifier = modifier.fillMaxWidth().padding(horizontal = if (compact) 4.dp else 8.dp, vertical = 2.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        TextButton(
            onClick = onExit,
            contentPadding = buttonPadding,
            modifier = Modifier.tvFocusBorder(cornerRadius = 8)
        ) {
            Text("退出", fontSize = fontSize)
        }
        Text(
            text = listName,
            color = MaterialTheme.colorScheme.onSurface,
            fontSize = fontSize,
            fontWeight = FontWeight.Medium,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            textAlign = TextAlign.Center,
            modifier = Modifier.weight(1f).padding(horizontal = 4.dp)
        )
        Text(
            text = "操作 $selectedCount 项",
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            fontSize = fontSize,
            maxLines = 1
        )
        TextButton(
            onClick = onSelectAll,
            enabled = selectedCount < totalCount,
            contentPadding = buttonPadding,
            modifier = Modifier.tvFocusBorder(cornerRadius = 8)
        ) {
            Text("全选", fontSize = fontSize)
        }
    }
}

/**
 * 批量操作条：收藏 / 取消收藏 / 刷新预览图 / 删除。
 *
 * 删除只在本地页签可用；收藏与预览图在任何页签都可用。
 */
@Composable
internal fun ChannelSelectionActionBar(
    selectedCount: Int,
    canDelete: Boolean,
    onFavorite: () -> Unit,
    onUnfavorite: () -> Unit,
    onRefreshThumbnails: () -> Unit,
    onDelete: () -> Unit,
    modifier: Modifier = Modifier,
    compact: Boolean = false
) {
    val fontSize = if (compact) 11.sp else 13.sp
    val enabled = selectedCount > 0
    val contentPadding = PaddingValues(horizontal = if (compact) 4.dp else 6.dp)
    AptvGlassChip(cornerRadius = 16.dp, modifier = modifier) {
        Row(
            modifier = Modifier
                // 玻璃关闭时 AptvGlassChip 不画底，这里补一层实底保证工具栏可读
                .background(
                    if (LocalLiquidGlass.current) androidx.compose.ui.graphics.Color.Transparent
                    else MaterialTheme.colorScheme.surfaceVariant,
                    RoundedCornerShape(16.dp)
                )
                .padding(horizontal = if (compact) 4.dp else 8.dp, vertical = 2.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(if (compact) 0.dp else 2.dp)
        ) {
            TextButton(
                onClick = onFavorite,
                enabled = enabled,
                contentPadding = contentPadding,
                modifier = Modifier.tvFocusBorder(cornerRadius = 8)
            ) { Text("收藏", fontSize = fontSize) }
            TextButton(
                onClick = onUnfavorite,
                enabled = enabled,
                contentPadding = contentPadding,
                modifier = Modifier.tvFocusBorder(cornerRadius = 8)
            ) { Text("取消收藏", fontSize = fontSize) }
            TextButton(
                onClick = onRefreshThumbnails,
                enabled = enabled,
                contentPadding = contentPadding,
                modifier = Modifier.tvFocusBorder(cornerRadius = 8)
            ) { Text("刷新预览图", fontSize = fontSize) }
            if (canDelete) {
                TextButton(
                    onClick = onDelete,
                    enabled = enabled,
                    contentPadding = contentPadding,
                    modifier = Modifier.tvFocusBorder(cornerRadius = 8)
                ) {
                    Text(
                        "删除",
                        fontSize = fontSize,
                        color = if (enabled) MaterialTheme.colorScheme.error
                        else MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
        }
    }
}

/** 卡片右上角的圆形选择钮：批量模式下出现，选中态与整页玻璃风格一致 */
@Composable
internal fun ChannelSelectionDot(
    selected: Boolean,
    onToggle: () -> Unit,
    modifier: Modifier = Modifier
) {
    val accent = tvPalette.accentGraphic
    Box(
        modifier = modifier
            .clip(androidx.compose.foundation.shape.CircleShape)
            .background(
                if (selected) accent.copy(alpha = 0.9f) else androidx.compose.ui.graphics.Color.Black.copy(alpha = 0.55f)
            )
            .tvFocusBorder(cornerRadius = 12)
            .clickable { onToggle() }
            .padding(3.dp),
        contentAlignment = Alignment.Center
    ) {
        androidx.compose.material3.Icon(
            imageVector = if (selected) androidx.compose.material.icons.Icons.Default.Check
            else androidx.compose.material.icons.Icons.Default.RadioButtonUnchecked,
            contentDescription = if (selected) "已选中" else "未选中",
            tint = if (selected) tvPalette.accentOn else androidx.compose.ui.graphics.Color.White,
            modifier = Modifier.size(16.dp)
        )
    }
}
