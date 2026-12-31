package com.iptv.scanner.editor.pro.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import android.os.SystemClock
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewModelScope
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.ui.theme.GlassOverlayCard
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * 底部进度提示承载的耗时任务类型（失败时可点「重试」重新触发同一件事）。
 */
internal enum class TaskRetry {
    SOURCE_RELOAD,
    EPG_RELOAD,
    THUMBNAIL,
}

/**
 * 任务的页面归属：决定这条进度允许在哪些页面显示。
 *
 * 任务本身与页面无关，照旧在后台跑到底；页面归属只影响「看不看得见」，
 * 切走不中断、切回时进度就是当前真实状态。
 *
 * 两个归属各占一个槽位，可以同时在跑；界面上合并成同一条窄提示
 * （见 [TaskProgressChip]），不会叠成两条占地方。
 */
internal enum class TaskScope(
    /** 合并显示时的短标签：两个任务同时在跑时靠它区分是哪件事的计数 */
    val shortLabel: String,
) {
    /** 频道信息探测、预览图回填：频道列表页与预览图管理页 */
    CHANNEL_LIST("频道"),

    /** 节目单加载、预热、重载：频道页与节目单面板 */
    EPG("节目单"),
}

/**
 * 当前可见页面（进度提示的唯一显示依据）。
 *
 * 播放页、全屏、其它页签没有对应归属，一律 [HIDDEN]：任务进度不该出现在看片画面上。
 */
internal enum class TaskProgressPage {
    /** 频道列表页：竖屏频道页、横屏首页、频道列表面板 / 侧栏、预览图管理 */
    CHANNEL_LIST,

    /** 节目单面板：竖屏底部弹层、横屏抽屉、节目时间线 */
    EPG_PANEL,

    /** 播放页、全屏、多画面、收藏 / 配置 / 工具 / 设置 / 音乐等其它页面 */
    HIDDEN,
}

/** 该页面允许显示的任务归属 */
internal val TaskProgressPage.allowedTaskScopes: Set<TaskScope>
    get() = when (this) {
        TaskProgressPage.CHANNEL_LIST -> setOf(TaskScope.CHANNEL_LIST, TaskScope.EPG)
        TaskProgressPage.EPG_PANEL -> setOf(TaskScope.EPG)
        TaskProgressPage.HIDDEN -> emptySet()
    }

/**
 * 一条耗时任务的进度。
 *
 * [total] <= 0 表示进度不可知（例如订阅源整体重载，Python 侧只回加载中），此时展示不确定进度。
 */
internal data class TaskProgress(
    val title: String,
    val scope: TaskScope,
    val done: Int = 0,
    val total: Int = 0,
    val failed: Boolean = false,
    val retry: TaskRetry? = null,
) {
    val indeterminate: Boolean get() = total <= 0

    val text: String
        get() = if (indeterminate || failed) title else "$title $done/$total"

    /**
     * 合并显示时的短标签。
     *
     * 两个任务同时在跑时两条完整标题并排会横到最窄屏以外，这里只留归属名 + 计数，
     * 「频道」与「节目单」仍能分清是谁的进度。
     */
    val shortText: String
        get() = when {
            failed -> "${scope.shortLabel} 失败"
            indeterminate -> "${scope.shortLabel} …"
            else -> "${scope.shortLabel} $done/$total"
        }
}

/**
 * 进度提示上真正要画出来的内容：按页面归属过滤后，同页允许的归属合成一条。
 *
 * 只承载一条时不改文案（完整标题更好读）；两条及以上合并成一行「频道 a/b · 节目单 c/d」。
 */
internal data class TaskProgressChip(val items: List<TaskProgress>) {
    val isEmpty: Boolean get() = items.isEmpty()

    /** 失败任务的「重试」入口：合并成一条时只留一个按钮，点它重跑那条失败的任务 */
    val retry: TaskRetry? get() = items.firstOrNull { it.failed }?.retry

    /** 单行摘要 */
    val text: String
        get() = when (items.size) {
            0 -> ""
            1 -> items[0].text
            else -> items.joinToString(" · ") { it.shortText }
        }

    /** 合并后的总进度：任一任务不确定或失败时不给分数（不画进度线） */
    val fraction: Float?
        get() {
            if (items.isEmpty() || items.any { it.failed || it.indeterminate }) return null
            val total = items.sumOf { it.total }
            if (total <= 0) return null
            return (items.sumOf { it.done }.toFloat() / total.toFloat()).coerceIn(0f, 1f)
        }

    /** 还有任务在跑但进度不可知：转个小圈表示「在跑」，不画进度线 */
    val spinning: Boolean get() = items.any { !it.failed && it.indeterminate }

    val failed: Boolean get() = items.any { it.failed }

    companion object {
        val EMPTY = TaskProgressChip(emptyList())
    }
}

/**
 * 当前页面该显示哪些任务：不属于本页的归属一律过滤，留下来的按归属顺序排成一条。
 */
internal fun taskProgressChip(all: List<TaskProgress>, page: TaskProgressPage): TaskProgressChip {
    val allowed = page.allowedTaskScopes
    if (allowed.isEmpty()) return TaskProgressChip.EMPTY
    val visible = all.filter { it.scope in allowed }
    if (visible.isEmpty()) return TaskProgressChip.EMPTY
    return TaskProgressChip(visible.sortedBy { it.scope.ordinal })
}

/**
 * 进度提示静默超时：这么久没有任何进度更新就判定任务已经卡死，主动收起。
 *
 * 进度提示原本只由任务自己的 `finally` 收掉（[finishTaskProgress]）。可任务一旦卡在
 * 不可中断的阻塞调用里（探针建连、桥调用），`finally` 永远执行不到，提示就会永远停在
 * 「正在读取频道信息 286/497」。这里是最后一层兜底：到点释放占用并收起；
 * 任务若随后又有进度更新，会重新占回提示。
 */
private const val PROGRESS_STALL_TIMEOUT_MS = 90_000L

/** 静默检查间隔 */
private const val PROGRESS_STALL_CHECK_MS = 5_000L

/**
 * 一个归属的占用状态。
 *
 * 占用者（owner）保证同一归属下同时只有一个任务在发布：先到先得，后来的直接忽略，
 * 避免「预览图生成」与「预览图刷新」互相覆盖、进度来回跳。
 * 不同归属各有自己的槽位，可以同时跑并合并显示。
 */
internal class TaskProgressSlot {
    var owner: Any? = null

    /** 该归属最近一次进度更新时刻（elapsedRealtime），静默看门狗据此判定是否卡死 */
    var updatedAt: Long = 0L

    var watchdog: Job? = null
}

/**
 * 发布/更新进度提示。
 *
 * 同一归属同一时刻只承载一个任务：[owner] 是任务的唯一标识，该归属已有其他任务在展示时
 * 本次直接忽略。不同归属（频道数据 / 节目单）各占一槽，界面会把它们合并成一条。
 *
 * [scope] 是任务的页面归属，由调用方按任务内容指定，决定这条提示在哪个页面可见。
 */
internal fun AppViewModel.publishTaskProgress(
    owner: Any,
    scope: TaskScope,
    title: String,
    done: Int = 0,
    total: Int = 0,
    failed: Boolean = false,
    retry: TaskRetry? = null,
) {
    val slot = taskProgressSlots.getOrPut(scope) { TaskProgressSlot() }
    if (slot.owner == null) slot.owner = owner
    if (slot.owner !== owner) return
    _taskProgress.value = (_taskProgress.value.filterNot { it.scope == scope } + TaskProgress(
        title = title,
        scope = scope,
        done = done,
        total = total,
        failed = failed,
        retry = retry,
    )).sortedBy { it.scope.ordinal }
    // 失败态停在提示上等用户点「重试」：释放占用，避免后续任务因为 owner 没清空而永远显示不出来
    if (failed) {
        slot.owner = null
        stopTaskProgressWatchdog(scope)
        return
    }
    slot.updatedAt = SystemClock.elapsedRealtime()
    startTaskProgressWatchdog(scope, owner)
}

/**
 * 启动静默看门狗（每个归属一条）。
 *
 * 占用者在正常收尾时都会清掉这条循环：`finally` 里的 [finishTaskProgress]、
 * 失败态里释放 owner、以及看门狗自己触发的那次。因此「该归属已经有一条在跑」
 * 就意味着正在看的就是当前占用者。
 */
private fun AppViewModel.startTaskProgressWatchdog(scope: TaskScope, owner: Any) {
    val slot = taskProgressSlots.getOrPut(scope) { TaskProgressSlot() }
    if (slot.watchdog?.isActive == true) return
    slot.watchdog = viewModelScope.launch {
        while (isActive) {
            delay(PROGRESS_STALL_CHECK_MS)
            if (slot.owner !== owner) return@launch
            // 播放会话期间后台扫描本来就被设计成挂起（PlaybackScanGate），不算卡死
            if (PlaybackScanGate.isPaused()) {
                slot.updatedAt = SystemClock.elapsedRealtime()
                continue
            }
            val silentMs = SystemClock.elapsedRealtime() - slot.updatedAt
            if (silentMs >= PROGRESS_STALL_TIMEOUT_MS) {
                val title = _taskProgress.value.firstOrNull { it.scope == scope }?.title ?: "-"
                TraceLog.warn("task", "进度提示静默 ${silentMs}ms 无更新（$title），自动收起")
                finishTaskProgress(owner)
                return@launch
            }
        }
    }
}

private fun AppViewModel.stopTaskProgressWatchdog(scope: TaskScope) {
    val slot = taskProgressSlots[scope] ?: return
    slot.watchdog?.cancel()
    slot.watchdog = null
}

/** 任务结束（成功/取消/异常都调用）：只有当前占用者才能把对应归属的提示收掉 */
internal fun AppViewModel.finishTaskProgress(owner: Any) {
    val scope = taskProgressSlots.entries.firstOrNull { it.value.owner === owner }?.key ?: return
    val slot = taskProgressSlots.getValue(scope)
    slot.owner = null
    slot.watchdog?.cancel()
    slot.watchdog = null
    _taskProgress.value = _taskProgress.value.filterNot { it.scope == scope }
}

/** 强制清空（切换订阅源、停止预览图等需要立刻打断反馈的场景） */
internal fun AppViewModel.clearTaskProgress() {
    taskProgressSlots.values.forEach { slot ->
        slot.owner = null
        slot.watchdog?.cancel()
        slot.watchdog = null
    }
    _taskProgress.value = emptyList()
}

/** 点「重试」：按失败任务类型重新触发同一件事 */
internal fun AppViewModel.retryTaskProgress() {
    val retry = _taskProgress.value.firstOrNull { it.failed }?.retry ?: return
    clearTaskProgress()
    when (retry) {
        TaskRetry.SOURCE_RELOAD -> reloadSources()
        TaskRetry.EPG_RELOAD -> reloadEpgSources()
        TaskRetry.THUMBNAIL -> generateMissingThumbnails(_channels.value)
    }
}

/**
 * 任务进度提示：订阅源刷新、EPG 拉取、预览图批量生成这类耗时操作的统一反馈。
 *
 * 收成左下角一小条胶囊：宽度跟着文字走（不横向占满、不压在列表中间），高度只留一行字
 * 与一条 2dp 细线。同时有频道数据与节目单两个任务时合并成同一条并各带自己的计数，
 * 不再上下叠两条。
 *
 * 不用 OSD 承担：OSD 在竖屏本来就不渲染，这些操作又大多发生在竖屏列表页。
 * 完成后自动收起，失败时保留一条带「重试」的提示。
 *
 * 可见范围由当前页面决定：只有 [page] 允许的任务归属才显示，任务本身不受影响
 * （不进播放页、全屏、其它页签；切回对应页面时进度直接反映当时的真实状态）。
 */
@Composable
internal fun AppTaskProgressBar(
    viewModel: AppViewModel,
    page: TaskProgressPage,
    modifier: Modifier = Modifier,
) {
    val progresses by viewModel.taskProgress.collectAsState()
    val chip = taskProgressChip(progresses, page)
    AnimatedVisibility(
        visible = !chip.isEmpty,
        enter = fadeIn(),
        exit = fadeOut(),
        modifier = modifier
    ) {
        if (chip.isEmpty) return@AnimatedVisibility
        // 底板与启动读取提示同一套玻璃卡（GlassOverlayCard）：圆角/描边/内边距只维护一份。
        // 低版本或关闭液态玻璃时它自己落回 surface 实底，下面的文字色都取主题色，两种底板都可读。
        // 体积缩小后圆角与内边距一起压小（10dp / 10×4dp），描边与字样仍是一整块清楚的胶囊。
        GlassOverlayCard(
            cornerRadius = 10.dp,
            contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
        ) {
            val fraction = chip.fraction
            val lineColor = MaterialTheme.colorScheme.onSurface
            val trackColor = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.18f)
            Row(
                verticalAlignment = Alignment.CenterVertically,
                // 进度线画在文字正下方的留白里，宽度天然跟文字一致：
                // 用 LinearProgressIndicator 的 fillMaxWidth 会把整卡撑满屏宽，正是要避开的形态。
                modifier = Modifier
                    .drawBehind {
                        val progress = fraction ?: return@drawBehind
                        val lineHeight = 2.dp.toPx()
                        val radius = CornerRadius(lineHeight / 2f, lineHeight / 2f)
                        val top = size.height - lineHeight
                        drawRoundRect(
                            color = trackColor,
                            topLeft = Offset(0f, top),
                            size = Size(size.width, lineHeight),
                            cornerRadius = radius
                        )
                        drawRoundRect(
                            color = lineColor,
                            topLeft = Offset(0f, top),
                            size = Size(size.width * progress, lineHeight),
                            cornerRadius = radius
                        )
                    }
                    .padding(bottom = if (fraction != null) 5.dp else 0.dp)
            ) {
                if (chip.spinning) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(10.dp),
                        color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.85f),
                        strokeWidth = 1.4.dp
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                }
                Text(
                    text = chip.text,
                    color = MaterialTheme.colorScheme.onSurface,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Medium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                if (chip.failed && chip.retry != null) {
                    TextButton(
                        onClick = { viewModel.retryTaskProgress() },
                        modifier = Modifier.tvFocusBorder(),
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp),
                    ) {
                        Text(
                            "重试",
                            color = MaterialTheme.colorScheme.onSurface,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Medium
                        )
                    }
                }
            }
        }
    }
}
