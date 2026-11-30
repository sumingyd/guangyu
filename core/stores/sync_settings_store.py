"""局域网同步设置域存储。"""

DEFAULT_SYNC_PORT = 8787


class SyncSettingsStore:
    """同步开关、设备名与监听端口，落在 config.ini 的 [Sync] 段。"""

    def __init__(self, facade):
        self._facade = facade

    def save_sync_settings(self, enabled: bool = False, device_name: str = '',
                           port: int = DEFAULT_SYNC_PORT):
        f = self._facade
        f.set_value('Sync', 'enabled', str(bool(enabled)))
        f.set_value('Sync', 'device_name', device_name or '')
        f.set_value('Sync', 'port', str(int(port or DEFAULT_SYNC_PORT)))
        return f.save_config()

    def load_sync_settings(self) -> dict:
        f = self._facade
        port = f._parse_int(f.get_value('Sync', 'port', str(DEFAULT_SYNC_PORT)),
                            DEFAULT_SYNC_PORT)
        if not (1024 <= port <= 65535):
            port = DEFAULT_SYNC_PORT
        return {
            'enabled': f._parse_bool(f.get_value('Sync', 'enabled', 'False'), False),
            'device_name': (f.get_value('Sync', 'device_name', '') or '').strip(),
            'port': port,
        }
