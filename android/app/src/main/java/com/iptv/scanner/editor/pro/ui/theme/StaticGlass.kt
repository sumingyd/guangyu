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
 */
fun Modifier.staticGlass(
    shape: Shape,
    tintAlpha: Float = StaticGlass.TINT_ALPHA,
    glossAlpha: Float = StaticGlass.GLOSS_ALPHA,
    rimAlphaScale: Float = 1f,
    borderWidth: Dp = 1.dp,
): Modifier = this
    .clip(shape)
    .background(StaticGlass.tintBrush(tintAlpha))
    .background(StaticGlass.glossBrush(glossAlpha))
    .border(borderWidth, StaticGlass.rimBrush(rimAlphaScale), shape)

/**
 * 玻璃卡片下方的衬底。
 *
 * 深色主题保留原来的半透明压暗，保证视频/文字上的可读性；
 * 浅色主题不再垫 surface 白底，交给玻璃自身的浅色 tint 与细描边，
 * 让页面背景透出来。
 */
@Composable
fun glassBaseScrim(alpha: Float, base: Color = MaterialTheme.colorScheme.surface): Color =
    if (MaterialTheme.colorScheme.surface.luminance() < 0.5f) base.copy(alpha = alpha)
    else Color.Transparent

/**
 * 浮层（底部弹窗/侧栏面板）衬底。
 *
 * 深色沿用原来的压暗衬底；浅色给一层低透明度浅色磨砂，
 * 让弹窗和背后的频道墙拉开层级，但不会变成死白。
 * 调用方必须先把 Modifier 裁成弹窗圆角，否则衬底会画成方角。
 */
@Composable
fun glassPanelScrim(alpha: Float): Color =
    if (MaterialTheme.colorScheme.surface.luminance() < 0.5f) {
        Color(0xFF10131A).copy(alpha = alpha)
    } else {
        Color.White.copy(alpha = alpha)
    }

/** 底栏 TAB 的衬底：只压平背后滚动的频道卡，不做成实底 */
@Composable
fun glassBarScrim(): Color =
    if (MaterialTheme.colorScheme.surface.luminance() < 0.5f) {
        Color(0xFF10131A).copy(alpha = 0.38f)
    } else {
        Color.White.copy(alpha = 0.34f)
    }
