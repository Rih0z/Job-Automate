# prompt-audit の報告: Job-Automate（2026-12-22、CR-194）

## 前提

- 手順書: claude-api skill（Claude Code 2.1.354 に同梱）の `shared/prompt-audit.md`。`/doctor prompt-audit` は利用者が打つ命令なので、同じ名前の公式の手順書を同等の手段として使った。
- プロジェクトの root: このリポジトリの直下。監査した版: 9814fd1。行番号はこの版の物。
- 対象のモデル: Opus 5.6（監査を動かしたモデル）。`model` を固定した agent・skill の定義は無い。
- 全文を読んだ file: `CLAUDE.md`・`AGENTS.md`・`.claude/agent-separation.md`・`.claude/request-intake.json`・`.claude/skills/agent-harness-bootstrap/template.md`。
- 検索だけの file: `.claude/skills` の SKILL.md と参照の md、`.claude/agents`、参照の JSON（criteria など）、knowhow などの規則の JSON、`workflows/` の md。手順書の検索語と日本語の同じ意味の語、md の参照先・script・オプションの実在を照合し、当たった所の前後を読んだ。**検索に当たらない不備は見落としうる。0 件は「無い」ことの証明ではない。** 参照先とオプションの照合は `workflows/` と JSON には一部しか当てていない（`workflows/` は md のリンクだけ）。
- 外した物: `_shared` の公式・一般のカタログと CR の台帳（引用と記録）、試験の素材、`.claude/worktrees/`・`.tmp/`・`node_modules`。シンボリックリンクは `.tmp/` の中の 1 件だけで、対象に当たらない。
- .env files, credential files, private keys, and a coding agent's settings and MCP files are outside this audit, so a prompt or model ID kept in one may not have been checked.
- git の履歴: 使えた。

## 要約

害の大きい不備は見つからなかった。一番効くのは次の 2 つ。(1) 他のリポジトリへ配る雛形とプロンプトの 3 file に「Ultrathink. Don't hold back. Give it your all!」の類が残っていた（JA-02・JA-09。古い物は 2025-06 から）。(2) `workflows/README.md` が、CLAUDE.md が使わないと決めた `.claude/commands/` に置くよう案内していた（JA-10）。

件数（番号の数）: Group 1 = 8（JA-02・03・04・08・09、F-01・02・04）、Group 2 = 12（JA-01・05・06・07・10・11、F-03・05・06・07・08・09）、Group 3 = 0（検索の範囲で）、Group 4 = 該当なし（request を組む code が無い。subagent の定義は 1 本だけで重複も無い）。

This audit did not run your code or prompts, so it has not measured what any change does on your project. Test each change before you rely on it.

## 指摘（確信度の高い順）

skill の path は `.claude/skills/` を略した。

| 番号 | 場所 | 引用 | パターン | 理由 | 確信度 | 処置 | 状態 |
|---|---|---|---|---|---|---|---|
| JA-01 | `CLAUDE.md:159` | 「トップレベルは `CLAUDE.md` / `README.md` / `AGENTS.md` / `.claude/`（skills）/ `workflows/`…」 | Group 2 Volatile specifics | 実際の直下には `issue/` と `.githooks/` もある。`issue/` は CLAUDE.md 自身が課題の置き場として使う | high | rewrite（2 つを足す） | 直した |
| JA-10 | `workflows/README.md:7`・`:11`・`:31` | 「リポジトリ直下 `.claude/skills/` or `.claude/commands/` に対応する Skill/Command を追加する」 | Group 2 矛盾 | `CLAUDE.md:92` は「`.claude/commands/*.md` の旧形式は使わない」。blame で README は 2026-07-31、CLAUDE.md は 2026-09-11 なので、新しい方に合わせる。`.claude/commands/` は実在しない | high | rewrite（commands を外す） | 直した |
| JA-11 | `skill-authoring-guide/SKILL.md:3`・`:14`・`:261`・`:275` | 「or is the evaluation basis for /review-skill」「`/review-skill` の評価基準として参照する」「上記「他プロジェクトで使う場合」のとおり」 | Group 2 Volatile specifics | review-skill の採点基準は `review-skill/criteria/skill-quality.json` で、review-skill はこの guide を参照していない。261 行は 19 行の段落を経て「前提と代替」の節へ案内していたので、節を直接指すように短くした（参照切れではない）。skill の採点者が見つけた | high | rewrite（実際の採点基準と節名に合わせる） | 直した |
| JA-02 | `agent-harness-bootstrap/template.md:80` | 「*[Optional: チーム鼓舞 1 行 — 例: "Ultrathink. Don't hold back. Give it your all!"]*」 | 1a Boosters | 今のモデルに急かす語は要らない。雛形なので移植先へ広がる。公式の文書（code.claude.com の model-config、2026-12-22 に取得した先頭 10 万字）が `ultrathink` を説明するのは利用者が打つ prompt の中の語としてで、CLAUDE.md に書いた時の扱いは見つからなかった | medium | remove | 直した（CR-192 の (6)） |
| JA-09 | `workflows/software-development/mcp/playwright.md:247`、`workflows/software-development/rules/coding-principles.md:275-276`・`:509` | 「Ultrathink. Don't hold back. give it your all！」「Ultrathink - 深く考え抜く」 | 1a Boosters | 同上。blame では 275 行が 2025-06-29、509 行が 2026-01-28 | medium | remove | 直した |
| JA-03 | `skill-authoring-guide/SKILL.md:227`、`workflows/software-development/skills-building-guide.md:154` | 「CRITICAL: Before calling create_project, verify:」 | 1a | 「良い例」として示すので、これを手本に書く skill に強調語が広がる。具体的な条件の並びが良い例の中身で、強調語は要らない | medium | rewrite（`CRITICAL: ` を外す） | 直した |
| JA-04 | `agent-harness-bootstrap/operational-knowhow.md:305` | 「**IMPORTANT** — skills 更新時のレビュー要件:」 | 1a | 理由の付かない強調。移植先の rules に写る文 | medium | rewrite（強調語を外す） | 直した |
| JA-05 | `CLAUDE.md:10`・`:74`・`:101`・`:103`・`:119`・`:123`・`:161` | 「(2026-09-01 制定・2026-09-04 改訂)」「(2026-09-02 追加)」など 7 か所 | Group 2 History narratives | 決まりの効力は日付に依らず、日付は git の履歴で分かる。毎 session 読み込まれる。決まりの理由や、由来台帳の履歴を指す例（同じ節の 2026-09-04 の再分類）、AGENTS.md の「2026-12-10 の全 session 共通の決まり」は、出所を示すので残す | medium | rewrite（日付だけ外す） | 直した（利用者の承認の後。commit 81ee4f3） |
| JA-06 | `customer-persona-design/SKILL.md:24`・`:27` | 「要約を示してユーザーの承認を得てから Phase 4 に進む」 | Group 2 承認の決まり（Blanket approval requirements） | 戻せる作業（文書の続き）の前で止まる。誰が何のために求めたかの記録が無い。CLAUDE.md の「基本は人間に聞かず」とも向きが違う | medium | rewrite（要約を示して続け、直しを求められたら戻る） | 直した（利用者の承認の後。commit dd25e35） |
| JA-07 | `model-cost-optimization-routing/SKILL.md:82`・`:96` | 「ファイルは、ユーザーの了承を得てから作る」 | 同上 | 「ルールを作って」と頼まれた時に、新しい file を作らず案で止まる。新規の file は消せば戻る | medium | rewrite（作って報告する。案だけを求められたら止める） | 直した（利用者の承認の後。commit d41e762） |
| JA-08 | `business-idea/SKILL.md:71`、`blog-seo-growth-planner/references/output-template.md:35`、`business-proposal/references/plan-template.md:59`、`agent-harness-bootstrap/SKILL.md:195`・`:200`、`agent-harness-bootstrap/step8-step9-output-and-verify.md:43`、`generic-proposal/SKILL.md:98`、`generic-proposal/references/proposal-template.md:38`、`it-proposal/references/proposal-template.md:14`、`workflows/business-planning/generic-proposal.md:35`、`workflows/business-planning/it-proposal.md:97`、`seo-keyword-article-planner/references/competitor-deep-dive-template.md:24`、`workflows/content-creation/review-blog.md:717`・`:720`・`:750`・`:753`・`:880`・`:883` | 「各節を 5 行以内に収め」「各 3 行以内で書く」「（3 行以内）」「500単語以内。」「出力（日本語, 400 字以内）:」など | 1f 数の上限 | 行数で切ると要る点まで落ちうる。何のための短さかを書く方が合う | medium | rewrite（数を目的の言葉に替える） | 直した（利用者の承認の後。commit a8d21e0） |
| F-01 | `AGENTS.md:14` | 「- **作業を終える前に**: 自分が変更した skill の PASS の記録が保存されるまで…」の 1 項目 | 1d Patch accretion | 作業の保存とレビューの条件と例外が 1 項目に重なり、優先の順が読み取りにくい。ただし中身は禁止と gate | low | flag。箇条に分けて短くするかは issue/anthropic-07（常に読み込む指示を見直す）で決める | — |
| F-02 | `craft-beer-news-research/SKILL.md:45`・`:50`、`general-news-research/SKILL.md:55`、`it-tech-news-research/SKILL.md:67`・`:73` | 「70字以内の要約」「見出しは 50 字以内」 | 1f に似るが表のセルの形 | 表のセルの形の指定で、`research-deliverable-review/references/criteria.md:71` が採点に使う | low | flag（残してよい） | — |
| F-03 | `slide-composition-planner/SKILL.md:37`、`slides-pro/SKILL.md:42`、`harness-placement-review/SKILL.md:52`、`workflows/software-development/three-agent/leader.md:43` | 「**ユーザーの承認を得てから**、生成 skill へ渡す」など | Group 2 承認の決まり | 構成の確定・設定の書き込み・計画の変更という、名指しされた動作の gate。人が意図して置いた物に見える | low | flag（毎回止まるのが重ければ、範囲を狭める） | — |
| F-06 | `workflow-coverage-and-structure/SKILL.md:53`・`:76`・`:78`・`:79`・`:80` | 「README の作成・追記は、利用者の確認を得てから行う。」 | Group 2 承認の決まり | 戻せる 1 行の追記の前でも止まり、理由が書かれていない。同じ file の 69 行の使用例は、確認なしで表に行を足す。禁止の文なので、直すと制限が緩む | medium | flag。狭めるなら「README.md を新しく作る時だけ確認を得る。表への 1 行の追記は行い、足した行を報告に書く」 | — |
| F-04 | `business-idea/SKILL.md:125`、`server-init/SKILL.md:112`・`:114`、`server-automation/SKILL.md:172`、`staged-investigation-workflow/SKILL.md:179-181` | 「skill 無しだと即座にアイデアを列挙しがち」など | 1a の傾向の決めつけに似る | 評価シナリオの比較の観点で、振る舞いの指示ではない。どのモデルで見た傾向かが書かれておらず、新しいモデルでは差が消えている可能性がある | low | flag（次に skill を直す時に比べ直す） | — |
| F-07 | `agent-harness-bootstrap/operational-knowhow.md:235`・`:237` と `selection-flow.md:60`・`step8-step9-output-and-verify.md:46` | 前者は `.gitignore` の `.tmp/` を `.tmp/*` に変えて handoff を追跡させ、後者は `.tmp/` を ignore させる | Group 2 矛盾 | 前者に従うと、移植の検査（`.tmp/` の行の完全一致を見る）が落ちる。既定で非採用の handoff の要素を選んだ時だけ起きる。どちらを既定にするかと検査の契約を一緒に決める必要がある。skill の採点者が見つけた | medium | flag | — |
| F-08 | `agent-harness-bootstrap/operational-knowhow.md:233` と `hooks-reference.md:139` | 前者は issue に紐付かない `[YYYY-MM-DD]-[識別単語].md` を認め、後者の hook は `issue-[ID]` を含む形だけを通す | Group 2 矛盾 | 正しい名前の handoff の書き込みが止まる。hook の判定を変えるので、試験と一緒に直す。同上 | medium | flag | — |
| F-09 | `.claude/model-selection.json:47`・`:95`・`:115`・`:136`・`:151` | 「Most workloads start with Claude Opus 5.5」「medium（Opus 5.5 の既定）」「medium（Claude Code の Sonnet 5.5 既定）」 | Group 2 Volatile specifics | 2026-11-10 の公式ページの写しで、今の Opus・Sonnet は 5.6。割り当ては別名（opus・sonnet）なので動作は変わらないが、既定の effort と advisor の組み合わせの根拠が 1 世代古い。公式ページを取り直して書き直す必要がある。T1・T2 も同じ写しを持つ | medium | flag | — |
| F-05 | `workflows/software-development/rules/coding-principles.md:263-272`・`:495-506` | 「必ずURLが固定の本番環境にデプロイするようにする」「**APIエンドポイント**: http://127.0.0.1:8080」 | Group 2 | `review-implementation/SKILL.md:46` が規約として渡す file に、特定の構成の前提が混じる。何が汎用で何が雛形かは持ち主が決める | low | flag | — |

## 指摘にしなかった物

- 「必ず」「禁止」など 220 か所: 当たりの多くは理由か KH の番号を伴う運用の決まり（keep list 1・3・5）。220 か所を 1 つずつは判定していない。語の数だけを理由に緩めない。
- 残した数の指定（「N 字・語・行・項目 以内／まで」の検索に当たった物と、審査で挙がった物を分けた。別の言い方の上限は拾えていない可能性がある）: スライドの項目数・表の行数・段落の字数（`slides-pro`・`review-slides`・`workflows/content-creation/slides-pro.md`。画面に収める形の制約）、サムネイルの語数、表の列とセル、質問の数（1 回に 1〜3 問）、候補の数、用語解説と引用の長さ（検査や著作権の制約）、選択肢の道具の上限、読点と文の長さの目安（文章の採点の基準）、PR の行数の目安。「1〜3 行で書く」のように欄の形を示す幅の指定（`business-proposal/references/plan-template.md:29`、`seo-keyword-article-planner/references/competitor-deep-dive-template.md:14`、`ai-automation/SKILL.md:24`、`review-ai-automation/references/output-format.md:13`、`workflows/business-planning/ideas/review-ai-automation.md:206`）は、上限ではなく短い欄の形なので残した。JA-08 と一緒に外したい時は言えば足す。
- 残した承認の決まり: 本番のサーバー・公開記事・外部への送信・データや課金を伴う操作・file の削除と上書き・ソフトの導入・審査の台帳の変更の前の承認、給与データの紐付けの確認、調査の始めに 1 回だけの承認。どれも戻しにくい動作を名指ししている。
- 残した承認の決まりのうち `ui-design-guidelines/SKILL.md:372` は、決まったブランド色を変える前の承認で、変える物を名指ししている。
- レビュー系 skill の「必ず Agent ツールで別エージェントを起動する」: 人が置いた審査の gate。
- 参照切れの候補 63 件: 移植先に作る file、使用例の架空の path、正規表現の誤検知、更新履歴の中の過去の記述。実害のある物は無かった。
- 指示の中で名指す script のオプションは、全部が script の中にあった。

## 矛盾の確認（KH-0023 の自己確認）

- `CLAUDE.md`・`AGENTS.md`・`.claude/knowhow.json`（34 件の statement）・`.claude/session-boundary.json`・`.claude/request-intake.json` を読み合わせた。直した JA-01・JA-10・JA-11 のほかに、食い違いは見つからなかった。JA-06 と CLAUDE.md の向きの違いは提案に載せた。
- `.claude/settings.json` の hook の登録は、名前の出る script の path が全部実在した（登録の部分だけを取り出して照合）。`core.hooksPath` は未設定で、AGENTS.md の KH-0019 のとおり。
- 規則の JSON の検査（`knowhow_check.py`・`check_skill_review_consistency.py`・`check_compliance_status.py`・`best_practices_catalog.py check`・`anthropic_catalog.py --check`・`file_issue.py check`・`doc_hygiene.py check --all`・`provenance-check.sh` とその試験・`source-phrases.test.sh`）は、直した後に全部 exit 0（`provenance-check.test.sh` は 148 件すべて合格）。直す前の `anthropic_catalog.py` は私の引数の誤りで動いておらず、直す前との比較は無い。

## 差分案

監査の時の差分案 `JA-05.diff`〜`JA-08.diff` をこの報告と同じ場所に置いた（番号は指摘と同じ）。監査した版に当たることは、監査の後に別に確かめた。適用済みの物の差分は commit 7e3c899。JA-01・02・03・04・09・10・11 は KH-0023（他のリポジトリに触れる前に自分を確かめて直す）により適用済み。JA-05〜08 は、同じ日に利用者が全部直すと答えたので当てた（commit は表の状態の列）。JA-05 は、JA-01 を直した後の CLAUDE.md に合わせて作り直した。
