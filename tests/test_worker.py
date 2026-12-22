from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace as NS

from gemini_video.credentials import Credential
from gemini_video.options import Options
from gemini_video.worker import VideoWorker, WorkerError


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeClient:
    def __init__(self, clock, states=("PROCESSING", "ACTIVE"), reason="STOP", fail=None):
        self.clock = clock
        self.states = iter(states)
        self.reason = reason
        self.fail = fail
        self.calls = []
        self.files = NS(upload=self.upload, get=self.get, delete=self.delete)
        self.models = NS(generate_content=self.generate)

    def file(self):
        return NS(name="files/test_1", state=next(self.states), uri="fake-private-uri", mime_type="video/mp4")

    def upload(self, **kwargs):
        self.calls.append(("upload", kwargs))
        self.clock.now += 1
        if self.fail == "upload":
            raise RuntimeError("sensitive exception")
        return self.file()

    def get(self, **kwargs):
        self.calls.append(("get", kwargs))
        return self.file()

    def delete(self, **kwargs):
        self.calls.append(("delete", kwargs))
        self.clock.now += 1
        if self.fail in {"delete", "both"}:
            raise RuntimeError("sensitive exception")

    def generate(self, **kwargs):
        self.calls.append(("generate", kwargs))
        self.clock.now += 3
        if self.fail in {"generate", "both"}:
            raise RuntimeError("sensitive exception")
        return NS(candidates=[NS(finish_reason=self.reason, content=NS(parts=[
            NS(text="private thought", thought=True),
            NS(text="answer FAKE_KEY_123456 fake-private-uri", thought=False)]))],
            usage_metadata=NS(candidates_token_count=10, thoughts_token_count=5))


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "video.mp4"
        self.path.write_bytes(b"fake")
        self.clock = FakeClock()
        self.credential = Credential("FAKE_KEY_123456")

    def worker(self, client, **kwargs):
        return VideoWorker(client, self.credential, clock=self.clock.clock, sleep=self.clock.sleep, **kwargs)

    def test_processing_partial_and_redaction(self):
        client = FakeClient(self.clock, reason="MAX_TOKENS")
        events = []
        result = self.worker(client).run(self.path, "free prompt", progress=events.append)
        self.assertEqual([name for name, _ in client.calls], ["upload", "get", "generate", "delete"])
        self.assertEqual(events, ["uploading", "processing", "generating"])
        self.assertTrue(result.partial)
        self.assertEqual(result.text, "answer [REDACTED] [REDACTED]")
        self.assertEqual(result.generation_seconds, 3)
        self.assertEqual(result.total_seconds, 7)
        self.assertEqual(result.processing_seconds, 2)
        self.assertEqual(result.estimate.status, "partial")
        args = client.calls[2][1]
        self.assertEqual(args["contents"][0]["parts"][1], {"text": "free prompt"})
        self.assertNotIn("video_metadata", args["contents"][0]["parts"][0])

    def test_failure_cleanup_and_sanitization(self):
        client = FakeClient(self.clock, states=("ACTIVE",), fail="both")
        with self.assertRaises(WorkerError) as caught:
            self.worker(client).run(self.path, "private prompt")
        self.assertEqual(str(caught.exception), "generation_failed")
        self.assertTrue(caught.exception.cleanup_failed)
        self.assertNotIn("sensitive", str(caught.exception))
        self.assertEqual([n for n, _ in client.calls], ["upload", "generate", "delete"])

    def test_upload_failure_no_delete(self):
        client = FakeClient(self.clock, fail="upload")
        with self.assertRaises(WorkerError) as caught:
            self.worker(client).run(self.path, "prompt")
        self.assertEqual(caught.exception.code, "upload_failed")
        self.assertEqual(len(client.calls), 1)

    def test_access_error_is_reported_without_provider_details(self):
        client = FakeClient(self.clock)
        def rejected(**_):
            error = RuntimeError("private credential")
            error.code = 400
            error.details = {"error": {"details": [{"reason": "API_KEY_INVALID", "private": "do not show"}]}}
            raise error
        client.files.upload = rejected
        with self.assertRaises(WorkerError) as caught:
            self.worker(client).run(self.path, "prompt")
        self.assertEqual(str(caught.exception), "invalid_key")

    def test_auth_status_is_sanitized(self):
        for status in (401, 403):
            client = FakeClient(self.clock)
            def rejected(**_):
                error = RuntimeError("private provider details")
                error.code = status
                raise error
            client.files.upload = rejected
            with self.assertRaises(WorkerError) as caught:
                self.worker(client).run(self.path, "prompt")
            self.assertEqual(str(caught.exception), "authentication" if status == 401 else "permission")

    def test_timeout_and_failed_state_cleanup(self):
        client = FakeClient(self.clock, states=("PROCESSING", "PROCESSING"))
        with self.assertRaises(WorkerError) as caught:
            self.worker(client, processing_timeout=3, poll_interval=2).run(self.path, "prompt")
        self.assertEqual(caught.exception.code, "processing_timeout")
        self.assertEqual(client.calls[-1][0], "delete")
        client = FakeClient(self.clock, states=("FAILED",))
        with self.assertRaises(WorkerError) as caught:
            self.worker(client).run(self.path, "prompt")
        self.assertEqual(caught.exception.code, "file_processing_failed")
        self.assertEqual(client.calls[-1][0], "delete")

    def test_cleanup_warning_on_success(self):
        client = FakeClient(self.clock, states=("ACTIVE",), fail="delete")
        result = self.worker(client).run(self.path, "prompt")
        self.assertTrue(result.cleanup_failed)

    def test_validation_before_upload(self):
        client = FakeClient(self.clock)
        with self.assertRaises(WorkerError):
            self.worker(client).run(self.path, "prompt", Options(fps=2))
        with self.assertRaises(WorkerError):
            self.worker(client).run(self.path, " ")
        self.assertEqual(client.calls, [])
