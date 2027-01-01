# 改善のループ（段と部品の表）

> provenance: author-preference · id: claude-md-discovery-log / issue-lifecycle / issue-tracker / knowhow-ledger / claude-md-user-request-rule / close-verification-4-steps

気づいた問題を記録し、直し、決まりに入れ、効いたかを確かめ、移植元へ返す流れ。どの要素を選ぶと、どの段が動くかを見るために、selection-flow.md の 0-2 と 0-3 で使う。

- この表は、選んだ組でどの段が動くかを見るための物で、どの要素も必須にしない。採用を決めるのは利用者。
- 「組で入れる」は、要る要素のうち群 C の 6 つ（`claude-md-discovery-log`・`issue-lifecycle`・`issue-tracker`・`knowhow-ledger`・`claude-md-user-request-rule`・`close-verification-4-steps`）を選ぶ事。群 A・B の要素は、いつもの聞き方で決まる。
- 選ばない要素の働きの全部を、対象が前から自分で持つ時は、その要素を欠けに数えず、「段 1（発見）は対象の `<置き場>` が受け持つ」と示し、選択の記録のその要素の `note` にも置き場を書く。ただし、対象の物の置き場や語が、選ばない要素の契約（`provenance.json` の `target_contract.when_unselected`。例: `issues/`・`.claude/knowhow.json`）に当たるなら、移植の検証で違反になる（`claude-md-discovery-log` は空なので当たらない）。その時は、要素を選んで今の物を使うか、置き場を分けるかを、確定の前に利用者に決めてもらう。

## 段と部品

要る要素が 1 つでも欠けると、その段が切れる。

| 段 | 何をするか | 要る要素 | 足せる要素 | きっかけ | 止まる条件 | 切れると |
|---|---|---|---|---|---|---|
| 1 発見 | 作業中の別件・指摘に気づき、その場で 1 行残す | `claude-md-discovery-log` | `session-ledger`（利用者の指示を hook で全部残す） | 別件に気づいた時・利用者の指示 | 見返していない行（queued）が 0 件 | 気づいた事が会話と一緒に消える |
| 2 記録 | 合格の条件と一緒に課題にする | `issue-lifecycle` | `issue-tracker`（似た課題を探す） | 見返し・起票 | 合格の条件がある | 同じ問題を何度も初めから調べる |
| 3 原因 | 個人の行動で止めず、仕組みまで書く | `issue-lifecycle` | なし | 着手 | 原因が仕組みの言葉で書いてある | 直しが 1 回きりになる |
| 4 直し | 注意書きより仕組みを直す | `issue-lifecycle` | なし | 原因が分かった時 | 合格の条件を満たす | 直しが 1 回きりになる |
| 5 検証 | 作った者と別のエージェントが確かめる | `official-adversarial-review`、`separate-agent-review-cycle` | `agent-readonly-reviewer`（書き込めない審査役の定義） | 作り終えた時 | 合格する | 作った者の思い込みが残る |
| 6 決まりへの反映 | 次の作業が必ず読む所に入れる | `knowhow-ledger`、`claude-md-user-request-rule` | なし | 利用者の指示・同じ問題の 2 回目 | まだ反映していない決まりが 0 件 | 次の作業が同じ誤りをする |
| 7 効いたかの確かめ | 直した後の実際の場面で見る | `close-verification-4-steps`、`issue-lifecycle` | なし | 閉じる時・棚卸し | 確かめた結果の記録がある | 効かない直しに気づかない |
| 8 還元 | 移植した仕組みの不具合と改善を移植元へ返す | `issue-lifecycle` | `local-propagation`（ほかのリポジトリへ配る側だけ） | 移植した仕組みの問題に気づいた時・配る側の課題の終わり | 相手の課題のパスか、反映の記録がある | 改善と不具合が 1 つのリポジトリに留まる |
| 9 減らす | 要らない課題と決まりを消す | `issue-tracker` | なし | 棚卸し | 候補が無い | 課題と決まりが増え続ける |

## 出典

ID は、移植元の `.claude/skills/_shared/best-practices/index.json` に登録したカタログの項目。loop-engineering の項目は、無人で繰り返す仕組みのための物で、考え方だけを借りている。

| 段 | 項目 |
|---|---|
| 1 | loop-engineering.close-the-loop |
| 2 | incident-learning.keep-outage-history、task-management.acceptance-as-outcomes |
| 3 | incident-learning.system-causes-not-individual |
| 4 | incident-learning.prefer-system-change-over-reminder、incident-learning.actionable-follow-ups |
| 5 | ai-agent-operation.verify-against-objective、公式の原則 authoring.feedback-loops |
| 6 | 公式の原則 placement.build-setup-over-time、loop-engineering.harness-in-repo |
| 7 | loop-engineering.close-the-loop、ai-agent-operation.regression-cases-from-failures |
| 8 | なし（著者の運用の判断） |
| 9 | loop-engineering.able-to-subtract |
