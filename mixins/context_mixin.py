"""跨域共享的播放器上下文：共享协作对象、公共状态与通用能力。

这里的三个方法原先散落在别的域里，却被多个域反向调用：
``_is_local_file`` 定义在 EPG 域、``_switch_channel_safe`` 定义在控制栏域、
``status_bar_show_message`` 留在主窗口类。把它们收敛成共享基类后，
任何一个域都不必为了调用公共能力而依赖另一个域的 Mixin。

各类控制器/服务引用与跨域共享的运行时状态（当前频道、面板可见性、播放状态、
媒体扩展名常量表）也在这里声明默认值，避免主窗口类再堆几百行 ``= None``。
"""

from typing import Any, Dict, Optional

from core.log_manager import global_logger as logger


class PlayerContextMixin:
    """所有域 Mixin 的公共基类：跨域共享的上下文引用与无域内状态的公共能力。"""

    # ---- 共享上下文：协作对象引用、频道/面板状态与媒体扩展名常量表 ----
    player_controller = None
    config = None
    config_manager = None
    language_manager = None
    channel_model = None
    current_channel: Optional[Dict[str, Any]] = None
    original_channel: Optional[Dict[str, Any]] = None
    epg_parser = None
    play_state = None
    panel_vis = None
    status_bar = None
    window_ctrl = None
    playback_ctrl = None
    epg_ctrl = None
    channel_ctrl = None
    settings_ops = None
    event_handler = None
    ui_ctrl = None
    subscription_ctrl = None
    subscription_ui_ctrl = None
    catchup_ctrl = None
    pip_ctrl = None
    media_ctrl = None
    update_ctrl = None
    multi_screen_ctrl = None
    favorites_ctrl = None
    epg_reminder_ctrl = None
    progress_ctrl = None
    _initialization_complete = False
    _panels_initialized = False
    _ui_initialized = False
    _window_title = ''
    _theme_manager = None
    PLAYLIST_EXTENSIONS = ('.m3u', '.m3u8', '.txt')
    VIDEO_EXTENSIONS = ('.mp4', '.mkv', '.avi', '.mov', '.flv', '.wmv', '.ts', '.m2ts', '.webm')
    AUDIO_EXTENSIONS = (
        '.mp3', '.flac', '.wav', '.aac', '.ogg', '.opus',
        '.wma', '.m4a', '.ape', '.alac', '.wv', '.tta',
        '.dts', '.ac3', '.mid', '.midi',
    )
    ALL_DROP_EXTENSIONS = PLAYLIST_EXTENSIONS + VIDEO_EXTENSIONS + AUDIO_EXTENSIONS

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
