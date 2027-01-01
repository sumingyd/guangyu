package com.iptv.scanner.editor.pro.ui.theme

import androidx.compose.runtime.Immutable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue

/**
 * 玻璃材质的一套参数（浅色、深色各存一套），对外只保留五项。
 *
 * 顶部高光、厚度与内圈暗边、衬底遮罩、低清采样分辨率、RGB 色散、染色色值这六项
 * 已经固定回原来的调整值，收进 [GlassTuning] 的常量与绘制层的内部参数里，
 * 不再留「藏着但可改」的入口。
 *
 * 所有 0~100 的连续量都按字面语义取端点：0 = 该层彻底没有，100 = 该层的调优上限。
 *
 * - [opacity]：整体透明度。0 完全不透（alpha 1.0），100 完全透明（alpha 0），
 *   35 是浅色弹窗衬底 0.65 的调优值，因此默认观感不变。它是「整体」层面的主控：
 *   衬底、雾面、顶部高光、采样补光与兜底色都随它一起归零，
 *   描边类（外沿、内高光、外投影）也乘同一个淡出系数，保证 100 时整块玻璃什么都不剩。
 * - [mist]：雾面。原来的「霜层强度」与「染色浓淡」画在同一层像素上（不采样背景时，
 *   染色就是这层霜），合并成一项：0 = 不画雾面（采样路径的染色雾面也一起消失），
 *   100 = 调优雾面 alpha。
 * - [border]：描边强度，0 = 不画任何描边（镜面外沿、顶/底沿回光、内圈暗边、
 *   内侧高光、外投影），[GlassTuning.DEFAULT_BORDER] = 调优的 1dp 描边，
 *   100 = 线宽与 alpha 一起放大到调优值的 [GlassTuning.BORDER_MAX_GAIN] 倍。
 * - [blur]：模糊半径，0 = 完全不模糊（不做低清采样放大、也不进 AGSL 权重计算），
 *   100 = 调优高斯半径（仅 API31+）。
 * - [refraction]：折射强度，0 = 不弯折也不放大（并直接关掉实时折射采样），
 *   100 = 调优边缘弯折（仅 API33+）。
 */
@Immutable
data class GlassParams(
    val opacity: Int = GlassTuning.DEFAULT_OPACITY,
    val mist: Int = GlassTuning.DEFAULT_MIST,
    val border: Int = GlassTuning.DEFAULT_BORDER,
    val blur: Int = GlassTuning.DEFAULT_BLUR,
    val refraction: Int = GlassTuning.DEFAULT_REFRACTION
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
     * 雾面 alpha：整体透明度 × 雾面强度。
     *
     * 静态玻璃的霜层与采样 / 折射路径的染色雾面是同一种观感，合并成「雾面」后
     * 两条路径都读这一个值：0 时两层都不出现，100 时为调优 alpha。
     */
    fun mistAlpha(base: Float): Float =
        (scaledAlpha(base) * mistScale).coerceIn(0f, 1f)

    /**
     * 附属层淡出系数，给那些「本来就该随整体透明度一起消失、但低端不需要被抬满」的层用：
     * 顶部高光、采样补光/压暗、采样兜底色。
     *
     * - 0~35 恒为 1：低端由衬底与雾面负责读到「完全不透」，这些附属层保持调优原值，
     *   不再按 [scaledAlpha] 抬到 1.0（否则高光会变成一块实心白）；
     * - 35~100 线性降到 0：保证整体透明度 100 时它们彻底消失，不与「全透」打架。
     */
    val fadeScale: Float
        get() = if (opacity <= GlassTuning.DEFAULT_OPACITY) 1f else
            ((100 - opacity).toFloat() / (100 - GlassTuning.DEFAULT_OPACITY)).coerceIn(0f, 1f)

    /** 描边增益：描边强度 × 整体透明度淡出，保证 100 时描边也一并消失 */
    val borderGain: Float get() = borderScale * fadeScale

    /** 顶部高光增益：高光强度已固定为调优档，只剩随整体透明度淡出 */
    val glossGain: Float get() = fadeScale

    /** 衬底 scrim 的 alpha：衬底遮罩已固定为调优档，只按整体透明度缩放 */
    fun scrimAlpha(base: Float): Float = scaledAlpha(base)

    /**
     * 浮层（底部弹窗 / 侧栏面板）衬底的 alpha。
     *
     * 浮层衬底的职责是把页面内容挡在弹层文字之外（见 glassPanelScrim），因此这一档允许比
     * 调优基线更实（整体透明度往 0 调），但不允许比基线更薄：透明度往大调时，
     * 衬底会跟着收薄，页面文字直接透上来压在弹层标题与菜单项上，整屏只剩遮罩的一层灰。
     * 装饰性玻璃（卡片、胶囊、底栏）仍按 [scrimAlpha] 字面缩放，只有浮层本体保底。
     */
    fun modalScrimAlpha(base: Float): Float =
        scrimAlpha(base).coerceAtLeast(base.coerceIn(0f, 1f))

    val mistScale: Float get() = mist / 100f
    val borderScale: Float
        get() = gain(border, GlassTuning.DEFAULT_BORDER, GlassTuning.BORDER_MAX_GAIN)

    /**
     * 描边线宽的倍率：与 [borderScale] 同一个升档曲线。
     *
     * 只改 alpha 的描边在 1dp 上几乎看不出强弱（1dp 线本身太细，0.30 与 0.50 的 alpha
     * 在手机上都不显眼），因此线宽跟着强度一起变：0 时为 0、默认 1dp、100 时 1.8dp。
     */
    val borderWidthScale: Float get() = borderScale
    val blurScale: Float get() = blur / 100f
    val refractionScale: Float get() = refraction / 100f

    val isDefault: Boolean
        get() = opacity == GlassTuning.DEFAULT_OPACITY && mist == GlassTuning.DEFAULT_MIST &&
            border == GlassTuning.DEFAULT_BORDER && blur == GlassTuning.DEFAULT_BLUR &&
            refraction == GlassTuning.DEFAULT_REFRACTION

    /**
     * 强度升档曲线：0 → 0，[defaultValue] → 1（调优档，默认画面不变），100 → [maxGain]。
     * 两段各自线性，整体严格单调递增，端点取字面值。
     *
     * 「基数太小」的描边用这条曲线：调优档绝对值本来就很低（1dp 线、0.30 的白），
     * 只按 0~100 线性缩 alpha 时拖到头也看不出变化；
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
     * 各项默认值 = 用户可调的这五项原来的观感，不等于「满档」。
     *
     * 雾面 / 模糊 / 折射的调优档本身就是可见的上限，默认仍是 100；
     * 描边的调优档绝对值太低（1dp 线），100 留给「完全呈现」，默认取中点保持原观感。
     */
    const val DEFAULT_MIST = 100
    const val DEFAULT_BORDER = 50
    const val DEFAULT_BLUR = 100
    const val DEFAULT_REFRACTION = 100

    /** 描边强度 100 相对默认 1dp 调优档的增益：alpha 与线宽一起放大 */
    const val BORDER_MAX_GAIN = 1.8f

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
