# 公式原則を項目別JSONに分け、レビューで参照する

優先度 P1
長期計画: `docs/pages/roadmap.json`（完了。順位なし）
関連: issue/anthropic-02.md、issue/anthropic-03.md、issue/anthropic-04.md、issue/anthropic-05.md、issue/anthropic-06.md、issue/anthropic-08.md、issue/anthropic-09.md（この票を先行課題に挙げる票）、.claude/skills/_shared/compliance-status.json#CR-77（課題の置き場を決める）

## 現状と問題

`.claude/skills/_shared/anthropic-best-practices.json` に12カテゴリの原則が同居する。`review-skill/criteria/skill-quality.json` は `principles` にIDを持つが、同ファイルの固定依頼文は対象と採点JSONの `checks` だけで判定させる。公式原則の具体的な内容や出典が各判定に使われる契約がない。

## 完了条件

既存IDを維持し、原則1項目を1 JSONにする。公式URL、節、要約、適用先、要件か推奨か、取得日を保持し、索引で対象種別とIDから解決する。レビューには該当項目のパスのみを渡し、結果に原則ID・出典・対象の根拠位置を残す。既存の単一JSONを必要とする消費側は生成物で互換性を保ち、正本を手編集する箇所は一つにする。IDの重複・参照切れと、変更した原則が関連レビューに届くことを検査する。

[Anthropic公式ガイド](https://code.claude.com/docs/en/skills)

## 進捗（2026-11-25）

状態はクローズ。公式原則85件を独立照合し、[項目別カタログ](../.claude/skills/_shared/anthropic-principles/index.json) に移行した。旧集約形式の生成結果は既存 JSON と一致する。対象種別と ID に加え、採点観点の `principles[]` から該当ファイルを解決できる。

`review-skill` は対象・採点観点・該当原則の版を指定してレビューし、記録に原則 ID・公式節・対象行を保存する。保存前に版と根拠を検査する。参照した原則が変更された記録は再レビュー対象になる。

独立受入レビューは PASS。現行68スキルを確認し、直接参照する6スキルは独立採点を通過した。[適用範囲と採点記録](criteria/anthropic-01-coverage.json) · [代表スキルとルールの静的試験](criteria/fixtures/anthropic-01/representative-review.json) · [カタログ回帰試験](../.claude/skills/_shared/scripts/test_anthropic_catalog.py) · [記録回帰試験](../.claude/skills/_shared/scripts/test_anthropic_review_manifest.py)

ルールの実際の読込と発火は06で測定する。全リポジトリの厳格ゲートには既存の失効記録58件があり、push 前の条件は未達。

## 長期計画と配下スキルへの反映

工程 A。他課題の完了を待たずに着手できる。

1. 既存原則ID・出典・利用先を棚卸しし、1原則1 JSONのスキーマと索引を設計。
2. 既存IDを保って移行し、旧単一JSONは必要な間だけ生成。対象種別から適用原則を選び、レビュアーに該当JSONの絶対パスを渡す。代表ルールは試験経路で先行確認し、正式な導入は04で行う。
3. `.claude/skills/` 配下の既存スキルにも反映する。初期対象は `review-skill`、`skills-audit`、`harness-compliance-audit`、`harness-setup-review`、`agent-harness-bootstrap`、`skill-authoring-guide`。配下全体を棚卸しし、適用する変更と検証結果、または適用外理由をスキル単位で記録する。
4. [構造化レビュー観点](criteria/anthropic-01.json) と適用する公式原則JSONを参照し、テストや実行評価の結果を実装担当とは別のエージェントが照合する。独立レビューの判定と証拠を保存し、指摘を修正した版を再レビューして完了とする。
