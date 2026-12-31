"""播放呈现域：播放状态、进度/Seek 与 EPG 节目信息。

原先由 PlaybackMixin / ProgressMixin / EpgMixin 三个类分摊，但它们共用
play_state、current_channel、_progress_time_mode、catchup_program 与 epg_parser：
进度条要读播放状态决定 seek 分支，播放错误/重连要写进度条与状态栏，EPG 回看入口
又要切播放模式。合并为一个协作对象后，播放链路与它的呈现不再跨类约定。
"""

from datetime import date, datetime, timedelta
from typing import Any, Dict, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu

from core.log_manager import global_logger as logger
from controllers.main_window_protocol import CatchupProgram
from ui.styles import AppStyles
from utils.platform_utils import wayland_set_geometry
from utils.thread_safety import safe_single_shot

from .context_mixin import PlayerContextMixin



class PlaybackViewMixin(PlayerContextMixin):
    """播放呈现：播放控制/错误重连 + 进度与 Seek + EPG 节目信息。"""

    # ---- 本域持有的播放/进度/时移状态与节目信息缓存 ----
    RECONNECT_DELAY_MS = 2000
    SLIDER_DEBOUNCE_MS = 100
    _progress_total_seconds: float = 3600
    _progress_time_mode: str = 'hour'
    _progress_program_start: Optional[datetime] = None
    _progress_program_end: Optional[datetime] = None
    _network_base_info: str = ''
    last_catchup_state: bool = False
    _last_epg_refresh: float = 0
    _pending_catchup_progress: float = 0
    _target_catchup_progress: float = 0
    _catchup_start_time: float = 0
    _catchup_start_progress: float = 0
    _timeshift_start_time = None
    _epg_hidden_by_local_file: bool = False
    _live_timeshift_seconds = 0
    catchup_program: Optional[CatchupProgram] = None
    _suppress_volume_osd = False
    _last_media_info: Optional[Dict[str, Any]] = None
    _last_info_key: Optional[str] = None
    current_epg_date: Optional[date] = None

    # ---------------------------------------------------------------
    # 播放控制、错误与重连、时移续播
    # ---------------------------------------------------------------

    """从 IPTVPlayer 提取的播放控制职责"""

    def toggle_osd(self, checked=None):
        self.ui_ctrl.toggle_osd(checked)

    def toggle_play(self):
        self.playback_ctrl.toggle_play()

    def stop_playback(self):
        self.playback_ctrl.stop_playback()

    def set_volume(self, value):
        self.playback_ctrl.set_volume(value)
        if not self._suppress_volume_osd and not self._osd_visible:
            self._show_osd_feedback(f"{self.language_manager.tr('osd_volume', 'Volume')}: {value}%")

    def toggle_mute(self):
        self._suppress_volume_osd = True
        self.playback_ctrl.toggle_mute()
        if not self._osd_visible:
            if self.playback_ctrl.is_muted_state:
                self._show_osd_feedback(self.language_manager.tr('osd_muted', 'Muted'))
            else:
                vol = self.volume_slider.value() if hasattr(self, 'volume_slider') else 0
                self._show_osd_feedback(f"{self.language_manager.tr('osd_volume', 'Volume')}: {vol}%")
        self._suppress_volume_osd = False

    def _show_osd_feedback(self, text: str):
        if hasattr(self, 'player_controller') and self.player_controller:
            self.player_controller.show_osd(text, 2000)

    def play_channel(self, channel):
        # 快速连点换台不在这里拦截：切换窗口内的请求由控制器排队，最后一次请求生效
        self.playback_ctrl.play_channel(channel)
        if channel and channel.get('url'):
            self.favorites_ctrl.on_channel_played(channel)

    def _do_play_channel(self, channel):
        self.playback_ctrl._do_play_channel(channel)

    def on_play_error(self, error_msg):
        from utils.playback_error import classify_playback_error
        tr = self.language_manager.tr
        logger.error(f"播放错误：{error_msg}")
        key, default = classify_playback_error(error_msg)
        hint = tr(key, default)
        if self.current_channel:
            channel_name = self.current_channel.get('name', tr('unknown_channel', 'Unknown Channel'))
            self.status_bar_show_message(f"{tr('play_error', 'Play Error')}: {channel_name} - {hint}")
        else:
            self.status_bar_show_message(f"{tr('play_error', 'Play Error')}: {hint}")
        # 状态栏只说下一步动作；原始错误留在日志与连接状态文案里
        if hasattr(self, 'remain_label') and self.remain_label:
            self.remain_label.setText(hint)

    def on_source_connecting(self, url):
        """loadfile 已发出但尚未出流：明确显示"正在连接"，避免假"正在播放"。"""
        tr = self.language_manager.tr
        name = ''
        if self.current_channel:
            name = self.current_channel.get('name', '')
        text = f"{tr('connecting', '正在连接')}: {name or url}"
        self.status_bar_show_message(text)
        if hasattr(self, 'remain_label') and self.remain_label:
            self.remain_label.setText(tr('connecting_label', '连接中…'))

    def _on_reconnect_requested(self, url):
        tr = self.language_manager.tr
        pc = self.player_controller
        if getattr(pc, '_reconnect_exhausted', False):
            logger.debug("重连已耗尽，忽略 reconnect_requested")
            return
        if self.current_channel:
            channel_name = self.current_channel.get('name', '')
            self.status_bar_show_message(
                f"{tr('reconnecting', 'Reconnecting')}: {channel_name} "
                f"({self.player_controller._reconnect_count}/{self.player_controller._max_reconnect})")

        # 退避时长由 ReconnectBudget 计算（1/2/4/8/15 秒），不再固定 2 秒
        delay_ms = getattr(pc, '_next_reconnect_delay_ms', 0) or self.RECONNECT_DELAY_MS

        def _reconnect_callback():
            try:
                self._do_reconnect(url)
            except RuntimeError:
                pass

        safe_single_shot(delay_ms, self, _reconnect_callback)

    def _on_timeshift_continue(self):
        # 回看流的URL带endTime，节目播完服务器会切断流触发EOF，
        # 同样需要自动续播到下一节目（时移同理）
        if self.play_state.is_catchup_or_timeshift:
            logger.info("回看/时移流播放到终点，自动续播")
            self.catchup_ctrl.continue_timeshift()
            # 续播兜底：只有确认已停流（既未播放也未暂停，且不在缓冲/加载中）
            # 才退回直播。原先固定 8 秒判定，慢源/IPv6 回退尚未出画面就被误判失败。
            attempts = {'n': 0}

            def _check_catchup_resume():
                try:
                    pc = self.player_controller
                    if not pc:
                        return
                    if getattr(pc, 'is_playing', False) or getattr(pc, 'is_paused', False):
                        return
                    if getattr(pc, '_user_stopped', False):
                        return
                    buffering = False
                    try:
                        buffering = bool((pc.get_buffer_state() or {}).get('buffering', False))
                    except Exception:
                        pass
                    if (buffering or getattr(pc, '_switching_channel', False)) and attempts['n'] < 2:
                        attempts['n'] += 1
                        logger.info("时移/回看续播仍在缓冲，延长等待后再次检查")
                        safe_single_shot(12000, self, _check_catchup_resume)
                        return
                    if not self.current_channel:
                        return
                    tr = self.language_manager.tr
                    logger.warning("时移/回看续播多次等待后仍未播放，退回直播")
                    self.status_bar_show_message(
                        f"{tr('timeshift_failed_back_to_live', '时移播放失败，退回直播')}: "
                        f"{self.current_channel.get('name', '')}")
                    self.playback_ctrl.play_channel(self.current_channel)
                except RuntimeError:
                    pass
            safe_single_shot(10000, self, _check_catchup_resume)
        else:
            # 直播网络流 EOF（服务器主动断流）：此前该信号在直播模式下无人处理，
            # 会停在 play_state=False 的停止态。这里按断线处理并重连。
            # 注意：网络点播（有已知时长）播完不应重连，否则会从头循环播放。
            pc = getattr(self, 'player_controller', None)
            if pc and not getattr(pc, '_user_stopped', False) and self.current_channel:
                # 直播 TS 的 duration 可能被服务端关闭连接后估出非 0 值，进度条随之
                # 被标记为 'vod'，不能只凭它判断点播。播放状态仍是直播（play_state.is_live）
                # 时一律按断流重连；只有非直播态的点播才视为正常结束。
                is_live_mode = bool(getattr(self.play_state, 'is_live', False))
                if not is_live_mode and getattr(self, '_progress_time_mode', None) == 'vod':
                    logger.info("点播文件播放结束，不自动重连")
                    return
                logger.info("直播流播放到终点，触发重连续播")
                self.playback_ctrl.on_live_disconnect(pc.current_url, reason='live_eof')

    def _do_reconnect(self, url):
        pc = self.player_controller
        if pc._user_stopped or pc._reconnect_exhausted:
            return
        # 重连延迟期间若新流已经成功加载，就不要再次重启播放（会造成闪断）
        if getattr(pc, 'is_playing', False):
            logger.debug("重连跳过：播放已恢复")
            return
        if self.current_channel:
            if self.play_state.is_catchup_or_timeshift:
                tr = self.language_manager.tr
                channel_name = self.current_channel.get('name', '')
                logger.info(f"时移/回看播放失败，自动退回直播: {channel_name}")
                self.status_bar_show_message(
                    f"{tr('timeshift_failed_back_to_live', '时移播放失败，退回直播')}: {channel_name}"
                )
            # 标记这是重连发起的 play：play() 不能重置重连计数，否则会无限循环
            pc._reconnect_in_progress = True
            try:
                self.playback_ctrl.play_channel(self.current_channel)
            finally:
                pc._reconnect_in_progress = False

    def on_live_media_info_updated(self, info: Dict[str, Any]):
        self.ui_ctrl.on_live_media_info_updated(info)

    def adjust_window_size_to_video(self):
        if not self.player_controller:
            return

        try:
            resolution = self.player_controller.get_video_resolution()
            if not resolution:
                return

            parts = resolution.split('x')
            if len(parts) != 2:
                return

            video_width = int(parts[0])
            video_height = int(parts[1])

            if video_width <= 0 or video_height <= 0:
                return

            current_height = self.height()
            current_width = self.width()

            max_video_width = 1920
            if video_width > max_video_width:
                original_video_width = video_width
                video_width = max_video_width
                video_height = int(video_height * (max_video_width / original_video_width))

            scale = current_height / video_height
            new_window_width = int(video_width * scale)
            new_window_width = max(800, min(new_window_width, 1920))

            if abs(new_window_width - current_width) < 50:
                return

            current_geometry = self.geometry()
            center_x = current_geometry.x() + current_geometry.width() // 2
            center_y = current_geometry.y() + current_geometry.height() // 2

            new_x = center_x - new_window_width // 2
            new_y = center_y - current_height // 2

            wayland_set_geometry(self, new_x, new_y, new_window_width, current_height)

        except Exception as e:
            logger.debug(f"调整窗口大小异常: {e}")

    def update_media_info(self):
        self.ui_ctrl.update_media_info()

    def _on_playback_position_updated(self, current_time_ms, total_time_ms, position):
        prev_total = getattr(self, '_cached_total_time_ms', 0) or 0
        self._cached_current_time_ms = current_time_ms
        self._cached_total_time_ms = total_time_ms
        self._cached_position = position
        if ((not prev_total or prev_total <= 0) and total_time_ms and total_time_ms > 0
                and self._is_local_file()):
            logger.warning(f"[GOT_DURATION] total={total_time_ms:.0f}ms cur={current_time_ms:.0f}ms pos={position:.4f}")
        self.update_floating_panel_info()

    def update_floating_panel_info(self):
        self.ui_ctrl.update_floating_panel_info()


    # ---------------------------------------------------------------
    # 进度条映射、预览与 seek 分发
    # ---------------------------------------------------------------

    """从 IPTVPlayer 提取的进度条/Seek 职责"""

    def _map_slider_to_stream_position(self, slider_seconds, seek_range):
        buffer_start = seek_range.get('buffer_start', 0)
        buffer_end = seek_range.get('buffer_end', 0)

        if getattr(self, '_progress_time_mode', None) == 'epg' and self._progress_program_start:
            try:
                target_wallclock = self._progress_program_start + timedelta(seconds=slider_seconds)
                now = datetime.now()
                offset_from_live = (now - target_wallclock).total_seconds()
                target_pos = buffer_end - offset_from_live
                return target_pos
            except (ValueError, TypeError, AttributeError):
                pass

        try:
            now = datetime.now()
            hour_start = now.replace(minute=0, second=0, microsecond=0)
            target_wallclock = hour_start + timedelta(seconds=slider_seconds)
            offset_from_live = (now - target_wallclock).total_seconds()
            target_pos = buffer_end - offset_from_live
            return target_pos
        except (ValueError, TypeError, AttributeError):
            pass

        total_seconds = self._progress_total_seconds
        if total_seconds <= 0:
            total_seconds = 3600
        ratio = slider_seconds / total_seconds
        return buffer_start + (buffer_end - buffer_start) * ratio

    def _set_progress_range(self, total_seconds):
        self._progress_total_seconds = total_seconds
        self.program_progress.setRange(0, int(total_seconds))

    def _set_progress_value(self, seconds):
        if self.program_progress.isSliderDown():
            return
        # 方向键长按 seek 预览期间，进度条由键盘处理器驱动
        if getattr(self, '_seek_preview_active', False):
            return
        v = max(0, min(int(seconds), self.program_progress.maximum()))
        self.program_progress.setValue(v)


    def _get_progress_seconds(self):
        return self.program_progress.value()

    def _get_current_program_duration(self):
        try:
            if self.current_channel:
                channel_name, tvg_id, tvg_name, comma_name = self._get_epg_match_params()
                current_program = self.epg_parser.get_current_program(channel_name, tvg_id, tvg_name=tvg_name, comma_name=comma_name)
                if current_program:
                    start_time = datetime.fromisoformat(current_program.get('start', ''))
                    end_time = datetime.fromisoformat(current_program.get('end', ''))
                    duration = int((end_time - start_time).total_seconds())
                    if duration > 0:
                        return duration
        except (ValueError, KeyError, TypeError):
            pass
        return 0

    def _check_program_change(self):
        is_catchup = self.play_state.is_catchup_or_timeshift
        if is_catchup:
            return

        if self._is_local_file():
            return

        try:
            if not self.current_channel or not self.player_controller:
                return

            channel_name, tvg_id, tvg_name, comma_name = self._get_epg_match_params()
            current_program = self.epg_parser.get_current_program(channel_name, tvg_id, tvg_name=tvg_name, comma_name=comma_name)

            if current_program:
                program_id = current_program.get('start', '') + current_program.get('end', '')
                last_id = getattr(self, '_last_program_id', None)

                if last_id != program_id:
                    logger.info(f"检测到节目切换，更新UI信息 (last={last_id}, new={program_id})")
                    self._live_timeshift_seconds = 0
                    desc = current_program.get('desc', '') or self.language_manager.tr('no_program_desc', 'No program description')
                    if hasattr(self, 'program_desc') and self.program_desc:
                        self.program_desc.setText(desc)
                    if hasattr(self, 'program_progress'):
                        new_duration = self._get_current_program_duration()
                        if new_duration > 0:
                            self._set_progress_range(new_duration)
                            self._set_progress_value(0)

                self._last_program_id = program_id
            else:
                self._last_program_id = None
        except Exception as e:
            logger.debug("节目切换检测异常: {}".format(e))

    def _on_progress_slider_pressed(self):
        self._stop_auto_hide_timer()
        self._live_seek_unavailable = False
        if self._is_live_seek_unavailable():
            # 直播链路没有可回退缓冲：不要冻结进度更新/吞掉拖动，直接给出说明
            self._live_seek_unavailable = True
            self.status_bar_show_message(
                self.language_manager.tr(
                    "live_seek_unavailable",
                    "直播流暂不支持拖动，可在节目单中选择「可回看」节目回看"
                )
            )
            return
        self._disable_progress_auto_update = True

    def _on_progress_seek_blocked(self):
        """直播态进度条已禁用拖动，点击时给出明确说明而不是静默无响应。"""
        self._stop_auto_hide_timer()
        self.status_bar_show_message(
            self.language_manager.tr(
                "live_seek_disabled",
                "直播状态下进度条不可拖动，可在节目单中选择「可回看」节目回看"
            )
        )

    def _is_live_seek_unavailable(self):
        """直播态进度条是否禁止拖动。

        支持回看/时移的频道（有 catchup_source）可以按目标墙钟位置重建时移流，
        当前正在播出的节目因此也能回看，不能整体禁用拖动；
        只有纯直播（不支持回看）才禁用。
        """
        try:
            if self.play_state.is_catchup_or_timeshift:
                return False
            if getattr(self, '_progress_time_mode', None) == 'vod':
                return False
            if self._get_live_catchup_source():
                return False
            return getattr(self, 'player_controller', None) is not None
        except Exception:
            return False

    def _get_live_catchup_source(self):
        """当前直播频道可用的回看源；不支持时返回空串。"""
        channel = getattr(self, 'current_channel', None)
        if not channel:
            return ''
        catchup_source = channel.get('catchup_source', '') or ''
        if not catchup_source:
            # 与 _seek_live 保持一致：catchup_source 为空时即时从 URL 检测可回看模式
            try:
                from services.m3u_parser import safe_detect_catchup_source
                catchup_source = safe_detect_catchup_source(channel.get('url', '')) or ''
            except Exception:
                catchup_source = ''
        return catchup_source

    def _format_preview_text(self, seconds):
        mode = getattr(self, '_progress_time_mode', None)
        if mode == 'vod':
            return self._format_seconds_to_time(seconds)
        elif mode == 'epg':
            program_start = getattr(self, '_progress_program_start', None)
            if program_start:
                preview_time = program_start + timedelta(seconds=seconds)
                return preview_time.strftime("%H:%M:%S")
            return self._format_seconds_to_time(seconds)
        elif mode == 'hour':
            now = datetime.now()
            hour_start = now.replace(minute=0, second=0, microsecond=0)
            preview_time = hour_start + timedelta(seconds=seconds)
            return preview_time.strftime("%H:%M:%S")
        else:
            is_catchup = self.play_state.is_catchup_or_timeshift
            if is_catchup:
                catchup_program = getattr(self, 'catchup_program', None)
                if catchup_program:
                    start_time = catchup_program.get('start')
                    if start_time:
                        preview_time = start_time + timedelta(seconds=seconds)
                        return preview_time.strftime("%H:%M:%S")
            return self._format_seconds_to_time(seconds)

    def _on_progress_preview(self, seconds):
        self.program_progress.set_preview_text(self._format_preview_text(seconds))

    def _format_seconds_to_time(self, seconds):
        seconds = max(0, int(seconds))
        h = seconds // 3600
        m = (seconds % 3600) // 60
        s = seconds % 60
        if h > 0:
            return f"{h}:{m:02d}:{s:02d}"
        return f"{m}:{s:02d}"

    def on_progress_slider_released(self):
        if hasattr(self, '_slider_debounce_timer') and self._slider_debounce_timer is not None:
            self._slider_debounce_timer.stop()
        else:
            self._slider_debounce_timer = QTimer(self)
            self._slider_debounce_timer.setSingleShot(True)
            self._slider_debounce_timer.timeout.connect(self._do_progress_slider_released)
        self._slider_debounce_timer.start(self.SLIDER_DEBOUNCE_MS)

    def _do_progress_slider_released(self):
        self._disable_progress_auto_update = False
        if getattr(self, '_live_seek_unavailable', False):
            # 拖动被判定为不可用：恢复自动更新，下一拍进度刷新会把滑块拉回直播位置
            self._live_seek_unavailable = False
            return
        is_catchup = self.play_state.is_catchup_or_timeshift
        if getattr(self, '_progress_time_mode', None) == 'vod' and not is_catchup:
            self._seek_vod(self._get_progress_seconds())
        elif is_catchup:
            self._seek_catchup(self._get_progress_seconds())
        else:
            self._seek_live(self._get_progress_seconds())

        if getattr(self, 'is_fullscreen', False):
            self._restart_auto_hide_timer()

    def _seek_vod(self, position):
        if self.player_controller:
            self.player_controller.seek_absolute(float(position))

    def _seek_live(self, position):
        if not self.current_channel or not self.player_controller:
            return

        seek_range = self.player_controller.get_available_seek_range()
        max_back = seek_range.get('max_back', 0)
        cache_duration = seek_range.get('cache_duration', 0)
        buffer_start = seek_range.get('buffer_start', 0)
        buffer_end = seek_range.get('buffer_end', 0)
        time_pos = seek_range.get('time_pos', 0)

        logger.info(f"直播拖动进度条 -> slider={position}s, "
                    f"time_pos={time_pos:.1f}s, buffer={buffer_start:.1f}s~{buffer_end:.1f}s, "
                    f"max_back={max_back}s, mode={getattr(self, '_progress_time_mode', '?')}")

        catchup_source = self._get_live_catchup_source()
        has_epg = (getattr(self, '_progress_time_mode', None) == 'epg'
                   and getattr(self, '_progress_program_start', None))

        if max_back == 0 and cache_duration < 5:
            if catchup_source:
                # 缓冲区不足以回退时，支持回看/时移的频道仍可按目标墙钟位置重建时移流，
                # 否则「当前正在播出的节目」永远无法回看，只能等它播完
                logger.info("直播拖动进度条 -> 缓冲区为空，改用回看源重建时移流")
                self._start_live_timeshift_from_progress(position, catchup_source, has_epg=has_epg)
                return
            logger.warning(f"直播拖动进度条 -> 无法回退（缓冲区为空，cache={cache_duration:.1f}s）")
            self.status_bar_show_message(self.language_manager.tr("cannot_seek_live", "无法回退：直播流缓冲区不足"))
            return

        target_pos = self._map_slider_to_stream_position(position, seek_range)

        logger.info(f"直播拖动进度条 -> 映射后 target_pos={target_pos:.1f}s, "
                    f"clamp后={max(buffer_start, min(target_pos, buffer_end)):.1f}s")

        if target_pos < buffer_start:
            if catchup_source:
                self._start_live_timeshift_from_progress(position, catchup_source, has_epg=has_epg)
                return
            else:
                self.status_bar_show_message(
                    self.language_manager.tr(
                        "timeshift_beyond_cache",
                        "超出缓冲范围，无法跳转到更早时间"
                    )
                )
            return

        target_pos = max(buffer_start, min(target_pos, buffer_end))

        timeshift = getattr(self, '_live_timeshift_seconds', 0)
        if timeshift > 0 and time_pos < 1:
            effective_pos = buffer_end - timeshift
        elif time_pos > 1:
            effective_pos = time_pos
        else:
            effective_pos = buffer_end

        if abs(target_pos - effective_pos) < 1:
            logger.info(f"直播拖动进度条 -> 跳过（目标{target_pos:.1f}s与当前位置{effective_pos:.1f}s差<1s, timeshift={timeshift}s）")
            return

        logger.info(f"直播拖动进度条 -> seek到 {target_pos:.1f}s")

        self.player_controller.seek_absolute(target_pos)

        if target_pos < buffer_end - 1:
            self._live_timeshift_seconds = buffer_end - target_pos
        else:
            self._live_timeshift_seconds = 0

    def _seek_catchup(self, position):
        self.catchup_ctrl.seek_catchup(position)

    def _start_live_timeshift_from_progress(self, slider_seconds, catchup_source, has_epg=True):
        self.catchup_ctrl.start_live_timeshift_from_progress(slider_seconds, catchup_source, has_epg=has_epg)


    # ---------------------------------------------------------------
    # EPG 列表、右键菜单与回看入口
    # ---------------------------------------------------------------

    """从 IPTVPlayer 提取的 EPG/节目信息职责"""

    def populate_epg_list(self):
        self.epg_ctrl.populate_epg_list()

    def on_epg_item_clicked(self, item):
        self.epg_ctrl.on_epg_item_clicked(item)

    def _on_epg_context_menu(self, pos):
        item = self.epg_content.itemAt(pos)
        if not item:
            return
        item_data = item.data(Qt.ItemDataRole.UserRole)
        if not item_data or not isinstance(item_data, dict):
            return
        program = item_data.get('program', item_data)
        tr = self.language_manager.tr
        menu = QMenu(self.epg_content)
        menu.setStyleSheet(AppStyles.common_menu_style())

        ch_name = self.current_channel.get('name', '') if self.current_channel else ''
        prog_title = program.get('title', '')
        start = program.get('start', '')
        end = program.get('end', '')

        # 回看（已结束的节目且频道支持回看）
        try:
            start_dt = datetime.fromisoformat(start)
            end_dt = datetime.fromisoformat(end)
            now = datetime.now()
            supports_catchup = bool(self.current_channel and (
                self.current_channel.get('catchup_source', '')
                or self.current_channel.get('catchup', '')
            ))
            if not supports_catchup and self.current_channel:
                from services.m3u_parser import safe_detect_catchup_source
                if safe_detect_catchup_source(self.current_channel.get('url', '')):
                    supports_catchup = True
            if end_dt < now and self.current_channel and supports_catchup:
                catchup_action = QAction(tr('menu_catchup', '回看'), menu)
                catchup_action.triggered.connect(lambda: self.catchup_ctrl.start_catchup(program))
                menu.addAction(catchup_action)
                menu.addSeparator()
        except Exception:
            pass

        # 提醒
        has_reminder = self.epg_reminder_ctrl.has_reminder(ch_name, prog_title, start)
        if has_reminder:
            reminder_action = QAction(tr('epg_cancel_reminder', '取消提醒'), menu)
            reminder_action.triggered.connect(lambda: self.epg_reminder_ctrl.toggle_reminder_for_program(
                ch_name, prog_title, start, end, self.current_channel.get('tvg_id', '') if self.current_channel else ''))
        else:
            reminder_action = QAction(tr('epg_set_reminder', '设置提醒'), menu)
            reminder_action.triggered.connect(lambda: self.epg_reminder_ctrl.toggle_reminder_for_program(
                ch_name, prog_title, start, end, self.current_channel.get('tvg_id', '') if self.current_channel else ''))
        menu.addAction(reminder_action)

        # 预约录制：与提醒并列；已预约显示取消项，正在播出的节目额外提供「录制本节目」
        rec_ctrl = getattr(self, 'recording_ctrl', None)
        if rec_ctrl is not None:
            channel = self.current_channel
            try:
                if ch_name and rec_ctrl.has_scheduled_for(ch_name, program):
                    rec_action = QAction(tr('recording_cancel_scheduled', '取消预约录制'), menu)
                    rec_action.triggered.connect(
                        lambda: rec_ctrl.cancel_scheduled_for(channel, program))
                else:
                    rec_action = QAction(tr('recording_schedule_program', '预约录制'), menu)
                    rec_action.triggered.connect(
                        lambda: rec_ctrl.schedule_program(channel, program))
                menu.addAction(rec_action)
                if item_data.get('is_live'):
                    now_action = QAction(tr('recording_program_now', '录制本节目'), menu)
                    now_action.triggered.connect(
                        lambda: rec_ctrl.schedule_program(channel, program, record_from_now=True))
                    menu.addAction(now_action)
            except Exception as e:
                logger.debug(f"添加录制右键项失败: {e}")

        menu.addSeparator()

        # 复制节目信息
        copy_title_action = QAction(tr('epg_copy_title', '复制节目标题'), menu)
        copy_title_action.triggered.connect(lambda: self._epg_copy_text(prog_title))
        menu.addAction(copy_title_action)

        # 复制完整节目信息（频道 + 时间 + 标题）
        try:
            start_dt2 = datetime.fromisoformat(start) if start else None
            end_dt2 = datetime.fromisoformat(end) if end else None
            time_str = ''
            if start_dt2 and end_dt2:
                time_str = f"{start_dt2.strftime('%Y-%m-%d %H:%M')} - {end_dt2.strftime('%H:%M')}"
            elif start_dt2:
                time_str = start_dt2.strftime('%Y-%m-%d %H:%M')
            full_info = f"{ch_name}  {time_str}\n{prog_title}"
            if program.get('desc'):
                full_info += f"\n{program.get('desc', '')}"
            copy_info_action = QAction(tr('epg_copy_info', '复制节目信息'), menu)
            copy_info_action.triggered.connect(lambda: self._epg_copy_text(full_info))
            menu.addAction(copy_info_action)
        except Exception:
            pass

        menu.addSeparator()

        # 跳转到此节目所在频道
        if ch_name and self.current_channel:
            goto_ch_action = QAction(tr('epg_goto_channel', '定位到正在播放的频道'), menu)
            goto_ch_action.triggered.connect(lambda: self._epg_goto_current_channel())
            menu.addAction(goto_ch_action)

        menu.exec(self.epg_content.mapToGlobal(pos))

    def _epg_copy_text(self, text):
        if not text:
            return
        QApplication.clipboard().setText(text)
        tr = self.language_manager.tr
        self.status_bar_show_message(tr('copied_to_clipboard', '已复制到剪贴板'))

    def _epg_goto_current_channel(self):
        """在播放列表中定位并选中当前频道"""
        if not self.current_channel:
            return
        ch_name = self.current_channel.get('name', '')
        if not ch_name:
            return
        # 在订阅和本地列表中搜索
        for list_widget, channels in [
            (self.sub_channel_list, getattr(self, '_sub_channels', [])),
            (self.local_channel_list, getattr(self, '_local_channels', [])),
        ]:
            if not list_widget or not channels:
                continue
            for i in range(list_widget.count()):
                lw_item = list_widget.item(i)
                if not lw_item:
                    continue
                idx = lw_item.data(Qt.ItemDataRole.UserRole)
                if isinstance(idx, int) and 0 <= idx < len(channels):
                    if channels[idx].get('name', '') == ch_name:
                        list_widget.setCurrentRow(i)
                        list_widget.scrollToItem(lw_item)
                        return

    def start_catchup(self, program):
        self.catchup_ctrl.start_catchup(program)

    def add_exit_catchup_button(self):
        self.catchup_ctrl.add_exit_catchup_button()

    def exit_catchup(self):
        self.catchup_ctrl.exit_catchup()

    def _show_exit_timeshift_button(self):
        self.catchup_ctrl.show_exit_timeshift_button()

    def _get_epg_match_params(self):
        if not self.current_channel:
            return '', '', '', ''
        channel_name = self.current_channel.get("name", "")
        tvg_id = self.current_channel.get("tvg_id", "")
        all_tags = self.current_channel.get("_all_tags", {})
        tvg_name = all_tags.get("tvg-name", "")
        comma_name = ''
        raw_extinf = self.current_channel.get('_raw_extinf', '')
        if raw_extinf and ',' in raw_extinf:
            comma_name = raw_extinf.split(',', 1)[-1].strip()
            if comma_name.startswith('"') and comma_name.endswith('"'):
                comma_name = comma_name[1:-1]
        return channel_name, tvg_id, tvg_name, comma_name

    def toggle_epg(self, checked=None):
        if self.panel_vis.is_auto_hidden:
            self._auto_restore_panels()
            return
        if checked is None:
            checked = not self.epg_panel.isVisible()
        self.epg_ctrl.toggle_epg(checked)

    def update_epg_date_display(self):
        self.epg_ctrl.update_epg_date_display()
