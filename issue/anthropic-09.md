# 原則編集から影響確認までの保守手順を一つにする

優先度 P2
長期計画: `docs/pages/roadmap.json`（通し順位 78）
関連: issue/anthropic-01.md、issue/anthropic-02.md、issue/anthropic-03.md、issue/anthropic-04.md、issue/anthropic-05.md、issue/anthropic-06.md、issue/anthropic-07.md、issue/anthropic-08.md（先行課題）、.claude/skills/_shared/compliance-status.json#CR-46（本文が引く）、.claude/skills/_shared/compliance-status.json#CR-77（課題の置き場を決める。長期計画の関係の列）

## 現状と問題

`review-skill`、`skills-audit`、`harness-compliance-audit` は用途を相互に案内するが、原則IDを入力して全利用箇所・検証コマンド・再レビュー対象を出す共通手順がない。`used_by_index`、`principles[].used_by`、個別の参照はそれぞれ別に管理される。

## 完了条件

項目JSONの索引と実参照から逆引きを作り、原則を1件変更したときの利用先、整合検査、再レビュー対象を一度に出す。`.claude/skills/_shared/compliance-status.json#CR-46`のような件数の手動同期を減らし、クリーンなチェックアウトで文書化した入口から一連の操作を再現する。

[Anthropic公式ガイド](https://code.claude.com/docs/en/best-practices)

## 正本の docs（2026-12-19）

この課題の正本の docs は docs/pages/design-philosophy.json の節 review-records に置く。

## 長期計画と配下スキルへの反映

先行課題は [anthropic-01](anthropic-01.md)、[anthropic-02](anthropic-02.md)、[anthropic-03](anthropic-03.md)、[anthropic-04](anthropic-04.md)、[anthropic-05](anthropic-05.md)、[anthropic-06](anthropic-06.md)、[anthropic-07](anthropic-07.md)、[anthropic-08](anthropic-08.md)。

1. 逆引きの入力と出力、既存参照索引・CR台帳との関係を設計。
2. 原則の変更から影響対象・検証・再レビューに辿る入口を作り、引継ぎ資料で再現する。
3. `.claude/skills/` 配下の既存スキルにも反映する。初期対象は `review-skill`、`skills-audit`、`harness-compliance-audit`、`skill-authoring-guide`、`harness-setup-review`、`agent-harness-bootstrap`。配下全体を棚卸しし、適用する変更と検証結果、または適用外理由をスキル単位で記録する。
4. [構造化レビュー観点](criteria/anthropic-09.json) と適用する公式原則JSONを参照し、テストや実行評価の結果を実装担当とは別のエージェントが照合する。独立レビューの判定と証拠を保存し、指摘を修正した版を再レビューして完了とする。
