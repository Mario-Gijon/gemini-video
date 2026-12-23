import subprocess,re,sys,tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
(ROOT / "scratch" / "h7-captures").mkdir(parents=True, exist_ok=True)
CAPTURES = ROOT / "scratch" / "h7-captures"
CAPTURES.mkdir(parents=True, exist_ok=True)
from playwright.sync_api import sync_playwright
server=subprocess.Popen([sys.executable,'-m','gemini_video','--browser-demo'],stdout=subprocess.PIPE,text=True)
try:
 url=re.search(r'http://127\.0\.0\.1:\d+/',server.stdout.readline()).group()
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
  for width in (480,760,1180,1440):
   page=browser.new_page(viewport={'width':width,'height':800}); errors=[]; external=[]
   page.on('pageerror',lambda e: errors.append(str(e)))
   page.route('**/*',lambda route: route.continue_() if route.request.url.startswith(url) else (external.append(route.request.url),route.abort()))
   page.goto(url); page.wait_for_function('() => connected')
   page.locator('#settings').click(); page.locator('#project-name').fill('Sintético'); page.locator('#add-project').click(); page.get_by_text('Proyecto actualizado.').wait_for(); page.locator('#close-settings').click(); page.locator('#project').select_option(label='Sintético'); page.wait_for_function('() => current && current.selected')
   page.locator('[data-section=jugadores]').click(); page.evaluate("() => { window.playerCalls=0; const original=api().analyze_report; api().analyze_report=(...args) => { playerCalls++; return original(...args); }; }"); page.get_by_role('button',name='Seleccionar vídeo').click(); page.get_by_text('video-sintetico.mp4',exact=False).wait_for()
   page.get_by_label('Nombre del jugador (obligatorio)').fill('Alex sintético'); page.get_by_role('button',name='Generar análisis').click(); page.locator('[data-section=clips]').click(); page.locator('[data-section=jugadores]').click(); page.wait_for_function("() => reportState.jugadores.dto && !reportState.jugadores.pending")
   assert page.locator('.event').count()==3
   assert page.evaluate('() => playerCalls') == 1
   page.evaluate("() => { window.savedOption = document.querySelector('.clip-generation select option'); document.querySelector('.clip-generation select').focus(); }")
   page.wait_for_timeout(1200)
   assert page.evaluate("() => document.activeElement === document.querySelector('.clip-generation select') && savedOption === document.querySelector('.clip-generation select option')")
   assert 'STOP' not in page.locator('.report-content').inner_text()
   page.evaluate("() => document.querySelector('.workspace').scrollTop = 0")
   page.screenshot(path=str(CAPTURES / f'chromium-{width}-jugadores.png'))
   if width == 1180:
    page.locator('.player-card').scroll_into_view_if_needed(); page.screenshot(path=str(CAPTURES / 'chromium-1180-card.png'))
    page.locator('.report-grid').scroll_into_view_if_needed(); page.screenshot(path=str(CAPTURES / 'chromium-1180-timeline.png'))
   selects = page.locator('.report-grid .clip-filters select')
   selects.nth(0).select_option(index=1); assert page.locator('.event').count()==3
   selects.nth(0).select_option(''); selects.nth(1).select_option(index=1); assert 0 < page.locator('.event').count() < 5
   selects.nth(1).select_option('');
   selects.nth(1).select_option(''); selects.nth(2).select_option(label='Pase'); assert page.locator('.event').count()==1
   page.locator('.evidence-links a').last.click(); assert page.locator('.event').count()==3
   page.get_by_label('He comprobado que este vídeo corresponde al informe actual').check(); assert page.locator('.event-play').count()==3
   with page.expect_download() as downloaded: page.get_by_role('button', name='Exportar tarjeta SVG').click()
   svg = downloaded.value.path().read_text(); assert '<svg' in svg and '<script' not in svg and 'Alex sintético' in svg
   assert page.evaluate('() => document.documentElement.scrollWidth <= innerWidth && document.querySelector(".workspace").scrollWidth <= document.querySelector(".workspace").clientWidth')
   page.get_by_label('Respuesta sintética').select_option('partial'); page.get_by_role('button',name='Generar análisis').click(); page.get_by_text('Respuesta parcial conservada; se mantiene el informe anterior.').wait_for(); assert 'truncada' not in page.locator('.clip-generation').text_content()
   page.get_by_text('Guardar un intento anterior', exact=True).click()
   assert page.get_by_role('button', name=re.compile(r'^Guardar análisis \d+$')).count() == 2
   with page.expect_download() as downloaded_a: page.get_by_role('button', name=re.compile(r'^Guardar análisis \d+$')).nth(0).click()
   with page.expect_download() as downloaded_b: page.get_by_role('button', name=re.compile(r'^Guardar análisis \d+$')).nth(1).click()
   page.locator('.report-compare summary').click()
   with page.expect_file_chooser() as chooser_a: page.get_by_role('button', name='Abrir A', exact=True).click()
   chooser_a.value.set_files(downloaded_a.value.path())
   page.wait_for_function('() => reportState.jugadores.compare?.A')
   with page.expect_file_chooser() as chooser_b: page.get_by_role('button', name='Abrir B', exact=True).click()
   chooser_b.value.set_files(downloaded_b.value.path())
   page.wait_for_function("() => reportState.jugadores.compare?.B")
   assert page.evaluate("() => reportState.jugadores.compare.A.document.current.report.sections[0].partial === false && reportState.jugadores.compare.B.document.current.report.sections[0].partial === true")
   assert page.evaluate("() => reportState.jugadores.compare.B.document.current.report.sections[0].source_text.includes('truncada')")
   page.get_by_role('button', name='Mostrar informe A').click()
   assert page.locator('.event').count() == 3
   page.locator('.compare-grid').scroll_into_view_if_needed(); page.screenshot(path=str(CAPTURES / f'chromium-{width}-comparacion.png'))
   page.get_by_label('Respuesta sintética').select_option('error'); page.get_by_role('button',name='Generar análisis').click(); page.get_by_text('Error sintético de generación.',exact=True).first.wait_for()
   assert page.evaluate('() => playerCalls') == 3
   assert page.locator('.event').count()==3 and page.evaluate("() => reportState.jugadores.compare.B.document.current.report.sections[0].partial")
   page.locator('[data-section=playground]').click(); assert page.locator('#report-view').is_hidden(); page.locator('[data-section=jugadores]').click()
   page.locator('#collapse').focus(); page.keyboard.press('Enter')
   assert not errors and not external,(errors,external)
   print('Chromium',width,'PASS',flush=True); page.close()
  browser.close()
finally:
 server.terminate();server.wait()
