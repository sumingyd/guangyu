"""桌面端局域网同步入口（Qt 桥接）。

职责只有三件事：
1. 读取/保存 ``[Sync]`` 配置并启停 :class:`SyncManager`；
2. 把后台线程里的配对请求转到主线程，弹出「允许/拒绝」确认框；
3. 退出时关闭同步服务。

同步协议与加密都在 ``services.lan_sync`` 中，不依赖 Qt。
"""

import atexit
import threading

from core.log_manager import global_logger as logger
from utils.app_paths import get_config_dir, get_data_dir

_manager = None
_parent_widget = None
_bridge = None
_lock = threading.RLock()
# 启停同步服务最多各等 8~10 秒，必须放到后台串行执行，不能占 UI 线程
_lifecycle_lock = threading.Lock()


def _run_lifecycle(task_name, task):
    """把同步服务的启动/停止/重启丢到后台线程，调用方立即返回。"""
    def _runner():
        with _lifecycle_lock:
            try:
                task()
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"{task_name}失败: {exc}")

    threading.Thread(target=_runner, daemon=True, name='sync-lifecycle').start()


def _start_manager(manager):
    if not manager.start():
        logger.error(f"局域网同步服务自动启动失败: {manager.start_error}")


def _ensure_bridge():
    global _bridge
    if _bridge is not None:
        return _bridge

    from PySide6.QtCore import QObject, Signal

    class _PairBridge(QObject):
        pair_requested = Signal(object)

    _bridge = _PairBridge()
    _bridge.pair_requested.connect(_on_pair_requested)
    return _bridge


def _on_pair_requested(payload):
    """主线程：显示配对确认框，把用户选择写回后台线程。"""
    holder = payload.get('holder') or {}
    done = payload.get('done')
    try:
        from PySide6.QtWidgets import QMessageBox

        info = payload.get('info') or {}
        name = str(info.get('name') or info.get('device_id', '')[:8] or '未知设备')
        address = str(info.get('address') or '')
        sas = str(payload.get('sas') or '')
        text = (
            f"设备「{name}」{('（' + address + '）') if address else ''} 请求与本机配对。\n\n"
            f"验证码：{sas}\n\n"
            "请确认该验证码与对方屏幕上显示的一致，再允许配对。"
        )
        result = QMessageBox.question(
            _parent_widget,
            '局域网同步配对',
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        holder['ok'] = result == QMessageBox.StandardButton.Yes
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"显示配对确认框失败: {exc}")
        holder['ok'] = False
    finally:
        if done is not None:
            done.set()


def _confirm_pair(info: dict, sas: str) -> bool:
    """后台线程：等待用户在确认框上点一次「允许」。"""
    bridge = _bridge
    if bridge is None:
        return False
    done = threading.Event()
    holder = {'ok': False}
    bridge.pair_requested.emit({
        'info': info,
        'sas': sas,
        'holder': holder,
        'done': done,
    })
    if not done.wait(90):
        logger.warning('等待用户确认局域网同步配对的超时')
    return bool(holder.get('ok'))


def _on_sources_applied():
    """后台线程：远端改了订阅源，切回主线程按新配置重载频道列表。"""
    window = _parent_widget
    if window is None:
        return

    def _refresh():
        ctrl = getattr(window, 'subscription_ctrl', None)
        if ctrl is None:
            return
        try:
            # 优先用本地缓存重建列表，避免每次远端增删源都强制重下当前启用源
            ctrl.refresh_enabled_sources(force=False)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"同步后重载订阅源失败: {exc}")

    try:
        from utils.thread_safety import invoke_on_thread
        invoke_on_thread(window, _refresh)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"调度订阅源重载失败: {exc}")


def init_sync_service(config_manager, favorites_service, parent_widget=None):
    """应用启动时调用一次；返回同步管理器（可能未启动）。"""
    global _manager, _parent_widget
    with _lock:
        _parent_widget = parent_widget
        if _manager is not None:
            return _manager

        from services.lan_sync.manager import SyncManager

        settings = config_manager.load_sync_settings()
        manager = SyncManager(
            favorites_service,
            config_dir=get_config_dir(),
            data_dir=get_data_dir(),
            port=int(settings.get('port') or 8787),
            device_name=str(settings.get('device_name') or ''),
            config_manager=config_manager,
            on_sources_applied=_on_sources_applied,
        )
        _ensure_bridge()
        manager.pair_confirm = _confirm_pair
        _manager = manager
        atexit.register(shutdown_sync_service)

    if settings.get('enabled'):
        # 启动要等监听端口/自动发现就绪，放到后台，避免卡住主窗口初始化
        _run_lifecycle('局域网同步服务自动启动', lambda: _start_manager(manager))
    return manager


def get_sync_service():
    return _manager


def apply_sync_settings(config_manager):
    """设置页保存后异步生效；关闭时停止监听与后台同步。

    启停/端口变更重启都要等后台事件循环就绪（单次 8~10 秒），这里只排进
    后台队列立即返回，避免设置页“保存”按钮把 UI 冻住。
    """
    manager = _manager
    if manager is None:
        return
    settings = config_manager.load_sync_settings()
    if not settings.get('enabled'):
        _run_lifecycle('关闭局域网同步服务', manager.stop)
        return
    port = int(settings.get('port') or 8787)
    device_name = str(settings.get('device_name') or '')

    def _apply():
        if not manager.configure(enabled=True, port=port, device_name=device_name):
            logger.warning(f"局域网同步服务启动失败: {manager.start_error}")

    _run_lifecycle('应用局域网同步设置', _apply)


def shutdown_sync_service():
    manager = _manager
    if manager is None:
        return
    try:
        # 退出时先等排队中的启停任务跑完，避免 stop 与 start 交错
        with _lifecycle_lock:
            manager.stop()
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"关闭局域网同步服务失败: {exc}")
