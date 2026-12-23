import json
import subprocess
import unittest
from copy import deepcopy
from gemini_video.clip_contract import clip_prompt, validate_clip
from gemini_video.clip_fixtures import tracking_clip_fixture
from gemini_video.clip_structure import recover_complete_clip
from gemini_video.clip_recovery import recover_clip_prefix
from gemini_video.report import ReportError
from gemini_video.clip_export import validate_view_state

class TrackingTests(unittest.TestCase):
    def test_prompt(self):
        off, on = clip_prompt(), clip_prompt(tracking=True)
        self.assertNotIn('Añade tracking_samples', off)
        self.assertIn('Añade tracking_samples', on)
        self.assertTrue(on.startswith(off.split('Contexto y foco')[0]))
    def test_contract_recovery(self):
        d=tracking_clip_fixture()
        validate_clip(d,12)
        d['tracking_samples'][1]['carrier_id']='pc'
        with self.assertRaises(ReportError): validate_clip(d,12)
        fixed,_=recover_complete_clip(d,12)
        self.assertNotIn('carrier_id',fixed['tracking_samples'][1])
        self.assertEqual(len(fixed['tracking_samples']),4)
        self.assertEqual(fixed['movements'],d['movements'])
    def test_tracks(self):
        js="""const assert=require('node:assert/strict');
        const {trackingTracks,trackAt,reconstruction}=require('./gemini_video/web/clip_visuals.js');
        let s='';process.stdin.on('data',x=>s+=x);process.stdin.on('end',()=>{
          const d=JSON.parse(s), t=trackingTracks(d);
          assert.equal(trackAt(t.get('pa'),.5).point.x,13);
          assert.equal(trackAt(t.get(''),.5).player,'pa');
          assert.equal(trackAt(t.get('pa'),2.5),null);
          assert.equal(trackAt(t.get(''),2),null);
          assert.notEqual(trackAt(reconstruction(d).get('pa'),.5).point.x,13);
        });"""
        p=subprocess.run(['node','-e',js],input=json.dumps(tracking_clip_fixture()),text=True,capture_output=True)
        self.assertEqual(p.returncode,0,p.stderr)
    def test_partial(self):
        d=tracking_clip_fixture()
        d['tracking_samples'][1]['carrier_id']='pc'
        raw=json.dumps(d)[:-1]+', "ball_positions":'
        fixed,states,notes=recover_clip_prefix(raw,12)
        self.assertNotIn('carrier_id',fixed['tracking_samples'][1])
        self.assertEqual(states['tracking_samples'],'partial')
        self.assertTrue(any(n['field']=='carrier_id' for n in notes))
    def test_view_state(self):
        d=tracking_clip_fixture()
        v={'key':'V19','filter':{'team':'','player':'','from':0,'to':12},'selected':'',
           'cursor':1,'follow':False,'loop':False,'interpolation':False,'cameraConfirmed':False,
           'densityMode':'','page':0,'categoryPage':0,'tracking':True}
        self.assertEqual(validate_view_state(v,d),v)
        old=deepcopy(d);old.pop('tracking_samples')
        with self.assertRaises(ValueError):validate_view_state(v,old)
