"""Locally rendered, text-only player card; no remote assets or model images."""
from html import escape
import os
from pathlib import Path
import textwrap
from .report import validate_report, ReportError


def player_card(report, identity):
    report = validate_report(report)
    if len(report['sections']) != 1 or report['sections'][0]['kind'] != 'jugador':
        raise ReportError('Invalid player report')
    if not isinstance(identity, dict) or set(identity) != {'name', 'team', 'jersey', 'position'}:
        raise ReportError('Invalid identity')
    if any(not isinstance(v, str) or len(v) > 120 or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in v) for v in identity.values()) or not identity['name'].strip():
        raise ReportError('Invalid identity')
    section = report['sections'][0]
    lines = [('PERFIL DE JUEGO', 30), (identity['name'], 52),
             (' · '.join(v for v in (identity['team'], ('#' + identity['jersey']) if identity['jersey'] else '', identity['position']) if v), 22),
             ('EVIDENCIA OBSERVADA', 25)]
    for attr in section.get('attributes', []):
        refs = attr.get('evidence_ids', [])
        if refs:
            lines.append((attr['name'] + ': ' + attr['justification'] + ' [' + ', '.join(refs) + ']', 21))
    if len(lines) == 4:
        lines.append(('Sin atributos vinculados a eventos en este informe.', 21))
    lines.append(('Muestra limitada · posible sesgo de selección. La ausencia de acciones negativas no demuestra capacidad.', 18))
    # XML 1.0 excludes these noncharacters even though Report text permits them.
    lines = [(''.join(c if ord(c) not in (0xFFFE, 0xFFFF) else '\ufffd' for c in value), size) for value, size in lines]
    texts = []; y = 85
    for value, size in lines:
        for line in textwrap.wrap(value, width=48 if size < 30 else 24, break_long_words=True, break_on_hyphens=False) or ['']:
            texts.append(f'<text x="52" y="{y}" font-size="{size}" fill="#f4f3ec">{escape(line, quote=True)}</text>')
            y += size + 12
        y += 14
    height = max(480, y + 35)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="720" height="{height}" viewBox="0 0 720 {height}">'
            '<rect width="100%" height="100%" rx="24" fill="#132d2b"/><path d="M0 20 H720" stroke="#b6f46b" stroke-width="8"/>'
            '<g font-family="sans-serif">' + ''.join(texts) + '</g></svg>')


def save_card(path, report, identity, credential=None):
    path = Path(path)
    if not path.is_absolute() or path.suffix.lower() != '.svg': raise ValueError('Invalid destination')
    svg = player_card(report, identity)
    if credential and credential.redact(svg) != svg: raise ValueError('Credential in card')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream: stream.write(svg)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
