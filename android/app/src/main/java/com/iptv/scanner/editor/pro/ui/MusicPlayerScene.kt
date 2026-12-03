package com.iptv.scanner.editor.pro.ui

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.media.MediaMetadataRetriever
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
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
import androidx.compose.material.icons.filled.MusicNote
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
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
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
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import kotlin.math.abs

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
    val spectrum by viewModel.audioSpectrum.collectAsState()
    val spectrumError by viewModel.audioSpectrumError.collectAsState()

    // 换台/换曲时重新读取当前 URL 与内嵌封面
    val url = viewModel.getCurrentPlaybackUrl()
    val cover = rememberEmbeddedCover(url, fileLoadSeq)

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

    val title = info.name.ifEmpty { mediaTitle }.ifEmpty { "正在播放" }
    val subtitle = info.group.ifEmpty { if (isTv) "音乐播放" else "音乐" }

    Box(
        modifier = modifier
            .fillMaxSize()
            .background(
                Brush.verticalGradient(
                    listOf(Color(0xFF1D2533), Color(0xFF0C1017))
                )
            )
            // 整页覆盖在视频页之上：吞掉空白区域点击，避免触到下层隐藏的视频手势层
            .pointerInput(Unit) { detectTapGestures { } }
    ) {
        Column(modifier = Modifier.fillMaxSize()) {
            // 顶部栏：返回频道列表 + 曲名
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                IconButton(
                    onClick = onBack,
                    modifier = Modifier.size(40.dp).tvFocusBorder()
                ) {
                    Icon(
                        Icons.AutoMirrored.Filled.ArrowBack,
                        contentDescription = "返回频道列表",
                        tint = Color.White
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
                if (wide) {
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
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .weight(1f),
                                onLoadLrc = {
                                    lrcPicker.launch(arrayOf("text/plain", "application/octet-stream", "*/*"))
                                }
                            )
                            Spacer(modifier = Modifier.height(6.dp))
                            VisualizerBlock(
                                spectrum = spectrum,
                                error = spectrumError,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(48.dp)
                            )
                            Spacer(modifier = Modifier.height(6.dp))
                            MusicProgress(
                                timePos = timePos,
                                duration = duration,
                                onSeekPercent = { viewModel.seekProgress(it) }
                            )
                            Spacer(modifier = Modifier.height(8.dp))
                            MusicControls(
                                paused = paused,
                                onPrev = { viewModel.prevChannel() },
                                onTogglePlay = { viewModel.mpv.togglePause() },
                                onNext = { viewModel.nextChannel() },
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
                        Spacer(modifier = Modifier.height(8.dp))
                        LyricsBlock(
                            lyrics = lyricsLines,
                            currentLine = currentLine,
                            modifier = Modifier
                                .fillMaxWidth()
                                .weight(1f),
                            onLoadLrc = {
                                lrcPicker.launch(arrayOf("text/plain", "application/octet-stream", "*/*"))
                            }
                        )
                        Spacer(modifier = Modifier.height(6.dp))
                        VisualizerBlock(
                            spectrum = spectrum,
                            error = spectrumError,
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(52.dp)
                        )
                        Spacer(modifier = Modifier.height(6.dp))
                        MusicProgress(
                            timePos = timePos,
                            duration = duration,
                            onSeekPercent = { viewModel.seekProgress(it) }
                        )
                        Spacer(modifier = Modifier.height(8.dp))
                        MusicControls(
                            paused = paused,
                            onPrev = { viewModel.prevChannel() },
                            onTogglePlay = { viewModel.mpv.togglePause() },
                            onNext = { viewModel.nextChannel() },
                            onStop = onStop
                        )
                    }
                }
            }
        }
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
    val anchor = if (currentLine >= 0) currentLine else 0
    val start = (anchor - 2).coerceAtLeast(0)
    val end = (anchor + 2).coerceAtMost(lyrics.lastIndex)
    Column(
        modifier = modifier,
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        for (index in start..end) {
            val distance = abs(index - anchor)
            Text(
                text = lyrics[index].text,
                color = when {
                    index == currentLine -> Color.White
                    distance == 1 -> Color.White.copy(alpha = 0.55f)
                    else -> Color.White.copy(alpha = 0.32f)
                },
                fontSize = when {
                    index == currentLine -> 17.sp
                    distance == 1 -> 14.sp
                    else -> 12.sp
                },
                fontWeight = if (index == currentLine) FontWeight.SemiBold else FontWeight.Normal,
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

/** 页内实时频谱（对应 PC 端覆盖在 video_frame 上的 AudioVisualWidget） */
@Composable
private fun VisualizerBlock(
    spectrum: FloatArray,
    error: String,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(12.dp))
            .background(Color.White.copy(alpha = 0.06f)),
        contentAlignment = Alignment.Center
    ) {
        if (error.isNotEmpty()) {
            Text(
                text = error,
                color = Color.White.copy(alpha = 0.5f),
                fontSize = 11.sp,
                textAlign = TextAlign.Center,
                modifier = Modifier.padding(horizontal = 12.dp)
            )
        } else {
            SpectrumCanvas(
                spectrum = spectrum,
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = 10.dp, vertical = 6.dp)
            )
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
    onPrev: () -> Unit,
    onTogglePlay: () -> Unit,
    onNext: () -> Unit,
    onStop: () -> Unit,
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(18.dp, Alignment.CenterHorizontally),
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
        IconButton(
            onClick = onTogglePlay,
            modifier = Modifier
                .size(54.dp)
                .clip(CircleShape)
                .background(Color.White.copy(alpha = 0.16f))
                .tvFocusBorder()
        ) {
            Icon(
                imageVector = if (paused) Icons.Default.PlayArrow else Icons.Default.Pause,
                contentDescription = if (paused) "播放" else "暂停",
                tint = Color.White,
                modifier = Modifier.size(34.dp)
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
    }
}

/** 读取本地音频文件的内嵌封面；网络流 / 无封面时返回 null，由界面显示音符占位图 */
@Composable
private fun rememberEmbeddedCover(url: String, fileLoadSeq: Int): ImageBitmap? {
    var cover by remember(url, fileLoadSeq) { mutableStateOf<ImageBitmap?>(null) }
    LaunchedEffect(url, fileLoadSeq) {
        cover = null
        val path = url.removePrefix("file://")
        if (path.isBlank() || !path.startsWith("/")) return@LaunchedEffect
        cover = withContext(Dispatchers.IO) {
            runCatching {
                if (!File(path).isFile) return@runCatching null
                val retriever = MediaMetadataRetriever()
                try {
                    retriever.setDataSource(path)
                    val bytes = retriever.embeddedPicture ?: return@runCatching null
                    val options = BitmapFactory.Options().apply { inSampleSize = 2 }
                    BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options)?.asImageBitmap()
                } finally {
                    retriever.release()
                }
            }.getOrNull()
        }
    }
    return cover
}

private fun formatMusicTime(seconds: Double): String {
    val total = seconds.toLong().coerceAtLeast(0L)
    val m = total / 60
    val s = total % 60
    return "%d:%02d".format(m, s)
}
