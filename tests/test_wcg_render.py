"""WCG 渲染参数回归测试：必须显式保留 BT.2020，而不是恢复 mpv 默认。"""


def test_wcg_config_is_explicit():
    from services.mpv_hdr import MpvHdr

    class _Logger:
        def info(self, *_args, **_kwargs):
            pass

    class _Facade:
        def __init__(self):
            self.props = {}
            self.logger = _Logger()

        def _set_mpv_string(self, name, value):
            self.props[name] = value

    from utils.platform_utils import is_windows

    facade = _Facade()
    MpvHdr(facade)._apply_wcg_config(system_hdr=False)
    assert facade.props['target-prim'] == 'bt.2020'
    assert facade.props['target-trc'] == 'bt.1886'
    assert facade.props['target-peak'] == '100'
    assert facade.props['gamut-mapping-mode'] == 'relative'
    assert facade.props['target-colorspace-hint'] == 'no'
    if is_windows():
        assert facade.props['d3d11-output-csp'] == 'srgb'


def test_wcg_config_on_hdr_desktop_uses_pq_container():
    from services.mpv_hdr import MpvHdr

    class _Logger:
        def info(self, *_args, **_kwargs):
            pass

    class _Facade:
        def __init__(self):
            self.props = {}
            self.logger = _Logger()

        def _set_mpv_string(self, name, value):
            self.props[name] = value

    from utils.platform_utils import is_windows

    facade = _Facade()
    MpvHdr(facade)._apply_wcg_config(system_hdr=True)
    assert facade.props['target-prim'] == 'bt.2020'
    assert facade.props['target-trc'] == 'pq'
    assert facade.props['target-colorspace-hint'] == 'no'
    if is_windows():
        assert facade.props['d3d11-output-csp'] == 'pq'


def test_hlg_manual_peak_is_clamped_to_panel():
    """手选峰值高于面板时按面板上限下发，避免显示端再压一次导致偏重。"""
    from services.mpv_hdr import MpvHdr

    class _Logger:
        def info(self, *_args, **_kwargs):
            pass

        def debug(self, *_args, **_kwargs):
            pass

    class _Facade:
        def __init__(self):
            self.logger = _Logger()
            self._playback_settings = {'hlg_target_peak': 1000}

    hdr = MpvHdr(_Facade())
    hdr._panel_peak = lambda: 358.0

    target, source, panel = hdr._resolve_hlg_peak()
    assert target == 358
    assert source == '手动(限面板)'
    assert panel == 358.0

    hdr._facade._playback_settings = {'hlg_target_peak': 300}
    target, source, _panel = hdr._resolve_hlg_peak()
    assert target == 300
    assert source == '手动'


def test_hlg_peak_refresh_requires_hdr_and_passthrough():
    """系统 HDR 关闭或非直通时，HLG 峰值不能改动 SDR 色调映射的 target-peak。"""
    import types

    from services.mpv_hdr import MpvHdr

    class _Logger:
        def info(self, *_args, **_kwargs):
            pass

        def debug(self, *_args, **_kwargs):
            pass

    class _Facade:
        def __init__(self):
            self.logger = _Logger()
            self.props = {}
            self._playback_settings = {'hlg_target_peak': 1000}
            self._last_color_verdict = None

        def _get_mpv_property_string(self, name):
            return 'hlg' if name == 'video-params/gamma' else ''

        def _set_mpv_string(self, name, value):
            self.props[name] = value

    facade = _Facade()
    hdr = MpvHdr(facade)
    hdr._panel_peak = lambda: 358.0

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
    facade._get_mpv_property_string = lambda name: (
        'bt.1886' if name == 'video-params/gamma' else '')
    facade._last_color_verdict = types.SimpleNamespace(hdr_type='HLG')
    assert hdr.refresh_hlg_target_peak() is True
    assert facade.props['target-peak'] == '358'

