package com.iptv.scanner.editor.pro.ui.theme

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 玻璃效果五项参数的端点语义：0 = 该项彻底没有，100 = 该项调优上限，
 * 默认值（35/100/100/100/100）下每一项都必须原样返回调优值，观感不变。
 *
 * 只测纯映射逻辑（不碰绘制、不碰 Android API），因此是普通 JVM 单测。
 */
class GlassParamsTest {

    private val eps = 1e-5f

    /** 覆盖各档实际用到的调优 alpha：浅色霜层、暗霜、厚霜层、描边、内阴影 */
    private val tunedAlphas = listOf(0f, 0.10f, 0.14f, 0.24f, 0.40f, 0.90f, 1f)

    @Test
    fun `default params keep every tuned value untouched`() {
        val p = GlassParams()
        // 五个开关在默认值下都是满档
        assertEquals(1f, p.frostScale, eps)
        assertEquals(1f, p.borderScale, eps)
        assertEquals(1f, p.blurScale, eps)
        assertEquals(1f, p.refractionScale, eps)
        assertEquals(1f, p.fadeScale, eps)
        assertEquals(1f, p.borderGain, eps)
        // 调优 alpha 原样返回：默认观感与参数化之前一致
        tunedAlphas.forEach {
            assertEquals(it, p.scaledAlpha(it), eps)
            assertEquals(it, p.scaledFrostAlpha(it), eps)
        }
        // 色偏也不被改动
        assertEquals(1.6f, p.neutralTone(1.6f), eps)
        assertEquals(0.82f, p.neutralTone(0.82f), eps)
        assertTrue(p.isDefault)
    }

    @Test
    fun `opacity zero makes every layer fully opaque`() {
        val p = GlassParams(opacity = 0)
        tunedAlphas.forEach {
            assertEquals(1f, p.scaledAlpha(it), eps)
            assertEquals(1f, p.scaledFrostAlpha(it), eps)
        }
        // 附属层（光泽 / 内阴影 / 兜底色）在低端保持调优原值，不被抬成实心白或黑带
        assertEquals(1f, p.fadeScale, eps)
        assertEquals(1f, p.borderGain, eps)
    }

    @Test
    fun `opacity hundred removes every layer including aid layers and border`() {
        val p = GlassParams(opacity = 100)
        tunedAlphas.forEach {
            assertEquals(0f, p.scaledAlpha(it), eps)
            assertEquals(0f, p.scaledFrostAlpha(it), eps)
        }
        // 顶部光泽、内阴影、采样补光与兜底色、描边全部归零
        assertEquals(0f, p.fadeScale, eps)
        assertEquals(0f, p.borderGain, eps)
        // 染色色偏收回中性：不再给背景加饱和或压暗
        assertEquals(1f, p.neutralTone(1.6f), eps)
        assertEquals(1f, p.neutralTone(0.82f), eps)
    }

    @Test
    fun `opacity mapping is monotonic across the whole range`() {
        var lastAlpha = 2f
        var lastFade = 2f
        for (o in 0..100) {
            val p = GlassParams(opacity = o)
            val a = p.scaledAlpha(0.40f)
            val f = p.fadeScale
            assertTrue("opacity=$o 的 alpha 应单调不增：$a > $lastAlpha", a <= lastAlpha + eps)
            assertTrue("opacity=$o 的淡出系数应单调不增：$f > $lastFade", f <= lastFade + eps)
            assertTrue("alpha 越界：$a", a >= 0f && a <= 1f)
            assertTrue("淡出系数越界：$f", f >= 0f && f <= 1f)
            lastAlpha = a
            lastFade = f
        }
        // 100 时两端都到 0
        assertEquals(0f, lastAlpha, eps)
        assertEquals(0f, lastFade, eps)
    }

    @Test
    fun `frost zero leaves no frost at any opacity`() {
        for (o in 0..100) {
            val p = GlassParams(opacity = o, frost = 0)
            tunedAlphas.forEach {
                assertEquals("opacity=$o 时仍有霜层", 0f, p.scaledFrostAlpha(it), eps)
            }
        }
        // 霜层 100 就是调优上限，不再叠加任何保底
        assertEquals(0.24f, GlassParams(frost = 100).scaledFrostAlpha(0.24f), eps)
    }

    @Test
    fun `border blur and refraction are literal at both ends`() {
        assertEquals(0f, GlassParams(border = 0).borderScale, eps)
        assertEquals(0f, GlassParams(border = 0).borderGain, eps)
        assertEquals(1f, GlassParams(border = 100).borderScale, eps)
        assertEquals(0f, GlassParams(blur = 0).blurScale, eps)
        assertEquals(1f, GlassParams(blur = 100).blurScale, eps)
        assertEquals(0f, GlassParams(refraction = 0).refractionScale, eps)
        assertEquals(1f, GlassParams(refraction = 100).refractionScale, eps)
        // 中间线性
        assertEquals(0.5f, GlassParams(border = 50).borderScale, eps)
        assertEquals(0.5f, GlassParams(blur = 50).blurScale, eps)
        assertEquals(0.5f, GlassParams(refraction = 50).refractionScale, eps)
        assertEquals(0.5f, GlassParams(frost = 50).frostScale, eps)
    }

    @Test
    fun `light and dark sets are independent`() {
        try {
            GlassTuning.set(false, GlassParams())
            GlassTuning.set(true, GlassParams())
            // 只改深色那套：浅色必须原封不动
            GlassTuning.set(true, GlassParams(opacity = 0, border = 0))
            assertEquals(0, GlassTuning.params(true).opacity)
            assertEquals(0, GlassTuning.params(true).border)
            assertEquals(GlassTuning.DEFAULT_OPACITY, GlassTuning.params(false).opacity)
            assertEquals(GlassTuning.DEFAULT_BORDER, GlassTuning.params(false).border)
        } finally {
            GlassTuning.set(false, GlassParams())
            GlassTuning.set(true, GlassParams())
        }
    }
}
