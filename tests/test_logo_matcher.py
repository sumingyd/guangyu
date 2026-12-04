# -*- coding: utf-8 -*-
"""台标匹配：索引 + 规则分级，重点覆盖歧义与串台场景。"""
from services.logo_matcher import LogoMatcher


def _stem(matcher, name):
    url = matcher.match(name)
    assert url, f'{name} 未匹配到台标'
    return url.rsplit('/', 1)[-1][:-4]


def test_cctv_number_and_plus_are_distinct():
    matcher = LogoMatcher(stems=('CCTV1', 'CCTV5', 'CCTV5+', 'CCTV10', 'CCTV16', 'CCTV16五环'))
    assert _stem(matcher, 'CCTV-1 综合') == 'CCTV1'
    assert _stem(matcher, 'CCTV-10 科教') == 'CCTV10'
    assert _stem(matcher, 'CCTV-5 体育') == 'CCTV5'
    assert _stem(matcher, 'CCTV-5+ 体育赛事') == 'CCTV5+'
    assert _stem(matcher, 'CCTV5') == 'CCTV5'
    assert _stem(matcher, 'CCTV5+') == 'CCTV5+'
    assert _stem(matcher, 'CCTV16 五环') == 'CCTV16五环'


def test_fullwidth_and_quality_suffix():
    matcher = LogoMatcher(stems=('CCTV5+', 'CCTV5', '湖南卫视', '浙江卫视4K'))
    assert _stem(matcher, 'ＣＣＴＶ５＋') == 'CCTV5+'
    assert _stem(matcher, 'CCTV-5+（高清）') == 'CCTV5+'
    assert _stem(matcher, '湖南卫视HD') == '湖南卫视'
    assert _stem(matcher, '浙江卫视 4K') == '浙江卫视4K'


def test_bare_province_prefers_satellite():
    matcher = LogoMatcher(stems=('湖南卫视', '湖南都市', '山东卫视', '山东齐鲁'))
    assert _stem(matcher, '湖南') == '湖南卫视'
    assert _stem(matcher, '山东') == '山东卫视'
    # 明确写了地方台时仍按名字精确匹配
    assert _stem(matcher, '湖南都市') == '湖南都市'


def test_region_prefix_channel():
    matcher = LogoMatcher(stems=('济南新闻', '济南综合', '周口综合'))
    assert _stem(matcher, '山东济南新闻综合') == '济南新闻'
    assert _stem(matcher, '河南周口综合') == '周口综合'


def test_alias_exceptions():
    matcher = LogoMatcher(stems=('CCTV7', 'CCTV17', 'CCTV16', 'CCTV16五环',
                                 'CCTV5+', 'CETV1', '澳门电视台'))
    assert _stem(matcher, '国防军事') == 'CCTV7'
    assert _stem(matcher, '农业农村') == 'CCTV17'
    assert _stem(matcher, '奥林匹克') == 'CCTV16'
    assert _stem(matcher, '五环') == 'CCTV16五环'
    assert _stem(matcher, '体育赛事') == 'CCTV5+'
    assert _stem(matcher, '中国教育1台') == 'CETV1'
    assert _stem(matcher, '澳视') == '澳门电视台'


def test_ambiguous_names_are_not_guessed():
    matcher = LogoMatcher(stems=('泰州2台', '泰州3台', '泰州新闻综合',
                                 '南京少儿', '南京生活', '南京十八'))
    assert matcher.match('泰州') is None
    assert matcher.match('南京') is None


def test_no_false_positive_for_missing_city_channel():
    matcher = LogoMatcher(stems=('青州综合', '青州文旅', '开封新闻综合'))
    assert matcher.match('青岛新闻综合') is None
    assert matcher.match('邯郸新闻综合') is None


def test_stem_exact_stays_conservative():
    matcher = LogoMatcher(stems=('济南新闻',))
    assert matcher.match_stem_exact('济南新闻') == '济南新闻'
    # 本地文件名查找不做地区前缀/相似度推断
    assert matcher.match_stem_exact('山东济南新闻综合') is None


def test_bundled_index_is_not_empty():
    from services.logo_index import get_stems
    stems = get_stems()
    assert stems
    assert 'CCTV1' in stems
