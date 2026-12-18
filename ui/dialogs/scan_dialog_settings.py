"""扫描窗口的配置读写：网络/引擎/重试/疑似复核/映射设置与配置变更回调。

从 ui/dialogs/scan_channel_dialog.py 原样搬出，由 ScanChannelDialog 继承。
"""


from utils.logging_helper import log_config_error
from utils.logging_helper import log_config_info
from utils.config_notifier import register_config_observer


class ScanDialogSettingsMixin:
    """扫描窗口的配置读写，由 ScanChannelDialog 继承。"""

    def _save_network_settings(self):
        """保存网络设置到配置文件（提取的重复代码）"""
        from utils.config_notifier import config_change_context
        with config_change_context("Network", "url"):
            timeout_val = 5
            threads_val = 4
            if hasattr(self, 'timeout_input'):
                timeout_val = self.timeout_input.text()
            if hasattr(self, 'threads_input'):
                threads_val = self.threads_input.text()
            self.config.save_network_settings(
                self.ip_range_input.currentText(),
                timeout_val,
                threads_val,
                self.user_agent_input.text(),
                self.referer_input.text()
            )

    def _add_url_to_history(self, url):
        """将URL添加到历史记录（去重，最近使用的排最前，最多10条）"""
        if not url or not url.strip():
            return
        url = url.strip()
        current_items = [self.ip_range_input.itemText(i) for i in range(self.ip_range_input.count())]
        if url in current_items:
            current_items.remove(url)
        current_items.insert(0, url)
        current_items = current_items[:10]
        self.ip_range_input.clear()
        self.ip_range_input.addItems(current_items)
        self.ip_range_input.setCurrentText(url)
        self.config.save_url_history(current_items)

    def _save_scan_engine_settings(self):
        """保存扫描引擎设置到配置文件"""
        engine = self.scan_engine_combo.currentData() or 'ffprobe'
        self.config.save_scan_engine_settings(engine)

    def _load_scan_engine_settings(self):
        """加载扫描引擎设置"""
        try:
            settings = self.config.load_scan_engine_settings()
            engine = settings.get('engine', 'ffprobe')
            index = self.scan_engine_combo.findData(engine)
            if index >= 0:
                self.scan_engine_combo.setCurrentIndex(index)
        except Exception as e:
            self.logger.error(f"加载扫描引擎设置失败: {e}")

    def _save_scan_retry_settings(self):
        """保存重试扫描设置到配置文件"""
        enable_retry = self.enable_retry_checkbox.isChecked()
        self.config.save_scan_retry_settings(enable_retry)

    def _load_scan_retry_settings(self):
        """加载重试扫描设置"""
        try:
            settings = self.config.load_scan_retry_settings()
            enable_retry = settings['enable_retry']
            self.enable_retry_checkbox.setChecked(enable_retry)
        except Exception as e:
            self.logger.error(f"加载重试扫描设置失败: {e}")

    def _save_suspected_recheck_settings(self):
        try:
            self.config.save_suspected_recheck_settings(
                self.enable_suspected_recheck_checkbox.isChecked()
            )
        except Exception as e:
            self.logger.error(f"保存疑似复核设置失败: {e}")

    def _load_suspected_recheck_settings(self):
        try:
            settings = self.config.load_suspected_recheck_settings()
            self.enable_suspected_recheck_checkbox.setChecked(
                settings.get('recheck_suspected', False)
            )
        except Exception as e:
            self.logger.error(f"加载疑似复核设置失败: {e}")

    def _get_scan_params(self, default_timeout=10, default_threads=8, timeout_multiplier=1):
        """从UI输入框读取扫描参数，若无效则使用配置文件或默认值

        Args:
            default_timeout: 默认超时秒数
            default_threads: 默认线程数
            timeout_multiplier: 超时倍率（重试时可用2倍超时）

        Returns:
            (timeout, threads) 元组
        """
        timeout = default_timeout
        threads = default_threads

        if hasattr(self, 'timeout_input') and self.timeout_input:
            try:
                ui_timeout = int(self.timeout_input.text().strip())
                if ui_timeout > 0:
                    timeout = max(3, min(60, ui_timeout * timeout_multiplier))
            except (ValueError, AttributeError):
                pass

        if hasattr(self, 'threads_input') and self.threads_input:
            try:
                ui_threads = int(self.threads_input.text().strip())
                if ui_threads > 0:
                    threads = max(1, min(32, ui_threads))
            except (ValueError, AttributeError):
                pass

        if timeout == default_timeout and threads == default_threads:
            try:
                if hasattr(self, 'config') and self.config:
                    network_settings = self.config.load_network_settings()
                    configured_timeout = network_settings.get('timeout', default_timeout)
                    if configured_timeout and configured_timeout > 0:
                        timeout = max(3, min(60, int(configured_timeout) * timeout_multiplier))
                    configured_threads = network_settings.get('threads', 8)
                    if configured_threads and configured_threads > 0:
                        threads = max(1, min(32, int(configured_threads)))
            except Exception as e:
                self.logger.debug(f"读取扫描配置失败，使用默认值: {e}")
        return timeout, threads

    def _load_timeout_threads_settings(self):
        """加载超时和线程数设置"""
        try:
            if hasattr(self, 'config') and self.config:
                network_settings = self.config.load_network_settings()
                timeout = network_settings.get('timeout', 10)
                threads = network_settings.get('threads', 8)
                if hasattr(self, 'timeout_input'):
                    self.timeout_input.setText(str(timeout))
                if hasattr(self, 'threads_input'):
                    self.threads_input.setText(str(threads))
        except Exception as e:
            self.logger.debug(f"加载超时线程设置失败: {e}")

    def _save_mapping_settings(self):
        """保存映射设置到配置文件"""
        from models.channel_mappings import mapping_manager
        enable_mapping = self.enable_mapping_checkbox.isChecked()
        self.config.save_mapping_settings(enable_mapping)
        # 同时更新 mapping_manager 的状态
        mapping_manager.enable_mapping = enable_mapping

    def _load_mapping_settings(self):
        """加载映射设置"""
        from models.channel_mappings import mapping_manager
        try:
            settings = self.config.load_mapping_settings()
            enable_mapping = settings['enable_mapping']
            self.enable_mapping_checkbox.setChecked(enable_mapping)
            # 同时更新 mapping_manager 的状态
            mapping_manager.enable_mapping = enable_mapping
        except Exception as e:
            self.logger.error(f"加载映射设置失败: {e}")

    def _load_config(self):
        """加载保存的配置到UI"""
        try:
            settings = self.config.load_network_settings()

            # 加载URL历史记录到下拉列表
            url_history = self.config.load_url_history()
            self.ip_range_input.addItems(url_history)

            if settings['url']:
                self.ip_range_input.setCurrentText(settings['url'])

            if settings['user_agent']:
                self.user_agent_input.setText(settings['user_agent'])

            if settings['referer']:
                self.referer_input.setText(settings['referer'])

            if hasattr(self, 'timeout_input'):
                self.timeout_input.setText(str(settings.get('timeout', 10)))
            if hasattr(self, 'threads_input'):
                self.threads_input.setText(str(settings.get('threads', 8)))

        except Exception as e:
            log_config_error(f"加载配置失败: {e}")

        self._reset_cursor_to_home()

    def _register_config_observers(self):
        register_config_observer("Network.*", self._on_network_config_changed)
        register_config_observer("ScanRetry.*", self._on_scan_retry_config_changed)
        register_config_observer("Language.current_language", self._on_language_config_changed)

    def _on_network_config_changed(self, section, key, old_value, new_value):
        """处理网络配置变更"""
        log_config_info(f"网络配置变更: {section}.{key} = {old_value} -> {new_value}")

        if key == 'url':
            self.ip_range_input.setCurrentText(new_value)
            self.ip_range_input.setCursorPosition(0)
        elif key == 'user_agent':
            self.user_agent_input.setText(new_value)
            self.user_agent_input.setCursorPosition(0)
        elif key == 'referer':
            self.referer_input.setText(new_value)
            self.referer_input.setCursorPosition(0)
        elif key == 'timeout' and hasattr(self, 'timeout_input'):
            try:
                self.timeout_input.setText(str(new_value))
            except (ValueError, TypeError):
                pass
        elif key == 'threads' and hasattr(self, 'threads_input'):
            try:
                self.threads_input.setText(str(new_value))
            except (ValueError, TypeError):
                pass

    def _on_scan_retry_config_changed(self, section, key, old_value, new_value):
        """处理扫描重试配置变更"""
        log_config_info(f"扫描重试配置变更: {section}.{key} = {old_value} -> {new_value}")

        if key == 'enable_retry':
            self.enable_retry_checkbox.setChecked(str(new_value).lower() == 'true')

    def _on_language_config_changed(self, section, key, old_value, new_value):
        """处理语言配置变更"""
        log_config_info(f"语言配置变更: {section}.{key} = {old_value} -> {new_value}")

        if hasattr(self, 'language_manager'):
            self.language_manager.set_language(new_value)
            self.language_manager.update_ui_texts(self)

    def _unregister_config_observers(self):
        """注销配置变更观察者"""
        from utils.config_notifier import unregister_config_observer
        try:
            unregister_config_observer("Network.*", self._on_network_config_changed)
            unregister_config_observer("ScanRetry.*", self._on_scan_retry_config_changed)
            unregister_config_observer("Language.current_language", self._on_language_config_changed)
        except Exception as e:
            logger.debug(f"_unregister_config_observers: {e}")
