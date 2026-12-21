import unittest
from gemini_video.options import Options, effective_options, generation_arguments


class OptionsTests(unittest.TestCase):
    def test_default_agentic_omits_fps(self):
        args = generation_arguments(Options(), "fake-uri", "video/mp4", "free text")
        part = args["contents"][0]["parts"][0]
        self.assertEqual(part["media_processing"], "AGENTIC")
        self.assertNotIn("video_metadata", part)
        self.assertEqual(args["config"]["thinking_config"], {"thinking_level": "HIGH"})
        self.assertEqual(args["config"]["media_resolution"], "MEDIA_RESOLUTION_HIGH")
        self.assertNotIn("max_output_tokens", args["config"])

    def test_static_fps_and_limit(self):
        options = Options(mode="STATIC", fps=1.5, max_output_tokens=123)
        args = generation_arguments(options, "uri", "video/mp4", "prompt")
        self.assertEqual(args["contents"][0]["parts"][0]["video_metadata"], {"fps": 1.5})
        self.assertEqual(args["config"]["max_output_tokens"], 123)
        self.assertEqual(effective_options(options)["video_metadata"], {"fps": 1.5})
        self.assertEqual(effective_options(Options(mode="AUTO", fps=2))["video_metadata"], {"fps": 2})

    def test_invalid_options(self):
        for options in (Options(model="other"), Options(mode="OTHER"), Options(thinking="XHIGH"),
                        Options(resolution="ULTRA"), Options(fps=1), Options(mode="STATIC", fps=0),
                        Options(mode="STATIC", fps=float("nan")), Options(mode="STATIC", fps=25),
                        Options(mode="STATIC", fps=True), Options(max_output_tokens=True),
                        Options(max_output_tokens=-1)):
            with self.subTest(options=options), self.assertRaises(ValueError):
                effective_options(options)
