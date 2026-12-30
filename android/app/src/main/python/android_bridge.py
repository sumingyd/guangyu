import logging
import os
import sys
import time
import secrets

_t0 = time.time()

# 应用版本信息（由 Kotlin 端通过 set_app_info() 设置）
_app_version = '0.0.0.0'
_app_build_date = 'unknown'

# 管理服务器认证 token（首次启动时生成，局域网访问需携带此 token）
# Kotlin 端通过 get_admin_token() 获取，显示在 UI 上供用户扫码或手动输入
_admin_auth_token = ''


# android_bridge 专用 logger：消息通过传播到 root logger 写入 app.log
_ab_logger = logging.getLogger('android_bridge')


def _log(msg, level='I'):
    """统一日志输出：同时写入 logcat（via print）和 app.log（via logging）

    Chaquopy 会把 print() 重定向到 logcat 的 python 标签，
    logging 模块的消息通过 root logger 的 handler 写入 app.log 文件。
    """
    elapsed = time.time() - _t0
    print(f'[{level}][{elapsed:6.2f}s] {msg}', flush=True)
    # 同步写入 app.log（level 映射：I→INFO, W→WARNING, E→ERROR, D→DEBUG）
    py_level = {'I': logging.INFO, 'W': logging.WARNING,
                'E': logging.ERROR, 'D': logging.DEBUG}.get(level, logging.INFO)
    _ab_logger.log(py_level, msg)


def _install_exception_hooks():
    """把 Python 侧未捕获异常写入 app.log。

    背景：Chaquopy 调用只把结果/异常转成字符串回传给 Kotlin，Python 线程或
    回调里漏出去的异常默认只打到 stderr（logcat 的 python 标签），用户导出的
    app.log 里完全看不到栈。这里接管两类未捕获异常，保证现场日志自带 traceback：
    - 主线程/直接调用：sys.excepthook
    - 后台线程：threading.excepthook（Python 3.8+）
    装完仍会调用原 hook，不改变原有崩溃行为。
    """
    def _record(exc_type, exc, tb, where):
        try:
            _ab_logger.critical(
                f'未捕获异常（{where}）: {exc_type.__name__}: {exc}',
                exc_info=(exc_type, exc, tb),
            )
        except Exception:
            pass

    def _sys_hook(exc_type, exc, tb):
        _record(exc_type, exc, tb, 'main')
        sys.__excepthook__(exc_type, exc, tb)

    try:
        sys.excepthook = _sys_hook
    except Exception as e:
        _log(f'install sys.excepthook failed: {e}', 'W')

    try:
        import threading

        previous_thread_hook = getattr(threading, 'excepthook', None)

        def _thread_hook(args):
            name = getattr(getattr(args, 'thread', None), 'name', '?')
            _record(args.exc_type, args.exc_value, args.exc_traceback, f'thread={name}')
            if previous_thread_hook is not None:
                previous_thread_hook(args)

        if previous_thread_hook is not None:
            threading.excepthook = _thread_hook
    except Exception as e:
        _log(f'install threading.excepthook failed: {e}', 'W')


_install_exception_hooks()


def _data_root_candidates(public_root='', private_root='', ext_files_dir='', files_dir=''):
    """数据根目录候选（按优先级）：共享目录 -> 私有目录 -> 外部私有目录 -> 内部目录。"""
    from utils.app_paths import APP_NAME
    candidates = []
    if public_root:
        candidates.append(public_root)
    if private_root:
        candidates.append(private_root)
    if ext_files_dir:
        candidates.append(os.path.join(ext_files_dir, APP_NAME))
    if files_dir:
        candidates.append(os.path.join(files_dir, APP_NAME))
    return candidates


def _setup_android_paths(ext_files_dir='', files_dir='', native_lib_dir='',
                         public_root='', private_root=''):
    """设置 Android 数据根目录（IPTV_DATA_DIR 环境变量）与子目录布局。

    根目录优先级：
    1. public_root（共享存储 /sdcard/GuangYu，需要 MANAGE_EXTERNAL_STORAGE）
    2. private_root（getExternalFilesDir()/GuangYU，无需权限，覆盖安装不丢失）
    3. ext_files_dir/GuangYu（Kotlin 传递的外部私有目录）
    4. files_dir/GuangYu（最终兜底）

    根目录下固定创建 config / logs / cache / data / exports 子目录，
    并把旧目录（ISEP / ISEPP / IPTV_Scanner_Editor_Pro）的数据分类迁移过来。
    """
    from utils.app_paths import (
        APP_NAME, ensure_android_layout, is_writable_dir, migrate_android_layout,
    )

    # Chaquopy 下 sys.platform 可能是 'linux'，显式标记 Android 平台，
    # 否则 app_paths 会退回桌面端的 XDG 目录（曾导致配置读到 .config/GuangYu）
    os.environ['IPTV_ANDROID'] = '1'

    target_dir = None

    # 尝试通过 jnius 获取路径（Chaquopy 某些版本支持）
    try:
        from jnius import autoclass  # type: ignore
        Python = autoclass('com.chaquo.python.Python')
        app = Python.getPlatform().getApplication()
        Environment = autoclass('android.os.Environment')

        # 确保 sys.path 包含 files_dir（Chaquopy 需要）
        jnius_files_dir = app.getFilesDir().getAbsolutePath()
        if jnius_files_dir not in sys.path:
            sys.path.insert(0, jnius_files_dir)
        # 同步 Kotlin 传递的路径（jnius 可用时以 jnius 为准）
        if not files_dir:
            files_dir = jnius_files_dir
        if not ext_files_dir:
            ext_files_dir = app.getExternalFilesDir(None).getAbsolutePath()
        if not public_root or not private_root:
            try:
                ext_storage = Environment.getExternalStorageDirectory().getAbsolutePath()
                public_root = public_root or os.path.join(ext_storage, APP_NAME)
            except Exception as e:
                _log(f'_setup_android_paths: resolve public root failed: {e}', 'W')
            if not private_root and ext_files_dir:
                private_root = os.path.join(ext_files_dir, APP_NAME)
    except Exception as e:
        _log(f'_setup_android_paths: jnius unavailable ({e}), using Kotlin-provided paths')

    if not private_root and ext_files_dir:
        private_root = os.path.join(ext_files_dir, APP_NAME)

    # 记录候选目录，供目录解析与迁移使用
    if public_root:
        os.environ['IPTV_PUBLIC_ROOT'] = public_root
    if private_root:
        os.environ['IPTV_PRIVATE_ROOT'] = private_root
    if ext_files_dir:
        os.environ['IPTV_EXTERNAL_FILES_DIR'] = ext_files_dir
    if files_dir:
        os.environ['IPTV_INTERNAL_DIR'] = files_dir

    # 1. 共享存储根目录（写入探针验证真实可写性，不只看权限声明）
    candidates = _data_root_candidates(
        public_root, private_root, ext_files_dir, files_dir)

    for candidate in candidates:
        try:
            # 必须先用写探针确认真正可写，再建子目录：
            # 权限未授予时 makedirs 会失败但不抛到调用方，只看返回值会误判
            if not is_writable_dir(candidate):
                _log(f'_setup_android_paths: data root not writable ({candidate})', 'W')
                continue
            ensure_android_layout(candidate)
            target_dir = candidate
            _log(f'_setup_android_paths: using data root {target_dir}')
            break
        except Exception as e:
            _log(f'_setup_android_paths: data root failed ({candidate}): {e}', 'W')

    # 最终兜底：home 目录
    if not target_dir:
        try:
            candidate = os.path.join(os.path.expanduser('~'), APP_NAME)
            ensure_android_layout(candidate)
            target_dir = candidate
            _log(f'_setup_android_paths: using home dir {target_dir}', 'W')
        except Exception as e:
            _log(f'_setup_android_paths: home dir failed: {e}', 'E')

    if target_dir:
        os.environ['IPTV_DATA_DIR'] = target_dir

    # 保存 native 库目录路径（供 mpv_common 加载 libmpv.so 使用）
    if native_lib_dir:
        os.environ['IPTV_NATIVE_LIB_DIR'] = native_lib_dir
        _log(f'_setup_android_paths: native_lib_dir={native_lib_dir}')
    else:
        # 尝试通过 jnius 获取
        try:
            from jnius import autoclass  # type: ignore
            Python = autoclass('com.chaquo.python.Python')
            app = Python.getPlatform().getApplication()
            app_info = app.getApplicationInfo()
            native_lib_dir = str(app_info.nativeLibraryDir)
            os.environ['IPTV_NATIVE_LIB_DIR'] = native_lib_dir
            _log(f'_setup_android_paths: native_lib_dir (jnius)={native_lib_dir}')
        except Exception as e:
            _log(f'_setup_android_paths: native_lib_dir not available ({e})')

    # 迁移旧数据（旧共享目录 /sdcard/ISEP、私有 ISEP / ISEPP / IPTV_Scanner_Editor_Pro
    # → 新根目录下按用途分类的 config / logs / cache / data）
    if target_dir:
        try:
            from utils.app_paths import migrate_android_layout
            migrate_android_layout(target_dir, private_root)
        except Exception as e:
            _log(f'_setup_android_paths: migrate layout failed: {e}', 'W')
# 日志等级映射：字符串 → logging 常量
_LOG_LEVEL_MAP = {
    'debug': logging.DEBUG,
    'info': logging.INFO,
    'warn': logging.WARNING,
    'warning': logging.WARNING,
    'error': logging.ERROR,
}

# 当前 Python 日志的“界面/控制台显示级别”（初始默认 INFO，由 Kotlin 端通过
# set_log_level 更新）。它只用于过滤 logcat 与应用内日志查看，不改变 app.log
# 的落盘级别——文件日志始终记录 DEBUG 及以上，避免出问题后连 info 都没有。
_current_log_level = logging.INFO


def _get_log_file_path():
    """获取 app.log 文件路径（统一走目录解析，Android 为 <root>/logs/app.log）"""
    try:
        from utils.app_paths import get_log_dir
        return os.path.join(get_log_dir(), 'app.log')
    except Exception as e:
        _log(f'_get_log_file_path failed: {e}', 'W')
        return os.path.join(os.path.expanduser('~'), 'GuangYu', 'logs', 'app.log')


def _add_file_handler(root_logger):
    """为 root logger 添加 RotatingFileHandler，写入 app.log 文件。

    与 PC 端 core/log_manager.py 保持一致：
    - 每次启动清除旧日志（非追加模式）
    - maxBytes=5MB, backupCount=0
    - 格式: '2026-07-09 01:52:43 - server.context - WARNING - 消息内容'
    """
    try:
        from logging.handlers import RotatingFileHandler

        log_path = _get_log_file_path()
        log_dir = os.path.dirname(log_path)
        if log_dir and not os.path.exists(log_dir):
            os.makedirs(log_dir, exist_ok=True)

        # 每次启动时清除旧日志文件（与 PC 端 LogManager 一致）
        if os.path.exists(log_path):
            try:
                os.remove(log_path)
            except Exception as e:
                _log(f'remove old log file failed: {e}', 'D')

        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=5 * 1024 * 1024,
            backupCount=0,
            encoding='utf-8',
            mode='w',
        )
        # 文件日志固定全量：界面显示级别切换不得裁掉 app.log 的 debug 记录
        file_handler.setLevel(logging.DEBUG)
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S',
        )
        file_handler.setFormatter(formatter)

        # 避免重复添加
        if not any(isinstance(h, RotatingFileHandler) for h in root_logger.handlers):
            root_logger.addHandler(file_handler)

        _log(f'File logging to {log_path} (level=DEBUG, display={logging.getLevelName(_current_log_level)})')
    except Exception as e:
        _log(f'File logging setup failed: {e}', 'W')


def _setup_android_logging():
    """设置 Android 日志：logcat + app.log 文件双通道输出

    1. logcat：优先用 AndroidLog (jnius)，失败则用 print() fallback
    2. app.log：RotatingFileHandler 写入 ISEP 目录，与 PC 端格式一致
    """
    # --- logcat handler ---
    try:
        from jnius import autoclass  # type: ignore
        AndroidLog = autoclass('android.util.Log')

        class AndroidLogHandler(logging.Handler):
            def emit(self, record):
                msg = self.format(record)
                level = record.levelno
                tag = record.name[:23]
                if level >= logging.ERROR:
                    AndroidLog.e(tag, msg)
                elif level >= logging.WARNING:
                    AndroidLog.w(tag, msg)
                elif level >= logging.INFO:
                    AndroidLog.i(tag, msg)
                elif level >= logging.DEBUG:
                    AndroidLog.d(tag, msg)
                else:
                    AndroidLog.v(tag, msg)
        root = logging.getLogger()
        if not any(isinstance(h, AndroidLogHandler) for h in root.handlers):
            handler = AndroidLogHandler()
            # logcat 属于“查看”通道，按显示级别过滤；文件 handler 始终 DEBUG
            handler.setLevel(_current_log_level)
            root.addHandler(handler)
        _log('Android logging via jnius OK')
    except Exception as e:
        _log(f'jnius logging unavailable, using print fallback: {e}', 'W')

        # Fallback: 用 print() 输出日志（Chaquopy 会重定向到 logcat 的 python 标签）
        class PrintLogHandler(logging.Handler):
            def emit(self, record):
                msg = self.format(record)
                level = record.levelname[0]
                print(f'[{level}] {record.name}: {msg}', flush=True)
        root = logging.getLogger()
        if not any(isinstance(h, PrintLogHandler) for h in root.handlers):
            handler = PrintLogHandler()
            handler.setLevel(_current_log_level)
            root.addHandler(handler)
        _log('Android logging via print fallback OK')

    # --- file handler (app.log) ---
    # 注意：不在此处创建 RotatingFileHandler！
    # LogManager（core/log_manager.py）在 server.context 导入时会创建自己的
    # RotatingFileHandler 写入同一个 app.log 文件。如果此处也创建一个，
    # LogManager 初始化时会删除 app.log 再重新创建，导致此处的 handler
    # 指向已删除的文件，所有通过 root logger 的日志（如 server.context）全部丢失。
    # 正确做法：在 init_context() 中 server.context 导入后，将 LogManager 的
    # file handler 添加到 root logger，使所有 logger 共享同一个 handler。
    root = logging.getLogger()
    # root 必须放行 DEBUG，否则文件 handler 收不到 debug（显示级由各 handler 自行过滤）
    root.setLevel(logging.DEBUG)


def set_log_level(level_str='info'):
    """运行时切换日志的“界面显示级别”（由 Kotlin 端通过 Chaquopy callAttr 调用）。

    只影响 logcat / 应用内日志查看的过滤级别；app.log 文件始终记录 DEBUG 及以上。
    与 PC 端 core/log_manager.py 的 LogManager.set_level() 语义一致。

    参数：
        level_str: 'debug' / 'info' / 'warn' / 'error'
    返回 'OK' 表示成功。
    """
    global _current_log_level
    level = _LOG_LEVEL_MAP.get(level_str.lower(), logging.INFO)
    _current_log_level = level

    root = logging.getLogger()
    # 文件日志始终全量：logger 只负责放行，不在这里按显示级别裁剪
    root.setLevel(logging.DEBUG)
    for handler in root.handlers:
        if isinstance(handler, logging.FileHandler):
            handler.setLevel(logging.DEBUG)
        else:
            handler.setLevel(level)

    _log(f'Python log display level set to {level_str} ({logging.getLevelName(level)}), file level=DEBUG')
    return 'OK'


def _find_admin_dir():
    try:
        import server
        server_dir = os.path.dirname(os.path.abspath(server.__file__))
        admin_dir = os.path.join(server_dir, 'admin')
        if os.path.isdir(admin_dir):
            return admin_dir
    except Exception as e:
        _log(f'_find_admin_dir: import server module failed: {e}', 'W')
    this_dir = os.path.dirname(os.path.abspath(__file__))
    for candidate in [
        os.path.join(this_dir, 'server', 'admin'),
        os.path.join(this_dir, 'admin'),
    ]:
        if os.path.isdir(candidate):
            return candidate
    return None

_MIME_TYPES = {
    '.html': 'text/html',
    '.css': 'text/css',
    '.js': 'application/javascript',
    '.json': 'application/json',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.svg': 'image/svg+xml',
    '.ico': 'image/x-icon',
    '.woff': 'font/woff',
    '.woff2': 'font/woff2',
    '.ttf': 'font/ttf',
    '.webmanifest': 'application/manifest+json',
}


def _register_admin_routes_fallback(app, admin_dir):
    # 注册管理后台路由（局域网 Web 管理页面）
    # 注意：routes.py 中的 _register_admin_routes 在 Android 上可能找不到目录
    # 因为 Chaquopy 打包后 server.__file__ 可能指向非标准路径
    # 这里通过 _find_admin_dir 找到的 admin_dir 来注册路由
    if os.path.isdir(admin_dir):
        async def _handle_admin(request):
            from aiohttp import web
            rel_path = request.match_info.get('path', 'index.html')
            if not rel_path or rel_path.endswith('/'):
                rel_path += 'index.html'
            # 安全：防止路径穿越
            file_path = os.path.realpath(os.path.join(admin_dir, rel_path))
            admin_real = os.path.realpath(admin_dir)
            if not file_path.startswith(admin_real + os.sep):
                return web.Response(text='403: Forbidden', status=403)
            if not os.path.isfile(file_path):
                return web.Response(text='404: Not Found', status=404)
            ext = os.path.splitext(rel_path)[1].lower()
            content_type = _MIME_TYPES.get(ext, 'application/octet-stream')
            with open(file_path, 'rb') as f:
                content = f.read()
            return web.Response(
                body=content, content_type=content_type,
                headers={
                    'Cache-Control': 'no-cache, no-store, must-revalidate',
                    'Pragma': 'no-cache',
                    'Expires': '0',
                })

        # create_app() 内部已调用 _register_admin_routes 注册了 /admin/ 路由
        # 这里重复注册会抛 ValueError，用 try/except 忽略
        try:
            app.router.add_get('/admin/', _handle_admin)
            app.router.add_get('/admin/{path:.*}', _handle_admin)
            _log(f'admin UI registered from: {admin_dir}')
        except ValueError:
            _log('admin routes already registered by create_app(), skipping')


# ===================================================================
# 阶段 1：Chaquopy 直调入口（替代 HTTP endpoint）
# 设计原则：
#  - 与现有 start_server 并存，不破坏 WebView 流程
#  - Compose 端通过 Python.getInstance().getModule("android_bridge")
#       .callAttr("method_name", *args).toString() 调用
#  - 返回值统一为 JSON 字符串（Chaquopy 不能直接传 dict/list）
#  - 耗时操作（reload_sources / start_scan / reload_epg / refresh_mappings /
#    search_subtitles / download_subtitle）立即返回，内部启动 daemon 线程
#  - 调用者应在 Kotlin Dispatchers.IO 中调用，避免阻塞 UI 线程
# ===================================================================

import json as _json  # noqa: E402
import threading as _threading  # noqa: E402

_ctx_lock = _threading.Lock()
_inited = False


def _ok(data):
    """序列化成功响应。data 可以是 dict/list/str/int/bool/None"""
    return _json.dumps(data, ensure_ascii=False, default=str)


def _err(message, **extra):
    """序列化错误响应。message 是错误描述，extra 附加字段"""
    payload = {'error': str(message)}
    payload.update(extra)
    return _json.dumps(payload, ensure_ascii=False)


def set_app_info(version='', build_date=''):
    """设置应用版本信息（由 Kotlin 端通过 Chaquopy callAttr 调用）。

    版本信息存储在全局变量中，供 API 端点和管理界面使用。

    参数：
        version: 应用版本号（如 '48.2.0.2'），来自 PackageManager.versionName
        build_date: 编译日期（如 '2026-07-07'），来自 BuildConfig
    """
    global _app_version, _app_build_date
    if version:
        _app_version = version
    if build_date:
        _app_build_date = build_date
    _log(f'set_app_info: version={_app_version}, build_date={_app_build_date}')
    return 'OK'


def get_storage_info():
    """返回当前实际使用的存储路径（供设置/关于页展示）。

    包含根目录与 config/logs/cache/data/exports 子目录、是否共享存储、
    以及降级原因，Kotlin 端据此显示真实路径而不是猜测。
    """
    try:
        from utils.app_paths import get_storage_info as _info
        return _ok(_info())
    except Exception as e:
        _ab_logger.exception('get_storage_info failed')
        return _err(f'get_storage_info failed: {e}')


def refresh_storage_root(public_root='', private_root=''):
    """授权返回后重新解析数据根目录（运行期切换，不必重启应用）。

    首启引导里点了「去授权」，用户授完返回应用时 Kotlin 端调用本函数：
    传入最新候选路径，按写探针重新挑根；确实从私有目录切到共享目录时，
    把旧目录数据迁移过去（只复制不覆盖）、日志与配置路径一并重定向，
    最后返回与 get_storage_info 相同的结构，让「关于」立刻显示新目录。
    """
    try:
        from utils.app_paths import (
            get_android_private_root, get_android_public_root, get_storage_info,
            is_writable_dir, migrate_android_layout, switch_android_root,
        )
        if public_root:
            os.environ['IPTV_PUBLIC_ROOT'] = public_root
        if private_root:
            os.environ['IPTV_PRIVATE_ROOT'] = private_root
        public_root = get_android_public_root()
        private_root = get_android_private_root()

        candidates = _data_root_candidates(
            public_root, private_root,
            os.environ.get('IPTV_EXTERNAL_FILES_DIR', ''),
            os.environ.get('IPTV_INTERNAL_DIR', ''))
        new_root = ''
        for candidate in candidates:
            if is_writable_dir(candidate):
                new_root = candidate
                break

        switched = bool(new_root) and switch_android_root(new_root)
        if switched:
            _log(f'refresh_storage_root: data root -> {new_root}')
            try:
                # 旧目录（私有目录）里的数据搬到新根，目标已存在的文件不覆盖
                migrate_android_layout(new_root, private_root)
            except Exception as e:
                _log(f'refresh_storage_root: migrate failed: {e}', 'W')
            try:
                from core.log_manager import global_logger
                new_log = global_logger.rebind_log_file()
                _log(f'refresh_storage_root: log file -> {new_log}')
            except Exception as e:
                _log(f'refresh_storage_root: rebind log failed: {e}', 'W')
            try:
                from core.config_manager import ConfigManager
                if ConfigManager().rebind_storage():
                    _log('refresh_storage_root: config rebound to new root')
            except Exception as e:
                _log(f'refresh_storage_root: rebind config failed: {e}', 'W')
        else:
            _log('refresh_storage_root: data root unchanged (no writable candidate or same root)', 'W')
        return _ok(get_storage_info())
    except Exception as e:
        _ab_logger.exception('refresh_storage_root failed')
        return _err(f'refresh_storage_root failed: {e}')


def init_context(ext_files_dir='', files_dir='', log_level='info', native_lib_dir='',
                 public_root='', private_root=''):
    """初始化 Python 环境 + ServerContext 单例，立即返回（不阻塞）。

    参数 ext_files_dir / files_dir 由 Kotlin 端通过 Chaquopy callAttr 传入，
    用于在 jnius 不可用时定位 Android 数据目录。
    public_root / private_root 分别是共享目录（/sdcard/GuangYu）与应用私有目录
    （getExternalFilesDir()/GuangYu），由 Kotlin 端按权限状态传入。
    参数 log_level 由 Kotlin 端传入，设置 Python 日志等级（debug/info/warn/error）。

    返回 'OK' 表示成功，'FAILED: ...' 表示错误。
    Compose 端应在 Dispatchers.IO 调用，调用后用 get_status_json() 轮询加载进度。
    """
    global _inited
    with _ctx_lock:
        if _inited:
            return 'OK'
        try:
            _setup_android_paths(ext_files_dir, files_dir, native_lib_dir,
                                 public_root, private_root)
            # 在设置日志前先应用 Kotlin 端传入的日志等级
            if log_level:
                set_log_level(log_level)
            _setup_android_logging()
            _log(f'init_context: paths and logging setup done (log_level={log_level})')

            # 设置配置目录（与 start_server() 保持一致）
            # 不使用 os.chdir（全局状态，多线程不安全）
            from utils.app_paths import get_config_dir
            config_dir = get_config_dir()
            if config_dir:
                os.makedirs(config_dir, exist_ok=True)
                os.environ['IPTV_CONFIG_DIR'] = config_dir
                _log(f'init_context: config_dir={config_dir}')

            from server.context import ServerContext

            # 在 ServerContext.get_instance() 之前，先将 LogManager 的 file handler
            # 添加到 root logger，使 get_instance() 内部的日志（如"从缓存加载了 N 个频道"）
            # 也能写入 app.log。LogManager 在 server.context 导入时已初始化，此时
            # handler 已挂在 'IPTVScanner' logger 上，共享到 root logger 后所有子 logger
            # 的日志通过传播机制都能写入 app.log。
            try:
                from core.log_manager import global_logger as _glm
                _glm_logger = _glm.get_logger()
                if _glm_logger.handlers:
                    _glm_handler = _glm_logger.handlers[0]
                    # 将 handler 从 IPTVScanner logger 移到 root logger，
                    # 使所有 logger（IPTVScanner, server.context 等）的消息
                    # 通过传播到 root 统一写入 app.log + logcat，且不重复。
                    _glm_logger.removeHandler(_glm_handler)
                    root = logging.getLogger()
                    if not any(h is _glm_handler for h in root.handlers):
                        root.addHandler(_glm_handler)
                    # 文件 handler 始终记录全量（显示级只作用于 logcat / 应用内查看）
                    _glm_handler.setLevel(logging.DEBUG)
                    _log('Moved LogManager file handler to root logger (app.log)')
                else:
                    _log('LogManager has no file handler, skipping move', 'W')
            except Exception as _e:
                _log(f'Failed to move LogManager handler: {_e}', 'W')

            ServerContext.get_instance(main_window=None)

            try:
                _ctx = ServerContext.get_instance(main_window=None)
                _sm = _ctx.get_epg_parser()
                # EPG 缓存的「探测 + 加载 + 是否需要下载」统一由
                # ServerContext._init_epg_parser 在后台线程完成（同一路径、同一判定）。
                # 这里只读取它的结果，不要再做一次独立的 exists 探测：否则会出现
                # 「探测说没缓存、紧接着又从同一文件加载 81MB」的矛盾日志，
                # 并让每次冷启动都被误判为需要重下 EPG。
                if _sm is None:
                    _log('init_context: EPG parser init in progress (background)')
                elif getattr(_sm, '_epg_data', None):
                    _log(f'init_context: EPG cache ready ({len(_sm._epg_data)} channels)')
                else:
                    _log('init_context: EPG cache not loaded yet (background init pending)')
            except Exception as _e:
                _log(f'init_context: load EPG cache failed: {_e}', 'W')

            _log('init_context: ServerContext initialized (standalone mode)')
            _inited = True
            return 'OK'
        except Exception as e:
            import traceback
            traceback.print_exc()
            _log(f'init_context failed: {e}', 'E')
            _ab_logger.exception('init_context failed')
            # 错误信息带回 Kotlin 端 logcat（'操作失败' 无法定位根因）
            return _err(f'init_context failed: {e}')


def _get_ctx():
    """获取已初始化的 ServerContext 实例。未初始化时返回 None。"""
    if not _inited:
        return None
    try:
        from server.context import ServerContext
        return ServerContext.get_instance(main_window=None)
    except Exception as e:
        _log(f'_get_ctx failed: {e}', 'W')
        return None


# -------------------------------------------------------------------
# 状态与频道查询
# -------------------------------------------------------------------

def get_status_json():
    """返回 standalone 状态 JSON：channels_total / source_loading / source_message / source_warning
    / epg_updated_at / epg_age_seconds / epg_has_data / epg_loading

    epg_updated_at 是 Python 侧 EPG 数据的版本（最后加载/下载完成时间）。
    Android 端后台下载 EPG 时不会同步通知 Kotlin，Kotlin 只能靠轮询这个值
    判断 EPG 是否已经换了一份，从而重建自己缓存过的那份节目单。
    多源 EPG 每合并完一个源就会更新一次（逐源发布），Kotlin 因此能先拿到
    第一个源的节目单。
    epg_loading 表示 EPG 是否仍在下载/解析，用来区分「节目单还在加载」与
    「这个频道本来就没有节目单」。
    epg_age_seconds 用来判断数据是否已经太旧（EPG 源只覆盖往后几天）。
    """
    if not _inited:
        return _ok({'inited': False, 'channels_total': 0,
                    'source_loading': False, 'source_message': 'not inited',
                    'source_warning': '', 'epg_updated_at': '',
                    'epg_age_seconds': -1, 'epg_has_data': False,
                    'epg_loading': False})
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('no context')
        status = ctx.get_source_load_status() or {}
        channels = ctx.get_all_channels() or []
        epg_updated = ''
        epg_age_seconds = -1
        epg_has_data = False
        epg_loading = False
        try:
            sm = ctx.get_epg_parser()
            if sm is not None:
                epg_has_data = bool(sm.has_epg_data())
                last_update = getattr(sm, '_last_epg_update', None)
                if last_update is not None:
                    epg_updated = last_update.isoformat()
                    epg_age_seconds = max(0, int(time.time() - last_update.timestamp()))
                checker = getattr(sm, 'is_epg_loading', None)
                if callable(checker):
                    epg_loading = bool(checker())
        except Exception:
            epg_updated = ''
        return _ok({
            'inited': True,
            'channels_total': len(channels),
            'source_loading': bool(status.get('loading', False)),
            'source_message': str(status.get('message', '')),
            'source_warning': str(status.get('warning', '')),
            'epg_updated_at': epg_updated,
            'epg_age_seconds': epg_age_seconds,
            'epg_has_data': epg_has_data,
            'epg_loading': epg_loading,
        })
    except Exception as e:
        _ab_logger.exception('get_status_json failed')
        return _err(str(e))


def get_channels_json(page=1, size=100, group='', search='', valid_filter='', source_filter=''):
    """频道分页列表。返回 {total, page, page_size, channels, groups}"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        all_channels = ctx.get_all_channels() or []
        # 过滤
        filtered = all_channels
        if group:
            filtered = [c for c in filtered if c.get('group', '') == group]
        if search:
            s = search.lower()
            filtered = [c for c in filtered if s in c.get('name', '').lower() or s in c.get('group', '').lower()]
        if valid_filter in ('valid', 'suspected', 'invalid'):
            from services.validity_tiers import channel_tier
            filtered = [c for c in filtered if channel_tier(c) == valid_filter]
        if source_filter == 'local':
            filtered = [c for c in filtered if not c.get('source', '')]
        elif source_filter == 'sub':
            filtered = [c for c in filtered if c.get('source', '')]
        total = len(filtered)
        # 分页（单页上限放宽：Kotlin 端 loadChannels 依赖大页一次性拉取做本地过滤）
        page = max(1, int(page))
        size = max(1, min(int(size), 10_000))
        start = (page - 1) * size
        end = start + size
        page_channels = filtered[start:end]
        # 保留 _index 字段（server 端包含），去掉其他内部下划线字段
        from services.logo_resolver import resolve_channel_logo
        clean = []
        for i, c in enumerate(page_channels):
            item = {k: v for k, v in c.items() if not k.startswith('_')}
            # 与 PC 共用同一套台标来源优先级（本地/M3U/EPG/规则）
            item['logo'] = resolve_channel_logo(c)
            item['_index'] = all_channels.index(c) if c in all_channels else start + i
            clean.append(item)
        # 分组列表（按首次出现顺序去重，与 server 端一致）
        groups = list(dict.fromkeys(c.get('group', '') for c in all_channels if c.get('group')))
        return _ok({
            'total': total,
            'page': page,
            'page_size': size,
            'channels': clean,
            'groups': groups,
        })
    except Exception as e:
        _ab_logger.exception('get_channels_json failed')
        return _err(str(e))


def get_channel_json(idx):
    """返回单个频道 JSON。idx 是频道索引（基于 get_all_channels 全量列表）"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        channels = ctx.get_all_channels() or []
        idx = int(idx)
        if idx < 0 or idx >= len(channels):
            return _err('idx out of range')
        c = channels[idx]
        item = {k: v for k, v in c.items() if not k.startswith('_')}
        from services.logo_resolver import resolve_channel_logo
        item['logo'] = resolve_channel_logo(c)
        return _ok(item)
    except Exception as e:
        _ab_logger.exception('get_channel_json failed')
        return _err(str(e))


def get_groups_json():
    """返回所有频道分组列表（按 M3U 顺序去重）。[{name, count}]"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        channels = ctx.get_all_channels() or []
        from collections import OrderedDict
        groups = OrderedDict()
        for c in channels:
            g = c.get('group', '未分类') or '未分类'
            groups[g] = groups.get(g, 0) + 1
        return _ok([{'name': k, 'count': v} for k, v in groups.items()])
    except Exception as e:
        _ab_logger.exception('get_groups_json failed')
        return _err(str(e))


# -------------------------------------------------------------------
# 频道 CRUD（standalone 模式直接操作 _channels）
# -------------------------------------------------------------------

def add_channel(url, name, group='', local_source=''):
    """添加频道到列表末尾。返回 {idx} 或 {error}

    local_source 为本地列表条目 id（打开文件夹/单个文件时由 Kotlin 传入）；
    为空或条目已不存在时归入默认条目「本地频道」。
    """
    try:
        _log(f'add_channel: name={name}, url={url}, group={group}')
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        local_source_id = str(local_source or '').strip()
        if not local_source_id or not ctx.has_local_source(local_source_id):
            local_source_id = ctx._ensure_default_local_source()['local_source_id']
        new_ch = {
            'name': str(name), 'url': str(url), 'group': str(group or '未分类'),
            'logo': '', 'tvg_id': '', 'tvg_name': '', 'tvg_chno': '',
            'tvg_shift': '', 'catchup': '', 'catchup_days': '',
            'catchup_source': '', 'catchup_correction': '', 'fcc': '',
            'resolution': '', 'valid': None, 'validity': None, 'status': '待检测',
            'id': len(ctx._channels) + 1,
            'source': '',  # 空源 = 手动添加/本地频道
            'local_source': local_source_id,
        }
        ctx._channels.append(new_ch)
        # 持久化：进程重启后添加的频道不丢失
        ctx._save_channels_to_cache()
        return _ok({'idx': len(ctx._channels) - 1})
    except Exception as e:
        _ab_logger.exception('add_channel failed')
        return _err(str(e))


def update_channel(idx, json_data):
    """更新频道字段。json_data 是 JSON 字符串，键为字段名。返回 {ok} 或 {error}"""
    try:
        _log(f'update_channel: idx={idx}')
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        idx = int(idx)
        if idx < 0 or idx >= len(ctx._channels):
            return _err('idx out of range')
        data = _json.loads(json_data) if isinstance(json_data, str) else json_data
        ctx._channels[idx].update(data)
        # 持久化：更新频道信息后立即保存
        ctx._save_channels_to_cache()
        return _ok({'ok': True})
    except Exception as e:
        _ab_logger.exception('update_channel failed')
        return _err(str(e))


def _truthy(value):
    """把 Kotlin/JSON 传入的开关值统一转成 bool。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ('1', 'true', 'yes', 'on')
    return False


def _managed_file_roots():
    """允许删除文件的根目录（realpath），只包含应用自己管理的缓存/导入目录。

    本地媒体由应用复制到私有缓存或导入目录，用户自己的其它目录不在白名单内，
    即使频道记录指向外部路径也不会被删除。
    """
    roots = []
    try:
        from utils.app_paths import get_cache_dir, get_export_dir
        roots.append(get_cache_dir())
        roots.append(get_export_dir())
    except Exception:
        pass
    # Android 应用私有缓存/文件目录（导入的本地媒体默认落在这里）
    try:
        from jnius import autoclass
        Python = autoclass('com.chaquo.python.Python')
        app = Python.getPlatform().getApplication()
        roots.append(app.getCacheDir().getAbsolutePath())
        roots.append(app.getFilesDir().getAbsolutePath())
    except Exception:
        files_dir = os.environ.get('IPTV_INTERNAL_DIR', '')
        if files_dir:
            roots.append(os.path.join(os.path.dirname(files_dir), 'cache'))
            roots.append(files_dir)
    ext_files_dir = os.environ.get('IPTV_EXTERNAL_FILES_DIR', '')
    if ext_files_dir:
        roots.append(ext_files_dir)

    resolved = []
    for root in roots:
        if not root:
            continue
        try:
            real = os.path.realpath(root)
        except OSError:
            continue
        if real and real not in resolved:
            resolved.append(real)
    return resolved


def _is_under_root(path, root):
    try:
        return os.path.commonpath([os.path.realpath(path), root]) == root
    except (ValueError, OSError):
        return False


def _delete_local_file(url):
    """删除本地频道对应的文件，严格限定在应用管理目录内。

    返回 'deleted' / 'skipped'：
    - 非本地绝对路径、非普通文件、符号链接、超出白名单根目录 -> skipped；
    - 只删除文件本身，不删除目录或同目录其它文件。
    """
    try:
        raw = (url or '').strip()
        if not raw:
            return 'skipped'
        if raw.startswith('file://'):
            raw = raw[7:]
        if not os.path.isabs(raw):
            return 'skipped'
        if os.path.islink(raw):
            return 'skipped'
        real = os.path.realpath(raw)
        if not os.path.isfile(real):
            return 'skipped'
        roots = _managed_file_roots()
        if not any(_is_under_root(real, root) for root in roots):
            return 'skipped'
        os.remove(real)
        return 'deleted'
    except Exception as e:
        _log(f'delete local file failed: {url}: {e}', 'W')
        return 'skipped'


def _remove_channel_files(removed, delete_files):
    """按需删除被移除本地频道对应的文件，返回 (deleted, skipped)。"""
    deleted = 0
    skipped = 0
    if not _truthy(delete_files):
        return deleted, skipped
    for ch in removed:
        if ch.get('source', ''):
            continue
        result = _delete_local_file(ch.get('url', ''))
        if result == 'deleted':
            deleted += 1
        else:
            skipped += 1
    return deleted, skipped


def delete_channel(idx, delete_files=False):
    """删除指定索引的频道。返回 {deleted, files_deleted, files_skipped} 或 {error}"""
    try:
        _log(f'delete_channel: idx={idx} delete_files={delete_files}')
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        idx = int(idx)
        if idx < 0 or idx >= len(ctx._channels):
            return _err('idx out of range')
        if ctx._channels[idx].get('source', ''):
            # 与批量删除、清空保持一致：订阅频道不属于本地列表，不能从这里删除
            return _err('只能删除本地频道，订阅频道请通过订阅源管理移除')
        entry = ctx._channels.pop(idx)
        files_deleted, files_skipped = _remove_channel_files([entry], delete_files)
        # 删掉最后一条频道后，对应本地列表条目也一并移除，避免留下删不掉的空行
        ctx.prune_empty_local_sources()
        # 持久化：删除后立即保存，防止已删除频道在重启后复活
        ctx._save_channels_to_cache()
        return _ok({
            'deleted': 1,
            'files_deleted': files_deleted,
            'files_skipped': files_skipped,
        })
    except Exception as e:
        _ab_logger.exception('delete_channel failed')
        return _err(str(e))


def delete_channels(indices, delete_files=False):
    """批量删除本地频道，indices 为逗号分隔索引或 JSON 数组。

    只允许删除 source 为空的本地频道，订阅频道即使索引传错也不会被删。
    delete_files 为真时连带删除白名单目录内的文件，越界文件跳过。
    返回 {deleted, files_deleted, files_skipped} 或 {error}
    """
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        if isinstance(indices, str):
            raw = indices.strip()
            if raw.startswith('['):
                idxs = _json.loads(raw)
            else:
                idxs = [x for x in raw.split(',') if x.strip()]
        else:
            idxs = list(indices)
        valid = []
        for value in idxs:
            try:
                i = int(value)
            except (TypeError, ValueError):
                continue
            if 0 <= i < len(ctx._channels) and not ctx._channels[i].get('source', ''):
                valid.append(i)
        valid = sorted(set(valid), reverse=True)
        if not valid:
            return _err('no local channel to delete')
        removed = [ctx._channels[i] for i in valid]
        files_deleted, files_skipped = _remove_channel_files(removed, delete_files)
        for i in valid:
            ctx._channels.pop(i)
        ctx.prune_empty_local_sources()
        # 持久化：删除后立即保存，防止已删除频道在重启后复活
        ctx._save_channels_to_cache()
        return _ok({
            'deleted': len(valid),
            'files_deleted': files_deleted,
            'files_skipped': files_skipped,
        })
    except Exception as e:
        _ab_logger.exception('delete_channels failed')
        return _err(str(e))


def clear_local_channels(delete_files=False):
    """清空所有本地频道与本地列表条目。返回 {cleared, files_deleted, files_skipped}"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        # 停用条目名下的频道也要一起清掉，否则重新启用后会“复活”
        local_channels = ctx.remove_all_local_channels()
        files_deleted, files_skipped = _remove_channel_files(local_channels, delete_files)
        return _ok({
            'cleared': len(local_channels),
            'files_deleted': files_deleted,
            'files_skipped': files_skipped,
        })
    except Exception as e:
        _ab_logger.exception('clear_local_channels failed')
        return _err(str(e))


# -------------------------------------------------------------------
# 本地列表（多条本地源）
# -------------------------------------------------------------------

def get_local_sources_json():
    """返回本地列表条目（含每条名下频道数，停用条目也计数）"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        return _ok(ctx.get_local_sources())
    except Exception as e:
        _ab_logger.exception('get_local_sources_json failed')
        return _err(str(e))


def add_local_source(name, kind=''):
    """新建一条本地列表条目（暂不含频道），返回条目 JSON"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        entry = ctx.add_local_source(_local_source_name(name), kind=str(kind or ''))
        entry['channel_count'] = 0
        return _ok(entry)
    except Exception as e:
        _ab_logger.exception('add_local_source failed')
        return _err(str(e))


def set_local_source_enabled(local_source_id, enabled='true'):
    """切换本地列表启停。停用的条目不参与本地列表展示，频道数据仍保留"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        if not ctx.set_local_source_enabled(str(local_source_id), _truthy(enabled)):
            return _err('本地列表不存在')
        return _ok({'ok': True})
    except Exception as e:
        _ab_logger.exception('set_local_source_enabled failed')
        return _err(str(e))


def delete_local_source(local_source_id):
    """删除一条本地列表及其名下频道（不动本地文件）。返回 {deleted}"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        removed = ctx.delete_local_source(str(local_source_id))
        return _ok({'deleted': removed})
    except Exception as e:
        _ab_logger.exception('delete_local_source failed')
        return _err(str(e))


def rename_local_source(local_source_id, name):
    """重命名本地列表条目（只改展示名，不动频道与本地文件）。"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        if not ctx.rename_local_source(str(local_source_id), str(name or '')):
            return _err('本地列表不存在或名称为空')
        return _ok({'ok': True})
    except Exception as e:
        _ab_logger.exception('rename_local_source failed')
        return _err(str(e))


def reorder_local_sources(ids_json):
    """按给定 local_source_id 顺序持久化本地列表排序（顺序即展示优先级）。"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        ids = _json.loads(ids_json) if isinstance(ids_json, str) else (ids_json or [])
        if not ctx.reorder_local_sources([str(i) for i in ids]):
            return _err('排序为空')
        return _ok({'ok': True})
    except Exception as e:
        _ab_logger.exception('reorder_local_sources failed')
        return _err(str(e))


def get_channels_for_sources_json(local_ids_json, source_urls_json):
    """按本地源 id / 订阅源 URL 取频道（含停用本地列表的频道），用于批量导出 M3U。"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        local_ids = _json.loads(local_ids_json) if isinstance(local_ids_json, str) else (local_ids_json or [])
        source_urls = _json.loads(source_urls_json) if isinstance(source_urls_json, str) else (source_urls_json or [])
        local_ids = [str(i) for i in local_ids if i]
        source_urls = [str(u) for u in source_urls if u]

        from services.logo_resolver import resolve_channel_logo

        def _clean(channel):
            item = {k: v for k, v in channel.items() if not k.startswith('_')}
            item['logo'] = resolve_channel_logo(channel)
            return item

        by_local = {}
        for channel in ctx.get_channels_for_local_sources(local_ids):
            by_local.setdefault(channel.get('local_source', ''), []).append(channel)
        by_source = {}
        wanted_urls = set(source_urls)
        if wanted_urls:
            for channel in ctx.get_all_channels() or []:
                src = channel.get('source', '')
                if src in wanted_urls:
                    by_source.setdefault(src, []).append(channel)

        ordered = []
        for local_id in local_ids:
            ordered.extend(by_local.get(local_id, []))
        for url in source_urls:
            ordered.extend(by_source.get(url, []))
        return _ok({'channels': [_clean(c) for c in ordered]})
    except Exception as e:
        _ab_logger.exception('get_channels_for_sources_json failed')
        return _err(str(e))


def _describe_parse_failure(stats):
    """把解析统计翻成用户能看懂的一句话，同时用于失败提示与日志"""
    if not stats:
        return '解析结果为空'
    extinf = int(stats.get('extinf') or 0)
    skipped = int(stats.get('skipped_invalid_url') or 0)
    if extinf <= 0:
        return '没有找到任何频道行'
    if skipped > 0:
        reason = stats.get('skip_reason') or '地址无效'
        return f'{extinf} 条频道行的播出地址都无效（{reason}）'
    return f'{extinf} 条频道行里没有可用的播出地址'


def _local_source_name(raw):
    """本地列表名称：取文件名并去掉播放列表扩展名，空名兜底「导入列表」。"""
    text = str(raw or '').strip()
    if not text:
        return '导入列表'
    for ext in ('.m3u8', '.m3u', '.txt'):
        if text.lower().endswith(ext):
            name = text[: -len(ext)].strip()
            return name or text
    return text


def import_channels(content, name=''):
    """解析 M3U 内容并追加到频道列表。返回 {imported, format, epg_url} 或 {error}

    如果 M3U 头部包含 x-tvg-url 属性，会提取 EPG URL 并返回，
    调用方可据此自动添加 EPG 订阅源。

    解析不出任何频道时返回 error，而不是 imported=0：调用方据此提示失败，
    界面上不会再出现「导入成功 / 已导入 0 个频道」。

    日志只记录长度、格式与开头摘要：畸形播放列表可能是单行上百 MB，
    把原文写进日志既可能撑爆堆，也会把有效信息全部轮转掉。
    """
    from services.m3u_parser import (
        detect_playlist_format, extract_tvg_url_from_header,
        parse_m3u_content, preview_for_log,
    )
    raw = content if isinstance(content, str) else ''
    fmt = 'unknown'
    stats = {}
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        fmt = detect_playlist_format(raw)
        _log(f'import_channels 开始: name={preview_for_log(name, 80)!r} '
             f'字符数={len(raw)} 格式={fmt}')
        if fmt == 'empty':
            _log('import_channels 失败: 内容为空，未解析到任何频道', 'W')
            return _err('文件内容为空，未解析到任何频道')
        if fmt == 'html':
            _log(f'import_channels 失败: 内容是网页而不是播放列表 '
                 f'摘要={preview_for_log(raw, 200)!r}', 'W')
            return _err('文件内容是网页而不是播放列表，请检查下载地址')
        channels, header_attrs = parse_m3u_content(raw, stats=stats)
        # 提取 M3U 头部的 x-tvg-url EPG 地址
        epg_url = ''
        if header_attrs and header_attrs.get('epg_url'):
            epg_url = header_attrs['epg_url']
        else:
            # fallback: 直接从第一行提取
            for line in raw.splitlines()[:5]:
                if line.startswith('#EXTM3U'):
                    epg_url = extract_tvg_url_from_header(line) or ''
                    break
        if not channels:
            reason = _describe_parse_failure(stats)
            _log(f'import_channels 失败: {reason} 格式={fmt} 字符数={len(raw)} '
                 f'频道行={stats.get("extinf", 0)} 无效地址={stats.get("skipped_invalid_url", 0)} '
                 f'摘要={preview_for_log(raw, 200)!r}', 'W')
            return _err(f'未解析到任何频道（{reason}）')
        # 每导入一份播放列表生成一条本地列表，名称取文件名（不含扩展名）
        entry = ctx.add_local_source(_local_source_name(name), kind='import')
        entry_id = entry['local_source_id']
        # 给新频道 id 和 source 标记
        # source='' 表示手动导入的频道（非订阅源），在 Android 端 LOCAL tab 显示
        base_id = len(ctx._channels)
        for i, c in enumerate(channels):
            c['id'] = base_id + i + 1
            c['source'] = ''  # 手动导入 = 本地频道
            c['local_source'] = entry_id
        ctx._channels.extend(channels)
        # 持久化：导入的频道重启后不丢失
        ctx._save_channels_to_cache()
        local_total = sum(1 for c in ctx._channels if not c.get('source', ''))
        result = {'imported': len(channels), 'format': fmt}
        if epg_url:
            result['epg_url'] = epg_url
        _log(f'import_channels 完成: 格式={fmt} 解析={len(channels)} '
             f'频道总数={len(ctx._channels)} 本地频道数={local_total} '
             f'epg_url={"有" if epg_url else "无"}')
        return _ok(result)
    except Exception as e:
        _log(f'import_channels 异常: 格式={fmt} 字符数={len(raw)} '
             f'{type(e).__name__}: {preview_for_log(e, 300)}', 'E')
        _ab_logger.exception('import_channels failed')
        return _err(f'{type(e).__name__}: {preview_for_log(e, 300)}')
# -------------------------------------------------------------------
# 订阅源管理
# -------------------------------------------------------------------

def get_sources_json():
    """返回订阅源列表 JSON"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        config = ctx.get_config()
        if config is None:
            return _err('no config')
        sources = config.load_playlist_sources() or []
        return _ok(sources)
    except Exception as e:
        _ab_logger.exception('get_sources_json failed')
        return _err(str(e))


# -------------------------------------------------------------------
# 收藏（Android 端唯一真源：Kotlin 侧只做展示缓存）
# -------------------------------------------------------------------

_favorites_service = None
_favorites_service_lock = _threading.Lock()


def _get_favorites_service():
    """返回绑定当前 ConfigManager 的 FavoritesService（懒加载单例）。"""
    global _favorites_service
    ctx = _get_ctx()
    if ctx is None:
        return None
    with _favorites_service_lock:
        if _favorites_service is None:
            config = ctx.get_config()
            if config is None:
                return None
            from services.favorites_service import FavoritesService
            _favorites_service = FavoritesService(config)
    return _favorites_service


def _flush_config():
    """收藏写入后立即落盘：跨端同步以 Python 侧为真源，不能停留在 0.5s 防抖窗口里。"""
    try:
        ctx = _get_ctx()
        config = ctx.get_config() if ctx else None
        if config is not None:
            config.flush()
    except Exception as e:
        _log(f'_flush_config failed: {e}', 'W')


def get_favorites_json():
    """返回收藏条目与 URL 列表（Kotlin 启动时据此回填本地展示缓存）。"""
    try:
        service = _get_favorites_service()
        if service is None:
            return _err('not inited')
        favorites = service.get_favorites()
        return _ok({
            'favorites': favorites,
            'urls': [f.get('url', '') for f in favorites if f.get('url')],
        })
    except Exception as e:
        _ab_logger.exception('get_favorites_json failed')
        return _err(str(e))


def set_favorite(url, present, name='', logo='', group='', tvg_id=''):
    """按 URL 幂等设置收藏状态，返回设置后的状态与收藏总数。"""
    try:
        service = _get_favorites_service()
        if service is None:
            return _err('not inited')
        url = str(url or '').strip()
        if not url:
            return _err('url 不能为空')
        flag = present if isinstance(present, bool) else \
            str(present).strip().lower() in ('1', 'true', 'yes', 'on')
        channel = {
            'url': url,
            'name': str(name or ''),
            'logo': str(logo or ''),
            'group': str(group or ''),
            'tvg_id': str(tvg_id or ''),
        }
        state = service.set_favorite(channel, flag)
        _flush_config()
        return _ok({'url': url, 'present': state, 'count': len(service.get_favorites())})
    except Exception as e:
        _ab_logger.exception('set_favorite failed')
        return _err(str(e))


def replace_favorite_urls(urls_json):
    """用 Android 本地收藏 URL 集合整体替换 Python 真源。

    首次升级时把 Kotlin SharedPreferences 里的收藏迁移过来；备份恢复走同一入口。
    能用当前频道表匹配到的 URL 会补齐名称/台标/分组，避免收藏列表出现空白名称。
    """
    try:
        import json as _json
        service = _get_favorites_service()
        if service is None:
            return _err('not inited')

        raw = urls_json
        if isinstance(raw, str):
            raw = _json.loads(raw or '[]')
        if not isinstance(raw, (list, tuple)):
            return _err('参数格式错误')

        channels_by_url = {}
        try:
            ctx = _get_ctx()
            for channel in (ctx.get_all_channels() or []) if ctx else []:
                if not isinstance(channel, dict):
                    continue
                channel_url = channel.get('url', '')
                if channel_url and channel_url not in channels_by_url:
                    channels_by_url[channel_url] = channel
        except Exception as e:
            _log(f'replace_favorite_urls: 频道表不可用，收藏只保留 URL: {e}', 'W')

        entries = []
        for item in raw:
            channel_url = str(item or '').strip()
            if not channel_url:
                continue
            channel = channels_by_url.get(channel_url) or {'url': channel_url}
            entries.append({
                'url': channel_url,
                'name': channel.get('name', ''),
                'logo': channel.get('logo', '') or channel.get('logo_url', ''),
                'group': channel.get('group', ''),
                'tvg_id': channel.get('tvg_id', ''),
            })

        count = service.replace_favorites(entries)
        _flush_config()
        return _ok({'count': count})
    except Exception as e:
        _ab_logger.exception('replace_favorite_urls failed')
        return _err(str(e))


# -------------------------------------------------------------------
# 局域网同步（Android）
#
# 复用 services/lan_sync：收藏与订阅源以 Python 为唯一真源，Kotlin 只做展示。
# 配对确认走「挂起 + 轮询」：对端发起配对时 Python 阻塞等待 Kotlin 调用
# resolve_sync_pairing()，既不引入额外回调通道，也不阻塞同步事件循环
# （SyncServer 会在执行器线程里调用确认函数）。
# -------------------------------------------------------------------

_sync_manager = None
_sync_manager_lock = _threading.Lock()
_sync_state_lock = _threading.Lock()
_sync_revision = 0
_sync_pair_requests = {}
_sync_pending_pair = None


def _sync_bool(value):
    if isinstance(value, bool):
        return value
    return str(value or '').strip().lower() in ('1', 'true', 'yes', 'on')


def _on_sync_applied():
    """远端改动已写回本地：立即落盘，并让 Kotlin 侧知道该重新拉取列表。"""
    global _sync_revision
    with _sync_state_lock:
        _sync_revision += 1
    _flush_config()


def _sync_pair_confirm(hello, sas):
    """对端发起配对：挂起等待 Kotlin 弹窗确认，最多 90 秒。"""
    request_id = secrets.token_hex(4)
    request = {
        'id': request_id,
        'name': str((hello or {}).get('name') or ''),
        'device_id': str((hello or {}).get('device_id') or ''),
        'sas': str(sas or ''),
        'approved': None,
        'event': _threading.Event(),
    }
    with _sync_state_lock:
        _sync_pair_requests[request_id] = request
    try:
        request['event'].wait(90)
        return bool(request['approved'])
    finally:
        with _sync_state_lock:
            _sync_pair_requests.pop(request_id, None)


def _get_sync_manager():
    """懒加载同步管理器；与收藏共用同一个 FavoritesService 与 ConfigManager。"""
    global _sync_manager
    ctx = _get_ctx()
    if ctx is None:
        return None
    with _sync_manager_lock:
        if _sync_manager is not None:
            return _sync_manager
        config = ctx.get_config()
        favorites = _get_favorites_service()
        if config is None or favorites is None:
            return None
        settings = config.load_sync_settings()
        from services.lan_sync.manager import SyncManager
        from utils.app_paths import get_config_dir, get_data_dir
        _sync_manager = SyncManager(
            favorites,
            config_dir=get_config_dir(),
            data_dir=get_data_dir(),
            port=int(settings.get('port') or 8787),
            device_name=str(settings.get('device_name') or ''),
            config_manager=config,
            pair_confirm=_sync_pair_confirm,
            on_sources_applied=_on_sync_applied,
        )
    return _sync_manager


def _sync_status_data(manager=None):
    ctx = _get_ctx()
    config = ctx.get_config() if ctx else None
    settings = config.load_sync_settings() if config else {
        'enabled': False, 'device_name': '', 'port': 8787}
    data = {
        'enabled': bool(settings.get('enabled')),
        'device_name': str(settings.get('device_name') or ''),
        'port': int(settings.get('port') or 8787),
        'running': False,
        'device_id': '',
        'peers': 0,
        'discovered': 0,
        'conflicts': 0,
        'syncing': False,
        'last_sync': '',
        'last_error': '',
        'sources_revision': _sync_revision,
        'pairing': _sync_pairing_snapshot(),
    }
    target = manager if manager is not None else _sync_manager
    if target is not None:
        status = target.status() or {}
        for key in ('running', 'device_id', 'peers', 'discovered', 'conflicts',
                    'syncing', 'last_sync', 'last_error'):
            if key in status:
                data[key] = status[key]
        data['port'] = int(status.get('port') or data['port'])
        data['device_name'] = status.get('device_name') or data['device_name']
        data['sources_revision'] = _sync_revision
    return data


def _sync_pairing_snapshot():
    with _sync_state_lock:
        state = _sync_pending_pair
    if not state:
        return {'active': False, 'done': False, 'ok': False,
                'host': '', 'port': 0, 'sas': '', 'name': '', 'error': ''}
    future = state.get('future')
    if not state.get('done') and future is not None and future.done():
        state['done'] = True
        try:
            peer = future.result()
            state['ok'] = True
            state['name'] = str((peer or {}).get('name') or '')
        except Exception as e:  # noqa: BLE001
            state['error'] = str(e) or e.__class__.__name__
    return {
        'active': not state.get('done'),
        'done': bool(state.get('done')),
        'ok': bool(state.get('ok')),
        'host': state.get('host', ''),
        'port': state.get('port', 0),
        'sas': state.get('sas', ''),
        'name': state.get('name', ''),
        'error': state.get('error', ''),
    }


def get_sync_settings_json():
    """读取同步开关、设备名与端口（config.ini [Sync] 段）。"""
    try:
        ctx = _get_ctx()
        config = ctx.get_config() if ctx else None
        if config is None:
            return _err('not inited')
        return _ok(config.load_sync_settings())
    except Exception as e:
        _ab_logger.exception('get_sync_settings_json failed')
        return _err(str(e))


def set_sync_settings(enabled='false', device_name='', port='8787'):
    """保存同步设置并按开关启停服务，返回最新状态。"""
    try:
        ctx = _get_ctx()
        config = ctx.get_config() if ctx else None
        if config is None:
            return _err('not inited')
        flag = _sync_bool(enabled)
        try:
            port_num = int(port or 8787)
        except (TypeError, ValueError):
            port_num = 8787
        if not (1024 <= port_num <= 65535):
            port_num = 8787
        name = str(device_name or '').strip()
        config.save_sync_settings(flag, name, port_num)
        _flush_config()

        manager = _get_sync_manager()
        if manager is None:
            return _err('not inited')
        if flag:
            if not manager.configure(True, port=port_num, device_name=name):
                return _err(manager.start_error or '启动同步服务失败')
        else:
            manager.stop()
        return _ok(_sync_status_data(manager))
    except Exception as e:
        _ab_logger.exception('set_sync_settings failed')
        return _err(str(e))


def start_lan_sync():
    """前台服务启动时调用：仅当用户在设置里开启过同步才真正起服务。"""
    try:
        ctx = _get_ctx()
        config = ctx.get_config() if ctx else None
        if config is None:
            return _err('not inited')
        settings = config.load_sync_settings()
        if not settings.get('enabled'):
            return _ok(_sync_status_data())
        manager = _get_sync_manager()
        if manager is None:
            return _err('not inited')
        ok = manager.configure(True, port=int(settings.get('port') or 8787),
                               device_name=str(settings.get('device_name') or ''))
        if not ok:
            return _err(manager.start_error or '启动同步服务失败')
        return _ok(_sync_status_data(manager))
    except Exception as e:
        _ab_logger.exception('start_lan_sync failed')
        return _err(str(e))


def stop_lan_sync():
    """前台服务销毁/用户关闭同步时调用。"""
    global _sync_manager
    try:
        manager = _sync_manager
        if manager is not None:
            manager.stop()
        return _ok(_sync_status_data(manager))
    except Exception as e:
        _ab_logger.exception('stop_lan_sync failed')
        return _err(str(e))


def get_sync_status_json():
    try:
        return _ok(_sync_status_data())
    except Exception as e:
        _ab_logger.exception('get_sync_status_json failed')
        return _err(str(e))


def get_sync_peers_json():
    manager = _sync_manager
    return _ok(manager.list_peers() if manager is not None else [])


def get_sync_discovered_json():
    manager = _sync_manager
    return _ok(manager.list_discovered() if manager is not None else [])


def get_sync_conflicts_json(limit='10'):
    """最近的合并冲突（哪一边胜出、旧值/新值），供界面展示。"""
    manager = _sync_manager
    if manager is None:
        return _ok([])
    try:
        count = int(limit or 10)
    except (TypeError, ValueError):
        count = 10
    from services.lan_sync.conflicts import format_conflict
    entries = manager.list_conflicts(max(1, count))
    return _ok([
        {
            'id': entry.get('id'),
            'summary': format_conflict(entry),
            'winner': entry.get('winner'),
            'created_at': entry.get('created_at'),
        }
        for entry in entries
    ])


def pair_sync_device(host, port='8787'):
    """向发现的设备发起配对；进度与验证码通过 get_sync_status_json 轮询。"""
    global _sync_pending_pair
    try:
        manager = _sync_manager
        if manager is None or not manager.is_running():
            return _err('请先开启并保存局域网同步')
        host = str(host or '').strip()
        if not host:
            return _err('host 不能为空')
        try:
            port_num = int(port or 8787)
        except (TypeError, ValueError):
            return _err('端口无效')

        state = {
            'host': host,
            'port': port_num,
            'sas': '',
            'future': None,
            'done': False,
            'ok': False,
            'name': '',
            'error': '',
        }

        def _on_waiting(_hello, sas):
            state['sas'] = str(sas or '')

        state['future'] = manager.pair_async(host, port_num, on_waiting=_on_waiting)
        with _sync_state_lock:
            _sync_pending_pair = state
        return _ok({'started': True, 'host': host, 'port': port_num})
    except Exception as e:
        _ab_logger.exception('pair_sync_device failed')
        return _err(str(e))


def unpair_sync_peer(device_id):
    manager = _sync_manager
    if manager is None:
        return _ok({'removed': False})
    return _ok({'removed': bool(manager.remove_peer(str(device_id or '')))})


def sync_now():
    manager = _sync_manager
    if manager is None or not manager.is_running():
        return _err('同步服务未开启')
    manager.request_sync()
    return _ok({'started': True})


def get_sync_pairing_request_json():
    """Kotlin 轮询：是否有对端发起的配对请求等待用户确认。"""
    with _sync_state_lock:
        request = next(iter(_sync_pair_requests.values()), None)
    if request is None:
        return _ok({'pending': False})
    return _ok({
        'pending': True,
        'id': request['id'],
        'name': request.get('name', ''),
        'device_id': request.get('device_id', ''),
        'sas': request.get('sas', ''),
    })


def resolve_sync_pairing(request_id, approved='false'):
    with _sync_state_lock:
        request = _sync_pair_requests.get(str(request_id or ''))
    if request is None:
        return _err('配对请求已过期')
    request['approved'] = _sync_bool(approved)
    request['event'].set()
    return _ok({'resolved': True})


def export_config():
    """导出所有可备份的配置为 JSON 字符串。

    包含：playlist_sources + epg_sources。
    用于备份/恢复功能：导出后写入外部存储，卸载重装后可恢复。

    返回 {config: {version, playlist_sources, epg_sources}}
    """
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        config = ctx.get_config()
        if config is None:
            return _err('no config')
        playlist_sources = config.load_playlist_sources() or []
        epg_sources = config.load_epg_sources() or []
        data = {
            'version': 1,
            'playlist_sources': playlist_sources,
            'epg_sources': epg_sources,
        }
        return _ok(data)
    except Exception as e:
        _ab_logger.exception('export_config failed')
        return _err(str(e))


def import_config(json_data):
    """从 JSON 恢复配置。

    恢复：playlist_sources + epg_sources，并触发 reload。
    用于备份/恢复功能：从外部存储读取 JSON 后恢复配置。

    Args:
        json_data: JSON 字符串或 dict，包含 playlist_sources 和/或 epg_sources
    """
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        config = ctx.get_config()
        if config is None:
            return _err('no config')
        data = _json.loads(json_data) if isinstance(json_data, str) else json_data

        # 恢复 playlist_sources
        if 'playlist_sources' in data and isinstance(data['playlist_sources'], list):
            config.save_playlist_sources(data['playlist_sources'])

        # 恢复 epg_sources
        if 'epg_sources' in data and isinstance(data['epg_sources'], list):
            config.save_epg_sources(data['epg_sources'])

        # 触发 reload 以加载频道和 EPG
        try:
            ctx.reload_sources()
            _log('import_config: reload_sources triggered')
        except Exception as e:
            _log(f'import_config: reload_sources failed: {e}', 'W')
        try:
            ctx.reload_epg()
            _log('import_config: reload_epg triggered')
        except Exception as e:
            _log(f'import_config: reload_epg failed: {e}', 'W')

        return _ok({'ok': True})
    except Exception as e:
        _ab_logger.exception('import_config failed')
        return _err(str(e))


def add_source(url, name=''):
    """添加订阅源。返回 {ok}"""
    try:
        _log(f'add_source: url={url}, name={name}')
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        config = ctx.get_config()
        if config is None:
            return _err('no config')
        sources = config.load_playlist_sources() or []
        sources.append({
            'url': str(url),
            'name': str(name or f'Source {len(sources) + 1}'),
            'enabled': True,
            'last_update': None,
        })
        config.save_playlist_sources(sources)
        _log(f'add_source: done, total sources={len(sources)}')
        return _ok({'ok': True, 'count': len(sources)})
    except Exception as e:
        _ab_logger.exception('add_source failed')
        return _err(str(e))


def delete_source(idx):
    """删除订阅源。返回 {ok}"""
    try:
        _log(f'delete_source: idx={idx}')
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        config = ctx.get_config()
        if config is None:
            return _err('no config')
        sources = config.load_playlist_sources() or []
        idx = int(idx)
        if idx < 0 or idx >= len(sources):
            return _err('idx out of range')
        sources.pop(idx)
        config.save_playlist_sources(sources)
        return _ok({'ok': True, 'count': len(sources)})
    except Exception as e:
        _ab_logger.exception('delete_source failed')
        return _err(str(e))


def update_source(idx, json_data):
    """更新订阅源字段（如 enabled / name / url）。"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        config = ctx.get_config()
        if config is None:
            return _err('no config')
        sources = config.load_playlist_sources() or []
        idx = int(idx)
        if idx < 0 or idx >= len(sources):
            return _err('idx out of range')
        data = _json.loads(json_data) if isinstance(json_data, str) else json_data
        sources[idx].update(data)
        config.save_playlist_sources(sources)
        return _ok({'ok': True})
    except Exception as e:
        _ab_logger.exception('update_source failed')
        return _err(str(e))


def reorder_playlist_sources(ids_json):
    """按给定 source_id（缺失时按 URL）顺序持久化订阅源排序。"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        config = ctx.get_config()
        if config is None:
            return _err('no config')
        keys = _json.loads(ids_json) if isinstance(ids_json, str) else (ids_json or [])
        keys = [str(k) for k in keys if k]
        sources = config.load_playlist_sources() or []
        by_id = {s.get('source_id'): s for s in sources if s.get('source_id')}
        by_url = {}
        for source in sources:
            by_url.setdefault(source.get('url', ''), source)
        ordered = []
        seen = set()
        for key in keys:
            source = by_id.get(key) or by_url.get(key)
            if source is None or id(source) in seen:
                continue
            ordered.append(source)
            seen.add(id(source))
        for source in sources:
            if id(source) not in seen:
                ordered.append(source)
        config.save_playlist_sources(ordered)
        # 订阅频道按新顺序重排，播放/展示优先级即时生效
        ctx.reorder_subscription_channels([s.get('url', '') for s in ordered])
        return _ok({'ok': True, 'count': len(ordered)})
    except Exception as e:
        _ab_logger.exception('reorder_playlist_sources failed')
        return _err(str(e))


def reload_sources(url=''):
    """触发订阅源重载（异步，立即返回 True/False）。url 空则加载所有已配置源。"""
    try:
        _log(f'reload_sources: url={url or "(all)"}')
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        result = ctx.reload_sources(url)
        _log(f'reload_sources: started={result}')
        return _ok({'started': bool(result)})
    except Exception as e:
        _ab_logger.exception('reload_sources failed')
        return _err(str(e))


def get_source_status_json():
    """返回订阅源加载状态 JSON"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        status = ctx.get_source_load_status() or {}
        return _ok(status)
    except Exception as e:
        _ab_logger.exception('get_source_status_json failed')
        return _err(str(e))


# -------------------------------------------------------------------
# EPG 订阅源管理
# -------------------------------------------------------------------

def get_epg_sources_json():
    """返回 EPG 订阅源列表 JSON"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        config = ctx.get_config()
        if config is None:
            return _err('no config')
        sources = config.load_epg_sources() or []
        return _ok(sources)
    except Exception as e:
        _ab_logger.exception('get_epg_sources_json failed')
        return _err(str(e))


def add_epg_source(url, name=''):
    """添加 EPG 订阅源并触发重载。返回 {ok}"""
    try:
        _log(f'add_epg_source: url={url}, name={name}')
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        config = ctx.get_config()
        if config is None:
            return _err('no config')
        sources = config.load_epg_sources() or []
        from core.subscription_manager import normalize_epg_url
        target = normalize_epg_url(url)
        if target and any(normalize_epg_url(s.get('url', '')) == target for s in sources):
            # 直链与代理前缀写法指向同一份 EPG，不再重复登记，避免各下载一次
            _log(f'add_epg_source: 地址归一化后已存在，跳过重复添加: {url}')
            return _ok({'ok': True, 'count': len(sources)})
        sources.append({
            'url': str(url),
            'name': str(name or f'EPG Source {len(sources) + 1}'),
            'last_update': None,
        })
        config.save_epg_sources(sources)
        # 异步重载 EPG（不阻塞）
        try:
            ctx.reload_epg()
        except Exception as e:
            _log(f'add_epg_source: reload_epg failed: {e}', 'W')
        return _ok({'ok': True, 'count': len(sources)})
    except Exception as e:
        _ab_logger.exception('add_epg_source failed')
        return _err(str(e))


def delete_epg_source(idx):
    """删除 EPG 订阅源。返回 {ok}"""
    try:
        _log(f'delete_epg_source: idx={idx}')
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        config = ctx.get_config()
        if config is None:
            return _err('no config')
        sources = config.load_epg_sources() or []
        idx = int(idx)
        if idx < 0 or idx >= len(sources):
            return _err('idx out of range')
        sources.pop(idx)
        config.save_epg_sources(sources)
        return _ok({'ok': True, 'count': len(sources)})
    except Exception as e:
        _ab_logger.exception('delete_epg_source failed')
        return _err(str(e))


def reload_epg():
    """异步重新加载 EPG 数据。返回 {started}"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        result = ctx.reload_epg()
        return _ok({'started': bool(result)})
    except Exception as e:
        _ab_logger.exception('reload_epg failed')
        return _err(str(e))


def get_epg_status_json():
    """返回 EPG 加载状态 JSON（has_epg_data / channel_count / program_count）"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        sm = ctx.get_epg_parser()
        if sm is None:
            return _ok({'has_epg_data': False, 'channel_count': 0, 'program_count': 0})
        return _ok({
            'has_epg_data': bool(sm.has_epg_data()),
            'channel_count': int(sm.get_epg_channel_count()),
            'program_count': int(sm.get_epg_program_count()),
        })
    except Exception as e:
        _ab_logger.exception('get_epg_status_json failed')
        return _err(str(e))


# -------------------------------------------------------------------
# EPG 节目单
# -------------------------------------------------------------------

def get_epg_json(channel_name='', tvg_id='', tvg_name='', comma_name=''):
    """获取指定频道的节目单 JSON。

    匹配优先级：tvg_id > tvg_name > comma_name > channel_name > EpgMatcher 分级匹配。
    除节目列表外还返回匹配元数据（EPG 源、epg 频道 id/display-name、命中层级），
    供播放页信息弹窗显示"这个频道匹配到了哪个 EPG 源的哪个频道"。
    返回 {programmes: [...], matched, epg_matched, epg_id, epg_name, match_tier,
          epg_source_name, epg_source_url} 或 {error}
    """
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        sm = ctx.get_epg_parser()
        if sm is None:
            return _ok({'programmes': [], 'matched': False, 'epg_matched': False,
                        'epg_id': '', 'epg_name': '', 'match_tier': '未匹配',
                        'epg_source_name': '', 'epg_source_url': ''})
        meta = {}
        if hasattr(sm, 'get_channel_epg_detail'):
            programmes, meta = sm.get_channel_epg_detail(
                channel_name=channel_name,
                tvg_id=tvg_id or None,
                tvg_name=tvg_name or None,
                comma_name=comma_name or None,
            )
        else:
            programmes = sm.get_channel_epg(
                channel_name=channel_name,
                tvg_id=tvg_id or None,
                tvg_name=tvg_name or None,
                comma_name=comma_name or None,
            )
        # 填充 Unix 时间戳字段（Kotlin 端用此判断当前节目，与 server/routes.py handle_epg 逻辑一致）
        for p in (programmes or []):
            if 'start_ts' not in p:
                try:
                    from datetime import datetime, timezone, timedelta
                    import re as _re
                    start_str = p.get('start', '')
                    stop_str = p.get('stop', p.get('end', ''))
                    def _parse_xmltv_time(s):
                        if not s:
                            return None
                        s = s.strip()
                        try:
                            return datetime.fromisoformat(s)
                        except (ValueError, TypeError):
                            pass
                        m = _re.match(r'^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})\s*([+-]\d{4})?$', s)
                        if m:
                            y, mo, d, h, mi, se = (int(m.group(i)) for i in range(1, 7))
                            tz_s = m.group(7)
                            if tz_s:
                                sign = 1 if tz_s[0] == '+' else -1
                                tz = timezone(sign * timedelta(hours=int(tz_s[1:3]), minutes=int(tz_s[3:5])))
                            else:
                                tz = None
                            try:
                                return datetime(y, mo, d, h, mi, se, tzinfo=tz)
                            except ValueError:
                                return None
                        return None
                    if start_str:
                        dt = _parse_xmltv_time(start_str)
                        if dt:
                            p['start_ts'] = int(dt.timestamp())
                    if stop_str:
                        dt = _parse_xmltv_time(stop_str)
                        if dt:
                            p['stop_ts'] = int(dt.timestamp())
                except Exception as e:
                    _log(f'get_epg_json: parse stop_ts failed: {e}', 'D')
        return _ok({
            'programmes': programmes or [],
            'matched': bool(programmes),
            'epg_matched': bool(meta.get('matched')),
            'epg_id': meta.get('epg_id', '') or '',
            'epg_name': meta.get('epg_name', '') or '',
            'match_tier': meta.get('tier', '未匹配') or '未匹配',
            'epg_source_name': meta.get('source_name', '') or '',
            'epg_source_url': meta.get('source_url', '') or '',
        })
    except Exception as e:
        _ab_logger.exception('get_epg_json failed')
        return _err(str(e))


def get_epg_channels_json():
    """返回所有有 EPG 数据的频道 ID 列表（用于搜索界面）。"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        sm = ctx.get_epg_parser()
        if sm is None:
            return _ok({'channels': []})
        data = sm.get_epg_data_copy() or {}
        return _ok({'channels': list(data.keys())})
    except Exception as e:
        _ab_logger.exception('get_epg_channels_json failed')
        return _err(str(e))


# -------------------------------------------------------------------
# 扫描（URL 范围扫描）
# -------------------------------------------------------------------

def start_scan(base_url, timeout=10, threads=4, engine='probe', retry=False, append=False):
    """启动 URL 范围扫描（异步）。base_url 支持 [1-255] 范围表达式。
    命名变量同步：[1-255:n] 定义变量 n，{n} 引用（两处 n 同步变化）。

    Args:
        engine: 扫描引擎 ('probe' 默认，离屏探针；'requests'/'fast' 弱检查；
                'ffprobe'/'mpv' 保留给桌面同构路径)。
        retry: 是否启用智能重试（失败 URL 用 2x 超时重试）
        append: 是否追加模式（不清空已有扫描结果，不覆盖已有频道）
    返回 {started} 或 {error}
    """
    try:
        _log(f'start_scan: base_url={base_url}, timeout={timeout}, '
             f'threads={threads}, engine={engine}, retry={retry}, append={append}')
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        scanner = ctx.get_standalone_scanner()
        if scanner is None:
            return _err('no scanner')
        result = scanner.start_range_scan(
            base_url=str(base_url),
            timeout=int(timeout),
            threads=int(threads),
            engine=str(engine) if engine else 'probe',
            retry=bool(retry),
            append=bool(append),
        )
        _log(f'start_scan: started={result}')
        return _ok({'started': bool(result)})
    except Exception as e:
        _ab_logger.exception('start_scan failed')
        return _err(str(e))


def stop_scan():
    """请求停止扫描（异步）。返回 {ok}"""
    try:
        _log('stop_scan requested')
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        scanner = ctx.get_standalone_scanner()
        if scanner is None:
            return _err('no scanner')
        scanner.stop_scan()
        return _ok({'ok': True})
    except Exception as e:
        _ab_logger.exception('stop_scan failed')
        return _err(str(e))


def get_scan_status_json():
    """返回扫描状态 JSON：running / total / valid / invalid / scanned / message / mode"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        scanner = ctx.get_standalone_scanner()
        if scanner is None:
            return _err('no scanner')
        status = scanner.get_status() or {}
        return _ok(status)
    except Exception as e:
        _ab_logger.exception('get_scan_status_json failed')
        return _err(str(e))


def get_scan_results_json():
    """返回 URL 范围扫描结果列表 JSON。"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        scanner = ctx.get_standalone_scanner()
        if scanner is None:
            return _err('no scanner')
        results = scanner.get_results() or []
        return _ok(results)
    except Exception as e:
        _ab_logger.exception('get_scan_results_json failed')
        return _err(str(e))


def get_dv_profile(url):
    """返回扫描阶段为该地址登记的杜比视界 profile；没有登记返回 0。

    Android 的播放器是 Kotlin 侧的 libmpv，读不到杜比 profile，也没有 ffprobe；
    扫描阶段若由 Python 验证器读出 profile 会登记在 utils.hdr_detect 里，
    这里给 Kotlin 一个稳定入口，拿不到时返回 0 由播放侧按未知处理。
    """
    try:
        if not url:
            return 0
        from utils.hdr_detect import get_dv_profile as _get_profile
        profile = _get_profile(url)
        return int(profile) if profile is not None else 0
    except Exception as e:
        _ab_logger.debug(f'get_dv_profile failed: {e}')
        return 0


def start_validate(timeout=10, threads=4, engine='auto'):
    """开始验证所有频道的 URL 可达性（异步）。

    与 PC 端 scanner_service.validate_channels 和
    routes.handle_scan_validate 对齐。
    engine: 'auto'（默认，libmpv 可用时真实拉流）/ 'mpv' / 'fast'
    更新频道的 valid/validity/status 字段并持久化。
    """
    try:
        _log(f'start_validate: timeout={timeout}, threads={threads}, engine={engine}')
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        scanner = ctx.get_standalone_scanner()
        if scanner is None:
            return _err('no scanner')
        result = scanner.start_validate(
            timeout=int(timeout),
            threads=int(threads),
            engine=str(engine or 'auto'),
        )
        _log(f'start_validate: started={result}')
        return _ok({'started': bool(result)})
    except Exception as e:
        _ab_logger.exception('start_validate failed')
        return _err(str(e))


# -------------------------------------------------------------------
# 频道映射
# -------------------------------------------------------------------

def get_mappings_json():
    """返回所有频道映射条目 JSON。"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        from models.channel_mappings import mapping_manager
        entries = mapping_manager.get_mapping_entries() or []
        return _ok(entries)
    except Exception as e:
        _ab_logger.exception('get_mappings_json failed')
        return _err(str(e))


def add_mapping(raw_name, standard_name, logo_url='', group_name=''):
    """添加用户映射。返回 {ok}"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        from models.channel_mappings import mapping_manager
        mapping_manager.add_user_mapping(
            raw_name=str(raw_name),
            standard_name=str(standard_name),
            logo_url=str(logo_url) or None,
            group_name=str(group_name) or None,
        )
        return _ok({'ok': True})
    except Exception as e:
        _ab_logger.exception('add_mapping failed')
        return _err(str(e))


def delete_mapping(standard_name, raw_name=''):
    """删除映射。
    - 只传 standard_name：删除该 standard_name 下所有 raw_name
    - 同时传 standard_name 和 raw_name：删除单条
    """
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        from models.channel_mappings import mapping_manager
        if raw_name:
            mapping_manager.remove_user_mapping_entry(
                standard_name=str(standard_name),
                raw_name=str(raw_name),
            )
        else:
            mapping_manager.remove_user_mapping(standard_name=str(standard_name))
        return _ok({'ok': True})
    except Exception as e:
        _ab_logger.exception('delete_mapping failed')
        return _err(str(e))


def refresh_mappings():
    """刷新远程映射缓存（同步阻塞，Kotlin 端必须在 IO 调用）。返回 {ok}"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        from models.channel_mappings import mapping_manager
        mapping_manager.refresh_cache()
        return _ok({'ok': True})
    except Exception as e:
        _ab_logger.exception('refresh_mappings failed')
        return _err(str(e))


def get_github_proxy_json():
    """读取 GitHub 加速代理配置。返回 {enabled, proxy, proxies}"""
    try:
        from utils import github_proxy
        return _ok(github_proxy.load_settings())
    except Exception as e:
        _ab_logger.exception('get_github_proxy_json failed')
        return _err(str(e))


def set_github_proxy(enabled='true', proxy='gh-proxy.com'):
    """保存 GitHub 加速代理配置（配置写入 config.ini，重启后保留）。返回最新配置"""
    try:
        from utils import github_proxy
        is_enabled = str(enabled).strip().lower() in ('1', 'true', 'yes', 'on', 'y')
        return _ok(github_proxy.save_settings(is_enabled, proxy))
    except Exception as e:
        _ab_logger.exception('set_github_proxy failed')
        return _err(str(e))


# -------------------------------------------------------------------
# 台标来源（与 PC 共用 services.logo_resolver 与同一份 config.ini）
# -------------------------------------------------------------------

def get_logo_settings_json():
    """读取台标来源顺序、规则模板和解析缓存统计。"""
    try:
        from services.logo_resolver import get_logo_resolver, SOURCE_LABELS, SOURCE_ORDER
        resolver = get_logo_resolver()
        settings = resolver.get_settings()
        sources = [{'key': key, 'label': SOURCE_LABELS.get(key, key)}
                   for key in SOURCE_ORDER]
        return _ok({
            'order': settings['order'],
            'rule_template': settings['rule_template'],
            'sources': sources,
            'stats': resolver.cache_stats(),
        })
    except Exception as e:
        _ab_logger.exception('get_logo_settings_json failed')
        return _err(str(e))


def set_logo_settings(order_json='[]', rule_template=''):
    """保存台标来源顺序与规则模板（写入 config.ini，PC/安卓共用）。"""
    try:
        import json as _json
        from services.logo_resolver import get_logo_resolver
        try:
            order = _json.loads(order_json) if isinstance(order_json, str) else list(order_json)
        except (TypeError, ValueError):
            return _err('来源顺序格式错误')
        if not isinstance(order, list) or not order:
            return _err('请至少选择一个台标来源')
        template = str(rule_template or '').strip()
        if 'rule' in order and '[name]' not in template:
            return _err('规则地址需要包含 [name] 占位符')
        resolver = get_logo_resolver()
        resolver.save_settings(order, template)
        settings = resolver.get_settings()
        return _ok({'order': settings['order'], 'rule_template': settings['rule_template']})
    except Exception as e:
        _ab_logger.exception('set_logo_settings failed')
        return _err(str(e))


def report_logo_failures(urls_json='[]'):
    """安卓图片加载失败回传：记录失败并返回受影响频道的新台标地址。

    返回 {updates: [{index, logo}]}，index 与 get_channels_json 的 _index 一致。
    """
    try:
        import json as _json
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        try:
            urls = _json.loads(urls_json) if isinstance(urls_json, str) else list(urls_json or [])
        except (TypeError, ValueError):
            return _err('失败地址格式错误')
        urls = [str(u).strip() for u in urls if str(u).strip()]
        if not urls:
            return _ok({'updates': []})

        from services.logo_resolver import get_logo_resolver
        resolver = get_logo_resolver()
        removed_keys = resolver.invalidate_urls(urls)
        updates = []
        if removed_keys:
            for index, channel in enumerate(ctx.get_all_channels() or []):
                if resolver.channel_key(channel) in removed_keys:
                    updates.append({'index': index, 'logo': resolver.resolve(channel) or ''})
            _log(f'report_logo_failures: {len(urls)} 个地址失败, {len(updates)} 个频道换源', 'D')
        return _ok({'updates': updates})
    except Exception as e:
        _ab_logger.exception('report_logo_failures failed')
        return _err(str(e))


# -------------------------------------------------------------------
# 字幕
# -------------------------------------------------------------------

def search_subtitles(query='', imdb_id='', language='all', file_path=''):
    """字幕搜索。返回 {subtitles: [...], last_error: str}"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        from services.subtitle_download_service import SubtitleDownloadService
        svc = SubtitleDownloadService()
        results = svc.search(
            query=str(query),
            imdb_id=str(imdb_id),
            language=str(language or 'all'),
            file_path=str(file_path),
        )
        return _ok({
            'subtitles': results or [],
            'last_error': getattr(svc, 'last_error', '') or '',
        })
    except Exception as e:
        _ab_logger.exception('search_subtitles failed')
        return _err(str(e))


def download_subtitle(download_link, dest_dir, file_name='', language=''):
    """下载字幕到指定目录。返回 {path} 或 {error}"""
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        from services.subtitle_download_service import SubtitleDownloadService
        svc = SubtitleDownloadService()
        result_path = svc.download(
            download_link=str(download_link),
            dest_dir=str(dest_dir),
            file_name=str(file_name),
            language=str(language),
        )
        if result_path:
            return _ok({'path': result_path})
        return _err(getattr(svc, 'last_error', '下载失败') or '下载失败')
    except Exception as e:
        _ab_logger.exception('download_subtitle failed')
        return _err(str(e))


# -------------------------------------------------------------------
# 缓存清理
# -------------------------------------------------------------------

def clear_cache(cache_type='all'):
    """清空指定类型缓存。
    cache_type: 'all' / 'logo' / 'epg' / 'thumbnails' / 'subtitle'
    返回 {ok, deleted_count}
    """
    try:
        ctx = _get_ctx()
        if ctx is None:
            return _err('not inited')
        import os
        import shutil
        from utils.app_paths import get_cache_dir
        cache_dir = get_cache_dir()
        deleted = 0

        cache_dirs = {
            'logo': ['logo_cache', 'logos'],
            'thumbnails': ['thumbnails', 'thumb_cache'],
            'subtitle': ['subtitles', 'subtitle_cache'],
        }
        if cache_type == 'all':
            target_dirs = []
            for dirs in cache_dirs.values():
                target_dirs.extend(dirs)
        else:
            target_dirs = cache_dirs.get(cache_type, [])

        for d in target_dirs:
            full = os.path.join(cache_dir, d)
            if os.path.isdir(full):
                try:
                    shutil.rmtree(full)
                    deleted += 1
                except Exception as e:
                    _log(f'clear_cache: rmtree {full} failed: {e}', 'W')

        # EPG 缓存正文是 <cache>/cache/epg_cache.json（跟着配置的 cache_dir 走），
        # 不是 <cache>/epg_cache 目录，交给 SubscriptionManager 按真实路径删
        if cache_type in ('epg', 'all'):
            try:
                from core.subscription_manager import SubscriptionManager
                deleted += SubscriptionManager().clear_epg_cache_files()
            except Exception as e:
                _log(f'clear_cache: clear epg cache files failed: {e}', 'W')

        # 台标缓存同时清掉解析结果和失败地址记录，否则会继续跳过坏地址
        if cache_type in ('logo', 'all'):
            try:
                from services.logo_resolver import get_logo_resolver
                get_logo_resolver().clear_cache()
            except Exception as e:
                _log(f'clear_cache: clear logo resolver failed: {e}', 'W')

        return _ok({'ok': True, 'deleted_count': deleted})
    except Exception as e:
        _ab_logger.exception('clear_cache failed')
        return _err(str(e))


def get_thumbnail_paths(urls_json='[]'):
    """批量获取频道缩略图文件路径。
    urls_json: JSON 数组，包含频道 URL 列表
    返回 {ok: true, paths: {url: file_path, ...}}
    """
    try:
        import os
        import json
        import hashlib
        from utils.app_paths import get_cache_dir

        thumb_dir = os.path.join(get_cache_dir(), 'thumbnails')
        thumb_cache_dir = os.path.join(get_cache_dir(), 'thumb_cache')

        urls = json.loads(urls_json) if isinstance(urls_json, str) else urls_json
        paths = {}
        for url in urls:
            if not url:
                continue
            url_hash = hashlib.md5(url.encode('utf-8')).hexdigest()
            # 检查两个可能的缩略图目录
            for d in [thumb_dir, thumb_cache_dir]:
                p = os.path.join(d, f'{url_hash}.png')
                if os.path.exists(p):
                    paths[url] = p
                    break
        return _ok({'paths': paths})
    except Exception as e:
        _ab_logger.exception('get_thumbnail_paths failed')
        return _err(str(e))


def capture_thumbnail(url, file_path):
    """保存指定文件路径的截图作为频道缩略图（由 Kotlin 调用 mpv screenshotToFile 后调用）。
    将截图文件复制到缩略图缓存目录。
    """
    try:
        import os
        import shutil
        import hashlib

        if not url or not os.path.exists(file_path):
            return _err('invalid url or file not found')

        from utils.app_paths import get_cache_dir
        thumb_dir = os.path.join(get_cache_dir(), 'thumbnails')
        os.makedirs(thumb_dir, exist_ok=True)

        url_hash = hashlib.md5(url.encode('utf-8')).hexdigest()
        dest = os.path.join(thumb_dir, f'{url_hash}.png')
        shutil.copy2(file_path, dest)
        return _ok({'path': dest})
    except Exception as e:
        _ab_logger.exception('capture_thumbnail failed')
        return _err(str(e))


def generate_thumbnail_bg(url):
    """后台生成频道缩略图（使用独立 libmpv handle，不影响前台播放器）。

    通过 ctypes 加载 libmpv.so，创建一个独立的 mpv 实例：
    - vo=null（不需要显示 surface，Android 上无需窗口）
    - ao=null（不需要音频输出）
    - 截取解码后的视频帧保存为 PNG

    Returns:
        {ok: true, path: thumbnail_path} 或 {ok: false, error: msg}
    """
    try:
        import os
        import hashlib
        import time

        _log(f'generate_thumbnail_bg: url={url}')

        if not url:
            return _err('empty url')

        # 缩略图保存路径
        from utils.app_paths import get_cache_dir
        thumb_dir = os.path.join(get_cache_dir(), 'thumbnails')
        os.makedirs(thumb_dir, exist_ok=True)
        url_hash = hashlib.md5(url.encode('utf-8')).hexdigest()
        thumb_path = os.path.join(thumb_dir, f'{url_hash}.png')

        # 已存在则跳过
        if os.path.exists(thumb_path) and os.path.getsize(thumb_path) > 0:
            _log(f'generate_thumbnail_bg: already exists for {url}')
            return _ok({'path': thumb_path, 'cached': True})

        # 尝试加载 libmpv
        # 如果 IPTV_NATIVE_LIB_DIR 未设置，尝试通过 jnius 获取
        if not os.environ.get('IPTV_NATIVE_LIB_DIR'):
            try:
                from jnius import autoclass  # type: ignore
                Python = autoclass('com.chaquo.python.Python')
                app = Python.getPlatform().getApplication()
                app_info = app.getApplicationInfo()
                native_lib_dir = str(app_info.nativeLibraryDir)
                os.environ['IPTV_NATIVE_LIB_DIR'] = native_lib_dir
                _log(f'generate_thumbnail_bg: set IPTV_NATIVE_LIB_DIR={native_lib_dir} via jnius')
            except Exception as e:
                _log(f'generate_thumbnail_bg: jnius get nativeLibraryDir failed: {e}')

        # 强制重置 mpv_common 的加载状态（之前可能因找不到 libmpv 而标记为已加载）
        try:
            import services.mpv_common as _mpv_common
            if not _mpv_common.MPV_AVAILABLE and _mpv_common._mpv_loaded:
                _mpv_common._mpv_loaded = False
                _log('generate_thumbnail_bg: reset mpv_common._mpv_loaded for retry')
        except Exception as e:
            _log(f'generate_thumbnail_bg: reset mpv_common failed: {e}', 'D')

        try:
            from services.mpv_common import (
                create_mpv_handle,
                initialize_mpv,
                destroy_mpv,
                set_option_string as _mpv_set_option_string,
                send_command as _mpv_send_command,
                wait_for_specific_event,
                _is_mpv_available,
                MPV_EVENT_FILE_LOADED,
                MPV_EVENT_END_FILE,
            )
        except Exception as e:
            _log(f'generate_thumbnail_bg: cannot import mpv_common: {e}')
            return _err(f'mpv not available: {e}')

        if not _is_mpv_available():
            _log('generate_thumbnail_bg: libmpv not available')
            return _err('libmpv not available')

        handle = None
        try:
            handle = create_mpv_handle()
            if not handle:
                return _err('failed to create mpv handle')

            # 配置：无显示、无音频、无窗口
            _mpv_set_option_string(handle, 'vo', 'null')
            _mpv_set_option_string(handle, 'ao', 'null')
            _mpv_set_option_string(handle, 'osc', 'no')
            _mpv_set_option_string(handle, 'osd-bar', 'no')
            _mpv_set_option_string(handle, 'idle', 'yes')
            _mpv_set_option_string(handle, 'ytdl', 'no')
            _mpv_set_option_string(handle, 'keep-open', 'yes')
            _mpv_set_option_string(handle, 'log-level', 'error')
            _mpv_set_option_string(handle, 'config', 'no')
            _mpv_set_option_string(handle, 'force-window', 'no')

            # RTSP 传输方式
            u = url.lower()
            if u.startswith('rtsp://'):
                _mpv_set_option_string(handle, 'rtsp-transport', 'tcp')
            elif '/rtp/' in u or u.endswith('.ts') or u.startswith('udp://'):
                _mpv_set_option_string(handle, 'demuxer-lavf-format', 'mpegts')

            # HTTP headers
            try:
                from services.ffprobe_validator_service import FfprobeStreamValidator
                headers = FfprobeStreamValidator.get_headers()
                if headers:
                    import json
                    headers_json = json.dumps(headers).encode('utf-8')
                    _mpv_set_option_string(handle, 'http-header-fields', headers_json)
            except Exception as e:
                _log(f'generate_thumbnail_bg: set http-header-fields failed: {e}', 'D')

            if not initialize_mpv(handle):
                destroy_mpv(handle)
                handle = None
                return _err('failed to initialize mpv')

            # 加载 URL
            _mpv_send_command(handle, ['loadfile', url])

            # 等待文件加载或结束（最多 10 秒）
            event_id, _, _ = wait_for_specific_event(handle, 10, {MPV_EVENT_FILE_LOADED, MPV_EVENT_END_FILE})

            if event_id == MPV_EVENT_FILE_LOADED:
                # 等待解码器产出帧
                time.sleep(1.0)

                # 截图
                _mpv_send_command(handle, ['screenshot-to-file', thumb_path, 'video'])
                time.sleep(0.5)

                if os.path.exists(thumb_path) and os.path.getsize(thumb_path) > 0:
                    _log(f'generate_thumbnail_bg: success for {url}')
                    return _ok({'path': thumb_path})
                else:
                    _log(f'generate_thumbnail_bg: screenshot file not created for {url}')
                    return _err('screenshot not created')
            else:
                _log(f'generate_thumbnail_bg: file not loaded for {url} (event={event_id})')
                return _err('file load timeout or failed')
        finally:
            if handle:
                try:
                    destroy_mpv(handle)
                except Exception as e:
                    _log(f'generate_thumbnail_bg: destroy_mpv failed: {e}', 'W')
    except Exception as e:
        _log(f'generate_thumbnail_bg: error: {e}')
        _ab_logger.exception('generate_thumbnail_bg failed')
        return _err(str(e))

# -----------------------------------------------------------------
# 局域网管理服务器（TV 端遥控器输入不便，手机浏览器扫码管理）
# -----------------------------------------------------------------

_admin_server_thread = None
_admin_server_url = ''
_admin_server_port = 0
_admin_server_running = False
_admin_server_error = ''
_admin_loop = None
# 保存 _run() 协程的 task 引用，用于优雅取消（task.cancel() 触发 CancelledError，
# 让 _run() 的 finally 块执行 runner.cleanup() 释放 socket；
# 而 loop.stop() 会跳过 finally 导致 socket 泄漏 → 下次 bind 失败）
_admin_server_task = None
_admin_server_lock = _threading.Lock()


def set_admin_token(token=''):
    """设置局域网管理服务器的认证 token。

    传入空字符串则清除自定义 token，下次启动时自动生成 6 位数字认证码。
    传入非空字符串则使用该字符串作为 token（必须是 6 位数字）。
    注意：仅在服务器未运行时生效。
    """
    global _admin_auth_token
    token = token.strip()
    # 认证码统一为 6 位纯数字；留空表示清除自定义值，启动时自动生成
    if token and not (len(token) == 6 and token.isascii() and token.isdigit()):
        return _err('访问令牌必须是 6 位数字')
    with _admin_server_lock:
        if _admin_server_running:
            return _err('服务器运行中，请先停止后再修改令牌')
        _admin_auth_token = token
    if _admin_auth_token:
        _log('Admin server token set to custom')
    else:
        _log('Admin server token cleared, will auto-generate on start')
    return _ok({'ok': True, 'token': _admin_auth_token})


def start_admin_server(port=8080):
    """在后台线程启动 HTTP 管理服务器，返回局域网 URL。

    复用 create_app() + _register_admin_routes_fallback()，暴露 /api/ 和 /admin/ 路由。
    其他设备通过浏览器访问 http://<设备IP>:<port>/admin/ 即可管理。
    """
    global _admin_server_thread, _admin_server_url, _admin_server_port
    global _admin_server_running, _admin_loop, _admin_server_error, _admin_server_task
    global _admin_auth_token

    if _admin_server_running:
        return _ok({'url': _admin_server_url, 'port': _admin_server_port,
                    'already_running': True, 'running': True, 'token': _admin_auth_token})

    # 如果旧 server 线程还在运行（_admin_server_running=False 但线程活着），
    # 说明上一次启动的 import 还在进行中（Chaquopy 首次 import 慢）。
    # 不要停止它，直接返回"正在启动中"，让 Kotlin 端继续轮询。
    # 这样避免用户重复点击导致重启 import（浪费之前的进度）。
    if _admin_server_thread is not None and _admin_server_thread.is_alive():
        _log('Admin server thread still running (importing), returning starting status')
        return _ok({'url': _admin_server_url, 'port': _admin_server_port, 'running': False, 'token': _admin_auth_token})

    # 如果旧线程已结束但有错误（_admin_server_error 非空），需要先清理
    # （旧线程已死，不需要 cancel/join，直接重置状态）
    if _admin_server_thread is not None and not _admin_server_thread.is_alive():
        _log(f'Previous admin server thread ended with error: {_admin_server_error}')
        _admin_server_running = False
        _admin_loop = None
        _admin_server_task = None
        _admin_server_error = ''

    # 重置错误状态
    _admin_server_error = ''

    try:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        local_ip = s.getsockname()[0]
        s.close()
        _admin_server_url = f'http://{local_ip}:{port}'
        _admin_server_port = port
    except Exception as e:
        return _err(f'获取局域网 IP 失败: {e}')

    # 生成认证码（首次启动时生成，之后复用）
    # 6 位纯数字认证码（000000-999999），便于在浏览器上手动输入
    if not _admin_auth_token:
        _admin_auth_token = f'{secrets.randbelow(1_000_000):06d}'
        _log('Admin server auth token generated (6-digit PIN)')

    def _run_server():
        global _admin_server_running, _admin_loop, _admin_server_error, _admin_server_task
        try:
            import asyncio
            import time
            from server.routes import create_app
            from server.app import get_server
            from aiohttp import web

            # 同步 admin token 到 server.routes，避免双重认证冲突
            import server.routes as _srv_routes
            _srv_routes._AUTH_TOKEN = _admin_auth_token

            app = create_app()

            # 移除 server.routes 的 auth_middleware，由 _auth_middleware 统一处理
            from aiohttp.frozenlist import FrozenList
            app._middlewares = FrozenList(
                [m for m in app.middlewares if m.__name__ != 'auth_middleware']
            )

            # 注册认证中间件：所有 /api/ 路由需要携带有效 token
            # 静态文件路由（/admin/ /）免认证，页面加载后由前端 JS 在 API 请求中携带 token

            @web.middleware
            async def _auth_middleware(request, handler):
                path = request.path
                # 健康检查端点不需要认证
                if path == '/api/status':
                    return await handler(request)
                # 静态文件路由（/admin/ /）免认证，让页面可以加载
                # 前端 JS 从 URL ?token=xxx 提取令牌后在 API 请求中携带
                if path == '/' or path.startswith('/admin'):
                    return await handler(request)
                # 从 Header 或 query 参数获取 token
                token = request.headers.get('X-Auth-Token', '') or request.query.get('token', '')
                if not secrets.compare_digest(token, _admin_auth_token):
                    return web.json_response(
                        {'error': 'Unauthorized', 'message': '请通过应用端获取访问令牌'},
                        status=401
                    )
                return await handler(request)
            app.middlewares.insert(0, _auth_middleware)

            admin_dir = _find_admin_dir()
            if admin_dir:
                _register_admin_routes_fallback(app, admin_dir)
                _log(f'Admin server admin routes from: {admin_dir}')
            else:
                _log('Admin server: admin dir not found', 'W')

            # 注册虚拟遥控器路由
            _ALLOWED_REMOTE_CMDS = frozenset({
                'up', 'down', 'left', 'right', 'ok', 'back', 'menu',
                'play', 'pause', 'play_pause', 'stop', 'mute',
                'vol_up', 'vol_down', 'seek_forward', 'seek_backward',
                'osd', 'prev_channel', 'next_channel',
            })

            async def _handle_remote(request):
                cmd = request.match_info.get('cmd', '')
                if not cmd:
                    return web.json_response({'success': False, 'error': 'missing cmd'})
                if cmd not in _ALLOWED_REMOTE_CMDS:
                    return web.json_response({'success': False, 'error': 'invalid cmd'}, status=400)
                push_remote_command(cmd)
                return web.json_response({'success': True, 'cmd': cmd})

            app.router.add_post('/api/remote/{cmd}', _handle_remote)
            _log('Admin server remote control routes registered')

            # 注册播放状态查询路由（供 admin 遥控器页面轮询显示当前播放信息）
            async def _handle_player_status(request):
                return web.json_response({'success': True, 'status': get_player_status()})

            app.router.add_get('/api/player/status', _handle_player_status)
            _log('Admin server player status route registered')

            # 注册 logcat 日志查看路由（供 admin 日志页面查看 Kotlin/Android 端日志）
            async def _handle_logcat_view(request):
                import subprocess
                try:
                    lines = max(1, min(int(request.query.get('lines', 200)), 2000))
                except (ValueError, TypeError):
                    lines = 200
                try:
                    # 获取当前应用 PID
                    pid_result = subprocess.run(
                        ['sh', '-c', 'pidof com.iptv.scanner.editor.pro || echo 0'],
                        capture_output=True, text=True, timeout=2
                    )
                    pid = pid_result.stdout.strip().split()[0] if pid_result.stdout.strip() else '0'
                    result = subprocess.run(
                        ['logcat', '-d', '--pid=' + pid],
                        capture_output=True, text=True, timeout=5
                    )
                    all_lines = result.stdout.splitlines() if result.stdout else []
                    # 过滤掉 chatty 和无用日志
                    filtered = [line for line in all_lines if 'chatty' not in line]
                    tail = filtered[-lines:] if len(filtered) > lines else filtered
                    return web.json_response({
                        'success': True,
                        'data': {
                            'lines': tail,
                            'total_lines': len(filtered),
                            'pid': pid,
                            'truncated': len(filtered) > lines
                        }
                    })
                except Exception as e:
                    return web.json_response({'success': False, 'error': str(e)})

            app.router.add_get('/api/logcat/view', _handle_logcat_view)
            _log('Admin server logcat view route registered')

            # 注册音量控制路由（供 admin 遥控器页面通过 HTTP 控制音量）
            async def _handle_set_volume(request):
                data = await request.json()
                vol = max(0, min(int(data.get('volume', 100)), 100))
                push_remote_command(f'set_volume:{vol}')
                return web.json_response({'success': True, 'volume': vol})

            app.router.add_post('/api/player/volume', _handle_set_volume)

            async def _handle_set_mute(request):
                data = await request.json()
                muted = bool(data.get('muted', False))
                push_remote_command('set_mute:true' if muted else 'set_mute:false')
                return web.json_response({'success': True, 'muted': muted})

            app.router.add_post('/api/player/mute', _handle_set_mute)
            _log('Admin server volume/mute control routes registered')

            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            _admin_loop = loop

            async def _run():
                global _admin_server_running, _admin_server_url, _admin_server_port
                runner = web.AppRunner(app)
                await runner.setup()
                # 端口自动选择：从 port 开始尝试，被占用则递增，最多尝试 10 个端口
                # 不会强行停止占用端口的其他服务，而是自动寻找可用端口
                actual_port = port
                site = None
                for attempt in range(10):
                    try_port = port + attempt
                    try:
                        site = web.TCPSite(runner, '0.0.0.0', try_port)
                        await site.start()
                        actual_port = try_port
                        break
                    except OSError as e:
                        if 'address already in use' in str(e).lower():
                            _log(f'Port {try_port} in use, trying {try_port + 1}...')
                            continue
                        raise
                if site is None:
                    raise OSError(f'No available port in range {port}-{port + 9}')
                # 更新实际使用的端口和 URL（端口可能因冲突而递增）
                if actual_port != _admin_server_port:
                    _admin_server_port = actual_port
                    # 从现有 URL 提取 host，重新构造
                    import re as _re
                    _admin_server_url = _re.sub(r':\d+$', f':{actual_port}', _admin_server_url)
                _admin_server_running = True
                # 同步标记 IPTVServer 为运行中，使 /api/status 返回 running（管理页面状态显示正确）
                svr = get_server()
                if svr:
                    svr._running = True
                    svr._start_time = time.time()
                _log(f'Admin server running at {_admin_server_url} (port={actual_port})')
                try:
                    while True:
                        await asyncio.sleep(3600)
                except asyncio.CancelledError:
                    _log('Admin server task cancelled, cleaning up...')
                    pass
                finally:
                    # 关键：runner.cleanup() 释放 server socket，避免端口泄漏
                    await runner.cleanup()
                    _log('Admin server runner.cleanup() done')
                    _admin_server_running = False
                    # 同步标记 IPTVServer 为已停止
                    svr = get_server()
                    if svr:
                        svr._running = False

            # 用 task 模式：保存 task 引用，外部用 task.cancel() 优雅取消
            # task.cancel() 触发 CancelledError → _run() 的 except 捕获 → finally 执行 runner.cleanup()
            # （对比：loop.stop() 会让 run_until_complete 抛 RuntimeError，跳过 finally，socket 泄漏）
            _admin_server_task = loop.create_task(_run())
            loop.run_until_complete(_admin_server_task)
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            # 包含 traceback 在错误信息中，方便 Kotlin 端排查（OSD 会显示，logcat 也会捕获）
            _admin_server_error = f'{e}\n{tb}'
            _log(f'Admin server failed: {e}\n{tb}', 'E')
            _admin_server_running = False
        finally:
            _admin_server_task = None

    _admin_server_thread = _threading.Thread(target=_run_server, daemon=True)
    _admin_server_thread.start()

    # 立即返回，不等待 server 启动完成。
    # 原因：Chaquopy 的 callAttr 在 Python 函数执行期间会持有 GIL，
    # 导致 _run_server 子线程的 import 被阻塞，主线程的等待循环检测不到 _admin_server_running=True。
    # Kotlin 端通过 get_admin_url() 轮询 running 状态来检测后台启动是否完成。
    # 短暂等待 1 秒，让 _run_server 线程有机会启动并报告早期错误（如端口被占用）。
    import time as _time
    _time.sleep(1)
    if _admin_server_error:
        return _err(f'服务器启动失败: {_admin_server_error}')
    # 返回 running=False 表示"正在后台启动中"，Kotlin 端会启动轮询
    return _ok({'url': _admin_server_url, 'port': _admin_server_port,
                'running': _admin_server_running, 'token': _admin_auth_token})


def stop_admin_server():
    """停止 HTTP 管理服务器。"""
    global _admin_server_running, _admin_loop, _admin_server_error, _admin_server_thread, _admin_server_task
    was_running = _admin_server_running
    _admin_server_running = False
    _admin_server_error = ''
    # 用 task.cancel() 代替 loop.stop()：
    # - loop.stop() 让 run_until_complete 抛 RuntimeError，跳过 _run() 的 finally 块 → runner.cleanup() 不执行 → socket 泄漏
    # - task.cancel() 触发 CancelledError → _run() 的 except 捕获 → finally 执行 runner.cleanup() → socket 正确释放
    if _admin_server_task is not None and _admin_loop is not None:
        try:
            _admin_loop.call_soon_threadsafe(_admin_server_task.cancel)
        except Exception as e:
            _log(f'stop_server: cancel task failed: {e}', 'D')
    # 等待 server 线程结束，确保 socket 释放（避免下次启动时 address already in use）
    if _admin_server_thread is not None and _admin_server_thread.is_alive():
        _admin_server_thread.join(timeout=5)
    _admin_loop = None
    _admin_server_task = None
    _log('Admin server stopped')
    return _ok({'ok': True, 'was_running': was_running})


def get_admin_url():
    """返回管理服务器 URL 和运行状态。

    注意：只在有错误时包含 error 字段，避免 Kotlin 端 callPyTyped 误判空字符串为错误。
    """
    result = {
        'url': _admin_server_url,
        'running': _admin_server_running,
        'port': _admin_server_port,
        'token': _admin_auth_token,
    }
    if _admin_server_error:
        result['error'] = _admin_server_error
    return _ok(result)


# -------------------------------------------------------------------
# 虚拟遥控器：从 admin 页面发送遥控命令到 Android 端
#
# 机制：
# 1. admin 页面发送 HTTP POST /api/remote/{cmd}
# 2. Python 端将命令放入 _remote_command_queue
# 3. Kotlin 端每 100ms 轮询 poll_remote_command()，获取命令后执行
#
# 支持的命令：
# up/down/left/right/ok/back/menu/play/pause/play_pause/stop
# mute/vol_up/vol_down/seek_forward/seek_backward/osd
# prev_channel/next_channel
# -------------------------------------------------------------------

import queue as _queue  # noqa: E402
_remote_command_queue = _queue.Queue()

# 播放状态存储（由 Kotlin 端定期更新，供 admin 遥控器页面查询）
_player_status = {
    'channel_name': '',
    'channel_group': '',
    'is_playing': False,
    'is_paused': False,
    'player_type': 'MPV',
    'hardware_decode': True,
    'play_mode': 'live',
    'volume': 100,
    'muted': False,
    'current_program': '',
    'width': 0,
    'height': 0,
    'video_codec': '',
    'audio_codec': '',
    'fps': 0.0,
    'bitrate': 0,
    'hdr': '',
}


def push_remote_command(cmd):
    """将遥控命令放入队列（供 HTTP 路由调用）"""
    try:
        _remote_command_queue.put_nowait(cmd)
        return _ok({'cmd': cmd})
    except Exception as e:
        return _err(f'push command failed: {e}')


def poll_remote_command():
    """轮询遥控命令（供 Kotlin 端调用）。返回命令字符串或 None。"""
    try:
        cmd = _remote_command_queue.get_nowait()
        return _ok({'cmd': cmd})
    except _queue.Empty:
        return _ok({'cmd': None})


def set_player_status(json_str):
    """更新播放状态（供 Kotlin 端定期调用，参数为 JSON 字符串）"""
    try:
        import json as _json
        status_dict = _json.loads(json_str) if isinstance(json_str, str) else json_str
        _player_status.update(status_dict)
        return _ok({'ok': True})
    except Exception as e:
        return _err(f'set_player_status failed: {e}')


def get_player_status():
    """获取当前播放状态（供 HTTP 路由调用）"""
    return _player_status.copy()


# -------------------------------------------------------------------
# 每文件播放设置持久化（#24）
# -------------------------------------------------------------------

_playback_settings_store = None


def _get_settings_store():
    global _playback_settings_store
    if _playback_settings_store is None:
        ctx = _get_ctx()
        if ctx is None:
            return None
        config = ctx.get_config() if hasattr(ctx, 'get_config') else None
        config_dir = ''
        if config and hasattr(config, 'config_dir'):
            config_dir = config.config_dir
        if not config_dir:
            config_dir = getattr(ctx, '_files_dir', '') or ''
        if not config_dir:
            return None
        from core.playback_settings_store import PlaybackSettingsStore
        _playback_settings_store = PlaybackSettingsStore(config_dir)
    return _playback_settings_store


def load_playback_settings(url):
    """读取指定 URL 的播放设置（音轨/字幕轨/音量/比例等）。

    返回 {settings: {...}} 或 {error}
    """
    try:
        store = _get_settings_store()
        if store is None:
            return _ok({'settings': {}})
        settings = store.load_settings(url or '')
        return _ok({'settings': settings})
    except Exception as e:
        _ab_logger.exception('load_playback_settings failed')
        return _err(str(e))


def save_playback_settings(url, settings_json, name=''):
    """保存指定 URL 的播放设置。

    settings_json 是 JSON 字符串，包含音轨/字幕轨/音量/比例等。
    """
    try:
        import json
        store = _get_settings_store()
        if store is None:
            return _err('settings store not available')
        settings = json.loads(settings_json) if settings_json else {}
        store.save_settings(url or '', settings, name or '')
        return _ok({'ok': True})
    except Exception as e:
        _ab_logger.exception('save_playback_settings failed')
        return _err(str(e))


# -------------------------------------------------------------------
# 流健康 / 重连退避 / 分操作超时（与桌面端共用 core.stream_health）
# -------------------------------------------------------------------

_stream_guard_sessions = {}
_stream_guard_lock = _threading.RLock()


def _stream_guard_session(session_id='default', now=None):
    """按会话取共享状态；Kotlin 每次换台用 reset 开新会话。"""
    from core.stream_health import (
        BufferGate, BufferGateConfig, KeyframeWaitGate, ReconnectBudget,
        StreamHealthTracker,
    )
    key = str(session_id or 'default')
    with _stream_guard_lock:
        session = _stream_guard_sessions.get(key)
        if session is None:
            # 坏包等关键帧：与桌面端同一套状态机（起播豁免 + 命中门槛 + 5 秒兜底）
            keyframe_gate = KeyframeWaitGate()
            if now is not None:
                keyframe_gate.note_stream_start(now)
            session = {
                'gate': BufferGate(BufferGateConfig(
                    startup_grace_sec=8.0,
                    stall_timeout_sec=5.0,
                    # 直播流：mpv 的 demuxer-cache-duration 常年只有 0.2~0.6 秒，
                    # 用 1 秒水位会把正常播放判成持续缓冲（实测健康 4K 频道每 500ms
                    # 都报 degrade=continuous）。真正的卡顿看 paused-for-cache，
                    # 水位只做兜底，并要求连续两次采样才进入缓冲。
                    enter_buffer_sec=0.3,
                    exit_buffer_sec=3.0,
                    enter_hold_sec=0.5,
                    exit_hold_sec=1.0,
                    low_confirm_samples=2,
                    degrade_episode_count=3,
                    degrade_episode_window_sec=22.0,
                    degrade_episode_min_gap_sec=0.7,
                    degrade_continuous_sec=9.0,
                )),
                'budget': ReconnectBudget(),
                'health': StreamHealthTracker(),
                'keyframe': keyframe_gate,
            }
            _stream_guard_sessions[key] = session
        return session


def stream_guard_reset(session_id='default'):
    """换台/用户重试：清空缓冲闸门、重连预算与健康统计。"""
    key = str(session_id or 'default')
    with _stream_guard_lock:
        _stream_guard_sessions.pop(key, None)
    return _ok({'ok': True})


def stream_guard_reset_gate(session_id='default'):
    """Surface 重建（旋转/换渲染面）：只清缓冲闸门。

    重建渲染面不是流质量问题：只重置闸门状态，保留重连预算与健康统计，
    否则重建前残留的 degrade 会在重建后的第一次采样就触发换线。
    """
    try:
        key = str(session_id or 'default')
        with _stream_guard_lock:
            session = _stream_guard_sessions.get(key)
            if session is not None:
                session['gate'].reset()
        return _ok({'ok': True})
    except Exception as e:
        _ab_logger.exception('stream_guard_reset_gate failed')
        return _err(str(e))


def stream_guard_update(session_id='default', sample_json='{}', now_ms=0):
    """喂入一次缓冲采样，返回闸门决策、降级原因与健康快照。

    Kotlin 端固定传 SystemClock.elapsedRealtime()，保证所有时间点同一时钟。
    """
    try:
        import json
        sample = json.loads(sample_json) if sample_json else {}
        now = float(now_ms) / 1000.0 if float(now_ms or 0) > 0 else time.monotonic()
        session = _stream_guard_session(session_id, now)

        from core.stream_health import BufferSample
        video_buffer = float(sample.get('video_buffer_sec', 0) or 0)
        audio_raw = sample.get('audio_buffer_sec')
        sample_obj = BufferSample(
            video_buffer_sec=video_buffer,
            audio_buffer_sec=float(audio_raw) if audio_raw is not None else None,
            is_buffering=bool(sample.get('is_buffering')),
            frame_advancing=bool(sample.get('frame_advancing', True)),
            is_paused=bool(sample.get('is_paused')),
            buffer_known=bool(sample.get('buffer_known', True)),
        )
        decision = session['gate'].update(now, sample_obj)
        if decision.just_stalled:
            session['health'].note_stall()

        # 坏包等关键帧：Kotlin 侧把“解不动/丢帧”的采样打进来，门槛与 5 秒兜底
        # 判决都留在共享状态机里；Kotlin 只按结论下发 skipframe，且开关关闭时
        # 这里直接返回 False（关着只统计不动解码器）。
        keyframe = session['keyframe']
        if sample_obj.frame_advancing and not sample_obj.is_paused:
            keyframe.note_first_keyframe(now)
        if sample.get('damage'):
            keyframe.note_damage(now)
        kf_decision = keyframe.update(
            now, frame_advancing=sample_obj.frame_advancing)
        skip_enabled = bool(sample.get('enabled'))

        session['health'].update(
            now,
            buffer_sec=video_buffer,
            arrival_bps=float(sample.get('arrival_bps', 0) or 0),
            bitrate_bps=float(sample.get('bitrate_bps', 0) or 0),
            buffering=sample_obj.is_buffering,
            frame_advancing=sample_obj.frame_advancing,
        )

        degrade_reason = session['gate'].should_degrade(now)
        return _ok({
            'state': decision.state,
            'buffering': decision.buffering,
            'stalled': decision.stalled,
            'just_stalled': decision.just_stalled,
            'just_entered_buffering': decision.just_entered_buffering,
            'just_recovered': decision.just_recovered,
            'in_startup_grace': decision.in_startup_grace,
            'buffering_sec': decision.buffering_sec,
            'effective_buffer_sec': decision.effective_buffer_sec,
            'degrade_reason': degrade_reason or '',
            'health': session['health'].snapshot(now),
            'reconnect': session['budget'].snapshot(),
            'keyframe_wait': {
                'waiting': kf_decision.waiting,
                # 开关关闭时永远不下发，避免无谓的解码器重建
                'skip_nonkey': bool(kf_decision.skip_nonkey and skip_enabled),
                'just_released': kf_decision.just_released,
                'waited_sec': kf_decision.waited_sec,
                'reason': kf_decision.reason,
                'enabled': skip_enabled,
                'hits': keyframe.snapshot(now).get('hits', 0),
                'ignored_in_grace': keyframe.snapshot(now).get(
                    'ignored_in_grace', 0),
            },
        })
    except Exception as e:
        _ab_logger.exception('stream_guard_update failed')
        return _err(str(e))


def stream_guard_note_reconnect(session_id='default', now_ms=0):
    """记录一次断流并返回退避时长；预算耗尽时 accepted=False。"""
    try:
        session = _stream_guard_session(session_id)
        now = float(now_ms) / 1000.0 if float(now_ms or 0) > 0 else time.monotonic()
        decision = session['budget'].note_failure(now)
        if decision.accepted:
            session['health'].note_reconnect()
        return _ok({
            'accepted': decision.accepted,
            'attempt': decision.attempt,
            'delay_ms': decision.delay_ms,
            'delay_sec': decision.delay_sec,
            'exhausted': decision.exhausted,
            'reason': decision.reason,
            'reconnect': session['budget'].snapshot(),
        })
    except Exception as e:
        _ab_logger.exception('stream_guard_note_reconnect failed')
        return _err(str(e))


def stream_guard_note_success(session_id='default', now_ms=0):
    """播放恢复：重置退避阶梯，窗口预算仍保留。"""
    try:
        session = _stream_guard_session(session_id)
        now = float(now_ms) / 1000.0 if float(now_ms or 0) > 0 else time.monotonic()
        session['budget'].note_success(now)
        return _ok({'ok': True, 'reconnect': session['budget'].snapshot()})
    except Exception as e:
        _ab_logger.exception('stream_guard_note_success failed')
        return _err(str(e))


def stream_guard_note_damage(session_id='default', now_ms=0):
    """单独记录一次坏包（不推进状态机），返回当前等待状态。"""
    try:
        session = _stream_guard_session(session_id)
        now = float(now_ms) / 1000.0 if float(now_ms or 0) > 0 else time.monotonic()
        started = session['keyframe'].note_damage(now)
        return _ok({
            'started': started,
            'keyframe_wait': session['keyframe'].snapshot(now),
        })
    except Exception as e:
        _ab_logger.exception('stream_guard_note_damage failed')
        return _err(str(e))


def stream_guard_snapshot(session_id='default', now_ms=0):
    """供流质量面板读取的健康统计与重连预算快照。"""
    try:
        session = _stream_guard_session(session_id)
        now = float(now_ms) / 1000.0 if float(now_ms or 0) > 0 else time.monotonic()
        return _ok({
            'health': session['health'].snapshot(now),
            'reconnect': session['budget'].snapshot(),
            'gate_state': session['gate'].state,
            'keyframe_wait': session['keyframe'].snapshot(now),
        })
    except Exception as e:
        _ab_logger.exception('stream_guard_snapshot failed')
        return _err(str(e))


def hlg_infer_decide(primaries='', colormatrix='', gamma='', pixel_format='',
                     global_mode='auto', per_url_mode='', bit_depth=0):
    """共享 HLG 推断：Android 侧只做展示与下发，规则本体在 utils/color_tags.py。

    命中且当前档位允许时返回 applies=True；调用方据此决定是否挂 setparams
    滤镜。推断出来的分类是独立的 IPTV_HLG，与片源声明的 HLG 分开。
    """
    try:
        from utils.color_tags import (
            IPTV_HLG, SOURCE_INFERRED, bit_depth_from_pixfmt, hlg_infer_applies,
            infer_hlg, resolve_hlg_infer_mode, transfer_declared,
        )
        depth = int(bit_depth or 0) or bit_depth_from_pixfmt(pixel_format)
        result = infer_hlg(primaries, colormatrix, gamma, depth,
                           declared=transfer_declared(gamma))
        mode = resolve_hlg_infer_mode(global_mode, per_url_mode)
        applies = hlg_infer_applies(mode, result)
        return _ok({
            'hit': result.hit,
            'applies': applies,
            'tier': result.tier,
            'bit_depth': result.bit_depth,
            'mode': mode,
            'hdr_type': IPTV_HLG if applies else '',
            'source': SOURCE_INFERRED if applies else '',
            'reason_key': result.reason_key,
            'reason_text': result.reason_text,
        })
    except Exception as e:
        _ab_logger.exception('hlg_infer_decide failed')
        return _err(str(e))


def resolve_timeout_profile_json(open_sec=0, probe_sec=0, read_sec=0, legacy_sec=0):
    """把打开/探测/读三类超时统一交给共享解析逻辑。"""
    try:
        from core.stream_health import resolve_timeout_profile
        settings = {
            'open_timeout_sec': open_sec,
            'probe_timeout_sec': probe_sec,
            'read_timeout_sec': read_sec,
            'network_timeout_sec': legacy_sec,
        }
        return _ok(resolve_timeout_profile(settings).as_dict())
    except Exception as e:
        _ab_logger.exception('resolve_timeout_profile_json failed')
        return _err(str(e))
