"""订阅源稳定标识（source_id）测试。

覆盖：老配置自动补齐并落盘、重启后保持不变、增删重排与重复 ID 的修复。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import config_manager as config_manager_module
from core.config_manager import ConfigManager


def _make_sandbox_config(monkeypatch, config_dir):
    monkeypatch.setattr(config_manager_module, 'get_config_dir', lambda: str(config_dir))
    monkeypatch.setattr(config_manager_module, 'migrate_legacy_data', lambda **kwargs: [])
    ConfigManager.reset_instance()
    return ConfigManager()


def _write_legacy_config(tmp_path, text):
    (tmp_path / 'config.ini').write_text(text, encoding='utf-8')


LEGACY_SOURCES = """[PlaylistSources]
count = 2
url_0 = http://example.com/a.m3u
name_0 = A
enabled_0 = True
last_update_0 =
url_1 = http://example.com/b.m3u
name_1 = B
enabled_1 = False
last_update_1 =
"""


def test_legacy_playlist_sources_get_stable_ids(tmp_path, monkeypatch):
    try:
        _write_legacy_config(tmp_path, LEGACY_SOURCES)
        config = _make_sandbox_config(monkeypatch, tmp_path)

        sources = config.load_playlist_sources()
        assert len(sources) == 2
        first_ids = [s['source_id'] for s in sources]
        assert all(first_ids), "老配置必须补齐 source_id"
        assert len(set(first_ids)) == 2, "不同源不能共用同一个 source_id"

        config.flush()
        text = (tmp_path / 'config.ini').read_text(encoding='utf-8')
        assert f'source_id_0 = {first_ids[0]}' in text
        assert f'source_id_1 = {first_ids[1]}' in text

        # 模拟重启：重新构造单例后 ID 必须保持不变
        ConfigManager.reset_instance()
        reloaded = _make_sandbox_config(monkeypatch, tmp_path)
        assert [s['source_id'] for s in reloaded.load_playlist_sources()] == first_ids
    finally:
        ConfigManager.reset_instance()


def test_playlist_source_ids_survive_delete_and_reorder(tmp_path, monkeypatch):
    try:
        _write_legacy_config(tmp_path, LEGACY_SOURCES)
        config = _make_sandbox_config(monkeypatch, tmp_path)
        sources = config.load_playlist_sources()
        a_id, b_id = sources[0]['source_id'], sources[1]['source_id']

        # 删除第一条：剩余源 ID 不变
        config.save_playlist_sources(sources[1:])
        assert config.load_playlist_sources()[0]['source_id'] == b_id

        # 重新加回一条并调换顺序：每条源跟随自己的 ID
        config.save_playlist_sources([
            {'url': 'http://example.com/b.m3u', 'name': 'B', 'enabled': True,
             'source_id': b_id},
            {'url': 'http://example.com/a.m3u', 'name': 'A', 'enabled': False,
             'source_id': a_id},
        ])
        reloaded = config.load_playlist_sources()
        assert reloaded[0]['source_id'] == b_id
        assert reloaded[1]['source_id'] == a_id
    finally:
        ConfigManager.reset_instance()


def test_duplicate_source_ids_are_repaired(tmp_path, monkeypatch):
    try:
        _write_legacy_config(
            tmp_path,
            """[PlaylistSources]
count = 2
source_id_0 = duplicated
url_0 = http://example.com/a.m3u
name_0 = A
enabled_0 = True
source_id_1 = duplicated
url_1 = http://example.com/b.m3u
name_1 = B
enabled_1 = False
""",
        )
        config = _make_sandbox_config(monkeypatch, tmp_path)
        sources = config.load_playlist_sources()
        ids = [s['source_id'] for s in sources]
        assert ids[0] == 'duplicated'
        assert ids[1] != 'duplicated' and ids[1]
        config.flush()

        ConfigManager.reset_instance()
        reloaded = _make_sandbox_config(monkeypatch, tmp_path)
        assert [s['source_id'] for s in reloaded.load_playlist_sources()] == ids
    finally:
        ConfigManager.reset_instance()


def test_save_assigns_id_for_new_source(tmp_path, monkeypatch):
    try:
        config = _make_sandbox_config(monkeypatch, tmp_path)
        config.save_playlist_sources([{'url': 'http://example.com/new.m3u', 'name': 'New'}])
        source = config.load_playlist_sources()[0]
        assert source['source_id']
        config.flush()
    finally:
        ConfigManager.reset_instance()


def test_legacy_epg_sources_get_stable_ids(tmp_path, monkeypatch):
    try:
        _write_legacy_config(
            tmp_path,
            """[EPGSources]
count = 1
url_0 = http://example.com/epg.xml
name_0 = EPG
last_update_0 =
""",
        )
        config = _make_sandbox_config(monkeypatch, tmp_path)
        sources = config.load_epg_sources()
        assert sources and sources[0]['source_id']
        source_id = sources[0]['source_id']
        config.flush()

        ConfigManager.reset_instance()
        reloaded = _make_sandbox_config(monkeypatch, tmp_path)
        assert reloaded.load_epg_sources()[0]['source_id'] == source_id
    finally:
        ConfigManager.reset_instance()
