"""路径解析与数据迁移测试（Windows / macOS / Linux 三端用户目录）。"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import app_paths


@pytest.fixture(autouse=True)
def _reset_path_state():
    app_paths.reset_for_tests()
    yield
    app_paths.reset_for_tests()


def _clear_platform_env(monkeypatch):
    for key in ('ANDROID_ARGUMENT', 'IPTV_DATA_DIR', 'IPTV_CONFIG_DIR'):
        monkeypatch.delenv(key, raising=False)


def test_windows_uses_appdata_and_localappdata(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, 'platform', 'win32')
    _clear_platform_env(monkeypatch)
    monkeypatch.setenv('APPDATA', str(tmp_path / 'Roaming'))
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'Local'))

    assert app_paths.get_config_dir() == str(tmp_path / 'Roaming' / 'GuangYu')
    assert app_paths.get_cache_dir() == str(tmp_path / 'Local' / 'GuangYu')
    assert app_paths.get_log_dir() == app_paths.get_config_dir()


def test_macos_uses_application_support_and_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, 'platform', 'darwin')
    _clear_platform_env(monkeypatch)
    monkeypatch.setattr(os.path, 'expanduser', lambda p: str(tmp_path) if p == '~' else p)

    assert app_paths.get_config_dir() == str(
        tmp_path / 'Library' / 'Application Support' / 'GuangYu')
    assert app_paths.get_cache_dir() == str(tmp_path / 'Library' / 'Caches' / 'GuangYu')


def test_linux_uses_xdg_config_and_cache_home(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, 'platform', 'linux')
    _clear_platform_env(monkeypatch)
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path / 'xdg-config'))
    monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path / 'xdg-cache'))

    assert app_paths.get_config_dir() == str(tmp_path / 'xdg-config' / 'GuangYu')
    assert app_paths.get_cache_dir() == str(tmp_path / 'xdg-cache' / 'GuangYu')


def test_migrate_legacy_files_and_dirs(tmp_path):
    legacy = tmp_path / 'legacy'
    legacy.mkdir()
    new_config = tmp_path / 'user-config'
    new_cache = tmp_path / 'user-cache'

    (legacy / 'config.ini').write_text('[Player]\nvolume = 35\n', encoding='utf-8')
    (legacy / 'resume_positions.json').write_text('{"u": {"position": 30}}', encoding='utf-8')
    (legacy / 'bookmarks.json').write_text('{"u": []}', encoding='utf-8')
    (legacy / 'logo_cache').mkdir()
    (legacy / 'logo_cache' / 'cctv1.png').write_bytes(b'logo')
    (legacy / 'screenshots').mkdir()
    (legacy / 'screenshots' / 'shot.png').write_bytes(b'shot')

    migrated = app_paths.migrate_legacy_data(
        config_dir=str(new_config), cache_dir=str(new_cache), legacy_dir=str(legacy))

    assert (new_config / 'config.ini').read_text(encoding='utf-8') == '[Player]\nvolume = 35\n'
    assert (new_config / 'resume_positions.json').exists()
    assert (new_config / 'bookmarks.json').exists()
    assert (new_cache / 'logo_cache' / 'cctv1.png').read_bytes() == b'logo'
    assert (new_cache / 'screenshots' / 'shot.png').read_bytes() == b'shot'
    assert len(migrated) == 5
    # 迁移必须留下可读记录
    migration_log = new_config / 'migration.log'
    assert migration_log.exists()
    assert '迁移' in migration_log.read_text(encoding='utf-8')
    # 回退策略：复制而非移动，迁移失败也不会丢旧数据
    assert (legacy / 'config.ini').exists()


def test_migrate_does_not_overwrite_existing_user_config(tmp_path):
    legacy = tmp_path / 'legacy'
    legacy.mkdir()
    new_config = tmp_path / 'user-config'
    new_config.mkdir()
    (legacy / 'config.ini').write_text('[Player]\nvolume = 10\n', encoding='utf-8')
    (legacy / 'bookmarks.json').write_text('{"old": []}', encoding='utf-8')
    (new_config / 'config.ini').write_text('[Player]\nvolume = 80\n', encoding='utf-8')

    migrated = app_paths.migrate_legacy_data(
        config_dir=str(new_config), cache_dir=str(tmp_path / 'user-cache'),
        legacy_dir=str(legacy))

    assert migrated == []
    assert 'volume = 80' in (new_config / 'config.ini').read_text(encoding='utf-8')
    assert not (new_config / 'bookmarks.json').exists()


def test_unwritable_user_dir_falls_back_to_legacy_dir(tmp_path, monkeypatch):
    blocker = tmp_path / 'blocked'
    blocker.write_text('not a directory', encoding='utf-8')
    legacy = tmp_path / 'legacy'

    monkeypatch.setattr(app_paths, '_preferred_config_dir',
                        lambda: str(blocker / 'GuangYu'))
    monkeypatch.setattr(app_paths, 'get_legacy_base_dir', lambda: str(legacy))

    resolved = app_paths.get_config_dir()

    assert resolved == str(legacy)
    messages = app_paths.get_degraded_messages()
    assert any('不可写' in m for m in messages)
    # 降级必须留下用户可读记录
    record = legacy / 'path_fallback.log'
    assert record.exists()
    assert '不可写' in record.read_text(encoding='utf-8')


# ----------------------------------------------------------------------
# Android 共享目录布局（/sdcard/GuangYu）
# ----------------------------------------------------------------------

def _android_env(tmp_path, monkeypatch):
    monkeypatch.setenv('ANDROID_ARGUMENT', '1')
    root = tmp_path / 'sdcard' / 'GuangYu'
    private = tmp_path / 'android-data' / 'GuangYu'
    monkeypatch.setenv('IPTV_DATA_DIR', str(root))
    monkeypatch.setenv('IPTV_PUBLIC_ROOT', str(root))
    monkeypatch.setenv('IPTV_PRIVATE_ROOT', str(private))
    monkeypatch.delenv('IPTV_CONFIG_DIR', raising=False)
    return root, private


def test_android_detected_by_explicit_marker(tmp_path, monkeypatch):
    """Chaquopy 下 sys.platform 为 linux，必须靠 IPTV_ANDROID 标记识别为 Android。"""
    monkeypatch.delenv('ANDROID_ARGUMENT', raising=False)
    monkeypatch.setenv('IPTV_ANDROID', '1')
    root = tmp_path / 'sdcard' / 'GuangYu'
    monkeypatch.setenv('IPTV_DATA_DIR', str(root))
    monkeypatch.setenv('IPTV_PUBLIC_ROOT', str(root))
    monkeypatch.setenv('IPTV_PRIVATE_ROOT', str(tmp_path / 'private' / 'GuangYu'))

    assert app_paths.get_config_dir() == str(root / 'config')
    assert app_paths.get_log_dir() == str(root / 'logs')


def test_android_layout_creates_five_subdirs(tmp_path, monkeypatch):
    root, _ = _android_env(tmp_path, monkeypatch)

    created = app_paths.ensure_android_layout(str(root))

    for name in ('config', 'logs', 'cache', 'data', 'exports'):
        assert (root / name).is_dir(), name
    assert len(created) == 5
    assert app_paths.get_config_dir() == str(root / 'config')
    assert app_paths.get_log_dir() == str(root / 'logs')
    assert app_paths.get_cache_dir() == str(root / 'cache')
    assert app_paths.get_data_dir() == str(root / 'data')
    assert app_paths.get_export_dir() == str(root / 'exports')

    info = app_paths.get_storage_info()
    assert info['shared'] is True
    assert info['root'] == str(root)


def test_android_migration_classifies_and_is_idempotent(tmp_path, monkeypatch):
    root, private = _android_env(tmp_path, monkeypatch)
    legacy = private.parent / 'ISEP'
    legacy.mkdir(parents=True)
    (legacy / 'config.ini').write_text('[Player]\nvolume = 30\n', encoding='utf-8')
    (legacy / 'app.log').write_text('log line\n', encoding='utf-8')
    (legacy / 'favorites.json').write_text('{"items": []}', encoding='utf-8')
    (legacy / 'logo_cache').mkdir()
    (legacy / 'logo_cache' / 'cctv1.png').write_bytes(b'logo')

    migrated = app_paths.migrate_android_layout(str(root), str(private))

    assert (root / 'config' / 'config.ini').exists()
    assert (root / 'logs' / 'app.log').exists()
    assert (root / 'data' / 'favorites.json').exists()
    assert (root / 'cache' / 'logo_cache' / 'cctv1.png').read_bytes() == b'logo'
    assert len(migrated) == 4
    # 全部迁移成功后删除旧目录，避免两份互不一致的数据
    assert not legacy.exists()
    marker = app_paths._read_layout_marker(str(root))
    assert str(legacy) in marker['migrated_sources']

    # 幂等：重复调用不再产生迁移结果
    assert app_paths.migrate_android_layout(str(root), str(private)) == []


def test_android_migration_keeps_source_when_unhandled_items_exist(tmp_path, monkeypatch):
    root, private = _android_env(tmp_path, monkeypatch)
    legacy = private.parent / 'ISEP'
    legacy.mkdir(parents=True)
    (legacy / 'config.ini').write_text('[Player]\nvolume = 30\n', encoding='utf-8')
    (legacy / 'unknown_thing.bin').write_bytes(b'x')

    app_paths.migrate_android_layout(str(root), str(private))

    assert (root / 'config' / 'config.ini').exists()
    assert (root / 'data' / 'unknown_thing.bin').exists()
    # 未知文件已迁到 data/，旧目录被清理
    assert not legacy.exists()


def test_android_migration_does_not_overwrite_existing_config(tmp_path, monkeypatch):
    root, private = _android_env(tmp_path, monkeypatch)
    app_paths.ensure_android_layout(str(root))
    (root / 'config' / 'config.ini').write_text('[Player]\nvolume = 80\n', encoding='utf-8')
    legacy = private.parent / 'ISEP'
    legacy.mkdir(parents=True)
    (legacy / 'config.ini').write_text('[Player]\nvolume = 10\n', encoding='utf-8')

    app_paths.migrate_android_layout(str(root), str(private))

    assert 'volume = 80' in (root / 'config' / 'config.ini').read_text(encoding='utf-8')


def test_android_migration_merges_previous_layout_when_switching_to_shared(tmp_path, monkeypatch):
    """私有目录已升级为分类布局后，授予权限切到共享目录时按子目录合并。"""
    root, private = _android_env(tmp_path, monkeypatch)
    app_paths.ensure_android_layout(str(private))
    (private / 'config' / 'config.ini').write_text('[Player]\nvolume = 42\n', encoding='utf-8')
    logo = private / 'cache' / 'logo_cache'
    logo.mkdir(parents=True)
    (logo / 'cctv1.png').write_bytes(b'logo')

    app_paths.migrate_android_layout(str(root), str(private))

    assert (root / 'config' / 'config.ini').exists()
    assert (root / 'cache' / 'logo_cache' / 'cctv1.png').read_bytes() == b'logo'
    assert not private.exists()


def test_android_switch_merges_old_app_log_into_new(tmp_path, monkeypatch):
    """切到共享目录时旧 app.log 续写进新 app.log，而不是「目标已存在就跳过」后随源目录被删。"""
    root, private = _android_env(tmp_path, monkeypatch)
    app_paths.ensure_android_layout(str(root))
    (root / 'logs' / 'app.log').write_text('[trace] 新一段 授权后启动\n', encoding='utf-8')
    old_log = private / 'logs' / 'app.log'
    old_log.parent.mkdir(parents=True)
    old_log.write_text('[trace] 旧一段 授权前启动\n', encoding='utf-8')

    app_paths.migrate_android_layout(str(root), str(private))

    merged = (root / 'logs' / 'app.log').read_text(encoding='utf-8')
    assert '[trace] 新一段 授权后启动' in merged
    assert '[trace] 旧一段 授权前启动' in merged
    # 新内容在前、旧内容在后，中间是带来源与时间的分隔标记
    assert merged.index('新一段') < merged.index('上一段日志') < merged.index('旧一段')
    # 合并成功才删旧文件，旧目录不残留
    assert not old_log.exists()
    assert not private.exists()


def test_android_switch_keeps_old_log_when_merge_fails(tmp_path, monkeypatch):
    """合并失败时保留旧文件与源目录，绝不能删掉切换前的现场。"""
    root, private = _android_env(tmp_path, monkeypatch)
    app_paths.ensure_android_layout(str(root))
    # 目标写成目录：open('ab') 必然抛 IsADirectoryError，模拟写入失败
    (root / 'logs' / 'app.log').mkdir()
    old_log = private / 'logs' / 'app.log'
    old_log.parent.mkdir(parents=True)
    old_log.write_text('[trace] 旧一段 授权前启动\n', encoding='utf-8')

    app_paths.migrate_android_layout(str(root), str(private))

    assert old_log.exists()
    assert old_log.read_text(encoding='utf-8') == '[trace] 旧一段 授权前启动\n'
    assert private.exists()
