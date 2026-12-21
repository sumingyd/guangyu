"""离屏 QTest：主题切换后按钮/列表仍可点击，旧壳不会残留。

重放用户反馈的关键路径：
* classic → mediacenter → minimal，检查旧顶部导航/货架/覆盖层被真正销毁；
* 逐套主题点击底部控制条按钮、频道列表项，断言信号/选中状态发生变化；
* 连续来回切换，确认任何时刻只有一条控制条，且没有全屏透明遮挡层。
"""

import importlib.util
import os
import subprocess
import sys

import pytest

from tests.qt_stub import qt_is_stub

if qt_is_stub():
    pytest.skip("当前使用 PySide6 替身，跳过 QTest 点击测试", allow_module_level=True)
if importlib.util.find_spec("PySide6.QtWidgets") is None:
    pytest.skip("未安装 PySide6，跳过 QTest 点击测试", allow_module_level=True)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_CLICK_SCRIPT = r'''
import os, tempfile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
home = tempfile.mkdtemp(prefix='gy_click_')
os.environ['HOME'] = home
os.environ['XDG_CONFIG_HOME'] = os.path.join(home, '.config')
os.environ['XDG_CACHE_HOME'] = os.path.join(home, '.cache')
# Windows 下配置写在 %APPDATA%，不重定向会把切主题结果写进用户真实配置
os.environ['APPDATA'] = os.path.join(home, 'appdata')
os.environ['LOCALAPPDATA'] = os.path.join(home, 'localappdata')
os.makedirs(os.environ['APPDATA'], exist_ok=True)
os.makedirs(os.environ['LOCALAPPDATA'], exist_ok=True)

from PySide6.QtCore import Qt, QPoint
from PySide6.QtWidgets import QApplication, QWidget, QToolButton, QListWidgetItem
from PySide6.QtTest import QTest, QSignalSpy

app = QApplication.instance() or QApplication([])
import pyqt_player
from pyqt_player import IPTVPlayer
for name in ('_check_for_updates_async', '_auto_start_server', 'start_subscription_timers'):
    if hasattr(IPTVPlayer, name):
        setattr(IPTVPlayer, name, lambda self, *a, **k: None)

window = IPTVPlayer()
window.show()
app.processEvents(); app.processEvents()
window._initial_position_fixed = True
window.resize(1024, 682)
engine = window.layout_engine

channels = [{
    'name': f'测试频道{i}', 'url': f'http://example.invalid/{i}', 'group': '测试分组',
    'tvg_id': f'test{i}', 'tvg_chno': str(i + 1), 'logo': '', '_all_tags': {},
    '_raw_extinf': f'#EXTINF:-1,测试频道{i}',
} for i in range(6)]
store = getattr(window.channel_model, '_channel_store', None)
if store is not None:
    store.replace_all(channels); store.rebuild()
app.processEvents()

# 频道列表自身塞两行，避免依赖订阅加载，专测列表项命中
list_widget = getattr(window, 'channel_list', None)
if list_widget is not None and list_widget.count() == 0:
    list_widget.addItem(QListWidgetItem('测试频道 A'))
    list_widget.addItem(QListWidgetItem('测试频道 B'))
    app.processEvents()

SHELL_NAMES = {'layoutTopNav', 'layoutCardBand', 'layoutInfoBar', 'spectrumPlaceholder',
               'epgTimelineStrip', 'tivimateCanvas', 'themeControlBar',
               'layoutNavRail', 'layoutSidebar'}
EXPECTED = {
    'classic': set(),
    'potplayer': {'themeControlBar', 'layoutSidebar'},
    'mediacenter': {'layoutTopNav', 'layoutCardBand', 'layoutInfoBar',
                    'epgTimelineStrip', 'themeControlBar'},
    'minimal': {'themeControlBar'},
    'tivimate': {'layoutSidebar', 'epgTimelineStrip', 'tivimateCanvas', 'themeControlBar'},
    'kodi': {'layoutTopNav', 'layoutCardBand', 'epgTimelineStrip', 'themeControlBar'},
    'winamp': {'spectrumPlaceholder', 'themeControlBar'},
}


def visible_bars():
    return int(engine.control_bar is not None and engine.control_bar.isVisible()) + \
        int(window.floating_dock is not None and window.floating_dock.isVisible())


def shell_names():
    return {w.objectName() for w in window.central_widget.findChildren(QWidget)
            if w.objectName() in SHELL_NAMES}


def switch(theme):
    window.set_layout_theme(theme)
    app.processEvents(); app.processEvents()
    window.update_floating_position()
    app.processEvents()
    assert engine.current_theme == theme, (engine.current_theme, theme)
    assert visible_bars() == 1, f'{theme} 底栏数量={visible_bars()}'
    assert shell_names() == EXPECTED[theme], (theme, shell_names(), EXPECTED[theme])
    if theme != 'classic':
        assert not window.floating_dock.isVisible(), f'{theme} 旧悬浮底栏未隐藏'


def find_clickable_button():
    sources = []
    if engine.control_bar is not None:
        sources.append(engine.control_bar)
    if window.floating_dock is not None:
        sources.append(window.floating_dock)
    for source in sources:
        for btn in source.findChildren(QToolButton):
            if btn.isVisible() and btn.isEnabled() and btn.width() > 8:
                return btn
    return None


for theme in ('classic', 'potplayer', 'mediacenter', 'minimal',
              'tivimate', 'kodi', 'winamp'):
    switch(theme)
    btn = find_clickable_button()
    assert btn is not None, f'{theme} 找不到可点击按钮'
    spy = QSignalSpy(btn.clicked)
    # 先用 childAt 做命中测试：同位置最上层必须是该按钮或其子控件
    center = btn.rect().center()
    if engine.control_bar is not None:
        hit = window.central_widget.childAt(
            window.central_widget.mapFromGlobal(btn.mapToGlobal(center)))
        assert hit is not None and (hit is btn or btn.isAncestorOf(hit)), \
            f'{theme} 按钮被 {type(hit).__name__ if hit else None} 遮挡'
    QTest.mouseClick(btn, Qt.MouseButton.LeftButton, pos=center)
    app.processEvents()
    assert spy.count() >= 1, f'{theme} 按钮点击没有触发 clicked 信号'

    # 频道列表面板按钮：点击应切换面板可见性（PotPlayer/Kodi）
    panel_btns = [b for b in (engine.control_bar.findChildren(QToolButton)
                              if engine.control_bar is not None else [])
                  if b.objectName() == 'barPanelButton' and b.isVisible()]
    if panel_btns:
        before = window.panel_vis.get_visible('playlist')
        QTest.mouseClick(panel_btns[0], Qt.MouseButton.LeftButton,
                         pos=panel_btns[0].rect().center())
        app.processEvents(); app.processEvents()
        assert window.panel_vis.get_visible('playlist') != before, \
            f'{theme} 播放列表面板按钮未切换状态'

# --- PotPlayer 专属：页签切换、折叠按钮、控制条按钮全部可点 ---
switch('potplayer')
sidebar = engine._sidebar
assert sidebar is not None and sidebar.isVisible()
assert sidebar.current_tab == 'playlist'
for key in ('epg', 'playlist'):
    btn = sidebar._buttons[key]
    assert btn.isVisible() and btn.isEnabled(), f'侧栏页签 {key} 不可点击'
    QTest.mouseClick(btn, Qt.MouseButton.LeftButton, pos=btn.rect().center())
    app.processEvents(); app.processEvents()
    assert sidebar.current_tab == key, f'点击 {key} 页签后未切换'
    assert window.panel_vis.get_visible(key)
    assert sidebar._stack.currentWidget() is not None

# 折叠按钮：收起到窄条，再展开
collapse_btn = sidebar._collapse_btn
QTest.mouseClick(collapse_btn, Qt.MouseButton.LeftButton, pos=collapse_btn.rect().center())
app.processEvents(); app.processEvents()
assert sidebar.collapsed, '折叠按钮未收起侧栏'
QTest.mouseClick(collapse_btn, Qt.MouseButton.LeftButton, pos=collapse_btn.rect().center())
app.processEvents(); app.processEvents()
assert not sidebar.collapsed, '再点折叠按钮未展开侧栏'

# 控制条上的主要按钮都要能命中并点击（不被侧栏/覆盖层遮挡）
# 不含「更多」菜单与全屏按钮：前者 exec 子菜单会阻塞，后者会改变窗口形态
main_buttons = [btn for btn in engine.control_bar.findChildren(QToolButton)
                if btn.objectName() == 'barPanelButton'
                or btn in (getattr(window, 'prev_ch_button', None),
                           getattr(window, 'play_button', None),
                           getattr(window, 'next_ch_button', None),
                           getattr(window, 'stop_button', None))]
assert len(main_buttons) >= 4, 'PotPlayer 控制条主要按钮缺失'
for btn in main_buttons:
    if not (btn.isVisible() and btn.isEnabled() and btn.width() > 8):
        continue
    center = btn.rect().center()
    hit = window.central_widget.childAt(
        window.central_widget.mapFromGlobal(btn.mapToGlobal(center)))
    assert hit is not None and (hit is btn or btn.isAncestorOf(hit)), \
        f'PotPlayer 控制条按钮被 {type(hit).__name__ if hit else None} 遮挡'
    QTest.mouseClick(btn, Qt.MouseButton.LeftButton, pos=center)
    app.processEvents()

# classic <-> potplayer 来回切换：覆盖侧栏/控制条旧壳必须清零
from shiboken6 import isValid
for _ in range(2):
    old_sidebar = engine._sidebar
    old_bar = engine.control_bar
    switch('classic')
    assert shell_names() == set(), f'classic 残留旧壳: {shell_names()}'
    assert window.video_host.parent() is engine._splitter
    assert not isValid(old_sidebar), '旧侧栏只隐藏未销毁'
    assert not isValid(old_bar), '旧控制条只隐藏未销毁'
    switch('potplayer')
    assert shell_names() == {'themeControlBar', 'layoutSidebar'}, \
        f'potplayer 旧壳未清干净: {shell_names()}'
    assert engine._sidebar.parent() is window.central_widget
    assert window.top_layout.indexOf(engine._sidebar) >= 0
    # 底栏收进视频列容器：侧栏满高到底，底栏宽度跟视频列同步
    assert engine.control_bar.parent() is window.video_host, '底栏应放进视频列容器'
    assert abs(engine.control_bar.width() - window.video_host.width()) <= 1, \
        '底栏宽度应与视频列一致'
    side_bottom = engine._sidebar.mapTo(
        window.central_widget, engine._sidebar.rect().bottomLeft()).y()
    assert abs(side_bottom - (window.central_widget.height() - 1)) <= 2, \
        '侧栏没有从顶部到底'

# classic 下真实点击频道列表项
switch('classic')
if list_widget is not None and list_widget.count() > 0:
    window.panel_vis.set_visible('playlist', True)
    app.processEvents(); app.processEvents()
    list_widget.setCurrentRow(-1)
    rect = list_widget.visualItemRect(list_widget.item(0))
    assert rect.isValid() and rect.height() > 0, '频道列表项没有可点击区域'
    QTest.mouseClick(list_widget.viewport(), Qt.MouseButton.LeftButton,
                     pos=rect.center())
    app.processEvents()
    assert list_widget.currentRow() == 0, '频道列表项点击后未选中'

# 连续来回切换，旧壳不能累积
for _ in range(2):
    for theme in ('classic', 'mediacenter', 'minimal', 'tivimate', 'classic'):
        switch(theme)
assert visible_bars() == 1
assert shell_names() == set()
assert window.floating_dock.isVisible(), 'classic 应恢复悬浮底栏'

print('CLICK OK')
import sys as _sys
_sys.stdout.flush()
os._exit(0)
'''


def test_theme_clicks_and_full_shell_rebuild():
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'offscreen'
    env['PYTHONPATH'] = _REPO_ROOT + os.pathsep + env.get('PYTHONPATH', '')
    result = subprocess.run(
        [sys.executable, '-c', _CLICK_SCRIPT],
        cwd=_REPO_ROOT, env=env, capture_output=True, text=True, timeout=300,
    )
    assert result.returncode == 0, (
        f"点击冒烟退出码 {result.returncode}\n"
        f"--- stdout ---\n{result.stdout[-6000:]}\n"
        f"--- stderr ---\n{result.stderr[-12000:]}"
    )
    assert 'CLICK OK' in result.stdout, result.stdout[-6000:]
