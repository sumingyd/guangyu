"""录制落盘：目录约定、任务表、索引与旁挂元数据（不依赖 Qt）。

目录一律在「导出目录/recordings」下，按 ``频道名/yyyyMMdd-HHmm-节目名.ts``
命名；每个录制文件旁写同名 ``.json`` 元数据，并在 recordings 根下维护
``index.json`` 供任务窗口读取，避免每次打开都扫目录。
"""

import json
import os
import re
import shutil
import time
from datetime import datetime
from typing import Dict, List, Optional

from core.log_manager import global_logger as logger
from utils.app_paths import get_export_dir, get_data_dir

RECORDINGS_SUBDIR = 'recordings'
TASK_FILE_NAME = 'recording_tasks.json'
INDEX_FILE_NAME = 'index.json'
INDEX_VERSION = 1

# Windows 与常见文件系统都不允许的字符，外加控制字符
_INVALID_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_MAX_COMPONENT_LEN = 40


def default_recordings_dir() -> str:
    return os.path.join(get_export_dir(), RECORDINGS_SUBDIR)


def default_task_file() -> str:
    return os.path.join(get_data_dir(), TASK_FILE_NAME)


def sanitize_component(text: str, fallback: str = '未命名', max_len: int = _MAX_COMPONENT_LEN) -> str:
    """把频道名/节目名清洗成可安全落盘的一段路径。

    非法字符替换成下划线，去掉首尾空白与点（Windows 不允许以点结尾），
    超长截断；清洗后为空时用 fallback，避免出现 ``.ts`` 这类无意义文件名。
    """
    value = _INVALID_CHARS.sub('_', str(text or ''))
    value = re.sub(r'\s+', ' ', value).strip().strip('.')
    if len(value) > max_len:
        value = value[:max_len].rstrip(' .')
    return value or fallback


def build_output_path(recordings_dir: str, channel_name: str, program_name: str,
                      start_ms: int, used_paths: Optional[set] = None) -> str:
    """生成 ``频道名/yyyyMMdd-HHmm-节目名.ts``，重名时追加序号。"""
    channel_dir = os.path.join(recordings_dir, sanitize_component(channel_name, '未知频道'))
    try:
        stamp = datetime.fromtimestamp(int(start_ms or 0) / 1000).strftime('%Y%m%d-%H%M')
    except (OSError, OverflowError, ValueError):
        stamp = datetime.now().strftime('%Y%m%d-%H%M')
    base = f"{stamp}-{sanitize_component(program_name, '录制')}"
    used = used_paths if isinstance(used_paths, set) else set()
    candidate = os.path.join(channel_dir, f"{base}.ts")
    index = 2
    while candidate in used or os.path.exists(candidate):
        candidate = os.path.join(channel_dir, f"{base}-{index}.ts")
        index += 1
    return candidate


def _read_json(path: str, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path: str, data) -> bool:
    """原子写入：先写临时文件再替换，避免进程中断留下半截 JSON。"""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.tmp"
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except OSError as e:
        logger.error(f"写入录制 JSON 失败({path}): {e}")
        return False


def metadata_path_for(ts_path: str) -> str:
    return os.path.splitext(ts_path)[0] + '.json'


class RecordingStore:
    """录制目录、任务表与索引的读写入口。"""

    def __init__(self, recordings_dir: Optional[str] = None,
                 task_file: Optional[str] = None):
        self.recordings_dir = recordings_dir or default_recordings_dir()
        self.task_file = task_file or default_task_file()

    # ---------- 配置变化 ----------
    def set_recordings_dir(self, path: str):
        if not path:
            return
        self.recordings_dir = path

    def ensure_dir(self) -> bool:
        try:
            os.makedirs(self.recordings_dir, exist_ok=True)
            return True
        except OSError as e:
            logger.error(f"创建录制目录失败({self.recordings_dir}): {e}")
            return False

    @property
    def index_file(self) -> str:
        return os.path.join(self.recordings_dir, INDEX_FILE_NAME)

    # ---------- 任务表 ----------
    def load_tasks(self) -> List[Dict]:
        data = _read_json(self.task_file, {})
        tasks = data.get('tasks') if isinstance(data, dict) else None
        if not isinstance(tasks, list):
            return []
        return [item for item in tasks if isinstance(item, dict)]

    def save_tasks(self, tasks: List[Dict]) -> bool:
        return _write_json(self.task_file, {
            'version': 1,
            'updated_ms': int(time.time() * 1000),
            'tasks': list(tasks),
        })

    # ---------- 索引 ----------
    def load_index(self) -> List[Dict]:
        data = _read_json(self.index_file, {})
        items = data.get('recordings') if isinstance(data, dict) else None
        if not isinstance(items, list):
            return []
        return [item for item in items if isinstance(item, dict)]

    def upsert_index_entry(self, entry: Dict) -> None:
        """按文件路径更新索引条目；索引只做展示用，写失败不影响录制。"""
        if not isinstance(entry, dict) or not entry.get('file_path'):
            return
        self.ensure_dir()
        items = [item for item in self.load_index()
                 if item.get('file_path') != entry['file_path']]
        items.append(dict(entry, updated_ms=int(time.time() * 1000)))
        items.sort(key=lambda item: int(item.get('start_ms') or 0), reverse=True)
        _write_json(self.index_file, {
            'version': INDEX_VERSION,
            'updated_ms': int(time.time() * 1000),
            'recordings': items,
        })

    # ---------- 旁挂元数据 ----------
    def write_metadata(self, file_path: str, meta: Dict) -> None:
        if not file_path:
            return
        payload = dict(meta or {})
        payload['file_path'] = file_path
        payload['updated_ms'] = int(time.time() * 1000)
        _write_json(metadata_path_for(file_path), payload)

    # ---------- 磁盘 ----------
    def available_bytes(self, path: Optional[str] = None) -> int:
        """查询所在分区的剩余空间。

        录制目录在首次开录前还不存在，不能直接 disk_usage 它；
        这里逐级向上找到第一个已存在的目录再查，全部不存在时退回当前目录。
        """
        target = os.path.abspath(path or self.recordings_dir or get_export_dir())
        candidate = target
        while candidate and not os.path.isdir(candidate):
            parent = os.path.dirname(candidate)
            if parent == candidate:
                break
            candidate = parent
        if not os.path.isdir(candidate):
            candidate = os.getcwd()
        try:
            return int(shutil.disk_usage(candidate).free)
        except OSError as e:
            logger.warning(f"查询磁盘剩余空间失败({candidate}): {e}")
            return 0

    def used_bytes(self) -> int:
        """recordings 目录下所有文件的总大小（含转好的 mp4 与元数据）。"""
        total = 0
        if not os.path.isdir(self.recordings_dir):
            return 0
        for root, _dirs, files in os.walk(self.recordings_dir):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(root, name))
                except OSError:
                    continue
        return total

    def file_size(self, path: str) -> int:
        try:
            return int(os.path.getsize(path))
        except (OSError, TypeError):
            return 0

    def remove_empty_file(self, path: str) -> bool:
        """删除 0 字节录制文件：失败时不能留下会被误当成成片的空文件。"""
        if not path:
            return False
        try:
            if os.path.exists(path) and os.path.getsize(path) == 0:
                os.remove(path)
                return True
        except OSError as e:
            logger.debug(f"删除空录制文件失败({path}): {e}")
        return False
