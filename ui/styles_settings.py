"""设置页视觉规范。

设置窗口的 6 个页签共用这一套尺寸与层级，避免每页各写一套 QSS：

* 分组卡片：圆角、描边、卡片底色与标题字号统一；
* 文字层级：组标题 14px/600，字段标签 12px，说明 11px 次级色；
* 底部操作栏：左「恢复默认」、右「取消 / 保存」，保存为主按钮；
* 状态文案：空闲态用次级色，不再用橙色加粗伪装成报错。

所有数值都写基准 px，由 ``ui.typography`` 的 QSS 拦截器按界面缩放换算，
125%/150% 下随整体等比放大。
"""
from ui.styles_base import StylesBase


class StylesSettings(StylesBase):
    """设置页专用样式（作为 AppStyles 的 mixin 使用）。"""

    # 视觉规范数值（基准 px）
    CARD_RADIUS = 8
    CONTROL_HEIGHT = 30

    @classmethod
    def _settings_colors(cls):
        colors = dict(cls._get_colors())
        # 说明文字用语义次级色（暗色 #aaa / 亮色 #555），
        # 不再复用 border.default（暗色 #555 在卡片上几乎看不清）。
        hint = colors.get('player_panel_secondary') or colors.get('window_text')
        colors['settings_hint'] = hint
        colors['settings_card_border'] = colors.get('mid')
        mode = cls._get_effective_color_mode()
        colors['settings_card_bg'] = (
            colors.get('player_panel') if mode == 'dark' else colors.get('base')
        ) or colors.get('alternate_base')
        return colors

    @classmethod
    def settings_card_style(cls) -> str:
        """分组卡片：统一圆角、描边、底色与标题层级。"""
        c = cls._settings_colors()
        ff = cls._get_style_font_family()
        border = c.get('frosted_border', c['settings_card_border']) \
            if cls._visual_style == 'frosted' else c['settings_card_border']
        return f"""
            QGroupBox {{
                background-color: {c['settings_card_bg']};
                border: 1px solid {border};
                border-radius: {cls.CARD_RADIUS}px;
                margin-top: 0px;
                padding-top: 26px;
                color: {c['window_text']};
            }}
            QGroupBox::title {{
                subcontrol-origin: padding;
                subcontrol-position: top left;
                left: 12px;
                top: 5px;
                padding: 0 4px;
                background-color: transparent;
                color: {c['window_text']};
                font-weight: 600;
                font-size: {cls.fs('title')}px;
                font-family: {ff};
            }}
            /* 列表在卡片里要给一层可辨的底和描边，空列表也看得出是列表 */
            QGroupBox QListWidget {{
                background-color: {c['base']};
                border: 1px solid {c['mid']};
                border-radius: {max(cls.CARD_RADIUS - 2, 4)}px;
                padding: 2px;
            }}
            /* 数字框内部的编辑框不要再套一层输入框边框/内边距，否则
               150% 缩放下会高于数字框本身、把文字裁掉。 */
            QGroupBox QSpinBox QLineEdit {{
                border: none;
                background: transparent;
                padding: 0px;
                min-height: 0px;
            }}
        """

    @classmethod
    def settings_label_style(cls, role: str) -> str:
        """设置页文字层级：字段标签 / 分组小标题 / 说明。"""
        c = cls._settings_colors()
        ff = cls._get_style_font_family()
        if role == 'settingsSectionLabel':
            size, weight, color = cls.fs('body'), 600, c['window_text']
        elif role == 'settingsHint':
            size, weight, color = cls.fs('caption'), 400, c['settings_hint']
        else:  # settingsFieldLabel
            size, weight, color = cls.fs('body'), 400, c['window_text']
        return f"""
            QLabel {{
                color: {color};
                font-size: {size}px;
                font-weight: {weight};
                font-family: {ff};
                background-color: transparent;
            }}
        """

    @classmethod
    def settings_hint_style(cls) -> str:
        return cls.settings_label_style('settingsHint')

    @classmethod
    def settings_primary_button_style(cls) -> str:
        """保存按钮：实心强调色，和普通按钮拉开主次。"""
        c = cls._settings_colors()
        ff = cls._get_style_font_family()
        on_accent = c.get('on_accent') or cls.COLOR_WHITE
        return f"""
            QPushButton {{
                background-color: {c['accent']};
                color: {on_accent};
                border: 1px solid {c['accent']};
                border-radius: {max(cls._get_style_border_radius(), 6)}px;
                padding: 0 16px;
                min-width: 76px;
                min-height: {cls.CONTROL_HEIGHT}px;
                font-size: {cls.fs('body')}px;
                font-weight: 600;
                font-family: {ff};
            }}
            QPushButton:hover {{
                background-color: {c['accent_hover']};
                border-color: {c['accent_hover']};
            }}
            QPushButton:pressed {{
                background-color: {c['accent_pressed']};
                border-color: {c['accent_pressed']};
            }}
            QPushButton:focus {{
                border: 2px solid {on_accent};
            }}
            QPushButton:disabled {{
                background-color: {c['mid']};
                border-color: {c['mid']};
                color: {c.get('disabled_text', c['settings_hint'])};
            }}
        """

    @classmethod
    def settings_footer_style(cls) -> str:
        """底部操作栏：固定落脚点，和内容区用一条分隔线分开。"""
        c = cls._settings_colors()
        return f"""
            QWidget#settingsFooter {{
                background-color: {c['settings_card_bg']};
                border-top: 1px solid {c['settings_card_border']};
                border-bottom-left-radius: {cls.CARD_RADIUS}px;
                border-bottom-right-radius: {cls.CARD_RADIUS}px;
            }}
        """

    @classmethod
    def settings_spin_box_style(cls) -> str:
        """数字输入：收紧上下内边距与步进键，和同行输入框保持同一高度。

        内部编辑框已在 theme_manager 里跳过普通输入框样式，这里只负责
        数字框本身；上下内边距必须为 0，否则缩放后编辑框会被顶出控件。
        """
        c = cls._settings_colors()
        ff = cls._get_style_font_family()
        r = cls._get_style_border_radius()
        inp_dec = cls._style_input_decoration(c)
        inp_focus = cls._style_input_decoration(c, focus=True)
        inp_disabled = cls._style_input_decoration(c, disabled=True)
        return f"""
            QSpinBox {{
                color: {c['window_text']};
                {inp_dec}
                padding: 0px 22px 0px 6px;
                font-size: {cls.fs('body')}px;
                font-family: {ff};
                min-height: {cls.CONTROL_HEIGHT}px;
            }}
            QSpinBox:focus {{
                {inp_focus}
            }}
            QSpinBox:disabled {{
                {inp_disabled}
            }}
            QSpinBox::up-button, QSpinBox::down-button {{
                width: 16px;
                border: none;
                border-left: 1px solid {c['mid']};
                background-color: {c['button']};
                min-width: 0;
                min-height: 0;
                padding: 0;
            }}
            QSpinBox::up-button {{
                subcontrol-origin: border;
                subcontrol-position: right top;
                border-top-right-radius: {r}px;
            }}
            QSpinBox::down-button {{
                subcontrol-origin: border;
                subcontrol-position: right bottom;
                border-bottom-right-radius: {r}px;
            }}
            QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
                background-color: {c['accent']};
            }}
            QSpinBox::up-button:pressed, QSpinBox::down-button:pressed {{
                background-color: {c['accent_pressed']};
            }}
            QSpinBox::up-arrow {{
                image: url({cls._get_spin_up_image(c['window_text'])});
                width: 8px;
                height: 5px;
            }}
            QSpinBox::down-arrow {{
                image: url({cls._get_spin_down_image(c['window_text'])});
                width: 8px;
                height: 5px;
            }}
        """

    @classmethod
    def settings_status_style(cls, state: str = 'idle') -> str:
        """状态文案：空闲态是普通说明色，只有运行/失败才用状态色。"""
        c = cls._settings_colors()
        if state == 'ok':
            color, weight = c.get('success', '#4CAF50'), 600
        elif state == 'error':
            color, weight = c.get('error', '#f44336'), 600
        else:
            color, weight = c['settings_hint'], 400
        return (f"color: {color}; font-weight: {weight}; "
                f"font-size: {cls.fs('body')}px; background: transparent;")
