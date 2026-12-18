"""设置对话框的来源分区：台标来源顺序与订阅源/EPG 源列表。

包含台标来源行控件 _LogoSourcesWidget 与它的按钮高度校正函数。
"""

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.styles import AppStyles
from core.log_manager import global_logger as logger


def _fit_button_text_height(button: QPushButton) -> int:
    """按字体行高与按钮样式（QSS 上下内边距 + 边框）计算高度，避免写死数值裁掉文字。

    sizeHint().height() 已经由样式系统把 QSS 的上下内边距与边框算进去；
    再和 fontMetrics 的行高取大，字体或内边距任一变大，按钮都会跟着长高。
    """
    fm = button.fontMetrics()
    height = max(button.sizeHint().height(), fm.height() + 2)
    button.setFixedHeight(height)
    return height


def _defer_fit_button_text_height(button: QPushButton) -> None:
    """样式在对话框显示后才真正继承到位，显示后再按实际字体/内边距校正一次。"""
    # 带 context 的 singleShot：按钮提前销毁时定时器随之取消，不会留下悬空回调
    QTimer.singleShot(0, button, lambda b=button: _fit_button_text_height(b))


class _LogoSourcesWidget(QWidget):
    """台标来源行容器：每行「序号 + 勾选名称 + 上移/下移」，行序即兜底优先级。

    以前是把四行塞进 QListWidget，再在列表右侧竖排两个移动按钮；按钮和列表分离，
    既难对准当前行，也让整块显得零碎。改为每行自带移动按钮后，顺序调整和行是一体的。
    """

    def __init__(self, labels, order, checked, tr, parent=None):
        super().__init__(parent)
        self.setObjectName("logo_source_rows")
        self._labels = dict(labels)
        self._tr = tr
        self._rows = []
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(2)
        ordered = [s for s in order if s in self._labels]
        ordered += [s for s in self._labels if s not in ordered]
        for key in ordered:
            self._add_row(key, key in checked)

    def _add_row(self, key, checked):
        row = QWidget()
        row.setObjectName(f"logo_source_row_{key}")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(6)
        num = QLabel("")
        num.setObjectName("logo_source_num")
        num.setFixedWidth(16)
        num.setStyleSheet(AppStyles.settings_hint_style())
        check = QCheckBox(self._labels[key])
        check.setObjectName(f"logo_source_check_{key}")
        check.setChecked(checked)
        up = QPushButton("↑")
        up.setObjectName("logo_source_up")
        up.setToolTip(self._tr("move_up", "上移"))
        down = QPushButton("↓")
        down.setObjectName("logo_source_down")
        down.setToolTip(self._tr("move_down", "下移"))
        # 对话框全局 QSS 给 QPushButton 设了 min-width/padding，会把这几个行内小按钮撑到 90 多像素；
        # 这里用带 id 的更高优先级规则恢复成 24px 宽，并留 2px 上下内边距给字形。
        for btn, btn_name in ((up, "logo_source_up"), (down, "logo_source_down")):
            # selfStyled：主题管理器会遍历子控件重设 QPushButton 样式，
            # 不跳过的话会把这里的尺寸规则冲掉，按钮又变回 90 多像素宽。
            btn.setProperty('selfStyled', True)
            btn.setStyleSheet(
                f"QDialog QPushButton#{btn_name} {{ min-width: 24px; max-width: 24px;"
                " padding: 2px 0px; font-size: 12px; }")
            btn.setFixedWidth(24)
            _fit_button_text_height(btn)
            _defer_fit_button_text_height(btn)
        row_layout.addWidget(num)
        row_layout.addWidget(check, 1)
        row_layout.addWidget(up)
        row_layout.addWidget(down)
        info = {'widget': row, 'key': key, 'check': check,
                'up': up, 'down': down, 'num': num}
        self._rows.append(info)
        self._layout.addWidget(row)
        up.clicked.connect(lambda _=False, r=info: self._move(r, -1))
        down.clicked.connect(lambda _=False, r=info: self._move(r, 1))
        self._sync()

    def _sync(self):
        """刷新序号与首末行的移动按钮可用状态。"""
        for i, info in enumerate(self._rows):
            info['num'].setText(str(i + 1))
            info['up'].setEnabled(i > 0)
            info['down'].setEnabled(i < len(self._rows) - 1)

    def _move(self, info, delta):
        i = self._rows.index(info)
        j = i + delta
        if not 0 <= j < len(self._rows):
            return
        self._rows.insert(j, self._rows.pop(i))
        for info_row in self._rows:
            self._layout.removeWidget(info_row['widget'])
        for info_row in self._rows:
            self._layout.addWidget(info_row['widget'])
        self._sync()
        info['check'].setFocus()

    def ordered_keys(self):
        """当前勾选的来源，按行序（即兜底优先级）返回。"""
        return [r['key'] for r in self._rows if r['check'].isChecked()]

    def reset(self):
        """恢复默认：按固定顺序排列，除规则模板外全部勾选。"""
        by_key = {r['key']: r for r in self._rows}
        self._rows = [by_key[k] for k in self._labels if k in by_key]
        for info in self._rows:
            self._layout.removeWidget(info['widget'])
        for info in self._rows:
            self._layout.addWidget(info['widget'])
            info['check'].setChecked(info['key'] != 'rule')
        self._sync()


class SettingsSourceSectionsMixin:
    """设置对话框的来源分区，由 SettingsFileOperations 继承。"""

    def _build_logo_section(self, tr):
        """台标来源：整行卡片。左侧有序来源行，右侧规则模板与缓存清理。"""
        from services.logo_resolver import (
            SOURCE_LABELS, SOURCE_ORDER, get_logo_resolver,
        )

        resolver = get_logo_resolver()
        settings = resolver.get_settings()
        enabled = list(settings['order'])
        template = settings['rule_template']

        group = self._settings_card(tr("logo_source_settings", "台标来源"))
        layout = QVBoxLayout()
        layout.setContentsMargins(10, 4, 10, 6)
        layout.setContentsMargins(8, 4, 8, 6)
        layout.setSpacing(4)

        hint = QLabel(tr(
            "logo_source_hint",
            "只勾一个＝固定用该来源；勾多个＝按顺序逐级兜底。"
            "本地来源读程序 img 或配置 logos 下的同名图片。"
        ))
        hint.setWordWrap(True)
        hint.setObjectName("settingsHint")
        hint.setStyleSheet(AppStyles.settings_hint_style())
        layout.addWidget(hint)

        body = QHBoxLayout()
        body.setSpacing(12)

        # 左：四行来源。上移/下移按钮放在各自行尾，和行是一体的
        left = QVBoxLayout()
        left.setSpacing(2)
        order_label = self._settings_section_label(
            tr("logo_source_order", "来源顺序（上移/下移调整兜底优先级）"))
        left.addWidget(order_label)
        rows_widget = _LogoSourcesWidget(
            labels={s: tr(f"logo_source_{s}", SOURCE_LABELS[s]) for s in SOURCE_ORDER},
            order=enabled,
            checked={s for s in enabled if s != 'rule' or bool(template.strip())},
            tr=tr,
        )
        left.addWidget(rows_widget)
        left.addStretch()

        # 右：规则模板与缓存清理
        right = QVBoxLayout()
        right.setSpacing(4)
        rule_label = self._settings_section_label(
            tr("logo_rule_template_title", "规则模板"))
        right.addWidget(rule_label)
        rule_edit = QLineEdit()
        rule_edit.setObjectName("logo_rule_template_edit")
        rule_edit.setText(template)
        rule_edit.setPlaceholderText("https://example.com/[name].png")
        right.addWidget(rule_edit)
        rule_hint = QLabel(tr(
            "logo_rule_hint",
            "[name] 会替换为频道名；404 或空内容自动切到下一级，失败会记住。"
        ))
        rule_hint.setWordWrap(True)
        rule_hint.setObjectName("settingsHint")
        rule_hint.setStyleSheet(AppStyles.settings_hint_style())
        right.addWidget(rule_hint)
        clear_btn = QPushButton(tr("clear_logo_cache", "清空台标缓存"))
        clear_btn.setObjectName("logo_clear_cache_btn")
        # 以前写死 24px，比 QSS 内边距 + 中文字形所需高度还矮，文字上下被裁；
        # 改由字体行高和样式内边距算出高度，显示后再校正一次。
        _fit_button_text_height(clear_btn)
        _defer_fit_button_text_height(clear_btn)
        right.addWidget(clear_btn, 0, Qt.AlignmentFlag.AlignLeft)
        right.addStretch()

        body.addLayout(left, 3)
        body.addLayout(right, 2)
        layout.addLayout(body)

        def _clear_cache():
            resolver.clear_cache()
            service = getattr(self.window, '_logo_cache_service', None)
            if service is not None:
                try:
                    service.clear()
                except Exception as e:
                    logger.debug(f"清空台标图片缓存失败: {e}")
            stats = resolver.cache_stats()
            self._show_logo_cache_cleared(tr, stats)

        clear_btn.clicked.connect(_clear_cache)

        group.setLayout(layout)
        return group

    def _show_logo_cache_cleared(self, tr, stats):
        message = tr(
            "logo_cache_cleared",
            "台标缓存已清空（解析记录 {channels} 条，失败地址 {failed} 个）。"
        ).format(channels=stats.get('channels', 0), failed=stats.get('failed_urls', 0))
        try:
            self.window.status_bar_show_message(message, 5000)
        except Exception:
            QMessageBox.information(self.window, tr("logo_source_settings", "台标来源"), message)

    def _build_subscription_section(self, tr, source_type, playback=True):
        if source_type == 'playlist':
            title_key = "playlist_subscription"
            title_default = "Subscription Sources"
            sources_label_key = "playlist_sources"
            sources_label_default = "Subscription sources (click to activate):"
            list_obj_name = "__settings_playlist_list__"
            interval_obj_name = "playlist_interval_combo"
            config_section = 'PlaylistSources'
            url_placeholder_key = "enter_playlist_url"
            url_placeholder_default = "Enter subscription source URL"
            widget_prefix = 'playlist_'
        else:
            title_key = "epg_subscription"
            title_default = "EPG Subscription (all sources will be merged)"
            sources_label_key = "epg_sources"
            sources_label_default = "EPG Sources:"
            list_obj_name = "__settings_epg_list__"
            interval_obj_name = "epg_interval_combo"
            config_section = 'EPGSources'
            url_placeholder_key = "enter_epg_url"
            url_placeholder_default = "Enter EPG URL"
            widget_prefix = 'epg_'

        group = self._settings_card(tr(title_key, title_default))
        layout = QVBoxLayout()
        layout.setContentsMargins(8, 4, 8, 6)
        layout.setSpacing(4)

        sources_label = QLabel(tr(sources_label_key, sources_label_default))
        # 长标签允许换行，否则它的文本宽度会顶住整列，窄窗口下把整页撑出横向滚动条
        sources_label.setWordWrap(True)
        list_widget = QListWidget()
        list_widget.setObjectName(list_obj_name)
        # 列表固定高度，内部滚动；不再按内容把整页撑高
        list_widget.setFixedHeight(self._sx(92))
        list_widget.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        add_btn = QPushButton(tr("add_source", "+ Add Source"))
        remove_btn = QPushButton(tr("remove_source", "- Remove Selected"))

        input_widget = QWidget()
        input_layout = QVBoxLayout(input_widget)
        input_layout.setContentsMargins(0, 0, 0, 0)
        input_layout.setSpacing(4)

        new_url_edit = QLineEdit()
        new_url_edit.setPlaceholderText(tr(url_placeholder_key, url_placeholder_default))
        new_name_edit = QLineEdit()
        new_name_edit.setPlaceholderText(tr("enter_source_name", "Source name (optional)"))

        # URL 与名称各占一行：以前挤在同一行，两列并排时 URL 只剩几十像素，几乎没法输入
        url_label = QLabel("URL:")
        url_label.setFixedWidth(self._sx(38))
        url_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        url_row = QHBoxLayout()
        url_row.setSpacing(4)
        url_row.addWidget(url_label)
        url_row.addWidget(new_url_edit, 1)
        name_label = QLabel(tr("source_name_short", "Name:"))
        name_label.setFixedWidth(self._sx(38))
        name_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        name_row = QHBoxLayout()
        name_row.setSpacing(4)
        name_row.addWidget(name_label)
        name_row.addWidget(new_name_edit, 1)
        input_layout.addLayout(url_row)
        input_layout.addLayout(name_row)

        interval_label = QLabel(tr("update_interval_colon", "Update interval (minutes):"))
        interval_combo = QComboBox()
        interval_combo.setObjectName(interval_obj_name)
        interval_combo.addItems(["15", "30", "60", "120", "240", "480", "720"])
        interval_combo.setFixedWidth(self._sx(76))

        if self.window.config and not playback:
            interval_value = self.window.config.get_value(config_section, 'update_interval', '60')
            idx = interval_combo.findText(interval_value)
            if idx >= 0:
                interval_combo.setCurrentIndex(idx)

        # 增删按钮贴在列表右侧竖排，既固定了操作位置，也不再横向撑宽整张卡片
        list_row = QHBoxLayout()
        list_row.setSpacing(6)
        list_row.addWidget(list_widget, 1)
        btn_col = QVBoxLayout()
        btn_col.setSpacing(4)
        btn_col.addWidget(add_btn)
        btn_col.addWidget(remove_btn)
        btn_col.addStretch(1)
        list_row.addLayout(btn_col)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(6)
        if not playback:
            bottom_row.addWidget(interval_label)
            bottom_row.addWidget(interval_combo)
        bottom_row.addStretch(1)

        layout.addWidget(sources_label)
        layout.addLayout(list_row)
        layout.addWidget(input_widget)
        layout.addLayout(bottom_row)

        group.setLayout(layout)

        self.window.__dict__[f'{widget_prefix}list_widget'] = list_widget
        self.window.__dict__[f'{widget_prefix}new_url_edit'] = new_url_edit
        self.window.__dict__[f'{widget_prefix}new_name_edit'] = new_name_edit
        self.window.__dict__[f'_{widget_prefix}add_btn'] = add_btn
        self.window.__dict__[f'_editing_{widget_prefix}index'] = -1

        return {
            'group': group,
            'list_widget': list_widget,
            'add_btn': add_btn,
            'remove_btn': remove_btn,
            'new_url_edit': new_url_edit,
            'new_name_edit': new_name_edit,
        }

    def _connect_subscription_signals(self, playlist_section, epg_section):
        ui = self.window.subscription_ui_ctrl
        if not ui:
            return

        playlist_section['add_btn'].clicked.connect(lambda: ui.add_or_update_playlist_source())
        playlist_section['remove_btn'].clicked.connect(lambda: ui.remove_selected_playlist_source())
        playlist_section['list_widget'].itemClicked.connect(lambda item: ui.activate_playlist_source(item))
        playlist_section['list_widget'].itemDoubleClicked.connect(lambda item: ui.edit_playlist_source(item))

        epg_section['add_btn'].clicked.connect(lambda: ui.add_or_update_epg_source())
        epg_section['remove_btn'].clicked.connect(lambda: ui.remove_selected_epg_source())
        epg_section['list_widget'].itemDoubleClicked.connect(lambda item: ui.edit_epg_source(item))
