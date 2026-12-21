"""Synthetic local browser checks. Optional capture contains only fictitious data."""
import argparse
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gemini_video.browser_demo import make_server


def main(capture=False):
    server = make_server()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_port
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
                def route_handler(route):
                    if not route.request.url.startswith(origin + '/'):
                        blocked.append(route.request.url); route.abort()
                    else:
                        if route.request.url.endswith('/api/analyze'):
                            requests.append(route.request.post_data_json)
                        route.continue_()
                page.route('**/*', route_handler)
                page.goto(origin, wait_until='load')
                page.locator('#choose').wait_for()
                page.locator('input[type=file]').set_input_files({'name': 'fixture-sintetico.mp4', 'mimeType': 'video/mp4', 'buffer': b'synthetic-not-video'})
                page.locator('#filename').get_by_text('fixture-sintetico.mp4').wait_for()
                page.locator('#settings').click()
                assert page.locator('#key-label').is_hidden()
                page.locator('#project-name').fill('Proyecto ficticio')
                page.locator('#add-project').click()
                page.get_by_text('Proyecto actualizado.').wait_for()
                page.locator('#close-settings').click()
                page.locator('#project').select_option(label='Proyecto ficticio')
                page.wait_for_function("() => current && current.selected === document.querySelector('#project').value && !!current.selected")
                page.reload()
                page.wait_for_function("document.querySelector('#project').value !== ''")
                page.locator('input[type=file]').set_input_files({'name': 'fixture-sintetico.mp4', 'mimeType': 'video/mp4', 'buffer': b'synthetic-not-video'})
                page.locator('#filename').get_by_text('fixture-sintetico.mp4').wait_for()
                page.locator('#mode').select_option('STATIC')
                page.locator('#fps').fill('2')
                page.locator('#resolution').select_option('LOW')
                page.locator('#remove-video').click()
                page.wait_for_function("() => current && !current.filename")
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
                    page.screenshot(path=str(ROOT / 'docs' / 'gv-02-text-synthetic.png'))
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
                page.locator('input[type=file]').set_input_files({'name': 'fixture-sintetico.mp4', 'mimeType': 'video/mp4', 'buffer': b'synthetic-not-video'})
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
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                context.close()
            browser.close()
        assert not blocked, blocked
        print('PASS: synthetic browser flows, security checks, 3 viewports, no external browser requests')
        print('Chromium:', subprocess.check_output(['/usr/bin/chromium', '--version'], text=True).strip())
    finally:
        server.shutdown(); server.server_close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--capture', action='store_true')
    main(parser.parse_args().capture)
