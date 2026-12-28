"""記事の重複判定と並び順（見出し類似度・先頭記事の選定・カテゴリ外の後回し・配信元の分散）。

入力だけで結果が決まる純粋関数だけを置く。通信・キャッシュ・Flask には依存しない。
"""
import math
import re
import urllib.parse
import unicodedata

# 政治語を含んでいてもスポーツ・芸能の話題は除外（例:「首相杯」「国会議員野球大会」など）
# 災害の速報（例:「政府が官邸連絡室を設置 …震度5強」）は政府の語を含んでも社会面の話題なので除外する
_POLITICS_EXCLUDE_RE = re.compile(r'野球|サッカー|ソフトボール|バスケ|ラグビー|五輪|オリンピック|優勝|芸能|俳優|歌手|アイドル|'
                                  r'地震|震度|津波|噴火|豪雨|大雨|台風|大雪|竜巻|土砂災害')

# ─── 見出し類似度：同一イベントの重複検出 ─────────────────────────────
# 日本語の見出しは単語区切りが無いため、正規化した見出しを「和文は文字 bigram・英字は1語」に分けて比べる。
# ひらがなだけの bigram（「した」「から」等）と数字だけの bigram は意味が薄いので使わない。
# そのビルドで珍しいトークンほど重く数える（IDF 重み = log(全見出し数 / そのトークンを含む見出し数)）。
#   title_similarity … 共通トークンの重み / 短い方の見出しの重み（0〜1）＝「ほぼ同じ見出しか」
#   shared_tokens    … 共通トークンの数＝「同じ出来事の続報か」
#     （IDF の合計で測ると、大きな出来事ほど続報が多くて語の重みが下がり、検出できなくなるため数で測る）
# しきい値は 2026-12-18 の実データ（北海道の震度5強・ドゥテルテ氏罷免・ファミマ情報漏えい等）で調整：
#   同一記事（他社の同じ記事・同じ速報）   類似度 ≥ 0.5  → 代表1件＋「他N件の関連記事」に畳む
#   カテゴリ横断の同一記事              類似度 ≥ 0.7  → 後のカテゴリから除去（リンク一致と同じ扱い）
#   同一イベント（地震の続報群など）       共通トークン ≥ 5 → カテゴリ上位7件では2件まで（diversify で下へ）
#     例:「北海道で震度5強」= 北海/海道/震度/度5/5強 の5つ。無関係な組は最大4（「米国」「AI」等が共通なだけ）
#     誤判定しても並べ替えだけで、記事は消えない
TITLE_FOLD_SIM   = 0.5
TITLE_CROSS_SIM  = 0.7
EVENT_MIN_SHARED = 5
EVENT_PER_TOP    = 2

# 【速報】【ライブ】など、どのイベントにも付く定型タグ（中身が地名などのタグは残す）
_GENERIC_TAG_RE = re.compile(r'[【\[［](?:速報|速報中|ライブ|ライブ予定|LIVE|詳報|独自|動画|解説|更新|随時更新|中継|写真特集|図解)[】\]］]')
# 末尾の(共同通信) (BBC News) (テレビ朝日系（ANN）) など。入れ子1段まで
_TRAILING_SRC_RE = re.compile(r'[（(](?:[^（）()]|[（(][^（）()]*[)）]){1,40}[)）]\s*$')
_HIRA_ONLY_RE = re.compile(r'^[ぁ-ゖー]+$')
_LATIN_WORD_RE = re.compile(r'[A-Za-z][A-Za-z0-9.]*')
_TITLE_PUNCT_RE = re.compile(r'[\s　、。・，．,.!?！？「」『』“”"\'…:：〈〉《》―\-—／/|｜【】\[\]［］]+')
_Z2H_DIGITS = str.maketrans('０１２３４５６７８９', '0123456789')


def title_grams(title: str) -> frozenset:
    """見出しを比較用トークンに分ける（英字は小文字の1語、和文は bigram。定型タグ・末尾の配信元は除く）"""
    t = _GENERIC_TAG_RE.sub(' ', title or '')
    t = _TRAILING_SRC_RE.sub('', t).translate(_Z2H_DIGITS)
    out = {w.lower() for w in _LATIN_WORD_RE.findall(t)}
    for seg in _LATIN_WORD_RE.split(t):
        seg = _TITLE_PUNCT_RE.sub('', seg)
        for i in range(len(seg) - 1):
            g = seg[i:i + 2]
            if not _HIRA_ONLY_RE.match(g) and not g.isdigit():
                out.add(g)
    return frozenset(out)


def build_title_idf(result: dict) -> dict:
    """このビルドの全見出しから bigram の IDF を作る（珍しい語ほど重い）"""
    sets = [title_grams(a.get('title', '')) for arts in result.values() for a in arts]
    n = max(len(sets), 1)
    df: dict = {}
    for g in sets:
        for x in g:
            df[x] = df.get(x, 0) + 1
    return {x: math.log(1 + n / c) for x, c in df.items()}   # 1+：少数の見出しでも全件共通の語を 0 にしない


def title_similarity(ga: frozenset, gb: frozenset, idf: dict) -> float:
    if not ga or not gb:
        return 0.0
    w = lambda gs: sum(idf.get(x, 1.0) for x in gs)
    small = min(w(ga), w(gb))
    return w(ga & gb) / small if small else 0.0


def shared_tokens(ga: frozenset, gb: frozenset) -> int:
    return len(ga & gb)


def fold_duplicates(articles: list, idf: dict, th: float = TITLE_FOLD_SIM) -> list:
    """同じ出来事を報じた見出し（類似度 ≥ th）を、先に出た記事（＝新しい記事）に畳む。
    畳まれた記事は代表の 'related' に {title, link, source} で残す（捨てない）。"""
    reps: list = []   # [(grams, article)]
    for a in articles:
        g = title_grams(a.get('title', ''))
        for i, (rg, ra) in enumerate(reps):
            if title_similarity(g, rg, idf) >= th:
                rel = list(ra.get('related') or []) + [
                    {'title': a.get('title', ''), 'link': a.get('link', '#'), 'source': a.get('source', '')}]
                reps[i] = (rg, {**ra, 'related': rel})
                break
        else:
            reps.append((g, a))
    return [a for _g, a in reps]


def event_groups(articles: list, th: int = EVENT_MIN_SHARED) -> list:
    """各記事に同一イベントのグループ番号を振る（共通トークン ≥ th の記事が1本でもあれば同じグループ。連鎖する）"""
    groups: list = []   # 各グループの見出しトークン集合のリスト
    ids = []
    for a in articles:
        g = title_grams(a.get('title', ''))
        gid = next((i for i, members in enumerate(groups)
                    if any(shared_tokens(g, m) >= th for m in members)), None)
        if gid is None:
            groups.append([g])
            gid = len(groups) - 1
        else:
            groups[gid].append(g)
        ids.append(gid)
    return ids


# ─── カテゴリ先頭記事の重要度スコア ─────────────────────────────────
# 先頭（＝トップ表示・要約下のカテゴリ別カード）は、単に最新の記事ではなく
# 「鮮度・ソースの信頼度・見出しの具体性・話題性（他記事での重複）」の合計で選ぶ。
# 2番目以降は従来どおり公開日時の降順（新着を見落とさないため）。Gemini は使わない。
LEAD_POOL = 10          # 先頭候補にする上位件数（新しい順）
LEAD_W = {'fresh': 1.0, 'trust': 0.8, 'specific': 0.6, 'coverage': 1.0}
LEAD_TRANSLATED_PENALTY = 0.4   # 機械翻訳の見出しは不自然なことがあるので減点

# 一次報道・通信社・大手報道機関 = 1.0 / 専門メディア・雑誌・海外ニュース = 0.6（未登録は 0.7）
_TRUST_HIGH = ('NHK', '共同通信', '時事通信', '朝日新聞', '毎日新聞', '読売新聞', '産経新聞', '日本経済新聞', '日経',
               'TBS', 'テレビ朝日', 'ANN', 'FNN', '日テレ', 'Bloomberg', 'BBC', 'AFP', 'CNN', 'ロイター', 'Reuters')
_TRUST_MID = ('ITmedia', '日経クロステック', '日経ビジネス', '東洋経済', 'CNET', 'Impress', 'Wired', 'DW News',
              'ABC Australia', 'sorae', 'ダイヤモンド', 'プレジデント', '財経新聞', 'GIGAZINE', 'The Verge',
              '現代ビジネス', 'ナショナル ジオグラフィック', 'ニューズウィーク', 'マカオ新聞')
# その分野の専門メディアは、そのカテゴリ内では一次情報源として扱う（IT の先頭が経済ニュースの翻訳に負けないように）
_TRUST_DOMAIN = {
    'IT・テック': ('ITmedia', '日経クロステック', 'CNET', 'Impress', 'Wired', 'GIGAZINE'),
    '文化・科学': ('sorae', 'ナショナル ジオグラフィック'),
    '経済':       ('日経ビジネス', '東洋経済'),
}
_ATTRIB_RE = re.compile(r'[（(]((?:[^（）()]|[（(][^（）()]*[)）]){1,40})[)）]\s*$')   # Yahoo! の末尾「(共同通信)」
_OPINION_RE = re.compile(r'[?？]\s*$|とは|なぜ|悲惨|魅力的|〈目撃〉|衝撃|まさかの|驚き|話題に')
_DIGIT_RE = re.compile(r'[0-9０-９]')


def source_trust(a: dict, category: str = '') -> float:
    """配信元の信頼度。Yahoo! などの集約サイトは見出し末尾の配信元（共同通信 等）で判定する"""
    src = a.get('source', '')
    m = _ATTRIB_RE.search(a.get('title', ''))
    names = ([m.group(1)] if m and 'Yahoo' in src else []) + [src]
    for name in names:
        if any(k in name for k in _TRUST_DOMAIN.get(category, ())):
            return 1.0
        if any(k in name for k in _TRUST_HIGH):
            return 1.0
        if any(k in name for k in _TRUST_MID):
            return 0.6
    return 0.7


def title_specificity(title: str) -> float:
    """見出しの具体性（0〜1）。数字・固有名詞らしい語・適度な長さで加点、感想・煽り表現で減点"""
    t = _TRAILING_SRC_RE.sub('', title or '')
    sc = 0.0
    if _DIGIT_RE.search(t):
        sc += 0.35                                   # 金額・人数・日付など
    if 16 <= len(t) <= 60:
        sc += 0.35                                   # 短すぎる見出しは中身が乏しい
    if re.search(r'[一-龥]{4,}|[ァ-ヴー]{4,}|[A-Z][A-Za-z]{2,}', t):
        sc += 0.3                                    # 固有名詞・専門語らしい語
    if _OPINION_RE.search(t):
        sc -= 0.5
    return max(0.0, min(1.0, sc))


def coverage_counts(result: dict) -> dict:
    """記事ごとの話題性 = 同じ記事として畳んだ件数 ＋ ビルド全体で同じ出来事を報じた他の記事数（id(記事) → 件数）"""
    items = [(a, title_grams(a.get('title', ''))) for arts in result.values() for a in arts]
    out = {}
    for i, (a, g) in enumerate(items):
        n = sum(1 for j, (_b, h) in enumerate(items) if j != i and shared_tokens(g, h) >= EVENT_MIN_SHARED)
        out[id(a)] = n + len(a.get('related') or [])
    return out


def lead_score(a: dict, coverage: int, now: float, category: str = '') -> dict:
    """先頭選定のスコアと内訳（health.json で確認できるよう内訳も返す）"""
    age_h = max(0.0, (now - (a.get('ts') or now)) / 3600)
    parts = {
        'fresh':    math.exp(-age_h / 6),                     # 6時間で約0.37
        'trust':    source_trust(a, category),
        'specific': title_specificity(a.get('title', '')),
        'coverage': min(1.0, math.log2(1 + coverage) / 3),    # 7件で頭打ち
    }
    total = sum(LEAD_W[k] * v for k, v in parts.items())
    if '（翻訳）' in a.get('source', ''):
        total -= LEAD_TRANSLATED_PENALTY
    return {'score': round(total, 3), **{k: round(v, 2) for k, v in parts.items()}}


# ─── カテゴリ外の記事（カテゴリ汚染）を後ろへ回す ─────────────────────
# 経済・文化の雑誌系フィード（ダイヤモンドOL・東洋経済・現代ビジネス・Yahoo!経済の提携誌 等）は
# 生活・自己啓発・ファッション・芸能の記事も配信するため、カテゴリ上位から外す（捨てずに末尾へ）。
_OFF_TOPIC = {
    '経済': re.compile(r'片づけ|片付け|就活|帰国子女|うつ病|模試|受験|恋愛|婚活|結婚|離婚|子育て|育児|ダイエット|睡眠|'
                       r'健康法|老後の|移住|住みたい街|レシピ|グルメ|温泉|占い|開運|ジュエリー|ファッション|コーデ|'
                       r'ホリデーシーズン|ギフトガイド|紅白|アイドル|ボックスオフィス|興行収入|GQ JAPAN|VOGUE|ELLE|'
                       r'試乗|燃費|乗ってみた|新型車'),
    # 災害の速報・備えの記事は、政府・官邸の語を含んでも政治欄の上位に置かない（全政治フィード共通）
    '政治': _POLITICS_EXCLUDE_RE,
    '文化・科学': re.compile(r'老後|移住|住みたい街|値上げ|料金|事件|死刑|判決|逮捕|詐欺|被告|就活|婚活|'
                         r'難読|読めますか|クイズ|心理テスト|占い'),
    'IT・テック': re.compile(r'ギフトガイド|ギフト ガイド|ホリデーギフト'),
}


# 家庭向けハウツーだけを追加判定。経済・政策としての電気料金報道は除外しない。
_ECON_HOME_TOPIC = re.compile(r'冷蔵庫|エアコン|暖房|給湯器|洗濯機|家電|電気代|光熱費|食費|日用品|買い物|ガス代')
# 実見出しの表記ゆれ（「節約」の裏ワザ、節約する少しの工夫、節電のウソ・ホント）を限定的に扱う。
# 節約・節電だけでは判定せず、具体的なハウツー表現との組合せを必須にする。
_ECON_HOWTO = re.compile(r'節(?:約|電)(?:の|する)?(?:コツ|方法|術|小?ワザ|技|テク(?:ニック)?)|'
                         r'節約する(?:ほんの)?(?:少しの)?工夫|'
                         r'節約[^。！？!?]{0,24}(?:裏ワザ|裏技)|'
                         r'節電[」』"”]?(?:の)?(?:ウソ・ホント|嘘と本当)|'
                         r'節約できる|電気代を(?:抑える|減らす|安くする)|おすすめ(?:の)?(?:節約|節電)')
_ECON_PUBLIC_CONTEXT = re.compile(r'政府|経産省|経済産業省|総務省|環境省|日銀|補助金|政策|規制|料金改定|値上げ|値下げ|'
                                 r'物価|消費者物価|賃金|景気|統計|決算|業績|市場|電力会社|企業|調査結果|'
                                 r'商戦|売上|販売台数|出荷|受注|株価|工場|事業者|業界|法人向け|業務用')


def _is_econ_home_howto(title: str) -> bool:
    title = unicodedata.normalize('NFKC', title)
    return bool(_ECON_HOME_TOPIC.search(title) and _ECON_HOWTO.search(title)
                and not _ECON_PUBLIC_CONTEXT.search(title))


def _is_econ_home_article(article: dict) -> bool:
    return _is_econ_home_howto(_TRAILING_SRC_RE.sub('', article.get('title', '')))


def demote_off_topic(category: str, articles: list) -> tuple[list, int]:
    """カテゴリ外と判定した記事を（順序を保って）末尾へ。(並べ替え後, 件数) を返す"""
    pat = _OFF_TOPIC.get(category)
    if not pat:
        return articles, 0
    on, off = [], []
    for a in articles:
        title = _TRAILING_SRC_RE.sub('', a.get('title', ''))
        matched = pat.search(title + ' ' + _ATTRIB_TAIL(a))
        if category == '経済' and _is_econ_home_article(a):
            matched = True
        (off if matched else on).append(a)
    return on + off, len(off)


def _ATTRIB_TAIL(a: dict) -> str:
    """Yahoo! の末尾の配信元（GQ JAPAN 等）も判定に使う"""
    m = _ATTRIB_RE.search(a.get('title', ''))
    return m.group(1) if m else ''


LEAD_REPEAT_PENALTY = 0.8   # 他カテゴリの先頭と同じ出来事の記事は先頭にしにくくする（要約下のカードの重複回避）
# 先頭を決める順（重要なカテゴリから）。主要は要約下のカードに出ないので重複判定の対象外
LEAD_ORDER = ['政治', '経済', '国際', '国内・社会', 'IT・テック', '文化・科学']


def pick_lead(articles: list, coverage: dict, now: float, category: str = '',
              pool: int = LEAD_POOL, avoid: list | None = None) -> tuple[list, dict | None]:
    """上位 pool 件から最もスコアの高い記事を先頭に移す（他の並びは保つ）。(並べ替え後, 選定内訳) を返す"""
    if len(articles) < 2:
        return articles, None
    scored = []
    for i, a in enumerate(articles[:pool]):
        sc = lead_score(a, coverage.get(id(a), 0), now, category)
        if avoid:
            g = title_grams(a.get('title', ''))
            if any(shared_tokens(g, x) >= EVENT_MIN_SHARED for x in avoid):
                sc = {**sc, 'score': round(sc['score'] - LEAD_REPEAT_PENALTY, 3), 'repeat': True}
        scored.append((sc, i))
    best, bi = max(scored, key=lambda x: (x[0]['score'], -x[1]))   # 同点なら新しい方
    lead = articles[bi]
    return [lead] + articles[:bi] + articles[bi + 1:], {'title': lead.get('title', '')[:60], **best}


# ─── カテゴリ横断の重複除去・配信元の分散 ─────────────────────────

def _norm_link(link: str) -> str:
    """重複判定用にURLを正規化（クエリ・フラグメント・末尾スラッシュ・http/httpsの差を無視）"""
    p = urllib.parse.urlsplit(link or '')
    return f'{p.netloc.lower()}{p.path.rstrip("/")}' if p.netloc else (link or '')


def dedupe_across_categories(result: dict, idf: dict | None = None) -> dict:
    """同一記事（リンク一致、または見出しの類似度 ≥ TITLE_CROSS_SIM）が複数カテゴリに出ないよう、
    先に処理したカテゴリを優先して残す。専門カテゴリ（政治・経済…）を先に確定し、総合の「主要」は最後に回す。
    idf を省略した場合はリンク一致のみで判定する。
    """
    order = [c for c in result if c != '主要'] + (['主要'] if '主要' in result else [])
    seen: set = set()
    kept_grams: list = []   # 前のカテゴリまでに残した見出し
    out = {}
    for cat in order:
        kept, cat_grams = [], []
        for a in result[cat]:
            key = _norm_link(a.get('link'))
            if key and key != '#' and key in seen:
                continue
            g = title_grams(a.get('title', '')) if idf is not None else None
            if g and any(title_similarity(g, k, idf) >= TITLE_CROSS_SIM for k in kept_grams):
                continue
            seen.add(key)
            if g:
                cat_grams.append(g)
            kept.append(a)
        kept_grams += cat_grams
        out[cat] = kept
    return {c: out[c] for c in result}   # 元のカテゴリ順を維持


# 各カテゴリの上位 DIVERSE_TOP_N 件では、同一ソースを DIVERSE_PER_SOURCE 件までに抑える
DIVERSE_TOP_N      = 7   # 画面に出す件数（主要5・文化6・その他7）の最大値
DIVERSE_PER_SOURCE = 2


def diversify(articles: list, top_n: int = DIVERSE_TOP_N, per_source: int = DIVERSE_PER_SOURCE,
              events: list | None = None, per_event: int = EVENT_PER_TOP) -> list:
    """公開日時の降順を保ちつつ、上位 top_n 件の同一ソースを per_source 件までに制限する。
    events（記事ごとのイベント番号。event_groups の結果）を渡すと、同一イベントも per_event 件までに制限する。
    2つの上限は1回の選別で同時に満たす（別々に掛けると、後の並べ替えが前の上限を崩すため）。
    先頭（最新記事）は必ずそのまま。上限超過分は後ろに回す（捨てない）。
    該当記事しか残っていない場合は上限を超えても詰める（空きを作らない）。
    """
    top, rest, count, ev_count = [], [], {}, {}
    for i, a in enumerate(articles):
        src = a.get('source', '')
        ev = events[i] if events is not None else None
        if (len(top) < top_n and count.get(src, 0) < per_source
                and (ev is None or ev_count.get(ev, 0) < per_event)):
            top.append(a)
            count[src] = count.get(src, 0) + 1
            if ev is not None:
                ev_count[ev] = ev_count.get(ev, 0) + 1
        else:
            rest.append(a)
    # 他ソースが足りず top が埋まらなかった場合は、新しい順に補充
    while len(top) < top_n and rest:
        top.append(rest.pop(0))
    return top + rest


def arrange_categories(result: dict, now: float) -> tuple[dict, dict, dict]:
    """カテゴリごとに「カテゴリ外を末尾へ → 先頭記事を選定 → 配信元・同一イベントを分散」の順で並べ替える。
    diversify は先頭をそのまま残すので、先頭の選定はその前に行う。
    (並べ替え後, カテゴリ → 先頭の選定内訳, カテゴリ → 末尾へ回した件数) を返す。
    各記事には 'coverage'（話題性）を書き込む（「あなた向け」枠の重要度計算でも使う）。"""
    coverage = coverage_counts(result)
    result = dict(result)
    lead_info: dict = {}
    demoted: dict = {}
    for c, arts in result.items():
        for a in arts:
            a['coverage'] = coverage.get(id(a), 0)
        result[c], n_off = demote_off_topic(c, arts)
        if n_off:
            demoted[c] = n_off

    chosen: list = []   # 先に決めたカテゴリ先頭の見出しトークン
    for c in sorted(result, key=lambda c: LEAD_ORDER.index(c) if c in LEAD_ORDER else len(LEAD_ORDER)):
        n_on = len(result[c]) - demoted.get(c, 0)   # カテゴリ外の記事は先頭候補にしない
        head, lead_info[c] = pick_lead(result[c][:n_on], coverage, now, c,
                                       avoid=chosen if c in LEAD_ORDER else None)
        result[c] = head + result[c][n_on:]
        if c in LEAD_ORDER and head:
            chosen.append(title_grams(head[0].get('title', '')))

    # 上位では「同一ソース」「同一イベント（地震の続報群など）」の上限を同時に満たすよう並べ替える
    # 家庭向けハウツーだけは分散処理で上位へ戻さない。その他の記事と他カテゴリは従来どおり。
    # 経済記事が7件未満でも全件保持し、ハウツーは経済記事の後ろに置く。
    arranged = {}
    for c, arts in result.items():
        if c == '経済':
            normal, home = [], []
            for a in arts:
                (home if _is_econ_home_article(a) else normal).append(a)
            arranged[c] = diversify(normal, events=event_groups(normal)) + home
        else:
            arranged[c] = diversify(arts, events=event_groups(arts))
    return arranged, lead_info, demoted

