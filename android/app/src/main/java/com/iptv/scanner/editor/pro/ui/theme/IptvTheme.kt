package com.iptv.scanner.editor.pro.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.clip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.iptv.scanner.editor.pro.ui.AptvAccent
import com.iptv.scanner.editor.pro.ui.AptvAccentText
import com.iptv.scanner.editor.pro.ui.LocalAptvStyle
import com.iptv.scanner.editor.pro.ui.LocalLiquidGlass

/**
 * IPTV 应用主题。支持深色/浅色/跟随系统三种模式。
 *
 * 所有色值都来自跨端单一真源 `themes/palette.json`（见 [PaletteTokens]），
 * 本文件只负责把语义 token 映射到 MaterialTheme 的槽位，不再保存色值。
 *
 * - primary → accent.base
 * - background/surface/surfaceVariant → background.window/base/base_alt
 * - onSurface/onSurfaceVariant → text.primary/secondary
 * - error/tertiary/secondary → state.danger/warning/info
 */

private fun darkScheme(p: PaletteTokens) = darkColorScheme(
    primary = p.accentBase,
    onPrimary = p.accentOn,
    primaryContainer = p.accentPressed,
    onPrimaryContainer = p.accentOn,
    secondary = p.info,
    onSecondary = p.accentOn,
    secondaryContainer = p.baseAlt,
    onSecondaryContainer = p.textPrimary,
    tertiary = p.warning,
    onTertiary = p.accentOn,
    background = p.window,
    onBackground = p.textPrimary,
    surface = p.base,
    onSurface = p.textPrimary,
    surfaceVariant = p.baseAlt,
    onSurfaceVariant = p.textSecondary,
    error = p.danger,
    onError = p.accentOn,
    outline = p.borderDefault,
    outlineVariant = p.borderStrong,
)

private fun lightScheme(p: PaletteTokens) = lightColorScheme(
    primary = p.accentBase,
    onPrimary = p.accentOn,
    primaryContainer = p.accentPressed,
    onPrimaryContainer = p.accentOn,
    secondary = p.info,
    onSecondary = p.accentOn,
    secondaryContainer = p.baseAlt,
    onSecondaryContainer = p.textPrimary,
    tertiary = p.warning,
    onTertiary = p.accentOn,
    background = p.window,
    onBackground = p.textPrimary,
    surface = p.base,
    onSurface = p.textPrimary,
    surfaceVariant = p.baseAlt,
    onSurfaceVariant = p.textSecondary,
    error = p.danger,
    onError = p.accentOn,
    outline = p.borderDefault,
    outlineVariant = p.borderStrong,
)

/**
 * 应用主题入口。
 * @param themeMode "dark"=深色, "light"=浅色, "system"=跟随系统
 */
@Composable
fun IptvTheme(
    themeMode: String = "dark",
    content: @Composable () -> Unit
) {
    val useDark = when (themeMode) {
        "light" -> false
        "system" -> isSystemInDarkTheme()
        else -> true  // "dark" 或默认
    }
    // 读取 assets/palette.json（仅首次），并同步给非 Composable 代码使用的 TvColors
    val context = androidx.compose.ui.platform.LocalContext.current
    androidx.compose.runtime.remember(context) {
        PaletteLoader.ensureLoaded(context.applicationContext)
    }
    // 全局 TvColors 只能由「唯一的那一层 IptvTheme」写入：任何嵌套的 IptvTheme
    // 都会用自己那份 useDark 覆盖全局值，而嵌套层退出组合时没人复位，
    // 于是 get 到的是最后一层的值（曾导致浅色模式下画布仍按深色取值）。
    // 放在 SideEffect 里写入，避免在组合期写快照状态造成的顺序不确定。
    androidx.compose.runtime.SideEffect {
        TvColors.dark = PaletteLoader.dark()
        TvColors.light = PaletteLoader.light()
        TvColors.isDark = useDark
    }
    MaterialTheme(
        colorScheme = if (useDark) darkScheme(TvColors.dark) else lightScheme(TvColors.light),
        content = content
    )
}

/**
 * 判断当前是否为深色主题。
 * 通过 surface 颜色的亮度判断（luminance < 0.5 = 深色）。
 */
@Composable
@ReadOnlyComposable
fun isDarkTheme(): Boolean {
    return MaterialTheme.colorScheme.surface.luminance() < 0.5f
}

/**
 * 横屏视频覆盖层面板（暗玻璃 overlayDark）专用主题。
 *
 * 这些面板悬浮在视频上，永远呈暗色玻璃 + 白字；但内部文字若用
 * MaterialTheme.colorScheme.onSurface 系，会在浅色主题下变黑/深灰，
 * 落在暗玻璃上几乎不可读。此 helper 强制文字色为白系，明暗主题通用。
 *
 * 同时提供 LocalDarkOverlay 标记：rememberPlayerOverlayColors 读取后
 * 直接返回白系配色（其浅色分支是硬编码黑字，colorScheme 覆盖管不到）。
 */
val LocalDarkOverlay = androidx.compose.runtime.staticCompositionLocalOf { false }

@Composable
fun DarkOverlayTheme(content: @Composable () -> Unit) {
    // 浅色主题下玻璃覆盖层已经是亮玻璃，若继续强制白字会白底白字。
    // 因此 DarkOverlayTheme 只在深色主题生效，浅色主题直接沿用当前主题文字色。
    if (!isDarkTheme()) {
        content()
        return
    }
    val scheme = MaterialTheme.colorScheme.copy(
        onSurface = Color(0xFFE9EDF4),
        onSurfaceVariant = Color(0xFF9AA4B2)
    )
    androidx.compose.runtime.CompositionLocalProvider(LocalDarkOverlay provides true) {
        MaterialTheme(colorScheme = scheme, content = content)
    }
}

/**
 * 播放器控制层覆盖颜色 — 随主题自适应。
 *
 * 视频控制层叠在视频上方，需要遮罩保证对比度：
 * - 深色主题：深色半透明遮罩 + 白色图标/文字
 * - 浅色主题：浅色半透明遮罩 + 深色图标/文字
 * 强调色（进度条、激活态）在两种主题下统一使用蓝色。
 */
data class PlayerOverlayColors(
    val scrim: Color,           // 控制层半透明背景
    val topBarBg: Color,        // 顶部信息条背景
    val infoBarBg: Color,       // 竖屏信息栏背景
    val iconTint: Color,        // 图标默认颜色
    val iconTintActive: Color,  // 激活态图标颜色（如静音/锁定）
    val textPrimary: Color,     // 主文字色
    val textSecondary: Color,   // 次要文字色
    val accent: Color,          // 强调色（进度条/激活按钮）
    val trackInactive: Color,   // 进度条未激活轨道色
    val badgeBg: Color,         // 徽章背景色
    val badgeText: Color,       // 徽章文字色
    val divider: Color,         // 分隔线/边框色
)

/**
 * 获取当前主题下的播放器控制层颜色。
 */
@Composable
@ReadOnlyComposable
fun rememberPlayerOverlayColors(): PlayerOverlayColors {
    val p = if (isDarkTheme()) TvColors.dark else TvColors.light
    val aptv = LocalAptvStyle.current
    val accent = if (aptv) AptvAccent else p.accentBase
    // 暗玻璃覆盖层（底栏/侧栏/信息弹窗）：深色主题下永远白字白图标。
    // 浅色主题下覆盖层已改成亮玻璃，必须回归亮色 token（深色文字），
    // 否则白字落在亮玻璃上不可读。
    if (LocalDarkOverlay.current && isDarkTheme()) {
        val dp = TvColors.dark
        return PlayerOverlayColors(
            scrim = dp.overlay,
            topBarBg = dp.panelControlBackground,
            infoBarBg = dp.panelControlBackgroundAlt,
            iconTint = dp.panelTextPrimary,
            iconTintActive = accent,
            textPrimary = dp.panelTextPrimary,
            textSecondary = dp.panelTextSecondary,
            accent = accent,
            trackInactive = dp.sliderTrack,
            badgeBg = accent.copy(alpha = 0.15f),
            badgeText = dp.panelTextPrimary,
            divider = dp.panelDivider,
        )
    }
    if (aptv) {
        return PlayerOverlayColors(
            scrim = p.overlay,
            topBarBg = MaterialTheme.colorScheme.surface,
            infoBarBg = MaterialTheme.colorScheme.surfaceVariant,
            iconTint = MaterialTheme.colorScheme.onSurface,
            iconTintActive = AptvAccent,
            textPrimary = MaterialTheme.colorScheme.onSurface,
            textSecondary = MaterialTheme.colorScheme.onSurfaceVariant,
            accent = AptvAccent,
            trackInactive = MaterialTheme.colorScheme.surfaceVariant,
            badgeBg = AptvAccent.copy(alpha = 0.12f),
            badgeText = AptvAccentText,
            divider = MaterialTheme.colorScheme.outline,
        )
    }
    return PlayerOverlayColors(
        scrim = p.overlay,
        topBarBg = p.panelControlBackground,
        infoBarBg = p.panelControlBackgroundAlt,
        iconTint = p.panelTextPrimary,
        iconTintActive = accent,
        textPrimary = p.panelTextPrimary,
        textSecondary = p.panelTextSecondary,
        accent = accent,
        trackInactive = p.sliderTrack,
        badgeBg = accent.copy(alpha = 0.15f),
        badgeText = p.panelTextPrimary,
        divider = p.panelDivider,
    )
}

// -----------------------------------------------------------------
// 共享 UI 组件：玻璃态卡片、圆点进度条滑块、选中边框
// -----------------------------------------------------------------

/**
 * 玻璃态卡片：液态玻璃材质（Haze backdrop blur + 光泽 + 高光描边）
 * 跟随「液态玻璃」开关（LocalLiquidGlass）；关闭或降级时为实底卡片。
 * 用于替换所有硬编码的颜色块（如设置项背景、关于面板等）
 */
@Composable
fun GlassCard(
    modifier: Modifier = Modifier,
    cornerRadius: androidx.compose.ui.unit.Dp = 12.dp,
    content: @Composable () -> Unit
) {
    val oc = rememberPlayerOverlayColors()
    val liquidGlass = com.iptv.scanner.editor.pro.ui.LocalLiquidGlass.current
    val enabled = liquidGlass && isLiquidGlassSupported()
    Box(modifier = modifier) {
        LiquidGlassSurface(
            enabled = enabled,
            cornerRadius = cornerRadius,
            // 卡片/面板多出现在 Dialog 或自采样子树中，真模糊会输出黑块，统一用静态玻璃
            staticGlass = true,
            // 关闭/降级：保持原非模糊观感（topBarBg 85% 实底）
            fallbackColor = oc.topBarBg.copy(alpha = 0.85f)
        ) {
            content()
        }
    }
}

@Composable
fun GlassPanel(
    liquidGlass: Boolean,
    modifier: Modifier = Modifier,
    cornerRadius: androidx.compose.ui.unit.Dp = 10.dp,
    overlayDark: Boolean = false,
    content: @Composable () -> Unit
) {
    // 暗玻璃覆盖层只在深色主题成立：浅色主题下继续用暗玻璃会让「全屏/分屏」页
    // 永远看起来是深色（用户切浅色后误以为没生效）。浅色主题改用亮玻璃 + 主题文字色。
    val useDarkOverlay = overlayDark && isDarkTheme()
    LiquidGlassSurface(
        enabled = liquidGlass && isLiquidGlassSupported(),
        cornerRadius = cornerRadius,
        staticGlass = true,
        overlayDark = useDarkOverlay,
        fallbackColor = TvColors.p.panelBackground.copy(alpha = 0.96f),
        modifier = modifier
    ) {
        if (useDarkOverlay) {
            // 暗玻璃面板文字强制白系：面板悬浮在视频上呈暗底，
            // 内部若用主题 onSurface 会在浅色主题下变黑字导致不可读
            DarkOverlayTheme { content() }
        } else {
            content()
        }
    }
}

/**
 * 选中状态边框：给已选择项加玻璃态边框效果
 */
@Composable
fun Modifier.selectedBorder(isSelected: Boolean): Modifier {
    if (!isSelected) return this
    val oc = rememberPlayerOverlayColors()
    return this.then(
        Modifier.border(
            width = 1.dp,
            color = oc.accent.copy(alpha = 0.50f),
            shape = androidx.compose.foundation.shape.RoundedCornerShape(8.dp)
        )
    )
}

/**
 * 圆点进度条样式的 Slider
 */
@Composable
fun GlassSlider(
    value: Float,
    onValueChange: (Float) -> Unit,
    modifier: Modifier = Modifier,
    valueRange: ClosedFloatingPointRange<Float> = 0f..1f,
    enabled: Boolean = true
) {
    val oc = rememberPlayerOverlayColors()
    androidx.compose.material3.Slider(
        value = value,
        onValueChange = onValueChange,
        modifier = modifier,
        valueRange = valueRange,
        enabled = enabled,
        colors = androidx.compose.material3.SliderDefaults.colors(
            thumbColor = oc.accent,
            activeTrackColor = oc.accent,
            inactiveTrackColor = oc.trackInactive,
            disabledThumbColor = oc.accent.copy(alpha = 0.5f),
            disabledActiveTrackColor = oc.accent.copy(alpha = 0.5f),
            disabledInactiveTrackColor = oc.trackInactive
        )
    )
}

/**
 * 悬浮玻璃小卡：单向提示类浮层共用的一套外观（启动读取提示、列表上方的任务进度条）。
 *
 * 圆角、描边、内边距、降级策略只在这里维护一份，调用方只提供内容：
 * - 静态玻璃：不采样背景 —— 冷启动首帧与滚动列表上方都不额外录一层背景，
 *   也不会因为采不到内容层而出现空白/黑块；
 * - 画布模式：染色略轻，让底下的渐变与光斑透出来，与首页/播放页的玻璃卡同一观感；
 * - Android 8~10（API29 以下没有 GraphicsLayer）或关闭液态玻璃时，落回
 *   [MaterialTheme.colorScheme.surface] 实底，文字对比度不变。
 *
 * @param cornerRadius 圆角，与其它悬浮弹层一致
 * @param contentPadding 内边距，窄条与提示卡共用同一档
 * @param contentModifier 内容列自身的尺寸约束（例如提示卡的最小/最大宽度）
 */
@Composable
internal fun GlassOverlayCard(
    modifier: Modifier = Modifier,
    cornerRadius: Dp = 20.dp,
    contentPadding: PaddingValues = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
    contentModifier: Modifier = Modifier,
    horizontalAlignment: Alignment.Horizontal = Alignment.Start,
    content: @Composable ColumnScope.() -> Unit
) {
    val enabled = LocalLiquidGlass.current && isLiquidGlassSupported()
    CompositionLocalProvider(LocalGlassOnCanvas provides true) {
        LiquidGlassSurface(
            enabled = enabled,
            cornerRadius = cornerRadius,
            staticGlass = true,
            fallbackColor = MaterialTheme.colorScheme.surface,
            modifier = modifier
        ) {
            Column(
                horizontalAlignment = horizontalAlignment,
                modifier = contentModifier.padding(contentPadding),
                content = content
            )
        }
    }
}

/**
 * 弹窗卡片：居中/全屏 Dialog 里的玻璃卡（确认弹窗、输入弹窗、选择弹窗共用）。
 *
 * 与其它弹层走同一条渲染路径 [LiquidGlassSurface]：落在同窗口浮层里时
 * （[com.iptv.scanner.editor.pro.ui.LocalOverlayInWindow]）能真正采样背景，
 * 走满血玻璃；退回平台 Dialog 时是独立窗口，采不到主窗口背景，只能画霜层 +
 * 光泽 + 镜面描边，仍强制静态玻璃。Android 8~10 没有 GraphicsLayer 时
 * 由 fallbackColor 落回实底，不会走采样路径也不会崩。
 *
 * 玻璃层是画在内容之下的半透层，压在视频/亮画面上时正文容易发飘，因此再垫一层
 * 半透明 background（与竖屏 push 页同一档 0.5）：保住文字对比度，又不至于把霜层与
 * 描边盖成一块实心板。底色挂在 clip 之内，圆角处不会露出方角。
 * 这一层同样按玻璃设置的「整体透明度」缩放：透明度调到 100 时整卡确实全透，
 * 调回 0 时确实不透，字面语义不退化。
 */
@Composable
internal fun GlassDialogCard(
    modifier: Modifier = Modifier,
    cornerRadius: Dp = 16.dp,
    contentPadding: PaddingValues = PaddingValues(20.dp),
    content: @Composable ColumnScope.() -> Unit
) {
    val enabled = LocalLiquidGlass.current && isLiquidGlassSupported()
    val inWindow = com.iptv.scanner.editor.pro.ui.LocalOverlayInWindow.current
    val shape = RoundedCornerShape(cornerRadius)
    val darkTheme = isDarkTheme()
    // 衬底一律按「整体透明度 × 衬底遮罩强度」折算：退回平台 Dialog 时也要跟着滑块走，
    // 否则透明度 100 时卡片里还压着一层 50% 的底，字面语义就断了。
    val baseAlpha = if (enabled) {
        GlassTuning.params(darkTheme).scrimAlpha(0.50f)
    } else 0.92f
    LiquidGlassSurface(
        enabled = enabled,
        cornerRadius = cornerRadius,
        staticGlass = !inWindow,
        fallbackColor = MaterialTheme.colorScheme.surface,
        modifier = modifier
            .clip(shape)
            .background(MaterialTheme.colorScheme.background.copy(alpha = baseAlpha))
    ) {
        Column(modifier = Modifier.padding(contentPadding), content = content)
    }
}
