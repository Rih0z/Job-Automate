# 決定案の審査の記録（CR-196）

観点は `.claude/skills/review-gate/criteria/harness-plan.json`（合格は 85 点以上、must_pass の全部、high の指摘が 0）。審査役は別エージェント（readonly-reviewer）。

| 回 | 点 | 判定 | 主な指摘 |
|---|---|---|---|
| 1 | 66 | FAIL | high 2: 起動文が試験の条件と違う（`--max-findings all` と対象が無い）。公開可否の判定帯を変える直しが断りなしで入っている。medium 8 |
| 2 | 87 | PASS | 前回の 13 件は全部解けた。medium 1: 使い分けの表の正本が決まっていない。low 5 |

1 回目の後に、3 節の REVIEW.md を組 B・C でも走らせ（10 本）、作者の抜き取りの確かめを足した。2 回目の後に、残りの 6 件を次のように直した。

- 使い分けの表と起動文の正本を `.claude/agent-separation.md` の 1 か所にし、skill と docs からはそこを指す。
- review-changes の「無い」と「未確認」の使い分けと、コミット範囲の時に取る版を書いた。
- 誤りの元を直した 2 本（review-changes・review-implementation）を F1 で走らせ直した。結果は comparison.md。
- prompt-audit の「いつ」に、手引きの sha256 が変わった時を戻した。
- comparison.md の、許可されなかった行の件数と、食い違いの結論を直した。

skill の採点（review-skill）の後に、次も直した。どれも変えた後の内容で採点し直している。

- review-business-idea: 1 回目の採点が 88 点で不合格だった。市場性の軸を「TAM・SAM・SOM の数値を求めない」形にした直しが、同じ軸の他の確認点と採点目安に及んでいなかったため、そろえた。確認できた事項の欄と、行動原則の本文も依頼文に入れた。配点と判定帯は変えていない。
- debate-proposal: 手動専用であることを `when_to_use` に書き、引数の表記を角括弧にした。
- minimal-first-development: 公式の `/simplify` の案内を、点検の節の冒頭へ移した。

## 指示の文書の監査（harness-compliance-audit）

別エージェントの判定は、AGENTS.md 94・`.claude/agent-separation.md` 91・REVIEW.md 100 で、どれも PASS（blocker と major は 0）。機械の検査は AGENTS.md と変えた skill で FAIL 0・WARN 7（全部、description に「いつ使うか」の決まった語が無いという物）。REVIEW.md は機械の検査が種類を知らないので、エージェントの判定だけを受けた。今回の変更で生じた軽い指摘 4 件（公式が読む REVIEW.md は origin の既定 branch の版であること、消した節への案内、表の 2 行に当たる時の扱い、AGENTS.md の読む条件）は、判定の後に直した。
