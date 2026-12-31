package com.iptv.scanner.editor.pro.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/**
 * 更新资产选择策略：用 v50.0.7.30 的真实资产名对照 ABI 匹配，
 * 断言电视（armeabi-v7a）拿到 arm32 包、手机拿到 arm64 包、模拟器拿到 x86_64 包。
 */
class ApkAssetPickTest {

    private val tag = "v50.0.7.30"

    private fun apk(name: String) =
        name to "https://github.com/sumingyd/guangyu/releases/download/$tag/$name"

    private val releaseApks = listOf(
        apk("GuangYu-Android-50.0.7.30-arm32.apk"),
        apk("GuangYu-Android-50.0.7.30-arm64.apk"),
        apk("GuangYu-Android-50.0.7.30-x86_64.apk")
    )

    @Test
    fun abi_of_real_release_names() {
        assertEquals("armeabi-v7a", abiOfAsset("GuangYu-Android-50.0.7.30-arm32.apk"))
        assertEquals("arm64-v8a", abiOfAsset("GuangYu-Android-50.0.7.30-arm64.apk"))
        assertEquals("x86_64", abiOfAsset("GuangYu-Android-50.0.7.30-x86_64.apk"))
        // 历史命名仍然可识别
        assertEquals("arm64-v8a", abiOfAsset("ISEP-Android-arm64-v8a.apk"))
        assertEquals("armeabi-v7a", abiOfAsset("ISEP-Android-armeabi-v7a.apk"))
        // 通用包没有 ABI 后缀
        assertNull(abiOfAsset("GuangYu-Android.apk"))
        assertNull(abiOfAsset("GuangYu-Android-universal.apk"))
    }

    @Test
    fun tv_picks_arm32() {
        val picked = pickAndroidApk(releaseApks, listOf("armeabi-v7a", "armeabi"))
        assertEquals("GuangYu-Android-50.0.7.30-arm32.apk", picked?.first)
    }

    @Test
    fun phone_picks_arm64() {
        val picked = pickAndroidApk(releaseApks, listOf("arm64-v8a", "armeabi-v7a", "armeabi"))
        assertEquals("GuangYu-Android-50.0.7.30-arm64.apk", picked?.first)
    }

    @Test
    fun emulator_picks_x86_64() {
        val picked = pickAndroidApk(releaseApks, listOf("x86_64", "x86"))
        assertEquals("GuangYu-Android-50.0.7.30-x86_64.apk", picked?.first)
    }

    @Test
    fun universal_asset_wins_when_present() {
        val apks = releaseApks + apk("GuangYu-Android-universal.apk")
        val picked = pickAndroidApk(apks, listOf("armeabi-v7a"))
        assertEquals("GuangYu-Android-universal.apk", picked?.first)
    }

    @Test
    fun no_matching_abi_returns_null() {
        val apks = listOf(apk("GuangYu-Android-50.0.7.30-x86.apk"))
        assertNull(pickAndroidApk(apks, listOf("arm64-v8a", "armeabi-v7a")))
    }

    @Test
    fun digest_normalization_accepts_api_format_only() {
        val hex = "39fca7ea228cc6e4bb2e17e7023676835afbcea4f6c3e4efb6c103cca9e35308"
        assertEquals(hex, normalizeSha256Digest("sha256:$hex"))
        assertEquals(hex, normalizeSha256Digest("  SHA256:${hex.uppercase()} "))
        assertNull(normalizeSha256Digest(null))
        assertNull(normalizeSha256Digest(""))
        assertNull(normalizeSha256Digest(hex))
        assertNull(normalizeSha256Digest("sha256:${hex.dropLast(1)}"))
    }
}
