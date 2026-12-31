package com.iptv.scanner.editor.pro.ui

import org.junit.After
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 同窗口浮层的层数登记：Activity 的按键/触控路由全靠它判断「现在最上面是不是浮层」。
 *
 * 两边行为都依赖这一个开关，因此这里把三条不变量固化下来：
 * - 只在浮层真正挂在宿主上时才算打开；
 * - 叠层（弹层里再开确认框）关掉上层不能让下层失守；
 * - 关多了也不会把层数压成负数（否则一次多余注销会让按键路由永久错位）。
 */
class OverlayLayerDepthTest {

    @After
    fun tearDown() {
        // 用例之间必须回到干净状态，否则会污染 Activity 路由相关的其它用例
        while (OverlayLayerDepth.isOpen) OverlayLayerDepth.exit()
    }

    @Test
    fun `closed by default`() {
        assertFalse(OverlayLayerDepth.isOpen)
    }

    @Test
    fun `nested layers stay open until the last one closes`() {
        OverlayLayerDepth.enter()
        OverlayLayerDepth.enter()
        assertTrue(OverlayLayerDepth.isOpen)
        OverlayLayerDepth.exit()
        assertTrue("关掉上层浮层时下层仍在，路由不能回到背景", OverlayLayerDepth.isOpen)
        OverlayLayerDepth.exit()
        assertFalse(OverlayLayerDepth.isOpen)
    }

    @Test
    fun `extra exit never drives depth negative`() {
        OverlayLayerDepth.exit()
        OverlayLayerDepth.enter()
        assertTrue(OverlayLayerDepth.isOpen)
        OverlayLayerDepth.exit()
        OverlayLayerDepth.exit()
        assertFalse(OverlayLayerDepth.isOpen)
    }
}
