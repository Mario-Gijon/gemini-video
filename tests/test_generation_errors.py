"""Offline SDK-shaped failures and single-dispatch cleanup."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch
import json

import httpx2 as http
from google.genai import errors

from gemini_video.credentials import Credential
from gemini_video.generation_errors import classify
from gemini_video.session import ErrorInfo
from gemini_video.ui_text import error_message
from gemini_video.worker import VideoWorker, WorkerError


def api_error(code, reason=None, status=None):
    data = {"code": code, "message": "SECRET /private/file https://example.invalid", "status": status,
            "details": [{"reason": reason, "metadata": {"secret": "SECRET"}}] if reason else []}
    return errors.APIError(code, {"error": data}, None)


class GenerationErrors(TestCase):
    def test_allowlisted_sdk_errors(self):
        cases = [(400, "API_KEY_INVALID", "invalid_key"), (400, None, "bad_request"),
                 (401, None, "authentication"), (403, None, "permission"),
                 (404, None, "not_found"), (429, "QUOTA_EXCEEDED", "quota"),
                 (429, "RATE_LIMIT_EXCEEDED", "rate_limit"), (429, None, "resource_exhausted"),
                 (503, None, "unavailable"), (503, "MODEL_OVERLOADED", "overload"),
                 (500, None, "service"), (504, None, "timeout")]
        for code, reason, expected in cases:
            with self.subTest(code=code, reason=reason):
                self.assertEqual(classify(api_error(code, reason)), expected)
        for exc, expected in [(http.ReadTimeout("SECRET"), "timeout"),
                              (http.ConnectError("SECRET"), "transport"),
                              (json.JSONDecodeError("SECRET", "", 0), "response"),
                              (RuntimeError("503 overload SECRET"), None)]:
            self.assertEqual(classify(exc), expected)

    def test_one_dispatch_cleanup_and_safe_stage(self):
        with TemporaryDirectory() as tmp, patch("socket.socket.connect", side_effect=AssertionError):
            path = Path(tmp) / "synthetic.mp4"
            path.write_bytes(b"synthetic")
            calls = []
            def upload(**kw):
                calls.append("upload")
                return NS(name="files/test", state="ACTIVE", uri="private-uri", mime_type="video/mp4")
            def generate(**kw):
                calls.append("generate")
                self.assertEqual(kw["config"]["http_options"]["retry_options"]["attempts"], 1)
                raise api_error(503)
            def delete(**kw):
                calls.append("delete")
                raise RuntimeError("SECRET")
            client = NS(files=NS(upload=upload, delete=delete), models=NS(generate_content=generate))
            with self.assertRaises(WorkerError) as caught:
                VideoWorker(client, Credential("SECRET")).run(path, "synthetic")
            exc = caught.exception
            self.assertEqual((exc.code, exc.stage, exc.cleanup_failed), ("unavailable", "generation", True))
            self.assertEqual(calls, ["upload", "generate", "delete"])
            message = error_message(ErrorInfo(exc.code, exc.cleanup_failed, exc.stage))
            self.assertIn("Generación", message)
            self.assertNotIn("SECRET", message + str(exc))
            self.assertNotIn("sobrecarga", message)

    def test_response_handling_failure(self):
        class Broken:
            @property
            def candidates(self):
                raise ValueError("SECRET")
        calls = []
        client = NS(models=NS(generate_content=lambda **kw: calls.append(1) or Broken()))
        with self.assertRaises(WorkerError) as caught:
            VideoWorker(client, Credential("SECRET")).run(None, "synthetic")
        self.assertEqual(caught.exception.stage, "response")
        self.assertEqual(len(calls), 1)

    def test_nested_details_and_decode_stage(self):
        exc = errors.APIError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
            "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo",
                         "reason": "RATE_LIMIT_EXCEEDED"}]}}, None)
        self.assertEqual(classify(exc), "rate_limit")
        client = NS(models=NS(generate_content=lambda **kw: (_ for _ in ()).throw(
            json.JSONDecodeError("SECRET", "", 0))))
        with self.assertRaises(WorkerError) as caught:
            VideoWorker(client, Credential("SECRET")).run(None, "synthetic")
        self.assertEqual((caught.exception.code, caught.exception.stage), ("response", "response"))
        client.models.generate_content = lambda **kw: NS(candidates=[])
        with self.assertRaises(WorkerError) as caught:
            VideoWorker(client, Credential("SECRET")).run(None, "synthetic")
        self.assertEqual((caught.exception.code, caught.exception.stage), ("response", "response"))
