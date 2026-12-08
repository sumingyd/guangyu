"""PC-M8：设置页“恢复默认”必须按播放默认值表覆盖所有可映射控件。

之前是手工白名单，UA、缓存/探测覆盖等键漏掉；这里锁定：
- 每个默认值表里的键都按其控件类型恢复；
- UA 恢复为非空默认值，数值覆盖项清空回 0。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.qt_stub import ensure_qt_available  # noqa: E402

ensure_qt_available()

from core.config_manager import PLAYBACK_SETTINGS_DEFAULTS  # noqa: E402
from controllers.settings_file_ops import (  # noqa: E402
    _PLAYBACK_DEFAULT_WIDGETS,
    SettingsFileOperations,
)


class _Widget:
    def __init__(self, name):
        self.name = name
        self.looked_up = []
        self.index = None
        self.value = None
        self.checked = None
        self.text = None
        self.plain = None

    def findData(self, value):
        self.looked_up.append(value)
        return 0 if value is not None else -1

    def setCurrentIndex(self, index):
        self.index = index

    def setValue(self, value):
        self.value = value

    def setChecked(self, value):
        self.checked = value

    def setText(self, value):
        self.text = value

    def setPlainText(self, value):
        self.plain = value

    def clear(self):
        self.text = ''


class _Dialog:
    def __init__(self):
        self.names = {name for _kind, name in _PLAYBACK_DEFAULT_WIDGETS.values()}
        self.names.update({'hlg_peak_mode_combo', 'hlg_peak_spin'})
        self.widgets = {}

    def _ensure_all_tabs(self):
        return None

    def findChild(self, _widget_type, name):
        if name not in self.names:
            return None
        return self.widgets.setdefault(name, _Widget(name))


def _reset():
    dialog = _Dialog()
    ops = object.__new__(SettingsFileOperations)
    ops._reset_settings_defaults(dialog)
    return dialog


def test_playback_defaults_table_covers_user_agent_and_overrides():
    dialog = _reset()

    ua = dialog.widgets['user_agent_edit']
    assert ua.text == PLAYBACK_SETTINGS_DEFAULTS['user_agent']
    assert ua.text

    for name in ('cache_secs_override_edit',
                 'demuxer_readahead_secs_override_edit',
                 'demuxer_max_bytes_override_edit',
                 'probesize_override_edit',
                 'analyzeduration_override_edit',
                 'http_proxy_edit',
                 'http_referer_edit'):
        assert dialog.widgets[name].text == '', name
    assert dialog.widgets['http_headers_edit'].plain == ''


def test_every_mapped_key_uses_table_default():
    dialog = _reset()
    for key, (kind, name) in _PLAYBACK_DEFAULT_WIDGETS.items():
        default = PLAYBACK_SETTINGS_DEFAULTS[key]
        widget = dialog.widgets[name]
        if kind == 'combo':
            assert widget.looked_up == [default], (key, widget.looked_up)
        elif kind == 'check':
            assert widget.checked is bool(default), key
        elif kind == 'spin':
            assert widget.value == int(round(float(default))), key
        else:
            expected = '' if default in (None, '', 0, 0.0, False) else str(default)
            assert (widget.text if kind == 'line' else widget.plain) == expected, key
