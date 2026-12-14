"""流健康与网络韧性纯逻辑（桌面端与 Android Python 层共用）。

本模块不依赖 PySide6、mpv、Kotlin 或任何平台 API，只接收采样值并给出
状态判断，方便桌面端与安卓端复用同一套规则，也方便单测直接覆盖边界。

包含四块：

* ``TimeoutProfile``：把原来混在一个 ``network_timeout_sec`` 里的
  打开、探测、中途读三种超时拆开解析。
* ``BufferGate``：音视频双水位 + 进出双阈值滞回 + 起播宽限期 + 断流判定。
* ``ReconnectBudget``：递增退避（1/2/4/8/15 秒）+ 时间窗内失败预算。
* ``StreamHealthTracker``：滚动统计缓冲、到达速率、码率、卡顿与重连次数。
"""

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, List, Optional

# 与原 services.mpv_common.DEFAULT_NETWORK_TIMEOUT_SEC 保持一致；这里不导入
# services 包，避免 Android 端仅引用纯逻辑时把 mpv 依赖链带进来。
DEFAULT_NETWORK_TIMEOUT_SEC = 10.0
DEFAULT_PROBE_TIMEOUT_SEC = 5.0

DEFAULT_RECONNECT_DELAYS_SEC = (1.0, 2.0, 4.0, 8.0, 15.0)


def _positive_float(value: Any, default: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    if parsed != parsed or parsed in (float('inf'), float('-inf')):
        return default
    return parsed if parsed > 0 else default


@dataclass(frozen=True)
class TimeoutProfile:
    """三类超时的解析结果（单位：秒）。

    * ``open_sec``：建立连接 / 首帧看门狗。桌面端用它驱动 loadfile 看门狗，
      安卓端用它驱动“超时换源”。
    * ``probe_sec``：demuxer 探测预算。mpv 侧落到
      ``demuxer-lavf-analyzeduration``，没有独立的 probe 超时选项。
    * ``read_sec``：播放中途的读超时。mpv 侧落到 ``network-timeout``
      （以及 FFmpeg 的 ``rw_timeout``），并用“位置长时间不前进”兜底。
    """

    open_sec: float
    probe_sec: float
    read_sec: float

    @property
    def first_frame_sec(self) -> float:
        """首帧看门狗时长：保持与原 network_timeout 口径一致。"""
        return self.open_sec

    def as_dict(self) -> Dict[str, float]:
        return {
            'open_sec': self.open_sec,
            'probe_sec': self.probe_sec,
            'read_sec': self.read_sec,
            'first_frame_sec': self.first_frame_sec,
        }


def resolve_timeout_profile(
    settings: Optional[Dict[str, Any]] = None,
    *,
    default_open: float = DEFAULT_NETWORK_TIMEOUT_SEC,
    default_probe: float = DEFAULT_PROBE_TIMEOUT_SEC,
) -> TimeoutProfile:
    """从播放设置解析三类超时。

    兼容旧配置：``network_timeout_sec`` 仍作为兜底值（0 或空表示自动）。
    新键 ``open_timeout_sec`` / ``probe_timeout_sec`` / ``read_timeout_sec``
    任一存在时优先使用，未配置的项继续按旧口径推导，保证老配置行为不变。
    """
    data = settings or {}
    legacy = _positive_float(data.get('network_timeout_sec', 0), 0.0)
    base_open = legacy if legacy > 0 else default_open
    base_read = legacy if legacy > 0 else default_open
    # 探测预算不应比首帧看门狗还长，否则首帧会被误判为失败。
    base_probe = min(default_probe, base_open)

    return TimeoutProfile(
        open_sec=_positive_float(data.get('open_timeout_sec', 0), base_open),
        probe_sec=_positive_float(data.get('probe_timeout_sec', 0), base_probe),
        read_sec=_positive_float(data.get('read_timeout_sec', 0), base_read),
    )


@dataclass(frozen=True)
class BufferGateConfig:
    """缓冲闸门阈值。

    默认值与桌面端原有“22 秒内 3 次缓冲或连续缓冲 9 秒才降级”保持一致，
    额外加入水位与进出阈值滞回，避免缓存刚好在阈值附近抖动时反复进出缓冲。
    """

    enter_buffer_sec: float = 1.0
    exit_buffer_sec: float = 3.0
    enter_hold_sec: float = 0.5
    exit_hold_sec: float = 1.0
    startup_grace_sec: float = 8.0
    stall_timeout_sec: float = 5.0
    degrade_episode_count: int = 3
    degrade_episode_window_sec: float = 22.0
    degrade_episode_min_gap_sec: float = 0.7
    degrade_continuous_sec: float = 9.0


@dataclass(frozen=True)
class BufferSample:
    """一次缓冲采样。

    ``audio_buffer_sec`` 为空表示该端只有一路水位（例如 mpv 只给
    ``demuxer-cache-duration``），此时按视频水位判定。
    ``buffer_known`` 为 False 表示当前端拿不到秒数，只能用 ``is_buffering``。
    """

    video_buffer_sec: float = 0.0
    audio_buffer_sec: Optional[float] = None
    is_buffering: bool = False
    frame_advancing: bool = True
    is_paused: bool = False
    buffer_known: bool = True


@dataclass
class BufferGateDecision:
    state: str
    just_entered_buffering: bool = False
    just_recovered: bool = False
    just_stalled: bool = False
    in_startup_grace: bool = False
    buffering_sec: float = 0.0
    effective_buffer_sec: float = 0.0
    degrade_reason: str = ''

    @property
    def buffering(self) -> bool:
        return self.state in ('buffering', 'stalled')

    @property
    def stalled(self) -> bool:
        return self.state == 'stalled'


class BufferGate:
    """带滞回的双水位缓冲闸门。"""

    NORMAL = 'normal'
    BUFFERING = 'buffering'
    STALLED = 'stalled'

    def __init__(self, config: Optional[BufferGateConfig] = None):
        self.config = config or BufferGateConfig()
        self._started_at: Optional[float] = None
        self._state = self.NORMAL
        self._low_since: Optional[float] = None
        self._high_since: Optional[float] = None
        self._buffering_since: Optional[float] = None
        self._still_since: Optional[float] = None
        self._episodes: Deque[float] = deque()
        self._last_episode_ended_at = 0.0

    @property
    def state(self) -> str:
        return self._state

    def reset(self, now: Optional[float] = None) -> None:
        self._started_at = now
        self._state = self.NORMAL
        self._low_since = None
        self._high_since = None
        self._buffering_since = None
        self._still_since = None
        self._episodes.clear()
        self._last_episode_ended_at = 0.0

    def update(self, now: float, sample: BufferSample) -> BufferGateDecision:
        cfg = self.config
        if self._started_at is None:
            self._started_at = now
        in_grace = (now - self._started_at) < cfg.startup_grace_sec

        video = max(0.0, float(sample.video_buffer_sec or 0.0))
        audio = sample.audio_buffer_sec
        if audio is None:
            effective = video
        else:
            effective = min(video, max(0.0, float(audio)))

        just_entered = False
        just_recovered = False
        just_stalled = False

        # 断流判定：起播宽限期内不出帧是正常的，不判断流。
        if not in_grace and not sample.is_paused:
            if sample.frame_advancing:
                self._still_since = None
            else:
                if self._still_since is None:
                    self._still_since = now
                if (now - self._still_since) >= cfg.stall_timeout_sec:
                    if self._state != self.STALLED:
                        just_stalled = True
                    self._state = self.STALLED
                    self._low_since = None
                    self._high_since = None
        elif sample.is_paused:
            self._still_since = None

        # 已经判定断流时不再参与缓冲进出，等待上层重连后 reset。
        if self._state == self.STALLED:
            return BufferGateDecision(
                state=self._state,
                just_stalled=just_stalled,
                in_startup_grace=in_grace,
                effective_buffer_sec=effective,
            )

        low = (not in_grace) and (
            bool(sample.is_buffering) or (
                sample.buffer_known and effective < cfg.enter_buffer_sec))
        high = (not sample.is_buffering) and (
            (not sample.buffer_known) or effective >= cfg.exit_buffer_sec)

        if self._state == self.NORMAL:
            self._high_since = None
            if low:
                if self._low_since is None:
                    self._low_since = now
                if (now - self._low_since) >= cfg.enter_hold_sec:
                    self._state = self.BUFFERING
                    self._buffering_since = now
                    self._low_since = None
                    just_entered = True
                    if (not self._episodes or
                            now - self._last_episode_ended_at >= cfg.degrade_episode_min_gap_sec):
                        self._episodes.append(now)
                    self._prune_episodes(now)
            else:
                self._low_since = None
        else:  # BUFFERING
            self._low_since = None
            if high:
                if self._high_since is None:
                    self._high_since = now
                if (now - self._high_since) >= cfg.exit_hold_sec:
                    self._state = self.NORMAL
                    self._high_since = None
                    just_recovered = True
                    if self._buffering_since is not None:
                        self._last_episode_ended_at = now
                    self._buffering_since = None
            else:
                self._high_since = None

        buffering_sec = 0.0
        if self._state == self.BUFFERING and self._buffering_since is not None:
            buffering_sec = max(0.0, now - self._buffering_since)

        return BufferGateDecision(
            state=self._state,
            just_entered_buffering=just_entered,
            just_recovered=just_recovered,
            just_stalled=just_stalled,
            in_startup_grace=in_grace,
            buffering_sec=buffering_sec,
            effective_buffer_sec=effective,
        )

    def _prune_episodes(self, now: float) -> None:
        window = self.config.degrade_episode_window_sec
        while self._episodes and now - self._episodes[0] > window:
            self._episodes.popleft()

    def should_degrade(self, now: float) -> Optional[str]:
        """返回降级原因（``"continuous"`` / ``"frequent"``），否则 None。

        这个判断只读状态、不改状态；调用方在真正降级后自行 reset。
        """
        cfg = self.config
        if self._state == self.STALLED:
            return ''
        self._prune_episodes(now)
        if (self._state == self.BUFFERING and self._buffering_since is not None
                and now - self._buffering_since >= cfg.degrade_continuous_sec):
            return 'continuous'
        if len(self._episodes) >= cfg.degrade_episode_count:
            return 'frequent'
        return None


@dataclass
class ReconnectDecision:
    accepted: bool
    attempt: int
    delay_sec: float
    exhausted: bool
    reason: str = ''

    @property
    def delay_ms(self) -> int:
        return max(0, int(round(self.delay_sec * 1000)))


class ReconnectBudget:
    """递增退避 + 滑动窗口失败预算。

    单一真源：桌面端与安卓端的所有重连入口都必须经过这里，不再各自维护
    ``reconnect_count`` 判断。``attempt`` 仍可从外部读取，用于状态栏展示。
    """

    def __init__(
        self,
        delays_sec: tuple = DEFAULT_RECONNECT_DELAYS_SEC,
        *,
        max_failures_in_window: int = 5,
        window_sec: float = 120.0,
        dedupe_sec: float = 3.0,
    ):
        self.delays_sec = tuple(delays_sec) or DEFAULT_RECONNECT_DELAYS_SEC
        self.max_failures_in_window = max(1, int(max_failures_in_window))
        self.window_sec = max(1.0, float(window_sec))
        self.dedupe_sec = max(0.0, float(dedupe_sec))
        self._failures: Deque[float] = deque()
        self._attempt = 0
        self._last_failure_at = 0.0
        self._last_delay_sec = 0.0
        self._exhausted = False

    @property
    def attempt(self) -> int:
        return self._attempt

    @property
    def exhausted(self) -> bool:
        return self._exhausted

    @property
    def failures_in_window(self) -> int:
        return len(self._failures)

    @property
    def last_delay_sec(self) -> float:
        return self._last_delay_sec

    def reset(self, now: Optional[float] = None) -> None:
        self._failures.clear()
        self._attempt = 0
        self._last_failure_at = 0.0
        self._last_delay_sec = 0.0
        self._exhausted = False

    def note_success(self, now: Optional[float] = None) -> None:
        """播放恢复：重置退避阶梯，但保留窗口内失败记录。

        保留窗口记录是“失败过多就停止”的关键：流反复起播又断时，不能因为
        短暂 FILE_LOADED 就把预算清零，否则会无限循环。
        """
        self._attempt = 0
        self._last_delay_sec = 0.0
        if self._exhausted and len(self._failures) < self.max_failures_in_window:
            self._exhausted = False

    def note_failure(self, now: float) -> ReconnectDecision:
        if (self._last_failure_at and
                now - self._last_failure_at < self.dedupe_sec):
            return ReconnectDecision(
                accepted=False,
                attempt=self._attempt,
                delay_sec=self._last_delay_sec,
                exhausted=self._exhausted,
                reason='duplicate',
            )

        self._last_failure_at = now
        cutoff = now - self.window_sec
        while self._failures and self._failures[0] < cutoff:
            self._failures.popleft()
        self._failures.append(now)
        self._attempt += 1

        if len(self._failures) > self.max_failures_in_window:
            self._exhausted = True
            self._last_delay_sec = 0.0
            return ReconnectDecision(
                accepted=False,
                attempt=self._attempt,
                delay_sec=0.0,
                exhausted=True,
                reason='budget_exhausted',
            )

        idx = min(self._attempt - 1, len(self.delays_sec) - 1)
        self._last_delay_sec = float(self.delays_sec[idx])
        return ReconnectDecision(
            accepted=True,
            attempt=self._attempt,
            delay_sec=self._last_delay_sec,
            exhausted=False,
            reason='',
        )

    def snapshot(self) -> Dict[str, Any]:
        return {
            'attempt': self._attempt,
            'exhausted': self._exhausted,
            'failures_in_window': len(self._failures),
            'max_failures_in_window': self.max_failures_in_window,
            'window_sec': self.window_sec,
            'last_delay_sec': self._last_delay_sec,
        }


class StreamHealthTracker:
    """滚动窗口的流健康统计，供桌面/安卓的“流质量”面板展示。"""

    def __init__(self, sample_window: int = 10, episode_min_gap_sec: float = 0.7):
        self._samples: Deque[Dict[str, Any]] = deque(maxlen=max(2, int(sample_window)))
        self._episode_min_gap_sec = max(0.0, float(episode_min_gap_sec))
        self._buffering = False
        self._buffering_since: Optional[float] = None
        self._last_episode_at = 0.0
        self._buffering_episodes = 0
        self._buffering_total_sec = 0.0
        self._stall_count = 0
        self._reconnect_count = 0
        self._last_update_at = 0.0

    def reset(self) -> None:
        self._samples.clear()
        self._buffering = False
        self._buffering_since = None
        self._last_episode_at = 0.0
        self._buffering_episodes = 0
        self._buffering_total_sec = 0.0
        self._stall_count = 0
        self._reconnect_count = 0
        self._last_update_at = 0.0

    def note_reconnect(self) -> None:
        self._reconnect_count += 1

    def note_stall(self) -> None:
        self._stall_count += 1

    def update(
        self,
        now: float,
        *,
        buffer_sec: float = 0.0,
        arrival_bps: float = 0.0,
        bitrate_bps: float = 0.0,
        buffering: bool = False,
        frame_advancing: bool = True,
    ) -> None:
        if self._last_update_at and now < self._last_update_at:
            # 时钟回拨时丢弃本次样本，避免出现负时长
            return
        self._last_update_at = now
        self._samples.append({
            'buffer_sec': max(0.0, float(buffer_sec or 0.0)),
            'arrival_bps': max(0.0, float(arrival_bps or 0.0)),
            'bitrate_bps': max(0.0, float(bitrate_bps or 0.0)),
            'buffering': bool(buffering),
            'frame_advancing': bool(frame_advancing),
        })

        if buffering and not self._buffering:
            self._buffering = True
            self._buffering_since = now
            if (not self._last_episode_at or
                    now - self._last_episode_at >= self._episode_min_gap_sec):
                self._buffering_episodes += 1
            self._last_episode_at = now
        elif not buffering and self._buffering:
            self._buffering = False
            if self._buffering_since is not None:
                self._buffering_total_sec += max(0.0, now - self._buffering_since)
            self._buffering_since = None

    def snapshot(self, now: Optional[float] = None) -> Dict[str, Any]:
        samples = list(self._samples)
        latest = samples[-1] if samples else {}
        buffer_sec = float(latest.get('buffer_sec', 0.0) or 0.0)
        bitrate_bps = float(latest.get('bitrate_bps', 0.0) or 0.0)
        arrivals = [s['arrival_bps'] for s in samples if s['arrival_bps'] > 0]
        avg_arrival = sum(arrivals) / len(arrivals) if arrivals else 0.0
        bitrates = [s['bitrate_bps'] for s in samples if s['bitrate_bps'] > 0]
        avg_bitrate = sum(bitrates) / len(bitrates) if bitrates else bitrate_bps

        buffering_total = self._buffering_total_sec
        if self._buffering and self._buffering_since is not None and now is not None:
            buffering_total += max(0.0, now - self._buffering_since)

        # 到达速率明显低于码率时判定带宽不足；两个值都拿不到时不要误报。
        bandwidth_insufficient = (
            avg_arrival > 0 and avg_bitrate > 0 and avg_arrival < avg_bitrate * 1.1
        )

        return {
            'buffer_sec': round(buffer_sec, 3),
            'arrival_bps': round(avg_arrival, 1),
            'bitrate_bps': round(avg_bitrate, 1),
            'bandwidth_insufficient': bandwidth_insufficient,
            'buffering': self._buffering,
            'buffering_episodes': self._buffering_episodes,
            'buffering_total_sec': round(buffering_total, 3),
            'stall_count': self._stall_count,
            'reconnect_count': self._reconnect_count,
            'frame_advancing': bool(latest.get('frame_advancing', True)),
            'updated_at': self._last_update_at,
        }
