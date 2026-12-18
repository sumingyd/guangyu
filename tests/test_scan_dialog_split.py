"""拆分 ui/dialogs/scan_channel_dialog.py 前的行为基线。

ScanChannelDialog 会按职责拆到多个模块（控件、界面搭建、设置读写、扫描流程…），
但 ScanChannelDialog 这个类与模块级常量/控件类的导入路径保持不变。
这里先用不依赖真实 Qt 的假对象固定住纯逻辑行为：

* 扫描参数读取与夹紧、配置文件回退；
* 视图/源模型行号映射；
* 有效频道计数；
* 扫描引擎/重试/疑似复核设置的读写与异常兜底。
"""

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.qt_stub import ensure_qt_available  # noqa: E402

ensure_qt_available()

import ui.dialogs.scan_channel_dialog as scan_dialog  # noqa: E402
from ui.dialogs.scan_channel_dialog import ScanChannelDialog  # noqa: E402


class _Text:
    def __init__(self, value):
        self.value = value

    def text(self):
        return self.value


class _Combo:
    def __init__(self, data=None, find_index=-1):
        self._data = data
        self._find_index = find_index
        self.current_index = None

    def currentData(self):
        return self._data

    def findData(self, value):
        return self._find_index

    def setCurrentIndex(self, index):
        self.current_index = index


class _CheckBox:
    def __init__(self, checked=False):
        self.checked = checked

    def isChecked(self):
        return self.checked

    def setChecked(self, value):
        self.checked = value


class _Logger:
    def __init__(self):
        self.errors = []
        self.debugs = []
        self.warnings = []

    def error(self, message, *args, **kwargs):
        self.errors.append(message)

    def debug(self, message, *args, **kwargs):
        self.debugs.append(message)

    def warning(self, message, *args, **kwargs):
        self.warnings.append(message)


class _Config:
    def __init__(self, network=None, engine='ffprobe', retry=True,
                 recheck=False, raise_engine=False, raise_suspected=False):
        self.network = dict(network or {})
        self.engine = engine
        self.retry = retry
        self.recheck = recheck
        self.raise_engine = raise_engine
        self.raise_suspected = raise_suspected
        self.saved_engine = []
        self.saved_retry = []
        self.saved_recheck = []

    def load_network_settings(self):
        return dict(self.network)

    def load_scan_engine_settings(self):
        if self.raise_engine:
            raise RuntimeError('坏配置')
        return {'engine': self.engine}

    def save_scan_engine_settings(self, engine):
        self.saved_engine.append(engine)

    def load_scan_retry_settings(self):
        return {'enable_retry': self.retry}

    def save_scan_retry_settings(self, enabled):
        self.saved_retry.append(enabled)

    def load_suspected_recheck_settings(self):
        if self.raise_suspected:
            raise RuntimeError('坏配置')
        return {'recheck_suspected': self.recheck}

    def save_suspected_recheck_settings(self, enabled):
        self.saved_recheck.append(enabled)


def _dialog(**attrs):
    """不跑 __init__ 直接构造：被测方法只用到显式注入的属性。"""
    dialog = ScanChannelDialog.__new__(ScanChannelDialog)
    dialog.logger = _Logger()
    for key, value in attrs.items():
        setattr(dialog, key, value)
    return dialog


# ==================== 扫描参数 ====================


def test_scan_params_from_ui_inputs():
    dialog = _dialog(timeout_input=_Text(' 20 '), threads_input=_Text('12'),
                     config=_Config())
    assert dialog._get_scan_params() == (20, 12)


def test_scan_params_clamped_to_supported_range():
    dialog = _dialog(timeout_input=_Text('999'), threads_input=_Text('999'),
                     config=_Config())
    assert dialog._get_scan_params() == (60, 32)
    dialog = _dialog(timeout_input=_Text('0'), threads_input=_Text('-3'),
                     config=_Config())
    assert dialog._get_scan_params() == (10, 8)


def test_scan_params_multiplier_applies_to_valid_timeout():
    dialog = _dialog(timeout_input=_Text('10'), threads_input=_Text('8'),
                     config=_Config())
    assert dialog._get_scan_params(timeout_multiplier=2) == (20, 8)


def test_scan_params_fall_back_to_config_file():
    # 只有输入框值等于传入默认值时才会去读配置
    dialog = _dialog(timeout_input=_Text('10'), threads_input=_Text('8'),
                     config=_Config(network={'timeout': 30, 'threads': 16}))
    assert dialog._get_scan_params() == (30, 16)


def test_scan_params_ignore_invalid_ui_and_config():
    dialog = _dialog(timeout_input=_Text('abc'), threads_input=_Text(''),
                     config=_Config(network={'timeout': 0, 'threads': None}))
    assert dialog._get_scan_params() == (10, 8)


def test_scan_params_swallow_config_errors():
    class _BadConfig:
        def load_network_settings(self):
            raise RuntimeError('读不到')

    dialog = _dialog(timeout_input=_Text('10'), threads_input=_Text('8'),
                     config=_BadConfig())
    assert dialog._get_scan_params() == (10, 8)
    assert dialog.logger.debugs


# ==================== 视图 / 源模型映射 ====================


class _Index:
    def __init__(self, row, valid=True):
        self._row = row
        self._valid = valid

    def isValid(self):
        return self._valid

    def row(self):
        return self._row


class _Proxy:
    def __init__(self, mapping):
        self._mapping = mapping

    def mapToSource(self, index):
        return _Index(self._mapping[index.row()])


def test_map_to_source_row_without_proxy_returns_row():
    dialog = _dialog(model=object(), _filter_proxy=None)
    dialog.channel_list = SimpleNamespace(model=lambda: dialog.model)
    assert dialog._map_to_source_row(_Index(7)) == 7


def test_map_to_source_row_with_proxy_maps_row():
    model = object()
    dialog = _dialog(model=model, _filter_proxy=_Proxy({4: 9}))
    dialog.channel_list = SimpleNamespace(model=lambda: dialog._filter_proxy)
    assert dialog._map_to_source_row(_Index(4)) == 9


def test_map_to_source_row_invalid_index_is_minus_one():
    dialog = _dialog(model=object(), _filter_proxy=None)
    dialog.channel_list = SimpleNamespace(model=lambda: dialog.model)
    assert dialog._map_to_source_row(_Index(0, valid=False)) == -1


def test_get_view_model_switches_with_proxy():
    model = object()
    proxy = _Proxy({})
    dialog = _dialog(model=model, _filter_proxy=proxy)
    dialog.channel_list = SimpleNamespace(model=lambda: proxy)
    assert dialog._get_view_model() is proxy
    assert dialog._is_proxy_active() is True

    dialog.channel_list = SimpleNamespace(model=lambda: model)
    assert dialog._get_view_model() is model
    assert dialog._is_proxy_active() is False


# ==================== 有效频道计数 ====================


def test_count_valid_channels_excludes_suspected_and_invalid():
    dialog = _dialog(model=SimpleNamespace(channels=[
        {'validity': 'valid'},
        {'validity': 'suspected'},
        {'validity': 'invalid'},
        {'valid': True},
        {'valid': False},
        {},
    ]))
    assert dialog._count_valid_channels() == 2


def test_invalidate_channels_cache_drops_snapshot():
    dialog = _dialog(_channels_cache=['stale'])
    dialog._invalidate_channels_cache()
    assert dialog._channels_cache is None


# ==================== 扫描设置读写 ====================


def test_save_scan_engine_settings_defaults_to_ffprobe():
    config = _Config()
    dialog = _dialog(config=config, scan_engine_combo=_Combo(None))
    dialog._save_scan_engine_settings()
    assert config.saved_engine == ['ffprobe']


def test_load_scan_engine_settings_selects_matching_index():
    combo = _Combo(find_index=1)
    dialog = _dialog(config=_Config(engine='mpv'), scan_engine_combo=combo)
    dialog._load_scan_engine_settings()
    assert combo.current_index == 1

    untouched = _Combo(find_index=-1)
    dialog = _dialog(config=_Config(engine='unknown'), scan_engine_combo=untouched)
    dialog._load_scan_engine_settings()
    assert untouched.current_index is None


def test_load_scan_engine_settings_logs_failure():
    combo = _Combo(find_index=1)
    dialog = _dialog(config=_Config(raise_engine=True), scan_engine_combo=combo)
    dialog._load_scan_engine_settings()
    assert combo.current_index is None
    assert any('加载扫描引擎设置失败' in message for message in dialog.logger.errors)


def test_save_and_load_scan_retry_settings():
    config = _Config(retry=False)
    checkbox = _CheckBox(True)
    dialog = _dialog(config=config, enable_retry_checkbox=checkbox)
    dialog._save_scan_retry_settings()
    assert config.saved_retry == [True]

    dialog._load_scan_retry_settings()
    assert checkbox.checked is False


def test_save_and_load_suspected_recheck_settings():
    config = _Config(recheck=True)
    checkbox = _CheckBox(False)
    dialog = _dialog(config=config, enable_suspected_recheck_checkbox=checkbox)
    dialog._save_suspected_recheck_settings()
    assert config.saved_recheck == [False]

    dialog._load_suspected_recheck_settings()
    assert checkbox.checked is True


def test_load_suspected_recheck_settings_keeps_state_on_error():
    checkbox = _CheckBox(True)
    dialog = _dialog(config=_Config(raise_suspected=True),
                     enable_suspected_recheck_checkbox=checkbox)
    dialog._load_suspected_recheck_settings()
    assert checkbox.checked is True
    assert any('加载疑似复核设置失败' in message for message in dialog.logger.errors)


# ==================== 对外接口与职责方法可达性 ====================


def test_public_names_and_constants_stay_importable():
    from ui.floating_dialog import FloatingDialog

    assert issubclass(ScanChannelDialog, FloatingDialog)
    assert scan_dialog.SUSPECTED_RECHECK_THREADS == 4
    assert scan_dialog.SUSPECTED_RECHECK_TIMEOUT_MIN == 15
    for name in ('_HomeOnFocusOut', 'UrlRangeInputWidget', '_FailureReasonDialog'):
        assert hasattr(scan_dialog, name), name


def test_responsibility_methods_remain_on_class():
    expected = {
        # 窗口骨架
        '__init__', 'done', 'show', 'showEvent', 'mousePressEvent', 'closeEvent',
        '_init_main_window', 'init_controllers', 'reapply_styles', 'update_ui_texts',
        # 界面搭建
        '_init_ui', '_setup_scan_inputs', '_setup_timeout_threads_input',
        '_setup_scan_engine_options', '_setup_scan_retry_options',
        '_setup_mapping_options', '_setup_scan_buttons', '_setup_channel_list',
        '_setup_list_toolbar', '_setup_channel_edit', '_create_batch_menu',
        # 设置读写
        '_load_config', '_get_scan_params', '_save_network_settings',
        '_save_scan_engine_settings', '_load_scan_engine_settings',
        '_save_scan_retry_settings', '_load_scan_retry_settings',
        '_save_mapping_settings', '_load_mapping_settings',
        # 频道操作
        '_get_all_channels', '_invalidate_channels_cache', '_map_to_source_row',
        '_get_selected_indices', '_delete_selected_channels', '_invert_selection',
        '_select_by_validity', '_show_channel_context_menu',
        # 扫描流程
        '_on_scan_clicked', '_start_scan_delayed', '_stop_scan_async',
        '_finalize_stop_scan', '_on_scan_completed', '_on_validate_clicked',
        '_finalize_stop_validation', '_on_validation_completed',
        '_start_suspected_recheck', '_start_retry_scan',
        # 批量工具
        '_show_auto_classify_dialog', '_show_clean_names_dialog',
        '_show_assign_fields_dialog', '_show_clear_params_dialog',
        '_auto_match_logo', '_save_list_as',
    }
    missing = {name for name in expected if not hasattr(ScanChannelDialog, name)}
    assert not missing
