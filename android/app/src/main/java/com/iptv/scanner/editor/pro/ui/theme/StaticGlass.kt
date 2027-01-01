package com.iptv.scanner.editor.pro.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import com.iptv.scanner.editor.pro.ui.tvPalette

/**
 * 玻璃材质：一套玻璃用到的全部绘制参数（浅色 / 深色 / 视频覆盖层各一套）。
 *
 * 这里是玻璃外观的唯一真源：LiquidGlassSurface（采样/折射/静态三条底色路径）
 * 与 [staticGlass]（轻量部件、面板卡片、台标底板、缩微预览等）都读同一份材质，
 * 连续量（整体透明度、雾面、描边）统一由 [GlassParams] 缩放，
 * 因此改一处设置，全应用玻璃一起变，不会出现「这里深一点、那里白一点」。
 */
@Immutable
class GlassMaterial(
    /** 折射着色器/模糊染色基色 */
    val tintColor: Color,
    /** 静态/对话框场景的染色不透明度 */
    val tintAlpha: Float,
    /** 画布模式下的染色不透明度（略轻，透出画布光斑） */
    val canvasTintAlpha: Float,
    /** 采样不到背景时的厚霜层：比霜层更实，但保持半透，不做死实底（alpha 由玻璃调整项缩放） */
    val noSampleColors: List<Color>,
    val saturation: Float,
    val brightness: Float,
    val fallbackSolid: Color,
    /** 静态玻璃霜层：alpha 由玻璃调整项（整体透明度 × 雾面强度）缩放 */
    val frostColors: List<Color>,
    /** 顶部光泽色标：alpha 绘制时再乘整体透明度淡出系数，透明度 100 时整层消失 */
    val glossStops: List<Pair<Float, Color>>,
    /** 外投影强度：0 表示不画（深色），浅色用适度外投影在浅底上勾出边界 */
    val outerShadowAlpha: Float,
    val borderTop: Float,
    val borderMid: Float,
    val borderBottom: Float,
    val innerHighlight: Float,
    /** 顶部内侧细高光线强度：玻璃厚度的第二道反光 */
    val innerTopSheen: Float,
    /** 描边基色：null 表示按主题取 palette 的 effect.glass_border */
    val borderTint: Color? = null
) {
    /** 实际描边色：调色板 token 自带 alpha，绘制前先归一化再按位置施加，避免两次相乘变淡 */
    fun resolveBorderTint(): Color = (borderTint ?: tvPalette.glassBorder).copy(alpha = 1f)

    /** 静态霜层：整体透明度 × 雾面强度 */
    fun frostBrush(tuning: GlassParams): Brush =
        Brush.verticalGradient(frostColors.map { scaleFrost(it, tuning) })

    /** 采样层为空时的厚霜层，缩放规则与霜层一致 */
    fun noSampleBrush(tuning: GlassParams): Brush =
        Brush.verticalGradient(noSampleColors.map { scaleFrost(it, tuning) })

    /** 顶部光泽：整层乘「高光强度 × 整体透明度淡出」，0 时一条高光都不画 */
    fun glossBrush(tuning: GlassParams): Brush = Brush.verticalGradient(
        *glossStops.map { (at, color) ->
            at to color.copy(alpha = (color.alpha * tuning.glossGain).coerceIn(0f, 1f))
        }.toTypedArray()
    )

    /**
     * 同一套材质的「内层」版本。
     *
     * 设置页要叠三层玻璃（页面 → 分组容器 → 单个选项行）。三层都按页面那份霜层画，
     * 叠到最里层就成了一块近乎实心的板，行里的字反而被压灰。
     * 这里只把霜层、顶部光泽与断面描边按比例收薄，色值 / 饱和度 / 亮度仍与页面层同源：
     * 「玻璃效果」里改一次透明度、雾面、描边，三层一起变，不会各调各的。
     */
    fun thinner(frostScale: Float, glossScale: Float, rimScale: Float): GlassMaterial = GlassMaterial(
        tintColor = tintColor,
        tintAlpha = (tintAlpha * frostScale).coerceIn(0f, 1f),
        canvasTintAlpha = (canvasTintAlpha * frostScale).coerceIn(0f, 1f),
        noSampleColors = noSampleColors.map { it.copy(alpha = (it.alpha * frostScale).coerceIn(0f, 1f)) },
        saturation = saturation,
        brightness = brightness,
        fallbackSolid = fallbackSolid,
        frostColors = frostColors.map { it.copy(alpha = (it.alpha * frostScale).coerceIn(0f, 1f)) },
        glossStops = glossStops.map { (at, color) ->
            at to color.copy(alpha = (color.alpha * glossScale).coerceIn(0f, 1f))
        },
        outerShadowAlpha = (outerShadowAlpha * rimScale).coerceIn(0f, 1f),
        borderTop = (borderTop * rimScale).coerceIn(0f, 1f),
        borderMid = (borderMid * rimScale).coerceIn(0f, 1f),
        borderBottom = (borderBottom * rimScale).coerceIn(0f, 1f),
        innerHighlight = (innerHighlight * rimScale).coerceIn(0f, 1f),
        innerTopSheen = (innerTopSheen * rimScale).coerceIn(0f, 1f),
        borderTint = borderTint
    )

    /** 镜面外沿（linear 三段：左上受光 / 中间弱 / 右下回光），给不走断面描边的场合用 */
    fun rimBrush(gain: Float): Brush = Brush.linearGradient(
        listOf(
            resolveBorderTint().copy(alpha = (borderTop * gain).coerceIn(0f, 1f)),
            resolveBorderTint().copy(alpha = (borderMid * gain).coerceIn(0f, 1f)),
            resolveBorderTint().copy(alpha = (borderBottom * gain).coerceIn(0f, 1f))
        )
    )

    private fun scaleFrost(base: Color, tuning: GlassParams): Color =
        base.copy(alpha = tuning.mistAlpha(base.alpha))
}

/**
 * 三套材质（深色 / 浅色 / 视频覆盖层）。
 *
 * 深色与音乐播放页同一套基线：压暗玻璃（#1B2231→#090B12 α0.40）、顶部 gloss 0.12、
 * 1dp 镜面外沿 0.50/0.10/0.22；浅色为薄白玻璃 + 深灰蓝细描边；覆盖层压在视频上，
 * 霜层必须更厚才能压住画面。
 */
object GlassMaterials {
    private val TINT_TOP = Color(0xFF1B2231)
    private val TINT_BOTTOM = Color(0xFF090B12)
    private const val TINT_ALPHA = 0.40f
    private const val GLOSS_ALPHA = 0.12f
    private const val RIM_TOP = 0.50f
    private const val RIM_MID = 0.10f
    private const val RIM_BOTTOM = 0.22f

    /**
     * 深色主题：Glasswork 式暗色压暗玻璃。
     *
     * 旧实现用白 20% tint + 白霜层 20/15/12% + 白 gloss 14%，叠在深色页底上把行底抬到
     * #7D8086 量级，白字只有 3.8~4.0:1，观感发灰发奶。这里改为 #1E1E22 压暗：
     * 背景色彩保留、亮度降 0.82、饱和度提 1.6，文字对比反而更稳。
     */
    val dark = GlassMaterial(
        tintColor = TINT_TOP,
        tintAlpha = TINT_ALPHA,
        canvasTintAlpha = 0.34f,
        // 采样层为空时的厚霜层：压住下层文字又不至于变成实心板
        noSampleColors = listOf(Color(0xDD1E1E22), Color(0xD914161C), Color(0xDC171B22)),
        saturation = 1.6f,
        brightness = 0.82f,
        fallbackSolid = Color(0xFF1E1E22),
        // 深色 tint α0.40：上亮下暗，背景仍可辨认
        frostColors = listOf(TINT_TOP.copy(alpha = TINT_ALPHA), TINT_BOTTOM.copy(alpha = TINT_ALPHA * 0.95f)),
        // 顶部 gloss 0.12，只在约一半高度内可见
        glossStops = listOf(
            0f to Color.White.copy(alpha = GLOSS_ALPHA),
            0.48f to Color.Transparent,
            1f to Color.Transparent
        ),
        outerShadowAlpha = 0f,
        // 1dp 镜面外沿 0.50 / 0.10 / 0.22；静态玻璃只有 tint + gloss + 外沿，不叠厚度内阴影
        borderTop = RIM_TOP,
        borderMid = RIM_MID,
        borderBottom = RIM_BOTTOM,
        innerHighlight = 0f,
        innerTopSheen = 0f
    )

    /** 播放器覆盖层专用：暗色玻璃（覆盖条上多为白色文字，亮玻璃会让白字不可读） */
    val overlayDark = GlassMaterial(
        tintColor = Color(0xFF0D1016),
        tintAlpha = 0.62f,
        canvasTintAlpha = 0.62f,
        noSampleColors = listOf(Color(0xE60D1016), Color(0xE0111922), Color(0xDB131A20)),
        saturation = 1.35f,
        brightness = 0.78f,
        fallbackSolid = Color(0xFF0D1016),
        // 视频是 SurfaceView（硬件合成层）无法被采样做背景模糊 —— 霜层必须足够厚。
        // 电视上菜单面板压在彩条/亮画面上时，原来的 0x66~0x5C 会让文字被画面盖住，
        // 这里抬到约 80%：既压住透上来的画面，又保留一层可辨的玻璃层次。
        frostColors = listOf(Color(0xCF0D1016), Color(0xC6111922), Color(0xCA131A20)),
        glossStops = listOf(
            0f to Color.White.copy(alpha = 0.12f),
            0.35f to Color.White.copy(alpha = 0.04f),
            0.7f to Color.Transparent,
            1f to Color.Black.copy(alpha = 0.10f)
        ),
        outerShadowAlpha = 0f,
        borderTop = 0.52f,
        borderMid = 0.10f,
        borderBottom = 0.24f,
        innerHighlight = 0.24f,
        innerTopSheen = 0.14f
    )

    /**
     * 浅色主题：薄透玻璃 + 深灰蓝细描边。
     *
     * 这里不能用高不透明度的白色霜层：浅色页底本身接近白色，再叠 60%~70% 的白
     * 就会变成一块「垫了白底」的实心卡。改用 10%~14% 的浅色 tint，靠细描边
     * 勾出轮廓，让画布/列表背景透出来。
     */
    val light = GlassMaterial(
        tintColor = Color.White,
        tintAlpha = 0.14f,
        canvasTintAlpha = 0.10f,
        // 采样层为空时仍保持半透，不铺白底
        noSampleColors = listOf(Color(0x33FFFFFF), Color(0x2EF2F4F8), Color(0x38FFFFFF)),
        saturation = 1.3f,
        brightness = 1.02f,
        fallbackSolid = Color(0xFFE8EAF0),
        frostColors = listOf(Color(0x24FFFFFF), Color(0x1AF2F4F8), Color(0x1FFFFFFF)),
        glossStops = listOf(
            0f to Color.White.copy(alpha = 0.10f),
            0.35f to Color.White.copy(alpha = 0.03f),
            0.7f to Color.Transparent,
            1f to Color.Black.copy(alpha = 0.02f)
        ),
        outerShadowAlpha = 0.10f,
        // 浅色下白色描边等于没有轮廓（白底上看不见白线），玻璃就退化成一块白雾。
        // 改用深灰蓝细描边：0.30/0.12/0.20 相当于一圈 1dp 的淡墨线，够勾边界又不抢内容。
        borderTint = Color(0xFF46536B),
        borderTop = 0.30f,
        borderMid = 0.12f,
        borderBottom = 0.20f,
        // 内侧白高光压到最低，避免叠出奶白边
        innerHighlight = 0.10f,
        innerTopSheen = 0f
    )

    /**
     * 内层玻璃（选项行）从上面那两份页面材质派生，不另立色值：
     * 它叠在页面玻璃之上，比页面再薄一档，两层叠起来仍能看出下面那层的材质，
     * 也不会把行内文字压成灰底。
     */
    val darkInner = dark.thinner(frostScale = 0.40f, glossScale = 0.60f, rimScale = 0.70f)
    val lightInner = light.thinner(frostScale = 0.40f, glossScale = 0.60f, rimScale = 0.70f)

    /** 内层玻璃材质（分组里的单个选项行）：深浅主题各一套 */
    fun inner(darkTheme: Boolean): GlassMaterial = if (darkTheme) darkInner else lightInner

    /** 按当前主题取材质；[overlay] 表示压在视频上的覆盖层（仅深色主题成立） */
    fun of(darkTheme: Boolean, overlay: Boolean = false): GlassMaterial = when {
        overlay && darkTheme -> overlayDark
        darkTheme -> dark
        else -> light
    }
}

/**
 * 静态玻璃的唯一绘制入口（轻量部件、面板卡片、台标底板、缩微预览都走这里）。
 *
 * 与 [LiquidGlassSurface] 的静态底色路径共用 [drawStaticGlassLayers] 与同一份
 * [GlassMaterial]：雾面、顶部光泽、断面描边、外投影都由玻璃设置缩放，
 * 因此小按钮与整块面板的材质完全一致，不会各调各的。
 *
 * @param material 材质；null 表示按当前主题取（深色压暗玻璃 / 浅色薄白玻璃），
 *   固定暗场（音乐播放页、视频覆盖层）由调用方显式传入
 * @param borderWidth 断面描边线宽
 * @param fill 非 null 时用它代替霜层染色：品牌底按钮、台标底板这类必须以纯色保对比的场合。
 *   纯色同样按「整体透明度」缩放（默认档不动，100 时透明）
 */
@Composable
fun Modifier.staticGlass(
    shape: Shape,
    material: GlassMaterial? = null,
    borderWidth: Dp = 1.dp,
    fill: Color? = null,
): Modifier {
    // 设置页预览可用 LocalGlassDarkOverride 指定要预览的那套材质与参数
    val darkTheme = LocalGlassDarkOverride.current ?: isDarkTheme()
    val resolved = material ?: GlassMaterials.of(darkTheme)
    val tuning = GlassTuning.params(darkTheme)
    val frostBrush = remember(resolved, tuning) { resolved.frostBrush(tuning) }
    val glossBrush = remember(resolved, tuning) { resolved.glossBrush(tuning) }
    val shadowAlpha = resolved.outerShadowAlpha * tuning.borderGain
    val fillColor = fill?.let { it.copy(alpha = it.alpha * tuning.scaledAlpha(1f)) }
    return this
        // 外投影只画在形状之外，必须先于裁切，否则会被裁成一条内缩的暗边
        .drawBehind {
            drawGlassOuterShadow(size, shape.cornerRadiusPx(size, layoutDirection, this), shadowAlpha)
        }
        .clip(shape)
        .drawBehind {
            val radiusPx = shape.cornerRadiusPx(size, layoutDirection, this)
            if (fillColor != null) drawRect(color = fillColor)
            drawStaticGlassLayers(
                material = resolved,
                radiusPx = radiusPx,
                tuning = tuning,
                frostBrush = if (fillColor == null) frostBrush else null,
                glossBrush = glossBrush,
                borderWidth = borderWidth
            )
        }
}

/**
 * 内层玻璃：叠在页面玻璃之上的单个选项行。
 *
 * 与 [staticGlass] 同一个绘制入口、同一份材质，只取收薄后的那一档材质：
 * 页面（最外层，[staticGlass] / GlassPanel）之上只有「选项行自己的玻璃」这一层，
 * 中间不再给分组铺底——分组之间靠间距、分隔线与小标题区分。
 *
 * @param enabled 跟随液态玻璃总开关：关闭或 API29 以下原样返回，
 *   不会在实底页面上多出一层半透霜
 */
@Composable
fun Modifier.staticGlassInner(
    shape: Shape,
    enabled: Boolean,
    borderWidth: Dp = 0.5.dp
): Modifier {
    if (!enabled) return this
    val darkTheme = LocalGlassDarkOverride.current ?: isDarkTheme()
    return staticGlass(
        shape = shape,
        material = GlassMaterials.inner(darkTheme),
        borderWidth = borderWidth
    )
}

/**
 * 台标底板：玻璃层里垫一块与主题反差的纯色。
 *
 * 很多台标本身是白色 PNG：纯玻璃霜层在浅色主题下几乎看不见白台标，
 * 因此底板仍是实色，但光泽、断面描边与外投影全部走同一套玻璃参数。
 */
@Composable
fun Modifier.logoPlateGlass(shape: Shape, borderWidth: Dp = 0.5.dp): Modifier = staticGlass(
    shape = shape,
    borderWidth = borderWidth,
    fill = if (isDarkTheme()) Color(0xFF2A2A2A) else Color(0xFF8A8F98)
)

/** Shape 的圆角半径（px）：供断面描边与外投影按形状落笔，圆形 / 胶囊也能取到 */
private fun Shape.cornerRadiusPx(size: Size, layoutDirection: LayoutDirection, density: Density): Float {
    val outline = createOutline(size, layoutDirection, density)
    return if (outline is Outline.Rounded) outline.roundRect.topLeftCornerRadius.x else 0f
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
    // 先按主题折算调优基准，再由该主题那套「整体透明度」映射：
    // 默认 35 时不变、0 完全不透、100 全透（衬底遮罩强度已固定为调优档）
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
 *
 * 与装饰性玻璃（[glassBaseScrim]、卡片、胶囊、底栏）的区别：浮层衬底走
 * [GlassParams.modalScrimAlpha]，只允许比调优基线更实，不允许被「整体透明度」
 * 滑块收薄 —— 收薄后浮层失去本体，页面文字会透上来压在弹层标题与菜单项上
 * （手机上表现为整屏只剩遮罩的一层灰，弹层和页面的文字互相压字）。
 */
@Composable
fun glassPanelScrim(alpha: Float): Color {
    val dark = MaterialTheme.colorScheme.surface.luminance() < 0.5f
    val tuned = if (dark) alpha else alpha * LIGHT_SCRIM_SCALE
    // 浮层本体保底：与 glassBaseScrim 同一套映射，但下限钉在调优基线
    val scaled = GlassTuning.params(dark).modalScrimAlpha(tuned)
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
