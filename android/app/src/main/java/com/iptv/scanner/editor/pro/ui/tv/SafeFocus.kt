package com.iptv.scanner.editor.pro.ui.tv

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.focus.FocusRequester
import kotlinx.coroutines.delay

/**
 * 焦点兜底决策：区分"焦点树真空"和"边缘无候选"。
 *
 * - 焦点还在树里，只是方向搜索到边界没有候选 → **原地保持**（此前被无差别
 *   归零到视频区，表现为"切着切着焦点跳回视频区"）。
 * - 树里真的没有活跃焦点节点 → 归零到主入口（视频区 / 首列）。
 *
 * 这段判断原本只写在分屏的 Activity 兜底里，现在收进同一套。
 */
enum class FocusRecoveryAction {
    /** 什么都不做，保持当前焦点 */
    KEEP_FOCUS,

    /** 焦点已丢失：重新请求到主入口 */
    RESET_TO_PRIMARY
}

data class FocusRecoveryInput(
    /** 焦点树里是否还有活跃焦点节点（由 onFocusChanged 聚合而来） */
    val treeHasFocus: Boolean,
    /** 本次按键是否是方向键/确认键（其它键不参与焦点兜底） */
    val directionalOrConfirm: Boolean
)

object FocusRecovery {
    fun decide(input: FocusRecoveryInput): FocusRecoveryAction = when {
        !input.directionalOrConfirm -> FocusRecoveryAction.KEEP_FOCUS
        input.treeHasFocus -> FocusRecoveryAction.KEEP_FOCUS
        else -> FocusRecoveryAction.RESET_TO_PRIMARY
    }
}

/**
 * 有限次重试地请求焦点。
 *
 * TV 上初次组合/异步加载时节点可能还没 attach，`requestFocus()` 会抛
 * `IllegalStateException`；单次调用很容易落空，所以统一"等一帧 + 有限重试 +
 * runCatching"。返回是否最终成功，调用方可以在失败时回落到主入口。
 */
suspend fun requestFocusWithRetry(
    requester: FocusRequester,
    attempts: Int = 6,
    delayMs: Long = 32
): Boolean {
    repeat(attempts) { attempt ->
        if (attempt > 0) delay(delayMs)
        if (runCatching { requester.requestFocus() }.isSuccess) return true
    }
    return false
}

/**
 * 初焦请求的统一封装：进入组合后先等 [delayMs]（给布局/异步数据一帧余量），
 * 再做有限重试；全部失败时回调 [onFailed]，由调用方决定回落到哪里。
 */
@Composable
fun SafeInitialFocus(
    requester: FocusRequester,
    key: Any?,
    enabled: Boolean = true,
    delayMs: Long = 80,
    attempts: Int = 6,
    onFailed: () -> Unit = {}
) {
    val currentOnFailed by rememberUpdatedState(onFailed)
    LaunchedEffect(key, enabled) {
        if (!enabled) return@LaunchedEffect
        if (delayMs > 0) delay(delayMs)
        if (!requestFocusWithRetry(requester, attempts)) {
            currentOnFailed()
        }
    }
}
