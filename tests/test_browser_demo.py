"""Synthetic browser boundary checks without a listener or real credentials."""
import time
import unittest
from unittest.mock import patch

from gemini_video.browser_demo import DemoBridge, browser_document
from gemini_video.options import capabilities


class BrowserDemoTests(unittest.TestCase):
    def test_isolated_fixtures_and_options(self):
        with patch('gemini_video.web_bridge.CredentialStore', side_effect=AssertionError('store')), \
             patch('gemini_video.web_bridge.live_run', side_effect=AssertionError('live')):
            bridge = DemoBridge()
            self.assertFalse(bridge.select('/tmp/video.mp4', 'video/mp4'))
            self.assertFalse(bridge.select('video.mp4', 'application/octet-stream'))
            self.assertTrue(bridge.select('sintetico.mp4', 'video/mp4'))
            self.assertTrue(bridge.profile_action('add', name='Ejemplo ficticio'))
            self.assertTrue(bridge.profile_action('select', bridge.state()['profiles'][0]['id']))
            opts = {'model': capabilities()['model'], 'mode': 'AGENTIC', 'thinking': 'HIGH', 'resolution': 'HIGH', 'fps': 2}
            self.assertFalse(bridge.analyze('prompt', opts, 'success'))
            opts['fps'] = None
            for scenario in ('success', 'partial', 'error'):
                self.assertTrue(bridge.analyze('prompt', opts, scenario))
                limit = time.monotonic() + 3
                while bridge.state()['busy'] and time.monotonic() < limit:
                    time.sleep(.02)
                state = bridge.state()
                self.assertFalse(state['busy'])
                if scenario == 'error':
                    self.assertIsNone(state['result'])
                    self.assertIsNone(bridge.export())
                else:
                    self.assertEqual(state['result']['partial'], scenario == 'partial')
                    self.assertNotIn('video_metadata', bridge.export()['metadata']['options'])

    def test_browser_document_has_explicit_adapter_and_local_csp(self):
        document = browser_document().decode()
        self.assertIn('src="/adapter.js"', document)
        self.assertIn("connect-src 'self'", document)
        self.assertNotIn("'unsafe-eval'", document)


if __name__ == '__main__':
    unittest.main()
