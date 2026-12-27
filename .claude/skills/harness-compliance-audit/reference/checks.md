# checks.md — 機械検査 id と公式原則の対応、独立レビュアーの判定の観点

公式原則は `.claude/skills/_shared/anthropic-principles/` の各項目を参照する。集約 JSON は既存の機械検査・旧配布との互換用。

## 機械検査（scripts/harness_check.sh）

check id ごとの対象・検査内容・対応する principle id は **`reference/checks.json`（SoT）** に構造化データとして持つ。check を追加・変更する時は先に `checks.json` を更新する（`scripts/test_new_checks.sh` の B15 が `harness_check.sh` の emit id との一致を検査する）。本ファイルには表を重複して書かない。

### H02 の限界

H02 は、hook の command と args を前から読み、script でないと決められるパスを飛ばして、残った最初の `.claude/` のパスが file として有るかを見る。飛ばすのは、有るディレクトリへの `cd` の移動先と、親のディレクトリが有る `>` の書き込み先（`>>`・`2>`・`&>` も）だけ。

- **見ない物**: `cd` の後に相対パスで呼ぶ script（`cd .claude/hooks && bash x.sh` の x.sh）。`cd` の後の `.claude/` で始まる相対パスは、移った先でなくリポジトリの直下から見る。`D=.claude/hooks; bash "$D/x.sh"` のように変数で組み立てたパスは、代入の右辺だけを見る。変数を単一引用符で囲んだ誤りと、command に `cd` と移動先をまとめて書いて `args` も付けた誤り（シェルを介さないので動かない）は見分けない。書き込み先の親は、監査した場所に有るかだけを見る（git に入らないディレクトリは、ほかの clone に無いことがある）。
- **正しくても FAIL になる物**: 空白や展開（`$(date …)` など）を含むパスは途中までしか読めないので、script・`cd` の移動先・書き込み先のどれでも FAIL になる。`>|` と `>&` の書き込み先と、script より前にある `mkdir -p .claude/logs` のようなパス、変数に入れたディレクトリ（`D=.claude/hooks`）、直後が外側の引用符で閉じる移動先と書き込み先（`bash -c 'date >> .claude/x.log'`）も同じ。FAIL が出たら、command を読んで確かめる。

## 独立レビュアーの判定の観点（種別ごとの最低限）

独立レビュアーは解決済みの各原則の適用先・要件区分を確認し、対象種別に応じて次を調べる。

- **skills / commands**: description が「何をするか＋いつ使うか」を先頭に持つ／本文は宣言的で検証可能／詳細は補助ファイルへ分割／`metadata` に動作規範を置かない／副作用の有無と `disable-model-invocation`・`user-invocable`・`allowed-tools` の整合／他 skill・rules と矛盾しない。
- **CLAUDE.md**: 各行が「消したら Claude が間違えるか」を満たす／一般論・コードから分かることが無い／矛盾する指示が無い／強調は本当に必要な行だけ／複数手順や部分適用の内容は skill か path-scope rule へ。
- **rules**: 1 ファイル 1 トピック／`paths:` が本文の対象と一致／常時 load 分は簡潔／frontmatter は `paths` のみ／常時 load の rules を `@import` で二重指定していない。
- **read-rules**（REVIEW.md・`workflows/*/rules/`・`.claude/` の必要な時に読む決まり）: 渡された CLAUDE.md・AGENTS.md と矛盾しない／強調は本当に必要な行だけ／必ず守らせたい決まりを文だけに頼っていない（hook か deny がある）／今のモデルに要らない細かすぎる指示や、古いモデル向けの書き方が残っていない／審査の決まりは、正しさと要件に関わる指摘に絞らせている。
- **agents**: 役割・渡す情報・返す形式が自己完結（会話履歴に依存しない）／書き込みを禁じたい役割は `tools` / `disallowedTools` で制限されている（依頼文だけに頼らない）。
- **hooks**: 「毎回・例外なく」かつ「機械的に pass/fail」のものだけを hook にしている／advisory で足りるものを hook にしていない／スクリプトを絶対パスで呼び変数を引用している／ユーザーへの通知は `systemMessage`（exit 0 の stderr は誰にも見えない）／Stop hook は継続状態を確認して無限ループを避ける。独自の回数制限を持つ場合は turn ごとにそのカウンタをリセットする。
- **settings**: 止めたい操作が deny ルールか hook にある（指示文だけに頼らない）／allow の前方一致が、止めたい形まで通していない／機密ファイルの Read の deny がある／autoMode を project の設定に置いていない（読まれない）。

## 減点規則（review-result/v1 の score）

100 − blocker×20 − major×10 − minor×3（下限 0）。blocker が 0 件で `verdict: PASS`。severity の目安: blocker = 公式原則に反し動作や発見性を壊す（必須設定の不正・矛盾する指示）、major = 原則違反だが動作はする（description に「いつ」が無い・強調過多）、minor = 改善提案、info = 参考。
