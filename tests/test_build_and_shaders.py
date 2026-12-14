"""构建脚本与着色器路径解析的回归测试（纯逻辑，不需要 Qt / 真实打包）。"""

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import build  # noqa: E402
import services.mpv_shader as mpv_shader  # noqa: E402


def _add_data_pairs(args):
    pairs = []
    for i, arg in enumerate(args):
        if arg == "--add-data":
            src, dest = args[i + 1].rsplit(build.DATA_SEP, 1)
            pairs.append((Path(src).name, dest))
    return pairs


def test_shaders_are_part_of_bundled_data_dirs():
    # 发布包曾漏打包 shaders/，导致所有 GLSL 预设静默失效
    assert "shaders" in build.DATA_DIRS


def test_data_args_cover_runtime_dirs(monkeypatch, tmp_path):
    for name in ("resources", "i18n", "shaders"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(build, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(build, "DATA_DIRS", ["resources", "i18n", "shaders"])

    pairs = _add_data_pairs(build._macos_data_args())
    assert ("resources", "resources") in pairs
    assert ("i18n", "i18n") in pairs
    assert ("shaders", "shaders") in pairs


def test_macos_data_args_exclude_runtime_lib_dirs(monkeypatch, tmp_path):
    # mpv/ 与 ffmpeg/ 各带一套同名 FFmpeg，交给 PyInstaller 会在
    # Contents/Frameworks 根目录互相覆盖，libmpv 会加载到另一套库
    for name in ("mpv", "ffmpeg", "resources"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(build, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(build, "DATA_DIRS", ["mpv", "ffmpeg", "resources"])

    dests = [dest for _, dest in _add_data_pairs(build._macos_data_args())]
    assert dests == ["resources"]


def test_every_platform_builder_bundles_shaders(monkeypatch, tmp_path):
    for name in ("resources", "i18n", "shaders"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(build, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(build, "DATA_DIRS", ["resources", "i18n", "shaders"])
    monkeypatch.setattr(build, "prepare_macos_dependencies", lambda: None)
    monkeypatch.setattr(build, "prepare_windows_dependencies", lambda: None)
    monkeypatch.setattr(build, "prepare_linux_dependencies", lambda: None)
    monkeypatch.setattr(build, "_macos_icns_path", lambda: None)

    for builder in (build.build_macos, build.build_windows, build.build_linux):
        args = builder()
        assert ("shaders", "shaders") in _add_data_pairs(args), builder.__name__


def test_windows_data_args_exclude_ffplay_and_import_libs(monkeypatch, tmp_path):
    # ffplay 没有任何运行期引用，整目录打包会让每次下载都多背几十 MB
    (tmp_path / "ffmpeg").mkdir()
    (tmp_path / "mpv").mkdir()
    for name in ("ffmpeg.exe", "ffprobe.exe", "ffplay.exe", "avcodec.dll.a"):
        (tmp_path / "ffmpeg" / name).write_bytes(b"x")
    (tmp_path / "mpv" / "libmpv-2.dll").write_bytes(b"x")
    (tmp_path / "mpv" / "libmpv.dll.a").write_bytes(b"x")
    monkeypatch.setattr(build, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(build, "DATA_DIRS", ["ffmpeg", "mpv"])

    build._windows_data_args()

    staged = tmp_path / "build" / "windows-data"
    assert (staged / "ffmpeg" / "ffmpeg.exe").exists()
    assert (staged / "ffmpeg" / "ffprobe.exe").exists()
    assert not (staged / "ffmpeg" / "ffplay.exe").exists()
    assert not (staged / "ffmpeg" / "avcodec.dll.a").exists()
    assert (staged / "mpv" / "libmpv-2.dll").exists()
    assert not (staged / "mpv" / "libmpv.dll.a").exists()


def _fake_otool(macho_id, deps):
    """伪造 otool -D / -L 输出，用于在非 macOS 上验证解析逻辑。"""

    class _Result:
        returncode = 0
        stderr = ""

        def __init__(self, stdout):
            self.stdout = stdout

    def run(cmd):
        if "-D" in cmd:
            head = f"{cmd[-1]}:\n"
            return _Result(head + (f"{macho_id}\n" if macho_id else ""))
        body = "".join(
            f"\t{dep} (compatibility version 1.0.0, current version 1.0.0)\n"
            for dep in ([macho_id] if macho_id else []) + deps
        )
        return _Result(f"{cmd[-1]}:\n" + body)

    return run


def test_macho_deps_skip_own_install_name(monkeypatch):
    # otool -L 会把 dylib 自身 install name 列在首行；把它当成依赖会让
    # 每个库都被报「依赖不是 @loader_path/ 形式」，macOS 打包直接失败
    monkeypatch.setattr(build, "_quiet_run", _fake_otool(
        "@rpath/libavcodec.dylib",
        ["@loader_path/libavutil.dylib", "/usr/lib/libSystem.B.dylib"],
    ))
    deps = build._macho_deps("/tmp/libavcodec.dylib")
    assert deps == ["@loader_path/libavutil.dylib", "/usr/lib/libSystem.B.dylib"]


def test_macho_deps_keep_first_dep_for_executables(monkeypatch):
    # 可执行文件没有 LC_ID_DYLIB，首行就是真实依赖，不能被跳过
    monkeypatch.setattr(build, "_quiet_run", _fake_otool(
        None,
        ["@loader_path/libavformat.dylib", "/usr/lib/libSystem.B.dylib"],
    ))
    deps = build._macho_deps("/tmp/ffprobe")
    assert deps == ["@loader_path/libavformat.dylib", "/usr/lib/libSystem.B.dylib"]


def test_hidden_imports_cover_dynamic_controllers():
    # 控制器注册表与 pyqt_player 里的函数内导入都必须在打包清单中，
    # 否则源码测试全绿、打包后运行才 ModuleNotFoundError。
    import controllers

    registry_modules = {
        f"controllers{module}" for module in controllers._CONTROLLER_MODULES.values()
    }
    dynamic_modules = {
        "controllers.screensaver_controller",
        "controllers.playback_settings_controller",
        "controllers.skip_intro_outro_controller",
    }
    missing = (registry_modules | dynamic_modules) - set(build.HIDDEN_IMPORTS)
    assert not missing, f"hidden imports 缺少: {sorted(missing)}"

    import importlib

    for module in sorted(registry_modules | dynamic_modules):
        importlib.import_module(module)


def test_bundle_macos_ffprobe_stages_binary_outside_output_dir(monkeypatch, tmp_path):
    # dylibbundler 的 -od 会先 rm -r 输出目录；ffprobe 以前就放在该目录里，
    # 于是被删掉，处理结束 chmod 报 No such file or directory。
    # 这里锁定修复后的行为：不用 -od、在输出目录之外处理副本、产出仍可执行。
    ffmpeg_dir = tmp_path / "ffmpeg"
    ffmpeg_dir.mkdir()
    ffprobe = ffmpeg_dir / "ffprobe"
    ffprobe.write_bytes(b"binary")
    os.chmod(ffprobe, 0o755)

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append([str(part) for part in cmd])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(build, "_run", fake_run)
    monkeypatch.setattr(build.shutil, "which", lambda name: "/fake/dylibbundler")
    refs = iter([True, False])
    monkeypatch.setattr(build, "_macos_ffprobe_has_homebrew_refs", lambda path: next(refs))

    build._bundle_macos_ffprobe(ffprobe, ffmpeg_dir)

    bundler_cmd = next(cmd for cmd in calls if cmd[0] == "/fake/dylibbundler")
    assert "-od" not in bundler_cmd
    assert "-cd" in bundler_cmd and "-of" in bundler_cmd
    staged = Path(bundler_cmd[bundler_cmd.index("-x") + 1])
    dest = Path(bundler_cmd[bundler_cmd.index("-d") + 1])
    assert dest == ffmpeg_dir
    assert staged != ffprobe
    assert ffmpeg_dir not in staged.parents
    assert ffprobe.is_file()
    assert os.access(ffprobe, os.X_OK)


def test_frozen_shader_dirs_include_meipass_and_exe_dir(monkeypatch, tmp_path):
    exe_dir = tmp_path / "app"
    bundle_dir = tmp_path / "bundle"
    exe_dir.mkdir()
    bundle_dir.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "GuangYu.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle_dir), raising=False)

    dirs = mpv_shader._candidate_shader_dirs()
    assert dirs == [
        str(exe_dir / "shaders"),
        str(bundle_dir / "shaders"),
    ]


def test_shader_lookup_falls_back_to_bundled_dir(monkeypatch, tmp_path):
    user_dir = tmp_path / "user"
    bundle_dir = tmp_path / "bundle"
    user_dir.mkdir()
    bundle_dir.mkdir()
    shader_file = bundle_dir / "custom_shader.glsl"
    shader_file.write_text("// shader")
    monkeypatch.setattr(
        mpv_shader, "_candidate_shader_dirs", lambda: [str(user_dir), str(bundle_dir)]
    )

    facade = SimpleNamespace(_SHADER_PRESET_FILES={})
    shader = mpv_shader.MpvShader(facade)
    assert shader._find_shader_files("custom_shader") == [str(shader_file)]
    assert shader._get_shaders_dir() == str(user_dir)


def test_shader_lookup_prefers_user_override(monkeypatch, tmp_path):
    user_dir = tmp_path / "user"
    bundle_dir = tmp_path / "bundle"
    user_dir.mkdir()
    bundle_dir.mkdir()
    (bundle_dir / "ravu_lite_r4.glsl").write_text("// bundled")
    user_shader = user_dir / "ravu_lite_r4.glsl"
    user_shader.write_text("// user")
    monkeypatch.setattr(
        mpv_shader, "_candidate_shader_dirs", lambda: [str(user_dir), str(bundle_dir)]
    )

    shader = mpv_shader.MpvShader(SimpleNamespace(_SHADER_PRESET_FILES={}))
    assert shader._find_shader_files("ravu_lite_r4") == [str(user_shader)]


def test_list_available_shaders_merges_dirs(monkeypatch, tmp_path):
    user_dir = tmp_path / "user"
    bundle_dir = tmp_path / "bundle"
    user_dir.mkdir()
    bundle_dir.mkdir()
    (user_dir / "a.glsl").write_text("// a")
    (bundle_dir / "a.glsl").write_text("// a bundled")
    (bundle_dir / "b.hook").write_text("// b")
    monkeypatch.setattr(
        mpv_shader, "_candidate_shader_dirs", lambda: [str(user_dir), str(bundle_dir)]
    )

    shader = mpv_shader.MpvShader(MagicMock())
    names = {item["filename"] for item in shader.list_available_shaders()}
    assert names == {"a.glsl", "b.hook"}
