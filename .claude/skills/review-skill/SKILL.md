---
name: review-skill
description: |
  作成・変更した skill を、別エージェント（readonly-reviewer）に 5 軸・100 点で採点させ、
  合否の記録を .claude/review-history/skill-review/ に保存する。作成者本人はレビューしない。
  skill を作成・変更したあとに /review-skill [skill 名] で手動起動する。
  全 skill の一括仕分けは skills-audit、直近の変更の公式準拠監査は harness-compliance-audit。
disable-model-invocation: true
allowed-tools: Read, Glob, Grep, Agent, Bash(python .claude/skills/review-skill/scripts/skill_review_gate.py:*), Bash(python .claude/skills/review-skill/scripts/append_skill_review_record.py:*), Bash(python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-best-practices.json --freshness:*), Bash(python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --review-manifest .claude/skills/review-skill/criteria/skill-quality.json), Bash(python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --resolve --criteria .claude/skills/review-skill/criteria/skill-quality.json)
argument-hint: "[skill 名...（省略時は gate が未レビューと判定した skill）]"
metadata:
  provenance: official-derived
---

# /review-skill — skill の別エージェントレビューと記録

採点の観点・配点・合格条件・レビュアーへの固定依頼文は [skill-quality.json](criteria/skill-quality.json) を参照する。
散文版は `workflows/software-development/review-skill.md` の生成区間（`render_review_skill_md.py` が JSON から作る。手で直さない）。
公式原則の正本は `.claude/skills/_shared/anthropic-principles/`。項目内の `statement`、`ext.applies_to`、`ext.official_normativity`（要件か推奨か。`normativity` は全件 should なので使わない）、`evidence` の `locator`（節の URL）を照合し、旧集約形式との互換用の `check` は公式要件として扱わない。

作成者がこの session でレビューしない。必ず Agent ツールで別エージェントを起動する。

## 手順

skill 1 つにつき、次を順に行う。

引数が無い場合は `python .claude/skills/review-skill/scripts/skill_review_gate.py --all` を実行し、FAIL・INVALID・STALE・UNREVIEWED の対象を処理する。`（読めない記録:…）` が付く対象は、採点の前に「gate と hook」の節の順で直す。該当が無ければ終了する。

1. 現在の内容 hash を取る: `python .claude/skills/review-skill/scripts/skill_review_gate.py --hash SKILL名`。この値を手順 4 まで保持する。
   - 先に `python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-best-practices.json --freshness` を動かし、出力の `next_text` に従う（命令が 0 以外で終わったら判定を確定しない）。取得できない出典に付けた `--unavailable 出典ID=理由` は、手順 4 の命令にも同じ形で付けて記録に残す。
   - `python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --review-manifest .claude/skills/review-skill/criteria/skill-quality.json` の JSON を対象別に保存する。同じスクリプトに `--resolve --criteria .claude/skills/review-skill/criteria/skill-quality.json` を指定して原則ファイルの絶対パスを得る。どちらかが失敗したら保存せず、観点と索引を確認する。
2. Agent ツールで `subagent_type: readonly-reviewer` を起動する（定義が無い環境では general-purpose で起動し、依頼文の冒頭に「ファイルを作成・変更・削除しない」と書く）。
   - 固定依頼文の「2 つの絶対パスだけ」を「対象と criteria、および指定された原則ファイルの絶対パス」に読み替える。手順 1 で解決したパスを添え、各原則について `principle_evidence` に `{id, source_url, location}` を1件返すよう指示する。source_url には `evidence` の `locator` の値を使い、location は対象内の相対パスと行番号（例 `SKILL.md:8`）。適用外なら判断根拠となる対象行を記録する。
   - 依頼文に、手順 4 の検査と同じ次の文を添える: 「`principle_evidence` は、渡した原則の ID ごとに 1 件ずつ書く。`location` は `パス:行` だけにする。パスは対象 skill のディレクトリからの相対パスで、対象ファイルにある物だけ（先頭に `./` や絶対パスを付けない）。行は 1 以上で、そのファイルの行数以内の 1 つの整数（末尾の改行の後の空の行は数えない）。`SKILL.md:1-11`・`SKILL.md:8,9`・`SKILL.md:8（適用外）` のような範囲・列挙・注記は、保存の時に断られる。根拠の行が複数ある時は、いちばん当たる 1 行を選ぶ。適用外の理由は JSON の外の本文に書く。返す前に、全部の `location` をこの形と照らす。」
   - 依頼文に「JSON は次の欄だけで書く」と添える（ほかの欄があると、手順 4 で拒否される）: 全体は `axes`・`score`・`verdict`・`must_pass_failures`・`findings`・`principle_evidence`、`axes` の要素は `id`・`score`・`evidence`（根拠の引用。任意）、`findings` の要素は `criterion_id`・`severity`・`location`・`comment`・`recurs`（前の回の指摘を渡した時だけ）。
   - 作成意図・設計判断・会話履歴・自己評価は渡さない（`forbid_to_reviewer`）。skill の内容の埋め込みもしない。
3. レビュアーが返した JSON（`output_schema` の形）を `.tmp/` 配下のファイルに UTF-8 で保存する。Agent の結果から agent_id と実行モデルを転記する。取得できなかった値は `unavailable`。
4. 記録を保存する:
   `python .claude/skills/review-skill/scripts/append_skill_review_record.py --skill SKILL名 --expected-hash HASH --result-file .tmp/result.json --principle-manifest .tmp/principle-manifest.json --agent-id ID --subagent-type AGENT名 --model MODEL`
   - `AGENT名` には、実際に起動した agent の名前を書く（ふつうは `readonly-reviewer`。無くて `general-purpose` で起動した時は、その名前）。
   - 保存前に、結果の JSON に他プロジェクト由来の会社名・顧客名・個人名が混ざっていないか grep で確かめる（公開 repo）。
   - レビュー中に skill が編集されていたら hash が合わず拒否される。再度手順 1 から行う。
   - レビュー中に観点や参照原則が変わった場合も拒否される。参照原則の変更後はその原則を記録した結果が STALE になる。
   - 保存時刻と content_hash は script が付ける。拒否されたら理由を読む。引数や手順の誤りは直して保存し直す。レビュアーの答えの誤り（形の不正・合計の不一致・理由の無い FAIL・決まりに無い欄）は、呼び出し元が書き換えず、答えが欠けた回として扱う。同じ結果の再保存は「記録済み」で成功する。
   - レビュアーが答えない・答えが欠けた時は、届いた分に high か must_pass の不合格があれば不合格（記録できなくても手順 5 へ）、無ければ合格にも不合格にも数えない（未完了）。分け方と補い方は `.claude/skills/_shared/review-conflict-policy.json` の review_outcomes に従う（このファイルが無い環境では、返った答えに high か must_pass の不合格があれば不合格、無ければ新しいレビュアーに 1 回だけ頼み直し、また欠けたら止めて報告する）。
5. verdict が FAIL なら、指摘を直して手順 1 からやり直す。改行を正規化した内容が変わると前の記録は失効する。回数で止めず PASS まで続ける。
   - FAIL の指摘が採点基準と skill の種類の食い違い（参照用の skill に手順の検証を求める等）に由来すると疑われる時は、採点基準（skill-quality.json）をその場で変えない。採点基準を変える結論になった時は、全 skill のレビューの記録が失効する repo の規約の変更なので、利用者の判断を求める。矛盾の型と例外の作り方は `.claude/skills/_shared/review-conflict-policy.json`（このファイルが無い環境では、この項だけで扱う）。
   - 不合格の後の進め方は、共通の規則（`.claude/skills/_shared/review-conflict-policy.json` の loop_policy）に従う（このファイルが無い環境では、不合格なら修正して再レビューする。回数で止めない）。

結果はレビュアーの出力をそのまま報告する。要約や解釈を足さない。

## gate と hook

- `python .claude/skills/review-skill/scripts/skill_review_gate.py --all` で全 skill の状態を見る（PASS・FAIL・INVALID・BASELINE_DEBT・STALE・UNREVIEWED）。`--strict` は PASS と BASELINE_DEBT 以外があれば exit 1。
- `UNREVIEWED（読めない記録:<ファイル名>）` は、どの内容の採点かを言えない記録（JSON でない、`target.content_hash` が無いなど）があり、それより古い合格と負債台帳の免除を使えない事を示す。hook の文には採点の案内しか出ないので、ここの順で直す。中身を推測で書き直さない。`target.content_hash` が正しい形なら、ほかの欄が壊れた記録はこの扱いにならず、ほかに合格があれば PASS のまま。
  1. git の履歴に元の中身があれば戻す。その記録の答えに戻るので、不合格だったなら、いつものとおり skill を直して採点し直す。
  2. 元の中身が無く、ファイル名が `20261231T123524Z-` の形の時刻で始まり、それが今より前なら、採点し直す。新しい合格の方が後になり、通る。
  3. 元の中身が無く、名前がその形でないか、時刻が今より先なら、採点し直しても通らない。保存の script がふつうは付けない名前なので、中身を利用者に示し、確認を得てから記録の置き場の外へ移す。
- git の hook（`.githooks/pre-commit`・`pre-push`）は基本的に使わない（KH-0019。`core.hooksPath` を設定しない。例外は、端末ローカルの対象の名前の混入を止める `.git/hooks/pre-push` と、ベストプラクティスのカタログの検査の `.git/hooks/pre-commit`〈CR-143〉で、どちらも skill のレビューの検査ではない）。仕組みは残してあり、`skill_review_gate.py --strict --skills=<名前> --source=INDEX|<sha>` で、その commit に入る skill だけを確定する内容とその中の記録で判定できる（終了コード 0 PASS・1 要レビュー・2 入力の誤り・3 評価不能）。git の hook が有効かは `--githooks-status`（0 有効・1 無効・3 不明）。有効にした場合は、別の session が担当する skill の未レビューでは止まらず、評価できない時は止める。
- commit と push は PreToolUse の hook（`.claude/hooks/pre-git-skill-review-gate.sh`、Bash と PowerShell）が全件（`--all --strict`）で検査する。全件で未レビューの skill があっても、Bash のツールの単独の `git commit -m '…'`（git add は別のコマンド）と今の branch の単独の `git push` は、その commit・push に入る skill がどれも PASS で、判定の材料が作業ツリーと確定する内容で同じなら通す（`.claude/hooks/skill_review_narrow.py`。CR-91）。別のリポジトリへの commit は、Bash のツールの単独の `git -C '<絶対パス>' commit` なら、このリポジトリの skill が入らないので通す。同じリポジトリの別の作業ツリーへの、Bash のツールの単独の commit（その中で打つか、`git -C '<絶対パス>'` を付ける）は、その作業ツリーで全件を検査し、同じように入る skill だけで判定する。そこが全部 PASS でも、入る skill の stage した中身が検査した中身と違えば止める（違うかを確かめられない時は、知らせて通す）。相対パスの `-C` は場所を読まず、このリポジトリの全件で未レビューの skill があれば止める。送る道具 `push_own_commits.py`（`parallel-push-queue` skill）の起動も push とみなす（`--dry-run` も同じ）。Bash のツールの単独の起動で `--from` が絶対パスなら、`--sha` の commit に入る skill だけで同じように判定し、PowerShell からの起動と、`--from` の場所が決まらない書き方は止める。全件の検査そのものを評価できない時（python が無い・時間切れなど）は、知らせて通す。担当分の判定を評価できない時は止める。git の hook が有効な時だけ何もしない（その時は git の hook が担当分を検査する）。
- Stop hook（`scripts/hook-skill-review-gate.sh`）は、この session が編集した未レビューの skill があると turn の終了を最大 3 回 block する（編集は同じ script が PostToolUse で session ごとに記録する。別の session の未レビューの skill は名前を知らせて通す。記録が無い・PostToolUse の登録が無い時は全件で block する。Bash で編集した skill は記録されない）。1 turn に 1 skill ずつ依頼する。上限に達すると未レビュー名を通知して通す。SessionStart では件数と整合検査の結果を表示する。
- gate の exit 0 は、全 skill が別エージェントのレビュー済みという意味ではない。負債台帳（`.claude/review-history/skill-review/baseline-unreviewed.json`）にある skill は、内容が登録時と同じ間だけ免除される。
- hook が想定外に block し続けるときは、整合検査と hook の出力から原因を特定する。hook の登録変更が必要なら、対象設定と理由を利用者に示して判断を求める。
- 整合検査は `python .claude/skills/review-skill/scripts/check_skill_review_consistency.py`（criteria と生成 md のずれ、principle id、台帳、hook 登録、スキーマ）。
- `scripts/` の `skill_review_lib.py`・`skill_review_own.py`・`skill_review_scope.py`・`skill_review_source.py`・`skill_review_githook.py` は、上の script と git の hook が読み込む内部の部品。直接実行しない。`scripts/tests/` はこれらの script の試験（入口は `run_tests.py`）で、レビューの手順では実行しない。

## 負債台帳の修正

台帳の `--verify-ledger` は、台帳を最後に追加した commit の内容を基準にし、基準に無いエントリや書き換えを改ざんとみなす。台帳にある skill を編集した場合は、免除が失効して UNREVIEWED になるので、そのままレビューすれば PASS になる（台帳の修正は不要）。
初回の誤りの訂正など、台帳そのものを直すときは利用者の承認を得て、旧台帳を削除する commit と新台帳を追加する commit に分ける。新台帳の追加 commit が新しい基準になる。

## 制約

- gate・保存・hook はこのリポジトリの共有カタログ・スキーマ・履歴の配置に依存する。採点だけを別の場所で行う場合も観点 JSON と該当する原則ファイルを独立レビュアーに渡す。
- gate の対象は `.claude/skills/` 直下の skill のみ。CLAUDE.md・agents・hooks 設定のレビュー記録は対象外。
- レビュアーの独立性は固定依頼文で標準化するだけで、機械では強制できない。記録の偽造や gate 自体の書き換えは検出できない。

## Examples

- 「新しく作った skill をレビューして」: 手順 1 で hash とマニフェストを取得し、手順 2 で readonly-reviewer に原則ファイルを渡す。原則の根拠を含む JSON を手順 4 のコマンドで保存し、`--all` で PASS を確かめる。
- Stop hook が未レビューの skill 名を挙げて block した: 挙げられた skill のうち 1 つを上の手順で処理して終了する。残りは次の block で依頼される。「この session が編集していないので止めない skill」に挙がった skill は、担当の session がレビューする（代わりにレビューしない）。
