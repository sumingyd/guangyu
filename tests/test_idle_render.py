"""空闲停绘控制器的 Qt 冒烟测试（离屏，无需真实显示）。

验证：
  * 窗口不可见时进入空闲，``stop`` 策略的定时器被停、``slow`` 策略被降频；
  * 用户输入触发恢复，定时器间隔/运行状态还原；
  * 计数器与 shutdown(restore=False) 不唤醒定时器。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PySide6.QtWidgets')

from PySide6.QtCore import QEvent, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from core.idle_render import IdleRenderController, POLICY_SLOW, POLICY_STOP  # noqa: E402


# 模块结束后仍保留 QApplication 的强引用：PySide6 在 Python 包装对象被回收时
# 会销毁底层 QApplication，后续测试模块再调用 QApplication.instance() 就会拿到
# 悬空实例，在 processEvents() 时直接崩溃（Windows 上表现为 access violation）。
_APP_REF = None


@pytest.fixture(scope='module')
def app():
    global _APP_REF
    _APP_REF = QApplication.instance() or QApplication([])
    yield _APP_REF


class _PlayerStub:
    is_playing = False
    is_paused = False


class _WindowStub(QWidget):
    def __init__(self):
        super().__init__()
        self.player_controller = _PlayerStub()
        self.epg_panel = None
        self.playlist_panel = None
        self.floating_panel = None

    def windowHandle(self):
        # 离屏平台上部分 Qt/runner 组合在创建 QWindow 时会触发原生堆损坏
        # （Windows CI 可稳定复现），这些用例不验证遮挡判定，直接返回 None
        # 让 _sample 按窗口可见处理即可。
        return None


def _make_controller(window, **kwargs):
    kwargs.setdefault('idle_after_seconds', 0)
    kwargs.setdefault('occluded_confirm_seconds', 0)
    kwargs.setdefault('poll_interval_ms', 60000)  # 手动驱动，避免测试等待
    return IdleRenderController(window, **kwargs)


def test_idle_stops_and_slows_timers_then_input_restores(app):
    window = _WindowStub()  # 不 show -> window_visible=False -> 立即空闲
    stop_timer = QTimer(window)
    stop_timer.setInterval(1000)
    stop_timer.start()
    slow_timer = QTimer(window)
    slow_timer.setInterval(40)
    slow_timer.start()
    calls = {'pause': 0, 'resume': 0}

    ctrl = _make_controller(window)
    ctrl.register_timer('stop_me', stop_timer, policy=POLICY_STOP)
    ctrl.register_timer('slow_me', slow_timer, policy=POLICY_SLOW, idle_interval_ms=500)
    ctrl.register_callbacks('slow_me', on_idle=lambda: calls.__setitem__('pause', calls['pause'] + 1),
                            on_active=lambda: calls.__setitem__('resume', calls['resume'] + 1))
    ctrl.start()
    try:
        ctrl._evaluate()
        assert ctrl.is_idle
        assert not stop_timer.isActive()
        assert slow_timer.interval() == 500
        assert calls == {'pause': 1, 'resume': 0}
        assert ctrl.enter_count == 1

        ctrl.note_activity()
        assert not ctrl.is_idle
        assert stop_timer.isActive()
        assert slow_timer.interval() == 40
        assert calls == {'pause': 1, 'resume': 1}
        assert ctrl.exit_count == 1
    finally:
        ctrl.shutdown()
        # 测试自己创建的定时器要显式停掉：窗口对象随后会被回收，
        # 若定时器仍处于激活状态，Windows 上排队中的 WM_TIMER 会在
        # 后续用例 processEvents 时投递给已销毁的接收者（access violation）。
        stop_timer.stop()
        slow_timer.stop()


def test_playing_window_stays_active(app):
    window = _WindowStub()
    window.show()
    window.player_controller.is_playing = True
    window.player_controller.is_paused = False
    timer = QTimer(window)
    timer.setInterval(100)
    timer.start()

    ctrl = _make_controller(window, occluded_confirm_seconds=999)
    ctrl.register_timer('t', timer, policy=POLICY_STOP)
    ctrl.start()
    try:
        ctrl._evaluate()
        assert not ctrl.is_idle
        assert timer.isActive()
    finally:
        ctrl.shutdown()
        timer.stop()
        window.hide()


def test_open_panel_keeps_active(app):
    window = _WindowStub()
    window.show()
    panel = QWidget(window)
    panel.show()
    window.epg_panel = panel

    ctrl = _make_controller(window, occluded_confirm_seconds=999)
    ctrl.start()
    try:
        ctrl._evaluate()
        assert not ctrl.is_idle
    finally:
        ctrl.shutdown()
        panel.hide()
        window.hide()


def test_shutdown_without_restore_does_not_restart_timers(app):
    window = _WindowStub()
    timer = QTimer(window)
    timer.setInterval(1000)
    timer.start()

    ctrl = _make_controller(window)
    ctrl.register_timer('t', timer, policy=POLICY_STOP)
    ctrl.start()
    ctrl._evaluate()
    assert ctrl.is_idle and not timer.isActive()

    ctrl.shutdown(restore=False)
    assert not timer.isActive(), '退出流程不应唤醒指向播放句柄的定时器'
    assert timer.interval() == 1000, '间隔仍需还原，便于下次启动'


def test_lazy_timer_is_registered_after_creation(app):
    window = _WindowStub()
    holder = {}

    def resolver():
        return holder.get('timer')

    ctrl = _make_controller(window)
    ctrl.register_lazy('lazy', resolver, policy=POLICY_STOP)
    ctrl.start()
    try:
        ctrl._evaluate()
        assert ctrl.is_idle
        timer = QTimer(window)
        timer.setInterval(200)
        timer.start()
        holder['timer'] = timer
        # 空闲期间新建的定时器要下一轮才被处理（模拟按需创建歌词）
        ctrl._evaluate()
        assert not timer.isActive()
    finally:
        ctrl.shutdown()


def test_status_snapshot_is_observable(app):
    window = _WindowStub()
    ctrl = _make_controller(window)
    ctrl.register_timer('a', QTimer(window), policy=POLICY_STOP)
    status = ctrl.get_status()
    assert status['idle'] is False
    assert status['registered'] == ['a']
    assert {'enter_count', 'exit_count', 'paused_timers', 'reason'} <= set(status)


def test_window_state_event_defers_with_validity_guard(app, monkeypatch):
    """窗口显隐后的立即重算必须走带对象有效性校验的延迟调用。

    裸 QTimer.singleShot 在窗口/控制器先被销毁、事件稍后才处理时会调用到
    已删除的 QObject；Windows CI 上表现为 processEvents 阶段的 access violation。
    """
    window = _WindowStub()
    ctrl = _make_controller(window)
    calls = []
    monkeypatch.setattr('core.idle_render.safe_single_shot',
                        lambda ms, target, cb: calls.append((ms, target, cb)))

    ctrl.eventFilter(window, QEvent(QEvent.Type.Show))

    assert calls and calls[0][0] == 0
    assert calls[0][1] is ctrl
    assert calls[0][2] == ctrl._evaluate


class _BrokenPolicy:
    """模拟运行期判定对象被替换成会抛异常的版本。"""

    idle_after_seconds = 60.0

    def evaluate(self, snapshot, now):
        raise TypeError("__init__() should return None, not 'NoneType'")


def test_evaluate_error_backs_off_limits_logs_and_degrades(app, monkeypatch):
    window = _WindowStub()
    ctrl = IdleRenderController(window, idle_after_seconds=0, poll_interval_ms=1000)
    ctrl._policy = _BrokenPolicy()
    warnings = []
    monkeypatch.setattr('core.idle_render.logger.warning',
                        lambda msg, *a, **k: warnings.append(msg))
    ctrl.start()
    try:
        ctrl._evaluate()  # 不向上抛
        assert ctrl._poll_timer.interval() == 1000
        ctrl._evaluate()
        assert ctrl._poll_timer.interval() == 2000
        # 连续失败不重复刷日志
        assert len(warnings) == 1
        for _ in range(3):
            ctrl._evaluate()
        assert ctrl._degraded and not ctrl._poll_timer.isActive()
        assert len(warnings) == 2

        # 用户操作后恢复轮询与配置间隔
        ctrl.note_activity()
        assert not ctrl._degraded
        assert ctrl._poll_timer.isActive()
        assert ctrl._poll_timer.interval() == 1000
    finally:
        ctrl.shutdown(restore=False)
