package com.iptv.scanner.editor.pro.ui

import org.junit.After
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 页面层登记：竖屏一级底栏的显隐只看它（整页二级页 / 设置推入页 / 面板弹层都会登记）。
 *
 * 底栏显隐与页面转场绑在一起，所以这里把三条不变量固化下来：
 * - 没有页面层时返回 false，底栏正常显示；
 * - 叠层（页面里再开一层）时，关掉上层不能让底栏提前冒出来；
 * - 关多了也不会把层数压成负数，否则一次多余注销会让底栏永久消失。
 */
class HomePageLayerTest {

    @After
    fun tearDown() {
        // 用例之间必须回到干净状态，否则会污染依赖底栏显隐的其它用例
        while (HomePageLayer.isOpen) HomePageLayer.exit()
    }

    @Test
    fun `closed by default`() {
        assertFalse(HomePageLayer.isOpen)
    }

    @Test
    fun `single page layer hides the bar until it is released`() {
        HomePageLayer.enter()
        assertTrue("有页面层压在上面时底栏必须让位", HomePageLayer.isOpen)
        HomePageLayer.exit()
        assertFalse("页面层退出后底栏恢复", HomePageLayer.isOpen)
    }

    @Test
    fun `nested layers keep the bar hidden until the last one closes`() {
        HomePageLayer.enter()
        HomePageLayer.enter()
        assertTrue(HomePageLayer.isOpen)
        HomePageLayer.exit()
        assertTrue("上层页面关掉时下层还在，底栏不能提前冒出来", HomePageLayer.isOpen)
        HomePageLayer.exit()
        assertFalse(HomePageLayer.isOpen)
    }

    @Test
    fun `extra exit never drives depth negative`() {
        HomePageLayer.exit()
        assertFalse(HomePageLayer.isOpen)
        HomePageLayer.enter()
        assertTrue(HomePageLayer.isOpen)
        HomePageLayer.exit()
        HomePageLayer.exit()
        assertFalse("多余的注销不能把计数压成负数，否则底栏会永久消失", HomePageLayer.isOpen)
        // 压成负数后再进一层会变成 false，这里确认恢复正常计数
        HomePageLayer.enter()
        assertTrue(HomePageLayer.isOpen)
    }
}
