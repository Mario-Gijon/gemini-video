"""Offline collective Clips contract, recovery and presentation checks."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest

from gemini_video.clip_contract import COLLECTIONS, validate_clip, visualization_availability
from gemini_video.clip_fixtures import collective_clip_fixture, advanced_clip_fixture
from gemini_video.clip_structure import recover_complete_clip
from gemini_video.clip_recovery import recover_clip_prefix
from gemini_video.report import ReportError, ingest_generated_result, validate_report, semantic_dto


class CollectiveTests(unittest.TestCase):
    def test_contract_and_legacy(self):
        d = collective_clip_fixture()
        self.assertEqual(validate_clip(d, 12), d)
        self.assertTrue(visualization_availability(d)['V19'])
        self.assertEqual(validate_clip(advanced_clip_fixture(), 12), advanced_clip_fixture())
        for change in (
            lambda x: x['possession_intervals'][0].update(player_id='pc'),
            lambda x: x['possession_intervals'][0].update(team_id=None),
            lambda x: x['movements'][0]['waypoints'].reverse(),
            lambda x: x['movements'][0]['waypoints'][0].update(time_s=0),
            lambda x: x['shots'][0].update(flight_end_s=7),
            lambda x: x['visibility_gaps'][0].pop('player_id'),
            lambda x: x['visibility_gaps'][1].update(player_id='pa'),
        ):
            broken = deepcopy(d)
            change(broken)
            with self.assertRaises(ReportError): validate_clip(broken, 12)

    def test_optional_recovery_preserves_records(self):
        d = collective_clip_fixture()
        d['movements'][0]['waypoints'].reverse()
        d['movements'][1]['action'] = 'made_up'
        d['possession_intervals'][0]['player_id'] = 'pc'
        d['shots'][0]['flight_end_s'] = 6
        d['players'][0]['unexpected'] = 1
        before = deepcopy(d)
        fixed, counts = recover_complete_clip(d, 12)
        self.assertEqual(d, before)
        self.assertNotIn('waypoints', fixed['movements'][0])
        self.assertNotIn('action', fixed['movements'][1])
        self.assertNotIn('player_id', fixed['possession_intervals'][0])
        self.assertNotIn('flight_end_s', fixed['shots'][0])
        self.assertEqual(len(fixed['players']), 4)
        self.assertGreaterEqual(counts['invalid_optional'], 5)
        validate_clip(fixed, 12)

    def test_overlap_discards_both_possessions(self):
        d = collective_clip_fixture()
        d['possession_intervals'][1]['start_s'] = 3
        with self.assertRaises(ReportError): validate_clip(d, 12)
        fixed, _ = recover_complete_clip(d, 12)
        self.assertEqual(fixed['possession_intervals'], [])
        self.assertEqual(len(fixed['movements']), 5)

    def test_partial_geometry_and_invalid_references(self):
        d = collective_clip_fixture()
        d['movements'][0].pop('start')
        d['movements'][0].pop('end')
        d['visibility_gaps'][0]['player_id'] = 'missing'
        d['visibility_gaps'][1]['player_id'] = 'pa'
        d['passes'][0]['to_player_id'] = 'pc'
        fixed, _ = recover_complete_clip(d, 12)
        self.assertEqual([x['id'] for x in fixed['visibility_gaps']], ['gapBall'])
        self.assertNotIn('player_id', fixed['visibility_gaps'][0])
        self.assertNotIn('to_player_id', fixed['passes'][0])
        self.assertEqual(len(fixed['movements'][0]['waypoints']), 2)
        validate_clip(fixed, 12)

    def test_partial_and_native_legacy_states(self):
        d = collective_clip_fixture()
        d['movements'][0]['waypoints'].reverse()
        raw = json.dumps(d)[:-1] + ', "ball_positions":'
        advanced, states, omissions = recover_clip_prefix(raw, 12)
        self.assertNotIn('waypoints', advanced['movements'][0])
        self.assertEqual(states['movements'], 'partial')
        self.assertIn({'collection':'movements','id':'drive','field':'waypoints'}, omissions)
        result = SimpleNamespace(text=raw, partial=True, finish_reason='MAX_TOKENS')
        report = ingest_generated_result(result, 'clip', duration_s=12)
        validate_report(report)
        legacy = deepcopy(report)
        section = legacy['sections'][0]
        section['clip_recovery'].pop('visibility_gaps')
        section['advanced_clip'].pop('visibility_gaps')
        validate_report(legacy)

    def test_real_ingestion_entry_and_javascript(self):
        result = SimpleNamespace(text=json.dumps(collective_clip_fixture()), partial=False, finish_reason='STOP')
        report = ingest_generated_result(result, 'clip', duration_s=12)
        dto = semantic_dto(report)
        data = dto['report']['sections'][0]['advanced_clip']
        root = Path(__file__).resolve().parents[1]
        run = subprocess.run(['node', 'tests/ux_clips_collective.cjs'], cwd=root,
                             input=json.dumps(data), text=True, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('PASS', run.stdout)


if __name__ == '__main__': unittest.main()
