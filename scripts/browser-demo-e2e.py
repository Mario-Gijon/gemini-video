"""Synthetic local browser checks. Optional capture contains only fictitious data."""
import argparse
from http.client import HTTPConnection
import json
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time

# Chromium and the demo process must never inherit the user's configuration.
if __name__ == "__main__" and "--isolated" not in sys.argv:
    with tempfile.TemporaryDirectory(prefix="gv-browser-") as directory:
        base = Path(directory)
        for name in ("home", "config", "cache", "data", "runtime"):
            (base / name).mkdir(mode=0o700)
        environment = {"PATH": "/usr/bin:/bin", "HOME": str(base / "home"), "LANG": "C.UTF-8",
                       "XDG_CONFIG_HOME": str(base / "config"), "XDG_CACHE_HOME": str(base / "cache"),
                       "XDG_DATA_HOME": str(base / "data"), "XDG_RUNTIME_DIR": str(base / "runtime"),
                       "PYTHONDONTWRITEBYTECODE": "1"}
        raise SystemExit(subprocess.run([sys.executable, __file__, "--isolated", *sys.argv[1:]], env=environment).returncode)

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
(ROOT / "scratch").mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT))


def wait_for_js(page, expression, timeout=15):
    # Poll from Python so strict CSP remains enabled during the test.
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if page.evaluate(expression):
            return
        time.sleep(.1)
    raise TimeoutError(expression)


def main(capture=False):
    process = subprocess.Popen([sys.executable, "-m", "gemini_video", "--browser-demo"], cwd=ROOT,
                               stdout=subprocess.PIPE, text=True)
    line = process.stdout.readline()
    match = re.search(r"http://127\.0\.0\.1:(\d+)/", line)
    if not match:
        process.terminate()
        process.wait(timeout=5)
        raise RuntimeError("No se pudo iniciar la demostración sintética.")
    port = int(match[1])
    origin = f'http://127.0.0.1:{port}'
    def http(method, path, body=None, headers=None):
        c = HTTPConnection('127.0.0.1', port, timeout=3)
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse(); status, data = r.status, r.read(); c.close()
        return status, data
    def post(path, value, extra=None):
        h = {'Origin': origin, 'Content-Type': 'application/json'}
        h.update(extra or {})
        return http('POST', path, json.dumps(value), h)
    try:
        assert http('GET', '/')[0] == 200
        for path in ['/../README.md', '/?x=1', '/api/state', '/web/', '/%2e%2e/README.md']:
            assert http('GET', path)[0] == 404
        assert http('GET', '/', headers={'Host': 'evil.test'})[0] == 403
        assert http('GET', '/', headers={'Origin': 'http://evil.test'})[0] == 403
        assert http('GET', '/', headers={'Sec-Fetch-Site': 'cross-site'})[0] == 403
        assert post('/api/state', {}, {'Origin': 'http://evil.test'})[0] == 403
        assert http('POST', '/api/state', '{}', {'Content-Type': 'application/json'})[0] == 403
        assert post('/api/select', {'name': '/etc/movie.mp4', 'type': 'video/mp4'})[1] == b'false'
        assert post('/api/select', {'name': 'x.mp4', 'type': 'video/mp4', 'bytes': 'x'})[0] == 400
        assert post('/api/select', {'name': 'x' * 17000, 'type': 'video/mp4'})[0] == 400
        assert post('/api/unknown', {})[0] == 404
        assert post('/api/profile', {'action': 'add', 'id': None, 'name': 'Ficticio', 'key': 'FAKE_NEVER_ACCEPT'})[0] == 400
        assert post('/api/profile', {'action': 'add', 'id': None, 'name': 'Ficticio', 'key': None})[0] == 400
        assert post('/api/profile', {'action': 'replace', 'id': None, 'name': None, 'key': '雪'})[0] == 400
        assert post('/api/profile', {'action': 'replace', 'id': None, 'name': None})[1] == b'false'
        assert post('/api/analyze', {'prompt': 'test', 'scenario': 'success', 'options': {'model': 'gemini-helium', 'mode': 'AGENTIC', 'thinking': 'HIGH', 'resolution': 'HIGH', 'fps': 2}})[1] == b'false'
        assert http('OPTIONS', '/api/state')[0] != 200
        blocked = []
        requests = []
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path='/usr/bin/chromium', headless=True,
                args=['--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
            for width, height in [(480, 540), (760, 640), (1180, 800)]:
                context = browser.new_context(viewport={'width': width, 'height': height}, permissions=['clipboard-read', 'clipboard-write'], accept_downloads=True)
                page = context.new_page()
                catalog_requests = []
                def route_handler(route):
                    if not route.request.url.startswith(origin + '/'):
                        blocked.append(route.request.url); route.abort()
                    else:
                        if route.request.url.endswith('/api/analyze'):
                            requests.append(route.request.post_data_json)
                        if route.request.url.endswith('/api/models'):
                            catalog_requests.append(route.request.post_data_json)
                        route.continue_()
                page.route('**/*', route_handler)
                page.goto(origin, wait_until='load')
                page.locator('#choose').wait_for()
                page.locator('#demo-playground-input').set_input_files({'name': 'fixture-sintetico.mp4', 'mimeType': 'video/mp4', 'buffer': b'synthetic-not-video'})
                page.locator('#filename').get_by_text('fixture-sintetico.mp4').wait_for()
                page.locator('#settings').click()
                assert page.locator('#key-label').is_hidden()
                page.locator('#project-name').fill('Proyecto ficticio')
                page.locator('#add-project').click()
                page.get_by_text('Proyecto actualizado.').wait_for()
                page.locator('#close-settings').click()
                page.locator('#project').select_option(label='Proyecto ficticio')
                wait_for_js(page, "() => current && current.selected === document.querySelector('#project').value && !!current.selected")
                page.reload()
                wait_for_js(page, "document.querySelector('#project').value !== ''")
                page.locator('#demo-playground-input').set_input_files({'name': 'fixture-sintetico.mp4', 'mimeType': 'video/mp4', 'buffer': b'synthetic-not-video'})
                page.locator('#filename').get_by_text('fixture-sintetico.mp4').wait_for()
                page.locator('#mode').select_option('STATIC')
                page.locator('#fps').fill('2')
                page.locator('#resolution').select_option('LOW')
                page.locator('#remove-video').click()
                wait_for_js(page, "() => current && !current.filename")
                assert page.locator('#input-kind').inner_text() == 'Entrada de texto'
                assert 'Vídeo opcional' in page.locator('#video-help').inner_text()
                for selector in ('#mode-field', '#resolution-field', '#fps-field', '#remove-video'):
                    assert page.locator(selector).is_hidden()
                page.locator('#prompt').fill('Instrucción ficticia de texto')
                assert page.locator('#analyze').is_enabled()
                page.locator('#analyze').click()
                page.get_by_text('Respuesta de ejemplo a una instrucción de texto.', exact=False).wait_for(timeout=10000)
                assert set(requests[-1]['options']) == {'model', 'thinking'}
                assert 'No aplicables' in page.locator('#metrics').inner_text()
                assert 'Estimación no disponible' in page.locator('#metrics').inner_text()
                if capture and width == 1180:
                    page.set_viewport_size({'width': 1180, 'height': 960})
                    page.evaluate("document.querySelector('.workspace').scrollTop = 0")
                    page.screenshot(path=str(ROOT / 'scratch' / 'gv-02-text-synthetic.png'))
                    page.set_viewport_size({'width': width, 'height': height})
                text_downloads = []
                page.on('download', lambda download: text_downloads.append(download))
                page.locator('#save').click()
                page.wait_for_timeout(500)
                text_meta = next(d for d in text_downloads if d.suggested_filename.endswith('.json'))
                text_data = json.loads(Path(text_meta.path()).read_text())
                assert text_data['input_type'] == 'text' and text_data['project'] == 'Proyecto ficticio'
                assert set(text_data['options']) == {'model', 'thinking_level', 'service_tier'}
                assert text_data['seconds']['upload'] is None and text_data['seconds']['processing'] is None
                assert text_data['cost_estimate']['estimated_usd'] is None
                assert 'key' not in json.dumps(text_data).lower()
                for scenario in ('partial', 'error'):
                    page.locator('#scenario').select_option(scenario)
                    page.locator('#analyze').click()
                    if scenario == 'partial':
                        page.get_by_text('Respuesta parcial ·', exact=False).wait_for(timeout=10000)
                    else:
                        page.get_by_text('No se pudo completar el análisis.', exact=True).wait_for(timeout=10000)
                page.locator('#scenario').select_option('success')
                page.locator('#demo-playground-input').set_input_files({'name': 'fixture-sintetico.mp4', 'mimeType': 'video/mp4', 'buffer': b'synthetic-not-video'})
                page.locator('#filename').get_by_text('fixture-sintetico.mp4').wait_for()
                assert page.locator('#input-kind').inner_text() == 'Entrada de vídeo'
                assert page.locator('#mode').input_value() == 'STATIC'
                assert page.locator('#fps').input_value() == '2'
                assert page.locator('#resolution').input_value() == 'LOW'
                page.locator('#mode').select_option('AGENTIC')
                assert page.locator('#fps').is_disabled() and page.locator('#fps').input_value() == ''
                page.locator('#prompt').fill('Prueba sintética')
                page.locator('#prompt').press('Control+Enter')
                page.get_by_text('Resultado simulado', exact=False).wait_for(timeout=10000)
                page.locator('#copy').click()
                page.wait_for_timeout(200)
                assert 'Resultado simulado' in page.evaluate('navigator.clipboard.readText()')
                downloads = []
                page.on('download', lambda download: downloads.append(download))
                page.locator('#save').click()
                page.wait_for_timeout(500)
                assert {d.suggested_filename for d in downloads} == {'resultado-sintetico.md', 'resultado-sintetico.json'}
                md = next(d for d in downloads if d.suggested_filename.endswith('.md'))
                meta = next(d for d in downloads if d.suggested_filename.endswith('.json'))
                assert 'Resultado simulado' in Path(md.path()).read_text()
                data = json.loads(Path(meta.path()).read_text())
                assert data['project'] == 'Proyecto ficticio'
                assert data['input_type'] == 'video'
                assert data['options']['media_processing'] == 'AGENTIC' and 'video_metadata' not in data['options']
                page.locator('#scenario').select_option('partial')
                page.locator('#analyze').click()
                page.get_by_text('Respuesta parcial ·', exact=False).wait_for(timeout=10000)
                assert page.locator('#output script, #output img, #output a').count() == 0
                assert page.evaluate('window.syntheticAttack === undefined')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                assert page.locator('#project').count() == 1
                page.locator('#scenario').select_option('error')
                page.locator('#analyze').click()
                page.get_by_text('No se pudo completar el análisis.', exact=True).wait_for(timeout=10000)
                assert page.locator('#copy').is_disabled()
                assert not catalog_requests
                page.locator('#scenario').select_option('success')
                page.locator('#catalog-scenario').select_option('flash')
                page.locator('#update-models').click()
                wait_for_js(page, "() => document.querySelector('#model').value === 'gemini-3.8-flash'")
                assert page.locator('#model option[value=gemini-helium]').count() == 0
                for selector in ('#mode-field', '#thinking-field', '#resolution-field', '#fps-field'):
                    assert page.locator(selector).is_hidden()
                page.locator('#analyze').click()
                page.get_by_text('Resultado simulado', exact=False).wait_for(timeout=10000)
                assert requests[-1]['options'] == {'model': 'gemini-3.8-flash'}
                page.locator('#catalog-scenario').select_option('text')
                page.locator('#update-models').click()
                wait_for_js(page, "() => document.querySelector('#model').value === 'synthetic-text'")
                assert page.locator('#analyze').is_disabled()
                page.locator('#remove-video').click()
                wait_for_js(page, "() => current && !current.filename")
                assert page.locator('#analyze').is_enabled()
                page.locator('#catalog-scenario').select_option('error')
                page.locator('#update-models').click()
                page.locator('#model-status').get_by_text('[bridge]', exact=False).wait_for()
                assert page.locator('#model').input_value() == 'synthetic-text'
                page.locator('#catalog-scenario').select_option('empty')
                page.locator('#update-models').click()
                page.get_by_text('No hay modelos compatibles en el catálogo.').wait_for()
                assert page.locator('#analyze').is_disabled()
                page.locator('#catalog-scenario').select_option('default')
                page.locator('#update-models').click()
                wait_for_js(page, "() => document.querySelector('#model').value === 'gemini-helium'")
                assert all(set(body) == {'scenario'} for body in catalog_requests)
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                context.close()
            browser.close()
        assert not blocked, blocked
        print('PASS: synthetic browser flows, security checks, 3 viewports, no external browser requests')
        print('Chromium:', subprocess.check_output(['/usr/bin/chromium', '--version'], text=True).strip())
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=5)
        process.stdout.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--capture', action='store_true')
    parser.add_argument('--isolated', action='store_true', help=argparse.SUPPRESS)
    main(parser.parse_args().capture)
