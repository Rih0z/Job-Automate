# 改善前後を比較できる行動評価を用意する

優先度 P1
長期計画: `docs/pages/roadmap.json`（通し順位 40）
関連: issue/anthropic-01.md（先行課題）、issue/anthropic-07.md、issue/anthropic-09.md（この票を先行課題に挙げる票）、.claude/skills/_shared/compliance-status.json#CR-27、.claude/skills/_shared/compliance-status.json#CR-28（本文と長期計画の関係の列）、.claude/skills/_shared/compliance-status.json#CR-77（課題の置き場を決める）

## 現状と問題

既存 `.claude/skills/_shared/compliance-status.json#CR-27` と `.claude/skills/_shared/compliance-status.json#CR-28` は、スキルごとのシナリオ、スキル無しのベースライン、モデル別試験記録の欠落を記録している。静的な採点だけでは、変更が起動や成果物を改善したか比較できない。

## 完了条件

優先スキルから通常起動・類似依頼での非起動・代表的な失敗回復を含む評価を用意する。ルールは対象パス内外を追加する。同じ入力で基準版と変更版を比較し、モデル・対象版・期待結果・実測を再現できる形式で保存する。

[Anthropic公式ガイド](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)

## 進捗（2026-11-25）

状態は基準測定中。Haiku 5.5 の新規セッションで同じ `/review-skill review-skill` を実行し、有効側はハッシュ取得を要求、無効側はスキル無効と応答した。親リポジトリのコンテキストが見える構成だったため起動経路の証拠として扱う。成果物の品質、類似依頼での非起動、失敗回復とパス内外は未測定。 [比較の観点](criteria/anthropic-best-practices-audit.json) の `paired-evaluation` は保留。

## 進捗（2026-11-26）

親リポジトリ外に変更前後・有効無効の24条件を準備した。12ペアの静的確認では、同一モデル・入力・ツール設定を使い、各ペアの差を `skillOverrides` または対象ルールの有無に限定できた。実測は保留。前回の CLI が示した利用枠の解除予定は11月26日21:00（米国太平洋時間）。

## 正本の docs（2026-12-19）

この課題の正本の docs は docs/pages/design-philosophy.json の節 review-records に置く。

## 長期計画と配下スキルへの反映

基準測定は他の票に依存せず着手できる。変更版の正式評価と完了判定は anthropic-02・03・05 の独立レビューの後に行う。先行課題は [anthropic-01](anthropic-01.md)。

1. 現行版のスキル有無とルールのパス内外で、優先対象のベースラインを他の票を待たずに先行採取。
2. 同じ入力・モデル設定で変更版を測定し、起動・非起動・失敗からの回復を記録。運用対象モデルと評価対象を段階的に拡大する。
3. `.claude/skills/` 配下の既存スキルにも反映する。初期対象は `review-skill`、`skills-audit`、`skill-authoring-guide`、`blind-eval-harness`、`harness-compliance-audit`。配下全体を棚卸しし、適用する変更と検証結果、または適用外理由をスキル単位で記録する。
4. [構造化レビュー観点](criteria/anthropic-06.json) と適用する公式原則JSONを参照し、テストや実行評価の結果を実装担当とは別のエージェントが照合する。独立レビューの判定と証拠を保存し、指摘を修正した版を再レビューして完了とする。
