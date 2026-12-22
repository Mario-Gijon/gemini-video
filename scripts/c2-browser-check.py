"""Chromium C2 checks using the isolated synthetic browser demo."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'scripts'))
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-c2-browser-') as tmp:
        base=Path(tmp)
        for name in ('home','config','cache','data','runtime'): (base/name).mkdir(mode=0o700)
        env={'PATH':'/usr/bin:/bin', 'HOME':str(base/'home'), 'LANG':'C.UTF-8',
             'XDG_CONFIG_HOME':str(base/'config'), 'XDG_CACHE_HOME':str(base/'cache'),
             'XDG_DATA_HOME':str(base/'data'), 'XDG_RUNTIME_DIR':str(base/'runtime'),
             'PYTHONDONTWRITEBYTECODE':'1'}
        raise SystemExit(subprocess.run([sys.executable,__file__,'--inside',*sys.argv[1:]],env=env,cwd=ROOT,timeout=240).returncode)

from playwright.sync_api import sync_playwright
from gemini_video.browser_demo import make_server
from c2_browser_helpers import KEYS, CHECK_SVG, SCROLL_CHART, select_chart, inject_dto, fixtures, fractional_dto

def wait(page, expression, seconds=15):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if page.evaluate(expression): return
        time.sleep(.1)
    raise TimeoutError(expression)

capture='--capture' in sys.argv
folder=ROOT/'scratch'/'c2-captures'/'chromium'
if capture: folder.mkdir(mode=0o700,parents=True,exist_ok=True)
with patch('gemini_video.session.make_sdk_client',side_effect=AssertionError('SDK forbidden')):
    server=make_server()
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    origin='http://127.0.0.1:%d'%server.server_port
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path='/usr/bin/chromium',headless=True,
                args=['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
            page=browser.new_page(viewport={'width':1440,'height':900})
            errors=[];external=[];dispatches=[]
            page.on('pageerror',lambda e: errors.append(str(e)))
            def route(r):
                if not r.request.url.startswith(origin+'/'): external.append(r.request.url);r.abort()
                else:
                    if r.request.url.endswith('/api/clip-fixture'): dispatches.append(1)
                    r.continue_()
            page.route('**/*',route)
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
            with page.expect_file_chooser() as picker:
                page.locator('#clip-drop button').click()
            picker.value.set_files({'name':'sintetico.mp4','mimeType':'video/mp4','buffer':b'fixture metadata'})
            wait(page, "document.querySelector('.clip-video').readyState>=2")
            page.locator('.clip-action button').click()
            page.locator('.tac-workspace').wait_for(timeout=15000)
            wait(page, 'reportState.clips.verified && !reportState.clips.pending')
            assert len(dispatches)==1
            for width,height in [(480,540),(760,640),(1180,800),(1440,900)]:
                page.set_viewport_size({'width':width,'height':height})
                for key in KEYS:
                    assert page.evaluate(select_chart(key)),key
                    assert page.evaluate(CHECK_SVG), (width,key)
                    if capture and width in (480,1440):
                        page.evaluate(SCROLL_CHART)
                        page.screenshot(path=str(folder/('%d-%s.png'%(width,key))))
                if width==480:
                    page.locator('.tac-filter-panel summary').click()
                    assert page.locator('.tac-filters').is_visible()
                    page.locator('.tac-filter-panel summary').click()
            # Real UI filters and exact seek from an evidence record.
            assert page.evaluate(select_chart('V02'))
            mark=page.locator('.tac-stage [role=button]').first
            mark.focus();mark.press('Enter')
            page.locator('.tac-filters input').first.fill('8')
            page.locator('.tac-filters input').first.press('Tab')
            assert page.locator('.tac-empty').is_visible()
            page.get_by_role('button',name='Restablecer').click()
            assert page.locator('.tac-stage svg').is_visible()
            assert page.evaluate(select_chart('V05'))
            page.locator('.tac-filters select').first.select_option('tb')
            page.locator('.tac-filters select').nth(1).select_option('pc')
            assert '#4' in page.locator('.tac-stage').text_content()
            assert page.evaluate(select_chart('V18'))
            page.locator('.tac-filters input').first.fill('8')
            page.locator('.tac-filters input').first.press('Tab')
            assert page.locator('.tac-stage svg').is_visible()
            assert page.locator('.tac-empty').is_visible()
            page.get_by_role('button',name='Restablecer').click()
            assert page.evaluate(select_chart('V16'))
            page.get_by_role('button',name='Ir a 0:02').click()
            wait(page, "Math.abs(document.querySelector('.clip-video').currentTime-2)<.05")
            page.get_by_role('button',name='Seleccionar recorte').click()
            wait(page, "document.querySelector('[data-clip-start]').value==='2' && document.querySelector('[data-clip-end]').value==='3'")
            page.get_by_role('button',name='Ampliar').click()
            assert page.locator('dialog.tac-dialog').is_visible()
            page.keyboard.press('Escape')
            assert page.locator('dialog.tac-dialog').count()==0
            assert page.evaluate(select_chart('V01'))
            page.locator('.tac-sample-bar button').click()
            wait(page, "document.querySelector('.tac-selection').textContent.includes('0:03')", 5)
            page.locator('.tac-sample-bar select').select_option('0')
            page.locator('.clip-position').fill('3.1')
            wait(page, "document.querySelector('.tac-selection').textContent.includes('0:03')")
            page.locator('.tac-sample-bar select').select_option('1')
            assert '0:03' in page.locator('.tac-selection').inner_text()
            page.locator('.clip-verify input').uncheck()
            wait(page, ' !reportState.clips.verified')
            assert page.evaluate('clipSeek(2) === false')
            page.evaluate(inject_dto(fractional_dto()))
            page.locator('.clip-verify input').check()
            wait(page, 'reportState.clips.verified')
            assert page.evaluate(select_chart('V16'))
            page.get_by_role('button',name='Ir a 0:02.375').click()
            wait(page, "Math.abs(document.querySelector('.clip-video').currentTime-2.375)<.03")
            page.get_by_role('button',name='Seleccionar recorte').click()
            wait(page, "document.querySelector('[data-clip-start]').value==='2.375' && document.querySelector('[data-clip-end]').value==='3.125'")
            page.locator('.clip-verify input').uncheck()
            wait(page, ' !reportState.clips.verified')
            partial,sparse,hostile=fixtures()
            page.evaluate(inject_dto(partial))
            for key in KEYS:
                assert page.evaluate(select_chart(key)),key
                assert page.evaluate(CHECK_SVG),key
            assert page.locator('.tac-actions button').first.is_disabled()
            page.evaluate(inject_dto(sparse))
            assert page.locator('.tac-count').inner_text()=='2 / 18 disponibles'
            assert page.evaluate(select_chart('V07'))
            assert page.evaluate(CHECK_SVG)
            page.evaluate(inject_dto(hostile))
            for key in ('V02','V03','V15'):
                assert page.evaluate(select_chart(key))
                assert page.evaluate(CHECK_SVG)
            assert page.evaluate('window.__attack === undefined')
            # Other workspaces remain unaffected.
            page.locator('[data-section=partidos]').click()
            assert page.locator('.tac-workspace').count()==0
            page.locator('[data-section=jugadores]').click()
            page.locator('[data-section=playground]').click()
            assert page.locator('#playground-view').is_visible()
            assert not errors and not external and len(dispatches)==1,(errors,external,dispatches)
            browser.close()
        print('PASS Chromium 18 charts at 480/760/1180/1440, partial, safety, filters, seek, cut, expand, navigation')
    finally:
        server.shutdown();thread.join(timeout=3);server.server_close()
