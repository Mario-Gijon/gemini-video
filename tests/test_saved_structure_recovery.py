"""Saved-document recovery using synthetic data only."""
import copy
import json
import unittest
from gemini_video.archive import validate_document
from gemini_video.clip_fixtures import advanced_clip_fixture
from gemini_video.clip_structure import recover_saved_document
from test_h7_archive import example


class SavedRecoveryTests(unittest.TestCase):
    def test_reopen_preserves_archive_and_attempts(self):
        archive = example('clip')
        raw = advanced_clip_fixture()
        raw['players'][0]['jersey'] = '8'
        report = {'version': 1, 'sections': [
            {'id': 'raw-result', 'kind': 'clip', 'source_text': json.dumps(raw),
             'partial': True}]}
        archive['report'] = report
        doc = {'format': 'gemini-video-document', 'version': 1,
               'current': {'origin': 'generated', 'report': report, 'result': archive},
               'attempts': [{'result': copy.deepcopy(archive), 'error': None, 'request': None}]}
        original = copy.deepcopy(doc)
        result = recover_saved_document(doc)
        self.assertEqual(doc, original)
        self.assertEqual(result['attempts'], original['attempts'])
        self.assertEqual(result['current']['result']['provenance'], archive['provenance'])
        section = result['current']['report']['sections'][0]
        self.assertEqual(section['source_text'], report['sections'][0]['source_text'])
        self.assertEqual(section['clip_structure_recovery']['provider_finish'], 'STOP')
        self.assertFalse(section['partial'])
        validate_document(result)

    def test_plain_text_remains_available(self):
        archive = example('clip')
        report = archive['report']
        report['sections'][0]['id'] = 'raw-result'
        doc = {'format': 'gemini-video-document', 'version': 1,
               'current': {'origin': 'generated', 'report': report, 'result': archive},
               'attempts': []}
        self.assertEqual(recover_saved_document(doc), doc)
