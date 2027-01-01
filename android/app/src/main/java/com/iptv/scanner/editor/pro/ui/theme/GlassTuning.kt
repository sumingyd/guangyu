package com.iptv.scanner.editor.pro.ui.theme

import androidx.compose.runtime.Immutable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue

/**
 * 玻璃材质的一套参数（浅色、深色各存一套）。
 *
 * 所有 0~100 的连续量都按字面语义取端点：0 = 该层彻底没有，100 = 该层的调优上限。
 *
 * - [opacity]：整体透明度。0 完全不透（alpha 1.0），100 完全透明（alpha 0），
 *   35 是浅色弹窗衬底 0.65 的调优值，因此默认观感不变。它是「整体」层面的主控：
 *   衬底、霜层、染色、顶部高光、内阴影、采样补光与兜底色都随它一起归零，
 *   描边类（外沿、内高光、外投影）也乘同一个淡出系数，保证 100 时整块玻璃什么都不剩。
 * - [frost]：霜层强度，0 = 不画霜层（采样路径的染色雾面也一起消失），100 = 调优霜层 alpha。
 * - [gloss]：顶部高光强度，0 = 一条高光都没有，[GlassTuning.DEFAULT_GLOSS] = 调优光泽，
 *   100 = 调优值的 [GlassTuning.GLOSS_MAX_GAIN] 倍（用来让端点差别看得出来）。
 * - [tintStrength]：染色浓淡，0 = 不染色（静态玻璃的霜层也一起消失，见 [scaledFrostAlpha]）。
 * - [border]：描边强度，0 = 不画任何描边（镜面外沿、顶/底沿回光、内圈暗边、
 *   内侧高光、外投影），[GlassTuning.DEFAULT_BORDER] = 调优的 1dp 描边，
 *   100 = 线宽与 alpha 一起放大到调优值的 [GlassTuning.BORDER_MAX_GAIN] 倍。
 * - [depth]：厚度与内圈暗边强度，0 = 顶/底内阴影暗带与内圈暗边都不画（默认，与改动前一致），
 *   100 = 暗带高度与 alpha 都取调优上限。
 * - [blur]：模糊半径，0 = 完全不模糊（不做低清采样放大、也不进 AGSL 权重计算），
 *   100 = 调优高斯半径（仅 API31+）。
 * - [refraction]：折射强度，0 = 不弯折也不放大（并直接关掉实时折射采样），
 *   100 = 调优边缘弯折（仅 API33+）。
 * - [rimWidth]：折射边缘宽度（弯折环带的基准宽度），0 = 环带宽度为 0，等同于不做位移。
 * - [scrim]：衬底遮罩强度，0 = 完全不铺 scrim。
 * - [sampledTier] / [dispersion] / [tintTone]：档位项，见 [GlassTuning] 里的常量与解析函数。
 */
@Immutable
data class GlassParams(
    val opacity: Int = GlassTuning.DEFAULT_OPACITY,
    val frost: Int = GlassTuning.DEFAULT_FROST,
    val gloss: Int = GlassTuning.DEFAULT_GLOSS,
    val tintStrength: Int = GlassTuning.DEFAULT_TINT,
    val border: Int = GlassTuning.DEFAULT_BORDER,
    val depth: Int = GlassTuning.DEFAULT_DEPTH,
    val blur: Int = GlassTuning.DEFAULT_BLUR,
    val refraction: Int = GlassTuning.DEFAULT_REFRACTION,
    val rimWidth: Int = GlassTuning.DEFAULT_RIM_WIDTH,
    val scrim: Int = GlassTuning.DEFAULT_SCRIM,
    val sampledTier: Int = GlassTuning.DEFAULT_SAMPLE_TIER,
    val dispersion: Int = GlassTuning.DEFAULT_DISPERSION,
    val tintTone: Int = GlassTuning.DEFAULT_TINT_TONE
) {
    /**
     * 把某个调优基准 alpha 映射到当前整体透明度：
     * - 默认 35 时返回原值，观感不变；
     * - 0 时返回 1.0（完全不透），100 时返回 0（全透）；
     * - 0→35 与 35→100 两段各自线性，整体单调。
     */
    fun scaledAlpha(base: Float): Float {
        val a = base.coerceIn(0f, 1f)
        val d = GlassTuning.DEFAULT_OPACITY.toFloat()
        return if (opacity <= GlassTuning.DEFAULT_OPACITY) {
            val t = opacity / d
            a + (1f - a) * (1f - t)
        } else {
            val t = (opacity - d) / (100f - d)
            (a * (1f - t)).coerceAtLeast(0f)
        }
    }

    /**
     * 静态玻璃霜层 alpha：整体透明度 × 霜层强度 × 染色浓淡。
     *
     * 霜层与染色在静态玻璃上是同一层像素（不采样背景时，染色就是这层霜），
     * 因此任一滑块为 0 这层都不出现；采样路径的染色另由 [tintAlphaScaled] 负责。
     */
    fun scaledFrostAlpha(base: Float): Float =
        (scaledAlpha(base) * frostScale * tintScale).coerceIn(0f, 1f)

    /**
     * 附属层淡出系数，给那些「本来就该随整体透明度一起消失、但低端不需要被抬满」的层用：
     * 顶部高光、厚度内阴影、采样补光/压暗、采样兜底色、染色色偏。
     *
     * - 0~35 恒为 1：低端由衬底与霜层负责读到「完全不透」，这些附属层保持调优原值，
     *   不再按 [scaledAlpha] 抬到 1.0（否则高光 / 内阴影会变成一块实心白或黑带）；
     * - 35~100 线性降到 0：保证整体透明度 100 时它们彻底消失，不与「全透」打架。
     */
    val fadeScale: Float
        get() = if (opacity <= GlassTuning.DEFAULT_OPACITY) 1f else
            ((100 - opacity).toFloat() / (100 - GlassTuning.DEFAULT_OPACITY)).coerceIn(0f, 1f)

    /** 染色色偏（饱和 / 亮度）按 [fadeScale] 收回中性 1.0：透明度 100 时不改变背景颜色 */
    fun neutralTone(base: Float): Float = 1f + (base - 1f) * fadeScale

    /** 描边增益：描边强度 × 整体透明度淡出，保证 100 时描边也一并消失 */
    val borderGain: Float get() = borderScale * fadeScale

    /** 顶部高光增益：高光强度 × 整体透明度淡出，0 时一条高光都没有 */
    val glossGain: Float get() = glossScale * fadeScale

    /** 衬底 scrim 的 alpha：整体透明度 × 衬底遮罩强度，0 时完全不铺 */
    fun scrimAlpha(base: Float): Float = (scaledAlpha(base) * scrimScale).coerceIn(0f, 1f)

    /**
     * 浮层（底部弹窗 / 侧栏面板）衬底的 alpha。
     *
     * 浮层衬底的职责是把页面内容挡在弹层文字之外（见 glassPanelScrim），因此这一档允许比
     * 调优基线更实（整体透明度往 0 调），但不允许比基线更薄：透明度 / 衬底遮罩往大调时，
     * 衬底会跟着收薄，页面文字直接透上来压在弹层标题与菜单项上，整屏只剩遮罩的一层灰。
     * 装饰性玻璃（卡片、胶囊、底栏）仍按 [scrimAlpha] 字面缩放，只有浮层本体保底。
     */
    fun modalScrimAlpha(base: Float): Float =
        scrimAlpha(base).coerceAtLeast(base.coerceIn(0f, 1f))

    /** 采样/折射路径的染色 alpha：整体透明度 × 染色浓淡 × 霜层强度（采样路径的染色就是那层雾面） */
    fun tintAlphaScaled(base: Float): Float =
        (scaledAlpha(base) * tintScale * frostScale).coerceIn(0f, 1f)

    val frostScale: Float get() = frost / 100f
    val glossScale: Float
        get() = gain(gloss, GlassTuning.DEFAULT_GLOSS, GlassTuning.GLOSS_MAX_GAIN)
    val tintScale: Float get() = tintStrength / 100f
    val borderScale: Float
        get() = gain(border, GlassTuning.DEFAULT_BORDER, GlassTuning.BORDER_MAX_GAIN)

    /**
     * 描边线宽的倍率：与 [borderScale] 同一个升档曲线。
     *
     * 只改 alpha 的描边在 1dp 上几乎看不出强弱（1dp 线本身太细，0.30 与 0.50 的 alpha
     * 在手机上都不显眼），因此线宽跟着强度一起变：0 时为 0、默认 1dp、100 时 1.8dp。
     */
    val borderWidthScale: Float get() = borderScale
    val depthScale: Float get() = depth / 100f
    val blurScale: Float get() = blur / 100f
    val refractionScale: Float get() = refraction / 100f
    val rimWidthScale: Float get() = rimWidth / 100f
    val scrimScale: Float get() = scrim / 100f

    /** 低清采样最长边（px），由 [sampledTier] 解析 */
    val sampledMaxEdge: Float get() = GlassTuning.sampledMaxEdge(sampledTier)

    /** RGB 色散比例（±），由 [dispersion] 解析；0 表示不做通道偏移 */
    val dispersionAmount: Float get() = GlassTuning.dispersionAmount(dispersion)

    val isDefault: Boolean
        get() = opacity == GlassTuning.DEFAULT_OPACITY && frost == GlassTuning.DEFAULT_FROST &&
            gloss == GlassTuning.DEFAULT_GLOSS && tintStrength == GlassTuning.DEFAULT_TINT &&
            border == GlassTuning.DEFAULT_BORDER && depth == GlassTuning.DEFAULT_DEPTH &&
            blur == GlassTuning.DEFAULT_BLUR && refraction == GlassTuning.DEFAULT_REFRACTION &&
            rimWidth == GlassTuning.DEFAULT_RIM_WIDTH && scrim == GlassTuning.DEFAULT_SCRIM &&
            sampledTier == GlassTuning.DEFAULT_SAMPLE_TIER &&
            dispersion == GlassTuning.DEFAULT_DISPERSION &&
            tintTone == GlassTuning.DEFAULT_TINT_TONE

    /**
     * 强度升档曲线：0 → 0，[defaultValue] → 1（调优档，默认画面不变），100 → [maxGain]。
     * 两段各自线性，整体严格单调递增，端点取字面值。
     *
     * 「基数太小」的几项（描边、高光）用这条曲线：它们的调优档绝对值本来就很低
     * （1dp 线、0.10~0.12 的白），只按 0~100 线性缩 alpha 时拖到头也看不出变化；
     * 把 100 定义成调优档的若干倍，才能真正做到「100 = 完全呈现」。
     */
    private fun gain(value: Int, defaultValue: Int, maxGain: Float): Float {
        val v = value.coerceIn(0, 100)
        return when {
            v <= 0 -> 0f
            v <= defaultValue -> v.toFloat() / defaultValue
            else -> 1f + (maxGain - 1f) * (v - defaultValue).toFloat() / (100 - defaultValue)
        }
    }
}

/**
 * 玻璃材质的全局参数（浅色 / 深色两套，各自持久化）。
 *
 * 用全局快照状态而不是 CompositionLocal：玻璃组件分散在大量面板里（含播放器根布局），
 * 逐层传值要改几十个调用点；快照状态被 Composable/绘制阶段读到时，改值即触发重组与重绘。
 */
object GlassTuning {
    const val DEFAULT_OPACITY = 35

    /**
     * 各项默认值 = 改动前的观感，不等于「满档」。
     *
     * 霜层 / 染色 / 模糊 / 折射 / 边缘宽度 / 衬底这几项的调优档本身就是可见的上限，
     * 默认仍是 100；描边与高光的调优档绝对值太低（1dp 线、0.10~0.12 的白），
     * 100 留给「完全呈现」，默认取中点保持原观感；厚度层在改动前对所有普通玻璃都是
     * 不画的（材质里的内阴影 alpha 为 0），因此默认 0，100 才画出厚度。
     */
    const val DEFAULT_FROST = 100
    const val DEFAULT_GLOSS = 50
    const val DEFAULT_TINT = 100
    const val DEFAULT_BORDER = 50
    const val DEFAULT_DEPTH = 0
    const val DEFAULT_BLUR = 100
    const val DEFAULT_REFRACTION = 100
    const val DEFAULT_RIM_WIDTH = 100
    const val DEFAULT_SCRIM = 100

    /** 描边强度 100 相对默认 1dp 调优档的增益：alpha 与线宽一起放大 */
    const val BORDER_MAX_GAIN = 1.8f

    /** 顶部高光 100 相对调优档的增益：0.12 的白在上沿拖到 0.24，端点才分得出来 */
    const val GLOSS_MAX_GAIN = 2.0f

    // -----------------------------------------------------------------
    // 档位项：低清采样分辨率 / RGB 色散 / 染色色值
    // -----------------------------------------------------------------

    const val SAMPLE_TIER_LOW = 0
    const val SAMPLE_TIER_MEDIUM = 1
    const val SAMPLE_TIER_HIGH = 2
    const val DEFAULT_SAMPLE_TIER = SAMPLE_TIER_MEDIUM

    /**
     * 低清采样最长边（px）。
     *
     * 中档 384 是改动前的基准（与 MarcoMovie 的 384px 烘焙档一致），保证默认观感不变。
     * 采样开销按边长平方增长：低 256 约等于中档的 0.44 倍像素量，
     * 高 512 约等于中档的 1.78 倍。低档适合跑在低端电视/大面板上的卡顿场景，
     * 高档只在手机这类小屏上值得开（大面板上倍率仍会被 384/最长边 与 0.28 上限压住）。
     */
    fun sampledMaxEdge(tier: Int): Float = when (tier) {
        SAMPLE_TIER_LOW -> 256f
        SAMPLE_TIER_HIGH -> 512f
        else -> 384f
    }

    const val DISPERSION_OFF = 0
    const val DISPERSION_WEAK = 1
    const val DISPERSION_STANDARD = 2
    const val DISPERSION_STRONG = 3
    const val DEFAULT_DISPERSION = DISPERSION_STANDARD

    /**
     * RGB 色散比例（三通道位移倍率为 1+d / 1 / 1-d）。
     * 标准档 ±15% 是改动前的写死值（1.15 / 1.0 / 0.85），保证默认观感不变。
     */
    fun dispersionAmount(tier: Int): Float = when (tier) {
        DISPERSION_OFF -> 0f
        DISPERSION_WEAK -> 0.08f
        DISPERSION_STRONG -> 0.30f
        else -> 0.15f
    }

    /** 染色色值档：0 跟随材质自带的染色基色，其余为固定预设色 */
    const val TINT_TONE_MATERIAL = 0
    const val TINT_TONE_WHITE = 1
    const val TINT_TONE_SLATE = 2
    const val TINT_TONE_INK = 3
    const val DEFAULT_TINT_TONE = TINT_TONE_MATERIAL

    var light by mutableStateOf(GlassParams())
        private set
    var dark by mutableStateOf(GlassParams())
        private set

    fun params(darkTheme: Boolean): GlassParams = if (darkTheme) dark else light

    fun update(darkTheme: Boolean, transform: (GlassParams) -> GlassParams) {
        if (darkTheme) dark = transform(dark) else light = transform(light)
    }

    fun set(darkTheme: Boolean, params: GlassParams) {
        if (darkTheme) dark = params else light = params
    }

    /** 只还原当前主题这一套；全部恢复由调用方另行二次确认 */
    fun reset(darkTheme: Boolean) {
        if (darkTheme) dark = GlassParams() else light = GlassParams()
    }
}
