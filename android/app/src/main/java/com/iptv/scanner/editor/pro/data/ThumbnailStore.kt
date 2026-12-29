package com.iptv.scanner.editor.pro.data

import android.content.Context
import android.graphics.Bitmap
import android.util.Log
import java.io.File
import java.io.FileOutputStream
import java.security.MessageDigest

/**
 * 频道预览图磁盘缓存：WebP + 单一 index 文件。
 *
 * 改造前是 `url.hashCode().png`：启动时靠 `listFiles()` 逐文件 stat 反查路径，频道上千时
 * 打开列表会卡在主线程 I/O；文件名还随 hashCode 变化（碰撞时互相覆盖），重新生成后
 * Coil 也分不清新旧图。
 *
 * 现在：
 * - 文件名 `<md5(url)>_<rev>.webp`，rev 是写入时刻（毫秒），同一 URL 新图换新文件名，
 *   旧文件在替换时删除，Coil 的缓存键天然失效，不需要额外 epoch 破缓存；
 * - 目录里只有一份 `index.tsv` 记录 `url -> 条目`，启动只读这一份文件，**不逐个 stat**；
 * - 失败条目也写进 index（带次数与下次可重试时间），据此做退避，避免死链每次启动都重扫；
 * - 索引内容用纯文本行保存，解析/序列化在 [ThumbnailIndexText] 里做成纯函数，可离线单测。
 */
object ThumbnailStore {

    private const val TAG = "thumb-store"

    /** 预览图长边：480 与列表宫格 16:9 卡片的解码尺寸一致，避免二次缩放 */
    const val MAX_EDGE = 480

    /** WebP 质量：82 在 480 长边下与 PNG 看不出差别，体积约为 PNG 的 1/5 */
    const val WEBP_QUALITY = 82

    /** 占位图长边：32px 模糊图足够表达「这里将要有一张图」 */
    const val PLACEHOLDER_EDGE = 32

    const val OUTCOME_OK = "ok"

    private const val INDEX_NAME = "index.tsv"

    data class Entry(
        val md5: String,
        val rev: Long,
        val width: Int = 0,
        val height: Int = 0,
        val outcome: String = OUTCOME_OK,
        val attempts: Int = 0,
        val nextAt: Long = 0L,
    ) {
        val isOk: Boolean get() = outcome == OUTCOME_OK
    }

    fun dir(context: Context): File = File(context.cacheDir, "thumbnails")

    fun indexFile(dir: File): File = File(dir, INDEX_NAME)

    fun fileFor(dir: File, md5: String, rev: Long): File = File(dir, "${md5}_$rev.webp")

    fun md5(text: String): String {
        val digest = MessageDigest.getInstance("MD5").digest(text.toByteArray(Charsets.UTF_8))
        val builder = StringBuilder(digest.size * 2)
        for (byte in digest) {
            val value = byte.toInt() and 0xFF
            if (value < 0x10) builder.append('0')
            builder.append(Integer.toHexString(value))
        }
        return builder.toString()
    }

    /** 只读 index；目录/文件不存在时返回空表（不做任何逐文件 stat） */
    fun load(dir: File): MutableMap<String, Entry> {
        val file = indexFile(dir)
        if (!file.exists()) return mutableMapOf()
        return try {
            ThumbnailIndexText.parse(file.readText(Charsets.UTF_8)).toMutableMap()
        } catch (t: Throwable) {
            Log.w(TAG, "index 读取失败，按空索引处理: ${t.message}")
            mutableMapOf()
        }
    }

    /** 写 index：先写临时文件再 rename，避免进程被杀时留下半份索引 */
    fun save(dir: File, index: Map<String, Entry>) {
        if (!dir.exists() && !dir.mkdirs()) return
        val target = indexFile(dir)
        val tmp = File(dir, "$INDEX_NAME.tmp")
        try {
            tmp.writeText(ThumbnailIndexText.encode(index), Charsets.UTF_8)
            if (target.exists() && !target.delete()) Log.w(TAG, "旧 index 删除失败，直接覆盖")
            if (!tmp.renameTo(target)) {
                target.writeText(ThumbnailIndexText.encode(index), Charsets.UTF_8)
                tmp.delete()
            }
        } catch (t: Throwable) {
            Log.w(TAG, "index 写入失败: ${t.message}")
            tmp.delete()
        }
    }

    /** WebP 编码 + 落盘。**必须在 IO 线程调用**（编码是纯 CPU，写盘是阻塞 I/O） */
    fun writeWebp(file: File, bitmap: Bitmap, quality: Int = WEBP_QUALITY): Boolean {
        // WEBP_LOSSY 是 API 30 才有的枚举值，老设备回退到 WEBP（已废弃但行为等价）
        val format = if (android.os.Build.VERSION.SDK_INT >= 30) {
            Bitmap.CompressFormat.WEBP_LOSSY
        } else {
            @Suppress("DEPRECATION")
            Bitmap.CompressFormat.WEBP
        }
        var stream: FileOutputStream? = null
        return try {
            file.parentFile?.mkdirs()
            stream = FileOutputStream(file)
            val ok = bitmap.compress(format, quality, stream)
            stream.flush()
            ok && file.length() > 0
        } catch (t: Throwable) {
            Log.w(TAG, "写 WebP 失败 ${file.name}: ${t.message}")
            file.delete()
            false
        } finally {
            runCatching { stream?.close() }
        }
    }

    /** 失败退避：30s → 2min → 10min → 30min 封顶，避免死链每次启动都重扫 */
    fun backoffMs(attempts: Int): Long = when {
        attempts <= 1 -> 30_000L
        attempts == 2 -> 120_000L
        attempts == 3 -> 600_000L
        else -> 1_800_000L
    }

    /** 该 URL 现在是否允许再探（成功条目不再探；失败条目等退避到期） */
    fun shouldProbe(entry: Entry?, now: Long): Boolean = when {
        entry == null -> true
        entry.isOk -> false
        else -> now >= entry.nextAt
    }
}

/**
 * index 的文本格式（纯函数，便于 JVM 单测）。
 *
 * 一行一个 URL：`md5 \t rev \t width \t height \t outcome \t attempts \t nextAt \t url`。
 * URL 放最后一列（可能含空格与 `\t` 以外的任意字符），解析时限制切分次数，URL 不会被切开。
 */
internal object ThumbnailIndexText {

    private const val VERSION_LINE = "#v1"

    fun encode(index: Map<String, ThumbnailStore.Entry>): String {
        val builder = StringBuilder()
        builder.append(VERSION_LINE).append('\n')
        for ((url, entry) in index) {
            if (url.isEmpty()) continue
            builder.append(entry.md5).append('\t')
                .append(entry.rev).append('\t')
                .append(entry.width).append('\t')
                .append(entry.height).append('\t')
                .append(entry.outcome).append('\t')
                .append(entry.attempts).append('\t')
                .append(entry.nextAt).append('\t')
                .append(url).append('\n')
        }
        return builder.toString()
    }

    fun parse(text: String): Map<String, ThumbnailStore.Entry> {
        val result = LinkedHashMap<String, ThumbnailStore.Entry>()
        for (line in text.lineSequence()) {
            if (line.isEmpty() || line.startsWith("#")) continue
            val parts = line.split('\t', limit = 8)
            if (parts.size < 8) continue
            val rev = parts[1].toLongOrNull() ?: continue
            val url = parts[7]
            if (url.isEmpty()) continue
            result[url] = ThumbnailStore.Entry(
                md5 = parts[0],
                rev = rev,
                width = parts[2].toIntOrNull() ?: 0,
                height = parts[3].toIntOrNull() ?: 0,
                outcome = parts[4].ifEmpty { ThumbnailStore.OUTCOME_OK },
                attempts = parts[5].toIntOrNull() ?: 0,
                nextAt = parts[6].toLongOrNull() ?: 0L,
            )
        }
        return result
    }
}
