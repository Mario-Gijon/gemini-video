"""Text-only boundary checks using a client with no Files API."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from gemini_video.credentials import Credential
from gemini_video.export import metadata, save_result
from gemini_video.options import Options, effective_options, text_generation_arguments
from gemini_video.session import live_run
from gemini_video.ui_text import format_metrics
from gemini_video.worker import VideoWorker, WorkerError


class TextClient:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail
        self.closed = False
        self.models = NS(generate_content=self.generate)

    def generate(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            error = RuntimeError("private provider details FAKE_KEY_123456")
            error.code = 403
            raise error
        return NS(candidates=[NS(finish_reason="MAX_TOKENS", content=NS(parts=[
            NS(text="hidden", thought=True), NS(text="respuesta FAKE_KEY_123456", thought=False)
        ]))], usage_metadata=NS(prompt_token_count=12, candidates_token_count=4,
                                thoughts_token_count=2, total_token_count=18))

    def close(self):
        self.closed = True


class TextFlowTests(unittest.TestCase):
    def setUp(self):
        self.credential = Credential("FAKE_KEY_123456")

    def test_explicit_live_boundary_uses_one_generation_and_no_files(self):
        client = TextClient()
        events = []
        # Stale media values cannot reach a text request or its metadata.
        options = Options(mode="STATIC", fps=2, resolution="LOW", thinking="LOW", max_output_tokens=42)
        with patch("gemini_video.session.make_sdk_client", return_value=client) as factory, \
             patch("socket.socket.connect", side_effect=AssertionError):
            result = live_run(None, "instrucción privada", options, events.append, credential=self.credential)
        factory.assert_called_once_with(self.credential)
        self.assertTrue(client.closed)
        self.assertEqual(events, ["generating"])
        self.assertEqual(len(client.calls), 1)
        call = client.calls[0]
        self.assertEqual(call["model"], "gemini-helium")
        self.assertEqual(call["contents"], [{"role": "user", "parts": [{"text": "instrucción privada"}]}])
        self.assertEqual(call["config"], {"thinking_config": {"thinking_level": "LOW"},
            "service_tier": "standard", "max_output_tokens": 42,
            "http_options": {"timeout": 600000, "retry_options": {"attempts": 1}}})
        self.assertEqual(result.text, "respuesta [REDACTED]")
        self.assertTrue(result.partial)
        self.assertEqual(result.input_type, "text")
        self.assertIsNone(result.upload_seconds)
        self.assertIsNone(result.processing_seconds)
        self.assertEqual(result.usage["total_token_count"], 18)
        self.assertEqual(result.estimate.status, "unavailable")
        self.assertIsNone(result.estimate.as_dict()["estimated_usd"])
        self.assertIn("No aplicables", format_metrics(result))
        with TemporaryDirectory() as tmp:
            _, sidecar = save_result(Path(tmp), "texto", replace(result, project_label="Proyecto ficticio"), self.credential)
            data = json.loads(sidecar.read_text())
            self.assertEqual(data["project"], "Proyecto ficticio")
            self.assertEqual(data["input_type"], "text")
            self.assertEqual(set(data["options"]), {"model", "thinking_level", "service_tier", "max_output_tokens"})
            self.assertIsNone(data["seconds"]["upload"])
            self.assertIsNone(data["seconds"]["processing"])
            self.assertIsNone(data["cost_estimate"]["tariff"])
            self.assertNotIn("FAKE_KEY_123456", sidecar.read_text())
            self.assertNotIn("instrucción privada", sidecar.read_text())

    def test_failure_is_sanitized_and_never_retried(self):
        client = TextClient(fail=True)
        events = []
        with self.assertRaises(WorkerError) as caught:
            VideoWorker(client, self.credential).run(None, "test", progress=events.append)
        self.assertEqual(str(caught.exception), "access_rejected")
        self.assertFalse(caught.exception.cleanup_failed)
        self.assertEqual(events, ["generating"])
        self.assertEqual(len(client.calls), 1)
        client = TextClient()
        with self.assertRaises(WorkerError) as caught:
            VideoWorker(client, self.credential).run(None, " ")
        self.assertEqual(caught.exception.code, "invalid_input")
        with self.assertRaises(WorkerError) as caught:
            VideoWorker(client, self.credential).run(None, "test", Options(thinking="INVALID"))
        self.assertEqual(caught.exception.code, "invalid_options")
        self.assertEqual(client.calls, [])

    def test_text_options_are_independent_of_media(self):
        options = Options(mode="INVALID", resolution="INVALID", fps=float("nan"))
        self.assertEqual(set(effective_options(options, "text")), {"model", "thinking_level", "service_tier"})
        self.assertNotIn("media_resolution", text_generation_arguments(options, "test")["config"])
        for options in (Options(model="other"), Options(thinking="INVALID"), Options(max_output_tokens=True)):
            with self.assertRaises(ValueError):
                effective_options(options, "text")
        with self.assertRaises(ValueError):
            metadata(NS(input_type="other", usage={}, generation_seconds=0, total_seconds=0,
                        upload_seconds=0, processing_seconds=0, options=Options()))


if __name__ == "__main__":
    unittest.main()
