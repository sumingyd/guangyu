"""显示器峰值来源优先级：EDID（面板声明）优先，DXGI（驱动上报）只作兜底。

实测同一台 BenQ EW2780U：EDID 的 CTA-861 HDR 静态元数据声明 358.9nit，
DXGI 1.6 的 MaxLuminance 报 570nit。按 DXGI 下发 target-peak 会让大量画面顶到
SDR 白点以上、由显示器再压一次，所以决策必须走 EDID。
"""

import utils.hdr_detect as hd


def _freeze_cache(monkeypatch, edid, dxgi):
    monkeypatch.setattr(hd, '_win_peak_cache', {'edid': edid, 'dxgi': dxgi})
    monkeypatch.setattr(hd, '_win_peak_time', 1e18)
    monkeypatch.setattr(hd, '_screen_monitor_path', lambda _name=None: None)


def test_edid_wins_over_dxgi(monkeypatch):
    _freeze_cache(
        monkeypatch,
        [{'hwid': 'BNQ7953', 'instance': '5', 'peak': 358.9}],
        [('\\\\.\\DISPLAY1', 570.0)],
    )
    sources = hd.get_windows_display_peak_sources('\\\\.\\DISPLAY1')
    assert sources == {'edid': 358.9, 'dxgi': 570.0}
    assert hd.get_windows_display_peak_luminance('\\\\.\\DISPLAY1') == 358.9


def test_dxgi_fallback_when_edid_missing(monkeypatch):
    _freeze_cache(monkeypatch, [], [('\\\\.\\DISPLAY1', 570.0)])
    sources = hd.get_windows_display_peak_sources('\\\\.\\DISPLAY1')
    assert sources['edid'] is None
    assert hd.get_windows_display_peak_luminance('\\\\.\\DISPLAY1') == 570.0


def test_ambiguous_edid_values_are_not_used(monkeypatch):
    """多台显示器给出不同 EDID 值、又定位不到具体输出时不猜，退回 DXGI。"""
    _freeze_cache(
        monkeypatch,
        [{'hwid': 'A', 'instance': '1', 'peak': 358.9},
         {'hwid': 'B', 'instance': '2', 'peak': 1000.0}],
        [('\\\\.\\DISPLAY1', 570.0)],
    )
    sources = hd.get_windows_display_peak_sources('\\\\.\\DISPLAY1')
    assert sources['edid'] is None
    assert hd.get_windows_display_peak_luminance('\\\\.\\DISPLAY1') == 570.0


def test_no_source_returns_none(monkeypatch):
    _freeze_cache(monkeypatch, [], [])
    assert hd.get_windows_display_peak_luminance() is None
