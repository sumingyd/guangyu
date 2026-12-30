package com.iptv.scanner.editor.pro.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.ui.theme.GlassOverlayCard

/**
 * 启动加载屏：调用 initContext → 轮询 getStatus，加载完成后 Activity 切换到主播放屏。
 *
 * 显示内容（文案与进度逻辑与旧版一致，只换了外层的视觉容器）：
 * - 旋转加载指示器
 * - 应用标题
 * - 当前状态消息（初始化中 / 正在加载订阅源 / 失败原因）
 * - 失败时显示重试按钮
 *
 * 容器：与其它弹层同一套液态玻璃（静态玻璃）。启动路径上没有可采样的内容层，
 * 也不挂 Haze 采样源 —— 静态玻璃只画染色/光泽/镜面描边，不额外录一层背景，
 * 首帧不受影响；API29 以下（Android 8/8.1/9）没有 GraphicsLayer，直接落回实底卡片。
 * 卡片外观统一由 [GlassOverlayCard] 提供，与任务进度条共用一份样式。
 *
 * 注意：这里绝不能自带 IptvTheme。主题（含全局 TvColors）由 MainActivityCompose 唯一提供，
 * 早期版本在此处再包一层 `IptvTheme { }`，会用默认 themeMode="dark" 写污染全局
 * TvColors.isDark，且启动屏退出后无人复位 —— 浅色模式下整页画布/分割线仍按深色取值绘制，
 * 表现为「整页底色是黑的」「MINI 条深色文字压在黑色画布上看不清」。
 */
@Composable
fun SplashScreen(viewModel: AppViewModel) {
    val initState by viewModel.initState.collectAsState()
    val iptvStatus by viewModel.iptvStatus.collectAsState()
    // 玻璃开关在 ViewModel 构造时同步读偏好，启动首帧就能拿到，不会先画实底再跳成玻璃
    val liquidGlass by viewModel.liquidGlass.collectAsState()

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background),
        contentAlignment = Alignment.Center
    ) {
        // 背景画布：渐变底 + 三色光斑（与首页/播放页同一套取值）。
        // 纯色底上玻璃只有一圈描边，透不出东西；这里补一层静态画布，玻璃才有内容可透。
        SplashCanvasBackdrop()
        // 遮罩：比原来整屏实底淡得多，压住光斑让玻璃卡片里的文字可读，
        // 同时让玻璃仍能透出背景的层次（旧版是 100% 实底，玻璃等于画在色块上）
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background.copy(alpha = 0.45f))
        )

        // 玻璃开关由外层统一 provide，卡片外观交给 GlassOverlayCard（与任务进度条共用一份）
        CompositionLocalProvider(LocalLiquidGlass provides liquidGlass) {
            GlassOverlayCard(
                modifier = Modifier
                    .systemBarsPadding()
                    .padding(horizontal = 28.dp),
                // 卡片尺寸随内容走：只约束宽度区间，不铺满全屏
                contentModifier = Modifier.widthIn(min = 220.dp, max = 300.dp),
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                // 加载指示器（失败时不显示）
                if (initState !is InitState.Failed) {
                    CircularProgressIndicator(
                        color = MaterialTheme.colorScheme.primary,
                        strokeWidth = 3.dp,
                        modifier = Modifier.width(56.dp).height(56.dp)
                    )
                    Spacer(modifier = Modifier.height(16.dp))
                    Text(
                        text = viewModel.getCurrentVersion(),
                        color = MaterialTheme.colorScheme.primary,
                        fontSize = 14.sp
                    )
                    Spacer(modifier = Modifier.height(24.dp))
                }

                Text(
                    text = "光屿 GuangYu",
                    style = MaterialTheme.typography.titleLarge,
                    color = MaterialTheme.colorScheme.onSurface
                )
                Spacer(modifier = Modifier.height(12.dp))

                // 状态消息
                val statusMessage = when (val state = initState) {
                    is InitState.Idle -> "准备初始化..."
                    is InitState.Initializing -> {
                        // 显示更详细的状态
                        val s = iptvStatus
                        when {
                            s == null -> "正在初始化 Python 环境..."
                            !s.inited -> "正在初始化 ServerContext..."
                            s.sourceLoading -> "正在加载订阅源...（${s.channelsTotal} 频道）"
                            else -> "加载完成，频道数：${s.channelsTotal}"
                        }
                    }
                    is InitState.Ready -> "加载完成"
                    is InitState.Failed -> "初始化失败：${state.message}"
                }
                Text(
                    text = statusMessage,
                    style = MaterialTheme.typography.bodyMedium,
                    color = if (initState is InitState.Failed)
                        MaterialTheme.colorScheme.error
                    else MaterialTheme.colorScheme.onSurfaceVariant,
                    textAlign = TextAlign.Center
                )

                // 失败时显示重试按钮
                if (initState is InitState.Failed) {
                    Spacer(modifier = Modifier.height(20.dp))
                    Button(onClick = { viewModel.startInitialization() }) {
                        Text("重试")
                    }
                }
            }
        }
    }
}

/**
 * 启动屏背景画布：渐变底 + 三色光斑，与首页/播放页的环境画布同一套取值。
 *
 * 只在组合时算一次 Brush（drawWithCache），没有动画、不采样、不逐帧重绘，
 * 对冷启动首帧的影响就是一层矩形 + 三个径向渐变圆。
 */
@Composable
private fun SplashCanvasBackdrop() {
    val canvasDark = MaterialTheme.colorScheme.background.luminance() < 0.5f
    Box(
        modifier = Modifier
            .fillMaxSize()
            .drawWithCache {
                val g = if (canvasDark) 0.32f else 0.24f
                val backdrop = Brush.verticalGradient(
                    listOf(tvPalette.canvasStart, tvPalette.canvasEnd)
                )
                val centerA = Offset(size.width * 0.15f, size.height * 0.12f)
                val centerB = Offset(size.width * 0.95f, size.height * 0.52f)
                val centerC = Offset(size.width * 0.2f, size.height * 0.95f)
                val radiusA = size.width * 0.85f
                val radiusB = size.width * 0.75f
                val radiusC = size.width * 0.7f
                val glowA = Brush.radialGradient(
                    listOf(tvPalette.spotBlue.copy(alpha = g), Color.Transparent),
                    center = centerA,
                    radius = radiusA
                )
                val glowB = Brush.radialGradient(
                    listOf(tvPalette.spotPurple.copy(alpha = g * 0.85f), Color.Transparent),
                    center = centerB,
                    radius = radiusB
                )
                val glowC = Brush.radialGradient(
                    listOf(tvPalette.spotGreen.copy(alpha = g * 0.7f), Color.Transparent),
                    center = centerC,
                    radius = radiusC
                )
                onDrawBehind {
                    drawRect(backdrop)
                    drawCircle(brush = glowA, radius = radiusA, center = centerA)
                    drawCircle(brush = glowB, radius = radiusB, center = centerB)
                    drawCircle(brush = glowC, radius = radiusC, center = centerC)
                }
            }
    ) {}
}
