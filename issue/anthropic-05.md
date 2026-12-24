# 公式ソース更新をどのレビュー経路でも同じように扱う

優先度 P2
長期計画: `docs/pages/roadmap.json`（完了。順位なし）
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

## 進み具合（2026-12-25 完了）

段 A（公式資料の取得日・期限・取れない時の判定を、レビューの入口で共通の命令に揃える）を `0522d5d` で、段 B（採点の記録を保存する側と確かめる側の期限の判定も、同じ判定に寄せる）を `54d4c34` で公開した。どちらも GitHub の点検は成功した。

- 完了条件は全部満たした。Windows と Linux で、同じ試験（共通の判定 21 件、監査の日付の検査 24 件、採点の記録 15 件）が全部通った。macOS は条件から外したので確かめていない。
- 審査は、実装が 96 点と 93 点、採点が review-skill 91 点・agent-harness-bootstrap 91 点・harness-compliance-audit 92 点。
- 審査の全回と、skill 76 件の棚卸し（適用する変更か適用外の理由）は `.claude/review-history/compliance/2026-12-24-anthropic-05.json` にある。
- 公式の出典を実際に取れない状態での、手順の通しの動きは確かめていない（script の試験と文の審査だけ）。
- ほかのリポジトリへ写す時は、`_shared/scripts/anthropic_catalog.py` と `_shared/anthropic-best-practices.json` を必ず一緒に写す。片方が無いか古いと、採点の記録の保存が断られる。

## 長期計画と配下スキルへの反映

先行課題は [anthropic-01](anthropic-01.md)。

1. 再取得契機、URL解決、期限、将来日と取得不能の扱いを仕様化。
2. 共通ローダーを使用し、ソースごとの確認結果を保存する。
3. `.claude/skills/` 配下の既存スキルにも反映する。初期対象は `skills-audit`、`review-skill`、`harness-compliance-audit`、`harness-setup-review`、`agent-harness-bootstrap`。配下全体を棚卸しし、適用する変更と検証結果、または適用外理由をスキル単位で記録する。
4. [構造化レビュー観点](criteria/anthropic-05.json) と適用する公式原則JSONを参照し、テストや実行評価の結果を実装担当とは別のエージェントが照合する。独立レビューの判定と証拠を保存し、指摘を修正した版を再レビューして完了とする。
