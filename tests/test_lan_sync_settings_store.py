"""同步设置存储测试：[Sync] 段的默认值与落盘/读取。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.stores.sync_settings_store import SyncSettingsStore


class _Facade:
    def __init__(self):
        self.values = {}

    def get_value(self, section, key, default=None):
        return self.values.get((section, key), default)

    def set_value(self, section, key, value):
        self.values[(section, key)] = value

    @staticmethod
    def _parse_bool(value, default=False):
        if value is None:
            return default
        return str(value).strip().lower() in ('1', 'true', 'yes', 'on')

    @staticmethod
    def _parse_int(value, default=0):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def save_config(self):
        return True


def test_defaults_are_off_with_8787():
    store = SyncSettingsStore(_Facade())
    settings = store.load_sync_settings()
    assert settings == {'enabled': False, 'device_name': '', 'port': 8787}


def test_roundtrip_and_invalid_port_fallback():
    store = SyncSettingsStore(_Facade())
    store.save_sync_settings(enabled=True, device_name='客厅 PC', port=8899)
    assert store.load_sync_settings() == {
        'enabled': True, 'device_name': '客厅 PC', 'port': 8899}

    facade = _Facade()
    facade.values[('Sync', 'port')] = 'not-a-port'
    assert SyncSettingsStore(facade).load_sync_settings()['port'] == 8787
