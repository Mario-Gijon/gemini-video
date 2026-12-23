"""Local export tests using invented data. Set UX_TEST_DIR to a new private scratch directory."""
import hashlib
import json
import os
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch
import uuid
import zipfile

from gemini_video.archive import decode_archive
from gemini_video.clip_export import ClipExport, validate_charts, validate_view_state
from gemini_video.clip_fixtures import advanced_clip_dto, advanced_clip_partial_dto
from gemini_video.local_media import source_digest


def document(dto):
    return {'format':'gemini-video-document','version':1,
            'current':{'origin':'imported','report':dto['report'],'result':None},'attempts':[]}


def chart():
    return {'id':'V01','note':'Balón en el tiempo · muestra sintética',
            'svg':'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 500"><rect x="1" y="1" width="50" height="50" fill="#abcdef"/></svg>'}


def finish(job):
    limit=time.monotonic()+120
    while job.state()['busy'] and time.monotonic()<limit:
        time.sleep(.05)
    assert not job.state()['busy'], 'export timeout'
    return job.state()


@unittest.skipUnless(os.environ.get('UX_TEST_DIR'), 'requires an isolated scratch directory')
class BundleTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(os.environ['UX_TEST_DIR'])/str(uuid.uuid4())
        self.root.mkdir(mode=0o700)
        self.doc=document(advanced_clip_dto())
        self.job=ClipExport()

    def test_complete_bundle_and_no_overwrite(self):
        src=self.root/'sintetico.mp4'
        with src.open('xb') as f: f.write(b'video sintetico sin contenido audiovisual')
        with src.open('rb') as f:
            identity=source_digest(f.fileno())
            source={'fd':f.fileno(),'identity':identity,'suffix':'.mp4'}
            c=chart()
            validate_charts([c],{'V01'},snapshots=True)
            out=self.root/'completo.zip'
            view={'key':'V01','filter':{'team':'ta','player':'','from':1,'to':4},
                  'selected':'b1@2@','cursor':2,'follow':False,'loop':True,
                  'interpolation':False,'cameraConfirmed':False,'densityMode':'','page':0,'categoryPage':0}
            validate_view_state(view,self.doc['current']['report']['sections'][0]['advanced_clip'])
            self.assertTrue(self.job.start(out,self.doc,['json','report','pdf','charts_svg','charts_png','original'],None,[c],source,view_state=view))
            self.assertEqual(finish(self.job)['progress'],1)
            with zipfile.ZipFile(out) as z:
                self.assertEqual(set(z.namelist()),{'tecnico.json','informe.md','informe.pdf','vista-V01-01.svg','vista-V01-01.png','vistas.json','original.mp4'})
                self.assertEqual(hashlib.sha256(z.read('original.mp4')).hexdigest(),identity['sha256'])
                self.assertEqual(decode_archive(z.read('tecnico.json')),self.doc)
                self.assertEqual(json.loads(z.read('vistas.json'))['snapshots'][0]['id'],'V01')
                self.assertEqual(json.loads(z.read('vistas.json'))['view_state'],view)
                self.assertTrue(z.read('informe.pdf').startswith(b'%PDF'))
                self.assertTrue(z.read('vista-V01-01.png').startswith(b'\x89PNG'))
            digest=hashlib.sha256(out.read_bytes()).digest()
            with self.assertRaises(ValueError):
                self.job.start(out,self.doc,['json'],None,[],None)
            self.assertEqual(hashlib.sha256(out.read_bytes()).digest(),digest)

    def test_partial_native_reopens(self):
        doc=document(advanced_clip_partial_dto())
        out=self.root/'parcial.json'
        self.assertTrue(self.job.start(out,doc,['json'],None,[],None))
        self.assertEqual(finish(self.job)['progress'],1)
        self.assertEqual(decode_archive(out.read_bytes()),doc)
        self.assertTrue(doc['current']['report']['sections'][0]['partial'])

    def test_cancel_does_not_publish(self):
        entered,release=threading.Event(),threading.Event()
        def slow_png(svg,path):
            entered.set()
            if not release.wait(10): raise ValueError('timeout')
            path.write_bytes(b'synthetic')
        out=self.root/'cancelado.zip'
        with patch('gemini_video.clip_export.png_chart',slow_png):
            self.assertTrue(self.job.start(out,self.doc,['charts_png'],None,[chart()],None))
            try:
                self.assertTrue(entered.wait(10))
                self.assertTrue(self.job.cancel())
            finally: release.set()
            self.assertEqual(finish(self.job)['progress'],0)
        self.assertFalse(out.exists())

    def test_reject_unsafe_and_duplicate_snapshots(self):
        bad=dict(chart(),svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><script/></svg>')
        for items in ([bad],[chart(),chart()],[dict(chart(),id='V04')]):
            with self.assertRaises(ValueError): validate_charts(items,{'V01'},snapshots=True)
        with self.assertRaises(ValueError):
            validate_view_state({'key':'V01','filter':{'team':'missing','player':'','from':0,'to':4},
                'selected':'','cursor':0,'follow':False,'loop':False,'interpolation':False,
                'cameraConfirmed':False,'densityMode':'','page':0,'categoryPage':0},
                self.doc['current']['report']['sections'][0]['advanced_clip'])


if __name__=='__main__': unittest.main()
