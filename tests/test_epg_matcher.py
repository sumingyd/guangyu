"""EPG 频道匹配规则回归测试。

覆盖用户反馈的两类串台：
1. 吴江/靖江/镇江新闻综合 因"一字之差"被相似度兜底收敛到同一个 EPG 频道；
2. Astro AEC 在自己的 EPG 条目缺失时被相似度兜底顶到 Astro AOD。
"""

import pytest

from services.epg_matcher import EpgMatcher, _core_name, variant_base_name


@pytest.fixture(autouse=True)
def _clear_matcher_cache():
    EpgMatcher.clear_cache()
    yield
    EpgMatcher.clear_cache()


EPG = {
    '吴江新闻综合': '吴江新闻综合',
    '湛江新闻综合': '湛江新闻综合',
    '镇江1': '镇江1',
    '镇江2': '镇江2',
    'Astro AEC': 'Astro AEC',
    'Astro AOD': 'Astro AOD',
    'CCTV1': 'CCTV-1',
    'CCTV5': 'CCTV-5',
    '湖南卫视': '湖南卫视',
}


def test_exact_id_wins_over_name():
    assert EpgMatcher.match('完全不同的名字', EPG, tvg_id='CCTV5') == 'CCTV5'


def test_name_exact_match():
    assert EpgMatcher.match('湖南卫视', EPG) == '湖南卫视'


def test_generic_suffix_stripped_but_keeps_city_core():
    # 南京新闻综合 -> 核心词 南京，要求整词相等；这里没有南京条目，必须留空
    assert EpgMatcher.match('南京新闻综合', EPG) is None


def test_different_cities_never_cross_match():
    """靖江/镇江 与湛江只差一个字，也不允许互相顶替。"""
    assert EpgMatcher.match('靖江新闻综合', EPG) is None
    assert EpgMatcher.match('镇江新闻综合', EPG) is None
    # 自己有条目时照常命中
    assert EpgMatcher.match('吴江新闻综合', EPG) == '吴江新闻综合'


def test_generic_words_alone_are_not_enough():
    for name in ('新闻综合', '综合', '新闻', '高清', 'HD', '4K', '频道', '电视台'):
        assert EpgMatcher.match(name, EPG) is None, name
        assert _core_name(name) == ''


def test_astro_aec_missing_must_not_fall_back_to_aod():
    epg = {k: v for k, v in EPG.items() if k != 'Astro AEC'}
    assert EpgMatcher.match('Astro AEC', epg) is None
    assert EpgMatcher.match('Astro AOD', epg) == 'Astro AOD'


def test_astro_hd_variant_matches_itself():
    assert EpgMatcher.match('Astro AEC HD', EPG) == 'Astro AEC'
    assert EpgMatcher.match('Astro AOD HD', EPG) == 'Astro AOD'


def test_containment_is_not_a_match():
    # 不允许 "包含即命中"：CCTV1 不能吃掉 CCTV10
    epg = {'CCTV10': 'CCTV-10'}
    assert EpgMatcher.match('CCTV1', epg) is None
    epg = {'湖南卫视': '湖南卫视'}
    assert EpgMatcher.match('湖南', epg) is None


def test_ambiguous_candidates_are_left_blank():
    epg = {'ID_A': '新闻综合', 'ID_B': '新闻综合'}
    assert EpgMatcher.match('新闻综合', epg) is None
    # 核心词歧义同样留空：两个 EPG 频道都剥离成"南京"
    epg = {'ID_A': '南京新闻综合', 'ID_B': '南京综合'}
    assert EpgMatcher.match('南京高清', epg) is None


def test_cctv_alias_table_still_works():
    epg = {'CCTV1': 'CCTV-1', 'CCTV5': 'CCTV-5'}
    assert EpgMatcher.match('央视一套', epg) == 'CCTV1'
    assert EpgMatcher.match('CCTV1综合', epg) == 'CCTV1'


def test_match_detail_reports_tier_and_display_name():
    """UI 信息弹窗依赖的匹配元数据：epg id / display-name / 命中层级。"""
    d = EpgMatcher.match_detail('完全不同的名字', EPG, tvg_id='CCTV5')
    assert d['matched'] is True
    assert d['epg_id'] == 'CCTV5'
    assert d['epg_name'] == 'CCTV-5'
    assert d['tier'] == 'tvg-id 精确'

    d = EpgMatcher.match_detail('湖南卫视', EPG)
    assert d['tier'] == '频道名精确'


def test_match_detail_unmatched_is_explicit():
    d = EpgMatcher.match_detail('靖江新闻综合', EPG)
    assert d['matched'] is False
    assert d['epg_id'] is None
    assert d['tier'] == '未匹配'
    assert EpgMatcher.match('靖江新闻综合', EPG) is None


def test_alias_table_backfills_only_existing_epg_ids():
    """人工别名表：命中记为"别名表"层级；登记的 id 不在当前 EPG 数据里时不得凭空命中。"""
    epg = {'临淄TV-1': '临淄TV-1'}
    d = EpgMatcher.match_detail('临淄综合', epg, tvg_id='临淄综合', tvg_name='临淄综合')
    assert d['epg_id'] == '临淄TV-1'
    assert d['tier'] == '别名表'

    assert EpgMatcher.match('临淄综合', {'其他频道': '其他频道'}) is None


def test_index_cache_reuses_same_key():
    """同一 key 复用同一份索引对象，不再重复遍历全部 EPG 频道。"""
    key = ('names', 1, 'sig')
    first = EpgMatcher.get_cached_index(EPG, key)
    second = EpgMatcher.get_cached_index(EPG, key)
    assert first is second


def test_index_cache_rebuilds_on_new_key():
    """EPG 数据修订号 / 频道表指纹变化时 key 变化，必须重建索引。"""
    a = EpgMatcher.get_cached_index(EPG, ('names', 1, 'sig-a'))
    b = EpgMatcher.get_cached_index(EPG, ('names', 2, 'sig-a'))
    c = EpgMatcher.get_cached_index(EPG, ('names', 1, 'sig-b'))
    assert a is not b
    assert a is not c


def test_index_cache_no_key_is_not_cached():
    """不给 key 时不缓存，避免调用方拿到与传参不一致的索引。"""
    assert EpgMatcher.get_cached_index(EPG, None) is not EpgMatcher.get_cached_index(EPG, None)


def test_clear_cache_drops_index_cache():
    """EPG 数据/频道表变化后 clear_cache 必须让索引缓存一起失效。"""
    cached = EpgMatcher.get_cached_index(EPG, ('names', 1, 'sig'))
    EpgMatcher.clear_cache()
    assert EpgMatcher.get_cached_index(EPG, ('names', 1, 'sig')) is not cached
    assert set(EPG) == set(cached[0])


def test_match_with_explicit_index_matches_without_index():
    """显式传入索引与内部建索引的结果必须完全一致。"""
    index = EpgMatcher.build_index(EPG)
    for name, tvg_id in (('湖南卫视', None), ('完全不同的名字', 'CCTV5'),
                         ('CCTV1综合', None), ('靖江新闻综合', None)):
        with_index = EpgMatcher.match(name, EPG, tvg_id=tvg_id, index=index)
        EpgMatcher.clear_cache()
        built_inside = EpgMatcher.match(name, EPG, tvg_id=tvg_id)
        assert with_index == built_inside


# 央视频道的真实 EPG id/display-name（与线上缓存一致：4K 那一路是 CCTV164K）
CCTV_EPG = {
    'CCTV5': 'CCTV5',
    'CCTV5+': 'CCTV5+',
    'CCTV16': 'CCTV16',
    'CCTV164K': 'CCTV164K',
}


def test_cctv5_and_plus_match_their_own_entries():
    """CCTV5 与 CCTV5+ 是两条独立频道，必须各自命中自己。"""
    assert EpgMatcher.match('CCTV5', CCTV_EPG, comma_name='CCTV5') == 'CCTV5'
    assert EpgMatcher.match('CCTV5+', CCTV_EPG, comma_name='CCTV5+') == 'CCTV5+'
    assert EpgMatcher.match('CCTV-5+ 体育赛事', CCTV_EPG) == 'CCTV5+'


def test_cctv5_plus_never_falls_back_to_cctv5():
    """EPG 源只有 CCTV5 时，CCTV5+ 必须留空，不能顶到 CCTV5 的节目单。"""
    only_five = {'CCTV5': 'CCTV5'}
    assert EpgMatcher.match('CCTV5+', only_five, comma_name='CCTV5+') is None
    assert EpgMatcher.match('CCTV-5+', only_five) is None
    assert EpgMatcher.match('CCTV5+ 体育赛事', only_five) is None


def test_cctv16_and_4k_match_their_own_entries():
    """CCTV16 与 CCTV16-4K 各归各，4K 那一路要落在 CCTV164K 上。"""
    assert EpgMatcher.match('CCTV16', CCTV_EPG, comma_name='CCTV16') == 'CCTV16'
    assert EpgMatcher.match('CCTV16-4K', CCTV_EPG, comma_name='CCTV16-4K') == 'CCTV164K'
    assert EpgMatcher.match('CCTV16 4K', CCTV_EPG, comma_name='CCTV16 4K') == 'CCTV164K'


def test_4k_variant_never_falls_back_to_plain_channel():
    """EPG 源缺 4K 条目时留空，不许靠核心词回流到非 4K 那一路。"""
    only_16 = {'CCTV16': 'CCTV16'}
    assert EpgMatcher.match('CCTV16-4K', only_16, comma_name='CCTV16-4K') is None
    assert _core_name('CCTV16-4K') == ''
    assert _core_name('CCTV164K') == ''


def test_variant_marker_is_never_stripped_into_base_channel():
    """4K/8K/HDR 不许当通用词剥掉，否则变体频道会退化成基础频道的核心词。"""
    for name in ('CCTV16-4K', 'CCTV164K', 'CCTV8K', 'CCTV1 HDR'):
        assert _core_name(name) == '', name
    # 剥掉的只是通用词（体育赛事/高清），标记仍在，仍属于同一个频道
    assert _core_name('CCTV-5+ 体育赛事') == 'cctv5plus'
    assert _core_name('CCTV5+高清') == 'cctv5plus'


def test_core_index_keeps_variant_marker():
    """核心词索引里，变体标记不会被剥掉，基础频道与变体互不占用对方的键。"""
    index = EpgMatcher.build_index(CCTV_EPG)
    by_core_name = index[3]
    assert by_core_name.get('cctv16') == 'CCTV16'
    assert by_core_name.get('cctv5') == 'CCTV5'
    # 变体条目只按「带标记的全名」收录，基础频道的核心词永远不会落到这两个键上
    assert by_core_name.get('cctv164k') == 'CCTV164K'
    assert by_core_name.get('cctv5plus') == 'CCTV5+'


def test_variant_base_name_strips_variant_suffix_only():
    """弱候选只剥 4K/8K/HDR 后缀，PLUS 是独立频道不剥。"""
    assert variant_base_name('CCTV16-4K') == 'CCTV16'
    assert variant_base_name('CCTV16 4K') == 'CCTV16'
    assert variant_base_name('CCTV16-8K') == 'CCTV16'
    assert variant_base_name('CCTV16-HDR') == 'CCTV16'
    assert variant_base_name('CCTV5+') == 'CCTV5+'
    assert variant_base_name('CCTV16') == 'CCTV16'
    assert variant_base_name('4K') == '4K'
    assert variant_base_name('') == ''


# 多源合并后的同一频道：两个源各自用一个 id，display-name 相同
MERGED_EPG = {
    'cctv1.cn': 'CCTV-1',
    'CCTV1': 'CCTV-1',
}


def test_tvg_id_wins_over_same_name_ambiguity():
    """同名不同 id 并存时，频道自带的 tvg_id 在合并表里存在就直接用它。"""
    detail = EpgMatcher.match_detail('CCTV-1', MERGED_EPG, tvg_id='CCTV1')

    assert detail['matched'] is True
    assert detail['epg_id'] == 'CCTV1'
    assert detail['tier'] == 'tvg-id 精确'
    assert detail['ambiguous'] is False
    # 没有 tvg_id 时才留空，不能随便挑一个源的数据
    assert EpgMatcher.match('CCTV-1', MERGED_EPG) is None


def test_tvg_id_decision_is_logged_with_candidates(caplog):
    """按 tvg_id 定案要能在日志里看到同名候选与最终选择。"""
    caplog.set_level('INFO')

    EpgMatcher.match_detail('CCTV-1', MERGED_EPG, tvg_id='CCTV1')

    line = next(r.message for r in caplog.records if '按 tvg_id 定案' in r.message)
    assert 'cctv1.cn' in line and 'CCTV1' in line
    assert '选择' in line


def test_ambiguity_without_usable_tvg_id_logs_candidates_and_reason(caplog):
    """tvg_id 不在合并表里时留空，并说明命中候选与留空理由。"""
    caplog.set_level('INFO')

    detail = EpgMatcher.match_detail('CCTV-1', {'a1': 'CCTV-1', 'b1': 'CCTV-1'},
                                     tvg_id='CCTV1', tvg_name='CCTV-1')

    assert detail['matched'] is False
    assert detail['ambiguous'] is True
    line = next(r.message for r in caplog.records if '歧义留空' in r.message)
    assert 'a1' in line and 'b1' in line
    assert '不在当前 EPG 表中' in line


