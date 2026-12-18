"""设置页各分区共用的控件样式小工具。

这些静态方法被外观/播放/网络/订阅等分区共用，单独成模块避免各分区互相依赖。
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


class SettingsSectionsCommonMixin:
    """设置页各分区共用的控件样式小工具，由 SettingsFileOperations 继承。"""

    @staticmethod
    def _shrink_combo(combo):
        """让下拉框的最小宽度不再由最长选项文字决定。

        协议/高级视频里不少选项说明很长（如带括号的 passthrough 说明），
        QComboBox 默认按最长项撑最小宽度，三列并排时会横向溢出；这里改成
        按最小内容长度计算，列变窄时由下拉框自身省略显示，选中值仍完整。
        """
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(0)

    @staticmethod
    def _sx(px):
        """设置页里的固定尺寸统一按界面缩放换算，125%/150% 下不挤字。"""
        from ui import typography
        return typography.scale_px(px)

    @staticmethod
    def _form_label(text):
        """表单行标签：允许换行，窄列时最小宽度可压缩。"""
        label = QLabel(text)
        label.setObjectName("settingsFieldLabel")
        label.setWordWrap(True)
        return label

    @staticmethod
    def _settings_card(title):
        """设置页统一的分组卡片（圆角、描边、标题层级由主题统一给出）。"""
        group = QGroupBox(title)
        group.setObjectName("settingsCard")
        return group

    @staticmethod
    def _settings_section_label(text):
        """卡片内的分组小标题（如「来源顺序」「规则模板」）。"""
        label = QLabel(text)
        label.setObjectName("settingsSectionLabel")
        return label

    @staticmethod
    def _settings_form(group=None):
        """设置页统一的表单布局：行距、边距、标签对齐与控件基线一致。

        传入 group 时直接作为该分组的布局；不传则返回可嵌套的子布局。
        """
        form = QFormLayout(group) if group is not None else QFormLayout()
        form.setContentsMargins(8, 0, 8, 2)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(3)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        return form

    @staticmethod
    def _settings_box(group):
        """设置页统一的分组内容布局（纵向）：紧凑但不贴边。"""
        box = QVBoxLayout(group)
        box.setContentsMargins(8, 0, 8, 2)
        box.setSpacing(4)
        return box

    @staticmethod
    def _normalize_settings_controls(page):
        """统一设置页控件高度：输入框、下拉、数字框、按钮都按同一基准。"""
        from PySide6.QtWidgets import QAbstractSpinBox
        from ui import typography
        field_h = typography.scale_px(34)
        button_h = typography.scale_px(32)
        for edit in page.findChildren(QLineEdit):
            if isinstance(edit.parent(), QAbstractSpinBox):
                continue
            edit.setFixedHeight(field_h)
        for combo in page.findChildren(QComboBox):
            combo.setProperty('settingsControl', True)
            combo.setFixedHeight(field_h)
        for spin in page.findChildren(QSpinBox):
            spin.setProperty('settingsControl', True)
            spin.setFixedHeight(field_h)
            spin.setMaximumWidth(typography.scale_px(120))
        for button in page.findChildren(QPushButton):
            if button.property('selfStyled'):
                continue
            button.setFixedHeight(button_h)

    @staticmethod
    def _combo_row(combo, max_width=240):
        """让下拉框按内容长度取宽，不再被 QFormLayout 拉满整行。

        外观页的下拉选项文字都不长，撑满整行既空又难看；这里用一段
        stretch 吃掉剩余宽度，下拉框自身保持内容宽度并设置上限。
        """
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        combo.setMaximumWidth(max_width)
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        line.addWidget(combo)
        line.addStretch(1)
        return row

    @staticmethod
    def _compact_field(label_text, control):
        """把「标签 + 控件」压成一行，供两列紧凑网格使用。"""
        field = QWidget()
        row = QHBoxLayout(field)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        label = QLabel(label_text)
        label.setObjectName("settingsFieldLabel")
        label.setWordWrap(True)
        row.addWidget(label)
        row.addWidget(control, 1)
        return field

    @staticmethod
    def _compact_grid(group):
        """两列紧凑网格：每行放两个「标签+控件」，行距压到最小。"""
        grid = QGridLayout(group)
        grid.setContentsMargins(4, 0, 4, 2)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(2)
        return grid

    @staticmethod
    def _add_form_row_with_desc(layout, label_text, widget, desc_text):
        """在 QFormLayout 中添加一行，参数说明放进 tooltip。

        过去说明文字独占一行，一个参数占两行高度，整页很容易被撑到要滚动；
        现在说明挂在标签与控件上，鼠标悬停即可看全，既不删内容也不缩小字号。
        """
        label = QLabel(label_text)
        # 允许换行后，标签的最小宽度不再等于整句话宽度，窄列也能压缩
        label.setWordWrap(True)
        if desc_text:
            widget.setToolTip(desc_text)
            label.setToolTip(desc_text)
        layout.addRow(label, widget)
