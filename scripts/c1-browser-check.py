"""Private Chromium checks of Clips using fixed synthetic media and an isolated demo."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-c1-browser-') as tmp:
        base = Path(tmp)
        for name in ('home','config','cache','data','runtime'):
            (base/name).mkdir(mode=0o700)
        env = {'PATH':'/usr/bin:/bin', 'HOME':str(base/'home'), 'LANG':'C.UTF-8',
               'XDG_CONFIG_HOME':str(base/'config'), 'XDG_CACHE_HOME':str(base/'cache'),
               'XDG_DATA_HOME':str(base/'data'), 'XDG_RUNTIME_DIR':str(base/'runtime'),
               'PYTHONDONTWRITEBYTECODE':'1'}
        raise SystemExit(subprocess.run([sys.executable,__file__,'--inside', *sys.argv[1:]], env=env, cwd=ROOT, timeout=150).returncode)

import threading
from unittest.mock import patch
from playwright.sync_api import sync_playwright
from gemini_video.browser_demo import make_server

def wait(page, expression, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if page.evaluate(expression): return
        time.sleep(.1)
    raise TimeoutError('Browser condition: ' + expression)


capture = '--capture' in sys.argv
captures = ROOT/'scratch'/'c1-captures'
if capture: captures.mkdir(mode=0o700, parents=True, exist_ok=True)
with patch('gemini_video.session.make_sdk_client', side_effect=AssertionError('SDK forbidden')):
    server = make_server()
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    origin = 'http://127.0.0.1:%d' % server.server_port
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path='/usr/bin/chromium', headless=True,
                args=['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
            for width, height in [(480,540),(760,640),(1180,800),(1440,900)]:
                context = browser.new_context(viewport={'width':width,'height':height})
                page = context.new_page()
                external, dispatches = [], []
                def route(r):
                    if not r.request.url.startswith(origin + '/'):
                        external.append(r.request.url); r.abort()
                    else:
                        if r.request.url.endswith('/api/clip-fixture'): dispatches.append(1)
                        r.continue_()
                page.route('**/*', route)
                page.goto(origin)
                wait(page, 'connected')
                page.locator('#settings').click()
                page.locator('#project-name').fill('Proyecto sintético')
                page.locator('#add-project').click()
                page.get_by_text('Proyecto actualizado.').wait_for()
                page.locator('#close-settings').click()
                page.locator('#project').select_option(label='Proyecto sintético')
                wait(page, 'current && current.configured')
                page.locator('[data-section=clips]').click()
                page.locator('.clip-config[open]').wait_for()
                assert page.locator('.clip-extra').get_attribute('open') is None
                assert page.locator('.compare-grid, .hero-badge, #report-view .report-toolbar').count() == 0
                assert page.locator('.clip-action button').is_disabled()
                assert not dispatches
                with page.expect_file_chooser() as picker:
                    page.locator('#clip-drop button').click()
                picker.value.set_files({'name':'sintetico.mp4','mimeType':'video/mp4','buffer':b'fixture metadata only'})
                wait(page, "document.querySelector('.clip-video').readyState >= 2")
                page.locator('.clip-player-controls button').first.click()
                wait(page, "document.querySelector('.clip-video').currentTime > 0")
                page.locator('.clip-player-controls button').first.click()
                page.locator('.clip-position').fill('7')
                page.locator('.clip-speed select').select_option('1.5')
                page.locator('.clip-volume input').fill('0.4')
                wait(page, "Math.abs(document.querySelector('.clip-video').currentTime-7)<1")
                assert page.evaluate("document.querySelector('.clip-video').playbackRate === 1.5")
                assert page.evaluate("Math.abs(document.querySelector('.clip-video').volume-.4)<.02")
                page.locator('.clip-player-controls button').last.click()
                wait(page, '!!document.fullscreenElement || !!document.webkitFullscreenElement')
                page.evaluate('(document.exitFullscreen || document.webkitExitFullscreen).call(document)')
                wait(page, '!document.fullscreenElement && !document.webkitFullscreenElement')
                assert page.evaluate("(()=>{const e=document.querySelector('.workspace');return e.scrollWidth<=e.clientWidth+1})()")
                if capture:
                    page.evaluate("document.querySelector('.workspace').scrollTop=0")
                    page.screenshot(path=str(captures/('chromium-%d.png'%width)))
                page.locator('.clip-config summary').click()
                page.locator('.clip-config summary').click()
                page.locator('.clip-extra summary').click()
                page.locator('.clip-extra textarea').last.fill('Foco sintético')
                page.locator('.clip-extra summary').click()
                page.locator('.clip-action button').click()
                page.locator('.clip-timeline').wait_for(timeout=15000)
                wait(page, 'reportState.clips.verified && !reportState.clips.pending')
                assert len(dispatches) == 1
                assert page.locator('.clip-config').get_attribute('open') is None
                assert page.locator('.clip-video').count() == 1
                page.locator('.clip-jump').last.click()
                wait(page, "Math.abs(document.querySelector('.clip-video').currentTime-7)<1")
                if capture:
                    page.locator('.clip-results-title').scroll_into_view_if_needed()
                    page.screenshot(path=str(captures/('chromium-%d-result.png'%width)))
                if width == 1180:
                    with page.expect_download() as downloaded:
                        page.get_by_text('Guardar informe e intentos…').click()
                    archive = Path(os.environ['HOME']) / 'synthetic-result.json'
                    downloaded.value.save_as(archive)
                    page.locator('.clip-saved summary').click()
                    with page.expect_file_chooser() as picker:
                        page.get_by_text('Abrir análisis guardado', exact=True).click()
                    picker.value.set_files(str(archive))
                    wait(page, "reportState.clips.provenance.includes('Archivo abierto') && reportState.clips.verified")
                    assert len(dispatches) == 1
                # Different content cannot be confirmed against a captured source.
                page.evaluate("""(()=>{const d=new DataTransfer();d.items.add(new File(['x'],'segundo.mov',{type:'video/quicktime'}));
                    document.querySelector('#clip-drop').dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:d}));})()""")
                wait(page, "document.querySelector('.clip-file-info .filename').textContent.includes('segundo.mov')")
                assert page.locator('.clip-jump').first.is_disabled()
                wait(page, "reportState.clips.association==='mismatch'")
                assert page.locator('.clip-verify input').count() == 0
                page.evaluate("""(()=>{const d=new DataTransfer();d.items.add(new File(['fixture metadata only'],'renombrado.mp4',{type:'video/mp4'}));
                    document.querySelector('#clip-drop').dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:d}));})()""")
                wait(page, 'reportState.clips.verified')
                page.locator('.clip-file-info button').last.click()
                wait(page, "!document.querySelector('.clip-video').hasAttribute('src')")
                assert page.locator('.clip-action button').is_disabled()
                page.locator('[data-section=partidos]').click()
                assert page.locator('.half-workspace').count() == 1
                page.locator('[data-section=jugadores]').click()
                assert page.locator('.report-hero').count() == 1
                page.locator('[data-section=playground]').click()
                assert page.locator('#playground-view').is_visible()
                assert not external and len(dispatches) == 1
                context.close()
            browser.close()
        print('PASS Chromium four widths, playback, fullscreen, seek, drop, verification, clear, navigation, one dispatch')
    finally:
        server.shutdown(); thread.join(timeout=3); server.server_close()
