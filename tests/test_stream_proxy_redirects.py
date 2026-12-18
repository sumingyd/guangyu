"""流代理不得自动跟随重定向：每一跳都必须重新做 SSRF 校验。"""

import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import routes  # noqa: E402

_PUBLIC_IP = '93.184.216.34'


class _FakeResponse:
    def __init__(self, status, headers=None):
        self.status = status
        self.headers = headers or {}
        self.released = False

    def release(self):
        self.released = True


class _FakeSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    async def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self._responses.pop(0)


def _open(session, url):
    return asyncio.run(routes._open_stream_upstream(session, url))


def test_direct_response_disables_redirect_following():
    resp = _FakeResponse(200)
    session = _FakeSession([resp])

    assert _open(session, f'http://{_PUBLIC_IP}/live.ts') is resp
    assert session.calls[0][0] == f'http://{_PUBLIC_IP}/live.ts'
    assert session.calls[0][1]['allow_redirects'] is False


@pytest.mark.parametrize('target', [
    'http://127.0.0.1/admin',
    'http://169.254.169.254/latest/meta-data/',
    'file:///etc/passwd',
])
def test_redirect_to_internal_target_is_rejected(target):
    redirect = _FakeResponse(302, {'Location': target})
    session = _FakeSession([redirect])

    with pytest.raises(routes._StreamRedirectRejected):
        _open(session, f'http://{_PUBLIC_IP}/live.ts')

    # 只请求了最初的公网地址，内网目标从未被访问
    assert [call[0] for call in session.calls] == [f'http://{_PUBLIC_IP}/live.ts']
    assert redirect.released is True


def test_public_redirect_is_followed_with_hop_check():
    redirect = _FakeResponse(302, {'Location': 'http://8.8.8.8/next.ts'})
    final = _FakeResponse(200)
    session = _FakeSession([redirect, final])

    assert _open(session, f'http://{_PUBLIC_IP}/live.ts') is final
    assert [call[0] for call in session.calls] == [
        f'http://{_PUBLIC_IP}/live.ts',
        'http://8.8.8.8/next.ts',
    ]
    # 每一跳都关闭自动跟随，不能只靠第一跳
    assert all(call[1]['allow_redirects'] is False for call in session.calls)


def test_relative_location_is_resolved_against_current_url():
    redirect = _FakeResponse(301, {'Location': '/next.ts'})
    final = _FakeResponse(200)
    session = _FakeSession([redirect, final])

    _open(session, f'http://{_PUBLIC_IP}/live.ts')
    assert session.calls[1][0] == f'http://{_PUBLIC_IP}/next.ts'


def test_too_many_redirects_is_rejected():
    responses = [
        _FakeResponse(302, {'Location': f'http://{_PUBLIC_IP}/loop'})
        for _ in range(routes._MAX_STREAM_REDIRECT_HOPS + 1)
    ]
    session = _FakeSession(responses)

    with pytest.raises(routes._StreamRedirectRejected):
        _open(session, f'http://{_PUBLIC_IP}/live.ts')
    assert len(session.calls) == routes._MAX_STREAM_REDIRECT_HOPS + 1


def test_redirect_without_location_is_rejected():
    session = _FakeSession([_FakeResponse(302)])

    with pytest.raises(routes._StreamRedirectRejected):
        _open(session, f'http://{_PUBLIC_IP}/live.ts')
