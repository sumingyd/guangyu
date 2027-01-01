package com.iptv.scanner.editor.pro.ui.theme

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 玻璃效果对外五项参数的端点语义：0 = 该项彻底没有，100 = 完全呈现，
 * 默认值（透明度 35 / 描边 50 / 雾面、模糊、折射 100）下每一项都必须还原改动前的观感。
 *
 * 只测纯映射逻辑（不碰绘制、不碰 Android API），因此是普通 JVM 单测。
 */
class GlassParamsTest {

    private val eps = 1e-5f

    /** 覆盖各档实际用到的调优 alpha：浅色霜层、暗霜、厚霜层、描边、内阴影 */
    private val tunedAlphas = listOf(0f, 0.10f, 0.14f, 0.24f, 0.40f, 0.90f, 1f)

    @Test
    fun `default params are the five tuned values`() {
        val p = GlassParams()
        assertEquals(35, p.opacity)
        assertEquals(100, p.mist)
        assertEquals(50, p.border)
        assertEquals(100, p.blur)
        assertEquals(100, p.refraction)
        assertTrue(p.isDefault)
    }

    @Test
    fun `default params keep every tuned value untouched`() {
        val p = GlassParams()
        // 雾面 / 描边 / 模糊 / 折射在默认值下都是「原有调优档」
        assertEquals(1f, p.mistScale, eps)
        assertEquals(1f, p.borderScale, eps)
        assertEquals(1f, p.blurScale, eps)
        assertEquals(1f, p.refractionScale, eps)
        assertEquals(1f, p.fadeScale, eps)
        assertEquals(1f, p.borderGain, eps)
        // 固定下来的顶部高光与衬底也是调优档，只在整体透明度上淡出
        assertEquals(1f, p.glossGain, eps)
        assertEquals(0.50f, p.scrimAlpha(0.50f), eps)
        // 调优 alpha 原样返回：默认观感与参数化之前一致
        tunedAlphas.forEach {
            assertEquals(it, p.scaledAlpha(it), eps)
            assertEquals(it, p.mistAlpha(it), eps)
        }
    }

    @Test
    fun `opacity zero makes every layer fully opaque`() {
        val p = GlassParams(opacity = 0)
        tunedAlphas.forEach {
            assertEquals(1f, p.scaledAlpha(it), eps)
            assertEquals(1f, p.mistAlpha(it), eps)
        }
        // 附属层（顶部光泽 / 兜底色）在低端保持调优原值，不被抬成实心白
        assertEquals(1f, p.fadeScale, eps)
        assertEquals(1f, p.borderGain, eps)
    }

    @Test
    fun `opacity hundred removes every layer including aid layers and border`() {
        val p = GlassParams(opacity = 100)
        tunedAlphas.forEach {
            assertEquals(0f, p.scaledAlpha(it), eps)
            assertEquals(0f, p.mistAlpha(it), eps)
        }
        // 顶部光泽、采样兜底色、描边全部归零
        assertEquals(0f, p.fadeScale, eps)
        assertEquals(0f, p.borderGain, eps)
        assertEquals(0f, p.glossGain, eps)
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
    fun `mist zero leaves no mist at any opacity`() {
        for (o in 0..100) {
            val p = GlassParams(opacity = o, mist = 0)
            tunedAlphas.forEach {
                assertEquals("opacity=$o 时仍有雾面", 0f, p.mistAlpha(it), eps)
            }
        }
        // 雾面 100 就是调优上限，不再叠加任何保底
        assertEquals(0.24f, GlassParams(mist = 100).mistAlpha(0.24f), eps)
    }

    @Test
    fun `border blur and refraction are literal at both ends`() {
        assertEquals(0f, GlassParams(border = 0).borderScale, eps)
        assertEquals(0f, GlassParams(border = 0).borderGain, eps)
        // 描边：默认 50 = 原有 1dp 细线，100 = 线宽与 alpha 都放大到 1.8 倍
        assertEquals(1f, GlassParams(border = 50).borderScale, eps)
        assertEquals(1f, GlassParams(border = 50).borderWidthScale, eps)
        assertEquals(GlassTuning.BORDER_MAX_GAIN, GlassParams(border = 100).borderScale, eps)
        assertEquals(GlassTuning.BORDER_MAX_GAIN, GlassParams(border = 100).borderWidthScale, eps)
        assertEquals(0f, GlassParams(blur = 0).blurScale, eps)
        assertEquals(1f, GlassParams(blur = 100).blurScale, eps)
        assertEquals(0f, GlassParams(refraction = 0).refractionScale, eps)
        assertEquals(1f, GlassParams(refraction = 100).refractionScale, eps)
        // 中间线性
        assertEquals(0.5f, GlassParams(blur = 50).blurScale, eps)
        assertEquals(0.5f, GlassParams(refraction = 50).refractionScale, eps)
        assertEquals(0.5f, GlassParams(mist = 50).mistScale, eps)
    }

    @Test
    fun `modal scrim keeps the tuned body at any transparency setting`() {
        // 浮层衬底（底部弹窗 / 侧栏面板）：默认参数下原样返回基线
        assertEquals(0.64f, GlassParams().modalScrimAlpha(0.64f), eps)
        assertEquals(0.78f, GlassParams().modalScrimAlpha(0.78f), eps)
        // 整体透明度往大调（更透）时，浮层本体不允许跟着收薄，
        // 否则页面文字透上来压在弹层文字上，整屏只剩遮罩的一层灰
        listOf(45, 60, 80, 100).forEach { o ->
            val p = GlassParams(opacity = o)
            assertEquals("opacity=$o 时浮层本体被收薄", 0.64f, p.modalScrimAlpha(0.64f), eps)
            assertEquals(0.78f, p.modalScrimAlpha(0.78f), eps)
        }
        // 往实了调（整体透明度 0）仍然允许更实，浮层可以比基线更不透
        assertEquals(1f, GlassParams(opacity = 0).modalScrimAlpha(0.64f), eps)
        // 单调：任何档位下浮层都不薄于基线，也不会超过 1
        for (o in 0..100) {
            val a = GlassParams(opacity = o).modalScrimAlpha(0.64f)
            assertTrue("opacity=$o 时浮层低于基线：$a", a >= 0.64f - eps)
            assertTrue("alpha 越界：$a", a <= 1f + eps)
        }
    }

    @Test
    fun `any non default field breaks isDefault`() {
        assertTrue(GlassParams().isDefault)
        assertTrue(!GlassParams(opacity = 36).isDefault)
        assertTrue(!GlassParams(mist = 99).isDefault)
        assertTrue(!GlassParams(border = 99).isDefault)
        assertTrue(!GlassParams(blur = 0).isDefault)
        assertTrue(!GlassParams(refraction = 0).isDefault)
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

    /**
     * 每一项滑块的端点都是字面语义、中间严格单调。
     *
     * 这是用户反馈「挨个从最小拉到最大几乎看不出区别」的回归护栏：
     * - 0 必须真的等于「该项完全没有」（映射值 0，不是被别的系数兜住的小正数）；
     * - 100 必须落在该项定义的满档上（描边比默认档更大，其余等于调优档）；
     * - 任何相邻两档都必须有可测的差异，不能出现「0~35 恒为某值」的平台段。
     */
    @Test
    fun `every strength slider is literal at both ends and strictly monotonic`() {
        val items = listOf(
            SliderCase("雾面", { v -> GlassParams(mist = v) }, { p -> p.mistScale }, 1f),
            SliderCase(
                "描边强度", { v -> GlassParams(border = v) }, { p -> p.borderScale },
                GlassTuning.BORDER_MAX_GAIN
            ),
            SliderCase(
                "描边线宽", { v -> GlassParams(border = v) }, { p -> p.borderWidthScale },
                GlassTuning.BORDER_MAX_GAIN
            ),
            SliderCase("模糊半径", { v -> GlassParams(blur = v) }, { p -> p.blurScale }, 1f),
            SliderCase("折射强度", { v -> GlassParams(refraction = v) }, { p -> p.refractionScale }, 1f)
        )
        items.forEach { item ->
            assertEquals("${item.name} 在 0 时必须完全没有", 0f, item.value(item.build(0)), eps)
            assertEquals("${item.name} 在 100 时必须到满档", item.full, item.value(item.build(100)), eps)
            var last = item.value(item.build(0))
            for (v in 1..100) {
                val cur = item.value(item.build(v))
                assertTrue(
                    "${item.name} 在 $v 处没有继续增强（上一档 $last，本档 $cur）",
                    cur > last + eps
                )
                last = cur
            }
        }
    }

    /** 一项连续滑块：名称、由滑块值构造参数、取映射后的强度、100 时应到的值 */
    private data class SliderCase(
        val name: String,
        val build: (Int) -> GlassParams,
        val value: (GlassParams) -> Float,
        val full: Float
    )
}
