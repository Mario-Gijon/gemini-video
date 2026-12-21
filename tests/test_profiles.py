"""Offline profile isolation and private-storage regression checks."""
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import patch

from gemini_video.credentials import Credential, CredentialError
from gemini_video.profiles import ProfileStore
from gemini_video.web_bridge import Bridge
from gemini_video.session import demo_run
from gemini_video.export import metadata

OPTIONS = dict(model='gemini-helium', mode='AGENTIC', thinking='HIGH', resolution='HIGH', fps=None)


class ProfilesTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.store = ProfileStore(self.base)
        self.a = self.store.add('Uno', Credential('FAKE_ONE_123'))
        self.b = self.store.add('Dos', Credential('FAKE_TWO_456'))

    def test_selection_rename_and_delete_without_fallback(self):
        self.assertIsNone(self.store.list()['selected'])
        self.store.select(self.a)
        self.assertEqual(ProfileStore(self.base).list()['selected'], self.a)
        self.store.rename(self.a, 'Uno renombrado')
        self.assertEqual(self.store.list()['selected'], self.a)
        self.assertEqual(self.store.load_profile(self.a).sdk_value(), 'FAKE_ONE_123')
        self.store.delete(self.a)
        self.assertIsNone(ProfileStore(self.base).list()['selected'])
        self.assertEqual(self.store.list()['profiles'], [{'id': self.b, 'name': 'Dos'}])
        with self.assertRaises(CredentialError):
            self.store.load_profile(self.a)
        self.store.replace(self.b, Credential('FAKE_REPLACED_789'))
        self.assertEqual(self.store.load_profile(self.b).sdk_value(), 'FAKE_REPLACED_789')

    def test_text_snapshots_selected_profile_and_redacts_label(self):
        self.store.rename(self.a, 'Uno FAKE_ONE_123')
        self.store.select(self.a)
        started, release = Event(), Event()
        seen = []
        def fake_live(path, prompt, options, progress, *, credential):
            seen.append((path, credential.sdk_value()))
            started.set()
            release.wait(5)
            return demo_run(path, prompt, options, progress)
        bridge = Bridge(store=self.store)
        with patch('gemini_video.web_bridge.live_run', fake_live):
            self.assertTrue(bridge.analyze('texto', {'model': 'gemini-helium', 'thinking': 'LOW'}))
            self.assertTrue(started.wait(5))
            bridge.profile_action('select', self.b)
            bridge.profile_action('delete', self.a)
            release.set()
            limit = time.monotonic() + 5
            while bridge.state()['busy'] and time.monotonic() < limit:
                time.sleep(.01)
        self.assertEqual(seen, [(None, 'FAKE_ONE_123')])
        self.assertEqual(metadata(bridge._result)['project'], 'Uno [REDACTED]')
        self.assertNotIn('FAKE_ONE_123', json.dumps(metadata(bridge._result)))

    def test_permissions_legacy_untouched_and_collision(self):
        directory = self.base / 'gemini-video'
        legacy = directory / '.env'
        legacy.write_text('legacy untouched')
        self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)
        for path in directory.glob('profile*'):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        with patch('gemini_video.profiles.secrets.token_hex', return_value=self.a):
            with self.assertRaises(CredentialError):
                self.store.add('collision', Credential('FAKE_OTHER'))
        self.assertEqual(legacy.read_text(), 'legacy untouched')
        self.assertNotIn('FAKE_', (directory / 'profiles.json').read_text())
        os.chmod(directory / 'profiles.json', 0o644)
        with self.assertRaises(CredentialError):
            self.store.list()

    def test_symlink_and_hardlink_rejected(self):
        directory = self.base / 'gemini-video'
        target = directory / ('profile-' + self.a + '.key')
        other = self.base / 'other'
        other.write_text('FAKE_OUTSIDE')
        target.unlink()
        target.symlink_to(other)
        with self.assertRaises((CredentialError, OSError)):
            self.store.load_profile(self.a)
        with self.assertRaises(CredentialError):
            self.store.replace(self.a, Credential('FAKE_NEW'))
        target.unlink()
        os.chmod(other, 0o600)
        os.link(other, target)
        with self.assertRaises(CredentialError):
            self.store.load_profile(self.a)
        with self.assertRaises(CredentialError):
            self.store.delete(self.a)
        self.assertEqual(other.read_text(), 'FAKE_OUTSIDE')

    def test_run_captures_project_and_only_its_key(self):
        video = self.base / 'fixture.mp4'
        video.write_bytes(b'fixture')
        self.store.select(self.a)
        reads = []
        original = self.store._read_file
        def tracked(fd, name, limit):
            reads.append(name)
            return original(fd, name, limit)
        self.store._read_file = tracked
        started, release = Event(), Event()
        seen = []
        def fake_live(path, prompt, options, progress, *, credential):
            seen.append(credential.sdk_value())
            started.set()
            self.assertTrue(release.wait(5))
            with patch('gemini_video.session.time.sleep'):
                return demo_run(path, prompt, options, progress)
        bridge = Bridge(store=self.store)
        bridge._select(str(video))
        with patch('gemini_video.web_bridge.live_run', fake_live):
            self.assertTrue(bridge.analyze('describe', OPTIONS))
            self.assertTrue(started.wait(5))
            self.assertTrue(bridge.profile_action('rename', self.a, 'Nuevo'))
            self.assertTrue(bridge.profile_action('select', self.b))
            self.assertTrue(bridge.profile_action('delete', self.a))
            release.set()
            limit = time.monotonic() + 5
            while bridge.state()['busy'] and time.monotonic() < limit:
                time.sleep(.01)
        state = bridge.state()
        self.assertEqual(seen, ['FAKE_ONE_123'])
        self.assertIn('profile-' + self.a + '.key', reads)
        self.assertNotIn('profile-' + self.b + '.key', reads)
        self.assertNotIn('.env', reads)
        self.assertEqual(state['selected'], self.b)
        self.assertIn('Proyecto · Uno', state['result']['metrics'])
        self.assertEqual(metadata(bridge._result)['project'], 'Uno')
        self.assertNotIn('FAKE_ONE_123', json.dumps(state))
        self.assertNotIn('FAKE_ONE_123', json.dumps(metadata(bridge._result)))


if __name__ == '__main__':
    unittest.main()
