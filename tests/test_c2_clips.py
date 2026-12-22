"""C2 drawable evidence and model checks using validated C0 fixtures."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from gemini_video.clip_contract import VISUALIZATIONS, validate_clip, visualization_availability
from gemini_video.clip_fixtures import advanced_clip_fixture, advanced_clip_dto, advanced_clip_partial_dto

ROOT = Path(__file__).resolve().parent.parent


def chart_cases():
    def remove_events(d):
        for key in ('events', 'passes', 'shots', 'decisions', 'causal_relations'):
            d[key] = []
        for e in d['evidence']:
            e.pop('event_ids', None)

    def remove_teams_from_players(d):
        for p in d['players']:
            p.pop('team_id', None)

    def remove_evidence(d):
        for key in ('events', 'passes', 'shots', 'movements', 'spaces', 'tactical_structures',
                    'decisions', 'causal_relations', 'ball_positions', 'player_snapshots', 'possession_intervals'):
            for r in d[key]:
                r.pop('evidence_ids', None)
        d['evidence'] = []

    mutations = {
        'V01': lambda d: d['ball_positions'].pop(),
        'V02': lambda d: d['passes'][0].update(outcome='unknown'),
        'V03': lambda d: d['passes'][0].pop('from_player_id'),
        'V04': lambda d: d.update(coordinate_system={'system':'pitch_percent','origin':'top_left',
            'x_axis':'right','y_axis':'down','scale':'unknown'}),
        'V05': remove_teams_from_players,
        'V06': lambda d: d['movements'][0].update(kind='unknown'),
        'V07': remove_events,
        'V08': lambda d: d['events'][0].pop('location'),
        'V09': lambda d: d['teams'][0].update(attack_direction='unknown'),
        'V10': lambda d: d['shots'][0].pop('result'),
        'V11': lambda d: d['spaces'][0].update(kind='unknown'),
        'V12': lambda d: d['player_snapshots'][0]['players'].pop(),
        'V13': lambda d: d['player_snapshots'][0]['players'].pop(0),
        'V14': lambda d: d.update(decisions=[]),
        'V15': lambda d: d.update(causal_relations=[]),
        'V16': remove_evidence,
        'V17': lambda d: [e.update(basis='estimated') for e in d['events']],
        'V18': lambda d: d['possession_intervals'][0].update(team_id=None),
    }
    result = {}
    for key, mutate in mutations.items():
        d = advanced_clip_fixture()
        mutate(d)
        validate_clip(d, 12)
        result[key] = {'data':d, 'flags':visualization_availability(d, 12)}
    return result


class TacticalModelTests(unittest.TestCase):
    def test_strict_rich_and_partial(self):
        for dto in (advanced_clip_dto(), advanced_clip_partial_dto()):
            self.assertTrue(all(dto['clip_visualizations']['section-1'].values()))
        sparse = advanced_clip_partial_dto(True)
        self.assertEqual([k for k,v in sparse['clip_visualizations']['section-1'].items() if v], ['V07','V17'])
        self.assertTrue(sparse['report']['sections'][0]['partial'])

    def test_each_chart_requires_its_evidence(self):
        cases = chart_cases()
        self.assertEqual(set(cases), set(VISUALIZATIONS))
        for key, case in cases.items():
            with self.subTest(key=key):
                self.assertFalse(case['flags'][key])

    @unittest.skipUnless(shutil.which('node'), 'Node is required for JavaScript model checks')
    def test_javascript_model(self):
        rich = advanced_clip_dto()
        partial = advanced_clip_partial_dto()
        sparse = advanced_clip_partial_dto(True)
        def pack(dto):
            s = dto['report']['sections'][0]
            return {'data':s['advanced_clip'], 'flags':dto['clip_visualizations'][s['id']]}
        payload = {'rich':pack(rich), 'partial':pack(partial), 'sparse':pack(sparse), 'cases':chart_cases()}
        run = subprocess.run(['node', 'tests/c2-clip-model.cjs'], cwd=ROOT, input=json.dumps(payload),
                             text=True, capture_output=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
