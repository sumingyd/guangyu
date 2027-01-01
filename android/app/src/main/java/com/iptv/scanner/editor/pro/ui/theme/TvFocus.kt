package com.iptv.scanner.editor.pro.ui.theme

import android.provider.Settings
import androidx.compose.animation.core.AnimationSpec
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.spring
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.isImeVisible
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.LocalTextStyle
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldColors
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.GraphicsLayerScope
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.layout
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.platform.SoftwareKeyboardController
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.zIndex
import androidx.compose.ui.draw.drawWithContent
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

/**
 * 焦点动效曲线：临界阻尼弹簧，快速连按时不会互相打断；
 * 系统开启「移除动画」（ANIMATOR_DURATION_SCALE=0）时直接跳到终值。
 */
@Composable
private fun tvFocusAnimationSpec(): AnimationSpec<Float> {
    val context = LocalContext.current
    val reduceMotion = remember(context) {
        runCatching {
            Settings.Global.getFloat(
                context.contentResolver,
                Settings.Global.ANIMATOR_DURATION_SCALE,
                1f
            ) == 0f
        }.getOrDefault(false)
    }
    return if (reduceMotion) {
        snap()
    } else {
        spring(
            dampingRatio = Spring.DampingRatioNoBouncy,
            stiffness = Spring.StiffnessMediumLow
        )
    }
}

/**
 * 焦点放大倍数收敛：缩放是纯绘制变换（布局尺寸不变），超出父容器的部分会被裁掉。
 * 电视上列表行往往接近满宽，1.07 倍会向左右各溢出十几 dp，视觉上是「缺边」。
 *
 * 规则：
 * - 接近满宽的行（>320dp）不做横向放大，避免左右被 Lazy 列表/面板裁切；
 * - 其它条目把单边溢出限制在 [TV_FOCUS_MAX_GROW] 内（列表/宫格现有 4~6dp 的
 *   contentPadding 正好可以容纳），视觉上仍是平滑放大，但不会被切。
 */
private val TV_FOCUS_WIDE_ROW = 320.dp
private val TV_FOCUS_MAX_GROW = 4.dp

private fun GraphicsLayerScope.applyFocusScale(scale: Float) {
    if (size.width <= 0f || size.height <= 0f) {
        scaleX = scale
        scaleY = scale
        return
    }
    val growPx = TV_FOCUS_MAX_GROW.toPx()
    val limitX = if (size.width > TV_FOCUS_WIDE_ROW.toPx()) 1f else 1f + growPx * 2f / size.width
    val limitY = 1f + growPx * 2f / size.height
    val s = scale.coerceAtMost(minOf(limitX, limitY))
    scaleX = s
    scaleY = s
}

/**
 * TV 端焦点高亮边框 Modifier。
 *
 * 焦点反馈增强（放大 + 高亮）：
 * - 获取焦点：元素平滑放大（默认 1.07 倍）+ 提升绘制层级（不被相邻卡片遮挡）+
 *   2.5dp 白色圆角边框 + 半透明白色背景
 * - 失去焦点：动画还原到原始大小
 *
 * 仅添加焦点检测和条件边框，不添加 focusable（因为 `Modifier.clickable` 已内置 focusable）。
 * 适用于已有 `clickable` 的组件，链式调用 `.tvFocusBorder()` 即可。
 *
 * @param cornerRadius 边框圆角（dp），默认 8
 * @param focusedScale 焦点时放大倍数，默认 1.07
 * @param inset 焦点环相对节点边界的内缩（dp），默认 0（贴着边界画）。
 *   底栏这类「整格即点击区」的格子需要 2~4dp 内缩：环贴着格子边画，
 *   相邻两格都聚焦时两个环之间才是均匀的小间距，而不是直接压在一起。
 */
fun Modifier.tvFocusBorder(
    cornerRadius: Int = 8,
    focusedScale: Float = 1.07f,
    inset: Dp = 0.dp
): Modifier = composed {
    var isFocused by remember { mutableStateOf(false) }
    val scale by animateFloatAsState(
        targetValue = if (isFocused) focusedScale else 1f,
        animationSpec = tvFocusAnimationSpec(),
        label = "tvFocusBorderScale"
    )
    this
        // 焦点元素提升绘制层级：放大后不被相邻网格卡/列表行遮挡
        .zIndex(if (isFocused) 1f else 0f)
        .onFocusChanged { isFocused = it.isFocused }
        // 焦点环画在缩放层之外：用未放大的布局边界绘制，条目贴着列表首末边时
        // 焦点环也不会被视口裁掉；放大只作用于内容本身。
        .drawWithContent {
            drawContent()
            if (isFocused) {
                val stroke = 2.5.dp.toPx()
                val ins = inset.toPx()
                val pal = TvColors.p
                // 只画聚焦描边，不铺半透明底色：玻璃上的焦点态不能出现色块
                drawRoundRect(
                    color = pal.focusIndicator,
                    topLeft = Offset(ins + stroke / 2f, ins + stroke / 2f),
                    size = Size(size.width - stroke - ins * 2f, size.height - stroke - ins * 2f),
                    cornerRadius = CornerRadius((cornerRadius.dp.toPx() - ins).coerceAtLeast(0f)),
                    style = Stroke(width = stroke)
                )
            }
        }
        .graphicsLayer {
            applyFocusScale(scale)
        }
}

/**
 * TV 端「真实布局尺寸变化」的焦点放大 Modifier。
 *
 * 与 [tvFocusBorder] 的纯 graphicsLayer 缩放不同：焦点时通过 layout 报告更大的
 * 测量尺寸，让相邻元素/FlowRow 真正重排，保证 D-pad 焦点搜索边界与视觉一致
 * （纯绘制缩放不改变布局边界，密集 chip 行里会出现「焦点框对不上目标」）。
 *
 * 用法：`.tvFocusLayoutScale()`，与 `.tvFocusBorder()` 叠加使用（后者负责描边）。
 */
fun Modifier.tvFocusLayoutScale(focusedScale: Float = 1.07f): Modifier = composed {
    var isFocused by remember { mutableStateOf(false) }
    val scale by animateFloatAsState(
        targetValue = if (isFocused) focusedScale else 1f,
        animationSpec = tvFocusAnimationSpec(),
        label = "tvFocusLayoutScale"
    )
    this
        .onFocusChanged { isFocused = it.isFocused }
        .layout { measurable, constraints ->
            val placeable = measurable.measure(constraints)
            val maxW = if (constraints.hasBoundedWidth) constraints.maxWidth else Int.MAX_VALUE
            val maxH = if (constraints.hasBoundedHeight) constraints.maxHeight else Int.MAX_VALUE
            val w = (placeable.width * scale).roundToInt().coerceIn(1, maxW.coerceAtLeast(1))
            val h = (placeable.height * scale).roundToInt().coerceIn(1, maxH.coerceAtLeast(1))
            layout(w, h) {
                placeable.place((w - placeable.width) / 2, (h - placeable.height) / 2)
            }
        }
        .graphicsLayer {
            scaleX = scale
            scaleY = scale
        }
}

/**
 * 竖屏同款「白亮玻璃凸起块」选中效果（iOS 分段控件选中态）：
 * 白 20% 底 + 白 45% 描边 + 顶部高光垂直渐变。
 * 横屏 TV 面板（统一面板/主菜单/底栏）的选中态统一使用，替代旧的纯色/描边选中。
 */
fun Modifier.tvGlassSelected(cornerRadius: Int = 10): Modifier = composed {
    val shape = RoundedCornerShape(cornerRadius.dp)
    val pal = TvColors.p
    this
        .background(pal.borderFrostedStrong, shape)
        .border(1.dp, pal.focusRing, shape)
        .background(
            androidx.compose.ui.graphics.Brush.verticalGradient(
                0f to pal.borderHighlightLight,
                1f to Color.Transparent
            ),
            shape
        )
}

/**
 * TV 端可聚焦 + 焦点高亮 Modifier。
 *
 * 同时添加 `focusable()` + 焦点高亮（焦点时放大 + 2.5dp 白边，与 tvFocusBorder 一致）。
 * 适用于没有 `clickable` 但需要 D-pad 焦点导航的组件（如纯展示性 Surface）。
 *
 * @param cornerRadius 边框圆角（dp），默认 8
 * @param focusedScale 焦点时放大倍数，默认 1.07
 */
fun Modifier.tvFocusable(cornerRadius: Int = 8, focusedScale: Float = 1.07f): Modifier = composed {
    var isFocused by remember { mutableStateOf(false) }
    val scale by animateFloatAsState(
        targetValue = if (isFocused) focusedScale else 1f,
        animationSpec = tvFocusAnimationSpec(),
        label = "tvFocusableScale"
    )
    this
        .zIndex(if (isFocused) 1f else 0f)
        .onFocusChanged { isFocused = it.isFocused }
        .drawWithContent {
            drawContent()
            if (isFocused) {
                val stroke = 2.5.dp.toPx()
                val pal = TvColors.p
                // 只画聚焦描边，不铺半透明底色：玻璃上的焦点态不能出现色块
                drawRoundRect(
                    color = pal.focusIndicator,
                    topLeft = Offset(stroke / 2f, stroke / 2f),
                    size = Size(size.width - stroke, size.height - stroke),
                    cornerRadius = CornerRadius(cornerRadius.dp.toPx()),
                    style = Stroke(width = stroke)
                )
            }
        }
        .graphicsLayer {
            applyFocusScale(scale)
        }
        .focusable()
}

/**
 * TV 端 TextField 焦点导航 Modifier。
 *
 * 解决 OutlinedTextField / BasicTextField 获得焦点后 D-pad 上下键被
 * 文本光标移动消费、导致焦点无法移出输入框的问题（"焦点陷阱"）。
 *
 * 行为：
 * - DPAD_UP：移动焦点到上一个可聚焦元素，成功则消费事件
 * - DPAD_DOWN：移动焦点到下一个可聚焦元素，成功则消费事件
 * - DPAD_LEFT/RIGHT：不拦截，保留文本光标左右移动功能
 * - 其他按键（含软键盘输入）：不拦截
 *
 * 如果 moveFocus 返回 false（方向上没有更多可聚焦元素），
 * 也消费事件以防 TextField 内部将 DPAD_UP/DOWN 误解为光标移动。
 *
 * 用法：
 * ```
 * OutlinedTextField(
 *     value = text,
 *     onValueChange = { text = it },
 *     modifier = Modifier.fillMaxWidth().tvTextField(),
 *     ...
 * )
 * ```
 */
fun Modifier.tvTextField(): Modifier = composed {
    val focusManager = LocalFocusManager.current
    this.onPreviewKeyEvent { event ->
        if (event.type == KeyEventType.KeyDown) {
            when (event.key) {
                Key.DirectionUp -> {
                    focusManager.moveFocus(FocusDirection.Up)
                    true
                }
                Key.DirectionDown -> {
                    focusManager.moveFocus(FocusDirection.Down)
                    true
                }
                else -> false
            }
        } else {
            false
        }
    }
}

/**
 * 滚动容器（设置页的 verticalScroll / Lazy 列）里的可聚焦项：获得焦点时把自己滚进可视区。
 * 遥控器沿方向键走到视口以下的内容时，焦点框会落在屏幕外，看起来像「按下去没反应」。
 */
@OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
fun Modifier.tvFocusBringIntoView(): Modifier = composed {
    val bring = remember { BringIntoViewRequester() }
    val scope = rememberCoroutineScope()
    this
        .bringIntoViewRequester(bring)
        .onFocusChanged { if (it.isFocused) scope.launch { bring.bringIntoView() } }
}

/**
 * 当前是否遥控器形态（电视）。为 true 时输入框的焦点只负责高亮，
 * 不会一聚焦就弹出输入法；由所在页面（源管理左右分栏）在内容外层提供。
 */
val LocalTvRemoteInput = staticCompositionLocalOf { false }

/**
 * 遥控器形态下的输入框编辑态。
 *
 * 电视上遥控器把焦点移到输入框时不应直接弹输入法：焦点只高亮，按 OK 才进入编辑并弹出输入法；
 * 编辑态按返回先收起输入法，再按一次才离开输入框；方向键依次经过多个输入框时都不会自动弹。
 * 手机 / 平板（触屏）不接管：点进输入框即可输入，行为与原来完全一致。
 */
@Stable
class TvFieldEditState internal constructor(
    /** 遥控器形态；false 时始终可编辑（触屏原行为） */
    val remoteMode: Boolean,
    private val keyboard: SoftwareKeyboardController?
) {
    /** 是否处于编辑态；遥控器形态初始为 false（焦点只是高亮） */
    var editing by mutableStateOf(!remoteMode)
        private set

    /** OK / 确认键、或手指点按：进入编辑态并弹出输入法 */
    internal fun beginEdit() {
        if (!remoteMode) return
        editing = true
        keyboard?.show()
    }

    /** 返回：收起输入法并退出编辑态，焦点仍留在输入框上 */
    internal fun endEdit() {
        if (!editing) return
        editing = false
        if (remoteMode) keyboard?.hide()
    }

    /** 输入法被系统收起（BACK 被输入法自己吃掉 / 点了别处）：同步退出编辑态 */
    internal fun syncImeVisible(visible: Boolean) {
        if (remoteMode && editing && !visible) editing = false
    }
}

/** 记住一个输入框编辑态；遥控器形态由 [LocalTvRemoteInput] 决定 */
@Composable
fun rememberTvFieldEditState(remoteMode: Boolean = LocalTvRemoteInput.current): TvFieldEditState {
    val keyboard = LocalSoftwareKeyboardController.current
    return remember(remoteMode, keyboard) { TvFieldEditState(remoteMode, keyboard) }
}

/**
 * 把遥控器输入框的行为挂到 TextField 上（与 [tvTextField] 叠加使用）：
 * - OK / 确认键进入编辑并弹输入法（聚焦本身不弹）；
 * - 编辑态 BACK 只收起输入法（再按一次才离开输入框）；
 * - 焦点移走（方向键经过下一个输入框）或输入法被系统收起时退出编辑态；
 * - 手指 / 鼠标点进输入框直接进入编辑并弹输入法（遥控器不会产生指针事件，
 *   所以触摸与遥控器两条路径互不干扰，混合输入设备上不会被只读态挡住）。
 *
 * 触屏形态（[TvFieldEditState.remoteMode] 为 false）直接原样返回，不改变手机 / 平板上的行为。
 */
@OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
fun Modifier.tvFieldEditKeys(state: TvFieldEditState): Modifier {
    if (!state.remoteMode) return this
    // 输入法被系统收起（BACK 由输入法消费）时同步退出编辑态，
    // 否则第二次 BACK 会被当成「还在编辑」再收一次输入法，用户要多按一下才离开输入框
    val imeVisible = androidx.compose.foundation.layout.WindowInsets.isImeVisible
    LaunchedEffect(imeVisible) { state.syncImeVisible(imeVisible) }
    // 只在输入法确实弹着的时候接 BACK：先收键盘、焦点留在输入框。
    // 输入法已收起时这里必须让路，否则页面级 BACK（关面板 / 退页）会被白白吃掉一次。
    androidx.activity.compose.BackHandler(enabled = state.editing && imeVisible) {
        state.endEdit()
    }
    // 触摸时自己先把焦点落到输入框上：只读态下点按的行为各版本不一致，不依赖它
    val touchFocus = remember { FocusRequester() }
    val scope = rememberCoroutineScope()
    return this
        .focusRequester(touchFocus)
        .onFocusChanged { if (!it.isFocused) state.endEdit() }
        .onPreviewKeyEvent { event ->
            if (event.type != KeyEventType.KeyDown || state.editing) {
                false
            } else {
                when (event.key) {
                    Key.DirectionCenter, Key.Enter, Key.NumPadEnter -> {
                        state.beginEdit()
                        true
                    }
                    else -> false
                }
            }
        }
        .pointerInput(state) {
            awaitPointerEventScope {
                while (true) {
                    awaitFirstDown(requireUnconsumed = false)
                    if (!state.editing) {
                        runCatching { touchFocus.requestFocus() }
                        // 第一次只是把 readOnly 置 false：落焦这一帧输入框仍只读，
                        // 等重组把 readOnly 写进去后（下一帧）再拉一次输入法
                        scope.launch {
                            state.beginEdit()
                            withFrameNanos { }
                            state.beginEdit()
                        }
                    }
                }
            }
        }
}

/**
 * 遥控器形态统一输入框（[OutlinedTextField] 版本）：所有电视可见的文本输入都走这里，
 * 页面不用再关心 `readOnly` / OK 进编辑 / BACK 收键盘这些细节。
 *
 * 手机 / 平板（[LocalTvRemoteInput] 为 false）时 `readOnly` 恒为 false，
 * 点进输入框即可输入，行为与直接使用 Material3 输入框完全一致。
 *
 * 页面需要读「是否正在编辑」时，自行 [rememberTvFieldEditState] 并传 [state]。
 */
@Composable
fun TvOutlinedTextField(
    value: String,
    onValueChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    label: @Composable (() -> Unit)? = null,
    placeholder: @Composable (() -> Unit)? = null,
    leadingIcon: @Composable (() -> Unit)? = null,
    trailingIcon: @Composable (() -> Unit)? = null,
    supportingText: @Composable (() -> Unit)? = null,
    isError: Boolean = false,
    keyboardOptions: KeyboardOptions = KeyboardOptions.Default,
    singleLine: Boolean = false,
    maxLines: Int = if (singleLine) 1 else Int.MAX_VALUE,
    minLines: Int = 1,
    shape: Shape = OutlinedTextFieldDefaults.shape,
    colors: TextFieldColors = OutlinedTextFieldDefaults.colors(),
    textStyle: TextStyle = LocalTextStyle.current,
    state: TvFieldEditState = rememberTvFieldEditState(),
) {
    OutlinedTextField(
        value = value,
        onValueChange = onValueChange,
        // 遥控器形态由 state 接管只读，触屏形态 editing 恒为 true（可编辑）
        readOnly = !state.editing,
        modifier = modifier.tvFieldEditKeys(state),
        enabled = enabled,
        label = label,
        placeholder = placeholder,
        leadingIcon = leadingIcon,
        trailingIcon = trailingIcon,
        supportingText = supportingText,
        isError = isError,
        keyboardOptions = keyboardOptions,
        singleLine = singleLine,
        maxLines = maxLines,
        minLines = minLines,
        shape = shape,
        colors = colors,
        textStyle = textStyle
    )
}

/**
 * 遥控器形态统一输入框（[TextField] 填充样式版本）：行为与 [TvOutlinedTextField] 一致，
 * 只换成 APTV 玻璃底上常用的无边框填充样式。
 */
@Composable
fun TvTextField(
    value: String,
    onValueChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    placeholder: @Composable (() -> Unit)? = null,
    leadingIcon: @Composable (() -> Unit)? = null,
    trailingIcon: @Composable (() -> Unit)? = null,
    singleLine: Boolean = false,
    maxLines: Int = if (singleLine) 1 else Int.MAX_VALUE,
    keyboardOptions: KeyboardOptions = KeyboardOptions.Default,
    colors: TextFieldColors = TextFieldDefaults.colors(),
    textStyle: TextStyle = LocalTextStyle.current,
    state: TvFieldEditState = rememberTvFieldEditState(),
) {
    TextField(
        value = value,
        onValueChange = onValueChange,
        readOnly = !state.editing,
        modifier = modifier.tvFieldEditKeys(state),
        enabled = enabled,
        placeholder = placeholder,
        leadingIcon = leadingIcon,
        trailingIcon = trailingIcon,
        keyboardOptions = keyboardOptions,
        singleLine = singleLine,
        maxLines = maxLines,
        colors = colors,
        textStyle = textStyle
    )
}
