package com.iptv.scanner.editor.pro.ui

import android.graphics.BitmapFactory
import android.media.MediaMetadataRetriever
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.material.icons.filled.GraphicEq
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material.icons.filled.Subtitles
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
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
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

/**
 * 音乐播放界面（PC 端音频可视化的 Android 对应实现）。
 *
 * 纯音频内容在 mpv 里没有画面，只显示黑色 Surface；这里用封面 + 曲名 +
 * 进度 + 播放控制铺满视频区域，竖屏 / 横屏 / 分屏 / TV 全屏共用。
 * [compact] 用于竖屏 16:9 视频窗口，尺寸更紧凑。
 */
@Composable
internal fun MusicPlayerScene(
    viewModel: AppViewModel,
    compact: Boolean = false,
    modifier: Modifier = Modifier,
) {
    val info by viewModel.channelDisplayInfo.collectAsState()
    val mediaTitle by viewModel.mpv.mediaTitle.collectAsState()
    val timePos by viewModel.mpv.timePos.collectAsState()
    val duration by viewModel.mpv.duration.collectAsState()
    val paused by viewModel.mpv.paused.collectAsState()
    val fileLoadSeq by viewModel.fileLoadSeq.collectAsState()

    // 换台/换曲时重新读取当前 URL 与内嵌封面
    val url = viewModel.getCurrentPlaybackUrl()
    val cover = rememberEmbeddedCover(url, fileLoadSeq)

    val title = info.name.ifEmpty { mediaTitle }.ifEmpty { "正在播放" }
    val subtitle = info.group.ifEmpty { "音乐" }

    Box(
        modifier = modifier
            .fillMaxSize()
            .background(
                Brush.verticalGradient(
                    listOf(Color(0xFF1D2533), Color(0xFF0C1017))
                )
            )
    ) {
        if (compact) {
            Row(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = 12.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                CoverArt(cover = cover, size = 76.dp, cornerRadius = 10.dp)
                Spacer(modifier = Modifier.width(12.dp))
                Column(modifier = Modifier.weight(1f)) {
                    MusicTitle(title = title, subtitle = subtitle, compact = true)
                    Spacer(modifier = Modifier.height(4.dp))
                    MusicProgress(
                        timePos = timePos,
                        duration = duration,
                        compact = true,
                        onSeekPercent = { viewModel.seekProgress(it) }
                    )
                    MusicControls(
                        paused = paused,
                        compact = true,
                        onPrev = { viewModel.prevChannel() },
                        onTogglePlay = { viewModel.mpv.togglePause() },
                        onNext = { viewModel.nextChannel() },
                        onLyrics = null,
                        onVisualizer = null
                    )
                }
            }
        } else {
            androidx.compose.foundation.layout.BoxWithConstraints(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = 24.dp, vertical = 12.dp)
            ) {
                // 横屏/分屏高度有限时按可用高度收缩封面，避免控件被挤出屏幕
                val coverSize = minOf(180.dp, maxHeight * 0.42f).coerceAtLeast(64.dp)
                Column(
                    modifier = Modifier.fillMaxSize(),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.Center
                ) {
                    CoverArt(cover = cover, size = coverSize, cornerRadius = 16.dp)
                    Spacer(modifier = Modifier.height(14.dp))
                    MusicTitle(title = title, subtitle = subtitle, compact = false)
                    Spacer(modifier = Modifier.height(10.dp))
                    Box(modifier = Modifier.fillMaxWidth(0.62f)) {
                        MusicProgress(
                            timePos = timePos,
                            duration = duration,
                            compact = false,
                            onSeekPercent = { viewModel.seekProgress(it) }
                        )
                    }
                    Spacer(modifier = Modifier.height(6.dp))
                    MusicControls(
                        paused = paused,
                        compact = false,
                        onPrev = { viewModel.prevChannel() },
                        onTogglePlay = { viewModel.mpv.togglePause() },
                        onNext = { viewModel.nextChannel() },
                        onLyrics = { viewModel.toggleLyricsPanel() },
                        onVisualizer = { viewModel.toggleAudioVisualizer() }
                    )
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
private fun MusicTitle(title: String, subtitle: String, compact: Boolean) {
    Column(modifier = Modifier.fillMaxWidth()) {
        Text(
            text = title,
            color = Color.White,
            fontSize = if (compact) 15.sp else 24.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
        Text(
            text = subtitle,
            color = Color.White.copy(alpha = 0.62f),
            fontSize = if (compact) 11.sp else 14.sp,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

@Composable
private fun MusicProgress(
    timePos: Double,
    duration: Double,
    compact: Boolean,
    onSeekPercent: (Float) -> Unit,
) {
    if (duration <= 0.0) {
        Text(
            text = if (compact) "音频播放中" else "直播音频 · 播放中",
            color = Color.White.copy(alpha = 0.55f),
            fontSize = if (compact) 10.sp else 12.sp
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
                .height(if (compact) 20.dp else 28.dp)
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
                fontSize = if (compact) 10.sp else 12.sp
            )
            Text(
                text = formatMusicTime(duration),
                color = Color.White.copy(alpha = 0.62f),
                fontSize = if (compact) 10.sp else 12.sp
            )
        }
    }
}

@Composable
private fun MusicControls(
    paused: Boolean,
    compact: Boolean,
    onPrev: () -> Unit,
    onTogglePlay: () -> Unit,
    onNext: () -> Unit,
    onLyrics: (() -> Unit)?,
    onVisualizer: (() -> Unit)?,
) {
    val iconSize = if (compact) 20.dp else 28.dp
    val buttonSize = if (compact) 30.dp else 46.dp
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(if (compact) 6.dp else 14.dp, Alignment.CenterHorizontally),
        verticalAlignment = Alignment.CenterVertically
    ) {
        IconButton(onClick = onPrev, modifier = Modifier.size(buttonSize).tvFocusBorder()) {
            Icon(Icons.Default.SkipPrevious, contentDescription = "上一个", tint = Color.White, modifier = Modifier.size(iconSize))
        }
        IconButton(
            onClick = onTogglePlay,
            modifier = Modifier
                .size(if (compact) 34.dp else 54.dp)
                .clip(CircleShape)
                .background(Color.White.copy(alpha = 0.16f))
                .tvFocusBorder()
        ) {
            Icon(
                imageVector = if (paused) Icons.Default.PlayArrow else Icons.Default.Pause,
                contentDescription = if (paused) "播放" else "暂停",
                tint = Color.White,
                modifier = Modifier.size(if (compact) 24.dp else 34.dp)
            )
        }
        IconButton(onClick = onNext, modifier = Modifier.size(buttonSize).tvFocusBorder()) {
            Icon(Icons.Default.SkipNext, contentDescription = "下一个", tint = Color.White, modifier = Modifier.size(iconSize))
        }
        if (onLyrics != null) {
            IconButton(onClick = onLyrics, modifier = Modifier.size(buttonSize).tvFocusBorder()) {
                Icon(Icons.Default.Subtitles, contentDescription = "歌词", tint = Color.White.copy(alpha = 0.86f), modifier = Modifier.size(iconSize))
            }
        }
        if (onVisualizer != null) {
            IconButton(onClick = onVisualizer, modifier = Modifier.size(buttonSize).tvFocusBorder()) {
                Icon(Icons.Default.GraphicEq, contentDescription = "音频可视化", tint = Color.White.copy(alpha = 0.86f), modifier = Modifier.size(iconSize))
            }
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
