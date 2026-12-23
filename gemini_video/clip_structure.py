"""Bounded recovery of complete Clips JSON at the consumption boundary."""
import json
import re
from collections import Counter, defaultdict, deque

from .clip_contract import (CONTRACT, VERSION, COLLECTIONS, SPECS, _fields,
                            _clip_checker, validate_clip)
from .report import ReportError, _bounded, _id, _obj, _list, _text

CODES = ('jersey_decimal', 'invalid_optional', 'invalid_record', 'missing_reference',
         'invalid_markdown', 'invalid_suggestions', 'invalid_limitations', 'dangling_optional_reference',
         'invalid_collection')


def decode_clip(text):
    from .report import MAX_TEXT
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        raise ReportError('Invalid input size')
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result: raise ReportError('Duplicate JSON key')
            result[key] = value
        return result
    try:
        data = json.loads(text, object_pairs_hook=pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(ReportError('Invalid number')))
        _bounded(data)
        return data
    except (ValueError, RecursionError, OverflowError):
        raise ReportError('Invalid JSON') from None


def recover_complete_clip(data, duration_s=None):
    """Return strict data and sanitized counts. Never mutate the source."""
    _bounded(data)
    _obj(data, ('contract', 'version', 'metadata', 'coordinate_system'),
         COLLECTIONS + ('suggested_visualizations', 'report_markdown', 'custom_answer_markdown', 'limitations'))
    header = {k: data[k] for k in ('contract', 'version', 'metadata', 'coordinate_system')}
    validate_clip(header, duration_s)
    out = dict(header)
    counts = Counter()
    indexes = {k: {} for k in COLLECTIONS}
    all_ids = set()
    for group in COLLECTIONS:
        if data.get(group) is None:
            if group in data: out[group] = None
            continue
        try:
            records = _list(data[group])
        except ReportError:
            # Unreadable/oversized block is unknown, not an observed empty list.
            counts['invalid_collection'] += 1
            out[group] = None
            continue
        out[group] = []
        for record in records:
            # Ambiguous identifiers must never be repaired.
            if not isinstance(record, dict) or 'id' not in record:
                counts['invalid_record'] += 1
                continue
            try: ident = _id(record['id'])
            except ReportError:
                counts['invalid_record'] += 1
                continue
            if ident in all_ids: raise ReportError('Duplicate tactical ID')
            all_ids.add(ident)
            indexes[group][ident] = record
    coord = header['coordinate_system']
    limit = min(v for v in (duration_s, header['metadata'].get('duration_s'), 86400) if v is not None)
    # Validate reference syntax here and resolve membership after record validation.
    class ReferenceSyntax:
        def __contains__(self, value): return True
    check = _clip_checker(coord, limit, {g: ReferenceSyntax() for g in COLLECTIONS})
    refs = {}
    optional_refs = {}
    for group in COLLECTIONS:
        req, opt = map(_fields, SPECS[group])
        for ident, record in indexes[group].items():
            # Unknown additions cannot invalidate otherwise usable fields.
            extra = set(record) - set(req) - set(opt)
            if extra:
                counts['invalid_optional'] += len(extra)
                record = {k: v for k, v in record.items() if k not in extra}
            try: _obj(record, req, opt)
            except ReportError:
                counts['invalid_record'] += 1
                continue
            clean = dict(record)
            required_refs, optional = [], {}
            invalid = False
            for field, value in record.items():
                kind = (req | opt)[field]
                if value is None and field in opt: continue
                if kind == 'jersey' and isinstance(value, str) and re.fullmatch(r'[0-9]{1,3}', value):
                    value = int(value)
                    clean[field] = value
                    counts['jersey_decimal'] += 1
                try: check(value, kind)
                except (ReportError, TypeError, ValueError, OverflowError):
                    if field in opt:
                        clean.pop(field, None)
                        counts['invalid_optional'] += 1
                        continue
                    invalid = True
                    break
                found = []
                if kind.startswith('@') and value is not None: found.append((kind[1:], value))
                elif kind.startswith('[]@'): found.extend((kind[3:], x) for x in value)
                elif kind == 'nullable_team' and value is not None: found.append(('teams', value))
                elif kind in ('positions', 'sample_positions'): found.extend(('players', x['player_id']) for x in value)
                elif kind == 'groups': found.extend(('players', p) for g in value for p in g['player_ids'])
                if found:
                    if field in opt: optional[field] = found
                    else: required_refs.extend(found)
            if invalid:
                counts['invalid_record'] += 1
                continue
            start = clean.get('start_s', clean.get('time_s'))
            end = clean.get('end_s')
            if end is not None and (start is None or end < start or ('start_s' in clean and end == start)):
                if 'end_s' in opt:
                    clean.pop('end_s', None)
                    counts['invalid_optional'] += 1
                else:
                    counts['invalid_record'] += 1
                    continue
            if group == 'movements' and clean.get('waypoints'):
                times = [clean['start_s']] + [p['time_s'] for p in clean['waypoints']] + [clean['end_s']]
                if any(a >= b for a, b in zip(times, times[1:])):
                    clean.pop('waypoints')
                    counts['invalid_optional'] += 1
            if group == 'visibility_gaps':
                if clean['subject'] == 'player' and not clean.get('player_id'):
                    counts['invalid_record'] += 1
                    continue
                if clean['subject'] != 'player' and clean.get('player_id'):
                    clean.pop('player_id')
                    optional.pop('player_id', None)
                    counts['invalid_optional'] += 1
            if (group == 'causal_relations' and clean['from_event_id'] == clean['to_event_id']
                or group in ('decisions', 'causal_relations') and clean['basis'] not in ('interpreted', 'hypothetical')):
                counts['invalid_record'] += 1
                continue
            out[group].append(clean)
            refs[(group, ident)] = required_refs
            optional_refs[(group, ident)] = optional
    live = {(g, r['id']) for g in COLLECTIONS for r in out.get(g) or []}
    reverse = defaultdict(list)
    pending = deque()
    for key in live:
        for ref in refs[key]:
            reverse[ref].append(key)
            if ref not in live: pending.append(key)
    def prune():
        while pending:
            key = pending.popleft()
            if key not in live: continue
            live.remove(key)
            counts['missing_reference'] += 1
            pending.extend(reverse[key])
    prune()
    # Check cross-record constraints against the surviving graph.
    by_id = {r['id']: r for g in COLLECTIONS for r in out.get(g) or []}
    intervals = sorted((r['start_s'], r['end_s'], r['id']) for r in out.get('possession_intervals') or [])
    sample_times = Counter(r['time_s'] for r in out.get('tracking_samples') or [])
    # Neither member of an overlap can establish exclusive possession.
    overlap = set()
    furthest = None
    for a, b, ident in intervals:
        if furthest and a < furthest[0]:
            overlap.update((ident, furthest[1]))
        if furthest is None or b > furthest[0]: furthest = (b, ident)
    for group in COLLECTIONS:
        for record in out.get(group) or []:
            key = (group, record['id'])
            if key not in live: continue
            invalid = False
            if group == 'possession_intervals':
                invalid = record['id'] in overlap
                player = record.get('player_id')
                if player and (('players', player) not in live or not record['team_id']
                    or by_id[player].get('team_id') != record['team_id']):
                    record.pop('player_id')
                    optional_refs[(group, record['id'])].pop('player_id', None)
                    counts['invalid_optional'] += 1
            if group in ('passes', 'shots'):
                team = record.get('team_id')
                if team and ('teams', team) not in live: team = None
                event_team = by_id[record['event_id']].get('team_id')
                if event_team and ('teams', event_team) not in live: event_team = None
                if team and event_team and team != event_team:
                    record.pop('team_id', None)
                    optional_refs[(group, record['id'])].pop('team_id', None)
                    counts['invalid_optional'] += 1
                    team = None
                for field in ('from_player_id', 'to_player_id', 'player_id'):
                    player = by_id.get(record.get(field), {})
                    player_team = player.get('team_id')
                    expected = team or event_team
                    if expected and player_team and ('teams', player_team) in live and expected != player_team:
                        record.pop(field, None)
                        optional_refs[(group, record['id'])].pop(field, None)
                        counts['invalid_optional'] += 1
                if group == 'shots' and record.get('flight_end_s') is not None:
                    if record['flight_end_s'] <= by_id[record['event_id']]['time_s']:
                        record.pop('flight_end_s')
                        counts['invalid_optional'] += 1
            if group == 'visibility_gaps' and record['subject'] == 'player':
                invalid = ('players', record.get('player_id')) not in live
            if group == 'tracking_samples':
                if sample_times[record['time_s']] > 1: invalid = True
                if record['basis'] != 'estimated': invalid = True
                if record.get('carrier_id') and record['carrier_id'] not in {p['player_id'] for p in record['players']}:
                    record.pop('carrier_id')
                    optional_refs[(group, record['id'])].pop('carrier_id', None)
                    counts['invalid_optional'] += 1
            if group == 'tactical_structures':
                invalid = any(by_id[p].get('team_id') not in (None, record['team_id'])
                              for g in record['groups'] for p in g['player_ids'])
            if invalid:
                counts['invalid_record'] += 1
                live.remove(key)
                pending.extend(reverse[key])
    prune()
    for group in COLLECTIONS:
        if out.get(group) is None: continue
        out[group] = [r for r in out[group] if (group, r['id']) in live]
        for record in out[group]:
            for field, targets in optional_refs[(group, record['id'])].items():
                missing = [target for target in targets if target not in live]
                if missing:
                    counts['dangling_optional_reference'] += len(missing)
                    if isinstance(record[field], list):
                        remaining = [value for value in record[field]
                                     if any(ref == value and (target, ref) in live for target, ref in targets)]
                        if remaining: record[field] = remaining
                        else: record.pop(field, None)
                    else:
                        record.pop(field, None)
    for field in ('report_markdown', 'custom_answer_markdown', 'limitations', 'suggested_visualizations'):
        if field not in data: continue
        value = data[field]
        if value is None:
            out[field] = None
            continue
        try:
            if field in ('report_markdown', 'custom_answer_markdown'): _text(value, 100000)
            elif field == 'limitations':
                for item in _list(value, 100): _text(item)
            else:
                from .clip_contract import VISUALIZATIONS
                _list(value, 18)
                if any(v not in VISUALIZATIONS for v in value) or len(set(value)) != len(value):
                    raise ReportError('Invalid suggestions')
            out[field] = value
        except (ReportError, TypeError):
            counts['invalid_markdown' if field.endswith('markdown') else
                   'invalid_limitations' if field == 'limitations' else 'invalid_suggestions'] += 1
    return validate_clip(out, duration_s), dict(counts)


def recover_saved_document(document):
    """Derive a view of a previously saved raw result without changing its file."""
    from .archive import validate_document
    from .report import ingest_generated_result
    from types import SimpleNamespace
    doc = validate_document(document)
    current = doc['current']
    section = current['report']['sections'][0]
    if (current['origin'] != 'generated' or section['kind'] != 'clip'
            or section['id'] != 'raw-result' or 'advanced_clip' in section):
        return doc
    result = current['result']
    finish = result['provenance']['metadata']['finish_reason']
    if finish != 'STOP': return doc
    # Parse complete JSON with duplicate-key and size checks before promotion.
    try:
        parsed = decode_clip(section['source_text'])
    except ReportError:
        return doc
    if not isinstance(parsed, dict) or parsed.get('contract') != CONTRACT: return doc
    recovered = ingest_generated_result(SimpleNamespace(text=section['source_text'], partial=False,
        finish_reason=finish), 'clip', section_id=section['id'], duration_s=section.get('duration_s'),
        context=section.get('context'))
    current['report'] = recovered
    result['report'] = recovered
    return validate_document(doc)
