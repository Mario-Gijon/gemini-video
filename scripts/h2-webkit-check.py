"""Capture the real default WebKit entrypoint with disposable synthetic state."""
import os, subprocess, sys, tempfile, time, traceback, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
(ROOT / "scratch" / "h2-captures").mkdir(parents=True, exist_ok=True)
sys.path.insert(0,str(ROOT))
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-h2-webkit-') as tmp:
        base=Path(tmp); (base/'runtime').mkdir(mode=0o700)
        env={'PATH':'/usr/bin:/bin','HOME':tmp,'LANG':'C.UTF-8','GDK_BACKEND':'x11','XDG_RUNTIME_DIR':str(base/'runtime'),'XDG_CONFIG_HOME':str(base/'config'),'XDG_CACHE_HOME':str(base/'cache'),'XDG_DATA_HOME':str(base/'data'),'GSETTINGS_BACKEND':'memory','GIO_USE_VFS':'local','NO_AT_BRIDGE':'1','PYTHONDONTWRITEBYTECODE':'1'}
        raise SystemExit(subprocess.run(['xvfb-run','-a','dbus-run-session','--',sys.executable,__file__,'--inside'],cwd=ROOT,env=env,timeout=120).returncode)
from threading import Event
from unittest.mock import patch
from gemini_video import __main__, webview_app
from gemini_video.web_bridge import Bridge
from gi.repository import GLib, WebKit2, Gtk
from webview.platforms.gtk import BrowserView
ok=[]
def wait(fn):
    until=time.monotonic()+15
    while time.monotonic()<until:
        value=fn()
        if value: return value
        time.sleep(.1)
    raise TimeoutError('WebKit condition')
def checks(window, bridge):
    js=window.evaluate_js
    def capture(name):
        done=Event(); errors=[]
        def start():
            view=BrowserView.instances[window.uid].webview
            def finish(obj,result):
                try: obj.get_snapshot_finish(result).write_to_png(str(ROOT/'scratch'/'h2-captures'/name))
                except Exception as e: errors.append(e)
                done.set()
            view.get_snapshot(WebKit2.SnapshotRegion.VISIBLE,WebKit2.SnapshotOptions.NONE,None,finish)
            return False
        GLib.idle_add(start); assert done.wait(10) and not errors
    try:
        wait(lambda: window.events.loaded.is_set()); wait(lambda: js('connected'))
        bridge.profile_action('add',None,'Proyecto ficticio'); ident=bridge.state()['profiles'][0]['id']; bridge.profile_action('select',ident)
        wait(lambda: js('current && current.selected'))
        js("document.getElementById('prompt').value='Escena sintética'; document.getElementById('prompt').dispatchEvent(new Event('input')); document.getElementById('analyze').click(); true")
        wait(lambda: bridge.state()['result']); wait(lambda: js("document.querySelector('#output h2')"))
        for width,height in [(480,700),(760,800),(1180,800),(1440,900)]:
            window.resize(width,height); wait(lambda: abs(js('innerWidth')-width)<=24)
            js("showSection('playground'); true"); time.sleep(.3); capture(f'webkit-{width}-playground.png')
            for name in ('clips','partidos','jugadores'):
                js("showSection('"+name+"'); document.querySelector('.toolbar-buttons button').click(); true")
                wait(lambda: js("document.querySelectorAll('.event').length === 3"))
                assert js("document.documentElement.scrollWidth <= innerWidth && document.querySelector('.workspace').scrollWidth <= document.querySelector('.workspace').clientWidth")
                capture(f'webkit-{width}-{name}.png')
            print('WebKit',width,'PASS',flush=True)
        # Exercise the native file chooser and bridge with a synthetic report.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'selected.json'
            path.write_text(json.dumps({'version':1, 'sections':[{'id':'s', 'kind':'clip', 'source_text':'Informe seleccionado sintético', 'partial':False}]}, ensure_ascii=False))
            def choose():
                for dialog in Gtk.Window.list_toplevels():
                    if isinstance(dialog, Gtk.FileChooserDialog) and dialog.get_visible():
                        dialog.set_filename(str(path))
                        if dialog.get_filename() != str(path): return True
                        dialog.response(Gtk.ResponseType.OK); return False
                return True
            js("showSection('clips'); true")
            GLib.timeout_add(200, choose)
            js("document.querySelector('.toolbar-buttons .primary').click(); true")
            wait(lambda: js("document.querySelector('.report-status').textContent === 'Informe importado.'"))
            assert js("document.querySelector('.report-prose').textContent.includes('Informe seleccionado sintético')")
            def cancel():
                for dialog in Gtk.Window.list_toplevels():
                    if isinstance(dialog, Gtk.FileChooserDialog) and dialog.get_visible():
                        dialog.response(Gtk.ResponseType.CANCEL); return False
                return True
            GLib.timeout_add(200, cancel)
            js("document.querySelector('.toolbar-buttons .primary').click(); true")
            wait(lambda: js("document.querySelector('.report-status').textContent === 'Importación cancelada.'"))
            assert js("document.querySelector('.report-prose').textContent.includes('Informe seleccionado sintético')")
            print('WebKit native import and cancellation PASS', flush=True)
        ok.append(True)
    except Exception: traceback.print_exc()
    finally: window.destroy()
original=webview_app.run
with patch.object(webview_app,'Bridge',side_effect=lambda **_: Bridge(demo=True)), patch.object(webview_app,'run',side_effect=lambda **kwargs: original(_test=checks,**kwargs)), patch.object(sys,'argv',['gemini_video']):
    __main__.main()
raise SystemExit(0 if ok else 1)
