"""频道状态的唯一存储。

桌面端和 Android 共享这份实现。频道状态只有这里一份：

* 两个来源块（本地块、订阅块）是唯一的可写数据；
* 聚合表由两个块按「本地在前、订阅在后、按播放地址去重」派生；
* 界面/模型/服务端只拿 ``local_channels`` / ``subscription_channels`` /
  ``channels`` 三个只读视图，结构修改必须走本类提供的命令。
"""

import copy
import threading
from collections.abc import Sequence
from typing import Any, Callable, Dict, Iterable, List, Optional

from services.channel_dedup_service import merge_channel_blocks

LOCAL = 'local'
SUBSCRIPTION = 'subscription'

_BLOCK_SCOPES = (LOCAL, SUBSCRIPTION)


class ChannelView(Sequence):
    """只读频道序列：包装存储内部列表，读操作与 list 一致，禁止结构修改。"""

    __slots__ = ('_channels',)

    def __init__(self, channels: List[Dict[str, Any]]):
        self._channels = channels

    def __len__(self) -> int:
        return len(self._channels)

    def __getitem__(self, index):
        return self._channels[index]

    def __iter__(self):
        return iter(self._channels)

    def __contains__(self, item):
        return item in self._channels

    def __eq__(self, other):
        if isinstance(other, (ChannelView, list, tuple)):
            return list(self._channels) == list(other)
        return NotImplemented

    def __repr__(self) -> str:
        return f"ChannelView({self._channels!r})"


class ChannelStore:
    """频道块与聚合表的唯一持有者。"""

    def __init__(self):
        self._blocks: Dict[str, List[Dict[str, Any]]] = {
            LOCAL: [],
            SUBSCRIPTION: [],
        }
        self._aggregate: List[Dict[str, Any]] = []
        self._lock = threading.RLock()

    # ---------- 只读视图 ----------

    @property
    def local_channels(self) -> ChannelView:
        return ChannelView(self._blocks[LOCAL])

    @property
    def subscription_channels(self) -> ChannelView:
        return ChannelView(self._blocks[SUBSCRIPTION])

    @property
    def channels(self) -> ChannelView:
        """聚合表（派生数据，只读）。"""
        return ChannelView(self._aggregate)

    def block(self, scope: str) -> ChannelView:
        return ChannelView(self._blocks[self._check_scope(scope)])

    def snapshot(self) -> List[Dict[str, Any]]:
        """聚合表的深拷贝，供需要与内部数据隔离的调用方使用。"""
        with self._lock:
            return copy.deepcopy(self._aggregate)

    def count(self) -> int:
        with self._lock:
            return len(self._aggregate)

    def get_channel_by_index(self, idx: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            if 0 <= idx < len(self._aggregate):
                return copy.deepcopy(self._aggregate[idx])
            return None

    # ---------- 写命令（唯一存储入口） ----------

    def replace(self, scope: str, channels: Iterable[Dict[str, Any]]) -> None:
        with self._lock:
            self._blocks[self._check_scope(scope)] = list(channels)

    def replace_all(self, channels: Iterable[Dict[str, Any]]) -> None:
        """把给定列表当作完整频道表：写入本地块并清空订阅块。"""
        with self._lock:
            self._blocks[LOCAL] = list(channels)
            self._blocks[SUBSCRIPTION] = []

    def append(self, scope: str, channel: Dict[str, Any]) -> None:
        with self._lock:
            self._blocks[self._check_scope(scope)].append(channel)

    def extend(self, scope: str, channels: Iterable[Dict[str, Any]]) -> None:
        with self._lock:
            self._blocks[self._check_scope(scope)].extend(channels)

    def insert(self, scope: str, index: int, channel: Dict[str, Any]) -> None:
        with self._lock:
            block = self._blocks[self._check_scope(scope)]
            block.insert(index, channel)

    def remove_at(self, scope: str, index: int) -> None:
        with self._lock:
            block = self._blocks[self._check_scope(scope)]
            if 0 <= index < len(block):
                block.pop(index)

    def remove_indices(self, scope: str, indices: Iterable[int]) -> None:
        """按块内下标批量删除；倒序删除避免下标偏移。"""
        with self._lock:
            block = self._blocks[self._check_scope(scope)]
            for index in sorted({i for i in indices if 0 <= i < len(block)}, reverse=True):
                block.pop(index)

    def update_at(self, scope: str, index: int, fields: Dict[str, Any]) -> None:
        with self._lock:
            block = self._blocks[self._check_scope(scope)]
            if 0 <= index < len(block):
                block[index].update(fields)

    def set_at(self, scope: str, index: int, channel: Dict[str, Any]) -> None:
        with self._lock:
            block = self._blocks[self._check_scope(scope)]
            if 0 <= index < len(block):
                block[index] = channel

    def sort(self, scope: str, key: Callable[[Dict[str, Any]], Any]) -> None:
        with self._lock:
            block = self._blocks[self._check_scope(scope)]
            block[:] = sorted(block, key=key)

    def clear(self, scope: Optional[str] = None) -> None:
        with self._lock:
            if scope is None:
                self._blocks[LOCAL].clear()
                self._blocks[SUBSCRIPTION].clear()
                self._aggregate.clear()
                return
            self._blocks[self._check_scope(scope)].clear()

    # ---------- 派生 ----------

    def rebuild(self) -> List[Dict[str, Any]]:
        """按两个来源块重建聚合表，返回其内部列表（元素与块共享）。"""
        with self._lock:
            self._aggregate[:] = merge_channel_blocks(
                self._blocks[LOCAL], self._blocks[SUBSCRIPTION])
            return self._aggregate

    @staticmethod
    def _check_scope(scope: str) -> str:
        if scope not in _BLOCK_SCOPES:
            raise ValueError(f"未知的频道块: {scope!r}")
        return scope
