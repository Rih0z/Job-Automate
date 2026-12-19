# 常時読み込む指示と用途別の手順を見直す

優先度 P2
長期計画: `docs/pages/roadmap.json`（通し順位 82）
関連: issue/anthropic-04.md、issue/anthropic-06.md（先行課題）、issue/anthropic-09.md（この票を先行課題に挙げる票）、.claude/skills/_shared/compliance-status.json#CR-77（課題の置き場を決める）

## 現状と問題

`CLAUDE.md` は143行で、スライドや記事の作成、他プロジェクトへの移植、レビュー運用の案内が同居する。`review-skill` は skill 専用なので、このファイル自体の記述を用途ごとに移し、既存ルールの適用が維持されたことを確かめる経路が弱い。

## 完了条件

各段落の適用機会を確認し、全作業に必要な指示を CLAUDE.md に残し、用途別手順は対応スキル、ディレクトリに固有の指示はパス付きルールから読めるようにする。典型的な作業で必要な手順に辿れ、無関係な作業で読込が増えないことを確認する。

[Anthropic公式ガイド](https://code.claude.com/docs/en/memory)

## 進捗（2026-11-25）

状態は入口を先行実施。共通のレビュー規則を [AGENTS.md](../AGENTS.md) に置き、[CLAUDE.md](../CLAUDE.md) の `@AGENTS.md` から取り込む。CLAUDE.md を置かない一時リポジトリでも `codex debug prompt-input` で共通ルールの読み込みを確認した。残る段落の読込条件・用途別の再配置と、典型タスクでの適用確認は未実施。

## 正本の docs（2026-12-19）

この課題の正本の docs は docs/pages/design-philosophy.json の節 harness-building に置く。

## 長期計画と配下スキルへの反映

先行課題は [anthropic-04](anthropic-04.md)、[anthropic-06](anthropic-06.md)。

1. CLAUDE.mdの段落を利用タスクと読込条件に対応付ける。
2. 必要に応じてスキルやパス付きルールに移し、入口から辿れる状態を保つ。
3. `.claude/skills/` 配下の既存スキルにも反映する。初期対象は `agent-harness-bootstrap`、`harness-setup-review`、`harness-compliance-audit`、`skill-authoring-guide`。配下全体を棚卸しし、適用する変更と検証結果、または適用外理由をスキル単位で記録する。
4. [構造化レビュー観点](criteria/anthropic-07.json) と適用する公式原則JSONを参照し、テストや実行評価の結果を実装担当とは別のエージェントが照合する。独立レビューの判定と証拠を保存し、指摘を修正した版を再レビューして完了とする。
