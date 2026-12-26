"""本地列表（多条本地源）的归属与启停纯逻辑。

本地频道的身份沿用既有约定：`source == ''` 即本地频道。额外用一个
`local_source` 字段记录它属于哪条本地源（`local_source_id`），这样
服务端与客户端所有「source 为空即本地」的判断都不需要改语义。

本地源条目形如：
    {'local_source_id': str, 'name': str, 'enabled': bool,
     'kind': str, 'created_at': str}

`kind` 只用于区分来源（import/folder/file/scan/default），不参与展示判断。
旧版本导入、手动添加、扫描自动入库的散装本地频道没有 `local_source`
（或指向已被删除的条目），统一归入默认条目「本地频道」。
"""

import time
import uuid

DEFAULT_LOCAL_SOURCE_ID = 'local-default'
DEFAULT_LOCAL_SOURCE_NAME = '本地频道'


def new_local_source(name: str, kind: str = '') -> dict:
    """新建一条本地源定义（不含频道）。"""
    return {
        'local_source_id': uuid.uuid4().hex[:12],
        'name': str(name or '').strip() or DEFAULT_LOCAL_SOURCE_NAME,
        'enabled': True,
        'kind': str(kind or ''),
        'created_at': time.strftime('%Y-%m-%d %H:%M:%S'),
    }


def default_local_source() -> dict:
    """默认条目：承接旧版本没有归属信息的本地频道。"""
    return {
        'local_source_id': DEFAULT_LOCAL_SOURCE_ID,
        'name': DEFAULT_LOCAL_SOURCE_NAME,
        'enabled': True,
        'kind': 'default',
        'created_at': time.strftime('%Y-%m-%d %H:%M:%S'),
    }


def is_local_channel(channel: dict) -> bool:
    """source 为空即本地频道（与订阅频道区分，保持旧语义）。"""
    return not channel.get('source', '')


def normalize_local_channel_sources(channels: list, sources: list) -> tuple:
    """给没有归属的本地频道补上默认条目，原地修改，返回 (源有改动, 频道有改动)。

    空字符串、缺失字段、指向已删除条目的 `local_source` 都按「无归属」处理。
    """
    known = {
        s.get('local_source_id') for s in sources if s.get('local_source_id')
    }
    pending = [
        c for c in channels
        if is_local_channel(c) and c.get('local_source', '') not in known
    ]
    if not pending:
        return False, False
    default, created = _ensure_default_source(sources)
    for channel in pending:
        channel['local_source'] = default['local_source_id']
    return created, True


def _ensure_default_source(sources: list) -> tuple:
    """确保默认条目存在，返回 (条目, 是否新建)。"""
    for source in sources:
        if source.get('local_source_id') == DEFAULT_LOCAL_SOURCE_ID:
            if not source.get('name'):
                source['name'] = DEFAULT_LOCAL_SOURCE_NAME
            return source, False
    entry = default_local_source()
    sources.append(entry)
    return entry, True


def partition_local_channels(channels: list, sources: list) -> tuple:
    """按条目启用状态把频道分成「可见 / 停用暂存」两份。

    停用条目名下的频道不参与频道列表展示，但数据保留（写缓存时一并落盘）。
    订阅频道与没有归属的本地频道都留在可见列表里。
    """
    enabled = {
        s.get('local_source_id')
        for s in sources
        if s.get('enabled', True) and s.get('local_source_id')
    }
    visible = []
    parked = []
    for channel in channels:
        local_source_id = channel.get('local_source', '')
        if is_local_channel(channel) and local_source_id and local_source_id not in enabled:
            parked.append(channel)
        else:
            visible.append(channel)
    return visible, parked


def count_channels_by_local_source(channels: list) -> dict:
    """统计每条本地源名下的频道数（含停用条目，用于列表展示）。"""
    counts = {}
    for channel in channels:
        if not is_local_channel(channel):
            continue
        local_source_id = channel.get('local_source', '')
        if not local_source_id:
            continue
        counts[local_source_id] = counts.get(local_source_id, 0) + 1
    return counts
