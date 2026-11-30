"""同步客户端：向已配对设备发起配对与收藏同步。

刻意不使用系统代理（``trust_env=False``），否则局域网地址可能被
HTTP_PROXY 劫持到外网。
"""

import asyncio
import os
import time

import aiohttp

from . import crypto
from .crypto import PROTOCOL_VERSION, SyncCryptoError

DEFAULT_SYNC_PORT = 8787


class SyncError(Exception):
    """同步失败（网络不可达、配对被拒、协议不一致等）。"""


def parse_peer_address(text: str, default_port: int = DEFAULT_SYNC_PORT):
    """解析用户输入的 ``IP`` 或 ``IP:端口``，返回 (host, port)。"""
    raw = str(text or '').strip()
    if not raw:
        raise SyncError('请输入对方设备的 IP 地址')
    if '://' in raw:
        raw = raw.split('://', 1)[1]
    raw = raw.split('/', 1)[0].strip()

    port = int(default_port or DEFAULT_SYNC_PORT)
    host = raw
    if raw.startswith('['):
        # [IPv6]:port
        end = raw.find(']')
        if end < 0:
            raise SyncError('IPv6 地址格式不正确')
        host = raw[1:end]
        rest = raw[end + 1:]
        if rest.startswith(':'):
            port = _parse_port(rest[1:])
    elif raw.count(':') == 1:
        host, port_text = raw.split(':', 1)
        port = _parse_port(port_text)
    # 裸 IPv6（多个冒号）不拆分端口，使用默认端口
    host = host.strip()
    if not host:
        raise SyncError('请输入对方设备的 IP 地址')
    return host, port


def _parse_port(text: str) -> int:
    try:
        port = int(str(text).strip())
    except (TypeError, ValueError):
        raise SyncError('端口必须是数字')
    if not (1 <= port <= 65535):
        raise SyncError('端口超出范围')
    return port


def _url(host: str, port: int, path: str) -> str:
    host = str(host or '').strip()
    if ':' in host and not host.startswith('['):
        host = f'[{host}]'
    return f'http://{host}:{int(port)}{path}'


class SyncClient:
    def __init__(self, identity, peers, timeout: float = 10.0,
                 protocol: int = PROTOCOL_VERSION):
        self.identity = identity
        self.peers = peers
        self.timeout = float(timeout)
        self.protocol = protocol

    def _session(self, total: float = None):
        return aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=total or self.timeout),
            trust_env=False,
        )

    async def hello(self, host: str, port: int) -> dict:
        url = _url(host, port, '/sync/v1/hello')
        try:
            async with self._session() as session:
                async with session.get(url) as response:
                    if response.status != 200:
                        raise SyncError(f'对方设备没有开启同步服务（HTTP {response.status}）')
                    data = await response.json(content_type=None)
        except SyncError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            raise SyncError(f'无法连接对方设备：{exc}') from exc
        if not isinstance(data, dict) or not data.get('device_id'):
            raise SyncError('对方设备返回的数据不完整')
        return data

    async def pair(self, host: str, port: int, on_waiting=None, my_port: int = 0) -> dict:
        hello = await self.hello(host, port)
        if hello.get('protocol') != self.protocol:
            raise SyncError('两端协议版本不一致，请先升级到同一版本')
        peer_id = str(hello.get('device_id') or '')
        if peer_id == self.identity.device_id:
            raise SyncError('不能与本机自身配对')

        salt = os.urandom(16)
        sas = crypto.compute_sas(
            salt, self.identity.device_id, peer_id,
            self.identity.public_key, str(hello.get('public_key') or ''))
        if on_waiting is not None:
            on_waiting(hello, sas)

        payload = {
            'protocol': self.protocol,
            'device_id': self.identity.device_id,
            'name': self.identity.name,
            'public_key': self.identity.public_key,
            'port': int(my_port or 0),
            'salt': crypto.b64e(salt),
            'sas': sas,
        }
        url = _url(host, port, '/sync/v1/pair')
        try:
            # 对方需要人工点「允许」，用更长的超时
            async with self._session(total=max(self.timeout, 130.0)) as session:
                async with session.post(url, json=payload) as response:
                    if response.status == 403:
                        raise SyncError('对方拒绝了配对请求')
                    if response.status == 409:
                        raise SyncError('对方正在处理其他配对请求，请稍后再试')
                    if response.status != 200:
                        raise SyncError(f'配对失败（HTTP {response.status}）')
                    envelope = await response.json(content_type=None)
        except SyncError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            raise SyncError(f'配对请求发送失败：{exc}') from exc

        shared_key = crypto.derive_peer_key(
            self.identity.private_raw, str(hello.get('public_key') or ''), salt,
            self.identity.device_id, peer_id)
        try:
            data = crypto.open_sealed(
                shared_key, envelope,
                crypto.pair_response_aad(self.identity.device_id, peer_id))
        except SyncCryptoError as exc:
            raise SyncError(f'配对确认校验失败：{exc}') from exc
        if not isinstance(data, dict) or data.get('device_id') != peer_id:
            raise SyncError('配对确认返回的设备信息不匹配')

        actual_port = int(data.get('port') or hello.get('port') or port)
        peer = {
            'device_id': peer_id,
            'name': str(data.get('name') or hello.get('name') or ''),
            'public_key': str(hello.get('public_key') or ''),
            'key': crypto.b64e(shared_key),
            'host': host,
            'port': actual_port,
            'paired_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
            'last_sync': '',
            'last_error': '',
        }
        return self.peers.upsert(peer)

    async def sync(self, peer: dict, records) -> dict:
        host = str(peer.get('host') or '').strip()
        port = int(peer.get('port') or 0)
        if not host or not port:
            raise SyncError('配对信息缺少地址，请重新配对')
        try:
            key = crypto.b64d(peer.get('key') or '')
        except SyncCryptoError as exc:
            raise SyncError('配对密钥已损坏，请重新配对') from exc

        device_id = self.identity.device_id
        timestamp = str(int(time.time()))
        nonce = os.urandom(12).hex()
        aad = crypto.request_aad(
            'POST', '/sync/v1/snapshot', device_id, timestamp, nonce)
        envelope = crypto.seal(key, {'protocol': self.protocol, 'records': records}, aad)
        headers = {
            'X-Sync-Device': device_id,
            'X-Sync-Timestamp': timestamp,
            'X-Sync-Nonce': nonce,
        }
        url = _url(host, port, '/sync/v1/snapshot')
        try:
            async with self._session() as session:
                async with session.post(url, json=envelope, headers=headers) as response:
                    if response.status == 401:
                        raise SyncError('对方未保存本机配对记录或配对已失效，请重新配对')
                    if response.status != 200:
                        raise SyncError(f'同步失败（HTTP {response.status}）')
                    body = await response.json(content_type=None)
        except SyncError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            raise SyncError(f'与对方设备通信失败：{exc}') from exc

        try:
            data = crypto.open_sealed(key, body, crypto.response_aad(aad))
        except SyncCryptoError as exc:
            raise SyncError(f'同步响应校验失败：{exc}') from exc
        if not isinstance(data, dict) or not isinstance(data.get('records'), list):
            raise SyncError('同步响应缺少记录')
        return data
