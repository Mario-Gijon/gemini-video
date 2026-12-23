"""Synthetic FFplay window, descriptor, restart and cleanup under private Xvfb."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
(ROOT / "scratch" / "h3-captures").mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT))
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-ffplay-') as tmp:
        env = {'PATH':'/usr/bin:/bin', 'HOME':tmp, 'LANG':'C.UTF-8', 'SDL_AUDIODRIVER':'dummy',
               'XDG_CONFIG_HOME':tmp, 'XDG_CACHE_HOME':tmp, 'PYTHONDONTWRITEBYTECODE':'1'}
        raise SystemExit(subprocess.run(['xvfb-run','-a','-s','-screen 0 1024x768x24',sys.executable,__file__,'--inside'],cwd=ROOT,env=env,timeout=60).returncode)
from gemini_video.local_media import LocalMedia

x = ctypes.CDLL('libX11.so.6')
x.XOpenDisplay.argtypes = [ctypes.c_char_p]; x.XOpenDisplay.restype = ctypes.c_void_p
x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]; x.XDefaultRootWindow.restype = ctypes.c_ulong
x.XQueryTree.argtypes = [ctypes.c_void_p,ctypes.c_ulong,ctypes.POINTER(ctypes.c_ulong),ctypes.POINTER(ctypes.c_ulong),ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),ctypes.POINTER(ctypes.c_uint)]
x.XFetchName.argtypes = [ctypes.c_void_p,ctypes.c_ulong,ctypes.POINTER(ctypes.c_void_p)]
x.XFree.argtypes = [ctypes.c_void_p]
x.XCloseDisplay.argtypes = [ctypes.c_void_p]
display = x.XOpenDisplay(None)
assert display

def names(window):
    found = []
    title = ctypes.c_void_p()
    if x.XFetchName(display, window, ctypes.byref(title)) and title.value:
        found.append(ctypes.string_at(title.value).decode('utf-8', 'replace')); x.XFree(title)
    root = ctypes.c_ulong(); parent = ctypes.c_ulong(); children = ctypes.POINTER(ctypes.c_ulong)(); count = ctypes.c_uint()
    if x.XQueryTree(display, window, ctypes.byref(root), ctypes.byref(parent), ctypes.byref(children), ctypes.byref(count)):
        for i in range(count.value): found.extend(names(children[i]))
        if children: x.XFree(children)
    return found

def wait_window():
    until = time.monotonic() + 10
    while time.monotonic() < until:
        if 'Gemini Video - reproduccion local' in names(x.XDefaultRootWindow(display)): return
        time.sleep(.1)
    raise AssertionError('No FFplay window appeared')

with tempfile.TemporaryDirectory() as tmp:
    source = Path(tmp)/'synthetic.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=15:duration=20',
                    '-f','lavfi','-i','sine=duration=20','-c:v','libx264','-g','15','-c:a','aac','-y',str(source)],check=True)
    media = LocalMedia()
    try:
        media.select(str(source)); assert media.play(3.0)
        first = media.player; wait_window(); assert first.poll() is None
        time.sleep(1)
        # Capture actual window in an isolated X server; no real desktop/audio involved.
        capture = ROOT/'scratch'/'h3-captures'/'ffplay-xvfb.png'
        subprocess.run(['ffmpeg','-v','error','-f','x11grab','-video_size','1024x768','-i',os.environ['DISPLAY'],
                        '-frames:v','1','-y',str(capture)],check=True)
        # Compare the displayed synthetic frame with source frames. FFplay seeks
        # to a keyframe, so this fixture deliberately has one each second.
        screen = subprocess.check_output(['ffmpeg','-v','error','-i',str(capture),'-vf','crop=320:180:352:294',
                                          '-f','rawvideo','-pix_fmt','gray','-'])
        scores = []
        for tick in range(0, 31):
            at = tick / 5
            frame = subprocess.check_output(['ffmpeg','-v','error','-ss',str(at),'-i',str(source),'-frames:v','1',
                                             '-f','rawvideo','-pix_fmt','gray','-'])
            scores.append((sum(abs(a-b) for a,b in zip(screen,frame))/len(frame), at))
        matched = min(scores)[1]
        assert 3.0 <= matched <= 5.2, ('Unexpected displayed source frame', matched)
        assert media.play(7.0); assert first.poll() is not None
        second = media.player; wait_window(); assert second.poll() is None
        media.close(); assert second.poll() is not None and not media.state()['playing']
        print('FFplay native window, displayed seek frame, restart and close: PASS')
    finally: media.close()
x.XCloseDisplay(display)
