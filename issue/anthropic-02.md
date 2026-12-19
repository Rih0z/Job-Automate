# レビュー経路で食い違う基準を統一する

優先度 P1
長期計画: `docs/pages/roadmap.json`（通し順位 33）
関連: issue/anthropic-01.md（先行課題）、issue/anthropic-09.md（この票を先行課題に挙げる票）、.claude/skills/_shared/compliance-status.json#CR-02、.claude/skills/_shared/compliance-status.json#CR-46（本文が引く）、.claude/skills/_shared/compliance-status.json#CR-68（長期計画の関係の列）、.claude/skills/_shared/compliance-status.json#CR-77（課題の置き場を決める）

## 現状と問題

`review-skill/criteria/skill-quality.json` の S3 は5,000語、`skills-audit/references/criteria.md` は500行以下、`harness-compliance-audit/scripts/harness_check.sh` の S07 は500行未満を判定する。後者は基準をシェルに直接持ち、500行ちょうどで結果が分かれる。原則への参照と機械検査の値が同期していない。

## 完了条件

公式推奨は原則の項目JSON、ローカル閾値と用途別の上書きは共通の採点設定JSONに保持し、原則IDで対応付ける。判定の厳しさを各レビュー用途で設定し、機械検査と採点表は同じ値または明記した上書きを読む。499・500・501行の境界と日本語のサンプルで経路ごとの結果を検証する。関連 `.claude/skills/_shared/compliance-status.json#CR-02`、`.claude/skills/_shared/compliance-status.json#CR-46`。

[Anthropic公式ガイド](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)

## 進捗（2026-11-26）

機械監査の基準測定を実施した。日本語の本文で499行は PASS、500行と501行は WARN。日本語の説明は1,535文字と1,536文字が PASS、1,537文字が WARN。機械監査と一括監査では500行未満を同じ境界とし、機械監査の WARN と一括監査の SPLIT は用途別の扱い。採点の5,000語は引き続き別指標。次工程は共通 JSON への移行と全経路の比較。

## 正本の docs（2026-12-19）

この課題の正本の docs は docs/pages/design-philosophy.json の節 review-records に置く。

## 長期計画と配下スキルへの反映

先行課題は [anthropic-01](anthropic-01.md)。

1. 採点JSON・監査スクリプト・ガイドの重複を列挙し、公式推奨とローカル判定を識別。
2. 公式の共通値を原則の項目JSONから読み、ローカル閾値と製品・用途別の上書きは理由と出典を持つ共通の採点設定JSONから読む。
3. `.claude/skills/` 配下の既存スキルにも反映する。初期対象は `review-skill`、`skills-audit`、`harness-compliance-audit`、`skill-authoring-guide`。配下全体を棚卸しし、適用する変更と検証結果、または適用外理由をスキル単位で記録する。
4. [構造化レビュー観点](criteria/anthropic-02.json) と適用する公式原則JSONを参照し、テストや実行評価の結果を実装担当とは別のエージェントが照合する。独立レビューの判定と証拠を保存し、指摘を修正した版を再レビューして完了とする。
