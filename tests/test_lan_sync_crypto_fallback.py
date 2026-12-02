"""纯 Python 加密回退：Android 没有 cryptography 时同步仍可用。

桌面端有 cryptography，测试同时校验回退实现与它的结果完全一致；
再用子进程屏蔽 cryptography，验证 crypto 模块会走回退并完成加解密。
"""

import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.lan_sync import _crypto_fallback as fallback

cryptography = pytest.importorskip('cryptography')
from cryptography.hazmat.primitives import hashes  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey  # noqa: E402
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402
from cryptography.hazmat.primitives.kdf.hkdf import HKDF  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_x25519_and_hkdf_match_cryptography():
    raw_a = bytes(range(32))
    raw_b = bytes(range(32, 64))
    fb_a = fallback.X25519PrivateKey.from_private_bytes(raw_a)
    fb_b = fallback.X25519PrivateKey.from_private_bytes(raw_b)
    cr_a = X25519PrivateKey.from_private_bytes(raw_a)
    cr_b = X25519PrivateKey.from_private_bytes(raw_b)

    assert fb_a.public_key().public_bytes_raw() == cr_a.public_key().public_bytes_raw()
    assert fb_a.exchange(fb_b.public_key()) == cr_a.exchange(cr_b.public_key())

    salt = os.urandom(16)
    info = b'guangyu-sync-v1|test'
    shared = fb_a.exchange(fb_b.public_key())
    assert fallback.HKDF(hashes.SHA256(), 32, salt, info).derive(shared) == HKDF(
        algorithm=hashes.SHA256(), length=32, salt=salt, info=info).derive(shared)


def test_aes_gcm_matches_cryptography_and_rejects_tamper():
    key = os.urandom(32)
    nonce = os.urandom(12)
    aad = b'sync-v1|POST|/snapshot'
    data = os.urandom(1500)

    fb = fallback.AESGCM(key)
    cr = AESGCM(key)
    ciphertext = fb.encrypt(nonce, data, aad)
    assert ciphertext == cr.encrypt(nonce, data, aad)
    assert fb.decrypt(nonce, ciphertext, aad) == data
    assert cr.decrypt(nonce, ciphertext, aad) == data

    tampered = ciphertext[:-1] + bytes([ciphertext[-1] ^ 1])
    with pytest.raises(ValueError):
        fb.decrypt(nonce, tampered, aad)


def test_crypto_module_falls_back_when_cryptography_missing():
    code = (
        "import os, sys\n"
        "sys.modules['cryptography'] = None\n"
        f"sys.path.insert(0, {ROOT!r})\n"
        "from services.lan_sync import crypto\n"
        "assert crypto.AESGCM.__module__ == 'services.lan_sync._crypto_fallback'\n"
        "key = os.urandom(32)\n"
        "env = crypto.seal(key, {'a': 1}, b'aad')\n"
        "assert crypto.open_sealed(key, env, b'aad') == {'a': 1}\n"
        "print('OK')\n"
    )
    out = subprocess.run(
        [sys.executable, '-c', code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert 'OK' in out.stdout
