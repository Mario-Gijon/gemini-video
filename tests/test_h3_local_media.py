import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from gemini_video.local_media import LocalMedia, valid_range


class LocalMediaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.source = cls.root / 'source ; $x.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x90:rate=30:duration=4',
                        '-f', 'lavfi', '-i', 'sine=frequency=440:duration=4', '-c:v', 'libx264', '-c:a', 'aac',
                        '-y', str(cls.source)], check=True)

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def setUp(self):
        self.media = LocalMedia()
        self.media.select(str(self.source))

    def tearDown(self): self.media.close()

    def wait(self):
        deadline = time.monotonic() + 30
        while self.media.state()['busy'] and time.monotonic() < deadline: time.sleep(.02)
        self.assertFalse(self.media.state()['busy'])
        return self.media.state()

    def test_exact_trim_and_no_overwrite(self):
        original = hashlib.sha256(self.source.read_bytes()).digest()
        dest = self.root / 'trim ; $(false).mp4'
        self.assertTrue(self.media.start(str(dest), 1.0, 2.5))
        self.assertEqual(self.wait()['status'], 'Recorte guardado.')
        probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(dest)]))
        self.assertAlmostEqual(float(probe['format']['duration']), 1.5, delta=.04)
        # Compare decoded first frame with the frame at one second in the source.
        # Re-encoding is lossy; compare perceptual image difference instead below.
        def pixels(path, seek):
            return subprocess.check_output(['ffmpeg', '-v', 'error', '-ss', str(seek), '-i', str(path), '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'gray', '-'])
        for source_time, result_time in [(1, 0), (2.4666667, 1.4666667)]:
            a, b = pixels(self.source, source_time), pixels(dest, result_time)
            self.assertEqual(len(a), len(b))
            self.assertLess(sum(abs(x-y) for x,y in zip(a,b))/len(a), 5)
        prior = dest.read_bytes()
        self.assertTrue(self.media.start(str(dest), 0, 1))
        self.assertIn('ya existe', self.wait()['status'])
        self.assertEqual(prior, dest.read_bytes())
        self.assertEqual(original, hashlib.sha256(self.source.read_bytes()).digest())

    def test_validation_failure_and_cancel(self):
        for start, end in [(0, 0), (-1, 1), (0, 5), (True, 1), (float('nan'), 1), ('0', 1)]:
            self.assertFalse(valid_range(start, end, 4))
            self.assertFalse(self.media.start(str(self.root / 'invalid.mp4'), start, end))
        with mock.patch('gemini_video.local_media.subprocess.Popen', side_effect=OSError()):
            self.assertTrue(self.media.start(str(self.root / 'failed.mp4'), 0, 1))
            self.assertIn('No se pudo', self.wait()['status'])
        self.assertFalse((self.root / 'failed.mp4').exists())
        with self.media.lock:
            self.assertTrue(self.media.start(str(self.root / 'cancel.mp4'), 0, 4))
            self.assertTrue(self.media.cancel())
        self.assertEqual(self.wait()['status'], 'Recorte cancelado.')
        self.assertFalse((self.root / 'cancel.mp4').exists())
        self.assertFalse(list(self.root.glob('.gemini-video-*')))

    def test_sparse_large_source(self):
        path = self.root / 'large.mp4'
        with open(path, 'wb') as out:
            out.write(self.source.read_bytes())
            out.truncate(867 * 1024 * 1024)
        self.media.select(str(path))
        dest = self.root / 'large-trim.mp4'
        self.assertTrue(self.media.start(str(dest), .5, 1.5))
        self.assertEqual(self.wait()['status'], 'Recorte guardado.')
        self.assertLess(dest.stat().st_size, 2 * 1024 * 1024)
        self.assertEqual(path.stat().st_size, 867 * 1024 * 1024)

    def test_no_path_from_js_and_selection_preserved_on_failure(self):
        old = self.media.state()
        with self.assertRaises((ValueError, OSError, subprocess.SubprocessError)):
            self.media.select('/etc/passwd')
        self.assertEqual(old, self.media.state())
        self.assertFalse(self.media.start('relative.mp4', 0, 1))
