"""扫描窗口的列表导入导出：打开文件、按规则生成、另存为 M3U/TXT。

从 ui/dialogs/scan_channel_dialog.py 原样搬出，由 ScanChannelDialog 继承。
"""

from PySide6 import QtWidgets

from services.url_parser_service import URLRangeParser
from ui.styles import AppStyles


class ScanDialogExportMixin:
    """扫描窗口的列表导入导出，由 ScanChannelDialog 继承。"""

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
