import ctypes
import os
import sys
import locale
import threading

from core.log_manager import global_logger as logger
from utils.platform_utils import find_libmpv_path, find_libmpv_paths, get_libmpv_filename, is_windows, is_macos, is_linux, is_android

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

# 网络超时“自动”口径：mpv 的 network-timeout、源超时看门狗、流校验器共用同一值，
# 避免出现 mpv 等 60s（其默认值）而 UI 10s 就判失败的口径分裂。
DEFAULT_NETWORK_TIMEOUT_SEC = 10

# mpv 的 audio-spdif 只认这些编码名（官方文档：ac3, dts, dts-hd, eac3, truehd, dsd）。
# 'yes' 不是合法编码名；FLAC/ALAC 不在列表中，SPDIF/HDMI 也不承载 FLAC，
# 因此界面与配置映射都必须落在上面的合法集合内。
AUDIO_SPDIF_MAP = {
    'spdif_only': 'ac3,eac3,dts',
    'hd_codecs': 'ac3,eac3,dts,dts-hd,truehd',
    'lossless': 'truehd,dts-hd',
    'all': 'ac3,eac3,dts,dts-hd,truehd,dsd',
}

# 原生硬解（hwdec=auto）把解码帧留在 GPU，lavfi/vf 滤镜拿不到帧数据；
# 运动补偿、细节增强这类滤镜必须走 copy-back（auto-copy）或软解（no）。
def normalize_hwdec(value) -> str:
    """把配置中的 hwdec 归一为 mpv 接受的 auto / auto-copy / no。"""
    if isinstance(value, bool):
        return 'auto-copy' if value else 'no'
    text = str(value or '').strip().lower()
    if text in ('auto', 'auto-copy', 'no'):
        return text
    if text in ('true', '1', 'yes'):
        return 'auto-copy'
    return 'no'


def video_eq_needs_filters(video_eq: dict) -> bool:
    """运动补偿或细节增强开启时，视频链需要 lavfi 滤镜。"""
    if not isinstance(video_eq, dict):
        return False
    # 每次起播都会重置增强项，滤镜不会实际挂上，没必要因此降低解码性能
    if video_eq.get('reset_on_new_file'):
        return False
    strength = str(video_eq.get('motion_comp', 'off') or 'off').strip().lower()
    if strength not in ('', 'off', 'none'):
        return True
    try:
        return int(video_eq.get('superres_detail', 0) or 0) > 0
    except (TypeError, ValueError):
        return False


def effective_hwdec(config_value, video_eq=None) -> str:
    """按「是否开启需要滤镜的增强项」决定实际下发的硬解模式。

    用户选 auto（原生）又开启了运动补偿/细节增强时，自动升为 copy-back；
    两项都关时保持用户选择，避免无谓降低性能。
    """
    mode = normalize_hwdec(config_value)
    if mode == 'auto' and video_eq_needs_filters(video_eq or {}):
        return 'auto-copy'
    return mode

_mpv_loaded = False
_env_initialized = False

libmpv_path = ''
mpv_dir = ''

MPV_AVAILABLE = False
libmpv = None
_last_load_error = ""

# libmpv 加载失败日志去重：一次加载会依次尝试多个候选路径，失败后调用方往往
# 立刻重试（起播失败重试、界面反复查询可用性），旧实现每次都把同样的错误完整刷
# 一遍，实测 49 秒写出 9915 行、占满整个 app.log。现在按「候选路径 + 错误类型」
# 累计，同一进程内每条只完整报一次，之后仅在第 10/100/1000/10000 次补一条计数摘要。
_load_failure_stats = {}
_load_failure_lock = threading.Lock()
_LOAD_FAILURE_REPEAT_STEPS = (10, 100, 1000, 10000)

_LOAD_FAILURE_FIRST = 'first'
_LOAD_FAILURE_REPEAT = 'repeat'
_LOAD_FAILURE_SILENT = 'silent'

# 所有候选路径都失败时的那条汇总日志，用固定键参与同样的去重
_ALL_CANDIDATES_KEY = '<所有候选路径>'


def _ensure_env_initialized():
    global libmpv_path, mpv_dir, _env_initialized
    if _env_initialized:
        return
    _env_initialized = True

    libmpv_path = find_libmpv_path()

    if libmpv_path and os.path.exists(libmpv_path):
        os.environ['MPV_LIBRARY'] = libmpv_path
        mpv_dir = os.path.dirname(libmpv_path)
    else:
        if getattr(sys, 'frozen', False):
            base_path = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
        else:
            from models.channel_mappings import get_app_data_dir
            base_path = get_app_data_dir()
        mpv_dir = os.path.join(base_path, 'mpv')
        logger.warning(f"未找到libmpv库: {libmpv_path}")

    # MPV_HOME 指向 mpv 的配置目录，不应指向 libmpv 所在的库目录；
    # Linux 上 libmpv 通常在 /usr/lib 等系统目录，指向那里会让 mpv 在系统目录里找脚本/配置。
    if not is_linux():
        os.environ['MPV_HOME'] = mpv_dir
    os.environ['PATH'] = mpv_dir + os.pathsep + os.environ.get('PATH', '')

    if is_macos() and os.path.isdir(mpv_dir):
        existing = os.environ.get('DYLD_LIBRARY_PATH', '')
        if mpv_dir not in existing:
            os.environ['DYLD_LIBRARY_PATH'] = mpv_dir + (os.pathsep + existing if existing else '')

    if is_linux() and os.path.isdir(mpv_dir):
        existing = os.environ.get('LD_LIBRARY_PATH', '')
        if mpv_dir not in existing:
            os.environ['LD_LIBRARY_PATH'] = mpv_dir + (os.pathsep + existing if existing else '')


# winerror 拿不到数值时用于识别 126（ERROR_MOD_NOT_FOUND：依赖 DLL 缺失）的文本标记。
# ctypes 在 Windows 上把 126 表述为 "Could not find module 'xxx' (or one of its
# dependencies)"；其他语言/封装层可能给出 Win32 原始文案或中文文案。
_WINERROR_126_MARKERS = (
    'could not find module',
    'or one of its dependencies',
    'the specified module could not be found',
    '找不到指定的模块',
)


def _exception_texts(exc):
    """收集异常对象上的文本形态（自身、__cause__、__context__、args），供语义识别用。"""
    texts = [str(exc), repr(exc)]
    for attr in ('__cause__', '__context__'):
        chained = getattr(exc, attr, None)
        if chained is not None:
            texts.append(str(chained))
    try:
        texts.extend(str(a) for a in (getattr(exc, 'args', ()) or ()))
    except Exception:
        pass
    return texts


def _text_looks_like_winerror_126(exc):
    """从异常文本判断是否属于 126 语义。"""
    for text in _exception_texts(exc):
        low = (text or '').lower()
        if any(marker in low for marker in _WINERROR_126_MARKERS):
            return True
    return False


def _extract_real_winerror(exc):
    """从异常中提取真正的 winerror。

    PyInstaller 的 pyimod03_ctypes.PyInstallerImportError 继承自 OSError，
    但丢失了原始异常的 winerror（原始异常保存在 __cause__ 中）。
    这导致 ctypes.CDLL 加载失败时，无法从 winerror 判断具体原因
    （126=依赖缺失, 193=文件损坏, 5=访问拒绝, None=文件不存在）。

    数值完全拿不到时退一步按异常文本识别 126 语义：否则专门为 126 准备的
    依赖诊断（VC++ 运行库检查）永远落进 else 分支，从来没有执行过。
    """
    # 直接获取 winerror
    winerror = getattr(exc, 'winerror', None)
    if winerror is not None:
        return winerror
    # PyInstallerImportError 丢失了 winerror，从 __cause__ 获取原始异常的 winerror
    cause = getattr(exc, '__cause__', None)
    if cause is not None:
        winerror = getattr(cause, 'winerror', None)
        if winerror is not None:
            return winerror
    if _text_looks_like_winerror_126(exc):
        return 126
    return None


def _error_kind(exc):
    """把异常归成去重键里的「错误类型」，并返回对应的 winerror。

    有数值时用 winerror（同一路径的 126 与 193 要分别可见）；
    没有数值时退回异常类名 + 文本指纹，避免把不同错误合并成一条。
    """
    if exc is None:
        return 'unknown', None
    winerror = _extract_real_winerror(exc)
    if winerror is not None:
        return f"winerror={winerror}", winerror
    kind = type(exc).__name__
    text = (str(exc) or '').strip().splitlines()
    if text:
        kind = f"{kind}: {text[0][:120]}"
    return kind, None


def _record_load_failure(path, kind):
    """按「候选路径 + 错误类型」累计 libmpv 加载失败次数。

    Returns:
        (mode, count)：first 首次出现，调用方完整写日志；
        repeat 达到 10/100/1000/10000 次，补一条计数摘要；
        silent 只累计，不写盘。
    """
    key = (os.path.normpath(str(path)), kind)
    with _load_failure_lock:
        entry = _load_failure_stats.setdefault(key, {'count': 0})
        entry['count'] += 1
        count = entry['count']
    if count == 1:
        return _LOAD_FAILURE_FIRST, count
    if count in _LOAD_FAILURE_REPEAT_STEPS:
        return _LOAD_FAILURE_REPEAT, count
    return _LOAD_FAILURE_SILENT, count


def _log_file_diag(path, prefix=""):
    """记录文件诊断信息（大小、存在性），帮助判断 onefile 解压是否完整。"""
    try:
        if os.path.exists(path):
            size = os.path.getsize(path)
            logger.warning(f"{prefix}文件存在但加载失败: {path} (大小: {size / 1024 / 1024:.2f} MB)")
        else:
            logger.warning(f"{prefix}文件不存在: {path}")
    except Exception as e:
        logger.debug(f"_log_file_diag: {e}")


# libmpv 官方 Windows 构建依赖的 VC++ 运行库
_VCRUNTIME_DLLS = ('MSVCP140.dll', 'VCRUNTIME140.dll', 'VCRUNTIME140_1.dll')

# 上次 VC++ 运行库检查的结论（None 表示还没查过）；结论不变时不重复写日志
_vc_runtime_missing = None


def _check_vc_runtime():
    """126（ERROR_MOD_NOT_FOUND）时检查 System32 下的 VC++ 运行库。

    Returns:
        missing：缺失的 DLL 文件名列表，空列表表示运行库齐全。
    """
    global _vc_runtime_missing
    system_dir = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32')
    missing = [name for name in _VCRUNTIME_DLLS
               if not os.path.exists(os.path.join(system_dir, name))]
    if missing != _vc_runtime_missing:
        if missing:
            logger.warning(f"libmpv 依赖缺失：缺少 VC++ 运行库，System32 下缺少 {', '.join(missing)}")
        else:
            logger.info("libmpv 依赖缺失：VC++ 运行库已安装"
                        f"（{', '.join(_VCRUNTIME_DLLS)} 均存在）")
        _vc_runtime_missing = missing
    return missing


def _is_mpv_available():
    _ensure_libmpv_loaded()
    return MPV_AVAILABLE


def _extract_dll_to_exe_dir():
    """Windows onefile 模式下，将 libmpv-2.dll 从 _MEIPASS 提取到 exe 同级目录。

    _MEIPASS 临时目录中的大 DLL（112MB+）可能因杀毒软件实时扫描锁定文件、
    解压不完整等原因导致 LoadLibrary 加载失败。提取到 exe 同级目录后可稳定加载。

    Returns:
        提取后的 dll 路径；不需要提取或提取失败时返回 None
    """
    if not is_windows() or not getattr(sys, 'frozen', False):
        return None

    try:
        exe_dir = os.path.dirname(sys.executable)
        meipass = getattr(sys, '_MEIPASS', None)
        if not meipass:
            return None

        filename = get_libmpv_filename()
        src = os.path.join(meipass, 'mpv', filename)
        dst = os.path.join(exe_dir, filename)

        if not os.path.exists(src):
            return None

        src_size = os.path.getsize(src)

        # 目标已存在且大小相同，跳过复制（版本未变化）
        if os.path.exists(dst) and os.path.getsize(dst) == src_size:
            return dst

        # 复制 DLL（112MB，可能需要数秒）
        import shutil
        logger.info(f"正在提取 {filename} 到程序目录: {dst}")
        shutil.copy2(src, dst)

        # 验证复制结果
        if os.path.exists(dst) and os.path.getsize(dst) == src_size:
            logger.info(f"{filename} 提取成功 ({src_size / 1024 / 1024:.1f} MB)")
            return dst
        else:
            logger.warning(f"{filename} 提取后大小不匹配，将回退到 _MEIPASS 加载")
            return None
    except PermissionError:
        logger.warning("无权限写入程序目录，跳过 DLL 提取（将直接从 _MEIPASS 加载）")
        return None
    except Exception as e:
        logger.warning(f"提取 DLL 到程序目录失败: {e}")
        return None


def _ensure_libmpv_loaded():
    global libmpv, MPV_AVAILABLE, _mpv_loaded, libmpv_path, _last_load_error
    if _mpv_loaded:
        return MPV_AVAILABLE

    _ensure_env_initialized()

    if is_linux() or is_android():
        try:
            locale.setlocale(locale.LC_NUMERIC, "C")
        except Exception as e:
            logger.debug(f"_ensure_libmpv_loaded: {e}")

    # Windows onefile 模式：先将 DLL 从 _MEIPASS 提取到 exe 同级目录，
    # 避免 _MEIPASS 临时目录中大文件加载不稳定的问题
    extracted_path = _extract_dll_to_exe_dir()

    # 逐一尝试所有候选路径：文件可能存在但损坏（UPX 解压损坏、杀毒软件拦截、依赖缺失），
    # ctypes.CDLL 失败时继续尝试下一个路径（exe 同级 mpv/ 目录等 fallback）
    candidate_paths = find_libmpv_paths()

    # 提取成功时优先从 exe 同级目录加载（最稳定的路径）
    if extracted_path:
        norm_extracted = os.path.normpath(extracted_path)
        candidate_paths = [extracted_path] + [
            p for p in candidate_paths if os.path.normpath(p) != norm_extracted
        ]

    last_error = None
    for path in candidate_paths:
        if not path or not os.path.exists(path):
            continue
        try:
            # Windows 上先添加 DLL 所在目录到搜索路径，
            # 确保 libmpv-2.dll 的依赖 DLL（如 MinGW 运行时、VC++ Runtime）能被找到。
            # Python 3.8+ 不再使用 PATH 搜索 DLL，必须显式调用 os.add_dll_directory。
            if is_windows():
                dll_dir = os.path.dirname(os.path.abspath(path))
                try:
                    os.add_dll_directory(dll_dir)
                except Exception as e:
                    logger.debug(f"add_dll_directory 失败: {e}")
            libmpv = ctypes.CDLL(path)

            libmpv.mpv_create.restype = ctypes.c_void_p
            libmpv.mpv_create.argtypes = []

            libmpv.mpv_initialize.restype = ctypes.c_int
            libmpv.mpv_initialize.argtypes = [ctypes.c_void_p]

            libmpv.mpv_set_option_string.restype = ctypes.c_int
            libmpv.mpv_set_option_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]

            libmpv.mpv_set_property_string.restype = ctypes.c_int
            libmpv.mpv_set_property_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]

            libmpv.mpv_set_property.restype = ctypes.c_int
            libmpv.mpv_set_property.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p]

            libmpv.mpv_command.restype = ctypes.c_int
            libmpv.mpv_command.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]

            libmpv.mpv_destroy.restype = None
            libmpv.mpv_destroy.argtypes = [ctypes.c_void_p]

            libmpv.mpv_terminate_destroy.restype = None
            libmpv.mpv_terminate_destroy.argtypes = [ctypes.c_void_p]

            libmpv.mpv_observe_property.restype = ctypes.c_int
            libmpv.mpv_observe_property.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p, ctypes.c_int]

            libmpv.mpv_set_wakeup_callback.restype = None
            libmpv.mpv_set_wakeup_callback.argtypes = [ctypes.c_void_p, ctypes.CFUNCTYPE(None, ctypes.c_void_p), ctypes.c_void_p]

            libmpv.mpv_wait_event.restype = ctypes.c_void_p
            libmpv.mpv_wait_event.argtypes = [ctypes.c_void_p, ctypes.c_double]

            libmpv.mpv_get_property_string.restype = ctypes.c_void_p
            libmpv.mpv_get_property_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p]

            libmpv.mpv_free.restype = None
            libmpv.mpv_free.argtypes = [ctypes.c_void_p]

            libmpv.mpv_get_property.restype = ctypes.c_int
            libmpv.mpv_get_property.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p]

            libmpv.mpv_request_log_messages.restype = ctypes.c_int
            libmpv.mpv_request_log_messages.argtypes = [ctypes.c_void_p, ctypes.c_char_p]

            libmpv.mpv_free_node_contents.restype = None
            libmpv.mpv_free_node_contents.argtypes = [ctypes.c_void_p]

            # 加载成功：更新 libmpv_path 和环境变量，确保后续使用正确的路径
            libmpv_path = path
            os.environ['MPV_LIBRARY'] = path
            mpv_dir = os.path.dirname(path)
            if not is_linux():
                os.environ['MPV_HOME'] = mpv_dir
            os.environ['PATH'] = mpv_dir + os.pathsep + os.environ.get('PATH', '')
            MPV_AVAILABLE = True
            _mpv_loaded = True
            return True
        except OSError as e:
            last_error = e
            # PyInstaller 的 PyInstallerImportError 继承自 OSError 但丢失了 winerror，
            # 需要从 __cause__（或异常文本里的 126 语义）判断真正的失败原因
            kind, winerror = _error_kind(e)
            mode, repeat = _record_load_failure(path, kind)
            if mode == _LOAD_FAILURE_SILENT:
                continue
            if mode == _LOAD_FAILURE_REPEAT:
                logger.warning(
                    f"libmpv加载失败（同一错误重复 {repeat} 次，之后只累计计数）: {path} -> {kind}")
                continue
            _log_file_diag(path, "libmpv加载失败诊断: ")
            if winerror == 126:
                # ERROR_MOD_NOT_FOUND: 文件存在但依赖的 DLL 缺失（通常是 VC++ Runtime）
                logger.warning(f"libmpv加载失败（依赖DLL缺失，可能是VC++ Runtime未安装）: {path} -> winerror={winerror}")
            elif winerror == 193:
                # ERROR_BAD_EXE_FORMAT: 文件存在但损坏或架构不匹配（32/64位）
                # onefile 模式下大文件(112MB+)解压不完整也会触发此错误
                logger.warning(f"libmpv加载失败（文件损坏或架构不匹配，可能是解压不完整）: {path} -> winerror={winerror}")
            elif winerror == 5:
                # ERROR_ACCESS_DENIED: 杀毒软件拦截或权限不足
                logger.warning(f"libmpv加载失败（访问被拒绝，可能是杀毒软件拦截）: {path} -> winerror={winerror}")
            else:
                cause = getattr(e, '__cause__', None)
                cause_str = str(cause) if cause else str(e)
                logger.warning(f"libmpv路径加载失败，尝试下一个: {path} -> {kind}, {cause_str}")
            continue
        except Exception as e:
            last_error = e
            kind, _ = _error_kind(e)
            mode, repeat = _record_load_failure(path, kind)
            if mode == _LOAD_FAILURE_SILENT:
                continue
            if mode == _LOAD_FAILURE_REPEAT:
                logger.warning(
                    f"libmpv加载失败（同一错误重复 {repeat} 次，之后只累计计数）: {path} -> {kind}")
                continue
            logger.warning(f"libmpv路径加载失败，尝试下一个: {path} -> {e}")
            continue

    # 所有路径均失败：输出诊断信息（按错误类型去重，反复重试时不再整段重刷）
    summary_kind, summary_winerror = _error_kind(last_error)
    summary_mode, summary_repeat = _record_load_failure(_ALL_CANDIDATES_KEY, summary_kind)
    diag_msg = "libmpv加载失败"
    has_diag = False
    if is_linux():
        # Linux 的 OSError 文本本身已包含 "cannot open shared object file" 等原因，
        # 之前只写日志不返回，界面只能看到笼统的"加载失败"，用户无从下手。
        cause = getattr(last_error, '__cause__', None) if last_error else None
        cause_str = str(cause) if cause else str(last_error)
        diag_msg = (
            f"libmpv 加载失败：{cause_str}\n"
            "请确认已安装 libmpv（Ubuntu/Debian: sudo apt install libmpv2 或 libmpv1，"
            "Fedora: sudo dnf install mpv-libs，Arch: sudo pacman -S mpv），"
            "或把 libmpv.so 放到程序目录的 mpv/ 文件夹后重启。"
        )
        has_diag = True
    elif is_windows():
        winerror = summary_winerror
        if winerror == 126:
            # ERROR_MOD_NOT_FOUND: 检查 VC++ Runtime 是否存在并提供解决建议
            missing = _check_vc_runtime()
            if missing:
                diag_msg = (f"libmpv加载失败：Visual C++ Runtime 缺失（缺少 {', '.join(missing)}）。"
                            f"请安装 VC++ Redistributable: https://aka.ms/vs/17/release/vc_redist.x64.exe")
            else:
                diag_msg = ("libmpv加载失败：依赖 DLL 缺失（VC++ Runtime 已安装，"
                            "可能是其他依赖项问题）。建议重新下载程序或安装 mpv 播放器。")
            has_diag = True
        elif winerror == 193:
            # ERROR_BAD_EXE_FORMAT: 文件存在但损坏或架构不匹配
            # onefile 模式下 112MB 的 libmpv-2.dll 解压不完整是最可能的原因
            diag_msg = ("libmpv加载失败：DLL 文件可能损坏（onefile 解压不完整）或架构不匹配。"
                        "建议重新下载程序，或从 shinchiro/mpv-winbuild-cmake releases 下载 libmpv-2.dll 放到程序同目录。")
            has_diag = True
        elif winerror == 5:
            diag_msg = "libmpv加载失败：访问被拒绝，可能是杀毒软件拦截。请将程序加入白名单。"
            has_diag = True
        else:
            cause = getattr(last_error, '__cause__', None) if last_error else None
            cause_str = str(cause) if cause else str(last_error)
            diag_msg = f"libmpv加载失败（winerror={winerror}）: {cause_str}"
            has_diag = True

    if summary_mode == _LOAD_FAILURE_FIRST:
        logger.error(f"加载libmpv失败（所有候选路径均失败）: {last_error}")
        if has_diag:
            logger.error(f"诊断: {diag_msg}")
    elif summary_mode == _LOAD_FAILURE_REPEAT:
        logger.warning(
            f"libmpv加载失败（同一错误重复 {summary_repeat} 次，之后只累计计数）: {summary_kind}")

    _last_load_error = diag_msg
    _mpv_loaded = False
    return False


class mpv_event(ctypes.Structure):
    _fields_ = [
        ('event_id', ctypes.c_int),
        ('error', ctypes.c_int),
        ('reply_userdata', ctypes.c_uint64),
        ('data', ctypes.c_void_p)
    ]


class mpv_event_end_file(ctypes.Structure):
    _fields_ = [
        ('reason', ctypes.c_int),
        ('error', ctypes.c_int),
        ('playlist_entry_id', ctypes.c_int64),
        ('playlist_insert_id', ctypes.c_int64),
        ('playlist_insert_num_entries', ctypes.c_int),
    ]


class mpv_event_property(ctypes.Structure):
    _fields_ = [
        ('name', ctypes.c_char_p),
        ('format', ctypes.c_int),
        ('data', ctypes.c_void_p),
    ]


class mpv_event_log_message(ctypes.Structure):
    """mpv 日志消息事件结构体（MPV_EVENT_LOG_MESSAGE）

    对应 mpv client.h 中的 mpv_event_log_message：
        const char *prefix;   // 模块前缀，如 "demuxer"、"vd"
        const char *level;    // 级别字符串，如 "debug"、"warn"、"error"
        const char *text;     // 日志文本（含换行符）
        mpv_log_level log_level;  // 级别枚举值（int）
    """
    _fields_ = [
        ('prefix', ctypes.c_char_p),
        ('level', ctypes.c_char_p),
        ('text', ctypes.c_char_p),
        ('log_level', ctypes.c_int),
    ]


MPV_EVENT_NONE = 0
MPV_EVENT_SHUTDOWN = 1
MPV_EVENT_LOG_MESSAGE = 2
MPV_EVENT_GET_PROPERTY_REPLY = 3
MPV_EVENT_SET_PROPERTY_REPLY = 4
MPV_EVENT_COMMAND_REPLY = 5
MPV_EVENT_START_FILE = 6
MPV_EVENT_END_FILE = 7
MPV_EVENT_FILE_LOADED = 8
MPV_EVENT_IDLE = 11
MPV_EVENT_TICK = 14
MPV_EVENT_CLIENT_MESSAGE = 16
MPV_EVENT_VIDEO_RECONFIG = 17
MPV_EVENT_AUDIO_RECONFIG = 18
MPV_EVENT_SEEK = 20
MPV_EVENT_PLAYBACK_RESTART = 21
MPV_EVENT_PROPERTY_CHANGE = 22
MPV_EVENT_QUEUE_OVERFLOW = 24
MPV_EVENT_HOOK = 25

MPV_FORMAT_NONE = 0
MPV_FORMAT_STRING = 1
MPV_FORMAT_OSD_STRING = 2
MPV_FORMAT_FLAG = 3
MPV_FORMAT_INT64 = 4
MPV_FORMAT_DOUBLE = 5
MPV_FORMAT_NODE = 6
MPV_FORMAT_NODE_ARRAY = 7
MPV_FORMAT_NODE_MAP = 8

MPV_END_FILE_REASON_EOF = 0
MPV_END_FILE_REASON_STOP = 2
MPV_END_FILE_REASON_QUIT = 3
MPV_END_FILE_REASON_ERROR = 4
MPV_END_FILE_REASON_REDIRECT = 5


def get_property_string(handle, name):
    if not handle or not libmpv:
        return None
    try:
        raw_ptr = libmpv.mpv_get_property_string(handle, name.encode('utf-8'))
        if not raw_ptr:
            return None
        value = ctypes.cast(raw_ptr, ctypes.c_char_p).value.decode('utf-8')
        libmpv.mpv_free(raw_ptr)
        return value
    except Exception:
        return None


def get_property_int(handle, name):
    if not handle or not libmpv:
        return None
    try:
        value = ctypes.c_int64()
        result = libmpv.mpv_get_property(handle, name.encode('utf-8'), MPV_FORMAT_INT64, ctypes.byref(value))
        if result < 0:
            return None
        return value.value
    except Exception:
        return None


def get_property_double(handle, name):
    if not handle or not libmpv:
        return None
    try:
        value = ctypes.c_double()
        result = libmpv.mpv_get_property(handle, name.encode('utf-8'), MPV_FORMAT_DOUBLE, ctypes.byref(value))
        if result < 0:
            return None
        return value.value
    except Exception:
        return None


# ---------- mpv_node 结构体定义（用于读取 node 类型属性如 af-metadata） ----------

class _mpv_node_list(ctypes.Structure):
    pass


class _mpv_node_union(ctypes.Union):
    _fields_ = [
        ('flag', ctypes.c_int64),
        ('double_', ctypes.c_double),
        ('int64', ctypes.c_int64),
        ('string', ctypes.c_char_p),
        ('list', ctypes.POINTER(_mpv_node_list)),
    ]


class _mpv_node(ctypes.Structure):
    _anonymous_ = ('u',)
    _fields_ = [
        ('u', _mpv_node_union),
        ('format', ctypes.c_int),
    ]


_mpv_node_list._fields_ = [
    ('num', ctypes.c_int),
    ('values', ctypes.POINTER(_mpv_node)),
    ('keys', ctypes.POINTER(ctypes.c_char_p)),
]


def _parse_mpv_node(node):
    """递归解析 mpv_node 为 Python 对象"""
    fmt = node.format
    if fmt == MPV_FORMAT_STRING:
        return node.string.decode('utf-8') if node.string else None
    elif fmt == MPV_FORMAT_FLAG:
        return bool(node.flag)
    elif fmt == MPV_FORMAT_INT64:
        return node.int64
    elif fmt == MPV_FORMAT_DOUBLE:
        return node.double_
    elif fmt in (MPV_FORMAT_NODE_MAP, MPV_FORMAT_NODE_ARRAY, MPV_FORMAT_NODE):
        if not node.list:
            return {}
        lst = node.list.contents
        result = {}
        for i in range(lst.num):
            val = _parse_mpv_node(lst.values[i])
            if lst.keys and lst.keys[i]:
                key = lst.keys[i].decode('utf-8')
                result[key] = val
            else:
                result[i] = val
        return result
    return None


def get_property_node(handle, name):
    """读取 node 类型属性（如 af-metadata），返回 Python dict 或 None"""
    if not handle or not libmpv:
        return None
    try:
        node = _mpv_node()
        result = libmpv.mpv_get_property(
            handle, name.encode('utf-8'),
            MPV_FORMAT_NODE, ctypes.byref(node),
        )
        if result < 0:
            logger.debug(f"get_property_node('{name}') failed: error={result}")
            return None
        value = _parse_mpv_node(node)
        try:
            libmpv.mpv_free_node_contents(ctypes.byref(node))
        except Exception as e:
            logger.debug(f"get_property_node: {e}")
        return value
    except Exception as e:
        logger.debug(f"get_property_node error: {e}")
        return None


def _mpv_error_string(code):
    """把 mpv 负值错误码翻成可读文本。"""
    try:
        return libmpv.mpv_error_string(code).decode('utf-8', 'ignore')
    except Exception:
        return ''


def describe_mpv_load_state():
    """汇总 libmpv 加载/创建失败时的诊断信息。

    排查"创建mpv实例失败"这类无原因日志：带上库是否加载、路径、API 版本、
    locale（mpv 要求 LC_NUMERIC=C）以及库目录里是否有同名多版本 dylib。
    """
    parts = []
    try:
        parts.append(f"MPV_AVAILABLE={MPV_AVAILABLE}")
        parts.append(f"libmpv={'loaded' if libmpv else 'not-loaded'}")
        parts.append(f"path={libmpv_path or 'empty'}")
        err = globals().get('_last_load_error')
        if err:
            parts.append(f"load_error={err}")
        if libmpv is not None:
            try:
                parts.append(f"api={libmpv.mpv_client_api_version()}")
            except Exception as e:
                parts.append(f"api_err={e}")
        import locale as _locale
        parts.append(f"LC_NUMERIC={_locale.setlocale(_locale.LC_NUMERIC)}")
        parts.append(f"LANG={os.environ.get('LANG', '') or 'unset'}")
        parts.append(f"LC_ALL={os.environ.get('LC_ALL', '') or 'unset'}")
        if mpv_dir and os.path.isdir(mpv_dir):
            names = os.listdir(mpv_dir)
            dups = []
            for prefix in ('libmpv', 'libavcodec', 'libavformat', 'libavutil', 'libswscale'):
                hit = sorted(n for n in names if n.startswith(prefix))
                if len(hit) > 1:
                    dups.append(f"{prefix}x{len(hit)}:{','.join(hit)}")
            parts.append(f"dylib_dup={'|'.join(dups) if dups else 'none'}")
    except Exception as e:
        parts.append(f"summary_err={e}")
    return ' '.join(parts)


def create_mpv_handle():
    if not MPV_AVAILABLE or not libmpv:
        logger.error(f"libmpv 未加载，无法创建 mpv 实例: {describe_mpv_load_state()}")
        return None
    try:
        handle = libmpv.mpv_create()
        if not handle:
            logger.error(f"mpv_create 返回空指针: {describe_mpv_load_state()}")
            return None
        return handle
    except Exception as e:
        logger.error(f"create_mpv_handle failed: {e}")
        return None


def initialize_mpv(handle):
    if not handle or not libmpv:
        return False
    try:
        ret = libmpv.mpv_initialize(handle)
        if ret < 0:
            logger.error(f"mpv_initialize 失败 rc={ret} ({_mpv_error_string(ret)})")
        return ret >= 0
    except Exception as e:
        logger.error(f"initialize_mpv failed: {e}")
        return False


def destroy_mpv(handle):
    if handle and libmpv:
        try:
            libmpv.mpv_destroy(handle)
        except Exception as e:
            logger.debug(f"destroy_mpv: {e}")


def terminate_destroy_mpv(handle):
    if handle and libmpv:
        try:
            libmpv.mpv_terminate_destroy(handle)
        except Exception:
            try:
                libmpv.mpv_destroy(handle)
            except Exception as e:
                logger.debug(f"terminate_destroy_mpv: {e}")


# 属性写入失败只提示一次（按 属性名+返回码 去重），避免每次播放刷屏。
# 目的：mpv 升级后某个属性名失效时能在日志里看到，而不是静默不生效。
_property_failures_logged = set()
_property_failures_lock = threading.Lock()


def _log_property_failure(name, value, rc):
    key = (name, rc)
    with _property_failures_lock:
        if key in _property_failures_logged:
            return
        _property_failures_logged.add(key)
    logger.warning(
        f"mpv 属性写入失败: {name}={value!r} rc={rc}（属性不存在或此版本不可写；同项后续不再提示）"
    )


def set_property_string(handle, name, value):
    if not handle or not libmpv:
        return -1
    try:
        rc = libmpv.mpv_set_property_string(handle, name.encode('utf-8'), str(value).encode('utf-8'))
    except Exception as e:
        _log_property_failure(name, value, f'exception: {e}')
        return -1
    if rc < 0:
        _log_property_failure(name, value, rc)
    return rc


def set_property_int64(handle, name, value):
    if not handle or not libmpv:
        return -1
    try:
        v = ctypes.c_int64(int(value))
        rc = libmpv.mpv_set_property(handle, name.encode('utf-8'), MPV_FORMAT_INT64, ctypes.byref(v))
    except Exception as e:
        _log_property_failure(name, value, f'exception: {e}')
        return -1
    if rc < 0:
        _log_property_failure(name, value, rc)
    return rc


def set_option_string(handle, name, value):
    if not handle or not libmpv:
        return -1
    try:
        return libmpv.mpv_set_option_string(handle, name.encode('utf-8'), str(value).encode('utf-8'))
    except Exception:
        return -1


def send_command(handle, cmd_parts):
    if not handle or not libmpv:
        return -1
    try:
        cmd = [part.encode('utf-8') if isinstance(part, str) else part for part in cmd_parts] + [None]
        cmd_ptr = (ctypes.c_char_p * len(cmd))(*cmd)
        return libmpv.mpv_command(handle, cmd_ptr)
    except Exception:
        return -1


def wait_for_event(handle, timeout_sec):
    if not handle or not libmpv:
        return None
    try:
        event_ptr = libmpv.mpv_wait_event(handle, timeout_sec)
        if event_ptr:
            return ctypes.cast(event_ptr, ctypes.POINTER(mpv_event)).contents
    except Exception as e:
        logger.debug(f"wait_for_event 失败: {e}")
    return None


def wait_for_specific_event(handle, timeout_sec, target_events):
    import time
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            event_ptr = libmpv.mpv_wait_event(handle, 0.02)
            if event_ptr:
                event = ctypes.cast(event_ptr, ctypes.POINTER(mpv_event)).contents
                if event.event_id in target_events:
                    return event.event_id, event.error, event.data
                if event.event_id == MPV_EVENT_SHUTDOWN:
                    return MPV_EVENT_SHUTDOWN, 0, None
                if event.event_id == MPV_EVENT_NONE:
                    continue
        except Exception as e:
            logger.debug(f"wait_for_specific_event 失败: {e}")
            break
    return 0, 0, None


def observe_property(handle, reply_userdata, name, fmt):
    if not handle or not libmpv:
        return -1
    try:
        return libmpv.mpv_observe_property(handle, reply_userdata, name.encode('utf-8'), fmt)
    except Exception:
        return -1


_callback_refs = []
_callback_refs_lock = threading.Lock()
_MAX_CALLBACK_REFS = 16


def set_wakeup_callback(handle, callback, data):
    if not handle or not libmpv:
        return
    try:
        with _callback_refs_lock:
            _callback_refs.append(callback)
            if len(_callback_refs) > _MAX_CALLBACK_REFS:
                _callback_refs[:] = _callback_refs[-_MAX_CALLBACK_REFS:]
        libmpv.mpv_set_wakeup_callback(handle, callback, data)
    except Exception as e:
        logger.debug(f"set_wakeup_callback 失败: {e}")


# 取值必须与 mpv 的 include/mpv/render.h 中 mpv_render_param_type 完全一致。
# 历史实现漏掉了 OPENGL_INIT_PARAMS，并且 OPENGL_FBO 之后的编号整体少了 1，
# 结果 macOS 上既创建不出 render context（-4 INVALID_PARAMETER），
# 渲染时的 FBO/FLIP_Y 也被 mpv 按错误的类型解析。
MPV_RENDER_API_TYPE_OPENGL = b'opengl'
MPV_RENDER_PARAM_INVALID = 0
MPV_RENDER_PARAM_API_TYPE = 1
MPV_RENDER_PARAM_OPENGL_INIT_PARAMS = 2
MPV_RENDER_PARAM_OPENGL_FBO = 3
MPV_RENDER_PARAM_FLIP_Y = 4
MPV_RENDER_PARAM_DEPTH = 5
MPV_RENDER_PARAM_ADVANCED_CONTROL = 10
MPV_RENDER_PARAM_BLOCK_FOR_TARGET_TIME = 12
MPV_RENDER_PARAM_SKIP_RENDERING = 13


class mpv_opengl_init_params(ctypes.Structure):
    """OpenGL 后端创建 render context 时的必需参数。

    get_proc_address 不能为空，否则 mpv_render_context_create 直接返回
    MPV_ERROR_INVALID_PARAMETER(-4)，vo=libmpv 随后报 "No render context set."。
    """
    _fields_ = [
        ('get_proc_address', ctypes.c_void_p),
        ('get_proc_address_ctx', ctypes.c_void_p),
        ('extra_exts', ctypes.c_char_p),
    ]


class mpv_opengl_fbo(ctypes.Structure):
    _fields_ = [
        ('fbo', ctypes.c_int),
        ('w', ctypes.c_int),
        ('h', ctypes.c_int),
        ('internal_format', ctypes.c_int),
    ]


class mpv_render_param(ctypes.Structure):
    _fields_ = [
        ('type', ctypes.c_int),
        ('data', ctypes.c_void_p),
    ]


_RENDER_CB_REFS = []
_render_cb_refs_lock = threading.Lock()


def init_render_api():
    if not libmpv:
        return False
    try:
        libmpv.mpv_render_context_create.restype = ctypes.c_int
        libmpv.mpv_render_context_create.argtypes = [
            ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.POINTER(mpv_render_param)
        ]
        libmpv.mpv_render_context_set_parameter.restype = ctypes.c_int
        libmpv.mpv_render_context_set_parameter.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(mpv_render_param)
        ]
        libmpv.mpv_render_context_render.restype = ctypes.c_int
        libmpv.mpv_render_context_render.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(mpv_render_param)
        ]
        libmpv.mpv_render_context_report_swap.restype = None
        libmpv.mpv_render_context_report_swap.argtypes = [ctypes.c_void_p]
        libmpv.mpv_render_context_free.restype = None
        libmpv.mpv_render_context_free.argtypes = [ctypes.c_void_p]
        libmpv.mpv_render_context_set_update_callback.restype = None
        libmpv.mpv_render_context_set_update_callback.argtypes = [
            ctypes.c_void_p,
            ctypes.CFUNCTYPE(None, ctypes.c_void_p),
            ctypes.c_void_p,
        ]
        return True
    except Exception as e:
        logger.error(f"初始化mpv render API失败: {e}")
        return False


def render_context_create(mpv_handle, get_proc_address=None):
    """创建 mpv render context。

    get_proc_address 是 mpv 需要回调的 GL 函数解析器（CFUNCTYPE，签名
    void *(void *ctx, const char *name)）。OpenGL 后端把它作为必需参数：
    缺失时 mpv_render_context_create 返回 -4（MPV_ERROR_INVALID_PARAMETER）。
    """
    if not libmpv or not mpv_handle:
        return None
    if get_proc_address is None:
        logger.error("缺少 get_proc_address，mpv OpenGL 后端无法创建 render context")
        return None
    try:
        # 注意：必须显式构造 ctypes 数组，不能直接传 Python list。
        # Windows Python 的 ctypes 对 list -> POINTER(struct) 做了隐式转换，
        # 但 macOS Python 严格检查类型，传 list 会抛
        # "expected LP_mpv_render_param instance instead of list"，
        # 导致 render context 创建失败、画面黑屏（仅有声）。
        init_params = mpv_opengl_init_params()
        init_params.get_proc_address = ctypes.cast(get_proc_address, ctypes.c_void_p)
        init_params.get_proc_address_ctx = ctypes.c_void_p(0)
        init_params.extra_exts = None
        params = (mpv_render_param * 3)(
            mpv_render_param(MPV_RENDER_PARAM_API_TYPE,
                             ctypes.cast(ctypes.c_char_p(MPV_RENDER_API_TYPE_OPENGL), ctypes.c_void_p)),
            mpv_render_param(MPV_RENDER_PARAM_OPENGL_INIT_PARAMS,
                             ctypes.cast(ctypes.byref(init_params), ctypes.c_void_p)),
            mpv_render_param(MPV_RENDER_PARAM_INVALID, ctypes.c_void_p(0)),
        )
        ctx = ctypes.c_void_p()
        ret = libmpv.mpv_render_context_create(ctypes.byref(ctx), mpv_handle, params)
        if ret < 0:
            logger.error(f"mpv_render_context_create失败: {ret}")
            return None
        return ctx.value
    except Exception as e:
        logger.error(f"mpv_render_context_create异常: {e}")
        return None


def render_context_render(render_ctx, fbo, width, height, flip_y=False, block_for_target_time=False):
    if not libmpv or not render_ctx:
        return -1
    try:
        gl_fbo = mpv_opengl_fbo(fbo=fbo, w=width, h=height, internal_format=0)
        flip = ctypes.c_int(1 if flip_y else 0)
        # 默认不阻塞：帧到达由 mpv update_callback 驱动，阻塞只会让 GUI 线程
        # 在暂停/低帧率直播时卡在 render 调用里。只有需要按显示时钟节流的
        # 场景才显式传 True。
        block = ctypes.c_int(1 if block_for_target_time else 0)
        # 同 render_context_create：必须用 ctypes 数组而非 list，
        # 否则 macOS Python 会因类型严格检查抛 TypeError。
        # gl_fbo / flip / block 必须保留在栈上直到 render 调用返回，
        # 因为 ctypes 数组只是引用了它们的 byref 指针。
        params = (mpv_render_param * 4)(
            mpv_render_param(MPV_RENDER_PARAM_OPENGL_FBO,
                             ctypes.cast(ctypes.byref(gl_fbo), ctypes.c_void_p)),
            mpv_render_param(MPV_RENDER_PARAM_FLIP_Y,
                             ctypes.cast(ctypes.byref(flip), ctypes.c_void_p)),
            mpv_render_param(MPV_RENDER_PARAM_BLOCK_FOR_TARGET_TIME,
                             ctypes.cast(ctypes.byref(block), ctypes.c_void_p)),
            mpv_render_param(MPV_RENDER_PARAM_INVALID, ctypes.c_void_p(0)),
        )
        return libmpv.mpv_render_context_render(render_ctx, params)
    except Exception as e:
        logger.error(f"mpv_render_context_render异常: {e}")
        return -1


def render_context_report_swap(render_ctx):
    if libmpv and render_ctx:
        try:
            libmpv.mpv_render_context_report_swap(render_ctx)
        except Exception as e:
            logger.debug(f"render_context_report_swap: {e}")


def render_context_set_update_callback(render_ctx, callback, user_data=None):
    if not libmpv or not render_ctx:
        return
    try:
        with _render_cb_refs_lock:
            _RENDER_CB_REFS.append(callback)
            if len(_RENDER_CB_REFS) > _MAX_CALLBACK_REFS:
                _RENDER_CB_REFS[:] = _RENDER_CB_REFS[-_MAX_CALLBACK_REFS:]
        libmpv.mpv_render_context_set_update_callback(render_ctx, callback, user_data or ctypes.c_void_p(0))
    except Exception as e:
        logger.error(f"mpv_render_context_set_update_callback异常: {e}")


def render_context_free(render_ctx):
    if libmpv and render_ctx:
        try:
            libmpv.mpv_render_context_free(render_ctx)
        except Exception as e:
            logger.debug(f"render_context_free: {e}")
