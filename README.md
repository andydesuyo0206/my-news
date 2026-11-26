# My Daily News

国内外の一次ソースで組む、パーソナル朝刊ダッシュボード。（旧名：朝凪）

朝日・毎日・NHK・Bloomberg・The Verge など国内外のRSSフィードを集約し、AIによる構造分析・論点整理を加えたパーソナルニュースダッシュボード。Render.com のフリープランで動作する。

🌐 **デモ：** https://my-news-yqvv.onrender.com
> ※ Render フリープランのため、15分間アクセスがないとサーバーがスリープします。初回アクセスから表示まで最大30秒かかる場合があります。

---

## 主な機能

| 機能 | 内容 |
|------|------|
| **ニュース集約** | 7カテゴリ（主要・経済・政治・国際・IT・社会・文化）×複数ソースをRSSで並列取得 |
| **鮮度フィルタ** | 公開から72時間以内（`FRESH_HOURS` で変更可）の記事のみ表示（取り込み側・表示側の両方）。カテゴリは公開日時の降順で、先頭が最新記事。該当記事が無いカテゴリは「新しい記事がありません」を表示 |
| **AIによる構造分析** | Gemini 2.5 Flash が「今日を貫く潮流」「カテゴリ横断の関連性」「今後の注目点」を1APIコールで生成 |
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
AI       : Google Gemini 2.5 Flash（REST API、429時は flash-lite にフォールバック）
翻訳     : Google翻訳 非公式エンドポイント（APIキー不要）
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
| 経済 | 日経ビジネス・東洋経済・**Bloomberg**（翻訳）・プレジデントOL・朝日新聞 経済・Yahoo! 経済・NHK |
| 政治 | 朝日新聞 政治・毎日新聞・TBS・時事通信（※後者3つは総合フィードを政治キーワードで絞り込み）・NHK |
| 国際 | BBC Japan・**CNN.co.jp**・**DW News**（翻訳）・**ABC Australia**（翻訳）・Yahoo! 国際・NHK |
| IT・テック | ITmedia・ITmedia AI+・日経クロステック・GIGAZINE・**The Verge**（翻訳）・**Bloomberg Tech**（翻訳）・CNET Japan・Impress |
| 国内・社会 | Yahoo! 国内・TBS・NHK |
| 文化・科学 | 現代ビジネス・朝日新聞 文化／科学・Yahoo! 科学・sorae・NHK |

**（翻訳）** の付いたソースは英語配信のため、非公式Google翻訳エンドポイントで自動的に日本語化して表示する。

### 鮮度フィルタと運用上の注意

- 記事は公開から **72時間以内**（`FRESH_HOURS`）のものだけを採用する。公開日時は `published_parsed` → `updated_parsed` の順で取得する（RDF/RSS1.0 系は後者にのみ日時が入る）。日時不明の記事は採用しない。
- **NHK の RSS は 2026-08-08 から配信停止中**。再開すれば自動で復帰するよう各カテゴリ末尾に残しており、停止中は鮮度フィルタで除外される。
- 政治は専用フィードが乏しいため、総合フィードをタイトルのキーワードで絞り込む（`app.py` の `_KEYWORD_FEEDS`）。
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

Gemini 2.5 Flash の無料枠を消費しすぎないよう、全AIコンテンツを1回のAPIコールに集約して4時間キャッシュし、429発生時は `gemini-2.5-flash-lite` に自動フォールバックする。

---

## AI分析の仕組み

`_refresh_ai_batch()` が1回のGemini呼び出しで以下をまとめて生成する：

1. **overview** — 今日のニュース全体を構造的に分析（潮流／カテゴリ横断の関連性／今後の注目点）
2. **shasetsu** — 注目記事1本についての論点・意義コメント
3. **picks** — 3記事についての「なぜ重要か」コメント（AIによる視点）

同時リクエストによる重複呼び出しは `threading.Lock` で防止し、API失敗時はテンプレート文へ自動フォールバックする。

---

## デプロイ（Render）

`render.yaml` を使って自動設定される。

```yaml
startCommand: gunicorn app:app --bind 0.0.0.0:$PORT --timeout 120 --workers 1
```

Render フリープランのコールドスタート（15分無操作でスリープ）が気になる場合は、[UptimeRobot](https://uptimerobot.com/) で定期 ping を設定すると解消できる（無料）。

`/health` エンドポイントでキャッシュ状態とフィード別の死活を確認可能（`feeds_unhealthy` に異常フィードだけを列挙。`state` は `ok` / `stale`=更新停止 / `empty`=404・0件 / `error`=例外）。

---

## 今後の改善案

2026-11 の「古い記事混入」対応で見つかった課題・改善候補。優先度は目安。

### 優先度：高

- **死んだフィードの代替探し** — ダイヤモンドOL・AFP BB News（証明書不一致）・ニューズウィーク日本版・Wired JP・47NEWS・財経新聞が未復旧。生存と鮮度を確認して差し替える。

### 優先度：中

- **政治キーワードの精度向上** — 現在はタイトルのキーワード一致のみ（精度優先）。取りこぼしがあるため、除外語の追加や、Gemini によるカテゴリ分類の併用を検討する。
- **鮮度の閾値をカテゴリ別に** — `FRESH_HOURS` は環境変数で変更可能（実装済み）。IT は短め、文化・科学は長めなど、カテゴリ別の設定も候補。
- **記事の「古さ」の見える化** — 公開日時に加え、「3時間前」などの相対表示や、古い記事のトーンダウンを入れる。
- **AI要約キャッシュと鮮度の整合** — AI生成のハイライトは4時間キャッシュ。フィード更新後も古い見出しを最大4時間引きずるため、元記事の入れ替わりを検知して再生成する。
- **NHK フィードの代替** — NHK RSS は 2026-08-08 から停止中。再開待ちのほか、NHK NEWS WEB 側の別経路が使えないか調査する。

### 実装済み（2026-11）

- フィード別の死活記録と `/health` への公開
- カテゴリ横断の重複排除（リンク正規化。専門カテゴリを優先し、総合の「主要」が譲る）
- 鮮度の閾値 `FRESH_HOURS` の環境変数化（Render の Environment で設定。未設定・不正値は72）

### 優先度：低

- **毎日新聞の OGP が 403** — 記事ページの og:image 取得が拒否される。画像はカテゴリ別タイルで代替できているが、取得方法を見直す余地がある。
- **日時不明記事の扱い** — 現在は採用しない方針。日時を持たないフィードを追加する場合は、取得時刻を代用するか別扱いにするか決める。
- **自動テストの追加** — 鮮度判定（`is_fresh`）・日時フォールバック（`entry_datetime`）・キーワード絞り込みのユニットテストと、フィード生存を毎日チェックする CI（GitHub Actions）。
- **`/health` の外形監視** — UptimeRobot 等で `feeds_unhealthy` が空でなくなったら通知する（現状は手動確認）。
- **メモリ使用量の実測** — Render 無料枠（512MB）での実使用量を `/health` に出して、フィード数の上限を把握する。
