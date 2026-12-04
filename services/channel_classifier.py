import re
import threading
from typing import List, Tuple, Optional

from services import channel_rules

# 内置快照里的省份表用于 import 期填充 UI 下拉框，避免在导入时触发网络刷新；
# 首次构造分类器后会换成当前规则包（可能来自远程缓存）的省份表。
try:
    from services.channel_rules_snapshot import RULES as _BUNDLED_RULES
    _BUNDLED_PROVINCES = list(_BUNDLED_RULES.get('classifier', {}).get('provinces') or [])
except Exception:  # pragma: no cover - 快照缺失时退化为空表
    _BUNDLED_PROVINCES = []


def _flag_value(name: str) -> int:
    return re.IGNORECASE if str(name).upper() == 'IGNORECASE' else 0


def _build_compiled(data: dict) -> dict:
    """把规则包编译成有序规则表；分组顺序即匹配优先级，语义留在代码里。"""
    classifier = data.get('classifier') or {}
    groups = classifier.get('groups') or {}
    cctv_group = groups.get('cctv') or '央视频道'
    satellite_group = groups.get('satellite') or '卫视频道'
    hk_group = groups.get('hk_mo_tw') or '港澳台频道'
    paid_group = groups.get('paid') or '付费频道'
    other_category = classifier.get('other_category') or '其他频道'

    rules: List[Tuple[re.Pattern, str, Optional[str], Optional[str]]] = []

    for item in classifier.get('cctv') or []:
        rules.append((re.compile(item['pattern'], re.IGNORECASE),
                      cctv_group, item.get('sort_key'), None))

    for item in classifier.get('hk_mo_tw') or []:
        rules.append((re.compile(item['pattern'], re.IGNORECASE),
                      hk_group, item.get('sort_key'), None))

    for name in classifier.get('satellites') or []:
        province = name.replace('卫视', '')
        if province == '兵团':
            province = '新疆'
        rules.append((re.compile(f'^{name}'), satellite_group, name, province))

    generic_satellite = classifier.get('generic_satellite')
    if generic_satellite:
        rules.append((re.compile(generic_satellite), satellite_group, None, None))

    for entry in classifier.get('province_patterns') or []:
        province = entry['province']
        for pattern in entry.get('patterns') or []:
            rules.append((re.compile(pattern), f'{province}频道', province, province))

    for item in classifier.get('paid') or []:
        rules.append((re.compile(item['pattern'], re.IGNORECASE),
                      paid_group, item.get('sort_key'), None))

    order = classifier.get('category_order') or {}
    return {
        'rules': tuple(rules),
        'provinces': tuple(classifier.get('provinces') or ()),
        'other_category': other_category,
        'order_head': tuple(order.get('head') or ('央视频道', '卫视频道')),
        'order_tail': tuple(order.get('tail') or ('港澳台频道', '付费频道', '其他频道')),
    }


_compile_lock = threading.RLock()
_compiled = {
    'signature': None,
    'rules': (),
    'provinces': (),
    'other_category': '其他频道',
    'order_head': ('央视频道', '卫视频道'),
    'order_tail': ('港澳台频道', '付费频道', '其他频道'),
}


def _get_compiled() -> dict:
    """按规则包签名缓存编译结果，规则版本变化时自动重建。"""
    data, signature = channel_rules.get_snapshot()
    with _compile_lock:
        if _compiled['signature'] != signature:
            _compiled.update(_build_compiled(data))
            _compiled['signature'] = signature
        return _compiled


class ChannelClassifier:

    PROVINCES = _BUNDLED_PROVINCES

    def __init__(self, local_province: str = '通用'):
        self.local_province = local_province
        compiled = _get_compiled()
        type(self).PROVINCES = list(compiled['provinces']) or _BUNDLED_PROVINCES
        self.rules = compiled['rules']
        self.other_category = compiled['other_category']
        self._order_head = compiled['order_head']
        self._order_tail = compiled['order_tail']

    def classify(self, name: str) -> dict:
        if not name:
            return {'category': self.other_category, 'sort_key': '', 'province': None}

        for pattern, category, sort_key, province in self.rules:
            m = pattern.match(name)
            if m:
                key = sort_key
                if key is None and m.lastindex and m.lastindex >= 1:
                    key = m.group(1) + '卫视'
                elif key == 'CCTV' and m.lastindex and m.lastindex >= 1:
                    try:
                        num = int(m.group(1))
                        key = f'CCTV{num:02d}'
                    except ValueError:
                        key = 'CCTV'
                return {'category': category, 'sort_key': key or name, 'province': province}

        return {'category': self.other_category, 'sort_key': name, 'province': None}

    def classify_all(self, channels: list, overwrite: bool = False) -> list:
        results = []
        for ch in channels:
            name = ch.get('name', '')
            result = self.classify(name)
            category = result['category']

            if result['province']:
                if self.local_province == '通用':
                    category = result['province'] + '频道'
                elif result['province'] == self.local_province:
                    category = self.local_province + '频道'
                else:
                    category = self.other_category

            current_group = ch.get('group', '')
            has_real_group = current_group and current_group.strip() and current_group not in ('未分类', self.other_category)
            if not overwrite and has_real_group:
                results.append({
                    'index': ch.get('_index', 0),
                    'name': name,
                    'old_group': current_group,
                    'new_group': current_group,
                    'sort_key': result['sort_key'],
                    'changed': False,
                })
            else:
                results.append({
                    'index': ch.get('_index', 0),
                    'name': name,
                    'old_group': current_group,
                    'new_group': category,
                    'sort_key': result['sort_key'],
                    'changed': category != current_group,
                })
        return results

    def get_category_order(self) -> list:
        base = list(self._order_head)
        if self.local_province != '通用':
            base.append(self.local_province + '频道')
        base.extend(self._order_tail)
        return base

    def sort_classified(self, channels: list) -> list:
        category_order = self.get_category_order()
        category_index = {cat: i for i, cat in enumerate(category_order)}

        def sort_key(ch):
            cat = ch.get('new_group', ch.get('group', ''))
            cat_idx = category_index.get(cat, 99)
            return (cat_idx, ch.get('sort_key', ch.get('name', '')))

        return sorted(channels, key=sort_key)
