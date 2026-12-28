# ランキング診断の運用

通常の build-deploy で、翻訳・重複整理後、並べ替え直前の入力と実際の出力順を
Actions の別成果物 `ranking-diagnostics` に保存する。保持期間は1日。
公開リポジトリの Actions 成果物は第三者にも取得され得るため、公開RSS由来の
見出し・配信元・公開時刻・関連記事件数・URLハッシュ・診断IDだけを扱う。
本文、URL生値、画像、個人の設定、環境変数のダンプ、鍵を含めない。
Pages配信用 dist/ やキャッシュには入れない。追加の定期実行はない。
診断の保存・転送に失敗しても既存ニュース配信を止めない（ログに警告）。

1. 対象配信の Actions 実行から JSON を取得し、当該コミットの ranking.py で
   `python ranking_diagnostics.py ranking-diagnostics.json` を実行。
   integrity=true、全カテゴリ order_changed=false、demoted_counts が一致することを確認。
2. 同一JSONを候補ランキングで再生する（診断スクリプトと候補の ranking.py を同じディレクトリに置く）。
   各記事の診断ID・順位・上位枠・カテゴリ外判定、家庭向けハウツー判定を比較する。
3. 経済カテゴリの実記事を人間が独立にラベル付けする（JSONで記事IDと true/false の対応）。
   `python ranking_diagnostics.py ranking-diagnostics.json --labels labels.json --require-target`
   で欠落、陽性の末尾配置、確認済みラベルとの矛盾をチェックする。
   ラベルが不足する場合・対象なしの場合を合格扱いしない。
4. 他カテゴリの順位変化、政策・市場・企業記事の判定、画面上位枠への影響は別途レビュー。
   ラベルの正しさや未知の誤判定は自動的に保証されない。マージは自動化しない。

現行ランキングの必要入力に合わせたスキーマ1。今後ランキングが別の入力項目を使う場合は、
診断スキーマと回帰テストも更新する。過去の配信入力は復元できない。
