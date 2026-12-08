"""播放默认值的单一来源回归。

历史上播放默认值在 ``config_manager`` 的保存/读取、``mpv_player_service``
的服务层回退、设置页“恢复默认”四处各写一份，``network_timeout_sec``
更出现过 30 与 10 两套。现在统一引用
``core.config_manager.PLAYBACK_SETTINGS_DEFAULTS``，本测试钉住调用方。
"""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config_manager import PLAYBACK_SETTINGS_DEFAULTS  # noqa: E402


def test_service_fallback_uses_shared_defaults():
    import services.mpv_player_service as service

    with patch("core.config_manager.ConfigManager", side_effect=RuntimeError("no config")):
        settings = service._load_playback_settings()

    mismatched = {
        key: settings.get(key) for key, value in PLAYBACK_SETTINGS_DEFAULTS.items()
        if settings.get(key) != value
    }
    assert not mismatched, f"服务层回退默认值与默认值表不一致: {mismatched}"


def test_settings_reset_uses_shared_playback_defaults():
    from controllers.settings_file_ops import SettingsFileOperations

    # 设置页控件名 -> 默认值表的配置键
    widgets = {
        "network_timeout_combo": "network_timeout_sec",
        "rtsp_transport_combo": "rtsp_transport",
        "hwdec_combo": "hwdec",
        "audio_passthrough_combo": "audio_passthrough",
        "hdr_output_mode_combo": "hdr_output_mode",
        "vo_combo": "vo",
        "video_sync_combo": "video_sync",
        "framedrop_combo": "framedrop",
        "deinterlace_combo": "deinterlace",
        "queue_mode_combo": "queue_mode",
    }

    class _Combo:
        def __init__(self):
            self.values = []

        def findData(self, value):
            self.values.append(value)
            return 0

        def setCurrentIndex(self, index):
            pass

    combos = {name: _Combo() for name in widgets}

    class _Dialog:
        def findChild(self, widget_type, name=None):
            return combos.get(name)

    SettingsFileOperations._reset_settings_defaults(object(), _Dialog())

    mismatched = {
        name: combo.values
        for name, combo in combos.items()
        if combo.values != [PLAYBACK_SETTINGS_DEFAULTS[widgets[name]]]
    }
    assert not mismatched, f"设置页“恢复默认”未引用默认值表: {mismatched}"
