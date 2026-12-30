package com.iptv.scanner.editor.pro.ui.theme

import androidx.compose.runtime.Immutable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue

/**
 * 玻璃材质的一套参数（浅色、深色各存一套）。
 *
 * 取值语义（全部 0~100 整数）：
 * - [opacity]：整体透明度。字面含义：0 完全不透（alpha 1.0），100 完全透明（alpha 0），
 *   默认 35 对应浅色弹窗衬底 0.65 的调优值，不调的人观感不变；
 * - [frost]：霜层强度，100 = 调优霜层 alpha；
 * - [border]：描边强度，100 = 调优 1dp 镜面外沿与内高光；
 * - [blur]：模糊半径，100 = 调优高斯半径（仅 API31+）；
 * - [refraction]：折射强度，100 = 调优边缘弯折，0 关闭实时折射（仅 API33+）。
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
     * - 0→35 与 35→100 两段各自线性。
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

    /** 霜层 alpha：整体透明度 × 霜层强度 */
    fun scaledFrostAlpha(base: Float): Float =
        (scaledAlpha(base) * frostScale).coerceIn(0f, 1f)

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
