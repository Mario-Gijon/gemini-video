"""Offline analyst workflow, native production HTML + local synthetic browser bridge."""
import os,re,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-analyst-') as tmp:
        base=Path(tmp)
        for name in ('home','config','cache','data','runtime'):(base/name).mkdir(mode=0o700)
        env={'PATH':'/usr/bin:/bin','HOME':str(base/'home'),'LANG':'C.UTF-8','XDG_CONFIG_HOME':str(base/'config'),'XDG_CACHE_HOME':str(base/'cache'),'XDG_DATA_HOME':str(base/'data'),'XDG_RUNTIME_DIR':str(base/'runtime'),'PYTHONDONTWRITEBYTECODE':'1'}
        if os.environ.get('QA_OUT'):env['QA_OUT']=os.environ['QA_OUT']
        raise SystemExit(subprocess.run([sys.executable,__file__,'--inside'],cwd=ROOT,env=env).returncode)
from playwright.sync_api import sync_playwright
server=subprocess.Popen([sys.executable,'-m','gemini_video','--browser-demo'],cwd=ROOT,stdout=subprocess.PIPE,text=True)
try:
    url=re.search(r'http://127\.0\.0\.1:\d+/',server.stdout.readline()).group()
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
        for width in (480,1440):
            page=browser.new_page(viewport={'width':width,'height':900}); blocked=[];errors=[];generation=[]
            def route(r):
                if not r.request.url.startswith(url):blocked.append(r.request.url);r.abort();return
                if r.request.url.endswith('/api/analyze'):generation.append(r.request.url)
                r.continue_()
            page.route('**/*',route);page.on('pageerror',lambda e:errors.append(str(e)));page.goto(url);page.wait_for_function('() => connected')
            page.locator('#settings').click();page.locator('#project-name').fill('Proyecto ficticio');page.locator('#add-project').click();page.get_by_text('Proyecto actualizado.').wait_for();page.locator('#close-settings').click()
            page.locator('#project').select_option(label='Proyecto ficticio');page.wait_for_function('() => current.selected')
            page.locator('#prompt').fill('¿Qué ves?');page.locator('#analyze').click();page.wait_for_function("() => current.result && !current.busy")
            assert page.locator('#output').inner_text();assert len(generation)==1
            page.locator('[data-section=clips]').click();page.get_by_role('button',name='Abrir análisis guardado').wait_for();assert not page.get_by_role('button',name='Ver ejemplo').is_visible();assert not page.locator('.clip-config').evaluate('(n)=>n.open')
            page.locator('.clip-config summary').click(); mode=page.locator('.clip-config select').nth(2); assert mode.locator('option').all_text_contents()==['Adaptativo','Muestreo fijo','Automático']; mode.select_option('STATIC'); assert mode.input_value()=='STATIC'; mode.select_option('AGENTIC'); page.locator('.clip-config summary').click()
            tracking=page.get_by_label('Generar tracking');tracking.check();assert page.locator('#clip-tracking-help').is_visible();tracking.uncheck();assert page.locator('#clip-tracking-help').is_hidden();assert len(generation)==1
            if os.environ.get('QA_OUT'):page.screenshot(path=str(Path(os.environ['QA_OUT'])/f'clips-inicio-{width}.png'))
            page.get_by_text('Más opciones',exact=True).click();page.get_by_role('button',name='Ver ejemplo').click();page.locator('.tac-workspace').wait_for()
            assert page.locator('.clip-results pre').count()==0
            assert page.locator('.tac-tab').count()>0
            page.locator('[data-focus=chart-V19]').click();assert page.get_by_label('Mostrar tracking').is_disabled()
            assert page.locator('.tac-stage svg').count()==1
            assert not page.locator('.clip-results').get_by_text('Respuesta original',exact=True).count()
            if os.environ.get('QA_OUT'):
                page.locator('.tac-chart-head').scroll_into_view_if_needed();page.screenshot(path=str(Path(os.environ['QA_OUT'])/f'clips-resultado-{width}.png'))
            page.locator('.clip-footer button.primary').click();assert page.get_by_text('Análisis completo (para volver a abrirlo)').is_visible();page.get_by_role('button',name='Cancelar',exact=True).click()
            for section in ('partidos','jugadores'):
                page.locator(f'[data-section={section}]').click();assert not page.locator('.report-compare').evaluate('(n)=>n.open')
                page.get_by_role('button',name='Ver ejemplo').click();page.locator('.report-content').wait_for();assert not page.get_by_text('Respuesta original',exact=True).count();assert page.locator('.report-content pre').count()==0
                page.evaluate("""()=>{const s=reportState[activeSection];s.dto={report:{sections:[{kind:reportKinds[activeSection].kind,partial:true,source_text:'{\"debug_internal\":123}',narrative:[]}]}};drawReportBody(s,document.querySelector('.report-body'));}""")
                assert 'debug_internal' not in page.locator('.report-body').inner_text();assert 'No hay una lectura disponible' in page.locator('.report-body').inner_text();assert page.locator('.partial-banner').count()==1
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth && document.querySelector(".workspace").scrollWidth <= document.querySelector(".workspace").clientWidth')
            assert not blocked and not errors and len(generation)==1
            print(f'PASS analyst workflow {width}px · four sections, no raw JSON, no remote access')
            page.close()
        browser.close()
finally:
    server.terminate();server.wait(timeout=10)
