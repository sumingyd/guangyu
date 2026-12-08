"""版本号格式回归（纯逻辑，不涉及 versionCode 计算规则）。

发版规则要求 ``CURRENT_VERSION`` 固定四段 ``major.minor.patch.build``，
每段 0-99，``major <= 209``。Gradle 侧有同样的防御性校验，但只在
Android 作业执行；本测试让格式错误在跑单测时就暴露。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.version import CURRENT_VERSION  # noqa: E402


def test_version_has_four_numeric_segments():
    parts = CURRENT_VERSION.split(".")
    assert len(parts) == 4, f"版本号必须是四段: {CURRENT_VERSION}"
    assert all(part.isdigit() for part in parts), f"版本号每段必须是数字: {CURRENT_VERSION}"


def test_version_segments_within_range():
    major, minor, patch, build = (int(part) for part in CURRENT_VERSION.split("."))
    for name, value in (("major", major), ("minor", minor), ("patch", patch), ("build", build)):
        assert 0 <= value <= 99, f"{name}={value} 超出 0-99: {CURRENT_VERSION}"
    assert major <= 209, f"major={major} 超过上限 209: {CURRENT_VERSION}"
