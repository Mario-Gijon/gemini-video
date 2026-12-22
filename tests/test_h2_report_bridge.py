"""Dialog-only report imports and isolated, validated examples."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from gemini_video.web_bridge import Bridge
from gemini_video.report import semantic_dto

class ReportBridgeTests(unittest.TestCase):
    def test_examples_are_valid_and_detached(self):
        bridge = Bridge(demo=True)
        for kind in ('clip', 'partidos', 'jugador'):
            dto = bridge.report_fixture(kind)
            self.assertEqual(semantic_dto(dto['report']), {k:v for k,v in dto.items() if k != 'document_id'})
            dto['report']['sections'].clear()
            self.assertTrue(bridge.report_fixture(kind)['report']['sections'])
        self.assertIsNone(bridge.report_fixture('../clip'))

    def test_native_selection_and_rejections(self):
        bridge = Bridge(demo=True)
        class Window:
            selection = None
            def create_file_dialog(self, *args, **kwargs): return self.selection
        window = Window(); bridge._attach(window)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'report.json'
            path.write_text(json.dumps({'version':1, 'sections':[{'id':'s','kind':'clip','source_text':'<img src=x>','partial':False}]}))
            window.selection = [str(path)]
            with patch.dict('sys.modules', {'webview': __import__('webview')}):
                result = bridge.choose_report('clip')
                self.assertEqual(result['report']['sections'][0]['kind'], 'clip')
                self.assertIn('error', bridge.choose_report('jugador'))
                path.write_text('{"version":1,"version":1,"sections":[]}')
                self.assertIn('error', bridge.choose_report('clip'))
                window.selection = None
                self.assertTrue(bridge.choose_report('clip')['cancelled'])
                window.selection = ['relative.json']
                self.assertIn('error', bridge.choose_report('clip'))
                self.assertIn('error', bridge.choose_report('/etc/passwd'))
