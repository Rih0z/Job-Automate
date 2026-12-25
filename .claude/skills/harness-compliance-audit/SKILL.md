---
name: harness-compliance-audit
description: "CLAUDE.md・rules・skills・commands・agents・hooks 設定を新規作成または編集した直後のとき、その変更分が Anthropic 公式ベストプラクティスに従っているかを、機械検査 script と、対象を全部渡した独立エージェントのファイルごとの判定の 2 段で監査し PASS/FAIL を出す。全 skill の一括監査（skills-audit）と単一 skill の 5 軸採点（/review-skill）には使わない。"
when_to_use: >
  skill を新しく作った直後、CLAUDE.md・rules・commands・agents・hooks 設定を編集した直後、
  「ベストプラクティスに沿っているか確認して」「公式準拠監査」「harness-compliance-audit」と言われたとき、
  公式レビューを促す PostToolUse hook を入れた環境で、その hook が促したとき。
argument-hint: "[git ref（省略時は未 commit 変更 + 直近 1 commit）| ファイルパス...]"
allowed-tools: Read, Write, Glob, Grep, Bash, Agent
metadata:
  provenance: official-derived
  version: "1.2.2"
  history: "1.2.2 決まりどうしの矛盾などの原則が、rules・skill・agent・command と、skill の下に置いた hook の script に渡っていなかったのを、対応表に足した（CR-210）。1.2.1 判定が返らなかった時は、1 回頼み直し、それも返らなければ総合を「保留」にする（blocker があれば総合 FAIL。CR-214）。1.2.0 変更した file の種類から渡す原則を対応表（reference/principle-scope.json）で引く形にし、どの区分でも届かなかった原則を区分か適用外（理由つき）に分けた（CR-144）。日本語の名前の file、下位の CLAUDE.md と ~/ の @import、節つきのリンクの検査の誤りと、観点の target の読み方を直した。1.1.6 harness_check.sh の鮮度の判定の注記を、review-skill の script も同じ判定を使う形に合わせた（動作は変わらない）。1.1.5 公式ソースの鮮度を共通の命令（anthropic_catalog.py --freshness）で見る形にした（issue/anthropic-05.md）。BP01 は集約 JSON だけを見て、BP02 は先の日付と出典ごとの取得日も見る。1.1.4 対象を 1 人のレビュアーにまとめて渡し、判定を JSON の配列で返させる形にし、scripts の役割を書いた（CR-202）。1.1.3 H02 が引用符つきの変数と args の hook を見落としていたのを直した。1.1.2 日付と文字数の数え方を OS とロケールに依らない形にし、検査の限界を追記。1.1.0 使用例・エラー処理・前提を追加し、description の重複を削減"
---

# harness-compliance-audit — 変更分の公式ベストプラクティス監査

**前提**: 本 skill は次の repo 固有の配置を前提にする。判定の SoT `.claude/skills/_shared/`、reviewer 定義 `.claude/agents/readonly-reviewer.md`（無ければ手順 2 の代替）、報告の保存先 `.tmp/`（無ければ応答本文のみ）。他 repo へ移す場合はこの 3 点を差し替える。手順の命令は、監査の対象のリポジトリの中の script を実行する。信頼しない他のリポジトリでは、どの命令も動かさず、理由を書いて総合を「保留」とする。実行には bash・git・python（`python3` / `python` / `py`。無い時は JSON 系の検査を WARN にして飛ばす）・`date` が要る。
**何をするか**: 変更したプロジェクト指示（CLAUDE.md・AGENTS.md）、`.claude/`、`.codex/`、公式照合の観点JSON、および該当観点が指定する対象を監査する。全体の一括監査は `skills-audit` を使う。古いモデル向けの書き方と file どうしの食い違いは、`_shared/compliance-roadmap.md` の「指示の文面の点検（prompt-audit）」で見る。
**公式根拠**: `.claude/skills/_shared/anthropic-principles/` に原則を項目別に保持する。機械検査は生成済み集約 JSON を読み、取得日と再取得条件も同じファイルで確認する。旧形式のみ配布された環境は手順 2 の互換経路を使う。
**実行主体**: 手順 2 の判定は、変更を行ったセッションから分離した別エージェントが行う（自己レビュー禁止）。呼び出し元は対象と観点のパスを渡し、会話履歴・変更意図を渡さない。

Job-Automate の監査では [公式照合の観点JSON](../../../issue/criteria/anthropic-best-practices-audit.json) を手順 1 の前に必ず読む。`checks[].target` が変更した file に一致する観点と、依頼内容に該当する観点を選ぶ。`*` を含む target は、変更した file のうち一致する物だけに当てる（一致しない file へは広げない）。行動評価が対象の場合は `paired-evaluation` を必ず選ぶ。観点JSON自身の変更では全観点を選び、一致する変更 file が無い観点は、観点の文を参照先の原則と照らして、根拠位置を観点JSONの行にする。依頼内容で選んだ `*` を含む観点に一致する変更 file が無い時は、依頼で名指しされた file に当てる。名指しも無ければその観点を INCOMPLETE にし、対象の file を足すよう依頼元に返す。該当観点があれば `python .claude/skills/review-skill/scripts/check_skill_review_consistency.py` で参照を確認し、手順 2 の依頼に観点JSONの絶対パスと観点IDを添え、各 ID の判定と根拠位置を要求する。読込不能、原則参照切れ、該当観点の未判定があれば総合 PASS にしない。

## 手順

### 1. 機械検査（決定的・このセッションで実行）

```bash
bash .claude/skills/harness-compliance-audit/scripts/harness_check.sh $ARGUMENTS
```

- 引数なしでは未 commit 変更と直近 1 commit の変更ファイルを対象にする。git ref（例 `HEAD~3`）を渡すとその ref 以降、リポジトリ相対パスを渡すとそのファイルのみ。無効な指定は終了コード 2 で停止し、入力を訂正する。
- `scripts/test_*` は、`harness_check.sh` と `principle_scope.py` の試験。監査の手順では実行しない。
- 出力は 1 行 1 検査（`CHECK <id> <PASS|WARN|FAIL> <file> <detail>`）。check id と対応する公式原則の対応表は [reference/checks.md](reference/checks.md)。
- FAIL が 1 件でもあれば終了コード 1。FAIL は手順 2 に進む前に呼び出し元へ修正を依頼するか、修正しない理由を報告に書く（本 skill 自身は対象を編集しない）。
- 対象 0 件のときは「対象のハーネスファイル変更なし」とだけ出て、BP01・BP02 も出ない。その時は `git log -1 --format='%h %ci'` と `git status --short` を報告に併記する（別 session の commit で差分が先に取り込まれたケースと「本当に変更なし」を見分けるため）。
- `BP02` が WARN なら `python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-best-practices.json --freshness` を動かし、出力の `next_text` に従う。カタログの更新と集約 JSON の再生成は呼び出し元が行う。命令が 0 以外で終わったら判定を確定しない。確定しない間は、総合を「保留」と報告し、命令の出力を添える（合格にも不合格にも数えない）。FAIL と重なった時の決め方は手順 3 に従う。
- 機械検査の限界: 名前に引用符・改行・タブ・`\` を含む file は、引数なしと git ref の指定では拾えない（パスで渡す）。SKILL.md は UTF-8 で、frontmatter が `---` で閉じている前提で読む。外れた file は S05・S08 が誤って PASS になりうる。S05 の数は、複数行の引用符つきの値や字下げの深い block でずれる（正確な数は `skills-audit` の `skill_roster_check.py`）。S08 は決まった語の一致だけで、`デプロイ` や `deployment` など別の書き方の副作用は見つけない。H02 は、1 つの hook につき最初に出るこのリポジトリの `.claude/` のパスだけを見る（`~` や `$HOME` の下、変数に入れたパス、空白を含むパスは見ない）。
- SoT が無い場合は `CHECK BP01 FAIL` が出る。手順 2 に進まず、SoT の作成または取得（`refetch_when` 手順）を呼び出し元へ依頼して、監査 FAIL として終える。

### 2. 独立エージェント判定（対象を全部渡し、判定はファイルごとに受け取る）

監査の対象は、変更した file と、依頼内容で選んだ観点の `*` を含まない `target`。読み取り専用の別エージェント 1 人に対象を全部渡し、判定の JSON はファイルごとに 1 つ返させる（一部のファイルの指摘が薄いと思ったら、file が重ならないように分けて起動してよい）。Claude Code では `readonly-reviewer`、Codex では実装の会話履歴を引き継がない独立セッションを使う。専用定義が無い場合は依頼の先頭で書き込み禁止を明示する。

項目別カタログがある場合は、リポジトリルートで次を動かし、対象ごとの区分と、区分ごとの原則ファイルの絶対パスを得る。渡すのは手順 1 の出力に出た対象と、上の観点の `target`（消した file は渡さない）。

```bash
python .claude/skills/harness-compliance-audit/scripts/principle_scope.py <対象のリポジトリ相対パス>...
```

- 出力の `files` が対象ごとの区分、`principles` が区分ごとの原則ファイル。対応表の正本は [reference/principle-scope.json](reference/principle-scope.json)。hook が呼ぶ script か、出力がそのまま hook の答え（deny・`systemMessage`・context に入る標準出力など）になる script を skill の下に足したら、対応表の `hook-scripts` にも足す。
- 該当観点の `principles[]` は、`python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --resolve` に原則ごとの `--id` を付けて解決し、足して渡す。
- 区分が `null` の対象は、観点の ID の原則だけを渡す。それも無い対象は独立レビュアーに対象の種別と範囲を判定させ、根拠を特定できなければ対象外または判定不能の理由を記録する。
- どちらの命令も、0 以外で終わったら解決の失敗とし、総合 PASS にしない。旧形式だけの環境（項目別カタログが無い）では集約ファイルの絶対パスを渡して互換経路を記録する。
- どの区分でも渡さない原則と、その理由・見る時は、対応表の `not_covered` にある。理由が「このリポジトリに無い」の物は、MCP・plugin・自作の tool を持つリポジトリでは当たらないので、その原則を ID で渡し、対応表を直すよう報告に書く。
- 原則のカタログか対応表が変わっていたら `principle_scope.py --check` を動かす。1 で終わったら、出た行を対応表の直しとして報告し、総合 PASS にしない。

渡す情報は次のとおり。

```
対象ファイルの絶対パス（全部）:
対象ごとの区分と、区分ごとの公式原則ファイルの絶対パス一覧（互換経路のみ集約ファイル）:
観点の絶対パス: 本 skill の reference/checks.md（「エージェント判定の観点」節）
該当する場合: 公式照合の観点JSONの絶対パスと適用観点ID
出力形式: review-result/v1（下記）を対象ごとに 1 つ、JSON の配列で返す
指示: 対象と渡された原則ファイルを Read する。current_statement（無ければ statement）、applies_to、normativity、section_url を照合する。区分の原則のうち、対象の形に当たらない物（例: 参照用の文書に対する CLAUDE.md の行数の原則）は指摘にしない。互換経路では集約ファイルから対象種別の原則を読み、sources にある出典を使う。指摘には principle id、公式出典 URL、対象の file:line を付ける。correctness と明示要件に関わる gap のみ blocker/major とし、それ以外は minor/info（optional）にする。根拠は対象と指定資料から取る。編集はしない。
```

reviewer の出力（JSON の配列のみ。対象ごとに 1 つ）:

```json
[{
  "schema": "review-result/v1",
  "target": "<path>",
  "criteria_file": "<SoT path>",
  "score": 0,
  "total": 100,
  "verdict": "PASS | FAIL",
  "must_pass_failures": ["<principle id>"],
  "findings": [{"criterion_id": "<principle id>", "severity": "blocker|major|minor|info", "source_url": "<公式出典 URL>", "location": "<file:line>", "comment": ""}],
  "missing_perspectives": [],
  "audit_checks": [{"id": "<観点 ID>", "verdict": "PASS | FAIL | INCOMPLETE", "location": "<file:line>", "reason": "<保留理由（INCOMPLETE のとき必須）>"}]
}]
```

- `verdict` は blocker が 0 件で PASS。`must_pass_failures` には blocker の finding の principle id を並べる（verdict の判定は blocker の件数で行う）。score は 100 から blocker 20・major 10・minor 3 を減じ、下限を 0 とした値（info は減点しない）。
- 応答の全体が JSON の配列でない場合は全 file を、要素が無いか `review-result/v1` の必須キーを欠く場合はその file を「判定不能」として表に載せ、判定不能の file だけを新しいレビュアーに 1 回頼み直す。再度不正なら判定不能のまま報告する。読めない答えの中に blocker があれば、その file は FAIL にする。
- `Agent` の起動自体に失敗した場合は、渡した file の全部を「判定不能（起動失敗）」とし、1 回頼み直す。それも失敗なら機械検査の結果だけを報告する。自分で代わりに判定しない。
- 種別ごとの必須観点（reviewer が最低限見る項目）は [reference/checks.md](reference/checks.md) の「エージェント判定の観点」。

### 3. 統合（このセッションで実行）

- 手順 1 の FAIL/WARN と手順 2 の JSON をそのまま並べる。判定をやり直さない・上書きしない（blocker の無い矛盾は「判定不能」と書く）。
- [checks.json](reference/checks.json) の項目が対象の種類に当てはまらない時は、独立レビュアーが適用外の理由か、除外の受け持ち先を、`findings` に `criterion_id` = 検査の id、`severity` = `info`、`comment` = 理由か受け持ち先で書いて返す（このセッションは記録しない）。適用外は PASS の代わりにならず、下の総合 PASS の条件は変えない（矛盾の型と例外の作り方は `.claude/skills/_shared/review-conflict-policy.json`。このファイルが無い環境では、この項だけで扱う）。
- 機械検査の FAIL が 0 件、全対象の独立判定が PASS、かつ選択した観点 ID と、それを当てた対象の組ごとに、その対象の `audit_checks` に根拠位置付きの PASS がちょうど 1 件ある場合だけ、総合 PASS とする。機械検査・独立判定・観点のどれかに FAIL があるか（blocker の無い独立判定の FAIL は、上の矛盾として判定不能に数える）、blocker が 1 件でもあれば（verdict が PASS の答えの中でも）総合 FAIL とする。それが無く、次のどれかがあれば総合「保留」とする: 判定不能、観点の INCOMPLETE か答えの漏れ、手順 2 の原則の解決の失敗か `principle_scope.py --check` の 1、鮮度で判定を確定しない時（手順 1 の `BP02` の項）、前提の項で命令を動かさない時。どちらでもなければ総合 FAIL とする。FAIL は、呼び出し元が修正後に手順 1 から再実行する。保留は合格でも不合格でもなく、先へ進まない。補い方は共通の規則（`.claude/skills/_shared/review-conflict-policy.json` の review_outcomes の「未完了」。このファイルが無い環境では、原因を除いて欠けた判定だけを頼み直す）に従う。本 skill は監査結果を返す。不合格の後の進め方は、共通の規則（`.claude/skills/_shared/review-conflict-policy.json` の loop_policy）に従う（このファイルが無い環境では、不合格なら修正して再レビューする。回数で止めない）。
- 報告は応答本文で返す。利用者が保存を指定し `.tmp/` がある場合は `.tmp/harness-audit/<YYYY-MM-DD>-<short-sha>.md` に保存する。Write は、この報告ファイルの保存にだけ使う。審査の回ごとの記録と課題の起票は、この skill の外で、監査を頼んだ側が行う。

## 使用例とエッジケース

- 例: ユーザーが「skill を 1 本書いたので公式準拠を確認して」と言う。→ 手順 1 が未 commit の変更 1 件を列挙し、機械検査は FAIL 0・WARN 1。→ 手順 2 で別エージェントが blocker 0・major 1 を返す。→ 総合は PASS とし、major の principle id と file:line を表に載せて報告する。
- 例外: 変更ファイルと該当観点の対象がともに 0 件のときは、手順 1 の記述どおり `git log` と `git status` を併記する。
- 例外: 機械検査が FAIL のまま reviewer が blocker 0 を返した場合は、判定を上書きせず総合 FAIL とする。

## 出力形式

```
# harness-compliance-audit（対象: <ref または paths> / SoT fetched: YYYY-MM-DD）
## 機械検査: PASS|FAIL — FAIL n / WARN m
| id | 結果 | file | detail |
## エージェント判定
| file | score | verdict | blocker | major | finding（blocker と major は全件、minor は件数だけ・principle id + file:line） |
## 適用した公式照合観点
| 観点 ID | 対象 | 判定 | 根拠位置 | 保留理由 |
## 総合: PASS|FAIL|保留（修正が必要な項目の一覧。保留は、判定不能の file・未判定の観点・鮮度の命令の出力など、確定しない理由）
```

## やらないこと

- 対象ファイルの編集（監査のみ）。
- 公式に無い著者の運用嗜好を「非準拠」として減点すること（由来台帳 `provenance` が author-preference と分類する要素は、公式原則との矛盾がない限り指摘しない）。
- 全 skill の一括監査・単一 skill の 5 軸採点（それぞれ `skills-audit`・`/review-skill`）。
