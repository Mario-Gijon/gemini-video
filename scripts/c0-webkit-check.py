"""Default application entrypoint, native chooser and mocked Clips generation."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-c0-webkit-', ignore_cleanup_errors=True) as tmp:
        base = Path(tmp); (base/'runtime').mkdir(mode=0o700)
        env = {'PATH':'/usr/bin:/bin', 'HOME':tmp, 'LANG':'C.UTF-8', 'GDK_BACKEND':'x11',
               'XDG_RUNTIME_DIR':str(base/'runtime'), 'XDG_CONFIG_HOME':str(base/'config'),
               'XDG_CACHE_HOME':str(base/'cache'), 'XDG_DATA_HOME':str(base/'data'),
               'GSETTINGS_BACKEND':'memory', 'GIO_USE_VFS':'local', 'NO_AT_BRIDGE':'1',
               'SDL_AUDIODRIVER':'dummy', 'PYTHONDONTWRITEBYTECODE':'1'}
        raise SystemExit(subprocess.run(['xvfb-run','-a','dbus-run-session','--',
            sys.executable,__file__,'--inside'],cwd=ROOT,env=env,timeout=40).returncode)

from dataclasses import replace
import json
from unittest.mock import patch
import gi
gi.require_version('Gtk','3.0')
from gi.repository import GLib, Gtk
from gemini_video import __main__, webview_app
from gemini_video.clip_fixtures import advanced_clip_fixture
from gemini_video.session import demo_run
from gemini_video.web_bridge import Bridge
from gemini_video.worker import WorkerError

calls, ok = [], []
scenario = ['STOP']


def dispatch(path, prompt, options, progress):
    calls.append((scenario[0], prompt))
    r = demo_run(path, prompt, options, progress)
    if scenario[0] == 'ERROR': raise WorkerError('generation_failed')
    if scenario[0] == 'MAX_TOKENS':
        raw = ('{"contract":"gemini-video-clips","version":1,"metadata":{"duration_s":2},'
               '"coordinate_system":null,"event_types":[{"id":"type","category":"other","label":"Acción"}],'
               '"events":[{"id":"e","time_s":1,"type_id":"type","description":"Visible","basis":"observed",'
               '"evidence_ids":["future"]},')
        return replace(r, text=raw, finish_reason='MAX_TOKENS', partial=True)
    data = advanced_clip_fixture()
    data['report_markdown'] = '## Lectura\n\n<script>window.pwned=1</script> ![x](file:///tmp/x)'
    return replace(r, text=json.dumps(data, ensure_ascii=False))


def wait(fn):
    deadline = time.monotonic() + 18
    while time.monotonic() < deadline:
        if fn(): return
        time.sleep(.1)
    raise TimeoutError('WebKit condition')


def checks(window, bridge):
    js = window.evaluate_js
    try:
        wait(lambda: window.events.loaded.is_set()); wait(lambda: js('connected'))
        bridge.profile_action('add', None, 'Proyecto sintético')
        ident = bridge.state()['profiles'][0]['id']; bridge.profile_action('select', ident)
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder)/'synthetic.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=160x90:r=15:d=12',
                '-c:v','libx264','-pix_fmt','yuv420p',str(video)],check=True)
            js("showSection('clips'); true")
            def choose():
                for dialog in Gtk.Window.list_toplevels():
                    if isinstance(dialog, Gtk.FileChooserDialog) and dialog.get_visible():
                        dialog.set_filename(str(video))
                        if dialog.get_filename() != str(video): return True
                        dialog.response(Gtk.ResponseType.OK); return False
                return True
            GLib.timeout_add(200, choose)
            js("document.querySelector('#clip-drop button').click(); true")
            wait(lambda: js("document.querySelector('.clip-file-info .filename').textContent.includes('synthetic.mp4')"))
            assert not calls
            js("document.querySelectorAll('.clip-extra textarea')[1].value='Foco sintético'; document.querySelectorAll('.clip-extra textarea')[1].dispatchEvent(new Event('input')); true")
            wait(lambda: js("!document.querySelector('.clip-action button').disabled"))
            js("document.querySelector('.clip-action button').click(); true")
            wait(lambda: js("reportState.clips.dto && !reportState.clips.pending"))
            assert len(calls) == 1
            payload = calls[0][1].split('<user_data_json>\n')[1].split('\n</user_data_json>')[0]
            assert json.loads(payload)['focus'] == 'Foco sintético'
            assert js("document.querySelector('.clip-results').textContent.includes('Lectura')")
            assert js("!window.pwned && !document.querySelector('.clip-results script') && !document.querySelector('.clip-results img')")
            assert js("document.querySelector('.clip-results').textContent.includes('Respuesta al foco')")
            for reason in ('MAX_TOKENS', 'ERROR'):
                scenario[0] = reason
                wait(lambda: js("!document.querySelector('.clip-action button').disabled"))
                js("document.querySelector('.clip-action button').click(); true")
                wait(lambda: js("!reportState.clips.pending"))
                assert len(calls) == ('STOP','MAX_TOKENS','ERROR').index(reason) + 1
                if reason == 'MAX_TOKENS':
                    assert bridge._report_results['clip']['dto']['report']['sections'][0]['clip_recovery']['events'] == 'partial'
                    assert js("document.querySelector('.clip-results').textContent.includes('referencia no disponible')")
            print('PASS default entrypoint, native chooser, safe Markdown, STOP/MAX_TOKENS/error, 3 dispatches', flush=True)
            ok.append(True)
    except Exception: traceback.print_exc()
    finally:
        # A pending GTK close event can occasionally be vetoed during teardown.
        # The test has finished all work and owns this private window.
        from webview.platforms.gtk import BrowserView
        def finish_window():
            native = BrowserView.instances.get(window.uid)
            if native and native.close_window(): return True
            return False
        bridge._media.close()
        GLib.timeout_add(200, finish_window)


original_run = webview_app.run
with patch.object(webview_app, 'Bridge', side_effect=lambda **_: Bridge(demo=True, dispatch=dispatch)), \
     patch.object(webview_app, 'run', side_effect=lambda **kw: original_run(_test=checks, **kw)), \
     patch('gemini_video.session.make_sdk_client', side_effect=AssertionError('SDK forbidden')), \
     patch.object(sys, 'argv', ['gemini_video']):
    __main__.main()
raise SystemExit(0 if ok else 1)
