"""Isolated C1 experiment. No listener, paths, or production bridge integration.

The caller supplies an already-open regular descriptor. Each selection gets a
random capability. Responses are bounded and use pread on a temporary dup.
"""
import os
import re
import secrets
import stat
import threading

SCHEME = 'gvclip'
CHUNK = 256 * 1024
PAGE = b'''<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; media-src gvclip:; style-src 'none'; connect-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'">
<video id="video" controls preload="auto"><source src="/video" type="video/mp4"></video>'''


class Selection:
    def __init__(self):
        self.lock = threading.Lock()
        self.fd = None
        self.token = None

    def select(self, fd):
        duplicate = os.dup(fd)
        if not stat.S_ISREG(os.fstat(duplicate).st_mode):
            os.close(duplicate)
            raise ValueError('Regular descriptor required')
        with self.lock:
            old = self.fd
            self.fd, self.token = duplicate, secrets.token_hex(32)
            if old is not None: os.close(old)
            return self.token

    def close(self):
        with self.lock:
            if self.fd is not None: os.close(self.fd)
            self.fd = self.token = None

    def response(self, uri, method, origin, range_header):
        """Return (status, headers, bytes). Only the owning WebView may call this."""
        headers = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
        def error(code, **extra):
            return code, headers | extra, b''
        with self.lock:
            base = SCHEME + '://' + (self.token or '')
            if (method != 'GET' or self.fd is None or uri not in (base + '/index', base + '/video')):
                return error(403)
            if origin is not None and origin != SCHEME + '://' + self.token:
                return error(403)
            if uri == base + '/index':
                if range_header is not None: return error(400)
                return 200, headers | {'Content-Type': 'text/html; charset=utf-8',
                    'Content-Length': str(len(PAGE)), 'Content-Security-Policy':
                    "default-src 'none'; media-src gvclip:; connect-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'"}, PAGE
            size = os.fstat(self.fd).st_size
            if not isinstance(range_header, str) or len(range_header) > 80:
                return error(416, **{'Content-Range': 'bytes */%d' % size})
            match = re.fullmatch(r'bytes=(\d{0,18})-(\d{0,18})', range_header)
            if not match or not any(match.groups()):
                return error(416, **{'Content-Range': 'bytes */%d' % size})
            a, b = match.groups()
            if a:
                start = int(a); end = min(int(b) if b else size - 1, size - 1)
            else:
                start = max(0, size - int(b)); end = size - 1
            if start > end or start >= size:
                return error(416, **{'Content-Range': 'bytes */%d' % size})
            end = min(end, start + CHUNK - 1)
            # Holding the lock through pread makes revocation atomic for new requests.
            body = os.pread(self.fd, end - start + 1, start)
            if len(body) != end - start + 1: return error(500)
            return 206, headers | {'Content-Type': 'video/mp4', 'Accept-Ranges': 'bytes',
                'Content-Length': str(len(body)), 'Content-Range': 'bytes %d-%d/%d' % (start, end, size)}, body
