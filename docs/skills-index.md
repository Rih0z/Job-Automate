# Skills 索引

[← README.md](../README.md)

このリポジトリをクローンして Claude Code で開くだけで、リポジトリ直下の `.claude/` が自動検出されて使える。全 skill が判定基準として参照する公式ベストプラクティスの構造化データは [anthropic-best-practices.json](../.claude/skills/_shared/anthropic-best-practices.json)（原則は同ファイルの `principles`、取得日と再取得条件は `fetched` と `refetch_when`）。

## 主要スラッシュコマンド

| コマンド | Skill本体 | 何をするか |
|---------|-------------|-----------|
| `/review-implementation` | [.claude/skills/review-implementation/SKILL.md](../.claude/skills/review-implementation/SKILL.md) | 実装を5軸（テスト・正確性・マネタイズ・ペルソナ・UX）で100点満点評価 |
| `/review-changes` | [.claude/skills/review-changes/SKILL.md](../.claude/skills/review-changes/SKILL.md) | 直近の変更差分を4軸（実装正確性・テストカバレッジ・テスト品質/戦略・追跡可能性）で100点満点評価。**別エージェントで実行**し客観性を確保 |
| `/review-skill` | [.claude/skills/review-skill/SKILL.md](../.claude/skills/review-skill/SKILL.md) | 作成・変更したSkillを構造化データ基準（`criteria/skill-quality.json`）で5軸（構造・トリガー・命令品質・出力設計・実用性）100点満点評価し、別エージェントの判定を記録として保存する |
| `/debate-proposal` | [.claude/skills/debate-proposal/SKILL.md](../.claude/skills/debate-proposal/SKILL.md) | 新規実装案・設計提案・方針転換案を採用前に、推進側/反対側/OSS前例調査+中立裁定の3本の独立エージェントに同じ一次資料だけを渡して議論させ、既存実装との重複・前提の事実検証・OSS前例・5観点で採否を裁定。**別エージェントで実行**し実装は行わない |

skill を作成・変更したら `/review-skill` は**必須**（規則の本体は [CLAUDE.md](../CLAUDE.md) の「YOU MUST: skill の作成・変更は review-skill を通す」。PASS の記録が無いまま完了報告・コミット・push をしない）。`/review-skill` の記録は `.claude/review-history/skill-review/` に残り、Stop hook が記録の無い skill を見つけると終了を止め、commit と push は PreToolUse hook（`.claude/hooks/pre-git-skill-review-gate.sh`）が全件で検査し、未レビューがあっても単独の `git commit -m '…'` と今の branch の `git push` はその commit・push に入る skill だけで判定する（git の hook〈`.githooks/`〉は基本的に使わず、`core.hooksPath` は設定しない）（コマンド文字列の照合なので、git の別名・スクリプト経由の push は見ない）（この repo の `.claude/settings.json` に登録した場合）。gate が exit 0 でも、全 skill が別エージェントのレビュー済みという意味ではない（既存 54 skill は負債台帳で免除）。コピー先では gate は働かない。

`/review-changes` は実装セッションとは別のエージェントを自動起動してレビューする（詳細は [AGENTS.md](../AGENTS.md)）。すべて `disable-model-invocation: true` のため自動発動せず、スラッシュコマンドとしてのみ起動する。

他のプロジェクトでもこの3件だけ使いたい場合:
```bash
mkdir -p ~/.claude/skills
cp -r .claude/skills/review-changes .claude/skills/review-implementation .claude/skills/review-skill ~/.claude/skills/
```
詳細な評価基準（`workflows/software-development/review-*.md` / `skills-building-guide.md`）も一緒にコピーすると、埋め込みの簡易基準ではなく詳細なチェックリストを使って評価する。

## 自動発動するSkills（ドメイン別）

`workflows/` 配下のプロンプトは全て `.claude/skills/<name>/SKILL.md` として skill 化されている。該当する話題を話した時に自動発動するか、`/<name>` で直接呼び出せる。個別の説明・トリガー文言は各 SKILL.md の frontmatter `description` に集約されており、本表では重複記載しない。

| ドメイン | 例 |
|---|---|
| 汎用ガバナンス | `agent-harness-bootstrap`（CLAUDE.md/rules/hooks 一式生成。由来台帳 `provenance.json` と構造化データ `_shared/anthropic-best-practices.json` を参照）・`harness-setup-review`（setup 後の抜け・混入検査）・`harness-compliance-audit`（直近変更分の機械検査 + 別エージェント判定）・`review-oss-contribution`・`skills-audit`・`skill-authoring-guide`・`select-slop-viewpoints`（資料の種類に応じて `stop-ai-slop-jp` の観点を JSON で選ぶ）・`stop-ai-slop-jp`（[iKora128/stop-ai-slop-jp](https://github.com/iKora128/stop-ai-slop-jp) 着想・MIT・vendoring）・`review-gate`（工程別レビューゲート）・`minimal-first-development`（作る前に解く問題・最小の版・『どうなったら足すか』の合図を決め、既存の物から削る候補を出す。削除はしない。観点は出典つきカタログ `_shared/best-practices/general/incremental-design.json`。CLAUDE.md の KH-0020 の手順）/ `test-first-development`（要件台帳 JSON・テストを先に書く基本サイクル・出典つき TDD 観点 35 件）・`single-session-tdd`（その上に工程ゲートを足す）・`repo-hygiene-patrol`・`blind-eval-harness`・`issue-lifecycle-tracking`・`workflow-coverage-and-structure`（README/workflows 追記漏れの機械検査。本リポジトリ固有・移植不可） |
| business-planning | `business-idea` / `business-proposal` / `generic-proposal` / `it-proposal` / `specification` / `ai-automation` とそれぞれの `review-*`・`multi-tenant-template-injector` |
| content-creation | `creative-text-art` / `slides-pro` / `review-blog` / `review-slides` / `slide-composition-planner`（pptx を作る前に構成・視覚設計・配色の役割を `deck-spec.json` に決める）/ `slide-clarity-review`（完成した pptx の分かりやすさを別エージェントで採点し、修正案を出して直させる。観点は出典付き JSON `_shared/slide-best-practices.json`。スライドを画像にして点検し、軸の点数は合否から導いた点と点検員の点の低い方）/ `slide-japanese-review`（完成した pptx の文面の日本語を、体言止め・箇条書きを減点しない基準で別エージェントが点検する。散文は `stop-ai-slop-jp`）。この 3 つを使う資料作成の流れは [slide-creation-kit.md](slide-creation-kit.md)。一部の観点には適用条件があり、当たらない資料では対象外 / `article-html-from-json`（記事の HTML を JSON 正本から決定的に作り、修正は指摘台帳に原文で記録して JSON に反映し、全件反映後に作り直す。流れは [article-html-kit.md](article-html-kit.md)）/ `docs-portal-html`（著者の好みの型。docs を、入口の index.html〈全ページを要約と状態つきで一覧・用語集のタブ〉とタブのページとして JSON 正本から作り、用語解説の全語に別エージェントの事実確認の記録を付ける。分野と読む順・最後に確かめた日を持ち、棚卸しの検査（inventory）で作業の残り・入口に載らない文書・リンク切れ・古い文書を候補に出す。別の生成器の出力は conform で型に合わせる。流れは [docs-portal-kit.md](docs-portal-kit.md)）/ `progress-report-format`（進捗報告を固定の章立てで出力する。形式は JSON `criteria/report-format.json`、データを検証して整形する）/ `sns-square-slides`（SNS 投稿に添える正方形のスライド 4 枚の構成と投稿文の分担を決め、設定 JSON を検査して 1080x1080 の JPEG を作る。投稿はしない）/ `thumbnail-generation` / `review-thumbnail` / `select-slop-viewpoints`（資料の種類に応じて `stop-ai-slop-jp` の観点を選び JSON で返す）|
| ops-management | `year-end-adjustment-csv` / `server-automation` / `server-init` / `server-windows-standard` / `review-ops` |
| customer-support | `chatbot-operation-design` / `review-chatbot-operation-design`（観点は JSON `criteria/chatbot-operation.json`。Anthropic 公式資料に出典のあるものと、公式根拠の無い運用慣行を区別して保持） |
| research-intelligence | `craft-beer-news-research` / `it-tech-news-research` / `general-news-research` / `investment-portfolio-analysis` / `seo-keyword-article-planner` / `blog-seo-growth-planner` / `research-deliverable-review` / `source-verification-scan` / `staged-investigation-workflow` |
| software-development (design/mcp/その他) | `architecture-diagram-docs`（アーキテクチャの概要文書と、構成図・データフロー図・フローチャート・設計の決定の図を、1 概念 1 枚の自己完結 HTML で作り検査する。観点は出典の逐語引用つき JSON `criteria/doc-practices.json` 143 件。流れは [architecture-doc-kit.md](architecture-doc-kit.md)）/ `ui-design-guidelines` / `ibm-carbon-design-system` / `avoid-ai-generated-design-look` / `customer-persona-design` / `review-persona-analysis` / `playwright-mcp-e2e-testing` / `mcp-server-setup` / `model-cost-optimization-routing` / `three-agent-tdd-workflow`（単一セッション版は `single-session-tdd`） |

上表は用途別の索引であり、移植時の採否を表すものではない。「汎用ガバナンス」のうち `harness-compliance-audit` / `skills-audit` / `skill-authoring-guide` / `review-gate` は公式原則の具体化（`official-derived`）で、移植時は推奨として事前に選ばれ、外すこともできる。`agent-harness-bootstrap` と `harness-setup-review` は移植元の clone で実行する skill で、移植先にはコピーしない。それ以外（TDD運用の各流儀・`repo-hygiene-patrol` 等の著者嗜好、`workflow-coverage-and-structure` のような本リポジトリ固有のもの、および business-planning / content-creation / research-intelligence / ops-management / customer-support と software-development 内デザイン系の業務ドメインプロンプト）は既定では移植されない**サンプル**である。このリポジトリの実運用から生まれた実例として同梱しているだけで、[provenance.json](../.claude/skills/agent-harness-bootstrap/provenance.json) の由来台帳に従いユーザーが選んだものだけ採用される。汎用的な harness 基盤だけが目的なら無視してよい。

既知の公式ベストプラクティス逸脱・改善バックログ（公式原則ごとの採用状況と CR-xx）は構造化データ [.claude/skills/_shared/compliance-status.json](../.claude/skills/_shared/compliance-status.json)、再監査手順は [.claude/skills/_shared/compliance-roadmap.md](../.claude/skills/_shared/compliance-roadmap.md) を参照。subagent 定義は [.claude/agents/readonly-reviewer.md](../.claude/agents/readonly-reviewer.md)（レビュアー・論者用。書き込み系ツールを持たない）。

## workflows/ ごとの推奨AIサービス

| カテゴリ | 推奨サービス |
|---|---|
| 全般（`workflows/content-creation` / `business-planning` / `ops-management` / `customer-support`） | [Claude](https://claude.ai) / [ChatGPT](https://chatgpt.com) / [Gemini](https://gemini.google.com) |
| リサーチ・ニュース収集（`workflows/research-intelligence`） | [Perplexity](https://www.perplexity.ai) / [Grok](https://grok.com) / [Gemini](https://gemini.google.com) |
| 開発（`workflows/software-development`） | [Claude Code](https://docs.anthropic.com/ja/docs/claude-code/overview) / [Cursor](https://www.cursor.com) / [Cline](https://cline.bot) |

各 workflow の個別プロンプト一覧・使用順序・レビュー基準は [workflows/README.md](../workflows/README.md) から各 `workflows/<name>/README.md` を参照。
