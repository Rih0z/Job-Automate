---
name: mcp-server-review
description: "MCP サーバー（ソース・README・ツールの定義）が、Claude（Anthropic）の公式資料から集めたベストプラクティスのカタログ（mcp-server-authoring.json）に沿っているかを、別エージェントに項目ごとの PASS・FAIL・N/A で判定させ、記録を JSON で残す。ログを DB に入れて問い合わせる MCP には、ログ解析のカタログの義務を足した観点の組を当てる。Use when the user asks 'MCP サーバーをレビューして', 'この MCP がベストプラクティスに沿っているか確かめて', 'MCP のツールの設計を点検して', 'ログ解析の MCP をレビューして'. 使わない場面: 脆弱性を探すセキュリティの監査、MCP サーバーを .mcp.json に登録するだけ（mcp-server-setup）、MCP を使う E2E 試験（playwright-mcp-e2e-testing）、変更差分の一般のレビュー（review-changes）、skill の採点（review-skill）。"
when_to_use: "MCP サーバーを作った・直した後、登録や公開の前。ほかの repo の MCP を、決まった観点で見たい時。ログを DB に入れて問い合わせる MCP を、見本から作り始める時"
argument-hint: "[MCP サーバーのディレクトリのパス] [general|log-analysis]"
metadata:
  provenance: official-derived
  version: "1.3.0"
  updated: "2027-01-02"
---

# MCP サーバーのレビュー（別エージェントで判定する）

> この skill はレビューを別エージェント（readonly-reviewer）に任せる。今の session は採点しない。MCP サーバーを作った時の考えや会話の履歴はレビュアーに渡さない。

観点の正本:
- [mcp-server-authoring.json](../_shared/best-practices/general/mcp-server-authoring.json): 一般の観点（Anthropic の公式資料から集めた項目。各項目の check が合否の確かめ方）
- [log-analysis.json](../_shared/best-practices/general/log-analysis.json) の `ext.general_catalog`: ログ解析の MCP に足す義務と、一般の項目との対応
- [criteria/profiles.json](criteria/profiles.json): どの項目をどう当てるか（観点の組・N/A の条件・合否・読み方の補足）

観点の中身はカタログにだけあり、この SKILL.md と profiles.json には写さない。依頼から記録と報告までの通しの例は [references/example-run.md](references/example-run.md)。

## 手順

### 1. 情報を集める（この session で行う）

事実だけを集め、作りの良し悪しの意見は書かない。

1. 対象の MCP サーバーのディレクトリの完全パス（`$ARGUMENTS` の 1 つ目。無ければ利用者に聞く）
2. ツールの一覧の出し方（ソースのツール定義の場所か、`tools/list` の出力の写し）と、サーバーの指示（instructions）の場所
3. 転送（stdio・HTTP）と、ログを DB に入れて問い合わせる MCP かどうか
4. 推奨（should）の項目を直さないと決めた理由が、対象の repo のどこに書いてあるか（設計の文書・README・issue など）。理由は会話で受け渡さず、対象の repo に書いてある物だけをレビュアーが読む。書いていなければ「無し」と記録する
5. 上の 3 つのカタログ・JSON の完全パスと、それらが読めること。読めなければ起動せず、配置が壊れていると報告する

### 2. 観点の組（profile）を決める

- ログを DB に入れて問い合わせる MCP なら `log-analysis`、それ以外は `general`。`$ARGUMENTS` の 2 つ目で指定されていればそれを使う
- どの組が当てはまるかは、手順 3 でレビュアーにも判定させる。渡した組と違う答えが返ったら、合否を決めない。利用者が組を指定していた時は、答えと根拠を利用者に示して決めてもらう。指定が無い時は、答えの組で手順 3 を 1 回やり直し、そのレビュアーも渡された組と違う組を答えたら、2 人の答えと根拠を利用者に示して決めてもらう。決まった組の判定が既にあれば、その判定で手順 4 へ進み、無ければその組で手順 3 を行って手順 4 へ進む（利用者が決めた後は、組の答えの違いで止めない）。決めてもらった時は、レビュアーの答えた組と、利用者が決めた組を、記録の全体の `summary` と報告に書く

### 3. 別エージェントに判定させる

Agent ツールで `readonly-reviewer` を起動し、次だけを渡す:

- 対象のディレクトリの完全パスと、手順 1 の 2〜4 の事実
- 手順 2 で決めた profile の名前、profiles.json と、その profile が引くカタログの完全パス（`log-analysis` では log-analysis.json も）
- 指示: 「最初に、profiles.json の全 profile の `applies_when` を対象と照らし、1 行目に『profile | <当てはまる組> | <理由と根拠 file:行>』を書く（両方に当てはまる時は log-analysis）。渡された組と違っても、判定は渡された組で行う。次に、渡された profile の全項目について、カタログの check で判定し（その profile の `overlap`・`extra_items_note`・`normativity_override`・`direction_override`・`reading_notes` に書かれた項目は、書かれたとおりに合わせて当てる）、PASS・FAIL・N/A と根拠（file:行）を返す。N/A は na_policy の allowed の項目と条件だけ。条件つきの check は当たる物が無ければ PASS。求める成果物が無ければ FAIL。should の FAIL に、渡された「直さない理由の置き場」に理由が書いてあれば、その理由が妥当かも判定する。1 行 1 項目で「<項目 ID> | <PASS/FAIL/N/A> | <根拠 file:行 と一言>」の形で返す」

返答の 1 行の例: `mcp-server-authoring.transport.stdio-logs-to-stderr | FAIL | server.py:44 の print が標準出力に書き、stdio の流れを壊す`

### 4. 記録の欠けを確かめる

レビュアーの返した項目 ID（1 行目の profile の行は除く）を、profile の項目の一覧（カタログの practices[] の ID と extra_items）と 1 件ずつ突き合わせる。欠けた ID があれば、その ID だけをレビュアーに戻して判定させる。`log-analysis` の組では、`log-analysis.mcp.server-security` の行に、アクセスの制御・呼び出しの頻度の制限・出力の無害化の 3 つの根拠（無い物は、どこを見て無かったか）がそろっているかも見て、欠けていれば同じように戻す。

### 5. 全体の合否を決めて記録する

- 合否は profiles.json の `pass_rule` のとおり（must の FAIL 0、かつ理由が妥当な should の FAIL だけなら PASS）。must・should の FAIL の件数は、レビュアーの文中の数でなく、記録の criteria[] とカタログの normativity（profile の normativity_override を当てた後）から数え直す
- 記録は [review-record.schema.json](../_shared/review-record.schema.json)（`review-record/v1`）の形で保存する。`skill` は `mcp-server-review`、`criteria[].id` はカタログの項目 ID、`criteria[].result` は PASS・FAIL・N/A のどれか。N/A は na_policy の条件と根拠を、直さない理由が妥当な should の FAIL はその理由を、合否に数えない may の FAIL は指摘の一言を、レビュアーが根拠に『指摘: 』と書いた行（PASS でも）はその指摘を、`summary` に書く（`summary` が空の FAIL を残した合格は、下の検査で止まる）。`blocking_findings` には、数え直した「must の FAIL」と「直さない理由が無いか妥当でない should の FAIL」を「<項目 ID>: <一言>」で全部書く。1 件も無ければ空の配列で `verdict` は PASS、1 件以上なら FAIL。記録の全体の `summary`（`criteria[].summary` とは別の欄）には、使った組とレビュアーが書いた理由、must・should の FAIL の件数を書く
- 書く前に、JSON を一時ファイル（この skill を置いた repo の `.tmp/` の下）に UTF-8（BOM 無し）で置き、`python .claude/skills/_shared/scripts/append_review_record.py --check <一時ファイルのパス>`（この skill を置いた repo のルートで実行。保存はしない）で確かめ、終了コード 0 になってから置き場に書き、一時ファイルを消す
  - 止められた時: 判定と `blocking_findings` の食い違いで止められたら、`criteria[].result` は書き換えずに数え直す。行の欠けか重複で止められたら、行を自分で足したり消したりせず、手順 4 に戻ってレビュアーに判定させる。`INVALID_JSON` と出た時（終了コード 1）は、JSON の書き方か BOM を直す。終了コード 2 は、引数の誤りか、ファイルか schema を読めない時なので、パスと文字コードを直す
  - 検査の限界: 主に見つけるのは、欄の欠けと型の誤り、schema に無い欄、件数との食い違い、決まった語以外の `result`、`summary` が空の FAIL を残した合格、`criteria` が空か同じ `id` が 2 回ある記録。残した FAIL が must か should か、`summary` の文が直さない理由か、理由が妥当かは見ない
  - script か Python 3 が無い環境: 上の決まりと、`verdict` が PASS か FAIL か、schema に無い欄が無いか、`criteria` が 1 件以上で同じ `id` が 2 回無いかを目で確かめ、機械の検査を省いたと報告に書く
- 置き場: 対象の repo に決まった置き場があればそこ、無ければ対象の repo のルートからの相対で `.claude/review-history/mcp-server-review/<日時>.json`。対象の repo に書けない時（読むだけの対象）は、この skill を動かした repo のルートからの相対で `.claude/review-history/mcp-server-review/<対象の名前>/<日時>.json`。保存は JSON を書くだけで、保存用の script は使わない（使うのは上の `--check` だけ）
- FAIL なら、指摘を対象の担当（対象の repo の作業者）に渡し、直った後に手順 3 から回す。この skill の起動だけで対象のコードは直さない。回数で止めない。何度直しても割れる・減らない時は、対象より先に観点の組と N/A の表を疑い、別エージェントで見直す（review-conflict-policy.json の loop_policy）

### 6. 報告する

次の形で報告する。

```text
合否: <PASS か FAIL>（観点の組: <general か log-analysis>。理由: <一言>）
FAIL: must <件数>、should <件数>（うち直さない理由が妥当: <件数>）、may <件数>
直す物: <項目 ID>: <一言>（<file:行>）を 1 行に 1 件。無ければ「無し」
指摘だけ（合否に数えない物）: <項目 ID>: <一言>（<file:行>）を 1 行に 1 件。無ければ「無し」
記録: <記録の完全パス>（--check: <終了コード 0 か、省いた理由>）
```

### 7. 判定が割れた項目の扱い

同じ対象に 2 人のレビュアーの判定が食い違ったら、読み方の補足を profiles.json の `reading_notes` に足す。カタログの check の文そのものが誤っている時だけカタログを直し、`python .claude/skills/_shared/scripts/best_practices_catalog.py check` と別エージェントの審査を回し直す。

## ログを DB に入れる MCP の見本

ログを DB に入れて問い合わせる MCP を新しく作りたいと頼まれた時は、[examples/log-server](examples/log-server/README.md) をディレクトリごと写して始める。1 件が表の 1 行に入る形のログなら、`log_types.py` に読み取り関数を 1 つ書き、`LOG_TYPES` に 1 行足して種類を増やせる。伏せられない秘密・上限・合わないログの形は、その README を先に読む。

- レビューの時は、見本をレビュアーに渡さない（合否はカタログだけで決め、見本と違う事を不合格の理由にしない）
- 写した物も、この skill の `log-analysis` の組でレビューする

## 限界

- セキュリティの監査ではない。security の項目も、カタログの確かめ方に合うかだけを見る。攻撃を試す事や、脆弱性を探し尽くす事はしないので、PASS を安全の証明に使わない
- この記録は一般のベストプラクティスのレビューで、AGENTS.md の公式準拠の採点（principles[]）ではない。`log-analysis` の profile には、MCP 仕様・OWASP など Anthropic の外の出典が入る
- カタログの数値（説明の長さ・応答の大きさの上限など）は取得時点の Claude Code の値で、版で変わる。数値で FAIL にする前に、カタログの出典の取得日を見る
- この skill は同じ repo の `.claude/skills/_shared/`（2 つのカタログ・review-record.schema.json・review-conflict-policy.json と、記録を確かめる `scripts/append_review_record.py`。実行に Python 3 が要る）と、レビュアーの定義 `.claude/agents/readonly-reviewer.md` を参照する。他のプロジェクトへ移す時は、それらも一緒に要る。手順 7 でカタログを直すなら、`scripts/best_practices_catalog.py` と `best-practices/index.json` も要る（`check` は登録簿にある全カタログと課題の台帳を読む。`index.json` の `catalogs` は写したカタログの行だけにし、`ledger` が指すファイルも置く。台帳の無い所では中身が `{}` の JSON でよい）。見本 `examples/log-server/` は、この skill のディレクトリごと写せば付いていく
- `_shared/tool-and-description-rules.json` は参考資料で、採点の観点には入れない。カタログと食い違う所（文の数・ツールをまとめる向き）はカタログを採る
