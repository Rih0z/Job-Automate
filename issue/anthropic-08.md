# 一括監査を中断後に再開し、改善結果を比較できるようにする

優先度 P2
長期計画: `docs/pages/roadmap.json`（通し順位 22）
関連: issue/anthropic-01.md、issue/anthropic-03.md（先行課題）、issue/anthropic-09.md（この票を先行課題に挙げる票）、.claude/skills/_shared/compliance-status.json#CR-72（長期計画の関係の列）、.claude/skills/_shared/compliance-status.json#CR-77（課題の置き場を決める）

## 現状と問題

`skills-audit/SKILL.md` は対象ごとに独立エージェントを起動し、最後に表を返す。プロジェクト直下の対象スキルは67件あるが、途中結果の保存先や再開時の再利用条件が手順にない。`.claude/agent-separation.md`（AGENTS.md の参照資料）は長時間の並列探索に進捗マニフェストを求めている。

## 完了条件

対象と使用基準のハッシュ、判定と根拠を呼び出し元が対象ごとに保存する。再開時は対象と基準が一致した完了済み結果を再利用する。途中で停止しても完了分を再実行せず、基準が変わった対象だけを再判定できることを検証する。

[Anthropic公式ガイド](https://code.claude.com/docs/en/sub-agents)

## 正本の docs（2026-12-19）

この課題の正本の docs は docs/pages/design-philosophy.json の節 review-records に置く。

## 長期計画と配下スキルへの反映

先行課題は [anthropic-01](anthropic-01.md)、[anthropic-03](anthropic-03.md)。

1. 対象ハッシュ・参照原則ハッシュ・完了状態を持つマニフェストを設計。
2. 独立エージェントの結果を呼び出し元が対象ごとに保存し、同じ入力に限って再開時に再利用する。短い読み取り専用レビューの完了結果を原子的に保存する。長時間探索を追加する場合は .claude/agent-separation.md に従い、担当エージェントに途中マニフェストの絶対パスを渡す。
3. `.claude/skills/` 配下の既存スキルにも反映する。初期対象は `skills-audit`、`harness-compliance-audit`、`review-skill`。配下全体を棚卸しし、適用する変更と検証結果、または適用外理由をスキル単位で記録する。
4. [構造化レビュー観点](criteria/anthropic-08.json) と適用する公式原則JSONを参照し、テストや実行評価の結果を実装担当とは別のエージェントが照合する。独立レビューの判定と証拠を保存し、指摘を修正した版を再レビューして完了とする。
