package com.iptv.scanner.editor.pro.ui

import android.content.ClipboardManager
import android.content.Context
import android.content.res.Configuration
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.QrCode
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Save
import androidx.compose.material.icons.filled.SettingsBackupRestore
import androidx.compose.material.icons.filled.Timer
import androidx.compose.material.icons.filled.Phonelink
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.snapping.rememberSnapFlingBehavior
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.iptv.scanner.editor.pro.data.IptvEpgSource
import com.iptv.scanner.editor.pro.data.IptvSource
import com.iptv.scanner.editor.pro.ui.theme.rememberTvFieldEditState
import com.iptv.scanner.editor.pro.ui.theme.tvFieldEditKeys
import com.iptv.scanner.editor.pro.ui.theme.tvFocusBorder
import com.iptv.scanner.editor.pro.ui.theme.tvTextField
import com.iptv.scanner.editor.pro.ui.tv.requestFocusWithRetry

/**
 * 订阅源管理面板（全屏覆盖）。
 *
 * 与 PC 端 订阅源管理 对齐：
 * - 频道订阅源 Tab：URL + 名称 + 启用开关 + 删除 + 添加 + 重载
 * - EPG 订阅源 Tab：URL + 名称 + 删除 + 添加 + 重载
 * - 重载后自动轮询加载状态，完成后刷新频道列表
 */
@Composable
fun SourceManagerPanel(viewModel: AppViewModel, focusUrlInput: Boolean = false) {
    // 源类型等多值项走二级页：本面板自带标题栏，这里补一个页宿主
    SettingsPageHost(rememberSettingsPageController()) {
        SourceManagerPanelBody(viewModel, focusUrlInput)
    }
}

@Composable
private fun SourceManagerPanelBody(viewModel: AppViewModel, focusUrlInput: Boolean = false) {
    if (LocalAptvStyle.current) {
        // APTV 分支自己搭页面容器，初始焦点由它自己请求；focusUrlInput 必须带下去，
        // 否则「添加订阅源」这类直达入口在 APTV 形态下拿不到 URL 输入框焦点
        // 横屏（电视整页 / 平板分屏）改走左右分栏：纵向单列要一路按「下」才能摸到页底动作，
        // 竖屏保持原来的单列布局不变
        if (LocalConfiguration.current.orientation == Configuration.ORIENTATION_LANDSCAPE) {
            SourceManagerSplitPage(viewModel, focusUrlInput)
        } else {
            SourceManagerPanelAptv(viewModel, focusUrlInput)
        }
        return
    }
    val sourceTab by viewModel.sourceTab.collectAsState()
    val sources by viewModel.sources.collectAsState()
    val epgSources by viewModel.epgSources.collectAsState()
    val sourceLoading by viewModel.sourceLoading.collectAsState()
    val sourceMessage by viewModel.sourceMessage.collectAsState()
    val adminUrl by viewModel.adminServerUrl.collectAsState()
    val adminToken by viewModel.adminServerToken.collectAsState()
    val adminRunning by viewModel.adminServerRunning.collectAsState()
    val adminCountdown by viewModel.adminCountdown.collectAsState()
    var showQrCode by remember { mutableStateOf(false) }

    // server 启动时自动展开二维码（TV 端遥控器操作繁琐，省去额外点击）
    LaunchedEffect(adminRunning) {
        if (adminRunning) showQrCode = true
    }

    // 面板打开时主动抢焦点，避免焦点回落到下层统一面板的菜单项。
    // 默认落到右上关闭按钮；focusUrlInput=true（零频道播放页直达）时落到 URL 输入框
    val closeFocusRequester = remember { FocusRequester() }
    val urlFocusRequester = remember { FocusRequester() }
    LaunchedEffect(Unit) {
        runCatching {
            if (focusUrlInput) urlFocusRequester.requestFocus() else closeFocusRequester.requestFocus()
        }
    }

    Surface(
        color = Color.Transparent,
        modifier = Modifier.fillMaxSize()
    ) {
        Column(
            modifier = Modifier.fillMaxSize().focusGroup().verticalScroll(rememberScrollState()).systemBarsPadding().imePadding().padding(16.dp)
        ) {
            // 标题栏
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = "订阅源管理",
                    style = MaterialTheme.typography.headlineSmall,
                    color = MaterialTheme.colorScheme.onSurface
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    // 局域网管理按钮（用 Phonelink 图标：表示 TV 与手机连接管理，
                    // 避免与系统栏 Wifi 图标冲突，且暗示启动后会出现二维码供手机扫码）
                    IconButton(onClick = { viewModel.toggleAdminServer() }, modifier = Modifier.tvFocusBorder()) {
                        Icon(
                            Icons.Default.Phonelink,
                            contentDescription = "局域网管理",
                            tint = if (adminRunning) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface
                        )
                    }
                    // 二维码按钮（仅在服务器运行时显示）
                    if (adminRunning) {
                        IconButton(onClick = { showQrCode = !showQrCode }, modifier = Modifier.tvFocusBorder()) {
                            Icon(
                                Icons.Default.QrCode,
                                contentDescription = "二维码",
                                tint = if (showQrCode) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface
                            )
                        }
                    }
                    // 重载按钮
                    if (sourceLoading) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(20.dp),
                            color = MaterialTheme.colorScheme.primary,
                            strokeWidth = 2.dp
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                    } else {
                        AptvGlassIconButton(
                            icon = Icons.Default.Refresh,
                            contentDescription = "重载",
                            onClick = {
                                if (sourceTab == SourceTab.PLAYLIST) {
                                    viewModel.reloadSources()
                                } else {
                                    viewModel.reloadEpgSources()
                                }
                            },
                            tint = MaterialTheme.colorScheme.onSurface
                        )
                    }
                    // 关闭按钮：头部动作统一玻璃圆底
                    AptvGlassIconButton(
                        icon = Icons.Default.Close,
                        contentDescription = "关闭",
                        onClick = { viewModel.toggleSourceManager() },
                        modifier = Modifier.focusRequester(closeFocusRequester),
                        tint = MaterialTheme.colorScheme.onSurface
                    )
                }
            }

            // 订阅源刷新失败但已使用缓存频道：提示用户数据未丢失
            val iptvStatusWarn by viewModel.iptvStatus.collectAsState()
            val sourceWarningMsg = iptvStatusWarn?.sourceWarning.orEmpty()
            if (!sourceLoading && sourceWarningMsg.isNotBlank()) {
                Spacer(modifier = Modifier.height(8.dp))
                Surface(
                    color = tvPalette.warning.copy(alpha = 0.16f),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Icon(
                            Icons.Default.Warning,
                            contentDescription = null,
                            tint = tvPalette.warning,
                            modifier = Modifier.size(18.dp)
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        Text(
                            text = sourceWarningMsg,
                            // 固定 #FFDCA8 在浅色底上对比度约 1.2:1，几乎不可读；改用主题正文色
                            color = MaterialTheme.colorScheme.onSurface,
                            fontSize = 13.sp
                        )
                    }
                }
            }

            // 局域网管理提示
            if (adminRunning && adminUrl.isNotEmpty()) {
                Spacer(modifier = Modifier.height(8.dp))
                LanAdminInfoBar(
                    url = adminUrl,
                    token = adminToken,
                    showQrCode = showQrCode,
                    onToggleQr = { showQrCode = it },
                    countdown = adminCountdown
                )
                // 自动关闭开关
                AdminAutoStopToggle(viewModel = viewModel)
            } else if (!adminRunning) {
                Spacer(modifier = Modifier.height(8.dp))
                // 启动提示卡片：可被遥控器焦点选中（tvFocusBorder + focusable）
                // 半透明白替代 surfaceVariant 实底：叠加在暗玻璃弹窗上不突兀
                Surface(
                    color = tvPalette.borderSubtle,
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier
                        .fillMaxWidth()
                        .tvFocusBorder()
                        .focusable()
                        .clickable { viewModel.toggleAdminServer() }
                ) {
                    Row(
                        modifier = Modifier.padding(12.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Icon(Icons.Default.Phonelink, contentDescription = null, tint = MaterialTheme.colorScheme.secondary)
                        Spacer(modifier = Modifier.width(8.dp))
                        Column {
                            Text(
                                text = "启动局域网管理",
                                style = MaterialTheme.typography.bodyMedium,
                                color = MaterialTheme.colorScheme.onSurface
                            )
                            Text(
                                text = "TV 端用遥控器输入不便，点击启动后用手机浏览器扫码管理",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.secondary
                            )
                        }
                    }
                }
                // 自定义访问令牌输入（启动前设置）
                LanAdminTokenInput(viewModel = viewModel)
                // 自动关闭开关（启动前也可设置）
                AdminAutoStopToggle(viewModel = viewModel)
            }

            Spacer(modifier = Modifier.height(12.dp))

            // 备份与恢复（解决卸载重装/签名切换导致的数据丢失问题）
            BackupRestoreBar(viewModel)

            Spacer(modifier = Modifier.height(12.dp))

            // Tab 切换
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(
                    selected = sourceTab == SourceTab.PLAYLIST,
                    onClick = { viewModel.setSourceTab(SourceTab.PLAYLIST) },
                    label = { Text("频道源 (${sources.size})") },
                    modifier = Modifier.rowStartFocus()
                )
                FilterChip(
                    selected = sourceTab == SourceTab.EPG,
                    onClick = { viewModel.setSourceTab(SourceTab.EPG) },
                    label = { Text("EPG 源 (${epgSources.size})") },
                    modifier = Modifier.rowEndFocus()
                )
            }

            // 加载消息
            if (sourceMessage.isNotEmpty()) {
                Spacer(modifier = Modifier.height(8.dp))
                Text(
                    text = sourceMessage,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis
                )
            }

            Spacer(modifier = Modifier.height(12.dp))

            // 添加订阅源输入框
            when (sourceTab) {
                SourceTab.PLAYLIST -> {
                    AddSourceRow(
                        placeholder = "输入 M3U 订阅源 URL",
                        onAdd = { url, name -> viewModel.addSource(url, name) },
                        urlFocusRequester = urlFocusRequester
                    )
                }
                SourceTab.EPG -> {
                    AddSourceRow(
                        placeholder = "输入 EPG 订阅源 URL（XMLTV）",
                        onAdd = { url, name -> viewModel.addEpgSource(url, name) },
                        urlFocusRequester = urlFocusRequester
                    )
                }
            }

            Spacer(modifier = Modifier.height(12.dp))

            // 列表（使用 Column 而非 LazyColumn，因为外层已用 verticalScroll）
            when (sourceTab) {
                SourceTab.PLAYLIST -> {
                    if (sources.isEmpty()) {
                        EmptyHint("还没有频道订阅源", "在上方输入 M3U 地址，点「添加」")
                    } else {
                        Column(
                            modifier = Modifier.fillMaxWidth().padding(bottom = 16.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            sources.forEachIndexed { idx, source ->
                                SourceItem(
                                    source = source,
                                    index = idx,
                                    onToggle = { enabled -> viewModel.toggleSourceEnabled(idx, enabled) },
                                    onDelete = { viewModel.deleteSource(idx) },
                                    onEdit = { url, name -> viewModel.updateSource(idx, url, name) }
                                )
                            }
                        }
                    }
                }
                SourceTab.EPG -> {
                    if (epgSources.isEmpty()) {
                        EmptyHint("还没有 EPG 订阅源", "在上方输入 XMLTV 地址，点「添加」")
                    } else {
                        Column(
                            modifier = Modifier.fillMaxWidth().padding(bottom = 16.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            epgSources.forEachIndexed { idx, source ->
                                EpgSourceItem(
                                    source = source,
                                    index = idx,
                                    onDelete = { viewModel.deleteEpgSource(idx) },
                                    onEdit = { url, name -> viewModel.updateEpgSource(idx, url, name) }
                                )
                            }
                        }
                    }
                }
            }

        }
    }
}

/**
 * 添加订阅源输入行
 */
@Composable
private fun AddSourceRow(
    placeholder: String,
    onAdd: (url: String, name: String) -> Unit,
    urlFocusRequester: FocusRequester? = null
) {
    var url by remember { mutableStateOf("") }
    var name by remember { mutableStateOf("") }
    val context = LocalContext.current

    Column(
        modifier = Modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        OutlinedTextField(
            value = url,
            onValueChange = { url = it },
            placeholder = { Text(placeholder, color = MaterialTheme.colorScheme.onSurfaceVariant) },
            modifier = Modifier.fillMaxWidth().tvTextField().then(
                if (urlFocusRequester != null) Modifier.focusRequester(urlFocusRequester) else Modifier
            ),
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
            shape = RoundedCornerShape(8.dp)
        )
        OutlinedTextField(
            value = name,
            onValueChange = { name = it },
            placeholder = { Text("名称（可选）", color = MaterialTheme.colorScheme.onSurfaceVariant) },
            modifier = Modifier.fillMaxWidth().tvTextField(),
            singleLine = true,
            shape = RoundedCornerShape(8.dp)
        )
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.End
        ) {
            OutlinedButton(
                onClick = {
                    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                    val pasted = clipboard?.primaryClip?.takeIf { it.itemCount > 0 }
                        ?.getItemAt(0)?.text?.toString()?.trim().orEmpty()
                    if (pasted.startsWith("http://", true) || pasted.startsWith("https://", true)) {
                        url = pasted
                        onAdd(pasted, name.trim())
                        url = ""
                        name = ""
                    } else {
                        url = pasted
                    }
                },
                modifier = Modifier.rowStartFocus().tvFocusBorder()
            ) {
                Text("读取剪贴板")
            }
            Spacer(modifier = Modifier.width(8.dp))
            OutlinedButton(
                onClick = {
                    if (url.isNotBlank()) {
                        onAdd(url.trim(), name.trim())
                        url = ""
                        name = ""
                    }
                },
                modifier = Modifier.rowEndFocus().tvFocusBorder()
            ) {
                Icon(Icons.Default.Add, contentDescription = "添加", tint = MaterialTheme.colorScheme.primary)
                Spacer(modifier = Modifier.width(4.dp))
                Text("添加", color = MaterialTheme.colorScheme.primary)
            }
        }
    }
}

/**
 * 频道订阅源列表项
 */
@Composable
private fun SourceItem(
    source: IptvSource,
    index: Int,
    onToggle: (Boolean) -> Unit,
    onDelete: () -> Unit,
    onEdit: (url: String, name: String) -> Unit
) {
    var editing by remember { mutableStateOf(false) }
    var editUrl by remember { mutableStateOf(source.url) }
    var editName by remember { mutableStateOf(source.name) }
    Surface(
        color = MaterialTheme.colorScheme.surfaceVariant,
        shape = RoundedCornerShape(8.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.fillMaxWidth().padding(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = source.name.ifEmpty { "订阅源 ${index + 1}" },
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurface,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    Spacer(modifier = Modifier.height(2.dp))
                    Text(
                        text = source.url,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    if (source.lastUpdate != null && source.lastUpdate!!.isNotEmpty()) {
                        Text(
                            text = "更新: ${source.lastUpdate}",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }
                // 行首/行尾锁左右：整行最右是删除按钮，按右会斜跳到标题栏关闭按钮
                CompactSwitch(checked = source.enabled, onCheckedChange = onToggle, modifier = Modifier.rowStartFocus())
                Spacer(modifier = Modifier.width(4.dp))
                IconButton(onClick = { editing = !editing; editUrl = source.url; editName = source.name }, modifier = Modifier.tvFocusBorder()) {
                    Icon(Icons.Default.Edit, contentDescription = "编辑", tint = MaterialTheme.colorScheme.primary)
                }
                IconButton(onClick = onDelete, modifier = Modifier.tvFocusBorder().rowEndFocus()) {
                    Icon(Icons.Default.Delete, contentDescription = "删除", tint = tvPalette.dangerSoft)
                }
            }
            if (editing) {
                Spacer(modifier = Modifier.height(8.dp))
                OutlinedTextField(
                    value = editUrl, onValueChange = { editUrl = it },
                    label = { Text("URL") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth().tvTextField()
                )
                Spacer(modifier = Modifier.height(4.dp))
                OutlinedTextField(
                    value = editName, onValueChange = { editName = it },
                    label = { Text("名称") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth().tvTextField()
                )
                Spacer(modifier = Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { onEdit(editUrl.trim(), editName.trim()); editing = false }, modifier = Modifier.rowStartFocus()) { Text("保存") }
                    TextButton(onClick = { editing = false }, modifier = Modifier.rowEndFocus()) { Text("取消") }
                }
            }
        }
    }
}

/**
 * EPG 订阅源列表项
 */
@Composable
private fun EpgSourceItem(
    source: IptvEpgSource,
    index: Int,
    onDelete: () -> Unit,
    onEdit: (url: String, name: String) -> Unit
) {
    var editing by remember { mutableStateOf(false) }
    var editUrl by remember { mutableStateOf(source.url) }
    var editName by remember { mutableStateOf(source.name) }
    Surface(
        color = MaterialTheme.colorScheme.surfaceVariant,
        shape = RoundedCornerShape(8.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.fillMaxWidth().padding(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = source.name.ifEmpty { "EPG 源 ${index + 1}" },
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurface,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    Spacer(modifier = Modifier.height(2.dp))
                    Text(
                        text = source.url,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    if (source.lastUpdate != null && source.lastUpdate!!.isNotEmpty()) {
                        Text(
                            text = "更新: ${source.lastUpdate}",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }
                IconButton(onClick = { editing = !editing; editUrl = source.url; editName = source.name }, modifier = Modifier.tvFocusBorder().rowStartFocus()) {
                    Icon(Icons.Default.Edit, contentDescription = "编辑", tint = MaterialTheme.colorScheme.primary)
                }
                IconButton(onClick = onDelete, modifier = Modifier.tvFocusBorder().rowEndFocus()) {
                    Icon(Icons.Default.Delete, contentDescription = "删除", tint = tvPalette.dangerSoft)
                }
            }
            if (editing) {
                Spacer(modifier = Modifier.height(8.dp))
                OutlinedTextField(
                    value = editUrl, onValueChange = { editUrl = it },
                    label = { Text("URL") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth().tvTextField()
                )
                Spacer(modifier = Modifier.height(4.dp))
                OutlinedTextField(
                    value = editName, onValueChange = { editName = it },
                    label = { Text("名称") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth().tvTextField()
                )
                Spacer(modifier = Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { onEdit(editUrl.trim(), editName.trim()); editing = false }, modifier = Modifier.rowStartFocus()) { Text("保存") }
                    TextButton(onClick = { editing = false }, modifier = Modifier.rowEndFocus()) { Text("取消") }
                }
            }
        }
    }
}

/**
 * 订阅源为空的提示：走共用空态（一行标题 + 一句下一步），不再各处拼一行灰字。
 */
@Composable
private fun EmptyHint(title: String, subtitle: String = "") {
    EmptyStateView(
        title = title,
        subtitle = subtitle,
        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)
    )
}

/**
 * 局域网管理自动关闭开关
 * 开启后 5 分钟自动停止服务器，关闭后持续运行直到手动停止
 */
@Composable
private fun AdminAutoStopToggle(viewModel: AppViewModel) {
    val adminRunning by viewModel.adminServerRunning.collectAsState()
    var autoStop by remember { mutableStateOf(viewModel.getAdminAutoStop()) }
    LaunchedEffect(adminRunning) {
        autoStop = viewModel.getAdminAutoStop()
    }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(
            imageVector = Icons.Default.Timer,
            contentDescription = null,
            tint = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.size(18.dp)
        )
        Spacer(modifier = Modifier.width(8.dp))
        Text(
            text = "5 分钟自动关闭",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.weight(1f)
        )
        CompactSwitch(
            checked = autoStop,
            onCheckedChange = {
                autoStop = it
                viewModel.setAdminAutoStop(it)
            }
        )
    }
}

/**
 * 局域网管理信息栏（含二维码展开和自动停止倒计时）
 */
@Composable
internal fun LanAdminInfoBar(
    url: String,
    token: String,
    showQrCode: Boolean,
    onToggleQr: (Boolean) -> Unit,
    countdown: Int = 0,
    /** 二维码按钮的额外修饰（源管理页用它挂 FocusRequester，收起展开区后把焦点还回来） */
    qrToggleModifier: Modifier = Modifier
) {
    Column {
        // 半透明白替代 surfaceVariant 实底：叠加在暗玻璃弹窗上不突兀
        Surface(
            color = tvPalette.borderSubtle,
            shape = RoundedCornerShape(8.dp),
            modifier = Modifier.fillMaxWidth()
        ) {
            Row(
                modifier = Modifier.padding(12.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(Icons.Default.Phonelink, contentDescription = null, tint = MaterialTheme.colorScheme.primary)
                Spacer(modifier = Modifier.width(8.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "局域网管理已启动",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurface
                    )
                    Text(
                        text = "$url/admin/" + (if (token.isNotEmpty()) "?token=******" else ""),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.primary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
                // 倒计时显示（mm:ss 格式）
                if (countdown > 0) {
                    val mm = countdown / 60
                    val ss = countdown % 60
                    Text(
                        text = "%d:%02d".format(mm, ss),
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.tertiary,
                        modifier = Modifier.padding(end = 4.dp)
                    )
                }
                IconButton(
                    onClick = { onToggleQr(!showQrCode) },
                    modifier = qrToggleModifier.tvFocusBorder().rowOnlyFocus()
                ) {
                    Icon(
                        Icons.Default.QrCode,
                        contentDescription = "二维码",
                        tint = if (showQrCode) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface
                    )
                }
            }
        }

        if (showQrCode) {
            Spacer(modifier = Modifier.height(12.dp))
            Surface(
                color = MaterialTheme.colorScheme.onSurface,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(
                    modifier = Modifier.fillMaxWidth().padding(16.dp),
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Text(
                        text = "扫码管理",
                        style = MaterialTheme.typography.titleMedium,
                        color = MaterialTheme.colorScheme.onSurface
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                    // 生成二维码（包含 token，扫码后前端 JS 提取 token 用于 API 认证）
                    val qrUrl = "$url/admin/" + (if (token.isNotEmpty()) "?token=$token" else "")
                    val qrBitmap = remember(url, token) { QrCodeUtil.generate(qrUrl, 512) }
                    if (qrBitmap != null) {
                        Image(
                            bitmap = qrBitmap.asImageBitmap(),
                            contentDescription = "局域网管理二维码",
                            modifier = Modifier.size(240.dp)
                        )
                    } else {
                        Text(
                            text = "二维码生成失败",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.error
                        )
                    }
                    Spacer(modifier = Modifier.height(8.dp))
                    Text(
                        text = "手机浏览器扫码或输入上方地址",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    // 显示访问令牌（PC 浏览器用户需手动输入）
                    if (token.isNotEmpty()) {
                        Spacer(modifier = Modifier.height(12.dp))
                        var tokenVisible by remember { mutableStateOf(false) }
                        Surface(
                            color = MaterialTheme.colorScheme.surfaceVariant,
                            shape = RoundedCornerShape(8.dp),
                            modifier = Modifier.fillMaxWidth()
                                .clickable { tokenVisible = !tokenVisible }
                        ) {
                            Column(
                                modifier = Modifier.padding(12.dp),
                                horizontalAlignment = Alignment.CenterHorizontally
                            ) {
                                Text(
                                    text = "访问令牌",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                                Spacer(modifier = Modifier.height(4.dp))
                                Text(
                                    text = if (tokenVisible) token else "••••••",
                                    style = MaterialTheme.typography.bodyLarge,
                                    color = MaterialTheme.colorScheme.onSurface,
                                    fontWeight = FontWeight.Bold
                                )
                                Spacer(modifier = Modifier.height(4.dp))
                                Text(
                                    text = if (tokenVisible) "点击隐藏令牌" else "点击显示令牌",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.primary
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

/**
 * 自定义访问令牌输入（仅在服务器未运行时显示）
 * 令牌统一为 6 位数字，留空则启动时自动生成随机令牌
 */
@Composable
internal fun LanAdminTokenInput(viewModel: AppViewModel) {
    val adminToken by viewModel.adminServerToken.collectAsState()
    var tokenInput by remember { mutableStateOf("") }
    var showInput by remember { mutableStateOf(false) }
    // 电视上聚焦输入框只高亮，按 OK 才进入编辑并弹输入法；触屏形态点进来即可输入
    val edit = rememberTvFieldEditState()

    Column {
        Row(
            modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                text = "访问令牌",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.weight(1f)
            )
            if (adminToken.isNotEmpty()) {
                Text(
                    text = if (showInput) "" else "••••••",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.primary,
                    fontWeight = FontWeight.Medium
                )
                Spacer(modifier = Modifier.width(8.dp))
            }
            OutlinedButton(
                onClick = { showInput = !showInput; if (!showInput) tokenInput = "" },
                modifier = Modifier.tvFocusBorder()
            ) {
                Text(if (showInput) "取消" else "自定义", fontSize = 12.sp)
            }
        }

        if (showInput) {
            Spacer(modifier = Modifier.height(4.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                OutlinedTextField(
                    value = tokenInput,
                    onValueChange = { input ->
                        tokenInput = input.filter { it.isDigit() }.take(6)
                    },
                    placeholder = { Text("6 位数字，留空自动生成", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 12.sp) },
                    modifier = Modifier
                        .weight(1f)
                        .tvFieldEditKeys(edit)
                        .tvTextField(),
                    readOnly = !edit.editing,
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    shape = RoundedCornerShape(8.dp)
                )
                OutlinedButton(
                    onClick = {
                        viewModel.setAdminToken(tokenInput.trim())
                        showInput = false
                        tokenInput = ""
                    },
                    enabled = tokenInput.isEmpty() || tokenInput.length == 6,
                    modifier = Modifier.tvFocusBorder()
                ) {
                    Text("保存", fontSize = 12.sp)
                }
            }
            Text(
                text = "留空则自动生成 6 位数字令牌，也可自定义",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 4.dp)
            )
        }
    }
}

/**
 * 备份与恢复操作栏
 *
 * 解决 debug→release 签名切换 / 卸载重装 导致的数据丢失问题：
 * - 导出：打包订阅源 + EPG 源 + 收藏/历史/队列 + 播放器设置，写入 Downloads/IPTV_backup_*.json
 * - 恢复：通过 SAF（Storage Access Framework）选择备份文件，恢复所有配置并触发 reload
 *
 * TV 端友好：用 OutlinedButton（可聚焦、方向键选中、OK 键触发）
 */
@Composable
private fun BackupRestoreBar(viewModel: AppViewModel) {
    // SAF 文件选择器：让用户选择 JSON 备份文件恢复
    val pickFileLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocument()
    ) { uri ->
        // uri 可能为 null（用户取消选择）
        if (uri != null) {
            viewModel.importConfig(uri)
        }
    }

    // 半透明衬底替代 surfaceVariant 实底：跟随主题（深色白 8%，浅色黑 8%）
    Surface(
        color = tvPalette.borderSubtle,
        shape = RoundedCornerShape(8.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            // 标题行：图标 + 标题 + 说明
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Default.Save, contentDescription = null, tint = MaterialTheme.colorScheme.secondary)
                Spacer(modifier = Modifier.width(8.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "备份与恢复",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurface
                    )
                    Text(
                        text = "导出到 GuangYu/exports（未授权时保存到下载目录），重装/换机后可恢复",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }

            Spacer(modifier = Modifier.height(8.dp))

            // 操作按钮行：导出 / 恢复
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(
                    onClick = { viewModel.exportConfig() },
                    modifier = Modifier.weight(1f).rowStartFocus().tvFocusBorder()
                ) {
                    Icon(Icons.Default.Save, contentDescription = null, tint = MaterialTheme.colorScheme.primary)
                    Spacer(modifier = Modifier.width(4.dp))
                    Text("导出配置")
                }
                OutlinedButton(
                    onClick = { pickFileLauncher.launch(arrayOf("application/json")) },
                    modifier = Modifier.weight(1f).rowEndFocus().tvFocusBorder()
                ) {
                    Icon(
                        Icons.Default.SettingsBackupRestore,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.primary
                    )
                    Spacer(modifier = Modifier.width(4.dp))
                    Text("恢复配置")
                }
            }
        }
    }
}

/**
 * 横屏（电视整页 / 平板分屏）的订阅源管理整页容器。
 *
 * 只负责标题栏与页面外壳，内容交给 [SourceManageSplitLayout]：
 * 左列三组源条目 + 右列当前条目的详情与操作，一屏内看完，不用一路按「下」。
 * 标题栏仍保留原有的局域网管理与重载入口，行为与竖屏一致。
 */
@Composable
private fun SourceManagerSplitPage(viewModel: AppViewModel, focusUrlInput: Boolean) {
    val sourceLoading by viewModel.sourceLoading.collectAsState()
    val adminRunning by viewModel.adminServerRunning.collectAsState()
    // 与搜索 / EPG 时间线同一处理：外层已给玻璃底，这里不再铺实底
    Surface(color = Color.Transparent, modifier = Modifier.fillMaxSize()) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                // 方向键导航限制在本页内，不外溢到下层播放页 / 底栏节点
                .focusGroup()
                .systemBarsPadding()
        ) {
            AptvPanelHeader(
                title = "订阅源管理",
                subtitle = "本地列表 / 订阅源 / EPG 源",
                onClose = { viewModel.toggleSourceManager() },
                showBack = LocalSettingsPushedPage.current,
                actions = {
                    AptvGlassIconButton(
                        icon = Icons.Default.Phonelink,
                        contentDescription = "局域网管理",
                        onClick = { viewModel.toggleAdminServer() },
                        tint = if (adminRunning) AptvAccent else MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                    if (sourceLoading) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(20.dp),
                            color = AptvAccent,
                            strokeWidth = 2.dp
                        )
                    } else {
                        AptvGlassIconButton(
                            icon = Icons.Default.Refresh,
                            contentDescription = "重载",
                            onClick = {
                                if (viewModel.sourceTab.value == SourceTab.PLAYLIST) viewModel.reloadSources()
                                else viewModel.reloadEpgSources()
                            }
                        )
                    }
                    Spacer(modifier = Modifier.width(8.dp))
                }
            )
            SourceManageSplitLayout(
                viewModel = viewModel,
                modifier = Modifier.weight(1f),
                focusUrlInput = focusUrlInput,
                autoFocus = true
            )
        }
    }
}

/**
 * APTV（iOS 风格）订阅源管理面板：单列布局，圆角分组卡片 + iOS 选择行 + 开关行。
 * 仅用于竖屏；横屏/TV 走 [SourceManageSplitLayout] 的左右分栏。
 */
@Composable
private fun SourceManagerPanelAptv(viewModel: AppViewModel, focusUrlInput: Boolean = false) {
    val sourceTab by viewModel.sourceTab.collectAsState()
    val sources by viewModel.sources.collectAsState()
    val epgSources by viewModel.epgSources.collectAsState()
    val sourceLoading by viewModel.sourceLoading.collectAsState()
    val sourceMessage by viewModel.sourceMessage.collectAsState()
    val adminUrl by viewModel.adminServerUrl.collectAsState()
    val adminToken by viewModel.adminServerToken.collectAsState()
    val adminRunning by viewModel.adminServerRunning.collectAsState()
    val adminCountdown by viewModel.adminCountdown.collectAsState()
    var showQrCode by remember { mutableStateOf(false) }
    var autoStop by remember { mutableStateOf(viewModel.getAdminAutoStop()) }
    // 添加频道订阅源走三段式全屏表单
    var showSourceForm by remember { mutableStateOf(false) }

    // server 启动时自动展开二维码；同时同步自动关闭开关状态
    LaunchedEffect(adminRunning) {
        if (adminRunning) showQrCode = true
        autoStop = viewModel.getAdminAutoStop()
    }

    // 进页面必须自己把遥控器焦点落到一个可操作项上。
    // 直接原因：打开本页的入口（零频道空态卡片、主菜单「订阅源管理」）会把原来占着焦点的
    // 那一层移出组合，而本页此前没有任何初焦请求，焦点树随即变空；电视档在面板打开时把
    // 方向键/确认键交给 Compose 焦点系统，没有活跃节点就没人消费，按键落回 Activity 的
    // 全局兜底（换台/时移/长按），在零频道页面上表现为「完全没反应」。
    // 默认落在「源类型」这一行（本页最上方可操作项，等同于频道源 / EPG 源两个页签）；
    // focusUrlInput=true（添加订阅源直达）时落到「添加订阅源」行。
    val tabRowFocus = remember { FocusRequester() }
    val addRowFocus = remember { FocusRequester() }
    LaunchedEffect(Unit) {
        // 与 PanelScaffold 一致：等打开本页那一下按键序列（含 KeyUp）走完再抢焦点，
        // 否则同一次 OK 的 KEYUP 会直接激活首行，出现「一进来就跳走」
        kotlinx.coroutines.delay(220)
        val primary = if (focusUrlInput) addRowFocus else tabRowFocus
        val fallback = if (focusUrlInput) tabRowFocus else addRowFocus
        if (!requestFocusWithRetry(primary)) requestFocusWithRetry(fallback)
    }

    // 与搜索 / EPG 时间线同一处理：承载容器（竖屏 push 页 / 横屏画布）已给玻璃底，
    // 这里再铺 0.92 实底会把玻璃盖平，看起来是一块不透明的板
    Surface(color = Color.Transparent, modifier = Modifier.fillMaxSize()) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                // 方向键导航限制在本页内，不外溢到下层播放页 / 底栏节点
                .focusGroup()
                .systemBarsPadding()
                .verticalScroll(rememberScrollState())
        ) {
            AptvPanelHeader(
                title = "订阅源管理",
                subtitle = "频道源 / EPG 源 / 局域网管理",
                onClose = { viewModel.toggleSourceManager() },
                showBack = LocalSettingsPushedPage.current,
                actions = {
                    // 局域网管理按钮（启动后用 AptvAccent 高亮）
                    // 头部图标统一走玻璃圆底：既看得出可点，焦点环也不会随描边归零消失
                    AptvGlassIconButton(
                        icon = Icons.Default.Phonelink,
                        contentDescription = "局域网管理",
                        onClick = { viewModel.toggleAdminServer() },
                        tint = if (adminRunning) AptvAccent else MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                    // 重载按钮（加载中显示进度圈）
                    if (sourceLoading) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(20.dp),
                            color = AptvAccent,
                            strokeWidth = 2.dp
                        )
                    } else {
                        AptvGlassIconButton(
                            icon = Icons.Default.Refresh,
                            contentDescription = "重载",
                            onClick = {
                                if (sourceTab == SourceTab.PLAYLIST) viewModel.reloadSources()
                                else viewModel.reloadEpgSources()
                            }
                        )
                    }
                    Spacer(modifier = Modifier.width(8.dp))
                }
            )

            // 订阅源刷新失败但已使用缓存频道：提示用户数据未丢失
            val iptvStatusWarnAptv by viewModel.iptvStatus.collectAsState()
            if (!sourceLoading && iptvStatusWarnAptv?.sourceWarning.orEmpty().isNotBlank()) {
                Surface(
                    color = tvPalette.warning.copy(alpha = 0.16f),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Icon(
                            Icons.Default.Warning,
                            contentDescription = null,
                            tint = tvPalette.warning,
                            modifier = Modifier.size(18.dp)
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        Text(
                            text = iptvStatusWarnAptv?.sourceWarning.orEmpty(),
                            // 固定 #FFDCA8 在浅色底上不可读，改主题正文色
                            color = MaterialTheme.colorScheme.onSurface,
                            fontSize = 13.sp
                        )
                    }
                }
                Spacer(modifier = Modifier.height(8.dp))
            }

            // 源类型切换（FilterChip → SelectionGroup）
            SettingsGroup("源类型") {
                SelectionGroup(
                    title = "源类型",
                    options = listOf(
                        "PLAYLIST" to "频道源 (${sources.size})",
                        "EPG" to "EPG 源 (${epgSources.size})"
                    ),
                    selectedKey = sourceTab.name,
                    onSelect = { key ->
                        if (key == "PLAYLIST") viewModel.setSourceTab(SourceTab.PLAYLIST)
                        else viewModel.setSourceTab(SourceTab.EPG)
                    },
                    // 本页的默认初焦落点：最上方可操作项，等同频道源 / EPG 源两个页签
                    modifier = Modifier.focusRequester(tabRowFocus)
                )
            }

            // 加载消息（小灰字）
            if (sourceMessage.isNotEmpty()) {
                Text(
                    text = sourceMessage,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    fontSize = 12.sp,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(horizontal = 24.dp, vertical = 4.dp)
                )
            }

            // 局域网管理
            SettingsGroup("局域网管理") {
                if (adminRunning && adminUrl.isNotEmpty()) {
                    LanAdminInfoBar(
                        url = adminUrl,
                        token = adminToken,
                        showQrCode = showQrCode,
                        onToggleQr = { showQrCode = it },
                        countdown = adminCountdown
                    )
                    AptvRowDivider()
                    SwitchRow(
                        title = "5 分钟自动关闭",
                        checked = autoStop,
                        onCheckedChange = {
                            autoStop = it
                            viewModel.setAdminAutoStop(it)
                        }
                    )
                } else if (!adminRunning) {
                    Text(
                        text = "TV 端用遥控器输入不便，点击启动后用手机浏览器扫码管理",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 12.sp,
                        modifier = Modifier.padding(vertical = 6.dp)
                    )
                    AptvRowDivider()
                    LanAdminTokenInput(viewModel = viewModel)
                    AptvRowDivider()
                    SwitchRow(
                        title = "5 分钟自动关闭",
                        checked = autoStop,
                        onCheckedChange = {
                            autoStop = it
                            viewModel.setAdminAutoStop(it)
                        }
                    )
                }
            }

            // 备份与恢复
            SettingsGroup("备份与恢复") {
                BackupRestoreBar(viewModel)
            }

            // 添加订阅源
            SettingsGroup(if (sourceTab == SourceTab.PLAYLIST) "添加频道订阅源" else "添加 EPG 订阅源") {
                when (sourceTab) {
                    SourceTab.PLAYLIST -> Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            // 「添加订阅源」直达入口的初焦落点（focusUrlInput=true）
                            .focusRequester(addRowFocus)
                            .tvFocusBorder(cornerRadius = 10)
                            .clickable { showSourceForm = true }
                            .padding(horizontal = 12.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Icon(
                            Icons.Default.Add,
                            contentDescription = null,
                            tint = tvPalette.accentGraphic,
                            modifier = Modifier.size(18.dp)
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        Text(
                            "添加订阅源",
                            color = tvPalette.accentText,
                            fontSize = 14.sp,
                            fontWeight = FontWeight.Medium
                        )
                    }
                    SourceTab.EPG -> AddSourceRow(
                        placeholder = "输入 EPG 订阅源 URL（XMLTV）",
                        onAdd = { url, name -> viewModel.addEpgSource(url, name) },
                        // EPG 页签下这一行本身就是输入框：直达入口直接落在这里
                        urlFocusRequester = addRowFocus
                    )
                }
            }

            // 订阅源列表
            SettingsGroup(if (sourceTab == SourceTab.PLAYLIST) "频道订阅源" else "EPG 订阅源") {
                when (sourceTab) {
                    SourceTab.PLAYLIST -> {
                        if (sources.isEmpty()) {
                            EmptyHint("还没有频道订阅源", "在上方输入 M3U 地址，点「添加」")
                        } else {
                            sources.forEachIndexed { idx, source ->
                                SourceItem(
                                    source = source,
                                    index = idx,
                                    onToggle = { enabled -> viewModel.toggleSourceEnabled(idx, enabled) },
                                    onDelete = { viewModel.deleteSource(idx) },
                                    onEdit = { url, name -> viewModel.updateSource(idx, url, name) }
                                )
                                if (idx < sources.size - 1) AptvRowDivider()
                            }
                        }
                    }
                    SourceTab.EPG -> {
                        if (epgSources.isEmpty()) {
                            EmptyHint("还没有 EPG 订阅源", "在上方输入 XMLTV 地址，点「添加」")
                        } else {
                            epgSources.forEachIndexed { idx, source ->
                                EpgSourceItem(
                                    source = source,
                                    index = idx,
                                    onDelete = { viewModel.deleteEpgSource(idx) },
                                    onEdit = { url, name -> viewModel.updateEpgSource(idx, url, name) }
                                )
                                if (idx < epgSources.size - 1) AptvRowDivider()
                            }
                        }
                    }
                }
            }
        }
    }

    if (showSourceForm) {
        SourceEditFormPanel(viewModel = viewModel, onDismiss = { showSourceForm = false })
    }
}

// -----------------------------------------------------------------
// APTV 式订阅源编辑表单（全屏）
// -----------------------------------------------------------------

/**
 * APTV 结构的订阅源编辑表单：三段式
 *
 * 1. 必填区：配置链接（带清除）+ 配置名称 + 节目单地址；
 * 2. 刷新策略：自动刷新开关 + 天/小时/分 三列滚轮，折算成分钟保存
 *    （与 PC 端 update_interval 同语义，不足一天也按分钟存）；
 * 3. 高级开关：关闭预览图、关闭延迟检测（对应现有频道显示偏好，全局生效）。
 *
 * 保存前做最小校验：链接或名称为空时保存按钮禁用，并在字段下方给行内提示。
 *
 * 字段落点：
 * - 配置链接 / 配置名称 -> 订阅源 url / name（update_source / add_source）
 * - 节目单地址 -> 同名 EPG 源（有则改、无则新增），不改 EPG 数据结构
 * - 刷新策略 -> 订阅源自动刷新开关 + 间隔（分钟）
 * - 关闭预览图 / 关闭延迟检测 -> channel_show_thumbnail / channel_show_latency 取反
 *
 * @param editIndex 非空表示编辑第 idx 条订阅源，为空表示新增
 * @param epgSourceIndex 该订阅源已绑定的同名 EPG 源下标（-1 表示未绑定）
 */
@Composable
internal fun SourceEditFormPanel(
    viewModel: AppViewModel,
    editIndex: Int? = null,
    initialUrl: String = "",
    initialName: String = "",
    initialEpgUrl: String = "",
    epgSourceIndex: Int = -1,
    onDismiss: () -> Unit,
) {
    var url by remember { mutableStateOf(initialUrl) }
    var name by remember { mutableStateOf(initialName) }
    var epgUrl by remember { mutableStateOf(initialEpgUrl) }
    // 首次输入前不提示，避免一打开就满屏报错
    var urlTouched by remember { mutableStateOf(false) }
    var nameTouched by remember { mutableStateOf(false) }

    var autoRefresh by remember { mutableStateOf(viewModel.isSourceAutoRefresh()) }
    val totalMinutes = remember { viewModel.getSourceRefreshIntervalMinutes() }
    var days by remember { mutableIntStateOf(totalMinutes / (24 * 60)) }
    var hours by remember { mutableIntStateOf((totalMinutes % (24 * 60)) / 60) }
    var minutes by remember { mutableIntStateOf(totalMinutes % 60) }
    // 0 分会折算成 1 分钟，滚轮到「0 天 0 时 0 分」时提示一句
    val intervalMinutes = (days * 24 * 60 + hours * 60 + minutes).coerceAtLeast(1)

    var thumbnailDisabled by remember { mutableStateOf(!viewModel.channelShowThumbnail.value) }
    var latencyDisabled by remember { mutableStateOf(!viewModel.channelShowLatency.value) }

    val urlInvalid = url.isBlank()
    val nameInvalid = name.isBlank()
    val canSave = !urlInvalid && !nameInvalid
    val context = LocalContext.current
    val urlFocus = remember { FocusRequester() }
    LaunchedEffect(Unit) { runCatching { urlFocus.requestFocus() } }

    fun save() {
        if (!canSave) return
        val trimmedUrl = url.trim()
        val trimmedName = name.trim()
        // 刷新策略：先存开关与间隔（分钟），滚轮不足一天也按分钟折算
        viewModel.setSourceAutoRefresh(autoRefresh)
        viewModel.setSourceRefreshIntervalMinutes(intervalMinutes)
        // 高级开关是全局频道显示偏好，取反保存
        viewModel.setChannelShowThumbnail(!thumbnailDisabled)
        viewModel.setChannelShowLatency(!latencyDisabled)
        if (editIndex != null) {
            viewModel.updateSource(editIndex, trimmedUrl, trimmedName)
        } else {
            viewModel.addSource(trimmedUrl, trimmedName)
        }
        // 节目单地址：落到同名 EPG 源（不改 EPG 数据结构）
        val trimmedEpg = epgUrl.trim()
        if (trimmedEpg.isNotEmpty()) {
            if (epgSourceIndex >= 0) {
                viewModel.updateEpgSource(epgSourceIndex, trimmedEpg, trimmedName)
            } else {
                viewModel.addEpgSource(trimmedEpg, trimmedName)
            }
        }
        onDismiss()
    }

    androidx.compose.ui.window.Dialog(
        onDismissRequest = onDismiss,
        properties = androidx.compose.ui.window.DialogProperties(
            usePlatformDefaultWidth = false,
            dismissOnClickOutside = false
        )
    ) {
        Surface(color = MaterialTheme.colorScheme.surface, modifier = Modifier.fillMaxSize()) {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .systemBarsPadding()
                    .verticalScroll(rememberScrollState())
                    .imePadding()
            ) {
                // 三栏顶栏：关闭 / 标题 / 保存
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Icon(
                        Icons.Default.Close,
                        contentDescription = "关闭",
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier
                            .size(24.dp)
                            .clickable(onClick = onDismiss)
                    )
                    Text(
                        text = if (editIndex != null) "修改订阅配置" else "添加订阅配置",
                        color = MaterialTheme.colorScheme.onSurface,
                        fontSize = 17.sp,
                        fontWeight = FontWeight.SemiBold,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.weight(1f)
                    )
                    Text(
                        text = "保存",
                        color = if (canSave) tvPalette.accentText
                        else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.4f),
                        fontSize = 15.sp,
                        fontWeight = FontWeight.Medium,
                        modifier = Modifier
                            .clickable(enabled = canSave) { save() }
                            .padding(horizontal = 4.dp, vertical = 6.dp)
                    )
                }

                // 顶栏黄色提示条：链接与名称都填好之前一直显示
                if (urlInvalid || nameInvalid) {
                    Surface(
                        color = tvPalette.warning.copy(alpha = 0.16f),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp)
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Icon(
                                Icons.Default.Warning,
                                contentDescription = null,
                                tint = tvPalette.warning,
                                modifier = Modifier.size(18.dp)
                            )
                            Spacer(modifier = Modifier.width(8.dp))
                            Text(
                                text = "先输入直播源地址，再输入直播源名称",
                                color = MaterialTheme.colorScheme.onSurface,
                                fontSize = 13.sp
                            )
                        }
                    }
                }

                // ① 必填区
                SettingsGroup("必填") {
                    OutlinedTextField(
                        value = url,
                        onValueChange = { url = it; urlTouched = true },
                        label = { Text("配置链接") },
                        placeholder = { Text("http://example.com/playlist.m3u") },
                        singleLine = true,
                        isError = urlTouched && urlInvalid,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                        trailingIcon = {
                            if (url.isNotEmpty()) {
                                IconButton(onClick = { url = "" }) {
                                    Icon(
                                        Icons.Default.Close,
                                        contentDescription = "清除",
                                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                        modifier = Modifier.size(18.dp)
                                    )
                                }
                            }
                        },
                        modifier = Modifier
                            .fillMaxWidth()
                            .tvTextField()
                            .focusRequester(urlFocus)
                    )
                    if (urlTouched && urlInvalid) {
                        Text(
                            text = "配置链接不能为空",
                            color = MaterialTheme.colorScheme.error,
                            fontSize = 12.sp,
                            modifier = Modifier.padding(top = 2.dp)
                        )
                    }
                    TextButton(
                        onClick = {
                            val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                            val pasted = clipboard?.primaryClip?.takeIf { it.itemCount > 0 }
                                ?.getItemAt(0)?.text?.toString()?.trim().orEmpty()
                            if (pasted.isNotEmpty()) {
                                url = pasted
                                urlTouched = true
                            }
                        },
                        modifier = Modifier.tvFocusBorder()
                    ) {
                        Text("从剪贴板读取链接", fontSize = 12.sp, color = tvPalette.accentText)
                    }
                    Spacer(modifier = Modifier.height(4.dp))
                    OutlinedTextField(
                        value = name,
                        onValueChange = { name = it; nameTouched = true },
                        label = { Text("配置名称") },
                        placeholder = { Text("例如：家庭直播源") },
                        singleLine = true,
                        isError = nameTouched && nameInvalid,
                        modifier = Modifier.fillMaxWidth().tvTextField()
                    )
                    if (nameTouched && nameInvalid) {
                        Text(
                            text = "配置名称不能为空",
                            color = MaterialTheme.colorScheme.error,
                            fontSize = 12.sp,
                            modifier = Modifier.padding(top = 2.dp)
                        )
                    }
                    Spacer(modifier = Modifier.height(8.dp))
                    OutlinedTextField(
                        value = epgUrl,
                        onValueChange = { epgUrl = it },
                        label = { Text("节目单地址（可选）") },
                        placeholder = { Text("http://example.com/epg.xml") },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                        modifier = Modifier.fillMaxWidth().tvTextField()
                    )
                    Text(
                        text = when {
                            epgSourceIndex >= 0 && epgUrl.isNotBlank() -> "保存后同步更新同名 EPG 源"
                            epgSourceIndex >= 0 -> "留空表示不改动已绑定的 EPG 源"
                            else -> "留空则不配置节目单；填写后按配置名称保存为 EPG 源"
                        },
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 12.sp,
                        modifier = Modifier.padding(top = 4.dp)
                    )
                    Spacer(modifier = Modifier.height(4.dp))
                }

                // ② 刷新策略
                SettingsGroup("刷新策略") {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "自动刷新配置",
                                color = MaterialTheme.colorScheme.onSurface,
                                fontSize = 15.sp
                            )
                            Text(
                                text = "按下方间隔自动重新拉取订阅源",
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                fontSize = 12.sp
                            )
                        }
                        CompactSwitch(
                            checked = autoRefresh,
                            onCheckedChange = { autoRefresh = it }
                        )
                    }
                    AptvRowDivider()
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        WheelColumn(
                            values = 0..30,
                            selected = days,
                            enabled = autoRefresh,
                            onSelected = { days = it },
                            modifier = Modifier.weight(1f)
                        )
                        WheelColumn(
                            values = 0..23,
                            selected = hours,
                            enabled = autoRefresh,
                            onSelected = { hours = it },
                            modifier = Modifier.weight(1f)
                        )
                        WheelColumn(
                            values = 0..59,
                            selected = minutes,
                            enabled = autoRefresh,
                            onSelected = { minutes = it },
                            modifier = Modifier.weight(1f)
                        )
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Text("天", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 12.sp, textAlign = TextAlign.Center, modifier = Modifier.weight(1f))
                        Text("时", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 12.sp, textAlign = TextAlign.Center, modifier = Modifier.weight(1f))
                        Text("分", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 12.sp, textAlign = TextAlign.Center, modifier = Modifier.weight(1f))
                    }
                    Text(
                        text = "当前间隔：$intervalMinutes 分钟" +
                            if (days * 24 * 60 + hours * 60 + minutes < 1) "（最小 1 分钟）" else "",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 12.sp,
                        modifier = Modifier.padding(top = 8.dp, bottom = 4.dp)
                    )
                }

                // ③ 高级开关（只做已有偏好对应的两项）
                SettingsGroup("高级") {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text("关闭预览图", color = MaterialTheme.colorScheme.onSurface, fontSize = 15.sp)
                            Text(
                                "频道卡片不再显示预览图，列表更轻",
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                fontSize = 12.sp
                            )
                        }
                        CompactSwitch(
                            checked = thumbnailDisabled,
                            onCheckedChange = { thumbnailDisabled = it }
                        )
                    }
                    AptvRowDivider()
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text("关闭延迟检测", color = MaterialTheme.colorScheme.onSurface, fontSize = 15.sp)
                            Text(
                                "频道卡片不再显示测速延迟",
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                fontSize = 12.sp
                            )
                        }
                        CompactSwitch(
                            checked = latencyDisabled,
                            onCheckedChange = { latencyDisabled = it }
                        )
                    }
                }

                Spacer(modifier = Modifier.height(32.dp))
            }
        }
    }
}

/**
 * 滚轮列：三行可见、上下滚动吸附，中间一行是当前值。
 * 点击任意行也能直接选中，避免只能靠滑动。
 */
@OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
@Composable
private fun WheelColumn(
    values: IntRange,
    selected: Int,
    enabled: Boolean,
    onSelected: (Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    val valuesList = values.toList()
    val itemHeight = 34.dp
    val state = rememberLazyListState(
        initialFirstVisibleItemIndex = valuesList.indexOf(selected).coerceAtLeast(0)
    )
    val flingBehavior = rememberSnapFlingBehavior(lazyListState = state)

    // 外部值变化（例如初次进入表单）时滚到对应位置
    LaunchedEffect(selected) {
        val target = valuesList.indexOf(selected)
        if (target >= 0 && target != state.firstVisibleItemIndex) {
            state.scrollToItem(target)
        }
    }
    // 停止滚动后把中间一行回传给表单
    LaunchedEffect(state.isScrollInProgress) {
        if (!state.isScrollInProgress) {
            valuesList.getOrNull(state.firstVisibleItemIndex)?.let { value ->
                if (value != selected) onSelected(value)
            }
        }
    }

    Box(
        modifier = modifier
            .height(itemHeight * 3)
            .alpha(if (enabled) 1f else 0.45f),
        contentAlignment = Alignment.Center
    ) {
        LazyColumn(
            state = state,
            flingBehavior = flingBehavior,
            contentPadding = PaddingValues(vertical = itemHeight),
            horizontalAlignment = Alignment.CenterHorizontally,
            modifier = Modifier.fillMaxSize()
        ) {
            items(valuesList.size) { index ->
                val value = valuesList[index]
                Box(
                    modifier = Modifier
                        .height(itemHeight)
                        .fillMaxWidth()
                        .clickable(enabled = enabled) { onSelected(value) },
                    contentAlignment = Alignment.Center
                ) {
                    Text(
                        text = value.toString().padStart(2, '0'),
                        color = if (value == selected) MaterialTheme.colorScheme.onSurface
                        else MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.55f),
                        fontSize = if (value == selected) 17.sp else 14.sp,
                        fontWeight = if (value == selected) FontWeight.Medium else FontWeight.Normal
                    )
                }
            }
        }
    }
}
