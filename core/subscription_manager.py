import os
import time as _time
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit
from .log_manager import global_logger as logger
from .config_manager import ConfigManager
from utils.singleton import Singleton

# 单个 EPG 源解压后的内容上限（仅用于防御压缩炸弹）。
# 真实 XMLTV 源体积远超 64MB：sumingyd/epg.xml.gz 压缩包 8.6MB，解压后 105MB，
# 旧上限 64MB 会把正常源判为异常，导致 EPG 永远下载失败。
EPG_MAX_BYTES = 256 * 1024 * 1024
EPG_MAX_MB = EPG_MAX_BYTES // (1024 * 1024)

# 同一 EPG URL 下载结果的复用窗口（秒）。重载风暴期间到达的重复请求
# 直接复用刚完成的结果，避免同一个大文件被并行/连续下载多次。
EPG_DOWNLOAD_REUSE_SECONDS = 60

# EPG 缓存格式版本。2 起要求在解析前清空 EpgMatcher 缓存：
# 早期版本在 EPG 为空时被 UI 查询过，负缓存会污染随后的频道表过滤，
# 把 CCTV-1 等频道错误地排除出缓存，必须让旧缓存重下一次。
# 3 起多源合并改为按节目开始时间补齐、channel_sources 里逐条记录节目来源，
# 旧缓存是按「整块先到先得」写的，没有逐条来源与排序，整份重建。
EPG_CACHE_VERSION = 3

# 整次全量加载的总时限（秒）。单个源是 3 次重试 × 每次 120 秒超时再加退避，
# 没有总上限时一个死源就能拖住后面所有源；到点后收尾：已拿到的数据照常发布，
# 没跑完的源按「本轮失败」处理（有上一轮数据就沿用）。
EPG_LOAD_TOTAL_TIMEOUT_SECONDS = 300

# 流式读取 EPG 缓存时的块大小：缓冲区只需容纳"单个频道的节目数组"，
# 不必把整份文件文本（几十 MB）驻留内存。
EPG_CACHE_CHUNK_BYTES = 256 * 1024


class _JsonStreamScanner:
    """按块解码 UTF-8 JSON 文本，逐个 value 交给标准库 JSONDecoder 反序列化。

    只为「缓存文件几十 MB、不想让整份文本和解析树同时驻留」的读取路径服务：
    缓冲区只保留尚未消费的尾部，单个 value 解析完就丢掉它的文本，语法完全
    由 json.JSONDecoder 负责，这里只处理顶层对象的分隔符。
    """

    def __init__(self, fp, chunk_size: int = EPG_CACHE_CHUNK_BYTES):
        import codecs
        import json

        self._fp = fp
        self._decoder = json.JSONDecoder()
        self._decode_error = json.JSONDecodeError
        self._chunk_size = chunk_size
        self._utf8 = codecs.getincrementaldecoder('utf-8')()
        self._buf = ''
        self._pos = 0
        self._eof = False

    def _fill(self) -> bool:
        """读入下一块并接到未消费的尾部；没有新内容时返回 False。"""
        while not self._eof:
            raw = self._fp.read(self._chunk_size)
            if not raw:
                self._eof = True
                text = self._utf8.decode(b'', final=True)
                if not text:
                    return False
            else:
                text = self._utf8.decode(raw, final=False)
                if not text:
                    continue
            tail = self._buf[self._pos:]
            self._pos = 0
            self._buf = tail + text
            return True
        return False

    def _skip_ws(self):
        while True:
            buf = self._buf
            pos = self._pos
            while pos < len(buf) and buf[pos] in ' \t\r\n':
                pos += 1
            self._pos = pos
            if pos < len(buf):
                return
            if not self._fill():
                return

    def peek(self) -> str:
        self._skip_ws()
        if self._pos >= len(self._buf):
            raise ValueError('JSON 提前结束')
        return self._buf[self._pos]

    def consume(self, ch: str):
        if self.peek() != ch:
            raise ValueError(
                f'JSON 结构异常：期望 {ch!r}，实际 {self._buf[self._pos:self._pos + 20]!r}'
            )
        self._pos += 1

    def read_value(self):
        """读一个 JSON 值；被块边界截断时继续读，直到能完整解析。"""
        self._skip_ws()
        while True:
            try:
                value, end = self._decoder.raw_decode(self._buf, self._pos)
            except self._decode_error:
                if not self._fill():
                    raise
                continue
            # 数字（以及 true/false/null）在块边界上可能还没读完：下一个字符仍是
            # 数字/小数点/指数符号时不能当它已经结束，补一块重新解析。
            if not self._eof and self._may_extend_number(end):
                if self._fill():
                    continue
            self._pos = end
            return value

    def _may_extend_number(self, end: int) -> bool:
        buf = self._buf
        if end >= len(buf):
            return True
        ch = buf[end]
        return ch.isdigit() or ch in '.eE+-'

    def read_object(self, expand_keys=()) -> dict:
        """读一个 JSON 对象，结果与 json.load 同构。

        expand_keys 里的键如果值是对象，则逐个 value 反序列化（EPG 缓存的
        epg_data 用它：每个频道的节目数组解析完就放进结果，不必先建成整棵树）。
        """
        self.consume('{')
        obj = {}
        if self.peek() == '}':
            self.consume('}')
            return obj
        expand = frozenset(expand_keys)
        while True:
            key = self.read_value()
            if not isinstance(key, str):
                raise ValueError('JSON 对象的键必须是字符串')
            self.consume(':')
            if key in expand and self.peek() == '{':
                obj[key] = self.read_object()
            else:
                obj[key] = self.read_value()
            nxt = self.peek()
            if nxt == ',':
                self.consume(',')
                continue
            self.consume('}')
            return obj

    def ensure_end(self):
        """顶层对象之后只允许空白，与 json.load 拒绝多余内容的语义保持一致。"""
        self._skip_ws()
        if self._pos < len(self._buf):
            raise ValueError('JSON 末尾存在多余内容')


def normalize_epg_url(url: str) -> str:
    """归一化 EPG 地址，用于判断两个地址是否指向同一份节目单。

    同一份 EPG 常以「直链」与「GitHub 加速代理前缀」两种写法出现
    （如 https://gh-proxy.org/https://example.com/epg.xml.gz），
    内容相同却不归一化就会被当成两个源各下载一次。

    只做不改变内容的归一化：
    - 去掉首尾空白；
    - 剥掉「代理域名/协议前缀」包装（路径本身以 http:// 或 https:// 开头）；
    - 协议与主机名小写、去掉 URL 片段；
    路径与查询参数原样保留：它们决定地址指向的内容，改了就不是同一份。
    """
    u = str(url or '').strip()
    if not u:
        return ''
    # 代理包装形如 https://gh-proxy.org/https://example.com/epg.xml.gz，
    # 解析后真实地址落在 path 里，剥掉包装才能和直链对上（允许嵌套多层）。
    for _ in range(3):
        try:
            parts = urlsplit(u)
        except ValueError:
            return u.lower()
        inner = parts.path.lstrip('/')
        if not inner.lower().startswith(('http://', 'https://')):
            break
        u = inner + (f'?{parts.query}' if parts.query else '')
    try:
        parts = urlsplit(u)
    except ValueError:
        return u.lower()
    if not parts.scheme or not parts.netloc:
        return u.lower()
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path,
                       parts.query, ''))


def _sorted_programs(programs) -> list:
    """按开始时间去重并排序，供同一 EPG 频道 id 下的节目合并使用。"""
    seen = set()
    ordered = []
    for program in programs or []:
        if not isinstance(program, dict):
            continue
        start = program.get('start') or ''
        if start:
            if start in seen:
                continue
            seen.add(start)
        ordered.append(program)
    ordered.sort(key=lambda item: item.get('start') or '')
    return ordered


def merge_source_epg(target: dict, source_data: dict, source_info: dict,
                     supplemented: dict | None = None) -> int:
    """把一个源的节目按开始时间补进 target，先到的源优先。

    - 同一 EPG 频道 id 下，先源的节目整段保留，后源只补时间上缺失的时段；
    - 同一开始时间的节目去重，合并后按开始时间排序；
    - 后源补进来的每条节目在 supplemented 里逐条记下来源
      （{频道: {开始时间: {'name': 源名, 'url': 源地址}}}），
      这样多源合并后的频道不再只有一个笼统的"来源"。

    Args:
        target: 合并目标 {epg 频道 id: [节目]}
        source_data: 本来源的节目 {epg 频道 id: [节目]}
        source_info: 本来源信息 {'name': 源名, 'url': 归一化源地址}
        supplemented: 收集本条来源逐条归属的容器（None 表示不需要）

    Returns:
        本次实际写进 target 的节目条数（含新频道）
    """
    added = 0
    for channel_id, programs in (source_data or {}).items():
        if not programs:
            continue
        existing = target.get(channel_id)
        if not existing:
            merged = _sorted_programs(programs)
            if merged:
                target[channel_id] = merged
                added += len(merged)
            continue
        seen = {p.get('start') for p in existing if isinstance(p, dict)}
        extra = []
        for program in programs:
            if not isinstance(program, dict):
                continue
            start = program.get('start') or ''
            if start:
                if start in seen:
                    continue
                seen.add(start)
            extra.append(program)
            if supplemented is not None and start:
                supplemented.setdefault(channel_id, {})[start] = dict(source_info)
        if extra:
            # 新建列表而不是原地追加：已发布的快照与各源解析结果都还引用着旧列表
            target[channel_id] = _sorted_programs(existing + extra)
            added += len(extra)
    return added


def _retry_pause(seconds: float, deadline: float | None) -> bool:
    """重试前等待；剩余总时限不足时返回 False，调用方应停止重试。"""
    if deadline is not None and deadline - _time.monotonic() <= seconds:
        return False
    _time.sleep(seconds)
    return True


class SubscriptionManager(Singleton):

    def __init__(self):
        if self._initialized:
            return

        self._config = ConfigManager()
        self._epg_data = {}
        # EPG 数据修订号：每内容变化一次自增，用于让 EpgMatcher 的频道索引缓存失效
        self._epg_data_revision = 0
        self._epg_channel_names = {}
        # epg 频道 id -> <icon src>（XMLTV <channel><icon src="..."/></channel>）
        self._epg_channel_icons = {}
        # epg 频道 id -> {'name': EPG源名称, 'url': EPG源地址, ['program_sources': {...}]}
        # 多源合并时先配置的源优先；后源补齐的节目在 program_sources 里逐条记下来源
        # （{开始时间: {'name': 源名, 'url': 源地址}}），没记录的节目归这个频道的主源。
        self._epg_channel_sources = {}
        self._last_epg_update = None
        self._epg_lock = threading.RLock()
        # 最近一次 EPG 加载失败的可读原因（成功时为空串），供上层提示用户
        self._last_epg_error = ''
        self._update_callbacks = []
        # 全量 EPG 加载单飞锁：同一时刻只允许一个 load_all_epg_data 在跑
        self._epg_load_lock = threading.Lock()
        # 合并请求等待正在执行的那次加载，并复用它的结果
        self._epg_load_cond = threading.Condition()
        self._epg_load_running = False
        self._epg_load_result = False
        # 同一 URL 的下载单飞/结果复用表：{url: {'lock': Lock, 'ts': float, 'data': dict|None}}
        self._epg_download_entries = {}
        self._epg_download_guard = threading.Lock()
        # 每个源最近一次解析完成的结果：{url: {'signature': 频道表指纹, 'data': {频道: 节目}}}
        # 条件请求收到 304 时直接复用这里的数据，跳过下载与解析。
        self._epg_source_data = {}
        # 磁盘缓存按来源切好的数据（冷启动时 304 复用），以及它对应的频道表指纹
        self._epg_cached_source_slices = {}
        self._epg_cached_signature = ''
        # EPG 是否正在加载：UI 用它区分「节目单还在加载」与「该频道本来就没有节目单」
        self._epg_loading = False
        # 最近一次 EPG 解析时使用的频道表指纹：解析会按频道表过滤，频道表变了要重解析
        self._epg_filter_signature = ''
        self._initialized = True

    def _get_cache_dir(self) -> str:
        from utils.app_paths import get_cache_dir
        cache_dir = self._config.get_value('General', 'cache_dir', 'cache') or 'cache'
        if not os.path.isabs(cache_dir):
            cache_dir = os.path.join(get_cache_dir(), cache_dir)
        if not os.path.exists(cache_dir):
            os.makedirs(cache_dir, exist_ok=True)
        return cache_dir
    
    def get_playlist_sources(self) -> list:
        """获取所有直播源配置

        Returns:
            直播源列表
        """
        return self._config.load_playlist_sources()
    
    def add_playlist_source(self, url: str, name: str | None = None) -> int:
        """添加新的直播源

        Args:
            url: 直播源URL
            name: 直播源名称（可选）

        Returns:
            新添加的源索引
        """
        sources = self.get_playlist_sources()
        
        if not name:
            name = f"Source {len(sources) + 1}"
        
        new_source = {
            'url': url,
            'name': name,
            'enabled': len(sources) == 0
        }
        
        sources.append(new_source)
        self._config.save_playlist_sources(sources)
        
        logger.info(f"已添加直播源: {name} ({url})")
        return len(sources) - 1
    
    def remove_playlist_source(self, index: int):
        """删除指定索引的直播源

        Args:
            index: 要删除的源索引
        """
        sources = self.get_playlist_sources()
        if 0 <= index < len(sources):
            removed = sources.pop(index)
            
            was_enabled = removed.get('enabled', False)
            if was_enabled and sources:
                sources[0]['enabled'] = True
            
            self._config.save_playlist_sources(sources)
            logger.info(f"已删除直播源: {removed.get('name', 'Unknown')}")
    
    def update_playlist_source(self, index: int, url: str, name: str | None = None):
        """更新指定索引的直播源

        Args:
            index: 要更新的源索引
            url: 新的URL
            name: 新的名称（可选，不传则保留原名）
        """
        sources = self.get_playlist_sources()
        if 0 <= index < len(sources):
            source = sources[index]
            source['url'] = url
            if name:
                source['name'] = name
            self._config.save_playlist_sources(sources)
            logger.info(f"已更新直播源: {source.get('name', 'Unknown')} ({url})")
    
    def update_playlist_source_last_update(self, index: int, timestamp: str):
        """更新指定索引的直播源更新时间

        Args:
            index: 源索引
            timestamp: ISO格式时间字符串
        """
        self._config.update_playlist_source_last_update(index, timestamp)
    
    def set_active_playlist_source(self, index: int):
        """设置指定索引的直播源为当前启用状态

        Args:
            index: 源索引
        """
        self._config.set_active_playlist_source(index)
        source = self.get_active_playlist_source()
        if source:
            logger.info(f"已切换到直播源: {source.get('name', 'Unknown')} ({source.get('url', '')})")
    
    def get_active_playlist_source_index(self) -> int:
        """获取当前启用的直播源索引

        Returns:
            启用源的索引，没有则返回 -1
        """
        return self._config.get_active_playlist_source_index()
    
    def get_active_playlist_source(self) -> dict | None:
        """获取当前启用的直播源

        Returns:
            当前启用的直播源字典，如果没有则返回None
        """
        return self._config.get_active_playlist_source()
    
    def get_epg_sources(self) -> list:
        """获取所有EPG源配置

        Returns:
            EPG源列表
        """
        return self._config.load_epg_sources()

    def get_epg_channel_count(self) -> int:
        """获取EPG数据中的频道数量

        Returns:
            有EPG数据的频道数量
        """
        return len(self._epg_data) if self._epg_data else 0

    def get_epg_program_count(self) -> int:
        """获取EPG数据中的节目总数

        Returns:
            所有频道的节目总数
        """
        if not self._epg_data:
            return 0
        return sum(len(progs) for progs in self._epg_data.values())

    def has_epg_data(self) -> bool:
        """是否有EPG数据

        Returns:
            是否存在任何EPG数据
        """
        return bool(self._epg_data)

    @staticmethod
    def channel_table_signature(channels) -> str:
        """计算频道表指纹：EPG 解析按频道表过滤，指纹用于判断是否需要重新解析。"""
        import hashlib

        digest = hashlib.sha1()
        for channel in channels or []:
            if not isinstance(channel, dict):
                continue
            digest.update(str(channel.get('name', '')).encode('utf-8'))
            digest.update(b'\x1f')
            digest.update(str(channel.get('url', '')).encode('utf-8'))
            digest.update(b'\x1f')
            digest.update(str(channel.get('tvg_id') or '').encode('utf-8'))
            digest.update(b'\x1e')
        return digest.hexdigest()

    def current_channel_table_signature(self) -> str:
        """当前频道表（app_state.channels）的指纹，取不到时返回空串。"""
        try:
            from core.application_state import app_state
            return self.channel_table_signature(app_state.channels)
        except Exception as e:
            logger.debug(f"计算频道表指纹失败: {e}")
            return ''

    def get_epg_filter_signature(self) -> str:
        """最近一次 EPG 解析所用的频道表指纹。"""
        return getattr(self, '_epg_filter_signature', '') or ''

    def _record_epg_filter_signature(self):
        """记录本次 EPG 数据是按哪份频道表解析的（写入缓存，重启后仍可判断）。"""
        signature = self.current_channel_table_signature()
        with self._epg_lock:
            self._epg_filter_signature = signature
        return signature

    def _bump_epg_data_revision(self) -> int:
        """EPG 数据内容变化后递增修订号，保证频道索引缓存不会复用旧数据的索引。"""
        with self._epg_lock:
            self._epg_data_revision = getattr(self, '_epg_data_revision', 0) + 1
            return self._epg_data_revision

    def _epg_matcher_index_key(self, kind: str) -> tuple:
        """频道索引缓存键：用途 + EPG 数据修订号 + 解析所用频道表指纹。

        三个维度任一变化都视为失效：用途不同的索引内容不同（频道名全表 /
        仅保留频道的表 / 台标回退表），修订号覆盖缓存重载与 EPG 更新，
        频道表指纹覆盖按新频道表重新解析。
        """
        return (kind, getattr(self, '_epg_data_revision', 0), self.get_epg_filter_signature())

    def is_epg_loading(self) -> bool:
        """EPG 是否正在加载（供 UI 区分「加载中」与「本来就没有节目单」）"""
        return bool(getattr(self, '_epg_loading', False))

    def _set_epg_loading(self, loading: bool):
        with self._epg_lock:
            self._epg_loading = bool(loading)

    def _epg_validators_path(self, epg_url: str) -> str:
        """每个 EPG 源的条件请求指纹文件（与该源的缓存内容一起落盘）"""
        import hashlib
        try:
            cache_dir = self._get_cache_dir()
        except Exception as e:
            logger.debug(f"取EPG缓存目录失败，本次不带条件请求: {e}")
            return ''
        digest = hashlib.md5(epg_url.encode('utf-8')).hexdigest()[:16]
        return os.path.join(cache_dir, f'epg_{digest}.http.json')

    def _epg_reusable_snapshot(self, epg_url: str, signature: str) -> dict | None:
        """304 时可以复用的该源解析结果，取不到返回 None。

        两种情况可用：
        - 本次进程内已经解析过该源，且频道表指纹没变；
        - 刚启动时内存里没有，但磁盘缓存已按来源切好（见 _index_cached_source_slices），
          且缓存也是按同一份频道表过滤的。

        都取不到时调用方不能再发条件请求，否则会收到 304 却无数据可用。
        """
        if not epg_url or not signature:
            return None
        entry = (getattr(self, '_epg_source_data', None) or {}).get(epg_url) or {}
        data = entry.get('data') or {}
        if data and entry.get('signature') == signature:
            return data
        if getattr(self, '_epg_cached_signature', '') != signature:
            return None
        cached = (getattr(self, '_epg_cached_source_slices', None) or {}).get(epg_url) or {}
        return cached or None

    def _split_epg_by_source(self) -> tuple[dict, dict]:
        """把当前合并数据按来源切开，返回 ({源地址: {频道: 节目}}, {源地址: {频道: 台标}})。

        合并后同一个频道可能同时含多个源的节目：channel_sources 里逐条记过来源的
        节目按记录归属，其余归该频道的主源。某个源本轮失败时靠它沿用它上一轮的
        数据，冷启动时的条件请求 304 也靠它复用按来源切好的片子。
        """
        with self._epg_lock:
            merged = dict(self._epg_data)
            sources = dict(getattr(self, '_epg_channel_sources', {}) or {})
            icons = dict(self._epg_channel_icons)
        data_slices: dict = {}
        icon_slices: dict = {}
        for channel_id, programs in merged.items():
            entry = sources.get(channel_id) or {}
            primary_url = entry.get('url') or ''
            per_program = entry.get('program_sources') or {}
            if not primary_url and not per_program:
                continue
            by_url: dict = {}
            for program in programs or []:
                if not isinstance(program, dict):
                    continue
                start = program.get('start') or ''
                url = ((per_program.get(start) or {}).get('url') or primary_url) if start else primary_url
                if url:
                    by_url.setdefault(url, []).append(program)
            icon = icons.get(channel_id) or ''
            for url, items in by_url.items():
                data_slices.setdefault(url, {})[channel_id] = items
                if icon:
                    icon_slices.setdefault(url, {}).setdefault(channel_id, icon)
        return data_slices, icon_slices

    def _index_cached_source_slices(self):
        """把缓存里的合并数据按来源切好，供冷启动时的条件请求 304 复用。

        逐源发布快照会改写内存里的合并表，所以这里在加载缓存时一次性切好，
        后续再逐源合并也不会影响它。
        """
        slices, _icons = self._split_epg_by_source()
        with self._epg_lock:
            self._epg_cached_source_slices = slices
            self._epg_cached_signature = self.get_epg_filter_signature()

    def _merge_source_data(self, merged_data: dict, merged_sources: dict,
                           source_data: dict, source_info: dict) -> tuple[int, int]:
        """把一个源的节目按开始时间补齐进合并表，并逐条记录节目来源。

        先配置的源优先：同一 EPG 频道 id 下，后源只补时间上缺失的时段，
        同一开始时间的节目不重复计入，合并结果按开始时间排序。

        Returns:
            (新增频道数, 写进合并表的节目条数)
        """
        supplemented: dict = {}
        added = merge_source_epg(merged_data, source_data, source_info, supplemented)
        new_channels = 0
        for channel_id in (source_data or {}):
            if channel_id in merged_sources or channel_id not in merged_data:
                continue
            merged_sources[channel_id] = dict(source_info)
            new_channels += 1
        for channel_id, per_start in supplemented.items():
            entry = dict(merged_sources.get(channel_id) or {})
            existing = dict(entry.get('program_sources') or {})
            existing.update(per_start)
            entry['program_sources'] = existing
            merged_sources[channel_id] = entry
        return new_channels, added

    def _remember_epg_source_data(self, epg_url: str, signature: str, data: dict):
        """记住单个源的解析结果，供下次条件请求收到 304 时复用"""
        if not epg_url or not data:
            return
        with self._epg_lock:
            if not isinstance(getattr(self, '_epg_source_data', None), dict):
                self._epg_source_data = {}
            self._epg_source_data[epg_url] = {'signature': signature, 'data': data}

    def _publish_epg_snapshot(self, merged_data: dict, merged_sources: dict,
                              loading: bool):
        """发布一份 EPG 快照并通知 UI 重绘。

        多源合并时每合并完一个源就发布一次：用户先看到第一个源的节目单，
        不必等全部源解析完。快照做浅拷贝，避免边发布边被后续源改写。
        """
        with self._epg_lock:
            self._epg_data = dict(merged_data)
            self._epg_channel_sources = dict(merged_sources)
            # 只保留本轮实际有节目数据的频道台标
            self._epg_channel_icons = {
                cid: src for cid, src in self._epg_channel_icons.items()
                if cid in merged_data
            }
            self._last_epg_update = datetime.now()
            self._epg_loading = bool(loading)
            self._epg_data_revision = getattr(self, '_epg_data_revision', 0) + 1
        self._clear_epg_matcher_cache()
        self._notify_update_callbacks()

    
    def add_epg_source(self, url: str, name: str | None = None) -> int:
        """添加新的EPG源

        已有地址归一化后相同的源时不再重复添加，直接返回已有索引
        （代理前缀不同但指向同一份 EPG 的地址视为同一个源）。

        Args:
            url: EPG源URL
            name: EPG源名称（可选）

        Returns:
            新添加的源索引（重复时为已有源索引）
        """
        sources = self.get_epg_sources()
        target = normalize_epg_url(url)
        for index, source in enumerate(sources):
            if target and normalize_epg_url(source.get('url', '')) == target:
                logger.info(f"EPG源已存在（地址归一化后相同），跳过重复添加: {url}")
                return index
        
        if not name:
            name = f"EPG {len(sources) + 1}"
        
        new_source = {
            'url': url,
            'name': name
        }
        
        sources.append(new_source)
        self._config.save_epg_sources(sources)
        
        logger.info(f"已添加EPG源: {name} ({url})")
        return len(sources) - 1
    
    def remove_epg_source(self, index: int):
        """删除指定索引的EPG源

        Args:
            index: 要删除的源索引
        """
        sources = self.get_epg_sources()
        if 0 <= index < len(sources):
            removed = sources.pop(index)
            self._config.save_epg_sources(sources)
            logger.info(f"已删除EPG源: {removed.get('name', 'Unknown')}")
    
    def update_epg_source(self, index: int, url: str, name: str | None = None):
        """更新指定索引的EPG源

        Args:
            index: 要更新的源索引
            url: 新的URL
            name: 新的名称（可选，不传则保留原名）
        """
        sources = self.get_epg_sources()
        if 0 <= index < len(sources):
            source = sources[index]
            source['url'] = url
            if name:
                source['name'] = name
            self._config.save_epg_sources(sources)
            logger.info(f"已更新EPG源: {source.get('name', 'Unknown')} ({url})")

    def update_epg_source_last_update(self, index: int, timestamp: str):
        """更新指定索引EPG源的更新时间

        Args:
            index: 源索引
            timestamp: ISO格式时间字符串
        """
        self._config.update_epg_source_last_update(index, timestamp)
    
    def load_all_epg_data(self, status_callback=None, force_download: bool = False) -> bool:
        """加载所有EPG源的数据（单飞：并发请求合并到正在执行的那一次）

        同一时刻只允许一个全量加载任务；重载风暴期间到达的重复请求直接返回，
        由正在执行的任务完成结果，避免同一 EPG 文件被并行下载多份。

        force_download=True 时跳过「同一 URL 60 秒内复用解析结果」的短路，
        强制按当前频道表重新下载并过滤（频道表变化后需要重新解析时使用）。
        """
        if not self._epg_load_lock.acquire(blocking=False):
            logger.info("已有 EPG 全量加载在进行中，本次请求合并等待其完成")
            if status_callback:
                status_callback("EPG 正在加载中，等待其完成")
            cond = getattr(self, '_epg_load_cond', None)
            if cond is None:
                cond = threading.Condition()
                self._epg_load_cond = cond
            deadline = _time.time() + 300
            with cond:
                while (self._epg_load_lock.locked()
                       or getattr(self, '_epg_load_running', False)):
                    remaining = deadline - _time.time()
                    if remaining <= 0:
                        logger.warning("等待 EPG 全量加载完成超时，本次请求返回失败")
                        return False
                    # 释放条件锁，让执行线程可以通知完成
                    cond.wait(min(remaining, 0.2))
                return bool(getattr(self, '_epg_load_result', False))
        result = False
        cond = getattr(self, '_epg_load_cond', None)
        if cond is None:
            cond = threading.Condition()
            self._epg_load_cond = cond
        with cond:
            self._epg_load_running = True
            self._epg_load_result = False
        try:
            result = self._load_all_epg_data_inner(
                status_callback, force_download=force_download
            )
            return result
        finally:
            with cond:
                self._epg_load_result = bool(result)
                self._epg_load_running = False
                cond.notify_all()
            self._epg_load_lock.release()

    def _load_all_epg_data_inner(self, status_callback=None, force_download: bool = False) -> bool:
        """加载所有EPG源的数据，多源按节目时间补齐

        先配置的源优先：同一 EPG 频道 id 下，后源只补先源没有的时段，
        合并结果按开始时间排序，并逐条记下每条节目来自哪个源。

        每合并完一个源就发布一次快照并通知 UI 重绘，用户先看到第一个源的
        节目单，不必等全部源下载解析完。某个源本轮失败时沿用它上一轮的节目
        与台标，不会因为别的源成功就把这个源的数据静默丢掉。

        整次加载受 EPG_LOAD_TOTAL_TIMEOUT_SECONDS 总时限约束：到点即收尾，
        已拿到的数据照常发布，没跑完的源按本轮失败处理（有上一轮数据就沿用）。
        """
        sources = self.get_epg_sources()
        
        if not sources:
            logger.warning("没有配置任何EPG源")
            if status_callback:
                status_callback("没有配置任何EPG源")
            return False

        # 冷启动首次刷新时内存里没有数据：先读磁盘缓存，
        # 这样条件请求收到 304 时可以直接复用，不必重新下载解析整份 XML
        self._set_epg_loading(True)
        if not force_download and not self.has_epg_data():
            try:
                self.load_cached_epg_data()
            except Exception as e:
                logger.debug(f"EPG首次刷新前读取缓存失败（不影响下载）: {e}")

        merged_data = {}
        merged_sources = {}
        total_sources = len(sources)
        failed_sources = 0
        failed_reasons = []
        # 归一化地址去重：配置里同一份 EPG 以直链和代理前缀各存一条时只下载一次
        seen_urls = set()
        # 上一轮的合并数据按来源切好：某个源本轮失败时直接沿用它自己的那一片
        prev_by_source, prev_icons_by_source = self._split_epg_by_source()
        # 本轮重新收集台标；全部源失败时恢复旧台标，避免网络抖动把可用台标清空
        with self._epg_lock:
            old_icons = dict(self._epg_channel_icons)
            self._epg_channel_icons = {}
        deadline = _time.monotonic() + EPG_LOAD_TOTAL_TIMEOUT_SECONDS
        # 本轮是否至少有一个源取到了新数据。全部失败时沿用"保留现有缓存并报失败"，
        # 不能把"沿用上次数据"当成加载成功。
        any_fresh = False
        reused_sources = []
        # 还没有任何源成功时先不沿用：此时还分不清本轮会不会全部失败
        pending_stale = []

        def _reuse_last_round(source_name, url_key, reason):
            """某个源本轮失败时沿用其上一轮的节目与台标，返回补进合并表的数量。"""
            echo = prev_by_source.get(url_key) or {}
            if not echo:
                logger.warning(f"EPG源本轮失败，上一轮也没有该源的数据可用: {source_name} - {reason}")
                if status_callback:
                    status_callback(f"EPG源 {source_name} 本轮失败，无上次数据可用（{reason}）")
                return 0, 0
            new_channels, added = self._merge_source_data(
                merged_data, merged_sources, echo,
                {'name': source_name, 'url': url_key},
            )
            icons = prev_icons_by_source.get(url_key) or {}
            with self._epg_lock:
                for channel_id in echo:
                    icon_src = icons.get(channel_id)
                    if icon_src:
                        self._epg_channel_icons.setdefault(channel_id, icon_src)
            reused_sources.append(source_name)
            logger.warning(
                f"EPG源本轮失败，沿用上次数据: {source_name}"
                f"（{len(echo)} 个频道，新增 {new_channels} 个频道 / {added} 条节目） - {reason}"
            )
            if status_callback:
                status_callback(f"EPG源 {source_name} 本轮失败，沿用上次数据（{len(echo)} 个频道）")
            return new_channels, added

        try:
            for i, source in enumerate(sources):
                source_name = source.get('name', '') or source.get('url', '')
                url_key = normalize_epg_url(source.get('url', ''))
                if url_key and url_key in seen_urls:
                    logger.info(
                        f"EPG源地址归一化后重复，跳过重复下载: "
                        f"{source.get('name', '')} ({source.get('url', '')[:80]})"
                    )
                    continue
                if url_key:
                    seen_urls.add(url_key)
                if status_callback:
                    status_callback(f"正在加载EPG源 {i+1}/{total_sources}: {source.get('name', '')}")

                data = None
                reason = ''
                if deadline - _time.monotonic() <= 0:
                    reason = f'已到本次加载总时限({EPG_LOAD_TOTAL_TIMEOUT_SECONDS}s)，未加载'
                    logger.warning(f"EPG源未加载: {source_name} - {reason}")
                else:
                    try:
                        data = (self._load_single_epg(source['url'], force_download=True,
                                                      deadline=deadline)
                                if force_download else
                                self._load_single_epg(source['url'], deadline=deadline))
                    except Exception as e:
                        data = None
                        reason = f'异常 {e}'
                        logger.error(f"加载EPG源异常: {source.get('name', '')} - {str(e)}")
                    if not data:
                        reason = reason or (self._last_epg_error or '源无可用数据')
                        logger.warning(f"EPG源加载失败或无数据: {source.get('name', '')} - {reason}")

                if not data:
                    failed_sources += 1
                    failed_reasons.append(f"{source_name}: {reason}")
                    if any_fresh:
                        new_channels, added = _reuse_last_round(source_name, url_key, reason)
                        if new_channels or added:
                            self._publish_epg_snapshot(merged_data, merged_sources, loading=True)
                    else:
                        pending_stale.append((source_name, url_key, reason))
                    continue

                # 本轮第一个成功的源：先把之前失败的源按原顺序沿用上一轮数据，
                # 保持"先配置的源优先"的合并顺序不被成功/失败的先后打乱
                if not any_fresh and pending_stale:
                    for stale_name, stale_url, stale_reason in pending_stale:
                        _reuse_last_round(stale_name, stale_url, stale_reason)
                    pending_stale = []
                any_fresh = True

                source_info = {
                    'name': source.get('name', '') or source['url'],
                    'url': url_key or source['url'],
                }
                new_channels, added = self._merge_source_data(
                    merged_data, merged_sources, data, source_info
                )
                logger.info(
                    f"成功加载EPG源: {source.get('name', '')}, 包含 {len(data)} 个频道, "
                    f"新增 {new_channels} 个频道, 补入 {added} 条节目"
                )
                self.update_epg_source_last_update(i, datetime.now().isoformat())
                # 每合并完一个源就发布一次：用户先看到第一个源的节目单
                if new_channels or added:
                    self._publish_epg_snapshot(merged_data, merged_sources, loading=True)

            # 一个源都没成功：保留现有内存/磁盘缓存，避免网络异常把本地 EPG 清空
            if not any_fresh:
                detail = '；'.join(failed_reasons) if failed_reasons else '未知原因'
                logger.warning(f"所有EPG源均加载失败({failed_sources}/{total_sources})，保留现有EPG缓存: {detail}")
                with self._epg_lock:
                    self._epg_channel_icons = old_icons
                    existing_channels = len(self._epg_data)
                if status_callback:
                    status_callback(f"EPG加载失败（{detail}），继续使用缓存数据（{existing_channels} 个频道）")
                return False

            # 发布最终快照（加载状态一并置为结束）
            self._publish_epg_snapshot(merged_data, merged_sources, loading=False)

            total_channels = len(merged_data)
            total_programs = sum(len(progs) for progs in merged_data.values())
            stale_note = ''
            if reused_sources:
                stale_note = (
                    f"，{len(reused_sources)} 个源本轮失败沿用上次数据"
                    f"（{'、'.join(reused_sources)}）"
                )

            logger.info(
                f"EPG数据加载完成: 共 {total_sources} 个源, {total_channels} 个频道, "
                f"{total_programs} 个节目{stale_note}"
            )

            if status_callback:
                status_callback(
                    f"EPG数据加载完成: {total_channels} 个频道, {total_programs} 个节目{stale_note}"
                )

            self._record_epg_filter_signature()
            self._save_epg_cache(merged_data)

            return len(merged_data) > 0
        finally:
            self._set_epg_loading(False)
            # 已删除的源不再占用复用表
            configured = {
                normalize_epg_url(s.get('url', '')) for s in sources if s.get('url')
            }
            with self._epg_lock:
                if isinstance(getattr(self, '_epg_source_data', None), dict):
                    self._epg_source_data = {
                        url: entry for url, entry in self._epg_source_data.items()
                        if url in configured
                    }
    
    def reload_single_epg_source(self, index: int, status_callback=None) -> bool:
        """增量重载单个EPG源，依次替补

        Args:
            index: 要重载的源索引
            status_callback: 状态回调函数

        Returns:
            是否成功
        """
        sources = self.get_epg_sources()
        if not (0 <= index < len(sources)):
            if status_callback:
                status_callback("无效的EPG源索引")
            return False
        
        source = sources[index]
        
        if status_callback:
            status_callback(f"正在更新EPG源: {source.get('name', '')}")

        self._set_epg_loading(True)
        try:
            data = self._load_single_epg(source['url'])
            
            if not data:
                reason = self._last_epg_error or '源无可用数据'
                logger.warning(f"EPG源增量加载失败或无数据: {source.get('name', '')} - {reason}")
                if status_callback:
                    status_callback(f"EPG源加载失败: {source.get('name', '')}（{reason}）")
                return False
            
            with self._epg_lock:
                source_info = {
                    'name': source.get('name', '') or source.get('url', ''),
                    'url': normalize_epg_url(source.get('url', '')) or source.get('url', ''),
                }
                new_channels, added = self._merge_source_data(
                    self._epg_data, self._epg_channel_sources, data, source_info
                )
                
                self._last_epg_update = datetime.now()
                self._bump_epg_data_revision()
            self._clear_epg_matcher_cache()
            self._record_epg_filter_signature()
            
            total_channels = len(self._epg_data)
            total_programs = sum(len(progs) for progs in self._epg_data.values())
            
            logger.info(f"EPG源增量更新成功: {source.get('name', '')}, 包含 {len(data)} 个频道, 新增 {new_channels} 个频道, 补入 {added} 条节目, 合计 {total_channels} 个频道, {total_programs} 个节目")
            self.update_epg_source_last_update(index, datetime.now().isoformat())
            
            if status_callback:
                status_callback(f"EPG源更新完成: {total_channels} 个频道, {total_programs} 个节目")
            
            with self._epg_lock:
                epg_snapshot = dict(self._epg_data)
            self._save_epg_cache(epg_snapshot)
            self._notify_update_callbacks()

            return True

        except Exception as e:
            logger.error(f"EPG源增量重载异常: {source.get('name', '')} - {str(e)}")
            return False
        finally:
            self._set_epg_loading(False)
    
    def load_single_epg(self, epg_url: str, status_callback=None) -> bool:
        """加载单个EPG源的数据并合并到现有数据中（用于从M3U文件的tvg-url等场景）

        同一个频道只保留已有数据，新源仅补充不存在的频道。

        Args:
            epg_url: EPG源URL
            status_callback: 状态回调函数

        Returns:
            是否成功加载
        """
        if not epg_url:
            logger.warning("EPG URL未设置")
            if status_callback:
                status_callback("EPG URL未设置")
            return False

        if status_callback:
            status_callback("正在下载EPG数据...")

        self._set_epg_loading(True)
        try:
            data = self._load_single_epg(epg_url)

            if data:
                with self._epg_lock:
                    source_info = {
                        'name': epg_url,
                        'url': normalize_epg_url(epg_url) or epg_url,
                    }
                    new_channels, added = self._merge_source_data(
                        self._epg_data, self._epg_channel_sources, data, source_info
                    )
                    self._last_epg_update = datetime.now()
                    self._bump_epg_data_revision()
                self._clear_epg_matcher_cache()
                self._record_epg_filter_signature()

                total_channels = len(data)
                total_programs = sum(len(progs) for progs in data.values())

                logger.info(f"EPG补充源加载成功: {total_channels} 个频道, {total_programs} 个节目, 新增 {new_channels} 个频道, 补入 {added} 条节目")

                if status_callback:
                    status_callback(f"EPG数据加载成功: {total_channels} 个频道")

                with self._epg_lock:
                    epg_snapshot = dict(self._epg_data)
                self._save_epg_cache(epg_snapshot)
                if new_channels or added:
                    self._notify_update_callbacks()

                return True
            else:
                reason = self._last_epg_error or '源无可用数据'
                logger.warning(f"EPG补充源数据为空: {epg_url} - {reason}")
                if status_callback:
                    status_callback(f"EPG数据为空（{reason}）")
                return False

        except Exception as e:
            logger.error(f"加载EPG补充源失败: {e}")
            if status_callback:
                status_callback(f"加载失败: {e}")
            return False
        finally:
            self._set_epg_loading(False)
    
    def _load_single_epg(self, epg_url: str, force_download: bool = False,
                         deadline: float | None = None) -> dict:
        """加载单个EPG源的数据（同一 URL 单飞 + 结果复用）

        - 同一 URL 同时只允许一个下载+解析任务；
        - 重载期间到达的重复请求等待在途任务结束，并复用其刚完成的结果，
          避免同一个 8MB EPG 被并行下载、并行解析多份。
        - force_download=True 时跳过结果复用，按当前频道表重新下载解析
          （频道表变化后旧结果已被旧的过滤规则裁剪过，复用会漏频道）。

        失败时把可读原因写入 self._last_epg_error，供上层向用户展示真实原因。

        Args:
            epg_url: EPG源URL
            force_download: 是否强制重新下载解析
            deadline: 整次加载的总时限（time.monotonic 时间戳）；到点后不再重试，
                单次请求超时也会被压到剩余时间里

        Returns:
            EPG数据字典
        """
        if not epg_url:
            self._last_epg_error = '未配置EPG地址'
            return {}

        # 单飞/复用表与条件请求指纹都按归一化地址做键：直链与代理前缀写法
        # 指向同一份内容，必须共用一条在途任务和一份 ETag。
        url_key = normalize_epg_url(epg_url) or epg_url
        with self._epg_download_guard:
            entry = self._epg_download_entries.get(url_key)
            if entry is None:
                entry = {'lock': threading.Lock(), 'ts': 0.0, 'data': None}
                self._epg_download_entries[url_key] = entry

        lock = entry['lock']
        if not lock.acquire(blocking=False):
            # 已有同 URL 下载在跑：等待其结束并直接复用结果（不再重复下载）
            logger.info(f"EPG 下载已在进行中，等待复用其结果: {epg_url}")
            with lock:
                pass
            data = entry['data']
            return dict(data) if data else {}

        try:
            age = _time.time() - entry['ts']
            if not force_download and entry['data'] is not None and age < EPG_DOWNLOAD_REUSE_SECONDS:
                logger.info(f"复用 {age:.0f}s 内的 EPG 下载结果，跳过重复下载: {epg_url}")
                return dict(entry['data'])
            # 有可复用的解析结果时才发条件请求，避免收到 304 却没有内容可用
            signature = self.current_channel_table_signature()
            reusable = self._epg_reusable_snapshot(url_key, signature)
            data = self._download_single_epg(epg_url, reusable=reusable,
                                             signature=signature, cache_key=url_key,
                                             deadline=deadline)
            if data:
                entry['data'] = data
                entry['ts'] = _time.time()
            return data
        finally:
            lock.release()

    def _epg_request_options(self) -> tuple[int, bool]:
        """EPG 下载用的超时与证书校验。

        超时取「设置 → 网络 → 连接 → EPG 下载超时」（Network.epg_timeout，
        缺省 120s）；证书校验取同页「下载时校验 TLS 证书」（Network.ssl_verify，
        缺省校验）。两者都在每次下载时读，改完立即对下一次下载生效。
        """
        timeout = 120
        verify = True
        config = getattr(self, '_config', None)
        if config is None:
            return timeout, verify
        try:
            raw = config.get_value('Network', 'epg_timeout', '120')
            timeout = int(float(str(raw).strip())) if str(raw).strip() else 120
            if timeout <= 0:
                timeout = 120
        except (TypeError, ValueError):
            timeout = 120
        try:
            verify = str(
                config.get_value('Network', 'ssl_verify', 'true')
            ).strip().lower() != 'false'
        except Exception as e:  # noqa: BLE001
            logger.debug(f"读取下载证书校验设置失败，按校验处理: {e}")
        return timeout, verify

    def _download_single_epg(self, epg_url: str, reusable: dict | None = None,
                             signature: str = '', cache_key: str = '',
                             deadline: float | None = None) -> dict:
        """实际执行单个 EPG 源的下载与解析（调用方需持该 URL 的单飞锁）

        落盘的 ETag / Last-Modified 会作为条件请求头发出去：服务端回 304 时
        直接返回 reusable（上次的解析结果），跳过下载与解析。

        Args:
            epg_url: EPG源URL（实际请求用的地址，保留用户写的代理前缀）
            reusable: 304 时可复用的解析结果；为 None 时不发条件请求
            signature: reusable 对应的频道表指纹
            cache_key: 缓存与指纹使用的归一化地址，缺省按 epg_url 归一化
            deadline: 整次加载的总时限（time.monotonic 时间戳）。到点后不再重试、
                不等待退避，单次请求超时也压到剩余时间里，避免一个死源拖住后续源
        """
        if not epg_url:
            self._last_epg_error = '未配置EPG地址'
            return {}

        if not signature:
            signature = self.current_channel_table_signature()
        cache_key = cache_key or normalize_epg_url(epg_url) or epg_url

        import requests
        from utils import http_cache
        from utils.http_session import get as _http_get

        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': '*/*'
        }

        meta_path = self._epg_validators_path(cache_key)
        validators = http_cache.read_meta(meta_path) if reusable else {}
        conditional = http_cache.conditional_headers(validators)

        max_retries = 3
        attempts = 0
        last_error = None
        epg_timeout, epg_verify = self._epg_request_options()
        for attempt in range(1, max_retries + 1):
            attempts = attempt
            request_timeout = epg_timeout
            if deadline is not None:
                remaining = deadline - _time.monotonic()
                if remaining <= 0:
                    self._last_epg_error = f'已到本次加载总时限({EPG_LOAD_TOTAL_TIMEOUT_SECONDS}s)'
                    logger.warning(f"EPG下载已超出本次加载总时限，停止重试: {epg_url}")
                    break
                request_timeout = max(1, min(epg_timeout, int(remaining)))
            try:
                logger.info(f"正在下载EPG数据: {epg_url}" + (f" (第{attempt}次尝试)" if attempt > 1 else ""))
                # 标量超时：连接与读取各自最多 request_timeout 秒（http_session 统一按标量处理）
                response = _http_get(epg_url, timeout=request_timeout,
                                     headers={**headers, **conditional},
                                     allow_redirects=True, stream=True,
                                     verify=epg_verify)
                with response:
                    if http_cache.is_not_modified(response):
                        if reusable:
                            logger.info(
                                f"EPG源内容未变化(304)，复用上次解析结果"
                                f"（{len(reusable)} 个频道），跳过下载与解析: {epg_url}"
                            )
                            self._last_epg_error = ''
                            return reusable
                        # 手上没有可复用的数据：去掉条件头重新请求一次完整内容
                        logger.warning(f"EPG源返回304但没有可复用数据，改为无条件重新下载: {epg_url}")
                        conditional = {}
                        if attempt < max_retries:
                            continue
                        self._last_epg_error = '服务端返回304但没有可复用数据'
                        return {}
                    response.raise_for_status()

                    declared = response.headers.get('Content-Length', '')
                    if declared.isdigit() and int(declared) > EPG_MAX_BYTES:
                        self._last_epg_error = f"文件过大({int(declared) / 1048576:.1f}MB，上限{EPG_MAX_MB}MB)"
                        logger.error(f"EPG文件过大({declared}字节)，已跳过: {epg_url}")
                        return {}

                    buf = bytearray()
                    for chunk in response.iter_content(64 * 1024):
                        if not chunk:
                            continue
                        buf.extend(chunk)
                        if len(buf) > EPG_MAX_BYTES:
                            self._last_epg_error = f"文件超过{EPG_MAX_MB}MB上限"
                            logger.error(f"EPG文件超过 {EPG_MAX_BYTES} 字节上限，已中止下载: {epg_url}")
                            return {}
                        # 服务器一点一点往回吐时单次 socket 超时拦不住，按总时限兜底
                        if deadline is not None and _time.monotonic() > deadline:
                            self._last_epg_error = f'已到本次加载总时限({EPG_LOAD_TOTAL_TIMEOUT_SECONDS}s)'
                            logger.warning(f"EPG下载已超出本次加载总时限，已中止: {epg_url}")
                            return {}
                    content = bytes(buf)
                    downloaded_size = len(content)

                    content_encoding = response.headers.get('Content-Encoding', '')
                    url_is_gz = epg_url.lower().endswith('.gz')
                    already_decompressed = 'gzip' in content_encoding.lower()
                    if url_is_gz and not already_decompressed and len(content) >= 2 and content[0] == 0x1f and content[1] == 0x8b:
                        import gzip
                        from io import BytesIO
                        with gzip.GzipFile(fileobj=BytesIO(content)) as f:
                            # 解压同样设上限，防御压缩炸弹
                            content = f.read(EPG_MAX_BYTES + 1)
                        if len(content) > EPG_MAX_BYTES:
                            self._last_epg_error = f"解压后{len(content) / 1048576:.1f}MB，超过{EPG_MAX_MB}MB上限"
                            logger.error(f"EPG解压后超过 {EPG_MAX_BYTES} 字节上限，已跳过: {epg_url}")
                            return {}

                try:
                    epg_content = content.decode('utf-8')
                except UnicodeDecodeError:
                    try:
                        epg_content = content.decode('gbk')
                    except UnicodeDecodeError:
                        self._last_epg_error = '内容编码无法识别（非UTF-8/GBK）'
                        logger.error("无法解码EPG文件内容")
                        return {}
                
                if not epg_content.strip():
                    self._last_epg_error = '下载内容为空'
                    logger.warning(f"EPG下载内容为空: {epg_url}")
                    return {}
                
                logger.info(f"EPG数据下载成功: 解压后 {len(content)} 字节 (下载 {downloaded_size} 字节)")
                parsed = self._parse_epg_content(epg_content, raw_bytes=content)
                if not parsed:
                    self._last_epg_error = '解析后无节目数据'
                    logger.warning(f"EPG内容解析后为空: {epg_url}")
                else:
                    self._last_epg_error = ''
                    # 校验信息与解析结果一起留着：下次刷新收到 304 时直接复用
                    http_cache.write_meta(meta_path, response)
                    self._remember_epg_source_data(cache_key, signature, parsed)
                return parsed

            except requests.exceptions.HTTPError as e:
                # 4xx（除 429 限流外）重试无意义，直接失败
                status = getattr(getattr(e, 'response', None), 'status_code', 0) or 0
                last_error = e
                self._last_epg_error = f"请求返回 HTTP {status}"
                logger.warning(f"EPG数据请求返回 HTTP {status}: {epg_url}")
                if 400 <= status < 500 and status != 429:
                    break
                if attempt < max_retries and not _retry_pause(2, deadline):
                    break
            except requests.exceptions.Timeout as e:
                last_error = e
                self._last_epg_error = f'请求超时({request_timeout}s)'
                logger.warning(f"EPG数据下载超时(第{attempt}次): {e}")
                if attempt < max_retries and not _retry_pause(2, deadline):
                    break
            except requests.exceptions.RequestException as e:
                last_error = e
                self._last_epg_error = f"网络请求失败: {e}"
                logger.warning(f"EPG数据下载失败(第{attempt}次): {e}")
                if attempt < max_retries and not _retry_pause(2, deadline):
                    break
            except Exception as e:
                last_error = e
                self._last_epg_error = f"处理异常: {e}"
                logger.error(f"加载EPG数据失败(第{attempt}次): {e}")
                if attempt < max_retries and not _retry_pause(2, deadline):
                    break
        
        logger.error(f"EPG数据下载最终失败(共{attempts}次): {last_error}")
        return {}
    
    def _parse_epg_content(self, content: str, raw_bytes: bytes | None = None) -> dict:
        """解析EPG内容

        Args:
            content: EPG内容字符串（已按 UTF-8/GBK 解码，JSON 源直接使用）
            raw_bytes: 原始字节（可选）。XML 源优先用它流式解析，省掉一份大字符串副本

        Returns:
            解析后的EPG数据字典
        """
        try:
            import json
            return json.loads(content)
        except json.JSONDecodeError:
            pass

        import io

        def _make_stream():
            if raw_bytes is not None:
                return io.BytesIO(raw_bytes)
            return io.StringIO(content)

        try:
            return self._parse_xml_epg_stream(_make_stream)
        except Exception as e:
            if raw_bytes is None:
                logger.error(f"XML格式EPG解析失败: {e}")
                return {}
            # 字节流的 XML 声明编码与实际内容不符时，回退到已解码文本重新解析
            logger.warning(f"字节流解析EPG失败({e})，改用已解码文本重试")
            try:
                return self._parse_xml_epg_stream(lambda: io.StringIO(content))
            except Exception as e2:
                logger.error(f"XML格式EPG解析失败: {e2}")
                return {}

    def _parse_xml_epg(self, content: str) -> dict:
        """解析XML格式的EPG数据（保留旧入口，内部走流式解析）"""
        import io
        try:
            return self._parse_xml_epg_stream(lambda: io.StringIO(content))
        except Exception as e:
            logger.error(f"XML格式EPG解析失败: {e}")
            return {}

    def _parse_xml_epg_stream(self, make_stream) -> dict:
        """两遍流式解析 XMLTV，只保留频道表中真实存在的频道节目

        第一遍只收集 <channel>（id -> 显示名），内存与节目数无关；
        第二遍按目标频道 id 过滤 <programme>，逐个 clear() 释放元素，
        不构建整棵 XML 树。取不到频道集合或过滤后无节目时回落到保留全部频道。
        """
        import gc
        gc_was_enabled = gc.isenabled()
        if gc_was_enabled:
            gc.disable()
        try:
            channel_names = self._scan_xmltv_channels(make_stream)
            total_channels = len(channel_names)
            # 频道表过滤前必须清空匹配缓存：扫描期间 UI 可能已用空/旧 EPG
            # 查询过频道，负缓存会让本次过滤把它们误判为“无匹配”而丢出缓存。
            self._clear_epg_matcher_cache()
            target_ids, match_stats = self._resolve_epg_target_ids(channel_names)

            if not target_ids:
                reason = '频道表为空' if not match_stats.get('table_size') else '频道表未能匹配到任何EPG频道'
                logger.warning(
                    f"EPG未做频道过滤：{reason}（EPG频道 {total_channels} 个），本次保留全部频道"
                )
                result = self._scan_xmltv_programmes(make_stream, None, channel_names)
                kept_names = channel_names
                self._log_epg_match_stats(
                    match_stats, [], filtered=False, note=f"{reason}，因此未做过滤"
                )
            else:
                result = self._scan_xmltv_programmes(make_stream, target_ids, channel_names)
                programme_count = sum(len(programmes) for programmes in result.values())
                if programme_count == 0:
                    logger.warning(
                        f"EPG过滤后无节目（频道表命中 {len(target_ids)} 个EPG频道），"
                        f"回落到保留全部 {total_channels} 个频道"
                    )
                    result = self._scan_xmltv_programmes(make_stream, None, channel_names)
                    kept_names = channel_names
                    self._log_epg_match_stats(
                        match_stats, [], filtered=False, note='过滤后无节目，因此未做过滤'
                    )
                else:
                    kept_names = {cid: name for cid, name in channel_names.items() if cid in result}
                    empty_names = [
                        name for name, cid in match_stats['matched'] if not result.get(cid)
                    ]
                    logger.info(
                        f"EPG频道过滤: EPG共 {total_channels} 个频道, 频道表命中 {len(target_ids)} 个, "
                        f"实际保留 {len(result)} 个频道 / {programme_count} 个节目"
                    )
                    self._log_epg_match_stats(match_stats, empty_names, filtered=True)

            if kept_names:
                with self._epg_lock:
                    self._epg_channel_names.update(kept_names)
                    # 频道名表变了，按旧表建的索引不能再复用
                    self._epg_data_revision = getattr(self, '_epg_data_revision', 0) + 1
            return result
        finally:
            if gc_was_enabled:
                gc.enable()

    def _log_epg_match_stats(self, match_stats: dict, empty_names, filtered: bool, note: str = ''):
        """输出一次 EPG 匹配诊断（三种情况分开统计，不逐频道刷屏）

        Args:
            match_stats: _resolve_epg_target_ids 返回的统计
            empty_names: 匹配到 EPG id 但该 id 没有任何节目的频道名
            filtered: 本次是否真的按频道表做了过滤
            note: 未过滤时的原因说明
        """
        table_size = match_stats.get('table_size', 0)
        matched = match_stats.get('matched', [])
        unmatched = match_stats.get('unmatched', [])
        empty_count = len(empty_names)

        summary = (
            f"EPG匹配: 命中 {len(matched)} / 无匹配 {len(unmatched)} / 空节目 {empty_count}"
            f"（频道表共 {table_size}）"
        )
        summary += "，已按频道表过滤" if filtered else f"，{note or '因此未做过滤'}"

        # 无匹配比例过半通常意味着源本身或匹配规则有问题，提升到 warning
        high_unmatched = bool(table_size) and len(unmatched) > table_size / 2
        emit = logger.warning if high_unmatched else logger.info
        emit(summary)
        if unmatched:
            emit(f"无匹配EPG的频道({len(unmatched)}): {self._format_channel_list(unmatched)}")
        if empty_names:
            emit(f"空节目EPG的频道({empty_count}): {self._format_channel_list(empty_names)}")

    @staticmethod
    def _format_channel_list(names, limit: int = 10) -> str:
        head = '、'.join(names[:limit])
        if len(names) > limit:
            return f"{head} ... 等 {len(names)} 个"
        return head


    def _scan_xmltv_channels(self, make_stream) -> dict:
        """第一遍扫描：收集 <channel> 的 id -> 显示名，以及 <icon src> 台标

        同一 epg 频道已存在台标时保留先到的那个（多源合并按源顺序替补）。
        """
        import xml.etree.ElementTree as ET
        names = {}
        icons = {}
        with make_stream() as stream:
            for _event, elem in ET.iterparse(stream, events=('end',)):
                if elem.tag == 'channel':
                    cid = elem.get('id')
                    if cid:
                        if cid not in names:
                            for display_name in elem.findall('display-name'):
                                if display_name.text:
                                    names[cid] = display_name.text.strip()
                                    break
                        if cid not in icons:
                            for icon in elem.findall('icon'):
                                src = (icon.get('src') or '').strip()
                                if src:
                                    icons[cid] = src
                                    break
                    elem.clear()
                elif elem.tag == 'programme':
                    # 第一遍不关心节目内容，立即释放
                    elem.clear()
        if icons:
            with self._epg_lock:
                for cid, src in icons.items():
                    self._epg_channel_icons.setdefault(cid, src)
        return names

    def _scan_xmltv_programmes(self, make_stream, keep_ids, channel_names: dict) -> dict:
        """第二遍扫描：按 keep_ids 过滤 <programme>（keep_ids 为 None 表示不过滤）"""
        import xml.etree.ElementTree as ET
        result = {cid: [] for cid in channel_names if keep_ids is None or cid in keep_ids}
        with make_stream() as stream:
            for _event, elem in ET.iterparse(stream, events=('end',)):
                if elem.tag != 'programme':
                    if elem.tag == 'channel':
                        elem.clear()
                    continue

                try:
                    channel_id = elem.get('channel')
                    if not channel_id or (keep_ids is not None and channel_id not in keep_ids):
                        continue
                    start = elem.get('start')
                    if not start:
                        continue

                    title = None
                    for title_elem in elem.findall('title'):
                        if title_elem.text:
                            title = title_elem.text
                            break
                    if not title:
                        continue

                    desc = None
                    for desc_elem in elem.findall('desc'):
                        if desc_elem.text:
                            desc = desc_elem.text
                            break

                    try:
                        start_time = self._parse_xmltv_time(start)
                    except ValueError:
                        # 时间非法的节目直接跳过，避免被错误地显示为“正在播”
                        logger.debug(f"跳过时间非法的EPG节目: {channel_id} {start}")
                        continue

                    end = elem.get('stop') or elem.get('end')
                    if end:
                        try:
                            end_time = self._parse_xmltv_time(end)
                        except ValueError:
                            end_time = start_time + timedelta(minutes=30)
                    else:
                        end_time = start_time + timedelta(minutes=30)

                    result.setdefault(channel_id, []).append({
                        'title': title,
                        'desc': desc or '',
                        'start': start_time.isoformat(),
                        'end': end_time.isoformat()
                    })
                finally:
                    # 无论是否保留都必须释放元素，否则流式解析退化为整树驻留
                    elem.clear()
        return result

    def _resolve_epg_target_ids(self, channel_names: dict) -> tuple[set, dict]:
        """从当前频道表推导要保留的 EPG 频道 id，复用 EpgMatcher 的既有匹配规则

        同时返回诊断统计（命中 / 无匹配），供日志区分“源里没有该频道”与“频道有但没节目”。

        Returns:
            (target_ids, stats)。target_ids 为空集合表示本次不做过滤（调用方回落为保留全部频道）。
        """
        stats = {'table_size': 0, 'matched': [], 'unmatched': []}
        if not channel_names:
            return set(), stats

        try:
            from core.application_state import app_state
            channels = app_state.channels
        except Exception as e:
            logger.warning(f"EPG过滤：读取频道表失败，本次保留全部频道: {e}")
            return set(), stats

        stats['table_size'] = len(channels) if channels else 0
        if not channels:
            logger.info("EPG过滤：频道表为空，本次保留全部频道")
            return set(), stats

        try:
            from services.epg_matcher import EpgMatcher
        except Exception as e:
            logger.warning(f"EPG过滤：EpgMatcher 不可用，本次保留全部频道: {e}")
            return set(), stats

        target_ids = set()
        # 整份频道表共用一个索引：这里对同一份 channel_names 连续匹配上千次，
        # 每次重建索引会让解析阶段从秒级劣化到分钟级。
        index = EpgMatcher.build_index(channel_names)
        for channel in channels:
            if not isinstance(channel, dict):
                continue
            tags = channel.get('_all_tags') or {}
            # 历史数据/旧解析路径可能只有 _all_tags，缺字段时回退，避免过滤期丢掉 tvg-name
            tvg_name = channel.get('tvg_name') or tags.get('tvg-name') or None
            comma_name = channel.get('comma_name') or channel.get('name') or None
            display_name = (
                channel.get('name') or channel.get('tvg_name')
                or channel.get('tvg_id') or '(未命名频道)'
            )
            try:
                matched = EpgMatcher.match(
                    channel.get('name', ''),
                    channel_names,
                    tvg_id=channel.get('tvg_id') or None,
                    tvg_name=tvg_name,
                    comma_name=comma_name,
                    index=index,
                )
            except Exception:
                matched = None
            if matched:
                target_ids.add(matched)
                stats['matched'].append((display_name, matched))
                icon = self._epg_channel_icons.get(matched, '')
                if icon and not channel.get('_epg_logo'):
                    channel['_epg_logo'] = icon
            else:
                stats['unmatched'].append(display_name)
        return target_ids, stats


    def _parse_xmltv_time(self, time_str):
        time_str = time_str.strip()
        if not time_str or not time_str[0].isdigit():
            raise ValueError(f"非标准XMLTV时间格式: '{time_str}'")
        parts = time_str.split()
        dt_part = parts[0][:20]
        if len(dt_part) < 14 or not dt_part[:14].isdigit():
            raise ValueError(f"非标准XMLTV时间格式: '{time_str}'")
        tz_part = parts[1] if len(parts) > 1 else None
        dt = datetime(
            int(dt_part[0:4]), int(dt_part[4:6]), int(dt_part[6:8]),
            int(dt_part[8:10]), int(dt_part[10:12]), int(dt_part[12:14]),
        )
        if tz_part:
            sign = 1 if tz_part[0] == '+' else -1
            tz_hours = int(tz_part[1:3])
            tz_minutes = int(tz_part[3:5]) if len(tz_part) >= 5 else 0
            offset = timedelta(hours=tz_hours, minutes=tz_minutes) * sign
            # 明确按 UTC 计算，再交给系统按“该日期”的时区规则转换（正确处理夏令时）
            dt_utc = dt.replace(tzinfo=timezone.utc) - offset
            dt = dt_utc.astimezone().replace(tzinfo=None)
        return dt

    def get_epg_data_copy(self) -> dict:
        """线程安全地获取EPG数据的浅拷贝"""
        with self._epg_lock:
            return dict(self._epg_data)

    def get_epg_channel_names(self) -> dict:
        """线程安全地获取 EPG 频道 id -> 显示名 的映射拷贝"""
        with self._epg_lock:
            return dict(self._epg_channel_names)

    def get_epg_channel_icons(self) -> dict:
        """线程安全地获取 EPG 频道 id -> 台标地址 的映射拷贝"""
        with self._epg_lock:
            return dict(self._epg_channel_icons)

    def get_epg_signature(self) -> str:
        """EPG 数据版本签名：数据/台标变化时让台标解析缓存整体失效。"""
        with self._epg_lock:
            updated = self._last_epg_update.isoformat() if self._last_epg_update else ''
            return f"{updated}|{len(self._epg_channel_names)}|{len(self._epg_channel_icons)}"

    def get_channel_icon(self, channel_name, tvg_id=None, tvg_name=None, comma_name=None):
        """按频道信息匹配 EPG 频道并返回其 icon 地址（未匹配/无 icon 返回空串）。"""
        with self._epg_lock:
            if not self._epg_channel_icons:
                return ''
            channel_names = dict(self._epg_channel_names)
            kind = 'names'
            if not channel_names:
                channel_names = {cid: cid for cid in self._epg_channel_icons}
                kind = 'icons'
        if not channel_names:
            return ''
        try:
            from services.epg_matcher import EpgMatcher
            detail = EpgMatcher.match_detail(
                channel_name, channel_names, tvg_id=tvg_id,
                tvg_name=tvg_name, comma_name=comma_name,
                index_key=self._epg_matcher_index_key(kind),
            )
        except Exception as e:
            logger.debug(f"EPG 台标匹配失败: {e}")
            return ''
        epg_id = detail.get('epg_id')
        if not epg_id:
            return ''
        with self._epg_lock:
            return self._epg_channel_icons.get(epg_id, '')

    @staticmethod
    def _clear_epg_matcher_cache() -> None:
        """EPG 数据变更后清空匹配缓存，避免旧匹配结果在新数据上继续生效"""
        try:
            from services.epg_matcher import EpgMatcher
            EpgMatcher.clear_cache()
        except Exception:
            pass

    def get_channel_epg(self, channel_name: str, tvg_id: str | None = None,
                        tvg_name: str | None = None, comma_name: str | None = None) -> list:
        """获取频道的EPG节目列表（仅精确匹配），不关心匹配来源时用这个入口。"""
        programmes, _meta = self.get_channel_epg_detail(
            channel_name, tvg_id, tvg_name=tvg_name, comma_name=comma_name
        )
        return programmes

    def get_channel_epg_detail(self, channel_name: str, tvg_id: str | None = None,
                              tvg_name: str | None = None,
                              comma_name: str | None = None) -> tuple[list, dict]:
        """获取频道的EPG节目列表 + 匹配元数据（供 UI 显示"匹配到哪个源/哪个频道/哪一级"）。

        匹配优先级：
        1. tvg-id 精确匹配
        2. tvg-name 精确匹配
        3. m3u标签行逗号后的频道名字精确匹配
        4. channel_name 精确匹配（只接受未剥过 4K/8K/HDR 变体后缀的原名）
        5. EpgMatcher 分级匹配（归一化精确 / 别名表 / 核心词精确）
        6. 变体回退：原名都匹配不到时，才剥掉末尾 4K/8K/HDR 再匹配一次
        7. 未匹配

        Returns:
            (节目列表, 元数据)。元数据字段：
            matched / epg_id / epg_name / tier / source_name / source_url / ambiguous
        """
        with self._epg_lock:
            # EPG 还没加载时直接返回未匹配，不能把空 EPG 下的负结果写进
            # EpgMatcher 缓存，否则会影响后续按频道表过滤。
            if not self._epg_data:
                return [], self._build_epg_meta(None)
            try:
                from services.epg_matcher import EpgMatcher, variant_base_name
            except Exception as ex:  # pragma: no cover - 匹配模块不可用时退化为只做 id 直查
                EpgMatcher = None
                variant_base_name = None
                logger.warning(f"EpgMatcher 不可用: {ex}")

            # 直查顺序固定：tvg-id > tvg-name > 逗号后原名 > channel_name。
            # channel_name 只接受未剥过变体后缀的原名：上游若把 CCTV16-4K 剥成
            # CCTV16 再传进来，不能拿它直接顶掉 CCTV16 的条目，得让逗号后原名 /
            # 归一化精确先把 4K 那一路找出来。
            for field, value, tier in (
                ('tvg_id', tvg_id, 'tvg-id 精确'),
                ('tvg_name', tvg_name, 'tvg-name 精确'),
                ('comma_name', comma_name, '频道名（逗号后）精确'),
                ('channel_name', channel_name, '频道名精确'),
            ):
                if not value:
                    continue
                if field == 'channel_name' and variant_base_name is not None:
                    # 自己带变体后缀（CCTV16-4K）时不用它直查，交给后面的分级匹配
                    if variant_base_name(value) != value:
                        continue
                    # 逗号后原名带变体后缀、剥完正好等于 channel_name，说明
                    # channel_name 是上游剥过的弱名，同样不能拿它直查
                    if (comma_name and comma_name != value
                            and variant_base_name(comma_name) == value):
                        continue
                if value in self._epg_data:
                    return (list(self._epg_data[value]),
                            self._build_epg_meta(value, tier=tier, field=field, key=value))

            if EpgMatcher is None:
                return [], self._build_epg_meta(None)

            try:
                epg_channels = {epg_id: self._epg_channel_names.get(epg_id, epg_id)
                                for epg_id in self._epg_data.keys()}
                index_key = self._epg_matcher_index_key('data')
                detail = EpgMatcher.match_detail(
                    channel_name, epg_channels,
                    tvg_id=tvg_id, tvg_name=tvg_name, comma_name=comma_name,
                    index_key=index_key,
                )
                matched_id = detail.get('epg_id')
                tier_hit = detail.get('tier', '')
                field_hit = detail.get('field', '')
                key_hit = detail.get('key', '')
                # 弱候选：原名（含逗号后原名）都匹配不到时，才剥掉末尾的 4K/8K/HDR
                # 再试一次，用于「EPG 源只登记了基础频道」的情况。PLUS 是独立频道，
                # 不在这里剥离，否则又会退回「5+ 拿 5 的节目单」。
                weak_name = variant_base_name(channel_name) if variant_base_name else ''
                if not matched_id and weak_name and weak_name != (channel_name or ''):
                    weak = EpgMatcher.match_detail(weak_name, epg_channels, index_key=index_key)
                    if weak.get('epg_id'):
                        matched_id = weak.get('epg_id')
                        tier_hit = weak.get('tier', '')
                        field_hit, key_hit = '变体回退', weak_name
                if matched_id and matched_id in self._epg_data:
                    return (list(self._epg_data[matched_id]),
                            self._build_epg_meta(
                                matched_id, tier=tier_hit,
                                field=field_hit, key=key_hit,
                                ambiguous=detail.get('ambiguous', False),
                            ))
                return [], self._build_epg_meta(None, ambiguous=detail.get('ambiguous', False))
            except Exception as ex:
                logger.warning(f"EpgMatcher 匹配异常: {ex}")

            return [], self._build_epg_meta(None)

    def _build_epg_meta(self, epg_id: str | None, tier: str = '未匹配', field: str = '',
                        key: str = '', ambiguous: bool = False) -> dict:
        """组装 EPG 匹配元数据（调用方需持有 _epg_lock）"""
        if not epg_id:
            return {
                'matched': False,
                'epg_id': '',
                'epg_name': '',
                'tier': '未匹配',
                'source_name': '',
                'source_url': '',
                'field': field,
                'key': key,
                'ambiguous': bool(ambiguous),
            }
        source = self._epg_channel_sources.get(epg_id) or {}
        return {
            'matched': True,
            'epg_id': epg_id,
            'epg_name': self._epg_channel_names.get(epg_id, epg_id),
            'tier': tier or '未匹配',
            'source_name': source.get('name', ''),
            'source_url': source.get('url', ''),
            'field': field,
            'key': key,
            'ambiguous': bool(ambiguous),
        }
    
    def get_current_program(self, channel_name: str, tvg_id: str | None = None,
                            tvg_name: str | None = None, comma_name: str | None = None) -> dict | None:
        """获取当前正在播放的节目"""
        epg_list = self.get_channel_epg(channel_name, tvg_id, tvg_name=tvg_name, comma_name=comma_name)
        if not epg_list:
            return None
        
        now = datetime.now()
        for program in epg_list:
            try:
                start_time = datetime.fromisoformat(program.get('start', ''))
                end_time = datetime.fromisoformat(program.get('end', ''))
                if start_time <= now <= end_time:
                    return program
            except Exception:
                continue
        return None
    
    def get_next_program(self, channel_name: str, tvg_id: str | None = None,
                         tvg_name: str | None = None, comma_name: str | None = None) -> dict | None:
        """获取下一个节目"""
        epg_list = self.get_channel_epg(channel_name, tvg_id, tvg_name=tvg_name, comma_name=comma_name)
        if not epg_list:
            return None
        
        now = datetime.now()
        for program in epg_list:
            try:
                start_time = datetime.fromisoformat(program.get('start', ''))
                if start_time > now:
                    return program
            except (ValueError, KeyError):
                continue
        return None
    
    def register_update_callback(self, callback):
        with self._epg_lock:
            if callback not in self._update_callbacks:
                self._update_callbacks.append(callback)
    
    def unregister_update_callback(self, callback):
        with self._epg_lock:
            if callback in self._update_callbacks:
                self._update_callbacks.remove(callback)
    
    def _notify_update_callbacks(self):
        """通知所有注册的更新回调（确保在主线程执行）"""
        with self._epg_lock:
            callbacks = list(self._update_callbacks)
        # PySide6 仅桌面端存在；Android（p4a 共享包）上无 GUI，直接同步执行回调。
        # 延迟导入避免模块级依赖 PySide6（commit e179d8a6 曾上提导致 Android init 崩溃）。
        try:
            from PySide6.QtCore import QThread
            from PySide6.QtWidgets import QApplication
            has_qt = True
        except ImportError:
            has_qt = False
        for callback in callbacks:
            try:
                # 如果当前在子线程，通过 QMetaObject.invokeMethod 调度到主线程
                if not has_qt:
                    callback()
                    continue
                main_thread = QApplication.instance().thread() if QApplication.instance() else None
                if main_thread and QThread.currentThread() != main_thread:
                    from utils.thread_safety import invoke_on_thread
                    app_instance = QApplication.instance()
                    invoke_on_thread(app_instance, callback)
                else:
                    callback()
            except Exception as e:
                logger.error(f"执行EPG更新回调失败: {e}")
    
    def _save_epg_cache(self, data: dict):
        """保存EPG数据到缓存文件

        Args:
            data: EPG数据字典
        """
        import json
        import tempfile

        cache_dir = self._get_cache_dir()

        cache_file = os.path.join(cache_dir, 'epg_cache.json')
        try:
            with self._epg_lock:
                channel_names = dict(self._epg_channel_names)
                channel_sources = dict(getattr(self, '_epg_channel_sources', {}) or {})
                channel_icons = dict(self._epg_channel_icons)
            cache_payload = {
                'cache_version': EPG_CACHE_VERSION,
                'epg_data': data,
                'channel_names': channel_names,
                'channel_sources': channel_sources,
                'channel_icons': channel_icons,
                # 记录解析时的频道表指纹：频道表变化后需要按新表重新解析
                'channel_table_signature': self.get_epg_filter_signature(),
            }
            fd, tmp_path = tempfile.mkstemp(dir=cache_dir, suffix='.tmp', prefix='epg_')
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as f:
                    json.dump(cache_payload, f, ensure_ascii=False, separators=(',', ':'))
                os.replace(tmp_path, cache_file)
            except Exception:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                raise
            logger.info(f"EPG数据已保存到缓存: {cache_file}")
        except Exception as e:
            logger.error(f"保存EPG缓存失败: {e}")
    
    def clear_epg_cache_files(self) -> int:
        """删除 EPG 磁盘缓存文件，返回删除个数。

        缓存正文是 <cache_dir>/epg_cache.json，每个源的条件请求指纹是同一目录下的
        epg_<digest>.http.json；只删正文会让下次刷新带着旧 ETag 发条件请求。
        """
        import glob

        try:
            cache_dir = self._get_cache_dir()
        except Exception as e:
            logger.warning(f"清理EPG缓存失败（取缓存目录）: {e}")
            return 0

        paths = [os.path.join(cache_dir, 'epg_cache.json')]
        try:
            paths.extend(glob.glob(os.path.join(cache_dir, 'epg_*.http.json')))
        except OSError as e:
            logger.warning(f"枚举EPG条件请求指纹失败: {e}")

        removed = 0
        for path in paths:
            try:
                if os.path.exists(path):
                    os.remove(path)
                    removed += 1
            except OSError as e:
                logger.warning(f"删除EPG缓存文件失败: {path} - {e}")
        if removed:
            logger.info(f"已清空EPG缓存文件: {removed} 个")
        return removed

    def _load_epg_cache_stream(self, cache_file: str) -> dict:
        """流式读取 EPG 缓存文件，返回与 json.load 完全同构的对象。

        整份文件文本不入驻内存：顶层对象逐键读取，epg_data 下的每个频道节目
        数组解析完就放进结果，缓冲区只保留未消费的尾部。
        """
        with open(cache_file, 'rb') as f:
            scanner = _JsonStreamScanner(f)
            data = scanner.read_object(expand_keys=('epg_data',))
            scanner.ensure_end()
            return data

    def load_cached_epg_data(self) -> bool:
        """从缓存加载EPG数据

        Returns:
            是否成功加载
        """
        import json
        
        cache_dir = self._get_cache_dir()
        cache_file = os.path.join(cache_dir, 'epg_cache.json')
        
        logger.info(f"load_cached_epg_data: cache_file={cache_file}, exists={os.path.exists(cache_file)}")
        if not os.path.exists(cache_file):
            return False
        
        try:
            file_size = os.path.getsize(cache_file)
            logger.info(f"load_cached_epg_data: loading {file_size} bytes from {cache_file}")
            try:
                data = self._load_epg_cache_stream(cache_file)
            except Exception as stream_err:
                # 任何解析异常都回退整份 json.load，行为与改动前完全一致
                logger.warning(f"EPG缓存流式读取失败，回退整份 json.load: {stream_err}")
                with open(cache_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)

            # 只校验新格式（含 epg_data）的缓存版本；更早的裸字典格式没有
            # 频道表过滤，也就不存在负缓存污染问题，继续按旧逻辑读取。
            if isinstance(data, dict) and 'epg_data' in data \
                    and data.get('cache_version', 0) != EPG_CACHE_VERSION:
                logger.info(
                    f"EPG缓存版本过旧（{data.get('cache_version', 0)} != {EPG_CACHE_VERSION}），"
                    "丢弃并按当前频道表重新下载"
                )
                return False

            with self._epg_lock:
                if isinstance(data, dict) and 'epg_data' in data:
                    self._epg_data = data['epg_data']
                    self._epg_channel_names = data.get('channel_names', {})
                    self._epg_channel_icons = data.get('channel_icons', {}) or {}
                    # 旧缓存（升级前写入）没有来源信息。只在"恰好 1 个 EPG 源"时回填：
                    # 此时所有节目必然来自它，归属是确定的；多源时无法判断某个频道来自
                    # 哪个源，留空让 UI 显示"未知源"，不做猜测。
                    sources = data.get('channel_sources', {}) or {}
                    if not sources:
                        sources = self._single_source_attribution(data.get('epg_data') or {})
                    self._epg_channel_sources = sources
                else:
                    self._epg_data = data
                    self._epg_channel_names = {}
                    self._epg_channel_sources = {}
                    self._epg_channel_icons = {}
                    for channel_id in data.keys():
                        self._epg_channel_names[channel_id] = channel_id
                # 用缓存文件时间作为版本，保证重启后同一份缓存不会让台标解析缓存失效
                try:
                    self._last_epg_update = datetime.fromtimestamp(os.path.getmtime(cache_file))
                except OSError:
                    self._last_epg_update = datetime.now()
                # 旧缓存没有指纹；留空表示"不确定是按哪份频道表解析的"
                self._epg_filter_signature = data.get('channel_table_signature', '') if isinstance(data, dict) else ''
                # 缓存重载后 EPG 数据整体换了一份，按旧数据建的索引必须失效
                self._epg_data_revision = getattr(self, '_epg_data_revision', 0) + 1
            self._clear_epg_matcher_cache()
            # 按来源切好缓存数据：冷启动刷新时收到 304 可以直接复用
            self._index_cached_source_slices()
            
            logger.info(f"load_cached_epg_data: 成功加载 {len(self._epg_data)} 个频道")
            return True
        except Exception as e:
            logger.error(f"加载EPG缓存失败: {e}")
            import traceback
            traceback.print_exc()
            return False

    def _single_source_attribution(self, epg_data: dict) -> dict:
        """旧缓存缺少来源信息时，按"唯一 EPG 源"回填归属。

        只有一个 EPG 源时，缓存里的节目只可能来自它，回填是确定的事实而不是猜测；
        配置了多个源时无法判断某频道来自哪个源，返回空 dict，让 UI 如实显示"未知源"。

        Args:
            epg_data: 缓存中的 {epg_id: [节目]} 映射

        Returns:
            {epg_id: {'name': 源名, 'url': 源地址}}，无法确定时为空 dict
        """
        try:
            configured = self.get_epg_sources() or []
        except Exception:
            configured = []
        valid = [s for s in configured if isinstance(s, dict) and s.get('url')]
        if len(valid) != 1:
            return {}
        source = valid[0]
        info = {
            'name': source.get('name', '') or source.get('url', ''),
            'url': source.get('url', ''),
        }
        return {str(channel_id): dict(info) for channel_id in (epg_data or {})}
    
    @staticmethod
    def _to_int(value, default: int) -> int:
        """配置值转整数，非法值回退默认值而不是抛异常导致缓存被判定失效"""
        try:
            return int(str(value).strip())
        except (TypeError, ValueError):
            logger.warning(f"配置值无法转换为整数: {value!r}，使用默认值 {default}")
            return default

    def is_epg_valid(self) -> bool:
        """检查EPG缓存数据是否有效（基于缓存文件修改时间和配置的更新间隔，
        同时检查数据中是否包含今天的节目）

        Returns:
            是否有效
        """
        cache_dir = self._get_cache_dir()
        cache_file = os.path.join(cache_dir, 'epg_cache.json')

        if not os.path.exists(cache_file):
            return False

        try:
            file_mtime = datetime.fromtimestamp(os.path.getmtime(cache_file))
            age_seconds = (datetime.now() - file_mtime).total_seconds()

            update_interval = self._to_int(self._config.get_value('EPGSources', 'update_interval', '60'), 60)
            max_age_seconds = max(update_interval, 1) * 60

            if age_seconds > max_age_seconds:
                logger.debug(f"EPG缓存文件已过期: {age_seconds/60:.0f} 分钟前 (配置间隔: {update_interval} 分钟)")
                return False

            with self._epg_lock:
                epg_snapshot = dict(self._epg_data)
            if epg_snapshot:
                from datetime import date as date_type
                today = date_type.today()
                has_today = False
                for programs in epg_snapshot.values():
                    if programs and isinstance(programs, list):
                        for prog in programs[:3]:
                            start_str = prog.get('start', '')
                            if start_str:
                                try:
                                    from datetime import datetime as dt
                                    if dt.fromisoformat(start_str).date() == today:
                                        has_today = True
                                        break
                                except (ValueError, TypeError):
                                    pass
                        if has_today:
                            break
                if not has_today:
                    logger.info("EPG缓存文件未过期但无今天的节目数据，需要刷新")
                    return False

            return True
        except Exception as e:
            logger.debug(f"检查EPG缓存有效性失败: {e}")
            return False
    
    def refresh_epg(self, status_callback=None) -> bool:
        """刷新所有EPG数据

        Args:
            status_callback: 状态回调函数

        Returns:
            是否成功刷新
        """
        return self.load_all_epg_data(status_callback)


global_subscription_manager = SubscriptionManager()
