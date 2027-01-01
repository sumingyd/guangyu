package com.iptv.scanner.editor.pro.ui

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Repeat
import androidx.compose.material.icons.filled.Shuffle
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipPath
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.iptv.scanner.editor.pro.data.AudioFileMetadata
import com.iptv.scanner.editor.pro.data.AudioMetadataReader
import com.iptv.scanner.editor.pro.data.MusicPlayMode
import com.iptv.scanner.editor.pro.data.cleanMediaTitle
import com.iptv.scanner.editor.pro.ui.theme.GlassMaterials
import com.iptv.scanner.editor.pro.ui.theme.staticGlass
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withContext
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin
import kotlin.random.Random

/** 音乐播放页全屏背景可视化风格（与设置项 UserPrefs 中的 0..3 一一对应） */
internal enum class MusicVisualizerStyle(val label: String, val shortLabel: String) {
    SPECTRUM("极光频谱", "频谱"),
    RADIAL("环形脉冲", "脉冲"),
    PARTICLES("粒子流体", "粒子"),
    CURTAIN("流动极光", "极光");

    companion object {
        fun of(index: Int): MusicVisualizerStyle = entries.getOrElse(index) { CURTAIN }
    }
}

private val AuroraRibbonColors = listOf(
    Color(0xFF2DD4BF), Color(0xFF4ADE80), Color(0xFFA78BFA),
    Color(0xFFF472B6), Color(0xFF38BDF8), Color(0xFFC084FC)
)
private val ParticleColors = listOf(
    Color(0xFF7DD3FC), Color(0xFFE0F2FE), Color(0xFF67E8F9), Color(0xFFF0ABFC)
)
// 频谱色带首尾相接：横向平移循环时两端颜色一致，不会出现跳色接缝
private val AuroraFlowColors = AuroraRibbonColors + AuroraRibbonColors
// 频谱倒影的压暗色与全屏背景底部同色，倒影远端能自然融进背景
private val SpectrumBackdrop = Color(0xFF03050B)

private fun visualizerBackground(style: MusicVisualizerStyle): Brush = when (style) {
    MusicVisualizerStyle.SPECTRUM -> Brush.verticalGradient(
        listOf(Color(0xFF091428), Color(0xFF03050B))
    )
    MusicVisualizerStyle.RADIAL -> Brush.radialGradient(
        listOf(Color(0xFF2A1454), Color(0xFF0A0718), Color(0xFF04050A))
    )
    MusicVisualizerStyle.PARTICLES -> Brush.verticalGradient(
        listOf(Color(0xFF061018), Color(0xFF02070B))
    )
    MusicVisualizerStyle.CURTAIN -> Brush.verticalGradient(
        listOf(Color(0xFF071023), Color(0xFF02050C))
    )
}

/** 圆形玻璃按钮：按下缩小、松手回弹，不做模糊 */
@Composable
private fun GlassCircleButton(
    size: Dp,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit,
) {
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (pressed) 0.90f else 1f,
        animationSpec = spring(dampingRatio = 0.42f, stiffness = 640f),
        label = "glassPress"
    )
    Box(
        modifier = modifier
            .size(size)
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
            }
            .staticGlass(CircleShape, material = GlassMaterials.dark)
            .clickable(
                interactionSource = interaction,
                indication = null,
                onClick = onClick
            )
            .tvFocusBorder(cornerRadius = (size.value / 2f).toInt()),
        contentAlignment = Alignment.Center
    ) {
        content()
    }
}

/**
 * 页内可视化风格入口：
 * - 触屏点击循环下一个风格；
 * - TV 焦点选中后左右方向键切换，立即生效并写回设置项。
 */
@Composable
private fun VisualizerStyleSwitcher(
    style: MusicVisualizerStyle,
    isTv: Boolean,
    onStyleChange: (MusicVisualizerStyle) -> Unit,
    modifier: Modifier = Modifier,
) {
    val step: (Int) -> Unit = { delta ->
        val entries = MusicVisualizerStyle.entries
        val next = (style.ordinal + delta + entries.size) % entries.size
        onStyleChange(entries[next])
    }
    val dotBase = if (isTv) 9 else 6
    // TV 上音频页覆盖在视频页之上，底层控件仍在组合树里；显式选中本入口，
    // 保证遥控器可直接左右切换，不被底层不可见焦点抢走。
    val focusRequester = remember { FocusRequester() }
    LaunchedEffect(isTv) {
        if (isTv) {
            runCatching { focusRequester.requestFocus() }
        }
    }
    Row(
        modifier = modifier
            .staticGlass(
                shape = RoundedCornerShape(50),
                material = GlassMaterials.dark
            )
            .focusRequester(focusRequester)
            .onKeyEvent { event ->
                if (event.type != KeyEventType.KeyDown) return@onKeyEvent false
                when (event.key) {
                    Key.DirectionLeft -> {
                        step(-1)
                        true
                    }
                    Key.DirectionRight -> {
                        step(1)
                        true
                    }
                    else -> false
                }
            }
            .clickable(
                interactionSource = remember { MutableInteractionSource() },
                indication = null
            ) { step(1) }
            .tvFocusBorder(cornerRadius = 18)
            .padding(
                horizontal = if (isTv) 16.dp else 12.dp,
                vertical = if (isTv) 10.dp else 8.dp
            ),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(if (isTv) 10.dp else 8.dp)
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(2.dp)
        ) {
            MusicVisualizerStyle.entries.forEachIndexed { index, entry ->
                Box(
                    modifier = Modifier
                        .width(if (isTv) 4.dp else 3.dp)
                        .height((dotBase + index * 2).dp)
                        .background(
                            color = if (entry == style) {
                                Color.White
                            } else {
                                Color.White.copy(alpha = 0.26f)
                            },
                            shape = RoundedCornerShape(2.dp)
                        )
                )
            }
        }
        Text(
            text = style.shortLabel,
            color = Color.White,
            fontSize = if (isTv) 14.sp else 11.sp,
            fontWeight = FontWeight.Medium,
            maxLines = 1
        )
        Icon(
            Icons.Default.KeyboardArrowRight,
            contentDescription = null,
            tint = Color.White.copy(alpha = 0.55f),
            modifier = Modifier.size(if (isTv) 16.dp else 12.dp)
        )
    }
}

/**
 * 完整的音乐播放页（与 PC 端音频播放界面一致）。
 *
 * 音频文件在分类层就被识别为音频，播放页直接路由到本页，不再进入视频播放页：
 * 竖屏 / 横屏 / 分屏 / TV 全屏都是整页音乐界面。
 * 歌词与实时频谱直接内嵌在页面中（PC 端由 LyricsWidget + AudioVisualWidget 覆盖
 * video_frame 呈现），不再以弹窗/面板形式二次点击打开。
 */
@Composable
internal fun MusicPlayerPage(
    viewModel: AppViewModel,
    isTv: Boolean,
    onBack: () -> Unit,
    onStop: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val info by viewModel.channelDisplayInfo.collectAsState()
    val mediaTitle by viewModel.mpv.mediaTitle.collectAsState()
    val timePos by viewModel.mpv.timePos.collectAsState()
    val duration by viewModel.mpv.duration.collectAsState()
    val paused by viewModel.mpv.paused.collectAsState()
    val fileLoadSeq by viewModel.fileLoadSeq.collectAsState()
    val lyricsLines by viewModel.lyricsLines.collectAsState()
    val currentLine by viewModel.currentLyricLine.collectAsState()
    val lyricsUnsynced by viewModel.lyricsUnsynced.collectAsState()
    val spectrumError by viewModel.audioSpectrumError.collectAsState()
    val visualizerStyle by viewModel.visualizerStyle.collectAsState()
    val musicPlayMode by viewModel.musicPlayMode.collectAsState()

    // 换台/换曲时重新读取当前 URL、内嵌标签与封面
    val url = viewModel.getCurrentPlaybackUrl()
    val audioInfo = rememberAudioPageMetadata(url, fileLoadSeq)
    val cover = audioInfo?.cover

    // 自动加载歌词（内嵌 → 同名 .lrc）并保持播放同步；离开页面时释放引用
    LaunchedEffect(url, fileLoadSeq) { viewModel.autoLoadLyricsForCurrentFile() }
    DisposableEffect(Unit) {
        viewModel.startLyricsSync()
        onDispose { viewModel.stopLyricsSync() }
    }

    // 实时频谱：与 PC 端一样音频起播即自动显示，需要 RECORD_AUDIO 权限
    val context = LocalContext.current
    val permLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            viewModel.startSpectrumSampling()
        } else {
            viewModel.setAudioSpectrumError("未授予麦克风权限，无法显示实时频谱")
        }
    }
    DisposableEffect(Unit) {
        val granted = ContextCompat.checkSelfPermission(
            context, Manifest.permission.RECORD_AUDIO
        ) == PackageManager.PERMISSION_GRANTED
        if (granted) {
            viewModel.startSpectrumSampling()
        } else {
            permLauncher.launch(Manifest.permission.RECORD_AUDIO)
        }
        onDispose { viewModel.stopSpectrumSampling() }
    }

    // 无歌词时的内嵌入口：直接选 .lrc（不再打开歌词弹窗）
    val lrcPicker = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri ->
        if (uri != null) viewModel.loadLyricsFromUri(uri.toString())
    }

    val tags = audioInfo?.tags
    // 内嵌标题优先；mpv 标题可能是标签也可能是缓存文件名，清洗后再决定是否采用
    val mpvTitle = cleanMediaTitle(mediaTitle)
    val title = tags?.title?.takeIf { it.isNotBlank() }
        ?: mpvTitle.takeIf { it.isNotBlank() && it != info.name }
        ?: info.name.ifBlank { "正在播放" }
    // 艺术家 · 专辑；没有标签时才回退到分组名
    val tagSubtitle = listOfNotNull(tags?.artist, tags?.album)
        .filter { it.isNotBlank() }
        .joinToString(" · ")
    val subtitle = tagSubtitle.ifBlank {
        info.group.ifEmpty { if (isTv) "音乐播放" else "音乐" }
    }
    // 内嵌时长优先，无标签时回退到播放器上报时长
    val playbackDuration = tags?.durationMs
        ?.takeIf { it > 0 }
        ?.div(1000.0)
        ?: duration
    val style = MusicVisualizerStyle.of(visualizerStyle)

    Box(
        modifier = modifier
            .fillMaxSize()
            .background(visualizerBackground(style))
            // 整页覆盖在视频页之上：吞掉空白区域点击，避免触到下层隐藏的视频手势层
            .pointerInput(Unit) { detectTapGestures { } }
    ) {
        // 全屏背景可视化：手机 30fps / TV 与旧机 24fps，内部自动降采样
        FullScreenVisualizer(
            style = style,
            spectrumFlow = viewModel.audioSpectrum,
            isTv = isTv,
            modifier = Modifier.fillMaxSize()
        )

        // 可读性遮罩：顶部标题、底部歌词与播放控制
        Box(
            modifier = Modifier
                .align(Alignment.TopCenter)
                .fillMaxWidth()
                .fillMaxHeight(0.22f)
                .background(
                    Brush.verticalGradient(
                        listOf(Color.Black.copy(alpha = 0.64f), Color.Transparent)
                    )
                )
        )
        Box(
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .fillMaxWidth()
                .fillMaxHeight(0.56f)
                .background(
                    Brush.verticalGradient(
                        listOf(Color.Transparent, Color.Black.copy(alpha = 0.60f))
                    )
                )
        )

        Column(modifier = Modifier.fillMaxSize()) {
            // 顶部栏：返回频道列表 + 曲名
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                GlassCircleButton(
                    size = 40.dp,
                    onClick = onBack
                ) {
                    Icon(
                        Icons.AutoMirrored.Filled.ArrowBack,
                        contentDescription = "返回频道列表",
                        tint = Color.White,
                        modifier = Modifier.size(20.dp)
                    )
                }
                Spacer(modifier = Modifier.width(12.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "音乐播放",
                        color = Color.White,
                        fontSize = 15.sp,
                        fontWeight = FontWeight.SemiBold
                    )
                    Text(
                        text = title,
                        color = Color.White.copy(alpha = 0.6f),
                        fontSize = 12.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
                Spacer(modifier = Modifier.width(8.dp))
                VisualizerStyleSwitcher(
                    style = style,
                    isTv = isTv,
                    onStyleChange = { viewModel.setVisualizerStyle(it.ordinal) }
                )
            }

            BoxWithConstraints(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
            ) {
                val wide = maxWidth > maxHeight
                // 先在 BoxWithConstraints 作用域内算好尺寸，避免在嵌套 Row/Column 里丢失隐式接收者
                val wideCoverSize = minOf(200.dp, maxHeight * 0.66f).coerceAtLeast(96.dp)
                val tallCoverSize = minOf(maxWidth * 0.44f, maxHeight * 0.2f).coerceAtLeast(96.dp)
                val compactLyrics = maxHeight < 420.dp
                if (wide) {
                    // 横屏文字在右半区，单独给右侧压暗，避免遮住左侧封面
                    Box(
                        modifier = Modifier
                            .align(Alignment.CenterEnd)
                            .fillMaxHeight()
                            .fillMaxWidth(0.64f)
                            .background(
                                Brush.horizontalGradient(
                                    listOf(Color.Transparent, Color.Black.copy(alpha = 0.62f))
                                )
                            )
                    )
                    Row(
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(horizontal = 32.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(32.dp)
                    ) {
                        CoverArt(
                            cover = cover,
                            size = wideCoverSize,
                            cornerRadius = 20.dp
                        )
                        Column(modifier = Modifier.weight(1f)) {
                            MusicTitle(title = title, subtitle = subtitle, large = true)
                            Spacer(modifier = Modifier.height(8.dp))
                            LyricsBlock(
                                lyrics = lyricsLines,
                                currentLine = currentLine,
                                unsynced = lyricsUnsynced,
                                compact = true,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .weight(1f),
                                onLoadLrc = {
                                    lrcPicker.launch(arrayOf("text/plain", "application/octet-stream", "*/*"))
                                }
                            )
                            Spacer(modifier = Modifier.height(8.dp))
                            PlayerDock(
                                timePos = timePos,
                                duration = playbackDuration,
                                paused = paused,
                                playMode = musicPlayMode,
                                error = spectrumError,
                                onSeekPercent = { viewModel.seekProgress(it) },
                                onPrev = { viewModel.prevChannel() },
                                onTogglePlay = { viewModel.mpv.togglePause() },
                                onNext = { viewModel.nextChannel() },
                                onTogglePlayMode = { viewModel.toggleMusicPlayMode() },
                                onStop = onStop
                            )
                        }
                    }
                } else {
                    Column(
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(horizontal = 24.dp, vertical = 4.dp),
                        horizontalAlignment = Alignment.CenterHorizontally
                    ) {
                        CoverArt(
                            cover = cover,
                            size = tallCoverSize,
                            cornerRadius = 18.dp
                        )
                        Spacer(modifier = Modifier.height(12.dp))
                        MusicTitle(title = title, subtitle = subtitle, large = false)
                        Spacer(modifier = Modifier.height(6.dp))
                        LyricsBlock(
                            lyrics = lyricsLines,
                            currentLine = currentLine,
                            unsynced = lyricsUnsynced,
                            compact = compactLyrics,
                            modifier = Modifier
                                .fillMaxWidth()
                                .weight(1f),
                            onLoadLrc = {
                                lrcPicker.launch(arrayOf("text/plain", "application/octet-stream", "*/*"))
                            }
                        )
                        Spacer(modifier = Modifier.height(6.dp))
                        PlayerDock(
                            timePos = timePos,
                            duration = playbackDuration,
                            paused = paused,
                            playMode = musicPlayMode,
                            error = spectrumError,
                            onSeekPercent = { viewModel.seekProgress(it) },
                            onPrev = { viewModel.prevChannel() },
                            onTogglePlay = { viewModel.mpv.togglePause() },
                            onNext = { viewModel.nextChannel() },
                            onTogglePlayMode = { viewModel.toggleMusicPlayMode() },
                            onStop = onStop
                        )
                    }
                }
            }
        }
    }
}

private class SpectrumHolder(var value: FloatArray = FloatArray(0))

/**
 * 全屏背景可视化画布。
 *
 * 性能策略：
 * - 手机 30fps；TV / Android 9 及以下 24fps；
 * - 频谱条数 56 → 40，粒子 68 → 40，极光 6 条 → 4 条，山脉 64 段 → 40 段；
 * - 频谱数据通过引用收集，不跟随每次采样重组整页；只在 draw 阶段读取时间；
 * - 不使用实时模糊，光晕用多层描边近似。
 */
@Composable
private fun FullScreenVisualizer(
    style: MusicVisualizerStyle,
    spectrumFlow: StateFlow<FloatArray>,
    isTv: Boolean,
    modifier: Modifier = Modifier,
) {
    val lowPower = isTv || Build.VERSION.SDK_INT <= 28
    val barCount = if (lowPower) 40 else 56
    val time = remember { mutableFloatStateOf(0f) }
    val smoothed = remember(barCount) { FloatArray(barCount) }
    // 峰值单独保存：上升立即跟随，回落远慢于柱体；低频能量驱动整体呼吸
    val peaks = remember(barCount) { FloatArray(barCount) }
    val bass = remember { mutableFloatStateOf(0f) }
    val starCount = if (lowPower) 26 else 44
    val stars = remember(starCount) {
        val rnd = Random(7)
        FloatArray(starCount * 3) { rnd.nextFloat() }
    }
    val particleCount = if (lowPower) 40 else 68
    val particles = remember(particleCount) {
        val rnd = Random(11)
        FloatArray(particleCount * 4) { i ->
            when (i % 4) {
                0, 1 -> rnd.nextFloat()
                2 -> rnd.nextFloat()
                else -> 0.16f + rnd.nextFloat() * 0.38f
            }
        }
    }
    val spectrumHolder = remember { SpectrumHolder() }
    LaunchedEffect(spectrumFlow) {
        spectrumFlow.collect { spectrumHolder.value = it }
    }

    LaunchedEffect(style, isTv) {
        val frameNs = when {
            isTv -> 41_666_667L
            lowPower -> 40_000_000L
            else -> 33_333_333L
        }
        var last = 0L
        var t = time.floatValue
        while (isActive) {
            // 跟帧时钟对齐：页面不可见时不会像 delay 循环那样持续唤醒 CPU
            withFrameNanos { now ->
                if (last == 0L) last = now
                val elapsed = now - last
                if (elapsed >= frameNs) {
                    val dt = (elapsed / 1_000_000_000f).coerceAtMost(0.12f)
                    last = now
                    val src = spectrumHolder.value
                    if (src.isNotEmpty()) {
                        for (i in 0 until barCount) {
                            val idx = (i * src.size / barCount).coerceIn(0, src.lastIndex)
                            val value = src[idx].coerceIn(0f, 1f)
                            smoothed[i] = if (value > smoothed[i]) value else smoothed[i] * 0.86f
                        }
                    } else {
                        for (i in 0 until barCount) smoothed[i] *= 0.9f
                    }
                    if (style == MusicVisualizerStyle.SPECTRUM) {
                        // 峰值以固定速度回落，柱体瞬间下落时顶端仍悬浮一小段时间
                        val fall = dt * 0.50f
                        for (i in 0 until barCount) {
                            val next = peaks[i] - fall
                            peaks[i] = if (smoothed[i] >= next) smoothed[i] else next.coerceAtLeast(0f)
                        }
                        // 低频段能量决定地平线雾与基底辉光的强弱
                        val lowBands = minOf(8, barCount)
                        var low = 0f
                        for (i in 0 until lowBands) low += smoothed[i]
                        bass.floatValue = (low / lowBands).coerceIn(0f, 1f)
                    }
                    if (style == MusicVisualizerStyle.PARTICLES) {
                        var bass = 0f
                        for (i in 0 until 6) bass += smoothed[i]
                        updateParticles(particles, dt, t, bass / 6f)
                    }
                    t += dt
                    time.floatValue = t
                }
            }
        }
    }

    Canvas(modifier = modifier) {
        val t = time.floatValue
        when (style) {
            MusicVisualizerStyle.SPECTRUM ->
                drawAuroraSpectrum(
                    smoothed, peaks, stars, t, bass.floatValue, barCount, lowPower
                )
            MusicVisualizerStyle.RADIAL ->
                drawRadialPulse(smoothed, stars, t, barCount, lowPower)
            MusicVisualizerStyle.PARTICLES ->
                drawParticleFlow(particles, smoothed, t, lowPower)
            MusicVisualizerStyle.CURTAIN ->
                drawAuroraCurtain(smoothed, stars, t, lowPower)
        }
    }
}

private fun updateParticles(p: FloatArray, dt: Float, t: Float, energy: Float) {
    var i = 0
    while (i < p.size) {
        var x = p[i]
        var y = p[i + 1]
        val seed = p[i + 2]
        val speed = p[i + 3]
        val angle = sin(x * 5.1f + t * 0.35f + seed * 4.3f) +
            cos(y * 4.3f - t * 0.27f + seed * 2.7f)
        val v = speed * dt * (0.45f + energy * 1.5f)
        x += cos(angle) * v
        y += sin(angle) * v
        if (x < 0f) x += 1f else if (x > 1f) x -= 1f
        if (y < 0f) y += 1f else if (y > 1f) y -= 1f
        p[i] = x
        p[i + 1] = y
        i += 4
    }
}

private fun DrawScope.drawStars(stars: FloatArray, t: Float, maxHeight: Float) {
    var i = 0
    while (i < stars.size) {
        val x = stars[i] * size.width
        val y = stars[i + 1] * size.height * maxHeight
        val twinkle = 0.3f + 0.6f * abs(sin(t * 0.8f + stars[i + 2] * 6.28f))
        drawCircle(
            color = Color.White.copy(alpha = twinkle * 0.55f),
            radius = 1.1.dp.toPx(),
            center = Offset(x, y)
        )
        i += 3
    }
}

private fun DrawScope.drawAuroraSpectrum(
    smoothed: FloatArray,
    peaks: FloatArray,
    stars: FloatArray,
    t: Float,
    bass: Float,
    bars: Int,
    lowPower: Boolean,
) {
    drawStars(stars, t, 0.46f)
    if (bars <= 0) return

    val baseline = size.height * 0.57f
    val maxBar = size.height * 0.27f
    val slot = size.width / bars
    val barWidth = (slot * 0.56f).coerceAtLeast(2.dp.toPx())
    val minBar = 2.dp.toPx()
    // 低频越强，地平线雾与基底辉光越亮，画面随低频起伏
    val breath = 0.62f + bass * 0.75f

    // 极光色带缓慢横移：每根柱子仍取自己所在位置的颜色，多色层次保持不变
    val phase = (t * 0.045f) % 1f
    val span = size.width * 2f
    val brush = Brush.horizontalGradient(
        colors = AuroraFlowColors,
        startX = -span * phase,
        endX = -span * phase + span
    )

    // 低频雾：地平线上的一团极光，随低频能量涨缩
    if (bass > 0.01f) {
        drawRect(
            brush = Brush.radialGradient(
                colors = listOf(
                    Color(0xFF2DD4BF).copy(alpha = 0.05f + bass * 0.10f),
                    Color.Transparent
                ),
                center = Offset(size.width * 0.5f, baseline),
                radius = size.width * (0.42f + bass * 0.16f)
            )
        )
    }

    // 地平线光晕，压住柱脚并给画面一个发光基底
    drawLine(
        brush = brush,
        start = Offset(0f, baseline),
        end = Offset(size.width, baseline),
        strokeWidth = 12.dp.toPx(),
        cap = StrokeCap.Round,
        alpha = 0.05f * breath
    )
    drawLine(
        brush = brush,
        start = Offset(0f, baseline),
        end = Offset(size.width, baseline),
        strokeWidth = 3.dp.toPx(),
        cap = StrokeCap.Round,
        alpha = 0.13f * breath
    )
    drawLine(
        brush = brush,
        start = Offset(0f, baseline),
        end = Offset(size.width, baseline),
        strokeWidth = 1.dp.toPx(),
        cap = StrokeCap.Round,
        alpha = 0.32f * breath
    )

    // 光晕 / 柱体 / 倒影 / 内高光 / 峰值 / 包络分别合并成一条 Path，
    // 每帧固定若干次 drawPath，避免几十根柱子逐根绘制拖慢低端设备
    val glowPath = Path()
    val bodyPath = Path()
    val reflectionPath = Path()
    val highlightPath = Path()
    val peakPath = Path()
    val peakGlowPath = Path()
    val envelope = Path()
    val glowWidth = (barWidth * 1.9f).coerceAtMost(slot * 0.94f)
    val mirrorTop = baseline + 2.dp.toPx()
    val capHeight = 2.6.dp.toPx()
    var lastX = 0f
    var lastY = 0f
    for (i in 0 until bars) {
        val level = spectrumLevel(smoothed, i, t)
        val h = minBar + level * maxBar
        val left = i * slot + (slot - barWidth) / 2f
        val top = baseline - h
        val radius = barWidth / 2f
        val glowLeft = i * slot + (slot - glowWidth) / 2f
        glowPath.addRoundRect(
            RoundRect(
                glowLeft, top, glowLeft + glowWidth, baseline,
                glowWidth / 2f, glowWidth / 2f
            )
        )
        bodyPath.addRoundRect(
            RoundRect(left, top, left + barWidth, baseline, radius, radius)
        )
        // 倒影只取柱高的一小段，避免和歌词/控制舱抢视觉
        reflectionPath.addRoundRect(
            RoundRect(
                left, mirrorTop, left + barWidth, mirrorTop + h * 0.42f,
                radius, radius
            )
        )
        // 柱内窄高光带：让平面渐变柱有一点玻璃体积感，太短的柱子不画
        if (!lowPower && h > barWidth * 1.2f) {
            val hiLeft = left + barWidth * 0.26f
            val hiWidth = barWidth * 0.34f
            highlightPath.addRoundRect(
                RoundRect(
                    hiLeft, top + barWidth * 0.5f,
                    hiLeft + hiWidth, baseline - barWidth * 0.5f,
                    hiWidth / 2f, hiWidth / 2f
                )
            )
        }
        // 峰值帽：上升立即跟随，回落慢于柱体，顶端像悬浮的极光碎光
        val peak = peaks[i].coerceIn(0f, 1f)
        if (peak > 0.015f) {
            val peakY = baseline - (minBar + peak * maxBar) - capHeight * 0.5f
            val capW = barWidth * 0.56f
            val capLeft = left + (barWidth - capW) / 2f
            peakPath.addRoundRect(
                RoundRect(
                    capLeft, peakY - capHeight / 2f,
                    capLeft + capW, peakY + capHeight / 2f,
                    capHeight / 2f, capHeight / 2f
                )
            )
            if (!lowPower) {
                val haloW = barWidth * 1.35f
                val haloLeft = left + (barWidth - haloW) / 2f
                peakGlowPath.addRoundRect(
                    RoundRect(
                        haloLeft, peakY - capHeight,
                        haloLeft + haloW, peakY + capHeight * 1.4f,
                        capHeight, capHeight
                    )
                )
            }
        }
        val centerX = left + barWidth / 2f
        if (i == 0) {
            envelope.moveTo(centerX, top)
        } else {
            // 相邻柱顶取中点做二次贝塞尔终点，把离散柱连成平滑极光波
            envelope.quadraticBezierTo(lastX, lastY, (lastX + centerX) / 2f, (lastY + top) / 2f)
        }
        lastX = centerX
        lastY = top
    }
    if (bars > 1) {
        envelope.quadraticBezierTo(lastX, lastY, lastX, lastY)
    }

    // 倒影：低透明度镜像柱，远端用背景色渐变压暗，避免和歌词抢视觉
    drawPath(reflectionPath, brush, alpha = 0.18f)
    if (!lowPower) {
        clipPath(reflectionPath) {
            drawRect(
                brush = Brush.verticalGradient(
                    colors = listOf(Color.Transparent, SpectrumBackdrop.copy(alpha = 0.94f)),
                    startY = baseline + maxBar * 0.16f,
                    endY = baseline + maxBar * 0.42f
                )
            )
        }
    }

    drawPath(glowPath, brush, alpha = 0.10f + bass * 0.04f)
    drawPath(bodyPath, brush, alpha = 0.90f)
    if (!lowPower) {
        drawPath(highlightPath, Color.White.copy(alpha = 0.13f))
    }

    // 柱顶包络：底层宽描边做辉光，上层细线勾出连续波形
    if (!lowPower) {
        drawPath(
            path = envelope,
            brush = brush,
            alpha = 0.11f,
            style = Stroke(width = 4.dp.toPx(), cap = StrokeCap.Round)
        )
    }
    drawPath(
        path = envelope,
        brush = brush,
        alpha = 0.48f,
        style = Stroke(width = 1.4.dp.toPx(), cap = StrokeCap.Round)
    )

    if (!lowPower) {
        drawPath(peakGlowPath, brush, alpha = 0.32f)
    }
    drawPath(
        path = peakPath,
        color = Color.White.copy(alpha = if (lowPower) 0.42f else 0.58f)
    )
}

/** 频谱柱高：真实频段 + 轻微呼吸，避免静音时整排柱子完全不动。 */
private fun spectrumLevel(smoothed: FloatArray, index: Int, t: Float): Float {
    val raw = smoothed[index].coerceIn(0f, 1f)
    val motion = (sin(index * 0.55f + t * 1.35f) + 1f) * 0.5f
    return (raw * 0.90f + 0.04f + motion * 0.06f).coerceIn(0.03f, 1f)
}

private fun DrawScope.drawRadialPulse(
    smoothed: FloatArray,
    stars: FloatArray,
    t: Float,
    bars: Int,
    lowPower: Boolean,
) {
    drawStars(stars, t, 0.35f)
    val cx = size.width * 0.5f
    val cy = size.height * 0.43f
    val base = minOf(size.width, size.height) * 0.15f

    for (i in 1..4) {
        drawCircle(
            color = Color(0xFF8B5CF6).copy(alpha = 0.10f),
            radius = base * (1.3f + i * 0.42f),
            center = Offset(cx, cy),
            style = Stroke(width = 1.dp.toPx())
        )
    }
    for (k in 0..2) {
        val phase = ((t * 0.22f + k / 3f) % 1f)
        drawCircle(
            color = Color(0xFF22D3EE).copy(alpha = (1f - phase) * 0.18f),
            radius = base * (1.4f + phase * 2.4f),
            center = Offset(cx, cy),
            style = Stroke(width = 2.dp.toPx())
        )
    }

    val n = if (lowPower) 48 else 72
    for (i in 0 until n) {
        val angle = i * (2f * PI.toFloat() / n) + t * 0.06f
        val value = smoothed[(i * bars / n) % bars]
        val inner = base * 1.55f
        val outer = inner + size.height * 0.025f + value * size.height * 0.16f
        val color = blendColor(Color(0xFF22D3EE), Color(0xFFE879F9), i.toFloat() / n)
        drawLine(
            color = color.copy(alpha = 0.72f),
            start = Offset(cx + cos(angle) * inner, cy + sin(angle) * inner),
            end = Offset(cx + cos(angle) * outer, cy + sin(angle) * outer),
            strokeWidth = 1.8.dp.toPx(),
            cap = StrokeCap.Round
        )
    }

    drawCircle(
        brush = Brush.radialGradient(
            colors = listOf(Color(0xFF60A5FA), Color(0xFF7C3AED), Color(0xFF1E1B4B)),
            center = Offset(cx, cy),
            radius = base
        ),
        radius = base,
        center = Offset(cx, cy)
    )
    drawCircle(Color(0xFF0B0716), radius = base * 0.30f, center = Offset(cx, cy))
    drawCircle(Color(0xFFE9D5FF).copy(alpha = 0.9f), radius = base * 0.07f, center = Offset(cx, cy))
}

private fun DrawScope.drawParticleFlow(
    particles: FloatArray,
    smoothed: FloatArray,
    t: Float,
    lowPower: Boolean,
) {
    var energy = 0f
    for (v in smoothed) energy += v
    energy /= smoothed.size

    val ribbons = if (lowPower) 2 else 3
    val steps = if (lowPower) 20 else 32
    for (k in 0 until ribbons) {
        val path = Path()
        for (s in 0..steps) {
            val x = size.width * s / steps
            val y = size.height * (0.22f + k * 0.18f) +
                sin(s * 0.42f + t * (0.35f + k * 0.08f) + k * 2f) * size.height * 0.055f
            if (s == 0) path.moveTo(x, y) else path.lineTo(x, y)
        }
        drawPath(
            path,
            Color(0xFF38BDF8).copy(alpha = 0.08f + energy * 0.06f),
            style = Stroke(width = (1.2f + k * 0.4f).dp.toPx())
        )
    }

    var i = 0
    var index = 0
    while (i < particles.size) {
        val x = particles[i]
        val y = particles[i + 1]
        val seed = particles[i + 2]
        val speed = particles[i + 3]
        val angle = sin(x * 5.1f + t * 0.35f + seed * 4.3f) +
            cos(y * 4.3f - t * 0.27f + seed * 2.7f)
        val len = 0.012f + speed * 0.035f + energy * 0.02f
        val sx = x * size.width
        val sy = y * size.height
        val color = ParticleColors[index % ParticleColors.size]
        drawLine(
            color = color.copy(alpha = 0.28f + seed * 0.45f),
            start = Offset(sx, sy),
            end = Offset(
                sx - cos(angle) * len * size.width,
                sy - sin(angle) * len * size.height
            ),
            strokeWidth = 1.2.dp.toPx(),
            cap = StrokeCap.Round
        )
        i += 4
        index++
    }
}

private fun DrawScope.drawAuroraCurtain(
    smoothed: FloatArray,
    stars: FloatArray,
    t: Float,
    lowPower: Boolean,
) {
    drawStars(stars, t, 0.8f)
    var rms = 0f
    for (v in smoothed) rms += v
    rms /= smoothed.size

    val count = if (lowPower) 4 else 6
    val steps = if (lowPower) 14 else 22
    for (i in 0 until count) {
        val baseX = size.width * (0.07f + i * (0.86f / (count - 1)))
        val amp = size.width * (0.035f + (i % 3) * 0.012f)
        val speed = 0.22f + (i % 4) * 0.07f
        val path = Path()
        for (s in 0..steps) {
            val y = -size.height * 0.05f + size.height * 1.1f * s / steps
            val x = baseX +
                sin(y * 0.0055f + t * speed + i * 1.7f) * amp +
                sin(y * 0.014f - t * 0.6f + i * 2.3f) * amp * 0.45f
            if (s == 0) path.moveTo(x, y) else path.lineTo(x, y)
        }
        val color = AuroraRibbonColors[i % AuroraRibbonColors.size]
        val alpha = 0.05f + rms * 0.05f
        drawPath(
            path,
            color.copy(alpha = alpha * 1.1f),
            style = Stroke(width = (if (lowPower) 42f else 58f).dp.toPx(), cap = StrokeCap.Round)
        )
        drawPath(
            path,
            color.copy(alpha = alpha * 1.8f),
            style = Stroke(width = (if (lowPower) 18f else 26f).dp.toPx(), cap = StrokeCap.Round)
        )
        if (!lowPower) {
            drawPath(
                path,
                color.copy(alpha = 0.20f + rms * 0.25f),
                style = Stroke(width = 2.dp.toPx(), cap = StrokeCap.Round)
            )
        }
    }
}

private fun blendColor(a: Color, b: Color, t: Float): Color = Color(
    red = a.red + (b.red - a.red) * t,
    green = a.green + (b.green - a.green) * t,
    blue = a.blue + (b.blue - a.blue) * t,
    alpha = a.alpha + (b.alpha - a.alpha) * t
)

/** 底部播放控制舱：进度 + 控制 + 可视化异常提示，半透明深色保证在背景上的可读性 */
@Composable
private fun PlayerDock(
    timePos: Double,
    duration: Double,
    paused: Boolean,
    playMode: MusicPlayMode,
    error: String,
    onSeekPercent: (Float) -> Unit,
    onPrev: () -> Unit,
    onTogglePlay: () -> Unit,
    onNext: () -> Unit,
    onTogglePlayMode: () -> Unit,
    onStop: () -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .staticGlass(RoundedCornerShape(22.dp), material = GlassMaterials.dark)
            .padding(horizontal = 14.dp, vertical = 8.dp)
    ) {
        if (error.isNotEmpty()) {
            Text(
                text = error,
                color = Color(0xFFFFD166).copy(alpha = 0.85f),
                fontSize = 10.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
        MusicProgress(
            timePos = timePos,
            duration = duration,
            onSeekPercent = onSeekPercent
        )
        Spacer(modifier = Modifier.height(6.dp))
        MusicControls(
            paused = paused,
            playMode = playMode,
            onPrev = onPrev,
            onTogglePlay = onTogglePlay,
            onNext = onNext,
            onTogglePlayMode = onTogglePlayMode,
            onStop = onStop
        )
    }
}

@Composable
private fun CoverArt(cover: ImageBitmap?, size: Dp, cornerRadius: Dp) {
    val shape = RoundedCornerShape(cornerRadius)
    Box(
        modifier = Modifier
            .size(size)
            .clip(shape)
            .background(
                Brush.linearGradient(
                    listOf(Color(0xFF3A4C6B), Color(0xFF1B2433))
                )
            )
            // 封面不做玻璃叠层，只补一圈外沿高光（描边强度跟玻璃设置一起走）
            .border(
                1.2.dp,
                GlassMaterials.dark.rimBrush(
                    com.iptv.scanner.editor.pro.ui.theme.GlassTuning
                        .params(true).borderGain * 1.1f
                ),
                shape
            ),
        contentAlignment = Alignment.Center
    ) {
        if (cover != null) {
            Image(
                bitmap = cover,
                contentDescription = "专辑封面",
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize()
            )
        } else {
            Icon(
                Icons.Default.MusicNote,
                contentDescription = null,
                tint = Color.White.copy(alpha = 0.82f),
                modifier = Modifier.size(size * 0.46f)
            )
        }
    }
}

@Composable
private fun MusicTitle(title: String, subtitle: String, large: Boolean) {
    Column(modifier = Modifier.fillMaxWidth()) {
        Text(
            text = title,
            color = Color.White,
            fontSize = if (large) 26.sp else 20.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis
        )
        Spacer(modifier = Modifier.height(2.dp))
        Text(
            text = subtitle,
            color = Color.White.copy(alpha = 0.62f),
            fontSize = if (large) 15.sp else 12.sp,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

/**
 * 页内歌词：当前行 + 上下文，随播放自动高亮（对应 PC 端 LyricsWidget 多行滚动模式）。
 * 无歌词时提供页内「加载 LRC」入口，不再弹出歌词面板。
 */
@Composable
private fun LyricsBlock(
    lyrics: List<LyricsLine>,
    currentLine: Int,
    unsynced: Boolean = false,
    compact: Boolean = false,
    onLoadLrc: () -> Unit,
    modifier: Modifier = Modifier,
) {
    if (lyrics.isEmpty()) {
        Box(modifier = modifier, contentAlignment = Alignment.Center) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text(
                    text = "暂无歌词",
                    color = Color.White.copy(alpha = 0.55f),
                    fontSize = 13.sp
                )
                Text(
                    text = "可将同名 .lrc 放在歌曲目录",
                    color = Color.White.copy(alpha = 0.35f),
                    fontSize = 11.sp
                )
                TextButton(onClick = onLoadLrc, modifier = Modifier.tvFocusBorder()) {
                    Text("加载 LRC", color = MaterialTheme.colorScheme.primary, fontSize = 12.sp)
                }
            }
        }
        return
    }
    if (unsynced) {
        // 无时间轴歌词（ID3 USLT 等纯文本）：整段静态展示，不做逐行高亮，
        // 避免按伪造的时间轴滚动到错误位置。
        Column(
            modifier = modifier
                .verticalScroll(rememberScrollState())
                .padding(vertical = 4.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            lyrics.forEach { line ->
                Text(
                    text = line.text,
                    color = Color.White.copy(alpha = 0.72f),
                    fontSize = if (compact) 12.sp else 13.sp,
                    textAlign = TextAlign.Center,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 3.dp)
                )
            }
        }
        return
    }
    val anchor = if (currentLine >= 0) currentLine else 0
    val span = if (compact) 1 else 2
    val start = (anchor - span).coerceAtLeast(0)
    val end = (anchor + span).coerceAtMost(lyrics.lastIndex)
    Column(
        modifier = modifier,
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        for (index in start..end) {
            val distance = abs(index - anchor)
            val isCurrent = index == currentLine
            val textColor = when {
                isCurrent -> Color.White
                distance == 1 -> Color.White.copy(alpha = 0.55f)
                else -> Color.White.copy(alpha = 0.32f)
            }
            val textSize = when {
                isCurrent -> 17.sp
                distance == 1 -> 14.sp
                else -> 12.sp
            }
            if (isCurrent) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 8.dp)
                        .staticGlass(
                            shape = RoundedCornerShape(50),
                            material = GlassMaterials.dark
                        )
                        .padding(horizontal = 16.dp, vertical = 4.dp),
                    contentAlignment = Alignment.Center
                ) {
                    Text(
                        text = lyrics[index].text,
                        color = textColor,
                        fontSize = textSize,
                        fontWeight = FontWeight.SemiBold,
                        textAlign = TextAlign.Center,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.fillMaxWidth()
                    )
                }
            } else {
                Text(
                    text = lyrics[index].text,
                    color = textColor,
                    fontSize = textSize,
                    fontWeight = FontWeight.Normal,
                    textAlign = TextAlign.Center,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 3.dp)
                )
            }
        }
    }
}

@Composable
private fun MusicProgress(
    timePos: Double,
    duration: Double,
    onSeekPercent: (Float) -> Unit,
) {
    if (duration <= 0.0) {
        Text(
            text = "直播音频 · 播放中",
            color = Color.White.copy(alpha = 0.55f),
            fontSize = 12.sp
        )
        return
    }
    var dragging by remember { mutableStateOf(false) }
    var dragValue by remember { mutableStateOf(0f) }
    val max = duration.toFloat()
    val current = if (dragging) dragValue else timePos.toFloat().coerceIn(0f, max)
    Column(modifier = Modifier.fillMaxWidth()) {
        Slider(
            value = current,
            onValueChange = {
                dragging = true
                dragValue = it
            },
            onValueChangeFinished = {
                onSeekPercent(dragValue / max * 100f)
                dragging = false
            },
            valueRange = 0f..max,
            modifier = Modifier
                .fillMaxWidth()
                .height(26.dp)
                .tvFocusBorder(),
            colors = SliderDefaults.colors(
                thumbColor = Color.White,
                activeTrackColor = MaterialTheme.colorScheme.primary,
                inactiveTrackColor = Color.White.copy(alpha = 0.22f)
            )
        )
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Text(
                text = formatMusicTime(if (dragging) dragValue.toDouble() else timePos),
                color = Color.White.copy(alpha = 0.62f),
                fontSize = 12.sp
            )
            Text(
                text = formatMusicTime(duration),
                color = Color.White.copy(alpha = 0.62f),
                fontSize = 12.sp
            )
        }
    }
}

@Composable
private fun MusicControls(
    paused: Boolean,
    playMode: MusicPlayMode,
    onPrev: () -> Unit,
    onTogglePlay: () -> Unit,
    onNext: () -> Unit,
    onTogglePlayMode: () -> Unit,
    onStop: () -> Unit,
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(12.dp, Alignment.CenterHorizontally),
        verticalAlignment = Alignment.CenterVertically
    ) {
        IconButton(onClick = onPrev, modifier = Modifier.size(46.dp).tvFocusBorder()) {
            Icon(
                Icons.Default.SkipPrevious,
                contentDescription = "上一首",
                tint = Color.White,
                modifier = Modifier.size(28.dp)
            )
        }
        GlassCircleButton(
            size = 54.dp,
            onClick = onTogglePlay
        ) {
            Icon(
                imageVector = if (paused) Icons.Default.PlayArrow else Icons.Default.Pause,
                contentDescription = if (paused) "播放" else "暂停",
                tint = Color.White,
                modifier = Modifier.size(32.dp)
            )
        }
        IconButton(onClick = onNext, modifier = Modifier.size(46.dp).tvFocusBorder()) {
            Icon(
                Icons.Default.SkipNext,
                contentDescription = "下一首",
                tint = Color.White,
                modifier = Modifier.size(28.dp)
            )
        }
        IconButton(onClick = onStop, modifier = Modifier.size(46.dp).tvFocusBorder()) {
            Icon(
                Icons.Default.Stop,
                contentDescription = "停止",
                tint = Color.White.copy(alpha = 0.86f),
                modifier = Modifier.size(26.dp)
            )
        }
        // 播放模式：手机点击切换，TV 焦点态左右方向键或确认键切换
        GlassCircleButton(
            size = 40.dp,
            onClick = onTogglePlayMode,
            modifier = Modifier.onKeyEvent { event ->
                if (event.type == KeyEventType.KeyDown &&
                    (event.key == Key.DirectionLeft || event.key == Key.DirectionRight)
                ) {
                    onTogglePlayMode()
                    true
                } else {
                    false
                }
            }
        ) {
            Icon(
                imageVector = if (playMode == MusicPlayMode.SHUFFLE) {
                    Icons.Default.Shuffle
                } else {
                    Icons.Default.Repeat
                },
                contentDescription = if (playMode == MusicPlayMode.SHUFFLE) {
                    "随机播放，点击切换为顺序播放"
                } else {
                    "顺序播放，点击切换为随机播放"
                },
                tint = Color.White,
                modifier = Modifier.size(20.dp)
            )
        }
    }
}

/** 本地音频的内嵌标签与封面；网络流 / 无标签时返回 null，由界面回退到文件名与占位图 */
private data class AudioPageMetadata(
    val tags: AudioFileMetadata,
    val cover: ImageBitmap?,
)

@Composable
private fun rememberAudioPageMetadata(url: String, fileLoadSeq: Int): AudioPageMetadata? {
    var info by remember(url, fileLoadSeq) { mutableStateOf<AudioPageMetadata?>(null) }
    LaunchedEffect(url, fileLoadSeq) {
        info = null
        val path = url.removePrefix("file://")
        if (path.isBlank() || !path.startsWith("/")) return@LaunchedEffect
        info = withContext(Dispatchers.IO) {
            val metadata = AudioMetadataReader.readLocal(path, includeCover = true)
                ?: return@withContext null
            val cover = metadata.embeddedCover?.let { bytes ->
                runCatching {
                    val options = BitmapFactory.Options().apply { inSampleSize = 2 }
                    BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options)?.asImageBitmap()
                }.getOrNull()
            }
            AudioPageMetadata(metadata.copy(embeddedCover = null), cover)
        }
    }
    return info
}

private fun formatMusicTime(seconds: Double): String {
    val total = seconds.toLong().coerceAtLeast(0L)
    val m = total / 60
    val s = total % 60
    return "%d:%02d".format(m, s)
}
