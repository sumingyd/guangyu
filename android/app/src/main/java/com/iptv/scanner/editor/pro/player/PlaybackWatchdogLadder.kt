package com.iptv.scanner.editor.pro.player

/**
 * 播放链看门狗阶梯（纯逻辑，无 Android / 协程依赖）。
 *
 * 收敛前是五个彼此独立、各自 `postDelayed` 的定时器：
 * 1.5s VO 健康检查、2s「只有音频轨」判定、3s 首帧超时、4s（1.5+2.5）VO 弱判定、
 * 6s 4K Surface 复用探测。它们共用同一代次、会重复调用
 * `retryWithFullProbeBudget`，失败时还可能各自弹一次提示。
 *
 * 现在改成一条阶梯：从 FILE_LOADED 起算，每 [TICK_MS] 走一格，按 [Stage.atMs]
 * 依次评估，最多到 [TOTAL_BUDGET_MS] 给出唯一终态：
 *
 * ```
 * 0s ──等待首帧── 1.5s VO 健康 ── 2s 只有音频轨 ── 3s 首帧 ── 4s VO 弱判定
 *                                                        └─ 重载一次 / 软解回退
 * 6s 4K 复用（探针自己轮询）── 8s 终态提示
 * ```
 *
 * 约束：每路最多重载一次（[Progress.reloadUsed]）、默认路径回退一次
 * （[Progress.fallbackUsed]）、终态动作一次（[Decision.terminal]）。
 *
 * 归因：3s 首帧这一级不再只看「无帧 + 尺寸未知」，而是用 [Progress.attribution]
 * 把现场分成 TRANSPORT / DECODE / RENDER / UNKNOWN（见 [FailureAttribution]）。
 * 只有 DECODE 会走到 [Action.DEGRADE_HWDEC]（写硬解黑名单）；TRANSPORT 先换传输方式
 * 重试（[Action.RETRY_TRANSPORT]），RENDER 重建渲染面（[Action.REBUILD_VO]），
 * UNKNOWN 只重载一次。
 */
object PlaybackWatchdogLadder {

    /** 单一总预算：从 FILE_LOADED 起 8s 内必须收口 */
    const val TOTAL_BUDGET_MS = 8_000L

    /** 梯子步进周期，与 4K 复用探针的轮询同量级 */
    const val TICK_MS = 250L

    enum class Stage(val atMs: Long) {
        VO_HEALTH(1_500L),
        NO_VIDEO_TRACK(2_000L),
        FIRST_FRAME(3_000L),
        WEAK_VO(4_000L),
        SURFACE_REUSE_4K(6_000L),
        TERMINAL(8_000L),
    }

    enum class Action {
        /** 继续按 TICK 步进 */
        WAIT,

        /** 首帧已出，整梯收工 */
        HEALTHY,

        /** 到点但无需动作，继续步进 */
        NONE,

        /** 用完整探测预算重载一次（每路最多一次） */
        RETRY_FULL_PROBE,

        /** 默认渲染路径回退一次 */
        FALLBACK_RENDER_PATH,

        /** 重建 VO 一次 */
        REBUILD_VO,

        /** 传输方式不对（TCP/UDP）：换另一种传输方式重载一次，不写硬解黑名单 */
        RETRY_TRANSPORT,

        /** 直写 Surface 硬解拉黑，回退 gpu + 软解 */
        DEGRADE_HWDEC,

        /** 4K 复用探针自带轮询，梯子只登记截止点，不重复判定 */
        DEFER_SURFACE_REUSE,

        /** 终态提示（每路只允许一次） */
        NOTIFY_USER,

        /** 本代次收工（过期 / 已终态） */
        DONE,
    }

    data class Progress(
        val generation: Long,
        val currentGeneration: Long,
        val elapsedMs: Long,
        val frames: Int,
        val voConfigured: Boolean? = null,
        val sizeKnown: Boolean = false,
        val hasVideoTrack: Boolean = false,
        val audioAlive: Boolean = false,
        val pausedForCache: Boolean = false,
        val embedPath: Boolean = false,
        /** 本次这一路是否解出过帧（有帧就已经收工，这里只作为时序竞态的兜底） */
        val everDecodedFrame: Boolean = false,
        /** 失败归因（TRANSPORT / DECODE / RENDER / UNKNOWN），null 表示还没算 */
        val attribution: Attribution? = null,
        /** 还能不能换另一种传输方式重试（次数/冷却由 TransportPolicy 判定） */
        val transportRetryAvailable: Boolean = false,
        /** 已经评估过的最后一个检查点 */
        val lastDone: Stage? = null,
        /** VO 健康检查判定"视频链还没建起来"，允许走 4s 弱判定 */
        val weakCheckArmed: Boolean = false,
        /** 4K 复用探针在途 */
        val surfaceReusePending: Boolean = false,
        val reloadUsed: Boolean = false,
        val fallbackUsed: Boolean = false,
        val terminalUsed: Boolean = false,
    )

    data class Decision(
        val action: Action,
        val stage: Stage?,
        val reason: String,
        /** 终态动作（每路只允许一次，控制器据此置 terminalUsed） */
        val terminal: Boolean = false,
        /** 是否继续按 TICK 步进；false 表示本代次收工 */
        val stop: Boolean = false,
        /** 需要控制器把 weakCheckArmed 置起来 */
        val armWeakCheck: Boolean = false,
    )

    fun decide(progress: Progress): Decision {
        if (progress.generation != progress.currentGeneration) {
            return Decision(Action.DONE, null, "stale-generation", stop = true)
        }
        if (progress.terminalUsed) {
            return Decision(Action.DONE, null, "terminal-used", stop = true)
        }
        if (progress.frames > 0) {
            return Decision(Action.HEALTHY, null, "first-frame", stop = true)
        }
        if (progress.elapsedMs >= TOTAL_BUDGET_MS) {
            return Decision(
                Action.NOTIFY_USER, Stage.TERMINAL, "budget-exceeded",
                terminal = true, stop = true,
            )
        }
        val stage = dueStage(progress) ?: return Decision(Action.WAIT, null, "waiting")
        if (stage == Stage.TERMINAL) {
            return Decision(
                Action.NOTIFY_USER, Stage.TERMINAL, "budget-exceeded",
                terminal = true, stop = true,
            )
        }
        return evaluate(stage, progress)
    }

    /** 下一个到期的检查点：按 atMs 顺序，跳过不适用与已评估过的。 */
    private fun dueStage(p: Progress): Stage? {
        val lastAt = p.lastDone?.atMs ?: -1L
        return Stage.values().firstOrNull { stage ->
            stage.atMs > lastAt &&
                p.elapsedMs >= stage.atMs &&
                when (stage) {
                    Stage.WEAK_VO -> p.weakCheckArmed
                    Stage.SURFACE_REUSE_4K -> p.surfaceReusePending
                    else -> true
                }
        }
    }

    private fun evaluate(stage: Stage, p: Progress): Decision {
        val kind = p.attribution?.kind
        val evidence = p.attribution?.reason ?: "?"
        return when (stage) {
            Stage.VO_HEALTH -> when {
                p.voConfigured == true -> Decision(Action.NONE, stage, "vo-ok")
                // 连容器/轨道都没读到（视频和音频一起没有）：先怀疑传输方式，
                // 不要用「重载 + 回退渲染路径」把解码/渲染当替罪羊。
                kind == FailureKind.TRANSPORT && p.transportRetryAvailable && !p.hasVideoTrack ->
                    Decision(Action.RETRY_TRANSPORT, stage, "transport-$evidence", stop = true)
                !p.reloadUsed -> Decision(
                    Action.RETRY_FULL_PROBE, stage, "vo-not-configured", stop = true,
                )
                p.voConfigured == false && !p.fallbackUsed -> Decision(
                    Action.FALLBACK_RENDER_PATH, stage, "vo-not-configured", stop = true,
                )
                !p.sizeKnown -> Decision(Action.NONE, stage, "arm-weak", armWeakCheck = true)
                else -> Decision(
                    Action.REBUILD_VO, stage, "vo-not-configured,size-known",
                    terminal = true, stop = true,
                )
            }

            Stage.NO_VIDEO_TRACK -> {
                val nothingDecoding = !p.audioAlive && !p.pausedForCache
                when {
                    !p.sizeKnown || nothingDecoding -> if (!p.reloadUsed) {
                        Decision(Action.RETRY_FULL_PROBE, stage, "no-video-chain", stop = true)
                    } else {
                        Decision(Action.NONE, stage, "keep-current")
                    }
                    else -> Decision(Action.NONE, stage, "decoding")
                }
            }

            Stage.FIRST_FRAME -> when {
                // 传输类：先换另一种传输方式（TCP↔UDP）重试一次，失败也不碰硬解黑名单
                kind == FailureKind.TRANSPORT && p.transportRetryAvailable ->
                    Decision(Action.RETRY_TRANSPORT, stage, "transport-$evidence", stop = true)
                // 纯音频流本来就没有视频帧，不参与任何降级
                !p.hasVideoTrack -> Decision(Action.NONE, stage, "audio-only")
                // 渲染面没建起来（Surface 未 attach / vo 未配置）：重建 vo，不动 hwdec
                kind == FailureKind.RENDER -> Decision(
                    Action.REBUILD_VO, stage, "render-$evidence", terminal = true, stop = true,
                )
                // 解码类：允许拉黑硬解组合（只有这一类）
                kind == FailureKind.DECODE && p.embedPath -> {
                    if (!p.reloadUsed) {
                        Decision(Action.RETRY_FULL_PROBE, stage, "decode-$evidence", stop = true)
                    } else {
                        Decision(
                            Action.DEGRADE_HWDEC, stage, "decode-$evidence",
                            terminal = true, stop = true,
                        )
                    }
                }
                // 归因还没算出来（或无证据）时保留原有判据，但传输可疑一律不降级
                p.embedPath && !p.sizeKnown && p.hasVideoTrack && p.audioAlive &&
                    !p.everDecodedFrame && kind != FailureKind.TRANSPORT -> {
                    if (!p.reloadUsed) {
                        Decision(Action.RETRY_FULL_PROBE, stage, "embed-no-frame", stop = true)
                    } else {
                        Decision(
                            Action.DEGRADE_HWDEC, stage, "embed-no-frame",
                            terminal = true, stop = true,
                        )
                    }
                }
                kind == FailureKind.TRANSPORT ->
                    Decision(Action.NONE, stage, "transport-no-retry")
                else -> Decision(Action.NONE, stage, "not-embed")
            }

            Stage.WEAK_VO -> when {
                p.hasVideoTrack && (p.frames <= 0 || !p.sizeKnown) -> when {
                    !p.reloadUsed -> Decision(
                        Action.RETRY_FULL_PROBE, stage, "weak-no-frame", stop = true,
                    )
                    !p.fallbackUsed -> Decision(
                        Action.FALLBACK_RENDER_PATH, stage, "weak-no-frame", stop = true,
                    )
                    else -> Decision(
                        Action.NOTIFY_USER, stage, "weak-no-frame",
                        terminal = true, stop = true,
                    )
                }
                else -> Decision(Action.NONE, stage, "weak-ok")
            }

            Stage.SURFACE_REUSE_4K -> Decision(
                Action.DEFER_SURFACE_REUSE, stage, "probe-owns",
            )

            Stage.TERMINAL -> Decision(
                Action.NOTIFY_USER, stage, "budget-exceeded",
                terminal = true, stop = true,
            )
        }
    }
}
