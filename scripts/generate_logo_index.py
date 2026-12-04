#!/usr/bin/env python3
"""扫描仓库 img/ 生成台标名清单。

产出两份文件（内容同源，均由本脚本生成，请勿手改）：
- services/logo_index.json          运行时可远程拉取的索引（GitHub raw）
- services/logo_index_snapshot.py   随安装包内置的快照，无网络时使用

日常新增台标只需把图片放进 img/，推送到 main 后由 GitHub Actions
（.github/workflows/logo-index.yml）自动重新生成并提交本索引。

用法：
    python scripts/generate_logo_index.py
    python scripts/generate_logo_index.py --check
    python scripts/generate_logo_index.py --tracked   # 只扫描已纳入 Git 的文件
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMG_DIR = ROOT / 'img'
JSON_OUT = ROOT / 'services' / 'logo_index.json'
SNAPSHOT_OUT = ROOT / 'services' / 'logo_index_snapshot.py'
INDEX_VERSION = 1

# img/ 里的占位图，不作为可用台标
EXCLUDED_STEMS = {'已停用'}


def scan_worktree() -> list[str]:
    """扫描工作区 img/ 顶层图片（子目录是临时整理目录，不参与索引）。"""
    if not IMG_DIR.is_dir():
        raise SystemExit(f'找不到台标目录: {IMG_DIR}')
    return [path.stem for path in IMG_DIR.iterdir() if path.is_file() and path.suffix.lower() == '.png']


def scan_tracked() -> list[str]:
    """只扫描 Git 已跟踪的文件，避免把工作区里未提交的新图写进索引。"""
    try:
        raw = subprocess.run(
            ['git', 'ls-files', '-z', '--', 'img'],
            cwd=str(ROOT), check=True, capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f'读取 Git 文件列表失败: {exc}')
    stems = []
    for item in raw.decode('utf-8').split('\0'):
        if not item:
            continue
        path = Path(item)
        if len(path.parts) == 2 and path.parts[0] == 'img' and path.suffix.lower() == '.png':
            stems.append(path.stem)
    return stems


def build_stems(raw: list[str]) -> list[str]:
    seen = set()
    stems = []
    for name in raw:
        stem = str(name).strip()
        if stem.lower().endswith('.png'):
            stem = stem[:-4]
        if not stem or stem in EXCLUDED_STEMS or stem.casefold() in seen:
            continue
        seen.add(stem.casefold())
        stems.append(stem)
    return sorted(stems, key=lambda s: (s.casefold(), s))


def render_json(stems: list[str]) -> str:
    payload = {'version': INDEX_VERSION, 'count': len(stems), 'logos': stems}
    return json.dumps(payload, ensure_ascii=False, separators=(',', ':')) + '\n'


def render_snapshot(stems: list[str]) -> str:
    lines = [
        '# 由 scripts/generate_logo_index.py 生成，请勿手改。',
        '# 无网络或远程索引损坏时，运行时使用这份内置快照。',
        f'INDEX_VERSION = {INDEX_VERSION}',
        '',
        'STEMS = (',
    ]
    lines.extend(f'    {stem!r},' for stem in stems)
    lines.append(')')
    lines.append('')
    return '\n'.join(lines)


def write_if_changed(path: Path, content: str) -> bool:
    old = path.read_text(encoding='utf-8') if path.exists() else None
    if old == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8', newline='\n')
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description='扫描 img/ 生成台标索引')
    parser.add_argument('--tracked', action='store_true',
                        help='只扫描 Git 已跟踪的图片（工作区有未提交图片时使用）')
    parser.add_argument('--check', action='store_true',
                        help='只检查索引是否与图片一致，不写文件；不一致时退出码为 1')
    args = parser.parse_args()

    stems = build_stems(scan_tracked() if args.tracked else scan_worktree())
    files = {
        JSON_OUT: render_json(stems),
        SNAPSHOT_OUT: render_snapshot(stems),
    }

    if args.check:
        stale = [path for path, content in files.items()
                 if (path.read_text(encoding='utf-8') if path.exists() else None) != content]
        for path in stale:
            print(f'索引已过期: {path.relative_to(ROOT)}')
        if stale:
            return 1
        print(f'索引已是最新，共 {len(stems)} 个台标')
        return 0

    changed = [path for path, content in files.items() if write_if_changed(path, content)]
    for path in changed:
        print(f'已更新: {path.relative_to(ROOT)}')
    print(f'台标总数: {len(stems)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
