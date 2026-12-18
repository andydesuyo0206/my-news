# My Daily News

国内外の一次ソースで組む、パーソナル朝刊ダッシュボード。（旧名：朝凪）

朝日・毎日・NHK・Bloomberg・The Verge など国内外のRSSフィードを集約し、AIによる構造分析・論点整理を加えたパーソナルニュースダッシュボード。GitHub Actions で約30分ごとに静的生成し、GitHub Pages で無料配信している。

🌐 **公開URL：** https://andydesuyo0206.github.io/my-news/ （朝刊版：https://andydesuyo0206.github.io/my-news/morning.html ・ 監視用：https://andydesuyo0206.github.io/my-news/health.json）
> ※ 2026-12 に Render（サーバー常駐）から静的配信へ移行した。旧URL（my-news-yqvv.onrender.com）は更新されないので使わないこと。

---

## 主な機能

| 機能 | 内容 |
|------|------|
| **ニュース集約** | 7カテゴリ（主要・経済・政治・国際・IT・社会・文化）×複数ソースをRSSで並列取得 |
| **鮮度フィルタ** | 公開から72時間以内（`FRESH_HOURS` で変更可）の記事のみ表示（取り込み側・表示側の両方）。カテゴリは公開日時の降順（先頭のみ重要度で選定、下記）。該当記事が無いカテゴリは「新しい記事がありません」を表示 |
| **朝刊版／最新版** | 毎朝6:30以降の最初のビルドを「朝刊版」（`morning.html`）として固定し、日中は「朝刊以降の速報」枠だけ更新。`index.html` は約30分ごとの最新版。ページ上部で切り替え |
| **重複の畳み込み** | 他社の同じ記事は代表1件＋「他N件の関連記事」に畳み、同じ出来事（地震の続報群など）はカテゴリ上位7件で2件まで |
| **先頭記事の重要度選定** | カテゴリ先頭は、鮮度・ソースの信頼度・見出しの具体性・話題性（同じ出来事の報道数）の合計で選ぶ。機械翻訳の見出しは減点し、原文を併記 |
| **関心テーマ（あなた向け）** | `interests.json` のテーマ（歴史・欧州/国際・投資/経済・テクノロジー・アニメ/音楽）に見出しが一致した記事に「★ テーマ」バッジを付け、「あなた向け」枠に最大3件（各テーマ1件・24時間以内・重要度順）を表示。フィルターバブル対策として各カテゴリの並びは変えない。テーマ・キーワードは `interests.json` を編集して変更（`categories` で対象カテゴリを限定、`exclude` で除外語） |
| **AIによる構造分析** | Gemini（3.5 Flash-Lite）が「今日を貫く潮流」「カテゴリ横断の関連性」「今後の注目点」を1APIコールで生成 |
| **英語ソース自動翻訳** | Bloomberg・The Verge・DW News・ABC Australia の見出し／要約を自動で日本語化 |
| **ライト／ダークモード** | ワンクリックで切替、`localStorage` で設定を保持（PC・スマホ両対応） |
| **きょうのことば** | 経済・社会用語を1日1語解説。Wikipedia サムネイル付き |
| **余白コラム** | 名言＋ニュースを橋渡しする読み物コーナー |
| **今日は何の日** | 365日分の歴史的出来事データ。Wikipedia リンク付き |
| **画像ハイドレーション** | RSSに画像がない記事はバックグラウンドで `og:image` を取得し、ページをリロードせず差し替え表示 |
| **既読管理・NEWバッジ** | `localStorage` で既読記事を薄く表示、公開2時間以内の記事にNEWバッジ |
| **PWA対応** | ホーム画面に追加してアプリのように起動可能 |
| **レスポンシブ対応** | PC 2カラム・モバイル 1カラム＋ボトムナビで最適表示 |

---

## 技術スタック

```
Backend  : Python 3.x / Flask 3.x
AI       : Google Gemini 3.5 Flash-Lite（REST API、429・タイムアウト時は 2.5 Flash-Lite → 3.8 Flash にフォールバック）
翻訳     : Google翻訳 非公式エンドポイント（APIキー不要）。429 等で失敗した分は Gemini（flash-lite）で1回にまとめて翻訳
RSS      : feedparser（ThreadPoolExecutorで並列取得）
画像補完  : Wikipedia REST API / Pixabay API / OGP スクレイピング（バックグラウンド + クライアント側ハイドレーション）
Server   : Gunicorn / Render.com（フリープラン）
Frontend : Jinja2 テンプレート / Vanilla JS / CSS変数ベースのデザインシステム
フォント  : Playfair Display / M PLUS 1p / Noto Sans JP（Google Fonts）
```

外部パッケージは `flask` / `feedparser` / `gunicorn` の3つのみ。画像取得・Gemini API呼び出し・翻訳はすべて標準ライブラリ（`urllib.request`）で実装。

---

## ニュースソース

| カテゴリ | 主なソース |
|---------|-----------|
| 主要 | 朝日新聞・毎日新聞・Yahoo!ニュース・時事通信・TBS NEWS DIG・NHK |
| 経済 | 日経ビジネス・東洋経済・ダイヤモンドOL・財経新聞・**Bloomberg**（翻訳）・プレジデントOL・朝日新聞 経済・Yahoo! 経済・NHK |
| 政治 | 朝日新聞 政治・毎日新聞・TBS・時事通信（※後者3つは総合フィードを政治キーワードで絞り込み）・NHK |
| 国際 | AFP BB News・BBC Japan・**CNN.co.jp**・**DW News**（翻訳）・**ABC Australia**（翻訳）・Yahoo! 国際・NHK |
| IT・テック | ITmedia・ITmedia AI+・日経クロステック・GIGAZINE・Wired JP・**The Verge**（翻訳）・**Bloomberg Tech**（翻訳）・CNET Japan・Impress |
| 国内・社会 | Yahoo! 国内・TBS・NHK |
| 文化・科学 | 現代ビジネス・朝日新聞 文化／科学・Yahoo! 科学・sorae・NHK |

**（翻訳）** の付いたソースは英語配信のため、非公式Google翻訳エンドポイントで自動的に日本語化して表示する。GitHub Actions の共有IPからは Google 翻訳が 429 で拒否されるため、失敗分は `translate_pending_with_gemini` が Gemini でまとめて翻訳する（1ビルド最大1コール・新着分のみ。結果はキャッシュでビルド間に引き継ぐ）。翻訳できなかった記事は原文のまま表示し、（翻訳）ラベルを付けない。

### 鮮度フィルタと運用上の注意

- 記事は公開から **72時間以内**（`FRESH_HOURS`）のものだけを採用する。公開日時は `published_parsed` → `updated_parsed` の順で取得する（RDF/RSS1.0 系は後者にのみ日時が入る）。日時不明の記事は採用しない。
- **NHK の RSS は旧URL（`www3.nhk.or.jp/rss/news/`）が 2026-08-08 で凍結**され、`www.nhk.or.jp/rss/news/` へ移転していた。凍結URLを使い続けたことが「古い記事混入」の主因だった。
- 政治は専用フィードが乏しいため、総合フィードをタイトルのキーワードで絞り込む（`app.py` の `_KEYWORD_FEEDS`）。スポーツ・芸能語は除外する（`_KEYWORD_EXCLUDE`）。
- フィードURLは頻繁に変わる。追加・差し替え時は「HTTP生存」と「72時間以内の記事があるか」を必ず確認すること。

---

## 環境変数

Render のダッシュボード（Environment）で設定する。

| 変数名 | 必須 | 内容 |
|--------|------|------|
| `GEMINI_API_KEY` | 推奨 | Google AI Studio で取得。未設定時はテンプレート文に fallback |
| `FRESH_HOURS` | 任意 | 記事の鮮度の上限（時間）。未設定は72 |
| `PIXABAY_API_KEY` | 任意 | きょうのことば・余白コラムの画像フォールバック用。未設定時はスキップ |

---

## ローカル起動

```bash
git clone https://github.com/andydesuyo0206/my-news.git
cd my-news

pip install -r requirements.txt

# 環境変数を設定（任意）
export GEMINI_API_KEY=your_key_here
export PIXABAY_API_KEY=your_key_here

flask run
# → http://localhost:5000
```

---

## キャッシュ設計

| 対象 | TTL | 内容 |
|------|-----|------|
| RSSフィード | 30分 | `_cache` / `_cache_ts`（並列取得、`ThreadPoolExecutor(max_workers=6)`）。取得のたびに全入れ替えで、古い記事は持ち越さない |
| AI生成コンテンツ | 4時間 | `_ai_batch_cache`（全AIコンテンツを1APIコールで一括生成、ディスクにも永続化） |
| OGP画像 | プロセス存続中 | `_ogp_cache`（上限500件、FIFO） |
| Wikipedia画像 | プロセス存続中 | `_wiki_img_cache` |
| Pixabay画像 | 6時間 | `_pixabay_cache`（URLが約24hで失効するため定期再取得） |
| 翻訳結果 | プロセス存続中 | `_trans_cache`（原文をキーに永続キャッシュ） |

Gemini の無料枠を消費しすぎないよう、全AIコンテンツを1回のAPIコールに集約して4時間キャッシュし、429・タイムアウト時は次のモデルへ自動フォールバックする。

---

## AI分析の仕組み

`_refresh_ai_batch()` が1回のGemini呼び出しで以下をまとめて生成する：

1. **overview** — 今日のニュース全体を構造的に分析（潮流／カテゴリ横断の関連性／今後の注目点）
2. **shasetsu** — 注目記事1本についての論点・意義コメント
3. **picks** — 3記事についての「なぜ重要か」コメント（AIによる視点）

同時リクエストによる重複呼び出しは `threading.Lock` で防止し、API失敗時はテンプレート文へ自動フォールバックする。

---

## デプロイ（静的版：GitHub Actions + GitHub Pages）

Render の無料枠（月750時間・帯域5GB）を消費しないよう、サーバー常駐をやめて静的生成で配信する。

- `build_static.py` が Flask アプリを `test_client` で描画し、`dist/index.html`（最新版）・`dist/morning.html`（朝刊版）・`dist/health.json`・`dist/manifest.json` を書き出す
- 朝刊版：JST `MORNING_EDITION_AT`（既定 06:30）以降の最初のビルドでページを `.build-cache/morning/` に保存し、以後のビルドは保存した紙面の「朝刊以降の速報」枠（最大5件）だけを差し替える。確定時刻は `health.json` の `morning_edition`。朝刊版には「更新停止」の警告を出さない。紙面は確定時のテンプレートのまま（デザイン変更は翌朝の版から反映）
- `.github/workflows/build-deploy.yml` がビルドし、GitHub Pages へ公開（公開リポジトリの標準ランナーは無料）。起動は **cron-job.org から30分ごと**（下記）、GitHub の schedule（毎時7分・37分 UTC）は保険
- AI要約（4時間）・OGP画像・翻訳のキャッシュは `actions/cache` で次回ビルドへ引き継ぐ（Gemini 呼び出しは1日約6回）
- 記事が20件未満なら公開を中止し、前回の公開版を残す
- 静的版では「再読み込み」ボタン（最新ビルドの再表示）になり、画像はビルド時に取得済み。ビルドが3時間以上止まるとページ上部に警告を出す
- 公開リポジトリは60日間活動がないと schedule が止まるため、`keepalive` ジョブが1日1回ワークフローを再有効化する
- 監視は `health.json` を UptimeRobot のキーワード監視で見る（`"feeds_unhealthy": {}`）

初回のみ必要な設定：

1. リポジトリの Settings → Secrets and variables → Actions に `GEMINI_API_KEY`（任意で `PIXABAY_API_KEY`）を登録
2. Settings → Pages → Source を **GitHub Actions** にする

### 外部からの定期起動（cron-job.org）

GitHub の schedule は混雑時に遅延・欠落する。実測（2026-12-04〜18）では48回/日の予定に対し実行は2〜5回/日、間隔の中央値は約7時間だったため、外部スケジューラから `workflow_dispatch` を起動する。

- ジョブ：cron-job.org「my-news build」、30分ごと（Asia/Tokyo）、失敗時はメール通知
- `POST https://api.github.com/repos/andydesuyo0206/my-news/actions/workflows/build-deploy.yml/dispatches`、本文 `{"ref":"main"}`
- ヘッダー：`Authorization: Bearer <トークン>`・`Accept: application/vnd.github+json`・`X-GitHub-Api-Version: 2022-11-28`・`Content-Type: application/json`。成功は **204**
- トークン：Fine-grained PAT「my-news cron」（対象 `my-news` のみ・Actions: Read and write）。**有効期限 2027-12-18**。期限前に Regenerate して cron-job.org の値を差し替える
- API バージョン `2022-11-28` は 2028-03-10 にサポート終了予定（以降 410）。トークン更新時に新バージョンへの移行を検討する
- 401 はトークンの誤り（`Bearer` のつづり・半角スペース・貼り付け漏れ）

ローカルでの確認：`python build_static.py` → `python -m http.server --directory dist`

## デプロイ（Render・従来版／現在は不使用）

`render.yaml` を使って自動設定される。

```yaml
startCommand: gunicorn app:app --bind 0.0.0.0:$PORT --timeout 120 --workers 1
```

Render フリープランのコールドスタート（15分無操作でスリープ）が気になる場合は、[UptimeRobot](https://uptimerobot.com/) で定期 ping を設定すると解消できる（無料）。

`/health` エンドポイントでキャッシュ状態とフィード別の死活を確認可能（`feeds_unhealthy` に異常フィードだけを列挙。`state` は `ok` / `stale`=更新停止 / `empty`=404・0件 / `error`=例外）。

---

## 改善の経緯と今後の課題

### 実装済み（2026-11）

- 鮮度フィルタ（72時間・`FRESH_HOURS` で変更可）、公開日時の降順、`published_parsed` → `updated_parsed` のフォールバック
- フィード別の死活記録と `/health` への公開（`state`・件数・最新記事の経過時間・メモリ使用量）
- カテゴリ横断の重複排除（リンク正規化。専門カテゴリを優先し、総合の「主要」が譲る）
- 政治キーワード絞り込みの精度向上（タイトルのみ判定＋スポーツ・芸能語の除外）
- 記事の相対時刻表示とNEWバッジは既存のクライアント側JSが担当（`art-time` は `YYYY/MM/DD(曜) HH:MM` 形式を厳守。テストで固定）
- NHK フィードを移転先URLへ切替、AFP BB News（http）・Wired JP・ダイヤモンドOL（`/list/feed/rss/dol`）・財経新聞（`/rss/main.xml`）を復旧
- 毎日新聞の OGP（403）は取得を諦めてカテゴリ別タイルで代替（`_OGP_BLOCKED_HOSTS`）
- RSS 由来リンクの安全化：記事カードの `onclick` へのURL埋め込みを廃止して `data-href`＋JSリスナーに変更（スクリプト注入対策）。取り込み時に http(s) 以外のスキーム（`javascript:` 等）を `#` に無害化（`safe_link`）。記事は `noopener` で開く
- カテゴリ上位のソース偏り抑制：公開日時の降順を保ちつつ、上位7件では同一ソースを2件まで（`diversify`）
- AI要約の品質改善（2026-12）：
  - `gemini-2.5-flash` は 2026-12-01 停止（`gemini-3.5-flash-lite` へ自動転送）。主モデルは `gemini-3.5-flash-lite`（`gemini-3.8-flash` は無料枠で 429 が続くため）。拒否・429・タイムアウト時は `gemini-2.5-flash-lite` → `gemini-3.8-flash` の順に退避し、順序は環境変数 `GEMINI_MODELS`（カンマ区切り）で変更可。3.6 以降は temperature を無視するため送らない
  - 各カテゴリ6件（文化・科学を含む）に ID を振って要約付きで渡し、論点・ピックの記事は Gemini が重要度で選ぶ（カテゴリ先頭＝最新とは限らず重要ではないため）。存在しない ID・重複・同カテゴリ重複は破棄
  - プロンプトで事実をリスト内に限定し、無関係なニュースのこじつけを禁止
  - 論点欄は、AI がコメントした記事そのものを表示（以前はキャッシュ中のコメントと表示記事がずれることがあった）
  - `/health` の `ai` に、表示中の要約の出所（`gemini` / `template_*`）と使用モデルを表示
- NHK のカテゴリ番号の割当を修正（移転後は 0主要 1社会 2暮らし 3科学・文化 4政治 5経済 6国際 7スポーツ）
- ユニットテスト（`tests/`、`python -m unittest discover -s tests`）と GitHub Actions
- AI要約と鮮度の整合：ハイライトは72時間フィルタ後の記事から選ばれ、キャッシュは4時間のため、古い見出しを引きずらない

### 未対応・検討中

- **除外中のフィード** — ニューズウィーク日本版は公式サイトにRSSの案内が無く、フィード自体が廃止されたとみられる。47NEWS は `/rss` が CloudFront の403で拒否される（アクセス制限のため回避しない）。財経新聞の政治・社会セクションは廃止／更新停止。公式にRSSが再開されたら、生存と鮮度をテストして再追加する。
- **外形監視** — UptimeRobot 等で `/health` の `"feeds_unhealthy":{}` が崩れたら通知する（アカウント側の設定が必要）。
- **朝刊版のキャッシュ消失** — 朝刊版は `actions/cache` に保存しているため、キャッシュを全削除（`gh cache delete --all`）するとその日の朝刊版が消え、翌朝まで朝刊タブが出ない。
- **カテゴリ別の鮮度** — 現在は全カテゴリ共通。IT は短め・文化・科学は長めなどは要望次第。
- **日時不明記事の扱い** — 現在は採用しない方針。日時を持たないフィードを追加する場合に再検討。
- **メモリ使用量の実測** — `/health` の `max_rss_mb` で Render 上の値を確認する（Linux のみ表示）。
