"""收藏单一真源测试。

覆盖：FavoritesService 的幂等写入/整体替换，以及 Android 桥接依赖的 JSON 契约。
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.favorites_service import FavoritesService


class _FakeConfig:
    """FavoritesService 所需的最小配置门面。"""

    def __init__(self):
        self.values = {}
        self.save_calls = 0

    def get_value(self, section, key, default=None):
        return self.values.get((section, key), default)

    def set_value(self, section, key, value):
        self.values[(section, key)] = value

    def remove_option(self, section, key):
        self.values.pop((section, key), None)

    def save_config(self, immediate=False):
        self.save_calls += 1
        return True

    def flush(self):
        return True


def test_set_favorite_is_idempotent():
    config = _FakeConfig()
    service = FavoritesService(config)
    channel = {'url': 'http://live/1.m3u8', 'name': 'CCTV-1', 'logo': 'l.png', 'group': '央视'}

    assert service.set_favorite(channel, True) is True
    assert service.get_favorite_urls() == ['http://live/1.m3u8']
    saves_after_add = config.save_calls

    # 重复设置同一状态不应再写配置
    assert service.set_favorite(channel, True) is True
    assert config.save_calls == saves_after_add

    assert service.set_favorite(channel, False) is False
    assert service.get_favorite_urls() == []
    assert service.set_favorite(channel, False) is False


def test_replace_favorites_keeps_metadata_and_drops_removed():
    config = _FakeConfig()
    service = FavoritesService(config)
    service.set_favorite(
        {'url': 'http://live/1.m3u8', 'name': 'CCTV-1', 'logo': '1.png', 'group': '央视', 'tvg_id': 'cctv1'},
        True,
    )

    count = service.replace_favorites([
        {'url': 'http://live/1.m3u8'},          # 已存在：保留名称/台标
        {'url': 'http://live/2.m3u8', 'name': 'CCTV-2'},  # 新增
        {'url': 'http://live/2.m3u8', 'name': '重复项'},   # 同 URL 去重
    ])

    assert count == 2
    favorites = service.get_favorites()
    assert [f['url'] for f in favorites] == ['http://live/1.m3u8', 'http://live/2.m3u8']
    assert favorites[0]['name'] == 'CCTV-1'
    assert favorites[0]['tvg_id'] == 'cctv1'
    assert favorites[1]['name'] == 'CCTV-2'

    # 整体替换为只保留第二条：第一条被移除
    assert service.replace_favorites([{'url': 'http://live/2.m3u8'}]) == 1
    assert service.get_favorite_urls() == ['http://live/2.m3u8']


def test_android_bridge_favorites_contract(monkeypatch):
    """Kotlin 侧依赖的 JSON 契约：set/get/replace 三个入口的返回结构。"""
    python_dir = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'android', 'app', 'src', 'main', 'python',
    )
    monkeypatch.syspath_prepend(python_dir)
    import android_bridge

    config = _FakeConfig()

    class _Ctx:
        def get_config(self):
            return config

        def get_all_channels(self):
            return [{
                'url': 'http://live/1.m3u8', 'name': 'CCTV-1',
                'logo': '1.png', 'group': '央视', 'tvg_id': 'cctv1',
            }]

    monkeypatch.setattr(android_bridge, '_get_ctx', lambda: _Ctx())
    monkeypatch.setattr(android_bridge, '_favorites_service', None)

    added = json.loads(android_bridge.set_favorite('http://live/2.m3u8', 'true', 'CCTV-2'))
    assert added['present'] is True and added['count'] == 1

    listed = json.loads(android_bridge.get_favorites_json())
    assert listed['urls'] == ['http://live/2.m3u8']

    replaced = json.loads(android_bridge.replace_favorite_urls(
        '["http://live/1.m3u8", "http://live/2.m3u8", "http://live/3.m3u8"]'
    ))
    assert replaced['count'] == 3

    final = json.loads(android_bridge.get_favorites_json())
    by_url = {f['url']: f for f in final['favorites']}
    # 频道表里已有的 URL 补齐元数据；已有的空台标不覆盖
    assert by_url['http://live/1.m3u8']['name'] == 'CCTV-1'
    assert by_url['http://live/1.m3u8']['tvg_id'] == 'cctv1'
    assert by_url['http://live/2.m3u8']['name'] == 'CCTV-2'
