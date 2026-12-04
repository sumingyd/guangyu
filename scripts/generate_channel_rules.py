#!/usr/bin/env python3
"""由单一规则源生成频道分类/清洗规则包。

源文件：
- rules/channel_rules.json          人工维护的唯一数据源（带版本号）

产出两份文件（内容同源，均由本脚本生成，请勿手改）：
- services/channel_rules.json       运行时可远程拉取的规则包（GitHub raw）
- services/channel_rules_snapshot.py 随安装包内置的快照，无网络时使用

规则源或本脚本变化后，由 GitHub Actions（.github/workflows/channel-rules.yml）
自动重新生成并提交，无需发版。

用法：
    python scripts/generate_channel_rules.py
    python scripts/generate_channel_rules.py --check
"""

from __future__ import annotations

import argparse
import json
import pprint
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / 'rules' / 'channel_rules.json'
JSON_OUT = ROOT / 'services' / 'channel_rules.json'
SNAPSHOT_OUT = ROOT / 'services' / 'channel_rules_snapshot.py'

_FLAG_MAP = {'': 0, 'IGNORECASE': re.IGNORECASE}


class RuleError(ValueError):
    pass


def _require(condition, message: str) -> None:
    if not condition:
        raise RuleError(message)


def _require_str(value, label: str) -> str:
    _require(isinstance(value, str) and value.strip(), f'{label} 必须是非空字符串')
    return value


def _require_list(value, label: str) -> list:
    _require(isinstance(value, list), f'{label} 必须是数组')
    return value


def _require_dict(value, label: str) -> dict:
    _require(isinstance(value, dict), f'{label} 必须是对象')
    return value


def _compile(pattern, flags, label: str) -> re.Pattern:
    pattern = _require_str(pattern, label)
    flag_value = _FLAG_MAP.get(flags or '')
    _require(flag_value is not None, f'{label} 的 flags 未知: {flags!r}')
    try:
        return re.compile(pattern, flag_value)
    except re.error as exc:
        raise RuleError(f'{label} 正则无法编译: {exc}') from exc


def _validate_rule_list(items, label: str) -> None:
    for index, item in enumerate(_require_list(items, label)):
        item = _require_dict(item, f'{label}[{index}]')
        _compile(item.get('pattern'), '', f'{label}[{index}].pattern')
        _require_str(item.get('sort_key'), f'{label}[{index}].sort_key')


def validate(payload: dict) -> None:
    _require_dict(payload, '规则包')
    version = payload.get('version')
    _require(isinstance(version, int) and version > 0, 'version 必须是正整数')

    classifier = _require_dict(payload.get('classifier'), 'classifier')
    provinces = _require_list(classifier.get('provinces'), 'classifier.provinces')
    _require(provinces, 'classifier.provinces 不能为空')
    _require(all(isinstance(p, str) and p for p in provinces), 'classifier.provinces 必须是非空字符串数组')

    groups = _require_dict(classifier.get('groups'), 'classifier.groups')
    for key in ('cctv', 'satellite', 'hk_mo_tw', 'paid'):
        _require_str(groups.get(key), f'classifier.groups.{key}')

    _require_str(classifier.get('other_category'), 'classifier.other_category')

    order = _require_dict(classifier.get('category_order'), 'classifier.category_order')
    _require(all(isinstance(x, str) and x for x in _require_list(order.get('head'), 'category_order.head')),
             'category_order.head 必须是非空字符串数组')
    _require(all(isinstance(x, str) and x for x in _require_list(order.get('tail'), 'category_order.tail')),
             'category_order.tail 必须是非空字符串数组')

    _validate_rule_list(classifier.get('cctv'), 'classifier.cctv')
    _validate_rule_list(classifier.get('hk_mo_tw'), 'classifier.hk_mo_tw')
    _validate_rule_list(classifier.get('paid'), 'classifier.paid')

    satellites = _require_list(classifier.get('satellites'), 'classifier.satellites')
    _require(all(isinstance(name, str) and name for name in satellites),
             'classifier.satellites 必须是非空字符串数组')
    _compile(classifier.get('generic_satellite'), '', 'classifier.generic_satellite')

    province_patterns = _require_list(classifier.get('province_patterns'), 'classifier.province_patterns')
    for index, entry in enumerate(province_patterns):
        entry = _require_dict(entry, f'classifier.province_patterns[{index}]')
        _require_str(entry.get('province'), f'province_patterns[{index}].province')
        patterns = _require_list(entry.get('patterns'), f'province_patterns[{index}].patterns')
        _require(patterns, f'province_patterns[{index}].patterns 不能为空')
        for pindex, pattern in enumerate(patterns):
            _compile(pattern, '', f'province_patterns[{index}].patterns[{pindex}]')

    cleaner = _require_dict(payload.get('cleaner'), 'cleaner')
    patterns = _require_dict(cleaner.get('patterns'), 'cleaner.patterns')
    _require_str(patterns.get('cctv'), 'cleaner.patterns.cctv')
    _require_str(patterns.get('cctv_spaces'), 'cleaner.patterns.cctv_spaces')
    _require_str(patterns.get('brackets'), 'cleaner.patterns.brackets')
    _require_str(patterns.get('spaces'), 'cleaner.patterns.spaces')

    flags = _require_dict(cleaner.get('flags'), 'cleaner.flags')
    for name, flag in flags.items():
        _require(flag in _FLAG_MAP, f'cleaner.flags.{name} 未知 flags: {flag!r}')
    _compile(patterns.get('cctv_4k_rest'), flags.get('cctv_4k_rest', ''),
             'cleaner.patterns.cctv_4k_rest')
    _compile(patterns.get('brackets_keep'), flags.get('brackets_keep', ''),
             'cleaner.patterns.brackets_keep')

    suffix_words = _require_dict(cleaner.get('suffix_words'), 'cleaner.suffix_words')
    for key in ('latin_quality', 'cjk_quality', 'trailing_single', 'channel'):
        words = _require_list(suffix_words.get(key), f'cleaner.suffix_words.{key}')
        _require(words, f'cleaner.suffix_words.{key} 不能为空')
        _require(all(isinstance(word, str) and word for word in words),
                 f'cleaner.suffix_words.{key} 必须是非空字符串数组')

    tokens = _require_dict(cleaner.get('tokens'), 'cleaner.tokens')
    for key in ('cctv_prefix', 'cctv_5_plus', 'cctv_4_europe', 'cctv_4_america',
                'cctv_4k', 'europe', 'america', 'brackets_keep_value'):
        _require_str(tokens.get(key), f'cleaner.tokens.{key}')


def render_json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(',', ':')) + '\n'


def render_snapshot(payload: dict) -> str:
    body = pprint.pformat(payload, width=100, sort_dicts=False)
    return '\n'.join([
        '# 由 scripts/generate_channel_rules.py 生成，请勿手改。',
        '# 无网络或远程规则损坏时，运行时使用这份内置快照。',
        f"VERSION = {payload['version']}",
        '',
        f'RULES = {body}',
        '',
    ])


def write_if_changed(path: Path, content: str) -> bool:
    old = path.read_text(encoding='utf-8') if path.exists() else None
    if old == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8', newline='\n')
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description='由 rules/channel_rules.json 生成规则包与内置快照')
    parser.add_argument('--check', action='store_true',
                        help='只检查产出是否与规则源一致，不写文件；不一致时退出码为 1')
    args = parser.parse_args()

    try:
        payload = json.loads(SOURCE.read_text(encoding='utf-8'))
        validate(payload)
    except FileNotFoundError:
        print(f'找不到规则源: {SOURCE}')
        return 1
    except (json.JSONDecodeError, RuleError) as exc:
        print(f'规则源校验失败: {exc}')
        return 1

    files = {
        JSON_OUT: render_json(payload),
        SNAPSHOT_OUT: render_snapshot(payload),
    }

    if args.check:
        stale = [path for path, content in files.items()
                 if (path.read_text(encoding='utf-8') if path.exists() else None) != content]
        for path in stale:
            print(f'规则包已过期: {path.relative_to(ROOT)}')
        if stale:
            return 1
        print(f'规则包已是最新，版本 {payload["version"]}')
        return 0

    changed = [path for path, content in files.items() if write_if_changed(path, content)]
    for path in changed:
        print(f'已更新: {path.relative_to(ROOT)}')
    print(f'规则版本: {payload["version"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
