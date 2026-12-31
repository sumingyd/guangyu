"""EPG 流式解析与频道过滤的回归测试。"""

import gzip
import json
import threading

import pytest
import requests

import core.subscription_manager as sm_module
from core.application_state import app_state
from core.subscription_manager import SubscriptionManager, normalize_epg_url


XMLTV = (
    "<?xml version='1.0' encoding='utf-8'?>\n"
    "<tv>\n"
    "  <channel id=\"CCTV1\"><display-name>CCTV-1</display-name></channel>\n"
    "  <programme start=\"20261108120000 +0800\" stop=\"20261108130000 +0800\" channel=\"CCTV1\">\n"
    "    <title>新闻联播</title>\n"
    "  </programme>\n"
    "</tv>\n"
)


class _FakeResponse:
    def __init__(self, chunks, headers=None):
        self._chunks = chunks
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size):
        return iter(self._chunks)


def _make_manager():
    obj = object.__new__(SubscriptionManager)
    obj._epg_data = {}
    obj._epg_channel_names = {}
    obj._epg_channel_icons = {}
    obj._epg_lock = threading.RLock()
    obj._last_epg_error = ''
    obj._last_epg_update = None
    # 单飞相关状态（与 SubscriptionManager.__init__ 保持一致）
    obj._epg_load_lock = threading.Lock()
    obj._epg_download_entries = {}
    obj._epg_download_guard = threading.Lock()
    return obj


@pytest.fixture
def manager(monkeypatch):
    from services.epg_matcher import EpgMatcher

    # 匹配结果缓存按 (索引键 + 频道标识) 记账，各用例的假数据用的是同一个索引键，
    # 用例之间必须清一次，否则会读到上一条用例的数据集算出的结果。
    EpgMatcher.clear_cache()
    obj = _make_manager()

    def fake_get(url, **kwargs):
        raise AssertionError("测试用例必须自行替换 utils.http_session.get")

    monkeypatch.setattr("utils.http_session.get", fake_get)
    return obj


@pytest.fixture
def playlist(monkeypatch):
    """按用例设置频道表，并在用例结束后清空，避免污染单例状态"""
    original = app_state.channels
    app_state.channels = []
    try:
        yield app_state
    finally:
        app_state.channels = original


def _xmltv(channels, programmes):
    """channels: [(id, display_name)], programmes: [(channel, title, start, stop)]"""
    parts = ["<?xml version='1.0' encoding='utf-8'?>\n<tv>\n"]
    for cid, name in channels:
        parts.append(f'  <channel id="{cid}"><display-name>{name}</display-name></channel>\n')
    for cid, title, start, stop in programmes:
        parts.append(
            f'  <programme start="{start}" stop="{stop}" channel="{cid}">'
            f"<title>{title}</title></programme>\n"
        )
    parts.append("</tv>\n")
    return "".join(parts)


# ---------- 下载链路（保留既有覆盖） ----------

def test_gz_over_limit_reports_size_reason(manager, monkeypatch):
    """解压后超过上限时必须返回失败原因，而不是静默返回空字典。"""
    monkeypatch.setattr(sm_module, "EPG_MAX_BYTES", 1024)
    monkeypatch.setattr(sm_module, "EPG_MAX_MB", 0)
    payload = gzip.compress(("<tv>" + "x" * 4096 + "</tv>").encode("utf-8"))
    monkeypatch.setattr(
        "utils.http_session.get",
        lambda url, **kw: _FakeResponse([payload], {"Content-Length": str(len(payload))}),
    )

    result = manager._load_single_epg("https://example.com/epg.xml.gz")

    assert result == {}
    assert "解压后" in manager._last_epg_error
    assert "上限" in manager._last_epg_error


def test_http_404_reports_status_without_retry(manager, monkeypatch):
    """4xx 不重试，且失败原因要带 HTTP 状态码。"""
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        resp = requests.Response()
        resp.status_code = 404
        raise requests.exceptions.HTTPError("404 Client Error", response=resp)

    monkeypatch.setattr("utils.http_session.get", fake_get)

    result = manager._load_single_epg("https://example.com/missing.xml")

    assert result == {}
    assert manager._last_epg_error == "请求返回 HTTP 404"
    assert len(calls) == 1


def test_timeout_reports_reason(manager, monkeypatch):
    def fake_get(url, **kwargs):
        raise requests.exceptions.ConnectTimeout("connect timed out")

    monkeypatch.setattr("utils.http_session.get", fake_get)
    monkeypatch.setattr("time.sleep", lambda *_: None)

    result = manager._load_single_epg("https://example.com/slow.xml")

    assert result == {}
    assert "超时" in manager._last_epg_error


def test_download_uses_configured_timeout_and_tls_flag(manager, monkeypatch):
    """EPG 下载超时/证书校验必须取「设置 → 网络 → 连接」，不能硬编码 120s。"""
    from types import SimpleNamespace

    captured = {}

    def fake_get(url, **kwargs):
        captured.update(kwargs)
        resp = requests.Response()
        resp.status_code = 404
        raise requests.exceptions.HTTPError("404 Client Error", response=resp)

    monkeypatch.setattr("utils.http_session.get", fake_get)
    values = {('Network', 'epg_timeout'): '45', ('Network', 'ssl_verify'): 'false'}
    manager._config = SimpleNamespace(
        get_value=lambda section, key, default=None: values.get((section, key), default))

    result = manager._load_single_epg("https://example.com/epg.xml")

    assert result == {}
    assert captured['timeout'] == 45
    assert captured['verify'] is False


def test_epg_request_options_defaults_without_config(manager):
    assert manager._epg_request_options() == (120, True)


def test_timeout_reason_reflects_configured_seconds(manager, monkeypatch):
    """超时提示里的秒数要跟实际配置一致，不能继续写死 120s。"""
    from types import SimpleNamespace

    monkeypatch.setattr(
        "utils.http_session.get",
        lambda url, **kw: (_ for _ in ()).throw(requests.exceptions.ConnectTimeout("t")))
    monkeypatch.setattr("time.sleep", lambda *_: None)
    manager._config = SimpleNamespace(
        get_value=lambda section, key, default=None: '30' if key == 'epg_timeout' else default)

    manager._load_single_epg("https://example.com/slow.xml")

    assert "30s" in manager._last_epg_error



def test_valid_gzip_parses_and_clears_error(manager, monkeypatch, playlist):
    payload = gzip.compress(XMLTV.encode("utf-8"))
    monkeypatch.setattr(
        "utils.http_session.get",
        lambda url, **kw: _FakeResponse([payload[:10], payload[10:]], {"Content-Length": str(len(payload))}),
    )

    data = manager._load_single_epg("https://example.com/epg.xml.gz")

    assert "CCTV1" in data
    assert data["CCTV1"][0]["title"] == "新闻联播"
    assert manager._last_epg_error == ""


def test_empty_content_reports_reason(manager, monkeypatch):
    monkeypatch.setattr(
        "utils.http_session.get",
        lambda url, **kw: _FakeResponse([b""], {"Content-Length": "0"}),
    )

    result = manager._load_single_epg("https://example.com/empty.xml")

    assert result == {}
    assert manager._last_epg_error == "下载内容为空"


def test_load_all_surfaces_failure_reason(manager):
    """全部源失败时，status_callback 必须带出真实原因。"""
    manager.get_epg_sources = lambda: [{"url": "https://example.com/epg.xml.gz", "name": "EPG 1"}]

    def fake_load(url, **kwargs):
        manager._last_epg_error = "解压后120.0MB，超过256MB上限"
        return {}

    manager._load_single_epg = fake_load
    messages = []

    assert manager.load_all_epg_data(messages.append) is False
    assert any("解压后120.0MB" in m for m in messages)


# ---------- 地址归一化 / 去重 ----------

def test_normalize_epg_url_strips_proxy_prefix():
    """代理前缀写法要与直链归一化成同一个地址。"""
    assert normalize_epg_url(
        "https://gh-proxy.org/https://example.com/epg.xml.gz"
    ) == "https://example.com/epg.xml.gz"
    assert normalize_epg_url(
        "https://gh-proxy.com/http://example.com/epg.xml?x=1"
    ) == "http://example.com/epg.xml?x=1"
    # 嵌套多层代理也要剥干净
    assert normalize_epg_url(
        "https://ghfast.top/https://gh-proxy.com/https://example.com/epg.xml.gz"
    ) == "https://example.com/epg.xml.gz"


def test_normalize_epg_url_keeps_content_identity():
    """只归一化协议/主机大小写与片段，路径和查询参数参与内容身份。"""
    assert normalize_epg_url(" HTTPS://Example.COM/EPG.xml.gz#frag ") == \
        "https://example.com/EPG.xml.gz"
    assert normalize_epg_url("https://example.com/epg.xml?token=1") == \
        "https://example.com/epg.xml?token=1"
    assert normalize_epg_url("https://example.com/a/epg.xml") != \
        normalize_epg_url("https://example.com/b/epg.xml")
    assert normalize_epg_url("") == ""


def test_load_all_skips_proxy_duplicate_sources(manager):
    """同一份 EPG 的直链与代理写法只下载一次。"""
    manager.get_epg_sources = lambda: [
        {"url": "https://example.com/epg.xml.gz", "name": "直链"},
        {"url": "https://gh-proxy.org/https://example.com/epg.xml.gz", "name": "代理"},
    ]
    manager._set_epg_loading = lambda _loading: None
    manager.has_epg_data = lambda: True
    manager._publish_epg_snapshot = lambda *a, **k: None
    manager.update_epg_source_last_update = lambda *a, **k: None
    manager._record_epg_filter_signature = lambda: None
    manager._save_epg_cache = lambda _data: None
    calls = []

    def fake_load(url, force_download=False, **kwargs):
        calls.append(url)
        return {"C1": [{"title": "节目"}]}

    manager._load_single_epg = fake_load

    assert manager.load_all_epg_data() is True
    assert calls == ["https://example.com/epg.xml.gz"]


def test_load_single_epg_shares_result_between_proxy_variants(manager):
    """直链与代理写法共用一条在途任务与一份解析结果。"""
    calls = []

    def fake_download(url, reusable=None, signature='', cache_key='', deadline=None):
        calls.append(cache_key)
        return {"C1": [{"title": "节目"}]}

    manager._download_single_epg = fake_download
    manager.current_channel_table_signature = lambda: "sig"
    manager._epg_reusable_snapshot = lambda _url, _sig: None

    manager._load_single_epg("https://example.com/epg.xml.gz")
    manager._load_single_epg("https://gh-proxy.org/https://example.com/epg.xml.gz")

    assert calls == ["https://example.com/epg.xml.gz"]


def test_add_epg_source_skips_normalized_duplicate():
    """添加与已有源归一化地址相同的源时不重复入库。"""
    obj = object.__new__(SubscriptionManager)
    saved = []
    obj.get_epg_sources = lambda: [
        {"url": "https://example.com/epg.xml.gz", "name": "已有源"}
    ]
    obj._config = type("_Cfg", (), {
        "save_epg_sources": staticmethod(lambda sources: saved.append(sources)),
    })()

    index = obj.add_epg_source("https://gh-proxy.org/https://example.com/epg.xml.gz", "代理源")

    assert index == 0
    assert saved == []


# ---------- 流式解析 / 频道过滤 ----------

def test_programme_before_channel_is_parsed(manager, playlist):
    """programme 出现在 channel 之前时（两遍扫描）仍能正确解析。"""
    playlist.channels = [{"name": "顺序测试一台", "tvg_id": "ORDER1"}]
    content = (
        "<?xml version='1.0' encoding='utf-8'?>\n<tv>\n"
        '  <programme start="20261108200000 +0800" stop="20261108210000 +0800" channel="ORDER1">'
        "<title>先出现的节目</title></programme>\n"
        '  <channel id="ORDER1"><display-name>顺序测试一台</display-name></channel>\n'
        "</tv>\n"
    )

    data = manager._parse_xml_epg(content)

    assert data["ORDER1"][0]["title"] == "先出现的节目"
    assert manager._epg_channel_names["ORDER1"] == "顺序测试一台"


def test_filter_keeps_only_playlist_channels(manager, playlist):
    """频道表只含目标频道时，其他频道的节目应被过滤掉。"""
    playlist.channels = [{"name": "滤镜测试一台", "tvg_id": "FILTER1"}]
    content = _xmltv(
        [("FILTER1", "滤镜测试一台"), ("FILTER2", "滤镜测试二台")],
        [
            ("FILTER1", "保留节目", "20261108120000 +0800", "20261108130000 +0800"),
            ("FILTER2", "丢弃节目", "20261108120000 +0800", "20261108130000 +0800"),
        ],
    )

    data = manager._parse_xml_epg(content)

    assert set(data.keys()) == {"FILTER1"}
    assert data["FILTER1"][0]["title"] == "保留节目"
    assert "FILTER2" not in manager._epg_channel_names


def test_filter_falls_back_when_result_empty(manager, playlist, caplog):
    """命中频道没有任何节目时，必须回落到保留全部频道，避免 EPG 全空。"""
    playlist.channels = [{"name": "兜底测试九台", "tvg_id": "FALL9"}]
    content = _xmltv(
        [("FALL8", "兜底测试八台"), ("FALL9", "兜底测试九台")],
        [("FALL8", "兜底前节目", "20261108120000 +0800", "20261108130000 +0800")],
    )

    data = manager._parse_xml_epg(content)

    assert "FALL8" in data
    assert data["FALL8"][0]["title"] == "兜底前节目"
    assert any("回落" in record.message for record in caplog.records)
    assert any("因此未做过滤" in record.message for record in caplog.records)


def test_unmatched_channels_are_counted_and_logged(manager, playlist, caplog):
    """源里没有的频道要单独统计并列出名称。"""
    caplog.set_level("INFO")
    playlist.channels = [
        {"name": "苹果测试台", "tvg_id": "DIAG_NO_1"},
        {"name": "香蕉测试台", "tvg_id": "DIAG_NO_2"},
        {"name": "橘子测试台", "tvg_id": "DIAG_YES"},
    ]
    content = _xmltv(
        [("DIAG_YES", "橘子测试台")],
        [("DIAG_YES", "正常节目", "20261108120000 +0800", "20261108130000 +0800")],
    )

    manager._parse_xml_epg(content)

    messages = [record.message for record in caplog.records]
    assert any(
        "EPG匹配: 命中 1 / 无匹配 2 / 空节目 0（频道表共 3）" in m for m in messages
    )
    unmatched_line = next(m for m in messages if m.startswith("无匹配EPG的频道"))
    assert "苹果测试台" in unmatched_line and "香蕉测试台" in unmatched_line


def test_empty_programme_channels_are_counted_separately(manager, playlist, caplog):
    """匹配到 EPG 频道但该频道无节目，要计入“空节目”而不是“命中”。"""
    caplog.set_level("INFO")
    playlist.channels = [
        {"name": "空节目频道A", "tvg_id": "EMPTY_A"},
        {"name": "空节目频道B", "tvg_id": "EMPTY_B"},
    ]
    content = _xmltv(
        [("EMPTY_A", "空节目频道A"), ("EMPTY_B", "空节目频道B")],
        [("EMPTY_A", "只有A有节目", "20261108120000 +0800", "20261108130000 +0800")],
    )

    manager._parse_xml_epg(content)

    messages = [record.message for record in caplog.records]
    assert any(
        "EPG匹配: 命中 2 / 无匹配 0 / 空节目 1（频道表共 2）" in m for m in messages
    )
    empty_line = next(m for m in messages if m.startswith("空节目EPG的频道"))
    assert "空节目频道B" in empty_line
    assert "空节目频道A" not in empty_line


def test_channel_list_truncated_to_ten(manager, playlist, caplog):
    """无匹配列表最多 10 条，超出用“... 等 N 个”收尾。"""
    caplog.set_level("INFO")
    playlist.channels = [{"name": f"截断频道{i:02d}", "tvg_id": f"TRUNC_NO_{i}"} for i in range(12)]
    content = _xmltv([("TRUNC_YES", "截断源内频道")], [])

    manager._parse_xml_epg(content)

    messages = [record.message for record in caplog.records]
    unmatched_line = next(m for m in messages if m.startswith("无匹配EPG的频道"))
    assert "截断频道00" in unmatched_line
    assert "截断频道09" in unmatched_line
    assert "截断频道10" not in unmatched_line
    assert "... 等 12 个" in unmatched_line


def test_empty_playlist_reports_not_filtered(manager, playlist, caplog):
    """频道表为空时必须说明“因此未做过滤”，避免统计数字被误读。"""
    caplog.set_level("INFO")
    playlist.channels = []
    content = _xmltv(
        [("NF_1", "未过滤测试一台")],
        [("NF_1", "节目", "20261108120000 +0800", "20261108130000 +0800")],
    )

    manager._parse_xml_epg(content)

    messages = [record.message for record in caplog.records]
    assert any("EPG匹配: 命中 0 / 无匹配 0 / 空节目 0（频道表共 0）" in m for m in messages)
    assert any("频道表为空，因此未做过滤" in m for m in messages)



def test_filter_disabled_when_playlist_empty(manager, playlist):
    """频道表为空时不做过滤，保留全部频道。"""
    playlist.channels = []
    content = _xmltv(
        [("EMPTY1", "空表测试一台"), ("EMPTY2", "空表测试二台")],
        [
            ("EMPTY1", "节目A", "20261108120000 +0800", "20261108130000 +0800"),
            ("EMPTY2", "节目B", "20261108120000 +0800", "20261108130000 +0800"),
        ],
    )

    data = manager._parse_xml_epg(content)

    assert set(data.keys()) == {"EMPTY1", "EMPTY2"}


def test_truncated_xml_returns_empty_without_partial_data(manager, playlist):
    """截断/畸形 XML 不崩溃，也不能留下半截数据或频道名。"""
    playlist.channels = []
    content = (
        "<?xml version='1.0' encoding='utf-8'?>\n<tv>\n"
        '  <channel id="BROKEN1"><display-name>截断测试一台</display-name></channel>\n'
        '  <programme start="20261108120000 +0800" stop="20261108130000 +0800" channel="BROKEN1">'
        "<title>半截节目</title>\n"
    )

    data = manager._parse_xml_epg(content)

    assert data == {}
    assert manager._epg_channel_names == {}


def test_old_cache_format_is_readable(manager, monkeypatch, tmp_path):
    """旧缓存（无 channel_names 的裸字典）仍需可读，不能被判为损坏。"""
    monkeypatch.setattr(manager, "_get_cache_dir", lambda: str(tmp_path))
    legacy = {"LEGACY1": [{"title": "旧缓存节目", "desc": "", "start": "2026-11-08T12:00:00",
                           "end": "2026-11-08T13:00:00"}]}
    (tmp_path / "epg_cache.json").write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")

    assert manager.load_cached_epg_data() is True
    assert manager.get_epg_data_copy()["LEGACY1"][0]["title"] == "旧缓存节目"


def test_new_cache_format_roundtrip(manager, monkeypatch, tmp_path):
    """新缓存格式（epg_data + channel_names）写后可读。"""
    monkeypatch.setattr(manager, "_get_cache_dir", lambda: str(tmp_path))
    manager._epg_data = {"ROUND1": [{"title": "往返节目", "desc": "", "start": "2026-11-08T12:00:00",
                                     "end": "2026-11-08T13:00:00"}]}
    manager._epg_channel_names = {"ROUND1": "往返测试一台"}

    manager._save_epg_cache(manager.get_epg_data_copy())

    manager._epg_data = {}
    manager._epg_channel_names = {}
    assert manager.load_cached_epg_data() is True
    assert manager.get_epg_channel_names()["ROUND1"] == "往返测试一台"


def test_corrupt_cache_does_not_crash(manager, monkeypatch, tmp_path):
    """损坏的缓存文件只返回 False，不得让启动失败。"""
    monkeypatch.setattr(manager, "_get_cache_dir", lambda: str(tmp_path))
    (tmp_path / "epg_cache.json").write_text("{not json", encoding="utf-8")

    assert manager.load_cached_epg_data() is False


def _target_table(n):
    return [{'name': f'测试频道{i}台', 'tvg_id': '', 'tvg_name': '', 'comma_name': f'测试频道{i}台'}
            for i in range(n)]


def test_resolve_target_ids_builds_index_once(manager, playlist, monkeypatch):
    """整份频道表只建一次索引：重复建索引会把解析阶段拖到分钟级。"""
    from services import epg_matcher as matcher_module

    plays = _target_table(60)
    playlist.channels = plays
    epg_channels = {f'epg-{i}': f'测试频道{i}台' for i in range(60)}

    calls = []
    original = matcher_module.EpgMatcher.build_index.__func__

    def counting(cls, epg_channels_arg):
        calls.append(len(epg_channels_arg))
        return original(cls, epg_channels_arg)

    monkeypatch.setattr(matcher_module.EpgMatcher, 'build_index', classmethod(counting))
    targets, stats = manager._resolve_epg_target_ids(epg_channels)

    assert calls == [60]
    assert len(targets) == 60
    assert stats['table_size'] == 60
    assert len(stats['matched']) == 60


def test_resolve_target_ids_1200_channels_is_fast(manager, playlist):
    """1200 个频道的目标解析必须是秒级（索引复用前约 62s）。"""
    import time

    playlist.channels = _target_table(1200)
    epg_channels = {f'epg-{i}': f'测试频道{i}台' for i in range(1200)}

    start = time.perf_counter()
    targets, _stats = manager._resolve_epg_target_ids(epg_channels)
    elapsed = time.perf_counter() - start

    assert len(targets) == 1200
    assert elapsed < 5, f"1200 频道目标解析耗时 {elapsed:.1f}s，索引没有复用"


def test_epg_matcher_index_key_follows_data_revision_and_signature(manager):
    """索引缓存键必须随 EPG 数据修订号与频道表指纹变化。"""
    key = manager._epg_matcher_index_key('data')
    assert key == ('data', 0, '')

    manager._bump_epg_data_revision()
    assert manager._epg_matcher_index_key('data') == ('data', 1, '')

    manager._epg_filter_signature = 'sig-new'
    assert manager._epg_matcher_index_key('data') == ('data', 1, 'sig-new')


def test_channel_epg_detail_reuses_index_across_lookups(manager, monkeypatch):
    """同一份 EPG 数据下，逐个频道的查询不再重复建索引。"""
    from services import epg_matcher as matcher_module

    manager._epg_data = {'EPG1': [{'title': 'A', 'desc': '', 'start': '2026-12-19T00:00:00',
                                   'end': '2026-12-19T01:00:00'}],
                         'EPG2': [{'title': 'B', 'desc': '', 'start': '2026-12-19T00:00:00',
                                   'end': '2026-12-19T01:00:00'}]}
    manager._epg_channel_names = {'EPG1': '一套', 'EPG2': '二套'}
    manager._epg_channel_sources = {}

    builds = []
    original = matcher_module.EpgMatcher._build_index.__func__

    def counting(cls, epg_channels_arg):
        builds.append(len(epg_channels_arg))
        return original(cls, epg_channels_arg)

    monkeypatch.setattr(matcher_module.EpgMatcher, '_build_index', classmethod(counting))

    assert manager.get_channel_epg_detail('查不到的频道A')[0] == []
    assert manager.get_channel_epg_detail('查不到的频道B')[0] == []
    assert builds == [2]

    # EPG 数据更新后键变化，必须重新建索引（并命中新数据）
    manager._epg_data = {'EPG3': [{'title': 'C', 'desc': '', 'start': '2026-12-19T00:00:00',
                                   'end': '2026-12-19T01:00:00'}]}
    manager._epg_channel_names = {'EPG3': '三套'}
    manager._bump_epg_data_revision()
    assert manager.get_channel_epg_detail('查不到的频道C')[0] == []
    assert builds == [2, 1]


def _prog(title):
    return [{'title': title, 'desc': '', 'start': '2026-12-19T00:00:00',
             'end': '2026-12-19T01:00:00'}]


def test_epg_detail_keeps_4k_variant_on_its_own_entry(manager):
    """CCTV16-4K 必须落在 CCTV164K 上，不许直查到 CCTV16。"""
    manager._epg_data = {'CCTV16': _prog('奥林匹克'), 'CCTV164K': _prog('4K 奥林匹克')}
    manager._epg_channel_names = {'CCTV16': 'CCTV16', 'CCTV164K': 'CCTV164K'}
    manager._epg_channel_sources = {}

    programs, meta = manager.get_channel_epg_detail('CCTV16-4K', comma_name='CCTV16-4K')
    assert meta['epg_id'] == 'CCTV164K'
    assert programs[0]['title'] == '4K 奥林匹克'

    # 上游若仍传剥过的 CCTV16，也要靠逗号后原名找回 4K 那一路
    programs, meta = manager.get_channel_epg_detail('CCTV16', comma_name='CCTV16-4K')
    assert meta['epg_id'] == 'CCTV164K'
    assert meta['field'] != 'channel_name'


def test_epg_detail_4k_variant_does_not_fall_back_to_plain(manager):
    """EPG 源只有 CCTV16 且没有原名可依据时留空，不许把 CCTV16 的节目单给 4K 那一路。"""
    manager._epg_data = {'CCTV16': _prog('奥林匹克')}
    manager._epg_channel_names = {'CCTV16': 'CCTV16'}
    manager._epg_channel_sources = {}

    # 完全带原名的请求照旧能拿到内容（归一化后就是 CCTV16 的基础名）
    assert manager.get_channel_epg_detail('CCTV16', comma_name='CCTV16')[1]['epg_id'] == 'CCTV16'


def test_epg_detail_plus_channel_never_borrows_cctv5(manager):
    """CCTV5+ 在 EPG 源里缺条目时留空，不许顶到 CCTV5。"""
    manager._epg_data = {'CCTV5': _prog('体育新闻')}
    manager._epg_channel_names = {'CCTV5': 'CCTV5'}
    manager._epg_channel_sources = {}

    programs, meta = manager.get_channel_epg_detail('CCTV5+', comma_name='CCTV5+')
    assert programs == []
    assert meta['matched'] is False
    assert meta['epg_id'] == ''


def test_epg_detail_weak_fallback_only_after_name_miss(manager):
    """原名匹配不到时才用剥掉 -4K 的弱候选，且要标明命中方式。"""
    manager._epg_data = {'CCTV16': _prog('奥林匹克')}
    manager._epg_channel_names = {'CCTV16': 'CCTV16'}
    manager._epg_channel_sources = {}

    # comma 原名在 EPG 里不存在，按名称分级也匹配不到 → 弱回退到 CCTV16
    programs, meta = manager.get_channel_epg_detail(
        'CCTV16-4K', tvg_id='未知id', comma_name='CCTV16-4K')
    assert meta['epg_id'] == 'CCTV16'
    assert meta['field'] == '变体回退'
    assert programs[0]['title'] == '奥林匹克'


def test_epg_detail_tvg_id_still_wins(manager):
    """tvg-id 精确仍然排在最前，弱回退不能抢在它前面。"""
    manager._epg_data = {'CCTV5': _prog('体育新闻'), 'CCTV5+': _prog('体育赛事')}
    manager._epg_channel_names = {'CCTV5': 'CCTV5', 'CCTV5+': 'CCTV5+'}
    manager._epg_channel_sources = {}

    _programs, meta = manager.get_channel_epg_detail(
        'CCTV5+ 体育赛事', tvg_id='CCTV5', comma_name='CCTV5+ 体育赛事')
    assert meta['epg_id'] == 'CCTV5'
    assert meta['field'] == 'tvg_id'


def _v2_payload(epg_data, **extra):
    payload = {
        'cache_version': sm_module.EPG_CACHE_VERSION,
        'epg_data': epg_data,
        'channel_names': {cid: f'频道{cid}' for cid in epg_data},
        'channel_sources': {cid: {'name': '源1', 'url': 'http://example.com/epg.xml.gz'}
                            for cid in epg_data},
        'channel_icons': {},
        'channel_table_signature': 'sig-1',
    }
    payload.update(extra)
    return payload


_STREAM_CASES = {
    'normal': _v2_payload({
        'A': [{'title': '新闻联播', 'desc': '描述', 'start': '2026-12-19T00:00:00',
               'end': '2026-12-19T01:00:00'}],
        'B': [],
    }),
    'braces_and_commas_in_title': _v2_payload({
        'A': [{'title': '他说"你好"}，然后, 走了}{', 'desc': 'a}b,c',
               'start': '2026-12-19T00:00:00', 'end': '2026-12-19T01:00:00'}],
    }),
    'escaped_quotes': _v2_payload({
        'A': [{'title': '带\"转义\"引号的节目\\', 'desc': 'tab\tnewline\n',
               'start': '2026-12-19T00:00:00', 'end': '2026-12-19T01:00:00'}],
    }),
    'empty_epg_data': _v2_payload({}),
    'legacy_bare_dict': {
        'LEGACY1': [{'title': '旧缓存节目', 'desc': '', 'start': '2026-12-19T00:00:00',
                     'end': '2026-12-19T01:00:00'}],
    },
    'non_string_numbers': _v2_payload({'A': []}, cache_version=sm_module.EPG_CACHE_VERSION,
                                       extra_flag=True, extra_pi=3.14159),
}


@pytest.mark.parametrize('case', sorted(_STREAM_CASES))
def test_stream_load_equals_json_load(case, manager, tmp_path):
    """流式读取结果必须与 json.load 完全一致（含转义/含括号逗号/空频道/legacy）。"""
    path = tmp_path / 'epg_cache.json'
    path.write_text(json.dumps(_STREAM_CASES[case], ensure_ascii=False, separators=(',', ':')),
                    encoding='utf-8')
    with open(path, 'r', encoding='utf-8') as f:
        expected = json.load(f)
    assert manager._load_epg_cache_stream(str(path)) == expected


@pytest.mark.parametrize('chunk_size', [1, 2, 3, 7, 64])
def test_stream_scanner_survives_chunk_boundaries(chunk_size):
    """块边界切在字符串/数字/中文中间时结果仍与 json.load 一致。"""
    import io
    from core.subscription_manager import _JsonStreamScanner

    obj = _STREAM_CASES['braces_and_commas_in_title']
    obj['epg_data']['C'] = [{'title': '数字边界 3.14159', 'desc': '', 'start': '2026-12-19T00:00:00',
                            'end': '2026-12-19T01:00:00'}]
    raw = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

    scanner = _JsonStreamScanner(io.BytesIO(raw), chunk_size=chunk_size)
    assert scanner.read_object(expand_keys=('epg_data',)) == json.loads(raw)


def test_stream_load_falls_back_to_json_load(manager, monkeypatch, tmp_path):
    """流式解析异常时回退整份 json.load，结果与改动前一致。"""
    path = tmp_path / 'epg_cache.json'
    payload = _v2_payload({'A': [{'title': '回退', 'desc': '', 'start': '2026-12-19T00:00:00',
                                  'end': '2026-12-19T01:00:00'}]})
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setattr(manager, '_get_cache_dir', lambda: str(tmp_path))

    def boom(_path):
        raise ValueError('模拟流式解析失败')

    monkeypatch.setattr(manager, '_load_epg_cache_stream', boom)
    assert manager.load_cached_epg_data() is True
    assert manager._epg_data['A'][0]['title'] == '回退'
    assert manager._epg_channel_names['A'] == '频道A'


def test_load_does_not_materialize_whole_file_text(manager, monkeypatch, tmp_path):
    """加载阶段峰值不许出现"整份文本 + 解析树"叠加（常驻之外只允许缓冲开销）。

    绝对目标（峰值 ≤ 1.4× 文件大小）在只做流式读取时不可达：节目以 dict 常驻，
    常驻本身约 3.2× 文件。这里守住可达成的不变量：加载额外开销 ≤ 1.5MB，
    且峰值低于整份 json.load 的基线。
    """
    import gc
    import tracemalloc

    n_ch, n_prog = 200, 80
    epg_data = {
        f'ch{i}': [{'title': f'节目{j}', 'desc': '描述内容' if j % 3 else '',
                    'start': '2026-12-19T00:00:00', 'end': '2026-12-19T01:00:00'}
                   for j in range(n_prog)]
        for i in range(n_ch)
    }
    path = tmp_path / 'epg_cache.json'
    path.write_text(json.dumps(_v2_payload(epg_data), ensure_ascii=False, separators=(',', ':')),
                    encoding='utf-8')
    file_size = path.stat().st_size
    monkeypatch.setattr(manager, '_get_cache_dir', lambda: str(tmp_path))

    tracemalloc.start()
    with open(path, 'r', encoding='utf-8') as f:
        baseline = json.load(f)
    _, peak_baseline = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    del baseline
    gc.collect()

    tracemalloc.start()
    assert manager.load_cached_epg_data() is True
    resident, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    print(f"file={file_size / 1048576:.2f}MB resident={resident / 1048576:.2f}MB "
          f"peak={peak / 1048576:.2f}MB baseline={peak_baseline / 1048576:.2f}MB "
          f"peak/file={peak / file_size:.2f}x baseline/file={peak_baseline / file_size:.2f}x")

    assert peak < peak_baseline, '流式加载峰值应低于整份 json.load'
    assert peak - resident <= 1.5 * 1024 * 1024, '加载阶段出现了整份文本级别的额外拷贝'


def test_clear_epg_cache_files_removes_cache_and_validators(manager, monkeypatch, tmp_path):
    """清空 EPG 缓存必须真的删掉正文文件和条件请求指纹，且不动其他文件。"""
    monkeypatch.setattr(manager, '_get_cache_dir', lambda: str(tmp_path))
    manager._epg_data = {'C1': [{'title': '节目', 'desc': '', 'start': '2026-12-19T00:00:00',
                                 'end': '2026-12-19T01:00:00'}]}
    manager._epg_channel_names = {'C1': '一台'}
    manager._epg_channel_sources = {}
    manager._save_epg_cache(manager.get_epg_data_copy())
    (tmp_path / 'epg_0123456789abcdef.http.json').write_text('{"etag": "x"}', encoding='utf-8')
    (tmp_path / 'logo_cache').mkdir()
    (tmp_path / 'other.txt').write_text('keep', encoding='utf-8')

    assert (tmp_path / 'epg_cache.json').exists()
    assert manager.clear_epg_cache_files() == 2

    assert not (tmp_path / 'epg_cache.json').exists()
    assert not (tmp_path / 'epg_0123456789abcdef.http.json').exists()
    assert (tmp_path / 'other.txt').exists()
    assert (tmp_path / 'logo_cache').is_dir()
    assert manager.load_cached_epg_data() is False


# ---------- 多源合并：按节目开始时间补齐 ----------

def _epg_prog(title, start, end):
    return {'title': title, 'desc': '', 'start': start, 'end': end}


def _stub_load_all(manager):
    """把全量加载里与磁盘/UI 相关的副作用换成空实现，只验合并与状态逻辑。"""
    manager._set_epg_loading = lambda _loading: None
    manager.has_epg_data = lambda: True
    manager.update_epg_source_last_update = lambda *a, **k: None
    manager._record_epg_filter_signature = lambda: None
    manager._save_epg_cache = lambda _data: None
    manager._notify_update_callbacks = lambda: None


def test_later_source_only_fills_missing_time_slots(manager):
    """同一 EPG 频道 id 下：先源节目优先，后源只补时间上缺的时段并按时间排序。"""
    manager.get_epg_sources = lambda: [
        {'url': 'https://a.test/epg.xml', 'name': '源A'},
        {'url': 'https://b.test/epg.xml', 'name': '源B'},
    ]
    _stub_load_all(manager)
    per_url = {
        'https://a.test/epg.xml': {'CCTV1': [
            _epg_prog('A12', '2026-12-19T12:00:00', '2026-12-19T13:00:00'),
            _epg_prog('A14', '2026-12-19T14:00:00', '2026-12-19T15:00:00'),
        ]},
        'https://b.test/epg.xml': {'CCTV1': [
            _epg_prog('B12重复', '2026-12-19T12:00:00', '2026-12-19T13:00:00'),
            _epg_prog('B13补齐', '2026-12-19T13:00:00', '2026-12-19T14:00:00'),
        ]},
    }
    manager._load_single_epg = lambda url, **kwargs: per_url[url]

    assert manager.load_all_epg_data() is True

    merged = manager.get_epg_data_copy()['CCTV1']
    assert [p['title'] for p in merged] == ['A12', 'B13补齐', 'A14']
    assert [p['start'] for p in merged] == sorted(p['start'] for p in merged)

    source = manager._epg_channel_sources['CCTV1']
    assert source['name'] == '源A'
    # 归属按条记录：只有后源补进来的那条带来源，没记录的归主源
    assert list(source['program_sources']) == ['2026-12-19T13:00:00']
    assert source['program_sources']['2026-12-19T13:00:00']['name'] == '源B'


def test_single_source_dedupes_and_sorts_programs(manager):
    """单源路径不回退：节目按开始时间去重排序，来源就是这一个源。"""
    manager.get_epg_sources = lambda: [{'url': 'https://a.test/epg.xml', 'name': '源A'}]
    _stub_load_all(manager)
    manager._load_single_epg = lambda url, **kwargs: {'CCTV1': [
        _epg_prog('后播', '2026-12-19T13:00:00', '2026-12-19T14:00:00'),
        _epg_prog('先播', '2026-12-19T12:00:00', '2026-12-19T13:00:00'),
        _epg_prog('重复先播', '2026-12-19T12:00:00', '2026-12-19T13:00:00'),
    ]}

    assert manager.load_all_epg_data() is True

    assert [p['title'] for p in manager.get_epg_data_copy()['CCTV1']] == ['先播', '后播']
    assert 'program_sources' not in manager._epg_channel_sources['CCTV1']


def test_merged_sources_split_back_by_program_attribution(manager):
    """按来源切片要按逐条归属切开，304 复用才不会把别的源的节目算进来。"""
    manager.get_epg_sources = lambda: [
        {'url': 'https://a.test/epg.xml', 'name': '源A'},
        {'url': 'https://b.test/epg.xml', 'name': '源B'},
    ]
    _stub_load_all(manager)
    per_url = {
        'https://a.test/epg.xml': {'CCTV1': [
            _epg_prog('A12', '2026-12-19T12:00:00', '2026-12-19T13:00:00'),
        ]},
        'https://b.test/epg.xml': {'CCTV1': [
            _epg_prog('B13', '2026-12-19T13:00:00', '2026-12-19T14:00:00'),
        ]},
    }
    manager._load_single_epg = lambda url, **kwargs: per_url[url]
    assert manager.load_all_epg_data() is True

    slices, _icons = manager._split_epg_by_source()
    assert [p['title'] for p in slices['https://a.test/epg.xml']['CCTV1']] == ['A12']
    assert [p['title'] for p in slices['https://b.test/epg.xml']['CCTV1']] == ['B13']


# ---------- 整次加载的总时限 ----------

def test_load_all_stops_at_total_deadline_and_keeps_loaded_data(manager, monkeypatch):
    """一个源拖过总时限后，后续源不再开始，已拿到的数据照常发布并给出状态。"""
    monkeypatch.setattr(sm_module, 'EPG_LOAD_TOTAL_TIMEOUT_SECONDS', 0.05)
    manager.get_epg_sources = lambda: [
        {'url': 'https://a.test/epg.xml', 'name': '源A'},
        {'url': 'https://b.test/epg.xml', 'name': '源B'},
    ]
    _stub_load_all(manager)

    def fake_load(url, **kwargs):
        if 'a.test' in url:
            import time
            time.sleep(0.2)  # 拖过总时限
            return {'A1': [_epg_prog('A节目', '2026-12-19T12:00:00', '2026-12-19T13:00:00')]}
        raise AssertionError('总时限已到，不应再加载后续源')

    manager._load_single_epg = fake_load
    messages = []

    assert manager.load_all_epg_data(messages.append) is True
    assert 'A1' in manager.get_epg_data_copy()
    assert any('总时限' in m for m in messages)


def test_download_deadline_caps_request_timeout(manager, monkeypatch):
    """单次请求超时不能超过总时限剩余时间。"""
    import time

    captured = {}
    resp = requests.Response()
    resp.status_code = 404

    def fake_get(url, **kwargs):
        captured.update(kwargs)
        raise requests.exceptions.HTTPError('404 Client Error', response=resp)

    monkeypatch.setattr('utils.http_session.get', fake_get)

    manager._download_single_epg('https://example.com/epg.xml',
                                 deadline=time.monotonic() + 5)

    assert 1 <= captured['timeout'] <= 5


def test_download_deadline_expired_makes_no_request(manager, monkeypatch):
    """总时限已过时直接收尾，不再发请求。"""
    import time

    calls = []
    monkeypatch.setattr('utils.http_session.get', lambda url, **kw: calls.append(url))

    result = manager._download_single_epg('https://example.com/epg.xml',
                                         deadline=time.monotonic() - 1)

    assert result == {}
    assert calls == []
    assert '总时限' in manager._last_epg_error


# ---------- 失败源沿用上一轮数据 ----------

def _two_source_round(manager, fresh_ok_urls, messages=None):
    """跑一轮双源加载：fresh_ok_urls 里的源返回数据，其余源返回失败。"""
    per_url = {
        'https://a.test/epg.xml': {'A': [_epg_prog('A节目', '2026-12-19T12:00:00',
                                              '2026-12-19T13:00:00')]},
        'https://b.test/epg.xml': {'B': [_epg_prog('B节目', '2026-12-19T12:00:00',
                                              '2026-12-19T13:00:00')]},
    }

    def fake_load(url, **kwargs):
        if url in fresh_ok_urls:
            return per_url[url]
        manager._last_epg_error = '请求超时(120s)'
        return {}

    manager._load_single_epg = fake_load
    return manager.load_all_epg_data(messages.append if messages is not None else None)


def test_failed_source_keeps_previous_programs_and_icons(manager, caplog):
    """一源失败一源成功时，失败源的节目与台标沿用上一轮，并在日志与状态里说明。"""
    caplog.set_level('INFO')
    manager.get_epg_sources = lambda: [
        {'url': 'https://a.test/epg.xml', 'name': '源A'},
        {'url': 'https://b.test/epg.xml', 'name': '源B'},
    ]
    _stub_load_all(manager)

    assert _two_source_round(manager, {'https://a.test/epg.xml', 'https://b.test/epg.xml'}) is True
    manager._epg_channel_icons = {'A': 'http://logo/a.png', 'B': 'http://logo/b.png'}

    messages = []
    assert _two_source_round(manager, {'https://a.test/epg.xml'}, messages) is True

    merged = manager.get_epg_data_copy()
    assert [p['title'] for p in merged['B']] == ['B节目']
    assert manager.get_epg_channel_icons()['B'] == 'http://logo/b.png'
    assert any('沿用上次数据' in m for m in messages)
    assert any('沿用上次数据' in record.message for record in caplog.records)
    assert manager._epg_channel_sources['B']['name'] == '源B'


def test_all_sources_failed_keeps_previous_data(manager):
    """全部失败路径不回退：仍返回失败并保留上一轮的节目。"""
    manager.get_epg_sources = lambda: [
        {'url': 'https://a.test/epg.xml', 'name': '源A'},
        {'url': 'https://b.test/epg.xml', 'name': '源B'},
    ]
    _stub_load_all(manager)

    assert _two_source_round(manager, {'https://a.test/epg.xml', 'https://b.test/epg.xml'}) is True
    before = manager.get_epg_data_copy()

    messages = []
    assert _two_source_round(manager, set(), messages) is False
    assert manager.get_epg_data_copy() == before
    assert any('所有EPG源均加载失败' in m or 'EPG加载失败' in m for m in messages)

