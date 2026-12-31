"""一个标题多地址：解析层

同一个 #EXTINF 下面连续写多行地址时，这些地址是同一条频道的多条线路：
条目只有一条、名称与分组沿用这个 #EXTINF，不再生成用地址推导名字的独立条目。
"""
from services.m3u_parser import parse_m3u_content

MULTI_URL_M3U = '''#EXTM3U x-tvg-url="http://epg.example/e.xml"
#EXTINF:-1 tvg-id="cctv1" tvg-name="CCTV1" tvg-logo="http://logo.example/1.png" group-title="央视",CCTV-1 综合
http://a.example/cctv1-1.m3u8
http://b.example/cctv1-2.m3u8
http://a.example/cctv1-1.m3u8
http://c.example/cctv1-3.m3u8
#EXTINF:-1 group-title="卫视",湖南卫视
http://d.example/hunan.m3u8
'''


def test_multi_url_lines_become_one_channel_with_all_lines():
    channels, _ = parse_m3u_content(MULTI_URL_M3U)

    assert len(channels) == 2
    cctv = channels[0]
    assert cctv['name'] == 'CCTV-1 综合'
    assert cctv['url'] == 'http://a.example/cctv1-1.m3u8'
    assert cctv['urls'] == [
        'http://a.example/cctv1-1.m3u8',
        'http://b.example/cctv1-2.m3u8',
        'http://c.example/cctv1-3.m3u8',
    ]


def test_multi_url_lines_does_not_create_numeric_name_entries():
    channels, _ = parse_m3u_content(MULTI_URL_M3U)

    # 之前第 2、3 行地址会变成用地址里的数字命名的独立条目（如 1238 / 38）
    assert [ch['name'] for ch in channels] == ['CCTV-1 综合', '湖南卫视']


def test_multi_url_lines_keep_extinf_metadata():
    channels, _ = parse_m3u_content(MULTI_URL_M3U)

    cctv = channels[0]
    assert cctv['group'] == '央视'
    assert cctv['tvg_id'] == 'cctv1'
    assert cctv['logo'] == 'http://logo.example/1.png'


def test_multi_url_lines_dedup_within_same_entry():
    stats = {}
    channels, _ = parse_m3u_content(MULTI_URL_M3U, stats=stats)

    # 第三条重复写了第一条地址，只保留一次
    assert channels[0]['urls'].count('http://a.example/cctv1-1.m3u8') == 1
    assert stats['multi_url_lines'] == 2


def test_single_url_entry_still_single_line():
    channels, _ = parse_m3u_content(MULTI_URL_M3U)

    hunan = channels[1]
    assert hunan['url'] == 'http://d.example/hunan.m3u8'
    assert hunan['urls'] == ['http://d.example/hunan.m3u8']


def test_multi_url_block_ends_at_next_extinf():
    content = (
        '#EXTM3U\n'
        '#EXTINF:-1,A\n'
        'http://a/1\n'
        'http://a/2\n'
        '#EXTINF:-1,B\n'
        'http://b/1\n'
    )
    channels, _ = parse_m3u_content(content)

    assert [ch['name'] for ch in channels] == ['A', 'B']
    assert channels[0]['urls'] == ['http://a/1', 'http://a/2']
    assert channels[1]['urls'] == ['http://b/1']


def test_multi_url_block_accepts_extvlcopt_between_urls():
    content = (
        '#EXTM3U\n'
        '#EXTINF:-1,A\n'
        'http://a/1\n'
        '#EXTVLCOPT:http-user-agent=test\n'
        'http://a/2\n'
    )
    channels, _ = parse_m3u_content(content)

    assert len(channels) == 1
    assert channels[0]['urls'] == ['http://a/1', 'http://a/2']
