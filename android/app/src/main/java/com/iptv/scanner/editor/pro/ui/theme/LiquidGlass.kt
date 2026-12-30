package com.iptv.scanner.editor.pro.ui.theme

import android.os.Build
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.ClipOp
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.asComposeRenderEffect
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipPath
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.layer.drawLayer
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.rememberGraphicsLayer
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionOnScreen
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import com.iptv.scanner.editor.pro.ui.tvPalette
import dev.chrisbanes.haze.HazeState
import dev.chrisbanes.haze.hazeSource
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * 液态玻璃材质（对标 Glasswork / MarcoMovie）。
 *
 * 材质分层（自下而上）：
 * 1. backdrop：API33+ 且折射开关打开时走 AGSL 折射；API31~32 走低清采样；
 *    其余情况（开关关闭、API30 及以下、Dialog、视频覆盖层）走静态玻璃
 * 2. 染色：与音乐播放页统一，深色 tint α0.40
 * 3. 顶部光泽：gloss 0.12，避免把玻璃洗成奶白
 * 4. 边缘：1dp 镜面外沿 0.50 / 0.10 / 0.22
 *
 * 关键取舍：
 * - 静态玻璃是默认形态，只在 API33+ 且用户开启折射时才做实时采样。
 * - 深色主题是压暗而非提亮；白色叠层会把暗底抬成灰塑料。
 * - 不做自绘噪点与环境彩色光斑：前者像塑料，后者与真实背景无关。
 *
 * 平台限制：
 * - Dialog 是独立窗口（RenderNode 隔离），强制静态玻璃（staticGlass = true）
 * - SurfaceView 视频无法被采样，视频上方走静态暗玻璃
 */

/** 背景层 HazeState：由播放器/主页根布局 provide，玻璃面板读取后对背景取景模糊 */
val LocalHazeState = compositionLocalOf<HazeState?> { null }

/**
 * 「画布模式」：玻璃卡直接浮在带环境光斑的页面画布上（竖屏 5 个 tab 内容区）。
 * true 时玻璃染色略轻，让画布光斑透出更多。
 */
val LocalGlassOnCanvas = compositionLocalOf { false }

/**
 * 是否可渲染玻璃材质：API29+ 有 GraphicsLayer。
 * 静态玻璃本身不依赖采样，API29 以下由调用方降级为实底。
 */
internal fun isLiquidGlassSupported(): Boolean = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q

/** 播放器/主页根布局使用：把整个子树标记为玻璃模糊的采样源 */
internal fun Modifier.liquidGlassSource(hazeState: HazeState): Modifier =
    // 采样结果只有玻璃面板（isLiquidGlassSupported）会消费：Android 8.0/8.1/9/10
    // 一律不挂采样源，既省掉每帧录制一层的开销，也不让 Haze 的录制路径在低版本跑。
    if (isLiquidGlassSupported()) this.then(Modifier.hazeSource(hazeState)) else this

/**
 * 玻璃容器。
 *
 * @param enabled 液态玻璃总开关；false 时渲染为实底面板（原样式）
 * @param staticGlass 强制静态玻璃（不采样背景）。Dialog 独立窗口必须传 true
 * @param fallbackColor 关闭时的实底色（保持各调用点原有观感）
 * @param cornerRadius 圆角半径
 */
@Composable
fun LiquidGlassSurface(
    enabled: Boolean,
    modifier: Modifier = Modifier,
    cornerRadius: Dp = 10.dp,
    staticGlass: Boolean = false,
    overlayDark: Boolean = false,
    fallbackColor: Color = Color(0xF0222222),
    content: @Composable BoxScope.() -> Unit
) {
    val shape = RoundedCornerShape(cornerRadius)
    val hazeState = LocalHazeState.current
    val radiusPx = with(LocalDensity.current) { cornerRadius.toPx() }
    // 主题自适应：深色主题玻璃为暗色压暗玻璃；浅色主题为薄白玻璃
    val darkTheme = MaterialTheme.colorScheme.surface.luminance() < 0.5f
    val glassBase = when {
        overlayDark && darkTheme -> OverlayGlass
        darkTheme -> DarkGlass
        else -> LightGlass
    }
    val onCanvas = LocalGlassOnCanvas.current
    // 实时折射只给 API33+：开关打开且可采样时走 AGSL 逐像素折射。
    // 开关关闭或设备低于 API33 一律回静态玻璃，不再做实时采样。
    val agslAvailable = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
    val useRefraction = enabled && !staticGlass && hazeState != null &&
        GlassRefractionSettings.enabled && agslAvailable &&
        isGlassLayerFallbackSupported()
    // API31~32 没有 AGSL：把背景栅格化到低分辨率再高斯模糊，保留分档降级。
    val useSampled = enabled && !staticGlass && hazeState != null &&
        GlassRefractionSettings.enabled && Build.VERSION.SDK_INT in
        (Build.VERSION_CODES.S..(Build.VERSION_CODES.TIRAMISU - 1))
    val tintAlpha = if (onCanvas) glassBase.canvasTintAlpha else glassBase.tintAlpha
    // 静态玻璃（开关关闭/低版本/卡片/弹窗）不再画顶/底内阴影与内圈描边：
    // 这些矩形层会在圆角玻璃里勾出一块边缘发方的内底板。
    // 只有真正采样到背景的实时玻璃、以及视频覆盖层保留厚度层。
    val showDepth = overlayDark || useRefraction || useSampled

    Box(
        modifier = if (enabled) {
            modifier
                // 外投影只画在形状之外，不会透进半透玻璃内部；深色为 0，保持原观感
                .drawBehind { drawGlassOuterShadow(size, radiusPx, glassBase.outerShadowAlpha) }
                .clip(shape)
        } else {
            modifier.clip(shape)
        }
    ) {
        if (enabled) {
            // 层 1：底色
            when {
                useRefraction -> GlassRefractionBackdrop(
                    hazeState = hazeState!!,
                    cornerRadiusPx = radiusPx,
                    tint = glassBase.tintColor,
                    tintAlpha = tintAlpha,
                    saturation = glassBase.saturation,
                    brightness = glassBase.brightness,
                    fallbackSolid = glassBase.fallbackSolid,
                    noSampleBrush = glassBase.noSampleBrush,
                    modifier = Modifier.matchParentSize()
                )

                // 无 AGSL 设备：低分辨率栅格化 + 高斯模糊（MarcoMovie 同款思路）
                useSampled -> GlassSampledBackdrop(
                    hazeState = hazeState!!,
                    cornerRadiusPx = radiusPx,
                    tint = glassBase.tintColor,
                    tintAlpha = tintAlpha,
                    saturation = glassBase.saturation,
                    brightness = glassBase.brightness,
                    fallbackSolid = glassBase.fallbackSolid,
                    noSampleBrush = glassBase.noSampleBrush,
                    modifier = Modifier.matchParentSize()
                )

                // 开关关闭、低版本或无法采样：统一使用静态玻璃，不再退回实时模糊
                else -> Box(
                    modifier = Modifier
                        .matchParentSize()
                        .background(glassBase.frostBrush)
                )
            }
            // 层 2：顶部光泽（很淡，防止洗白）
            Box(
                modifier = Modifier
                    .matchParentSize()
                    .background(glassBase.glossBrush)
            )
            // 层 3：厚度阴影 + 镜面双描边（内阴影/边缘高光都画在同一层，保证在内容之下）
            Box(
                modifier = Modifier
                    .matchParentSize()
                    .drawBehind {
                        drawGlassDepth(
                            size = size,
                            radiusPx = radiusPx,
                            base = glassBase,
                            drawDepth = showDepth
                        )
                        drawGlassEdges(
                            size = size,
                            radiusPx = radiusPx,
                            base = glassBase,
                            borderTint = glassBase.borderTint ?: tvPalette.glassBorder,
                            innerDepth = showDepth
                        )
                    }
            )
        } else {
            Box(modifier = Modifier.matchParentSize().background(fallbackColor, shape))
        }
        content()
    }
}

/** 玻璃材质参数（按明暗主题区分） */
private class GlassBase(
    /** 折射着色器/模糊染色基色 */
    val tintColor: Color,
    /** 静态/对话框场景的染色不透明度 */
    val tintAlpha: Float,
    /** 画布模式下的染色不透明度（略轻，透出画布光斑） */
    val canvasTintAlpha: Float,
    /** 采样不到背景时的厚霜层：比 frostBrush 更实，但保持半透，不做死实底 */
    val noSampleBrush: Brush,
    val saturation: Float,
    val brightness: Float,
    val fallbackSolid: Color,
    val frostBrush: Brush,
    val glossBrush: Brush,
    /** 外投影强度：0 表示不画（深色），浅色用适度外投影在浅底上勾出边界 */
    val outerShadowAlpha: Float,
    val borderTop: Float,
    val borderMid: Float,
    val borderBottom: Float,
    val innerHighlight: Float,
    /** 顶部内阴影强度：面板上沿向下的暗带，模拟玻璃被边框遮挡的厚度 */
    val innerTopShadow: Float,
    /** 底部内阴影强度：下沿向上的暗带，把面板"压"在视频上 */
    val innerBottomShadow: Float,
    /** 顶部内侧细高光线强度：玻璃厚度的第二道反光 */
    val innerTopSheen: Float,
    /** 内圈暗边强度：紧贴外沿内侧的暗线，负责读出玻璃断面的厚度 */
    val edgeInnerDark: Float,
    /** 描边基色：null 表示按主题取 palette 的 effect.glass_border */
    val borderTint: Color? = null
)

/**
 * 深色主题：Glasswork 式暗色压暗玻璃。
 *
 * 旧实现用白 20% tint + 白霜层 20/15/12% + 白 gloss 14%，叠在深色页底上把行底抬到
 * #7D8086 量级，白字只有 3.8~4.0:1，观感发灰发奶。这里改为 #1E1E22 压暗：
 * 背景色彩保留、亮度降 0.82、饱和度提 1.6，文字对比反而更稳。
 */
private val DarkGlass = GlassBase(
    tintColor = StaticGlass.tintTop,
    tintAlpha = StaticGlass.TINT_ALPHA,
    canvasTintAlpha = 0.34f,
    // 采样层为空时的厚霜层：压住下层文字又不至于变成实心板
    noSampleBrush = Brush.verticalGradient(
        listOf(Color(0xDD1E1E22), Color(0xD914161C), Color(0xDC171B22))
    ),
    saturation = 1.6f,
    brightness = 0.82f,
    fallbackSolid = Color(0xFF1E1E22),
    // 与音乐播放页同一套静态玻璃：深色 tint α0.40
    frostBrush = StaticGlass.tintBrush(),
    // 顶部 gloss 0.12，只在约一半高度内可见
    glossBrush = StaticGlass.glossBrush(),
    outerShadowAlpha = 0f,

    // 1dp 镜面外沿 0.50 / 0.10 / 0.22
    borderTop = StaticGlass.RIM_TOP,
    borderMid = StaticGlass.RIM_MID,
    borderBottom = StaticGlass.RIM_BOTTOM,
    // 音乐页静态玻璃只有 tint + gloss + 外沿，不再叠加厚度内阴影
    innerHighlight = 0f,
    innerTopShadow = 0f, innerBottomShadow = 0f, innerTopSheen = 0f,
    edgeInnerDark = 0f
)

/** 播放器覆盖层专用：暗色玻璃（覆盖条上多为白色文字，亮玻璃会让白字不可读） */
private val OverlayGlass = GlassBase(
    tintColor = Color(0xFF0D1016),
    tintAlpha = 0.62f,
    canvasTintAlpha = 0.62f,
    noSampleBrush = Brush.verticalGradient(
        listOf(Color(0xE60D1016), Color(0xE0111922), Color(0xDB131A20))
    ),
    saturation = 1.35f,
    brightness = 0.78f,
    fallbackSolid = Color(0xFF0D1016),
    // 视频是 SurfaceView（硬件合成层）无法被采样做背景模糊 —— 霜层必须足够厚。
    // 电视上菜单面板压在彩条/亮画面上时，原来的 0x66~0x5C 会让文字被画面盖住，
    // 这里抬到约 80%：既压住透上来的画面，又保留一层可辨的玻璃层次。
    frostBrush = Brush.verticalGradient(
        listOf(Color(0xCF0D1016), Color(0xC6111922), Color(0xCA131A20))
    ),
    glossBrush = Brush.verticalGradient(
        0f to Color.White.copy(alpha = 0.12f),
        0.35f to Color.White.copy(alpha = 0.04f),
        0.7f to Color.Transparent,
        1f to Color.Black.copy(alpha = 0.10f)
    ),
    outerShadowAlpha = 0f,
    borderTop = 0.52f, borderMid = 0.10f, borderBottom = 0.24f,
    innerHighlight = 0.24f,
    innerTopShadow = 0.16f, innerBottomShadow = 0.22f, innerTopSheen = 0.14f,
    edgeInnerDark = 0.16f
)

/**
 * 浅色主题：薄透玻璃 + 深灰蓝细描边。
 *
 * 这里不能用高不透明度的白色霜层：浅色页底本身接近白色，再叠 60%~70% 的白
 * 就会变成一块「垫了白底」的实心卡。改用 10%~14% 的浅色 tint，靠细描边
 * 勾出轮廓，让画布/列表背景透出来。
 */
private val LightGlass = GlassBase(
    tintColor = Color.White,
    tintAlpha = 0.14f,
    canvasTintAlpha = 0.10f,
    // 采样层为空时仍保持半透，不铺白底
    noSampleBrush = Brush.verticalGradient(
        listOf(Color(0x33FFFFFF), Color(0x2EF2F4F8), Color(0x38FFFFFF))
    ),
    saturation = 1.3f,
    brightness = 1.02f,
    fallbackSolid = Color(0xFFE8EAF0),
    frostBrush = Brush.verticalGradient(
        listOf(Color(0x24FFFFFF), Color(0x1AF2F4F8), Color(0x1FFFFFFF))
    ),
    glossBrush = Brush.verticalGradient(
        0f to Color.White.copy(alpha = 0.10f),
        0.35f to Color.White.copy(alpha = 0.03f),
        0.7f to Color.Transparent,
        1f to Color.Black.copy(alpha = 0.02f)
    ),
    outerShadowAlpha = 0.09f,
    // 浅色用亮白高光描边，浅底上的边界交给外投影勾出，不再用灰蓝暗线充当高光
    borderTint = Color.White,
    borderTop = 0.90f, borderMid = 0.42f, borderBottom = 0.60f,
    // 内侧白高光压到最低，避免叠出奶白边
    innerHighlight = 0.10f,
    innerTopShadow = 0.04f, innerBottomShadow = 0.05f, innerTopSheen = 0.06f,
    edgeInnerDark = 0.06f
)

/**
 * 玻璃厚度层：顶部/底部内阴影 + 内侧细高光线。
 *
 * 电视端视频走 SurfaceView，玻璃拿不到背景采样，材质感只能靠这三层静态明暗
 * 关系堆出来：上沿被边框遮住 → 暗带；下沿贴着视频 → 更暗的收边；再补一条
 * 缩进的高光线表示玻璃厚度。全部画在内容之下，不影响文字对比度。
 */
private fun DrawScope.drawGlassDepth(
    size: Size,
    radiusPx: Float,
    base: GlassBase,
    drawDepth: Boolean
) {
    if (!drawDepth) return
    // 顶部内阴影：从面板上沿向下快速衰减的暗带
    val topBand = (size.height * 0.35f).coerceAtMost(18.dp.toPx())
    if (base.innerTopShadow > 0f && topBand > 1f) {
        drawRect(
            brush = Brush.verticalGradient(
                0f to Color.Black.copy(alpha = base.innerTopShadow),
                0.30f to Color.Black.copy(alpha = base.innerTopShadow * 0.35f),
                1f to Color.Transparent,
                startY = 0f,
                endY = topBand
            ),
            topLeft = Offset.Zero,
            size = Size(size.width, topBand)
        )
    }
    // 底部内阴影：把面板"压"在视频上，避免下沿发飘
    val bottomBand = (size.height * 0.30f).coerceAtMost(14.dp.toPx())
    if (base.innerBottomShadow > 0f && bottomBand > 1f) {
        drawRect(
            brush = Brush.verticalGradient(
                0f to Color.Transparent,
                0.70f to Color.Black.copy(alpha = base.innerBottomShadow * 0.35f),
                1f to Color.Black.copy(alpha = base.innerBottomShadow),
                startY = size.height - bottomBand,
                endY = size.height
            ),
            topLeft = Offset(0f, size.height - bottomBand),
            size = Size(size.width, bottomBand)
        )
    }
    // 内侧细高光线：缩进 2.5dp，只在顶部约 1/3 高度内可见
    val inset = 2.5.dp.toPx()
    if (base.innerTopSheen > 0f && size.width > inset * 2 && size.height > inset * 2) {
        drawRoundRect(
            brush = Brush.verticalGradient(
                0f to Color.White.copy(alpha = base.innerTopSheen),
                0.34f to Color.Transparent,
                1f to Color.Transparent
            ),
            topLeft = Offset(inset, inset),
            size = Size(size.width - inset * 2, size.height - inset * 2),
            cornerRadius = CornerRadius((radiusPx - inset).coerceAtLeast(0f)),
            style = Stroke(width = 1.dp.toPx())
        )
    }
}

/**
 * 亮色玻璃的外投影：只在圆角形状之外落色。
 *
 * 之前用 Modifier.shadow 时，投影叠在半透玻璃下方并透上来，把四边压暗，
 * 中间就显得像一块内缩的亮板。这里先把形状本身裁掉，再向外叠几圈低透明度描边，
 * 既能勾出浅底上的边界，又不会污染玻璃内部。
 */
private fun DrawScope.drawGlassOuterShadow(size: Size, radiusPx: Float, alpha: Float) {
    if (alpha <= 0f || size.width <= 2f || size.height <= 2f) return
    val shape = Path().apply {
        addRoundRect(
            RoundRect(0f, 0f, size.width, size.height, CornerRadius(radiusPx, radiusPx))
        )
    }
    clipPath(shape, ClipOp.Difference) {
        // 只留贴边 1~2dp 的薄过渡：太宽会显成一圈灰
        val step = 0.5.dp.toPx()
        val dy = 0.5.dp.toPx()
        repeat(3) { i ->
            val out = step * (i + 1)
            drawRoundRect(
                color = Color.Black.copy(alpha = alpha * (0.8f - i * 0.26f)),
                topLeft = Offset(-out, -out + dy),
                size = Size(size.width + out * 2f, size.height + out * 2f),
                cornerRadius = CornerRadius(radiusPx + out),
                style = Stroke(width = step * 2f)
            )
        }
    }
}

/**
 * 玻璃断面三层结构（三端同一套参数，各自路径共用本函数）：
 * 1. 外沿受光线：整圈 1dp，顶亮、两侧弱、底中等，圆角处由同一次 stroke 连续过渡；
 *    顶/底再叠一层横向渐变做中心最亮、向圆角衰减，避免"印刷描边"式的均匀亮度。
 * 2. 内圈暗边：缩进 1dp 的暗线，压出玻璃断面的厚度。
 * 3. 内侧顶部 1px 高光：断面上的第二道反光。
 */
private fun DrawScope.drawGlassEdges(
    size: Size,
    radiusPx: Float,
    base: GlassBase,
    borderTint: Color,
    innerDepth: Boolean
) {
    if (size.width <= 2f || size.height <= 2f) return
    // palette 里的描边色自带 alpha（如 0x4DFFFFFF），这里先归一化再按位置施加 alpha，
    // 否则两次 alpha 相乘后电视上的 1dp 描边只剩约 0.14，几乎完全看不见。
    val tint = borderTint.copy(alpha = 1f)
    val radius = CornerRadius(radiusPx, radiusPx)
    val line = 1.dp.toPx()

    // ① 外沿：纵向渐变让左右两侧恒为弱光，上/下沿分别取受光/回光强度
    drawRoundRect(
        brush = Brush.verticalGradient(
            0f to tint.copy(alpha = base.borderTop),
            0.22f to tint.copy(alpha = base.borderMid),
            0.78f to tint.copy(alpha = base.borderMid),
            1f to tint.copy(alpha = base.borderBottom)
        ),
        cornerRadius = radius,
        style = Stroke(width = line)
    )

    // ② 顶沿受光：只在顶部 2dp 带内叠横向渐变，中心最亮、向两端圆角平滑回落
    val edgeBand = (line * 2.5f).coerceAtMost(size.height / 3f)
    clipRect(0f, 0f, size.width, edgeBand) {
        drawRoundRect(
            brush = Brush.horizontalGradient(
                0f to tint.copy(alpha = base.borderTop * 0.5f),
                0.16f to tint.copy(alpha = base.borderTop),
                0.84f to tint.copy(alpha = base.borderTop),
                1f to tint.copy(alpha = base.borderTop * 0.5f)
            ),
            cornerRadius = radius,
            style = Stroke(width = line)
        )
    }
    // ③ 底沿回光：同样的横向衰减，强度低于顶沿
    clipRect(0f, size.height - edgeBand, size.width, size.height) {
        drawRoundRect(
            brush = Brush.horizontalGradient(
                0f to tint.copy(alpha = base.borderBottom * 0.6f),
                0.18f to tint.copy(alpha = base.borderBottom),
                0.82f to tint.copy(alpha = base.borderBottom),
                1f to tint.copy(alpha = base.borderBottom * 0.6f)
            ),
            cornerRadius = radius,
            style = Stroke(width = line)
        )
    }

    // 静态玻璃只保留外沿镜面线，不再画内圈暗边/内侧高光，避免圆角内出现方形内框
    if (!innerDepth) return
    val inset = line
    if (size.width <= inset * 2 || size.height <= inset * 2) return
    // ④ 内圈暗边：断面的"厚度"靠这道内暗线读出来
    if (base.edgeInnerDark > 0f) {
        drawRoundRect(
            color = Color.Black.copy(alpha = base.edgeInnerDark),
            topLeft = Offset(inset, inset),
            size = Size(size.width - inset * 2, size.height - inset * 2),
            cornerRadius = CornerRadius((radiusPx - inset).coerceAtLeast(0f)),
            style = Stroke(width = line)
        )
    }
    // ⑤ 内侧顶部 1px 高光
    val sheenInset = 2.dp.toPx()
    if (base.innerHighlight <= 0f) return
    if (size.width <= sheenInset * 2 || size.height <= sheenInset * 2) return
    drawRoundRect(
        brush = Brush.verticalGradient(
            0f to Color.White.copy(alpha = base.innerHighlight),
            0.38f to Color.White.copy(alpha = base.innerHighlight * 0.15f),
            1f to Color.Transparent
        ),
        topLeft = Offset(sheenInset, sheenInset),
        size = Size(size.width - sheenInset * 2, size.height - sheenInset * 2),
        cornerRadius = CornerRadius((radiusPx - sheenInset).coerceAtLeast(0f)),
        style = Stroke(width = 1.dp.toPx())
    )
}

/** 低分辨率采样最长边：与 MarcoMovie 的 384px 烘焙档一致 */
private const val SAMPLED_MAX_EDGE = 384f

/**
 * 无 AGSL 设备（电视 API31 / 手机 API31~32）的玻璃底色：
 * 把背景内容层栅格化到低分辨率，套 RenderEffect 高斯模糊，再放大回原尺寸。
 *
 * 两个关键修正（对照 MarcoMovie 的缺陷）：
 * 1. 每次绘制都重新录制，内容/页面/分组一变，下一帧就是新图，不会残留上一次的填充；
 * 2. 滚动或切页时（连续重绘）采样比例降到 0.28 并限制最长边 384px，控制开销；
 *    连续 240ms 没有新的绘制后判定为静止，自动补一张全分辨率清晰版。
 */
@Composable
internal fun GlassSampledBackdrop(
    hazeState: HazeState,
    cornerRadiusPx: Float,
    tint: Color,
    tintAlpha: Float,
    saturation: Float,
    brightness: Float,
    fallbackSolid: Color,
    noSampleBrush: Brush,
    modifier: Modifier = Modifier
) {
    val layer = rememberGraphicsLayer()
    var origin by remember { mutableStateOf(Offset.Zero) }
    val density = LocalDensity.current.density
    // 每次绘制 +1，用于判断内容是否仍在变化（滚动/切页）；不参与快照，避免绘制期写状态
    val drawCount = remember { intArrayOf(0) }
    var settled by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        var last = -1
        var stableTicks = 0
        while (true) {
            kotlinx.coroutines.delay(120)
            val c = drawCount[0]
            if (c == last) stableTicks++ else { stableTicks = 0; last = c }
            val want = stableTicks >= 2
            if (want != settled) settled = want
        }
    }

    Box(
        modifier = modifier
            .onGloballyPositioned { origin = it.positionOnScreen() }
            .drawBehind {
                drawCount[0]++
                // 没有可采样的内容层时同折射路径一致：只铺厚霜层，不能画死实底
                val contentAreas = hazeState.areas.filter { area ->
                    val content = area.contentLayer
                    content != null && !content.isReleased &&
                        content.size.width > 0 && content.size.height > 0
                }
                if (contentAreas.isEmpty()) {
                    drawRect(brush = noSampleBrush)
                    return@drawBehind
                }
                val longest = max(size.width, size.height).coerceAtLeast(1f)
                val sampleScale = if (settled) 1f else {
                    min(0.28f, SAMPLED_MAX_EDGE / longest)
                }
                val w = (size.width * sampleScale).roundToInt().coerceAtLeast(1)
                val h = (size.height * sampleScale).roundToInt().coerceAtLeast(1)
                layer.record(this, layoutDirection, IntSize(w, h)) {
                    drawRect(fallbackSolid)
                    scale(scale = sampleScale, pivot = Offset.Zero) {
                        translate(-origin.x, -origin.y) {
                            hazeState.areas.forEach { area ->
                                val content = area.contentLayer
                                if (content == null || content.isReleased) return@forEach
                                if (content.size.width <= 0 || content.size.height <= 0) return@forEach
                                translate(area.positionOnScreen.x, area.positionOnScreen.y) {
                                    drawLayer(content)
                                }
                            }
                        }
                    }
                }
                // 模糊在高斯近似下略大于采样像素，静止时用更大半径把低清纹理抹平。
                // RenderEffect 是 API 31 才有的：本组件只在 API 31~32 被调用，
                // 这里仍显式判版本，避免以后被误用到更低版本上直接崩。
                val blurPx = (if (settled) 16f else 10f) * density * sampleScale
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    layer.renderEffect = android.graphics.RenderEffect
                        .createBlurEffect(blurPx, blurPx, android.graphics.Shader.TileMode.CLAMP)
                        .asComposeRenderEffect()
                }
                val inv = 1f / sampleScale
                scale(scale = inv, pivot = Offset.Zero) { drawLayer(layer) }
                // 采样路径不逐像素调饱和/亮度：用染色 + 上下渐变近似同一材质
                drawRect(tint.copy(alpha = (tintAlpha * 1.1f).coerceAtMost(1f)))
                drawRect(
                    brush = Brush.verticalGradient(
                        0f to Color.White.copy(alpha = 0.06f),
                        0.45f to Color.Transparent,
                        1f to Color.Black.copy(alpha = 0.10f)
                    )
                )
            }
    )
}

/** 记忆化 HazeState（根布局用） */
@Composable
fun rememberLiquidHazeState(): HazeState = androidx.compose.runtime.remember { HazeState() }
