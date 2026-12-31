#!/usr/bin/env python3
"""
GuangYu 打包脚本
使用 PyInstaller 将项目打包为可执行文件
支持 Windows (.exe) 和 macOS (.app)
"""

import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path


def _download(url, dest, expected_sha256):
    """下载文件并强制校验 SHA256。

    先写入 .part 临时文件，校验通过后才原子替换目标文件，
    避免下载中断留下半截文件被后续步骤误用。
    """
    if not expected_sha256:
        print("错误: 下载校验失败：未提供预期 SHA256，拒绝使用未校验的二进制")
        sys.exit(1)
    dest_path = Path(dest)
    part_path = dest_path.with_name(dest_path.name + ".part")
    print(f"下载: {url}")
    print(f"保存到: {dest}")
    part_path.unlink(missing_ok=True)
    try:
        urllib.request.urlretrieve(url, str(part_path))
        actual_hash = hashlib.sha256(part_path.read_bytes()).hexdigest()
        print(f"SHA256: {actual_hash}")
        if actual_hash.lower() != expected_sha256.lower():
            print(f"错误: SHA256 校验失败！期望: {expected_sha256[:16]}... 实际: {actual_hash[:16]}...")
            part_path.unlink(missing_ok=True)
            sys.exit(1)
        os.replace(part_path, dest_path)
    finally:
        part_path.unlink(missing_ok=True)
    print("SHA256 校验通过")
    print(f"下载完成: {dest}")


def _run(cmd, **kwargs):
    print(f"执行: {' '.join(cmd) if isinstance(cmd, list) else cmd}")
    return subprocess.run(cmd, **kwargs)


PROJECT_ROOT = Path(__file__).parent

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.version import APP_NAME, CURRENT_VERSION  # noqa: E402

IS_WINDOWS = sys.platform == 'win32'
IS_MACOS = sys.platform == 'darwin'
IS_LINUX = sys.platform.startswith('linux')

BUNDLE_ID = "com.iptv-scanner-editor-pro.app"

DATA_SEP = ';' if IS_WINDOWS else ':'

# 构建先写入 dist.new，成功后再替换 dist：
# 构建失败或中断时不会破坏已有的 dist/ 产物，可随时回退。
DIST_DIR = PROJECT_ROOT / "dist"
DIST_STAGING = PROJECT_ROOT / "dist.new"
DIST_PREVIOUS = PROJECT_ROOT / "dist.prev"

_PNG_ICON = PROJECT_ROOT / "resources" / "logo.png"
ICO_ICON = PROJECT_ROOT / "resources" / "logo.ico"

# 需要打包进产物的数据目录。shaders/ 缺失会导致所有 GLSL 预设静默失效，
# themes/ 是配色单一真源（palette.json），skins/ 是皮肤包（skin.json/QSS/资源），
# 缺失会回退内置 classic 但用户装的皮肤无法加载。
DATA_DIRS = ["mpv", "ffmpeg", "resources", "i18n", "shaders", "themes", "skins"]

# macOS 上不交给 PyInstaller 的运行时目录，改由 _install_macos_runtime_libs()
# 在打包完成后整目录放进 Contents/Frameworks/。原因见 _macos_data_args()。
MACOS_RUNTIME_LIB_DIRS = ("mpv", "ffmpeg")

# macOS 上不需要随包分发的依赖前缀（系统库）
_MACOS_SYSTEM_DEP_PREFIXES = ("/usr/lib/", "/System/", "/Library/Apple/")

# FFmpeg 系符号前缀，用于校验每个 dylib 需要的符号能否在自身目录里找到定义
FFMPEG_SYMBOL_PREFIXES = (
    "_av_", "_avpriv_", "_avcodec_", "_avformat_", "_avfilter_", "_avdevice_",
    "_avutil_", "_sws_", "_swr_",
)

# 许可证与第三方声明：GPL 要求随二进制分发附带许可证文本，缺失时不阻断构建但会告警。
DATA_FILES = ["LICENSE", "THIRD-PARTY-NOTICES"]


HIDDEN_IMPORTS = [
    "PySide6.QtNetwork",
    "PySide6.QtWidgets",
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "numpy",
    "requests",
    "aiohttp",
    "asyncio",
    "utils.platform_utils",
    "controllers",
    "controllers.catchup_controller",
    "controllers.channel_controller",
    "controllers.epg_controller",
    "controllers.epg_reminder_controller",
    "controllers.event_handler",
    "controllers.favorites_controller",
    "controllers.main_window_protocol",
    "controllers.media_controller",
    "controllers.multi_screen_controller",
    "controllers.pip_controller",
    "controllers.playback_controller",
    "controllers.playback_settings_controller",
    "controllers.progress_controller",
    "controllers.screensaver_controller",
    "controllers.settings_file_ops",
    "controllers.skip_intro_outro_controller",
    "controllers.subscription_controller",
    "controllers.subscription_ui_controller",
    "controllers.ui_controller",
    "controllers.update_controller",
    "controllers.window_controller",
    "mixins",
    "mixins.context_mixin",
    "mixins.app_services_mixin",
    "mixins.channel_browser_mixin",
    "mixins.window_shell_mixin",
    "mixins.playback_view_mixin",
    "mixins.dock_panel_mixin",
    "core",
    "core.application_state",
    "core.config_manager",
    "core.language_manager",
    "core.log_manager",
    "core.panel_visibility",
    "core.play_state",
    "core.subscription_manager",
    "core.version",
    "models",
    "models.channel_mappings",
    "models.channel_model",
    "services",
    "services.channel_classifier",
    "services.channel_cleaner",
    "services.channel_rules",
    "services.channel_rules_snapshot",
    "services.channel_rating_service",
    "services.channel_quick_jump_service",
    "services.channel_dedup_service",
    "services.stream_quality_scorer",
    "services.epg_matcher",
    "services.epg_reminder_service",
    "services.epg_search_service",
    "services.favorites_service",
    "services.lan_sync",
    "services.lan_sync.hlc",
    "services.lan_sync.crypto",
    "services.lan_sync.identity",
    "services.lan_sync.peers",
    "services.lan_sync.store",
    "services.lan_sync.engine",
    "services.lan_sync.discovery",
    "services.lan_sync.server",
    "services.lan_sync.client",
    "services.lan_sync.manager",
    "services.sync_service",
    "services.fcc_service",
    "services.logo_cache_service",
    "services.logo_index",
    "services.logo_index_snapshot",
    "services.logo_matcher",
    "services.logo_resolver",
    "services.loopback_spectrum_service",
    "services.m3u_parser",
    "services.mpv_common",
    "services.mpv_gl_widget",
    "services.mpv_player_service",
    "services.ffprobe_validator_service",
    "services.mpv_validator_service",
    "services.scanner_service",
    "services.thumbnail_service",
    "services.music_library",
    "services.music_cover_service",
    "services.recording_capture",
    "services.recording_planner",
    "services.recording_service",
    "services.recording_storage",
    "services.url_parser_service",
    "server",
    "server.app",
    "server.routes",
    "ui",
    "ui.dialogs",
    "ui.dialogs.about_dialog",
    "ui.dialogs.epg_timeline_dialog",
    "ui.dialogs.file_association_dialog",
    "ui.dialogs.mapping_manager_dialog",
    "ui.dialogs.scan_channel_dialog",
    "ui.dialogs.reminder_popup",
    "ui.dialogs.reminder_manager_dialog",
    "ui.dialogs.unified_search_dialog",
    "ui.dialogs.video_open_dialog",
    "ui.dialogs.subtitle_style_dialog",
    "ui.dialogs.video_eq_dialog",
    "ui.dialogs.audio_eq_dialog",
    "ui.dialogs.playback_queue_dialog",
    "ui.dialogs.recording_schedule_dialog",
    "ui.dialogs.recording_tasks_dialog",
    "ui.dialogs.resume_position_dialog",
    "ui.dialogs.music_library_dialog",
    "ui.dialogs.burst_screenshot_dialog",
    "ui.dialogs.bookmark_dialog",
    "ui.dialogs.av_sync_dialog",
    "ui.dialogs.stream_quality_dialog",
    "ui.dialogs.media_properties_dialog",
    "ui.dialogs.video_3d_dialog",
    "controllers.file_queue_controller",
    "controllers.resume_playback_controller",
    "controllers.bookmark_controller",
    "controllers.recording_controller",
    "services.subtitle_download_service",
    "ui.epg_timeline_widget",
    "ui.floating_dialog",
    "ui.multi_screen_widget",
    "ui.menu_proxy_style",
    "ui.cache_progress_slider",
    "ui.channel_transition_overlay",
    "ui.styles",
    "ui.theme_manager",
    "utils",
    "utils.config_notifier",
    "utils.error_handler",
    "utils.general_utils",
    "utils.gpu_caps",
    "utils.hdr_detect",
    "utils.logging_helper",
    "utils.mac_blur_helper",
    "utils.numpy_compat",
    "utils.progress_manager",
    "utils.resource_cleaner",
    "utils.scan_state_manager",
    "utils.singleton",
    "utils.thread_safety",
]

# 需要完整收集的包（含 C 扩展、数据文件、子模块）。
# numpy 仅用 --hidden-import 不够，其 C 扩展（如 _multiarray_umath）必须用 --collect-all 才能正确打包，
# 否则用户运行时报 "Importing the numpy C-extensions failed"。
COLLECT_ALL = [
    "numpy",
]

# 不随包分发的模块。Pillow 的 hook 会把所有 ImagePlugin 收进产物，其中 AVIF
# 解码插件（_avif）单个约 8 MB，是本程序唯一用不到的大扩展：代码只用
# PNG/JPEG/GIF/WebP 处理截图、封面和 GIF。该插件在部分 Windows 机器上会被
# 安全软件当作可疑载荷拦截，表现为 onefile 引导器解压该条目失败：
# "Failed to extract PIL\_avif.cp311-win_amd64.pyd: decompression resulted in
# return code -1"，此时 Python 尚未启动，程序无法自行降级。直接不打包。
EXCLUDED_MODULES = [
    "PIL._avif",
    "PIL.AvifImagePlugin",
]


def _log_environment():
    print(f"当前 Python 版本: {sys.version}")
    print(f"当前工作目录: {os.getcwd()}")
    print(f"当前平台: {sys.platform}")
    print(f"项目根目录: {PROJECT_ROOT}")


def _check_pyinstaller():
    try:
        import PyInstaller
    except ImportError:
        print("错误: PyInstaller 未安装，请运行: pip install -r requirements.txt")
        sys.exit(1)
    print(f"PyInstaller 版本: {PyInstaller.__version__}")


def _macos_data_args():
    """macOS --add-data 清单：mpv/ 与 ffmpeg/ 不交给 PyInstaller。

    这两个目录各带一套 FFmpeg，且同名（libavfilter.12.dylib 等）。PyInstaller
    会把 Mach-O 数据文件重新归类为二进制，对它们做依赖分析并把 @rpath 依赖
    按文件名收进 Contents/Frameworks 根目录，同时把每个库的 LC_RPATH 改写成
    @loader_path/..；两套同名库在根目录互相覆盖，libmpv 就会加载到 ffprobe
    那一套 FFmpeg，运行时报 Symbol not found。
    因此这两个目录改由 _install_macos_runtime_libs() 在打包后原样放入，
    并把依赖固定为同目录 @loader_path 解析。
    """
    args = []
    for name in DATA_DIRS:
        if name in MACOS_RUNTIME_LIB_DIRS:
            continue
        src = PROJECT_ROOT / name
        if not src.exists():
            print(f"错误: 缺少打包资源目录: {src}")
            sys.exit(1)
        args.extend(["--add-data", f"{src}{DATA_SEP}{name}"])
    args.extend(_license_data_args())
    return args


def _windows_data_args():
    """Windows --add-data 清单：ffmpeg 目录只保留 ffmpeg.exe/ffprobe.exe。

    全仓库 Python 代码没有 ffplay 引用，整目录打包会让每次下载和更新都多背
    几十 MB；mpv 目录里的 *.dll.a 是导入库，运行期也不需要。
    """
    staging_root = PROJECT_ROOT / "build" / "windows-data"
    if staging_root.exists():
        shutil.rmtree(staging_root)

    def _ignore(dir_path, names):
        base = Path(dir_path).name
        ignored = []
        for name in names:
            if name.endswith(".dll.a"):
                ignored.append(name)
            elif base == "ffmpeg" and name not in ("ffmpeg.exe", "ffprobe.exe"):
                ignored.append(name)
        return ignored

    args = []
    for name in DATA_DIRS:
        src = PROJECT_ROOT / name
        if not src.exists():
            print(f"错误: 缺少打包资源目录: {src}")
            sys.exit(1)
        dest = staging_root / name
        shutil.copytree(src, dest, ignore=_ignore)
        args.extend(["--add-data", f"{dest}{DATA_SEP}{name}"])
    args.extend(_license_data_args())
    return args


def _license_data_args():
    """许可证与第三方声明的 --add-data 参数（所有平台共用）。"""
    args = []
    for name in DATA_FILES:
        src = PROJECT_ROOT / name
        if not src.exists():
            print(f"警告: 缺少许可证文件，产物将不带许可证文本: {src}")
            continue
        args.extend(["--add-data", f"{src}{DATA_SEP}."])
    return args


def _copy_license_files(dest_dir):
    """把 LICENSE 与 THIRD-PARTY-NOTICES 复制到发行目录（GPL 合规附件）。"""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    for name in DATA_FILES:
        src = PROJECT_ROOT / name
        if not src.exists():
            print(f"警告: 缺少许可证文件，跳过复制: {src}")
            continue
        shutil.copy2(str(src), str(dest_dir / name))
    print(f"许可证文件已复制: {dest_dir}")


def _hidden_import_args():
    args = []
    for imp in HIDDEN_IMPORTS:
        args.extend(["--hidden-import", imp])
    for pkg in COLLECT_ALL:
        args.extend(["--collect-all", pkg])
    for module in EXCLUDED_MODULES:
        args.extend(["--exclude-module", module])
    if IS_WINDOWS:
        # 屏保实时频谱用 importlib 动态导入 pyaudiowpatch，PyInstaller 静态分析
        # 看不到。其 C 扩展是 site-packages 顶层的 _portaudiowpatch（PortAudio
        # 静态链接进该 .pyd），必须一并声明，否则产物启动后无法采集。
        for imp in ("pyaudiowpatch", "_portaudiowpatch"):
            args.extend(["--hidden-import", imp])
    return args


def _pyinstaller_base(onefile: bool):
    """所有平台共用的 PyInstaller 参数。

    产物先写入 dist.new；只有构建成功后才提升为 dist/，
    因此构建中断不会破坏上一次可用的发布产物。
    """
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--name", APP_NAME,
        "--distpath", str(DIST_STAGING),
        "--workpath", str(PROJECT_ROOT / "build"),
    ]
    if onefile:
        cmd.append("--onefile")
    return cmd


def _macos_icns_path():
    """构建前从 AppIcon.iconset 生成 .icns，供 --icon 与 .app 内图标使用。"""
    iconset = PROJECT_ROOT / "resources" / "AppIcon.iconset"
    if not iconset.is_dir():
        print("警告: resources/AppIcon.iconset 不存在，macOS 将使用默认图标")
        return None
    out_dir = PROJECT_ROOT / "build"
    out_dir.mkdir(parents=True, exist_ok=True)
    icns = out_dir / "logo.icns"
    try:
        subprocess.run(
            ["iconutil", "-c", "icns", "-o", str(icns), str(iconset)],
            check=True, timeout=60,
        )
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        print(f"错误: 生成 macOS 图标失败（iconutil）: {e}")
        sys.exit(1)
    print(f"macOS 图标已生成: {icns}")
    return icns


def _staging_output_path():
    if IS_MACOS:
        return DIST_STAGING / f"{APP_NAME}.app"
    if IS_WINDOWS:
        return DIST_STAGING / f"{APP_NAME}.exe"
    return DIST_STAGING / APP_NAME


def _fail_build(message):
    print(f"错误: {message}")
    if DIST_STAGING.exists():
        shutil.rmtree(DIST_STAGING, ignore_errors=True)
    sys.exit(1)


def _promote_staging():
    """把 dist.new 提升为 dist/，上一版保留在 dist.prev/ 便于回退。"""
    if DIST_PREVIOUS.exists():
        shutil.rmtree(DIST_PREVIOUS)
    if DIST_DIR.exists():
        DIST_DIR.rename(DIST_PREVIOUS)
        print(f"旧产物已备份到: {DIST_PREVIOUS}")
    DIST_STAGING.rename(DIST_DIR)
    print(f"新产物已就位: {DIST_DIR}")


# onefile 引导器启动时会逐条解压内嵌 CArchive；任意一条 zlib 流损坏，用户端
# 都会在进入 Python 之前弹 "Failed to extract ... decompression resulted in
# return code -1" 并退出。这里在交付前把每条都真正解压一遍，坏包不 promote。
FORBIDDEN_PACKAGE_PREFIXES = ("PIL/_avif",)


def _verify_onefile_archive(exe_path):
    """校验 onefile 产物的内嵌归档，返回问题列表（空列表表示通过）。

    除了逐条解压，还会确认已排除的 AVIF 插件确实不在包里，避免 hook 或依赖
    变化又把它带回来。
    """
    try:
        from PyInstaller.archive.readers import CArchiveReader
        reader = CArchiveReader(str(exe_path))
    except Exception as e:
        return [f"无法读取 onefile 归档: {e}"]

    if not reader.toc:
        return ["onefile 归档为空"]

    problems = []
    for name in reader.toc:
        normalized = name.replace("\\", "/")
        if normalized.startswith(FORBIDDEN_PACKAGE_PREFIXES):
            problems.append(f"归档仍包含已排除的 AVIF 扩展: {name}")
            continue
        try:
            reader.extract(name)
        except Exception as e:
            problems.append(f"条目无法解压 {name}: {e}")
    return problems


def _verify_windows_package(exe_path):
    """Windows onefile 交付前自检：归档完整且不含已排除模块。"""
    print("=== 校验 onefile 内嵌归档 ===")
    problems = _verify_onefile_archive(exe_path)
    if problems:
        for problem in problems:
            print(f"::error::{problem}")
        _fail_build(f"Windows 包内嵌归档校验失败，共 {len(problems)} 处问题")
    print("校验通过: 内嵌条目均可解压，且未包含已排除的 AVIF 插件")


def _find_macos_libmpv():
    search_paths = [
        Path("/opt/homebrew/lib/libmpv.2.dylib"),
        Path("/usr/local/lib/libmpv.2.dylib"),
    ]
    for p in search_paths:
        if p.exists():
            return p
    try:
        result = _run(["brew", "--prefix", "mpv"], capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            brew_prefix = result.stdout.strip()
            candidate = Path(brew_prefix) / "lib" / "libmpv.2.dylib"
            if candidate.exists():
                return candidate
    except Exception:
        pass
    return None


def _find_libxcb_cursor():
    """查找系统中的 libxcb-cursor.so.0

    Qt6 的 xcb 平台插件依赖此库，PyInstaller 不会自动收集系统库，
    因此需要手动查找并打包，避免用户在 Ubuntu 22.04+/Debian 12+ 等
    未预装 libxcb-cursor0 的系统上无法启动应用。
    """
    # 1. 通过 ldconfig 缓存查找（最可靠，能解析符号链接的真实路径）
    try:
        result = _run(["ldconfig", "-p"], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                if "libxcb-cursor.so.0" in line:
                    parts = line.strip().split("=>")
                    if len(parts) == 2:
                        p = parts[1].strip()
                        if p and os.path.exists(p):
                            return p
    except Exception:
        pass

    # 2. 按架构在常见系统目录中查找
    machine = os.uname().machine if hasattr(os, "uname") else ""
    arch_dirs = []
    if machine == "aarch64":
        arch_dirs = ["/usr/lib/aarch64-linux-gnu/", "/usr/lib64/", "/lib/aarch64-linux-gnu/"]
    elif machine == "x86_64":
        arch_dirs = ["/usr/lib/x86_64-linux-gnu/", "/usr/lib64/", "/lib/x86_64-linux-gnu/"]
    arch_dirs.extend(["/usr/local/lib/", "/usr/lib/", "/lib/"])

    for d in arch_dirs:
        p = os.path.join(d, "libxcb-cursor.so.0")
        if os.path.exists(p):
            return p

    return None


def _verify_libmpv_cocoa(dylib_path):
    result = _run(["nm", "-gU", str(dylib_path)], capture_output=True, text=True)
    if result.returncode == 0 and 'cocoa' in result.stdout.lower():
        print("  cocoa GPU context 支持: 已确认")
        return True
    print("  警告: 未检测到cocoa GPU context支持，macOS下可能无法显示视频")
    return False


def _fix_dylib_install_name(dylib_path):
    try:
        result = _run(["otool", "-L", str(dylib_path)], capture_output=True, text=True)
        if result.returncode != 0:
            return
        needs_fix = False
        for line in result.stdout.splitlines():
            if '/usr/local/' in line or '/opt/homebrew/' in line:
                needs_fix = True
                break
        if not needs_fix:
            return
        print("  修复dylib引用路径为@rpath...")
        _run(["install_name_tool", "-id", "@rpath/libmpv.2.dylib", str(dylib_path)])
        for old_prefix in ["/usr/local/lib/", "/opt/homebrew/lib/"]:
            _run(["install_name_tool", "-change", f"{old_prefix}libmpv.2.dylib",
                  "@rpath/libmpv.2.dylib", str(dylib_path)])
        # arm64 要求动态库必须有有效签名；install_name_tool 改写
        # LC_ID_DYLIB / LC_LOAD_DYLIB 后原签名立即失效，不重签会被内核拒绝加载。
        sign = _run(["codesign", "--force", "--sign", "-", str(dylib_path)],
                    capture_output=True, text=True)
        if sign.returncode != 0:
            print(f"  警告: install_name 修复后 ad-hoc 重签名失败: {sign.stderr.strip()}")
        else:
            print("  dylib 已 ad-hoc 重签名")
    except Exception as e:
        print(f"  修复dylib引用路径失败: {e}")


def _macos_ffprobe_has_homebrew_refs(ffprobe_path):
    result = _run(["otool", "-L", str(ffprobe_path)], capture_output=True, text=True)
    if result.returncode != 0:
        # 检查失败时不能当作“依赖已可移植”，否则会静默产出不可执行的包
        print(f"警告: otool 检查 ffprobe 失败，按仍需打包依赖处理: {result.stderr.strip()}")
        return True
    return any(
        "/opt/homebrew/" in line or "/usr/local/" in line or "/opt/local/" in line
        for line in result.stdout.splitlines()
    )


def _bundle_macos_ffprobe(ffprobe_path, ffmpeg_dir):
    """把 ffprobe 依赖的 Homebrew dylib 收进包内并改写为相对路径。

    只复制 /opt/homebrew/bin/ffprobe 不够：它链接的 libav* 在用户机上不存在，
    发布包里的 ffprobe 会直接启动失败。dylibbundler 把依赖拷进 ffmpeg/ 并
    改写为 @executable_path，随后对改动过的二进制做 ad-hoc 重签。
    """
    ffprobe_path = Path(ffprobe_path)
    ffmpeg_dir = Path(ffmpeg_dir)
    ffmpeg_dir.mkdir(parents=True, exist_ok=True)

    if not ffprobe_path.is_file():
        print(f"错误: ffprobe 不存在，无法打包: {ffprobe_path}")
        sys.exit(1)
    os.chmod(ffprobe_path, 0o755)

    if not _macos_ffprobe_has_homebrew_refs(ffprobe_path):
        print(f"ffprobe 依赖检查通过（无 Homebrew 绝对路径）: {ffprobe_path}")
        return

    bundler = shutil.which("dylibbundler")
    if not bundler:
        print("错误: ffprobe 仍链接 Homebrew 动态库，但未安装 dylibbundler")
        print("  请执行: brew install dylibbundler 后重试")
        sys.exit(1)

    prefix = "@executable_path/../Resources/ffmpeg/"
    # dylibbundler 的 -od 会 rm -r 整个输出目录；被处理的二进制如果就在该目录里，
    # 会被一并删掉，处理结束再 chmod 就报 No such file or directory。
    # 这里在独立临时目录处理副本，输出目录只用来收依赖，并用 -cd -of 保留已有文件。
    with tempfile.TemporaryDirectory(prefix="guangyu-ffprobe-") as tmp_dir:
        staged = Path(tmp_dir) / "ffprobe"
        shutil.copy2(ffprobe_path, staged)
        os.chmod(staged, 0o755)
        result = _run(
            [bundler, "-cd", "-of", "-b", "-x", str(staged),
             "-d", str(ffmpeg_dir), "-p", prefix],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            print("错误: dylibbundler 处理 ffprobe 失败")
            print(f"  命令: {bundler} -cd -of -b -x {staged} -d {ffmpeg_dir} -p {prefix}")
            print(f"  stdout: {result.stdout.strip()}")
            print(f"  stderr: {result.stderr.strip()}")
            sys.exit(1)
        if not staged.is_file():
            print("错误: dylibbundler 处理结束后未找到 ffprobe 副本，无法产出发布包")
            sys.exit(1)
        shutil.copy2(staged, ffprobe_path)

    os.chmod(ffprobe_path, 0o755)

    for lib in sorted(ffmpeg_dir.glob("*.dylib")):
        sign = _run(["codesign", "--force", "--sign", "-", str(lib)],
                    capture_output=True, text=True)
        if sign.returncode != 0:
            print(f"错误: dylib 重签名失败 {lib.name}: {sign.stderr.strip()}")
            sys.exit(1)
    sign = _run(["codesign", "--force", "--sign", "-", str(ffprobe_path)],
                capture_output=True, text=True)
    if sign.returncode != 0:
        print(f"错误: ffprobe 重签名失败: {sign.stderr.strip()}")
        sys.exit(1)

    if not ffprobe_path.is_file() or not os.access(ffprobe_path, os.X_OK):
        print(f"错误: ffprobe 处理后不存在或不可执行: {ffprobe_path}")
        sys.exit(1)

    if _macos_ffprobe_has_homebrew_refs(ffprobe_path):
        result = _run(["otool", "-L", str(ffprobe_path)], capture_output=True, text=True)
        print("错误: ffprobe 仍包含 Homebrew 绝对路径，发布包在用户机上会加载失败:")
        print(result.stdout)
        sys.exit(1)
    print(f"ffprobe 依赖已打包并重写路径: {ffprobe_path}")


def prepare_macos_dependencies():
    mpv_dir = PROJECT_ROOT / "mpv"
    mpv_dir.mkdir(exist_ok=True)
    dylib_dest = mpv_dir / "libmpv.2.dylib"

    if dylib_dest.exists():
        print(f"libmpv.2.dylib 已就绪: {dylib_dest}")
        _verify_libmpv_cocoa(dylib_dest)
        _fix_dylib_install_name(dylib_dest)
    else:
        src = _find_macos_libmpv()
        if src:
            shutil.copy2(src, dylib_dest)
            print(f"libmpv.2.dylib 已从 {src} 复制到 {dylib_dest}")
            _verify_libmpv_cocoa(dylib_dest)
            _fix_dylib_install_name(dylib_dest)
        else:
            print("错误: 未找到 libmpv.2.dylib")
            print("  请先安装: brew install mpv")
            print("  或手动放置到: mpv/libmpv.2.dylib")
            sys.exit(1)

    ffmpeg_dir = PROJECT_ROOT / "ffmpeg"
    ffmpeg_dir.mkdir(exist_ok=True)
    ffprobe_dest = ffmpeg_dir / "ffprobe"

    if not ffprobe_dest.exists():
        ffprobe_found = False
        for src in [
            Path("/opt/homebrew/bin/ffprobe"),
            Path("/usr/local/bin/ffprobe"),
        ]:
            if src.exists():
                # Homebrew 的 bin/ffprobe 是指向 Cellar 的符号链接，先解引用再复制，
                # 避免后续按链接路径处理时指向不存在的目标。
                real_src = src.resolve()
                shutil.copy2(real_src, ffprobe_dest)
                os.chmod(ffprobe_dest, 0o755)
                print(f"ffprobe 已从 {real_src} 复制到 {ffprobe_dest}")
                ffprobe_found = True
                break

        if not ffprobe_found:
            result = _run(["which", "ffprobe"], capture_output=True, text=True)
            if result.returncode == 0 and result.stdout.strip():
                src = Path(result.stdout.strip()).resolve()
                shutil.copy2(src, ffprobe_dest)
                os.chmod(ffprobe_dest, 0o755)
                print(f"ffprobe 已从 {src} 复制到 {ffprobe_dest}")
                ffprobe_found = True

        if not ffprobe_found:
            import platform
            mac_arch = platform.machine()
            if mac_arch == 'arm64':
                ffprobe_url = "https://www.osxexperts.net/ffprobe81arm.zip"
            else:
                ffprobe_url = "https://www.osxexperts.net/ffprobe80intel.zip"

            expected_hash = os.environ.get("FFPROBE_SHA256", "").strip()
            if not expected_hash:
                print("错误: 本机未安装 ffprobe，且未配置 FFPROBE_SHA256")
                print("  为避免引入未经校验的第三方二进制，构建已中止。")
                print("  处理方式（任选其一）:")
                print("    1) brew install ffmpeg")
                print("    2) 手动把 ffprobe 放到 ffmpeg/ffprobe")
                print("    3) 首次人工下载后执行 shasum -a 256，再用 FFPROBE_SHA256=<hash> 重跑构建")
                sys.exit(1)

            zip_path = PROJECT_ROOT / "_ffprobe_download.zip"
            try:
                _download(ffprobe_url, str(zip_path), expected_hash)
                extract_dir = PROJECT_ROOT / "_ffprobe_extract"
                extract_dir.mkdir(exist_ok=True)
                _run(["unzip", "-o", str(zip_path), "-d", str(extract_dir)], check=True)
                extracted = list(extract_dir.rglob("ffprobe"))
                if extracted:
                    shutil.copy2(extracted[0], ffprobe_dest)
                    os.chmod(ffprobe_dest, 0o755)
                    print(f"ffprobe 已下载并放置到: {ffprobe_dest}")
                else:
                    print("错误: 下载的 zip 中未找到 ffprobe")
                    sys.exit(1)
            finally:
                for p in [zip_path, PROJECT_ROOT / "_ffprobe_extract"]:
                    if p.exists():
                        if p.is_dir():
                            shutil.rmtree(p)
                        else:
                            p.unlink()
    else:
        print(f"ffprobe 已就绪: {ffprobe_dest}")

    _bundle_macos_ffprobe(ffprobe_dest, ffmpeg_dir)


def prepare_windows_dependencies():
    mpv_dir = PROJECT_ROOT / "mpv"
    if not (mpv_dir / "libmpv-2.dll").exists():
        print("错误: 未找到 mpv/libmpv-2.dll，请手动放置到 mpv/ 目录")
        sys.exit(1)
    print(f"libmpv-2.dll 已就绪: {mpv_dir / 'libmpv-2.dll'}")

    ffmpeg_dir = PROJECT_ROOT / "ffmpeg"
    if not (ffmpeg_dir / "ffprobe.exe").exists():
        print("错误: 未找到 ffmpeg/ffprobe.exe，请手动放置到 ffmpeg/ 目录")
        sys.exit(1)
    print(f"ffprobe.exe 已就绪: {ffmpeg_dir / 'ffprobe.exe'}")


def build_macos():
    prepare_macos_dependencies()
    cmd = _pyinstaller_base(onefile=False)
    cmd.extend([
        "--windowed",
        "--osx-bundle-identifier", BUNDLE_ID,
        # mac 专有模块是运行时按需 import 的，PyInstaller 静态分析看不到
        "--hidden-import", "objc",
        "--hidden-import", "AppKit",
    ])
    icns = _macos_icns_path()
    if icns:
        cmd.extend(["--icon", str(icns)])
    cmd.extend(_macos_data_args())
    cmd.extend(_hidden_import_args())
    cmd.append(str(PROJECT_ROOT / "main.py"))
    return cmd


def build_windows():
    prepare_windows_dependencies()
    cmd = _pyinstaller_base(onefile=True)
    cmd.append("--windowed")
    if ICO_ICON.exists():
        cmd.extend(["--icon", str(ICO_ICON)])
    else:
        print(f"警告: 图标不存在，跳过: {ICO_ICON}")
    cmd.extend(_windows_data_args())
    cmd.extend(_hidden_import_args())
    cmd.append(str(PROJECT_ROOT / "main.py"))
    return cmd


def _linux_missing_shared_deps(lib_path):
    """用 ldd 检查共享库未解析的依赖，返回缺失的库名列表。

    只在打包机上有 ldd 时可用；检查失败时返回空列表（不阻断构建）。
    """
    try:
        result = subprocess.run(
            ['ldd', str(lib_path)], capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.SubprocessError) as e:
        print(f"提示: 无法执行 ldd 检查 {lib_path}: {e}")
        return []
    missing = []
    for line in (result.stdout or '').splitlines():
        line = line.strip()
        if 'not found' in line:
            missing.append(line.split('=>')[0].strip())
    return missing


def prepare_linux_dependencies():
    mpv_dir = PROJECT_ROOT / "mpv"
    mpv_dir.mkdir(exist_ok=True)
    has_mpv = any((mpv_dir / name).exists() for name in ['libmpv.so.2', 'libmpv.so.1', 'libmpv.so'])
    if not has_mpv:
        # 与 Windows 分支保持一致：缺少 libmpv 时产物根本无法播放，
        # 不允许"构建成功但用户装上不能播"，必须显式失败。
        print("错误: mpv/ 目录缺少 libmpv.so*，发布包将无法播放视频")
        print("  请放置 libmpv 到 mpv/ 目录，或执行: sudo apt install libmpv-dev")
        print("  仅调试打包流程时可设置 GUANGYU_ALLOW_SYSTEM_LIBMPV=1 跳过此检查")
        if os.environ.get("GUANGYU_ALLOW_SYSTEM_LIBMPV") != "1":
            sys.exit(1)
        print("警告: 已按 GUANGYU_ALLOW_SYSTEM_LIBMPV=1 继续，产物依赖系统 libmpv")
    else:
        print(f"libmpv.so 已就绪: {mpv_dir}")
        libmpv_file = next(
            (mpv_dir / name for name in ['libmpv.so.2', 'libmpv.so.1', 'libmpv.so']
             if (mpv_dir / name).exists()),
            None,
        )
        missing = _linux_missing_shared_deps(libmpv_file) if libmpv_file else []
        if missing:
            print("错误: libmpv 依赖的共享库在打包机上未解析，用户机器上同样会加载失败:")
            for name in missing:
                print(f"  - {name}")
            print("  请在打包机安装对应运行库（或改用静态链接的 libmpv）后重试")
            if os.environ.get("GUANGYU_ALLOW_SYSTEM_LIBMPV") != "1":
                sys.exit(1)
            print("警告: 已按 GUANGYU_ALLOW_SYSTEM_LIBMPV=1 继续，产物可能无法加载 libmpv")
        else:
            print("libmpv 依赖检查通过（ldd 无未解析项）")

    ffmpeg_dir = PROJECT_ROOT / "ffmpeg"
    ffmpeg_dir.mkdir(exist_ok=True)
    ffprobe_path = ffmpeg_dir / "ffprobe"
    if not ffprobe_path.exists():
        print("错误: 未找到 ffmpeg/ffprobe，请手动放置到 ffmpeg/ 目录")
        print("  或执行: sudo apt install ffmpeg")
        sys.exit(1)
    # PyInstaller 6.x 按源文件权限复制 data 文件；缺少执行位时打包后无法调用
    try:
        ffprobe_path.chmod(ffprobe_path.stat().st_mode | 0o111)
    except OSError as e:
        print(f"警告: 无法为 ffprobe 添加执行权限: {e}")

    missing = _linux_missing_shared_deps(ffprobe_path)
    if missing:
        print("错误: ffprobe 依赖的共享库在打包机上未解析，用户机器上同样会加载失败:")
        for name in missing:
            print(f"  - {name}")
        print("  请改用静态构建的 ffprobe（CI 使用 BtbN 静态包）后重试")
        sys.exit(1)
    print(f"ffprobe 已就绪（ldd 无未解析项）: {ffprobe_path}")

    # 打包 libxcb-cursor.so.0：Qt6 的 xcb 平台插件依赖此库，
    # PyInstaller 不会自动收集系统库，需手动打包以避免用户手动安装 libxcb-cursor0
    libs_dir = PROJECT_ROOT / "libs"
    libs_dir.mkdir(exist_ok=True)
    xcb_cursor_dest = libs_dir / "libxcb-cursor.so.0"
    xcb_cursor_src = _find_libxcb_cursor()
    if xcb_cursor_src:
        shutil.copy2(xcb_cursor_src, xcb_cursor_dest)
        print(f"libxcb-cursor.so.0 已从 {xcb_cursor_src} 复制到 {xcb_cursor_dest}")
    else:
        print("错误: 未找到 libxcb-cursor.so.0，Qt 在 Ubuntu 22.04+/Debian 12+ 上可能无法启动")
        print("  请安装: sudo apt install libxcb-cursor0")
        if os.environ.get("GUANGYU_ALLOW_SYSTEM_LIBMPV") != "1":
            sys.exit(1)
        print("警告: 已按 GUANGYU_ALLOW_SYSTEM_LIBMPV=1 继续，用户需自行安装 libxcb-cursor0")


def _linux_data_args():
    """Linux 专用 --add-data 清单：剔除 mpv/ffmpeg 里的 Windows/macOS 二进制。

    仓库里这些目录同时存放各平台文件（libmpv-2.dll、ffprobe.exe 等），
    直接整目录打包会把几十 MB 的无关二进制塞进 Linux 产物。
    """
    staging_root = PROJECT_ROOT / "build" / "linux-data"
    if staging_root.exists():
        shutil.rmtree(staging_root)
    ignore = shutil.ignore_patterns("*.dll", "*.exe", "*.dylib", "*.ico")
    args = []
    for name in DATA_DIRS:
        src = PROJECT_ROOT / name
        if not src.exists():
            print(f"错误: 缺少打包资源目录: {src}")
            sys.exit(1)
        dest = staging_root / name
        shutil.copytree(src, dest, ignore=ignore)
        args.extend(["--add-data", f"{dest}{DATA_SEP}{name}"])
    args.extend(_license_data_args())
    return args


def build_linux():
    prepare_linux_dependencies()
    cmd = _pyinstaller_base(onefile=True)
    cmd.append("--windowed")
    if _PNG_ICON.exists():
        cmd.extend(["--icon", str(_PNG_ICON)])
    # 将 libxcb-cursor.so.0 打包到解压后的根目录，
    # PyInstaller 运行时会把 _MEIPASS 加入 LD_LIBRARY_PATH，Qt 的 xcb 平台插件即可找到此库
    xcb_cursor_lib = PROJECT_ROOT / "libs" / "libxcb-cursor.so.0"
    if xcb_cursor_lib.exists():
        cmd.extend(["--add-binary", f"{xcb_cursor_lib}{DATA_SEP}."])
    cmd.extend(_linux_data_args())
    cmd.extend(_hidden_import_args())
    cmd.append(str(PROJECT_ROOT / "main.py"))
    return cmd



def post_process_windows():
    """Windows 打包后处理：在 exe 同级目录创建备用 mpv/ 和 ffmpeg/ 目录。

    onefile 模式的 _MEIPASS 临时目录可能因 UPX 解压失败、杀毒软件删除、
    临时目录被清理等原因丢失 dll。find_libmpv_path() 会从 exe 同级目录的
    mpv/ 查找备用 dll，此函数确保备用 dll 就位。
    """
    dist_dir = DIST_DIR
    exe_path = dist_dir / f"{APP_NAME}.exe"
    if not exe_path.exists():
        print(f"警告: 可执行文件未找到: {exe_path}")
        return

    _copy_license_files(dist_dir)

    # 复制 libmpv-2.dll 到 dist/mpv/（备用路径，_MEIPASS 解压失败时使用）
    src_dll = PROJECT_ROOT / "mpv" / "libmpv-2.dll"
    if src_dll.exists():
        dest_mpv_dir = dist_dir / "mpv"
        dest_mpv_dir.mkdir(parents=True, exist_ok=True)
        dest_dll = dest_mpv_dir / "libmpv-2.dll"
        shutil.copy2(str(src_dll), str(dest_dll))
        print(f"备用 libmpv-2.dll 已复制: {dest_dll}")
    else:
        print("警告: mpv/libmpv-2.dll 不存在，跳过备用 dll 复制")

    # 复制 ffprobe.exe / ffmpeg.exe 到 dist/ffmpeg/（备用路径）
    dest_ffmpeg_dir = dist_dir / "ffmpeg"
    dest_ffmpeg_dir.mkdir(parents=True, exist_ok=True)
    for filename in ("ffprobe.exe", "ffmpeg.exe"):
        src = PROJECT_ROOT / "ffmpeg" / filename
        if src.exists():
            shutil.copy2(str(src), str(dest_ffmpeg_dir / filename))
            print(f"备用 {filename} 已复制: {dest_ffmpeg_dir / filename}")
        else:
            print(f"警告: ffmpeg/{filename} 不存在，跳过备用复制")


def _quiet_run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def _is_macho_file(path):
    try:
        with open(path, "rb") as f:
            magic = f.read(4)
    except OSError:
        return False
    # 64/32 位、大小端、以及 fat（Universal）头
    return magic in (
        b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe",
        b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce",
        b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf",
    )


def _macho_id(path):
    """返回 dylib 自身的 install name（LC_ID_DYLIB）；可执行文件返回 None。"""
    result = _quiet_run(["otool", "-D", str(path)])
    if result.returncode != 0:
        return None
    for line in result.stdout.splitlines()[1:]:
        line = line.strip()
        if line.startswith(("@", "/")) and not line.endswith(":"):
            return line
    return None


def _macho_deps(path):
    """返回 otool -L 列出的依赖，跳过文件自身 install name 那一行。

    dylib 的 otool -L 会把自身 LC_ID_DYLIB 列在首行，它不是依赖。误当成依赖时
    校验会要求它也必须是 @loader_path/ 形式，从而把每个库自己报成错误。
    """
    own_id = _macho_id(path)
    result = _quiet_run(["otool", "-L", str(path)])
    if result.returncode != 0:
        _fail_build(f"otool -L 失败: {path}: {result.stderr.strip()}")
    deps = []
    for line in result.stdout.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        dep = line.split(" (")[0].strip()
        if own_id is not None and dep == own_id:
            continue
        deps.append(dep)
    return deps


def _macho_rpaths(path):
    result = _quiet_run(["otool", "-l", str(path)])
    if result.returncode != 0:
        return []
    rpaths = []
    lines = result.stdout.splitlines()
    for index, line in enumerate(lines):
        if "cmd LC_RPATH" not in line:
            continue
        for follow in lines[index + 1:index + 4]:
            follow = follow.strip()
            if follow.startswith("path "):
                rpaths.append(follow[5:].split(" (offset")[0].strip())
                break
    return rpaths


def _macho_symbols(path, undefined_only):
    """读取符号表：undefined_only 取未定义符号，否则取外部已定义符号（含间接别名）。"""
    result = _quiet_run(["nm", "-u" if undefined_only else "-g", str(path)])
    if result.returncode != 0:
        _fail_build(f"nm 解析失败: {path}: {result.stderr.strip()}")
    names = set()
    for line in result.stdout.splitlines():
        parts = line.split()
        if not parts:
            continue
        if undefined_only:
            names.add(parts[-1])
        elif len(parts) >= 2 and parts[-2] not in ("U", "u"):
            names.add(parts[-1])
    return names


def _isolate_macos_lib_dir(directory, label):
    """把一个运行时库目录里的依赖全部固定为“同目录解析”。

    依赖统一改写为 @loader_path/<文件名>（@loader_path 就是该库自身所在目录，
    比 @executable_path/../Resources/... 等旧前缀更短，能原地改写），并删除所有
    LC_RPATH，避免 dyld 再到别处按文件名撞上另一套同名 FFmpeg。
    """
    directory = Path(directory)
    files = {p.name: p for p in sorted(directory.iterdir()) if p.is_file()}
    problems = []
    for name, path in files.items():
        if not _is_macho_file(path):
            continue
        for dep in _macho_deps(path):
            if dep.startswith(_MACOS_SYSTEM_DEP_PREFIXES):
                continue
            base = os.path.basename(dep)
            if base not in files:
                problems.append(
                    f"{label}/{name}: 依赖 {dep} 在 {label}/ 里没有同名文件，用户机上会加载失败")
                continue
            wanted = f"@loader_path/{base}"
            if dep != wanted:
                result = _quiet_run(["install_name_tool", "-change", dep, wanted, str(path)])
                if result.returncode != 0:
                    problems.append(
                        f"{label}/{name}: 改写依赖 {dep} 失败: {result.stderr.strip()}")
        if name.endswith(".dylib"):
            result = _quiet_run(["install_name_tool", "-id", f"@rpath/{name}", str(path)])
            if result.returncode != 0:
                problems.append(f"{label}/{name}: 改写 install name 失败: {result.stderr.strip()}")
        for rpath in _macho_rpaths(path):
            result = _quiet_run(["install_name_tool", "-delete_rpath", rpath, str(path)])
            if result.returncode != 0:
                problems.append(f"{label}/{name}: 删除 rpath {rpath} 失败: {result.stderr.strip()}")
        os.chmod(path, 0o755)
        # install_name_tool 会破坏原签名，arm64 上不重签会被内核拒绝加载
        _quiet_run(["codesign", "--force", "--sign", "-", str(path)])
    if problems:
        for problem in problems:
            print(f"::error::{problem}")
        _fail_build(f"{label}/ 依赖隔离失败，共 {len(problems)} 处问题")


def _verify_macos_runtime_libs(app_path):
    """校验 .app 内 mpv/ 与 ffmpeg/ 各自解析本目录的同源库，返回问题列表。

    检查三件事：
    1. 除系统库外，依赖一律是 @loader_path/<name>，且该文件就在同一目录；
    2. 没有 LC_RPATH 残留，解析只取决于库自身位置，与拷贝顺序、DYLD_* 无关；
    3. 本文件需要的 FFmpeg 符号能在本目录的库里找到定义（防止两套 FFmpeg 串库）。
    """
    frameworks = Path(app_path) / "Contents" / "Frameworks"
    problems = []
    for label in MACOS_RUNTIME_LIB_DIRS:
        directory = frameworks / label
        if not directory.is_dir():
            problems.append(f"缺少目录: {directory}")
            continue
        files = {p.name: p for p in sorted(directory.iterdir()) if p.is_file()}
        macho = [p for p in files.values() if _is_macho_file(p)]
        if not macho:
            problems.append(f"{label}/ 里没有 Mach-O 文件")
            continue

        defined = set()
        for path in macho:
            defined |= _macho_symbols(path, undefined_only=False)

        resolved = 0
        for path in macho:
            local_deps = []
            for dep in _macho_deps(path):
                if dep.startswith(_MACOS_SYSTEM_DEP_PREFIXES):
                    continue
                base = os.path.basename(dep)
                if not dep.startswith("@loader_path/"):
                    problems.append(f"{label}/{path.name}: 依赖不是 @loader_path/ 形式: {dep}")
                    continue
                if base not in files:
                    problems.append(f"{label}/{path.name}: {dep} 在本目录不存在")
                    continue
                local_deps.append(f"{base}")
                resolved += 1
            rpaths = _macho_rpaths(path)
            if rpaths:
                problems.append(f"{label}/{path.name}: 不该残留 LC_RPATH，实际 {rpaths}")
            missing = sorted(
                sym for sym in _macho_symbols(path, undefined_only=True)
                if sym.startswith(FFMPEG_SYMBOL_PREFIXES) and sym not in defined
            )
            if missing:
                problems.append(
                    f"{label}/{path.name}: {len(missing)} 个 FFmpeg 符号在本目录找不到定义，"
                    f"例如 {', '.join(missing[:5])}")
            if path.name.startswith(("libmpv", "ffprobe")) and local_deps:
                print(f"  {label}/{path.name} -> {label}/ 内: {', '.join(local_deps)}")

        print(f"  {label}/: {len(macho)} 个 Mach-O，{resolved} 条库依赖均解析到 {label}/")
        if label == "mpv":
            sentinel = "_av_chroma_location_enum_to_pos"
            if sentinel in defined:
                print(f"  符号校验: {sentinel} 由 mpv/ 内的库导出")
            else:
                problems.append(f"mpv/ 内没有库导出 {sentinel}，libmpv 会加载失败")
    return problems


def _install_macos_runtime_libs(app_path):
    """把 mpv/ 与 ffmpeg/ 原样放进 .app，并按目录隔离依赖解析。"""
    frameworks = Path(app_path) / "Contents" / "Frameworks"
    frameworks.mkdir(parents=True, exist_ok=True)
    for name in MACOS_RUNTIME_LIB_DIRS:
        src = PROJECT_ROOT / name
        if not src.is_dir():
            _fail_build(f"缺少运行时目录: {src}")
        dst = frameworks / name
        if dst.exists():
            shutil.rmtree(dst)
        dst.mkdir(parents=True)
        count = 0
        for item in sorted(src.iterdir()):
            # 子目录里的头文件（mpv/include）只在编译期用，不进包
            if item.is_file():
                shutil.copy2(item, dst / item.name)
                count += 1
        print(f"{name}/: 收进 {count} 个文件 -> {dst}")
        _isolate_macos_lib_dir(dst, name)

    problems = _verify_macos_runtime_libs(app_path)
    if problems:
        for problem in problems:
            print(f"::error::{problem}")
        _fail_build(f"macOS 包内 dylib 依赖校验失败，共 {len(problems)} 处问题")


def post_process_macos_app():
    app_path = DIST_DIR / f"{APP_NAME}.app"
    if not app_path.exists():
        print(f"警告: .app 未找到: {app_path}")
        return

    _install_macos_runtime_libs(app_path)

    _copy_license_files(app_path / "Contents" / "Resources")

    info_plist_path = app_path / "Contents" / "Info.plist"
    if info_plist_path.exists():
        with open(info_plist_path, 'rb') as f:
            plist = plistlib.load(f)
    else:
        plist = {}

    plist.update({
        'CFBundleName': APP_NAME,
        'CFBundleDisplayName': APP_NAME,
        'CFBundleIdentifier': BUNDLE_ID,
        'CFBundleVersion': CURRENT_VERSION,
        'CFBundleShortVersionString': CURRENT_VERSION,
        'CFBundlePackageType': 'APPL',
        'CFBundleInfoDictionaryVersion': '6.0',
        'LSMinimumSystemVersion': '11.0',
        'NSHighResolutionCapable': True,
        'NSSupportsAutomaticGraphicsSwitching': True,
        'CFBundleIconFile': 'logo',
        'CFBundleIconName': 'logo',
        'CFBundleDocumentTypes': [
            {
                'CFBundleTypeName': 'M3U Playlist',
                'CFBundleTypeRole': 'Viewer',
                'LSItemContentTypes': ['public.m3u-playlist'],
                'CFBundleTypeExtensions': ['m3u', 'm3u8'],
            },
        ],
        'UTImportedTypeDeclarations': [
            {
                'UTTypeIdentifier': 'public.m3u-playlist',
                'UTTypeConformsTo': ['public.text'],
                'UTTypeDescription': 'M3U Playlist',
                'UTTypeTagSpecification': {
                    'public.filename-extension': ['m3u', 'm3u8'],
                },
            },
        ],
    })

    with open(info_plist_path, 'wb') as f:
        plistlib.dump(plist, f)

    print(f"Info.plist 已更新: {info_plist_path}")

    resources_dir = app_path / "Contents" / "Resources"
    resources_dir.mkdir(parents=True, exist_ok=True)

    logo_png = PROJECT_ROOT / "resources" / "logo.png"
    if logo_png.exists():
        shutil.copy2(str(logo_png), str(resources_dir / "logo.png"))
        print(f"图标已复制: {resources_dir / 'logo.png'}")

    iconset_dir = PROJECT_ROOT / "resources" / "AppIcon.iconset"
    built_icns = PROJECT_ROOT / "build" / "logo.icns"
    if built_icns.exists():
        shutil.copy2(str(built_icns), str(resources_dir / "logo.icns"))
        print(f"logo.icns 已复制: {resources_dir / 'logo.icns'}")
    elif iconset_dir.exists():
        try:
            subprocess.run(
                ['iconutil', '-c', 'icns', '-o', str(resources_dir / 'logo.icns'), str(iconset_dir)],
                check=True, timeout=30,
            )
            print(f"logo.icns 已生成: {resources_dir / 'logo.icns'}")
        except (subprocess.CalledProcessError, FileNotFoundError):
            print("提示: iconutil 不可用，跳过 .icns 生成（macOS 上需要）")
            if logo_png.exists():
                print("  将使用 logo.png 作为图标")

    print(f"macOS .app 打包完成: {app_path}")


def _write_macos_entitlements():
    """生成 hardened runtime 所需的 entitlements（输出到 build/，不写入仓库）。"""
    ent_dir = PROJECT_ROOT / "build"
    ent_dir.mkdir(exist_ok=True)
    ent_path = ent_dir / "macos_entitlements.plist"
    entitlements = {
        # PyInstaller 引导器 + Python 运行时
        "com.apple.security.cs.allow-jit": True,
        "com.apple.security.cs.allow-unsigned-executable-memory": True,
        # 包内 libmpv/ffprobe/PySide6 框架签名链不同，需要放宽库校验
        "com.apple.security.cs.disable-library-validation": True,
        # mpv_common 通过 DYLD_LIBRARY_PATH 指向 Contents/Resources/mpv
        "com.apple.security.cs.allow-dyld-environment-variables": True,
    }
    with open(ent_path, "wb") as f:
        plistlib.dump(entitlements, f)
    return ent_path


def _prune_macos_bundle_for_signing(app_path):
    """删掉 bundle 里运行期不需要、却会让 codesign 严格校验失败的内容。

    - resources/AppIcon.iconset 只是生成 logo.icns 的输入，分发包只需 .icns；
    - --collect-all 带进来的 *.dist-info / *.egg-info 是安装元数据，
      numpy 版本探测在缺少元数据时会回退读取 version.py；
    - __pycache__ / .DS_Store 属于构建噪音。
    """
    if not app_path.exists():
        return
    removed = []
    for pattern in ("AppIcon.iconset", "*.dist-info", "*.egg-info", "__pycache__"):
        for path in app_path.rglob(pattern):
            if not path.is_dir():
                continue
            shutil.rmtree(path, ignore_errors=True)
            removed.append(str(path.relative_to(app_path)))
    for path in app_path.rglob(".DS_Store"):
        if path.is_file():
            path.unlink(missing_ok=True)
            removed.append(str(path.relative_to(app_path)))
    if removed:
        print(f"签名前清理 {len(removed)} 个非运行期条目（避免 codesign 严格校验失败）:")
        for item in removed:
            print(f"  - {item}")


def _record_macos_signing_status(status, detail):
    """显式记录 macOS 签名/公证结果：CI 摘要、告警与 dist 标记文件。

    未配置证书时不再静默跳过：发版日志与 GitHub Actions 摘要里都能直接
    看到"未签名"，dist 里也会留下状态文件，避免把未签名包当成正式产物。
    """
    print(f"macOS 签名状态: {status}")
    print(f"说明: {detail}")
    if status != "signed-and-notarized":
        print(f"::warning title=macOS 产物未完成签名/公证::{detail}")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        try:
            with open(summary_path, "a", encoding="utf-8") as f:
                f.write(f"### macOS 签名/公证: {status}\n\n{detail}\n\n")
        except OSError as exc:
            print(f"警告: 写入 CI 摘要失败: {exc}")
    try:
        DIST_DIR.mkdir(parents=True, exist_ok=True)
        (DIST_DIR / "macOS-signing-status.txt").write_text(
            f"{status}\n{detail}\n", encoding="utf-8")
    except OSError as exc:
        print(f"警告: 写入签名状态文件失败: {exc}")


def code_sign_and_notarize_macos(app_path):
    """对 .app 做 hardened runtime 签名，并在配置了凭据时提交公证。

    全部由环境变量驱动，未设置时只跳过并提示，不会让本地构建失败：
    - MACOS_CODESIGN_IDENTITY: 如 "Developer ID Application: Foo (TEAMID)"
    - APPLE_ID / APPLE_TEAM_ID / APPLE_APP_PASSWORD: notarytool 凭据
    """
    identity = os.environ.get("MACOS_CODESIGN_IDENTITY", "").strip()
    if not identity:
        _record_macos_signing_status(
            "unsigned",
            "未设置 MACOS_CODESIGN_IDENTITY，产物未签名且未公证；"
            "Release 中的 macOS 包需要用户手动 ad-hoc 重签并移除 quarantine",
        )
        return
    if not app_path.exists():
        print(f"警告: 未找到 .app，跳过签名: {app_path}")
        return

    _prune_macos_bundle_for_signing(app_path)

    ent_path = _write_macos_entitlements()
    print(f"使用证书签名: {identity}")
    sign = _run([
        "codesign", "--force", "--deep", "--options", "runtime",
        "--timestamp", "--entitlements", str(ent_path),
        "--sign", identity, str(app_path),
    ], capture_output=True, text=True)
    if sign.returncode != 0:
        _fail_build(f"codesign 失败: {sign.stderr.strip() or sign.stdout.strip()}")

    verify = _run(
        ["codesign", "--verify", "--deep", "--strict", "--verbose=2", str(app_path)],
        capture_output=True, text=True,
    )
    if verify.returncode != 0:
        _fail_build(f"codesign 校验失败: {verify.stderr.strip() or verify.stdout.strip()}")
    print("签名完成")

    apple_id = os.environ.get("APPLE_ID", "").strip()
    team_id = os.environ.get("APPLE_TEAM_ID", "").strip()
    password = os.environ.get("APPLE_APP_PASSWORD", "").strip()
    if not (apple_id and team_id and password):
        _record_macos_signing_status(
            "signed-not-notarized",
            "已签名，但缺少 APPLE_ID/APPLE_TEAM_ID/APPLE_APP_PASSWORD，"
            "未提交公证；未公证的包在部分机器上仍会被 Gatekeeper 拦截",
        )
        return

    zip_path = DIST_DIR / f"{APP_NAME}-notarize.zip"
    try:
        shutil.make_archive(
            str(zip_path.with_suffix('')), 'zip',
            root_dir=str(app_path.parent), base_dir=app_path.name,
        )
        print("正在提交 Apple 公证（可能需要几分钟）...")
        # 直接用 subprocess，避免 _run 把含密码的命令打印到 CI 日志
        result = subprocess.run([
            "xcrun", "notarytool", "submit", str(zip_path),
            "--apple-id", apple_id, "--team-id", team_id,
            "--password", password, "--wait",
        ], capture_output=True, text=True)
        if result.returncode != 0:
            _fail_build(
                "公证失败: "
                + (result.stdout or "")[-2000:]
                + (result.stderr or "")[-1000:]
            )
        print("公证通过，正在 stapling...")
        staple = _run(["xcrun", "stapler", "staple", str(app_path)],
                      capture_output=True, text=True)
        if staple.returncode != 0:
            _fail_build(f"stapler 失败: {staple.stderr.strip()}")
        print("公证与 stapling 完成")
        _record_macos_signing_status(
            "signed-and-notarized",
            "签名、公证与 stapling 均已完成，产物可直接分发给 macOS 用户",
        )
    finally:
        try:
            zip_path.unlink(missing_ok=True)
        except OSError:
            pass


def post_process_linux():
    dist_dir = DIST_DIR
    exe_path = dist_dir / APP_NAME
    if not exe_path.exists():
        print(f"警告: 可执行文件未找到: {exe_path}")
        return

    _copy_license_files(dist_dir)

    logo_png = PROJECT_ROOT / "resources" / "logo.png"
    if not logo_png.exists():
        print("警告: logo.png 不存在，跳过 Linux 图标安装")
        return

    icon_dir = dist_dir / "icons"
    icon_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(str(logo_png), str(icon_dir / f"{APP_NAME}.png"))
    shutil.copy2(str(logo_png), str(dist_dir / f"{APP_NAME}.png"))
    print(f"图标已复制: {icon_dir / APP_NAME}.png")

    desktop_content = f"""[Desktop Entry]
Type=Application
Name={APP_NAME}
Comment=IPTV Channel Scanner and Editor
Exec=/usr/local/bin/{APP_NAME}
TryExec=/usr/local/bin/{APP_NAME}
Icon={APP_NAME}
Categories=AudioVideo;Video;Network;
Terminal=false
StartupWMClass={APP_NAME}
"""
    desktop_path = dist_dir / f"{APP_NAME}.desktop"
    with open(desktop_path, 'w', encoding='utf-8') as f:
        f.write(desktop_content)
    print(f".desktop 文件已生成: {desktop_path}")

    install_script = f"""#!/bin/bash
# 安装 {APP_NAME} 到系统
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
EXE="$SCRIPT_DIR/{APP_NAME}"

sudo cp "$EXE" /usr/local/bin/{APP_NAME}
sudo chmod +x /usr/local/bin/{APP_NAME}

sudo mkdir -p /usr/local/share/icons/hicolor/256x256/apps
sudo cp "$SCRIPT_DIR/icons/{APP_NAME}.png" /usr/local/share/icons/hicolor/256x256/apps/{APP_NAME}.png

sudo mkdir -p /usr/local/share/pixmaps
sudo cp "$SCRIPT_DIR/{APP_NAME}.png" /usr/local/share/pixmaps/{APP_NAME}.png

cat > /tmp/{APP_NAME}.desktop << DESKTOP
[Desktop Entry]
Type=Application
Name={APP_NAME}
Comment=IPTV Channel Scanner and Editor
Exec=/usr/local/bin/{APP_NAME}
Icon={APP_NAME}
Categories=AudioVideo;Video;Network;
Terminal=false
StartupWMClass={APP_NAME}
DESKTOP

sudo cp /tmp/{APP_NAME}.desktop /usr/local/share/applications/{APP_NAME}.desktop
sudo desktop-file-install /usr/local/share/applications/{APP_NAME}.desktop 2>/dev/null || true
sudo update-desktop-database /usr/local/share/applications/ 2>/dev/null || true
sudo gtk-update-icon-cache -f /usr/local/share/icons/hicolor/ 2>/dev/null || true

echo "安装完成! 可以从应用菜单启动 {APP_NAME}"
"""
    install_path = dist_dir / "install.sh"
    with open(install_path, 'w', encoding='utf-8') as f:
        f.write(install_script)
    import stat
    install_path.chmod(install_path.stat().st_mode | stat.S_IEXEC)
    print(f"安装脚本已生成: {install_path}")

    print("Linux 打包后处理完成")


def clean_build():
    """清理中间产物，但保留 dist/ 作为可回退的上一版产物。"""
    print("清理之前的构建结果...")
    build_dir = PROJECT_ROOT / "build"
    if build_dir.exists():
        print(f"移除构建目录: {build_dir}")
        shutil.rmtree(build_dir)
    if DIST_STAGING.exists():
        print(f"移除未完成产物: {DIST_STAGING}")
        shutil.rmtree(DIST_STAGING)
    if DIST_PREVIOUS.exists():
        print(f"移除旧备份: {DIST_PREVIOUS}")
        shutil.rmtree(DIST_PREVIOUS)
    spec_file = PROJECT_ROOT / f"{APP_NAME}.spec"
    if spec_file.exists():
        print(f"移除 spec 文件: {spec_file}")
        spec_file.unlink()
    print("清理完成")


def run_build():
    if IS_MACOS:
        cmd = build_macos()
    elif IS_LINUX:
        cmd = build_linux()
    else:
        cmd = build_windows()

    print("开始打包...")
    print(f"执行命令: {' '.join(cmd)}")

    # 直接继承 stdout/stderr：长时间打包时可以看到实时进度，
    # 也不会因为 300 秒超时把正常构建误判为失败。
    result = subprocess.run(cmd, cwd=PROJECT_ROOT)

    print(f"返回码: {result.returncode}")
    if result.returncode != 0:
        _fail_build("打包失败，dist/ 中保留的仍是上一次可用产物")

    expected = _staging_output_path()
    if not expected.exists():
        _fail_build(f"打包命令返回成功但未找到产物: {expected}")

    # 先校验暂存产物，坏包不会被提升为 dist/，也不会进入 artifact。
    if IS_WINDOWS:
        _verify_windows_package(expected)

    _promote_staging()

    if IS_MACOS:
        post_process_macos_app()
        code_sign_and_notarize_macos(DIST_DIR / f"{APP_NAME}.app")
        print(f"打包完成! .app 位于: dist/{APP_NAME}.app")
    elif IS_LINUX:
        post_process_linux()
        print(f"打包完成! 可执行文件位于: dist/{APP_NAME}")
    else:
        post_process_windows()
        print(f"打包完成! 可执行文件位于: dist/{APP_NAME}.exe")


def main():
    # CI 里对已签名的 .app 再跑一次只读校验，证明交付产物里两套 FFmpeg 没有串库
    if len(sys.argv) >= 3 and sys.argv[1] == "--verify-macos-app":
        app_path = Path(sys.argv[2])
        if not app_path.is_dir():
            print(f"错误: 未找到 .app: {app_path}")
            sys.exit(1)
        print(f"=== 校验 macOS 包内 dylib 依赖隔离: {app_path} ===")
        problems = _verify_macos_runtime_libs(app_path)
        if problems:
            for problem in problems:
                print(f"::error::{problem}")
            print(f"错误: 共 {len(problems)} 处问题")
            sys.exit(1)
        print("校验通过: mpv/ 与 ffmpeg/ 各自解析本目录内的同源库")
        return

    print("=== GuangYu 打包脚本 ===")
    _log_environment()
    _check_pyinstaller()
    clean_build()
    try:
        run_build()
    except Exception as e:
        print(f"打包过程中发生错误: {e}")
        import traceback
        traceback.print_exc()
        if DIST_STAGING.exists():
            shutil.rmtree(DIST_STAGING, ignore_errors=True)
        sys.exit(1)
    print("=== 打包脚本执行完成 ===")


if __name__ == "__main__":
    main()
