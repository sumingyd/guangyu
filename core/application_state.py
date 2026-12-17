import copy
import threading
from typing import List, Dict, Any
from core.stores.channel_store import ChannelStore
from utils.singleton import Singleton


def _all_channels_text():
    try:
        from core.language_manager import LanguageManager
        return LanguageManager().tr("all_channels", "All Channels")
    except Exception:
        return "All Channels"


class ApplicationState(Singleton):

    def __init__(self):
        if self._initialized:
            return

        # 频道状态唯一存储：两个来源块与聚合表都由它持有
        self.channels_store = ChannelStore()

        # 频道分组（从实际数据中提取，初始为空）
        self._channel_groups: List[str] = [_all_channels_text()]

        # EPG 节目单数据（初始为空字典）
        self._epg_data: Dict[str, Any] = {}

        self._groups_lock = threading.Lock()
        self._epg_lock = threading.Lock()

        self._initialized = True

    @property
    def channels(self) -> List[Dict[str, Any]]:
        """聚合表（本地块在前、订阅块在后、已去重）的深拷贝。"""
        return self.channels_store.snapshot()

    @channels.setter
    def channels(self, value: List[Dict[str, Any]]):
        """整表替换：写入唯一存储并立即重建聚合表。"""
        self.channels_store.replace_all(value or [])
        self.channels_store.rebuild()

    def get_channel_by_index(self, idx: int) -> Dict[str, Any] | None:
        """获取频道的深拷贝，修改返回值不会影响原始数据"""
        return self.channels_store.get_channel_by_index(idx)

    @property
    def channel_count(self) -> int:
        return self.channels_store.count()

    @property
    def channel_groups(self) -> List[str]:
        with self._groups_lock:
            return self._channel_groups.copy()

    @channel_groups.setter
    def channel_groups(self, value: List[str]):
        with self._groups_lock:
            self._channel_groups = value

    @property
    def epg_data(self) -> Dict[str, Any]:
        with self._epg_lock:
            return copy.deepcopy(self._epg_data)

    @epg_data.setter
    def epg_data(self, value: Dict[str, Any]):
        with self._epg_lock:
            self._epg_data = value

    def update_epg_data(self, new_data: Dict[str, Any]):
        with self._epg_lock:
            self._epg_data.clear()
            self._epg_data.update(new_data)

    def get_epg_channel_count(self) -> int:
        with self._epg_lock:
            return len(self._epg_data)

    def get_epg_sample(self) -> tuple:
        with self._epg_lock:
            if not self._epg_data:
                return (None, None)
            sample_channel = list(self._epg_data.keys())[0]
            sample_date = None
            if sample_channel and self._epg_data[sample_channel]:
                sample_date = self._epg_data[sample_channel][0].get('start', 'N/A')
            return (sample_channel, sample_date)

    def clear_all(self):
        self.channels_store.clear()
        with self._groups_lock:
            self._channel_groups = [_all_channels_text()]
        with self._epg_lock:
            self._epg_data.clear()


# 全局单例实例
app_state = ApplicationState()
