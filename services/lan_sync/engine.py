"""局域网同步引擎：本地变更捕获、远端记录合并、合并结果写回本地真源。

同步的不是「某个数组的第几项」，而是带稳定键的字段记录：

- 收藏以频道 URL 为键，``present`` 表示是否收藏；名称/台标/分组/tvg_id
  作为独立字段参与字段级 LWW。
- 订阅源以 ``source_id`` 为键，``present`` 表示是否存在，``url`` / ``name`` /
  ``enabled`` 作为独立字段；``last_update`` 是每台设备自己的下载状态，不参与同步。
  启用状态跟随每条源各自合并，多个源可以同时启用并聚合播放。

空字符串不作为同步值写入，避免某台设备用「空名称」覆盖另一台设备已有的名称。

指向本机的媒体条目（``content://`` URI、``file://``、绝对路径、历史遗留的
``cache/local_media_*`` 副本）只在本机可播，同步到别的设备必然是死链，
因此在同步边界上整体排除：收藏按键过滤、订阅源按地址过滤，两边都只保留本机条目。
"""

import os
import re

from .hlc import hlc_key
from .store import SyncStore

FAVORITE_ENTITY = 'favorite'
PRESENT_FIELD = 'present'
META_FIELDS = ('name', 'logo', 'group', 'tvg_id')

PLAYLIST_ENTITY = 'playlist_source'
PLAYLIST_META_FIELDS = ('url', 'name')
ENABLED_FIELD = 'enabled'

_ENTITIES = (FAVORITE_ENTITY, PLAYLIST_ENTITY)

# 本地媒体地址特征：SAF 持久化 URI、file://、Windows 盘符/UNC、历史 cache 副本
_LOCAL_MEDIA_SCHEMES = ('content://', 'file://')
_LOCAL_MEDIA_LEGACY_PREFIXES = ('cache/local_media_', 'cache/local_folder_media/')
_LOCAL_WINDOWS_PATH_RE = re.compile(r'^(?:[a-zA-Z]:[\\/]|\\\\)')


def is_local_media_url(url) -> bool:
    """该地址是否指向本机媒体（别的设备上一定是死链）。

    只按地址形态判断，不看分组/来源字段：本地导入的条目历史上可能落在
    ``content://``、``file://``、绝对路径或 ``cache/local_media_*`` 任一形态。
    """
    text = str(url or '').strip()
    if not text:
        return False
    lowered = text.lower()
    if lowered.startswith(_LOCAL_MEDIA_SCHEMES):
        return True
    if lowered.startswith(_LOCAL_MEDIA_LEGACY_PREFIXES):
        return True
    return os.path.isabs(text) or bool(_LOCAL_WINDOWS_PATH_RE.match(text))


class SyncEngine:
    def __init__(self, store: SyncStore, hlc, favorites_service=None,
                 config_manager=None):
        self._store = store
        self._hlc = hlc
        self._favorites = favorites_service
        self._config = config_manager
        # apply() 本轮写回的订阅源条数（含启用源变化），供上层决定是否刷新列表
        self.sources_changed = 0

    # ------------------------------------------------------------- snapshot
    def snapshot(self):
        return [
            row for row in self._store.records()
            # 历史遗留的本地收藏记录仍可能留在 store 里，出口处一并屏蔽，避免继续外发
            if row['entity'] in _ENTITIES
            and not (row['entity'] == FAVORITE_ENTITY and is_local_media_url(row['key']))
        ]

    # --------------------------------------------------------- local capture
    def capture_local(self) -> int:
        """把本机尚未记录/已变化的收藏与订阅源写入同步记录，返回写入条数。"""
        writes = []
        if self._favorites is not None:
            writes.extend(self._favorite_writes())
        if self._config is not None:
            writes.extend(self._source_writes())
        if writes:
            self._store.merge_records(writes)
            self._persist_hlc()
        return len(writes)

    def _persist_hlc(self):
        try:
            self._store.set_meta('hlc', self._hlc.last_hlc())
        except Exception:  # noqa: BLE001 - 崩溃时最多回退到上一次水位，不阻塞同步
            pass

    def _record(self, entity: str, key: str, field: str, value):
        return {
            'entity': entity,
            'key': key,
            'field': field,
            'value': value,
            'hlc': self._hlc.tick(),
        }

    def _favorite_writes(self):
        local = {}
        for channel in self._favorites.get_favorites():
            url = str(channel.get('url') or '').strip()
            # 本地媒体收藏只在本机有意义：不写记录，也不参与墓碑比较
            if url and not is_local_media_url(url):
                local[url] = channel

        present_map = {}
        meta_map = {}
        for row in self._store.records(FAVORITE_ENTITY):
            field = row['field']
            if field == PRESENT_FIELD and isinstance(row['value'], bool):
                present_map[row['key']] = row
            elif field in META_FIELDS:
                meta_map.setdefault(row['key'], {})[field] = row['value']

        writes = []
        for url, channel in local.items():
            present_row = present_map.get(url)
            if present_row is None or present_row['value'] is not True:
                writes.append(self._record(FAVORITE_ENTITY, url, PRESENT_FIELD, True))
            current_meta = meta_map.get(url, {})
            for field in META_FIELDS:
                value = str(channel.get(field) or '').strip()
                if value and value != current_meta.get(field, ''):
                    writes.append(self._record(FAVORITE_ENTITY, url, field, value))

        for url, present_row in present_map.items():
            if present_row['value'] is True and url not in local \
                    and not is_local_media_url(url):
                writes.append(self._record(FAVORITE_ENTITY, url, PRESENT_FIELD, False))
        return writes

    def _source_writes(self):
        """订阅源的本地变更捕获（地址、名称、启用状态各自独立参与合并）。

        订阅源改名/改地址/切换启用时同时把 ``present`` 写成一个更晚的 true：
        这样「A 删除、C 编辑」并发时，编辑若更新则源仍然存在，删除若更新则
        删除胜，与「最后一次操作生效」的直觉一致；否则编辑记录永远压不过旧墓碑。
        """
        sources = self._config.load_playlist_sources() or []

        present_map = {}
        meta_map = {}
        for row in self._store.records(PLAYLIST_ENTITY):
            field = row['field']
            if field == PRESENT_FIELD and isinstance(row['value'], bool):
                present_map[row['key']] = row
            elif field in PLAYLIST_META_FIELDS or field == ENABLED_FIELD:
                meta_map.setdefault(row['key'], {})[field] = row['value']

        writes = []
        local_ids = set()
        for source in sources:
            if not isinstance(source, dict):
                continue
            source_id = str(source.get('source_id') or '').strip()
            if not source_id:
                continue
            local_ids.add(source_id)
            # 地址指向本机的源（如本地 m3u 路径）：登记 id 以免被当成「已删除」写墓碑，
            # 但不抓取任何字段，避免把死链推给对方
            if is_local_media_url(source.get('url')):
                continue
            current_meta = meta_map.get(source_id, {})
            meta_changed = False
            for field in PLAYLIST_META_FIELDS:
                value = str(source.get(field) or '').strip()
                if value and value != current_meta.get(field, ''):
                    writes.append(self._record(PLAYLIST_ENTITY, source_id, field, value))
                    meta_changed = True
            enabled = bool(source.get('enabled'))
            if 'enabled' not in current_meta or bool(current_meta['enabled']) != enabled:
                writes.append(
                    self._record(PLAYLIST_ENTITY, source_id, ENABLED_FIELD, enabled))
                meta_changed = True
            present_row = present_map.get(source_id)
            if present_row is None or present_row['value'] is not True or meta_changed:
                writes.append(
                    self._record(PLAYLIST_ENTITY, source_id, PRESENT_FIELD, True))

        for source_id, present_row in present_map.items():
            if present_row['value'] is True and source_id not in local_ids:
                writes.append(
                    self._record(PLAYLIST_ENTITY, source_id, PRESENT_FIELD, False))
        return writes

    # ----------------------------------------------------------------- merge
    def merge(self, records) -> int:
        """合并对端记录；先观察对端 HLC，保证之后的本地写入能压过已看到的值。"""
        valid = []
        for record in records or []:
            if not isinstance(record, dict):
                continue
            if record.get('entity') not in _ENTITIES:
                continue
            # 对端把本地媒体收藏推过来时不入库：本机落地也只会是一条死链
            if record.get('entity') == FAVORITE_ENTITY \
                    and is_local_media_url(record.get('key')):
                continue
            valid.append(record)
        if not valid:
            return 0
        local_last = hlc_key(self._hlc.last_hlc())
        for record in valid:
            remote_key = hlc_key(record.get('hlc'))
            if remote_key > local_last:
                local_last = hlc_key(self._hlc.observe(record.get('hlc')))
        self._persist_hlc()
        return self._store.merge_records(valid, detect_conflicts=True)

    # ----------------------------------------------------------------- apply
    def apply(self) -> int:
        """把合并后的记录写回收藏与订阅源真源，返回发生变化的条数。"""
        self.sources_changed = 0
        changed = 0
        if self._favorites is not None:
            changed += self._apply_favorites()
        if self._config is not None:
            self.sources_changed = self._apply_sources()
            changed += self.sources_changed
        return changed

    def _apply_favorites(self) -> int:
        present_map = {}
        meta_map = {}
        for row in self._store.records(FAVORITE_ENTITY):
            field = row['field']
            if field == PRESENT_FIELD and isinstance(row['value'], bool):
                present_map[row['key']] = row
            elif field in META_FIELDS:
                meta_map.setdefault(row['key'], {})[field] = row['value']

        wanted = {url for url, row in present_map.items()
                  if row['value'] is True and not is_local_media_url(url)}
        current = self._favorites.get_favorites()
        desired = []
        seen = set()
        for channel in current:
            url = str(channel.get('url') or '').strip()
            # 本地媒体收藏不参与合并，但必须原样保留，否则会被同步轮次顺手删掉
            if is_local_media_url(url):
                if url not in seen:
                    desired.append(channel)
                    seen.add(url)
                continue
            if url in wanted and url not in seen:
                desired.append(self._build_favorite(url, meta_map.get(url, {}), channel))
                seen.add(url)
        # 新出现的收藏按加入时间（present 字段的 HLC）排序，追加在已有序列表之后
        for url in sorted(wanted - seen, key=lambda item: hlc_key(present_map[item]['hlc'])):
            desired.append(self._build_favorite(url, meta_map.get(url, {}), None))

        changed = self._count_favorite_changes(current, desired)
        if changed:
            self._favorites.replace_favorites(desired)
        return changed

    def _apply_sources(self) -> int:
        sources = self._config.load_playlist_sources() or []

        present_map = {}
        meta_map = {}
        for row in self._store.records(PLAYLIST_ENTITY):
            field = row['field']
            if field == PRESENT_FIELD and isinstance(row['value'], bool):
                present_map[row['key']] = row
            elif field in PLAYLIST_META_FIELDS or field == ENABLED_FIELD:
                meta_map.setdefault(row['key'], {})[field] = row['value']

        wanted = {source_id for source_id, row in present_map.items()
                  if row['value'] is True}

        existing = {}
        for source in sources:
            if not isinstance(source, dict):
                continue
            source_id = str(source.get('source_id') or '').strip()
            if source_id:
                existing[source_id] = source

        # 老版本升级时每台设备会各自生成 source_id，同一个地址会带着两个 ID
        # 相遇。按「最早加入」的 present HLC 选一个规范 ID（相同再比 ID 字典序），
        # 其余 ID 由各自的 capture 写成墓碑后自然消失，避免列表出现重复源。
        canonical = {}
        for source_id in wanted:
            url = str(meta_map.get(source_id, {}).get('url')
                      or (existing.get(source_id) or {}).get('url') or '').strip()
            # 地址落在本机的源不参与规范 ID 选举，避免把本地路径当成可同步源
            if not url or is_local_media_url(url):
                continue
            rank = (hlc_key(present_map[source_id]['hlc']), source_id)
            current = canonical.get(url)
            if current is None or rank < current[0]:
                canonical[url] = (rank, source_id)
        wanted_ids = {source_id for _rank, source_id in canonical.values()}

        desired = []
        for source in sources:
            if not isinstance(source, dict):
                continue
            source_id = str(source.get('source_id') or '').strip()
            if source_id in wanted_ids:
                desired.append(self._build_source(source_id, meta_map.get(source_id, {}),
                                                  source))
            elif is_local_media_url(source.get('url')):
                # 本地路径的源只在本机可读：原样保留，既不合并也不因远端快照被删
                desired.append(dict(source))
        # 远端新增的源按 present 的 HLC 排序追加，保持本机已有顺序不变
        for source_id in sorted(wanted_ids - set(existing),
                                key=lambda item: hlc_key(present_map[item]['hlc'])):
            built = self._build_source(source_id, meta_map.get(source_id, {}), None)
            if built is not None:
                desired.append(built)

        # 剔除没有地址的脏记录，避免生成无法下载的空源
        desired = [source for source in desired if source.get('url')]

        changed = self._count_source_changes(sources, desired)
        if changed:
            self._config.save_playlist_sources(desired)
        return changed

    def _build_favorite(self, url: str, meta: dict, fallback):
        base = fallback or {}
        return {
            'name': meta.get('name') or str(base.get('name') or ''),
            'url': url,
            'logo': meta.get('logo') or str(base.get('logo') or ''),
            'group': meta.get('group') or str(base.get('group') or ''),
            'tvg_id': meta.get('tvg_id') or str(base.get('tvg_id') or ''),
        }

    def _build_source(self, source_id: str, meta: dict, fallback):
        base = fallback or {}
        url = str(meta.get('url') or base.get('url') or '').strip()
        if not url:
            return None
        if 'enabled' in meta:
            enabled = bool(meta['enabled'])
        else:
            enabled = bool(base.get('enabled', True))
        return {
            'source_id': source_id,
            'url': url,
            'name': str(meta.get('name') or base.get('name') or '').strip(),
            'enabled': enabled,
            # last_update 是每台设备自己的下载状态，沿用本机已有的值，不跨设备同步
            'last_update': base.get('last_update') or None,
        }

    @staticmethod
    def _count_favorite_changes(current, desired) -> int:
        def normalized(channel):
            return (
                str(channel.get('url') or ''),
                str(channel.get('name') or ''),
                str(channel.get('logo') or ''),
                str(channel.get('group') or ''),
                str(channel.get('tvg_id') or ''),
            )

        left = [normalized(channel) for channel in current]
        right = [normalized(channel) for channel in desired]
        changed = abs(len(left) - len(right))
        changed += sum(1 for a, b in zip(left, right) if a != b)
        return changed

    @staticmethod
    def _count_source_changes(current, desired) -> int:
        def normalized(source):
            return (
                str(source.get('source_id') or ''),
                str(source.get('url') or ''),
                str(source.get('name') or ''),
                bool(source.get('enabled')),
            )

        left = [normalized(source) for source in current]
        right = [normalized(source) for source in desired]
        changed = abs(len(left) - len(right))
        changed += sum(1 for a, b in zip(left, right) if a != b)
        return changed


class FavoritesSyncEngine(SyncEngine):
    """仅同步收藏的引擎（M1 接口保留，便于单独使用和测试）。"""

    def __init__(self, store: SyncStore, favorites_service, hlc):
        super().__init__(store, hlc, favorites_service=favorites_service)
