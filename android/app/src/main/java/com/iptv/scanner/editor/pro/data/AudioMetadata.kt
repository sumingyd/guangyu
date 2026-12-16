package com.iptv.scanner.editor.pro.data

import android.media.MediaMetadataRetriever
import java.io.File

/** 本地音频文件的内嵌标签；字段为空表示文件没有对应标签。 */
data class AudioFileMetadata(
    val title: String? = null,
    val artist: String? = null,
    val album: String? = null,
    val durationMs: Long = 0L,
    val embeddedCover: ByteArray? = null,
)

/**
 * 读取本地音频文件的内嵌标签。
 *
 * 只处理本地文件；网络流和 content:// 交给调用方先落到本地缓存。
 * 读取失败时返回 null，由调用方回退到文件名。
 */
object AudioMetadataReader {
    fun readLocal(pathOrUrl: String, includeCover: Boolean = false): AudioFileMetadata? {
        val raw = pathOrUrl.removePrefix("file://")
        if (raw.isBlank()) return null
        if (raw.startsWith("http://") || raw.startsWith("https://") || raw.startsWith("content://")) {
            return null
        }
        val file = File(raw)
        if (!file.isFile) return null

        val retriever = MediaMetadataRetriever()
        return try {
            retriever.setDataSource(file.absolutePath)
            AudioFileMetadata(
                title = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_TITLE).tagValue(),
                artist = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ARTIST).tagValue(),
                album = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ALBUM).tagValue(),
                durationMs = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)
                    ?.toLongOrNull() ?: 0L,
                embeddedCover = if (includeCover) retriever.embeddedPicture else null,
            )
        } catch (_: Throwable) {
            null
        } finally {
            runCatching { retriever.release() }
        }
    }

    /** 读取 SAF content:// 音频的内嵌标签：直接用 Uri 作为数据源，不落盘拷贝 */
    fun readUri(
        context: android.content.Context,
        uri: android.net.Uri,
        includeCover: Boolean = false,
    ): AudioFileMetadata? {
        if (uri.scheme != "content") return null
        val retriever = MediaMetadataRetriever()
        return try {
            retriever.setDataSource(context, uri)
            AudioFileMetadata(
                title = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_TITLE).tagValue(),
                artist = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ARTIST).tagValue(),
                album = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ALBUM).tagValue(),
                durationMs = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)
                    ?.toLongOrNull() ?: 0L,
                embeddedCover = if (includeCover) retriever.embeddedPicture else null,
            )
        } catch (_: Throwable) {
            null
        } finally {
            runCatching { retriever.release() }
        }
    }
}

/** 内嵌标题优先，其次清洗后的文件名；都为空时用兜底文案。 */
fun audioDisplayName(
    metadata: AudioFileMetadata?,
    fallbackFileName: String,
    fallback: String = "",
): String = metadata?.title?.takeIf { it.isNotBlank() }
    ?: cleanMediaTitle(fallbackFileName).ifBlank { fallback }

/**
 * 把文件名清洗成可展示的标题：
 * - 去掉目录、扩展名和查询串；
 * - 下划线转空格并压缩空白；
 * - 去掉 “01 - / Track 01 / [01] / (01)” 这类常见序号前缀。
 */
fun cleanMediaTitle(fileName: String): String {
    var name = fileName
        .substringBefore('?')
        .substringBefore('#')
        .substringAfterLast('/')
        .substringAfterLast('\\')
        .trim()
    val dot = name.lastIndexOf('.')
    val ext = if (dot > 0) name.substring(dot + 1).lowercase() else ""
    if (dot > 0 && ext in MEDIA_EXTENSIONS) {
        name = name.substring(0, dot)
    }
    if (CACHE_FILE_NAME.matches(name)) return ""
    name = name.replace('_', ' ').trim()
    while (true) {
        val stripped = TRACK_PREFIX.replaceFirst(name, "").trim()
        if (stripped == name) break
        name = stripped
    }
    return name.replace(WHITESPACE, " ").trim()
}

private val CACHE_FILE_NAME = Regex("""(?i)^(local_media|local_video)_\d+$""")
private val WHITESPACE = Regex("""\s+""")
private val MEDIA_EXTENSIONS = setOf(
    "mp3", "flac", "wav", "aac", "ogg", "opus", "wma", "m4a", "ape", "alac",
    "wv", "tta", "dts", "ac3", "mid", "midi",
    "mp4", "mkv", "webm", "avi", "mov", "ts", "m2ts", "mts", "flv", "rmvb", "rm",
)

private val TRACK_PREFIX = Regex(
    """^\s*(?:(?:track|disc|cd)\s*\d{1,3}\s*[-_.、:]?\s*|\[\s*\d{1,3}(?:\s*[-./]\s*\d{1,3})?\s*\]\s*|\(\s*\d{1,3}\s*\)\s*|\d{1,3}\s*[-_.、:]\s*|0\d{1,2}\s+)""",
    RegexOption.IGNORE_CASE,
)

private fun String?.tagValue(): String? = this
    ?.replace("\u0000", "")
    ?.trim()
    ?.takeIf { it.isNotEmpty() }
