"""扫描窗口用到的独立控件：失焦归零事件过滤器、URL 范围输入框、失败原因对话框。

从 ui/dialogs/scan_channel_dialog.py 原样搬出，供扫描窗口与批量整理复用。
"""

from PySide6 import QtCore, QtGui, QtWidgets


class _HomeOnFocusOut(QtCore.QObject):
    """事件过滤器：输入框失去焦点时将光标移到开头，使长文本从起始位置显示"""

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Type.FocusOut:
            if isinstance(obj, QtWidgets.QLineEdit):
                obj.setCursorPosition(0)
            elif isinstance(obj, QtWidgets.QPlainTextEdit):
                cursor = obj.textCursor()
                cursor.movePosition(QtGui.QTextCursor.MoveOperation.Start)
                obj.setTextCursor(cursor)
        return False


class UrlRangeInputWidget(QtWidgets.QWidget):
    """URL 范围输入组件：多行文本编辑 + 历史下拉。

    替代 QComboBox，支持长 URL 自动换行显示，方便查看和修改。
    兼容 QComboBox 的常用 API：currentText/setCurrentText/addItems/clear/count/itemText。
    兼容 QLineEdit 的 editingFinished 信号和 setCursorPosition。
    """

    editingFinished = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._history = []  # 历史 URL 列表
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.text_edit = QtWidgets.QPlainTextEdit()
        self.text_edit.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.text_edit.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.text_edit.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        from utils.general_utils import setup_i18n_context_menu
        setup_i18n_context_menu(self.text_edit)
        layout.addWidget(self.text_edit)

        self._dropdown_btn = QtWidgets.QToolButton()
        self._dropdown_btn.setArrowType(QtCore.Qt.ArrowType.DownArrow)
        self._dropdown_btn.setFixedWidth(22)
        self._dropdown_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self._dropdown_btn.clicked.connect(self._show_history_popup)
        layout.addWidget(self._dropdown_btn)

        # 代理 editingFinished：焦点丢失或 Ctrl+Enter 时触发
        self.text_edit.focusOutEvent = self._on_focus_out

    def _on_focus_out(self, event):
        self.editingFinished.emit()
        # 调用原始 focusOutEvent
        QtWidgets.QPlainTextEdit.focusOutEvent(self.text_edit, event)

    def keyPressEvent(self, event):
        # Ctrl+Enter 触发 editingFinished（方便用户确认输入完成）
        if event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier \
                and event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
            self.editingFinished.emit()
            event.accept()
        else:
            super().keyPressEvent(event)

    # ---- QComboBox 兼容 API ----
    def currentText(self) -> str:
        return self.text_edit.toPlainText().strip()

    def setCurrentText(self, text: str):
        self.text_edit.setPlainText(text)
        self.setCursorPosition(0)

    def addItems(self, items):
        for item in items:
            if item and item not in self._history:
                self._history.append(item)

    def clear(self):
        self._history.clear()
        self.text_edit.clear()

    def count(self) -> int:
        return len(self._history)

    def itemText(self, i: int) -> str:
        return self._history[i] if 0 <= i < len(self._history) else ""

    # ---- QLineEdit 兼容 API ----
    def setCursorPosition(self, pos: int):
        cursor = self.text_edit.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.Start)
        self.text_edit.setTextCursor(cursor)

    def setStyleSheet(self, style: str):
        self.text_edit.setStyleSheet(style)

    # ---- 历史下拉 ----
    def _show_history_popup(self):
        if not self._history:
            return
        menu = QtWidgets.QMenu(self)
        try:
            from ui.styles import AppStyles
            menu.setStyleSheet(AppStyles.common_menu_style())
        except Exception as e:
            logger.debug(f"_show_history_popup: {e}")
        for url in self._history[-50:]:  # 最多显示 50 条
            action = menu.addAction(url if len(url) <= 120 else url[:117] + "...")
            action.setToolTip(url)
            action.triggered.connect(lambda checked, u=url: self._on_history_selected(u))
        btn_rect = self._dropdown_btn.rect()
        menu.exec(self._dropdown_btn.mapToGlobal(QtCore.QPoint(0, btn_rect.height())))
        menu.deleteLater()

    def _on_history_selected(self, url: str):
        self.text_edit.setPlainText(url)
        self.setCursorPosition(0)
        self.editingFinished.emit()


class _FailureReasonDialog(QtWidgets.QDialog):
    """失败原因明细：按原因分组，URL 列表按需分页加载。

    无效账本可能有上万条记录，全部塞进控件会卡死界面；这里默认每组只
    渲染第一页，用户点击「加载更多」再追加下一页。
    """

    PAGE_SIZE = 200

    def __init__(self, groups, total, *, title, note, tr, parent=None):
        super().__init__(parent)
        self._tr = tr
        self._state = {}
        self.setWindowTitle(f"{title} ({total})")
        self.resize(760, 520)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        note_label = QtWidgets.QLabel(note)
        note_label.setWordWrap(True)
        layout.addWidget(note_label)

        self.tree = QtWidgets.QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels([
            tr('failure_reason_reason_col', '原因'),
            tr('failure_reason_count_col', '数量'),
        ])
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        header = self.tree.header()
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)

        for group in groups:
            item = QtWidgets.QTreeWidgetItem([group['label'], str(group['count'])])
            item.setChildIndicatorPolicy(
                QtWidgets.QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator
            )
            self.tree.addTopLevelItem(item)
            self._state[id(item)] = {
                'item': item,
                'group': group,
                'offset': 0,
                'more_item': None,
            }

        self.tree.itemExpanded.connect(self._on_item_expanded)
        self.tree.itemClicked.connect(self._on_item_clicked)
        layout.addWidget(self.tree, 1)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        close_btn = QtWidgets.QPushButton(tr('close_button', 'Close'))
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _on_item_expanded(self, item):
        info = self._state.get(id(item))
        if info and item.childCount() == 0:
            self._load_page(info)

    def _on_item_clicked(self, item, column):
        if item.data(0, QtCore.Qt.ItemDataRole.UserRole) != 'more':
            return
        parent = item.parent()
        info = self._state.get(id(parent)) if parent is not None else None
        if info:
            self._load_page(info)

    def _load_page(self, info):
        if info['more_item'] is not None:
            index = info['item'].indexOfChild(info['more_item'])
            if index >= 0:
                info['item'].removeChild(info['more_item'])
            info['more_item'] = None

        urls = info['group']['urls']
        start = info['offset']
        end = min(start + self.PAGE_SIZE, len(urls))
        for url in urls[start:end]:
            child = QtWidgets.QTreeWidgetItem([url, ''])
            child.setToolTip(0, url)
            info['item'].addChild(child)
        info['offset'] = end

        remaining = len(urls) - end
        if remaining > 0:
            more = QtWidgets.QTreeWidgetItem([
                self._tr('failure_reason_more', '加载更多（还有 {count} 条）').format(count=remaining),
                '',
            ])
            more.setData(0, QtCore.Qt.ItemDataRole.UserRole, 'more')
            info['item'].addChild(more)
            info['more_item'] = more
