"""Production-derived regression snippets: Actions run 52224642983,
artifact 18020874511, 2026-12-28 13:30 JST. Only the necessary headline
fragments are kept, not the full expired diagnostic data or article URLs.
"""
import unittest

import ranking

POSITIVE = [('経済:8', '東洋経済', '戦時歌謡を量産した作曲家･古関裕而が抱えた苦悩 | ライフ | 東洋経済オンライン'), ('経済:9', 'ダイヤモンドOL', 'ニコアンドの“高見えミニ財布”《2026年に買って良かった逸品5選》'), ('経済:15', 'ダイヤモンドOL', 'コメダ珈琲店のデザート《2026年に食べてよかったスイーツ5選》'), ('経済:22', 'ダイヤモンドOL', '【しまむら】の「大人かわいいアウター」《2026年に買って良かった逸品5選》'), ('経済:27', 'プレジデントOL', '国内ドラマ｢2026年俳優ランキング｣男女混合ワースト3'), ('経済:28', 'プレジデントOL', 'アイドルから｢涙の女王｣に転生した43歳…国内ドラマ｢2026年俳優ランキング｣女性部門'), ('経済:32', 'ダイヤモンドOL', 'びっくりドンキーのメニュー《2026年に食べてよかったご飯5選》')]
NEGATIVE = [('経済:13', 'NHK経済', 'インドの大手銀行を買収の方針'), ('経済:14', '朝日新聞 経済', '円安のリスクを警戒、利上げの継続求める声相次ぐ'), ('経済:16', 'NHK経済', '株価値下がり 半導体関連の銘柄に売り注文'), ('経済:18', '東洋経済', '2027年の政治･経済大予測 | ライフ | 東洋経済オンライン'), ('経済:19', '東洋経済', '四季報新春号から読み解く2027年の株式相場大予測 | ライフ | 東洋経済オンライン'), ('経済:26', 'NHK経済', '日銀 物価上振れリスクに警戒感 先行きも利上げ必要'), ('経済:35', '朝日新聞 経済', '好調の成城石井、全国展開に意欲'), ('経済:39', 'NHK経済', '11月の鉱工業生産指数 前月を0.2％上回る'), ('経済:43', '日経ビジネス', 'ペロブスカイト開発責任者、量産決定秘話'), ('経済:46', '財経新聞', '日本郵便とサカイ引越センターが業務提携で基本合意'), ('経済:52', '日経ビジネス', 'ふるさと納税、仲介サイトの手数料率3％以下に')]

def article(title, source, index=0):
    return {'title': title, 'source': source, 'ts': 1000 + index, 'link': str(index)}


class EconLifestyleRegression(unittest.TestCase):
    def test_real_positive_snippets(self):
        for ident, source, title in POSITIVE:
            with self.subTest(ident=ident):
                self.assertTrue(ranking._is_econ_lifestyle_article(article(title, source)))

    def test_real_negative_snippets(self):
        for ident, source, title in NEGATIVE:
            with self.subTest(ident=ident):
                self.assertFalse(ranking._is_econ_lifestyle_article(article(title, source)))

    def test_economic_context_protected(self):
        for title in ('俳優ランキング上位の芸能事務所、業績拡大',
                      '作曲家の苦悩を伝える音楽産業の事業規模',
                      '買ってよかった逸品5選、年末商戦の売上分析',
                      '声優ランキングと市場規模、企業が投資拡大'):
            with self.subTest(title=title):
                self.assertFalse(ranking._is_econ_lifestyle_article(article(title, '東洋経済')))

    def test_source_and_category_restricted(self):
        example = article(POSITIVE[0][2], 'NHK経済')
        self.assertFalse(ranking._is_econ_lifestyle_article(example))
        example = article(POSITIVE[0][2], '東洋経済')
        _, count = ranking.demote_off_topic('文化・科学', [example])
        self.assertEqual(count, 0)

    def test_full_ranking_no_repromotion_or_loss(self):
        positives = [article(t,s,i) for i,(_,s,t) in enumerate(POSITIVE)]
        negatives = [article(t,s,20+i) for i,(_,s,t) in enumerate(NEGATIVE)]
        items = positives + negatives
        ranked, _, _ = ranking.arrange_categories({'経済':items}, 1020)
        actual = ranked['経済']
        self.assertEqual(len(actual), len(items))
        self.assertEqual({id(a) for a in actual}, {id(a) for a in items})
        self.assertTrue(all(not ranking._is_econ_lifestyle_article(a) for a in actual[:7]))
        self.assertEqual({id(a) for a in actual[-len(positives):]}, {id(a) for a in positives})

    def test_sparse_and_all_target_do_not_drop_articles(self):
        positives = [article(t,s,i) for i,(_,s,t) in enumerate(POSITIVE[:3])]
        negative = article(NEGATIVE[0][2], NEGATIVE[0][1], 20)
        for items in (positives, positives+[negative]):
            actual = ranking.arrange_categories({'経済':items},1020)[0]['経済']
            self.assertEqual(len(actual), len(items))
            self.assertEqual({id(a) for a in actual}, {id(a) for a in items})
            if negative in items:
                self.assertIs(actual[0], negative)


if __name__ == '__main__':
    unittest.main()
