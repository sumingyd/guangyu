package com.iptv.scanner.editor.pro.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder

/**
 * 共用空态：一行居中文案 + 可选副标题 + 可选一个主按钮（APTV 的做法，不画插图）。
 *
 * 七个列表（频道/收藏/搜索/订阅源/本地/节目单/音乐）统一走这里，避免各处各写一套
 * 有的只有一行字、有的带插图带按钮，风格不一致。
 *
 * 布局约束：
 * - 组件自身只 `fillMaxWidth`，不强制占满高度；需要整页居中的调用方传 `Modifier.fillMaxSize()`，
 *   放在可滚动容器（verticalScroll）里时不会因为无限高度约束崩溃。
 * - [primaryAction] 是主按钮（如「添加订阅源」「重试」），[secondaryAction] 是次要的描边按钮，
 *   文案与动作都由调用方按各自场景给，组件不猜。
 */
@Composable
internal fun EmptyStateView(
    title: String,
    subtitle: String = "",
    loading: Boolean = false,
    primaryAction: Pair<String, () -> Unit>? = null,
    secondaryAction: Pair<String, () -> Unit>? = null,
    primaryActionFocusRequester: FocusRequester? = null,
    modifier: Modifier = Modifier,
    /** 按钮行之后的补充内容（例如本地列表的多个导入入口） */
    extra: (@Composable () -> Unit)? = null,
) {
    Column(
        modifier = modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 20.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center
    ) {
        if (loading) {
            CircularProgressIndicator(
                modifier = Modifier.size(26.dp),
                color = MaterialTheme.colorScheme.primary,
                strokeWidth = 2.5.dp
            )
            Spacer(modifier = Modifier.height(14.dp))
        }
        Text(
            text = title,
            color = MaterialTheme.colorScheme.onSurface,
            fontSize = 15.sp,
            fontWeight = FontWeight.Medium,
            textAlign = TextAlign.Center
        )
        if (subtitle.isNotBlank()) {
            Spacer(modifier = Modifier.height(8.dp))
            Text(
                text = subtitle,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 12.sp,
                lineHeight = 18.sp,
                textAlign = TextAlign.Center,
                // 关键词/路径可能很长，限制行数避免撑破空态布局
                maxLines = 3,
                overflow = TextOverflow.Ellipsis
            )
        }
        if (primaryAction != null || secondaryAction != null) {
            Spacer(modifier = Modifier.height(18.dp))
            Row(
                horizontalArrangement = Arrangement.spacedBy(12.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                primaryAction?.let { (label, action) ->
                    Button(
                        onClick = action,
                        modifier = Modifier
                            .then(
                                if (primaryActionFocusRequester != null)
                                    Modifier.focusRequester(primaryActionFocusRequester)
                                else Modifier
                            )
                            .tvFocusBorder()
                    ) {
                        Text(label, fontSize = 13.sp)
                    }
                }
                secondaryAction?.let { (label, action) ->
                    OutlinedButton(onClick = action, modifier = Modifier.tvFocusBorder()) {
                        Text(label, fontSize = 13.sp)
                    }
                }
            }
        }
        if (extra != null) {
            Spacer(modifier = Modifier.height(10.dp))
            extra()
        }
    }
}
