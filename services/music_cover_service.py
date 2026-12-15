"""本地音乐封面服务 — 固定优先级链 + 磁盘缓存 + 后台解码队列。

优先级链（固定顺序，先命中先用）：

1. 音频文件内嵌封面（ID3 APIC / FLAC PICTURE / MP4 covr /
   Vorbis METADATA_BLOCK_PICTURE / ASF WM/Picture / APE Cover Art）；
2. 音频文件同目录的封面图片文件；
3. 同目录下的 scan / scans / images / covers / artwork 子目录里的封面图片文件。

封面文件名按正词（front / cover / jacket / albumart）匹配，负词
（back / inlay / inside）一律排除；正词都不匹配时按通用词
（folder / album / artwork / art）兜底，仍然不含负词的图片才算候选。
同一目录只搜索一次，结果（含"没有封面"的否定结果）缓存在内存里，
所以同一专辑的所有曲目拿到的是同一张封面。

缓存键 = 路径哈希 + 尺寸档：``<md5(规范化路径)[:16]>_<尺寸档>.jpg``，
落在 ``<缓存目录>/music_covers`` 下。

渲染路径的约定：列表只允许调用 :meth:`MusicCoverService.get_cached`
（只做一次 ``os.path.isfile``，不读音频、不搜索目录、不解码原图），
缺失的封面通过 :meth:`MusicCoverService.request` 排进后台队列，
解码完成后用 ``cover_ready`` 信号通知界面回填。
"""

import hashlib
import io
import os
import threading
from collections import OrderedDict
from typing import Optional

from PySide6.QtCore import QObject, Signal

from core.log_manager import global_logger as logger

# 尺寸档：请求尺寸会落到最近的档位，保证缓存文件数量可控
COVER_SIZE_THUMB = 96
COVER_SIZE_SMALL = 160
COVER_SIZE_MEDIUM = 300
COVER_SIZE_LARGE = 600
SIZE_BUCKETS = (COVER_SIZE_THUMB, COVER_SIZE_SMALL, COVER_SIZE_MEDIUM, COVER_SIZE_LARGE)

# 文件名正词（按顺序优先）与负词
COVER_PREFERRED_WORDS = ('front', 'cover', 'jacket', 'albumart')
COVER_FALLBACK_WORDS = ('folder', 'album', 'artwork', 'art')
COVER_NEGATIVE_WORDS = ('back', 'inlay', 'inside')

# 同目录下额外查找封面的子目录
COVER_SUBDIRS = ('scan', 'scans', 'images', 'covers', 'artwork')

IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif')

CACHE_DIR_NAME = 'music_covers'
JPEG_QUALITY = 88
_RAW_CACHE_MAX = 24


def get_cover_cache_dir() -> str:
    """封面缓存目录（可被应用缓存目录的降级逻辑统一接管）。"""
    from utils.app_paths import get_cache_dir
    return os.path.join(get_cache_dir(), CACHE_DIR_NAME)


def normalize_size(size) -> int:
    """把任意请求尺寸归一到最近的标准尺寸档。"""
    try:
        value = int(size)
    except (TypeError, ValueError):
        return COVER_SIZE_THUMB
    return min(SIZE_BUCKETS, key=lambda bucket: abs(bucket - value))


def cover_cache_key(path: str) -> str:
    """路径哈希：只与规范化后的绝对路径有关，同一文件永远得到同一个键。"""
    normalized = os.path.normcase(os.path.abspath(os.path.expanduser(str(path))))
    return hashlib.md5(normalized.encode('utf-8', 'surrogatepass')).hexdigest()[:16]


def cover_cache_path(path: str, size=COVER_SIZE_THUMB, cache_dir: Optional[str] = None) -> str:
    """缓存文件路径 = 路径哈希 + 尺寸档。"""
    base = cache_dir or get_cover_cache_dir()
    return os.path.join(base, f"{cover_cache_key(path)}_{normalize_size(size)}.jpg")


def _ext_rank(ext: str) -> int:
    order = ('.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif')
    try:
        return order.index(ext)
    except ValueError:
        return len(order)


def cover_candidate_rank(name: str):
    """给候选封面文件名打分；不可用返回 None。

    返回元组越小优先级越高：(词表层级, 词序号, 扩展名顺序, 名字长度, 名字)。
    """
    stem, ext = os.path.splitext(name)
    stem_l = stem.lower()
    ext_l = ext.lower()
    if ext_l not in IMAGE_EXTENSIONS:
        return None
    if any(word in stem_l for word in COVER_NEGATIVE_WORDS):
        return None
    for index, word in enumerate(COVER_PREFERRED_WORDS):
        if word in stem_l:
            return (0, index, _ext_rank(ext_l), len(stem_l), stem_l)
    for index, word in enumerate(COVER_FALLBACK_WORDS):
        if word in stem_l:
            return (1, index, _ext_rank(ext_l), len(stem_l), stem_l)
    return None


def find_cover_in_dir(directory: str) -> Optional[str]:
    """在单个目录里挑一张封面图（不递归）。"""
    try:
        entries = list(os.scandir(directory))
    except OSError:
        return None
    best_rank = None
    best_path = None
    for entry in entries:
        try:
            if not entry.is_file(follow_symlinks=False):
                continue
        except OSError:
            continue
        rank = cover_candidate_rank(entry.name)
        if rank is None:
            continue
        if best_rank is None or rank < best_rank:
            best_rank = rank
            best_path = entry.path
    return best_path


def find_folder_cover(directory: str) -> Optional[str]:
    """同目录优先，其次按固定顺序查 scan/scans/images/covers/artwork 子目录。"""
    if not directory:
        return None
    cover = find_cover_in_dir(directory)
    if cover:
        return cover
    for sub in COVER_SUBDIRS:
        sub_dir = os.path.join(directory, sub)
        if not os.path.isdir(sub_dir):
            continue
        cover = find_cover_in_dir(sub_dir)
        if cover:
            return cover
    return None


def _picture_payload(picture) -> Optional[bytes]:
    data = getattr(picture, 'data', None)
    if data:
        return bytes(data)
    try:
        raw = bytes(picture)
    except Exception:
        return None
    return raw or None


def read_embedded_cover(track_path: str) -> Optional[bytes]:
    """读取音频文件内嵌封面原始字节；读不到返回 None。"""
    if not track_path:
        return None
    try:
        import mutagen
        audio = mutagen.File(track_path)
    except Exception as e:
        logger.debug(f"读取内嵌封面失败: {track_path} ({e})")
        return None
    if audio is None:
        return None

    tags = getattr(audio, 'tags', None)

    # ID3（mp3 / wav / aiff / ape 等）：APIC 帧
    getall = getattr(tags, 'getall', None)
    if getall is not None:
        try:
            for frame in getall('APIC'):
                data = getattr(frame, 'data', None)
                if data:
                    return bytes(data)
        except Exception as e:
            logger.debug(f"解析 APIC 封面失败: {e}")

    # FLAC / Ogg：PICTURE 块
    for picture in getattr(audio, 'pictures', None) or ():
        payload = _picture_payload(picture)
        if payload:
            return payload

    if tags is not None:
        # MP4 / M4A：covr
        try:
            covr = tags.get('covr')
        except Exception:
            covr = None
        if covr:
            first = covr if isinstance(covr, (bytes, bytearray)) else list(covr)[0]
            payload = _picture_payload(first) if not isinstance(first, (bytes, bytearray)) else bytes(first)
            if payload:
                return payload

        # Vorbis：base64 编码的 FLAC PICTURE 块
        for key in ('metadata_block_picture', 'METADATA_BLOCK_PICTURE'):
            try:
                blocks = tags.get(key)
            except Exception:
                blocks = None
            if not blocks:
                continue
            if isinstance(blocks, (str, bytes)):
                blocks = [blocks]
            for block in blocks:
                try:
                    import base64
                    from mutagen.flac import Picture
                    raw = block.encode('ascii') if isinstance(block, str) else block
                    payload = _picture_payload(Picture(base64.b64decode(raw)))
                    if payload:
                        return payload
                except Exception as e:
                    logger.debug(f"解析 METADATA_BLOCK_PICTURE 失败: {e}")

        # WMA / ASF：WM/Picture
        for key in ('WM/Picture', 'WM/Picture\x00'):
            try:
                pictures = tags.get(key)
            except Exception:
                pictures = None
            if not pictures:
                continue
            for picture in pictures if isinstance(pictures, (list, tuple)) else [pictures]:
                payload = _picture_payload(picture)
                if payload:
                    return payload

        # APE：Cover Art (Front) 值是 "文件名\0图片数据"
        try:
            for key, value in list(tags.items()):
                if str(key).lower().startswith('cover art'):
                    raw = bytes(value)
                    nul = raw.find(b'\x00')
                    payload = raw[nul + 1:] if 0 <= nul < 64 else raw
                    if payload:
                        return payload
        except Exception:
            pass

    return None


def _resize_to_jpeg(raw: bytes, size: int, dest: str) -> bool:
    """后台线程里把原图缩到尺寸档并写 JPEG；Pillow 缺失时返回 False。"""
    try:
        from PIL import Image
    except ImportError:  # 缺 Pillow 时宁可不做封面，也不在渲染线程解码
        logger.debug("缺少 Pillow，跳过封面缩放")
        return False
    with Image.open(io.BytesIO(raw)) as image:
        image = image.convert('RGB')
        image.thumbnail((size, size), Image.LANCZOS)
        image.save(dest, 'JPEG', quality=JPEG_QUALITY, optimize=True)
    return True


class MusicCoverService(QObject):
    """封面解析/缓存服务：渲染线程只读缓存，解码全部在后台线程。"""

    # track_path, 尺寸档, 缓存文件路径（'' 表示确实没有封面）
    cover_ready = Signal(str, int, str)

    def __init__(self, parent=None, cache_dir: Optional[str] = None):
        super().__init__(parent)
        self._cache_dir = cache_dir or get_cover_cache_dir()
        self._cond = threading.Condition()
        self._queue = []
        self._queued = set()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        # 目录 -> 封面文件路径（None 为否定结果），实现"同专辑只搜一次"
        self._dir_cache: dict = {}
        self._dir_lock = threading.Lock()
        # 原图字节的小 LRU：同一首曲子请求多个尺寸档时不重复读标签
        self._raw_cache: "OrderedDict[str, bytes]" = OrderedDict()

    # ---------- 渲染路径（只读缓存） ----------
    def cache_dir(self) -> str:
        return self._cache_dir

    def get_cached(self, track_path: str, size=COVER_SIZE_THUMB) -> Optional[str]:
        """只检查缓存文件是否存在。渲染/滚动路径只能用这个方法。"""
        if not track_path:
            return None
        path = cover_cache_path(track_path, size, self._cache_dir)
        try:
            return path if os.path.isfile(path) else None
        except OSError:
            return None

    def request(self, track_path: str, size=COVER_SIZE_THUMB) -> bool:
        """把缺失的封面排进后台队列；返回是否真的入队。"""
        if not track_path:
            return False
        bucket = normalize_size(size)
        if self.get_cached(track_path, bucket):
            return False
        key = (cover_cache_key(track_path), bucket)
        with self._cond:
            if key in self._queued or self._stop.is_set():
                return False
            self._queued.add(key)
            self._queue.append((track_path, bucket))
            self._ensure_worker_locked()
            self._cond.notify()
        return True

    def pending_count(self) -> int:
        with self._cond:
            return len(self._queue)

    # ---------- 后台线程 ----------
    def _ensure_worker_locked(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._worker_loop, daemon=True, name="music-cover-worker")
        self._thread.start()

    def _worker_loop(self):
        while True:
            with self._cond:
                while not self._queue and not self._stop.is_set():
                    self._cond.wait(0.5)
                if self._stop.is_set():
                    return
                track_path, size = self._queue.pop(0)
            cache_path = ''
            try:
                cache_path = self._build_cover(track_path, size) or ''
            except Exception as e:
                logger.debug(f"生成封面失败: {track_path} ({e})")
            finally:
                with self._cond:
                    self._queued.discard((cover_cache_key(track_path), size))
            try:
                self.cover_ready.emit(track_path, size, cache_path)
            except RuntimeError:
                # 主窗口/对话框已销毁
                return

    def _build_cover(self, track_path: str, size: int) -> Optional[str]:
        dest = cover_cache_path(track_path, size, self._cache_dir)
        if os.path.isfile(dest):
            return dest
        raw = self._load_cover_bytes(track_path)
        if not raw:
            return None
        try:
            os.makedirs(self._cache_dir, exist_ok=True)
        except OSError as e:
            logger.debug(f"创建封面缓存目录失败: {e}")
            return None
        tmp = f"{dest}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            if not _resize_to_jpeg(raw, normalize_size(size), tmp):
                return None
            os.replace(tmp, dest)
            return dest
        except Exception as e:
            logger.debug(f"写入封面缓存失败: {track_path} ({e})")
            try:
                os.remove(tmp)
            except OSError:
                pass
            return None

    def _load_cover_bytes(self, track_path: str) -> Optional[bytes]:
        cached = self._raw_cache.get(track_path)
        if cached is not None:
            self._raw_cache.move_to_end(track_path)
            return cached
        raw = read_embedded_cover(track_path)
        if not raw:
            source = self._folder_cover(track_path)
            if source:
                try:
                    with open(source, 'rb') as handle:
                        raw = handle.read()
                except OSError as e:
                    logger.debug(f"读取目录封面失败: {source} ({e})")
                    raw = None
        if raw:
            self._raw_cache[track_path] = raw
            while len(self._raw_cache) > _RAW_CACHE_MAX:
                self._raw_cache.popitem(last=False)
        return raw

    def _folder_cover(self, track_path: str) -> Optional[str]:
        """同目录封面：整个进程内每个目录只搜索一次。"""
        directory = os.path.dirname(os.path.abspath(track_path))
        key = os.path.normcase(directory)
        with self._dir_lock:
            if key in self._dir_cache:
                return self._dir_cache[key]
        source = find_folder_cover(directory)
        with self._dir_lock:
            self._dir_cache[key] = source
        return source

    # ---------- 非渲染路径 / 测试 ----------
    def resolve_now(self, track_path: str, size=COVER_SIZE_THUMB) -> Optional[str]:
        """同步解析并落缓存。只允许在非渲染路径（播放页、扫描、测试）调用。"""
        if not track_path:
            return None
        try:
            return self._build_cover(track_path, normalize_size(size))
        except Exception as e:
            logger.debug(f"同步解析封面失败: {track_path} ({e})")
            return None

    def shutdown(self):
        with self._cond:
            self._stop.set()
            self._queue.clear()
            self._queued.clear()
            self._cond.notify_all()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2)
        self._thread = None
