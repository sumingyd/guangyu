package com.iptv.scanner.editor.pro.ui.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * TvOverlay 的互斥与优先级。
 *
 * 重点不是"哪个名字更好听"，而是证明两件事：
 * 1) 同一时刻只会归一出一个覆盖层；
 * 2) blocksPanelKeys() 与 AppViewModel.anyPanelOpen 的或运算完全等价，
 *    这样 TV 分支把 anyPanelOpen 换成 tvPanelOpen 才是无行为变更的重构。
 */
class TvOverlayTest {

    @Test
    fun `no overlay means playing`() {
        assertEquals(TvOverlay.Playing, TvOverlays.map(TvOverlayState()))
    }

    @Test
    fun `exit confirm is topmost`() {
        val state = TvOverlayState(
            exitConfirmOpen = true,
            stylePickerOpen = true,
            menuPanelOpen = true,
            controlsVisible = true,
            multiViewActive = true,
            showHome = true
        )
        assertEquals(TvOverlay.ExitConfirm, TvOverlays.map(state))
    }

    @Test
    fun `style picker beats panels`() {
        val state = TvOverlayState(stylePickerOpen = true, menuPanelOpen = true, sidebarVisible = true)
        assertEquals(TvOverlay.StylePicker, TvOverlays.map(state))
    }

    @Test
    fun `panel priority is menu then sidebar then unified then other`() {
        assertEquals(
            TvOverlay.MenuPanel,
            TvOverlays.map(TvOverlayState(menuPanelOpen = true, sidebarVisible = true, unifiedPanelOpen = true))
        )
        assertEquals(
            TvOverlay.Sidebar,
            TvOverlays.map(TvOverlayState(sidebarVisible = true, unifiedPanelOpen = true, otherPanelOpen = true))
        )
        assertEquals(
            TvOverlay.UnifiedPanel,
            TvOverlays.map(TvOverlayState(unifiedPanelOpen = true, otherPanelOpen = true))
        )
        assertEquals(TvOverlay.Panel, TvOverlays.map(TvOverlayState(otherPanelOpen = true)))
    }

    @Test
    fun `panel beats controls and multi view`() {
        val state = TvOverlayState(otherPanelOpen = true, controlsVisible = true, multiViewActive = true)
        assertEquals(TvOverlay.Panel, TvOverlays.map(state))
    }

    @Test
    fun `controls beat multi view and catchup`() {
        val state = TvOverlayState(controlsVisible = true, multiViewActive = true, catchupOrTimeshift = true)
        assertEquals(TvOverlay.Controls, TvOverlays.map(state))
    }

    @Test
    fun `multi view beats catchup`() {
        val state = TvOverlayState(multiViewActive = true, catchupOrTimeshift = true, portraitFullscreen = true)
        assertEquals(TvOverlay.MultiView, TvOverlays.map(state))
    }

    @Test
    fun `catchup beats portrait fullscreen`() {
        val state = TvOverlayState(catchupOrTimeshift = true, portraitFullscreen = true, showHome = true)
        assertEquals(TvOverlay.Catchup, TvOverlays.map(state))
    }

    @Test
    fun `home beats split`() {
        val state = TvOverlayState(showHome = true, splitMode = true)
        assertEquals(TvOverlay.Home, TvOverlays.map(state))
    }

    @Test
    fun `split is below home`() {
        assertEquals(TvOverlay.Split, TvOverlays.map(TvOverlayState(splitMode = true)))
    }

    /**
     * 穷举 6 个面板布尔：blocksPanelKeys() 必须与 anyPanelOpen 的或运算一致。
     * 只要这里通过，TV 分支把 anyPanelOpen 换成 tvPanelOpen 就不会改变任何判断。
     */
    @Test
    fun `blocksPanelKeys equals anyPanelOpen for all combinations`() {
        for (mask in 0 until 64) {
            val exitConfirm = mask and 1 != 0
            val stylePicker = mask and 2 != 0
            val menu = mask and 4 != 0
            val sidebar = mask and 8 != 0
            val unified = mask and 16 != 0
            val other = mask and 32 != 0
            val state = TvOverlayState(
                exitConfirmOpen = exitConfirm,
                stylePickerOpen = stylePicker,
                menuPanelOpen = menu,
                sidebarVisible = sidebar,
                unifiedPanelOpen = unified,
                otherPanelOpen = other
            )
            val expected = exitConfirm || stylePicker || menu || sidebar || unified || other
            assertEquals(
                "mask=$mask",
                expected,
                TvOverlays.map(state).blocksPanelKeys()
            )
        }
    }

    @Test
    fun `non panel overlays never block panel keys`() {
        val nonPanel = listOf(
            TvOverlay.None, TvOverlay.Controls, TvOverlay.MultiView, TvOverlay.Catchup,
            TvOverlay.PortraitFullscreen, TvOverlay.Home, TvOverlay.Split, TvOverlay.Playing
        )
        nonPanel.forEach { assertFalse("${it::class.simpleName} must not block", it.blocksPanelKeys()) }
        assertTrue(TvOverlay.Sidebar.blocksPanelKeys())
    }
}
