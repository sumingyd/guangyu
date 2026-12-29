"""安卓离屏探针的 Python 适配层（StreamProbe.kt，Chaquopy 同进程）。

Kotlin 侧 ``StreamProbe`` 用系统解封装 + 解码在**一条连接**上同时拿首帧与元数据
（宽高、帧率、视频/音频编码、采样率、声道、码率、建连耗时、失败类型），
这里把它接进与 ffprobe / libmpv 同接口的验证器，供 URL 范围扫描 / 频道校验 /
订阅源重新加载使用，替代原来「HTTP 状态码 + 内容嗅探」这种建连试探判据。

字段与三档判定不在这里写：全部走 ``services/probe_contract.py``，
所以安卓与桌面（``services/mpv_probe_service.py``）对同一条流给出同样的结论。

非安卓环境（PC 端 / 没有 Chaquopy）桥类不存在，``probe_available()`` 返回 False，
调用方回退到桌面探针或 ffprobe。
"""
import json

from core.log_manager import global_logger
from services import probe_contract as contract

_BRIDGE_CLASS = 'com.iptv.scanner.editor.pro.player.probe.StreamProbeBridge'


def _get_bridge():
    """取 Kotlin 的 StreamProbeBridge；非安卓环境或类缺失时返回 None。"""
    try:
        from java import jclass  # type: ignore[import-not-found]
    except Exception:
        return None
    try:
        return jclass(_BRIDGE_CLASS)
    except Exception as exc:
        global_logger.debug(f'离屏探针不可用: {exc}')
        return None


def probe_available() -> bool:
    """当前环境是否能用安卓离屏探针（APK 内为 True）。"""
    return _get_bridge() is not None


def probe_stream(url: str, timeout: int = contract.DEFAULT_TIMEOUT,
                 max_edge: int = 0, concurrency: int | None = None) -> dict:
    """跑一次探针，返回 ``probe_contract`` 定义的结果 dict。

    正常路径不取帧（``max_edge=0``）：扫描只需要元数据，少一次解码、少一份位图内存。
    探针不可用时返回 ``outcome='unavailable'``，调用方据此回退。
    """
    url = str(url or '').strip()
    if not url:
        return contract.make_result('', contract.UNSUPPORTED, engine='android',
                                    error='空地址')
    bridge = _get_bridge()
    if bridge is None:
        return contract.make_result(url, contract.UNAVAILABLE, engine='android',
                                    error='离屏探针不可用')
    timeout = max(1, int(timeout or contract.DEFAULT_TIMEOUT))
    try:
        raw = bridge.probeBlocking(url, int(max_edge), timeout * 1000)
    except Exception as exc:
        global_logger.debug(f'离屏探针调用失败 {url}: {exc}')
        return contract.make_result(url, contract.UNAVAILABLE, engine='android',
                                    error=f'探针调用失败: {exc}')
    try:
        data = json.loads(str(raw))
    except Exception as exc:
        global_logger.debug(f'离屏探针结果解析失败 {url}: {exc}')
        return contract.make_result(url, contract.UNAVAILABLE, engine='android',
                                    error='探针结果解析失败')
    return _from_bridge(data, url)


def _from_bridge(data: dict, url: str) -> dict:
    """把桥回传的 JSON 规整成契约结果（缺字段按 0/空处理，判定交给契约）。"""
    data = data or {}
    outcome = str(data.get('outcome') or contract.UNREACHABLE).lower()
    return contract.make_result(
        str(data.get('url') or url),
        outcome,
        engine=data.get('engine') or 'android',
        width=data.get('width') or 0,
        height=data.get('height') or 0,
        frame_rate=data.get('frame_rate') or 0,
        video_codec=data.get('video_codec') or '',
        audio_codec=data.get('audio_codec') or '',
        sample_rate=data.get('sample_rate') or 0,
        audio_channels=data.get('audio_channels') or 0,
        bitrate=data.get('bitrate') or 0,
        container=data.get('container') or '',
        elapsed_ms=data.get('elapsed_ms') or 0,
        first_frame_ms=data.get('first_frame_ms') or 0,
        has_frame=bool(data.get('has_frame')),
        degraded=bool(data.get('degraded')),
        error=data.get('error') or '',
        failure_type=data.get('failure_type') or None,
    )


class AndroidProbeValidator:
    """与 ffprobe / mpv / 桌面探针同接口的安卓探针验证器。"""

    _terminating = False

    def __init__(self, main_window=None):
        self.main_window = main_window
        self.logger = global_logger

    @classmethod
    def set_max_concurrent(cls, value):
        # 并发由 Kotlin 侧信号量兜底（硬上限 2 条真实连接），Python 侧不重复限制
        return

    @classmethod
    def set_user_agent(cls, value):
        # 请求头由 Kotlin 侧 StreamProbe.bridge 直接透传，这里只保持接口一致
        return

    @classmethod
    def get_user_agent(cls):
        return None

    @classmethod
    def set_referer(cls, value):
        return

    @classmethod
    def get_referer(cls):
        return None

    @classmethod
    def set_scan_context(cls, ctx):
        # 安卓侧网络上下文由 Kotlin 的 OkHttp/MediaExtractor 自带，无快照可设
        return

    @classmethod
    def clear_scan_context(cls):
        return

    @classmethod
    def reset_terminating(cls):
        cls._terminating = False

    @classmethod
    def terminate(cls):
        cls._terminating = True

    @classmethod
    def terminate_all(cls):
        # 与其他验证器同名的别名（扫描对话框用这个名字收尾）
        cls._terminating = True

    @classmethod
    def set_terminating(cls):
        cls._terminating = True

    @classmethod
    def destroy_all_handles(cls):
        # 探针的连接在每次调用结束时都已释放，没有常驻句柄
        return

    def validate_stream(self, url: str, raw_channel_name: str | None = None,
                        timeout: int = 10, **_kwargs) -> dict:
        if type(self)._terminating:
            result = contract.to_validate_result(
                contract.make_result(url, contract.CANCELLED, engine='android',
                                     error='验证器正在关闭'))
            result['error_type'] = 'terminating'
            return result
        probe = probe_stream(url, timeout=timeout)
        service_name = None
        try:
            from models.channel_mappings import extract_channel_name_from_url
            service_name = extract_channel_name_from_url(url)
        except Exception:
            service_name = None
        return contract.to_validate_result(probe, service_name=service_name)
