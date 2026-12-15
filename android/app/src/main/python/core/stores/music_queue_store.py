"""音乐队列状态存储 — 队列顺序、随机序索引、当前位置（JSON 文件）。

和断点续播的分工（刻意不搞两套）：

- 本文件只负责**队列结构**：顺序、随机序列表与随机序索引、当前索引/当前 URL；
- 播放到第几秒仍然由 :class:`core.stores.resume_store.ResumeStore` 的
  ``resume_positions.json`` 统一记录，恢复时按 URL 取位置。
  队列 JSON 里不放秒数，避免两份位置互相覆盖。
"""

import json
import os
import tempfile
import time

from core.log_manager import global_logger as logger


class MusicQueueStore:
    """音乐队列结构存储，独立 JSON 文件 + 原子写入。"""

    _VERSION = 1

    def __init__(self, facade, queue_file: str):
        self._facade = facade
        self._queue_file = queue_file

    @property
    def queue_file(self) -> str:
        return self._queue_file

    @staticmethod
    def _to_int(value, default: int = -1) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def sanitize(self, raw) -> dict:
        """只保留结构合法的字段，坏数据不会让启动流程崩掉。"""
        if not isinstance(raw, dict):
            return {}
        order = [u for u in raw.get('order') or [] if isinstance(u, str) and u]
        if not order:
            return {}
        shuffle_order = []
        for index in raw.get('shuffle_order') or []:
            value = self._to_int(index, -1)
            if 0 <= value < len(order):
                shuffle_order.append(value)
        current_index = self._to_int(raw.get('current_index'), -1)
        if not -1 <= current_index < len(order):
            current_index = -1
        return {
            'version': self._VERSION,
            'mode': str(raw.get('mode') or 'none'),
            'order': order,
            'shuffle_order': shuffle_order,
            'shuffle_index': self._to_int(raw.get('shuffle_index'), -1),
            'current_index': current_index,
            'current_url': str(raw.get('current_url') or ''),
            'updated_at': self._to_int(raw.get('updated_at'), int(time.time())),
        }

    def save_queue_state(self, state: dict) -> bool:
        """整份覆盖写入；写失败只记日志，不影响播放。"""
        data = self.sanitize(state)
        if not data:
            self.clear_queue_state()
            return False
        try:
            with self._facade._lock:
                self._write(data)
            return True
        except Exception as e:
            logger.error(f"保存音乐队列状态失败: {e}")
            return False

    def load_queue_state(self) -> dict:
        """读取队列状态；文件不存在/损坏时返回空 dict。"""
        try:
            if not os.path.exists(self._queue_file):
                return {}
            with open(self._queue_file, 'r', encoding='utf-8') as handle:
                raw = json.load(handle)
        except (OSError, ValueError) as e:
            logger.debug(f"读取音乐队列状态失败: {e}")
            return {}
        return self.sanitize(raw)

    def clear_queue_state(self) -> bool:
        try:
            with self._facade._lock:
                if os.path.exists(self._queue_file):
                    os.remove(self._queue_file)
            return True
        except OSError as e:
            logger.debug(f"清除音乐队列状态失败: {e}")
            return False

    def _write(self, data: dict) -> None:
        directory = os.path.dirname(self._queue_file)
        os.makedirs(directory, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=directory, suffix='.tmp', prefix='music_queue_')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
            os.replace(tmp_path, self._queue_file)
        except Exception:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise
