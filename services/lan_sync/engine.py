"""收藏同步引擎：本地变更捕获、远端记录合并、合并结果写回收藏真源。

收藏以频道 URL 为键，``present`` 字段表示是否收藏；名称/台标/分组/tvg_id
作为独立字段参与字段级 LWW。空字符串不作为同步值写入，避免某台设备用
「空名称」覆盖另一台设备已有的名称。
"""

from .hlc import hlc_key
from .store import SyncStore

FAVORITE_ENTITY = 'favorite'
PRESENT_FIELD = 'present'
META_FIELDS = ('name', 'logo', 'group', 'tvg_id')


class FavoritesSyncEngine:
    def __init__(self, store: SyncStore, favorites_service, hlc):
        self._store = store
        self._favorites = favorites_service
        self._hlc = hlc

    # ------------------------------------------------------------- snapshot
    def snapshot(self):
        return self._store.records(FAVORITE_ENTITY)

    # --------------------------------------------------------- local capture
    def capture_local(self) -> int:
        """把本机收藏中尚未记录/已变化的部分写入同步记录，返回写入条数。"""
        local = {}
        for channel in self._favorites.get_favorites():
            url = str(channel.get('url') or '').strip()
            if url:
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
                writes.append(self._record(url, PRESENT_FIELD, True))
            current_meta = meta_map.get(url, {})
            for field in META_FIELDS:
                value = str(channel.get(field) or '').strip()
                if value and value != current_meta.get(field, ''):
                    writes.append(self._record(url, field, value))

        for url, present_row in present_map.items():
            if present_row['value'] is True and url not in local:
                writes.append(self._record(url, PRESENT_FIELD, False))

        if writes:
            self._store.merge_records(writes)
            self._persist_hlc()
        return len(writes)

    def _persist_hlc(self):
        try:
            self._store.set_meta('hlc', self._hlc.last_hlc())
        except Exception:  # noqa: BLE001 - 崩溃时最多回退到上一次水位，不阻塞同步
            pass

    def _record(self, url: str, field: str, value):
        return {
            'entity': FAVORITE_ENTITY,
            'key': url,
            'field': field,
            'value': value,
            'hlc': self._hlc.tick(),
        }

    # ----------------------------------------------------------------- merge
    def merge(self, records) -> int:
        """合并对端记录；先观察对端 HLC，保证之后的本地写入能压过已看到的值。"""
        valid = []
        for record in records or []:
            if not isinstance(record, dict):
                continue
            if record.get('entity') != FAVORITE_ENTITY:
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
        return self._store.merge_records(valid)

    # ----------------------------------------------------------------- apply
    def apply(self) -> int:
        """把合并后的记录写回收藏真源，返回发生变化的收藏条数。"""
        present_map = {}
        meta_map = {}
        for row in self._store.records(FAVORITE_ENTITY):
            field = row['field']
            if field == PRESENT_FIELD and isinstance(row['value'], bool):
                present_map[row['key']] = row
            elif field in META_FIELDS:
                meta_map.setdefault(row['key'], {})[field] = row['value']

        wanted = {url for url, row in present_map.items() if row['value'] is True}
        current = self._favorites.get_favorites()
        desired = []
        seen = set()
        for channel in current:
            url = str(channel.get('url') or '').strip()
            if url in wanted and url not in seen:
                desired.append(self._build(url, meta_map.get(url, {}), channel))
                seen.add(url)
        # 新出现的收藏按加入时间（present 字段的 HLC）排序，追加在已有序列表之后
        for url in sorted(wanted - seen, key=lambda item: hlc_key(present_map[item]['hlc'])):
            desired.append(self._build(url, meta_map.get(url, {}), None))

        changed = self._count_changes(current, desired)
        if changed:
            self._favorites.replace_favorites(desired)
        return changed

    def _build(self, url: str, meta: dict, fallback):
        base = fallback or {}
        return {
            'name': meta.get('name') or str(base.get('name') or ''),
            'url': url,
            'logo': meta.get('logo') or str(base.get('logo') or ''),
            'group': meta.get('group') or str(base.get('group') or ''),
            'tvg_id': meta.get('tvg_id') or str(base.get('tvg_id') or ''),
        }

    @staticmethod
    def _count_changes(current, desired) -> int:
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
