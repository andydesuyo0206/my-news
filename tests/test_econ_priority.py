"""Production-derived ranking regressions, run 52226236536 (13:43 JST).
Only necessary public headline fragments and explicit editorial labels.
"""
import unittest
from collections import Counter

import ranking

NOW = 100000.0
# Human-labelled public headlines from the actual ranking input.
POSITIVE = [
    ('インドの大手銀行を買収の方針 1兆円規模', 'NHK経済', 'corporate_event'),
    ('円安のリスクを警戒、利上げの継続求める声相次ぐ　日銀12月会合', '朝日新聞 経済', 'monetary_policy'),
    ('株価値下がり 半導体関連の銘柄に売り注文', 'NHK経済', 'market_move'),
    ('対中半導体規制法の成立容認を示唆', 'Bloomberg（翻訳）', 'industry_change'),
    ('日銀 物価上振れリスクに警戒感 先行きも利上げ必要', 'NHK経済', 'monetary_policy'),
    ('日中シェア競争激化　輸入EV、タイも規制に転換', '朝日新聞 経済', 'industry_change'),
    ('金価格が下落、投資家は中東の緊張再燃の影響を注視', 'Bloomberg（翻訳）', 'market_move'),
    ('11月の鉱工業生産指数 前月を0.2％上回る', 'NHK経済', 'macro_indicator'),
    ('日本郵便とサカイ引越センターが業務提携で基本合意', '財経新聞', 'corporate_event'),
]
NEGATIVE = [
    ('にごり酒の新商品、数量限定のプチギフト', 'Yahoo! 経済'),
    ('日本のウイスキー　豊かな香りと味わい', 'Yahoo! 経済'),
    ('最低賃金の全国平均で財布を買うには何時間分か計算', 'Yahoo! 経済'),
    ('副店長級の年収は？【1万件の口コミ情報データ】', 'ダイヤモンドOL'),
    ('インドのニフティ指数、11年連続の上昇を目指す', 'Bloomberg（翻訳）'),
    ('株式市場 来年の展望', 'NHK経済'),
    ('国内ドラマの俳優ランキング', 'プレジデントOL'),
    ('企業のトップ依存度最高はスペースXのマスク氏', '財経新聞'),
    ('四季報新春号から読み解く2027年の株式相場大予測', '東洋経済'),
]


def article(title, source='NHK経済', age=1.0, ident=0):
    return dict(title=title, source=source, ts=NOW - age * 3600, link=str(ident), related=[])


class EconomicPriorityTests(unittest.TestCase):
    def test_actual_positive_and_negative_labels(self):
        for title, source, expected in POSITIVE:
            with self.subTest(title=title):
                self.assertEqual(ranking.economic_importance(article(title, source))[0], expected)
        for title, source in NEGATIVE:
            with self.subTest(title=title):
                self.assertEqual(ranking.economic_importance(article(title, source)), ('', 0.0))

    def test_freshness_decay_and_invalid_timestamp(self):
        a = article(POSITIVE[1][0], age=0)
        self.assertGreater(ranking.economic_priority(a, NOW)[1], 0)
        old = article(POSITIVE[1][0], age=6)
        self.assertAlmostEqual(ranking.economic_priority(old, NOW)[1], ranking.economic_priority(a, NOW)[1] / 2)
        for ts in (None, 0, NOW - 12 * 3600, NOW + 1, float('nan')):
            self.assertEqual(ranking.economic_priority({**a, 'ts': ts}, NOW), ('', 0.0))

    def test_no_credit_for_clickbait_and_ordinary_coverage(self):
        for title in ('株価上昇、今買うべきおすすめ銘柄', '日銀の会合を前に注目の人物',
                      '株価上昇を予想する銘柄ランキング', '経済ニュースのまとめ',
                      '買ってよかった逸品5選、企業の売上高'):
            with self.subTest(title=title):
                self.assertEqual(ranking.economic_importance(article(title)), ('', 0.0))
        self.assertEqual(ranking.economic_importance(article('トヨタ決算、営業利益が増益'))[0], 'corporate_event')

    def test_promotes_outside_original_lead_pool_without_removing(self):
        ordinary = [article(f'生活の話題{i}', age=0.1, ident=i) for i in range(12)]
        important = article(POSITIVE[1][0], POSITIVE[1][1], age=1, ident=20)
        data = ordinary + [important]
        order = ranking.promote_economic_news(data, NOW)
        self.assertIs(order[0], important)
        self.assertEqual([a for a in order if a is not important], ordinary)
        ranked, lead, _ = ranking.arrange_categories({'経済':data}, NOW)
        self.assertIs(ranked['経済'][0], important)
        self.assertEqual(lead['経済']['economic_event'], 'monetary_policy')
        self.assertEqual({id(x) for x in ranked['経済']}, {id(x) for x in data})
        self.assertEqual(len(ranked['経済']), len(data))

    def test_no_priority_leaves_original_order(self):
        items = [article(t, s, ident=i) for i,(t,s) in enumerate(NEGATIVE)]
        self.assertEqual(ranking.promote_economic_news(items, NOW), items)
        self.assertEqual(ranking.promote_economic_news([], NOW), [])

    def test_existing_tail_and_diversity_preserved(self):
        items = [article(t,s,ident=i) for i,(t,s,_) in enumerate(POSITIVE)]
        for i in range(5):
            items.append(article(f'旅行の話題{i}',f'媒体{i}',ident=100+i))
        target = article('国内ドラマ俳優ランキング', 'プレジデントOL', ident=200)
        items.insert(0,target)
        ranked = ranking.arrange_categories({'経済':items}, NOW)[0]['経済']
        self.assertIs(ranked[-1], target)
        self.assertEqual(len(ranked),len(items))
        self.assertEqual({id(x) for x in ranked},{id(x) for x in items})
        top=ranked[:7]
        self.assertLessEqual(max(Counter(a['source'] for a in top).values()), 2)

    def test_other_category_scores_unchanged(self):
        a = article(POSITIVE[1][0], POSITIVE[1][1])
        b = article('記事2', '報道機関', ident=2)
        _, lead = ranking.pick_lead([a,b], {id(a):0,id(b):0}, NOW, '国際')
        self.assertNotIn('economic_priority', lead)
        self.assertNotIn('economic_event', lead)


if __name__ == '__main__':
    unittest.main()
