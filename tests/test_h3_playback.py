import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

from gemini_video.local_media import LocalMedia
from gemini_video.web_bridge import Bridge


class FakePlayer:
    def __init__(self):
        self.done = threading.Event()
        self.code = None
    def poll(self): return self.code
    def wait(self, timeout=None):
        if not self.done.wait(timeout): raise subprocess.TimeoutExpired('ffplay', timeout)
        return self.code
    def terminate(self): self.code = 0; self.done.set()
    def kill(self): self.code = -9; self.done.set()


class PlaybackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'x;$(false).mp4'
        self.path.write_bytes(b'synthetic')
        self.media = LocalMedia()
        self.media.fd = os.open(self.path, os.O_RDONLY)
        self.media.name = self.path.name
        self.media.duration = 4
    def tearDown(self):
        self.media.close(); self.tmp.cleanup()

    def test_selected_fd_fixed_arguments_and_restart(self):
        players = []
        def start(args, **kw):
            self.assertEqual(args[0], '/usr/bin/ffplay')
            self.assertEqual(args[args.index('-protocol_whitelist') + 1], 'file,pipe')
            self.assertEqual(args[args.index('-enable_drefs') + 1], '0')
            self.assertEqual(args[args.index('-f') + 1], 'mov')
            self.assertEqual(args[args.index('-ss') + 1], '1.25')
            fd, = kw['pass_fds']
            self.assertEqual(args[-1], '/proc/self/fd/%s' % fd)
            self.assertNotIn(str(self.path), args)
            self.assertEqual(os.read(fd, 9), b'synthetic')
            # This fake read advances the duplicate; reset for the next launch.
            os.lseek(fd, 0, os.SEEK_SET)
            self.assertEqual(kw['stdin'], subprocess.DEVNULL)
            self.assertNotIn('shell', kw)
            player = FakePlayer(); players.append(player); return player
        with mock.patch('gemini_video.local_media.subprocess.Popen', side_effect=start):
            self.assertTrue(self.media.play(1.25))
            self.assertTrue(self.media.play(1.25))
            self.assertTrue(players[0].done.is_set())
            self.media.close()
            self.assertTrue(players[1].done.is_set())
            self.assertFalse(self.media.state()['playing'])

    def test_invalid_times_and_start_failure(self):
        with mock.patch('gemini_video.local_media.subprocess.Popen', side_effect=OSError):
            for t in (True, -1, 4, float('inf'), float('nan'), '1', None):
                self.assertFalse(self.media.play(t))
            self.assertFalse(self.media.play(0))
            self.assertFalse(self.media.state()['playing'])
            self.assertIn('No se pudo', self.media.state()['player_status'])

    def test_selection_replaces_player_and_cancel_preserves_selection(self):
        bridge = Bridge(demo=True)
        bridge._media.close(); bridge._media = self.media; bridge._media_section = 'clip'
        from gemini_video.local_media import source_digest
        bridge._clip_source = source_digest(self.media.fd)
        bridge._media_verified = True
        window = mock.Mock()
        bridge._window = window
        with mock.patch('gemini_video.local_media.subprocess.Popen', return_value=FakePlayer()):
            self.assertTrue(self.media.play(0))
            first = self.media.player
            window.create_file_dialog.return_value = None
            self.assertTrue(bridge.choose_media('clip')['cancelled'])
            self.assertTrue(first.done.is_set())
            self.assertTrue(bridge._media_verified)
            window.create_file_dialog.return_value = [str(self.path)]
            probe = mock.Mock(stdout=b'{"format":{"duration":"4"},"streams":[{"codec_type":"video"}]}')
            with mock.patch('gemini_video.local_media.subprocess.run', return_value=probe):
                result = bridge.choose_media('partidos')
            self.assertEqual(result['filename'], self.path.name)
            self.assertFalse(result['verified'])
            self.assertFalse(bridge.play_media('clip', 0, True))

    def test_event_requires_confirmation_and_section(self):
        bridge = Bridge(demo=True)
        bridge._media.close(); bridge._media = self.media; bridge._media_section = 'clip'
        from gemini_video.local_media import source_digest
        bridge._clip_source = source_digest(self.media.fd)
        with mock.patch.object(self.media, 'play', return_value=True) as play:
            self.assertFalse(bridge.play_media('clip', 1, True))
            self.assertTrue(bridge.play_media('clip', 1, False))
            self.assertTrue(bridge.verify_media('clip', True))
            self.assertTrue(bridge.play_media('clip', 1, True))
            self.assertFalse(bridge.play_media('partidos', 1, True))
            self.assertFalse(bridge.verify_media('clip', 'true'))
            self.assertTrue(bridge.verify_media('clip', False))
            self.assertFalse(bridge.play_media('clip', 1, True))
            self.assertEqual(play.call_count, 2)
