"""同步加密原语测试：密钥协商、AES-GCM、配对验证码、防重放。"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.lan_sync import crypto
from services.lan_sync.crypto import SyncCryptoError
from services.lan_sync.identity import DeviceIdentity


def test_identity_persists_and_reloads(tmp_path):
    path = str(tmp_path / 'sync_identity.json')
    first = DeviceIdentity.load_or_create(path, 'PC-A')
    second = DeviceIdentity.load_or_create(path)
    assert first.device_id == second.device_id
    assert first.public_key == second.public_key
    assert len(first.device_id) == 32


def test_ecdh_derives_same_key_on_both_sides():
    a = DeviceIdentity.generate('A')
    b = DeviceIdentity.generate('B')
    salt = os.urandom(16)
    key_a = crypto.derive_peer_key(a.private_raw, b.public_key, salt, a.device_id, b.device_id)
    key_b = crypto.derive_peer_key(b.private_raw, a.public_key, salt, b.device_id, a.device_id)
    assert key_a == key_b and len(key_a) == 32


def test_sas_matches_on_both_sides_and_depends_on_salt():
    a = DeviceIdentity.generate('A')
    b = DeviceIdentity.generate('B')
    salt = os.urandom(16)
    sas_a = crypto.compute_sas(salt, a.device_id, b.device_id, a.public_key, b.public_key)
    sas_b = crypto.compute_sas(salt, b.device_id, a.device_id, b.public_key, a.public_key)
    assert sas_a == sas_b
    assert len(sas_a) == 6 and sas_a.isdigit()
    other = crypto.compute_sas(os.urandom(16), a.device_id, b.device_id,
                               a.public_key, b.public_key)
    assert other != sas_a


def test_seal_and_open_roundtrip_and_tamper_rejected():
    key = os.urandom(32)
    aad = crypto.request_aad('POST', '/sync/v1/snapshot', 'devA', '1700000000', 'n1')
    envelope = crypto.seal(key, {'records': [{'key': 'x'}]}, aad)
    assert crypto.open_sealed(key, envelope, aad) == {'records': [{'key': 'x'}]}

    # 改一个字节必须解密失败
    raw = bytearray(crypto.b64d(envelope['ct']))
    raw[0] ^= 0x01
    tampered = {'n': envelope['n'], 'ct': crypto.b64e(bytes(raw))}
    with pytest.raises(SyncCryptoError):
        crypto.open_sealed(key, tampered, aad)

    # AAD 不一致（例如被挪到别的路径/别的设备）也必须失败
    with pytest.raises(SyncCryptoError):
        crypto.open_sealed(key, envelope, crypto.request_aad(
            'POST', '/sync/v1/state', 'devA', '1700000000', 'n1'))


def test_replay_guard_rejects_duplicate_and_stale_nonce():
    guard = crypto.ReplayGuard(window_seconds=120)
    now = 1_700_000_000
    assert guard.check('devA', now, 'nonce-1', now=now) is True
    assert guard.check('devA', now, 'nonce-1', now=now) is False
    assert guard.check('devA', now - 300, 'nonce-2', now=now) is False
    assert guard.check('devB', now, 'nonce-1', now=now) is True
