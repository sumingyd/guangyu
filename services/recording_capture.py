"""录制采集线程：HTTP 直录优先，ffmpeg 兜底，断流重连追加同一文件。

设计要点：
- ``http(s)://`` 源（含 ``http://代理/rtp/...?fcc=...`` 这种 FCC 代理形态）
  用流式 GET 分块把响应体原样写入 ``.ts``，不解码、不转码；
- HLS/DASH/RTSP/UDP/RTP 等无法直录的源交给 ``ffmpeg -c copy -f mpegts``；
- 断流后继续追加到同一个文件，重连次数与间隔有上限，超过即判失败；
- 一个字节都没写成功时不保留 0 字节文件，并把可读原因交给调用方。
"""

import collections
import os
import subprocess
import threading
import time
from typing import Optional

from core.log_manager import global_logger as logger
from services.stream_protocols import classify_stream_url, scheme_of

HTTP_CHUNK_SIZE = 64 * 1024
MAX_RECONNECT = 5
RECONNECT_INTERVAL_SEC = 3.0
HTTP_READ_TIMEOUT_SEC = 25.0
FFMPEG_STOP_TIMEOUT_SEC = 3.0


class RecordingSession:
    """一次录制的采集线程；一个任务对应一个实例，停止后不再复用。"""

    def __init__(self, url: str, file_path: str, ffmpeg_path: Optional[str] = None,
                 max_reconnect: int = MAX_RECONNECT,
                 reconnect_interval_sec: float = RECONNECT_INTERVAL_SEC):
        self.url = str(url or '')
        self.file_path = str(file_path or '')
        self.ffmpeg_path = ffmpeg_path
        self.max_reconnect = max(0, int(max_reconnect))
        self.reconnect_interval_sec = max(0.2, float(reconnect_interval_sec))
        self.bytes_written = 0
        self.reconnects = 0
        self.error = ''
        self._stop_event = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name='recording-capture', daemon=True)
        self._proc: Optional[subprocess.Popen] = None
        self._response = None
        self._started_at = 0.0

    # ---------- 生命周期 ----------
    def start(self) -> bool:
        if not self.url or not self.file_path:
            self.error = '缺少录制地址或输出路径'
            return False
        try:
            os.makedirs(os.path.dirname(self.file_path), exist_ok=True)
        except OSError as e:
            self.error = f'无法创建录制目录: {e}'
            return False
        self._started_at = time.time()
        self._thread.start()
        return True

    def stop(self):
        self._stop_event.set()
        self._close_response()
        self._terminate_proc()

    def join(self, timeout: Optional[float] = None):
        if self._thread.is_alive():
            self._thread.join(timeout)

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    @property
    def elapsed_seconds(self) -> float:
        if not self._started_at:
            return 0.0
        end = time.time() if self.is_alive() else self._last_alive_at
        return max(0.0, end - self._started_at)

    _last_alive_at = 0.0

    # ---------- 主循环 ----------
    def _use_direct_http(self) -> bool:
        return classify_stream_url(self.url) == 'http'

    def _run(self):
        mode = 'http' if self._use_direct_http() else 'ffmpeg'
        logger.info(f"录制开始（{'HTTP 直录' if mode == 'http' else 'ffmpeg 兜底'}）: {self.url}")
        attempts = 0
        last_error = ''
        while not self._stop_event.is_set():
            before = self.bytes_written
            try:
                if mode == 'http':
                    self._stream_http()
                else:
                    self._stream_ffmpeg()
                last_error = last_error or '源已结束连接'
            except Exception as e:
                last_error = self._human_error(e)
                logger.warning(f"录制中断（第 {attempts + 1} 次）: {last_error}")
            self._last_alive_at = time.time()
            if self._stop_event.is_set():
                break
            # 每次都按断流处理：直播源正常情况下不会主动结束
            attempts += 1
            self.reconnects = attempts
            if attempts > self.max_reconnect:
                self.error = last_error or '断流后重连次数已达上限'
                logger.error(f"录制失败：{self.error}")
                break
            if self.bytes_written > before:
                logger.info(f"录制断流，{self.reconnect_interval_sec:.0f}s 后继续追加同一文件 "
                            f"({attempts}/{self.max_reconnect})")
            self._stop_event.wait(self.reconnect_interval_sec)
        self._last_alive_at = time.time()
        if self.bytes_written <= 0:
            self.error = self.error or last_error or '没有收到任何数据'
            self._discard_empty_file()
            logger.error(f"录制没有写入任何数据，已删除空文件: {self.file_path}")
        else:
            logger.info(f"录制结束：写入 {self.bytes_written} 字节，重连 {self.reconnects} 次")

    # ---------- HTTP 直录 ----------
    def _stream_http(self):
        from utils import http_session
        response = http_session.get(
            self.url, retry=False, stream=True, timeout=HTTP_READ_TIMEOUT_SEC)
        # 停止时要从另一个线程 close() 才能让阻塞的 iter_content 尽快退出
        self._response = response
        try:
            status = getattr(response, 'status_code', 200)
            if status >= 400:
                raise RuntimeError(f'源返回 HTTP {status}')
            content_type = str(response.headers.get('Content-Type', '')).lower()
            if 'text/html' in content_type:
                raise RuntimeError('源返回了网页内容，地址可能已失效')
            with open(self.file_path, 'ab') as fh:
                for chunk in response.iter_content(HTTP_CHUNK_SIZE):
                    if self._stop_event.is_set():
                        break
                    if not chunk:
                        continue
                    fh.write(chunk)
                    self.bytes_written += len(chunk)
                fh.flush()
        finally:
            self._response = None
            try:
                response.close()
            except Exception:
                pass

    # ---------- ffmpeg 兜底 ----------
    def _stream_ffmpeg(self):
        ffmpeg = self.ffmpeg_path
        if not ffmpeg:
            from utils.platform_utils import get_ffmpeg_path
            ffmpeg = get_ffmpeg_path()
        if not ffmpeg:
            raise RuntimeError('未找到 ffmpeg，无法录制该协议：请把 ffmpeg 放到 ffmpeg/ 目录或安装到系统 PATH')
        part_path = f"{self.file_path}.part-{os.getpid()}-{int(time.time() * 1000)}"
        cmd = [
            ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error',
            '-i', self.url, '-c', 'copy', '-f', 'mpegts', '-y', part_path,
        ]
        from utils.platform_utils import get_subprocess_creation_flags
        lines = collections.deque(maxlen=20)
        proc = subprocess.Popen(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            creationflags=get_subprocess_creation_flags(),
        )
        self._proc = proc

        def _drain_stderr():
            try:
                for raw in iter(proc.stderr.readline, b''):
                    text = raw.decode('utf-8', errors='ignore').strip()
                    if text:
                        lines.append(text)
            except Exception:
                pass

        reader = threading.Thread(target=_drain_stderr, daemon=True)
        reader.start()
        try:
            while proc.poll() is None:
                if self._stop_event.is_set():
                    self._terminate_proc()
                    break
                time.sleep(0.2)
            try:
                proc.wait(timeout=FFMPEG_STOP_TIMEOUT_SEC)
            except subprocess.TimeoutExpired:
                self._terminate_proc()
        finally:
            self._proc = None
            try:
                reader.join(timeout=1)
            except Exception:
                pass
            self._append_part(part_path)
            detail = '；'.join(list(lines)[-3:])
            if proc.returncode not in (0, None) and not self._stop_event.is_set() and detail:
                raise RuntimeError(detail)

    def _append_part(self, part_path: str):
        """把 ffmpeg 的临时产物追加进正式文件，保持「一次录制一个文件」。"""
        try:
            if not os.path.exists(part_path):
                return
            size = os.path.getsize(part_path)
            if size <= 0:
                os.remove(part_path)
                return
            with open(part_path, 'rb') as src, open(self.file_path, 'ab') as dst:
                while True:
                    block = src.read(HTTP_CHUNK_SIZE)
                    if not block:
                        break
                    dst.write(block)
            self.bytes_written += size
            os.remove(part_path)
        except OSError as e:
            logger.warning(f"合并 ffmpeg 录制分片失败: {e}")

    # ---------- 停止与清理 ----------
    def _close_response(self):
        response = self._response
        self._response = None
        if response is not None:
            try:
                response.close()
            except Exception:
                pass

    def _terminate_proc(self):
        proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=FFMPEG_STOP_TIMEOUT_SEC)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception:
                pass
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _discard_empty_file(self):
        try:
            if os.path.exists(self.file_path) and os.path.getsize(self.file_path) == 0:
                os.remove(self.file_path)
        except OSError as e:
            logger.debug(f"删除空录制文件失败: {e}")

    def _human_error(self, exc: Exception) -> str:
        text = str(exc).strip() or exc.__class__.__name__
        scheme = scheme_of(self.url)
        if scheme in ('udp', 'rtp'):
            return (
                '组播/单播流录制失败：Windows 上通常需要选择正确的网卡，'
                f'部分运营商也限制单播接入（{text}）'
            )
        return text
