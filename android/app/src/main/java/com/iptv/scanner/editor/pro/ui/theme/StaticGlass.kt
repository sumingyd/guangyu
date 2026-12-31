package com.iptv.scanner.editor.pro.ui.theme

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/**
 * 静态玻璃视觉基线（取自音乐播放页）。
 *
 * 统一参数：深色 tint α0.40、顶部 gloss 0.12、1dp 镜面外沿 0.50/0.10/0.22。
 * 纯图层叠加，不做实时采样或模糊，所有设备成本一致；LiquidGlassSurface 的
 * 静态霜层与音乐页共用这里的参数，避免两套玻璃各调各的。
 */
object StaticGlass {
    const val TINT_ALPHA = 0.40f
    const val GLOSS_ALPHA = 0.12f
    const val RIM_TOP = 0.50f
    const val RIM_MID = 0.10f
    const val RIM_BOTTOM = 0.22f

    val tintTop = Color(0xFF1B2231)
    val tintBottom = Color(0xFF090B12)

    /** 深色染色层：上亮下暗，0.40 的透明度让背景仍可辨认 */
    fun tintBrush(tintAlpha: Float = TINT_ALPHA): Brush = Brush.verticalGradient(
        listOf(
            tintTop.copy(alpha = tintAlpha),
            tintBottom.copy(alpha = tintAlpha * 0.95f)
        )
    )

    /** 顶部光泽：只在上沿约一半高度内可见，避免把整块玻璃洗白 */
    fun glossBrush(glossAlpha: Float = GLOSS_ALPHA): Brush = Brush.verticalGradient(
        colorStops = arrayOf(
            0f to Color.White.copy(alpha = glossAlpha),
            0.48f to Color.Transparent,
            1f to Color.Transparent
        )
    )

    /** 镜面外沿：左上受光、中间弱、右下回光 */
    fun rimBrush(alphaScale: Float = 1f): Brush = Brush.linearGradient(
        listOf(
            Color.White.copy(alpha = RIM_TOP * alphaScale),
            Color.White.copy(alpha = RIM_MID * alphaScale),
            Color.White.copy(alpha = RIM_BOTTOM * alphaScale)
        )
    )
}

/**
 * 静态玻璃面板：深色 tint + 顶部 gloss + 1dp 镜面外沿。
 * 音乐播放页与 LiquidGlassSurface 的静态霜层共用这一套材质参数。
 *
 * @param rimAlphaScale 调用点自己的外沿强度折扣（0.50 / 0.85 等），
 *   实际绘制时再乘玻璃设置里的「描边强度」；描边为 0 时整条边框都不画。
 */
@Composable
fun Modifier.staticGlass(
    shape: Shape,
    tintAlpha: Float = StaticGlass.TINT_ALPHA,
    glossAlpha: Float = StaticGlass.GLOSS_ALPHA,
    rimAlphaScale: Float = 1f,
    borderWidth: Dp = 1.dp,
): Modifier {
    val rimGain = rimAlphaScale * GlassTuning.params(isDarkTheme()).borderGain
    return this
        .clip(shape)
        .background(StaticGlass.tintBrush(tintAlpha))
        .background(StaticGlass.glossBrush(glossAlpha))
        .then(
            if (rimGain > 0f) Modifier.border(borderWidth, StaticGlass.rimBrush(rimGain), shape)
            else Modifier
        )
}

/**
 * 玻璃卡片下方的衬底。
 *
 * 深色主题保留原来的半透明压暗，保证视频/文字上的可读性；
 * 浅色主题按折算系数垫一层薄白衬底：完全不垫时玻璃只剩 10%~14% 的白霜，
 * 浅底上几乎看不出材质；垫满又会变成死白实底。
 */
@Composable
fun glassBaseScrim(alpha: Float, base: Color = MaterialTheme.colorScheme.surface): Color {
    // 先按主题折算调优基准，再由该主题那套「整体透明度 × 衬底遮罩强度」映射：
    // 默认 35 时不变、0 完全不透、100 全透；衬底遮罩 0 时完全不铺
    val dark = MaterialTheme.colorScheme.surface.luminance() < 0.5f
    val tuned = if (dark) alpha else alpha * LIGHT_SCRIM_SCALE
    val scaled = GlassTuning.params(dark).scrimAlpha(tuned)
    return if (dark) base.copy(alpha = scaled) else Color.White.copy(alpha = scaled)
}

/**
 * 浮层（底部弹窗/侧栏面板）衬底。
 *
 * 深色沿用原来的压暗衬底；浅色给一层低透明度浅色磨砂，
 * 让弹窗和背后的频道墙拉开层级，但不会变成死白。
 * 调用方必须先把 Modifier 裁成弹窗圆角，否则衬底会画成方角。
 */
@Composable
fun glassPanelScrim(alpha: Float): Color {
    val dark = MaterialTheme.colorScheme.surface.luminance() < 0.5f
    val tuned = if (dark) alpha else alpha * LIGHT_SCRIM_SCALE
    // 与 glassBaseScrim 同一套映射：整体透明度 × 衬底遮罩强度
    val scaled = GlassTuning.params(dark).scrimAlpha(tuned)
    return if (dark) {
        Color(0xFF10131A).copy(alpha = scaled)
    } else {
        // 浅色不能按传入 alpha 直接铺白：调用点普遍写 0.78~0.82（为深色调的），
        // 照搬到浅色就是一块 78% 白的不透明板 —— 用户反馈的「浅色下像实底」正是这里。
        Color.White.copy(alpha = scaled)
    }
}

/**
 * 浅色主题下衬底 alpha 的折算系数。
 *
 * 深色玻璃本身就带 40% 暗霜，浅色霜层只有 10%~14%，所以浅色衬底要按这个系数折算，
 * 才能和深色档的「透光感」对齐：0.78 的深色档位在浅色是 0.61，加上霜层约 0.65，
 * 与深色档（0.45 衬底 + 40% 暗霜 ≈ 0.67）基本一致，背后内容的轮廓能透出来。
 * 手机（API29）没有 RenderEffect 模糊，这是不采样玻璃能达到的最接近观感。
 */
private const val LIGHT_SCRIM_SCALE = 0.82f

