package com.iptv.scanner.editor.pro.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 预览图缓存的两个纯逻辑部分：
 * - 双上限 LRU（字节 + 条数）——防止大图撑爆堆、也防止小图把缓存撑成无界；
 * - index.tsv 的序列化/解析——启动只读这一份文件，解析错了整屏预览图都会丢。
 */
class ThumbnailCacheTest {

    @Test
    fun `LRU 超出条数上限时淘汰最久未使用`() {
        val cache = ByteLruCache<String, String>(maxBytes = 1_000, maxEntries = 2) { _, v -> v.length }
        cache.put("a", "1")
        cache.put("b", "2")
        // 访问 a，让 b 变成最久未使用
        assertEquals("1", cache.get("a"))
        cache.put("c", "3")
        assertNull("b 应被淘汰", cache.get("b"))
        assertEquals("1", cache.get("a"))
        assertEquals("3", cache.get("c"))
    }

    @Test
    fun `LRU 超出字节上限时按访问顺序淘汰`() {
        val cache = ByteLruCache<String, String>(maxBytes = 10, maxEntries = 100) { _, v -> v.length }
        cache.put("a", "12345")
        cache.put("b", "12345")
        assertEquals(10, cache.bytes)
        cache.put("c", "12345")
        // 总字节 15 > 10：淘汰最旧的 a
        assertNull(cache.get("a"))
        assertEquals(10, cache.bytes)
        assertEquals(2, cache.size)
    }

    @Test
    fun `同键覆盖不重复计字节`() {
        val cache = ByteLruCache<String, String>(maxBytes = 100, maxEntries = 10) { _, v -> v.length }
        cache.put("a", "12345")
        cache.put("a", "123")
        assertEquals(3, cache.bytes)
        assertEquals("123", cache.get("a"))
    }

    @Test
    fun `index 序列化与解析可往返`() {
        val index = linkedMapOf(
            "http://a/1.ts" to ThumbnailStore.Entry("md5a", 100L, 1920, 1080, ThumbnailStore.OUTCOME_OK),
            "http://b/2.ts" to ThumbnailStore.Entry("md5b", 200L, 0, 0, "no_media", 3, 999L),
        )
        val parsed = ThumbnailIndexText.parse(ThumbnailIndexText.encode(index))
        assertEquals(2, parsed.size)
        assertEquals(index["http://a/1.ts"], parsed["http://a/1.ts"])
        assertEquals(index["http://b/2.ts"], parsed["http://b/2.ts"])
    }

    @Test
    fun `URL 带空格与制表符以外字符也能原样读回`() {
        val url = "http://example.com/a b/c.m3u8?x=1&y=2"
        val index = mapOf(url to ThumbnailStore.Entry("m", 1L))
        val parsed = ThumbnailIndexText.parse(ThumbnailIndexText.encode(index))
        assertEquals("m", parsed[url]?.md5)
    }

    @Test
    fun `损坏行被跳过而不是整份索引失效`() {
        val text = "#v1\nbad-line\nm\t1\t0\t0\tok\t0\t0\thttp://ok/1.ts\n"
        val parsed = ThumbnailIndexText.parse(text)
        assertEquals(1, parsed.size)
        assertTrue(parsed.containsKey("http://ok/1.ts"))
    }

    @Test
    fun `失败条目按退避时间判断是否可重试`() {
        val now = 1_000_000L
        assertTrue(ThumbnailStore.shouldProbe(null, now))
        // 成功条目不再探测
        val ok = ThumbnailStore.Entry("m", 1L)
        assertTrue(!ThumbnailStore.shouldProbe(ok, now))
        // 失败条目未到 nextAt 不探测
        val failed = ThumbnailStore.Entry("m", 0L, outcome = "timeout", attempts = 1, nextAt = now + 1)
        assertTrue(!ThumbnailStore.shouldProbe(failed, now))
        assertTrue(ThumbnailStore.shouldProbe(failed, now + 1))
        // 退避递增且封顶
        assertEquals(30_000L, ThumbnailStore.backoffMs(1))
        assertEquals(120_000L, ThumbnailStore.backoffMs(2))
        assertEquals(1_800_000L, ThumbnailStore.backoffMs(9))
    }
}
