"""日志“文件落盘级别”与“界面显示级别”解耦的回归测试。

期望：切换日志等级只影响应用内查看/logcat 的过滤；app.log 始终记录 DEBUG 及以上。
"""

import importlib.util
import logging
import os
from logging.handlers import RotatingFileHandler

import pytest

import core.log_manager as lm_module
from core.log_manager import LogManager
from utils.singleton import Singleton

_ANDROID_BRIDGE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'android', 'app', 'src', 'main', 'python', 'android_bridge.py',
)
_spec = importlib.util.spec_from_file_location('android_bridge_log_under_test', _ANDROID_BRIDGE)
android_bridge = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(android_bridge)


def _fresh_log_manager(monkeypatch, tmp_path):
    """在临时目录里构造一个干净的 LogManager，返回 (manager, logger, 原 handlers)。"""
    logger = logging.getLogger('IPTVScanner')
    saved_handlers = list(logger.handlers)
    for handler in saved_handlers:
        logger.removeHandler(handler)

    Singleton._instances.pop(LogManager, None)
    monkeypatch.setattr(lm_module, 'get_log_dir', lambda: str(tmp_path))
    monkeypatch.setattr(lm_module, 'get_cache_dir', lambda: str(tmp_path))

    manager = LogManager(level=logging.INFO)
    return manager, logger, saved_handlers


def _restore_logger(logger, saved_handlers):
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    for handler in saved_handlers:
        logger.addHandler(handler)
    Singleton._instances.pop(LogManager, None)


def test_set_level_keeps_file_handler_at_debug(monkeypatch, tmp_path):
    manager, logger, saved_handlers = _fresh_log_manager(monkeypatch, tmp_path)
    try:
        file_handlers = [h for h in logger.handlers if isinstance(h, RotatingFileHandler)]
        assert file_handlers, 'LogManager 应创建文件 handler'

        manager.set_level(logging.ERROR)

        # 显示级别生效，但 logger 与文件 handler 仍放行 DEBUG
        assert manager.get_display_level() == logging.ERROR
        assert logger.level == logging.DEBUG
        assert all(h.level == logging.DEBUG for h in file_handlers)
    finally:
        _restore_logger(logger, saved_handlers)


def test_debug_still_lands_in_file_after_switching_to_error(monkeypatch, tmp_path):
    manager, logger, saved_handlers = _fresh_log_manager(monkeypatch, tmp_path)
    try:
        manager.set_level(logging.ERROR)
        logger.debug('debug-should-stay-in-file')
        for handler in logger.handlers:
            handler.flush()

        with open(manager.log_file, encoding='utf-8') as f:
            content = f.read()
        assert 'debug-should-stay-in-file' in content
    finally:
        _restore_logger(logger, saved_handlers)


def test_console_handler_follows_display_level(monkeypatch, tmp_path):
    """「日志等级」必须接到真实 handler：控制台跟随显示级别，文件仍 DEBUG。"""
    import sys
    if sys.stderr is None:
        pytest.skip('当前进程没有 stderr，LogManager 不会挂控制台 handler')

    manager, logger, saved_handlers = _fresh_log_manager(monkeypatch, tmp_path)
    try:
        console_handlers = [
            h for h in logger.handlers
            if isinstance(h, logging.StreamHandler)
            and not isinstance(h, RotatingFileHandler)
        ]
        assert console_handlers, 'LogManager 应挂一个受日志等级控制的控制台 handler'

        manager.set_level(logging.ERROR)

        assert all(h.level == logging.ERROR for h in console_handlers)
        file_handlers = [h for h in logger.handlers if isinstance(h, RotatingFileHandler)]
        assert all(h.level == logging.DEBUG for h in file_handlers)
    finally:
        _restore_logger(logger, saved_handlers)


def test_android_bridge_log_level_only_touches_console(tmp_path):
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_level = root.level
    for handler in saved_handlers:
        root.removeHandler(handler)

    file_handler = RotatingFileHandler(os.path.join(tmp_path, 'app.log'), encoding='utf-8')
    file_handler.setLevel(logging.DEBUG)
    console_handler = logging.StreamHandler()
    root.addHandler(file_handler)
    root.addHandler(console_handler)

    try:
        android_bridge.set_log_level('error')

        assert root.level == logging.DEBUG
        assert file_handler.level == logging.DEBUG
        assert console_handler.level == logging.ERROR

        # debug 记录仍应落到文件
        root.debug('android-debug-in-file')
        file_handler.flush()
        with open(os.path.join(tmp_path, 'app.log'), encoding='utf-8') as f:
            assert 'android-debug-in-file' in f.read()
    finally:
        root.removeHandler(file_handler)
        root.removeHandler(console_handler)
        file_handler.close()
        for handler in saved_handlers:
            root.addHandler(handler)
        root.setLevel(saved_level)
