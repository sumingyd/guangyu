"""频道浏览域：频道数据、列表渲染、导入与台标缩略图。

原先由 ChannelMixin / FileOpsMixin / ThumbnailMixin 三个类分摊，但它们共用
_sub_channels / _local_channels / _local_channels_dirty 与两个频道列表控件，
文件导入要调频道的填充/分组/选中，台标回调又要回写列表行。合并后
"一份频道数据 + 同一套列表控件"由同一个协作对象持有。
"""

import copy
import os
import time

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QListWidget, QMenu, QMessageBox,
)

from core.application_state import app_state
from core.log_manager import global_logger as logger
from utils.general_utils import qt_object_alive
from utils.thread_safety import safe_single_shot

from .context_mixin import PlayerContextMixin



class ChannelBrowserMixin(PlayerContextMixin):
    """频道浏览：频道数据/列表渲染/导入/台标缩略图。"""

    # ---- 本域持有的频道来源标志、列表控件、分组下拉与台标加载队列 ----
    CHANNEL_CLICK_DELAY_MS = 300
    _local_channels_dirty = False
    sub_channel_list = None
    local_channel_list = None
    fav_channel_list = None
    fav_empty_label = None
    history_channel_list = None
    history_empty_label = None
    sub_group_combo = None
    local_group_combo = None
    channel_list = None
    group_combo = None
    _icon_load_set = None
    _icon_load_queue = None
    _icon_load_timer = None
    _thumbnail_service = None

    # ---------------------------------------------------------------
    # 频道双来源块、列表填充、搜索、分组与选中
    # ---------------------------------------------------------------

    """从 IPTVPlayer 提取的频道列表/选择/搜索/分组职责"""

    @property
    def channel_store(self):
        """频道状态唯一存储（两个来源块 + 聚合表）。"""
        return app_state.channels_store

    @property
    def _local_channels(self):
        """本地来源块的只读视图；写入请走 channel_store。"""
        return self.channel_store.local_channels

    @_local_channels.setter
    def _local_channels(self, value):
        self.channel_store.replace('local', value or [])

    @property
    def _sub_channels(self):
        """订阅来源块的只读视图；写入请走 channel_store。"""
        return self.channel_store.subscription_channels

    @_sub_channels.setter
    def _sub_channels(self, value):
        self.channel_store.replace('subscription', value or [])

    def update_channel_groups(self):
        self.subscription_ctrl.update_channel_groups()

    def populate_channel_list(self, source='subscription', force=False, restore_pending=True):
        if source == 'auto':
            if not hasattr(self, 'playlist_tab'):
                source = 'subscription'
            else:
                source = 'subscription' if self.playlist_tab.currentIndex() == 0 else 'local'

        current_time = time.time()
        if not hasattr(self, '_last_populate_times'):
            self._last_populate_times = {}
        last_time = self._last_populate_times.get(source, 0)

        # 页签各自渲染自己的来源块：订阅页只读 _sub_channels，本地页只读 _local_channels
        channels = self._sub_channels if source == 'subscription' else self._local_channels
        signature = (len(channels or []), id(channels))
        last_signature = getattr(self, '_last_populate_signatures', {}).get(source)
        if not force and signature == last_signature and current_time - last_time < 0.5:
            logger.debug(f"populate_channel_list: 跳过重复调用（source={source}，距上次{current_time - last_time:.2f}秒）")
            return
        if not hasattr(self, '_last_populate_signatures'):
            self._last_populate_signatures = {}
        self._last_populate_signatures[source] = signature
        self._last_populate_times[source] = current_time

        if source == 'subscription':
            self._update_groups_for('subscription')
            self._populate_channel_list_for(self.sub_channel_list, self._sub_channels,
                                            self.sub_group_combo.currentText())
        else:
            self._update_groups_for('local')
            self._populate_channel_list_for(self.local_channel_list, self._local_channels,
                                            self.local_group_combo.currentText())

        pending = getattr(self, '_pending_last_channel', None)
        if pending and restore_pending:
            self._restore_pending_channel(source)

        if hasattr(self, '_update_playlist_tab_counts'):
            self._update_playlist_tab_counts()
        sync_tip = getattr(self, '_sync_playlist_empty_tip', None)
        if callable(sync_tip):
            sync_tip()

    def _rebuild_channel_aggregation(self):
        """重建聚合表：本地块在前、订阅块在后，按归一化播放地址去重。

        聚合表由 channel_store 派生，供播放、EPG 过滤、搜索、服务端与续播使用；
        页签仍按各自的来源块渲染。
        """
        aggregated = self.channel_store.rebuild()
        self._sync_channel_model(aggregated)
        if hasattr(self, '_update_playlist_tab_counts'):
            self._update_playlist_tab_counts()
        return aggregated

    def _sync_channel_model(self, channels):
        """让频道模型与聚合表保持一致，扫描/服务端/页签读到同一份数据。"""
        model = getattr(self, 'channel_model', None)
        if model is None:
            return
        model.reload(channels)

    def _apply_local_block(self, channels, file_path, header_attrs=None,
                           silent=False, record=True):
        """替换本地来源块并重建聚合表。

        silent=True 用于启动自动打开：只准备数据，不切页签、不选频道、不自动播放。
        """
        new_channels = []
        for ch in channels or []:
            item = dict(ch)
            item['source'] = ''
            new_channels.append(item)
        # 本地文件内部也按播放地址去重，避免页签出现同地址重复项
        from services.channel_dedup_service import ChannelDedupService
        new_channels = ChannelDedupService().deduplicate(new_channels)
        self.channel_store.replace('local', new_channels)
        self._local_channels_dirty = True
        self._local_playlist_path = file_path or ''
        model = getattr(self, 'channel_model', None)
        if model is not None and header_attrs is not None:
            model._last_header_attrs = header_attrs
        self._rebuild_channel_aggregation()
        # 启动自动打开只准备数据：不触发上次频道恢复（不自动播放、不选频道）
        self.populate_channel_list(source='local', force=True, restore_pending=not silent)
        if record:
            try:
                self.config.save_last_playlist(file_path, len(new_channels))
            except Exception as e:
                logger.debug(f"记录上次播放列表失败: {e}")
        return new_channels

    def _restore_pending_channel(self, populated_source):
        """恢复上次播放频道；频道在哪一页签就切到哪一页签。

        优先在当前刚填充的列表里查找，找不到再查另一页签，
        避免"订阅为空、频道属于本地"时永远无法恢复或停在空订阅页。
        """
        pending = getattr(self, '_pending_last_channel', None)
        if not pending:
            return

        candidates = [
            ('subscription', self.sub_channel_list, self._sub_channels),
            ('local', self.local_channel_list, self._local_channels),
        ]
        if populated_source != 'subscription':
            candidates.reverse()

        for source, target_list, channels in candidates:
            if not channels:
                continue
            target_idx = self._find_channel_index(channels, pending)
            if target_idx < 0:
                continue
            self._pending_last_channel = None
            tab_index = 0 if source == 'subscription' else 1
            tab = getattr(self, 'playlist_tab', None)
            if tab is not None and tab.currentIndex() != tab_index:
                # 走统一切页入口，保证 active_channel_list 与页签一致
                switch = getattr(self, '_switch_playlist_tab', None)
                if switch is not None:
                    switch(tab_index)
                else:
                    tab.setCurrentIndex(tab_index)
            safe_single_shot(
                100, self,
                lambda idx=target_idx, sl=target_list: self.select_channel_by_index(idx, source_list=sl)
            )
            return

        # 只有两个来源块都已加载且有数据时才判断「配置过期」；
        # 另一来源还没填充时保留 pending，等它加载完继续尝试，避免启动竞态丢失恢复。
        if getattr(self, '_sub_channels', None) and getattr(self, '_local_channels', None):
            self._pending_last_channel = None

    @staticmethod
    def _find_channel_index(channels, pending):
        """按 URL → 下标 → 名称的顺序在给定频道列表中定位待恢复频道。"""
        last_url = pending.get('url', '')
        last_name = pending.get('name', '')
        last_idx = pending.get('index', -1)
        if last_url:
            for i, ch in enumerate(channels):
                if ch.get('url', '') == last_url:
                    return i
        if isinstance(last_idx, int) and 0 <= last_idx < len(channels):
            return last_idx
        if last_name:
            for i, ch in enumerate(channels):
                if ch.get('name', '') == last_name:
                    return i
        return -1

    def _update_groups_for(self, source):
        channels = self._sub_channels if source == 'subscription' else self._local_channels
        combo = self.sub_group_combo if source == 'subscription' else self.local_group_combo
        groups_attr = '_sub_groups' if source == 'subscription' else '_local_groups'

        tr = self.language_manager.tr
        all_channels_text = tr("all_channels", "All Channels")

        groups = []
        seen = set()
        for channel in channels or []:
            for g in channel.get('_groups', [channel.get('group', '') or tr('uncategorized', '未分类')]):
                if g and g not in seen:
                    groups.append(g)
                    seen.add(g)

        new_groups = [all_channels_text] + groups
        old_groups = getattr(self, groups_attr, [])

        if new_groups == old_groups:
            return

        setattr(self, groups_attr, new_groups)

        current_text = combo.currentText() if combo.currentText() else all_channels_text
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(new_groups)
        if current_text in new_groups:
            combo.setCurrentText(current_text)
        elif new_groups:
            combo.setCurrentIndex(0)
        combo.blockSignals(False)

    def _on_sub_search_changed(self, text):
        self._apply_channel_search(self.sub_channel_list, self._sub_channels, text)

    def _on_local_search_changed(self, text):
        self._apply_channel_search(self.local_channel_list, self._local_channels, text)

    def _apply_channel_search(self, list_widget, channels, search_text):
        search_text = search_text.strip().lower()
        if not search_text:
            for i in range(list_widget.count()):
                item = list_widget.item(i)
                if item:
                    item.setHidden(False)
            # 清空搜索回到完整列表时，滚动位置应回到顶部，而不是停在搜索结果处
            list_widget.scrollToTop()
            # 可见行集合变化（隐藏行恢复），按新视口补行控件与台标
            self.channel_ctrl.decorate_visible_rows(list_widget)
            self._load_visible_icons(list_widget, channels)
            return
        for i in range(list_widget.count()):
            item = list_widget.item(i)
            if not item:
                continue
            idx = item.data(Qt.ItemDataRole.UserRole)
            if idx is None or idx >= len(channels):
                item.setHidden(True)
                continue
            channel = channels[idx]
            name = channel.get('name', '').lower()
            url = channel.get('url', '').lower()
            group = channel.get('group', '').lower()
            match = search_text in name or search_text in url or search_text in group
            item.setHidden(not match)

        # 过滤后可见行整体换了一批，按新视口补行控件与台标，否则命中行只有裸文本
        self.channel_ctrl.decorate_visible_rows(list_widget)
        self._load_visible_icons(list_widget, channels)

    def _populate_channel_list_for(self, list_widget, channels, selected_group=''):
        self.channel_ctrl.populate_channel_list_for(list_widget, channels, selected_group)

    def _load_visible_icons(self, list_widget, channels):
        self.channel_ctrl.load_visible_icons(list_widget, channels)

    def _process_icon_load_batch(self):
        if not hasattr(self, '_icon_load_queue') or not self._icon_load_queue:
            if hasattr(self, '_icon_load_timer'):
                self._icon_load_timer.stop()
            return

        batch_size = 3
        for _ in range(batch_size):
            if not self._icon_load_queue:
                if hasattr(self, '_icon_load_set'):
                    self._icon_load_set.clear()
                break
            task = self._icon_load_queue.popleft()
            try:
                kind = task[0]
                if kind == 'grid_thumb':
                    _, item, thumb_path, _ = task
                    px = QPixmap(thumb_path)
                    if not px.isNull():
                        scaled = px.scaled(210, 118, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                        item.setIcon(QIcon(scaled))
                elif kind == 'grid_logo':
                    _, item, _, cached = task
                    if cached and not cached.isNull():
                        scaled = cached.scaled(160, 90, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                        item.setIcon(QIcon(scaled))
                elif kind == 'list_logo':
                    _, item, logo_label, cached = task
                    if cached and not cached.isNull() and logo_label:
                        scaled = self._logo_cache_service.scale_logo_pixmap_to_fit(
                            cached,
                            logo_label.width() if logo_label.width() > 0 else 48,
                            logo_label.height() if logo_label.height() > 0 else 34
                        )
                        logo_label.setPixmap(scaled)
            except RuntimeError:
                pass

        if not self._icon_load_queue:
            self._icon_load_timer.stop()

    def _on_channel_list_scrolled(self, value):
        sender = self.sender()
        if sender is self.local_channel_list:
            list_widget = self.local_channel_list
            channels = self._local_channels
        else:
            list_widget = self.sub_channel_list
            channels = self._sub_channels
        # 滚动到的新行先补上控件，再加载可见台标
        self.channel_ctrl.decorate_visible_rows(list_widget)
        self._load_visible_icons(list_widget, channels)

    def _capture_visible_thumbnails(self, tab='sub'):
        list_widget = self.sub_channel_list if tab == 'sub' else self.local_channel_list
        channels = self._sub_channels if tab == 'sub' else self._local_channels
        if list_widget.viewMode() != QListWidget.ViewMode.IconMode:
            return
        if not hasattr(self, '_thumbnail_service'):
            return

        viewport_rect = list_widget.viewport().rect()
        top_index = list_widget.indexAt(viewport_rect.topLeft())
        bottom_index = list_widget.indexAt(viewport_rect.bottomLeft())

        first_visible = top_index.row() if top_index.isValid() else 0
        last_visible = bottom_index.row() if bottom_index.isValid() else list_widget.count() - 1

        need_capture = []
        for i in range(first_visible, last_visible + 1):
            item = list_widget.item(i)
            if not item:
                continue
            channel_idx = item.data(Qt.ItemDataRole.UserRole)
            if channel_idx is None or channel_idx >= len(channels or []):
                continue
            channel = channels[channel_idx]
            ch_url = channel.get('url', '')
            if ch_url:
                need_capture.append(channel)

        if need_capture:
            self._thumbnail_service.capture_channels(need_capture, force=True)

    def on_group_changed(self, group_name):
        self.channel_ctrl.on_group_changed(group_name)

    def select_channel(self, item, source_list=None):
        try:
            idx = item.data(Qt.ItemDataRole.UserRole)

            if source_list is not None:
                channel_list = source_list
            else:
                sender = self.sender()
                channel_list = sender if sender else self.sub_channel_list

            if channel_list is self.local_channel_list:
                channels = self._local_channels
            else:
                channels = self._sub_channels

            old_channel = self.current_channel

            if isinstance(idx, int) and 0 <= idx < len(channels or []):
                self.current_channel = channels[idx]
            else:
                index = self.channel_list.row(item)
                if 0 <= index < len(channels or []):
                    self.current_channel = channels[index]
                else:
                    logger.warning(f"select_channel: 无效的索引 idx={idx}, row={index}, channels长度={len(channels or [])}")
                    return

            logger.info(f"select_channel: 选中频道 {self.current_channel.get('name', '?')}")

            if old_channel and old_channel is not self.current_channel:
                self._previous_channel = dict(old_channel)

            try:
                ch_name = self.current_channel.get('name', '')
                ch_url = self.current_channel.get('url', '') or ''
                ch_idx = idx if isinstance(idx, int) and 0 <= idx < len(channels or []) else self.channel_list.row(item)
                is_local = channel_list is self.local_channel_list
                ch_file = getattr(self, '_local_playlist_path', '') if is_local else getattr(self, '_subscription_url', '')
                # 与 event_handler 关闭时保存保持一致：url 作为恢复时的首要匹配键
                self.config.set_value('Player', 'last_channel_url', ch_url)
                self.config.save_last_channel(ch_file, ch_name, ch_idx)
            except Exception:
                pass

            if self.play_state.is_catchup_or_timeshift:
                self.playback_ctrl._exit_catchup_mode()

            self.update_channel_info_on_selection()
            if not self._is_local_file():
                self.populate_epg_list()
            self.play_channel(self.current_channel)
        except Exception as e:
            logger.error(f"select_channel: 选择频道失败: {e}", exc_info=True)

    def _on_channel_single_click(self, item):
        # Ctrl/Shift 点击用于多选，不能触发延迟播放；否则批量选择会被打断
        modifiers = QApplication.keyboardModifiers()
        if modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            self._click_timer.stop()
            self._pending_click_item = None
            self._pending_click_source = None
            return
        self._pending_click_item = item
        self._pending_click_source = self.sender()
        self._click_timer.start(self.CHANNEL_CLICK_DELAY_MS)

    def _on_sub_channel_context_menu(self, pos):
        self.favorites_ctrl.show_channel_list_context_menu(pos, self.sub_channel_list, 'subscription')

    def _on_local_channel_context_menu(self, pos):
        self.favorites_ctrl.show_channel_list_context_menu(pos, self.local_channel_list, 'local')

    def _deferred_single_click(self):
        if self._pending_click_item:
            self.select_channel(self._pending_click_item, source_list=self._pending_click_source)

    def _on_channel_double_clicked(self, item):
        self._click_timer.stop()
        if not item:
            return
        idx = item.data(Qt.ItemDataRole.UserRole)
        sender = self.sender()
        if sender is self.local_channel_list:
            channels = self._local_channels
        else:
            channels = self._sub_channels
        if isinstance(idx, int) and 0 <= idx < len(channels or []):
            channel = channels[idx]
        else:
            return
        if hasattr(self, 'multi_screen_ctrl') and self.multi_screen_ctrl.is_active:
            self.multi_screen_ctrl.play_in_empty_cell(channel)
        else:
            self.select_channel(item, source_list=sender)

    def _get_display_channel_name(self, channel):
        from utils.general_utils import get_display_channel_name
        return get_display_channel_name(channel, self.language_manager)

    def update_channel_info_on_selection(self):
        self.channel_ctrl.update_channel_info_on_selection()

    def _load_last_channel(self):
        try:
            # 启动自动续播关闭时不恢复上次频道，避免启动即自动播放
            if not self._is_auto_resume_on_start():
                return
            last = self.config.load_last_channel()
            # url 是恢复时的首要匹配键；旧配置没有该字段时保持原有名字/下标恢复
            last_url = self.config.get_value('Player', 'last_channel_url', '')
            if not isinstance(last_url, str):
                last_url = ''
            if last_url:
                last['url'] = last_url
            if last.get('url') or (last.get('name') and last.get('index', -1) >= 0):
                self._pending_last_channel = last
        except Exception as e:
            logger.debug(f"加载最后频道失败: {e}")

    def _is_auto_resume_on_start(self) -> bool:
        """启动自动续播开关（与安卓端同名设置一致）。

        默认打开：配置里没有该键（新装/升级用户）按打开处理，
        用户显式关过才会读到 False。
        """
        try:
            settings = self.config.load_playback_settings()
            if isinstance(settings, dict):
                return bool(settings.get('auto_resume_last_channel', True))
        except Exception as e:
            logger.debug(f"读取启动自动续播设置失败: {e}")
        return True

    def select_channel_by_index(self, idx, source_list=None):
        target_list = source_list if source_list is not None else getattr(self, 'channel_list', None)
        if not target_list or idx < 0:
            return
        for i in range(target_list.count()):
            item = target_list.item(i)
            if item is None:
                continue
            if item.data(Qt.ItemDataRole.UserRole) == idx:
                target_list.setCurrentItem(item)
                self.select_channel(item, source_list=target_list)
                return

    def switch_to_previous_channel(self):
        if not hasattr(self, '_previous_channel') or not self._previous_channel:
            return
        prev = self._previous_channel
        # 以当前激活页签为准：收藏/历史页签不会更新 self.channel_list，
        # 继续用它会把聚合索引套到隐藏列表上，甚至播到别的频道。
        active = getattr(self, 'active_channel_list', None) or getattr(self, 'channel_list', None)
        if active is None:
            return
        prev_url = prev.get('url', '')

        fav_list = getattr(self, 'fav_channel_list', None)
        history_list = getattr(self, 'history_channel_list', None)
        if active is fav_list or active is history_list:
            service = getattr(getattr(self, 'favorites_ctrl', None), '_service', None)
            if service is None:
                return
            channels = service.get_favorites() if active is fav_list else service.get_play_history()
            target = None
            for i in range(active.count()):
                item = active.item(i)
                if item is None:
                    continue
                idx = item.data(Qt.ItemDataRole.UserRole)
                if isinstance(idx, int) and 0 <= idx < len(channels or []):
                    if channels[idx].get('url') == prev_url:
                        target = item
                        break
            if target is None:
                return
            old_channel = getattr(self, 'current_channel', None)
            self._previous_channel = None
            active.setCurrentItem(target)
            if active is fav_list:
                self.favorites_ctrl.on_favorite_item_clicked(target)
            else:
                self.favorites_ctrl.on_history_item_clicked(target)
            if old_channel and old_channel.get('url', '') != prev_url:
                self._previous_channel = dict(old_channel)
            return

        channels = self._local_channels if active is getattr(self, 'local_channel_list', None) else self._sub_channels
        target = None
        for i in range(active.count()):
            item = active.item(i)
            if item is None:
                continue
            idx = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(idx, int) and 0 <= idx < len(channels or []):
                if channels[idx].get('url') == prev_url:
                    target = item
                    break
        if target is None:
            return
        self._previous_channel = None
        active.setCurrentItem(target)
        self.select_channel(target, source_list=active)

    def _set_channel_view_mode(self, mode, tab='sub'):
        if mode not in ('list', 'grid', 'detail'):
            return
        self._apply_channel_view_mode_ui(mode, tab)
        self._save_channel_view_mode(tab, mode)

        source = 'subscription' if tab == 'sub' else 'local'
        # 视图模式变化必须真正重建：仅切模式不会改变数据签名，走防抖会被跳过
        self.populate_channel_list(source, force=True)

        if mode == 'grid':
            safe_single_shot(200, self, lambda: self._capture_visible_thumbnails(tab))

    def _apply_channel_view_mode_ui(self, mode, tab):
        """只应用视图模式的控件状态，不重建列表（启动恢复时数据还没加载）"""
        list_widget = self.sub_channel_list if tab == 'sub' else self.local_channel_list
        list_btn = getattr(self, f'{tab}_view_list_btn', None)
        grid_btn = getattr(self, f'{tab}_view_grid_btn', None)
        detail_btn = getattr(self, f'{tab}_view_detail_btn', None)

        # 详情视图复用列表模式，只把每行换成「台标 + 名称/节目」两行控件
        list_widget._channel_view_detail = (mode == 'detail')
        if list_btn:
            list_btn.setChecked(mode == 'list')
        if grid_btn:
            grid_btn.setChecked(mode == 'grid')
        if detail_btn:
            detail_btn.setChecked(mode == 'detail')

        if mode == 'list':
            list_widget.setViewMode(QListWidget.ViewMode.ListMode)
            list_widget.setGridSize(QSize())
            list_widget.setIconSize(QSize())
            list_widget.setSpacing(2)
            list_widget.setWrapping(False)
            list_widget.setWordWrap(False)
            if hasattr(self, '_thumbnail_service'):
                self._thumbnail_service.stop()
        elif mode == 'detail':
            list_widget.setViewMode(QListWidget.ViewMode.ListMode)
            list_widget.setGridSize(QSize())
            list_widget.setIconSize(QSize())
            list_widget.setSpacing(2)
            list_widget.setWrapping(False)
            list_widget.setWordWrap(False)
            if hasattr(self, '_thumbnail_service'):
                self._thumbnail_service.stop()
        elif mode == 'grid':
            from ui.typography import layout_factor
            scale = layout_factor()
            list_widget.setViewMode(QListWidget.ViewMode.IconMode)
            list_widget.setGridSize(QSize(int(round(230 * scale)), int(round(160 * scale))))
            list_widget.setIconSize(QSize(int(round(210 * scale)), int(round(110 * scale))))
            list_widget.setSpacing(4)
            list_widget.setWrapping(True)
            list_widget.setResizeMode(QListWidget.ResizeMode.Adjust)
            list_widget.setWordWrap(True)
            list_widget.verticalScrollBar().setSingleStep(30)

    def _view_mode_config_key(self, tab):
        return 'sub_view_mode' if tab == 'sub' else 'local_view_mode'

    def _save_channel_view_mode(self, tab, mode):
        try:
            self.config.set_value('UI', self._view_mode_config_key(tab), mode)
            self.config.save_config()
        except Exception as e:
            logger.debug(f"保存视图样式失败: {e}")

    def _restore_channel_view_mode(self, tab):
        """启动时恢复上次选择的列表/宫格/详情样式"""
        mode = 'list'
        try:
            mode = (self.config.get_value('UI', self._view_mode_config_key(tab), 'list')
                    or 'list').strip().lower()
        except Exception:
            mode = 'list'
        if mode not in ('list', 'grid', 'detail'):
            mode = 'list'
        self._apply_channel_view_mode_ui(mode, tab)
        if mode == 'grid':
            # 启动时频道还没加载，等首次填充完成再抓缩略图
            list_widget = self.sub_channel_list if tab == 'sub' else self.local_channel_list
            list_widget._restored_view_mode = True


    # ---------------------------------------------------------------
    # 最近文件、M3U/视频导入与本地频道入库
    # ---------------------------------------------------------------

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

    def open_playlist(self, file_filter: str | None = None):
        self.settings_ops.open_playlist(file_filter)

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


    # ---------------------------------------------------------------
    # 台标回退与宫格缩略图回调
    # ---------------------------------------------------------------

    """从 IPTVPlayer 提取的缩略图/Logo 回调职责"""

    def _on_logo_cache_loaded(self, url, pixmap):
        self.ui_ctrl._on_logo_cache_loaded(url, pixmap)

    def _on_logo_cache_failed(self, url):
        """台标地址取不到图：记录失败并让该频道按优先级回退到下一来源。"""
        try:
            from services.logo_resolver import get_logo_resolver
            get_logo_resolver().invalidate_url(url)
        except Exception as e:
            logger.debug(f"记录台标失败状态出错: {e}")

        timer = getattr(self, '_logo_fallback_timer', None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(300)
            timer.timeout.connect(self._refresh_logos_after_failure)
            self._logo_fallback_timer = timer
        if not timer.isActive():
            timer.start()

    def _refresh_logos_after_failure(self):
        """失败原因汇入后再统一刷新可见台标，避免逐条失败触发刷新风暴。"""
        try:
            pairs = (
                (getattr(self, 'sub_channel_list', None), getattr(self, '_sub_channels', None)),
                (getattr(self, 'local_channel_list', None), getattr(self, '_local_channels', None)),
            )
            for list_widget, channels in pairs:
                if list_widget is None or not channels:
                    continue
                self.channel_ctrl.reset_visible_logo_pixmaps(list_widget)
                self._load_visible_icons(list_widget, channels)
            self.channel_ctrl.update_channel_info_on_selection()
        except Exception as e:
            logger.debug(f"台标来源回退刷新失败: {e}")

    def _on_thumbnail_ready(self, channel_name, url):
        self._update_grid_thumbnail(url)

    def _on_music_cover_ready(self, track_path, size, cache_path):
        """音乐封面后台解码完成：回填可见行与当前播放项（渲染线程不解码原图）。"""
        try:
            self.channel_ctrl.on_music_cover_ready(track_path, size, cache_path)
        except Exception as e:
            logger.debug(f"回填音乐封面失败: {e}")

    def _on_player_thumbnail_captured(self, url):
        self._update_grid_thumbnail(url)

    def _update_grid_thumbnail(self, url):
        from services.thumbnail_service import get_thumbnail_path
        thumb_path = get_thumbnail_path(url)
        if not thumb_path:
            return
        for list_widget in (self.sub_channel_list, self.local_channel_list):
            if list_widget.viewMode() != QListWidget.ViewMode.IconMode:
                continue
            channels = self._sub_channels if list_widget is self.sub_channel_list else self._local_channels
            match_idx = None
            for ci, ch in enumerate(channels or []):
                if ch.get('url', '') == url:
                    match_idx = ci
                    break
            if match_idx is None:
                continue
            item = list_widget.item(match_idx)
            if item and item.data(Qt.ItemDataRole.UserRole) == match_idx:
                px = QPixmap(thumb_path)
                if not px.isNull():
                    scaled = px.scaled(210, 118, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                    item.setIcon(QIcon(scaled))
