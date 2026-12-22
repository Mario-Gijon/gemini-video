"""Private Chromium C3 checks against the existing synthetic browser demo."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT)); sys.path.insert(0,str(ROOT/'scripts'))
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-c3-browser-') as tmp:
        base=Path(tmp)
        for name in ('home','config','cache','data','runtime'): (base/name).mkdir(mode=0o700)
        env={'PATH':'/usr/bin:/bin','HOME':str(base/'home'),'LANG':'C.UTF-8',
             'XDG_CONFIG_HOME':str(base/'config'),'XDG_CACHE_HOME':str(base/'cache'),
             'XDG_DATA_HOME':str(base/'data'),'XDG_RUNTIME_DIR':str(base/'runtime'),'PYTHONDONTWRITEBYTECODE':'1'}
        raise SystemExit(subprocess.run([sys.executable,__file__,'--inside',*sys.argv[1:]],env=env,cwd=ROOT,timeout=180).returncode)

from playwright.sync_api import sync_playwright
from gemini_video.browser_demo import make_server
from c2_browser_helpers import select_chart, CHECK_SVG, SCROLL_CHART

capture='--capture' in sys.argv
folder=ROOT/'scratch'/'c3-captures'/'chromium'
if capture: folder.mkdir(mode=0o700,parents=True,exist_ok=True)

def wait(page, expression, seconds=15):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if page.evaluate(expression): return
        time.sleep(.1)
    raise TimeoutError(expression)

server=make_server(); thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
origin='http://127.0.0.1:%d'%server.server_port
try:
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='/usr/bin/chromium',headless=True,
            args=['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
        page=browser.new_page(viewport={'width':1180,'height':800},accept_downloads=True)
        errors=[]; external=[]
        page.on('pageerror',lambda e: errors.append(str(e)))
        def route(r):
            if not r.request.url.startswith(origin+'/'): external.append(r.request.url); r.abort()
            else: r.continue_()
        page.route('**/*',route); page.goto(origin); wait(page,'connected')
        page.locator('#settings').click(); page.locator('#project-name').fill('Proyecto sintético')
        page.locator('#add-project').click(); page.get_by_text('Proyecto actualizado.').wait_for()
        page.locator('#close-settings').click(); page.locator('#project').select_option(label='Proyecto sintético')
        wait(page,'current && current.configured'); page.locator('[data-section=clips]').click()
        def choose(name, data):
            with page.expect_file_chooser() as picker: page.locator('.clip-file-info button').first.click() if page.locator('.clip-file-info').is_visible() else page.locator('#clip-drop button').click()
            picker.value.set_files({'name':name,'mimeType':'video/mp4','buffer':data})
        choose('source.mp4',b'synthetic source A'); wait(page,"document.querySelector('.clip-video').readyState>=2")
        page.locator('.clip-action button').click()
        wait(page,"reportState.clips.verified && !reportState.clips.pending && !!document.querySelector('.tac-workspace')")
        for width,height in [(480,540),(760,640),(1180,800),(1440,900)]:
            page.set_viewport_size({'width':width,'height':height})
            assert page.evaluate(select_chart('V16'))
            wait(page,CHECK_SVG)
            if capture:
                page.evaluate(SCROLL_CHART); page.screenshot(path=str(folder/('%d-evidence.png'%width)))
        page.get_by_role('button',name='Ir a 0:02').click()
        wait(page,"Math.abs(document.querySelector('.clip-video').currentTime-2)<.05")
        page.locator('.clip-evidence-search').fill('sin coincidencias')
        assert page.get_by_text('No hay evidencias que coincidan.').is_visible()
        page.locator('.clip-evidence-search').fill('ev1')
        assert page.locator('.clip-evidence-search + .clip-evidence-list .clip-jump').count()==1
        page.locator('.clip-evidence-search + .clip-evidence-list .clip-jump').click()
        assert page.locator('.clip-tools, [data-clip-start], [data-clip-end]').count()==0
        assert page.locator('.tac-actions button').count()==1
        # A same-name file with different bytes is rejected. A renamed copy is recognized.
        choose('source.mp4',b'synthetic source B'); wait(page,"reportState.clips.association==='mismatch'")
        assert page.evaluate('clipSeek(2)===false')
        choose('renamed.mp4',b'synthetic source A'); wait(page,'reportState.clips.verified')
        assert page.evaluate(select_chart('V02'))
        page.locator('.clip-export > summary').click()
        for label in ('PDF con gráficos','Informe Markdown','Gráfico visible PNG','Gráfico visible SVG','JSON técnico'):
            page.locator('.clip-export-check').filter(has_text=label).locator('input').check()
        with page.expect_download() as downloaded: page.locator('.clip-export > .primary').click()
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'bundle.zip'; downloaded.value.save_as(out)
            with zipfile.ZipFile(out) as z:
                assert z.testzip() is None
                assert z.read('informe.pdf').startswith(b'%PDF')
                assert z.read('grafico.png').startswith(b'\x89PNG')
                assert b'<svg' in z.read('grafico.svg')
                assert json.loads(z.read('tecnico.json'))['current']['result']['provenance']['source_identity']['basis']=='captured'
            if capture: (folder/'bundle.zip').write_bytes(out.read_bytes())
        page.locator('[data-section=partidos]').click(); page.locator('[data-section=jugadores]').click()
        page.locator('[data-section=playground]').click()
        assert page.locator('#playground-view').is_visible() and not errors and not external,(errors,external)
        browser.close()
        print('PASS Chromium C3 four widths, content association, seek and PDF/PNG/SVG/ZIP',flush=True)
finally:
    server.shutdown(); thread.join(timeout=3); server.server_close()
