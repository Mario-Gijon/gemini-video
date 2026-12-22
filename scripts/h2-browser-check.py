"""Isolated Chromium H2 screenshots and navigation checks, synthetic data only."""
import os, re, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-h2-') as tmp:
        base = Path(tmp)
        for name in ('home','config','cache','data','runtime'): (base/name).mkdir(mode=0o700)
        env = {'PATH':'/usr/bin:/bin', 'HOME':str(base/'home'), 'LANG':'C.UTF-8', 'XDG_CONFIG_HOME':str(base/'config'), 'XDG_CACHE_HOME':str(base/'cache'), 'XDG_DATA_HOME':str(base/'data'), 'XDG_RUNTIME_DIR':str(base/'runtime'), 'PYTHONDONTWRITEBYTECODE':'1'}
        raise SystemExit(subprocess.run([sys.executable, __file__, '--inside'], cwd=ROOT, env=env).returncode)
from playwright.sync_api import sync_playwright
server = subprocess.Popen([sys.executable, '-m', 'gemini_video', '--browser-demo'], cwd=ROOT, stdout=subprocess.PIPE, text=True)
try:
    url = re.search(r'http://127\.0\.0\.1:\d+/', server.stdout.readline()).group()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path='/usr/bin/chromium', args=['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
        for width, height in [(480,700),(760,800),(1180,800),(1440,900)]:
            page = browser.new_page(viewport={'width':width,'height':height})
            unexpected, generation, errors = [], [], []
            def check(route):
                request=route.request
                if not request.url.startswith(url): unexpected.append(request.url); route.abort(); return
                if request.url.endswith('/api/analyze'): generation.append(request.url)
                route.continue_()
            page.route('**/*', check)
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(url); page.wait_for_function('() => connected')
            # Synthetic Playground result through its existing flow.
            page.locator('#settings').click(); page.locator('#project-name').fill('Proyecto ficticio'); page.locator('#add-project').click(); page.get_by_text('Proyecto actualizado.').wait_for(); page.locator('#close-settings').click()
            page.locator('#project').select_option(label='Proyecto ficticio'); page.wait_for_function('() => current && current.selected')
            page.locator('#prompt').fill('Describe esta escena sintética'); page.locator('#analyze').click(); page.wait_for_function('() => current && current.result')
            page.wait_for_function("() => !current.busy && outputState === 'result' && !!document.querySelector('#output h2') && !document.querySelector('#metrics').textContent.includes('Esperando')")
            (ROOT / "scratch/h2-captures").mkdir(parents=True, exist_ok=True); page.screenshot(path=str(ROOT/f'scratch/h2-captures/chromium-{width}-playground.png'))
            generation.clear()
            for name in ('clips','partidos','jugadores'):
                page.locator(f'[data-section="{name}"]').click()
                assert page.get_by_text('Tu próxima observación empieza aquí').is_visible()
                page.get_by_role('button',name='Ver ejemplo').click(); page.get_by_text('Ejemplo sintético cargado.').wait_for()
                assert page.locator('.event').count() == 3
                assert page.locator('.partial-banner').count() == (1 if name == 'jugadores' else 0)
                (ROOT / "scratch/h2-captures").mkdir(parents=True, exist_ok=True); page.screenshot(path=str(ROOT/f'scratch/h2-captures/chromium-{width}-{name}.png'))
                if width == 1180:
                    page.locator('.workspace').evaluate('(node) => node.scrollTop = node.scrollHeight')
                    (ROOT / "scratch/h2-captures").mkdir(parents=True, exist_ok=True); page.screenshot(path=str(ROOT/f'scratch/h2-captures/chromium-{width}-{name}-detail.png'))
                    page.locator('.workspace').evaluate('(node) => node.scrollTop = 0')
                assert page.evaluate('() => document.documentElement.scrollWidth <= innerWidth && document.querySelector(".workspace").scrollWidth <= document.querySelector(".workspace").clientWidth')
            page.locator('[data-section="clips"]').click(); page.locator('summary').click(); page.locator('.context-grid textarea').first.fill('Nota de clip')
            page.locator('[data-section="partidos"]').click(); page.locator('[data-section="clips"]').click(); page.locator('summary').click(); assert page.locator('.context-grid textarea').first.input_value() == 'Nota de clip'
            page.get_by_role('button',name='Importar informe').click(); page.get_by_text('La importación solo está disponible en la aplicación de escritorio.').wait_for()
            # Hold an import while navigating away and back. Cancellation preserves the report.
            page.evaluate("""() => {
              window.savedChoose = api().choose_report;
              window.chooseCalls = 0;
              api().choose_report = () => { window.chooseCalls++; return new Promise(resolve => { window.finishImport = resolve; }); };
            }""")
            page.get_by_role('button',name='Importar informe').click()
            assert page.get_by_role('button',name='Ver ejemplo').is_disabled()
            page.locator('[data-section="partidos"]').click()
            page.locator('[data-section="clips"]').click()
            assert page.get_by_role('button',name='Importar informe').is_disabled()
            assert page.get_by_role('button',name='Ver ejemplo').is_disabled()
            assert page.locator('.event').count() == 3
            page.evaluate('() => finishImport({cancelled:true})')
            page.get_by_text('Importación cancelada.').wait_for()
            assert page.locator('.event').count() == 3
            assert page.evaluate('() => chooseCalls') == 1
            page.evaluate('() => { api().choose_report = savedChoose; }')
            # Hold an example response too, then navigate and verify it resolves in its own section.
            page.evaluate("""() => {
              window.savedFixture = api().report_fixture;
              api().report_fixture = kind => new Promise(resolve => { window.finishExample = () => savedFixture(kind).then(resolve); });
            }""")
            page.get_by_role('button',name='Ver ejemplo').click()
            page.locator('[data-section="jugadores"]').click()
            page.locator('[data-section="clips"]').click()
            assert page.get_by_role('button',name='Ver ejemplo').is_disabled()
            page.evaluate('() => { finishExample(); }')
            page.get_by_text('Ejemplo sintético cargado.').wait_for()
            assert page.get_by_role('button',name='Importar informe').is_enabled()
            page.evaluate('() => { api().report_fixture = savedFixture; }')
            # Empty and hostile text are rendered as inert text, with no fabricated chart.
            page.evaluate("""() => { reportState.clips.dto = {report:{sections:[{id:'empty',kind:'clip',source_text:'<img src=x onerror=alert(1)>',partial:true}]}}; showSection('clips'); }""")
            assert page.locator('.partial-banner').is_visible() and page.locator('.bar-row').count() == 0
            assert page.locator('.report-prose').inner_text() == '<img src=x onerror=alert(1)>'
            assert page.locator('#report-view img, #report-view script').count() == 0
            page.locator('#collapse').focus(); before=page.locator('#collapse').get_attribute('aria-expanded'); page.keyboard.press('Enter'); assert page.locator('#collapse').get_attribute('aria-expanded') != before
            assert not unexpected and not generation and not errors, (unexpected,generation,errors)
            page.close(); print(f'Chromium {width}: PASS')
        browser.close()
finally:
    server.terminate(); server.wait(timeout=5)
