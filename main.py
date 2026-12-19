import sys
import os

from utils.early_init import setup_environment
from utils.delay_constants import DelayMs
setup_environment()

# 尽早安装异常兜底与数据迁移：即使后续 Qt 导入/初始化失败也能留下 crash.log
from utils.crash_handler import install_crash_handler
from utils.app_paths import migrate_legacy_data
_crash_log_path = install_crash_handler()
migrate_legacy_data()

# 尽早尝试导入 numpy：失败时只记录诊断，不影响后续启动（频谱/音频可视化降级）
from utils.numpy_compat import should_show_hint, unavailable_message  # noqa: E402


def _log_locations(crash_log_path: str) -> None:
    """把日志目录与各日志文件的绝对路径写进日志开头，便于用户对照排查。"""
    try:
        from core.log_manager import global_logger
        from utils.app_paths import get_log_dir
        global_logger.info(f"日志目录: {get_log_dir()}")
        global_logger.info(f"运行日志: {global_logger.log_file}")
        global_logger.info(f"崩溃日志: {crash_log_path}")
    except Exception:
        pass


_log_locations(_crash_log_path)

from PySide6.QtCore import QEvent, QObject, QTimer, Qt, QtMsgType, qInstallMessageHandler
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QMessageBox, QSplashScreen


def _warn_if_native_wayland(app):
    """Wayland 原生平台下视频无法嵌入窗口，给出可读提示而不是黑屏/静默失败。"""
    if not sys.platform.startswith('linux'):
        return
    try:
        platform_name = (app.platformName() or '').strip().lower()
    except Exception:
        return
    if not platform_name.startswith('wayland'):
        return
    message = (
        '当前运行在 Wayland 原生会话，视频画面依赖 X11 窗口嵌入，可能无法显示。\n'
        '请安装并启用 XWayland，或设置环境变量 QT_QPA_PLATFORM=xcb 后重新启动。\n'
        '频道列表与节目单仍可正常使用。'
    )
    try:
        from core.log_manager import global_logger as logger
        logger.warning(message.replace('\n', ' '))
    except Exception:
        pass
    QTimer.singleShot(0, lambda: QMessageBox.warning(None, 'GuangYu', message))



def _force_c_numeric_locale() -> None:
    """把 LC_NUMERIC 强制设为 C。

    mpv 只支持 C 的数字 locale，否则会打印
    "Non-C locale detected. This is not supported."（它自己要求调用方设置）。
    从终端启动时会继承 shell 的 locale（LANG/LC_ALL），双击启动时没有，
    所以这个问题只在终端启动时出现——表现为 mpv 创建/初始化失败。
    """
    try:
        import locale
        locale.setlocale(locale.LC_NUMERIC, 'C')
        from core.log_manager import global_logger
        global_logger.info(
            f"[render-diag] LC_NUMERIC 已设为 C（LANG={os.environ.get('LANG', '') or '未设置'} "
            f"LC_ALL={os.environ.get('LC_ALL', '') or '未设置'}）"
        )
    except Exception as e:
        print(f"设置 LC_NUMERIC 失败: {e}")


def _suppress_qfont_pointsize_warning(msg_type, context, msg):
    if msg_type == QtMsgType.QtWarningMsg and 'setPointSize' in msg and 'Point size <= 0' in msg:
        return
    if msg_type == QtMsgType.QtWarningMsg:
        tag = 'Qt Warning'
    elif msg_type == QtMsgType.QtCriticalMsg:
        tag = 'Qt Critical'
    else:
        return
    # 同步写进 app.log：排查 macOS 渲染问题时的关键告警（共享上下文、layer、
    # dpr 不一致）只出现在终端，用户不方便贴，落到日志里才能复盘。
    try:
        from core.log_manager import global_logger as _logger
        _logger.warning(f"[{tag}] {msg.replace(chr(10), ' ')}")
    except Exception:
        pass
    # PyInstaller --windowed 模式下 sys.stderr 为 None，直接写入会崩溃
    stream = sys.stderr if sys.stderr is not None else sys.__stderr__
    if stream is not None:
        try:
            stream.write(f"{tag}: {msg}\n")
        except Exception:
            pass


def _open_path_from_os(player, file_path):
    """按扩展名打开命令行/访达传入的文件。返回是否已处理。"""
    if not file_path or not os.path.isfile(file_path):
        return False
    # 双击文件/命令行传入文件时，以该文件为准：清掉待恢复的上次频道，
    # 并禁用「启动自动打开上次播放列表」与页签记忆，避免覆盖刚打开的文件。
    try:
        player._pending_last_channel = None
        player._skip_auto_open_last_playlist = True
    except Exception:
        pass
    lower = file_path.lower()
    if lower.endswith(('.m3u', '.m3u8', '.txt')):
        QTimer.singleShot(
            DelayMs.SPLASH_DISMISS,
            lambda fp=file_path: player.settings_ops.open_specific_file(fp),
        )
        return True
    if lower.endswith(('.mp4', '.mkv', '.avi', '.mov',
                       '.flv', '.wmv', '.ts', '.webm',
                       '.mp3', '.flac', '.wav', '.aac', '.ogg', '.opus',
                       '.wma', '.m4a', '.ape', '.alac', '.wv', '.tta',
                       '.dts', '.ac3', '.mid', '.midi')):
        def _open_video_from_os(fp=file_path):
            player._add_local_video_and_track(fp)
        QTimer.singleShot(DelayMs.SPLASH_DISMISS, _open_video_from_os)
        return True
    return False


class _FileOpenEventFilter(QObject):
    """接住 macOS 的 QFileOpenEvent。

    Info.plist 声明了 m3u/m3u8 文档类型，用户双击播放列表或用"打开方式"时
    系统不会把路径放进 argv，而是投递 QFileOpenEvent；没有这个过滤器时
    应用被唤起却什么都不打开。
    """

    def __init__(self, player):
        super().__init__()
        self._player = player

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.FileOpen:
            path = event.file()
            if path:
                QTimer.singleShot(0, lambda p=path: _open_path_from_os(self._player, p))
                return True
        return False


_SMOKE_TEST_ARG = '--smoke-test'


def _smoke_test_requested() -> bool:
    return _SMOKE_TEST_ARG in sys.argv[1:] or os.environ.get('GUANGYU_SMOKE_TEST') == '1'


def _install_smoke_test(player) -> None:
    """CI 启动冒烟：主窗口可见、菜单栏与「最近打开」菜单有效，并短时存活。

    启动期崩溃（如菜单栏重建后 QMenu 已被销毁）发生在 IPTVPlayer() 构造期，
    进程会直接以非零码退出；能执行到这里说明构造成功，再校验运行期状态。
    """
    from shiboken6 import isValid

    def _problems():
        items = []
        if not player.isVisible():
            items.append('主窗口未显示')
        menu_bar = getattr(player, '_custom_menu_bar', None)
        if menu_bar is None or not isValid(menu_bar):
            items.append('菜单栏对象无效')
            return items
        recent = getattr(player, 'recent_menu', None)
        if recent is None or not isValid(recent):
            items.append('「最近打开」菜单对象无效')
            return items
        if not recent.actions():
            items.append('「最近打开」菜单未填充')
        bound = False
        for top_action in menu_bar.actions():
            top_menu = top_action.menu()
            if top_menu is None or not isValid(top_menu):
                continue
            if any(action.menu() is recent for action in top_menu.actions()):
                bound = True
                break
        if not bound:
            items.append('「最近打开」菜单未挂在当前菜单栏')
        return items

    def _exit(code):
        # 冒烟只看启动结果：直接退出，避免解释器/图形栈的收尾顺序把退出码
        # 覆盖成崩溃（Windows 上已观察到 app.exec() 返回后收尾阶段崩溃）。
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)

    def _fail():
        print('SMOKE FAIL: ' + '；'.join(_problems()), flush=True)
        _exit(1)

    def _first_check():
        if _problems():
            _fail()
            return
        # 再存活一段时间，确认事件循环内对象没有被回收或销毁
        QTimer.singleShot(3000, _finish)

    def _finish():
        if _problems():
            _fail()
            return
        print('SMOKE OK: 主窗口已显示，菜单栏与「最近打开」菜单有效且短时存活', flush=True)
        _exit(0)

    QTimer.singleShot(3000, _first_check)
    QTimer.singleShot(25000, lambda: (print('SMOKE FAIL: 启动超时', flush=True), _exit(1)))


def _apply_macos_gl_trial_switches() -> None:
    """macOS GL 试错开关（排查"有声音无画面"用，默认全关，仅 macOS 生效）。

    必须在 QApplication 创建前调用：QSurfaceFormat 与 QT_MAC_WANTS_LAYER
    都只在初始化阶段被 Qt 读取。

    - GUANGYU_GL_LAYER=1：设置 QT_MAC_WANTS_LAYER=1（强制 layer-backed 视图）
    - GUANGYU_GL_FMT=1：显式设置默认 QSurfaceFormat
      （4.1 Core / DoubleBuffer / 无多重采样 / swapInterval=0）
    红屏与 NoPartialUpdate 两个开关在 services/mpv_gl_widget.py 里读取。
    """
    if sys.platform != 'darwin':
        return
    try:
        from services.mpv_gl_widget import switch_enabled, switch_file_path
    except Exception:
        def switch_enabled(name):
            return os.environ.get(name, '0').strip() == '1'

        def switch_file_path():
            return ''
    use_layer = switch_enabled('GUANGYU_GL_LAYER')
    # macOS 默认就走"统一格式"：窗口与控件共用 setDefaultFormat 的格式。
    # 历史问题：控件单独 setFormat(3.2 Core)、窗口用默认格式时，Qt 创建共享
    # NSOpenGLContext 失败（"falling back to unshared context"），
    # QOpenGLWidget 的 GL 表面不会被合成，表现为有声音无画面。
    legacy_fmt = switch_enabled('GUANGYU_GL_LEGACY_FMT')
    if use_layer:
        os.environ['QT_MAC_WANTS_LAYER'] = '1'
    try:
        from core.log_manager import global_logger
        global_logger.info(
            f"[render-diag] GL 开关: LAYER={use_layer} "
            f"格式={'旧行为(控件单独3.2Core)' if legacy_fmt else '统一(默认4.1Core)'}"
            f"（环境变量或 {switch_file_path()}）"
        )
    except Exception:
        pass
    if legacy_fmt:
        return
    try:
        from PySide6.QtGui import QSurfaceFormat
        fmt = QSurfaceFormat()
        fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
        fmt.setVersion(4, 1)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        fmt.setSwapBehavior(QSurfaceFormat.SwapBehavior.DoubleBuffer)
        fmt.setSamples(0)
        fmt.setSwapInterval(0)
        fmt.setDepthBufferSize(0)
        fmt.setStencilBufferSize(0)
        QSurfaceFormat.setDefaultFormat(fmt)
        from core.log_manager import global_logger
        global_logger.info(
            f"[render-diag] 默认 QSurfaceFormat: "
            f"{fmt.majorVersion()}.{fmt.minorVersion()} "
            f"profile={fmt.profile()} swapBehavior={fmt.swapBehavior()} "
            f"samples={fmt.samples()}（窗口与控件共用，控件不再单独 setFormat）"
        )
    except Exception as e:
        print(f"设置默认 QSurfaceFormat 失败: {e}")


def main():

    # 覆盖安装会在旧进程存活时留下 <exe>.old，启动早期尝试清理一次；
    # 仍被占用则留到下次启动，不弹窗、不重试。
    try:
        from controllers.update_controller import cleanup_stale_backup
        cleanup_stale_backup()
    except Exception:
        pass

    qInstallMessageHandler(_suppress_qfont_pointsize_warning)

    try:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except (AttributeError, TypeError):
        try:
            from PySide6.QtCore import QHighDpiScaleFactorRoundingPolicy
            QApplication.setHighDpiScaleFactorRoundingPolicy(
                QHighDpiScaleFactorRoundingPolicy.PassThrough
            )
        except ImportError:
            pass

    _apply_macos_gl_trial_switches()
    app = QApplication(sys.argv)
    _force_c_numeric_locale()
    _warn_if_native_wayland(app)

    # PC 端字号/界面缩放：先装 QSS 拦截器，保证之后所有 setStyleSheet 都经过
    # 单一真源（ui/typography.py）的换算；再读取档位并应用应用级字体。
    # 只作用于逻辑像素，不读写 QT_SCALE_FACTOR / HighDpiScaling，避免双重放大。
    try:
        from ui.typography import install_qss_scaler, load_from_config, apply_application_font
        install_qss_scaler()
        from core.config_manager import ConfigManager
        load_from_config(ConfigManager())
        apply_application_font(app)
    except Exception as e:
        # 失败时界面会退回默认字号/缩放，用户只看到"设置没生效"；
        # 这里留下原因，便于判断是配置损坏还是字体加载失败
        try:
            from core.log_manager import global_logger as _logger
            _logger.warning(f"界面字号/缩放初始化失败，已回退默认值: {type(e).__name__}: {e}")
        except Exception:
            pass

    splash = None
    try:
        from utils.general_utils import get_icon_path
        ico_path = get_icon_path()
        if os.path.exists(ico_path):
            splash_pixmap = QIcon(ico_path).pixmap(128, 128)
        else:
            splash_pixmap = QPixmap(128, 128)
            splash_pixmap.fill(Qt.GlobalColor.transparent)
        splash = QSplashScreen(splash_pixmap, Qt.WindowType.WindowStaysOnTopHint)
        splash.showMessage(
            "Loading...",
            Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter,
            QColor(200, 200, 200))
        try:
            from core.config_manager import ConfigManager
            cfg = ConfigManager()
            wx = int(cfg.get_value('UI', 'window_x') or 100)
            wy = int(cfg.get_value('UI', 'window_y') or 100)
            ww = int(cfg.get_value('UI', 'window_width') or 1280)
            wh = int(cfg.get_value('UI', 'window_height') or 780)
            sp = splash.size()
            from utils.platform_utils import wayland_move
            wayland_move(splash, wx + (ww - sp.width()) // 2, wy + (wh - sp.height()) // 2)
        except Exception:
            pass
        splash.show()
        app.processEvents()
    except Exception:
        pass

    from pyqt_player import IPTVPlayer

    # `--theme classic`：只影响本次启动的布局主题，不写回 config.ini。
    # 用环境变量传给 LayoutEngine，避免在构造窗口前读写配置。
    from ui.theme_startup import parse_theme_argument, strip_theme_argument
    theme_override = parse_theme_argument(sys.argv[1:])
    if theme_override:
        os.environ['GUANGYU_STARTUP_THEME'] = theme_override

    smoke_test = _smoke_test_requested()
    player = IPTVPlayer()

    # 退出兜底：更新重启等路径会直接 QApplication.quit()，不经过 closeEvent，
    # 这里再挂一次外部子进程清理，避免 onefile 临时目录被残留子进程占住。
    try:
        from controllers.event_handler import terminate_external_processes
        app.aboutToQuit.connect(lambda: terminate_external_processes(player))
    except Exception:
        pass

    # macOS 双击 m3u/视频文件时路径不在 argv 里，而是以 QFileOpenEvent 投递；
    # 其他平台不会产生该事件，装上也无副作用。
    file_open_filter = _FileOpenEventFilter(player)
    app.installEventFilter(file_open_filter)
    app._file_open_filter = file_open_filter  # 防止被 GC

    if splash:
        splash.finish(player)

    # numpy 不可用（常见于缺少 SSE4.x 的老 CPU）：明确告知降级范围，程序继续可用
    if should_show_hint() and not smoke_test:
        QTimer.singleShot(
            300,
            lambda: QMessageBox.warning(player, 'GuangYu', unavailable_message()))

    if smoke_test:
        _install_smoke_test(player)
    else:
        file_args = strip_theme_argument(sys.argv[1:])
        if file_args:
            _open_path_from_os(player, file_args[0])

    exit_code = app.exec()

    # 快速退出：事件循环返回即直接终止进程，不再回到 Python 解释器收尾。
    # 收尾阶段 PySide6 会在 atexit 里执行 destroyQCoreApplication()，按任意顺序
    # 销毁残留的 wrapper；macOS 上销毁主窗口时会命中 QMenuBar 的事件过滤器并
    # 访问已释放对象，进程最后以 SIGSEGV 结束，系统弹出「意外退出」——
    # 而此时退出清理（closeEvent / aboutToQuit）其实已经全部跑完。
    # 这里跳过 Py_FinalizeEx 与 PySide 的收尾链；PyInstaller onefile 的临时目录
    # 由 bootloader 在进程结束后清理，不受影响。
    try:
        from core.log_manager import global_logger
        global_logger.info(
            f"事件循环已退出（code={exit_code}），走快速退出路径，跳过 Python 解释器收尾"
        )
        # global_logger 是 LogManager 包装类，没有 .handlers，必须取内部 Logger
        inner = global_logger.get_logger() if hasattr(global_logger, 'get_logger') else global_logger
        for handler in getattr(inner, 'handlers', []):
            try:
                handler.flush()
            except Exception:
                pass
    except Exception:
        pass
    os._exit(exit_code if isinstance(exit_code, int) else 0)



if __name__ == "__main__":
    main()