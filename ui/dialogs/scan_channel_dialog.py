"""
扫描频道窗口模块 - 负责扫描频道功能的UI和事件处理
"""

import os
import threading
import time
import warnings
from PySide6 import QtWidgets, QtCore, QtGui
from PySide6.QtGui import QIcon
# 导入自定义模块
from models.channel_model import ChannelListModel
from services.scanner_service import ScannerController
from ui.styles import AppStyles
from ui.quality_bar import QualityBarDelegate
from services.url_parser_service import URLRangeParser
from utils.delay_constants import DelayMs

from utils.resource_cleaner import register_cleanup
from utils.general_utils import safe_connect_button
from utils.progress_manager import init_progress_manager
from utils.config_notifier import register_config_observer
from utils.scan_state_manager import get_scan_state_manager, register_retry_task, RetryScanStateContext
from utils.logging_helper import (
    log_ui_warning, log_ui_error, log_scan_info,
    log_scan_warning, log_config_error, log_config_info
)
from core.config_manager import ConfigManager
from core.log_manager import global_logger
from core.language_manager import LanguageManager
from ..floating_dialog import FloatingDialog

from .scan_dialog_widgets import (
    _HomeOnFocusOut,
    UrlRangeInputWidget,
    _FailureReasonDialog,
)
from .scan_dialog_ui import ScanDialogUiMixin
from .scan_dialog_settings import ScanDialogSettingsMixin
from .scan_dialog_batch_ops import ScanDialogBatchOpsMixin
from .scan_dialog_channels import ScanDialogChannelsMixin
from .scan_dialog_scan_flow import (
    ScanDialogScanFlowMixin,
    SUSPECTED_RECHECK_THREADS,
    SUSPECTED_RECHECK_TIMEOUT_MIN,
)


class ScanChannelDialog(
    FloatingDialog,
    ScanDialogUiMixin,
    ScanDialogSettingsMixin,
    ScanDialogBatchOpsMixin,
    ScanDialogChannelsMixin,
    ScanDialogScanFlowMixin,
):
    """扫描频道窗口类"""
    _bg_color_key = 'window'
    _border_color_key = 'mid'
    # 扫描整理是独立工作窗口：需要在任务栏/Alt+Tab 里有自己的入口，
    # 否则被主窗口或其它程序盖住后无法找回（基类默认隐藏任务栏图标）。
    _allow_taskbar = True
    _restore_on_app_activate = True

    def __init__(self, parent=None):
        # 不把 parent 传给 QDialog：Windows 上 owned window 会被系统强制
        # 始终位于主窗口上层，导致点击主窗口也无法盖过本窗口。
        # 改为独立顶层窗口，按点击激活顺序正常交错排列；
        # 主窗口引用仍通过 self.application 保留（配置/语言/清理用）。
        super().__init__(None, frameless=True, stay_on_top=False)
        self._no_auto_raise = True
        colors = AppStyles._get_colors()
        if AppStyles._visual_style == 'frosted':
            self.opacity = int(colors.get('frosted_opacity', 0.8) * 255)
        else:
            self.opacity = colors.get('window_opacity', 220)
        # 保存应用程序引用
        self.application = parent
        if parent:
            self.config = getattr(parent, 'config', None) or ConfigManager()
            self.logger = getattr(parent, 'logger', None) or global_logger
            self.language_manager = getattr(parent, 'language_manager', None)
            if not self.language_manager:
                self.language_manager = LanguageManager()
                self.language_manager.load_available_languages()
                language_code = self.config.load_language_settings()
                self.language_manager.set_language(language_code)
        else:
            self.config = ConfigManager()
            self.logger = global_logger
            self.language_manager = LanguageManager()
            self.language_manager.load_available_languages()
            language_code = self.config.load_language_settings()
            self.language_manager.set_language(language_code)

        # 扫描状态管理器
        self.scan_state_manager = get_scan_state_manager()
        self.retry_id = 'main_retry'

        self._home_on_focus_out = _HomeOnFocusOut(self)

        # 注册重试扫描任务
        register_retry_task(self.retry_id, self)

        self._init_ui()

        self._init_main_window()

        from utils.general_utils import setup_i18n_context_menu
        for le in self.findChildren(QtWidgets.QLineEdit):
            setup_i18n_context_menu(le, self.language_manager)

        from ..theme_manager import get_theme_manager
        get_theme_manager().register_window(self)

        self._setup_shortcuts()

    def _get_validator_class(self):
        """根据配置获取验证器类"""
        engine = 'ffprobe'
        try:
            settings = self.config.load_scan_engine_settings()
            engine = settings.get('engine', 'ffprobe')
        except Exception as e:
            logger.debug(f"_get_validator_class: {e}")
        if engine == 'ffprobe':
            from services.ffprobe_validator_service import FfprobeStreamValidator
            return FfprobeStreamValidator
        else:
            from services.mpv_validator_service import MpvStreamValidator
            return MpvStreamValidator

    def done(self, result):
        if hasattr(self, 'scanner') and self.scanner is not None:
            if self.scanner.is_scanning():
                self.scanner.stop_event.set()
                ValidatorClass = self._get_validator_class()
                ValidatorClass.set_terminating()
            if getattr(self.scanner, 'is_validating', False):
                self.scanner.stop_validation()
        self._stop_all_timers()
        self._unregister_cleanup_handlers()
        self._unregister_config_observers()
        from ..theme_manager import get_theme_manager
        get_theme_manager().unregister_window(self)
        super().done(result)

    def show(self):
        # 先于原生窗口显示设置任务栏样式，避免首次显示时任务栏按钮不注册；
        # 显示后 showEvent 还会再落一次（setWindowFlags 重建窗口会丢扩展样式）。
        self._apply_taskbar_visibility()
        super().show()

    def showEvent(self, event):
        # 基类 FloatingDialog.showEvent 首次显示会调用 adjustSize()，
        # 按内容 sizeHint 重新撑大窗口，覆盖 __init__ 里的 resize 目标尺寸，
        # 导致本对话框始终以布局 hint 尺寸（过宽）显示。
        # 这里首次显示时跳过基类的 adjustSize 分支，改用固定尺寸并居中。
        if not getattr(self, '_centered', False):
            self._centered = True
            try:
                screen = QtWidgets.QApplication.primaryScreen()
                if screen:
                    from utils.platform_utils import wayland_move
                    sg = screen.availableGeometry()
                    x = (sg.width() - self.width()) // 2 + sg.x()
                    y = (sg.height() - self.height()) // 2 + sg.y()
                    wayland_move(self, x, y)
            except Exception as e:
                logger.debug(f"showEvent: {e}")
        super().showEvent(event)
        # setWindowFlags 会重建原生窗口并丢掉扩展样式，显示后再落一次任务栏入口；
        # 置顶跟随与激活回前台由基类按 _allow_taskbar / _restore_on_app_activate 处理。
        self._apply_taskbar_visibility()

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            widget = QtWidgets.QApplication.widgetAt(event.globalPosition().toPoint())
            if widget:
                interactive_types = (
                    QtWidgets.QAbstractButton,
                    QtWidgets.QLineEdit,
                    QtWidgets.QComboBox,
                    QtWidgets.QCheckBox,
                    QtWidgets.QScrollBar,
                    QtWidgets.QTableView,
                    QtWidgets.QTreeView,
                    QtWidgets.QListView,
                    QtWidgets.QAbstractSlider,
                    QtWidgets.QAbstractSpinBox,
                    QtWidgets.QPlainTextEdit,
                    QtWidgets.QTextEdit,
                )
                w = widget
                while w:
                    if isinstance(w, interactive_types):
                        return
                    w = w.parent()
                if hasattr(self, 'channel_list') and self.channel_list.selectionModel():
                    self.channel_list.clearSelection()
        super().mousePressEvent(event)




























































    def _init_main_window(self):
        if not hasattr(self, 'model') or not self.model:
            self.model = ChannelListModel()
            if hasattr(self, 'language_manager') and self.language_manager:
                self.model.set_language_manager(self.language_manager)

        self.model.setParent(self)

        self.progress_manager = init_progress_manager(
            self.progress_indicator,
            None
        )

        self.init_controllers()

        self._load_config()

        self._connect_input_signals()
        self._connect_signals()
        self._register_cleanup_handlers()
        self._register_config_observers()

    def init_controllers(self):
        if not hasattr(self, 'scanner') or self.scanner is None:
            self.scanner = ScannerController(self.model, self)

        self._connect_progress_signals()









    def _connect_signals(self):
        safe_connect_button(self.btn_scan, self._on_scan_clicked)
        safe_connect_button(self.btn_append_scan, self._on_append_scan_clicked)
        safe_connect_button(self.btn_validate, self._on_validate_clicked)
        safe_connect_button(self.btn_hide_invalid, self._on_hide_invalid_clicked)
        safe_connect_button(self.btn_generate, self._on_generate_clicked)
        safe_connect_button(self.btn_open_list, self._on_open_list_clicked)
        safe_connect_button(self.btn_save_m3u, self._on_save_m3u_clicked)
        safe_connect_button(self.btn_save_txt, self._on_save_txt_clicked)

        # 搜索过滤
        if hasattr(self, 'search_input'):
            self.search_input.textChanged.connect(self._on_search_filter_changed)

        if not hasattr(self, 'scanner') or self.scanner is None:
            return

        try:
            self.scanner.channel_found.connect(self._on_channel_found)
            self.scanner.scan_completed.connect(self._on_scan_completed)
            self.scanner.channel_validated.connect(self._on_channel_validated)
            # 对于 stats_updated，使用默认的 DirectConnection
            self.scanner.stats_updated.connect(self._update_stats_display)
        except Exception as e:
            log_ui_error(f"连接扫描器信号失败: {e}")





    def keyPressEvent(self, event):
        """处理快捷键：当焦点不在文本输入控件时才响应快捷键。

        当焦点在 QLineEdit/QPlainTextEdit 等文本控件上时，按键事件
        会被文本控件优先处理（accept），不会传播到本方法，
        因此不会干扰用户在编辑框中的正常输入和删除操作。
        """
        key = event.key()
        mods = event.modifiers()

        # Ctrl+S: 保存 M3U
        if mods & QtCore.Qt.KeyboardModifier.ControlModifier and key == QtCore.Qt.Key.Key_S:
            self._on_save_m3u_clicked()
            event.accept()
            return

        # Ctrl+F: 聚焦搜索框
        if mods & QtCore.Qt.KeyboardModifier.ControlModifier and key == QtCore.Qt.Key.Key_F:
            self._focus_search()
            event.accept()
            return

        # Ctrl+A: 全选频道（焦点在文本输入框时由文本控件自行处理，不会到达此处）
        if mods & QtCore.Qt.KeyboardModifier.ControlModifier and key == QtCore.Qt.Key.Key_A:
            self._select_all_channels()
            event.accept()
            return

        # Delete: 删除选中频道（焦点在文本输入框时由文本控件自行处理，不会到达此处）
        if key == QtCore.Qt.Key.Key_Delete:
            self._delete_selected_channels()
            event.accept()
            return

        super().keyPressEvent(event)

    def _is_focused_on_text_input(self) -> bool:
        """判断当前焦点是否在文本输入控件上（QLineEdit/QPlainTextEdit/QComboBox editable）。

        用于阻止 Delete/Ctrl+A 等快捷键在用户编辑文本时被拦截。
        """
        w = QtWidgets.QApplication.focusWidget()
        if not w:
            return False
        text_input_types = (
            QtWidgets.QLineEdit,
            QtWidgets.QPlainTextEdit,
            QtWidgets.QTextEdit,
        )
        if isinstance(w, text_input_types):
            return True
        # 可编辑的 QComboBox 内部有 QLineEdit
        if isinstance(w, QtWidgets.QComboBox) and w.isEditable():
            return True
        return False

    def _focus_search(self):
        """聚焦搜索框"""
        if hasattr(self, 'search_input'):
            self.search_input.setFocus()
            self.search_input.selectAll()






















    def _on_open_list_clicked(self):
        """打开M3U文件，将频道导入到扫描列表用于有效性检测"""
        tr = self.language_manager.tr
        file_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            tr("open_list_for_validation", "Open List for Validation"),
            "",
            "M3U文件 (*.m3u *.m3u8);;文本文件 (*.txt);;所有文件 (*.*)"
        )
        if not file_path:
            return

        try:
            from services.m3u_parser import load_m3u_file
            content = load_m3u_file(file_path)

            if not self.model.load_from_file(content):
                self.logger.warning("解析M3U文件失败")
                return

            count = self.model.rowCount()
            self.logger.info(f"已导入 {count} 个频道到扫描列表")

            if hasattr(self, 'channel_list'):
                header = self.channel_list.horizontalHeader()
                header.resizeSections(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)

            self._update_filter_button_state()
            self.btn_hide_invalid.setStyleSheet(AppStyles.button_style(active=True))

        except FileNotFoundError:
            self.logger.warning(f"文件不存在: {file_path}")
        except Exception as e:
            self.logger.error(f"打开列表文件失败: {str(e)}")

    def _on_generate_clicked(self):
        """处理直接生成列表按钮点击事件"""
        url = self.ip_range_input.currentText()
        if not url.strip():
            self.logger.warning("请输入生成地址")
            self._show_input_warning(self.ip_range_input, self.language_manager.tr("please_input_url", "请输入生成地址"))
            return

        self._add_url_to_history(url)

        url_parser = URLRangeParser()

        batch_channels = []
        count = 0
        tr = self.language_manager.tr
        gen_name = tr("generated_channel", "Generated Channel")
        gen_group = tr("generated_group", "Generated")
        try:
            # parse_url 是生成器，超限的 ValueError 在迭代时才抛出，因此调用与迭代都要包住
            url_generator = url_parser.parse_url(url)
            for batch in url_generator:
                for item_url in batch:
                    channel = {
                        'name': f"{gen_name}-{count+1}",
                        'group': gen_group,
                        'url': item_url,
                        'valid': False,
                        'latency': 0,
                        'status': tr("not_tested", "Not Tested")
                    }
                    batch_channels.append(channel)
                    count += 1
        except ValueError as e:
            # 范围展开数量超过上限：给出可读提示，且不清空已有列表
            self.logger.error(f"生成列表失败: {e}", exc_info=True)
            estimated = '?'
            try:
                estimated = url_parser.estimate_url_count(url)
            except Exception:
                pass
            self._show_input_warning(
                self.ip_range_input,
                tr(
                    "generate_range_too_large",
                    "范围过大：预计生成 {estimated} 个地址，单条上限 {max} 个，请缩小范围后重试"
                ).format(estimated=estimated, max=getattr(url_parser, 'MAX_EXPAND_COUNT', 200000)),
            )
            return

        self.model.clear()
        self._invalidate_channels_cache()

        if hasattr(self.model, 'add_channels'):
            self.model.add_channels(batch_channels)
        else:
            for ch in batch_channels:
                self.model.add_channel(ch)

        self.logger.info(f"已生成 {count} 个频道")

    def _save_list_as(self, fmt: str):
        tr = self.language_manager.tr
        if not self.model or self.model.rowCount() == 0:
            self.logger.warning(str(tr("no_channels_to_save", "No channels to save")))
            return

        selected_indices = self._get_selected_indices()
        save_selected = False
        if selected_indices:
            reply = QtWidgets.QMessageBox.question(
                self,
                tr("save_scope", "保存范围"),
                tr("save_selected_or_all", "是否仅保存选中的{n}个频道？").format(n=len(selected_indices)),
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No
                | QtWidgets.QMessageBox.StandardButton.Cancel,
            )
            if reply == QtWidgets.QMessageBox.StandardButton.Cancel:
                return
            save_selected = (reply == QtWidgets.QMessageBox.StandardButton.Yes)

        if fmt == 'm3u':
            filter_str = "M3U文件 (*.m3u);;M3U8文件 (*.m3u8);;所有文件 (*.*)"
            default_name = "scan_result.m3u"
        else:
            filter_str = "TXT文件 (*.txt);;所有文件 (*.*)"
            default_name = "scan_result.txt"

        file_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            tr("save_scan_result", "Save Scan Result"),
            default_name,
            filter_str
        )
        if not file_path:
            return

        try:
            if save_selected:
                channels_to_save = [
                    self.model.channels[i]
                    for i in selected_indices if i < len(self.model.channels)
                ]
                if fmt == 'm3u':
                    content = self.model._channels_to_m3u(channels_to_save) \
                        if hasattr(self.model, '_channels_to_m3u') \
                        else self.model.to_m3u()
                else:
                    content = self.model._channels_to_txt(channels_to_save) \
                        if hasattr(self.model, '_channels_to_txt') \
                        else self.model.to_txt()
            else:
                if fmt == 'm3u':
                    content = self.model.to_m3u()
                else:
                    content = self.model.to_txt()

            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(content)

            count = len(selected_indices) if save_selected else self.model.rowCount()
            self.logger.info(f"已保存 {count} 个频道到 {file_path}")
        except Exception as e:
            self.logger.error(f"保存失败: {e}")

    def _on_save_m3u_clicked(self):
        self._save_list_as('m3u')

    def _on_save_txt_clicked(self):
        self._save_list_as('txt')












    def closeEvent(self, event):
        if hasattr(self, 'scanner') and self.scanner:
            if self.scanner.is_scanning() or getattr(self.scanner, 'is_validating', False):
                tr = self.language_manager.tr
                reply = QtWidgets.QMessageBox.question(
                    self,
                    tr("confirm_close", "确认关闭"),
                    tr("confirm_close_scanning", "扫描/验证正在进行中，关闭将丢失结果，是否继续？"),
                    QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
                    QtWidgets.QMessageBox.StandardButton.No
                )
                if reply == QtWidgets.QMessageBox.StandardButton.No:
                    event.ignore()
                    return
                self.scanner.stop_event.set()
                ValidatorClass = self._get_validator_class()
                ValidatorClass.set_terminating()
                if getattr(self.scanner, 'is_validating', False):
                    self.scanner.stop_validation()
        if hasattr(self, 'application') and self.application:
            if hasattr(self.application, '_scan_dialog'):
                self.application._scan_dialog = None
        from ui.theme_manager import safe_unregister_window
        safe_unregister_window(self)
        self._unregister_cleanup_handlers()
        event.accept()

    def reapply_styles(self):
        try:

            if hasattr(self, 'stats_label'):
                self.stats_label.setStyleSheet(AppStyles.common_label_style())
            if hasattr(self, 'failure_reason_btn'):
                self.failure_reason_btn.setStyleSheet(AppStyles.common_button_style())
            if hasattr(self, 'left_panel'):
                self.left_panel.setStyleSheet(AppStyles.side_panel_style())
            if hasattr(self, 'left_title'):
                self.left_title.setStyleSheet(AppStyles.section_title_style())
            if hasattr(self, 'close_btn'):
                self.close_btn.setStyleSheet(AppStyles.common_button_style())
            if hasattr(self, 'center_panel'):
                self.center_panel.setStyleSheet(AppStyles.side_panel_style())
            if hasattr(self, 'list_title'):
                self.list_title.setStyleSheet(AppStyles.section_title_style())
            if hasattr(self, 'right_panel'):
                self.right_panel.setStyleSheet(AppStyles.side_panel_style())
            if hasattr(self, 'right_title'):
                self.right_title.setStyleSheet(AppStyles.section_title_style())
            for btn in [self.btn_scan, self.btn_append_scan, self.btn_generate,
                        self.btn_open_list, self.btn_validate, self.btn_hide_invalid,
                        self.btn_save_m3u, self.btn_save_txt, self.btn_save_channel,
                        self.btn_batch_ops]:
                if hasattr(btn, 'setStyleSheet'):
                    btn.setStyleSheet(AppStyles.common_button_style())
            if hasattr(self, 'btn_batch_ops') and self.btn_batch_ops.menu():
                self.btn_batch_ops.menu().setStyleSheet(AppStyles.common_menu_style())
            if hasattr(self, 'channel_list'):
                self.channel_list.setStyleSheet(AppStyles.list_style())
            for label in [self.edit_name_label, self.edit_group_label,
                          self.edit_url_label, self.edit_tvg_id_label, self.edit_logo_label,
                          self.edit_catchup_label]:
                if hasattr(label, 'setStyleSheet'):
                    label.setStyleSheet(AppStyles.common_label_style())
            for edit in [self.edit_name, self.edit_group, self.edit_url,
                         self.edit_tvg_id, self.edit_logo, self.edit_catchup]:
                if hasattr(edit, 'setStyleSheet'):
                    edit.setStyleSheet(AppStyles.common_line_edit_style())
            if hasattr(self, 'ip_range_input'):
                self.ip_range_input.text_edit.setStyleSheet(AppStyles.url_range_input_style())
            if hasattr(self, 'address_example_label'):
                self.address_example_label.setStyleSheet(AppStyles.hint_label_style())
            if hasattr(self, 'user_agent_label'):
                self.user_agent_label.setStyleSheet(AppStyles.small_label_style())
            if hasattr(self, 'referer_label'):
                self.referer_label.setStyleSheet(AppStyles.small_label_style())
            for lbl in [self.timeout_label, self.threads_label,
                        self.scan_engine_label, self.retry_label, self.mapping_label]:
                if hasattr(lbl, 'setStyleSheet'):
                    lbl.setStyleSheet(AppStyles.small_label_style())
            if hasattr(self, 'search_input'):
                self.search_input.setStyleSheet(AppStyles.common_line_edit_style())
            if hasattr(self, 'scan_engine_combo'):
                self.scan_engine_combo.setStyleSheet(AppStyles.common_combo_box_style())
            if hasattr(self, 'timeout_input'):
                self.timeout_input.setStyleSheet(AppStyles.common_line_edit_style())
            if hasattr(self, 'threads_input'):
                self.threads_input.setStyleSheet(AppStyles.common_line_edit_style())
            if hasattr(self, 'user_agent_input'):
                self.user_agent_input.setStyleSheet(AppStyles.common_line_edit_style())
            if hasattr(self, 'referer_input'):
                self.referer_input.setStyleSheet(AppStyles.common_line_edit_style())
            if hasattr(self, 'progress_indicator'):
                self.progress_indicator.setStyleSheet(AppStyles.progress_style())
            if hasattr(self, '_empty_hint') and self._empty_hint:
                self._empty_hint.setStyleSheet(AppStyles.hint_label_style() + "font-size: 14px; padding: 40px;")
            if hasattr(self, 'scan_scroll'):
                self.scan_scroll.setStyleSheet(
                    AppStyles.scroll_area_style()
                    if hasattr(AppStyles, 'scroll_area_style') else ''
                )
            for chk in [getattr(self, 'enable_retry_checkbox', None),
                        getattr(self, 'enable_suspected_recheck_checkbox', None),
                        getattr(self, 'enable_mapping_checkbox', None)]:
                if chk and hasattr(chk, 'setStyleSheet'):
                    chk.setStyleSheet(AppStyles.common_check_box_style())
        except Exception as e:
            if hasattr(self, 'logger'):
                self.logger.error(f"重新应用扫描窗口样式失败: {e}")

    def update_ui_texts(self):
        """语言切换时更新UI文本"""
        try:
            tr = self.language_manager.tr
            if hasattr(self, 'left_title'):
                self.left_title.setText(tr('scan_settings_title', 'Scan Settings'))
            if hasattr(self, 'list_title'):
                self.list_title.setText(tr('channel_list_title', 'Channel List'))
            # 空态文案随筛选状态变化，语言切换后需要重算
            self._update_empty_hint()
            if hasattr(self, 'right_title'):
                self.right_title.setText(tr('channel_edit_title', 'Channel Edit'))
            if hasattr(self, 'close_btn'):
                self.close_btn.setText(tr('close_button', 'Close'))
            if hasattr(self, 'btn_validate'):
                self.btn_validate.setText(tr("validate_button", "Validate"))
            if hasattr(self, 'btn_open_list'):
                self.btn_open_list.setText(tr("open_list", "Open List"))
            if hasattr(self, 'btn_hide_invalid'):
                self.btn_hide_invalid.setText(tr("hide_invalid_button", "Hide Invalid"))
            if hasattr(self, 'btn_save_m3u'):
                self.btn_save_m3u.setText(tr("save_m3u", "Save M3U"))
                self.btn_save_m3u.setToolTip(tr("save_m3u_tooltip", "Save channel list as M3U format"))
            if hasattr(self, 'btn_save_txt'):
                self.btn_save_txt.setText(tr("save_txt", "Save TXT"))
                self.btn_save_txt.setToolTip(tr("save_txt_tooltip", "Save channel list as TXT format"))
            if hasattr(self, 'btn_scan'):
                self.btn_scan.setText(tr("full_scan", "Full Scan"))
            if hasattr(self, 'btn_append_scan'):
                self.btn_append_scan.setText(tr("append_scan", "Append Scan"))
            if hasattr(self, 'btn_generate'):
                self.btn_generate.setText(tr("generate_list", "Generate List"))
            if hasattr(self, 'stats_label'):
                self.stats_label.setText(tr("ready", "Ready"))
            if hasattr(self, 'failure_reason_btn'):
                self.failure_reason_btn.setToolTip(tr(
                    'failure_reason_button_tooltip',
                    '按 URL 去重统计；点击查看本轮失败原因明细'
                ))
                count = getattr(self, '_failure_reason_count', 0)
                if count > 0:
                    self.failure_reason_btn.setText(
                        tr('failure_reason_button', '失败原因({count})').format(count=count)
                    )
            if hasattr(self, 'edit_name_label'):
                self.edit_name_label.setText(f"{tr('channel_name', 'Channel Name')}:")
            if hasattr(self, 'edit_group_label'):
                self.edit_group_label.setText(f"{tr('channel_group', 'Channel Group')}:")
            if hasattr(self, 'edit_url_label'):
                self.edit_url_label.setText(f"{tr('channel_url', 'Channel URL')}:")
            if hasattr(self, 'edit_logo_label'):
                self.edit_logo_label.setText(f"{tr('logo_address', 'Logo Address')}:")
            if hasattr(self, 'btn_save_channel'):
                self.btn_save_channel.setText(tr("save_changes", "Save Changes"))
            if hasattr(self, 'address_example_label'):
                self.address_example_label.setText(tr("address_format_hint", "Format: http://ip:port/rtp/..."))
            if hasattr(self, 'ip_range_input'):
                _scope_hint = tr(
                    "scan_address_scope_hint",
                    "此处只填单条流地址或范围；M3U 列表请用「打开串流」导入。"
                )
                self.ip_range_input.setToolTip(_scope_hint)
                self.ip_range_input.text_edit.setToolTip(_scope_hint)
            if hasattr(self, 'user_agent_label'):
                self.user_agent_label.setText("User-Agent:")
            if hasattr(self, 'referer_label'):
                self.referer_label.setText("Referer:")
            if hasattr(self, 'retry_label'):
                self.retry_label.setText(f"{tr('scan_retry_options', 'Scan Retry Options')}：")
            if hasattr(self, 'enable_retry_checkbox'):
                self.enable_retry_checkbox.setText(tr("enable_smart_retry", "Enable Smart Retry"))
            if hasattr(self, 'enable_suspected_recheck_checkbox'):
                self.enable_suspected_recheck_checkbox.setText(
                    tr("recheck_suspected", "复核疑似（低并发 + 更长超时）")
                )
                self.enable_suspected_recheck_checkbox.setToolTip(tr(
                    "recheck_suspected_tooltip",
                    "扫描结束后，仅对判为「疑似」的地址用 4 个线程、更长超时再测一遍；默认关闭。"
                ))
            if hasattr(self, 'mapping_label'):
                self.mapping_label.setText(f"{tr('mapping_options', 'Mapping Options')}：")
            if hasattr(self, 'enable_mapping_checkbox'):
                self.enable_mapping_checkbox.setText(tr("enable_channel_mapping", "Enable Channel Mapping"))
            if hasattr(self, 'user_agent_input'):
                self.user_agent_input.setPlaceholderText(tr("optional_default_input", "Optional, use default if empty"))
            if hasattr(self, 'referer_input'):
                self.referer_input.setPlaceholderText(tr("optional_not_used_input", "Optional, not used if empty"))
        except Exception as e:
            self.logger.error(f"更新扫描窗口UI文本失败: {e}")

    def _register_cleanup_handlers(self):
        """注册资源清理处理器"""
        self._cleanup_handlers = []

        self._cleanup_handlers.append((self.save_before_exit, "save_config_before_exit"))
        self._cleanup_handlers.append((self._stop_all_timers, "stop_all_timers"))
        self._cleanup_handlers.append((self.progress_manager.stop_auto_update, "progress_manager_stop_auto_update"))
        self._cleanup_handlers.append((self.progress_manager.hide_progress, "progress_manager_hide_progress"))

        if hasattr(self, 'scanner'):
            self._cleanup_handlers.append((self.scanner.stop_scan, "scanner_stop_scan"))

        for handler, name in self._cleanup_handlers:
            register_cleanup(handler, name)

    def _unregister_cleanup_handlers(self):
        """注销资源清理处理器"""
        if not hasattr(self, '_cleanup_handlers'):
            return
        from utils.resource_cleaner import unregister_cleanup
        for handler, name in self._cleanup_handlers:
            try:
                unregister_cleanup(handler)
            except Exception as e:
                logger.debug(f"_unregister_cleanup_handlers: {e}")
        self._cleanup_handlers.clear()







