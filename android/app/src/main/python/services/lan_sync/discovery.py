"""局域网自动发现（UDP 广播）。

同一局域网内，开启了同步的设备会周期性广播自己的设备 ID、名称与同步端口；
收到广播后互相记录，设置页即可直接点选配对，不需要手动输入 IP。

不依赖 mDNS 库：部分电视/车机系统 mDNS 不完整，UDP 广播在家庭网段更稳。
广播无法跨网段时仍保留手动输入 ``IP:端口`` 的入口。
"""

import asyncio
import json
import logging
import socket
import threading
import time

from .crypto import PROTOCOL_VERSION

logger = logging.getLogger('lan_sync')

DISCOVERY_TAG = 'guangyu-sync'
DISCOVERY_VERSION = 1
DEFAULT_DISCOVERY_PORT = 8788
DEFAULT_INTERVAL = 5.0
STALE_AFTER = 90.0


class _DiscoveryProtocol(asyncio.DatagramProtocol):
    def __init__(self, service):
        self._service = service

    def datagram_received(self, data, addr):
        self._service._handle_datagram(data, addr)

    def error_received(self, exc):
        logger.debug('自动发现 UDP 错误: %s', exc)


class DiscoveryService:
    def __init__(self, identity, listen_port: int = DEFAULT_DISCOVERY_PORT,
                 targets=None, interval: float = DEFAULT_INTERVAL,
                 stale_after: float = STALE_AFTER):
        self._identity = identity
        self._listen_port = int(listen_port)
        # targets 为 [(host, port)]；默认向全网段广播监听端口
        self._targets = list(targets) if targets else None
        self._interval = max(0.2, float(interval))
        self._stale_after = max(1.0, float(stale_after))
        self._sync_port = 0
        self._transport = None
        self._task = None
        self._devices = {}
        self._lock = threading.RLock()

    # ------------------------------------------------------------- lifecycle
    async def start(self, sync_port: int) -> int:
        self._sync_port = int(sync_port)
        loop = asyncio.get_running_loop()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(('0.0.0.0', self._listen_port))
        sock.setblocking(False)
        self._transport, _protocol = await loop.create_datagram_endpoint(
            lambda: _DiscoveryProtocol(self), sock=sock)
        self._task = loop.create_task(self._run())
        logger.info('局域网自动发现已启动: UDP %s，同步端口 %s',
                    self._listen_port, self._sync_port)
        return self._listen_port

    async def stop(self):
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001
                pass
        if self._transport is not None:
            try:
                self._transport.close()
            except Exception:  # noqa: BLE001
                pass
            self._transport = None

    # ---------------------------------------------------------------- devices
    def devices(self):
        """返回当前发现的其它设备（已剔除过期与自身）。"""
        now = time.monotonic()
        with self._lock:
            expired = [device_id for device_id, entry in self._devices.items()
                       if now - entry['seen'] > self._stale_after]
            for device_id in expired:
                self._devices.pop(device_id, None)
            return [dict(entry['data']) for entry in self._devices.values()]

    # --------------------------------------------------------------- announce
    async def _run(self):
        self._announce()
        while True:
            await asyncio.sleep(self._interval)
            self._announce()

    def _announce(self):
        transport = self._transport
        if transport is None:
            return
        payload = {
            'app': DISCOVERY_TAG,
            'v': DISCOVERY_VERSION,
            'type': 'announce',
            'device_id': self._identity.device_id,
            'name': self._identity.name,
            'protocol': PROTOCOL_VERSION,
            'port': self._sync_port,
        }
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        for host, port in self._targets or [('255.255.255.255', self._listen_port)]:
            try:
                transport.sendto(data, (host, int(port)))
            except OSError as exc:
                logger.debug('自动发现广播失败 %s:%s: %s', host, port, exc)

    # ------------------------------------------------------------- receiving
    def _handle_datagram(self, data, addr):
        try:
            payload = json.loads(data.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            return
        if not isinstance(payload, dict) or payload.get('app') != DISCOVERY_TAG:
            return
        if payload.get('v') != DISCOVERY_VERSION:
            return
        device_id = str(payload.get('device_id') or '')
        if not device_id or device_id == self._identity.device_id:
            return
        try:
            sync_port = int(payload.get('port') or 0)
        except (TypeError, ValueError):
            sync_port = 0
        if not (0 < sync_port <= 65535):
            return

        host = str(addr[0] or '')
        if not host:
            return
        data = {
            'device_id': device_id,
            'name': str(payload.get('name') or ''),
            'protocol': payload.get('protocol'),
            'host': host,
            'port': sync_port,
            'last_seen': time.strftime('%Y-%m-%dT%H:%M:%S'),
        }
        with self._lock:
            self._devices[device_id] = {'seen': time.monotonic(), 'data': data}

        # 收到广播后回一条单播 offer：部分路由器/终端会丢弃广播回环，
        # 单播能让双方都尽快看到对方；offer 不再触发回应，避免来回刷包。
        if payload.get('type') == 'announce' and self._transport is not None:
            reply = {
                'app': DISCOVERY_TAG,
                'v': DISCOVERY_VERSION,
                'type': 'offer',
                'device_id': self._identity.device_id,
                'name': self._identity.name,
                'protocol': PROTOCOL_VERSION,
                'port': self._sync_port,
            }
            try:
                self._transport.sendto(
                    json.dumps(reply, ensure_ascii=False).encode('utf-8'), addr)
            except OSError as exc:
                logger.debug('自动发现单播回应失败 %s: %s', host, exc)
