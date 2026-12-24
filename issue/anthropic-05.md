# 公式ソース更新をどのレビュー経路でも同じように扱う

優先度 P2
長期計画: `docs/pages/roadmap.json`（通し順位 11）
関連: issue/anthropic-01.md（先行課題）、issue/anthropic-09.md（この票を先行課題に挙げる票）、.claude/skills/_shared/compliance-status.json#CR-34、.claude/skills/_shared/compliance-status.json#CR-45（本文と長期計画の関係の列）、.claude/skills/_shared/compliance-status.json#CR-77（課題の置き場を決める）

## 利用者の要望

- 2026-12-24「この計画も統合してあなたが振り分けで他エージェントに担当させて」（貼られた文の要点: 引継ぎ資料を受領し、CR-191 とこの票を止めた所から仕上げる。重ならない所は並列エージェントで進める）
- 2026-12-24「macは一旦無視で良い。」（macOS での確かめを GitHub の点検に足すかを聞いた時の返事）

## 現状と問題

`skills-audit/SKILL.md` は `source_url` を取るよう指示するが、正本のURLは `sources.<id>.url` にある。`harness_check.sh` は YAML を優先候補にする一方、JSON処理を用いる。同じ監査の鮮度計算は GNU `date -d` 依存。既存 `.claude/skills/_shared/compliance-status.json#CR-34`、`.claude/skills/_shared/compliance-status.json#CR-45` が未収録原則と日付の移植性を扱う。

## 完了条件

全レビュー経路が共通のJSONローダーでソース・鮮度・再取得条件を解決する。取得できない場合は、対象と古さを記録に残す。Windows、Linuxで期限内・期限超過・無効日付・取得不能の結果が一致することを検証する（macOS は 2026-12-24 の利用者の返事で条件から外した。確かめていない）。

[Anthropic公式ガイド](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)

## 正本の docs（2026-12-19）

この課題の正本の docs は docs/pages/setup-guide.json の節 scope に置く。

## 進み具合と次の一手（2026-12-24）

着手した。別の作業ツリー `.claude/worktrees/anthropic-05`（branch は `anthropic-05`）で進めていて、変更はまだ commit していない。計画・試験・実装の審査の記録は `.tmp/work/anthropic-05/rounds.md`、続きの状態は同じ場所の `status.md`（どちらも端末ローカル）にある。

次の一手: 実装の審査と、変えた skill の採点の PASS を確かめて main に取り込み、`docs/pages/setup-guide.json` の説明を直す。Linux での一致は 2026-12-24 に確かめた。

## 長期計画と配下スキルへの反映

先行課題は [anthropic-01](anthropic-01.md)。

1. 再取得契機、URL解決、期限、将来日と取得不能の扱いを仕様化。
2. 共通ローダーを使用し、ソースごとの確認結果を保存する。
3. `.claude/skills/` 配下の既存スキルにも反映する。初期対象は `skills-audit`、`review-skill`、`harness-compliance-audit`、`harness-setup-review`、`agent-harness-bootstrap`。配下全体を棚卸しし、適用する変更と検証結果、または適用外理由をスキル単位で記録する。
4. [構造化レビュー観点](criteria/anthropic-05.json) と適用する公式原則JSONを参照し、テストや実行評価の結果を実装担当とは別のエージェントが照合する。独立レビューの判定と証拠を保存し、指摘を修正した版を再レビューして完了とする。
