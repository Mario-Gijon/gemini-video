"""Exercise the installed SDK's pure conversion functions without a client."""
import unittest
from unittest.mock import patch

from gemini_video.options import Options, generation_arguments, text_generation_arguments
from types import SimpleNamespace


class SDKSerializationTests(unittest.TestCase):
    def test_text_payload_has_no_media_fields(self):
        with patch("socket.socket.connect", side_effect=AssertionError), \
             patch("google.genai.Client", side_effect=AssertionError):
            from google.genai import models
            args = text_generation_arguments(Options(thinking="LOW", max_output_tokens=42), "texto")
            self.assertEqual(models._Content_to_mldev(args["contents"][0]),
                             {"role": "user", "parts": [{"text": "texto"}]})
            config = models._GenerateContentConfig_to_mldev(SimpleNamespace(vertexai=False), args["config"])
            self.assertEqual(config, {"maxOutputTokens": 42, "thinkingConfig": {"thinking_level": "LOW"}})
            payload = models._GenerateContentParameters_to_mldev(SimpleNamespace(vertexai=False), args)
            self.assertEqual(payload, {"_url": {"model": "models/gemini-helium"},
                "contents": [{"role": "user", "parts": [{"text": "texto"}]}],
                "serviceTier": "standard", "generationConfig": config})

    def test_video_metadata_reaches_mldev_payload(self):
        with patch("socket.socket.connect", side_effect=AssertionError), \
             patch("google.genai.Client", side_effect=AssertionError):
            from google.genai import models
            for mode in ("AGENTIC", "STATIC", "AUTO"):
                fps = None if mode == "AGENTIC" else 2
                args = generation_arguments(Options(mode=mode, fps=fps), "fake-uri", "video/mp4", "test")
                part = models._Content_to_mldev(args["contents"][0])["parts"][0]
                self.assertEqual(part["mediaProcessing"], mode)
                if fps is None:
                    self.assertNotIn("videoMetadata", part)
                else:
                    self.assertEqual(part["videoMetadata"]["fps"], fps)
                payload = models._GenerateContentParameters_to_mldev(SimpleNamespace(vertexai=False), args)
                self.assertEqual(payload["serviceTier"], "standard")
                self.assertEqual(payload["generationConfig"], {
                    "mediaResolution": "MEDIA_RESOLUTION_HIGH", "thinkingConfig": {"thinking_level": "HIGH"}})
