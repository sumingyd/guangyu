"""探针运行时：并发闸门 + 播放会话期间降级。

与安卓端 ``player/probe/ProbeRuntime.kt`` 同一语义，只是触发方不同：

- 安卓：``PlaybackScanGate`` 在暂停/恢复时写 ``playbackActive``；
- 桌面 / 独立模式：主窗口注册一个播放状态提供者（``MpvPlayerController``），
  探针只读它，播放期间把并发降下来。

两条硬约束写在这里，实现只取用、不各写一份：

1. **并发必须低**：每条探针都是一条真实媒体连接。FCC 代理对同一 URL 的
   单播配额有限，多开连接会拖慢起播（历史现场坑：同一 URL 再开 ``?fcc=``
   连接，起播明显变慢）。
2. **播放会话期间降级而不是放开**：播放时探针并发降到 1（只取元数据），
   不与播放器抢带宽和解码器。
"""
import threading

# 默认并发：一次最多两条真实媒体连接
DEFAULT_CONCURRENCY = 2

# 硬上限：任何调用方传更大的值都会被压到这里
MAX_CONCURRENCY = 4

# 播放会话期间允许的并发：降级到串行
_PLAYBACK_CONCURRENCY = 1

_provider_lock = threading.Lock()
_playback_provider = None


def set_playback_state_provider(provider) -> None:
    """注册播放状态提供者；``provider()`` 返回 True 表示播放会话进行中。

    传 None 取消注册（退出 / 单测复位）。
    """
    global _playback_provider
    with _provider_lock:
        _playback_provider = provider


def playback_active() -> bool:
    """当前是否有播放会话（含起播阶段）。provider 异常时按「没有播放」处理。"""
    with _provider_lock:
        provider = _playback_provider
    if provider is None:
        return False
    try:
        return bool(provider())
    except Exception:
        return False


def allow_frame_grab() -> bool:
    """是否允许解首帧。播放期间不取帧，避免抢解码器与带宽。"""
    return not playback_active()


def effective_concurrency(requested: int = DEFAULT_CONCURRENCY) -> int:
    """把调用方要求的并发压进硬上限，并在播放期间降到串行。"""
    try:
        value = int(requested)
    except (TypeError, ValueError):
        value = DEFAULT_CONCURRENCY
    value = max(1, min(value, MAX_CONCURRENCY))
    if playback_active():
        value = min(value, _PLAYBACK_CONCURRENCY)
    return value


def reset_for_test() -> None:
    """仅供单测：取消注册并恢复默认。"""
    set_playback_state_provider(None)
