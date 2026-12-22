"""Offline native chooser and trim smoke with a generated video and isolated WebKit."""
import os, subprocess, sys, tempfile, time, traceback
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-h3-') as tmp:
        base = Path(tmp); (base/'runtime').mkdir(mode=0o700)
        env = {'PATH':'/usr/bin:/bin', 'HOME':tmp, 'LANG':'C.UTF-8', 'GDK_BACKEND':'x11',
               'XDG_RUNTIME_DIR':str(base/'runtime'), 'XDG_CONFIG_HOME':str(base/'config'),
               'XDG_CACHE_HOME':str(base/'cache'), 'XDG_DATA_HOME':str(base/'data'),
               'GSETTINGS_BACKEND':'memory', 'GIO_USE_VFS':'local', 'SDL_AUDIODRIVER':'dummy', 'NO_AT_BRIDGE':'1', 'PYTHONDONTWRITEBYTECODE':'1'}
        raise SystemExit(subprocess.run(['xvfb-run','-a','dbus-run-session','--',sys.executable,__file__,'--inside'],cwd=ROOT,env=env,timeout=90).returncode)
from unittest.mock import patch
from gemini_video import __main__, webview_app
from gemini_video.web_bridge import Bridge
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import GLib, Gtk
ok = []
def wait(fn):
    until = time.monotonic() + 20
    while time.monotonic() < until:
        if fn(): return
        time.sleep(.1)
    raise TimeoutError('WebKit condition')
def checks(window, bridge):
    js = window.evaluate_js
    try:
        with tempfile.TemporaryDirectory() as tmp:
            source, dest = Path(tmp)/'synthetic.mp4', Path(tmp)/'cut.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=160x90:rate=15:duration=4',
                            '-f','lavfi','-i','sine=duration=4','-c:v','libx264','-c:a','aac','-y',str(source)],check=True)
            wait(lambda: window.events.loaded.is_set()); wait(lambda: js('connected'))
            js("showSection('clips'); true")
            def choose_source():
                for dialog in Gtk.Window.list_toplevels():
                    if isinstance(dialog, Gtk.FileChooserDialog) and dialog.get_visible():
                        dialog.set_filename(str(source))
                        if dialog.get_filename() != str(source): return True
                        dialog.response(Gtk.ResponseType.OK); return False
                return True
            GLib.timeout_add(200, choose_source)
            js("document.querySelector('.media-panel button').click(); true")
            wait(lambda: js("document.querySelector('.media-name').textContent.includes('synthetic.mp4')"))
            js("document.querySelector('.toolbar-buttons button').click(); true")
            wait(lambda: js("document.querySelectorAll('.event').length === 3"))
            assert not js("document.querySelector('.event-play') !== null")
            js("reportState.clips.dto.report.sections[0].events[0].time_s = 1; document.querySelector('.media-verify input').click(); true")
            wait(lambda: js("document.querySelector('.event-play') !== null"))
            js("document.querySelector('.event-play').click(); true")
            wait(lambda: bridge._media.state()['playing'])
            js("document.querySelectorAll('.media-controls')[0].querySelectorAll('button')[1].click(); true")
            wait(lambda: not bridge._media.state()['playing'])
            js("document.querySelectorAll('.media-controls')[1].querySelectorAll('input')[0].value='1'; document.querySelectorAll('.media-controls')[1].querySelectorAll('input')[1].value='2.5'; true")
            def choose_output():
                for dialog in Gtk.Window.list_toplevels():
                    if isinstance(dialog, Gtk.FileChooserDialog) and dialog.get_visible():
                        dialog.set_current_folder(tmp); dialog.set_current_name('cut.mp4')
                        dialog.response(Gtk.ResponseType.OK); return False
                return True
            GLib.timeout_add(200, choose_output)
            js("document.querySelector('.media-controls .primary').click(); true")
            wait(lambda: dest.exists() and not bridge._media.state()['busy'])
            assert bridge._media.state()['status'] == 'Recorte guardado.'
            assert float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',str(dest)])) > 1.45
            print('WebKit native selection and trim PASS', flush=True); ok.append(True)
    except Exception: traceback.print_exc()
    finally: window.destroy()
original = webview_app.run
with patch.object(webview_app,'Bridge',side_effect=lambda **_: Bridge(demo=True)), patch.object(webview_app,'run',side_effect=lambda **kwargs: original(_test=checks,**kwargs)), patch.object(sys,'argv',['gemini_video']):
    __main__.main()
raise SystemExit(0 if ok else 1)
