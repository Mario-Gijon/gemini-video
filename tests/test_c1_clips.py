"""Offline checks for the production Clips boundary and selection lifecycle."""
from email.message import Message
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from gemini_video.clip_stream import CHUNK, ClipTransport, Handler, Selection, byte_range
from gemini_video.web_bridge import Bridge
from gemini_video.webview_app import bridge_message, html_document, native_drop_path


class ClipBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.first = self.root / 'one.mp4'
        self.second = self.root / 'two.mov'
        self.first.write_bytes(b'A' * (CHUNK * 2))
        self.second.write_bytes(b'B' * 40)
        self.selection = Selection()
        self.addCleanup(self.selection.close)

    def select(self, path, mime='video/mp4'):
        with path.open('rb') as stream:
            return self.selection.select(stream.fileno(), mime)

    def request(self, path, headers=(), head=False):
        server = SimpleNamespace(selection=self.selection, authority='127.0.0.1:1234',
            origin='http://127.0.0.1:1234', app_path='/app/' + 'a'*64, document=b'trusted')
        handler = object.__new__(Handler)
        handler.server, handler.client_address = server, ('127.0.0.1', 42)
        handler.headers = Message()
        handler.headers['Host'] = server.authority
        for key, value in headers:
            if key.lower() == 'host':
                del handler.headers['Host']
            handler.headers[key] = value
        handler.request_version = 'HTTP/1.1'
        handler.path, handler.wfile = path, BytesIO()
        handler.serve(head)
        return handler.wfile.getvalue()

    def test_ranges_and_headers(self):
        token = self.select(self.first)
        path = '/media/' + token + '/video'
        response = self.request(path, [('Range','bytes=10-14')])
        self.assertIn(b'206', response)
        self.assertIn(b'Content-Range: bytes 10-14/', response)
        self.assertIn(b'Content-Type: video/mp4', response)
        self.assertTrue(response.endswith(b'AAAAA'))
        self.assertNotIn(b'Access-Control-Allow-Origin', response)
        self.assertTrue(self.request(path, [('Range','bytes=-3')], True).endswith(b'\r\n\r\n'))
        for value in ('bytes=9999999-', 'bytes=0-1,4-5', 'bytes=-0', 'items=1-2'):
            self.assertIn(b'416', self.request(path, [('Range',value)]))
        self.assertEqual(byte_range('bytes=-3', 10), (7, 9))

    def test_forbidden_routes_origins_and_duplicate_headers(self):
        token = self.select(self.first)
        path = '/media/' + token + '/video'
        for target in ('/etc/passwd', '/media/' + token + '/video?path=x',
                       '/media/' + '0'*64 + '/video', '/../app', '/app'):
            self.assertIn(b'403', self.request(target))
        for headers in ([('Host','evil.test')], [('Origin','null')],
                        [('Origin','http://evil.test')], [('Sec-Fetch-Site','cross-site')],
                        [('Range','bytes=0-1'),('Range','bytes=2-3')],
                        [('Origin','http://127.0.0.1:1234'),('Origin','http://127.0.0.1:1234')],
                        [('Transfer-Encoding','chunked')]):
            self.assertIn(b'403', self.request(path, headers))
        self.assertTrue(self.request('/app/' + 'a'*64).endswith(b'trusted'))

    def test_revoke_rotate_and_mutation(self):
        first = self.select(self.first)
        second = self.select(self.second, 'video/quicktime')
        with self.assertRaises(PermissionError): self.selection.read(first, 0, 1)
        self.assertEqual(self.selection.read(second, 0, 3), b'BBB')
        with self.assertRaises(ValueError): self.selection.read(second, 0, CHUNK+1)
        self.second.write_bytes(b'changed')
        with self.assertRaises(PermissionError): self.selection.read(second, 0, 1)
        self.assertIn(b'403', self.request('/media/' + second + '/video'))

    def test_sparse_bounded_reads_and_inflight_revocation(self):
        with self.first.open('r+b') as stream:
            stream.truncate(867 * 1024 * 1024)
        token = self.select(self.first)
        self.assertEqual(len(self.selection.read(token, 867*1024*1024-3, 3)), 3)
        real_read = self.selection.read
        count = []
        def read_then_revoke(*args):
            data = real_read(*args)
            count.append(len(data))
            self.selection.close()
            return data
        with patch.object(self.selection, 'read', side_effect=read_then_revoke):
            response = self.request('/media/' + token + '/video')
        self.assertEqual(count, [CHUNK])
        self.assertEqual(len(response.split(b'\r\n\r\n',1)[1]), CHUNK)

    def test_native_paths_and_bridge_dispatch(self):
        self.assertEqual(native_drop_path([self.first.as_uri()]), str(self.first))
        for value in ([], ['https://example.invalid/x'], ['file://remote/x'],
                      [self.first.as_uri(), self.second.as_uri()], ['file:///x?y']):
            self.assertIsNone(native_drop_path(value))
        for name in ('_select', '_native_clip_drop', '__class__', 'state.__globals__'):
            self.assertIsNone(bridge_message(json.dumps({'funcName':name,'params':['/x'], 'id':'test'})))
        event = {'funcName':'pywebviewEventHandler','id':'eventHandler','params':{
            'nodeId':'x','event':{'dataTransfer':{'files':[{'name':'x','pywebviewFullPath':'/forged'}]}}}}
        clean = bridge_message(json.dumps(event))
        self.assertNotIn('pywebviewFullPath', clean['params']['event']['dataTransfer']['files'][0])
        self.assertIsNotNone(bridge_message('{"funcName":"state","params":[],"id":"123"}'))

    def test_csp_exact_origin_without_frames(self):
        html = html_document('http://127.0.0.1:12345')
        self.assertIn("frame-src 'none'; media-src http://127.0.0.1:12345", html)
        self.assertNotIn('media-src http:;', html)
        with self.assertRaises(ValueError): html_document('http://evil.test:12345')

    def test_bridge_selection_lifecycle_and_no_dispatch(self):
        server = SimpleNamespace(selection=self.selection, origin='http://127.0.0.1:1234')
        dispatch = unittest.mock.Mock()
        bridge = Bridge(demo=True, dispatch=dispatch)
        bridge._clip_transport = ClipTransport(server)
        self.assertFalse(bridge._native_clip_drop(str(self.first)))
        bridge.clip_view(True)
        probe = SimpleNamespace(stdout=b'{"format":{"duration":"12"},"streams":[{"codec_type":"video"}]}')
        with patch('gemini_video.local_media.subprocess.run', return_value=probe):
            self.assertTrue(bridge._native_clip_drop(str(self.first)))
            a = bridge.media_state('clip')
            self.assertTrue(bridge.verify_media('clip', True, a['selection']))
            self.assertTrue(bridge._native_clip_drop(str(self.second)))
            b = bridge.media_state('clip')
        self.assertFalse(b['verified'])
        self.assertFalse(bridge.verify_media('clip', True, a['selection']))
        with self.assertRaises(PermissionError):
            self.selection.info(a['preview_url'].split('/')[-2])
        bridge.clip_view(False)
        with self.assertRaises(PermissionError):
            self.selection.info(b['preview_url'].split('/')[-2])
        self.assertIsNone(bridge.media_state('clip')['filename'])
        dispatch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
