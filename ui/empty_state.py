"""列表空态的统一样式与布局。

EPG 面板与频道列表过去各用一套做法：EPG 手工 ``adjustSize()+setGeometry``
在列表上叠加，频道列表则把标签塞进布局底部。前者在面板变宽/变窄后不会
重新定位，导致文案被裁到左边缘；后者则贴在右下角。两处因此永远对不齐。

这里用同一个 ``EmptyStateLabel``：作为列表子控件居中叠加，监听父控件尺寸
变化自动重排，宽度不足时换行而不是被裁掉。调用方只需要 ``setText()`` /
``show()`` / ``hide()``；需要主操作时用 ``set_actions()``，需要地址输入与
引导小字时用 ``set_url_form()`` / ``set_hint()``（三者会收进同一张卡片）。

注意：动作按钮/输入框都是本标签的子控件，父控件会把子控件裁剪到自身矩形，
所以 ``relayout()`` 必须把标签高度算成「文案 + 卡片」的总高，
只按文案高度定高会让按钮落在标签矩形之外，永远显示不出来。
"""

import html

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)


class EmptyStateLabel(QLabel):
    """居中叠加在列表上的空态标签，随列表尺寸自动重排。"""

    _MARGIN = 12
    _ACTION_GAP = 8
    _BLOCK_GAP = 10
    _URL_INPUT_MIN_W = 120

    def __init__(self, parent, text=''):
        super().__init__(parent)
        self._anchor = parent
        self._action_bar = None
        self._card = None
        self._card_layout = None
        self._url_row = None
        self._url_input = None
        self._url_button = None
        self._hint_label = None
        self._links_label = None
        self._links = []
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.setStyleSheet(self._style())
        parent.installEventFilter(self)
        self.setText(text)
        self.hide()

    # ------------------------------------------------------------------
    # 内容构建
    # ------------------------------------------------------------------

    def set_actions(self, actions):
        """在空态文案下方挂一排主操作按钮：[('文案', 回调), ...]。"""
        if self._action_bar is not None:
            if self._card_layout is not None:
                self._card_layout.removeWidget(self._action_bar)
            self._action_bar.setParent(None)
            self._action_bar.deleteLater()
            self._action_bar = None
        actions = list(actions or [])
        if not actions:
            self.relayout()
            return
        host = self._card if self._card is not None else self
        bar = QWidget(host)
        # 纵向排列：频道列表面板只有 200~300px 宽，横排会把中文按钮文字挤掉
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(self._ACTION_GAP)
        for text, callback in actions:
            button = QPushButton(text, bar)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet(self._button_style())
            button.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            button.clicked.connect(callback)
            layout.addWidget(button)
        bar.adjustSize()
        bar.show()
        self._action_bar = bar
        if self._card_layout is not None:
            # 顺序固定为「地址输入 → 操作按钮 → 引导小字」
            index = self._card_layout.indexOf(self._hint_label) if self._hint_label else -1
            if index >= 0:
                self._card_layout.insertWidget(index, bar)
            else:
                self._card_layout.addWidget(bar)
        self.relayout()

    def set_url_form(self, placeholder, submit_text, callback):
        """在卡片里放一个地址输入框 + 提交按钮（空态直接粘地址加订阅源）。"""
        card = self._ensure_card()
        row = QWidget(card)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        edit = QLineEdit(row)
        edit.setPlaceholderText(placeholder)
        edit.setClearButtonEnabled(True)
        edit.setMinimumWidth(self._URL_INPUT_MIN_W)
        edit.setMinimumHeight(28)
        edit.setStyleSheet(self._input_style())
        layout.addWidget(edit, 1)

        button = QPushButton(submit_text, row)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMinimumHeight(28)
        button.setStyleSheet(self._button_style())
        layout.addWidget(button, 0)

        def _submit(_checked=False, cb=callback, field=edit):
            text = (field.text() or '').strip()
            if text:
                cb(text)

        button.clicked.connect(_submit)
        edit.returnPressed.connect(_submit)

        self._card_layout.addWidget(row)
        self._url_row, self._url_input, self._url_button = row, edit, button
        self.relayout()
        return edit

    def set_hint(self, text, callback=None):
        """卡片下方一行小字；给回调时可点击跳到对应入口。"""
        card = self._ensure_card()
        label = QLabel(text, card)
        label.setWordWrap(True)
        label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        label.setStyleSheet(self._hint_style())
        if callback is not None:
            label.setCursor(Qt.CursorShape.PointingHandCursor)

            def _clicked(event, cb=callback):
                if event.button() == Qt.MouseButton.LeftButton:
                    event.accept()
                    cb()

            label.mousePressEvent = _clicked
        self._card_layout.addWidget(label)
        self._hint_label = label
        self.relayout()
        return label

    def set_links(self, items):
        """卡片里一排次级文字入口：[('文案', 回调), ...]。

        用一行富文本链接而不是按钮：权重低于主操作、不撑高卡片，
        面板变窄时随文字自动换行，不会像横排按钮那样把字挤掉。
        """
        card = self._ensure_card()
        if self._links_label is None:
            label = QLabel(card)
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            label.setTextFormat(Qt.TextFormat.RichText)
            label.setOpenExternalLinks(False)
            label.linkActivated.connect(self._on_link_activated)
            index = self._card_layout.indexOf(self._hint_label) if self._hint_label else -1
            if index >= 0:
                self._card_layout.insertWidget(index, label)
            else:
                self._card_layout.addWidget(label)
            self._links_label = label
        self._links = list(items or [])
        self._render_links()
        self.relayout()

    def _render_links(self):
        if self._links_label is None:
            return
        if not self._links:
            self._links_label.hide()
            return
        from ui.styles import AppStyles
        accent = AppStyles.get_color('player_accent')
        hint = AppStyles.get_color('player_panel_hint')
        size = AppStyles.fs('caption')
        separator = f'<span style="color:{hint};"> · </span>'
        parts = [
            f'<a href="link:{index}" style="color:{accent}; text-decoration:none;">'
            f'{html.escape(text)}</a>'
            for index, (text, _callback) in enumerate(self._links)
        ]
        self._links_label.setStyleSheet(
            f'QLabel {{ color: {hint}; font-size: {size}px; background: transparent; }}')
        self._links_label.setText(separator.join(parts))
        self._links_label.show()

    def _on_link_activated(self, href):
        try:
            index = int(str(href).split(':', 1)[1])
        except (IndexError, TypeError, ValueError):
            return
        if 0 <= index < len(self._links):
            self._links[index][1]()

    def focus_url_input(self):
        """把焦点落到卡片里的地址输入框（首启提示条点击用）。"""
        if self._url_input is None:
            return
        self.show()
        self.raise_()
        self.relayout()
        edit = self._url_input

        def _focus():
            edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
            edit.selectAll()

        # 刚切回页签时输入框还没完成显示，列表也会把焦点抢回去，延后一帧再给焦点
        QTimer.singleShot(60, edit, _focus)

    def _ensure_card(self):
        if self._card is not None:
            return self._card
        card = QFrame(self)
        card.setObjectName('emptyStateCard')
        card.setStyleSheet(self._card_style())
        layout = QVBoxLayout(card)
        layout.setContentsMargins(8, 12, 8, 12)
        layout.setSpacing(self._ACTION_GAP)
        self._card = card
        self._card_layout = layout
        return card

    # ------------------------------------------------------------------
    # 样式
    # ------------------------------------------------------------------

    @staticmethod
    def _style():
        from ui.styles import AppStyles
        return AppStyles.player_empty_label_style()

    @staticmethod
    def _card_style():
        from ui.styles import AppStyles
        return AppStyles.player_empty_state_card_style()

    @staticmethod
    def _hint_style():
        from ui.styles import AppStyles
        return AppStyles.player_empty_state_hint_style()

    @staticmethod
    def _button_style():
        from ui.styles import AppStyles
        return AppStyles.common_button_style()

    @staticmethod
    def _input_style():
        from ui.styles import AppStyles
        return AppStyles.player_search_input_style()

    def refresh_style(self):
        """主题切换后刷新空态字号与颜色。"""
        self.setStyleSheet(self._style())
        if self._card is not None:
            self._card.setStyleSheet(self._card_style())
        if self._hint_label is not None:
            self._hint_label.setStyleSheet(self._hint_style())
        if self._links_label is not None:
            self._render_links()
        if self._action_bar is not None:
            for button in self._action_bar.findChildren(QPushButton):
                button.setStyleSheet(self._button_style())
        if self._url_button is not None:
            self._url_button.setStyleSheet(self._button_style())
        if self._url_input is not None:
            self._url_input.setStyleSheet(self._input_style())
        self.relayout()

    # ------------------------------------------------------------------
    # 布局
    # ------------------------------------------------------------------

    def eventFilter(self, obj, event):
        if obj is self._anchor and event.type() == QEvent.Type.Resize:
            self.relayout()
        return False

    def setText(self, text):  # noqa: N802 - 保持 Qt 命名
        super().setText(text)
        self.relayout()

    def showEvent(self, event):
        super().showEvent(event)
        self.relayout()
        self.raise_()

    def _content_widgets(self):
        """文字下方需要一起排布的控件：优先整张卡片，否则单排按钮。"""
        if self._card is not None:
            return [self._card]
        if self._action_bar is not None:
            return [self._action_bar]
        return []

    def relayout(self):
        if self._anchor is None:
            return
        avail_w = max(0, self._anchor.width() - self._MARGIN * 2)
        avail_h = max(0, self._anchor.height() - self._MARGIN * 2)
        if avail_w <= 0 or avail_h <= 0:
            return

        width = avail_w
        text_h = self.heightForWidth(width)
        if text_h <= 0:
            text_h = self.sizeHint().height()

        widgets = self._content_widgets()
        if self._card is not None and self._card in widgets:
            # 先定宽度并激活布局再量高度：卡片里的链接/小字按宽度换行，
            # 拿旧宽度量出来的高度会让卡片平白多出一行
            self._card.setGeometry(0, 0, avail_w, self._card.height())
            if self._links_label is not None and self._links_label.isVisible():
                # 富文本 QLabel 的 hasHeightForWidth() 不参与布局测高，
                # 换行后的真实高度要按卡片内容宽度自己算一次，否则会多出一行空白
                inner_w = max(0, avail_w - 16)
                self._links_label.setFixedHeight(self._links_label.heightForWidth(inner_w))
            if self._card.layout() is not None:
                self._card.layout().activate()
        block_h = 0
        if widgets:
            block_h = sum(w.sizeHint().height() for w in widgets)
            block_h += self._BLOCK_GAP
        total_h = min(text_h + block_h, avail_h)
        # 有卡片时文案靠上（卡片在文案下面），纯文案时保持整体居中
        self.setAlignment(
            Qt.AlignmentFlag.AlignHCenter
            | (Qt.AlignmentFlag.AlignTop if widgets else Qt.AlignmentFlag.AlignVCenter))
        x = (self._anchor.width() - width) // 2
        y = max(0, (self._anchor.height() - total_h) // 2)
        self.setGeometry(x, y, width, total_h)

        cursor_y = text_h + (self._BLOCK_GAP if widgets else 0)
        for widget in widgets:
            hint = widget.sizeHint()
            if widget is self._card:
                # 卡片铺满可用宽度：内容（地址行/按钮/链接）都按这份宽度排，
                # 否则卡片只按最宽子控件的 sizeHint 收缩，次级入口会被挤到换行
                widget_w = avail_w
            else:
                widget_w = min(max(hint.width(), 1), avail_w)
            widget_h = min(hint.height(), max(0, total_h - cursor_y))
            widget.setGeometry((width - widget_w) // 2, cursor_y, widget_w, widget_h)
            widget.show()
            widget.raise_()
            cursor_y += widget_h
