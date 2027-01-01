package com.iptv.scanner.editor.pro.ui

import android.app.Activity
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.core.tween
import androidx.compose.runtime.DisposableEffect

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons

import androidx.compose.material.icons.filled.Stop
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material.icons.filled.FullscreenExit
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Public
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.automirrored.filled.Backspace
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.produceState
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.blur
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PointMode
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.foundation.gestures.detectTapGestures

import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import coil.compose.AsyncImage
import com.iptv.scanner.editor.pro.MainActivityCompose
import com.iptv.scanner.editor.pro.data.IptvChannel
import com.iptv.scanner.editor.pro.data.IptvEpgProgram
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.player.PlayMode
import com.iptv.scanner.editor.pro.player.probe.resolutionBadgeLabel
import com.iptv.scanner.editor.pro.player.PlaybackState
import com.iptv.scanner.editor.pro.player.ProgressHelper
import com.iptv.scanner.editor.pro.ui.theme.rememberPlayerOverlayColors
import com.iptv.scanner.editor.pro.ui.theme.PlayerOverlayColors
import com.iptv.scanner.editor.pro.ui.theme.GlassPanel
import com.iptv.scanner.editor.pro.ui.theme.GlassTuning
import com.iptv.scanner.editor.pro.ui.theme.isDarkTheme
import com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported
import com.iptv.scanner.editor.pro.ui.theme.staticGlass
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import com.iptv.scanner.editor.pro.ui.tv.SafeInitialFocus
import com.iptv.scanner.editor.pro.ui.tv.TvZeroChannel
import com.iptv.scanner.editor.pro.ui.tv.TvZeroChannelInput
import com.iptv.scanner.editor.pro.ui.tv.openTvSettings
import kotlinx.coroutines.delay
import kotlin.math.abs
import kotlin.math.max

/**
 * 根据点击位置计算多画面视口索引。
 * DUAL: 左=0, 右=1
 * QUAD: 左上=0, 右上=1, 左下=2, 右下=3
 * NINE: 3x3网格, 左上=0, ... 右下=8
 */
private fun computeViewportIndex(
    x: Float, y: Float, w: Float, h: Float, layout: MultiViewLayout
): Int {
    if (w <= 0 || h <= 0) return -1
    return when (layout) {
        MultiViewLayout.DUAL -> if (x < w / 2f) 0 else 1
        MultiViewLayout.QUAD -> {
            val col = if (x < w / 2f) 0 else 1
            val row = if (y < h / 2f) 0 else 1
            row * 2 + col
        }
        MultiViewLayout.NINE -> {
            val col = (x / (w / 3f)).toInt().coerceIn(0, 2)
            val row = (y / (h / 3f)).toInt().coerceIn(0, 2)
            row * 3 + col
        }
        MultiViewLayout.SINGLE -> 0
    }
}

// 覆盖层控件底色/分隔：随主题（深色白 10%，浅色黑 8%），
// 不能再写死白色半透明——浅色主题下白底白字会不可见
private val ICON_BG: Color @Composable get() = tvPalette.borderSubtle
private val TIME_BG: Color @Composable get() = tvPalette.borderSubtle
/** 底栏可读性底色：玻璃霜层上垫深色底 */
// 底栏不再叠加实底 scrim：深色可读性由玻璃材质 overlayDark 暗玻璃霜层提供
/** 行间分隔条颜色 */
private val TV_ROW_DIVIDER: Color @Composable get() = tvPalette.borderSubtle

@Composable
fun TvPlayerLayout(
    viewModel: AppViewModel,
    videoSlot: @Composable () -> Unit,
    homeOverlay: Boolean = false
) {
    val oc = rememberPlayerOverlayColors()

    // 横屏分屏（TvSplitScreen）由播放页按方向/模式选择，这里只负责全屏 chrome。
    // 视频本体由播放页根层的唯一宿主渲染：普通全屏传一个铺满整屏的 VideoSlot，
    // 多画面模式传 MultiViewOverlay（主画面占位 + 副画面网格）。
    // 原来那套「movableContent 跨布局两帧迁移 + playerPlacedState」已随旧结构删除。

    // ---- 以下为传统全屏布局（保持不变） ----
    val sidebarVisible by viewModel.landscapeSidebarVisible.collectAsState()
    val uiMode by viewModel.uiMode.collectAsState()
    // TV 模式底栏只做信息展示：不放控制按钮，也不参与焦点遍历
    val barReadOnly = uiMode.isTV
    val controlsVisible by viewModel.controlsVisible.collectAsState()
    val tvProgressOnly by viewModel.tvProgressOnly.collectAsState()
    val controlsPinned by viewModel.controlsPinned.collectAsState()
    val displayInfo by viewModel.channelDisplayInfo.collectAsState()
    val paused by viewModel.mpv.paused.collectAsState()
    val fileLoaded by viewModel.mpv.fileLoaded.collectAsState()
    val videoWidth by viewModel.mpv.videoWidth.collectAsState()
    val videoHeight by viewModel.mpv.videoHeight.collectAsState()
    val showExitCatchup by viewModel.showExitCatchup.collectAsState()
    val playbackState by viewModel.playbackState.collectAsState()
    val currentEpg by viewModel.currentEpg.collectAsState()
    val channelNumberInput by viewModel.channelNumberInput.collectAsState()
    val channelNumDisplay by viewModel.channelNumDisplay.collectAsState()
    val osdShowTime by viewModel.osdShowTime.collectAsState()
    val osdShowNetSpeed by viewModel.osdShowNetSpeed.collectAsState()
    // 面板是否打开：用于底栏焦点归还（面板关闭时重新把焦点落回底栏，见 TvBottomBar 的 grabFocus）
    val anyPanelOpen by viewModel.anyPanelOpenFlow.collectAsState()

    // 零频道判定：状态收集进来后交给 TvZeroChannel 算，判据与按键路由（isZeroChannelState）同源。
    // zeroChannels 决定引导卡片；emptyChromeHidden 额外覆盖「启动还没拿到任何频道」的那段时间——
    // 这段时间底栏/时间组若先组合出来，会在启动瞬间闪一下再随自动隐藏收起。
    val iptvStatusHint by viewModel.iptvStatus.collectAsState()
    val allChannels by viewModel.channels.collectAsState()
    val zeroChannelInput = TvZeroChannelInput(
        statusKnown = iptvStatusHint != null,
        inited = iptvStatusHint?.inited == true,
        sourceLoading = iptvStatusHint?.sourceLoading == true,
        channelsTotal = iptvStatusHint?.channelsTotal ?: 0,
        loadedChannels = allChannels.size
    )
    val zeroChannels = TvZeroChannel.shouldShowGuide(zeroChannelInput)
    val emptyChromeHidden = TvZeroChannel.shouldHidePlayerChrome(zeroChannelInput)

    val currentProgram = remember(currentEpg) {
        ProgressHelper.findCurrentProgram(currentEpg, System.currentTimeMillis())
    }

    // 零频道空态（含启动尚未拿到任何频道的那段时间）上层只留引导卡片：
    // 底栏 / 时间 / 网速这些玩家 chrome 一律不组合。底栏原先是「启动即 controlsVisible=true，
    // 4 秒后自动隐藏」，空态下会先闪出来一条再消失，这正是空态里看到底栏的来源。
    val showOverlays by derivedStateOf {
        !emptyChromeHidden && (sidebarVisible || controlsVisible || controlsPinned)
    }
    val multiViewState by viewModel.multiViewState.collectAsState()
    val multiViewStateUpdated = rememberUpdatedState(multiViewState)

    // 横屏全屏：隐藏系统状态栏和导航栏（滑动可临时唤出）；首页覆盖时保持可见
    val context = LocalContext.current
    val bottomBarStyle by viewModel.bottomBarStyle.collectAsState()
    // 弹窗实时预览样式：非 null 时底栏按预览样式渲染（BACK 未确定则恢复已确定样式）
    val stylePreview by viewModel.stylePreview.collectAsState()
    // 样式弹窗打开期间底栏不抢焦点：预览底栏的 requestFocus 会夺走菜单面板焦点，
    // 导致弹窗 onPreviewKeyEvent 的 DOWN/UP/OK 路由失效
    val stylePickerOpen by viewModel.stylePickerOpen.collectAsState()
    DisposableEffect(homeOverlay) {
        val activity = context as? Activity
        val main = activity as? MainActivityCompose
        val applyBars: (Boolean) -> Unit = { visible ->
            if (main != null) {
                // 统一收口到 Activity：退出 PiP / 回前台时由它按最近一次请求重放，
                // 避免这里只在 homeOverlay 变化时执行、状态栏被系统重新显示后回不来
                main.applySystemBarsVisible(visible)
            } else {
                val window = activity?.window
                val controller = window?.let {
                    androidx.core.view.WindowCompat.getInsetsController(it, it.decorView)
                }
                controller?.systemBarsBehavior =
                    androidx.core.view.WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                if (visible) {
                    controller?.show(androidx.core.view.WindowInsetsCompat.Type.systemBars())
                } else {
                    controller?.hide(androidx.core.view.WindowInsetsCompat.Type.systemBars())
                }
            }
        }
        applyBars(homeOverlay)
        onDispose { applyBars(true) }
    }

    // DPI自适应缩放：以TV横屏720dp高度为基准，手机横屏高度不足时缩小UI。
    // 下限 0.55→0.70：0.55 时 Material 48dp 最小触控目标实际仅 ~26dp、
    // 28dp 图标按钮 ~15dp，触控体验不可用；0.70 下视频区缩小有限但
    // 触控目标恢复到可点范围（TV 端 screenHeightDp≥720 不受影响）。
    val configuration = LocalConfiguration.current
    val origDensity = LocalDensity.current
    val dpiScale = (configuration.screenHeightDp / 720f).coerceIn(0.70f, 1f)
    val scaledDensity = Density(origDensity.density * dpiScale, origDensity.fontScale)

    Box(modifier = Modifier.fillMaxSize()) {
        // 视频占位：真正固定在根层、贯穿旋转的 SurfaceView 在 MainPlayerScreen 里，
        // 这里只标出「视频铺满整屏」。占位是纯布局节点，待机态不会在视频上方留下覆盖层，
        // 不会把 SurfaceView 挤出 hardware overlay / direct scan-out。
        videoSlot()

        // 触控分区由 Activity dispatchTouchEvent 处理（Compose 无法拦截 AndroidView 触控）
        // 多画面模式下 dispatchTouchEvent 跳过分区toggle，触控直接传递给 MultiViewOverlay

        CompositionLocalProvider(LocalDensity provides scaledDensity) {
        // 侧边栏风格：右上角时间组（仅控制层可见时组合，待机态不留任何覆盖）
        if (showOverlays && (osdShowTime || channelNumberInput.isNotEmpty() || channelNumDisplay.isNotEmpty())) {
            TvTimeGroup(
                modifier = Modifier.align(Alignment.TopEnd),
                channelNumberInput = channelNumberInput,
                channelNumDisplay = channelNumDisplay
            )
        }

        // 侧边栏风格：右下角网速显示（同样只在控制层可见时组合）
        if (showOverlays && fileLoaded && !sidebarVisible && osdShowNetSpeed) {
            TvNetSpeed(
                modifier = Modifier.align(Alignment.BottomEnd),
                mpv = viewModel.mpv
            )
        }


        AnimatedVisibility(
            visible = sidebarVisible,
            enter = slideInHorizontally(initialOffsetX = { -it / 2 }, animationSpec = tween(150)),
            exit = slideOutHorizontally(targetOffsetX = { -it / 2 }, animationSpec = tween(120)),
            modifier = Modifier.align(Alignment.CenterStart)
        ) {
            val isAndroid12Plus = android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S
            // 底栏与侧边栏互斥显示（showOverlays && !sidebarVisible），无需预留底栏高度，
            // 侧边栏直接贴到屏幕底部，避免底部空出一大块
            Box(
                modifier = Modifier
                    .fillMaxHeight()
                    .fillMaxWidth(0.82f)
                    // 状态栏万一被系统唤出（滑入/退出 PiP 瞬间），顶部按钮随之下移，不被遮挡
                    .statusBarsPadding()
                    .padding(start = 16.dp, top = 10.dp, bottom = 10.dp)
            ) {
                TvUnifiedPanel(viewModel = viewModel)
            }
        }

        // 大屏（车机/电视）视距远、屏幕高：底栏整体再缩，配合样式内的内边距压缩，
        // 把底栏高度从约 66dp 降到约 52dp，减少对画面的遮挡。手机横屏高度不足 700dp，不额外缩放。
        // 第 21 条：缩放基准改为播放视口（整屏去掉系统栏后的可视区），
        // 不再只看屏幕高度；上限仍是 0.9，保持电视上的现有观感。
        val viewportScale = if (configuration.screenHeightDp >= 700) {
            playbackViewportScale(
                configuration.screenWidthDp.toFloat(),
                configuration.screenHeightDp.toFloat()
            ).coerceAtMost(0.9f)
        } else 1f
        val barDensity = if (abs(viewportScale - 1f) > 0.02f) {
            Density(scaledDensity.density * viewportScale, scaledDensity.fontScale)
        } else scaledDensity
        // 底栏只在可见时组合（不可见时不组合内容、不占合成层），待机态播放器上方不留覆盖
        AnimatedVisibility(
            visible = showOverlays && !sidebarVisible,
            enter = fadeIn(),
            exit = fadeOut(),
            modifier = Modifier.align(Alignment.BottomCenter)
        ) {
        Box(
            modifier = Modifier
                .width(820.dp)
                // 只取导航栏的「下 + 左右」内边距：
                // 部分车机 ROM 把顶部系统条也上报为 navigationBars，整组 navigationBarsPadding()
                // 会在底栏容器顶部加出 40~50dp 的空白，表现为「底栏内容整体被压到下方、
                // 上面空一条」。全屏播放页系统栏已隐藏，顶部不需要任何让位。
                .windowInsetsPadding(
                    WindowInsets.navigationBars.only(
                        WindowInsetsSides.Bottom + WindowInsetsSides.Horizontal
                    )
                )
                // 上下对称外边距：底栏贴屏幕底边，顶部不再额外留白
                .padding(vertical = 4.dp)
        ) {
            CompositionLocalProvider(LocalDensity provides barDensity) {
                TvBottomBar(
                    viewModel = viewModel,
                    displayInfo = displayInfo,
                    paused = paused,
                    fileLoaded = fileLoaded,
                    videoWidth = videoWidth,
                    videoHeight = videoHeight,
                    showExitCatchup = showExitCatchup,
                    playbackMode = playbackState.mode,
                    currentProgram = currentProgram,
                    epgList = currentEpg,
                    style = stylePreview ?: bottomBarStyle,
                    readOnly = barReadOnly,
                    grabFocus = !barReadOnly && stylePreview == null && !stylePickerOpen && !anyPanelOpen && !tvProgressOnly,
                    progressOnly = tvProgressOnly && stylePreview == null && !stylePickerOpen && !anyPanelOpen
                )
            }
            }
        }

        // 零频道首启引导：无频道且无面板打开时，用可聚焦的入口卡片组替代原来那行小字。
        // 遥控器方向键在卡片间移动、OK 触发对应入口（焦点由 TvEmptyGuide 内部请求）。
        if (zeroChannels && !anyPanelOpen) {
            TvEmptyGuide(viewModel = viewModel, modifier = Modifier.fillMaxSize())
        } else if (!zeroChannels && allChannels.isNotEmpty() && displayInfo.idx < 0 && !anyPanelOpen) {
            // 有频道但未选台（例如停止播放后回到播放页）：否则只剩黑底与时钟，
            // 用户会误以为应用卡死；给出手动入口说明，OK/左键可直接呼出频道列表
            Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                OsdView(
                    title = "未选择频道",
                    subtitle = "按 OK 打开频道列表",
                    extra = "",
                    modifier = Modifier
                )
            }
        }
        } // CompositionLocalProvider
    }
}

/**
 * 引导页返焦的重试节奏：电视上单帧可能几百毫秒（主线程常被解码/换台占住），
 * 留够两帧余量，遮挡层退场的同一帧清焦点也不会把这一次返焦一起吃掉。
 */
private const val GUIDE_FOCUS_RETURN_ATTEMPTS = 6
private const val GUIDE_FOCUS_RETURN_DELAY_MS = 150L

/**
 * 电视端零频道首启引导。
 *
 * 原来这里只有一行「还没有频道 / 按 OK 添加订阅源」，整屏黑基本没法用；
 * 现在摆成玻璃卡 + 两列入口（添加订阅源 / 导入播放列表 / 打开本地文件夹 /
 * 播放本地音乐 / 打开本地视频），全部落到应用里已有的入口，
 * 遥控器方向键在卡片间移动、OK 直接触发。字号与卡片按电视视距放大。
 *
 * 电视没有底部 tab，零频道时进不到设置页：这里额外补一张次级「设置」卡片，
 * 复用主菜单（MENU 键同一个 toggleMenuPanel）作为设置入口，不与「添加订阅源」抢主位。
 */
@Composable
private fun TvEmptyGuide(viewModel: AppViewModel, modifier: Modifier = Modifier) {
    val actions = rememberEmptyGuideActions(
        viewModel,
        includeSubscribe = true,
        includeSettings = true
    )
    val firstFocus = remember { FocusRequester() }
    // 引导页（入口宫格 + 设置直达胶囊）当前是否还有焦点：遥控器方向键能不能在卡片间走，
    // 全看这一份状态。
    var guideFocused by remember { mutableStateOf(false) }
    val screenSaverVisible by viewModel.screenSaverVisible.collectAsState()
    val panelOpen by viewModel.anyPanelOpenFlow.collectAsState()
    // 闸门判的是「引导页现在是不是最上面的可交互层」，而不是「某几种遮挡在不在场」。
    // 屏保与面板之外还有两类会压住引导页、退场时却不动面板布尔：
    // - 整页二级页 / 推入页（SettingsFullPage、SettingsPageHost，按 HomePageLayer 计数）：
    //   从引导页进设置、外观之后打开的那些页面属于这一层，关掉时只减自己的层数，
    //   面板若先关、页面后撤，闸门就整段时间看不到它，退场也不会有任何重新返焦；
    // - 同窗口浮层（对话框 / 底部弹层）：在场时 OverlayContentGate 会把整棵 chrome 的
    //   canFocus 关掉，这期间发出的焦点请求一律落空。
    // 两类读进来之后，「遮挡层全部退场」这件事本身就会翻转这个状态，返焦跟着它走，
    // 不必再给每个具体的遮挡来源各打一次补丁。
    val overlayLayers = LocalOverlayLayer.current
    val blocked by remember(overlayLayers) {
        derivedStateOf {
            screenSaverVisible || panelOpen || HomePageLayer.isOpen || overlayLayers?.isOpen == true
        }
    }
    // 引导页重新成为可交互层（进场、遮挡层全部退场）就把落点还给首张入口卡；
    // 焦点已经在引导页上时立刻返回，不打断用户正在移动的焦点。
    // 只请求一次靠不住：遮挡层退场与引导页重新组合可能落在同一帧，退场那一层持有的焦点
    // 在焦点变更阶段被清掉，会把这一下请求一起吞掉；requestFocus() 又没有返回值，
    // 拦不住也没法判断这一次到底成没成。所以按帧复查 guideFocused，没拿到就再来一次。
    LaunchedEffect(blocked, guideFocused, actions.size) {
        if (blocked || guideFocused || actions.isEmpty()) return@LaunchedEffect
        TraceLog.event(
            "guide",
            "引导页返焦 panel=$panelOpen ss=$screenSaverVisible " +
                "page=${HomePageLayer.isOpen} overlay=${overlayLayers?.isOpen == true}"
        )
        var attempt = 0
        while (attempt < GUIDE_FOCUS_RETURN_ATTEMPTS && !blocked && !guideFocused) {
            if (attempt > 0) delay(GUIDE_FOCUS_RETURN_DELAY_MS)
            attempt++
            runCatching { firstFocus.requestFocus() }
        }
        if (!guideFocused) {
            TraceLog.warn(
                "guide",
                "引导页返焦失败 attempts=$attempt " +
                    "page=${HomePageLayer.isOpen} overlay=${overlayLayers?.isOpen == true}"
            )
        }
    }
    BoxWithConstraints(
        modifier = modifier.onFocusChanged { guideFocused = it.hasFocus },
        contentAlignment = Alignment.Center
    ) {
        // 居中的正常尺寸卡片：宽度按屏幕比例收窄（带上下限），高度也给上限。
        // 十尺视距下字号要读得清，但不能像之前那样几乎占满整屏 —— 四边留出明显空白，
        // 矮屏（手机横屏）放不下时卡内自己滚动，不会把最后几行入口裁掉。
        val cardWidth = (maxWidth * 0.5f).coerceIn(360.dp, 620.dp)
        val cardMaxHeight = maxHeight * 0.86f
        // 卡片够宽时排三列：八个入口从五行压到三行，整张卡矮一截，
        // 上下能留出明显空白；窄屏（手机横屏）仍按两列，字号不变不挤字
        val columns = if (cardWidth >= 560.dp) 3 else 2
        // 引导卡本体与里面的入口卡一起走全应用玻璃：同一份材质、同一组「玻璃效果」参数，
        // 避免出现「外层实底、内层玻璃」的两套观感。关闭或 API29 以下回落原来的半透实底。
        val shape = RoundedCornerShape(20.dp)
        val glass = LocalLiquidGlass.current && isLiquidGlassSupported()
        // 衬底参数在这里取一次：主题明暗与「整体透明度」淡出系数都不随每帧重算。
        val substrateDark = isDarkTheme()
        val substrateFade = GlassTuning.params(substrateDark).fadeScale
        Box(modifier = Modifier.width(cardWidth)) {
            // 衬底先画、卡片玻璃后画：衬底是「卡片自己的底」，玻璃仍压在它上面。
            // 严格裁在卡片圆角以内（不放卡片外缘、更不铺到视频区），只在卡内提供明暗过渡。
            if (glass) {
                Box(
                    modifier = Modifier
                        .matchParentSize()
                        .clip(shape)
                        .drawBehind { drawTvGuideSubstrate(substrateDark, substrateFade) }
                )
            }
            Box(
                modifier = Modifier.then(
                    if (glass) {
                        Modifier.staticGlass(shape)
                    } else {
                        Modifier
                            .clip(shape)
                            .background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.18f))
                            .border(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.22f), shape)
                    }
                )
            ) {
                Column(
                    modifier = Modifier
                        .heightIn(max = cardMaxHeight)
                        .verticalScroll(rememberScrollState())
                        .padding(horizontal = 22.dp, vertical = 18.dp),
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Text(
                        text = "还没有频道",
                        color = MaterialTheme.colorScheme.onSurface,
                        fontSize = 22.sp,
                        fontWeight = FontWeight.Bold
                    )
                    Spacer(modifier = Modifier.height(6.dp))
                    Text(
                        text = "添加订阅源，或直接导入本机的播放列表、音乐与视频",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 13.sp,
                        textAlign = TextAlign.Center
                    )
                    Spacer(modifier = Modifier.height(14.dp))
                    // 八个入口原样保留（5 个内容导入 + 同步 / WEB 管理 / 设置），
                    // 只把卡片尺寸收一档：字号仍是电视可读的 16sp，焦点框仍是 2dp 主题色描边
                    EmptyStateActionGrid(
                        actions = actions,
                        columns = columns,
                        compact = true,
                        firstActionFocusRequester = firstFocus
                    )
                    Spacer(modifier = Modifier.height(12.dp))
                    TvQuickSettingsRow(onOpen = { sectionId -> viewModel.openTvSettings(sectionId) })
                }
            }
        }
    }
}

/**
 * 引导卡衬底：只属于引导卡自己的一块底，边界严格跟着卡片的圆角走。
 *
 * 零频道时整屏是黑的，卡里的入口卡与设置直达胶囊都是静态玻璃：霜层直接压在纯黑上，
 * 没有任何明暗可采，玻璃看起来就是平涂。这里在卡片圆角以内垫一块"有细节的底"，
 * 而不是一块纯色：斜向缓变（左上亮 → 右下暗）＋顶部一层淡雾带＋四团大小不一的柔和光斑
 * ＋四角暗角＋颗粒；卡片之外（视频区）一点不铺，保持原来的黑。
 *
 * 每一团光斑都压在入口卡下面，所以单张卡内部也有自己的明暗过渡（玻璃有东西可采），
 * 而不是整块底只有一个大渐变；霜层按 40% 压下来之后这些过渡仍然分得出来。
 * 颗粒这一层专门用来打散色带：电视上大面积近黑渐变用 8 位色深很容易出横带。
 *
 * 与「玻璃效果」五项的关系：
 * - 只跟「整体透明度」联动：走 GlassTuning.params(...).fadeScale，默认档不变，
 *   拖到 100 时衬底随玻璃一起消失（那时玻璃本体已全透，留一块亮底反而像 bug）；
 *   拖到 0 时卡片霜层已近乎不透，衬底自然被盖住；
 * - 雾面决定卡片自己的霜层压多少、衬底透过多少，属于同一块观感的两个方向；
 * - 描边 / 模糊 / 折射不作用在这一层，因此任何一项拉到端点都不会把这块底打塌。
 *
 * @param dark 当前是否深色主题。浅色主题的卡片玻璃更薄（霜层 14% 白 + 顶部光泽），
 *   衬底只比深色那套略微提亮、降一点彩度：再亮就会在黑屏上顶出一块发白的大板，
 *   也会把浅色主题那圈深灰蓝描边冲淡；两套都走暗底，卡片在任何主题下都是"黑底上一块浮起的板"。
 * @param fade 整体透明度淡出系数：1 = 调优档，0 = 玻璃已全透，衬底一并消失。
 */
private fun DrawScope.drawTvGuideSubstrate(dark: Boolean, fade: Float) {
    val w = size.width
    val h = size.height
    if (fade <= 0f || w <= 2f || h <= 2f) return
    val k = fade.coerceIn(0f, 1f)
    // 光斑按卡片长边取半径：竖屏/横屏、三列/两列下都从卡片内部柔和衰减到透明
    val longest = max(w, h)

    // ① 斜向底色：左上受光、右下压暗，横向与纵向各有一半过渡，
    //    单张卡的东西两侧也有明暗差，不是只有上下两段
    drawRect(
        brush = Brush.linearGradient(
            0f to (if (dark) Color(0xFF1A2440) else Color(0xFF1A2130)).copy(alpha = 0.95f * k),
            0.48f to (if (dark) Color(0xFF10182A) else Color(0xFF141A26)).copy(alpha = 0.96f * k),
            1f to (if (dark) Color(0xFF070A10) else Color(0xFF0A0D13)).copy(alpha = 0.98f * k),
            start = Offset(0f, 0f),
            end = Offset(w, h)
        )
    )

    // ② 顶部雾带：上沿一层很淡的横向雾，卡顶不至于是一条硬渐变，
    //    也给标题区一点"顶上有光"的体积感
    val mist = if (dark) Color(0xFF9DB4DE) else Color(0xFFCBD6E8)
    drawRect(
        brush = Brush.verticalGradient(
            0f to mist.copy(alpha = (if (dark) 0.055f else 0.070f) * k),
            0.34f to mist.copy(alpha = (if (dark) 0.030f else 0.040f) * k),
            0.68f to Color.Transparent
        )
    )

    // ③ 主光斑（左上）：横跨前两行入口卡，同一张卡上下沿才有明暗差可采
    val mainGlow = if (dark) Color(0xFF40619F) else Color(0xFF4C6690)
    drawRect(
        brush = Brush.radialGradient(
            0f to mainGlow.copy(alpha = (if (dark) 0.32f else 0.25f) * k),
            0.46f to mainGlow.copy(alpha = (if (dark) 0.13f else 0.10f) * k),
            1f to Color.Transparent,
            center = Offset(w * 0.14f, h * 0.02f),
            radius = longest * 0.84f
        )
    )

    // ④ 中部雾团（偏右）：给中间两行入口卡的右侧一点自己的明暗
    val midHaze = if (dark) Color(0xFF6A87B8) else Color(0xFF7A87A0)
    drawRect(
        brush = Brush.radialGradient(
            0f to midHaze.copy(alpha = (if (dark) 0.11f else 0.09f) * k),
            1f to Color.Transparent,
            center = Offset(w * 0.84f, h * 0.38f),
            radius = longest * 0.34f
        )
    )

    // ⑤ 左下雾团：体积感的第二团，和第二行卡片错开，避免整块底只有一个光源
    val lowHaze = if (dark) Color(0xFF4E7391) else Color(0xFF64748C)
    drawRect(
        brush = Brush.radialGradient(
            0f to lowHaze.copy(alpha = (if (dark) 0.09f else 0.07f) * k),
            1f to Color.Transparent,
            center = Offset(w * 0.20f, h * 0.84f),
            radius = longest * 0.30f
        )
    )

    // ⑥ 右下弱回光：一点冷青，避免整块底是单色蓝
    val backGlow = if (dark) Color(0xFF2A5A66) else Color(0xFF2C5860)
    drawRect(
        brush = Brush.radialGradient(
            0f to backGlow.copy(alpha = (if (dark) 0.16f else 0.13f) * k),
            1f to Color.Transparent,
            center = Offset(w * 0.92f, h * 0.92f),
            radius = longest * 0.58f
        )
    )

    // ⑦ 暗角：四角压暗，卡片外缘不会顶到和黑底脱开
    drawRect(
        brush = Brush.radialGradient(
            0f to Color.Transparent,
            0.58f to Color.Transparent,
            1f to Color.Black.copy(alpha = 0.42f * k),
            center = Offset(w / 2f, h / 2f),
            radius = longest * 0.74f
        )
    )

    // ⑧ 颗粒：给近黑的大面积渐变做抖动（电视 8 位色深很容易出横带），
    // 顺带一点磨砂颗粒；1.5dp 一颗、3% 量级，十尺外只表现为"有底"，不表现为点点
    val step = 13.dp.toPx()
    if (step > 0f && w > step && h > step) {
        var seed = 0x2F6E2B1
        val points = ArrayList<Offset>(((w / step).toInt() + 1) * ((h / step).toInt() + 1))
        var y = step * 0.5f
        while (y < h) {
            var x = step * 0.5f
            while (x < w) {
                seed = seed * 1103515245 + 12345
                val jx = ((seed ushr 16) and 0xFF) / 255f
                seed = seed * 1103515245 + 12345
                val jy = ((seed ushr 16) and 0xFF) / 255f
                points += Offset(
                    x + (jx - 0.5f) * step * 0.8f,
                    y + (jy - 0.5f) * step * 0.8f
                )
                x += step
            }
            y += step
        }
        drawPoints(
            points = points,
            pointMode = PointMode.Points,
            color = Color.White.copy(alpha = 0.030f * k),
            strokeWidth = 1.5.dp.toPx(),
            cap = StrokeCap.Round
        )
    }
}

/**
 * 引导卡底部的「设置直达」：播放 / 网络 / 外观一步进到对应分组。
 *
 * 引导卡上仍保留「设置」那一张卡（零频道时电视没有别的设置入口），
 * 这里再补三个常见分组的直达入口，省掉「先进设置、再上下找分组」这一步。
 */
@Composable
private fun TvQuickSettingsRow(onOpen: (String) -> Unit) {
    val entries = listOf(
        Triple("播放", "playback", Icons.Default.PlayArrow),
        Triple("网络", "network", Icons.Default.Public),
        Triple("外观", "appearance", Icons.Default.AutoAwesome)
    )
    Row(
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(
            text = "设置直达",
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            fontSize = 12.sp,
            maxLines = 1
        )
        entries.forEach { (label, sectionId, icon) ->
            // 与引导卡、入口卡同一份玻璃材质：小胶囊走静态玻璃，描边收一档不抢主入口
            val chipShape = RoundedCornerShape(10.dp)
            Box(
                modifier = Modifier
                    .tvFocusBorder(cornerRadius = 10)
                    .then(
                        if (LocalLiquidGlass.current && isLiquidGlassSupported()) {
                            Modifier.staticGlass(chipShape, borderWidth = 0.5.dp)
                        } else {
                            Modifier
                                .clip(chipShape)
                                .background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.28f))
                                .border(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.28f), chipShape)
                        }
                    )
                    .clickable { onOpen(sectionId) }
                    .padding(horizontal = 11.dp, vertical = 7.dp)
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Icon(
                        imageVector = icon,
                        contentDescription = null,
                        tint = tvPalette.accentGraphic,
                        modifier = Modifier.size(16.dp)
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                    Text(
                        text = label,
                        color = MaterialTheme.colorScheme.onSurface,
                        fontSize = 14.sp,
                        maxLines = 1
                    )
                }
            }
        }
    }
}

@Composable
private fun TvTimeGroup(modifier: Modifier = Modifier, channelNumberInput: String = "", channelNumDisplay: String = "") {
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val dateText = remember(tick) {
        val fmt = java.text.SimpleDateFormat("MM/dd EE", java.util.Locale.CHINESE)
        fmt.format(java.util.Date(tick))
    }
    val timeText = remember(tick) {
        val fmt = java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault())
        fmt.format(java.util.Date(tick))
    }
    Column(
        // 电视过扫描（约 5%）会吃掉贴边内容，时间组留足安全边距
        modifier = modifier.padding(top = 24.dp, end = 28.dp),
        horizontalAlignment = Alignment.End
    ) {
        // 侧边栏风格：数字选台时显示大字号频道号
        if (channelNumberInput.isNotEmpty()) {
            Surface(
                color = TIME_BG,
                shape = RoundedCornerShape(8.dp)
            ) {
                Text(
                    text = channelNumberInput,
                    color = tvPalette.accentText,
                    fontSize = 72.sp,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp)
                )
            }
            Spacer(modifier = Modifier.height(6.dp))
        } else if (channelNumDisplay.isNotEmpty()) {
            // 切台时显示频道号
            Surface(
                color = TIME_BG,
                shape = RoundedCornerShape(8.dp)
            ) {
                Text(
                    text = channelNumDisplay,
                    color = tvPalette.accentText,
                    fontSize = 48.sp,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 2.dp)
                )
            }
            Spacer(modifier = Modifier.height(6.dp))
        }
        Surface(
            color = TIME_BG,
            shape = RoundedCornerShape(8.dp)
        ) {
            Column(
                modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                Text(text = dateText, color = MaterialTheme.colorScheme.onSurface, fontSize = 11.sp)
                Text(text = timeText, color = MaterialTheme.colorScheme.onSurface, fontSize = 14.sp, fontWeight = FontWeight.Medium)
            }
        }
    }
}

@Composable
private fun TvNetSpeed(modifier: Modifier = Modifier, mpv: com.iptv.scanner.editor.pro.player.Player) {
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    // 每秒重组时不能在主线程同步读 mpv 属性（会等核心锁），改到 Default 线程
    val speedText by produceState<String?>(initialValue = null, tick) {
        value = withContext(Dispatchers.Default) { tvBarNetSpeedText(mpv) }
    }
    // 委托属性无法 smart cast，先取到局部变量再判空
    val currentSpeed = speedText
    if (currentSpeed != null) {
        Surface(
            color = TIME_BG,
            shape = RoundedCornerShape(4.dp),
            // 与时间组一致：避开电视过扫描
            modifier = modifier.padding(bottom = 24.dp, end = 28.dp)
        ) {
            Text(
                text = currentSpeed,
                color = MaterialTheme.colorScheme.onSurface,
                fontSize = 11.sp,
                modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
            )
        }
    }
}

private fun formatNetSpeed(bytesPerSec: Long): String {
    if (bytesPerSec <= 0) return ""
    val kb = bytesPerSec / 1024.0
    val mb = kb / 1024.0
    return when {
        mb >= 1.0 -> "%.1f MB/s".format(mb)
        kb >= 1.0 -> "%.0f KB/s".format(kb)
        else -> "$bytesPerSec B/s"
    }
}


/**
 * 底栏是否只读（TV 模式）：只读时各样式隐藏播放控制按钮，仅保留频道/节目/进度等信息。
 * 用 CompositionLocal 传递，避免给 18 个样式逐一加参数。
 */
private val LocalTvBottomBarReadOnly = staticCompositionLocalOf { false }

@Composable
private fun TvBottomBar(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    style: Int = 0,
    readOnly: Boolean = false,
    grabFocus: Boolean = true,
    progressOnly: Boolean = false
) {
    // 底栏呼出时把焦点落到播放/暂停键：DPAD 直接在底栏内移动焦点（Activity dispatchKeyEvent 已放行），
    // 不再需要 TAB 键临时导航。AnimatedVisibility 内每次呼出都是新组合，effect 重新执行。
    // grabFocus=false（样式弹窗预览态 / 面板打开态）时跳过：面板打开时底栏一旦抢焦点会破坏面板按键路由；
    // 面板关闭后 grabFocus 由 false 变回 true，effect 重新执行，把焦点从已关闭的面板归还到底栏。
    val barFocus = remember { FocusRequester() }
    // ③ 初焦统一走 SafeInitialFocus（等一帧 + 有限重试 + runCatching）：
    // 原来只 delay(80) 后请求一次，异步加载/重组时序异常时这一下会静默落空。
    SafeInitialFocus(
        requester = barFocus,
        key = grabFocus to readOnly,
        enabled = grabFocus && !readOnly,
        delayMs = 80
    )
    if (progressOnly) {
        // 第 18C 条：电视端只留进度条与播放状态，不铺整条控制层
        TvProgressOnlyBar(viewModel, currentProgram)
        return
    }
    CompositionLocalProvider(LocalTvBottomBarReadOnly provides readOnly) {
    when (style) {
        1 -> TvBottomBarStyleB(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        2 -> TvBottomBarStyleC(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        3 -> TvBottomBarStyleD(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        4 -> TvBottomBarStyleE(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        5 -> TvBottomBarStyleF(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        6 -> TvBottomBarStyleG(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        7 -> TvBottomBarStyleH(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        8 -> TvBottomBarStyleI(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        9 -> TvBottomBarStyleJ(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        10 -> TvBottomBarStyleK(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        11 -> TvBottomBarStyleL(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        12 -> TvBottomBarStyleM(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        13 -> TvBottomBarStyleN(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        14 -> TvBottomBarStyleO(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        15 -> TvBottomBarStyleP(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        16 -> TvBottomBarStyleQ(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        17 -> TvBottomBarStyleR(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
        else -> TvBottomBarStyleA(viewModel, displayInfo, paused, fileLoaded, videoWidth, videoHeight, showExitCatchup, playbackMode, currentProgram, epgList, barFocus)
    }
    }
}

/**
 * 播放视口缩放系数（第 21 条）：控件尺寸以「播放层」为基准，而不是整屏。
 * 以 960×540dp 为 1.0，长短边同时约束，避免只有一边变窄时控件仍按大屏渲染；
 * 结果限制在 0.6~1.2，防止小窗按钮跑出安全区、大屏无限放大。
 */
internal fun playbackViewportScale(widthDp: Float, heightDp: Float): Float {
    if (widthDp <= 0f || heightDp <= 0f) return 1f
    val longSide = maxOf(widthDp, heightDp)
    val shortSide = minOf(widthDp, heightDp)
    return minOf(longSide / 960f, shortSide / 540f).coerceIn(0.6f, 1.2f)
}

/**
 * 电视端「只留进度」模式（第 18C 条）。
 * 只渲染一条进度、播放状态与百分比，标题/频道信息/按钮全部收起，
 * 左右键 seek 唤醒时尽量少遮挡画面；按其他任意键退出该模式。
 */
@Composable
private fun TvProgressOnlyBar(viewModel: AppViewModel, currentProgram: IptvEpgProgram?) {
    val timePos by viewModel.mpv.timePos.collectAsState()
    val duration by viewModel.mpv.duration.collectAsState()
    val paused by viewModel.mpv.paused.collectAsState()
    val progress = computeTvBarProgress(currentProgram, timePos, duration)
    val oc = rememberPlayerOverlayColors()
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 20.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(
            text = if (paused) "已暂停" else "正在播放",
            color = oc.textSecondary,
            fontSize = 12.sp
        )
        Spacer(Modifier.width(14.dp))
        Box(
            modifier = Modifier
                .weight(1f)
                .height(4.dp)
                .clip(RoundedCornerShape(2.dp))
                .background(oc.trackInactive)
        ) {
            if (progress != null) {
                Box(
                    Modifier
                        .fillMaxHeight()
                        .fillMaxWidth(progress)
                        .clip(RoundedCornerShape(2.dp))
                        .background(oc.accent)
                )
            }
        }
        Spacer(Modifier.width(14.dp))
        Text(
            text = if (progress != null) "${(progress * 100).toInt()}%" else "直播",
            color = oc.textSecondary,
            fontSize = 12.sp
        )
    }
}

/** 共享：计算播放进度（直播有 EPG 用节目时间轴，点播用 timePos/duration），无进度返回 null */
private fun computeTvBarProgress(currentProgram: IptvEpgProgram?, timePos: Double, duration: Double): Float? {
    if (currentProgram != null && currentProgram.startTs > 0 && currentProgram.stopTs > currentProgram.startTs) {
        val nowSec = System.currentTimeMillis() / 1000L
        val total = currentProgram.stopTs - currentProgram.startTs
        val elapsed = (nowSec - currentProgram.startTs).coerceIn(0L, total)
        return elapsed.toFloat() / total
    }
    if (duration > 0 && timePos > 0) return (timePos / duration).toFloat().coerceIn(0f, 1f)
    return null
}

@Composable
private fun TvBottomBarStyleA(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()

    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }

    val mediaInfoBadges = TvBarMediaBadges(
        fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick
    )

    val isAndroid12Plus = android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val dateFmt = remember { java.text.SimpleDateFormat("MM月dd日 EE", java.util.Locale.CHINESE) }
    val fullTimeFmt = remember { java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()) }

    // 侧边栏风格状态标签
    val statusTag = when {
        !fileLoaded -> null
        playbackMode == PlayMode.TIMESHIFT -> "时移" to tvPalette.info
        showExitCatchup -> "回看" to tvPalette.warningText
        else -> "直播" to tvPalette.accentText
    }

    // 下一节目
    val nextProgram = remember(currentProgram, epgList) {
        if (currentProgram != null && currentProgram.stopTs > 0) {
            epgList.firstOrNull { it.startTs >= currentProgram.stopTs && it.title.isNotEmpty() }
        } else null
    }

    // 距结束时间
    val remainText = remember(tick, currentProgram) {
        if (currentProgram != null && currentProgram.stopTs > 0) {
            val nowSec = tick / 1000L
            val diff = currentProgram.stopTs - nowSec
            if (diff > 0) {
                val min = diff / 60
                if (min > 0) "距结束 ${min}分钟" else "距结束 ${diff}秒"
            } else null
        } else null
    }

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 8.dp, overlayDark = true) {
            // oc 必须在 GlassPanel（DarkOverlayTheme 作用域）内获取：底栏是暗玻璃覆盖层，
            // 浅色主题下若在外层取色会得到黑字/黑图标，落在暗玻璃上不可读
            val oc = rememberPlayerOverlayColors()
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    // 车机/电视视距更远：上下内边距压到 6dp，整条底栏更矮，少占画面
                    .padding(horizontal = 20.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                // 台标：置于底栏左侧，随三行内容整体垂直居中（不再嵌在第1行上部）
                // 96×40dp：适配长条状台标（如 CCTV 组合标），方形标 ContentScale.Fit 自动居中
                Box(
                    modifier = Modifier.size(96.dp, 40.dp).clip(RoundedCornerShape(6.dp)).background(ICON_BG),
                    contentAlignment = Alignment.Center
                ) {
                    if (displayInfo.logo.isNotEmpty()) {
                        AsyncImage(model = displayInfo.logo, contentDescription = displayInfo.name, modifier = Modifier.fillMaxSize().padding(3.dp), contentScale = ContentScale.Fit)
                    } else {
                        Text(
                            text = displayInfo.name.take(2).ifEmpty { "·" },
                            color = MaterialTheme.colorScheme.onSurface,
                            fontSize = 14.sp,
                            fontWeight = FontWeight.Bold
                        )
                    }
                }
                Spacer(modifier = Modifier.width(10.dp))
                // 竖分隔条：台标列与右侧信息列分隔
                Box(modifier = Modifier.width(1.dp).height(40.dp).background(TV_ROW_DIVIDER))
                Spacer(modifier = Modifier.width(10.dp))
                // 右侧信息列：三行（频道信息 / 当前节目+进度 / 下一档节目）
                Column(modifier = Modifier.weight(1f)) {
                // 第1行：频道号 + 频道名 + spacer + 状态标签 + 技术标签组
                Row(verticalAlignment = Alignment.CenterVertically) {
                    if (displayInfo.idx >= 0) {
                        Text(
                            text = String.format("%03d", displayInfo.idx + 1),
                            color = tvPalette.accentText,
                            fontSize = 13.sp,
                            fontWeight = FontWeight.Medium
                        )
                        Spacer(modifier = Modifier.width(5.dp))
                        Box(modifier = Modifier.width(1.dp).height(13.dp).background(MaterialTheme.colorScheme.onSurfaceVariant))
                        Spacer(modifier = Modifier.width(5.dp))
                    }
                    Text(
                        text = displayInfo.name.ifEmpty { "未选择频道" },
                        color = if (displayInfo.idx >= 0) oc.textPrimary else oc.textSecondary,
                        fontSize = 16.sp, fontWeight = FontWeight.Bold,
                        maxLines = 1, overflow = TextOverflow.Ellipsis,
                        // 频道名让位给右侧固定宽度徽章：名称过长时省略号截断，
                        // 保证码率/容器徽章宽度恒定、不挤压、不换行
                        modifier = Modifier.weight(1f)
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                    if (statusTag != null) {
                        Surface(color = statusTag.second.copy(alpha = 0.25f), shape = RoundedCornerShape(4.dp)) {
                            Text(text = statusTag.first, color = statusTag.second, fontSize = 10.sp, fontWeight = FontWeight.Medium, modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp))
                        }
                        Spacer(modifier = Modifier.width(5.dp))
                    }
                    if (paused && fileLoaded) {
                        Surface(color = tvPalette.borderSubtle, shape = RoundedCornerShape(4.dp)) {
                            Text("暂停", color = MaterialTheme.colorScheme.onSurface, fontSize = 10.sp, modifier = Modifier.padding(horizontal = 5.dp, vertical = 2.dp))
                        }
                        Spacer(modifier = Modifier.width(5.dp))
                    }
                    mediaInfoBadges.forEach { info: String ->
                        Surface(color = tvPalette.borderSubtle, shape = RoundedCornerShape(4.dp)) {
                            Text(
                                text = info,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                style = androidx.compose.ui.text.TextStyle(
                                    fontSize = 10.sp,
                                    fontFeatureSettings = "tnum"
                                ),
                                maxLines = 1,
                                softWrap = false,
                                textAlign = tvBadgeFixedWidth(info, 10f)?.let { TextAlign.Center } ?: TextAlign.Start,
                                modifier = tvBadgeFixedWidth(info, 10f)?.let { w ->
                                    Modifier.width(w).padding(vertical = 2.dp)
                                } ?: Modifier.padding(horizontal = 5.dp, vertical = 2.dp)
                            )
                        }
                        Spacer(modifier = Modifier.width(4.dp))
                    }
                }

                // 行间分隔条
                Box(modifier = Modifier.fillMaxWidth().padding(top = 4.dp).height(1.dp).background(TV_ROW_DIVIDER))

                // 第2行：当前节目时间范围 + 节目名 + 进度条(细线) + 时间戳 + 距结束 + 按钮
                Spacer(modifier = Modifier.height(4.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                        if (currentProgram != null && currentProgram.title.isNotEmpty()) {
                            if (currentProgram.stopTs > 0) {
                                val timeRange = remember(currentProgram) {
                                    val start = timeFmt.format(java.util.Date(currentProgram.startTs * 1000L))
                                    val end = timeFmt.format(java.util.Date(currentProgram.stopTs * 1000L))
                                    "$start-$end"
                                }
                                Text(text = timeRange, color = tvPalette.textSecondary, fontSize = 12.sp)
                                Spacer(modifier = Modifier.width(8.dp))
                            }
                            Text(
                                text = currentProgram.title,
                                color = oc.textPrimary,
                                fontSize = 13.sp,
                                maxLines = 1, overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f)
                            )
                        } else {
                            Text(
                                text = "精彩节目",
                                color = oc.textSecondary.copy(alpha = 0.6f),
                                fontSize = 13.sp,
                                modifier = Modifier.weight(1f)
                            )
                        }
                        val timePos by mpv.timePos.collectAsState()
                        val duration by mpv.duration.collectAsState()
                        val progress = remember(tick, timePos, duration, displayInfo, currentProgram) {
                            val fakeChannel = if (displayInfo.idx >= 0) IptvChannel(
                                name = displayInfo.name,
                                url = if (displayInfo.isLocal) "file:///local" else "http://live",
                                group = displayInfo.group,
                                logo = displayInfo.logo
                            ) else null
                            ProgressHelper.computeProgress(
                                viewModel.playbackState.value,
                                fakeChannel, currentProgram, timePos, duration
                            )
                        }
                        val hasEpg = currentProgram != null && currentProgram.stopTs > 0
                        if (hasEpg) {
                            Spacer(modifier = Modifier.width(8.dp))
                            // 细线进度条
                            Box(
                                modifier = Modifier
                                    .width(180.dp)
                                    .height(3.dp)
                                    .clip(RoundedCornerShape(1.5.dp))
                                    .background(tvPalette.borderSubtle)
                            ) {
                                Box(
                                    modifier = Modifier
                                        .fillMaxHeight()
                                        .width(with(androidx.compose.ui.platform.LocalDensity.current) { (180.dp * (progress.percent / 100f)).toPx().toDp() })
                                        .clip(RoundedCornerShape(1.5.dp))
                                        .background(tvPalette.accentGraphic)
                                )
                            }
                            Spacer(modifier = Modifier.width(8.dp))
                        }
                        val posText = remember(tick, timePos, playbackMode, showExitCatchup) {
                            if (playbackMode == PlayMode.LIVE && !showExitCatchup) {
                                fullTimeFmt.format(java.util.Date(tick))
                            } else if (timePos > 0) {
                                fullTimeFmt.format(java.util.Date((timePos * 1000L).toLong()))
                            } else ""
                        }
                        if (posText.isNotEmpty()) {
                            Text(text = posText, color = tvPalette.textSecondary, fontSize = 12.sp)
                        }
                        if (remainText != null) {
                            Spacer(modifier = Modifier.width(6.dp))
                            Text(text = remainText, color = tvPalette.accentText, fontSize = 11.sp)
                        }
                        // TV 只读底栏：不渲染控制按钮（入口在菜单/播放工具面板）
                        if (!LocalTvBottomBarReadOnly.current) {
                        if (showExitCatchup) {
                            Spacer(modifier = Modifier.width(4.dp))
                            IconButton(onClick = { viewModel.exitCatchup() }, modifier = Modifier.size(30.dp).tvFocusBorder()) {
                                Icon(Icons.AutoMirrored.Filled.Backspace, "退出回看", tint = oc.accent, modifier = Modifier.size(16.dp))
                            }
                        }
                        Spacer(modifier = Modifier.width(2.dp))
                        // 播放/暂停按钮：原底栏无播放控制，暂停后用户无从恢复
                        // barFocus：底栏呼出时初始焦点落点，DPAD 可直接在底栏内移动
                        IconButton(
                            onClick = { viewModel.mpv.setPause(!paused) },
                            modifier = Modifier
                                .size(30.dp)
                                .then(if (barFocus != null) Modifier.focusRequester(barFocus) else Modifier)
                                .tvFocusBorder()
                        ) {
                            Icon(
                                if (paused) Icons.Default.PlayArrow else Icons.Default.Pause,
                                contentDescription = if (paused) "播放" else "暂停",
                                tint = oc.accent,
                                modifier = Modifier.size(16.dp)
                            )
                        }
                        Spacer(modifier = Modifier.width(2.dp))
                        IconButton(onClick = { viewModel.stopPlay() }, modifier = Modifier.size(30.dp).tvFocusBorder()) {
                            Icon(Icons.Default.Stop, "停止", tint = oc.iconTint, modifier = Modifier.size(16.dp))
                        }
                        Spacer(modifier = Modifier.width(2.dp))
                        // 返回分屏：从全屏一键回到左右分屏播放页（不用记忆 BACK 链路）
                        IconButton(onClick = { viewModel.exitFullscreenOrSplit() }, modifier = Modifier.size(30.dp).tvFocusBorder()) {
                            Icon(Icons.Default.FullscreenExit, "返回分屏", tint = oc.iconTint, modifier = Modifier.size(16.dp))
                        }
                        Spacer(modifier = Modifier.width(2.dp))
                        // 频道信息：TV 全屏底栏此前没有入口，遥控器无法打开该弹窗
                        IconButton(onClick = { viewModel.toggleChannelInfo() }, modifier = Modifier.size(30.dp).tvFocusBorder()) {
                            Icon(Icons.Default.Info, "频道信息", tint = oc.iconTint, modifier = Modifier.size(16.dp))
                        }
                        Spacer(modifier = Modifier.width(2.dp))
                        // 播放工具：同上，补齐遥控器入口（截图/切片/EPG/书签等）
                        IconButton(onClick = { viewModel.togglePlayerToolsPanel() }, modifier = Modifier.size(30.dp).tvFocusBorder()) {
                            Icon(Icons.Default.MoreVert, "播放工具", tint = oc.iconTint, modifier = Modifier.size(16.dp))
                        }
                        }
                    }

                // 第3行：下一节目时间范围 + 下一节目名
                run {
                    val hasNext = nextProgram != null
                    // 行间分隔条
                    Box(modifier = Modifier.fillMaxWidth().padding(top = 4.dp).height(1.dp).background(TV_ROW_DIVIDER))
                    Spacer(modifier = Modifier.height(2.dp))
                    Row(verticalAlignment = Alignment.CenterVertically) {
                            if (hasNext) {
                                val nextStart = remember(nextProgram) {
                                    timeFmt.format(java.util.Date(nextProgram!!.startTs * 1000L))
                                }
                                val nextEnd = remember(nextProgram) {
                                    timeFmt.format(java.util.Date(nextProgram!!.stopTs * 1000L))
                                }
                                Text(text = "$nextStart-$nextEnd", color = tvPalette.textSecondary, fontSize = 12.sp)
                                Spacer(modifier = Modifier.width(8.dp))
                                Text(
                                    text = nextProgram!!.title,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    fontSize = 13.sp,
                                    maxLines = 1, overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.weight(1f)
                                )
                            } else {
                                val dateText = remember(tick) { dateFmt.format(java.util.Date(tick)) }
                                Text(
                                    text = dateText,
                                    color = tvPalette.textSecondary,
                                    fontSize = 12.sp,
                                    modifier = Modifier.weight(1f)
                                )
                            }
                        }
                } // 右侧信息列 Column（三行）
            } // 底栏外层 Row（台标列 + 信息列）

    }
}

}  // TvBottomBarStyleA

/**
 * 底栏样式 B：单行紧凑式 —— 小台标 + 频道号/名 + 状态 + 节目名/进度 + 播放控制一行排布。
 * 适合喜欢信息密度高、底栏不占垂直空间的场景。
 */
@Composable
private fun TvBottomBarStyleB(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)

    val statusTag = when {
        !fileLoaded -> null
        playbackMode == PlayMode.TIMESHIFT -> "时移" to tvPalette.info
        showExitCatchup -> "回看" to tvPalette.warningText
        else -> "直播" to tvPalette.accentText
    }

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 8.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val timePos by mpv.timePos.collectAsState()
        val duration by mpv.duration.collectAsState()
        val progress = computeTvBarProgress(currentProgram, timePos, duration)

        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            // 小台标
            Box(
                modifier = Modifier.size(52.dp, 30.dp).clip(RoundedCornerShape(5.dp)).background(ICON_BG),
                contentAlignment = Alignment.Center
            ) {
                if (displayInfo.logo.isNotEmpty()) {
                    AsyncImage(model = displayInfo.logo, contentDescription = displayInfo.name, modifier = Modifier.fillMaxSize().padding(2.dp), contentScale = ContentScale.Fit)
                } else {
                    Text(text = displayInfo.name.take(2).ifEmpty { "·" }, color = MaterialTheme.colorScheme.onSurface, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                }
            }
            Spacer(modifier = Modifier.width(10.dp))
            // 频道号 + 名
            if (displayInfo.idx >= 0) {
                Text(text = String.format("%03d", displayInfo.idx + 1), color = tvPalette.accentText, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                Spacer(modifier = Modifier.width(5.dp))
            }
            Text(
                text = displayInfo.name.ifEmpty { "未选择频道" },
                color = oc.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.Bold,
                maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(0.9f, fill = false)
            )
            if (statusTag != null) {
                Spacer(modifier = Modifier.width(6.dp))
                Surface(color = statusTag.second.copy(alpha = 0.25f), shape = RoundedCornerShape(4.dp)) {
                    Text(text = statusTag.first, color = statusTag.second, fontSize = 10.sp, fontWeight = FontWeight.Medium, modifier = Modifier.padding(horizontal = 5.dp, vertical = 1.dp))
                }
            }
            Spacer(modifier = Modifier.width(4.dp))
            TvBarBadgeTexts(mediaBadges.take(2), sp = 9.sp)
            Spacer(modifier = Modifier.width(8.dp))
            // 节目名 + 细进度（weight 占据剩余空间）
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = currentProgram?.title?.ifEmpty { null } ?: "精彩节目",
                    color = oc.textSecondary, fontSize = 12.sp,
                    maxLines = 1, overflow = TextOverflow.Ellipsis
                )
                if (progress != null) {
                    Spacer(modifier = Modifier.height(3.dp))
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(2.dp)
                            .clip(RoundedCornerShape(1.dp))
                            .background(tvPalette.borderSubtle)
                    ) {
                        Box(
                            modifier = Modifier
                                .fillMaxHeight()
                                .fillMaxWidth(progress)
                                .clip(RoundedCornerShape(1.dp))
                                .background(tvPalette.accentGraphic)
                        )
                    }
                }
            }
            // TV 只读底栏：不渲染播放控制按钮
            if (!LocalTvBottomBarReadOnly.current) {
            Spacer(modifier = Modifier.width(6.dp))
            // 播放控制组（播放/停止/返回分屏）
            IconButton(
                onClick = { viewModel.mpv.setPause(!paused) },
                modifier = Modifier
                    .size(34.dp)
                    .then(if (barFocus != null) Modifier.focusRequester(barFocus) else Modifier)
                    .tvFocusBorder()
            ) {
                Icon(if (paused) Icons.Default.PlayArrow else Icons.Default.Pause, if (paused) "播放" else "暂停", tint = oc.accent, modifier = Modifier.size(18.dp))
            }
            IconButton(onClick = { viewModel.stopPlay() }, modifier = Modifier.size(30.dp).tvFocusBorder()) {
                Icon(Icons.Default.Stop, "停止", tint = oc.iconTint, modifier = Modifier.size(15.dp))
            }
            IconButton(onClick = { viewModel.exitFullscreenOrSplit() }, modifier = Modifier.size(30.dp).tvFocusBorder()) {
                Icon(Icons.Default.FullscreenExit, "返回分屏", tint = oc.iconTint, modifier = Modifier.size(15.dp))
            }
            }
        }
    }
}

/**
 * 底栏样式 C：居中控制台式 —— 顶部频道信息一行居中，中央大号播放控制按钮组，
 * 底部细进度条。适合遥控器操作（按钮大、居中易定位）。
 */
@Composable
private fun TvBottomBarStyleC(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)

    val statusTag = when {
        !fileLoaded -> null
        playbackMode == PlayMode.TIMESHIFT -> "时移" to tvPalette.info
        showExitCatchup -> "回看" to tvPalette.warningText
        else -> "直播" to tvPalette.accentText
    }

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 12.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val timePos by mpv.timePos.collectAsState()
        val duration by mpv.duration.collectAsState()
        val progress = computeTvBarProgress(currentProgram, timePos, duration)

        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 24.dp, vertical = 10.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            // 行1：频道号 + 名 + 状态 + 徽章 + 节目时间范围
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (displayInfo.idx >= 0) {
                    Text(text = String.format("%03d", displayInfo.idx + 1), color = tvPalette.accentText, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                    Spacer(modifier = Modifier.width(6.dp))
                }
                Text(
                    text = displayInfo.name.ifEmpty { "未选择频道" },
                    color = oc.textPrimary, fontSize = 16.sp, fontWeight = FontWeight.Bold,
                    maxLines = 1, overflow = TextOverflow.Ellipsis
                )
                if (statusTag != null) {
                    Spacer(modifier = Modifier.width(8.dp))
                    Surface(color = statusTag.second.copy(alpha = 0.25f), shape = RoundedCornerShape(4.dp)) {
                        Text(text = statusTag.first, color = statusTag.second, fontSize = 11.sp, fontWeight = FontWeight.Medium, modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp))
                    }
                }
                Spacer(modifier = Modifier.width(6.dp))
                TvBarBadgeTexts(mediaBadges.take(3), sp = 9.sp)
                if (currentProgram != null && currentProgram.stopTs > 0) {
                    Spacer(modifier = Modifier.width(8.dp))
                    Text(
                        text = "${timeFmt.format(java.util.Date(currentProgram.startTs * 1000L))}-${timeFmt.format(java.util.Date(currentProgram.stopTs * 1000L))}",
                        color = tvPalette.textSecondary, fontSize = 12.sp
                    )
                }
            }
            Spacer(modifier = Modifier.height(8.dp))
            // 行2：居中大号控制按钮组（播放/停止/返回分屏）；TV 只读底栏不渲染
            if (!LocalTvBottomBarReadOnly.current) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(18.dp)) {
                Surface(color = AptvAccent.copy(alpha = 0.18f), shape = androidx.compose.foundation.shape.CircleShape) {
                    IconButton(
                        onClick = { viewModel.mpv.setPause(!paused) },
                        modifier = Modifier
                            .size(52.dp)
                            .then(if (barFocus != null) Modifier.focusRequester(barFocus) else Modifier)
                            .tvFocusBorder()
                    ) {
                        Icon(if (paused) Icons.Default.PlayArrow else Icons.Default.Pause, if (paused) "播放" else "暂停", tint = oc.accent, modifier = Modifier.size(30.dp))
                    }
                }
                IconButton(onClick = { viewModel.stopPlay() }, modifier = Modifier.size(36.dp).tvFocusBorder()) {
                    Icon(Icons.Default.Stop, "停止", tint = oc.textSecondary, modifier = Modifier.size(20.dp))
                }
                IconButton(onClick = { viewModel.exitFullscreenOrSplit() }, modifier = Modifier.size(36.dp).tvFocusBorder()) {
                    Icon(Icons.Default.FullscreenExit, "返回分屏", tint = oc.textSecondary, modifier = Modifier.size(20.dp))
                }
            }
            }
            // 行3：居中细进度条 + 时间
            if (progress != null) {
                Spacer(modifier = Modifier.height(8.dp))
                Box(
                    modifier = Modifier
                        .fillMaxWidth(0.72f)
                        .height(3.dp)
                        .clip(RoundedCornerShape(1.5.dp))
                        .background(tvPalette.borderSubtle)
                ) {
                    Box(
                        modifier = Modifier
                            .fillMaxHeight()
                            .fillMaxWidth(progress)
                            .clip(RoundedCornerShape(1.5.dp))
                            .background(tvPalette.accentGraphic)
                    )
                }
            }
        }
    }
}

/**
 * 底栏样式 D：左信息右控制式 —— 左侧两行信息（频道行 + 节目/进度行），
 * 右侧竖分隔线 + 播放控制按钮组。信息与控制分区明确。
 */
@Composable
private fun TvBottomBarStyleD(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)

    val statusTag = when {
        !fileLoaded -> null
        playbackMode == PlayMode.TIMESHIFT -> "时移" to tvPalette.info
        showExitCatchup -> "回看" to tvPalette.warningText
        else -> "直播" to tvPalette.accentText
    }

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 8.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val timePos by mpv.timePos.collectAsState()
        val duration by mpv.duration.collectAsState()
        val progress = computeTvBarProgress(currentProgram, timePos, duration)

        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 9.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            // 左侧信息区（两行）
            Column(modifier = Modifier.weight(1f)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    if (displayInfo.idx >= 0) {
                        Text(text = String.format("%03d", displayInfo.idx + 1), color = tvPalette.accentText, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                        Spacer(modifier = Modifier.width(5.dp))
                    }
                    Text(
                        text = displayInfo.name.ifEmpty { "未选择频道" },
                        color = oc.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.Bold,
                        maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                    if (statusTag != null) {
                        Spacer(modifier = Modifier.width(6.dp))
                        Surface(color = statusTag.second.copy(alpha = 0.25f), shape = RoundedCornerShape(4.dp)) {
                            Text(text = statusTag.first, color = statusTag.second, fontSize = 10.sp, fontWeight = FontWeight.Medium, modifier = Modifier.padding(horizontal = 5.dp, vertical = 1.dp))
                        }
                    }
                    Spacer(modifier = Modifier.width(6.dp))
                    TvBarBadgeTexts(mediaBadges.take(3), sp = 9.sp)
                }
                Spacer(modifier = Modifier.height(4.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        text = currentProgram?.title?.ifEmpty { null } ?: "精彩节目",
                        color = oc.textSecondary, fontSize = 12.sp,
                        maxLines = 1, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false)
                    )
                    if (progress != null) {
                        Spacer(modifier = Modifier.width(8.dp))
                        Box(
                            modifier = Modifier
                                .width(110.dp)
                                .height(3.dp)
                                .clip(RoundedCornerShape(1.5.dp))
                                .background(tvPalette.borderSubtle)
                        ) {
                            Box(
                                modifier = Modifier
                                    .fillMaxHeight()
                                    .fillMaxWidth(progress)
                                    .clip(RoundedCornerShape(1.5.dp))
                                    .background(tvPalette.accentGraphic)
                            )
                        }
                    }
                }
            }
            // 竖分隔条 + 右侧控制区（暂停/停止/返回分屏）；TV 只读底栏不渲染
            if (!LocalTvBottomBarReadOnly.current) {
            Box(modifier = Modifier.width(1.dp).height(36.dp).background(TV_ROW_DIVIDER))
            Spacer(modifier = Modifier.width(10.dp))
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                IconButton(
                    onClick = { viewModel.mpv.setPause(!paused) },
                    modifier = Modifier
                        .size(36.dp)
                        .then(if (barFocus != null) Modifier.focusRequester(barFocus) else Modifier)
                        .tvFocusBorder()
                ) {
                    Icon(if (paused) Icons.Default.PlayArrow else Icons.Default.Pause, if (paused) "播放" else "暂停", tint = oc.accent, modifier = Modifier.size(20.dp))
                }
                IconButton(onClick = { viewModel.stopPlay() }, modifier = Modifier.size(30.dp).tvFocusBorder()) {
                    Icon(Icons.Default.Stop, "停止", tint = oc.iconTint, modifier = Modifier.size(16.dp))
                }
                IconButton(onClick = { viewModel.exitFullscreenOrSplit() }, modifier = Modifier.size(30.dp).tvFocusBorder()) {
                    Icon(Icons.Default.FullscreenExit, "返回分屏", tint = oc.iconTint, modifier = Modifier.size(16.dp))
                }
            }
            }
        }
    }
}

// -----------------------------------------------------------------
// 底栏样式清单 + 共享构件（新增样式：在此登记 → TvBottomBar when 分支 →
// BottomBarStyleMiniPreview 缩微预览 三处同步）
// -----------------------------------------------------------------

/** 全屏底栏样式清单：id + 名称（样式弹窗/设置页/迷你预览共用） */
internal val TV_BOTTOM_BAR_STYLES: List<Pair<Int, String>> = listOf(
    0 to "信息详情式",
    1 to "单行紧凑式",
    2 to "居中控制台式",
    3 to "左信息右控制式",
    4 to "居中悬浮式",
    5 to "大台标信息式",
    6 to "进度优先式",
    7 to "左控制右信息式",
    8 to "三段等分式",
    9 to "OSD 大字式",
    10 to "控制台双行式",
    11 to "卡片网格式",
    12 to "广播电视式",
    13 to "机顶盒 OSD 式",
    14 to "影院 EPG 卡式",
    15 to "仪表盘 OSD 式",
    16 to "海报卡片式",
    17 to "节目时间轴式"
)

/** 共享：状态标签（时移/回看/直播），无媒体时 null */
private fun tvBarStatusTag(fileLoaded: Boolean, playbackMode: PlayMode, showExitCatchup: Boolean): Pair<String, Color>? = when {
    !fileLoaded -> null
    playbackMode == PlayMode.TIMESHIFT -> "时移" to tvPalette.info
    showExitCatchup -> "回看" to tvPalette.warningText
    else -> "直播" to tvPalette.accentText
}

/** 共享：距当前节目结束的剩余时间文案 */
private fun tvBarRemainText(tick: Long, currentProgram: IptvEpgProgram?): String? {
    if (currentProgram != null && currentProgram.stopTs > 0) {
        val diff = currentProgram.stopTs - tick / 1000L
        if (diff > 0) {
            val min = diff / 60
            return if (min > 0) "距结束 ${min}分钟" else "距结束 ${diff}秒"
        }
    }
    return null
}

/** 共享：当前时间位置文案（直播=系统时间，回看/时移=播放位置） */
private fun tvBarPosText(
    tick: Long, timePos: Double, playbackMode: PlayMode, showExitCatchup: Boolean,
    fmt: java.text.SimpleDateFormat
): String = if (playbackMode == PlayMode.LIVE && !showExitCatchup) {
    fmt.format(java.util.Date(tick))
} else if (timePos > 0) {
    fmt.format(java.util.Date((timePos * 1000L).toLong()))
} else ""

/** 共享：台标块（logo 或频道名前两字兜底），尺寸/字号可调 */
@Composable
private fun TvBarLogo(displayInfo: ChannelDisplayInfo, width: Dp, height: Dp, textSp: TextUnit = 13.sp) {
    Box(
        modifier = Modifier.size(width, height).clip(RoundedCornerShape(5.dp)).background(ICON_BG),
        contentAlignment = Alignment.Center
    ) {
        if (displayInfo.logo.isNotEmpty()) {
            AsyncImage(
                model = displayInfo.logo, contentDescription = displayInfo.name,
                modifier = Modifier.fillMaxSize().padding(3.dp), contentScale = ContentScale.Fit
            )
        } else {
            Text(
                text = displayInfo.name.take(2).ifEmpty { "·" },
                color = MaterialTheme.colorScheme.onSurface, fontSize = textSp, fontWeight = FontWeight.Bold, maxLines = 1
            )
        }
    }
}

/** 共享：状态+暂停标签组 */
@Composable
private fun TvBarTags(statusTag: Pair<String, Color>?, paused: Boolean, fileLoaded: Boolean, sp: TextUnit = 11.sp) {
    if (statusTag != null) {
        Surface(color = statusTag.second.copy(alpha = 0.25f), shape = RoundedCornerShape(4.dp)) {
            Text(
                text = statusTag.first, color = statusTag.second, fontSize = sp,
                fontWeight = FontWeight.Medium, modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
            )
        }
    }
    if (paused && fileLoaded) {
        if (statusTag != null) Spacer(modifier = Modifier.width(4.dp))
        Surface(color = tvPalette.borderSubtle, shape = RoundedCornerShape(4.dp)) {
            Text("暂停", color = MaterialTheme.colorScheme.onSurface, fontSize = sp, modifier = Modifier.padding(horizontal = 5.dp, vertical = 2.dp))
        }
    }
}

/** 共享：细进度条（宽度由 modifier 决定） */
@Composable
private fun TvBarThinProgress(progress: Float, modifier: Modifier = Modifier, height: Dp = 3.dp) {
    Box(
        modifier = modifier
            .height(height)
            .clip(RoundedCornerShape(height / 2))
            .background(tvPalette.borderSubtle)
    ) {
        Box(
            modifier = Modifier
                .fillMaxHeight()
                .fillMaxWidth(progress)
                .clip(RoundedCornerShape(height / 2))
                .background(tvPalette.accentGraphic)
        )
    }
}

/** 共享：横排控制按钮组（播放/停止/返回分屏），barFocus 为初始焦点落点 */
@Composable
private fun TvBarControls(
    viewModel: AppViewModel,
    paused: Boolean,
    barFocus: FocusRequester?,
    oc: PlayerOverlayColors,
    showPrevNext: Boolean = false,
    buttonSize: Dp = 32.dp,
    playSize: Dp = 36.dp,
    iconSize: Dp = 17.dp,
    playIconSize: Dp = 20.dp,
    spacing: Dp = 4.dp
) {
    // TV 只读底栏：控制按钮入口统一在菜单/播放工具面板
    if (LocalTvBottomBarReadOnly.current) return
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(spacing)) {
        if (showPrevNext) {
            IconButton(onClick = { viewModel.prevChannel() }, modifier = Modifier.size(buttonSize).tvFocusBorder()) {
                Icon(Icons.Default.SkipPrevious, "上一个频道", tint = oc.iconTint, modifier = Modifier.size(iconSize))
            }
        }
        IconButton(
            onClick = { viewModel.mpv.setPause(!paused) },
            modifier = Modifier
                .size(playSize)
                .then(if (barFocus != null) Modifier.focusRequester(barFocus) else Modifier)
                .tvFocusBorder()
        ) {
            Icon(
                if (paused) Icons.Default.PlayArrow else Icons.Default.Pause,
                if (paused) "播放" else "暂停", tint = oc.accent, modifier = Modifier.size(playIconSize)
            )
        }
        if (showPrevNext) {
            IconButton(onClick = { viewModel.nextChannel() }, modifier = Modifier.size(buttonSize).tvFocusBorder()) {
                Icon(Icons.Default.SkipNext, "下一个频道", tint = oc.iconTint, modifier = Modifier.size(iconSize))
            }
        }
        IconButton(onClick = { viewModel.stopPlay() }, modifier = Modifier.size(buttonSize).tvFocusBorder()) {
            Icon(Icons.Default.Stop, "停止", tint = oc.iconTint, modifier = Modifier.size(iconSize))
        }
        IconButton(onClick = { viewModel.exitFullscreenOrSplit() }, modifier = Modifier.size(buttonSize).tvFocusBorder()) {
            Icon(Icons.Default.FullscreenExit, "返回分屏", tint = oc.iconTint, modifier = Modifier.size(iconSize))
        }
    }
}

/** 共享：下一节目（当前节目结束后第一个有标题的节目） */
private fun tvBarNextProgram(currentProgram: IptvEpgProgram?, epgList: List<IptvEpgProgram>): IptvEpgProgram? {
    if (currentProgram != null && currentProgram.stopTs > 0) {
        return epgList.firstOrNull { it.startTs >= currentProgram.stopTs && it.title.isNotEmpty() }
    }
    return null
}

/** 共享：节目时段文案 "HH:mm-HH:mm"，无效节目返回 null */
private fun tvBarProgramRange(program: IptvEpgProgram?, fmt: java.text.SimpleDateFormat): String? {
    if (program == null || program.stopTs <= 0) return null
    return "${fmt.format(java.util.Date(program.startTs * 1000L))}-${fmt.format(java.util.Date(program.stopTs * 1000L))}"
}

/** 共享：网速文案（cache-speed 优先，其次 video-bitrate），无数据返回 null */
private fun tvBarNetSpeedText(mpv: com.iptv.scanner.editor.pro.player.Player): String? {
    val cacheSpeed = try { mpv.getPropertyDouble("cache-speed") } catch (_: Exception) { null } ?: 0.0
    val videoBitrate = try { mpv.getPropertyInt("video-bitrate") } catch (_: Exception) { null } ?: 0
    return when {
        cacheSpeed > 0 -> formatNetSpeed(cacheSpeed.toLong())
        videoBitrate > 0 -> formatNetSpeed(videoBitrate.toLong() / 8)
        else -> null
    }
}

/**
 * 底栏网速：mpv 属性改在 Default 线程读取。
 *
 * 底栏每秒用 tick 触发一次重组，原来直接在组合线程同步读 cache-speed /
 * video-bitrate；4K 起播窗口里这两个 JNI 读取会等 mpv 核心锁，正好卡住用户
 * 点底栏按钮的输入事件。
 */
@Composable
private fun rememberNetSpeedText(
    mpv: com.iptv.scanner.editor.pro.player.Player,
    tick: Long,
): String? {
    val text by produceState<String?>(initialValue = null, tick) {
        value = withContext(Dispatchers.Default) { tvBarNetSpeedText(mpv) }
    }
    return text
}

/** 共享：媒体徽章组（编码/分辨率/码率/HDR/声道/帧率），未加载完成时空列表 */
@Composable
private fun TvBarMediaBadges(
    fileLoaded: Boolean,
    mpv: com.iptv.scanner.editor.pro.player.Player,
    videoWidth: Int,
    videoHeight: Int,
    playbackUrl: String,
    tick: Long
): List<String> {
    // mpv 属性读取放到后台线程：切台瞬间 video-format 首次读取要 20-30ms，
    // 留在组合线程上会阻塞重组，也会推迟 T5 首帧打点的轮询。
    val badges by produceState(
        initialValue = emptyList<String>(),
        fileLoaded, tick, videoWidth, videoHeight, playbackUrl
    ) {
        value = if (!fileLoaded) emptyList()
        else withContext(Dispatchers.Default) { buildTvMediaBadges(mpv, videoWidth, videoHeight, playbackUrl) }
    }
    return badges
}

/** 容器/协议等固定格式标签：这类文本长度固定，统一给固定宽度避免挤压相邻徽章 */
private val TV_BADGE_FORMAT_LABELS = setOf(
    "MPEGTS", "MPEG2TS", "MPEG4", "MATROSKA", "MP2T", "TS", "MKV", "MP4", "FLV",
    "HLS", "HTTP", "HTTPS", "RTSP", "UDP", "RTP", "LOCAL"
)

/**
 * 变化值徽章的固定宽度（dp）：码率 / 帧率 / 分辨率 / 声道 / 容器格式。
 * 这些值会随码率位数、容器格式变化，若不固定宽度，整组徽章会左右重排，
 * 严重时把容器标签挤成两行（车机 `MPEGTS` 换行问题的根因）。
 * 编码名（H264/HEVC…）只在换台时变化，按内容宽度排布即可。
 */
private fun tvBadgeFixedWidth(text: String, fontSize: Float): Dp? {
    val base = when {
        text.endsWith("FPS") -> 52.dp
        text == "4K" -> 44.dp
        text.endsWith("P") && text.dropLast(1).toIntOrNull() != null -> 56.dp
        // 非标比例的分辨率徽章写「宽×高」，比档位长，同样固定宽度避免整组徽章重排
        text.matches(Regex("^\\d{3,4}[×xX]\\d{3,4}$")) -> 80.dp
        text.matches(Regex("^\\d+(\\.\\d+)?[KMG]B?$")) -> 56.dp
        text.endsWith("ch") || text == "立体声" || text == "单声道" -> 58.dp
        text in TV_BADGE_FORMAT_LABELS -> 62.dp
        else -> return null
    }
    // 按字号缩放：9sp 的小样式用更窄的固定宽度，避免 8 个徽章在小卡片里溢出
    val scale = (fontSize / 11f).coerceIn(0.78f, 1.1f)
    return (base.value * scale).dp
}

/** 共享：徽章文本（白底微透胶囊，与样式 A 一致） */
@Composable
private fun TvBarBadgeTexts(badges: List<String>, sp: TextUnit = 11.sp) {
    badges.forEach { info: String ->
        val fixedWidth = tvBadgeFixedWidth(info, sp.value)
        Surface(color = tvPalette.borderSubtle, shape = RoundedCornerShape(4.dp)) {
            Text(
                text = info,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                // 等宽数字：码率/帧率位数变化时单字宽度一致，整组不左右跳动
                style = androidx.compose.ui.text.TextStyle(
                    fontSize = sp,
                    fontFeatureSettings = "tnum"
                ),
                maxLines = 1,
                softWrap = false,
                textAlign = if (fixedWidth != null) TextAlign.Center else TextAlign.Start,
                modifier = if (fixedWidth != null) {
                    Modifier.width(fixedWidth).padding(vertical = 2.dp)
                } else {
                    Modifier.padding(horizontal = 5.dp, vertical = 2.dp)
                }
            )
        }
        Spacer(modifier = Modifier.width(4.dp))
    }
}

/** 底栏样式 E：居中悬浮胶囊式 —— 屏幕居中胶囊，单行容纳台标/频道/状态/节目/时钟/控制，信息完整且不遮挡两侧画面 */
@Composable
private fun TvBottomBarStyleE(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)
    val mediaBadges = TvBarMediaBadges(fileLoaded, viewModel.mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), 0L)
    // wrap 宽度胶囊在 820dp 容器内必须显式居中（Box 默认 TopStart 会贴左）
    Box(modifier = Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
        GlassPanel(liquidGlass = liquidGlass, cornerRadius = 22.dp, overlayDark = true) {
            val oc = rememberPlayerOverlayColors()
            Row(
                modifier = Modifier.padding(horizontal = 16.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                TvBarLogo(displayInfo, 44.dp, 26.dp, 11.sp)
                if (displayInfo.idx >= 0) {
                    Text(
                        text = String.format("%03d", displayInfo.idx + 1),
                        color = tvPalette.accentText, fontSize = 13.sp, fontWeight = FontWeight.Medium
                    )
                }
                Text(
                    text = displayInfo.name.ifEmpty { "未选择频道" },
                    color = oc.textPrimary, fontSize = 14.sp, fontWeight = FontWeight.Bold,
                    maxLines = 1, overflow = TextOverflow.Ellipsis
                )
                TvBarTags(statusTag, paused, fileLoaded, sp = 10.sp)
                Box(modifier = Modifier.width(1.dp).height(22.dp).background(TV_ROW_DIVIDER))
                Text(
                    text = currentProgram?.title?.ifEmpty { null } ?: "精彩节目",
                    color = oc.textSecondary, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis
                )
                Box(modifier = Modifier.width(1.dp).height(22.dp).background(TV_ROW_DIVIDER))
                TvBarBadgeTexts(mediaBadges.take(2), sp = 9.sp)
                Box(modifier = Modifier.width(1.dp).height(22.dp).background(TV_ROW_DIVIDER))
                TvBarClockText()
                Box(modifier = Modifier.width(1.dp).height(22.dp).background(TV_ROW_DIVIDER))
                TvBarControls(
                    viewModel, paused, barFocus, oc,
                    buttonSize = 34.dp, playSize = 40.dp, iconSize = 18.dp, playIconSize = 24.dp, spacing = 6.dp
                )
            }
        }
    }
}

/** 共享：秒级刷新时钟文本（HH:mm:ss） */
@Composable
private fun TvBarClockText(color: Color = tvPalette.textTertiary, sp: TextUnit = 13.sp) {
    var tick by remember { mutableStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val fmt = remember { java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()) }
    Text(text = remember(tick) { fmt.format(java.util.Date(tick)) }, color = color, fontSize = sp, fontWeight = FontWeight.Medium)
}

/** 共享：大时钟块（HH:mm:ss 大字 + 日期星期小字，右对齐），广播电视/OSD 风格用 */
@Composable
private fun TvBarBigClock(sp: TextUnit = 22.sp, color: Color = tvPalette.textPrimary, alignEnd: Boolean = true) {
    var tick by remember { mutableStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()) }
    val dateFmt = remember { java.text.SimpleDateFormat("MM月dd日 EEEE", java.util.Locale.CHINESE) }
    Column(horizontalAlignment = if (alignEnd) Alignment.End else Alignment.Start) {
        Text(text = remember(tick) { timeFmt.format(java.util.Date(tick)) }, color = color, fontSize = sp, fontWeight = FontWeight.Bold)
        Text(text = remember(tick) { dateFmt.format(java.util.Date(tick)) }, color = tvPalette.textSecondary, fontSize = 10.sp)
    }
}

/** 共享：「正在播放:/下一节目: HH:mm - HH:mm 节目名」信息行 */
@Composable
private fun TvBarEpgLine(
    label: String,
    program: IptvEpgProgram?,
    timeFmt: java.text.SimpleDateFormat,
    titleColor: Color,
    labelColor: Color = tvPalette.textSecondary,
    titleSp: TextUnit = 12.sp
) {
    if (program == null || program.title.isEmpty()) return
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(text = "$label: ", color = labelColor, fontSize = titleSp)
        if (program.stopTs > 0) {
            Text(
                text = "${timeFmt.format(java.util.Date(program.startTs * 1000L))} - ${timeFmt.format(java.util.Date(program.stopTs * 1000L))}  ",
                color = labelColor, fontSize = titleSp
            )
        }
        Text(
            text = program.title, color = titleColor, fontSize = titleSp, fontWeight = FontWeight.Medium,
            maxLines = 1, overflow = TextOverflow.Ellipsis
        )
    }
}

/** 共享：节目简介多行文本（desc 为空时跳过） */
@Composable
private fun TvBarDescText(program: IptvEpgProgram?, maxLines: Int = 2, color: Color = MaterialTheme.colorScheme.onSurfaceVariant) {
    val desc = program?.desc?.trim().orEmpty()
    if (desc.isEmpty()) return
    Text(
        text = desc, color = color, fontSize = 10.sp, lineHeight = 14.sp,
        maxLines = maxLines, overflow = TextOverflow.Ellipsis
    )
}

/** 共享：REC 直播红点徽章 */
@Composable
private fun TvBarRecBadge() {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(modifier = Modifier.size(6.dp).clip(androidx.compose.foundation.shape.CircleShape).background(tvPalette.danger))
        Spacer(modifier = Modifier.width(4.dp))
        Text(text = "REC", color = tvPalette.danger, fontSize = 10.sp, fontWeight = FontWeight.Bold)
    }
}

/** 底栏样式 F：双行大台标式 —— 行1 大台标+频道信息+时钟，行2 当前节目进度+下一节目+控制按钮 */
@Composable
private fun TvBottomBarStyleF(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val dateFmt = remember { java.text.SimpleDateFormat("MM月dd日 EE", java.util.Locale.CHINESE) }
    val fullTimeFmt = remember { java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()) }
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)
    val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 10.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val timePos by mpv.timePos.collectAsState()
        val duration by mpv.duration.collectAsState()
        val progress = computeTvBarProgress(currentProgram, timePos, duration)
        val nextProgram = tvBarNextProgram(currentProgram, epgList)
        val netSpeed = rememberNetSpeedText(mpv, tick)
        val posText = tvBarPosText(tick, timePos, playbackMode, showExitCatchup, fullTimeFmt)
        Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 8.dp)) {
            // 行1：大台标 + 频道信息（左） | 日期 + 时钟 + 网速（右）
            Row(verticalAlignment = Alignment.CenterVertically) {
                TvBarLogo(displayInfo, 72.dp, 40.dp, 15.sp)
                Spacer(modifier = Modifier.width(10.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        if (displayInfo.idx >= 0) {
                            Text(text = String.format("%03d", displayInfo.idx + 1), color = tvPalette.accentText, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                            Spacer(modifier = Modifier.width(5.dp))
                        }
                        Text(
                            text = displayInfo.name.ifEmpty { "未选择频道" },
                            color = oc.textPrimary, fontSize = 16.sp, fontWeight = FontWeight.Bold,
                            maxLines = 1, overflow = TextOverflow.Ellipsis
                        )
                        Spacer(modifier = Modifier.width(6.dp))
                        TvBarTags(statusTag, paused, fileLoaded)
                        Spacer(modifier = Modifier.width(4.dp))
                        TvBarBadgeTexts(mediaBadges.take(3), sp = 9.sp)
                    }
                    Spacer(modifier = Modifier.height(3.dp))
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        val range = tvBarProgramRange(currentProgram, timeFmt)
                        if (range != null) {
                            Text(text = range, color = tvPalette.textSecondary, fontSize = 11.sp)
                            Spacer(modifier = Modifier.width(6.dp))
                        }
                        Text(
                            text = currentProgram?.title?.ifEmpty { null } ?: "精彩节目",
                            color = oc.textSecondary, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis
                        )
                    }
                }
                Spacer(modifier = Modifier.width(10.dp))
                // 右侧：日期/时钟/网速 竖排
                Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(1.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(text = remember(tick) { dateFmt.format(java.util.Date(tick)) }, color = tvPalette.textSecondary, fontSize = 10.sp)
                        Spacer(modifier = Modifier.width(6.dp))
                        Text(text = posText, color = tvPalette.textTertiary, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                    }
                    if (netSpeed != null) Text(text = "↓ $netSpeed", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 10.sp)
                }
            }
            Spacer(modifier = Modifier.height(6.dp))
            // 行2：进度 + 剩余 + 控制按钮
            Row(verticalAlignment = Alignment.CenterVertically) {
                val remainText = tvBarRemainText(tick, currentProgram)
                if (progress != null) {
                    TvBarThinProgress(progress, Modifier.weight(1f))
                    Spacer(modifier = Modifier.width(8.dp))
                } else {
                    Spacer(modifier = Modifier.weight(1f))
                }
                if (remainText != null) {
                    Text(text = remainText, color = tvPalette.accentText, fontSize = 11.sp)
                    Spacer(modifier = Modifier.width(8.dp))
                }
                TvBarControls(viewModel, paused, barFocus, oc, buttonSize = 30.dp, playSize = 34.dp, iconSize = 16.dp)
            }
            // 行3：下一节目预告
            if (nextProgram != null) {
                Spacer(modifier = Modifier.height(4.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Surface(color = Color(0x22FFA500), shape = RoundedCornerShape(3.dp)) {
                        Text("下", color = tvPalette.warning, fontSize = 9.sp, fontWeight = FontWeight.Medium, modifier = Modifier.padding(horizontal = 4.dp, vertical = 1.dp))
                    }
                    Spacer(modifier = Modifier.width(5.dp))
                    Text(
                        text = "${timeFmt.format(java.util.Date(nextProgram.startTs * 1000L))} ${nextProgram.title}",
                        color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                }
            }
        }
    }
}

/** 底栏样式 G：进度优先式 —— 行1 台标+频道+媒体徽章，行2 全宽粗进度条+时间，行3 节目/下一节目+居中按钮组（类 YouTube TV） */
@Composable
private fun TvBottomBarStyleG(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val fullTimeFmt = remember { java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()) }
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 12.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val timePos by mpv.timePos.collectAsState()
        val duration by mpv.duration.collectAsState()
        val progress = computeTvBarProgress(currentProgram, timePos, duration)
        val nextProgram = tvBarNextProgram(currentProgram, epgList)
        val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)
        Column(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 18.dp, vertical = 8.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            // 行1：台标 + 频道信息（左） | 媒体徽章（右）
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                TvBarLogo(displayInfo, 64.dp, 32.dp, 13.sp)
                Spacer(modifier = Modifier.width(10.dp))
                if (displayInfo.idx >= 0) {
                    Text(text = String.format("%03d", displayInfo.idx + 1), color = tvPalette.accentText, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                    Spacer(modifier = Modifier.width(6.dp))
                }
                Text(
                    text = displayInfo.name.ifEmpty { "未选择频道" },
                    color = oc.textPrimary, fontSize = 16.sp, fontWeight = FontWeight.Bold,
                    maxLines = 1, overflow = TextOverflow.Ellipsis
                )
                Spacer(modifier = Modifier.width(8.dp))
                TvBarTags(statusTag, paused, fileLoaded)
                Spacer(modifier = Modifier.weight(1f))
                TvBarBadgeTexts(mediaBadges)
            }
            Spacer(modifier = Modifier.height(7.dp))
            // 行2：时间 + 全宽粗进度条 + 剩余
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                val posText = tvBarPosText(tick, timePos, playbackMode, showExitCatchup, fullTimeFmt)
                if (posText.isNotEmpty()) {
                    Text(text = posText, color = tvPalette.textSecondary, fontSize = 11.sp)
                    Spacer(modifier = Modifier.width(8.dp))
                }
                if (progress != null) {
                    TvBarThinProgress(progress, Modifier.weight(1f), height = 5.dp)
                    Spacer(modifier = Modifier.width(8.dp))
                } else {
                    Spacer(modifier = Modifier.weight(1f))
                }
                val remainText = tvBarRemainText(tick, currentProgram)
                if (remainText != null) Text(text = remainText, color = tvPalette.accentText, fontSize = 11.sp)
            }
            Spacer(modifier = Modifier.height(6.dp))
            // 行3：当前节目 | 下一节目（左） + 居中按钮组（右）
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.weight(1f)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        val range = tvBarProgramRange(currentProgram, timeFmt)
                        if (range != null) {
                            Text(text = range, color = tvPalette.textSecondary, fontSize = 11.sp)
                            Spacer(modifier = Modifier.width(6.dp))
                        }
                        Text(
                            text = currentProgram?.title?.ifEmpty { null } ?: "精彩节目",
                            color = oc.textSecondary, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis
                        )
                    }
                    if (nextProgram != null) {
                        Spacer(modifier = Modifier.height(2.dp))
                        Text(
                            text = "下一档 ${timeFmt.format(java.util.Date(nextProgram.startTs * 1000L))} ${nextProgram.title}",
                            color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 10.sp, maxLines = 1, overflow = TextOverflow.Ellipsis
                        )
                    }
                }
                Spacer(modifier = Modifier.width(10.dp))
                TvBarControls(
                    viewModel, paused, barFocus, oc,
                    buttonSize = 34.dp, playSize = 44.dp, iconSize = 19.dp, playIconSize = 26.dp, spacing = 10.dp
                )
            }
        }
    }
}

/** 底栏样式 H：左控制右信息式 —— 样式 D 的镜像：左侧按钮组 | 右侧三行信息（频道/节目进度/下一节目） */
@Composable
private fun TvBottomBarStyleH(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val fullTimeFmt = remember { java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()) }
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)
    val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 8.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val timePos by mpv.timePos.collectAsState()
        val duration by mpv.duration.collectAsState()
        val progress = computeTvBarProgress(currentProgram, timePos, duration)
        val nextProgram = tvBarNextProgram(currentProgram, epgList)
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 9.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            TvBarControls(viewModel, paused, barFocus, oc, buttonSize = 32.dp, playSize = 36.dp, iconSize = 18.dp)
            Spacer(modifier = Modifier.width(10.dp))
            Box(modifier = Modifier.width(1.dp).height(48.dp).background(TV_ROW_DIVIDER))
            Spacer(modifier = Modifier.width(12.dp))
            Column(modifier = Modifier.weight(1f)) {
                // 行1：台标 + 频道号 + 名 + 状态 + 徽章 | 时钟
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TvBarLogo(displayInfo, 44.dp, 24.dp, 10.sp)
                    Spacer(modifier = Modifier.width(7.dp))
                    if (displayInfo.idx >= 0) {
                        Text(text = String.format("%03d", displayInfo.idx + 1), color = tvPalette.accentText, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                        Spacer(modifier = Modifier.width(5.dp))
                    }
                    Text(
                        text = displayInfo.name.ifEmpty { "未选择频道" },
                        color = oc.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.Bold,
                        maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                    TvBarTags(statusTag, paused, fileLoaded, sp = 10.sp)
                    Spacer(modifier = Modifier.width(4.dp))
                    TvBarBadgeTexts(mediaBadges.take(3), sp = 9.sp)
                    Spacer(modifier = Modifier.weight(1f))
                    Text(
                        text = tvBarPosText(tick, timePos, playbackMode, showExitCatchup, fullTimeFmt),
                        color = tvPalette.textSecondary, fontSize = 11.sp
                    )
                }
                Spacer(modifier = Modifier.height(4.dp))
                // 行2：当前节目 + 时段 + 进度 + 剩余
                Row(verticalAlignment = Alignment.CenterVertically) {
                    val range = tvBarProgramRange(currentProgram, timeFmt)
                    if (range != null) {
                        Text(text = range, color = tvPalette.textSecondary, fontSize = 11.sp)
                        Spacer(modifier = Modifier.width(6.dp))
                    }
                    Text(
                        text = currentProgram?.title?.ifEmpty { null } ?: "精彩节目",
                        color = oc.textSecondary, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false)
                    )
                    if (progress != null) {
                        Spacer(modifier = Modifier.width(8.dp))
                        TvBarThinProgress(progress, Modifier.width(150.dp))
                    }
                    val remainText = tvBarRemainText(tick, currentProgram)
                    if (remainText != null) {
                        Spacer(modifier = Modifier.width(8.dp))
                        Text(text = remainText, color = tvPalette.accentText, fontSize = 10.sp)
                    }
                }
                // 行3：下一节目
                if (nextProgram != null) {
                    Spacer(modifier = Modifier.height(3.dp))
                    Text(
                        text = "下一档 ${timeFmt.format(java.util.Date(nextProgram.startTs * 1000L))} ${nextProgram.title}",
                        color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 10.sp, maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                }
            }
        }
    }
}

/** 底栏样式 I：三段等分式 —— 段1 台标频道（竖排）| 段2 节目进度（竖排）| 段3 时钟+控制（竖排），竖分隔线隔开 */
@Composable
private fun TvBottomBarStyleI(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val fullTimeFmt = remember { java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()) }
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)
    val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 10.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val timePos by mpv.timePos.collectAsState()
        val duration by mpv.duration.collectAsState()
        val progress = computeTvBarProgress(currentProgram, timePos, duration)
        val nextProgram = tvBarNextProgram(currentProgram, epgList)
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 9.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            // 段1：台标 + 频道号名 + 状态标签（竖排居中）
            Column(modifier = Modifier.weight(0.9f), horizontalAlignment = Alignment.CenterHorizontally) {
                TvBarLogo(displayInfo, 64.dp, 30.dp, 12.sp)
                Spacer(modifier = Modifier.height(3.dp))
                Text(
                    text = (if (displayInfo.idx >= 0) "${displayInfo.idx + 1} " else "") + displayInfo.name.ifEmpty { "未选择频道" },
                    color = oc.textPrimary, fontSize = 12.sp, fontWeight = FontWeight.Medium,
                    maxLines = 1, overflow = TextOverflow.Ellipsis
                )
                Spacer(modifier = Modifier.height(3.dp))
                TvBarTags(statusTag, paused, fileLoaded, sp = 9.sp)
            }
            Box(modifier = Modifier.width(1.dp).height(52.dp).background(TV_ROW_DIVIDER))
            Spacer(modifier = Modifier.width(10.dp))
            // 段2：当前节目+时段 / 进度+剩余 / 下一节目（竖排）
            Column(modifier = Modifier.weight(1.2f)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    val range = tvBarProgramRange(currentProgram, timeFmt)
                    if (range != null) {
                        Text(text = range, color = tvPalette.textSecondary, fontSize = 10.sp)
                        Spacer(modifier = Modifier.width(5.dp))
                    }
                    Text(
                        text = currentProgram?.title?.ifEmpty { null } ?: "精彩节目",
                        color = oc.textSecondary, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                }
                Spacer(modifier = Modifier.height(4.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    if (progress != null) {
                        TvBarThinProgress(progress, Modifier.weight(1f))
                    } else {
                        Spacer(modifier = Modifier.weight(1f))
                    }
                    val remainText = tvBarRemainText(tick, currentProgram)
                    if (remainText != null) {
                        Spacer(modifier = Modifier.width(6.dp))
                        Text(text = remainText, color = tvPalette.accentText, fontSize = 10.sp)
                    }
                }
                if (nextProgram != null) {
                    Spacer(modifier = Modifier.height(3.dp))
                    Text(
                        text = "下一档 ${timeFmt.format(java.util.Date(nextProgram.startTs * 1000L))} ${nextProgram.title}",
                        color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 9.sp, maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                }
                Spacer(modifier = Modifier.height(3.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) { TvBarBadgeTexts(mediaBadges.take(3), sp = 9.sp) }
            }
            Box(modifier = Modifier.width(1.dp).height(52.dp).background(TV_ROW_DIVIDER))
            Spacer(modifier = Modifier.width(8.dp))
            // 段3：时钟 + 控制按钮（竖排居中）
            Column(modifier = Modifier.weight(0.9f), horizontalAlignment = Alignment.CenterHorizontally) {
                Text(
                    text = tvBarPosText(tick, timePos, playbackMode, showExitCatchup, fullTimeFmt),
                    color = tvPalette.textTertiary, fontSize = 15.sp, fontWeight = FontWeight.Bold
                )
                Spacer(modifier = Modifier.height(4.dp))
                TvBarControls(viewModel, paused, barFocus, oc, buttonSize = 28.dp, playSize = 32.dp, iconSize = 15.dp, playIconSize = 18.dp, spacing = 2.dp)
            }
        }
    }
}

/** 底栏样式 J：OSD 大字式 —— 左侧居中大字频道名+节目信息+进度，右侧竖排控制按钮（换台 OSD 质感） */
@Composable
private fun TvBottomBarStyleJ(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val fullTimeFmt = remember { java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()) }
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)
    val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 14.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val timePos by mpv.timePos.collectAsState()
        val duration by mpv.duration.collectAsState()
        val progress = computeTvBarProgress(currentProgram, timePos, duration)
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            // 左侧 OSD 信息区（垂直居中三行）
            Column(modifier = Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
                // 行1：频道号（大）+ 频道名（大）+ 状态 + 徽章
                Row(verticalAlignment = Alignment.CenterVertically) {
                    if (displayInfo.idx >= 0) {
                        Text(text = String.format("%03d", displayInfo.idx + 1), color = tvPalette.accentText, fontSize = 20.sp, fontWeight = FontWeight.Bold)
                        Spacer(modifier = Modifier.width(8.dp))
                    }
                    Text(
                        text = displayInfo.name.ifEmpty { "未选择频道" },
                        color = oc.textPrimary, fontSize = 19.sp, fontWeight = FontWeight.Bold,
                        maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                    TvBarTags(statusTag, paused, fileLoaded, sp = 10.sp)
                    Spacer(modifier = Modifier.width(6.dp))
                    TvBarBadgeTexts(mediaBadges.take(3), sp = 9.sp)
                }
                Spacer(modifier = Modifier.height(3.dp))
                // 行2：当前节目 · 时段 · 时钟 · 剩余
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    val range = tvBarProgramRange(currentProgram, timeFmt)
                    if (range != null) Text(text = range, color = tvPalette.textSecondary, fontSize = 11.sp)
                    Text(
                        text = currentProgram?.title?.ifEmpty { null } ?: "精彩节目",
                        color = oc.textSecondary, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                    Text(text = "·", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 11.sp)
                    Text(
                        text = tvBarPosText(tick, timePos, playbackMode, showExitCatchup, fullTimeFmt),
                        color = tvPalette.textSecondary, fontSize = 11.sp
                    )
                    val remainText = tvBarRemainText(tick, currentProgram)
                    if (remainText != null) Text(text = remainText, color = tvPalette.accentText, fontSize = 10.sp)
                }
                Spacer(modifier = Modifier.height(4.dp))
                // 行3：居中细进度条
                if (progress != null) {
                    TvBarThinProgress(progress, Modifier.fillMaxWidth(0.7f), height = 3.dp)
                }
            }
            Spacer(modifier = Modifier.width(12.dp))
            // 右侧竖排按钮组（播放/停止/返回分屏）；TV 只读底栏不渲染
            if (!LocalTvBottomBarReadOnly.current) {
            Box(modifier = Modifier.width(1.dp).height(52.dp).background(TV_ROW_DIVIDER))
            Spacer(modifier = Modifier.width(10.dp))
            Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(2.dp)) {
                IconButton(
                    onClick = { viewModel.mpv.setPause(!paused) },
                    modifier = Modifier
                        .size(32.dp)
                        .then(if (barFocus != null) Modifier.focusRequester(barFocus) else Modifier)
                        .tvFocusBorder()
                ) {
                    Icon(if (paused) Icons.Default.PlayArrow else Icons.Default.Pause, if (paused) "播放" else "暂停", tint = oc.accent, modifier = Modifier.size(18.dp))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    IconButton(onClick = { viewModel.stopPlay() }, modifier = Modifier.size(28.dp).tvFocusBorder()) {
                        Icon(Icons.Default.Stop, "停止", tint = oc.iconTint, modifier = Modifier.size(15.dp))
                    }
                    IconButton(onClick = { viewModel.exitFullscreenOrSplit() }, modifier = Modifier.size(28.dp).tvFocusBorder()) {
                        Icon(Icons.Default.FullscreenExit, "返回分屏", tint = oc.iconTint, modifier = Modifier.size(15.dp))
                    }
                }
            }
            }
        }
    }
}

/** 底栏样式 K：控制台双行式 —— 行1 居中大按钮组，行2 台标+频道+状态 | 节目+时段+进度+时钟+剩余（样式 C 的倒置） */
@Composable
private fun TvBottomBarStyleK(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val fullTimeFmt = remember { java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()) }
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)
    val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 12.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val timePos by mpv.timePos.collectAsState()
        val duration by mpv.duration.collectAsState()
        val progress = computeTvBarProgress(currentProgram, timePos, duration)
        Column(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 8.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            // 行1：居中大按钮组
            TvBarControls(
                viewModel, paused, barFocus, oc,
                buttonSize = 36.dp, playSize = 46.dp, iconSize = 20.dp, playIconSize = 27.dp, spacing = 14.dp
            )
            Spacer(modifier = Modifier.height(6.dp))
            // 行2：台标+频道+状态+徽章 | 节目+时段+进度+时钟+剩余
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                TvBarLogo(displayInfo, 40.dp, 22.dp, 9.sp)
                Spacer(modifier = Modifier.width(7.dp))
                if (displayInfo.idx >= 0) {
                    Text(text = String.format("%03d", displayInfo.idx + 1), color = tvPalette.accentText, fontSize = 12.sp, fontWeight = FontWeight.Medium)
                    Spacer(modifier = Modifier.width(5.dp))
                }
                Text(
                    text = displayInfo.name.ifEmpty { "未选择频道" },
                    color = oc.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.Bold,
                    maxLines = 1, overflow = TextOverflow.Ellipsis
                )
                Spacer(modifier = Modifier.width(6.dp))
                TvBarTags(statusTag, paused, fileLoaded, sp = 10.sp)
                Spacer(modifier = Modifier.width(4.dp))
                TvBarBadgeTexts(mediaBadges.take(3), sp = 9.sp)
                Spacer(modifier = Modifier.weight(1f))
                val range = tvBarProgramRange(currentProgram, timeFmt)
                if (range != null) {
                    Text(text = range, color = tvPalette.textSecondary, fontSize = 10.sp)
                    Spacer(modifier = Modifier.width(6.dp))
                }
                Text(
                    text = currentProgram?.title?.ifEmpty { null } ?: "精彩节目",
                    color = oc.textSecondary, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis
                )
                if (progress != null) {
                    Spacer(modifier = Modifier.width(8.dp))
                    TvBarThinProgress(progress, Modifier.width(110.dp))
                }
                Spacer(modifier = Modifier.width(8.dp))
                Text(
                    text = tvBarPosText(tick, timePos, playbackMode, showExitCatchup, fullTimeFmt),
                    color = tvPalette.textSecondary, fontSize = 10.sp
                )
                val remainText = tvBarRemainText(tick, currentProgram)
                if (remainText != null) {
                    Spacer(modifier = Modifier.width(6.dp))
                    Text(text = remainText, color = tvPalette.accentText, fontSize = 10.sp)
                }
            }
        }
    }
}

/** 底栏样式 L：卡片网格式 —— 左信息块三行（频道/节目进度/下一节目）| 中时钟块 | 右 2x2 按钮网格 + 返回分屏 */
@Composable
private fun TvBottomBarStyleL(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val dateFmt = remember { java.text.SimpleDateFormat("MM月dd日", java.util.Locale.CHINESE) }
    val fullTimeFmt = remember { java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()) }
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)
    val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 10.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val timePos by mpv.timePos.collectAsState()
        val duration by mpv.duration.collectAsState()
        val progress = computeTvBarProgress(currentProgram, timePos, duration)
        val nextProgram = tvBarNextProgram(currentProgram, epgList)
        val netSpeed = rememberNetSpeedText(mpv, tick)
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 9.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            // 左信息块（三行）
            Column(modifier = Modifier.weight(1f)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TvBarLogo(displayInfo, 44.dp, 24.dp, 10.sp)
                    Spacer(modifier = Modifier.width(7.dp))
                    if (displayInfo.idx >= 0) {
                        Text(text = String.format("%03d", displayInfo.idx + 1), color = tvPalette.accentText, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                        Spacer(modifier = Modifier.width(5.dp))
                    }
                    Text(
                        text = displayInfo.name.ifEmpty { "未选择频道" },
                        color = oc.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.Bold,
                        maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                    TvBarTags(statusTag, paused, fileLoaded, sp = 10.sp)
                    Spacer(modifier = Modifier.width(4.dp))
                    TvBarBadgeTexts(mediaBadges.take(3), sp = 9.sp)
                }
                Spacer(modifier = Modifier.height(3.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    val range = tvBarProgramRange(currentProgram, timeFmt)
                    if (range != null) {
                        Text(text = range, color = tvPalette.textSecondary, fontSize = 11.sp)
                        Spacer(modifier = Modifier.width(6.dp))
                    }
                    Text(
                        text = currentProgram?.title?.ifEmpty { null } ?: "精彩节目",
                        color = oc.textSecondary, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false)
                    )
                    if (progress != null) {
                        Spacer(modifier = Modifier.width(8.dp))
                        TvBarThinProgress(progress, Modifier.width(110.dp))
                    }
                    val remainText = tvBarRemainText(tick, currentProgram)
                    if (remainText != null) {
                        Spacer(modifier = Modifier.width(6.dp))
                        Text(text = remainText, color = tvPalette.accentText, fontSize = 10.sp)
                    }
                }
                if (nextProgram != null) {
                    Spacer(modifier = Modifier.height(3.dp))
                    Text(
                        text = "下一档 ${timeFmt.format(java.util.Date(nextProgram.startTs * 1000L))} ${nextProgram.title}",
                        color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 10.sp, maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                }
            }
            Spacer(modifier = Modifier.width(10.dp))
            Box(modifier = Modifier.width(1.dp).height(52.dp).background(TV_ROW_DIVIDER))
            Spacer(modifier = Modifier.width(10.dp))
            // 中时钟块：大时钟 + 日期 + 网速
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text(
                    text = remember(tick) { fullTimeFmt.format(java.util.Date(tick)) },
                    color = tvPalette.textTertiary, fontSize = 16.sp, fontWeight = FontWeight.Bold
                )
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                    Text(text = remember(tick) { dateFmt.format(java.util.Date(tick)) }, color = tvPalette.textSecondary, fontSize = 9.sp)
                    if (netSpeed != null) Text(text = "↓$netSpeed", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 9.sp)
                }
            }
            Spacer(modifier = Modifier.width(10.dp))
            // 右按钮组（播放/停止 | 返回分屏）；TV 只读底栏不渲染
            if (!LocalTvBottomBarReadOnly.current) {
            Box(modifier = Modifier.width(1.dp).height(52.dp).background(TV_ROW_DIVIDER))
            Spacer(modifier = Modifier.width(8.dp))
            Column(verticalArrangement = Arrangement.spacedBy(4.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    IconButton(
                        onClick = { viewModel.mpv.setPause(!paused) },
                        modifier = Modifier
                            .size(32.dp)
                            .then(if (barFocus != null) Modifier.focusRequester(barFocus) else Modifier)
                            .tvFocusBorder()
                    ) {
                        Icon(if (paused) Icons.Default.PlayArrow else Icons.Default.Pause, if (paused) "播放" else "暂停", tint = oc.accent, modifier = Modifier.size(18.dp))
                    }
                    IconButton(onClick = { viewModel.stopPlay() }, modifier = Modifier.size(32.dp).tvFocusBorder()) {
                        Icon(Icons.Default.Stop, "停止", tint = oc.iconTint, modifier = Modifier.size(16.dp))
                    }
                }
                IconButton(onClick = { viewModel.exitFullscreenOrSplit() }, modifier = Modifier.size(32.dp).tvFocusBorder()) {
                    Icon(Icons.Default.FullscreenExit, "返回分屏", tint = oc.iconTint, modifier = Modifier.size(17.dp))
                }
            }
            }
        }
    }
}

/** 底栏样式 M：广播电视式 —— 贴底全宽渐变条：左大台标 | 中节目信息列（剩余/正在播放/下一节目/简介）| 右徽章+大时钟日期 */
@Composable
private fun TvBottomBarStyleM(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 0.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val nextProgram = tvBarNextProgram(currentProgram, epgList)
        val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)
        val remainText = tvBarRemainText(tick, currentProgram)
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            // 左：大台标 + 频道号名
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                TvBarLogo(displayInfo, 104.dp, 46.dp, 16.sp)
                Spacer(modifier = Modifier.height(3.dp))
                Text(
                    text = (if (displayInfo.idx >= 0) "${displayInfo.idx + 1} " else "") + displayInfo.name.ifEmpty { "未选择频道" },
                    color = oc.textPrimary, fontSize = 11.sp, fontWeight = FontWeight.Medium,
                    maxLines = 1, overflow = TextOverflow.Ellipsis
                )
            }
            Spacer(modifier = Modifier.width(14.dp))
            // 中：节目信息列
            Column(modifier = Modifier.weight(1.4f)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (remainText != null) Text(text = "剩余播放 $remainText", color = tvPalette.accentText, fontSize = 11.sp, fontWeight = FontWeight.Medium)
                    if (paused) TvBarTags(null, true, fileLoaded, sp = 10.sp)
                }
                Spacer(modifier = Modifier.height(3.dp))
                TvBarEpgLine("正在播放", currentProgram, timeFmt, oc.textPrimary, titleSp = 12.sp)
                Spacer(modifier = Modifier.height(2.dp))
                TvBarEpgLine("下一节目", nextProgram, timeFmt, oc.textSecondary, titleSp = 11.sp)
                Spacer(modifier = Modifier.height(3.dp))
                TvBarDescText(currentProgram, maxLines = 2)
                Spacer(modifier = Modifier.height(4.dp))
                TvBarControls(viewModel, paused, barFocus, oc, buttonSize = 26.dp, playSize = 30.dp, iconSize = 14.dp, playIconSize = 16.dp, spacing = 2.dp)
            }
            Spacer(modifier = Modifier.width(12.dp))
            // 右：媒体徽章 + 状态 + 大时钟
            Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    TvBarTags(statusTag, paused, fileLoaded, sp = 9.sp)
                    TvBarBadgeTexts(mediaBadges.take(3), sp = 9.sp)
                }
                TvBarBigClock(sp = 21.sp, alignEnd = true)
            }
        }
    }
}

/** 底栏样式 N：机顶盒 OSD 式 —— 左大台标+频道号名，右 REC+技术徽章+大时钟，底部技术参数行（分辨率/帧率/码率/网速） */
@Composable
private fun TvBottomBarStyleN(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 6.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val nextProgram = tvBarNextProgram(currentProgram, epgList)
        val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)
        val netSpeed = rememberNetSpeedText(mpv, tick)
        val posText = tvBarPosText(tick, 0.0, playbackMode, showExitCatchup, timeFmt)
        Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 8.dp)) {
            // 上区：台标频道 | EPG | 徽章+时钟
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    TvBarLogo(displayInfo, 72.dp, 38.dp, 13.sp)
                    Spacer(modifier = Modifier.height(3.dp))
                    Text(
                        text = (if (displayInfo.idx >= 0) "${displayInfo.idx + 1}. " else "") + displayInfo.name.ifEmpty { "未选择频道" },
                        color = oc.textPrimary, fontSize = 12.sp, fontWeight = FontWeight.Bold,
                        maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                }
                Spacer(modifier = Modifier.width(12.dp))
                Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    TvBarEpgLine("正在播放", currentProgram, timeFmt, oc.textPrimary, titleSp = 11.sp)
                    TvBarEpgLine("下一节目", nextProgram, timeFmt, oc.textSecondary, titleSp = 10.sp)
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        TvBarTags(statusTag, paused, fileLoaded, sp = 9.sp)
                        if (netSpeed != null) Text(text = "↓ $netSpeed", color = tvPalette.success, fontSize = 10.sp)
                        val remainText = tvBarRemainText(tick, currentProgram)
                        if (remainText != null) Text(text = remainText, color = tvPalette.accentText, fontSize = 10.sp)
                    }
                }
                Spacer(modifier = Modifier.width(10.dp))
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        if (fileLoaded && !paused) TvBarRecBadge()
                        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) { TvBarBadgeTexts(mediaBadges.take(3), sp = 9.sp) }
                    }
                    TvBarBigClock(sp = 20.sp, color = tvPalette.textPrimary)
                }
            }
            Spacer(modifier = Modifier.height(5.dp))
            // 底部技术参数行：位置时间 | 徽章全列 | 控制按钮
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (posText.isNotEmpty()) {
                    Text(text = posText, color = tvPalette.textDisabled, fontSize = 10.sp)
                    Spacer(modifier = Modifier.width(8.dp))
                }
                Row(modifier = Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(4.dp)) { TvBarBadgeTexts(mediaBadges.drop(3), sp = 9.sp) }
                TvBarControls(viewModel, paused, barFocus, oc, buttonSize = 26.dp, playSize = 30.dp, iconSize = 14.dp, playIconSize = 16.dp, spacing = 2.dp)
            }
        }
    }
}

/** 底栏样式 O：影院 EPG 卡式 —— 居中宽卡：左大台标 | 右频道名+徽章+距结束+正在播放+简介+下一节目+按钮 */
@Composable
private fun TvBottomBarStyleO(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val fullTimeFmt = remember { java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()) }
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)

    Box(modifier = Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
        GlassPanel(liquidGlass = liquidGlass, cornerRadius = 12.dp, overlayDark = true, modifier = Modifier.fillMaxWidth(0.88f)) {
            val oc = rememberPlayerOverlayColors()
            val timePos by mpv.timePos.collectAsState()
            val duration by mpv.duration.collectAsState()
            val progress = computeTvBarProgress(currentProgram, timePos, duration)
            val nextProgram = tvBarNextProgram(currentProgram, epgList)
            val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)
            val remainText = tvBarRemainText(tick, currentProgram)
            val netSpeed = rememberNetSpeedText(mpv, tick)
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 9.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                TvBarLogo(displayInfo, 80.dp, 54.dp, 14.sp)
                Spacer(modifier = Modifier.width(12.dp))
                Column(modifier = Modifier.weight(1f)) {
                    // 行1：频道名 + 状态 + 徽章 | 距结束
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            text = displayInfo.name.ifEmpty { "未选择频道" },
                            color = oc.textPrimary, fontSize = 16.sp, fontWeight = FontWeight.Bold,
                            maxLines = 1, overflow = TextOverflow.Ellipsis
                        )
                        Spacer(modifier = Modifier.width(6.dp))
                        TvBarTags(statusTag, paused, fileLoaded, sp = 9.sp)
                        Spacer(modifier = Modifier.width(6.dp))
                        TvBarBadgeTexts(mediaBadges.take(3), sp = 9.sp)
                        Spacer(modifier = Modifier.weight(1f))
                        if (remainText != null) Text(text = "距结束: $remainText", color = tvPalette.accentText, fontSize = 11.sp)
                    }
                    Spacer(modifier = Modifier.height(3.dp))
                    TvBarEpgLine("正在播放", currentProgram, timeFmt, oc.textPrimary, titleSp = 12.sp)
                    Spacer(modifier = Modifier.height(2.dp))
                    TvBarDescText(currentProgram, maxLines = 2)
                    Spacer(modifier = Modifier.height(3.dp))
                    // 行4：下一节目 | 时钟+网速+按钮
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(modifier = Modifier.weight(1f)) {
                            TvBarEpgLine("下一节目", nextProgram, timeFmt, oc.textSecondary, titleSp = 11.sp)
                            if (netSpeed != null) {
                                Spacer(modifier = Modifier.height(1.dp))
                                Text(text = "↓ $netSpeed", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 9.sp)
                            }
                        }
                        Spacer(modifier = Modifier.width(8.dp))
                        Text(
                            text = remember(tick) { fullTimeFmt.format(java.util.Date(tick)) },
                            color = tvPalette.textTertiary, fontSize = 12.sp, fontWeight = FontWeight.Medium
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        TvBarControls(viewModel, paused, barFocus, oc, buttonSize = 26.dp, playSize = 30.dp, iconSize = 14.dp, playIconSize = 16.dp, spacing = 2.dp)
                    }
                    // 底部细进度条
                    if (progress != null) {
                        Spacer(modifier = Modifier.height(4.dp))
                        TvBarThinProgress(progress, Modifier.fillMaxWidth(), height = 2.dp)
                    }
                }
            }
        }
    }
}

/** 底栏样式 P：仪表盘 OSD 式 —— 左大台标+频道+日期 | 中节目+彩色渐变进度条+下一档 | 右徽章+大时钟 */
@Composable
private fun TvBottomBarStyleP(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val dateFmt = remember { java.text.SimpleDateFormat("MM月dd日 EEEE", java.util.Locale.CHINESE) }
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 6.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val timePos by mpv.timePos.collectAsState()
        val duration by mpv.duration.collectAsState()
        val progress = computeTvBarProgress(currentProgram, timePos, duration)
        val nextProgram = tvBarNextProgram(currentProgram, epgList)
        val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)
        val remainText = tvBarRemainText(tick, currentProgram)
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            // 左：大台标 + 频道号名 + 日期
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                TvBarLogo(displayInfo, 96.dp, 48.dp, 15.sp)
                Spacer(modifier = Modifier.height(3.dp))
                Text(
                    text = (if (displayInfo.idx >= 0) "${displayInfo.idx + 1}. " else "") + displayInfo.name.ifEmpty { "未选择频道" },
                    color = oc.textPrimary, fontSize = 11.sp, fontWeight = FontWeight.Bold,
                    maxLines = 1, overflow = TextOverflow.Ellipsis
                )
                Text(
                    text = remember(tick) { dateFmt.format(java.util.Date(tick)) },
                    color = tvPalette.textSecondary, fontSize = 9.sp
                )
            }
            Spacer(modifier = Modifier.width(12.dp))
            // 中：节目 + 彩色渐变进度条 + 下一档 + 按钮
            Column(modifier = Modifier.weight(1.3f)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    val range = tvBarProgramRange(currentProgram, timeFmt)
                    if (range != null) {
                        Text(text = range, color = tvPalette.textSecondary, fontSize = 11.sp)
                        Spacer(modifier = Modifier.width(6.dp))
                    }
                    Text(
                        text = currentProgram?.title?.ifEmpty { null } ?: "精彩节目",
                        color = oc.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.Medium,
                        maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                    Spacer(modifier = Modifier.weight(1f))
                    TvBarTags(statusTag, paused, fileLoaded, sp = 9.sp)
                }
                Spacer(modifier = Modifier.height(4.dp))
                // 彩色渐变进度条（彩虹感）
                if (progress != null) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(5.dp)
                            .clip(RoundedCornerShape(2.5.dp))
                            .background(tvPalette.borderSubtle)
                    ) {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth(progress)
                                .fillMaxHeight()
                                .clip(RoundedCornerShape(2.5.dp))
                                .background(
                                    Brush.horizontalGradient(
                                        listOf(tvPalette.accentGraphic, tvPalette.info, tvPalette.success)
                                    )
                                )
                        )
                    }
                } else {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(5.dp)
                            .clip(RoundedCornerShape(2.5.dp))
                            .background(tvPalette.borderSubtle)
                    )
                }
                Spacer(modifier = Modifier.height(4.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    if (nextProgram != null) {
                        Text(
                            text = "下一档 ${timeFmt.format(java.util.Date(nextProgram.startTs * 1000L))} ${nextProgram.title}",
                            color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 10.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f)
                        )
                    } else {
                        Spacer(modifier = Modifier.weight(1f))
                    }
                    if (remainText != null) Text(text = "+$remainText", color = tvPalette.accentText, fontSize = 10.sp)
                }
                Spacer(modifier = Modifier.height(4.dp))
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    TvBarControls(viewModel, paused, barFocus, oc, buttonSize = 26.dp, playSize = 30.dp, iconSize = 14.dp, playIconSize = 16.dp, spacing = 2.dp)
                    Spacer(modifier = Modifier.weight(1f))
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) { TvBarBadgeTexts(mediaBadges, sp = 9.sp) }
                }
            }
            Spacer(modifier = Modifier.width(12.dp))
            // 右：大时钟
            TvBarBigClock(sp = 22.sp, color = tvPalette.dangerSoft)
        }
    }
}

/** 底栏样式 Q：海报卡片式 —— 居中小卡：顶部细进度条，左方形台标 | 右频道名+徽章+正在播放+简介+下一节目 | 竖排按钮 */
@Composable
private fun TvBottomBarStyleQ(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val mpv = viewModel.mpv
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)

    Box(modifier = Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
        GlassPanel(liquidGlass = liquidGlass, cornerRadius = 10.dp, overlayDark = true, modifier = Modifier.fillMaxWidth(0.62f)) {
            val oc = rememberPlayerOverlayColors()
            val timePos by mpv.timePos.collectAsState()
            val duration by mpv.duration.collectAsState()
            val progress = computeTvBarProgress(currentProgram, timePos, duration)
            val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
            val mediaBadges = TvBarMediaBadges(fileLoaded, mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), 0L)
            Column(modifier = Modifier.fillMaxWidth()) {
                // 顶部细进度条
                if (progress != null) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(2.dp)
                            .background(tvPalette.borderSubtle)
                    ) {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth(progress)
                                .fillMaxHeight()
                                .background(tvPalette.accentGraphic)
                        )
                    }
                }
                Row(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    TvBarLogo(displayInfo, 62.dp, 62.dp, 12.sp)
                    Spacer(modifier = Modifier.width(10.dp))
                    Column(modifier = Modifier.weight(1f)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(
                                text = displayInfo.name.ifEmpty { "未选择频道" },
                                color = oc.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.Bold,
                                maxLines = 1, overflow = TextOverflow.Ellipsis
                            )
                            Spacer(modifier = Modifier.width(6.dp))
                            TvBarTags(statusTag, paused, fileLoaded, sp = 9.sp)
                            Spacer(modifier = Modifier.weight(1f))
                            TvBarBadgeTexts(mediaBadges.take(3), sp = 9.sp)
                        }
                        Spacer(modifier = Modifier.height(2.dp))
                        TvBarEpgLine("正在播放", currentProgram, timeFmt, oc.textPrimary, titleSp = 11.sp)
                        Spacer(modifier = Modifier.height(1.dp))
                        TvBarDescText(currentProgram, maxLines = 1)
                        Spacer(modifier = Modifier.height(1.dp))
                        TvBarEpgLine("下一节目", tvBarNextProgram(currentProgram, epgList), timeFmt, oc.textSecondary, titleSp = 10.sp)
                    }
                    // 竖排按钮（播放/停止/返回分屏）；TV 只读底栏不渲染
                    if (!LocalTvBottomBarReadOnly.current) {
                    Spacer(modifier = Modifier.width(8.dp))
                    Column(verticalArrangement = Arrangement.spacedBy(3.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                        IconButton(
                            onClick = { viewModel.mpv.setPause(!paused) },
                            modifier = Modifier
                                .size(26.dp)
                                .then(if (barFocus != null) Modifier.focusRequester(barFocus) else Modifier)
                                .tvFocusBorder()
                        ) {
                            Icon(if (paused) Icons.Default.PlayArrow else Icons.Default.Pause, if (paused) "播放" else "暂停", tint = oc.accent, modifier = Modifier.size(15.dp))
                        }
                        IconButton(onClick = { viewModel.stopPlay() }, modifier = Modifier.size(26.dp).tvFocusBorder()) {
                            Icon(Icons.Default.Stop, "停止", tint = oc.iconTint, modifier = Modifier.size(14.dp))
                        }
                        IconButton(onClick = { viewModel.exitFullscreenOrSplit() }, modifier = Modifier.size(26.dp).tvFocusBorder()) {
                            Icon(Icons.Default.FullscreenExit, "返回分屏", tint = oc.iconTint, modifier = Modifier.size(14.dp))
                        }
                    }
                    }
                }
            }
        }
    }
}

/** 底栏样式 R：节目时间轴式 —— 左频道块 | 中三档节目时间轴（当前高亮/下一/再下一）| 右大时钟+按钮 */
@Composable
private fun TvBottomBarStyleR(
    viewModel: AppViewModel,
    displayInfo: ChannelDisplayInfo,
    paused: Boolean,
    fileLoaded: Boolean,
    videoWidth: Int,
    videoHeight: Int,
    showExitCatchup: Boolean,
    playbackMode: PlayMode,
    currentProgram: IptvEpgProgram?,
    epgList: List<IptvEpgProgram>,
    barFocus: FocusRequester? = null
) {
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    var tick by remember { mutableStateOf(0L) }
    LaunchedEffect(Unit) { while (true) { tick = System.currentTimeMillis(); delay(1000L) } }
    val timeFmt = remember { java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()) }
    val fullTimeFmt = remember { java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()) }
    val statusTag = tvBarStatusTag(fileLoaded, playbackMode, showExitCatchup)
    val mediaBadges = TvBarMediaBadges(fileLoaded, viewModel.mpv, videoWidth, videoHeight, viewModel.getCurrentPlaybackUrl(), tick)

    GlassPanel(liquidGlass = liquidGlass, cornerRadius = 10.dp, overlayDark = true) {
        val oc = rememberPlayerOverlayColors()
        val nextProgram = tvBarNextProgram(currentProgram, epgList)
        val thirdProgram = if (nextProgram != null && nextProgram.stopTs > 0) {
            epgList.firstOrNull { it.startTs >= nextProgram.stopTs && it.title.isNotEmpty() }
        } else null
        val netSpeed = rememberNetSpeedText(viewModel.mpv, tick)
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            // 左：频道块
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                TvBarLogo(displayInfo, 72.dp, 36.dp, 12.sp)
                Spacer(modifier = Modifier.height(3.dp))
                Text(
                    text = (if (displayInfo.idx >= 0) "${displayInfo.idx + 1} " else "") + displayInfo.name.ifEmpty { "未选择频道" },
                    color = oc.textPrimary, fontSize = 11.sp, fontWeight = FontWeight.Bold,
                    maxLines = 1, overflow = TextOverflow.Ellipsis
                )
                Spacer(modifier = Modifier.height(2.dp))
                TvBarTags(statusTag, paused, fileLoaded, sp = 9.sp)
            }
            Spacer(modifier = Modifier.width(10.dp))
            Box(modifier = Modifier.width(1.dp).height(56.dp).background(TV_ROW_DIVIDER))
            Spacer(modifier = Modifier.width(10.dp))
            // 中：三档节目时间轴
            Column(modifier = Modifier.weight(1.2f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                // 当前节目（高亮）
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(
                        modifier = Modifier.size(5.dp).clip(androidx.compose.foundation.shape.CircleShape).background(tvPalette.accentGraphic)
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                    val range = tvBarProgramRange(currentProgram, timeFmt)
                    Text(text = range ?: "正在播放", color = tvPalette.accentText, fontSize = 10.sp, fontWeight = FontWeight.Medium)
                    Spacer(modifier = Modifier.width(6.dp))
                    Text(
                        text = currentProgram?.title?.ifEmpty { null } ?: "精彩节目",
                        color = oc.textPrimary, fontSize = 12.sp, fontWeight = FontWeight.Bold,
                        maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f)
                    )
                    val remainText = tvBarRemainText(tick, currentProgram)
                    if (remainText != null) Text(text = remainText, color = tvPalette.accentText, fontSize = 9.sp)
                }
                // 下一档
                TvBarTimelineSlot(nextProgram, timeFmt, oc.textSecondary)
                // 再下一档
                TvBarTimelineSlot(thirdProgram, timeFmt, MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Spacer(modifier = Modifier.width(10.dp))
            Box(modifier = Modifier.width(1.dp).height(56.dp).background(TV_ROW_DIVIDER))
            Spacer(modifier = Modifier.width(8.dp))
            // 右：大时钟 + 徽章 + 网速 + 按钮
            Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(3.dp)) {
                Text(
                    text = remember(tick) { fullTimeFmt.format(java.util.Date(tick)) },
                    color = tvPalette.textTertiary, fontSize = 16.sp, fontWeight = FontWeight.Bold
                )
                Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) { TvBarBadgeTexts(mediaBadges.take(2), sp = 9.sp) }
                if (netSpeed != null) Text(text = "↓ $netSpeed", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 9.sp)
                TvBarControls(viewModel, paused, barFocus, oc, buttonSize = 26.dp, playSize = 30.dp, iconSize = 14.dp, playIconSize = 16.dp, spacing = 2.dp)
            }
        }
    }
}

/** 共享：时间轴槽位行（时段 + 节目名），无节目时显示占位 */
@Composable
private fun TvBarTimelineSlot(program: IptvEpgProgram?, timeFmt: java.text.SimpleDateFormat, titleColor: Color) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(modifier = Modifier.size(5.dp).clip(androidx.compose.foundation.shape.CircleShape).background(tvPalette.borderSubtle))
        Spacer(modifier = Modifier.width(6.dp))
        Text(
            text = program?.let { if (it.stopTs > 0) "${timeFmt.format(java.util.Date(it.startTs * 1000L))} - ${timeFmt.format(java.util.Date(it.stopTs * 1000L))}" else "" } ?: "--:-- - --:--",
            color = tvPalette.textDisabled, fontSize = 10.sp
        )
        Spacer(modifier = Modifier.width(6.dp))
        Text(
            text = program?.title?.ifEmpty { null } ?: "暂无节目预告",
            color = titleColor, fontSize = 11.sp,
            maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f)
        )
    }
}

internal fun buildTvMediaBadges(mpv: com.iptv.scanner.editor.pro.player.Player, videoWidth: Int, videoHeight: Int, playbackUrl: String = ""): List<String> {
    val result = mutableListOf<String>()
    val mediaInfo = try { mpv.getMediaInfo() } catch (_: Exception) { emptyMap() }
    // 视频编码
    mediaInfo["videoCodec"]?.takeIf { it.isNotEmpty() && it != "null" }?.let { codec ->
        result.add(codec.removePrefix("video/").removePrefix("audio/").uppercase())
    }
    // 分辨率：标准档只印档位，非标比例才印原始像素
    resolutionBadgeLabel(videoWidth, videoHeight)?.let { result.add(it) }
    // 视频比特率
    val videoBitrate = try { mpv.getPropertyInt("video-bitrate") } catch (_: Exception) { null }
    if (videoBitrate != null && videoBitrate > 0) {
        result.add(formatBitrateCompact(videoBitrate.toLong()))
    }
    // HDR
    val gamma = mediaInfo["videoGamma"]
    val primaries = mediaInfo["videoPrimaries"]
    when {
        com.iptv.scanner.editor.pro.player.ColorInferenceState.active -> result.add("HLG 推断")
        gamma == "hlg" -> result.add("HLG")
        gamma == "pq" -> result.add("HDR10")
        primaries == "bt.2020" -> result.add("HDR")
    }
    // 音频编码
    mediaInfo["audioCodec"]?.takeIf { it.isNotEmpty() && it != "null" }?.let { codec ->
        result.add(codec.removePrefix("audio/").uppercase())
    }
    // 音频声道
    val channels = try { mpv.getPropertyInt("audio-params/channels") } catch (_: Exception) { null }
    if (channels != null && channels > 0) {
        result.add(when (channels) { 1 -> "单声道"; 2 -> "立体声"; 6 -> "5.1ch"; 8 -> "7.1ch"; else -> "${channels}ch" })
    }
    // 帧率
    mediaInfo["fps"]?.takeIf { it.isNotEmpty() && it != "null" && it != "0" && it != "0.000" }?.let { fps ->
        val fpsVal = fps.toFloatOrNull()
        result.add(if (fpsVal != null) "${fpsVal.toInt()}FPS" else "${fps}FPS")
    }
    // 容器格式
    mediaInfo["containerFormat"]?.takeIf { it.isNotEmpty() && it != "null" }?.let { fmt ->
        val short = fmt.substringAfter("/").substringAfterLast(".")
        if (short.isNotEmpty()) result.add(short.uppercase())
    }
    // 协议
    if (playbackUrl.isNotEmpty()) {
        val proto = playbackUrl.substringBefore("://").lowercase()
        when (proto) {
            "http", "https" -> result.add("HTTP")
            "rtsp" -> result.add("RTSP")
            "udp", "rtp" -> result.add("UDP")
            "file" -> result.add("LOCAL")
        }
    }
    val visible = result.take(8)
    com.iptv.scanner.editor.pro.diagnostics.HlgBadgeTrace.onBadgeListBuilt("tv", visible, gamma)
    return visible
}
