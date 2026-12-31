"""播放列表与单流文件的打开/保存：M3U/TXT 读写、最近文件、URL 直开。

同时包含两个后台线程类（EPG 加载、启动自动打开上次播放列表）。
"""

import os

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from core.application_state import app_state
from core.log_manager import global_logger as logger
from core.subscription_manager import global_subscription_manager, normalize_epg_url
from services.m3u_parser import load_m3u_file
from ui.floating_dialog import FloatingDialog
from ui.layout_themes import clamp_epg_width
from ui.styles import AppStyles
from ui.theme_manager import get_theme_manager


class _EpgLoadThread(QThread):
    """EPG 数据加载线程（替代裸 daemon Thread，确保生命周期可管理）"""
    done = Signal(str)

    def run(self):
        last_msg = {'text': ''}

        def _status(msg):
            last_msg['text'] = msg

        try:
            ok = global_subscription_manager.load_all_epg_data(_status)
            if ok:
                app_state.epg_data = global_subscription_manager.get_epg_data_copy()
        except Exception as e:
            logger.error(f"EPG数据加载失败: {e}")
            last_msg['text'] = f"EPG 更新失败: {e}"
        finally:
            self.done.emit(last_msg['text'])


class _AutoOpenPlaylistThread(QThread):
    """启动自动打开上次播放列表的读取线程：存在性检查与解析都在后台完成。"""
    done = Signal(object)

    def __init__(self, file_path: str, parent=None):
        super().__init__(parent)
        self._file_path = file_path

    def run(self):
        result = {
            'path': self._file_path,
            'status': 'error',
            'channels': [],
            'header_attrs': {},
        }
        try:
            if not os.path.isfile(self._file_path):
                result['status'] = 'missing'
            else:
                content = load_m3u_file(self._file_path)
                from services.m3u_parser import parse_m3u_content
                channels, header_attrs = parse_m3u_content(content)
                if channels:
                    result['status'] = 'ok'
                    result['channels'] = channels
                    result['header_attrs'] = header_attrs or {}
                else:
                    result['status'] = 'empty'
        except Exception as e:
            logger.debug(f"启动自动打开上次播放列表失败: {e}")
        self.done.emit(result)


class PlaylistFileOpsMixin:
    """播放列表与单流文件的打开/保存，由 SettingsFileOperations 继承。"""

    def open_playlist(self, file_filter: str | None = None):
        file_path, _ = QFileDialog.getOpenFileName(
            self.window,
            self._tr("open_playlist", "Open Channel List"),
            "",
            file_filter or "M3U Files (*.m3u *.m3u8);;Text Files (*.txt);;All Files (*)"
        )
        if file_path:
            self._load_playlist_file(file_path)

    def open_specific_file(self, file_path: str):
        if file_path and os.path.isfile(file_path):
            self._load_playlist_file(file_path)

    def save_as(self):
        tab = self.window.playlist_tab
        if tab and tab.currentIndex() == 1:
            channels = self.window._local_channels
        else:
            channels = self.window._sub_channels
        if not channels:
            QMessageBox.warning(
                self.window,
                self._tr("warning", "Warning"),
                self._tr("no_channels_to_save", "No channels to save")
            )
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self.window,
            self._tr("save_as", "Save As"),
            "",
            "M3U Files (*.m3u);;Text Files (*.txt);;All Files (*)"
        )
        if file_path:
            self._save_playlist_file(file_path)

    def _load_playlist_file(self, file_path: str, silent: bool = False):
        """打开本地播放列表：替换本地来源块，再重建聚合表。

        silent=True 用于启动自动打开：不切页签、不弹错误框、不自动播放。
        """
        tr = self._tr
        try:
            content = load_m3u_file(file_path)

            from services.m3u_parser import parse_m3u_content
            channels, header_attrs = parse_m3u_content(content)
            model = getattr(self.window, 'channel_model', None)
            if model is not None:
                model._source_file_path = file_path
                model._last_header_attrs = header_attrs

            self.window._apply_local_block(
                channels, file_path, header_attrs=header_attrs, silent=silent)

            self._apply_header_epg_url()

            if not silent and self.window.playlist_tab:
                self.window._switch_playlist_tab(1) if hasattr(
                    self.window, '_switch_playlist_tab') else self.window.playlist_tab.setCurrentIndex(1)

            self._ensure_epg_for_playlist_channels()

            if not silent:
                from core.config_manager import ConfigManager
                ConfigManager().add_recent_file(file_path)
                if hasattr(self.window, 'update_recent_files_menu'):
                    self.window.update_recent_files_menu()

            logger.info(f"成功加载播放列表: {file_path}, 共 {len(channels)} 个频道")
        except Exception as e:
            logger.error(f"加载播放列表失败: {e}")
            if silent:
                return
            QMessageBox.critical(
                self.window,
                tr("error", "Error"),
                tr("open_file_error", "Failed to load channel list. Please check the file format and try again.")
            )

    def _apply_header_epg_url(self) -> bool:
        """按 M3U 文件头 epg_url 登记并在后台补充加载 EPG。

        文件头地址作为「补充源」登记到订阅控制器：即使已配置 EPG 源，
        只要地址不同也会补充加载，最后按聚合频道表过滤；已配置的同地址源跳过。
        下载在后台线程执行，不阻塞界面；加载完成后由 EPG 更新回调刷新节目单。
        """
        model = getattr(self.window, 'channel_model', None)
        attrs = getattr(model, '_last_header_attrs', None) or {}
        epg_url = attrs.get('epg_url', '')
        ctrl = getattr(self.window, 'subscription_ctrl', None)
        register = getattr(ctrl, 'register_local_header_epg_url', None)
        if callable(register):
            # 换文件时整体替换本地补充源：新文件没写 epg_url 就清掉旧登记
            register(epg_url)
        if not epg_url:
            return False
        configured = {
            normalize_epg_url(src.get('url', ''))
            for src in (global_subscription_manager.get_epg_sources() or [])
        }
        if normalize_epg_url(epg_url) in configured:
            return False
        load_async = getattr(ctrl, 'load_local_header_epg_async', None)
        if not callable(load_async):
            return False
        logger.info(f"本地文件头发现EPG地址，作为补充源后台加载: {epg_url[:80]}")
        return load_async(epg_url)

    def _ensure_epg_for_playlist_channels(self):
        """频道表换成新播放列表后，确保 EPG 是按这份频道表解析的。

        冷启动时 EPG 可能还未加载，或上次解析用的是别的频道表（解析会按当时
        频道表过滤），这里交给订阅控制器在后台按当前频道表重载并刷新节目单。
        """
        ctrl = getattr(self.window, 'subscription_ctrl', None)
        ensure = getattr(ctrl, 'ensure_epg_for_current_channels', None)
        if callable(ensure):
            ensure()

    def _is_auto_open_last_playlist_enabled(self) -> bool:
        try:
            settings = self.window.config.load_playback_settings()
            if isinstance(settings, dict):
                return bool(settings.get('auto_open_last_playlist', False))
        except Exception as e:
            logger.debug(f"读取启动自动打开上次播放列表设置失败: {e}")
        return False

    def restore_last_active_tab(self):
        """按上次退出所在页签恢复。

        记录为本地页但本地块为空时，只有「自动打开上次播放列表」确实有记录
        才先停在本地页等待后台填充；否则回落到订阅页。
        命令行/双击传入文件优先，不覆盖已经打开的本地页。
        """
        if getattr(self.window, '_skip_auto_open_last_playlist', False):
            return
        tab = getattr(self.window, 'playlist_tab', None)
        if tab is None:
            return
        try:
            idx = int(self.window.config.load_last_active_tab())
        except Exception:
            idx = 0
        if idx not in (0, 1, 2, 3):
            idx = 0
        if idx == 1 and not (getattr(self.window, '_local_channels', None) or []):
            auto = self._is_auto_open_last_playlist_enabled()
            last = self.window.config.load_last_playlist().get('last_file', '')
            if not (auto and last):
                idx = 0
        switch = getattr(self.window, '_switch_playlist_tab', None)
        if callable(switch):
            switch(idx)
        else:
            tab.setCurrentIndex(idx)

    def maybe_auto_open_last_playlist(self):
        """启动时静默打开上次的本地 m3u：只准备数据，不自动播放、不切页签、不选频道。"""
        if getattr(self.window, '_skip_auto_open_last_playlist', False):
            return
        if not self._is_auto_open_last_playlist_enabled():
            return
        last_file = self.window.config.load_last_playlist().get('last_file', '')
        if not last_file:
            return
        self._auto_open_thread = _AutoOpenPlaylistThread(last_file, self.window)
        self._auto_open_thread.done.connect(self._on_auto_open_last_playlist_done)
        self._auto_open_thread.finished.connect(self._auto_open_thread.deleteLater)
        self._auto_open_thread.start()

    def _on_auto_open_last_playlist_done(self, result):
        # 线程信号回到主线程再改频道块与 UI
        from utils.thread_safety import invoke_on_thread
        invoke_on_thread(self.window, lambda: self._apply_auto_open_result(result))

    def _apply_auto_open_result(self, result):
        status = result.get('status')
        path = result.get('path', '')
        tr = self._tr
        if status == 'missing':
            info = self.window.config.record_last_playlist_miss()
            if hasattr(self.window, 'status_bar_show_message'):
                self.window.status_bar_show_message(
                    tr('last_playlist_missing',
                       '上次打开的频道列表不存在: {path}').format(path=path), 5000)
            if info.get('cleared'):
                logger.info(f"上次播放列表连续缺失，已清除记录: {path}")
            # 记录为本地但文件丢失：回落到订阅页
            ensure = getattr(self.window, '_ensure_playlist_tab_has_content', None)
            if callable(ensure):
                ensure()
            return
        if status == 'ok':
            channels = result.get('channels') or []
            header_attrs = result.get('header_attrs') or {}
            model = getattr(self.window, 'channel_model', None)
            if model is not None:
                model._source_file_path = path
                model._last_header_attrs = header_attrs
            self.window._apply_local_block(
                channels, path, header_attrs=header_attrs, silent=True)
            self._apply_header_epg_url()
            self._ensure_epg_for_playlist_channels()
            logger.info(f"启动自动打开上次播放列表: {path}, {len(channels)} 个频道")
        elif status == 'empty':
            logger.warning(f"上次播放列表解析为空: {path}")
        else:
            logger.debug(f"启动自动打开上次播放列表失败: {path}")

    def _save_playlist_file(self, file_path: str):
        tr = self._tr
        try:
            tab = self.window.playlist_tab
            if tab and tab.currentIndex() == 1:
                channels = self.window._local_channels
            else:
                channels = self.window._sub_channels
            if not channels:
                return
            if file_path.endswith('.m3u') or file_path.endswith('.m3u8'):
                self._save_as_m3u(channels, file_path)
            elif file_path.endswith('.txt'):
                self._save_as_txt(channels, file_path)
            else:
                self._save_as_m3u(channels, file_path)
            logger.info(f"成功保存播放列表: {file_path}")
        except Exception as e:
            QMessageBox.critical(
                self.window,
                tr("error", "Error"),
                tr("save_error", "Failed to save channel list. Please check the file path and permissions.")
            )

    @staticmethod
    def _save_as_m3u(channels: list, file_path: str, header_attrs: dict | None = None):
        try:
            from utils.github_proxy import load_settings, rewrite_url
            proxy_settings = load_settings()
        except Exception:
            proxy_settings = None
            rewrite_url = None
        with open(file_path, 'w', encoding='utf-8') as f:
            header = '#EXTM3U'
            attrs = header_attrs or {}
            epg_url = attrs.get('epg_url', '')
            if epg_url:
                header += f' x-tvg-url="{epg_url}"'
            for key in ('catchup', 'catchup-correction', 'catchup-source',
                        'catchup-days', 'catchup-type'):
                value = attrs.get(key, '')
                if value:
                    header += f' {key}="{value}"'
            f.write(header + '\n')
            from services.channel_dedup_service import channel_url_list
            for ch in channels:
                name = ch.get('name', '')
                channel_lines = channel_url_list(ch)
                group = ch.get('group', '')
                logo = ch.get('logo', ch.get('logo_url', ''))
                if logo and proxy_settings and rewrite_url:
                    logo = rewrite_url(logo, proxy_settings.get('enabled'),
                                       proxy_settings.get('proxy'))
                tags = ch.get('_all_tags', {}) or {}
                tvg_id = ch.get('tvg_id', '')
                tvg_name = tags.get('tvg-name', '')
                tvg_chno = tags.get('tvg-chno', '')
                tvg_shift = tags.get('tvg-shift', '')
                catchup = tags.get('catchup', '') or ch.get('catchup', '')
                catchup_days = tags.get('catchup-days', '') or ch.get('catchup_days', '')
                catchup_source = ch.get('catchup_source', '')
                catchup_correction = tags.get('catchup-correction', '')
                groups = ch.get('_groups', [])

                attrs = ['#EXTINF:-1']
                if tvg_id:
                    attrs.append(f'tvg-id="{tvg_id}"')
                if tvg_name:
                    attrs.append(f'tvg-name="{tvg_name}"')
                elif name:
                    attrs.append(f'tvg-name="{name}"')
                if logo:
                    attrs.append(f'tvg-logo="{logo}"')
                if tvg_chno:
                    attrs.append(f'tvg-chno="{tvg_chno}"')
                if tvg_shift:
                    attrs.append(f'tvg-shift="{tvg_shift}"')
                if group:
                    group_value = ';'.join(groups) if groups and len(groups) > 1 else group
                    attrs.append(f'group-title="{group_value}"')
                if catchup:
                    attrs.append(f'catchup="{catchup}"')
                if catchup_days:
                    attrs.append(f'catchup-days="{catchup_days}"')
                if catchup_source:
                    attrs.append(f'catchup-source="{catchup_source}"')
                if catchup_correction:
                    attrs.append(f'catchup-correction="{catchup_correction}"')

                f.write(' '.join(attrs) + f',{name}\n')
                for line_url in channel_lines:
                    f.write(f'{line_url}\n')

    @staticmethod
    def _save_as_txt(channels: list, file_path: str):
        with open(file_path, 'w', encoding='utf-8') as f:
            for ch in channels:
                f.write(f"{ch.get('name', '')},{ch.get('url', '')}\n")

    def open_recent_file(self, file_path):
        w = self.window
        tr = w.language_manager.tr

        VIDEO_EXTS = {'.mp4', '.mkv', '.avi', '.mov', '.flv', '.wmv', '.ts', '.webm'}

        def _handle_not_found():
            w.config.remove_recent_file(file_path)
            w.update_recent_files_menu()
            w.status_bar.showMessage(tr('file_not_found', 'File not found, removed from recent list'))
            logger.warning(f"最近文件不存在，已从列表移除: {file_path}")

        def _handle_url():
            sub_ctrl = w.subscription_ctrl if hasattr(w, 'subscription_ctrl') and w.subscription_ctrl else None
            if sub_ctrl:
                content = sub_ctrl._download_subscription_content(file_path)
                if content:
                    w._pending_last_channel = None
                    w._apply_m3u_content(content, file_path)
                    w.config.add_recent_file(file_path)
                    w.update_recent_files_menu()
                else:
                    w.status_bar.showMessage(tr("download_failed", "下载失败"))
                    logger.warning(f"下载最近链接失败: {file_path}")
            else:
                w.status_bar.showMessage(tr("download_failed", "下载失败"))

        def _handle_local_video():
            if not os.path.isfile(file_path):
                _handle_not_found()
                return
            w._add_local_video_and_track(file_path)

        def _handle_local_playlist():
            try:
                content = load_m3u_file(file_path)
                w._pending_last_channel = None
                w._apply_m3u_content(content, file_path)
                w.config.add_recent_file(file_path)
                w.update_recent_files_menu()
            except FileNotFoundError:
                _handle_not_found()
            except Exception as ex:
                logger.error(f"打开最近文件失败: {str(ex)}")
                w.status_bar.showMessage(tr('file_open_failed', 'Failed to open file'), 3000)

        if file_path.startswith('http'):
            _handle_url()
        elif os.path.isdir(file_path):
            # 最近打开记录里的文件夹仍按「打开本地文件夹」流程处理
            if hasattr(w, '_open_video_path'):
                w._open_video_path(file_path)
            else:
                _handle_not_found()
        elif os.path.splitext(file_path)[1].lower() in VIDEO_EXTS:
            _handle_local_video()
        else:
            _handle_local_playlist()

    def _open_stream(self):
        """打开串流地址"""

        w = self.window
        tr = w.language_manager.tr

        dialog = FloatingDialog(w, frameless=False, stay_on_top=False)
        dialog.setWindowTitle(tr("open_stream", "打开串流"))
        dialog.setMinimumWidth(600)
        dialog.setMinimumHeight(160)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        label = QLabel(tr("open_stream_url", "请输入直播地址或串流URL:"))
        layout.addWidget(label)

        url_input = QLineEdit()
        url_input.setPlaceholderText("http://example.com/stream.m3u8")
        url_input.setMinimumHeight(32)
        layout.addWidget(url_input)

        name_label = QLabel(tr("stream_name_optional", "频道名称（可选）:"))
        layout.addWidget(name_label)

        name_input = QLineEdit()
        name_input.setPlaceholderText(tr("stream_name_hint", "留空则自动命名"))
        name_input.setMinimumHeight(32)
        layout.addWidget(name_input)

        # "作为 M3U 列表解析"复选框
        # 用户可主动选择是否将输入的 URL 作为 M3U 列表解析
        # 不勾选时，系统自动判断（下载内容后根据 #EXTM3U 等标记判断）
        parse_as_playlist_checkbox = QCheckBox(
            tr("parse_as_playlist", "作为 M3U 频道列表解析（不勾选则自动判断）")
        )
        layout.addWidget(parse_as_playlist_checkbox)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        cancel_btn = QPushButton(tr("cancel", "取消"))
        cancel_btn.setFixedWidth(80)
        cancel_btn.clicked.connect(dialog.reject)
        btn_layout.addWidget(cancel_btn)
        ok_btn = QPushButton(tr("ok", "确定"))
        ok_btn.setFixedWidth(80)
        ok_btn.clicked.connect(dialog.accept)
        ok_btn.setDefault(True)
        btn_layout.addWidget(ok_btn)
        layout.addLayout(btn_layout)

        dialog.setStyleSheet(AppStyles.popup_dialog_style())

        tm = get_theme_manager()
        tm.register_window(dialog)

        url_input.setFocus()

        if dialog.exec() == QDialog.DialogCode.Accepted:
            url = url_input.text().strip()
            if url:
                self._open_stream_by_content(
                    url, name_input.text().strip(),
                    force_as_playlist=parse_as_playlist_checkbox.isChecked()
                )
                w.config.add_recent_file(url)
                w.update_recent_files_menu()
            tm.unregister_window(dialog)
        else:
            tm.unregister_window(dialog)

    def _open_stream_by_content(self, url: str, custom_name: str = '', force_as_playlist: bool = False):
        """根据URL内容自动判断是M3U列表还是单个串流

        Args:
            force_as_playlist: 强制作为 M3U 列表解析。
                True: 强制按 M3U 列表解析，下载失败则提示用户，不回退到单流。
                False: 自动判断（默认行为）。
        """

        from services.m3u_parser import parse_m3u_content, load_m3u_from_url_data
        from urllib.parse import urlparse
        w = self.window
        tr = w.language_manager.tr

        path_lower = urlparse(url).path.lower()
        maybe_m3u = path_lower.endswith(('.m3u', '.m3u8', '.txt'))

        if maybe_m3u or force_as_playlist:
            # URL 基本格式校验：必须包含协议scheme（如 http://、https://），
            # 或者是本地文件路径（以 / 或盘符开头）。
            # 避免用户误粘贴非URL内容（如命令行）后直接报底层异常。
            if '://' not in url and not (
                    url.startswith('/') or (len(url) >= 2 and url[1] == ':' and url[0].isalpha())):
                QMessageBox.warning(
                    w, tr("open_stream", "打开串流"),
                    tr("invalid_url_prompt",
                       "输入的地址格式不正确，请检查是否包含完整的URL\n"
                       "（例如 http://example.com/playlist.m3u）")
                )
                return

            content = ''
            try:
                import requests
                from utils.http_session import get as _http_get
                config = w.config
                timeout = int(config.get_value('Network', 'timeout', '30') or 30)
                from utils.general_utils import sanitize_http_header_value
                headers = {}
                user_agent = sanitize_http_header_value(
                    config.get_value('Network', 'user_agent', ''))
                referer = sanitize_http_header_value(
                    config.get_value('Network', 'referer', ''))
                if user_agent:
                    headers['User-Agent'] = user_agent
                if referer:
                    headers['Referer'] = referer

                ssl_verify = config.get_value('Network', 'ssl_verify', 'true').lower() != 'false'
                response = _http_get(url, timeout=timeout, headers=headers,
                                        allow_redirects=True, verify=ssl_verify)
                response.raise_for_status()
                content = load_m3u_from_url_data(response.content)
            except Exception as e:
                logger.error(f"下载M3U列表失败: {e}")
                if hasattr(w, 'status_bar_show_message'):
                    w.status_bar_show_message(tr("m3u_download_failed", "M3U列表下载失败"))
                # 强制作为列表解析时，下载失败则提示用户，不回退到单流
                if force_as_playlist:
                    QMessageBox.warning(
                        w, tr("open_stream", "打开串流"),
                        tr("m3u_download_failed_prompt",
                           "无法下载列表内容，请检查网络或地址是否正确。")
                    )
                    return
                # 否则回退到作为单频道串流处理（不 return）
                # 某些 m3u8 服务器会拒绝 requests 下载（UA/token 校验），
                # 但 mpv 内部使用自己的 HTTP 客户端可以正常播放，
                # 因此下载失败时不应阻止直接交给 mpv 播放。

            if content and content.lstrip().startswith('#EXTM3U'):
                # HLS Playlist 特有标记：#EXT-X-STREAM-INF（主播放列表）或 #EXT-X-TARGETDURATION（媒体播放列表）
                # 注意：#EXTINF 不能作为 HLS 判断依据，因为普通 M3U 频道列表也包含 #EXTINF
                is_hls = '#EXT-X-STREAM-INF' in content or '#EXT-X-TARGETDURATION' in content
                if is_hls:
                    # HLS 单流（主播放列表或媒体播放列表），作为单频道处理
                    if force_as_playlist:
                        # 用户强制作为列表解析，但实际是 HLS 单流，提示用户
                        logger.info("检测到HLS Playlist，用户强制作为列表解析，提示用户并作为单流添加")
                        QMessageBox.information(
                            w, tr("open_stream", "打开串流"),
                            tr("hls_not_playlist_prompt",
                               "检测到这是 HLS 单流，不是 M3U 频道列表。\n已作为单流添加到本地列表。")
                        )
                    else:
                        logger.info("检测到HLS Playlist，作为单频道串流处理")
                    name = custom_name
                    if not name:
                        name = url.split('/')[-1][:30] if '/' in url else url[:30]
                    channel = {
                        'name': name,
                        'url': url,
                        'group': tr("temp_stream", "临时串流"),
                        '_groups': [tr("temp_stream", "临时串流")],
                    }
                    w._add_to_local_list(channel)
                    if hasattr(w, 'status_bar_show_message'):
                        w.status_bar_show_message(
                            tr("temp_stream_added", "已作为临时串流添加到本地列表"), 4000)
                    return
                else:
                    try:
                        channels, _ = parse_m3u_content(content)
                    except Exception as e:
                        logger.error(f"解析M3U列表失败: {e}")
                        return

                    if not channels:
                        logger.warning("M3U列表解析结果为空")
                        return

                    import copy
                    w.playlist_tab.setCurrentIndex(1)
                    for ch in channels:
                        w.channel_store.append('local', copy.deepcopy(ch))
                    w._local_channels_dirty = True
                    w._update_groups_for('local')
                    # 显式切换到"全部频道"，确保新添加的频道能全部显示
                    # （_update_groups_for 在分组未变化时会跳过 combo 更新，
                    #  若当前选中的是某个特定分组，新频道会被过滤掉而不显示）
                    all_channels_text = tr("all_channels", "All Channels")
                    w.local_group_combo.blockSignals(True)
                    if w.local_group_combo.currentText() != all_channels_text:
                        w.local_group_combo.setCurrentText(all_channels_text)
                    w.local_group_combo.blockSignals(False)
                    w._populate_channel_list_for(
                        w.local_channel_list, w._local_channels,
                        all_channels_text
                    )
                    logger.info(f"已从M3U列表加载 {len(channels)} 个频道到本地列表")
                    if hasattr(w, 'status_bar_show_message'):
                        w.status_bar_show_message(
                            tr("m3u_loaded_n_channels", "已加载 {n} 个频道").format(n=len(channels))
                        )
                    if channels:
                        w.current_channel = channels[0]
                        w.update_channel_info_on_selection()
                        w.play_channel(channels[0])
                    return

        name = custom_name
        if not name:
            name = url.split('/')[-1][:30] if '/' in url else url[:30]
        channel = {
            'name': name,
            'url': url,
            'group': tr("temp_stream", "临时串流"),
            '_groups': [tr("temp_stream", "临时串流")],
        }
        w._add_to_local_list(channel)
        if hasattr(w, 'status_bar_show_message'):
            w.status_bar_show_message(
                tr("temp_stream_added", "已作为临时串流添加到本地列表"), 4000)

    def save_window_layout(self):
        config = self.window.config or self.window.config_manager
        if not config:
            logger.warning("无法保存窗口布局：未找到配置管理器")
            return

        geometry = self.window.geometry()

        floating_settings: dict[str, object] = {
            'epg_visible': self.window.epg_visible,
            'playlist_visible': self.window.playlist_visible,
            'floating_visible': self.window.floating_panel_visible,
        }

        if self.window.epg_dock:
            engine = getattr(self.window, 'layout_engine', None)
            epg_w = self.window.epg_dock.width()
            if engine is not None:
                try:
                    epg_w = clamp_epg_width(epg_w, self.window.width())
                    config.save_layout_epg_width(engine.current_theme, epg_w)
                except Exception as e:
                    logger.debug(f"保存主题 EPG 宽度失败: {e}")
            floating_settings['epg_width'] = epg_w
        if self.window.playlist_dock:
            floating_settings['playlist_width'] = self.window.playlist_dock.width()
            # 只有用户亲手拖过宽度才值得记下来：旧版本把「页签行内容撑出来的宽度」
            # 当成用户选择存进配置，恢复后右侧栏一直偏宽（macOS 约 340px）。
            floating_settings['playlist_width_user_set'] = bool(
                getattr(self.window.playlist_dock, '_user_resized', False))
        if self.window.floating_dock:
            floating_settings['floating_width'] = self.window.floating_dock.width()

        engine = getattr(self.window, 'layout_engine', None)
        # 右侧列主题的窗口宽度里含「侧栏加宽量」：存盘时要扣掉，
        # 否则下次启动恢复宽屏后再加一次侧栏，每启动一轮窗口就长一个侧栏宽度。
        width = geometry.width()
        extra = int(getattr(engine, '_sidebar_extra', 0) or 0)
        if extra > 0:
            width = max(200, width - extra)
        config.save_window_layout(
            x=geometry.x(), y=geometry.y(),
            width=width, height=geometry.height(),
            dividers=[]
        )
        config.save_ui_settings(floating_settings)
