from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest

from gemini_video.credentials import Credential
from gemini_video.export import ExportError, save_result
from gemini_video.metrics import extract_usage, estimate_cost
from gemini_video.options import Options
from gemini_video.worker import Result


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.key = Credential("FAKE_KEY_123456")
        usage = extract_usage({"candidates_token_count": 3, "thoughts_token_count": 4})
        self.result = Result("verbatim\n", "MAX_TOKENS", True, Options(), usage,
                             estimate_cost(usage, "gemini-helium", "AGENTIC"),
                             3, 5, 1, 1, False)

    def test_pair_and_no_overwrite(self):
        txt, sidecar = save_result(self.directory, "trial_A", self.result, self.key)
        self.assertEqual(txt.read_text(), "verbatim\n")
        metadata = json.loads(sidecar.read_text())
        self.assertTrue(metadata["partial"])
        self.assertEqual(metadata["options"]["media_processing"], "AGENTIC")
        self.assertEqual(metadata["cost_estimate"]["status"], "partial")
        self.assertNotIn("prompt", metadata)
        self.assertNotIn(self.key.sdk_value(), sidecar.read_text())
        with self.assertRaises(ExportError):
            save_result(self.directory, "trial_A", replace(self.result, text="new"), self.key)
        self.assertEqual(txt.read_text(), "verbatim\n")
        save_result(self.directory, "trial_A", replace(self.result, text="new"), self.key, overwrite=True)
        self.assertEqual(txt.read_text(), "new")
        self.assertEqual(len(list(self.directory.iterdir())), 2)

    def test_reject_key_and_unsafe_name(self):
        with self.assertRaises(ExportError):
            save_result(self.directory, "trial", replace(self.result, text=self.key.sdk_value()), self.key)
        with self.assertRaises(ExportError):
            save_result(self.directory, "../escape", self.result, self.key)
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_symlink_not_overwritten(self):
        target = self.directory / "target"
        target.write_text("safe")
        (self.directory / "trial.txt").symlink_to(target)
        with self.assertRaises(ExportError):
            save_result(self.directory, "trial", self.result, self.key, overwrite=True)
        self.assertEqual(target.read_text(), "safe")

    def test_markdown_and_unicode_name(self):
        md, sidecar = save_result(self.directory, "Vídeo de prueba", self.result, extension="md")
        self.assertEqual(md.name, "Vídeo de prueba.md")
        self.assertEqual(sidecar.name, "Vídeo de prueba.json")
