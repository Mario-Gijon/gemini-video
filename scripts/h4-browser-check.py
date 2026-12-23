import subprocess,re,sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
(ROOT / "scratch" / "h4-captures").mkdir(parents=True, exist_ok=True)
CAPTURES = ROOT / "scratch" / "h4-captures"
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
   page.locator('[data-section=clips]').click(); page.evaluate("() => { window.clipCalls=0; const original=api().analyze_clip; api().analyze_clip=(...args) => { clipCalls++; return original(...args); }; }"); page.get_by_role('button',name='Seleccionar vídeo').click(); page.get_by_text('video-sintetico.mp4',exact=False).wait_for()
   page.get_by_role('button',name='Generar análisis').click(); page.locator('[data-section=partidos]').click(); page.locator('[data-section=clips]').click(); page.wait_for_function("() => reportState.clips.dto && !reportState.clips.pending")
   assert page.locator('.event').count()==71
   assert page.evaluate('() => clipCalls') == 1
   page.evaluate("() => { window.savedOption = document.querySelector('.clip-generation select option'); document.querySelector('.clip-generation select').focus(); }")
   page.wait_for_timeout(1200)
   assert page.evaluate("() => document.activeElement === document.querySelector('.clip-generation select') && savedOption === document.querySelector('.clip-generation select option')")
   assert 'STOP' in page.locator('.report-content').inner_text()
   page.screenshot(path=str(CAPTURES / f'chromium-{width}-clips.png'))
   if width == 1180:
    page.locator('.report-grid').scroll_into_view_if_needed(); page.screenshot(path=str(CAPTURES / 'chromium-1180-timeline.png'))
   page.locator('.report-grid .clip-filters select').first.select_option(index=1); assert page.locator('.event').count()<71
   assert page.evaluate('() => document.documentElement.scrollWidth <= innerWidth && document.querySelector(".workspace").scrollWidth <= document.querySelector(".workspace").clientWidth')
   page.get_by_label('Respuesta sintética').select_option('partial'); page.get_by_role('button',name='Generar análisis').click(); page.locator('.partial-banner').wait_for(); assert 'truncada' in page.locator('.report-prose').first.inner_text()
   page.get_by_label('Respuesta sintética').select_option('error'); page.get_by_role('button',name='Generar análisis').click(); page.get_by_text('Error sintético de generación.',exact=True).first.wait_for()
   assert page.evaluate('() => clipCalls') == 3
   page.locator('#collapse').focus(); page.keyboard.press('Enter')
   assert not errors and not external,(errors,external)
   print('Chromium',width,'PASS',flush=True); page.close()
  browser.close()
finally:
 server.terminate();server.wait()
