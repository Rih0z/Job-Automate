# 公式原則の変更を既存のレビュー記録に反映する

優先度 P1
長期計画: `docs/pages/roadmap.json`（完了。順位なし）
関連: issue/anthropic-01.md（先行課題）、issue/anthropic-04.md、issue/anthropic-08.md、issue/anthropic-09.md（この票を先行課題に挙げる票）、.claude/skills/_shared/compliance-status.json#CR-77（課題の置き場を決める）

## 現状と問題

`review-skill/scripts/append_skill_review_record.py` の `best_practices_snapshot` は取得日と最大経過日数だけを保存する。`skill_review_gate.py` が現行性を照合するのは対象の内容と採点JSONのハッシュ。公式原則の意味だけを変更しても旧レビューが残り、逆に採点JSONの変更は全記録を失効させる。

## 完了条件

採点に使った原則IDと判定に効く内容のハッシュを記録する。参照する原則が変わった記録を再レビュー対象にする。取得日だけの更新や無関係な原則の変更で有効性が変わらないことと、旧形式の移行を検証する。

[Anthropic公式ガイド](https://code.claude.com/docs/en/skills)

## 進捗（2026-11-26）

状態は進行中。新規の `review-skill` 記録は、原則の現行記述・適用先・規範性・公式節を判定用 SHA-256 に含める。取得日、互換項目、JSONの整形、原則の列挙順を変えても判定は維持される。旧記録は既存のファイル全体の SHA-256 で照合する。保存時の変更検出、重複防止、参照した原則の変更後の失効を回帰試験で確認した。[回帰試験](../.claude/skills/_shared/scripts/test_anthropic_review_manifest.py)

全体ゲートの既存失効58件を棚卸しした。57件には対象内容が一致する旧記録があるものの、採点基準のハッシュが異なる。残り1件には現行の対象内容と一致する記録がない。監査経路への適用と旧記録の再レビューは残っている。

変更後の `review-skill` は独立採点92点で PASS。公式照合の手動起動、段階的な参照、ツール事前承認も PASS。[独立採点記録](../.claude/review-history/skill-review/review-skill/20261127T003508Z-55cc170d.json)

## 正本の docs（2026-12-19）

この課題の正本の docs は docs/pages/design-philosophy.json の節 review-records に置く。無効になっていた記録の再レビューは 2026-11-27 に済んだ（352399f）。ほかの監査の入口への適用は残る。

## 進捗（2026-12-25）

残り（review-skill のほかの監査の入口への適用）を再開した。完了条件の 4 つ（原則の ID と内容の hash の記録、変わった記録の再レビュー、取得日だけの更新と無関係な原則の変更では変わらないこと、旧形式の移行）は、`review-skill` で満たしていることを 82fac97 で確かめ直した。ほかの監査の入口は、公式の原則を引く手順を挙げて、適用と適用外を理由つきで分けた。台帳の採用状況の行の見直しは anthropic-09 が引き受けた。`skills-audit` 1.4.3 で全体の監査の順番を直し、76 個の skill の棚卸しと条件ごとの証拠を `.claude/review-history/compliance/2026-12-25-anthropic-03.json` に残した（75b6dc0）。計画の審査 87 点、review-skill 91 点、記録の照合はどれも PASS。残る作業は無い。

## 長期計画と配下スキルへの反映

先行課題は [anthropic-01](anthropic-01.md)。

1. 現行レコードと旧レコードの扱い、判定に影響するフィールド、更新競合時の扱いを決める。
2. 使用した原則と採点設定の内容ハッシュを保存し、ゲートと記録保存時に照合する。
3. `.claude/skills/` 配下の既存スキルにも反映する。初期対象は `review-skill`、`harness-compliance-audit`、`skills-audit`。配下全体を棚卸しし、適用する変更と検証結果、または適用外理由をスキル単位で記録する。
4. [構造化レビュー観点](criteria/anthropic-03.json) と適用する公式原則JSONを参照し、テストや実行評価の結果を実装担当とは別のエージェントが照合する。独立レビューの判定と証拠を保存し、指摘を修正した版を再レビューして完了とする。
