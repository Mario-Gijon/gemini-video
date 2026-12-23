"""Explicit loopback-only synthetic browser harness. Never used by native launchers."""
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import re
import subprocess
import tempfile
import threading

from .export import metadata
from .session import demo_run
from .web_bridge import Bridge, VIDEO_SUFFIXES, parse_options, fixture_models
from .webview_app import html_document
from .worker import WorkerError

MAX_BODY = 16384
MAX_ARCHIVE_BODY = 12_500_000


def synthetic_unavailable():
    """Offline SDK-shaped error for UI checks."""
    from google.genai.errors import APIError
    from .generation_errors import classify
    exc = APIError(503, {"error": {"code": 503, "status": "UNAVAILABLE",
                                  "message": "synthetic-private-marker"}}, None)
    return WorkerError(classify(exc), stage="generation")


class DemoBridge(Bridge):
    def __init__(self):
        super().__init__(demo=True, dispatch=self._fixture)
        self._scenario = 'success'

    def _fixture(self, path, prompt, options, progress):
        if self._scenario == "unavailable":
            progress("generating")
            raise synthetic_unavailable()
        result = demo_run(path, prompt, options, progress)
        if self._scenario == 'error':
            raise WorkerError('worker_failed')
        if self._scenario == 'partial':
            return replace(result, text='## Respuesta parcial simulada\n\n<script>window.syntheticAttack=1</script>\n\n[enlace](https://example.invalid) ![imagen](https://example.invalid/a)\n', finish_reason='MAX_TOKENS', partial=True)
        if prompt.startswith('Analiza solo el vídeo seleccionado como analista táctico de fútbol.'):
            from .clip_fixtures import demo_clip_result
            result = demo_clip_result(result)
        return result

    def profile_action(self, action, ident=None, name=None):
        return super().profile_action(action, ident, name)

    def update_models(self, scenario="default"):
        if scenario not in ("default", "flash", "text", "empty", "error"):
            return False
        return self._update_models(lambda credential: fixture_models(credential, scenario))

    def select(self, name, mime):
        with self._lock:
            if self._session.busy:
                return False
            valid = (isinstance(name, str) and 0 < len(name) <= 255 and
                     not any(c in name for c in ('/', '\\', '\x00')) and
                     not any(ord(c) < 32 or ord(c) == 127 for c in name) and
                     Path(name).suffix.lower() in VIDEO_SUFFIXES and
                     isinstance(mime, str) and len(mime) <= 100 and
                     (not mime or re.fullmatch(r'video/[a-zA-Z0-9.+-]+', mime)))
            if valid:
                self._path = Path(name)
            self._status = 'Vídeo simulado seleccionado.' if valid else 'Selecciona un vídeo compatible.'
            self._changed()
            return bool(valid)

    def analyze(self, prompt, data, scenario):
        with self._lock:
            if (self._session.busy or not self._selected or not isinstance(prompt, str)
                    or not prompt.strip() or len(prompt) > 8000
                    or scenario not in ('success', 'partial', 'error', 'unavailable')):
                return False
            try:
                options = parse_options(data, 'video' if self._path is not None else 'text',
                                        self._entry().available())
                if options.model != self._entry().selected:
                    raise ValueError("Model not selected")
            except (ValueError, TypeError, KeyError):
                self._status = 'Opciones no válidas. Revisa los valores.'
                self._changed()
                return False
            self._scenario = scenario
            self._phase = 'starting'
            self._status = 'Iniciando simulación…'
            if not self._session.start(self._path, prompt, options, project_label=next(p['name'] for p in self._profiles if p['id'] == self._selected)):
                return False
            self._result = None
            self._changed()
            return True

    def export(self):
        with self._lock:
            if not self._result:
                return None
            return {'text': self._result.text, 'metadata': metadata(self._result)}


def browser_document():
    doc = html_document()
    doc = doc.replace("connect-src 'none'", "connect-src 'self'; media-src 'self'")
    doc = doc.replace("script-src 'unsafe-eval'", "script-src 'self'")
    return doc.replace('<script>', '<script src="/adapter.js"></script>\n<script>', 1).encode('utf-8')


def make_server():
    bridge = DemoBridge()
    adapter = (Path(__file__).parent / 'web' / 'browser_adapter.js').read_bytes()
    document = browser_document()
    fixture_dir = tempfile.TemporaryDirectory(prefix='gv-demo-clip-')
    fixture_lock = threading.Lock()
    fixture_path = Path(fixture_dir.name) / 'synthetic.mp4'

    def sample_video():
        with fixture_lock:
            if not fixture_path.exists():
                subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                    'testsrc2=size=320x180:rate=15:duration=12', '-c:v', 'libx264',
                    '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
                    str(fixture_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=30, check=True)
            return fixture_path

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, format, *args):
            pass

        def safe_request(self, *, post=False):
            host = f'127.0.0.1:{self.server.server_port}'
            origin = f'http://{host}'
            if (self.headers.get_all('Host') != [host] or
                (post and self.headers.get_all('Origin') != [origin]) or
                (not post and self.headers.get_all('Origin') not in (None, [origin])) or
                self.headers.get('Sec-Fetch-Site', 'none') not in ('none', 'same-origin')):
                return False
            return True

        def reply(self, status, data=b'', kind='text/plain; charset=utf-8'):
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            self.send_header('Connection', 'close')
            self.end_headers()
            self.wfile.write(data)
            self.close_connection = True

        def do_GET(self):
            if not self.safe_request():
                return self.reply(403)
            if self.path == '/':
                return self.reply(200, document, 'text/html; charset=utf-8')
            if self.path == '/synthetic-clip':
                from .clip_stream import byte_range, CHUNK
                try:
                    path = sample_video()
                    size = path.stat().st_size
                    start, end = byte_range(self.headers.get('Range'), size)
                except (ValueError, OSError, subprocess.SubprocessError):
                    return self.reply(416)
                self.send_response(206 if self.headers.get('Range') else 200)
                self.send_header('Content-Type', 'video/mp4')
                self.send_header('Content-Length', str(end-start+1))
                self.send_header('Accept-Ranges', 'bytes')
                self.send_header('Cache-Control', 'no-store')
                if self.headers.get('Range'):
                    self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, size))
                self.end_headers()
                try:
                    with path.open('rb') as stream:
                        stream.seek(start)
                        while start <= end:
                            data = stream.read(min(CHUNK, end-start+1))
                            if not data: break
                            self.wfile.write(data); start += len(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return
            if self.path == '/adapter.js':
                return self.reply(200, adapter, 'text/javascript; charset=utf-8')
            return self.reply(404)

        def do_POST(self):
            if not self.safe_request(post=True):
                return self.reply(403)
            if self.path not in ('/api/state', '/api/select', '/api/remove-video', '/api/analyze', '/api/export', '/api/profile',
                                 '/api/models', '/api/model', '/api/generation-error-fixture', '/api/clip-fixture', '/api/report-fixture', '/api/player-card', '/api/mock-archive', '/api/validate-archive', '/api/import-report', '/api/clip-export'):
                return self.reply(404)
            try:
                if self.headers.get_all('Content-Length') is None or len(self.headers.get_all('Content-Length')) != 1 or self.headers.get('Transfer-Encoding'):
                    raise ValueError()
                length = int(self.headers['Content-Length'])
                limit = 50_000_000 if self.path == '/api/clip-export' else MAX_ARCHIVE_BODY if self.path in ('/api/mock-archive', '/api/validate-archive', '/api/import-report') else MAX_BODY
                if length < 0 or length > limit or self.headers.get('Content-Type') != 'application/json':
                    raise ValueError()
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError()
                if self.path == '/api/state' and not payload:
                    result = bridge.state()
                elif self.path == '/api/remove-video' and not payload:
                    result = bridge.remove_video()
                elif self.path == '/api/select' and set(payload) == {'name', 'type'}:
                    result = bridge.select(payload['name'], payload['type'])
                elif self.path == '/api/analyze' and set(payload) == {'prompt', 'options', 'scenario'}:
                    result = bridge.analyze(payload['prompt'], payload['options'], payload['scenario'])
                elif self.path == '/api/profile' and set(payload) == {'action', 'id', 'name'}:
                    result = bridge.profile_action(payload['action'], payload['id'], payload['name'])
                elif self.path == '/api/models' and set(payload) == {'scenario'}:
                    result = bridge.update_models(payload['scenario'])
                elif self.path == '/api/generation-error-fixture' and not payload:
                    from .session import ErrorInfo
                    from .ui_text import error_message
                    error = synthetic_unavailable()
                    result = {'error': error_message(ErrorInfo(error.code, False, error.stage)), 'error_code': error.code, 'error_stage': error.stage}
                elif self.path == '/api/clip-fixture' and (not payload or (set(payload) == {'tracking'} and type(payload['tracking']) is bool)):
                    from .clip_fixtures import advanced_clip_dto, tracking_clip_fixture
                    if payload.get('tracking'):
                        from .report import ingest_generated_result, semantic_dto
                        from types import SimpleNamespace
                        result = semantic_dto(ingest_generated_result(SimpleNamespace(text=json.dumps(tracking_clip_fixture()), partial=False, finish_reason='STOP'), 'clip', duration_s=12))
                    else:
                        result = advanced_clip_dto()
                elif self.path == '/api/report-fixture' and set(payload) == {'kind'}:
                    result = bridge.report_fixture(payload['kind'])
                elif self.path == '/api/player-card' and set(payload) == {'report', 'identity'}:
                    from .player_card import player_card
                    result = {'svg': player_card(payload['report'], payload['identity'])}
                elif self.path == '/api/mock-archive' and set(payload) == {'report', 'options', 'half', 'identity', 'partial', 'focus'}:
                    from .archive import validate_archive
                    from datetime import datetime, timezone
                    options = parse_options(payload['options'], 'video', (payload['options'].get('model'),))
                    result_obj = replace(demo_run(Path('synthetic.mp4'), '', options, lambda _: None), project_label='Proyecto sintético', finish_reason='MAX_TOKENS' if payload['partial'] else 'STOP', partial=payload['partial'])
                    result = validate_archive({'format': 'gemini-video-result', 'version': 1, 'report': payload['report'], 'focus': payload['focus'], 'provenance': {'created_at': datetime.now(timezone.utc).isoformat(), 'source_basename': 'video-sintetico.mp4', 'source_mtime': None, 'half': payload['half'], 'identity': payload['identity'], 'metadata': metadata(result_obj)}})
                elif self.path == '/api/validate-archive' and set(payload) == {'data'}:
                    from .archive import decode_archive
                    from .report import semantic_dto
                    envelope = decode_archive(payload['data'].encode('utf-8'))
                    if envelope['format'] == 'gemini-video-result':
                        document = {'format':'gemini-video-document', 'version':1, 'current':{'origin':'generated','report':envelope['report'],'result':envelope},'attempts':[]}
                    else: document = envelope
                    result = {'document': document, 'dto': semantic_dto(document['current']['report'])}
                elif self.path == '/api/clip-export' and set(payload) == {'document', 'choices', 'chart', 'pdfCharts'}:
                    import base64
                    import time
                    from .archive import validate_document
                    from .clip_export import ClipExport, validate_charts
                    from .report import semantic_dto
                    doc = validate_document(payload['document'])
                    section = doc['current']['report']['sections'][0]
                    if section['kind'] != 'clip': raise ValueError()
                    choices = payload['choices']
                    allowed = {'pdf','report','extra','png','svg','json'}
                    if (not isinstance(choices, list) or not choices or any(c not in allowed for c in choices)
                            or len(set(choices)) != len(choices)): raise ValueError()
                    dto = semantic_dto(doc['current']['report'])
                    available = {k for k,v in dto.get('clip_visualizations', {}).get(section['id'], {}).items() if v}
                    charts = validate_charts([payload['chart']] if payload['chart'] else [], available)
                    pdf_charts = validate_charts(payload['pdfCharts'], available)
                    if (('png' in choices or 'svg' in choices) and not charts
                            or 'pdf' in choices and available and not pdf_charts): raise ValueError()
                    with tempfile.TemporaryDirectory(prefix='gv-demo-export-') as tmp:
                        suffix = '.zip' if len(choices) > 1 else {'pdf':'.pdf','report':'.md','extra':'.md','png':'.png','svg':'.svg','json':'.json'}[choices[0]]
                        path = Path(tmp)/('clips-sinteticos' + suffix)
                        job = ClipExport()
                        job.start(path, doc, choices, charts, pdf_charts, None)
                        deadline = time.monotonic() + 60
                        while job.state()['busy'] and time.monotonic() < deadline: time.sleep(.05)
                        if job.state()['busy']: job.cancel()
                        if not path.is_file() or path.stat().st_size > 32_000_000: raise ValueError()
                        result = {'name':path.name, 'data':base64.b64encode(path.read_bytes()).decode('ascii')}
                elif self.path == '/api/import-report' and set(payload) == {'kind', 'data'}:
                    from .report import import_text, semantic_dto
                    result = semantic_dto(import_text(payload['data'], payload['kind']))
                elif self.path == '/api/model' and set(payload) == {'model'}:
                    result = bridge.select_model(payload['model'])
                elif self.path == '/api/export' and not payload:
                    result = bridge.export()
                else:
                    raise ValueError()
            except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
                return self.reply(400)
            return self.reply(200, json.dumps(result, ensure_ascii=False, allow_nan=False).encode(), 'application/json; charset=utf-8')

    class DemoServer(ThreadingHTTPServer):
        def server_close(self):
            super().server_close()
            fixture_dir.cleanup()

    return DemoServer(('127.0.0.1', 0), Handler)


def run():
    server = make_server()
    print(f'Simulación sintética local: http://127.0.0.1:{server.server_port}/ (Ctrl-C para terminar)', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
