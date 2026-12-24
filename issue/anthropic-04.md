# ルール変更にも再利用できる独立レビューを用意する

優先度 P1
長期計画: `docs/pages/roadmap.json`（通し順位 34）
関連: issue/anthropic-01.md、issue/anthropic-03.md（先行課題）、issue/anthropic-07.md、issue/anthropic-09.md（この票を先行課題に挙げる票）、.claude/skills/_shared/compliance-status.json#CR-37（本文と長期計画の関係の列）、.claude/skills/_shared/compliance-status.json#CR-77（課題の置き場を決める）

## 現状と問題

`review-skill/SKILL.md` の gate は `.claude/skills/` 直下が対象。`harness-compliance-audit/SKILL.md` はルールを変更差分で判定するが、結果は `.tmp/` に保存する。このリポジトリの `workflows/software-development/rules/coding-principles.md` は同監査で列挙されるルールの配置に含まれない。既存の `.claude/skills/_shared/compliance-status.json#CR-37` に永続記録の不足が登録されている。

## 完了条件

常時読込の指示、パス付き `.claude/rules/`、ワークフローから読むルールを対象一覧に明示する。対象ごとに適用原則を分類して独立レビューに渡し、対象・基準・判定の記録を変更時に再利用できるようにする。各配置と `paths` の適用内外をサンプルで確認する。

[Anthropic公式ガイド](https://code.claude.com/docs/en/memory)

## 進捗（2026-11-25）

状態は一部実施。 [AGENTS.md](../AGENTS.md) と [公式準拠監査](../.claude/skills/harness-compliance-audit/SKILL.md) から、該当する [観点JSON](criteria/anthropic-best-practices-audit.json) の ID を独立レビュアーに渡す。選択した全観点に根拠付きの PASS が必要。機械検査の対象に AGENTS.md と `.codex/` を追加した。パス付き・ワークフロー内ルールの適用範囲と判定の永続化は残る。

## 正本の docs（2026-12-19）

この課題の正本の docs は docs/pages/design-philosophy.json の節 review-records に置く。

## 長期計画と配下スキルへの反映

先行課題は [anthropic-01](anthropic-01.md)、[anthropic-03](anthropic-03.md)。

1. CLAUDE.md、パス付きルール、workflows内のルールと適用先を列挙。
2. 配置・読込範囲別の項目JSONを参照し、別エージェントの指摘と根拠を永続化する。
3. `.claude/skills/` 配下の既存スキルにも反映する。初期対象は `harness-compliance-audit`、`review-skill`、`agent-harness-bootstrap`、`harness-setup-review`、`review-gate`。配下全体を棚卸しし、適用する変更と検証結果、または適用外理由をスキル単位で記録する。
4. [構造化レビュー観点](criteria/anthropic-04.json) と適用する公式原則JSONを参照し、テストや実行評価の結果を実装担当とは別のエージェントが照合する。独立レビューの判定と証拠を保存し、指摘を修正した版を再レビューして完了とする。
