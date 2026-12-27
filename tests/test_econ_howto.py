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
