"""静的サイト生成スクリプト（GitHub Actions から定期実行）

Flask アプリをそのまま使い、test_client で `/` `/health` `/manifest.json` を描画して
dist/ に書き出す。サーバー常駐が不要になるため、無料の静的ホスティング（GitHub Pages）で配信できる。

キャッシュ（AI要約・OGP画像・翻訳）は BUILD_CACHE_DIR に JSON で保存し、
Actions の cache で次回ビルドへ引き継ぐ（Gemini の呼び出し回数と取得時間を抑えるため）。

使い方:
    python build_static.py            # → dist/index.html, dist/health.json, dist/manifest.json
環境変数:
    GEMINI_API_KEY   任意。未設定ならテンプレート文
    SITE_URL         公開URL（og:url 用）
    BUILD_CACHE_DIR  キャッシュ置き場（既定 .build-cache）
    BUILD_OUT_DIR    出力先（既定 dist）
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, wait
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
    """前回ビルドの OGP・翻訳キャッシュを復元"""
    ogp = {k: v for k, v in _load_json(OGP_CACHE_FILE).items() if v}
    news_app._ogp_cache.update(ogp)
    trans = {k: v for k, v in _load_json(TRANS_CACHE_FILE).items() if v and v != k}
    news_app._trans_cache.update(trans)
    print(f'[DEBUG] restore_caches: ogp={len(ogp)} trans={len(trans)}')


def persist_caches(news: dict) -> None:
    """今回表示した記事の OGP と、翻訳キャッシュを保存（肥大化しないよう件数を絞る）"""
    links = {a.get('link') for arts in news.values() for a in arts}
    ogp = {k: v for k, v in news_app._ogp_cache.items() if v and k in links}
    # 原文と同じ＝未翻訳（行数不一致など）は保存せず、次回ビルドで再翻訳させる
    trans = dict([(k, v) for k, v in news_app._trans_cache.items() if v and v != k][-3000:])
    _save_json(OGP_CACHE_FILE, ogp)
    _save_json(TRANS_CACHE_FILE, trans)
    print(f'[DEBUG] persist_caches: ogp={len(ogp)} trans={len(trans)}')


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

    r = client.get('/')
    if r.status_code != 200:
        print(f'[ERROR] main: / の描画に失敗 status={r.status_code}')
        return 1
    with open(os.path.join(OUT_DIR, 'index.html'), 'wb') as f:
        f.write(r.data)

    health = client.get('/health').get_json()
    health['built_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    health['build_sec'] = round(time.time() - t0, 1)
    health.pop('max_rss_mb', None)   # ビルド環境の値で意味がないため除外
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
