# Job-Automate

**このリポジトリの本質は「他のプロジェクトの `CLAUDE.md` / rules / skills を、Anthropic 公式ベストプラクティスに準拠した状態へセットアップできること」である。** 対象プロジェクト直下に clone し、Claude Code から「セットアップして」と伝えるだけで、公式基準への準拠を別エージェントが検証しながら CLAUDE.md と harness 一式を生成する（[docs/setup-guide.html](docs/setup-guide.html)）。

副次的に、このリポジトリ自身も AI活用業務自動化のためのプロンプトライブラリとして機能する（[workflows/README.md](workflows/README.md)）。

公式ベストプラクティスは取得日・再取得条件付きの構造化データ [anthropic-best-practices.json](.claude/skills/_shared/anthropic-best-practices.json) として保持し、著者独自の運用嗜好は由来台帳 [provenance.json](.claude/skills/agent-harness-bootstrap/provenance.json) で公式由来と分けて管理する。別プロジェクトへは、公式由来の要素を必ず入れ（外せない）、著者の運用嗜好はあなたが選んだものだけを入れる。

skill を作成・変更したときの別エージェントレビュー（`/review-skill`）は**必須**で、完了報告・コミット・push の前に PASS の記録を残す（規則の本体は [CLAUDE.md](CLAUDE.md) の「YOU MUST: skill の作成・変更は review-skill を通す」）。レビューの有無は、記録と hook で確かめる（commit と push は PreToolUse hook〈[.claude/hooks/pre-git-skill-review-gate.sh](.claude/hooks/pre-git-skill-review-gate.sh)〉が全件で検査し、未レビューがあっても単独の `git commit -m '…'` と今の branch の `git push` は、その commit・push に入る skill だけで判定する。別の作業ツリーへの単独の commit は、その作業ツリーで同じように判定する。git の hook〈`.githooks/`〉は基本的に使わず、`core.hooksPath` は設定しない〈例外は、端末ローカルの対象の名前の混入を止める `.git/hooks/pre-push`〈CLAUDE.md の KH-0013〉と、ベストプラクティスのカタログの検査の `.git/hooks/pre-commit`〈CR-143〉〉。別名・変数・スクリプト経由の push は PreToolUse hook では見ない）（[.claude/skills/review-skill/SKILL.md](.claude/skills/review-skill/SKILL.md)）。gate が exit 0 でも、全 skill が別エージェントのレビュー済みという意味ではない。既存 54 skill は負債台帳で免除しており、全件レビューは未実施。

## ディレクトリ構成

```
Job-Automate/
├── .claude/skills/    Claude Code Skills（自動検出）
├── workflows/         業務ワークフロー単位のハーネス（詳細: workflows/README.md）
├── docs/              このリポジトリ自身のドキュメント（入口は docs/index.html）
├── AGENTS.md          エージェントの共通の決まり（参照資料は .claude/agent-separation.md）
└── CLAUDE.md          Claude Code 向けリファレンスマニュアル
```

## ドキュメント

文書の一覧・分野・読む順は入口 [docs/index.html](docs/index.html)（正本 [docs/site.json](docs/site.json)。GitHub の画面では site.json を読む）にある。文書を足す・直す・片付ける時の決まりも、入口の「docs の歩き方と管理の決まり」（[docs/pages/guide.json](docs/pages/guide.json)）にある。GitHub の画面では HTML が整形されずに出るので、入口のページになった文書は docs/pages/*.json を読む（本文が節ごとに入っている）。

## 不具合の報告

不具合や改善の提案は、[GitHub の Issues](https://github.com/Rih0z/Job-Automate/issues) に、起きたこと・再現の手順・期待した動きを書いて送る。

## ライセンス

[MIT License](LICENSE)。ただし `.claude/skills/stop-ai-slop-jp/` は第三者OSSのvendoringであり、同ディレクトリ内は同梱の独自MITライセンス・著作権表記（[LICENSE](.claude/skills/stop-ai-slop-jp/LICENSE)）が適用される。

## 運営者

[Koki Riho（Rih0z）](https://github.com/Rih0z) — GitHub / Twitter: [@rihobeer2](https://x.com/rihobeer2)
