"""扫描地址与播放地址的色彩标签匹配测试。"""


def test_color_tag_key_matches_multicast_and_proxy():
    from utils.hdr_detect import _color_tag_key
    assert _color_tag_key('rtp://239.21.2.172:5002') == '239.21.2.172:5002'
    assert _color_tag_key(
        'http://192.168.50.18:20231/rtp/239.21.2.172:5002?fcc=150.138.8.132:8027'
    ) == '239.21.2.172:5002'


def test_registered_sps_matches_proxy_url():
    from utils.hdr_detect import get_color_tags, register_color_tags
    tags = {'transfer': 'hlg', 'primaries': 'bt2020'}
    register_color_tags('rtp://239.21.9.99:5002', tags)
    assert get_color_tags(
        'http://192.168.50.18:20231/rtp/239.21.9.99:5002?fcc=x'
    ) == tags
