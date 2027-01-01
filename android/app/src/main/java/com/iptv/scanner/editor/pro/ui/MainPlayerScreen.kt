package com.iptv.scanner.editor.pro.ui

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.content.res.Configuration
import android.media.AudioManager
import android.util.Log
import androidx.compose.runtime.key
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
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
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.draw.shadow
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AspectRatio
import androidx.compose.material.icons.filled.Brightness4
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.CropFree
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.LockOpen
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.Fullscreen
import androidx.compose.material.icons.filled.PictureInPicture
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material.icons.filled.Stop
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
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.layout
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInWindow
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.style.TextAlign
import com.iptv.scanner.editor.pro.R
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import coil.compose.AsyncImage
import kotlinx.coroutines.delay
import kotlin.math.roundToInt
import com.iptv.scanner.editor.pro.data.ReminderItem
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.data.IptvChannel
import com.iptv.scanner.editor.pro.mpv.MPVView
import com.iptv.scanner.editor.pro.mpv.MPVViewLike
import com.iptv.scanner.editor.pro.player.PlayerType
import com.iptv.scanner.editor.pro.player.ProgressHelper
import com.iptv.scanner.editor.pro.ui.ChannelTab
import com.iptv.scanner.editor.pro.ui.theme.LocalHazeState
import com.iptv.scanner.editor.pro.ui.theme.PlayerOverlayColors
import com.iptv.scanner.editor.pro.ui.theme.liquidGlassSource
import com.iptv.scanner.editor.pro.ui.theme.rememberLiquidHazeState
import com.iptv.scanner.editor.pro.ui.theme.rememberPlayerOverlayColors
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
import androidx.compose.material3.AlertDialog
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.asComposeRenderEffect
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
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.items as gridItems
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.rememberScrollState
import com.iptv.scanner.editor.pro.player.CatchupHelper
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.material3.SheetState
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material.icons.filled.Cloud
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.SwapHoriz
import java.io.File

/** 从 Compose 的 Context 向上找到宿主 Activity（亮度调节需要 Window）。 */
private fun findHostActivity(context: Context): Activity? {
    var current: Context? = context
    while (current is ContextWrapper) {
        if (current is Activity) return current
        current = current.baseContext
    }
    return current as? Activity
}

/**
 * 主播放屏：MPVView + 透明控制层 + 面板抽屉 + OSD 浮层。
 *
 * 层次结构（从底到顶）：
 * 1. MPVView（全屏视频渲染，SurfaceView，默认 Z-order：渲染在普通 View 下方，通过透明 "打孔" 显示视频）
 * 2. 透明点击层（点击切换控制层显示/隐藏，仅当无面板打开时启用）
 * 3. 控制层（顶部侧边栏按钮 + 底部 ControlPanel，仅当 controlsVisible=true 且无面板打开时显示）
 * 4. 面板层（ChannelsPanel 右抽屉 / EpgPanel 左抽屉 / MainMenuPanel 全屏覆盖）
 * 5. OSD 浮层（顶部居中，3 秒自动隐藏，最顶层确保反馈可见）
 *
 * 与 PC 端主框架对齐：
 * - 点击视频区域切换控制层
 * - 控制层显示时，顶部有 3 个面板入口（频道列表/EPG/菜单）
 * - 控制层底部是 ControlPanel（3 行布局）
 * - 面板打开时控制层自动隐藏
 */
/**
 * 视频渲染面占位状态。
 *
 * 播放页只保留一个视频宿主（[VideoSurfaceHost] 里的 AndroidView / SurfaceView），它不属于
 * 竖屏或横屏任何一棵布局树，只跟随当前布局上报的占位矩形改位置与尺寸。旋转时布局换掉、
 * 占位矩形变化，宿主只是重新 layout，Surface 走 surfaceChanged（写 android-surface-size），
 * 不会被搬进另一个父容器触发 surfaceDestroyed → surfaceCreated，画面不再黑一下。
 */
@Stable
internal class VideoSlotState {
    /** 当前布局给视频留出的矩形（窗口坐标）；null 表示布局还没量出来。 */
    var bounds by mutableStateOf<android.graphics.Rect?>(null)

    /** 视频窗口需要的圆角（px），0 表示不裁。 */
    var cornerRadiusPx by mutableFloatStateOf(0f)
}

/**
 * 布局里的「视频洞」：本身不渲染视频，只把自己的窗口矩形与圆角写给 [VideoSurfaceHost]。
 *
 * [content] 放必须盖在视频上方的交互层（单击/双击/滑动/暂停按钮等），它们仍属于当前布局树，
 * 所以焦点、手势、圆角裁剪的语义与改造前一致。
 */
@Composable
internal fun VideoSlot(
    state: VideoSlotState,
    modifier: Modifier = Modifier,
    cornerRadius: Dp = 0.dp,
    clipCorners: Boolean = true,
    content: @Composable BoxScope.() -> Unit = {}
) {
    val density = LocalDensity.current
    val shape = RoundedCornerShape(cornerRadius)
    Box(
        modifier = modifier
            .then(if (clipCorners && cornerRadius > 0.dp) Modifier.clip(shape) else Modifier)
            .onGloballyPositioned { coordinates ->
                val r = coordinates.boundsInWindow()
                val rect = android.graphics.Rect(
                    r.left.roundToInt(),
                    r.top.roundToInt(),
                    r.right.roundToInt(),
                    r.bottom.roundToInt()
                )
                if (state.bounds != rect) state.bounds = rect
                val radiusPx = if (clipCorners) with(density) { cornerRadius.toPx() } else 0f
                if (state.cornerRadiusPx != radiusPx) state.cornerRadiusPx = radiusPx
            },
        content = content
    )
}

/**
 * 全屏唯一的视频宿主：把视频 View 放在 [slot] 指定的窗口矩形上。
 *
 * 关键点：宿主在组合树里的位置永远不变（播放页根 Box 的固定一层），旋转/切分屏只改
 * offset、尺寸与圆角，所以 SurfaceView 不会 detach，Surface 只收到尺寸变化。
 */
@Composable
internal fun VideoSurfaceHost(
    slot: VideoSlotState,
    rootOrigin: () -> IntOffset,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit
) {
    val density = LocalDensity.current
    val radiusDp = with(density) { slot.cornerRadiusPx.toDp() }
    Box(
        modifier = modifier
            .offset {
                val bounds = slot.bounds
                if (bounds == null) {
                    IntOffset.Zero
                } else {
                    val origin = rootOrigin()
                    IntOffset(bounds.left - origin.x, bounds.top - origin.y)
                }
            }
            .layout { measurable, constraints ->
                val bounds = slot.bounds
                if (bounds == null) {
                    // 占位还没量出来（首帧）：先按父容器给的最大尺寸落位，下一帧再对齐
                    val placeable = measurable.measure(constraints)
                    layout(placeable.width, placeable.height) { placeable.place(0, 0) }
                } else {
                    val placeable = measurable.measure(
                        Constraints.fixed(
                            bounds.width().coerceAtLeast(0),
                            bounds.height().coerceAtLeast(0)
                        )
                    )
                    layout(placeable.width, placeable.height) { placeable.place(0, 0) }
                }
            }
            .then(
                if (slot.cornerRadiusPx > 0f) Modifier.clip(RoundedCornerShape(radiusDp)) else Modifier
            )
    ) {
        content()
    }
}

/** 竖屏播放页的环境画布（渐变底 + 三色光斑）：只做绘制，画在视频层下面。 */
@Composable
internal fun PortraitCanvasBackdrop() {
    val canvasDark = MaterialTheme.colorScheme.background.luminance() < 0.5f
    Box(
        modifier = Modifier
            .fillMaxSize()
            .drawBehind {
                drawRect(
                    androidx.compose.ui.graphics.Brush.verticalGradient(
                        listOf(tvPalette.canvasStart, tvPalette.canvasEnd)
                    )
                )
                val g = if (canvasDark) 0.32f else 0.15f
                drawCircle(
                    brush = androidx.compose.ui.graphics.Brush.radialGradient(
                        listOf(tvPalette.spotBlue.copy(alpha = g), androidx.compose.ui.graphics.Color.Transparent)
                    ),
                    radius = size.width * 0.85f,
                    center = androidx.compose.ui.geometry.Offset(size.width * 0.15f, size.height * 0.12f)
                )
                drawCircle(
                    brush = androidx.compose.ui.graphics.Brush.radialGradient(
                        listOf(tvPalette.spotPurple.copy(alpha = g * 0.85f), androidx.compose.ui.graphics.Color.Transparent)
                    ),
                    radius = size.width * 0.75f,
                    center = androidx.compose.ui.geometry.Offset(size.width * 0.95f, size.height * 0.52f)
                )
                drawCircle(
                    brush = androidx.compose.ui.graphics.Brush.radialGradient(
                        listOf(tvPalette.spotGreen.copy(alpha = g * 0.7f), androidx.compose.ui.graphics.Color.Transparent)
                    ),
                    radius = size.width * 0.7f,
                    center = androidx.compose.ui.geometry.Offset(size.width * 0.2f, size.height * 0.95f)
                )
            }
    ) {}
}

/** 横屏分屏的环境画布：与横屏首页同一套渐变底 + 三色光斑，画在视频层下面。 */
@Composable
private fun LandscapeCanvasBackdrop() {
    val canvasDark = MaterialTheme.colorScheme.background.luminance() < 0.5f
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .drawBehind {
                drawRect(
                    androidx.compose.ui.graphics.Brush.verticalGradient(
                        listOf(tvPalette.canvasStart, tvPalette.canvasEnd)
                    )
                )
                val g = if (canvasDark) 0.32f else 0.24f
                drawCircle(
                    brush = androidx.compose.ui.graphics.Brush.radialGradient(
                        listOf(tvPalette.spotBlue.copy(alpha = g), androidx.compose.ui.graphics.Color.Transparent)
                    ),
                    radius = size.width * 0.85f,
                    center = androidx.compose.ui.geometry.Offset(size.width * 0.15f, size.height * 0.12f)
                )
                drawCircle(
                    brush = androidx.compose.ui.graphics.Brush.radialGradient(
                        listOf(tvPalette.spotPurple.copy(alpha = g * 0.85f), androidx.compose.ui.graphics.Color.Transparent)
                    ),
                    radius = size.width * 0.75f,
                    center = androidx.compose.ui.geometry.Offset(size.width * 0.95f, size.height * 0.52f)
                )
                drawCircle(
                    brush = androidx.compose.ui.graphics.Brush.radialGradient(
                        listOf(tvPalette.spotGreen.copy(alpha = g * 0.7f), androidx.compose.ui.graphics.Color.Transparent)
                    ),
                    radius = size.width * 0.7f,
                    center = androidx.compose.ui.geometry.Offset(size.width * 0.2f, size.height * 0.95f)
                )
            }
    ) {}
}

/** EXO 播放器渲染视图 tag（SurfaceView/TextureView 切换时按 tag 重建子 View） */
private const val TAG_EXO_SURFACE = "exo_surface"
private const val TAG_EXO_TEXTURE = "exo_texture"

@Composable
fun MainPlayerScreen(viewModel: AppViewModel) {
    val uiMode by viewModel.uiMode.collectAsState()
    val liquidGlass by viewModel.liquidGlass.collectAsState()
    // 画中画激活期间只渲染视频层：小窗里出现任何界面元素都是整个任务窗口被缩放的残影
    val pipActive by viewModel.inPip.collectAsState()

    val controlsVisible by viewModel.controlsVisible.collectAsState()
    val channelsPanelOpen by viewModel.channelsPanelOpen.collectAsState()
    val epgPanelOpen by viewModel.epgPanelOpen.collectAsState()
    val menuPanelOpen by viewModel.menuPanelOpen.collectAsState()
    val tvUnifiedPanelOpen by viewModel.tvUnifiedPanelOpen.collectAsState()
    val fileBrowserOpen by viewModel.fileBrowserOpen.collectAsState()
    val sourceManagerOpen by viewModel.sourceManagerOpen.collectAsState()
    val playerSettingsOpen by viewModel.playerSettingsOpen.collectAsState()
    val videoSettingsOpen by viewModel.videoSettingsOpen.collectAsState()
    val audioSettingsOpen by viewModel.audioSettingsOpen.collectAsState()
    val subtitleSettingsOpen by viewModel.subtitleSettingsOpen.collectAsState()
    val subtitleSearchOpen by viewModel.subtitleSearchOpen.collectAsState()
    val playbackPanelOpen by viewModel.playbackPanelOpen.collectAsState()
    val screenshotPanelOpen by viewModel.screenshotPanelOpen.collectAsState()
    val viewSettingsOpen by viewModel.viewSettingsOpen.collectAsState()
    // 设置页「全屏底栏样式」独立选择页（横竖屏同一套弹窗，遥控器可逐项选择）
    val bottomBarStylePickerOpen by viewModel.bottomBarStylePickerOpen.collectAsState()
    val aboutPanelOpen by viewModel.aboutPanelOpen.collectAsState()
    val mappingPanelOpen by viewModel.mappingPanelOpen.collectAsState()
    val avSyncPanelOpen by viewModel.avSyncPanelOpen.collectAsState()
    val networkPanelOpen by viewModel.networkPanelOpen.collectAsState()
    val lanSyncPanelOpen by viewModel.lanSyncPanelOpen.collectAsState()
    val githubProxyPanelOpen by viewModel.githubProxyPanelOpen.collectAsState()
    val toolsPanelOpen by viewModel.toolsPanelOpen.collectAsState()
    val playerToolsOpen by viewModel.playerToolsOpen.collectAsState()
    val scanPanelOpen by viewModel.scanPanelOpen.collectAsState()
    val reminderPanelOpen by viewModel.reminderPanelOpen.collectAsState()
    val resumePanelOpen by viewModel.resumePanelOpen.collectAsState()
    val bookmarkPanelOpen by viewModel.bookmarkPanelOpen.collectAsState()
    val epgTimelineOpen by viewModel.epgTimelineOpen.collectAsState()
    val searchPanelOpen by viewModel.searchPanelOpen.collectAsState()
    val streamQualityPanelOpen by viewModel.streamQualityPanelOpen.collectAsState()
    val recentPanelOpen by viewModel.recentPanelOpen.collectAsState()
    val clipExportPanelOpen by viewModel.clipExportPanelOpen.collectAsState()
    val audioVisualizerOpen by viewModel.audioVisualizerOpen.collectAsState()
    val lyricsOpen by viewModel.lyricsOpen.collectAsState()
    val exitConfirmOpen by viewModel.exitConfirmOpen.collectAsState()
    val channelInfoOpen by viewModel.channelInfoOpen.collectAsState()
    val selectionMode by viewModel.selectionMode.collectAsState()
    val openUrlDialogOpen by viewModel.openUrlDialogOpen.collectAsState()
    val updateDialogOpen by viewModel.updateDialogOpen.collectAsState()
    val triggeredReminder by viewModel.triggeredReminder.collectAsState()
    val osd by viewModel.osd.collectAsState()
    // 零频道播放页直达订阅源管理时，让面板初始焦点落到 URL 输入框
    val sourceManagerFocusUrl by viewModel.sourceManagerFocusUrl.collectAsState()

    val player = viewModel.mpv  // 当前 Player 实例（类型为 Player 接口）
    val paused by player.paused.collectAsState()
    val fileLoaded by player.fileLoaded.collectAsState()
    val showHome by viewModel.showHome.collectAsState()
    val portraitTab by viewModel.portraitTab.collectAsState()
    // 首页频道视图（频道列表 / 电视节目单 / 音乐播放）：任务进度条的页面归属要用
    val homeView by viewModel.homeChannelView.collectAsState()
    val landscapeSidebarVisible by viewModel.landscapeSidebarVisible.collectAsState()
    val controlsPinned by viewModel.controlsPinned.collectAsState()
    val multiViewState by viewModel.multiViewState.collectAsState()
    // 应用内伪全屏：大屏设备忽略 requestedOrientation 时仍渲染横屏布局
    val forceLandscape by viewModel.forceLandscapeLayout.collectAsState()
    // 竖屏点全屏进入的横屏全屏：BACK 要回竖屏，而不是横屏分屏/首页链路
    val portraitFullscreen by viewModel.portraitFullscreen.collectAsState()
    // 统一全屏态（竖屏/横屏分屏/平板分屏进入的都是这一个）：BACK 先退出全屏回进入前的布局
    val fullscreenActive by viewModel.fullscreenActive.collectAsState()
    // 音频分类（起播入口同步写入；BACK / 布局路由都要用）
    val isAudioMode by viewModel.isAudioPlayback.collectAsState()

    // 横竖屏判定（供 BACK 处理使用；横屏 TV 风格无首页 UI）
    val isLandscape =
        androidx.compose.ui.platform.LocalConfiguration.current.orientation ==
        android.content.res.Configuration.ORIENTATION_LANDSCAPE
    /** 布局横屏 = 真实横屏 或 应用内伪全屏 */
    val layoutLandscape = isLandscape || forceLandscape

    // -----------------------------------------------------------------
    // 任务进度条的页面归属：只由「当前可见的是什么页面」决定，任务本身照旧在后台跑。
    // 播放页 / 全屏 / 多画面 / 画中画一律 HIDDEN（看片画面上不留任何任务进度）；
    // 频道列表页与节目单面板各自放行对应归属的任务（见 TaskScope）。
    // -----------------------------------------------------------------
    val taskProgressPage = when {
        pipActive || fullscreenActive || portraitFullscreen || multiViewState.active ->
            TaskProgressPage.HIDDEN
        // 节目单面板：竖屏底部弹层 / 横屏抽屉 / 节目时间线
        epgPanelOpen || epgTimelineOpen -> TaskProgressPage.EPG_PANEL
        // 频道列表面板、TV 统一侧栏、横屏侧边栏：都是频道列表的承载页
        channelsPanelOpen || tvUnifiedPanelOpen || landscapeSidebarVisible ->
            TaskProgressPage.CHANNEL_LIST
        // 横屏首页整体就是频道列表页（左宫格 + 右节目单），TV 没有独立首页
        showHome && layoutLandscape && !uiMode.isTV -> TaskProgressPage.CHANNEL_LIST
        // 竖屏首页：只有频道页算，音乐播放视图与其它页签都不显示
        showHome && !layoutLandscape && portraitTab == PortraitTab.CHANNELS &&
            homeView != HomeChannelView.MUSIC -> TaskProgressPage.CHANNEL_LIST
        else -> TaskProgressPage.HIDDEN
    }

    // 退出竖屏全屏后，等竖屏布局真正生效再移除标记，避免旋屏过渡期间闪一下分屏页
    LaunchedEffect(layoutLandscape, portraitFullscreen) {
        if (!layoutLandscape && portraitFullscreen) {
            viewModel.onPortraitLayoutVisible()
        }
    }

    // 系统返回键处理：右侧详情面板→侧边栏→退出伪全屏→退出多画面→返回首页→退出确认
    // PiP 小窗里不接管：界面层不渲染，按 BACK 交给系统默认（关闭小窗），
    // 否则会去改一个看不见的面板/退出确认状态
    BackHandler(enabled = !pipActive) {
        when {
            // 竖屏频道页标题行的搜索展开时优先收起：与点「收起」一致，不落到底下的面板/退出确认。
            // 频道页自己注册的 BackHandler 在 Crossfade 子组合里优先级低于这里，收不到 BACK。
            viewModel.channelSearchExpanded.value -> {
                viewModel._channelSearchExpanded.value = false
            }
            // 批量选择态优先退出：返回键先退出批量，再关面板/返回，退出后不残留选中
            selectionMode -> {
                viewModel.exitSelection()
            }
            LandscapeSplitDetail.stack.isNotEmpty() -> {
                // 横屏首页右侧详情面板（设置/工具 master-detail）：BACK 逐级返回（三列→两列→概览）
                LandscapeSplitDetail.pop()
            }
            landscapeSidebarVisible || channelsPanelOpen || epgPanelOpen || menuPanelOpen || tvUnifiedPanelOpen ||
            fileBrowserOpen || sourceManagerOpen || playerSettingsOpen || videoSettingsOpen ||
            audioSettingsOpen || subtitleSettingsOpen || subtitleSearchOpen || playbackPanelOpen ||
            screenshotPanelOpen || viewSettingsOpen || aboutPanelOpen || mappingPanelOpen ||
            bottomBarStylePickerOpen ||
            avSyncPanelOpen || networkPanelOpen || lanSyncPanelOpen || githubProxyPanelOpen || toolsPanelOpen || playerToolsOpen || scanPanelOpen ||
            reminderPanelOpen || resumePanelOpen || bookmarkPanelOpen || epgTimelineOpen ||
            searchPanelOpen || streamQualityPanelOpen || recentPanelOpen || clipExportPanelOpen ||
            audioVisualizerOpen || lyricsOpen || channelInfoOpen || openUrlDialogOpen -> {
                viewModel.closeAllPanels()
            }
            // 音乐播放页没有视频页的「全屏/分屏」层级：BACK 直接回频道列表（TV 走退出确认）
            isAudioMode && !showHome -> {
                if (uiMode.isTV) viewModel.showExitConfirm() else viewModel.showHomeScreen()
            }
            portraitFullscreen -> {
                // 竖屏进入的横屏全屏：BACK 退出回竖屏播放页
                viewModel.exitPortraitFullscreen()
            }
            fullscreenActive && !multiViewState.active -> {
                // 横屏分屏进入的全屏：BACK 先回分屏（伪横屏设备上也一样，不先拆掉横屏布局）
                viewModel.exitFullscreen()
            }
            forceLandscape && !isLandscape -> {
                // 伪全屏（物理竖屏 + 横屏布局）：BACK 先退出伪全屏回竖屏布局
                viewModel.setForceLandscapeLayout(false)
            }
            multiViewState.active -> {
                viewModel.exitMultiView()
            }
            !showHome -> {
                // 竖屏有首页可回；横屏（TV 风格）：全屏→分屏→首页→退出确认
                // TV 无独立首页：全屏即主页，分屏是最后一层，退回全屏后再按 BACK 进入退出确认
                // （不能重新打开侧边栏，否则 BACK 会在关/开侧边栏之间死循环）
                if (uiMode.isTV) {
                    if (viewModel.landscapeSplitMode.value) {
                        viewModel.setLandscapeSplitMode(false)
                    } else {
                        viewModel.showExitConfirm()
                    }
                } else if (layoutLandscape) {
                    if (!viewModel.landscapeSplitMode.value) {
                        // 全屏 → 回进入前的布局（分屏入口回分屏，退出后按钮不会再「点两次才退」
                        viewModel.exitFullscreenOrSplit()
                    } else {
                        viewModel.showHomeScreen()
                    }
                } else {
                    viewModel.showHomeScreen()
                }
            }
            else -> {
                if (exitConfirmOpen) {
                    viewModel.dismissExitConfirm()
                } else {
                    viewModel.showExitConfirm()
                }
            }
        }
    }

    // 兜底：横屏首页详情路由下，面板内 X（toggle）会把 open 状态残留为 true（弹窗已被
    // suppress 不显示）；离开首页进入播放页时统一清掉，避免残留弹窗在播放页突然出现
    LaunchedEffect(showHome) {
        if (!showHome) {
            viewModel.closeAllPanels()
            // 横屏首页的右侧详情栈是进程级状态：离开首页必须清空，
            // 否则进播放页后 BACK 会先被不可见的栈消费，连按多次才有反应。
            LandscapeSplitDetail.clear()
        }
    }

    // SAF 文件选择器 —— 打开播放列表（M3U/M3U8）
    val playlistLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri: Uri? ->
        if (uri != null) viewModel.importPlaylist(uri)
    }

    // SAF 文件选择器 —— 打开本地视频/音频（持久化授权，避免重启后条目失效）
    val videoLauncher = rememberLauncherForActivityResult(
        OpenDocumentPersistable()
    ) { uri: Uri? ->
        if (uri != null) viewModel.playLocalVideo(uri.toString())
    }

    // SAF 目录选择器 —— 打开本地文件夹（统一由根界面持有，其他面板通过 ViewModel 请求）
    val folderLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenDocumentTree()
    ) { uri: Uri? ->
        if (uri != null) viewModel.onLocalFolderPicked(uri)
    }
    val folderPickerRequested by viewModel.localFolderPickerRequest.collectAsState()
    LaunchedEffect(folderPickerRequested) {
        if (folderPickerRequested) {
            viewModel.consumeLocalFolderPickerRequest()
            folderLauncher.launch(null)
        }
    }

    // 空态引导等深层页面的「导入播放列表 / 播放本地音乐 / 打开本地视频」：
    // 通过 ViewModel 请求，由这里统一的 launcher 拉起系统选择器（与菜单里的入口同一套）
    val playlistPickerRequest by viewModel.playlistPickerRequest.collectAsState()
    LaunchedEffect(playlistPickerRequest) {
        val mimes = playlistPickerRequest ?: return@LaunchedEffect
        viewModel.consumePlaylistPickerRequest()
        playlistLauncher.launch(mimes)
    }
    val mediaPickerRequest by viewModel.mediaPickerRequest.collectAsState()
    LaunchedEffect(mediaPickerRequest) {
        val mimes = mediaPickerRequest ?: return@LaunchedEffect
        viewModel.consumeMediaPickerRequest()
        videoLauncher.launch(mimes)
    }

    // 主题自适应覆盖颜色
    val oc = rememberPlayerOverlayColors()


    // 文件加载完成时触发续播位置恢复（与 PC 端 _on_file_loaded 对齐）
    // 同时应用 HDR 配置（与 PC 端 _apply_hdr_on_file_loaded 对齐）
    // fileLoaded 在换台时可能被状态合并成“一直是 true”，因此额外用 fileLoadSeq 保证每次换台都重新应用
    val fileLoadSeq by viewModel.fileLoadSeq.collectAsState()
    LaunchedEffect(fileLoaded, fileLoadSeq) {
        if (fileLoaded) {
            val url = viewModel.getCurrentPlaybackUrl()
            if (url.isNotEmpty()) {
                viewModel.onFileLoadedForResume(url)
            }
            // 应用 HDR 配置（检测视频是否 HDR 并按当前模式应用）
            viewModel.applyHdrOnFileLoaded()
            // 应用持久化的视频增强（运动补偿 / 分辨率提升 / 着色器）
            viewModel.applyVideoEnhancementsOnFileLoaded()
        }
    }

    // 音频分类：起播入口（本地文件 / 频道 URL）已同步写入 isAudioPlayback；
    // 无扩展名的纯音频流在 mpv track-list 到达后回填。
    // 播放页据此直接整页路由到音乐页，不再进入视频播放页。
    val trackListJson by player.trackListJson.collectAsState()
    LaunchedEffect(fileLoaded, fileLoadSeq, trackListJson) {
        if (fileLoaded && isAudioOnlyPlayback(trackListJson, viewModel.getCurrentPlaybackUrl())) {
            viewModel.markAudioPlayback()
        }
    }

    // 所有模式初始自动隐藏控制面板（几秒后自动隐藏，避免一直显示）
    LaunchedEffect(uiMode) {
        // TV 无独立首页：_showHome 初始为 true（竖屏首页用），TV 组合后立即纠正为 false，
        // 让 DPAD 按键走全局切台/面板逻辑（而非发给不存在的首页焦点树）
        if (uiMode.isTV && viewModel.showHome.value) {
            viewModel.showPlayerScreen()
        }
        viewModel.showControlsAutoHide()
    }


    val anyPanelOpen by viewModel.anyPanelOpenFlow.collectAsState()
    val showControls = controlsVisible && !anyPanelOpen
    // 横屏全屏 chrome 是否可见：与 TvPlayerLayout 的 showOverlays 同一判据
    // （侧边栏 / 控制层 / 钉住），视频层快捷按钮跟随它显隐，不另立状态
    val landscapeChromeVisible = landscapeSidebarVisible || controlsVisible || controlsPinned

    // 横屏/TV 模式：启动时若无频道加载且无面板打开，自动弹出频道列表面板供用户选择
    // 修复：关闭自动续播后横屏启动直接进入空白播放页面的问题
    // 使用 landscapeSidebarVisible（与触控分区一致），避免 tvUnifiedPanelOpen 造成双重侧边栏
    // 仅在首次进入时触发一次，用户关闭后不再自动弹出
    // 首页（showHome）可见时不弹：首页左右双屏已提供频道选择（TV 无首页概念，不受此限制）
    val currentIdx by viewModel.currentIdx.collectAsState()
    var autoSidebarTriggered by remember { mutableStateOf(false) }
    LaunchedEffect(isLandscape, fileLoaded, currentIdx) {
        // PiP 小窗不渲染 chrome：这里若把侧边栏拉起来，退出小窗后会凭空多出一个面板
        if (pipActive) return@LaunchedEffect
        if (!autoSidebarTriggered && isLandscape && currentIdx < 0 && !fileLoaded && !multiViewState.active && (!showHome || uiMode.isTV)) {
            autoSidebarTriggered = true
            viewModel.setLandscapeSidebarVisible(true)
        }
    }

    // 旋转到竖屏时关闭横屏专属侧边栏：landscapeSidebarVisible 在 anyPanelOpen
    // 组合列表里，横屏开着侧边栏旋转到竖屏后该 flag 卡在 true（竖屏 UI 不渲染
    // 侧边栏），会让竖屏视频覆盖层被 !anyPanelOpen 条件隐藏，点击视频无法
    // 呼出暂停/全屏按钮
    LaunchedEffect(isLandscape) {
        if (!isLandscape && viewModel.landscapeSidebarVisible.value) {
            viewModel.setLandscapeSidebarVisible(false)
        }
    }

    val anyFullScreenPanel by remember {
        derivedStateOf {
            menuPanelOpen || sourceManagerOpen || playerSettingsOpen ||
                    videoSettingsOpen || audioSettingsOpen || subtitleSettingsOpen || subtitleSearchOpen ||
                    playbackPanelOpen || screenshotPanelOpen || viewSettingsOpen || aboutPanelOpen ||
                    bottomBarStylePickerOpen ||
                    mappingPanelOpen || avSyncPanelOpen || networkPanelOpen || lanSyncPanelOpen || githubProxyPanelOpen || toolsPanelOpen || playerToolsOpen || scanPanelOpen ||
                    reminderPanelOpen || resumePanelOpen || bookmarkPanelOpen ||
                    epgTimelineOpen || searchPanelOpen || streamQualityPanelOpen ||
                    recentPanelOpen || clipExportPanelOpen || audioVisualizerOpen || lyricsOpen ||
                    exitConfirmOpen || openUrlDialogOpen || updateDialogOpen ||
                    channelInfoOpen
        }
    }
    val configuration = LocalConfiguration.current
    val isPortrait = configuration.orientation == Configuration.ORIENTATION_PORTRAIT
    // 竖屏：手机竖屏观看
    // 横屏：手机横屏 + TV横屏，统一侧边栏风格，支持触控+遥控器
    val portraitSplit = isPortrait && !multiViewState.active && !forceLandscape

    // 4K 会话计数：同一 Surface 上第 2 次及以后的 4K 会话先尝试沿用原 Surface，
    // 只有确认 configure 失败（无首帧/硬解退化）才重建一次（见 AppViewModel.noteSurface4kSession）
    val sessionFileLoaded by player.fileLoaded.collectAsState()
    val sessionVideoHeight by player.videoHeight.collectAsState()

    // 旋转不再换 Surface：视频节点固定在播放页唯一的宿主里，横竖屏只改宿主的尺寸/位置，
    // Surface 走 surfaceChanged，mpv 只会收到新的 android-surface-size。原来「旋转后
    // 丢弃 MPVView 重建 Surface」的 requestSurfaceReset("rotation") 已随旧结构一并删除，
    // 4K 会话仍由下面的计数与 AppViewModel 的 4K 复用探测兜底。
    LaunchedEffect(sessionFileLoaded, sessionVideoHeight) {
        if (!sessionFileLoaded || sessionVideoHeight < 2160) return@LaunchedEffect
        viewModel.noteSurface4kSession("${viewModel.playerType.value.name}:${viewModel.currentPlaybackUrl}")
    }

    // 全局EPG预加载（竖屏+横屏统一）：频道加载后立即预加载，15秒后重试
    val globalChannels by viewModel.channels.collectAsState()
    LaunchedEffect(globalChannels.size) {
        if (globalChannels.isNotEmpty()) {
            viewModel.preloadEpgForAllChannels()
            kotlinx.coroutines.delay(15000)
            viewModel.preloadEpgForAllChannels()
        }
    }

    // 旋转兜底已删除：宿主的 Surface 在旋转前后是同一颗（只收到 surfaceChanged），
    // 不再需要「等 800ms + 采 400ms 帧号、不前进就 loadfile」这套重载兜底，
    // 也不需要旋转后恢复音量/静音（核心属性不跨 loadfile 重建）。

    // 液态玻璃：背景采样源状态（视频层标记 hazeSource，玻璃面板 hazeEffect 取景模糊）
    val hazeState = rememberLiquidHazeState()

    // 播放页根容器。层次固定为三层，不随方向变化：
    // 1) 背景层（纯绘制：竖屏画布 / 横屏分屏画布）
    // 2) 视频层（全屏唯一的宿主，Surface 从头到尾只有一颗）
    // 3) chrome 覆盖层（信息栏、控制条、侧边栏、面板、首页、音乐页…）
    // 原来按方向分两棵树、用 movableContentOf 把视频节点搬来搬去的结构已删除。
    val rootOriginState = remember { mutableStateOf(IntOffset.Zero) }
    val videoSlot = remember { VideoSlotState() }
    // 横屏分屏：与 TvSplitScreen 共用同一判定，避免背景层与实际的横屏布局不一致
    val landscapeSplitModePref by viewModel.landscapeSplitMode.collectAsState()
    // 首页可见时必须走「全屏 + 首页覆盖」这一支：分屏支不渲染首页，
    // showHome 置 true 后界面仍停在分屏页（BACK / 返回首页按钮变成死键），
    // 平板与强制手机档因此既到不了底部导航，也进不了设置。
    val landscapeSplit =
        !portraitSplit && landscapeSplitModePref && !multiViewState.active && !portraitFullscreen &&
        !showHome

    Box(
        modifier = Modifier
            .fillMaxSize()
            .onGloballyPositioned { coordinates ->
                val origin = coordinates.positionInWindow()
                rootOriginState.value = IntOffset(origin.x.roundToInt(), origin.y.roundToInt())
            }
            // 关键：不能设置不透明 background！
            // SurfaceView 默认 Z-order 在普通 View 后面，不透明 background 会遮挡视频画面
            // 黑色背景由 Activity window background + SurfaceView 自身提供
    ) {
        val playerType by viewModel.playerType.collectAsState()
        // rememberUpdatedState：确保宿主里的 update lambda 始终引用最新的 playerType
        val playerTypeUpdated = rememberUpdatedState(playerType)
        // ExoPlayer 视频渲染视图（true=SurfaceView, false=TextureView），变化时触发 update 回调重建
        val exoSurfaceView by viewModel.exoSurfaceView.collectAsState()
        val exoSurfaceViewUpdated = rememberUpdatedState(exoSurfaceView)
        // Surface 重置令牌：变化时丢弃当前 MPVView 重建一个全新 SurfaceView。
        // 4K→4K 换台已改为「先尝试原 Surface，确认失败（无首帧/硬解退化）或需要绕开
        // Realtek 0x80001000 时才重建」，不再每次换台都提前重建。
        // 令牌在根层视频宿主的 update 回调里读取，令牌一变就由 update 重建 SurfaceView
        // 在组合阶段读取，保证 update 能拿到最新值。
        val surfaceResetToken by viewModel.surfaceResetToken.collectAsState()

        // -----------------------------------------------------------------
        // 1. 底层：播放器 View 容器
        //
        // 关键设计：不使用 key(playerType) 重建视图！
        // 而是用一个 FrameLayout 容器，根据 playerType 动态切换子 View。
        // 这样切换内核时视图不会销毁重建，只是替换子 View + attachView。
        // -----------------------------------------------------------------
        val createPlayerView: (android.content.Context) -> android.view.View = { ctx ->
            // 创建容器
            val container = android.widget.FrameLayout(ctx)
            container
        }

        // update 回调：每次 playerType / 渲染视图类型 / Surface 令牌变化时执行，动态替换子 View
        val updatePlayerView: (android.view.View, Int) -> Unit = view@ { container, token ->
            if (container !is android.widget.FrameLayout) return@view
            val ctx = container.context
            val pType = playerTypeUpdated.value
            val player = viewModel.mpv

            // 检查当前容器中的子 View 是否已匹配 playerType（EXO 还需匹配渲染视图类型）
            val currentChild = container.getChildAt(0)
            val expectedExoTag = if (exoSurfaceViewUpdated.value) TAG_EXO_SURFACE else TAG_EXO_TEXTURE
            // MPVView 额外带 Surface 重置令牌：令牌变化必须换一个新的 SurfaceView
            val childMatches = when {
                currentChild is MPVViewLike -> pType == PlayerType.MPV && currentChild.asView().tag == token
                currentChild is PlayerView -> pType == PlayerType.EXO && currentChild.tag == expectedExoTag
                else -> false
            }
            if (childMatches) return@view  // 已匹配，无需切换

            // 移除旧子 View（不调用 detach/destroy，只从容器移除）
            if (currentChild != null) {
                container.removeView(currentChild)
                // Surface 复用到期：旧 MPVView 必须 destroy 走完整的 VO 释放流程
                (currentChild as? MPVViewLike)?.destroy()
                Log.i("MainPlayerScreen", "Removed old player view: ${currentChild.javaClass.simpleName}")
            }

            // 创建新子 View 并 attach
            when (pType) {
                PlayerType.MPV -> {
                    // 始终使用 SurfaceView（MPVView）。
                    // TextureView 在部分设备上 GPU vo 无法渲染（如华为 LYA-AL00），
                    // SurfaceView + mediacodec_embed 可以直接用 MediaCodec 渲染到 Surface。
                    val mpvView: MPVViewLike = MPVView(ctx)
                    val configDir = ctx.getDir("mpv_config", Context.MODE_PRIVATE).absolutePath
                    val cacheDir = ctx.cacheDir.absolutePath
                    val userPrefs = UserPrefs.getInstance()
                    try {
                        mpvView.initialize(configDir, cacheDir, vo = userPrefs.getVo(), hwdec = userPrefs.getHwdec())
                        player.attachView(mpvView)
                        Log.i("MainPlayerScreen", "MPVView attached in container")
                    } catch (e: Throwable) {
                        Log.e("MainPlayerScreen", "MPVView init failed", e)
                    }
                    val view = mpvView.asView()
                    // 标记本 View 对应的 Surface 令牌，令牌变化时 update 会把它换掉
                    view.tag = token
                    container.addView(view, android.widget.FrameLayout.LayoutParams(
                        android.widget.FrameLayout.LayoutParams.MATCH_PARENT,
                        android.widget.FrameLayout.LayoutParams.MATCH_PARENT
                    ))
                    // attachView 完成后，检查是否有待播放的 URL
                    val pendingUrl = viewModel.pendingSwitchPlayUrl.value
                    if (pendingUrl.isNotEmpty()) {
                        viewModel.clearPendingSwitchPlayUrl()
                        view.post {
                            Log.i("MainPlayerScreen", "playFile after MPV attach: $pendingUrl")
                            // 内核切换会重建 View 并重新 loadfile，旧端点可能已被代理回收；
                            // 恢复播放前强制重发 JOIN（同址也重发）
                            viewModel.fccService.resendJoin(pendingUrl)
                            viewModel.mpv.playFile(pendingUrl)
                        }
                    }
                }
                PlayerType.EXO -> {
                    val useSurface = exoSurfaceViewUpdated.value
                    val layoutRes = if (useSurface) com.iptv.scanner.editor.pro.R.layout.exo_player_surface_view
                    else com.iptv.scanner.editor.pro.R.layout.exo_player_texture_view
                    val exoView = android.view.LayoutInflater.from(ctx)
                        .inflate(layoutRes, null) as PlayerView
                    exoView.tag = if (useSurface) TAG_EXO_SURFACE else TAG_EXO_TEXTURE
                    player.attachView(exoView)
                    Log.i("MainPlayerScreen", "PlayerView (surface=$useSurface) attached in container, type=$pType")
                    container.addView(exoView, android.widget.FrameLayout.LayoutParams(
                        android.widget.FrameLayout.LayoutParams.MATCH_PARENT,
                        android.widget.FrameLayout.LayoutParams.MATCH_PARENT
                    ))
                    // attachView 完成后，检查是否有待播放的 URL
                    val pendingUrl = viewModel.pendingSwitchPlayUrl.value
                    if (pendingUrl.isNotEmpty()) {
                        viewModel.clearPendingSwitchPlayUrl()
                        exoView.post {
                            Log.i("MainPlayerScreen", "playFile after EXO attach: $pendingUrl")
                            // 同 MPV：内核切换恢复播放前强制重发 JOIN
                            viewModel.fccService.resendJoin(pendingUrl)
                            viewModel.mpv.playFile(pendingUrl)
                        }
                    }
                }
            }
        }

        val onReleasePlayer: (android.view.View) -> Unit = { container ->
            // 容器销毁时，清理子 View
            if (container is android.widget.FrameLayout) {
                for (i in 0 until container.childCount) {
                    val child = container.getChildAt(i)
                    when (child) {
                        is MPVViewLike -> child.destroy()
                        is PlayerView -> child.player = null
                    }
                }
                container.removeAllViews()
            }
            Log.i("MainPlayerScreen", "onRelease: container destroyed")
        }

        // -----------------------------------------------------------------
        // 1) 背景层：只做绘制，永远在视频层下面（SurfaceView 会把自己的区域打洞，
        //    竖屏/横屏切换只是换一层背景，不碰视频 View）
        //    PiP 小窗里不画：那里只允许出现视频
        // -----------------------------------------------------------------
        if (!pipActive) {
            if (portraitSplit) {
                Box(modifier = Modifier.fillMaxSize().systemBarsPadding()) {
                    PortraitCanvasBackdrop()
                }
            } else if (landscapeSplit) {
                LandscapeCanvasBackdrop()
            }
        }

        // -----------------------------------------------------------------
        // 2) 视频层：全屏唯一的宿主。
        // 宿主在组合树里的位置固定（播放页根 Box 的第二层），横竖屏只改它的
        // offset/尺寸/圆角（由各布局里 VideoSlot 上报），SurfaceView 不会 detach，
        // 旋转只走 surfaceChanged，不会 surfaceDestroyed → surfaceCreated。
        // -----------------------------------------------------------------
        VideoSurfaceHost(
            slot = videoSlot,
            rootOrigin = { rootOriginState.value }
        ) {
            AndroidView(
                factory = createPlayerView,
                update = { container -> updatePlayerView(container, surfaceResetToken) },
                onRelease = onReleasePlayer,
                modifier = Modifier.fillMaxSize()
            )
        }

        // 2.1) PiP 小窗：视频占满整个小窗，不加内边距/圆角。
        // 小窗比例由 setAspectRatio 按视频宽高比给定，mpv keepaspect 只留必要黑边，
        // 不会因为收起界面而拉伸或裁切。
        if (pipActive) {
            VideoSlot(state = videoSlot, modifier = Modifier.fillMaxSize())
        }

        // -----------------------------------------------------------------
        // 3) chrome 覆盖层：竖屏 / 横屏各自的信息栏、控制条、侧边栏与面板，
        // 都画在视频层上面；视频放哪儿由它们内部的 VideoSlot 占位决定。
        // PiP 小窗里整层不组合：界面骨架、覆盖按钮、底栏、标题栏、弹层、
        // 加载/提示浮层都不进小窗，退出 PiP 后随状态恢复原样重新组合。
        // -----------------------------------------------------------------
        if (!pipActive) {
        // 同窗口浮层（对话框 / 底部弹层）：宿主放在本层最后一格，浮层内容一定画在
        // 面板、底栏、OSD 之上；宿主位于 LocalHazeState 与背景内容的同一棵树里，
        // 浮层里的玻璃才能真的采样背景（独立 Dialog 窗口永远采不到）。
        val overlayLayers = rememberOverlayLayerController()
        androidx.compose.runtime.CompositionLocalProvider(
            LocalOverlayLayer provides overlayLayers,
            LocalLiquidGlass provides liquidGlass,
            LocalHazeState provides hazeState
        ) {
        // 浮层焦点闸门：浮层打开时把下层整体移出焦点搜索，遥控器不会从浮层里
        // 几何搜索到被遮住的列表；闸门只包住下层内容，宿主在它之外。
        OverlayContentGate(overlayOpen = overlayLayers.isOpen) {
        if (portraitSplit) {

                // ---- 竖屏布局（只有 chrome；画布背景与视频宿主都在根层）----
                // showHome=true 时首页 UI 覆盖播放器（不透明背景完全遮盖，但 Surface 活跃）。
                Box(modifier = Modifier.fillMaxSize().systemBarsPadding()) {
                    // 播放器 + 控制栏
                    // 整列都浮在画布上：玻璃统一走 canvas 模式（磨砂减淡，避免叠加发白）
                    androidx.compose.runtime.CompositionLocalProvider(
                        com.iptv.scanner.editor.pro.ui.theme.LocalGlassOnCanvas provides true
                    ) {
                    Column(modifier = Modifier.fillMaxSize()) {
                        PortraitInfoBarV2(viewModel = viewModel)
                        // 竖屏视频覆盖层的控制层可见性：提到视频 Box 之外，
                        // 圆角裁剪要按它决定（见下面的 clip 说明）
                        var videoControlsVisible by remember { mutableStateOf(false) }
                        // 视频占位：画布上的圆角视频窗口（边距/圆角与玻璃条一致）。
                        // 视频本体由根层的唯一宿主渲染，这里只上报位置/尺寸/圆角。
                        // API31+ SurfaceView 支持按 View outline 圆角裁剪（SurfaceFlinger 直接裁，
                        // 不走 GPU 合成）；API31 以下圆角裁剪只能靠 GPU 合成，会把 SurfaceView
                        // 从 hardware overlay / direct scan-out 拉下来，所以待机态（控制层不可见）
                        // 不叠加圆角，等控制层呼出后再裁。
                        val canOutlineClip =
                            android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S
                        VideoSlot(
                            state = videoSlot,
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 8.dp)
                                .aspectRatio(16f / 9f),
                            cornerRadius = 14.dp,
                            clipCorners = canOutlineClip || videoControlsVisible
                        ) {
                            // 竖屏视频覆盖层：单击切换控制层 + 双击全屏 + 上下滑动换台
                            if (!showHome && !anyPanelOpen) {
                                var controlsVisible by remember { mutableStateOf(false) }
                                // 把控制层可见性同步给上层的圆角裁剪判断
                                androidx.compose.runtime.SideEffect {
                                    videoControlsVisible = controlsVisible
                                }
                                var gestureHint by remember { mutableStateOf<String?>(null) }
                                val pausedState by viewModel.mpv.paused.collectAsState()
                                val haptic = androidx.compose.ui.platform.LocalHapticFeedback.current
                                val hostViewRef = androidx.compose.ui.platform.LocalView.current
                                val contextRef = hostViewRef.context
                                val hostActivity = remember(contextRef) { findHostActivity(contextRef) }
                                Box(
                                    modifier = Modifier
                                        .fillMaxSize()
                                        .pointerInput(Unit) {
                                            detectTapGestures(
                                                onTap = { controlsVisible = !controlsVisible },
                                                onDoubleTap = {
                                                    viewModel.toggleFullscreen()
                                                    controlsVisible = false
                                                }
                                            )
                                        }
                                        .pointerInput(Unit) {
                                            // 竖向手势分区：左 30% 调亮度、右 30% 调音量、中间换台。
                                            // 阈值按屏幕高度的一半折算，短滑不会误调。
                                            var totalY = 0f
                                            var triggered = false
                                            var zone = 1
                                            var startBrightness = 0.5f
                                            var startVolume = 0
                                            var lastShown = -1
                                            val activity = hostActivity
                                            val audioManager = contextRef.getSystemService(Context.AUDIO_SERVICE) as? AudioManager
                                            detectVerticalDragGestures(
                                                onDragStart = { offset ->
                                                    totalY = 0f
                                                    triggered = false
                                                    lastShown = -1
                                                    val width = size.width.coerceAtLeast(1)
                                                    zone = when {
                                                        offset.x < width * 0.30f -> 0
                                                        offset.x > width * 0.70f -> 2
                                                        else -> 1
                                                    }
                                                    if (zone == 0) {
                                                        val current = activity?.window?.attributes?.screenBrightness ?: -1f
                                                        startBrightness = if (current < 0f) 0.5f else current
                                                    } else if (zone == 2) {
                                                        startVolume = audioManager?.getStreamVolume(AudioManager.STREAM_MUSIC) ?: 0
                                                    }
                                                },
                                                onDragEnd = {
                                                    totalY = 0f
                                                    triggered = false
                                                    gestureHint = null
                                                },
                                                onDragCancel = {
                                                    totalY = 0f
                                                    triggered = false
                                                    gestureHint = null
                                                },
                                                onVerticalDrag = { change, dragAmount ->
                                                    change.consume()
                                                    totalY += dragAmount
                                                    val height = size.height.coerceAtLeast(1).toFloat()
                                                    when (zone) {
                                                        0 -> {
                                                            val value = (startBrightness - totalY / height)
                                                                .coerceIn(0.05f, 1f)
                                                            activity?.window?.let { win ->
                                                                val attrs = win.attributes
                                                                attrs.screenBrightness = value
                                                                win.attributes = attrs
                                                            }
                                                            val pct = (value * 100).toInt()
                                                            if (pct != lastShown) {
                                                                lastShown = pct
                                                                gestureHint = "亮度 $pct%"
                                                            }
                                                        }
                                                        2 -> {
                                                            val max = (audioManager?.getStreamMaxVolume(AudioManager.STREAM_MUSIC) ?: 1)
                                                                .coerceAtLeast(1)
                                                            val delta = (-totalY / height * max).toInt()
                                                            val value = (startVolume + delta).coerceIn(0, max)
                                                            if (value != lastShown) {
                                                                lastShown = value
                                                                audioManager?.setStreamVolume(AudioManager.STREAM_MUSIC, value, 0)
                                                                gestureHint = "音量 ${value * 100 / max}%"
                                                            }
                                                        }
                                                        else -> {
                                                            val threshold = 80f
                                                            if (!triggered && kotlin.math.abs(totalY) > threshold) {
                                                                triggered = true
                                                                if (totalY < 0) {
                                                                    viewModel.prevChannel()
                                                                } else {
                                                                    viewModel.nextChannel()
                                                                }
                                                                haptic.performHapticFeedback(
                                                                    androidx.compose.ui.hapticfeedback.HapticFeedbackType.LongPress)
                                                            }
                                                        }
                                                    }
                                                }
                                            )
                                        }
                                )
                                gestureHint?.let { hint ->
                                    Box(
                                        modifier = Modifier
                                            .align(Alignment.TopCenter)
                                            .padding(top = 12.dp)
                                            .clip(RoundedCornerShape(50))
                                            .background(Color(0x99000000))
                                            .padding(horizontal = 14.dp, vertical = 6.dp)
                                    ) {
                                        Text(hint, color = Color.White, fontSize = 13.sp)
                                    }
                                }
                                if (controlsVisible) {
                                    Box(
                                        modifier = Modifier
                                            .fillMaxSize()
                                            .background(Color.Black.copy(alpha = 0.3f))
                                            .clickable { controlsVisible = false }
                                    ) {
                                        IconButton(
                                            onClick = { viewModel.mpv.togglePause() },
                                            modifier = Modifier
                                                .align(Alignment.Center)
                                                .size(56.dp)
                                        ) {
                                            Icon(
                                                imageVector = if (pausedState) Icons.Default.PlayArrow else Icons.Default.Pause,
                                                contentDescription = if (pausedState) "播放" else "暂停",
                                                tint = Color.White,
                                                modifier = Modifier.size(48.dp)
                                            )
                                        }
                                    }
                                }
                                // 固定位快捷动作：画中画 / 截屏 / 全屏，视频层不再有操作菜单入口。
                                // 跟随控制层显隐：只在视频控制层（遮罩 + 中央暂停）可见时出现，
                                // 收起后一并隐藏，不再常驻压在画面上。
                                if (controlsVisible) {
                                    VideoQuickActions(
                                        viewModel = viewModel,
                                        onAction = { controlsVisible = false }
                                    )
                                }
                            }
                        }
                        // 视频下方那一行媒体徽章（H264 | 1080P | 25FPS | MP2 | HW）已去掉：
                        // 与下方「信息」页签顶部的五格（动态范围 / 分辨率 / 视频编码 / 音频编码 / 解码）
                        // 是同一批值，留一份就够；省下的高度直接给画面与下方内容区。
                        PortraitControlsV2(viewModel = viewModel)
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .weight(1f)
                        ) {
                            androidx.compose.runtime.CompositionLocalProvider(
                                LocalAptvStyle provides true,
                                com.iptv.scanner.editor.pro.ui.theme.LocalGlassOnCanvas provides true
                            ) {
                                // 面板次要文字/图标提亮（玻璃底上可读）
                                val panelScheme = MaterialTheme.colorScheme.copy(
                                    onSurfaceVariant = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.78f)
                                )
                                MaterialTheme(colorScheme = panelScheme) {
                                    PortraitPlayerDynamicContent(viewModel = viewModel)
                                }
                            }
                        }
                    }
                    }   // LocalGlassOnCanvas provider 闭合

                    if (showHome) {
                        // 首页 UI 覆盖播放器（不透明背景完全遮盖播放器）
                        Column(
                            modifier = Modifier
                                .fillMaxSize()
                                .background(MaterialTheme.colorScheme.background)
                        ) {
                            // 迷你播放器条
                            val fileLoaded2 by viewModel.mpv.fileLoaded.collectAsState()
                            val currentCh by viewModel.currentChannel.collectAsState()
                            val displayInfo by viewModel.channelDisplayInfo.collectAsState()
                            val paused2 by viewModel.mpv.paused.collectAsState()
                            // 频道播放：currentCh 不为 null；本地视频：currentCh 为 null 但 displayInfo.name 有值
                            val hasMini = fileLoaded2 && (currentCh != null || displayInfo.name.isNotEmpty())
                            if (hasMini) {
                                // Mini 条在内容区 provider 之外，需单独提供玻璃开关
                                androidx.compose.runtime.CompositionLocalProvider(
                                    LocalLiquidGlass provides liquidGlass
                                ) {
                                    MiniPlayerBar(
                                        viewModel = viewModel,
                                        // displayInfo.name 已带同名多路流的分辨率后缀，优先用它
                                        channelName = displayInfo.name.ifEmpty { currentCh?.name ?: "" },
                                        channelLogo = currentCh?.logo ?: "",
                                        groupName = currentCh?.group ?: "",
                                        isPaused = paused2,
                                        onClick = { viewModel.showPlayerScreen() },
                                        onPlayPause = { viewModel.mpv.togglePause() }
                                    )
                                }
                            }
                            // 内容区域（iOS 式淡入淡出转场）
                            // 内容延伸到底部，底部 tab 栏悬浮其上 —— tab 栏对滚动内容实时真模糊
                            // 液态玻璃采样源只挂内容 Box：hazeEffect（tab 栏）必须不在 source 子树内
                            // 注意：不可挂到视频宿主上 —— 视频是 SurfaceView，采样不到画面，
                            // 且会让 Haze 节点跨方向重新注册
                            // 宽度必须自己撑满：本 Box 里只有「内容」是 matchParentSize（不参与定尺寸），
                            // 另一个子项是条件显示的悬浮底栏。底栏一旦隐藏（整页二级页/推入页/面板
                            // 打开时 HomePageLayer.isOpen 为真），就没有任何子项再给出尺寸，Box 的宽度
                            // 会塌成 0，导致被 matchParentSize 撑开的内容区——画布与整个 Crossfade 内容
                            // ——一起变成 0 宽，二级页表现为整页空白、只剩外层背景色。
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .weight(1f)
                            ) {
                                Box(
                                    modifier = Modifier
                                        .matchParentSize()
                                        .liquidGlassSource(hazeState)
                                ) {
                                    // 环境背景画布：深/浅主题渐变底 + 三色环境光斑。
                                    // 5 个 tab 页面的玻璃卡在此画布上只做磨砂透出，不再各自带底色
                                    val canvasDark = MaterialTheme.colorScheme.background.luminance() < 0.5f
                                    Box(
                                        modifier = Modifier
                                            .matchParentSize()
                                            .drawBehind {
                                                drawRect(
                                                    androidx.compose.ui.graphics.Brush.verticalGradient(
                                                        listOf(tvPalette.canvasStart, tvPalette.canvasEnd)
                                                    )
                                                )
                                                // 浅色画布光斑需更明显：白底上淡光斑易被吞没，玻璃无内容可透会失去质感
                                                val g = if (canvasDark) 0.32f else 0.24f
                                                drawCircle(
                                                    brush = androidx.compose.ui.graphics.Brush.radialGradient(
                                                        listOf(tvPalette.spotBlue.copy(alpha = g), androidx.compose.ui.graphics.Color.Transparent)
                                                    ),
                                                    radius = size.width * 0.85f,
                                                    center = androidx.compose.ui.geometry.Offset(size.width * 0.15f, size.height * 0.12f)
                                                )
                                                drawCircle(
                                                    brush = androidx.compose.ui.graphics.Brush.radialGradient(
                                                        listOf(tvPalette.spotPurple.copy(alpha = g * 0.85f), androidx.compose.ui.graphics.Color.Transparent)
                                                    ),
                                                    radius = size.width * 0.75f,
                                                    center = androidx.compose.ui.geometry.Offset(size.width * 0.95f, size.height * 0.52f)
                                                )
                                                drawCircle(
                                                    brush = androidx.compose.ui.graphics.Brush.radialGradient(
                                                        listOf(tvPalette.spotGreen.copy(alpha = g * 0.7f), androidx.compose.ui.graphics.Color.Transparent)
                                                    ),
                                                    radius = size.width * 0.7f,
                                                    center = androidx.compose.ui.geometry.Offset(size.width * 0.2f, size.height * 0.95f)
                                                )
                                            }
                                    ) {}
                                    androidx.compose.runtime.CompositionLocalProvider(
                                        LocalAptvStyle provides true,
                                        // 覆盖全部 5 个竖屏 tab 内容：玻璃卡片/按钮组件统一读取开关
                                        LocalLiquidGlass provides liquidGlass,
                                        // 画布模式：玻璃卡磨砂减淡，只透上面的环境画布
                                        com.iptv.scanner.editor.pro.ui.theme.LocalGlassOnCanvas provides true
                                    ) {
                                        val aptvScheme = MaterialTheme.colorScheme.copy(
                                            primary = tvPalette.accentGraphic,
                                            onPrimary = tvPalette.accentOn,
                                            primaryContainer = tvPalette.accentFill.copy(alpha = 0.15f),
                                            onPrimaryContainer = tvPalette.accentText,
                                            // 玻璃页面上次要文字提亮，保证磨砂底上的可读性
                                            onSurfaceVariant = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.78f),
                                        )
                                        MaterialTheme(colorScheme = aptvScheme) {
                                            androidx.compose.animation.Crossfade(
                                                targetState = portraitTab,
                                                animationSpec = androidx.compose.animation.core.tween(durationMillis = 200),
                                                label = "portraitTab"
                                            ) { tab ->
                                                when (tab) {
                                                    PortraitTab.CHANNELS -> PortraitListScreen(
                                                        viewModel = viewModel,
                                                        playlistLauncher = playlistLauncher,
                                                        videoLauncher = videoLauncher
                                                    )
                                                    PortraitTab.FAVORITES -> PortraitFavoritesScreen(
                                                        viewModel = viewModel,
                                                        playlistLauncher = playlistLauncher,
                                                        videoLauncher = videoLauncher
                                                    )
                                                    PortraitTab.CONFIG -> PortraitConfigScreen(
                                                        viewModel = viewModel,
                                                        playlistLauncher = playlistLauncher
                                                    )
                                                    PortraitTab.TOOLS -> PortraitToolsScreen(
                                                        viewModel = viewModel,
                                                        videoLauncher = videoLauncher
                                                    )
                                                    PortraitTab.SETTINGS -> PortraitSettingsContent(viewModel = viewModel)
                                                }
                                            }
                                        }
                                    }
                                }
                                // 悬浮底部 tab 栏：提供 HazeState 以启用背后内容的实时真模糊。
                                // 有页面层压在上面（整页二级页 / 设置推入页 / 面板弹层）时整条不显示：
                                // 判定只看「页面层是否打开」，跟着页面的进出组合自动切换，
                                // 页面滑入 / 退出的整段转场里底栏都不会从下面闪出来。
                                if (!HomePageLayer.isOpen && !overlayLayers.isOpen) {
                                    Box(modifier = Modifier.align(Alignment.BottomCenter)) {
                                        androidx.compose.runtime.CompositionLocalProvider(LocalHazeState provides hazeState) {
                                            PortraitBottomTabBar(viewModel = viewModel)
                                        }
                                    }
                                }
                            }
                        }
                    }
                    // 音频：整页音乐播放器覆盖视频页（视频 Surface 仍挂载，音频继续播放）
                    if (isAudioMode && !showHome) {
                        MusicPlayerPage(
                            viewModel = viewModel,
                            isTv = uiMode.isTV,
                            onBack = {
                                if (uiMode.isTV) viewModel.toggleTvUnifiedPanel()
                                else viewModel.showHomeScreen()
                            },
                            onStop = {
                                viewModel.stopPlay()
                                if (!uiMode.isTV) viewModel.showHomeScreen()
                            },
                            modifier = Modifier.fillMaxSize()
                        )
                    }
                }
            } else {
                // ---- 横屏模式（手机横屏 + TV横屏统一）----
                // 三种横屏 chrome 都只声明视频占位，视频本体仍由根层唯一宿主渲染。
                when {
                    // ---- 多画面模式：网格铺满全屏（主画面占位 + 副画面 ExoPlayer）+ 侧边栏/底栏 ----
                    multiViewState.active -> TvPlayerLayout(
                        viewModel = viewModel,
                        videoSlot = {
                            MultiViewOverlay(
                                state = multiViewState,
                                videoSlotState = videoSlot,
                                getSubPlayer = { idx -> viewModel.getSubPlayer(idx) },
                                onViewportClick = { idx ->
                                    viewModel.setFocusedViewport(idx)
                                },
                                onViewportClose = { idx -> viewModel.removeFromMultiView(idx) },
                                onToggleMute = { idx -> viewModel.toggleMultiViewMute(idx) },
                                onExit = { viewModel.exitMultiView() }
                            )
                        },
                        homeOverlay = false
                    )

                    landscapeSplit -> TvSplitScreen(
                        viewModel = viewModel,
                        videoSlotState = videoSlot
                    )

                    // ---- 单画面全屏：沉浸式侧边栏 + 底栏 ----
                    else -> Box(modifier = Modifier.fillMaxSize()) {
                        TvPlayerLayout(
                            viewModel = viewModel,
                            videoSlot = {
                                Box(modifier = Modifier.fillMaxSize()) {
                                    VideoSlot(state = videoSlot, modifier = Modifier.fillMaxSize())
                                    // 手机横屏 / 竖屏进全屏：右侧竖排补上画中画与截屏，
                                    // 全屏与其余操作由底栏承接，避免两组按钮压在一起。
                                    // 与控制层（侧边栏 / 底栏 / 钉住）同进同退，收起后不再常驻。
                                    // TV 不加：遥控器走底栏与菜单，覆盖按钮不可聚焦反而挡画面。
                                    if (!uiMode.isTV && landscapeChromeVisible) {
                                        VideoQuickActions(
                                            viewModel = viewModel,
                                            compact = true
                                        )
                                    }
                                }
                            },
                            homeOverlay = showHome && !uiMode.isTV
                        )
                        // 音频：整页音乐播放器覆盖全屏 / 分屏（视频 Surface 仍挂载，音频继续播放）
                        if (isAudioMode && !showHome) {
                            MusicPlayerPage(
                                viewModel = viewModel,
                                isTv = uiMode.isTV,
                                onBack = {
                                    if (uiMode.isTV) viewModel.toggleTvUnifiedPanel()
                                    else viewModel.showHomeScreen()
                                },
                                onStop = {
                                    viewModel.stopPlay()
                                    if (!uiMode.isTV) viewModel.showHomeScreen()
                                },
                                modifier = Modifier
                                    .fillMaxSize()
                                    .systemBarsPadding()
                            )
                        }
                        // 横屏首页：左右双屏（左宫格 + 右EPG + 玻璃TAB），覆盖在播放层上
                        // （播放器保持组合树中，Surface 不销毁，与竖屏首页策略一致）
                        // TV 无独立首页：直接进入全屏模式（全屏自带频道列表/菜单/底栏）
                        if (showHome && !uiMode.isTV) {
                            // DPI 自适应缩放（基准 900dp、下限 0.60）：
                            // 手机横屏/小平板进一步缩小整页 UI 提升内容密度，TV 端 ≥900dp 不缩放
                            val homeOrigDensity = androidx.compose.ui.platform.LocalDensity.current
                            val homeDpiScale = (configuration.screenHeightDp / 900f).coerceIn(0.60f, 1f)
                            androidx.compose.runtime.CompositionLocalProvider(
                                androidx.compose.ui.platform.LocalDensity provides androidx.compose.ui.unit.Density(
                                    homeOrigDensity.density * homeDpiScale,
                                    homeOrigDensity.fontScale
                                )
                            ) {
                                LandscapeHomeScreen(
                                    viewModel = viewModel,
                                    playlistLauncher = playlistLauncher,
                                    videoLauncher = videoLauncher,
                                    hazeState = hazeState
                                )
                            }
                        }
                    }
                }
            }

        // 主菜单 — PHONE 全屏覆盖 / TV 侧边栏风格右侧菜单
        if (menuPanelOpen) {
            MainMenuPanel(viewModel = viewModel)
        }

        // TV 端频道列表（侧边栏风格左侧面板：分组 + 频道 + EPG + 描述）
        if (tvUnifiedPanelOpen) {
            val origDensity = androidx.compose.ui.platform.LocalDensity.current
            val dpiScale = (configuration.screenHeightDp / 720f).coerceIn(0.70f, 1f)
            val scaledDensity = androidx.compose.ui.unit.Density(origDensity.density * dpiScale, origDensity.fontScale)
            androidx.compose.runtime.CompositionLocalProvider(androidx.compose.ui.platform.LocalDensity provides scaledDensity) {
                TvUnifiedPanel(viewModel = viewModel)
            }
        }

        // 频道列表面板（菜单 → 频道列表）
        // 渲染在 TvUnifiedPanel 之后，覆盖在视频之上；自带的 PanelHeader 提供关闭按钮
        if (channelsPanelOpen) {
            ChannelsPanel(viewModel = viewModel)
        }

        // 频道卡片长按菜单：全局只挂一份，竖屏/平板/TV 各列表共用同一份菜单状态
        ChannelContextMenuHost(viewModel = viewModel)

        // 节目单面板：竖屏用底部弹层玻璃样式，横屏/TV 保持左侧抽屉
        if (epgPanelOpen) {
            if (isLandscape) {
                EpgPanel(viewModel = viewModel)
            } else {
                PortraitEpgBottomSheet(viewModel = viewModel)
            }
        }

        // 文件浏览器（全屏覆盖，SAF 不可用时的替代方案）
        if (fileBrowserOpen) {
            FileBrowserPanel(viewModel = viewModel)
        }

        // 文件夹扫描完成后的「播放全部 / 添加到列表」确认弹窗
        LocalFolderActionDialog(viewModel = viewModel)

        // 订阅源管理：横屏首页（平板/手机横屏）没有 master-detail 路由承接这个面板，
        // 必须放在下面的「横屏首页走右侧详情区」守卫之外，否则首页空态的「添加订阅源」
        // 与菜单里的「订阅源管理」只切了状态、界面上什么都不出现（表现为点击没反应）。
        if (sourceManagerOpen) {
            SettingsFullPage(onDismiss = { viewModel.toggleSourceManager() }) {
                SourceManagerPanel(viewModel = viewModel, focusUrlInput = sourceManagerFocusUrl)
            }
        }

        // 全屏底栏样式选择页（设置 → 常规）
        if (bottomBarStylePickerOpen) {
            SettingsFullPage(onDismiss = { viewModel.toggleBottomBarStylePicker() }) {
                BottomBarStylePanel(viewModel = viewModel)
            }
        }

        // 横屏（真实横屏）首页：设置/工具子面板渲染到右侧详情区（LandscapeSplitDetail），
        // 不再弹中央 Dialog；竖屏/伪横屏/播放页保持弹窗行为
        if (!(isLandscape && showHome)) {
        // 播放器设置
        if (playerSettingsOpen) {
            SettingsFullPage(onDismiss = { viewModel.togglePlayerSettings() }) {
                PlayerSettingsPanel(viewModel = viewModel)
            }
        }

        // 视频设置
        if (videoSettingsOpen) {
            SettingsFullPage(onDismiss = { viewModel.toggleVideoSettings() }) {
                VideoSettingsPanel(viewModel = viewModel)
            }
        }

        // 音频设置
        if (audioSettingsOpen) {
            SettingsFullPage(onDismiss = { viewModel.toggleAudioSettings() }) {
                AudioSettingsPanel(viewModel = viewModel)
            }
        }

        // 字幕设置
        if (subtitleSettingsOpen) {
            SettingsFullPage(onDismiss = { viewModel.toggleSubtitleSettings() }) {
                SubtitleSettingsPanel(viewModel = viewModel)
            }
        }
        if (subtitleSearchOpen) {
            PortraitPanelDialog(onDismiss = { viewModel.toggleSubtitleSearchPanel() }) {
                SubtitleSearchPanel(viewModel = viewModel)
            }
        }

        // 播放设置
        if (playbackPanelOpen) {
            SettingsFullPage(onDismiss = { viewModel.togglePlaybackPanel() }) {
                PlaybackPanel(viewModel = viewModel)
            }
        }

        // 截图
        if (screenshotPanelOpen) {
            SettingsFullPage(onDismiss = { viewModel.toggleScreenshotPanel() }) {
                ScreenshotPanel(viewModel = viewModel)
            }
        }

        // 视图设置
        if (viewSettingsOpen) {
            SettingsFullPage(onDismiss = { viewModel.toggleViewSettings() }) {
                ViewSettingsPanel(viewModel = viewModel)
            }
        }

        // 关于
        if (aboutPanelOpen) {
            SettingsFullPage(onDismiss = { viewModel.toggleAboutPanel() }) {
                AboutPanel(viewModel = viewModel)
            }
        }

        // 频道映射
        if (mappingPanelOpen) {
            SettingsFullPage(onDismiss = { viewModel.toggleMappingPanel() }) {
                MappingPanel(viewModel = viewModel)
            }
        }

        // A/V 同步监控
        if (avSyncPanelOpen) {
            SettingsFullPage(onDismiss = { viewModel.toggleAvSyncPanel() }) {
                AvSyncPanel(viewModel = viewModel)
            }
        }

        // 网络增强
        if (networkPanelOpen) {
            SettingsFullPage(onDismiss = { viewModel.toggleNetworkPanel() }) {
                NetworkPanel(viewModel = viewModel)
            }
        }

        // 局域网同步（独立入口：主菜单 / 设置 → 网络 → 局域网同步）
        if (lanSyncPanelOpen) {
            SettingsFullPage(onDismiss = { viewModel.toggleLanSyncPanel() }) {
                LanSyncPanel(viewModel = viewModel)
            }
        }

        // GitHub 加速代理（设置 → 网络）
        if (githubProxyPanelOpen) {
            SettingsFullPage(onDismiss = { viewModel.toggleGithubProxyPanel() }) {
                GithubProxyPanel(viewModel = viewModel)
            }
        }

        // 工具
        if (toolsPanelOpen) {
            PortraitPanelDialog(onDismiss = { viewModel.toggleToolsPanel() }) {
                ToolsPanel(viewModel = viewModel)
            }
        }

        // 播放工具（截图/切片/EPG时间线/搜索/提醒等，从控制条 MoreVert 按钮进入）
        if (playerToolsOpen) {
            PortraitPanelDialog(onDismiss = { viewModel.togglePlayerToolsPanel() }) {
                PlayerToolsPanel(viewModel = viewModel)
            }
        }

        // URL 范围扫描
        if (scanPanelOpen) {
            PortraitPanelDialog(onDismiss = { viewModel.toggleScanPanel() }) {
                ScanPanel(viewModel = viewModel)
            }
        }

        // 节目提醒管理
        if (reminderPanelOpen) {
            PortraitPanelDialog(onDismiss = { viewModel.toggleReminderPanel() }) {
                ReminderPanel(viewModel = viewModel)
            }
        }

        // 续播位置管理
        if (resumePanelOpen) {
            PortraitPanelDialog(onDismiss = { viewModel.toggleResumePanel() }) {
                ResumePanel(viewModel = viewModel)
            }
        }

        // 书签管理
        if (bookmarkPanelOpen) {
            PortraitPanelDialog(onDismiss = { viewModel.toggleBookmarkPanel() }) {
                BookmarkPanel(viewModel = viewModel)
            }
        }

        // EPG 时间线视图
        if (epgTimelineOpen) {
            PortraitPanelDialog(onDismiss = { viewModel.toggleEpgTimelinePanel() }) {
                EpgTimelinePanel(viewModel = viewModel)
            }
        }

        // 全局搜索
        if (searchPanelOpen) {
            PortraitPanelDialog(onDismiss = { viewModel.toggleSearchPanel() }) {
                SearchPanel(viewModel = viewModel)
            }
        }

        // 流质量检测
        if (streamQualityPanelOpen) {
            PortraitPanelDialog(onDismiss = { viewModel.toggleStreamQualityPanel() }) {
                StreamQualityPanel(viewModel = viewModel)
            }
        }

        // 最近打开
        if (recentPanelOpen) {
            PortraitPanelDialog(onDismiss = { viewModel.toggleRecentPanel() }) {
                RecentFilesPanel(viewModel = viewModel)
            }
        }

// 切片导出
if (clipExportPanelOpen) {
    SettingsFullPage(onDismiss = { viewModel.toggleClipExportPanel() }) {
        ClipExportPanel(viewModel = viewModel)
    }
}

// 音频可视化
if (audioVisualizerOpen) {
    SettingsFullPage(onDismiss = { viewModel.toggleAudioVisualizer() }) {
        AudioVisualizerPanel(viewModel = viewModel)
    }
}

// 歌词
if (lyricsOpen) {
    SettingsFullPage(onDismiss = { viewModel.toggleLyricsPanel() }) {
        LyricsPanel(viewModel = viewModel)
    }
}
        }   // 横屏首页 suppress 面板弹窗闭合（设置/工具子面板走右侧详情路由）

        // 提醒触发弹窗（节目即将开始时弹出，全屏遮罩）
        if (triggeredReminder != null) {
            ReminderPopup(
                reminder = triggeredReminder!!,
                onAccept = { viewModel.acceptTriggeredReminder() },
                onDismiss = { viewModel.dismissTriggeredReminder() }
            )
        }

        // 打开网络流 URL 对话框（AlertDialog，独立 window，自身控制可见性）
        // 横屏首页：入口已路由到右侧详情（OpenUrlPanelContent），不再弹窗
        if (!(isLandscape && showHome)) {
            OpenUrlDialog(viewModel = viewModel)
        }

        // 新版本更新提示对话框（发现新版本时自动弹出，也可从"关于"面板手动触发）
        UpdateDialog(viewModel = viewModel)

        // 存储权限说明（首次启动未授予共享目录权限时提示，可拒绝后继续用私有目录）
        StoragePermissionDialog(viewModel = viewModel)

        // 退出确认对话框（BACK 键退出时提示：立即退出 / 进入 PiP）
        ExitConfirmDialog(viewModel = viewModel)

        // 滤镜未生效提示：回读 vf/hwdec-current 后仍没挂上时，由用户确认是否切换解码方式
        FilterSupportDialog(viewModel = viewModel)

        // DLNA 投屏设备面板（信息栏/底部栏"投屏"按钮触发）
        DlnaCastPanel(viewModel = viewModel)

        // 频道信息详情对话框（信息栏"信息"按钮触发）
        if (channelInfoOpen) {
            ChannelInfoDialog(viewModel = viewModel)
        }

        // -----------------------------------------------------------------
        // 5. 任务进度提示：订阅源刷新 / 节目单拉取 / 预览图批量生成
        // OSD 在竖屏不渲染，这类耗时操作的进度只能由这条提示承担；完成后自动收起。
        // 形态是左下角一小条胶囊（宽度跟文字走），不横跨列表、不压在列表中间；
        // 竖屏悬浮底栏与 TV 底栏都在下方，底边留出与以前相同的高度让开，
        // 因此竖屏与电视看到的是同一个角落位置（TvLayout 无需改动）。
        // 只挂「页面允许」时才显示：把当前页面归属交给进度条自己判定，
        // 播放页 / 全屏 / 其它页签拿到的是一次空归属，不会有任何残留。
        // -----------------------------------------------------------------
        AppTaskProgressBar(
            viewModel = viewModel,
            page = taskProgressPage,
            modifier = Modifier
                .align(Alignment.BottomStart)
                .padding(start = 12.dp, bottom = 96.dp)
        )

        // -----------------------------------------------------------------
        // 6. OSD 浮层（顶部居中，最顶层）— 竖屏模式下不显示
        // -----------------------------------------------------------------
        if (!portraitSplit) {
        AnimatedVisibility(
            visible = osd != null,
            enter = fadeIn(),
            exit = fadeOut(),
            modifier = Modifier.align(Alignment.TopCenter)
        ) {
            osd?.let { info ->
                OsdView(
                    title = info.title,
                    subtitle = info.subtitle,
                    extra = info.extra
                )
            }
        }
        }
        }   // OverlayContentGate 闭合：浮层自己不受焦点闸门影响
        // 同窗口浮层宿主：放在最后，保证画在所有面板/底栏/OSD 之上；
        // 它仍在 LocalLiquidGlass + LocalHazeState 的 provider 之内，
        // 浮层里的玻璃才拿得到采样源。
        OverlayLayerHost(controller = overlayLayers)
        }   // CompositionLocalProvider（浮层宿主 + 液态玻璃开关 + HazeState）闭合
        }   // if (!pipActive)：PiP 小窗不组合任何 chrome
    }
}

// -----------------------------------------------------------------
// 顶部信息条 + 面板入口按钮
