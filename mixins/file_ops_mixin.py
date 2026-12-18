import os
import copy

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QCheckBox, QMenu, QMessageBox
from core.log_manager import global_logger as logger
from core.application_state import app_state
from utils.general_utils import qt_object_alive

from .context_mixin import PlayerContextMixin


class FileOpsMixin(PlayerContextMixin):
    """从 IPTVPlayer 提取的文件操作/本地视频职责"""

    def _find_recent_files_menu(self):
        """从当前菜单栏里解析「最近打开」子菜单，找不到返回 None。

        切换语言会整块重建菜单，macOS 上菜单栏换父对象也可能让旧子菜单的
        C++ 对象失效；这里不信任缓存引用，只认当前菜单栏里仍然有效的对象。
        """
        menu_bar = getattr(self, '_custom_menu_bar', None)
        if not qt_object_alive(menu_bar):
            return None
        recent_title = self.language_manager.tr("menu_recent_open", "Recent")
        for top_action in menu_bar.actions():
            top_menu = top_action.menu()
            if not qt_object_alive(top_menu):
                continue
            for sub_action in top_menu.actions():
                submenu = sub_action.menu()
                if qt_object_alive(submenu) and submenu.title() == recent_title:
                    return submenu
        return None

    def _find_file_menu(self):
        """找到当前的「文件」菜单，用于兜底补建「最近打开」子菜单。"""
        menu_bar = getattr(self, '_custom_menu_bar', None)
        if not qt_object_alive(menu_bar):
            return None
        file_title = self.language_manager.tr("menu_file", "File")
        for action in menu_bar.actions():
            menu = action.menu()
            if qt_object_alive(menu) and menu.title() == file_title:
                return menu
        return None

    def _locate_recent_files_menu(self):
        """拿到当前有效的「最近打开」子菜单，必要时重建菜单栏或补建子菜单。

        旧实现直接使用 self.recent_menu：菜单栏重建后该对象可能已被 Qt
        销毁，clear() 会抛 RuntimeError。这里按"解析 → 重建 → 补建"逐级
        恢复，保证菜单可用而不是吞掉异常。
        """
        menu = self._find_recent_files_menu()
        if menu is None and hasattr(self, 'setup_menu_bar'):
            # skip 更新，避免重建过程中再次回到这里形成递归
            self.setup_menu_bar(skip_recent_files=True)
            menu = self._find_recent_files_menu()
        if menu is None:
            file_menu = self._find_file_menu()
            if file_menu is not None:
                # 显式指定父菜单，避免只靠 Python 引用维持 C++ 对象
                menu = QMenu(self.language_manager.tr("menu_recent_open", "Recent"), file_menu)
                file_menu.addMenu(menu)
        if menu is None:
            raise RuntimeError("「最近打开」菜单不可用：菜单栏未创建")
        self.recent_menu = menu
        return menu

    def update_recent_files_menu(self, menu=None):
        menu = menu if qt_object_alive(menu) else getattr(self, 'recent_menu', None)
        if not qt_object_alive(menu):
            menu = self._locate_recent_files_menu()
        menu.clear()
        recent_files = self.config.load_recent_files()
        if not recent_files:
            no_recent_action = QAction(self.language_manager.tr("no_recent_files", "No recent files"), self)
            no_recent_action.setEnabled(False)
            menu.addAction(no_recent_action)
        else:
            for file_path in recent_files:
                action = QAction(file_path, self)
                action.triggered.connect(lambda checked, path=file_path: self.open_recent_file(path))
                menu.addAction(action)

    def open_recent_file(self, file_path):
        self.settings_ops.open_recent_file(file_path)

    def _apply_m3u_content(self, content, file_path):
        tr = self.language_manager.tr
        _unnamed = tr('unnamed', '未命名')
        _uncategorized = tr('uncategorized', '未分类')
        try:
            from services.m3u_parser import parse_m3u_content
            channels, header_attrs = parse_m3u_content(content)
            if channels:
                self.channel_model._source_file_path = file_path
                self.channel_model._last_header_attrs = header_attrs
                new_channels = []
                for i, ch in enumerate(channels):
                    new_channels.append({
                        "id": i + 1,
                        "name": ch.get('name', _unnamed),
                        "url": ch.get('url', ''),
                        "logo": ch.get('logo', ''),
                        "group": ch.get('group', _uncategorized),
                        "_groups": ch.get('_groups', [ch.get('group', _uncategorized)]),
                        "tvg_id": ch.get('tvg_id', ''),
                        "tvg_chno": ch.get('tvg_chno', ''),
                        "tvg_shift": ch.get('tvg_shift', ''),
                        "catchup": ch.get('catchup', ''),
                        "catchup_days": ch.get('catchup_days', ''),
                        "catchup_source": ch.get('catchup_source', ''),
                        "resolution": ch.get('resolution', ''),
                        "current_program": '',
                        "source": '',
                        "_raw_extinf": ch.get('_raw_extinf', ''),
                        "_all_tags": ch.get('_all_tags', {})
                    })

                # 本地块整体替换，再按「本地在前、订阅在后」重建聚合表
                self._apply_local_block(
                    new_channels, file_path,
                    header_attrs=getattr(self.channel_model, '_last_header_attrs', None),
                )

                if app_state.channel_count > 0:
                    self.current_channel = app_state.get_channel_by_index(0)
                    display_name = self._get_display_channel_name(self.current_channel)
                    self.channel_name.setText(display_name)

                if hasattr(self, 'playlist_tab'):
                    self.playlist_tab.setCurrentIndex(1)
                self.populate_channel_list(source='local')
                # 文件头 epg_url 登记为补充源（已配置同地址源时跳过）
                self.settings_ops._apply_header_epg_url()
                try:
                    # 立刻刷新顶部当前节目与节目单面板，避免停留在上一个频道
                    if app_state.channel_count > 0:
                        self.update_channel_info_on_selection()
                        self._populate_epg_list()
                    # EPG 未加载或解析时用的不是这份频道表时，后台按当前频道表重载
                    self.settings_ops._ensure_epg_for_playlist_channels()
                except Exception as refresh_err:
                    logger.warning(f"刷新最近打开文件的节目信息失败: {refresh_err}")
                self.status_bar.showMessage(f"{tr('file_opened', 'File opened')}: {file_path}")
                logger.info(f"成功打开最近文件: {file_path}, 共 {app_state.channel_count} 个频道")
            else:
                self.status_bar.showMessage(tr("file_format_error", "文件格式错误") or '')
        except Exception as ex:
            logger.error(f"应用M3U内容失败: {str(ex)}")
            self.status_bar.showMessage(f"{tr('file_open_failed', 'Failed to open file')}: {str(ex)}")

    def open_playlist(self):
        self.settings_ops.open_playlist()

    def _open_stream(self):
        self.settings_ops._open_stream()

    def _open_video_file(self):
        from ui.dialogs.video_open_dialog import VideoOpenDialog
        dialog = VideoOpenDialog(self, language_manager=self.language_manager)
        if dialog.exec() == 1:
            path = dialog.get_selected_path()
            if path:
                self._open_video_path(path)

    def _open_video_path(self, path):
        tr = self.language_manager.tr
        if os.path.isfile(path):
            self._add_local_video_and_track(path)
            return

        if os.path.isdir(path):
            from services.mpv_player_service import MpvPlayerController
            bdmv = MpvPlayerController._detect_bdmv_path(path)
            if bdmv:
                name = os.path.basename(os.path.dirname(bdmv)) or os.path.basename(bdmv)
                channel = {
                    'name': name,
                    'url': path,
                    'group': tr("bluray", "蓝光原盘"),
                    '_groups': [tr("bluray", "蓝光原盘")],
                }
                self._add_to_local_list(channel)
                self.config.add_recent_file(path)
                self.update_recent_files_menu()
                return

            recursive = False
            while True:
                try:
                    media_files = self._scan_media_folder(path, recursive=recursive)
                except OSError:
                    QMessageBox.warning(
                        self, tr("open_video", "打开视频"),
                        tr("no_permission_folder", "无权限访问该文件夹"),
                    )
                    return

                if not media_files:
                    if not recursive:
                        answer = QMessageBox.question(
                            self, tr("open_video", "打开视频"),
                            tr("no_media_in_folder_ask_subfolders",
                               "所选文件夹中未找到支持的音视频文件，是否包含子文件夹？"),
                            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                            QMessageBox.StandardButton.No,
                        )
                        if answer == QMessageBox.StandardButton.Yes:
                            recursive = True
                            continue
                    else:
                        QMessageBox.information(
                            self, tr("open_video", "打开视频"),
                            tr("no_media_in_folder", "所选文件夹中未找到支持的音视频文件"),
                        )
                    return

                folder_name = os.path.basename(path.rstrip(os.sep)) or tr('video', '视频')
                mode, next_recursive = self._ask_folder_open_mode(
                    folder_name, len(media_files), recursive)
                if mode is None:
                    return
                if next_recursive != recursive:
                    # 用户在弹窗里切换了「包含子文件夹」，按新范围重新扫描并更新数量
                    recursive = next_recursive
                    continue
                break

            channels = []
            for vf in media_files:
                name = os.path.splitext(os.path.basename(vf))[0]
                channels.append({
                    'name': name,
                    'url': vf,
                    'group': folder_name,
                    '_groups': [folder_name],
                })
            added = self._add_local_channels_batch(channels, play_first=(mode == 'play'))
            if mode == 'append':
                self.status_bar.showMessage(
                    f"{tr('folder_added_to_playlist', '已添加到播放列表')}: {added}")
            self.config.add_recent_file(path)
            self.update_recent_files_menu()

    def _scan_media_folder(self, path, recursive=False):
        """扫描文件夹中的可播放媒体文件（与拖放/打开文件使用同一套扩展名）。

        recursive=True 时包含子文件夹；对软链接与目录循环做防护，
        同一物理文件只返回一次。
        """
        exts = tuple(self.VIDEO_EXTENSIONS) + tuple(self.AUDIO_EXTENSIONS)
        files = []
        seen_files = set()
        visited_dirs = set()

        def _walk(folder):
            real_dir = os.path.normcase(os.path.realpath(folder))
            if real_dir in visited_dirs:
                return
            visited_dirs.add(real_dir)
            try:
                entries = list(os.scandir(folder))
            except OSError:
                if folder == path:
                    raise
                return
            for entry in entries:
                try:
                    is_dir = entry.is_dir()
                except OSError:
                    continue
                if is_dir:
                    if recursive:
                        _walk(entry.path)
                    continue
                try:
                    if not entry.is_file():
                        continue
                except OSError:
                    continue
                if not entry.name.lower().endswith(exts):
                    continue
                file_key = os.path.normcase(os.path.realpath(entry.path))
                if file_key in seen_files:
                    continue
                seen_files.add(file_key)
                files.append(entry.path)

        _walk(path)
        files.sort(key=lambda p: os.path.relpath(p, path).lower())
        return files

    def _ask_folder_open_mode(self, folder_name, count, recursive=False):
        """文件夹打开方式：播放全部 / 追加到播放列表 / 取消；可切换是否包含子文件夹。"""
        tr = self.language_manager.tr
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("open_folder_title", "打开文件夹"))
        box.setText(
            f"{folder_name}\n"
            + tr("folder_media_found", "找到 {count} 个可播放文件").replace('{count}', str(count))
        )
        sub_box = QCheckBox(tr("include_subfolders", "包含子文件夹"), box)
        sub_box.setChecked(recursive)
        sub_box.setToolTip(tr("include_subfolders_tooltip", "递归扫描子文件夹中的音视频文件"))
        box.setCheckBox(sub_box)
        play_btn = box.addButton(tr("play_all", "播放全部"), QMessageBox.ButtonRole.AcceptRole)
        add_btn = box.addButton(tr("add_folder_to_playlist", "添加到播放列表"),
                                QMessageBox.ButtonRole.ActionRole)
        box.addButton(tr("cancel", "取消"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(play_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is play_btn:
            return 'play', sub_box.isChecked()
        if clicked is add_btn:
            return 'append', sub_box.isChecked()
        return None, sub_box.isChecked()

    def _add_local_channels_batch(self, channels, play_first=True):
        """批量加入本地列表，只重建一次界面；可选立即播放第一个文件。"""
        existing = {
            ch.get('url') for ch in self._local_channels
            if isinstance(ch, dict) and ch.get('url')
        }
        appended = []
        for ch in channels:
            url = ch.get('url')
            if not url or url in existing:
                continue
            item = copy.deepcopy(ch)
            item.setdefault('source', '')
            self.channel_store.append('local', item)
            existing.add(url)
            appended.append(item)

        self._local_channels_dirty = True
        rebuild = getattr(self, '_rebuild_channel_aggregation', None)
        if callable(rebuild):
            rebuild()
        self.playlist_tab.setCurrentIndex(1)
        self._update_groups_for('local')
        self._populate_channel_list_for(
            self.local_channel_list, self._local_channels,
            self.local_group_combo.currentText()
        )

        if play_first and channels:
            idx = next(
                (i for i, ch in enumerate(self._local_channels)
                 if isinstance(ch, dict) and ch.get('url') == channels[0].get('url')),
                -1,
            )
            if idx >= 0:
                self._select_local_index(idx)
                self.current_channel = self._local_channels[idx]
                self.update_channel_info_on_selection()
                self.play_channel(self.current_channel)
        elif appended:
            idx = self._local_channels.index(appended[0])
            self._scroll_local_index(idx)
        return len(appended)

    def _select_local_index(self, idx):
        self.local_channel_list.setCurrentItem(self._local_index_item(idx))

    def _scroll_local_index(self, idx):
        item = self._local_index_item(idx)
        if item:
            self.local_channel_list.scrollToItem(item)

    def _local_index_item(self, idx):
        for i in range(self.local_channel_list.count()):
            item = self.local_channel_list.item(i)
            if item and item.data(Qt.ItemDataRole.UserRole) == idx:
                return item
        return None

    def _create_local_video_channel(self, path: str, group_key: str = "local_video", group_default: str = "本地视频") -> dict:
        name = os.path.splitext(os.path.basename(path))[0]
        audio_exts = ('.mp3', '.flac', '.wav', '.aac', '.ogg', '.opus', '.wma', '.m4a', '.ape', '.alac', '.wv', '.tta', '.dts', '.ac3', '.mid', '.midi')
        if path.lower().endswith(audio_exts):
            group = self.language_manager.tr("local_audio", "本地音频")
        else:
            group = self.language_manager.tr(group_key, group_default)
        return {
            'name': name,
            'url': path,
            'group': group,
            '_groups': [group],
        }

    def _add_local_video_and_track(self, path: str, group_key: str = "local_video", group_default: str = "本地视频"):
        channel = self._create_local_video_channel(path, group_key, group_default)
        self._add_to_local_list(channel)
        self.config.add_recent_file(path)
        self.update_recent_files_menu()

    def _add_to_local_list(self, channel):
        item = copy.deepcopy(channel)
        item.setdefault('source', '')
        self.channel_store.append('local', item)
        self._local_channels_dirty = True
        rebuild = getattr(self, '_rebuild_channel_aggregation', None)
        if callable(rebuild):
            rebuild()
        new_idx = len(self._local_channels) - 1
        self.playlist_tab.setCurrentIndex(1)
        self._update_groups_for('local')
        self._populate_channel_list_for(
            self.local_channel_list, self._local_channels,
            self.local_group_combo.currentText()
        )
        for i in range(self.local_channel_list.count()):
            item = self.local_channel_list.item(i)
            if item and item.data(Qt.ItemDataRole.UserRole) == new_idx:
                self.local_channel_list.setCurrentItem(item)
                break
        self.current_channel = channel
        self.update_channel_info_on_selection()
        self.play_channel(channel)

    def save_as(self):
        self.settings_ops.save_as()

    def show_usage_instructions(self):
        self.settings_ops.show_usage_instructions()

    def save_window_layout(self):
        self.settings_ops.save_window_layout()