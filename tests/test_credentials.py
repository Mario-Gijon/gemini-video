import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from gemini_video.credentials import Credential, CredentialError, CredentialStore


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name) / "xdg"
        self.store = CredentialStore(self.base)
        self.key = Credential("FAKE_KEY_123456")
        self.directory = self.base / "gemini-video"
        self.file = self.directory / ".env"

    def test_private_atomic_replacement_and_redaction(self):
        self.store.save(self.key)
        old_inode = self.file.stat().st_ino
        self.assertEqual(stat.S_IMODE(self.directory.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        self.store.save(Credential("FAKE_REPLACEMENT_123"))
        self.assertNotEqual(old_inode, self.file.stat().st_ino)
        self.assertEqual(self.store.load().sdk_value(), "FAKE_REPLACEMENT_123")
        self.assertNotIn("FAKE_KEY", repr(self.key))
        self.assertEqual(self.key.redact("x FAKE_KEY_123456"), "x [REDACTED]")
        self.assertEqual(list(self.directory.iterdir()), [self.file])

    def test_insecure_and_malformed_rejected(self):
        self.store.save(self.key)
        self.file.chmod(0o644)
        with self.assertRaises(CredentialError):
            self.store.load()
        with self.assertRaises(CredentialError):
            self.store.save(self.key)
        self.file.chmod(0o600)
        self.file.write_text("OTHER=invalid\n")
        with self.assertRaises(CredentialError):
            self.store.load()
        self.directory.chmod(0o755)
        with self.assertRaises(CredentialError):
            self.store.load()

    def test_symlinks_and_hardlinks_rejected(self):
        self.store.save(self.key)
        other = Path(self.temp.name) / "other"
        self.file.rename(other)
        self.file.symlink_to(other)
        with self.assertRaises(CredentialError):
            self.store.load()
        with self.assertRaises(CredentialError):
            self.store.save(self.key)
        self.file.unlink()
        os.link(other, self.file)
        with self.assertRaises(CredentialError):
            self.store.load()
        self.file.unlink()
        self.directory.rmdir()
        self.directory.symlink_to(Path(self.temp.name), target_is_directory=True)
        with self.assertRaises(CredentialError):
            self.store.save(self.key)

    def test_xdg_only_and_no_key_environment_lookup(self):
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.base)}, clear=True):
            store = CredentialStore()
            store.save(self.key)
            self.assertEqual(store.load().sdk_value(), self.key.sdk_value())

    def test_linked_base_and_invalid_value(self):
        real = Path(self.temp.name) / "real"
        real.mkdir()
        self.base.symlink_to(real, target_is_directory=True)
        with self.assertRaises(CredentialError):
            self.store.save(self.key)
        with self.assertRaises(CredentialError):
            Credential("bad\nvalue")

    def test_status_and_replacement_do_not_read_existing_key(self):
        self.assertFalse(self.store.is_configured())
        self.store.save(self.key)
        with patch.object(CredentialStore, "_read", side_effect=AssertionError("unexpected read")):
            self.assertTrue(self.store.is_configured())
            self.store.save(Credential("FAKE_NEW_KEY"))
