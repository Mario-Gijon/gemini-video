"""Local Clips exports. SVG and text are treated as untrusted input."""
import os
import math
from pathlib import Path
import re
import shutil
import tempfile
import threading
import xml.etree.ElementTree as ET
import zipfile

from .archive import encode_archive, same_source
from .local_media import source_digest

NS = 'http://www.w3.org/2000/svg'
TAGS = {'svg', 'g', 'rect', 'circle', 'line', 'text', 'title', 'path'}
ATTRS = {'viewBox','x','y','x1','y1','x2','y2','cx','cy','r','rx','width','height',
         'fill','fill-opacity','stroke','stroke-width','stroke-dasharray','stroke-opacity',
         'font-size','font-family','font-weight','text-anchor','d','opacity'}
NUM = r'-?(?:\d+(?:\.\d*)?|\.\d+)'
MAX_SVG = 2_000_000
MAX_CHARTS = 72
FORMATS = {'pdf', 'report', 'extra', 'png', 'svg', 'original', 'json', 'charts_png', 'charts_svg'}


def safe_svg(value):
    """Accept only the primitive SVG vocabulary produced by the C2 renderer."""
    if not isinstance(value, str) or len(value.encode('utf-8')) > MAX_SVG or '<!' in value or '<?' in value:
        raise ValueError('Invalid SVG')
    try:
        root = ET.fromstring(value)
    except ET.ParseError:
        raise ValueError('Invalid SVG') from None
    if root.tag != '{%s}svg' % NS: raise ValueError('Invalid SVG root')
    stack = [(root, 0)]
    while stack:
        node, depth = stack.pop()
        if depth > 8 or depth and node.tag == '{%s}svg' % NS: raise ValueError('Invalid SVG nesting')
        stack.extend((child, depth + 1) for child in node)
    count = 0
    for node in root.iter():
        count += 1
        if count > 25000 or node.tag not in {'{%s}%s' % (NS, tag) for tag in TAGS}:
            raise ValueError('Invalid SVG element')
        for key, v in node.attrib.items():
            if key not in ATTRS or len(v) > 100000: raise ValueError('Invalid SVG attribute')
            if key in ('fill', 'stroke'):
                ok = bool(re.fullmatch(r'#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?|none', v))
            elif key == 'font-family':
                ok = v in ('system-ui, sans-serif', 'sans-serif')
            elif key == 'font-weight':
                ok = v in ('normal', 'bold', '400', '500', '600', '700', '800')
            elif key == 'text-anchor':
                ok = v in ('start', 'middle', 'end')
            elif key == 'd':
                ok = bool(re.fullmatch(r'[MmLlHhVvCcSsQqTtAaZz0-9., +\-]+', v))
            elif key == 'viewBox':
                ok = bool(re.fullmatch(r'\s*' + NUM + r'(?:[ ,]+' + NUM + r'){3}\s*', v))
            elif key == 'stroke-dasharray':
                ok = bool(re.fullmatch(NUM + r'(?:[ ,]+' + NUM + r')*', v))
            else:
                ok = bool(re.fullmatch(NUM + r'%?', v))
            if not ok: raise ValueError('Invalid SVG value')
            if key not in ('fill', 'stroke', 'font-family', 'font-weight', 'text-anchor'):
                numbers = re.findall(NUM, v)
                if len(numbers) > 20000 or any(len(n) > 24 or abs(float(n)) > 1_000_000 for n in numbers):
                    raise ValueError('Invalid SVG coordinates')
        if node.text and len(node.text) > 10000: raise ValueError('SVG text too long')
    box = [float(x) for x in re.split(r'[ ,]+', root.attrib.get('viewBox', '').strip())]
    if (len(box) != 4 or box[:2] != [0, 0] or not 1 <= box[2] <= 4096
            or not 1 <= box[3] <= 12000):
        raise ValueError('Invalid SVG bounds')
    ET.register_namespace('', NS)
    return ET.tostring(root, encoding='utf-8'), box[2], box[3]


def clean_markdown(text):
    """Keep Markdown structure while making raw HTML and links inert."""
    if not isinstance(text, str) or len(text) > 2_000_000: raise ValueError('Invalid text')
    text = re.sub(r'(?is)<(script|style|iframe|object)\b[^>]*>.*?(?:</\1\s*>|$)', '', text)
    text = '\n'.join(re.sub(r'(?i)<br\s*/?>', ' · ' if '|' in line else '  \n', line)
                     for line in text.split('\n'))
    text = re.sub(r'(?i)!?\[([^\]\n]*)\]\([^\n)]*\)', lambda m: m.group(1), text)
    text = re.sub(r'!?\[([^\]\n]*)\]\[[^\]\n]*\]', lambda m: m.group(1), text)
    text = re.sub(r'(?m)^\s*\[[^\]\n]+\]:[^\n]*', '', text)
    text = re.sub(r'(?i)\b(?:https?|javascript|data|file|ftp|mailto):[^\s<>]+', '[enlace omitido]', text)
    text = re.sub(r'<[^>\n]*>', '', text)
    return text.replace('<', '&lt;').replace('>', '&gt;')


def report_texts(section):
    advanced = section.get('advanced_clip') or {}
    report = advanced.get('report_markdown') or ('' if advanced else section.get('source_text', ''))
    extra = advanced.get('custom_answer_markdown') or ''
    return clean_markdown(report), clean_markdown(extra)


def _graphics(svg):
    import cairo
    import gi
    gi.require_version('Rsvg', '2.0')
    from gi.repository import Rsvg
    data, width, height = safe_svg(svg)
    handle = Rsvg.Handle.new_from_data(data)
    def render(context, x, y, w, h):
        viewport = Rsvg.Rectangle()
        viewport.x, viewport.y, viewport.width, viewport.height = x, y, w, h
        if not handle.render_document(context, viewport): raise ValueError('SVG rendering failed')
    return render, width, height


def png_chart(svg, path):
    import cairo
    render, w, h = _graphics(svg)
    scale = min(1600 / w, 3000 / h, 2)
    width, height = max(1, round(w * scale)), max(1, round(h * scale))
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    render(cairo.Context(surface), 0, 0, width, height)
    surface.write_to_png(str(path)); surface.finish()


def pdf_report(section, charts, path, cancelled=lambda: False):
    """Paginated Unicode text and vector charts, drawn locally with Cairo/Pango/Rsvg."""
    import cairo
    import gi
    gi.require_version('Pango', '1.0')
    gi.require_version('PangoCairo', '1.0')
    from gi.repository import Pango, PangoCairo
    surface = cairo.PDFSurface(str(path), 595, 842)
    cr = cairo.Context(surface)
    y, page = 48.0, 1
    def new_page():
        nonlocal y, page
        footer()
        cr.show_page(); page += 1; y = 48.0
    def footer():
        cr.set_source_rgb(.42, .39, .50)
        cr.select_font_face('Sans'); cr.set_font_size(9)
        cr.move_to(48, 815); cr.show_text('Gemini Video  /  Clips')
        cr.move_to(525, 815); cr.show_text(str(page))
    def layout_for(value, size, width, bold=False):
        layout = PangoCairo.create_layout(cr)
        layout.set_width(int(width * Pango.SCALE))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_font_description(Pango.FontDescription('Sans %s%s' % ('Bold ' if bold else '', size)))
        layout.set_text(value, -1)
        return layout
    def paragraph(value, size=11, bold=False):
        nonlocal y
        if not value: return
        layout = layout_for(value, size, 499, bold)
        it = layout.get_iter()
        while True:
            if cancelled(): raise ValueError('Cancelled')
            line = it.get_line_readonly()
            _, logical = it.get_line_extents()
            height = max(size * 1.3, logical.height / Pango.SCALE)
            if y + height > 790: new_page()
            cr.set_source_rgb(.14, .12, .20)
            cr.move_to(48, y + height * .78)
            PangoCairo.show_layout_line(cr, line)
            y += height
            if not it.next_line(): break
        y += 8
    try:
        paragraph('Informe de clips', 23, True)
        if section.get('partial'): paragraph('Resultado parcial. La evidencia puede estar incompleta.', 11, True)
        report, extra = report_texts(section)
        def plain(line):
            return re.sub(r'\*\*([^*]+)\*\*|\x60([^\x60]+)\x60', lambda m: m.group(1) or m.group(2), line)
        def table_cells(line):
            return [plain(c.strip()) for c in re.split(r'(?<!\\)\|', line.strip().strip('|'))]
        def prose(markdown):
            nonlocal y
            lines, i = markdown.splitlines(), 0
            while i < len(lines):
                line = lines[i]
                separator = lines[i+1] if i+1 < len(lines) else ''
                if '|' in line and re.fullmatch(r'\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*', separator):
                    rows = [table_cells(line)]; i += 2
                    while i < len(lines) and '|' in lines[i] and lines[i].strip():
                        rows.append(table_cells(lines[i])); i += 1
                    columns = len(rows[0])
                    for n, row in enumerate(rows):
                        if cancelled(): raise ValueError('Cancelled')
                        if not 1 <= columns <= 6 or len(row) != columns:
                            paragraph(' · '.join(row)); continue
                        width = 499 / columns
                        layouts = [layout_for(c, 10, width-14, n == 0) for c in row]
                        height = max(l.get_size()[1] / Pango.SCALE for l in layouts) + 12
                        if height > 650:
                            paragraph(' · '.join(row)); continue
                        if y + height > 790: new_page()
                        for col, layout in enumerate(layouts):
                            x = 48 + col * width
                            cr.set_source_rgb(*((.88,.85,.96) if n == 0 else (.96,.95,.98) if n % 2 else (1,1,1)))
                            cr.rectangle(x, y, width, height); cr.fill_preserve()
                            cr.set_source_rgb(.75,.72,.82); cr.set_line_width(.5); cr.stroke()
                            cr.set_source_rgb(.14,.12,.20); cr.move_to(x+7, y+5)
                            PangoCairo.show_layout(cr, layout)
                        y += height
                    y += 12
                    continue
                heading = re.match(r'^\s*(#{1,6})\s+(.+)', line)
                if heading: paragraph(plain(heading.group(2)), 17 if len(heading.group(1)) < 3 else 13, True)
                elif line.strip(): paragraph(plain(line))
                i += 1
        if report: prose(report)
        else: paragraph('Sin lectura narrativa disponible.')
        if extra:
            paragraph('Respuesta al foco', 16, True); prose(extra)
        for note in (section.get('advanced_clip') or {}).get('limitations') or []:
            paragraph('Límite · ' + clean_markdown(note))
        for chart in charts:
            if cancelled(): raise ValueError('Cancelled')
            render, w, h = _graphics(chart['svg'])
            scale = min(499 / w, 540 / h)
            if y + h * scale + 55 > 790: new_page()
            paragraph(chart['note'].split(' · ', 1)[0] or 'Visualización', 16, True)
            render(cr, 48, y, w * scale, h * scale)
            y += h * scale + 12
            paragraph(chart['note'] + ' · Referencia técnica ' + chart['id'], 9)
        if not charts: paragraph('No se seleccionaron visualizaciones para este PDF.', 9)
        footer()
    finally:
        surface.finish()


def validate_charts(charts, available, *, snapshots=False):
    if not isinstance(charts, list) or len(charts) > (MAX_CHARTS if snapshots else 19): raise ValueError('Invalid charts')
    seen = set()
    for c in charts:
        if not isinstance(c, dict) or set(c) != {'id', 'svg', 'note'}: raise ValueError('Invalid chart')
        if not isinstance(c['note'], str) or len(c['note']) > 500 or any(ord(x) < 32 for x in c['note']):
            raise ValueError('Invalid chart note')
        if not isinstance(c['id'], str) or c['id'] not in available: raise ValueError('Unavailable chart')
        identity = (c['id'], c['note']) if snapshots else c['id']
        if identity in seen: raise ValueError('Duplicate chart')
        safe_svg(c['svg']); seen.add(identity)
    return charts


def validate_view_state(value, advanced):
    """Bound presentation settings separately from the unchanged tactical contract."""
    if value is None: return None
    fields = {'key','filter','selected','cursor','follow','loop','interpolation','cameraConfirmed','densityMode','page','categoryPage'}
    if not isinstance(value, dict) or not fields <= set(value) or set(value) - fields - {'mode', 'speed', 'trails', 'originals', 'tracking'}: raise ValueError('Invalid view state')
    from .clip_contract import COLLECTIONS, VISUALIZATIONS
    if value['key'] not in (*VISUALIZATIONS, 'V19') or value['densityMode'] not in ('','sequence','density'):
        raise ValueError('Invalid view')
    if value.get('mode', '') not in ('', 'approximate', 'discrete', 'static', 'animated') or value.get('speed', 1) not in (.5, 1, 1.5, 2):
        raise ValueError('Invalid playback settings')
    if any(type(value[k]) is not bool for k in ('follow','loop','interpolation','cameraConfirmed')) or any(type(value[k]) is not bool for k in ('trails','originals','tracking') if k in value):
        raise ValueError('Invalid view options')
    if value.get('tracking') and not any(s.get('ball') or s.get('players') for s in (advanced.get('tracking_samples') or [])): raise ValueError('No tracking samples')
    if any(type(value[k]) is not int or not 0 <= value[k] <= 10000 for k in ('page','categoryPage')):
        raise ValueError('Invalid view page')
    def seconds(n): return type(n) in (int,float) and math.isfinite(n) and 0 <= n <= 86400
    f = value['filter']
    if not isinstance(f, dict) or set(f) != {'team','player','from','to'}:
        raise ValueError('Invalid view filter')
    if (f['team'] not in {'',*(r['id'] for r in advanced.get('teams') or [])} or
        f['player'] not in {'',*(r['id'] for r in advanced.get('players') or [])} or
        not seconds(f['from']) or not seconds(f['to']) or f['from'] > f['to'] or not seconds(value['cursor'])):
        raise ValueError('Invalid view range')
    selected = value['selected']
    if not isinstance(selected, str) or len(selected) > 160: raise ValueError('Invalid selection')
    if selected:
        parts = selected.split('@')
        ids = {r['id'] for group in COLLECTIONS for r in advanced.get(group) or []}
        if (len(parts) != 3 or parts[0] not in ids or parts[2] and parts[2] not in ids or
            not re.fullmatch(r'(?:[0-9.eE+\-]+|undefined|null)', parts[1])):
            raise ValueError('Invalid selection')
    return value


class ClipExport:
    """One cancellable export at a time. Publish one exclusive output after all work succeeds."""
    def __init__(self):
        self.lock = threading.RLock()
        self.cancel_event = threading.Event()
        self.busy = False
        self.status = ''
        self.progress = 0

    def state(self):
        with self.lock:
            return dict(busy=self.busy, status=self.status, progress=self.progress)

    def cancel(self):
        with self.lock:
            if not self.busy: return False
            self.cancel_event.set()
            self.status = 'Cancelando exportación…'
            return True

    def start(self, output, document, choices, charts, pdf_charts, source, credential=None, view_state=None):
        output = Path(output)
        if not choices or len(set(choices)) != len(choices) or not set(choices) <= FORMATS:
            raise ValueError('Invalid export selection')
        if not output.is_absolute() or not output.parent.is_dir() or os.path.lexists(output):
            raise ValueError('Invalid destination')
        with self.lock:
            if self.busy: return False
            self.busy = True; self.progress = 0; self.status = 'Preparando exportación…'; self.cancel_event.clear()
            fd = None
            try:
                fd = os.dup(source['fd']) if source else None
                threading.Thread(target=self._run, args=(output, document, choices, charts, pdf_charts,
                    source, fd, credential, view_state), daemon=True).start()
            except Exception:
                if fd is not None: os.close(fd)
                self.busy = False
                raise
            return True

    def _run(self, output, document, choices, charts, pdf_charts, source, fd, credential, view_state):
        def cancelled(): return self.cancel_event.is_set()
        def check():
            if cancelled(): raise ValueError('Cancelled')
        def check_source():
            return fd is not None and same_source(source_digest(fd, cancelled=cancelled), source['identity'])
        try:
            section = document['current']['report']['sections'][0]
            count = len(choices)
            batch = bool({'charts_png', 'charts_svg'} & set(choices))
            if batch: count = max(2, count)
            if count > 1: count = 2
            # Reserve space for staged files and, when needed, the ZIP itself.
            required = 64 * 1024**2 + (source['identity']['size'] if 'original' in choices else 0)
            if count > 1: required *= 2
            if shutil.disk_usage(output.parent).free < required: raise OSError('Insufficient space')
            if source and not check_source(): raise ValueError('Source changed')
            with tempfile.TemporaryDirectory(prefix='.gemini-clips-', dir=output.parent) as tmp:
                folder = Path(tmp); files = []
                def add(name):
                    p = folder / name; files.append(p); return p
                def write(path, data):
                    if credential and credential.redact(data.decode('utf-8')) != data.decode('utf-8'):
                        raise ValueError('Credential in export')
                    path.write_bytes(data)
                report, extra = report_texts(section)
                if credential and any(credential.redact(c['svg'] + c['note']) != c['svg'] + c['note']
                                      for c in charts + pdf_charts):
                    raise ValueError('Credential in chart')
                if 'report' in choices: write(add('informe.md'), (report + '\n').encode())
                if 'extra' in choices: write(add('respuesta.md'), (extra + '\n').encode())
                if 'json' in choices: write(add('tecnico.json'), encode_archive(document, credential))
                if 'svg' in choices: write(add('grafico.svg'), safe_svg(charts[0]['svg'])[0])
                if batch:
                    import json
                    from .clip_contract import visualization_availability
                    manifest = {'format': 'clips-visualizaciones', 'version': 1,
                                'note': 'Vistas representativas. Los tramos interpolados son aproximaciones visuales. El documento nativo conserva los datos completos.',
                                'view_state': view_state,
                                'snapshots': []}
                    flags = visualization_availability(
                        section['advanced_clip'], section.get('duration_s')) if section.get('advanced_clip') else {}
                    manifest['unavailable'] = {k: ('Escala desconocida' if k == 'V04' and
                        (section.get('advanced_clip', {}).get('coordinate_system') or {}).get('scale') == 'unknown'
                        else 'Evidencia insuficiente') for k, v in flags.items() if not v}
                    if flags.get('V03') and section['advanced_clip'].get('passes'):
                        manifest['unavailable'].pop('V08', None)
                    for i, chart in enumerate(pdf_charts, 1):
                        check()
                        stem = 'vista-%s-%02d' % (chart['id'], i)
                        entry = {'id': chart['id'], 'note': chart['note'], 'files': []}
                        if 'charts_svg' in choices:
                            name = stem + '.svg'; write(add(name), safe_svg(chart['svg'])[0]); entry['files'].append(name)
                        if 'charts_png' in choices:
                            name = stem + '.png'; png_chart(chart['svg'], add(name)); entry['files'].append(name)
                        manifest['snapshots'].append(entry)
                    write(add('vistas.json'), (json.dumps(manifest, ensure_ascii=False, indent=2)+'\n').encode())
                if 'png' in choices:
                    if credential and credential.redact(charts[0]['svg']) != charts[0]['svg']: raise ValueError('Credential in chart')
                    png_chart(charts[0]['svg'], add('grafico.png'))
                if 'pdf' in choices:
                    if credential and any(credential.redact(c['svg'] + c['note']) != c['svg'] + c['note'] for c in pdf_charts):
                        raise ValueError('Credential in chart')
                    notes = ' '.join((section.get('advanced_clip') or {}).get('limitations') or [])
                    if credential and credential.redact(report + extra + notes) != report + extra + notes: raise ValueError('Credential in report')
                    pdf_report(section, pdf_charts, add('informe.pdf'), cancelled)
                if 'original' in choices:
                    suffix = source['suffix']
                    target = add('original' + suffix)
                    with target.open('wb') as out:
                        offset = 0
                        while offset < source['identity']['size']:
                            check(); data = os.pread(fd, min(1024**2, source['identity']['size']-offset), offset)
                            if not data: raise ValueError('Source changed')
                            out.write(data); offset += len(data)
                    with target.open('rb') as copied:
                        if not same_source(source_digest(copied.fileno(), cancelled=cancelled), source['identity']):
                            raise ValueError('Source changed')
                check()
                if source and not check_source(): raise ValueError('Source changed')
                if not files: raise ValueError('No files selected')
                if len(files) > 1:
                    final = folder / 'bundle.zip'
                    with zipfile.ZipFile(final, 'w', compression=zipfile.ZIP_DEFLATED, allowZip64=True) as z:
                        for p in files:
                            check()
                            with p.open('rb') as src, z.open(p.name, 'w', force_zip64=True) as dst:
                                while block := src.read(1024**2):
                                    check(); dst.write(block)
                else: final = files[0]
                check()
                os.chmod(final, 0o600)
                with final.open('rb') as stream: os.fsync(stream.fileno())
                with self.lock:
                    check(); os.link(final, output, follow_symlinks=False)
                    self.status = 'Exportación guardada.'; self.progress = 1
        except Exception:
            with self.lock:
                self.status = ('Exportación cancelada.' if cancelled() else
                    'No se pudo exportar. Revisa el vídeo, el espacio y el destino. El archivo existente se conserva.')
        finally:
            if fd is not None: os.close(fd)
            with self.lock:
                self.busy = False
