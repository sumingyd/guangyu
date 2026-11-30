"""混合逻辑时钟（HLC）。

格式：``<13 位毫秒>-<4 位计数>-<设备ID前 8 位>``，例如
``1798765432100-0003-d3f1a2b4``。毫秒补零后字符串字典序与数值序一致，
但仍以 :func:`hlc_key` 的元组比较为准。

物理时间只用于粗排序；系统时间被手工回拨时，依靠传入的 ``last_hlc``
（持久化在 sync.db 的 meta 表）保证新写入仍然大于历史写入。
"""

import threading
import time

MAX_COUNTER = 9999


def parse_hlc(value):
    """解析 HLC 字符串，返回 (毫秒, 计数, 设备ID)；非法值返回 None。"""
    if not isinstance(value, str):
        return None
    parts = value.split('-')
    if len(parts) != 3:
        return None
    try:
        ms = int(parts[0])
        counter = int(parts[1])
    except (TypeError, ValueError):
        return None
    device = parts[2]
    if ms < 0 or counter < 0 or not device:
        return None
    return ms, counter, device


def hlc_key(value):
    """比较用的排序键；非法 HLC 排在所有合法值之前。"""
    parsed = parse_hlc(value)
    if parsed is None:
        return (-1, -1, '')
    return parsed


class HLC:
    def __init__(self, device_id, last_hlc='', now=None):
        raw = ''.join(ch for ch in str(device_id or '') if ch.isalnum())
        self.device_id = raw[:8] or 'unknown0'
        self._now = now or (lambda: int(time.time() * 1000))
        self._lock = threading.Lock()
        self._ms = 0
        self._counter = 0
        parsed = parse_hlc(last_hlc)
        if parsed is not None:
            self._ms, self._counter, _ = parsed

    def tick(self):
        """生成本地新写入的 HLC，保证严格大于本机此前的任何 HLC。"""
        with self._lock:
            now = int(self._now())
            if now > self._ms:
                self._ms = now
                self._counter = 0
            else:
                self._counter += 1
                if self._counter > MAX_COUNTER:
                    self._ms += 1
                    self._counter = 0
            return self._format()

    def observe(self, remote_hlc):
        """收到对端 HLC 后推进本地时钟，使后续本地写入排在它之后。"""
        parsed = parse_hlc(remote_hlc)
        if parsed is None:
            return self.last_hlc()
        remote_ms, remote_counter, _ = parsed
        with self._lock:
            now = int(self._now())
            max_ms = max(now, self._ms, remote_ms)
            if max_ms == self._ms == remote_ms:
                self._counter = max(self._counter, remote_counter) + 1
            elif max_ms == self._ms:
                self._counter += 1
            elif max_ms == remote_ms:
                self._counter = remote_counter + 1
            else:
                self._counter = 0
            self._ms = max_ms
            if self._counter > MAX_COUNTER:
                self._ms += 1
                self._counter = 0
            return self._format()

    def last_hlc(self):
        with self._lock:
            return self._format()

    def _format(self):
        return f"{self._ms:013d}-{self._counter:04d}-{self.device_id}"
