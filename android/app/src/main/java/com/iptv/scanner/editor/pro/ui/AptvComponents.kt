package com.iptv.scanner.editor.pro.ui

import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.ArrowBack
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Info
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Surface
import androidx.compose.material3.TextButton
import com.iptv.scanner.editor.pro.ui.theme.GlassDialogCard
import com.iptv.scanner.editor.pro.ui.theme.LiquidGlassSurface
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import com.iptv.scanner.editor.pro.ui.theme.tvGlassSelected
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/**
 * 主色（启动转圈蓝）强调色，仅用于竖屏页面对齐 APTV 视觉，不影响横屏/TV 主题。
 */
internal val AptvAccent: Color get() = tvPalette.accentGraphic
internal val AptvAccentText: Color get() = tvPalette.accentText
internal val AptvAccentFill: Color get() = tvPalette.accentFill

/**
 * APTV 风格开关：竖屏 APTV 页面（PortraitPanelDialog push 页等）内提供 true，
 * 共用基座组件（PanelScaffold/SectionLabel 等）据此切换 APTV 样式；默认 false 保持原样式。
 */
internal val LocalAptvStyle = compositionLocalOf { false }

/**
 * 液态玻璃开关：通过 CompositionLocal 传递，竖屏 AptvGroupCard / PortraitPanelDialog 等读取此值。
 */
internal val LocalLiquidGlass = compositionLocalOf { false }

/**
 * 轻量玻璃小部件的描边：跟随「设置 → 外观 → 玻璃效果 → 描边强度」。
 *
 * 这些组件（玻璃底座、胶囊按钮、圆形图标按钮、标题栏返回键）是手搓的单层玻璃，
 * 以前边框写死 1dp，描边拖到 0 它们还剩一圈线。这里统一乘描边增益，为 0 时整条边框不画。
 *
 * 注意：焦点框走 [tvFocusBorder]（palette 的焦点色），不经过这里，描边归零不会让焦点框消失。
 */
@Composable
internal fun glassRimBorder(
    color: Color,
    shape: androidx.compose.ui.graphics.Shape,
    width: androidx.compose.ui.unit.Dp = 1.dp
): Modifier {
    val gain = com.iptv.scanner.editor.pro.ui.theme.GlassTuning
        .params(com.iptv.scanner.editor.pro.ui.theme.isDarkTheme()).borderGain
    if (gain <= 0f) return Modifier
    return Modifier.border(width, color.copy(alpha = color.alpha * gain), shape)
}


/**
 * APTV 头部动作按钮：玻璃圆底 + 图标（返回 / 关闭 / 刷新 / 更多等头部按钮统一用它）。
 *
 * 二级页、推入页、全屏页的头部按钮不再出现「只有一个裸图标」的按钮：
 * - 圆底是固定绘制项（palette 的 glass_fill_soft 填充 + 顶部高光），不跟随液态玻璃开关；
 *   描边单独走 [glassRimBorder]，描边强度拖到 0 只是不画那一圈线，圆底本身仍在；
 * - 默认 40dp，手指与遥控器都按得到；焦点环仍走 [tvFocusBorder]，
 *   与玻璃描边无关，描边归零时焦点反馈不会消失。
 */
@Composable
internal fun AptvGlassIconButton(
    contentDescription: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    size: androidx.compose.ui.unit.Dp = 40.dp,
    tint: Color = MaterialTheme.colorScheme.onSurfaceVariant,
    content: @Composable androidx.compose.foundation.layout.BoxScope.() -> Unit
) {
    val shape = CircleShape
    Box(
        modifier = modifier
            .size(size)
            // 焦点环必须在外层：放大与描边都不该被下面的圆角裁掉
            .tvFocusBorder(cornerRadius = (size.value / 2f).toInt(), focusedScale = 1.10f)
            .clip(shape)
            .background(tvPalette.glassFillSoft, shape)
            .then(glassRimBorder(tvPalette.glassBorder, shape))
            .background(
                androidx.compose.ui.graphics.Brush.verticalGradient(
                    0f to tvPalette.glassGloss,
                    1f to Color.Transparent
                ),
                shape
            )
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center
    ) {
        content()
    }
}

/** 图标版：[AptvGlassIconButton] 的常用形态，图标按圆底收一档，四周仍留够可点区域。 */
@Composable
internal fun AptvGlassIconButton(
    icon: ImageVector,
    contentDescription: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    size: androidx.compose.ui.unit.Dp = 40.dp,
    tint: Color = MaterialTheme.colorScheme.onSurfaceVariant
) {
    AptvGlassIconButton(
        contentDescription = contentDescription,
        onClick = onClick,
        modifier = modifier,
        size = size,
        tint = tint
    ) {
        Icon(
            imageVector = icon,
            contentDescription = contentDescription,
            tint = tint,
            modifier = Modifier.size(20.dp)
        )
    }
}

/** APTV 分组节头：灰色小字 */
@Composable
internal fun AptvSectionHeader(title: String) {
    Text(
        text = title,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        fontSize = 13.sp,
        modifier = Modifier
            .fillMaxWidth()
            .padding(start = 24.dp, top = 16.dp, bottom = 6.dp)
    )
}

/**
 * 玻璃底座容器：液态玻璃开启时把内容包成静态玻璃（磨砂+描边+高光），
 * 关闭/降级时原样透传（无任何背景）。用于头部按钮、搜索框、Mini 播放条等小部件。
 */
@Composable
internal fun AptvGlassChip(
    modifier: Modifier = Modifier,
    cornerRadius: androidx.compose.ui.unit.Dp = 20.dp,
    content: @Composable androidx.compose.foundation.layout.BoxScope.() -> Unit
) {
    val liquidGlass = LocalLiquidGlass.current
    if (liquidGlass && com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported()) {
        // 轻量单层玻璃（与玻璃按钮同风格）：小部件上叠加厚霜/双描边会出现「两层玻璃」观感
        // 浅色主题：白底上白描边不可见，描边改用深灰蓝低透明度提供轮廓（与 LightGlass 一致）
        // 亮玻璃 / 暗玻璃两套材质全部取自 palette token（effect.glass_*），
        // 由 palette.json 的深/浅两套值决定，不在代码里写死白/黑 alpha。
        val shape = androidx.compose.foundation.shape.RoundedCornerShape(cornerRadius)
        androidx.compose.foundation.layout.Box(
            modifier = modifier
                .clip(shape)
                .background(tvPalette.glassFill, shape)
                .then(glassRimBorder(tvPalette.glassBorder, shape))
                .background(
                    androidx.compose.ui.graphics.Brush.verticalGradient(
                        0f to tvPalette.glassGloss,
                        1f to Color.Transparent
                    ),
                    shape
                ),
            content = content
        )
    } else {
        androidx.compose.foundation.layout.Box(modifier = modifier, content = content)
    }
}

/**
 * 玻璃胶囊按钮：液态玻璃开启时为半透明磨砂 + 白描边 + 顶部高光（iOS 拟态玻璃按钮），
 * 关闭/降级时回落到 Material3 OutlinedButton 原样式。
 * 与 material3.OutlinedButton 同签名，面板文件删除 import 即可零改动切换。
 */
@Composable
internal fun OutlinedButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    content: @Composable androidx.compose.foundation.layout.RowScope.() -> Unit
) {
    val liquidGlass = LocalLiquidGlass.current
    if (liquidGlass && com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported()) {
        val contentColor = tvPalette.textPrimary
        val shape = RoundedCornerShape(50)
        Box(
            modifier = modifier
                .clip(shape)
                .background(tvPalette.glassFillSoft, shape)
                .then(glassRimBorder(tvPalette.glassBorder, shape))
                .background(
                    androidx.compose.ui.graphics.Brush.verticalGradient(
                        0f to tvPalette.glassGloss,
                        0.5f to Color.Transparent,
                        1f to tvPalette.glassShadow
                    ),
                    shape
                )
                .clickable(enabled = enabled) { onClick() }
                .padding(horizontal = 18.dp, vertical = 9.dp),
            contentAlignment = androidx.compose.ui.Alignment.Center
        ) {
            androidx.compose.runtime.CompositionLocalProvider(
                androidx.compose.material3.LocalContentColor provides
                    if (enabled) contentColor else contentColor.copy(alpha = 0.38f)
            ) {
                Row(
                    verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
                    content = content
                )
            }
        }
    } else {
        androidx.compose.material3.OutlinedButton(
            onClick = onClick,
            modifier = modifier,
            enabled = enabled,
            content = content
        )
    }
}

/**
 * 玻璃主按钮：与 material3.Button 同签名。液态玻璃开启时为品牌色半透明胶囊 + 白描边 + 高光，
 * 关闭/降级时回落 Material3 Button 原样式。
 */
@Composable
internal fun Button(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    content: @Composable androidx.compose.foundation.layout.RowScope.() -> Unit
) {
    val liquidGlass = LocalLiquidGlass.current
    if (liquidGlass && com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported()) {
        val shape = RoundedCornerShape(50)
        Box(
            modifier = modifier
                .clip(shape)
                .background(tvPalette.accentFill.copy(alpha = if (enabled) 1f else 0.35f), shape)
                .then(glassRimBorder(tvPalette.accentOn.copy(alpha = 0.42f), shape))
                .background(
                    androidx.compose.ui.graphics.Brush.verticalGradient(
                        0f to tvPalette.accentOn.copy(alpha = 0.22f),
                        0.5f to Color.Transparent,
                        1f to tvPalette.glassShadow
                    ),
                    shape
                )
                .clickable(enabled = enabled) { onClick() }
                .padding(horizontal = 18.dp, vertical = 9.dp),
            contentAlignment = androidx.compose.ui.Alignment.Center
        ) {
            androidx.compose.runtime.CompositionLocalProvider(
                androidx.compose.material3.LocalContentColor provides
                    if (enabled) tvPalette.accentOn else tvPalette.accentOn.copy(alpha = 0.50f)
            ) {
                Row(
                    verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
                    content = content
                )
            }
        }
    } else {
        androidx.compose.material3.Button(
            onClick = onClick,
            modifier = modifier,
            enabled = enabled,
            content = content
        )
    }
}

/**
 * 玻璃圆形图标按钮：与 material3.IconButton 同签名。液态玻璃开启时为圆形磨砂底 + 白描边，
 * 关闭/降级时回落 Material3 IconButton 原样式。
 */
@Composable
internal fun IconButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    content: @Composable androidx.compose.foundation.layout.BoxScope.() -> Unit
) {
    val liquidGlass = LocalLiquidGlass.current
    if (liquidGlass && com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported()) {
        Box(
            modifier = modifier
                .size(34.dp)
                .clip(androidx.compose.foundation.shape.CircleShape)
                .background(
                    tvPalette.glassFillSoft,
                    androidx.compose.foundation.shape.CircleShape
                )
                .then(
                    glassRimBorder(
                        tvPalette.glassBorder,
                        androidx.compose.foundation.shape.CircleShape
                    )
                )
                .background(
                    androidx.compose.ui.graphics.Brush.verticalGradient(
                        0f to tvPalette.glassGloss,
                        1f to Color.Transparent
                    ),
                    androidx.compose.foundation.shape.CircleShape
                )
                .clickable(enabled = enabled, onClick = onClick),
            contentAlignment = androidx.compose.ui.Alignment.Center,
            content = content
        )
    } else {
        androidx.compose.material3.IconButton(
            onClick = onClick,
            modifier = modifier,
            enabled = enabled
        ) {
            androidx.compose.foundation.layout.Box(
                contentAlignment = androidx.compose.ui.Alignment.Center,
                content = content
            )
        }
    }
}

/** APTV 分组卡片容器：液态玻璃卡（跟随开关，降级为实底卡） */
@Composable
internal fun AptvGroupCard(
    modifier: Modifier = Modifier,
    content: @Composable ColumnScope.() -> Unit
) {
    val liquidGlass = LocalLiquidGlass.current
    LiquidGlassSurface(
        enabled = liquidGlass && com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported(),
        cornerRadius = 12.dp,
        staticGlass = true,
        // 关闭/降级：原 55% surfaceVariant 实底
        fallbackColor = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.55f),
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 12.dp)
    ) {
        Column(content = content)
    }
}

/** APTV 设置行：主色圆角图标 + 标题 + 右侧值 + 箭头（单行：标题/副标题/右值都不折行） */
@OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
@Composable
internal fun AptvRow(
    icon: ImageVector,
    title: String,
    value: String = "",
    /** 标题下方的补充说明（固定一行，超出省略；长按整行可看全文） */
    subtitle: String = "",
    disabled: Boolean = false,
    trailing: (@Composable () -> Unit)? = null,
    modifier: Modifier = Modifier,
    onClick: () -> Unit = {}
) {
    // 副标题限一行后会被省略号截断，长按整行弹出全文，避免说明读不全
    var subtitleTipOpen by remember { mutableStateOf(false) }
    if (subtitleTipOpen) {
        // 纯告知类提示：与确认弹窗共用玻璃卡，只留一个「知道了」
        AptvAlertDialog(
            title = title,
            message = subtitle,
            confirmText = "知道了",
            dismissText = "",
            onConfirm = { subtitleTipOpen = false },
            onDismiss = { subtitleTipOpen = false }
        )
    }
    Row(
        modifier = modifier
            .fillMaxWidth()
            // 行高固定为 48dp（= 28dp 图标 + 2×10dp 内边距），保证命中区与视觉行高一致，
            // 不随内容/换行浮动；clickable 挂在这一整行上（不是文字节点）
            .heightIn(min = 48.dp)
            // tvFocusBorder 必须在 clickable 之前（外层）：onFocusChanged 只能观察到
            // 链中内层方向的 focus target，放在 clickable 之后收不到焦点事件（无高亮/放大）
            .then(if (disabled) Modifier else Modifier.tvFocusBorder())
            .then(
                if (disabled) Modifier
                else Modifier.combinedClickable(
                    role = androidx.compose.ui.semantics.Role.Button,
                    onClick = onClick,
                    onLongClick = if (subtitle.isEmpty()) null else ({ subtitleTipOpen = true })
                )
            )
            .padding(horizontal = 12.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(
            modifier = Modifier
                .size(28.dp)
                .clip(RoundedCornerShape(7.dp))
                .background(
                    tvPalette.accentFill.copy(alpha = if (disabled) 0.30f else 1f)
                ),
            contentAlignment = Alignment.Center
        ) {
            Icon(icon, contentDescription = null, tint = tvPalette.accentOn, modifier = Modifier.size(16.dp))
        }
        Spacer(modifier = Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = title,
                color = if (disabled) MaterialTheme.colorScheme.onSurface.copy(alpha = 0.35f) else MaterialTheme.colorScheme.onSurface,
                fontSize = 15.sp,
                maxLines = 1,
                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
            )
            if (subtitle.isNotEmpty()) {
                Text(
                    text = subtitle,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 12.sp,
                    lineHeight = 16.sp,
                    maxLines = 1,
                    overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                )
            }
        }
        if (value.isNotEmpty()) {
            // 右值列最宽只占 40%，标题优先拿到横向空间；字号比正文低一档（14sp→13sp，
            // 与设置页既有 13sp 小字层级一致），仍放不下时只对右值省略
            Box(
                modifier = Modifier.fillMaxWidth(0.40f),
                contentAlignment = Alignment.CenterEnd
            ) {
                Text(
                    text = value,
                    // 深色主题的行底曾被玻璃高光抬到中灰（#7E8087），用 onSurfaceVariant(#AAA)
                    // 只有 3.1:1；行值属于正文，改用 onSurface（深色=白，浅色=#333）
                    color = MaterialTheme.colorScheme.onSurface,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Medium,
                    maxLines = 1,
                    overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis
                )
            }
            Spacer(modifier = Modifier.width(6.dp))
        }
        if (trailing != null) {
            Spacer(modifier = Modifier.width(4.dp))
            trailing()
            Spacer(modifier = Modifier.width(4.dp))
        }
        if (!disabled) {
            Icon(
                Icons.Default.ChevronRight,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.55f),
                modifier = Modifier.size(18.dp)
            )
        }
    }
}

/**
 * APTV 风格开关行：图标+标题+紧凑开关，用于设置页通用分组（与 AptvRow 等高 48dp）。
 */
@Composable
internal fun AptvSwitchRow(
    icon: ImageVector,
    title: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier
) {
    Row(
        modifier = modifier
            .fillMaxWidth()
            // 与 AptvRow 同为 48dp 行：28dp 内容 + 2×10dp 内边距；开关只占 22dp，不再把行撑到 68dp
            .heightIn(min = 48.dp)
            // tvFocusBorder 在 clickable 之前（外层）才能收到焦点事件
            .tvFocusBorder()
            .clickable { onCheckedChange(!checked) }
            .padding(horizontal = 12.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(
            modifier = Modifier
                .size(28.dp)
                .clip(RoundedCornerShape(7.dp))
                .background(if (checked) tvPalette.accentFill else tvPalette.accentFill.copy(alpha = 0.45f)),
            contentAlignment = Alignment.Center
        ) {
            Icon(icon, contentDescription = null, tint = tvPalette.accentOn, modifier = Modifier.size(16.dp))
        }
        Spacer(modifier = Modifier.width(12.dp))
        Text(
            text = title,
            color = MaterialTheme.colorScheme.onSurface,
            fontSize = 15.sp,
            maxLines = 1,
            overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f)
        )
        // 开关只做视觉：点击与焦点都由整行承接（整行 48dp 高，热区不缩小）
        AptvMiniSwitch(checked = checked)
    }
}

/**
 * 紧凑开关：轨道 40×22dp、滑块 18dp、行程 18dp，选中靠滑块右移 + 轨道变色区分。
 *
 * 不用 Material3 Switch 的原因：M3 的 Switch 自带 48dp 最小触控目标
 * （Modifier.minimumInteractiveComponentSize），放在上下各 10dp 内边距的行里
 * 会把行撑到 68dp，比无开关的行高 20dp。这里只画 22dp 高的轨道，行高回到 48dp；
 * 触控由整行承接（行本身 clickable，整行 48dp 高、宽满行，热区不缩小）。
 */
@Composable
internal fun AptvMiniSwitch(
    checked: Boolean,
    enabled: Boolean = true,
    modifier: Modifier = Modifier
) {
    val trackWidth = 40.dp
    val trackHeight = 22.dp
    val thumbSize = 18.dp
    val inset = 2.dp
    // 滑块行程 = 40 - 18 - 2×2 = 18dp：关→开是纯位移，不只看颜色
    val travel = trackWidth - thumbSize - inset * 2
    val thumbOffset by animateDpAsState(
        targetValue = if (checked) travel else 0.dp,
        animationSpec = tween(durationMillis = 160),
        label = "aptvMiniSwitchThumb"
    )
    Box(
        modifier = modifier
            .size(trackWidth, trackHeight)
            .clip(RoundedCornerShape(trackHeight / 2))
            .background(
                when {
                    !enabled -> MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.5f)
                    checked -> tvPalette.accentFill
                    else -> MaterialTheme.colorScheme.surfaceVariant
                }
            )
    ) {
        Box(
            modifier = Modifier
                .align(Alignment.CenterStart)
                .offset(x = inset + thumbOffset)
                .size(thumbSize)
                .clip(CircleShape)
                .background(
                    when {
                        !enabled -> MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.4f)
                        checked -> tvPalette.accentOn
                        else -> MaterialTheme.colorScheme.onSurfaceVariant
                    }
                )
        )
    }
}

/**
 * 设置项的说明入口：行尾一个小信息图标，点一下、长按或遥控器按 OK 都弹出全文。
 * 播放设置面板把原先常驻在每行之下的解释句收进这里，默认视图只留标签。
 */
@OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
@Composable
internal fun SettingsHintIcon(title: String, hint: String) {
    var open by remember { mutableStateOf(false) }
    if (open) {
        // 同窗口浮层（原为 Material3 AlertDialog 独立窗口）：卡片玻璃能采样背景
        GlassAlertDialog(
            onDismissRequest = { open = false },
            confirmButton = {
                TextButton(onClick = { open = false }) { Text("知道了", fontSize = 14.sp) }
            },
            title = { Text(title, fontSize = 16.sp, fontWeight = FontWeight.Medium) },
            text = { Text(hint, fontSize = 13.sp, lineHeight = 19.sp) }
        )
    }
    Box(
        modifier = Modifier
            .size(20.dp)
            .clip(RoundedCornerShape(6.dp))
            .tvFocusBorder(cornerRadius = 6)
            .combinedClickable(
                onClickLabel = "查看说明",
                onClick = { open = true },
                onLongClick = { open = true }
            ),
        contentAlignment = Alignment.Center
    ) {
        Icon(
            Icons.Default.Info,
            contentDescription = "说明",
            tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.75f),
            modifier = Modifier.size(14.dp)
        )
    }
}

/**
 * 双模式选择组：多值设置统一走二级页（横屏/分屏/TV 推进右侧详情区，竖屏推进整页），
 * 行上只显示「标题 + 当前值」，点进去从列表里选、带当前选中标记。
 *
 * 这里不再保留「TV 平铺 FilterChip / 竖屏弹底部列表」两种旧写法：
 * 同一处只留一套实现（[SettingsChoiceRow]），避免同一设置项在不同形态下行为不一致。
 *
 * @param title 行标题（如"旋转"、"翻转"）
 * @param options 选项列表 (key, label)，如 listOf(0 to "0°", 90 to "90°")
 * @param selectedKey 当前选中的 key
 * @param onSelect 选中回调
 * @param disabled 是否禁用
 * @param hint 可选的说明全文：非空时行尾显示信息图标，点开才看到，不再常驻一行解释
 */
@Composable
internal fun SelectionGroup(
    title: String,
    options: List<Pair<String, String>>,
    selectedKey: String,
    onSelect: (String) -> Unit,
    disabled: Boolean = false,
    hint: String? = null,
    modifier: Modifier = Modifier
) {
    SettingsChoiceRow(
        title = title,
        options = options,
        selectedKey = selectedKey,
        onSelect = onSelect,
        disabled = disabled,
        hint = hint,
        modifier = modifier
    )
}

/**
 * 紧凑开关：全应用设置类界面共用的一种开关尺寸。
 *
 * 轨道固定 40×22dp（[AptvMiniSwitch]），不再出现 Material3 默认 48dp 触控目标
 * 把行撑到 68dp、与普通设置行（标题 + 右值）不等高的问题。
 * 点击与焦点挂在开关自身的 22dp 命中区上，行本身不需要再整行 clickable。
 */
@Composable
internal fun CompactSwitch(
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    enabled: Boolean = true,
    modifier: Modifier = Modifier
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(11.dp))
            .then(if (enabled) Modifier.tvFocusBorder(cornerRadius = 11) else Modifier)
            .then(
                if (enabled) Modifier.clickable { onCheckedChange(!checked) }
                else Modifier
            ),
        contentAlignment = Alignment.Center
    ) {
        AptvMiniSwitch(checked = checked, enabled = enabled)
    }
}

/**
 * 双模式开关行：APTV 模式下渲染为 iOS 风格开关行（标题左+Switch右），
 * 非 APTV 模式下保持传入的 content 不变。
 */
@Composable
internal fun SwitchRow(
    title: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    disabled: Boolean = false,
    hint: String? = null
) {
    if (LocalAptvStyle.current) {
        // 行高与普通设置行对齐（开关 22dp + 上下内边距），不再被 48dp 触控尺寸撑高
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = 44.dp)
                .padding(vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                text = title,
                color = if (disabled) MaterialTheme.colorScheme.onSurface.copy(alpha = 0.4f) else MaterialTheme.colorScheme.onSurface,
                fontSize = 15.sp,
                maxLines = 1,
                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f)
            )
            if (hint != null) {
                SettingsHintIcon(title = title, hint = hint)
                Spacer(modifier = Modifier.width(6.dp))
            }
            CompactSwitch(
                checked = checked,
                onCheckedChange = onCheckedChange,
                enabled = !disabled
            )
        }
    } else {
        Row(
            modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(title, color = MaterialTheme.colorScheme.onSurface, fontSize = 14.sp, modifier = Modifier.weight(1f))
            if (hint != null) {
                SettingsHintIcon(title = title, hint = hint)
                Spacer(modifier = Modifier.width(6.dp))
            }
            // 横屏/TV 与竖屏同一套紧凑开关：此前这里是 Material3 默认 Switch，
            // 48dp 触控目标会把这一行撑得比相邻普通行高出一截
            CompactSwitch(
                checked = checked,
                onCheckedChange = onCheckedChange,
                enabled = !disabled
            )
        }
    }
}

/** APTV 风格面板标题栏：大标题 + 主色副标题 + 关闭按钮（竖屏 push 页头部） */
@Composable
internal fun AptvPanelHeader(
    title: String,
    subtitle: String = "",
    onClose: () -> Unit,
    modifier: Modifier = Modifier,
    showBack: Boolean = false,
    actions: @Composable () -> Unit = {}
) {
    // 标题行单独一行：关闭按钮与标题同一水平线（此前和「标题+副标题」整块居中对齐，
    // 按钮会悬在标题与副标题之间），副标题放到标题行下面独占一行
    Column(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 10.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            // 整页推进的二级页：标题左侧给明确的返回箭头，点它等同系统 BACK。
            // 箭头与右侧关闭同为 AptvGlassIconButton（玻璃圆底），不再是一个裸图标：
            // 裸图标既看不出可点，也和另一侧的按钮不成对。
            if (showBack) {
                AptvGlassIconButton(
                    icon = Icons.Default.ArrowBack,
                    contentDescription = "返回",
                    onClick = onClose
                )
                Spacer(modifier = Modifier.width(10.dp))
            }
            Text(
                text = title,
                color = MaterialTheme.colorScheme.onSurface,
                fontSize = 20.sp,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
                modifier = Modifier.weight(1f)
            )
            actions()
            if (!showBack) {
                // 与左侧返回箭头同一套玻璃圆底：可聚焦就得画焦点环，否则遥控器停在这个
                // 图标上没有任何视觉反馈（看起来像按键没反应）
                AptvGlassIconButton(
                    icon = Icons.Default.Close,
                    contentDescription = "关闭",
                    onClick = onClose
                )
            }
        }
        if (subtitle.isNotEmpty()) {
            Text(
                text = subtitle,
                color = tvPalette.accentText,
                fontSize = 12.sp,
                fontWeight = FontWeight.Medium
            )
        }
    }
}
/**
 * iOS 风格居中卡片弹窗：圆角 + 标题 + 消息 + 横排按钮（取消左/确认右）。
 * APTV 模式下确认按钮用 AptvAccent，非 APTV 用 primary。
 *
 * 卡片走 [GlassDialogCard]（静态玻璃 + 半透底）：Dialog 独立窗口采样不到背景，
 * 原先的实心 Surface 是这里唯一没玻璃化的弹层类型。
 * [dismissText] 留空时只渲染一个确认按钮（纯告知类提示用）。
 */
@Composable
internal fun AptvAlertDialog(
    title: String,
    message: String,
    confirmText: String = "确认",
    dismissText: String = "取消",
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
    destructive: Boolean = false
) {
    // 同窗口浮层（原来是最外层 Dialog 独立窗口）：卡片能采样背景走满血玻璃，
    // 没有宿主（PiP / 启动屏）时 GlassDialog 自动退回平台 Dialog，观感不变。
    GlassDialog(
        onDismiss = onDismiss,
        cardModifier = Modifier.fillMaxWidth(0.86f)
    ) {
        GlassDialogCard(
            cornerRadius = 16.dp,
            contentPadding = androidx.compose.foundation.layout.PaddingValues(24.dp),
            modifier = Modifier.fillMaxWidth().widthIn(max = 420.dp)
        ) {
                Text(
                    text = title,
                    fontSize = 17.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = MaterialTheme.colorScheme.onSurface,
                    modifier = Modifier.fillMaxWidth()
                )
                if (message.isNotEmpty()) {
                    Spacer(modifier = Modifier.height(8.dp))
                    Text(
                        text = message,
                        fontSize = 14.sp,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        lineHeight = 20.sp,
                        modifier = Modifier.fillMaxWidth()
                    )
                }
                Spacer(modifier = Modifier.height(24.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.End,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    if (dismissText.isNotEmpty()) {
                        Text(
                            text = dismissText,
                            fontSize = 16.sp,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier
                                .clickable(onClick = onDismiss)
                                .padding(horizontal = 12.dp, vertical = 8.dp)
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                    }
                    Text(
                        text = confirmText,
                        fontSize = 16.sp,
                        fontWeight = FontWeight.Medium,
                        color = if (destructive) MaterialTheme.colorScheme.error else tvPalette.accentText,
                        modifier = Modifier
                            .clickable(onClick = onConfirm)
                            .padding(horizontal = 12.dp, vertical = 8.dp)
                    )
                }
        }
    }
}

/**
 * 界面模式选择弹窗：自动 / 手机 / 平板 / TV。
 * 当前项带选中标记并获得初始焦点；方向键上下移动、OK 确认、BACK 取消。
 */
@Composable
internal fun UiModePickerDialog(
    current: UiModePreference,
    onPick: (UiModePreference) -> Unit,
    onDismiss: () -> Unit
) {
    val focusRequester = remember { FocusRequester() }
    LaunchedEffect(current) { runCatching { focusRequester.requestFocus() } }
    // 同窗口浮层：卡片玻璃能采样背景；无宿主时 GlassDialog 退回平台 Dialog
    GlassDialog(
        onDismiss = onDismiss,
        cardModifier = Modifier.widthIn(max = 340.dp),
        platformDefaultWidth = true
    ) {
        // 与确认弹窗同一套玻璃卡：此前是 Surface 实底，在设置页上方是一块不透明的板
        GlassDialogCard(modifier = Modifier.fillMaxWidth()) {
                Text(
                    text = "界面模式",
                    fontSize = 17.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = MaterialTheme.colorScheme.onSurface
                )
                Spacer(modifier = Modifier.height(4.dp))
                Text(
                    text = "「自动」按屏幕尺寸与设备特征判断；手动选择会强制按所选形态渲染",
                    fontSize = 11.sp,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Spacer(modifier = Modifier.height(12.dp))
                UiModePreference.values().forEach { pref ->
                    val selected = pref == current
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(8.dp))
                            .then(if (selected) Modifier.tvGlassSelected(8) else Modifier)
                            .then(if (selected) Modifier.focusRequester(focusRequester) else Modifier)
                            .tvFocusBorder()
                            .clickable { onPick(pref) }
                            .padding(horizontal = 10.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Box(
                            modifier = Modifier
                                .size(16.dp)
                                .clip(CircleShape)
                                .background(
                                    if (selected) MaterialTheme.colorScheme.primary else Color.Transparent
                                )
                                .border(1.5.dp, MaterialTheme.colorScheme.outline, CircleShape)
                        )
                        Spacer(modifier = Modifier.width(10.dp))
                        Text(
                            text = pref.label,
                            fontSize = 14.sp,
                            color = MaterialTheme.colorScheme.onSurface,
                            modifier = Modifier.width(190.dp)
                        )
                        if (selected) {
                            Text("当前", fontSize = 11.sp, color = tvPalette.accentText)
                        }
                    }
                    Spacer(modifier = Modifier.height(6.dp))
                }
                Text(
                    text = "OK 确认 · 返回键取消",
                    fontSize = 11.sp,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.fillMaxWidth(),
                    textAlign = androidx.compose.ui.text.style.TextAlign.End
                )
        }
    }
}

/**
 * 全屏底栏样式迷你预览：按 4 种底栏样式的结构布局用缩微色块示意，
 * 供设置页行尾与样式选择弹窗使用（暗玻璃底色，两种主题下均可辨）。
 */
@Composable
internal fun BottomBarStyleMiniPreview(style: Int, modifier: Modifier = Modifier) {
    // 底座与示意线全部取 token：深色主题为深灰玻璃 + 白线，浅色主题为浅灰底 + 深灰线，
    // 不再固定暗底 + 白色半透明（浅色下白线会消失在浅底里）
    val barBg = tvPalette.panelControlBackground
    val line = tvPalette.textPrimary.copy(alpha = 0.80f)
    val lineDim = tvPalette.textPrimary.copy(alpha = 0.35f)
    Box(
        modifier = modifier
            .height(26.dp)
            .clip(RoundedCornerShape(5.dp))
            .background(barBg)
            .border(0.5.dp, tvPalette.glassBorder, RoundedCornerShape(5.dp))
            .padding(horizontal = 5.dp, vertical = 4.dp)
    ) {
        when (style) {
            // 样式 B：单行紧凑式 —— 台标 + 频道名 + 进度 + 控制点一行排布
            1 -> Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(12.dp, 8.dp).clip(RoundedCornerShape(1.dp)).background(lineDim))
                Spacer(Modifier.width(3.dp))
                Box(Modifier.size(14.dp, 3.dp).clip(RoundedCornerShape(1.5.dp)).background(line))
                Spacer(Modifier.width(4.dp))
                Box(Modifier.weight(1f).height(2.dp).background(lineDim))
                Spacer(Modifier.width(4.dp))
                repeat(3) {
                    Box(Modifier.size(4.dp).clip(CircleShape).background(AptvAccent))
                    if (it < 2) Spacer(Modifier.width(2.dp))
                }
            }
            // 样式 C：居中控制台式 —— 顶部信息行居中 + 中央大控制点组
            2 -> Column(
                modifier = Modifier.fillMaxSize(),
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                Box(Modifier.size(20.dp, 3.dp).clip(RoundedCornerShape(1.5.dp)).background(line))
                Spacer(Modifier.height(3.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(7.dp).clip(CircleShape).background(AptvAccent))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                }
            }
            // 样式 D：左信息右控制式 —— 左两行信息 | 竖分隔 | 右控制点组
            3 -> Row(verticalAlignment = Alignment.CenterVertically) {
                Column(modifier = Modifier.weight(1f)) {
                    Box(Modifier.size(22.dp, 3.dp).clip(RoundedCornerShape(1.5.dp)).background(line))
                    Spacer(Modifier.height(3.dp))
                    Box(Modifier.size(14.dp, 2.dp).background(lineDim))
                }
                Spacer(Modifier.width(4.dp))
                Box(Modifier.width(0.5.dp).height(14.dp).background(lineDim))
                Spacer(Modifier.width(4.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(6.dp).clip(CircleShape).background(AptvAccent))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                }
            }
            // 样式 E：居中悬浮式 —— 居中胶囊内 台标+文字线+控制点
            4 -> Row(
                modifier = Modifier.fillMaxSize(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.Center
            ) {
                Row(
                    modifier = Modifier
                        .clip(RoundedCornerShape(8.dp))
                        .background(tvPalette.glassFillSoft)
                        .padding(horizontal = 6.dp, vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Box(Modifier.size(10.dp, 6.dp).clip(RoundedCornerShape(1.dp)).background(lineDim))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(14.dp, 3.dp).clip(RoundedCornerShape(1.5.dp)).background(line))
                    Spacer(Modifier.width(4.dp))
                    Box(Modifier.width(0.5.dp).height(7.dp).background(lineDim))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(6.dp).clip(CircleShape).background(AptvAccent))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                }
            }
            // 样式 F：大台标信息式 —— 左大台标 + 中两行文字 | 右时钟列
            5 -> Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(18.dp, 14.dp).clip(RoundedCornerShape(2.dp)).background(lineDim))
                Spacer(Modifier.width(5.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Box(Modifier.size(26.dp, 3.dp).clip(RoundedCornerShape(1.5.dp)).background(line))
                    Spacer(Modifier.height(3.dp))
                    Box(Modifier.size(16.dp, 2.dp).background(lineDim))
                }
                Spacer(Modifier.width(4.dp))
                Column(horizontalAlignment = Alignment.End) {
                    Box(Modifier.size(10.dp, 2.5.dp).clip(RoundedCornerShape(1.25.dp)).background(line))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(7.dp, 2.dp).background(lineDim))
                }
            }
            // 样式 G：进度优先式 —— 台标+频道行 / 粗进度条 / 节目+控制行
            6 -> Column(
                modifier = Modifier.fillMaxSize(),
                verticalArrangement = Arrangement.Center
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(10.dp, 6.dp).clip(RoundedCornerShape(1.dp)).background(lineDim))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(16.dp, 3.dp).clip(RoundedCornerShape(1.5.dp)).background(line))
                }
                Spacer(Modifier.height(3.dp))
                Box(Modifier.fillMaxWidth().height(3.dp).clip(RoundedCornerShape(1.5.dp)).background(lineDim)) {
                    Box(Modifier.fillMaxWidth(0.4f).fillMaxHeight().background(AptvAccent))
                }
                Spacer(Modifier.height(3.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(14.dp, 2.dp).background(lineDim))
                    Spacer(Modifier.weight(1f))
                    Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(5.dp).clip(CircleShape).background(line))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                }
            }
            // 样式 H：左控制右信息式 —— 左控制点组 | 竖分隔 | 右三行信息（D 镜像）
            7 -> Row(verticalAlignment = Alignment.CenterVertically) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(6.dp).clip(CircleShape).background(AptvAccent))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                }
                Spacer(Modifier.width(4.dp))
                Box(Modifier.width(0.5.dp).height(16.dp).background(lineDim))
                Spacer(Modifier.width(4.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Box(Modifier.size(22.dp, 2.5.dp).clip(RoundedCornerShape(1.25.dp)).background(line))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(16.dp, 2.dp).background(lineDim))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(10.dp, 2.dp).background(lineDim.copy(alpha = 0.7f)))
                }
            }
            // 样式 I：三段等分式 —— 台标频道 | 节目进度 | 时钟控制 三段均分带竖分隔
            8 -> Row(modifier = Modifier.fillMaxSize(), verticalAlignment = Alignment.CenterVertically) {
                Column(modifier = Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
                    Box(Modifier.size(14.dp, 7.dp).clip(RoundedCornerShape(1.dp)).background(lineDim))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(12.dp, 2.dp).background(line))
                }
                Box(Modifier.width(0.5.dp).height(16.dp).background(lineDim))
                Column(modifier = Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
                    Box(Modifier.size(18.dp, 2.5.dp).clip(RoundedCornerShape(1.25.dp)).background(line))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.fillMaxWidth(0.7f).height(2.dp).background(lineDim))
                }
                Box(Modifier.width(0.5.dp).height(16.dp).background(lineDim))
                Column(modifier = Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
                    Box(Modifier.size(14.dp, 3.dp).clip(RoundedCornerShape(1.5.dp)).background(line))
                    Spacer(Modifier.height(2.dp))
                    Row {
                        Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                        Spacer(Modifier.width(2.dp))
                        Box(Modifier.size(4.dp).clip(CircleShape).background(AptvAccent))
                        Spacer(Modifier.width(2.dp))
                        Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                    }
                }
            }
            // 样式 J：OSD 大字式 —— 左居中大字信息两行+进度 | 竖分隔 | 右双排控制点
            9 -> Row(verticalAlignment = Alignment.CenterVertically) {
                Column(
                    modifier = Modifier.weight(1f).fillMaxHeight(),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.Center
                ) {
                    Box(Modifier.size(30.dp, 4.dp).clip(RoundedCornerShape(2.dp)).background(line))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(20.dp, 2.dp).background(lineDim))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.fillMaxWidth(0.5f).height(1.5.dp).background(lineDim.copy(alpha = 0.6f)))
                }
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Row {
                        Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                        Spacer(Modifier.width(2.dp))
                        Box(Modifier.size(5.dp).clip(CircleShape).background(AptvAccent))
                        Spacer(Modifier.width(2.dp))
                        Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                    }
                    Spacer(Modifier.height(2.dp))
                    Row {
                        Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                        Spacer(Modifier.width(2.dp))
                        Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                    }
                }
            }
            // 样式 K：控制台双行式 —— 上控制点组 + 下台标信息行（C 倒置）
            10 -> Column(
                modifier = Modifier.fillMaxSize(),
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(7.dp).clip(CircleShape).background(AptvAccent))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                }
                Spacer(Modifier.height(3.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(8.dp, 5.dp).clip(RoundedCornerShape(1.dp)).background(lineDim))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(16.dp, 3.dp).clip(RoundedCornerShape(1.5.dp)).background(line))
                    Spacer(Modifier.weight(1f))
                    Box(Modifier.size(10.dp, 2.dp).background(lineDim))
                }
            }
            // 样式 L：卡片网格式 —— 左信息三行 | 中时钟块 | 右 2x2 按钮网格
            11 -> Row(verticalAlignment = Alignment.CenterVertically) {
                Column(modifier = Modifier.weight(1f)) {
                    Box(Modifier.size(22.dp, 3.dp).clip(RoundedCornerShape(1.5.dp)).background(line))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(14.dp, 2.dp).background(lineDim))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(10.dp, 2.dp).background(lineDim.copy(alpha = 0.7f)))
                }
                Spacer(Modifier.width(4.dp))
                Box(Modifier.width(0.5.dp).height(16.dp).background(lineDim))
                Spacer(Modifier.width(4.dp))
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Box(Modifier.size(12.dp, 3.dp).clip(RoundedCornerShape(1.5.dp)).background(line))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(8.dp, 2.dp).background(lineDim))
                }
                Spacer(Modifier.width(4.dp))
                Box(Modifier.width(0.5.dp).height(16.dp).background(lineDim))
                Spacer(Modifier.width(4.dp))
                Column {
                    Row {
                        Box(Modifier.size(7.dp).clip(RoundedCornerShape(1.5.dp)).background(lineDim))
                        Spacer(Modifier.width(2.dp))
                        Box(Modifier.size(7.dp).clip(RoundedCornerShape(1.5.dp)).background(lineDim))
                    }
                    Spacer(Modifier.height(2.dp))
                    Row {
                        Box(Modifier.size(7.dp).clip(RoundedCornerShape(1.5.dp)).background(lineDim))
                        Spacer(Modifier.width(2.dp))
                        Box(Modifier.size(7.dp).clip(RoundedCornerShape(1.5.dp)).background(AptvAccent))
                    }
                }
            }
            // 样式 M：广播电视式 —— 贴底全宽：左大台标 | 中节目行列 | 右徽章+大时钟
            12 -> Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(20.dp, 12.dp).clip(RoundedCornerShape(2.dp)).background(lineDim))
                Spacer(Modifier.width(4.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Box(Modifier.size(26.dp, 2.5.dp).clip(RoundedCornerShape(1.25.dp)).background(line))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(20.dp, 2.dp).background(lineDim))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(24.dp, 2.dp).background(lineDim.copy(alpha = 0.6f)))
                }
                Spacer(Modifier.width(4.dp))
                Column(horizontalAlignment = Alignment.End) {
                    Row {
                        Box(Modifier.size(6.dp, 2.dp).background(AptvAccent))
                        Spacer(Modifier.width(2.dp))
                        Box(Modifier.size(6.dp, 2.dp).background(lineDim))
                    }
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(16.dp, 4.dp).clip(RoundedCornerShape(2.dp)).background(line))
                }
            }
            // 样式 N：机顶盒 OSD 式 —— 上区台标+EPG+REC+大时钟，底部技术参数行
            13 -> Column(verticalArrangement = Arrangement.Center) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(14.dp, 8.dp).clip(RoundedCornerShape(1.dp)).background(lineDim))
                    Spacer(Modifier.width(4.dp))
                    Column(modifier = Modifier.weight(1f)) {
                        Box(Modifier.size(18.dp, 2.dp).background(line))
                        Spacer(Modifier.height(2.dp))
                        Box(Modifier.size(12.dp, 2.dp).background(lineDim))
                    }
                    Box(Modifier.size(12.dp, 4.dp).clip(RoundedCornerShape(2.dp)).background(AptvAccent))
                }
                Spacer(Modifier.height(2.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(24.dp, 1.5.dp).background(lineDim.copy(alpha = 0.5f)))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(6.dp, 1.5.dp).background(lineDim))
                    Spacer(Modifier.width(3.dp))
                    Box(Modifier.size(6.dp, 1.5.dp).background(lineDim))
                }
            }
            // 样式 O：影院 EPG 卡式 —— 左大台标 | 右频道名+正在播放+简介+下一节目
            14 -> Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(22.dp, 16.dp).clip(RoundedCornerShape(2.dp)).background(lineDim))
                Spacer(Modifier.width(5.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(16.dp, 3.dp).clip(RoundedCornerShape(1.5.dp)).background(line))
                        Spacer(Modifier.weight(1f))
                        Box(Modifier.size(8.dp, 2.dp).background(AptvAccent))
                    }
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(28.dp, 2.dp).background(line))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(22.dp, 2.dp).background(lineDim))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(18.dp, 2.dp).background(lineDim.copy(alpha = 0.6f)))
                }
            }
            // 样式 P：仪表盘 OSD 式 —— 左大台标+日期 | 中节目+彩条进度 | 右大时钟
            15 -> Row(verticalAlignment = Alignment.CenterVertically) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Box(Modifier.size(18.dp, 10.dp).clip(RoundedCornerShape(1.dp)).background(lineDim))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(12.dp, 1.5.dp).background(lineDim.copy(alpha = 0.6f)))
                }
                Spacer(Modifier.width(4.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Box(Modifier.size(20.dp, 2.5.dp).clip(RoundedCornerShape(1.25.dp)).background(line))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.fillMaxWidth().height(2.5.dp).clip(RoundedCornerShape(1.25.dp)).background(lineDim)) {
                        Box(
                            Modifier.fillMaxWidth(0.5f).fillMaxHeight().background(
                                androidx.compose.ui.graphics.Brush.horizontalGradient(
                                    listOf(AptvAccent, tvPalette.accentBase)
                                )
                            )
                        )
                    }
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(14.dp, 1.5.dp).background(lineDim.copy(alpha = 0.5f)))
                }
                Spacer(Modifier.width(4.dp))
                Box(Modifier.size(14.dp, 5.dp).clip(RoundedCornerShape(2.dp)).background(AptvAccent))
            }
            // 样式 Q：海报卡片式 —— 顶部细进度 + 左方台标 | 右频道名+三行节目 | 右端按钮点
            16 -> Column {
                Box(Modifier.fillMaxWidth().height(1.dp).background(lineDim)) {
                    Box(Modifier.fillMaxWidth(0.4f).fillMaxHeight().background(AptvAccent))
                }
                Spacer(Modifier.height(3.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(14.dp).clip(RoundedCornerShape(2.dp)).background(lineDim))
                    Spacer(Modifier.width(4.dp))
                    Column(modifier = Modifier.weight(1f)) {
                        Box(Modifier.size(16.dp, 2.5.dp).clip(RoundedCornerShape(1.25.dp)).background(line))
                        Spacer(Modifier.height(2.dp))
                        Box(Modifier.size(22.dp, 1.5.dp).background(lineDim))
                        Spacer(Modifier.height(1.dp))
                        Box(Modifier.size(18.dp, 1.5.dp).background(lineDim.copy(alpha = 0.6f)))
                    }
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Row {
                            Box(Modifier.size(4.dp).clip(CircleShape).background(lineDim))
                            Spacer(Modifier.width(2.dp))
                            Box(Modifier.size(5.dp).clip(CircleShape).background(AptvAccent))
                            Spacer(Modifier.width(2.dp))
                            Box(Modifier.size(4.dp).clip(CircleShape).background(lineDim))
                        }
                        Spacer(Modifier.height(2.dp))
                        Row {
                            Box(Modifier.size(4.dp).clip(CircleShape).background(lineDim))
                            Spacer(Modifier.width(2.dp))
                            Box(Modifier.size(4.dp).clip(CircleShape).background(lineDim))
                        }
                    }
                }
            }
            // 样式 R：节目时间轴式 —— 左频道块 | 中三档节目点线时间轴 | 右大时钟+按钮
            17 -> Row(verticalAlignment = Alignment.CenterVertically) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Box(Modifier.size(14.dp, 8.dp).clip(RoundedCornerShape(1.dp)).background(lineDim))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(10.dp, 1.5.dp).background(lineDim.copy(alpha = 0.6f)))
                }
                Spacer(Modifier.width(4.dp))
                Box(Modifier.width(0.5.dp).height(16.dp).background(lineDim))
                Spacer(Modifier.width(4.dp))
                Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(3.dp).clip(CircleShape).background(AptvAccent))
                        Spacer(Modifier.width(3.dp))
                        Box(Modifier.size(18.dp, 2.5.dp).clip(RoundedCornerShape(1.25.dp)).background(line))
                    }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                        Spacer(Modifier.width(3.dp))
                        Box(Modifier.size(14.dp, 1.5.dp).background(lineDim))
                    }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim.copy(alpha = 0.5f)))
                        Spacer(Modifier.width(3.dp))
                        Box(Modifier.size(12.dp, 1.5.dp).background(lineDim.copy(alpha = 0.6f)))
                    }
                }
                Spacer(Modifier.width(4.dp))
                Box(Modifier.width(0.5.dp).height(16.dp).background(lineDim))
                Spacer(Modifier.width(4.dp))
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Box(Modifier.size(12.dp, 3.dp).clip(RoundedCornerShape(1.5.dp)).background(line))
                    Spacer(Modifier.height(2.dp))
                    Row {
                        Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                        Spacer(Modifier.width(2.dp))
                        Box(Modifier.size(4.dp).clip(CircleShape).background(AptvAccent))
                        Spacer(Modifier.width(2.dp))
                        Box(Modifier.size(3.dp).clip(CircleShape).background(lineDim))
                    }
                }
            }
            // 样式 A：信息详情式 —— 左台标 + 右三行信息
            else -> Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(14.dp, 12.dp).clip(RoundedCornerShape(2.dp)).background(lineDim))
                Spacer(Modifier.width(4.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Box(Modifier.size(18.dp, 2.5.dp).clip(RoundedCornerShape(1.25.dp)).background(line))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(26.dp, 2.dp).background(lineDim))
                    Spacer(Modifier.height(2.dp))
                    Box(Modifier.size(12.dp, 2.dp).background(lineDim.copy(alpha = 0.7f)))
                }
            }
        }
    }
}
