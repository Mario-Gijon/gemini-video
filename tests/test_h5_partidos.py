"""One-half generation and raw imports, with an in-memory synthetic dispatcher."""
from dataclasses import replace
import json
import os
import tempfile
import threading
import time
import unittest
from gemini_video.report import import_text, report_prompt
from gemini_video.report_fixtures import fixture
from gemini_video.session import demo_run
from gemini_video.web_bridge import Bridge
from gemini_video.worker import WorkerError


class HalfTests(unittest.TestCase):
    def test_fixture_and_historical_raw(self):
        section = fixture('partidos')['report']['sections'][0]
        self.assertEqual(len(section['teams']), 2)
        self.assertTrue({'Gol', 'Córner', 'Falta'} <= {e['type'] for e in section['events']})
        self.assertTrue(any(len(e.get('participants', [])) > 1 for e in section['events']))
        self.assertTrue(all(f.get('evidence_ids') for f in section['findings']))
        raw = '# Informe parcial\nÚltimo reloj visible: 46:13\n'
        imported = import_text(raw, 'partidos', partial=True)['sections'][0]
        self.assertEqual(imported['source_text'], raw)
        self.assertTrue(imported['partial'])
        self.assertNotIn('events', imported)
        self.assertIn('never a full match', report_prompt('partidos', 'Segunda mitad'))

    def test_half_single_flight_and_results(self):
        gate = threading.Event()
        calls, outcome = [], ['STOP']
        def dispatch(path, prompt, options, progress):
            calls.append(prompt)
            gate.wait(2)
            if outcome[0] == 'ERROR': raise WorkerError('generation_failed')
            result = demo_run(path, prompt, options, lambda _: None)
            return replace(result, text=json.dumps(fixture('partidos')['report']) if outcome[0] == 'STOP' else '{"version":1,', finish_reason=outcome[0], partial=outcome[0] != 'STOP')
        bridge = Bridge(demo=True, dispatch=dispatch)
        bridge.profile_action('add', None, 'Sintético')
        bridge.profile_action('select', bridge.state()['profiles'][0]['id'])
        options = {'model':'gemini-helium','mode':'AGENTIC','thinking':'HIGH','resolution':'HIGH','fps':None}
        with tempfile.TemporaryFile() as video:
            bridge._media.fd = os.dup(video.fileno())
            bridge._media.name, bridge._media.duration, bridge._media_section = 'sintetico.mov', 2700, 'partidos'
            self.assertFalse(bridge.analyze_report('partidos', '', '', options))
            self.assertFalse(bridge.analyze_report('partidos', '', '', options, 'full'))
            for i, reason in enumerate(('STOP', 'MAX_TOKENS', 'ERROR')):
                outcome[0] = reason; gate.clear()
                self.assertTrue(bridge.analyze_report('partidos', 'equipos', 'foco', options, 'second'))
                self.assertFalse(bridge.analyze_report('partidos', '', '', options, 'first'))
                gate.set()
                deadline = time.monotonic() + 4
                while bridge.report_result('partidos')['busy'] and time.monotonic() < deadline: time.sleep(.01)
                result = bridge.report_result('partidos')['result']
                self.assertEqual(len(calls), i + 1)
                self.assertIn('Segunda mitad', calls[-1])
                self.assertIsNone(bridge.report_result('clip')['result'])
                if reason == 'ERROR': self.assertIn('error', result)
                else:
                    section = result['dto']['report']['sections'][0]
                    self.assertEqual(section['partial'], reason != 'STOP')
                    if reason == 'MAX_TOKENS': self.assertEqual(section['source_text'], '{"version":1,')
            bridge._media.close()
