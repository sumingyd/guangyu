"""扫描/验证失败原因的统一文案映射与分组。

探测层返回的 ``error_type`` 是稳定的机器标识（如 ``http_404``、``timeout``），
``reason`` 是当时探测到的原始说明。界面展示统一走这里，避免各处各自拼文案。
"""

from typing import Callable, Dict, Iterable, List

# error_type -> (i18n key, 中文兜底文案)
ERROR_TYPE_I18N = {
    'timeout': ('failure_reason_timeout', '连接超时'),
    'connect_timeout': ('failure_reason_connect_timeout', '连接超时'),
    'read_timeout': ('failure_reason_read_timeout', '读取超时'),
    'connect_failed': ('failure_reason_connect_failed', '连接失败'),
    'connection_refused': ('failure_reason_connection_refused', '连接被拒绝'),
    'invalid_url': ('failure_reason_invalid_url', '地址无效'),
    'unsupported_protocol': ('failure_reason_unsupported_protocol', '不支持的协议'),
    'no_streams': ('failure_reason_no_streams', '未解析出媒体流'),
    'no_ts_sync': ('failure_reason_no_ts_sync', '未检测到 TS 同步'),
    'no_media_features': ('failure_reason_no_media_features', 'HTTP 200 无媒体特征'),
    'probe_failed': ('failure_reason_probe_failed', '探测失败'),
    'scan_exception': ('failure_reason_scan_exception', '扫描异常'),
    'unknown_error': ('failure_reason_unknown_error', '未知错误'),
    'unknown': ('failure_reason_unknown', '未知原因'),
    'client_unavailable': ('failure_reason_client_unavailable', 'HTTP 客户端不可用'),
    'mpv_unavailable': ('failure_reason_mpv_unavailable', 'mpv 不可用'),
    'mpv_create_failed': ('failure_reason_mpv_create_failed', 'mpv 实例创建失败'),
    'ffprobe_unavailable': ('failure_reason_ffprobe_unavailable', 'ffprobe 不可用'),
    'ffmpeg_missing': ('failure_reason_ffmpeg_missing', '缺少 ffmpeg'),
    'concurrency_limit': ('failure_reason_concurrency_limit', '并发数超限'),
    'terminating': ('failure_reason_terminating', '验证器正在关闭'),
    'tls_error': ('failure_reason_tls_error', 'TLS 握手/证书错误'),
    'not_found': ('failure_reason_not_found', '资源未找到'),
    'network_error': ('failure_reason_network_error', '网络错误'),
    'socket_error': ('failure_reason_socket_error', 'Socket 错误'),
    'playback_warning': ('failure_reason_playback_warning', '播放警告'),
    'playback_failed': ('failure_reason_playback_failed', '播放失败'),
    'stream_ended': ('failure_reason_stream_ended', '流已结束'),
    'config_error': ('failure_reason_config_error', '配置错误'),
    'weak_check': ('failure_reason_weak_check', '弱检查未通过'),
}

UNKNOWN_KEY = ('failure_reason_unknown', '未知原因')
SCAN_EXCEPTION_KEY = ('failure_reason_scan_exception', '扫描异常')


def describe_failure(error_type, reason, tr: Callable[[str, str], str]):
    """把一条失败记录归一成 ``(分组键, 展示文案)``。

    - HTTP 状态码统一显示为 ``HTTP 404`` 这类文案（中英文一致）。
    - 已知 ``error_type`` 走集中映射，文案随界面语言切换。
    - 未收录的类型优先展示探测时的原始 ``reason``。
    """
    et = str(error_type or '').strip()
    low = et.lower()

    if low.startswith('http_') and low[5:].isdigit():
        return low, f'HTTP {low[5:]}'

    if low.startswith('exception'):
        return 'scan_exception', tr(*SCAN_EXCEPTION_KEY)

    if low in ERROR_TYPE_I18N:
        key, default = ERROR_TYPE_I18N[low]
        return low, tr(key, default)

    reason = str(reason or '').strip()
    if reason:
        return f'reason:{reason}', reason

    return 'unknown', tr(*UNKNOWN_KEY)


def group_invalid_entries(entries: Iterable[dict], tr: Callable[[str, str], str]) -> List[Dict]:
    """按原因分组，返回 ``[{key, label, count, urls}]``，数量从多到少排列。

    入参是 scan_state_manager 的无效账本（已按 URL 去重）。旧账本条目可能
    没有 ``reason`` 字段，这里用 ``.get`` 兼容读取。
    """
    groups: Dict[str, Dict] = {}
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get('url') or '').strip()
        if not url:
            continue
        key, label = describe_failure(
            entry.get('error_type'), entry.get('reason'), tr
        )
        # 不同 error_type 可能映射到同一文案（如 timeout / connect_timeout），
        # 展示上合并为同一组，避免出现两个同名分组。
        group = groups.get(label)
        if group is None:
            group = {'key': key, 'label': label, 'urls': []}
            groups[label] = group
        group['urls'].append(url)

    result = list(groups.values())
    for group in result:
        group['count'] = len(group['urls'])
    result.sort(key=lambda g: (-g['count'], g['label']))
    return result
