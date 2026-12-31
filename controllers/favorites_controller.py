import os
from typing import Dict, Any, List, Optional
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMenu
from PySide6 import QtWidgets
from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QInputDialog, QListWidget, QListWidgetItem, QMessageBox,
)
from core.log_manager import global_logger as logger
from controllers.main_window_protocol import ChannelProtocol
from services.logo_resolver import resolve_channel_logo


def _managed_file_roots():
    """允许删除文件的根目录（realpath），只包含应用自己管理的缓存/导出目录。"""
    roots = []
    try:
        from utils.app_paths import get_cache_dir, get_export_dir
        roots.extend([get_cache_dir(), get_export_dir()])
    except Exception:
        pass
    resolved = []
    for root in roots:
        if not root:
            continue
        try:
            real = os.path.realpath(root)
        except OSError:
            continue
        if real not in resolved:
            resolved.append(real)
    return resolved


def _is_under_root(path, root):
    try:
        return os.path.commonpath([os.path.realpath(path), root]) == root
    except (ValueError, OSError):
        return False


def _is_local_media_entry(channel) -> bool:
    """本地频道且 URL 指向本地文件（非网络协议）。"""
    if not isinstance(channel, dict) or channel.get('source'):
        return False
    url = (channel.get('url') or '').strip()
    if not url:
        return False
    lower = url.lower()
    return not lower.startswith(('http://', 'https://', 'rtp://', 'udp://', 'rtsp://'))


def _delete_local_media_file(url: str) -> bool:
    """删除单个本地媒体文件，严格限定在应用管理目录内。

    只删除文件本身，不删除目录或同目录其它文件；越界/非普通文件/符号链接直接跳过。
    """
    try:
        raw = (url or '').strip()
        if raw.lower().startswith('file://'):
            raw = raw[7:]
            # Windows: file:///C:/path -> C:/path
            if os.name == 'nt' and len(raw) >= 3 and raw[0] == '/' and raw[2] == ':':
                raw = raw[1:]
        if not raw or not os.path.isabs(raw):
            return False
        if os.path.islink(raw):
            return False
        real = os.path.realpath(raw)
        if not os.path.isfile(real):
            return False
        if not any(_is_under_root(real, root) for root in _managed_file_roots()):
            return False
        os.remove(real)
        return True
    except Exception as e:
        logger.warning(f"删除本地媒体文件失败: {url}: {e}")
        return False


class FavoritesController:
    def __init__(self, main_window: ChannelProtocol):
        self.window: ChannelProtocol = main_window
        self._service = None

    def init_service(self, config_manager):
        from services.favorites_service import FavoritesService
        self._service = FavoritesService(config_manager)

    @property
    def service(self):
        return self._service

    def on_channel_played(self, channel: Dict[str, Any]):
        if self._service and channel and channel.get('url'):
            self._service.record_play(channel)
            playlist_tab = getattr(self.window, 'playlist_tab', None)
            if playlist_tab and playlist_tab.currentIndex() == 3:
                self.populate_history_tab()
            else:
                self._refresh_tab_counts()

    def toggle_favorite(self, channel: Optional[Dict[str, Any]] = None):
        ch = channel or getattr(self.window, 'current_channel', None)
        if not ch or not self._service:
            return
        is_fav = self._service.toggle_favorite(ch)
        tr = self.window.language_manager.tr
        if is_fav:
            self.window.status_bar_show_message(tr('added_to_favorites', '已添加到收藏夹'))
        else:
            self.window.status_bar_show_message(tr('removed_from_favorites', '已从收藏夹移除'))
        self.populate_favorites_tab()
        return is_fav

    def is_favorite(self, channel: Optional[Dict[str, Any]] = None) -> bool:
        ch = channel or getattr(self.window, 'current_channel', None)
        if not ch or not self._service:
            return False
        return self._service.is_favorite(ch)

    def get_favorites(self) -> List[Dict[str, Any]]:
        if self._service:
            return self._service.get_favorites()
        return []

    def get_play_history(self) -> List[Dict[str, Any]]:
        if self._service:
            return self._service.get_play_history()
        return []

    def _refresh_tab_counts(self):
        updater = getattr(self.window, '_update_playlist_tab_counts', None)
        if updater is not None:
            try:
                updater()
            except Exception as e:
                logger.debug(f"刷新页签条目数失败: {e}")

    def populate_favorites_tab(self):
        list_widget = getattr(self.window, 'fav_channel_list', None)
        if list_widget is None:
            return
        list_widget.clear()
        if not self._service:
            return
        from ui.styles import AppStyles
        w = self.window
        tr = w.language_manager.tr
        name_style = AppStyles.player_channel_list_name_style()
        channels = self._service.get_favorites()

        for idx, channel in enumerate(channels):
            try:
                channel_name = channel.get('name', tr('unnamed', 'Unnamed'))
                try:
                    item_widget = QtWidgets.QWidget()
                    item_layout = QtWidgets.QHBoxLayout(item_widget)
                    item_layout.setContentsMargins(5, 2, 5, 2)
                    item_layout.setSpacing(8)
                    logo_label = QtWidgets.QLabel()
                    logo_label.setFixedSize(44, 32)
                    logo_label.setStyleSheet(AppStyles.transparent_style())
                    logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    logo_label.setObjectName("channel_logo_label")
                    name_label = QtWidgets.QLabel(channel_name)
                    name_label.setStyleSheet(name_style)
                    name_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                    name_label.setWordWrap(False)
                    item_layout.addWidget(logo_label, 0, Qt.AlignmentFlag.AlignVCenter)
                    item_layout.addWidget(name_label, 1, Qt.AlignmentFlag.AlignVCenter)
                    item = QListWidgetItem()
                    item.setSizeHint(QSize(0, 40))
                    item.setData(Qt.ItemDataRole.UserRole, idx)
                    list_widget.addItem(item)
                    list_widget.setItemWidget(item, item_widget)
                except Exception as widget_ex:
                    simple_item = QListWidgetItem(channel_name)
                    simple_item.setData(Qt.ItemDataRole.UserRole, idx)
                    list_widget.addItem(simple_item)
                    if logger:
                        logger.warning(f"收藏项自定义widget创建失败(idx={idx})，使用简单文本: {widget_ex}")
                logo_url = resolve_channel_logo(channel)
                if logo_url:
                    logo_cache = getattr(w, '_logo_cache_service', None)
                    if logo_cache:
                        cached = logo_cache.get_scaled(logo_url, 44, 32)
                        if cached:
                            logo_label.setPixmap(cached)
                        else:
                            logo_cache.fetch_async(logo_url)
            except Exception as e:
                if logger:
                    logger.warning(f"填充收藏项失败(idx={idx}): {e}")
        empty_label = getattr(self.window, 'fav_empty_label', None)
        if empty_label:
            if len(channels) == 0:
                empty_label.show()
            else:
                empty_label.hide()
        self._refresh_tab_counts()

    def populate_history_tab(self):
        list_widget = getattr(self.window, 'history_channel_list', None)
        if list_widget is None:
            return
        list_widget.clear()
        if not self._service:
            return
        from ui.styles import AppStyles
        w = self.window
        tr = w.language_manager.tr
        name_style = AppStyles.player_channel_list_name_style()
        channels = self._service.get_play_history()

        for idx, channel in enumerate(channels):
            try:
                channel_name = channel.get('name', tr('unnamed', 'Unnamed'))
                play_time = channel.get('play_time', '')
                time_str = ''
                if play_time:
                    try:
                        from datetime import datetime
                        dt = datetime.fromisoformat(play_time)
                        time_str = dt.strftime('%m/%d %H:%M')
                    except Exception as e:
                        logger.debug(f"解析收藏播放时间失败: {e}")
                display_name = f"{channel_name}  {time_str}" if time_str else channel_name
                try:
                    item_widget = QtWidgets.QWidget()
                    item_layout = QtWidgets.QHBoxLayout(item_widget)
                    item_layout.setContentsMargins(5, 2, 5, 2)
                    item_layout.setSpacing(8)
                    logo_label = QtWidgets.QLabel()
                    logo_label.setFixedSize(44, 32)
                    logo_label.setStyleSheet(AppStyles.transparent_style())
                    logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    logo_label.setObjectName("channel_logo_label")
                    name_label = QtWidgets.QLabel(display_name)
                    name_label.setStyleSheet(name_style)
                    name_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                    name_label.setWordWrap(False)
                    item_layout.addWidget(logo_label, 0, Qt.AlignmentFlag.AlignVCenter)
                    item_layout.addWidget(name_label, 1, Qt.AlignmentFlag.AlignVCenter)
                    item = QListWidgetItem()
                    item.setSizeHint(QSize(0, 40))
                    item.setData(Qt.ItemDataRole.UserRole, idx)
                    list_widget.addItem(item)
                    list_widget.setItemWidget(item, item_widget)
                except Exception as widget_ex:
                    simple_item = QListWidgetItem(display_name)
                    simple_item.setData(Qt.ItemDataRole.UserRole, idx)
                    list_widget.addItem(simple_item)
                    if logger:
                        logger.warning(f"历史项自定义widget创建失败(idx={idx})，使用简单文本: {widget_ex}")
                logo_url = resolve_channel_logo(channel)
                if logo_url:
                    logo_cache = getattr(w, '_logo_cache_service', None)
                    if logo_cache:
                        cached = logo_cache.get_scaled(logo_url, 44, 32)
                        if cached:
                            logo_label.setPixmap(cached)
                        else:
                            logo_cache.fetch_async(logo_url)
            except Exception as e:
                if logger:
                    logger.warning(f"填充历史项失败(idx={idx}): {e}")
        empty_label = getattr(self.window, 'history_empty_label', None)
        if empty_label:
            if len(channels) == 0:
                empty_label.show()
            else:
                empty_label.hide()
        self._refresh_tab_counts()

    def on_favorite_item_clicked(self, item):
        if not self._service:
            return
        idx = item.data(Qt.ItemDataRole.UserRole)
        favorites = self._service.get_favorites()
        if isinstance(idx, int) and 0 <= idx < len(favorites):
            channel = favorites[idx]
            self._play_from_entry(channel)

    def on_history_item_clicked(self, item):
        if not self._service:
            return
        idx = item.data(Qt.ItemDataRole.UserRole)
        history = self._service.get_play_history()
        if isinstance(idx, int) and 0 <= idx < len(history):
            channel = history[idx]
            self._play_from_entry(channel)

    def _play_from_entry(self, channel: Dict[str, Any]):
        w = self.window
        url = channel.get('url', '')
        name = channel.get('name', '')
        if not url:
            return
        existing_ch = None
        for ch_list in (getattr(w, '_sub_channels', None) or [], getattr(w, '_local_channels', None) or []):
            for ch in ch_list:
                if ch.get('url', '') == url:
                    existing_ch = ch
                    break
            if existing_ch:
                break
        if existing_ch:
            w.current_channel = existing_ch
            w.update_channel_info_on_selection()
            w.play_channel(existing_ch)
        else:
            w.current_channel = channel
            if hasattr(w, 'channel_name'):
                w.channel_name.setText(name)
            w.play_channel(channel)

    def show_channel_list_context_menu(self, pos, list_widget, source):
        w = self.window
        tr = w.language_manager.tr
        item = list_widget.itemAt(pos)
        if not item:
            menu = QMenu(list_widget)
            menu.setStyleSheet(self._get_menu_style())
            menu.addAction(tr('ctx_add_channel', '添加频道'), lambda: self._add_channel_from_url(source))
            menu.addAction(tr('ctx_refresh_list', '刷新列表'), lambda: self._refresh_channel_list(source))
            if source == 'local':
                menu.addSeparator()
                clear_action = menu.addAction(tr('clear_local_list', '清空本地列表'))
                clear_action.triggered.connect(self._do_clear_local_channels)
            menu.exec(list_widget.mapToGlobal(pos))
            return

        idx = item.data(Qt.ItemDataRole.UserRole)
        if source == 'subscription':
            channels = getattr(w, '_sub_channels', None) or []
        else:
            channels = getattr(w, '_local_channels', None) or []

        if not isinstance(idx, int) or idx < 0 or idx >= len(channels):
            return

        # 本地列表支持多选：右键点在已选中的项上时，对整组选中项批量操作；
        # 点在未选中的项上时按常规只操作该项，避免选择状态与菜单动作不一致。
        selected_indices = []
        if source == 'local':
            selected_indices = self._selected_indices(list_widget)
            if idx not in selected_indices:
                list_widget.clearSelection()
                item.setSelected(True)
                selected_indices = [idx]

        channel = channels[idx]
        menu = QMenu(list_widget)
        menu.setStyleSheet(self._get_menu_style())

        if source == 'local' and len(selected_indices) > 1:
            batch_label = tr('delete_selected_channels', '删除选中的 {n} 个频道').replace(
                '{n}', str(len(selected_indices)))
            batch_action = menu.addAction(batch_label)
            batch_action.triggered.connect(
                lambda: self._do_delete_local_channels(selected_indices))
            menu.addSeparator()
            clear_action = menu.addAction(tr('clear_local_list', '清空本地列表'))
            clear_action.triggered.connect(self._do_clear_local_channels)
            menu.exec(list_widget.mapToGlobal(pos))
            return

        # 播放
        play_action = menu.addAction(tr('ctx_play_now', '播放'))
        play_action.triggered.connect(lambda: self._play_channel_from_list(channel))

        # 录制：不打算观看的频道也可以直接定时录制
        rec_ctrl = getattr(w, 'recording_ctrl', None)
        if rec_ctrl is not None:
            record_action = menu.addAction(tr('ctx_record_channel', '录制…'))
            record_action.triggered.connect(
                lambda _checked=False, ch=channel: rec_ctrl.schedule_channel(ch))

        menu.addSeparator()

        # 收藏
        is_fav = self.is_favorite(channel)
        if is_fav:
            fav_action = menu.addAction(tr('remove_from_favorites', '删除收藏'))
            fav_action.triggered.connect(lambda: self._do_remove_favorite(channel))
        else:
            fav_action = menu.addAction(tr('add_to_favorites', '加入收藏'))
            fav_action.triggered.connect(lambda: self._do_add_favorite(channel))

        # 订阅频道可以复制到本地
        if source == 'subscription':
            add_local_action = menu.addAction(tr('add_to_local', '添加到本地列表'))
            add_local_action.triggered.connect(lambda: self._do_add_to_local(channel))

        menu.addSeparator()

        # 复制
        copy_name_action = menu.addAction(tr('copy_channel_name', '复制频道名称'))
        copy_name_action.triggered.connect(lambda: self._copy_text(channel.get('name', '')))
        copy_url_action = menu.addAction(tr('copy_channel_url', '复制频道地址'))
        copy_url_action.triggered.connect(lambda: self._copy_text(channel.get('url', '')))

        menu.addSeparator()

        # 编辑频道信息
        edit_action = menu.addAction(tr('edit_channel_info', '编辑频道信息'))
        edit_action.triggered.connect(lambda: self._edit_channel_info(channel, idx, source, list_widget))

        # 移动到分组
        if source == 'local':
            move_action = menu.addAction(tr('move_to_group', '移动到分组'))
            move_action.triggered.connect(lambda: self._move_channel_to_group(channel, idx, list_widget))

        if source == 'local':
            menu.addSeparator()
            del_action = menu.addAction(tr('delete_channel', '删除频道'))
            del_action.triggered.connect(lambda: self._do_delete_local_channel(idx))
            clear_action = menu.addAction(tr('clear_local_list', '清空本地列表'))
            clear_action.triggered.connect(self._do_clear_local_channels)

        menu.exec(list_widget.mapToGlobal(pos))

    def _edit_channel_info(self, channel, idx, source, list_widget):
        w = self.window
        tr = w.language_manager.tr
        new_name, ok = QInputDialog.getText(
            w, tr('edit_channel_info', '编辑频道信息'),
            tr('channel_name', '频道名称:'), text=channel.get('name', ''))
        if not ok:
            return
        new_url, ok = QInputDialog.getText(
            w, tr('edit_channel_info', '编辑频道信息'),
            tr('channel_url', '频道地址:'), text=channel.get('url', ''))
        if not ok:
            return
        channel['name'] = new_name
        channel['url'] = new_url
        if source == 'subscription':
            scope = 'subscription'
        else:
            scope = 'local'
        store = w.channel_store
        if 0 <= idx < len(store.block(scope)):
            store.set_at(scope, idx, channel)
        rebuild = getattr(w, '_rebuild_channel_aggregation', None)
        if callable(rebuild):
            rebuild()
        logger.info(f"编辑频道: {new_name}")

    def _move_channel_to_group(self, channel, idx, list_widget):
        w = self.window
        tr = w.language_manager.tr
        channels = getattr(w, '_local_channels', None) or []
        groups = sorted(set(ch.get('group', '') for ch in channels if ch.get('group')))
        if not groups:
            return
        items = [tr('uncategorized', '未分类')] + groups
        choice, ok = QInputDialog.getItem(
            w, tr('move_to_group', '移动到分组'),
            tr('select_group', '选择分组:'), items, 0, False)
        if not ok:
            return
        if choice == items[0]:
            choice = ''
        channel['group'] = choice
        channel['_groups'] = [choice] if choice else []
        store = w.channel_store
        if 0 <= idx < len(store.block('local')):
            store.set_at('local', idx, channel)
        rebuild = getattr(w, '_rebuild_channel_aggregation', None)
        if callable(rebuild):
            rebuild()
        logger.info(f"移动频道到分组: {choice}")

    def show_favorites_context_menu(self, pos):
        w = self.window
        tr = w.language_manager.tr
        list_widget = getattr(w, 'fav_channel_list', None)
        if list_widget is None:
            return

        menu = QMenu(list_widget)
        menu.setStyleSheet(self._get_menu_style())

        item = list_widget.itemAt(pos)
        has_item = False
        if item:
            idx = item.data(Qt.ItemDataRole.UserRole)
            favorites = self._service.get_favorites() if self._service else []
            if isinstance(idx, int) and 0 <= idx < len(favorites):
                channel = favorites[idx]
                has_item = True

                # 播放
                play_action = menu.addAction(tr('ctx_play_now', '播放'))
                play_action.triggered.connect(lambda: self._play_channel_from_list(channel))

                menu.addSeparator()

                # 删除收藏
                del_action = menu.addAction(tr('remove_from_favorites', '删除收藏'))
                del_action.triggered.connect(lambda: self._do_remove_favorite(channel))

                menu.addSeparator()

                # 添加到本地列表
                add_local_action = menu.addAction(tr('add_to_local', '添加到本地列表'))
                add_local_action.triggered.connect(lambda: self._add_to_local_from_channel(channel))

                menu.addSeparator()

                # 复制
                copy_name_action = menu.addAction(tr('copy_channel_name', '复制频道名称'))
                copy_name_action.triggered.connect(lambda: self._copy_text(channel.get('name', '')))
                copy_url_action = menu.addAction(tr('copy_channel_url', '复制频道地址'))
                copy_url_action.triggered.connect(lambda: self._copy_text(channel.get('url', '')))

        if self._service and self._service.get_favorites():
            if has_item:
                menu.addSeparator()
            clear_action = menu.addAction(tr('clear_favorites', '清空收藏'))
            clear_action.triggered.connect(self._do_clear_favorites)

        if menu.actions():
            menu.exec(list_widget.mapToGlobal(pos))

    def show_history_context_menu(self, pos):
        w = self.window
        tr = w.language_manager.tr
        list_widget = getattr(w, 'history_channel_list', None)
        if list_widget is None:
            return

        menu = QMenu(list_widget)
        menu.setStyleSheet(self._get_menu_style())

        item = list_widget.itemAt(pos)
        has_item = False
        if item:
            idx = item.data(Qt.ItemDataRole.UserRole)
            history = self._service.get_play_history() if self._service else []
            if isinstance(idx, int) and 0 <= idx < len(history):
                channel = history[idx]
                has_item = True

                # 播放
                play_action = menu.addAction(tr('ctx_play_now', '播放'))
                play_action.triggered.connect(lambda: self._play_channel_from_list(channel))

                menu.addSeparator()

                # 删除单条历史
                del_action = menu.addAction(tr('remove_from_history', '删除此历史记录'))
                del_action.triggered.connect(lambda: self._do_remove_history(channel.get('url', '')))

                menu.addSeparator()

                # 加入收藏
                fav_action = menu.addAction(tr('add_to_favorites', '加入收藏'))
                fav_action.triggered.connect(lambda: self._add_to_favorites_from_channel(channel))
                # 添加到本地列表
                add_local_action = menu.addAction(tr('add_to_local', '添加到本地列表'))
                add_local_action.triggered.connect(lambda: self._add_to_local_from_channel(channel))

                menu.addSeparator()

                # 复制
                copy_name_action = menu.addAction(tr('copy_channel_name', '复制频道名称'))
                copy_name_action.triggered.connect(lambda: self._copy_text(channel.get('name', '')))
                copy_url_action = menu.addAction(tr('copy_channel_url', '复制频道地址'))
                copy_url_action.triggered.connect(lambda: self._copy_text(channel.get('url', '')))

        if self._service and self._service.get_play_history():
            if has_item:
                menu.addSeparator()
            clear_action = menu.addAction(tr('clear_history', '清空历史'))
            clear_action.triggered.connect(self._do_clear_history)

        if menu.actions():
            menu.exec(list_widget.mapToGlobal(pos))

    def _do_add_favorite(self, channel):
        if not self._service or not channel:
            return
        self._service.add_to_favorites(channel)
        tr = self.window.language_manager.tr
        self.window.status_bar_show_message(tr('added_to_favorites', '已添加到收藏夹'))
        self.populate_favorites_tab()

    def _do_remove_favorite(self, channel):
        if not self._service or not channel:
            return
        self._service.remove_from_favorites(channel)
        tr = self.window.language_manager.tr
        self.window.status_bar_show_message(tr('removed_from_favorites', '已从收藏夹移除'))
        self.populate_favorites_tab()

    def _do_add_to_local(self, channel):
        w = self.window
        import copy
        w._add_to_local_list(copy.deepcopy(channel))
        tr = w.language_manager.tr
        w.status_bar_show_message(tr('added_to_local', '已添加到本地列表'))

    def _do_remove_history(self, url):
        if not self._service or not url:
            return
        self._service.remove_from_history(url)
        self.populate_history_tab()
        tr = self.window.language_manager.tr
        self.window.status_bar_show_message(tr('history_removed', '历史记录已删除'))

    def _play_channel_from_list(self, channel):
        w = self.window
        if not channel:
            return
        w.current_channel = channel
        w.update_channel_info_on_selection()
        w.play_channel(channel)

    def _copy_text(self, text):
        if not text:
            return
        QApplication.clipboard().setText(text)
        tr = self.window.language_manager.tr
        self.window.status_bar_show_message(tr('copied_to_clipboard', '已复制到剪贴板'))

    @staticmethod
    def _selected_indices(list_widget) -> List[int]:
        """读取列表控件当前选中的所有业务索引（UserRole）。"""
        try:
            items = list_widget.selectedItems()
        except Exception:
            return []
        indices = []
        for item in items or []:
            value = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(value, int) and value >= 0:
                indices.append(value)
        return sorted(set(indices))

    def _do_delete_local_channel(self, idx):
        self._do_delete_local_channels([idx])

    def _do_delete_local_channels(self, indices):
        """从本地列表删除一条或多条频道，并写回聚合数据与本地 m3u。

        默认只移除列表条目；确认框勾选「同时删除本地文件」时，
        连带删除白名单目录内的对应媒体文件，越界文件跳过。
        """
        w = self.window
        store = w.channel_store
        channels = store.local_channels
        valid = sorted(
            {i for i in indices if isinstance(i, int) and 0 <= i < len(channels)},
            reverse=True,
        )
        if not valid:
            return
        tr = w.language_manager.tr
        removed = [channels[i] for i in valid]
        file_candidates = [ch for ch in removed if _is_local_media_entry(ch)]
        if len(valid) > 1:
            question = tr('confirm_delete_channels', '确定删除选中的 {n} 个频道？').replace(
                '{n}', str(len(valid)))
        else:
            name = channels[valid[0]].get('name', '')
            question = tr('confirm_delete_channel', '确定删除频道') + f' "{name}"?'
        question += (
            f"\n\n将删除 {len(valid)} 个列表条目；"
            f"勾选「同时删除本地文件」后最多删除 {len(file_candidates)} 个位于应用管理目录的文件。"
        )
        if file_candidates:
            question += "\n删除列表条目可用 Ctrl+Z 撤销；同时删除的本地文件无法恢复。"
        else:
            question += "\n删除后可用 Ctrl+Z 撤销。"

        box = QMessageBox(w)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr('confirm_delete', '确认删除'))
        box.setText(question)
        checkbox = QCheckBox(tr('delete_local_files', '同时删除本地文件'))
        checkbox.setChecked(False)
        box.setCheckBox(checkbox)
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        delete_files = checkbox.isChecked()

        files_deleted = 0
        if delete_files:
            for ch in file_candidates:
                if _delete_local_media_file(ch.get('url', '')):
                    files_deleted += 1

        for i in valid:
            store.remove_at('local', i)
        # 删除频道时清掉该 URL 的按频道播放设置，避免以后重新添加同地址频道时继承旧偏好
        ctrl = getattr(w, 'playback_settings_ctrl', None)
        if ctrl is not None:
            for ch in removed:
                ctrl.clear_settings_for_url(ch.get('url', ''))
        self._after_local_channels_changed()
        # 只撤销列表条目；确实可能删除了本地文件时不登记撤销
        if not (delete_files and file_candidates):
            self._register_remove_undo(valid, removed)

        file_hint = ''
        if delete_files:
            skipped = len(file_candidates) - files_deleted
            file_hint = f"，同时删除 {files_deleted} 个本地文件"
            if skipped > 0:
                file_hint += f"，跳过 {skipped} 个（不在应用管理目录）"
        if len(removed) > 1:
            w.status_bar_show_message(
                tr('channels_deleted', '频道已删除') + f': {len(removed)}{file_hint}')
        else:
            w.status_bar_show_message(
                tr('channel_deleted', '频道已删除') + f": {removed[0].get('name', '')}{file_hint}")

    def _do_clear_local_channels(self):
        """清空本地列表全部条目（不可恢复，需确认）。"""
        w = self.window
        store = w.channel_store
        channels = store.local_channels
        if not channels:
            return
        tr = w.language_manager.tr
        file_candidates = [ch for ch in channels if _is_local_media_entry(ch)]
        question = (
            tr('confirm_clear_local_list', '确定清空本地列表中的所有频道？此操作不可恢复。')
            + f"\n\n将清空 {len(channels)} 个列表条目；"
            + f"勾选「同时删除本地文件」后最多删除 {len(file_candidates)} 个位于应用管理目录的文件。"
        )

        box = QMessageBox(w)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr('confirm_clear', '确认清空'))
        box.setText(question)
        checkbox = QCheckBox(tr('delete_local_files', '同时删除本地文件'))
        checkbox.setChecked(False)
        box.setCheckBox(checkbox)
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return

        delete_files = checkbox.isChecked()
        files_deleted = 0
        if delete_files:
            for ch in file_candidates:
                if _delete_local_media_file(ch.get('url', '')):
                    files_deleted += 1

        removed = list(channels)
        store.clear('local')
        ctrl = getattr(w, 'playback_settings_ctrl', None)
        if ctrl is not None:
            for ch in removed:
                ctrl.clear_settings_for_url(ch.get('url', ''))
        self._after_local_channels_changed()

        file_hint = ''
        if delete_files:
            skipped = len(file_candidates) - files_deleted
            file_hint = f"，同时删除 {files_deleted} 个本地文件"
            if skipped > 0:
                file_hint += f"，跳过 {skipped} 个（不在应用管理目录）"
        w.status_bar_show_message(
            tr('local_list_cleared', '本地列表已清空') + f': {len(removed)}{file_hint}')

    def _register_remove_undo(self, indices, removed):
        """把已完成的本地删除登记到撤销栈，Ctrl+Z 可恢复列表条目。"""
        stack = getattr(self.window, 'undo_stack', None)
        if stack is None or not hasattr(stack, 'push_applied'):
            return
        try:
            from services.undo_stack import RemoveLocalChannelsCommand
            command = RemoveLocalChannelsCommand(
                self.window,
                list(zip(indices, removed)),
                on_changed=self._after_local_channels_changed,
            )
            stack.push_applied(command)
        except Exception as e:
            logger.debug(f"登记删除撤销失败: {e}")

    def _after_local_channels_changed(self):
        """本地列表变更后统一刷新聚合表、分组、列表与本地 m3u。"""
        w = self.window
        w._local_channels_dirty = True
        rebuild = getattr(w, '_rebuild_channel_aggregation', None)
        if callable(rebuild):
            rebuild()
        update_groups = getattr(w, '_update_groups_for', None)
        if callable(update_groups):
            update_groups('local')
        populate = getattr(w, '_populate_channel_list_for', None)
        local_list = getattr(w, 'local_channel_list', None)
        combo = getattr(w, 'local_group_combo', None)
        if callable(populate) and local_list is not None and combo is not None:
            populate(local_list, getattr(w, '_local_channels', None) or [],
                     combo.currentText())
        self._persist_local_playlist()

    def _persist_local_playlist(self):
        """把本地列表写回当前打开的本地播放列表文件，保证重启后不会复活已删条目。

        本地列表可能来自本地 m3u/m3u8、.txt 或远端 http(s) 列表：
        - http(s) 来源是远端列表，写回会误落到本地路径，直接跳过；
        - .txt 只有 name,url 两列，用 _save_as_txt 写回；
        - .m3u/.m3u8 写回完整 EXTINF（含头部 EPG 等属性）。
        """
        w = self.window
        path = getattr(w, '_local_playlist_path', '') or ''
        if not isinstance(path, str) or not path:
            return
        lower = path.lower()
        if lower.startswith(('http://', 'https://')):
            self._log_remote_playlist_skip(path)
            return
        if not lower.endswith(('.m3u', '.m3u8', '.txt')):
            return
        settings_ops = getattr(w, 'settings_ops', None)
        channels = list(getattr(w, '_local_channels', None) or [])
        absolute_path = os.path.abspath(path)
        try:
            if lower.endswith('.txt'):
                save_as_txt = getattr(settings_ops, '_save_as_txt', None)
                if not callable(save_as_txt):
                    return
                save_as_txt(channels, absolute_path)
            else:
                save_as_m3u = getattr(settings_ops, '_save_as_m3u', None)
                if not callable(save_as_m3u):
                    return
                model = getattr(w, 'channel_model', None)
                header_attrs = getattr(model, '_last_header_attrs', None) or {}
                save_as_m3u(channels, absolute_path, header_attrs=header_attrs)
            logger.info(f"本地列表已写回: {absolute_path}")
        except Exception as e:
            logger.warning(f"写回本地列表失败: {e}")

    def _log_remote_playlist_skip(self, path: str):
        """远端列表无法写回本地文件，同一地址只提示一次，避免重复刷日志。"""
        logged = getattr(self, '_remote_playlist_skip_logged', None)
        if logged is None:
            logged = set()
            self._remote_playlist_skip_logged = logged
        if path in logged:
            return
        logged.add(path)
        logger.info(f"本地列表来自远端地址，跳过文件写回（重启后重新拉取远端列表）: {path}")

    def _do_clear_history(self):
        if not self._service:
            return
        tr = self.window.language_manager.tr
        if QMessageBox.question(self.window, tr('confirm_clear', '确认清空'),
                tr('confirm_clear_history', '确定清空所有播放历史？此操作不可撤销。'),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._service.clear_play_history()
        self.populate_history_tab()
        self.window.status_bar_show_message(tr('history_cleared', '历史已清空'))

    def _do_clear_favorites(self):
        if not self._service:
            return
        tr = self.window.language_manager.tr
        if QMessageBox.question(self.window, tr('confirm_clear', '确认清空'),
                tr('confirm_clear_favorites', '确定清空所有收藏？此操作不可撤销。'),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._service.clear_favorites()
        self.populate_favorites_tab()
        self.window.status_bar_show_message(tr('favorites_cleared', '收藏已清空'))

    def _add_channel_from_url(self, source):
        """从URL添加频道到本地列表"""
        tr = self.window.language_manager.tr
        url, ok = QInputDialog.getText(self.window, tr('add_channel', '添加频道'),
            tr('enter_channel_url', '请输入频道URL:'))
        if ok and url.strip():
            ch = {'name': url.strip().split('/')[-1] or url.strip(), 'url': url.strip(),
                  'group': tr('uncategorized', '未分类'), 'valid': None, 'source': ''}
            self.window.channel_store.append('local', ch)
            self.window._local_channels_dirty = True
            self.window._update_groups_for('local')
            self.window._populate_channel_list_for(
                self.window.local_channel_list, self.window._local_channels,
                self.window.local_group_combo.currentText())
            self.window.status_bar_show_message(tr('channel_added', '频道已添加'))

    def _refresh_channel_list(self, source):
        """刷新频道列表"""
        if source == 'subscription':
            self.window._populate_channel_list_for(
                self.window.sub_channel_list, self.window._sub_channels,
                self.window.sub_group_combo.currentText())
        else:
            self.window._populate_channel_list_for(
                self.window.local_channel_list, self.window._local_channels,
                self.window.local_group_combo.currentText())

    def _add_to_favorites_from_channel(self, channel):
        """从频道信息加入收藏"""
        if self._service:
            self._service.add_to_favorites(channel)
            self.populate_favorites_tab()
            tr = self.window.language_manager.tr
            self.window.status_bar_show_message(tr('added_to_favorites', '已加入收藏'))

    def _add_to_local_from_channel(self, channel):
        """从频道信息添加到本地列表"""
        ch = {**channel, 'source': ''}
        self.window.channel_store.append('local', ch)
        self.window._local_channels_dirty = True
        self.window._update_groups_for('local')
        self.window._populate_channel_list_for(
            self.window.local_channel_list, self.window._local_channels,
            self.window.local_group_combo.currentText())
        tr = self.window.language_manager.tr
        self.window.status_bar_show_message(tr('added_to_local', '已添加到本地列表'))

    def _get_menu_style(self):
        from ui.styles import AppStyles
        c = AppStyles._get_colors()
        r = AppStyles._get_style_border_radius()
        return f"""
            QMenu {{
                background-color: {c.get('base', '#1e1e1e')};
                color: {c.get('window_text', '#ffffff')};
                border: 1px solid {c.get('border', '#444444')};
                border-radius: {r}px;
                padding: 4px 0px;
            }}
            QMenu::item {{
                padding: 6px 24px;
                border-radius: {r}px;
                margin: 1px 4px;
            }}
            QMenu::item:selected {{
                background-color: {c.get('accent', '#4a9eff')};
                color: {c.get('highlighted_text', '#ffffff')};
            }}
            QMenu::separator {{
                height: 1px;
                background-color: {c.get('mid', '#333333')};
                margin: 4px 8px;
            }}
        """
