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
