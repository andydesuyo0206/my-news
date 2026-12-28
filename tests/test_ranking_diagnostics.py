import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ranking
import ranking_diagnostics as diag


def article(title, source='NHK経済', link='https://example.com/public?secret=never-export', ts=10):
    return {'title': title, 'source': source, 'ts': ts, 'link': link,
            'related': [{'title': 'hidden', 'link': 'hidden'}],
            'summary': 'private summary', 'image': 'private image', 'arbitrary': 'secret'}


class DiagnosticsTests(unittest.TestCase):
    def fixture(self):
        return {'経済': [article('日銀が政策金利を据え置き', 'NHK経済'),
                         article('電気代を節約する暖房の使い方', '東洋経済'),
                         article('企業決算と売上高の見通し', 'Bloomberg')],
                '政治': [article('政府が新たな予算案を発表', 'NHK政治')]}

    def snapshot(self, directory):
        path = Path(directory) / 'ranking.json'
        data = self.fixture()
        expected = ranking.arrange_categories(copy.deepcopy(data), 20)
        actual = diag.rank_with_diagnostics(data, 20, ranking.arrange_categories, path)
        self.assertEqual(actual, expected)
        return json.loads(path.read_text())

    def test_snapshot_replays_exact_order_and_demotion(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = self.snapshot(directory)
        report = diag.replay(snapshot)
        self.assertTrue(report['integrity'])
        self.assertFalse(any(x['order_changed'] for x in report['categories'].values()))
        self.assertEqual(report['demoted_counts_before'], report['demoted_counts_after'])

    def test_allowlist_and_duplicate_urls(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = self.snapshot(directory)
        data = json.dumps(snapshot, ensure_ascii=False)
        for forbidden in ('never-export', 'private summary', 'private image', 'hidden', 'arbitrary'):
            self.assertNotIn(forbidden, data)
        rows = snapshot['input']['経済']
        self.assertEqual(len({r['id'] for r in rows}), 3)
        self.assertEqual(len({r['link_sha256'] for r in rows}), 1)
        self.assertEqual(rows[0]['related_count'], 1)

    def test_diagnostics_failure_does_not_change_ranking(self):
        data = self.fixture()
        expected = ranking.arrange_categories(copy.deepcopy(data), 20)
        with patch.object(diag, 'write_snapshot', side_effect=OSError('private')):
            with tempfile.TemporaryDirectory() as directory:
                actual = diag.rank_with_diagnostics(data, 20, ranking.arrange_categories, Path(directory)/'rank.json')
        self.assertEqual(actual, expected)

    def test_reject_public_and_cache_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {'BUILD_OUT_DIR': directory+'/dist',
                                         'BUILD_CACHE_DIR': directory+'/cache'}):
                for root in ('dist','cache'):
                    with self.assertRaises(ValueError):
                        diag.write_snapshot(Path(directory)/root/'rank.json', {})
                diag.write_snapshot(Path(directory)/'private'/'rank.json', {})

    def test_missing_article_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = self.snapshot(directory)
        class Broken:
            demote_off_topic = staticmethod(ranking.demote_off_topic)
            @staticmethod
            def arrange_categories(data, now):
                ranked, lead, demoted = ranking.arrange_categories(data, now)
                ranked['経済'].pop()
                return ranked, lead, demoted
        report = diag.replay(snapshot, Broken)
        self.assertFalse(report['integrity'])
        self.assertEqual(len(report['categories']['経済']['missing']), 1)

    def test_candidate_labels_and_tail(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = self.snapshot(directory)
        class Candidate:
            demote_off_topic = staticmethod(ranking.demote_off_topic)
            _is_econ_home_article = staticmethod(lambda a: '節約' in a['title'])
            @classmethod
            def arrange_categories(cls, data, now):
                ranked, lead, demoted = ranking.arrange_categories(data,now)
                ranked['経済'].sort(key=cls._is_econ_home_article)
                return ranked,lead,demoted
        report = diag.replay(snapshot, Candidate, {'経済:1': False, '経済:2': True, '経済:3': False})
        self.assertTrue(report['integrity'])
        self.assertTrue(report['target_at_tail'])
        self.assertEqual(report['target_count'], 1)
        self.assertEqual(report['label_review']['false_positive'], [])
        self.assertEqual(report['label_review']['false_negative'], [])
        bad = diag.replay(snapshot, Candidate, {'経済:1': True, '経済:2': False})
        self.assertEqual(bad['label_review']['false_negative'], ['経済:1'])
        self.assertEqual(bad['label_review']['false_positive'], ['経済:2'])

    def test_no_targets_not_a_positive_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = self.snapshot(directory)
        report = diag.replay(snapshot)
        self.assertIsNone(report['target_at_tail'])
        self.assertEqual(report['target_count'], 0)


if __name__ == '__main__':
    unittest.main()
