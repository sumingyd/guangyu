"""设置/主窗口的帮助入口：关于、日志目录、使用说明与其 Markdown 渲染。

使用说明正文 DEFAULT_USAGE_CONTENT 作为模块常量，由原模块再导出。
"""

import os
import re

from PySide6 import QtGui
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from core.log_manager import global_logger as logger
from ui.floating_dialog import FloatingDialog
from ui.styles import AppStyles
from ui.theme_manager import get_theme_manager


# 使用说明默认内容 —— 定义在模块级别便于维护
DEFAULT_USAGE_CONTENT = (
    '## 基本操作\n\n'
    '### 1. 打开频道列表\n'
    '- 点击"文件"菜单 → "打开频道列表"（Ctrl+O）\n'
    '- 支持 M3U、M3U8、TXT 格式\n'
    '- 也可将文件直接拖放到主窗口打开\n\n'
    '### 2. 播放频道\n'
    '- 在频道列表中**双击**频道开始播放\n'
    '- 底部控制面板：▶ 播放 / ▮▮ 暂停 / ■ 停止\n'
    '- 音量滑块调节音量，点击图标静音/取消静音\n'
    '- 倍速按钮切换播放速度，比例按钮切换画面比例\n'
    '- 全屏按钮或 F11 进入全屏\n'
    '- **↑ ↓** 键切换频道，**← →** 键快退/快进，**滚轮** 调整音量\n\n'
    '### 3. EPG 电子节目单\n'
    '- 左侧面板显示当前频道节目安排\n'
    '- 点击 ◀ / ▶ 切换日期查看节目\n'
    '- 进度条实时显示当前节目播放进度\n'
    '- 支持配置 EPG 数据源自动订阅更新\n'
    '- M3U 文件头中的 EPG 地址会自动加载\n\n'
    '### 4. 扫描整理\n'
    '- 工具菜单 → 扫描整理\n'
    '- 输入 IP 范围或流地址\n'
    '- 设置超时时间和线程数，支持追加扫描和重试\n'
    '- **搜索过滤**：输入框实时过滤频道名/URL/分组（Ctrl+F）\n'
    '- **右键菜单**：全选/反选/选有效/选无效/批量删除\n'
    '- 扫描完成后可使用**批量操作**：自动分类、清理名称、匹配台标\n'
    '- **Ctrl+S** 保存，**Ctrl+A** 全选，**Delete** 删除选中\n'
    '- 导出时可选择仅导出选中频道\n\n'
    '### 5. 验证频道\n'
    '- 批量检测频道有效性，显示延迟、分辨率等参数\n'
    '- 支持智能重试失败的项\n\n'
    '## 高级功能\n\n'
    '### 订阅设置\n'
    '- 工具菜单 → 订阅设置\n'
    '- 配置多个订阅源和 EPG 数据源\n\n'
    '### 频道映射\n'
    '- 工具菜单 → 频道映射管理器\n\n'
    '### 界面定制\n'
    '- **主题切换**：5 种主题即时切换\n'
    '- **语言切换**：中文 / English\n'
    '- E / L / M / Y 快捷键控制面板\n'
    '- Tab 切换 OSD 信息遮罩\n'
    '- F5 刷新界面，F11 全屏，Ctrl+Q 退出\n\n'
    '### 时移/回看\n'
    '- 支持多种回看类型：default / append / shift / flussonic / xc\n'
    '- 时间变量替换支持自定义格式和时区偏移\n'
)


class SettingsHelpMixin:
    """关于/日志目录/使用说明，由 SettingsFileOperations 继承。"""

    def show_about(self):
        from ui.dialogs.about_dialog import AboutDialog
        AboutDialog(self.window).exec()

    def open_log_directory(self):
        """用系统文件管理器打开日志目录（app.log / crash.log 所在位置）。"""
        import subprocess
        import sys
        from utils.app_paths import get_log_dir
        from core.log_manager import global_logger as _logger

        log_dir = get_log_dir()
        try:
            os.makedirs(log_dir, exist_ok=True)
        except OSError as e:
            _logger.warning(f"创建日志目录失败: {log_dir}: {e}")
            QMessageBox.warning(
                self.window,
                self._tr("log_directory_title", "日志目录"),
                self._tr("log_directory_create_failed",
                         "无法创建日志目录：\n{path}").format(path=log_dir))
            return

        try:
            if sys.platform == 'win32':
                subprocess.Popen(['explorer', os.path.normpath(log_dir)])
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', log_dir])
            else:
                subprocess.Popen(['xdg-open', log_dir])
        except OSError as e:
            _logger.warning(f"打开日志目录失败: {log_dir}: {e}")
            QMessageBox.information(
                self.window,
                self._tr("log_directory_title", "日志目录"),
                self._tr("log_directory_open_failed",
                         "无法自动打开文件管理器，请手动访问：\n{path}").format(path=log_dir))

    def show_usage_instructions(self):
        dialog = FloatingDialog(self.window, stay_on_top=False)
        tr = self._tr
        colors = AppStyles._get_colors()

        dialog.setWindowTitle(tr("usage_instructions_title", "Usage Instructions"))
        dialog.setMinimumSize(520, 460)
        dialog.resize(620, 560)
        dialog.setStyleSheet(AppStyles.dialog_style())

        main_layout = QVBoxLayout(dialog)
        main_layout.setContentsMargins(16, 14, 16, 12)
        main_layout.setSpacing(8)

        header_label = QLabel(tr("usage_instructions_title", "Usage Instructions"))
        header_label.setStyleSheet(
            f"font-size: 15px; font-weight: bold; color: {colors['accent']}; background-color: transparent; padding: 2px 0;"
        )
        main_layout.addWidget(header_label)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFixedHeight(1)
        sep.setStyleSheet(AppStyles.separator_line_style())
        main_layout.addWidget(sep)

        text_edit = QTextEdit()
        usage_content = tr("usage_content", "") or DEFAULT_USAGE_CONTENT
        text_edit.setHtml(self._convert_markdown_to_html(usage_content))
        text_edit.setReadOnly(True)
        text_edit.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        text_edit.setWordWrapMode(QtGui.QTextOption.WrapMode.WordWrap)
        text_edit.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        text_edit.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        text_edit.setStyleSheet(AppStyles.text_edit_info_style())
        main_layout.addWidget(text_edit, 1)

        button_layout = QHBoxLayout()
        button_layout.addStretch()
        close_btn = QPushButton(tr("close_button", "Close"))
        close_btn.setFixedSize(72, 28)
        close_btn.setStyleSheet(AppStyles.button_style())
        close_btn.clicked.connect(dialog.accept)
        button_layout.addWidget(close_btn)
        main_layout.addLayout(button_layout)

        if self.window._center_dialog_on_screen:
            self.window._center_dialog_on_screen(dialog)


        try:
            tm2 = get_theme_manager()
            tm2.register_window(dialog)
        except Exception:
            tm2 = None
        dialog.exec()
        if tm2:
            try:
                tm2.unregister_window(dialog)
            except Exception as e:
                logger.debug(f"注销窗口失败: {e}")

    @staticmethod
    def _convert_markdown_to_html(markdown):
        colors = AppStyles._get_colors()
        accent = colors['accent']
        text_color = colors['window_text']
        blocks = []
        current_list_items = []

        def flush_list():
            nonlocal current_list_items
            if current_list_items:
                items_html = ''.join(
                    f'<li>{item}</li>' for item in current_list_items
                )
                blocks.append(f'<ul>{items_html}</ul>')
                current_list_items = []

        for line in markdown.split('\n'):
            stripped = line.strip()
            if not stripped:
                flush_list()
                continue
            m = re.match(r'^## (.+)', stripped)
            if m:
                flush_list()
                blocks.append(f'<h2>{m.group(1)}</h2>')
                continue
            m = re.match(r'^### (.+)', stripped)
            if m:
                flush_list()
                blocks.append(f'<h3>{m.group(1)}</h3>')
                continue
            m = re.match(r'^- (.+)', stripped)
            if m:
                content = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', m.group(1))
                current_list_items.append(content)
                continue
            content = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', stripped)
            blocks.append(f'<p>{content}</p>')

        flush_list()

        body_html = '\n'.join(blocks)
        return f'''<html>
        <head>
            <style>
                body {{
                    font-family: {AppStyles._get_style_font_family()};
                    font-size: 13px;
                    line-height: 1.6;
                    color: {text_color};
                    background-color: transparent;
                    margin: 0;
                    padding: 0;
                }}
                h2 {{
                    color: {accent};
                    font-size: 14px;
                    font-weight: bold;
                    margin-top: 14px;
                    margin-bottom: 6px;
                    padding-bottom: 3px;
                    border-bottom: 1px solid {accent}40;
                }}
                h3 {{
                    color: {text_color};
                    font-size: 13px;
                    font-weight: bold;
                    margin-top: 8px;
                    margin-bottom: 4px;
                }}
                p {{
                    margin: 2px 0;
                }}
                ul {{
                    margin: 2px 0 2px 8px;
                    padding-left: 16px;
                }}
                li {{
                    margin: 1px 0;
                    line-height: 1.5;
                }}
                b {{
                    color: {text_color};
                }}
            </style>
        </head>
        <body>
            {body_html}
        </body>
        </html>'''
