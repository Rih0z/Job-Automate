# 用語の事実確認の記録（docs/site.json の glossary）

確認者: 別エージェント（readonly-reviewer、作成者とは別）。日付: 2026-12-04。基準: docs-portal-html の criteria/portal-pattern.json の DP-20・DP-23。

| 語 | 判定 | 根拠 |
|---|---|---|
| skill | OK | 公式 https://code.claude.com/docs/en/skills の「Claude uses skills when relevant, or you can invoke one directly」と、SKILL.md を含むフォルダを .claude/skills/<skill-name>/ に置くという記述。このリポジトリの .claude/skills/ もフォルダ単位。約 55 字・2 文、level product |
| harness | OK | README.md・CLAUDE.md が CLAUDE.md・rules・skills・hook の一式を harness と呼んでいる。約 60 字・2 文、level basic（product の方が合うかもしれないという任意の意見あり。差し戻しではない） |

全体の判定: 2 語とも OK。

## docs/pages/design-philosophy.json の glossary

確認者: 別エージェント（readonly-reviewer、作成者とは別）。日付: 2026-12-04。基準: 同上。

| 語 | 判定 | 根拠 |
|---|---|---|
| AI | OK | full_name の artificial intelligence は正式名として正しい（https://www.britannica.com/technology/artificial-intelligence ）。説明は一般の定義とこのページでの意味の限定を分けて書き、本文の「手順は AI に委ねる」「AIの進化に合わせて陳腐化する」の使い方と合う。2 文・150 字以内、level basic |
| CI | OK | full_name の continuous integration は正しい。説明は Martin Fowler の定義（https://martinfowler.com/articles/continuousIntegration.html 、統合のたびに自動ビルドとテストで検証する）と一致し、本文の「CI 閾値」の使い方とつながる。2 文・150 字以内、level basic |

全体の判定: 2 語とも OK。

## docs/pages/setup-guide.json の glossary

確認者: 別エージェント（readonly-reviewer、作成者とは別）。日付: 2026-12-04。基準: 同上。

| 語 | 判定 | 根拠 |
|---|---|---|
| LLM | OK | full_name の large language model は正しい（https://en.wikipedia.org/wiki/Large_language_model ）。説明は一般の定義と合い、本文の「LLM レビュアの判定」の使い方と食い違わない。約 50 字・2 文、level basic |
| SDK | OK | full_name の software development kit は正しい（https://en.wikipedia.org/wiki/Software_development_kit ）。Agent SDK を Claude Code をライブラリとして動かすものとする公式の説明（https://code.claude.com/docs/en/agent-sdk/overview ）と合い、本文の「claude -p や SDK から起動した場合」と一致する。約 75 字・2 文、level basic（任意の意見: 正式名は Claude Agent SDK） |

全体の判定: 2 語とも OK。
