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

    def test_format_matches_client_js(self):
        """NEWバッジ/相対時刻の JS は art-time の文字列をこの正規表現で完全一致パースする"""
        import re
        e = {'updated_parsed': _tm(1_800_000_000)}
        self.assertRegex(app.fmt_published(e), re.compile(r'^\d{4}/\d{2}/\d{2}\(\w+\) \d{2}:\d{2}$'))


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


class SafeLinkTest(unittest.TestCase):
    def test_http_and_https_pass(self):
        self.assertEqual(app.safe_link('https://a.jp/x'), 'https://a.jp/x')
        self.assertEqual(app.safe_link('http://a.jp/x'), 'http://a.jp/x')

    def test_dangerous_schemes_blocked(self):
        for bad in ('javascript:alert(1)', ' JavaScript:alert(1)', 'data:text/html,x', 'vbscript:x', '', None):
            self.assertEqual(app.safe_link(bad), '#', bad)


class DiversifyTest(unittest.TestCase):
    def _arts(self, sources):
        # 先頭ほど新しい（降順ソート済み）
        return [{'source': s, 'ts': 100 - i, 'title': f'{s}{i}'} for i, s in enumerate(sources)]

    def test_caps_same_source_in_top(self):
        arts = self._arts(['A', 'A', 'A', 'A', 'B', 'C', 'B', 'D', 'E', 'A'])
        out = app.diversify(arts, top_n=7, per_source=2)
        top = [a['source'] for a in out[:7]]
        self.assertEqual(out[0]['title'], 'A0')          # 先頭＝最新は維持
        self.assertLessEqual(top.count('A'), 2)
        self.assertEqual(len(out), len(arts))            # 捨てない
        ts_top = [a['ts'] for a in out[:7]]
        self.assertEqual(ts_top, sorted(ts_top, reverse=True))   # 上位内は新しい順

    def test_fills_when_only_one_source(self):
        arts = self._arts(['A'] * 5)
        out = app.diversify(arts, top_n=7, per_source=2)
        self.assertEqual([a['title'] for a in out], [a['title'] for a in arts])


class TemplateInjectionTest(unittest.TestCase):
    """RSS 由来のリンクが JS として実行されないこと（onclick 埋め込みの撤去・スキーム無害化）"""

    def setUp(self):
        self._saved = (app._cache, app._cache_ts, app._enqueue_missing_ogp, app._prefetch_ogp)
        app._enqueue_missing_ogp = lambda *a, **k: None   # ネットワークに出ない
        app._prefetch_ogp = lambda *a, **k: None
        now = time.time()
        evil = "https://evil.example/a');alert(1);('"
        arts = [{'title': 't', 'link': evil, 'summary': '', 'published': '2026/01/01(Thu) 00:00',
                 'ts': now - 60, 'source': 'X', 'image': ''},
                {'title': 'u', 'link': app.safe_link('javascript:alert(2)'), 'summary': '',
                 'published': '2026/01/01(Thu) 00:00', 'ts': now - 120, 'source': 'Y', 'image': ''}]
        app._cache = {c: list(arts) for c in app.FEEDS}
        app._cache_ts = now

    def tearDown(self):
        app._cache, app._cache_ts, app._enqueue_missing_ogp, app._prefetch_ogp = self._saved

    def test_no_inline_handlers_with_links(self):
        html = app.app.test_client().get('/').get_data(as_text=True)
        self.assertNotIn('onclick=', html)
        self.assertNotIn('javascript:alert', html)
        self.assertIn('data-href="https://evil.example/a&#39;);alert(1);(&#39;"', html)


if __name__ == '__main__':
    unittest.main()
