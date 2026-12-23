"""Synthetic browser document roundtrip at four widths; external requests blocked."""
import json, re, subprocess, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parent.parent
(ROOT / "scratch" / "h7-captures").mkdir(parents=True, exist_ok=True)
server = subprocess.Popen([sys.executable,'-m','gemini_video','--browser-demo'], stdout=subprocess.PIPE, text=True)
try:
    url = re.search(r'http://127\.0\.0\.1:\d+/',server.stdout.readline()).group()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/usr/bin/chromium', args=['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
        for width in (480,760,1180,1440):
            page = browser.new_page(viewport={'width':width,'height':800}); external=[]; errors=[]
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.route('**/*',lambda route: route.continue_() if route.request.url.startswith(url) else (external.append(route.request.url), route.abort()))
            page.goto(url); page.wait_for_function('() => connected')
            page.locator('#settings').click(); page.locator('#project-name').fill('Sintético'); page.locator('#add-project').click(); page.get_by_text('Proyecto actualizado.').wait_for(); page.locator('#close-settings').click(); page.locator('#project').select_option(label='Sintético'); page.wait_for_function('() => current && current.selected')
            page.locator('[data-section=partidos]').click(); page.get_by_role('button',name='Ver ejemplo').click(); page.get_by_role('button',name='Guardar informe').wait_for()
            page.get_by_role('button',name='Visualizaciones',exact=True).click(); assert page.get_by_text('Tipos de evento').is_visible(); assert not page.get_by_text('Línea de tiempo').is_visible()
            page.get_by_role('button',name='Evidencias',exact=True).click(); assert page.get_by_text('Línea de tiempo').is_visible(); assert not page.get_by_text('Tipos de evento').is_visible()
            with page.expect_download() as downloaded: page.get_by_role('button',name='Guardar informe').click()
            ex = json.loads(downloaded.value.path().read_text()); assert ex['current']['origin'] == 'example' and ex['current']['result'] is None
            with page.expect_file_chooser() as picker: page.get_by_role('button',name='Importar informe').click()
            picker.value.set_files({'name':'informe.txt','mimeType':'text/plain','buffer':b'Texto sintetico importado'})
            page.get_by_text('Informe importado.').wait_for(); page.locator('.context-box summary').click(); page.get_by_label('Qué quieres observar (opcional)').fill('Foco sintético explícito'); page.get_by_role('button',name='Seleccionar vídeo').click(); page.get_by_label('Mitad del vídeo').select_option('first'); page.get_by_label('Respuesta sintética').select_option('partial'); page.get_by_role('button',name='Generar análisis').click(); page.wait_for_function('() => !reportState.partidos.pending && reportState.partidos.attempts?.length === 1')
            page.get_by_label('Respuesta sintética').select_option('error'); page.get_by_role('button',name='Generar análisis').click(); page.wait_for_function('() => !reportState.partidos.pending && reportState.partidos.attempts?.length === 2')
            with page.expect_download() as saved: page.get_by_role('button',name='Guardar informe').click()
            doc = json.loads(saved.value.path().read_text()); assert doc['current']['origin'] == 'imported' and doc['current']['result'] is None and len(doc['attempts']) == 2 and doc['attempts'][1]['error'] and doc['attempts'][0]['result']['report']['sections'][0]['partial']; assert doc['attempts'][0]['focus'] == doc['attempts'][0]['result']['focus'] == doc['attempts'][1]['focus'] == 'Foco sintético explícito'
            # Starting another import resets the attempt association.
            with page.expect_file_chooser() as picker: page.get_by_role('button',name='Importar informe').click()
            picker.value.set_files({'name':'otro.txt','mimeType':'text/plain','buffer':b'Otro informe sintetico'})
            page.get_by_text('Informe importado.').wait_for()
            with page.expect_download() as imported: page.get_by_role('button',name='Guardar informe').click()
            imported_doc = json.loads(imported.value.path().read_text()); assert imported_doc['current']['origin'] == 'imported' and imported_doc['current']['result'] is None and not imported_doc['attempts']
            page.locator('.report-compare summary').click()
            with page.expect_file_chooser() as a: page.get_by_role('button',name='Abrir A',exact=True).click()
            a.value.set_files(saved.value.path()); page.wait_for_function('() => reportState.partidos.compare?.A')
            with page.expect_file_chooser() as b: page.get_by_role('button',name='Abrir B',exact=True).click()
            b.value.set_files(imported.value.path()); page.wait_for_function('() => reportState.partidos.compare?.B')
            page.get_by_role('button',name='Mostrar informe A').click(); assert page.evaluate('() => !reportState.partidos.verified')
            assert not errors and not external, (errors,external)
            assert page.evaluate('() => document.documentElement.scrollWidth <= innerWidth && document.querySelector(".workspace").scrollWidth <= document.querySelector(".workspace").clientWidth')
            page.locator('.compare-grid').scroll_into_view_if_needed(); page.screenshot(path=str(ROOT/'scratch'/'h7-captures'/f'chromium-{width}-documento.png'))
            page.evaluate('''() => { const s = reportState.partidos; s.view='all'; s.filters={}; s.dto={report:{version:1,sections:[{id:'s',kind:'partidos',source_text:'',partial:false,teams:[{id:'t1',name:'Equipo A'},{id:'t2',name:'Equipo B'}],players:[{id:'p1',team_id:'t1',jersey:7},{id:'p2',team_id:'t2',jersey:7}],events:[{id:'e1',time_s:1,type:'Pase',team_id:'t1',participants:[{player_id:'p1'}]},{id:'e2',time_s:2,type:'Pase',team_id:'t2',participants:[{player_id:'p2'}]},{id:'e3',time_s:3,type:'Pase',team_id:'t1',participants:[{team_id:'t1',unknown:true}]},{id:'e4',time_s:4,type:'Pase',team_id:'t1'},{id:'e5',time_s:5,type:'Pase',team_id:'t1',participants:[{team_id:'t1',jersey:9}]}]}]}}; drawReportBody(s, document.querySelector('.report-body')); }''')
            page.locator('.report-grid .clip-filters select').nth(0).select_option('t1'); page.locator('.report-grid .clip-filters select').nth(3).select_option('7'); assert page.locator('.event').count() == 1 and page.locator('#event-e1').count() == 1
            page.locator('.report-grid .clip-filters select').nth(0).select_option('t2'); page.locator('.report-grid .clip-filters select').nth(3).select_option('7'); assert page.locator('.event').count() == 1 and page.locator('#event-e2').count() == 1
            page.locator('.report-grid .clip-filters select').nth(0).select_option('t1'); page.locator('.report-grid .clip-filters select').nth(3).select_option('9'); assert page.locator('.event').count() == 1 and page.locator('#event-e5').count() == 1
            page.locator('.report-grid .clip-filters select').nth(0).select_option(''); page.locator('.report-grid .clip-filters select').nth(3).select_option('__unknown'); assert page.locator('.event').count() == 2
            page.locator('.timeline').scroll_into_view_if_needed(); page.screenshot(path=str(ROOT/'scratch'/'h7-captures'/f'chromium-{width}-dorsal.png'))
            print('Document Chromium',width,'PASS',flush=True); page.close()
        browser.close()
finally:
    server.terminate(); server.wait()
