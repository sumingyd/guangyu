"""同步服务的 HTTP 接口（独立端口，默认 8787）。

路由（全部在 ``/sync/v1`` 下）：
- GET  ``/hello``     未配对时探测设备信息（明文，只有设备名/公钥/端口）
- POST ``/pair``      提交配对请求，由本机用户点「允许」后返回加密确认
- POST ``/state``     已配对设备查询同步摘要（加密）
- POST ``/snapshot``  交换全量收藏记录并返回合并结果（加密）

除 ``/hello`` 与 ``/pair`` 外，请求必须携带
``X-Sync-Device`` / ``X-Sync-Timestamp`` / ``X-Sync-Nonce`` 三个头，
body 是 AES-GCM 密文；解密失败、时间戳过期或 nonce 重复一律 401。
"""

import asyncio
import logging
import secrets
from datetime import datetime

from aiohttp import web

from . import crypto
from .crypto import PROTOCOL_VERSION, SyncCryptoError

logger = logging.getLogger('lan_sync')


def _now_text() -> str:
    return datetime.now().isoformat(timespec='seconds')


def _error(status: int, code: str):
    return web.json_response({'ok': False, 'error': code}, status=status)


class SyncServer:
    MAX_PORT_SHIFT = 10

    def __init__(self, engine, identity, peers, pair_confirm=None,
                 host: str = '0.0.0.0', protocol: int = PROTOCOL_VERSION,
                 on_applied=None):
        self.engine = engine
        self.identity = identity
        self.peers = peers
        self.pair_confirm = pair_confirm
        self.on_applied = on_applied
        self.host = host
        self.protocol = protocol
        self.port = 0
        self._runner = None
        self._site = None
        self._replay = crypto.ReplayGuard()
        self._pair_lock = asyncio.Lock()

    # ------------------------------------------------------------- lifecycle
    async def start(self, port: int) -> int:
        app = web.Application(client_max_size=4 * 1024 * 1024)
        app.router.add_get('/sync/v1/hello', self._hello)
        app.router.add_post('/sync/v1/pair', self._pair)
        app.router.add_post('/sync/v1/state', self._state)
        app.router.add_post('/sync/v1/snapshot', self._snapshot)
        self._runner = web.AppRunner(app)
        await self._runner.setup()

        requested = int(port or 0)
        candidates = [0] if requested == 0 else list(
            range(requested, requested + self.MAX_PORT_SHIFT + 1))
        last_error = None
        for candidate in candidates:
            if candidate > 65535:
                break
            site = web.TCPSite(self._runner, self.host, candidate)
            try:
                await site.start()
            except OSError as exc:
                last_error = exc
                logger.warning('同步端口 %s 绑定失败，尝试下一个端口: %s', candidate, exc)
                continue
            self._site = site
            self.port = self._bound_port(candidate)
            return self.port

        await self._runner.cleanup()
        self._runner = None
        raise last_error or OSError('同步端口绑定失败')

    def _bound_port(self, fallback: int) -> int:
        server = getattr(self._site, '_server', None)
        sockets = getattr(server, 'sockets', None)
        if sockets:
            return int(sockets[0].getsockname()[1])
        return fallback

    async def stop(self):
        self._site = None
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    # ---------------------------------------------------------------- routes
    async def _hello(self, request):
        return web.json_response({
            'ok': True,
            'protocol': self.protocol,
            'device_id': self.identity.device_id,
            'name': self.identity.name,
            'public_key': self.identity.public_key,
            'port': self.port,
        })

    async def _pair(self, request):
        if self._pair_lock.locked():
            # 已有配对正在等待用户确认，避免同时弹出多个确认框
            return _error(409, 'busy')
        async with self._pair_lock:
            return await self._pair_locked(request)

    async def _pair_locked(self, request):
        try:
            data = await request.json()
        except Exception:  # noqa: BLE001
            return _error(400, 'bad_json')
        if not isinstance(data, dict):
            return _error(400, 'bad_json')
        if data.get('protocol') != self.protocol:
            return _error(409, 'protocol_mismatch')

        device_id = str(data.get('device_id') or '')
        public_key = str(data.get('public_key') or '')
        if not device_id or device_id == self.identity.device_id:
            return _error(400, 'bad_device')
        try:
            salt = crypto.b64d(data.get('salt') or '')
            crypto.public_from_b64(public_key)
        except SyncCryptoError:
            return _error(400, 'bad_key')
        if len(salt) < 8:
            return _error(400, 'bad_salt')

        expected = crypto.compute_sas(
            salt, self.identity.device_id, device_id,
            self.identity.public_key, public_key)
        if not secrets.compare_digest(expected, str(data.get('sas') or '')):
            return _error(400, 'sas_mismatch')

        existing = self.peers.get(device_id)
        is_rekey = bool(existing and existing.get('public_key') != public_key)
        if existing is None or is_rekey:
            approved = await self._ask_user({
                'device_id': device_id,
                'name': str(data.get('name') or ''),
                'address': request.remote or '',
            }, expected)
            if not approved:
                return _error(403, 'rejected')

        try:
            declared_port = int(data.get('port') or 0)
        except (TypeError, ValueError):
            declared_port = 0
        if not (0 <= declared_port <= 65535):
            declared_port = 0

        key = crypto.derive_peer_key(
            self.identity.private_raw, public_key, salt,
            self.identity.device_id, device_id)
        self.peers.upsert({
            'device_id': device_id,
            'name': str(data.get('name') or ''),
            'public_key': public_key,
            'key': crypto.b64e(key),
            'host': request.remote or '',
            'port': declared_port,
            'paired_at': _now_text(),
            'last_sync': '',
            'last_error': '',
        })
        logger.info('局域网同步配对成功: %s (%s)', device_id[:8], request.remote)

        payload = {
            'ok': True,
            'protocol': self.protocol,
            'device_id': self.identity.device_id,
            'name': self.identity.name,
            'port': self.port,
        }
        envelope = crypto.seal(
            key, payload, crypto.pair_response_aad(self.identity.device_id, device_id))
        return web.json_response(envelope)

    async def _ask_user(self, info: dict, sas: str) -> bool:
        handler = self.pair_confirm
        if handler is None:
            # 无 UI 环境/未注册确认入口时默认拒绝，避免静默接受陌生设备
            return False
        loop = asyncio.get_running_loop()
        try:
            return bool(await loop.run_in_executor(None, handler, info, sas))
        except Exception as exc:  # noqa: BLE001
            logger.warning('配对确认处理失败: %s', exc)
            return False

    async def _state(self, request):
        auth = await self._authenticate(request)
        if isinstance(auth, web.Response):
            return auth
        peer, key, aad, _payload = auth
        data = {
            'ok': True,
            'protocol': self.protocol,
            'device_id': self.identity.device_id,
            'name': self.identity.name,
            'records': len(self.engine.snapshot()),
        }
        return web.json_response(crypto.seal(key, data, crypto.response_aad(aad)))

    async def _snapshot(self, request):
        auth = await self._authenticate(request)
        if isinstance(auth, web.Response):
            return auth
        peer, key, aad, payload = auth
        records = payload.get('records') if isinstance(payload, dict) else None
        if not isinstance(records, list):
            return _error(400, 'bad_records')

        try:
            # 先把本机尚未记录的收藏/订阅源变化补进同步记录，再合并对端
            self.engine.capture_local()
            applied = self.engine.merge(records)
            if applied:
                self.engine.apply()
                handler = self.on_applied
                if handler is not None:
                    try:
                        handler()
                    except Exception:  # noqa: BLE001 - 回调失败不影响同步结果
                        logger.warning('同步写回后通知本地界面失败', exc_info=True)
        except Exception:  # noqa: BLE001
            logger.exception('合并局域网同步记录失败')
            return _error(500, 'merge_failed')

        self.peers.update_status(peer.get('device_id'), last_sync=_now_text(), last_error='')
        response = {
            'ok': True,
            'applied': applied,
            'records': self.engine.snapshot(),
        }
        return web.json_response(crypto.seal(key, response, crypto.response_aad(aad)))

    # ------------------------------------------------------------------ auth
    async def _authenticate(self, request):
        device_id = request.headers.get('X-Sync-Device', '')
        timestamp = request.headers.get('X-Sync-Timestamp', '')
        nonce = request.headers.get('X-Sync-Nonce', '')
        peer = self.peers.get(device_id)
        if peer is None:
            return _error(401, 'not_paired')
        if not self._replay.check(device_id, timestamp, nonce):
            return _error(401, 'stale_or_replayed')
        try:
            key = crypto.b64d(peer.get('key') or '')
        except SyncCryptoError:
            return _error(401, 'bad_peer_key')
        try:
            envelope = await request.json()
        except Exception:  # noqa: BLE001
            return _error(400, 'bad_json')
        aad = crypto.request_aad(
            request.method, request.path, device_id, timestamp, nonce)
        try:
            payload = crypto.open_sealed(key, envelope, aad)
        except SyncCryptoError:
            return _error(401, 'decrypt_failed')
        return peer, key, aad, payload
