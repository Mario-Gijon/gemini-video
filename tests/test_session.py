import queue
import threading
import unittest
from unittest.mock import patch

from gemini_video.options import Options
from gemini_video.session import Session, demo_run
from gemini_video.worker import WorkerError


class SessionTests(unittest.TestCase):
    def test_single_flight_and_main_thread_delivery(self):
        events = queue.Queue()
        release = threading.Event()
        started = threading.Event()
        seen = []
        main_thread = threading.get_ident()
        def dispatch(path, prompt, options, progress):
            self.assertNotEqual(threading.get_ident(), main_thread)
            started.set()
            progress("uploading")
            progress("untrusted")
            release.wait(2)
            return "result"
        def schedule(callback, *args):
            events.put((callback, args))
        session = Session(dispatch, schedule, lambda stage: seen.append(stage),
                          lambda result, error: seen.append((result, error)))
        self.assertTrue(session.start("file", "prompt", Options()))
        self.assertTrue(started.wait(2))
        self.assertFalse(session.start("file", "prompt", Options()))
        release.set()
        while session.busy:
            callback, args = events.get(timeout=3)
            callback(*args)
        self.assertEqual(seen, ["uploading", ("result", None)])

    def test_errors_are_sanitized(self):
        for error, expected in [(WorkerError("upload_failed", True), ("upload_failed", True)),
                                (RuntimeError("private"), ("worker_failed", False))]:
            events = queue.Queue()
            seen = []
            def dispatch(*args):
                raise error
            session = Session(dispatch, lambda cb, *args: events.put((cb, args)),
                              lambda stage: None, lambda result, failure: seen.append(failure))
            session.start("file", "prompt", Options())
            callback, args = events.get(timeout=3)
            callback(*args)
            self.assertEqual(seen, [expected])

    def test_demo_never_touches_live_boundary(self):
        with patch("gemini_video.session.make_sdk_client", side_effect=AssertionError), \
             patch("gemini_video.session.CredentialStore", side_effect=AssertionError), \
             patch("socket.socket.connect", side_effect=AssertionError), \
             patch("gemini_video.session.time.sleep"):
            stages = []
            result = demo_run("unused", "unused", Options(mode="STATIC", fps=2), stages.append)
        self.assertEqual(stages, ["uploading", "processing", "generating"])
        self.assertEqual(result.options.fps, 2)
        self.assertIn("simulado", result.text)
