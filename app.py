"""
My Daily News - Flask バックエンド
健司選定フィード / さくら設計UI / 悠翔設計コンテンツ
"""
import feedparser
import gc
import re
import time
import os
import json
import threading
import random
import urllib.error
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from flask import Flask, render_template, redirect

from content_data import (
    KOTOBA, SHUNSHUU_OPENERS, SHUNSHUU_CLOSERS, TODAY_SPECIAL, TODAY_SPECIAL_WIKI,
    _EXPERTS, _COMMENT_TEMPLATES,
)

JST = ZoneInfo('Asia/Tokyo')

app = Flask(__name__)


@app.after_request
def add_security_headers(resp):
    """セキュリティヘッダーを全レスポンスに付与"""
    resp.headers['X-Content-Type-Options']  = 'nosniff'
    resp.headers['X-Frame-Options']         = 'SAMEORIGIN'
    resp.headers['Referrer-Policy']         = 'strict-origin-when-cross-origin'
    resp.headers['Permissions-Policy']      = 'geolocation=(), microphone=()'
    # Cache-Control: HTML は short TTL、他は任せる
    if 'text/html' in resp.content_type:
        resp.headers['Cache-Control'] = 'no-cache, max-age=0'
    return resp


# ─── 健司選定 RSSフィード（NHKは各カテゴリ末尾に配置し偏りを抑制） ──

FEEDS = {
    # ※ 2026-11-26 に全URLの生存・鮮度（72h以内の記事あり）を再検証済み。
    #   NHK は旧 www3.nhk.or.jp/rss/news/ が 2026-08-08 で凍結され、www.nhk.or.jp/rss/news/ へ移転していた。
    #   移転後の番号: 0主要 1社会 2暮らし 3科学・文化 4政治 5経済 6国際 7スポーツ（各フィードの <title> で確認）。
    #   フィード追加・差替え時は必ず生存＋鮮度テストをすること。
    '主要': [
        ('朝日新聞',      'https://www.asahi.com/rss/asahi/newsheadlines.rdf'),
        ('毎日新聞',      'https://mainichi.jp/rss/etc/mainichi-flash.rss'),
        ('Yahoo!ニュース', 'https://news.yahoo.co.jp/rss/topics/top-picks.xml'),
        ('時事通信',      'https://www.jiji.com/rss/ranking.rdf'),
        ('TBS NEWS DIG',  'https://newsdig.tbs.co.jp/list/feed/rss'),
        ('NHK',           'https://www.nhk.or.jp/rss/news/cat0.xml'),   # 末尾
    ],
    '経済': [
        ('日経ビジネス',   'https://business.nikkei.com/rss/sns/nb.rdf'),  # 日経系を先頭に
        ('東洋経済',       'https://toyokeizai.net/list/feed/rss'),
        ('ダイヤモンドOL', 'https://diamond.jp/list/feed/rss/dol'),       # 旧 /list/feed/rss は301で空
        ('財経新聞',       'https://www.zaikei.co.jp/rss/main.xml'),       # 旧 .rdf は廃止。政治/社会セクションは無し・停止
        ('Bloomberg',     'https://feeds.bloomberg.com/markets/news.rss'),  # 英語・高信頼
        ('プレジデントOL', 'https://president.jp/list/rss'),
        ('朝日新聞 経済',  'https://www.asahi.com/rss/asahi/business.rdf'),
        ('Yahoo! 経済',    'https://news.yahoo.co.jp/rss/categories/business.xml'),
        ('NHK経済',        'https://www.nhk.or.jp/rss/news/cat5.xml'),  # 末尾
    ],
    '政治': [
        ('朝日新聞 政治', 'https://www.asahi.com/rss/asahi/politics.rdf'),
        # 政治専用フィードが無い媒体は、総合フィードを政治キーワードで絞り込む（_KEYWORD_FEEDS 参照）
        ('毎日新聞 政治', 'https://mainichi.jp/rss/etc/mainichi-flash.rss'),
        ('TBS 政治',      'https://newsdig.tbs.co.jp/list/feed/rss'),
        ('時事通信 政治', 'https://www.jiji.com/rss/ranking.rdf'),
        ('NHK政治',       'https://www.nhk.or.jp/rss/news/cat4.xml'),   # 末尾
    ],
    '国際': [  # 日本語ソース優先＋高信頼の海外ソース
        ('AFP BB News',        'http://feeds.afpbb.com/rss/afpbb/afpbbnews'),  # https は証明書不一致のため http
        ('BBC Japan',          'https://feeds.bbci.co.uk/japanese/rss.xml'),
        ('CNN.co.jp',          'https://feeds.cnn.co.jp/rss/cnn/cnn.rdf'),
        ('DW News',            'https://rss.dw.com/rdf/rss-en-world'),        # 英語・独公共放送
        ('ABC Australia',      'https://www.abc.net.au/news/feed/51120/rss.xml'),  # 英語・豪公共放送
        ('Yahoo! 国際',        'https://news.yahoo.co.jp/rss/categories/world.xml'),
        ('NHK国際',            'https://www.nhk.or.jp/rss/news/cat6.xml'),
    ],
    'IT・テック': [
        ('ITmedia',       'https://rss.itmedia.co.jp/rss/2.0/news_bursts.xml'),
        ('ITmedia AI+',   'https://rss.itmedia.co.jp/rss/2.0/aiplus.xml'),
        ('日経クロステック', 'https://xtech.nikkei.com/rss/index.rdf'),   # 日経IT部門
        ('GIGAZINE',      'https://gigazine.net/news/rss_2.0/'),
        ('Wired JP',      'https://wired.jp/rssfeeder/'),
        ('The Verge',     'https://www.theverge.com/rss/index.xml'),          # 英語・テック専門
        ('Bloomberg Tech', 'https://feeds.bloomberg.com/technology/news.rss'), # 英語・テック×経済
        ('CNET Japan',    'http://feeds.japan.cnet.com/rss/cnet/all.rdf'),
        ('Impress',       'https://www.watch.impress.co.jp/data/rss/1.0/ipw/feed.rdf'),
    ],
    '文化・科学': [
        ('現代ビジネス',   'https://gendai.media/list/feed/rss'),
        ('朝日新聞 文化',  'https://www.asahi.com/rss/asahi/culture.rdf'),
        ('朝日新聞 科学',  'https://www.asahi.com/rss/asahi/science.rdf'),
        ('Yahoo! 科学',    'https://news.yahoo.co.jp/rss/categories/science.xml'),
        ('sorae',          'https://sorae.info/feed'),
        ('NHK科学・文化',  'https://www.nhk.or.jp/rss/news/cat3.xml'),
    ],
    '国内・社会': [
        # 注：朝日・毎日は「主要」と重複のため除外（メモリ節約）
        ('Yahoo! 国内',   'https://news.yahoo.co.jp/rss/categories/domestic.xml'),
        ('TBS 社会',      'https://newsdig.tbs.co.jp/list/feed/rss'),
        ('NHK社会',       'https://www.nhk.or.jp/rss/news/cat1.xml'),
        ('NHK暮らし',     'https://www.nhk.or.jp/rss/news/cat2.xml'),
    ],
}

# 総合フィードをキーワードで絞り込むソース：(カテゴリ, ソース名) → 正規表現（タイトルに一致した記事のみ採用）
_POLITICS_RE = re.compile(
    r'首相|政府|内閣|官房長官|国会|与党|野党|自民|立憲|維新|公明|国民民主|共産|参院|衆院|参議院|衆議院|'
    r'議員|閣僚|大臣|外相|財務相|防衛相|総理|選挙|政権|知事選|都知事|予算案|法案|党首|幹事長|政調会長|問責|会談')
# 政治語を含んでいてもスポーツ・芸能の話題は除外（例:「首相杯」「国会議員野球大会」など）
# 災害の速報（例:「政府が官邸連絡室を設置 …震度5強」）は政府の語を含んでも社会面の話題なので除外する
_POLITICS_EXCLUDE_RE = re.compile(r'野球|サッカー|ソフトボール|バスケ|ラグビー|五輪|オリンピック|優勝|芸能|俳優|歌手|アイドル|'
                                  r'地震|震度|津波|噴火|豪雨|大雨|台風|大雪|竜巻|土砂災害')
_KEYWORD_EXCLUDE = {'政治': _POLITICS_EXCLUDE_RE}
_KEYWORD_FEEDS = {
    ('政治', '毎日新聞 政治'): _POLITICS_RE,
    ('政治', 'TBS 政治'):      _POLITICS_RE,
    ('政治', '時事通信 政治'): _POLITICS_RE,
}

# ─── キャッシュ ──────────────────────────────────────────────────

_cache: dict = {}
_cache_ts: float = 0.0
CACHE_TTL = 1800  # 30分

# ─── Pixabay API（画像フォールバック。Render環境変数 PIXABAY_API_KEY を設定） ──
PIXABAY_KEY = os.environ.get('PIXABAY_API_KEY', '')
_pixabay_cache:  dict = {}   # query → (list[str], 取得時刻)。URLは約24hで失効するためTTL管理
_pixabay_idx:    dict = {}   # query → 次に返すインデックス（呼び出しごとに異なる画像）
_PIXABAY_TTL          = 6 * 3600   # 6時間で再取得（Pixabay の /get/ URL 失効対策）
_kotoba_wiki_ok: dict = {}   # wiki_title → True/False（Wikipedia 存在確認キャッシュ）

# ─── Gemini API（概観・コメント生成。Render環境変数 GEMINI_API_KEY を設定） ──
GEMINI_KEY       = os.environ.get('GEMINI_API_KEY', '')
_ai_cache:         dict  = {}    # (旧) 概観テキストキャッシュ ※後方互換のため残置
_ai_cache_ts:      float = 0.0
_ai_comment_cache: dict  = {}    # (旧) 記事別コメントキャッシュ ※後方互換のため残置
_ai_batch_cache:   dict  = {}    # 全AIコンテンツ統合キャッシュ（overview+shasetsu+picks）
_ai_batch_ts:      float = 0.0
_ai_batch_lock             = threading.Lock()  # 同時呼び出し防止（429対策）
AI_CACHE_TTL             = 14400  # 4時間（2.5-flash は 250 RPD と少ないため延長）
# ワーカー再起動でメモリキャッシュが消えても API を叩き直さないようディスクにも保存
_AI_CACHE_FILE = os.path.join(os.environ.get('TMPDIR') or os.environ.get('TEMP') or '/tmp',
                              'asanagi_ai_cache.json')


def _load_ai_cache_from_disk() -> bool:
    """ディスクキャッシュを読み込み。TTL内なら True（グローバルに反映）"""
    global _ai_batch_cache, _ai_batch_ts
    try:
        with open(_AI_CACHE_FILE, encoding='utf-8') as f:
            saved = json.load(f)
        if time.time() - saved.get('ts', 0) < AI_CACHE_TTL and saved.get('data'):
            _ai_batch_cache = saved['data']
            _ai_batch_ts    = saved['ts']
            print('[DEBUG] AIキャッシュ: ディスクから復元成功')
            return True
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f'[WARN] AIキャッシュ復元失敗: {type(e).__name__}: {e}')
    return False


def _save_ai_cache_to_disk() -> None:
    try:
        with open(_AI_CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump({'ts': _ai_batch_ts, 'data': _ai_batch_cache}, f, ensure_ascii=False)
        print('[DEBUG] AIキャッシュ: ディスク保存完了')
    except Exception as e:
        print(f'[WARN] AIキャッシュ保存失敗: {type(e).__name__}: {e}')


# 429 時のフォールバックチェーン：flash が枯れたら flash-lite（無料枠が別カウント・上限も大きい）
# gemini-2.5-flash は 2026-12-01 で停止し、呼び出しは gemini-3.5-flash-lite へ自動転送される（公式 deprecations）。
# gemini-3.8-flash はこのプロジェクトの無料枠では 429（RESOURCE_EXHAUSTED）が続くため、
# 実際に生成できている gemini-3.5-flash-lite を主モデルにする（2026-12-03）。拒否・429・タイムアウト時は順に次のモデルへ。
# 環境変数 GEMINI_MODELS（カンマ区切り）でコード変更なしに順序を差し替えられる（例：枠が付いたら 3.8-flash を先頭へ）
_GEMINI_MODELS = [m.strip() for m in os.environ.get('GEMINI_MODELS', '').split(',') if m.strip()] \
    or ['gemini-3.5-flash-lite', 'gemini-2.5-flash-lite', 'gemini-3.8-flash']
_ai_last_model: str = ''   # 直近の生成に実際に使われたモデル（/health で公開）
_ai_last_source: str = ''  # 直近に表示した要約の出所（gemini / template_*）
_demoted: dict = {}     # カテゴリ外として末尾へ回した件数（/health で公開）
_lead_info: dict = {}   # カテゴリごとの先頭記事の選定内訳（/health で公開。調整用）
_ai_last_fallback: dict = {}  # 直近のフォールバック {source, reason, at}（/health で公開。原因調査用）
_ai_model_errors: dict = {}  # モデル → 直近の失敗理由（/health で公開。キーは含めない）


def _gemini_error_message(body_txt: str) -> str:
    """Gemini のエラー応答から status と message の冒頭だけを取り出す（URL のキー等は含まれない）"""
    try:
        err = json.loads(body_txt).get('error', {})
        return f"{err.get('status', '')}: {err.get('message', '')}"[:160]
    except Exception:
        return body_txt[:160]


def _call_claude(prompt: str, max_tokens: int = 300, models: list | None = None, record: bool = True) -> str:
    """Gemini REST API でテキスト生成（パッケージ不要）。失敗時は空文字。
    ※ gemini-2.5-flash は 2026-12-01 停止（3.5-flash-lite へ自動転送）。主モデルは 3.5-flash-lite（_GEMINI_MODELS 参照）
    ※ Gemini 3.6 以降は temperature / top_p / top_k を無視する（公式）ため送らない
    ※ 思考設定は 3.x では thinking_level（既定 medium）。旧 thinkingBudget の可否が未確認のため指定しない
    ※ 429・モデル拒否（400/403/404）時は次のモデルへ。全体の待ち時間は gunicorn timeout(120s) 内に収める
    """
    global _ai_last_model
    if not GEMINI_KEY:
        print('[DEBUG] GEMINI_KEY 未設定 → テンプレート使用')
        return ''

    body = json.dumps({
        'contents': [{'parts': [{'text': prompt}]}],
        'generationConfig': {'maxOutputTokens': max_tokens},
    }).encode()

    # 待ち時間：Render は gunicorn timeout(120s) 内に収める既定値。静的ビルドは環境変数で延長する
    deadline = time.time() + _env_hours('GEMINI_DEADLINE_SEC', 100)
    per_req  = _env_hours('GEMINI_TIMEOUT_SEC', 60)
    for model in (models or _GEMINI_MODELS):
        remain = deadline - time.time()
        if remain < 10:
            print('[WARN] Gemini: 時間切れのため以降のモデルを試さない')
            break
        url = (
            'https://generativelanguage.googleapis.com/v1beta'
            f'/models/{model}:generateContent?key={GEMINI_KEY}'
        )
        try:
            req = urllib.request.Request(
                url, data=body,
                headers={'Content-Type': 'application/json'},
                method='POST',
            )
            with urllib.request.urlopen(req, timeout=min(per_req, remain)) as resp:
                data = json.loads(resp.read())
                # 思考モデルは parts に思考の要約（thought: true）が混ざる場合があるため本文だけを連結
                parts = data['candidates'][0]['content']['parts']
                text = ''.join(p.get('text', '') for p in parts if not p.get('thought')).strip()
                if not text:
                    print(f'[WARN] Gemini 応答が空 ({model}, finishReason={data["candidates"][0].get("finishReason")})')
                    continue
                if record:   # 翻訳など補助用途の呼び出しは AI 要約のモデル表示に混ぜない
                    _ai_last_model = model
                _ai_model_errors.pop(model, None)
                print(f'[DEBUG] Gemini 生成成功 ({model}, {len(text)}文字)')
                return text
        except urllib.error.HTTPError as e:
            body_txt = e.read().decode()
            print(f'[WARN] Gemini API HTTPError {e.code} ({model}): {body_txt[:200]}')
            _ai_model_errors[model] = {'http': e.code, 'message': _gemini_error_message(body_txt),
                                       'at': int(time.time())}
            # 枠切れ(429)・このモデルを使えない(400/403/404)・Google 側の一時障害(500/502/503/504) → 次のモデルへ
            # （503 は混雑による一時エラーで実運用で多発していたため、テンプレートに落とさず下位モデルを試す）
            if e.code in (429, 400, 403, 404) or 500 <= e.code < 600:
                continue
            return ''
        except Exception as e:
            print(f'[WARN] Gemini API 失敗 ({model}): {type(e).__name__}: {e}')
            _ai_model_errors[model] = {'http': None, 'message': type(e).__name__, 'at': int(time.time())}
            continue   # タイムアウト・通信断・応答形式の異常も次のモデルで再挑戦
    print('[WARN] Gemini 全モデルで失敗 → テンプレートにフォールバック')
    return ''


def strip_html(text: str) -> str:
    return re.sub(r'<[^>]+>', '', text or '').replace('&nbsp;', ' ').replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>').strip()


# ─── Wikipedia サムネイル取得（きょうのことば・余白用） ──────────────

_wiki_img_cache: dict = {}


def get_wiki_thumb(title: str, lang: str = 'ja') -> str:
    """Wikipedia REST API でサムネイル画像URLを取得（メモリキャッシュ付き）"""
    if not title:
        return ''
    key = f'{lang}:{title}'
    if key in _wiki_img_cache:
        return _wiki_img_cache[key]
    try:
        api_url = (
            f'https://{lang}.wikipedia.org/api/rest_v1/page/summary/'
            f'{urllib.parse.quote(title)}'
        )
        req = urllib.request.Request(
            api_url,
            headers={'User-Agent': 'AsaNagi/1.0 (RSS Aggregator; contact: noreply@example.com)'}
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read())
            img = data.get('thumbnail', {}).get('source', '')
            _wiki_img_cache[key] = img
            return img
    except Exception as e:
        print(f'[WARN] Wikipedia image fetch 失敗 ({title}): {e}')
        _wiki_img_cache[key] = ''
        return ''


# ─── Pixabay 画像取得（Wikipedia に画像がない場合のフォールバック） ──────

def get_pixabay_image(query: str) -> str:
    """Pixabay API でキーワード検索し画像URLを返す（ウィジェット用フォールバック専用）。
    ※ Pixabay の /get/ URL は約24時間で失効するため 6h TTL で再取得する。
    ※ ニュース記事のサムネイルには使わない（内容と無関係な画像になるため。OGP を使う）
    """
    if not query or not PIXABAY_KEY:
        return ''
    # TTL 内キャッシュ → インデックスを進めて次のURLを返す
    cached = _pixabay_cache.get(query)
    if cached and time.time() - cached[1] < _PIXABAY_TTL:
        urls = cached[0]
        if not urls:
            return ''
        idx = _pixabay_idx.get(query, 0)
        _pixabay_idx[query] = (idx + 1) % len(urls)
        return urls[idx]
    try:
        params = urllib.parse.urlencode({
            'key':          PIXABAY_KEY,
            'q':            query,
            'lang':         'ja',
            'image_type':   'photo',
            'orientation':  'horizontal',
            'per_page':     5,
            'safesearch':   'true',
        })
        req = urllib.request.Request(
            f'https://pixabay.com/api/?{params}',
            headers={'User-Agent': 'AsaNagi/1.0 (RSS Aggregator; contact: noreply@example.com)'}
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read())
            hits = data.get('hits', [])
            urls = [h['webformatURL'] for h in hits if h.get('webformatURL')]
            _pixabay_cache[query] = (urls, time.time())
            _pixabay_idx[query]   = 1 % max(len(urls), 1)
            return urls[0] if urls else ''
    except Exception as e:
        print(f'[WARN] Pixabay fetch 失敗 ({query}): {e}')
        _pixabay_cache[query] = ([], time.time())
        return ''


# 日英変換マップ（頻出ニュースキーワード → 英語で Pixabay 精度向上）
_JP_EN: list[tuple[str, str]] = [
    ('地震', 'earthquake Japan'), ('台風', 'typhoon storm Japan'),
    ('災害', 'natural disaster'), ('洪水', 'flood disaster'),
    ('核', 'nuclear'), ('ミサイル', 'missile military'),
    ('漁業', 'fishing ocean'), ('農業', 'agriculture farm'),
    ('半導体', 'semiconductor chip technology'), ('AI', 'artificial intelligence technology'),
    ('人工知能', 'artificial intelligence'), ('量子', 'quantum technology'),
    ('宇宙', 'space universe'), ('ロケット', 'rocket launch'),
    ('株式', 'stock market finance'), ('株価', 'stock market charts'),
    ('円', 'Japanese yen currency exchange'), ('インフレ', 'inflation economy'),
    ('物価', 'prices shopping economy'), ('金利', 'interest rate finance'),
    ('銀行', 'bank finance'), ('貿易', 'trade international business'),
    ('企業', 'business company office'), ('工場', 'factory manufacturing'),
    ('電力', 'electricity power energy'), ('再生可能', 'renewable energy solar wind'),
    ('選挙', 'election voting democracy'), ('国会', 'parliament government'),
    ('外交', 'diplomacy international relations'), ('首脳', 'leaders summit diplomacy'),
    ('防衛', 'defense military'), ('安全保障', 'national security'),
    ('ロシア', 'Russia'), ('ウクライナ', 'Ukraine'), ('中国', 'China'),
    ('アメリカ', 'United States'), ('韓国', 'South Korea'), ('北朝鮮', 'North Korea'),
    ('医療', 'healthcare medicine hospital'), ('病院', 'hospital medical'),
    ('ワクチン', 'vaccine healthcare'), ('感染', 'infection virus disease'),
    ('教育', 'education school learning'), ('子ども', 'children school'),
    ('少子化', 'birth rate population Japan'), ('高齢', 'elderly aging Japan'),
    ('環境', 'environment nature green'), ('気候', 'climate change environment'),
    ('野球', 'baseball sport'), ('サッカー', 'soccer football sport'),
    ('スポーツ', 'sports athlete'), ('五輪', 'Olympics sports'),
    ('映画', 'cinema film movie'), ('音楽', 'music concert'),
    ('科学', 'science research laboratory'), ('宇宙', 'space astronomy'),
]

# カテゴリ別デフォルト検索語（マッチなしの最終フォールバック）
_CAT_DEFAULT: dict[str, str] = {
    '経済':     'Japan economy business finance',
    '政治':     'Japan politics government',
    '国際':     'world international diplomacy',
    'IT・テック': 'technology digital innovation',
    '文化・科学': 'Japan culture science',
    '国内・社会': 'Japan society people city',
    '主要':     'Japan news',
}


def extract_keyword(title: str, category: str = '') -> str:
    """記事タイトルから Pixabay 検索用キーワードを抽出（英語変換で精度向上）"""
    # 日英変換マップで最大2語を英語に変換
    en_parts: list[str] = []
    for jp, en in _JP_EN:
        if jp in title:
            en_parts.append(en)
            if len(en_parts) >= 2:
                break
    if en_parts:
        return ' '.join(en_parts)

    # 変換できなければカテゴリ別デフォルト
    if category in _CAT_DEFAULT:
        return _CAT_DEFAULT[category]

    # 最終フォールバック：記号除去した先頭20文字
    s = re.sub(r'[【】〔〕「」『』（）()\[\]《》！？!?、。・〜～…＝=＋+\-]', ' ', title)
    return re.sub(r'\s+', ' ', s).strip()[:20]


# ─── OGP 画像取得（バックグラウンド・非ブロッキング） ─────────────────
# 設計：ページ表示をブロックせず、バックグラウンドスレッドで og:image を取得・キャッシュ。
# 次のリクエスト時にキャッシュから補完して表示する。最大6並列・URL上限2000件。

_ogp_cache:    dict = {}   # URL → image URL（''は処理中マーク）
_ogp_fail:     dict = {}   # URL → 失敗時刻。TTL経過後に再試行する（恒久失敗キャッシュを防ぐ）
_OGP_FAIL_TTL          = 1800   # 失敗後30分で再試行
_ogp_lock              = threading.Lock()
_ogp_executor          = ThreadPoolExecutor(max_workers=4, thread_name_prefix='ogp')  # I/Oバウンドのため4並列


# og:image 取得を恒常的に拒否（403）するホスト。無駄なリクエストを避けカテゴリ別タイルで代替する
_OGP_BLOCKED_HOSTS = {'mainichi.jp'}


def _ogp_should_skip(link: str) -> bool:
    """取得済み・処理中・失敗直後（TTL内）のリンクはスキップ。呼び出し側でロック不要"""
    if urllib.parse.urlsplit(link or '').netloc.lower() in _OGP_BLOCKED_HOSTS:
        return True
    with _ogp_lock:
        if link in _ogp_cache:
            return True
        fail_ts = _ogp_fail.get(link)
        if fail_ts is not None:
            if time.time() - fail_ts < _OGP_FAIL_TTL:
                return True
            del _ogp_fail[link]   # TTL切れ → 再試行を許可
    return False

# og:image / twitter:image の抽出パターン（属性順不問）
_OGP_RE = [
    re.compile(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', re.I),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', re.I),
    re.compile(r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']', re.I),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']twitter:image["\']', re.I),
]
# og:image:width 抽出（小さすぎるアイコン画像をフィルタリング）
_OGP_WIDTH_RE = [
    re.compile(r'<meta[^>]+property=["\']og:image:width["\'][^>]+content=["\'](\d+)["\']', re.I),
    re.compile(r'<meta[^>]+content=["\'](\d+)["\'][^>]+property=["\']og:image:width["\']', re.I),
]
_OGP_MIN_WIDTH  = 200   # これ未満のピクセル幅は除外（アイコン・サムネイル等）
_OGP_CACHE_MAX  = 500   # キャッシュ上限（メモリ節約のため2000→500）
_OGP_CACHE_DROP = 100   # 上限超過時に削除する件数


def _fetch_ogp(url: str) -> None:
    """バックグラウンドで og:image を取得してキャッシュに保存（ページ表示をブロックしない）"""
    # 取得済みチェック（二重取得防止）
    with _ogp_lock:
        if url in _ogp_cache:
            return
        _ogp_cache[url] = ''   # 処理中マーク（他スレッドの重複起動を防ぐ）

    img = ''
    try:
        req = urllib.request.Request(
            url,
            headers={
                # NHK はボット風UAをタールピット（無応答）にするため通常ブラウザUAを使う
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36',
                'Accept':          'text/html,application/xhtml+xml',
                'Accept-Language': 'ja,en;q=0.8',
            }
        )
        # 先頭 48 KB を取得（DW 等は og:image が <head> 後方にあるため窓を拡大）
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read(49152)
        html = raw.decode('utf-8', errors='replace')
        for pat in _OGP_RE:
            m = pat.search(html)
            if m:
                img = clean_image_url(m.group(1))
                break
        # og:image:width が取得できた場合、小さすぎる画像（アイコン等）を除外
        if img:
            for wp in _OGP_WIDTH_RE:
                wm = wp.search(html)
                if wm:
                    try:
                        w = int(wm.group(1))
                        if w < _OGP_MIN_WIDTH:
                            print(f'[DEBUG] OGP 画像が小さすぎるためスキップ: width={w}px {url[:60]}')
                            img = ''
                    except ValueError:
                        pass
                    break
    except Exception as e:
        print(f'[WARN] OGP fetch 失敗: {url[:70]} → {e}')

    with _ogp_lock:
        # キャッシュ上限：超えたら古い件を削除（簡易 FIFO）
        if len(_ogp_cache) > _OGP_CACHE_MAX:
            for k in list(_ogp_cache.keys())[:_OGP_CACHE_DROP]:
                del _ogp_cache[k]
        if img:
            _ogp_cache[url] = img
        else:
            # 失敗は恒久キャッシュせず、処理中マークを外して失敗時刻を記録
            # → _OGP_FAIL_TTL 経過後に再試行される
            _ogp_cache.pop(url, None)
            _ogp_fail[url] = time.time()
            if len(_ogp_fail) > _OGP_CACHE_MAX:
                for k in list(_ogp_fail.keys())[:_OGP_CACHE_DROP]:
                    del _ogp_fail[k]

    if img:
        print(f'[DEBUG] OGP取得: {img[:80]}')


def _prefetch_ogp(news: dict) -> None:
    """news キャッシュ内の「画像なし記事」を一括で OGP プリフェッチ（バックグラウンド呼び出し用）"""
    count = 0
    for articles in news.values():
        for art in articles:
            link = art.get('link', '')
            if not link or link == '#' or art.get('image'):
                continue
            if _ogp_should_skip(link):
                continue
            _ogp_executor.submit(_fetch_ogp, link)
            count += 1
            if count >= 100:   # Pixabay撤去に伴い100件へ拡大（OGPが記事画像の主役）
                print(f'[DEBUG] OGP プリフェッチ: {count}件 起動（上限到達）')
                return
    print(f'[DEBUG] OGP プリフェッチ: {count}件 起動')


def _enqueue_missing_ogp(news: dict, limit: int = 30) -> None:
    """リクエストごとに OGP 未取得の記事を最大 limit 件キューに追加（キャッシュ更新外の補充用）"""
    count = 0
    for articles in news.values():
        for art in articles:
            if count >= limit:
                return
            link = art.get('link', '')
            if not link or link == '#' or art.get('image'):
                continue
            if _ogp_should_skip(link):
                continue
            _ogp_executor.submit(_fetch_ogp, link)
            count += 1
    if count:
        print(f'[DEBUG] _enqueue_missing_ogp: {count}件 追加フェッチ起動')


# ─── RSSエントリ画像取得 ──────────────────────────────────────────

def clean_image_url(url: str) -> str:
    """配信元の画像URLの崩れを直す。
    例: TBS の 'https://newsdig.ismcdn.jphttps://newsdig.ismcdn.jp/mwimgs/...'（ホストの二重連結）→ 後ろの完全なURLを採用。
    http(s) 以外・空は ''（カテゴリ別タイルで代替）"""
    url = (url or '').strip()
    starts = [m.start() for m in re.finditer(r'https?://', url)]
    if len(starts) > 1:
        url = url[starts[-1]:]
    if url.startswith('//'):
        url = 'https:' + url
    return url if url.startswith(('http://', 'https://')) else ''


def get_entry_image(entry) -> str:
    """feedparserエントリから画像URLを取り出す（NHK/Yahoo等の各種フォーマット対応）"""
    # 1. media:content（medium="video"は除外、それ以外はURLがあれば採用）
    for item in (entry.get('media_content') or []):
        if item.get('medium', 'image') == 'video':
            continue
        url = item.get('url', '')
        if url:
            return url

    # 2. media:thumbnail
    for item in (entry.get('media_thumbnail') or []):
        url = item.get('url', '')
        if url:
            return url

    # 3. enclosures（type が image/* のもの）
    for enc in (entry.get('enclosures') or []):
        if enc.get('type', '').startswith('image/'):
            url = enc.get('url', enc.get('href', ''))
            if url:
                return url

    # 4. links（rel="enclosure" で type が image/*）
    for link in (entry.get('links') or []):
        if link.get('rel') == 'enclosure' and link.get('type', '').startswith('image/'):
            url = link.get('href', '')
            if url:
                return url

    # 5. content[0].value の <img>（The Verge 等の全文フィード）
    for c in (entry.get('content') or []):
        val = c.get('value', '')
        if val:
            m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', val, re.I)
            if m:
                return m.group(1)

    # 6. summary / description の <img>
    raw = (entry.get('summary') or entry.get('description') or '')
    if raw:
        m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', raw, re.I)
        if m:
            return m.group(1)

    return ''


# ─── 日付フォーマット ─────────────────────────────────────────────

_WDAY_EN = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']


# 鮮度フィルタ：公開から FRESH_HOURS 時間以内の記事のみ取り込み・表示する
def _env_hours(name: str, default: int) -> int:
    try:
        v = int(os.environ.get(name, default))
        return v if v > 0 else default
    except (TypeError, ValueError):
        return default


FRESH_HOURS = _env_hours('FRESH_HOURS', 72)
# 公開URL（og:url 用）。静的版は GitHub Pages、未設定時は従来の Render
SITE_URL = os.environ.get('SITE_URL', 'https://my-news-yqvv.onrender.com/')   # Render の環境変数で変更可（既定72時間）

# フィード別の死活記録（/health で公開）。キー: 'カテゴリ/ソース名'
_feed_status: dict = {}


def _record_feed(category: str, source: str, url: str, **info) -> None:
    """フィード取得結果を記録する。state: ok / stale(全記事が古い) / empty(0件・HTTPエラー) / error(例外)"""
    _feed_status[f'{category}/{source}'] = {'url': url, 'checked_at': int(time.time()), **info}


def entry_datetime(entry):
    """エントリの公開日時を JST の datetime で返す。取得できなければ None。

    RSS 2.0 は published_parsed だが、RDF/RSS1.0（朝日・日経・CNN・ITmedia系など）は
    dc:date が updated_parsed にのみ入るため、そちらにもフォールバックする。
    """
    for key in ('published_parsed', 'updated_parsed'):
        t = entry.get(key)
        if t:
            try:
                return datetime(*t[:6], tzinfo=timezone.utc).astimezone(JST)
            except Exception:
                continue
    return None


def is_fresh(ts, now: float | None = None) -> bool:
    """ts（epoch秒）が FRESH_HOURS 以内か。ts 不明（None）は古い扱い。"""
    if ts is None:
        return False
    now = time.time() if now is None else now
    return -3600 <= now - ts <= FRESH_HOURS * 3600  # 未来側は時計ずれ1hまで許容


def fmt_published(entry) -> str:
    """feedparserエントリの公開日時を JST の 'YYYY/MM/DD(Tue) HH:MM' 形式で返す"""
    dt = entry_datetime(entry)
    if dt:
        return f'{dt.strftime("%Y/%m/%d")}({_WDAY_EN[dt.weekday()]}) {dt.strftime("%H:%M")}'
    return entry.get('published', '')


# ─── 英語ソースの自動翻訳（非公式Google翻訳・キー不要） ──────────────
# Bloomberg / The Verge / DW / ABC など英語のみのソースは見出し・要約を日本語化する。
# 翻訳結果はプロセス内キャッシュに永続保持（同一テキストは1回だけ翻訳）。

_ENGLISH_SOURCES = {'Bloomberg', 'Bloomberg Tech', 'The Verge', 'DW News', 'ABC Australia'}
_trans_cache: dict = {}   # 原文 → 訳文


def _translate_lines(lines: list[str]) -> list[str]:
    """英語テキストのリストを一括で日本語に翻訳（改行区切りで1リクエスト）。
    失敗時は原文をそのまま返す。各要素はキャッシュして再翻訳を避ける。
    """
    if not lines:
        return []
    # 未キャッシュのものだけ翻訳対象に
    todo = [ln for ln in lines if ln and ln not in _trans_cache]
    if todo:
        # 改行が要素境界になるので、各要素内の改行は空白に潰す
        safe = [re.sub(r'\s+', ' ', t).strip() for t in todo]
        try:
            params = urllib.parse.urlencode({
                'client': 'gtx', 'sl': 'en', 'tl': 'ja', 'dt': 't',
                'q': '\n'.join(safe),
            })
            req = urllib.request.Request(
                f'https://translate.googleapis.com/translate_a/single?{params}',
                headers={'User-Agent': 'Mozilla/5.0'},
            )
            # 共有IP（GitHub Actions 等）では 429 が出やすいため、少し待って1回だけ再試行
            for attempt in range(2):
                try:
                    with urllib.request.urlopen(req, timeout=8) as r:
                        data = json.loads(r.read())
                    break
                except urllib.error.HTTPError as he:
                    if he.code != 429 or attempt:
                        raise
                    time.sleep(2 + random.random() * 2)
            joined = ''.join(seg[0] for seg in data[0] if seg and seg[0])
            out = joined.split('\n')
            if len(out) == len(safe):
                for orig, ja in zip(todo, out):
                    _trans_cache[orig] = ja.strip()
                print(f'[DEBUG] 翻訳成功: {len(todo)}件')
            else:
                # 行数がズレたら安全側で原文維持（部分的な誤対応を防ぐ）
                print(f'[WARN] 翻訳: 行数不一致 in={len(safe)} out={len(out)} → 原文維持')
                for orig in todo:
                    _trans_cache[orig] = orig
        except Exception as e:
            # 失敗はキャッシュしない（原文のまま表示し、次回の取得で再翻訳する）
            print(f'[WARN] 翻訳失敗: {type(e).__name__}: {e}')
    return [_trans_cache.get(ln, ln) for ln in lines]


def fetch_feed(source: str, url: str, category: str = '') -> list:
    try:
        feed = feedparser.parse(url)
        http = getattr(feed, 'status', None)
        # feedparser が XML 解析エラーを検出した場合はログ
        if getattr(feed, 'bozo', False):
            bozo_exc = getattr(feed, 'bozo_exception', None)
            if bozo_exc and feed.entries:
                print(f'[WARN] {source} 不正XML（エントリ取得済み）: {type(bozo_exc).__name__}')
            elif not feed.entries:
                print(f'[WARN] {source} 解析失敗: {bozo_exc}')
                _record_feed(category, source, url, state='empty', http=http, entries=0, fresh=0,
                             error=type(bozo_exc).__name__ if bozo_exc else None)
                return []
        if not feed.entries:
            print(f'[WARN] {source} エントリ0件（HTTP {http or "?"}）: {url}')
            _record_feed(category, source, url, state='empty', http=http, entries=0, fresh=0)
            return []

        # 鮮度フィルタ（取り込み側）：公開から FRESH_HOURS 以内のみ採用し、新しい順に並べる。
        # 更新が止まったフィード（例: NHK が 2026-08-08 で凍結）の古い記事をここで遮断する。
        now_ts = time.time()
        kw_re = _KEYWORD_FEEDS.get((category, source))
        dated = []
        newest_ts = None   # フィード内の最新記事（鮮度に関係なく）。更新停止の検知用
        fresh_cnt = 0
        for entry in feed.entries:
            dt = entry_datetime(entry)
            ts = dt.timestamp() if dt else None
            if ts is not None and (newest_ts is None or ts > newest_ts):
                newest_ts = ts
            if not is_fresh(ts, now_ts):
                continue
            fresh_cnt += 1
            # 判定はタイトルのみ（要約には関連記事の定型文が混ざり誤爆するため）
            if kw_re:
                t = entry.get('title', '')
                ex_re = _KEYWORD_EXCLUDE.get(category)
                if not kw_re.search(t) or (ex_re and ex_re.search(t)):
                    continue   # キーワード絞り込みフィード：カテゴリ外の記事は採用しない
            dated.append((ts, entry))
        dated.sort(key=lambda x: x[0], reverse=True)
        _record_feed(category, source, url,
                     state='ok' if fresh_cnt else 'stale', http=http,
                     entries=len(feed.entries), fresh=fresh_cnt, adopted=len(dated),
                     newest_age_h=round((now_ts - newest_ts) / 3600, 1) if newest_ts else None)
        dropped = len(feed.entries) - len(dated)
        if dropped:
            print(f'[DEBUG] fetch_feed: {source} 古い/日時不明 {dropped}/{len(feed.entries)}件を除外')

        articles = []
        for ts, entry in dated[:6]:  # メモリ節約のため8→6に削減
            raw     = entry.get('summary', entry.get('description', ''))
            summary = strip_html(raw)
            title   = entry.get('title', '（タイトルなし）')
            image   = clean_image_url(get_entry_image(entry))
            # RSS に画像がなければ OGP バックグラウンド取得に任せる
            # （Pixabay は内容と無関係な画像＋URL失効があるため記事には使わない）
            pub = fmt_published(entry)
            articles.append({
                'title':     title,
                'link':      safe_link(entry.get('link', '')),
                'summary':   summary[:220] + '…' if len(summary) > 220 else summary,
                'published': pub,
                'ts':        ts,        # epoch秒（鮮度判定・並び替え用）
                'source':    source,
                'image':     image,
            })

        # 英語ソースは見出し＋要約を一括翻訳（1フィード=1リクエスト）
        if source in _ENGLISH_SOURCES and articles:
            n = len(articles)
            payload = [a['title'] for a in articles] + [a['summary'] for a in articles]
            ja = _translate_lines(payload)
            for i, a in enumerate(articles):
                if a['title'] in _trans_cache and (not a['summary'] or a['summary'] in _trans_cache):
                    if ja[i] and ja[i] != a['title']:
                        a['orig_title'] = a['title']   # 原文の見出し（不自然な訳の確認用に併記する）
                    a['title']   = ja[i] or a['title']
                    a['summary'] = ja[n + i] or a['summary']
                    a['source']  = f'{source}（翻訳）'
                else:
                    # Google 翻訳に失敗（共有IPでの 429 等）→ get_all_news で Gemini による一括翻訳に回す
                    a['_needs_trans'] = True
                    a['_src_name']    = source
        return articles
    except Exception as e:
        print(f'[WARN] {source} 取得失敗: {e}')
        _record_feed(category, source, url, state='error', http=None, entries=0, fresh=0,
                     error=f'{type(e).__name__}: {e}'[:120])
        return []


# Google 翻訳の代替（GitHub Actions 等の共有IPでは 429 で拒否されるため）。
# 1ビルド1コールにまとめ、結果は _trans_cache に入れてビルド間で使い回す（新着分だけ翻訳）。
_TRANS_GEMINI_MODELS = ['gemini-3.5-flash-lite', 'gemini-2.5-flash-lite']   # 翻訳は軽量モデルで十分
_TRANS_GEMINI_MAX    = 80    # 1コールで翻訳する最大行数


def _gemini_translate(lines: list[str]) -> dict:
    """英文のリストを Gemini で日本語化し {原文: 訳文} を返す。失敗・件数不一致は空 dict"""
    if not lines or not GEMINI_KEY:
        return {}
    prompt = (
        'あなたはニュース翻訳者です。次の JSON 配列の各要素（英語ニュースの見出しまたは要約）を、'
        '日本語ニュースとして自然な文に翻訳してください。\n'
        '- 固有名詞は一般的な日本語表記に。訳注や補足は付けない\n'
        '- 出力は同じ順序・同じ要素数の JSON 文字列配列のみ（コードブロック不要）\n\n'
        + json.dumps(lines, ensure_ascii=False)
    )
    raw = _call_claude(prompt, max_tokens=8192, models=_TRANS_GEMINI_MODELS, record=False)
    if not raw:
        return {}
    raw = re.sub(r'^```(?:json)?\s*|\s*```$', '', raw.strip())
    try:
        out = json.loads(raw)
    except ValueError as e:
        print(f'[WARN] _gemini_translate: JSON解析失敗: {e} raw={raw[:120]!r}')
        return {}
    if not isinstance(out, list) or len(out) != len(lines):
        print(f'[WARN] _gemini_translate: 件数不一致 in={len(lines)} out={len(out) if isinstance(out, list) else type(out).__name__}')
        return {}
    return {src: str(ja).strip() for src, ja in zip(lines, out) if isinstance(ja, str) and ja.strip()}


def translate_pending_with_gemini(result: dict) -> None:
    """_needs_trans の記事（Google 翻訳失敗分）を Gemini で一括翻訳して差し替える。
    翻訳できなかった記事は原文のまま（ソース名に（翻訳）を付けない）。"""
    pending = [a for arts in result.values() for a in arts if a.get('_needs_trans')]
    if not pending:
        return
    # 新しい順に、上限行数まで（見出し＋要約で2行/記事）
    pending.sort(key=lambda a: a.get('ts') or 0, reverse=True)
    lines: list[str] = []
    for a in pending:
        for ln in (a['title'], a['summary']):
            if ln and ln not in _trans_cache and ln not in lines and len(lines) < _TRANS_GEMINI_MAX:
                lines.append(ln)
    got = _gemini_translate(lines)
    _trans_cache.update(got)
    done = 0
    for a in pending:
        t, sm = a['title'], a['summary']
        if t in _trans_cache and (not sm or sm in _trans_cache):
            if _trans_cache[t] != t:
                a['orig_title'] = t
            a['title']   = _trans_cache[t]
            a['summary'] = _trans_cache.get(sm, sm)
            a['source']  = f"{a['_src_name']}（翻訳）"
            done += 1
        a.pop('_needs_trans', None)
        a.pop('_src_name', None)
    print(f'[DEBUG] translate_pending_with_gemini: 対象={len(pending)}件 依頼={len(lines)}行 '
          f'訳出={len(got)}行 → 翻訳済み={done}件')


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
    import math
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
    import math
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


def demote_off_topic(category: str, articles: list) -> tuple[list, int]:
    """カテゴリ外と判定した記事を（順序を保って）末尾へ。(並べ替え後, 件数) を返す"""
    pat = _OFF_TOPIC.get(category)
    if not pat:
        return articles, 0
    on, off = [], []
    for a in articles:
        (off if pat.search(_TRAILING_SRC_RE.sub('', a.get('title', '')) + ' ' + _ATTRIB_TAIL(a)) else on).append(a)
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


# ─── 個人の関心テーマ（バッジと「あなた向け」枠） ──────────────────────
# interests.json のテーマに見出しが一致した記事に「★ テーマ名」のバッジを付け、
# 最大3件の「あなた向け」枠を作る。フィルターバブルを避けるため、各カテゴリの並び順は変えない
# （関心度は「あなた向け」枠の中での選定にだけ使う）。
FOR_YOU_MAX = 3
FOR_YOU_FRESH_HOURS = 24   # 「あなた向け」は1日以内の記事から選ぶ
INTERESTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'interests.json')


def load_interests(path: str = INTERESTS_FILE) -> list:
    """[(label, pattern, exclude|None, categories|None)] を返す。ファイルが無い・壊れている場合は空（機能を無効化）"""
    try:
        with open(path, encoding='utf-8') as f:
            themes = json.load(f).get('themes', [])
        global _INTEREST_HOME
        _INTEREST_HOME = {t['label']: set(t.get('home') or []) for t in themes if t.get('label')}
        return [(t['label'], re.compile(t['pattern']), re.compile(t['exclude']) if t.get('exclude') else None,
                 set(t['categories']) if t.get('categories') else None)
                for t in themes if t.get('label') and t.get('pattern')]
    except FileNotFoundError:
        return []
    except Exception as e:
        print(f'[WARN] load_interests: {path} 読み込み失敗: {type(e).__name__}: {e}')
        return []


_INTEREST_HOME: dict = {}   # テーマ → 本来のカテゴリ（「あなた向け」の選定で加点）
FOR_YOU_HOME_BONUS = 0.6
_INTERESTS = load_interests()


def match_interest(title: str, category: str = '', interests: list | None = None) -> str:
    """見出しに一致した最初の関心テーマ名（無ければ ''）。末尾の配信元（(共同通信) 等）は判定に使わない。
    テーマに categories があれば、そのカテゴリの記事だけを対象にする"""
    t = _TRAILING_SRC_RE.sub('', title or '')
    for label, pat, ex, cats in (_INTERESTS if interests is None else interests):
        if cats and category not in cats:
            continue
        if pat.search(t) and not (ex and ex.search(t)):
            return label
    return ''


def pick_for_you(news: dict, now: float, limit: int = FOR_YOU_MAX) -> list:
    """関心テーマに一致した記事から、重要度（lead_score）の高い順に、各テーマ1件まで最大 limit 件。
    - テーマ本来のカテゴリの記事を加点（例：中国の対日感情記事で「アニメ」が出てくるだけの国際記事より、
      文化・IT の新作アニメ記事を優先）
    - 各カテゴリの先頭（要約下のカードで既に出ている記事）と、それと同じ出来事の記事は除く（上部で同じ話題を重ねない）"""
    lead_arts = [arts[0] for arts in news.values() if arts]
    leads = {a.get('link') for a in lead_arts}
    lead_grams = [title_grams(a.get('title', '')) for a in lead_arts]
    cands, seen = [], set()
    for cat, arts in news.items():
        for a in arts:
            link = a.get('link')
            if not a.get('interest') or link in leads or link in seen:
                continue
            if now - (a.get('ts') or 0) > FOR_YOU_FRESH_HOURS * 3600:
                continue
            g = title_grams(a.get('title', ''))
            if any(shared_tokens(g, lg) >= EVENT_MIN_SHARED for lg in lead_grams):
                continue
            seen.add(link)
            sc = lead_score(a, a.get('coverage', 0), now, cat)['score']
            if cat in _INTEREST_HOME.get(a['interest'], ()):
                sc += FOR_YOU_HOME_BONUS
            cands.append((sc, a))
    cands.sort(key=lambda x: x[0], reverse=True)
    out, used = [], set()
    for _sc, a in cands:
        if a['interest'] in used:
            continue
        used.add(a['interest'])
        out.append(a)
        if len(out) >= limit:
            break
    return out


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


def safe_link(link: str) -> str:
    """http(s) 以外のスキーム（javascript: / data: など）のリンクは '#' に置き換える。
    RSS は外部データなので、href や window.open に渡す前にここで無害化する。"""
    link = (link or '').strip()
    try:
        scheme = urllib.parse.urlsplit(link).scheme.lower()
    except ValueError:
        return '#'
    return link if scheme in ('http', 'https') else '#'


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


def get_all_news() -> dict:
    global _cache, _cache_ts
    if time.time() - _cache_ts < CACHE_TTL and _cache:
        return _cache

    # ── 全フィードを並列取得（max_workers=6：512MB制限内でバランス）──
    # 35フィードを逐次→並列にすることで10〜30秒→3〜6秒程度に短縮
    tasks: list[tuple[str, str, str]] = [
        (src, url, category)
        for category, sources in FEEDS.items()
        for src, url in sources
    ]

    # フィード取得用スレッドプール（使い捨て：メモリ解放のため with で閉じる）
    raw_results: dict[tuple[str, str], list] = {}  # (category, src) → articles
    with ThreadPoolExecutor(max_workers=6, thread_name_prefix='feed') as pool:
        future_map = {
            pool.submit(fetch_feed, src, url, cat): (src, url, cat)
            for src, url, cat in tasks
        }
        for future in as_completed(future_map):
            src, url, cat = future_map[future]
            try:
                raw_results[(cat, src)] = future.result()
            except Exception as e:
                print(f'[WARN] {src} 並列取得例外: {e}')
                raw_results[(cat, src)] = []

    # カテゴリごとに公開日時の降順で整形（先頭＝最新記事）
    result = {}
    for category, sources in FEEDS.items():
        merged = [a for src, _ in sources for a in raw_results.get((category, src), [])]
        merged.sort(key=lambda a: a.get('ts') or 0, reverse=True)
        result[category] = merged

    translate_pending_with_gemini(result)        # Google 翻訳に失敗した英語記事を Gemini で一括翻訳
    idf = build_title_idf(result)                # 見出し類似度の重み（このビルドの全見出しから）
    result = dedupe_across_categories(result, idf)   # カテゴリ横断の同一記事を除去（リンク一致＋ほぼ同じ見出し）
    result = {c: fold_duplicates(arts, idf) for c, arts in result.items()}   # 他社の同じ記事を代表1件に畳む
    # 上位7件で「同一ソース2件まで」「同一イベント（地震の続報群など）2件まで」を同時に満たすよう並べ替え
    # 先頭記事を重要度スコアで選ぶ（diversify は先頭をそのまま残すので、その前に行う）
    global _lead_info
    cov, now = coverage_counts(result), time.time()
    _lead_info = {}
    _demoted.clear()
    for c in list(result):
        for a in result[c]:
            a['coverage'] = cov.get(id(a), 0)   # 「あなた向け」枠の重要度計算でも使う
        result[c], n_off = demote_off_topic(c, result[c])
        if n_off:
            _demoted[c] = n_off
    chosen: list = []   # 先に決めたカテゴリ先頭の見出しトークン
    for c in sorted(result, key=lambda c: LEAD_ORDER.index(c) if c in LEAD_ORDER else len(LEAD_ORDER)):
        n_on = len(result[c]) - _demoted.get(c, 0)   # カテゴリ外の記事は先頭候補にしない
        head, info = pick_lead(result[c][:n_on], cov, now, c, avoid=chosen if c in LEAD_ORDER else None)
        result[c] = head + result[c][n_on:]
        _lead_info[c] = info
        if c in LEAD_ORDER and head:
            chosen.append(title_grams(head[0].get('title', '')))
    result = {c: diversify(arts, events=event_groups(arts)) for c, arts in result.items()}
    _cache = result
    _cache_ts = time.time()
    # RSSに画像がない記事の og:image をバックグラウンドで非同期取得（ページ表示をブロックしない）
    threading.Thread(target=_prefetch_ogp, args=(result,), daemon=True).start()
    gc.collect()   # キャッシュ更新後に不要オブジェクトを明示的に回収
    print('[DEBUG] get_all_news: 並列取得完了・GC実行')
    return result


# ─── きょうのことば・春秋コラム（固定データは content_data.py） ──────────

def get_shunshuu(news: dict) -> dict:
    """悠翔設計：余白コラム（書き出し＋RSS記事の橋渡し）"""
    day = datetime.now(JST).timetuple().tm_yday
    opener_item = SHUNSHUU_OPENERS[day % len(SHUNSHUU_OPENERS)]
    closer_item = SHUNSHUU_CLOSERS[day % len(SHUNSHUU_CLOSERS)]
    # 文化・科学 → 国内・社会 → 経済 の優先度で記事を選ぶ
    pool = (news.get('文化・科学', []) +
            news.get('国内・社会', []) +
            news.get('経済', []))
    article = pool[0] if pool else None
    # opener が dict 形式（text / wiki）か文字列かに対応
    if isinstance(opener_item, dict):
        opener_text = opener_item.get('text', '')
        opener_wiki = opener_item.get('wiki', '')
    else:
        opener_text = opener_item
        opener_wiki = ''
    # closer が dict 形式（text / attr）か文字列かに対応
    if isinstance(closer_item, dict):
        closer_text = closer_item.get('text', '')
        closer_attr = closer_item.get('attr', '')
    else:
        closer_text = closer_item
        closer_attr = ''
    # 余白の画像：opener の内容を最優先にする
    # ① opener に Wikipedia タイトルがあれば Wikipedia サムネ
    # ② なければ opener テキストのキーワードで Pixabay
    # ③ どちらもなければ記事画像（記事は内容が無関係なことが多いため最後）
    image = ''
    if opener_wiki:
        image = get_wiki_thumb(opener_wiki)
    if not image and PIXABAY_KEY and opener_text:
        image = get_pixabay_image(extract_keyword(opener_text))
    if not image and article and article.get('image'):
        image = article['image']
    return {
        'opener':      opener_text,
        'closer':      closer_text,
        'closer_attr': closer_attr,
        'article':     article,
        'image':       image,
    }


# ─── 今日は何の日（固定データは content_data.py） ─────────────────────

def get_today_special() -> dict:
    """今日の日付（MMDD）に対応するイベント名と Wikipedia URL を辞書で返す"""
    key  = datetime.now(JST).strftime('%m%d')
    text = TODAY_SPECIAL.get(key, '')
    if not text:
        return {}
    wiki_title = TODAY_SPECIAL_WIKI.get(key, '')
    wiki_url   = (
        f'https://ja.wikipedia.org/wiki/{urllib.parse.quote(wiki_title)}'
        if wiki_title else ''
    )
    return {'text': text, 'wiki_url': wiki_url}


# ─── 今日のニュース全体像（テンプレート生成） ────────────────────────

_OV_INTROS = [
    "{date}の朝、国内外で複数の重要な動きが同時進行しています。",
    "本日{date}のニュースを俯瞰すると、互いに連動する幾つかの潮流が見えてきます。",
    "今朝の主要ニュースを横断すると、いくつかの共通テーマが浮かび上がります。",
    "世界と日本が交差する{date}、多岐にわたるニュースが動いています。",
    "{date}、政治・経済・国際それぞれの領域で、注目すべき動きが続いています。",
]
_OV_ECON = [
    "経済面では、企業業績や金融政策を巡る動きが引き続き注目を集めています。",
    "マクロ経済では、物価と金利の動向が市場参加者の関心を集めています。",
    "金融・産業の現場では、円相場と企業収益の連動が改めて焦点となっています。",
    "国内経済では、消費の回復ペースと賃金上昇の持続性が問われています。",
]
_OV_POL = [
    "政治では、政策決定のスピードと透明性を問う声が高まっています。",
    "国内政治では、与野党の攻防が各政策領域で続いています。",
    "政策の現場では、複数の重要法案の行方が注目されています。",
    "政治面では、内外からの圧力を受けながら政府の対応が試されています。",
]
_OV_INT = [
    "国際情勢では、地政学的リスクが各国の経済・外交判断に影響を与えています。",
    "世界では、複数の地域で緊張状態が続いており、日本への波及も注目されます。",
    "外交面では、同盟国間の連携強化と新興国との関係再構築が同時進行しています。",
    "国際社会では、多国間の利害調整が難しさを増しています。",
]
_OV_TECH = [
    "テクノロジー分野では、AI・半導体を軸とした覇権争いが加速しています。",
    "IT・デジタル領域では、規制整備と技術革新の速度差が社会課題となっています。",
    "テック業界では、生成AIの普及に伴う産業構造の変化が続いています。",
    "デジタル化の波は社会全体に及んでおり、制度側の追随が急がれています。",
]
_OV_SOC = [
    "社会面では、少子化・人口動態に関連した政策論争が活発化しています。",
    "生活に密着した社会課題では、格差・医療・環境を巡る議論が続いています。",
    "国内の社会動向では、働き方と生活コストを巡る関心が高まっています。",
]
_OV_CLOSINGS = [
    "各分野の動きは密接に絡み合っており、今日一日の展開に注目です。",
    "これらの潮流は相互に影響し合っており、一つの変化が連鎖的な波及をもたらす可能性があります。",
    "点と点がつながる瞬間を意識しながら、今日のニュースを追ってみてください。",
    "横断的にニュースを捉えることで、今日の「時代の文脈」が見えてきます。",
    "それぞれの動きは独立しているように見えて、深いところで繋がっています。",
]

_CAT_META = [
    ('経済',     '💹', '#d97706'),
    ('政治',     '🏛', '#7c3aed'),
    ('国際',     '🌏', '#2563eb'),
    ('IT・テック', '💻', '#059669'),
    ('国内・社会', '🏙', '#0891b2'),
    ('文化・科学', '🎭', '#db2777'),
]


def _detect_themes(news: dict) -> list[str]:
    """ニュースタイトル群からテーマを検出"""
    all_titles = []
    for articles in news.values():
        all_titles.extend([a['title'] for a in articles[:3]])
    full = ' '.join(all_titles)
    themes: list[str] = []
    if any(kw in full for kw in ['経済', '株', '円', '物価', '金利', '市場', 'GDP',
                                   '財政', '予算', '決算', '景気', '賃金', '業績']):
        themes.append('経済')
    if any(kw in full for kw in ['政治', '政府', '内閣', '首相', '選挙', '国会',
                                   '与党', '野党', '法案', '政策', '大臣']):
        themes.append('政治')
    if any(kw in full for kw in ['米国', 'アメリカ', '中国', 'ロシア', '国際',
                                   '外交', 'NATO', '国連', '紛争', 'ウクライナ', '台湾']):
        themes.append('国際')
    if any(kw in full for kw in ['AI', 'IT', 'テクノロジー', '半導体', 'デジタル',
                                   'DX', 'サイバー', 'クラウド', '生成']):
        themes.append('テクノロジー')
    if any(kw in full for kw in ['社会', '事件', '災害', '医療', '環境',
                                   '少子化', '福祉', '労働', '介護', '教育']):
        themes.append('社会')
    return themes if themes else ['経済', '社会']


def _template_summary(day: int, date_str: str, themes: list[str]) -> str:
    """Claude 不使用時のテンプレートフォールバック"""
    intro   = _OV_INTROS[day % len(_OV_INTROS)].format(date=date_str)
    body: list[str] = []
    if '経済'        in themes: body.append(_OV_ECON[day % len(_OV_ECON)])
    if '政治'        in themes: body.append(_OV_POL[day  % len(_OV_POL)])
    if '国際'        in themes: body.append(_OV_INT[day  % len(_OV_INT)])
    if 'テクノロジー' in themes: body.append(_OV_TECH[day % len(_OV_TECH)])
    if '社会'        in themes: body.append(_OV_SOC[day  % len(_OV_SOC)])
    closing = _OV_CLOSINGS[day % len(_OV_CLOSINGS)]
    parts = [intro] + body[:3] + [closing]
    return ''.join(parts)


def generate_news_overview(news: dict) -> dict:
    """全カテゴリのニュースを横断分析し、主要ニュース整理テキストを生成する"""
    global _ai_cache, _ai_cache_ts
    day = datetime.now(JST).timetuple().tm_yday
    now = datetime.now(JST)

    # ゼロパディングなし・曜日付き日付文字列
    wday     = WEEKDAY_JP[now.weekday()]
    date_str = f"{now.month}月{now.day}日({wday})"

    themes     = _detect_themes(news)
    highlights = []
    for cat, emoji, color in _CAT_META:
        arts = news.get(cat, [])
        if arts:
            highlights.append({'category': cat, 'emoji': emoji,
                                'color': color, 'article': arts[0]})

    # ── AI 概観テキスト（30分キャッシュ）────────────────────────────
    if GEMINI_KEY and time.time() - _ai_cache_ts < CACHE_TTL and 'overview' in _ai_cache:
        summary = _ai_cache['overview']
        source  = 'gemini_cached'
        print('[DEBUG] generate_news_overview: キャッシュ済み Gemini テキストを使用')
    elif GEMINI_KEY:
        print(f'[DEBUG] generate_news_overview: GEMINI_KEY 設定済み ({len(GEMINI_KEY)}文字) → API 呼び出し開始')
        cat_lines = []
        for cat in ['主要', '経済', '政治', '国際', 'IT・テック', '国内・社会']:
            arts = news.get(cat, [])
            titles = [a['title'] for a in arts[:3]]
            if titles:
                cat_lines.append(f"【{cat}】{'／'.join(titles)}")
        prompt = (
            f"本日{date_str}の主要ニュースです：\n"
            + '\n'.join(cat_lines)
            + "\n\n上記のニュース群を踏まえ、今日の全体的な動向を3〜4文で自然な日本語で分析してください。"
              "カテゴリをまたいで関連する点があれば指摘してください。"
              "文体は新聞コラムのように知的で読みやすく。"
              "冒頭に日付や「本日は」は不要です。敬体（です・ます調）で書いてください。"
        )
        ai_text = _call_claude(prompt, max_tokens=320)
        if ai_text:
            summary = ai_text
            _ai_cache['overview'] = summary
            _ai_cache_ts = time.time()
            source  = 'gemini'
            print('[DEBUG] generate_news_overview: Gemini 生成成功 → AI テキスト使用')
        else:
            summary = _template_summary(day, date_str, themes)
            source  = 'template_api_error'
            print('[WARN] generate_news_overview: Gemini 失敗 → テンプレートにフォールバック')
    else:
        summary = _template_summary(day, date_str, themes)
        source  = 'template_no_key'
        print('[DEBUG] generate_news_overview: GEMINI_KEY 未設定 → テンプレート使用')

    return {'summary': summary, 'themes': themes, 'highlights': highlights, 'source': source}


# ─── 識者コメント生成（テンプレート＋キーワードマッチング） ───────────

def _template_comment(text: str, day: int) -> str:
    """キーワードマッチで最適なテンプレートコメントを返す（AI不使用時フォールバック）"""
    best_count = 0
    best_cat   = 'その他'
    for expert in _EXPERTS:
        count = sum(1 for kw in expert['keywords'] if kw in text)
        if count > best_count:
            best_count = count
            best_cat   = expert['cat']
    templates = _COMMENT_TEMPLATES.get(best_cat, _COMMENT_TEMPLATES['その他'])
    return templates[day % len(templates)]


def generate_shasetsu_comment(article: dict) -> dict:
    """記事に対するAI視点コメントを生成。
    Claude API があれば自然なテキストを生成、なければテンプレートを使用。
    架空の人名は一切使わず、'AIによる分析' として表示する。
    """
    if not article:
        return {}

    url_key = article.get('link', '')
    # コメントキャッシュ確認
    if url_key and url_key in _ai_comment_cache:
        return _ai_comment_cache[url_key]

    day     = datetime.now(JST).timetuple().tm_yday
    title   = article.get('title',   '')
    summary = article.get('summary', '')[:150]
    source  = article.get('source',  '')
    text    = title + ' ' + source + ' ' + summary

    if GEMINI_KEY:
        prompt = (
            f"ニュース記事：「{title}」（{source}）\n"
            f"概要：{summary}\n\n"
            "この記事について、社会・経済・政治など関連する文脈を踏まえた"
            "専門的かつ分かりやすいコメントを2〜3文で書いてください。"
            "読者が「この問題をどう捉えればよいか」「次に何を注目すべきか」が"
            "分かる内容にしてください。敬体（です・ます調）で書いてください。"
        )
        comment_text = _call_claude(prompt, max_tokens=220)
        if not comment_text:
            comment_text = _template_comment(text, day)
    else:
        comment_text = _template_comment(text, day)

    result = {'text': comment_text, 'label': 'AIによる分析'}
    if url_key:
        _ai_comment_cache[url_key] = result
    return result


def generate_multi_expert_comments(news: dict) -> list:
    """カテゴリをまたいで最大3件のAI視点コメントを生成（記事の重複なし）"""
    comments: list[dict] = []
    seen_links: set[str] = set()

    priority = ['政治', '経済', 'IT・テック', '国際', '国内・社会', '文化・科学']
    for cat in priority:
        arts = news.get(cat, [])
        if not arts:
            continue
        article = arts[0]
        link    = article.get('link', '')
        if link in seen_links:
            continue
        result = generate_shasetsu_comment(article)
        if not result:
            continue
        seen_links.add(link)
        result = dict(result)   # シャローコピー（article を追加するため）
        result['article']  = article
        result['category'] = cat
        comments.append(result)
        if len(comments) >= 3:
            break

    return comments


# ─── 共通ユーティリティ ──────────────────────────────────────────

WEEKDAY_JP = ['月', '火', '水', '木', '金', '土', '日']


def _digest_summary(news: dict, limit: int = 3) -> str:
    """AI要約が使えないときの要約欄。汎用の定型文ではなく、主要ニュースの見出しを並べる。
    下のカードにはカテゴリ別の先頭記事が出るため、ここは「主要」から（無ければ各カテゴリ先頭から）選ぶ。"""
    pool = list(news.get('主要', []))
    if len(pool) < limit:
        pool += [arts[0] for cat, _e, _c in _CAT_META if (arts := news.get(cat))]
    titles: list[str] = []
    for a in pool:
        t = (a.get('title') or '').strip()
        if t and t not in titles:
            titles.append(t)
        if len(titles) >= limit:
            break
    if not titles:
        return '新しい記事がありません。'
    return 'AI要約を生成できなかったため、主要な見出しを並べています：' + ' ／ '.join(f'「{t}」' for t in titles)


def _build_highlights(news: dict) -> list:
    """_CAT_META に基づくカード用ハイライトリストを生成"""
    highlights = []
    for cat, emoji, color in _CAT_META:
        arts = news.get(cat, [])
        if arts:
            highlights.append({'category': cat, 'emoji': emoji,
                                'color': color, 'article': arts[0]})
    return highlights


def _refresh_ai_batch(news: dict, s_article: dict | None) -> dict:
    """全AIコンテンツを 1回の API コールで生成し AI_CACHE_TTL 秒キャッシュ。
    overview / shasetsu_comment / expert_picks を一括生成。
    ロック付きで同時呼び出しを防止（429 Too Many Requests 対策）。
    """
    global _ai_batch_cache, _ai_batch_ts

    # ── キャッシュヒット（ロック前チェック：高速パス） ──────────────
    if _ai_batch_cache and time.time() - _ai_batch_ts < AI_CACHE_TTL:
        remain = int((AI_CACHE_TTL - (time.time() - _ai_batch_ts)) / 60)
        print(f'[DEBUG] _refresh_ai_batch: キャッシュ済み（残り{remain}分）')
        return _ai_batch_cache

    # ── メモリキャッシュ空 → ディスクキャッシュを試す（再起動対策） ──
    if not _ai_batch_cache and _load_ai_cache_from_disk():
        return _ai_batch_cache

    # ── ロック取得（同時リクエストが重なっても API は 1 回だけ呼ぶ） ──
    with _ai_batch_lock:
        # ロック待ち中に別スレッドがキャッシュを更新した場合はそれを使う
        if _ai_batch_cache and time.time() - _ai_batch_ts < AI_CACHE_TTL:
            print('[DEBUG] _refresh_ai_batch: ロック待ち中に別スレッドが更新済み')
            return _ai_batch_cache
        return _refresh_ai_batch_locked(news, s_article)


def _refresh_ai_batch_locked(news: dict, s_article: dict | None) -> dict:
    """_refresh_ai_batch の本体（_ai_batch_lock 取得済み前提で呼ぶ）"""
    global _ai_batch_cache, _ai_batch_ts

    # ── 共通データ準備 ───────────────────────────────────────────────
    day      = datetime.now(JST).timetuple().tm_yday
    now_jst  = datetime.now(JST)
    wday     = WEEKDAY_JP[now_jst.weekday()]
    date_str = f"{now_jst.month}月{now_jst.day}日({wday})"
    themes   = _detect_themes(news)
    s_article = s_article or {}

    # ── テンプレートフォールバック ────────────────────────────────────
    def _fallback(source: str, reason: str = '') -> dict:
        global _ai_last_fallback
        _ai_last_fallback = {'source': source, 'reason': reason or source, 'at': int(time.time())}
        print(f'[WARN] _refresh_ai_batch: フォールバック source={source} reason={reason or source}')
        s_title   = s_article.get('title',   '')
        s_summary = s_article.get('summary', '')[:150]
        s_source  = s_article.get('source',  '')
        s_text    = f"{s_title} {s_source} {s_summary}"
        picks_fb: list[dict] = []
        seen_fb: set[str] = set()
        for cat in ['政治', '経済', 'IT・テック', '国際', '国内・社会']:
            arts = news.get(cat, [])
            if not arts:
                continue
            art  = arts[0]
            link = art.get('link', '')
            if link in seen_fb:
                continue
            seen_fb.add(link)
            txt = art.get('title', '') + ' ' + art.get('summary', '')[:100]
            picks_fb.append({'category': cat, 'text': _template_comment(txt, day),
                             'label': 'AIによる分析', 'article': art})
            if len(picks_fb) >= 3:
                break
        return {
            'overview': {
                'summary': _digest_summary(news),   # 汎用文より情報量のある見出しダイジェスト
                'themes': themes, 'highlights': _build_highlights(news),
                'source': source,
            },
            'shasetsu': {'text': _template_comment(s_text, day), 'label': 'AIによる分析',
                         'article': s_article},
            'picks':    picks_fb,
        }

    if not GEMINI_KEY:
        print('[DEBUG] _refresh_ai_batch: GEMINI_KEY 未設定 → テンプレート使用')
        return _fallback('template_no_key', 'GEMINI_API_KEY 未設定')

    # ── プロンプト構築 ───────────────────────────────────────────────
    # 各カテゴリの記事に ID を振って渡し、重要記事の選定は Gemini に任せる
    # （カテゴリ先頭は「最新」であって「重要」ではないため）。
    print(f'[DEBUG] _refresh_ai_batch: GEMINI_KEY 設定済み ({len(GEMINI_KEY)}文字) → 1コールで全AI生成')
    candidates = build_ai_candidates(news)
    if not candidates:
        return _fallback('template_no_news', '要約対象の記事がない')
    prompt = build_ai_prompt(date_str, candidates)

    raw = _call_claude(prompt, max_tokens=AI_MAX_OUTPUT_TOKENS)
    if not raw:
        # 各モデルの失敗理由（429・503・タイムアウト等）をまとめて残す
        why = '; '.join(f"{m}: {e.get('http') or ''} {e.get('message', '')}".strip()
                        for m, e in _ai_model_errors.items()) or 'API応答なし'
        return _fallback('template_api_error', why[:300])

    try:
        parsed = parse_ai_response(raw, candidates)
        print(f'[DEBUG] _refresh_ai_batch: JSON解析成功 (overview:{len(parsed["overview"])}文字, '
              f'picks:{len(parsed["picks"])}件, model:{_ai_last_model})')

        sh = parsed['shasetsu']
        result = {
            'overview': {
                'summary': parsed['overview'], 'themes': themes,
                'highlights': _build_highlights(news), 'source': 'gemini',
            },
            'shasetsu': {
                'text':    (sh['text'] if sh else '') or _template_comment(s_article.get('title', ''), day),
                'label':   'AIによる分析',
                'article': sh['article'] if sh else s_article,
            },
            'picks': parsed['picks'] or _fallback('template_api_error')['picks'],
            'meta':  {'model': _ai_last_model, 'generated_at': int(time.time())},
        }
        _ai_batch_cache = result
        _ai_batch_ts    = time.time()
        _save_ai_cache_to_disk()   # 再起動対策：ディスクにも保存
        return result

    except Exception as e:
        print(f'[WARN] _refresh_ai_batch: JSON解析失敗 ({type(e).__name__}: {e}) → テンプレートにフォールバック')
        return _fallback('template_parse_error', f'{type(e).__name__}: {e}'[:300])


# ─── AI 要約：入力の組み立て・プロンプト・応答の検証 ─────────────────────
AI_MAX_OUTPUT_TOKENS = 8192   # 思考トークンも出力上限に数えられるため余裕を持たせる（途中切れ→解析失敗を防ぐ）
AI_PER_CATEGORY      = 6      # 各カテゴリから渡す記事数
AI_SUMMARY_CHARS     = 150    # 各記事の要約の文字数

# カテゴリ → 記事IDの接頭辞
_AI_CAT_CODES = {
    '主要': '主', '政治': '政', '経済': '経', '国際': '国',
    'IT・テック': 'IT', '国内・社会': '社', '文化・科学': '文',
}


def build_ai_candidates(news: dict) -> dict:
    """AI に渡す記事を ID 付きで返す。{'政1': {'category': '政治', 'article': {...}}, ...}"""
    out: dict = {}
    for cat, code in _AI_CAT_CODES.items():
        for i, a in enumerate(news.get(cat, [])[:AI_PER_CATEGORY], start=1):
            out[f'{code}{i}'] = {'category': cat, 'article': a}
    return out


def build_ai_prompt(date_str: str, candidates: dict) -> str:
    lines: list[str] = []
    cur_cat = None
    for aid, c in candidates.items():
        if c['category'] != cur_cat:
            cur_cat = c['category']
            lines.append(f'\n【{cur_cat}】')
        a = c['article']
        summ = re.sub(r'\s+', ' ', a.get('summary', '')).strip()[:AI_SUMMARY_CHARS]
        lines.append(f"[{aid}] {a.get('title', '')}（{a.get('source', '')}）" + (f"：{summ}" if summ else ''))
    return (
        f"あなたは日本の全国紙の論説デスクです。本日{date_str}に配信された下の記事リスト**だけ**を材料に、"
        "読者が今日のニュースを短時間でつかめる分析を書いてください。\n\n"
        "# 厳守するルール\n"
        "1. 事実（数字・固有名詞・発言・日付）は、リストの見出しと要約に書かれているものだけを使う。"
        "リストに無い情報を補ったり、記憶で補完したりしない。推測を述べるときは「〜とみられます」と明示する。\n"
        "2. 関係の無いニュース同士を、無理に一つの潮流や因果でつながない。"
        "実際に関連があるものだけを結びつけ、無ければ「主な動きは次の◯点です」のように並べてよい。\n"
        "3. 重要度は「生活・政策・市場・国際関係への影響の大きさ」「同じ話題を複数の媒体が報じているか」で判断する。"
        "新しさや、カテゴリ内の並び順は判断基準にしない。単発の事件・事故・スポーツ・芸能は、影響が大きい場合を除き選ばない。\n"
        "4. 文体は敬体（です・ます）。誇張や煽りは使わない。\n\n"
        "# 書くもの\n"
        "- overview: 4〜6文。①今日の主要な動き（1〜3つ）②実際に関連がある動き同士のつながり（あれば）③今後の注目点。\n"
        "- shasetsu: 今日最も重要な記事を1本選び、その記事ID（例: 政1）と、論点・意義・今後の展望を2〜3文。\n"
        "- picks: shasetsu 以外から、**異なるカテゴリ**の重要記事を3本。各記事の ID と、「なぜ重要か」「どんな影響があるか」を2文。\n\n"
        "# 出力形式\n"
        "次の JSON だけを出力する（前後に説明やコードブロックを付けない）。ID はリストの [ ] 内の表記をそのまま使う。\n"
        '{"overview":"...","shasetsu":{"id":"政1","text":"..."},'
        '"picks":[{"id":"経2","text":"..."},{"id":"国1","text":"..."},{"id":"IT3","text":"..."}]}\n\n'
        "# 本日の記事リスト"
        + '\n'.join(lines)
    )


def parse_ai_response(raw: str, candidates: dict) -> dict:
    """Gemini の応答を検証して記事に結び付ける。存在しない ID・重複・同一カテゴリの重複は捨てる。
    戻り値: {'overview': str, 'shasetsu': {'text','article','category','id'} | None, 'picks': [...]}"""
    clean = raw.strip()
    if '```' in clean:
        clean = re.sub(r'```[a-z]*\n?', '', clean).replace('```', '').strip()
    start, end = clean.find('{'), clean.rfind('}')
    if start == -1 or end == -1:
        raise ValueError('JSONブロックが見つからない')
    data = json.loads(clean[start:end + 1])

    overview = (data.get('overview') or '').strip()
    if not overview:
        raise ValueError('overview が空')

    def _norm_id(x) -> str:
        return re.sub(r'[\s\[\]【】]', '', str(x or ''))

    shasetsu = None
    sh = data.get('shasetsu') or {}
    if isinstance(sh, dict):
        sid = _norm_id(sh.get('id'))
        if sid in candidates and (sh.get('text') or '').strip():
            c = candidates[sid]
            shasetsu = {'text': sh['text'].strip(), 'article': c['article'],
                        'category': c['category'], 'id': sid}

    picks: list[dict] = []
    used_ids = {shasetsu['id']} if shasetsu else set()
    used_cats: set = set()
    for p in data.get('picks') or []:
        if not isinstance(p, dict):
            continue
        pid, text = _norm_id(p.get('id')), (p.get('text') or '').strip()
        if pid not in candidates or pid in used_ids or not text:
            continue
        cat = candidates[pid]['category']
        if cat in used_cats:
            continue
        used_ids.add(pid)
        used_cats.add(cat)
        picks.append({'category': cat, 'text': text, 'label': 'AIによる分析',
                      'article': candidates[pid]['article']})
        if len(picks) >= 3:
            break
    return {'overview': overview, 'shasetsu': shasetsu, 'picks': picks}


def _check_wiki_exists(title: str) -> bool:
    """Wikipedia ページの存在を REST API で確認（2秒タイムアウト、結果をキャッシュ）"""
    if title in _kotoba_wiki_ok:
        return _kotoba_wiki_ok[title]
    try:
        url = (
            'https://ja.wikipedia.org/api/rest_v1/page/summary/'
            + urllib.parse.quote(title, safe='')
        )
        req = urllib.request.Request(url, headers={'User-Agent': 'MaiChokan/1.0'})
        with urllib.request.urlopen(req, timeout=2) as resp:
            ok = resp.status == 200
    except Exception:
        ok = False
    _kotoba_wiki_ok[title] = ok
    print(f'[DEBUG] _check_wiki_exists: "{title}" → {"OK" if ok else "404/Error"}')
    return ok


def get_kotoba() -> dict:
    day = datetime.now(JST).timetuple().tm_yday
    k = dict(KOTOBA[day % len(KOTOBA)])  # コピーして image / wiki_url を追加
    wiki_title   = k.get('wiki', '')
    # Google 検索クエリ: 明示指定 → なければ word+en で自動生成
    google_query = k.get('google', '') or f"{k.get('word', '')} {k.get('en', '')}"
    k['image'] = get_wiki_thumb(wiki_title) if wiki_title else ''
    # Wikipedia に画像がなければ Pixabay でフォールバック
    if not k['image'] and PIXABAY_KEY:
        k['image'] = get_pixabay_image(k.get('word', ''))
    # リンク URL・ラベルの決定（Wikipedia 存在確認 → 404なら Google 検索へフォールバック）
    if wiki_title and _check_wiki_exists(wiki_title):
        k['wiki_url']   = f'https://ja.wikipedia.org/wiki/{urllib.parse.quote(wiki_title)}'
        k['link_label'] = 'Wikipedia'
    elif google_query.strip():
        k['wiki_url']   = f'https://www.google.com/search?q={urllib.parse.quote(google_query.strip())}'
        k['link_label'] = 'Google で調べる'
    else:
        k['wiki_url']   = ''
        k['link_label'] = ''
    return k


# ─── ルーティング ────────────────────────────────────────────────

@app.route('/')
def index():
    news      = get_all_news()
    now       = datetime.now(JST)

    # 鮮度フィルタ（表示側）：キャッシュ滞留中に72hを超えた記事を落とす。全滅なら空リスト＝「新しい記事がありません」
    now_ts = time.time()
    # 相対時刻（○分前）と NEW バッジはクライアント側 JS が art-time の日時文字列から生成する
    news = {cat: [a for a in arts if is_fresh(a.get('ts'), now_ts)] for cat, arts in news.items()}

    # OGP キャッシュから画像を補完（画像がない記事にバックグラウンド取得結果を適用）
    # 元の _cache は変更せず、リクエストごとにシャローコピーでマージ
    news_enriched: dict = {}
    for cat, articles in news.items():
        enriched = []
        for art in articles:
            if not art.get('image'):
                ogp = _ogp_cache.get(art.get('link', ''), '')  # GILにより読み取りはスレッドセーフ
                if ogp:
                    art = {**art, 'image': ogp}   # シャローコピー（元 dict は不変）
            interest = match_interest(art.get('title', ''), cat)
            if interest:
                art = {**art, 'interest': interest}   # 関心テーマのバッジ（並び順は変えない）
            enriched.append(art)
        news_enriched[cat] = enriched

    # OGP: キャッシュ更新後も未取得の記事を補充（ページ表示をブロックしない）
    threading.Thread(target=_enqueue_missing_ogp, args=(news_enriched,), daemon=True).start()

    s_pool    = news_enriched.get('政治', []) + news_enriched.get('経済', [])
    s_article = s_pool[0] if s_pool else None
    # 全 AI コンテンツを 1API コールで生成（5コール→1コール、2時間キャッシュ）
    ai = _refresh_ai_batch(news, s_article)
    global _ai_last_source
    _ai_last_source = (ai.get('overview') or {}).get('source', '')   # /health 用：今表示中の要約の出所
    # 要約はキャッシュ（最大4h）でも、下のカードは今の記事から作る（キャッシュ時点の古い見出しを出さない）
    overview = {**ai['overview'], 'highlights': _build_highlights(news_enriched)}
    gen_ts = (ai.get('meta') or {}).get('generated_at') or int(time.time())
    ai_generated_at = (lambda d: f"{d.hour}:{d.minute:02d}")(datetime.fromtimestamp(gen_ts, JST))
    # 要約の生成後に記事一覧が30分以上更新されていたら「どの時点の要約か」を注記する
    ai_is_older = bool(_cache_ts) and _cache_ts - gen_ts > 1800
    return render_template(
        'index.html',
        news=news_enriched,
        kotoba=get_kotoba(),
        shunshuu=get_shunshuu(news),
        now=now,
        weekday=WEEKDAY_JP[now.weekday()],
        fresh_hours=FRESH_HOURS,
        # 静的生成（build_static.py）時は更新ボタンと /api/ogp の後追い取得を無効化する
        static_mode=app.config.get('STATIC_MODE', False),
        # 静的版の版管理（build_static.py が設定）：edition = 'morning'（朝刊版）/ 'latest'（最新版）/ None
        edition=app.config.get('EDITION'),
        morning_label=app.config.get('MORNING_LABEL', ''),   # 例「12/19 6:34」。朝刊版が未作成なら空
        site_url=SITE_URL,
        built_at_ms=int(time.time() * 1000),
        last_updated=(lambda d: f"{d.hour}:{d.minute:02d}")(datetime.fromtimestamp(_cache_ts, JST)) if _cache_ts else '—',
        today_event=get_today_special(),
        shasetsu_comment=ai['shasetsu'],
        news_overview=overview,
        for_you=pick_for_you(news_enriched, time.time()),
        ai_generated_at=ai_generated_at,
        ai_is_older=ai_is_older,
        expert_picks=ai['picks'],
    )


@app.route('/api/ogp', methods=['POST'])
def api_ogp():
    """クライアント側ハイドレーション用：指定リンクの取得済みOGP画像を返す。
    ページ表示後、プレースホルダーのままの記事をリロードなしで画像に差し替える。
    """
    from flask import request, jsonify
    payload = request.get_json(silent=True) or {}
    links   = payload.get('links', [])[:60]   # 1リクエスト最大60件
    result: dict = {}
    for link in links:
        img = _ogp_cache.get(link, '')
        if img:
            result[link] = img
        elif link and link != '#' and not _ogp_should_skip(link):
            # 未取得ならこの場でバックグラウンド取得を起動（次回ポーリングで拾う）
            _ogp_executor.submit(_fetch_ogp, link)
    return jsonify(result)


@app.route('/manifest.json')
def manifest():
    """PWA Web App Manifest（ホーム画面への追加をサポート）"""
    from flask import jsonify
    return jsonify({
        "name": "My Daily News — パーソナル朝刊",
        "short_name": "My Daily",
        "description": "複数メディアのニュースをAIが整理するパーソナル朝刊ダッシュボード",
        "start_url": "./",   # 相対指定：GitHub Pages のサブパス配信でも動く
        "display": "standalone",
        "background_color": "#0a1628",
        "theme_color": "#0a1628",
        "lang": "ja",
        "icons": [
            {
                "src": "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>🗞</text></svg>",
                "sizes": "any",
                "type": "image/svg+xml",
                "purpose": "any maskable"
            }
        ],
        "categories": ["news"],
        "orientation": "portrait",
    })


@app.route('/refresh', methods=['POST'])
def refresh():
    global _cache_ts, _ai_cache, _ai_cache_ts, _ai_comment_cache, _ai_batch_cache, _ai_batch_ts
    _cache_ts = 0.0
    _ai_cache.clear()
    _ai_cache_ts = 0.0
    _ai_comment_cache.clear()
    _ai_batch_cache.clear()
    _ai_batch_ts = 0.0
    # OGP キャッシュはクリアしない（再利用してスレッド節約）
    get_all_news()   # ← 内部で OGP プリフェッチも起動される
    return redirect('/?refreshed=1')


@app.route('/health')
def health():
    """ヘルスチェックエンドポイント（UptimeRobot / Render等の監視用）"""
    from flask import jsonify
    cache_age = int(time.time() - _cache_ts) if _cache_ts else -1
    # メモリ使用量（Render 無料枠512MB の目安）。resource は Linux/Mac のみ。Windows では None
    rss_mb = None
    try:
        import resource, sys as _sys
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss_mb = round(r / (1024 * 1024 if _sys.platform == 'darwin' else 1024), 1)   # Linux は KB, Mac は bytes
    except Exception:
        pass
    feeds = dict(sorted(_feed_status.items()))
    unhealthy = {k: v['state'] for k, v in feeds.items() if v['state'] != 'ok'}
    return jsonify({
        'status': 'ok',
        'cache_age_sec': cache_age,
        'cache_valid': cache_age >= 0 and cache_age < CACHE_TTL,
        'fresh_hours': FRESH_HOURS,
        'max_rss_mb': rss_mb,
        # AI要約の状態。source が template_* ならフォールバック中（Gemini 失敗）
        'ai': {
            'source':       _ai_last_source or None,   # 直近の表示。template_* はフォールバック中
            'model':        (_ai_batch_cache.get('meta') or {}).get('model'),
            'generated_at': (_ai_batch_cache.get('meta') or {}).get('generated_at'),
            'models_order': _GEMINI_MODELS,
            'model_errors': _ai_model_errors,   # 上位モデルで失敗した理由（退避の原因調査用）
            'last_fallback': _ai_last_fallback or None,   # 直近にテンプレートへ落ちた理由と時刻
        },
        # フィード別の死活。state: ok / stale(更新停止) / empty(404等・0件) / error(例外)
        'feeds_total': len(feeds),
        'feeds_unhealthy': unhealthy,
        'lead': _lead_info,   # 各カテゴリの先頭記事とスコア内訳
        'off_topic_demoted': _demoted,   # カテゴリ外として末尾へ回した件数
        'feeds': feeds,
    })


@app.errorhandler(404)
def not_found(e):
    return redirect('/')


@app.errorhandler(500)
def internal_error(e):
    print(f'[ERROR] 500 Internal Server Error: {e}')
    return redirect('/')


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    print('=' * 52)
    print('  マイ朝刊 起動中...')
    print(f'  http://localhost:{port} を開いてください')
    print('  終了: Ctrl+C')
    print('=' * 52)
    app.run(debug=False, port=port, host='0.0.0.0')
