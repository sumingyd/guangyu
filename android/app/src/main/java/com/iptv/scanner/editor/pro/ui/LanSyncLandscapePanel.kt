package com.iptv.scanner.editor.pro.ui

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.SyncAlt
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.data.SyncConflict
import com.iptv.scanner.editor.pro.data.SyncDiscovered
import com.iptv.scanner.editor.pro.data.SyncPairRequest
import com.iptv.scanner.editor.pro.data.SyncPeer
import com.iptv.scanner.editor.pro.data.SyncStatus
import com.iptv.scanner.editor.pro.sync.SyncService
import com.iptv.scanner.editor.pro.ui.theme.TvOutlinedTextField
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBringIntoView
import com.iptv.scanner.editor.pro.ui.theme.tvTextField
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * 局域网同步的横屏（电视 / 车机）布局。
 *
 * 与手机竖屏共用同一套 Python 协议和桥接入口，只重排界面：
 * - 左右两栏：左栏「设置 + 状态」，右栏「发现设备 + 已配对设备」，
 *   避免在遥控器场景下把配对入口滚到很远的位置；
 * - 每个列表项带 BringIntoView，D-pad 焦点移动时自动滚动到可视区；
 * - 配对确认弹窗默认焦点放在「拒绝」，验证码放大显示，遥控器误按确认不会直接允许。
 */
@Composable
internal fun LanSyncLandscapeSection(viewModel: AppViewModel) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var status by remember { mutableStateOf<SyncStatus?>(null) }
    var peers by remember { mutableStateOf<List<SyncPeer>>(emptyList()) }
    var discovered by remember { mutableStateOf<List<SyncDiscovered>>(emptyList()) }
    var conflicts by remember { mutableStateOf<List<SyncConflict>>(emptyList()) }
    var enabledInput by remember { mutableStateOf(false) }
    var deviceNameInput by remember { mutableStateOf("") }
    var portInput by remember { mutableStateOf("8787") }
    var errorText by remember { mutableStateOf("") }
    var saving by remember { mutableStateOf(false) }
    var pairRequest by remember { mutableStateOf<SyncPairRequest?>(null) }
    var handledRequestId by remember { mutableStateOf("") }

    LaunchedEffect(Unit) {
        viewModel.loadSyncSettings()?.let {
            enabledInput = it.enabled
            deviceNameInput = it.deviceName
            portInput = it.port.toString()
        }
        status = viewModel.fetchSyncStatus()
        peers = viewModel.fetchSyncPeers()
        discovered = viewModel.fetchSyncDiscovered()
        conflicts = viewModel.fetchSyncConflicts(3)
        pairRequest = viewModel.fetchSyncPairingRequest()
    }

    LaunchedEffect(Unit) {
        while (true) {
            delay(1000)
            status = viewModel.fetchSyncStatus()
            peers = viewModel.fetchSyncPeers()
            discovered = viewModel.fetchSyncDiscovered()
            conflicts = viewModel.fetchSyncConflicts(3)
            pairRequest = viewModel.fetchSyncPairingRequest()
        }
    }

    fun save() {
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
                if (saved.enabled) {
                    SyncService.start(context)
                } else {
                    SyncService.stop(context)
                }
            }
        }
    }

    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(20.dp)
    ) {
        Column(modifier = Modifier.weight(1f)) {
            LanSyncSettingsCard(
                enabled = enabledInput,
                deviceName = deviceNameInput,
                portText = portInput,
                saving = saving,
                errorText = errorText,
                onEnabledChange = { enabledInput = it },
                onDeviceNameChange = { deviceNameInput = it },
                onPortChange = { text -> portInput = text.filter { it.isDigit() }.take(5) },
                onSave = { save() }
            )
            Spacer(modifier = Modifier.height(16.dp))
            LanSyncStatusCard(
                status = status,
                conflicts = conflicts,
                onSyncNow = {
                    scope.launch {
                        if (viewModel.requestSyncNow()) {
                            errorText = ""
                            status = viewModel.fetchSyncStatus()
                        } else {
                            errorText = "立即同步失败，请确认同步服务在运行"
                        }
                    }
                }
            )
        }
        Column(modifier = Modifier.weight(1f)) {
            LanSyncDiscoveredCard(
                discovered = discovered,
                running = status?.running == true,
                onPair = { device ->
                    scope.launch {
                        if (viewModel.pairSyncDevice(device.host, device.port)) {
                            errorText = ""
                            status = viewModel.fetchSyncStatus()
                        } else {
                            errorText = "发起配对失败，请确认同步服务在运行"
                        }
                    }
                }
            )
            Spacer(modifier = Modifier.height(16.dp))
            LanSyncPeersCard(
                peers = peers,
                onUnpair = { peer ->
                    scope.launch {
                        if (viewModel.unpairSyncPeer(peer.deviceId)) {
                            errorText = ""
                            peers = viewModel.fetchSyncPeers()
                            status = viewModel.fetchSyncStatus()
                        } else {
                            errorText = "取消配对失败"
                        }
                    }
                }
            )
        }
    }

    LanSyncPairRequestDialog(
        request = pairRequest?.takeIf {
            it.pending && it.id.isNotEmpty() && it.id != handledRequestId
        },
        onResolve = { id, approved ->
            handledRequestId = id
            pairRequest = null
            scope.launch { viewModel.resolveSyncPairing(id, approved) }
        }
    )
}

@Composable
private fun LanSyncSettingsCard(
    enabled: Boolean,
    deviceName: String,
    portText: String,
    saving: Boolean,
    errorText: String,
    onEnabledChange: (Boolean) -> Unit,
    onDeviceNameChange: (String) -> Unit,
    onPortChange: (String) -> Unit,
    onSave: () -> Unit
) {
    SettingsGroup("局域网同步（收藏与订阅源）") {
        DescText("同一 Wi-Fi 下自动发现设备，配对后收藏和订阅源双向同步，可同时启用多个源。")
        AptvSwitchRow(
            Icons.Default.SyncAlt,
            "开启同步",
            checked = enabled,
            onCheckedChange = onEnabledChange
        )
        // 遥控器聚焦只高亮，按 OK 才进编辑并弹输入法（TvOutlinedTextField 内部接管），
        // 方向键上/下仍由 tvTextField 交给焦点系统，不会卡在输入框里
        TvOutlinedTextField(
            value = deviceName,
            onValueChange = onDeviceNameChange,
            label = { Text("设备名（留空使用默认名）") },
            modifier = Modifier.fillMaxWidth().tvTextField(),
            singleLine = true
        )
        Spacer(modifier = Modifier.height(10.dp))
        TvOutlinedTextField(
            value = portText,
            onValueChange = onPortChange,
            label = { Text("端口（默认 8787）") },
            modifier = Modifier.fillMaxWidth().tvTextField(),
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number)
        )
        Spacer(modifier = Modifier.height(12.dp))
        OutlinedButton(
            onClick = onSave,
            enabled = !saving,
            // 左栏下半段常被折叠在可视区外，走到这里时把按钮滚进视野
            modifier = Modifier.fillMaxWidth().tvFocusBringIntoView().tvFocusBorder()
        ) {
            Text(
                text = if (saving) "保存中…" else "保存并应用",
                color = MaterialTheme.colorScheme.primary,
                fontSize = 15.sp
            )
        }
        if (errorText.isNotBlank()) {
            Text(
                text = errorText,
                color = MaterialTheme.colorScheme.error,
                fontSize = 13.sp,
                modifier = Modifier.padding(top = 6.dp)
            )
        }
    }
}

@Composable
private fun LanSyncStatusCard(
    status: SyncStatus?,
    conflicts: List<SyncConflict>,
    onSyncNow: () -> Unit
) {
    SettingsGroup("同步状态") {
        if (status == null) {
            DescText("读取中…")
            return@SettingsGroup
        }
        InfoRow("服务", if (status.running) "运行中" else "已停止")
        InfoRow("设备 ID", status.deviceId.take(8).ifBlank { "-" })
        InfoRow("已配对", "${status.peers} 台")
        InfoRow("发现设备", "${status.discovered} 台")
        InfoRow("最近同步", status.lastSync.ifBlank { "尚未同步" })
        InfoRow("冲突", "${status.conflicts} 条")

        val pairing = status.pairing
        if (pairing.active && pairing.sas.isNotBlank()) {
            Spacer(modifier = Modifier.height(8.dp))
            Text(
                text = "配对中验证码：${pairing.sas}",
                color = MaterialTheme.colorScheme.primary,
                fontSize = 20.sp,
                fontWeight = FontWeight.Bold
            )
            DescText("请确认与对方屏幕显示一致，再由对方点「允许」。")
        } else if (pairing.done) {
            DescText(
                if (pairing.ok) {
                    "配对成功：${pairing.name.ifBlank { pairing.host }}"
                } else {
                    "配对失败：${pairing.error.ifBlank { "对方拒绝或超时" }}"
                }
            )
        }

        if (status.syncing) {
            DescText("正在同步…")
        }
        if (status.lastError.isNotBlank()) {
            Text(
                text = "最近错误：${status.lastError}",
                color = MaterialTheme.colorScheme.error,
                fontSize = 13.sp
            )
        }
        if (conflicts.isNotEmpty()) {
            Spacer(modifier = Modifier.height(8.dp))
            DescText("最近冲突（已按较新操作保留）：")
            conflicts.forEach { conflict ->
                Text(
                    text = "· ${conflict.summary}",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 12.sp
                )
            }
        }
        Spacer(modifier = Modifier.height(10.dp))
        // 服务没启动时按钮原先直接禁用，遥控器按「下」到「保存并应用」就没有下一个落点了，
        // 看起来像焦点坏了。现在按钮始终可聚焦（方向键顺序完整），点它给出「先开启同步」的说明。
        var needEnableHint by remember { mutableStateOf(false) }
        val running = status.running
        if (!running) {
            // 提示放在按钮上方：按钮在页面底部，追加在下方会落到可视区外
            DescText(
                if (needEnableHint) "请先开启同步并保存，再点这里。"
                else "同步服务未运行，先在左边开启「开启同步」并保存，这里才可用。"
            )
        }
        OutlinedButton(
            onClick = {
                if (running) {
                    needEnableHint = false
                    onSyncNow()
                } else {
                    needEnableHint = true
                }
            },
            // 状态卡片常在可视区以下，焦点走到这里时滚进视野，避免「看不见的焦点」
            modifier = Modifier.fillMaxWidth().tvFocusBringIntoView().tvFocusBorder()
        ) {
            Text(
                "立即同步",
                color = if (running) MaterialTheme.colorScheme.primary
                else MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 15.sp
            )
        }
    }
}

@Composable
private fun LanSyncDiscoveredCard(
    discovered: List<SyncDiscovered>,
    running: Boolean,
    onPair: (SyncDiscovered) -> Unit
) {
    SettingsGroup("发现的设备") {
        if (discovered.isEmpty()) {
            DescText(if (running) "暂未发现同一局域网内的设备" else "开启同步并保存后才会在局域网内搜索设备")
            return@SettingsGroup
        }
        discovered.forEach { device ->
            LanSyncDeviceRow(
                title = device.name.ifBlank { device.deviceId.take(8) },
                subtitle = "${device.host}:${device.port}",
                actionText = "配对",
                actionEnabled = running,
                onAction = { onPair(device) }
            )
        }
    }
}

@Composable
private fun LanSyncPeersCard(
    peers: List<SyncPeer>,
    onUnpair: (SyncPeer) -> Unit
) {
    SettingsGroup("已配对设备") {
        if (peers.isEmpty()) {
            DescText("还没有配对设备，先在上面的列表里点「配对」")
            return@SettingsGroup
        }
        peers.forEach { peer ->
            LanSyncDeviceRow(
                title = peer.name.ifBlank { peer.deviceId.take(8) },
                subtitle = "${peer.host}:${peer.port} · 最近同步 ${peer.lastSync.ifBlank { "尚未同步" }}",
                actionText = "取消配对",
                actionEnabled = true,
                onAction = { onUnpair(peer) }
            )
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun LanSyncDeviceRow(
    title: String,
    subtitle: String,
    actionText: String,
    actionEnabled: Boolean,
    onAction: () -> Unit
) {
    val bring = remember(title, subtitle) { BringIntoViewRequester() }
    val scope = rememberCoroutineScope()
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .bringIntoViewRequester(bring)
            .padding(vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = title,
                color = MaterialTheme.colorScheme.onSurface,
                fontSize = 15.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
            Text(
                text = subtitle,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontSize = 12.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
        Spacer(modifier = Modifier.width(12.dp))
        OutlinedButton(
            onClick = onAction,
            enabled = actionEnabled,
            modifier = Modifier
                .tvFocusBorder()
                .onFocusChanged {
                    if (it.isFocused) scope.launch { bring.bringIntoView() }
                }
        ) {
            Text(
                text = actionText,
                fontSize = 14.sp,
                color = if (actionText == "取消配对") {
                    MaterialTheme.colorScheme.onSurface
                } else {
                    MaterialTheme.colorScheme.primary
                }
            )
        }
    }
}

@Composable
private fun LanSyncPairRequestDialog(
    request: SyncPairRequest?,
    onResolve: (String, Boolean) -> Unit
) {
    if (request == null) return
    val rejectFocus = remember { FocusRequester() }
    LaunchedEffect(request.id) {
        // 遥控器确认键的 KeyUp 可能落到新窗口，稍等按键序列结束再给默认焦点
        delay(220)
        runCatching { rejectFocus.requestFocus() }
    }
    GlassAlertDialog(
        onDismissRequest = { onResolve(request.id, false) },
        title = { Text("配对请求") },
        text = {
            Column {
                Text(
                    text = "设备「${request.name.ifBlank { request.deviceId.take(8) }}」请求与本机同步收藏与订阅源。",
                    fontSize = 15.sp
                )
                Spacer(modifier = Modifier.height(14.dp))
                Text(
                    text = request.sas,
                    fontSize = 32.sp,
                    fontWeight = FontWeight.Bold,
                    color = MaterialTheme.colorScheme.primary
                )
                Spacer(modifier = Modifier.height(8.dp))
                DescText("请确认对方设备显示相同验证码后再允许。默认选中「拒绝」，避免遥控器误按。")
            }
        },
        confirmButton = {
            TextButton(onClick = { onResolve(request.id, true) }) {
                Text("允许", fontSize = 15.sp)
            }
        },
        dismissButton = {
            TextButton(
                onClick = { onResolve(request.id, false) },
                modifier = Modifier.focusRequester(rejectFocus)
            ) {
                Text("拒绝", fontSize = 15.sp)
            }
        }
    )
}
