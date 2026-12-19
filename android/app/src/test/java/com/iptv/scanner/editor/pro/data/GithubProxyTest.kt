package com.iptv.scanner.editor.pro.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * GithubProxy 的纯逻辑测试：订阅源/EPG/台标都走这里改写 URL，
 * 改写错了会直接导致源加载失败或重复套代理。
 */
class GithubProxyTest {

    private val proxy = "gh-proxy.com"

    @Test
    fun `非 GitHub 地址即使开启代理也原样返回`() {
        val url = "http://192.168.50.18:20231/rtp/239.21.2.152:5002?fcc=150.138.8.132:8027"
        assertEquals(url, GithubProxy.rewrite(url, true, proxy))
        assertFalse(GithubProxy.isGithubUrl(url))
    }

    @Test
    fun `GitHub 地址在开启代理时加上前缀`() {
        val url = "https://raw.githubusercontent.com/sumingyd/xml/main/epg.xml.gz"
        assertTrue(GithubProxy.isGithubUrl(url))
        assertEquals("https://gh-proxy.com/$url", GithubProxy.rewrite(url, true, proxy))
    }

    @Test
    fun `关闭代理或代理前缀为空时原样返回`() {
        val url = "https://raw.githubusercontent.com/sumingyd/xml/main/epg.xml.gz"
        assertEquals(url, GithubProxy.rewrite(url, false, proxy))
        assertEquals(url, GithubProxy.rewrite(url, true, "   "))
    }

    @Test
    fun `已经是代理地址时不重复拼接`() {
        val url = "https://gh-proxy.com/https://raw.githubusercontent.com/sumingyd/xml/main/epg.xml.gz"
        assertEquals(url, GithubProxy.rewrite(url, true, proxy))
    }

    @Test
    fun `代理前缀带协议与斜杠时会被归一化`() {
        val url = "https://github.com/sumingyd/guangyu/raw/main/README.md"
        assertEquals(
            "https://gh-proxy.com/$url",
            GithubProxy.rewrite(url, true, " HTTPS://gh-proxy.com/ ")
        )
    }
}
