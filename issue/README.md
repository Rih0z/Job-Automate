# 公式照合の観点の置き場

このディレクトリにあるのは、Anthropic の公式の原則と照らす時に使う観点 [criteria/anthropic-best-practices-audit.json](criteria/anthropic-best-practices-audit.json) だけ。使い方は [AGENTS.md](../AGENTS.md) の「公式準拠レビューで使う共通ルール」。

課題はここに置かない。課題の置き場は台帳 `.claude/skills/_shared/compliance-status.json` の CR だけで、足す時は `python .claude/skills/_shared/scripts/file_issue.py add <entry.json>` を使う。前にここにあった票 anthropic-01〜09 は、2026-12-25 の決定（CR-77）で CR-224〜CR-232 に移した。元の文は git の履歴にある。
