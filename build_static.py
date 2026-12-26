"""静的サイト生成スクリプト（GitHub Actions から定期実行）

Flask アプリをそのまま使い、test_client で `/` `/health` `/manifest.json` を描画して
dist/ に書き出す。サーバー常駐が不要になるため、無料の静的ホスティング（GitHub Pages）で配信できる。

キャッシュ（AI要約・OGP画像・翻訳）は BUILD_CACHE_DIR に JSON で保存し、
Actions の cache で次回ビルドへ引き継ぐ（Gemini の呼び出し回数と取得時間を抑えるため）。

使い方:
    python build_static.py            # → dist/index.html, dist/morning.html, dist/health.json, dist/manifest.json

朝刊版：毎朝 MORNING_EDITION_AT（JST）以降の最初のビルドを「本日の朝刊」としてキャッシュに保存し、
以後のビルドでは記事を差し替えず「朝刊以降の速報」枠だけを更新して morning.html として公開する。
（夜に見ても朝の時点で確定した紙面を読めるように。index.html は従来どおり約30分ごとの最新版）
環境変数:
    GEMINI_API_KEY   任意。未設定ならテンプレート文
    SITE_URL         公開URL（og:url 用）
    BUILD_CACHE_DIR  キャッシュ置き場（既定 .build-cache）
    BUILD_OUT_DIR    出力先（既定 dist）
    MORNING_EDITION_AT  朝刊版を確定する時刻 HH:MM（JST、既定 06:30）
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, wait
import re
from datetime import datetime, timezone

HERE      = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.abspath(os.environ.get('BUILD_CACHE_DIR') or os.path.join(HERE, '.build-cache'))
OUT_DIR   = os.path.abspath(os.environ.get('BUILD_OUT_DIR') or os.path.join(HERE, 'dist'))
os.makedirs(CACHE_DIR, exist_ok=True)
# app.py は import 時に TMPDIR から AI キャッシュのパスを決めるため、import 前に向け先を設定する
os.environ['TMPDIR'] = CACHE_DIR

sys.path.insert(0, HERE)
import app as news_app   # noqa: E402

OGP_CACHE_FILE   = os.path.join(CACHE_DIR, 'ogp_cache.json')
TRANS_CACHE_FILE = os.path.join(CACHE_DIR, 'trans_cache.json')
OGP_WAIT_SEC     = 90     # OGP 取得の待ち上限（ビルド時間の上限を守る）
MIN_ARTICLES     = 20     # これ未満なら異常とみなし公開しない（前回の公開版を残す）
MORNING_DIR      = os.path.join(CACHE_DIR, 'morning')
MORNING_HTML     = os.path.join(MORNING_DIR, 'index.html')
MORNING_META     = os.path.join(MORNING_DIR, 'meta.json')
MORNING_AT       = os.environ.get('MORNING_EDITION_AT') or '06:30'
BREAKING_MAX     = 5      # 朝刊版の「朝刊以降の速報」枠の最大件数
MORNING_AI_MAX_AGE = 3600  # 朝刊確定時、AI要約がこれより古ければ作り直す（1日1回だけ Gemini 呼び出しが増える）
_BREAKING_RE     = re.compile(r'<!--BREAKING:START-->.*?<!--BREAKING:END-->', re.S)
_BREAKING_TMPL   = '''<!--BREAKING:START--><section class="breaking" aria-label="朝刊以降の速報">
  <div class="breaking-hd">⚡ 朝刊以降の速報<small>この枠だけ随時更新（{{ updated }} 更新）・下の紙面は {{ fixed }} 確定のまま</small></div>
  {% if items %}<ul>{% for a in items %}<li><a href="{{ a.link }}" target="_blank" rel="noopener">{{ a.title }}</a><span class="bk-meta">{{ a.source }}・{{ a.time }}</span></li>{% endfor %}</ul>
  {% else %}<div class="bk-meta" style="margin-left:0">朝刊の確定後、新しいニュースはまだありません。</div>{% endif %}
</section><!--BREAKING:END-->'''


def _load_json(path: str) -> dict:
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as e:
        print(f'[WARN] _load_json: {path} 読み込み失敗: {type(e).__name__}: {e}')
        return {}


def _save_json(path: str, data: dict) -> None:
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)


def restore_caches() -> None:
    """前回ビルドの OGP・翻訳・AI要約キャッシュを復元"""
    ogp = {k: v for k, v in _load_json(OGP_CACHE_FILE).items() if v}
    news_app._ogp_cache.update(ogp)
    trans = {k: v for k, v in _load_json(TRANS_CACHE_FILE).items() if v and v != k}
    news_app._trans_cache.update(trans)
    # AI要約もここで読み込む。毎回新しいプロセスで動くため、読み込まないと朝刊確定時の
    # 「要約が古ければ作り直す」判定がメモリ上の空キャッシュを見てしまい、発動しない
    ai = news_app._load_ai_cache_from_disk()
    print(f'[DEBUG] restore_caches: ogp={len(ogp)} trans={len(trans)} ai={ai}')


def persist_caches(news: dict) -> None:
    """今回表示した記事の OGP と、翻訳キャッシュを保存（肥大化しないよう件数を絞る）"""
    links = {a.get('link') for arts in news.values() for a in arts}
    ogp = {k: v for k, v in news_app._ogp_cache.items() if v and k in links}
    # 原文と同じ＝未翻訳（行数不一致など）は保存せず、次回ビルドで再翻訳させる
    trans = dict([(k, v) for k, v in news_app._trans_cache.items() if v and v != k][-3000:])
    _save_json(OGP_CACHE_FILE, ogp)
    _save_json(TRANS_CACHE_FILE, trans)
    print(f'[DEBUG] persist_caches: ogp={len(ogp)} trans={len(trans)}')


def _hhmm(d: datetime) -> str:
    return f'{d.hour}:{d.minute:02d}'


def is_morning_build(now_jst: datetime, meta: dict) -> bool:
    """今日の朝刊版がまだ無く、確定時刻（既定 6:30）を過ぎていれば、このビルドを朝刊版にする。
    定期ビルドは約30分ごとなので、通常 6:30〜7:00 の間に確定する（遅れた場合はその時刻で確定）"""
    h, m = (int(x) for x in MORNING_AT.split(':'))
    return meta.get('date') != now_jst.date().isoformat() and (now_jst.hour, now_jst.minute) >= (h, m)


def breaking_html(news: dict, morning: dict, now_jst: datetime) -> str:
    """朝刊確定後に出た記事（朝刊に載っていないもの）を新しい順に最大 BREAKING_MAX 件"""
    seen = set(morning.get('links') or [])
    items, used = [], set()
    for arts in news.values():
        for a in arts:
            link = a.get('link') or '#'
            if (a.get('ts') or 0) > morning.get('ts', 0) and link not in seen and link not in used and link != '#':
                used.add(link)
                items.append(a)
    items.sort(key=lambda a: a.get('ts') or 0, reverse=True)
    rows = [{'link': a.get('link'), 'title': a.get('title', ''), 'source': a.get('source', ''),
             'time': _hhmm(datetime.fromtimestamp(a['ts'], news_app.JST))} for a in items[:BREAKING_MAX]]
    # Flask の Jinja 環境（文字列テンプレートも自動エスケープ）で描画し、RSS 由来の文字列を無害化する
    return news_app.app.jinja_env.from_string(_BREAKING_TMPL).render(
        items=rows, updated=_hhmm(now_jst), fixed=morning.get('label', ''))


def render_page(client, edition: str, morning_label: str) -> bytes:
    news_app.app.config['EDITION'] = edition
    news_app.app.config['MORNING_LABEL'] = morning_label
    r = client.get('/')
    if r.status_code != 200:
        raise RuntimeError(f'/ の描画に失敗 status={r.status_code}（edition={edition}）')
    return r.data


def build_editions(client, news: dict, now_jst: datetime) -> dict:
    """index.html（最新版）と morning.html（朝刊版）を OUT_DIR に書き出し、朝刊版の情報を返す"""
    meta = _load_json(MORNING_META)
    if is_morning_build(now_jst, meta):
        # 朝刊の要約が数時間前（例 4:01）の記事にもとづいたまま確定しないよう、古ければ作り直す
        age = time.time() - news_app._ai_batch_ts
        old = (news_app._ai_batch_cache, news_app._ai_batch_ts) if news_app._ai_batch_cache else None
        if old and age > MORNING_AI_MAX_AGE:
            print(f'[DEBUG] build_editions: AI要約が {age / 60:.0f} 分前のため朝刊用に再生成')
            news_app._ai_batch_ts = 0.0
        else:
            old = None
        meta = {'date': now_jst.date().isoformat(), 'ts': time.time(),
                'label': f'{now_jst.month}/{now_jst.day} {_hhmm(now_jst)}',
                'links': [a.get('link') for arts in news.values() for a in arts]}
        html = render_page(client, 'morning', meta['label'])
        if old and news_app._ai_last_source.startswith('template'):
            # 再生成に失敗（429 等）→ 見出しの羅列より、少し古くても AI 要約の方が有用なので元に戻す
            print('[WARN] build_editions: 朝刊用の再生成に失敗したため、前回の AI 要約で確定')
            news_app._ai_batch_cache, news_app._ai_batch_ts = old
            html = render_page(client, 'morning', meta['label'])
        os.makedirs(MORNING_DIR, exist_ok=True)
        with open(MORNING_HTML, 'wb') as f:
            f.write(html)
        _save_json(MORNING_META, meta)
        print(f'[DEBUG] build_editions: 朝刊版を確定 {meta["label"]}')
    has_morning = os.path.exists(MORNING_HTML) and meta.get('label')

    with open(os.path.join(OUT_DIR, 'index.html'), 'wb') as f:
        f.write(render_page(client, 'latest', meta['label'] if has_morning else ''))

    if has_morning:
        with open(MORNING_HTML, encoding='utf-8') as f:
            html = f.read()
        html = _BREAKING_RE.sub(lambda _m: breaking_html(news, meta, now_jst), html, count=1)
        with open(os.path.join(OUT_DIR, 'morning.html'), 'w', encoding='utf-8') as f:
            f.write(html)
    return {'label': meta.get('label') if has_morning else None, 'date': meta.get('date') if has_morning else None}


def fetch_missing_ogp(news: dict) -> None:
    """画像のない記事の og:image を同期的に取得（静的版はクライアント側の後追い取得ができないため）"""
    links = []
    for arts in news.values():
        for a in arts:
            link = a.get('link', '')
            if link and link != '#' and not a.get('image') and not news_app._ogp_should_skip(link):
                links.append(link)
    links = list(dict.fromkeys(links))
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=8, thread_name_prefix='ogp-build') as ex:
        futures = [ex.submit(news_app._fetch_ogp, l) for l in links]
        wait(futures, timeout=OGP_WAIT_SEC)
    # get_all_news() が裏で起動したプリフェッチ（処理中マーク ''）の完了も待つ
    while time.time() - t0 < OGP_WAIT_SEC and any(v == '' for v in list(news_app._ogp_cache.values())):
        time.sleep(0.5)
    got = sum(1 for l in links if news_app._ogp_cache.get(l))
    print(f'[DEBUG] fetch_missing_ogp: 対象={len(links)} 取得={got} 所要={time.time() - t0:.1f}s')


def main() -> int:
    t0 = time.time()
    restore_caches()
    news_app.app.config['STATIC_MODE'] = True

    news = news_app.get_all_news()
    total = sum(len(v) for v in news.values())
    print(f'[DEBUG] main: 記事数={total} ' + ' '.join(f'{k}={len(v)}' for k, v in news.items()))
    if total < MIN_ARTICLES:
        print(f'[ERROR] main: 記事数が {total} 件しかないため公開を中止します（前回の公開版を維持）')
        return 1

    fetch_missing_ogp(news)

    client = news_app.app.test_client()
    os.makedirs(OUT_DIR, exist_ok=True)

    try:
        morning = build_editions(client, news, datetime.now(news_app.JST))
    except RuntimeError as e:
        print(f'[ERROR] main: {e}')
        return 1

    health = client.get('/health').get_json()
    health['built_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    health['build_sec'] = round(time.time() - t0, 1)
    health.pop('max_rss_mb', None)   # ビルド環境の値で意味がないため除外
    health['morning_edition'] = morning   # 朝刊版の確定時刻（未作成なら null）
    _save_json(os.path.join(OUT_DIR, 'health.json'), health)

    with open(os.path.join(OUT_DIR, 'manifest.json'), 'wb') as f:
        f.write(client.get('/manifest.json').data)
    # Jekyll 処理を無効化（そのまま配信させる）
    open(os.path.join(OUT_DIR, '.nojekyll'), 'w').close()

    persist_caches(news)
    print(f'[DEBUG] main: 生成完了 {OUT_DIR}（{time.time() - t0:.1f}s, AI={health["ai"]["source"]}, '
          f'異常フィード={len(health["feeds_unhealthy"])}）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
