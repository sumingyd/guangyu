"""文件队列控制器 - 管理播放队列模式（循环/随机）+ AB循环 + 逐帧"""
import os
import random
import time
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal
try:
    from shiboken6 import isValid as _shiboken_isvalid
except ImportError:
    _shiboken_isvalid = None

from core.log_manager import global_logger as logger
from utils.delay_constants import DelayMs


class FileQueueController(QObject):
    """文件队列与播放控制控制器
    队列模式：
      'none'    - 不循环，文件结束后停止
      'single'  - 单文件循环（mpv loop-file='inf'）
      'all'     - 列表循环（顺序播放下一文件）
      'shuffle' - 随机播放

    队列结构（顺序 / 随机序索引 / 当前索引）持久化在 music_queue.json，
    播放到第几秒仍由断点续播（resume_positions.json）负责，两者不重复存储。
    """

    # 队列模式变更信号
    queue_mode_changed = Signal(str)

    QUEUE_MODES = ('none', 'single', 'all', 'shuffle')

    def __init__(self, main_window):
        super().__init__()
        self.window = main_window
        self._queue_mode = 'none'
        # 随机序：一次性打乱整个队列，逐项走完再重排，重启后按索引续上
        self._shuffle_order: list = []
        self._shuffle_pos = -1
        self._saved_state: Optional[dict] = None

        pc = main_window.player_controller
        if pc and hasattr(pc, 'local_file_ended'):
            pc.local_file_ended.connect(self._on_local_file_ended)

    @property
    def queue_mode(self) -> str:
        return self._queue_mode

    def set_queue_mode(self, mode: str):
        """设置队列模式"""
        if mode not in self.QUEUE_MODES:
            return
        old = self._queue_mode
        self._queue_mode = mode
        logger.info(f"队列模式: {old} -> {mode}")

        # 同步 mpv loop-file 属性
        pc = self.window.player_controller
        if pc and hasattr(pc, 'set_loop_file'):
            if mode == 'single':
                pc.set_loop_file('inf')
            else:
                pc.set_loop_file('no')

        # 持久化
        try:
            cfg = self.window.config.load_playback_settings()
            cfg['queue_mode'] = mode
            self.window.config.save_playback_settings(cfg)
        except Exception as e:
            logger.debug(f"持久化队列模式失败: {e}")

        if mode == 'shuffle':
            total = len(self._get_local_channels())
            if total > 1:
                self._rebuild_shuffle_order(total)
        self._persist_queue_state()
        self.queue_mode_changed.emit(mode)

    def cycle_queue_mode(self) -> str:
        """循环切换队列模式：none -> single -> all -> shuffle -> none"""
        idx = self.QUEUE_MODES.index(self._queue_mode)
        new_mode = self.QUEUE_MODES[(idx + 1) % len(self.QUEUE_MODES)]
        self.set_queue_mode(new_mode)
        return new_mode

    def is_shuffle(self) -> bool:
        return self._queue_mode == 'shuffle'

    def toggle_shuffle(self) -> bool:
        """切换随机播放开关"""
        new_mode = 'shuffle' if self._queue_mode != 'shuffle' else 'none'
        self.set_queue_mode(new_mode)
        return self.is_shuffle()

    def load_from_config(self):
        """启动时从配置加载队列模式与上次的随机序"""
        try:
            cfg = self.window.config.load_playback_settings()
            mode = cfg.get('queue_mode', 'none')
            if mode in self.QUEUE_MODES:
                self._queue_mode = mode
                # 同步 mpv loop-file
                pc = self.window.player_controller
                if pc and hasattr(pc, 'set_loop_file'):
                    if mode == 'single':
                        pc.set_loop_file('inf')
                    else:
                        pc.set_loop_file('no')
                logger.info(f"从配置加载队列模式: {mode}")
        except Exception as e:
            logger.debug(f"加载队列模式失败: {e}")
        self._load_queue_state()

    # ---------- 队列结构持久化 ----------
    def _load_queue_state(self):
        """读取上次的随机序与当前索引（列表本身在 restore_queue_state 里恢复）。"""
        try:
            state = self.window.config.load_music_queue_state()
        except Exception as e:
            logger.debug(f"读取音乐队列状态失败: {e}")
            return
        if not state:
            return
        order = state.get('shuffle_order') or []
        current_order = state.get('order') or []
        total = len(current_order)
        if order and total > 1 and len(order) == total:
            self._shuffle_order = list(order)
            self._shuffle_pos = int(state.get('shuffle_index', -1))
        self._saved_state = state

    def _persist_queue_state(self):
        """把队列顺序、随机序索引与当前位置写入 music_queue.json。"""
        try:
            channels = self._get_local_channels()
            order = [ch.get('url', '') for ch in channels
                     if isinstance(ch, dict) and ch.get('url')]
            if not order:
                return
            cur = getattr(self.window, 'current_channel', None)
            cur_url = cur.get('url', '') if isinstance(cur, dict) else ''
            current_index = -1
            if cur_url:
                for i, url in enumerate(order):
                    if url == cur_url:
                        current_index = i
                        break
            state = {
                'mode': self._queue_mode,
                'order': order,
                'shuffle_order': list(self._shuffle_order),
                'shuffle_index': self._shuffle_pos,
                'current_index': current_index,
                'current_url': cur_url,
                'updated_at': int(time.time()),
            }
            self.window.config.save_music_queue_state(state)
        except Exception as e:
            logger.debug(f"保存音乐队列状态失败: {e}")

    def restore_queue_state(self) -> bool:
        """重启后恢复队列：重建本地列表并选中上次的位置，不自动播放。

        播放秒数不在这里恢复——沿用断点续播，用户点播放时按 URL 自动回位。
        """
        try:
            state = getattr(self, '_saved_state', None) or self.window.config.load_music_queue_state()
        except Exception as e:
            logger.debug(f"恢复音乐队列失败: {e}")
            return False
        if not state:
            return False
        order = state.get('order') or []
        if not order:
            return False
        if self._get_local_channels():
            # 已有列表（例如启动自动打开了 m3u）时不覆盖
            return False
        existing = [path for path in order if path and os.path.isfile(path)]
        if not existing:
            return False
        channels = [self._make_channel(path) for path in existing]
        add_batch = getattr(self.window, '_add_local_channels_batch', None)
        if not callable(add_batch):
            return False
        # 批量加入会切到本地页签；恢复完把用户原来的页签还原
        tab = getattr(self.window, 'playlist_tab', None)
        previous_tab = tab.currentIndex() if tab is not None else None
        add_batch(channels, play_first=False)
        if tab is not None and previous_tab is not None:
            try:
                tab.setCurrentIndex(previous_tab)
            except Exception as e:
                logger.debug(f"恢复页签失败: {e}")
        total = len(existing)
        if len(self._shuffle_order) != total:
            self._shuffle_pos = -1
            if self._queue_mode == 'shuffle' and total > 1:
                self._rebuild_shuffle_order(total)
        else:
            self._shuffle_pos = min(self._shuffle_pos, total - 1)
        cur_url = state.get('current_url') or ''
        idx = next((i for i, path in enumerate(existing) if path == cur_url), -1)
        if idx < 0:
            idx = state.get('current_index', -1)
            if not 0 <= idx < total:
                idx = -1
        if idx >= 0:
            try:
                self._select_channel_in_list(idx)
                self.window.current_channel = self._get_local_channels()[idx]
                self.window.update_channel_info_on_selection()
            except Exception as e:
                logger.debug(f"恢复队列选中项失败: {e}")
        logger.info(f"已恢复音乐队列: {total} 项，当前索引 {idx}")
        return True

    def _make_channel(self, path: str) -> dict:
        maker = getattr(self.window, '_create_local_video_channel', None)
        if callable(maker):
            try:
                return maker(path)
            except Exception as e:
                logger.debug(f"重建队列频道失败: {e}")
        name = os.path.splitext(os.path.basename(path))[0]
        group = self.window.language_manager.tr("local_audio", "本地音频")
        return {'name': name, 'url': path, 'group': group, '_groups': [group]}

    # ---------- 文件结束自动续播 ----------
    def _on_local_file_ended(self, ended_url: str):
        """本地文件播放结束时的回调"""
        if self._queue_mode == 'none':
            return
        if self._queue_mode == 'single':
            # 单文件循环由 mpv loop-file 处理，不应到这里
            return

        # 延迟一点避免与 END_FILE 处理冲突
        QTimer.singleShot(DelayMs.CHANNEL_CLICK, lambda: None if (_shiboken_isvalid and not _shiboken_isvalid(self)) else self._play_next_file(ended_url))

    def _play_next_file(self, ended_url: str):
        """播放下一个文件"""
        channels = self._get_local_channels()
        if not channels:
            return

        current_idx = self._find_current_index(channels, ended_url)
        if current_idx < 0:
            return

        if self._queue_mode == 'all':
            next_idx = (current_idx + 1) % len(channels)
        elif self._queue_mode == 'shuffle':
            next_idx = self._pick_random_index(len(channels), current_idx)
        else:
            return

        if next_idx == current_idx and len(channels) == 1:
            # 只有一个文件，重新播放
            channel = channels[current_idx]
            self._notify_skip_resume(channel)
            self._replay_channel(channel)
            return

        channel = channels[next_idx]
        # 通知断点续播控制器跳过下次自动恢复
        self._notify_skip_resume(channel)
        # 更新 UI 选中项
        self._select_channel_in_list(next_idx)
        self._persist_queue_state()
        # 播放
        QTimer.singleShot(DelayMs.LAYOUT_SETTLE, lambda: self.window and self.window.play_channel(channel))

    def _replay_channel(self, channel: dict):
        """重新播放同一频道"""
        try:
            QTimer.singleShot(DelayMs.LAYOUT_SETTLE, lambda: self.window and self.window.play_channel(channel))
        except Exception as e:
            logger.debug(f"重新播放失败: {e}")

    def _notify_skip_resume(self, channel: dict):
        """通知断点续播控制器跳过下次自动恢复"""
        try:
            resume_ctrl = getattr(self.window, 'resume_ctrl', None)
            if resume_ctrl and hasattr(resume_ctrl, 'set_skip_next_resume'):
                url = channel.get('url', '') if isinstance(channel, dict) else ''
                if url:
                    resume_ctrl.set_skip_next_resume(url)
        except Exception as e:
            logger.debug(f"通知跳过断点恢复失败: {e}")

    def _get_local_channels(self) -> list:
        """获取本地频道列表（即文件队列）"""
        channels = getattr(self.window, '_local_channels', None)
        if channels and isinstance(channels, list):
            return channels
        return []

    def _find_current_index(self, channels: list, url: str) -> int:
        """根据 URL 找到当前频道的索引"""
        if not url:
            # 回退到 current_channel
            cur = getattr(self.window, 'current_channel', None)
            if cur and isinstance(cur, dict):
                url = cur.get('url', '')
        if not url:
            return -1
        for i, ch in enumerate(channels):
            if isinstance(ch, dict) and ch.get('url') == url:
                return i
        return -1

    def _rebuild_shuffle_order(self, total: int) -> list:
        """重建随机序：整条队列打乱一次，之后按索引逐项走。"""
        order = list(range(total))
        random.shuffle(order)
        self._shuffle_order = order
        self._shuffle_pos = -1
        return order

    def _pick_random_index(self, total: int, current_idx: int) -> int:
        """按持久化的随机序取下一项，走完一轮再重排（结果可跨重启续上）。"""
        if total <= 1:
            return 0
        order = self._shuffle_order
        if len(order) != total:
            order = self._rebuild_shuffle_order(total)
        for _ in range(total * 2):
            self._shuffle_pos += 1
            if self._shuffle_pos >= len(order):
                order = self._rebuild_shuffle_order(total)
                self._shuffle_pos = 0
            idx = order[self._shuffle_pos]
            if idx != current_idx:
                return idx
        return current_idx

    def _select_channel_in_list(self, idx: int):
        """在 local_channel_list UI 中选中指定索引的项"""
        try:
            cl = getattr(self.window, 'local_channel_list', None)
            if cl and 0 <= idx < cl.count():
                item = cl.item(idx)
                if item:
                    cl.setCurrentItem(item)
        except Exception as e:
            logger.debug(f"选中列表项失败: {e}")

    # ---------- 上一文件 / 下一文件 ----------
    def play_next(self):
        """播放下一个文件"""
        channels = self._get_local_channels()
        if not channels:
            return
        cur = getattr(self.window, 'current_channel', None)
        cur_url = cur.get('url', '') if cur and isinstance(cur, dict) else ''
        idx = self._find_current_index(channels, cur_url)
        if idx < 0:
            idx = 0
        else:
            idx = (idx + 1) % len(channels)
        self._select_channel_in_list(idx)
        channel = channels[idx]
        self._notify_skip_resume(channel)
        self._persist_queue_state()
        QTimer.singleShot(DelayMs.LAYOUT_SETTLE, lambda: self.window and self.window.play_channel(channel))

    def play_previous(self):
        """播放上一个文件"""
        channels = self._get_local_channels()
        if not channels:
            return
        cur = getattr(self.window, 'current_channel', None)
        cur_url = cur.get('url', '') if cur and isinstance(cur, dict) else ''
        idx = self._find_current_index(channels, cur_url)
        if idx < 0:
            idx = 0
        else:
            idx = (idx - 1) % len(channels)
        self._select_channel_in_list(idx)
        channel = channels[idx]
        self._notify_skip_resume(channel)
        self._persist_queue_state()
        QTimer.singleShot(DelayMs.LAYOUT_SETTLE, lambda: self.window and self.window.play_channel(channel))

    # ---------- AB 循环 ----------
    def ab_loop_set_a(self) -> Optional[float]:
        """设置 A 点"""
        pc = self.window.player_controller
        if not pc or not pc.is_playing or not hasattr(pc, 'ab_loop_set_a'):
            return None
        pos = pc.ab_loop_set_a()
        tr = self.window.language_manager.tr
        if hasattr(self.window, '_show_osd_feedback'):
            self.window._show_osd_feedback(f"{tr('osd_ab_loop_a', 'A-B Loop A')}: {pos:.2f}s")
        return pos

    def ab_loop_set_b(self) -> Optional[float]:
        """设置 B 点"""
        pc = self.window.player_controller
        if not pc or not pc.is_playing or not hasattr(pc, 'ab_loop_set_b'):
            return None
        pos = pc.ab_loop_set_b()
        tr = self.window.language_manager.tr
        if hasattr(self.window, '_show_osd_feedback'):
            self.window._show_osd_feedback(f"{tr('osd_ab_loop_b', 'A-B Loop B')}: {pos:.2f}s")
        return pos

    def ab_loop_clear(self):
        """清除 AB 循环"""
        pc = self.window.player_controller
        if not pc or not hasattr(pc, 'ab_loop_clear'):
            return
        pc.ab_loop_clear()
        tr = self.window.language_manager.tr
        if hasattr(self.window, '_show_osd_feedback'):
            self.window._show_osd_feedback(tr('osd_ab_loop_cleared', 'A-B Loop cleared'))

    def get_ab_loop_status(self) -> dict:
        pc = self.window.player_controller
        if not pc or not hasattr(pc, 'ab_loop_get_status'):
            return {'a': None, 'b': None, 'active': False}
        return pc.ab_loop_get_status()

    # ---------- 逐帧播放 ----------
    def frame_step(self):
        """前进一帧"""
        pc = self.window.player_controller
        if not pc or not pc.is_playing or not hasattr(pc, 'frame_step'):
            return
        pc.frame_step()

    def frame_back_step(self):
        """后退一帧"""
        pc = self.window.player_controller
        if not pc or not pc.is_playing or not hasattr(pc, 'frame_back_step'):
            return
        pc.frame_back_step()
