package com.iptv.scanner.editor.pro.player

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Test

/**
 * HLG 推断缓存的纯逻辑测试：键必须覆盖所有影响结论的输入，
 * 少一个字段就会把不同片源的结论串用（表现为徽章/滤镜错位）。
 */
class HlgInferenceCacheTest {

    private fun key(
        cache: HlgInferenceCache,
        prim: String = "bt2020",
        cm: String = "bt2020nc",
        gamma: String = "arib-std-b67",
        fmt: String = "yuv420p10",
        mode: String = "auto",
        override: String = "",
    ) = cache.keyOf(prim, cm, gamma, fmt, mode, override)

    private val decision = HlgInference(
        ok = true,
        applies = true,
        hit = true,
        tier = "normal",
        mode = "auto",
        bitDepth = 10,
        reasonText = "bt2020+hlg",
    )

    @Test
    fun `键对每个输入字段敏感`() {
        val cache = HlgInferenceCache()
        val base = key(cache)
        assertNotEquals(base, key(cache, prim = "bt709"))
        assertNotEquals(base, key(cache, cm = "bt709"))
        assertNotEquals(base, key(cache, gamma = "pq"))
        assertNotEquals(base, key(cache, fmt = "yuv420p"))
        assertNotEquals(base, key(cache, mode = "never"))
        assertNotEquals(base, key(cache, override = "compat"))
    }

    @Test
    fun `键忽略大小写与首尾空格`() {
        val cache = HlgInferenceCache()
        assertEquals(
            key(cache),
            cache.keyOf(" BT2020 ", "bt2020nc", "ARIB-STD-B67", " YUV420P10", "auto", ""),
        )
    }

    @Test
    fun `写入后可命中且返回同一份结论`() {
        val cache = HlgInferenceCache()
        val k = key(cache)
        assertNull(cache[k])
        cache.put(k, decision)
        assertSame(decision, cache[k])
        assertEquals(1, cache.size)
    }

    @Test
    fun `超出容量按最久未使用淘汰`() {
        val cache = HlgInferenceCache(capacity = 2)
        val k1 = key(cache, prim = "bt709")
        val k2 = key(cache, prim = "bt2020")
        val k3 = key(cache, prim = "smpte170m")
        cache.put(k1, decision)
        cache.put(k2, decision)
        // 访问 k1 让它变成最近使用，随后写入 k3 应淘汰 k2
        cache[k1]
        cache.put(k3, decision)
        assertEquals(2, cache.size)
        assertNull(cache[k2])
        assertSame(decision, cache[k1])
        assertSame(decision, cache[k3])
    }

    @Test
    fun `同键重复写入只保留一份`() {
        val cache = HlgInferenceCache(capacity = 4)
        val k = key(cache)
        cache.put(k, decision)
        cache.put(k, decision.copy(applies = false))
        assertEquals(1, cache.size)
        assertEquals(false, cache[k]?.applies)
    }

    @Test
    fun `桥接失败结论也能缓存，避免反复重试`() {
        val cache = HlgInferenceCache()
        val k = key(cache, gamma = "")
        cache.put(k, HlgInference.FAILED)
        assertEquals(false, cache[k]?.ok)
        assertEquals(false, cache[k]?.applies)
    }
}
