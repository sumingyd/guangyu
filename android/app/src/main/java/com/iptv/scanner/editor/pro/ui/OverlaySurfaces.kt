package com.iptv.scanner.editor.pro.ui

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.material3.LocalContentColor
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.iptv.scanner.editor.pro.ui.theme.LocalDarkOverlay
import com.iptv.scanner.editor.pro.ui.theme.LocalGlassDarkOverride
import com.iptv.scanner.editor.pro.ui.theme.isDarkTheme
import kotlinx.coroutines.delay

// =================================================================
// 同窗口浮层（对话框 / 底部弹层）
//
// 背景：Dialog 与 ModalBottomSheet 都是**独立系统窗口**，Haze 只在 API31+ 且同窗口
// 硬件加速时录制背景，所以这些弹层永远采不到背景，只能画静态霜层。
// 这里把它们改成「同一个 Activity 窗口内、叠在内容之上的浮层」：
// - 浮层内容被搬到根布局末尾的宿主里组合，因此一定画在所有面板/底栏之上；
// - 宿主位于 LocalHazeState 与背景内容的同一棵树里，玻璃面板能真正采样背景；
// - 浮层注册时抓取当前 CompositionLocal（密度 / 主题 / 玻璃开关），
//   宿主按抓取值重新提供，保证搬过去之后字号、配色、玻璃参数与原地一致。
//
// 返回键与按键路由：浮层打开时 Activity 把 BACK 交回 Compose 返回链
// （与整页二级页 SettingsFullPageLayer 同一套），方向键/确认键交给 Compose 焦点系统；
// 焦点则靠 OverlayContentGate 把下层内容整体移出焦点搜索，避免遥控器从浮层里
// 几何搜索到被遮住的列表。
// =================================================================

/**
 * 当前打开的浮层层数。
 *
 * Activity 的按键分发不经过 Compose 的 BackHandler，据此：
 * - BACK：交回 onBackPressedDispatcher，让浮层逐个关闭，而不是直接弹退出确认；
 * - 方向键/确认键：交给 Compose 焦点系统，而不是被全局换台/快进吃掉。
 *
 * 与 [com.iptv.scanner.editor.pro.ui.SettingsFullPageLayer] 同一职责，只按层数计数，不含界面逻辑。
 */
internal object OverlayLayerDepth {
    private val depth = java.util.concurrent.atomic.AtomicInteger(0)

    val isOpen: Boolean get() = depth.get() > 0

    internal fun enter() {
        depth.incrementAndGet()
    }

    internal fun exit() {
        depth.updateAndGet { if (it > 0) it - 1 else 0 }
    }
}

/**
 * 浮层内容是「搬」到宿主位置组合的，CompositionLocal 不会跟着搬，必须显式抓取。
 *
 * 只抓真正影响观感的几项：密度（TV/横屏 dpiScale、竖屏原值）、配色、
 * 玻璃开关与画布模式（决定染色轻重）、暗色覆盖层与玻璃主题强覆盖。
 */
@Immutable
internal class OverlayScope(
    val density: Density,
    val colorScheme: androidx.compose.material3.ColorScheme,
    val contentColor: Color,
    val liquidGlass: Boolean,
    val glassOnCanvas: Boolean,
    val aptvStyle: Boolean,
    val darkOverlay: Boolean,
    val glassDarkOverride: Boolean?
)

@Composable
internal fun rememberOverlayScope(): OverlayScope {
    val density = LocalDensity.current
    val colorScheme = MaterialTheme.colorScheme
    val contentColor = LocalContentColor.current
    val liquidGlass = LocalLiquidGlass.current
    val glassOnCanvas = com.iptv.scanner.editor.pro.ui.theme.LocalGlassOnCanvas.current
    val aptvStyle = LocalAptvStyle.current
    val darkOverlay = LocalDarkOverlay.current
    val glassDarkOverride = LocalGlassDarkOverride.current
    return remember(
        density, colorScheme, contentColor, liquidGlass,
        glassOnCanvas, aptvStyle, darkOverlay, glassDarkOverride
    ) {
        OverlayScope(
            density = density,
            colorScheme = colorScheme,
            contentColor = contentColor,
            liquidGlass = liquidGlass,
            glassOnCanvas = glassOnCanvas,
            aptvStyle = aptvStyle,
            darkOverlay = darkOverlay,
            glassDarkOverride = glassDarkOverride
        )
    }
}

/** 浮层进场/退场形态：居中卡片用缩放淡入，底部弹层用纵向滑入。 */
internal enum class OverlayAnimation { Card, Sheet }

/** 一个浮层的配置 + 内容（内容每次重组都会被替换成最新闭包）。 */
@Immutable
internal class OverlayLayerSpec(
    val animation: OverlayAnimation,
    val scrimAlpha: Float,
    val dismissOnBack: Boolean,
    val dismissOnClickOutside: Boolean,
    val onDismiss: () -> Unit,
    val content: @Composable () -> Unit
)

@Stable
internal class OverlayLayerEntry {
    var scope by mutableStateOf<OverlayScope?>(null)
    var spec by mutableStateOf<OverlayLayerSpec?>(null)
    /** 宿主自己发起的关闭（BACK / 点遮罩）先播退场动画再真正关闭 */
    var requestDismiss: () -> Unit = {}
    val id = Any()
}

/**
 * 浮层宿主控制器：由根布局持有一份，浮层调用点通过 [LocalOverlayLayer] 拿到它注册。
 * 同一时刻可以有多层（弹层里再开确认框），后注册的在上。
 */
@Stable
internal class OverlayLayerController {
    internal val layers = mutableStateListOf<OverlayLayerEntry>()

    internal fun attach(entry: OverlayLayerEntry) {
        if (layers.none { it === entry }) layers.add(entry)
        OverlayLayerDepth.enter()
    }

    internal fun detach(entry: OverlayLayerEntry) {
        if (layers.remove(entry)) OverlayLayerDepth.exit()
    }

    /** 当前是否有浮层：焦点闸门用（可被 Compose 观察） */
    val isOpen: Boolean get() = layers.isNotEmpty()
}

@Composable
internal fun rememberOverlayLayerController(): OverlayLayerController = remember { OverlayLayerController() }

internal val LocalOverlayLayer = compositionLocalOf<OverlayLayerController?> { null }

/**
 * 浮层内容是否位于「同窗口浮层」里。
 *
 * 玻璃面板据此决定 staticGlass：宿主内可以采样背景（false），
 * 退回平台 Dialog 时仍是独立窗口（true，否则会去采另一个窗口的图层）。
 */
internal val LocalOverlayInWindow = staticCompositionLocalOf { false }

// -----------------------------------------------------------------
// 宿主
// -----------------------------------------------------------------

/**
 * 浮层宿主：放在播放页根布局的最后一层（面板、底栏、OSD 之后）。
 *
 * - 没浮层时不组合任何东西，也不占帧；
 * - BACK 兜底关最上面一层；内容里自己的 BackHandler（例如退出确认的「再按一次退出」）
 *   注册更晚、优先级更高，与它们各自为独立窗口时的行为保持一致；
 * - 内容按注册时抓取的那套 CompositionLocal 重新提供，观感与原地一致。
 */
@Composable
internal fun OverlayLayerHost(
    controller: OverlayLayerController,
    modifier: Modifier = Modifier
) {
    if (controller.layers.isEmpty()) return
    Box(modifier = modifier.fillMaxSize()) {
        // 先注册 BACK 兜底：内容里的 BackHandler 注册更晚，会先拿到返回键
        BackHandler {
            val top = controller.layers.lastOrNull() ?: return@BackHandler
            if (top.spec?.dismissOnBack == true) top.requestDismiss()
        }
        controller.layers.forEach { entry ->
            key(entry.id) { OverlayLayerView(entry) }
        }
    }
}

@Composable
private fun OverlayLayerView(entry: OverlayLayerEntry) {
    val scope = entry.scope ?: return
    val spec = entry.spec ?: return
    var visible by remember { mutableStateOf(false) }
    var closing by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { visible = true }
    // 宿主发起的关闭（BACK / 点遮罩）：先播退场动画再真正摘掉这一层
    SideEffect {
        entry.requestDismiss = {
            if (!closing) closing = true
        }
    }
    LaunchedEffect(closing) {
        if (closing) {
            delay(180)
            spec.onDismiss()
        }
    }
    val enter = when (spec.animation) {
        OverlayAnimation.Card -> fadeIn(tween(120)) + scaleIn(tween(160), initialScale = 0.94f)
        OverlayAnimation.Sheet -> slideInVertically(tween(240)) { it }
    }
    val exit = when (spec.animation) {
        OverlayAnimation.Card -> fadeOut(tween(160)) + scaleOut(tween(160), targetScale = 0.96f)
        OverlayAnimation.Sheet -> slideOutVertically(tween(200)) { it }
    }
    AnimatedVisibility(
        visible = visible && !closing,
        enter = enter,
        exit = exit,
        modifier = Modifier.fillMaxSize()
    ) {
        // 遮罩：有 scrim 才能把底层内容压下去；点遮罩是否关闭由调用点决定。
        // 用 pointerInput 而不是 clickable —— clickable 在遥控器模式下是可聚焦节点，
        // 焦点会先落到整屏遮罩上，第一下 OK 就成了空点。
        val scrim = Color.Black.copy(alpha = spec.scrimAlpha)
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(scrim)
                .pointerInput(spec.dismissOnClickOutside) {
                    detectTapGestures {
                        if (spec.dismissOnClickOutside) entry.requestDismiss()
                    }
                }
        ) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .systemBarsPadding()
                    .imePadding(),
                contentAlignment = when (spec.animation) {
                    OverlayAnimation.Card -> Alignment.Center
                    OverlayAnimation.Sheet -> Alignment.BottomCenter
                }
            ) {
                // 内容留在遮罩的点击区之内：点内容不会冒泡成「点外部关闭」
                Box(
                    modifier = Modifier
                        .then(
                            if (spec.animation == OverlayAnimation.Sheet) Modifier.fillMaxWidth()
                            else Modifier
                        )
                        .pointerInput(Unit) { detectTapGestures { } }
                        // focusGroup：与各面板同一处理，方向键导航尽量留在浮层内部
                        .focusGroup()
                ) {
                    CompositionLocalProvider(
                        LocalDensity provides scope.density,
                        LocalContentColor provides scope.contentColor,
                        LocalLiquidGlass provides scope.liquidGlass,
                        com.iptv.scanner.editor.pro.ui.theme.LocalGlassOnCanvas provides scope.glassOnCanvas,
                        LocalAptvStyle provides scope.aptvStyle,
                        LocalDarkOverlay provides scope.darkOverlay,
                        LocalGlassDarkOverride provides scope.glassDarkOverride,
                        LocalOverlayInWindow provides true
                    ) {
                        MaterialTheme(colorScheme = scope.colorScheme) { spec.content() }
                    }
                }
            }
        }
    }
}

/** 浮层注册：把内容交给宿主组合，自己只留一个副作用登记与注销。 */
@Composable
private fun OverlayLayerSlot(
    controller: OverlayLayerController,
    animation: OverlayAnimation,
    scrimAlpha: Float,
    dismissOnBack: Boolean,
    dismissOnClickOutside: Boolean,
    onDismiss: () -> Unit,
    content: @Composable () -> Unit
) {
    val scope = rememberOverlayScope()
    val entry = remember { OverlayLayerEntry() }
    SideEffect {
        entry.scope = scope
        entry.spec = OverlayLayerSpec(
            animation = animation,
            scrimAlpha = scrimAlpha,
            dismissOnBack = dismissOnBack,
            dismissOnClickOutside = dismissOnClickOutside,
            onDismiss = onDismiss,
            content = content
        )
    }
    DisposableEffect(entry) {
        controller.attach(entry)
        onDispose {
            controller.detach(entry)
            entry.requestDismiss = {}
        }
    }
}

// -----------------------------------------------------------------
// 遮罩浓度：与改造前各弹层保持一致（浅色底更亮，用更淡的遮罩）
// -----------------------------------------------------------------

/** 居中对话框遮罩 */
@Composable
internal fun overlayDialogScrimAlpha(): Float = if (isDarkTheme()) 0.62f else 0.42f

/** 底部弹层遮罩 */
@Composable
internal fun overlaySheetScrimAlpha(): Float = if (isDarkTheme()) 0.55f else 0.40f

// -----------------------------------------------------------------
// 调用点入口
// -----------------------------------------------------------------

/**
 * 同窗口对话框（替代 `Dialog { }`）。
 *
 * 有宿主时在窗内以浮层渲染：遮罩 + 居中卡片 + 点外部关闭 + BACK 关闭；
 * 宿主不存在（PiP / 启动屏等没有根 chrome 的阶段）时退回平台 Dialog，
 * 观感与改造前完全一致。
 *
 * @param cardModifier 卡片自身的尺寸约束（与原 Dialog 内容上的 modifier 对应）
 */
@Composable
internal fun GlassDialog(
    onDismiss: () -> Unit,
    dismissOnBack: Boolean = true,
    dismissOnClickOutside: Boolean = true,
    cardModifier: Modifier = Modifier,
    platformDefaultWidth: Boolean = false,
    content: @Composable () -> Unit
) {
    val host = LocalOverlayLayer.current
    if (host == null) {
        Dialog(
            onDismissRequest = onDismiss,
            properties = DialogProperties(
                usePlatformDefaultWidth = platformDefaultWidth,
                dismissOnBackPress = dismissOnBack,
                dismissOnClickOutside = dismissOnClickOutside
            )
        ) {
            content()
        }
        return
    }
    val scrim = overlayDialogScrimAlpha()
    OverlayLayerSlot(
        controller = host,
        animation = OverlayAnimation.Card,
        scrimAlpha = scrim,
        dismissOnBack = dismissOnBack,
        dismissOnClickOutside = dismissOnClickOutside,
        onDismiss = onDismiss
    ) {
        Box(modifier = cardModifier) {
            content()
        }
    }
}

/**
 * 同窗口底部弹层（替代 `ModalBottomSheet { }`）。
 *
 * 有宿主时从底部滑入、点遮罩或 BACK 关闭；宿主不存在时退回原 ModalBottomSheet。
 * 内容自身负责卡片外观（玻璃 + 圆角），这里只提供位置与遮罩。
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun GlassBottomSheet(
    onDismissRequest: () -> Unit,
    content: @Composable () -> Unit
) {
    val host = LocalOverlayLayer.current
    if (host == null) {
        ModalBottomSheet(
            onDismissRequest = onDismissRequest,
            sheetState = rememberModalBottomSheetState(),
            containerColor = Color.Transparent
        ) {
            content()
        }
        return
    }
    val scrim = overlaySheetScrimAlpha()
    OverlayLayerSlot(
        controller = host,
        animation = OverlayAnimation.Sheet,
        scrimAlpha = scrim,
        dismissOnBack = true,
        dismissOnClickOutside = true,
        onDismiss = onDismissRequest
    ) {
        Box(modifier = Modifier.fillMaxWidth()) { content() }
    }
}

/**
 * 浮层焦点闸门：浮层打开时把下层内容整体移出焦点搜索。
 *
 * 不这么做的话，遥控器方向键会从浮层里按几何位置搜到被遮罩盖住的列表/按钮，
 * 焦点框直接出现在浮层背后，OK 还会真的触发下层动作。
 *
 * focusProperties 的 lambda 会被强跳过模式记忆化，必须按开关重建 modifier，
 * 否则 canFocus 会缓存住首次求值结果（与 LandscapeSplitLayout 的焦点隔离同一处理）。
 */
@Composable
internal fun OverlayContentGate(
    overlayOpen: Boolean,
    modifier: Modifier = Modifier,
    content: @Composable BoxScope.() -> Unit
) {
    val gate = remember(overlayOpen) {
        Modifier.focusProperties { canFocus = !overlayOpen }
    }
    Box(modifier = modifier.fillMaxSize().then(gate), content = content)
}

/**
 * 同窗口确认弹窗：Material3 `AlertDialog` 的玻璃版替换（同样的槽位与文案排版）。
 *
 * 改动前这些弹窗是独立窗口，只能画静态霜层；现在落在窗内浮层里，
 * 卡片换成 [com.iptv.scanner.editor.pro.ui.theme.GlassDialogCard]，玻璃会采样背景。
 * 标题/正文的字号沿用 Material3 的槽位默认值（headlineSmall / bodyMedium），
 * 调用点自己写了样式的仍以调用点为准，观感与改造前一致。
 */
@Composable
internal fun GlassAlertDialog(
    onDismissRequest: () -> Unit,
    confirmButton: @Composable () -> Unit,
    modifier: Modifier = Modifier,
    dismissButton: (@Composable () -> Unit)? = null,
    title: (@Composable () -> Unit)? = null,
    text: (@Composable () -> Unit)? = null,
    dismissOnBack: Boolean = true,
    dismissOnClickOutside: Boolean = true
) {
    GlassDialog(
        onDismiss = onDismissRequest,
        dismissOnBack = dismissOnBack,
        dismissOnClickOutside = dismissOnClickOutside,
        // 与 Material3 AlertDialog 的系统窗口宽度一致（退回平台窗口时观感不变）
        platformDefaultWidth = true,
        cardModifier = modifier.padding(horizontal = 24.dp).widthIn(min = 280.dp, max = 560.dp)
    ) {
        com.iptv.scanner.editor.pro.ui.theme.GlassDialogCard(
            cornerRadius = 24.dp,
            contentPadding = PaddingValues(24.dp),
            modifier = Modifier.fillMaxWidth()
        ) {
            androidx.compose.runtime.CompositionLocalProvider(
                LocalContentColor provides MaterialTheme.colorScheme.onSurface
            ) {
                if (title != null) {
                    androidx.compose.material3.ProvideTextStyle(
                        MaterialTheme.typography.headlineSmall
                    ) { title() }
                }
                if (text != null) {
                    if (title != null) Spacer(Modifier.height(16.dp))
                    androidx.compose.material3.ProvideTextStyle(
                        MaterialTheme.typography.bodyMedium
                    ) { text() }
                }
                Spacer(Modifier.height(24.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.End,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    dismissButton?.invoke()
                    if (dismissButton != null) Spacer(Modifier.width(8.dp))
                    confirmButton()
                }
            }
        }
    }
}

