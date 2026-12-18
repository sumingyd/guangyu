"""扫描窗口的频道列表操作：行号映射、右键菜单、复制、移动分组、选择与排序。

从 ui/dialogs/scan_channel_dialog.py 原样搬出，由 ScanChannelDialog 继承。
"""

import threading

from PySide6 import QtCore, QtGui, QtWidgets

from ui.styles import AppStyles


class ScanDialogChannelsMixin:
    """扫描窗口的频道列表操作，由 ScanChannelDialog 继承。"""

    def _get_all_channels(self) -> list:
        from models.channel_model import ChannelListModel as CLM  # noqa: F401,E402
        if hasattr(self, '_channels_cache') and self._channels_cache is not None:
            return self._channels_cache
        channels = []
        for row in range(self.model.rowCount()):
            ch = {}
            ch['_index'] = row
            ch['name'] = str(self.model.data(self.model.index(row, CLM.COL_NAME)) or '')
            ch['url'] = str(self.model.data(self.model.index(row, CLM.COL_URL)) or '')
            ch['group'] = str(self.model.data(self.model.index(row, CLM.COL_GROUP)) or '')
            ch['logo'] = str(self.model.data(self.model.index(row, CLM.COL_LOGO)) or '')
            ch['tvg_id'] = str(self.model.data(self.model.index(row, CLM.COL_TVG_ID)) or '')
            ch['tvg_chno'] = str(self.model.data(self.model.index(row, CLM.COL_TVG_CHNO)) or '')
            ch['catchup'] = str(self.model.data(self.model.index(row, CLM.COL_CATCHUP)) or '')
            ch['catchup_days'] = str(self.model.data(self.model.index(row, CLM.COL_CATCHUP_DAYS)) or '')
            ch['catchup_source'] = str(self.model.data(self.model.index(row, CLM.COL_CATCHUP_SOURCE)) or '')
            raw_ch = self.model.channels[row] if row < len(self.model.channels) else {}
            ch['_all_tags'] = raw_ch.get('_all_tags', {})
            channels.append(ch)
        self._channels_cache = channels
        return channels

    def _invalidate_channels_cache(self):
        """数据变更时清除频道缓存"""
        self._channels_cache = None

    def _is_proxy_active(self) -> bool:
        """判断视图当前是否使用代理模型"""
        return (
            hasattr(self, '_filter_proxy')
            and self._filter_proxy
            and self.channel_list.model() is self._filter_proxy
        )

    def _map_to_source_row(self, index) -> int:
        """将视图索引安全映射到源模型行号

        自动判断视图当前使用的是代理模型还是源模型，
        避免在扫描期间（直连源模型）误调 mapToSource 导致
        'index from wrong model' 警告。
        """
        if not index.isValid():
            return -1
        if self._is_proxy_active():
            return self._filter_proxy.mapToSource(index).row()
        return index.row()

    def _get_view_model(self):
        """获取视图当前实际使用的模型"""
        if self._is_proxy_active():
            return self._filter_proxy
        return self.model

    def _get_selected_indices(self) -> list:
        indices = []
        for index in self.channel_list.selectionModel().selectedRows():
            source_row = self._map_to_source_row(index)
            indices.append(source_row)
        return sorted(indices)

    def _sort_by_group(self):
        from services.channel_classifier import ChannelClassifier

        channels = self._get_all_channels()
        if not channels:
            return

        classifier = ChannelClassifier(local_province='通用')
        results = classifier.classify_all(channels, overwrite=False)

        category_order = classifier.get_category_order()
        category_index = {cat: i for i, cat in enumerate(category_order)}

        def sort_key(r):
            cat = r['new_group']
            cat_idx = category_index.get(cat, 99)
            return (cat_idx, r['sort_key'])

        sorted_results = sorted(results, key=sort_key)
        row_order = [r['index'] for r in sorted_results]

        self.model.sort_by_indices(row_order)
        self._invalidate_channels_cache()

    def _on_channel_selected(self, selected, deselected):
        """处理频道选择事件"""
        indexes = selected.indexes()
        if not indexes:
            return

        source_row = self._map_to_source_row(indexes[0])

        selected_rows = self.channel_list.selectionModel().selectedRows()
        if len(selected_rows) > 1:
            tr = self.language_manager.tr
            self.edit_name.setText(tr("multi_selected", "已选中 {n} 个频道").format(n=len(selected_rows)))
            self.edit_name.setReadOnly(True)
            self.edit_group.setReadOnly(True)
            self.edit_url.setReadOnly(True)
            self.edit_tvg_id.setReadOnly(True)
            self.edit_logo.setReadOnly(True)
            self.edit_catchup.setReadOnly(True)
            self.edit_group.clear()
            self.edit_url.clear()
            self.edit_tvg_id.clear()
            self.edit_logo.clear()
            self.edit_catchup.clear()
            return

        self.edit_name.setReadOnly(False)
        self.edit_group.setReadOnly(False)
        self.edit_url.setReadOnly(False)
        self.edit_tvg_id.setReadOnly(False)
        self.edit_logo.setReadOnly(False)
        self.edit_catchup.setReadOnly(False)

        channel = self.model.get_channel(source_row)
        if channel:
            self.edit_name.setText(channel.get('name', ''))
            self.edit_group.setText(channel.get('group', ''))
            self.edit_url.setText(channel.get('url', ''))
            self.edit_tvg_id.setText(channel.get('tvg_id', ''))
            self.edit_logo.setText(channel.get('logo_url', channel.get('logo', '')))
            self.edit_catchup.setText(channel.get('catchup_source', ''))
            self.edit_url.setCursorPosition(0)
            self.edit_logo.setCursorPosition(0)

    def _on_save_channel(self):
        """处理保存频道修改"""
        indexes = self.channel_list.selectionModel().selectedIndexes()
        if not indexes:
            return

        row = self._map_to_source_row(indexes[0])
        channel_info = {
            'name': self.edit_name.text(),
            'group': self.edit_group.text(),
            'url': self.edit_url.text(),
            'tvg_id': self.edit_tvg_id.text(),
            'logo_url': self.edit_logo.text(),
            'logo': self.edit_logo.text(),
            'catchup_source': self.edit_catchup.text(),
        }

        self.model.update_channel(row, channel_info)
        # 刷新列表
        self.channel_list.viewport().update()

    def _show_channel_context_menu(self, pos):
        """显示频道列表的右键菜单"""
        tr = self.language_manager.tr
        index = self.channel_list.indexAt(pos)
        if not index.isValid():
            return

        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(AppStyles.common_menu_style())

        from models.channel_model import ChannelListModel as CLM  # noqa: F401,E402
        source_row = self._map_to_source_row(index)

        url = self.model.data(self.model.index(source_row, CLM.COL_URL))
        name = self.model.data(self.model.index(source_row, CLM.COL_NAME))

        # 添加复制频道名菜单项
        copy_name_action = QtGui.QAction(tr("copy_channel_name", "Copy Channel Name"), self)
        copy_name_action.triggered.connect(lambda: self._copy_channel_name(name))
        menu.addAction(copy_name_action)

        # 添加复制URL菜单项
        copy_url_action = QtGui.QAction(tr("copy_url", "Copy URL"), self)
        copy_url_action.triggered.connect(lambda: self._copy_channel_url(url))
        menu.addAction(copy_url_action)

        # 添加复制TVG-ID菜单项
        tvg_id = self.model.data(self.model.index(source_row, CLM.COL_TVG_ID))
        copy_tvg_id_action = QtGui.QAction(tr("copy_tvg_id", "Copy TVG-ID"), self)
        copy_tvg_id_action.triggered.connect(lambda: self._copy_channel_tvg_id(tvg_id))
        menu.addAction(copy_tvg_id_action)

        # 添加复制分组菜单项
        group = self.model.data(self.model.index(source_row, CLM.COL_GROUP))
        copy_group_action = QtGui.QAction(tr("copy_group", "Copy Group"), self)
        copy_group_action.triggered.connect(lambda: self._copy_channel_group(group))
        menu.addAction(copy_group_action)

        menu.addSeparator()

        select_all_action = QtGui.QAction(tr("select_all", "Select All"), self)
        select_all_action.triggered.connect(self._select_all_channels)
        menu.addAction(select_all_action)

        invert_selection_action = QtGui.QAction(tr("invert_selection", "Invert Selection"), self)
        invert_selection_action.triggered.connect(self._invert_selection)
        menu.addAction(invert_selection_action)

        select_valid_action = QtGui.QAction(tr("select_valid", "Select Valid"), self)
        select_valid_action.triggered.connect(lambda: self._select_by_validity(True))
        menu.addAction(select_valid_action)

        select_invalid_action = QtGui.QAction(tr("select_invalid", "Select Invalid"), self)
        select_invalid_action.triggered.connect(lambda: self._select_by_validity(False))
        menu.addAction(select_invalid_action)

        menu.addSeparator()

        move_to_group_action = QtGui.QAction(tr("move_to_group", "Move to Group..."), self)
        move_to_group_action.triggered.connect(self._move_selected_to_group)
        menu.addAction(move_to_group_action)

        clean_selected_action = QtGui.QAction(tr("clean_selected_names", "Clean Selected Names"), self)
        clean_selected_action.triggered.connect(lambda: self._show_clean_names_dialog())
        menu.addAction(clean_selected_action)

        match_logo_selected_action = QtGui.QAction(tr("match_selected_logo", "Match Selected Logo"), self)
        match_logo_selected_action.triggered.connect(self._match_selected_logo)
        menu.addAction(match_logo_selected_action)

        # 深度检测：对当前频道真实解码约 2 秒，手工触发、默认关闭
        deep_probe_action = QtGui.QAction(
            tr("deep_probe", "深度检测（解码约 2 秒）"), self
        )
        deep_probe_action.triggered.connect(
            lambda: self._deep_probe_channel(source_row)
        )
        menu.addAction(deep_probe_action)

        menu.addSeparator()

        selected_count = len(self.channel_list.selectionModel().selectedRows())
        delete_label = tr("delete_selected_channels", "Delete Selected") + (
            f" ({selected_count})" if selected_count > 1 else ""
        )
        delete_action = QtGui.QAction(delete_label, self)
        delete_action.triggered.connect(self._delete_selected_channels)
        menu.addAction(delete_action)

        # 显示菜单
        menu.exec(self.channel_list.viewport().mapToGlobal(pos))

    def _deep_probe_channel(self, source_row):
        """对单个频道做深度检测（真实解码约 2 秒），后台线程执行。"""
        channel = self.model.get_channel(source_row)
        url = (channel or {}).get('url', '')
        if not url:
            return
        tr = self.language_manager.tr
        try:
            self.stats_label.setText(tr('deep_probing', '正在深度检测…'))
        except Exception:
            pass

        def _worker():
            from services.deep_probe_service import deep_probe_stream
            from utils.thread_safety import invoke_on_thread
            result = deep_probe_stream(url)
            invoke_on_thread(
                self, lambda: self._apply_deep_probe_result(url, result)
            )

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_deep_probe_result(self, url, result):
        """把深度检测结果写回扫描列表。"""
        from services.validity_tiers import VALID
        tier = result.get('validity') or 'invalid'
        status = result.get('status') or ''
        for i, ch in enumerate(self.model.channels):
            if ch.get('url') != url:
                continue
            patch = {
                'valid': tier == VALID,
                'validity': tier,
                'status': status,
            }
            if tier == VALID:
                try:
                    from services.stream_quality_scorer import StreamQualityScorer
                    score_info = StreamQualityScorer.score_from_channel({**ch, **patch})
                    patch['quality_score'] = score_info.get('total', 0)
                    patch['quality_grade'] = score_info.get('grade', 'F')
                except Exception as e:
                    logger.debug(f"_apply_deep_probe_result: {e}")
            self.model.update_channel(i, patch)
            break
        try:
            self.stats_label.setText(f"深度检测: {status}")
        except Exception:
            pass

    def _copy_channel_url(self, url):
        """复制频道URL到剪贴板"""
        clipboard = QtWidgets.QApplication.clipboard()
        clipboard.setText(url)

    def _copy_channel_name(self, name):
        """复制频道名到剪贴板"""
        clipboard = QtWidgets.QApplication.clipboard()
        clipboard.setText(name)

    def _copy_channel_tvg_id(self, tvg_id):
        """复制TVG-ID到剪贴板"""
        clipboard = QtWidgets.QApplication.clipboard()
        clipboard.setText(tvg_id)

    def _copy_channel_group(self, group):
        """复制分组到剪贴板"""
        clipboard = QtWidgets.QApplication.clipboard()
        clipboard.setText(group)

    def _move_selected_to_group(self):
        tr = self.language_manager.tr
        indices = self._get_selected_indices()
        if not indices:
            return

        existing_groups = set()
        from models.channel_model import ChannelListModel as CLM  # noqa: F401,E402
        for row in range(self.model.rowCount()):
            g = self.model.data(self.model.index(row, CLM.COL_GROUP))
            if g:
                existing_groups.add(g)

        group_name, ok = QtWidgets.QInputDialog.getItem(
            self,
            tr("move_to_group", "Move to Group..."),
            tr("target_group", "Target Group:"),
            sorted(existing_groups),
            0,
            True
        )
        if ok and group_name:
            for row in indices:
                self.model.setData(self.model.index(row, CLM.COL_GROUP), group_name)
            self._invalidate_channels_cache()

    def _match_selected_logo(self):
        from services.logo_matcher import LogoMatcher
        tr = self.language_manager.tr
        indices = self._get_selected_indices()
        if not indices:
            return

        matcher = LogoMatcher()
        from models.channel_model import ChannelListModel as CLM  # noqa: F401,E402
        matched = 0
        for row in indices:
            name = str(self.model.data(self.model.index(row, CLM.COL_NAME)) or '')
            current_logo = str(self.model.data(self.model.index(row, CLM.COL_LOGO)) or '')
            if current_logo:
                continue
            logo = matcher.match(name)
            if logo:
                self.model.setData(self.model.index(row, CLM.COL_LOGO), str(logo))
                matched += 1
        self._invalidate_channels_cache()

        if matched > 0:
            QtWidgets.QMessageBox.information(
                self, tr("match_logo", "Match Logo"),
                tr("channels_matched", "{n} channels matched").format(n=matched)
            )

    def _delete_selected_channel(self, index):
        """删除选中的频道"""
        tr = self.language_manager.tr
        from utils.error_handler import show_confirm
        title = tr("confirm_delete", "Confirm Delete") or "Confirm Delete"
        message = (
            tr("confirm_delete_message",
               "Are you sure you want to delete the selected channel?")
            or "Are you sure you want to delete the selected channel?"
        )
        if show_confirm(title, message, parent=self):
            source_row = self._map_to_source_row(index)
            self.model.remove_channel(source_row)

    def _delete_selected_channels(self):
        """删除选中的频道（支持多选批量删除）"""
        # 焦点在文本输入框时不拦截 Delete 键（让用户正常删除字符）
        if self._is_focused_on_text_input():
            return
        tr = self.language_manager.tr
        indices = self._get_selected_indices()
        if not indices:
            return
        from utils.error_handler import show_confirm
        title = tr("confirm_delete", "Confirm Delete")
        message = tr("confirm_delete_selected_message", "Delete selected {n} channels?").format(n=len(indices))
        if show_confirm(title, message, parent=self):
            for row in sorted(indices, reverse=True):
                self.model.remove_channel(row)

    def _select_all_channels(self):
        """全选频道"""
        # 焦点在文本输入框时不拦截 Ctrl+A（让用户正常全选文本）
        if self._is_focused_on_text_input():
            return
        self.channel_list.selectAll()

    def _invert_selection(self):
        """反选频道"""
        model = self._get_view_model()
        selection_model = self.channel_list.selectionModel()
        for row in range(model.rowCount()):
            index = model.index(row, 0)
            if selection_model.isSelected(index):
                selection_model.select(
                    index,
                    QtCore.QItemSelectionModel.SelectionFlag.Deselect
                    | QtCore.QItemSelectionModel.SelectionFlag.Rows
                )
            else:
                selection_model.select(
                    index,
                    QtCore.QItemSelectionModel.SelectionFlag.Select
                    | QtCore.QItemSelectionModel.SelectionFlag.Rows
                )

    def _select_by_validity(self, select_valid: bool):
        """按有效性选择频道"""
        from models.channel_model import ChannelListModel as CLM  # noqa: F401,E402
        model = self._get_view_model()
        selection_model = self.channel_list.selectionModel()
        selection_model.clearSelection()
        source_model = self.model
        for row in range(model.rowCount()):
            if self._is_proxy_active():
                source_row = self._filter_proxy.mapToSource(model.index(row, 0)).row()
            else:
                source_row = row
            channel = source_model.get_channel(source_row)
            if channel:
                from services.validity_tiers import INVALID, VALID, channel_tier
                is_selected = (
                    channel_tier(channel) == (VALID if select_valid else INVALID)
                )
                if is_selected:
                    selection_model.select(
                        model.index(row, 0),
                        QtCore.QItemSelectionModel.SelectionFlag.Select
                        | QtCore.QItemSelectionModel.SelectionFlag.Rows
                    )

    def _on_header_clicked(self, logical_index):
        """处理表头点击排序"""
        if not hasattr(self, 'model') or not self.model:
            return

        # 使用实例变量跟踪排序状态，避免被model.reset()重置
        if not hasattr(self, '_last_sort_column'):
            self._last_sort_column = -1
            self._last_sort_order = QtCore.Qt.SortOrder.AscendingOrder

        # 判断是否点击了同一列
        if self._last_sort_column == logical_index:
            # 同一列：切换排序顺序
            if self._last_sort_order == QtCore.Qt.SortOrder.AscendingOrder:
                new_order = QtCore.Qt.SortOrder.DescendingOrder
            else:
                new_order = QtCore.Qt.SortOrder.AscendingOrder
        else:
            # 不同列：默认升序
            new_order = QtCore.Qt.SortOrder.AscendingOrder

        # 保存当前排序状态
        self._last_sort_column = logical_index
        self._last_sort_order = new_order

        # 先执行排序
        self.model.sort(logical_index, new_order)

        # 排序完成后重新设置指示器（重要：必须在sort之后！）
        self.header.setSortIndicator(logical_index, new_order)

    def _on_channel_double_clicked(self, index):
        """双击频道列表项预览播放"""
        if not index.isValid():
            return
        source_row = self._map_to_source_row(index)
        channel = self.model.get_channel(source_row)
        if not channel or not channel.get('url'):
            return
        # 本窗口是无 parent 的独立顶层窗口，主窗口引用保存在 self.application
        main_win = self.application
        if main_win and hasattr(main_win, 'play_channel'):
            main_win.play_channel(channel)
            main_win.activateWindow()
            main_win.raise_()

    def _update_filter_button_state(self, stats=None):
        """按当前结果分布同步「只看有效」的可用性与文案。

        只要还有疑似或不可用项，按钮就必须可用；扫描/检测进行中则禁用，
        避免中途删除行导致扫描线程按旧行号写入。
        """
        if not hasattr(self, 'btn_hide_invalid') or not hasattr(self, 'model'):
            return
        try:
            tr = self.language_manager.tr
            busy = False
            scanner = getattr(self, 'scanner', None)
            if scanner is not None:
                busy = bool(getattr(scanner, 'is_validating', False))
                if not busy and hasattr(scanner, 'is_scanning'):
                    busy = bool(scanner.is_scanning())
            active = getattr(self.model, '_is_hiding_invalid', False)

            if stats:
                removable = int(stats.get('suspected', 0) or 0) + \
                    int(stats.get('invalid', 0) or 0)
            else:
                from services.validity_tiers import INVALID, SUSPECTED, channel_tier
                source = getattr(self.model, '_original_channels', None) or self.model.channels
                removable = sum(
                    1 for ch in source if channel_tier(ch) in (SUSPECTED, INVALID)
                )

            self.btn_hide_invalid.setEnabled(
                (not busy) and (active or removable > 0)
            )
            self.btn_hide_invalid.setText(
                tr("show_hidden", "Show All") if active
                else tr("hide_invalid_button", "Only Valid")
            )
        except Exception as e:
            logger.debug(f"_update_filter_button_state: {e}")

    def _on_hide_invalid_clicked(self):
        """只看有效 / 显示全部"""
        if getattr(self.model, '_is_hiding_invalid', False):
            self.model.show_all()
        else:
            self.model.hide_invalid()
        self._update_filter_button_state()

    def _on_search_filter_changed(self, text):
        """搜索过滤：按频道名/URL/分组实时过滤"""
        if self._is_proxy_active():
            self._filter_proxy.setFilterFixedString(text.strip())
