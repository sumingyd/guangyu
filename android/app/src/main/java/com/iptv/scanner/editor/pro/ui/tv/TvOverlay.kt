package com.iptv.scanner.editor.pro.ui.tv

/**
 * TV 覆盖层快照。
 *
 * 输入是现有的一批布尔状态（不新增任何状态源），由 [TvOverlays.map] 归一成
 * 一个"当前最上层是什么"的枚举，取代调用点自己用多个布尔拼互斥关系。
 *
 * 字段语义与 `AppViewModel.anyPanelOpen` 的或运算保持一致：
 * [exitConfirmOpen] / [stylePickerOpen] / [menuPanelOpen] / [sidebarVisible] /
 * [unifiedPanelOpen] / [otherPanelOpen] 六个里任意一个为 true，就等价于
 * `anyPanelOpen == true`。
 */
data class TvOverlayState(
    val exitConfirmOpen: Boolean = false,
    val stylePickerOpen: Boolean = false,
    val menuPanelOpen: Boolean = false,
    val sidebarVisible: Boolean = false,
    val unifiedPanelOpen: Boolean = false,
    /** 除上面几个之外的面板（设置/EPG 时间轴/工具/字幕等） */
    val otherPanelOpen: Boolean = false,
    val controlsVisible: Boolean = false,
    val multiViewActive: Boolean = false,
    val catchupOrTimeshift: Boolean = false,
    val portraitFullscreen: Boolean = false,
    val showHome: Boolean = false,
    val splitMode: Boolean = false
)

/**
 * 当前最上层。同一时刻只有一个值 —— "面板之间互斥"从调用点的 if 先后顺序，
 * 变成这里的类型事实。
 */
sealed interface TvOverlay {

    /** 无覆盖层，播放器直接吃按键 */
    data object None : TvOverlay
    data object ExitConfirm : TvOverlay
    data object StylePicker : TvOverlay
    data object MenuPanel : TvOverlay
    data object Sidebar : TvOverlay
    data object UnifiedPanel : TvOverlay
    /** 其余面板的统一归类 */
    data object Panel : TvOverlay
    data object Controls : TvOverlay
    data object MultiView : TvOverlay
    data object Catchup : TvOverlay
    data object PortraitFullscreen : TvOverlay
    data object Home : TvOverlay
    data object Split : TvOverlay
    data object Playing : TvOverlay

    /**
     * 是否为"面板型"覆盖层 —— 与 `AppViewModel.anyPanelOpen` 等价。
     * TV 分支用它替代 anyPanelOpen 判断，语义不变但不再需要读 35 个布尔。
     */
    fun blocksPanelKeys(): Boolean = when (this) {
        TvOverlay.ExitConfirm,
        TvOverlay.StylePicker,
        TvOverlay.MenuPanel,
        TvOverlay.Sidebar,
        TvOverlay.UnifiedPanel,
        TvOverlay.Panel -> true
        else -> false
    }
}

object TvOverlays {

    /**
     * 归一化。顺序 = 显示与按键的优先级：
     * 退出确认 → 样式弹窗 → 菜单/侧栏/统一面板/其他面板 → 底栏 → 多画面 →
     * 回看 → 竖屏全屏 → 首页 → 分屏 → 播放中。
     */
    fun map(state: TvOverlayState): TvOverlay = when {
        state.exitConfirmOpen -> TvOverlay.ExitConfirm
        state.stylePickerOpen -> TvOverlay.StylePicker
        state.menuPanelOpen -> TvOverlay.MenuPanel
        state.sidebarVisible -> TvOverlay.Sidebar
        state.unifiedPanelOpen -> TvOverlay.UnifiedPanel
        state.otherPanelOpen -> TvOverlay.Panel
        state.controlsVisible -> TvOverlay.Controls
        state.multiViewActive -> TvOverlay.MultiView
        state.catchupOrTimeshift -> TvOverlay.Catchup
        state.portraitFullscreen -> TvOverlay.PortraitFullscreen
        state.showHome -> TvOverlay.Home
        state.splitMode -> TvOverlay.Split
        else -> TvOverlay.Playing
    }
}
