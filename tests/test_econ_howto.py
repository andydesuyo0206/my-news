"""Regression coverage for economic home how-to ranking."""
import unittest
from ranking import demote_off_topic


def article(title, idx):
    return {'title': title, 'link': f'https://example.invalid/{idx}', 'source': 'test'}


class EconomicHowtoTest(unittest.TestCase):
    def test_household_howto_demoted_not_removed(self):
        economy = article('日銀が政策金利を据え置き', 1)
        for title in ('冷蔵庫の電気代を節約するコツ', '暖房の節電方法を紹介',
                      '家電の節約術をまとめる', '食費を節約する方法',
                      'エアコンの電気代を抑える'):
            with self.subTest(title=title):
                howto = article(title, 0)
                self.assertEqual(demote_off_topic('経済', [howto, economy]), ([economy, howto], 1))

    def test_policy_and_market_context_preserved(self):
        for title in ('政府が電気代を節約する方法を案内、補助金を拡充',
                      '電力会社の料金改定、電気代を節約するコツも解説',
                      '消費者物価の統計から食費を節約する方法を分析',
                      '家電メーカー決算、電気代節約術を紹介する新商品の業績',
                      '電気料金が来月値上げ、家計への影響'):
            with self.subTest(title=title):
                item = article(title, 0)
                self.assertEqual(demote_off_topic('経済', [item]), ([item], 0))

    def test_no_new_rule_outside_economy(self):
        item = article('冷蔵庫の電気代を節約するコツ', 0)
        self.assertEqual(demote_off_topic('IT・テック', [item]), ([item], 0))

    def test_stable_order(self):
        a = article('食費を節約する方法', 0)
        b = article('日銀が政策金利を据え置き', 1)
        c = article('暖房の節電方法を紹介', 2)
        d = article('企業の決算発表で営業利益が増加', 3)
        self.assertEqual(demote_off_topic('経済', [a,b,c,d]), ([b,d,a,c], 2))

    def test_empty(self):
        self.assertEqual(demote_off_topic('経済', []), ([], 0))



# Published headlines, not reconstructed live RSS inputs. Keep the source URLs with fixtures.
_REAL_HOWTO = (
    ('月に1000円以上の差も！エアコン･ファンヒーターの｢暖房費節約術｣――寒さを我慢せずコストを下げる"正解"を家電ライターが紹介',
     'https://toyokeizai.net/articles/-/925691'),
    ('コタツ､電気ひざ掛け､足元ヒーター…自分だけ温める｢局所暖房で節約｣の誤解と知っておくべき"裏ワザ"――寝る前の快適さをあきらめない暖房術',
     'https://toyokeizai.net/articles/-/925692'),
    ('｢電気代･ガス代｣を節約するほんの少しの工夫 ｢エアコン､風呂､キッチン｣でできること',
     'https://toyokeizai.net/articles/-/654152'),
    ('家族で月に食費2万！達人たちの｢夏の節約ワザ22｣ 食べ盛りの子どもがいる家庭の生活費はこう削る',
     'https://toyokeizai.net/articles/-/690102'),
    ('夜間のエアコンより安く抑えるには？冷蔵庫の側面に予定表貼るのはNG？――1円でも安く!!　エアコン・冷蔵庫「節電」のウソ・ホント',
     'https://toyokeizai.net/articles/-/895541'),
)
_REAL_ECONOMY = (
    ('電気代の高さが心配な人に知ってほしい最新動向 出口が見えない値上げ､どれほど節電できるか',
     'https://toyokeizai.net/articles/-/585578'),
    ('エアコン､冷蔵庫が大本命？節約志向の年末商戦 白物家電は高単価な商品も結構売れている？',
     'https://toyokeizai.net/articles/-/849092'),
    ('トヨタ式節電術、削減コストの「見える化」で効果を出す',
     'https://toyokeizai.net/articles/-/7274'),
    ('大手ゼネコンが一斉に始めた節電ビジネスの暗中模索',
     'https://diamond.jp/articles/-/13216'),
)


class RealHeadlineRegressionTest(unittest.TestCase):
    def test_actual_household_headlines(self):
        for title, url in _REAL_HOWTO:
            with self.subTest(url=url):
                item = dict(title=title, link=url, source='東洋経済')
                self.assertEqual(demote_off_topic('経済', [item]), ([item], 1))

    def test_actual_economic_headlines(self):
        for title, url in _REAL_ECONOMY:
            with self.subTest(url=url):
                item = dict(title=title, link=url, source='実記事')
                self.assertEqual(demote_off_topic('経済', [item]), ([item], 0))

    def test_policy_and_business_guard_with_new_phrases(self):
        # Synthetic boundary cases, separate from published headlines.
        for title in ('経済産業省が電気代を節約する少しの工夫を紹介',
                      '家電業界の年末商戦、節約できる商品を投入',
                      '工場の電気代を抑える新設備を導入',
                      '法人向け暖房の節約のコツ、事業者が説明'):
            with self.subTest(title=title):
                item = article(title, 0)
                self.assertEqual(demote_off_topic('経済', [item]), ([item], 0))

    def test_full_ranking_keeps_home_articles_after_economy(self):
        # Same-source saturation previously allowed household articles back into top 7.
        from ranking import arrange_categories
        normals = [article(t, i) for i, t in enumerate((
            '日銀の金融政策会合', '国内総生産の改定値', '鉄鋼業の設備投資',
            '米国債の利回り上昇', '半導体需要の長期予測', '輸出統計が発表',
            '貿易収支の動向', '雇用情勢の改善'))]
        home = [dict(title=t, link=u, source='東洋経済') for t, u in _REAL_HOWTO]
        result, _, demoted = arrange_categories({'経済': home + normals}, 1_800_000_000)
        self.assertEqual(demoted['経済'], len(home))
        self.assertEqual(result['経済'][-len(home):], home)
        self.assertCountEqual([a['link'] for a in result['経済']], [a['link'] for a in home + normals])
        self.assertFalse(any(a in home for a in result['経済'][:7]))

    def test_full_ranking_small_and_all_home_pools(self):
        from ranking import arrange_categories
        home = [dict(title=t, link=u, source='東洋経済') for t, u in _REAL_HOWTO]
        normal = article('日銀が政策金利を据え置き', 9)
        for pool in (home, home + [normal]):
            with self.subTest(size=len(pool)):
                result, _, demoted = arrange_categories({'経済': pool}, 1_800_000_000)
                self.assertEqual(result['経済'], ([normal] if normal in pool else []) + home)
                self.assertEqual(demoted['経済'], len(home))

    def test_full_ranking_other_category_unchanged(self):
        from ranking import arrange_categories, diversify, event_groups, pick_lead, coverage_counts
        items = [article(t, i) for i, (t, _) in enumerate(_REAL_HOWTO)]
        expected, _ = pick_lead(items, coverage_counts({'IT・テック': items}), 1_800_000_000, 'IT・テック')
        expected = diversify(expected, events=event_groups(expected))
        actual, _, demoted = arrange_categories({'IT・テック': items}, 1_800_000_000)
        self.assertEqual(actual['IT・テック'], expected)
        self.assertNotIn('IT・テック', demoted)
