"""订阅源/EPG 下载的条件请求支持（ETag / Last-Modified）。

把响应头里的 ETag / Last-Modified 与该 URL 的缓存内容一起落盘，
下次刷新带上 If-None-Match / If-Modified-Since：服务端回 304 时
直接复用本地缓存，不再重新下载几百兆的 XML，也不再重新解析。

落盘位置由调用方给出（通常是与缓存文件同名的 `<缓存文件>.http.json`），
内容形如 {"etag": "...", "last_modified": "..."}，缺失字段为空串。
"""

import json
import os
import tempfile

META_SUFFIX = '.http.json'


def _debug(message: str) -> None:
    """延迟取日志器：utils 被 core/server 两侧导入，避免模块级导入环"""
    try:
        from core.log_manager import global_logger
        global_logger.debug(message)
    except Exception:
        pass


def meta_path(cache_path: str) -> str:
    """与缓存文件配套的校验信息文件路径"""
    return f"{cache_path}{META_SUFFIX}"


def read_meta(path: str) -> dict:
    """读取校验信息；文件缺失或损坏时返回空字典（视为没有缓存指纹）

    除 etag / last_modified 之外，调用方写入的附加字段（如 M3U 文件头的
    EPG 地址）也一并返回，304 时不必重新解析内容就能拿到它们。
    """
    if not path:
        return {}
    try:
        if not os.path.exists(path):
            return {}
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        meta = dict(data)
        meta['etag'] = str(data.get('etag', '') or '')
        meta['last_modified'] = str(data.get('last_modified', '') or '')
        return meta
    except Exception as e:
        _debug(f"读取下载校验信息失败({path}): {e}")
        return {}


def write_meta(path: str, response, extra: dict | None = None) -> dict:
    """从响应头提取校验信息并原子落盘；响应没有校验头时删除旧文件。

    Args:
        path: 校验信息文件路径
        response: 下载得到的响应对象（读取 ETag / Last-Modified）
        extra: 附带保存的附加信息（例如 M3U 文件头里的 EPG 地址）

    Returns:
        写入后的校验信息字典（无校验头时为空字典）
    """
    headers = getattr(response, 'headers', None) or {}
    meta = {
        'etag': str(headers.get('ETag', '') or ''),
        'last_modified': str(headers.get('Last-Modified', '') or ''),
    }
    for key, value in (extra or {}).items():
        if value:
            meta[key] = value
    try:
        if not meta['etag'] and not meta['last_modified']:
            # 服务端不提供校验头：清掉旧文件，避免用失效指纹一直换回 304
            if path and os.path.exists(path):
                os.remove(path)
            return {}
        if not path:
            return meta
        directory = os.path.dirname(path) or '.'
        os.makedirs(directory, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=directory, suffix='.tmp', prefix='http_meta.')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(meta, f, ensure_ascii=False)
            os.replace(tmp_path, path)
        except Exception:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise
    except Exception as e:
        _debug(f"保存下载校验信息失败({path}): {e}")
    return meta


def conditional_headers(meta: dict) -> dict:
    """按校验信息生成条件请求头；没有可用指纹时返回空字典"""
    if not meta:
        return {}
    headers = {}
    etag = meta.get('etag', '')
    last_modified = meta.get('last_modified', '')
    if etag:
        headers['If-None-Match'] = etag
    if last_modified:
        headers['If-Modified-Since'] = last_modified
    return headers


def is_not_modified(response) -> bool:
    """响应是否为 304 Not Modified"""
    return int(getattr(response, 'status_code', 0) or 0) == 304
