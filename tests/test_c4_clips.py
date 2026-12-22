"""C4 integrated local acceptance using synthetic, incomplete reports only."""
from pathlib import Path
import tempfile
import time
import unittest
import zipfile

from gemini_video.archive import decode_archive
from gemini_video.clip_export import ClipExport


class IntegratedClipsTests(unittest.TestCase):
    def test_partial_report_without_graphs_remains_exportable(self):
        # A legacy document with no structured visualizations.
        document = {'format':'gemini-video-document', 'version':1, 'attempts':[],
                    'current':{'origin':'imported', 'result':None, 'report':{
                        'version':1, 'sections':[{'id':'partial','kind':'clip','partial':True,
                        'source_text':'# Lectura\n\n| Acción | Nota |\n| --- | --- |\n| Pase<br>interior | <script>bad()</script>Visible |'}]}}}
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)/'partial.zip'
            job = ClipExport()
            job.start(target, document, ['pdf','report','json'], [], [], None)
            deadline = time.monotonic()+30
            while job.state()['busy'] and time.monotonic()<deadline: time.sleep(.03)
            self.assertTrue(target.exists(), job.state())
            with zipfile.ZipFile(target) as bundle:
                self.assertIsNone(bundle.testzip())
                self.assertEqual(set(bundle.namelist()), {'informe.pdf','informe.md','tecnico.json'})
                self.assertEqual(decode_archive(bundle.read('tecnico.json')), document)
                markdown = bundle.read('informe.md').decode()
                self.assertIn('Pase · interior', markdown)
                self.assertNotIn('<script>', markdown)
                self.assertTrue(bundle.read('informe.pdf').startswith(b'%PDF'))
            with self.assertRaises(ValueError): job.start(target, document, ['report'], [], [], None)
            with self.assertRaises(ValueError): job.start(Path('relative.md'), document, ['report'], [], [], None)
            with self.assertRaises(ValueError): job.start(Path(tmp)/'cut.mp4', document, ['evidence'], [], [], None)
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ['partial.zip'])


if __name__ == '__main__': unittest.main()
