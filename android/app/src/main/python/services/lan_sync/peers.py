"""已配对设备列表（``<配置目录>/sync_peers.json``）。

每条记录包含对端设备 ID、名称、最近一次连接的 IP/端口、对端公钥与配对时
派生出的传输密钥。删除记录即视为取消配对，对端下次请求会收到 401。
"""

import json
import os
import threading
from datetime import datetime


def _now_text() -> str:
    return datetime.now().isoformat(timespec='seconds')


class PeerStore:
    def __init__(self, path: str):
        self._path = path
        self._lock = threading.RLock()
        self._peers = {}
        self._load()

    def _load(self):
        try:
            with open(self._path, 'r', encoding='utf-8') as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return
        items = data.get('peers') if isinstance(data, dict) else None
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            device_id = str(item.get('device_id') or '')
            if not device_id:
                continue
            self._peers[device_id] = dict(item)

    def _save(self):
        os.makedirs(os.path.dirname(os.path.abspath(self._path)), exist_ok=True)
        payload = {'peers': list(self._peers.values())}
        tmp = f'{self._path}.tmp'
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self._path)

    def all(self):
        with self._lock:
            items = [dict(peer) for peer in self._peers.values()]
        items.sort(key=lambda peer: (str(peer.get('name') or ''), str(peer.get('device_id'))))
        return items

    def get(self, device_id: str):
        with self._lock:
            peer = self._peers.get(device_id)
            return dict(peer) if peer else None

    def upsert(self, peer: dict):
        device_id = str(peer.get('device_id') or '')
        if not device_id:
            raise ValueError('peer.device_id 不能为空')
        with self._lock:
            existing = self._peers.get(device_id) or {}
            merged = dict(existing)
            merged.update(peer)
            merged.setdefault('paired_at', _now_text())
            self._peers[device_id] = merged
            self._save()
            return dict(merged)

    def update_status(self, device_id: str, **fields):
        with self._lock:
            peer = self._peers.get(device_id)
            if peer is None:
                return None
            peer.update(fields)
            self._save()
            return dict(peer)

    def remove(self, device_id: str) -> bool:
        with self._lock:
            if device_id not in self._peers:
                return False
            self._peers.pop(device_id, None)
            self._save()
            return True

    def clear(self):
        with self._lock:
            self._peers.clear()
            self._save()
