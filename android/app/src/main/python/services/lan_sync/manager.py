"""同步管理器：后台 aiohttp 事件循环、同步服务生命周期与同步节奏。

一个实例对应一台设备：
- 开启后在本机监听同步端口（默认 8787），并周期性向所有已配对设备推送/拉取收藏；
- 本地收藏被修改时（FavoritesService 变更回调）立即触发一轮同步；
- 同步全部在后台线程的事件循环里完成，UI 只读取 :meth:`status` 快照。
"""

import asyncio
import logging
import os
import threading
import time

from utils.app_paths import get_config_dir, get_data_dir

from .client import DEFAULT_SYNC_PORT, SyncClient, SyncError
from .discovery import DEFAULT_DISCOVERY_PORT, DiscoveryService
from .engine import SyncEngine
from .hlc import HLC
from .identity import DeviceIdentity
from .peers import PeerStore
from .server import SyncServer
from .store import SyncStore

logger = logging.getLogger('lan_sync')


def _now_text() -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%S')


class SyncManager:
    def __init__(self, favorites_service, config_dir: str = None, data_dir: str = None,
                 port: int = DEFAULT_SYNC_PORT,
                 device_name: str = '', sync_interval: float = 20.0,
                 pair_confirm=None, config_manager=None, on_sources_applied=None,
                 discovery_port=DEFAULT_DISCOVERY_PORT, discovery_targets=None,
                 discovery_interval: float = 5.0):
        self._favorites = favorites_service
        # 传入 ConfigManager 才会同步订阅源；只同步收藏时保持 None 即可
        self._config_manager = config_manager
        self.on_sources_applied = on_sources_applied
        self._config_dir = config_dir or get_config_dir()
        self._data_dir = data_dir or get_data_dir()
        self._port = DEFAULT_SYNC_PORT if port is None else int(port)
        self._device_name = (device_name or '').strip()
        self._sync_interval = max(1.0, float(sync_interval))
        # None 表示关闭自动发现（仅手动 IP 配对）
        self._discovery_port = None if discovery_port is None else int(discovery_port)
        self._discovery_targets = discovery_targets
        self._discovery_interval = float(discovery_interval)
        self.pair_confirm = pair_confirm

        self._lock = threading.RLock()
        self._thread = None
        self._loop = None
        self._task = None
        self._wake = None
        self._server = None
        self._client = None
        self._store = None
        self._engine = None
        self._peers = None
        self._identity = None
        self._discovery = None
        self._applying = False
        self._started = threading.Event()
        self._start_error = ''

        self._status = {
            'running': False,
            'port': 0,
            'device_id': '',
            'device_name': '',
            'peers': 0,
            'discovered': 0,
            'syncing': False,
            'last_sync': '',
            'last_error': '',
            'last_applied': 0,
        }

    # ------------------------------------------------------------- lifecycle
    def start(self, port: int = None) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive() and self.is_running():
                return True
            requested = self._port if port is None else int(port)
            self._port = requested
            self._start_error = ''
            self._started.clear()
            self._thread = threading.Thread(
                target=self._thread_main, args=(requested,),
                name='LanSync', daemon=True)
            self._thread.start()
        if not self._started.wait(10):
            self._start_error = '同步服务启动超时'
            return False
        return self.is_running()

    def stop(self):
        with self._lock:
            thread = self._thread
            loop = self._loop
        if thread is None:
            return
        if loop is not None and loop.is_running():
            try:
                future = asyncio.run_coroutine_threadsafe(self._async_stop(), loop)
                future.result(8)
            except Exception as exc:  # noqa: BLE001
                logger.warning('停止局域网同步服务时出错: %s', exc)
        # 必须等 _async_stop 返回后再停 loop，否则 future 永远拿不到结果
        if loop is not None and loop.is_running():
            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass
        thread.join(8)
        with self._lock:
            self._thread = None
            self._loop = None
        self._status.update({'running': False, 'port': 0, 'syncing': False})

    def configure(self, enabled: bool = True, port: int = None, device_name: str = None) -> bool:
        """应用设置页的新配置；端口或设备名变化时重启同步服务。"""
        if not enabled:
            self.stop()
            return False
        new_port = self._port if port is None else int(port)
        new_name = (device_name or '').strip()
        if self.is_running() and new_port == self._port and new_name == self._device_name:
            return True
        if self.is_running():
            self.stop()
        self._port = new_port
        self._device_name = new_name
        return self.start()

    def is_running(self) -> bool:
        return bool(self._status.get('running'))

    @property
    def start_error(self) -> str:
        return self._start_error

    # --------------------------------------------------------------- thread
    def _thread_main(self, port: int):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._async_start(port))
        except Exception as exc:  # noqa: BLE001
            self._start_error = str(exc) or exc.__class__.__name__
            logger.error('局域网同步服务启动失败: %s', exc)
            self._started.set()
            try:
                loop.close()
            except Exception:  # noqa: BLE001
                pass
            return
        self._started.set()
        try:
            loop.run_forever()
        finally:
            try:
                loop.close()
            except Exception:  # noqa: BLE001
                pass
            self._status.update({'running': False, 'port': 0, 'syncing': False})

    async def _async_start(self, port: int):
        os.makedirs(self._config_dir, exist_ok=True)
        os.makedirs(self._data_dir, exist_ok=True)

        identity_path = os.path.join(self._config_dir, 'sync_identity.json')
        self._identity = DeviceIdentity.load_or_create(identity_path, self._device_name)
        if self._device_name and self._identity.name != self._device_name:
            self._identity.name = self._device_name
            self._identity.save(identity_path)

        self._peers = PeerStore(os.path.join(self._config_dir, 'sync_peers.json'))
        self._store = SyncStore(os.path.join(self._data_dir, 'sync.db'))
        self._hlc = HLC(self._identity.device_id, self._store.get_meta('hlc', '') or '')
        self._engine = SyncEngine(
            self._store, self._hlc, favorites_service=self._favorites,
            config_manager=self._config_manager)
        self._wake = asyncio.Queue()
        self._client = SyncClient(self._identity, self._peers)
        self._server = SyncServer(
            self._engine, self._identity, self._peers,
            pair_confirm=self._handle_pair_confirm,
            on_applied=self._handle_applied)
        actual_port = await self._server.start(port)

        # 自动发现失败（端口被占用等）不影响手动 IP 配对与同步本身
        if self._discovery_port is not None:
            discovery = DiscoveryService(
                self._identity, listen_port=self._discovery_port,
                targets=self._discovery_targets, interval=self._discovery_interval)
            try:
                await discovery.start(actual_port)
                self._discovery = discovery
            except OSError as exc:
                logger.warning('局域网自动发现启动失败（不影响手动配对）: %s', exc)
                self._discovery = None

        # 启动时先补齐本机收藏记录，再把历史记录写回收藏，保证上次退出前的进度生效
        self._engine.capture_local()
        self._store.set_meta('hlc', self._hlc.last_hlc())
        self._apply_merged()
        self._favorites.set_change_listener(self._on_local_change)

        self._status.update({
            'running': True,
            'port': actual_port,
            'device_id': self._identity.device_id,
            'device_name': self._identity.name,
            'peers': len(self._peers.all()),
        })
        self._task = asyncio.create_task(self._sync_loop())
        logger.info('局域网同步服务已启动: 端口 %s，设备 %s', actual_port, self._identity.name)

    async def _async_stop(self):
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
        if self._server is not None:
            try:
                await self._server.stop()
            except Exception as exc:  # noqa: BLE001
                logger.warning('关闭同步端口失败: %s', exc)
            self._server = None
        if self._discovery is not None:
            try:
                await self._discovery.stop()
            except Exception as exc:  # noqa: BLE001
                logger.warning('关闭自动发现失败: %s', exc)
            self._discovery = None
        if self._store is not None:
            try:
                if self._hlc is not None:
                    self._store.set_meta('hlc', self._hlc.last_hlc())
            except Exception:  # noqa: BLE001
                pass
            self._store.close()
            self._store = None

    # ------------------------------------------------------------------ sync
    async def _sync_loop(self):
        await self._safe_sync_round()
        while True:
            try:
                await asyncio.wait_for(self._wake.get(), timeout=self._sync_interval)
            except asyncio.TimeoutError:
                pass
            else:
                # 合并排队中的重复请求，只跑一轮；之后到达的请求留在队列里，
                # 下一轮会立即取到，不会像 Event.clear() 那样把唤醒丢掉。
                while not self._wake.empty():
                    try:
                        self._wake.get_nowait()
                    except asyncio.QueueEmpty:
                        break
            await self._safe_sync_round()

    async def _safe_sync_round(self):
        try:
            await self._sync_round()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception('局域网同步轮次异常')

    async def _sync_round(self):
        peers = self._peers.all() if self._peers is not None else []
        if self._engine is None or not peers:
            return {'peers': 0, 'applied': 0}

        self._status['syncing'] = True
        applied_total = 0
        errors = {}
        failed = set()
        try:
            self._engine.capture_local()
            self._store.set_meta('hlc', self._hlc.last_hlc())
            snapshot = self._engine.snapshot()
            for peer in peers:
                try:
                    data = await self._client.sync(peer, snapshot)
                except SyncError as exc:
                    failed.add(peer.get('device_id'))
                    errors[peer.get('device_id')] = str(exc)
                    continue
                except Exception as exc:  # noqa: BLE001
                    failed.add(peer.get('device_id'))
                    errors[peer.get('device_id')] = str(exc)
                    continue
                applied_total += self._engine.merge(data.get('records') or [])
                if applied_total:
                    self._apply_merged()

            now = _now_text()
            for peer in peers:
                device_id = peer.get('device_id')
                if device_id in failed:
                    self._peers.update_status(device_id, last_error=errors.get(device_id, ''))
                else:
                    self._peers.update_status(device_id, last_sync=now, last_error='')
            self._store.set_meta('hlc', self._hlc.last_hlc())
            self._status.update({
                'last_sync': now,
                'last_error': '；'.join(errors.values())[:300],
                'last_applied': applied_total,
                'peers': len(peers),
            })
        finally:
            self._status['syncing'] = False
        return {'peers': len(peers), 'applied': applied_total}

    def _apply_merged(self):
        if self._engine is None:
            return
        self._applying = True
        try:
            changed = self._engine.apply()
            if changed:
                logger.debug('局域网同步写回 %s 条本地记录', changed)
        finally:
            self._applying = False
        self._handle_applied()

    def _handle_applied(self):
        """本机已把远端改动写回订阅源时通知 UI 重载频道列表。"""
        if not getattr(self._engine, 'sources_changed', 0):
            return
        handler = self.on_sources_applied
        if handler is None:
            return
        try:
            handler()
        except Exception as exc:  # noqa: BLE001 - 通知失败不影响同步本身
            logger.warning('通知订阅源变更失败: %s', exc)

    def _on_local_change(self):
        if self._applying:
            return
        self._wake_threadsafe()

    def _wake_threadsafe(self):
        loop = self._loop
        wake = self._wake
        if loop is None or wake is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(wake.put_nowait, True)
        except RuntimeError:
            pass

    # ------------------------------------------------------------------ pair
    async def _pair_async(self, host: str, port: int, on_waiting):
        if self._client is None or self._server is None:
            raise SyncError('同步服务未启动')
        peer = await self._client.pair(
            host, port, on_waiting=on_waiting, my_port=self._server.port)
        self._status['peers'] = len(self._peers.all())
        logger.info('已配对设备: %s (%s:%s)', peer.get('name'), host, peer.get('port'))
        self._wake_threadsafe()
        return peer

    def pair_async(self, host: str, port: int = None, on_waiting=None):
        """异步配对，返回 concurrent.futures.Future（UI 轮询使用）。"""
        if not self.is_running() or self._loop is None:
            raise SyncError('请先开启局域网同步服务')
        target_port = int(port or DEFAULT_SYNC_PORT)
        return asyncio.run_coroutine_threadsafe(
            self._pair_async(host, target_port, on_waiting), self._loop)

    def pair(self, host: str, port: int = None, on_waiting=None, timeout: float = 120.0):
        return self.pair_async(host, port, on_waiting).result(timeout + 5)

    def _handle_pair_confirm(self, info: dict, sas: str) -> bool:
        handler = self.pair_confirm
        if handler is None:
            return False
        try:
            return bool(handler(info, sas))
        except Exception as exc:  # noqa: BLE001
            logger.warning('配对确认回调异常: %s', exc)
            return False

    # --------------------------------------------------------------- helpers
    def request_sync(self):
        """请求立即同步一次（不阻塞调用方）。"""
        self._wake_threadsafe()

    def sync_all(self, timeout: float = 30.0):
        """阻塞执行一轮同步，返回 {'peers': n, 'applied': n}（测试/诊断用）。"""
        if not self.is_running() or self._loop is None:
            raise SyncError('请先开启局域网同步服务')
        future = asyncio.run_coroutine_threadsafe(self._sync_round(), self._loop)
        return future.result(timeout)

    def list_peers(self):
        return self._peers.all() if self._peers is not None else []

    def list_discovered(self):
        """当前在同一局域网内发现、尚未（或已经）配对的设备。"""
        return self._discovery.devices() if self._discovery is not None else []

    def list_conflicts(self, limit: int = 20):
        """合并对端记录时发生的字段冲突（新的在前），供界面展示。"""
        return self._store.conflicts(limit) if self._store is not None else []

    def clear_conflicts(self):
        if self._store is not None:
            self._store.clear_conflicts()

    def remove_peer(self, device_id: str) -> bool:
        if self._peers is None:
            return False
        removed = self._peers.remove(device_id)
        if removed:
            self._status['peers'] = len(self._peers.all())
        return removed

    def status(self) -> dict:
        with self._lock:
            data = dict(self._status)
        if self._peers is not None:
            data['peers'] = len(self._peers.all())
        if self._discovery is not None:
            data['discovered'] = len(self._discovery.devices())
        if self._store is not None:
            data['conflicts'] = self._store.count_conflicts()
        return data
