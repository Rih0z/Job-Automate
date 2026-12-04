# 用語の事実確認の記録（docs/site.json の glossary）

確認者: 別エージェント（readonly-reviewer、作成者とは別）。日付: 2026-12-04。基準: docs-portal-html の criteria/portal-pattern.json の DP-20・DP-23。

| 語 | 判定 | 根拠 |
|---|---|---|
| skill | OK | 公式 https://code.claude.com/docs/en/skills の「Claude uses skills when relevant, or you can invoke one directly」と、SKILL.md を含むフォルダを .claude/skills/<skill-name>/ に置くという記述。このリポジトリの .claude/skills/ もフォルダ単位。約 55 字・2 文、level product |
| harness | OK | README.md・CLAUDE.md が CLAUDE.md・rules・skills・hook の一式を harness と呼んでいる。約 60 字・2 文、level basic（product の方が合うかもしれないという任意の意見あり。差し戻しではない） |

全体の判定: 2 語とも OK。
