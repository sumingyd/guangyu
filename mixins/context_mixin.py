"""跨域共享的播放器上下文能力。

这里的三个方法原先散落在别的域里，却被多个域反向调用：
``_is_local_file`` 定义在 EPG 域、``_switch_channel_safe`` 定义在控制栏域、
``status_bar_show_message`` 留在主窗口类。把它们收敛成共享基类后，
任何一个域都不必为了调用公共能力而依赖另一个域的 Mixin。
"""

from core.log_manager import global_logger as logger


class PlayerContextMixin:
    """所有域 Mixin 的公共基类：只放跨域共享、无域内状态的上下文能力。"""

    def status_bar_show_message(self, message, timeout=0):
        """在状态栏显示消息"""
        try:
            if self.status_bar:
                self.status_bar.showMessage(message, timeout)
        except Exception as ex:
            logger.error(f"在状态栏显示消息失败: {ex}")

    def _is_local_file(self, channel=None):
        """判断频道是否为本地媒体。

        只看协议不看扩展名：``file://``、``content://`` 与不带协议的本地路径算本地媒体，
        其余带流媒体协议的地址一律按网络流处理。http(s) 上以 .ts 结尾的频道地址也是网络流，
        不能靠扩展名判定，否则这类频道会被跳过节目单刷新。
        """
        ch = channel if channel is not None else self.current_channel
        if not isinstance(ch, dict):
            return False
        url = str(ch.get('url') or '').strip()
        if not url:
            return False
        low = url.lower()
        if low.startswith(('file://', 'content://')):
            return True
        return not low.startswith((
            'http://', 'https://', 'rtmp://', 'rtsp://', 'rtp://', 'udp://',
            'srt://', 'rist://', 'hls://', 'dash://',
        ))

    def _switch_channel_safe(self, direction: int):
        """切换上/下一频道：事件处理器缺失时静默忽略。"""
        eh = getattr(self, 'event_handler', None)
        if eh:
            eh._switch_channel(direction)
