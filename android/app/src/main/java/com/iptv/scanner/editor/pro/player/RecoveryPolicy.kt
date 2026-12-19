package com.iptv.scanner.editor.pro.player

/**
 * 换台失败恢复策略（纯逻辑，无 Android / 协程依赖）。
 *
 * 当前处于影子运行阶段：只根据现场状态算出「按新策略应该怎么走」并写日志，
 * 实际恢复仍由 PlaybackViewModel / AppViewModel 的既有逻辑执行，两边结论可以在
 * app.log 的 `[recovery-shadow]` 行里直接对比。
 *
 * 分派规则：
 * - 代次过期（用户已换台）→ IGNORE，旧定时器不许动新频道；
 * - 401/403/404/410 → REFRESH，刷新源拿新地址，不消耗换线预算；
 * - 其余错误按尝试次数升级：RELOAD → LIVE_EDGE → SWITCH → STOP；
 * - 没有备用线路时 SWITCH 直接降为 STOP，避免原地打转；
 * - 连续健康 [HEALTHY_RESET_MS] 才清空预算，避免刚出首帧就失败被当成"已经恢复"。
 */
object RecoveryPolicy {

    /** 连续健康这么久才算真的稳了，此时才清空本轮换台的重试预算。 */
    const val HEALTHY_RESET_MS = 30_000L

    /** 同一频道最多恢复几轮；到顶就停手，交给用户或下一个频道。 */
    const val MAX_ATTEMPT = 3

    enum class Action {
        /** 过期回调（代次已变）：什么都不做 */
        IGNORE,

        /** 鉴权 / 地址失效：刷新源，不消耗换线预算 */
        REFRESH,

        /** 同址重连 */
        RELOAD,

        /** 直播追到最新边缘再试 */
        LIVE_EDGE,

        /** 换同名备用线路 */
        SWITCH,

        /** 停手，提示用户 */
        STOP,
    }

    data class Input(
        /** 回调产生时的代次 */
        val generation: Long,
        /** 当前代次 */
        val currentGeneration: Long,
        /** HTTP 状态码；mpv 的 END_FILE 拿不到时传 null */
        val httpStatus: Int? = null,
        /** 本轮换台已经恢复过几次 */
        val attempt: Int = 0,
        /** 同频道是否还有未试过的备用线路 */
        val backupAvailable: Boolean = false,
        /** 距最近一次成功出帧多久；0 表示本次换台还没成功过 */
        val healthyForMs: Long = 0L,
    )

    data class Decision(
        val action: Action,
        val reason: String,
        /** true 表示这次判定顺带清空了重试预算 */
        val resetBudget: Boolean,
        /** 执行该动作后本轮应处于的尝试次数 */
        val nextAttempt: Int,
    )

    private val REFRESH_STATUS = setOf(401, 403, 404, 410)

    fun decide(input: Input): Decision {
        if (input.generation != input.currentGeneration) {
            return Decision(Action.IGNORE, "stale-generation", resetBudget = false, nextAttempt = input.attempt)
        }
        val healthy = input.healthyForMs >= HEALTHY_RESET_MS
        val attempt = if (healthy) 0 else input.attempt.coerceAtLeast(0)
        val status = input.httpStatus
        if (status != null && status in REFRESH_STATUS) {
            return Decision(Action.REFRESH, "http-$status", healthy, nextAttempt = 0)
        }
        if (attempt >= MAX_ATTEMPT) {
            return Decision(Action.STOP, "attempt-limit", healthy, nextAttempt = attempt)
        }
        return when (attempt) {
            0 -> Decision(Action.RELOAD, "attempt-0", healthy, nextAttempt = 1)
            1 -> Decision(Action.LIVE_EDGE, "attempt-1", healthy, nextAttempt = 2)
            else -> if (input.backupAvailable) {
                Decision(Action.SWITCH, "attempt-$attempt", healthy, nextAttempt = attempt + 1)
            } else {
                Decision(Action.STOP, "no-backup", healthy, nextAttempt = attempt)
            }
        }
    }
}
