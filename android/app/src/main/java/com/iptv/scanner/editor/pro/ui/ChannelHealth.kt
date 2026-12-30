package com.iptv.scanner.editor.pro.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.player.probe.ProbeOutcome

/**
 * 频道健康状态：直接消费探针已有的结论，不改判定口径。
 *
 * 与延迟数字的关系：失败态（超时/连不上/无媒体）不再展示毫秒数，避免「连不上」旁边
 * 还挂着 320ms 这种自相矛盾的信息；正常态继续按原样展示延迟。
 * 关闭「显示延迟」开关只隐藏毫秒数字，健康角标仍然保留（它是状态，不是密度信息）。
 */
internal enum class ChannelHealth {
    /** 探针拿到轨道信息，可播放 */
    OK,

    /** 建连或读取超时 */
    TIMEOUT,

    /** 连不上：DNS/拒连/TLS/HTTP 错误 */
    UNREACHABLE,

    /** 连上了但没有可播的音频/视频轨道 */
    NO_MEDIA,
}

/** 失败态：卡片上必须印出原因（超时/连不上/无媒体） */
internal val ChannelHealth.isFailure: Boolean
    get() = this == ChannelHealth.TIMEOUT || this == ChannelHealth.UNREACHABLE || this == ChannelHealth.NO_MEDIA

/** 探针结论 → 健康角标；UNSUPPORTED（udp/rtp 等无连接协议）与 CANCELLED 不印 */
internal fun ProbeOutcome.toChannelHealth(): ChannelHealth? = when (this) {
    ProbeOutcome.OK -> ChannelHealth.OK
    ProbeOutcome.TIMEOUT -> ChannelHealth.TIMEOUT
    ProbeOutcome.UNREACHABLE -> ChannelHealth.UNREACHABLE
    ProbeOutcome.NO_MEDIA -> ChannelHealth.NO_MEDIA
    ProbeOutcome.UNSUPPORTED, ProbeOutcome.CANCELLED -> null
}

/**
 * 按条目来源决定这条探针结论要不要印成健康角标。
 *
 * 本地条目（本地视频、本地音乐、列表里的本地路径）不是网络流：探针读的是本机文件，
 * 失败只说明文件读不了，印成「连不上」「超时」是错的。这类条目的可读性由
 * [LocalMediaValidity] 单独校验，失效时列表里标「文件不存在 / 无法读取」。
 * 订阅源与内置映射等网络条目照旧按探针结论印角标。
 */
internal fun probeHealthOf(url: String, outcome: ProbeOutcome): ChannelHealth? =
    if (isLocalMediaUrl(url)) null else outcome.toChannelHealth()

/**
 * 频道卡片健康角标。
 *
 * - 失败态：印「超时」「连不上」「无媒体」，不受「显示延迟」开关影响；
 * - 可播放 + 显示延迟：印毫秒数（按快/中/慢着色，与改造前一致）；
 * - 可播放 + 不显示延迟：只印一个小绿点；
 * - 探针没有结论（未探测 / 不支持 / 已取消）：什么都不印。
 */
@Composable
internal fun ChannelHealthBadge(
    health: ChannelHealth?,
    latency: Int?,
    showLatency: Boolean,
    fontSize: TextUnit = 9.sp,
    /** true = 浮在封面图上，需要自带的深色底；false = 放在文字行里，用浅色徽章底 */
    overlay: Boolean = false,
    modifier: Modifier = Modifier,
) {
    val failed = health == ChannelHealth.TIMEOUT ||
        health == ChannelHealth.UNREACHABLE ||
        health == ChannelHealth.NO_MEDIA
    val latencyMs =
        if (!failed && showLatency && latency != null && latency > 0) latency else null
    val showDot = !failed && latencyMs == null && health == ChannelHealth.OK
    if (!failed && latencyMs == null && !showDot) return

    val label = when (health) {
        ChannelHealth.TIMEOUT -> "超时"
        ChannelHealth.UNREACHABLE -> "连不上"
        ChannelHealth.NO_MEDIA -> "无媒体"
        else -> null
    }
    val labelColor: Color = when (health) {
        ChannelHealth.TIMEOUT -> tvPalette.warning
        ChannelHealth.UNREACHABLE -> if (overlay) tvPalette.dangerSoft else tvPalette.danger
        ChannelHealth.NO_MEDIA ->
            if (overlay) Color.White.copy(alpha = 0.85f) else MaterialTheme.colorScheme.onSurfaceVariant
        else -> MaterialTheme.colorScheme.onSurfaceVariant
    }
    val latencyColor = latencyMs?.let {
        when {
            it < 200 -> tvPalette.success
            it < 500 -> tvPalette.warning
            else -> tvPalette.danger
        }
    }

    if (overlay) {
        Surface(
            color = Color.Black.copy(alpha = 0.6f),
            shape = RoundedCornerShape(4.dp),
            modifier = modifier
        ) {
            Box(modifier = Modifier.padding(horizontal = 4.dp, vertical = 1.dp)) {
                BadgeText(label, latencyMs, latencyColor, labelColor, fontSize)
            }
        }
    } else if (label != null) {
        Surface(color = labelColor.copy(alpha = 0.15f), shape = RoundedCornerShape(4.dp), modifier = modifier) {
            Box(modifier = Modifier.padding(horizontal = 5.dp, vertical = 1.dp)) {
                BadgeText(label, null, null, labelColor, fontSize)
            }
        }
    } else {
        Box(modifier = modifier) {
            BadgeText(null, latencyMs, latencyColor, labelColor, fontSize)
        }
    }
}

@Composable
private fun BadgeText(
    label: String?,
    latencyMs: Int?,
    latencyColor: Color?,
    labelColor: Color,
    fontSize: TextUnit,
) {
    when {
        label != null -> Text(
            text = label,
            color = labelColor,
            fontSize = fontSize,
            fontWeight = FontWeight.Medium
        )
        latencyMs != null -> Text(
            text = "${latencyMs}ms",
            color = latencyColor ?: labelColor,
            fontSize = fontSize,
            fontWeight = FontWeight.Medium
        )
        else -> Box(
            modifier = Modifier
                .padding(horizontal = 1.dp)
                .size(6.dp)
                .clip(CircleShape)
                .background(tvPalette.success)
        )
    }
}
