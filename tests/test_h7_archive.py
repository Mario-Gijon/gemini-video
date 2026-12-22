import copy
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from gemini_video.archive import decode_archive, encode_archive, open_archive, save_archive, validate_archive, MAX_BYTES
from gemini_video.export import metadata
from gemini_video.options import Options
from gemini_video.report import ReportError
from gemini_video.session import demo_run
from gemini_video.web_bridge import Bridge


def example(kind='partidos', partial=False):
    with patch('gemini_video.session.time.sleep'):
        result = demo_run(Path('demo.mp4'), '', Options(), lambda _: None)
    result = replace(result, project_label='Synthetic', finish_reason='MAX_TOKENS' if partial else 'STOP', partial=partial)
    return {'format':'gemini-video-result', 'version':1,
            'report':{'version':1, 'sections':[{'id':'one', 'kind':kind, 'source_text':'{raw partial' if partial else 'raw response', 'partial':partial}]},
            'provenance':{'created_at':'2026-12-22T12:00:00+00:00', 'source_basename':'demo.mp4', 'source_mtime':'2026-12-20T12:00:00+00:00', 'half':'first' if kind == 'partidos' else None,
                          'identity':{'name':'Alex', 'team':'A', 'jersey':'7', 'position':''} if kind == 'jugador' else None, 'metadata':metadata(result)}}


class ArchiveTests(unittest.TestCase):
    def test_roundtrip_partial_and_exclusive_publication(self):
        value = example(partial=True)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'result.json'
            save_archive(path, value)
            self.assertEqual(open_archive(path), value)
            before = path.read_bytes()
            with self.assertRaises(FileExistsError): save_archive(path, example())
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(Path(d).iterdir()), [path])

    def test_hostile_and_inconsistent_data(self):
        for mutate in (
            lambda a:a.update(version=2),
            lambda a:a['provenance'].update(source_basename='../video.mp4'),
            lambda a:a['provenance'].update(half='second' if a['report']['sections'][0]['kind'] != 'partidos' else 'full'),
            lambda a:a['provenance']['metadata']['options'].update(fps=2),
            lambda a:a['provenance']['metadata']['cost_estimate'].update(estimated_usd='0'),
            lambda a:a['report']['sections'][0].update(partial=False),
        ):
            item = example(partial=True); mutate(item)
            with self.assertRaises((ReportError, ValueError, TypeError)): validate_archive(item)
        for data in (b'{"version":1,"version":1}', b'\xff', b'x'*(MAX_BYTES+1)):
            with self.assertRaises(ReportError): decode_archive(data)

    def test_identity_and_secret(self):
        a = example('jugador'); self.assertEqual(decode_archive(encode_archive(a)), a)
        b = copy.deepcopy(a); b['provenance']['identity']['name'] = ''
        with self.assertRaises(ReportError): validate_archive(b)
        class Credential:
            def redact(self, text): return text.replace('Synthetic', '[redacted]')
        with self.assertRaises(ReportError): encode_archive(a, Credential())

    def test_bridge_dialog_never_accepts_renderer_path_or_other_kind(self):
        bridge = Bridge(demo=True)
        class Window:
            def __init__(self, path): self.path = path
            def create_file_dialog(self, *args, **kwargs): return [str(self.path)]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'selected.json'; bridge._window = Window(path)
            bridge._saved_attempts['partidos'] = [(example(), None), (example(partial=True), None)]
            self.assertTrue(bridge.save_attempt('partidos', 1)['saved'])
            self.assertTrue(open_archive(path)['report']['sections'][0]['partial'])
            self.assertIn('error', bridge.save_attempt('partidos', 0))
            self.assertIn('error', bridge.save_attempt('partidos', str(path)))
            self.assertIn('error', bridge.open_saved_result('jugador'))
            self.assertEqual(bridge.open_saved_result('partidos')['document']['current']['result'], example(partial=True))

class DocumentTests(unittest.TestCase):
    def test_import_example_bundle_and_v1(self):
        from gemini_video.archive import validate_document
        from gemini_video.report_fixtures import fixture
        archive = example('jugador', partial=True)
        for origin in ('imported', 'example'):
            report = fixture('jugador')['report']
            doc = {'format':'gemini-video-document', 'version':1, 'current':{'origin':origin, 'report':report, 'result':None}, 'attempts':[{'result':archive,'error':None,'request':None}]}
            self.assertEqual(decode_archive(encode_archive(doc)), doc)
            bad = copy.deepcopy(doc); bad['current']['result'] = archive
            with self.assertRaises(ReportError): validate_document(bad)
            bad = copy.deepcopy(doc); bad['attempts'][0]['result'] = example('partidos')
            with self.assertRaises(ReportError): validate_document(bad)
        self.assertEqual(decode_archive(encode_archive(archive)), archive)

    def test_historical_tariff_is_retained_and_unknown_fields_rejected(self):
        a = copy.deepcopy(example())
        a['provenance']['metadata']['cost_estimate']['tariff']['snapshot_date'] = '2000-01-01'
        self.assertEqual(decode_archive(encode_archive(a)), a)
        bad = copy.deepcopy(a); bad['provenance']['metadata']['cost_estimate']['tariff']['unknown'] = 'x'
        with self.assertRaises(ReportError): encode_archive(bad)

    def test_focus_roundtrip_and_credential_scan(self):
        a = example('jugador'); a['focus'] = 'foco sintético'
        self.assertEqual(decode_archive(encode_archive(a))['focus'], 'foco sintético')
        old = example('jugador'); self.assertNotIn('focus', decode_archive(encode_archive(old)))
        for invalid in (None, 'x' * 20001, '\x00'):
            bad = copy.deepcopy(a); bad['focus'] = invalid
            with self.assertRaises(ReportError): encode_archive(bad)
        class Credential:
            def redact(self, text): return text.replace('foco sintético','[redacted]')
        with self.assertRaises(ReportError): encode_archive(a, Credential())

    def test_native_document_save_open_no_overwrite_and_credential(self):
        from gemini_video.report_fixtures import fixture
        b = Bridge(demo=True)
        class Window:
            def __init__(self, path): self.path = path
            def create_file_dialog(self, *args, **kwargs): return [str(self.path)]
        report = fixture('jugador')['report']
        token = b._register_document('jugador', {'origin':'imported','report':report,'result':None})
        archive = example('jugador', partial=True)
        b._document_attempts['jugador'] = [({'result':archive,'error':None,'request':None}, None)]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'document.json'; b._window = Window(path)
            self.assertTrue(b.save_document('jugador', token, [0])['saved'])
            self.assertIn('error', b.save_document('jugador', token, [0]))
            opened = b.open_saved_result('jugador')
            self.assertEqual(opened['document']['current']['origin'], 'imported')
            self.assertEqual(opened['document']['attempts'][0]['result'], archive)
            self.assertIn('error', b.open_saved_result('partidos'))
            class Credential:
                def redact(self, text): return text.replace('Synthetic', '[redacted]')
            b._document_attempts['jugador'][0] = (b._document_attempts['jugador'][0][0], Credential())
            b._window.path = Path(d)/'secret.json'
            self.assertIn('error', b.save_document('jugador', token, [0]))
            self.assertFalse(b._window.path.exists())
