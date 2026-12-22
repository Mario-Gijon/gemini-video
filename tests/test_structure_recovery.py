"""Synthetic regression tests for bounded complete Clips recovery."""
import copy
import json
import unittest
from types import SimpleNamespace
from gemini_video.clip_contract import validate_clip, visualization_availability
from gemini_video.clip_fixtures import advanced_clip_fixture
from gemini_video.clip_structure import decode_clip, recover_complete_clip
from gemini_video.report import ReportError, ingest_generated_result, validate_report


class StructureRecoveryTests(unittest.TestCase):
    def test_strict_stays_strict_and_source_is_unchanged(self):
        data = advanced_clip_fixture()
        data['players'][0]['jersey'] = '08'
        original = copy.deepcopy(data)
        with self.assertRaises(ReportError): validate_clip(data, 12)
        recovered, counts = recover_complete_clip(data, 12)
        self.assertEqual(data, original)
        self.assertEqual(recovered['players'][0]['jersey'], 8)
        self.assertEqual(counts, {'jersey_decimal': 1})
        validate_clip(recovered, 12)

    def test_optional_field_and_record_are_isolated(self):
        data = advanced_clip_fixture()
        data['events'][0]['location']['x'] = 101
        data['players'][0]['jersey'] = 'unknown'
        data['ball_positions'][0]['point']['x'] = -1
        data['shots'][0]['origin']['y'] = 500
        fixed, counts = recover_complete_clip(data, 12)
        self.assertNotIn('location', fixed['events'][0])
        self.assertNotIn('jersey', fixed['players'][0])
        self.assertNotIn('origin', fixed['shots'][0])
        self.assertEqual(len(fixed['ball_positions']), 1)
        self.assertEqual(counts['invalid_optional'], 3)
        self.assertEqual(counts['invalid_record'], 1)
        self.assertFalse(visualization_availability(fixed, 12)['V01'])

    def test_missing_required_reference_cascades_and_optional_is_removed(self):
        data = advanced_clip_fixture()
        data['event_types'][0]['category'] = 'invalid'
        data['evidence'][0]['event_ids'] = ['missing']
        fixed, counts = recover_complete_clip(data, 12)
        self.assertEqual([x['id'] for x in fixed['events']], ['e2'])
        self.assertEqual(fixed['passes'], [])
        self.assertEqual(fixed['decisions'], [])
        self.assertEqual(fixed['causal_relations'], [])
        self.assertNotIn('event_ids', fixed['evidence'][0])
        self.assertGreaterEqual(counts['missing_reference'], 4)
        validate_clip(fixed, 12)

    def test_malformed_block_does_not_discard_other_charts_or_markdown(self):
        data = advanced_clip_fixture()
        data['ball_positions'] = {'bad': True}
        data['report_markdown'] = '## Informe válido'
        result = SimpleNamespace(text=json.dumps(data), partial=False, finish_reason='STOP')
        section = ingest_generated_result(result, 'clip', duration_s=12)['sections'][0]
        fixed = section['advanced_clip']
        self.assertIsNone(fixed['ball_positions'])
        self.assertEqual(fixed['report_markdown'], '## Informe válido')
        self.assertGreater(sum(visualization_availability(fixed, 12).values()), 0)
        self.assertEqual(section['clip_structure_recovery']['counts']['invalid_collection'], 1)
        validate_clip(fixed, 12)

    def test_unknown_scale_is_not_invented(self):
        data = advanced_clip_fixture()
        data['coordinate_system'].update(scale='unknown')
        with self.assertRaises(ReportError): recover_complete_clip(data, 12)
        data['coordinate_system'].pop('length_m')
        data['coordinate_system'].pop('width_m')
        fixed, _ = recover_complete_clip(data, 12)
        self.assertFalse(visualization_availability(fixed, 12)['V04'])

    def test_bad_roots_duplicates_and_bounds_fail_closed(self):
        for raw in ('{"x":1,"x":2}', '{"x":NaN}', '[' * 1200):
            with self.assertRaises(ReportError): decode_clip(raw)
        data = advanced_clip_fixture()
        data['players'][1]['id'] = data['players'][0]['id']
        with self.assertRaises(ReportError): recover_complete_clip(data, 12)
        data = advanced_clip_fixture()
        data['coordinate_system']['origin'] = 'other'
        with self.assertRaises(ReportError): recover_complete_clip(data, 12)
        data = advanced_clip_fixture()
        data['unexpected'] = True
        with self.assertRaises(ReportError): recover_complete_clip(data, 12)

    def test_provider_partial_and_markdown_are_independent(self):
        data = advanced_clip_fixture()
        data['players'][0]['jersey'] = '8'
        data['report_markdown'] = '## Lectura\n\n<script>bad()</script> Texto.'
        raw = json.dumps(data)
        result = SimpleNamespace(text=raw, partial=False, finish_reason='STOP')
        report = ingest_generated_result(result, 'clip', duration_s=12)
        section = report['sections'][0]
        self.assertFalse(section['partial'])
        self.assertEqual(section['clip_structure_recovery']['provider_finish'], 'STOP')
        self.assertEqual(section['source_text'], raw)
        self.assertEqual(section['advanced_clip']['report_markdown'], data['report_markdown'])
        result.partial = True
        result.finish_reason = 'MAX_TOKENS'
        section = ingest_generated_result(result, 'clip', duration_s=12)['sections'][0]
        self.assertTrue(section['partial'])
        self.assertEqual(section['clip_structure_recovery']['provider_finish'], 'MAX_TOKENS')

    def test_invalid_markdown_does_not_discard_other_sections(self):
        data = advanced_clip_fixture()
        data['report_markdown'] = {'bad': True}
        data['players'][0]['jersey'] = '8'
        fixed, counts = recover_complete_clip(data, 12)
        self.assertNotIn('report_markdown', fixed)
        self.assertIn('custom_answer_markdown', fixed)
        self.assertEqual(counts['invalid_markdown'], 1)
        report = {'version': 1, 'sections': [
            {'id':'first', 'kind':'clip', 'source_text':'', 'partial':False},
            {'id':'second', 'kind':'clip', 'source_text':'', 'partial':False, 'advanced_clip':fixed}]}
        self.assertEqual(len(validate_report(report)['sections']), 2)


if __name__ == '__main__':
    unittest.main()
