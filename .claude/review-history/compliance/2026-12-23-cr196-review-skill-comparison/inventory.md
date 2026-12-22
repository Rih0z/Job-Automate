# 対応表: 自前のレビュー・点検の skill と、公式の物

作成 2026-12-23。`.claude/skills` の全ディレクトリ 76 件を、出来上がった物を審査・点検・採点するのが主な仕事かで分けた。in 31 件、out 44 件、`_shared`（共有の資料）1 件。漏れは 0 件（この表を作る時に一覧と突き合わせた）。

組の記号は A 変更差分、B 実装の全体、C 運用 script、D 指示の文面、E 作りすぎ、F 評価の仕組み、G 文面以外の harness、H 分野の採点。A〜E は同じ題材で走らせ、費用は comparison.md に実測を書いた。F〜H は走らせていないので費用は測っていない（別エージェント 1 本か、本体の session の分がかかる）。

## 自前の側（in）

| skill | 組 | 目的 | 対象 | 観点 | 起動 | 記録 | 重なる公式の物 |
|---|---|---|---|---|---|---|---|
| review-changes | A | 変更差分を採点する | 変更差分 | 実装の正しさ・網羅・試験の質・追跡の 4 軸 100 点 | 手動。別の `claude -p`（固定した写しだけを読む） | 応答だけ | /code-review、/simplify、/security-review |
| review-gate | A | 工程ごとに合否を出し、PASS まで次へ進ませない | 仕様・設計・試験・実装・リリース・ハーネスの変更計画 | criteria/*.json（must_pass あり） | 自動可。readonly-reviewer | 応答の JSON | 実装の工程だけ /code-review と重なる。ほかの工程に当たる公式の物は無い |
| review-implementation | B | プロジェクト全体を採点する | repo の実装の全体 | 試験・正しさ・マネタイズ・ペルソナ・UX の 5 軸 100 点 | 手動。readonly-reviewer | 応答だけ | /code-review のパス指定。マネタイズ・ペルソナ・UX は無い |
| review-ops | C | 運用 script と設定を採点する | サーバー初期設定・自動化の成果物 | 安全・冪等性・エラー処理・運用性・性能の 5 軸 100 点 | 手動。readonly-reviewer | 応答だけ | /code-review、/security-review |
| harness-compliance-audit | D | 変えた指示の file が公式の原則に合うかを判定する | CLAUDE.md・rules・skill・agent・hook | 機械検査と公式原則 JSON | 自動可。script と readonly-reviewer | 応答の JSON | prompt-audit、/doctor |
| review-skill | D | 1 本の skill を採点し、記録で commit の門を開ける | .claude/skills の 1 本 | skill-quality.json の 5 軸 100 点と公式原則 | 手動。readonly-reviewer | review-history/skill-review（内容の hash つき。hook が読む） | prompt-audit、skill-creator の評価 |
| skills-audit | D | 全 skill を 4 つの段に仕分ける | 全 skill と一覧の費用 | 公式原則と一覧の検査 | 手動。skill ごとに readonly-reviewer | review-history か応答 | prompt-audit、/skill-doctor |
| minimal-first-development | E | 作りすぎを防ぐ・削る候補を出す | 作る前の案と既存の物 | 最小構成のカタログ（出典つき） | 自動可。本体の session | 応答だけ | 手順 B が /simplify と重なる |
| blind-eval-harness | F | 複数の試料で盲検の評価を起動する | AI の出力の組 | 正解表を渡さない分離の手順 | 手動。実行役と採点役 | 走行のディレクトリ | skill-creator、build-eval、/eval-builder、`claude plugin eval` |
| harness-placement-review | G | 決まりをどの仕組みに置くかを決める | 新しい要望・harness の全体 | 公式の置き場の判定表 | 手動。本体と readonly-reviewer | 応答だけ | /doctor が一部（CLAUDE.md の整理の案） |
| harness-setup-review | G | 移植した harness の抜けと混入を調べる | セットアップ先の repo | 選択記録との突き合わせ | 自動可。script と readonly-reviewer | 応答だけ | 無し（/doctor は選択記録を知らない） |
| debate-proposal | H | 提案の採否を議論で決める | 提案と一次資料 | 5 観点 | 手動。3 本の別エージェント | 応答だけ | 無し |
| handoff-cold-read | H | 引継ぎ資料だけで再開できるかを確かめる | handoff | 5 問と照合 | 自動可。別の `claude -p` | 作業場の JSON | 無し |
| mcp-server-review | H | MCP サーバーを項目ごとに判定する | MCP の source と tool の定義 | カタログ mcp-server-authoring.json | 自動可。readonly-reviewer | review-history/mcp-server-review | 無し |
| repo-hygiene-patrol | H | file の置き方の乱れを探す | repo の file の一覧 | checks.json | 手動。本体の session | 応答だけ | 無し |
| research-deliverable-review | H | 調査の成果物を採点する | ニュース・SEO の成果物 | 5 軸 100 点 | 自動可。readonly-reviewer | review-record の形 | 無し |
| review-ai-automation | H | 自動化の事業案 10 件を採点する | ai-automation の出力 | 6 軸 100 点 | 自動可。readonly-reviewer | 応答だけ | 無し |
| review-blog | H | 公開前の記事を採点する | ブログの原稿 | 11 観点 110 点と gate | 手動。readonly-reviewer | 応答だけ | 無し |
| review-business-idea | H | 事業の企画書を採点する | business-idea の出力 | 6 軸 100 点 | 自動可。readonly-reviewer | 応答だけ | 無し |
| review-chatbot-operation-design | H | チャットボットの運用設計を採点する | 運用設計書 | 10 観点 100 点 | 自動可。readonly-reviewer | 応答だけ | 無し |
| review-oss-contribution | H | OSS への貢献の候補を選ぶ | 候補の .md | 4 基準で GO・HOLD・REJECT | 手動。readonly-reviewer | 応答だけ | 無し |
| review-persona-analysis | H | ペルソナの分析を採点する | customer-persona-design の出力 | 5 軸 100 点 | 自動可。readonly-reviewer | 応答だけ | 無し |
| review-proposal | H | 提案書を採点する | 提案書・企画書 | 6 軸 100 点 | 自動可。readonly-reviewer | 応答だけ | 無し |
| review-slides | H | HTML のスライドを採点する | slides-pro の出力 | 5 軸 100 点 | 手動。readonly-reviewer | 応答だけ | 無し |
| review-specification | H | 技術仕様書を採点する | specification の出力 | 5 軸 100 点 | 自動可。readonly-reviewer | 応答だけ | 無し（/code-review はコードの差分が対象） |
| review-thumbnail | H | サムネイルの合否を出す | PNG・JPEG | 整合性と見やすさの 2 軸 | 自動可。別エージェント | 応答だけ | 無し |
| slide-clarity-review | H | pptx の分かりやすさを採点し直させる | .pptx | clarity.json の軸 | 手動。readonly-reviewer | review-history/slide-clarity-review | 無し |
| slide-japanese-review | H | pptx の日本語を点検する | .pptx の文面 | axes.json の軸 | 自動可。readonly-reviewer | 応答だけ | 無し |
| source-verification-scan | H | 出典の無い記述・非公開の情報を探す | 調査・記事 | 4 つの分類 | 手動。readonly-reviewer | review-record の形 | 無し |
| stop-ai-slop-jp | H | 日本語の文章を直す・採点する | 日本語の文章 | コアの規則・5 軸・blocker | 自動可。採点は別エージェント | 応答だけ | 無し |
| workflow-coverage-and-structure | H | workflows の説明の漏れを調べる | workflows/ の一覧 | 一覧との突き合わせ | 自動可。script | 応答だけ | 無し |

## 自前の側（out）と理由

| skill | 理由 |
|---|---|
| agent-harness-bootstrap | harness を作る・剪定する。検証は harness-setup-review |
| ai-automation | 成果物や環境を作る・情報を集める skill で、審査をしない |
| architecture-diagram-docs | 図と文書を作るのが主。検査は作る手順の一部 |
| article-html-from-json | 記事の HTML を作る |
| avoid-ai-generated-design-look | UI の作り方の参考 |
| blog-seo-growth-planner | 成果物や環境を作る・情報を集める skill で、審査をしない |
| business-idea | 成果物や環境を作る・情報を集める skill で、審査をしない |
| business-proposal | 成果物や環境を作る・情報を集める skill で、審査をしない |
| chatbot-operation-design | 成果物や環境を作る・情報を集める skill で、審査をしない |
| craft-beer-news-research | 成果物や環境を作る・情報を集める skill で、審査をしない |
| creative-text-art | 成果物や環境を作る・情報を集める skill で、審査をしない |
| customer-persona-design | 成果物や環境を作る・情報を集める skill で、審査をしない |
| docs-portal-html | 文書を作るのが主。検査は生成器の働き |
| general-news-research | 成果物や環境を作る・情報を集める skill で、審査をしない |
| generic-proposal | 成果物や環境を作る・情報を集める skill で、審査をしない |
| ibm-carbon-design-system | 成果物や環境を作る・情報を集める skill で、審査をしない |
| investment-portfolio-analysis | 成果物や環境を作る・情報を集める skill で、審査をしない |
| issue-lifecycle-tracking | 課題の管理。台帳の検査は script の働き |
| it-proposal | 成果物や環境を作る・情報を集める skill で、審査をしない |
| it-tech-news-research | 成果物や環境を作る・情報を集める skill で、審査をしない |
| mcp-server-setup | 成果物や環境を作る・情報を集める skill で、審査をしない |
| model-cost-optimization-routing | モデルの使い分けの設定を作る |
| multi-tenant-template-injector | 成果物や環境を作る・情報を集める skill で、審査をしない |
| playwright-mcp-e2e-testing | アプリを動かす試験で、公式では /verify・/run が近い。レビューの skill ではない |
| progress-report-format | 成果物や環境を作る・情報を集める skill で、審査をしない |
| readable-tech-docs | 文書を作るのが主。中の読み手テストは作る手順の一部 |
| select-slop-viewpoints | 観点を選ぶだけで、審査はしない（stop-ai-slop-jp が使う） |
| seo-keyword-article-planner | 成果物や環境を作る・情報を集める skill で、審査をしない |
| server-automation | 成果物や環境を作る・情報を集める skill で、審査をしない |
| server-init | 成果物や環境を作る・情報を集める skill で、審査をしない |
| server-windows-standard | 成果物や環境を作る・情報を集める skill で、審査をしない |
| single-session-tdd | 開発の進め方。審査は review-gate に任せる |
| skill-authoring-guide | skill の書き方の参考 |
| slide-composition-planner | 作る前の構成を決める |
| slides-pro | 成果物や環境を作る・情報を集める skill で、審査をしない |
| sns-square-slides | 成果物や環境を作る・情報を集める skill で、審査をしない |
| specification | 成果物や環境を作る・情報を集める skill で、審査をしない |
| staged-investigation-workflow | 調査を進める手順 |
| table-message-design | 表を作る・直す |
| test-first-development | 開発の進め方と要件台帳 |
| three-agent-tdd-workflow | 開発の進め方。審査役の手順は開発の 1 役 |
| thumbnail-generation | 成果物や環境を作る・情報を集める skill で、審査をしない |
| ui-design-guidelines | UI を作る・直す手引き |
| year-end-adjustment-csv | 成果物や環境を作る・情報を集める skill で、審査をしない |

## 公式の側（Claude Code 2.1.355。取得日はどれも 2026-12-23）

| 名前 | 目的 | 対象 | 観点 | 起動 | 費用 | 記録 | 出典 |
|---|---|---|---|---|---|---|---|
| /code-review（別名 /review） | 正しさの欠陥と CLAUDE.md の違反を探す | 今の差分・PR・branch・パス | effort の段で深さを変える。REVIEW.md で足せる | 利用者も Claude も。`ultra` は cloud の有料 | session の利用量。実測は comparison.md | 無し（`--comment` は PR に書く） | https://code.claude.com/docs/en/code-review-local |
| /simplify | 再利用・単純化・効率の整理をして直しを当てる | 変えたコード | 整理だけ。欠陥は探さない | 利用者も Claude も | 同上 | 作業ツリーの変更 | https://code.claude.com/docs/en/commands |
| /security-review | 安全の欠陥を探す | branch の差分 | 安全だけ | 利用者も Claude も。origin が要る | 同上 | 無し | https://code.claude.com/docs/en/commands |
| /verify | アプリを動かして変更を確かめる | 動くアプリ | 動きの確認 | 利用者も Claude も | 測っていない | 無し | https://code.claude.com/docs/en/commands |
| /doctor（prompt-audit を含む） | 環境の不具合を調べ、指示の文面を監査する | 利用者の設定・指示の file | 設定の検査と prompt-audit | 利用者 | 測っていない | 無し | https://code.claude.com/docs/en/commands |
| /skill-doctor | skill の文脈の費用と使用の頻度を見る | 入っている skill | 費用と頻度 | 利用者 | 測っていない | 無し | https://code.claude.com/docs/en/commands |
| claude-api の prompt-audit | 古いモデル向けの指示・矛盾・古い事実を探す | CLAUDE.md・skill・prompt | 同梱の手引きの 4 群 | 利用者も Claude も | 実測は comparison.md | 報告と差分案（保存は呼ぶ側） | Claude Code 2.1.354 に同梱の prompt-audit.md |
| claude-api の harness-audit | API を呼ぶ agent のコードを監査する | agent のコード | 同梱の手引き | 利用者も Claude も | この repo に対象が無い | 報告と差分案 | 同梱の harness-audit.md |
| claude-api の build-eval | 評価の題材と採点を作る | Claude を使うアプリ | 聞き取りで決める | 利用者も Claude も | 測っていない | 作った script | 同梱の build-eval.md |
| skill-creator | skill を作り、評価と比較を回す | skill | 評価の題材ごとの合否 | 利用者も Claude も | 測っていない | 走行の記録 | skill の一覧の説明文 |
| /eval-builder | /code-review と Claude Approvals を repo の過去で試す | repo の過去の PR | 見つけた割合 | 利用者も Claude も | 測っていない | 評価の組 | https://code.claude.com/docs/en/commands |
| `claude plugin eval` | plugin の評価を走らせる | plugin | case ごとの合否 | 利用者 | 測っていない | JSON の結果 | https://code.claude.com/docs/en/commands |
| /claude-approvals | PR の自動承認の方針を作る | .claude/approvals.yml | 対象外（レビューの結果を出さない） | 利用者も Claude も | 測っていない | 方針の file | https://code.claude.com/docs/en/commands |
| /ship・/steward | PR を出して見守る | PR | /code-review を呼ぶ | 利用者だけ | 測っていない | PR | https://code.claude.com/docs/en/commands |
