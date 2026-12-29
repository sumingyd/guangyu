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
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder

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
    if (failed) taskProgressOwner = null
}

/** 任务结束（成功/取消/异常都调用）：只有当前占用者才能把进度条收掉 */
internal fun AppViewModel.finishTaskProgress(owner: Any) {
    if (taskProgressOwner !== owner) return
    taskProgressOwner = null
    _taskProgress.value = null
}

/** 强制清空（切换订阅源、停止预览图等需要立刻打断反馈的场景） */
internal fun AppViewModel.clearTaskProgress() {
    taskProgressOwner = null
    _taskProgress.value = null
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
