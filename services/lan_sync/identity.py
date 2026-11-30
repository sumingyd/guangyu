"""本机同步身份：设备 ID、长期 X25519 密钥与设备名。

身份文件（默认 ``<配置目录>/sync_identity.json``）只保存在本机，不上传。
"""

import json
import os
import secrets
import socket

from . import crypto


def default_device_name() -> str:
    try:
        host = socket.gethostname() or ''
    except OSError:
        host = ''
    host = host.strip() or 'PC'
    return f'PC-{host}'[:48]


class DeviceIdentity:
    def __init__(self, device_id: str, private_key, name: str = ''):
        self.device_id = device_id
        self.private_key = private_key
        self.name = name or default_device_name()

    @property
    def public_key(self) -> str:
        return crypto.public_b64(self.private_key)

    @property
    def private_raw(self) -> bytes:
        return crypto.private_raw(self.private_key)

    @classmethod
    def generate(cls, name: str = '') -> 'DeviceIdentity':
        return cls(secrets.token_hex(16), crypto.generate_private_key(), name)

    @classmethod
    def load_or_create(cls, path: str, name: str = '') -> 'DeviceIdentity':
        identity = cls._load(path)
        if identity is None:
            identity = cls.generate(name)
            identity.save(path)
            return identity
        if name:
            identity.name = name
        return identity

    @classmethod
    def _load(cls, path: str):
        try:
            with open(path, 'r', encoding='utf-8') as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return None
        device_id = str(data.get('device_id') or '')
        private_key_b64 = str(data.get('private_key') or '')
        if len(device_id) < 8 or not private_key_b64:
            return None
        try:
            key = crypto.X25519PrivateKey.from_private_bytes(crypto.b64d(private_key_b64))
        except Exception:  # noqa: BLE001 - 损坏的身份按未创建处理
            return None
        return cls(device_id, key, str(data.get('name') or ''))

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        payload = {
            'device_id': self.device_id,
            'private_key': crypto.b64e(self.private_raw),
            'public_key': self.public_key,
            'name': self.name,
        }
        tmp = f'{path}.tmp'
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
