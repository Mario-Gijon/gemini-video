"""Loopback-only C1 prototype. Never imported by the application.

A single selected descriptor and rotating capability authorize bounded reads.
No paths, proxying, directory listing or cross-origin access are supported.
"""
import http.server
import os
import re
import secrets
import socketserver
import stat
import threading
import time

CHUNK = 64 * 1024
PAGE = b'''<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; media-src 'self'; connect-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'">
<video id="video" controls preload="auto"><source src="video" type="video/mp4"></video>'''


def byte_range(header, size):
    """Return inclusive endpoints or raise ValueError for unsupported ranges."""
    if header is None: return (0, size - 1) if size else (0, -1)
    if len(header) > 80: raise ValueError('Invalid range')
    match = re.fullmatch(r'bytes=(\d{0,18})-(\d{0,18})', header)
    if not match or not any(match.groups()) or size == 0: raise ValueError('Invalid range')
    a, b = match.groups()
    if a:
        start, end = int(a), min(int(b) if b else size - 1, size - 1)
    else:
        if not int(b): raise ValueError('Invalid suffix')
        start, end = max(0, size - int(b)), size - 1
    if start > end or start >= size: raise ValueError('Invalid range')
    return start, end


class StreamSelection:
    def __init__(self):
        self.lock = threading.Lock()
        self.fd = self.token = None

    def select(self, fd):
        duplicate = os.dup(fd)
        if not stat.S_ISREG(os.fstat(duplicate).st_mode):
            os.close(duplicate); raise ValueError('Regular descriptor required')
        with self.lock:
            old = self.fd
            self.fd, self.token = duplicate, secrets.token_hex(32)
            if old is not None: os.close(old)
            return self.token

    def size(self, token):
        with self.lock:
            if self.fd is None or token != self.token: raise PermissionError()
            return os.fstat(self.fd).st_size

    def read(self, token, offset, length):
        if not 0 < length <= CHUNK or offset < 0: raise ValueError('Invalid read')
        with self.lock:
            if self.fd is None or token != self.token: raise PermissionError()
            return os.pread(self.fd, length, offset)

    def close(self):
        with self.lock:
            if self.fd is not None: os.close(self.fd)
            self.fd = self.token = None


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = False

    def __init__(self, selection):
        self.selection = selection
        self.slots = threading.BoundedSemaphore(8)
        self.stats = []
        self.delay = 0
        self.denials = 0
        super().__init__(('127.0.0.1', 0), Handler)
        self.authority = '127.0.0.1:%d' % self.server_address[1]
        self.origin = 'http://' + self.authority

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request); return
        try: super().process_request(request, address)
        except Exception:
            self.slots.release(); raise

    def process_request_thread(self, request, address):
        try: super().process_request_thread(request, address)
        finally: self.slots.release()

    def handle_error(self, request, client_address):
        pass


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'

    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, *args):
        pass  # Never log capability URLs.

    def send_error(self, code, message=None, explain=None):
        self.send_response(code)
        self.send_header('Content-Length', '0')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()

    def do_GET(self):
        self.serve(False)

    def do_HEAD(self):
        self.serve(True)

    def do_POST(self): self.send_error(405)
    def do_PUT(self): self.send_error(405)
    def do_DELETE(self): self.send_error(405)
    def do_OPTIONS(self): self.send_error(405)

    def serve(self, head):
        server = self.server
        if (self.client_address[0] != '127.0.0.1' or self.headers.get_all('Host') != [server.authority]
                or len(self.headers.get_all('Origin', [])) > 1
                or self.headers.get('Origin') not in (None, server.origin)
                or len(self.headers.get_all('Sec-Fetch-Site', [])) > 1
                or self.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none')
                or len(self.headers.get_all('Range', [])) > 1):
            self.send_error(403); return
        match = re.fullmatch(r'/([0-9a-f]{64})/(index|video)', self.path)
        if not match: self.send_error(403); return
        token, resource = match.groups()
        try: size = server.selection.size(token)
        except PermissionError:
            server.denials += 1
            self.send_error(403); return
        if resource == 'index':
            if self.headers.get('Range') is not None: self.send_error(400); return
            self.headers_out(200, 'text/html; charset=utf-8', len(PAGE))
            if not head: self.wfile.write(PAGE)
            return
        header = self.headers.get('Range')
        try: start, end = byte_range(header, size)
        except ValueError:
            self.headers_out(416, 'application/octet-stream', 0, 'bytes */%d' % size); return
        record = {'range': header, 'start': start, 'end': end, 'bytes': 0}
        if len(server.stats) < 128: server.stats.append(record)
        content_range = 'bytes %d-%d/%d' % (start, end, size) if header is not None else None
        self.headers_out(206 if header is not None else 200, 'video/mp4', end - start + 1, content_range)
        if head: return
        try:
            while start <= end:
                data = server.selection.read(token, start, min(CHUNK, end - start + 1))
                if not data: return
                self.wfile.write(data)
                record['bytes'] += len(data)
                start += len(data)
                if server.delay: time.sleep(server.delay)
        except (PermissionError, BrokenPipeError, ConnectionResetError, TimeoutError):
            return  # Revoked or disconnected. Never continue with a different source.

    def headers_out(self, status, mime, length, content_range=None):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(length))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Security-Policy',
            "default-src 'none'; media-src 'self'; connect-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'")
        if content_range: self.send_header('Content-Range', content_range)
        self.end_headers()
