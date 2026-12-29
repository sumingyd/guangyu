"""色彩判定在展示层的统一性回归测试。

SPS 补探会把 BT.2020+SDR 标签纠正为 HLG；底栏徽章、属性窗口等展示位置必须直接使用
get_live_media_info 的统一判定，不能各自用传递函数重算一套。
"""

import types


def _tr(key, default=''):
    return default


def test_badge_prefers_unified_verdict_over_raw_gamma():
    from controllers.ui_controller import UIController

    ctrl = object.__new__(UIController)
    ctrl.window = types.SimpleNamespace(player_controller=None)

    info = {
        'colormatrix': 'bt.2020-ncl',
        'gamma': 'bt.1886',
        'sig_peak': 0,
        'color_primaries': 'bt.2020',
        'video_format': 'hevc',
        'hdr_type': 'HLG',
        'color_suspicious': False,
        'color_source': 'sps',
    }
    result = ctrl.format_media_info(info, _tr)
    assert result['hdr_type'] == 'HLG'
