"""Android 自更新链路的源码级静态约束（无 JDK/SDK 时也能执行）。

不编译 Kotlin，只断言关键性质没有被改掉：
- 检查更新与版本信息、取校验值、下载 APK 都走同一套通道计划（加速优先、直连兜底）；
- 加速通道返回内容必须校验，覆盖不到 API 时回落到 `<apk>.sha256` 资产；
- 校验值经加速通道取得或缺失时，安装前额外比对 APK 签名，换通道不放宽校验；
- 全部通道失败时给用户可读提示，而不是「缺少可信校验值」这类内部说法；
- ABI 匹配覆盖 arm64-v8a / armeabi-v7a / x86_64 与带版本号的资产名；
- Kotlin 与 Python 树使用同一个 releases/latest API 地址。
"""

import os
import re

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_UI_DIR = os.path.join(
    _ROOT, 'android', 'app', 'src', 'main', 'java',
    'com', 'iptv', 'scanner', 'editor', 'pro', 'ui',
)
_DATA_DIR = os.path.join(
    _ROOT, 'android', 'app', 'src', 'main', 'java',
    'com', 'iptv', 'scanner', 'editor', 'pro', 'data',
)


def _read(*parts):
    with open(os.path.join(*parts), encoding='utf-8') as f:
        return f.read()


_VIEW_MODEL = _read(_UI_DIR, 'ManageServerViewModel.kt')
_APP_VM = _read(_UI_DIR, 'AppViewModel.kt')
_ABOUT = _read(_UI_DIR, 'AboutPanels.kt')
_CHANNEL = _read(_DATA_DIR, 'GithubChannel.kt')
_PY_UPDATE = _read(_ROOT, 'controllers', 'update_controller.py')


def _function_body(source, signature):
    start = source.index(signature)
    end = source.index('\n}\n', start)
    return source[start:end]


def test_channel_plan_prefers_proxy_then_direct():
    body = _function_body(_CHANNEL, 'fun githubChannelPlan(')
    # 开关打开先加速，再无条件补一条直连；非 GitHub 地址不改写
    assert 'GithubChannel.PROXY' in body
    assert 'GithubChannel.DIRECT' in body
    assert 'GithubProxy.rewrite' in body
    assert 'GithubProxy.isGithubUrl' in body
    assert body.index('GithubChannel.PROXY') < body.index('GithubChannel.DIRECT')


def test_channel_fetch_stops_at_first_success_and_records_reason():
    body = _function_body(_CHANNEL, 'fun fetchThroughChannels(')
    assert 'catch (e: Exception)' in body
    assert 'GithubChannelAttempt(' in body
    assert 'return GithubChannelResult(body, attempts)' in body


def test_channel_failure_hint_is_user_readable():
    body = _function_body(_CHANNEL, 'fun channelFailureHint(')
    assert '加速通道与直连都连不上 GitHub' in body
    assert '开启加速' in body


def test_update_check_uses_channel_plan():
    body = _function_body(_VIEW_MODEL, 'internal fun AppViewModel.fetchLatestRelease(')
    assert 'githubChannelPlan' in body
    assert 'fetchThroughChannels' in body
    assert 'channelFailureHint' in body
    # 加速域名不一定转发 API：解析不出 tag_name 必须当作该通道失败
    assert 'tag_name' in body
    assert 'IllegalStateException' in body


def test_digest_uses_channel_plan_and_falls_back_to_release_sha256():
    body = _function_body(_VIEW_MODEL, 'internal fun resolveApkDigest(')
    assert body.index('fetchAssetDigestByChannel') < body.index('fetchReleaseSha256')
    assert 'return null' in body

    api_body = _function_body(_VIEW_MODEL, 'internal fun fetchAssetDigestByChannel(')
    assert 'githubChannelPlan' in api_body
    assert '"digest"' in api_body
    assert 'normalizeSha256Digest' in api_body

    sha_body = _function_body(_VIEW_MODEL, 'internal fun fetchReleaseSha256(')
    assert 'githubChannelPlan' in sha_body
    assert 'GithubProxy.isGithubUrl' in sha_body
    assert '64' in sha_body


def test_latest_release_collects_sha256_asset_by_apk_name():
    # .sha256 资产用「APK 名 + .sha256」定位，换版本 / 换 ABI 命名都自动跟随
    assert '".apk.sha256"' in _VIEW_MODEL
    assert 'name.dropLast(".sha256".length)' in _VIEW_MODEL


def test_download_uses_channel_plan_with_retry():
    body = _function_body(
        _VIEW_MODEL, 'internal fun AppViewModel.downloadAndInstallApk(')
    assert 'githubChannelPlan' in body
    assert 'startNextApkChannelAttempt' in body
    # 缺校验值不再中止下载，只记日志
    assert '已中止更新' not in body
    assert '缺少可信校验值' not in body

    retry = _function_body(_VIEW_MODEL, 'internal fun AppViewModel.handleApkDownloadFailure(')
    assert 'startNextApkChannelAttempt' in retry
    assert '加速通道与直连都连不上 GitHub' in retry


def test_installer_launch_happens_after_sha256_and_signature_check():
    body = _function_body(
        _VIEW_MODEL, 'internal fun AppViewModel.installDownloadedApk(')
    assert 'apkExpectedDigest' in body
    assert 'apkFile.delete()' in body
    check_pos = body.index('sha256Hex(apkFile)')
    sign_pos = body.index('apkSignerMatchesInstalled')
    install_pos = body.index('Intent.ACTION_VIEW')
    assert check_pos < install_pos
    assert sign_pos < install_pos


def test_digest_via_proxy_still_requires_signature_check():
    download_body = _function_body(
        _VIEW_MODEL, 'internal fun AppViewModel.downloadAndInstallApk(')
    # 走加速通道拿到的摘要要额外签名比对，缺失摘要同样要签名比对
    assert 'apkRequireSignatureCheck = expectedDigest == null || digestViaProxy' in download_body

    install_body = _function_body(
        _VIEW_MODEL, 'internal fun AppViewModel.installDownloadedApk(')
    assert 'apkRequireSignatureCheck' in install_body
    assert '更新包签名与已安装版本不一致' in install_body


def test_abi_asset_matching_covers_all_release_names():
    body = _function_body(_VIEW_MODEL, 'internal fun abiOfAsset(')
    for token in ('-arm64', '-arm32', '-x86_64'):
        assert token in body
    assert 'aarch64' in body
    # x86_64 判定必须早于 x86，否则 64 位包会被当成 32 位
    assert body.index('-x86_64') < body.index('"-x86"')
    assert body.index('-arm64') < body.index('-arm32')

    pick = _function_body(_VIEW_MODEL, 'internal fun pickAndroidApk(')
    # 通用包的 ABI 后缀为空，优先选；否则按设备 ABI 顺序挑
    assert 'abiOfAsset' in pick
    assert 'deviceAbis' in pick


def test_update_ui_passes_digest_and_channel_to_download():
    assert 'downloadAndInstallApk(info.downloadUrl, info.digest, info.digestViaProxy)' in _ABOUT
    assert 'val digestViaProxy: Boolean = false' in _APP_VM


def test_android_and_python_use_same_latest_release_api():
    kotlin_url = re.search(
        r'GITHUB_LATEST_API\s*=\s*"([^"]+)"', _APP_VM).group(1)
    slug = re.search(r'REPO_SLUG\s*=\s*"([^"]+)"', _PY_UPDATE).group(1)
    assert kotlin_url == f'https://api.github.com/repos/{slug}/releases/latest'
