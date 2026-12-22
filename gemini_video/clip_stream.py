"""Private, read-only loopback transport for one native-selected descriptor."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
import re
import secrets
from socketserver import ThreadingMixIn
import stat
import threading
import time

CHUNK = 64 * 1024


def fingerprint(fd):
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('Regular file required')
    # Renaming the selected inode changes ctime without changing its contents.
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def byte_range(header, size):
    if header is None:
        return 0, size - 1
    if len(header) > 80:
        raise ValueError('Invalid range')
    match = re.fullmatch(r'bytes=(\d{0,18})-(\d{0,18})', header, re.ASCII)
    if not match or not any(match.groups()) or size <= 0:
        raise ValueError('Invalid range')
    first, last = match.groups()
    if first:
        start, end = int(first), min(int(last) if last else size - 1, size - 1)
    else:
        if not int(last):
            raise ValueError('Invalid suffix')
        start, end = max(0, size - int(last)), size - 1
    if start > end or start >= size:
        raise ValueError('Invalid range')
    return start, end


class Selection:
    def __init__(self):
        self.lock = threading.RLock()
        self.fd = self.token = self.identity = self.mime = None

    def select(self, fd, mime):
        if mime not in ('video/mp4', 'video/quicktime', 'video/x-m4v'):
            raise ValueError('Unsupported MIME')
        duplicate = os.dup(fd)
        try:
            identity = fingerprint(duplicate)
            if identity[2] <= 0:
                raise ValueError('Empty file')
        except Exception:
            os.close(duplicate)
            raise
        with self.lock:
            self.close()
            self.fd, self.identity, self.mime = duplicate, identity, mime
            self.token = secrets.token_hex(32)
            return self.token

    def info(self, token):
        with self.lock:
            if self.fd is None or not secrets.compare_digest(token, self.token):
                raise PermissionError()
            if fingerprint(self.fd) != self.identity:
                self.close()
                raise PermissionError()
            return self.identity[2], self.mime

    def read(self, token, offset, length):
        if type(offset) is not int or offset < 0 or type(length) is not int or not 0 < length <= CHUNK:
            raise ValueError('Invalid read')
        with self.lock:
            size, _ = self.info(token)
            if offset >= size:
                return b''
            return os.pread(self.fd, min(length, size - offset), offset)

    def close(self):
        with self.lock:
            if self.fd is not None:
                os.close(self.fd)
            self.fd = self.token = self.identity = self.mime = None


class MediaServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = False

    def __init__(self):
        self.selection = Selection()
        self.document = b''
        self.app_token = secrets.token_hex(32)
        self.slots = threading.BoundedSemaphore(8)
        super().__init__(('127.0.0.1', 0), Handler)
        self.authority = '127.0.0.1:%d' % self.server_port
        self.origin = 'http://' + self.authority
        self.app_path = '/app/' + self.app_token
        self.app_url = self.origin + self.app_path
        self.thread = None

    def start(self, document):
        self.document = document.encode('utf-8')
        self.thread = threading.Thread(target=self.serve_forever, name='clip-loopback', daemon=True)
        self.thread.start()

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()

    def handle_error(self, request, address):
        pass

    def close(self):
        self.selection.close()
        if self.thread is not None:
            self.shutdown()
            self.thread.join(timeout=3)
            self.thread = None
        self.server_close()


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'
    server_version = ''
    sys_version = ''

    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        self.respond(code, 'application/octet-stream', 0)

    def respond(self, code, mime, size, content_range=None):
        self.send_response_only(code)
        for key, value in (
            ('Content-Type', mime), ('Content-Length', str(size)),
            ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff'),
            ('Referrer-Policy', 'no-referrer'), ('Cross-Origin-Resource-Policy', 'same-origin'),
            ('X-Frame-Options', 'DENY'), ('Connection', 'close'),
        ):
            self.send_header(key, value)
        if content_range:
            self.send_header('Content-Range', content_range)
        if mime.startswith('video/'):
            self.send_header('Accept-Ranges', 'bytes')
        self.end_headers()

    def do_GET(self):
        self.serve(False)

    def do_HEAD(self):
        self.serve(True)

    def do_POST(self): self.send_error(405)
    def do_PUT(self): self.send_error(405)
    def do_DELETE(self): self.send_error(405)
    def do_OPTIONS(self): self.send_error(405)
    def do_PATCH(self): self.send_error(405)
    def do_TRACE(self): self.send_error(405)
    def do_CONNECT(self): self.send_error(405)

    def serve(self, head):
        server = self.server
        if (self.client_address[0] != '127.0.0.1'
                or self.headers.get_all('Host') != [server.authority]
                or self.headers.get_all('Origin') not in (None, [server.origin])
                or self.headers.get_all('Sec-Fetch-Site') not in (None, ['none'], ['same-origin'])
                or len(self.headers.get_all('Range', [])) > 1
                or self.headers.get('Transfer-Encoding') is not None
                or self.headers.get('Content-Length') not in (None, '0')):
            self.send_error(403)
            return
        if self.path == server.app_path:
            if self.headers.get('Range') is not None:
                self.send_error(400)
                return
            self.respond(200, 'text/html; charset=utf-8', len(server.document))
            if not head:
                self.wfile.write(server.document)
            return
        match = re.fullmatch(r'/media/([0-9a-f]{64})/video', self.path)
        if not match:
            self.send_error(403)
            return
        token = match[1]
        try:
            size, mime = server.selection.info(token)
        except (PermissionError, OSError):
            self.send_error(403)
            return
        header = self.headers.get('Range')
        try:
            start, end = byte_range(header, size)
        except ValueError:
            self.respond(416, 'application/octet-stream', 0, 'bytes */%d' % size)
            return
        self.respond(206 if header else 200, mime, end - start + 1,
                     'bytes %d-%d/%d' % (start, end, size) if header else None)
        if head:
            return
        deadline = time.monotonic() + 180
        try:
            while start <= end and time.monotonic() < deadline:
                data = server.selection.read(token, start, min(CHUNK, end - start + 1))
                if not data:
                    return
                self.wfile.write(data)
                start += len(data)
        except (PermissionError, OSError, TimeoutError):
            return


class ClipTransport:
    def __init__(self, server):
        self.server = server

    def select(self, media):
        with media.lock:
            if media.fd is None:
                raise ValueError('No selection')
            return self.server.selection.select(media.fd, media.mime_type)

    def url(self, token):
        self.server.selection.info(token)
        return self.server.origin + '/media/' + token + '/video'

    def revoke(self):
        self.server.selection.close()
