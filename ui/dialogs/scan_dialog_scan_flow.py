"""扫描窗口的扫描/验证流程：启动、停止、进度、疑似复核与智能重试。

从 ui/dialogs/scan_channel_dialog.py 原样搬出，由 ScanChannelDialog 继承。
"""

import time
import warnings

from PySide6 import QtCore

from ui.styles import AppStyles
from utils.delay_constants import DelayMs
from utils.logging_helper import (
    log_scan_info,
    log_scan_warning,
    log_ui_error,
    log_ui_warning,
)
from utils.scan_state_manager import RetryScanStateContext
from .scan_dialog_widgets import _FailureReasonDialog


# 疑似复核固定低并发、更长超时：刻意不复用用户主轮次的线程数/超时设置
SUSPECTED_RECHECK_THREADS = 4
SUSPECTED_RECHECK_TIMEOUT_MIN = 15

try:
    from shiboken6 import isValid as _shiboken_is_valid
except ImportError:
    _shiboken_is_valid = None


class ScanDialogScanFlowMixin:
    """扫描窗口的扫描/验证流程，由 ScanChannelDialog 继承。"""

    def _stop_all_timers(self):
        """安全停止所有定时器"""
        if hasattr(self, '_timers'):
            for timer in self._timers:
                if timer.isActive():
                    if QtCore.QThread.currentThread() == timer.thread():
                        timer.stop()
                    else:
                        QtCore.QMetaObject.invokeMethod(
                            timer, "stop", QtCore.Qt.ConnectionType.QueuedConnection
                        )
            self._timers.clear()

        if hasattr(self, 'scanner') and self.scanner:
            for attr in ('_batch_flush_timer', '_validation_flush_timer'):
                try:
                    flag = getattr(self.scanner, attr, None)
                    if flag is not None and hasattr(self.scanner, 'stop_scan'):
                        self.scanner.stop_scan()
                        break
                except Exception as e:
                    self.logger.error(f"停止扫描器定时器失败: {e}")

    def _connect_progress_signals(self):
        self.progress_manager.register_progress_callback(
            'scan',
            self._update_scan_progress
        )
        self.progress_manager.start_auto_update(
            self._update_scan_progress,
            interval=500
        )

    def _update_scan_progress(self):
        """更新扫描/检测进度（使用进度条管理器）"""
        try:
            if hasattr(self.scanner, 'stats'):
                stats = self.scanner.stats
                total = stats.get('total', 0)
                valid = stats.get('valid', 0)
                invalid = stats.get('invalid', 0)

                current = valid + invalid
                is_validating = getattr(self.scanner, 'is_validating', False)
                tr = self.language_manager.tr

                if total > 0:
                    if is_validating:
                        progress_text = f"{tr('validate_progress', '检测进度')}: {current}/{total}"
                    else:
                        progress_text = f"{tr('scan_progress', '扫描进度')}: {current}/{total}"

                    self.progress_manager.update_progress_from_stats(
                        current,
                        total,
                        progress_text
                    )

                    if current >= total and total > 0:
                        if not getattr(self, '_scan_progress_completed', False):
                            self._scan_progress_completed = True
                            if is_validating:
                                self.progress_manager.complete_progress(tr('validate_completed', '检测完成'))
                            else:
                                self.progress_manager.complete_progress(tr('scan_completed', '扫描完成'))
                                self._reset_scan_buttons()

        except AttributeError as e:
            log_scan_warning(f"进度更新失败: {e}")
        except Exception as e:
            log_scan_warning(f"进度更新时发生意外错误: {e}")

    def _stop_scan_async(self):
        """安全停止扫描：先设标志让线程退出，再延迟做重量级清理"""
        self._is_stopping = True
        self._reset_scan_buttons()
        self._scan_progress_completed = True

        self.scanner.stop_event.set()
        ValidatorClass = self._get_validator_class()
        ValidatorClass.set_terminating()

        self.scanner.scan_state_manager.update_scan_state(self.scanner.scan_id, {
            'is_scanning': False
        })

        QtCore.QTimer.singleShot(DelayMs.OSD_FADE, self._finalize_stop_scan)

    def _finalize_stop_scan(self):
        """延迟执行重量级停止清理（在主线程中安全执行）"""
        if not hasattr(self, 'scanner') or self.scanner is None:
            return
        completed = False
        try:
            ValidatorClass = self._get_validator_class()
            ValidatorClass.terminate_all()

            if hasattr(self.scanner, '_flush_pending_channels'):
                self.scanner._flush_pending_channels()

            self.scanner.stop_event.set()

            import queue
            for q_attr in ('scan_queue', 'validation_queue'):
                q = getattr(self.scanner, q_attr, None)
                if q:
                    while not q.empty():
                        try:
                            q.get_nowait()
                        except queue.Empty:
                            break

            still_running = any(w.is_alive() for w in self.scanner.workers)
            if still_running:
                # 仍有线程存活时必须保持 _terminating=True，否则刚被要求
                # 终止的 worker 下一轮会继续创建新的校验会话。
                QtCore.QTimer.singleShot(DelayMs.FINALIZE_STOP, self._finalize_stop_scan)
                return

            # 已确认没有存活线程，后续即使清理抛错也可以安全清掉终止标记
            completed = True
            self.scanner.workers = []

            ValidatorClass = self._get_validator_class()
            ValidatorClass.destroy_all_handles()

            if hasattr(self.scanner, '_mapping_executor') and self.scanner._mapping_executor:
                try:
                    self.scanner._mapping_executor.shutdown(wait=False)
                except Exception as e:
                    logger.debug(f"_finalize_stop_scan: {e}")
                self.scanner._mapping_executor = None

            self.progress_manager.complete_progress(
                self.language_manager.tr('scan_stopped', '扫描已停止')
            )
            self.stats_label.setText(self.language_manager.tr('scan_stopped', '扫描已停止'))
            self._refresh_failure_reason_entry()
            self._set_browse_model()
        except Exception as e:
            log_ui_error(f"停止扫描清理失败: {e}")
        finally:
            if completed:
                try:
                    ValidatorClass = self._get_validator_class()
                    ValidatorClass.reset_terminating()
                except Exception as e:
                    logger.debug(f"_finalize_stop_scan: {e}")

    def _on_scan_clicked(self):
        """处理扫描按钮点击事件"""
        if not hasattr(self, 'scanner') or self.scanner is None:
            log_ui_error("扫描器未初始化，无法执行扫描")
            return
        if self.scanner.is_scanning():
            self._is_stopping = True
            self._stop_scan_async()
        else:
            url = self.ip_range_input.currentText()
            if not url.strip():
                log_ui_warning("请输入扫描地址")
                self._show_input_warning(self.ip_range_input, self.language_manager.tr("please_input_url", "请输入扫描地址"))
                return

            from utils.thread_safety import invoke_on_thread
            invoke_on_thread(self, lambda: self._start_scan_delayed(url, clear_list=True))

    def _on_append_scan_clicked(self):
        """处理追加扫描按钮点击事件"""
        if not hasattr(self, 'scanner') or self.scanner is None:
            log_ui_error("扫描器未初始化，无法执行扫描")
            return
        if self.scanner.is_scanning():
            self._is_stopping = True
            self._stop_scan_async()
        else:
            url = self.ip_range_input.currentText()
            if not url.strip():
                log_ui_warning("请输入扫描地址")
                self._show_input_warning(self.ip_range_input, self.language_manager.tr("please_input_url", "请输入扫描地址"))
                return

            from utils.thread_safety import invoke_on_thread
            invoke_on_thread(self, lambda: self._start_scan_delayed(url, clear_list=False))

    def _start_scan_delayed(self, url, clear_list=True):
        """延迟启动扫描，避免UI阻塞"""
        if not hasattr(self, 'scanner') or self.scanner is None:
            log_ui_error("扫描器未初始化，无法启动扫描")
            return

        self._is_stopping = False
        self._scan_progress_completed = False
        self._add_url_to_history(url)

        if clear_list:
            self.model.clear()
            log_scan_info("开始完整扫描，清空现有列表")
        else:
            log_scan_info("开始追加扫描，保留现有列表")

        # 从配置统一读取扫描参数
        scan_timeout, scan_threads = self._get_scan_params()

        self.logger.debug(f"使用{scan_threads}线程，{scan_timeout}秒超时")

        skip_urls = None
        if not clear_list:
            skip_urls = {ch.get('url', '') for ch in self.model.channels if ch.get('url')}

        user_agent = self.user_agent_input.text() or None
        referer = self.referer_input.text() or None

        self.scanner.start_scan(
            url, scan_threads, scan_timeout,
            user_agent=user_agent, referer=referer, skip_urls=skip_urls
        )
        self._refresh_failure_reason_entry()

        self._set_scan_model()

        self.progress_manager.start_progress(
            str(self.language_manager.tr('scan', '扫描')),
            max_value=100
        )

        self._set_buttons_during_scan(True)

        if clear_list:
            self._set_scan_button_text('stop_scan', '停止扫描')
        else:
            self._set_append_scan_button_text('stop_scan', '停止扫描')

    def _set_scan_model(self):
        """扫描期间切换到源模型，断开代理模型避免竞态崩溃"""
        if hasattr(self, '_filter_proxy') and self._filter_proxy:
            self.channel_list.setModel(self.model)
            self._reconnect_selection_model()

    def _set_browse_model(self):
        """扫描结束后恢复代理模型，支持搜索过滤和排序"""
        if hasattr(self, '_filter_proxy') and self._filter_proxy:
            self._filter_proxy.setSourceModel(self.model)
            self.channel_list.setModel(self._filter_proxy)
            self._reconnect_selection_model()

    def _reconnect_selection_model(self):
        """模型切换后重新连接selectionModel信号"""
        sel_model = self.channel_list.selectionModel()
        if sel_model:
            if _shiboken_is_valid and not _shiboken_is_valid(sel_model):
                return
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                try:
                    sel_model.selectionChanged.disconnect(self._on_channel_selected)
                except (RuntimeError, TypeError):
                    pass
            sel_model.selectionChanged.connect(self._on_channel_selected)

    def _set_buttons_during_scan(self, is_scanning: bool):
        """扫描/验证期间禁用或恢复冲突按钮"""
        disabled = is_scanning
        self.btn_validate.setEnabled(not disabled)
        self.btn_generate.setEnabled(not disabled)
        self.btn_open_list.setEnabled(not disabled)
        self.btn_save_m3u.setEnabled(not disabled)
        self.btn_save_txt.setEnabled(not disabled)
        self.btn_batch_ops.setEnabled(not disabled)
        self.enable_retry_checkbox.setEnabled(not disabled)
        self.enable_mapping_checkbox.setEnabled(not disabled)
        if hasattr(self, 'enable_suspected_recheck_checkbox'):
            self.enable_suspected_recheck_checkbox.setEnabled(not disabled)

    def _reset_scan_buttons(self):
        """统一重置扫描按钮文本和状态"""
        self._set_scan_button_text('full_scan', '完整扫描')
        self._set_append_scan_button_text('append_scan', '追加扫描')
        self._set_buttons_during_scan(False)

    def _set_button_text(self, button, translation_key, default_text):
        """通用按钮文本设置函数"""
        if hasattr(self, 'language_manager') and self.language_manager:
            button.setText(self.language_manager.tr(translation_key, default_text))
        else:
            button.setText(default_text)

    def _show_input_warning(self, input_widget, message):
        """在输入框旁显示临时警告提示"""
        err_color = AppStyles.get_color('error')
        original_style = input_widget.styleSheet()
        input_widget.setStyleSheet(original_style + f"; border: 2px solid {err_color};")
        self.stats_label.setText(message)
        self.stats_label.setStyleSheet(f"color: {err_color}; font-weight: bold;")
        warning_timer = QtCore.QTimer(self)
        warning_timer.setSingleShot(True)
        warning_timer.timeout.connect(lambda: self._clear_input_warning(input_widget, original_style))
        warning_timer.start(2000)

    def _clear_input_warning(self, input_widget, original_style):
        try:
            if input_widget and hasattr(input_widget, 'setStyleSheet'):
                input_widget.setStyleSheet(original_style)
            if hasattr(self, 'stats_label') and self.stats_label:
                self.stats_label.setStyleSheet(AppStyles.common_label_style())
        except RuntimeError:
            pass

    def _set_scan_button_text(self, translation_key, default_text):
        """设置扫描按钮文本"""
        self._set_button_text(self.btn_scan, translation_key, default_text)

    def _set_append_scan_button_text(self, translation_key, default_text):
        """设置追加扫描按钮文本"""
        self._set_button_text(self.btn_append_scan, translation_key, default_text)

    def _on_validate_clicked(self):
        """处理有效性检测按钮点击事件"""
        if not hasattr(self, 'scanner') or self.scanner is None:
            log_ui_error("扫描器未初始化，无法执行验证")
            return
        if not self.model.rowCount():
            self.logger.warning("请先加载列表")
            return

        if not hasattr(self.scanner, 'is_validating') or not self.scanner.is_validating:
            user_agent = self.user_agent_input.text() or None
            referer = self.referer_input.text() or None
            validate_timeout, validate_threads = self._get_scan_params()
            self.scanner.start_validation(
                self.model,
                validate_threads,
                validate_timeout,
                user_agent,
                referer
            )
            self._set_scan_model()
            self.btn_validate.setText(self.language_manager.tr("stop_validate", "Stop Validate"))
            self._update_filter_button_state()
            self.btn_hide_invalid.setStyleSheet(
                AppStyles.button_style(active=True)
            )
            self.progress_manager.start_progress(
                str(self.language_manager.tr('validate', '检测')),
                max_value=self.model.rowCount()
            )
            self.stats_label.setText(
                f"{self.language_manager.tr('validate', '检测')}: "
                f"{self.language_manager.tr('validate_nth', '第{n}次检测').format(n=1)} | "
                f"0/{self.model.rowCount()}"
            )
            self._refresh_failure_reason_entry()
        else:
            self._is_stopping = True
            self._is_validation_retrying = False
            self._validation_retry_urls = None
            self.btn_validate.setText(self.language_manager.tr("validate_button", "Validate"))
            self.progress_manager.hide_progress()
            self.stats_label.setText(self.language_manager.tr('validate_stopped', '检测已停止'))
            self._refresh_failure_reason_entry()
            self.scanner.stop_event.set()
            ValidatorClass = self._get_validator_class()
            ValidatorClass.set_terminating()
            self.scanner.is_validating = False
            self.scanner.scan_state_manager.update_scan_state(self.scanner.scan_id, {
                'is_validating': False
            })
            QtCore.QTimer.singleShot(DelayMs.OSD_FADE, self._finalize_stop_validation)

    def _finalize_stop_validation(self):
        """延迟执行停止验证清理"""
        if not hasattr(self, 'scanner') or self.scanner is None:
            return
        completed = False
        try:
            ValidatorClass = self._get_validator_class()
            ValidatorClass.terminate_all()
            self.scanner.stop_event.set()

            import queue
            q = getattr(self.scanner, 'validation_queue', None)
            if q:
                while not q.empty():
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        break
            sq = getattr(self.scanner, 'scan_queue', None)
            if sq:
                while not sq.empty():
                    try:
                        sq.get_nowait()
                    except queue.Empty:
                        break

            still_running = any(w.is_alive() for w in self.scanner.workers)
            if still_running:
                # 与停止扫描相同：重试期间不能提前清掉终止标记
                QtCore.QTimer.singleShot(DelayMs.FINALIZE_STOP, self._finalize_stop_validation)
                return

            # 已确认没有存活线程，后续即使清理抛错也可以安全清掉终止标记
            completed = True
            self.scanner.workers = []
            ValidatorClass.destroy_all_handles()
            self._set_browse_model()
        except Exception as e:
            log_ui_error(f"停止验证清理失败: {e}")
        finally:
            if completed:
                try:
                    ValidatorClass = self._get_validator_class()
                    ValidatorClass.reset_terminating()
                except Exception as e:
                    logger.debug(f"_finalize_stop_validation: {e}")

    def _on_channel_validated(self, index, valid, latency, resolution, validity=''):
        """处理频道验证结果（_flush_pending_validations 已通过URL更新模型，此方法为辅助更新）"""
        if not (0 <= index < self.model.rowCount()):
            return
        from services.validity_tiers import (
            INVALID, STATUS_TEXT, VALID, VALID_BOOL, valid_bool_for,
        )
        tier = validity or (VALID if valid else INVALID)
        channel_info = {
            'valid': valid_bool_for(tier),
            'validity': tier,
            'latency': latency,
            'resolution': resolution,
            'status': self.language_manager.tr(tier, STATUS_TEXT[tier])
            if tier in VALID_BOOL else STATUS_TEXT[tier],
        }

        # 即时计算质量评分，避免等待批量刷新的 100ms 视觉延迟（仅确证有效）
        if tier == VALID:
            try:
                from services.stream_quality_scorer import StreamQualityScorer
                score_info = StreamQualityScorer.score_from_channel(channel_info)
                channel_info['quality_score'] = score_info.get('total', 0)
                channel_info['quality_grade'] = score_info.get('grade', 'F')
            except Exception as e:
                logger.debug(f"_on_channel_validated: {e}")

        self.model.update_channel(index, channel_info)

    def _on_validation_completed(self):
        """处理验证完成事件"""
        self._refresh_failure_reason_entry()
        self._set_browse_model()
        try:
            self.progress_manager.complete_progress(self.language_manager.tr('validate_completed', '检测完成'))
        except Exception as e:
            logger.debug(f"_on_validation_completed: {e}")
        # 智能重试：对检测为无效的频道进行重试验证
        if self.enable_retry_checkbox.isChecked():
            from services.validity_tiers import INVALID, SUSPECTED, channel_tier
            invalid_urls = []
            for ch in self.model.channels:
                # 疑似（含 no_streams / probe_failed）同样值得再试一轮
                if channel_tier(ch) in (INVALID, SUSPECTED) and ch.get('url'):
                    invalid_urls.append(ch.get('url'))
            if invalid_urls:
                self.logger.info(f"检测有效性完成，{len(invalid_urls)}个无效频道，启动智能重试...")
                self._validation_retry_urls = invalid_urls
                self._validation_retry_count = 0
                self._is_validation_retrying = True
                QtCore.QTimer.singleShot(DelayMs.LAYOUT_SETTLE, self._start_validation_retry)
            else:
                self.logger.info("检测有效性完成，所有频道均有效")
                self.stats_label.setText(self.language_manager.tr("all_channels_valid", "All channels are valid"))
                try:
                    self.btn_validate.setText(self.language_manager.tr("validate_button", "Validate"))
                except Exception as e:
                    logger.debug(f"_on_validation_completed: {e}")
        else:
            from services.validity_tiers import SUSPECTED, VALID, channel_tier
            valid_count = sum(1 for ch in self.model.channels if channel_tier(ch) == VALID)
            suspected_count = sum(1 for ch in self.model.channels if channel_tier(ch) == SUSPECTED)
            total = len(self.model.channels)
            tr = self.language_manager.tr
            self.stats_label.setText(
                f"{tr('validate_completed', '检测完成')} | "
                f"{tr('valid', '有效')}: {valid_count}/{total} | "
                f"{tr('suspected', '疑似')}: {suspected_count}"
            )
            try:
                self.btn_validate.setText(self.language_manager.tr("validate_button", "Validate"))
            except Exception as e:
                logger.debug(f"_on_validation_completed: {e}")

    def _start_validation_retry(self):
        """对无效频道进行智能重试验证"""
        if not hasattr(self, '_validation_retry_urls') or not self._validation_retry_urls:
            return

        if getattr(self, '_is_stopping', False):
            self.logger.info("检测重试被用户停止，不再继续重试")
            self._is_validation_retrying = False
            self._validation_retry_urls = None
            return

        max_retries = 3
        if hasattr(self, '_validation_retry_count') and self._validation_retry_count >= max_retries:
            self.logger.info(f"智能重试已达最大次数({max_retries}次)，停止重试")
            self._is_validation_retrying = False
            self.stats_label.setText(
                self.language_manager.tr("retry_completed", "Smart retry completed")
            )
            return

        retry_timeout, _ = self._get_scan_params(default_timeout=10, timeout_multiplier=2)

        retry_threads = 4
        self._validation_retry_count = (getattr(self, '_validation_retry_count', 0) or 0) + 1
        self._is_validation_retrying = True

        self.logger.info(
            f"智能重试验证(第{self._validation_retry_count}次): "
            f"{len(self._validation_retry_urls)}个URL, 超时={retry_timeout}秒"
        )

        tr = self.language_manager.tr
        task_text = tr('validate', '检测')
        task_type = tr('validate_nth', '第{n}次检测').format(n=self._validation_retry_count + 1)
        self.stats_label.setText(
            f"{task_text}: {task_type} | 0/{len(self._validation_retry_urls)}"
        )

        self.progress_manager.start_progress(
            f"{tr('smart_retry', '智能重试')} #{self._validation_retry_count}",
            max_value=len(self._validation_retry_urls)
        )

        self.btn_validate.setText(tr("stop_validate", "Stop Validate"))

        self.scanner.start_scan_from_urls(
            self._validation_retry_urls,
            retry_threads,
            retry_timeout,
            user_agent=self.user_agent_input.text() or None,
            referer=self.referer_input.text() or None,
            is_validation_retry=True
        )
        self._refresh_failure_reason_entry()
        self._set_scan_model()

    def _start_suspected_recheck(self) -> bool:
        """扫描结束后复核「疑似」项；返回 True 表示已启动复核。

        复核固定 4 并发、超时至少 15s，不使用用户主轮次的线程数设置，
        只有用户勾选「复核疑似」才会执行。
        """
        checkbox = getattr(self, 'enable_suspected_recheck_checkbox', None)
        if checkbox is None or not checkbox.isChecked():
            return False
        if getattr(self, '_is_stopping', False):
            return False

        from services.validity_tiers import SUSPECTED, channel_tier
        suspect_count = sum(
            1 for ch in self.model.channels if channel_tier(ch) == SUSPECTED
        )
        if suspect_count == 0:
            return False
        if not hasattr(self, 'scanner') or self.scanner is None:
            return False

        scan_timeout, _ = self._get_scan_params()
        recheck_timeout = max(SUSPECTED_RECHECK_TIMEOUT_MIN, scan_timeout)
        self.logger.info(
            f"疑似复核: 并发={SUSPECTED_RECHECK_THREADS}, 超时={recheck_timeout}s"
        )

        self.scanner.start_validation(
            self.model,
            SUSPECTED_RECHECK_THREADS,
            recheck_timeout,
            self.user_agent_input.text() or None,
            self.referer_input.text() or None,
            only_suspected=True,
            is_suspected_recheck=True,
        )
        self._refresh_failure_reason_entry()
        self._set_scan_model()
        self.btn_validate.setText(self.language_manager.tr("stop_validate", "Stop Validate"))
        self.progress_manager.start_progress(
            str(self.language_manager.tr('recheck_suspected', '复核疑似')),
            max_value=max(1, suspect_count)
        )
        return True

    def _on_suspected_recheck_completed(self):
        """疑似复核完成：刷新三档统计，再回到原有的智能重试流程。"""
        self._refresh_failure_reason_entry()
        self._set_browse_model()
        try:
            self.progress_manager.complete_progress(
                self.language_manager.tr('recheck_completed', '疑似复核完成')
            )
        except Exception as e:
            logger.debug(f"_on_suspected_recheck_completed: {e}")

        try:
            self.btn_validate.setText(self.language_manager.tr("validate_button", "Validate"))
        except Exception as e:
            logger.debug(f"_on_suspected_recheck_completed: {e}")

        from services.validity_tiers import SUSPECTED, VALID, channel_tier
        valid_count = sum(1 for ch in self.model.channels if channel_tier(ch) == VALID)
        suspected_count = sum(1 for ch in self.model.channels if channel_tier(ch) == SUSPECTED)
        total = len(self.model.channels)
        tr = self.language_manager.tr
        self.stats_label.setText(
            f"{tr('recheck_completed', '疑似复核完成')} | "
            f"{tr('valid', '有效')}: {valid_count}/{total} | "
            f"{tr('suspected', '疑似')}: {suspected_count}"
        )

        if getattr(self, '_is_stopping', False):
            self._is_stopping = False
            return
        if self.enable_retry_checkbox.isChecked():
            QtCore.QTimer.singleShot(DelayMs.LAYOUT_SETTLE, self._handle_retry_scan)

    def _on_validation_retry_completed(self):
        """处理验证重试扫描完成事件"""
        self._refresh_failure_reason_entry()
        try:
            self.progress_manager.complete_progress(self.language_manager.tr('validate_completed', '检测完成'))
        except Exception as e:
            logger.debug(f"_on_validation_retry_completed: {e}")
        try:
            self._reset_scan_buttons()
        except Exception as e:
            logger.debug(f"_on_validation_retry_completed: {e}")

        if getattr(self, '_is_stopping', False):
            self.logger.info("检测重试被用户停止")
            self._is_validation_retrying = False
            self._validation_retry_urls = None
            self._is_stopping = False
            return

        from services.validity_tiers import INVALID, SUSPECTED, VALID, channel_tier
        found_urls = set()
        if hasattr(self, 'model') and self.model:
            for ch in self.model.channels:
                if channel_tier(ch) == VALID and ch.get('url'):
                    found_urls.add(ch.get('url'))

        url_to_index = {}
        for i, ch in enumerate(self.model.channels):
            url = ch.get('url', '')
            if url and channel_tier(ch) in (INVALID, SUSPECTED):
                url_to_index.setdefault(url, i)

        newly_valid = 0
        remaining_invalid = []
        for url in getattr(self, '_validation_retry_urls', []):
            if url in found_urls and url in url_to_index:
                idx = url_to_index[url]
                self.model.update_channel(idx, {
                    'valid': True, 'validity': VALID,
                    'status': self.language_manager.tr('valid', '有效'),
                })
                newly_valid += 1
            else:
                remaining_invalid.append(url)

        self._validation_retry_urls = remaining_invalid

        if newly_valid > 0:
            self.logger.info(f"验证重试发现 {newly_valid} 个新有效频道")

        max_retries = 3
        current_count = getattr(self, '_validation_retry_count', 0) or 0

        if remaining_invalid and current_count < max_retries:
            if getattr(self, '_is_stopping', False):
                self.logger.info("检测重试被用户停止，不启动下一轮")
                self._is_validation_retrying = False
                return
            self.logger.info(f"仍有 {len(remaining_invalid)} 个无效频道，继续智能重试(第{current_count + 1}/{max_retries}次)...")
            QtCore.QTimer.singleShot(DelayMs.OSD_FADE, self._start_validation_retry)
        else:
            self._is_validation_retrying = False
            if remaining_invalid:
                self.logger.info(f"智能重试完成({max_retries}次)，仍剩{len(remaining_invalid)}个无效频道")
            else:
                self.logger.info("智能重试完成，所有无效频道已全部恢复有效")
            self.stats_label.setText(
                self.language_manager.tr("retry_completed", "Smart retry completed")
            )
            self._validation_retry_urls = None

    @QtCore.Slot(dict)
    def _on_channel_found(self, channel_info):
        """处理发现有效频道事件"""
        self._invalidate_channels_cache()
        from services.validity_tiers import STATUS_TEXT, channel_tier
        tier = channel_tier(channel_info)
        if tier:
            channel_info['status'] = STATUS_TEXT[tier]
        self.model.add_channel(channel_info)

    @QtCore.Slot()
    def _on_scan_completed(self):
        """处理扫描完成事件"""
        if not hasattr(self, 'scanner') or self.scanner is None:
            return
        self._refresh_failure_reason_entry()
        was_stopping = getattr(self, '_is_stopping', False)

        self._set_browse_model()
        self._update_filter_button_state()

        if hasattr(self, '_validation_retry_urls') and self._validation_retry_urls:
            self._on_validation_retry_completed()
            return

        self._is_stopping = False

        is_retry = self.scan_state_manager.is_retry_scan(self.retry_id)

        try:
            self.progress_manager.complete_progress(self.language_manager.tr('scan_completed', '扫描完成'))
        except Exception as e:
            logger.debug(f"_on_scan_completed: {e}")

        try:
            self._reset_scan_buttons()
        except Exception as e:
            logger.debug(f"_on_scan_completed: {e}")

        try:
            self.btn_validate.setText(self.language_manager.tr("validate_button", "Validate"))
        except Exception as e:
            logger.debug(f"_on_scan_completed: {e}")

        if was_stopping:
            return

        if not is_retry:
            if self._start_suspected_recheck():
                return
            if self.enable_retry_checkbox.isChecked():
                QtCore.QTimer.singleShot(DelayMs.LAYOUT_SETTLE, self._handle_retry_scan)
        else:
            self._handle_retry_scan_completed()

    def _refresh_failure_reason_entry(self):
        """按当前轮次账本刷新「失败原因(N)」入口。

        账本按 URL 去重，按钮上的 N 是去重后的数量；统计栏的「无效」
        仍是按次数累加，两者口径不同，弹窗里会写清楚。
        """
        btn = getattr(self, 'failure_reason_btn', None)
        if btn is None:
            return

        entries = []
        try:
            if hasattr(self, 'scanner') and self.scanner is not None:
                entries = self.scanner.scan_state_manager.get_invalid_urls(
                    self.scanner.scan_id
                ) or []
        except Exception as e:
            self.logger.debug(f"读取失败原因账本失败: {e}")

        count = len(entries)
        self._failure_reason_count = count
        if count <= 0:
            btn.hide()
            return

        tr = self.language_manager.tr
        btn.setText(tr('failure_reason_button', '失败原因({count})').format(count=count))
        btn.setToolTip(tr(
            'failure_reason_button_tooltip',
            '按 URL 去重统计；点击查看本轮失败原因明细'
        ))
        btn.show()

    def _show_failure_reasons_dialog(self):
        """打开失败原因明细弹窗（按原因分组、URL 分页加载）。"""
        from utils.failure_reasons import group_invalid_entries

        entries = []
        try:
            if hasattr(self, 'scanner') and self.scanner is not None:
                entries = self.scanner.scan_state_manager.get_invalid_urls(
                    self.scanner.scan_id
                ) or []
        except Exception as e:
            self.logger.debug(f"读取失败原因账本失败: {e}")

        if not entries:
            self._refresh_failure_reason_entry()
            return

        tr = self.language_manager.tr
        groups = group_invalid_entries(entries, tr)
        dialog = _FailureReasonDialog(
            groups,
            len(entries),
            title=tr('failure_reason_title', '失败原因明细'),
            note=tr(
                'failure_reason_note',
                '仅统计本轮无效项，按 URL 去重；与统计栏「无效」按次数累加的口径可能不同。'
                '疑似项（如「HTTP 200 无媒体特征」）不计入无效原因。'
            ),
            tr=tr,
            parent=self,
        )
        self._exec_themed_dialog(dialog)

    @QtCore.Slot(dict)
    def _update_stats_display(self, stats_data):
        """更新统计信息显示，包括扫描次数"""
        try:
            if not hasattr(self, 'stats_label') or not self.stats_label:
                self.logger.error("状态栏统计标签不存在")
                return

            stats = stats_data.get('stats', stats_data)
            is_validation = stats_data.get('is_validation', False)
            elapsed = time.strftime("%H:%M:%S", time.gmtime(stats.get('elapsed', 0)))

            is_validation_retrying = getattr(self, '_is_validation_retrying', False)

            retry_count = self.scan_state_manager.get_retry_count(self.retry_id)
            is_retry_scan = self.scan_state_manager.is_retry_scan(self.retry_id)

            tr = self.language_manager.tr

            if is_validation:
                task_text = tr('validate', '检测')
                if is_validation_retrying:
                    validation_retry_count = getattr(self, '_validation_retry_count', 0) or 0
                    task_type = tr('validate_nth', '第{n}次检测').format(n=validation_retry_count + 1)
                elif is_retry_scan:
                    task_type = tr('retry_nth', '第{n}次重试').format(n=retry_count)
                else:
                    task_type = tr('validate_nth', '第{n}次检测').format(n=1)
            else:
                task_text = tr('scan', '扫描')
                if is_retry_scan:
                    task_type = tr('retry_nth', '第{n}次重试').format(n=retry_count)
                elif retry_count > 0:
                    task_type = tr('scan_nth', '第{n}次扫描').format(n=retry_count + 1)
                else:
                    task_type = tr('scan_nth', '第{n}次扫描').format(n=1)

            total_text = tr('scan_total', '本次总数')
            valid_text = tr('valid', '有效')
            suspected_text = tr('suspected', '疑似')
            invalid_text = tr('invalid', '无效')
            time_text = tr('time_elapsed', '耗时')

            stats_text = (
                f"{task_text}: {task_type} | "
                f"{total_text}: {stats.get('total', 0)} | "
                f"{valid_text}: {stats.get('valid', 0)} | "
                f"{suspected_text}: {stats.get('suspected', 0)} | "
                f"{invalid_text}: {stats.get('invalid', 0)} | "
                f"{time_text}: {elapsed}"
            )
            self.stats_label.setText(stats_text)
            self._update_filter_button_state(stats)
        except Exception as e:
            self.logger.error(f"更新统计信息显示失败: {e}", exc_info=True)

    def _handle_retry_scan(self):
        """处理重试扫描"""
        if getattr(self, '_is_stopping', False):
            self.logger.info("重试扫描被用户停止，不再继续")
            return
        self.logger.debug("=== _handle_retry_scan 方法开始 ===")

        # 使用重试扫描状态上下文管理器
        with RetryScanStateContext(self.retry_id, self):
            self._handle_retry_scan_internal()

    def _handle_retry_scan_internal(self):
        """内部重试扫描处理方法"""
        if getattr(self, '_is_stopping', False):
            self.logger.info("重试扫描被用户停止，不再继续")
            return
        # 增加重试计数（每次进入重试扫描时）
        self.scan_state_manager.increment_retry_count(self.retry_id)
        retry_count = self.scan_state_manager.get_retry_count(self.retry_id)
        self.logger.debug(f"当前重试次数：{retry_count}")

        # 检查是否超过最大重试次数
        max_retries = 3
        if retry_count > max_retries:
            self.logger.info(f"已达到最大重试次数 ({max_retries})，停止重试")
            # 使用 clear_failed_channels 代替不存在的 reset_retry_scan
            self.scan_state_manager.clear_failed_channels(self.retry_id)
            return

        # 收集失败的频道
        self._collect_failed_channels()

        failed_channels = self.scan_state_manager.get_failed_channels(self.retry_id)
        self.logger.debug(f"收集到的失败频道数量: {len(failed_channels)}")

        if not failed_channels:
            self.logger.debug("没有失败的频道需要重试")
            self.logger.debug("=== _handle_retry_scan 方法结束（无失败频道）===")
            return

        # 记录当前的有效频道数，用于判断是否找到了新的有效频道
        current_valid_count = self._count_valid_channels()
        self.scan_state_manager.update_last_retry_valid_count(self.retry_id, current_valid_count)
        self.logger.debug(f"当前有效频道数: {current_valid_count}")

        self._start_retry_scan()

        self.logger.debug("=== _handle_retry_scan 方法结束 ===")

    def _collect_failed_channels(self):
        """收集失败的频道URL，基于失败原因进行智能重试"""
        # 从扫描状态管理器获取需要重试的 URL 列表（基于失败原因）
        if hasattr(self, 'scanner') and self.scanner:
            # 获取需要重试的 URL（基于失败原因过滤）
            retry_urls = self.scan_state_manager.get_retry_urls(self.scanner.scan_id)

            # 获取已经重试过的 URL，避免重复重试
            retried_urls = self.scan_state_manager.get_retried_urls(self.retry_id)

            # 过滤掉已经重试过的 URL
            new_retry_urls = [url for url in retry_urls if url not in retried_urls]

            self.logger.debug(f"智能重试：原始={len(retry_urls)}, 已重试={len(retried_urls)}, 新重试={len(new_retry_urls)}")

            # 清空之前的失败频道列表，避免累积
            self.scan_state_manager.clear_failed_channels(self.retry_id)

            # 批量添加到重试扫描状态管理器，优化内存使用
            batch_size = 1000
            total_count = len(new_retry_urls)

            for i in range(0, total_count, batch_size):
                batch = new_retry_urls[i:i+batch_size]
                for url in batch:
                    self.scan_state_manager.add_failed_channel(self.retry_id, url)
                    # 立即标记为已重试，避免重复
                    self.scan_state_manager.add_retried_url(self.retry_id, url)

                # 每处理一批后让出CPU，避免UI卡顿
                if i + batch_size < total_count:
                    time.sleep(0.001)

            # 减少日志输出，避免日志过多
            if total_count > 1000:
                self.logger.debug(f"智能重试: 基于失败原因筛选出 {total_count} 个需要重试的URL (大量URL，简化日志)")
                # 只记录前2个需要重试的URL
                for i in range(min(2, total_count)):
                    url = retry_urls[i]
                    self.logger.debug(f"重试URL示例 {i}: {url[:50]}")
                if total_count > 2:
                    self.logger.debug(f"... 还有 {total_count - 2} 个URL")
            else:
                self.logger.debug(f"智能重试: 基于失败原因筛选出 {total_count} 个需要重试的URL")
                # 只记录前3个需要重试的URL
                for i in range(min(3, total_count)):
                    url = retry_urls[i]
                    self.logger.debug(f"重试URL {i}: {url[:50]}")
        else:
            self.logger.warning("ScannerController不存在，无法获取需要重试的URL列表")

        failed_channels = self.scan_state_manager.get_failed_channels(self.retry_id)
        self.logger.debug(f"智能重试收集完成: 需要重试的URL数={len(failed_channels)}")

        # 如果重试URL数量很大，记录警告信息
        if len(failed_channels) > 10000:
            self.logger.warning(f"警告: 有 {len(failed_channels)} 个URL需要重试，可能需要较长时间")
        elif len(failed_channels) > 0:
            # 记录智能重试信息
            self.logger.debug("智能重试开始，准备扫描失败的频道")

    def _count_valid_channels(self):
        """统计当前确证有效的频道数量（疑似不计入）"""
        from services.validity_tiers import VALID, channel_tier
        return sum(1 for ch in self.model.channels if channel_tier(ch) == VALID)

    def _start_retry_scan(self):
        """启动重试扫描 - 第二阶段深度扫描"""
        if getattr(self, '_is_stopping', False):
            self.logger.info("重试扫描被用户停止，不启动新轮次")
            return
        if not hasattr(self, 'scanner') or self.scanner is None:
            log_ui_error("扫描器未初始化，无法启动重试扫描")
            return
        self.logger.debug("启动重试扫描（第二阶段深度扫描）...")

        # 从扫描状态管理器获取失败的频道
        failed_channels = self.scan_state_manager.get_failed_channels(self.retry_id)

        if not failed_channels:
            self.logger.debug("没有失败的频道需要重试")
            return

        # 直接使用failed_channels作为retry_urls，因为它们都是URL字符串的列表
        retry_urls = failed_channels

        # 智能重试使用更长的超时时间，提高慢速频道的检出率
        retry_timeout, _ = self._get_scan_params(default_timeout=10, timeout_multiplier=2)

        self.logger.info(f"智能重试扫描: {len(retry_urls)} 个URL, 超时={retry_timeout}秒")

        # 使用4个扫描线程（与主扫描一致）
        retry_threads = 4

        # 启动深度重试扫描
        self.progress_manager.start_progress(
            str(self.language_manager.tr('retry_scan', '重试扫描')),
            max_value=len(retry_urls)
        )
        self.scanner.start_scan_from_urls(
            retry_urls,
            retry_threads,
            retry_timeout,
            user_agent=self.user_agent_input.text() or None,
            referer=self.referer_input.text() or None
        )
        self._set_scan_model()
        self._set_scan_button_text('stop_scan', '停止扫描')
        self._set_append_scan_button_text('stop_scan', '停止扫描')

    def _handle_retry_scan_completed(self):
        if getattr(self, '_is_stopping', False):
            self.logger.info("重试扫描被用户停止，不再继续")
            self.scan_state_manager.clear_failed_channels(self.retry_id)
            return
        retry_count = self.scan_state_manager.get_retry_count(self.retry_id)
        max_retries = 3

        if retry_count >= max_retries:
            self.logger.info(f"已达到最大重试次数 ({max_retries})，结束重试扫描")
            self.scan_state_manager.clear_failed_channels(self.retry_id)
            return

        current_valid_count = self._count_valid_channels()
        last_valid_count = self.scan_state_manager.get_last_retry_valid_count(self.retry_id)

        new_valid = current_valid_count - last_valid_count
        self.logger.info(f"重试扫描完成: 新增有效={new_valid}, 总有效={current_valid_count}, 重试次数={retry_count}")

        # 改进的重试策略：只要还有失败的频道且未达上限，就继续重试
        # 不再要求必须发现新有效频道才继续（因为超时短可能导致误判）
        failed_channels = self.scan_state_manager.get_failed_channels(self.retry_id)

        if retry_count < max_retries and failed_channels and len(failed_channels) > 0:
            # 还有失败频道且重试次数未达上限，继续重试
            self.logger.info(f"还有{len(failed_channels)}个失败频道，继续重试 (第{retry_count + 1}次)")
            self.scan_state_manager.update_last_retry_valid_count(self.retry_id, current_valid_count)
            # 延迟启动下一次重试，让状态有时间更新
            QtCore.QTimer.singleShot(DelayMs.OSD_FADE, self._handle_retry_scan)
        else:
            if not failed_channels or len(failed_channels) == 0:
                self.logger.info("没有更多失败频道需要重试，结束重试扫描")
            elif retry_count >= max_retries:
                self.logger.info(f"重试次数已达上限 ({max_retries})，结束重试扫描")
            else:
                self.logger.info("结束重试扫描")
            # 使用 clear_failed_channels 代替不存在的 reset_retry_scan
            self.scan_state_manager.clear_failed_channels(self.retry_id)

    def save_before_exit(self):
        """退出前保存配置"""
        try:
            if hasattr(self, 'config'):
                timeout_val = 5
                threads_val = 4
                if hasattr(self, 'timeout_input'):
                    timeout_val = self.timeout_input.text()
                if hasattr(self, 'threads_input'):
                    threads_val = self.threads_input.text()
                self.config.save_network_settings(
                    url=self.ip_range_input.currentText(),
                    timeout=timeout_val,
                    threads=threads_val,
                    user_agent=self.user_agent_input.text(),
                    referer=self.referer_input.text()
                )
                self.logger.info("配置已保存")
        except Exception as e:
            self.logger.error(f"保存配置失败: {e}")
