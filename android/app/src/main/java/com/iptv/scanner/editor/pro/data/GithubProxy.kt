package com.iptv.scanner.editor.pro.data

import java.net.URI

/**
 * GitHub 加速代理 URL 改写（与 Python 端 utils/github_proxy.py 保持同一套规则）。
 *
 * 只改写 GitHub 相关域名，其余地址（用户自己的订阅源、EPG 源、播放地址）保持原样。
 */
object GithubProxy {

    const val DEFAULT_PROXY = "gh-proxy.com"

    /**
     * 与 Python 端 utils/github_proxy.PROXY_LIST 保持一致（顺序也一致）；
     * Python 不可用时作为兜底展示。
     * 前段为 raw 与 api.github.com 均可用、raw 较快的条目；
     * 末尾为下载较慢、易超时以及待国内复测（当前 429 / Cloudflare 1027）的条目。
     */
    val PROXY_LIST = listOf(
        "cdn.akaere.online",
        "cdn.gh-proxy.com",
        "gh-proxy.com",
        "gh.noki.icu",
        "gh.sixyin.com",
        "ghproxy.monkeyray.net",
        "cfgh.ikgy.top",
        "gh.acmsz.top",
        "down.mxw.xx.kg",
        "777.z321.cc.cd",
        "ghfast.top",
        "github.tbap.top",
        "gh.beimengvv.xyz",
        "github.ednovas.xyz",
        "gh.dpik.top",
        "github.chenc.dev",
        "github.xxlab.tech",
        "ghproxy.net",
        // 大文件下载易超时，降权
        "proxy.yaoyaoling.net",
        // 待国内复测：当前出口 429 / Cloudflare error 1027，国内网络下可能可用
        "gh.idayer.com",
        "ghfile.geekertao.top",
        "ghp.keleyaa.com",
    )

    private val GITHUB_HOSTS = setOf(
        "github.com",
        "githubusercontent.com",
        "raw.githubusercontent.com",
        "gist.githubusercontent.com",
        "objects.githubusercontent.com",
        "codeload.github.com",
    )

    /** 是否属于需要走加速代理的 GitHub 域名 */
    fun isGithubUrl(url: String): Boolean {
        val host = hostOf(url) ?: return false
        if (host in GITHUB_HOSTS) return true
        return host.endsWith(".github.com") || host.endsWith(".githubusercontent.com")
    }

    /** 按开关与代理域名改写 URL；非 GitHub 地址、未启用或前缀为空时原样返回 */
    fun rewrite(url: String, enabled: Boolean, proxy: String): String {
        if (!enabled || url.isBlank()) return url
        val host = normalizeProxy(proxy)
        // 空前缀是合法状态：用户没配置加速地址时保持原样
        if (host.isBlank()) return url
        if (!isGithubUrl(url)) return url
        val sourceHost = hostOf(url)
        // 已经是代理地址时不重复拼接（含内置清单里的其它代理前缀）
        if (sourceHost == host || (sourceHost != null && sourceHost in PROXY_LIST)) return url
        return "https://$host/$url"
    }

    private fun normalizeProxy(proxy: String): String {
        return proxy.trim().lowercase()
            .removePrefix("https://")
            .removePrefix("http://")
            .trimEnd('/')
    }

    private fun hostOf(url: String): String? {
        return try {
            val parsed = URI(url.trim())
            val scheme = parsed.scheme?.lowercase()
            if (scheme != "http" && scheme != "https") return null
            parsed.host?.lowercase()?.trimEnd('.')
        } catch (e: Exception) {
            null
        }
    }
}

/**
 * 进程内共享的当前代理配置，供 Coil 台标加载等非 ViewModel 场景读取。
 * 由 AppViewModel 在启动/保存设置时同步更新；未加载前按默认（开启 + 默认代理）。
 */
object GithubProxyRuntime {
    @Volatile
    var enabled: Boolean = true

    @Volatile
    var proxy: String = GithubProxy.DEFAULT_PROXY
}
