import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest import mock
from gemini_video.local_media import LocalMedia, valid_compilation

class CompilationTest(unittest.TestCase):
    def test_order_bounds_collision_cancel_and_original(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); source = root/'source.mp4'; dest = root/'compilation.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=160x90:rate=20:duration=4','-f','lavfi','-i','sine=frequency=440:duration=4','-c:v','libx264','-c:a','aac','-y',str(source)],check=True)
            before = hashlib.sha256(source.read_bytes()).digest(); media=LocalMedia(); media.select(str(source))
            def wait():
                deadline=time.monotonic()+30
                while media.state()['busy'] and time.monotonic()<deadline: time.sleep(.02)
                self.assertFalse(media.state()['busy']); return media.state()['status']
            try:
                for invalid in ([], [[0,0]], [[0,5]], [[True,1]], [[0,float('nan')]], [[0,1]]*21, 'bad'):
                    self.assertFalse(valid_compilation(invalid,4)); self.assertFalse(media.start_compilation(str(dest),invalid))
                self.assertFalse(valid_compilation([[0,3601]],7200))
                ranges=[[2,3],[0,1],[.5,1.5]]  # explicit order and permitted overlap
                self.assertTrue(media.start_compilation(str(dest),ranges)); self.assertEqual(wait(),'Compilación guardada.')
                data=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type','-of','json',str(dest)]))
                self.assertAlmostEqual(float(data['format']['duration']),3,delta=.12); self.assertIn('audio',[s['codec_type'] for s in data['streams']])
                def pixels(path, seek): return subprocess.check_output(['ffmpeg','-v','error','-ss',str(seek),'-i',str(path),'-frames:v','1','-f','rawvideo','-pix_fmt','gray','-'])
                for source_t, output_t in [(2.25,.25),(.25,1.25),(.75,2.25)]:
                    a,b=pixels(source,source_t),pixels(dest,output_t); self.assertEqual(len(a),len(b)); self.assertLess(sum(abs(x-y) for x,y in zip(a,b))/len(a),7)
                previous=dest.read_bytes(); self.assertTrue(media.start_compilation(str(dest),[[0,1]])); self.assertIn('ya existe',wait()); self.assertEqual(dest.read_bytes(),previous)
                with media.lock:
                    self.assertTrue(media.start_compilation(str(root/'cancel.mp4'),[[0,4]])); self.assertTrue(media.cancel())
                self.assertIn('cancelada',wait()); self.assertFalse((root/'cancel.mp4').exists()); self.assertFalse(list(root.glob('.gemini-video-*')))
                with mock.patch('gemini_video.local_media.subprocess.Popen',side_effect=OSError()):
                    self.assertTrue(media.start_compilation(str(root/'fail.mp4'),[[0,1]])); self.assertIn('No se pudo',wait()); self.assertFalse((root/'fail.mp4').exists())
                # Twenty independently bounded inputs may hit FFmpeg's 128-frame
                # graph guard; either successful output or a clean failure is valid.
                many = root/'many.mp4'; self.assertTrue(media.start_compilation(str(many), [[3,4],[0,1]]*10))
                status = wait()
                if status == 'Compilación guardada.':
                    many_info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','json',str(many)]))
                    self.assertAlmostEqual(float(many_info['format']['duration']),20,delta=.4)
                else:
                    self.assertIn('No se pudo',status); self.assertFalse(many.exists())
                self.assertFalse(list(root.glob('.gemini-video-*')))
                self.assertEqual(before,hashlib.sha256(source.read_bytes()).digest())
            finally: media.close()

    def test_video_without_audio(self):
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/'silent.mp4'; dest=Path(d)/'joined.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=blue:s=64x64:r=10:d=2','-c:v','libx264','-y',str(source)],check=True)
            media=LocalMedia(); media.select(str(source))
            try:
                self.assertTrue(media.start_compilation(str(dest),[[1,2],[0,1]]))
                deadline=time.monotonic()+30
                while media.state()['busy'] and time.monotonic()<deadline: time.sleep(.02)
                self.assertEqual(media.state()['status'],'Compilación guardada.')
                info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type','-of','json',str(dest)]))
                self.assertAlmostEqual(float(info['format']['duration']),2,delta=.15)
                self.assertEqual([x['codec_type'] for x in info['streams']],['video'])
            finally: media.close()

    def test_distant_reverse_inputs_bound_to_selected_descriptor(self):
        import array
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); source = root/'source.mp4'; original = root/'original.mp4'; dest = root/'distant.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=128x72:rate=12:duration=60',
                            '-f','lavfi','-i','sine=frequency=440:sample_rate=16000:duration=60',
                            '-c:v','libx264','-preset','ultrafast','-g','120','-c:a','aac','-y',str(source)],check=True)
            before = hashlib.sha256(source.read_bytes()).digest()
            media = LocalMedia(); media.select(str(source)); source.rename(original)
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=red:s=128x72:r=12:d=1',
                            '-c:v','libx264','-y',str(source)],check=True)
            replacement = hashlib.sha256(source.read_bytes()).digest()
            ranges = [[51,52], [1,2], [1.5,2.5]]; calls=[]
            real_popen = subprocess.Popen
            def watch(cmd, *args, **kwargs):
                if cmd[0] == 'ffmpeg': calls.append((list(cmd), kwargs.get('pass_fds')))
                return real_popen(cmd, *args, **kwargs)
            try:
                with mock.patch('gemini_video.local_media.subprocess.Popen', side_effect=watch):
                    self.assertTrue(media.start_compilation(str(dest), ranges))
                    deadline = time.monotonic() + 40
                    while media.state()['busy'] and time.monotonic() < deadline: time.sleep(.02)
                    self.assertEqual(media.state()['status'], 'Compilación guardada.')
                self.assertEqual(len(calls), 1)
                command, passed = calls[0]
                self.assertEqual(command[command.index('-filter_buffered_frames')+1], '128')
                self.assertEqual(command[command.index('-filter_complex_threads')+1], '2')
                inputs = [command[i+1] for i, arg in enumerate(command) if arg == '-i']
                self.assertEqual(len(inputs), len(ranges)); self.assertEqual(len(set(inputs)), 1)
                self.assertTrue(inputs[0].startswith('/proc/self/fd/'))
                self.assertIn(int(inputs[0].rsplit('/',1)[1]), passed)
                self.assertEqual(command.count('-ss'), len(ranges)); self.assertEqual(command.count('-t'), len(ranges)); self.assertEqual(command.count('-threads'), len(ranges)+1); self.assertEqual(command.count('-protocol_whitelist'), len(ranges))
                self.assertNotIn(str(source), command); self.assertNotIn(str(original), command)
                info = json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type','-of','json',str(dest)]))
                self.assertAlmostEqual(float(info['format']['duration']), 3, delta=.2)
                self.assertIn('audio', [s['codec_type'] for s in info['streams']])
                def pixels(path, seek):
                    return subprocess.check_output(['ffmpeg','-v','error','-ss',str(seek),'-i',str(path),'-frames:v','1','-f','rawvideo','-pix_fmt','gray','-'])
                for input_t, output_t in ((51.25,.25), (1.25,1.25), (1.75,2.25)):
                    a,b = pixels(original,input_t),pixels(dest,output_t)
                    self.assertEqual(len(a),len(b)); self.assertLess(sum(abs(x-y) for x,y in zip(a,b))/len(a), 10)
                sound = array.array('h'); sound.frombytes(subprocess.check_output(['ffmpeg','-v','error','-i',str(dest),'-map','0:a:0','-f','s16le','-ac','1','-ar','16000','-']))
                self.assertGreater(len(sound), 40000)
                for second in (0,1,2):
                    chunk = sound[second*16000:(second+1)*16000]
                    self.assertGreater(sum(abs(x) for x in chunk)/len(chunk), 100)
                self.assertEqual(hashlib.sha256(original.read_bytes()).digest(), before)
                self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), replacement)
            finally: media.close()
