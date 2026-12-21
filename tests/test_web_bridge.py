"""Offline checks for the webview boundary."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import patch

from gemini_video.web_bridge import Bridge, parse_options, video_path
from gemini_video.session import demo_run

OPTIONS = dict(model="gemini-helium", mode="AGENTIC", thinking="HIGH", resolution="HIGH", fps=None)
TEXT_OPTIONS = dict(model="gemini-helium", thinking="HIGH")


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.video = Path(self.temp.name) / "vídeo.mp4"
        self.video.write_bytes(b"fixture")

    def test_only_native_selection_and_single_file_drop(self):
        bridge = Bridge(demo=True)
        self.assertIsNone(video_path("relative.mp4"))
        self.assertIsNone(video_path(str(self.video.parent)))
        bridge._drop({"dataTransfer": {"files": [{"name": "vídeo.mp4"}]}})
        self.assertIsNone(bridge.state()["filename"])
        bridge._drop({"dataTransfer": {"files": [{"pywebviewFullPath": str(self.video)}]}})
        self.assertEqual(bridge.state()["filename"], self.video.name)
        self.assertNotIn(str(self.video), repr(bridge.state()))
        bridge._drop({"dataTransfer": {"files": [{}, {}]}})
        self.assertEqual(bridge.state()["filename"], self.video.name)

    def test_options_are_validated_in_python(self):
        self.assertIsNone(parse_options(OPTIONS).fps)
        for data in ({**OPTIONS, "fps": 2}, {**OPTIONS, "mode": "STATIC", "fps": float("nan")},
                     {**OPTIONS, "mode": "STATIC", "fps": True}, {**OPTIONS, "path": "/tmp/x"},
                     {**OPTIONS, "model": "other"}):
            with self.assertRaises((ValueError, TypeError)):
                parse_options(data)
        self.assertEqual(parse_options({**OPTIONS, "mode": "STATIC", "fps": 2}).fps, 2)

    def test_text_requires_project_and_explicit_video_removal(self):
        release = Event()
        calls = []
        def dispatch(path, prompt, options, progress):
            calls.append((path, prompt, options))
            release.wait(5)
            return demo_run(path, prompt, options, progress)
        bridge = Bridge(demo=True, dispatch=dispatch)
        self.assertFalse(bridge.analyze("texto", TEXT_OPTIONS))
        bridge.profile_action('add', name='Proyecto uno')
        bridge.profile_action('add', name='Proyecto dos')
        first, second = [p['id'] for p in bridge.state()['profiles']]
        bridge.profile_action('select', first)
        self.assertFalse(bridge.analyze("  ", TEXT_OPTIONS))
        self.assertFalse(bridge.analyze("texto", OPTIONS))
        bridge._select(str(self.video))
        self.assertFalse(bridge.analyze("texto", TEXT_OPTIONS))
        self.assertTrue(bridge.remove_video())
        self.assertIsNone(bridge.state()['filename'])
        self.assertFalse(bridge.remove_video())
        self.assertTrue(bridge.analyze("texto", TEXT_OPTIONS))
        self.assertFalse(bridge.remove_video())
        self.assertFalse(bridge.analyze("duplicado", TEXT_OPTIONS))
        bridge.profile_action('select', second)
        release.set()
        deadline = time.monotonic() + 5
        while bridge.state()['busy'] and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(len(calls), 1)
        self.assertIsNone(calls[0][0])
        self.assertEqual(bridge._result.project_label, 'Proyecto uno')
        self.assertEqual(bridge._result.input_type, 'text')
        self.assertIn('No aplicables', bridge.state()['result']['metrics'])
        self.assertNotIn(str(self.video), repr(bridge.state()))

    def test_demo_single_flight_and_partial(self):
        release = Event()
        def dispatch(*args):
            release.wait(5)
            return replace(demo_run(*args), partial=True, finish_reason="MAX_TOKENS")
        with patch("gemini_video.web_bridge.CredentialStore", side_effect=AssertionError):
            bridge = Bridge(demo=True, dispatch=dispatch)
            self.assertFalse(bridge.save_access("FAKE"))
            self.assertFalse(bridge.analyze("test", OPTIONS))
            bridge._select(str(self.video))
            self.assertTrue(bridge.profile_action('add', name='Ejemplo'))
            ident = bridge.state()['profiles'][0]['id']
            self.assertTrue(bridge.profile_action('select', ident))
            self.assertTrue(bridge.analyze("test", OPTIONS))
            self.assertFalse(bridge.analyze("test", OPTIONS))
            release.set()
            deadline = time.monotonic() + 5
            while bridge.state()["busy"] and time.monotonic() < deadline:
                time.sleep(.02)
            result = bridge.state()["result"]
            self.assertTrue(result["partial"])
            self.assertIn("Estimación parcial", result["metrics"])

    def test_no_save_or_copy_without_result(self):
        bridge = Bridge(demo=True)
        self.assertFalse(bridge.save_result())
        self.assertFalse(bridge.copy_result())

    def test_native_save_confirmation_and_sidecar(self):
        bridge = Bridge(demo=True)
        from gemini_video.options import Options
        with patch("gemini_video.session.time.sleep"):
            bridge._result = demo_run(self.video, "fixture", Options(), lambda stage: None)
        target = self.video.parent / "salida.md"
        class Dialog:
            confirmed = False
            def create_file_dialog(self, *args, **kwargs):
                return (str(target),)
            def create_confirmation_dialog(self, *args):
                return self.confirmed
        dialog = Dialog()
        bridge._attach(dialog)
        self.assertTrue(bridge.save_result())
        self.assertTrue(target.with_suffix(".json").is_file())
        target.write_text("original")
        self.assertFalse(bridge.save_result())
        self.assertEqual(target.read_text(), "original")
        dialog.confirmed = True
        self.assertTrue(bridge.save_result())
        self.assertIn("simulado", target.read_text())

    def test_access_uses_only_injected_store(self):
        from gemini_video.profiles import ProfileStore
        store = ProfileStore(Path(self.temp.name))
        bridge = Bridge(store=store, dispatch=lambda *args: None)
        self.assertFalse(bridge.state()["configured"])
        self.assertFalse(bridge.save_access("FAKE_TEST_KEY"))
        self.assertTrue(bridge.profile_action("add", name="Proyecto", key="FAKE_TEST_KEY"))
        ident = bridge.state()["profiles"][0]["id"]
        self.assertTrue(bridge.profile_action("select", ident))
        self.assertTrue(bridge.state()["configured"])
        self.assertNotIn("FAKE_TEST_KEY", repr(bridge.state()))
