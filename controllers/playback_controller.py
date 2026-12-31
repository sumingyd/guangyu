import os
from time import monotonic
from typing import Dict, Any, Optional
from PySide6.QtGui import QIcon
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from core.log_manager import global_logger as logger
from core.stream_health import (
    BufferGate,
    BufferGateConfig,
    BufferSample,
    ReconnectBudget,
    StreamHealthTracker,
    resolve_timeout_profile,
)
from controllers.main_window_protocol import MainWindowProtocol
from services.channel_dedup_service import channel_line_label, next_channel_url
from ui.styles import AppStyles
from services.fcc_service import FCCService
from services.mpv_common import DEFAULT_NETWORK_TIMEOUT_SEC
from services.stream_protocols import is_network_stream_url
from utils.delay_constants import DelayMs


class PlaybackController:

    # loadfile 之后等待 FILE_LOADED 的兜底超时；优先取播放设置中的真实网络超时
    SOURCE_TIMEOUT_MS = DEFAULT_NETWORK_TIMEOUT_SEC * 1000

    # 持续缓冲降级：22 秒内 3 次缓冲，或单次连续缓冲 9 秒，才切到更低分辨率线路
    BUFFER_WINDOW_SEC = 22.0
    BUFFER_EPISODE_MIN_GAP = 0.7
    BUFFER_EPISODE_COUNT = 3
    BUFFER_CONTINUOUS_SEC = 9.0
    BUFFER_STARTUP_GRACE_SEC = 8.0

    def __init__(self, main_window: MainWindowProtocol):
        self.window: MainWindowProtocol = main_window
        self._is_muted = False
        self._pre_mute_volume = 0
        self.current_channel: Optional[Dict[str, Any]] = None
        self._is_switching = False
        # 切换窗口内到达的最新一次请求，窗口结束后补播（最后一次请求生效）
        self._pending_channel: Optional[Dict[str, Any]] = None
        # 切换代次：用于丢弃过期的切换窗口结束回调
        self._switch_token = 0
        self._last_program_id = None
        self._aspect_ratio_restored = False
        self.fcc = FCCService()

        # 级联降级：已尝试过的同名线路，以及已因缓冲降级过的地址
        self._tried_urls = set()
        self._auto_degraded_urls = set()
        # 持续缓冲统计：闸门做滞回与断流判定，健康统计做滚动展示
        self._buf_was_buffering = False
        self._buf_episode_times = []
        self._buf_episode_ended_at = 0.0
        self._buf_continuous_start = 0.0
        self._buf_watch_started_at = 0.0
        self._buffer_gate = BufferGate(BufferGateConfig(
            enter_hold_sec=0.0,
            startup_grace_sec=self.BUFFER_STARTUP_GRACE_SEC,
            degrade_episode_count=self.BUFFER_EPISODE_COUNT,
            degrade_episode_window_sec=self.BUFFER_WINDOW_SEC,
            degrade_episode_min_gap_sec=self.BUFFER_EPISODE_MIN_GAP,
            degrade_continuous_sec=self.BUFFER_CONTINUOUS_SEC,
        ))
        self._last_frame_pos: Optional[float] = None
        self._fallback_stream_health = StreamHealthTracker()
        self._buffer_watch_timer = QTimer()
        self._buffer_watch_timer.setInterval(1000)
        self._buffer_watch_timer.timeout.connect(self._tick_buffer_watch)
        self._buffer_watch_timer.start()

    def toggle_play(self):
        pc = getattr(self.window, 'player_controller', None)
        if not pc:
            return
        if pc.is_paused or pc.is_playing:
            pc.pause()
        elif self.current_channel or getattr(self.window, 'current_channel', None):
            ch = self.current_channel or self.window.current_channel
            if ch:
                self.play_channel(ch)

    def stop_playback(self):
        self.fcc.on_stop()
        if hasattr(self.window, '_cancel_source_timeout'):
            self.window._cancel_source_timeout()
        # 停止后不再补播切换窗口内积压的请求，并立即解除切换锁
        self._pending_channel = None
        self._is_switching = False
        self._switch_token += 1

        pc = getattr(self.window, 'player_controller', None)
        if pc is not None:
            # 用户主动停止：复位重连终态/连接中标记，下次播放从干净状态开始
            pc._reconnect_exhausted = False
            pc._reconnect_count = 0
            pc._reconnect_in_progress = False
            budget = getattr(pc, 'reconnect_budget', None)
            if budget is not None:
                budget.reset()
            tracker = getattr(pc, 'stream_health', None)
            if tracker is not None:
                tracker.reset()
            pc._last_reconnect_ts = 0.0
            pc.is_connecting = False

        if hasattr(self.window, 'player_controller') and self.window.player_controller:
            self.window.player_controller.stop()

        if hasattr(self.window, 'video_widget') and self.window.video_widget:
            self.window.video_widget.hide()
        if hasattr(self.window, 'video_placeholder') and self.window.video_placeholder:
            self.window.video_placeholder.show()

            from utils.general_utils import get_icon_path
            ico_path = get_icon_path()
            if os.path.exists(ico_path):
                icon = QIcon(ico_path)
                screen = QApplication.primaryScreen()
                dpr = screen.devicePixelRatio() if screen else 1.0
                size = int(256 * dpr)
                pixmap = icon.pixmap(size, size, QIcon.Mode.Normal, QIcon.State.On)
                if not pixmap.isNull():
                    pixmap.setDevicePixelRatio(dpr)
                    self.window.video_placeholder.setPixmap(pixmap)
                else:
                    self.window.video_placeholder.setText("")
            else:
                self.window.video_placeholder.setText("")

        self.current_channel = None

        # 停止即结束本轮播放：清掉“已降级/已试过”的进程级记忆，下次播放重新评估。
        # 不清的话，一次自动降级后同一条高码率线路在本次进程内再也不会被降级。
        self._auto_degraded_urls.clear()
        self._tried_urls.clear()
        self._reset_buffer_tracking()

        # 清理时移/回看状态：否则之后播放直播时进度条会一直按旧的时移偏移计算
        catchup_ctrl = getattr(self.window, 'catchup_ctrl', None)
        if catchup_ctrl and hasattr(catchup_ctrl, '_clear_catchup_state'):
            try:
                catchup_ctrl._clear_catchup_state(set_state='idle')
            except Exception as e:
                logger.debug(f"停止播放时清理回看状态失败: {e}")
        # 兜底：即使没有 catchup_ctrl，也保证窗口级时移状态归零
        try:
            self.window._live_timeshift_seconds = 0
            self.window.catchup_program = None
        except Exception as e:
            logger.debug(f"重置窗口时移状态失败: {e}")

        self.window.play_state.set_idle()

        self._reset_ui_to_initial_state()

        # 停止后 update_timer 会被停掉，回看/时移角标没人再收：这里显式收起，
        # 避免独立工具窗口一直留在桌面上（Windows 下会盖住其它窗口）。
        self._sync_video_overlay()

        if hasattr(self.window, 'language_manager'):
            tr = self.window.language_manager.tr
            self.window.status_bar_show_message(tr('playback_stopped', 'Playback stopped'))

    def _sync_video_overlay(self):
        """立即按当前播放状态收/放回看角标（独立工具窗口必须显式 hide）。"""
        ui_ctrl = getattr(self.window, 'ui_ctrl', None)
        sync = getattr(ui_ctrl, '_sync_video_overlay_visibility', None)
        if sync is None:
            return
        try:
            sync()
        except Exception as e:
            logger.debug(f"同步回看角标显隐失败: {e}")

    def _reset_ui_to_initial_state(self):
        ui_elements = {
            'play_button': (AppStyles.play_icon_name(False, False), "setIcon_name"),
            'channel_name': ("no_channel_selected,No Channel Selected", "setText_tr"),
            'current_program': ("select_channel_to_play,Select a channel to play", "setText_tr"),
            'channel_logo': (None, "clear_pixmap"),
            'video_info': ("not_playing,Not Playing", "setText_tr"),
            'audio_info': ("--", "setText"),
            'network_info': ("--", "setText"),
            'program_desc': ("open_playlist_or_import,Open playlist or import file", "setText_tr"),
            'time_label': ("--:-- - --:--", "setText"),
            'remain_label': ("waiting_to_play,Waiting to play", "setText_tr"),
            'progress_start': ("--:--:--", "setText"),
            'progress_end': ("--:--:--", "setText"),
        }

        btn_color = AppStyles.get_color('player_panel_text')

        for attr_name, (value, action) in ui_elements.items():
            if not hasattr(self.window, attr_name):
                continue

            element = getattr(self.window, attr_name)

            if action == "setText":
                element.setText(value)
            elif action == "setIcon_name":
                try:
                    from ui.skin_registry import skin_icon
                    icon_path = skin_icon(self.window, value, btn_color)
                except Exception:
                    icon_path = AppStyles.get_icon(value, btn_color)
                if icon_path:
                    element.setIcon(QIcon(icon_path))
            elif action == "setText_tr" and hasattr(self.window, 'language_manager'):
                tr = self.window.language_manager.tr
                parts = value.split(',', 1)
                key = parts[0]
                fallback = parts[1] if len(parts) > 1 else key
                element.setText(tr(key, fallback) or fallback)
            elif action == "clear_pixmap":
                from utils.general_utils import set_default_channel_logo
                set_default_channel_logo(element, element.width() or 100, element.height() or 36)

        if hasattr(self.window, 'program_progress') and hasattr(self.window, '_set_progress_value'):
            self.window._set_progress_value(0)
        if hasattr(self.window, 'program_progress'):
            self.window.program_progress.setRange(0, 3600)
        if hasattr(self.window, '_progress_total_seconds'):
            self.window._progress_total_seconds = 3600
        if hasattr(self.window, '_progress_time_mode'):
            self.window._progress_time_mode = 'hour'
        if hasattr(self.window, '_progress_program_start'):
            self.window._progress_program_start = None
        if hasattr(self.window, '_progress_program_end'):
            self.window._progress_program_end = None
        if hasattr(self.window, 'current_channel'):
            self.window.current_channel = None
        # 停止后不应再显示上一路流的 HDR 徽章
        hdr_badge = getattr(self.window, 'hdr_badge', None)
        if hdr_badge is not None:
            hdr_badge.hide()

    def set_volume(self, value: int):
        if hasattr(self.window, 'player_controller') and self.window.player_controller:
            self.window.player_controller.set_volume(value)
            if not self._is_muted:
                self._update_volume_icon(value)

    def toggle_mute(self):
        if not self.window.player_controller:
            return

        if self._is_muted:
            self._is_muted = False
            self.window.player_controller.set_volume(self._pre_mute_volume)
            if self.window.volume_slider:
                self.window.volume_slider.blockSignals(True)
                self.window.volume_slider.setValue(self._pre_mute_volume)
                self.window.volume_slider.blockSignals(False)
            self._update_volume_icon(self._pre_mute_volume)
        else:
            self._is_muted = True
            self._pre_mute_volume = self.window.player_controller.get_volume()
            self.window.player_controller.set_volume(0)
            if self.window.volume_slider:
                self.window.volume_slider.blockSignals(True)
                self.window.volume_slider.setValue(0)
                self.window.volume_slider.blockSignals(False)
            self._update_volume_icon(0)

    def _update_volume_icon(self, volume: int):
        if not self.window.volume_button:
            return

        color = AppStyles.get_color('player_panel_text')
        if volume == 0:
            icon_name = 'volume_mute'
        elif volume < 50:
            icon_name = 'volume_low'
        else:
            icon_name = 'volume'
        icon_path = AppStyles.get_icon(icon_name, color)
        if icon_path:
            self.window.volume_button.setIcon(QIcon(icon_path))

    def play_channel(self, channel: Dict[str, Any], auto: bool = False):
        """播放频道。

        ``auto`` 表示调用方是控制器内部的自动换线（同名备用线路/持续缓冲降级）。
        用户显式重新点选一条此前已被自动降级的线路时，必须把它当成新的一轮播放
        重新评估，否则 ``_auto_degraded_urls`` / ``_tried_urls`` 的进程级记忆会
        让该线路之后永远不再降级（表现为“只有第一次会自动切 576P”）。
        """

        if not channel:
            return

        url = channel.get('url', '')
        if not auto and url and url in self._auto_degraded_urls:
            logger.info(
                f"play_channel: 用户重新播放已自动降级的线路 {channel.get('name', '?')}，"
                "重置降级与备用线路记录，重新评估")
            self._auto_degraded_urls.clear()
            self._tried_urls.clear()
            self._reset_buffer_tracking()

        # 用户切到另一个频道时，重置同名线路的重试与降级记录
        new_name = (channel.get('name') or '').strip().lower()
        old_name = (self.current_channel or {}).get('name', '').strip().lower()
        if new_name != old_name:
            self._tried_urls.clear()
            self._auto_degraded_urls.clear()
            self._reset_buffer_tracking()

        if self._is_switching:
            # 300ms 切换窗口内不再静默丢弃：记录最新请求，窗口结束后补播
            self._pending_channel = channel
            logger.debug(f"play_channel: 切换窗口内收到新请求，排队最后一次 {channel.get('name', '?')}")
            return

        self._is_switching = True
        self._switch_token += 1
        token = self._switch_token

        try:
            logger.debug(f"play_channel: 开始切换频道 {channel.get('name', '?')} url={channel.get('url', '?')}")
            self._do_play_channel(channel)
        finally:
            self._schedule_switch_window_end(token)

    def _schedule_switch_window_end(self, token: int):
        """在切换窗口结束后解除锁，并补播窗口内积压的最后一次请求。"""
        def _on_window_end():
            # 过期回调（期间已停止播放或开始了新的切换窗口）直接丢弃
            if token != self._switch_token:
                return
            self._is_switching = False
            pending = self._pending_channel
            self._pending_channel = None
            if not pending:
                return
            current = self.current_channel or getattr(self.window, 'current_channel', None)
            if current and pending.get('url') == current.get('url'):
                logger.debug("play_channel: 积压请求与当前频道一致，跳过补播")
                return
            logger.debug(f"play_channel: 切换窗口结束，补播最后一次请求 {pending.get('name', '?')}")
            self.play_channel(pending)

        try:
            from utils.thread_safety import invoke_on_thread, safe_single_shot

            def _schedule_reset():
                safe_single_shot(DelayMs.CHANNEL_CLICK, self.window, _on_window_end)

            invoke_on_thread(self.window, _schedule_reset)
        except Exception as e:
            logger.debug(f"invoke_on_thread 失败，使用 QTimer.singleShot 兜底: {e}")
            try:
                QTimer.singleShot(DelayMs.CHANNEL_CLICK, _on_window_end)
            except Exception:
                # 最后兜底：直接重置，避免标志永久锁定
                self._is_switching = False

    def on_live_disconnect(self, url=None, reason='live_eof'):
        """直播断流统一入口：计数重连，耗尽后进入终态（不再自动循环）。"""
        from time import monotonic
        pc = getattr(self.window, 'player_controller', None)
        if pc is None or getattr(pc, '_user_stopped', False):
            return
        if getattr(pc, '_reconnect_exhausted', False):
            logger.debug(f"直播断流({reason})：重连已耗尽，等待用户重试/换台")
            return
        url = url or getattr(pc, 'current_url', '') or ''
        if not url:
            return
        text = url.lower()
        if not is_network_stream_url(text):
            return
        # 同一次失败可能同时触发 source_timeout 与 END_FILE 两条路径；
        # 统一由 ReconnectBudget 做 3 秒去重与窗口预算，避免两套计数并存。
        now = monotonic()
        budget = getattr(pc, 'reconnect_budget', None)
        if budget is None:
            budget = ReconnectBudget()
            pc.reconnect_budget = budget
        decision = budget.note_failure(now)
        if decision.reason == 'duplicate':
            logger.debug(f"直播断流({reason})：{now - getattr(pc, '_last_reconnect_ts', 0.0):.1f}s "
                         f"内已触发过重连，忽略重复触发")
            return
        pc._last_reconnect_ts = now
        pc._reconnect_count = decision.attempt
        channel = self.current_channel or getattr(self.window, 'current_channel', None)
        if not channel:
            return
        name = channel.get('name', '')
        tr = getattr(self.window.language_manager, 'tr', lambda k, d=None: d or k)

        pc.is_playing = False
        pc.is_connecting = False
        pc.is_paused = False
        pc._safe_emit(pc.play_state_changed, False)

        if decision.accepted:
            pc._next_reconnect_delay_ms = decision.delay_ms
            try:
                pc.stream_health.note_reconnect()
            except AttributeError:
                pass
            logger.info(f"直播断流({reason})，{decision.delay_sec:.0f}s 后自动重连 "
                        f"({decision.attempt}/{pc._max_reconnect}): {name}")
            self.window.status_bar_show_message(
                f"{tr('stream_interrupted', '流已中断，正在重连')} "
                f"({decision.attempt}/{pc._max_reconnect}): {name}")
            if hasattr(self.window, 'remain_label') and self.window.remain_label:
                self.window.remain_label.setText(tr('reconnecting_label', '重连中…'))
            pc._safe_emit(pc.reconnect_requested, url)
        else:
            # 终态：先尝试同名备用线路，全部线路都失败才进入终态
            # 终态：先在本频道自己的线路里换一条，再退到同名备用线路
            next_line = self._next_line_channel(channel)
            if next_line is not None:
                budget.reset()
                pc._reconnect_exhausted = False
                pc._reconnect_count = 0
                pc._last_reconnect_ts = 0.0
                self._tried_urls.add(url)
                line_label = channel_line_label(next_line)
                logger.info(
                    f"直播断流({reason})：切换到同频道线路 {line_label} "
                    f"{next_line.get('name', '')} url={next_line.get('url', '')}")
                self.window.status_bar_show_message(
                    f"{tr('switching_channel_line', '正在切换到该频道的另一条线路')} "
                    f"({line_label})")
                self.play_channel(next_line, auto=True)
                return
            backup = self._find_backup_channel(channel)
            if backup is not None:
                budget.reset()
                pc._reconnect_exhausted = False
                pc._reconnect_count = 0
                pc._last_reconnect_ts = 0.0
                self._tried_urls.add(url)
                logger.info(f"直播断流({reason})：尝试同名备用线路 {backup.get('name', '')}")
                self.window.status_bar_show_message(
                    f"{tr('switching_backup_source', '正在尝试备用线路')}: {backup.get('name', name)}")
                self.play_channel(backup, auto=True)
                return
            # 终态：保留计数、置位 exhausted，等用户重试/换台；不再自动重连
            pc._reconnect_exhausted = True
            logger.error(f"直播断流({reason})：重连预算耗尽，停止重连: {name}")
            pc._safe_emit(pc.play_error, tr('reconnect_failed', '重连失败，请检查网络或更换频道'))
            if hasattr(self.window, 'remain_label') and self.window.remain_label:
                self.window.remain_label.setText(tr('play_failed_label', '播放失败'))

    @staticmethod
    def _resolution_height(channel: Dict[str, Any]) -> int:
        """从 resolution 字段或频道名里的 1080P/576P 后缀取高度，取不到返回 0。"""
        import re
        raw = str((channel or {}).get('resolution', '') or '')
        match = re.search(r'(\d{3,4})\s*[xX*]\s*(\d{3,4})', raw)
        if match:
            return int(match.group(2))
        name = str((channel or {}).get('name', '') or '')
        match = re.search(r'(\d{3,4})\s*[pPiI]\b', name)
        if match:
            return int(match.group(1))
        return 0

    def _next_line_channel(self, channel: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """同一频道里下一条还没试过的线路，按线路顺序取。

        返回浅拷贝，``url`` 换成该线路、``urls`` 原样保留，后续还能继续往下换；
        全部线路都试过（或只有一条）时返回 None，由同名备用线路兜底。
        """
        if not channel:
            return None
        tried = set(self._tried_urls)
        tried.add(channel.get('url', ''))
        next_url = next_channel_url(channel, tried)
        if not next_url:
            return None
        return dict(channel, url=next_url)

    def _find_backup_channel(self, channel: Dict[str, Any], prefer_lower: bool = False):
        """在同名频道里找一条未试过的备用线路；prefer_lower 时只接受更低分辨率。

        同名频道自己也可能有多条线路，这里取它下一条还没试过的线路；
        全部试过的同名频道跳过。
        """
        name = str((channel or {}).get('name', '') or '').strip().lower()
        url = (channel or {}).get('url', '')
        if not name or not url:
            return None
        model = getattr(self.window, 'channel_model', None)
        channels = getattr(model, 'channels', None) or []
        current_height = self._resolution_height(channel)
        candidates = []
        for item in channels:
            if str(item.get('name', '') or '').strip().lower() != name:
                continue
            candidate_url = next_channel_url(item, self._tried_urls)
            if not candidate_url or candidate_url == url:
                continue
            candidate = dict(item, url=candidate_url)
            height = self._resolution_height(candidate)
            if prefer_lower and current_height > 0 and not (0 < height < current_height):
                continue
            candidates.append((height, candidate))
        if not candidates:
            return None
        # 降级时优先选择分辨率最低且最接近当前的一路
        candidates.sort(key=lambda pair: pair[0] if pair[0] > 0 else 10 ** 6)
        return candidates[0][1]

    def _reset_buffer_tracking(self):
        now = monotonic()
        self._buffer_gate.reset(now)
        self._buf_watch_started_at = now
        self._last_frame_pos = None
        # 非直播/已停止时“等关键帧”没有意义，一并释放，避免下次起播沿用旧状态
        pc = getattr(self.window, 'player_controller', None)
        reset = getattr(pc, 'reset_keyframe_wait', None)
        if callable(reset):
            try:
                reset()
            except Exception as e:
                logger.debug(f"重置坏包等待状态失败: {e}")

    def _stream_health(self) -> StreamHealthTracker:
        pc = getattr(self.window, 'player_controller', None)
        tracker = getattr(pc, 'stream_health', None)
        return tracker if tracker is not None else self._fallback_stream_health

    def get_stream_health(self) -> Dict[str, Any]:
        """供流质量面板读取的流健康统计快照。"""
        snapshot = self._stream_health().snapshot(monotonic())
        snapshot['gate_state'] = self._buffer_gate.state
        pc = getattr(self.window, 'player_controller', None)
        budget = getattr(pc, 'reconnect_budget', None)
        if budget is not None:
            snapshot['reconnect'] = budget.snapshot()
        return snapshot

    def _tick_buffer_watch(self):
        """持续缓冲检测：只看直播，起播窗口内与回看/时移不参与。"""
        w = self.window
        if getattr(w, 'play_state', None) is None:
            return
        if not w.play_state.is_live or w.play_state.is_idle:
            self._reset_buffer_tracking()
            return
        pc = getattr(w, 'player_controller', None)
        channel = self.current_channel or getattr(w, 'current_channel', None)
        if pc is None or not channel or not getattr(pc, 'is_playing', False):
            self._reset_buffer_tracking()
            return

        now = monotonic()
        if not self._buf_watch_started_at:
            self._buf_watch_started_at = now
            self._buffer_gate.reset(now)

        state = pc.get_buffer_state() or {}
        buffering = bool(state.get('buffering'))
        cache_duration = float(state.get('cache_duration') or 0.0)
        buffer_known = bool(state.get('buffer_known', cache_duration > 0))
        paused = bool(getattr(pc, 'is_paused', False))

        # 出帧判定：位置前进即视为有帧；暂停期间不参与断流判定
        pos = state.get('time_pos')
        advancing = True
        if isinstance(pos, (int, float)):
            if self._last_frame_pos is not None and not paused:
                advancing = float(pos) > self._last_frame_pos + 0.001
            self._last_frame_pos = float(pos)

        sample = BufferSample(
            video_buffer_sec=cache_duration,
            is_buffering=buffering,
            frame_advancing=advancing,
            is_paused=paused,
            buffer_known=buffer_known,
        )
        decision = self._buffer_gate.update(now, sample)

        # 坏包等关键帧：坏包后先只解关键帧，等到干净帧或 5 秒兜底再恢复
        self._tick_keyframe_wait(pc, now, advancing)

        # 滚动统计：cache-speed 是字节/秒，码率是 bit/s，统一换算成 bit/s
        try:
            self._stream_health().update(
                now,
                buffer_sec=cache_duration,
                arrival_bps=float(state.get('cache_speed') or 0.0) * 8,
                bitrate_bps=(float(state.get('video_bitrate') or 0.0) +
                             float(state.get('audio_bitrate') or 0.0)),
                buffering=buffering,
                frame_advancing=advancing,
            )
        except Exception as e:
            logger.debug(f"流健康统计更新失败: {e}")

        if decision.just_stalled:
            try:
                self._stream_health().note_stall()
            except AttributeError:
                pass
            tr = getattr(getattr(w, 'language_manager', None), 'tr', None)
            text = (tr('stream_stalled_reconnecting', '画面停止前进，正在重连')
                    if tr else '画面停止前进，正在重连')
            if hasattr(w, 'status_bar_show_message'):
                w.status_bar_show_message(text)
            logger.warning("缓冲闸门判定断流：超过 5 秒没有出帧")
            self.on_live_disconnect(getattr(pc, 'current_url', '') or '', reason='stall')
            return

        reason = self._buffer_gate.should_degrade(now)
        if reason:
            logger.info(f"缓冲闸门触发降级：{reason}")
            self._degrade_on_buffering(channel)

    def _tick_keyframe_wait(self, pc, now, frame_advancing):
        """坏包后等关键帧：只在设置开启时下发 vd-lavc-skipframe。

        兜底判决放在我们自己的状态机里（core.stream_health.KeyframeWaitGate）：
        弱网下无限等关键帧会变成永久黑屏。但该选项带 UPDATE_VD，每次切换都会
        重建解码器，误触发本身就是一次可见卡顿，所以默认关闭；关着时只统计。
        """
        gate = getattr(pc, 'keyframe_wait_gate', None)
        setter = getattr(pc, 'set_keyframe_skip', None)
        if gate is None or not callable(setter):
            return
        enabled = False
        checker = getattr(pc, 'keyframe_wait_enabled', None)
        if callable(checker):
            try:
                enabled = bool(checker())
            except Exception:
                enabled = False
        if frame_advancing:
            # 已经出帧说明拿到了可用帧，起播豁免到此结束
            note_frame = getattr(pc, 'note_first_keyframe', None)
            if callable(note_frame):
                try:
                    note_frame()
                except Exception:
                    pass
        try:
            decision = gate.update(now, frame_advancing=frame_advancing)
        except Exception as e:
            logger.debug(f"更新坏包等待状态失败: {e}")
            return
        active = bool(getattr(pc, '_keyframe_skip_active', False))
        try:
            if not enabled:
                # 关着时一次都不要下发，避免无谓的解码器重建
                if active:
                    setter(False)
                return
            if decision.skip_nonkey and not active:
                setter(True)
            elif decision.just_released and active:
                setter(False)
                if decision.reason == 'fallback_deadline':
                    # 如实告知：等不到干净关键帧，宁可短暂花屏也不黑屏
                    logger.warning(
                        f"坏包后 {decision.waited_sec:.1f}s 仍无干净关键帧，"
                        "恢复默认解码以免永久黑屏")
        except Exception as e:
            logger.debug(f"应用坏包等待状态失败: {e}")

    def _degrade_on_buffering(self, channel: Dict[str, Any]):
        """持续缓冲才降级：先换本频道的其他线路，再退到同名更低分辨率线路。

        降级顺序与加载失败换线一致：本频道线路按顺序各试一次，全部试过后
        才去找同名低分辨率频道。每个地址最多触发一次，换线只换地址不换台。
        """
        url = (channel or {}).get('url', '')
        if not url or url in self._auto_degraded_urls:
            return
        tr = getattr(self.window.language_manager, 'tr', lambda k, d=None: d or k)
        next_line = self._next_line_channel(channel)
        if next_line is not None:
            self._auto_degraded_urls.add(url)
            self._tried_urls.add(url)
            self._reset_buffer_tracking()
            line_label = channel_line_label(next_line)
            logger.info(
                f"持续缓冲：{channel.get('name', '?')} 切换到同频道线路 {line_label} "
                f"url={next_line.get('url', '')}")
            text = (
                f"{tr('auto_degraded_line_notice', '当前线路频繁缓冲，已切换到该频道的另一条线路')}"
                f"（{line_label}）")
            if hasattr(self.window, 'status_bar_show_message'):
                self.window.status_bar_show_message(text)
            if hasattr(self.window, '_show_osd_feedback'):
                self.window._show_osd_feedback(text)
            self.play_channel(next_line, auto=True)
            return

        target = self._find_backup_channel(channel, prefer_lower=True)
        if target is None:
            logger.debug("持续缓冲：本频道线路与更低分辨率的同名线路都已试过，保持当前线路")
            self._reset_buffer_tracking()
            self._buf_watch_started_at = monotonic()
            return

        self._auto_degraded_urls.add(url)
        self._tried_urls.add(url)
        self._reset_buffer_tracking()
        logger.info(f"持续缓冲：{channel.get('name', '?')} 自动切换到更低分辨率线路")
        if hasattr(self.window, 'status_bar_show_message'):
            self.window.status_bar_show_message(
                tr('auto_degraded_notice', '当前线路频繁缓冲，已自动切换到更低码率线路'))
        if hasattr(self.window, '_show_osd_feedback'):
            self.window._show_osd_feedback(
                tr('auto_degraded_notice', '当前线路频繁缓冲，已自动切换到更低码率线路'))
        self.play_channel(target, auto=True)

    def _do_play_channel(self, channel: Dict[str, Any]):
        if not (hasattr(self.window, 'player_controller') and self.window.player_controller and channel):
            return

        # 时移偏移由 UI（window）读取，必须重置窗口上的同名属性
        self.window._live_timeshift_seconds = 0
        self._last_program_id = None

        if self.window.play_state.is_catchup_or_timeshift:
            self._exit_catchup_mode()

        if hasattr(self.window, 'player_controller') and self.window.player_controller:
            try:
                current_speed = self.window.player_controller.get_speed()
                if abs(current_speed - 1.0) > 0.01:
                    self.window.player_controller.set_speed(1.0)
                    if getattr(self.window, 'speed_button', None) is not None:
                        self.window.speed_button.setText("1.0x")
                    if hasattr(self.window, '_show_osd_feedback'):
                        tr = self.window.language_manager.tr
                        self.window._show_osd_feedback(f"{tr('osd_speed', 'Speed')}: 1.0x")
            except Exception as e:
                logger.debug(f"恢复播放速度失败: {e}")

        url = channel.get('url', '')
        name = channel.get('name', '')

        # 同一频道重连/重试：强制重发 JOIN，避免被“同地址早退”挡掉
        same_as_current = bool(
            self.current_channel and self.current_channel.get('url') == url)
        self.fcc.on_channel_change(url, force=same_as_current)
        # 把 FCC 通知器挂到播放器 facade 上，供 HDR 重建等绕过控制器的路径复用
        try:
            self.window.player_controller._fcc_notifier = self.fcc
        except Exception as e:
            logger.debug(f"挂载FCC通知器失败: {e}")

        # 换台前保存旧频道的按频道播放设置（音轨/字幕/比例/音量等）。
        # play() 内部直接 loadfile，不经过 stop()，网络频道也不会发断点信号，
        # 不在这里保存的话，切走再切回来这些偏好就丢了。
        settings_ctrl = getattr(self.window, 'playback_settings_ctrl', None)
        if settings_ctrl is not None:
            try:
                settings_ctrl.save_current_settings()
            except Exception as e:
                logger.debug(f"换台前保存播放设置失败: {e}")

        self.window.player_controller.play(url)

        # 新频道从干净的断流计数开始：否则上一个频道耗尽的重连次数会带走本频道的重试机会
        pc = self.window.player_controller
        pc._reconnect_exhausted = False
        pc._reconnect_count = 0
        pc._last_reconnect_ts = 0.0

        # 换台期间只更新文案，不清空画面：旧画面保留到新流首帧
        tr = self.window.language_manager.tr
        loading_text = tr('loading_channel', '正在加载：{name}').format(name=name)
        self.window.status_bar_show_message(loading_text)
        if hasattr(self.window, 'remain_label') and self.window.remain_label:
            self.window.remain_label.setText(loading_text)

        if not self._aspect_ratio_restored:
            self._aspect_ratio_restored = True
            try:
                media_ctrl = getattr(self.window, 'media_ctrl', None)
                if media_ctrl:
                    media_ctrl.restore_aspect_ratio()
            except Exception as e:
                logger.debug(f"恢复画面比例失败: {e}")

        self.current_channel = channel
        self.window.play_state.set_live()
        # 换台后更新列表“当前播放”态（由皮肤 QSS 决定高亮样式）
        refresh_highlight = getattr(
            getattr(self.window, 'channel_ctrl', None),
            'refresh_playing_highlight', None)
        if callable(refresh_highlight):
            try:
                refresh_highlight()
            except Exception as e:
                logger.debug(f"刷新当前频道高亮失败: {e}")
        # 切台即离开回看/时移：立即收起角标，不等下一次 1s 刷新
        self._sync_video_overlay()
        # loadfile 后启动看门狗：超过网络超时仍未 FILE_LOADED 即判定拉流失败
        self._start_source_timeout(channel, self._switch_token)

        # 重置媒体信息缓存，确保新频道的媒体信息和质量评分被重新计算
        # 不重置会导致：切到相同分辨率的频道时 static_key 不变，评分条不更新
        self.window._last_info_key = None
        self.window._last_media_info = {}

    def _source_timeout_ms(self) -> int:
        """首帧看门狗时长取“打开超时”，与中途读超时解耦。"""
        try:
            settings = getattr(
                getattr(self.window, 'player_controller', None),
                '_playback_settings', None) or {}
            open_sec = resolve_timeout_profile(settings).open_sec
            if open_sec > 0:
                return int(open_sec * 1000)
        except (TypeError, ValueError):
            pass
        return self.SOURCE_TIMEOUT_MS

    def _start_source_timeout(self, channel: Dict[str, Any], token: int = 0):
        """loadfile 后启动源超时看门狗（FILE_LOADED / END_FILE / stop 时取消）。"""
        w = self.window
        if not hasattr(w, 'player_controller') or not w.player_controller:
            return
        if not (hasattr(w, '_cancel_source_timeout') and hasattr(w, '_on_source_timeout')):
            return
        w._cancel_source_timeout()
        timer = getattr(w, '_source_timeout_timer', None)
        if timer is None:
            timer = QTimer(w)
            timer.setSingleShot(True)
            w._source_timeout_timer = timer
        else:
            try:
                timer.timeout.disconnect()
            except (RuntimeError, TypeError):
                pass
        timer.timeout.connect(lambda ch=channel, tok=token: self._on_source_timeout_stale_guard(ch, tok))
        timer.start(self._source_timeout_ms())

    def _on_source_timeout_stale_guard(self, channel, token):
        """过期代次的看门狗直接丢弃，避免旧频道超时打断新频道。"""
        if token != self._switch_token:
            logger.debug("源超时看门狗已过期（期间已切换频道），忽略")
            return
        self.window._on_source_timeout(channel)

    def _exit_catchup_mode(self):
        catchup_ctrl = getattr(self.window, 'catchup_ctrl', None)
        if catchup_ctrl:
            catchup_ctrl._clear_catchup_state(set_state='live')

        if hasattr(self.window, 'exit_catchup_button'):
            # 退出项已收入“更多”菜单，通过统一入口隐藏
            self.window._set_exit_catchup_visible(False)

        for attr in ['_catchup_start_time', '_catchup_start_progress',
                     '_target_catchup_progress',
                     '_pending_catchup_progress',
                     '_timeshift_enter_time_ms', '_timeshift_start_time']:
            if hasattr(self.window, attr):
                setattr(self.window, attr, None)
            if hasattr(self, attr):
                setattr(self, attr, None)

        for attr in ['_disable_progress_auto_update']:
            if hasattr(self.window, attr):
                setattr(self.window, attr, False)
            if hasattr(self, attr):
                setattr(self, attr, False)

        if hasattr(self.window, 'program_progress'):
            self.window.program_progress.setValue(0)
            self.window.program_progress.setRange(0, 3600)

        if hasattr(self.window, '_progress_total_seconds'):
            self.window._progress_total_seconds = 3600
        if hasattr(self.window, '_progress_time_mode'):
            self.window._progress_time_mode = 'hour'
        if hasattr(self.window, '_progress_program_start'):
            self.window._progress_program_start = None
        if hasattr(self.window, '_progress_program_end'):
            self.window._progress_program_end = None

        if hasattr(self.window, 'progress_start'):
            self.window.progress_start.setText("--:--:--")
        if hasattr(self.window, 'progress_end'):
            self.window.progress_end.setText("--:--:--")

        if hasattr(self.window, 'current_program'):
            self.window.current_program.setText("")
        if hasattr(self.window, 'remain_label') and hasattr(self.window, 'language_manager'):
            self.window.remain_label.setText(
                self.window.language_manager.tr("waiting_to_play", "Waiting to play..."))
        if hasattr(self.window, 'time_label'):
            from datetime import datetime
            current_time = datetime.now().strftime("%H:%M")
            self.window.time_label.setText(current_time)

    @property
    def is_playing(self) -> bool:
        if self.window.play_state.is_idle:
            return False
        window_ch = getattr(self.window, 'current_channel', None)
        return (self.current_channel is not None) or (window_ch is not None)

    @property
    def is_muted_state(self) -> bool:
        return self._is_muted

    def handle_play_state_change(self, is_playing):

        w = self.window
        tr = w.language_manager.tr
        btn_color = AppStyles.get_color('player_panel_text')
        pc = getattr(w, 'player_controller', None)
        # 图标与状态同源：只有在真正播放且未暂停时才显示暂停图标
        play_icon = AppStyles.play_icon_name(is_playing, getattr(pc, 'is_paused', False))
        try:
            from ui.skin_registry import skin_icon
            play_icon_path = skin_icon(w, play_icon, btn_color)
        except Exception:
            play_icon_path = AppStyles.get_icon(play_icon, btn_color)
        if play_icon_path:
            w.play_button.setIcon(QIcon(play_icon_path))
        if is_playing:
            w.pip_ctrl._update_play_btn()
            w._cancel_source_timeout()
            for btn in ('stop_button', 'speed_button', 'aspect_button',
                        'audio_track_button', 'sub_track_button', 'volume_slider'):
                obj = getattr(w, btn, None)
                if obj is not None:
                    obj.setEnabled(True)
            if hasattr(w, 'video_placeholder') and w.video_placeholder:
                w.video_placeholder.hide()
            if hasattr(w, 'video_widget') and w.video_widget and w.video_frame:
                w.video_widget.setGeometry(0, 0, w.video_frame.width(), w.video_frame.height())
                w.video_widget.show()
            if hasattr(w, '_audio_visual_widget') and w._audio_visual_widget and w._audio_visual_widget.isVisible():
                w._audio_visual_widget.setGeometry(0, 0, w.video_frame.width(), w.video_frame.height())
                w._audio_visual_widget.raise_()
            w._last_info_key = None
            w.update_timer.start(1000)
            if w._is_local_file():
                if hasattr(w, 'epg_panel') and w.epg_panel:
                    if not hasattr(w, '_epg_hidden_by_local_file'):
                        w._epg_hidden_by_local_file = w.epg_visible
                    w.epg_visible = False
            elif hasattr(w, 'epg_panel') and w.epg_panel:
                if hasattr(w, '_epg_hidden_by_local_file'):
                    was_visible = w._epg_hidden_by_local_file
                    w._epg_hidden_by_local_file = False
                    if was_visible:
                        w.epg_visible = True
                elif getattr(w, 'epg_visible', True) and not w.epg_panel.isVisible():
                    w.epg_visible = True
            if w.current_channel:
                channel_name = w.current_channel.get('name', tr('unknown_channel', 'Unknown Channel'))
                if w.play_state.is_catchup_or_timeshift:
                    catchup_playing_text = tr('catchup_playing', '正在回看: {name}')
                    w.status_bar_show_message(catchup_playing_text.format(name=channel_name))
                    if getattr(w, '_pending_catchup_progress', None) is not None:
                        try:
                            progress_value = w._pending_catchup_progress
                            w._pending_catchup_progress = None
                            w._set_progress_value(progress_value)
                            w._target_catchup_progress = progress_value
                            import time
                            w._catchup_start_time = time.time()
                            w._catchup_start_progress = progress_value
                            logger.debug(f"记录回看开始时间：{w._catchup_start_time}，开始进度：{progress_value}%")
                            logger.debug(f"已设置回看进度条，保存目标值：{progress_value}%，保留禁用标志")
                        except Exception as e:
                            logger.error(f"设置回看进度条失败：{e}")
                else:
                    w.status_bar_show_message(f"{tr('playing', 'Playing')}: {channel_name}")
        else:
            # END_FILE / stop / 暂停都会走到这里；源超时看门狗只在加载阶段有意义
            if hasattr(w, '_cancel_source_timeout'):
                w._cancel_source_timeout()
            w.pip_ctrl._update_play_btn()
            if w.update_timer:
                w.update_timer.stop()
            if w.play_state.is_idle:
                for btn in ('stop_button', 'speed_button', 'aspect_button',
                            'audio_track_button', 'sub_track_button'):
                    obj = getattr(w, btn, None)
                    if obj is not None:
                        obj.setEnabled(False)
                return
            if w.current_channel:
                channel_name = w.current_channel.get('name', tr('unknown_channel', 'Unknown Channel'))
                if getattr(pc, '_reconnect_exhausted', False):
                    # 断流重连耗尽进入终态：这不是用户主动暂停，不能显示"已暂停"
                    w.status_bar_show_message(
                        f"{tr('play_failed_label', '播放失败')}: {channel_name}")
                elif w.play_state.is_catchup_or_timeshift:
                    catchup_paused_text = tr('catchup_paused', '回看暂停: {name}')
                    w.status_bar_show_message(catchup_paused_text.format(name=channel_name))
                else:
                    w.status_bar_show_message(f"{tr('paused', 'Paused')}: {channel_name}")

    def seek_live(self, position):

        w = self.window
        if not w.current_channel or not w.player_controller:
            return

        seek_range = w.player_controller.get_available_seek_range()
        max_back = seek_range.get('max_back', 0)
        cache_duration = seek_range.get('cache_duration', 0)
        buffer_start = seek_range.get('buffer_start', 0)
        buffer_end = seek_range.get('buffer_end', 0)
        time_pos = seek_range.get('time_pos', 0)

        logger.info(f"直播拖动进度条 -> slider={position}s, "
                    f"time_pos={time_pos:.1f}s, buffer={buffer_start:.1f}s~{buffer_end:.1f}s, "
                    f"max_back={max_back}s, mode={getattr(w, '_progress_time_mode', '?')}")

        if max_back == 0 and cache_duration < 5:
            logger.warning(f"直播拖动进度条 -> 无法回退（缓冲区为空，cache={cache_duration:.1f}s）")
            w.status_bar_show_message(w.language_manager.tr("cannot_seek_live", "无法回退：直播流缓冲区不足"))
            return

        target_pos = w._map_slider_to_stream_position(position, seek_range)

        logger.info(f"直播拖动进度条 -> 映射后 target_pos={target_pos:.1f}s, "
                    f"clamp后={max(buffer_start, min(target_pos, buffer_end)):.1f}s")

        if target_pos < buffer_start:
            catchup_source = w.current_channel.get('catchup_source', '') if w.current_channel else ''
            # Fallback：catchup_source 为空时，即时从 URL 检测可回看模式（PLTV/TVOD、SNM/TVOD）
            if not catchup_source and w.current_channel:
                from services.m3u_parser import safe_detect_catchup_source
                catchup_source = safe_detect_catchup_source(w.current_channel.get('url', ''))
            if catchup_source:
                has_epg = getattr(w, '_progress_time_mode', None) == 'epg' and w._progress_program_start
                w._start_live_timeshift_from_progress(position, catchup_source, has_epg=has_epg)
                return
            else:
                w.status_bar_show_message(
                    w.language_manager.tr(
                        "timeshift_beyond_cache",
                        "超出缓冲范围，无法跳转到更早时间"
                    )
                )
            return

        target_pos = max(buffer_start, min(target_pos, buffer_end))

        timeshift = getattr(w, '_live_timeshift_seconds', 0)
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

        w.player_controller.seek_absolute(target_pos)

        if target_pos < buffer_end - 1:
            w._live_timeshift_seconds = buffer_end - target_pos
        else:
            w._live_timeshift_seconds = 0
