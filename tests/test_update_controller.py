"""更新器纯逻辑单测：产物命名、安装目标推导、版本比较、替换回滚。"""

import asyncio
import os
import sys
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.qt_stub import ensure_qt_available

ensure_qt_available()

from controllers import update_controller as uc  # noqa: E402


def test_platform_asset_names_derived_from_app_name():
    assert uc._get_platform_asset_name("Windows", "AMD64") == "GuangYu-Windows-x86_64.exe"
    assert uc._get_platform_asset_name("Darwin", "arm64") == "GuangYu-macOS-ARM64.zip"
    assert uc._get_platform_asset_name("Darwin", "x86_64") == "GuangYu-macOS-x86_64.zip"
    assert uc._get_platform_asset_name("Linux", "aarch64") == "GuangYu-Linux-ARM64.tar.gz"
    assert uc._get_platform_asset_name("Linux", "x86_64") == "GuangYu-Linux-x86_64.tar.gz"
    assert uc._get_platform_asset_name("FreeBSD", "x86_64") is None


def test_install_target_uses_runtime_executable_name():
    """Windows/Linux 安装目标必须是运行时真实可执行文件，而不是旧硬编码名。"""
    win_target = uc.resolve_install_target("Windows", os.path.join("C:", "Apps", "MyPlayer.exe"))
    assert os.path.basename(win_target) == "MyPlayer.exe"

    linux_target = uc.resolve_install_target("Linux", "/opt/guangyu/bin/MyPlayer")
    assert os.path.basename(linux_target) == "MyPlayer"


def test_install_target_resolves_macos_bundle():
    exe = "/Applications/GuangYu.app/Contents/MacOS/GuangYu"
    assert os.path.basename(uc.resolve_install_target("Darwin", exe)) == "GuangYu.app"

    # 非 bundle 结构时退回可执行文件本身
    plain = "/usr/local/bin/GuangYu"
    assert os.path.basename(uc.resolve_install_target("Darwin", plain)) == "GuangYu"


def test_parse_version_ignores_prerelease_suffix():
    assert uc.parse_version("v50.0.6.2") == (50, 0, 6, 2)
    assert uc.parse_version("V50.0.6.2") == (50, 0, 6, 2)
    assert uc.parse_version("50.0.6.2-rc2") == (50, 0, 6, 2)
    assert uc.parse_version("") == ()
    assert uc.parse_version("(API限制)") == ()


def test_is_newer_version_boundaries():
    assert uc.is_newer_version("50.0.6.1", "50.0.6.2") is True
    assert uc.is_newer_version("50.0.6.2", "50.0.6.2") is False
    assert uc.is_newer_version("50.0.6.9", "50.0.6.10") is True
    # 预发布后缀不能被当成额外的版本段（50.0.6.2-rc2 不应大于 50.0.6.2）
    assert uc.is_newer_version("50.0.6.2", "50.0.6.2-rc2") is False
    assert uc.is_newer_version("50.0.6.2", "v50.0.7") is True
    assert uc.is_newer_version("50.0.6.2", "") is False


def test_swap_in_place_replaces_target_and_keeps_backup(tmp_path):
    target = tmp_path / "GuangYu.exe"
    target.write_text("old", encoding="utf-8")
    new_file = tmp_path / "download.exe"
    new_file.write_text("new", encoding="utf-8")

    backup = uc.swap_in_place(str(new_file), str(target))

    assert target.read_text(encoding="utf-8") == "new"
    assert os.path.basename(backup) == "GuangYu.exe.old"
    assert open(backup, encoding="utf-8").read() == "old"
    assert not new_file.exists()


def test_swap_in_place_rolls_back_when_move_fails(tmp_path, monkeypatch):
    target = tmp_path / "GuangYu.exe"
    target.write_text("old", encoding="utf-8")
    new_file = tmp_path / "download.exe"
    new_file.write_text("new", encoding="utf-8")

    def _boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(uc.shutil, "move", _boom)

    with pytest.raises(OSError):
        uc.swap_in_place(str(new_file), str(target))

    # 旧文件必须原样可用，不能出现"旧版已删、新版未就位"
    assert target.read_text(encoding="utf-8") == "old"
    assert not os.path.exists(str(target) + uc.BACKUP_SUFFIX)


def test_swap_in_place_replaces_directory_bundle(tmp_path):
    target = tmp_path / "GuangYu.app"
    (target / "Contents" / "MacOS").mkdir(parents=True)
    (target / "Contents" / "Info.plist").write_text("old", encoding="utf-8")

    new_app = tmp_path / "extract" / "GuangYu.app"
    (new_app / "Contents" / "MacOS").mkdir(parents=True)
    (new_app / "Contents" / "Info.plist").write_text("new", encoding="utf-8")

    uc.swap_in_place(str(new_app), str(target))

    assert (target / "Contents" / "Info.plist").read_text(encoding="utf-8") == "new"
    assert (target.parent / "GuangYu.app.old" / "Contents" / "Info.plist").exists()


def test_find_app_bundle_requires_complete_structure(tmp_path):
    incomplete = tmp_path / "Broken.app"
    incomplete.mkdir()
    assert uc.find_app_bundle(str(tmp_path)) is None

    good = tmp_path / "GuangYu.app"
    (good / "Contents" / "MacOS").mkdir(parents=True)
    (good / "Contents" / "Info.plist").write_text("plist", encoding="utf-8")
    (good / "Contents" / "MacOS" / "GuangYu").write_text("bin", encoding="utf-8")

    assert uc.find_app_bundle(str(tmp_path)) == str(good)


def test_find_linux_executable_prefers_install_name(tmp_path):
    (tmp_path / "GuangYu").write_text("bin", encoding="utf-8")
    (tmp_path / "install.sh").write_text("script", encoding="utf-8")

    assert uc.find_linux_executable(str(tmp_path), "GuangYu") == str(tmp_path / "GuangYu")

    # 目录下只有一个可执行文件时才作为兜底采用，避免误选脚本
    # POSIX 下兜底判断依赖真实的可执行位，这里显式赋予
    single = tmp_path / "single"
    single.mkdir()
    fallback_bin = single / "GuangYu"
    fallback_bin.write_text("bin", encoding="utf-8")
    fallback_bin.chmod(0o755)
    assert uc.find_linux_executable(str(single), "NotExist") == str(fallback_bin)


def test_start_download_without_asset_does_not_download():
    """资产匹配失败时不得回退到 Release HTML 页面发起下载。"""
    controller = uc.UpdateController(MagicMock())
    controller._show_no_package_message = MagicMock()

    controller._start_download()

    assert controller._download_thread is None
    controller._show_no_package_message.assert_called_once()


def test_pending_download_without_asset_shows_message():
    controller = uc.UpdateController(MagicMock())
    controller._show_no_package_message = MagicMock()
    controller._pending_download = True

    controller._on_update_found("50.0.6.2", "50.0.6.1", "")

    assert controller._update_available is True
    assert controller._download_thread is None
    controller._show_no_package_message.assert_called_once()


def test_download_timeout_allows_slow_lines():
    """更新包约 240MB，600s 总超时隐含要求 ≥400KB/s，会误杀慢线路。"""
    timeout = uc.build_download_timeout()

    assert timeout.total is None  # 不再限制整包时长
    assert timeout.connect == uc.DOWNLOAD_CONNECT_TIMEOUT_S
    assert timeout.sock_read == uc.DOWNLOAD_READ_STALL_TIMEOUT_S
    assert uc.DOWNLOAD_CONNECT_TIMEOUT_S > 0
    assert uc.DOWNLOAD_READ_STALL_TIMEOUT_S >= 30  # 足以容忍短暂掉速


def test_describe_download_exception_distinguishes_timeout_and_refused():
    timeout_detail = uc.describe_download_exception(asyncio.TimeoutError(), 'body')
    assert '下载超时' in timeout_detail
    assert 'TimeoutError' in timeout_detail
    assert 'phase=body' in timeout_detail

    refused = ConnectionRefusedError(10061, '由于目标计算机积极拒绝，无法连接。')
    refused_detail = uc.describe_download_exception(refused, 'connect')
    assert '连接被拒绝' in refused_detail
    assert 'phase=connect' in refused_detail
    assert refused_detail != timeout_detail


def test_describe_download_exception_unwraps_aiohttp_os_error():
    """aiohttp 把底层连接拒绝包在 os_error 里，也要能识别成"连接被拒绝"。"""
    class _ConnectorError(Exception):
        def __init__(self):
            super().__init__('Cannot connect to host example.invalid:443')
            self.os_error = ConnectionRefusedError(10061, '由于目标计算机积极拒绝，无法连接。')

    detail = uc.describe_download_exception(_ConnectorError(), 'connect')
    assert '连接被拒绝' in detail


def test_describe_download_exception_never_blank():
    """str(e) 为空时必须带上类名/repr，不能再出现「下载失败: 」。"""
    fake_connector_error = type('ClientConnectorError', (Exception,), {})
    detail = uc.describe_download_exception(fake_connector_error(), 'connect')

    assert 'ClientConnectorError' in detail
    assert '连接服务器失败' in detail
    assert detail.replace('phase', '').strip() != ''


def test_download_failure_logs_type_phase_and_reason(monkeypatch):
    """run() 的异常分支必须记录异常类型、阶段与原因，而不是空消息。"""
    class _Lang:
        def tr(self, key, default=None):
            return default if default is not None else key

    thread = uc.UpdateDownloadThread('https://example.invalid/pkg.exe')

    async def _boom():
        thread._phase = 'body'
        raise asyncio.TimeoutError()

    thread._download = _boom
    logs = []
    fake_logger = MagicMock()
    fake_logger.error.side_effect = logs.append
    monkeypatch.setattr(uc, 'logger', fake_logger)
    monkeypatch.setattr('core.language_manager.LanguageManager', _Lang)

    thread.run()

    assert logs, '下载超时必须在日志里留下记录'
    assert 'TimeoutError' in logs[0]
    assert '下载超时' in logs[0]
    assert 'phase=body' in logs[0]
    assert logs[0] != '下载失败: '


def test_restart_env_drops_pyinstaller_home_dir(monkeypatch):
    """重启新版本时不能把旧进程的 onefile 解包目录传下去。

    父进程的 _PYI_APPLICATION_HOME_DIR 会让新进程复用旧 _MEI 目录而不解包，
    旧进程退出后该目录被删，新进程随即缺模块/缺资源。
    """
    monkeypatch.setenv('_PYI_APPLICATION_HOME_DIR', r'C:\Temp\_MEI000066c02')
    monkeypatch.setenv('_PYI_ARCHIVE_FILE', r'D:\iptv\GuangYu.exe')
    monkeypatch.setenv('_PYI_PARENT_PROCESS_LEVEL', '1')
    monkeypatch.setenv('_PYI_SPLASH_IPC', '12345')

    env = uc.build_restart_env()

    for key in uc._PYI_ENV_KEYS:
        assert key not in env
    # 不能改动本进程自己的环境，只影响被启动的新进程
    assert os.environ.get('_PYI_APPLICATION_HOME_DIR') == r'C:\Temp\_MEI000066c02'


def test_restart_env_strips_old_meipass_from_library_path(monkeypatch):
    """Linux/macOS 引导器把 _MEIPASS 追加进库搜索路径，重启时也要剔除。"""
    meipass = os.path.join(os.path.dirname(os.path.abspath(__file__)), '_MEI_test')
    monkeypatch.setattr(sys, '_MEIPASS', meipass, raising=False)
    monkeypatch.setenv(
        'LD_LIBRARY_PATH', os.pathsep.join([meipass, '/opt/other/lib'])
    )

    env = uc.build_restart_env()

    assert meipass not in env['LD_LIBRARY_PATH'].split(os.pathsep)
    assert '/opt/other/lib' in env['LD_LIBRARY_PATH'].split(os.pathsep)


def test_restart_env_drops_library_path_when_only_meipass(monkeypatch):
    """库搜索路径只剩旧解包目录时整条删掉，避免留下空值。"""
    meipass = os.path.join(os.path.dirname(os.path.abspath(__file__)), '_MEI_test')
    monkeypatch.setattr(sys, '_MEIPASS', meipass, raising=False)
    monkeypatch.setenv('LD_LIBRARY_PATH', meipass)

    env = uc.build_restart_env()

    assert 'LD_LIBRARY_PATH' not in env


def test_install_windows_starts_new_exe_with_clean_env(tmp_path, monkeypatch):
    """Windows 覆盖安装后 Popen 新 exe 必须带上剥离过 _PYI_* 的环境变量。"""
    target = tmp_path / 'GuangYu.exe'
    target.write_text('new', encoding='utf-8')
    monkeypatch.setenv('_PYI_APPLICATION_HOME_DIR', r'C:\Temp\_MEI000066c02')

    captured = {}

    def _fake_popen(args, **kwargs):
        captured['args'] = args
        captured['env'] = kwargs.get('env')
        return MagicMock()

    monkeypatch.setattr(uc, 'resolve_install_target', lambda *a, **k: str(target))
    monkeypatch.setattr(uc, 'swap_in_place', lambda new, old: str(target) + uc.BACKUP_SUFFIX)
    monkeypatch.setattr(uc.subprocess, 'Popen', _fake_popen)
    monkeypatch.setattr(uc, '_remove_path', lambda _path: None)
    monkeypatch.setattr(uc.QApplication, 'quit', staticmethod(lambda: None))

    controller = uc.UpdateController(MagicMock())
    assert controller._install_windows(str(target)) is True

    assert captured['args'] == [str(target)]
    assert captured['env'] is not None
    assert '_PYI_APPLICATION_HOME_DIR' not in captured['env']


class _FakeFinishedSignal:
    """模拟 QThread.finished 的 connect 行为"""

    def __init__(self):
        self._slots = []

    def connect(self, slot):
        self._slots.append(slot)

    def emit_finished(self):
        for slot in list(self._slots):
            slot()


class _FakeCheckThread:
    """替身：QThread 结束后 C++ 对象会销毁，这里用 finished 模拟该生命周期"""

    def __init__(self):
        self.update_found = MagicMock()
        self.check_completed = MagicMock()
        self.finished = _FakeFinishedSignal()
        self.start = MagicMock()
        self.deleteLater = MagicMock()
        self.parent = None

    def setParent(self, parent):
        self.parent = parent

    def isRunning(self):
        return False

    def requestInterruption(self):
        pass

    def wait(self, timeout=0):
        return True

    def finish(self):
        self.finished.emit_finished()


def _make_update_window():
    window = MagicMock()
    window.language_manager.tr = lambda key, default='': default
    window.status_bar_show_message = MagicMock()
    return window


def _install_fake_check_threads(monkeypatch):
    created = []

    def _factory():
        thread = _FakeCheckThread()
        created.append(thread)
        return thread

    monkeypatch.setattr(uc, 'UpdateCheckThread', _factory)
    return created


def test_repeat_update_clicks_keep_working(monkeypatch):
    """同一进程内反复点击更新：每次都要能真正发起检查，不能静默失败。"""
    created = _install_fake_check_threads(monkeypatch)
    logs = []
    fake_logger = MagicMock()
    fake_logger.error.side_effect = logs.append
    monkeypatch.setattr(uc, 'logger', fake_logger)
    # 未发现新版本时会给弹窗提示，测试里不需要真的弹
    monkeypatch.setattr(uc, 'QMessageBox', MagicMock())

    window = _make_update_window()
    controller = uc.UpdateController(window)

    for _ in range(3):
        controller.download_and_install()
        controller._on_update_check_completed(False, '版本检查失败')
        created[-1].finish()  # 线程正常结束 → finished 触发清理

    assert len(created) == 3, '每次点击都应发起一次新的版本检查'
    assert controller._check_thread is None
    assert not any('Internal C++ object' in m for m in logs)


def test_stale_deleted_check_thread_is_tolerated(monkeypatch):
    """旧线程 C++ 对象已销毁时，isRunning() 抛 RuntimeError 不能挡住新检查。"""
    created = _install_fake_check_threads(monkeypatch)
    fake_logger = MagicMock()
    monkeypatch.setattr(uc, 'logger', fake_logger)

    controller = uc.UpdateController(_make_update_window())
    dead_thread = MagicMock()
    dead_thread.isRunning.side_effect = RuntimeError(
        'Internal C++ object (UpdateCheckThread) already deleted.'
    )
    controller._check_thread = dead_thread

    controller.check_for_updates(force=True)

    assert created, '必须仍然发起新的版本检查'
    assert controller._check_thread is created[0]
    fake_logger.error.assert_not_called()


def test_check_start_failure_is_visible_and_retryable(monkeypatch):
    """启动检查失败要给出界面提示，且允许再次点击重试。"""
    class _BrokenCheckThread(_FakeCheckThread):
        def __init__(self):
            super().__init__()
            # 实例属性会覆盖类方法，这里直接给替身注入抛错行为
            self.start = MagicMock(side_effect=RuntimeError('boom'))

    monkeypatch.setattr(uc, 'UpdateCheckThread', _BrokenCheckThread)
    fake_logger = MagicMock()
    monkeypatch.setattr(uc, 'logger', fake_logger)

    window = _make_update_window()
    controller = uc.UpdateController(window)

    controller.download_and_install()
    controller.download_and_install()

    assert window.status_bar_show_message.call_count == 2, '两次点击都应有可见提示'
    message = window.status_bar_show_message.call_args[0][0]
    assert '检查更新失败' in message
    assert controller._update_checked is False, '失败后不能被标记为已检查'


def test_update_without_download_url_shows_explicit_message():
    """检查到新版本但当前平台没有安装包时，必须弹明确提示。"""
    controller = uc.UpdateController(_make_update_window())
    controller._show_no_package_message = MagicMock()
    controller._pending_download = True
    controller._update_available = True
    controller._download_url = ''

    controller._on_update_check_completed(True, '发现新版本: 50.0.7.12')

    controller._show_no_package_message.assert_called_once()
