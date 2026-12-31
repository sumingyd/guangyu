"""录制调度服务：把纯逻辑决策落到真实线程、文件与任务表上。

职责边界：
- ``recording_planner`` 决定「何时开录 / 何时停 / 排队 / 磁盘不足」；
- ``recording_capture`` 负责真正写入字节（HTTP 直录或 ffmpeg）；
- 本模块负责秒级定时器、任务表持久化、元数据/索引更新与对外信号。

界面只与本服务交互，不直接碰采集线程。
"""

import os
import threading
import time
from datetime import datetime
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, QTimer, Signal

from core.log_manager import global_logger as logger
from services.recording_capture import RecordingSession
from services.recording_planner import (
    ACTION_FAIL, ACTION_QUEUE, ACTION_START, ACTION_STOP,
    DEFAULT_MAX_CONCURRENCY, DEFAULT_POST_ROLL_SEC, DEFAULT_PRE_ROLL_SEC,
    KIND_EPG, KIND_INSTANT, KIND_SCHEDULED, MIN_FREE_BYTES,
    RecordingPlanner, RecordingTask,
    STATUS_COMPLETED, STATUS_FAILED, STATUS_PENDING, STATUS_QUEUED,
    STATUS_RECORDING, STATUS_STOPPED,
    evaluate_disk, now_ms,
)
from services.recording_storage import (
    RecordingStore, build_output_path, default_recordings_dir,
)

RECORDING_SECTION = 'Recording'

# 默认设置：并发只放开一路，占用上限 0 表示不限制
DEFAULT_SETTINGS = {
    'dir': '',
    'pre_roll_sec': DEFAULT_PRE_ROLL_SEC,
    'post_roll_sec': DEFAULT_POST_ROLL_SEC,
    'max_concurrency': DEFAULT_MAX_CONCURRENCY,
    'max_disk_mb': 0,
    'keep_in_tray': True,
}

_DISK_CHECK_INTERVAL_SEC = 5.0
_PERSIST_INTERVAL_SEC = 10.0


def _to_int(value, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _to_bool(value, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def load_recording_settings(config_manager=None) -> Dict:
    """从 config.ini 的 [Recording] 段读取设置；缺失项用默认值。"""
    settings = dict(DEFAULT_SETTINGS)
    if config_manager is None:
        return settings
    try:
        settings['dir'] = str(config_manager.get_value(RECORDING_SECTION, 'dir', '') or '')
        settings['pre_roll_sec'] = max(0, _to_int(
            config_manager.get_value(RECORDING_SECTION, 'pre_roll_sec', DEFAULT_PRE_ROLL_SEC),
            DEFAULT_PRE_ROLL_SEC))
        settings['post_roll_sec'] = max(0, _to_int(
            config_manager.get_value(RECORDING_SECTION, 'post_roll_sec', DEFAULT_POST_ROLL_SEC),
            DEFAULT_POST_ROLL_SEC))
        settings['max_concurrency'] = max(1, _to_int(
            config_manager.get_value(RECORDING_SECTION, 'max_concurrency', DEFAULT_MAX_CONCURRENCY),
            DEFAULT_MAX_CONCURRENCY))
        settings['max_disk_mb'] = max(0, _to_int(
            config_manager.get_value(RECORDING_SECTION, 'max_disk_mb', 0), 0))
        settings['keep_in_tray'] = _to_bool(
            config_manager.get_value(RECORDING_SECTION, 'keep_in_tray', 'true'), True)
    except Exception as e:
        logger.warning(f"读取录制设置失败，使用默认值: {e}")
    return settings


def save_recording_settings(config_manager, settings: Dict) -> None:
    if config_manager is None or not settings:
        return
    try:
        config_manager.set_value(RECORDING_SECTION, 'dir', str(settings.get('dir', '')))
        config_manager.set_value(RECORDING_SECTION, 'pre_roll_sec',
                                 str(max(0, _to_int(settings.get('pre_roll_sec'), DEFAULT_PRE_ROLL_SEC))))
        config_manager.set_value(RECORDING_SECTION, 'post_roll_sec',
                                 str(max(0, _to_int(settings.get('post_roll_sec'), DEFAULT_POST_ROLL_SEC))))
        config_manager.set_value(RECORDING_SECTION, 'max_concurrency',
                                 str(max(1, _to_int(settings.get('max_concurrency'), DEFAULT_MAX_CONCURRENCY))))
        config_manager.set_value(RECORDING_SECTION, 'max_disk_mb',
                                 str(max(0, _to_int(settings.get('max_disk_mb'), 0))))
        config_manager.set_value(RECORDING_SECTION, 'keep_in_tray',
                                 'true' if settings.get('keep_in_tray', True) else 'false')
        config_manager.save_config()
    except Exception as e:
        logger.error(f"保存录制设置失败: {e}")


def iso_to_ms(value) -> int:
    """把 EPG 的 ISO 时间（或 datetime）转成毫秒时间戳；无法解析返回 0。"""
    if isinstance(value, datetime):
        return int(value.timestamp() * 1000)
    text = str(value or '').strip()
    if not text:
        return 0
    try:
        return int(datetime.fromisoformat(text).timestamp() * 1000)
    except (TypeError, ValueError):
        return 0


class RecordingService(QObject):
    """录制任务调度与状态机。"""

    tasks_changed = Signal()
    tick = Signal()
    task_finished = Signal(str)

    def __init__(self, config_manager=None, parent=None):
        super().__init__(parent)
        self._config = config_manager
        self._settings = load_recording_settings(config_manager)
        self._store = RecordingStore(self._settings.get('dir') or None)
        self._planner = self._build_planner(self._settings)
        self._tasks: List[RecordingTask] = []
        self._sessions: Dict[str, RecordingSession] = {}
        self._pending_stops: Dict[str, str] = {}
        self._disk_ok = True
        self._disk_reason = ''
        self._disk_checked_at = 0.0
        self._persist_at = 0.0
        self._dirty = False
        self._seq = 0
        self._closed = False
        self._load_tasks()
        self._recover_tasks()
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ---------- 初始化 ----------
    @staticmethod
    def _build_planner(settings: Dict) -> RecordingPlanner:
        return RecordingPlanner(
            pre_roll_sec=settings.get('pre_roll_sec', DEFAULT_PRE_ROLL_SEC),
            post_roll_sec=settings.get('post_roll_sec', DEFAULT_POST_ROLL_SEC),
            max_concurrency=settings.get('max_concurrency', DEFAULT_MAX_CONCURRENCY),
        )

    def _load_tasks(self):
        raw = self._store.load_tasks()
        self._tasks = [RecordingTask.from_dict(item) for item in raw]
        for task in self._tasks:
            if task.created_ms > self._seq:
                self._seq = task.created_ms
        logger.info(f"录制任务表已加载: {len(self._tasks)} 条")

    def _recover_tasks(self):
        """启动整理：上次没正常结束的录制标为失败，已错过的任务标为错过。"""
        decisions = self._planner.recover(self._tasks)
        if not decisions:
            return
        for decision in decisions:
            task = self._find_task(decision.task_id)
            if task is not None:
                self._mark_failed(task, decision.reason)
        self._persist(force=True)
        logger.info(f"启动整理录制任务: {len(decisions)} 条被标记（未正常结束或已错过）")

    # ---------- 对外查询 ----------
    @property
    def settings(self) -> Dict:
        return dict(self._settings)

    @property
    def store(self) -> RecordingStore:
        return self._store

    def get_tasks(self) -> List[RecordingTask]:
        return list(self._tasks)

    def get_task(self, task_id: str) -> Optional[RecordingTask]:
        return self._find_task(task_id)

    def active_tasks(self) -> List[RecordingTask]:
        return [t for t in self._tasks if t.status == STATUS_RECORDING]

    def active_count(self) -> int:
        return len(self.active_tasks())

    def elapsed_seconds(self) -> float:
        """已录时长取最长的一路，用于控制条与状态栏计时。"""
        elapsed = 0.0
        now = now_ms()
        for task in self.active_tasks():
            if task.started_ms:
                elapsed = max(elapsed, (now - task.started_ms) / 1000.0)
            else:
                elapsed = max(elapsed, task.recorded_seconds)
        return elapsed

    def has_scheduled(self, channel_name: str, program_name: str, start_ms: int) -> bool:
        """EPG 面板判断某节目是否已预约录制（按节目开始时间 ±1 秒匹配）。"""
        if start_ms <= 0:
            return False
        for task in self._tasks:
            if task.status in (STATUS_FAILED, STATUS_STOPPED, STATUS_COMPLETED):
                continue
            if task.channel_name != channel_name or task.program_name != program_name:
                continue
            if abs(int(task.start_ms or 0) - int(start_ms)) <= 1000:
                return True
        return False

    def check_disk(self) -> Tuple[bool, str]:
        """立即检查磁盘；开录前与设置保存后用它给出可读提示。"""
        self._refresh_disk()
        return self._disk_ok, self._disk_reason

    # ---------- 任务增删 ----------
    def _next_task_id(self) -> str:
        self._seq = max(self._seq + 1, now_ms())
        return f"rec_{self._seq}_{len(self._tasks) + 1}"

    def _channel_snapshot(self, channel: Dict) -> Dict:
        channel = channel if isinstance(channel, dict) else {}
        return {
            'channel_name': str(channel.get('name', '') or channel.get('url', '')),
            'url': str(channel.get('url', '')),
            'group': str(channel.get('group', '')),
            'tvg_id': str(channel.get('tvg_id', '')),
        }

    def _add_task(self, kind: str, channel: Dict, program_name: str,
                  start_ms: int, end_ms: int) -> Tuple[bool, str, Optional[RecordingTask]]:
        snapshot = self._channel_snapshot(channel)
        if not snapshot['url']:
            return False, '该频道没有可录制的地址', None
        now = now_ms()
        if end_ms and end_ms <= now:
            return False, '结束时间已过，无法创建录制任务', None
        if start_ms and start_ms > now and end_ms and end_ms <= start_ms:
            return False, '结束时间必须晚于开始时间', None
        for task in self._tasks:
            if task.status in (STATUS_FAILED, STATUS_STOPPED, STATUS_COMPLETED):
                continue
            if task.url != snapshot['url']:
                continue
            if kind == KIND_INSTANT and task.status in (STATUS_PENDING, STATUS_QUEUED, STATUS_RECORDING):
                return False, '该频道已有录制任务', None
            if abs(int(task.start_ms or 0) - int(start_ms or 0)) <= 1000:
                return False, '该时间段已有录制任务', None
        task = RecordingTask(
            id=self._next_task_id(),
            channel_name=snapshot['channel_name'],
            url=snapshot['url'],
            group=snapshot['group'],
            tvg_id=snapshot['tvg_id'],
            program_name=program_name,
            start_ms=int(start_ms or now),
            end_ms=int(end_ms or 0),
            status=STATUS_PENDING,
            kind=kind,
            created_ms=now,
        )
        self._tasks.append(task)
        self._persist(force=True)
        self.tasks_changed.emit()
        logger.info(f"新增录制任务: {task.channel_name} - {task.program_name} "
                    f"({kind}, {task.start_ms}~{task.end_ms})")
        return True, '已加入录制任务', task

    def add_epg_task(self, channel: Dict, program: Dict,
                     record_from_now: bool = False) -> Tuple[bool, str]:
        """EPG 预约录制；``record_from_now`` 用于正在播出的节目「录制本节目」。"""
        program = program if isinstance(program, dict) else {}
        start_ms = iso_to_ms(program.get('start'))
        end_ms = iso_to_ms(program.get('end'))
        title = str(program.get('title', '') or '未命名节目')
        if record_from_now:
            start_ms = now_ms()
        ok, message, _task = self._add_task(KIND_EPG, channel, title, start_ms, end_ms)
        return ok, message

    def add_scheduled_task(self, channel: Dict, start_ms: int, end_ms: int,
                           program_name: str = '') -> Tuple[bool, str]:
        name = program_name or f"录制 {datetime.fromtimestamp(int(start_ms) / 1000).strftime('%m-%d %H:%M')}"
        ok, message, _task = self._add_task(KIND_SCHEDULED, channel, name, start_ms, end_ms)
        return ok, message

    def add_instant_task(self, channel: Dict) -> Tuple[bool, str]:
        snapshot = self._channel_snapshot(channel)
        name = f"即时录制 {datetime.now().strftime('%m-%d %H:%M')}"
        ok, message, task = self._add_task(KIND_INSTANT, channel, name, now_ms(), 0)
        if ok and task is not None:
            # 即时录制不等待定时器，立刻尝试开录，失败原因能马上反馈给用户
            self._tick()
            if task.status == STATUS_FAILED:
                return False, task.error or '无法开始录制'
        return ok, message

    def stop_task(self, task_id: str, reason: str = '用户停止') -> bool:
        task = self._find_task(task_id)
        if task is None:
            return False
        if task.status in (STATUS_PENDING, STATUS_QUEUED):
            self._mark_stopped(task, reason)
            self._persist(force=True)
            self.tasks_changed.emit()
            return True
        if task.status != STATUS_RECORDING:
            return False
        session = self._sessions.get(task_id)
        self._pending_stops[task_id] = reason
        if session is not None:
            session.stop()
        else:
            self._finalize(task, STATUS_STOPPED, reason)
        return True

    def cancel_scheduled(self, channel_name: str, program_name: str, start_ms: int) -> bool:
        """取消某节目的预约录制（按频道名+节目名+开始时间 ±1 秒匹配）。"""
        for task in self._tasks:
            if task.status in (STATUS_FAILED, STATUS_STOPPED, STATUS_COMPLETED):
                continue
            if task.channel_name != channel_name or task.program_name != program_name:
                continue
            if abs(int(task.start_ms or 0) - int(start_ms or 0)) > 1000:
                continue
            return self.remove_task(task.id)
        return False

    def remove_task(self, task_id: str) -> bool:
        task = self._find_task(task_id)
        if task is None:
            return False
        if task.status == STATUS_RECORDING:
            self.stop_task(task_id, '用户删除任务')
        self._tasks = [t for t in self._tasks if t.id != task_id]
        self._pending_stops.pop(task_id, None)
        self._sessions.pop(task_id, None)
        self._persist(force=True)
        self.tasks_changed.emit()
        return True

    def update_settings(self, settings: Dict) -> None:
        """设置页保存后热更新：目录、留白、并发上限与占用上限即时生效。"""
        self._settings = dict(DEFAULT_SETTINGS, **(settings or {}))
        self._planner = self._build_planner(self._settings)
        # 清空目录项表示回到默认的「导出目录/recordings」
        self._store.set_recordings_dir(self._settings.get('dir') or default_recordings_dir())
        self._refresh_disk()

    # ---------- 定时调度 ----------
    def _tick(self):
        if self._closed:
            return
        now = now_ms()
        if time.time() - self._disk_checked_at >= _DISK_CHECK_INTERVAL_SEC:
            self._refresh_disk()
        decisions = self._planner.plan(
            self._tasks, at_ms=now, disk_ok=self._disk_ok, disk_reason=self._disk_reason)
        for decision in decisions:
            task = self._find_task(decision.task_id)
            if task is None:
                continue
            if decision.action == ACTION_START:
                self._start_task(task)
            elif decision.action == ACTION_STOP:
                self._request_stop(task, decision.reason)
            elif decision.action == ACTION_FAIL:
                self._mark_failed(task, decision.reason)
            elif decision.action == ACTION_QUEUE:
                if task.status != STATUS_QUEUED:
                    task.status = STATUS_QUEUED
                    task.error = decision.reason
                    self._dirty = True
        self._reap_sessions(now)
        self._persist()
        self.tick.emit()

    def _reap_sessions(self, now: int):
        """采集线程结束（正常/失败/被停止）后定稿任务状态。"""
        for task in self.active_tasks():
            if task.started_ms:
                task.recorded_seconds = max(task.recorded_seconds, (now - task.started_ms) / 1000.0)
            if task.file_path:
                # 录制中也要让任务窗口看到文件大小
                task.file_size = self._store.file_size(task.file_path)
            session = self._sessions.get(task.id)
            if session is not None and session.is_alive():
                continue
            stop_reason = self._pending_stops.pop(task.id, None)
            if stop_reason is not None:
                status = STATUS_STOPPED if stop_reason else STATUS_COMPLETED
                self._finalize(task, status, stop_reason, session)
            elif session is not None and session.error:
                self._finalize(task, STATUS_FAILED, session.error, session)
            else:
                self._finalize(task, STATUS_COMPLETED, '', session)

    def _refresh_disk(self):
        self._disk_checked_at = time.time()
        max_used = int(self._settings.get('max_disk_mb', 0) or 0) * 1024 * 1024
        status = evaluate_disk(
            self._store.available_bytes(),
            self._store.used_bytes(),
            min_free_bytes=MIN_FREE_BYTES,
            max_used_bytes=max_used,
        )
        self._disk_ok = status.ok
        self._disk_reason = status.reason

    # ---------- 状态落地 ----------
    def _request_stop(self, task: RecordingTask, reason: str):
        if task.status != STATUS_RECORDING:
            return
        session = self._sessions.get(task.id)
        self._pending_stops[task.id] = reason or '录制结束'
        if session is not None:
            session.stop()
        else:
            self._finalize(task, STATUS_STOPPED if reason else STATUS_COMPLETED, reason)

    def _start_task(self, task: RecordingTask):
        ok, reason = self.check_disk()
        if not ok:
            self._mark_failed(task, reason)
            return
        if not self._store.ensure_dir():
            self._mark_failed(task, f'无法创建录制目录: {self._store.recordings_dir}')
            return
        used = {t.file_path for t in self._tasks if t.file_path}
        start_ms = task.started_ms or now_ms()
        file_path = build_output_path(
            self._store.recordings_dir, task.channel_name,
            task.program_name, start_ms, used)
        session = RecordingSession(task.url, file_path)
        if not session.start():
            self._mark_failed(task, session.error or '无法启动录制')
            return
        task.status = STATUS_RECORDING
        task.started_ms = start_ms
        task.file_path = file_path
        task.error = ''
        task.recorded_seconds = 0.0
        self._sessions[task.id] = session
        self._dirty = True
        self._write_sidecar(task)
        self.tasks_changed.emit()
        logger.info(f"开始录制: {task.channel_name} - {task.program_name} -> {file_path}")

    def _finalize(self, task: RecordingTask, status: str, reason: str,
                  session: Optional[RecordingSession] = None):
        session = session or self._sessions.pop(task.id, None)
        self._pending_stops.pop(task.id, None)
        if session is not None:
            try:
                session.join(timeout=2.0)
            except Exception:
                pass
            self._sessions.pop(task.id, None)
            if not reason and session.error:
                status = STATUS_FAILED
                reason = session.error
        task.status = status
        task.error = reason or ''
        task.finished_ms = now_ms()
        if task.started_ms:
            task.recorded_seconds = max(
                task.recorded_seconds, (task.finished_ms - task.started_ms) / 1000.0)
        task.file_size = self._store.file_size(task.file_path)
        if task.file_size == 0 and task.file_path:
            # 一点数据都没写成功：不留 0 字节文件，也不留空路径指向已删除文件
            if self._store.remove_empty_file(task.file_path):
                logger.warning(f"录制文件为空，已删除: {task.file_path}")
        self._write_sidecar(task)
        self._dirty = True
        self.tasks_changed.emit()
        self.task_finished.emit(task.id)
        logger.info(f"录制结束: {task.channel_name} - {task.program_name} "
                    f"status={status} reason={reason or '-'} size={task.file_size}")

    def _mark_failed(self, task: RecordingTask, reason: str):
        session = self._sessions.pop(task.id, None)
        self._pending_stops.pop(task.id, None)
        if session is not None:
            session.stop()
        task.status = STATUS_FAILED
        task.error = reason or '录制失败'
        task.finished_ms = now_ms()
        if task.started_ms:
            task.recorded_seconds = max(
                task.recorded_seconds, (task.finished_ms - task.started_ms) / 1000.0)
        task.file_size = self._store.file_size(task.file_path)
        self._write_sidecar(task)
        self._dirty = True
        self.tasks_changed.emit()

    def _mark_stopped(self, task: RecordingTask, reason: str):
        task.status = STATUS_STOPPED
        task.error = reason or '已停止'
        task.finished_ms = now_ms()
        self._dirty = True

    def _write_sidecar(self, task: RecordingTask):
        if not task.file_path:
            return
        entry = {
            'file_path': task.file_path,
            'channel': task.channel_name,
            'url': task.url,
            'group': task.group,
            'tvg_id': task.tvg_id,
            'program': task.program_name,
            'start_ms': task.start_ms,
            'end_ms': task.end_ms,
            'duration_sec': round(task.recorded_seconds, 3),
            'file_size': task.file_size,
            'status': task.status,
            'error': task.error,
        }
        try:
            self._store.write_metadata(task.file_path, entry)
            self._store.upsert_index_entry(entry)
        except Exception as e:
            logger.debug(f"写入录制元数据/索引失败: {e}")

    def _find_task(self, task_id: str) -> Optional[RecordingTask]:
        for task in self._tasks:
            if task.id == task_id:
                return task
        return None

    def _persist(self, force: bool = False):
        if not force and not self._dirty:
            return
        if not force and time.time() - self._persist_at < _PERSIST_INTERVAL_SEC:
            return
        self._persist_at = time.time()
        self._dirty = False
        self._store.save_tasks([task.to_dict() for task in self._tasks])

    # ---------- 转换为 MP4 ----------
    def convert_to_mp4(self, task_id: str,
                       done_callback: Optional[Callable[[bool, str], None]] = None):
        """用 ffmpeg 无损封装 mp4（-c copy），保留原始 TS。"""
        task = self._find_task(task_id)
        if task is None or not task.file_path or not os.path.exists(task.file_path):
            if done_callback:
                done_callback(False, '录制文件不存在')
            return
        source = task.file_path
        target = os.path.splitext(source)[0] + '.mp4'

        def _worker():
            try:
                from utils.platform_utils import get_ffmpeg_path, get_subprocess_creation_flags
                import subprocess
                ffmpeg = get_ffmpeg_path()
                if not ffmpeg:
                    self._call(done_callback, False, '未找到 ffmpeg，无法转换')
                    return
                cmd = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error',
                       '-y', '-i', source, '-c', 'copy', target]
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                    creationflags=get_subprocess_creation_flags())
                _out, err = proc.communicate()
                if proc.returncode == 0 and os.path.exists(target):
                    self._store.write_metadata(source, {
                        'file_path': source,
                        'channel': task.channel_name,
                        'program': task.program_name,
                        'start_ms': task.start_ms,
                        'end_ms': task.end_ms,
                        'duration_sec': round(task.recorded_seconds, 3),
                        'file_size': task.file_size,
                        'status': task.status,
                        'mp4_path': target,
                    })
                    self._call(done_callback, True, target)
                else:
                    detail = (err or b'').decode('utf-8', errors='ignore')[-300:]
                    self._call(done_callback, False, detail or '转换失败')
            except Exception as e:
                self._call(done_callback, False, str(e))

        threading.Thread(target=_worker, name='recording-to-mp4', daemon=True).start()

    @staticmethod
    def _call(callback, success, message):
        if callback is None:
            return
        try:
            callback(success, message)
        except Exception as e:
            logger.debug(f"录制回调失败: {e}")

    # ---------- 退出 ----------
    def shutdown(self):
        """应用退出：停止采集线程并把正在录的任务标为已停止。"""
        self._closed = True
        try:
            self._timer.stop()
        except Exception:
            pass
        for task in self.active_tasks():
            session = self._sessions.pop(task.id, None)
            if session is not None:
                session.stop()
                session.join(timeout=2.0)
            task.status = STATUS_STOPPED
            task.error = '应用退出，录制已停止'
            task.finished_ms = now_ms()
            if task.started_ms:
                task.recorded_seconds = max(
                    task.recorded_seconds, (task.finished_ms - task.started_ms) / 1000.0)
            task.file_size = self._store.file_size(task.file_path)
            self._write_sidecar(task)
        self._persist(force=True)
