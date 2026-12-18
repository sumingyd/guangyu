"""Android 自更新 APK 校验的源码级静态约束（无 JDK/SDK 时也能执行）。

不编译 Kotlin，只断言关键安全性质没有被改掉：
- 校验值只从直连 GitHub API 读取，不经过 GithubProxy.rewrite；
- 拿不到校验值时下载直接中止；
- 拉起安装器前先比对 SHA-256；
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


def test_download_aborts_without_trusted_digest():
    body = _function_body(
        _VIEW_MODEL, 'internal fun AppViewModel.downloadAndInstallApk(')
    assert 'normalizeSha256Digest(digest)' in body
    assert 'apkExpectedDigest' in body
    assert '缺少可信校验值' in body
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


def test_update_ui_passes_digest_from_release_info():
    assert 'downloadAndInstallApk(info.downloadUrl, info.digest)' in _ABOUT
    assert 'val digest: String?' in _APP_VM


def test_android_and_python_use_same_latest_release_api():
    kotlin_url = re.search(
        r'GITHUB_LATEST_API\s*=\s*"([^"]+)"', _APP_VM).group(1)
    slug = re.search(r'REPO_SLUG\s*=\s*"([^"]+)"', _PY_UPDATE).group(1)
    assert kotlin_url == f'https://api.github.com/repos/{slug}/releases/latest'
