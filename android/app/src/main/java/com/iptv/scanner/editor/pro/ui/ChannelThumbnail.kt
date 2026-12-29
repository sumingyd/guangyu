package com.iptv.scanner.editor.pro.ui

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.blur
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import com.iptv.scanner.editor.pro.data.ThumbnailMemoryCache
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * 频道预览图：32px 模糊占位 + 清晰图淡入。
 *
 * 改造前是 `AsyncImage(file)`：Coil 在解码完成前什么都不画，列表从空到满时每张图都会
 * 「先白块、再突然出现」，滚动到未解码区域也会有同样的一次跳变。这里改成
 * 占位图常驻、清晰图就绪后 180ms 淡入，视觉上不再跳。
 *
 * 数据来源是 [ThumbnailMemoryCache]（24MB/128 条 LRU），键含 revision：
 * 同一 URL 重新生成预览图后 revision 变化，旧图不会贴到新内容上。
 * 读盘与解码都在 IO 线程，主线程只做绘制。
 */
@Composable
internal fun ChannelThumbnail(
    url: String,
    path: String,
    revision: Long,
    modifier: Modifier = Modifier,
    contentDescription: String? = null,
) {
    val key = remember(url, revision) { ThumbnailMemoryCache.key(url, revision) }
    var sharp by remember(key) { mutableStateOf(ThumbnailMemoryCache.sharp(key)) }
    var placeholder by remember(key) { mutableStateOf(ThumbnailMemoryCache.placeholder(key)) }

    LaunchedEffect(key, path) {
        if (sharp != null && placeholder != null) return@LaunchedEffect
        val decoded = withContext(Dispatchers.IO) { ThumbnailMemoryCache.decode(path, key) }
        if (decoded != null) {
            sharp = decoded
            placeholder = ThumbnailMemoryCache.placeholder(key)
        }
    }

    val sharpAlpha by animateFloatAsState(
        targetValue = if (sharp != null) 1f else 0f,
        animationSpec = tween(durationMillis = 180),
        label = "thumb-fade"
    )

    Box(modifier = modifier) {
        placeholder?.let { bitmap ->
            Image(
                bitmap = bitmap.asImageBitmap(),
                contentDescription = null,
                contentScale = ContentScale.Crop,
                // 32px 放大本来就糊；API 31+ 再叠一层高斯模糊，低版本自动忽略
                modifier = Modifier.fillMaxSize().blur(12.dp)
            )
        }
        sharp?.let { bitmap ->
            Image(
                bitmap = bitmap.asImageBitmap(),
                contentDescription = contentDescription,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize().alpha(sharpAlpha)
            )
        }
    }
}
