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
import time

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
CREATE TABLE IF NOT EXISTS conflicts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity TEXT NOT NULL,
    key TEXT NOT NULL,
    field TEXT NOT NULL,
    winner TEXT NOT NULL,
    local_value TEXT NOT NULL,
    remote_value TEXT NOT NULL,
    local_hlc TEXT NOT NULL,
    remote_hlc TEXT NOT NULL,
    device TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (entity, key, field, remote_hlc, local_hlc)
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

    def merge_records(self, records, detect_conflicts: bool = False) -> int:
        """按字段 HLC 合并记录，返回实际写入（有更新）的条数。

        ``detect_conflicts=True`` 用于合并对端快照：当同一个 (实体, 键, 字段)
        两边写的值不同、且来自不同设备时，记一条冲突，标明最终采用哪一边，
        供界面展示。本地变更捕获不走这个分支，避免自己改自己也算冲突。
        """
        if not records:
            return 0
        applied = 0
        conflicts = 0
        with self._lock, self._conn:
            for record in records:
                normalized = self._normalize(record)
                if normalized is None:
                    continue
                entity, key, field, hlc, value = normalized
                row = self._conn.execute(
                    'SELECT value, hlc FROM records WHERE entity = ? AND key = ? AND field = ?',
                    (entity, key, field),
                ).fetchone()
                if row is not None and hlc_key(hlc) <= hlc_key(row[1]):
                    if detect_conflicts and self._is_conflict(row[0], row[1], value, hlc):
                        self._insert_conflict(entity, key, field, 'local',
                                              row[0], value, row[1], hlc)
                        conflicts += 1
                    continue
                if row is not None and detect_conflicts and self._is_conflict(
                        row[0], row[1], value, hlc):
                    self._insert_conflict(entity, key, field, 'remote',
                                          row[0], value, row[1], hlc)
                    conflicts += 1
                raw = json.dumps(value, ensure_ascii=False)
                self._conn.execute(
                    'INSERT INTO records (entity, key, field, value, hlc) VALUES (?, ?, ?, ?, ?) '
                    'ON CONFLICT(entity, key, field) DO UPDATE SET '
                    'value = excluded.value, hlc = excluded.hlc',
                    (entity, key, field, raw, hlc),
                )
                applied += 1
            if conflicts:
                self._conn.execute(
                    'DELETE FROM conflicts WHERE id NOT IN '
                    '(SELECT id FROM conflicts ORDER BY id DESC LIMIT 200)')
        return applied

    @staticmethod
    def _is_conflict(local_raw, local_hlc, remote_value, remote_hlc) -> bool:
        try:
            local_value = json.loads(local_raw)
        except (TypeError, ValueError):
            return False
        if local_value == remote_value:
            return False
        if local_hlc == remote_hlc:
            return False
        local_parsed = parse_hlc(local_hlc)
        remote_parsed = parse_hlc(remote_hlc)
        if local_parsed is None or remote_parsed is None:
            return False
        # 同一台设备自己的连续写入不算冲突
        return local_parsed[2] != remote_parsed[2]

    def _insert_conflict(self, entity, key, field, winner,
                         local_raw, remote_value, local_hlc, remote_hlc):
        device = (parse_hlc(remote_hlc) or (0, 0, ''))[2]
        self._conn.execute(
            'INSERT OR IGNORE INTO conflicts '
            '(entity, key, field, winner, local_value, remote_value, '
            ' local_hlc, remote_hlc, device, created_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (entity, key, field, winner,
             local_raw,
             json.dumps(remote_value, ensure_ascii=False),
             local_hlc, remote_hlc, device,
             time.strftime('%Y-%m-%d %H:%M:%S')),
        )

    def conflicts(self, limit: int = 20):
        """最近的冲突记录，新的在前。"""
        with self._lock:
            rows = self._conn.execute(
                'SELECT id, entity, key, field, winner, local_value, remote_value, '
                '       local_hlc, remote_hlc, device, created_at '
                'FROM conflicts ORDER BY id DESC LIMIT ?',
                (max(1, int(limit)),),
            ).fetchall()
        result = []
        for row in rows:
            item = {
                'id': row[0], 'entity': row[1], 'key': row[2], 'field': row[3],
                'winner': row[4], 'local_hlc': row[7], 'remote_hlc': row[8],
                'device': row[9], 'created_at': row[10],
            }
            for name, raw in (('local_value', row[5]), ('remote_value', row[6])):
                try:
                    item[name] = json.loads(raw)
                except (TypeError, ValueError):
                    item[name] = raw
            result.append(item)
        return result

    def count_conflicts(self) -> int:
        with self._lock:
            return int(self._conn.execute('SELECT COUNT(*) FROM conflicts').fetchone()[0])

    def clear_conflicts(self):
        with self._lock, self._conn:
            self._conn.execute('DELETE FROM conflicts')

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
