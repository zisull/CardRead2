"""本地媒体服务

Chromium/WebView2 会拒绝 `file://` 的媒体加载（控制台报
`Media load rejected by URL safety check`），所以朗读音频不能走文件路径，
需要一个 http 源。这里把 TTS 缓存目录挂到只监听 127.0.0.1 的随机端口上。

- 只绑定回环地址，不对外暴露
- 只允许访问目录内的文件，拒绝路径穿越
- 支持 Range 请求（Chromium 取媒体时会带 Range，不支持会退化成不可拖动）
"""
import os
import posixpath
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

_MIME = {
    '.wav': 'audio/wav',
    '.mp3': 'audio/mpeg',
    '.ogg': 'audio/ogg',
    '.m4a': 'audio/mp4',
    # PDF 页图与 CBZ 漫画页面
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png': 'image/png',
    '.gif': 'image/gif',
    '.webp': 'image/webp',
    '.bmp': 'image/bmp',
}

# 页面图片生成后内容不再变化，允许浏览器缓存；朗读音频仍走 no-store
_IMMUTABLE_EXT = {'.png', '.jpg', '.jpeg', '.webp'}

_servers = {}
_lock = threading.Lock()


class _MediaHandler(BaseHTTPRequestHandler):
    """只读、支持 Range 的静态文件处理器"""

    directory = ''

    def _resolve(self, url_path: str):
        rel = posixpath.normpath(unquote(url_path)).lstrip('/')
        if rel.startswith('..') or os.path.isabs(rel):
            return None
        full = os.path.join(self.directory, *rel.split('/'))
        root = os.path.realpath(self.directory)
        if not os.path.realpath(full).startswith(root + os.sep):
            return None
        return full if os.path.isfile(full) else None

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler 约定
        path = self._resolve(urlsplit(self.path).path)
        if not path:
            self.send_error(404)
            return
        size = os.path.getsize(path)
        ext = os.path.splitext(path)[1].lower()
        ctype = _MIME.get(ext, 'application/octet-stream')

        start, end = 0, size - 1
        status = 200
        rng = self.headers.get('Range')
        if rng and rng.startswith('bytes='):
            spec = rng[6:].split(',')[0].strip()
            head, _, tail = spec.partition('-')
            if head or tail:
                try:
                    if head:
                        start = int(head)
                        if tail:
                            end = min(int(tail), size - 1)
                    else:  # 后缀范围：最后 N 字节
                        start = max(size - int(tail), 0)
                except ValueError:
                    start, end = 0, size - 1
                else:
                    if start > end or start >= size:
                        self.send_response(416)
                        self.send_header('Content-Range', f'bytes */{size}')
                        self.end_headers()
                        return
                    status = 206
            # head 与 tail 都为空（如 "bytes=-"）是非法 Range：忽略，按完整 200 返回

        length = end - start + 1
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(length))
        self.send_header('Accept-Ranges', 'bytes')
        if ext in _IMMUTABLE_EXT:
            self.send_header('Cache-Control', 'public, max-age=3600')
        else:
            self.send_header('Cache-Control', 'no-store')
        if status == 206:
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        self.end_headers()
        try:
            with open(path, 'rb') as f:
                f.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = f.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass  # 用户暂停/切章时客户端会主动断开

    def log_message(self, fmt, *args):
        pass  # 不刷屏


def ensure_server(directory: str) -> str:
    """确保 directory 有对应的本地 http 服务，返回可访问的基地址（带结尾斜杠）"""
    directory = os.path.abspath(directory)
    with _lock:
        cached = _servers.get(directory)
        if cached:
            return cached[1]
        os.makedirs(directory, exist_ok=True)
        handler = type('_BoundHandler', (_MediaHandler,), {'directory': directory})
        httpd = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        httpd.daemon_threads = True
        thread = threading.Thread(target=httpd.serve_forever, name='tts-media-server', daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{httpd.server_address[1]}/'
        _servers[directory] = (httpd, base)
        return base
