package com.iptv.scanner.editor.pro.data

/**
 * 按「字节上限 + 条数上限」双约束的 LRU（纯 Kotlin，无 Android 依赖，便于单测）。
 *
 * Android 自带的 `LruCache` 只能二选一：要么按字节、要么按条数。频道预览图需要两个都要管——
 * 24MB 防止大图把堆顶满，128 条防止大量小图把 LRU 撑成无界缓存。访问顺序用
 * [LinkedHashMap] 的 accessOrder 维护，读写都是 O(1)。
 */
internal class ByteLruCache<K, V>(
    private val maxBytes: Int,
    private val maxEntries: Int,
    private val sizeOf: (K, V) -> Int,
) {

    private val map = object : LinkedHashMap<K, V>(16, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<K, V>): Boolean = false
    }

    private var currentBytes = 0

    val size: Int get() = map.size

    val bytes: Int get() = currentBytes

    @Synchronized
    fun get(key: K): V? = map[key]

    @Synchronized
    fun put(key: K, value: V): V? {
        val removed = map.put(key, value)
        if (removed != null) currentBytes -= sizeOf(key, removed)
        currentBytes += sizeOf(key, value)
        trim()
        return removed
    }

    @Synchronized
    fun remove(key: K): V? {
        val removed = map.remove(key) ?: return null
        currentBytes -= sizeOf(key, removed)
        return removed
    }

    @Synchronized
    fun clear() {
        map.clear()
        currentBytes = 0
    }

    /** 访问顺序最旧的在迭代器头部，超限时从头淘汰 */
    private fun trim() {
        val iterator = map.entries.iterator()
        while ((currentBytes > maxBytes || map.size > maxEntries) && iterator.hasNext()) {
            val entry = iterator.next()
            currentBytes -= sizeOf(entry.key, entry.value)
            iterator.remove()
        }
        if (currentBytes < 0) currentBytes = 0
    }
}
