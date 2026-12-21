"""PotPlayer 覆盖式侧栏验收。

用户明确要求：播放列表/节目单是盖在视频右侧的覆盖层，展开/关闭都不能
改变视频几何；底栏只有一条、常驻可见、不受鼠标移入/移出影响；拖动侧栏
宽度同样不能触发视频 resize。

窗口在子进程里真实构造（offscreen），避免 mpv/Qt 析构影响 pytest 主进程。
"""

import importlib.util
import os
import subprocess
import sys

import pytest

from tests.qt_stub import qt_is_stub

if qt_is_stub():
    pytest.skip("当前使用 PySide6 替身，跳过 PotPlayer 离屏测试", allow_module_level=True)
if importlib.util.find_spec("PySide6.QtWidgets") is None:
    pytest.skip("未安装 PySide6，跳过 PotPlayer 离屏测试", allow_module_level=True)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_SCRIPT = r'''
import os, tempfile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
home = tempfile.mkdtemp(prefix='gy_potplayer_')
os.environ['HOME'] = home
os.environ['XDG_CONFIG_HOME'] = os.path.join(home, '.config')
os.environ['XDG_CACHE_HOME'] = os.path.join(home, '.cache')
# Windows 下配置目录走 %APPDATA%：不重定向会把拖拽出的宽度写进用户真实布局状态，
# 下一次跑测试读到的就是 560 上限，第 6 步「拖动变宽」必然失败。
os.environ['APPDATA'] = os.path.join(home, 'appdata')
os.environ['LOCALAPPDATA'] = os.path.join(home, 'localappdata')
os.makedirs(os.environ['APPDATA'], exist_ok=True)

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame

app = QApplication.instance() or QApplication([])
import pyqt_player
from pyqt_player import IPTVPlayer
for name in ('_check_for_updates_async', '_auto_start_server', 'start_subscription_timers'):
    if hasattr(IPTVPlayer, name):
        setattr(IPTVPlayer, name, lambda self, *a, **k: None)

window = IPTVPlayer()
window._initial_position_fixed = True
window.show()
app.processEvents(); app.processEvents()
window.set_layout_theme('potplayer')
for _ in range(6):
    app.processEvents()

engine = window.layout_engine
sidebar = engine._sidebar
bar = engine.control_bar
frame = window.video_frame
assert sidebar is not None and sidebar.isVisible()
assert bar is not None and bar.isVisible()

def video_geometry():
    return (frame.geometry().getRect(), window.video_host.geometry().getRect())

def bars():
    return [w for w in window.central_widget.findChildren(QFrame)
            if w.objectName() == 'themeControlBar' and w.isVisible()]

# 1) 只有一条常驻底栏，旧悬浮底栏必须隐藏
assert len(bars()) == 1, f'PotPlayer 可见底栏数量={len(bars())}'
assert bar is bars()[0]
assert not window.floating_dock.isVisible(), '经典悬浮底栏仍然可见'
assert bar.height() == 61, bar.height()
# PotPlayer 底栏：进度线在按钮行之上、贴视频下沿，按钮顺序固定、列表入口在右侧
assert bar._seek_host is not None and bar._seek_host.isVisible()
assert window.program_progress.parent() is bar._seek_host, '进度条不在顶部细线上'
assert bar._seek_host.geometry().top() < bar._controls_host.geometry().top(), \
    '进度线应位于按钮行上方（贴视频下沿）'
assert bar._seek_host.height() == 20, bar._seek_host.height()
order = bar._row_order()
assert order[:4] == ('play', 'stop', 'prev', 'next'), order
assert order[-1] == 'fullscreen', order
last = bar._controls_layout.itemAt(bar._controls_layout.count() - 1).widget()
assert last is window.more_button, '「更多」应在图标组最右端，不能被当成徽章溢出'
assert bar._controls_layout.itemAt(bar._controls_layout.count() - 2).widget() \
    in bar._panel_buttons, '面板按钮应在图标组里、更多之前'

# 1.1) 标题栏按原版 PotPlayer：30px 高、文字菜单 + 竖分隔线 + 细线窗口按钮
from ui.window_chrome import WindowControlButton
titlebar = engine.chrome.titlebar
assert titlebar is not None and titlebar.isVisible()
assert titlebar.height() == engine.spec.titlebar_height == 30, titlebar.height()
assert titlebar._skin_buttons, 'PotPlayer 标题栏应使用原版按钮式样'
assert titlebar._divider.isVisible(), '菜单与标题之间应有竖分隔线'
assert '光屿' in titlebar.menu_button.text()
for attr, kind in (('min_button', 'min'), ('max_button', 'max'),
                   ('close_button', 'close')):
    btn = getattr(titlebar, attr)
    assert isinstance(btn, WindowControlButton), f'{attr} 不是细线按钮'
    assert btn.width() == 24 and btn.height() == 30, (attr, btn.size())
    assert btn._kind == kind, (attr, btn._kind)
assert titlebar.close_button._kind == 'close' and titlebar.max_button._kind == 'max'

# 1.2) 时间显示「当前 / 总长」，徽章行在时间之后、右侧图标组之前
assert bar._time_sep is not None and bar._time_sep.isVisible(), '缺少时间分隔符'
group = window.progress_group
assert group.indexOf(bar._time_sep) > group.indexOf(window.progress_start)
assert group.indexOf(bar._time_sep) < group.indexOf(window.progress_end)
assert window.progress_start.objectName() == 'barTimeStart'
assert window.progress_end.objectName() == 'barTimeEnd'
assert window.progress_start.text() == '--:--:--', window.progress_start.text()
assert window.progress_end.text() == '--:--:--', window.progress_end.text()
chips = window.media_chips
assert chips.parent() is bar._controls_host, '徽章行没有收进底栏'
assert chips.isVisible(), '徽章行被隐藏'
assert group.indexOf(chips) > group.indexOf(window.progress_end), \
    '徽章行应在时间之后'
assert chips.MAX_LINES == 1, '底栏徽章行必须是单行'
assert chips._compact, '底栏徽章应使用紧凑内联样式'
assert not chips._overflow.isVisible(), '底栏徽章不允许出现「…」溢出提示'

# 2) 底栏不依赖鼠标移入：直接可见、按钮可点
assert bar.isVisible()
QTest.mouseClick(window.play_button, Qt.MouseButton.LeftButton,
                 pos=window.play_button.rect().center())
app.processEvents()
assert bar.isVisible(), '点击播放后底栏不应隐藏'

# 3) 鼠标移出窗口不触发面板/底栏自动隐藏
window.leaveEvent(QEvent(QEvent.Type.Leave))
QTest.qWait(140)
assert sidebar.isVisible(), '鼠标移出后侧栏被自动隐藏'
assert bar.isVisible(), '鼠标移出后底栏被自动隐藏'
assert window.panel_vis.get_visible('playlist')
assert window.panel_vis.get_visible('epg')

# 3.1) 默认窗口尺寸按视频区 16:9 推算：整窗 = 视频区 + 标题栏 + 底栏
engine._apply_compact_window(engine.spec.compact_window)
for _ in range(4):
    app.processEvents()
target = engine._default_window_size(engine.spec.compact_window)
assert target == (window.width(), window.height()), (target, window.size())
assert window.height() == frame.height() + engine.spec.titlebar_height + bar.height(), (
    window.height(), frame.height(), bar.height())
v_ratio = frame.width() / max(1, frame.height())
assert abs(v_ratio - 16 / 9) < 0.01, f'视频区不是 16:9: {v_ratio:.3f}'
assert frame.width() == 1280 and frame.height() == 720, frame.size()

# 4) 关闭/展开列表前后，视频 widget 几何完全一致；窗口按侧栏宽度伸缩
before = video_geometry()
sidebar_w = sidebar.width()
window_w = window.width()
assert sidebar.parent() is window.central_widget, '窗口模式侧栏应是窗口内右侧列'
assert engine._splitter.indexOf(sidebar) < 0, '侧栏不应参与 splitter'
window.panel_vis.set_visible('playlist', False)
window.panel_vis.set_visible('epg', False)
for _ in range(4):
    app.processEvents()
assert not sidebar.isVisible()
assert window.width() == window_w - sidebar_w, '收起列表后窗口未按侧栏宽度缩回'
assert video_geometry() == before, f'关闭列表后视频尺寸变化 {before} -> {video_geometry()}'
assert abs(bar.width() - window.video_host.width()) <= 1, '收起后底栏宽度没跟上视频列'

window.panel_vis.set_visible('playlist', True)
for _ in range(4):
    app.processEvents()
assert sidebar.isVisible()
assert window.width() == window_w, '展开列表后窗口未按侧栏宽度恢复'
assert video_geometry() == before, f'展开列表后视频尺寸变化 {before} -> {video_geometry()}'

# 5) 折叠/展开只改窗口宽度：视频几何不动
sidebar_width = sidebar.width()
window_width = window.width()
sidebar.set_collapsed(True)
app.processEvents(); app.processEvents()
assert sidebar.collapsed and not sidebar.isVisible(), '收起后侧栏不应留下窄条'
assert video_geometry() == before, '折叠侧栏改变了视频尺寸'
assert window.width() == window_width - sidebar_width, \
    (window_width, window.width(), sidebar_width)
assert abs(bar.width() - window.video_host.width()) <= 1, '折叠后底栏宽度没跟上视频列'
sidebar.set_collapsed(False)
app.processEvents(); app.processEvents()
assert not sidebar.collapsed
assert video_geometry() == before, '展开侧栏改变了视频尺寸'
assert window.width() == window_width, '展开后窗口宽度没有恢复'
assert abs(bar.width() - window.video_host.width()) <= 1, '展开后底栏宽度没跟上视频列'
# 侧栏满高到底：底端与内容区底边对齐（底栏不再压在侧栏下面）
side_bottom = sidebar.mapTo(window.central_widget, sidebar.rect().bottomLeft()).y()
assert abs(side_bottom - (window.central_widget.height() - 1)) <= 2, (side_bottom, window.central_widget.height())

# 6) 拖动侧栏左边框改宽度，不触发视频 resize
handle = sidebar._resize_handle
assert handle.isVisible()
start_width = sidebar.width()
QTest.mousePress(handle, Qt.MouseButton.LeftButton,
                 pos=QPoint(2, max(2, handle.height() // 2)))
QTest.mouseMove(handle, QPoint(-100, max(2, handle.height() // 2)))
QTest.mouseRelease(handle, Qt.MouseButton.LeftButton,
                   pos=QPoint(-100, max(2, handle.height() // 2)))
for _ in range(4):
    app.processEvents()
assert sidebar.width() > start_width, f'拖动后侧栏宽度未变化: {start_width}'
assert sidebar.width() <= 560, '侧栏宽度未按上限 clamp'
assert video_geometry() == before, '拖动侧栏宽度改变了视频尺寸'
assert window.width() == window_width + (sidebar.width() - start_width), \
    '拖动侧栏时窗口未等量加宽'

# 7) 拖动后的宽度只保存在 potplayer 自己的状态里
QTest.qWait(500)
saved_width, saved_collapsed = window.config.load_layout_panel_state('potplayer')
assert saved_width == sidebar.width(), (saved_width, sidebar.width())
assert saved_collapsed is False

# 8) 全屏：侧栏改为覆盖在视频右侧，窗口/视频几何都不参与
window.showFullScreen()
for _ in range(6):
    app.processEvents()
QTest.qWait(200)
app.processEvents()
fs_video = video_geometry()
assert sidebar.parent() is window.video_frame, '全屏下侧栏应覆盖在视频上'
assert video_geometry() == fs_video
assert sidebar.width() <= window.width(), '全屏侧栏不应撑大窗口'
window.showNormal()
for _ in range(6):
    app.processEvents()
QTest.qWait(200)
app.processEvents()
assert sidebar.parent() is window.central_widget, '退出全屏后侧栏应回到右侧列'
assert video_geometry() == before, '退出全屏后视频几何变化'

# 9) 底栏面板按钮：点一次必定切换一次，图标颜色跟随实际展开状态
bar = engine.control_bar
pbtn = [b for p, icon, b in bar._panel_items if p == 'playlist'][0]


def panel_shown(key):
    return bool(window.panel_vis.get_visible(key) and sidebar.isVisible()
                and not sidebar.collapsed and sidebar.current_tab == key)


def brightest(button):
    img = button.icon().pixmap(16, 16).toImage()
    best = (0, (0, 0, 0))
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() > 200:
                lum = c.red() + c.green() + c.blue()
                if lum > best[0]:
                    best = (lum, (c.red(), c.green(), c.blue()))
    return best[1]


initial = panel_shown('playlist')
shown = initial
for i in range(4):
    QTest.mouseClick(pbtn, Qt.MouseButton.LeftButton, pos=pbtn.rect().center())
    for _ in range(4):
        app.processEvents()
    now = panel_shown('playlist')
    assert now != shown, f'第{i + 1}次点击频道列表按钮没有切换状态'
    shown = now
    # 按钮状态色必须与实际展开状态一致：展开=皮肤高亮色，收起=普通图标色
    assert bar._panel_active['playlist'] == shown, (bar._panel_active, shown)
    assert bar._panel_active['epg'] == panel_shown('epg')
    c = brightest(pbtn)
    if shown:
        assert c[0] > 200 and c[2] < 130, f'展开态图标未用高亮色: {c}'
    else:
        assert min(c) > 180, f'收起态图标未回到普通按钮色: {c}'
assert panel_shown('playlist') == initial, '四次点击后应回到原状态'

print('POTPLAYER OVERLAY OK')
import sys as _sys
_sys.stdout.flush()
os._exit(0)
'''


def test_potplayer_overlay_sidebar_keeps_video_geometry():
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'offscreen'
    env['PYTHONPATH'] = _REPO_ROOT + os.pathsep + env.get('PYTHONPATH', '')
    result = subprocess.run(
        [sys.executable, '-c', _SCRIPT],
        cwd=_REPO_ROOT, env=env, capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0, (
        f"PotPlayer 覆盖侧栏检查退出码 {result.returncode}\n"
        f"--- stdout ---\n{result.stdout[-6000:]}\n"
        f"--- stderr ---\n{result.stderr[-12000:]}"
    )
    assert 'POTPLAYER OVERLAY OK' in result.stdout, result.stdout[-4000:]
