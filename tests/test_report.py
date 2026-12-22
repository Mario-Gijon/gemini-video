import json
from pathlib import Path
import tempfile
import threading
import unittest
from dataclasses import replace

from gemini_video.report import ReportError, append_report, import_text, ingest_result, semantic_dto, validate_report
from gemini_video.export import ExportError, save_report
from gemini_video.credentials import Credential
from gemini_video.session import Session, demo_run
from gemini_video.options import Options


def sample():
    return {'version': 1, 'sections': [{'id': 's', 'kind': 'jugador', 'source_text': '<script>data</script>', 'partial': False,
        'duration_s': 180, 'teams': [{'id': 't', 'name': 'Synthetic'}],
        'players': [{'id': 'p', 'team_id': 't', 'jersey': 0}],
        'events': [{'id': 'e', 'time_s': 0, 'end_s': 4, 'game_clock': '46:13', 'type': 'pass',
                    'participants': [{'player_id': 'p', 'role': 'actor'}, {'unknown': True, 'team_id': 't'}]}],
        'narrative': [{'team_id': 't', 'text': 'Synthetic narrative'}],
        'findings': [{'id': 'f', 'text': 'Observed', 'evidence_ids': ['e']}],
        'attributes': [{'id': 'a', 'name': 'Passing', 'assessment': 'Promising', 'justification': 'Observed', 'evidence_ids': ['e']}]}]}


class ReportTests(unittest.TestCase):
    def test_dto_and_unknown_zero(self):
        dto = semantic_dto(sample())
        self.assertEqual(dto['by_id']['events']['e']['time_s'], 0)
        self.assertEqual(dto['by_id']['players']['p']['jersey'], 0)
        self.assertNotIn('jersey', dto['by_id']['events']['e']['participants'][1])
        self.assertEqual(dto['by_id']['events']['e']['game_clock'], '46:13')
        self.assertEqual(dto['by_id']['sections']['s']['source_text'], '<script>data</script>')

    def test_reject_invalid_contracts(self):
        for mutate in (
            lambda s: s['findings'][0].update(evidence_ids=['missing']),
            lambda s: s['events'][0].update(time_s=181),
            lambda s: s['events'][0].update(end_s=-1),
            lambda s: s['events'][0].update(end_s=181),
            lambda s: s['events'][0].update(time_s=True),
            lambda s: s['events'][0].update(time_s=float('nan')),
            lambda s: s['players'][0].update(id='e'),
            lambda s: s['events'][0]['participants'][0].update(player_id='missing'),
            lambda s: s['events'][0]['participants'][1].update(jersey=0),
            lambda s: s['attributes'][0].update(score=3),
            lambda s: s.update(context='bad\x00text'),
            lambda s: s['events'][0].update(url='file:///etc/passwd'),
        ):
            r = sample(); mutate(r['sections'][0])
            with self.subTest(r=r), self.assertRaises(ReportError): validate_report(r)

    def test_import_legacy_and_partial(self):
        raw = json.dumps({'events': [{'t': 0, 'end_t': 4, 'type': 'pass'},
                                      {'t': 181, 'type': 'late'}, {'t': 2, 'end_t': 1, 'type': 'invalid'}]})
        section = import_text(raw, 'clip', duration_s=180)['sections'][0]
        self.assertEqual(section['source_text'], raw)
        self.assertEqual(len(section['events']), 1)
        truncated = '{"events": [{"t": 1, "type": "pass"},'
        section = import_text(truncated, 'clip', partial=True)['sections'][0]
        self.assertTrue(section['partial']); self.assertEqual(section['source_text'], truncated)
        self.assertNotIn('events', section)
        with self.assertRaises(ReportError): import_text('{"version":1,"sections":[]}', 'clip')

    def test_merge_and_duplicate_json_keys(self):
        first = import_text('first', 'partidos', section_id='half-1')
        second = import_text('second', 'partidos', section_id='half-2')
        self.assertEqual(len(append_report(first, second)['sections']), 2)
        with self.assertRaises(ReportError): append_report(first, first)
        with self.assertRaises(ReportError): import_text('{"version":1,"version":1}', 'clip')

    def test_legacy_attributes_never_translate_scores(self):
        raw = json.dumps({'actions': [{'start_t': 0, 'type': 'run'}], 'attributes': [
            {'name': 'Movement', 'score': 99, 'justification': 'Observed', 'observed_actions': 0}]})
        section = import_text(raw, 'jugador')['sections'][0]
        attr = section['attributes'][0]
        self.assertEqual(attr['justification'], 'Observed')
        self.assertNotIn('assessment', attr)
        self.assertNotIn('score', attr)
        self.assertNotIn('observed_actions', attr)

    def test_native_namespace_rewrites_all_references(self):
        model_report = sample()
        model_report['sections'][0]['events'][0]['team_id'] = 't'
        source = json.dumps(model_report)
        first = import_text(source, 'jugador', section_id='half-1')
        second = import_text(source, 'jugador', section_id='half-2')
        merged = append_report(first, second)
        a, b = merged['sections']
        self.assertEqual((a['id'], b['id']), ('half-1', 'half-2'))
        self.assertEqual(a['source_text'], source)
        self.assertNotEqual(a['events'][0]['id'], b['events'][0]['id'])
        self.assertEqual(a['players'][0]['team_id'], a['teams'][0]['id'])
        self.assertEqual(a['events'][0]['team_id'], a['teams'][0]['id'])
        self.assertEqual(a['events'][0]['participants'][0]['player_id'], a['players'][0]['id'])
        self.assertEqual(a['events'][0]['participants'][1]['team_id'], a['teams'][0]['id'])
        self.assertEqual(a['narrative'][0]['team_id'], a['teams'][0]['id'])
        self.assertEqual(a['findings'][0]['evidence_ids'], [a['events'][0]['id']])
        self.assertEqual(a['attributes'][0]['evidence_ids'], [a['events'][0]['id']])
        self.assertEqual(first, import_text(source, 'jugador', section_id='half-1'))
        with self.assertRaises(ReportError): append_report(first, first)
        self.assertTrue(all(len(item['id']) <= 64 for key in ('teams', 'players', 'events', 'findings', 'attributes') for item in a[key]))
        long_id = 'x' * 64
        self.assertEqual(import_text(source, 'jugador', section_id=long_id)['sections'][0]['id'], long_id)
        duplicate = sample(); duplicate['sections'][0]['players'][0]['id'] = 't'
        with self.assertRaises(ReportError): import_text(json.dumps(duplicate), 'jugador')

    def test_legacy_resolves_only_unambiguous_relations(self):
        raw = json.dumps({'metadata': {'teams': {'home': 'A', 'away': 'B', 'home_full': 'Alpha', 'away_full': 'Beta'}},
            'players': [{'id': 'one', 'team': 'A', 'number': 0, 'name': 'Synthetic', 'role': 'midfielder'},
                        {'id': 'two', 'team': 'B', 'number': 5},
                        {'id': 'dup', 'team': 'A', 'number': 8}, {'id': 'dup', 'team': 'B', 'number': 8}],
            'events': [{'id': 1, 't': 0, 'end_t': 1, 'type': 'pass', 'team': 'A', 'player': 'one', 'receiver': 'two', 'opponent': 'dup'},
                       {'id': 2, 't': 2, 'type': 'run', 'team': 'A', 'player': None, 'receiver': None, 'opponent': None},
                       {'id': 3, 't': 3, 'type': 'run', 'team': 'A', 'player': 'two'}]})
        section = import_text(raw, 'clip', section_id='first', duration_s=10)['sections'][0]
        self.assertEqual(section['source_text'], raw)
        self.assertEqual(len(section['teams']), 2); self.assertEqual(len(section['players']), 2)
        one, two = section['players']; first, second, conflict = section['events']
        self.assertEqual(one['jersey'], 0)
        self.assertEqual(first['team_id'], one['team_id'])
        self.assertEqual(first['participants'], [{'player_id': one['id'], 'role': 'actor'},
            {'player_id': two['id'], 'role': 'receiver'}, {'unknown': True, 'role': 'opponent'}])
        self.assertEqual(second['participants'], [{'unknown': True, 'role': 'actor'}])
        self.assertEqual(conflict['participants'], [{'unknown': True, 'role': 'actor'}])

    def test_conflicting_team_jersey_and_ambiguous_team(self):
        r = sample(); r['sections'][0]['events'][0]['participants'][0]['jersey'] = 1
        with self.assertRaises(ReportError): validate_report(r)
        r = sample(); r['sections'][0]['teams'].append({'id': 't2', 'name': 'Other'})
        r['sections'][0]['events'][0]['participants'][0]['team_id'] = 't2'
        with self.assertRaises(ReportError): validate_report(r)
        raw = json.dumps({'metadata': {'teams': {'home': 'same', 'away': 'same'}},
            'players': [{'id': 'a', 'team': 'same', 'number': 4}, {'id': 'b', 'team': 'same', 'number': 4}],
            'events': [{'t': 0, 'type': 'pass', 'team': 'same', 'player': 'a'}]})
        section = import_text(raw, 'clip')['sections'][0]
        self.assertNotIn('team_id', section['events'][0])
        self.assertTrue(all('team_id' not in p for p in section['players']))
        raw = json.dumps({'metadata': {'teams': {'home': 'A', 'away': 'B'}},
            'players': [{'id': 'a', 'team': 'A', 'number': 4}, {'id': 'b', 'team': 'A', 'number': 4}], 'events': []})
        section = import_text(raw, 'clip')['sections'][0]
        self.assertTrue(all('jersey' not in p for p in section['players']))

    def test_total_bound(self):
        report = {'version': 1, 'sections': [{'id': 's' + str(i), 'kind': 'clip', 'source_text': 'x' * 1_000_001, 'partial': False} for i in range(8)]}
        with self.assertRaises(ReportError): validate_report(report)

    def test_native_preserves_input_and_checks_duration(self):
        source = json.dumps(sample())
        section = import_text(source, 'jugador', partial=True)['sections'][0]
        self.assertEqual(section['source_text'], source); self.assertTrue(section['partial'])
        with self.assertRaises(ReportError): import_text(source, 'jugador', duration_s=1)

    def test_export_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            path = save_report(Path(d), 'synthetic', sample())
            self.assertEqual(json.loads(path.read_text()), sample())
            with self.assertRaises(ExportError): save_report(Path(d), 'synthetic', sample())
            with self.assertRaises(ExportError): save_report(Path(d), '../bad', sample())
            r = sample(); r['sections'][0]['source_text'] = 'FAKE_KEY_123456'
            with self.assertRaises(ExportError): save_report(Path(d), 'key', r, Credential('FAKE_KEY_123456'))

    def test_explicit_session_once_and_ingest_no_dispatch(self):
        done = threading.Event(); results = []; calls = []
        def dispatch(path, prompt, options, progress):
            calls.append(prompt)
            return replace(demo_run(path, prompt, options, progress), text='partial narrative', partial=True, finish_reason='MAX_TOKENS')
        session = Session(dispatch, lambda f, *a: f(*a), lambda *_: None,
                          lambda result, error: (results.append((result, error)), done.set()))
        self.assertTrue(session.start_report(None, 'clip', 'Synthetic context', Options()))
        self.assertTrue(done.wait(5))
        self.assertEqual(len(calls), 1)
        section = ingest_result(results[0][0], 'clip')['sections'][0]
        self.assertEqual(section['source_text'], 'partial narrative'); self.assertTrue(section['partial'])
        self.assertEqual(len(calls), 1)

if __name__ == '__main__': unittest.main()
