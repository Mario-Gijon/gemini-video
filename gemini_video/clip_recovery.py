"""Conservative JSON-prefix reader for truncated Clips responses.

Only complete top-level collection entries are retained. The parser accepts JSON
syntax, checks duplicate keys and never repairs a token or extracts substrings.
"""
import json
import re
from collections import defaultdict, deque

from .clip_contract import CONTRACT, VERSION, COLLECTIONS, SPECS, _fields, _clip_checker, validate_clip
from .report import ReportError, _id, _list, _obj, MAX_NODES, MAX_RECORDS

_NUMBER = re.compile(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?\Z')
_NUMBER_PREFIX = re.compile(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]*)?(?:[eE][+-]?[0-9]*)?\Z')


class _More(Exception):
    pass


class _Reader:
    def __init__(self, source):
        self.s = source
        self.i = 0
        self.nodes = 0

    def peek(self):
        while self.i < len(self.s) and self.s[self.i] in ' \t\r\n': self.i += 1
        if self.i == len(self.s): raise _More()
        return self.s[self.i]

    def take(self, char):
        if self.peek() != char: raise ReportError('Invalid JSON prefix')
        self.i += 1

    def string(self):
        self.take('"')
        start = self.i - 1
        while self.i < len(self.s):
            c = self.s[self.i]; self.i += 1
            if c == '"':
                try: return json.loads(self.s[start:self.i])
                except ValueError: raise ReportError('Invalid JSON string') from None
            if ord(c) < 32: raise ReportError('Invalid JSON string')
            if c == '\\':
                if self.i == len(self.s): raise _More()
                esc = self.s[self.i]; self.i += 1
                if esc == 'u':
                    digits = self.s[self.i:self.i+4]
                    if any(d not in '0123456789abcdefABCDEF' for d in digits): raise ReportError('Invalid escape')
                    if len(digits) < 4: raise _More()
                    self.i += 4
                elif esc not in '"\\/bfnrt': raise ReportError('Invalid escape')
        raise _More()

    def value(self, depth=0):
        self.nodes += 1
        if self.nodes > MAX_NODES: raise ReportError('JSON too large')
        if depth > 40: raise ReportError('JSON too deep')
        c = self.peek()
        if c == '"': return self.string()
        if c == '{':
            self.i += 1; obj = {}
            if self.peek() == '}': self.i += 1; return obj
            while True:
                key = self.string()
                if key in obj: raise ReportError('Duplicate JSON key')
                self.take(':'); obj[key] = self.value(depth + 1)
                c = self.peek(); self.i += 1
                if c == '}': return obj
                if c != ',': raise ReportError('Invalid JSON object')
        if c == '[':
            self.i += 1; arr = []
            if self.peek() == ']': self.i += 1; return arr
            while True:
                arr.append(self.value(depth + 1))
                if len(arr) > MAX_RECORDS: raise ReportError('JSON array too large')
                c = self.peek(); self.i += 1
                if c == ']': return arr
                if c != ',': raise ReportError('Invalid JSON array')
        if c in 'tfn':
            word, value = {'t': ('true', True), 'f': ('false', False), 'n': ('null', None)}[c]
            part = self.s[self.i:self.i+len(word)]
            if not word.startswith(part): raise ReportError('Invalid JSON literal')
            if len(part) < len(word): raise _More()
            self.i += len(word); return value
        if c in '-0123456789':
            start = self.i
            while self.i < len(self.s) and self.s[self.i] in '-+0123456789.eE': self.i += 1
            token = self.s[start:self.i]
            if self.i == len(self.s):
                if _NUMBER.fullmatch(token) or token == '-' or _NUMBER_PREFIX.fullmatch(token): raise _More()
                raise ReportError('Invalid JSON number')
            if not _NUMBER.fullmatch(token): raise ReportError('Invalid JSON number')
            try: return json.loads(token)
            except ValueError: raise ReportError('Invalid JSON number') from None
        raise ReportError('Invalid JSON value')


def recover_clip_prefix(source, duration_s=None):
    """Return (validated document, collection states, omissions), or None.

    Call only for a token-limit response. Invalid prefixes or invalid complete
    records fail closed. An unfinished record is never promoted.
    """
    reader = _Reader(source)
    result, states = {}, {key: 'unknown' for key in COLLECTIONS}
    try:
        reader.take('{')
        if reader.peek() == '}': return None
        while True:
            key = reader.string()
            if key not in set(COLLECTIONS) | {'contract', 'version', 'metadata', 'coordinate_system',
                    'suggested_visualizations', 'report_markdown', 'custom_answer_markdown', 'limitations'}:
                raise ReportError('Unknown JSON field')
            if key in result: raise ReportError('Duplicate JSON key')
            reader.take(':')
            if key in COLLECTIONS and reader.peek() == '[':
                reader.i += 1
                records = []
                result[key] = records
                states[key] = 'partial'
                if reader.peek() == ']':
                    reader.i += 1
                else:
                    while True:
                        records.append(reader.value(1))
                        if len(records) > MAX_RECORDS: raise ReportError('Collection too large')
                        c = reader.peek(); reader.i += 1
                        if c == ']': break
                        if c != ',': raise ReportError('Invalid collection')
                states[key] = 'closed'
            else:
                result[key] = reader.value(1)
            c = reader.peek(); reader.i += 1
            if c == '}':
                # Complete documents are handled by the normal decoder.
                raise ReportError('Unexpected complete prefix')
            if c != ',': raise ReportError('Invalid JSON root')
    except _More:
        if result.get('contract') != CONTRACT or result.get('version') != VERSION:
            return None
        if not {'metadata', 'coordinate_system'} <= result.keys(): return None
        omissions = _clean_collective_options(result, states)
        omissions.extend(_remove_unresolved(result, states))
        if not any(result.get(key) for key in COLLECTIONS): return None
        validated = validate_clip(result, duration_s)
        return validated, states, omissions


def _clean_collective_options(data, states):
    """Keep complete prefix records when a new optional field is unusable."""
    coord = data.get('coordinate_system')
    limit = 86400  # The final validation also applies the source duration.
    class References:
        def __contains__(self, value): return True
    check = _clip_checker(coord, limit, {g: References() for g in COLLECTIONS})
    players = {p['id']: p for p in _list(data.get('players') or [])
               if isinstance(p, dict) and isinstance(p.get('id'), str)}
    events = {e['id']: e for e in _list(data.get('events') or [])
              if isinstance(e, dict) and isinstance(e.get('id'), str)}
    omissions = []
    def omit(group, record, field):
        record.pop(field, None)
        states[group] = 'partial'
        omissions.append({'collection':group, 'id':record['id'], 'field':field})
    for group, fields in (('movements', ('waypoints', 'action')),
                          ('possession_intervals', ('player_id',)),
                          ('shots', ('flight_end_s',)),
                          ('tracking_samples', ('carrier_id',))):
        for r in _list(data.get(group) or []):
            if not isinstance(r, dict) or 'id' not in r: continue
            for field in fields:
                if r.get(field) is None: continue
                try:
                    check(r[field], _fields(SPECS[group][1])[field])
                    if field == 'waypoints':
                        times = [r['start_s']] + [p['time_s'] for p in r[field]] + [r['end_s']]
                        if any(a >= b for a, b in zip(times, times[1:])): raise ReportError('Order')
                    if field == 'player_id':
                        player = players.get(r[field])
                        if (player and (not r['team_id'] or player.get('team_id') != r['team_id'])
                            or not player and states['players'] == 'closed'): raise ReportError('Team')
                    if field == 'flight_end_s':
                        event = events.get(r.get('event_id'))
                        if event and r[field] <= event['time_s']: raise ReportError('Flight')
                    if field == 'carrier_id' and r[field] not in {p['player_id'] for p in r['players']}:
                        raise ReportError('Carrier')
                except (ReportError, TypeError, ValueError, KeyError):
                    omit(group, r, field)
    return omissions


def _remove_unresolved(data, states):
    """Omit unavailable optional references, or drop required dependents.

    Closed collections with genuinely missing IDs are invalid. References to
    records dropped during this pass propagate until the remaining graph closes.
    """
    original = {key: set() for key in COLLECTIONS}
    ids = set()
    references, optional_refs = {}, {}
    for group in COLLECTIONS:
        for record in _list(data.get(group) or []):
            required, optional = map(_fields, SPECS[group])
            _obj(record, required, optional)
            ident = _id(record['id'])
            if ident in ids: raise ReportError('Duplicate tactical ID')
            ids.add(ident); original[group].add(ident)
            refs, opt_refs = [], {}
            def add(target, value):
                ref = (target, _id(value))
                if key in optional:
                    opt_refs.setdefault(key, []).append(ref)
                else:
                    refs.append(ref)
            for key, value in record.items():
                if value is None: continue
                kind = (required | optional)[key]
                if kind.startswith('@'): add(kind[1:], value)
                elif kind.startswith('[]@'):
                    for ref in _list(value, 500): add(kind[3:], ref)
                elif kind == 'nullable_team': add('teams', value)
                elif kind in ('positions', 'sample_positions'):
                    for p in _list(value, 100):
                        _obj(p, ('player_id', 'point')); add('players', p['player_id'])
                elif kind == 'groups':
                    for g in _list(value, 50):
                        _obj(g, ('label', 'player_ids'))
                        for ref in _list(g['player_ids'], 500): add('players', ref)
            references[ident], optional_refs[ident] = refs, opt_refs
    for ident, refs in references.items():
        refs = refs + [ref for values in optional_refs[ident].values() for ref in values]
        for target, ident in refs:
            if ident not in original[target] and states[target] == 'closed':
                raise ReportError('Invalid reference in closed collection')
    live = {key: set(values) for key, values in original.items()}
    dependents, pending = defaultdict(list), deque()
    for group in COLLECTIONS:
        for ident in original[group]:
            for target, ref in references[ident]:
                dependents[(target, ref)].append((group, ident))
                if ref not in original[target]: pending.append((group, ident))
    while pending:
        group, ident = pending.popleft()
        if ident not in live[group]: continue
        live[group].remove(ident)
        pending.extend(dependents[(group, ident)])
    omissions = []
    for group in COLLECTIONS:
        if isinstance(data.get(group), list) and len(live[group]) != len(original[group]):
            data[group] = [r for r in data[group] if r['id'] in live[group]]
            states[group] = 'partial'
        for record in data.get(group) or []:
            for field, refs in optional_refs[record['id']].items():
                if any(ref not in live[target] for target, ref in refs):
                    del record[field]
                    states[group] = 'partial'
                    omissions.append({'collection': group, 'id': record['id'], 'field': field})
    if len(omissions) > MAX_RECORDS: raise ReportError('Too many omitted references')
    return omissions
