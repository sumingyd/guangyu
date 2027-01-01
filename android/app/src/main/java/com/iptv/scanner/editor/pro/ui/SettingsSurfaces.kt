package com.iptv.scanner.editor.pro.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LocalMinimumInteractiveComponentSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported
import com.iptv.scanner.editor.pro.ui.theme.rememberPlayerOverlayColors
import com.iptv.scanner.editor.pro.ui.theme.staticGlassInner
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import kotlinx.coroutines.delay

// =================================================================
// 设置面板的通用呈现件（视频 / 音频 / 字幕 / 播放设置共用）
//
// 与 PlayerSettingsPanel 已经落地的那套一致：
// 1. 条目按用途归入少数几段，段标题行点击即可折叠，常用段默认展开；
// 2. 长解释句不再常驻，只有确需说明的才收进段标题/行尾的信息图标；
// 3. 一项有多个可选值时不再「点击循环 / 弹层平铺」，统一进二级页从列表里选；
// 4. 滑块收成一行标签 + 一条矮滑条，遥控器左右键照旧可调。
// =================================================================

/** 二级页的键：段标题即折叠段的 id（同一面板内标题唯一）。 */
private typealias SettingsSectionId = String

/**
 * 设置页内层玻璃是否启用：只给单个选项行用。
 *
 * 与页面玻璃同一个开关（液态玻璃总开关 + API29+）：关掉时这些行原样不加底，
 * 观感回到改造前，不会在实底页面上多出一层半透霜。
 * 行玻璃走 [staticGlassInner]（StaticGlass 里同一份材质收薄一档），
 * 叠在页面玻璃上仍能看出下面那层材质，浅色主题下行内文字对比度不下降。
 */
@Composable
private fun innerGlassOn(): Boolean = LocalLiquidGlass.current && isLiquidGlassSupported()

/** 单个选项行的圆角 */
private val SettingsRowShape = RoundedCornerShape(9.dp)

/**
 * 折叠段状态：只记「哪些段被收起」，不写偏好、不新增持久化键。
 * 面板存活期间（含旋屏/窗口重建）保留，重新打开面板回到默认展开策略。
 */
@Stable
internal class SettingsCollapseState(initiallyCollapsed: List<SettingsSectionId>) {
    private val collapsed = mutableStateListOf<SettingsSectionId>().apply { addAll(initiallyCollapsed) }

    fun isExpanded(id: SettingsSectionId): Boolean = id !in collapsed

    fun toggle(id: SettingsSectionId) {
        if (!collapsed.remove(id)) collapsed.add(id)
    }

    val collapsedIds: List<SettingsSectionId> get() = collapsed.toList()
}

private val settingsCollapseSaver: Saver<SettingsCollapseState, Any> = listSaver(
    save = { ArrayList(it.collapsedIds) },
    restore = { SettingsCollapseState(it) }
)

/**
 * 记住折叠状态。[collapsedByDefault] 传默认收起的段标题：
 * 常用的段不传（进来就展开），低频段传进来。
 */
@Composable
internal fun rememberSettingsCollapseState(
    vararg collapsedByDefault: SettingsSectionId
): SettingsCollapseState = rememberSaveable(saver = settingsCollapseSaver) {
    SettingsCollapseState(collapsedByDefault.toList())
}

/**
 * 可折叠的设置段。段标题行是一个遥控器停靠点（tvFocusBorder + clickable，OK 键切换）；
 * 展开后的内容不再套 focusGroup，否则「下」会被困在本段里回不到下一段标题。
 *
 * [hint] 非空时段标题行尾显示信息图标，点开才看到说明全文（替代常驻解释句）。
 */
@Composable
internal fun SettingsCollapsibleSection(
    title: String,
    state: SettingsCollapseState,
    hint: String? = null,
    content: @Composable ColumnScope.() -> Unit
) {
    val expanded = state.isExpanded(title)
    if (LocalAptvStyle.current) {
        // 竖屏（APTV）：沿用分组卡片，段标题在卡片之上
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = 24.dp, end = 24.dp, top = 16.dp, bottom = 6.dp)
                .tvFocusBorder(cornerRadius = 10)
                .clickable { state.toggle(title) }
                .padding(vertical = 2.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                text = title,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 13.sp,
                modifier = Modifier.weight(1f)
            )
            if (hint != null) {
                SettingsHintIcon(title = title, hint = hint)
                Spacer(modifier = Modifier.width(6.dp))
            }
            androidx.compose.material3.Icon(
                imageVector = if (expanded) Icons.Default.ExpandLess else Icons.Default.ExpandMore,
                contentDescription = if (expanded) "折叠" else "展开",
                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.size(18.dp)
            )
        }
        if (expanded) {
            AptvGroupCard {
                Column(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp),
                    content = content
                )
            }
        }
    } else {
        // 横屏 / TV：段标题行 + 扁平内容
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .tvFocusBorder(cornerRadius = 10)
                    .clickable { state.toggle(title) }
                    .padding(horizontal = 8.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = title,
                    color = MaterialTheme.colorScheme.primary,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.weight(1f)
                )
                if (hint != null) {
                    SettingsHintIcon(title = title, hint = hint)
                    Spacer(modifier = Modifier.width(6.dp))
                }
                androidx.compose.material3.Icon(
                    imageVector = if (expanded) Icons.Default.ExpandLess else Icons.Default.ExpandMore,
                    contentDescription = if (expanded) "折叠" else "展开",
                    tint = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.size(20.dp)
                )
            }
            if (expanded) {
                Spacer(modifier = Modifier.height(6.dp))
                // 分组不单独铺底：外面已经是页面玻璃，分组之间靠段标题与间距区分，
                // 选项行各自带自己的玻璃，层次由「页面玻璃 + 行玻璃」两层构成。
                content()
            } else {
                Spacer(modifier = Modifier.height(14.dp))
            }
        }
    }
}

// -----------------------------------------------------------------
// 紧凑滑块
// -----------------------------------------------------------------

/**
 * 紧凑滑块：标签、当前值、重置挤在同一行，滑条本身只占 24dp 高。
 *
 * 与旧的那套 LabeledSlider 的差别只在「占多少地方」：
 * - 旧版每块 48dp 触摸区 + 独立重置按钮行，一屏放不下几条；
 * - 这里去掉 Material3 默认 48dp 最小触摸尺寸，滑条压到 24dp，重置收成小号文字；
 * - 拖动与遥控器左右键逻辑不变（Slider 自带），焦点框照旧走 tvFocusBorder。
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun CompactSlider(
    label: String,
    value: Float,
    range: ClosedFloatingPointRange<Float>,
    valueText: String,
    onValueChange: (Float) -> Unit,
    onReset: (() -> Unit)? = null,
    hint: String? = null,
    enabled: Boolean = true,
    modifier: Modifier = Modifier
) {
    val oc = rememberPlayerOverlayColors()
    val labelColor = if (enabled) MaterialTheme.colorScheme.onSurface
    else MaterialTheme.colorScheme.onSurface.copy(alpha = 0.45f)
    val valueColor = if (enabled) MaterialTheme.colorScheme.primary
    else MaterialTheme.colorScheme.primary.copy(alpha = 0.45f)
    Column(modifier = modifier.fillMaxWidth().padding(vertical = 2.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth().heightIn(min = 24.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                text = label,
                color = labelColor,
                fontSize = 13.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
            if (hint != null) {
                Spacer(modifier = Modifier.width(6.dp))
                SettingsHintIcon(title = label, hint = hint)
            }
            Spacer(modifier = Modifier.weight(1f))
            Text(
                text = valueText,
                color = valueColor,
                fontSize = 13.sp,
                fontWeight = FontWeight.Medium,
                maxLines = 1
            )
            if (onReset != null) {
                Spacer(modifier = Modifier.width(6.dp))
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(6.dp))
                        .then(if (enabled) Modifier.tvFocusBorder(cornerRadius = 6) else Modifier)
                        .clickable(enabled = enabled, onClick = onReset)
                        .padding(horizontal = 6.dp, vertical = 2.dp)
                ) {
                    Text(
                        text = "重置",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 11.sp
                    )
                }
            }
        }
        CompositionLocalProvider(LocalMinimumInteractiveComponentSize provides Dp.Unspecified) {
            val sliderColors = SliderDefaults.colors(
                thumbColor = oc.accent,
                activeTrackColor = oc.accent,
                inactiveTrackColor = oc.trackInactive,
                disabledThumbColor = oc.accent.copy(alpha = 0.5f),
                disabledActiveTrackColor = oc.accent.copy(alpha = 0.5f),
                disabledInactiveTrackColor = oc.trackInactive
            )
            Slider(
                value = value,
                onValueChange = onValueChange,
                valueRange = range,
                enabled = enabled,
                modifier = Modifier.fillMaxWidth().height(24.dp).tvFocusBorder(cornerRadius = 8),
                thumb = {
                    Box(
                        modifier = Modifier
                            .size(12.dp)
                            .background(oc.accent, CircleShape)
                    )
                },
                // 去掉 M3 1.3 在轨道末端画的那个小圆点（track stop indicator）：
                // 它用 activeTrackColor 上色，在矮滑条上看起来像多出来一颗拇指。
                track = { sliderState ->
                    SliderDefaults.Track(
                        sliderState = sliderState,
                        enabled = enabled,
                        colors = sliderColors,
                        drawStopIndicator = {}
                    )
                },
                colors = sliderColors
            )
        }
    }
}

// -----------------------------------------------------------------
// 二级页（选项列表页）
// -----------------------------------------------------------------

/**
 * 二级页栈：面板内点击「进去选」的条目，把一页压到这个栈上。
 *
 * 呈现位置与面板本身一致，因此横屏/分屏/TV 推入右侧详情区、竖屏推入整页，
 * 不需要另起一套弹窗；同一时刻只有栈顶这一页参与组合，方向键不会穿到上一页。
 */
@Stable
internal class SettingsPageController {
    internal val stack = mutableStateListOf<@Composable () -> Unit>()

    /** 打开二级页的那一行：返回后把焦点还给它 */
    internal var returnFocus: FocusRequester? = null

    val isOpen: Boolean get() = stack.isNotEmpty()

    fun push(page: @Composable () -> Unit) {
        stack.add(page)
    }

    fun pop() {
        if (stack.isNotEmpty()) stack.removeAt(stack.lastIndex)
    }

    fun clear() {
        stack.clear()
    }
}

internal val LocalSettingsPage = compositionLocalOf<SettingsPageController?> { null }

/**
 * 当前是否处于「整页推进」的二级页。
 * 标题栏据此把关闭图标换成返回箭头（只作用于竖屏 APTV 形态；横屏/TV 详情区保持原样）。
 */
internal val LocalSettingsPushedPage = androidx.compose.runtime.staticCompositionLocalOf { false }

/**
 * 整页的「关闭」入口：由 [SettingsFullPage] 提供，PanelScaffold 的标题栏关闭/返回
 * 优先走它，这样退出动画能播完再真正关闭（直接调调用方的 onClose 会立刻摘掉组合）。
 * 二级页栈里推入的页（onBack 是出栈）不受影响。
 */
internal val LocalSettingsPageDismiss = compositionLocalOf<(() -> Unit)?> { null }

@Composable
internal fun rememberSettingsPageController(): SettingsPageController = remember { SettingsPageController() }

/**
 * 二级页宿主：把面板内容与推入页放在同一块区域、共用同一套容器与玻璃。
 *
 * - 有页时只组合栈顶页，下层内容退出组合（避免两层同时可聚焦、方向键穿透）；
 * - BACK 先关二级页，再交给外层（面板自己的关闭逻辑）；
 * - 关闭后把焦点还给打开它的那一行（PanelScaffold 会在 220ms 后抢关闭按钮，这里等它抢完）。
 */
@Composable
internal fun SettingsPageHost(
    controller: SettingsPageController,
    content: @Composable () -> Unit
) {
    CompositionLocalProvider(LocalSettingsPage provides controller) {
        val page = controller.stack.lastOrNull()
        if (page == null) {
            content()
        } else {
            // 面板内推入的页同样是「二级页」：标题栏给返回箭头
            CompositionLocalProvider(LocalSettingsPushedPage provides true) { page() }
        }
    }
    // 推入页存在期间一级底栏让位：按栈是否为空判定，不依赖某一页手动隐藏
    val pageOpen = controller.isOpen
    DisposableEffect(pageOpen) {
        if (pageOpen) HomePageLayer.enter()
        onDispose { if (pageOpen) HomePageLayer.exit() }
    }
    BackHandler(enabled = controller.stack.isNotEmpty()) { controller.pop() }
    LaunchedEffect(controller.stack.size) {
        if (controller.stack.isEmpty()) {
            val requester = controller.returnFocus ?: return@LaunchedEffect
            delay(320)
            runCatching { requester.requestFocus() }
        }
    }
}

/**
 * 选项列表二级页：一行一个可选值，当前生效项带实心单选点 + 「当前」标记。
 * 点选即生效并返回上一页（只有确认类操作才需要弹窗，多选值不再弹窗）。
 */
@Composable
internal fun SettingsOptionPage(
    title: String,
    options: List<Pair<String, String>>,
    selectedKey: String,
    onSelect: (String) -> Unit,
    onBack: () -> Unit,
    subtitle: String = ""
) {
    val rowFocuses = remember(options) { List(options.size) { FocusRequester() } }
    val currentIndex = options.indexOfFirst { it.first == selectedKey }.coerceAtLeast(0)
    // 这一页的选项行同样带自己的玻璃底（第三层），选中项再加一层选中底
    val glass = innerGlassOn()
    // 打开后焦点直接落在当前选项上：遥控器一进来就能上下逐项比较，不用先找路
    LaunchedEffect(Unit) {
        delay(320)
        runCatching { rowFocuses[currentIndex].requestFocus() }
    }
    PanelScaffold(
        title = title,
        subtitle = subtitle.ifEmpty { "共 ${options.size} 项 · 选中即生效" },
        onClose = onBack
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            options.forEachIndexed { index, (key, label) ->
                val isCurrent = key == selectedKey
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .then(if (glass) Modifier.padding(vertical = 2.dp) else Modifier)
                        .focusRequester(rowFocuses[index])
                        .then(if (glass) Modifier.clip(SettingsRowShape) else Modifier)
                        .then(
                            if (glass) Modifier.staticGlassInner(
                                shape = SettingsRowShape,
                                enabled = true
                            ) else Modifier
                        )
                        .tvFocusBorder(cornerRadius = 8)
                        .clickable {
                            if (!isCurrent) onSelect(key)
                            onBack()
                        }
                        .padding(horizontal = 10.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Box(
                        modifier = Modifier
                            .size(16.dp)
                            .clip(CircleShape)
                            .then(
                                if (isCurrent) Modifier.background(MaterialTheme.colorScheme.primary)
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
                                    .background(MaterialTheme.colorScheme.onPrimary)
                            )
                        }
                    }
                    Spacer(modifier = Modifier.width(10.dp))
                    Text(
                        text = label,
                        color = if (isCurrent) MaterialTheme.colorScheme.onSurface
                        else MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 15.sp,
                        fontWeight = if (isCurrent) FontWeight.Medium else FontWeight.Normal,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f)
                    )
                    if (isCurrent) {
                        Text(
                            text = "当前",
                            color = MaterialTheme.colorScheme.primary,
                            fontSize = 11.sp
                        )
                    }
                }
                // 行自带玻璃底时不再画分隔线：两块玻璃之间靠 2dp 间距和断面描边分界，
                // 再压一条细线会像把玻璃切开
                if (index != options.lastIndex && !glass) {
                    HorizontalDivider(
                        thickness = 0.5.dp,
                        color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.35f)
                    )
                }
            }
        }
        Spacer(modifier = Modifier.height(24.dp))
    }
}

/**
 * 多值设置行：只显示「标题 + 当前值」，点一下进二级页从列表里选。
 * 取代原来 TV 端平铺 FilterChip / 竖屏弹底部列表的两种写法（同一处只留一套）。
 */
@Composable
internal fun SettingsChoiceRow(
    title: String,
    options: List<Pair<String, String>>,
    selectedKey: String,
    onSelect: (String) -> Unit,
    disabled: Boolean = false,
    hint: String? = null,
    pageSubtitle: String = "",
    modifier: Modifier = Modifier
) {
    SettingsNavRow(
        title = title,
        value = options.firstOrNull { it.first == selectedKey }?.second ?: "",
        hint = hint,
        enabled = !disabled,
        modifier = modifier
    ) { onBack ->
        SettingsOptionPage(
            title = title,
            subtitle = pageSubtitle,
            options = options,
            selectedKey = selectedKey,
            onSelect = onSelect,
            onBack = onBack
        )
    }
}

/**
 * 二级入口行：标题 + 当前值 + 箭头，点一下把 [page] 推入二级页。
 * 页内容由调用方给（选项列表页 / 带滑块的调整页都用它），保证只有一套行样式。
 *
 * [modifier] 供页面挂初焦/焦点恢复用的 `focusRequester`：焦点请求必须落在
 * 真正可聚焦的这一行上（挂在外层不可聚焦的容器上会直接抛异常）。
 */
@Composable
internal fun SettingsNavRow(
    title: String,
    value: String = "",
    hint: String? = null,
    enabled: Boolean = true,
    modifier: Modifier = Modifier,
    page: @Composable (onBack: () -> Unit) -> Unit
) {
    val controller = LocalSettingsPage.current
    val requester = remember { FocusRequester() }
    val aptv = LocalAptvStyle.current
    val glass = innerGlassOn()
    Row(
        modifier = modifier
            .fillMaxWidth()
            // 行间距 2dp：相邻两行的玻璃面不贴在一起，选中/焦点框之间也留出均匀缝隙
            .then(if (glass) Modifier.padding(vertical = 2.dp) else Modifier)
            .heightIn(min = if (aptv) 44.dp else 40.dp)
            // 选项行（第三层）：落在分组容器之上；焦点环仍由下面的 tvFocusBorder 画在同一层，
            // 位置与 2.5dp 粗细都不变
            .then(if (glass) Modifier.clip(SettingsRowShape) else Modifier)
            .then(
                if (glass) Modifier.staticGlassInner(
                    shape = SettingsRowShape,
                    enabled = true
                ) else Modifier
            )
            .then(if (enabled) Modifier.tvFocusBorder(cornerRadius = 8) else Modifier)
            .then(
                if (!enabled || controller == null) Modifier
                else Modifier
                    .focusRequester(requester)
                    .clickable {
                        controller.returnFocus = requester
                        controller.push {
                            // 在页内再点开更细的选项时，压到本页自己的控制器上（PanelScaffold 每页一个）
                            page { controller.pop() }
                        }
                    }
            )
            .padding(horizontal = if (glass) 10.dp else 8.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(
            text = title,
            color = if (enabled) MaterialTheme.colorScheme.onSurface
            else MaterialTheme.colorScheme.onSurface.copy(alpha = 0.4f),
            fontSize = if (aptv) 15.sp else 13.sp,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f)
        )
        if (hint != null) {
            Spacer(modifier = Modifier.width(4.dp))
            SettingsHintIcon(title = title, hint = hint)
        }
        if (value.isNotEmpty()) {
            Spacer(modifier = Modifier.width(8.dp))
            Text(
                text = value,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 13.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
        if (enabled) {
            Spacer(modifier = Modifier.width(4.dp))
            androidx.compose.material3.Icon(
                imageVector = Icons.Default.ChevronRight,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.5f),
                modifier = Modifier.size(18.dp)
            )
        }
    }
}


/**
 * 当前打开着的整页二级页层数。
 *
 * BACK 的「按键分发」路径（[android.app.Activity.dispatchKeyEvent] → onKeyDown）不经过
 * Compose 的 BackHandler，只认 ViewModel 里那份面板布尔；而整页二级页里有一批是用页面
 * 本地状态承载的（界面模式 / 屏保等待 / 日志等级 / 台标来源 / 玻璃效果），压根不在那份
 * 布尔里。结果是同一个 BACK 在滑动返回手势下逐级回退、在遥控器/返回键下直接弹退出确认。
 *
 * 这里只记「有没有这类页面在最上层」，不含界面逻辑：Activity 侧据此把 BACK 交回
 * onBackPressedDispatcher，与手势返回走同一条链路（先出栈、再关页、最后才是退出确认）。
 */
internal object SettingsFullPageLayer {
    private val depth = java.util.concurrent.atomic.AtomicInteger(0)

    val isOpen: Boolean get() = depth.get() > 0

    fun enter() {
        depth.incrementAndGet()
    }

    fun exit() {
        depth.updateAndGet { if (it > 0) it - 1 else 0 }
    }
}

/**
 * 一级界面（竖屏悬浮底栏）需要让位的「页面层」计数。
 *
 * 整页二级页（[SettingsFullPage]）、面板/推入页（[SettingsPageHost] 有页时）、
 * 以及各类全屏面板打开时，底栏整条不显示——它们是页面，不该压着一级底栏。
 *
 * - 用计数而不是单个布尔：弹层里再开确认框时，关掉上层不会让底栏提前冒出来；
 * - 计数是 Compose 状态，底栏按它重组，页面滑入 / 退出的整段转场里都不会闪；
 * - 登记与释放落在页面自己的 [DisposableEffect] 上（跟着页面进出组合），
 *   调用点不需要知道底栏存在，也就不存在「某个页面忘了手动隐藏」的漏网。
 */
internal object HomePageLayer {
    private val depth = mutableStateOf(0)

    /** 有页面层压在上面时为 true；底栏在组合里直接读它决定显隐 */
    val isOpen: Boolean get() = depth.value > 0

    fun enter() {
        depth.value += 1
    }

    fun exit() {
        depth.value = (depth.value - 1).coerceAtLeast(0)
    }
}

/** 页面层登记：跟着本页进出组合自动加重 / 释放，调用点只写一行。 */
@Composable
internal fun RegisterHomePageLayer() {
    DisposableEffect(Unit) {
        HomePageLayer.enter()
        onDispose { HomePageLayer.exit() }
    }
}

/**
 * 设置类面板 / 二级页的整页容器。
 *
 * 与 [PortraitPanelDialog]（底部弹层：76% 高、圆角悬浮卡、遮罩）刻意区分：
 * - 铺满可用区域，没有遮罩、没有底部圆角、没有顶部把手 —— 一眼是「页面」而不是「弹层」；
 * - 与一级界面同一个 Activity 窗口内的页面层：状态栏/导航栏的外观、edge-to-edge、
 *   深浅主题都跟一级完全一致（此前用独立 Dialog 窗口，浅色模式下顶部状态栏仍是深色，
 *   一眼就被认出是弹窗）；
 * - 进入/返回走页面级横向转场；BACK 直接回上一级（onDismiss）；
 * - 下层内容不销毁，返回后滚动位置与焦点天然保留；
 * - 面板按竖屏 APTV 形态渲染（大标题 + 分组卡片），与设置页同一套视觉。
 *
 * 只用于设置类页面；频道列表、播放工具等本来就该是弹层的内容面板仍走
 * [PortraitPanelDialog]，不受这里影响。
 */
@Composable
internal fun SettingsFullPage(
    onDismiss: () -> Unit,
    content: @Composable () -> Unit
) {
    val configuration = androidx.compose.ui.platform.LocalConfiguration.current
    val isLandscape = configuration.orientation == android.content.res.Configuration.ORIENTATION_LANDSCAPE
    // 与弹层容器一致：横屏/电视按屏高缩放，避免大屏上字号偏小
    val origDensity = androidx.compose.ui.platform.LocalDensity.current
    val dpiScale = if (isLandscape) (configuration.screenHeightDp / 720f).coerceIn(0.55f, 1f) else 1f
    val scaledDensity = androidx.compose.ui.unit.Density(origDensity.density * dpiScale, origDensity.fontScale)
    val aptvScheme = MaterialTheme.colorScheme.copy(
        primary = tvPalette.accentGraphic,
        onPrimary = tvPalette.accentOn,
        primaryContainer = tvPalette.accentFill.copy(alpha = 0.15f),
        onPrimaryContainer = tvPalette.accentText,
        onSurfaceVariant = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.78f)
    )
    // 页面级转场：从右侧推进、向右退出（不是弹层的从下往上）
    var visible by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { visible = true }
    // 关闭要先播完退出动画再真正切状态：请求关闭 → visible=false → 210ms 后 onDismiss。
    // 直接调 onDismiss 会让父层立刻把本页从组合里摘掉，退出动画永远看不到。
    var closing by remember { mutableStateOf(false) }
    val requestClose: () -> Unit = {
        if (!closing) {
            closing = true
            visible = false
        }
    }
    LaunchedEffect(closing) {
        if (closing) {
            delay(210)
            onDismiss()
        }
    }
    BackHandler(enabled = true) { requestClose() }
    // 登记「整页二级页在最上层」：Activity 的按键路径据此把 BACK 交回 Compose 返回链，
    // 否则这类页面在返回键下会被当成"没开任何层"，直接落到全局退出确认。
    DisposableEffect(Unit) {
        SettingsFullPageLayer.enter()
        onDispose { SettingsFullPageLayer.exit() }
    }
    // 整页二级页压在一级界面上：底栏整条让位（含滑入/退出转场，跟着组合进出）
    RegisterHomePageLayer()
    androidx.compose.animation.AnimatedVisibility(
        visible = visible,
        enter = androidx.compose.animation.slideInHorizontally(
            initialOffsetX = { it },
            animationSpec = androidx.compose.animation.core.tween(240)
        ),
        exit = androidx.compose.animation.slideOutHorizontally(
            targetOffsetX = { it },
            animationSpec = androidx.compose.animation.core.tween(200)
        )
    ) {
        Box(modifier = Modifier.fillMaxSize()) {
            // 延续一级界面的环境画布（渐变底 + 三色光斑），而不是一块纯黑底；
            // 内容卡片仍然是玻璃面，落在同一层背景上
            PortraitCanvasBackdrop()
            CompositionLocalProvider(
                LocalAptvStyle provides true,
                LocalSettingsPushedPage provides true,
                LocalSettingsPageDismiss provides requestClose,
                androidx.compose.ui.platform.LocalDensity provides scaledDensity
            ) {
                MaterialTheme(colorScheme = aptvScheme) { content() }
            }
        }
    }
}
