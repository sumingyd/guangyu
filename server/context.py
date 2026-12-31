from core.version import APP_USER_AGENT
import os
import json
import time
import threading
import logging
from typing import Optional, List, Dict

from core.config_manager import ConfigManager
from core.local_sources import (
    DEFAULT_LOCAL_SOURCE_ID,
    count_channels_by_local_source,
    normalize_local_channel_sources,
    partition_local_channels,
    new_local_source,
)
from core.subscription_manager import normalize_epg_url
from services.stream_protocols import is_validatable_stream_url
from services.m3u_parser import load_m3u_from_url_data, parse_m3u_content, extract_tvg_url_from_header
from services.channel_dedup_service import normalize_stream_url
from services.probe_contract import channel_patch
from utils.general_utils import redact_url

logger = logging.getLogger('server.context')


def merge_scanned_channels(existing: List[Dict], found: List[Dict],
                           append: bool, scan_group: str = '扫描结果'):
    """合并一次 URL 扫描的结果，返回 (合并后的列表, 本次实际新增的频道)。

    - append=True：保留现有频道，本次结果按归一化地址去重后追加
    - append=False：先移除上一轮扫描结果（group == scan_group），再加入本次结果
    - 无论哪种模式，都不与订阅/本地频道产生重复地址
    """
    existing = list(existing or [])
    found = list(found or [])
    if append:
        base = existing
    else:
        base = [c for c in existing if c.get('group') != scan_group]
    seen = {
        normalize_stream_url(c.get('url', ''))
        for c in base
        if c.get('url', '')
    }
    added: List[Dict] = []
    for ch in found:
        key = normalize_stream_url(ch.get('url', ''))
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        added.append(ch)
    return base + added, added


class StandaloneScanner:
    """独立模式（Android/无 GUI）下的扫描器

    不依赖 PySide6，使用 requests + 线程池实现：
    - 重新加载订阅源（start_scan）
    - 验证频道 URL 可达性（start_validate）
    - 维护扫描统计与停止控制
    """

    def __init__(self, ctx: "ServerContext"):
        self._ctx = ctx
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.stats: Dict[str, int] = {
            'total': 0,
            'valid': 0,
            'invalid': 0,
            'scanned': 0,
        }
        self.running = False
        self.last_message = '空闲'
        self._scan_mode: Optional[str] = None  # 'subscription' 或 'range'
        self._scan_results: List[Dict] = []  # URL 范围扫描结果列表

    def is_scanning(self) -> bool:
        return self.running

    def start_scan(self, url: str = '') -> bool:
        """开始扫描：重新加载订阅源

        - url 为空：重新加载所有已配置的订阅源
        - url 非空：将该 URL 作为新订阅源添加并加载
        返回 True 表示已成功启动，False 表示已有扫描在运行
        """
        with self._lock:
            if self.running:
                return False
            self.running = True
            self._stop_event.clear()
            self.stats = {'total': 0, 'valid': 0, 'suspected': 0,
                          'invalid': 0, 'scanned': 0}
            self._scan_mode = 'subscription'
        self._thread = threading.Thread(target=self._scan_worker, args=(url,), daemon=True)
        self._thread.start()
        return True

    def stop_scan(self):
        """请求停止扫描"""
        self._stop_event.set()

    def start_range_scan(
        self, base_url: str, timeout: int = 10, threads: int = 4,
        engine: str = 'probe', retry: bool = False, append: bool = False
    ) -> bool:
        """开始 URL 范围扫描（PC 端"扫描整理"功能）

        解析方括号范围表达式（如 rtp://239.1.1.[1-255]:5002），
        命名变量同步：[1-255:n] 定义变量 n，{n} 引用（两处 n 同步变化）。
        对每个 URL 跑一次离屏探针（安卓 StreamProbe / 桌面 libmpv），
        拿真实分辨率/帧率/编码/码率与失败类型，不再靠 HEAD 建连试探。
        将可播的 URL 添加为频道。

        Args:
            engine: 扫描引擎 ('probe' 默认 / 'requests' / 'ffprobe' / 'mpv')
            retry: 是否启用智能重试（失败 URL 用 2x 超时重试）
            append: 是否追加模式（不清空已有扫描结果，不覆盖已有频道）
        """
        with self._lock:
            if self.running:
                return False
            self.running = True
            self._stop_event.clear()
            self.stats = {'total': 0, 'valid': 0, 'suspected': 0,
                          'invalid': 0, 'scanned': 0}
            self._scan_mode = 'range'
        self._thread = threading.Thread(
            target=self._range_scan_worker, args=(base_url, timeout, threads, engine, retry, append), daemon=True
        )
        self._thread.start()
        return True

    def _make_probe(self, engine: str, timeout: int, threads: int):
        """按引擎返回单 URL 探测函数。

        - probe：离屏探针（安卓 StreamProbe / 桌面 libmpv 独立实例），一条连接拿
          真实分辨率/帧率/编码/码率/耗时，判定走 services/probe_contract.py
        - requests/fast：HTTP 状态码 + 内容嗅探（弱检查）
        - mpv：使用包里已有的 libmpv 真实拉流（并发压到 2–4）
        - ffprobe：独立模式通常没有 ffprobe，自动回退到快速探测
        """
        engine = (engine or 'requests').lower()
        if engine == 'probe':
            # 探针一次只跑几条真实媒体连接（硬上限见 probe_runtime）
            threads = max(1, min(threads, 4))
            try:
                from services.android_probe_service import (
                    AndroidProbeValidator, probe_available,
                )
                if probe_available():
                    AndroidProbeValidator.set_max_concurrent(threads)
                    AndroidProbeValidator.reset_terminating()
                    validator = AndroidProbeValidator()
                    return lambda u: validator.validate_stream(u, timeout=timeout)
            except Exception as exc:
                logger.debug(f"安卓离屏探针不可用: {exc}")
            try:
                from services.mpv_probe_service import (
                    MpvProbeValidator, is_available,
                )
                if is_available():
                    MpvProbeValidator.set_max_concurrent(threads)
                    MpvProbeValidator.reset_terminating()
                    validator = MpvProbeValidator()
                    return lambda u: validator.validate_stream(u, timeout=timeout)
            except Exception as exc:
                logger.warning(f"桌面离屏探针不可用: {exc}")
            logger.info("离屏探针不可用，回退快速探测")
        if engine == 'mpv':
            # libmpv 句柄较重，并发压到 2–4，避免创建失败与长时间排队
            threads = max(2, min(threads, 4))
            try:
                from services.mpv_validator_service import (
                    MpvStreamValidator, _is_mpv_available,
                )
                if _is_mpv_available():
                    MpvStreamValidator.set_max_concurrent(max(2, min(threads, 4)))
                    MpvStreamValidator.reset_terminating()
                    validator = MpvStreamValidator()
                    return lambda u: validator.validate_stream(u, timeout=timeout)
            except Exception as exc:
                logger.warning(f"独立模式 mpv 验证器不可用，回退快速探测: {exc}")
        elif engine == 'ffprobe':
            try:
                from services.ffprobe_validator_service import FfprobeStreamValidator
                FfprobeStreamValidator.set_max_concurrent(max(2, min(threads, 4)))
                FfprobeStreamValidator.reset_terminating()
                validator = FfprobeStreamValidator()
                return lambda u: validator.validate_stream(u, timeout=timeout)
            except Exception as exc:
                logger.debug(f"独立模式 ffprobe 不可用，回退快速探测: {exc}")

        from services.fast_probe_service import probe_stream
        return lambda u: probe_stream(u, timeout=timeout)

    def _range_scan_worker(
        self, base_url: str, timeout: int, threads: int,
        engine='probe', retry=False, append=False
    ):
        """URL 范围扫描工作线程"""
        try:
            from services.url_parser_service import URLRangeParser
            parser = URLRangeParser()
            # 先统计总 URL 数
            all_urls: List[str] = []
            for batch in parser.parse_url(base_url, batch_size=1000):
                for u in batch:
                    if self._stop_event.is_set():
                        break
                    all_urls.append(u)
                if self._stop_event.is_set():
                    break
            with self._lock:
                self.stats['total'] = len(all_urls)
                if not append:
                    self._scan_results = []  # 清空上次扫描结果（追加模式保留）
            if not all_urls:
                self.last_message = '无 URL 可扫描（检查范围表达式）'
                return
            self.last_message = f'开始扫描 {len(all_urls)} 个 URL（{threads} 线程）'
            logger.info(f"URL 范围扫描：共 {len(all_urls)} 个 URL")

            from concurrent.futures import ThreadPoolExecutor, as_completed
            from services.validity_tiers import (
                INVALID, STATUS_TEXT, SUSPECTED, VALID,
            )
            found_channels: List[Dict] = []
            scan_results: List[Dict] = []  # 完整扫描结果列表（含有效/疑似/无效）
            scanned_count = 0
            valid_count = 0
            suspected_count = 0
            invalid_count = 0
            if (engine or '').lower() in ('mpv', 'probe'):
                # 与 _make_probe 的信号量保持一致，避免大量线程空等
                threads = max(1, min(threads, 4))
            probe = self._make_probe(engine, timeout, threads)

            def _check_one(u: str):
                """探测单个 URL，返回 (url, result, channel_or_none)"""
                if self._stop_event.is_set():
                    return (u, {'url': u, 'valid': False, 'validity': INVALID,
                                'status': '已取消', 'latency': 0}, None)
                result = probe(u)
                tier = result.get('validity') or (
                    VALID if result.get('valid') is True else INVALID)
                if result.get('skipped'):
                    return (u, result, None)
                channel = None
                if tier in (VALID, SUSPECTED):
                    name = u.split('/')[-1] or u.split('://')[-1] or u
                    channel = {
                        'name': name, 'url': u, 'group': '扫描结果', 'logo': '',
                        'tvg_id': '', 'tvg_name': name,
                        'valid': tier == VALID, 'validity': tier,
                        'status': result.get('status') or STATUS_TEXT[tier],
                    }
                return (u, result, channel)

            with ThreadPoolExecutor(max_workers=max(1, min(threads, 64))) as pool:
                futures = {pool.submit(_check_one, u): u for u in all_urls}
                for fut in as_completed(futures):
                    if self._stop_event.is_set():
                        break
                    scanned_count += 1
                    try:
                        url, result, ch = fut.result()
                        tier = result.get('validity') or INVALID
                        result_item = {
                            'url': url,
                            'name': (ch or {}).get('name') or url.split('/')[-1],
                            'valid': tier == VALID,
                            'validity': tier,
                            'status': result.get('status', ''),
                            'latency': result.get('latency', 0),
                            'group': '扫描结果',
                        }
                        # 探针拿到的媒体字段一并进结果列表（分辨率/帧率/编码/码率/音频）
                        result_item.update(channel_patch(result))
                        result_item['media_summary'] = result.get('media_summary') or ''
                        result_item['failure_type'] = result.get('error_type') or ''
                        scan_results.append(result_item)
                        if ch:
                            found_channels.append(ch)
                        if tier == VALID:
                            valid_count += 1
                        elif tier == SUSPECTED:
                            suspected_count += 1
                        else:
                            invalid_count += 1
                    except Exception as e:
                        scan_results.append({
                            'url': futures[fut], 'name': futures[fut].split('/')[-1],
                            'valid': False, 'validity': INVALID,
                            'status': f'异常: {str(e)[:40]}', 'latency': 0,
                            'group': '扫描结果'
                        })
                        invalid_count += 1
                    with self._lock:
                        self.stats['scanned'] = scanned_count
                        self.stats['valid'] = valid_count
                        self.stats['suspected'] = suspected_count
                        self.stats['invalid'] = invalid_count
                        # 每 50 个结果或最后一批时才更新完整列表，避免 O(n²) 复制
                        if scanned_count % 50 == 0 or scanned_count == len(all_urls):
                            self._scan_results = list(scan_results)
                    if scanned_count % 10 == 0:
                        self.last_message = (
                            f'已扫描 {scanned_count}/{len(all_urls)}'
                            f'（有效 {valid_count}，疑似 {suspected_count}）')

            # 智能重试：对不可用的 URL 用 2x 超时重新扫描（与 PC 端 _start_retry_scan 对齐）
            if retry and not self._stop_event.is_set():
                failed_urls = [r['url'] for r in scan_results if r.get('validity') == INVALID]
                if failed_urls:
                    retry_timeout = min(timeout * 2, 60)
                    retry_probe = self._make_probe(engine, retry_timeout, threads)
                    self.last_message = f'智能重试：{len(failed_urls)} 个失败 URL（超时 {retry_timeout}s）'
                    logger.info(f"智能重试扫描：{len(failed_urls)} 个 URL，超时={retry_timeout}s")
                    retry_scanned = 0
                    retry_valid = 0
                    with ThreadPoolExecutor(max_workers=max(1, min(threads, 64))) as pool:
                        futures = {pool.submit(retry_probe, u): u for u in failed_urls}
                        for fut in as_completed(futures):
                            if self._stop_event.is_set():
                                break
                            retry_scanned += 1
                            try:
                                url = futures[fut]
                                result = fut.result()
                                tier = result.get('validity') or INVALID
                                if tier == INVALID or result.get('skipped'):
                                    continue
                                name = url.split('/')[-1] or url
                                ch = {
                                    'name': name, 'url': url, 'group': '扫描结果',
                                    'logo': '', 'tvg_id': '', 'tvg_name': name,
                                    'valid': tier == VALID, 'validity': tier,
                                    'status': result.get('status') or STATUS_TEXT[tier],
                                }
                                found_channels.append(ch)
                                for i, r in enumerate(scan_results):
                                    if r['url'] == url:
                                        scan_results[i] = {
                                            'url': url, 'name': name,
                                            'valid': tier == VALID, 'validity': tier,
                                            'status': (result.get('status') or '') + ' (重试)',
                                            'latency': result.get('latency', 0),
                                            'group': '扫描结果'
                                        }
                                        break
                                if tier == VALID:
                                    valid_count += 1
                                    retry_valid += 1
                                else:
                                    suspected_count += 1
                                invalid_count -= 1
                            except Exception:
                                pass
                            with self._lock:
                                self.stats['scanned'] = scanned_count + retry_scanned
                                self.stats['valid'] = valid_count
                                self.stats['suspected'] = suspected_count
                                self.stats['invalid'] = invalid_count
                                self._scan_results = list(scan_results)
                    logger.info(f"智能重试完成：新增 {retry_valid} 个有效频道")

            # 保存完整结果列表
            with self._lock:
                self._scan_results = scan_results
            if found_channels and not self._stop_event.is_set():
                # 每次扫描入库单独生成一条本地列表，名称带导入时间便于区分
                scan_source = self._ctx.add_local_source(
                    f'扫描结果 {time.strftime("%m-%d %H:%M")}', kind='scan')
                scan_source_id = scan_source['local_source_id']
                # 追加到现有频道列表（不覆盖订阅源加载的频道）
                with self._ctx._channels_lock:
                    merged, added = merge_scanned_channels(
                        self._ctx._channels, found_channels, append
                    )
                    for channel in added:
                        channel['source'] = ''
                        channel['local_source'] = scan_source_id
                    self._ctx._channels = merged
                    if append:
                        self.last_message = (
                            f'完成：追加 {len(added)} 个有效频道'
                            f'（共 {len(self._ctx._channels)} 个）'
                        )
                    else:
                        self.last_message = f'完成：发现 {len(found_channels)} 个有效频道'
                if added:
                    # 非追加模式会清掉上一轮扫描频道，对应条目已空，一并移除
                    self._ctx.prune_empty_local_sources(keep={scan_source_id})
                else:
                    self._ctx.delete_local_source(scan_source_id)
                # 持久化到 channels_cache.json：进程重启后扫描频道不丢失
                self._ctx._save_channels_to_cache()
                self._ctx._last_load_time = time.time()
                logger.info(f"URL 范围扫描完成，发现 {len(found_channels)} 个有效频道，已持久化")
            elif self._stop_event.is_set():
                self.last_message = '已停止'
            else:
                self.last_message = f'完成：未发现有效频道（扫描 {scanned_count} 个）'
        except Exception as e:
            logger.error(f"URL 范围扫描异常: {e}")
            self.last_message = f'扫描异常: {e}'
        finally:
            with self._lock:
                self.running = False
                self._scan_mode = None

    def get_status(self) -> Dict:
        with self._lock:
            return {
                'running': self.running,
                'total': self.stats.get('total', 0),
                'valid': self.stats.get('valid', 0),
                'suspected': self.stats.get('suspected', 0),
                'invalid': self.stats.get('invalid', 0),
                'scanned': self.stats.get('scanned', 0),
                'message': self.last_message,
                'mode': getattr(self, '_scan_mode', None),
            }

    def start_validate(self, timeout: int = 10, threads: int = 4,
                       engine: str = 'auto') -> bool:
        """开始验证所有频道的 URL 可达性

        - engine='fast'  ：HTTP 状态码 + 内容嗅探（弱检查）
        - engine='mpv'   ：用包里已有的 libmpv 真实拉流（并发 2–4）
        - engine='auto'  ：libmpv 可用时真实拉流，否则快速探测

        结果按三档写回频道（validity / valid / status）并持久化。
        """
        with self._lock:
            if self.running:
                return False
            self.running = True
            self._stop_event.clear()
            self.stats = {'total': 0, 'valid': 0, 'suspected': 0,
                          'invalid': 0, 'scanned': 0}
            self._scan_mode = 'validate'
        self._thread = threading.Thread(
            target=self._validate_worker, args=(timeout, threads, engine), daemon=True
        )
        self._thread.start()
        return True

    def _resolve_validate_engine(self, engine: str) -> str:
        """把 auto 解析成实际引擎。"""
        engine = (engine or 'auto').lower()
        if engine != 'auto':
            return engine
        # 离屏探针优先：一次探针就能给出真实分辨率/帧率/编码，且不占播放器
        try:
            from services.android_probe_service import probe_available
            if probe_available():
                return 'probe'
        except Exception:
            pass
        try:
            from services.mpv_probe_service import is_available as _probe_available
            if _probe_available():
                return 'probe'
        except Exception:
            pass
        try:
            from services.mpv_validator_service import _is_mpv_available
            if _is_mpv_available():
                return 'mpv'
        except Exception:
            pass
        return 'fast'

    def _validate_worker(self, timeout: int, threads: int, engine: str = 'auto'):
        """频道验证工作线程"""
        try:
            with self._ctx._channels_lock:
                channels = list(self._ctx._channels)
            with self._lock:
                self.stats['total'] = len(channels)
            if not channels:
                self.last_message = '无频道可验证'
                return
            self.last_message = f'开始验证 {len(channels)} 个频道'
            logger.info(f"频道验证：共 {len(channels)} 个频道")

            from concurrent.futures import ThreadPoolExecutor, as_completed
            from services.validity_tiers import (
                INVALID, STATUS_TEXT, SUSPECTED, VALID,
            )
            scanned_count = 0
            valid_count = 0
            suspected_count = 0
            invalid_count = 0
            resolved_engine = self._resolve_validate_engine(engine)
            if resolved_engine == 'mpv':
                threads = max(2, min(threads, 4))
            probe = self._make_probe(resolved_engine, timeout, threads)
            logger.info(f"频道验证引擎: {resolved_engine}")

            def _validate_one(idx: int, channel: dict):
                """验证单个频道，返回 (idx, 首选地址, result)。

                多线路频道（一个标题多地址）按线路顺序逐条探针：有一条有效就
                停在那条，并把「线路 i/n」写进状态文案，失败归因与探针结果
                因此覆盖到具体是哪条线路；全部失败时保留最后一条的失败原因。
                """
                from services.channel_dedup_service import channel_url_list
                url = channel.get('url', '')
                lines = channel_url_list(channel)
                if not lines:
                    return (idx, url, {'validity': INVALID, 'status': 'URL 为空'})
                last_result = None
                for line_no, line_url in enumerate(lines, 1):
                    if self._stop_event.is_set():
                        return (idx, url, {'validity': None, 'status': '已取消'})
                    # 与历史行为一致：rtmp/srt 等协议不在这里校验，返回“跳过”
                    if not is_validatable_stream_url(line_url.lower() if line_url else ''):
                        last_result = {'validity': None, 'status': '跳过'}
                        continue
                    result = probe(line_url)
                    if result.get('skipped'):
                        return (idx, url, result)
                    tier = result.get('validity') or (
                        VALID if result.get('valid') is True else INVALID)
                    result['validity'] = tier
                    result['status'] = result.get('status') or STATUS_TEXT[tier]
                    if len(lines) > 1:
                        result['status'] = f"{result['status']}（线路 {line_no}/{len(lines)}）"
                    last_result = result
                    if tier == VALID:
                        break
                return (idx, url, last_result)

            with ThreadPoolExecutor(max_workers=max(1, min(threads, 32))) as pool:
                futures = {
                    pool.submit(_validate_one, i, ch): i
                    for i, ch in enumerate(channels)
                }
                for fut in as_completed(futures):
                    if self._stop_event.is_set():
                        break
                    scanned_count += 1
                    try:
                        idx, url, result = fut.result()
                        tier = result.get('validity')
                        if result.get('skipped'):
                            # 并发槽位不足：保持原值，下一轮再测
                            continue
                        if tier is None:
                            continue  # 不支持的协议，跳过不计数
                        with self._ctx._channels_lock:
                            for ch in self._ctx._channels:
                                if ch.get('url') != url:
                                    continue
                                ch['validity'] = tier
                                ch['valid'] = tier == VALID
                                ch['status'] = result.get('status') or STATUS_TEXT[tier]
                                if tier == VALID:
                                    # 探针字段按共用清单写回：分辨率/帧率/编码/码率/音频参数
                                    for key, value in channel_patch(result).items():
                                        ch[key] = value
                                break
                        if tier == VALID:
                            valid_count += 1
                        elif tier == SUSPECTED:
                            suspected_count += 1
                        else:
                            invalid_count += 1
                    except Exception:
                        invalid_count += 1
                    with self._lock:
                        self.stats['scanned'] = scanned_count
                        self.stats['valid'] = valid_count
                        self.stats['suspected'] = suspected_count
                        self.stats['invalid'] = invalid_count
                    if scanned_count % 20 == 0:
                        self.last_message = (
                            f'已验证 {scanned_count}/{len(channels)}'
                            f'（有效 {valid_count}，疑似 {suspected_count}）')

            # 持久化验证结果
            self._ctx._save_channels_to_cache()
            self.last_message = (
                f'验证完成：{valid_count} 有效 / {suspected_count} 疑似 / '
                f'{invalid_count} 无效 / '
                f'{scanned_count - valid_count - suspected_count - invalid_count} 跳过'
            )
            logger.info(
                f"频道验证完成：{valid_count} 有效，{suspected_count} 疑似，"
                f"{invalid_count} 无效")
        except Exception as e:
            logger.error(f"频道验证异常: {e}")
            self.last_message = f'验证异常: {e}'
        finally:
            with self._lock:
                self.running = False
                self._scan_mode = None

    def get_results(self) -> List[Dict]:
        """获取 URL 范围扫描结果列表"""
        with self._lock:
            return list(self._scan_results)

    def _scan_worker(self, url: str):
        """扫描工作线程"""
        try:
            config = self._ctx.get_config()
            if not config:
                self.last_message = '配置未初始化'
                return

            # 收集要扫描的源
            sources_to_scan = []
            if url:
                # 单 URL 扫描：临时加入源列表
                sources_to_scan.append({'url': url, 'name': url, 'enabled': True})
            else:
                # 扫描所有已配置的源
                try:
                    sources_to_scan = config.load_playlist_sources()
                except Exception as e:
                    logger.warning(f"加载订阅源列表失败: {e}")
                    sources_to_scan = []

            if not sources_to_scan:
                self.last_message = '无订阅源'
                return

            self.last_message = f'正在加载 {len(sources_to_scan)} 个订阅源'
            all_channels: List[Dict] = []
            with self._lock:
                self.stats['total'] = len(sources_to_scan)

            for idx, source in enumerate(sources_to_scan):
                if self._stop_event.is_set():
                    self.last_message = '已停止'
                    break
                src_url = source.get('url', '')
                if not src_url or not source.get('enabled', True):
                    continue
                try:
                    from utils.http_session import get as _http_get
                    resp = _http_get(src_url, timeout=30, headers={'User-Agent': APP_USER_AGENT})
                    content = load_m3u_from_url_data(resp.content)
                    channels, header_attrs = parse_m3u_content(content)
                    if channels:
                        all_channels.extend(channels)
                        with self._lock:
                            self.stats['valid'] += len(channels)
                    # 提取 M3U 头部的 x-tvg-url EPG 地址，自动添加为 EPG 源
                    epg_url = ''
                    if header_attrs and header_attrs.get('epg_url'):
                        epg_url = header_attrs['epg_url']
                    else:
                        for line in content.splitlines()[:5]:
                            if line.startswith('#EXTM3U'):
                                epg_url = extract_tvg_url_from_header(line) or ''
                                break
                    if epg_url:
                        try:
                            config = self._ctx.get_config()
                            if config:
                                epg_sources = config.load_epg_sources() or []
                                # 同一份 EPG 的直链与代理前缀写法视为同一个源
                                if not any(
                                    normalize_epg_url(s.get('url', '')) == normalize_epg_url(epg_url)
                                    for s in epg_sources
                                ):
                                    epg_sources.append({'url': epg_url, 'name': 'M3U 内嵌 EPG', 'enabled': True})
                                    config.save_epg_sources(epg_sources)
                                    logger.info(f'自动添加 M3U 内嵌 EPG 源: {redact_url(epg_url)}')
                        except Exception as e:
                            logger.warning(f'自动添加 EPG 源失败: {e}')
                    self.last_message = f'已加载 {src_url[:40]}: {len(channels)} 个频道'
                except Exception as e:
                    logger.warning(f"扫描源 {redact_url(src_url)} 失败: {e}")
                    with self._lock:
                        self.stats['invalid'] += 1
                    self.last_message = f'加载失败: {src_url[:40]}'
                finally:
                    with self._lock:
                        self.stats['scanned'] = idx + 1

            # 更新 context 的频道列表（保留已有检测结果）
            if all_channels and not self._stop_event.is_set():
                with self._ctx._channels_lock:
                    old_channels = list(self._ctx._channels)
                all_channels = self._ctx._carry_over_channel_state(all_channels, old_channels)
                with self._ctx._channels_lock:
                    self._ctx._channels = all_channels
                self._ctx._last_load_time = time.time()
                self.last_message = f'完成：共 {len(all_channels)} 个频道'
                logger.info(f"独立模式扫描完成，加载了 {len(all_channels)} 个频道")
            elif self._stop_event.is_set():
                self.last_message = '已停止'
            else:
                self.last_message = '未加载到任何频道'
        except Exception as e:
            logger.error(f"独立模式扫描异常: {e}")
            self.last_message = f'扫描异常: {e}'
        finally:
            with self._lock:
                self.running = False


class ServerContext:
    _instance = None
    _instance_lock = threading.Lock()

    def __init__(self, main_window=None):

        self._main_window = main_window
        self._config: Optional[ConfigManager] = None
        self._channels: List[Dict] = []
        self._channels_lock = threading.Lock()
        self._sources: List[Dict] = []
        self._sources_lock = threading.Lock()
        self._epg_data: Dict = {}
        self._standalone = main_window is None
        self._last_load_time = 0.0
        self._standalone_scanner: Optional[StandaloneScanner] = None
        self._epg_parser = None  # standalone 模式下使用的 EPG 解析器
        # 本地列表（多条本地源）：条目定义 + 停用条目名下暂存的频道。
        # 停用条目的频道不进 _channels，避免出现在本地列表里；数据写缓存时一并落盘。
        self._local_sources: List[Dict] = []
        self._local_sources_lock = threading.RLock()
        self._parked_local_channels: List[Dict] = []
        # 订阅源加载状态（独立于扫描整理功能）
        self._source_loading = False
        self._source_load_status: Dict = {'loading': False, 'total': 0, 'loaded': 0, 'channels': 0, 'message': '空闲', 'warning': ''}
        self._source_load_lock = threading.Lock()
        # EPG 重载单飞：并发请求合并到正在执行的那次，避免同一 EPG 被重复下载
        self._epg_reload_lock = threading.Lock()
        self._epg_reloading = False

        if self._standalone:
            self._config = ConfigManager()
            self._standalone_scanner = StandaloneScanner(self)
            # 本地列表定义先于频道缓存加载：缓存迁移要按启停状态分区
            try:
                self._local_sources = self._config.load_local_sources() or []
            except Exception as e:
                logger.warning(f"加载本地列表定义失败: {e}")
                self._local_sources = []
            # 先从本地缓存加载频道（进程重启后立即可用，无需等待网络）
            self._load_channels_from_cache()
            threading.Thread(target=self._load_channels_from_file, daemon=True).start()
            # 异步初始化 EPG 解析器（不依赖 PySide6）
            threading.Thread(target=self._init_epg_parser, daemon=True).start()

    @classmethod
    def get_instance(cls, main_window=None):
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls(main_window)
            elif main_window is not None:
                cls._instance._main_window = main_window
                cls._instance._standalone = False
        return cls._instance

    def _get_channels_cache_path(self) -> str:
        """频道缓存文件路径（与 config.ini 同目录）"""
        return os.path.join(self._config.config_dir, 'channels_cache.json')

    def _source_validators_path(self, src_url: str) -> str:
        """订阅源的条件请求指纹文件（放缓存目录，清缓存可安全丢弃）"""
        import hashlib
        try:
            from utils.app_paths import get_cache_dir
            cache_dir = get_cache_dir()
            os.makedirs(cache_dir, exist_ok=True)
        except Exception as e:
            logger.debug(f"取缓存目录失败，本次订阅源请求不带条件头: {e}")
            return ''
        digest = hashlib.md5(src_url.encode('utf-8')).hexdigest()[:16]
        return os.path.join(cache_dir, f'm3u_{digest}.http.json')

    def _channels_from_source(self, src_url: str) -> List[Dict]:
        """已加载的、来自该订阅源的频道（内容未变时直接复用，不重新下载解析）"""
        with self._channels_lock:
            return [c for c in self._channels if c.get('source', '') == src_url]

    def _load_channels_from_cache(self):
        """从本地缓存文件加载频道（进程重启后立即可用，无需等待网络）"""
        if not self._config:
            return
        try:
            cache_path = self._get_channels_cache_path()
            if os.path.exists(cache_path):
                with open(cache_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                channels = data.get('channels', [])
                if channels:
                    # 清理历史订阅源残留：缓存里的 source 若不属于任何现存订阅源，
                    # 说明该订阅源已被删除/替换。继续保留 source 会让客户端把它判为
                    # 「残留频道」并触发自动重载，而重载也清不掉它 → 启动期自触发无限重载。
                    # 这些频道本就没有对应订阅源，按本地频道（source 为空）处理。
                    try:
                        known_sources = {
                            s.get('url', '') for s in (self._config.load_playlist_sources() or [])
                        }
                    except Exception:
                        known_sources = set()
                    stale_count = 0
                    from services.channel_dedup_service import ensure_channel_urls
                    for c in channels:
                        # 旧缓存没有线路字段：按单线路补齐，读写口径与新解析结果一致
                        ensure_channel_urls(c)
                        src = c.get('source', '')
                        if src and src not in known_sources:
                            c['source'] = ''
                            stale_count += 1
                    # 旧版本散装本地频道（导入/手动添加/扫描入库）没有 local_source，
                    # 统一迁到默认条目「本地频道」，频道数与数据不变
                    migrated = self._normalize_local_channels(channels)
                    visible, parked = partition_local_channels(channels, self._local_sources)
                    with self._channels_lock:
                        self._channels = visible
                        self._parked_local_channels = parked
                    if stale_count:
                        logger.info(f"频道缓存中有 {stale_count} 个频道来自已删除的订阅源，已转为本地频道")
                    if migrated:
                        logger.info("频道缓存已完成本地列表归属迁移")
                    # 清理没有任何频道的条目（例如上次异常退出留下的空条目）
                    self.prune_empty_local_sources()
                    if stale_count or migrated:
                        self._save_channels_to_cache()
                    # 设置 _last_load_time 防止 reload_if_needed 立即触发同步 HTTP 重载
                    # （后台 _load_channels_from_file 线程会异步更新频道和网络拉取完成后刷新此时间戳）
                    self._last_load_time = time.time()
                    logger.info(f"从缓存加载了 {len(channels)} 个频道")
        except Exception as e:
            logger.warning(f"加载频道缓存失败: {e}")

    def _save_channels_to_cache(self):
        """将频道列表保存到本地缓存文件（供下次进程重启时快速恢复）

        使用原子写入模式（临时文件 + rename），避免写入过程中崩溃导致缓存损坏。
        """
        if not self._config:
            return
        try:
            cache_path = self._get_channels_cache_path()
            with self._channels_lock:
                # 停用条目名下的频道不参与展示，但必须随缓存一起落盘，否则启用后数据就丢了
                channels_snapshot = list(self._channels) + list(self._parked_local_channels)
            data = {'channels': channels_snapshot, 'saved_at': time.time()}
            # 原子写入：临时文件名唯一，避免导入/重载并发写同一 .tmp 互相截断
            import tempfile
            cache_dir = os.path.dirname(cache_path) or '.'
            os.makedirs(cache_dir, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(dir=cache_dir, suffix='.tmp', prefix='channels.')
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, cache_path)
            except Exception:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                raise
        except Exception as e:
            logger.warning(f"保存频道缓存失败: {e}")

    # -----------------------------------------------------------------
    # 本地列表（多条本地源）
    # -----------------------------------------------------------------

    def get_local_sources(self) -> List[Dict]:
        """返回本地源条目（含每条名下的频道数，停用条目也计数）。"""
        with self._local_sources_lock:
            sources = [dict(s) for s in self._local_sources]
        counts = self.get_local_channel_counts()
        for source in sources:
            source['channel_count'] = counts.get(source.get('local_source_id', ''), 0)
        return sources

    def get_local_channel_counts(self) -> Dict[str, int]:
        """按本地源统计频道数，包含停用条目暂存的频道。"""
        with self._channels_lock:
            channels = list(self._channels) + list(self._parked_local_channels)
        return count_channels_by_local_source(channels)

    def has_local_source(self, local_source_id: str) -> bool:
        """判断本地源条目是否存在（批量添加频道时避免反复统计全量频道）。"""
        with self._local_sources_lock:
            return any(
                s.get('local_source_id') == local_source_id
                for s in self._local_sources
            )

    def add_local_source(self, name: str, kind: str = '') -> Dict:
        """新增一条本地源定义（暂不含频道）。"""
        entry = new_local_source(name, kind=kind)
        with self._local_sources_lock:
            self._local_sources.append(entry)
            self._persist_local_sources()
        logger.info(f"新增本地列表「{entry['name']}」({entry['local_source_id']})")
        return dict(entry)

    def set_local_source_enabled(self, local_source_id: str, enabled: bool) -> bool:
        """切换本地源启停：停用的条目不参与本地列表展示，频道数据仍保留。"""
        with self._local_sources_lock:
            matched = False
            for source in self._local_sources:
                if source.get('local_source_id') == local_source_id:
                    source['enabled'] = bool(enabled)
                    matched = True
                    break
            if not matched:
                return False
            self._persist_local_sources()
        self._apply_local_source_visibility(local_source_id)
        return True

    def delete_local_source(self, local_source_id: str) -> int:
        """删除一条本地源及其名下频道（不动本地文件），返回删除的频道数。"""
        with self._local_sources_lock:
            before = len(self._local_sources)
            self._local_sources = [
                s for s in self._local_sources
                if s.get('local_source_id') != local_source_id
            ]
            if len(self._local_sources) == before:
                return 0
            self._persist_local_sources()
        removed = 0
        with self._channels_lock:
            kept = [c for c in self._channels if c.get('local_source', '') != local_source_id]
            removed += len(self._channels) - len(kept)
            self._channels = kept
            kept_parked = [
                c for c in self._parked_local_channels
                if c.get('local_source', '') != local_source_id
            ]
            removed += len(self._parked_local_channels) - len(kept_parked)
            self._parked_local_channels = kept_parked
        self._save_channels_to_cache()
        logger.info(f"删除本地列表 {local_source_id}，移除 {removed} 个频道")
        return removed

    def rename_local_source(self, local_source_id: str, name: str) -> bool:
        """重命名一条本地源（只改展示名，不动频道与本地文件）。"""
        name = str(name or '').strip()
        if not name:
            return False
        with self._local_sources_lock:
            matched = False
            for source in self._local_sources:
                if source.get('local_source_id') == local_source_id:
                    source['name'] = name
                    matched = True
                    break
            if not matched:
                return False
            self._persist_local_sources()
        logger.info(f"重命名本地列表 {local_source_id} -> 「{name}」")
        return True

    def reorder_local_sources(self, ordered_ids: List[str]) -> bool:
        """按给定 id 顺序重排本地源，顺序即展示优先级；未列出的条目保持原相对顺序附在末尾。"""
        order = [str(i) for i in (ordered_ids or []) if i]
        if not order:
            return False
        rank = {source_id: i for i, source_id in enumerate(order)}
        with self._local_sources_lock:
            before = [s.get('local_source_id') for s in self._local_sources]
            self._local_sources.sort(
                key=lambda s: (rank.get(s.get('local_source_id'), len(rank)),))
            after = [s.get('local_source_id') for s in self._local_sources]
            if after == before:
                return True
            self._persist_local_sources()
        logger.info(f"本地列表顺序已更新: {after}")
        # 本地频道的展示顺序跟随源顺序，播放/列表优先级即时生效
        self._reorder_local_channels(rank)
        return True

    def _reorder_local_channels(self, rank: Dict[str, int]):
        """按本地源新顺序稳定重排本地频道，订阅频道的相对位置保持不变。"""
        default_rank = len(rank)

        def sort_key(channel: Dict) -> int:
            return rank.get(channel.get('local_source', ''), default_rank)

        with self._channels_lock:
            local_channels = [c for c in self._channels if not c.get('source', '')]
            if local_channels:
                local_channels.sort(key=sort_key)
                iterator = iter(local_channels)
                self._channels = [
                    next(iterator) if not c.get('source', '') else c
                    for c in self._channels
                ]
            self._parked_local_channels.sort(key=sort_key)
        self._save_channels_to_cache()

    def reorder_subscription_channels(self, ordered_urls: List[str]):
        """按订阅源新顺序稳定重排已加载的订阅频道，本地频道位置保持不变。"""
        order = [str(u) for u in (ordered_urls or []) if u]
        if not order:
            return
        rank = {url: i for i, url in enumerate(order)}
        default_rank = len(rank)

        def sort_key(channel: Dict) -> int:
            return rank.get(channel.get('source', ''), default_rank)

        with self._channels_lock:
            sub_channels = [c for c in self._channels if c.get('source', '')]
            if not sub_channels:
                return
            sub_channels.sort(key=sort_key)
            iterator = iter(sub_channels)
            self._channels = [
                next(iterator) if c.get('source', '') else c for c in self._channels
            ]
        self._save_channels_to_cache()

    def get_channels_for_local_sources(self, local_source_ids: List[str]) -> List[Dict]:
        """按本地源 id 取频道（含停用条目暂存的频道），用于批量导出。"""
        ids = {str(i) for i in (local_source_ids or []) if i}
        if not ids:
            return []
        with self._channels_lock:
            return [
                dict(c) for c in (self._channels + self._parked_local_channels)
                if c.get('local_source', '') in ids
            ]

    def remove_all_local_channels(self) -> List[Dict]:
        """清空全部本地频道（含停用条目暂存的），并移除本地源定义。

        返回被移除的频道，调用方据此决定是否连带删除本地文件。
        """
        with self._channels_lock:
            removed = [c for c in self._channels if not c.get('source', '')]
            removed.extend(self._parked_local_channels)
            self._channels = [c for c in self._channels if c.get('source', '')]
            self._parked_local_channels = []
        with self._local_sources_lock:
            has_entries = bool(self._local_sources)
            self._local_sources = []
            if has_entries:
                self._persist_local_sources()
        self._save_channels_to_cache()
        return removed

    def prune_empty_local_sources(self, keep=()) -> int:
        """移除名下已没有频道的本地源条目，避免留下删不掉的空行。"""
        counts = self.get_local_channel_counts()
        keep = set(keep)
        with self._local_sources_lock:
            kept = [
                s for s in self._local_sources
                if s.get('local_source_id') in keep
                or counts.get(s.get('local_source_id', ''), 0) > 0
            ]
            removed = len(self._local_sources) - len(kept)
            if removed:
                self._local_sources = kept
                self._persist_local_sources()
        return removed

    def _ensure_default_local_source(self) -> Dict:
        """确保默认条目「本地频道」存在（手动添加等无明确来源的本地频道归入）。"""
        with self._local_sources_lock:
            for source in self._local_sources:
                if source.get('local_source_id') == DEFAULT_LOCAL_SOURCE_ID:
                    return dict(source)
            entry = new_local_source('', kind='default')
            entry['local_source_id'] = DEFAULT_LOCAL_SOURCE_ID
            entry['name'] = '本地频道'
            self._local_sources.append(entry)
            self._persist_local_sources()
            return dict(entry)

    def _normalize_local_channels(self, channels: List[Dict]) -> bool:
        """把没有归属的本地频道迁到默认条目，返回是否有改动。"""
        with self._local_sources_lock:
            sources_changed, channels_changed = normalize_local_channel_sources(
                channels, self._local_sources)
            if sources_changed:
                self._persist_local_sources()
        return sources_changed or channels_changed

    def _persist_local_sources(self):
        if not self._config:
            return
        try:
            self._config.save_local_sources([dict(s) for s in self._local_sources])
        except Exception as e:
            logger.warning(f"保存本地列表定义失败: {e}")

    def _apply_local_source_visibility(self, local_source_id: str):
        """按条目的启停状态在可见列表与停用暂存之间搬动频道。"""
        with self._local_sources_lock:
            enabled = any(
                s.get('local_source_id') == local_source_id and s.get('enabled', True)
                for s in self._local_sources
            )
        moved = 0
        with self._channels_lock:
            if enabled:
                restored = [
                    c for c in self._parked_local_channels
                    if c.get('local_source', '') == local_source_id
                ]
                if restored:
                    self._parked_local_channels = [
                        c for c in self._parked_local_channels
                        if c.get('local_source', '') != local_source_id
                    ]
                    self._channels.extend(restored)
                    moved = len(restored)
            else:
                hidden = [
                    c for c in self._channels
                    if c.get('local_source', '') == local_source_id
                ]
                if hidden:
                    self._channels = [
                        c for c in self._channels
                        if c.get('local_source', '') != local_source_id
                    ]
                    self._parked_local_channels.extend(hidden)
                    moved = len(hidden)
        if moved:
            self._save_channels_to_cache()
            logger.info(f"本地列表 {local_source_id} 启停切换，搬动 {moved} 个频道")

    def _carry_over_channel_state(self, new_channels: List[Dict],
                                  old_channels: List[Dict]) -> List[Dict]:
        """订阅源重载时按归一化 URL 保留已有检测结果与探测字段。"""
        from services.channel_dedup_service import carry_over_channel_state
        return carry_over_channel_state(new_channels, old_channels)

    def _load_channels_from_file(self):
        if not self._config:
            return
        try:
            sources = self._config.load_playlist_sources()
            with self._channels_lock:
                old_channels = list(self._channels)
            with self._sources_lock:
                self._sources = sources
            all_channels = []
            for source in sources:
                if not source.get('enabled', True):
                    continue
                url = source.get('url', '')
                if not url:
                    continue
                try:

                    from utils.http_session import get as _http_get
                    from services.m3u_parser import looks_like_m3u
                    resp = _http_get(url, timeout=30, headers={
                        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                        'Accept': '*/*',
                    })
                    if resp.status_code != 200:
                        logger.warning(f"加载源 {url} 返回 HTTP {resp.status_code}，跳过")
                        continue
                    content = load_m3u_from_url_data(resp.content)
                    if not looks_like_m3u(content):
                        logger.warning(f"加载源 {url} 返回内容不是 M3U（可能是错误页），跳过")
                        continue
                    channels, _ = parse_m3u_content(content)
                    if channels:
                        # 标记频道来源（订阅源 URL），用于 Android 端区分 SUB/LOCAL tab
                        # 若不设置 source，Android 端 LOCAL tab 的 source.isEmpty() 过滤条件
                        # 会将所有订阅频道误判为本地频道显示
                        for c in channels:
                            c['source'] = url
                        all_channels.extend(channels)
                except Exception as e:
                    logger.warning(f"加载源 {url} 失败: {e}")
            all_channels = self._carry_over_channel_state(all_channels, old_channels)
            # 多个订阅源之间也按播放地址去重：共享任意一条线路就合并成一条，
            # 口径与桌面端订阅块一致（本地优先、同名不同地址仍是不同频道）
            from services.channel_dedup_service import ChannelDedupService
            if all_channels:
                all_channels = ChannelDedupService().deduplicate(all_channels)
            # 网络加载到频道时更新内存+缓存；加载为空时保留已有频道（不覆盖）
            if all_channels:
                # 合并而非覆盖：保留不在订阅源中的手动添加/本地频道（按 URL 去重）
                # 根因：之前 self._channels = all_channels 完全覆盖，导致手动添加的本地频道丢失
                # （与 _reload_sources_worker 的合并逻辑对齐）
                existing_urls = {
                    normalize_stream_url(c.get('url', ''))
                    for c in all_channels if c.get('url', '')
                }
                with self._channels_lock:
                    extra_channels = [
                        c for c in self._channels
                        if c.get('url', '')
                        and normalize_stream_url(c.get('url', '')) not in existing_urls
                    ]
                    if extra_channels:
                        self._channels = all_channels + extra_channels
                        logger.info(f"独立模式加载了 {len(all_channels)} 个频道，保留 {len(extra_channels)} 个本地频道")
                    else:
                        self._channels = all_channels
                        logger.info(f"独立模式加载了 {len(all_channels)} 个频道")
                self._save_channels_to_cache()
            else:
                with self._channels_lock:
                    existing = len(self._channels)
                if existing > 0:
                    logger.info(f"网络加载为空，保留现有 {existing} 个频道")
                else:
                    with self._channels_lock:
                        self._channels = all_channels
                    logger.info("独立模式加载了 0 个频道（无缓存可保留）")
            self._last_load_time = time.time()
        except Exception as e:
            logger.error(f"加载频道数据失败: {e}")

    def reload_if_needed(self, max_age=300):
        """独立模式：仅在内存完全没有频道时兜底异步重载（60s 节流）。

        周期性自动刷新已移除：弱网下每 5 分钟反复拉源失败，会反复触发
        「网络异常」提示打扰用户；启动时 _load_channels_from_file 线程已
        负责首次在线刷新，后续更新由用户在订阅源面板手动触发（reload_sources）。
        """
        if not self._standalone:
            return
        with self._channels_lock:
            if self._channels:
                return
        # 无任何频道（如启动时网络失败且无缓存可恢复）：低频兜底重试
        if time.time() - self._last_load_time < 60:
            return
        self.reload_sources('')

    def reload_sources(self, url: str = '') -> bool:
        """重新加载订阅源（独立于扫描整理功能）

        - url 为空：重新加载所有已配置的订阅源
        - url 非空：加载指定 URL 的订阅源
        返回 True 表示已启动加载，False 表示已有加载在运行
        """
        with self._source_load_lock:
            if self._source_loading:
                return False
            self._source_loading = True
            self._source_load_status = {'loading': True, 'total': 0, 'loaded': 0, 'channels': 0, 'message': '开始加载', 'warning': ''}
        threading.Thread(target=self._reload_sources_worker, args=(url,), daemon=True).start()
        return True

    def _reload_sources_worker(self, url: str):
        """订阅源加载工作线程（后台静默执行，不使用扫描状态）"""
        try:
            config = self._config
            if not config:
                with self._source_load_lock:
                    self._source_loading = False
                    self._source_load_status = {
                        'loading': False, 'total': 0, 'loaded': 0,
                        'channels': 0, 'message': '配置未初始化', 'warning': ''}
                return

            # 收集要加载的源
            if url:
                sources = [{'url': url, 'name': url, 'enabled': True}]
            else:
                try:
                    sources = config.load_playlist_sources()
                except Exception as e:
                    logger.warning(f"加载订阅源列表失败: {e}")
                    sources = []

            with self._source_load_lock:
                self._source_load_status['total'] = len(sources)

            if not sources:
                with self._source_load_lock:
                    self._source_loading = False
                    self._source_load_status = {
                        'loading': False, 'total': 0, 'loaded': 0,
                        'channels': 0, 'message': '无订阅源', 'warning': ''}
                return

            all_channels: List[Dict] = []
            errors: List[str] = []  # 记录每个源的加载失败原因
            fetch_errors: List[str] = []  # 仅网络/格式层面的失败，用于区分“源可用但内容为空”
            epg_urls_from_m3u: List[str] = []  # M3U 内嵌 EPG 地址（后台异步加载，不阻塞频道入库）
            for idx, source in enumerate(sources):
                src_url = source.get('url', '')
                if not src_url or not source.get('enabled', True):
                    continue
                with self._source_load_lock:
                    self._source_load_status['loaded'] = idx + 1
                    self._source_load_status['message'] = f'加载中 {idx+1}/{len(sources)}'
                try:
                    from utils import http_cache
                    from utils.http_session import get as _http_get
                    # 条件请求：内容没变（304）时直接复用已加载的频道，跳过下载与解析
                    meta_path = self._source_validators_path(src_url)
                    reusable_channels = self._channels_from_source(src_url)
                    meta = http_cache.read_meta(meta_path) if reusable_channels else {}
                    conditional = http_cache.conditional_headers(meta)
                    # 弱网下单次请求容易读超时（raw.githubusercontent.com 常见 20s+），
                    # 每个源失败后自动重试一次，显著提高订阅源加载成功率
                    resp = None
                    not_modified = False
                    last_err = ''
                    for _attempt in range(2):
                        try:
                            _resp = _http_get(src_url, timeout=30,
                                              headers={'User-Agent': APP_USER_AGENT, **conditional})
                            if _resp.status_code == 200:
                                resp = _resp
                                break
                            if _resp.status_code == 304:
                                not_modified = True
                                break
                            last_err = f'HTTP {_resp.status_code}'
                        except Exception as fetch_err:
                            last_err = str(fetch_err)
                        if _attempt == 0:
                            logger.warning(f"加载源 {redact_url(src_url)} 第 1 次失败: {last_err}，1.5s 后重试")
                            time.sleep(1.5)
                    if not_modified:
                        # 内容没变：复用上一次解析出的频道，M3U 文件头的 EPG 地址也一并沿用
                        header_epg = str(meta.get('epg_url', '') or '')
                        if header_epg:
                            epg_urls_from_m3u.append(header_epg)
                        reused = [dict(c) for c in reusable_channels]
                        for c in reused:
                            c['source'] = src_url
                        all_channels.extend(reused)
                        from datetime import datetime
                        config.update_playlist_source_last_update(idx, datetime.now().isoformat())
                        logger.info(
                            f"订阅源内容未变化(304)，复用 {len(reused)} 个频道，跳过下载与解析: "
                            f"{redact_url(src_url)}"
                        )
                        continue
                    if resp is None:
                        err = (last_err or '加载失败')[:60]
                        errors.append(err)
                        fetch_errors.append(err)
                        logger.warning(f"加载源 {redact_url(src_url)} 失败（已重试 1 次）: {last_err}")
                        continue
                    content = load_m3u_from_url_data(resp.content)
                    from services.m3u_parser import looks_like_m3u
                    if not looks_like_m3u(content):
                        err = '内容不是 M3U 格式'
                        errors.append(err)
                        fetch_errors.append(err)
                        logger.warning(f"加载源 {redact_url(src_url)} 返回内容不是 M3U（可能是错误页）")
                        continue
                    channels, header_attrs = parse_m3u_content(content)
                    # 提取 M3U 头部 x-tvg-url 定义的 EPG 地址，稍后统一异步加载。
                    # EPG 文件可能很大（几十 MB），同步下载会让 source_loading 长时间为 true，
                    # Android 端启动门禁误判初始化超时导致无法进入主界面。
                    epg_url_from_m3u = header_attrs.get('epg_url', '') if header_attrs else ''
                    if epg_url_from_m3u:
                        logger.info(f"M3U 源 {redact_url(src_url)} 包含 EPG 地址: {redact_url(epg_url_from_m3u)}")
                        epg_urls_from_m3u.append(epg_url_from_m3u)
                    # 校验信息与文件头信息一起落盘：下次内容未变（304）时直接复用
                    http_cache.write_meta(
                        meta_path, resp,
                        extra={'epg_url': epg_url_from_m3u} if epg_url_from_m3u else None,
                    )
                    # 更新该源的 last_update 时间戳（无论是否解析到频道，HTTP 拉取已成功）
                    from datetime import datetime
                    config.update_playlist_source_last_update(idx, datetime.now().isoformat())
                    if channels:
                        # 标记频道来源（订阅源 URL），用于 Android 端区分 SUB/LOCAL tab
                        for c in channels:
                            c['source'] = src_url
                        all_channels.extend(channels)
                    else:
                        err = 'M3U 解析为空'
                        errors.append(err)
                        logger.warning(f"加载源 {redact_url(src_url)} M3U 解析为空（内容长度 {len(content)}）")
                except Exception as e:
                    err = str(e)[:60]
                    errors.append(err)
                    fetch_errors.append(err)
                    logger.warning(f"加载源 {redact_url(src_url)} 异常: {e}")

            # 更新频道列表
            # 合并策略：保留本地频道（扫描/导入，无 source 字段），
            # 替换所有订阅频道（有 source 字段）为本次加载的结果。
            # 这样禁用/删除源后，其频道会被正确移除。
            cache_dirty = True
            with self._channels_lock:
                old_channels = list(self._channels)
                local_channels = [
                    c for c in self._channels
                    if not c.get('source', '')
                ]
                all_channels = self._carry_over_channel_state(all_channels, old_channels)
                if all_channels:
                    # 多个订阅源之间也按播放地址去重（共享线路即合并成一条）
                    from services.channel_dedup_service import ChannelDedupService
                    all_channels = ChannelDedupService().deduplicate(all_channels)
                    # 去重：本地频道中 URL 与订阅频道重复的移除（按归一化地址比较）
                    sub_urls = {
                        normalize_stream_url(c.get('url', ''))
                        for c in all_channels if c.get('url', '')
                    }
                    local_channels = [
                        c for c in local_channels
                        if not c.get('url', '')
                        or normalize_stream_url(c.get('url', '')) not in sub_urls
                    ]
                    self._channels = all_channels + local_channels
                    ch_count = len(self._channels)
                    logger.info(f"订阅源 {len(all_channels)} 个 + 本地保留 {len(local_channels)} 个（扫描/导入）")
                elif fetch_errors:
                    # 存在网络/格式层面的失败且无一成功（网络故障/源暂时损坏）：
                    # 保留现有频道（含订阅频道），不覆盖缓存。
                    # 否则瞬时网络抖动会把可用订阅数据洗掉并污染缓存，
                    # 重启后也无法恢复（频道全空的根因）。
                    # 注意：此处已持有 _channels_lock，直接读取长度，不能再重复加锁
                    # （threading.Lock 不可重入，重复加锁会让请求线程永久阻塞）。
                    ch_count = len(self._channels)
                    logger.warning(
                        f"订阅源加载全部失败（{';'.join(fetch_errors[:3])}），"
                        f"保留现有 {ch_count} 个频道，不覆盖缓存")
                    cache_dirty = False
                else:
                    # 所有源都可正常拉取但内容为空（或全部源被禁用/删除）：只保留本地频道
                    self._channels = local_channels
                    ch_count = len(self._channels)
                    logger.info(f"订阅源无频道，保留本地 {len(local_channels)} 个")
            if cache_dirty:
                self._save_channels_to_cache()
            self._last_load_time = time.time()
            with self._source_load_lock:
                self._source_loading = False
                self._source_load_status = {
                    'loading': False, 'total': len(sources),
                    'loaded': len(sources), 'channels': ch_count,
                    'message': f'完成：{ch_count} 个频道',
                    # 全部源下载失败时保留缓存频道，提示用户网络异常而非数据丢失
                    'warning': ('' if cache_dirty else '网络异常，已使用缓存频道')}
            logger.info(f"订阅源加载完成，共 {ch_count} 个频道")

            # M3U 内嵌 EPG 后台异步加载：频道已入库，EPG 下载/解析不阻塞加载完成状态
            if epg_urls_from_m3u:
                threading.Thread(
                    target=self._load_m3u_epg_async,
                    args=(epg_urls_from_m3u,),
                    daemon=True,
                ).start()
        except Exception as e:
            logger.error(f"订阅源加载异常: {e}")
            with self._source_load_lock:
                self._source_loading = False
                self._source_load_status = {
                    'loading': False, 'total': 0, 'loaded': 0,
                    'channels': 0, 'message': f'异常: {e}'}

    def _load_m3u_epg_async(self, epg_urls: List[str]):
        """后台加载 M3U 内嵌 EPG（不阻塞订阅源加载完成状态）

        已配置的同一地址（归一化后相同，如直链与代理前缀）直接跳过，
        避免同一份 EPG 被配置源和文件头各下载一次。
        """
        seen = set()
        try:
            parser = getattr(self, '_epg_parser', None)
            sources = parser.get_epg_sources() if parser is not None else []
            configured = {
                normalize_epg_url(s.get('url', '')) for s in (sources or []) if s.get('url')
            }
        except Exception as e:
            logger.debug(f"读取已配置 EPG 源失败，文件头 EPG 照常加载: {e}")
            configured = set()
        for epg_url in epg_urls:
            url_key = normalize_epg_url(epg_url)
            if url_key and (url_key in configured or url_key in seen):
                logger.info(f"M3U 内嵌 EPG 与已配置源相同，跳过重复下载: {redact_url(epg_url)}")
                continue
            if url_key:
                seen.add(url_key)
            try:
                if hasattr(self, '_epg_parser') and self._epg_parser:
                    self._epg_parser.load_single_epg(epg_url)
                else:
                    from core.subscription_manager import SubscriptionManager
                    SubscriptionManager().load_single_epg(epg_url)
            except Exception as epg_e:
                logger.warning(f"后台加载 M3U 内嵌 EPG 失败: {epg_e}")

    def get_source_load_status(self) -> Dict:
        """获取订阅源加载状态"""
        with self._source_load_lock:
            return dict(self._source_load_status)

    def get_all_channels(self) -> List[Dict]:
        if self._main_window:
            # 桌面端以 app_state 的聚合表为准（本地在前、订阅在后、已去重），
            # 服务端的频道下标与界面/播放使用同一顺序。
            from core.application_state import app_state
            channels = app_state.channels
            if not channels:
                model = getattr(self._main_window, 'channel_model', None)
                if model:
                    for i in range(model.rowCount()):
                        ch = model.get_channel(i)
                        if ch:
                            channels.append(ch)
            return channels
        self.reload_if_needed()
        with self._channels_lock:
            return list(self._channels)

    def update_channel(self, idx: int, data: dict) -> bool:
        """线程安全地更新指定索引的频道

        Returns: True 如果更新成功，False 如果索引越界
        """
        with self._channels_lock:
            if 0 <= idx < len(self._channels):
                self._channels[idx].update(data)
                return True
            return False

    def delete_channel(self, idx: int) -> bool:
        """线程安全地删除指定索引的频道

        Returns: True 如果删除成功，False 如果索引越界
        """
        with self._channels_lock:
            if 0 <= idx < len(self._channels):
                self._channels.pop(idx)
            else:
                return False
        # 删掉最后一条频道后，对应本地列表条目也一并移除，避免留下删不掉的空行
        self.prune_empty_local_sources()
        return True

    def add_channel(self, data: dict) -> int:
        """线程安全地添加频道

        Returns: 新频道的索引
        """
        # 本地频道必须有所属本地列表：手动添加没有来源，归默认条目
        if not data.get('source') and not data.get('local_source'):
            data['local_source'] = self._ensure_default_local_source()['local_source_id']
        with self._channels_lock:
            data['id'] = len(self._channels) + 1
            self._channels.append(data)
            return len(self._channels) - 1

    def import_channels(self, channels: List[Dict]) -> int:
        """线程安全地批量导入频道

        Returns: 导入的频道数量
        """
        if any(not c.get('source') and not c.get('local_source') for c in channels):
            default_id = self._ensure_default_local_source()['local_source_id']
            for c in channels:
                if not c.get('source') and not c.get('local_source'):
                    c['local_source'] = default_id
        with self._channels_lock:
            base_id = len(self._channels)
            for i, c in enumerate(channels):
                c.setdefault('id', base_id + i + 1)
            self._channels.extend(channels)
            return len(channels)

    def get_channel_count(self) -> int:
        """线程安全地获取频道数量"""
        with self._channels_lock:
            return len(self._channels)

    def get_channel_model(self):
        if self._main_window and hasattr(self._main_window, 'channel_model'):
            return self._main_window.channel_model
        return None

    def get_config(self) -> Optional[ConfigManager]:
        if self._main_window and hasattr(self._main_window, 'config'):
            return self._main_window.config
        return self._config

    def get_epg_parser(self):
        if self._main_window and hasattr(self._main_window, 'epg_parser'):
            return self._main_window.epg_parser
        return self._epg_parser

    def _init_epg_parser(self):
        """独立模式：初始化 EPG 解析器（使用 SubscriptionManager 单例）

        SubscriptionManager 不依赖 PySide6，可在 Android/无 GUI 环境运行。
        若已配置 EPG 订阅源，则后台加载 EPG 数据。
        """
        try:
            from core.subscription_manager import SubscriptionManager
            sm = SubscriptionManager()
            self._epg_parser = sm
            # 先尝试从缓存加载EPG数据（进程重启后立即可用）
            cache_loaded = False
            try:
                cache_loaded = sm.load_cached_epg_data()
            except Exception as cache_err:
                logger.warning(f"独立模式：加载 EPG 缓存失败: {cache_err}")
            if cache_loaded:
                logger.info("独立模式：EPG缓存加载成功")
            # 若已有 EPG 源则后台加载（下载新数据）
            sources = sm.get_epg_sources() if hasattr(sm, 'get_epg_sources') else []
            if sources:
                # 缓存已加载且有效（未过期、含今日节目）时不再启动下载，
                # 否则每次冷启动都会无条件重下 8MB 文件并解析约 100MB XML。
                if cache_loaded and getattr(sm, '_epg_data', None) and sm.is_epg_valid():
                    logger.info("独立模式：EPG 缓存有效，跳过启动期下载")
                else:
                    logger.info(f"独立模式：检测到 {len(sources)} 个 EPG 源，开始后台加载 EPG 数据")
                    threading.Thread(target=self._load_epg_async, args=(sm,), daemon=True).start()
            else:
                logger.info("独立模式：未配置 EPG 源，跳过 EPG 加载")
        except Exception as e:
            logger.error(f"独立模式初始化 EPG 解析器失败: {e}")

    def _load_epg_async(self, sm):
        """后台加载 EPG 数据"""
        try:
            sm.load_all_epg_data()
        except Exception as e:
            logger.error(f"独立模式后台加载 EPG 失败: {e}")

    def reload_epg(self):
        """重新加载 EPG 数据（添加 EPG 源后调用）

        单飞：已有重载在跑时直接合并本次请求，避免并发重载把同一 EPG
        并行下载多份（实测 1 分钟内同一 URL 被并发下载 6 次）。
        """
        if not self._standalone or not self._epg_parser:
            return False
        with self._epg_reload_lock:
            if self._epg_reloading:
                logger.info("EPG 重载已在进行中，合并本次请求")
                return True
            self._epg_reloading = True

        def _worker():
            try:
                self._load_epg_async(self._epg_parser)
            finally:
                with self._epg_reload_lock:
                    self._epg_reloading = False

        threading.Thread(target=_worker, daemon=True).start()
        return True

    def get_scan_dialog(self):
        if self._main_window and hasattr(self._main_window, '_scan_dialog'):
            return self._main_window._scan_dialog
        return None

    def get_standalone_scanner(self) -> Optional[StandaloneScanner]:
        """获取独立模式扫描器（standalone 模式下可用）"""
        return self._standalone_scanner

    def get_main_window(self):
        return self._main_window

    def is_standalone(self):
        return self._standalone
