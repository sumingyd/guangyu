package com.iptv.scanner.editor.pro.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 更新链路通道选择：加速优先、加速失败回落直连、两条都不通时的用户提示。
 * 只测纯逻辑，不联网也不依赖 Android API。
 */
class GithubChannelPlanTest {

    private val api = "https://api.github.com/repos/sumingyd/guangyu/releases/latest"
    private val apk =
        "https://github.com/sumingyd/guangyu/releases/download/v50.0.7.30/GuangYu-Android-50.0.7.30-arm32.apk"

    @Test
    fun plan_prefers_proxy_then_direct() {
        val plan = githubChannelPlan(api, true, "gh-proxy.com")
        assertEquals(2, plan.size)
        assertEquals(GithubChannel.PROXY, plan[0].channel)
        assertEquals("https://gh-proxy.com/$api", plan[0].url)
        assertEquals(GithubChannel.DIRECT, plan[1].channel)
        assertEquals(api, plan[1].url)
    }

    @Test
    fun plan_direct_only_when_proxy_disabled() {
        val plan = githubChannelPlan(api, false, "gh-proxy.com")
        assertEquals(1, plan.size)
        assertEquals(GithubChannel.DIRECT, plan[0].channel)
    }

    @Test
    fun plan_direct_only_when_proxy_blank() {
        // 用户把加速地址清空时应直接走直连，而不是拼出一个坏地址
        assertEquals(listOf(GithubChannel.DIRECT), githubChannelPlan(api, true, "  ").map { it.channel })
    }

    @Test
    fun plan_skips_non_github_url() {
        val plan = githubChannelPlan("https://example.com/release.json", true, "gh-proxy.com")
        assertEquals(1, plan.size)
        assertEquals(GithubChannel.DIRECT, plan[0].channel)
    }

    @Test
    fun plan_empty_url_has_no_channel() {
        assertTrue(githubChannelPlan("", true, "gh-proxy.com").isEmpty())
    }

    @Test
    fun proxy_success_reports_proxy_channel() {
        val plan = githubChannelPlan(api, true, "gh-proxy.com")
        val result = fetchThroughChannels(plan) { "{}" }
        assertTrue(result.viaProxy)
        assertEquals(GithubChannel.PROXY, result.channel)
        assertEquals(1, result.attempts.size)
    }

    @Test
    fun proxy_failure_falls_back_to_direct() {
        val plan = githubChannelPlan(apk, true, "gh-proxy.com")
        val result = fetchThroughChannels(plan) { target ->
            if (target.channel == GithubChannel.PROXY) {
                throw java.io.IOException("HTTP 403")
            }
            "asset-bytes"
        }
        assertEquals("asset-bytes", result.body)
        assertEquals(GithubChannel.DIRECT, result.channel)
        assertFalse(result.viaProxy)
        assertEquals(2, result.attempts.size)
        assertEquals("HTTP 403", result.attempts[0].error)
        assertNull(result.attempts[1].error)
    }

    @Test
    fun empty_body_also_counts_as_failure() {
        val plan = githubChannelPlan(api, true, "gh-proxy.com")
        val result = fetchThroughChannels(plan) { target ->
            if (target.channel == GithubChannel.PROXY) "  " else null
        }
        assertNull(result.body)
        assertEquals(2, result.attempts.size)
        assertTrue(result.attempts.all { it.error != null })
    }

    @Test
    fun both_channels_failing_gives_readable_hint() {
        val plan = githubChannelPlan(api, true, "gh-proxy.com")
        val result = fetchThroughChannels(plan) { throw java.io.IOException("timeout") }
        assertNull(result.body)
        val hint = channelFailureHint(plan, result)
        assertTrue(hint.contains("加速通道与直连都连不上 GitHub"))
        assertTrue(hint.contains("加速：timeout"))
        assertTrue(hint.contains("直连：timeout"))
        assertTrue(hint.contains("换一个加速地址"))
    }

    @Test
    fun hint_when_proxy_disabled_suggests_enabling_it() {
        val plan = githubChannelPlan(api, false, "gh-proxy.com")
        val result = fetchThroughChannels(plan) { null }
        val hint = channelFailureHint(plan, result)
        assertTrue(hint.contains("开启加速"))
        assertFalse(hint.contains("加速通道与直连都连不上"))
    }
}
