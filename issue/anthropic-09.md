# 原則編集から影響確認までの保守手順を一つにする

優先度 P2
長期計画: `docs/pages/roadmap.json`（通し順位 68）
関連: issue/anthropic-01.md、issue/anthropic-02.md、issue/anthropic-03.md、issue/anthropic-04.md、issue/anthropic-05.md、issue/anthropic-06.md、issue/anthropic-07.md、issue/anthropic-08.md（先行課題）、.claude/skills/_shared/compliance-status.json#CR-46（本文が引く）、.claude/skills/_shared/compliance-status.json#CR-77（課題の置き場を決める。長期計画の関係の列）

## 現状と問題

`review-skill`、`skills-audit`、`harness-compliance-audit` は用途を相互に案内するが、原則IDを入力して全利用箇所・検証コマンド・再レビュー対象を出す共通手順がない。`used_by_index`、`principles[].used_by`、個別の参照はそれぞれ別に管理される。

台帳 `compliance-status.json` には、原則の意味が変わっても、その原則を引く行と課題の見直しを促す仕組みがない。原則を直させる入口は 4 か所あり（`_shared/compliance-roadmap.md` の軽量スイープ、`anthropic_catalog.py` の REFETCH の `next_text`、`agent-harness-bootstrap/maintainer-checklist.md`、`skill-authoring-guide/references/testing-and-checklist.md`）、どれも、文を変えた後に台帳のどこを見直すかは書いていない。

## 完了条件

項目JSONの索引と実参照から逆引きを作り、原則を1件変更したときの利用先、整合検査、再レビュー対象を一度に出す。`.claude/skills/_shared/compliance-status.json#CR-46`のような件数の手動同期を減らし、クリーンなチェックアウトで文書化した入口から一連の操作を再現する。

再レビュー対象には、skill の審査の記録のほか、`compliance-status.json` の `principles` の行と、open・backlog の課題のうちその原則を引く物を含める。今ある見直しの候補（下の節）は、着手の時の台帳で数え直し、1 件ごとに「そのまま」か「直した」と理由を残す。

[Anthropic公式ガイド](https://code.claude.com/docs/en/best-practices)

## 台帳の見直しの候補（2026-12-25、anthropic-03 から引き受けた）

`principles` の行が 33 件、open の課題が 5 件（CR-68・CR-72・CR-73・CR-76・CR-195）ある（82fac97 の時点）。誤りと決まった数ではなく、原則の変わった後の文と照らして確かめる候補の数。

- 見分け方: 行は、原則の意味の欄（`statement`・`current_statement`・`check`・`applies_to`・`normativity`・`normativity_note`）を最後に変えた commit が、台帳の同じ ID の行を最後に変えた commit より後の物。課題は、起票の日より後の日に、引いた原則の同じ欄が変わった物。
- 取り直しの命令（リポジトリのルートで。読むだけ、20 秒ほど）: `python .tmp/work/anthropic-03/stale_rows2.py`。2026-12-25 の一覧は `.claude/review-history/compliance/2026-12-25-anthropic-03.json` の `handed_over`。命令の script は端末だけの file で、無い時は見分け方のとおりに git の履歴から数える。
- 限界: 見直して変えなかった行は候補に残り、別の理由で行を変えると候補から消える。起票と同じ日に変わった原則は、課題の側では数えない。

## 正本の docs（2026-12-19）

この課題の正本の docs は docs/pages/design-philosophy.json の節 review-records に置く。

## 長期計画と配下スキルへの反映

先行課題は [anthropic-01](anthropic-01.md)、[anthropic-02](anthropic-02.md)、[anthropic-03](anthropic-03.md)、[anthropic-04](anthropic-04.md)、[anthropic-05](anthropic-05.md)、[anthropic-06](anthropic-06.md)、[anthropic-07](anthropic-07.md)、[anthropic-08](anthropic-08.md)。

1. 逆引きの入力と出力、既存参照索引・CR台帳との関係を設計。
2. 原則の変更から影響対象・検証・再レビューに辿る入口を作り、引継ぎ資料で再現する。
3. `.claude/skills/` 配下の既存スキルにも反映する。初期対象は `review-skill`、`skills-audit`、`harness-compliance-audit`、`skill-authoring-guide`、`harness-setup-review`、`agent-harness-bootstrap`。配下全体を棚卸しし、適用する変更と検証結果、または適用外理由をスキル単位で記録する。
4. [構造化レビュー観点](criteria/anthropic-09.json) と適用する公式原則JSONを参照し、テストや実行評価の結果を実装担当とは別のエージェントが照合する。独立レビューの判定と証拠を保存し、指摘を修正した版を再レビューして完了とする。
