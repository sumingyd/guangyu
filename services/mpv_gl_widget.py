"""macOS 上使用 mpv render API 渲染视频到 QOpenGLWidget。

mpv v0.41+ 在 macOS 上不再支持 wid 嵌入式渲染，标准方案是使用
vo=libmpv + render API，由宿主程序提供 OpenGL 上下文并把帧渲染到 FBO。

实现要点：
- 子类化 QOpenGLWidget，让 Qt 负责 GL 上下文的生命周期
- render context 的创建逻辑在 _create_render_context_impl() 中，
  被 initializeGL() / setup_render_context() / paintGL() 三处复用：
  · initializeGL() 是标准入口（Qt 在第一次 paintGL 前调用，已 makeCurrent）
  · setup_render_context() 主动 makeCurrent 创建，处理 initializeGL()
    已被 show()+repaint() 过早触发的情况（initializeGL 只调用一次）
  · paintGL() 兜底，确保 render context 一定能被创建
- 在 paintGL() 中调用 mpv_render_context_render 把帧绘制到默认 FBO
- mpv 通过 update_callback 通知需要重绘，信号转发到 GUI 线程触发 update()
- macOS OpenGL 3.2+ 仅支持 Core Profile，使用 CompatibilityProfile+3.2 是无效组合
"""

import sys
import os
import ctypes

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QOpenGLContext, QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from core.log_manager import global_logger as logger

# mpv 的 get_proc_address 回调签名：void *(void *ctx, const char *name)
_PROC_ADDRESS_TYPE = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p)
_GL_VENDOR = 0x1F00
_GL_RENDERER = 0x1F01
_GL_VERSION = 0x1F02
_GL_COLOR_BUFFER_BIT = 0x00004000
_GL_FRAMEBUFFER = 0x8D40
_GL_RGBA = 0x1908
_GL_UNSIGNED_BYTE = 0x1401

# 渲染诊断开关：只在 macOS 生效，用 GUANGYU_RENDER_DIAG=0 关闭。
# 加诊断的目的是判断"mpv 没画"还是"画了但没上屏"，属于一次性排查手段，
# 下个版本随问题定位一起整体删除。
RENDER_DIAG_ENV = 'GUANGYU_RENDER_DIAG'
RENDER_DIAG_DISABLED_VALUES = ('0', 'false', 'no', 'off')
# 诊断日志节流：前 5 帧逐帧打，之后每 60 帧一条，避免长期刷屏
RENDER_DIAG_FIRST_FRAMES = 5
RENDER_DIAG_FRAME_INTERVAL = 60


def render_diag_enabled():
    """渲染诊断是否开启（仅 macOS，默认开，可用环境变量关闭）。"""
    if sys.platform != 'darwin':
        return False
    value = os.environ.get(RENDER_DIAG_ENV, '1').strip().lower()
    return value not in RENDER_DIAG_DISABLED_VALUES


def _env_flag(name):
    """读取布尔型环境变量开关（1/true/yes/on 视为开）。"""
    return os.environ.get(name, '').strip().lower() in ('1', 'true', 'yes', 'on')


# 双击启动的 .app 拿不到环境变量，所以同时支持配置文件开关：
# 在配置目录写 gl_switches.txt，每行 KEY=VALUE（如 GUANGYU_GL_RED_TEST=1）。
_SWITCH_FILE_NAME = 'gl_switches.txt'


def switch_file_path():
    """返回 GL 开关文件路径（配置目录下）。"""
    try:
        from utils.app_paths import get_config_dir
        return os.path.join(get_config_dir(), _SWITCH_FILE_NAME)
    except Exception:
        return os.path.join(os.path.expanduser('~'), _SWITCH_FILE_NAME)


def read_switch_file():
    """读取开关文件，返回 (键值字典, 路径)。文件不存在时返回空字典。"""
    values = {}
    path = switch_file_path()
    try:
        with open(path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, _, val = line.partition('=')
                values[key.strip()] = val.strip()
    except OSError:
        return {}, path
    return values, path


def switch_enabled(name):
    """开关判定：环境变量优先，其次 gl_switches.txt。"""
    if _env_flag(name):
        return True
    values, _ = read_switch_file()
    return values.get(name, '').strip().lower() in ('1', 'true', 'yes', 'on')


_OPENGL_FRAMEWORK_PATH = '/System/Library/Frameworks/OpenGL.framework/OpenGL'
_gl_framework = None


def _get_gl_framework():
    """懒加载系统 OpenGL 框架并声明所需函数签名（仅诊断用）。

    QOpenGLFunctions.glReadPixels 的末位指针参数在 PySide6 里声明成 32 位整数，
    64 位地址会被判成非法实参（wrong argument values），只能直接调系统框架。
    """
    global _gl_framework
    if _gl_framework is None:
        lib = ctypes.CDLL(_OPENGL_FRAMEWORK_PATH)
        lib.glBindFramebuffer.argtypes = [ctypes.c_uint, ctypes.c_uint]
        lib.glBindFramebuffer.restype = None
        lib.glReadPixels.argtypes = [
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
        ]
        lib.glReadPixels.restype = None
        lib.glGetError.argtypes = []
        lib.glGetError.restype = ctypes.c_uint
        _gl_framework = lib
    return _gl_framework


class MpvGLWidget(QOpenGLWidget):
    """使用 mpv render API 渲染视频的 QOpenGLWidget（macOS 专用）。"""

    # mpv 渲染线程通过此信号触发 GUI 线程的重绘请求
    _render_update_signal = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._render_ctx = None
        self._mpv_handle = None
        self._on_render_update_cb = None
        self._gl_ready = False
        # 创建 render context 时所用的 GL 上下文；上下文被 Qt 重建后必须重新创建
        self._render_ctx_context = None
        self._connected_gl_context = None
        # mpv 需要的 GL 函数解析器；CFUNCTYPE 实例必须保持引用，否则会被 GC
        self._proc_address_cb = None
        self._proc_address_ctx = None
        self._gl_info_logged = False

        # 渲染诊断计数（仅 macOS，开关见 render_diag_enabled）
        self._diag = render_diag_enabled()
        self._diag_paint_count = 0
        self._diag_update_cb_count = 0
        self._diag_update_main_count = 0
        self._diag_idle_logged = False
        # 红屏切分实验：诊断模式下不渲染 mpv，只把整块区域清成纯红。
        # 屏幕变红 = GL 表面被正常合成（问题在 mpv 与 Qt 的 FBO 约定）；
        # 屏幕仍是旧内容/倒置 = 表面根本没上屏（问题在 Qt 与系统合成）。
        self._diag_red_test = self._diag and switch_enabled('GUANGYU_GL_RED_TEST')
        # 试错开关：关闭 QOpenGLWidget 的部分更新（Tahoe 上合成异常时验证用）
        self._diag_no_partial = self._diag and switch_enabled('GUANGYU_GL_NO_PARTIAL')
        # macOS 默认走"统一格式"：控件不再单独 setFormat，跟随 setDefaultFormat。
        # 控件与窗口格式不一致时创建共享 NSOpenGLContext 会失败
        # （"falling back to unshared context"），QOpenGLWidget 的 GL 表面
        # 就不会被合成 —— 这正是长期"有声音无画面"的根因。
        # GUANGYU_GL_LEGACY_FMT=1 可回退到旧行为，仅用于对照排查。
        self._legacy_fmt = (
            sys.platform == 'darwin' and switch_enabled('GUANGYU_GL_LEGACY_FMT')
        )
        # 试错：不让控件成为独立原生表面（取消 WA_NativeWindow）。
        self._diag_no_native = self._diag and switch_enabled('GUANGYU_GL_NO_NATIVE')
        self._diag_red_logged = False

        # macOS OpenGL 3.2+ 只支持 Core Profile；
        # CompatibilityProfile + version(3,2) 是无效组合，会导致上下文创建失败。
        if sys.platform == 'darwin' and not self._legacy_fmt:
            logger.info("[render-diag] 控件格式：跟随默认 QSurfaceFormat（不单独 setFormat）")
        else:
            fmt = QSurfaceFormat()
            fmt.setVersion(3, 2)
            fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
            fmt.setDepthBufferSize(0)
            fmt.setStencilBufferSize(0)
            fmt.setSwapInterval(0)
            # 注意：QSurfaceFormat 无法请求浮点色彩缓冲（rgba16hf）。
            # 这里原先设置的 Red/Green/BlueBufferSize=16 在 macOS 上并不会生成 16-bit
            # 浮点 FBO，Qt 仍会给出 8-bit 缓冲，而 render 时 internal_format=0 也表示
            # "按 8-bit 处理"，两处声明互相矛盾。删掉这些无效请求，保留默认 8-bit；
            # 真正的 HDR/EDR 输出需要自建 GL_RGBA16F FBO 并开启 NSView EDR，
            # 属于必须真机验证的改动，暂不改动渲染链路。
            self.setFormat(fmt)
        try:
            eff = self.format()
            logger.info(
                f"[render-diag] 控件实际格式: {eff.majorVersion()}.{eff.minorVersion()} "
                f"profile={eff.profile()} depth={eff.depthBufferSize()} "
                f"stencil={eff.stencilBufferSize()} samples={eff.samples()}"
            )
        except Exception:
            pass

        if self._diag_no_native:
            logger.info("[render-diag] 试错：控件不设为独立原生窗口（不设 WA_NativeWindow）")
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
            self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
        self.setMinimumSize(1, 1)
        if self._diag_no_partial:
            # 试错：部分更新在 macOS 的 GL over Metal 上曾导致合成异常
            try:
                self.setUpdateBehavior(QOpenGLWidget.UpdateBehavior.NoPartialUpdate)
                logger.info("[render-diag] 已启用试错开关：QOpenGLWidget.NoPartialUpdate")
            except Exception as e:
                logger.info(f"[render-diag] 设置 NoPartialUpdate 失败: {e}")

        # update_callback 来自 mpv 渲染线程，必须通过 QueuedConnection 转发到 GUI 线程
        self._render_update_signal.connect(
            self._on_render_update_main, Qt.ConnectionType.QueuedConnection
        )

        # 红屏模式下不调用 mpv 渲染，mpv 的重绘请求会随之停摆，
        # paintGL 只会在控件首次创建时跑一次（且那时还不可见），
        # 导致"屏幕没变红"无法区分是没画还是没上屏。
        # 这里用定时器自己驱动重绘，保证可见状态下持续出帧。
        self._diag_red_timer = None
        if self._diag_red_test:
            timer = QTimer(self)
            timer.setInterval(33)
            timer.timeout.connect(self.update)
            timer.start()
            self._diag_red_timer = timer
            logger.info("[render-diag] 红屏模式自驱重绘已启动（30fps，不依赖 mpv 回调）")

        # 休眠唤醒/切换用户后 macOS 可能丢弃 GL 上下文，恢复前台时做一次上下文核对
        app = QGuiApplication.instance()
        if app is not None:
            app.applicationStateChanged.connect(self._on_app_state_changed)

    # ------------------------------------------------------------------
    # 对外接口
    # ------------------------------------------------------------------
    def setup_render_context(self, mpv_handle):
        """保存 mpv handle 并尝试创建 render context。

        mpv_render_context_create 要求调用线程已拥有当前 OpenGL 上下文。
        QOpenGLWidget 的 GL 上下文只在 initializeGL / paintGL / resizeGL 期间
        处于 current 状态。

        关键问题：QOpenGLWidget.initializeGL() 只会在第一次 paintGL() 之前
        调用一次。如果在此之前 video_widget.show()+repaint() 已经触发过
        一次 paintEvent（此时 _mpv_handle 还没设置），initializeGL() 会被
        调用但什么都不做，之后 update() 只触发 paintGL() 而不会再调用
        initializeGL()，导致 render context 永远不会创建。

        解决方案：这里主动 makeCurrent() 并尝试创建 render context；
        若 GL 上下文还未就绪（makeCurrent 失败），则回退到 update()
        让 Qt 在下一帧 paintEvent 前调用 initializeGL()。paintGL() 中
        也加了兜底逻辑，确保 render context 一定能被创建。
        """
        if sys.platform != 'darwin':
            return False
        try:
            from services.mpv_common import init_render_api, MPV_AVAILABLE
            if not MPV_AVAILABLE:
                logger.error("libmpv不可用，无法创建render context")
                return False
            init_render_api()
            self._mpv_handle = mpv_handle
            # 主动尝试创建 render context，处理 initializeGL() 已被过早调用的情况
            if not self._render_ctx:
                try:
                    self.makeCurrent()
                    try:
                        self._create_render_context_impl()
                    finally:
                        self.doneCurrent()
                except Exception as e:
                    # makeCurrent 失败说明 GL 上下文还未就绪，回退到 update() 触发 initializeGL
                    logger.debug(f"makeCurrent 创建 render context 失败，等待 initializeGL: {e}")
            # 触发 update：若 render context 已创建则走 paintGL 渲染；否则触发 initializeGL
            self.update()
            logger.info("mpv render context 初始化请求已提交(vo=libmpv, 等待GL上下文就绪)")
            return True
        except Exception as e:
            logger.error(f"setup_render_context失败: {e}")
            return False

    def cleanup(self):
        """释放 render context 资源。

        必须在 mpv_handle 销毁之前调用，否则会泄漏 GL 资源。
        mpv_render_context_free 要求在持有当前 GL 上下文的线程上调用，
        因此这里必须先 makeCurrent；上下文已不可用时宁可不释放也不能裸调，
        否则会在 mpv 内部触发 GL 调用崩溃。
        同时重置 _mpv_handle，避免后续 paintGL() 兜底逻辑使用
        已失效的 handle 创建 render context（HDR 切换场景）。
        """
        self._mpv_handle = None
        if not self._render_ctx:
            self._on_render_update_cb = None
            self._gl_ready = False
            return
        self._release_render_ctx(require_current=True)

    def _release_render_ctx(self, require_current=True):
        """在合适的 GL 上下文下释放 render context。

        require_current=True 时先 makeCurrent；拿不到当前上下文就直接放弃释放
        （保留引用，等 aboutToBeDestroyed 或进程退出），避免无上下文调用崩溃。
        """
        ctx = self._render_ctx
        if not ctx:
            return
        made_current = False
        if require_current:
            gl_ctx = self.context()
            if gl_ctx is None:
                logger.warning("释放 render context 跳过：GL 上下文尚未创建或已销毁")
                return
            try:
                self.makeCurrent()
                made_current = True
            except Exception as e:
                logger.warning(f"释放 render context 跳过：makeCurrent 失败: {e}")
                return
        self._render_ctx = None
        self._render_ctx_context = None
        self._on_render_update_cb = None
        self._gl_ready = False
        try:
            from services.mpv_common import render_context_free
            render_context_free(ctx)
        except Exception as e:
            logger.warning(f"render_context_free异常: {e}")
        finally:
            if made_current:
                try:
                    self.doneCurrent()
                except Exception as e:
                    logger.debug(f"释放 render context 后 doneCurrent 失败: {e}")

    # ------------------------------------------------------------------
    # render context 创建（公共逻辑）
    # ------------------------------------------------------------------
    def _ensure_proc_address_resolver(self):
        """构造 mpv 需要的 get_proc_address 回调。

        mpv 的 OpenGL 后端在 mpv_render_context_create 时要求
        MPV_RENDER_PARAM_OPENGL_INIT_PARAMS 里带一个非空的 get_proc_address，
        缺失/为空时会直接返回 -4（INVALID_PARAMETER）。
        Qt 的 QOpenGLContext.getProcAddress 正好提供同名解析能力，
        这里把它包装成 C 回调并保持引用（否则被 GC 后回调会野指针）。
        """
        ctx = self.context() or QOpenGLContext.currentContext()
        if ctx is None:
            return None
        if self._proc_address_cb is not None and self._proc_address_ctx is ctx:
            return self._proc_address_cb

        def _resolve(_ctx_ptr, name):
            try:
                return ctx.getProcAddress(name) or None
            except Exception:
                return None

        self._proc_address_cb = _PROC_ADDRESS_TYPE(_resolve)
        self._proc_address_ctx = ctx
        return self._proc_address_cb

    def _log_gl_info(self):
        """记录 GL/渲染器信息，用于判断是否跑在软件渲染（虚拟机）上。"""
        if self._gl_info_logged:
            return
        try:
            funcs = self.context().functions()

            def _s(enum):
                value = funcs.glGetString(enum)
                return value.decode('utf-8', 'replace') if isinstance(value, bytes) else (value or '?')

            logger.info(
                f"GL 信息: vendor={_s(_GL_VENDOR)}, renderer={_s(_GL_RENDERER)}, "
                f"version={_s(_GL_VERSION)}, dpr={self.devicePixelRatioF()}"
            )
            self._gl_info_logged = True
        except Exception as e:
            logger.warning(f"读取 GL 信息失败: {e}")

    def _clear_to_red(self):
        """把本控件清成纯红（红屏切分实验专用）。"""
        try:
            funcs = self.context().functions()
            funcs.glClearColor(1.0, 0.0, 0.0, 1.0)
            funcs.glClear(_GL_COLOR_BUFFER_BIT)
        except Exception as e:
            logger.warning(f"红屏清屏失败: {e}")

    def _clear_to_black(self):
        """把本控件的默认 FBO 清成不透明黑。

        没有 render context 时如果完全不绘制，这块原生 GL 表面的内容是未定义的，
        在软件合成/虚拟机环境下会显示出别的缓冲区内容（例如整窗 UI 的倒影），
        看起来像渲染出了错误画面。清黑能保证"没有画面就是黑底"。
        """
        try:
            funcs = self.context().functions()
            funcs.glClearColor(0.0, 0.0, 0.0, 1.0)
            funcs.glClear(_GL_COLOR_BUFFER_BIT)
        except Exception as e:
            logger.debug(f"清空 GL 表面失败: {e}")

    def _create_render_context_impl(self):
        """创建 mpv render context。调用前必须已经 makeCurrent。

        被 initializeGL() / setup_render_context() / paintGL() 三处复用，
        保证无论 initializeGL() 是否被过早触发，render context 都能被创建。
        """
        if not self._mpv_handle:
            return False
        current_ctx = self.context()
        if self._render_ctx and self._render_ctx_context is not current_ctx:
            # Qt 重建了 GL 上下文：旧 render context 已随旧上下文失效。
            # 旧上下文一般已在 aboutToBeDestroyed 中释放；这里只丢弃引用兜底。
            logger.warning("检测到 GL 上下文已重建，重新创建 mpv render context")
            self._render_ctx = None
            self._render_ctx_context = None
            self._on_render_update_cb = None
            self._gl_ready = False
        if self._render_ctx:
            return False
        try:
            from services.mpv_common import (
                render_context_create,
                render_context_set_update_callback,
            )
            resolver = self._ensure_proc_address_resolver()
            if resolver is None:
                logger.warning("GL 上下文尚未就绪，暂时无法创建 mpv render context")
                return False
            self._render_ctx = render_context_create(self._mpv_handle, resolver)
            if not self._render_ctx:
                logger.error("创建mpv render context失败")
                return False
            # 必须保留 CFUNCTYPE 实例引用，否则会被 GC 导致崩溃
            self._on_render_update_cb = ctypes.CFUNCTYPE(
                None, ctypes.c_void_p
            )(self._on_render_update_cb_impl)
            render_context_set_update_callback(
                self._render_ctx, self._on_render_update_cb, ctypes.c_void_p(0)
            )
            self._render_ctx_context = current_ctx
            self._gl_ready = True
            logger.info("mpv render context 创建成功(vo=libmpv, OpenGL Core Profile 3.2)")
            return True
        except Exception as e:
            logger.error(f"创建 render context 失败: {e}")
            self._gl_ready = False
            return False

    # ------------------------------------------------------------------
    # QOpenGLWidget 钩子
    # ------------------------------------------------------------------
    def initializeGL(self):
        """Qt 在第一次 paintEvent 前调用，此时 GL 上下文已 current。

        注意：initializeGL() 只会被调用一次。如果调用时 _mpv_handle 还没
        设置（例如 show()+repaint() 过早触发），这里会直接返回，render
        context 的创建由 setup_render_context() / paintGL() 兜底。
        """
        self._connect_gl_context_signals()
        self._log_gl_info()
        if self._diag:
            logger.info(
                f"[render-diag] 渲染诊断已启用（{RENDER_DIAG_ENV}，仅 macOS，"
                f"下个版本移除）控件={self.width()}x{self.height()} "
                f"dpr={self.devicePixelRatioF():.2f} visible={self.isVisible()} "
                f"handle={bool(self._mpv_handle)} "
                f"红屏={self._diag_red_test} NoPartial={self._diag_no_partial} "
                f"开关文件={switch_file_path()}"
            )
        self._create_render_context_impl()

    def _connect_gl_context_signals(self):
        """监听 GL 上下文销毁，在上下文消失前释放 mpv render context。

        全屏切换、屏幕/DPR 变化、休眠唤醒都可能让 Qt 重建 QOpenGLWidget 的
        GL 上下文。render context 绑定在旧上下文上，必须在旧上下文销毁前释放，
        否则新上下文里继续 render 会直接黑屏或崩溃。
        """
        ctx = self.context()
        if ctx is None or ctx is self._connected_gl_context:
            return
        try:
            ctx.aboutToBeDestroyed.connect(
                self._on_gl_context_about_to_destroy,
                Qt.ConnectionType.DirectConnection,
            )
            self._connected_gl_context = ctx
        except Exception as e:
            logger.warning(f"连接 GL 上下文销毁信号失败: {e}")

    def _on_gl_context_about_to_destroy(self):
        """GL 上下文即将销毁：在其仍为 current 时释放 render context。"""
        try:
            self._release_render_ctx(require_current=True)
        except Exception as e:
            logger.warning(f"GL 上下文销毁时释放 render context 失败: {e}")

    def paintGL(self):
        if self._diag:
            self._diag_paint_count += 1
        if self._diag_red_test:
            # 红屏切分实验：完全不碰 mpv，只清红，用来判断 GL 表面有没有被合成
            self._clear_to_red()
            if self._diag_red_logged is False or self._diag_paint_count % 30 == 0:
                self._diag_red_logged = True
                logger.info(
                    f"[render-diag] 红屏模式：paintGL 只 glClear(红)，不渲染 mpv "
                    f"(paint#{self._diag_paint_count}, 控件={self.width()}x{self.height()}, "
                    f"visible={self.isVisible()})"
                )
            return
        # 兜底：若 initializeGL() 被过早调用导致 render context 未创建，
        # 在 paintGL() 中补创建（此时 GL 上下文已 current）
        if self._mpv_handle and not self._render_ctx and not self._gl_ready:
            self._create_render_context_impl()
        if not self._gl_ready or not self._render_ctx:
            # 没有可渲染的 render context 时也要清黑，避免这块原生 GL 表面
            # 保留未定义内容（软件合成下会显示成其他缓冲区的倒影）。
            self._clear_to_black()
            if self._diag and not self._diag_idle_logged:
                # paintGL 在跑但没有 render context：证明绘制链路通、缺的是 mpv 侧
                self._diag_idle_logged = True
                logger.info(
                    f"[render-diag] paintGL 已执行但无 render context "
                    f"(paint#{self._diag_paint_count}, handle={bool(self._mpv_handle)}, "
                    f"gl_ready={self._gl_ready}, visible={self.isVisible()})"
                )
            return
        try:
            fbo = self.defaultFramebufferObject()
            # defaultFramebufferObject 指向的是物理像素尺寸的 FBO，
            # 逻辑像素（self.width()）在 Retina 上只有一半，直接传会让 mpv
            # 只渲染左上角 1/4 区域、其余为黑边。必须换算成物理像素。
            dpr = self.devicePixelRatioF()
            w = max(1, round(self.width() * dpr))
            h = max(1, round(self.height() * dpr))
            from services.mpv_common import (
                render_context_render,
                render_context_report_swap,
            )
            # swapInterval=0 时若再开启 block_for_target_time，渲染会在 GUI 线程
            # 上阻塞到目标显示时刻（暂停/低帧率直播时表现为界面卡住）。
            # 帧更新由 mpv update_callback 驱动，这里不需要阻塞等待。
            ret = render_context_render(
                self._render_ctx, fbo, w, h, flip_y=True, block_for_target_time=False
            )
            if ret < 0:
                # 错误码改为 warning 级别，便于排查渲染问题
                logger.warning(f"mpv_render_context_render 错误码: {ret}")
            if self._diag:
                self._log_render_diag(ret, fbo, w, h, dpr)
            render_context_report_swap(self._render_ctx)
        except Exception as e:
            logger.warning(f"paintGL 异常: {e}")

    def resizeGL(self, w, h):
        if self._gl_ready:
            self.update()

    # ------------------------------------------------------------------
    # 渲染诊断（仅 macOS，开关见 render_diag_enabled）
    # ------------------------------------------------------------------
    def _log_render_diag(self, ret, fbo, w, h, dpr):
        """记录一次渲染结果：返回码、尺寸、可见性与读回像素。

        节流：前 RENDER_DIAG_FIRST_FRAMES 帧逐帧打，之后每
        RENDER_DIAG_FRAME_INTERVAL 帧一条，避免长期刷屏。
        读回像素用来区分"mpv 没画（纯黑）"和"画了但没上屏（有颜色）"。
        """
        count = self._diag_paint_count
        if count > RENDER_DIAG_FIRST_FRAMES and count % RENDER_DIAG_FRAME_INTERVAL != 0:
            return
        center = self._read_pixel(w // 2, h // 2, fbo)
        top_left = self._read_pixel(1, max(0, h - 2), fbo)
        parent = self.parentWidget()
        parent_size = f"{parent.width()}x{parent.height()}" if parent else "无"
        logger.info(
            f"[render-diag] paint#{count} ret={ret} fbo={fbo} "
            f"渲染={w}x{h} 控件={self.width()}x{self.height()} 父控件={parent_size} "
            f"dpr={dpr:.2f} visible={self.isVisible()} "
            f"中心像素={center} 左上像素={top_left} "
            f"update_cb={self._diag_update_cb_count} update_main={self._diag_update_main_count}"
        )

    def _read_pixel(self, x, y, fbo):
        """用系统 OpenGL 框架读回指定像素的 RGBA 与 glGetError，失败返回原因。"""
        try:
            gl = _get_gl_framework()
            buf = (ctypes.c_ubyte * 4)()
            gl.glBindFramebuffer(_GL_FRAMEBUFFER, int(fbo))
            gl.glReadPixels(
                int(x), int(y), 1, 1, _GL_RGBA, _GL_UNSIGNED_BYTE, ctypes.byref(buf)
            )
            gl_err = int(gl.glGetError()) & 0xFFFFFFFF
            return f"({buf[0]},{buf[1]},{buf[2]},{buf[3]}) gl_err={gl_err}"
        except Exception as e:
            return f"读取失败({e})"

    def _on_app_state_changed(self, state):
        """休眠唤醒/切换用户回到前台时核对 GL 上下文是否还是同一个。"""
        if state != Qt.ApplicationState.ApplicationActive:
            return
        if not self._mpv_handle:
            return
        # 上下文已被替换时不在这里直接创建（此时可能没有 current 上下文），
        # 交给下一次 paintGL/initializeGL 走 _create_render_context_impl 的兜底重建。
        if self._render_ctx and self._render_ctx_context is not self.context():
            logger.warning("唤醒后发现 GL 上下文已变化，等待重新创建 render context")
            self._gl_ready = False
            self._render_ctx = None
            self._render_ctx_context = None
        self.update()

    # ------------------------------------------------------------------
    # mpv update_callback 处理
    # ------------------------------------------------------------------
    def _on_render_update_cb_impl(self, _ctx_ptr):
        """由 mpv 渲染线程调用：通知有新帧需要重绘。

        不能在此直接调用 self.update()（跨线程访问 GUI），
        通过 signal 触发 GUI 线程响应。
        """
        if self._diag:
            self._diag_update_cb_count += 1
            count = self._diag_update_cb_count
            if count <= RENDER_DIAG_FIRST_FRAMES or count % RENDER_DIAG_FRAME_INTERVAL == 0:
                logger.info(f"[render-diag] mpv update callback #{count}")
        try:
            self._render_update_signal.emit()
        except Exception:
            # 信号发射失败时静默忽略，避免在退出阶段崩溃
            pass

    def _on_render_update_main(self):
        """GUI 线程响应 mpv 重绘请求。"""
        if self._diag:
            self._diag_update_main_count += 1
            count = self._diag_update_main_count
            if count <= RENDER_DIAG_FIRST_FRAMES or count % RENDER_DIAG_FRAME_INTERVAL == 0:
                logger.info(
                    f"[render-diag] GUI 线程收到重绘 #{count} "
                    f"(gl_ready={self._gl_ready}, visible={self.isVisible()})"
                )
        if self._gl_ready:
            self.update()
