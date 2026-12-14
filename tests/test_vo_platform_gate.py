"""vo 平台白名单回归测试。

libmpv 需要宿主程序自己创建 mpv render context，目前只有 macOS 实现了
（services/mpv_gl_widget.py）。Windows/Linux/Android 选到 vo=libmpv 会走到
"No render context set." 的路径，视频初始化失败、只剩声音，因此不能再出现在
设置选项与 allowed_vo 白名单里；配置里残留的 libmpv 必须回退到 auto。
"""
import services.mpv_playback as playback


def _set_platform(monkeypatch, name):
    """让平台判断函数只对 name 返回 True。"""
    monkeypatch.setattr(playback, 'is_windows', lambda: name == 'windows')
    monkeypatch.setattr(playback, 'is_macos', lambda: name == 'macos')
    monkeypatch.setattr(playback, 'is_linux', lambda: name == 'linux')
    monkeypatch.setattr(playback, 'is_android', lambda: name == 'android')


def test_libmpv_only_offered_on_macos(monkeypatch):
    _set_platform(monkeypatch, 'macos')
    assert 'libmpv' in playback.allowed_vo_values()
    assert 'direct3d' not in playback.allowed_vo_values()


def test_windows_offers_direct3d_but_not_libmpv(monkeypatch):
    _set_platform(monkeypatch, 'windows')
    values = playback.allowed_vo_values()
    assert 'direct3d' in values
    assert 'libmpv' not in values


def test_linux_and_android_offer_neither(monkeypatch):
    for name in ('linux', 'android'):
        _set_platform(monkeypatch, name)
        values = playback.allowed_vo_values()
        assert values == ('auto', 'gpu', 'gpu-next'), name


def test_stale_libmpv_config_falls_back_to_auto(monkeypatch):
    """旧配置里存了 libmpv 的机器升级后不能卡在无效值上。"""
    for name in ('windows', 'linux', 'android'):
        _set_platform(monkeypatch, name)
        assert playback.resolve_vo('libmpv') == ('auto', 'libmpv'), name

    _set_platform(monkeypatch, 'macos')
    assert playback.resolve_vo('libmpv') == ('libmpv', '')


def test_unknown_or_empty_vo_falls_back(monkeypatch):
    _set_platform(monkeypatch, 'windows')
    assert playback.resolve_vo('direct3d') == ('direct3d', '')
    assert playback.resolve_vo('nonsense') == ('auto', 'nonsense')
    assert playback.resolve_vo('') == ('auto', '')
    assert playback.resolve_vo(None) == ('auto', '')
