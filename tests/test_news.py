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
        # 災害の速報は「政府」「官邸」を含んでも政治欄に入れない（2026-12-18 の実例）
        self.assertTrue(ex.search('【速報】政府が官邸連絡室を設置 北海道・別海町で最大震度5強の強い地震'))
        self.assertFalse(ex.search('高市首相、原潜導入の結論は「予断せず検討に着手」　安保3文書'))


def _art(title, source='S', link=None):
    return {'title': title, 'source': source, 'link': link or f'https://ex.jp/{abs(hash(title))}'}


# 2026-12-18 の実データから抜粋（北海道の震度5強・ドゥテルテ氏罷免・ファミマ情報漏えい ほか）
_REAL_TITLES = [
    'ファミマ印刷情報漏えいか　最大36万件、不正アクセス(共同通信)',
    'ファミマ不正アクセスで情報36万件流出か(共同通信)',
    'フィリピンのドゥテルテ副大統領、罷免され公職追放　2028年大統領選に出られず(BBC News)',
    'フィリピンのドゥテルテ副大統領、罷免され公職追放　2028年大統領選に出られず',
    'サラ・ドゥテルテ氏の解任はフィリピン政治にとって何を意味するのか',
    '【各地の情報】北海道東部で震度5強 ライフライン・各市町村の情報 これまで大きな被害なし',
    '【北海道根室地方で震度5強】午後10時40分時点 目立った被害の情報はなし 根室市役所',
    '【速報中】北海道・別海町で震度5強(テレビ朝日系（ANN）)',
    '【速報】北海道で震度5強の地震　北海道・泊原発　宮城県・女川原発　異常なし',
    'FRB政策、米国経済、AIの影響に関するゴールドマンのカプラン',
    '米国、AIサプライチェーンの混乱を警告する',
    '大阪 公園の池から人骨 去年発見の遺体とDNA型一致',
    '避難所の“TKBB” 48時間で一定の環境を確保 防災庁が目標公表',
]


class TitleSimilarityTest(unittest.TestCase):
    def setUp(self):
        self.idf = app.build_title_idf({'x': [_art(t) for t in _REAL_TITLES]})
        self.g = {t: app.title_grams(t) for t in _REAL_TITLES}

    def sim(self, i, j):
        return app.title_similarity(self.g[_REAL_TITLES[i]], self.g[_REAL_TITLES[j]], self.idf)

    def test_tokens_drop_tags_source_and_kana(self):
        g = app.title_grams('【速報】北海道で震度5強(テレビ朝日系（ANN）)')
        self.assertIn('震度', g)
        self.assertNotIn('速報', g)                 # 定型タグは除く
        self.assertFalse({'ann', 'テレ'} & g)       # 末尾の配信元（入れ子の括弧も）は除く
        self.assertIn('google', app.title_grams('Googleが発表'))   # 英字は1語

    def test_same_story_is_similar(self):
        self.assertGreaterEqual(self.sim(0, 1), app.TITLE_FOLD_SIM)   # 他社の同じ記事
        self.assertGreaterEqual(self.sim(2, 3), app.TITLE_CROSS_SIM)  # 配信元だけ違う同じ記事

    def test_different_angle_is_not_folded(self):
        self.assertLess(self.sim(2, 4), app.TITLE_FOLD_SIM)   # 同じ出来事でも解説記事は残す
        self.assertLess(self.sim(9, 10), app.TITLE_FOLD_SIM)

    def test_event_groups(self):
        ids = app.event_groups([_art(t) for t in _REAL_TITLES])
        self.assertEqual(len({ids[i] for i in (5, 6, 7, 8)}), 1)   # 地震の続報群は1イベント
        self.assertEqual(ids[2], ids[4])                            # 罷免の速報と解説も同じイベント
        self.assertNotEqual(ids[9], ids[10])                        # 「米国」「AI」が共通なだけ → 別
        self.assertNotEqual(ids[5], ids[12])                        # 防災の話題でも地震速報とは別


class FoldDuplicatesTest(unittest.TestCase):
    def test_fold_keeps_first_and_lists_related(self):
        arts = [_art(_REAL_TITLES[0], 'Yahoo'), _art(_REAL_TITLES[11]), _art(_REAL_TITLES[1], '共同')]
        idf = app.build_title_idf({'x': arts})
        out = app.fold_duplicates(arts, idf)
        self.assertEqual([a['title'] for a in out], [_REAL_TITLES[0], _REAL_TITLES[11]])
        self.assertEqual(out[0]['related'][0]['title'], _REAL_TITLES[1])
        self.assertEqual(out[0]['related'][0]['source'], '共同')
        self.assertNotIn('related', arts[0])   # 元の dict は変更しない（キャッシュ共有のため）

    def test_cross_category_drops_near_identical_title(self):
        res = {'国際': [_art(_REAL_TITLES[2], 'Yahoo')], '主要': [_art(_REAL_TITLES[3], 'BBC')]}
        idf = app.build_title_idf(res)
        out = app.dedupe_across_categories(res, idf)
        self.assertEqual(len(out['国際']), 1)
        self.assertEqual(out['主要'], [])
        # idf を渡さなければ従来どおりリンク一致のみ
        self.assertEqual(len(app.dedupe_across_categories(res)['主要']), 1)

    def test_same_category_duplicates_are_folded_not_dropped(self):
        res = {'国際': [_art(_REAL_TITLES[2], 'Yahoo'), _art(_REAL_TITLES[3], 'BBC')]}
        idf = app.build_title_idf(res)
        out = app.dedupe_across_categories(res, idf)
        self.assertEqual(len(out['国際']), 2)   # 横断の重複排除では消さず、fold_duplicates で畳む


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


class StaticModeTest(TemplateInjectionTest):
    """静的生成（build_static.py）用の描画：サーバー前提の機能が残っていないこと"""

    def setUp(self):
        super().setUp()
        app.app.config['STATIC_MODE'] = True

    def tearDown(self):
        app.app.config.pop('STATIC_MODE', None)
        super().tearDown()

    def test_static_page_has_no_server_endpoints(self):
        html = app.app.test_client().get('/').get_data(as_text=True)
        self.assertNotIn('<form', html)                       # /refresh への POST は静的版では不可
        self.assertIn('if (false && pending()', html)         # /api/ogp のポーリング停止
        self.assertIn('href="manifest.json"', html)           # サブパス配信でも解決できる相対パス
        self.assertIn('id="stale-notice"', html)              # ビルド停止の警告

    def test_dynamic_page_keeps_refresh(self):
        app.app.config['STATIC_MODE'] = False
        html = app.app.test_client().get('/').get_data(as_text=True)
        self.assertIn('action="/refresh"', html)
        self.assertNotIn('id="stale-notice"', html)

    def test_manifest_start_url_relative(self):
        self.assertEqual(app.app.test_client().get('/manifest.json').get_json()['start_url'], './')


class TranslateFailureTest(unittest.TestCase):
    """翻訳失敗（429 等）を原文でキャッシュしない＝次回のビルドで再翻訳される"""

    def test_failure_not_cached(self):
        import urllib.request as ur
        saved = (ur.urlopen, app.time.sleep)
        def boom(*a, **k):
            raise app.urllib.error.HTTPError('u', 429, 'Too Many Requests', {}, None)
        ur.urlopen, app.time.sleep = boom, (lambda *_: None)
        try:
            out = app._translate_lines(['zzz untranslated test line'])
        finally:
            ur.urlopen, app.time.sleep = saved
        self.assertEqual(out, ['zzz untranslated test line'])
        self.assertNotIn('zzz untranslated test line', app._trans_cache)


class GeminiFallbackTest(unittest.TestCase):
    """上位モデルのタイムアウトでテンプレートに落ちず、次のモデルへ退避する"""

    def test_timeout_falls_back_to_next_model(self):
        import io, urllib.request as ur
        saved = (ur.urlopen, app.GEMINI_KEY, app._ai_last_model)
        tried = []
        def fake(req, timeout=None):
            model = req.full_url.split('/models/')[1].split(':')[0]
            tried.append(model)
            if len(tried) == 1:
                raise TimeoutError('The read operation timed out')
            body = app.json.dumps({'candidates': [{'content': {'parts': [{'text': 'OK'}]}}]}).encode()
            return io.BytesIO(body)   # BytesIO は with 文と read() に対応
        ur.urlopen, app.GEMINI_KEY = fake, 'dummy'
        try:
            out = app._call_claude('p', models=['m-primary', 'm-lite'])
        finally:
            ur.urlopen, app.GEMINI_KEY, model_before = saved[0], saved[1], app._ai_last_model
            app._ai_last_model = saved[2]
            app._ai_model_errors.pop('m-primary', None)
        self.assertEqual(out, 'OK')
        self.assertEqual(tried, ['m-primary', 'm-lite'])
        self.assertEqual(model_before, 'm-lite')


class GeminiServerErrorFallbackTest(unittest.TestCase):
    """Google 側の一時障害（503 等）でもテンプレートに落ちず次のモデルへ。401 等の恒久エラーは即中止"""

    def _run(self, first_error_code):
        import io, urllib.request as ur
        saved = (ur.urlopen, app.GEMINI_KEY, app._ai_last_model)
        tried = []
        def fake(req, timeout=None):
            tried.append(req.full_url.split('/models/')[1].split(':')[0])
            if len(tried) == 1:
                raise app.urllib.error.HTTPError(req.full_url, first_error_code, 'err', {},
                                                 io.BytesIO(b'{"error":{"status":"X","message":"m"}}'))
            return io.BytesIO(app.json.dumps({'candidates': [{'content': {'parts': [{'text': 'OK'}]}}]}).encode())
        ur.urlopen, app.GEMINI_KEY = fake, 'dummy'
        try:
            return app._call_claude('p', models=['m-primary', 'm-lite']), tried
        finally:
            ur.urlopen, app.GEMINI_KEY, app._ai_last_model = saved
            app._ai_model_errors.pop('m-primary', None)

    def test_503_falls_back(self):
        self.assertEqual(self._run(503), ('OK', ['m-primary', 'm-lite']))

    def test_500_falls_back(self):
        self.assertEqual(self._run(500), ('OK', ['m-primary', 'm-lite']))

    def test_401_stops(self):
        # キー不正は下位モデルでも同じ結果になるため試さない
        self.assertEqual(self._run(401), ('', ['m-primary']))


class GeminiTranslateTest(unittest.TestCase):
    """Google 翻訳に失敗した英語記事を Gemini で一括翻訳する"""

    def setUp(self):
        self._saved = (app._call_claude, app.GEMINI_KEY)
        app.GEMINI_KEY = 'dummy'
        self.calls = []

    def tearDown(self):
        app._call_claude, app.GEMINI_KEY = self._saved
        for k in ('Rates rise', 'Fed hikes rates.', 'Chips boom'):
            app._trans_cache.pop(k, None)

    def _result(self):
        return {'経済': [{'title': 'Rates rise', 'summary': 'Fed hikes rates.', 'ts': 2, 'source': 'Bloomberg',
                          '_needs_trans': True, '_src_name': 'Bloomberg'}],
                'IT・テック': [{'title': 'Chips boom', 'summary': '', 'ts': 1, 'source': 'The Verge',
                               '_needs_trans': True, '_src_name': 'The Verge'}]}

    def _stub(self, reply):
        def fake(prompt, max_tokens=300, models=None, record=True):
            self.calls.append((models, record))
            return reply
        app._call_claude = fake

    def test_translates_in_one_call(self):
        self._stub('```json\n["金利上昇", "FRBが利上げ。", "半導体ブーム"]\n```')
        r = self._result()
        app.translate_pending_with_gemini(r)
        self.assertEqual(len(self.calls), 1)                       # 1ビルド1コール
        self.assertEqual(self.calls[0], (app._TRANS_GEMINI_MODELS, False))   # 軽量モデル・/health に記録しない
        a = r['経済'][0]
        self.assertEqual((a['title'], a['summary'], a['source']), ('金利上昇', 'FRBが利上げ。', 'Bloomberg（翻訳）'))
        self.assertEqual(r['IT・テック'][0]['title'], '半導体ブーム')
        self.assertNotIn('_needs_trans', a)
        self.assertEqual(app._trans_cache['Rates rise'], '金利上昇')   # 次回ビルドへ引き継ぐ
        self.assertEqual(a['orig_title'], 'Rates rise')               # 原文の見出しを併記用に残す

    def test_count_mismatch_keeps_original(self):
        self._stub('["金利上昇"]')
        r = self._result()
        app.translate_pending_with_gemini(r)
        a = r['経済'][0]
        self.assertEqual((a['title'], a['source']), ('Rates rise', 'Bloomberg'))   # （翻訳）を付けない
        self.assertNotIn('_needs_trans', a)
        self.assertNotIn('Rates rise', app._trans_cache)

    def test_no_key_no_call(self):
        app.GEMINI_KEY = ''
        self._stub('[]')
        r = self._result()
        app.translate_pending_with_gemini(r)
        self.assertEqual(self.calls, [])
        self.assertEqual(r['経済'][0]['title'], 'Rates rise')


def _news_fixture():
    now = time.time()
    def art(t, src, i):
        return {'title': t, 'link': f'https://ex.jp/{src}/{i}', 'summary': t + 'の要約', 'source': src,
                'published': '2026/12/01(Tue) 09:00', 'ts': now - i * 60, 'image': ''}
    return {
        '政治': [art('首相が会見', '朝日', 1), art('国会で法案審議', '毎日', 2)],
        '経済': [art('日銀が利上げ', 'NHK経済', 3), art('円相場が急変', '東洋経済', 4)],
        '国際': [art('米中首脳会談', 'BBC', 5)],
        'IT・テック': [art('新型AIを発表', 'ITmedia', 6)],
        '文化・科学': [art('新元素を発見', 'sorae', 7)],
    }


class AiCandidatesTest(unittest.TestCase):
    def test_ids_and_prompt(self):
        c = app.build_ai_candidates(_news_fixture())
        self.assertIn('政1', c)
        self.assertIn('文1', c)                       # 文化・科学も材料に含める
        self.assertEqual(c['経2']['article']['title'], '円相場が急変')
        prompt = app.build_ai_prompt('12月1日(火)', c)
        self.assertIn('[政1] 首相が会見（朝日）', prompt)
        self.assertIn('リストに無い情報を補ったり', prompt)   # 根拠限定ルール
        self.assertIn('新しさや、カテゴリ内の並び順は判断基準にしない', prompt)


class AiParseTest(unittest.TestCase):
    def setUp(self):
        self.c = app.build_ai_candidates(_news_fixture())

    def test_maps_ids_to_articles(self):
        raw = ('```json\n{"overview":"概観です。","shasetsu":{"id":"経1","text":"論点です。"},'
               '"picks":[{"id":"政1","text":"a"},{"id":"国1","text":"b"},{"id":"IT1","text":"c"}]}\n```')
        r = app.parse_ai_response(raw, self.c)
        self.assertEqual(r['shasetsu']['article']['title'], '日銀が利上げ')
        self.assertEqual([p['category'] for p in r['picks']], ['政治', '国際', 'IT・テック'])

    def test_drops_invalid_duplicate_and_same_category(self):
        raw = ('{"overview":"x","shasetsu":{"id":"経1","text":"t"},'
               '"picks":[{"id":"経1","text":"同じ記事"},{"id":"ZZ9","text":"存在しない"},'
               '{"id":"[政1]","text":"括弧付きID"},{"id":"政2","text":"同カテゴリ"},{"id":"文1","text":"ok"}]}')
        r = app.parse_ai_response(raw, self.c)
        self.assertEqual([p['article']['title'] for p in r['picks']], ['首相が会見', '新元素を発見'])

    def test_invalid_shasetsu_id_is_none(self):
        r = app.parse_ai_response('{"overview":"x","shasetsu":{"id":"??","text":"t"},"picks":[]}', self.c)
        self.assertIsNone(r['shasetsu'])

    def test_empty_overview_raises(self):
        with self.assertRaises(ValueError):
            app.parse_ai_response('{"overview":"","picks":[]}', self.c)


class AiBatchFlowTest(unittest.TestCase):
    """Gemini 呼び出しを差し替えて、選ばれた記事が論点・ピックに結び付くことを確認"""

    def setUp(self):
        self._saved = (app.GEMINI_KEY, app._call_claude, dict(app._ai_batch_cache), app._ai_batch_ts,
                       app._save_ai_cache_to_disk)
        app.GEMINI_KEY = 'test'
        app._ai_batch_cache.clear()
        app._ai_batch_ts = 0.0
        app._save_ai_cache_to_disk = lambda: None
        app._call_claude = lambda prompt, max_tokens=0: (
            '{"overview":"概観。","shasetsu":{"id":"経1","text":"論点。"},'
            '"picks":[{"id":"国1","text":"x"},{"id":"文1","text":"y"},{"id":"政2","text":"z"}]}')

    def tearDown(self):
        (app.GEMINI_KEY, app._call_claude, cache, app._ai_batch_ts, app._save_ai_cache_to_disk) = self._saved
        app._ai_batch_cache.clear()
        app._ai_batch_cache.update(cache)

    def test_selected_article_is_attached(self):
        news = _news_fixture()
        r = app._refresh_ai_batch_locked(news, news['政治'][0])
        self.assertEqual(r['overview']['source'], 'gemini')
        self.assertEqual(r['shasetsu']['article']['title'], '日銀が利上げ')   # 先頭(最新)ではなくAIが選んだ記事
        self.assertEqual([p['article']['title'] for p in r['picks']], ['米中首脳会談', '新元素を発見', '国会で法案審議'])

    def test_api_failure_falls_back_with_article(self):
        app._call_claude = lambda prompt, max_tokens=0: ''
        news = _news_fixture()
        r = app._refresh_ai_batch_locked(news, news['政治'][0])
        self.assertEqual(r['overview']['source'], 'template_api_error')
        self.assertEqual(r['shasetsu']['article']['title'], '首相が会見')
        # 要約欄は汎用の定型文ではなく、実際の見出しを並べたダイジェスト
        self.assertIn('「日銀が利上げ」', r['overview']['summary'])
        self.assertIn('AI要約を生成できなかった', r['overview']['summary'])
        self.assertEqual(app._ai_last_fallback['source'], 'template_api_error')

    def test_parse_error_records_reason(self):
        app._call_claude = lambda prompt, max_tokens=0: 'これはJSONではない'
        news = _news_fixture()
        r = app._refresh_ai_batch_locked(news, news['政治'][0])
        self.assertEqual(r['overview']['source'], 'template_parse_error')
        self.assertTrue(app._ai_last_fallback['reason'])     # 例外の種類と内容が残る（/health で確認できる）
        self.assertIn('last_fallback', app.app.test_client().get('/health').get_json()['ai'])


class DigestSummaryTest(unittest.TestCase):
    def test_prefers_main_headlines_and_dedupes(self):
        news = {'主要': [{'title': 'A'}, {'title': 'A'}, {'title': 'B'}, {'title': 'C'}, {'title': 'D'}]}
        s = app._digest_summary(news)
        self.assertIn('「A」 ／ 「B」 ／ 「C」', s)
        self.assertNotIn('「D」', s)

    def test_empty(self):
        self.assertEqual(app._digest_summary({}), '新しい記事がありません。')


class OverviewFreshnessTest(unittest.TestCase):
    """要約がキャッシュ（最大4h）でも、下のカードは今の記事から作り、要約の時点を注記する"""

    def setUp(self):
        self._saved = (app._cache, app._cache_ts, app._enqueue_missing_ogp, app._prefetch_ogp,
                       app._ai_batch_cache, app._ai_batch_ts)
        app._enqueue_missing_ogp = lambda *a, **k: None
        app._prefetch_ogp = lambda *a, **k: None
        now = time.time()
        app._cache = {c: [] for c in app.FEEDS}
        app._cache['経済'] = [{'title': '今の経済ニュース', 'link': 'https://ex.jp/now', 'summary': '',
                              'published': '2026/12/18(Fri) 09:00', 'ts': now - 60, 'source': 'X', 'image': ''}]
        app._cache_ts = now
        old_art = {'title': '4時間前の古い見出し', 'link': 'https://ex.jp/old', 'source': 'Y'}
        app._ai_batch_cache = {
            'overview': {'summary': 'AIの概観。', 'themes': [], 'source': 'gemini',
                         'highlights': [{'category': '経済', 'emoji': '💹', 'color': '#000', 'article': old_art}]},
            'shasetsu': {'text': '論点。', 'label': 'AIによる分析', 'article': old_art},
            'picks': [],
            'meta': {'model': 'm', 'generated_at': int(now - 3 * 3600)},
        }
        app._ai_batch_ts = now   # キャッシュは有効

    def tearDown(self):
        (app._cache, app._cache_ts, app._enqueue_missing_ogp, app._prefetch_ogp,
         app._ai_batch_cache, app._ai_batch_ts) = self._saved

    def test_cards_use_current_articles_and_note_is_shown(self):
        html = app.app.test_client().get('/').get_data(as_text=True)
        overview = html.split('id="top"')[1].split('id="shuyo"')[0]
        self.assertIn('今の経済ニュース', overview)
        self.assertNotIn('4時間前の古い見出し', overview)
        self.assertIn('時点の記事にもとづきます', overview)
        self.assertIn('生成</span>', overview)


class DiversifyEventTest(unittest.TestCase):
    def test_event_and_source_caps_hold_together(self):
        quake = [_art(t, f'src{i}') for i, t in enumerate(_REAL_TITLES[5:9])]   # 地震4本（ソースは別々）
        others = [_art(_REAL_TITLES[11], 'A'), _art(_REAL_TITLES[12], 'A'), _art(_REAL_TITLES[0], 'A'),
                  _art(_REAL_TITLES[2], 'B'), _art(_REAL_TITLES[9], 'C'), _art(_REAL_TITLES[10], 'D')]
        arts = quake + others
        out = app.diversify(arts, top_n=7, per_source=2, events=app.event_groups(arts))
        top = [a['title'] for a in out[:7]]
        self.assertEqual(sum(t in _REAL_TITLES[5:9] for t in top), 2)   # 地震は上位7件で2本まで
        self.assertEqual(sum(a['source'] == 'A' for a in out[:7]), 2)  # ソース上限も同時に守る
        self.assertEqual(out[0]['title'], _REAL_TITLES[5])              # 先頭（最新）はそのまま
        self.assertEqual(len(out), len(arts))                           # 捨てない

    def test_fill_when_only_one_event(self):
        arts = [_art(t, f'src{i}') for i, t in enumerate(_REAL_TITLES[5:9])]
        out = app.diversify(arts, top_n=7, per_source=2, events=app.event_groups(arts))
        self.assertEqual(len(out), 4)   # 他の話題が無ければ上限を超えても詰める


class RelatedTemplateTest(unittest.TestCase):
    """畳んだ関連記事が「他N件の関連記事」として表示される"""

    def setUp(self):
        self._saved = (app._cache, app._cache_ts, app._enqueue_missing_ogp, app._prefetch_ogp)
        app._enqueue_missing_ogp = lambda *a, **k: None
        app._prefetch_ogp = lambda *a, **k: None
        now = time.time()
        rep = {'title': '代表記事', 'link': 'https://ex.jp/rep', 'summary': '', 'published': '2026/01/01(Thu) 00:00',
               'ts': now - 60, 'source': 'X', 'image': '',
               'related': [{'title': '同じ記事の他社版', 'link': 'https://ex.jp/rel', 'source': '共同'}]}
        app._cache = {c: [rep] for c in app.FEEDS}
        app._cache_ts = now

    def tearDown(self):
        app._cache, app._cache_ts, app._enqueue_missing_ogp, app._prefetch_ogp = self._saved

    def test_related_is_rendered(self):
        html = app.app.test_client().get('/').get_data(as_text=True)
        self.assertIn('他1件の関連記事', html)
        self.assertIn('href="https://ex.jp/rel"', html)


class LeadScoreTest(unittest.TestCase):
    """カテゴリ先頭は「最新」ではなく重要度スコアで選ぶ"""

    def test_source_trust(self):
        self.assertEqual(app.source_trust({'source': 'NHK政治', 'title': 'x'}), 1.0)
        # Yahoo! は見出し末尾の配信元で判定
        self.assertEqual(app.source_trust({'source': 'Yahoo! 経済', 'title': '米経常赤字39％増(共同通信)'}), 1.0)
        self.assertEqual(app.source_trust({'source': 'Yahoo! 国際', 'title': '巨大ヘビ(ニューズウィーク日本版)'}), 0.6)
        self.assertEqual(app.source_trust({'source': 'Yahoo! 国内', 'title': '配信元なし'}), 0.7)
        # 専門メディアは自分の分野では一次情報源
        self.assertEqual(app.source_trust({'source': 'ITmedia', 'title': 'x'}, '経済'), 0.6)
        self.assertEqual(app.source_trust({'source': 'ITmedia', 'title': 'x'}, 'IT・テック'), 1.0)

    def test_title_specificity(self):
        concrete = app.title_specificity('ファミマ印刷情報漏えいか　最大36万件、不正アクセス(共同通信)')
        vague = app.title_specificity('スナップスペックは悲惨だ')
        self.assertGreater(concrete, 0.8)
        self.assertLess(vague, 0.4)
        self.assertLess(app.title_specificity('民家に侵入しようとした巨大ヘビ...まさかの事態に'), 0.5)

    def test_pick_lead_prefers_important_over_newest(self):
        now = 1_000_000.0
        arts = [
            {'title': 'スナップスペックは悲惨だ', 'source': 'The Verge（翻訳）', 'ts': now - 60, 'link': 'a'},
            {'title': '鴻海がNVIDIA製半導体の横流し疑いで子会社の従業員全員を解雇', 'source': 'GIGAZINE',
             'ts': now - 3600, 'link': 'b'},
            {'title': '新型スマホを発表', 'source': 'ITmedia', 'ts': now - 7200, 'link': 'c'},
        ]
        out, info = app.pick_lead(arts, {}, now, 'IT・テック')
        self.assertEqual([a['link'] for a in out], ['b', 'a', 'c'])   # 先頭だけ入れ替え、他は新しい順のまま
        self.assertEqual(info['title'], arts[1]['title'])
        self.assertIn('trust', info)

    def test_coverage_boosts_big_story(self):
        now = 1_000_000.0
        quake = {'title': '北海道で震度5強　津波の心配なし', 'source': 'NHK', 'ts': now - 3 * 3600, 'link': 'q'}
        small = {'title': '県議会で予算案を可決　総額120億円', 'source': 'NHK', 'ts': now - 60, 'link': 's'}
        others = [{'title': f'北海道で震度5強　被害状況{i}', 'source': 'X', 'ts': now, 'link': f'o{i}'} for i in range(5)]
        cov = app.coverage_counts({'主要': [small, quake], '国内・社会': others})
        self.assertEqual(cov[id(quake)], 5)
        out, _ = app.pick_lead([small, quake], cov, now, '主要')
        self.assertEqual(out[0]['link'], 'q')   # 3時間前でも、多くの社が報じている出来事を先頭に

    def test_too_old_does_not_win(self):
        now = 1_000_000.0
        old = {'title': '日銀が1.5%に利上げ　17年ぶり水準', 'source': 'NHK経済', 'ts': now - 30 * 3600, 'link': 'old'}
        new = {'title': '大手銀行が預金金利を0.3%に引き上げ', 'source': 'NHK経済', 'ts': now - 600, 'link': 'new'}
        out, _ = app.pick_lead([new, old], {}, now, '経済')
        self.assertEqual(out[0]['link'], 'new')

    def test_single_article_untouched(self):
        self.assertEqual(app.pick_lead([{'title': 'x'}], {}, 0.0), ([{'title': 'x'}], None))


class OrigTitleTemplateTest(unittest.TestCase):
    def setUp(self):
        self._saved = (app._cache, app._cache_ts, app._enqueue_missing_ogp, app._prefetch_ogp)
        app._enqueue_missing_ogp = lambda *a, **k: None
        app._prefetch_ogp = lambda *a, **k: None
        now = time.time()
        art = {'title': 'スナップスペックは悲惨だ', 'orig_title': 'The Snap Specs are a disaster',
               'link': 'https://ex.jp/v', 'summary': '', 'published': '2026/01/01(Thu) 00:00',
               'ts': now - 60, 'source': 'The Verge（翻訳）', 'image': ''}
        app._cache = {c: [art] for c in app.FEEDS}
        app._cache_ts = now

    def tearDown(self):
        app._cache, app._cache_ts, app._enqueue_missing_ogp, app._prefetch_ogp = self._saved

    def test_original_title_shown(self):
        html = app.app.test_client().get('/').get_data(as_text=True)
        self.assertIn('<div class="art-orig" lang="en">The Snap Specs are a disaster</div>', html)
        self.assertIn('lead', app.app.test_client().get('/health').get_json())


class MorningEditionTest(unittest.TestCase):
    """朝刊版：毎朝 6:30 以降の最初のビルドで確定し、以後は「朝刊以降の速報」枠だけ更新する"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        saved_tmpdir = os.environ.get('TMPDIR')
        os.environ['BUILD_CACHE_DIR'] = os.path.join(cls.tmp.name, 'cache')
        os.environ['BUILD_OUT_DIR'] = os.path.join(cls.tmp.name, 'dist')
        import build_static   # import 時に TMPDIR を書き換えるので元に戻す
        os.environ['TMPDIR'] = saved_tmpdir
        cls.bs = build_static

    @classmethod
    def tearDownClass(cls):
        os.environ.pop('BUILD_CACHE_DIR', None)
        os.environ.pop('BUILD_OUT_DIR', None)
        cls.tmp.cleanup()

    def setUp(self):
        from datetime import datetime
        self.dt = lambda h, m, d=19: datetime(2026, 12, d, h, m, tzinfo=app.JST)
        self._saved = (app._cache, app._cache_ts, app._enqueue_missing_ogp, app._prefetch_ogp,
                       dict(app.app.config))
        app._enqueue_missing_ogp = lambda *a, **k: None
        app._prefetch_ogp = lambda *a, **k: None
        app.app.config['STATIC_MODE'] = True
        os.makedirs(self.bs.OUT_DIR, exist_ok=True)
        for f in (self.bs.MORNING_HTML, self.bs.MORNING_META, os.path.join(self.bs.OUT_DIR, 'morning.html')):
            if os.path.exists(f):
                os.remove(f)

    def tearDown(self):
        app._cache, app._cache_ts, app._enqueue_missing_ogp, app._prefetch_ogp, cfg = self._saved
        app.app.config.clear()
        app.app.config.update(cfg)

    def _set_news(self, titles, ts):
        arts = [{'title': t, 'link': f'https://ex.jp/{i}-{int(ts)}', 'summary': '', 'published': '2026/12/19(Sat) 06:00',
                 'ts': ts, 'source': 'NHK', 'image': ''} for i, t in enumerate(titles)]
        app._cache = {c: list(arts) for c in app.FEEDS}
        app._cache_ts = time.time()
        return app._cache

    def test_is_morning_build(self):
        self.assertFalse(self.bs.is_morning_build(self.dt(6, 29), {}))              # 確定時刻前
        self.assertTrue(self.bs.is_morning_build(self.dt(6, 31), {}))
        self.assertTrue(self.bs.is_morning_build(self.dt(9, 0), {'date': '2026-12-18'}))   # 前日の朝刊しか無い
        self.assertFalse(self.bs.is_morning_build(self.dt(9, 0), {'date': '2026-12-19'}))  # 今日はもう確定済み

    def test_breaking_lists_only_new_articles_escaped(self):
        morning = {'ts': 1000.0, 'links': ['https://ex.jp/old']}
        news = {'主要': [
            {'title': '<script>x</script>新着', 'link': 'https://ex.jp/new', 'source': 'NHK', 'ts': 2000.0},
            {'title': '朝刊に載った記事', 'link': 'https://ex.jp/old', 'source': 'NHK', 'ts': 2000.0},
            {'title': '朝刊より前の記事', 'link': 'https://ex.jp/before', 'source': 'NHK', 'ts': 500.0},
        ], '経済': [{'title': '<script>x</script>新着', 'link': 'https://ex.jp/new', 'source': 'NHK', 'ts': 2000.0}]}
        html = self.bs.breaking_html(news, morning, self.dt(12, 0))
        self.assertEqual(html.count('<li>'), 1)                 # 朝刊掲載済み・朝刊前・重複は除く
        self.assertIn('&lt;script&gt;', html)                   # RSS 由来の文字列はエスケープ
        self.assertTrue(html.startswith('<!--BREAKING:START-->') and html.endswith('<!--BREAKING:END-->'))
        empty = self.bs.breaking_html({}, morning, self.dt(12, 0))
        self.assertIn('まだありません', empty)

    def test_fixed_once_then_only_breaking_updates(self):
        client = app.app.test_client()
        t0 = time.time()
        news = self._set_news(['朝の記事A', '朝の記事B'], t0 - 600)
        info = self.bs.build_editions(client, news, self.dt(6, 34))
        self.assertEqual(info['label'], '12/19 6:34')
        with open(os.path.join(self.bs.OUT_DIR, 'morning.html'), encoding='utf-8') as f:
            m1 = f.read()
        self.assertIn('朝刊版 12/19 6:34 確定', m1)
        self.assertNotIn('stale-notice', m1)                     # 朝刊版は「更新停止」警告を出さない

        # 昼のビルド：記事が入れ替わっても朝刊版の紙面はそのまま、速報枠にだけ新着が出る
        news = self._set_news(['昼の新着ニュース'], time.time() + 60)
        info = self.bs.build_editions(client, news, self.dt(12, 0))
        self.assertEqual(info['label'], '12/19 6:34')
        with open(os.path.join(self.bs.OUT_DIR, 'morning.html'), encoding='utf-8') as f:
            m2 = f.read()
        body = m2.split('<!--BREAKING:END-->')[1]
        self.assertIn('朝の記事A', body)
        self.assertNotIn('昼の新着ニュース', body)
        self.assertIn('昼の新着ニュース', m2.split('<!--BREAKING:END-->')[0])
        with open(os.path.join(self.bs.OUT_DIR, 'index.html'), encoding='utf-8') as f:
            latest = f.read()
        self.assertIn('昼の新着ニュース', latest)
        self.assertIn('href="morning.html"', latest)            # 最新版から朝刊版へ切り替えられる
        self.assertIn('stale-notice', latest)

    def test_morning_refreshes_old_ai_summary_and_restores_on_failure(self):
        client = app.app.test_client()
        saved = (app.GEMINI_KEY, app._call_claude, app._ai_batch_cache, app._ai_batch_ts, app._save_ai_cache_to_disk)
        try:
            app.GEMINI_KEY = 'test'
            app._save_ai_cache_to_disk = lambda: None
            app._call_claude = lambda *a, **k: ''   # 再生成は失敗する
            news = self._set_news(['朝の記事A'], time.time() - 60)
            old = {'overview': {'summary': '4時の古いAI要約。', 'themes': [], 'source': 'gemini', 'highlights': []},
                   'shasetsu': {'text': 'x', 'label': 'AIによる分析', 'article': None}, 'picks': [],
                   'meta': {'model': 'm', 'generated_at': int(time.time() - 3 * 3600)}}
            app._ai_batch_cache, app._ai_batch_ts = old, time.time() - 3 * 3600
            self.bs.build_editions(client, news, self.dt(6, 31))
            with open(os.path.join(self.bs.OUT_DIR, 'morning.html'), encoding='utf-8') as f:
                m = f.read()
            self.assertIn('4時の古いAI要約。', m)            # 失敗時は見出しの羅列ではなく前回のAI要約で確定
            self.assertIn('下の紙面は 12/19 6:31 確定のまま', m)   # 速報枠だけ随時更新と明示
        finally:
            (app.GEMINI_KEY, app._call_claude, app._ai_batch_cache, app._ai_batch_ts,
             app._save_ai_cache_to_disk) = saved

    def _build_as_new_process(self, age_sec):
        """本番と同じく、メモリは空・前回の要約はディスクにだけある状態から朝刊を確定する。
        戻り値：(朝刊版の HTML, Gemini の呼び出し回数)"""
        import json
        saved = (app.GEMINI_KEY, app._call_claude, app._ai_batch_cache, app._ai_batch_ts, app._AI_CACHE_FILE)
        calls = []

        def fake_gemini(*a, **k):
            calls.append(1)
            return json.dumps({'overview': '朝刊用に作り直した要約。', 'shasetsu': None, 'picks': []}, ensure_ascii=False)
        try:
            app.GEMINI_KEY = 'test'
            app._call_claude = fake_gemini
            app._AI_CACHE_FILE = os.path.join(self.tmp.name, 'ai_cache_new_process.json')
            ts = time.time() - age_sec
            old = {'overview': {'summary': '前回ビルドのAI要約。', 'themes': [], 'source': 'gemini', 'highlights': []},
                   'shasetsu': {'text': 'x', 'label': 'AIによる分析', 'article': None}, 'picks': [],
                   'meta': {'model': 'm', 'generated_at': int(ts)}}
            with open(app._AI_CACHE_FILE, 'w', encoding='utf-8') as f:
                json.dump({'ts': ts, 'data': old}, f, ensure_ascii=False)
            app._ai_batch_cache, app._ai_batch_ts = {}, 0.0
            news = self._set_news(['朝の記事A'], time.time() - 60)
            self.bs.restore_caches()
            self.bs.build_editions(app.app.test_client(), news, self.dt(6, 31))
            with open(os.path.join(self.bs.OUT_DIR, 'morning.html'), encoding='utf-8') as f:
                return f.read(), len(calls)
        finally:
            (app.GEMINI_KEY, app._call_claude, app._ai_batch_cache, app._ai_batch_ts, app._AI_CACHE_FILE) = saved

    def test_new_process_refreshes_old_ai_summary(self):
        html, calls = self._build_as_new_process(2 * 3600)
        self.assertEqual(calls, 1)
        self.assertIn('朝刊用に作り直した要約。', html)
        self.assertNotIn('前回ビルドのAI要約。', html)

    def test_new_process_keeps_recent_ai_summary(self):
        html, calls = self._build_as_new_process(10 * 60)
        self.assertEqual(calls, 0)                       # 1時間以内の要約は作り直さない（無料枠の節約）
        self.assertIn('前回ビルドのAI要約。', html)

    def test_no_morning_yet(self):
        client = app.app.test_client()
        news = self._set_news(['深夜の記事'], time.time())
        info = self.bs.build_editions(client, news, self.dt(3, 0))
        self.assertIsNone(info['label'])
        self.assertFalse(os.path.exists(os.path.join(self.bs.OUT_DIR, 'morning.html')))
        with open(os.path.join(self.bs.OUT_DIR, 'index.html'), encoding='utf-8') as f:
            self.assertNotIn('href="morning.html"', f.read())


class InterestTest(unittest.TestCase):
    """関心テーマのバッジと「あなた向け」枠（interests.json の実設定で判定）"""

    def m(self, title, cat='国際'):
        return app.match_interest(title, cat)

    def test_matches_real_headlines(self):
        self.assertEqual(self.m('ウクライナがクリミア橋に再攻撃、交通が遮断'), '欧州・国際')
        self.assertEqual(self.m('今日の歴史（12月19日）(聯合ニュース)', '国際'), '歴史')
        self.assertEqual(self.m('新海誠監督の新作アニメ映画 タイトルは「窓」', '文化・科学'), 'アニメ・音楽')
        self.assertEqual(self.m('NHK紅白歌合戦の曲目発表　昭和の名曲も', '文化・科学'), 'アニメ・音楽')   # 上のテーマが優先
        self.assertEqual(self.m('17日の米国株は大幅続伸、エヌビディア12%近く上昇しAI関連に買い', '経済'), '投資・経済')
        self.assertEqual(self.m('OpenAIの報告書で判明、ヘビーユーザーが電力消費を押し上げ', 'IT・テック'), 'テクノロジー')

    def test_false_positives_are_avoided(self):
        self.assertEqual(self.m('日経平均が史上最高値', '経済'), '投資・経済')             # 「史上」で歴史にしない
        self.assertEqual(self.m('ドル円、過去最大の値動き', '国際'), '')
        self.assertEqual(self.m('日清オイリオ、北米と欧州に約370億円で子会社化', '経済'), '')   # 欧州は国際・政治のみ
        self.assertEqual(self.m('イギリスの研究でわかった受精の主役', '経済'), '')
        self.assertEqual(self.m('《りくりゅう》結婚＆紅白出演への反応', '経済'), '')        # 芸能ゴシップは除外
        self.assertEqual(self.m('【ライブ予定】北海道で震度5強 気象庁が会見', '主要'), '')
        self.assertEqual(self.m('AIRDO が増便', 'IT・テック'), '')                         # 英字は語単位（AIRDO≠AI）
        self.assertEqual(self.m('(テレビ朝日系（ANN）)', '主要'), '')

    def test_missing_file_disables_feature(self):
        self.assertEqual(app.load_interests(os.path.join(tempfile.gettempdir(), 'no-such-interests.json')), [])

    def _news(self, now):
        def a(title, link, cat_interest, ts_ago=600, source='NHK'):
            return {'title': title, 'link': link, 'source': source, 'ts': now - ts_ago, 'interest': cat_interest}
        return {
            '国際': [a('先頭のウクライナ記事', 'L0', '欧州・国際'), a('ウクライナ和平案', 'u1', '欧州・国際'),
                     a('ドイツ極右政党の禁止論', 'u2', '欧州・国際'), a('無関係な記事', 'x', '')],
            'IT・テック': [a('先頭の記事', 'L1', ''), a('国産LLMを公開　性能は2倍', 't1', 'テクノロジー'),
                          a('2日前の半導体記事', 'old', 'テクノロジー', ts_ago=48 * 3600)],
            '経済': [a('先頭', 'L2', ''), a('日銀が利上げ　1.5%に', 'e1', '投資・経済'),
                     a('日経平均が反落', 'e2', '投資・経済')],
            '文化・科学': [a('先頭', 'L3', ''), a('新作アニメ映画の公開日決定', 'c1', 'アニメ・音楽')],
        }

    def test_pick_for_you(self):
        now = 1_000_000.0
        out = app.pick_for_you(self._news(now), now)
        self.assertEqual(len(out), 3)                                       # 最大3件
        self.assertEqual(len({a['interest'] for a in out}), 3)              # 各テーマ1件まで
        links = {a['link'] for a in out}
        self.assertFalse(links & {'L0', 'L1', 'L2', 'L3'})                  # カテゴリ先頭（カードで表示済み）は除く
        self.assertNotIn('old', links)                                      # 24時間より古い記事は除く

    def test_order_of_categories_is_unchanged(self):
        """フィルターバブル対策：バッジは付けても各カテゴリの並びは変えない"""
        saved = (app._cache, app._cache_ts, app._enqueue_missing_ogp, app._prefetch_ogp)
        try:
            app._enqueue_missing_ogp = lambda *a, **k: None
            app._prefetch_ogp = lambda *a, **k: None
            now = time.time()
            def art(t, link, ago):
                return {'title': t, 'link': link, 'summary': '', 'published': '2026/12/19(Sat) 06:00',
                        'ts': now - ago, 'source': 'NHK', 'image': ''}
            app._cache = {c: [] for c in app.FEEDS}
            app._cache['国際'] = [art('無関係な国際記事A', 'https://ex.jp/a', 60),
                                 art('ウクライナ和平交渉が進展', 'https://ex.jp/u', 120),
                                 art('無関係な国際記事B', 'https://ex.jp/b', 180)]
            app._cache_ts = now
            html = app.app.test_client().get('/').get_data(as_text=True)
            sec = html.split('id="kokusai"')[1].split('</section>')[0]
            self.assertLess(sec.index('記事A'), sec.index('ウクライナ和平'))
            self.assertLess(sec.index('ウクライナ和平'), sec.index('記事B'))
            self.assertIn('★ 欧州・国際', sec)                               # バッジ
            self.assertIn('★ あなた向け', html)
        finally:
            app._cache, app._cache_ts, app._enqueue_missing_ogp, app._prefetch_ogp = saved


class LayoutTest(TemplateInjectionTest):
    """表示の細部：要約の続き案内・サイドバーの順序"""

    def setUp(self):
        super().setUp()
        now = time.time()
        art = {'title': '長い要約の記事', 'link': 'https://ex.jp/long', 'summary': 'あ' * 200,
               'published': '2026/12/19(Sat) 06:00', 'ts': now - 60, 'source': 'NHK', 'image': ''}
        app._cache = {c: [art] for c in app.FEEDS}

    def test_no_inline_handlers_with_links(self):   # 親クラスのテストはこのデータでは対象外
        pass

    def test_more_hint_and_sidebar_order(self):
        html = app.app.test_client().get('/').get_data(as_text=True)
        self.assertIn('<span class="art-more" hidden>続きは元記事で ›</span>', html)   # 切れていれば JS が表示
        side = html.split('<aside class="sidebar">')[1].split('</aside>')[0]
        # 朝はニュースの分析を先に：論点 → AIによる視点 → 今日の記念日 → ことば → 余白
        idx = [side.find(k) for k in ('<!-- 社説・論点 -->', '<!-- 専門家の視点 -->', '<!-- 今日の記念日 -->',
                                       '<!-- きょうのことば -->', '<!-- 余白コラム -->')]
        self.assertTrue(all(i >= 0 for i in idx))
        self.assertEqual(idx, sorted(idx))


class QaFixesTest(unittest.TestCase):
    """2026-12-19 朝刊版の品質チェックで見つかった問題の再発防止"""

    def test_clean_image_url(self):
        self.assertEqual(app.clean_image_url('https://newsdig.ismcdn.jphttps://newsdig.ismcdn.jp/mwimgs/a.jpg'),
                         'https://newsdig.ismcdn.jp/mwimgs/a.jpg')   # TBS のホスト二重連結
        self.assertEqual(app.clean_image_url('//cdn.example.com/a.jpg'), 'https://cdn.example.com/a.jpg')
        self.assertEqual(app.clean_image_url('javascript:alert(1)'), '')
        self.assertEqual(app.clean_image_url(''), '')

    def test_ai_keyword_before_japanese(self):
        # Python の \b は日本語も単語文字とみなすため「AI関連」「AIが」に効かなかった（★テクノロジーが0件）
        self.assertEqual(app.match_interest('米商務省 AI関連日本企業3社などを輸出規制対象に追加', '経済'), 'テクノロジー')
        self.assertEqual(app.match_interest('AIが向上し、反動が悪化した年', 'IT・テック'), 'テクノロジー')
        self.assertEqual(app.match_interest('ドンキ「majica」に不正アクセス、顧客情報約75万件流出', 'IT・テック'), 'テクノロジー')
        self.assertEqual(app.match_interest('AIRDO が増便', 'IT・テック'), '')
        self.assertEqual(app.match_interest('セルビアとEUは新たなページ', '国際'), '欧州・国際')

    def test_for_you_prefers_home_category_and_skips_lead_topic(self):
        now = 1_000_000.0
        def a(title, link, interest, src='NHK'):
            return {'title': title, 'link': link, 'source': src, 'ts': now - 600, 'interest': interest}
        news = {
            '経済': [a('日銀が政策金利1.5%への引き上げ決定', 'L1', '投資・経済'),
                     a('日銀 植田総裁 政策金利1.5%へ引き上げ AI投資失速を警戒', 'boj2', '投資・経済'),
                     a('NY株が反発 ハイテク株に買い', 'ny', '投資・経済')],
            '国際': [a('先頭の国際記事', 'L2', ''),
                     a('〈2000人調査〉中国の対日感情 頼みの綱は「アニメ」', 'cn', 'アニメ・音楽', '共同通信')],
            'IT・テック': [a('先頭のIT記事', 'L3', ''), a('2027年冬開始の新作アニメ一覧', 'anime', 'アニメ・音楽', 'GIGAZINE')],
        }
        links = [x['link'] for x in app.pick_for_you(news, now)]
        self.assertIn('anime', links)       # 本来のカテゴリ（IT/文化）の新作アニメ記事を優先
        self.assertNotIn('cn', links)       # 「アニメ」が出てくるだけの国際記事より下
        self.assertNotIn('boj2', links)     # 先頭（日銀利上げ）と同じ出来事は重ねない
        self.assertIn('ny', links)

    def test_off_topic_goes_to_tail(self):
        arts = [{'title': t, 'source': s_} for t, s_ in [
            ('最短3日で家が激変！ 片づけのプロが教える、絶対にやってはいけない順番', 'ダイヤモンドOL'),
            ('日銀が政策金利1.5%への引き上げ決定', '東洋経済'),
            ('クラシックな意匠にモダンさを効かせるセリーヌ──装いに輝きを。(GQ JAPAN)', 'Yahoo! 経済'),
            ('ユニクロ絶好調　「売上高10兆円」が視野に', 'Yahoo! 経済')]]
        out, n = app.demote_off_topic('経済', arts)
        self.assertEqual(n, 2)
        self.assertEqual([x['title'][:4] for x in out], ['日銀が政', 'ユニクロ', '最短3日', 'クラシッ'])
        self.assertEqual(len(out), 4)   # 捨てない
        out, n = app.demote_off_topic('政治', [{'title': '真冬の地震で「後発地震注意情報」　しっかり備えて'},
                                             {'title': '政府 安保3文書決定'}])
        self.assertEqual(out[0]['title'], '政府 安保3文書決定')
        self.assertEqual(app.demote_off_topic('国際', arts)[1], 0)

    def test_lead_avoids_event_already_leading_elsewhere(self):
        now = 1_000_000.0
        quake = {'title': '「北海道・三陸沖後発地震注意情報」とは 今年4月に続き3回目', 'source': '朝日新聞 科学',
                 'ts': now - 600, 'link': 'q'}
        galaxy = {'title': 'ハッブル宇宙望遠鏡が観測した「北のコールサック」暗黒星雲', 'source': 'sorae',
                  'ts': now - 3600, 'link': 'g'}
        avoid = [app.title_grams('「北海道・三陸沖後発地震注意情報」を発表 震度5強')]
        out, info = app.pick_lead([quake, galaxy], {}, now, '文化・科学', avoid=avoid)
        self.assertEqual(out[0]['link'], 'g')
        out, _ = app.pick_lead([quake, galaxy], {}, now, '文化・科学')
        self.assertEqual(out[0]['link'], 'q')   # 他カテゴリと重ならなければ従来どおり


if __name__ == '__main__':
    unittest.main()
