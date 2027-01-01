package com.iptv.scanner.editor.pro.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Language
import androidx.compose.material.icons.filled.Link
import androidx.compose.material.icons.filled.Movie
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.PlaylistAdd
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.SyncAlt
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported
import com.iptv.scanner.editor.pro.ui.theme.staticGlass
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder

/**
 * 共用空态：一行居中文案 + 可选副标题 + 可选按钮行 + 可选入口宫格（APTV 的做法，不画插图）。
 *
 * 七个列表（频道/收藏/搜索/订阅源/本地/节目单/音乐）统一走这里，避免各处各写一套
 * 有的只有一行字、有的带插图带按钮，风格不一致。
 *
 * 布局约束：
 * - 组件自身只 `fillMaxWidth`，不强制占满高度；需要整页居中的调用方传 `Modifier.fillMaxSize()`，
 *   放在可滚动容器（verticalScroll）里时不会因为无限高度约束崩溃。
 * - [primaryAction] 是主按钮（如「添加订阅源」「重试」），[secondaryAction] 是次要的描边按钮，
 *   文案与动作都由调用方按各自场景给，组件不猜。
 * - [actions] 是入口宫格：首启无数据时用来把「导入播放列表 / 打开本地文件夹 / 播放本地音乐 /
 *   打开本地视频」这些已有入口摆出来，不再是孤零零一个按钮。
 */
@Composable
internal fun EmptyStateView(
    title: String,
    subtitle: String = "",
    loading: Boolean = false,
    primaryAction: Pair<String, () -> Unit>? = null,
    secondaryAction: Pair<String, () -> Unit>? = null,
    primaryActionFocusRequester: FocusRequester? = null,
    modifier: Modifier = Modifier,
    /** 按钮行之后的补充内容（例如本地列表的多个导入入口） */
    extra: (@Composable () -> Unit)? = null,
    /** 按钮行之后的入口宫格（2 列卡片，触屏可点、遥控器可聚焦） */
    actions: List<EmptyStateAction> = emptyList(),
    /** TV 端放大字号与卡片高度，保持电视观感 */
    big: Boolean = false,
    /** 首张入口卡片的焦点入口（遥控器初始落点） */
    firstActionFocusRequester: FocusRequester? = null,
) {
    // 入口宫格把空态撑高之后，窄/矮容器（横屏首页的侧栏）放不下：挂一层纵向滚动，
    // 不至于把最后几行卡片裁掉。只有带入口宫格时才挂滚动，其余空态保持原来的静态居中。
    val hasGuide = actions.isNotEmpty()
    Column(
        modifier = modifier
            .fillMaxWidth()
            .then(if (hasGuide) Modifier.verticalScroll(rememberScrollState()) else Modifier)
            .padding(horizontal = 24.dp, vertical = 20.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center
    ) {
        if (loading) {
            CircularProgressIndicator(
                modifier = Modifier.size(26.dp),
                color = MaterialTheme.colorScheme.primary,
                strokeWidth = 2.5.dp
            )
            Spacer(modifier = Modifier.height(14.dp))
        }
        Text(
            text = title,
            color = MaterialTheme.colorScheme.onSurface,
            fontSize = if (big) 22.sp else 15.sp,
            fontWeight = FontWeight.Medium,
            textAlign = TextAlign.Center
        )
        if (subtitle.isNotBlank()) {
            Spacer(modifier = Modifier.height(8.dp))
            Text(
                text = subtitle,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = if (big) 14.sp else 12.sp,
                lineHeight = if (big) 22.sp else 18.sp,
                textAlign = TextAlign.Center,
                // 关键词/路径可能很长，限制行数避免撑破空态布局
                maxLines = 3,
                overflow = TextOverflow.Ellipsis
            )
        }
        if (primaryAction != null || secondaryAction != null) {
            Spacer(modifier = Modifier.height(18.dp))
            Row(
                horizontalArrangement = Arrangement.spacedBy(12.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                primaryAction?.let { (label, action) ->
                    Button(
                        onClick = action,
                        modifier = Modifier
                            .then(
                                if (primaryActionFocusRequester != null)
                                    Modifier.focusRequester(primaryActionFocusRequester)
                                else Modifier
                            )
                            .tvFocusBorder()
                    ) {
                        Text(label, fontSize = if (big) 15.sp else 13.sp, maxLines = 1)
                    }
                }
                secondaryAction?.let { (label, action) ->
                    OutlinedButton(onClick = action, modifier = Modifier.tvFocusBorder()) {
                        Text(label, fontSize = if (big) 15.sp else 13.sp, maxLines = 1)
                    }
                }
            }
        }
        if (extra != null) {
            Spacer(modifier = Modifier.height(10.dp))
            extra()
        }
        if (actions.isNotEmpty()) {
            Spacer(modifier = Modifier.height(if (big) 22.dp else 16.dp))
            EmptyStateActionGrid(
                actions = actions,
                big = big,
                firstActionFocusRequester = firstActionFocusRequester
            )
        }
    }
}

/** 空态入口卡片：图标 + 标题 + 一句说明，点击进入对应的已实现能力。 */
internal data class EmptyStateAction(
    val title: String,
    val subtitle: String = "",
    val icon: ImageVector,
    /** 次级入口（同步 / WEB 管理）：排在内容导入之后，视觉上弱化但同样可聚焦 */
    val secondary: Boolean = false,
    val onClick: () -> Unit
)

/**
 * 空态入口宫格：固定两列，每行等宽；整组是一个焦点组，
 * 遥控器左右在行内移动、上下在行间移动，OK 触发对应入口。
 *
 * [compact] 是电视首启引导用的紧凑档：卡片内边距、图标、字号都收一档，
 * 同样的入口数量下整张卡矮一截，屏幕上能留出明显空白；手机侧不传，保持原尺寸。
 */
@Composable
internal fun EmptyStateActionGrid(
    actions: List<EmptyStateAction>,
    modifier: Modifier = Modifier,
    columns: Int = 2,
    big: Boolean = false,
    compact: Boolean = false,
    firstActionFocusRequester: FocusRequester? = null,
) {
    val gap = when {
        compact -> 10.dp
        big -> 14.dp
        else -> 8.dp
    }
    // 主入口（添加/导入/打开）与次级入口（同步/WEB 管理）分组渲染：
    // 次级入口单独成行，不会和内容导入混在同一行里抢注意力
    val primary = actions.filter { !it.secondary }
    val secondary = actions.filter { it.secondary }
    Column(
        modifier = modifier.fillMaxWidth().focusGroup(),
        verticalArrangement = Arrangement.spacedBy(gap)
    ) {
        EmptyStateActionRows(primary, columns, gap, big, compact, firstActionFocusRequester)
        if (secondary.isNotEmpty()) {
            Spacer(modifier = Modifier.height(if (compact) 2.dp else if (big) 4.dp else 2.dp))
            EmptyStateActionRows(secondary, columns, gap, big, compact, null)
        }
    }
}

@Composable
private fun EmptyStateActionRows(
    actions: List<EmptyStateAction>,
    columns: Int,
    gap: androidx.compose.ui.unit.Dp,
    big: Boolean,
    compact: Boolean,
    firstActionFocusRequester: FocusRequester?,
) {
    actions.chunked(columns).forEachIndexed { rowIdx, row ->
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(gap)
        ) {
            row.forEachIndexed { colIdx, action ->
                EmptyStateActionCard(
                    action = action,
                    big = big,
                    compact = compact,
                    modifier = Modifier
                        .weight(1f)
                        .then(
                            if (rowIdx == 0 && colIdx == 0 && firstActionFocusRequester != null)
                                Modifier.focusRequester(firstActionFocusRequester)
                            else Modifier
                        )
                )
            }
            // 最后一行不满时补空位：保证上下两行的卡片宽度与左边距对齐
            repeat(columns - row.size) { Spacer(modifier = Modifier.weight(1f)) }
        }
    }
}

@Composable
private fun EmptyStateActionCard(
    action: EmptyStateAction,
    big: Boolean,
    compact: Boolean,
    modifier: Modifier = Modifier,
) {
    val corner = when {
        compact -> 12
        big -> 14
        else -> 10
    }
    val padH = when {
        compact -> 14.dp
        big -> 18.dp
        else -> 12.dp
    }
    val padV = when {
        compact -> 9.dp
        big -> 16.dp
        else -> 11.dp
    }
    val iconSize = when {
        compact -> 22.dp
        big -> 26.dp
        else -> 20.dp
    }
    val iconGap = when {
        compact -> 10.dp
        big -> 12.dp
        else -> 8.dp
    }
    // 入口卡接入全应用玻璃：玻璃开启时走 [staticGlass]（霜层 + 顶部高光 + 断面描边，
    // 透明度 / 霜层 / 高光 / 描边 / 厚度 / 染色都读「设置 → 外观 → 玻璃效果」那套参数，
    // 与面板卡片、底栏按钮同一份材质）；关闭或 API29 以下回落原来的实底 + 细描边。
    // 焦点反馈仍走 [tvFocusBorder]，不经过玻璃描边，描边拖到 0 时焦点框不会消失。
    val glass = LocalLiquidGlass.current && isLiquidGlassSupported()
    val shape = RoundedCornerShape(corner.dp)
    // 次级入口（同步 / WEB 管理 / 设置）玻璃描边收一档，卡片上仍能读出"补充入口"的层级
    val glassBorder = if (action.secondary) 0.5.dp else 1.dp
    Box(
        modifier = modifier
            .tvFocusBorder(cornerRadius = corner)
            .then(
                if (glass) {
                    Modifier.staticGlass(shape, borderWidth = glassBorder)
                } else {
                    // 关闭/降级：保留原来的「主入口实底、次级入口透明 + 描边」观感
                    val outline = MaterialTheme.colorScheme.outline
                        .copy(alpha = if (action.secondary) 0.32f else 0.22f)
                    Modifier
                        .clip(shape)
                        .background(
                            if (action.secondary) Color.Transparent
                            else MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.32f)
                        )
                        .border(1.dp, outline, shape)
                }
            )
            .clickable(onClick = action.onClick)
            .padding(horizontal = padH, vertical = padV),
        // 与原来的 Surface 一致：内容至少占满卡片宽度，卡片之间的左边缘才对得齐
        propagateMinConstraints = true
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically
        ) {
            Icon(
                imageVector = action.icon,
                contentDescription = null,
                tint = if (action.secondary) MaterialTheme.colorScheme.onSurfaceVariant else tvPalette.accentGraphic,
                modifier = Modifier.size(iconSize)
            )
            Spacer(modifier = Modifier.width(iconGap))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = action.title,
                    color = if (action.secondary) MaterialTheme.colorScheme.onSurfaceVariant
                    else MaterialTheme.colorScheme.onSurface,
                    fontSize = when {
                        compact -> 16.sp
                        big -> 17.sp
                        else -> 13.sp
                    },
                    fontWeight = FontWeight.Medium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
                if (action.subtitle.isNotBlank()) {
                    Spacer(modifier = Modifier.height(if (compact) 1.dp else 2.dp))
                    Text(
                        text = action.subtitle,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = when {
                            compact -> 12.sp
                            big -> 13.sp
                            else -> 11.sp
                        },
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
            }
        }
    }
}

/**
 * 首启空态的入口清单：全部落到应用里已有的能力，不新增功能。
 *
 * - 添加订阅源：订阅源管理面板（URL 输入直达），[includeSubscribe] 为 false 时由主按钮承担；
 * - 导入播放列表：系统文件选择器导入 M3U/M3U8（SAF 不可用时退回内置文件浏览器）；
 * - 打开本地文件夹：一次性授权整个目录，大库导入走这里；
 * - 播放本地音乐 / 打开本地视频：按 MIME 打开本地音视频，音频会进「本地音乐」分组。
 * - 设置（仅 [includeSettings]）：电视没有底部 tab，零频道时无法进设置页，这里补一个次级入口，
 *   直接打开电视主菜单（同一套设置导航），手机/平板的空态不传，保持原样。
 */
@Composable
internal fun rememberEmptyGuideActions(
    viewModel: AppViewModel,
    includeSubscribe: Boolean = false,
    includeSettings: Boolean = false,
): List<EmptyStateAction> {
    val actions = mutableListOf<EmptyStateAction>()
    if (includeSubscribe) {
        actions += EmptyStateAction(
            title = "添加订阅源",
            subtitle = "粘贴 M3U 地址",
            icon = Icons.Default.Link,
            onClick = { viewModel.openSourceManagerForAdd() }
        )
    }
    actions += EmptyStateAction(
        title = "导入播放列表",
        subtitle = "M3U / M3U8 文件",
        icon = Icons.Default.PlaylistAdd,
        onClick = { viewModel.openLocalPlaylistPicker() }
    )
    actions += EmptyStateAction(
        title = "打开本地文件夹",
        subtitle = "整目录导入",
        icon = Icons.Default.Folder,
        onClick = { viewModel.requestLocalFolderPicker() }
    )
    actions += EmptyStateAction(
        title = "播放本地音乐",
        subtitle = "音频自动分组",
        icon = Icons.Default.MusicNote,
        onClick = { viewModel.openLocalMediaPicker(LocalMediaPickKind.AUDIO) }
    )
    actions += EmptyStateAction(
        title = "打开本地视频",
        subtitle = "播放设备上的视频",
        icon = Icons.Default.Movie,
        onClick = { viewModel.openLocalMediaPicker(LocalMediaPickKind.VIDEO) }
    )
    // 次级入口：内容"从哪来"讲完之后，再给两台设备之间搬数据、以及在浏览器里管理
    actions += EmptyStateAction(
        title = "从其它端同步",
        subtitle = "局域网配对，拉取频道与配置",
        icon = Icons.Default.SyncAlt,
        secondary = true,
        onClick = { viewModel.toggleLanSyncPanel() }
    )
    actions += EmptyStateAction(
        title = "WEB 管理端",
        subtitle = "浏览器里管理频道与订阅",
        icon = Icons.Default.Language,
        secondary = true,
        onClick = { viewModel.openWebAdminPanel() }
    )
    // 电视专属：零频道时没有底栏、也就没有设置入口，这里补一张次级卡片打开主菜单（设置页）
    if (includeSettings) {
        actions += EmptyStateAction(
            title = "设置",
            subtitle = "主题 / 播放 / 网络 / 系统",
            icon = Icons.Default.Settings,
            secondary = true,
            onClick = { viewModel.toggleMenuPanel() }
        )
    }
    return actions
}
