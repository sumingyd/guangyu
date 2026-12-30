import logging
import os
import sys
import tempfile
from logging.handlers import RotatingFileHandler
from utils.singleton import Singleton
from utils.app_paths import get_log_dir, get_cache_dir


class LogManager(Singleton):

    # 文件落盘级别固定为 DEBUG：用户切换“日志等级”只影响应用内查看/控制台
    # 的显示过滤，绝不能把 debug 从文件里裁掉——出问题要能回溯完整现场。
    FILE_LEVEL = logging.DEBUG

    def __init__(self, log_file: str = 'app.log', max_bytes: int = 5*1024*1024,
                 backup_count: int = 5, level: int = logging.INFO):
        if self._initialized:
            return

        self.primary_log_file = os.path.join(get_log_dir(), log_file)
        self.log_file = self.primary_log_file
        # level 仅表示“界面/控制台显示级别”，与文件落盘级别解耦
        self.level = level
        self.file_level = self.FILE_LEVEL
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self.init_errors: list[str] = []
        self._setup_logger()
        self._initialized = True

    def _candidate_log_paths(self, log_file: str) -> list[str]:
        """按优先级返回可尝试的日志路径：用户目录 -> 用户缓存目录 -> 系统临时目录。"""
        candidates = []
        for directory in (get_log_dir(), get_cache_dir(),
                          os.path.join(tempfile.gettempdir(), 'GuangYu', 'logs')):
            path = os.path.join(directory, log_file)
            if os.path.abspath(path) not in {os.path.abspath(p) for p in candidates}:
                candidates.append(path)
        return candidates

    def _setup_logger(self):
        self.logger = logging.getLogger('IPTVScanner')
        # logger 必须放行全部等级，否则 DEBUG 记录在到达文件 handler 前就被丢弃。
        # 显示级过滤交给 set_level() 对非文件 handler 处理。
        self.logger.setLevel(self.file_level)

        if self.logger.handlers:
            # 已有处理器（例如模块被重复导入）时沿用既有日志文件
            return

        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        failures = []
        for path in self._candidate_log_paths(os.path.basename(self.primary_log_file)):
            try:
                log_dir = os.path.dirname(path)
                if log_dir:
                    os.makedirs(log_dir, exist_ok=True)
                # 追加模式 + 轮转备份：崩溃后重启不会清掉上一次的现场
                file_handler = RotatingFileHandler(
                    path,
                    maxBytes=self.max_bytes,
                    backupCount=self.backup_count,
                    encoding='utf-8',
                    mode='a'
                )
                # 文件日志始终全量：不受界面显示级别影响
                file_handler.setLevel(self.file_level)
                file_handler.setFormatter(formatter)
                self.logger.addHandler(file_handler)
                self.log_file = path
                # 显示级 handler 只挂控制台：设置里的「日志等级」改的就是它
                self._attach_console_handler(formatter)
                if failures:
                    reason = '; '.join(failures)
                    self.init_errors.append(reason)
                    self.logger.warning(
                        f"日志初始化降级: 原路径不可用({self.primary_log_file})，"
                        f"已改用 {path}；原因: {reason}")
                return
            except Exception as e:
                failures.append(f"{path}: {type(e).__name__}: {e}")

        # 所有候选目录都失败：至少把原因写到临时文件与标准错误，绝不静默
        reason = '; '.join(failures) or '未知原因'
        self.init_errors.append(reason)
        self.logger.addHandler(logging.NullHandler())
        self._report_total_failure(reason)

    def _attach_console_handler(self, formatter):
        """挂一个受「日志等级」控制的控制台 handler。

        打包后的窗口进程没有 stderr，此时不挂：等级设置就只对从命令行启动的
        进程可见。文件 handler 不经过这里，始终按 DEBUG 落盘。
        """
        stream = sys.stderr if sys.stderr is not None else getattr(sys, '__stderr__', None)
        if stream is None:
            return
        for handler in self.logger.handlers:
            if isinstance(handler, RotatingFileHandler):
                continue
            if isinstance(handler, logging.StreamHandler):
                # 已有控制台 handler（重复初始化）时只同步级别
                handler.setLevel(self.level)
                return
        console_handler = logging.StreamHandler(stream)
        console_handler.setLevel(self.level)
        console_handler.setFormatter(formatter)
        self.logger.addHandler(console_handler)

    def _report_total_failure(self, reason: str):
        message = f"日志初始化完全失败，无法写入任何日志文件: {reason}"
        try:
            fallback = os.path.join(tempfile.gettempdir(), 'GuangYu_log_init_error.txt')
            with open(fallback, 'a', encoding='utf-8') as f:
                f.write(f"{message}\n")
        except OSError:
            pass
        stream = sys.stderr if sys.stderr is not None else getattr(sys, '__stderr__', None)
        if stream is not None:
            try:
                stream.write(message + '\n')
            except Exception:
                pass

    def rebind_log_file(self) -> str:
        """数据根目录切换后把文件日志改指到新的 logs 目录，返回切换后的日志路径。

        授权后从私有目录切到共享目录时，日志也要跟着走，否则用户在
        /sdcard/GuangYu/logs 里找不到 app.log，现场只剩私有目录那一份。
        旧 handler 可能挂在 LogManager 自己的 logger 上，也可能已被
        android_bridge.init_context 移到 root logger，两处都要清理。
        切换失败时保留原路径，不影响应用继续运行。
        """
        target = os.path.join(
            get_log_dir(), os.path.basename(self.primary_log_file or 'app.log'))
        if os.path.abspath(target) == os.path.abspath(self.log_file):
            return self.log_file
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            handler = RotatingFileHandler(
                target,
                maxBytes=self.max_bytes,
                backupCount=self.backup_count,
                encoding='utf-8',
                mode='a'
            )
        except Exception as e:
            self.init_errors.append(f'切换日志文件失败({target}): {e}')
            return self.log_file
        handler.setLevel(self.file_level)
        handler.setFormatter(logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        ))
        attached = False
        for target_logger in (self.logger, logging.getLogger()):
            stale = [h for h in target_logger.handlers if isinstance(h, RotatingFileHandler)]
            for old in stale:
                target_logger.removeHandler(old)
                try:
                    old.close()
                except Exception:
                    pass
            if stale and not attached:
                target_logger.addHandler(handler)
                attached = True
        if not attached:
            logging.getLogger().addHandler(handler)
        self.primary_log_file = target
        self.log_file = target
        return target

    def debug(self, message: str):
        self.logger.debug(message)

    def info(self, message: str):
        self.logger.info(message)

    def warning(self, message: str):
        self.logger.warning(message)

    def error(self, message: str, exc_info: bool = False):
        if exc_info:
            self.logger.error(message, exc_info=True)
        else:
            self.logger.error(message)

    def critical(self, message: str):
        self.logger.critical(message)

    def set_level(self, level: int):
        """切换界面/控制台显示级别；文件日志始终保持全量 DEBUG。"""
        self.level = level
        # 文件 handler 不跟随显示级别变化，logger 也必须继续放行 DEBUG
        self.logger.setLevel(self.file_level)
        for handler in self.logger.handlers:
            if isinstance(handler, RotatingFileHandler):
                handler.setLevel(self.file_level)
            else:
                handler.setLevel(level)

    def set_display_level(self, level: int):
        """语义化别名：只影响应用内查看时的显示过滤。"""
        self.set_level(level)

    def get_display_level(self) -> int:
        return self.level

    def get_file_level(self) -> int:
        return self.file_level

    def get_logger(self) -> logging.Logger:
        return self.logger


global_logger = LogManager()


def get_logger(name: str = 'IPTVScanner') -> logging.Logger:
    return logging.getLogger(name)
