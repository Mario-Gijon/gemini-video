"""Isolated native WebKit Clips workflow; synthetic file, fake profile and dispatch."""
import os, subprocess, sys, tempfile, time, traceback, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
(ROOT / "scratch" / "h7-captures").mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT))
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-h7-webkit-') as tmp:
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
    return replace(result, text=json.dumps(fixture('jugador')['report'], ensure_ascii=False), finish_reason='STOP')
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
                try: obj.get_snapshot_finish(result).write_to_png(str(ROOT/'scratch'/'h7-captures'/name))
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
            bridge._media.select(str(video)); bridge._media_section = 'jugador'
            # The report's synthetic events span 180 seconds; use the actual media duration
            # to exercise duration validation with a compact one-event native result instead.
            original = fixture
            def bounded(kind):
                dto = original(kind)
                if kind == 'jugador':
                    sec = dto['report']['sections'][0]; sec['events'] = [dict(id='e1', time_s=1, type='Pase', participants=[{'unknown':True}])]; sec.pop('findings', None); sec['duration_s'] = 2; sec['narrative'] = [{'text':'Ejemplo sintético: un pase visible en el vídeo de prueba.'}]; sec['coverage'] = 'Una única acción sintética.'; sec['limitations'] = ['La muestra no permite inferir patrones.']
                return dto
            with patch(__name__ + '.fixture', side_effect=bounded):
                wait(lambda: js('current && current.selected'))
                for width in (480,760,1180,1440):
                    window.resize(width,800); wait(lambda: abs(js('innerWidth')-width)<=24)
                    js("showSection('jugadores'); true"); wait(lambda: js("document.querySelector('.media-name').textContent.includes('synthetic.mov')"))
                    if width == 480:
                        js("document.querySelector('.context-box input').value='Alex sintético'; document.querySelector('.context-box input').dispatchEvent(new Event('input')); true")
                        wait(lambda: js("!document.querySelector('.clip-generation button').disabled"))
                        js("document.querySelector('.clip-generation button').click(); showSection('clips'); showSection('jugadores'); true")
                        wait(lambda: js("reportState.jugadores.dto && !reportState.jugadores.pending"))
                        assert len(calls) == 1 and js("document.querySelectorAll('.event').length === 1")
                        assert js("Array.from(document.querySelectorAll('.clip-filters label')).some(x => x.textContent.includes('Dorsal'))")
                        js("document.querySelector('.media-tools input').value='1'; Array.from(document.querySelectorAll('.media-tools button')).find(b => b.textContent === 'Preparar primera parte').click(); Array.from(document.querySelectorAll('.media-tools button')).find(b => b.textContent === 'Añadir intervalo').click(); Array.from(document.querySelectorAll('.media-tools button')).find(b => b.textContent === 'Preparar segunda parte').click(); Array.from(document.querySelectorAll('.media-tools button')).find(b => b.textContent === 'Añadir intervalo').click(); true")
                        assert js("document.querySelectorAll('.media-tools li').length === 2")
                        compilation = Path(folder)/'compilation.mp4'
                        with patch.object(window, 'create_file_dialog', return_value=[str(compilation)]):
                            js("Array.from(document.querySelectorAll('.media-tools button')).find(b => b.textContent === 'Guardar compilación MP4').click(); true")
                            wait(lambda: bridge.media_state('jugador')['busy'])
                            wait(lambda: not bridge.media_state('jugador')['busy'])
                        assert compilation.exists() and 'guardada' in bridge.media_state('jugador')['status']
                        js("document.querySelector('.media-panel').dispatchEvent(new Event('media-refresh')); document.querySelector('.media-tools').open=true; document.querySelector('.media-tools').scrollIntoView(); true")
                        wait(lambda: js("!Array.from(document.querySelectorAll('.media-tools button')).find(b => b.textContent === 'Guardar compilación MP4').disabled"))
                        capture('webkit-480-compilacion.png')
                        assert js("!document.querySelector('.report-content').textContent.includes('STOP')")
                        js("Array.from(document.querySelectorAll('.report-content button')).find(b => b.textContent === 'Visualizaciones').click(); true")
                        assert js("!document.querySelector('.visualization-card').hidden && document.querySelector('.timeline').closest('.report-card').hidden")
                        js("Array.from(document.querySelectorAll('.report-content button')).find(b => b.textContent === 'Todo').click(); true")
                    assert js("document.documentElement.scrollWidth <= innerWidth && document.querySelector('.workspace').scrollWidth <= document.querySelector('.workspace').clientWidth")
                    assert js("getComputedStyle(document.querySelector('.media-verify')).flexDirection === 'row'")
                    capture(f'webkit-{width}-jugador.png')
                    print('WebKit', width, 'PASS', flush=True)
                for reason in ('MAX_TOKENS','ERROR'):
                    scenario[0] = reason
                    wait(lambda: js("!document.querySelector('.clip-generation button').disabled"))
                    js("document.querySelector('.clip-generation button').click(); true")
                    wait(lambda: js("!reportState.jugadores.pending"))
                    if reason == 'MAX_TOKENS': assert js("!document.querySelector('.clip-generation').textContent.includes('truncada') && document.querySelector('.event')")
                    else: assert js("document.querySelector('#report-view > .report-status').textContent.includes('No se pudo')")
                assert calls == ['STOP', 'MAX_TOKENS', 'ERROR']
                paths = [Path(folder)/'a.json', Path(folder)/'b.json']
                with patch.object(window, 'create_file_dialog', return_value=[str(paths[0])]):
                    assert bridge.save_attempt('jugador', 0).get('saved')
                    assert 'error' in bridge.save_attempt('jugador', 0)
                with patch.object(window, 'create_file_dialog', return_value=[str(paths[1])]):
                    assert bridge.save_attempt('jugador', 1).get('saved')
                # Explicit imported and example current reports retain their own origin and attempt snapshots.
                import_path = Path(folder)/'import.txt'; import_path.write_text('Texto sintético importado')
                document_path = Path(folder)/'document.json'; example_path = Path(folder)/'example.json'
                with patch.object(window, 'create_file_dialog', return_value=[str(import_path)]):
                    imported = bridge.choose_report('jugador')
                with patch.object(window, 'create_file_dialog', return_value=[str(document_path)]):
                    assert bridge.save_document('jugador', imported['document_id'], [0,1,2], None).get('saved')
                    assert 'error' in bridge.save_document('jugador', imported['document_id'], [0], None)
                from gemini_video.archive import open_archive
                document = open_archive(document_path)
                assert document['current']['origin'] == 'imported' and document['current']['result'] is None
                assert len(document['attempts']) == 3 and document['attempts'][1]['result']['report']['sections'][0]['partial'] and document['attempts'][2]['error']
                sample = bridge.report_fixture('jugador')
                with patch.object(window, 'create_file_dialog', return_value=[str(example_path)]):
                    assert bridge.save_document('jugador', sample['document_id'], [], None).get('saved')
                    assert bridge.open_saved_result('jugador')['document']['current']['origin'] == 'example'
                for slot, path in zip(('A', 'B'), paths):
                    with patch.object(window, 'create_file_dialog', return_value=[str(path)]):
                        js("Array.from(document.querySelectorAll('button')).find(b => b.textContent === 'Abrir %s').click(); true" % slot)
                        wait(lambda: js("!!reportState.jugadores.compare?.%s" % slot))
                assert js("!reportState.jugadores.compare.A.document.current.report.sections[0].partial && reportState.jugadores.compare.B.document.current.report.sections[0].partial")
                for width in (480,760,1180,1440):
                    window.resize(width,800); wait(lambda: abs(js('innerWidth')-width)<=24)
                    assert js("document.documentElement.scrollWidth <= innerWidth && document.querySelector('.workspace').scrollWidth <= document.querySelector('.workspace').clientWidth")
                    js("document.querySelector('.compare-grid').scrollIntoView(); true")
                    capture(f'webkit-{width}-comparacion.png')
                js("document.getElementById('collapse').focus(); document.getElementById('collapse').click(); true")
                ok.append(True)
    except Exception: traceback.print_exc()
    finally: window.destroy()
original_run = webview_app.run
with patch.object(webview_app, 'Bridge', side_effect=lambda **_: Bridge(demo=True, dispatch=dispatch)), patch.object(webview_app, 'run', side_effect=lambda **kwargs: original_run(_test=checks, **kwargs)), patch.object(sys, 'argv', ['gemini_video']):
    __main__.main()
raise SystemExit(0 if ok else 1)
