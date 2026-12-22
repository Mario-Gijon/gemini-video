"""Offline GV-03 checks. All credentials, clients and media are synthetic."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, enumerate as threads
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch
import json
import time

from gemini_video.catalog import CatalogError, Entry, filter_models, list_models
from gemini_video.credentials import ProfileCredential
from gemini_video.export import metadata
from gemini_video.metrics import estimate_cost
from gemini_video.options import FLASH, MODEL, Options, effective_options, generation_arguments, text_generation_arguments
from gemini_video.profiles import ProfileStore
from gemini_video.session import demo_run
from gemini_video.web_bridge import Bridge, parse_options
from gemini_video.worker import VideoWorker


def wait_until(check):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(.01)
    raise AssertionError("Timed out")


def catalog_idle(bridge):
    wait_until(lambda: not bridge.state()["catalog"]["loading"])


def catalog_threads_done():
    wait_until(lambda: not any(t.name == "model-catalog" for t in threads()))


def model(name, actions=("generateContent",)):
    return NS(name="models/" + name, supported_actions=list(actions))


class CatalogTests(TestCase):
    def test_pager_filters_exact_actions_ids_and_known_incompatible(self):
        class Pages:
            def __iter__(self):
                yield model(MODEL)
                yield model("wrong-case", ("GenerateContent",))
                yield model("suffix", ("generateContentStream",))
                yield model("gemini-3.8-flash-tts")
                yield model("gemini-2.5-flash-image")
                yield model("secret-abc")
                yield NS(name="tunedModels/other", supported_actions=["generateContent"])
                yield model("../escape")
                yield model(FLASH)
                yield model(MODEL)
        class Client:
            def __init__(self):
                self.models = NS(list=self.list)
                self.closed = False
            def list(self, **kwargs):
                self.kwargs = kwargs
                return Pages()
            def close(self):
                self.closed = True
        client = Client()
        key = ProfileCredential("secret-abc")
        with patch("gemini_video.catalog.make_sdk_client", return_value=client) as factory, \
             patch("socket.socket.connect", side_effect=AssertionError):
            self.assertEqual(list_models(key), tuple(sorted((MODEL, FLASH))))
        factory.assert_called_once_with(key)
        self.assertTrue(client.closed)
        self.assertTrue(client.kwargs["config"]["query_base"])
        self.assertEqual(client.kwargs["config"]["http_options"]["retry_options"]["attempts"], 1)

    def test_later_page_failure_is_atomic_and_sanitized(self):
        def pages():
            yield model(MODEL)
            raise RuntimeError("secret-abc")
        client = NS(models=NS(list=lambda **_: pages()), close=lambda: None)
        with patch("gemini_video.catalog.make_sdk_client", return_value=client):
            with self.assertRaises(CatalogError) as caught:
                list_models(ProfileCredential("secret-abc"))
        self.assertEqual(str(caught.exception), "catalog_unavailable")
        self.assertIsNone(caught.exception.__cause__)

    def test_selection_and_empty_catalog(self):
        entry = Entry()
        entry.update((FLASH, MODEL, "other"))
        self.assertEqual(entry.selected, MODEL)
        self.assertTrue(entry.select("other"))
        entry.update((MODEL, "other"))
        self.assertEqual(entry.selected, "other")
        entry.update(("aaa", FLASH))
        self.assertEqual(entry.selected, FLASH)
        entry.update(("zebra", "apple"))
        self.assertEqual(entry.selected, "apple")
        entry.update(())
        self.assertIsNone(entry.selected)
        self.assertFalse(entry.select(MODEL))

    def test_model_controls_and_payloads(self):
        flash = parse_options({"model": FLASH}, "video", (FLASH,))
        video = generation_arguments(flash, "fixture-uri", "video/mp4", "prompt")
        self.assertEqual(video, {"model": FLASH, "contents": [{"role": "user", "parts": [
            {"file_data": {"file_uri": "fixture-uri", "mime_type": "video/mp4"}}, {"text": "prompt"}]}], "config": {}})
        self.assertEqual(text_generation_arguments(flash, "prompt")["config"], {})
        for extra in ({"thinking": "LOW"}, {"mode": "STATIC"}, {"fps": 2},
                      {"service_tier": "standard"}, {"max_output_tokens": 10}):
            with self.assertRaises(ValueError):
                parse_options({"model": FLASH, **extra}, "video", (FLASH,))
        unknown = parse_options({"model": "unknown-model"}, "text", ("unknown-model",))
        self.assertEqual(effective_options(unknown, "text"), {"model": "unknown-model"})
        with self.assertRaises(ValueError):
            effective_options(unknown, "video")
        with self.assertRaises(ValueError):
            parse_options({"model": "unknown-model"}, "video", ("unknown-model",))
        with self.assertRaises(ValueError):
            effective_options(Options(max_output_tokens=65537))
        estimate = estimate_cost({"candidates_token_count": 10, "thoughts_token_count": 5}, FLASH, None)
        self.assertEqual(estimate.status, "unavailable")
        self.assertIsNone(estimate.as_dict()["tariff"])

    def test_sdk_serialization_without_client(self):
        with patch("google.genai.Client", side_effect=AssertionError), \
             patch("socket.socket.connect", side_effect=AssertionError):
            from google.genai import models, types, _common
            listing = models._ListModelsParameters_to_mldev(NS(vertexai=False),
                {"config": {"query_base": True, "page_size": 100}})
            self.assertEqual(listing["_url"]["models_url"], "models")
            self.assertEqual(listing["_query"]["pageSize"], 100)
            flash = parse_options({"model": FLASH}, "video", (FLASH,))
            args = generation_arguments(flash, "fixture-uri", "video/mp4", "prompt")
            parameters = types._GenerateContentParameters(**args)
            payload = _common.convert_to_dict(models._GenerateContentParameters_to_mldev(NS(vertexai=False), parameters))
            self.assertEqual(payload["_url"]["model"], "models/" + FLASH)
            self.assertEqual(payload["contents"][0]["parts"], [
                {"fileData": {"file_uri": "fixture-uri", "mime_type": "video/mp4"}}, {"text": "prompt"}])
            self.assertNotIn("serviceTier", payload)
            self.assertFalse(payload.get("generationConfig"))
            text = models._GenerateContentParameters_to_mldev(NS(vertexai=False), text_generation_arguments(flash, "prompt"))
            self.assertEqual(text["contents"][0]["parts"], [{"text": "prompt"}])
            self.assertNotIn("serviceTier", text)

    def test_sdk_factory_uses_only_supplied_project_key(self):
        client = NS(models=NS(list=lambda **_: [model(FLASH)]), close=lambda: None)
        with patch("google.genai.Client", return_value=client) as factory, \
             patch("socket.socket.connect", side_effect=AssertionError):
            self.assertEqual(list_models(ProfileCredential("secret-project")), (FLASH,))
        self.assertEqual(factory.call_args.kwargs["api_key"], "secret-project")
        self.assertIs(factory.call_args.kwargs["vertexai"], False)

    def test_worker_uses_selected_model_and_export_has_no_helium_tariff(self):
        with TemporaryDirectory() as tmp:
            video = Path(tmp) / "fixture.mp4"
            video.write_bytes(b"synthetic")
            calls = []
            def generate(**args):
                calls.append(args)
                return NS(candidates=[NS(finish_reason="STOP", content=NS(parts=[NS(text="answer secret-abc")]))],
                          usage_metadata=NS(candidates_token_count=10, thoughts_token_count=5))
            client = NS(files=NS(upload=lambda **_: NS(name="files/test", state="ACTIVE", uri="fixture-uri",
                                                        mime_type="video/mp4"), delete=lambda **_: None),
                        models=NS(generate_content=generate))
            options = parse_options({"model": FLASH}, "video", (FLASH,))
            result = VideoWorker(client, ProfileCredential("secret-abc")).run(video, "prompt", options)
            self.assertEqual(calls[0]["model"], FLASH)
            self.assertEqual(set(calls[0]["config"]), {"http_options"})
            self.assertNotIn("media_processing", calls[0]["contents"][0]["parts"][0])
            data = metadata(result)
            self.assertEqual(data["options"], {"model": FLASH})
            self.assertIsNone(data["cost_estimate"]["tariff"])
            self.assertNotIn("secret-abc", json.dumps(data))
            self.assertNotIn("secret-abc", result.text)


class ProjectCatalogTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ProfileStore(Path(self.temp.name))
        self.a = self.store.add("A", ProfileCredential("secret-aaa"))
        self.b = self.store.add("B", ProfileCredential("secret-bbb"))
        self.store.select(self.a)

    def test_manual_only_scoped_cache_selection_and_frozen_run(self):
        calls, runs = [], []
        def loader(key):
            calls.append(key.sdk_value())
            return (MODEL, FLASH) if key.sdk_value() == "secret-aaa" else ("text-only",)
        def run(path, prompt, options, progress, *, credential):
            runs.append((credential.sdk_value(), options.model))
            return demo_run(path, prompt, options, progress)
        with patch("gemini_video.web_bridge.live_run", side_effect=run), \
             patch("gemini_video.catalog.make_sdk_client", side_effect=AssertionError):
            bridge = Bridge(store=self.store, catalog_loader=loader)
            self.assertEqual(calls, [])
            self.assertEqual(bridge.state()["catalog"]["selected"], MODEL)
            bridge.profile_action("select", self.b)
            bridge.profile_action("select", self.a)
            self.assertEqual(calls, [])
            self.assertTrue(bridge.update_models())
            catalog_idle(bridge)
            self.assertEqual(calls, ["secret-aaa"])
            self.assertTrue(bridge.select_model(FLASH))
            self.assertTrue(bridge.analyze("prompt", {"model": FLASH}))
            wait_until(lambda: not bridge.state()["busy"])
            self.assertEqual(runs, [("secret-aaa", FLASH)])
            self.assertEqual(metadata(bridge._result)["options"], {"model": FLASH})
            bridge.profile_action("select", self.b)
            self.assertFalse(bridge.state()["catalog"]["loaded"])
            self.assertFalse(bridge.select_model(FLASH))
            self.assertEqual(len(calls), 1)
            bridge.update_models()
            catalog_idle(bridge)
            self.assertEqual(bridge.state()["catalog"]["selected"], "text-only")
            self.assertFalse(bridge.select_model(MODEL))
            bridge.profile_action("select", self.a)
            self.assertEqual(bridge.state()["catalog"]["selected"], FLASH)
            self.assertEqual(calls, ["secret-aaa", "secret-bbb"])
            self.assertNotIn("secret-", json.dumps(bridge.state()))

    def test_switch_replace_delete_and_external_replace_discard_late_results(self):
        for action in ("switch", "replace", "delete", "external"):
            with self.subTest(action=action):
                # Fresh store for each case.
                with TemporaryDirectory() as tmp:
                    store = ProfileStore(Path(tmp))
                    a = store.add("A", ProfileCredential("secret-aaa"))
                    b = store.add("B", ProfileCredential("secret-bbb"))
                    store.select(a)
                    started, release = Event(), Event()
                    calls = []
                    def loader(key):
                        calls.append(key.sdk_value())
                        started.set()
                        release.wait(5)
                        return (FLASH,)
                    bridge = Bridge(store=store, catalog_loader=loader)
                    self.assertTrue(bridge.update_models())
                    self.assertTrue(started.wait(2))
                    self.assertFalse(bridge.update_models())
                    if action == "switch":
                        bridge.profile_action("select", b)
                        bridge.profile_action("select", a)
                    elif action == "replace":
                        bridge.profile_action("replace", a, key="secret-new")
                    elif action == "delete":
                        bridge.profile_action("delete", a)
                    else:
                        store.replace(a, ProfileCredential("secret-new"))
                    release.set()
                    catalog_threads_done()
                    state = bridge.state()
                    self.assertFalse(state["catalog"]["loaded"])
                    self.assertNotIn(FLASH, [m["model"] for m in state["catalog"]["models"]])
                    self.assertEqual(calls, ["secret-aaa"])
                    if action == "delete":
                        self.assertIsNone(state["selected"])

    def test_failure_retains_last_success_and_empty_hides_default(self):
        outcomes = iter(((FLASH,), RuntimeError("secret-aaa"), ()))
        def loader(_):
            result = next(outcomes)
            if isinstance(result, Exception):
                raise result
            return result
        bridge = Bridge(store=self.store, catalog_loader=loader)
        bridge.update_models()
        catalog_idle(bridge)
        self.assertEqual(bridge.state()["catalog"]["selected"], FLASH)
        self.assertFalse(bridge.select_model(MODEL))
        bridge.update_models()
        catalog_idle(bridge)
        self.assertEqual(bridge.state()["catalog"]["selected"], FLASH)
        self.assertNotIn("secret", json.dumps(bridge.state()))
        bridge.update_models()
        catalog_idle(bridge)
        self.assertIsNone(bridge.state()["catalog"]["selected"])
        self.assertFalse(bridge.analyze("prompt", {"model": MODEL, "thinking": "HIGH"}))

    def test_store_failure_and_changed_key_discard_cached_catalog(self):
        bridge = Bridge(store=self.store, catalog_loader=lambda _: (FLASH,))
        bridge.update_models()
        catalog_idle(bridge)
        with patch.object(self.store, "load_profile", side_effect=OSError("secret-aaa")):
            self.assertFalse(bridge.update_models())
        state = bridge.state()["catalog"]
        self.assertFalse(state["loaded"])
        self.assertIn("[credential_store]", state["status"])
        self.assertNotIn("secret", state["status"])
        bridge.update_models()
        catalog_idle(bridge)
        self.store.replace(self.a, ProfileCredential("secret-new"))
        def fail(_):
            raise CatalogError("permission")
        bridge._catalog_loader = fail
        bridge.update_models()
        catalog_idle(bridge)
        state = bridge.state()["catalog"]
        self.assertFalse(state["loaded"])
        self.assertIn("[permission]", state["status"])
        self.assertNotIn("secret", state["status"])

    def test_invalid_bridge_result_keeps_only_last_good(self):
        outcomes = iter(((FLASH,), ("../invalid",)))
        bridge = Bridge(store=self.store, catalog_loader=lambda _: next(outcomes))
        bridge.update_models()
        catalog_idle(bridge)
        bridge.update_models()
        catalog_idle(bridge)
        state = bridge.state()["catalog"]
        self.assertEqual(state["selected"], FLASH)
        self.assertIn("[response]", state["status"])

    def test_external_key_change_blocks_old_catalog_before_send(self):
        bridge = Bridge(store=self.store, catalog_loader=lambda _: (FLASH,))
        bridge.update_models()
        catalog_idle(bridge)
        self.store.replace(self.a, ProfileCredential("secret-new"))
        self.assertFalse(bridge.analyze("prompt", {"model": FLASH}))
        self.assertFalse(bridge.state()["catalog"]["loaded"])
        self.assertEqual(bridge.state()["catalog"]["selected"], MODEL)
