"""后端服务层审计修复的回归测试。

覆盖：http_session 运行期改写串行化/UA 清理、ffprobe 管道排空、
EPG 单飞等待、扫描结果合并、场景回调跨线程投递、更新重启清理顺序。
"""
import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

import controllers.update_controller as uc_mod
import services.autocrop_service as autocrop_mod
import services.ffprobe_validator_service as ffprobe_mod
import utils.http_session as http_session
import utils.thread_safety as thread_safety
from core.subscription_manager import SubscriptionManager
from server.context import merge_scanned_channels


# ---------------- http_session ----------------

class _CountingHeaders(dict):
    def __init__(self):
        super().__init__()
        self.writes = 0

    def __setitem__(self, key, value):
        self.writes += 1
        super().__setitem__(key, value)

    def pop(self, key, default=None):
        self.writes += 1
        return super().pop(key, default)


def _install_config(monkeypatch, values):
    def fake_read(section, key, default=''):
        return values.get((section, key), default)

    monkeypatch.setattr(http_session, '_read_config', fake_read)


def test_http_session_applies_only_on_change_and_removes_user_agent(monkeypatch):
    values = {('Network', 'user_agent'): 'UA/1'}
    _install_config(monkeypatch, values)
    monkeypatch.setattr(http_session, '_direct_mode', False)
    session = SimpleNamespace(
        headers=_CountingHeaders(),
        proxies={},
        _isep_proxies={},
        trust_env=True,
    )

    http_session._apply_runtime_config(session)
    assert session.headers['User-Agent'] == 'UA/1'
    writes = session.headers.writes

    http_session._apply_runtime_config(session)
    assert session.headers.writes == writes, '配置未变化时不应重复改写共享会话'

    values[('Network', 'user_agent')] = ''
    http_session._apply_runtime_config(session)
    assert 'User-Agent' not in session.headers


# ---------------- autocrop 截图等待 ----------------

def test_wait_for_screenshot_until_file_is_written(tmp_path):
    path = tmp_path / 'shot.png'

    def writer():
        time.sleep(0.2)
        path.write_bytes(b'png')

    threading.Thread(target=writer, daemon=True).start()
    assert autocrop_mod._wait_for_screenshot(str(path), timeout=2)
    assert autocrop_mod._wait_for_screenshot(str(tmp_path / 'missing.png'), timeout=0.2) is False


# ---------------- ffprobe 管道排空 ----------------

def test_ffprobe_drains_large_stderr_without_false_timeout(monkeypatch):
    script = (
        'import sys\n'
        'sys.stderr.write("x" * 200000)\n'
        'sys.stderr.flush()\n'
        'sys.stdout.write(%r)\n'
        'sys.stdout.flush()\n'
    ) % json.dumps({
        'streams': [{
            'codec_type': 'video', 'codec_name': 'h264',
            'width': 1280, 'height': 720,
        }],
        'format': {},
    })
    cmd = [sys.executable, '-c', script]

    validator = ffprobe_mod.FfprobeStreamValidator()
    monkeypatch.setattr(type(validator), '_get_ffprobe_path', classmethod(lambda cls: '/fake/ffprobe'))
    monkeypatch.setattr(validator, '_build_ffprobe_command', lambda *a, **k: cmd)
    monkeypatch.setattr(validator, '_get_semaphore', lambda: threading.Semaphore(1))

    ctx = __import__('services.network_context', fromlist=['NetworkContext']).NetworkContext(
        connect_timeout=1, analyze_timeout=1
    )
    validator.set_scan_context(ctx)
    validator._terminating = False

    start = time.time()
    result = validator.validate_stream('http://example.test/live.ts', timeout=1)
    elapsed = time.time() - start

    assert result['valid'] is True, result
    assert result['resolution'] == '1280x720'
    assert elapsed < 5, '管道写满后不应一直等到超时才返回'


# ---------------- EPG 单飞 ----------------

def test_epg_singleflight_waits_and_returns_running_result():
    manager = object.__new__(SubscriptionManager)
    manager._epg_load_lock = threading.Lock()
    manager._epg_load_cond = threading.Condition()
    manager._epg_load_running = False
    manager._epg_load_result = False

    calls = []

    def fake_inner(status_callback=None, force_download=False):
        calls.append(1)
        time.sleep(0.3)
        return True

    manager._load_all_epg_data_inner = fake_inner
    results = []
    first = threading.Thread(target=lambda: results.append(manager.load_all_epg_data()))
    first.start()
    time.sleep(0.05)

    start = time.time()
    merged = manager.load_all_epg_data()
    elapsed = time.time() - start
    first.join(timeout=3)

    assert merged is True
    assert elapsed >= 0.2, '合并请求应等待正在执行的加载完成'
    assert len(calls) == 1, '不应重复执行全量加载'
    assert results == [True]


# ---------------- 扫描结果合并 ----------------

def test_merge_scanned_channels_replaces_previous_scan_without_touching_subscriptions():
    existing = [
        {'url': 'http://a/sub', 'group': '订阅分组'},
        {'url': 'http://a/old', 'group': '扫描结果'},
    ]
    found = [
        {'url': 'http://a/new', 'group': '扫描结果'},
        {'url': 'http://a/sub', 'group': '扫描结果'},  # 与订阅重复
        {'url': 'http://a/new', 'group': '扫描结果'},  # 本轮内部重复
    ]
    merged, added = merge_scanned_channels(existing, found, append=False)

    assert [c['url'] for c in merged] == ['http://a/sub', 'http://a/new']
    assert [c['url'] for c in added] == ['http://a/new']


# ---------------- 场景回调 ----------------

def test_scene_changed_is_dispatched_through_invoke_on_thread(monkeypatch):
    from controllers.context_menu_controller import ContextMenuController

    applied = []
    dispatched = []

    def fake_invoke(owner, fn):
        dispatched.append(owner)
        fn()

    monkeypatch.setattr(thread_safety, 'invoke_on_thread', fake_invoke)
    monkeypatch.setattr(
        'controllers.context_menu_controller.safe_single_shot',
        lambda *a, **k: (_ for _ in ()).throw(AssertionError('不应直接依赖 singleShot 跨线程')),
    )
    facade = SimpleNamespace(
        window=object(),
        _apply_scene_params=lambda params, scene_type: applied.append((params, scene_type)),
    )
    fake_self = SimpleNamespace(_facade=facade)

    ContextMenuController._on_scene_changed(fake_self, {'key': 1}, 'movie')

    assert dispatched == [facade.window]
    assert applied == [({'key': 1}, 'movie')]


# ---------------- HDR 切换投递到 GUI 线程 ----------------

def test_hdr_change_is_dispatched_to_gui_thread(monkeypatch):
    import server.app as app_mod
    import server.routes as routes

    called = []
    dispatched = []

    class _Player:
        def reinit_for_hdr_change(self, mode):
            called.append(('direct', mode))

    class _Req:
        async def json(self):
            return {'mode': 'disable'}

    def fake_invoke(owner, fn):
        dispatched.append(owner)
        fn()

    monkeypatch.setattr(app_mod, 'is_shutting_down', lambda: False)
    monkeypatch.setattr(routes, '_get_player', lambda: _Player())
    monkeypatch.setattr(routes, 'get_main_window', lambda: object())
    monkeypatch.setattr(thread_safety, 'invoke_on_thread', fake_invoke)

    resp = asyncio.run(routes.handle_player_hdr(_Req()))
    body = json.loads(resp.body.decode('utf-8'))

    assert resp.status == 200
    assert body.get('accepted') is True
    assert dispatched
    assert called == [('direct', 'disable')]


# ---------------- 更新重启清理顺序 ----------------

def test_update_restart_runs_shutdown_before_starting_new_process(monkeypatch, tmp_path):
    order = []
    target = str(tmp_path / 'app.exe')
    update_file = str(tmp_path / 'update.exe')
    open(update_file, 'wb').write(b'x')

    monkeypatch.setattr(uc_mod, 'resolve_install_target', lambda platform: target)
    monkeypatch.setattr(uc_mod, 'swap_in_place', lambda src, dst: str(tmp_path / 'backup.exe'))
    monkeypatch.setattr(uc_mod, 'restore_backup', lambda backup, dst: None)
    monkeypatch.setattr(uc_mod, '_remove_path', lambda path: None)
    monkeypatch.setattr(uc_mod, 'build_restart_env', lambda: {})
    monkeypatch.setattr(uc_mod, 'subprocess', SimpleNamespace(
        Popen=lambda *a, **k: order.append('popen')
    ))
    monkeypatch.setattr(uc_mod.QApplication, 'quit', lambda: order.append('quit'))

    handler = SimpleNamespace(shutdown_for_restart=lambda: order.append('shutdown'))
    controller = object.__new__(uc_mod.UpdateController)
    controller.window = SimpleNamespace(event_handler=handler)
    controller._verify_downloaded_file = lambda path: True

    assert controller._install_windows(update_file) is True
    assert order == ['shutdown', 'popen', 'quit']
