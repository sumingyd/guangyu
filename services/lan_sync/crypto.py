"""同步传输的加密与鉴权原语。

- 密钥协商：X25519（双方长期密钥，配对时交换公钥）+ HKDF-SHA256
- 正文加密：AES-256-GCM，请求 body 只有密文与 GCM nonce
- 请求鉴权：AAD 绑定 方法/路径/设备ID/时间戳/nonce，配合 ReplayGuard 防重放
- 配对核验：由双方公钥与随机盐导出 6 位验证码（SAS），用户在两台设备上比对

加密只防局域网内的被动抓包与篡改，不做证书体系；AES-GCM 的认证标签同时
保证密文未被改动。订阅源 URL 里的账号/密码因此不会以明文出现在局域网中。
"""

import base64
import hashlib
import hmac
import json
import os
import threading
import time

try:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.x25519 import (
        X25519PrivateKey,
        X25519PublicKey,
    )
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
except ImportError:  # Android（Chaquopy）运行库没有 cryptography，改用纯 Python 实现
    from ._crypto_fallback import (
        AESGCM,
        HKDF,
        X25519PrivateKey,
        X25519PublicKey,
        hashes,
    )

PROTOCOL_VERSION = 1

# 允许的时钟偏差：超过即拒绝，避免旧请求被回放
AUTH_WINDOW_SECONDS = 120


class SyncCryptoError(Exception):
    """密钥、密文或配对数据非法。"""


def b64e(raw: bytes) -> str:
    return base64.b64encode(raw).decode('ascii')


def b64d(text: str) -> bytes:
    try:
        return base64.b64decode(str(text).encode('ascii'), validate=True)
    except Exception as exc:  # noqa: BLE001 - 统一转成协议错误
        raise SyncCryptoError('base64 数据非法') from exc


def generate_private_key():
    return X25519PrivateKey.generate()


def private_raw(private_key) -> bytes:
    return private_key.private_bytes_raw()


def public_b64(private_key) -> str:
    return b64e(private_key.public_key().public_bytes_raw())


def public_from_b64(text: str):
    try:
        return X25519PublicKey.from_public_bytes(b64d(text))
    except SyncCryptoError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise SyncCryptoError('对端公钥非法') from exc


def derive_peer_key(my_private_raw: bytes, peer_public_b64: str, salt: bytes,
                    device_a: str, device_b: str) -> bytes:
    """由静态 X25519 密钥与配对盐派生双方共享的传输密钥（32 字节）。"""
    if not salt:
        raise SyncCryptoError('配对盐为空')
    private_key = X25519PrivateKey.from_private_bytes(my_private_raw)
    shared = private_key.exchange(public_from_b64(peer_public_b64))
    ids = '|'.join(sorted([str(device_a or ''), str(device_b or '')]))
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        info=f'guangyu-sync-v1|{ids}'.encode('utf-8'),
    ).derive(shared)


def compute_sas(salt: bytes, device_a: str, device_b: str,
                public_a: str, public_b: str) -> str:
    """由双方身份与公钥导出 6 位验证码，用于配对时肉眼核对。"""
    parts = sorted([
        f'{device_a}|{public_a}',
        f'{device_b}|{public_b}',
    ])
    digest = hmac.new(salt, '|'.join(parts).encode('utf-8'), hashlib.sha256).digest()
    return f'{int.from_bytes(digest[:8], "big") % 1000000:06d}'


def request_aad(method: str, path: str, device_id: str,
                timestamp: str, nonce: str) -> bytes:
    return (f'sync-v1|{method.upper()}|{path}|{device_id}|'
            f'{timestamp}|{nonce}').encode('utf-8')


def response_aad(request_aad_bytes: bytes) -> bytes:
    """响应复用请求的 AAD 并加后缀，避免请求与响应密文互换。"""
    return request_aad_bytes + b'|resp'


def pair_response_aad(device_a: str, device_b: str) -> bytes:
    ids = '|'.join(sorted([str(device_a or ''), str(device_b or '')]))
    return f'pair-response|{ids}'.encode('utf-8')


def seal(key: bytes, payload, aad: bytes) -> dict:
    """把 dict/bytes 加密成 ``{"n": nonce, "ct": 密文}`` 的 JSON 友好结构。"""
    if isinstance(payload, (bytes, bytearray)):
        raw = bytes(payload)
    else:
        raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, raw, aad)
    return {'n': b64e(nonce), 'ct': b64e(ciphertext)}


def open_sealed(key: bytes, envelope, aad: bytes):
    if not isinstance(envelope, dict) or 'n' not in envelope or 'ct' not in envelope:
        raise SyncCryptoError('密文结构非法')
    try:
        nonce = b64d(envelope['n'])
        ciphertext = b64d(envelope['ct'])
        if len(nonce) != 12:
            raise SyncCryptoError('GCM nonce 长度非法')
        raw = AESGCM(key).decrypt(nonce, ciphertext, aad)
        return json.loads(raw.decode('utf-8'))
    except SyncCryptoError:
        raise
    except Exception as exc:  # noqa: BLE001 - 解密失败统一报同一错误
        raise SyncCryptoError('解密失败或密文被篡改') from exc


class ReplayGuard:
    """按 (设备ID, nonce) 去重，并限制时间窗口。"""

    def __init__(self, window_seconds: int = AUTH_WINDOW_SECONDS, max_entries: int = 4096):
        self._window = int(window_seconds)
        self._max_entries = max(16, int(max_entries))
        self._lock = threading.Lock()
        self._seen = {}

    def check(self, device_id: str, timestamp, nonce: str, now=None) -> bool:
        if not device_id or not nonce or len(nonce) > 128:
            return False
        try:
            ts = int(timestamp)
        except (TypeError, ValueError):
            return False
        current = time.time() if now is None else float(now)
        if abs(current - ts) > self._window:
            return False
        key = (device_id, nonce)
        with self._lock:
            if key in self._seen:
                return False
            self._seen[key] = current
            if len(self._seen) > self._max_entries:
                self._purge(current)
            return True

    def _purge(self, now: float):
        expire_before = now - self._window * 2
        for key, seen_at in list(self._seen.items()):
            if seen_at < expire_before:
                self._seen.pop(key, None)
        if len(self._seen) > self._max_entries:
            # 极端情况下（同一窗口内大量请求）丢最早的条目，保证内存有上界
            overflow = len(self._seen) - self._max_entries
            for key, _ in sorted(self._seen.items(), key=lambda item: item[1])[:overflow]:
                self._seen.pop(key, None)
