package com.iptv.scanner.editor.pro.data

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import kotlin.math.max

/**
 * 预览图内存缓存（两层）：
 * - 清晰图：按 24MB / 128 条双上限的 LRU，键含 `url + revision + maxEdge`；
 *    revision 变了（重新生成或换源）旧键自然失效，不会把上一次的图贴到新频道上；
 * - 占位图：32px 模糊小图，单独一个小 LRU（体积可以忽略），清晰图还没解码出来时先顶上，
 *   避免列表滚动时出现「白块 → 突然出图」的跳变。
 *
 * 所有方法都是同步的：解码属于位图处理，**只能在 IO 线程调用**（[decode] 会读盘并解码）。
 */
object ThumbnailMemoryCache {

    private const val MAX_BYTES = 24 * 1024 * 1024
    private const val MAX_ENTRIES = 128
    private const val PLACEHOLDER_MAX_BYTES = 2 * 1024 * 1024

    private val sharpCache = ByteLruCache<String, Bitmap>(MAX_BYTES, MAX_ENTRIES) { _, bitmap ->
        bitmap.byteCount
    }

    private val placeholderCache =
        ByteLruCache<String, Bitmap>(PLACEHOLDER_MAX_BYTES, MAX_ENTRIES) { _, bitmap -> bitmap.byteCount }

    fun key(url: String, revision: Long, maxEdge: Int = ThumbnailStore.MAX_EDGE): String =
        "$url@$revision@$maxEdge"

    fun sharp(key: String): Bitmap? = sharpCache.get(key)

    fun placeholder(key: String): Bitmap? = placeholderCache.get(key)

    /** 把已解码的清晰图放进缓存，同时生成 32px 模糊占位图（省一次读盘） */
    fun put(key: String, bitmap: Bitmap) {
        sharpCache.put(key, bitmap)
        placeholderCache.put(key, blurredThumbnail(bitmap))
    }

    /**
     * 读盘 + 解码 + 建占位图。**必须在 IO 线程调用**。
     * 文件不存在或解码失败返回 null（调用方保留占位/台标兜底）。
     */
    fun decode(path: String, key: String): Bitmap? {
        sharpCache.get(key)?.let { return it }
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(path, bounds)
        if (bounds.outWidth <= 0 || bounds.outHeight <= 0) return null
        val options = BitmapFactory.Options().apply {
            inSampleSize = sampleSizeFor(bounds.outWidth, bounds.outHeight, ThumbnailStore.MAX_EDGE)
            inPreferredConfig = Bitmap.Config.ARGB_8888
        }
        val bitmap = BitmapFactory.decodeFile(path, options) ?: return null
        put(key, bitmap)
        return bitmap
    }

    fun clear() {
        sharpCache.clear()
        placeholderCache.clear()
    }

    /** 命中界面 maxEdge 的最小 2 的幂采样因子（APTV 同一策略：按界面尺寸解，不整图解码） */
    fun sampleSizeFor(width: Int, height: Int, maxEdge: Int): Int {
        if (width <= 0 || height <= 0 || maxEdge <= 0) return 1
        var sample = 1
        var longest = max(width, height)
        while (longest / 2 >= maxEdge) {
            longest /= 2
            sample *= 2
        }
        return sample
    }

    private fun blurredThumbnail(bitmap: Bitmap): Bitmap {
        val edge = ThumbnailStore.PLACEHOLDER_EDGE
        val ratio = edge.toFloat() / max(bitmap.width, bitmap.height).coerceAtLeast(1)
        val width = max(1, (bitmap.width * ratio).toInt())
        val height = max(1, (bitmap.height * ratio).toInt())
        val small = Bitmap.createScaledBitmap(bitmap, width, height, true)
        val blurred = boxBlur(small, 1)
        if (small !== blurred) small.recycle()
        return blurred
    }

    /** 32px 图上的 3x3 均值模糊：足够让占位图「糊成一片」，成本可以忽略 */
    private fun boxBlur(source: Bitmap, radius: Int): Bitmap {
        val width = source.width
        val height = source.height
        if (width < 3 || height < 3) return source
        val pixels = IntArray(width * height)
        source.getPixels(pixels, 0, width, 0, 0, width, height)
        val output = IntArray(width * height)
        for (y in 0 until height) {
            for (x in 0 until width) {
                var r = 0
                var g = 0
                var b = 0
                var count = 0
                for (dy in -radius..radius) {
                    val sy = (y + dy).coerceIn(0, height - 1)
                    for (dx in -radius..radius) {
                        val sx = (x + dx).coerceIn(0, width - 1)
                        val pixel = pixels[sy * width + sx]
                        r += (pixel shr 16) and 0xFF
                        g += (pixel shr 8) and 0xFF
                        b += pixel and 0xFF
                        count++
                    }
                }
                output[y * width + x] =
                    (0xFF shl 24) or ((r / count) shl 16) or ((g / count) shl 8) or (b / count)
            }
        }
        return Bitmap.createBitmap(output, width, height, Bitmap.Config.ARGB_8888)
    }
}
