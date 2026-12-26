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
    # 连续多少次低位采样才认定进入缓冲。直播流（demuxer 缓存常年不足 1 秒）
    # 单次采样就会命中，必须连续两次才允许进入 BUFFERING（Android 侧用 2）。
    low_confirm_samples: int = 1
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
        self._low_hits = 0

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
        self._low_hits = 0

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
                self._low_hits += 1
                if self._low_since is None:
                    self._low_since = now
                if (self._low_hits >= cfg.low_confirm_samples and
                        now - self._low_since >= cfg.enter_hold_sec):
                    self._state = self.BUFFERING
                    self._buffering_since = now
                    self._low_since = None
                    self._low_hits = 0
                    just_entered = True
                    if (not self._episodes or
                            now - self._last_episode_ended_at >= cfg.degrade_episode_min_gap_sec):
                        self._episodes.append(now)
                    self._prune_episodes(now)
            else:
                self._low_since = None
                self._low_hits = 0
        else:  # BUFFERING
            self._low_since = None
            self._low_hits = 0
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


# ==================== 坏包 / 等关键帧 ====================

DEFAULT_KEYFRAME_WAIT_SEC = 5.0
DEFAULT_DAMAGE_LOG_INTERVAL_SEC = 5.0

# 坏包判定的两条硬约束：
#
# 1. 只认“解码器真的解不出宏块/切片”的日志。``non-existing PPS 0 referenced``、
#    ``decode_slice_header error``、``no frame!`` 在换台从 GOP 中间加入时是正常
#    噪声——实测把一个 H.264 流从非 IDR 帧开始喂给解码器，会连续刷出上百条这类
#    日志直到下一个 IDR 才停，而真正的丢包会出现宏块级错误。把起播噪声当坏包会
#    让每次换台都误进“只解关键帧”，反而制造卡顿。
# 2. 只认视频解码模块的日志。音频/解复用模块的告警不代表视频解码失败，用它去改
#    ``vd-lavc-skipframe`` 只会误伤视频解码器。
_PACKET_DAMAGE_MARKERS = (
    # 宏块/切片级解码失败（实测的真实丢包签名）
    'error while decoding mb',
    'corrupted macroblock',
    'corrupt decoded frame',
    'negative number of zero coeffs',
    'cbp too large',
    'error in the mb_type',
    # 码流结构本身坏了
    'invalid nal unit size',
)

# mpv 日志模块前缀里属于视频解码链路的那些
_VIDEO_LOG_MODULE_PREFIXES = (
    'vd',
    'ffmpeg/video',
    'ffmpeg/h264',
    'ffmpeg/hevc',
    'ffmpeg/vvc',
    'ffmpeg/av1',
    'ffmpeg/vp9',
    'ffmpeg/mpeg',
)


def is_video_log_module(prefix) -> bool:
    """日志模块前缀是否属于视频解码链路（拿不到前缀时不做否定判断）。"""
    text = str(prefix or '').strip().lower()
    if not text:
        return True
    return any(text.startswith(item) for item in _VIDEO_LOG_MODULE_PREFIXES)


def is_packet_damage_log(text, prefix=None) -> bool:
    """判断一条 mpv/FFmpeg 日志是不是“视频解码真的解不动了”。

    ``prefix`` 是 mpv 日志的模块前缀（``vd`` / ``ffmpeg/video`` 等）；传入时
    必须是视频解码模块，避免用音频或解复用模块的告警去操作视频解码器。
    """
    if not is_video_log_module(prefix):
        return False
    lowered = str(text or '').lower()
    if not lowered:
        return False
    return any(marker in lowered for marker in _PACKET_DAMAGE_MARKERS)


class RateLimitedLogger:
    """按 key 限频的日志闸门。

    弱网下解码器每丢一个包就刷一条日志，直接转发会淹没有效信息并拖慢 UI
    线程。这里按窗口放行：同一窗口内最多输出 ``max_distinct`` 种不同文本
    （同种文本只出一次），其余只计数；下个窗口第一次放行时把上个窗口被抑制
    的条数一并报出来——既不刷屏，也不丢“一共出了多少条”这个信息。
    """

    def __init__(self, interval_sec: float = DEFAULT_DAMAGE_LOG_INTERVAL_SEC,
                 max_distinct: int = 3):
        try:
            self.interval_sec = max(0.0, float(interval_sec))
        except (TypeError, ValueError):
            self.interval_sec = DEFAULT_DAMAGE_LOG_INTERVAL_SEC
        try:
            self.max_distinct = max(1, int(max_distinct))
        except (TypeError, ValueError):
            self.max_distinct = 3
        self._window_start: Dict[str, float] = {}
        self._window_texts: Dict[str, List[str]] = {}
        self._suppressed: Dict[str, int] = {}

    def allow(self, key: str, now: float, text: str = ''):
        """返回 (是否放行, 本次文本, 上个窗口被抑制的条数)。"""
        key = str(key)
        signature = str(text or '').strip()[:200]
        start = self._window_start.get(key)
        if start is None or now - start >= self.interval_sec:
            carry = self._suppressed.pop(key, 0)
            self._window_start[key] = now
            self._window_texts[key] = [signature] if signature else []
            return True, signature, carry
        seen = self._window_texts.setdefault(key, [])
        if signature and signature not in seen and len(seen) < self.max_distinct:
            seen.append(signature)
            return True, signature, 0
        self._suppressed[key] = self._suppressed.get(key, 0) + 1
        return False, '', 0

    def reset(self) -> None:
        self._window_start.clear()
        self._window_texts.clear()
        self._suppressed.clear()


@dataclass(frozen=True)
class KeyframeWaitConfig:
    """等关键帧的时间预算与进入门槛。

    ``max_wait_sec`` 是硬兜底：到点还没等到干净关键帧就恢复默认解码，
    宁可短暂花屏也不能永久黑屏。

    ``startup_grace_sec`` / 首个关键帧 是起播豁免：换台从 GOP 中间加入时
    解码器必然刷一片“解不出帧”的噪声，这段时间内的坏包信号一律不参与判决。

    ``min_hits`` / ``hit_window_sec`` / ``consecutive_hit_ticks`` 是进入门槛：
    只有短时间内多条命中、或连续两次巡检都有新增命中，才值得重建解码器。
    """

    max_wait_sec: float = DEFAULT_KEYFRAME_WAIT_SEC
    quiet_recover_sec: float = 2.0
    rearm_cooldown_sec: float = 5.0
    startup_grace_sec: float = 8.0
    hit_window_sec: float = 2.0
    min_hits: int = 3
    consecutive_hit_ticks: int = 2


@dataclass(frozen=True)
class KeyframeWaitDecision:
    waiting: bool = False
    skip_nonkey: bool = False
    just_released: bool = False
    waited_sec: float = 0.0
    reason: str = ''
    damage_events: int = 0


class KeyframeWaitGate:
    """坏包 → 只解码关键帧 → 拿到干净帧/超时后恢复 的状态机。

    决策放在这里而不是 mpv 侧，是为了让桌面端与安卓端共用同一套阈值：
    调用方只负责把 ``note_damage`` / 帧是否前进 / 是否已出首帧喂进来，并按
    ``skip_nonkey`` 决定是否下发 ``vd-lavc-skipframe=nonkey``。

    进入条件被刻意收窄（起播豁免 + 命中门槛），因为下发这个属性会让 mpv
    重建视频解码器（选项带 UPDATE_VD），误触发本身就是一次可见的卡顿。
    """

    IDLE = 'idle'
    WAITING = 'waiting'

    def __init__(self, config: Optional[KeyframeWaitConfig] = None):
        self.config = config or KeyframeWaitConfig()
        self._waiting = False
        self._wait_started_at = 0.0
        self._stream_started_at: Optional[float] = None
        self._first_keyframe_at: Optional[float] = None
        self._hits: Deque[float] = deque()
        self._hit_ticks = 0
        self._tick_had_hit = False
        self._last_damage_at = 0.0
        self._cooldown_until = 0.0
        self._damage_events = 0
        self._ignored_in_grace = 0
        self._fallbacks = 0
        self._suppressed = 0

    @property
    def state(self) -> str:
        return self.WAITING if self._waiting else self.IDLE

    @property
    def damage_events(self) -> int:
        return self._damage_events

    @property
    def waiting(self) -> bool:
        return self._waiting

    def reset(self, now: Optional[float] = None) -> None:
        self._waiting = False
        self._wait_started_at = 0.0
        self._stream_started_at = None
        self._first_keyframe_at = None
        self._hits.clear()
        self._hit_ticks = 0
        self._tick_had_hit = False
        self._last_damage_at = 0.0
        self._cooldown_until = 0.0
        self._damage_events = 0
        self._ignored_in_grace = 0
        self._fallbacks = 0
        self._suppressed = 0

    def note_stream_start(self, now: float) -> None:
        """新一次加载（换台/重连）：开始计算起播豁免，并清掉上一条流的状态。"""
        self.reset(now)
        self._stream_started_at = float(now)

    def note_first_keyframe(self, now: float) -> None:
        """记录首个解码出的帧；在此之前所有坏包信号都视为起播噪声。"""
        if self._first_keyframe_at is None:
            self._first_keyframe_at = float(now)

    def in_startup_grace(self, now: float) -> bool:
        """是否处于起播豁免期：加载后 N 秒内，或首个关键帧尚未到达。"""
        if self._stream_started_at is None:
            return False
        if self._first_keyframe_at is None:
            return True
        return (float(now) - self._stream_started_at) < self.config.startup_grace_sec

    def note_damage(self, now: float, detail: str = '') -> bool:
        """记录一次坏包命中；返回当前是否已处于等待状态。

        真正“是否进入等待”由 ``update`` 按命中门槛统一判决，这里只累积证据。
        """
        now = float(now)
        cfg = self.config
        if self.in_startup_grace(now):
            # 起播/换台从 GOP 中间加入的正常噪声，不能当坏包
            self._ignored_in_grace += 1
            return False
        if now < self._cooldown_until:
            self._suppressed += 1
            return False
        self._last_damage_at = now
        self._hits.append(now)
        while self._hits and now - self._hits[0] > cfg.hit_window_sec:
            self._hits.popleft()
        self._tick_had_hit = True
        return self._waiting

    def update(self, now: float, *, frame_advancing: bool) -> KeyframeWaitDecision:
        """推进状态机：满足门槛才进入等待，超时兜底或干净恢复都会释放。"""
        now = float(now)
        cfg = self.config
        if not self._waiting:
            if self._tick_had_hit:
                self._hit_ticks += 1
            else:
                self._hit_ticks = 0
            self._tick_had_hit = False
            while self._hits and now - self._hits[0] > cfg.hit_window_sec:
                self._hits.popleft()
            armed = (len(self._hits) >= cfg.min_hits
                     or self._hit_ticks >= cfg.consecutive_hit_ticks)
            if armed and now >= self._cooldown_until:
                self._waiting = True
                self._wait_started_at = now
                self._damage_events += 1
                self._hits.clear()
                self._hit_ticks = 0
                return KeyframeWaitDecision(
                    waiting=True,
                    skip_nonkey=True,
                    waited_sec=0.0,
                    reason='entering',
                    damage_events=self._damage_events,
                )
            return KeyframeWaitDecision(damage_events=self._damage_events)

        waited = max(0.0, now - self._wait_started_at)

        if waited >= cfg.max_wait_sec:
            # 5 秒还等不到干净关键帧：放弃“只解关键帧”，回到正常解码，
            # 宁可短暂花屏也不要永久黑屏。
            self._release(now)
            self._fallbacks += 1
            return KeyframeWaitDecision(
                just_released=True,
                waited_sec=waited,
                reason='fallback_deadline',
                damage_events=self._damage_events,
            )

        if frame_advancing and (now - self._last_damage_at) >= cfg.quiet_recover_sec:
            self._release(now)
            return KeyframeWaitDecision(
                just_released=True,
                waited_sec=waited,
                reason='recovered',
                damage_events=self._damage_events,
            )

        return KeyframeWaitDecision(
            waiting=True,
            skip_nonkey=True,
            waited_sec=waited,
            reason='waiting',
            damage_events=self._damage_events,
        )

    def _release(self, now: float) -> None:
        self._waiting = False
        self._cooldown_until = now + self.config.rearm_cooldown_sec
        self._wait_started_at = 0.0
        self._hits.clear()
        self._hit_ticks = 0
        self._tick_had_hit = False

    def snapshot(self, now: Optional[float] = None) -> Dict[str, Any]:
        waited = 0.0
        if self._waiting and now is not None:
            waited = max(0.0, float(now) - self._wait_started_at)
        return {
            'state': self.state,
            'skip_nonkey': self._waiting,
            'waited_sec': round(waited, 3),
            'damage_events': self._damage_events,
            'fallbacks': self._fallbacks,
            'suppressed': self._suppressed,
            'hits': len(self._hits),
            'ignored_in_grace': self._ignored_in_grace,
            'in_startup_grace': (self.in_startup_grace(now)
                                 if now is not None else False),
        }
