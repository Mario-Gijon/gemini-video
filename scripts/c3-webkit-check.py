"""Private GTK/WebKit C3 flow using native dialogs, synthetic media and one mock dispatch."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'scripts'))
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-c3-native-') as tmp:
        base = Path(tmp); (base/'runtime').mkdir(mode=0o700)
        env = {'PATH':'/usr/bin:/bin','HOME':tmp,'LANG':'C.UTF-8','GDK_BACKEND':'x11',
            'XDG_RUNTIME_DIR':str(base/'runtime'),'XDG_CONFIG_HOME':str(base/'config'),
            'XDG_CACHE_HOME':str(base/'cache'),'XDG_DATA_HOME':str(base/'data'),
            'GSETTINGS_BACKEND':'memory','GIO_USE_VFS':'local','NO_AT_BRIDGE':'1',
            'SDL_AUDIODRIVER':'dummy','PYTHONDONTWRITEBYTECODE':'1'}
        args = ['xvfb-run','-a','-s','-screen 0 1700x1100x24','dbus-run-session','--',
                sys.executable,__file__,'--inside',*[a for a in sys.argv[1:] if a != '--inside']]
        raise SystemExit(subprocess.run(args,env=env,cwd=ROOT,timeout=240).returncode)

import gi
gi.require_version('Gtk','3.0')
from gi.repository import GLib, Gtk, Gdk
from dataclasses import replace
from gemini_video import __main__, webview_app
from gemini_video.clip_fixtures import advanced_clip_fixture
from gemini_video.session import demo_run
from gemini_video.web_bridge import Bridge
from c2_browser_helpers import select_chart, CHECK_SVG, SCROLL_CHART

calls = []; ok = []
capture = '--capture' in sys.argv
folder = ROOT/'scratch'/'c3-captures'/'webkit'
if capture: folder.mkdir(mode=0o700,parents=True,exist_ok=True)


def dispatch(path, prompt, options, progress):
    calls.append(1)
    data = advanced_clip_fixture()
    data['custom_answer_markdown'] = 'Respuesta sintética al foco.'
    data['evidence'][0].update(start_s=2.375,end_s=3.125)
    data['report_markdown'] += '\n\n| Acción | Nota |\n| --- | --- |\n| Pase<br>interior | <script>window.__attack=1</script>Seguro |'
    return replace(demo_run(path,prompt,options,progress),text=json.dumps(data,ensure_ascii=False))


def wait(fn, seconds=25):
    deadline = time.monotonic()+seconds
    last = None
    while time.monotonic() < deadline:
        try:
            if fn(): return
        except Exception as exc: last = exc
        time.sleep(.1)
    raise TimeoutError(str(fn)+' '+str(last))


def checks(window, bridge):
    js = window.evaluate_js
    try:
        wait(lambda:window.events.loaded.is_set())
        wait(lambda:js('connected'))
        from webview.platforms.gtk import BrowserView
        native = BrowserView.instances[window.uid]
        assert native.webview.get_context().get_sandbox_enabled()
        bridge.profile_action('add',None,'Proyecto sintético')
        bridge.profile_action('select',bridge.state()['profiles'][0]['id'])
        with tempfile.TemporaryDirectory(prefix='gv-c3-flow-') as tmp:
            base = Path(tmp); source = base/'source.mp4'; other = base/'other'/'source.mp4'
            other.parent.mkdir()
            for path, pattern in ((source,'testsrc2=size=320x180:rate=20:duration=12'),
                                  (other,'color=c=red:size=320x180:rate=20:duration=12')):
                subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',pattern,
                    '-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p','-movflags','+faststart',str(path)],
                    check=True,timeout=30)
            original = source.read_bytes()
            renamed = base/'renamed.mp4'; shutil.copyfile(source,renamed)
            def dialog(path, save=False):
                def respond():
                    for d in Gtk.Window.list_toplevels():
                        if isinstance(d,Gtk.FileChooserDialog) and d.get_visible():
                            if save:
                                d.set_current_folder(str(path.parent)); d.set_current_name(path.name)
                            else:
                                d.set_filename(str(path))
                            def accept():
                                if not save and d.get_filename() != str(path): return True
                                d.response(Gtk.ResponseType.OK); return False
                            GLib.timeout_add(300,accept)
                            return False
                    return True
                GLib.timeout_add(150,respond)
            def click(selector):
                assert js("(()=>{const e=document.querySelector("+json.dumps(selector)+");if(!e||e.disabled)return false;e.click();return true})()"), selector
            js("showSection('clips'); true")
            wait(lambda:bridge._clip_active)
            dialog(source); click('#clip-drop button')
            wait(lambda:js("document.querySelector('.clip-video')?.readyState>=2"))
            click('.clip-action button')
            wait(lambda:js("!!document.querySelector('.tac-workspace') && reportState.clips.verified && !reportState.clips.pending"))
            assert len(calls)==1
            assert js("document.querySelector('.markdown-table') && !window.__attack")
            for width,height in [(480,540),(760,640),(1180,800),(1440,900)]:
                window.resize(width,height); wait(lambda:abs(js('window.innerWidth')-width)<20)
                assert js(select_chart('V16')) and js(CHECK_SVG)
                if capture:
                    js(SCROLL_CHART); time.sleep(.15); done = threading.Event()
                    def snap():
                        try:
                            win=native.window.get_window()
                            pix=Gdk.pixbuf_get_from_window(win,0,0,win.get_width(),win.get_height())
                            if pix: pix.savev(str(folder/('%d-evidence.png'%width)),'png',[],[])
                        finally: done.set()
                        return False
                    GLib.idle_add(snap); assert done.wait(5)
            wait(lambda:js("document.querySelector('.clip-video').readyState>=2 && document.querySelector('.clip-video').seekable.length>0"))
            assert js("(()=>{const s=document.querySelector('.clip-evidence-search');s.value='sin coincidencias';s.dispatchEvent(new Event('input'));return s.nextElementSibling.textContent.includes('No hay evidencias')})()")
            assert js("(()=>{const s=document.querySelector('.clip-evidence-search');s.value='ev1';s.dispatchEvent(new Event('input'));return !!s.nextElementSibling.querySelector('.clip-jump')})()")
            click('.tac-actions button')
            try:
                wait(lambda:abs(js("document.querySelector('.clip-video').currentTime")-2.375)<.06)
            except TimeoutError:
                print('Seek diagnostics:', js("JSON.stringify({time:document.querySelector('.clip-video').currentTime,ready:document.querySelector('.clip-video').readyState,status:document.querySelector('.clip-player-status').textContent,verified:reportState.clips.verified,selected:document.querySelector('.tac-actions').textContent})"),flush=True)
                raise
            assert js("!document.querySelector('.clip-tools, [data-clip-start], [data-clip-end]') && document.querySelectorAll('.tac-actions button').length===1")
            assert 'error' in bridge.trim_media('clip', 2, 3)
            assert 'error' in bridge.compile_media('clip', [[2,3]])
            assert not bridge.cancel_trim('clip')
            # Save and reopen using the actual GTK file chooser.
            archive=base/'analysis.json'; dialog(archive,True)
            click('.clip-footer > button')
            wait(archive.exists)
            click('.clip-saved summary')
            dialog(archive); click('.clip-saved .toolbar-buttons button')
            wait(lambda:js("reportState.clips.provenance.includes('Archivo abierto') && reportState.clips.verified"))
            dialog(other); click('.clip-file-info button')
            wait(lambda:js("reportState.clips.association==='mismatch'"))
            assert js('clipSeek(2)===false')
            dialog(renamed); click('.clip-file-info button')
            wait(lambda:js("reportState.clips.verified && reportState.clips.filename==='renamed.mp4'"))
            wait(lambda:js("document.querySelector('.clip-video').readyState>=2 && document.querySelector('.clip-video').seekable.length>0"))
            assert js(select_chart('V16')); click('.tac-actions button')
            try:
                wait(lambda:abs(js("document.querySelector('.clip-video').currentTime")-2.375)<.06)
            except TimeoutError:
                print('Reopened seek diagnostics:',js("JSON.stringify({time:document.querySelector('.clip-video').currentTime,ready:document.querySelector('.clip-video').readyState,status:document.querySelector('.clip-player-status').textContent,verified:reportState.clips.verified,selected:document.querySelector('.tac-actions').textContent})"),flush=True)
                raise
            # Select an explicit multi-file bundle and verify its actual contents.
            click('.clip-export summary')
            def set_format(label):
                assert js("(()=>{const e=[...document.querySelectorAll('.clip-export-check')].find(x=>x.textContent.trim()==="+json.dumps(label)+");if(!e)return false;e.querySelector('input').click();return true})()"),label
            for label in ('PDF con gráficos','Informe Markdown','Respuesta al foco Markdown','Gráfico visible PNG',
                          'Gráfico visible SVG','Vídeo original intacto','JSON técnico'):
                if label == 'Respuesta al foco Markdown':
                    # Supply a focus answer in the mock fixture if this format is available.
                    pass
                set_format(label)
            click('.clip-export-sub summary')
            assert js("(()=>{const e=[...document.querySelectorAll('.clip-export-sub label')].find(x=>x.textContent.startsWith('V02'));e.querySelector('input').click();return true})()")
            bundle=base/'bundle.zip'; dialog(bundle,True); click('.clip-export > .primary')
            wait(bundle.exists,60)
            import zipfile
            from gemini_video.clip_export import safe_svg
            with zipfile.ZipFile(bundle) as z:
                assert z.testzip() is None
                assert z.read('informe.pdf').startswith(b'%PDF')
                assert z.read('grafico.png').startswith(b'\x89PNG')
                safe_svg(z.read('grafico.svg').decode())
                assert z.read('original.mp4')==original
                assert not any(n.startswith('evidencia-') for n in z.namelist())
                if capture:
                    for name in z.namelist(): (folder/name).write_bytes(z.read(name))
            assert source.read_bytes()==original and renamed.read_bytes()==original
            js("showSection('partidos'); true"); js("showSection('jugadores'); true"); js("showSection('playground'); true")
            assert js("!document.querySelector('#playground-view').hidden")
            assert len(calls)==1
            print('PASS native GTK WebKit C3 save/reopen, mismatch, exact seek, bundle and four widths',flush=True)
            ok.append(True)
    except Exception: traceback.print_exc()
    finally:
        bridge._media.close()
        from webview.platforms.gtk import BrowserView
        def finish():
            native=BrowserView.instances.get(window.uid)
            return bool(native and native.close_window())
        GLib.timeout_add(200,finish)


original_run = webview_app.run
with patch.object(webview_app,'Bridge',side_effect=lambda **_:Bridge(demo=True,dispatch=dispatch)), \
     patch.object(webview_app,'run',side_effect=lambda **kw:original_run(_test=checks,**kw)), \
     patch('gemini_video.session.make_sdk_client',side_effect=AssertionError('SDK forbidden')), \
     patch.object(sys,'argv',['gemini_video']):
    __main__.main()
raise SystemExit(0 if ok else 1)
