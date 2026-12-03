"""本地媒体服务测试

WebView2 拒绝 file:// 媒体，朗读音频必须能通过 http 取到，这里锁住这层契约。
"""
import urllib.error
import urllib.request

from src.core.media_server import ensure_server


def _make_wav(path: str, size: int = 2000) -> bytes:
    body = b'RIFF' + (size - 8).to_bytes(4, 'little') + b'WAVEfmt ' + b'\x00' * (size - 16)
    with open(path, 'wb') as f:
        f.write(body)
    return body


class TestMediaServer:
    def test_serves_file_over_http(self, tmp_path):
        _make_wav(str(tmp_path / 'a.wav'), 4096)
        base = ensure_server(str(tmp_path))
        assert base.startswith('http://127.0.0.1:')

        with urllib.request.urlopen(base + 'a.wav', timeout=5) as r:
            assert r.status == 200
            assert r.headers['Content-Type'] == 'audio/wav'
            assert len(r.read()) == 4096

    def test_supports_range(self, tmp_path):
        _make_wav(str(tmp_path / 'b.wav'), 1000)
        base = ensure_server(str(tmp_path))
        req = urllib.request.Request(base + 'b.wav', headers={'Range': 'bytes=100-199'})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 206
            assert r.headers['Content-Range'] == 'bytes 100-199/1000'
            assert len(r.read()) == 100

    def test_missing_file_404(self, tmp_path):
        ensure_server(str(tmp_path))
        base = ensure_server(str(tmp_path))
        try:
            urllib.request.urlopen(base + 'nope.wav', timeout=5)
        except urllib.error.HTTPError as e:
            assert e.code == 404
        else:
            raise AssertionError('应返回 404')

    def test_path_traversal_blocked(self, tmp_path):
        secret = tmp_path.parent / 'secret.txt'
        secret.write_text('x', encoding='utf-8')
        base = ensure_server(str(tmp_path))
        try:
            urllib.request.urlopen(base + '%2e%2e/secret.txt', timeout=5)
        except urllib.error.HTTPError as e:
            assert e.code == 404
        else:
            raise AssertionError('路径穿越应被拒绝')

    def test_same_dir_reuses_one_server(self, tmp_path):
        first = ensure_server(str(tmp_path))
        second = ensure_server(str(tmp_path))
        assert first == second
