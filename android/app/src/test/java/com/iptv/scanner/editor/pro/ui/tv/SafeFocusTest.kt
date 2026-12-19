package com.iptv.scanner.editor.pro.ui.tv

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * 焦点兜底判据：必须区分"焦点树真空"和"边缘无候选"。
 *
 * 两者混为一谈时，用户在面板/网格边缘按方向键会被强行拉回视频区 ——
 * "切着切着焦点消失"的根源。
 */
class SafeFocusTest {

    @Test
    fun `empty focus tree with dpad resets to primary`() {
        val action = FocusRecovery.decide(
            FocusRecoveryInput(treeHasFocus = false, directionalOrConfirm = true)
        )
        assertEquals(FocusRecoveryAction.RESET_TO_PRIMARY, action)
    }

    @Test
    fun `edge without candidate keeps focus`() {
        val action = FocusRecovery.decide(
            FocusRecoveryInput(treeHasFocus = true, directionalOrConfirm = true)
        )
        assertEquals(FocusRecoveryAction.KEEP_FOCUS, action)
    }

    @Test
    fun `non directional key never resets focus`() {
        val action = FocusRecovery.decide(
            FocusRecoveryInput(treeHasFocus = false, directionalOrConfirm = false)
        )
        assertEquals(FocusRecoveryAction.KEEP_FOCUS, action)
    }

    @Test
    fun `non directional key keeps focus even when tree alive`() {
        val action = FocusRecovery.decide(
            FocusRecoveryInput(treeHasFocus = true, directionalOrConfirm = false)
        )
        assertEquals(FocusRecoveryAction.KEEP_FOCUS, action)
    }

    @Test
    fun `only the empty tree combination resets`() {
        val resets = mutableListOf<Pair<Boolean, Boolean>>()
        for (directional in listOf(false, true)) {
            for (hasFocus in listOf(false, true)) {
                if (FocusRecovery.decide(FocusRecoveryInput(hasFocus, directional)) ==
                    FocusRecoveryAction.RESET_TO_PRIMARY
                ) {
                    resets += hasFocus to directional
                }
            }
        }
        assertEquals(listOf(false to true), resets)
    }
}
