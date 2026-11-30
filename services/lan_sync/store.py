"""同步记录存储（SQLite，``<数据目录>/sync.db``）。

每条记录以 (实体, 键, 字段) 为单位保存值与该值的 HLC，因此合并是字段级的
Last-Writer-Wins：两台设备同时改不同字段不会互相覆盖，改同一字段时以 HLC
较大者为准。收藏的删除通过 ``present=false`` 记录（墓碑）表达。

M1 只支持收藏一种实体，表结构不做实体分表，后续接入订阅源时直接复用。
"""

import json
import os
import sqlite3
import threading

from .hlc import hlc_key, parse_hlc

_SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    entity TEXT NOT NULL,
    key    TEXT NOT NULL,
    field  TEXT NOT NULL,
    value  TEXT NOT NULL,
    hlc    TEXT NOT NULL,
    PRIMARY KEY (entity, key, field)
);
CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);
"""


class SyncStore:
    def __init__(self, path: str):
        self._path = path
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    # ------------------------------------------------------------------ meta
    def get_meta(self, key: str, default=None):
        with self._lock:
            row = self._conn.execute('SELECT v FROM meta WHERE k = ?', (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row[0])
        except (TypeError, ValueError):
            return default

    def set_meta(self, key: str, value):
        raw = json.dumps(value, ensure_ascii=False)
        with self._lock, self._conn:
            self._conn.execute(
                'INSERT INTO meta (k, v) VALUES (?, ?) '
                'ON CONFLICT(k) DO UPDATE SET v = excluded.v',
                (key, raw),
            )

    # --------------------------------------------------------------- records
    @staticmethod
    def _normalize(record):
        if not isinstance(record, dict):
            return None
        entity = record.get('entity')
        key = record.get('key')
        field = record.get('field')
        hlc = record.get('hlc')
        if not isinstance(entity, str) or not isinstance(key, str) or not isinstance(field, str):
            return None
        if not entity or not key or not field:
            return None
        if parse_hlc(hlc) is None:
            return None
        if 'value' not in record:
            return None
        return entity, key, field, hlc, record.get('value')

    def merge_records(self, records) -> int:
        """按字段 HLC 合并记录，返回实际写入（有更新）的条数。"""
        if not records:
            return 0
        applied = 0
        with self._lock, self._conn:
            for record in records:
                normalized = self._normalize(record)
                if normalized is None:
                    continue
                entity, key, field, hlc, value = normalized
                row = self._conn.execute(
                    'SELECT hlc FROM records WHERE entity = ? AND key = ? AND field = ?',
                    (entity, key, field),
                ).fetchone()
                if row is not None and hlc_key(hlc) <= hlc_key(row[0]):
                    continue
                raw = json.dumps(value, ensure_ascii=False)
                self._conn.execute(
                    'INSERT INTO records (entity, key, field, value, hlc) VALUES (?, ?, ?, ?, ?) '
                    'ON CONFLICT(entity, key, field) DO UPDATE SET '
                    'value = excluded.value, hlc = excluded.hlc',
                    (entity, key, field, raw, hlc),
                )
                applied += 1
        return applied

    def records(self, entity=None):
        sql = 'SELECT entity, key, field, value, hlc FROM records'
        params = ()
        if entity is not None:
            sql += ' WHERE entity = ?'
            params = (entity,)
        sql += ' ORDER BY entity, key, field'
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        result = []
        for entity_name, key, field, raw_value, hlc in rows:
            try:
                value = json.loads(raw_value)
            except (TypeError, ValueError):
                continue
            result.append({
                'entity': entity_name,
                'key': key,
                'field': field,
                'value': value,
                'hlc': hlc,
            })
        return result

    def get_record(self, entity: str, key: str, field: str):
        with self._lock:
            row = self._conn.execute(
                'SELECT value, hlc FROM records WHERE entity = ? AND key = ? AND field = ?',
                (entity, key, field),
            ).fetchone()
        if row is None:
            return None
        try:
            value = json.loads(row[0])
        except (TypeError, ValueError):
            return None
        return {'entity': entity, 'key': key, 'field': field, 'value': value, 'hlc': row[1]}

    def count(self, entity=None) -> int:
        sql = 'SELECT COUNT(*) FROM records'
        params = ()
        if entity is not None:
            sql += ' WHERE entity = ?'
            params = (entity,)
        with self._lock:
            return int(self._conn.execute(sql, params).fetchone()[0])

    def close(self):
        with self._lock:
            try:
                self._conn.commit()
                self._conn.close()
            except sqlite3.Error:
                pass
