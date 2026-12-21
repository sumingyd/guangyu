"""设置对话框的网络分区：HTTP 服务与局域网同步。

两块都自带线程/状态控制，单独成模块，避免和基础分区混杂。
"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ui.styles import AppStyles
from core.log_manager import global_logger as logger


class SettingsNetworkSectionsMixin:
    """设置对话框的网络分区，由 SettingsFileOperations 继承。"""

    def _build_server_section(self, tr):
        """HTTP 服务：运行状态、认证码、启动/停止、自启动、端口与监听地址。

        原先放在独立对话框里，现并入「网络」页签；配置键沿用
        Server.enabled/port/host/auto_start，老配置无需迁移。
        """
        # 服务模块（Flask 路由等）只在真正需要状态时才导入；设置窗口打开
        # 和切到本页时先显示配置里的地址，状态稍后异步补齐。
        settings = self.window.config.load_server_settings()

        group = self._settings_card(tr("server_settings", "服务设置"))
        layout = self._settings_box(group)

        status_label = QLabel(tr("server_status_loading", "正在读取服务状态…"))
        status_label.setObjectName("server_status_label")
        status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(status_label)

        auto_start_check = QCheckBox(tr("server_auto_start", "启动时自动运行服务"))
        auto_start_check.setObjectName("server_auto_start_check")
        auto_start_check.setChecked(settings.get("auto_start", False))
        layout.addWidget(auto_start_check)

        port_row = QHBoxLayout()
        port_label = QLabel(tr("server_port", "端口:"))
        port_label.setFixedWidth(70)
        port_row.addWidget(port_label)
        port_spin = QSpinBox()
        port_spin.setObjectName("server_port_spin")
        port_spin.setRange(1024, 65535)
        # 端口框保留配置值（起始端口），实际端口见上方状态；避免把顺延后的端口写回配置
        port_spin.setValue(settings.get("port", 8080))
        port_row.addWidget(port_spin, 1)
        layout.addLayout(port_row)

        host_row = QHBoxLayout()
        host_label = QLabel(tr("server_host", "监听地址:"))
        host_label.setFixedWidth(70)
        host_row.addWidget(host_label)
        host_combo = QComboBox()
        host_combo.setObjectName("server_host_combo")
        host_combo.addItem(f"0.0.0.0 ({tr('all_interfaces', '所有接口')})", "0.0.0.0")
        host_combo.addItem(f"127.0.0.1 ({tr('localhost_only', '仅本机')})", "127.0.0.1")
        host_idx = host_combo.findData(settings.get("host", "127.0.0.1"))
        if host_idx >= 0:
            host_combo.setCurrentIndex(host_idx)
        host_row.addWidget(host_combo, 1)
        layout.addLayout(host_row)

        host_hint = QLabel(tr(
            "server_host_hint",
            "仅本机：只有这台电脑能访问；所有接口：同一局域网的其他设备也能访问。"
        ))
        host_hint.setWordWrap(True)
        host_hint.setObjectName("settingsHint")
        host_hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addWidget(host_hint)

        restart_hint = QLabel(tr(
            "server_endpoint_restart_hint",
            "服务只会在启动时读取端口与监听地址：保存时若服务正在运行且这两项有改动，"
            "会立即按新地址重启一次服务，结果显示在状态栏。"
        ))
        restart_hint.setWordWrap(True)
        restart_hint.setObjectName("settingsHint")
        restart_hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addWidget(restart_hint)

        button_row = QHBoxLayout()
        button_row.addStretch()
        toggle_button = QPushButton()
        toggle_button.setObjectName("server_toggle_button")
        toggle_button.setStyleSheet(AppStyles.common_button_style())
        button_row.addWidget(toggle_button)
        layout.addLayout(button_row)

        def _sync_menu_action(is_running):
            action = getattr(self.window, "_server_action", None)
            if action is not None:
                action.setText(tr("server_stop", "停止服务") if is_running
                               else tr("server_start", "启动服务"))

        def _refresh_status():
            from server.app import get_server
            from server.routes import get_auth_token
            server = get_server()
            is_running = server.is_running()
            configured_port = port_spin.value()
            # 运行中显示实际绑定端口：配置端口被占用时会自动顺延
            port = server.port if is_running else configured_port
            token = get_auth_token()
            if is_running:
                text = (
                    f"● {tr('server_running', '服务运行中')}\n"
                    f"  {tr('server_address', '地址')}: http://localhost:{port}\n"
                    f"  {tr('server_auth_token', '认证码')}: {token}"
                )
                if configured_port != port:
                    text += "\n  " + tr(
                        "server_port_shifted", "端口 {requested} 已被占用，已改用 {port}").format(
                        requested=configured_port, port=port)
                status_label.setStyleSheet(AppStyles.settings_status_style('ok'))
            else:
                # 未启动时也显示地址与认证码，方便先配置客户端再启动服务
                text = (
                    f"○ {tr('server_not_running', '服务未运行')}\n"
                    f"  {tr('server_address', '地址')}: http://localhost:{port}\n"
                    f"  {tr('server_auth_token', '认证码')}: {token}"
                )
                status_label.setStyleSheet(AppStyles.settings_status_style('idle'))
            status_label.setText(text)
            toggle_button.setText(tr("server_stop", "停止服务") if is_running
                                  else tr("server_start", "启动服务"))
            _sync_menu_action(is_running)

        def _on_toggle():
            try:
                from server.app import get_server, start_server, stop_server, set_main_window
                from server.routes import get_auth_token
                set_main_window(self.window)
                server = get_server()
                if server.is_running():
                    stop_server()
                    self.window.status_bar_show_message(tr("server_stopped", "服务已停止"), 3000)
                    _refresh_status()
                    return
                requested_port = port_spin.value()
                server = start_server(host=host_combo.currentData(), port=requested_port)
                if not (server is not None and server.wait_started(2.0)):
                    err = getattr(server, "start_error", "") if server is not None else ""
                    self.window.status_bar_show_message(
                        tr("server_start_failed", "服务启动失败") + (f": {err}" if err else ""), 8000)
                    logger.error(f"启动服务失败: {err or '端口未绑定成功'}")
                    _refresh_status()
                    return
                actual_port = server.port
                msg = (tr("server_started", "服务已启动") + f" http://localhost:{actual_port}  " +
                       tr("server_auth_token", "认证码") + f": {get_auth_token()}")
                if requested_port != actual_port:
                    msg += "  " + tr(
                        "server_port_shifted", "端口 {requested} 已被占用，已改用 {port}").format(
                        requested=requested_port, port=actual_port)
                self.window.status_bar_show_message(msg, 10000)
                logger.info(f"HTTP 服务器已启动: http://localhost:{actual_port}")
                _refresh_status()
            except Exception as e:
                logger.error(f"切换服务失败: {e}")
                _refresh_status()

        toggle_button.clicked.connect(_on_toggle)
        # 首屏绘制后再导入服务模块并读取状态，避免点击页签时同步等待 Flask 初始化
        QTimer.singleShot(0, _refresh_status)

        return group

    def _build_sync_section(self, tr):
        """局域网同步：开关、设备名、本机端口、已配对设备与配对入口。

        配对是「对方点一下允许」：本机输入对方 IP 发起请求，对方弹出的对话框
        里核对 6 位验证码后点允许即可；之后不再需要每次输入 PIN。
        """
        # 同步客户端的导入较重（网络/加密依赖），只在真正点击配对时再加载。
        from services.sync_service import get_sync_service

        settings = self.window.config.load_sync_settings()
        manager = get_sync_service()

        container = QWidget()
        # 两列卡片：左「本机与状态」、右「设备与配对」，两列各自内部滚动，
        # 不再把所有内容竖向堆成一长条。
        page_layout = QVBoxLayout(container)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)
        outer = QHBoxLayout()
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        page_layout.addLayout(outer)
        # 卡片按自身内容高度停在顶部，不被滚动区拉成一整屏的空白卡片
        page_layout.addStretch(1)

        group = self._settings_card(tr("lan_sync_local_status", "本机与状态"))
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 0, 8, 2)
        layout.setSpacing(6)

        enable_check = QCheckBox(tr("lan_sync_enable", "在本机开启局域网同步"))
        enable_check.setObjectName("sync_enable_check")
        enable_check.setChecked(bool(settings.get("enabled")))
        layout.addWidget(enable_check)

        form = self._settings_form()
        form.setContentsMargins(0, 0, 0, 0)
        name_edit = QLineEdit(settings.get("device_name") or "")
        name_edit.setObjectName("sync_device_name_edit")
        name_edit.setPlaceholderText(tr("lan_sync_name_hint", "留空使用计算机名"))
        form.addRow(QLabel(tr("lan_sync_device_name", "设备名称")), name_edit)

        port_spin = QSpinBox()
        port_spin.setObjectName("sync_port_spin")
        port_spin.setRange(1024, 65535)
        port_spin.setValue(int(settings.get("port") or 8787))
        port_spin.setFixedWidth(self._sx(110))
        form.addRow(QLabel(tr("lan_sync_port", "本机端口")), port_spin)
        layout.addLayout(form)

        status_label = QLabel()
        status_label.setObjectName("sync_status_label")
        status_label.setWordWrap(True)
        status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(status_label)

        conflicts_label = QLabel(tr(
            "lan_sync_conflicts",
            "最近冲突（同一字段被多台设备同时修改时按较新操作保留）："))
        conflicts_label.setWordWrap(True)
        conflicts_label.setObjectName("settingsHint")
        conflicts_label.setStyleSheet(AppStyles.settings_hint_style())
        layout.addWidget(conflicts_label)
        conflict_list = QListWidget()
        conflict_list.setObjectName("sync_conflict_list")
        conflict_list.setFixedHeight(self._sx(56))
        conflict_list.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        conflict_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(conflict_list)

        button_row = QHBoxLayout()
        sync_button = QPushButton(tr("lan_sync_now", "立即同步"))
        sync_button.setObjectName("sync_now_button")
        sync_button.setStyleSheet(AppStyles.common_button_style())
        unpair_button = QPushButton(tr("lan_sync_unpair", "取消配对"))
        unpair_button.setObjectName("sync_unpair_button")
        unpair_button.setStyleSheet(AppStyles.common_button_style())
        button_row.addWidget(sync_button)
        button_row.addWidget(unpair_button)
        button_row.addStretch(1)
        layout.addLayout(button_row)

        hint = QLabel(tr(
            "lan_sync_hint",
            "只在本机局域网生效，不经过互联网；同网段设备会自动发现，也可输入 IP 配对。"
            "配对后收藏与订阅源双向同步，启用状态一起同步。"))
        hint.setWordWrap(True)
        hint.setObjectName("settingsHint")
        hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addWidget(hint)
        outer.addWidget(group, 1)

        peers_group = self._settings_card(tr("lan_sync_peers", "已配对设备"))
        peers_layout = QVBoxLayout(peers_group)
        peers_layout.setContentsMargins(8, 0, 8, 2)
        peers_layout.setSpacing(6)
        peer_list = QListWidget()
        peer_list.setObjectName("sync_peer_list")
        peer_list.setFixedHeight(self._sx(100))
        peer_list.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        peer_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        peers_layout.addWidget(peer_list)

        discovered_label = QLabel(tr(
            "lan_sync_discovered", "同一局域网内自动发现（选中后点配对）："))
        discovered_label.setWordWrap(True)
        peers_layout.addWidget(discovered_label)
        discovered_list = QListWidget()
        discovered_list.setObjectName("sync_discovered_list")
        discovered_list.setFixedHeight(self._sx(78))
        discovered_list.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        discovered_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        peers_layout.addWidget(discovered_list)
        discovered_row = QHBoxLayout()
        discovered_row.addStretch()
        pair_discovered_button = QPushButton(
            tr("lan_sync_pair_selected", "配对选中设备"))
        pair_discovered_button.setObjectName("sync_pair_discovered_button")
        pair_discovered_button.setStyleSheet(AppStyles.common_button_style())
        discovered_row.addWidget(pair_discovered_button)
        peers_layout.addLayout(discovered_row)

        add_row = QHBoxLayout()
        ip_edit = QLineEdit()
        ip_edit.setObjectName("sync_peer_address_edit")
        ip_edit.setPlaceholderText(tr(
            "lan_sync_peer_hint", "对方设备 IP，例如 192.168.1.20 或 192.168.1.20:8787"))
        add_row.addWidget(ip_edit, 1)
        pair_button = QPushButton(tr("lan_sync_pair", "配对新设备"))
        pair_button.setObjectName("sync_pair_button")
        pair_button.setStyleSheet(AppStyles.common_button_style())
        add_row.addWidget(pair_button)
        peers_layout.addLayout(add_row)
        outer.addWidget(peers_group, 1)

        def refresh_peers():
            peer_list.clear()
            if manager is None:
                return
            for peer in manager.list_peers():
                name = peer.get("name") or tr("lan_sync_unnamed", "未命名设备")
                address = f"{peer.get('host') or ''}:{peer.get('port') or ''}"
                last = peer.get("last_sync") or tr("lan_sync_never", "尚未同步")
                item = QListWidgetItem(f"{name}  ·  {address}  ·  {last}")
                item.setData(Qt.ItemDataRole.UserRole, peer.get("device_id"))
                if peer.get("last_error"):
                    item.setToolTip(str(peer.get("last_error")))
                peer_list.addItem(item)

        def refresh_discovered():
            if manager is None or not manager.is_running():
                discovered_list.clear()
                return
            paired_ids = {peer.get("device_id") for peer in manager.list_peers()}
            devices = manager.list_discovered()
            signature = tuple(
                (device.get("device_id"), device.get("name"), device.get("host"),
                 device.get("port"), device.get("device_id") in paired_ids)
                for device in devices)
            if signature == getattr(discovered_list, "_last_signature", None):
                return
            discovered_list._last_signature = signature

            current = discovered_list.currentItem()
            selected_id = (current.data(Qt.ItemDataRole.UserRole) or {}).get(
                "device_id") if current is not None else None
            discovered_list.clear()
            for device in devices:
                name = device.get("name") or tr("lan_sync_unnamed", "未命名设备")
                address = f"{device.get('host') or ''}:{device.get('port') or ''}"
                suffix = (tr("lan_sync_already_paired", " · 已配对")
                          if device.get("device_id") in paired_ids else "")
                item = QListWidgetItem(f"{name}  ·  {address}{suffix}")
                item.setData(Qt.ItemDataRole.UserRole, dict(device))
                discovered_list.addItem(item)
                # 每秒刷新时保留用户当前选中项，避免点选后又被清空
                if device.get("device_id") == selected_id:
                    discovered_list.setCurrentItem(item)

        def refresh_conflicts():
            conflict_list.clear()
            if manager is None:
                return
            try:
                entries = manager.list_conflicts(5)
            except Exception as exc:  # noqa: BLE001
                logger.debug(f"读取同步冲突记录失败: {exc}")
                return
            from services.lan_sync.conflicts import format_conflict
            for entry in entries:
                try:
                    text = format_conflict(entry)
                except Exception:  # noqa: BLE001
                    text = str(entry)
                item = QListWidgetItem(text)
                item.setToolTip(str(entry.get("created_at") or ""))
                conflict_list.addItem(item)

        def refresh_status():
            if manager is None:
                status_label.setText(tr("lan_sync_unavailable", "同步服务不可用"))
                status_label.setStyleSheet(AppStyles.settings_status_style('error'))
                return
            status = manager.status()
            if status.get("running"):
                text = (
                    f"● {tr('lan_sync_running', '同步已开启')}  "
                    f"{tr('lan_sync_port_actual', '端口')}: {status.get('port')}  "
                    f"{tr('lan_sync_peer_count', '已配对')}: {status.get('peers', 0)}  "
                    f"{tr('lan_sync_discovered_count', '发现')}: {status.get('discovered', 0)}"
                )
                if status.get("last_sync"):
                    text += f"\n{tr('lan_sync_last', '最近同步')}: {status.get('last_sync')}"
                last_applied = int(status.get("last_applied") or 0)
                if last_applied:
                    text += f"  {tr('lan_sync_last_applied', '写回')}: {last_applied}"
                text += f"  {tr('lan_sync_conflicts_count', '冲突')}: {status.get('conflicts', 0)}"
                if status.get("syncing"):
                    text += f"  ({tr('lan_sync_syncing', '同步中…')})"
                if status.get("last_error"):
                    text += f"\n{tr('lan_sync_error', '异常')}: {status.get('last_error')}"
                status_label.setStyleSheet(AppStyles.settings_status_style(
                    'error' if status.get("last_error") else 'ok'))
            else:
                text = f"○ {tr('lan_sync_stopped', '同步未开启')}"
                if getattr(manager, "start_error", ""):
                    text += f"\n{tr('lan_sync_start_failed', '启动失败')}: {manager.start_error}"
                status_label.setStyleSheet(AppStyles.settings_status_style(
                    'error' if getattr(manager, "start_error", "") else 'idle'))
            status_label.setText(text)

        def _on_sync_now():
            if manager is None:
                return
            if not manager.is_running():
                self.window.status_bar_show_message(
                    tr("lan_sync_need_enable", "请先勾选开启并保存设置"), 5000)
                return
            manager.request_sync()
            self.window.status_bar_show_message(tr("lan_sync_triggered", "已触发同步"), 3000)

        def _on_unpair():
            if manager is None:
                return
            item = peer_list.currentItem()
            if item is None:
                return
            device_id = item.data(Qt.ItemDataRole.UserRole)
            if not device_id:
                return
            if QMessageBox.question(
                    self.window, tr("lan_sync_unpair", "取消配对"),
                    tr("lan_sync_unpair_confirm", "确定删除这台设备的配对？对方将无法再同步。"),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            manager.remove_peer(device_id)
            refresh_peers()
            refresh_status()

        def _begin_pair(host, port):
            if manager is None:
                return
            if not enable_check.isChecked():
                QMessageBox.information(self.window, tr("lan_sync_pair", "配对新设备"),
                                        tr("lan_sync_need_enable", "请先勾选开启并保存设置"))
                return
            if not manager.is_running():
                QMessageBox.information(
                    self.window, tr("lan_sync_pair", "配对新设备"),
                    tr("lan_sync_need_save", "请先点「保存」启动本机同步服务，再配对。"))
                return
            pair_button.setEnabled(False)
            pair_discovered_button.setEnabled(False)
            waiting_code = {'sas': ''}

            def _on_waiting(_hello, sas):
                waiting_code['sas'] = sas

            # 发起配对，并在等待对方确认期间展示 6 位验证码（双方应一致）
            try:
                future = manager.pair_async(host, port, on_waiting=_on_waiting)
            except Exception as exc:  # noqa: BLE001
                pair_button.setEnabled(True)
                pair_discovered_button.setEnabled(True)
                QMessageBox.warning(self.window, tr("lan_sync_pair", "配对新设备"), str(exc))
                return

            status_label.setText(tr(
                "lan_sync_waiting", "已向 {addr} 发送配对请求，请在对方设备上点「允许」。").format(
                addr=f"{host}:{port}"))
            poll = QTimer(container)
            poll.setInterval(300)

            def _check():
                if not future.done():
                    if waiting_code['sas']:
                        status_label.setText(tr(
                            "lan_sync_code",
                            "验证码 {sas}：请确认与对方屏幕一致，再由对方点「允许」。").format(
                            sas=waiting_code['sas']))
                    return
                poll.stop()
                pair_button.setEnabled(True)
                pair_discovered_button.setEnabled(True)
                try:
                    peer = future.result()
                except Exception as exc:  # noqa: BLE001
                    QMessageBox.warning(
                        self.window, tr("lan_sync_pair", "配对新设备"),
                        f"{tr('lan_sync_pair_failed', '配对失败')}: {exc}")
                else:
                    QMessageBox.information(
                        self.window, tr("lan_sync_pair", "配对新设备"),
                        tr("lan_sync_pair_ok", "已与「{name}」配对，收藏与订阅源会自动同步。").format(
                            name=peer.get("name") or str(peer.get("device_id", ""))[:8]))
                refresh_peers()
                refresh_discovered()
                refresh_status()

            poll.timeout.connect(_check)
            poll.start()

        def _on_pair():
            if manager is None:
                return
            from services.lan_sync.client import SyncError, parse_peer_address
            try:
                host, port = parse_peer_address(ip_edit.text(), 8787)
            except SyncError as exc:
                QMessageBox.warning(self.window, tr("lan_sync_pair", "配对新设备"), str(exc))
                return
            _begin_pair(host, port)

        def _on_pair_discovered():
            item = discovered_list.currentItem()
            if item is None:
                return
            device = item.data(Qt.ItemDataRole.UserRole) or {}
            device_id = device.get("device_id")
            if manager is None or not device_id:
                return
            if any(peer.get("device_id") == device_id for peer in manager.list_peers()):
                QMessageBox.information(
                    self.window, tr("lan_sync_pair", "配对新设备"),
                    tr("lan_sync_already_paired_hint", "这台设备已经配对，无需重复操作。"))
                return
            try:
                port = int(device.get("port") or 8787)
            except (TypeError, ValueError):
                port = 8787
            _begin_pair(str(device.get("host") or ""), port)

        pair_button.clicked.connect(_on_pair)
        pair_discovered_button.clicked.connect(_on_pair_discovered)
        sync_button.clicked.connect(_on_sync_now)
        unpair_button.clicked.connect(_on_unpair)

        timer = QTimer(container)
        timer.setInterval(1000)
        timer.timeout.connect(refresh_status)
        timer.timeout.connect(refresh_discovered)
        timer.timeout.connect(refresh_conflicts)
        timer.start()
        refresh_peers()
        refresh_discovered()
        refresh_conflicts()
        refresh_status()
        return container
