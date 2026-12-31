"""Android 自更新 APK 校验的源码级静态约束（无 JDK/SDK 时也能执行）。

不编译 Kotlin，只断言关键安全性质没有被改掉：
- 可信校验值只从直连 GitHub API 读取，不经过 GithubProxy.rewrite；
- 直连取不到时退到同 Release 的 `<apk>.sha256` 资产，命名跟着 APK 走；
- 两者都取不到时不中止下载，安装前改为比对 APK 签名与已安装版本；
- 拉起安装器前一定先完成摘要 / 签名校验；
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


def _read(*parts):
    with open(os.path.join(*parts), encoding='utf-8') as f:
        return f.read()


_VIEW_MODEL = _read(_UI_DIR, 'ManageServerViewModel.kt')
_APP_VM = _read(_UI_DIR, 'AppViewModel.kt')
_ABOUT = _read(_UI_DIR, 'AboutPanels.kt')
_PY_UPDATE = _read(_ROOT, 'controllers', 'update_controller.py')


def _function_body(source, signature):
    start = source.index(signature)
    end = source.index('\n}\n', start)
    return source[start:end]


def test_trusted_digest_bypasses_github_proxy():
    body = _function_body(_VIEW_MODEL, 'internal fun fetchTrustedAssetDigest(')
    # 直连 API 地址，且不允许出现代理改写
    assert 'GITHUB_LATEST_API' in body
    assert 'GithubProxy' not in body
    assert '"digest"' in body
    assert 'normalizeSha256Digest' in body


def test_digest_falls_back_to_release_sha256_asset():
    body = _function_body(_VIEW_MODEL, 'internal fun resolveApkDigest(')
    # 先直连 API，再退到同 Release 的 .sha256 资产
    assert body.index('fetchTrustedAssetDigest') < body.index('fetchReleaseSha256')
    # 取不到时返回 null 而不是抛错，交由安装前兜底
    assert 'return null' in body

    fetch_body = _function_body(_VIEW_MODEL, 'internal fun fetchReleaseSha256(')
    # 只允许 GitHub 域，且代理开关打开时优先走代理、失败再直连
    assert 'GithubProxy.isGithubUrl' in fetch_body
    assert 'GithubProxy.rewrite' in fetch_body
    assert '64' in fetch_body


def test_latest_release_collects_sha256_asset_by_apk_name():
    # .sha256 资产用「APK 名 + .sha256」定位，换版本 / 换 ABI 命名都自动跟随
    assert '".apk.sha256"' in _VIEW_MODEL
    assert 'name.dropLast(".sha256".length)' in _VIEW_MODEL


def test_download_continues_without_trusted_digest():
    body = _function_body(
        _VIEW_MODEL, 'internal fun AppViewModel.downloadAndInstallApk(')
    assert 'normalizeSha256Digest(digest)' in body
    assert 'apkExpectedDigest' in body
    # 缺校验值不再中止下载，只记日志
    assert '已中止更新' not in body
    assert '缺少可信校验值' not in body
    assert 'TraceLog.warn' in body
    # 加速代理下载路径与原开关保持不变
    assert 'GithubProxy.rewrite(' in body


def test_installer_launch_happens_after_sha256_check():
    body = _function_body(
        _VIEW_MODEL, 'internal fun AppViewModel.installDownloadedApk(')
    assert 'apkExpectedDigest' in body
    assert 'apkFile.delete()' in body
    check_pos = body.index('sha256Hex(apkFile)')
    install_pos = body.index('Intent.ACTION_VIEW')
    assert check_pos < install_pos
    # 没有摘要时必须先比对签名，再拉起安装器
    sign_pos = body.index('apkSignerMatchesInstalled')
    assert sign_pos < install_pos


def test_signer_mismatch_blocks_install():
    body = _function_body(
        _VIEW_MODEL, 'internal fun AppViewModel.installDownloadedApk(')
    # 签名不一致要删包并给出明确原因，不能静默安装
    assert '更新包签名与已安装版本不一致' in body


def test_abi_asset_matching_covers_all_release_names():
    body = _function_body(_VIEW_MODEL, 'internal fun abiOfAsset(')
    for token in ('-arm64', '-arm32', '-x86_64'):
        assert token in body
    assert '"-aarch64"' in body or 'aarch64' in body
    # x86_64 判定必须早于 x86，否则 64 位包会被当成 32 位
    assert body.index('-x86_64') < body.index('"-x86"')
    assert body.index('-arm64') < body.index('-arm32')

    pick = _function_body(_VIEW_MODEL, 'internal fun pickAndroidApk(')
    # 通用包的 ABI 后缀为空，优先选；否则按设备 ABI 顺序挑
    assert 'abiOfAsset' in pick
    assert 'deviceAbis' in pick


def test_update_ui_passes_digest_from_release_info():
    assert 'downloadAndInstallApk(info.downloadUrl, info.digest)' in _ABOUT
    assert 'val digest: String?' in _APP_VM


def test_android_and_python_use_same_latest_release_api():
    kotlin_url = re.search(
        r'GITHUB_LATEST_API\s*=\s*"([^"]+)"', _APP_VM).group(1)
    slug = re.search(r'REPO_SLUG\s*=\s*"([^"]+)"', _PY_UPDATE).group(1)
    assert kotlin_url == f'https://api.github.com/repos/{slug}/releases/latest'
