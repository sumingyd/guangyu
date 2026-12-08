"""根目录着色器与 Android assets 副本的一致性回归。

着色器在仓库里有两份：根 ``shaders/`` 与
``android/app/src/main/assets/shaders/``。构建脚本只检查目录非空，
内容漂移时两端滤镜/画质预设会悄悄不一致。本测试按文件内容比对。
"""

import hashlib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ROOT_SHADERS = PROJECT_ROOT / "shaders"
ANDROID_SHADERS = PROJECT_ROOT / "android" / "app" / "src" / "main" / "assets" / "shaders"

SHADER_SUFFIXES = (".glsl", ".hook")


def _snapshot(base: Path):
    files = {}
    for path in base.rglob("*"):
        if path.is_file() and path.suffix in SHADER_SUFFIXES:
            files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def test_shader_copies_are_in_sync():
    assert ROOT_SHADERS.is_dir(), f"根着色器目录不存在: {ROOT_SHADERS}"
    assert ANDROID_SHADERS.is_dir(), f"Android 着色器目录不存在: {ANDROID_SHADERS}"

    root_files = _snapshot(ROOT_SHADERS)
    android_files = _snapshot(ANDROID_SHADERS)

    only_root = sorted(set(root_files) - set(android_files))
    only_android = sorted(set(android_files) - set(root_files))
    assert not only_root, "以下着色器只存在于根目录: " + ", ".join(only_root)
    assert not only_android, "以下着色器只存在于 Android assets: " + ", ".join(only_android)

    drifted = sorted(
        name for name in set(root_files) & set(android_files)
        if root_files[name] != android_files[name]
    )
    assert not drifted, "以下着色器两份内容不一致: " + ", ".join(drifted)
