"""一个标题多地址：去重与合并层

判重仍只按播放地址，但改成「任意一条线路重合即算重复」：合并线路而不是留下两条；
首选线路（url）与本地优先顺序不变；同名不同地址仍是不同频道。
旧缓存/配置没有 urls 字段时按单线路处理。
"""
from services.channel_dedup_service import (
    ChannelDedupService,
    carry_over_channel_state,
    channel_line_label,
    channel_url_list,
    ensure_channel_urls,
    merge_channel_blocks,
    merge_channel_urls,
    next_channel_url,
)


def test_merge_channel_blocks_merges_lines_sharing_one_url():
    local = [{'name': '本地CCTV1', 'url': 'http://a/1', 'logo': 'http://img/1.png'}]
    sub = [{'name': '订阅CCTV1', 'url': 'http://b/9', 'urls': ['http://b/9', 'http://a/1']}]

    merged = merge_channel_blocks(local, sub)

    assert len(merged) == 1
    # 本地优先：保留下来的仍是本地那条，首选线路不变
    assert merged[0]['name'] == '本地CCTV1'
    assert merged[0]['url'] == 'http://a/1'
    assert channel_url_list(merged[0]) == ['http://a/1', 'http://b/9']


def test_deduplicate_merges_lines_and_keeps_primary():
    channels = [
        {'name': '主条', 'url': 'http://a/1', 'urls': ['http://a/1', 'http://a/2']},
        {'name': '重复', 'url': 'http://a/2', 'urls': ['http://a/2', 'http://a/3']},
    ]

    result = ChannelDedupService().deduplicate(channels)

    assert len(result) == 1
    assert result[0]['url'] == 'http://a/1'
    assert channel_url_list(result[0]) == ['http://a/1', 'http://a/2', 'http://a/3']


def test_same_name_different_urls_are_not_merged():
    channels = [
        {'name': 'CCTV-1', 'url': 'http://a/1080', 'resolution': '1920x1080'},
        {'name': 'CCTV-1', 'url': 'http://a/576', 'resolution': '720x576'},
    ]

    result = ChannelDedupService().deduplicate(channels)

    assert len(result) == 2
    assert [ch['url'] for ch in result] == ['http://a/1080', 'http://a/576']


def test_carry_over_state_matches_by_any_line():
    old = [{'url': 'http://a/1', 'urls': ['http://a/1', 'http://a/2'],
            'validity': 'valid', 'status': '有效', 'latency': 120}]
    # 重载后首选线路换成了原第二条线路
    new = [{'url': 'http://a/2', 'urls': ['http://a/2', 'http://a/1']}]

    carried = carry_over_channel_state(new, old)

    assert carried[0]['validity'] == 'valid'
    assert carried[0]['status'] == '有效'
    assert carried[0]['latency'] == 120


def test_channel_without_urls_field_is_single_line():
    legacy = {'name': '老缓存', 'url': 'http://a/1'}

    assert channel_url_list(legacy) == ['http://a/1']
    assert channel_line_label(legacy) == ''
    assert next_channel_url(legacy, ['http://a/1']) is None

    ensure_channel_urls(legacy)
    assert legacy['urls'] == ['http://a/1']


def test_ensure_channel_urls_normalizes_primary():
    channel = {'name': 'x', 'url': '', 'urls': ['http://a/1', 'http://a/2']}

    ensure_channel_urls(channel)

    assert channel['url'] == 'http://a/1'
    assert channel['urls'] == ['http://a/1', 'http://a/2']


def test_merge_channel_urls_adopts_primary_when_missing():
    kept = {'name': '空地址', 'url': ''}
    merge_channel_urls(kept, {'url': 'http://a/1', 'urls': ['http://a/1', 'http://a/2']})

    assert kept['url'] == 'http://a/1'
    assert kept['urls'] == ['http://a/1', 'http://a/2']


def test_next_channel_url_follows_line_order():
    channel = {'url': 'http://a/1', 'urls': ['http://a/1', 'http://a/2', 'http://a/3']}

    assert next_channel_url(channel, []) == 'http://a/1'
    assert next_channel_url(channel, ['http://a/1']) == 'http://a/2'
    assert next_channel_url(channel, ['http://a/1', 'http://a/2']) == 'http://a/3'
    assert next_channel_url(channel, ['http://a/1', 'http://a/2', 'http://a/3']) is None


def test_next_channel_url_ignores_url_case_in_host():
    channel = {'url': 'http://A.example/1', 'urls': ['http://A.example/1', 'http://a.example/2']}

    assert next_channel_url(channel, ['http://a.example/1']) == 'http://a.example/2'


def test_channel_line_label_reports_position():
    channel = {'url': 'http://a/2', 'urls': ['http://a/1', 'http://a/2', 'http://a/3']}

    assert channel_line_label(channel) == '2/3'
    assert channel_line_label({'url': 'http://a/1', 'urls': ['http://a/1']}) == ''
