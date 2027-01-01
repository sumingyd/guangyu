package com.iptv.scanner.editor.pro.ui

import android.content.Intent
import android.content.res.Configuration
import android.net.Uri
import android.os.Build
import android.util.Log
import com.iptv.scanner.editor.pro.data.BookmarkItem
import com.iptv.scanner.editor.pro.data.ReminderItem
import com.iptv.scanner.editor.pro.data.ResumeItem
import com.iptv.scanner.editor.pro.data.ScanResult
import com.iptv.scanner.editor.pro.data.SubtitleItem
import com.iptv.scanner.editor.pro.data.SyncDiscovered
import com.iptv.scanner.editor.pro.data.SyncPairRequest
import com.iptv.scanner.editor.pro.data.SyncPeer
import com.iptv.scanner.editor.pro.data.SyncStatus
import com.iptv.scanner.editor.pro.sync.SyncService
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Analytics
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.CameraAlt
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Radar
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Subtitles
import androidx.compose.material.icons.filled.SyncAlt
import androidx.compose.material.icons.filled.Bookmark
import androidx.compose.material.icons.filled.DeleteOutline
import androidx.compose.material.icons.filled.FileDownload
import androidx.compose.material.icons.filled.PlaylistAdd
import androidx.compose.material.icons.filled.VideoLibrary
import androidx.compose.material.icons.filled.Link
import androidx.compose.material.icons.filled.PlayCircle
import androidx.compose.material.icons.filled.Download
import androidx.compose.material.icons.filled.UploadFile
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.FileOpen
import androidx.compose.material.icons.filled.Movie
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Divider
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.foundation.focusGroup
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.data.MappingEntry
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import com.iptv.scanner.editor.pro.ui.theme.tvTextField
import com.iptv.scanner.editor.pro.ui.theme.TvOutlinedTextField
import com.iptv.scanner.editor.pro.ui.theme.rememberPlayerOverlayColors
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
// =================================================================
// 网络增强面板
// =================================================================

/**
 * 网络增强面板：HTTP Referer / Proxy / Headers 设置。
 * 与 PC 端「设置 → 网络 → 流媒体请求」对齐。
 *
 * 仅 MPV 播放器支持（通过 setPropertyString 下发到 mpv）。
 * 注意：设置在下次 loadfile 时生效，当前播放不会立即应用。
 */
@Composable
fun NetworkPanel(viewModel: AppViewModel) {
    val (initReferer, initProxy, initHeaders) = remember { viewModel.loadNetworkSettings() }
    var referer by remember { mutableStateOf(initReferer) }
    var proxy by remember { mutableStateOf(initProxy) }
    var headers by remember { mutableStateOf(initHeaders) }
    var errorText by remember { mutableStateOf("") }

    PanelScaffold(
        title = "网络增强",
        subtitle = "Referer / Proxy / Headers（仅 MPV 支持）",
        onClose = { viewModel.toggleNetworkPanel() }
    ) {
        SettingsGroup("HTTP Referer") {
            DescText("用于绕过防盗链（mpv referrer 属性）")
            TvOutlinedTextField(
                value = referer, onValueChange = { referer = it },
                label = { Text("如 https://example.com/") },
                modifier = Modifier.fillMaxWidth().tvTextField(),
                singleLine = true
            )
        }

        SettingsGroup("HTTP/HTTPS 代理") {
            DescText("仅支持 http:// / https://（mpv http-proxy）；SOCKS5 不被 mpv 的 HTTP 协议栈支持，socks5:// 不会生效。只有 SOCKS5 时请在本机用 gost/Privoxy 转成本地 HTTP 端口后再填。")
            TvOutlinedTextField(
                value = proxy, onValueChange = { proxy = it },
                label = { Text("如 http://127.0.0.1:8080") },
                modifier = Modifier.fillMaxWidth().tvTextField(),
                singleLine = true
            )
        }

        SettingsGroup("HTTP Headers") {
            DescText("每行一个，格式 Key: Value；保存时整体一次写入（多行都会保留）")
            TvOutlinedTextField(
                value = headers, onValueChange = { headers = it },
                label = { Text("User-Agent: Mozilla/5.0\nAuthorization: Bearer xxx") },
                modifier = Modifier.fillMaxWidth().heightIn(min = 80.dp).tvTextField(),
                maxLines = 5
            )
        }

        if (errorText.isNotBlank()) {
            Text(
                text = errorText,
                color = MaterialTheme.colorScheme.error,
                fontSize = 12.sp,
                modifier = Modifier.padding(horizontal = 4.dp)
            )
        }

        Spacer(modifier = Modifier.height(16.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            OutlinedButton(
                onClick = {
                    referer = ""; proxy = ""; headers = ""; errorText = ""
                    viewModel.clearNetworkSettings()
                },
                modifier = Modifier.weight(1f).rowStartFocus().tvFocusBorder()
            ) { Text("清除", color = MaterialTheme.colorScheme.onSurface) }

            OutlinedButton(
                onClick = {
                    val ok = viewModel.applyNetworkSettings(referer, proxy, headers)
                    errorText = if (ok) "" else "代理地址需以 http:// 或 https:// 开头"
                },
                modifier = Modifier.weight(1f).tvFocusBorder()
            ) { Text("应用", color = MaterialTheme.colorScheme.onSurface) }

            OutlinedButton(
                onClick = {
                    val ok = viewModel.saveNetworkSettings(referer, proxy, headers)
                    errorText = if (ok) "" else "代理地址需以 http:// 或 https:// 开头"
                },
                modifier = Modifier.weight(1f).rowEndFocus().tvFocusBorder()
            ) { Text("保存", color = MaterialTheme.colorScheme.primary) }
        }

        Spacer(modifier = Modifier.height(8.dp))
        DescText("代理只支持 http:// 或 https://，socks5:// 会被拒绝；设置在下一次加载流时生效，当前播放不会立即应用。清除会同时移除 Referer、代理与自定义请求头。")

        LanSyncSection(viewModel)
    }
}

/**
 * 局域网同步独立面板：手机竖屏 / 电视车机横屏都从这里直接进入，
 * 不再需要先打开「网络增强」再滚到底部。
 */
@Composable
fun LanSyncPanel(viewModel: AppViewModel) {
    PanelScaffold(
        title = "局域网同步",
        subtitle = "收藏与订阅源 / 同一 Wi-Fi 多端同步",
        onClose = { viewModel.toggleLanSyncPanel() }
    ) {
        LanSyncSection(viewModel)
    }
}

// -----------------------------------------------------------------
// GitHub 加速代理（设置 -> 网络）
// -----------------------------------------------------------------

@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun GithubProxyPanel(viewModel: AppViewModel) {
    val enabled by viewModel.githubProxyEnabled.collectAsState()
    val selected by viewModel.githubProxySelected.collectAsState()
    val options by viewModel.githubProxyOptions.collectAsState()

    LaunchedEffect(Unit) { viewModel.loadGithubProxySettings() }

    PanelScaffold(
        title = "GitHub 加速代理",
        subtitle = "用于检查更新、在线更新、远程映射、订阅源与 EPG",
        onClose = { viewModel.toggleGithubProxyPanel() }
    ) {
        SettingsGroup("加速开关") {
            AptvSwitchRow(
                Icons.Default.Link,
                "启用 GitHub 加速代理",
                checked = enabled,
                onCheckedChange = { viewModel.setGithubProxyEnabled(it) }
            )
            DescText("只改写 GitHub 域名请求；订阅源、EPG 等非 GitHub 地址不受影响。")
        }

        SettingsGroup("代理地址") {
            val scope = rememberCoroutineScope()
            options.forEach { proxy ->
                // 遥控器上下移动时把当前项滚进可视区，避免候选较多时后段永远够不到
                val bring = remember(proxy) { BringIntoViewRequester() }
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 2.dp)
                        .bringIntoViewRequester(bring)
                        .onFocusChanged {
                            if (it.isFocused) scope.launch { bring.bringIntoView() }
                        }
                        .tvFocusBorder()
                        .clip(RoundedCornerShape(8.dp))
                        .clickable(enabled = enabled) { viewModel.setGithubProxySelected(proxy) }
                        .padding(horizontal = 8.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    RadioButton(
                        selected = proxy == selected,
                        onClick = null,
                        enabled = enabled
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                    Text(
                        text = proxy,
                        color = if (proxy == selected) MaterialTheme.colorScheme.primary
                        else MaterialTheme.colorScheme.onSurface,
                        fontSize = 14.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
            }
            DescText("修改后立即生效，无需重启。")
        }
    }
}

// -----------------------------------------------------------------
// 局域网同步（收藏与订阅源）
// -----------------------------------------------------------------

/**
 * 局域网同步面板：开关 / 设备名 / 端口、运行状态、发现的设备与已配对设备。
 *
 * 面板显示期间每 1 秒轮询一次状态、设备列表与配对请求，离开组合即停止。
 * 同步本身由 Python 的 services/lan_sync 负责，这里只做展示与操作入口。
 */
@Composable
internal fun LanSyncSection(viewModel: AppViewModel) {
    // 电视/车机/横屏一律走左右两栏布局，配对入口和状态不用一路往下滚
    if (LocalConfiguration.current.orientation == Configuration.ORIENTATION_LANDSCAPE) {
        LanSyncLandscapeSection(viewModel)
        return
    }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var status by remember { mutableStateOf<SyncStatus?>(null) }
    var peers by remember { mutableStateOf<List<SyncPeer>>(emptyList()) }
    var discovered by remember { mutableStateOf<List<SyncDiscovered>>(emptyList()) }
    var enabledInput by remember { mutableStateOf(false) }
    var deviceNameInput by remember { mutableStateOf("") }
    var portInput by remember { mutableStateOf("8787") }
    var errorText by remember { mutableStateOf("") }
    var saving by remember { mutableStateOf(false) }
    var pairRequest by remember { mutableStateOf<SyncPairRequest?>(null) }
    var handledRequestId by remember { mutableStateOf("") }

    // 首次进入：读设置并拉一次状态
    LaunchedEffect(Unit) {
        viewModel.loadSyncSettings()?.let {
            enabledInput = it.enabled
            deviceNameInput = it.deviceName
            portInput = it.port.toString()
        }
        status = viewModel.fetchSyncStatus()
        peers = viewModel.fetchSyncPeers()
        discovered = viewModel.fetchSyncDiscovered()
        pairRequest = viewModel.fetchSyncPairingRequest()
    }

    // 面板显示期间每秒轮询；面板关闭（离开组合）时协程自动取消
    LaunchedEffect(Unit) {
        while (true) {
            delay(1000)
            status = viewModel.fetchSyncStatus()
            peers = viewModel.fetchSyncPeers()
            discovered = viewModel.fetchSyncDiscovered()
            pairRequest = viewModel.fetchSyncPairingRequest()
        }
    }

    SettingsGroup("局域网同步（收藏与订阅源）") {
        DescText("同一 Wi-Fi 下自动发现设备，配对后收藏和订阅源双向同步，可同时启用多个源。")
        AptvSwitchRow(
            Icons.Default.SyncAlt,
            "开启同步",
            checked = enabledInput,
            onCheckedChange = { enabledInput = it }
        )
        TvOutlinedTextField(
            value = deviceNameInput,
            onValueChange = { deviceNameInput = it },
            label = { Text("设备名（留空使用默认名）") },
            modifier = Modifier.fillMaxWidth().tvTextField(),
            singleLine = true
        )
        Spacer(modifier = Modifier.height(8.dp))
        TvOutlinedTextField(
            value = portInput,
            onValueChange = { text -> portInput = text.filter { it.isDigit() }.take(5) },
            label = { Text("端口（默认 8787）") },
            modifier = Modifier.fillMaxWidth().tvTextField(),
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number)
        )
        Spacer(modifier = Modifier.height(8.dp))
        OutlinedButton(
            onClick = {
                saving = true
                errorText = ""
                scope.launch {
                    val port = portInput.trim().toIntOrNull() ?: 8787
                    val result = viewModel.saveSyncSettings(enabledInput, deviceNameInput.trim(), port)
                    val saved = result.getOrNull()
                    saving = false
                    if (saved == null) {
                        errorText = "保存失败：${result.exceptionOrNull()?.message ?: "未知错误"}"
                    } else {
                        status = saved
                        portInput = saved.port.toString()
                        // Python 侧已按开关启停同步服务，这里只同步前台服务的生命周期
                        if (saved.enabled) {
                            SyncService.start(context)
                        } else {
                            SyncService.stop(context)
                        }
                    }
                }
            },
            enabled = !saving,
            modifier = Modifier.fillMaxWidth().tvFocusBorder()
        ) {
            Text(
                text = if (saving) "保存中…" else "保存并应用",
                color = MaterialTheme.colorScheme.primary
            )
        }
        if (errorText.isNotBlank()) {
            Text(
                text = errorText,
                color = MaterialTheme.colorScheme.error,
                fontSize = 12.sp,
                modifier = Modifier.padding(top = 4.dp)
            )
        }
    }

    SettingsGroup("同步状态") {
        val st = status
        if (st == null) {
            DescText("读取中…")
        } else {
            InfoRow("服务", if (st.running) "运行中" else "已停止")
            InfoRow("设备 ID", st.deviceId.take(8).ifBlank { "-" })
            InfoRow("已配对", "${st.peers} 台")
            InfoRow("发现设备", "${st.discovered} 台")
            InfoRow("最近同步", st.lastSync.ifBlank { "尚未同步" })
            InfoRow("冲突", "${st.conflicts} 条")
            if (st.syncing) {
                DescText("正在同步…")
            }
            if (st.lastError.isNotBlank()) {
                Text(
                    text = "最近错误：${st.lastError}",
                    color = MaterialTheme.colorScheme.error,
                    fontSize = 12.sp
                )
            }
            Spacer(modifier = Modifier.height(8.dp))
            OutlinedButton(
                onClick = {
                    scope.launch {
                        if (viewModel.requestSyncNow()) {
                            errorText = ""
                            status = viewModel.fetchSyncStatus()
                        } else {
                            errorText = "立即同步失败，请确认同步服务在运行"
                        }
                    }
                },
                enabled = st.running,
                modifier = Modifier.fillMaxWidth().tvFocusBorder()
            ) {
                Text("立即同步", color = MaterialTheme.colorScheme.primary)
            }
        }
    }

    SettingsGroup("发现的设备") {
        val pairing = status?.pairing
        if (pairing != null && pairing.active) {
            Text(
                text = "配对中：验证码 ${pairing.sas}",
                color = MaterialTheme.colorScheme.primary,
                fontSize = 16.sp,
                fontWeight = FontWeight.Bold
            )
            DescText("请在对方设备上确认相同验证码")
        }
        if (discovered.isEmpty()) {
            DescText(if (status?.running == true) "暂未发现同一局域网内的设备" else "开启同步并保存后才会在局域网内搜索设备")
        } else {
            Column(modifier = Modifier.fillMaxWidth()) {
                discovered.forEach { device ->
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = "${device.name.ifBlank { device.deviceId.take(8) }} · ${device.host}:${device.port}",
                            color = MaterialTheme.colorScheme.onSurface,
                            fontSize = 13.sp,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f)
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        OutlinedButton(
                            onClick = {
                                scope.launch {
                                    if (viewModel.pairSyncDevice(device.host, device.port)) {
                                        errorText = ""
                                        status = viewModel.fetchSyncStatus()
                                    } else {
                                        errorText = "发起配对失败，请确认同步服务在运行"
                                    }
                                }
                            },
                            enabled = status?.running == true,
                            modifier = Modifier.tvFocusBorder()
                        ) {
                            Text("配对", fontSize = 13.sp, color = MaterialTheme.colorScheme.primary)
                        }
                    }
                }
            }
        }
    }

    SettingsGroup("已配对设备") {
        if (peers.isEmpty()) {
            DescText("还没有配对设备，先在上面的列表里点「配对」")
        } else {
            Column(modifier = Modifier.fillMaxWidth()) {
                peers.forEach { peer ->
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "${peer.name.ifBlank { peer.deviceId.take(8) }} · ${peer.host}:${peer.port}",
                                color = MaterialTheme.colorScheme.onSurface,
                                fontSize = 13.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                            Text(
                                text = "最近同步：${peer.lastSync.ifBlank { "尚未同步" }}",
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                fontSize = 11.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                        }
                        Spacer(modifier = Modifier.width(8.dp))
                        OutlinedButton(
                            onClick = {
                                scope.launch {
                                    if (viewModel.unpairSyncPeer(peer.deviceId)) {
                                        errorText = ""
                                        peers = viewModel.fetchSyncPeers()
                                        status = viewModel.fetchSyncStatus()
                                    } else {
                                        errorText = "取消配对失败"
                                    }
                                }
                            },
                            modifier = Modifier.tvFocusBorder()
                        ) {
                            Text("取消配对", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurface)
                        }
                    }
                }
            }
        }
    }

    val pendingRequest = pairRequest?.takeIf {
        it.pending && it.id.isNotEmpty() && it.id != handledRequestId
    }
    if (pendingRequest != null) {
        GlassAlertDialog(
            onDismissRequest = { },
            title = { Text("配对请求") },
            text = {
                Column {
                    Text(
                        text = "设备「${pendingRequest.name.ifBlank { pendingRequest.deviceId.take(8) }}」请求与本机同步收藏与订阅源。"
                    )
                    Spacer(modifier = Modifier.height(12.dp))
                    Text(
                        text = "验证码：${pendingRequest.sas}",
                        fontSize = 22.sp,
                        fontWeight = FontWeight.Bold,
                        color = MaterialTheme.colorScheme.primary
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                    DescText("请确认对方设备上显示相同的验证码后再允许。")
                }
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        val id = pendingRequest.id
                        handledRequestId = id
                        pairRequest = null
                        scope.launch { viewModel.resolveSyncPairing(id, true) }
                    }
                ) { Text("允许") }
            },
            dismissButton = {
                TextButton(
                    onClick = {
                        val id = pendingRequest.id
                        handledRequestId = id
                        pairRequest = null
                        scope.launch { viewModel.resolveSyncPairing(id, false) }
                    }
                ) { Text("拒绝") }
            }
        )
    }
}
