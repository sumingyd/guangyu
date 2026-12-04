# -*- coding: utf-8 -*-
"""频道分类/清洗：锁定外置规则前后的行为一致性。"""
import copy
import json
from pathlib import Path

import pytest

import services.channel_classifier as channel_classifier
import services.channel_cleaner as channel_cleaner
import services.channel_rules as channel_rules
from services.channel_classifier import ChannelClassifier
from services.channel_cleaner import ChannelCleaner
from services.channel_rules_snapshot import RULES as BUNDLED_RULES, VERSION as BUNDLED_VERSION


@pytest.fixture(autouse=True)
def offline_rules(tmp_path, monkeypatch):
    """强制走内置快照并重置缓存，避免测试受网络或历史缓存影响。"""
    monkeypatch.setattr(channel_rules, '_cache_path', lambda: str(tmp_path / 'channel_rules_cache.json'))
    monkeypatch.setattr(channel_rules, '_maybe_refresh', lambda: None)
    monkeypatch.setattr(channel_rules, '_state', {
        'rules': None,
        'version': 0,
        'signature': '',
        'last_attempt': 0.0,
        'refreshing': False,
    })
    monkeypatch.setitem(channel_classifier._compiled, 'signature', None)
    monkeypatch.setitem(channel_cleaner._compiled, 'signature', None)


CLASSIFY_CASES = [
    # 央视频道：序号、5+、4 欧洲/美洲/4K、别名与特殊规则
    ('CCTV5+', {'category': '央视频道', 'sort_key': 'CCTV05+', 'province': None}),
    ('CCTV-5 体育', {'category': '央视频道', 'sort_key': 'CCTV', 'province': None}),
    ('CCTV4欧洲', {'category': '央视频道', 'sort_key': 'CCTV4E', 'province': None}),
    ('CCTV4美洲', {'category': '央视频道', 'sort_key': 'CCTV4A', 'province': None}),
    ('CCTV4K', {'category': '央视频道', 'sort_key': 'CCTV4K', 'province': None}),
    ('CCTV16五环', {'category': '央视频道', 'sort_key': 'CCTV16', 'province': None}),
    ('CGTN', {'category': '央视频道', 'sort_key': 'CGTN', 'province': None}),
    ('中国教育1台', {'category': '央视频道', 'sort_key': 'CETV', 'province': None}),
    ('风云音乐', {'category': '央视频道', 'sort_key': 'CCTV风云音乐', 'province': None}),
    ('国防军事', {'category': '央视频道', 'sort_key': 'CCTV7', 'province': None}),
    ('体育赛事', {'category': '央视频道', 'sort_key': 'CCTV5+', 'province': None}),
    # 港澳台
    ('TVB翡翠台', {'category': '港澳台频道', 'sort_key': 'TVB', 'province': None}),
    ('凤凰卫视', {'category': '港澳台频道', 'sort_key': '凤凰', 'province': None}),
    ('澳门电视台', {'category': '港澳台频道', 'sort_key': '澳门', 'province': None}),
    # 卫视：兵团映射到新疆，三沙为动态省份
    ('北京卫视', {'category': '卫视频道', 'sort_key': '北京卫视', 'province': '北京'}),
    ('兵团卫视', {'category': '卫视频道', 'sort_key': '兵团卫视', 'province': '新疆'}),
    ('三沙卫视', {'category': '卫视频道', 'sort_key': '三沙卫视', 'province': '三沙'}),
    # 省级 / 城市台
    ('北京新闻', {'category': '北京频道', 'sort_key': '北京', 'province': '北京'}),
    ('上海新闻综合', {'category': '上海频道', 'sort_key': '上海', 'province': '上海'}),
    ('杭州综合', {'category': '浙江频道', 'sort_key': '浙江', 'province': '浙江'}),
    ('济南新闻综合', {'category': '山东频道', 'sort_key': '山东', 'province': '山东'}),
    ('QTV1', {'category': '山东频道', 'sort_key': '山东', 'province': '山东'}),
    # 付费
    ('CHC家庭影院', {'category': '付费频道', 'sort_key': 'CHC', 'province': None}),
    ('爱上4K', {'category': '付费频道', 'sort_key': '爱上4K', 'province': None}),
    # 其他 / 空
    ('未知频道名', {'category': '其他频道', 'sort_key': '未知频道名', 'province': None}),
    ('', {'category': '其他频道', 'sort_key': '', 'province': None}),
]


BATCH_CASES = [
    # name, 通用分组, 通用排序键, 山东分组, 北京分组
    ('CCTV5+', '央视频道', 'CCTV05+', '央视频道', '央视频道'),
    ('北京卫视', '北京频道', '北京卫视', '其他频道', '北京频道'),
    ('兵团卫视', '新疆频道', '兵团卫视', '其他频道', '其他频道'),
    ('济南新闻综合', '山东频道', '山东', '山东频道', '其他频道'),
    ('杭州综合', '浙江频道', '浙江', '其他频道', '其他频道'),
    ('TVB翡翠台', '港澳台频道', 'TVB', '港澳台频道', '港澳台频道'),
    ('CHC家庭影院', '付费频道', 'CHC', '付费频道', '付费频道'),
    ('未知频道名', '其他频道', '未知频道名', '其他频道', '其他频道'),
]


CLEAN_CASES = [
    ('CCTV5+', 'CCTV5+'),
    ('CCTV-5 体育', 'CCTV5'),
    ('CCTV4欧洲', 'CCTV4欧洲'),
    ('CCTV4美洲', 'CCTV4美洲'),
    ('CCTV4K', 'CCTV4'),
    ('CCTV16五环', 'CCTV16'),
    ('CCTV5+（高清）', 'CCTV5+'),
    ('CCTV5（高清）', 'CCTV5'),
    ('湖南卫视HD', '湖南卫视'),
    ('浙江卫视 4K', '浙江卫视4K'),
    ('北京新闻频道', '北京新闻'),
    ('上海新闻综合', '上海新闻综合'),
    ('CHC家庭影院', 'CHC家庭影院'),
    ('未知频道名', '未知频道名'),
    ('', ''),
]


def test_classify_matches_previous_behavior():
    classifier = ChannelClassifier(local_province='通用')
    for name, expected in CLASSIFY_CASES:
        assert classifier.classify(name) == expected, name


def test_classify_all_matches_previous_behavior():
    for name, generic_group, generic_key, shandong_group, beijing_group in BATCH_CASES:
        row = {'name': name, 'group': '', '_index': 0}
        generic = ChannelClassifier(local_province='通用').classify_all([row], overwrite=True)[0]
        assert generic['new_group'] == generic_group, name
        assert generic['sort_key'] == generic_key, name
        assert ChannelClassifier(local_province='山东').classify_all([row], overwrite=True)[0]['new_group'] == shandong_group
        assert ChannelClassifier(local_province='北京').classify_all([row], overwrite=True)[0]['new_group'] == beijing_group


def test_clean_matches_previous_behavior():
    cleaner = ChannelCleaner()
    for name, expected in CLEAN_CASES:
        assert cleaner.clean(name) == expected, name


def test_clean_step_toggles_match_previous_behavior():
    cleaner = ChannelCleaner()
    assert cleaner.clean('CCTV5（高清）', {'normalize_cctv': False}) == 'CCTV5'
    assert cleaner.clean('CCTV5（高清）', {'remove_brackets': False}) == 'CCTV5'
    assert cleaner.clean('央视高清', {'remove_hd': False}) == '央视高清'
    assert cleaner.clean('北京新闻频道', {'remove_channel_suffix': False}) == '北京新闻频道'
    assert cleaner.clean('北京 新闻', {'remove_spaces': False}) == '北京 新闻'
    assert cleaner.clean('北京 新闻') == '北京新闻'


def test_province_and_category_order_externalized():
    assert ChannelClassifier.PROVINCES == BUNDLED_RULES['classifier']['provinces']
    assert ChannelClassifier(local_province='通用').get_category_order() == [
        '央视频道', '卫视频道', '港澳台频道', '付费频道', '其他频道']
    assert ChannelClassifier(local_province='山东').get_category_order() == [
        '央视频道', '卫视频道', '山东频道', '港澳台频道', '付费频道', '其他频道']


def test_generated_artifacts_match_single_source():
    root = Path(__file__).resolve().parent.parent
    source = json.loads((root / 'rules' / 'channel_rules.json').read_text(encoding='utf-8'))
    assert BUNDLED_RULES == source
    assert BUNDLED_VERSION == source['version']
    runtime_json = json.loads((root / 'services' / 'channel_rules.json').read_text(encoding='utf-8'))
    assert runtime_json == source


def test_corrupt_cache_falls_back_to_bundled_snapshot(tmp_path, monkeypatch):
    cache = tmp_path / 'channel_rules_cache.json'
    cache.write_text('{not json', encoding='utf-8')
    monkeypatch.setattr(channel_rules, '_cache_path', lambda: str(cache))
    rules = channel_rules.get_rules()
    assert rules['version'] == BUNDLED_VERSION
    assert rules['classifier']['provinces'] == BUNDLED_RULES['classifier']['provinces']


def test_signature_contains_rule_version():
    assert channel_rules.signature().startswith(f'{BUNDLED_VERSION}:')
    assert channel_rules.get_version() == BUNDLED_VERSION


def test_invalid_payload_rejected():
    assert channel_rules._parse_payload(None) is None
    assert channel_rules._parse_payload({'version': 1}) is None
    assert channel_rules._parse_payload({'version': 1, 'classifier': {}, 'cleaner': {}}) is None
    bad_regex = copy.deepcopy(BUNDLED_RULES)
    bad_regex['classifier']['cctv'][0]['pattern'] = '('
    assert channel_rules._parse_payload(bad_regex) is None
    assert channel_rules._parse_payload(BUNDLED_RULES) is BUNDLED_RULES


def test_newer_cache_version_overrides_snapshot(tmp_path, monkeypatch):
    newer = copy.deepcopy(BUNDLED_RULES)
    newer['version'] = BUNDLED_VERSION + 1
    cache = tmp_path / 'newer_cache.json'
    cache.write_text(json.dumps(newer, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setattr(channel_rules, '_cache_path', lambda: str(cache))
    assert channel_rules.get_rules()['version'] == BUNDLED_VERSION + 1
    assert channel_rules.signature().startswith(f'{BUNDLED_VERSION + 1}:')
