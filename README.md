# Job-Automate

**このリポジトリの本質は「他のプロジェクトの `CLAUDE.md` / rules / skills を、Anthropic 公式ベストプラクティスに準拠した状態へセットアップできること」である。** 対象プロジェクト直下に clone し、Claude Code から「セットアップして」と伝えるだけで、公式基準への準拠を別エージェントが検証しながら CLAUDE.md と harness 一式を生成する（[docs/setup-guide.md](docs/setup-guide.md)）。

副次的に、このリポジトリ自身も AI活用業務自動化のためのプロンプトライブラリとして機能する（[workflows/README.md](workflows/README.md)）。

公式ベストプラクティスは取得日・再取得条件付きの構造化データ [anthropic-best-practices.json](.claude/skills/_shared/anthropic-best-practices.json) として保持し、著者独自の運用嗜好は由来台帳 [provenance.json](.claude/skills/agent-harness-bootstrap/provenance.json) で公式由来と分けて管理する。別プロジェクトへは、公式由来の要素を必ず入れ（外せない）、著者の運用嗜好はあなたが選んだものだけを入れる。

skill を作成・変更したときの別エージェントレビュー（`/review-skill`）は**必須**で、完了報告・コミット・push の前に PASS の記録を残す（規則の本体は [CLAUDE.md](CLAUDE.md) の「YOU MUST: skill の作成・変更は review-skill を通す」）。レビューの有無は、記録と hook で確かめる（commit と push は git の hook〈`.githooks/`。clone した後に `git config core.hooksPath .githooks` を 1 回実行して入れる〉が、その commit・push に入る skill だけを、確定する内容とその中の記録で判定する。別の session が担当する skill の未レビューでは止まらない。git の hook が入るまでは、PreToolUse hook〈[.claude/hooks/pre-git-skill-review-gate.sh](.claude/hooks/pre-git-skill-review-gate.sh)〉が commit と push を全件で検査する。別名・変数・スクリプト経由の push は PreToolUse hook では見ない）（[.claude/skills/review-skill/SKILL.md](.claude/skills/review-skill/SKILL.md)）。gate が exit 0 でも、全 skill が別エージェントのレビュー済みという意味ではない。既存 54 skill は負債台帳で免除しており、全件レビューは未実施。

## ディレクトリ構成

```
Job-Automate/
├── .claude/skills/    Claude Code Skills（自動検出）
├── workflows/         業務ワークフロー単位のハーネス（詳細: workflows/README.md）
├── docs/              このリポジトリ自身のドキュメント（下表）
├── archive/           現行ワークフロー非採用の旧プロンプト（履歴参照用）
├── AGENTS.md          エージェント分離アーキテクチャ
└── CLAUDE.md          Claude Code 向けリファレンスマニュアル
```

## ドキュメント

| ファイル | 何が書いてあるか |
|---|---|
| [docs/setup-guide.md](docs/setup-guide.md) | 別プロジェクトへの移植手順・品質の保証範囲・検証と再同期 |
| [docs/skills-index.md](docs/skills-index.md) | 同梱スラッシュコマンド／Skills の一覧、移植時にサンプル扱いになるものの区別 |
| [docs/slide-creation-kit.md](docs/slide-creation-kit.md) | 資料作成キット: PowerPoint を構成決定 → 作成 → 別エージェントの点検（分かりやすさ・日本語）の順で作る流れ、点数の決め方、他プロジェクトへの入れ方 |
| [docs/architecture-doc-kit.md](docs/architecture-doc-kit.md) | アーキテクチャ文書キット: 概要文書と構成図・データフロー図・フローチャート・設計の決定の図を 1 概念 1 枚の HTML で作り、出典つきの観点 JSON と検査 script で確かめる流れ（`architecture-diagram-docs` skill） |
| [docs/docs-portal-kit.md](docs/docs-portal-kit.md) | docs の型キット（著者の好み）: 入口の index.html とタブのページと用語解説を JSON から作り、用語の事実確認を記録する流れ、他プロジェクトへの入れ方 |
| [docs/article-html-kit.md](docs/article-html-kit.md) | 記事 HTML キット: 記事の HTML を JSON（正本）から決定的に作り、修正の依頼は指摘台帳に記録して JSON に反映し、全件反映後に作り直す流れ、他プロジェクトへの入れ方 |
| [docs/design-philosophy.md](docs/design-philosophy.md) | 作成/レビュープロンプトの設計思想、ハーネス自体の組み立て方 |
| [docs/CHANGELOG.md](docs/CHANGELOG.md) | 変更履歴 |
| [workflows/README.md](workflows/README.md) | 業務ワークフロー（プロンプト本体）の一覧・追加手順 |
| [CLAUDE.md](CLAUDE.md) | Claude Code 向けリファレンスマニュアル。アップロードポリシー・応答ルールもここ |
| [AGENTS.md](AGENTS.md) | エージェント分離アーキテクチャ（レビューの客観性確保） |

## 不具合の報告

不具合や改善の提案は、[GitHub の Issues](https://github.com/Rih0z/Job-Automate/issues) に、起きたこと・再現の手順・期待した動きを書いて送る。

## ライセンス

[MIT License](LICENSE)。ただし `.claude/skills/stop-ai-slop-jp/` は第三者OSSのvendoringであり、同ディレクトリ内は同梱の独自MITライセンス・著作権表記（[LICENSE](.claude/skills/stop-ai-slop-jp/LICENSE)）が適用される。

## 運営者

[Koki Riho（Rih0z）](https://github.com/Rih0z) — GitHub / Twitter: [@rihobeer2](https://x.com/rihobeer2)
