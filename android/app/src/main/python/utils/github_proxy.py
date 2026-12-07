"""GitHub 加速代理：统一改写 GitHub 域名的下载/接口请求。

只有 GitHub 相关域名会被改写，用户自己的订阅源、EPG 源等非 GitHub 地址保持原样。
供 PC 端（requests / aiohttp）与 Android 端（Kotlin 更新检查与下载）共用同一份
配置，配置持久化在 config.ini 的 [Network] 段。
"""

from urllib.parse import urlsplit

DEFAULT_PROXY = 'gh-proxy.com'

# 顺序即界面展示顺序，不要随意调整。
# 实测（2025-12，境外出口）排序依据：
# - 前段：raw 与 api.github.com 都可用、raw 较快，检查更新不受影响；
# - 中段：raw 与发布包可用，但 api.github.com 被代理拒绝或共享 IP 限流，检查更新可能失败；
# - 后段：下载较慢、大文件易超时，以及待国内复测的条目。
PROXY_LIST = [
    'cdn.akaere.online',
    'cdn.gh-proxy.com',
    'gh-proxy.com',
    'gh.noki.icu',
    'gh.sixyin.com',
    'ghproxy.monkeyray.net',
    'cfgh.ikgy.top',
    'gh.acmsz.top',
    'down.mxw.xx.kg',
    '777.z321.cc.cd',
    'ghfast.top',
    'github.tbap.top',
    'gh.beimengvv.xyz',
    'github.ednovas.xyz',
    'gh.dpik.top',
    'github.chenc.dev',
    'github.xxlab.tech',
    'ghproxy.net',
    # 实测大文件下载易超时、首连偶发 10s 以上，降权放在候选末尾
    'proxy.yaoyaoling.net',
    # 以下待国内复测：当前测试出口访问根域即返回 429 / Cloudflare error 1027，
    # 疑似按地域或 IP 封禁；国内网络下可能可用，暂不删除，也不建议作为默认。
    'gh.idayer.com',
    'ghfile.geekertao.top',
    'ghp.keleyaa.com',
]

CONFIG_SECTION = 'Network'
KEY_ENABLED = 'github_proxy_enabled'
KEY_PROXY = 'github_proxy'

_GITHUB_HOSTS = {
    'github.com',
    'githubusercontent.com',
    'raw.githubusercontent.com',
    'gist.githubusercontent.com',
    'objects.githubusercontent.com',
    'codeload.github.com',
}


def _config():
    """懒加载配置，避免与 core 模块形成循环导入。"""
    from core.config_manager import ConfigManager
    return ConfigManager()


def _normalize_proxy(value) -> str:
    """把配置值规范成清单中的代理域名；非法值回退默认代理。"""
    proxy = str(value or '').strip().lower()
    for prefix in ('https://', 'http://'):
        if proxy.startswith(prefix):
            proxy = proxy[len(prefix):]
    proxy = proxy.rstrip('/')
    return proxy if proxy in PROXY_LIST else DEFAULT_PROXY


def _parse_enabled(value) -> bool:
    """缺省视为开启；兼容手工编辑产生的多种布尔写法。"""
    if value is None:
        return True
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on', 'y')


def load_settings() -> dict:
    """读取当前配置，配置不可用时回退默认值（开启 + gh-proxy.com）。"""
    enabled, proxy = True, DEFAULT_PROXY
    try:
        cfg = _config()
        enabled = _parse_enabled(cfg.get_value(CONFIG_SECTION, KEY_ENABLED, None))
        proxy = _normalize_proxy(cfg.get_value(CONFIG_SECTION, KEY_PROXY, '') or '')
    except Exception:
        pass
    return {
        'enabled': enabled,
        'proxy': proxy,
        'proxies': list(PROXY_LIST),
    }


def save_settings(enabled: bool, proxy: str) -> dict:
    """保存配置并立即落盘（重启后保留）。"""
    normalized = _normalize_proxy(proxy)
    cfg = _config()
    cfg.set_value(CONFIG_SECTION, KEY_ENABLED, 'true' if enabled else 'false')
    cfg.set_value(CONFIG_SECTION, KEY_PROXY, normalized)
    cfg.save_config(immediate=True)
    return {
        'enabled': bool(enabled),
        'proxy': normalized,
        'proxies': list(PROXY_LIST),
    }


def is_github_url(url: str) -> bool:
    """判断 URL 是否属于需要走加速代理的 GitHub 域名。"""
    try:
        parts = urlsplit(str(url or '').strip())
    except Exception:
        return False
    if parts.scheme not in ('http', 'https'):
        return False
    host = (parts.hostname or '').lower().rstrip('.')
    if not host:
        return False
    if host in _GITHUB_HOSTS:
        return True
    # api.github.com / codeload.github.com 等子域，以及 raw/gist/objects.githubusercontent.com 系列
    return host.endswith('.github.com') or host.endswith('.githubusercontent.com')


def rewrite_url(url: str, enabled: bool | None = None,
                proxy: str | None = None) -> str:
    """按配置改写 GitHub URL，其余地址原样返回。

    导出 M3U 时只应把该函数用于 tvg-logo，播放地址、EPG 等字段不要调用。
    规则：
    - 未开启或代理前缀为空时不改写；
    - 非 GitHub 域名（自有图床、频道自带 logo、EPG 等）不改写；
    - 已经带代理前缀的地址不重复叠加。
    """
    original = str(url or '').strip()
    if not original:
        return url
    if enabled is None or proxy is None:
        settings = load_settings()
        if enabled is None:
            enabled = settings['enabled']
        if proxy is None:
            proxy = settings['proxy']
    if not enabled:
        return original
    # 空前缀是合法状态：用户没配置加速地址时保持原样，不回退成默认代理
    raw_proxy = str(proxy or '').strip().lower()
    for prefix in ('https://', 'http://'):
        if raw_proxy.startswith(prefix):
            raw_proxy = raw_proxy[len(prefix):]
    raw_proxy = raw_proxy.rstrip('/')
    if not raw_proxy:
        return original
    proxy = _normalize_proxy(raw_proxy)
    if not is_github_url(original):
        return original
    # 已经是代理地址时不重复拼接（含内置清单里的其它代理前缀）
    try:
        host = (urlsplit(original).hostname or '').lower()
        if host == proxy or host in PROXY_LIST:
            return original
    except Exception:
        pass
    return f'https://{proxy}/{original}'
