"""Safe profile action diagnostics using disposable synthetic storage."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from gemini_video.profiles import ProfileStore
from gemini_video.web_bridge import Bridge


class ProfileErrorTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.bridge = Bridge(store=ProfileStore(self.base), dispatch=lambda *a: None)

    def test_format_and_state_errors_are_categorized_without_input(self):
        for key in ("", "  "):
            self.assertFalse(self.bridge.profile_action("add", name="Synthetic", key=key))
            self.assertEqual(self.bridge.state()["profile_error"], "key_empty")
        for key in (None, 42, [], {}):
            self.assertFalse(self.bridge.profile_action("add", name="Synthetic", key=key))
            self.assertEqual(self.bridge.state()["profile_error"], "key_format")
        self.assertTrue(self.bridge.profile_action("add", name="Synthetic", key="  FAKE_VALID_123\n"))
        self.assertIsNone(self.bridge.state()["profile_error"])
        self.assertFalse(self.bridge.profile_action("rename", "missing", "Private name"))
        state = self.bridge.state()
        self.assertEqual(state["profile_error"], "profile_state")
        self.assertNotIn("Private name", json.dumps(state))
        self.assertNotIn("FAKE_VALID_123", json.dumps(state))

    def test_opaque_keys_add_replace_and_reload(self):
        keys = ["  fake !@#$% /+=:;  ", "  雪🔑 café\ninterior\x00end  ",
                "  " + "é!" * 40000 + "  ", "x"]
        for index, key in enumerate(keys):
            self.assertTrue(self.bridge.profile_action("add", name=f"Synthetic {index}", key=key))
            ident = self.bridge.state()["profiles"][-1]["id"]
            credential = ProfileStore(self.base).load_profile(ident)
            self.assertEqual(credential.sdk_value(), key.strip())
            self.assertNotIn(key.strip(), repr(credential))
            self.assertEqual(credential.redact(key.strip()), "[REDACTED]")
            replacement = keys[(index + 1) % len(keys)]
            self.assertTrue(self.bridge.profile_action("replace", ident, key=replacement))
            self.assertEqual(ProfileStore(self.base).load_profile(ident).sdk_value(), replacement.strip())

    def test_key_in_project_name_is_not_written_to_metadata(self):
        self.assertTrue(self.bridge.profile_action("add", name="Synthetic FAKE_SECRET", key="FAKE_SECRET"))
        state = self.bridge.state()
        self.assertNotIn("FAKE_SECRET", json.dumps(state))
        self.assertEqual(state["profiles"][0]["name"], "[REDACTED]")
            for invalid in ("", " \t\n", None, 42):
                self.assertFalse(self.bridge.profile_action("replace", ident, key=invalid))
            self.assertEqual(ProfileStore(self.base).load_profile(ident).sdk_value(), replacement.strip())

    def test_unsafe_metadata_is_reported_without_reading_it(self):
        self.assertTrue(self.bridge.profile_action("add", name="Synthetic", key="FAKE_ONE"))
        metadata = self.base / "gemini-video" / "profiles.json"
        os.chmod(metadata, 0o644)
        self.assertFalse(self.bridge.profile_action("add", name="Other", key="FAKE_TWO"))
        self.assertEqual(self.bridge.state()["profile_error"], "storage_permissions")
        os.chmod(metadata, 0o600)
        self.assertTrue(self.bridge.profile_action("add", name="Other", key="FAKE_TWO"))
        self.assertIsNone(self.bridge.state()["profile_error"])


if __name__ == "__main__":
    unittest.main()
