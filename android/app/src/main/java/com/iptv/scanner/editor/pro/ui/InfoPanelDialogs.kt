package com.iptv.scanner.editor.pro.ui

import android.content.Context
import android.content.res.Configuration
import android.os.Build
import android.util.Log
import androidx.compose.runtime.key
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.blur
import androidx.compose.ui.draw.shadow
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AspectRatio
import androidx.compose.material.icons.filled.Brightness4
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.CropFree
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.LockOpen
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PictureInPicture
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material.icons.filled.VideoLibrary
import androidx.compose.material.icons.filled.VolumeOff
import androidx.compose.material.icons.filled.VolumeUp
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.RadioButton
import androidx.activity.compose.BackHandler
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.movableContentOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.style.TextAlign
import com.iptv.scanner.editor.pro.R
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import coil.compose.AsyncImage
import kotlinx.coroutines.delay
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import com.iptv.scanner.editor.pro.data.ReminderItem
import com.iptv.scanner.editor.pro.data.UserPrefs
import com.iptv.scanner.editor.pro.data.IptvChannel
import com.iptv.scanner.editor.pro.mpv.MPVView
import com.iptv.scanner.editor.pro.mpv.MPVViewLike
import com.iptv.scanner.editor.pro.player.PlayerType
import com.iptv.scanner.editor.pro.player.ProgressHelper
import com.iptv.scanner.editor.pro.ui.ChannelTab
import com.iptv.scanner.editor.pro.ui.theme.PlayerOverlayColors
import com.iptv.scanner.editor.pro.ui.theme.rememberPlayerOverlayColors
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import androidx.compose.foundation.focusGroup
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalView
import androidx.media3.ui.PlayerView
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.DeleteSweep
import androidx.compose.material3.AlertDialog
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.asComposeRenderEffect
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.foundation.layout.PaddingValues
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import android.net.Uri
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.material.icons.filled.FileOpen
import androidx.compose.material.icons.filled.Movie
import androidx.compose.material.icons.filled.PlayCircle
import androidx.compose.material.icons.filled.Link
import androidx.compose.material.icons.filled.Web
import androidx.compose.material.icons.filled.Radar
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.GridView
import androidx.compose.material.icons.filled.ViewList
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.items as gridItems
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.rememberScrollState
import com.iptv.scanner.editor.pro.player.CatchupHelper
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.material3.SheetState
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Cloud
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.SwapHoriz
import java.io.File

@Composable
internal fun OsdView(
    title: String,
    subtitle: String,
    extra: String,
    modifier: Modifier = Modifier
        .statusBarsPadding()
        .padding(top = 48.dp)
        .padding(horizontal = 16.dp)
) {
    Surface(
        color = MaterialTheme.colorScheme.surface.copy(alpha = 0.9f),
        shape = RoundedCornerShape(8.dp),
        modifier = modifier
    ) {
        Column(
            modifier = Modifier
                .padding(horizontal = 16.dp, vertical = 10.dp)
        ) {
            Text(
                text = title,
                color = MaterialTheme.colorScheme.onSurface,
                fontSize = 14.sp,
                fontWeight = FontWeight.Medium
            )
            if (subtitle.isNotEmpty()) {
                Spacer(modifier = Modifier.height(2.dp))
                Text(
                    text = subtitle,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 12.sp
                )
            }
            if (extra.isNotEmpty()) {
                Spacer(modifier = Modifier.height(2.dp))
                Text(
                    text = extra,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 11.sp
                )
            }
        }
    }
}

// -----------------------------------------------------------------
// 提醒触发弹窗（节目即将开始时弹出）
// 与 PC 端 ui/dialogs/reminder_popup.py 对齐
/**
 * 提醒弹窗：节目即将开始时弹出，提供"切换频道"和"稍后"两个选项。
 *
 * - 全屏半透明遮罩
 * - 中央卡片显示节目信息
 * - "切换频道"：切到目标频道并关闭弹窗
 * - "稍后"：仅关闭弹窗
 */
@Composable
internal fun ReminderPopup(
    reminder: ReminderItem,
    onAccept: () -> Unit,
    onDismiss: () -> Unit
) {
    val isAptv = LocalConfiguration.current.orientation == Configuration.ORIENTATION_PORTRAIT
    // 定时自动弹出的提醒必须接管遥控器焦点：出现时把焦点请求到主按钮，并把整个弹窗设为焦点组，
    // 否则焦点仍留在背后的列表上，方向键会在背景里移动且看不到焦点框。
    val acceptFocusRequester = remember { FocusRequester() }
    LaunchedEffect(Unit) {
        delay(50)
        runCatching { acceptFocusRequester.requestFocus() }
    }
    // 弹窗关闭后焦点随弹窗节点一起被移除，需要把焦点交还给下层第一个可聚焦元素，否则焦点框消失。
    val focusManager = LocalFocusManager.current
    val popupHostView = LocalView.current
    DisposableEffect(Unit) {
        onDispose {
            popupHostView.post {
                val moved = runCatching {
                    focusManager.moveFocus(FocusDirection.Next)
                }.getOrDefault(false)
                if (!moved) {
                    runCatching { focusManager.moveFocus(FocusDirection.Down) }
                }
            }
        }
    }
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color(0xAA000000))
            .clickable(enabled = false) {},  // 阻断背景点击
        contentAlignment = Alignment.Center
    ) {
        Surface(
            color = if (isAptv) MaterialTheme.colorScheme.surface else MaterialTheme.colorScheme.surfaceVariant,
            shape = RoundedCornerShape(12.dp),
            modifier = Modifier.fillMaxWidth(0.85f)
        ) {
            Column(
                modifier = Modifier.padding(20.dp).focusGroup(),
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                // 顶部图标
                Icon(
                    Icons.Default.Notifications,
                    contentDescription = null,
                    tint = if (isAptv) AptvAccent else tvPalette.favorite,
                    modifier = Modifier
                        .width(48.dp)
                        .height(48.dp)
                )
                Spacer(modifier = Modifier.height(12.dp))

                // 标题
                Text(
                    text = "节目即将开始",
                    color = MaterialTheme.colorScheme.onSurface,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.Medium
                )
                Spacer(modifier = Modifier.height(16.dp))

                // 节目信息卡片
                Surface(
                    color = MaterialTheme.colorScheme.surfaceVariant,
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text(
                            text = reminder.programTitle.ifBlank { "（未命名节目）" },
                            color = MaterialTheme.colorScheme.onSurface,
                            fontSize = 15.sp,
                            fontWeight = FontWeight.Medium,
                            maxLines = 2
                        )
                        if (reminder.channelName.isNotEmpty()) {
                            Spacer(modifier = Modifier.height(4.dp))
                            Text(
                                text = "频道: ${reminder.channelName}",
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                fontSize = 12.sp
                            )
                        }
                        if (reminder.startTs > 0) {
                            Spacer(modifier = Modifier.height(2.dp))
                            val timeStr = java.text.SimpleDateFormat(
                                "MM-dd HH:mm",
                                java.util.Locale.getDefault()
                            ).format(java.util.Date(reminder.startTs))
                            Text(
                                text = "开始: $timeStr",
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                fontSize = 12.sp
                            )
                        }
                    }
                }
                Spacer(modifier = Modifier.height(20.dp))

                // 按钮行
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    OutlinedButton(
                        onClick = onDismiss,
                        modifier = Modifier.weight(1f).rowStartFocus().tvFocusBorder()
                    ) {
                        Text("稍后", color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Button(
                        onClick = onAccept,
                        modifier = Modifier.weight(1f).tvFocusBorder()
                            .focusRequester(acceptFocusRequester)
                            .focusProperties { right = acceptFocusRequester }
                    ) {
                        Text("切换频道")
                    }
                }
            }
        }
    }
}

// -----------------------------------------------------------------
// 快捷工具栏 (QuickActionBar)
//
// 在视频控制层中提供常用功能的快捷入口，避免每次都要打开主菜单。
// 图标颜色随深色/浅色主题自适应。
/**
 * 频道信息弹窗（播放页信息按钮 / 频道列表长按「查看频道详情」）。
 *
 * 播放页下方「信息」页签已经完整列出播放与媒体参数（动态范围 / 分辨率 / 编码 / 解码 /
 * 码率 / 缓冲 / 丢帧…），弹窗不再重复那套网格，只留两类内容：
 *  1. 播放中不离开画面就要盯的几个实时值：帧率、码率、播放器、缓冲时长；
 *  2. 页签里没有的频道元数据：来源、URL、回看地址、EPG 匹配来源、分类 / 频道号。
 * 条目固定、不按「有没有值」增删，两秒刷新只换文字不换行数，不会上下跳动；
 * 长值（URL / 回看地址 / EPG 明细）默认单行省略，点一下展开看全。
 * 竖屏是窄卡片；横屏分屏 / TV 用宽卡片（Dialog 默认宽度在 2000px 宽的屏上又窄又长）。
 */
@Composable
internal fun ChannelInfoDialog(viewModel: AppViewModel) {
    val playingChannel by viewModel.currentChannel.collectAsState()
    // 长按菜单的「查看频道详情」可以指定任意频道：infoIdx>=0 时以它为准，
    // 否则（播放页信息按钮）跟随当前播放频道。
    val infoIdx by viewModel.channelInfoIdx.collectAsState()
    val playingIdx by viewModel.currentIdx.collectAsState()
    val allChannels by viewModel.channels.collectAsState()
    val targetIdx = if (infoIdx >= 0) infoIdx else playingIdx
    val currentChannel = if (infoIdx >= 0) allChannels.getOrNull(infoIdx) else playingChannel
    // 播放中频道才拿得到实时数值与 EPG 匹配来源，查看其它频道时按缓存展示
    val isPlayingTarget = targetIdx >= 0 && targetIdx == playingIdx
    val displayInfo by viewModel.channelDisplayInfo.collectAsState()
    // 本地条目失效（文件被删 / SAF 授权被撤销）时在详情里显式提示
    val invalidLocalMedia by viewModel.localMediaInvalid.collectAsState()
    val mpv = viewModel.mpv
    val fileLoaded by mpv.fileLoaded.collectAsState()
    val playerType by viewModel.playerType.collectAsState()
    val currentVo by viewModel.currentVo.collectAsState()
    val currentProgram = if (isPlayingTarget) viewModel.getCurrentProgram()
        else if (targetIdx >= 0) viewModel.getCachedCurrentProgram(targetIdx) else null
    val playingEpgMeta by viewModel.currentEpgMeta.collectAsState()
    val epgMeta = if (isPlayingTarget) playingEpgMeta else viewModel.epgMetaCache[targetIdx]
    val config = LocalConfiguration.current
    val wide = config.orientation != Configuration.ORIENTATION_PORTRAIT && config.screenWidthDp >= 600
    val hasLive = isPlayingTarget && fileLoaded

    // 弹窗打开期间每 2 秒刷新一次：切到 4K / HLG 频道后帧率与码率要跟着变。
    // 行数与列宽固定、数值单行省略，刷新只换文字，不会引起重排跳动。
    var mediaTick by remember { mutableStateOf(0L) }
    LaunchedEffect(hasLive) {
        if (!hasLive) return@LaunchedEffect
        while (true) {
            mediaTick = System.currentTimeMillis()
            delay(2000L)
        }
    }
    // 取数放后台线程：getMediaInfo 单次 2~40ms，4K 解码期会更久，不能占组合主线程
    val mediaInfo by produceState(initialValue = emptyMap<String, String?>(), mediaTick, hasLive) {
        value = if (hasLive) withContext(Dispatchers.Default) { mpv.getMediaInfo() } else emptyMap()
    }
    // video-bitrate 是 int64 属性，按 int 读；与信息页签 / 底栏徽章同一数据源
    val liveBitrate by produceState<Int?>(initialValue = null, mediaTick, hasLive) {
        value = if (hasLive) withContext(Dispatchers.Default) { mpv.getPropertyInt("video-bitrate") } else null
    }
    // mpv 取不到的一律「—」：不填 0、不写「未知」
    fun infoValue(key: String): String? =
        mediaInfo[key]?.takeIf { it.isNotEmpty() && it != "null" && it != "0" && it != "0.000" }

    val fpsText = infoValue("fps")?.let { raw ->
        raw.toFloatOrNull()?.let { f ->
            if (f == f.toInt().toFloat()) f.toInt().toString() else String.format("%.2f", f)
        } ?: raw
    } ?: "—"
    val bitrateText = (liveBitrate?.takeIf { it > 0 }?.toLong()
        ?: infoValue("bitrate")?.toLongOrNull()?.takeIf { it > 0 })
        ?.let { formatBitrateCompact(it) } ?: "—"
    val voText = infoValue("vo") ?: currentVo.takeIf { it.isNotBlank() }
    val playerPathText = if (!hasLive) "—"
        else listOfNotNull(playerType.name, voText).joinToString(" · ").ifEmpty { "—" }
    val cacheText = infoValue("cacheDuration")?.let { raw ->
        raw.toDoubleOrNull()?.let { seconds -> String.format("%.1f s", seconds) } ?: raw
    } ?: "—"
    // 实时区固定四格：都只在这里出现一次，页签五格（动态范围/分辨率/编码/音频/解码）不重复
    val liveCells = listOf(
        "帧率" to fpsText,
        "码率" to bitrateText,
        "播放器" to playerPathText,
        "缓冲" to cacheText
    )

    // 当前源：订阅源名 + 实际播放地址；长地址单行省略，点一下展开
    val urlValue = currentChannel?.url.orEmpty()
    val catchupUrlValue = currentChannel?.let { ch ->
        if (ch.catchup.isNotEmpty() && ch.catchup != "none") {
            if (ch.catchupSource.isNotEmpty()) ch.catchupSource else ch.catchup
        } else ""
    }.orEmpty()
    // 本地条目判定要覆盖 content:// / file:// 与绝对路径（本地视频导入后是绝对路径）
    val isLocalMedia = isLocalMediaUrl(urlValue)
    val sourceText = currentChannel?.source?.takeIf { it.isNotEmpty() }
        ?: if (isLocalMedia) "本地文件" else "—"

    // EPG 匹配来源：展开后补上频道名 / epgId / 命中层级，省掉三行固定字段
    val channelEpgMeta = epgMeta
    val epgSourceText: String = when {
        currentChannel == null || isLocalMedia -> "—"
        channelEpgMeta == null -> "查询中…"
        channelEpgMeta.matched -> channelEpgMeta.sourceName.ifEmpty {
            channelEpgMeta.sourceUrl.ifEmpty { "未知源" }
        }
        else -> "未匹配"
    }
    val epgDetail = channelEpgMeta?.takeIf { it.matched }?.let { meta ->
        listOfNotNull(
            meta.epgName.ifEmpty { meta.epgId }.takeIf { it.isNotEmpty() }?.let { "频道 $it" },
            meta.epgId.takeIf { it.isNotEmpty() }?.let { "ID $it" },
            meta.tier.takeIf { it.isNotEmpty() }?.let { "命中 $it" }
        ).joinToString(" · ")
    }.orEmpty()

    val sourceFields = buildList {
        add(ChannelInfoField("来源", sourceText))
        if (urlValue.isNotEmpty()) add(ChannelInfoField("URL", urlValue, expandable = true))
        if (catchupUrlValue.isNotEmpty()) {
            add(ChannelInfoField("回看URL", catchupUrlValue, expandable = true))
        }
    }
    val channelFields = buildList {
        currentChannel?.let { ch ->
            if (ch.group.isNotEmpty()) add(ChannelInfoField("分类", ch.group))
            if (ch.tvgChno.isNotEmpty()) add(ChannelInfoField("频道号", ch.tvgChno))
            if (ch.catchup.isNotEmpty() && ch.catchup != "none" && ch.catchupDays.isNotEmpty()) {
                add(ChannelInfoField("回看天数", ch.catchupDays))
            }
            if (ch.url in invalidLocalMedia) add(ChannelInfoField("本地文件", "已失效，请重新选择"))
            if (ch.tvgId.isNotEmpty()) add(ChannelInfoField("TVG-ID", ch.tvgId, expandable = true))
            // 只报异常档：有效是常态，不再单独占一行
            val validityText = when {
                ch.validity == "suspected" -> "疑似"
                ch.validity == "invalid" -> "不可用"
                ch.validity.isNullOrEmpty() && ch.valid == false -> "不可用"
                else -> ""
            }
            if (validityText.isNotEmpty()) add(ChannelInfoField("有效性", validityText))
            add(ChannelInfoField("EPG 源", epgSourceText, epgDetail, expandable = epgDetail.isNotEmpty()))
        }
    }

    // 长值展开状态：同一频道内只展开一项，点第二项自动收起上一项
    var expandedLabel by remember(currentChannel?.url) { mutableStateOf<String?>(null) }

    // 玻璃化弹窗（与退出确认弹窗同模式）：独立 window 走静态玻璃，
    // 非玻璃态由 fallbackColor 提供圆角实底，不叠加 background 防黑直角
    val glass = LocalLiquidGlass.current &&
        com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported()
    // TV/横屏遥控器：弹窗是独立 window，不主动抢焦点时方向键常留在下层界面上
    val closeFocusRequester = remember { FocusRequester() }
    LaunchedEffect(wide) {
        // 同 PanelScaffold：遥控器确认键的 KeyUp 若在弹窗出现后立刻落到关闭按钮，
        // 会「打开即关闭」，因此延后到按键序列结束再抢焦点
        if (wide) {
            delay(220)
            runCatching { closeFocusRequester.requestFocus() }
        }
    }

    val labelWidth = if (wide) 76.dp else 60.dp

    val header: @Composable () -> Unit = {
        Row(verticalAlignment = Alignment.CenterVertically) {
            val logo = currentChannel?.logo.orEmpty()
            if (logo.isNotEmpty()) {
                AsyncImage(
                    model = logo,
                    contentDescription = null,
                    modifier = Modifier
                        .size(40.dp)
                        .clip(RoundedCornerShape(4.dp)),
                    contentScale = ContentScale.Fit
                )
                Spacer(modifier = Modifier.width(8.dp))
            }
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    // 标题用带分辨率后缀的显示名：同名多路流在标题就能区分；
                    // 查看非播放频道的详情时 displayInfo 属于当前播放频道，改用频道名
                    text = (if (isPlayingTarget) displayInfo.name else "")
                        .ifEmpty { currentChannel?.name ?: "频道信息" },
                    color = MaterialTheme.colorScheme.onSurface,
                    fontSize = 16.sp,
                    fontWeight = FontWeight.Medium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
                // 当前节目只占标题下一行：页签「节目」里有完整节目单，不再单独开一段
                val programTitle = currentProgram?.title.orEmpty()
                if (programTitle.isNotEmpty()) {
                    Text(
                        text = programTitle,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 11.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
            }
        }
    }

    val content: @Composable () -> Unit = {
        if (currentChannel == null) {
            Text(
                text = "未选择频道",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 14.sp
            )
        } else {
            // 实时值：只在看当前播放频道时出现，数值取不到也占位写「—」，行数不随刷新变化
            if (isPlayingTarget) {
                ChannelInfoSectionTitle("实时")
                Spacer(modifier = Modifier.height(4.dp))
                // 两列排布：与下方「当前源 / 频道」两组同宽对齐，播放器路径这类较长数值也不会被截
                val columns = 2
                liveCells.chunked(columns).forEach { rowCells ->
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        rowCells.forEach { (label, value) ->
                            LiveMetricCell(label, value, wide, Modifier.weight(1f))
                        }
                        repeat(columns - rowCells.size) { Spacer(modifier = Modifier.weight(1f)) }
                    }
                }
                Spacer(modifier = Modifier.height(10.dp))
            }
            // 源与频道两组：窄屏上下排，宽屏（横屏分屏 / TV）左右并排——
            // 并排后整块不用滚动就能看全，遥控器也不会因为「只能看一半」而读不到频道字段
            val toggleField: (String) -> Unit = { label ->
                expandedLabel = if (expandedLabel == label) null else label
            }
            if (wide) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(20.dp)
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        ChannelInfoSectionTitle("当前源")
                        Spacer(modifier = Modifier.height(2.dp))
                        ChannelInfoFieldList(sourceFields, expandedLabel, true, labelWidth, toggleField)
                    }
                    Column(modifier = Modifier.weight(1f)) {
                        if (channelFields.isNotEmpty()) {
                            ChannelInfoSectionTitle("频道")
                            Spacer(modifier = Modifier.height(2.dp))
                            ChannelInfoFieldList(channelFields, expandedLabel, true, labelWidth, toggleField)
                        }
                    }
                }
            } else {
                ChannelInfoSectionTitle("当前源")
                Spacer(modifier = Modifier.height(2.dp))
                ChannelInfoFieldList(sourceFields, expandedLabel, false, labelWidth, toggleField)
                if (channelFields.isNotEmpty()) {
                    Spacer(modifier = Modifier.height(8.dp))
                    ChannelInfoSectionTitle("频道")
                    Spacer(modifier = Modifier.height(2.dp))
                    ChannelInfoFieldList(channelFields, expandedLabel, false, labelWidth, toggleField)
                }
            }
        }
    }

    val closeRow: @Composable () -> Unit = {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.End
        ) {
            Button(
                onClick = { viewModel.toggleChannelInfo() },
                modifier = Modifier
                    .tvFocusBorder()
                    .then(if (wide) Modifier.focusRequester(closeFocusRequester) else Modifier)
            ) {
                Text("关闭")
            }
        }
    }

    val body: @Composable () -> Unit = {
        if (wide) {
            // 关闭按钮固定在卡片底部，不跟着字段一起滚走
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(max = (config.screenHeightDp * 0.86f).dp)
                    .padding(16.dp)
                    .focusGroup()
            ) {
                header()
                Spacer(modifier = Modifier.height(10.dp))
                Column(
                    modifier = Modifier
                        .weight(1f, fill = false)
                        .verticalScroll(rememberScrollState())
                ) {
                    content()
                }
                Spacer(modifier = Modifier.height(10.dp))
                closeRow()
            }
        } else {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(16.dp)
                    .verticalScroll(rememberScrollState())
                    .focusGroup()
            ) {
                header()
                Spacer(modifier = Modifier.height(10.dp))
                content()
                Spacer(modifier = Modifier.height(12.dp))
                closeRow()
            }
        }
    }

    if (wide) {
        Dialog(
            onDismissRequest = { viewModel.toggleChannelInfo() },
            properties = DialogProperties(
                usePlatformDefaultWidth = false,
                dismissOnBackPress = true,
                dismissOnClickOutside = false
            )
        ) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(
                        Color.Black.copy(
                            alpha = if (com.iptv.scanner.editor.pro.ui.theme.isDarkTheme()) 0.62f else 0.42f
                        )
                    ),
                contentAlignment = Alignment.Center
            ) {
                com.iptv.scanner.editor.pro.ui.theme.LiquidGlassSurface(
                    enabled = glass,
                    cornerRadius = 20.dp,
                    staticGlass = true,
                    fallbackColor = MaterialTheme.colorScheme.surface,
                    modifier = Modifier
                        .widthIn(max = 900.dp)
                        .fillMaxWidth()
                ) {
                    body()
                }
            }
        }
    } else {
        Dialog(onDismissRequest = { viewModel.toggleChannelInfo() }) {
            com.iptv.scanner.editor.pro.ui.theme.LiquidGlassSurface(
                enabled = glass,
                cornerRadius = 20.dp,
                staticGlass = true,
                fallbackColor = MaterialTheme.colorScheme.surface,
                modifier = Modifier.fillMaxWidth()
            ) {
                body()
            }
        }
    }
}

/** 弹窗分组标题：小字 + 强调色，替代原来一层层的填充卡片 */
@Composable
private fun ChannelInfoSectionTitle(text: String) {
    Text(
        text = text,
        color = tvPalette.accentText,
        fontSize = 11.sp,
        fontWeight = FontWeight.Medium
    )
}

/**
 * 实时诊断单元格：数值在上单行省略、标签在下不折行。
 * 两行高固定，2 秒刷新只换文字，不会让整块面板跳动。
 */
@Composable
private fun LiveMetricCell(
    label: String,
    value: String,
    wide: Boolean,
    modifier: Modifier = Modifier
) {
    Column(
        modifier = modifier,
        verticalArrangement = Arrangement.spacedBy(1.dp)
    ) {
        Text(
            text = label,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            fontSize = 10.sp,
            maxLines = 1
        )
        Text(
            text = value,
            color = tvPalette.accentText,
            fontSize = if (wide) 14.sp else 13.sp,
            fontWeight = FontWeight.Medium,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

/** 弹窗里的一行元数据：值与明细都长，默认单行省略，展开才换行 */
private data class ChannelInfoField(
    val label: String,
    val value: String,
    val detail: String = "",
    val expandable: Boolean = false
)

/**
 * 一组元数据行：宽屏「当前源 / 频道」两列并排时共用同一套行渲染。
 */
@Composable
private fun ChannelInfoFieldList(
    fields: List<ChannelInfoField>,
    expandedLabel: String?,
    wide: Boolean,
    labelWidth: androidx.compose.ui.unit.Dp,
    onToggle: (String) -> Unit
) {
    fields.forEach { field ->
        ChannelInfoFieldRow(
            field = field,
            expanded = expandedLabel == field.label,
            wide = wide,
            labelWidth = labelWidth
        ) {
            onToggle(field.label)
        }
    }
}

/**
 * 元数据行：左标签右值，值单行省略；可展开的行点一下看全（URL / 回看地址 / EPG 明细）。
 * 展开只加高这一行，列宽与其它行位置不变。
 */
@Composable
private fun ChannelInfoFieldRow(
    field: ChannelInfoField,
    expanded: Boolean,
    wide: Boolean,
    labelWidth: androidx.compose.ui.unit.Dp,
    onToggle: () -> Unit
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp))
            .then(
                if (field.expandable) {
                    Modifier
                        .then(if (wide) Modifier.tvFocusBorder(cornerRadius = 8) else Modifier)
                        .clickable { onToggle() }
                } else Modifier
            )
            .padding(horizontal = 4.dp, vertical = 2.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                text = field.label,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 12.sp,
                maxLines = 1,
                modifier = Modifier.width(labelWidth)
            )
            Text(
                text = field.value,
                color = MaterialTheme.colorScheme.onSurface,
                fontSize = if (wide) 13.sp else 12.sp,
                fontWeight = FontWeight.Medium,
                maxLines = if (expanded) 6 else 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f)
            )
            if (field.expandable) {
                Icon(
                    imageVector = Icons.Default.KeyboardArrowDown,
                    contentDescription = if (expanded) "收起" else "展开",
                    tint = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier
                        .size(14.dp)
                        .rotate(if (expanded) 180f else 0f)
                )
            }
        }
        if (expanded && field.detail.isNotEmpty()) {
            Text(
                text = field.detail,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 11.sp,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(start = labelWidth, top = 2.dp)
            )
        }
    }
}

/**
 * 竖屏模式面板弹窗包装器：将全屏面板包装为居中弹窗
 * 半透明背景 + 圆角 + 边框，点击外部关闭
 */
@Composable
fun PortraitPanelDialog(
    onDismiss: () -> Unit,
    content: @Composable () -> Unit
) {
    val oc = rememberPlayerOverlayColors()
    // 玻璃门槛与工程其它弹层一致：API29+ 有 GraphicsLayer 就能画静态玻璃。
    // 此前这里用 API31 门槛，Android 10/11 的弹窗整块退化成实底，
    // 与底栏、退出确认弹窗、频道菜单的玻璃观感不一致。
    val glassSupported = com.iptv.scanner.editor.pro.ui.theme.isLiquidGlassSupported()
    val dialogShape = RoundedCornerShape(20.dp)
    val configuration = androidx.compose.ui.platform.LocalConfiguration.current
    val isLandscape = configuration.orientation == android.content.res.Configuration.ORIENTATION_LANDSCAPE
    val context = androidx.compose.ui.platform.LocalContext.current
    val isTv = context.packageManager.hasSystemFeature(android.content.pm.PackageManager.FEATURE_LEANBACK)
    val origDensity = androidx.compose.ui.platform.LocalDensity.current
    val dpiScale = if (isTv || isLandscape) (configuration.screenHeightDp / 720f).coerceIn(0.55f, 1f) else 1f
    val scaledDensity = androidx.compose.ui.unit.Density(origDensity.density * dpiScale, origDensity.fontScale)
    val scaledContent: @Composable () -> Unit = {
        androidx.compose.runtime.CompositionLocalProvider(androidx.compose.ui.platform.LocalDensity provides scaledDensity) {
            content()
        }
    }
    // TV/横屏弹窗统一覆盖：暗玻璃（彩条视频背景上白霜太透）+ 主色（AptvAccent），
    // 内部 Switch/按钮/FilterChip/输入框焦点色自动跟随，不再出现 Material 默认蓝
    val accentScheme = MaterialTheme.colorScheme.copy(
        // 文字类用途（TextButton/Switch 标签）用 accentText；
        // 选中承白字的容器（FilterChip）用 accentFill，白字 5.6:1
        primary = tvPalette.accentText,
        secondary = tvPalette.accentText,
        secondaryContainer = tvPalette.accentFill,
        onSecondaryContainer = tvPalette.accentOn
    )
    val accentedContent: @Composable () -> Unit = {
        MaterialTheme(colorScheme = accentScheme) { scaledContent() }
    }
    // 弹层遮罩：必须有 scrim 才能把底层频道列表/徽章压下去。
    // 浅色主题底层更亮，0.42 足够分离；深色主题需要 0.62 才压得住白字。
    val darkTheme = com.iptv.scanner.editor.pro.ui.theme.isDarkTheme()
    val scrimAlpha = if (darkTheme) 0.62f else 0.42f
    // 竖屏底部弹层：遮罩后面就是玻璃要「透」的那层内容。
    // 深色沿用 0.55 压暗；浅色用 0.34 —— 太浅（0.2x）时底下的行文字会直接糊在玻璃上，
    // 太深（0.55）又会把浅色底压成灰、玻璃看起来是一块发灰的实心板。
    val portraitScrimAlpha = if (darkTheme) 0.55f else 0.40f
    // 玻璃面板自身的衬底：深色 0.45 底下还有 40% 的暗霜，浅色霜层只有 10%~14%，
    // 所以浅色衬底要高出一档才能同档透光。0.60 + 浅色霜层 ≈ 0.65 的不透明度，
    // 与深色档（0.45 衬底 + 40% 暗霜 ≈ 0.67）基本一致：背后内容的轮廓、色块、
    // 大字号标题都能透出来，正文仍压在可读范围（实测见发版记录）。
    val sheetBaseAlpha = com.iptv.scanner.editor.pro.ui.theme.GlassTuning
        .params(darkTheme)
        .scaledAlpha(if (darkTheme) 0.45f else 0.65f)
    if (isTv) {
        // TV 端此前是「同窗口覆盖层」：遥控器确认键打开面板时，同一按键序列的 KeyUp
        // 仍落回底栏按钮，一次按键被算成两次 → 面板打开即关闭；改成独立 Dialog 窗口，
        // 与横屏分支一致后按键与焦点都留在新窗口内。
        Dialog(
            onDismissRequest = onDismiss,
            properties = DialogProperties(
                usePlatformDefaultWidth = false,
                dismissOnBackPress = true,
                dismissOnClickOutside = false
            )
        ) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color.Black.copy(alpha = scrimAlpha))
            ) {
            Box(
                modifier = Modifier
                    .align(Alignment.Center)
                    .fillMaxWidth(0.75f)
                    .fillMaxHeight(0.82f)
            ) {
                // TV 模式同样玻璃化：静态玻璃（独立 overlay 无法跨窗口采样，用静态光泽玻璃）
                com.iptv.scanner.editor.pro.ui.theme.LiquidGlassSurface(
                    enabled = LocalLiquidGlass.current && glassSupported,
                    cornerRadius = 20.dp,
                    staticGlass = true,
                    overlayDark = true,
                    fallbackColor = oc.topBarBg.copy(alpha = 0.85f),
                    modifier = Modifier.matchParentSize()
                ) {
                    // 暗玻璃弹窗：文字强制白系（浅色主题下 onSurface 会变黑字不可读）
                    com.iptv.scanner.editor.pro.ui.theme.DarkOverlayTheme { accentedContent() }
                }
            }
        }
        }
    } else if (isLandscape) {
        Dialog(
            onDismissRequest = onDismiss,
            properties = DialogProperties(
                usePlatformDefaultWidth = false,
                dismissOnBackPress = true,
                dismissOnClickOutside = false
            )
        ) {
            // 横屏弹窗原来只有居中的 75%×82% 玻璃卡片，Dialog 窗口其余区域完全透明，
            // 底层频道列表与徽章会直接透上来。这里补一层全屏 scrim + 居中容器。
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color.Black.copy(alpha = scrimAlpha)),
                contentAlignment = Alignment.Center
            ) {
                Box(
                    modifier = Modifier
                        // 横屏分屏原先 75%×82% 的卡片在 2000px 宽屏上仍然偏窄偏长的「竖屏感」，
                        // 这里放宽到 86%×88%，并给上限避免 TV 大屏无限拉伸
                        .fillMaxWidth(0.86f)
                        .widthIn(max = 1200.dp)
                        .fillMaxHeight(0.88f)
                ) {
                    // Dialog 为独立窗口，无法采样主窗口背景 —— 静态光泽玻璃降级
                    com.iptv.scanner.editor.pro.ui.theme.LiquidGlassSurface(
                        enabled = LocalLiquidGlass.current && glassSupported,
                        cornerRadius = 20.dp,
                        staticGlass = true,
                        overlayDark = true,
                        fallbackColor = oc.topBarBg.copy(alpha = 0.80f),
                        modifier = Modifier.matchParentSize()
                    ) {
                        // 暗玻璃弹窗：文字强制白系（浅色主题下 onSurface 会变黑字不可读）
                        com.iptv.scanner.editor.pro.ui.theme.DarkOverlayTheme { accentedContent() }
                    }
                }
            }
        }
    } else {
        // ---- 手机竖屏：APTV 式全屏 push 页（右侧滑入，实底背景，BACK 关闭） ----
        Dialog(
            onDismissRequest = onDismiss,
            properties = DialogProperties(
                usePlatformDefaultWidth = false,
                dismissOnBackPress = true,
                dismissOnClickOutside = false
            )
        ) {
            // 弹窗是独立窗口：Android 默认给窗口铺了一层底色，圆角卡片之外会露出
            // 一圈矩形底（浅色主题最明显：白底 + 浅灰圆角卡，四角是方的）。
            // 显式把窗口背景置透明，圆角外的区域只留下方 scrim。
            val dialogView = androidx.compose.ui.platform.LocalView.current
            DisposableEffect(dialogView) {
                val window = (dialogView.parent as? androidx.compose.ui.window.DialogWindowProvider)?.window
                window?.setBackgroundDrawable(
                    android.graphics.drawable.ColorDrawable(android.graphics.Color.TRANSPARENT)
                )
                onDispose { }
            }
            var pushVisible by remember { mutableStateOf(false) }
            LaunchedEffect(Unit) { pushVisible = true }
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color.Black.copy(alpha = portraitScrimAlpha))
                    .clickable { onDismiss() }
            ) {
                androidx.compose.animation.AnimatedVisibility(
                    visible = pushVisible,
                    enter = androidx.compose.animation.slideInVertically(
                        initialOffsetY = { it },
                        animationSpec = androidx.compose.animation.core.tween(240)
                    ),
                    exit = androidx.compose.animation.slideOutVertically(
                        targetOffsetY = { it },
                        animationSpec = androidx.compose.animation.core.tween(200)
                    ),
                    modifier = Modifier
                        .align(Alignment.BottomCenter)
                        .fillMaxWidth()
                        .fillMaxHeight(0.76f)
                ) {
                    // 底部弹出的 sheet（iOS detents 风格）：从底部滑入，占屏最多 76%，
                    // 全圆角悬浮卡片 —— 静态磨砂+光斑+描边，底层界面透出朦胧可见
                    val liquidGlass = LocalLiquidGlass.current
                    val useGlass = liquidGlass && glassSupported
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .clickable(
                                interactionSource = remember { androidx.compose.foundation.interaction.MutableInteractionSource() },
                                indication = null
                            ) { }
                            .padding(start = 10.dp, end = 10.dp, top = 0.dp, bottom = 8.dp)
                    ) {
                        com.iptv.scanner.editor.pro.ui.theme.LiquidGlassSurface(
                            enabled = useGlass,
                            cornerRadius = 24.dp,
                            staticGlass = true,
                            fallbackColor = MaterialTheme.colorScheme.background,
                            modifier = Modifier
                                .fillMaxSize()
                                // 先按同一圆角裁切，再垫底色：原来 background 画在圆角之外，
                                // 浅色主题下卡片四角会露出方形底色（搜索结果页最明显）
                                .clip(RoundedCornerShape(24.dp))
                                // 只垫一层低不透明度的底：抬住文字对比度，
                                // 又不至于像原来 0.82 那样把玻璃层（染色/光泽/镜面描边）整块盖实
                                .background(
                                    if (useGlass) MaterialTheme.colorScheme.background.copy(alpha = sheetBaseAlpha)
                                    else MaterialTheme.colorScheme.background
                                )
                        ) {
                        // APTV 风格开关：竖屏 push 页内的共用基座组件（PanelScaffold 等）切换 APTV 样式
                        // 同时覆盖 MaterialTheme primary 色为 AptvAccent，让 Switch/RadioButton/FilterChip 等自动适配
                        androidx.compose.runtime.CompositionLocalProvider(LocalAptvStyle provides true) {
                            val aptvScheme = MaterialTheme.colorScheme.copy(
                                // 开关轨道/单选点属于图形用途（≥3.0），用 accentGraphic；
                                // 容器内文字用 accentText（≥4.5），避免 accentBase 在浅底只有 3.9~4.2:1
                                primary = tvPalette.accentGraphic,
                                onPrimary = tvPalette.accentOn,
                                primaryContainer = tvPalette.accentFill.copy(alpha = 0.15f),
                                onPrimaryContainer = tvPalette.accentText,
                                // 玻璃页面上次要文字提亮，保证磨砂底上的可读性
                                onSurfaceVariant = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.78f),
                            )
                            MaterialTheme(colorScheme = aptvScheme) {
                                scaledContent()
                            }
                        }
                    }
                    // 顶部 grabber 已去掉：这条指示条既不能拖也不能下滑关闭，
                    // 留着只会让人以为可以下拉。关闭统一走顶部关闭按钮 / BACK / 点空白处。
                }
            }
        }
    }   // 底部 sheet 外层 scrim Box 闭合
    }   // else（竖屏分支）闭合
}
