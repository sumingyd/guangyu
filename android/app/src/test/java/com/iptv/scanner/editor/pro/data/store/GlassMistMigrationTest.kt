package com.iptv.scanner.editor.pro.data.store

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * 「雾面」合并旧的「霜层强度」与「染色浓淡」后的读值规则。
 *
 * 只测纯函数：键是否存在由 store 判断，取值顺序在这里固定下来，
 * 保证升级后雾面继承旧的霜层强度、不会突然变浓或变淡。
 */
class GlassMistMigrationTest {

    @Test
    fun `stored mist value wins over the legacy frost value`() {
        assertEquals(60, PlayerSettingsStore.glassMistValue(60, 40))
    }

    @Test
    fun `legacy frost value is inherited when the mist key is absent`() {
        assertEquals(40, PlayerSettingsStore.glassMistValue(null, 40))
        assertEquals(0, PlayerSettingsStore.glassMistValue(null, 0))
        assertEquals(100, PlayerSettingsStore.glassMistValue(null, 100))
    }

    @Test
    fun `first install falls back to the tuned default`() {
        assertEquals(100, PlayerSettingsStore.glassMistValue(null, null))
    }

    @Test
    fun `out of range values are clamped`() {
        assertEquals(0, PlayerSettingsStore.glassMistValue(-20, null))
        assertEquals(100, PlayerSettingsStore.glassMistValue(null, 300))
    }
}
