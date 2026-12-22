"""No sockets or media tools. Exercise the isolated C1 prototype policies."""
from email.message import Message
from io import BytesIO
import os
from types import SimpleNamespace
import tempfile
import tracemalloc
import unittest

from scripts.c1_loopback_stream import CHUNK, Handler, StreamSelection, byte_range
from scripts.c1_media_scheme import Selection


class MediaPolicyTests(unittest.TestCase):
    def setUp(self):
        self.first = tempfile.TemporaryFile()
        self.second = tempfile.TemporaryFile()
        self.first.write(b'A' * (CHUNK * 2)); self.first.flush()
        self.second.write(b'new'); self.second.flush()
        self.stream = StreamSelection()
        self.token = self.stream.select(self.first.fileno())

    def tearDown(self):
        self.stream.close(); self.first.close(); self.second.close()

    def request(self, path, headers=None, head=False):
        h = object.__new__(Handler)
        h.server = SimpleNamespace(selection=self.stream, authority='127.0.0.1:1234',
            origin='http://127.0.0.1:1234', stats=[], delay=0, denials=0)
        h.client_address = ('127.0.0.1', 42)
        h.headers = Message()
        h.headers['Host'] = h.server.authority
        for key, value in (headers or {}).items():
            if key in h.headers: del h.headers[key]
            h.headers[key] = value
        h.path, h.wfile, h.request_version, h.requestline = path, BytesIO(), 'HTTP/1.1', 'GET / HTTP/1.1'
        h.serve(head)
        return h.wfile.getvalue(), h.server

    def test_ranges(self):
        self.assertEqual(byte_range(None, 20), (0, 19))
        self.assertEqual(byte_range('bytes=4-9', 20), (4, 9))
        self.assertEqual(byte_range('bytes=4-', 20), (4, 19))
        self.assertEqual(byte_range('bytes=-3', 20), (17, 19))
        self.assertEqual(byte_range('bytes=4-999', 20), (4, 19))
        for value in ('bytes=20-', 'bytes=8-2', 'bytes=-0', 'bytes=0-1,4-5', 'items=1-2', 'bytes=-'):
            with self.subTest(value=value), self.assertRaises(ValueError): byte_range(value, 20)

    def test_loopback_authority_origin_path_and_range(self):
        path = '/' + self.token + '/video'
        raw, _ = self.request(path, {'Range':'bytes=4-8', 'Origin':'http://127.0.0.1:1234'})
        self.assertIn(b'206 Partial Content', raw)
        self.assertIn(b'Content-Range: bytes 4-8/', raw)
        self.assertTrue(raw.endswith(b'AAAAA'))
        for target, headers in ((path + '?x', {}), ('/../video', {}), (path, {'Host':'evil.test'}),
                (path, {'Origin':'http://evil.test'}), (path, {'Sec-Fetch-Site':'cross-site'}),
                ('/' + '0' * 64 + '/video', {})):
            with self.subTest(target=target, headers=headers):
                raw, _ = self.request(target, headers)
                self.assertIn(b'403 Forbidden', raw)
        raw, _ = self.request(path, {'Range':'bytes=9999999-'})
        self.assertIn(b'HTTP/1.0 416 ', raw)
        raw, _ = self.request(path, {'Range':'bytes=4-8'}, head=True)
        self.assertTrue(raw.endswith(b'\r\n\r\n'))
        self.assertNotIn(b'Access-Control-Allow-Origin', raw)

    def test_revocation_and_descriptor_lifetime(self):
        old = self.token
        self.first.close()
        self.assertEqual(self.stream.read(old, 0, 3), b'AAA')
        new = self.stream.select(self.second.fileno())
        self.assertNotEqual(old, new)
        with self.assertRaises(PermissionError): self.stream.read(old, 0, 1)
        self.assertEqual(self.stream.read(new, 0, 3), b'new')
        raw, _ = self.request('/' + old + '/video')
        self.assertIn(b'403 Forbidden', raw)
        with self.assertRaises(ValueError): self.stream.read(new, 0, CHUNK + 1)
        self.stream.close()
        with self.assertRaises(PermissionError): self.stream.size(new)

    def test_scheme_is_exact_and_bounded(self):
        s = Selection()
        token = s.select(self.first.fileno())
        uri = 'gvclip://' + token
        status, headers, body = s.response(uri + '/video', 'GET', None, 'bytes=0-')
        self.assertEqual((status, len(body)), (206, CHUNK * 2))
        self.assertIn('Content-Range', headers)
        for target, method, origin in ((uri + '/video?x', 'GET', None), (uri + '/video', 'POST', None),
                (uri + '/video', 'GET', 'http://evil.test'), (uri + '/vi\ndeo', 'GET', None)):
            self.assertEqual(s.response(target, method, origin, 'bytes=0-')[0], 403)
        self.assertEqual(s.response(uri + '/video', 'GET', None, None)[0], 416)
        s.select(self.second.fileno())
        self.assertEqual(s.response(uri + '/video', 'GET', None, 'bytes=0-')[0], 403)
        s.close()

    def test_sparse_match_sized_descriptor_uses_bounded_reads(self):
        size = 867 * 1024 * 1024
        os.ftruncate(self.second.fileno(), size)
        os.pwrite(self.second.fileno(), b'END', size - 3)
        token = self.stream.select(self.second.fileno())
        tracemalloc.start()
        try:
            self.assertEqual(self.stream.size(token), size)
            self.assertEqual(self.stream.read(token, size - 3, 3), b'END')
            self.assertEqual(len(self.stream.read(token, 0, CHUNK)), CHUNK)
            self.assertLess(tracemalloc.get_traced_memory()[1], 2 * 1024 * 1024)
        finally:
            tracemalloc.stop()
