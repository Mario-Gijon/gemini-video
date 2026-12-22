"""Synthetic C3 checks. No credentials, network or production media."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import zipfile

from gemini_video.archive import decode_archive, encode_archive, same_source, validate_document
from gemini_video.clip_export import ClipExport, clean_markdown, safe_svg, validate_charts
from gemini_video.clip_stream import ClipTransport, Selection
from gemini_video.local_media import source_digest
from gemini_video.web_bridge import Bridge

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 400">'
       '<rect x="0" y="0" width="100%" height="100%" fill="#181622"/>'
       '<text x="20" y="40" fill="#ffffff">Pase sintético</text></svg>')
CHART = {'id':'V02', 'svg':SVG, 'note':'Equipo ta · 2–3 s'}
OPTIONS = {'model':'gemini-helium','mode':'AGENTIC','thinking':'HIGH','resolution':'HIGH','fps':None}


def wait_for(predicate, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate(): return
        time.sleep(.03)
    raise AssertionError('Timed out')


class SafeExportTests(unittest.TestCase):
    def test_svg_and_markdown_are_inert(self):
        data, w, h = safe_svg(SVG)
        self.assertEqual((w,h), (760,400))
        for bad in (SVG.replace('<text', '<script'), SVG.replace('fill="#ffffff"', 'fill="url(file:///etc/passwd)"'),
                    SVG.replace('<svg ', '<svg onload="alert(1)" '), '<!DOCTYPE svg [<!ENTITY x "x">]>' + SVG,
                    SVG.replace('</svg>', '<image href="https://example.invalid/x"/></svg>'),
                    SVG.replace('760 400', '760 999999'), SVG.replace('fill="#ffffff"', 'style="fill:red"')):
            with self.subTest(bad=bad), self.assertRaises(ValueError): safe_svg(bad)
        self.assertEqual(validate_charts([CHART], {'V02'}), [CHART])
        with self.assertRaises(ValueError): validate_charts([CHART, CHART], {'V02'})
        text = clean_markdown('| A | B |\n|---|---|\n| uno<br>dos | <script>alert(1)</script>[x](javascript:bad) |')
        self.assertIn('| A | B |', text)
        self.assertNotIn('<br>', text)
        self.assertNotIn('script', text)
        self.assertNotIn('javascript:', text)

    def test_cancel_disk_failure_and_exclusive_output(self):
        doc = {'format':'gemini-video-document','version':1,'current':{'origin':'imported',
            'report':{'version':1,'sections':[{'id':'s','kind':'clip','source_text':'Texto sintético','partial':True}]},
            'result':None}, 'attempts':[]}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'out.md'
            job = ClipExport()
            with self.assertRaises(OSError):
                job.start(out, doc, ['original'], [], [], {'fd':-1})
            self.assertFalse(job.state()['busy'])
            with patch('gemini_video.clip_export.shutil.disk_usage', return_value=SimpleNamespace(free=0)):
                job.start(out, doc, ['report'], [], [], None)
                wait_for(lambda:not job.state()['busy'])
            self.assertFalse(out.exists())
            out.write_bytes(b'original')
            with self.assertRaises(ValueError): job.start(out, doc, ['report'], [], [], None)
            self.assertEqual(out.read_bytes(), b'original')
            out.unlink()
            gate = threading.Event()
            from gemini_video.clip_export import report_texts
            def slow(section):
                gate.wait(5)
                return report_texts(section)
            with patch('gemini_video.clip_export.report_texts', side_effect=slow):
                job.start(out, doc, ['report'], [], [], None)
                self.assertTrue(job.cancel()); gate.set()
                wait_for(lambda:not job.state()['busy'])
            self.assertFalse(out.exists())
            self.assertEqual(list(Path(tmp).iterdir()), [])
            with patch('gemini_video.clip_export.os.link', side_effect=OSError('disk failure')):
                job.start(out, doc, ['report'], [], [], None)
                wait_for(lambda:not job.state()['busy'])
            self.assertFalse(out.exists())
            self.assertEqual(list(Path(tmp).iterdir()), [])


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
class SyntheticMediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.video = cls.root/'source.mp4'
        cls.other = cls.root/'other'/'source.mp4'
        cls.other.parent.mkdir()
        for path, pattern in ((cls.video, 'testsrc2=size=320x180:rate=20:duration=12'),
                              (cls.other, 'color=c=red:size=320x180:rate=20:duration=12')):
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',pattern,
                '-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p','-movflags','+faststart',str(path)],
                check=True, timeout=30)
        cls.original = hashlib.sha256(cls.video.read_bytes()).hexdigest()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def bridge(self):
        b = Bridge(demo=True)
        b._clip_transport = ClipTransport(SimpleNamespace(selection=Selection(), origin='http://127.0.0.1:1234'))
        b.profile_action('add', None, 'Proyecto sintético')
        b.profile_action('select', b.state()['profiles'][0]['id'])
        self.addCleanup(b._media.close)
        self.addCleanup(b._clip_transport.revoke)
        return b

    def test_association_roundtrip_mismatch_and_changed_descriptor(self):
        b = self.bridge()
        selected = b._select_clip_or_media('clip', str(self.video))
        self.assertTrue(b.analyze_clip('contexto', 'foco', OPTIONS))
        wait_for(lambda:not b.clip_result()['busy'])
        result = b.clip_result()['result']
        self.assertIn('advanced_clip', result['dto']['report']['sections'][0])
        docid = result['document_id']
        self.assertTrue(b.media_state('clip')['verified'])
        self.assertTrue(b.verify_clip_source(selected['selection']))
        doc = b._documents[docid][1]
        saved = self.root/'roundtrip.json'
        saved.write_bytes(encode_archive(doc))
        try:
            self.assertEqual(decode_archive(saved.read_bytes()), doc)
            self.assertEqual(doc['current']['result']['provenance']['source_identity']['sha256'], self.original)
            b._select_clip_or_media('clip', str(self.other))
            self.assertEqual(b.media_state('clip')['association'], 'mismatch')
            self.assertFalse(b.verify_media('clip', True, b._clip_selection))
            self.assertFalse(b.verify_clip_source(b._clip_selection))
            copied = self.root/'renamed.mp4'
            shutil.copyfile(self.video, copied)
            b._select_clip_or_media('clip', str(copied))
            self.assertTrue(b.media_state('clip')['verified'])
            # Same inode, length and restored mtime still fails the full digest check.
            old = copied.stat()
            with copied.open('r+b') as f:
                f.seek(100); v = f.read(1); f.seek(100); f.write(bytes([v[0] ^ 1]))
            os.utime(copied, ns=(old.st_atime_ns,old.st_mtime_ns))
            self.assertFalse(b.verify_clip_source(b._clip_selection))
            self.assertTrue(b.media_state('clip')['source_changed'])
            self.assertEqual(hashlib.sha256(self.video.read_bytes()).hexdigest(), self.original)
        finally:
            saved.unlink(missing_ok=True)
            (self.root/'renamed.mp4').unlink(missing_ok=True)

    def test_legacy_requires_explicit_confirmation_and_preserves_unknown_origin(self):
        b = self.bridge()
        dto = b.report_fixture('clip')
        token = dto['document_id']
        self.assertTrue(b.activate_clip_document(token))
        s = b._select_clip_or_media('clip', str(self.video))
        self.assertFalse(s['verified'])
        self.assertTrue(b.verify_media('clip', True, s['selection']))
        doc = decode_archive(encode_archive(b._documents[token][1]))
        self.assertEqual(doc['current']['source_identity']['basis'], 'user_confirmed')
        self.assertIsNone(doc['current']['result'])
        b._select_clip_or_media('clip', str(self.other))
        self.assertEqual(b.media_state('clip')['association'], 'mismatch')
        self.assertFalse(b.verify_media('clip', True, b._clip_selection))
        reopened = b._register_document('clip', doc['current'], doc['attempts'])
        self.assertTrue(b.activate_clip_document(reopened))
        self.assertFalse(b.media_state('clip')['verified'])

    def test_clips_refuse_cut_compile_and_cancel_before_dialog(self):
        b = self.bridge()
        b._select_clip_or_media('clip', str(self.video))
        with patch.object(b._media, 'start') as cut, patch.object(b._media, 'start_compilation') as compile_, \
                patch.object(b._media, 'cancel') as cancel:
            self.assertIn('error', b.trim_media('clip', 1, 2))
            self.assertIn('error', b.compile_media('clip', [[1, 2]]))
            self.assertFalse(b.cancel_trim('clip'))
            cut.assert_not_called(); compile_.assert_not_called(); cancel.assert_not_called()
        token = b.report_fixture('clip')['document_id']
        b.activate_clip_document(token)
        self.assertIn('error', b.export_clip(token, ['evidence'], None, [], b._clip_selection))

    def test_partidos_shared_cuts_and_compilation_still_work(self):
        b = self.bridge()
        b._select_clip_or_media('partidos', str(self.video))
        cut, compiled = self.root/'partido-cut.mp4', self.root/'partido-compiled.mp4'
        class Window:
            path = cut
            def create_file_dialog(self, *args, **kwargs): return [str(self.path)]
        b._window = Window()
        try:
            self.assertTrue(b.trim_media('partidos', 2.375, 3.125)['started'])
            wait_for(lambda:not b._media.state()['busy'])
            self.assertTrue(cut.is_file(), b._media.state())
            b._window.path = compiled
            self.assertTrue(b.compile_media('partidos', [[1,2],[4,5]])['started'])
            wait_for(lambda:not b._media.state()['busy'])
            self.assertTrue(compiled.is_file(), b._media.state())
            duration = float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration',
                '-of','default=nw=1:nk=1',str(cut)]))
            self.assertLess(abs(duration-.75), .11)
            self.assertEqual(hashlib.sha256(self.video.read_bytes()).hexdigest(), self.original)
        finally:
            cut.unlink(missing_ok=True); compiled.unlink(missing_ok=True)

    def test_real_pdf_png_svg_zip_and_intact_original(self):
        b = self.bridge()
        s = b._select_clip_or_media('clip', str(self.video))
        self.assertTrue(b.analyze_clip('', '', OPTIONS))
        wait_for(lambda:not b.clip_result()['busy'])
        doc = b._documents[b.clip_result()['result']['document_id']][1]
        identity = b._clip_source
        source = {'fd':b._media.fd,'identity':identity,'duration':12,'suffix':'.mp4'}
        output = self.root/'bundle.zip'
        job = ClipExport()
        job.start(output, doc, ['pdf','report','extra','png','svg','original','json'],
                  [CHART], [CHART], source)
        wait_for(lambda:not job.state()['busy'], 60)
        try:
            self.assertTrue(output.exists(), job.state())
            with zipfile.ZipFile(output) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(set(z.namelist()), {'informe.pdf','informe.md','respuesta.md','grafico.png',
                    'grafico.svg','original.mp4','tecnico.json'})
                self.assertEqual(hashlib.sha256(z.read('original.mp4')).hexdigest(), self.original)
                self.assertTrue(z.read('grafico.png').startswith(b'\x89PNG\r\n\x1a\n'))
                safe_svg(z.read('grafico.svg').decode())
                self.assertEqual(decode_archive(z.read('tecnico.json')), doc)
                self.assertIn('Lectura', z.read('informe.md').decode())
                pdf = self.root/'inspect.pdf'; pdf.write_bytes(z.read('informe.pdf'))
                self.assertTrue(pdf.read_bytes().startswith(b'%PDF'))
                if shutil.which('pdftotext'):
                    text = subprocess.check_output(['pdftotext',str(pdf),'-']).decode()
                    self.assertIn('V02',text); self.assertIn('Pase sintético',text)

            self.assertEqual(hashlib.sha256(self.video.read_bytes()).hexdigest(), self.original)
        finally:
            for path in (output,self.root/'inspect.pdf'): path.unlink(missing_ok=True)


if __name__ == '__main__': unittest.main()
