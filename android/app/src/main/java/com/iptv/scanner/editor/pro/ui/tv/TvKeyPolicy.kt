package com.iptv.scanner.editor.pro.ui.tv

/**
 * BACK 键策略输入快照。
 *
 * 纯数据类，无 Android 依赖：由 Activity 在分发现场读取一次 ViewModel 状态后构造，
 * 策略只在这个快照上做判断，避免"判断过程中状态被别的协程改掉"造成的分支跳变。
 *
 * 字段与现有 `MainActivityCompose.onKeyDown` 的 BACK 链一一对应，
 * 顺序即优先级，见 [TvKeyPolicy.decideBack]。
 */
data class TvBackInput(
    /** 退出确认弹窗已打开 */
    val exitConfirmOpen: Boolean = false,
    /**
     * 退出确认弹窗仍处于「再按一次即退出」的时间窗内（见 [ExitConfirmBackGate]）。
     *
     * 弹窗只是打开还不够：窗口外的 BACK 只让弹窗保持并重新计时，
     * 不能因为"曾经弹过一次"就一按直退。
     */
    val exitConfirmInWindow: Boolean = true,
    /** 底栏样式选择弹窗已打开 */
    val stylePickerOpen: Boolean = false,
    /**
     * 整页二级页 / 横屏首页右侧详情栈在最上层（页面层，不是面板弹层）。
     *
     * 这类层不在 [panelOpen] 里：由页面本地状态承载的那批整页连任一面板布尔都不置位，
     * 所以必须单独建模，否则 BACK 会跳过它们直接关面板 / 弹退出确认。
     */
    val pageLayerOpen: Boolean = false,
    /**
     * 电视设置窗口打开且焦点在右侧条目列。
     *
     * 设置窗口是「左分组列 + 右条目列」两级结构，BACK 必须先退回分组列再关窗口，
     * 不能一按就关闭整个窗口（更不能一步弹到退出确认）。
     */
    val menuEntriesFocused: Boolean = false,
    /** 任意面板打开（含统一面板 / 侧边栏 / 设置 / EPG 时间轴等） */
    val panelOpen: Boolean = false,
    /** 底栏控制层可见 */
    val controlsVisible: Boolean = false,
    /** 多画面激活 */
    val multiViewActive: Boolean = false,
    /** 处于回看 / 时移模式 */
    val catchupOrTimeshift: Boolean = false,
    /** 竖屏进入的横屏全屏 */
    val portraitFullscreen: Boolean = false,
    /** 当前在首页覆盖层 */
    val showHome: Boolean = false,
    /** 分屏播放页 */
    val splitMode: Boolean = false,
    /** TV 形态（TV 无独立首页：全屏即主页） */
    val tvMode: Boolean = true,
    /** 横屏布局 */
    val landscape: Boolean = false
)

/**
 * BACK 键决策结果。
 *
 * 不变量：[alwaysConsumed] 恒为 true —— 任何一层都必须消费按键，
 * 绝不出现"策略放行、事件落到系统默认行为"的情况（那会导致按 BACK 直接退出 App，
 * 或退出确认永远弹不出来）。对应 iqtvlite 的 `BackKeyPolicy.alwaysConsumed()`。
 */
sealed interface BackAction {
    /** 每一层都消费按键，不存在 PASS_TO_SUPER */
    fun alwaysConsumed(): Boolean = true

    /** 退出确认已开：立即退出（与弹窗内"立即退出"保持一致） */
    data object ExitAppNow : BackAction
    /** 关闭底栏样式选择弹窗，保留主菜单 */
    data object CloseStylePicker : BackAction
    /** 页面层回退一级：二级页出栈 → 关整页，落回它下面的层级 */
    data object PopPageLayer : BackAction
    /** 电视设置窗口：右侧条目列退回左侧分组列，窗口保持打开 */
    data object MenuBackToGroups : BackAction
    /** 关闭当前面板（统一面板 / 侧边栏 / 设置 / EPG 等） */
    data object ClosePanel : BackAction
    /** 收起底栏控制层 */
    data object CloseControls : BackAction
    /** 退出多画面 */
    data object ExitMultiView : BackAction
    /** 退出回看 / 时移，恢复直播 */
    data object ExitCatchup : BackAction
    /** 退出竖屏进入的横屏全屏 */
    data object ExitPortraitFullscreen : BackAction
    /** 离开分屏，回到全屏（TV） */
    data object LeaveSplit : BackAction
    /** 进入分屏（非 TV 横屏全屏 → 分屏） */
    data object EnterSplit : BackAction
    /** 显示退出确认对话框 */
    data object ShowExitConfirm : BackAction
    /** 非 TV：回到首页 */
    data object ReturnHome : BackAction
}

/**
 * TV 遥控 BACK 键的纯策略。
 *
 * 目标：把"层顺序"从 if 链里的隐式顺序，变成有名字、可单测的决策表。
 * 当前阶段**只影子运行**——Activity 仍然执行原有逻辑，策略结论只写日志用于比对；
 * 待线上比对无差异后再把执行体切过来。
 */
object TvKeyPolicy {

    /**
     * 按"最上层先关"的顺序决策。顺序与现有实现完全一致：
     * 退出确认 → 样式弹窗 → 页面层 → 设置窗口条目列 → 面板 → 底栏 → 多画面 → 回看 → 竖屏全屏 → 首页/分屏。
     */
    fun decideBack(input: TvBackInput): BackAction = when {
        // 退出确认在最上层，但「再按一次即退出」只在时间窗内成立；
        // 窗外落到「显示退出确认」——弹窗保持、重新计时，与实现里调用 showExitConfirm() 一致
        input.exitConfirmOpen ->
            if (input.exitConfirmInWindow) BackAction.ExitAppNow else BackAction.ShowExitConfirm
        input.stylePickerOpen -> BackAction.CloseStylePicker
        input.pageLayerOpen -> BackAction.PopPageLayer
        input.menuEntriesFocused -> BackAction.MenuBackToGroups
        input.panelOpen -> BackAction.ClosePanel
        input.controlsVisible -> BackAction.CloseControls
        input.multiViewActive -> BackAction.ExitMultiView
        input.catchupOrTimeshift -> BackAction.ExitCatchup
        input.portraitFullscreen -> BackAction.ExitPortraitFullscreen
        input.showHome -> BackAction.ShowExitConfirm
        input.tvMode -> if (input.splitMode) BackAction.LeaveSplit else BackAction.ShowExitConfirm
        input.landscape && !input.splitMode -> BackAction.EnterSplit
        else -> BackAction.ReturnHome
    }
}

/**
 * 订阅源管理页（左列条目 + 右列详情）的 BACK 层级输入快照。
 *
 * 右列详情的「展开区」是就地展开的（局域网管理的二维码），不属于页面层，
 * 也不能当成新页面：BACK 必须在「展开区 → 展开它的那一行 → 左列条目」之间逐级退回，
 * 最后一级才交给外层（关整页 / 回上一级）。
 */
data class SourceManageBackInput(
    /** 右列当前条目的就地展开区已展开（二维码区） */
    val inlineExpanded: Boolean = false,
    /** 焦点当前停在左列条目上（本页最上一级） */
    val railFocused: Boolean = false
)

/** 订阅源管理页 BACK 的落点 */
sealed interface SourceManageBackAction {
    /** 收起就地展开区，焦点回到展开它的那一行 */
    data object CollapseInline : SourceManageBackAction
    /** 焦点从右列详情退回左列条目 */
    data object BackToRail : SourceManageBackAction
    /** 本页已无更内层可退：交给外层（关整页 / 上一级） */
    data object LeavePage : SourceManageBackAction
}

/**
 * 订阅源管理页 BACK 的纯策略：只按"展开区 → 该行 → 左列"的层级给结论，
 * 不碰焦点与组合，便于单测（见 TvKeyPolicyTest）。
 */
object SourceManageBackPolicy {
    fun decide(input: SourceManageBackInput): SourceManageBackAction = when {
        input.inlineExpanded -> SourceManageBackAction.CollapseInline
        !input.railFocused -> SourceManageBackAction.BackToRail
        else -> SourceManageBackAction.LeavePage
    }
}
