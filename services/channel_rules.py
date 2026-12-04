"""频道分类/清洗规则包：运行时获取仓库规则源生成的规则。

来源优先级：
1. 远程规则包（GitHub raw，走 GitHub 加速代理）缓存到用户缓存目录；
2. 安装包内置快照 services/channel_rules_snapshot.py；
3. 空规则（仅在快照也缺失时出现，分类退化为「其他频道」、清洗原样返回）。

远程刷新在后台线程进行，不阻塞界面。规则缺失、损坏或无网络时静默回退，
规则内容调整只需修改 rules/channel_rules.json，由工作流重新生成并提交，无需发版。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import time

try:
    from core.log_manager import global_logger as logger
except Exception:  # pragma: no cover - 无日志模块时退化为标准 logging
    import logging
    logger = logging.getLogger(__name__)

INDEX_URL = 'https://raw.githubusercontent.com/sumingyd/guangyu/main/services/channel_rules.json'
CACHE_FILENAME = 'channel_rules_cache.json'
RETRY_INTERVAL = 6 * 3600
FETCH_TIMEOUT = 8

# 最后一道兜底：快照与缓存都不可用时，保持调用方不崩溃。
_EMPTY_RULES = {'version': 0, 'classifier': {}, 'cleaner': {}}

_lock = threading.RLock()
_state = {
    'rules': None,
    'version': 0,
    'signature': '',
    'last_attempt': 0.0,
    'refreshing': False,
}


def _cache_path() -> str:
    try:
        from utils.app_paths import get_cache_dir
        return os.path.join(get_cache_dir(), CACHE_FILENAME)
    except Exception:
        return os.path.join(os.path.expanduser('~'), '.guangyu_cache', CACHE_FILENAME)


_FLAG_NAMES = {'', 'IGNORECASE'}


def _is_str_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item for item in value)


def _can_compile(pattern, flags='') -> bool:
    if not isinstance(pattern, str) or not pattern or flags not in _FLAG_NAMES:
        return False
    try:
        re.compile(pattern, re.IGNORECASE if flags == 'IGNORECASE' else 0)
        return True
    except re.error:
        return False


def _is_rule_list(value) -> bool:
    if not isinstance(value, list):
        return False
    for item in value:
        if not isinstance(item, dict):
            return False
        if not _can_compile(item.get('pattern')):
            return False
        if not isinstance(item.get('sort_key'), str):
            return False
    return True


def _is_valid(payload) -> bool:
    """结构与正则校验：损坏的远程规则包直接丢弃，回退内置快照。"""
    if not isinstance(payload, dict):
        return False
    version = payload.get('version')
    if not isinstance(version, int) or version <= 0:
        return False
    classifier = payload.get('classifier')
    cleaner = payload.get('cleaner')
    if not isinstance(classifier, dict) or not isinstance(cleaner, dict):
        return False

    if not _is_str_list(classifier.get('provinces')):
        return False
    groups = classifier.get('groups')
    if not isinstance(groups, dict) or not all(
            isinstance(groups.get(key), str) and groups.get(key)
            for key in ('cctv', 'satellite', 'hk_mo_tw', 'paid')):
        return False
    if not isinstance(classifier.get('other_category'), str) or not classifier['other_category']:
        return False
    order = classifier.get('category_order')
    if not isinstance(order, dict) or not _is_str_list(order.get('head')) or not _is_str_list(order.get('tail')):
        return False
    for key in ('cctv', 'hk_mo_tw', 'paid'):
        if not _is_rule_list(classifier.get(key)):
            return False
    if not _is_str_list(classifier.get('satellites')):
        return False
    if not _can_compile(classifier.get('generic_satellite')):
        return False
    province_patterns = classifier.get('province_patterns')
    if not isinstance(province_patterns, list):
        return False
    for entry in province_patterns:
        if not isinstance(entry, dict):
            return False
        if not isinstance(entry.get('province'), str) or not entry['province']:
            return False
        patterns = entry.get('patterns')
        if not isinstance(patterns, list) or not patterns:
            return False
        if not all(_can_compile(pattern) for pattern in patterns):
            return False

    patterns = cleaner.get('patterns')
    flags = cleaner.get('flags')
    if not isinstance(patterns, dict) or not isinstance(flags, dict):
        return False
    for key in ('cctv', 'cctv_spaces', 'brackets', 'spaces'):
        if not _can_compile(patterns.get(key)):
            return False
    for key in ('cctv_4k_rest', 'brackets_keep'):
        if not _can_compile(patterns.get(key), flags.get(key, '')):
            return False
    words = cleaner.get('suffix_words')
    if not isinstance(words, dict):
        return False
    for key in ('latin_quality', 'cjk_quality', 'trailing_single', 'channel'):
        if not _is_str_list(words.get(key)):
            return False
    tokens = cleaner.get('tokens')
    if not isinstance(tokens, dict):
        return False
    for key in ('cctv_prefix', 'cctv_5_plus', 'cctv_4_europe', 'cctv_4_america',
                'cctv_4k', 'europe', 'america', 'brackets_keep_value'):
        if not isinstance(tokens.get(key), str) or not tokens[key]:
            return False
    return True


def _parse_payload(payload):
    if _is_valid(payload):
        return payload
    return None


def _read_rules_file(path: str):
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            return _parse_payload(json.load(handle))
    except Exception:
        return None


def _bundled_rules():
    try:
        from services.channel_rules_snapshot import RULES
        payload = _parse_payload(RULES)
        if payload:
            return payload
    except Exception as exc:
        logger.debug(f'加载内置频道规则快照失败: {exc}')
    return None


def _bundled_version() -> int:
    try:
        from services.channel_rules_snapshot import VERSION
        return int(VERSION)
    except Exception:
        return 0


def _signature_of(payload) -> str:
    """规则版本 + 内容指纹：版本参与缓存签名，内容变化也能让缓存失效。"""
    version = int(payload.get('version', 0) or 0)
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                           separators=(',', ':')).encode('utf-8')
    digest = hashlib.sha1(canonical).hexdigest()[:12]
    return f'{version}:{digest}'


def _install(payload) -> None:
    with _lock:
        if payload['version'] < _state['version']:
            return
        if payload is _state['rules']:
            return
        _state['rules'] = payload
        _state['version'] = payload['version']
        _state['signature'] = _signature_of(payload)


def _write_cache(payload) -> None:
    path = _cache_path()
    directory = os.path.dirname(path)
    try:
        os.makedirs(directory, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=directory, suffix='.tmp', prefix='channel_rules_')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                json.dump(payload, handle, ensure_ascii=False, sort_keys=True,
                          separators=(',', ':'))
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
        logger.debug(f'缓存频道规则失败: {exc}')


def _refresh_worker() -> None:
    try:
        try:
            from utils.http_session import get as http_get
        except Exception as exc:
            logger.debug(f'频道规则刷新不可用（requests 缺失）: {exc}')
            return
        response = http_get(INDEX_URL, timeout=FETCH_TIMEOUT)
        response.raise_for_status()
        payload = _parse_payload(response.json())
        if not payload:
            raise ValueError('远程频道规则为空或格式错误')
        if payload['version'] < _bundled_version():
            raise ValueError('远程频道规则版本低于内置快照')
        _write_cache(payload)
        _install(payload)
        logger.info(f'频道规则已更新，版本 {payload["version"]}')
    except Exception as exc:
        logger.debug(f'刷新远程频道规则失败，继续使用内置快照: {exc}')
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
    thread = threading.Thread(target=_refresh_worker, name='channel-rules-refresh', daemon=True)
    thread.start()


def get_rules() -> dict:
    """返回当前规则包，首次调用时加载并触发后台刷新。"""
    with _lock:
        if _state['rules'] is None:
            bundled = _bundled_rules()
            cached = _read_rules_file(_cache_path())
            # 缓存来自远程，版本可能高于内置快照；低于快照时视为过期。
            if cached is not None and cached['version'] < _bundled_version():
                cached = None
            payload = cached or bundled
            if payload is None:
                logger.warning('频道规则包与内置快照均不可用，分类与清洗将退化为默认行为')
                payload = dict(_EMPTY_RULES)
            _state['rules'] = payload
            _state['version'] = payload['version']
            _state['signature'] = _signature_of(payload)
        rules = _state['rules']
    _maybe_refresh()
    return rules


def get_snapshot() -> tuple:
    """一次性返回 (规则包, 签名)，两者在同一把锁内读取，避免刷新时错位。"""
    get_rules()
    with _lock:
        return _state['rules'], _state['signature']


def get_version() -> int:
    get_rules()
    with _lock:
        return _state['version']


def signature() -> str:
    """供解析缓存判断规则是否变化。"""
    get_rules()
    with _lock:
        return _state['signature']


def force_refresh() -> None:
    """立即在后台刷新一次（设置页/测试可用）。"""
    with _lock:
        _state['last_attempt'] = 0.0
    _maybe_refresh()
