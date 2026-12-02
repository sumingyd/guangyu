"""局域网同步加密的纯 Python 回退实现。

桌面端安装 ``cryptography`` 时不走这里；Android 的 Chaquopy 运行库里没有
``cryptography``（它带 Rust/C 扩展，当前 APK 未打包），导入
``services.lan_sync.crypto`` 会直接失败，表现为同步服务无法创建。
本模块用标准库实现同步用到的三个原语，接口与 ``cryptography`` 的对应
子集一致：

- X25519（RFC 7748）密钥交换
- HKDF-SHA256
- AES-256-GCM（RFC 5116 / NIST SP 800-38D）

只处理同步的小体积 JSON 快照，性能足够；实现不是常数时间，和局域网
被动抓包/篡改的威胁模型相符，不用于公开网络。
"""

import hashlib
import hmac
import os
import struct

_P = 2 ** 255 - 19
_A24 = 121665


# --------------------------------------------------------------- X25519
def _clamp(scalar: bytes) -> int:
    k = bytearray(scalar)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    return int.from_bytes(k, 'little')


def _x25519(scalar: bytes, u_bytes: bytes) -> bytes:
    k = _clamp(scalar)
    u = int.from_bytes(u_bytes, 'little') & ((1 << 255) - 1)
    x1 = u
    x2, z2 = 1, 0
    x3, z3 = u, 1
    swap = 0
    for t in range(254, -1, -1):
        kt = (k >> t) & 1
        swap ^= kt
        if swap:
            x2, x3 = x3, x2
            z2, z3 = z3, z2
        swap = kt
        a = (x2 + z2) % _P
        aa = a * a % _P
        b = (x2 - z2) % _P
        bb = b * b % _P
        e = (aa - bb) % _P
        c = (x3 + z3) % _P
        d = (x3 - z3) % _P
        da = d * a % _P
        cb = c * b % _P
        x3 = (da + cb) ** 2 % _P
        z3 = x1 * (da - cb) ** 2 % _P
        x2 = aa * bb % _P
        z2 = e * (aa + _A24 * e) % _P
    if swap:
        x2, x3 = x3, x2
        z2, z3 = z3, z2
    return (x2 * pow(z2, _P - 2, _P) % _P).to_bytes(32, 'little')


class X25519PublicKey:
    def __init__(self, raw: bytes):
        if len(raw) != 32:
            raise ValueError('X25519 公钥必须是 32 字节')
        self._raw = bytes(raw)

    @classmethod
    def from_public_bytes(cls, raw: bytes):
        return cls(raw)

    def public_bytes_raw(self) -> bytes:
        return self._raw


class X25519PrivateKey:
    def __init__(self, raw: bytes):
        if len(raw) != 32:
            raise ValueError('X25519 私钥必须是 32 字节')
        self._raw = bytes(raw)

    @classmethod
    def generate(cls):
        return cls(os.urandom(32))

    @classmethod
    def from_private_bytes(cls, raw: bytes):
        return cls(raw)

    def private_bytes_raw(self) -> bytes:
        return self._raw

    def public_key(self) -> X25519PublicKey:
        return X25519PublicKey(_x25519(self._raw, b'\x09' + b'\x00' * 31))

    def exchange(self, peer: X25519PublicKey) -> bytes:
        shared = _x25519(self._raw, peer.public_bytes_raw())
        if shared == b'\x00' * 32:
            raise ValueError('X25519 交换结果非法')
        return shared


# ------------------------------------------------------------------ HKDF
def _hkdf_sha256(ikm: bytes, salt: bytes, info: bytes, length: int) -> bytes:
    if salt is None:
        salt = b'\x00' * hashlib.sha256().digest_size
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    okm = b''
    block = b''
    counter = 1
    while len(okm) < length:
        block = hmac.new(
            prk, block + (info or b'') + bytes([counter]), hashlib.sha256
        ).digest()
        okm += block
        counter += 1
    return okm[:length]


class _SHA256:
    pass


class _Hashes:
    @staticmethod
    def SHA256():
        return _SHA256()


hashes = _Hashes()


class HKDF:
    def __init__(self, algorithm=None, length=32, salt=None, info=b''):
        self._length = int(length)
        self._salt = salt
        self._info = info or b''

    def derive(self, key_material: bytes) -> bytes:
        return _hkdf_sha256(key_material, self._salt, self._info, self._length)


# ------------------------------------------------------------------- AES
_SBOX = (
    0x63, 0x7c, 0x77, 0x7b, 0xf2, 0x6b, 0x6f, 0xc5, 0x30, 0x01, 0x67, 0x2b, 0xfe, 0xd7, 0xab, 0x76,
    0xca, 0x82, 0xc9, 0x7d, 0xfa, 0x59, 0x47, 0xf0, 0xad, 0xd4, 0xa2, 0xaf, 0x9c, 0xa4, 0x72, 0xc0,
    0xb7, 0xfd, 0x93, 0x26, 0x36, 0x3f, 0xf7, 0xcc, 0x34, 0xa5, 0xe5, 0xf1, 0x71, 0xd8, 0x31, 0x15,
    0x04, 0xc7, 0x23, 0xc3, 0x18, 0x96, 0x05, 0x9a, 0x07, 0x12, 0x80, 0xe2, 0xeb, 0x27, 0xb2, 0x75,
    0x09, 0x83, 0x2c, 0x1a, 0x1b, 0x6e, 0x5a, 0xa0, 0x52, 0x3b, 0xd6, 0xb3, 0x29, 0xe3, 0x2f, 0x84,
    0x53, 0xd1, 0x00, 0xed, 0x20, 0xfc, 0xb1, 0x5b, 0x6a, 0xcb, 0xbe, 0x39, 0x4a, 0x4c, 0x58, 0xcf,
    0xd0, 0xef, 0xaa, 0xfb, 0x43, 0x4d, 0x33, 0x85, 0x45, 0xf9, 0x02, 0x7f, 0x50, 0x3c, 0x9f, 0xa8,
    0x51, 0xa3, 0x40, 0x8f, 0x92, 0x9d, 0x38, 0xf5, 0xbc, 0xb6, 0xda, 0x21, 0x10, 0xff, 0xf3, 0xd2,
    0xcd, 0x0c, 0x13, 0xec, 0x5f, 0x97, 0x44, 0x17, 0xc4, 0xa7, 0x7e, 0x3d, 0x64, 0x5d, 0x19, 0x73,
    0x60, 0x81, 0x4f, 0xdc, 0x22, 0x2a, 0x90, 0x88, 0x46, 0xee, 0xb8, 0x14, 0xde, 0x5e, 0x0b, 0xdb,
    0xe0, 0x32, 0x3a, 0x0a, 0x49, 0x06, 0x24, 0x5c, 0xc2, 0xd3, 0xac, 0x62, 0x91, 0x95, 0xe4, 0x79,
    0xe7, 0xc8, 0x37, 0x6d, 0x8d, 0xd5, 0x4e, 0xa9, 0x6c, 0x56, 0xf4, 0xea, 0x65, 0x7a, 0xae, 0x08,
    0xba, 0x78, 0x25, 0x2e, 0x1c, 0xa6, 0xb4, 0xc6, 0xe8, 0xdd, 0x74, 0x1f, 0x4b, 0xbd, 0x8b, 0x8a,
    0x70, 0x3e, 0xb5, 0x66, 0x48, 0x03, 0xf6, 0x0e, 0x61, 0x35, 0x57, 0xb9, 0x86, 0xc1, 0x1d, 0x9e,
    0xe1, 0xf8, 0x98, 0x11, 0x69, 0xd9, 0x8e, 0x94, 0x9b, 0x1e, 0x87, 0xe9, 0xce, 0x55, 0x28, 0xdf,
    0x8c, 0xa1, 0x89, 0x0d, 0xbf, 0xe6, 0x42, 0x68, 0x41, 0x99, 0x2d, 0x0f, 0xb0, 0x54, 0xbb, 0x16,
)


def _xtime(value: int) -> int:
    value <<= 1
    if value & 0x100:
        value ^= 0x11b
    return value & 0xff


def _mix_columns(state):
    out = [0] * 16
    for c in range(4):
        i = 4 * c
        a0, a1, a2, a3 = state[i], state[i + 1], state[i + 2], state[i + 3]
        out[i] = _xtime(a0) ^ (_xtime(a1) ^ a1) ^ a2 ^ a3
        out[i + 1] = a0 ^ _xtime(a1) ^ (_xtime(a2) ^ a2) ^ a3
        out[i + 2] = a0 ^ a1 ^ _xtime(a2) ^ (_xtime(a3) ^ a3)
        out[i + 3] = (_xtime(a0) ^ a0) ^ a1 ^ a2 ^ _xtime(a3)
    return out


def _shift_rows(state):
    out = [0] * 16
    for c in range(4):
        for r in range(4):
            out[4 * c + r] = state[4 * ((c + r) % 4) + r]
    return out


def _expand_key(key: bytes):
    nk = len(key) // 4
    nr = nk + 6
    words = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (nr + 1)):
        temp = list(words[i - 1])
        if i % nk == 0:
            temp = temp[1:] + temp[:1]
            temp = [_SBOX[b] for b in temp]
            temp[0] ^= rcon
            rcon = _xtime(rcon)
        elif nk > 6 and i % nk == 4:
            temp = [_SBOX[b] for b in temp]
        words.append([words[i - nk][j] ^ temp[j] for j in range(4)])
    return [sum(words[4 * r:4 * r + 4], []) for r in range(nr + 1)]


class _AES:
    def __init__(self, key: bytes):
        if len(key) not in (16, 24, 32):
            raise ValueError('AES 密钥长度非法')
        self._rounds = len(key) // 4 + 6
        self._keys = _expand_key(key)

    def encrypt_block(self, block: bytes) -> bytes:
        state = list(block)
        state = [state[i] ^ self._keys[0][i] for i in range(16)]
        for r in range(1, self._rounds):
            state = [_SBOX[b] for b in state]
            state = _shift_rows(state)
            state = _mix_columns(state)
            state = [state[i] ^ self._keys[r][i] for i in range(16)]
        state = [_SBOX[b] for b in state]
        state = _shift_rows(state)
        return bytes(state[i] ^ self._keys[self._rounds][i] for i in range(16))


_GCM_R = 0xe1 << 120


def _gf_mul(x: int, y: int) -> int:
    z = 0
    v = y
    for i in range(128):
        if (x >> (127 - i)) & 1:
            z ^= v
        if v & 1:
            v = (v >> 1) ^ _GCM_R
        else:
            v >>= 1
    return z


def _ghash(h: int, aad: bytes, ciphertext: bytes) -> int:
    def blocks(data: bytes):
        padded = data + b'\x00' * ((-len(data)) % 16)
        for i in range(0, len(padded), 16):
            yield padded[i:i + 16]

    y = 0
    for block in blocks(aad):
        y = _gf_mul(y ^ int.from_bytes(block, 'big'), h)
    for block in blocks(ciphertext):
        y = _gf_mul(y ^ int.from_bytes(block, 'big'), h)
    length = struct.pack('>QQ', len(aad) * 8, len(ciphertext) * 8)
    return _gf_mul(y ^ int.from_bytes(length, 'big'), h)


def _inc32(counter: bytes) -> bytes:
    value = (int.from_bytes(counter[12:], 'big') + 1) & 0xffffffff
    return counter[:12] + value.to_bytes(4, 'big')


class AESGCM:
    def __init__(self, key: bytes):
        self._aes = _AES(key)
        self._h = int.from_bytes(self._aes.encrypt_block(b'\x00' * 16), 'big')

    def _crypt(self, nonce: bytes, data: bytes) -> bytes:
        counter = _inc32(nonce + b'\x00\x00\x00\x01')
        out = bytearray()
        for i in range(0, len(data), 16):
            stream = self._aes.encrypt_block(counter)
            chunk = data[i:i + 16]
            out.extend(a ^ b for a, b in zip(chunk, stream))
            counter = _inc32(counter)
        return bytes(out)

    def encrypt(self, nonce: bytes, data: bytes, aad: bytes) -> bytes:
        if len(nonce) != 12:
            raise ValueError('GCM nonce 必须是 12 字节')
        ciphertext = self._crypt(nonce, data)
        tag = self._aes.encrypt_block(nonce + b'\x00\x00\x00\x01')
        tag_int = int.from_bytes(tag, 'big') ^ _ghash(self._h, aad or b'', ciphertext)
        return ciphertext + tag_int.to_bytes(16, 'big')

    def decrypt(self, nonce: bytes, data: bytes, aad: bytes) -> bytes:
        if len(nonce) != 12:
            raise ValueError('GCM nonce 必须是 12 字节')
        if len(data) < 16:
            raise ValueError('GCM 密文过短')
        ciphertext, tag = data[:-16], data[-16:]
        expected = self._aes.encrypt_block(nonce + b'\x00\x00\x00\x01')
        expected_int = int.from_bytes(expected, 'big') ^ _ghash(
            self._h, aad or b'', ciphertext)
        if not hmac.compare_digest(tag, expected_int.to_bytes(16, 'big')):
            raise ValueError('GCM 认证失败')
        return self._crypt(nonce, ciphertext)
