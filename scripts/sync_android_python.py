"""把根目录的共享 Python 包镜像到 Android 内嵌 Python 目录。

Chaquopy 只打包 ``android/app/src/main/python/``，而 ``core`` / ``models`` / ``server`` /
``services`` / ``utils`` 的唯一源码在仓库根目录。Android 侧那份不再进版本库，
由 ``android/app/build.gradle`` 的 ``syncSharedPython`` 任务在构建前调用本脚本生成，
因此 APK 里永远是根目录当前的代码，不存在两份手工维护的副本。

生成是整目录镜像：源目录里删除的文件，同步后目标目录里也不会残留。
"""

import argparse
import shutil
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DEST = PROJECT_ROOT / "android" / "app" / "src" / "main" / "python"

SHARED_DIRS = ("core", "models", "server", "services", "utils")

_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo")


def sync(dest_root: Path) -> list:
    """整目录镜像 SHARED_DIRS 到 dest_root，返回同步的目录名。"""
    synced = []
    for name in SHARED_DIRS:
        src = PROJECT_ROOT / name
        if not src.is_dir():
            raise SystemExit(f"缺少共享源码目录: {src}")
        dest = dest_root / name
        if dest.is_symlink():
            # 旧检出里目标可能是指向源目录的符号链接，先断开，避免写穿源目录
            dest.unlink()
        elif dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest, ignore=_IGNORE)
        synced.append(name)
    return synced


def main() -> int:
    parser = argparse.ArgumentParser(description="同步共享 Python 包到 Android 内嵌目录")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST,
                        help=f"目标目录（默认 {DEFAULT_DEST}）")
    args = parser.parse_args()
    dest_root = args.dest.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    for name in sync(dest_root):
        print(f"同步 {name}/ -> {dest_root / name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
