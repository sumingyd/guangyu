"""Android 内嵌 Python 树由构建期生成，校验生成物与根目录源码一致。

``core`` / ``models`` / ``server`` / ``services`` / ``utils`` 的唯一源码在仓库根目录：
``android/app/build.gradle`` 的 ``syncSharedPython`` 任务在构建前调用
``scripts/sync_android_python.py`` 把它们整目录镜像到
``android/app/src/main/python/``，Android 侧不再保存手工维护的副本。
本测试直接复用同一份生成逻辑，校验生成结果与源逐字节一致、且不残留旧文件。
"""

import hashlib
import importlib.util
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = PROJECT_ROOT / "scripts" / "sync_android_python.py"
ANDROID_PYTHON = PROJECT_ROOT / "android" / "app" / "src" / "main" / "python"

_IGNORED_SUFFIXES = (".pyc", ".pyo")


def _load_sync_module():
    spec = importlib.util.spec_from_file_location("sync_android_python", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sync_android_python = _load_sync_module()
SHARED_DIRS = sync_android_python.SHARED_DIRS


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


def _assert_same_tree(source: Path, generated: Path):
    src_files = _snapshot(source)
    gen_files = _snapshot(generated)

    only_src = sorted(set(src_files) - set(gen_files))
    only_gen = sorted(set(gen_files) - set(src_files))
    assert not only_src, "以下源文件没有被生成到 Android 目录: " + ", ".join(only_src)
    assert not only_gen, "Android 目录存在源目录没有的旧文件: " + ", ".join(only_gen)

    drifted = sorted(rel for rel in src_files if src_files[rel] != gen_files[rel])
    assert not drifted, "以下文件生成物与源内容不一致: " + ", ".join(drifted)


def test_generated_tree_matches_source(tmp_path):
    """构建期生成逻辑的产物必须与根目录源码逐字节一致。"""
    sync_android_python.sync(tmp_path)
    _assert_same_tree(PROJECT_ROOT, tmp_path)


def test_generation_drops_stale_files(tmp_path):
    """镜像语义：源目录已删除/改名的文件不能继续留在生成目录里。"""
    stale = tmp_path / "core" / "removed_module.py"
    stale.parent.mkdir(parents=True)
    stale.write_text("# 上一版构建残留\n", encoding="utf-8")

    sync_android_python.sync(tmp_path)

    assert not stale.exists()


def test_android_tree_matches_source_when_generated():
    """生成目录已存在时校验它与源一致，漂移会原样进 APK。"""
    if not all((ANDROID_PYTHON / name).is_dir() for name in SHARED_DIRS):
        pytest.skip("Android 生成目录尚未生成，构建时由 syncSharedPython 生成")
    _assert_same_tree(PROJECT_ROOT, ANDROID_PYTHON)
