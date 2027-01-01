package com.iptv.scanner.editor.pro.ui.tv

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.focus.FocusRequester
import com.iptv.scanner.editor.pro.data.IptvEpgProgram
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
 * 频道列表"呼出时该停在哪一条"的落点计算（纯逻辑，便于单测）。
 *
 * 优先落在正在播放的那一条；它不在当前列表里（分组筛选、页签、搜索词把这条挡掉）时，
 * 退到**同一分组的第一条**——也就是那条频道附近的合理位置；连分组都对不上才回到顶部，
 * 避免呼出后停在和正在播的频道毫无关系的位置。
 *
 * @param itemIndices 列表每一项对应的原始频道下标（顺序与列表一致）
 * @param itemGroups 列表每一项的分组（与 [itemIndices] 一一对应）
 * @param currentIdx 正在播放的频道下标，-1 表示没有在播
 * @param currentGroup 正在播放频道的分组（为空表示未分组，不做分组回退）
 * @return 目标条目下标；列表为空时返回 -1
 */
fun resolveChannelLandingIndex(
    itemIndices: List<Int>,
    itemGroups: List<String>,
    currentIdx: Int,
    currentGroup: String
): Int {
    if (itemIndices.isEmpty()) return -1
    if (currentIdx >= 0) {
        val exact = itemIndices.indexOf(currentIdx)
        if (exact >= 0) return exact
        if (currentGroup.isNotEmpty()) {
            val sameGroup = itemGroups.indexOf(currentGroup)
            if (sameGroup >= 0) return sameGroup
        }
    }
    return 0
}

/**
 * 分组列「按左返回」的落点计算（纯逻辑，便于单测）。
 *
 * 频道列表按 [selectedGroup] 过滤，所以用户是"从哪个分组进来的"就等于
 * 当前过滤用的分组：返回时应当落回这一行，而不是几何上最近的那一行。
 * 分组列为「全部」固定占第 0 项，各分组从第 1 项开始。
 *
 * @param groups 分组列当前显示的分组（不含「全部」）
 * @param selectedGroup 当前用于过滤频道的分组；空串表示「全部」
 * @return 目标条目下标；分组已不存在（切页签后过滤掉了）时回落「全部」
 */
fun resolveGroupReturnIndex(groups: List<String>, selectedGroup: String): Int {
    if (selectedGroup.isEmpty()) return 0
    val idx = groups.indexOf(selectedGroup)
    return if (idx >= 0) idx + 1 else 0
}

/**
 * 在节目单里找指定节目的下标（纯逻辑，便于单测）。
 *
 * 回看时的节目对象可能与节目单里重新拉取到的不是同一个实例，所以先按
 * 「标题 + 开始时间字符串」精确匹配，再按开始时间戳（容差 60 秒）匹配，
 * 覆盖 EPG 重新加载后 start 串被规整化的情况。
 *
 * @return 命中的下标；[target] 为空或列表里找不到时返回 -1
 */
fun indexOfEpgProgram(
    programs: List<IptvEpgProgram>,
    target: IptvEpgProgram?
): Int {
    if (target == null || programs.isEmpty()) return -1
    val exact = programs.indexOfFirst { it.title == target.title && it.start == target.start }
    if (exact >= 0) return exact
    val targetStart = target.startTs * 1000L
    if (targetStart <= 0) return -1
    return programs.indexOfFirst { p ->
        val start = p.startTs * 1000L
        start > 0 && kotlin.math.abs(start - targetStart) < 60_000L
    }
}

/**
 * 节目单列「按右键进入」的落点计算（纯逻辑，便于单测）。
 *
 * 两种状态要分开：
 * - 正在回看某个历史节目：落在**正在回看的那个节目**上（不能是当前时间的节目）
 * - 直播：落在**当前时间正在播出的那条**上
 *
 * @param programs 当前频道节目单
 * @param nowMs 当前时间（毫秒）
 * @param catchupProgram 正在回看的节目；为空表示直播态
 * @return 目标条目下标；无法确定时返回 -1（调用方保持默认落点）
 */
fun resolveEpgLandingIndex(
    programs: List<IptvEpgProgram>,
    nowMs: Long,
    catchupProgram: IptvEpgProgram? = null
): Int {
    if (programs.isEmpty()) return -1
    if (catchupProgram != null) {
        val replay = indexOfEpgProgram(programs, catchupProgram)
        // 回看节目不在当前节目单里（EPG 已换源/被裁剪）时退回直播落点，
        // 仍然停在这一列里，不会掉到列表顶部之外
        if (replay >= 0) return replay
    }
    return programs.indexOfFirst { p ->
        val start = p.startTs * 1000L
        val stop = p.stopTs * 1000L
        start > 0 && stop > start && start <= nowMs && nowMs < stop
    }
}

/**
 * 为节目单列生成稳定的 LazyColumn key（纯逻辑，便于单测）。
 *
 * 不能用列表下标：节目单在加载过程中会整批换一份（播放区的裁剪投影 → 完整缓存、
 * EPG 换代后重拉），同一个节目的下标会整体位移，带下标的 key 每次都不一样，
 * Lazy 列表会把所有行当成新条目重建，正在聚焦的那一行连同焦点一起被丢掉，
 * 遥控器接着按左/按右就没有任何反应。
 *
 * 用「开始时间戳 + 标题」做身份：同一节目在任何一份数据里都是同一个 key，
 * 数据刷新只会做增量更新。完全重复的条目追加出现序号，保证 key 唯一
 * （LazyColumn 遇到重复 key 会直接抛异常）。
 */
fun buildEpgItemKeys(programs: List<IptvEpgProgram>): List<String> {
    val seen = HashMap<String, Int>()
    return programs.map { p ->
        val base = if (p.startTs > 0) {
            "${p.startTs}|${p.title}"
        } else {
            "${p.start}|${p.stop}|${p.title}"
        }
        val hits = (seen[base] ?: 0) + 1
        seen[base] = hits
        if (hits == 1) base else "$base#$hits"
    }
}

/**
 * 该频道节目单里有没有"今天之前"的节目（纯逻辑，便于单测）。
 *
 * 用来区分两种"看起来缺数据"的情况：EPG 源本身就只给当天的节目，
 * 还是我们自己的展示把它们裁掉了。源里确实没有更早的节目时，
 * 界面上要说明原因，而不是让用户以为回看坏了。
 */
fun epgHasProgramBeforeToday(programs: List<IptvEpgProgram>, nowMs: Long): Boolean {
    val todayStart = startOfDayMs(nowMs)
    return programs.any { p ->
        val stop = p.stopTs * 1000L
        val start = p.startTs * 1000L
        if (start > 0 && start < todayStart) true
        else stop > 0 && stop <= todayStart
    }
}

/** 本地时区当天 00:00 的毫秒时间戳 */
internal fun startOfDayMs(ms: Long): Long = java.util.Calendar.getInstance().apply {
    timeInMillis = ms
    set(java.util.Calendar.HOUR_OF_DAY, 0)
    set(java.util.Calendar.MINUTE, 0)
    set(java.util.Calendar.SECOND, 0)
    set(java.util.Calendar.MILLISECOND, 0)
}.timeInMillis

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
