import json
import os
import tempfile
import threading
import time
import unittest
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path
from gemini_video.player_card import player_card, save_card
from gemini_video.report import report_prompt
from gemini_video.report_fixtures import fixture
from gemini_video.session import demo_run
from gemini_video.web_bridge import Bridge
from gemini_video.worker import WorkerError

IDENTITY = {'name':'<Alex & "Vega">', 'team':'', 'jersey':'', 'position':''}
OPTIONS = {'model':'gemini-helium','mode':'AGENTIC','thinking':'HIGH','resolution':'HIGH','fps':None}

class PlayerTests(unittest.TestCase):
    def test_card_is_valid_text_only_and_no_overwrite(self):
        report = fixture('jugador')['report']
        report['sections'][0]['attributes'][0]['justification'] = '<script>& test\ufffe'
        svg = player_card(report, IDENTITY)
        root = ET.fromstring(svg)
        self.assertNotIn('<script>', svg)
        self.assertIn('<Alex & "Vega">', ''.join(root.itertext()))
        self.assertNotIn('http://', svg.replace('http://www.w3.org/2000/svg', ''))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'card.svg'
            save_card(path, report, IDENTITY)
            with self.assertRaises(FileExistsError): save_card(path, report, IDENTITY)
            class FakeCredential:
                def redact(self, text): return text.replace('synthetic-secret', '[redacted]')
            with self.assertRaises(ValueError): save_card(Path(d)/'secret.svg', report, {**IDENTITY, 'name':'synthetic-secret'}, FakeCredential())
            self.assertFalse((Path(d)/'secret.svg').exists())
            self.assertEqual(path.read_text(), svg)
    def test_native_export_uses_selected_path_without_overwrite(self):
        bridge = Bridge(demo=True)
        class Window:
            def __init__(self, path): self.path = path
            def create_file_dialog(self, *args, **kwargs): return [str(self.path)]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'selected.svg'
            bridge._window = Window(path)
            self.assertTrue(bridge.save_player_card(fixture('jugador')['report'], IDENTITY)['saved'])
            self.assertEqual(ET.parse(path).getroot().tag, '{http://www.w3.org/2000/svg}svg')
            self.assertIn('error', bridge.save_player_card(fixture('jugador')['report'], IDENTITY))

    def test_manual_generation(self):
        calls, outcome = [], ['STOP']
        def dispatch(path, prompt, options, progress):
            calls.append(prompt)
            if outcome[0] == 'ERROR': raise WorkerError('generation_failed')
            result = demo_run(path, prompt, options, lambda _: None)
            return replace(result, text=json.dumps(fixture('jugador')['report']) if outcome[0] == 'STOP' else '{partial', finish_reason=outcome[0], partial=outcome[0] != 'STOP')
        bridge = Bridge(demo=True, dispatch=dispatch)
        bridge.profile_action('add', None, 'Synthetic'); bridge.profile_action('select', bridge.state()['profiles'][0]['id'])
        with tempfile.TemporaryFile() as video:
            bridge._media.fd = os.dup(video.fileno()); bridge._media.name, bridge._media.duration, bridge._media_section = 'synthetic.mov', 180, 'jugador'
            self.assertFalse(bridge.analyze_report('jugador', '', '', OPTIONS, None, {**IDENTITY, 'name':'  '}))
            for reason in ('STOP', 'MAX_TOKENS', 'ERROR'):
                outcome[0] = reason
                self.assertTrue(bridge.analyze_report('jugador', '', 'foco sintético', OPTIONS, None, IDENTITY))
                deadline = time.monotonic() + 4
                while bridge.report_result('jugador')['busy'] and time.monotonic() < deadline: time.sleep(.01)
                result = bridge.report_result('jugador')['result']
                self.assertEqual(result['filename'], 'synthetic.mov')
                if reason == 'ERROR': self.assertIn('error', result)
                elif reason == 'MAX_TOKENS': self.assertEqual(result['dto']['report']['sections'][0]['source_text'], '{partial')
                else: self.assertFalse(result['dto']['report']['sections'][0]['partial'])
            self.assertEqual(len(calls), 3)
            self.assertEqual(bridge._document_attempts['jugador'][0][0]['result']['focus'], 'foco sintético')
            self.assertEqual(bridge._document_attempts['jugador'][2][0]['focus'], 'foco sintético')
            self.assertIn('absence of negative', report_prompt('jugador', ''))
            bridge._media.close()
