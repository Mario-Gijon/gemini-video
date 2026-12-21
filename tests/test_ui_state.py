from types import SimpleNamespace
import unittest

from gemini_video.ui import Playground
from gemini_video.options import effective_options


class Control:
    def __init__(self, value):
        self.value = value
        self.sensitive = True

    def get_selected_item(self):
        return SimpleNamespace(get_string=lambda: self.value)

    def get_text(self):
        return self.value

    def set_text(self, value):
        self.value = value

    def get_sensitive(self):
        return self.sensitive

    def set_sensitive(self, value):
        self.sensitive = value


class UIStateTests(unittest.TestCase):
    def test_fps_cleared_on_agentic_and_effective_on_static(self):
        state = SimpleNamespace(path="fixture.mp4", model=Control("gemini-helium"), mode=Control("STATIC"),
                                thinking=Control("HIGH"), resolution=Control("HIGH"), fps=Control("2"))
        Playground.mode_changed(state)
        self.assertEqual(effective_options(Playground.options(state))["video_metadata"], {"fps": 2})
        state.mode.value = "AGENTIC"
        Playground.mode_changed(state)
        self.assertFalse(state.fps.sensitive)
        self.assertEqual(state.fps.value, "")
        self.assertNotIn("video_metadata", effective_options(Playground.options(state)))
        state.mode.value = "AUTO"
        Playground.mode_changed(state)
        self.assertIsNone(Playground.options(state).fps)

    def test_invalid_fps_rejected(self):
        state = SimpleNamespace(path="fixture.mp4", model=Control("gemini-helium"), mode=Control("STATIC"),
                                thinking=Control("HIGH"), resolution=Control("HIGH"), fps=Control("nan"))
        with self.assertRaises(ValueError):
            Playground.options(state)
