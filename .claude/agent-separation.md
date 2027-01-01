# エージェント分離の参照資料

AGENTS.md から移した参照資料（CR-160）。常に守る決まり（公式準拠レビューの共通ルール・skill の review-skill）は [AGENTS.md](../AGENTS.md) にある。

> 実装とレビューを**別エージェント（別セッション）**で実行し、客観的な品質保証を行うための設計。

---

## なぜエージェントを分離するか

同一セッションでの実装とレビューには以下の問題がある：

1. **コンテキスト汚染**: 実装時の思考過程・設計判断を知っているため、「なぜそうしたか」を好意的に解釈してしまう
2. **確証バイアス**: 自分が書いた（または書く過程を見た）コードの問題を見つけにくい
3. **甘い採点**: 実装の苦労を知っているため、無意識にスコアを上げてしまう

**解決策**: レビューエージェントには **コードと差分のみ** を渡し、実装の意図・設計判断・会話履歴は渡さない。

---

## レビューの選び方（公式と自前）

### 審査の重さ <!-- KH-0036 -->
上から当て、迷ったら重い方にする。混ざる commit は、いちばん重い行で扱う（分けて commit してよい）。記録だけの file は、混ざっても審査の対象に入れない。

| 重さ | 当たる変更 | 審査 |
|---|---|---|
| 重い | 下の①〜④ | review-gate で工程ごと。決まりの文・観点・①の設定と止める条件は、計画を harness-plan で。コードは design・test・implementation も。変えた物の種類ごとの審査も行う（`/code-review` は重ねない） |
| ふつう | 重いでも軽いでもない物 | コードは試験を先に書いて Red を残す。審査は、変えた物の種類ごとに 1 回 |
| 軽い | 下の「軽いの条件」に合う説明文の直しか記録だけ | 全体の採点はしない。機械の検査（`doc_hygiene.py check --all` と commit の hook）。説明文の直しは、別エージェントが差分も見る |

**重い**: 次の物を新しく作る・変える・消す時。処理だけでなく、その許す範囲・止める条件・承認を決める文も含む。
- ① ツールの実行・commit・push・終了を止める hook。呼ばれる script の判定、`.claude/settings.json` の hooks・permissions、hook が読む設定（`.claude/` の `doc-audience.json`・`doc-coverage.json`・`issue-tracker.json`・`request-intake.json`・`knowhow.json`・`local-targets.json`・`commit-identity.local.json` と、`baseline-unreviewed.json`）、`.claude/review-history/` の記録を作る・確かめる script を含む
- ② 公開・送信・削除・戻せない上書きをする処理
- ③ 秘密情報・個人情報を扱う処理
- ④ 審査の合否と、どの審査を使うかを決める文と観点。観点の JSON（`criteria/`・`issue/criteria/`・`checks.json`・`review-conflict-policy.json`・`slide-best-practices.json`）、REVIEW.md、審査の skill・prompt（成果物の合否を出すのが役目の物。作る側の skill の中の確かめの手順は入らない）と single-session-tdd の、合否・採点・対象・通すゲートの文、`readonly-reviewer.md` の道具と書き込みの禁止、AGENTS.md の審査の 2 節、CLAUDE.md の工程の段落、この節

例外は 1 つだけ: 動きが変わらないか、守り（止める条件・承認・伏せる処理・観点の求め）を足すだけの時は、ふつう。①は、動きが変わらない時だけ（止める条件を足すと、正しい作業を止めうるため）。動きとは、script が決める物は script の動作、文だけで決まる物は文の求めを指す。処理は、そこを見る試験が直す前からあり、書き換えずに通ることで示す。文・観点・設定は、消した求めや広げた範囲が無いことを差分で示す。示せない時は重い。

当たらない物: 作り直せる生成物の上書き、直した後も、自分が作った一時ファイルだけを消す処理、`claude -p` や subagent の起動、hook が読む設定に、検査の対象を足すこと（`doc-coverage.json` の行と `verified`、`knowhow.json` の KH、`local-targets.json` の対象、`commit-identity.local.json` のドメイン。除外・免除を足すのは重い）、`compliance-status.json` の principles の status。

**種類ごとの審査**（当たる行を、それぞれ 1 回）

| 変えた物 | 審査と時機 |
|---|---|
| skill のディレクトリの中 | review-skill。commit の前に、skill ごと。script を変えた時は、下の行の `/code-review` で直した後に採点する。重い変更は harness-compliance-audit も当てる |
| コード・script（skill と `_shared/scripts/` の中も。重い変更には当てない） | `/code-review`。commit の前に、作業ツリーの差分へ（commit した後に見る時は `origin/main...HEAD`、push した後は `<課題の最初の commit>^..HEAD`） |
| 決まりの文と設定（CLAUDE.md・AGENTS.md・REVIEW.md・`issue/criteria/`・`.claude/` の md と JSON・`_shared/` の scripts 以外・`workflows/*/rules/`〈下の「そのほかの文書」の行も当てる〉）と、hook の登録・止める条件 | harness-compliance-audit の該当手順。commit の前 |
| `compliance-status.json`・`knowhow.json` だけの変更（上の行は当てない） | `readonly-reviewer` が、課題に残した原文の要望と照らす。commit の前 |
| そのほかの文書（docs/pages・workflows・README など） | `readonly-reviewer` が、事実・リンク・意味の誤りを見る。commit の前 |

- 同じ物を見る審査は、1 人の審査役に一度に頼む。依頼文は観点ごとに組み、観点ごとに JSON と合否を返させる。当たるのは次の 2 組だけ: 同じ計画書の harness-plan と design、1 つの commit の harness-compliance-audit の対象（JSON は file ごと）。1 つでも FAIL なら次へ進まず、直した後は両方の観点（監査は変えた file の全部）を見直させる。指摘が薄いと思ったら分けて頼んでよく、その時も 1 つでも FAIL なら FAIL。
- 利用者の答えを反映する直しを見本で確かめる時、見本の採点は、答えを知らない採点役にするため、Agent ツールの subagent でなく別の `claude -p` に頼む。fork でない subagent は会話の履歴を見ないが、CLAUDE.md・git の状態・親の書く依頼文を受け取る（https://code.claude.com/docs/en/sub-agents#what-loads-at-startup 、2027-01-02 に確認）。公式の説明に無い、起点の session の背景の写しが付くこともあった（同じ日に見た）。打ち方と、起動できない時の扱いは [review-snapshot-reader.md](skills/_shared/review-snapshot-reader.md) に従う（manifest は作らない）。git の外の新しい一時フォルダに見本と採点の決まりの写しだけを置いて、そこから起動し、`--safe-mode` を省かない（`-p` だけでは CLAUDE.md や hook を読む。https://code.claude.com/docs/en/headless#start-faster-with-bare-mode ）。依頼文と file 名に、期待する結果と、利用者の答えで直したことを書かない。
- 1 つの課題の skill の変更は 1 つの commit にまとめ、採点を 1 回にする。それまで作業ツリーに置き、Stop の hook が止めたら「CR-xx の途中。残り: …」と書いて続ける。session を終える時は、そこまでを採点して commit する。
- 審査役の答えが欠けた時（起動の失敗・時間切れ・空・形の不正・答えの漏れ）は、合格にも不合格にもしない。分け方と補い方は `.claude/skills/_shared/review-conflict-policy.json` の review_outcomes に従う（重大な指摘が 1 件でもあれば、欠けがあっても不合格）。
- 「1 回」は始める回数で、FAIL の後は PASS まで直す。PASS に残った指摘は review-gate の「PASS後のfindings対応」に従い、skill の分は直さず課題へ書く。

**監査の記録**（上の表で harness-compliance-audit に渡す物のうち、下の命令の範囲の file）

監査を頼んだ側が、`.claude/review-history/compliance/<日付>-<課題>.json` に残し、対象の変更と同じ commit に入れる（後から見つけた分は、記録だけを commit する）。記録の file そのものは、監査に渡さない。

- `reviews`: 監査 1 回に 1 件。欄は次の 8 つ。
  - `overall`: PASS・FAIL・保留
  - `targets` と `basis`: 対象と、渡した原則・観点・検査の項目の file。どちらも `{"<パス>": "<blob>"}`。`<blob>` は、審査役に渡した file の `git hash-object <パス>` の値
  - `previous`: 差分を取った前の blob。形は `targets` と同じで、無ければ `{}`
  - `principles`: 渡した公式の原則の ID
  - `commands`: `{"cmd", "exit_code", "output"}` の並び。`output` は結果の要点か、結果の file のパス
  - `environment`: OS・Python の版・審査役のモデル。端末の名前は書かない
  - `results`: 審査役の JSON（出典の URL と根拠の位置を含む）。値の全体が次の印と同じ形なら、前に「引用: 」を足して写す
- `audited`: `overall` が PASS の回の `targets` を、1 file 1 行の印 `"監査PASS <blob> <パス>"` で書く。消した file は、残りの file がそれを指していないことを検索で確かめて `commands` に書き、`<blob>` の所に `削除` と書く（監査に渡す file が無い時も書く。監査の合格でなく、確かめ済みの印）。JSON は、日本語を `\u` に替えずに保存する。
- 前に PASS した版があれば、`git show <blob>` との差分と前の指摘を審査役に渡す。前の PASS を理由に監査を省かない。中身を変えずに監査し直して FAIL だった時は（保留は含めない）、`compliance/` の下から、同じ blob とパスの印を全部消し、課題を起票する。公開の前の載せ直しで対象の blob が変わったら、監査し直す。
- 公開する file なので、絶対パス・利用者名・会社名・ほかのリポジトリの名前は書かない。commit の前に、この記録を、`:/`・`:\`・`/c/`・利用者名と、`.claude/commit-identity.local.json`・`.claude/local-targets.json` にある名前で検索し、URL のほかに当たりが無いことを確かめる。この 2 つの設定は git に入らず、追加の作業ツリーには無いので、主の作業ツリーの物を読む。読めない時は commit せず、主の作業ツリーにも無ければ利用者に聞く。

記録の無い変更は、リポジトリのルートの Git Bash で次を動かして並べる（新しい file は先に `git add` する）。

```bash
git -c core.quotePath=false -c core.safecrlf=false diff --name-only --no-renames c7b3be9dcfb8 -- \
  ':(glob)**/CLAUDE.md' ':(glob)**/AGENTS.md' REVIEW.md .claude/agents .claude/rules \
  ':(glob).claude/*.md' ':(glob).claude/*.json' issue/criteria .claude/skills/_shared 'workflows/*/rules/*' \
  ':!.claude/knowhow.json' ':!.claude/doc-coverage.json' ':!.claude/skills/_shared/scripts' \
  ':!.claude/skills/_shared/anthropic-principles' ':!.claude/skills/_shared/anthropic-best-practices.json' \
  ':!.claude/skills/_shared/best-practices' ':!.claude/skills/_shared/compliance-status.json' |
while read -r f; do
  b=$([ -e "$f" ] && git -c core.safecrlf=false hash-object "$f" || echo 削除)
  grep -rqF "\"監査PASS $b $f\"" .claude/review-history/compliance || echo "記録なし: $f"
done
```

- 並んだ file は、下の「軽いの条件」の説明文の直しだけなら漏れでない。commit 済みの分は `git log <起点>..HEAD --format='%h %s%n%b' -- <パス>` を見て、全部に `light-check:` の印がある時に軽いとする。`<起点>` は、そのパスの印がある一番新しい記録を入れた commit で、印が無ければ命令の中の番号。
- 軽くない物は、監査して記録を残すか、課題を起票する。受け手（起点から課題を任されたエージェント）は、自分の変更でなければ報告に書き、起点が扱う。担当の session が進めている途中の物は任せる（1 時間以上動いていなければ、AGENTS.md の KH-0032 のとおり引き取る）。
- 標準エラーに何か出た時は、何も並ばなくても「確かめていない」とし、原因を直して動かし直す。
- 命令の中の番号は進めず、範囲を狭めない（並ぶ数を減らす手段にしない）。それより前の変更は、この決まりの前の物なので並べない。
- 範囲の外の物: skill の中は、重い変更で監査も当てた時も、`review-skill` の記録が受け持つ。`.claude/hooks/` の script と止める条件の審査はこの記録に入らず、上の「審査の重さ」の①の審査が受け持つ（止めない hook はコードの行）。`knowhow.json` と `compliance-status.json` は表の別の行、カタログ（`anthropic-principles/`・`best-practices/` と集約）は出典の検査、`doc-coverage.json` は commit の前の文書の検査が見る。`doc-coverage.json` に除外・免除を足した監査の記録が無くても、ここには並ばない。

**軽いの条件**
- 説明文の直し: 誤字・言い換え・リンクの直しで、次の全部に合う。対象は skill の外の `.md` と `docs/pages/*.json` の本文（作り直した HTML も）。増減の合計が 5 行以内で、行が増えない。見出し・frontmatter・コード・番号の手順・JSON のキーに触れない。コードの囲みの中は文だけでも、番号の付いた手順の本文は誤字・リンクの直しだけでも、触れたと数える（軽いにしない）。`readonly-reviewer` が差分だけを見て、手順・条件・承認の意味が変わらないと確かめ、commit の文に `light-check: <agent_id> 意味は変わらない` と残す。
- 記録: 次の欄だけ（作り直した HTML も）。`compliance-status.json` の課題の追加と note・status・plan_rank・requests・related、`docs/pages/roadmap.json`、`docs/pages/decisions.json`（KH-0035）、`docs/pages/*.json` の「進み具合」の欄。

### 使う物の表

公式の `/code-review` をふだんの欠陥探しに使い、自前の skill は点数・記録・門・分野の軸が要る時に使う。`/code-review` はリポジトリの直下の `REVIEW.md` を読む。読むのは作業ツリーの版でなく、origin の既定 branch を最後に fetch した時の版なので、`REVIEW.md` を変えたら push するまで効かない（https://code.claude.com/docs/en/code-review-local 、2026-12-23 に確認）。この表と起動文がここだけにある正本で、各 skill と docs/skills-index.html はここを指す。根拠と数字は `.claude/review-history/compliance/2026-12-23-cr196-review-skill-comparison/`（CR-196）。

公式の起動文: `/code-review medium --include-nits --include-pre-existing --max-findings all <対象>`
commit の前の差分に当てる時は `<対象>` を省く。origin の既定 branch より先の commit と、追跡中の file の未 commit の変更を見る（同じ文書、2026-12-24 に確認）。新しい file は先に `git add` し、ほかの担当の変更が混ざらない作業ツリーで行う。

| 場面 | 使う物 |
|---|---|
| 変更に点数と判定が要る、読む物を固定したい | `/review-changes`（利用者が起動） |
| ディレクトリ全体の欠陥の一覧が要る | 公式の起動。対象はそのパス |
| 全体を点数・マネタイズ・ペルソナ・UX まで見る | `/review-implementation`（利用者が起動） |
| 運用 script に点数・性能の軸が要る、git に無い設定や手順書を見る | `/review-ops`（利用者が起動） |
| モデルの版を変えた、指示の file を大きく変えた、四半期の点検 | prompt-audit（`.claude/skills/_shared/compliance-roadmap.md`） |
| 全 skill の仕分け、一覧の費用、リポジトリの harness の全体を公式原則の全件に当てた採点 | `/skills-audit`（利用者が起動） |
| 変えたコードを整理する（不具合の直しには使わない） | `/simplify`。当てた差分を読んでから commit する |
| 作る前に、要るかを決める。指摘で膨らむのを止める | minimal-first-development の節 A・C |

変えた時に必ず受ける審査は、上の「種類ごとの審査」で決める。公式の起動は門ではなく、点数も付かない。文書だけの変更には使わない。`/code-review ultra` は有料で cloud に送るので、利用者が自分で起動する時だけ使う。

## エージェント一覧

| エージェント | 役割 | 起動方法 | コンテキスト分離 |
|-------------|------|----------|----------------|
| **readonly-reviewer**（subagent 定義） | 上記・下記の各レビュアー／論者が共通で使う独立レビュアーの定義（`.claude/agents/readonly-reviewer.md`）。`tools` / `disallowedTools` で Edit・Write・NotebookEdit を持たせず、ファイル編集ツールによる書き込みを依頼文でなくツール制限で止める（Bash は検査のため残すので、Bash 経由の書き込みは定義本文の指示で抑える） | 各 skill が Agent ツールの `subagent_type: readonly-reviewer` で起動（起動のしかたに、別の `claude -p` と書いた行は除く。model は渡さず本体を継ぐ〈`model-selection.operator.json` の `reviewers`〉。ほかの subagent には、判定表で決めたモデルを渡す）（定義が無い環境・新設直後で未読込のセッションは `general-purpose` + 書き込み禁止の明記で代替） | 対象の完全パスと評価基準のみ。保存が必要な結果は応答で返し、保存は呼び出し元が行う |
| **review-changes** | 変更差分のテスト・実装レビュー | `/review-changes`（手動専用。対象を固定し、制限付きの別の `claude -p` セッションに読ませる。Agent ツールの subagent では起動しない） | 実装コンテキストを遮断。固定した差分の写しと評価基準だけを渡す |
| **handoff-cold-read**（読み手と照合役） | 引継ぎ資料を、会話の履歴を持たない読み手が資料だけで再開できるかで確かめる冷読。読み手が 5 問に答え、照合役が資料の行・commit・過剰で判定する | 読み手も照合役も制限付きの別の `claude -p` セッション（Agent ツールの subagent では起動しない）。起動のコマンドの正本は `.claude/skills/handoff-cold-read/criteria/cold-read.json` の `reader_launch`・`judge_launch` | 読み手は repo の外の一時ディレクトリで資料の写しと問いの JSON だけを Read で読む。照合役は資料の repo のルートで起動し、許可は読み取り専用の 2 本の script（`handoff_facts.py`・`handoff_digest.py`）だけで git を直に許さない。依頼文は固定の形（作者の判断を渡さない） |
| **year-end-adjustment-csv の読み手** | 年末調整の CSV の行ごとの氏名と金額、明細の漏れと重なりを、CSV を作った会話とは別の読み手が明細と突き合わせる | 制限付きの別の `claude -p` セッション（道具は Read だけ。Agent ツールの subagent では起動しない）。起動の形と依頼文の正本は `.claude/skills/year-end-adjustment-csv/SKILL.md` の手順 4 | 端末の一時フォルダに置いた利用者の資料・CSV・利用者の答え・作った側の決めた物（列の対応表・式・保留の一覧）を渡す。検査の結果と「合っている」という判断は渡さない。終わったらフォルダを消す |
| **review-gate** | 工程別（仕様・設計・テスト・実装・リリース）の成果物レビュー。PASSするまで次工程に進ませない | `review-gate` skill の手順で Agent ツール（`readonly-reviewer`）を起動 | 対象ファイルのパスと観点JSON（`criteria/*.json`）のみ渡す。実装意図・設計判断は渡さない |
| **mcp-server-review** | MCP サーバー（ソース・README・ツールの定義）が、ベストプラクティスのカタログ（mcp-server-authoring.json。ログ解析の MCP は log-analysis.json も）に沿っているかを項目ごとに PASS・FAIL・N/A で判定する | `mcp-server-review` skill の手順で Agent ツール（`readonly-reviewer`）を起動 | 対象のパス・観点の組の JSON・カタログのパスだけを渡し、作った時の考えと会話の履歴は渡さない |
| **review-chatbot-operation-design** | 顧客対応チャットボットの運用設計書を 10 観点（有人への引き継ぎ・ガードレール・評価など）で採点する | `/review-chatbot-operation-design` → Agent ツール（`readonly-reviewer`）で起動 | 設計書の完全パスと観点 JSON（`criteria/chatbot-operation.json`）のみ渡す。作成時の会話履歴は渡さない |
| **skills-audit の harness の審査役** | 対象の指示・設定・hook・skill などの全体を、公式原則の全件に当てて判定する（原則を 3 行に分け、1 行に 1 体。失敗した時の動かし直しは別に数える） | `harness_audit.py` が起動する制限付きの別の `claude -p` セッション（道具は Read だけ。Agent ツールの subagent では起動しない） | 決めた場所だけの写し（`settings.json` の `env`・`headers` と、`.mcp.json` の `env`・`headers`・`args`・`url` の値は伏せる）・原則・依頼文だけを渡す。会話の経緯と、期待する結論は渡さない |
| **skills-audit の計画の仕分け役と照らし役** | 仕分け役が、監査の未達を元の事実ごとにまとめて直し方と合格の条件を付け、照らし役が、その案を対象の中身と照らす（1 度に 1 体。合わせて多くて 8 回） | `audit_plan.py` が、上の審査役と同じ制限付きの別の `claude -p` セッションで起動する（道具は Read だけ） | 審査役と同じ写し・監査の未達の一覧・依頼文を渡す。照らし役には仕分け役の案を、直しの回の仕分け役には前の案と直す所も渡す。会話の経緯は渡さない |
| **debate-proposal** | 新規提案の採否を、推進側/反対側/OSS前例調査+中立裁定の3エージェントで議論させ、本セッションは統合と裁定のみ行う | `/debate-proposal` → Agent ツールで3本を並列起動 | 中立に書き直した提案ファイルと一次資料の path 一覧・役割のみ渡す。発案経緯・会話履歴・期待する結論は渡さない |

---

## エージェントへの入力設計（何を渡す/渡さないか・汎用原則）

**このリポジトリで新しいレビューエージェントを追加する場合、以下の原則は特定のエージェント固有ではなく全エージェント共通の設計原則として適用する。**

### 原則1: 実装コンテキストの遮断

```
実装セッション（あなた）           レビューエージェント（別プロセス）
┌─────────────────────┐          ┌──────────────────────────┐
│ 実装の思考過程       │    ✗     │                          │
│ 設計判断の理由       │ ───×───→ │  受け取るもの:            │
│ ユーザーとの会話     │          │  - 評価対象（diff/成果物）│
│ 試行錯誤の履歴       │          │  - 評価基準ファイル       │
│                     │    ✓     │  - （必要なら）テスト設定 │
│ 評価対象（diff等）   │ ────────→│    等の事実情報           │
│ 評価基準ファイル     │          │                          │
└─────────────────────┘          └──────────────────────────┘
```

**渡してよいもの（事実情報のみ）:**
- 評価対象そのもの（`git diff` / `git log` の出力、変更ファイル一覧・内容、成果物ファイル等）
- 評価基準ファイル（各 `workflows/<workflow-name>/review-*.md` 等）
- テスト設定・CI設定ファイル（該当する場合）

**渡してはいけないもの（実装コンテキスト）:**
- 実装の意図・目的の説明
- 設計判断の理由
- 「ここは後で直す予定」等の予告（例外: review-gate の implementation の審査で「この回で終えない条件」の行に書く、合格の条件の文だけ）
- ユーザーとの会話履歴
- 実装セッションでの試行錯誤

### 原則2: 並列起動時のアンカリング防止

複数のレビューエージェントを並列起動する場合、原則1（実装コンテキストの遮断）とは別軸で、**他のレビューエージェントの判定結果も互いに渡さない**。あるレビュアーの指摘を先に見せてしまうと、後続のレビュアーの独立判断がその指摘に引きずられる（アンカリング）。各レビュアーは同一の対象・評価基準のみを受け取り、他レビュアーの存在を知らない状態で判定してから、結果を突き合わせる。同じ工程・同じ対象の再レビューで、前の回の判定（findings など）を渡して直ったかを確かめさせるのは、この原則の対象の外（並列の別のレビュアーの判定ではないため。渡し方は review-gate の SKILL.md の手順 2）。

### 原則3: コーディネーターの中継はメタデータを保持する

複数の調査・取得系サブエージェント（web検索・文書分析等）の結果を、コーディネーターが**別の統合（synthesis）エージェント**へ引き渡す構成を設計する場合、各結果の出典（URL・ファイルパス・文書名等）を本文内容と分離した構造化データとして保持したまま渡す。コーディネーターが「要点だけ」を平文で抜き出して渡すと、統合エージェントには出典を引用する材料がそもそも無くなり、根拠のない主張を含む成果物が生成される。取得系サブエージェント自体が正しく出典付きの結果を返していても、この中継部分で構造が失われれば無意味になる。対策は統合エージェント側の指示強化ではなく、コーディネーターが中継時に `{content, source_url, source_path}` のような形でメタデータを本文と紐付けたまま渡すこと。

（本リポジトリの現行スキルは「コーディネーターが事実を1回集めて単一エージェントへ渡す」または「1 エージェントが、受け持つ対象ごとに完結した判定を返し、コーディネーターは結果を並べるだけ」のいずれかが多い。複数の監査の結果をまとめて渡すのは skills-audit の計画の仕分け役と照らし役だけで、場所を（公式の原則の指摘では出典の URL も）本文と別の欄で渡す。新規に調査集約型のワークフローを設計する時も、この原則に従う。）

以下の「review-changes エージェント」は原則1・2を1つのエージェントに適用した具体例。新規エージェントを設計する際は、この具体例をテンプレートとして自分のエージェント用に書き換える。

---

## review-changes エージェント

### 概要
直近の変更に対して、実装の正確性とテストの網羅性を客観的に100点満点で評価する。

### 分離ルール（上記の原則1・2 の review-changes への適用）

- 渡すもの: `review_target_snapshot.py` で固定した差分の写し・差分の外にある既存の試験とテスト設定の写し・コミットメッセージ・`workflows/software-development/review-changes.md`（評価基準）
- 渡さないもの: 上記「渡してはいけないもの」に同じ

### 起動手順

`/review-changes` で起動する。手順の正本は `.claude/skills/review-changes/SKILL.md`（対象を `review_target_snapshot.py` で固定し、制限付きの別の `claude -p` セッションに読ませる）。ここには重ねて書かない。

---

## 新しいエージェントを追加する方法

1. このファイルの「エージェント一覧」テーブルに追記する。同じ指示で繰り返し起動するなら `.claude/agents/<name>.md` に subagent として定義し、`tools` / `disallowedTools` で必要なツールだけに絞る（name に `:` は使えない。足した定義は数秒で反映される。`--add-dir`・`/add-dir` で足したディレクトリの中と、`--disable-slash-commands` で始めた session では再起動が要る）
2. `.claude/skills/[skill-name]/SKILL.md` を作成する（オーケストレーター。YAML frontmatter 必須）
3. 評価基準を `workflows/<ワークフロー名>/review-[対象].md` に作成する
4. 分離ルール（何を渡すか・何を渡さないか）を明記する
5. `docs/pages/skills-index.json` の表に足して render する（CLAUDE.md の「Claude Code プロジェクトスキルとして追加」の手順 3。CLAUDE.md には一覧を重ねて書かない）

### エージェント設計の原則

| 原則 | 説明 |
|------|------|
| **コンテキスト最小化** | エージェントに渡す情報は必要最小限の事実のみ |
| **証拠主義** | 推測でスコアを付けない。コードから確認できる事実のみで評価 |
| **非破壊** | レビューエージェントはコードを編集しない。レビューのみ |
| **再現性（ベストエフォート）** | 同じ入力に対して近い評価が得られること。LLMベースのため完全な再現性は保証されない |
| **採点の厳格性** | 証拠不十分時は各レンジの下限で採点。好意的解釈をしない |
| **ツールスコープの限定** | （数値は [tool-and-description-rules.json](skills/_shared/tool-and-description-rules.json) の TD-09 が正本。4〜5 個は運用者の目安で公式の数値ではない）1エージェントのツール（`.claude/agents/*.md` の `tools` / `disallowedTools`。skill の `allowed-tools` は事前承認であってツールを制限しない）は TD-09 の目安の数・単一ロールに絞る（`readonly-reviewer` は目安を超えるが、読んで判定する役割 1 つに絞っている）。全く異なる専門領域（例: コード分析・セキュリティスキャン・デプロイ検証）を1エージェントに詰め込むと選択精度が落ちる。複数領域を横断する必要がある場合は、1エージェントに多ツールを持たせるのではなく、対象単位（ファイル1件・工程1件等）ごとにロール別のエージェントを分けて起動する（`review-skill` の skill 1 つ=1エージェント起動が具体例。同じ物を見る審査を 1 人に頼む 2 組は「種類ごとの審査」に従う） |

---

## 長時間・並列 subagent 運用のクラッシュ耐性（構造化 state manifest）

一晩がかりの探索など、長時間かつ複数の subagent を並列起動するタスクでは、コーディネーター（起動元セッション）自身が再起動・クラッシュすると、再実行時にどこまで終わっていたかを再現できず全 subagent をゼロからやり直しがちになる。

**避けるべき対策**:
- ツール呼び出しのリトライ回数を増やす（ツール単発の失敗には効くが、プロセス全体の再起動には無力）
- コーディネーターのセッションを `--resume` で復元する（コーディネーター自身の会話は戻るが、各 subagent が既にどこまで進んでいたかは分からない）
- 作業を1つの逐次 subagent に直列化する（並列化のメリットを失う代償が大きい）

**正しい対策**: 各 subagent に、完了を待たず**進捗を構造化データとして既知の場所へ都度書き出させる**。

- 各 subagent は担当領域の発見内容を、節目ごとに `<作業ディレクトリ>/<subagent 名>.json`（manifest）へ永続化する
- コーディネーターは再起動後まず manifest 群を読み、どの subagent が完了済みかを機械的に判定する
- 未完了の subagent だけを、既存 manifest の内容（部分的な発見済み事項）を種として再起動する。完了済みの subagent は再実行しない

Claude Code の `Workflow` ツール自体が持つ `resumeFromRunId`（完了済み `agent()` 呼び出しの結果キャッシュ）はこの発想の一部を担うが、**同一の (prompt, opts) 呼び出し単位でしか再利用できない**。1つの subagent が長時間かけて内部的に探索を進めている途中でクラッシュした場合、その subagent 自身が manifest を書き出していなければ、その呼び出し自体は最初からやり直しになる。両者は併用する。

新規に長時間・並列 subagent を伴うエージェント/ワークフローを設計する際は、各 subagent の prompt に manifest 書き出し先の絶対パスを明記すること。

---

## 他の session の stage 済みの物を外して戻す

index に別の session の stage 済みの物があり、尋ねても返事が無いか、すぐには commit できないと言われた時だけ使う。作業ツリーのファイルには触らない。`<相手のパス>` は `git diff --cached --name-status --no-renames` で見つけた物を並べ、どの手順でも同じに書く。衝突中（status が U）のファイルがある時は使わない。

1. 控えてから外す。前の控えが残っていれば止まるので、使った session に確かめてから進む（上書きすると、戻す物が分からなくなる）。

   ```bash
   mkdir -p .tmp && [ ! -e .tmp/keep.raw ] && git rev-parse HEAD > .tmp/keep.head &&
   git diff --cached --raw --no-renames --no-abbrev -- <相手のパス> > .tmp/keep.raw &&
   git restore --staged -- <相手のパス>
   ```

2. `git diff --cached --name-only` で自分の物だけになったのを確かめ、単独の `git commit -m` を打つ。hook に止められたら、1 はやり直さず、直して打ち直すか、3・4 で先に戻す。
3. 戻す前に、外している間に相手が進めていないかを確かめる。終了コードが 0 でなければ（控えが空か、相手が stage し直したか commit した）、戻さない。`.tmp/keep.raw` を `.tmp/keep-<日時>.raw` に移し、そのパスを相手の session に知らせる。そのまま戻すと、相手の新しい版が古い版に戻る。

   ```bash
   [ -s .tmp/keep.raw ] && git diff --cached --quiet -- <相手のパス> && git diff --quiet "$(cat .tmp/keep.head)" HEAD -- <相手のパス>
   ```

4. 戻して、控えと同じかを確かめる。同じ時だけ「戻した」と出て、控えが消える。

   ```bash
   sed -E 's/^:[0-7]+ ([0-7]+) [0-9a-f]+ ([0-9a-f]+) [A-Z]\t/\1 \2\t/' .tmp/keep.raw | git update-index --index-info
   git diff --cached --raw --no-renames --no-abbrev -- <相手のパス> | cmp - .tmp/keep.raw && rm .tmp/keep.raw .tmp/keep.head && echo 戻した
   ```

## 制約と限界

| 制約 | 説明 | 緩和策 |
|------|------|--------|
| **コンテキスト遮断はベストエフォート** | Agent ツールは別プロセスだが、完全な情報遮断を技術的に保証するものではない | 固定した写しと、道具を絞った別の `claude -p` で読ませる（review-changes の手順） |
| **静的分析のみ** | テストの実行結果（パス/フェイル）は確認できない | CI結果やテスト実行ログがあれば併せて渡す |
| **LLMの非決定性** | 同じ入力でも毎回微妙に異なる評価になりうる | 複数回実行して傾向を確認する。スコアの±5点は誤差範囲と捉える |
| **プロンプト依存** | レビュー品質はプロンプトの指示に依存する | 定期的にレビュー結果を人間が検証し、プロンプトを改善する |
