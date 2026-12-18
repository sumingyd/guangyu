"""扫描窗口的批量整理对话框：自动分类、清理名称、字段赋值、台标匹配、清空参数。

从 ui/dialogs/scan_channel_dialog.py 原样搬出，由 ScanChannelDialog 继承。
"""

from PySide6 import QtWidgets

from ui.styles import AppStyles
from ..floating_dialog import FloatingDialog


class ScanDialogBatchOpsMixin:
    """扫描窗口的批量整理对话框，由 ScanChannelDialog 继承。"""

    def _show_auto_classify_dialog(self):
        from services.channel_classifier import ChannelClassifier
        from models.channel_model import ChannelListModel as CLM  # noqa: F401,E402
        tr = self.language_manager.tr

        channels = self._get_all_channels()
        if not channels:
            return

        dialog = FloatingDialog(self, stay_on_top=True)
        dialog.setWindowTitle(tr("auto_classify", "Auto Classify"))
        dialog.setMinimumSize(420, 380)
        dialog.setStyleSheet(AppStyles.dialog_style())

        layout = QtWidgets.QVBoxLayout(dialog)

        form_layout = QtWidgets.QFormLayout()
        province_combo = QtWidgets.QComboBox()
        province_combo.addItems(ChannelClassifier.PROVINCES)
        province_combo.setCurrentText('通用')
        form_layout.addRow(tr("local_province", "Local Province:"), province_combo)

        overwrite_check = QtWidgets.QCheckBox(tr("overwrite_existing", "Overwrite existing groups"))
        overwrite_check.setChecked(True)
        form_layout.addRow(overwrite_check)

        merge_nonlocal_check = QtWidgets.QCheckBox(tr("merge_nonlocal", "Merge non-local to Other"))
        merge_nonlocal_check.setChecked(True)
        form_layout.addRow(merge_nonlocal_check)

        layout.addLayout(form_layout)

        preview_label = QtWidgets.QLabel(tr("preview_count", "Preview:"))
        layout.addWidget(preview_label)

        preview_table = QtWidgets.QTableWidget(0, 3)
        preview_table.setHorizontalHeaderLabels([
            tr("channel_name", "Channel Name"),
            tr("old_group", "Old Group"),
            tr("new_group", "New Group"),
        ])
        preview_table.horizontalHeader().setStretchLastSection(True)
        preview_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        preview_table.setMaximumHeight(200)
        layout.addWidget(preview_table)

        btn_layout = QtWidgets.QHBoxLayout()
        preview_btn = QtWidgets.QPushButton(tr("preview", "Preview"))
        apply_btn = QtWidgets.QPushButton(tr("apply", "Apply"))
        cancel_btn = QtWidgets.QPushButton(tr("cancel", "Cancel"))
        btn_layout.addWidget(preview_btn)
        btn_layout.addStretch()
        btn_layout.addWidget(apply_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)

        classifier_ref = [None]  # type: list
        results_ref = [None]  # type: list

        def do_preview():
            province = province_combo.currentText()
            overwrite = overwrite_check.isChecked()
            merge_nonlocal = merge_nonlocal_check.isChecked()
            classifier = ChannelClassifier(local_province=province)
            results = classifier.classify_all(channels, overwrite=overwrite)
            if merge_nonlocal:
                local_cats = {province, '央视频道', 'CGTN', 'CETV'}
                for r in results:
                    if r.get('new_group') not in local_cats and r.get('new_group') != '其他频道':
                        r['new_group'] = '其他频道'
                        r['changed'] = True
            classifier_ref[0] = classifier
            results_ref[0] = results
            changed = [r for r in results if r.get('changed')]
            preview_label.setText(tr("preview_count", "Preview:") + f" {len(changed)} changed")
            preview_table.setRowCount(min(len(changed), 50))
            for i, r in enumerate(changed[:50]):
                preview_table.setItem(i, 0, QtWidgets.QTableWidgetItem(str(r.get('name', ''))))
                preview_table.setItem(i, 1, QtWidgets.QTableWidgetItem(str(r.get('old_group', ''))))
                preview_table.setItem(i, 2, QtWidgets.QTableWidgetItem(str(r.get('new_group', ''))))

        def do_apply():
            if results_ref[0] is None:
                do_preview()
            results = results_ref[0]
            if not results:
                dialog.accept()
                return
            changed = [r for r in results if r.get('changed')]
            for r in changed:
                row = r.get('index', 0)
                self.model.setData(self.model.index(row, CLM.COL_GROUP), r.get('new_group', ''))
            self._invalidate_channels_cache()
            dialog.accept()

        preview_btn.clicked.connect(do_preview)
        apply_btn.clicked.connect(do_apply)
        cancel_btn.clicked.connect(dialog.reject)

        self._exec_themed_dialog(dialog)

    def _show_clean_names_dialog(self):
        from services.channel_cleaner import ChannelCleaner
        from models.channel_model import ChannelListModel as CLM  # noqa: F401,E402
        tr = self.language_manager.tr

        channels = self._get_all_channels()
        if not channels:
            return

        dialog = FloatingDialog(self, stay_on_top=True)
        dialog.setWindowTitle(tr("clean_names", "Clean Names"))
        dialog.setMinimumSize(420, 400)
        dialog.setStyleSheet(AppStyles.dialog_style())

        layout = QtWidgets.QVBoxLayout(dialog)

        cleaner = ChannelCleaner()
        rule_checks = {}
        for key, desc in cleaner.get_rule_descriptions():
            cb = QtWidgets.QCheckBox(desc)
            cb.setChecked(True)
            rule_checks[key] = cb
            layout.addWidget(cb)

        selected_indices = self._get_selected_indices()
        target_label = QtWidgets.QLabel(
            tr("target_channels", "Target:") + " " +
            (f"{len(selected_indices)} selected" if selected_indices else f"{len(channels)} all")
        )
        layout.addWidget(target_label)

        preview_table = QtWidgets.QTableWidget(0, 2)
        preview_table.setHorizontalHeaderLabels([
            tr("before", "Before"),
            tr("after", "After"),
        ])
        preview_table.horizontalHeader().setStretchLastSection(True)
        preview_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        preview_table.setMaximumHeight(200)
        layout.addWidget(preview_table)

        btn_layout = QtWidgets.QHBoxLayout()
        preview_btn = QtWidgets.QPushButton(tr("preview", "Preview"))
        apply_btn = QtWidgets.QPushButton(tr("apply", "Apply"))
        cancel_btn = QtWidgets.QPushButton(tr("cancel", "Cancel"))
        btn_layout.addWidget(preview_btn)
        btn_layout.addStretch()
        btn_layout.addWidget(apply_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)

        preview_ref = [None]  # type: list

        def get_active_rules():
            return {k: cb.isChecked() for k, cb in rule_checks.items()}

        def do_preview():
            rules = get_active_rules()
            indices = selected_indices if selected_indices else list(range(len(channels)))
            preview = cleaner.preview(channels, rules=rules, indices=indices)
            preview_ref[0] = preview
            preview_table.setRowCount(min(len(preview), 50))
            for i, r in enumerate(preview[:50]):
                preview_table.setItem(i, 0, QtWidgets.QTableWidgetItem(str(r.get('name', ''))))
                preview_table.setItem(i, 1, QtWidgets.QTableWidgetItem(str(r.get('cleaned', ''))))

        def do_apply():
            if preview_ref[0] is None:
                do_preview()
            preview = preview_ref[0]
            if not preview:
                dialog.accept()
                return
            for r in preview:
                row = r.get('index', 0)
                self.model.setData(self.model.index(row, CLM.COL_NAME), r.get('cleaned', ''))
            self._invalidate_channels_cache()
            dialog.accept()

        preview_btn.clicked.connect(do_preview)
        apply_btn.clicked.connect(do_apply)
        cancel_btn.clicked.connect(dialog.reject)

        self._exec_themed_dialog(dialog)

    def _show_assign_fields_dialog(self):
        from models.channel_model import ChannelListModel as CLM  # noqa: F401,E402
        tr = self.language_manager.tr

        channels = self._get_all_channels()
        if not channels:
            return

        dialog = FloatingDialog(self, stay_on_top=True)
        dialog.setWindowTitle(tr("assign_fields", "Assign Fields"))
        dialog.setMinimumSize(380, 300)
        dialog.setStyleSheet(AppStyles.dialog_style())

        layout = QtWidgets.QVBoxLayout(dialog)

        assign_options = [
            ('name2tvg_id', tr('assign_name2tvg_id', 'Channel Name -> TVG-ID')),
            ('tvg_id2name', tr('assign_tvg_id2name', 'TVG-ID -> Channel Name')),
            ('tvg_name2name', tr('assign_tvg_name2name', 'TVG-Name(from tags) -> Channel Name')),
            ('tvg_id2tvg_chno', tr('assign_tvg_id2tvg_chno', 'TVG-ID -> TVG-CHNO')),
        ]

        radio_group = QtWidgets.QButtonGroup(self)
        for i, (key, label) in enumerate(assign_options):
            rb = QtWidgets.QRadioButton(label)
            if i == 0:
                rb.setChecked(True)
            radio_group.addButton(rb, i)
            layout.addWidget(rb)

        only_empty_check = QtWidgets.QCheckBox(tr("only_empty_fields", "Only assign to empty fields"))
        only_empty_check.setChecked(True)
        layout.addWidget(only_empty_check)

        selected_indices = self._get_selected_indices()
        target_label = QtWidgets.QLabel(
            tr("target_channels", "Target:") + " " +
            (f"{len(selected_indices)} selected" if selected_indices else f"{len(channels)} all")
        )
        layout.addWidget(target_label)

        preview_table = QtWidgets.QTableWidget(0, 2)
        preview_table.setHorizontalHeaderLabels([tr("before", "Before"), tr("after", "After")])
        preview_table.horizontalHeader().setStretchLastSection(True)
        preview_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        preview_table.setMaximumHeight(200)
        layout.addWidget(preview_table)

        btn_layout = QtWidgets.QHBoxLayout()
        preview_btn = QtWidgets.QPushButton(tr("preview", "Preview"))
        apply_btn = QtWidgets.QPushButton(tr("apply", "Apply"))
        cancel_btn = QtWidgets.QPushButton(tr("cancel", "Cancel"))
        btn_layout.addWidget(preview_btn)
        btn_layout.addStretch()
        btn_layout.addWidget(apply_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)

        preview_ref: list = [None]

        def _compute_assign(action_key, only_empty, indices):
            results = []
            for i in indices:
                if i >= len(channels):
                    continue
                ch = channels[i]
                src_val = None
                dst_col = None
                dst_val = None
                if action_key == 'name2tvg_id':
                    if not (only_empty and ch.get('tvg_id')):
                        src_val = ch.get('name', '')
                        dst_col = CLM.COL_TVG_ID
                        dst_val = ch.get('name', '')
                elif action_key == 'tvg_id2name':
                    if ch.get('tvg_id') and not (only_empty and ch.get('name')):
                        src_val = ch.get('tvg_id', '')
                        dst_col = CLM.COL_NAME
                        dst_val = ch.get('tvg_id', '')
                elif action_key == 'tvg_name2name':
                    tvg_name = ch.get('_all_tags', {}).get('tvg-name', '')
                    if tvg_name and not (only_empty and ch.get('name')):
                        src_val = tvg_name
                        dst_col = CLM.COL_NAME
                        dst_val = tvg_name
                elif action_key == 'tvg_id2tvg_chno':
                    if ch.get('tvg_id') and not (only_empty and ch.get('tvg_chno')):
                        src_val = ch.get('tvg_id', '')
                        dst_col = CLM.COL_TVG_CHNO
                        dst_val = ch.get('tvg_id', '')
                if dst_col is not None and dst_val:
                    results.append({'index': i, 'src': src_val, 'dst': dst_val, 'col': dst_col})
            return results

        def do_preview():
            action_idx = radio_group.checkedId()
            action_key = (
                assign_options[action_idx][0]
                if 0 <= action_idx < len(assign_options)
                else assign_options[0][0]
            )
            only_empty = only_empty_check.isChecked()
            indices = selected_indices if selected_indices else list(range(len(channels)))
            results = _compute_assign(action_key, only_empty, indices)
            preview_ref[0] = results
            preview_table.setRowCount(min(len(results), 50))
            for i, r in enumerate(results[:50]):
                preview_table.setItem(i, 0, QtWidgets.QTableWidgetItem(str(r.get('src', ''))))
                preview_table.setItem(i, 1, QtWidgets.QTableWidgetItem(str(r.get('dst', ''))))

        def do_apply():
            if preview_ref[0] is None:
                do_preview()
            results = preview_ref[0]
            if not results:
                dialog.accept()
                return
            for r in results:
                self.model.setData(self.model.index(r['index'], r['col']), r['dst'])
            self._invalidate_channels_cache()
            dialog.accept()

        preview_btn.clicked.connect(do_preview)
        apply_btn.clicked.connect(do_apply)
        cancel_btn.clicked.connect(dialog.reject)

        self._exec_themed_dialog(dialog)

    def _auto_match_logo(self):
        tr = self.language_manager.tr
        channels = self._get_all_channels()
        if not channels:
            return

        dialog = FloatingDialog(self, stay_on_top=True)
        dialog.setWindowTitle(tr("match_logo", "Match Logo"))
        dialog.setMinimumSize(320, 160)
        dialog.setStyleSheet(AppStyles.dialog_style())

        layout = QtWidgets.QVBoxLayout(dialog)
        msg_label = QtWidgets.QLabel(tr("overwrite_logo_confirm", "Overwrite existing logos?"))
        msg_label.setWordWrap(True)
        layout.addWidget(msg_label)

        btn_layout = QtWidgets.QHBoxLayout()
        yes_btn = QtWidgets.QPushButton(tr("yes", "Yes"))
        no_btn = QtWidgets.QPushButton(tr("no", "No"))
        cancel_btn = QtWidgets.QPushButton(tr("cancel", "Cancel"))
        btn_layout.addStretch()
        btn_layout.addWidget(yes_btn)
        btn_layout.addWidget(no_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)

        result: list = [None]

        def on_yes():
            result[0] = 'yes'
            dialog.accept()

        def on_no():
            result[0] = 'no'
            dialog.accept()

        def on_cancel():
            result[0] = 'cancel'
            dialog.reject()

        yes_btn.clicked.connect(on_yes)
        no_btn.clicked.connect(on_no)
        cancel_btn.clicked.connect(on_cancel)

        self._exec_themed_dialog(dialog)

        if result[0] == 'cancel' or result[0] is None:
            return

        overwrite = (result[0] == 'yes')

        try:
            from services.logo_matcher import LogoMatcher
            from models.channel_model import ChannelListModel as CLM  # noqa: F401,E402
            matcher = LogoMatcher()
            updates = []
            for i, ch in enumerate(channels):
                if not overwrite and ch.get('logo'):
                    continue
                logo = matcher.match(ch.get('name', ''))
                if logo:
                    updates.append((i, logo))

            self.model.layoutAboutToBeChanged.emit()
            for i, logo in updates:
                self.model.setData(self.model.index(i, CLM.COL_LOGO), logo)
            self.model.layoutChanged.emit()
            self._invalidate_channels_cache()

            result_dialog = FloatingDialog(self, stay_on_top=True)
            result_dialog.setWindowTitle(tr("match_logo", "Match Logo"))
            result_dialog.setMinimumSize(280, 120)
            result_dialog.setStyleSheet(AppStyles.dialog_style())
            r_layout = QtWidgets.QVBoxLayout(result_dialog)
            r_label = QtWidgets.QLabel(tr("channels_matched", "{n} channels matched").format(n=len(updates)))
            r_layout.addWidget(r_label)
            ok_btn = QtWidgets.QPushButton(tr("ok", "OK"))
            ok_btn.clicked.connect(result_dialog.accept)
            r_layout.addWidget(ok_btn)
            self._exec_themed_dialog(result_dialog)
        except ImportError:
            self.logger.warning("Logo匹配模块不可用")
            err_dialog = FloatingDialog(self, stay_on_top=True)
            err_dialog.setWindowTitle(tr("match_logo", "Match Logo"))
            err_dialog.setMinimumSize(280, 120)
            err_dialog.setStyleSheet(AppStyles.dialog_style())
            e_layout = QtWidgets.QVBoxLayout(err_dialog)
            e_label = QtWidgets.QLabel(tr("logo_matcher_unavailable", "Logo匹配模块不可用"))
            e_layout.addWidget(e_label)
            ok_btn2 = QtWidgets.QPushButton(tr("ok", "OK"))
            ok_btn2.clicked.connect(err_dialog.accept)
            e_layout.addWidget(ok_btn2)
            self._exec_themed_dialog(err_dialog)

    def _show_clear_params_dialog(self):
        tr = self.language_manager.tr
        from models.channel_model import ChannelListModel as CLM  # noqa: F401,E402

        channels = self._get_all_channels()
        if not channels:
            return

        selected_indices = self._get_selected_indices()
        target_indices = selected_indices if selected_indices else list(range(len(channels)))

        param_defs = [
            ('tvg_id', CLM.COL_TVG_ID, tr('tvg_id', 'TVG-ID')),
            ('logo', CLM.COL_LOGO, tr('logo_address', 'Logo')),
            ('group', CLM.COL_GROUP, tr('channel_group', 'Group')),
            ('catchup', CLM.COL_CATCHUP, tr('catchup', 'Catchup')),
            ('catchup_days', CLM.COL_CATCHUP_DAYS, tr('catchup_days', 'Catchup Days')),
            ('catchup_source', CLM.COL_CATCHUP_SOURCE, tr('catchup_source', 'Catchup Source')),
        ]

        available = []
        for key, col, label in param_defs:
            has_value = any(
                channels[i].get(key) for i in target_indices if i < len(channels)
            )
            if has_value:
                available.append((key, col, label))

        if not available:
            return

        dialog = FloatingDialog(self, stay_on_top=True)
        dialog.setWindowTitle(tr("clear_params", "Clear Params"))
        dialog.setMinimumSize(320, 280)
        dialog.setStyleSheet(AppStyles.dialog_style())

        layout = QtWidgets.QVBoxLayout(dialog)

        target_label = QtWidgets.QLabel(
            tr("target_channels", "Target:") + " " +
            (f"{len(selected_indices)} selected" if selected_indices else f"{len(channels)} all")
        )
        layout.addWidget(target_label)

        checks = {}
        for key, col, label in available:
            cb = QtWidgets.QCheckBox(label)
            cb.setChecked(True)
            checks[key] = (cb, col)
            layout.addWidget(cb)

        btn_layout = QtWidgets.QHBoxLayout()
        apply_btn = QtWidgets.QPushButton(tr("apply", "Apply"))
        cancel_btn = QtWidgets.QPushButton(tr("cancel", "Cancel"))
        btn_layout.addStretch()
        btn_layout.addWidget(apply_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)

        def do_apply():
            count = 0
            for key, (cb, col) in checks.items():
                if not cb.isChecked():
                    continue
                for i in target_indices:
                    if i < len(channels) and channels[i].get(key):
                        self.model.setData(self.model.index(i, col), '')
                        count += 1
            self._invalidate_channels_cache()
            dialog.accept()

        apply_btn.clicked.connect(do_apply)
        cancel_btn.clicked.connect(dialog.reject)

        self._exec_themed_dialog(dialog)
