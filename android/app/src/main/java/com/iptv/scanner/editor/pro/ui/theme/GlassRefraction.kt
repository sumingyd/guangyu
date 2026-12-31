package com.iptv.scanner.editor.pro.ui.theme

import android.graphics.RuntimeShader
import android.os.Build
import android.util.Log
import androidx.compose.foundation.layout.Box
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.asComposeRenderEffect
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.clipPath
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.layer.drawLayer
import androidx.compose.ui.graphics.rememberGraphicsLayer
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionOnScreen
import androidx.compose.ui.unit.IntSize
import dev.chrisbanes.haze.HazeState
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * 液态玻璃的「边缘折射」开关。
 *
 * 全局状态而不是 CompositionLocal：玻璃组件分散在大量面板里，其中播放器/首页根布局
 * 由另一条改动线维护，避免为了传值去改根布局的层级。默认开启。
 */
object GlassRefractionSettings {
    var enabled by mutableStateOf(true)
}

/** Canvas 兜底最低 API：需要 GraphicsLayer 录制（API33+ 则在其上再套 AGSL） */
internal fun isGlassLayerFallbackSupported(): Boolean =
    Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q

private const val GLASS_TAG = "GlassRefraction"

/**
 * 玻璃折射底色：把 Haze 采样到的背景录制进一个 GraphicsLayer，
 * 通过 RenderEffect(RuntimeShader) 做「圆角距离场边缘弯折 + RGB 色散 + 饱和/亮度 + 染色」。
 *
 * 折射公式与 Glasswork 一致：
 * - rim = min(40dp, min(w,h)/3.5)
 * - 位移 = rim × 1.1 × clamp(1 - depth/rim, 0, 1)^2.6
 * - 三通道位移倍率 1.15 / 1.0 / 0.85（±15% 色散）
 *
 * 不支持 AGSL 时退化为 Canvas 回流：边缘环带内放大 6% 绘制背景，中间保持原样，
 * 保留「边缘有厚度」的观感，只是没有逐像素色散。
 */
@Composable
internal fun GlassRefractionBackdrop(
    hazeState: HazeState,
    cornerRadiusPx: Float,
    tint: androidx.compose.ui.graphics.Color,
    tintAlpha: Float,
    saturation: Float,
    brightness: Float,
    fallbackSolid: androidx.compose.ui.graphics.Color,
    /** 采样层为空时用的静态厚霜层：不能用死实底，也不能薄到让下层文字透出来 */
    noSampleBrush: androidx.compose.ui.graphics.Brush,
    refractionScale: Float,
    /** 折射边缘宽度系数：0 时 rim 为 0，完全不做位移 */
    rimWidthScale: Float,
    /** RGB 色散比例（±）：0 时三通道用同一个采样偏移 */
    dispersion: Float,
    blurScale: Float,
    /** 整体透明度淡出系数：100 时归零，染色/色偏/兜底色随之收干净 */
    fadeScale: Float,
    modifier: Modifier = Modifier
) {
    val layer = rememberGraphicsLayer()
    val shader = rememberGlassShader()
    var origin by remember { mutableStateOf(Offset.Zero) }
    val density = androidx.compose.ui.platform.LocalDensity.current.density
    // 用数组做一次性日志标记，避免在绘制阶段写 Compose 状态触发重组
    val reported = remember { BooleanArray(1) }

    Box(
        modifier = modifier
            .onGloballyPositioned { origin = it.positionOnScreen() }
            .drawBehind {
                if (!reported[0]) {
                    reported[0] = true
                    val withLayer = hazeState.areas.count { it.contentLayer != null }
                    Log.d(
                        GLASS_TAG,
                        "折射绘制：areas=${hazeState.areas.size} 有内容层=$withLayer 着色器=${shader != null}"
                    )
                }
                val w = size.width.roundToInt().coerceAtLeast(1)
                val h = size.height.roundToInt().coerceAtLeast(1)
                // 没有任何可采样的内容层（空源、SurfaceView 视频层）时，折射无从谈起。
                // 这里绝不能画死实底：玻璃是叠在真实内容之上的，画实底会把下层整块盖住，
                // 表现为「底栏中间完全不透明」。改用厚霜层 + 保持透明，让层次透出来。
                val contentAreas = hazeState.areas.filter { area ->
                    val content = area.contentLayer
                    content != null && !content.isReleased &&
                        content.size.width > 0 && content.size.height > 0
                }
                if (contentAreas.isEmpty()) {
                    drawRect(brush = noSampleBrush)
                    return@drawBehind
                }
                layer.record(this, layoutDirection, IntSize(w, h)) {
                    // 采样层覆盖不到的缝隙用深色兜底，避免出现黑洞；
                    // 整体透明度 100 时它归零，缝隙露出下层内容
                    drawRect(fallbackSolid.copy(alpha = fallbackSolid.alpha * fadeScale))
                    translate(-origin.x, -origin.y) {
                        contentAreas.forEach { area ->
                            val content = area.contentLayer ?: return@forEach
                            translate(area.positionOnScreen.x, area.positionOnScreen.y) {
                                drawLayer(content)
                            }
                        }
                    }
                }

                // RuntimeShader 与 createRuntimeShaderEffect 都是 API 33 才有的：
                // 8.0/9/10/11/12 一律走下面的 Canvas 回流兜底，不能碰这些类。
                if (shader != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    val rim = computeRimPx(size.width, size.height, cornerRadiusPx, density) *
                        rimWidthScale * refractionScale
                    shader.setFloatUniform("uSize", size.width, size.height)
                    shader.setFloatUniform("uRadius", cornerRadiusPx)
                    shader.setFloatUniform("uRim", rim)
                    // RGB 色散：三通道位移倍率 1+d / 1 / 1-d，d 为 0 时三通道完全一致
                    shader.setFloatUniform("uDispersion", dispersion)
                    // 模糊半径滑块：0 时 uBlur 为 0，着色器直接取原像素（不进权重计算，
                    // 避免 sigma=0 时出现 0/0 的 NaN）
                    shader.setFloatUniform("uBlur", max(0f, 2f * density * blurScale))
                    // 饱和/亮度按整体透明度收回中性：透明度 100 时不得改变背景颜色
                    shader.setFloatUniform("uSaturation", 1f + (saturation - 1f) * fadeScale)
                    shader.setFloatUniform("uBrightness", 1f + (brightness - 1f) * fadeScale)
                    shader.setFloatUniform("uTint", tint.red, tint.green, tint.blue)
                    shader.setFloatUniform("uTintAlpha", tintAlpha)
                    layer.renderEffect = android.graphics.RenderEffect
                        .createRuntimeShaderEffect(shader, "uContent")
                        .asComposeRenderEffect()
                    drawLayer(layer)
                } else {
                    // Canvas 回流兜底（API 29~32）：环带内放大，中心保持原样
                    layer.renderEffect = null
                    val rim = computeRimPx(size.width, size.height, cornerRadiusPx, density) *
                        rimWidthScale * refractionScale
                    // 回流没有逐像素弯折，用整体放大近似折射强度：0 时完全不放大
                    val zoom = 1f + 0.06f * refractionScale
                    clipPath(roundedPath(size.width, size.height, cornerRadiusPx)) {
                        scale(zoom, pivot = center) { drawLayer(layer) }
                        // 边缘环带内按 1:1 重绘：rim 为 0 时内圈与外圈重合，不需要再画一遍
                        if (rim > 0.5f) {
                            clipPath(innerPath(size.width, size.height, cornerRadiusPx, rim)) {
                                drawLayer(layer)
                            }
                        }
                    }
                    // 兜底路径自己补染色与压暗
                    drawRect(
                        color = tint.copy(alpha = tintAlpha * 0.85f),
                        size = size
                    )
                }
            }
    )
}

private fun computeRimPx(w: Float, h: Float, radiusPx: Float, density: Float): Float {
    val maxRim = 40f * density
    val limited = min(w, h) / 3.5f
    // 边缘宽度系数在调用方乘在返回值上（0 时整体为 0），这里仍是调优基准值
    return max(1f, min(maxRim, limited)).coerceAtMost(max(1f, min(w, h) / 2f))
}

private fun roundedPath(w: Float, h: Float, radiusPx: Float): Path {
    val p = Path()
    p.addRoundRect(
        androidx.compose.ui.geometry.RoundRect(
            left = 0f,
            top = 0f,
            right = w,
            bottom = h,
            radiusX = radiusPx,
            radiusY = radiusPx
        )
    )
    return p
}

private fun innerPath(w: Float, h: Float, radiusPx: Float, rim: Float): Path {
    val inset = rim.coerceAtMost(min(w, h) / 3f)
    val p = Path()
    p.addRoundRect(
        androidx.compose.ui.geometry.RoundRect(
            left = inset,
            top = inset,
            right = w - inset,
            bottom = h - inset,
            radiusX = (radiusPx - inset).coerceAtLeast(0f),
            radiusY = (radiusPx - inset).coerceAtLeast(0f)
        )
    )
    return p
}

/** 记忆化 AGSL RuntimeShader；编译失败返回 null 走 Canvas 兜底 */
@Composable
private fun rememberGlassShader(): RuntimeShader? {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return null
    return remember {
        runCatching { RuntimeShader(GLASS_AGSL) }
            .onSuccess { Log.d(GLASS_TAG, "AGSL 折射着色器编译成功") }
            .onFailure { Log.w(GLASS_TAG, "AGSL 折射着色器编译失败，回落 Canvas 回流", it) }
            .getOrNull()
    }
}

/**
 * Glasswork 折射板的 AGSL 移植。
 * 采样来自 `uniform shader uContent`（即本 layer 录制进去的背景）。
 */
private const val GLASS_AGSL = """
uniform shader uContent;
uniform float2 uSize;
uniform float uRadius;
uniform float uRim;
uniform float uDispersion;
uniform float uBlur;
uniform float uSaturation;
uniform float uBrightness;
uniform float3 uTint;
uniform float uTintAlpha;

half4 sampleGlass(float2 p) {
    // 模糊半径为 0 时 sigma 也是 0：直接取原像素，完全不模糊（字面语义）。
    // 不能进入下面的权重循环：sigma=0 时 d 恒为 0，w = exp(-0/0) 是 NaN，会把整块染成脏色。
    float sigma = max(uBlur, 0.0);
    if (sigma <= 0.0001) {
        return uContent.eval(p);
    }
    half4 sum = uContent.eval(p);
    float total = 1.0;
    for (int i = 0; i < 8; i++) {
        float d = sigma * 2.2 * sqrt((float(i) + 0.5) / 8.0);
        float a = float(i) * 2.39996;
        float w = exp(-(d * d) / (2.0 * sigma * sigma));
        sum += uContent.eval(p + float2(cos(a), sin(a)) * d) * w;
        total += w;
    }
    return half4(float4(sum) / total);
}

half4 main(float2 coord) {
    float2 hs = uSize * 0.5;
    float2 local = coord - hs;
    float2 q = abs(local) - hs + uRadius;
    float dist = length(max(q, float2(0.0))) + min(max(q.x, q.y), 0.0) - uRadius;
    float depth = max(-dist, 0.0);
    float2 axis = abs(q.x) > abs(q.y) ? float2(1.0, 0.0) : float2(0.0, 1.0);
    float2 nrm = (q.x > 0.0 || q.y > 0.0) ? normalize(max(q, float2(0.0001))) : axis;
    // 折射强度 0 时 uRim 为 0：完全不弯折、不做位移。
    // 同时避开 depth / uRim 的 0/0（面板内部 depth 恒为 0，会算出 NaN 把整块染脏）。
    float bend = 0.0;
    if (uRim > 0.0001) {
        bend = uRim * 1.1 * pow(clamp(1.0 - depth / uRim, 0.0, 1.0), 2.6);
    }
    float2 offset = -sign(local) * nrm * bend;

    half r = sampleGlass(coord + offset * (1.0 + uDispersion)).r;
    half g = sampleGlass(coord + offset).g;
    half b = sampleGlass(coord + offset * (1.0 - uDispersion)).b;

    float3 c = float3(r, g, b);
    float l = dot(c, float3(0.213, 0.715, 0.072));
    c = clamp((l + (c - l) * uSaturation) * uBrightness, 0.0, 1.0);
    c = mix(c, uTint, uTintAlpha);
    return half4(half3(c), 1.0);
}
"""
