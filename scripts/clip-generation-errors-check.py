"""Offline native WebKit and Chromium checks using disposable synthetic profiles."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if '--inside' not in sys.argv:
    for mode in ('chromium', 'native'):
        with tempfile.TemporaryDirectory(prefix='gv-errors-') as tmp:
            base = Path(tmp)
            for name in ('home', 'config', 'cache', 'data', 'runtime'):
                (base / name).mkdir(mode=0o700)
            env = {'PATH':'/usr/bin:/bin', 'HOME':str(base/'home'), 'LANG':'C.UTF-8',
                   'XDG_CONFIG_HOME':str(base/'config'), 'XDG_CACHE_HOME':str(base/'cache'),
                   'XDG_DATA_HOME':str(base/'data'), 'XDG_RUNTIME_DIR':str(base/'runtime'),
                   'GSETTINGS_BACKEND':'memory', 'GIO_USE_VFS':'local', 'NO_AT_BRIDGE':'1',
                   'PYTHONDONTWRITEBYTECODE':'1', 'GDK_BACKEND':'x11'}
            cmd = [sys.executable, __file__, '--inside', mode, tmp]
            if mode == 'native':
                cmd = ['xvfb-run', '-a', 'dbus-run-session', '--', *cmd]
            subprocess.run(cmd, env=env, cwd=ROOT, timeout=100, check=True)
    raise SystemExit(0)

import time
from gemini_video.browser_demo import synthetic_unavailable


def wait_browser(page, expr):
    end = time.monotonic() + 15
    while time.monotonic() < end:
        if page.evaluate(expr):
            return
        time.sleep(.1)
    raise TimeoutError(expr)


def chromium():
    from threading import Thread
    from playwright.sync_api import sync_playwright
    from gemini_video.browser_demo import make_server
    server = make_server()
    Thread(target=server.serve_forever, daemon=True).start()
    origin = 'http://127.0.0.1:%d' % server.server_port
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path='/usr/bin/chromium', headless=True,
                args=['--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
            page = browser.new_page()
            page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(origin + '/') else r.abort())
            page.goto(origin)
            wait = lambda expr: wait_browser(page, expr)
            wait('connected')
            page.locator('#settings').click()
            page.locator('#project-name').fill('Proyecto sintético')
            page.locator('#add-project').click()
            page.get_by_text('Proyecto actualizado.').wait_for()
            page.locator('#close-settings').click()
            page.locator('#project').select_option(label='Proyecto sintético')
            wait('current && current.configured')
            page.locator('[data-section=clips]').click()
            with page.expect_file_chooser() as picker:
                page.locator('#clip-drop button').click()
            picker.value.set_files({'name':'synthetic.mp4', 'mimeType':'video/mp4', 'buffer':b'synthetic'})
            page.evaluate("() => { const s = document.querySelector('#scenario'); s.value = 'unavailable'; s.dispatchEvent(new Event('change')); }" )
            page.locator('.clip-action button').click()
            try:
                page.get_by_text('[unavailable]', exact=False).wait_for(timeout=5000)
            except Exception:
                print('Clip diagnostic:', page.evaluate('() => JSON.stringify({message:reportState.clips.message, pending:reportState.clips.pending, scenario:document.querySelector("#scenario").value})'), flush=True)
                raise
            assert page.evaluate("reportState.clips.filename === 'synthetic.mp4'")
            assert page.locator('.clip-action button').is_enabled()
            page.locator('[data-section=playground]').click()
            page.locator('#prompt').fill('Prueba sintética')
            page.locator('#analyze').click()
            page.get_by_text('[unavailable]', exact=False).wait_for(timeout=15000)
            assert page.locator('#scenario').input_value() == 'unavailable'
            browser.close()
            print('Chromium Clips and Playground: PASS', flush=True)
    finally:
        server.shutdown()
        server.server_close()


def native(base):
    import json
    import traceback
    from unittest.mock import patch
    from gi.repository import GLib
    from gemini_video import webview_app
    from gemini_video.web_bridge import Bridge
    source = base / 'synthetic.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
        'color=c=black:s=160x90:r=10:d=1','-c:v','libx264','-pix_fmt','yuv420p',str(source)],
        check=True, timeout=20)
    calls = []
    def dispatch(path, prompt, options, progress):
        calls.append(options)
        progress('generating')
        raise synthetic_unavailable()
    outcome = []
    def checks(window, bridge):
        def js(code):
            return window.evaluate_js(code)
        def wait(predicate):
            end = time.monotonic() + 20
            while time.monotonic() < end:
                try:
                    if predicate(): return
                except Exception:
                    pass
                time.sleep(.1)
            raise TimeoutError()
        try:
            wait(lambda: window.events.loaded.is_set())
            wait(lambda: js('connected'))
            bridge.profile_action('add', None, 'Proyecto sintético')
            ident = bridge.state()['profiles'][0]['id']
            bridge.profile_action('select', ident)
            js("showSection('clips'); true")
            wait(lambda: bridge._clip_active)
            bridge._select_clip_or_media('clip', str(source))
            bridge._changed()
            wait(lambda: js("!!document.querySelector('.clip-action button:not(:disabled)')"))
            js("document.querySelector('.clip-action button').click(); true")
            wait(lambda: js("document.body.textContent.includes('[unavailable]')"))
            assert len(calls) == 1
            assert (calls[0].mode, calls[0].thinking, calls[0].resolution) == ('AGENTIC', 'HIGH', 'HIGH')
            assert bridge.media_state('clip')['filename'] == source.name
            wait(lambda: js("!!document.querySelector('.clip-action button:not(:disabled)')"))
            js("showSection('playground'); true")
            wait(lambda: js("!document.querySelector('#playground-view').hidden"))
            js("document.querySelector('#prompt').value='Prueba sintética'; document.querySelector('#prompt').dispatchEvent(new Event('input')); true")
            wait(lambda: js("!document.querySelector('#analyze').disabled"))
            js("document.querySelector('#analyze').click(); true")
            wait(lambda: js("document.querySelector('#status').textContent.includes('[unavailable]')"))
            assert len(calls) == 2
            outcome.append(True)
            print('Native WebKit Clips and Playground: PASS', flush=True)
        except Exception:
            traceback.print_exc()
        finally:
            window.destroy()
    original = webview_app.run
    with patch.object(webview_app, 'Bridge', side_effect=lambda **kw: Bridge(demo=True, dispatch=dispatch)), \
         patch('gemini_video.session.make_sdk_client', side_effect=AssertionError('SDK forbidden')):
        original(demo=True, _test=checks)
    if not outcome:
        raise SystemExit(1)


if sys.argv[2] == 'chromium':
    chromium()
else:
    native(Path(sys.argv[3]))
