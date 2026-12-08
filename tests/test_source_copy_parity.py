"""根目录与 Android 内嵌 Python 副本的一致性回归。

仓库同时跟踪两棵共享 Python 树：

* 根目录：``core/`` ``models/`` ``server/`` ``services/`` ``utils/``
* Android：``android/app/src/main/python/<同名目录>``

Windows 本地开发环境里 Android 副本是 Junction，改根目录会自动“同步”，
因此单测和本地 APK 都看不出漂移；干净检出后 CI 才暴露两棵树不一致。
本测试直接按文件内容比对，让“只改根目录、忘了同步副本”立刻失败。
"""

import hashlib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ANDROID_PYTHON = PROJECT_ROOT / "android" / "app" / "src" / "main" / "python"

SHARED_DIRS = ("core", "models", "server", "services", "utils")

_IGNORED_SUFFIXES = (".pyc", ".pyo")


def _snapshot(base: Path):
    """返回 {相对路径: sha256}，忽略 __pycache__ 与字节码。"""
    files = {}
    for dirname in SHARED_DIRS:
        root = base / dirname
        assert root.is_dir(), f"共享目录不存在: {root}"
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if "__pycache__" in path.parts or path.suffix in _IGNORED_SUFFIXES:
                continue
            rel = path.relative_to(base).as_posix()
            files[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def test_shared_python_copies_have_same_files():
    root_files = _snapshot(PROJECT_ROOT)
    android_files = _snapshot(ANDROID_PYTHON)

    only_root = sorted(set(root_files) - set(android_files))
    only_android = sorted(set(android_files) - set(root_files))
    assert not only_root, "以下文件只存在于根目录，需同步到 Android 副本: " + ", ".join(only_root)
    assert not only_android, "以下文件只存在于 Android 副本，需同步回根目录: " + ", ".join(only_android)


def test_shared_python_copies_have_same_content():
    root_files = _snapshot(PROJECT_ROOT)
    android_files = _snapshot(ANDROID_PYTHON)

    drifted = sorted(
        rel for rel in set(root_files) & set(android_files)
        if root_files[rel] != android_files[rel]
    )
    assert not drifted, "以下共享 Python 文件两份内容不一致: " + ", ".join(drifted)
