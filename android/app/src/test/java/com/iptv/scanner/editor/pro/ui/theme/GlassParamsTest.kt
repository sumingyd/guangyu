package com.iptv.scanner.editor.pro.ui.theme

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 玻璃效果各参数的端点语义：0 = 该项彻底没有，100 = 完全呈现，
 * 默认值（透明度 35 / 高光与描边 50 / 厚度 0 / 其余 100）下每一项都必须还原改动前的观感。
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
        // 霜层 / 描边 / 模糊 / 折射在默认值下都是「原有调优档」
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
        assertEquals(0.5f, GlassParams(frost = 50).frostScale, eps)
    }

    @Test
    fun `second batch defaults keep the tuned look untouched`() {
        val p = GlassParams()
        // 新增的五项连续量：高光 / 描边默认取中点（= 改动前的调优档），厚度默认 0（改动前不画）
        assertEquals(1f, p.scrimScale, eps)
        assertEquals(1f, p.glossScale, eps)
        assertEquals(0f, p.depthScale, eps)
        assertEquals(1f, p.rimWidthScale, eps)
        assertEquals(1f, p.tintScale, eps)
        assertEquals(1f, p.glossGain, eps)
        // 衬底与染色在默认下原样返回
        tunedAlphas.forEach {
            assertEquals(it, p.scrimAlpha(it), eps)
            assertEquals(it, p.tintAlphaScaled(it), eps)
        }
        // 三个档位的默认值就是改动前写死的那一档
        assertEquals(384f, p.sampledMaxEdge, eps)
        assertEquals(0.15f, p.dispersionAmount, eps)
        assertEquals(GlassTuning.TINT_TONE_MATERIAL, p.tintTone)
        for (base in listOf(1.3f, 1.6f, 0.82f)) {
            assertEquals(base, p.neutralTone(base), eps)
        }
    }

    @Test
    fun `second batch zero means the layer is gone`() {
        val p = GlassParams(scrim = 0, gloss = 0, depth = 0, rimWidth = 0, tintStrength = 0)
        assertEquals(0f, p.scrimScale, eps)
        assertEquals(0f, p.glossGain, eps)
        assertEquals(0f, p.depthScale, eps)
        assertEquals(0f, p.rimWidthScale, eps)
        assertEquals(0f, p.tintScale, eps)
        // 衬底不再铺、染色层不再出现（静态玻璃的霜层也一起消失）
        tunedAlphas.forEach {
            assertEquals(0f, p.scrimAlpha(it), eps)
            assertEquals(0f, p.tintAlphaScaled(it), eps)
            assertEquals(0f, p.scaledFrostAlpha(it), eps)
        }
    }

    @Test
    fun `tier values are literal at both ends`() {
        // 低清采样：低 256 / 中 384（默认）/ 高 512
        assertEquals(256f, GlassParams(sampledTier = GlassTuning.SAMPLE_TIER_LOW).sampledMaxEdge, eps)
        assertEquals(384f, GlassParams(sampledTier = GlassTuning.SAMPLE_TIER_MEDIUM).sampledMaxEdge, eps)
        assertEquals(512f, GlassParams(sampledTier = GlassTuning.SAMPLE_TIER_HIGH).sampledMaxEdge, eps)
        // RGB 色散：关 = 0（三通道同一个偏移），标准 = ±15%（改动前的写死值）
        assertEquals(0f, GlassParams(dispersion = GlassTuning.DISPERSION_OFF).dispersionAmount, eps)
        assertEquals(0.08f, GlassParams(dispersion = GlassTuning.DISPERSION_WEAK).dispersionAmount, eps)
        assertEquals(0.15f, GlassParams(dispersion = GlassTuning.DISPERSION_STANDARD).dispersionAmount, eps)
        assertEquals(0.30f, GlassParams(dispersion = GlassTuning.DISPERSION_STRONG).dispersionAmount, eps)
    }

    @Test
    fun `modal scrim keeps the tuned body at any transparency setting`() {
        // 浮层衬底（底部弹窗 / 侧栏面板）：默认参数下原样返回基线
        assertEquals(0.64f, GlassParams().modalScrimAlpha(0.64f), eps)
        assertEquals(0.78f, GlassParams().modalScrimAlpha(0.78f), eps)
        // 整体透明度 / 衬底遮罩往大调（更透）时，浮层本体不允许跟着收薄，
        // 否则页面文字透上来压在弹层文字上，整屏只剩遮罩的一层灰
        val thinning = listOf(
            GlassParams(opacity = 45), GlassParams(opacity = 60), GlassParams(opacity = 80),
            GlassParams(opacity = 100), GlassParams(scrim = 0), GlassParams(scrim = 40),
            GlassParams(opacity = 100, scrim = 0)
        )
        thinning.forEach { p ->
            assertEquals("opacity=${p.opacity} scrim=${p.scrim} 时浮层本体被收薄", 0.64f, p.modalScrimAlpha(0.64f), eps)
            assertEquals(0.78f, p.modalScrimAlpha(0.78f), eps)
        }
        // 往实了调（整体透明度 0）仍然允许更实，浮层可以比基线更不透
        assertEquals(1f, GlassParams(opacity = 0).modalScrimAlpha(0.64f), eps)
        // 单调：任何档位下浮层都不薄于基线，也不会超过 1
        for (o in 0..100) {
            for (s in 0..100 step 10) {
                val a = GlassParams(opacity = o, scrim = s).modalScrimAlpha(0.64f)
                assertTrue("opacity=$o scrim=$s 时浮层低于基线：$a", a >= 0.64f - eps)
                assertTrue("alpha 越界：$a", a <= 1f + eps)
            }
        }
    }

    @Test
    fun `any non default field breaks isDefault`() {
        assertTrue(GlassParams().isDefault)
        assertTrue(!GlassParams(scrim = 99).isDefault)
        assertTrue(!GlassParams(gloss = 99).isDefault)
        assertTrue(!GlassParams(depth = 99).isDefault)
        assertTrue(!GlassParams(rimWidth = 99).isDefault)
        assertTrue(!GlassParams(tintStrength = 99).isDefault)
        assertTrue(!GlassParams(sampledTier = GlassTuning.SAMPLE_TIER_HIGH).isDefault)
        assertTrue(!GlassParams(dispersion = GlassTuning.DISPERSION_OFF).isDefault)
        assertTrue(!GlassParams(tintTone = GlassTuning.TINT_TONE_INK).isDefault)
    }

    @Test
    fun `light and dark sets are independent`() {        try {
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
     * 每一项连续量的端点都是字面语义、中间严格单调。
     *
     * 这是用户反馈「挨个从最小拉到最大几乎看不出区别」的回归护栏：
     * - 0 必须真的等于「该项完全没有」（映射值 0，不是被别的系数兜住的小正数）；
     * - 100 必须落在该项定义的满档上（描边 / 高光比默认档更大，其余等于调优档）；
     * - 任何相邻两档都必须有可测的差异，不能出现「0~35 恒为某值」的平台段。
     */
    @Test
    fun `every strength slider is literal at both ends and strictly monotonic`() {
        val items = listOf(
            SliderCase("霜层强度", { v -> GlassParams(frost = v) }, { p -> p.frostScale }, 1f),
            SliderCase(
                "顶部高光强度", { v -> GlassParams(gloss = v) }, { p -> p.glossScale },
                GlassTuning.GLOSS_MAX_GAIN
            ),
            SliderCase("染色浓淡", { v -> GlassParams(tintStrength = v) }, { p -> p.tintScale }, 1f),
            SliderCase(
                "描边强度", { v -> GlassParams(border = v) }, { p -> p.borderScale },
                GlassTuning.BORDER_MAX_GAIN
            ),
            SliderCase(
                "描边线宽", { v -> GlassParams(border = v) }, { p -> p.borderWidthScale },
                GlassTuning.BORDER_MAX_GAIN
            ),
            SliderCase("厚度与内圈暗边", { v -> GlassParams(depth = v) }, { p -> p.depthScale }, 1f),
            SliderCase("模糊半径", { v -> GlassParams(blur = v) }, { p -> p.blurScale }, 1f),
            SliderCase("折射强度", { v -> GlassParams(refraction = v) }, { p -> p.refractionScale }, 1f),
            SliderCase("折射边缘宽度", { v -> GlassParams(rimWidth = v) }, { p -> p.rimWidthScale }, 1f),
            SliderCase("衬底遮罩强度", { v -> GlassParams(scrim = v) }, { p -> p.scrimScale }, 1f)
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

    /**
     * 采样 / 折射路径的雾面（染色层）也受「霜层强度」控制。
     *
     * 改动前这两条路径根本不画霜层，手机上霜层滑块的 0~100 完全无效。
     */
    @Test
    fun `frost zero removes the sampled mist as well`() {
        for (o in 0..100) {
            val p = GlassParams(opacity = o, frost = 0)
            tunedAlphas.forEach {
                assertEquals("opacity=$o 时采样路径仍留下雾面", 0f, p.tintAlphaScaled(it), eps)
            }
        }
        // 默认（霜层 100）下采样路径的染色仍是调优值，观感不变
        tunedAlphas.forEach {
            assertEquals(it, GlassParams().tintAlphaScaled(it), eps)
        }
        // 单调：霜层越大雾面越浓
        var last = -1f
        for (f in 0..100) {
            val a = GlassParams(frost = f).tintAlphaScaled(0.40f)
            assertTrue("frost=$f 时雾面没有变浓：$a <= $last", a > last)
            last = a
        }
    }

    /**
     * 厚度层默认不画：这与改动前的普通玻璃一致（材质里的内阴影 alpha 原本就是 0），
     * 因此「默认画面不变」和「滑块 100 才出现厚度」可以同时成立。
     */
    @Test
    fun `depth defaults to nothing and reaches full thickness at hundred`() {
        assertEquals(0f, GlassParams().depthScale, eps)
        assertEquals(0f, GlassParams(depth = 0).depthScale, eps)
        assertEquals(1f, GlassParams(depth = 100).depthScale, eps)
        assertEquals(0.5f, GlassParams(depth = 50).depthScale, eps)
    }

    /** 一项连续滑块：名称、由滑块值构造参数、取映射后的强度、100 时应到的值 */
    private data class SliderCase(
        val name: String,
        val build: (Int) -> GlassParams,
        val value: (GlassParams) -> Float,
        val full: Float
    )
}
