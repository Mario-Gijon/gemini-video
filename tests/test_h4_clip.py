"""Synthetic single-flight Clips generation; no SDK or network."""
from dataclasses import replace
import json
import os
import tempfile
import threading
import time
import unittest
from gemini_video.report import report_prompt
from gemini_video.report_fixtures import fixture
from gemini_video.session import demo_run
from gemini_video.web_bridge import Bridge
from gemini_video.worker import WorkerError

class ClipTests(unittest.TestCase):
    def test_synthetic_fixture_and_prompt(self):
        section = fixture('clip')['report']['sections'][0]
        self.assertEqual((len(section['events']), len(section['teams']), len(section['players'])), (71, 2, 18))
        self.assertTrue(any(p.get('unknown') for e in section['events'] for p in e['participants']))
        self.assertIn('Do not infer coordinates', report_prompt('clip', '', ''))

    def test_one_dispatch_stop_partial_error_and_busy(self):
        gate = threading.Event()
        calls = []
        outcome = ['STOP']
        def dispatch(path, prompt, options, progress):
            calls.append((path, prompt))
            gate.wait(2)
            if outcome[0] == 'ERROR': raise WorkerError('generation_failed')
            result = demo_run(path, prompt, options, lambda _: None)
            text = json.dumps(fixture('clip')['report']) if outcome[0] == 'STOP' else '{"version":1,'
            return replace(result, text=text, finish_reason=outcome[0], partial=outcome[0] != 'STOP')
        bridge = Bridge(demo=True, dispatch=dispatch)
        bridge.profile_action('add', None, 'Sintético')
        ident = bridge.state()['profiles'][0]['id']
        bridge.profile_action('select', ident)
        options = {'model':'gemini-helium','mode':'AGENTIC','thinking':'HIGH','resolution':'HIGH','fps':None}
        with tempfile.TemporaryFile() as video:
            video.write(b'synthetic video fixture'); video.flush()
            bridge._media.fd = os.dup(video.fileno())
            bridge._media.name, bridge._media.duration, bridge._media_section = 'sintetico.mp4', 180, 'clip'
            from gemini_video.local_media import source_digest
            bridge._clip_source = source_digest(bridge._media.fd)
            bridge._clip_selection = 'synthetic-selection'
            for reason in ('STOP', 'MAX_TOKENS', 'ERROR'):
                outcome[0] = reason; gate.clear()
                self.assertTrue(bridge.analyze_clip('contexto', 'foco', options))
                self.assertFalse(bridge.analyze_clip('contexto', 'foco', options))
                gate.set()
                deadline = time.monotonic() + 4
                while bridge.clip_result()['busy'] and time.monotonic() < deadline: time.sleep(.01)
                result = bridge.clip_result()['result']
                if reason == 'ERROR': self.assertIn('error', result)
                else:
                    section = result['dto']['report']['sections'][0]
                    self.assertEqual(section['partial'], reason != 'STOP')
                    if reason == 'MAX_TOKENS': self.assertEqual(section['source_text'], '{"version":1,')
                    else: self.assertEqual(len(section['events']), 71)
                self.assertEqual(len(calls), ('STOP', 'MAX_TOKENS', 'ERROR').index(reason) + 1)
            bridge._media.close()

    def test_generated_legacy_and_invalid_native_are_never_promoted(self):
        from gemini_video.report import ingest_generated_result, ReportError
        from gemini_video.options import Options
        result = demo_run(None, 'synthetic', Options(), lambda _: None)
        legacy = '{"events":[{"time_s":1,"type":"Pase"}]}'
        section = ingest_generated_result(replace(result, text=legacy), 'clip')['sections'][0]
        self.assertEqual(section['source_text'], legacy)
        self.assertNotIn('events', section)
        malformed = '{"version":1,"sections":[{"id":"s","kind":"clip","source_text":"","partial":false,"events":[{"id":"e","time_s":999,"type":"Pase"}]}]}'
        with self.assertRaises(ReportError):
            ingest_generated_result(replace(result, text=malformed), 'clip', duration_s=5)

    def test_selected_descriptor_upload_mime_and_identity_with_sdk_transport(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import httpx2 as http
        from google import genai
        from gemini_video.local_media import LocalMedia
        from gemini_video.credentials import Credential
        from gemini_video.options import Options
        from gemini_video.worker import VideoWorker
        for suffix, mime in (('.mp4', 'video/mp4'), ('.mov', 'video/quicktime'), ('.m4v', 'video/x-m4v')):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, 'synthetic' + suffix)
                with open(path, 'wb') as stream: stream.write(b'synthetic-source')
                media = LocalMedia()
                media.fd = os.open(path, os.O_RDONLY)
                media.name, media.duration = os.path.basename(path), 10
                source = media.duplicate_for_upload()
                os.unlink(path)
                with open(path, 'wb') as stream: stream.write(b'replacement')
                seen = []
                def handle(request):
                    seen.append((request.headers, request.read()))
                    if len(seen) == 1:
                        return http.Response(200, headers={'x-goog-upload-url':'https://synthetic.invalid/upload'})
                    return http.Response(200, headers={'x-goog-upload-status':'final'}, json={'file': {'name':'files/test', 'state':'ACTIVE', 'uri':'fake-uri', 'mimeType':mime}})
                with patch('socket.socket.connect', side_effect=AssertionError('Network forbidden')):
                    client = genai.Client(api_key='synthetic-key', http_options={'client_args':{'transport':http.MockTransport(handle), 'trust_env':False}})
                    files = SimpleNamespace(upload=client.files.upload, delete=lambda **_: None)
                    models = SimpleNamespace(generate_content=lambda **_: SimpleNamespace(candidates=[SimpleNamespace(finish_reason='STOP', content=SimpleNamespace(parts=[SimpleNamespace(text='synthetic')]))]))
                    try:
                        VideoWorker(SimpleNamespace(files=files, models=models), Credential('synthetic-key')).run(source, 'synthetic', Options())
                    finally:
                        client.close(); source.close(); media.close()
                self.assertEqual(len(seen), 2)
                self.assertEqual(seen[0][0]['x-goog-upload-header-content-type'], mime)
                self.assertEqual(seen[1][1], b'synthetic-source')
                with self.assertRaises(OSError): os.fstat(source.fd if source.fd is not None else -1)
