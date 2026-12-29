package com.iptv.scanner.editor.pro.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import android.os.SystemClock
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewModelScope
import com.iptv.scanner.editor.pro.diagnostics.TraceLog
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * 底部进度条承载的耗时任务类型（失败时可点「重试」重新触发同一件事）。
 */
internal enum class TaskRetry {
    SOURCE_RELOAD,
    EPG_RELOAD,
    THUMBNAIL,
}

/**
 * 一条耗时任务的进度。
 *
 * [total] <= 0 表示进度不可知（例如订阅源整体重载，Python 侧只回加载中），此时展示不确定进度。
 */
internal data class TaskProgress(
    val title: String,
    val done: Int = 0,
    val total: Int = 0,
    val failed: Boolean = false,
    val retry: TaskRetry? = null,
) {
    val indeterminate: Boolean get() = total <= 0

    val text: String
        get() = if (indeterminate || failed) title else "$title $done/$total"
}

/**
 * 进度条静默超时：这么久没有任何进度更新就判定任务已经卡死，主动收起。
 *
 * 进度条原本只由任务自己的 `finally` 收掉（[finishTaskProgress]）。可任务一旦卡在
 * 不可中断的阻塞调用里（探针建连、桥调用），`finally` 永远执行不到，底部条就会永远停在
 * 「正在读取频道信息 286/497」。这里是最后一层兜底：到点释放占用并收起；
 * 任务若随后又有进度更新，会重新占回进度条。
 */
private const val PROGRESS_STALL_TIMEOUT_MS = 90_000L

/** 静默检查间隔 */
private const val PROGRESS_STALL_CHECK_MS = 5_000L

/**
 * 发布/更新进度条。
 *
 * 同一时刻只承载一个任务：[owner] 是任务的唯一标识，已有其他任务在展示时本次直接忽略，
 * 避免「预览图生成」与「节目单预载」同时启动时互相覆盖、进度来回跳。
 */
internal fun AppViewModel.publishTaskProgress(
    owner: Any,
    title: String,
    done: Int = 0,
    total: Int = 0,
    failed: Boolean = false,
    retry: TaskRetry? = null,
) {
    if (taskProgressOwner == null) taskProgressOwner = owner
    if (taskProgressOwner !== owner) return
    _taskProgress.value = TaskProgress(title = title, done = done, total = total, failed = failed, retry = retry)
    // 失败态停在底部条上等用户点「重试」：释放占用，避免后续任务因为 owner 没清空而永远显示不出来
    if (failed) {
        taskProgressOwner = null
        stopTaskProgressWatchdog()
        return
    }
    taskProgressUpdatedAt = SystemClock.elapsedRealtime()
    startTaskProgressWatchdog(owner)
}

/**
 * 启动静默看门狗（每个占用者一条）。
 *
 * 占用者在正常收尾时都会清掉这条循环：`finally` 里的 [finishTaskProgress]、
 * 失败态里释放 owner、以及看门狗自己触发的那次。因此「已经有一条在跑」就意味着
 * 正在看的就是当前占用者。
 */
private fun AppViewModel.startTaskProgressWatchdog(owner: Any) {
    if (taskProgressStallJob?.isActive == true) return
    taskProgressStallJob = viewModelScope.launch {
        while (isActive) {
            delay(PROGRESS_STALL_CHECK_MS)
            if (taskProgressOwner !== owner) return@launch
            // 播放会话期间后台扫描本来就被设计成挂起（PlaybackScanGate），不算卡死
            if (PlaybackScanGate.isPaused()) {
                taskProgressUpdatedAt = SystemClock.elapsedRealtime()
                continue
            }
            val silentMs = SystemClock.elapsedRealtime() - taskProgressUpdatedAt
            if (silentMs >= PROGRESS_STALL_TIMEOUT_MS) {
                TraceLog.warn("task", "进度条静默 ${silentMs}ms 无更新（${_taskProgress.value?.title ?: "-"}），自动收起")
                finishTaskProgress(owner)
                return@launch
            }
        }
    }
}

private fun AppViewModel.stopTaskProgressWatchdog() {
    taskProgressStallJob?.cancel()
    taskProgressStallJob = null
}

/** 任务结束（成功/取消/异常都调用）：只有当前占用者才能把进度条收掉 */
internal fun AppViewModel.finishTaskProgress(owner: Any) {
    if (taskProgressOwner !== owner) return
    taskProgressOwner = null
    _taskProgress.value = null
    stopTaskProgressWatchdog()
}

/** 强制清空（切换订阅源、停止预览图等需要立刻打断反馈的场景） */
internal fun AppViewModel.clearTaskProgress() {
    taskProgressOwner = null
    _taskProgress.value = null
    stopTaskProgressWatchdog()
}

/** 点「重试」：按失败任务类型重新触发同一件事 */
internal fun AppViewModel.retryTaskProgress() {
    val retry = _taskProgress.value?.retry ?: return
    clearTaskProgress()
    when (retry) {
        TaskRetry.SOURCE_RELOAD -> reloadSources()
        TaskRetry.EPG_RELOAD -> reloadEpgSources()
        TaskRetry.THUMBNAIL -> generateMissingThumbnails(_channels.value)
    }
}

/**
 * 底部进度条：订阅源刷新、EPG 拉取、预览图批量生成这类耗时操作的统一反馈。
 *
 * 不用 OSD 承担：OSD 在竖屏本来就不渲染，这些操作又大多发生在竖屏列表页。
 * 完成后自动收起，失败时保留一条带「重试」的提示。
 */
@Composable
internal fun AppTaskProgressBar(viewModel: AppViewModel, modifier: Modifier = Modifier) {
    val progress by viewModel.taskProgress.collectAsState()
    AnimatedVisibility(
        visible = progress != null,
        enter = fadeIn(),
        exit = fadeOut(),
        modifier = modifier
    ) {
        val info = progress ?: return@AnimatedVisibility
        Box(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
            contentAlignment = Alignment.Center
        ) {
            Surface(
                color = Color(0xE61F2124),
                shape = RoundedCornerShape(12.dp),
                border = BorderStroke(0.5.dp, Color.White.copy(alpha = 0.16f))
            ) {
                Column(modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        if (!info.failed && info.indeterminate) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(14.dp),
                                color = Color.White.copy(alpha = 0.85f),
                                strokeWidth = 1.8.dp
                            )
                            Spacer(modifier = Modifier.width(8.dp))
                        }
                        Text(
                            text = info.text,
                            color = Color.White,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.Medium,
                            modifier = Modifier.weight(1f)
                        )
                        if (info.failed && info.retry != null) {
                            TextButton(
                                onClick = { viewModel.retryTaskProgress() },
                                modifier = Modifier.tvFocusBorder()
                            ) {
                                Text("重试", color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.Medium)
                            }
                        }
                    }
                    if (!info.failed && !info.indeterminate) {
                        Spacer(modifier = Modifier.height(6.dp))
                        LinearProgressIndicator(
                            progress = { (info.done.toFloat() / info.total.toFloat()).coerceIn(0f, 1f) },
                            modifier = Modifier.fillMaxWidth().height(2.dp),
                            color = Color.White,
                            trackColor = Color.White.copy(alpha = 0.18f)
                        )
                    }
                }
            }
        }
    }
}
