"""台标索引：运行时获取仓库 img/ 的台标名清单。

来源优先级：
1. 远程索引（GitHub raw，走 GitHub 加速代理）缓存到用户缓存目录；
2. 安装包内置快照 services/logo_index_snapshot.py；
3. 最小内置兜底清单，保证匹配器永远不是空的。

远程刷新在后台线程进行，不阻塞频道列表。索引缺失、损坏或无网络时静默回退，
新增台标只需把图片推到仓库，由工作流更新索引，无需发版。
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time

try:
    from core.log_manager import global_logger as logger
except Exception:  # pragma: no cover - 无日志模块时退化为标准 logging
    import logging
    logger = logging.getLogger(__name__)

INDEX_URL = 'https://raw.githubusercontent.com/sumingyd/guangyu/main/services/logo_index.json'
CACHE_FILENAME = 'logo_index_cache.json'
CACHE_TTL = 24 * 3600
RETRY_INTERVAL = 6 * 3600
FETCH_TIMEOUT = 8

EXCLUDED_STEMS = {'已停用'}

# 最后一道兜底：即使内置快照丢失，匹配器也不能是空集合。
_MINIMAL_STEMS = (
    'CCTV1', 'CCTV2', 'CCTV3', 'CCTV4', 'CCTV5', 'CCTV5+', 'CCTV6', 'CCTV7',
    'CCTV8', 'CCTV9', 'CCTV10', 'CCTV11', 'CCTV12', 'CCTV13', 'CCTV14',
    'CCTV15', 'CCTV16', 'CCTV17', 'CGTN', 'CETV1',
    '北京卫视', '东方卫视', '湖南卫视', '浙江卫视', '江苏卫视', '广东卫视',
    '山东卫视', '河南卫视', '湖北卫视', '四川卫视',
)

_lock = threading.RLock()
_state = {
    'stems': None,
    'version': 0,
    'last_attempt': 0.0,
    'refreshing': False,
}


def _cache_path() -> str:
    try:
        from utils.app_paths import get_cache_dir
        return os.path.join(get_cache_dir(), CACHE_FILENAME)
    except Exception:
        return os.path.join(os.path.expanduser('~'), '.guangyu_cache', CACHE_FILENAME)


def _clean_stems(items) -> tuple:
    """去重、去扩展名、剔除非字符串与占位图，保持稳定顺序。"""
    if not isinstance(items, (list, tuple, set, frozenset)):
        return ()
    seen = set()
    stems = []
    for item in items:
        if not isinstance(item, str):
            continue
        stem = item.strip()
        if stem.lower().endswith('.png'):
            stem = stem[:-4].strip()
        if not stem or stem in EXCLUDED_STEMS:
            continue
        key = stem.casefold()
        if key in seen:
            continue
        seen.add(key)
        stems.append(stem)
    return tuple(stems)


def _parse_payload(payload) -> tuple:
    if isinstance(payload, dict):
        for key in ('logos', 'stems', 'items'):
            if key in payload:
                return _clean_stems(payload.get(key))
        return ()
    if isinstance(payload, list):
        return _clean_stems(payload)
    return ()


def _read_index_file(path: str) -> tuple:
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            return _parse_payload(json.load(handle))
    except Exception:
        return ()


def _bundled_stems() -> tuple:
    try:
        from services.logo_index_snapshot import STEMS
        stems = _clean_stems(STEMS)
        if stems:
            return stems
    except Exception as exc:
        logger.debug(f'加载内置台标快照失败: {exc}')
    return ()


def _local_worktree_stems() -> tuple:
    """开发环境把仓库 img/ 里的新图直接并入，免等索引更新。

    安装包内没有 img/ 目录，此函数自然返回空；Android 与 PC 共用同一逻辑。
    """
    try:
        from utils.app_paths import get_legacy_base_dir
        img_dir = os.path.join(get_legacy_base_dir(), 'img')
        if not os.path.isdir(img_dir):
            return ()
        names = []
        for entry in os.listdir(img_dir):
            path = os.path.join(img_dir, entry)
            stem, ext = os.path.splitext(entry)
            if ext.lower() == '.png' and os.path.isfile(path):
                names.append(stem)
        return _clean_stems(names)
    except Exception:
        return ()


def _merge_local(stems: tuple) -> tuple:
    local = _local_worktree_stems()
    if not local:
        return stems
    return _clean_stems(tuple(stems) + tuple(local)) or stems


def _install(stems: tuple) -> None:
    with _lock:
        if stems and tuple(stems) != _state['stems']:
            _state['stems'] = tuple(stems)
            _state['version'] += 1


def _write_cache(stems: tuple) -> None:
    path = _cache_path()
    directory = os.path.dirname(path)
    try:
        os.makedirs(directory, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=directory, suffix='.tmp', prefix='logo_index_')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                json.dump({'version': 1, 'logos': list(stems)}, handle,
                          ensure_ascii=False, separators=(',', ':'))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, path)
        except Exception:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise
    except Exception as exc:
        logger.debug(f'缓存台标索引失败: {exc}')


def _refresh_worker() -> None:
    try:
        try:
            from utils.http_session import get as http_get
        except Exception as exc:
            logger.debug(f'台标索引刷新不可用（requests 缺失）: {exc}')
            return
        response = http_get(INDEX_URL, timeout=FETCH_TIMEOUT)
        response.raise_for_status()
        stems = _parse_payload(response.json())
        if not stems:
            raise ValueError('远程台标索引为空或格式错误')
        _write_cache(stems)
        _install(_merge_local(stems))
        logger.info(f'台标索引已更新，共 {len(stems)} 个台标')
    except Exception as exc:
        logger.debug(f'刷新远程台标索引失败，继续使用内置快照: {exc}')
    finally:
        with _lock:
            _state['refreshing'] = False


def _maybe_refresh() -> None:
    """每次进程启动后尝试刷新一次；失败后 RETRY_INTERVAL 内不再重试。"""
    now = time.time()
    with _lock:
        if _state['refreshing']:
            return
        if now - _state['last_attempt'] < RETRY_INTERVAL:
            return
        _state['last_attempt'] = now
        _state['refreshing'] = True
    thread = threading.Thread(target=_refresh_worker, name='logo-index-refresh', daemon=True)
    thread.start()


def get_stems() -> tuple:
    """返回当前可用台标名（不含扩展名），首次调用时加载并触发后台刷新。"""
    with _lock:
        if _state['stems'] is None:
            cached = _read_index_file(_cache_path())
            base = cached or _bundled_stems() or _MINIMAL_STEMS
            _state['stems'] = _merge_local(base) or _MINIMAL_STEMS
            _state['version'] += 1
        stems = _state['stems']
    _maybe_refresh()
    return stems


def get_index() -> tuple:
    """返回 (台标名元组, 版本号)，版本号变化表示索引已更新。"""
    stems = get_stems()
    with _lock:
        return stems, _state['version']


def signature() -> str:
    """供解析缓存判断索引是否变化。"""
    stems, version = get_index()
    return f'{len(stems)}:{version}'


def force_refresh() -> None:
    """立即在后台刷新一次（设置页/测试可用）。"""
    with _lock:
        _state['last_attempt'] = 0.0
    _maybe_refresh()
