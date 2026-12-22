"""Bounded, versioned local result files. Paths are supplied by native dialogs only."""
import json
import os
import stat
import tempfile
from pathlib import Path
from datetime import datetime

from .report import ReportError, validate_report, _bounded
from .options import Options, effective_options

MAX_BYTES = 12_000_000


def validate_source_identity(value, bases=('captured', 'user_confirmed')):
    if (not isinstance(value, dict) or set(value) != {'algorithm', 'sha256', 'size', 'basis'}
            or value['algorithm'] != 'sha256' or value['basis'] not in bases
            or type(value['size']) is not int or not 0 < value['size'] <= 2**63 - 1
            or not isinstance(value['sha256'], str) or len(value['sha256']) != 64
            or any(c not in '0123456789abcdef' for c in value['sha256'])):
        raise ReportError('Invalid source identity')
    return value


def same_source(a, b):
    return bool(a and b and a['size'] == b['size'] and a['sha256'] == b['sha256'])


def validate_options(o):
    if not isinstance(o, dict) or 'model' not in o: raise ReportError('Invalid options')
    try:
        opts = Options(model=o['model'], mode=o.get('media_processing'), thinking=o.get('thinking_level'), resolution=o.get('media_resolution', '').removeprefix('MEDIA_RESOLUTION_') or None, fps=o.get('video_metadata', {}).get('fps'), max_output_tokens=o.get('max_output_tokens'), discovered=True)
        if effective_options(opts, 'video') != o: raise ValueError()
    except (ValueError, TypeError, AttributeError): raise ReportError('Invalid options') from None


def validate_archive(value):
    _bounded(value)
    if not isinstance(value, dict) or not ({'format', 'version', 'report', 'provenance'} <= set(value) <= {'format', 'version', 'report', 'provenance', 'focus'}) or value['format'] != 'gemini-video-result' or type(value['version']) is not int or value['version'] != 1:
        raise ReportError('Invalid result envelope')
    if 'focus' in value and (not isinstance(value['focus'], str) or len(value['focus']) > 20000 or any((ord(c) < 32 and c not in '\n\r\t') or 0xD800 <= ord(c) <= 0xDFFF for c in value['focus'])): raise ReportError('Invalid focus')
    report = validate_report(value['report'])
    if len(report['sections']) != 1:
        raise ReportError('One result per file')
    p = value['provenance']
    if not isinstance(p, dict) or not ({'created_at', 'source_basename', 'source_mtime', 'half', 'identity', 'metadata'} <= set(p) <= {'created_at', 'source_basename', 'source_mtime', 'half', 'identity', 'metadata', 'focus', 'source_identity'}):
        raise ReportError('Invalid provenance')
    def text(v, limit=500):
        if not isinstance(v, str) or not v.strip() or len(v) > limit or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in v):
            raise ReportError('Invalid provenance text')
    if 'focus' in p and (not isinstance(p['focus'], str) or len(p['focus']) > 20000 or any((ord(c) < 32 and c not in '\n\r\t') or 0xD800 <= ord(c) <= 0xDFFF for c in p['focus'])): raise ReportError('Invalid focus')
    text(p['created_at'])
    try:
        if datetime.fromisoformat(p['created_at']).utcoffset() is None: raise ValueError()
    except ValueError:
        raise ReportError('Invalid timestamp') from None
    if p['source_mtime'] is not None:
        text(p['source_mtime'])
        try:
            if datetime.fromisoformat(p['source_mtime']).utcoffset() is None: raise ValueError()
        except ValueError: raise ReportError('Invalid source timestamp') from None
    text(p['source_basename'])
    if p['source_basename'] in ('.', '..') or '/' in p['source_basename'] or '\\' in p['source_basename']:
        raise ReportError('Invalid source basename')
    kind = report['sections'][0]['kind']
    if 'source_identity' in p:
        if kind != 'clip': raise ReportError('Invalid source association')
        validate_source_identity(p['source_identity'], ('captured',))
    if p['half'] not in (('first', 'second') if kind == 'partidos' else (None,)):
        raise ReportError('Invalid half')
    identity = p['identity']
    if kind == 'jugador':
        if not isinstance(identity, dict) or set(identity) != {'name', 'team', 'jersey', 'position'}: raise ReportError('Invalid identity')
        for k, v in identity.items():
            if v or k == 'name': text(v, 120)
            elif not isinstance(v, str): raise ReportError('Invalid identity')
    elif identity is not None: raise ReportError('Invalid identity')
    m = p['metadata']
    if not isinstance(m, dict) or set(m) != {'schema_version', 'project', 'input_type', 'options', 'finish_reason', 'partial', 'usage', 'cost_estimate', 'seconds', 'cleanup_failed'} or type(m['schema_version']) is not int or m['schema_version'] != 1 or m['input_type'] != 'video':
        raise ReportError('Invalid metadata')
    if m['project'] is not None: text(m['project'])
    o = m['options']
    validate_options(o)
    from .worker import FINISH_REASONS
    if m['finish_reason'] not in FINISH_REASONS | {'UNKNOWN'} or type(m['partial']) is not bool or type(m['cleanup_failed']) is not bool: raise ReportError('Invalid result state')
    if not isinstance(m['usage'], dict) or not isinstance(m['cost_estimate'], dict) or not isinstance(m['seconds'], dict): raise ReportError('Invalid metrics')
    # Strictly limit imported metadata to the same shape emitted by the exporter.
    from .metrics import FIELDS, DETAILS
    if set(m['usage']) != set(FIELDS + DETAILS + ('service_tier',)): raise ReportError('Invalid usage')
    for key in FIELDS:
        n = m['usage'][key]
        if n is not None and (type(n) is not int or not 0 <= n <= 10**15): raise ReportError('Invalid usage')
    for key in DETAILS:
        items = m['usage'][key]
        if items is not None:
            if not isinstance(items, list) or len(items) > 100: raise ReportError('Invalid usage')
            for item in items:
                if not isinstance(item, dict) or set(item) != {'modality', 'token_count'} or item['modality'] not in ('MODALITY_UNSPECIFIED', 'TEXT', 'IMAGE', 'VIDEO', 'AUDIO', 'DOCUMENT', 'OTHER') or (item['token_count'] is not None and (type(item['token_count']) is not int or not 0 <= item['token_count'] <= 10**15)): raise ReportError('Invalid usage')
    if m['usage']['service_tier'] not in (None, 'standard', 'flex', 'priority', 'unspecified'): raise ReportError('Invalid tier')
    # Recompute estimates from reported counts and known tariff, never trust imported claims.
    from .metrics import estimate_cost, TARIFF
    estimate = m['cost_estimate']
    if set(estimate) != {'status', 'components_usd', 'estimated_usd', 'reasons', 'tariff'} or estimate['status'] not in ('complete', 'partial', 'unavailable') or not isinstance(estimate['components_usd'], dict) or not isinstance(estimate['reasons'], list) or len(estimate['reasons']) > 30: raise ReportError('Invalid estimate')
    from decimal import Decimal, InvalidOperation
    def amount(v):
        if not isinstance(v, str) or len(v) > 80: raise ReportError('Invalid estimate')
        try: n = Decimal(v)
        except InvalidOperation: raise ReportError('Invalid estimate') from None
        if not n.is_finite() or n < 0 or n > Decimal('1e30'): raise ReportError('Invalid estimate')
    for key, component in estimate['components_usd'].items():
        text(key, 100); amount(component)
    if estimate['estimated_usd'] is not None: amount(estimate['estimated_usd'])
    for reason in estimate['reasons']: text(reason, 1000)
    tariff = estimate['tariff']
    if tariff is not None:
        if not isinstance(tariff, dict) or set(tariff) != {'model', 'tier', 'snapshot_date', 'source', 'usage_contract', 'currency', 'per_million'}: raise ReportError('Invalid tariff')
        for key in ('model', 'tier', 'snapshot_date', 'source', 'usage_contract', 'currency'): text(tariff[key], 1000)
        if not isinstance(tariff['per_million'], dict) or set(tariff['per_million']) != {'input', 'output_including_thinking', 'cache_read'}: raise ReportError('Invalid tariff')
        for rate in tariff['per_million'].values(): amount(rate)
    if tariff in (None, TARIFF) and estimate != estimate_cost(m['usage'], o['model'], o.get('media_processing')).as_dict(): raise ReportError('Invalid estimate')
    import math
    if set(m['seconds']) != {'generation', 'total', 'upload', 'processing'} or any(type(n) not in (int, float) or not math.isfinite(n) or not 0 <= n <= 10**9 for n in m['seconds'].values()): raise ReportError('Invalid timings')
    if m['partial'] != (m['finish_reason'] == 'MAX_TOKENS') or (m['finish_reason'] != 'STOP' and not report['sections'][0]['partial']): raise ReportError('Inconsistent partial state')
    return json.loads(json.dumps(value, ensure_ascii=True, allow_nan=False))


def validate_document(doc):
    _bounded(doc)
    if not isinstance(doc, dict) or set(doc) != {'format', 'version', 'current', 'attempts'} or doc['format'] != 'gemini-video-document' or type(doc['version']) is not int or doc['version'] != 1: raise ReportError('Invalid document')
    current = doc['current']
    if not isinstance(current, dict) or not ({'origin', 'report', 'result'} <= set(current) <= {'origin', 'report', 'result', 'source_identity'}) or current['origin'] not in ('generated', 'imported', 'example'): raise ReportError('Invalid current report')
    report = validate_report(current['report'])
    if len(report['sections']) != 1: raise ReportError('Invalid current report')
    kind = report['sections'][0]['kind']
    if 'source_identity' in current:
        if kind != 'clip': raise ReportError('Invalid source association')
        validate_source_identity(current['source_identity'], ('user_confirmed',))
    if current['origin'] == 'generated':
        result = validate_archive(current['result'])
        if result['report'] != report: raise ReportError('Mismatched current report')
        if 'source_identity' in current and 'source_identity' in result['provenance']:
            raise ReportError('Conflicting source association')
    elif current['result'] is not None: raise ReportError('Invented provenance')
    attempts = doc['attempts']
    if not isinstance(attempts, list) or len(attempts) > 100: raise ReportError('Invalid attempts')
    for attempt in attempts:
        if not isinstance(attempt, dict) or not ({'result', 'error', 'request'} <= set(attempt) <= {'result', 'error', 'request', 'focus'}): raise ReportError('Invalid attempt')
        if 'focus' in attempt and (not isinstance(attempt['focus'], str) or len(attempt['focus']) > 20000 or any((ord(c) < 32 and c not in '\n\r\t') or 0xD800 <= ord(c) <= 0xDFFF for c in attempt['focus'])): raise ReportError('Invalid focus')
        if attempt['result'] is not None:
            a = validate_archive(attempt['result'])
            if 'focus' in attempt and 'focus' in a and attempt['focus'] != a['focus']: raise ReportError('Mismatched focus')
            if a['report']['sections'][0]['kind'] != kind or attempt['request'] is not None: raise ReportError('Invalid attempt association')
        elif attempt['error'] is None or not isinstance(attempt['request'], dict): raise ReportError('Invalid failed attempt')
        if attempt['error'] is not None and (not isinstance(attempt['error'], str) or not attempt['error'] or len(attempt['error']) > 2000 or any((ord(c) < 32 and c not in '\n\r\t') or 0xD800 <= ord(c) <= 0xDFFF for c in attempt['error'])): raise ReportError('Invalid error')
        if attempt['request'] is not None:
            r = attempt['request']
            if not ({'project', 'model', 'source_basename', 'created_at', 'half', 'identity', 'options'} <= set(r) <= {'project', 'model', 'source_basename', 'created_at', 'half', 'identity', 'options', 'focus'}): raise ReportError('Invalid request')
            # Bound and sanitize display-only request fields; no paths or hidden data.
            if any(not isinstance(r[k], str) or len(r[k]) > 500 or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in r[k]) for k in ('project', 'model', 'source_basename', 'created_at')) or '/' in r['source_basename'] or '\\' in r['source_basename']: raise ReportError('Invalid request')
            if r['half'] not in (('first', 'second') if kind == 'partidos' else (None,)): raise ReportError('Invalid half')
            if kind == 'jugador':
                if not isinstance(r['identity'], dict) or set(r['identity']) != {'name','team','jersey','position'} or any(not isinstance(v,str) or len(v)>120 or any(ord(c)<32 or 0xD800 <= ord(c) <= 0xDFFF for c in v) for v in r['identity'].values()): raise ReportError('Invalid identity')
            elif r['identity'] is not None: raise ReportError('Invalid identity')
            if 'focus' in r and (not isinstance(r['focus'], str) or len(r['focus']) > 20000 or any((ord(c) < 32 and c not in '\n\r\t') or 0xD800 <= ord(c) <= 0xDFFF for c in r['focus'])): raise ReportError('Invalid focus')
            validate_options(r['options'])
            if r['options']['model'] != r['model']: raise ReportError('Invalid settings')
    return json.loads(json.dumps(doc, ensure_ascii=True, allow_nan=False))


def validate_file(value):
    if isinstance(value, dict) and value.get('format') == 'gemini-video-document': return validate_document(value)
    return validate_archive(value)


def encode_archive(value, credential=None):
    value = validate_file(value)
    plain = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if credential and credential.redact(plain) != plain: raise ReportError('Credential in result')
    data = (json.dumps(value, ensure_ascii=True, indent=2, allow_nan=False) + '\n').encode('utf-8')
    if len(data) > MAX_BYTES: raise ReportError('Result too large')
    return data


def decode_archive(data):
    if not isinstance(data, bytes) or len(data) > MAX_BYTES: raise ReportError('Invalid size')
    def pairs(items):
        result = {}
        for k, v in items:
            if k in result: raise ReportError('Duplicate key')
            result[k] = v
        return result
    try:
        return validate_file(json.loads(data.decode('utf-8'), object_pairs_hook=pairs, parse_constant=lambda _: (_ for _ in ()).throw(ReportError('Invalid number'))))
    except (UnicodeError, ValueError, RecursionError, TypeError) as e:
        raise ReportError('Invalid result file') from e


def save_archive(path, value, credential=None):
    path = Path(path)
    if not path.is_absolute() or path.suffix.lower() != '.json': raise ReportError('Invalid destination')
    data = encode_archive(value, credential)
    temp = None
    try:
        fd, name = tempfile.mkstemp(prefix='.gemini-result-', dir=path.parent)
        temp = Path(name)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.link(temp, path)
    finally:
        if temp is not None: temp.unlink(missing_ok=True)


def open_archive(path):
    path = Path(path)
    if not path.is_absolute(): raise ReportError('Invalid selection')
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0) | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode): raise ReportError('Not a regular file')
        return decode_archive(stream.read(MAX_BYTES + 1))
