package com.iptv.scanner.editor.pro.ui.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * BACK 策略的层优先级与"永不落到系统默认行为"不变量。
 *
 * 这些用例同时充当行为基线：影子运行期间若线上日志出现 policy != legacy，
 * 应当能在这里找到对应组合。
 */
class TvKeyPolicyTest {

    private fun base() = TvBackInput(tvMode = true, landscape = true, showHome = false)

    @Test
    fun `exit confirm is the topmost layer`() {
        val input = base().copy(
            exitConfirmOpen = true,
            stylePickerOpen = true,
            panelOpen = true,
            controlsVisible = true,
            multiViewActive = true,
            catchupOrTimeshift = true
        )
        assertEquals(BackAction.ExitAppNow, TvKeyPolicy.decideBack(input))
    }

    /**
     * 退出确认弹窗打开但已超出「再按一次即退出」的时间窗：
     * BACK 只让弹窗保持并重新计时，不能直接退出。
     */
    @Test
    fun `exit confirm after window restarts instead of exiting`() {
        val input = base().copy(exitConfirmOpen = true, exitConfirmInWindow = false)
        assertEquals(BackAction.ShowExitConfirm, TvKeyPolicy.decideBack(input))
        // 重新计时后窗口内的那一下才是直退
        assertEquals(
            BackAction.ExitAppNow,
            TvKeyPolicy.decideBack(input.copy(exitConfirmInWindow = true))
        )
    }

    @Test
    fun `style picker wins over panels`() {
        val input = base().copy(stylePickerOpen = true, panelOpen = true, controlsVisible = true)
        assertEquals(BackAction.CloseStylePicker, TvKeyPolicy.decideBack(input))
    }

    @Test
    fun `page layer pops before panels`() {
        val input = base().copy(pageLayerOpen = true, panelOpen = true, controlsVisible = true)
        assertEquals(BackAction.PopPageLayer, TvKeyPolicy.decideBack(input))
    }

    /**
     * 同窗口浮层（对话框 / 底部弹层）在 Activity 侧按「页面层」登记：
     * 全屏播放页上开着一个浮层时，BACK 必须退浮层，不能直接弹退出确认。
     */
    @Test
    fun `overlay over fullscreen pops instead of showing exit confirm`() {
        val input = base().copy(pageLayerOpen = true, showHome = false, splitMode = false)
        assertEquals(BackAction.PopPageLayer, TvKeyPolicy.decideBack(input))
    }

    /** 浮层里再开浮层：只要还有页面层，BACK 就继续逐级退，直到退完才轮到退出确认。 */
    @Test
    fun `nested overlays keep popping before exit confirm`() {
        val withLayers = base().copy(pageLayerOpen = true, showHome = false, splitMode = false)
        assertEquals(BackAction.PopPageLayer, TvKeyPolicy.decideBack(withLayers))
        val withoutLayers = withLayers.copy(pageLayerOpen = false)
        assertEquals(BackAction.ShowExitConfirm, TvKeyPolicy.decideBack(withoutLayers))
    }

    @Test
    fun `panel closes before controls`() {
        val input = base().copy(panelOpen = true, controlsVisible = true, multiViewActive = true)
        assertEquals(BackAction.ClosePanel, TvKeyPolicy.decideBack(input))
    }

    /**
     * 电视设置窗口：焦点在右侧条目列时，BACK 只退回左侧分组列（窗口保持打开），
     * 不能被当成「关面板」一步关掉，更不能一步弹到退出确认。
     */
    @Test
    fun `menu entries return to group list before closing window`() {
        val input = base().copy(panelOpen = true, menuEntriesFocused = true)
        assertEquals(BackAction.MenuBackToGroups, TvKeyPolicy.decideBack(input))
    }

    /** 已经在分组列（右侧列已退回）：同一个 PANEL 层按「关窗口」处理。 */
    @Test
    fun `group list focus closes the settings window`() {
        val input = base().copy(panelOpen = true, menuEntriesFocused = false)
        assertEquals(BackAction.ClosePanel, TvKeyPolicy.decideBack(input))
    }

    /** 窗口里再开浮层（主题 / 界面模式等二级页）：浮层先退，不能先动分组列。 */
    @Test
    fun `page layer pops before menu column`() {
        val input = base().copy(pageLayerOpen = true, menuEntriesFocused = true, panelOpen = true)
        assertEquals(BackAction.PopPageLayer, TvKeyPolicy.decideBack(input))
    }

    /** 退出确认 / 样式弹窗仍压在设置窗口之上。 */
    @Test
    fun `exit confirm and style picker stay above menu column`() {
        val exit = base().copy(exitConfirmOpen = true, menuEntriesFocused = true, panelOpen = true)
        assertEquals(BackAction.ExitAppNow, TvKeyPolicy.decideBack(exit))
        val picker = base().copy(stylePickerOpen = true, menuEntriesFocused = true, panelOpen = true)
        assertEquals(BackAction.CloseStylePicker, TvKeyPolicy.decideBack(picker))
    }

    @Test
    fun `controls close before multi view`() {
        val input = base().copy(controlsVisible = true, multiViewActive = true, catchupOrTimeshift = true)
        assertEquals(BackAction.CloseControls, TvKeyPolicy.decideBack(input))
    }

    @Test
    fun `multi view exits before catchup`() {
        val input = base().copy(multiViewActive = true, catchupOrTimeshift = true)
        assertEquals(BackAction.ExitMultiView, TvKeyPolicy.decideBack(input))
    }

    @Test
    fun `catchup exits before portrait fullscreen`() {
        val input = base().copy(catchupOrTimeshift = true, portraitFullscreen = true)
        assertEquals(BackAction.ExitCatchup, TvKeyPolicy.decideBack(input))
    }

    @Test
    fun `portrait fullscreen exits before split`() {
        val input = base().copy(portraitFullscreen = true, splitMode = true)
        assertEquals(BackAction.ExitPortraitFullscreen, TvKeyPolicy.decideBack(input))
    }

    @Test
    fun `tv split leaves split instead of reopening sidebar`() {
        val input = base().copy(splitMode = true)
        assertEquals(BackAction.LeaveSplit, TvKeyPolicy.decideBack(input))
    }

    @Test
    fun `tv fullscreen goes straight to exit confirm`() {
        val input = base().copy(splitMode = false, showHome = false)
        assertEquals(BackAction.ShowExitConfirm, TvKeyPolicy.decideBack(input))
    }

    @Test
    fun `tv home shows exit confirm`() {
        val input = base().copy(showHome = true, splitMode = true)
        assertEquals(BackAction.ShowExitConfirm, TvKeyPolicy.decideBack(input))
    }

    @Test
    fun `non tv landscape fullscreen enters split`() {
        val input = base().copy(tvMode = false, landscape = true, splitMode = false)
        assertEquals(BackAction.EnterSplit, TvKeyPolicy.decideBack(input))
    }

    @Test
    fun `non tv portrait returns home`() {
        val input = TvBackInput(tvMode = false, landscape = false, showHome = false, splitMode = false)
        assertEquals(BackAction.ReturnHome, TvKeyPolicy.decideBack(input))
    }

    @Test
    fun `non tv home shows exit confirm`() {
        val input = TvBackInput(tvMode = false, landscape = true, showHome = true)
        assertEquals(BackAction.ShowExitConfirm, TvKeyPolicy.decideBack(input))
    }

    @Test
    fun `every action is consumed and never passed to super`() {
        val actions = listOf(
            BackAction.ExitAppNow, BackAction.CloseStylePicker, BackAction.ClosePanel,
            BackAction.CloseControls, BackAction.ExitMultiView, BackAction.ExitCatchup,
            BackAction.ExitPortraitFullscreen, BackAction.LeaveSplit, BackAction.EnterSplit,
            BackAction.PopPageLayer, BackAction.MenuBackToGroups,
            BackAction.ShowExitConfirm, BackAction.ReturnHome
        )
        actions.forEach { assertTrue("${it::class.simpleName} must consume the key", it.alwaysConsumed()) }
    }

    /**
     * 穷举 2^11 组合：策略必须永远返回一个具体动作（不存在"放行"分支），
     * 这是"BACK 不会落到系统 finish()"的机器化证明。
     */
    @Test
    fun `decide never returns null across all flag combinations`() {
        val bools = 11
        for (mask in 0 until (1 shl bools)) {
            val input = TvBackInput(
                exitConfirmOpen = mask and 1 != 0,
                stylePickerOpen = mask and 2 != 0,
                pageLayerOpen = mask and 512 != 0,
                menuEntriesFocused = mask and 1024 != 0,
                panelOpen = mask and 4 != 0,
                controlsVisible = mask and 8 != 0,
                multiViewActive = mask and 16 != 0,
                catchupOrTimeshift = mask and 32 != 0,
                portraitFullscreen = mask and 64 != 0,
                showHome = mask and 128 != 0,
                splitMode = mask and 256 != 0,
                tvMode = true,
                landscape = true
            )
            val action = TvKeyPolicy.decideBack(input)
            assertTrue("mask=$mask expected a consuming action", action.alwaysConsumed())
            assertFalse("mask=$mask leaked to system", action is BackAction.ReturnHome && input.tvMode)
        }
    }

    // -----------------------------------------------------------------
    // 订阅源管理页：展开区 → 展开它的那一行 → 左列条目 → 外层
    // -----------------------------------------------------------------

    /** 二维码展开区打开：BACK 只就地收起，先把焦点还给展开它的那一行。 */
    @Test
    fun `source manage inline area collapses before anything else`() {
        val input = SourceManageBackInput(inlineExpanded = true, railFocused = false)
        assertEquals(SourceManageBackAction.CollapseInline, SourceManageBackPolicy.decide(input))
        // 焦点已经退回左列时展开区早已收起，同样先按展开区处理，不会一跳退出整页
        val stillExpanded = SourceManageBackInput(inlineExpanded = true, railFocused = true)
        assertEquals(SourceManageBackAction.CollapseInline, SourceManageBackPolicy.decide(stillExpanded))
    }

    /** 焦点在右列详情：BACK 先退回左列条目，不能一步关掉整页。 */
    @Test
    fun `source manage detail focus returns to the rail`() {
        val input = SourceManageBackInput(inlineExpanded = false, railFocused = false)
        assertEquals(SourceManageBackAction.BackToRail, SourceManageBackPolicy.decide(input))
    }

    /** 焦点已在左列（本页最上一级）：这才交给外层关页 / 回上一级。 */
    @Test
    fun `source manage rail focus hands back to the outer layer`() {
        val input = SourceManageBackInput(inlineExpanded = false, railFocused = true)
        assertEquals(SourceManageBackAction.LeavePage, SourceManageBackPolicy.decide(input))
    }

    /**
     * 连按 BACK 的层级顺序：展开区 → 该行 → 左列 → 外层，
     * 每一步只退一级，不存在"从展开区一步退出整页"的跳层。
     */
    @Test
    fun `source manage back walks one level at a time`() {
        var expanded = true
        var railFocused = false
        val steps = mutableListOf<SourceManageBackAction>()
        repeat(4) {
            val action = SourceManageBackPolicy.decide(
                SourceManageBackInput(inlineExpanded = expanded, railFocused = railFocused)
            )
            steps.add(action)
            when (action) {
                SourceManageBackAction.CollapseInline -> expanded = false
                SourceManageBackAction.BackToRail -> railFocused = true
                SourceManageBackAction.LeavePage -> Unit
            }
        }
        assertEquals(
            listOf(
                SourceManageBackAction.CollapseInline,
                SourceManageBackAction.BackToRail,
                SourceManageBackAction.LeavePage,
                SourceManageBackAction.LeavePage
            ),
            steps
        )
    }
}
