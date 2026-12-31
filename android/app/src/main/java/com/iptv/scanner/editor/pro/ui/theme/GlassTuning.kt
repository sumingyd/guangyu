package com.iptv.scanner.editor.pro.ui.theme

import androidx.compose.runtime.Immutable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue

/**
 * 玻璃材质的一套参数（浅色、深色各存一套）。
 *
 * 五项都按字面语义取端点：0 = 该层彻底没有，100 = 该层的调优上限。
 *
 * - [opacity]：整体透明度。0 完全不透（alpha 1.0），100 完全透明（alpha 0），
 *   35 是浅色弹窗衬底 0.65 的调优值，因此默认观感不变。它是「整体」层面的主控：
 *   衬底、霜层、染色、顶部光泽、内阴影、采样补光与兜底色都随它一起归零，
 *   描边类（外沿、内高光、外投影）也乘同一个淡出系数，保证 100 时整块玻璃什么都不剩。
 * - [frost]：霜层强度，0 = 不画霜层，100 = 调优霜层 alpha。
 * - [border]：描边强度，0 = 不画任何描边（1dp 镜面外沿、顶/底沿回光、内圈暗边、
 *   内侧高光、外投影），100 = 调优描边。
 * - [blur]：模糊半径，0 = 完全不模糊（不做低清采样放大、也不进 AGSL 权重计算），
 *   100 = 调优高斯半径（仅 API31+）。
 * - [refraction]：折射强度，0 = 不弯折也不放大（并直接关掉实时折射采样），
 *   100 = 调优边缘弯折（仅 API33+）。
 */
@Immutable
data class GlassParams(
    val opacity: Int = GlassTuning.DEFAULT_OPACITY,
    val frost: Int = GlassTuning.DEFAULT_FROST,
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

    /** 霜层 alpha：整体透明度 × 霜层强度（霜层 0 时恒为 0，不残留任何霜） */
    fun scaledFrostAlpha(base: Float): Float =
        (scaledAlpha(base) * frostScale).coerceIn(0f, 1f)

    /**
     * 附属层淡出系数，给那些「本来就该随整体透明度一起消失、但低端不需要被抬满」的层用：
     * 顶部光泽、厚度内阴影、采样补光/压暗、采样兜底色、染色色偏。
     *
     * - 0~35 恒为 1：低端由衬底与霜层负责读到「完全不透」，这些附属层保持调优原值，
     *   不再按 [scaledAlpha] 抬到 1.0（否则光泽 / 内阴影会变成一块实心白或黑带）；
     * - 35~100 线性降到 0：保证整体透明度 100 时它们彻底消失，不与「全透」打架。
     */
    val fadeScale: Float
        get() = if (opacity <= GlassTuning.DEFAULT_OPACITY) 1f else
            ((100 - opacity).toFloat() / (100 - GlassTuning.DEFAULT_OPACITY)).coerceIn(0f, 1f)

    /** 染色色偏（饱和 / 亮度）按 [fadeScale] 收回中性 1.0：透明度 100 时不改变背景颜色 */
    fun neutralTone(base: Float): Float = 1f + (base - 1f) * fadeScale

    /** 描边增益：描边强度 × 整体透明度淡出，保证 100 时描边也一并消失 */
    val borderGain: Float get() = borderScale * fadeScale

    val frostScale: Float get() = frost / 100f
    val borderScale: Float get() = border / 100f
    val blurScale: Float get() = blur / 100f
    val refractionScale: Float get() = refraction / 100f

    val isDefault: Boolean
        get() = opacity == GlassTuning.DEFAULT_OPACITY && frost == GlassTuning.DEFAULT_FROST &&
            border == GlassTuning.DEFAULT_BORDER && blur == GlassTuning.DEFAULT_BLUR &&
            refraction == GlassTuning.DEFAULT_REFRACTION
}

/**
 * 玻璃材质的全局参数（浅色 / 深色两套，各自持久化）。
 *
 * 用全局快照状态而不是 CompositionLocal：玻璃组件分散在大量面板里（含播放器根布局），
 * 逐层传值要改几十个调用点；快照状态被 Composable/绘制阶段读到时，改值即触发重组与重绘。
 */
object GlassTuning {
    const val DEFAULT_OPACITY = 35
    const val DEFAULT_FROST = 100
    const val DEFAULT_BORDER = 100
    const val DEFAULT_BLUR = 100
    const val DEFAULT_REFRACTION = 100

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
