package com.iptv.scanner.editor.pro

import android.app.PictureInPictureParams
import android.media.AudioManager
import android.os.Build
import android.os.Bundle
import android.util.Log
import android.view.KeyEvent
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.runtime.collectAsState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.runtime.getValue
import androidx.lifecycle.lifecycleScope
import com.iptv.scanner.editor.pro.mpv.MpvController
import com.iptv.scanner.editor.pro.ui.AppViewModel
import com.iptv.scanner.editor.pro.ui.ScreenSaverOverlay
import com.iptv.scanner.editor.pro.ui.MainPlayerScreen
import com.iptv.scanner.editor.pro.ui.SplashScreen
import com.iptv.scanner.editor.pro.ui.UiMode
import com.iptv.scanner.editor.pro.ui.UiModePreference
import com.iptv.scanner.editor.pro.ui.theme.IptvTheme
import com.iptv.scanner.editor.pro.ui.theme.PaletteLoader
import androidx.compose.material3.MaterialTheme
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.filterIsInstance
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import com.iptv.scanner.editor.pro.ui.InitState
import com.iptv.scanner.editor.pro.ui.*
import com.iptv.scanner.editor.pro.ui.tv.BackAction
import com.iptv.scanner.editor.pro.ui.tv.ExitConfirmBack
import com.iptv.scanner.editor.pro.ui.tv.FocusRecovery
import com.iptv.scanner.editor.pro.ui.tv.FocusRecoveryAction
import com.iptv.scanner.editor.pro.ui.tv.FocusRecoveryInput
import com.iptv.scanner.editor.pro.ui.tv.TvBackInput
import com.iptv.scanner.editor.pro.ui.tv.TvKeyPolicy
import com.iptv.scanner.editor.pro.ui.tv.TvMenuWindowLayer
import com.iptv.scanner.editor.pro.ui.tv.TvOverlay

/**
 * Compose 主入口 Activity。
 *
 * 替换原 [MainActivity]（Java + WebView 三层架构），改为：
 * - Jetpack Compose 原生 UI（无 WebView）
 * - Chaquopy 直调 Python（无 HTTP 服务）
 * - MPVView 作为 AndroidView 嵌入（保留 mpv 渲染）
 *
 * 生命周期：
 * - onCreate → 初始化 ViewModel → setContent（IptvTheme 包裹）
 *   - initState == Idle/Initializing/Failed → SplashScreen
 *   - initState == Ready → MainPlayerScreen
 * - onUserLeaveHint → 自动进入 PiP（如果正在播放）
 * - onDestroy → 当前播放器 stop+detach + MpvController 兜底 detach（移除 EventObserver）
 *
 * TV 模式 DPAD 按键处理（onKeyDown）：
 * - DPAD_UP/DOWN → 上一/下一频道
 * - DPAD_LEFT/RIGHT → 直播模式：切换面板（左=EPG，右=频道列表）
 *                     回看/时移/本地视频：seek ±10 秒
 * - DPAD_CENTER/ENTER → 短按打开统一面板，长按显示控制层
 * - MENU（KEYCODE_MENU=82）→ 关闭当前面板再开主菜单
 * - BACK → 关闭面板 → 退出回看/时移 → 退出
 * - STOP → 退出回看/时移（恢复直播）或停止播放
 *
 * 媒体键处理（TV 和 PHONE 模式通用，不受面板状态影响）：
 * - MEDIA_PLAY/PAUSE/PLAY_PAUSE → 播放控制
 * - MEDIA_NEXT/PREVIOUS → 切换频道
 * - MEDIA_STOP → 停止播放
 * - MEDIA_STEP_FORWARD/FAST_FORWARD → 快进 30 秒
 * - MEDIA_STEP_BACKWARD/REWIND → 快退 30 秒
 * - VOLUME_MUTE → 静音切换
 */
class MainActivityCompose : ComponentActivity() {

    companion object {
        private const val TAG = "MainActivityCompose"
        // 触控区域边界（占屏幕比例）
        private const val LEFT_REGION_BOUND = 0.3f
        private const val RIGHT_REGION_BOUND = 0.7f
        // 底部热区占屏幕高度 20%：0.85 时手机横屏仅约 62dp，比底栏本身还矮，
        // 点击底栏上半部落进中央区被误判为暂停
        private const val BOTTOM_REGION_BOUND = 0.80f
        private const val SIDEBAR_CLOSE_BOUND = 0.82f
        // 触控阈值
        private const val SLIDE_THRESHOLD = 80f
        private const val TOUCH_SLOP = 40f
        private const val LONG_PRESS_TIMEOUT_MS = 500L
        // 多画面退出按钮区域（px）
        private const val EXIT_BUTTON_WIDTH = 300f
        private const val EXIT_BUTTON_HEIGHT = 120f
        // 右侧主菜单面板总宽（dp）：130一级列 + 1分隔 + 150二级列 + 16右边距
        private const val MENU_PANEL_WIDTH_DP = 297f
    }

    /** OK 键长按标记：长按显示控制层，跳过短按逻辑（打开统一面板） */
    private var okKeyLongPressed = false

    /** 屏保退出时被吞掉按下的按键码（-1 表示无），用于同时吞掉配对的 ACTION_UP */
    private var screenSaverKeyCode = -1

    /** 触控滑动检测：记录 ACTION_DOWN 坐标，ACTION_UP 时判断是否为滑动 */
    private var touchDownX = 0f
    private var touchDownY = 0f
    private var touchDownTime = 0L
    private val touchSlop = TOUCH_SLOP

    /** 全屏竖滑分区：0=左侧亮度，1=中间换台，2=右侧音量 */
    private var touchZone = 1
    /** 本次手势起点的亮度/音量：按累计位移直接换算绝对值，重复计算不会叠加 */
    private var touchStartBrightness = 0.5f
    private var touchStartVolume = 0
    private var touchMaxVolume = 1
    /** 最近一次提示的百分比，避免同一数值重复刷 OSD */
    private var touchLastFeedback = -1

    /**
     * 最近一次「单击/按键唤醒 OSD」的时间戳。
     * 双击的第二下会落在 OSD 已可见的分支上，若无此判断会把刚唤出的 OSD 立刻收起，
     * 表现为「双击彻底唤不出 OSD」。350ms 内的后续点击只算唤醒，不再执行收起/暂停。
     */
    private var lastOsdWakeAt = 0L

    /** 横屏模式判断：横屏统一用侧边栏风格布局，支持触控+遥控器 */
    private fun isLandscapeMode(): Boolean {
        return resources.configuration.orientation == android.content.res.Configuration.ORIENTATION_LANDSCAPE
    }

    /** TV 模式判断：结合 UiMode 状态（含 leanback/forceTvMode/无触屏检测），避免手机横屏误判为 TV */
    private fun isTvMode(): Boolean = viewModel.uiMode.value == UiMode.TV

    /**
     * 平板模式判断：强制平板（含电视上手动切到平板）。
     * 平板上遥控器/方向键要走 Compose 焦点系统，但保留触摸布局语义（底栏可点、首页有独立页）。
     */
    private fun isTabletMode(): Boolean = viewModel.uiMode.value == UiMode.TABLET

    /**
     * 零频道首启引导是否可见：TV 全屏播放页、无任何面板、且后端确实没有任何频道。
     * 与 TvLayout 里 TvEmptyGuide 的组合条件保持一致（同一判据，避免按键与画面错位）。
     */
    private fun isZeroChannelGuideVisible(): Boolean =
        isTvMode() && isFullscreenPlayback() && viewModel.isZeroChannelState() && !viewModel.tvPanelOpen

    /**
     * 全屏播放页判断：左右侧边栏与全屏底栏仅在全屏布局可呼出。
     * 分屏模式（分屏首页/分屏播放页）下返回 false；多画面布局属于全屏形态，返回 true。
     * 与 TvPlayerLayout 的 useSplit = splitModePref && !multiActive 对齐。
     */
    private fun isFullscreenPlayback(): Boolean {
        return !viewModel.landscapeSplitMode.value || viewModel.multiViewState.value.active
    }

    /**
     * BACK 策略输入快照：一次读取所有相关状态，交给纯策略 [TvKeyPolicy] 决策。
     * 与下方 onKeyDown 的现有 BACK 链一一对应（顺序即优先级）。
     */
    private fun tvBackInput(): TvBackInput = TvBackInput(
        exitConfirmOpen = viewModel.exitConfirmOpen.value,
        exitConfirmInWindow = viewModel.exitConfirmBackGate.isInWindow(),
        stylePickerOpen = viewModel.stylePickerOpen.value,
        pageLayerOpen = isPageLayerOpen(),
        menuEntriesFocused = viewModel.menuPanelOpen.value && TvMenuWindowLayer.columnOnEntries.value,
        panelOpen = viewModel.anyPanelOpen,
        controlsVisible = isControlsLayerVisible(),
        multiViewActive = viewModel.multiViewState.value.active,
        catchupOrTimeshift = viewModel.playbackState.value.mode.isCatchupOrTimeshift,
        portraitFullscreen = viewModel.portraitFullscreen.value,
        showHome = viewModel.showHome.value,
        splitMode = viewModel.landscapeSplitMode.value,
        tvMode = isTvMode(),
        landscape = isLandscapeMode()
    )

    /**
     * 底栏控制层是否真的可收起：只在播放页存在（悬浮底栏是播放页的覆盖层）。
     *
     * 首页关闭设置类面板时 [AppViewModel.showControlsAutoHide] 同样会置位 controlsVisible，
     * 但首页根本没有这条底栏；不排除的话 BACK 会在一个看不见的层上白按一次
     * （二级页 → 设置页 → 空按 → 退出确认），与「回一级、再回设置页、之后才退出确认」不符。
     */
    private fun isControlsLayerVisible(): Boolean =
        !viewModel.showHome.value && viewModel.controlsVisible.value

    /**
     * 按键分发路径上是否有「页面层」压在最上面：整页二级页（[SettingsFullPage]）、
     * 横屏首页右侧详情栈，以及同窗口浮层（对话框 / 底部弹层，[OverlayLayerDepth]）。
     * 这三类层都不在 anyPanelOpen 那份面板布尔里。
     */
    private fun isPageLayerOpen(): Boolean =
        SettingsFullPageLayer.isOpen || LandscapeSplitDetail.stack.isNotEmpty() ||
            OverlayLayerDepth.isOpen

    /**
     * 把 BACK 交回 Compose 的返回链（onBackPressedDispatcher），与滑动返回手势走同一条链路。
     *
     * 按键分发不经过 Compose 的 BackHandler，页面层又不在面板布尔里：不显式转交的话，
     * 同一个 BACK 在手势下逐级回退、在返回键/遥控器下却直接关面板或弹退出确认。
     * 只有在确实有页面层可退时才转交，其余层级仍走下面原有的 if 链。
     */
    private fun tryPushBackToComposePages(): Boolean {
        if (!isPageLayerOpen()) return false
        if (!onBackPressedDispatcher.hasEnabledCallbacks()) return false
        onBackPressedDispatcher.onBackPressed()
        return true
    }

    /**
     * TvKeyPolicy 影子运行：只比对"策略决定"与"现有实现实际走的层"，不改任何行为。
     * 线上出现 match=false 时，说明策略表与 if 链已经漂移，应先修策略再谈切换执行体。
     */
    private fun shadowBackDecision(policy: BackAction, legacy: BackAction) {
        Log.i(TAG, "BACK shadow: policy=$policy legacy=$legacy match=${policy == legacy}")
    }

    /**
     * 首页宫格的方向键兜底：先交给 Compose 焦点系统，未被消费时按统一判据
     * （[FocusRecovery]）决定是"归零到宫格首卡"还是"原地保持"。
     *
     * 始终返回 true：边缘无候选也必须消费按键，不能穿透到 onKeyDown 的全局
     * 换台/seek（那正是"首页按方向键莫名其妙换台"的来源）。
     */
    private fun dispatchHomeGridKey(kc: Int, event: KeyEvent): Boolean {
        val handled = super.dispatchKeyEvent(event)
        if (!handled) {
            // 列表/宫格最后一行再按 DOWN：Compose 焦点搜索没有候选，事件不消费。
            // 平板 / 强制手机档没有全局换台兜底，这里必须显式把焦点交给底部导航，
            // 否则焦点锁在列表里出不去，底栏的「设置」页签永远够不到。
            if (kc == KeyEvent.KEYCODE_DPAD_DOWN && tryEscapeToBottomNav(panelGuard = true)) return true
            val treeHasFocus = viewModel.homeGridTreeHasFocus
            val decision = FocusRecovery.decide(
                FocusRecoveryInput(treeHasFocus = treeHasFocus, directionalOrConfirm = true)
            )
            Log.i(
                TAG,
                "home grid DPAD unhandled: treeHasFocus=$treeHasFocus decision=$decision" +
                    " by ${KeyEvent.keyCodeToString(kc)}"
            )
            if (decision == FocusRecoveryAction.RESET_TO_PRIMARY) {
                viewModel.requestHomeFocusReset()
            }
        }
        return true
    }

    /**
     * 列表边缘把焦点交给底部导航（底栏页签）。
     *
     * [panelGuard] 为 true 时只在没有面板/详情栈时生效：面板自身的滚动列表到末尾按 DOWN
     * 不该把焦点偷到背后的底栏上。
     */
    private fun tryEscapeToBottomNav(panelGuard: Boolean): Boolean {
        if (panelGuard && (viewModel.anyPanelOpen || LandscapeSplitDetail.stack.isNotEmpty())) return false
        if (!BottomNavFocusEntry.request()) return false
        Log.i(TAG, "DPAD_DOWN at list edge: focus escaped to bottom nav")
        return true
    }

    /**
     * 遥控器打开/关闭主菜单：MENU 键与分屏页短按 OK 共用同一套互斥处理
     * （有别的面板先收掉再开菜单；频道列表开着时先关列表）。
     */
    private fun toggleMainMenuFromRemote() {
        when {
            viewModel.menuPanelOpen.value -> {
                viewModel.closeAllPanels()
            }
            viewModel.landscapeSidebarVisible.value -> {
                // 频道列表打开时，MENU键关闭频道列表再开设置菜单
                viewModel.setLandscapeSidebarVisible(false)
                viewModel.toggleMenuPanel()
            }
            viewModel.anyPanelOpen -> {
                viewModel.closeAllPanels()
                viewModel.toggleMenuPanel()
            }
            else -> {
                viewModel.toggleMenuPanel()
            }
        }
    }

    /**
     * 窗口底色 Drawable：全程复用同一个实例。
     *
     * 每次重组都 `ColorDrawable(...)` + `setBackgroundDrawable(...)` 会反复触发窗口
     * relayout，窗口层可能被标成不透明，SurfaceView（视频层）会被整层裁掉。
     */
    private val windowBgDrawable = android.graphics.drawable.ColorDrawable(
        android.graphics.Color.TRANSPARENT
    )

    /** 按应用内 themeMode 直接指定窗口底色（不依赖 values-night 的系统暗色判定）。 */
    private fun applyWindowBackground(themeMode: String) {
        PaletteLoader.ensureLoaded(applicationContext)
        val dark = when (themeMode) {
            "light" -> false
            "system" -> (resources.configuration.uiMode and
                android.content.res.Configuration.UI_MODE_NIGHT_MASK) ==
                android.content.res.Configuration.UI_MODE_NIGHT_YES
            else -> true
        }
        val palette = if (dark) PaletteLoader.dark() else PaletteLoader.light()
        window.setBackgroundDrawable(
            android.graphics.drawable.ColorDrawable(palette.window.toArgb())
        )
        androidx.core.view.WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = !dark
            isAppearanceLightNavigationBars = !dark
        }
    }

    @Suppress("DEPRECATION")
    private val viewModel: AppViewModel by viewModels {
        AppViewModel.factory(application)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // 启用 edge-to-edge（沉浸式布局）：让内容绘制到状态栏/导航栏后面。
        // Android 15 (targetSdk 35) 已强制此行为，旧版本需主动调用以保持一致。
        // 视频播放器全屏沉浸（延伸到状态栏后），控制层/面板通过 systemBarsPadding 避让系统栏。
        enableEdgeToEdge()
        Log.i(TAG, "onCreate")

        // 首帧窗口底色：必须在 setContent 之前按「应用内 themeMode」选定。
        // values-night/styles.xml 的 windowBackground 只看系统暗色开关，
        // 系统深色 + 应用浅色时启动阶段会透出 #0A0A14（反之亦然）。
        applyWindowBackground(viewModel.themeMode.value)

        // 处理外部文件打开（intent-filter 文件关联）
        handleIntent(intent)

        // 注入 PiP 回调（ViewModel 不能直接调用 Activity 方法）
        viewModel.onEnterPip = { enterPipManual() }
        // 注入全屏切换回调（竖屏→强制横屏，横屏→跟随传感器）
        viewModel.onToggleFullscreen = { toggleFullscreen() }
        // 注入退出竖屏全屏回调（转回竖屏并恢复自动旋转）
        viewModel.onExitPortraitFullscreen = { leavePortraitFullscreen() }

        // 界面模式 → 屏幕方向：手动指定 TV / 平板必须横屏。
        // 之前只切了布局分支，没锁方向，手机竖屏下会渲染竖屏页面且切不出去（死界面）。
        applyUiModeOrientation(viewModel.uiModePref.value)
        lifecycleScope.launch {
            viewModel.uiModePref.collect { applyUiModeOrientation(it) }
        }

        // Android 13+ 通知运行时授权：EPG 节目提醒的后台系统通知依赖它；
        // 拒绝后仅影响后台提醒，应用内弹窗不受影响
        if (android.os.Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)
                != android.content.pm.PackageManager.PERMISSION_GRANTED
        ) {
            registerForActivityResult(
                androidx.activity.result.contract.ActivityResultContracts.RequestPermission()
            ) { granted ->
                Log.i(TAG, "POST_NOTIFICATIONS granted=$granted")
            }.launch(android.Manifest.permission.POST_NOTIFICATIONS)
        }

        setContent {
            val themeMode by viewModel.themeMode.collectAsState()
            IptvTheme(themeMode = themeMode) {
                // 系统栏图标随主题走：只依赖 enableEdgeToEdge 的 auto 会跟随系统暗色，
                // 应用内切浅色后状态栏/导航栏仍是白图标，看起来像「主题没切干净」
                val darkTheme = com.iptv.scanner.editor.pro.ui.theme.isDarkTheme()
                // 窗口底色必须跟随「应用内主题模式」，不能只靠 values-night/styles.xml：
                // 那份 windowBackground 由系统暗色开关决定，车机系统是深色时，应用内切浅色
                // 后窗口底色仍是 #0A0A14，Compose 任何透出的区域（启动屏、边到边、过渡帧）都是黑的。
                //
                // 只在底色真正变化时设一次，并复用同一个 Drawable：放在 SideEffect 里
                // 每次重组都 new 一个再 set，等于持续改窗口底色、反复触发窗口 relayout，
                // 窗口层可能被标成不透明，SurfaceView（视频层）被整层裁掉 → 只有声音没画面。
                val windowBg = MaterialTheme.colorScheme.background.toArgb()
                androidx.compose.runtime.LaunchedEffect(windowBg) {
                    if (windowBgDrawable.color != windowBg) {
                        windowBgDrawable.setColor(windowBg)
                        // PhoneWindow 对同一个 Drawable 实例会提前 return，先清再设强制重新应用
                        window.setBackgroundDrawable(null)
                        window.setBackgroundDrawable(windowBgDrawable)
                    }
                }
                androidx.compose.runtime.SideEffect {
                    androidx.core.view.WindowCompat.getInsetsController(window, window.decorView).apply {
                        isAppearanceLightStatusBars = !darkTheme
                        isAppearanceLightNavigationBars = !darkTheme
                    }
                }
                val initState by viewModel.initState.collectAsState()
                // 遥控器形态（电视）全局只有这一处判断：所有页面的输入框都从这里知道
                // 「聚焦只高亮、按 OK 才进入编辑」，手机 / 平板照旧点进即可输入。
                val uiMode by viewModel.uiMode.collectAsState()
                androidx.compose.runtime.CompositionLocalProvider(
                    com.iptv.scanner.editor.pro.ui.theme.LocalTvRemoteInput provides uiMode.isTV
                ) {
                Box(modifier = Modifier.fillMaxSize()) {
                    when (initState) {
                        is InitState.Ready -> MainPlayerScreen(viewModel)
                        else -> SplashScreen(viewModel)
                    }
                    // 屏保覆盖层：未激活时内部直接 return，不采样、不占帧
                    ScreenSaverOverlay(viewModel)
                }
                }
            }
        }

        // 监听初始化完成，自动恢复上次播放的频道（如果有）
        lifecycleScope.launch {
            viewModel.initState
                .filterIsInstance<InitState.Ready>()
                .distinctUntilChanged()
                .collect { state ->
                    Log.i(TAG, "Init Ready, channels=${state.status.channelsTotal}")
                    // 恢复上次播放的频道：等待 channels 加载完成（startInitialization 已触发 loadChannels）
                    if (state.status.channelsTotal > 0 && viewModel.currentIdx.value < 0) {
                        // 大 M3U 冷启动 5 秒内可能还没解析完：订阅 channels 首次非空，
                        // 而不是固定轮询 5 秒后放弃（否则黑屏且不自动起播）。
                        kotlinx.coroutines.withTimeoutOrNull(30_000L) {
                            viewModel.channels.first { it.isNotEmpty() }
                        }
                        if (viewModel.channels.value.isNotEmpty() && viewModel.currentIdx.value < 0) {
                            // 优先按 URL 恢复上次播放的频道；未开启续播时仅横屏（TV 风格）
                            // 回退播放第一个频道，竖屏停留首页由用户自行选台。
                            // TV 无独立首页，即使物理方向上报竖屏也必须自动起播，避免启动黑屏。
                            val isLandscape = resources.configuration.orientation ==
                                android.content.res.Configuration.ORIENTATION_LANDSCAPE
                            viewModel.restoreLastChannel(
                                autoPlayFirstFallback = isLandscape || viewModel.uiMode.value.isTV
                            )
                            Log.i(TAG, "Auto-restored last channel")
                        }
                    }
                }
        }

        // 保持屏幕常亮：视频加载后避免系统进入屏保/休眠（TV 端长时间播放必备）。
        // 根因：Android TV 系统默认在一段时间无操作后触发屏保（Daydream/Standby），
        // 视频播放类 APP 必须主动设置 FLAG_KEEP_SCREEN_ON 阻止系统熄屏。
        // fileLoaded=true（视频已加载，含播放/暂停状态）→ 屏幕常亮
        // fileLoaded=false（未加载/已停止）→ 清除 FLAG，允许系统正常休眠
        // 注：StateFlow 本身已去重（distinctUntilChanged 对 StateFlow 是 no-op）
        lifecycleScope.launch {
            viewModel.mpv.fileLoaded
                .collect { loaded ->
                    if (loaded) {
                        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                        Log.i(TAG, "Keep screen on: video loaded")
                    } else {
                        window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                        Log.i(TAG, "Allow screen sleep: no video loaded")
                    }
                }
        }
    }

    /**
     * TV 模式 DPAD 按键处理。
     *
     * 与 PC 端键盘快捷键对齐：
     * - 方向键：DPAD_UP/DOWN 切换频道，DPAD_LEFT/RIGHT 切换面板
     * - 确认键：短按打开统一面板，长按显示控制层
     * - MENU 键：主菜单
     * - BACK：关闭面板 / 退出
     *
     * PHONE 模式下也处理部分按键（BACK、MENU），方便外接键盘测试。
     */
    /** 横屏触控处理 */
    override fun dispatchTouchEvent(ev: android.view.MotionEvent): Boolean {
        // PiP 小窗里只有视频：不接分区手势，避免在小窗上误调亮度/音量或换台
        if (viewModel.inPip.value) return super.dispatchTouchEvent(ev)
        // 同窗口浮层（对话框 / 底部弹层）打开时，整段手势都交给 Compose：
        // 下面的分区路由是电视语义（点空白=唤醒控制层、左右边缘=呼出面板），
        // 会把浮层按钮上的点击当成「点空白」吞掉；点遮罩关闭仍由浮层自己处理。
        if (OverlayLayerDepth.isOpen) return super.dispatchTouchEvent(ev)
        // 零频道首启引导（TV 模式的首启页）：整屏就是可点的入口卡片组，此时没有任何
        // 视频 chrome 可唤醒。下面的分区路由是遥控器语义（点空白=唤醒控制层、左右边缘=
        // 呼出面板），会把卡片上的点击当成「点空白」：DOWN 已经交给 Compose，UP 却被这里
        // 消费掉，一次点击永远凑不齐一对，表现为遥控器 OK 正常、手指点卡片没反应。
        // 判据与按键路由的 isZeroChannelGuideVisible() 同源，引导页在场时整段手势交给 Compose。
        if (isZeroChannelGuideVisible()) return super.dispatchTouchEvent(ev)
        // 本函数在未命中 Compose 控件时，末尾还要自己再派发一次，这里记住是否已经派发过
        var deliveredToCompose = false
        // 伪全屏（如大屏设备不跟随 requestedOrientation）物理仍是竖屏，
        // 但界面已经是横屏全屏布局，触控也必须走同一套横屏分区逻辑。
        if (isLandscapeMode() || viewModel.forceLandscapeLayout.value) {
            val multiActive = viewModel.multiViewState.value.active
            // 横屏首页（左右双屏）：全 Compose 触控，不做分区呼出/暂停拦截
            if (viewModel.showHome.value && !multiActive) return super.dispatchTouchEvent(ev)
            // 触屏设备（手机/平板）：全屏 chrome 与电视共用，但下面的分区路由是电视语义
            // （点空白=唤醒/收起控制层、左右边缘=呼出面板），会把落在控制层按钮、右侧菜单项、
            // 快捷动作上的点击一并吞掉，表现为「全屏里按钮和菜单点不动，只能遥控器操作」。
            // 这里先让 Compose 判定这一下是否命中可交互控件（按钮/菜单项/列表），命中就把
            // 整段手势交给 Compose；没命中才继续走原来的分区逻辑（点空白唤醒、竖滑调亮度音量）。
            // 多画面例外：视口本身可点，长按移除与点空视口加台仍由本函数兜底。
            // TV 档不走这里，遥控器逻辑保持原样。
            if (!isTvMode() && !multiActive) {
                deliveredToCompose = true
                // Compose 命中可交互控件（按钮/菜单项/列表/弹窗）就会消费这一颗，整段手势都不再拦截
                if (super.dispatchTouchEvent(ev)) return true
            }
            if (ev.action == android.view.MotionEvent.ACTION_DOWN) {
                Log.v(TAG, "dispatchTouchEvent: ACTION_DOWN x=${ev.x}, y=${ev.y}, multiActive=$multiActive")
            }
            when (ev.action) {
                android.view.MotionEvent.ACTION_DOWN -> {
                    touchDownX = ev.x
                    touchDownY = ev.y
                    touchDownTime = System.currentTimeMillis()
                    // 全屏竖滑分区：左 30% 亮度、中间换台、右 30% 音量
                    val w = resources.displayMetrics.widthPixels
                    touchZone = when {
                        ev.x < w * LEFT_REGION_BOUND -> 0
                        ev.x > w * RIGHT_REGION_BOUND -> 2
                        else -> 1
                    }
                    touchLastFeedback = -1
                    if (touchZone == 0) {
                        val current = window.attributes.screenBrightness
                        touchStartBrightness = if (current in 0f..1f) current else 0.5f
                    } else if (touchZone == 2) {
                        val am = getSystemService(AUDIO_SERVICE) as? AudioManager
                        touchMaxVolume = (am?.getStreamMaxVolume(AudioManager.STREAM_MUSIC) ?: 1)
                            .coerceAtLeast(1)
                        touchStartVolume = am?.getStreamVolume(AudioManager.STREAM_MUSIC) ?: 0
                    }
                }
                android.view.MotionEvent.ACTION_MOVE -> {
                    // 左右分区竖滑实时调节亮度/音量；中间分区留给 ACTION_UP 换台
                    if (viewModel.showHome.value || viewModel.multiViewState.value.active) {
                        return super.dispatchTouchEvent(ev)
                    }
                    if (viewModel.stylePickerOpen.value || viewModel.anyPanelOpenFlow.value) {
                        return super.dispatchTouchEvent(ev)
                    }
                    // 竖屏进入的横屏全屏：portraitFullscreen 已覆盖分屏偏好，
                    // 实际布局是全屏视频页，这里不能再把触控让给 Compose（全屏页没有手势层）。
                    val splitLayout = viewModel.landscapeSplitMode.value && !viewModel.portraitFullscreen.value
                    if (splitLayout) return super.dispatchTouchEvent(ev)
                    val h = resources.displayMetrics.heightPixels
                    if (viewModel.controlsVisible.value && ev.y > h * BOTTOM_REGION_BOUND) {
                        return super.dispatchTouchEvent(ev)
                    }
                    val dx = ev.x - touchDownX
                    val dy = ev.y - touchDownY
                    if (touchZone != 1 &&
                        kotlin.math.abs(dy) > kotlin.math.abs(dx) &&
                        kotlin.math.abs(dy) > touchSlop
                    ) {
                        applyVerticalZoneGesture(dy, h)
                        return true
                    }
                    return super.dispatchTouchEvent(ev)
                }
                android.view.MotionEvent.ACTION_UP -> {
                    val dx = ev.x - touchDownX
                    val dy = ev.y - touchDownY
                    val moved = (dx * dx + dy * dy) > touchSlop * touchSlop
                    val duration = System.currentTimeMillis() - touchDownTime
                    val isLongPress = duration > LONG_PRESS_TIMEOUT_MS
                    val w = resources.displayMetrics.widthPixels
                    val h = resources.displayMetrics.heightPixels
                    val x = ev.x
                    val y = ev.y
                    val density = resources.displayMetrics.density

                    val sidebarOpen = viewModel.landscapeSidebarVisible.value
                    val menuOpen = viewModel.menuPanelOpen.value
                    val anyPanelOpen = sidebarOpen || menuOpen

                    // 底栏样式弹窗是居中的全屏覆盖层（不在右侧主菜单条范围内）。
                    // 若继续走下面「点击菜单外 = 关菜单」的判定，手指一点就会把菜单和弹窗一起关掉，
                    // 表现为「只有遥控器能用、触控直接关闭窗口」。
                    // 弹窗打开期间触控全部交给 Compose：点卡片内部生效，点遮罩由 overlay 自己 dismiss。
                    if (viewModel.stylePickerOpen.value) return super.dispatchTouchEvent(ev)

                    if (multiActive) {
                        // ---- 多画面模式 ----
                        // 面板打开时触控交给 Compose（列表滚动等）
                        if (anyPanelOpen) return super.dispatchTouchEvent(ev)
                        // 右上角退出按钮区域：Compose 按钮未覆盖处的兜底退出区
                        if (!moved && x > w - EXIT_BUTTON_WIDTH && y < EXIT_BUTTON_HEIGHT) {
                            Log.v(TAG, "MultiView: exit button tapped")
                            viewModel.exitMultiView()
                            return true
                        }
                        val state = viewModel.multiViewState.value
                        val idx = computeMultiViewportIndex(x, y, w, h, state.layout)
                        val viewport = state.viewports.getOrNull(idx)
                        if (moved) {
                            // 上下滑动切换频道
                            if (kotlin.math.abs(dy) > kotlin.math.abs(dx) && kotlin.math.abs(dy) > SLIDE_THRESHOLD) {
                                if (dy < 0) viewModel.prevChannel() else viewModel.nextChannel()
                            }
                            return true
                        }
                        if (isLongPress && viewport != null) {
                            // 长按逻辑 Compose 无对应实现，仍由 Activity 处理：
                            // 长按主画面开主菜单；长按有频道的副画面移除频道
                            Log.v(TAG, "MultiView long press: idx=$idx, isPrimary=${viewport.isPrimary}, isEmpty=${viewport.isEmpty}")
                            if (viewport.isPrimary) {
                                viewModel.toggleMenuPanel()
                            } else if (!viewport.isEmpty) {
                                viewModel.removeFromMultiView(idx)
                            }
                            return true
                        }
                        if (!isLongPress && viewport != null && viewport.isEmpty && !viewport.isPrimary) {
                            // 单击空副画面：打开统一面板添加频道（Compose onClick 只做聚焦）
                            Log.v(TAG, "MultiView: opening TvUnifiedPanel for empty viewport $idx")
                            viewModel.toggleTvUnifiedPanel()
                            return true
                        }
                        // 其余单击（聚焦视口/静音/关闭/退出按钮）交由 Compose onClick 处理：
                        // DOWN 已通过文末 super 送达 Compose，UP 放行即完成点击
                        return super.dispatchTouchEvent(ev)
                    }

                    // ---- 非多画面模式 ----
                    val controlsVisible = viewModel.controlsVisible.value
                    // 实际是否分屏布局：portraitFullscreen 会强制全屏视频页，
                    // 此时即使横屏分屏偏好为 true 也没有 Compose 手势层，触控必须由 Activity 处理。
                    val splitLayout = viewModel.landscapeSplitMode.value && !viewModel.portraitFullscreen.value
                    if (moved) {
                        // 面板打开时滚动手势交给面板内列表，不做切台判定
                        // （修复：面板列表滚动被误判为滑动切台且 UP 被吞）
                        if (anyPanelOpen) return super.dispatchTouchEvent(ev)
                        // 分屏模式：右侧面板滚动/视频区滑动手势全部交给 Compose
                        if (splitLayout) return super.dispatchTouchEvent(ev)
                        // 控制条可见时，底栏区域的拖动（进度滑杆等）交给 Compose
                        if (controlsVisible && y > h * BOTTOM_REGION_BOUND) return super.dispatchTouchEvent(ev)
                        // 左右分区竖滑：亮度/音量（快速滑动可能没有 MOVE 事件，这里补算一次）
                        if (touchZone != 1 &&
                            kotlin.math.abs(dy) > kotlin.math.abs(dx) &&
                            kotlin.math.abs(dy) > touchSlop
                        ) {
                            applyVerticalZoneGesture(dy, h)
                            return true
                        }
                        // 中间分区：上下滑动切换频道
                        if (kotlin.math.abs(dy) > kotlin.math.abs(dx) && kotlin.math.abs(dy) > SLIDE_THRESHOLD) {
                            if (dy < 0) viewModel.prevChannel() else viewModel.nextChannel()
                            return true
                        }
                        return super.dispatchTouchEvent(ev)
                    }
                    // ---- 单击（tap）----
                    // 交互总则：任何悬浮窗（左侧统一面板/右侧主菜单/底栏控制条）打开时，
                    // 点击悬浮窗以外的区域 = 关闭该悬浮窗，绝不误触暂停/切台。
                    if (sidebarOpen) {
                        // 统一面板实际内容宽度（dp）：16起始边距+48快捷列+6列间距+(多源72)+180分组+260频道+260节目单
                        val multiSource = viewModel.sources.value.count { it.enabled } > 1
                        val sidebarWidthDp = 16 + 48 + 6 + (if (multiSource) 72 else 0) + 180 + 260 + 260
                        // 面板使用 dpiScale 缩放密度（与 TvPlayerLayout/TvUnifiedPanel 一致）
                        val dpiScale = (resources.configuration.screenHeightDp / 720f).coerceIn(0.70f, 1f)
                        val pxPerDp = density * dpiScale
                        val closeBound = minOf(w * SIDEBAR_CLOSE_BOUND, sidebarWidthDp * pxPerDp + 8f * pxPerDp)
                        // 面板垂直范围：top 10dp、bottom 10dp（与 TvLayout 贴底布局一致）；
                        // 上下留白与面板右侧区域点击均关闭面板
                        val inPanelV = y > 10f * pxPerDp && y < h - 10f * pxPerDp
                        if (x < closeBound && inPanelV) return super.dispatchTouchEvent(ev)
                        viewModel.setLandscapeSidebarVisible(false)
                        return true
                    }
                    if (menuOpen) {
                        // 右侧主菜单宽度（dp）：130一级列+1分隔+150二级列+16右边距
                        val dpiScale = (resources.configuration.screenHeightDp / 720f).coerceIn(0.70f, 1f)
                        val pxPerDp = density * dpiScale
                        // 面板垂直范围：top 10dp、bottom 10dp（与 MainMenuPanel 贴底布局一致）
                        val inMenuV = y > 10f * pxPerDp && y < h - 10f * pxPerDp
                        if (x > w - (MENU_PANEL_WIDTH_DP * pxPerDp + 8f * pxPerDp) && inMenuV) return super.dispatchTouchEvent(ev)
                        viewModel.toggleMenuPanel()
                        return true
                    }
                    if (splitLayout) {
                        // 分屏模式：右面板常驻、控制条常驻，视频区手势（暂停/双击全屏/上下滑切台）
                        // 由 Compose 视频触控层处理；触控全部放行，不做底栏呼出/分区拦截
                        return super.dispatchTouchEvent(ev)
                    }
                    if (controlsVisible) {
                        // 底栏控制条打开：点击底栏区域交给 Compose 按钮/滑杆；点击其他区域收起底栏
                        if (y > h * BOTTOM_REGION_BOUND) return super.dispatchTouchEvent(ev)
                        // 刚被单击唤醒的 350ms 内不再收起：双击的第二下不应把刚唤出的 OSD 又关掉
                        if (System.currentTimeMillis() - lastOsdWakeAt < 350L) return true
                        viewModel.toggleControls()
                        return true
                    }
                    // 无任何悬浮窗：分区呼出（左右边缘呼出面板，底部呼出控制条）；
                    // 其余区域（含屏幕中央）单击一律先唤醒底栏 OSD。
                    // 原实现中央单击直接切换暂停，导致 OSD 自动隐藏后
                    // “点中心/点底部都唤不出”，左侧频道列表、右侧菜单、底栏全部不可达。
                    if (y > h * BOTTOM_REGION_BOUND) {
                        lastOsdWakeAt = System.currentTimeMillis()
                        viewModel.showControlsAutoHide()
                        return true
                    }
                    val isLeftZone = x < w * LEFT_REGION_BOUND
                    val isRightZone = x > w * RIGHT_REGION_BOUND
                    if (isLeftZone) {
                        viewModel.setLandscapeSidebarVisible(true)
                        return true
                    } else if (isRightZone) {
                        viewModel.toggleMenuPanel()
                        return true
                    }
                    // 中央/过渡区域：OSD 已隐藏时统一先唤醒底栏 OSD。
                    // 原来中央小块直接切暂停，是「隐藏后再也唤不出 OSD」的直接原因之一；
                    // 暂停/恢复改由底栏按钮或可见态另一次点击完成。
                    lastOsdWakeAt = System.currentTimeMillis()
                    viewModel.showControlsAutoHide()
                    return true
                }
            }
        }
        // 触屏设备这一颗已经派发给 Compose（未命中控件），不能再派发第二次；
        // 未消费时的 onTouchEvent（用户活动/退屏保）已由上面那次 super 调用走完
        if (deliveredToCompose) return false
        return super.dispatchTouchEvent(ev)
    }

    /**
     * 全屏竖滑手势：左侧调亮度、右侧调音量。
     *
     * 位移从 ACTION_DOWN 起算并换算成绝对值，MOVE 与 UP 重复调用结果一致，
     * 因此快速滑动丢掉 MOVE 事件时由 UP 兜底，也不会把一次滑动叠加两次。
     */
    private fun applyVerticalZoneGesture(totalDy: Float, height: Int) {
        val safeHeight = height.coerceAtLeast(1).toFloat()
        when (touchZone) {
            0 -> {
                val value = (touchStartBrightness - totalDy / safeHeight).coerceIn(0.05f, 1f)
                val attrs = window.attributes
                attrs.screenBrightness = value
                window.attributes = attrs
                val pct = (value * 100).toInt()
                if (pct != touchLastFeedback) {
                    touchLastFeedback = pct
                    viewModel.showOsd("亮度", "$pct%")
                }
            }
            2 -> {
                val am = getSystemService(AUDIO_SERVICE) as? AudioManager ?: return
                val delta = (-totalDy / safeHeight * touchMaxVolume).toInt()
                val value = (touchStartVolume + delta).coerceIn(0, touchMaxVolume)
                if (value != touchLastFeedback) {
                    am.setStreamVolume(AudioManager.STREAM_MUSIC, value, 0)
                    touchLastFeedback = value
                    viewModel.showOsd("音量", "${value * 100 / touchMaxVolume}%")
                }
            }
        }
    }

    /** 根据点击位置计算多画面视口索引 */
    private fun computeMultiViewportIndex(
        x: Float, y: Float, w: Int, h: Int, layout: com.iptv.scanner.editor.pro.ui.MultiViewLayout
    ): Int {
        if (w <= 0 || h <= 0) return -1
        return when (layout) {
            com.iptv.scanner.editor.pro.ui.MultiViewLayout.DUAL -> if (x < w / 2f) 0 else 1
            com.iptv.scanner.editor.pro.ui.MultiViewLayout.QUAD -> {
                val col = if (x < w / 2f) 0 else 1
                val row = if (y < h / 2f) 0 else 1
                row * 2 + col
            }
            com.iptv.scanner.editor.pro.ui.MultiViewLayout.NINE -> {
                val col = (x / (w / 3f)).toInt().coerceIn(0, 2)
                val row = (y / (h / 3f)).toInt().coerceIn(0, 2)
                row * 3 + col
            }
            com.iptv.scanner.editor.pro.ui.MultiViewLayout.SINGLE -> 0
        }
    }

    /** Compose 侧最近一次请求的系统栏可见性，供退出 PiP / 回到前台时重放 */
    private var systemBarsRequestedVisible = true

    /**
     * 统一收口系统栏：edge-to-edge 内容延伸 + 状态栏/导航栏显隐。
     * 全屏播放页传 false，首页/分屏传 true。
     * 切后台、退出 PiP、窗口重新获得焦点后系统会重置系统栏，由 [reapplySystemBars] 重放。
     */
    fun applySystemBarsVisible(visible: Boolean) {
        systemBarsRequestedVisible = visible
        androidx.core.view.WindowCompat.setDecorFitsSystemWindows(window, false)
        val controller = androidx.core.view.WindowCompat.getInsetsController(window, window.decorView)
        controller.systemBarsBehavior =
            androidx.core.view.WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        if (visible) {
            controller.show(androidx.core.view.WindowInsetsCompat.Type.systemBars())
        } else {
            controller.hide(androidx.core.view.WindowInsetsCompat.Type.systemBars())
        }
    }

    /** 按最近一次请求重新下发系统栏状态；PiP 小窗里保持系统栏可见，不重放 */
    private fun reapplySystemBars() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N && isInPictureInPictureMode) return
        applySystemBarsVisible(systemBarsRequestedVisible)
    }

    override fun onResume() {
        super.onResume()
        viewModel.noteAppForeground(true)
        // 从系统设置页授完「所有文件访问权限」返回时没有任何回调，只能在这里补判定：
        // 权限从无到有就直接把数据目录切到共享目录，不再要求用户手动重启应用
        viewModel.checkStoragePermissionOnResume()
        // 退出 PiP / 回到前台时系统栏会被系统重新显示，按上次请求重放（全屏页隐藏）
        reapplySystemBars()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        // 部分 ROM 在窗口重获焦点时唤起系统栏，这里补一次
        if (hasFocus) reapplySystemBars()
    }

    override fun onPause() {
        viewModel.noteAppForeground(false)
        super.onPause()
    }

     override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        // PiP 小窗里不接管按键路由：面板/退出确认在 PiP 下不渲染，
        // 按键照旧去改这些状态会留下「看不见的层」；BACK 交给系统关小窗
        if (viewModel.inPip.value) return super.dispatchKeyEvent(event)
        // 空闲停绘/屏保：任意按键按下即视为用户操作。
        // 屏保可见时，这一下按键只用于「退出屏保」，并在最前面吞掉：
        // 不会继续走到面板开关、BACK 逐层关闭、退出确认等分支，因此不存在
        // 「退出屏保顺带关掉别的层」或「BACK 死循环」；屏保只在无面板时出现，
        // 逻辑上也没有别的层可关。后续按键恢复正常分发。
        // 同时吞掉配对的 ACTION_UP，避免出现「有抬起无按下」导致 BACK 在
        // Activity 兜底路径上被误判为单击。
        if (event.action == KeyEvent.ACTION_DOWN) {
            val wasScreenSaver = viewModel.screenSaverVisible.value
            viewModel.noteUserInput()
            screenSaverKeyCode = if (wasScreenSaver) event.keyCode else -1
            if (wasScreenSaver) return true
        } else if (event.action == KeyEvent.ACTION_UP && event.keyCode == screenSaverKeyCode) {
            screenSaverKeyCode = -1
            return true
        }
        // 提醒弹窗显示时 BACK = 稍后（关闭弹窗），不要让 BACK 继续弹出退出确认。
        if (event.action == KeyEvent.ACTION_DOWN &&
            viewModel.triggeredReminder.value != null &&
            event.keyCode == KeyEvent.KEYCODE_BACK
        ) {
            viewModel.dismissTriggeredReminder()
            return true
        }
        // 提醒弹窗（节目即将开始）显示时，方向键/确认键必须交给弹窗自己的焦点组：
        // 否则 TV 模式会继续按「上下换台、左右时移」消费按键，弹窗里的
        // 「稍后 / 切换频道」根本选不中，按左右还会在背后快进快退。
        if (event.action == KeyEvent.ACTION_DOWN &&
            viewModel.triggeredReminder.value != null &&
            (event.keyCode == KeyEvent.KEYCODE_DPAD_UP ||
                event.keyCode == KeyEvent.KEYCODE_DPAD_DOWN ||
                event.keyCode == KeyEvent.KEYCODE_DPAD_LEFT ||
                event.keyCode == KeyEvent.KEYCODE_DPAD_RIGHT ||
                event.keyCode == KeyEvent.KEYCODE_DPAD_CENTER ||
                event.keyCode == KeyEvent.KEYCODE_ENTER)
        ) {
            return super.dispatchKeyEvent(event)
        }
        // 进度模式（只留进度条）下按其他任意键：退出进度模式，恢复常规底栏路由
        if (event.action == KeyEvent.ACTION_DOWN && viewModel.tvProgressOnly.value &&
            event.keyCode != KeyEvent.KEYCODE_DPAD_LEFT && event.keyCode != KeyEvent.KEYCODE_DPAD_RIGHT
        ) {
            viewModel.exitTvProgressOnly()
        }
        // 同窗口浮层（对话框 / 底部弹层）打开时，按键路由必须与它们还是独立窗口时一致：
        // - BACK 交回 Compose 返回链，由浮层逐层关闭（否则 TV 档会直接落到退出确认）；
        //   退出确认自己那套「再按一次即退出」仍走 onKeyDown 的原链（策略同样判 ExitAppNow）；
        // - 方向键 / 确认键交给 Compose 焦点系统（否则 TV 档会被当成换台 / 快进快退）；
        // - MENU 不再去开底层主菜单（原来按键落在弹窗窗口上，本来也开不了）。
        // 其余按键（媒体键、数字键、音量键）保持原逻辑。
        if (OverlayLayerDepth.isOpen) {
            when (event.keyCode) {
                KeyEvent.KEYCODE_BACK -> if (!viewModel.exitConfirmOpen.value) {
                    if (event.action == KeyEvent.ACTION_DOWN) {
                        tryPushBackToComposePages()
                    }
                    return true
                }
                KeyEvent.KEYCODE_MENU -> return true
                KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_DOWN,
                KeyEvent.KEYCODE_DPAD_LEFT, KeyEvent.KEYCODE_DPAD_RIGHT,
                KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER ->
                    return super.dispatchKeyEvent(event)
            }
        }
        // 整页二级页（[SettingsFullPage]）压在最上面时，方向键 / 确认键也必须交给 Compose 焦点系统。
        // 页面层不在 anyPanelOpen 里，此前 TV 档没有这一条：方向键会落到 onKeyDown 的全局换台 /
        // 快进快退，页面里的条目、详情操作一个都选不中（订阅源管理、设置页这类整页都受影响）。
        // 只收 TV 档：手机 / 平板档本就放行给 Compose，那里还带着首页宫格的焦点兜底，不能截断。
        if (event.action == KeyEvent.ACTION_DOWN && SettingsFullPageLayer.isOpen && isTvMode()) {
            when (event.keyCode) {
                KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_DOWN,
                KeyEvent.KEYCODE_DPAD_LEFT, KeyEvent.KEYCODE_DPAD_RIGHT,
                KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER -> {
                    val consumed = super.dispatchKeyEvent(event)
                    Log.i(
                        TAG,
                        "dispatchKeyEvent: page layer pass-through " +
                            "${KeyEvent.keyCodeToString(event.keyCode)} consumed=$consumed"
                    )
                    return true
                }
            }
        }
        // 全屏播放页 OSD 隐藏时：任意方向键/确认键先唤醒 OSD。
        // 根因：底栏可见时 DPAD/OK 交给 Compose 焦点系统，隐藏后既没有可聚焦节点
        // （PHONE 模式整组 DPAD 落到空焦点树，表现为完全无响应），
        // TV 模式又会直接命中 onKeyDown 的「上下切换频道」，OSD 永远回不来。
        // 唤醒本身不吞按键：TV 模式下继续走后续路由，上/下照旧换台、左右照旧时移、
        // OK 照旧打开侧栏，避免"换台要点两下 / OK 像没反应"。
        if (event.action == KeyEvent.ACTION_DOWN &&
            !viewModel.showHome.value &&
            !viewModel.anyPanelOpen &&
            !viewModel.landscapeSidebarVisible.value &&
            !viewModel.controlsVisible.value &&
            !viewModel.controlsPinned.value &&
            viewModel.currentChannel.value != null &&
            isFullscreenPlayback() &&
            (event.keyCode == KeyEvent.KEYCODE_DPAD_UP ||
                event.keyCode == KeyEvent.KEYCODE_DPAD_DOWN ||
                event.keyCode == KeyEvent.KEYCODE_DPAD_LEFT ||
                event.keyCode == KeyEvent.KEYCODE_DPAD_RIGHT ||
                event.keyCode == KeyEvent.KEYCODE_DPAD_CENTER ||
                event.keyCode == KeyEvent.KEYCODE_ENTER)
        ) {
            Log.i(TAG, "dispatchKeyEvent: OSD hidden, wake + pass through by ${KeyEvent.keyCodeToString(event.keyCode)}")
            viewModel.showControlsAutoHide()
            // 电视端左右键唤醒：只留一条进度条，不铺整条控制层（第 18C 条）
            if (isTvMode() && (event.keyCode == KeyEvent.KEYCODE_DPAD_LEFT ||
                    event.keyCode == KeyEvent.KEYCODE_DPAD_RIGHT)
            ) {
                viewModel.showTvProgressOnly()
            }
            // controlsVisible 已在上一步同步置位，同一按键不会再次进入唤醒分支。
            // 平板模式底栏按钮可聚焦：这一下唤醒后继续下发给 Compose 焦点系统，
            // 不能吞键（否则遥控器每按一下有效操作前都要多按一次）。
            // 手机触摸布局没有可聚焦节点，保持"先唤醒、再操作"两步，避免误触按钮。
            // TV 模式底栏只读，放行后由 onKeyDown 执行原动作。
            if (!isTvMode() && !isTabletMode()) return true
        }
        if (isTvMode()) {
            val kc = event.keyCode
            val isOk = kc == KeyEvent.KEYCODE_DPAD_CENTER || kc == KeyEvent.KEYCODE_ENTER
            // ① TvKeyPolicy 影子入口：TV 的 BACK 没有独立分发分支（最终落到 onKeyDown），
            // 这里先按同一份状态算一次策略结论并留痕，便于把"进 dispatch 时的判断"
            // 与"真正执行（onKeyDown）时的判断"对上；不影响任何实际行为。
            if (event.action == KeyEvent.ACTION_DOWN && kc == KeyEvent.KEYCODE_BACK) {
                val shadowInput = tvBackInput()
                val policyAction = TvKeyPolicy.decideBack(shadowInput)
                Log.i(
                    TAG,
                    "dispatch BACK shadow: policy=$policyAction consumed=${policyAction.alwaysConsumed()}" +
                        " panel=${shadowInput.panelOpen} controls=${shadowInput.controlsVisible}" +
                        " multi=${shadowInput.multiViewActive} home=${shadowInput.showHome}" +
                        " split=${shadowInput.splitMode}"
                )
            }
            // 方向键松开：提交按住加速累积的 seek（单击没有累积，不会重复 seek）
            if (event.action == KeyEvent.ACTION_UP &&
                (kc == KeyEvent.KEYCODE_DPAD_LEFT || kc == KeyEvent.KEYCODE_DPAD_RIGHT) &&
                viewModel.tvSeekHoldDirection != 0
            ) {
                viewModel.endTvSeekHold()
                return true
            }
            val isDpad = kc == KeyEvent.KEYCODE_DPAD_UP || kc == KeyEvent.KEYCODE_DPAD_DOWN ||
                    kc == KeyEvent.KEYCODE_DPAD_LEFT || kc == KeyEvent.KEYCODE_DPAD_RIGHT
            if (event.action == KeyEvent.ACTION_DOWN) {
                // 零频道首启引导：整屏是可聚焦的入口卡片组，方向键/OK 必须先交给 Compose
                // 焦点系统，否则 DOWN/UP 会被下面的全局换台吞掉、卡片永远选不中。
                // Compose 没接住时（焦点丢失）OK 仍回退到订阅源管理，方向键原地保持焦点。
                if (isZeroChannelGuideVisible() && (isOk || isDpad)) {
                    if (super.dispatchKeyEvent(event)) return true
                    if (isOk) {
                        viewModel.openSourceManagerForAdd()
                        Log.i(TAG, "dispatchKeyEvent: zero-channel guide fallback open source manager")
                    }
                    return true
                }
                // TV 全屏底栏已改为只读（无控制按钮、不抢焦点），DPAD/OK 不再转交 Compose：
                // 上下键始终优先换台、左右键时移/快退快进，避免焦点在底栏按钮间移动导致换台失效。
                // 播放/停止/分屏等操作入口统一在「菜单 → 工具 → 播放工具」面板。
                if (isOk) {
                    // 侧边栏（TvUnifiedPanel）打开时，DPAD_CENTER 必须传给 Compose 焦点系统，
                    // 让菜单项的 onClick / 频道列表的 onChannelClick 触发。
                    // 之前这里直接关闭侧边栏并消费事件，导致菜单项点击无效。
                    // 关闭侧边栏由 openOverlay（菜单项 onClick）或 BACK 键处理。
                    // ② 覆盖层改读派生状态：Sidebar 即 landscapeSidebarVisible，
                    // 语义与旧布尔一致（互斥关系由 TvOverlays.map 保证）。
                    if (viewModel.tvOverlay is TvOverlay.Sidebar) {
                        return super.dispatchKeyEvent(event)
                    }
                    // 统一侧边栏仅全屏播放页可呼出；分屏模式 OK 键交给 Compose 焦点系统
                    if (!viewModel.tvPanelOpen && isFullscreenPlayback()) {
                        // 零频道：OK 直达订阅源管理面板（初始焦点在 URL 输入框），
                        // 免去先进统一面板再逐项导航；有频道时行为保持不变
                        if (viewModel.isZeroChannelState()) {
                            viewModel.openSourceManagerForAdd()
                            Log.i(TAG, "dispatchKeyEvent: zero-channel DPAD_CENTER open source manager")
                            return true
                        }
                        viewModel.setLandscapeSidebarVisible(true)
                        Log.i(TAG, "dispatchKeyEvent: DPAD_CENTER open sidebar")
                        return true
                    }
                }
                if (isDpad && !viewModel.tvPanelOpen) {
                    // 首页模式：直接放行走 View 树分发 → Compose 焦点系统（宫格/底栏/EPG 网格导航）。
                    // 注意不能走 onKeyDown —— 从 dispatchKeyEvent 中间调 super.onKeyDown 只是
                    // Activity 兜底逻辑，事件不会再进入焦点系统，遥控器在首页将无法移动焦点。
                    if (viewModel.showHome.value) {
                        // 首页宫格：焦点丢失时归零到首卡，边缘无候选原地保持（统一判据）
                        return dispatchHomeGridKey(kc, event)
                    }
                    // 分屏播放页：同样放行 → Compose 焦点系统。
                    // 右侧面板（分类/频道/节目/信息）与左侧控制栏按钮（含全屏）都是焦点可导航元素；
                    // 若走 onKeyDown 会被全局拦截为切台(UP/DOWN)/快进快退(LEFT/RIGHT)，
                    // 导致面板内焦点无法移动、遥控器无法聚焦全屏按钮进全屏。
                    if (isLandscapeMode() && viewModel.landscapeSplitMode.value) {
                        return super.dispatchKeyEvent(event)
                    }
                    return onKeyDown(kc, event)
                }
            }
        }
        // 强制手机档 + 横屏首页：DPAD/OK 同样交给 Compose 焦点系统（宫格/EPG/底栏），
        // 未消费时与平板档共用同一套兜底（列表边缘 DOWN 交底栏、焦点树真空归零到首卡）。
        // 此前手机档在横屏首页完全没有按键级处理，宫格最后一行的 DOWN 直接被丢掉，
        // 遥控器既移不到底栏也回不到播放页。
        if (!isTvMode() && !isTabletMode() && isLandscapeMode() &&
            viewModel.showHome.value && event.action == KeyEvent.ACTION_DOWN
        ) {
            val kc = event.keyCode
            val isDpad = kc == KeyEvent.KEYCODE_DPAD_UP || kc == KeyEvent.KEYCODE_DPAD_DOWN ||
                    kc == KeyEvent.KEYCODE_DPAD_LEFT || kc == KeyEvent.KEYCODE_DPAD_RIGHT ||
                    kc == KeyEvent.KEYCODE_DPAD_CENTER || kc == KeyEvent.KEYCODE_ENTER
            if (isDpad) return dispatchHomeGridKey(kc, event)
        }
        // 平板模式：DPAD/OK 一律交给 Compose 焦点系统（首页宫格/EPG 网格/抽屉页签/分屏面板/底栏按钮），
        // 只有 Compose 明确没消费时才兜底把焦点请求回当前页面主入口，避免"焦点丢了以后整页无响应"。
        if (isTabletMode() && event.action == KeyEvent.ACTION_DOWN) {
            val kc = event.keyCode
            val isDpad = kc == KeyEvent.KEYCODE_DPAD_UP || kc == KeyEvent.KEYCODE_DPAD_DOWN ||
                    kc == KeyEvent.KEYCODE_DPAD_LEFT || kc == KeyEvent.KEYCODE_DPAD_RIGHT ||
                    kc == KeyEvent.KEYCODE_DPAD_CENTER || kc == KeyEvent.KEYCODE_ENTER
            if (isDpad) {
                // 首页宫格与分屏页的主入口不同，但兜底判据一致：
                // 首页走 dispatchHomeGridKey（归零到首卡），分屏仍归零到视频区。
                if (viewModel.showHome.value) return dispatchHomeGridKey(kc, event)
                val handled = super.dispatchKeyEvent(event)
                if (!handled) {
                    if (kc == KeyEvent.KEYCODE_DPAD_DOWN && tryEscapeToBottomNav(panelGuard = true)) return true
                    val treeHasFocus = viewModel.splitTreeHasFocus
                    val decision = FocusRecovery.decide(
                        FocusRecoveryInput(treeHasFocus = treeHasFocus, directionalOrConfirm = true)
                    )
                    Log.i(
                        TAG,
                        "dispatchKeyEvent: tablet DPAD unhandled treeHasFocus=$treeHasFocus" +
                            " decision=$decision by ${KeyEvent.keyCodeToString(kc)}"
                    )
                    if (decision == FocusRecoveryAction.RESET_TO_PRIMARY) {
                        viewModel.requestTabletFocusReset()
                    }
                }
                // 边缘无候选也消费：焦点原地保持，不能穿透到 onKeyDown 的全局换台/seek
                return true
            }
            // BACK 走 Compose 的 BackHandler（MainPlayerScreen 内已按
            // 详情面板 → 弹窗/抽屉/EPG 面板 → 多画面 → 回看 → 返回首页 → 退出确认 分层实现）；
            // 没有可用回调时退回 Activity 的兜底链，避免按键被吞。
            if (kc == KeyEvent.KEYCODE_BACK) {
                // 退出确认弹窗已打开：与弹窗内 BackHandler / onKeyDown 兜底共用同一份
                // 「时间窗内才直退」判定，窗口外只重新计时
                if (viewModel.exitConfirmOpen.value) {
                    viewModel.onExitConfirmBack(this)
                    return true
                }
                // 频道上下文菜单 / 批量选择态只盖在列表上：BACK 先退出它们，
                // 不能顺带把侧边栏或面板一起关掉（电视上 BACK 不走 Compose BackHandler，
                // 这里必须显式处理，否则会落到下面的 onKeyDown 直接关面板）。
                if (viewModel.channelMenuIdx.value >= 0) {
                    viewModel.closeChannelMenu()
                    return true
                }
                if (viewModel.selectionMode.value) {
                    viewModel.exitSelection()
                    return true
                }
                if (onBackPressedDispatcher.hasEnabledCallbacks()) {
                    onBackPressedDispatcher.onBackPressed()
                    return true
                }
                return onKeyDown(kc, event)
            }
            // MENU 由 Activity 统一打开主菜单（分屏播放页也允许，见 onKeyDown）
            if (kc == KeyEvent.KEYCODE_MENU) {
                return onKeyDown(kc, event)
            }
        }
        return super.dispatchKeyEvent(event)
    }

    override fun onTouchEvent(event: android.view.MotionEvent): Boolean {
        // 空闲停绘/屏保：触摸（车机/手机）同样视为用户操作。
        // 屏保可见时吞掉这一下触摸，只用于退出屏保。
        if (event.actionMasked == android.view.MotionEvent.ACTION_DOWN) {
            val wasScreenSaver = viewModel.screenSaverVisible.value
            viewModel.noteUserInput()
            if (wasScreenSaver) return true
        }
        return super.onTouchEvent(event)
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean {
        // 初始化未完成时，按键交给系统处理
        val initState = viewModel.initState.value
        if (initState !is InitState.Ready) {
            return super.onKeyDown(keyCode, event)
        }

        // 数字选台（与侧边栏 CHANNEL_NUMBER 对齐）：
        // 用户按数字键 0-9 时，累积输入并显示在 OSD 上。
        // 2秒内无新输入或按确认键(DPAD_CENTER/ENTER)时，切到对应频道。
        val digit = when (keyCode) {
            KeyEvent.KEYCODE_0 -> 0
            KeyEvent.KEYCODE_1 -> 1
            KeyEvent.KEYCODE_2 -> 2
            KeyEvent.KEYCODE_3 -> 3
            KeyEvent.KEYCODE_4 -> 4
            KeyEvent.KEYCODE_5 -> 5
            KeyEvent.KEYCODE_6 -> 6
            KeyEvent.KEYCODE_7 -> 7
            KeyEvent.KEYCODE_8 -> 8
            KeyEvent.KEYCODE_9 -> 9
            else -> -1
        }
        if (digit >= 0) {
            viewModel.inputChannelNumber(digit)
            return true
        }
        // 确认键：立即执行数字选台
        if (keyCode == KeyEvent.KEYCODE_DPAD_CENTER || keyCode == KeyEvent.KEYCODE_ENTER) {
            if (viewModel.commitChannelNumber()) {
                return true
            }
        }

        // BACK 键：先关闭面板 → 再收起底栏控制条 → 再退出多画面 → 再退出回看/时移 → 播放器模式返回首页 → 最后显示退出确认对话框
        if (keyCode == KeyEvent.KEYCODE_BACK) {
            // ① TvKeyPolicy 影子运行：先按同一份状态算出"策略认为该走的层"，
            // 再执行下面完全未改动的现有实现，并在每层记录实际走的动作。
            // 只写日志，不改行为；match=false 即代表策略表与 if 链漂移。
            val backInput = tvBackInput()
            val policyAction = TvKeyPolicy.decideBack(backInput)
            // 退出确认弹窗已打开时，BACK 与弹窗内的 BackHandler 共用同一份时间窗判定：
            // 弹窗窗口未拿到焦点时按键会落到 Activity，两个入口必须一致，
            // 否则同一次返回在两种焦点状态下表现不同（一个退出、一个只是重新计时）
            if (viewModel.exitConfirmOpen.value) {
                when (viewModel.onExitConfirmBack(this)) {
                    ExitConfirmBack.ExitNow ->
                        shadowBackDecision(policyAction, BackAction.ExitAppNow)
                    ExitConfirmBack.RestartWindow ->
                        shadowBackDecision(policyAction, BackAction.ShowExitConfirm)
                    // 弹出弹窗的那一下按键，其 ACTION_UP 也会走到这里：吞掉，不改状态
                    ExitConfirmBack.Ignore ->
                        Log.i(TAG, "BACK: release of the press that opened exit confirm, ignored")
                }
                return true
            }
            // 主菜单内的「全屏底栏样式」选择弹窗打开时：BACK 仅关闭弹窗，保留主菜单
            // （按键分发下 Compose BackHandler 不生效，BACK 统一走此处）
            if (viewModel.stylePickerOpen.value) {
                shadowBackDecision(policyAction, BackAction.CloseStylePicker)
                viewModel.setStylePickerOpen(false)
                // 未确定即关闭：清预览，底栏恢复已确定样式并回到常规自动隐藏
                viewModel.setStylePreview(null)
                viewModel.showControlsAutoHide()
                return true
            }
            // 频道长按菜单 / 批量选择态只盖在列表上：BACK 先退它们，
            // 不能顺带把侧边栏或面板一起关掉，退出后不残留选中
            if (viewModel.channelMenuIdx.value >= 0) {
                viewModel.closeChannelMenu()
                return true
            }
            if (viewModel.selectionMode.value) {
                viewModel.exitSelection()
                return true
            }
            // 整页二级页 / 横屏首页右侧详情栈：BACK 先由当前页接住、逐级回退一级
            // （第二层选项页 → 整页 → 设置页），不在这里一步关掉整页或弹退出确认
            if (tryPushBackToComposePages()) {
                shadowBackDecision(policyAction, BackAction.PopPageLayer)
                return true
            }
            // 电视设置窗口是「左分组列 + 右条目列」两级结构：焦点在右侧条目列时，
            // BACK 只退回左侧分组列，窗口保持打开；再次 BACK 才关窗口、之后再退出确认。
            if (viewModel.menuPanelOpen.value && TvMenuWindowLayer.popColumnOnBack()) {
                shadowBackDecision(policyAction, BackAction.MenuBackToGroups)
                return true
            }
            if (viewModel.closeAnyPanel()) {
                shadowBackDecision(policyAction, BackAction.ClosePanel)
                return true
            }
            // 仅底栏控制条打开时，BACK 收起底栏（遥控器/触屏一致：悬浮窗打开时 BACK=关闭）
            // 首页没有这条底栏：面板关闭时残留的 controlsVisible 不能白吃一次 BACK
            if (!viewModel.showHome.value && viewModel.controlsVisible.value) {
                shadowBackDecision(policyAction, BackAction.CloseControls)
                viewModel.toggleControls()
                return true
            }
            // 多画面激活时，BACK 退出多画面（释放副画面 Player）
            if (viewModel.multiViewState.value.active) {
                shadowBackDecision(policyAction, BackAction.ExitMultiView)
                viewModel.exitMultiView()
                return true
            }
            // 在回看/时移模式下，BACK 退出回看/时移，恢复直播
            if (viewModel.playbackState.value.mode.isCatchupOrTimeshift) {
                shadowBackDecision(policyAction, BackAction.ExitCatchup)
                viewModel.exitCatchup()
                return true
            }
            // 竖屏进入的横屏全屏：BACK 直接退出回竖屏播放页
            if (viewModel.portraitFullscreen.value) {
                shadowBackDecision(policyAction, BackAction.ExitPortraitFullscreen)
                viewModel.exitPortraitFullscreen()
                return true
            }
            // 横屏分屏进入的全屏（含大屏伪横屏）：BACK 先退出全屏回分屏，
            // 不能落到下面的 showHomeScreen，否则遥控器一按 BACK 就从全屏跳回首页
            if (viewModel.fullscreenActive.value) {
                shadowBackDecision(policyAction, BackAction.EnterSplit)
                viewModel.exitFullscreen()
                return true
            }
            // 播放器模式返回首页（横屏：全屏→回分屏，分屏→回首页；竖屏直接回首页）
            // TV 无独立首页：全屏即主页，分屏是最后一层可关闭的层，退回全屏后再按 BACK
            // 必须落到退出确认（此前这里无条件重新打开侧边栏，导致 BACK 在
            // 「关侧边栏→再开侧边栏」之间死循环，退出确认永远弹不出来）
            if (!viewModel.showHome.value) {
                if (isTvMode()) {
                    if (viewModel.landscapeSplitMode.value) {
                        shadowBackDecision(policyAction, BackAction.LeaveSplit)
                        viewModel.setLandscapeSplitMode(false)
                    } else {
                        shadowBackDecision(policyAction, BackAction.ShowExitConfirm)
                        viewModel.showExitConfirm()
                    }
                } else if (isLandscapeMode() && !viewModel.landscapeSplitMode.value) {
                    shadowBackDecision(policyAction, BackAction.EnterSplit)
                    // 全屏 → 回进入前的布局：分屏入口回分屏，竖屏入口由上面的
                    // portraitFullscreen 分支先拦下，这里只处理横屏全屏
                    viewModel.exitFullscreenOrSplit()
                } else {
                    shadowBackDecision(policyAction, BackAction.ReturnHome)
                    viewModel.showHomeScreen()
                }
                return true
            }
            // 首页模式下，显示退出确认对话框（立即退出 / 进入 PiP）
            shadowBackDecision(policyAction, BackAction.ShowExitConfirm)
            viewModel.showExitConfirm()
            return true
        }

        // 同窗口浮层打开时，方向键 / 确认键已在 dispatchKeyEvent 交给 Compose 焦点系统；
        // 若浮层里没有可聚焦项（焦点系统也没消费），不能继续落到全局换台 / 快进快退。
        if (OverlayLayerDepth.isOpen &&
            (keyCode == KeyEvent.KEYCODE_DPAD_UP || keyCode == KeyEvent.KEYCODE_DPAD_DOWN ||
                keyCode == KeyEvent.KEYCODE_DPAD_LEFT || keyCode == KeyEvent.KEYCODE_DPAD_RIGHT ||
                keyCode == KeyEvent.KEYCODE_DPAD_CENTER || keyCode == KeyEvent.KEYCODE_ENTER)
        ) {
            return super.onKeyDown(keyCode, event)
        }

        // MENU 键：侧边栏风格 — TV/PHONE 都打开右侧设置菜单
        if (keyCode == KeyEvent.KEYCODE_MENU) {
            // TV 保留原判据：主菜单仅全屏布局可呼出（TV 不会进入分屏，实际不触发）。
            // 手机/平板的横屏首页与分屏播放页此前被整体吞掉，遥控器在强制手机档既开不了
            // 主菜单也进不了设置，这里不再拦截。
            if (isTvMode() && isLandscapeMode() && !isFullscreenPlayback()) return true
            toggleMainMenuFromRemote()
            return true
        }

        // 左方向键：已改为「快退」（见 onKeyDown），不再承担打开频道列表。
        // 频道列表统一由 OK 键打开，避免同一按键既开列表又退回前几秒。

        // 媒体键处理（TV 和 PHONE 模式都工作，不受面板状态影响）
        // 与 PC 端 onRemoteKey 对齐
        when (keyCode) {
            KeyEvent.KEYCODE_MEDIA_PLAY -> {
                viewModel.mpv.setPause(false)
                return true
            }
            KeyEvent.KEYCODE_MEDIA_PAUSE -> {
                viewModel.mpv.setPause(true)
                return true
            }
            KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE -> {
                viewModel.mpv.togglePause()
                return true
            }
            KeyEvent.KEYCODE_MEDIA_NEXT -> {
                viewModel.nextChannel()
                return true
            }
            KeyEvent.KEYCODE_MEDIA_PREVIOUS -> {
                viewModel.prevChannel()
                return true
            }
            KeyEvent.KEYCODE_MEDIA_STOP -> {
                // 回看/时移模式下退出回看恢复直播，其他模式停止播放
                if (viewModel.playbackState.value.mode.isCatchupOrTimeshift) {
                    viewModel.exitCatchup()
                } else {
                    viewModel.stopPlay()
                }
                return true
            }
            KeyEvent.KEYCODE_MEDIA_STEP_FORWARD, KeyEvent.KEYCODE_MEDIA_FAST_FORWARD -> {
                viewModel.mpv.seekRelative(30.0)
                return true
            }
            KeyEvent.KEYCODE_MEDIA_STEP_BACKWARD, KeyEvent.KEYCODE_MEDIA_REWIND -> {
                viewModel.mpv.seekRelative(-30.0)
                return true
            }
            KeyEvent.KEYCODE_VOLUME_MUTE -> {
                // 多画面模式下静音键用于切换「声音固定 / 跟随焦点」，直接静音 mpv 会与音频归属状态脱节
                if (viewModel.multiViewState.value.active) {
                    viewModel.toggleMultiViewAudioPin()
                } else {
                    viewModel.mpv.toggleMute()
                }
                return true
            }
        }

        // 仅在 TV 模式下处理 DPAD 方向键
        val isTv = isTvMode()
        if (!isTv) {
            // PHONE 模式下也处理一些快捷键（方便外接键盘测试）
            when (keyCode) {
                KeyEvent.KEYCODE_SPACE -> {
                    viewModel.mpv.togglePause()
                    return true
                }
                KeyEvent.KEYCODE_M -> {
                    if (viewModel.multiViewState.value.active) viewModel.toggleMultiViewAudioPin()
                    else viewModel.mpv.toggleMute()
                    return true
                }
                // 音量键交给系统处理（PHONE 模式不拦截，显示系统音量条）
            }
            return super.onKeyDown(keyCode, event)
        }

        // TV 模式 DPAD 处理
        // 面板打开时，方向键和确认键交给 Compose 焦点系统在面板内导航，
        // 不再全局拦截为切频道/切面板（与 PC 端面板内键盘导航一致）。
        // 字母键（SPACE/M）和音量键仍由这里处理播放控制。
        val isDpadNavigation = keyCode == KeyEvent.KEYCODE_DPAD_UP ||
                keyCode == KeyEvent.KEYCODE_DPAD_DOWN ||
                keyCode == KeyEvent.KEYCODE_DPAD_LEFT ||
                keyCode == KeyEvent.KEYCODE_DPAD_RIGHT ||
                keyCode == KeyEvent.KEYCODE_DPAD_CENTER ||
                keyCode == KeyEvent.KEYCODE_ENTER
        // 侧边栏打开时 OK 键由 dispatchKeyEvent 传给 Compose 焦点系统处理（菜单项点击），
        // 关闭侧边栏由 BACK 键或菜单项 onClick 处理，此处不重复处理避免逻辑冲突。
        if (viewModel.anyPanelOpen && isDpadNavigation) {
            // 交给 Compose 焦点系统处理（在面板内导航/确认）
            return super.onKeyDown(keyCode, event)
        }
        // 首页模式：方向键/OK 交给 Compose 焦点系统（宫格频道卡/底部 tab/EPG 时间线网格导航）。
        // 否则首页按方向键会被下方全局逻辑拦截为切频道，TV 遥控器在首页永远无法移动焦点。
        if (viewModel.showHome.value && isDpadNavigation) {
            return super.onKeyDown(keyCode, event)
        }

        // 多画面模式：方向键全部用于切换焦点视口（无面板打开时）。
        // 多画面激活时方向键不再切频道/seek，避免误切主画面频道；
        // 用户切主画面频道需通过统一面板的频道列表（点击频道调用 playChannel）。
        // moveMultiViewFocus 返回 false（如 DUAL 模式上下键）时也拦截，避免触发切频道。
        if (viewModel.multiViewState.value.active) {
            val direction = when (keyCode) {
                KeyEvent.KEYCODE_DPAD_LEFT -> 0
                KeyEvent.KEYCODE_DPAD_UP -> 1
                KeyEvent.KEYCODE_DPAD_RIGHT -> 2
                KeyEvent.KEYCODE_DPAD_DOWN -> 3
                else -> -1
            }
            if (direction >= 0) {
                viewModel.moveMultiViewFocus(direction)
                return true
            }
        }

        // 分屏播放页兜底：事件能落到这里说明 Compose 焦点系统没有消费该按键，两种情况：
        // a) 焦点树无活跃焦点节点（初焦请求被异步加载重组清掉、或电视端时序异常）
        //    → 焦点归零，重新请求到视频区；
        // b) 焦点仍在树内，但方向键几何搜索到边缘无候选（右面板最右按钮/列表末行/
        //    控制栏最左最右/顶栏）。情况 b 此前也被无差别归零到视频区，
        //    导致用户每次按到边缘焦点都跳回视频区——"切着切着焦点消失"的根源。
        //    现改为原地保持焦点，仅消费事件防止落到下方全局切台/seek 兜底。
        if (isLandscapeMode() && viewModel.landscapeSplitMode.value && !viewModel.showHome.value) {
            val isDirectional = keyCode == KeyEvent.KEYCODE_DPAD_UP ||
                    keyCode == KeyEvent.KEYCODE_DPAD_DOWN ||
                    keyCode == KeyEvent.KEYCODE_DPAD_LEFT ||
                    keyCode == KeyEvent.KEYCODE_DPAD_RIGHT
            val isOk = keyCode == KeyEvent.KEYCODE_DPAD_CENTER || keyCode == KeyEvent.KEYCODE_ENTER
            if (isDirectional || isOk) {
                // ③ 判据收进 FocusRecovery（与首页/侧栏/EPG 共用同一套）：
                // 树内还有焦点 = 边缘无候选 → 原地保持；
                // 树内真空 = 真正丢焦点 → 归零到视频区（OK 键同样触发恢复）。
                val decision = FocusRecovery.decide(
                    FocusRecoveryInput(treeHasFocus = viewModel.splitTreeHasFocus, directionalOrConfirm = true)
                )
                if (decision == FocusRecoveryAction.RESET_TO_PRIMARY) {
                    viewModel._splitFocusResetTick.value++
                }
                return true
            }
        }

        when (keyCode) {
            KeyEvent.KEYCODE_DPAD_UP -> {
                viewModel.prevChannel()
                return true
            }
            KeyEvent.KEYCODE_DPAD_DOWN -> {
                viewModel.nextChannel()
                return true
            }

            KeyEvent.KEYCODE_DPAD_LEFT -> {
                // 左键：快退。单击 -15s；按住 0.5s 后线性加速，松手一次性提交。
                // 纯直播不支持时移时只提示，不拉流、不空转、不进入时移。
                if ((event?.repeatCount ?: 0) > 0) return true
                viewModel.beginTvSeekHold(-1)
                return true
            }
            KeyEvent.KEYCODE_DPAD_RIGHT -> {
                // 右键：快进。单击 +15s；按住 0.5s 后线性加速，松手一次性提交。
                if ((event?.repeatCount ?: 0) > 0) return true
                viewModel.beginTvSeekHold(1)
                return true
            }
            KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER -> {
                // 多画面模式：OK 键打开统一面板，让用户在频道列表中选择频道添加到焦点视口。
                // （多画面模式下添加副画面的唯一入口；控制层可通过 MENU 键或其他方式显示）
                if (viewModel.multiViewState.value.active) {
                    viewModel.toggleTvUnifiedPanel()
                    return true
                }
                // OK 键：短按打开统一面板，长按显示控制层。
                // startTracking() 启动长按检测，onKeyLongPress 在长按超时（~500ms）后触发，
                // onKeyUp 在松开时触发：长按已处理则跳过，否则短按打开统一面板。
                //
                // 重要：长按期间系统会重复发送 ACTION_DOWN（key repeat，repeatCount > 0），
                // 不能在重复事件中重置 okKeyLongPressed，否则会覆盖 onKeyLongPress 设置的 true，
                // 导致松手时 onKeyUp 误判为短按，触发统一面板。
                if (event != null && event.repeatCount == 0) {
                    okKeyLongPressed = false
                    event.startTracking()
                }
                return true
            }
            KeyEvent.KEYCODE_SPACE -> {
                viewModel.mpv.togglePause()
                return true
            }
            KeyEvent.KEYCODE_M -> {
                if (viewModel.multiViewState.value.active) viewModel.toggleMultiViewAudioPin()
                else viewModel.mpv.toggleMute()
                return true
            }
            KeyEvent.KEYCODE_VOLUME_UP -> {
                viewModel.mpv.adjustVolume(5)
                return true
            }
            KeyEvent.KEYCODE_VOLUME_DOWN -> {
                viewModel.mpv.adjustVolume(-5)
                return true
            }
        }

        return super.onKeyDown(keyCode, event)
    }

    /**
     * 长按 OK 键（DPAD_CENTER/ENTER）显示控制层。
     *
     * 与 onKeyDown + onKeyUp 配合实现：
     * - onKeyDown: startTracking() 启动长按检测
     * - onKeyLongPress: 长按超时触发，显示控制层并标记
     * - onKeyUp: 松开时，长按已处理则跳过，否则短按打开统一面板
     *
     * 设计原因：短按打开统一面板后焦点会落到频道列表，
     * 若用长按打开统一面板，松开时的 KEYUP 会被 Compose 焦点系统消费，
     * 直接选中频道导致面板关闭。改为短按打开面板（无后续按键事件，
     * 不会误选），长按显示控制层（控制层不抢焦点）。
     */
    override fun onKeyLongPress(keyCode: Int, event: KeyEvent?): Boolean {
        if (keyCode == KeyEvent.KEYCODE_DPAD_CENTER || keyCode == KeyEvent.KEYCODE_ENTER) {
            okKeyLongPressed = true
            // TV 模式：长按显示控制层（auto-hide），仅全屏播放页（全屏底栏为全屏专属）
            if (isTvMode() && !viewModel.anyPanelOpen && isFullscreenPlayback()) {
                viewModel.showControlsAutoHide()
                Log.i(TAG, "Long press OK: show controls")
                return true
            }
        }
        return super.onKeyLongPress(keyCode, event)
    }

    /**
     * OK 键松开：长按已处理（显示控制层）则跳过，否则短按打开统一面板。
     */
    override fun onKeyUp(keyCode: Int, event: KeyEvent?): Boolean {
        if (keyCode == KeyEvent.KEYCODE_DPAD_CENTER || keyCode == KeyEvent.KEYCODE_ENTER) {
            if (okKeyLongPressed) {
                okKeyLongPressed = false
                return true
            }
            if (isTvMode()) {
                return true
            }
            if (viewModel.anyPanelOpen) {
                return super.onKeyUp(keyCode, event)
            }
            // 分屏布局没有可呼出的侧边栏/全屏底栏：返回 super 等于把 OK 吞掉。
            // 平板档的 OK 归 Compose 焦点系统（激活焦点项），保持原样；
            // 强制手机档在这里直接打开主菜单，否则分屏页上遥控器没有任何可用入口。
            // 注意：焦点在可点击行上时 Compose 会消费 KEYUP 直接激活该行，走不到这里，
            // 两种情况互斥，不会出现"既换台又弹菜单"。
            if (isLandscapeMode() && !isFullscreenPlayback()) {
                if (isTvMode() || isTabletMode()) return super.onKeyUp(keyCode, event)
                toggleMainMenuFromRemote()
                Log.i(TAG, "Short press OK in split: toggle main menu")
                return true
            }
            // 短按 OK 键：打开侧边栏（替代统一面板，适配无菜单键遥控器）
            viewModel.setLandscapeSidebarVisible(!viewModel.landscapeSidebarVisible.value)
            Log.i(TAG, "Short press OK: toggle sidebar")
            return true
        }
        return super.onKeyUp(keyCode, event)
    }

    /**
     * 界面模式 → 屏幕方向。
     *
     * 手动指定「TV / 平板」必须横屏：这两种布局没有竖屏形态，手机竖屏下强制进入会渲染成
     * 竖屏页面且进不了频道/设置，等同死界面。「自动 / 手机」恢复跟随设备方向。
     * 大屏设备（sw>=600dp）系统会忽略 requestedOrientation，再用应用内伪横屏兜底。
     */
    private fun applyUiModeOrientation(pref: UiModePreference) {
        val forcedLandscape = pref == UiModePreference.TV || pref == UiModePreference.TABLET
        // 只在「进入强制横屏」与「从强制横屏切回」时改写方向，避免把全屏按钮设置的横屏也覆盖掉
        if (!forcedLandscape && !uiModeForcedLandscape) return
        val target = if (forcedLandscape) {
            android.content.pm.ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        } else {
            android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
        if (requestedOrientation != target) {
            Log.i(TAG, "applyUiModeOrientation: pref=${pref.storageValue} -> $target")
            try {
                requestedOrientation = target
                Log.i(TAG, "applyUiModeOrientation: requestedOrientation now=${requestedOrientation}")
            } catch (e: Exception) {
                Log.w(TAG, "applyUiModeOrientation failed: ${e.message}")
            }
        }
        val portrait = resources.configuration.orientation ==
                android.content.res.Configuration.ORIENTATION_PORTRAIT
        val needPseudo = forcedLandscape && portrait
        uiModeForcedLandscape = forcedLandscape
        if (viewModel.forceLandscapeLayout.value != needPseudo) {
            viewModel.setForceLandscapeLayout(needPseudo)
        }
    }

    /** 是否正由界面模式强制横屏：用于区分模式切换与全屏按钮自己设置的横屏 */
    private var uiModeForcedLandscape = false

    override fun onConfigurationChanged(newConfig: android.content.res.Configuration) {
        super.onConfigurationChanged(newConfig)
        // Activity 声明了 configChanges=orientation|screenSize，旋转不会重建：
        // 这里重新核对伪横屏兜底是否还需要
        applyUiModeOrientation(viewModel.uiModePref.value)
    }

    /** 全屏切换：竖屏→强制横屏（落全屏视频页而不是分屏页），横屏→跟随传感器（可回竖屏）。
     * 大屏设备（sw>=600dp）系统会忽略 requestedOrientation，此时由
     * forceLandscapeLayout 驱动应用内伪横屏布局，保证全屏按钮始终有效。 */
    /**
     * 全屏切换 —— 全屏唯一入口（视频层全屏按钮、横屏分屏页全屏键、双击手势都走这里）。
     *
     * 竖屏播放页：转横屏并直接落全屏视频页（不再先经过分屏页）；
     * 横屏分屏页（手机横屏 / 平板）：只切换布局档位，一步进视频铺满全屏；
     * 已处于全屏：退出回进入前的布局，按钮连点不会多退一层。
     */
    fun toggleFullscreen() {
        try {
            // 已处于全屏：同一个入口直接退出（竖屏入口同时转回竖屏，分屏入口回分屏页）
            if (viewModel.fullscreenActive.value || viewModel.portraitFullscreen.value) {
                Log.i(TAG, "toggleFullscreen: exit fullscreen")
                viewModel.exitFullscreen()
                return
            }
            // TV / 平板模式方向已被界面模式锁死，只切布局档位，不动 requestedOrientation。
            // 伪横屏（大屏不跟随 requestedOrientation）物理竖屏但界面已是横屏布局，同样不转屏。
            val pref = viewModel.uiModePref.value
            val landscapeLocked = pref == UiModePreference.TV || pref == UiModePreference.TABLET
            val portrait = !landscapeLocked && !viewModel.forceLandscapeLayout.value &&
                resources.configuration.orientation ==
                android.content.res.Configuration.ORIENTATION_PORTRAIT
            Log.i(TAG, "toggleFullscreen: portrait=$portrait locked=$landscapeLocked")
            if (portrait) {
                // 先进全屏态再转屏：横屏落地时直接渲染全屏页，不闪分屏页
                cancelPortraitOrientationUnlock()
                viewModel.enterFullscreen(fromPortrait = true)
                viewModel.setForceLandscapeLayout(true)
                requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
            } else {
                viewModel.enterFullscreen(fromPortrait = false)
            }
        } catch (e: Exception) {
            Log.w(TAG, "toggleFullscreen failed: ${e.message}")
        }
    }

    /** 退出竖屏全屏后等待「设备转正」再恢复自动旋转的监听器 */
    private var portraitOrientationUnlock: android.view.OrientationEventListener? = null

    private fun cancelPortraitOrientationUnlock() {
        portraitOrientationUnlock?.disable()
        portraitOrientationUnlock = null
    }

    /**
     * 退出竖屏进入的横屏全屏：强制转回竖屏。
     *
     * 不能只 setForceLandscapeLayout(false) + UNSPECIFIED：退出时用户通常仍横握手机，
     * 传感器会立刻把界面转回横屏，看起来像没退出；也不能一直锁竖屏，否则之后手动横屏
     * 就看不到分屏页。所以先强制竖屏，等设备物理转正后再恢复跟随传感器。
     */
    private fun leavePortraitFullscreen() {
        try {
            cancelPortraitOrientationUnlock()
            val autoRotate = android.provider.Settings.System.getInt(
                contentResolver,
                android.provider.Settings.System.ACCELEROMETER_ROTATION,
                0
            ) == 1
            if (!autoRotate) {
                // 自动旋转关闭：直接恢复系统方向偏好（此时用户偏好就是竖屏）
                requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
                return
            }
            requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
            val listener = object : android.view.OrientationEventListener(this) {
                override fun onOrientationChanged(orientation: Int) {
                    if (orientation == ORIENTATION_UNKNOWN) return
                    val physicallyPortrait = orientation < 45 || orientation > 315
                    if (physicallyPortrait) {
                        cancelPortraitOrientationUnlock()
                        if (requestedOrientation != android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED) {
                            requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
                        }
                    }
                }
            }
            if (listener.canDetectOrientation()) {
                portraitOrientationUnlock = listener
                listener.enable()
            } else {
                requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
            }
        } catch (e: Exception) {
            Log.w(TAG, "leavePortraitFullscreen failed: ${e.message}")
            requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
    }

    /**
     * 手动进入 PiP 模式（主菜单/控制层按钮触发）。
     * 与 onUserLeaveHint 自动进入不同，这是用户主动请求 PiP。
     */
    fun enterPipManual() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
            && packageManager.hasSystemFeature("android.software.picture_in_picture")
        ) {
            try {
                // 先把界面收成「只有视频」再进小窗：进入动画的首帧就是纯视频，
                // 不会把控制层/底栏一起缩进小窗
                viewModel.setPipMode(true)
                if (!enterPictureInPictureMode(buildPipParams())) {
                    viewModel.setPipMode(false)
                    viewModel.showOsd("画中画", "不支持或失败")
                }
                Log.i(TAG, "Manual PiP entered")
            } catch (e: Exception) {
                viewModel.setPipMode(false)
                Log.w(TAG, "Manual PiP failed: ${e.message}")
                viewModel.showOsd("画中画", "不支持或失败")
            }
        } else {
            viewModel.showOsd("画中画", "设备不支持")
        }
    }

    /**
     * 处理外部文件打开 Intent（文件关联）。
     * 支持 VIEW intent 打开 M3U/M3U8 播放列表和视频文件。
     */
    private fun handleIntent(intent: android.content.Intent?) {
        if (intent == null || intent.action != android.content.Intent.ACTION_VIEW) return
        val uri = intent.data ?: return
        val mimeType = intent.type ?: ""
        Log.i(TAG, "handleIntent: uri=$uri, mime=$mimeType")
        // 判断是播放列表还是视频文件
        val isPlaylist = mimeType.contains("mpegurl") ||
                uri.toString().lowercase().endsWith(".m3u") ||
                uri.toString().lowercase().endsWith(".m3u8")
        if (isPlaylist) {
            viewModel.openPlaylistFromUri(uri.toString(), uri.lastPathSegment ?: "播放列表")
        } else {
            viewModel.playLocalVideo(uri.toString())
        }
        // 清除 action 避免旋转屏幕时重复触发
        intent.action = null
    }

    /** 画中画下被再次拉起：已请求退出 PiP，等 onResume / post 兜底执行一次 */
    private var pipExitRequested = false
    /** 退出请求已发出，等 PiP 回调清除，避免与 onNewIntent 重复拉起 */
    private var pipExitInFlight = false
    /** 主动退出 PiP 后的抑制截止时间（uptimeMillis），期间不再自动进入小窗 */
    private var suppressAutoPipUntil = 0L

    /**
     * 退出画中画并把任务切回全屏。
     * 系统没有公开的"退出 PiP"接口，用 singleTask 复用实例再次拉起本 Activity，
     * 任务回前台后系统会自动收到 PiP 退出回调；界面不重建、播放不重载。
     */
    private fun exitPipToFullscreen() {
        if (pipExitInFlight) return
        pipExitInFlight = true
        val now = android.os.SystemClock.elapsedRealtime()
        if (suppressAutoPipUntil <= now) {
            // 退出动作本身会被系统当成一次"用户离开"，这里短暂抑制自动重入，
            // 否则会 Exited PiP → Entered PiP 反复抖动（已有窗口不延长）
            suppressAutoPipUntil = now + 4000L
        }
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                // autoEnter 也必须临时关掉：否则系统在退出瞬间就把任务拉回小窗
                setPictureInPictureParams(
                    PictureInPictureParams.Builder()
                        .setAutoEnterEnabled(false)
                        .setSeamlessResizeEnabled(true)
                        .build()
                )
            }
            // 给系统一帧时间应用 autoEnter=false，再拉起全屏，避免参数还没生效就重入小窗
            window.decorView.postDelayed({
                try {
                    // 用 Launcher 启动应用的等价 intent（MAIN/LAUNCHER），
                    // 普通 component intent 在 pinned 任务里会被当成"仍开在小窗"
                    startActivity(
                        android.content.Intent(android.content.Intent.ACTION_MAIN).apply {
                            addCategory(android.content.Intent.CATEGORY_LAUNCHER)
                            setClassName(packageName, MainActivityCompose::class.java.name)
                            addFlags(
                                android.content.Intent.FLAG_ACTIVITY_NEW_TASK
                                    or android.content.Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED
                            )
                        }
                    )
                    Log.i(TAG, "PiP exit requested: bringing task to fullscreen")
                } catch (e: Exception) {
                    pipExitInFlight = false
                    Log.w(TAG, "PiP exit failed: ${e.message}")
                }
            }, 150L)
        } catch (e: Exception) {
            pipExitInFlight = false
            Log.w(TAG, "PiP exit failed: ${e.message}")
        }
    }

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        // singleTask：重复点图标只投递到这里，不会再堆出新实例。
        // 若实例仍在小窗里，等系统先尝试展开；600ms 后还在小窗才主动拉起全屏兜底
        // （直接 startActivity 在个别车机 ROM 上会被当成异常行为强杀进程）。
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N
            && isInPictureInPictureMode && !pipExitInFlight
        ) {
            suppressAutoPipUntil = android.os.SystemClock.elapsedRealtime() + 4000L
            pipExitRequested = true
            window.decorView.postDelayed({
                if (pipExitRequested) {
                    pipExitRequested = false
                    if (isInPictureInPictureMode) exitPipToFullscreen()
                }
            }, 300L)
        }
        handleIntent(intent)
    }

    private fun buildPipParams(): PictureInPictureParams {
        val builder = PictureInPictureParams.Builder()
        val mpv = MpvController.getInstance()
        mpv.getVideoAspectRatio()?.let { ratio -> builder.setAspectRatio(ratio) }
        mpv.getVideoBoundsOnScreen()?.let { rect -> builder.setSourceRectHint(rect) }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            // 不用 autoEnter：系统在退出小窗的瞬间会判定"用户离开"并把任务又拉回小窗，
            // 表现为点图标回不到全屏（车机上还会反复 Exited/Entered）。进小窗统一走 onUserLeaveHint。
            builder.setAutoEnterEnabled(false)
            builder.setSeamlessResizeEnabled(true)
        }
        return builder.build()
    }

    /**
     * 用户按 HOME 键离开应用时自动进入 PiP（如果正在播放且支持 PiP）。
     *
     * PiP 增强（与 Android 最佳实践对齐）：
     * - setAspectRatio：按视频实际宽高比设置 PiP 窗口，消除黑边
     * - setSourceBoundsHint：从视频区域平滑动画过渡到 PiP 窗口
     * - Android 12+：setAutoEnterEnabled + setSeamlessResizeEnabled
     */
    override fun onUserLeaveHint() {
        super.onUserLeaveHint()
        // 主动退出 PiP 回到全屏时会触发一次"用户离开"，此时不能再自动入小窗
        if (android.os.SystemClock.elapsedRealtime() < suppressAutoPipUntil) return
        // 大屏（TV/车机一体屏）不自动进小窗：这类设备没有便捷的"点图标回全屏"，
        // 小窗残留会直接把主界面挡掉；手机/平板保持原有自动 PiP 行为。
        if (viewModel.uiMode.value.isTV || !UiModeDetector.isHandheld(this)) {
            Log.i(TAG, "Auto PiP skipped: uiMode=${viewModel.uiMode.value.name} handheld=${UiModeDetector.isHandheld(this)}")
            return
        }
        val mpv = MpvController.getInstance()
        // 仅在播放中（fileLoaded 且 !paused）才自动进入 PiP
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
            && packageManager.hasSystemFeature("android.software.picture_in_picture")
            && mpv.fileLoaded.value && !mpv.paused.value
        ) {
            try {
                // 与手动入口同一套：先收成纯视频再进小窗，所有入口在小窗里的画面一致
                viewModel.setPipMode(true)
                if (!enterPictureInPictureMode(buildPipParams())) {
                    viewModel.setPipMode(false)
                }
                Log.i(TAG, "Auto-entered PiP on user leave")
            } catch (e: Exception) {
                viewModel.setPipMode(false)
                Log.w(TAG, "Auto PiP failed: ${e.message}")
            }
        }
    }

    /**
     * PiP 模式变化回调：进入 PiP 时收起所有面板与控制层（组合树只剩视频层），
     * 退出 PiP 时按进入前的状态恢复控制层。
     */
    override fun onPictureInPictureModeChanged(isInPictureInPictureMode: Boolean) {
        super.onPictureInPictureModeChanged(isInPictureInPictureMode)
        if (isInPictureInPictureMode) {
            // 进入 PiP 时保持播放器不动，不要重载
            viewModel.setPipMode(true)
            Log.i(TAG, "Entered PiP: video-only")
        } else {
            // 退出 PiP 时不要重载视频，只是恢复界面
            pipExitRequested = false
            pipExitInFlight = false
            viewModel.setPipMode(false)
            // 退出小窗后系统会重新显示状态栏，这里按当前页面重放（全屏播放页继续隐藏）
            reapplySystemBars()
            Log.i(TAG, "Exited PiP: controls restored")
        }
    }


    override fun onDestroy() {
        super.onDestroy()
        // 回调持有 Activity 强引用：这里先解除，避免 ViewModel 在极端情况下比 Activity 活得更久。
        viewModel.onEnterPip = null
        viewModel.onToggleFullscreen = null
        viewModel.onExitPortraitFullscreen = null
        portraitOrientationUnlock?.disable()
        portraitOrientationUnlock = null
        // 停止并释放当前活跃播放器（MPV）
        // 注意：MPVView.destroy()（销毁 mpv 原生实例）由 AndroidView 的 onRelease 处理
        // 这里 stop + detach 当前播放器，避免 native 资源（解码器/缓冲队列/observer）泄漏
        try {
            val player = viewModel.mpv
            player.stop()
            player.detach()
        } catch (e: Throwable) {
            Log.w(TAG, "Player cleanup failed: ${e.message}")
        }
        // 兜底：确保 MpvController 的 EventObserver 被移除（即使当前播放器不是 MPV）
        try {
            val mpv = MpvController.getInstance()
            mpv.detach()
        } catch (e: Throwable) {
            Log.w(TAG, "MpvController cleanup failed: ${e.message}")
        }
        // 标记正常退出（NativeCrashLogger 据此判断下次启动是否需要保存崩溃日志）。
        // 仅当 Activity 真正结束且不是配置变化时才标记：深浅色/语言/字体缩放/密度变化
        // 也会走到 onDestroy，但进程仍然存活，此时标记会让同进程内后续的 native 崩溃永久漏报。
        if (isFinishing && !isChangingConfigurations) {
            try {
                NativeCrashLogger.markCleanExit(application)
            } catch (e: Throwable) {
                Log.w(TAG, "NativeCrashLogger markCleanExit failed: ${e.message}")
            }
        } else {
            Log.i(TAG, "onDestroy: skip markCleanExit (isFinishing=$isFinishing, " +
                "isChangingConfigurations=$isChangingConfigurations)")
        }
        Log.i(TAG, "onDestroy")
    }
}
