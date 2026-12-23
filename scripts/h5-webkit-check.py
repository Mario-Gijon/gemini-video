"""Isolated native WebKit Clips workflow; synthetic file, fake profile and dispatch."""
import os, subprocess, sys, tempfile, time, traceback, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
(ROOT / "scratch" / "h5-captures").mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT))
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-h5-webkit-') as tmp:
        base = Path(tmp); (base/'runtime').mkdir(mode=0o700)
        env = {'PATH':'/usr/bin:/bin', 'HOME':tmp, 'LANG':'C.UTF-8', 'GDK_BACKEND':'x11', 'XDG_RUNTIME_DIR':str(base/'runtime'), 'XDG_CONFIG_HOME':str(base/'config'), 'XDG_CACHE_HOME':str(base/'cache'), 'XDG_DATA_HOME':str(base/'data'), 'GSETTINGS_BACKEND':'memory', 'GIO_USE_VFS':'local', 'NO_AT_BRIDGE':'1', 'PYTHONDONTWRITEBYTECODE':'1'}
        raise SystemExit(subprocess.run(['xvfb-run','-a','dbus-run-session','--',sys.executable,__file__,'--inside'],cwd=ROOT,env=env,timeout=120).returncode)
from dataclasses import replace
from threading import Event
from unittest.mock import patch
from gemini_video import __main__, webview_app
from gemini_video.web_bridge import Bridge
from gemini_video.session import demo_run
from gemini_video.report_fixtures import fixture
from gemini_video.worker import WorkerError
from gi.repository import GLib, WebKit2
from webview.platforms.gtk import BrowserView
ok = []
scenario = ['STOP']; calls = []
def dispatch(path, prompt, options, progress):
    calls.append(scenario[0]); result = demo_run(path, prompt, options, progress)
    if scenario[0] == 'ERROR': raise WorkerError('generation_failed')
    if scenario[0] == 'MAX_TOKENS': return replace(result, text='Respuesta sintética truncada {', finish_reason='MAX_TOKENS', partial=True)
    return replace(result, text=json.dumps(fixture('partidos')['report'], ensure_ascii=False), finish_reason='STOP')
def wait(fn):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if fn(): return
        time.sleep(.1)
    raise TimeoutError('WebKit condition')
def checks(window, bridge):
    js = window.evaluate_js
    def capture(name):
        done = Event(); errors = []
        def start():
            view = BrowserView.instances[window.uid].webview
            def finish(obj, result):
                try: obj.get_snapshot_finish(result).write_to_png(str(ROOT/'scratch'/'h5-captures'/name))
                except Exception as e: errors.append(e)
                done.set()
            view.get_snapshot(WebKit2.SnapshotRegion.VISIBLE, WebKit2.SnapshotOptions.NONE, None, finish)
            return False
        GLib.idle_add(start); assert done.wait(10) and not errors
    try:
        wait(lambda: window.events.loaded.is_set()); wait(lambda: js('connected'))
        bridge.profile_action('add', None, 'Proyecto sintético'); ident=bridge.state()['profiles'][0]['id']; bridge.profile_action('select', ident)
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder)/'synthetic.mov'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=64x64:r=5','-t','2','-c:v','libx264','-pix_fmt','yuv420p',str(video)],check=True)
            bridge._media.select(str(video)); bridge._media_section = 'partidos'
            # The report's synthetic events span 180 seconds; use the actual media duration
            # to exercise duration validation with a compact one-event native result instead.
            original = fixture
            def bounded(kind):
                dto = original(kind)
                if kind == 'partidos':
                    sec = dto['report']['sections'][0]; sec['events'] = [dict(id='e1', time_s=1, type='Pase', participants=[{'unknown':True}])]; sec.pop('findings', None); sec['duration_s'] = 2; sec['narrative'] = [{'text':'Ejemplo sintético: un pase visible en el vídeo de prueba.'}]; sec['coverage'] = 'Una única acción sintética.'; sec['limitations'] = ['La muestra no permite inferir patrones.']
                return dto
            with patch(__name__ + '.fixture', side_effect=bounded):
                wait(lambda: js('current && current.selected'))
                for width in (480,760,1180,1440):
                    window.resize(width,800); wait(lambda: abs(js('innerWidth')-width)<=24)
                    js("showSection('partidos'); true"); wait(lambda: js("document.querySelector('.media-name').textContent.includes('synthetic.mov')"))
                    if width == 480:
                        js("document.querySelector('.clip-generation select').value='first'; document.querySelector('.clip-generation select').dispatchEvent(new Event('change')); true")
                        wait(lambda: js("!document.querySelector('.clip-generation button').disabled"))
                        js("document.querySelector('.clip-generation button').click(); showSection('clips'); showSection('partidos'); true")
                        wait(lambda: js("reportState.partidos.dto && !reportState.partidos.pending"))
                        assert len(calls) == 1 and js("document.querySelectorAll('.event').length === 1")
                        assert js("!document.querySelector('.report-content').textContent.includes('STOP')")
                    assert js("document.documentElement.scrollWidth <= innerWidth && document.querySelector('.workspace').scrollWidth <= document.querySelector('.workspace').clientWidth")
                    assert js("getComputedStyle(document.querySelector('.media-verify')).flexDirection === 'row'")
                    capture(f'webkit-{width}-partidos.png')
                    print('WebKit', width, 'PASS', flush=True)
                for reason in ('MAX_TOKENS','ERROR'):
                    scenario[0] = reason
                    wait(lambda: js("!document.querySelector('.clip-generation button').disabled"))
                    js("document.querySelector('.clip-generation button').click(); true")
                    wait(lambda: js("!reportState.partidos.pending"))
                    if reason == 'MAX_TOKENS': assert js("!document.querySelector('.clip-generation').textContent.includes('truncada') && document.querySelector('.event')")
                    else: assert js("document.querySelector('#report-view > .report-status').textContent.includes('No se pudo')")
                assert calls == ['STOP', 'MAX_TOKENS', 'ERROR']
                js("document.getElementById('collapse').focus(); document.getElementById('collapse').click(); true")
                ok.append(True)
    except Exception: traceback.print_exc()
    finally: window.destroy()
original_run = webview_app.run
with patch.object(webview_app, 'Bridge', side_effect=lambda **_: Bridge(demo=True, dispatch=dispatch)), patch.object(webview_app, 'run', side_effect=lambda **kwargs: original_run(_test=checks, **kwargs)), patch.object(sys, 'argv', ['gemini_video']):
    __main__.main()
raise SystemExit(0 if ok else 1)
