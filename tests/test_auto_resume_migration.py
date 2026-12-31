"""启动自动续播的一次性迁移（PC）。

旧版本默认关闭，且加载时会把缺失的键按默认值写回 config.ini，
所以仅仅把默认值改成打开对老用户不起作用。这里钉住迁移的四条规则：
- 无标记 + 值为 False：改成打开并写标记；
- 无标记 + 值为 True：只写标记，值不动；
- 无标记 + 缺键：按默认打开并写标记；
- 已有标记：完全尊重用户当前的值，不再改动。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import config_manager as config_manager_module  # noqa: E402
from core.config_manager import ConfigManager  # noqa: E402


class _LogRecorder:
    def __init__(self):
        self.messages = []

    def info(self, message, *args, **kwargs):
        self.messages.append(str(message))

    def debug(self, message, *args, **kwargs):
        pass

    def warning(self, message, *args, **kwargs):
        pass

    def error(self, message, *args, **kwargs):
        pass


def _write_config(config_dir, body):
    (config_dir / 'config.ini').write_text(body, encoding='utf-8')


def _make_config(monkeypatch, config_dir):
    monkeypatch.setattr(config_manager_module, 'get_config_dir', lambda: str(config_dir))
    monkeypatch.setattr(config_manager_module, 'migrate_legacy_data', lambda **kwargs: [])
    ConfigManager.reset_instance()
    return ConfigManager()


def _flag(config):
    return config._parse_bool(config.get_value('Playback', 'auto_resume_default_migrated'))


def test_legacy_false_is_migrated_to_true_and_flag_written(tmp_path, monkeypatch):
    _write_config(tmp_path, '[Playback]\nauto_resume_last_channel = False\n')
    recorder = _LogRecorder()
    monkeypatch.setattr(config_manager_module, 'logger', recorder)
    try:
        config = _make_config(monkeypatch, tmp_path)
        settings = config.load_playback_settings()

        assert settings['auto_resume_last_channel'] is True
        assert config.get_value('Playback', 'auto_resume_last_channel') == 'True'
        assert _flag(config) is True
        # 迁移必须有日志说明原因
        assert any('启动自动续播迁移' in m for m in recorder.messages)
    finally:
        ConfigManager.reset_instance()


def test_existing_flag_keeps_user_value(tmp_path, monkeypatch):
    _write_config(
        tmp_path,
        '[Playback]\nauto_resume_last_channel = False\nauto_resume_default_migrated = True\n',
    )
    recorder = _LogRecorder()
    monkeypatch.setattr(config_manager_module, 'logger', recorder)
    try:
        config = _make_config(monkeypatch, tmp_path)
        settings = config.load_playback_settings()

        # 已迁移过：用户自己关掉的 False 必须保留，也不再打迁移日志
        assert settings['auto_resume_last_channel'] is False
        assert _flag(config) is True
        assert not any('启动自动续播迁移' in m for m in recorder.messages)
    finally:
        ConfigManager.reset_instance()


def test_user_turned_off_after_migration_is_not_reverted(tmp_path, monkeypatch):
    _write_config(tmp_path, '[Playback]\nauto_resume_last_channel = False\n')
    try:
        config = _make_config(monkeypatch, tmp_path)
        assert config.load_playback_settings()['auto_resume_last_channel'] is True
        # 迁移后用户自己关掉，重启不得再改回打开
        config.set_value('Playback', 'auto_resume_last_channel', 'False')
        config.flush()

        ConfigManager.reset_instance()
        reloaded = _make_config(monkeypatch, tmp_path)
        assert reloaded.load_playback_settings()['auto_resume_last_channel'] is False
    finally:
        ConfigManager.reset_instance()


def test_already_true_only_writes_flag(tmp_path, monkeypatch):
    _write_config(tmp_path, '[Playback]\nauto_resume_last_channel = True\n')
    try:
        config = _make_config(monkeypatch, tmp_path)
        settings = config.load_playback_settings()

        assert settings['auto_resume_last_channel'] is True
        assert _flag(config) is True
    finally:
        ConfigManager.reset_instance()


def test_missing_key_defaults_on_and_only_that_key_changes(tmp_path, monkeypatch):
    _write_config(tmp_path, '[Playback]\nhlg_infer_mode = compat\n')
    try:
        config = _make_config(monkeypatch, tmp_path)
        settings = config.load_playback_settings()

        assert settings['auto_resume_last_channel'] is True
        assert _flag(config) is True
        # 只影响这一个键：用户显式选的其他档位保持原样
        assert settings['hlg_infer_mode'] == 'compat'
        assert config.get_value('Playback', 'hlg_infer_mode') == 'compat'
    finally:
        ConfigManager.reset_instance()
