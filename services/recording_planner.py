"""直播录制任务模型与调度决策（纯逻辑，不依赖 Qt、网络与磁盘）。

调度需要同时处理五件事：何时开录、何时该停、启动时错过的任务怎么处理、
并发上限下的排队、磁盘空间不足时拒绝或安全停止。把这些判断全部放在本模块，
``services.recording_service`` 只负责把决策落到线程与真实文件上，
测试也就能脱离 Qt 直接覆盖规则。
"""

from dataclasses import dataclass
import time
from typing import Dict, Iterable, List, Optional, Tuple

# 任务状态
STATUS_PENDING = 'pending'      # 已预约，等待开始
STATUS_QUEUED = 'queued'        # 已到时间，但没有空闲录制通道
STATUS_RECORDING = 'recording'  # 正在录制
STATUS_COMPLETED = 'completed'  # 正常录完
STATUS_STOPPED = 'stopped'      # 用户停止 / 应用退出 / 磁盘不足等主动结束
STATUS_FAILED = 'failed'        # 错过时间、开录失败、断流重连耗尽等

WAITING_STATUSES = frozenset({STATUS_PENDING, STATUS_QUEUED})
TERMINAL_STATUSES = frozenset({STATUS_COMPLETED, STATUS_STOPPED, STATUS_FAILED})

# 任务来源
KIND_EPG = 'epg'              # EPG 节目预约
KIND_SCHEDULED = 'scheduled'  # 自定义时间段
KIND_INSTANT = 'instant'      # 即时录制（无结束时间，手动停止）

DEFAULT_PRE_ROLL_SEC = 30
DEFAULT_POST_ROLL_SEC = 120
DEFAULT_MAX_CONCURRENCY = 1

# 剩余空间保底阈值：低于它就不开新录制（1 GiB）
MIN_FREE_BYTES = 1024 ** 3

# 决策动作
ACTION_START = 'start'
ACTION_STOP = 'stop'
ACTION_FAIL = 'fail'
ACTION_QUEUE = 'queue'

REASON_MISSED = '已错过录制时间'
REASON_APP_EXIT = '应用退出，录制中断'
REASON_DISK_LOW = '磁盘空间不足'
REASON_COMPLETED = ''


def now_ms() -> int:
    return int(time.time() * 1000)


def format_duration(seconds: float) -> str:
    """把秒数格式化成 ``HH:MM:SS``（录制按钮与任务窗口共用）。"""
    total = max(0, int(seconds))
    return f"{total // 3600:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}"


@dataclass
class RecordingTask:
    """一条录制任务。字段与任务表 JSON 一一对应，URL 必须是快照而非频道下标。"""

    id: str
    channel_name: str = ''
    url: str = ''
    group: str = ''
    tvg_id: str = ''
    program_name: str = ''
    start_ms: int = 0
    end_ms: int = 0
    status: str = STATUS_PENDING
    recorded_seconds: float = 0.0
    file_path: str = ''
    error: str = ''
    kind: str = KIND_SCHEDULED
    created_ms: int = 0
    started_ms: int = 0
    finished_ms: int = 0
    file_size: int = 0

    @property
    def is_active(self) -> bool:
        return self.status == STATUS_RECORDING

    @property
    def is_waiting(self) -> bool:
        return self.status in WAITING_STATUSES

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES

    @property
    def is_instant(self) -> bool:
        return self.kind == KIND_INSTANT or self.end_ms <= 0

    def to_dict(self) -> Dict:
        return {
            'id': self.id,
            'channel_name': self.channel_name,
            'url': self.url,
            'group': self.group,
            'tvg_id': self.tvg_id,
            'program_name': self.program_name,
            'start_ms': int(self.start_ms or 0),
            'end_ms': int(self.end_ms or 0),
            'status': self.status,
            'recorded_seconds': round(float(self.recorded_seconds or 0.0), 3),
            'file_path': self.file_path,
            'error': self.error,
            'kind': self.kind,
            'created_ms': int(self.created_ms or 0),
            'started_ms': int(self.started_ms or 0),
            'finished_ms': int(self.finished_ms or 0),
            'file_size': int(self.file_size or 0),
        }

    @classmethod
    def from_dict(cls, raw: Dict) -> 'RecordingTask':
        """从任务表恢复；缺字段/类型错时不抛异常，按默认值兜住。"""
        if not isinstance(raw, dict):
            raw = {}

        def _int(key: str, default: int = 0) -> int:
            try:
                return int(raw.get(key, default) or default)
            except (TypeError, ValueError):
                return default

        def _float(key: str, default: float = 0.0) -> float:
            try:
                return float(raw.get(key, default) or default)
            except (TypeError, ValueError):
                return default

        def _str(key: str, default: str = '') -> str:
            value = raw.get(key, default)
            return value if isinstance(value, str) else default

        status = _str('status', STATUS_PENDING)
        if status not in WAITING_STATUSES and status != STATUS_RECORDING \
                and status not in TERMINAL_STATUSES:
            status = STATUS_PENDING
        kind = _str('kind', KIND_SCHEDULED)
        if kind not in (KIND_EPG, KIND_SCHEDULED, KIND_INSTANT):
            kind = KIND_SCHEDULED
        return cls(
            id=_str('id') or f"rec_{_int('created_ms') or 0}",
            channel_name=_str('channel_name'),
            url=_str('url'),
            group=_str('group'),
            tvg_id=_str('tvg_id'),
            program_name=_str('program_name'),
            start_ms=_int('start_ms'),
            end_ms=_int('end_ms'),
            status=status,
            recorded_seconds=_float('recorded_seconds'),
            file_path=_str('file_path'),
            error=_str('error'),
            kind=kind,
            created_ms=_int('created_ms'),
            started_ms=_int('started_ms'),
            finished_ms=_int('finished_ms'),
            file_size=_int('file_size'),
        )


@dataclass(frozen=True)
class RecordingDecision:
    """调度器给出的单步动作，由调用方落到真实状态与线程上。"""

    action: str
    task_id: str
    reason: str = ''


@dataclass(frozen=True)
class DiskStatus:
    ok: bool
    reason: str = ''


def _gb(value: float) -> str:
    return f"{max(0.0, value) / (1024 ** 3):.1f} GB"


def evaluate_disk(available_bytes: int, used_bytes: int,
                  min_free_bytes: int = MIN_FREE_BYTES,
                  max_used_bytes: int = 0) -> DiskStatus:
    """判断当前磁盘是否还允许录制。

    - 剩余空间低于保底阈值：拒绝开录，并停掉正在录的任务（继续写只会把盘写满）；
    - 用户设置了占用上限且已超出：同样拒绝/停止；
    - ``max_used_bytes`` 为 0 表示不限占用。
    """
    try:
        available = int(available_bytes)
    except (TypeError, ValueError):
        available = 0
    try:
        used = int(used_bytes)
    except (TypeError, ValueError):
        used = 0
    if available < max(0, int(min_free_bytes)):
        return DiskStatus(
            False,
            f"剩余磁盘空间不足（可用 {_gb(available)}，至少需要 {_gb(min_free_bytes)}）",
        )
    if max_used_bytes and used >= int(max_used_bytes):
        return DiskStatus(
            False,
            f"录制占用已达上限（已用 {_gb(used)}，上限 {_gb(max_used_bytes)}）",
        )
    return DiskStatus(True)


class RecordingPlanner:
    """按当前时间与任务表算出下一步动作（无副作用，可脱离 Qt 单测）。"""

    def __init__(self, pre_roll_sec: int = DEFAULT_PRE_ROLL_SEC,
                 post_roll_sec: int = DEFAULT_POST_ROLL_SEC,
                 max_concurrency: int = DEFAULT_MAX_CONCURRENCY):
        self.pre_roll_sec = max(0, int(pre_roll_sec))
        self.post_roll_sec = max(0, int(post_roll_sec))
        self.max_concurrency = max(1, int(max_concurrency))

    def window(self, task: RecordingTask) -> Tuple[int, Optional[int]]:
        """任务的实际录制窗口：预约时间前后按配置留白；即时录制没有结束时间。"""
        start = int(task.start_ms or 0) - self.pre_roll_sec * 1000
        if task.is_instant:
            return start, None
        return start, int(task.end_ms or 0) + self.post_roll_sec * 1000

    def recover(self, tasks: Iterable[RecordingTask], at_ms: Optional[int] = None) -> List[RecordingDecision]:
        """启动时加载任务后的第一次整理。

        - 上次停在 ``recording`` 的任务：进程已经退出，文件只写了一半，
          标为失败并写明原因（保留已录部分，不删文件）；
        - 录制窗口早已结束（含后延留白）却还没开始的任务：标为错过。
        其余未开始的任务继续等待。
        """
        at = now_ms() if at_ms is None else int(at_ms)
        decisions: List[RecordingDecision] = []
        for task in tasks:
            if task.status == STATUS_RECORDING:
                decisions.append(RecordingDecision(ACTION_FAIL, task.id, REASON_APP_EXIT))
                continue
            if task.is_waiting and task.kind == KIND_INSTANT:
                # 即时录制是「点一下就开始」，上次没开始说明已经中断，
                # 重启后不该自己偷偷开录
                decisions.append(RecordingDecision(ACTION_FAIL, task.id, REASON_APP_EXIT))
                continue
            if task.is_waiting:
                _start, end = self.window(task)
                if end is not None and at >= end:
                    decisions.append(RecordingDecision(ACTION_FAIL, task.id, REASON_MISSED))
        return decisions

    def plan(self, tasks: Iterable[RecordingTask], at_ms: Optional[int] = None,
             disk_ok: bool = True, disk_reason: str = '') -> List[RecordingDecision]:
        """算出本轮应执行的开始/停止/失败/排队动作。

        并发只按「正在录制」计数，排队任务按计划开始时间 FIFO 占用空出的通道；
        磁盘不可用时不再开新任务，并把正在录的任务安全停掉。
        """
        at = now_ms() if at_ms is None else int(at_ms)
        task_list = list(tasks)
        decisions: List[RecordingDecision] = []

        active = [t for t in task_list if t.status == STATUS_RECORDING]
        stopped_ids = set()
        for task in active:
            _start, end = self.window(task)
            if not disk_ok:
                decisions.append(RecordingDecision(
                    ACTION_STOP, task.id, disk_reason or REASON_DISK_LOW))
                stopped_ids.add(task.id)
            elif end is not None and at >= end:
                decisions.append(RecordingDecision(ACTION_STOP, task.id, REASON_COMPLETED))
                stopped_ids.add(task.id)

        slots = self.max_concurrency - (len(active) - len(stopped_ids))
        waiting = [t for t in task_list if t.is_waiting]
        waiting.sort(key=lambda t: (int(t.start_ms or 0), int(t.created_ms or 0)))

        for task in waiting:
            start, end = self.window(task)
            if end is not None and at >= end:
                decisions.append(RecordingDecision(ACTION_FAIL, task.id, REASON_MISSED))
                continue
            if at < start:
                # 还没到时间：继续等，不产生任何状态变化
                continue
            if not disk_ok:
                decisions.append(RecordingDecision(
                    ACTION_FAIL, task.id, disk_reason or REASON_DISK_LOW))
                continue
            if slots <= 0:
                decisions.append(RecordingDecision(
                    ACTION_QUEUE, task.id, '排队等待空闲录制通道'))
                continue
            decisions.append(RecordingDecision(ACTION_START, task.id, ''))
            slots -= 1
        return decisions
