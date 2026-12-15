"""本地音乐库 — SQLite 索引 + 后台增量扫描。

三件核心行为：

- **增量**：只重读 ``mtime`` 或 ``size`` 变化的文件，其余直接跳过；
  变更与删除都按 200 条一批提交；
- **不抢主循环**：扫描线程每处理 200 项或累计 20 条变更就让出一次主循环，
  单次让出最多 15ms；进度信号按 1 秒节流；
- **挂起而不是删除**：外接盘 / 网络盘离线时，该根目录下的条目移入 pending
  集合；根目录恢复可访问后，下一次扫描（或 ``recover_offline_roots`` 定时
  检查）自动把条目还原回库里，不会因为一次掉线就丢掉整块音乐库。

扫描线程与查询线程各自持有 SQLite 连接（WAL + busy_timeout），互不阻塞。
"""

import os
import sqlite3
import threading
import time
from typing import Iterable, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from core.log_manager import global_logger as logger
from services.music_cover_service import cover_cache_key
from utils.app_paths import get_data_dir

# 与播放侧保持一致的音乐扩展名（含无损与容器格式）
AUDIO_EXTENSIONS = (
    '.mp3', '.flac', '.wav', '.aac', '.ogg', '.oga', '.opus', '.wma', '.m4a',
    '.m4b', '.ape', '.alac', '.aiff', '.aif', '.wv', '.tta', '.dts', '.ac3',
    '.mid', '.midi', '.dsf', '.dff', '.mka', '.mp2',
)

# 扫描时跳过的目录：版本库与回收站不是音乐
SKIP_DIRS = ('.git', '.svn', '.hg', '$RECYCLE.BIN', 'System Volume Information')

DB_FILENAME = 'music_library.db'

SCAN_BATCH = 200
YIELD_EVERY_ITEMS = 200
YIELD_EVERY_CHANGES = 20
YIELD_MAX_SEC = 0.015
PROGRESS_INTERVAL_SEC = 1.0

_MTIME_EPSILON = 1e-6

_CREATE_SQL = (
    """CREATE TABLE IF NOT EXISTS tracks(
        path TEXT PRIMARY KEY,
        root TEXT NOT NULL DEFAULT '',
        mtime REAL NOT NULL DEFAULT 0,
        size INTEGER NOT NULL DEFAULT 0,
        title TEXT NOT NULL DEFAULT '',
        artist TEXT NOT NULL DEFAULT '',
        album TEXT NOT NULL DEFAULT '',
        duration REAL NOT NULL DEFAULT 0,
        cover_key TEXT NOT NULL DEFAULT '',
        added_at INTEGER NOT NULL DEFAULT 0,
        updated_at INTEGER NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS idx_tracks_root ON tracks(root)",
    "CREATE INDEX IF NOT EXISTS idx_tracks_album ON tracks(artist, album)",
    """CREATE TABLE IF NOT EXISTS roots(
        path TEXT PRIMARY KEY,
        added_at INTEGER NOT NULL DEFAULT 0,
        last_scan INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS pending(
        path TEXT PRIMARY KEY,
        root TEXT NOT NULL DEFAULT '',
        mtime REAL NOT NULL DEFAULT 0,
        size INTEGER NOT NULL DEFAULT 0,
        title TEXT NOT NULL DEFAULT '',
        artist TEXT NOT NULL DEFAULT '',
        album TEXT NOT NULL DEFAULT '',
        duration REAL NOT NULL DEFAULT 0,
        cover_key TEXT NOT NULL DEFAULT '',
        since INTEGER NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS idx_pending_root ON pending(root)",
)

_UPSERT_SQL = """INSERT INTO tracks(
        path, root, mtime, size, title, artist, album, duration, cover_key,
        added_at, updated_at)
    VALUES(?,?,?,?,?,?,?,?,?,?,?)
    ON CONFLICT(path) DO UPDATE SET
        root=excluded.root,
        mtime=excluded.mtime,
        size=excluded.size,
        title=excluded.title,
        artist=excluded.artist,
        album=excluded.album,
        duration=excluded.duration,
        cover_key=excluded.cover_key,
        updated_at=excluded.updated_at"""


def _clean_tag(value) -> str:
    """标签值转文本：兼容 ID3 帧（.text）、列表与普通字符串。"""
    if value is None:
        return ''
    frame_text = getattr(value, 'text', None)
    if frame_text is not None:
        return _clean_tag(frame_text)
    if isinstance(value, (list, tuple)):
        for item in value:
            text = _clean_tag(item)
            if text:
                return text
        return ''
    if isinstance(value, bytes):
        try:
            return value.decode('utf-8', 'ignore').strip()
        except Exception:
            return ''
    return str(value).strip()


def _tag_text(tags, keys) -> str:
    if not tags:
        return ''
    for key in keys:
        try:
            value = tags.get(key)
        except Exception:
            value = None
        text = _clean_tag(value)
        if text:
            return text
    return ''


_TITLE_KEYS = ('TIT2', 'title', 'TITLE', '\xa9nam', 'Title')
_ARTIST_KEYS = ('TPE1', 'artist', 'ARTIST', '\xa9ART', 'Author')
_ALBUM_KEYS = ('TALB', 'album', 'ALBUM', '\xa9alb', 'WM/AlbumTitle')


def read_track_metadata(path: str) -> dict:
    """读取标题/艺术家/专辑/时长；失败时回退到文件名，绝不抛异常。"""
    title = artist = album = ''
    duration = 0.0
    try:
        import mutagen
        # 不走 easy=True：WAVE/APE 等格式没有 easy 映射，会拿到裸 ID3 键
        audio = mutagen.File(path)  # type: ignore[reportPrivateImportUsage]
        if audio is not None:
            tags = getattr(audio, 'tags', None)
            title = _tag_text(tags, _TITLE_KEYS)
            artist = _tag_text(tags, _ARTIST_KEYS)
            album = _tag_text(tags, _ALBUM_KEYS)
            info = getattr(audio, 'info', None)
            length = getattr(info, 'length', 0) if info is not None else 0
            try:
                duration = float(length or 0)
            except (TypeError, ValueError):
                duration = 0.0
    except Exception as e:
        logger.debug(f"解析音乐元数据失败: {path} ({e})")
    if not title:
        title = os.path.splitext(os.path.basename(path))[0]
    return {'title': title, 'artist': artist, 'album': album, 'duration': duration}


def chunked(items: list, size: int) -> Iterable[list]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


class MusicLibraryService(QObject):
    """音乐库服务：扫描、查询、挂起与恢复。"""

    # 本次要扫描的根目录数量
    scan_started = Signal(int)
    # 进度（最多 1 秒一次），字段见 _progress_payload
    scan_progress = Signal(dict)
    # 扫描结束汇总
    scan_finished = Signal(dict)
    # 至少一批变更已提交，界面可刷新
    library_changed = Signal()

    def __init__(self, parent=None, db_path: Optional[str] = None):
        super().__init__(parent)
        self._db_path = db_path or os.path.join(get_data_dir(), DB_FILENAME)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._pump = None
        self._last_progress = 0.0
        self._scan_started_at = 0.0
        self._auto_recover_timer: Optional[QTimer] = None
        self._recover_thread: Optional[threading.Thread] = None
        self._schema_ready = False
        self._ensure_schema()

    # ---------- 基础设施 ----------
    @property
    def db_path(self) -> str:
        return self._db_path

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        for pragma in ('PRAGMA journal_mode=WAL', 'PRAGMA synchronous=NORMAL',
                       'PRAGMA busy_timeout=10000'):
            try:
                conn.execute(pragma)
            except sqlite3.Error as e:
                logger.debug(f"SQLite 配置失败({pragma}): {e}")
        return conn

    def _ensure_schema(self):
        if self._schema_ready:
            return
        try:
            os.makedirs(os.path.dirname(self._db_path) or '.', exist_ok=True)
            conn = self._connect()
        except (OSError, sqlite3.Error) as e:
            logger.error(f"打开音乐库数据库失败: {self._db_path} ({e})")
            return
        try:
            with conn:
                for sql in _CREATE_SQL:
                    conn.execute(sql)
            self._schema_ready = True
        except sqlite3.Error as e:
            logger.error(f"创建音乐库表失败: {e}")
        finally:
            conn.close()

    def set_event_pump(self, pump) -> None:
        """注入主循环泵：``pump(max_ms)`` 在当前主线程处理事件，最多 max_ms 毫秒。"""
        self._pump = pump

    def _yield_to_main_loop(self):
        """扫描阶段让出主循环：单次最多 15ms，超时就继续扫描，绝不卡死。"""
        pump = self._pump
        if pump is None:
            time.sleep(0)
            return
        done = threading.Event()

        def _run_pump():
            try:
                pump(int(YIELD_MAX_SEC * 1000))
            except Exception as e:
                logger.debug(f"扫描让出主循环失败: {e}")
            finally:
                done.set()

        try:
            from utils.thread_safety import invoke_on_thread
            invoke_on_thread(self, _run_pump)
        except Exception:
            time.sleep(0)
            return
        done.wait(YIELD_MAX_SEC)

    # ---------- 根目录管理 ----------
    def add_root(self, path: str) -> bool:
        """登记一个音乐根目录；返回是否新增。"""
        if not path:
            return False
        root = os.path.abspath(os.path.expanduser(str(path)))
        if not os.path.isdir(root):
            return False
        try:
            conn = self._connect()
        except sqlite3.Error as e:
            logger.error(f"登记音乐根目录失败: {e}")
            return False
        try:
            with conn:
                cursor = conn.execute(
                    "INSERT OR IGNORE INTO roots(path, added_at, last_scan) VALUES(?,?,0)",
                    (root, int(time.time())))
            return bool(cursor.rowcount and cursor.rowcount > 0)
        except sqlite3.Error as e:
            logger.error(f"登记音乐根目录失败: {root} ({e})")
            return False
        finally:
            conn.close()

    def remove_root(self, path: str, delete_tracks: bool = True) -> int:
        """移除根目录；默认同时清掉它下面的库条目与挂起条目。"""
        if not path:
            return 0
        root = os.path.abspath(os.path.expanduser(str(path)))
        removed = 0
        try:
            conn = self._connect()
        except sqlite3.Error as e:
            logger.error(f"移除音乐根目录失败: {e}")
            return 0
        try:
            with conn:
                conn.execute("DELETE FROM roots WHERE path=?", (root,))
                if delete_tracks:
                    cursor = conn.execute("DELETE FROM tracks WHERE root=?", (root,))
                    removed = cursor.rowcount or 0
                    conn.execute("DELETE FROM pending WHERE root=?", (root,))
            return removed
        except sqlite3.Error as e:
            logger.error(f"移除音乐根目录失败: {root} ({e})")
            return 0
        finally:
            conn.close()

    def roots(self) -> list:
        try:
            conn = self._connect()
        except sqlite3.Error:
            return []
        try:
            rows = conn.execute("SELECT path, added_at, last_scan FROM roots ORDER BY path")
            return [dict(row) for row in rows]
        except sqlite3.Error:
            return []
        finally:
            conn.close()

    # ---------- 扫描 ----------
    def is_scanning(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    def start_scan(self, full: bool = False) -> bool:
        """启动后台增量扫描；已在扫描时返回 False。"""
        if self.is_scanning():
            return False
        roots = [row['path'] for row in self.roots()]
        if not roots:
            self.scan_finished.emit(self._empty_summary())
            return False
        self._stop.clear()
        self._scan_started_at = time.perf_counter()
        self._last_progress = 0.0
        self.scan_started.emit(len(roots))
        self._thread = threading.Thread(
            target=self._scan_worker, args=(roots, full),
            daemon=True, name="music-library-scan")
        self._thread.start()
        return True

    def stop_scan(self):
        self._stop.set()

    def _empty_summary(self) -> dict:
        return {'roots': 0, 'scanned': 0, 'added': 0, 'updated': 0, 'removed': 0,
                'unchanged': 0, 'pending': 0, 'offline_roots': [], 'errors': 0,
                'stopped': False, 'elapsed': 0.0}

    def _scan_worker(self, roots: list, full: bool):
        summary = self._empty_summary()
        summary['roots'] = len(roots)
        conn = None
        try:
            conn = self._connect()
            with conn:
                for sql in _CREATE_SQL:
                    conn.execute(sql)
            for root in roots:
                if self._stop.is_set():
                    summary['stopped'] = True
                    break
                self._scan_root(conn, root, summary, full)
        except Exception as e:
            summary['errors'] += 1
            logger.error(f"音乐库扫描失败: {e}", exc_info=True)
        finally:
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            summary['elapsed'] = round(time.perf_counter() - self._scan_started_at, 3)
            self._emit_progress('', summary, force=True)
            self._thread = None
            try:
                self.scan_finished.emit(summary)
            except RuntimeError:
                pass

    def _scan_root(self, conn: sqlite3.Connection, root: str, summary: dict, full: bool):
        if not self._root_accessible(root):
            moved = self._move_root_to_pending(conn, root)
            summary['pending'] += moved
            summary['offline_roots'].append(root)
            logger.info(f"音乐根目录离线，{moved} 条进入挂起集合: {root}")
            self._emit_progress(root, summary, force=True)
            return

        existing = {
            row['path']: (row['mtime'], row['size'])
            for row in conn.execute("SELECT path, mtime, size FROM tracks WHERE root=?", (root,))
        }
        seen = set()
        pending_rows = []
        changes_since_yield = 0
        items = 0
        completed = True
        now = int(time.time())

        def _on_walk_error(error):
            nonlocal completed
            completed = False
            summary['errors'] += 1
            logger.warning(f"音乐目录遍历失败，本轮不删条目: {error}")

        for directory, dirnames, filenames in os.walk(root, onerror=_on_walk_error):
            dirnames[:] = sorted(d for d in dirnames
                                 if not d.startswith('.') and d not in SKIP_DIRS)
            for name in sorted(filenames):
                if self._stop.is_set():
                    completed = False
                    summary['stopped'] = True
                    break
                if os.path.splitext(name)[1].lower() not in AUDIO_EXTENSIONS:
                    continue
                path = os.path.join(directory, name)
                try:
                    stat = os.stat(path)
                except OSError:
                    continue
                items += 1
                summary['scanned'] += 1
                seen.add(path)
                previous = existing.get(path)
                unchanged = (
                    not full and previous is not None
                    and abs(previous[0] - stat.st_mtime) < _MTIME_EPSILON
                    and previous[1] == stat.st_size)
                if unchanged:
                    summary['unchanged'] += 1
                else:
                    meta = read_track_metadata(path)
                    pending_rows.append((
                        path, root, stat.st_mtime, stat.st_size,
                        meta['title'], meta['artist'], meta['album'], meta['duration'],
                        cover_cache_key(path), now, now,
                    ))
                    changes_since_yield += 1
                    if previous is None:
                        summary['added'] += 1
                    else:
                        summary['updated'] += 1
                if len(pending_rows) >= SCAN_BATCH:
                    self._flush_upserts(conn, pending_rows)
                    pending_rows = []
                if items % YIELD_EVERY_ITEMS == 0 or changes_since_yield >= YIELD_EVERY_CHANGES:
                    # 每 200 项或 20 条变更让出一次主循环（单次上限 15ms）
                    self._yield_to_main_loop()
                    changes_since_yield = 0
                self._emit_progress(root, summary)
            if self._stop.is_set():
                break

        if pending_rows:
            self._flush_upserts(conn, pending_rows)

        if not completed:
            # 遍历被中断或出错：保留旧条目，等下一轮再判定删除
            self._emit_progress(root, summary, force=True)
            return

        stale = [path for path in existing if path not in seen]
        for batch in chunked(stale, SCAN_BATCH):
            placeholders = ','.join('?' * len(batch))
            with conn:
                conn.execute(f"DELETE FROM tracks WHERE path IN ({placeholders})", batch)
            summary['removed'] += len(batch)
            self.library_changed.emit()

        with conn:
            # 根目录已恢复可访问：先前挂起的条目已在本次遍历中重新入库，清掉挂起集合
            conn.execute("DELETE FROM pending WHERE root=?", (root,))
            conn.execute("UPDATE roots SET last_scan=? WHERE path=?", (int(time.time()), root))
        self._emit_progress(root, summary, force=True)

    def _flush_upserts(self, conn: sqlite3.Connection, rows: list):
        if not rows:
            return
        try:
            with conn:
                conn.executemany(_UPSERT_SQL, rows)
        except sqlite3.Error as e:
            logger.error(f"提交音乐库变更失败: {e}")
            return
        try:
            self.library_changed.emit()
        except RuntimeError:
            pass

    @staticmethod
    def _root_accessible(root: str) -> bool:
        """根目录是否可访问：掉线的外接盘/网络盘在这里被判为不可访问。"""
        if not root or not os.path.isdir(root):
            return False
        try:
            os.listdir(root)
        except OSError:
            return False
        return True

    def _move_root_to_pending(self, conn: sqlite3.Connection, root: str) -> int:
        """根目录离线：条目整块搬进挂起集合，保留元数据以便恢复。"""
        now = int(time.time())
        try:
            with conn:
                conn.execute(
                    """INSERT OR REPLACE INTO pending(
                           path, root, mtime, size, title, artist, album, duration,
                           cover_key, since)
                       SELECT path, root, mtime, size, title, artist, album, duration,
                              cover_key, ?
                       FROM tracks WHERE root=?""", (now, root))
                cursor = conn.execute("DELETE FROM tracks WHERE root=?", (root,))
            return cursor.rowcount or 0
        except sqlite3.Error as e:
            logger.error(f"标记音乐库挂起失败: {root} ({e})")
            return 0

    def _emit_progress(self, root: str, summary: dict, force: bool = False):
        now = time.perf_counter()
        if not force and now - self._last_progress < PROGRESS_INTERVAL_SEC:
            return
        self._last_progress = now
        payload = {
            'root': root,
            'scanned': summary['scanned'],
            'added': summary['added'],
            'updated': summary['updated'],
            'removed': summary['removed'],
            'unchanged': summary['unchanged'],
            'pending': summary['pending'],
            'offline_roots': list(summary['offline_roots']),
            'elapsed': round(now - self._scan_started_at, 1) if self._scan_started_at else 0.0,
        }
        try:
            self.scan_progress.emit(payload)
        except RuntimeError:
            pass

    # ---------- 挂起恢复 ----------
    def roots_with_pending(self) -> list:
        try:
            conn = self._connect()
        except sqlite3.Error:
            return []
        try:
            rows = conn.execute("SELECT DISTINCT root FROM pending ORDER BY root")
            return [row['root'] for row in rows]
        except sqlite3.Error:
            return []
        finally:
            conn.close()

    def pending_count(self, root: Optional[str] = None) -> int:
        try:
            conn = self._connect()
        except sqlite3.Error:
            return 0
        try:
            if root:
                row = conn.execute("SELECT COUNT(*) FROM pending WHERE root=?", (root,)).fetchone()
            else:
                row = conn.execute("SELECT COUNT(*) FROM pending").fetchone()
            return int(row[0]) if row else 0
        except sqlite3.Error:
            return 0
        finally:
            conn.close()

    def recover_offline_roots(self) -> list:
        """根目录重新挂载后自动恢复：可访问的挂起根立刻触发增量扫描。"""
        if self.is_scanning():
            return []
        recovered = [root for root in self.roots_with_pending() if self._root_accessible(root)]
        if recovered:
            logger.info(f"音乐根目录已恢复，开始增量扫描: {recovered}")
            self.start_scan()
        return recovered

    def _auto_recover_check(self):
        """定时检查入口：探测放在后台线程，避免掉线的网络盘把界面卡住。"""
        if self.is_scanning():
            return
        if self._recover_thread is not None and self._recover_thread.is_alive():
            return
        self._recover_thread = threading.Thread(
            target=self.recover_offline_roots, daemon=True, name="music-root-check")
        self._recover_thread.start()

    def start_auto_recover(self, interval_ms: int = 20000):
        """周期性检查挂起的根目录（由界面/主窗口调用）。"""
        if self._auto_recover_timer is not None:
            return
        timer = QTimer(self)
        timer.setInterval(max(5000, int(interval_ms)))
        timer.timeout.connect(self._auto_recover_check)
        timer.start()
        self._auto_recover_timer = timer

    # ---------- 查询 ----------
    def _build_query(self, search: str, root: Optional[str]):
        where = []
        params: list = []
        if root:
            where.append("root=?")
            params.append(os.path.abspath(os.path.expanduser(str(root))))
        if search:
            like = f"%{search}%"
            where.append("(title LIKE ? OR artist LIKE ? OR album LIKE ? OR path LIKE ?)")
            params.extend([like, like, like, like])
        return (' WHERE ' + ' AND '.join(where)) if where else '', params

    def query_tracks(self, search: str = '', limit: int = 200, offset: int = 0,
                     root: Optional[str] = None) -> list:
        clause, params = self._build_query(search, root)
        sql = ("SELECT path, root, title, artist, album, duration, cover_key, mtime, size "
               "FROM tracks" + clause +
               " ORDER BY artist COLLATE NOCASE, album COLLATE NOCASE, "
               "title COLLATE NOCASE, path LIMIT ? OFFSET ?")
        params.extend([max(1, int(limit)), max(0, int(offset))])
        try:
            conn = self._connect()
        except sqlite3.Error as e:
            logger.error(f"查询音乐库失败: {e}")
            return []
        try:
            return [dict(row) for row in conn.execute(sql, params)]
        except sqlite3.Error as e:
            logger.error(f"查询音乐库失败: {e}")
            return []
        finally:
            conn.close()

    def count_tracks(self, search: str = '', root: Optional[str] = None) -> int:
        clause, params = self._build_query(search, root)
        try:
            conn = self._connect()
        except sqlite3.Error:
            return 0
        try:
            row = conn.execute("SELECT COUNT(*) FROM tracks" + clause, params).fetchone()
            return int(row[0]) if row else 0
        except sqlite3.Error:
            return 0
        finally:
            conn.close()

    def stats(self) -> dict:
        return {
            'tracks': self.count_tracks(),
            'pending': self.pending_count(),
            'roots': len(self.roots()),
            'scanning': self.is_scanning(),
        }

    # ---------- 生命周期 ----------
    def shutdown(self):
        self._stop.set()
        timer = self._auto_recover_timer
        if timer is not None:
            try:
                timer.stop()
            except RuntimeError:
                pass
            self._auto_recover_timer = None
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=3)
        self._thread = None
