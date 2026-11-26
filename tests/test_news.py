"""鮮度フィルタ・日時フォールバック・重複排除・キーワード絞り込みのユニットテスト（ネットワーク不要）
実行: python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault('TMPDIR', tempfile.gettempdir())
os.environ.pop('GEMINI_API_KEY', None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app  # noqa: E402


def _tm(epoch: float):
    """feedparser 互換の struct_time（UTC）"""
    return time.gmtime(epoch)


class FreshnessTest(unittest.TestCase):
    NOW = 1_800_000_000.0

    def test_within_window(self):
        self.assertTrue(app.is_fresh(self.NOW - 3600, self.NOW))
        self.assertTrue(app.is_fresh(self.NOW - app.FRESH_HOURS * 3600, self.NOW))

    def test_too_old(self):
        self.assertFalse(app.is_fresh(self.NOW - app.FRESH_HOURS * 3600 - 1, self.NOW))

    def test_unknown_date_is_not_fresh(self):
        self.assertFalse(app.is_fresh(None, self.NOW))

    def test_future_tolerance(self):
        self.assertTrue(app.is_fresh(self.NOW + 1800, self.NOW))    # 時計ずれ30分は許容
        self.assertFalse(app.is_fresh(self.NOW + 7200, self.NOW))   # 2時間先は不正


class EntryDatetimeTest(unittest.TestCase):
    def test_published_preferred(self):
        e = {'published_parsed': _tm(1_800_000_000), 'updated_parsed': _tm(1_700_000_000)}
        self.assertEqual(int(app.entry_datetime(e).timestamp()), 1_800_000_000)

    def test_fallback_to_updated(self):
        """RDF 系フィードは updated_parsed にのみ日時が入る（今回のバグの一因）"""
        e = {'updated_parsed': _tm(1_800_000_000)}
        self.assertEqual(int(app.entry_datetime(e).timestamp()), 1_800_000_000)
        self.assertIn('/', app.fmt_published(e))

    def test_none(self):
        self.assertIsNone(app.entry_datetime({}))


class AgoTest(unittest.TestCase):
    def test_labels(self):
        now = 1_800_000_000.0
        self.assertEqual(app.fmt_ago(now - 60, now), 'たった今')
        self.assertEqual(app.fmt_ago(now - 25 * 60, now), '25分前')
        self.assertEqual(app.fmt_ago(now - 3 * 3600, now), '3時間前')
        self.assertEqual(app.fmt_ago(now - 2 * 86400, now), '2日前')
        self.assertEqual(app.fmt_ago(None, now), '')


class DedupeTest(unittest.TestCase):
    def test_specific_category_wins_over_main(self):
        r = {'主要': [{'link': 'https://a.jp/x?utm=1'}, {'link': 'https://a.jp/y'}],
             '政治': [{'link': 'http://a.jp/x/'}, {'link': 'https://a.jp/z'}]}
        d = app.dedupe_across_categories(r)
        self.assertEqual([a['link'] for a in d['主要']], ['https://a.jp/y'])
        self.assertEqual(len(d['政治']), 2)
        self.assertEqual(list(d), ['主要', '政治'])   # カテゴリ順は維持

    def test_placeholder_links_are_kept(self):
        r = {'a': [{'link': '#'}, {'link': '#'}]}
        self.assertEqual(len(app.dedupe_across_categories(r)['a']), 2)


class KeywordTest(unittest.TestCase):
    def test_politics_match(self):
        self.assertTrue(app._POLITICS_RE.search('関文科大臣「説明尽くす」'))
        self.assertFalse(app._POLITICS_RE.search('ソフトボール日本代表がアジア大会で優勝'))

    def test_politics_exclude(self):
        ex = app._KEYWORD_EXCLUDE['政治']
        self.assertTrue(ex.search('国会議員野球大会で優勝'))
        self.assertFalse(ex.search('比例定数31削減法案、採決先送り'))


class EnvHoursTest(unittest.TestCase):
    def test_invalid_values_fall_back(self):
        os.environ['X_HOURS'] = 'abc'
        self.assertEqual(app._env_hours('X_HOURS', 72), 72)
        os.environ['X_HOURS'] = '-5'
        self.assertEqual(app._env_hours('X_HOURS', 72), 72)
        os.environ['X_HOURS'] = '24'
        self.assertEqual(app._env_hours('X_HOURS', 72), 24)
        del os.environ['X_HOURS']


class FeedsConfigTest(unittest.TestCase):
    def test_no_stale_nhk_mirror(self):
        """凍結された旧NHKミラー（www3）を再び使わない"""
        for cat, sources in app.FEEDS.items():
            for name, url in sources:
                self.assertNotIn('www3.nhk.or.jp', url, f'{cat}/{name}')

    def test_keyword_feeds_exist(self):
        names = {(c, n) for c, s in app.FEEDS.items() for n, _ in s}
        for key in app._KEYWORD_FEEDS:
            self.assertIn(key, names)


if __name__ == '__main__':
    unittest.main()
