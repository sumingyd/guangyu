package com.iptv.scanner.editor.pro.data

/**
 * 更新链路的通道选择：加速优先、直连兜底。
 *
 * 只复用 [GithubProxy] 那套设置（开关 + 加速地址，默认 `gh-proxy.com`），不另造配置。
 * 这里都是纯逻辑，不碰 Android API，便于单测覆盖「加速优先 / 加速失败回落直连 / 两条都不通」。
 *
 * 实测（2026-12）：`gh-proxy.com` 能转发 `api.github.com` 的 Release 接口；
 * `gh.acmsz.top`、`ghproxy.net` 对 API 路径返回 403，仅能转发资产下载。
 * 因此调用方必须校验返回内容，覆盖不到的路径回落到 `.apk.sha256` 资产或直连。
 */
enum class GithubChannel(val label: String) {
    PROXY("加速"),
    DIRECT("直连"),
}

/** 一个待尝试的通道与最终请求地址 */
data class GithubChannelTarget(val channel: GithubChannel, val url: String)

/** 单次尝试的结果；error 为 null 表示成功 */
data class GithubChannelAttempt(val channel: GithubChannel, val url: String, val error: String?)

/** 通道尝试汇总；body 非空即成功，[channel] 为成功的那条通道 */
data class GithubChannelResult(val body: String?, val attempts: List<GithubChannelAttempt>) {

    val channel: GithubChannel?
        get() = if (body == null) null else attempts.lastOrNull()?.channel

    val viaProxy: Boolean
        get() = channel == GithubChannel.PROXY

    /** 逐条列出每条通道与失败原因，写日志用 */
    fun failureSummary(): String = attempts.joinToString("；") { attempt ->
        "${attempt.channel.label}(${attempt.url}): ${attempt.error ?: "无响应"}"
    }
}

/**
 * 通道顺序：开关打开且加速地址有效时先加速后直连；开关关闭或地址被清空时只走直连。
 * 非 GitHub 地址不改写，只走直连。同一条地址不会尝试两次。
 */
fun githubChannelPlan(url: String, enabled: Boolean, proxy: String): List<GithubChannelTarget> {
    if (url.isBlank()) return emptyList()
    val plan = mutableListOf<GithubChannelTarget>()
    if (enabled && GithubProxy.isGithubUrl(url)) {
        val proxied = GithubProxy.rewrite(url, true, proxy)
        if (proxied != url) plan.add(GithubChannelTarget(GithubChannel.PROXY, proxied))
    }
    plan.add(GithubChannelTarget(GithubChannel.DIRECT, url))
    return plan
}

/**
 * 依次尝试通道，第一次拿到有效内容就返回；异常与空内容都记进 attempts，交给调用方写日志。
 * [fetch] 返回 null 或抛异常都视为该通道失败。
 */
fun fetchThroughChannels(
    plan: List<GithubChannelTarget>,
    fetch: (GithubChannelTarget) -> String?
): GithubChannelResult {
    val attempts = mutableListOf<GithubChannelAttempt>()
    for (target in plan) {
        try {
            val body = fetch(target)
            if (!body.isNullOrBlank()) {
                attempts.add(GithubChannelAttempt(target.channel, target.url, null))
                return GithubChannelResult(body, attempts)
            }
            attempts.add(GithubChannelAttempt(target.channel, target.url, "返回内容为空"))
        } catch (e: Exception) {
            attempts.add(
                GithubChannelAttempt(
                    target.channel,
                    target.url,
                    (e.message ?: e.javaClass.simpleName).take(120)
                )
            )
        }
    }
    return GithubChannelResult(null, attempts)
}

/**
 * 全部通道失败时给用户看的提示：说清试过哪些通道、各自为什么失败，
 * 而不是停在「缺少可信校验值」这类内部说法上。
 */
fun channelFailureHint(plan: List<GithubChannelTarget>, result: GithubChannelResult): String {
    if (plan.isEmpty()) return "更新地址为空，无法联网获取"
    val triedProxy = result.attempts.any { it.channel == GithubChannel.PROXY }
    val base = if (triedProxy) {
        "加速通道与直连都连不上 GitHub，可在设置里换一个加速地址后重试"
    } else {
        "连不上 GitHub，可在设置里开启加速后重试"
    }
    val detail = result.attempts.joinToString("；") { attempt ->
        "${attempt.channel.label}：${attempt.error ?: "无响应"}"
    }
    return if (detail.isBlank()) base else "$base（$detail）"
}
