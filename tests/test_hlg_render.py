"""HLG / IPTV 推断 HLG 渲染参数回归测试。"""

import types

from services.mpv_hdr import HLG_INFER_FILTER, MpvHdr
from utils.color_tags import (
    IPTV_HLG,
    IPTV_HLG_SDR_WHITE,
)


class _Logger:
    def info(self, *_args, **_kwargs):
        pass

    def warning(self, *_args, **_kwargs):
        pass

    def debug(self, *_args, **_kwargs):
        pass


class _Shader:
    def __init__(self):
        self.filters = []

    def _add_lavfi_filter(self, definition):
        self.filters.append(definition)
        return 0


class _Facade:
    """最小的播放器门面：记录下发属性，读回时返回已下发的值。"""

    def __init__(self):
        self.props = {}
        self.commands = []
        self.logger = _Logger()
        self._shader = _Shader()
        self._playback_settings = {'hlg_target_peak': 0}
        self._last_color_verdict = None
        self._terminated = False
        self.mpv_handle = object()
        self.current_url = ''
        self.video_primaries = 'bt2020'
        self.video_gamma = 'bt.1886'
        self.video_colormatrix = 'bt2020nc'
        self.video_format = 'yuv420p10'

    def _set_mpv_string(self, name, value):
        self.props[name] = str(value)
        return 0

    def _get_mpv_property_string(self, name):
        if name == 'video-params/primaries':
            return self.video_primaries
        if name == 'video-params/gamma':
            return self.video_gamma
        if name == 'video-params/colormatrix':
            return self.video_colormatrix
        if name == 'video-format':
            return self.video_format
        if name == 'path':
            return ''
        return self.props.get(name, '')

    def _get_mpv_property_double(self, name):
        return 0.0

    def send_command(self, command):
        self.commands.append(list(command))
        return 0

    def _apply_disable_config(self, system_hdr=None):
        return MpvHdr(self)._apply_disable_config(system_hdr)

    def _apply_tonemap_config(self, is_hlg=False, system_hdr=None, force_sdr=True):
        return MpvHdr(self)._apply_tonemap_config(is_hlg, system_hdr, force_sdr)

    def _apply_passthrough_config(self, is_pq=True):
        return MpvHdr(self)._apply_passthrough_config(is_pq)


def _hdr_without_probe(facade):
    """文件加载路径的测试不跑真实的 SPS/ffprobe 探测。"""
    hdr = MpvHdr(facade)
    hdr._resolve_recovered_color_tags = lambda *args, **kwargs: None
    return hdr


def test_hlg_manual_peak_is_clamped_to_panel():
    """手选峰值高于面板 EDID 峰值时按 EDID 峰值下发，避免显示端再压一次。

    上限只认 EDID（面板自己声明的可实现峰值）：DXGI 的 MaxLuminance 常报得更高
    （实测同一台面板 EDID 358.9nit、DXGI 570nit），拿它当上限等于不设上限。
    """

    class _PeakFacade:
        def __init__(self, peak=1000):
            self.logger = _Logger()
            self._playback_settings = {'hlg_target_peak': peak}

    hdr = MpvHdr(_PeakFacade(1000))
    hdr._panel_peak = lambda: 570.0
    hdr._panel_peak_limit = lambda: 358.9

    target, source, panel = hdr._resolve_hlg_peak()
    assert target == 359
    assert source == '手动(限EDID)'
    assert panel == 570.0

    # 面板峰值以内的手动值原样下发
    hdr._facade._playback_settings = {'hlg_target_peak': 300}
    target, source, _panel = hdr._resolve_hlg_peak()
    assert target == 300
    assert source == '手动'

    # 取不到 EDID 时不做钳制（回退到面板值，不猜上限）
    hdr._panel_peak_limit = lambda: None
    hdr._facade._playback_settings = {'hlg_target_peak': 800}
    target, source, _panel = hdr._resolve_hlg_peak()
    assert target == 800
    assert source == '手动'


def test_hlg_auto_peak_uses_edid_bound_panel_value():
    """自动档跟随面板峰值；面板峰值已由 EDID 优先给出，不再取 DXGI 的 570。"""
    class _PeakFacade:
        def __init__(self):
            self.logger = _Logger()
            self._playback_settings = {'hlg_target_peak': 0}

    hdr = MpvHdr(_PeakFacade())
    hdr._panel_peak = lambda: 358.9
    hdr._panel_peak_limit = lambda: 358.9
    target, source, panel = hdr._resolve_hlg_peak()
    assert target == 359
    assert source == '自动(面板)'
    assert panel == 358.9


def test_hlg_peak_refresh_requires_hdr_and_passthrough():
    """系统 HDR 关闭或非直通时，HLG 峰值不能改动 SDR 色调映射的 target-peak。"""
    facade = _Facade()
    hdr = MpvHdr(facade)
    hdr._panel_peak = lambda: 358.0
    facade.video_gamma = 'hlg'

    hdr._current_mode = lambda: 'passthrough'
    hdr._check_system_hdr = lambda: False
    assert hdr.refresh_hlg_target_peak() is False
    assert 'target-peak' not in facade.props

    hdr._check_system_hdr = lambda: True
    hdr._current_mode = lambda: 'tonemap'
    assert hdr.refresh_hlg_target_peak() is False
    assert 'target-peak' not in facade.props

    hdr._current_mode = lambda: 'passthrough'
    assert hdr.refresh_hlg_target_peak() is True
    assert facade.props['target-peak'] == '358'

    # SPS 已纠偏但 mpv 仍报 bt.1886 的流，也应能按统一判定识别为 HLG
    facade.props.clear()
    facade.video_gamma = 'bt.1886'
    facade._last_color_verdict = types.SimpleNamespace(hdr_type='HLG')
    assert hdr.refresh_hlg_target_peak() is True
    assert facade.props['target-peak'] == '358'


def test_refresh_applies_panel_peak_to_iptv_hlg():
    """IPTV 推断档与声明 HLG 同口径：峰值即时刷新也要按面板/手动值下发。"""
    facade = _Facade()
    hdr = MpvHdr(facade)
    hdr._panel_peak = lambda: 358.0
    hdr._current_mode = lambda: 'passthrough'
    hdr._check_system_hdr = lambda: True
    facade._last_color_verdict = types.SimpleNamespace(hdr_type=IPTV_HLG)
    facade.video_gamma = 'bt.2020-10'
    assert hdr.refresh_hlg_target_peak() is True
    assert facade.props['target-peak'] == '358'


def test_iptv_hlg_tonemap_matches_declared_hlg():
    """映射档不再用固定 bt.2446a：HLG 没有 maxCLL，必须按场景峰值自适应。"""
    facade = _Facade()
    MpvHdr(facade)._apply_tonemap_config(
        is_hlg=True, system_hdr=False, force_sdr=True)
    assert facade.props['tone-mapping'] == 'auto'
    assert facade.props['hdr-compute-peak'] == 'yes'
    assert facade.props['target-peak'] == str(IPTV_HLG_SDR_WHITE)
    assert facade.props['target-prim'] == 'bt.709'
    assert facade.props['gamut-mapping-mode'] == 'perceptual'


def test_iptv_hlg_passthrough_uses_panel_peak():
    """直通档的 target-peak 是 HLG OOTF 的显示峰值，不能写死 1000。"""
    facade = _Facade()
    hdr = MpvHdr(facade)
    hdr._panel_peak = lambda: 358.0
    hdr._apply_passthrough_config(is_pq=False)
    assert facade.props['target-peak'] == '358'
    assert facade.props['tone-mapping'] == 'auto'
    assert facade.props['hdr-compute-peak'] == 'no'


def test_repeated_apply_skips_unchanged_props():
    """参数没变时不再写 mpv，避免播放中途反复重配渲染管线。"""

    class _CountingFacade(_Facade):
        def __init__(self):
            super().__init__()
            self.set_calls = []

        def _set_mpv_string(self, name, value):
            self.set_calls.append((name, str(value)))
            return super()._set_mpv_string(name, value)

    facade = _CountingFacade()
    hdr = MpvHdr(facade)
    hdr._panel_peak = lambda: 358.0
    hdr._apply_passthrough_config(is_pq=False)
    assert facade.set_calls

    facade.set_calls.clear()
    hdr._apply_passthrough_config(is_pq=False)
    assert facade.set_calls == []

    # 参数真的变了仍然要下发
    facade._playback_settings = {'hlg_target_peak': 200}
    hdr._apply_passthrough_config(is_pq=False)
    assert ('target-peak', '200') in facade.set_calls
    assert len(facade.set_calls) == 1


def test_passthrough_never_writes_runtime_output_csp():
    """d3d11-output-csp 只在初始化时决定交换链格式，运行时不再下发。"""
    facade = _Facade()
    hdr = MpvHdr(facade)
    hdr._panel_peak = lambda: 358.0
    hdr._apply_passthrough_config(is_pq=True)
    hdr._apply_passthrough_config(is_pq=False)
    hdr._apply_tonemap_config(is_hlg=True, system_hdr=True, force_sdr=False)
    hdr._apply_disable_config(system_hdr=True)
    hdr._restore_mpv_defaults()
    assert 'd3d11-output-csp' not in facade.props


def test_iptv_hlg_keeps_filter_when_forced_sdr():
    """强制 SDR 仍要保留 setparams 滤镜：滤镜只负责让 mpv 按 HLG 解码。"""
    facade = _Facade()
    hdr = _hdr_without_probe(facade)
    hdr._current_mode = lambda: 'disable'
    hdr._check_system_hdr = lambda: True

    hdr._apply_hdr_on_file_loaded()

    verdict = facade._last_color_verdict
    assert verdict is not None and verdict.hdr_type == IPTV_HLG
    assert HLG_INFER_FILTER in facade._shader.filters
    assert not any(cmd[:2] == ['vf', 'remove'] for cmd in facade.commands)
    assert facade.props['tone-mapping'] == 'clip'
    assert facade.props['target-prim'] == 'bt.709'


def test_iptv_hlg_inference_off_by_never_mode():
    """“不推断”档不挂滤镜，也不改判定。"""
    facade = _Facade()
    facade._playback_settings = {'hlg_infer_mode': 'never'}
    hdr = _hdr_without_probe(facade)
    hdr._current_mode = lambda: 'tonemap'
    hdr._check_system_hdr = lambda: False

    hdr._apply_hdr_on_file_loaded()

    verdict = facade._last_color_verdict
    assert verdict is not None and verdict.hdr_type == 'HLG'
    assert HLG_INFER_FILTER not in facade._shader.filters
    assert facade.props['target-prim'] == 'bt.709'


def test_auto_mode_does_not_infer_8bit_streams():
    facade = _Facade()
    facade.video_format = 'nv12'
    hdr = _hdr_without_probe(facade)
    hdr._current_mode = lambda: 'tonemap'
    hdr._check_system_hdr = lambda: False

    hdr._apply_hdr_on_file_loaded()

    verdict = facade._last_color_verdict
    assert verdict is not None and verdict.hdr_type == 'HLG'
    assert HLG_INFER_FILTER not in facade._shader.filters


def test_compat_mode_infers_8bit_streams():
    facade = _Facade()
    facade.video_format = 'nv12'
    facade._playback_settings = {'hlg_infer_mode': 'compat'}
    hdr = _hdr_without_probe(facade)
    hdr._current_mode = lambda: 'tonemap'
    hdr._check_system_hdr = lambda: False

    hdr._apply_hdr_on_file_loaded()

    verdict = facade._last_color_verdict
    assert verdict is not None and verdict.hdr_type == IPTV_HLG
    assert HLG_INFER_FILTER in facade._shader.filters
    assert facade.props['tone-mapping'] == 'auto'
    assert facade.props['hdr-compute-peak'] == 'yes'


def test_bt2020_bt1886_stream_renders_as_hlg_not_sdr():
    """BT.2020 + bt.1886 + 无峰值：按 HLG 下发参数与面板峰值，不能退回 SDR 输出。

    用“不推断”档让 setparams 滤镜不介入，直接验证渲染分支本身走 HLG：
    直通时是 HLG→PQ（target-trc=pq、target-peak=面板峰值），而不是 bt.709/SDR。
    """
    facade = _Facade()
    facade._playback_settings = {'hlg_infer_mode': 'never'}
    hdr = _hdr_without_probe(facade)
    hdr._panel_peak = lambda: 358.0
    hdr._current_mode = lambda: 'passthrough'
    hdr._check_system_hdr = lambda: True
    # 让门面复用同一个实例，面板峰值替身才会生效
    facade._apply_passthrough_config = hdr._apply_passthrough_config

    hdr._apply_hdr_on_file_loaded()

    verdict = facade._last_color_verdict
    assert verdict is not None and verdict.hdr_type == 'HLG'
    assert verdict.base_transfer == 'hlg'
    assert facade.props['target-trc'] == 'pq'
    assert facade.props['target-prim'] == 'bt.2020'
    assert facade.props['target-peak'] == '358'
    assert facade.props['tone-mapping'] == 'auto'
