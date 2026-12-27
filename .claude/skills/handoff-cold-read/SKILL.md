---
name: handoff-cold-read
description: "引継ぎ資料（handoff）を、会話の履歴を持たない別 session の読み手が写しだけで再開できるかで確かめる冷読。目的・進み具合・触ったファイル・次の一手・完了条件の 5 問の答えを、作者でない照合役が資料の行と commit で照らす。Use when 'handoff を冷読して', or after writing a handoff before commit. 使わない場面: 技術文書の読み手テスト（readable-tech-docs）、工程の審査（review-gate）。"
allowed-tools: Bash(python -I "${CLAUDE_SKILL_DIR}/scripts/run_cold_read.py" *) Bash(python -I "${CLAUDE_SKILL_DIR}/scripts/handoff_digest.py" *) Read
argument-hint: "[引継ぎ資料の絶対パス]"
metadata:
  provenance: author-preference
  version: "1.3.7"
---

# handoff-cold-read — 引継ぎ資料の冷読

引継ぎ資料は、次の session・別の人・別の PC のエージェントが作業を再開する入口になる。書いた本人は会話の文脈を持っているので、資料に無いことを補って読んでしまい、不足に気づけない。この skill は、文脈を持たない読み手に資料の写しだけを読ませて 5 つの問いに答えさせ、作者でない照合役が、答えが資料の行に書かれているか・commit と合うか・資料に余計な物が無いかを判定する。

## 先に読むもの

- 問い・合否の規則・起動のコマンドの雛形・照合役への指示・記録の形・変更の規則の正本: [criteria/cold-read.json](criteria/cold-read.json)。この SKILL.md は手順だけを書き、起動の形と判定の中身は JSON を引く。
- 要約値の唯一の式: [scripts/handoff_digest.py](scripts/handoff_digest.py)（改行・BOM を揃え、節の最後の `冷読: ` の 1 行だけを外した sha256）。
- 読み手と照合役を起動して片付ける唯一の入口: [scripts/run_cold_read.py](scripts/run_cold_read.py)（引数は資料と記録の置き場の絶対パスだけ。claude の引数は `cold-read.json` の `reader_launch.argv`・`judge_launch.argv` から読む）。
- 照合役が commit を読む唯一の入口: [scripts/handoff_facts.py](scripts/handoff_facts.py)（`show`・`exists`・`status` の 3 つの形だけを受ける読み取り専用の git）。
- 資料の 8 見出し（目的 / 現在の状態 / 得られた成果と証拠 / 作業したファイル / データ・証跡の置き場 / 決めたこと・理由・試して駄目だったこと / 次の一手と完了条件 / 注意点）の正本は、各リポジトリの引継ぎ資料の決まり。`cold-read.json` の `headings` はその写しで、判定は見出しの名前でなく問いへの答えで行う。

前提: Claude Code の CLI（`claude -p`）・Python 3.9 以上（標準ライブラリだけ）・git。OS は Windows（Git Bash）・macOS・Linux で同じ手順。手順の `python` は、`python` の無い環境（macOS など `python3` だけの環境）では `python3` に読み替える。照合役の許可と依頼文の綴りは `run_cold_read.py` が PATH から `python`・`python3` の順に探して埋めるので、`cold-read.json` は書き換えない。`allowed-tools` は事前承認で、制限ではない。事前承認は、この skill の中の `run_cold_read.py` と `handoff_digest.py` の呼び出しと Read だけにしている（`handoff_facts.py` は照合役だけが、`judge_launch` の許可で使う）。`${CLAUDE_SKILL_DIR}` はこの skill のディレクトリで、Claude Code が絶対パスに置き換える（置き換わらない環境では、自分でそのパスに読み替える）。事前承認に当たるのは、手順の綴りのとおりに `python` で始めてパスを二重引用符で囲んだ形だけで、`python3` に読み替えた時や引用符を外した時は、そのたびに確認が出る。`claude -p`・`mkdir`・`cp`・`rm -r` は前方一致の許可にすると任意の引数・任意のパスに効く（例: `claude -p --dangerously-skip-permissions`、どこでも消せる `rm -r`）ので許可に入れず、起動と置き場の作成・片付けは `run_cold_read.py` が決まった引数と決まった置き場だけで行う。資料に PASS の行を置く Edit も事前承認に入れず、そのたびに確認が出る形にしている。

## 読み手の分離の条件

読み手は Agent ツールの subagent にしない。subagent はリポジトリの CLAUDE.md を読み込み、リポジトリのファイル・git の履歴・課題を開けるので、資料に無い目的や次の一手を補って答えられ、「資料だけで再開できるか」を測れない。読み手は次の条件をすべて満たす別 session にする（考え方の出典: この skill の配布元のリポジトリの `_shared/review-snapshot-reader.md`。この skill はそれを読まなくても動く）。

1. 置き場: どのリポジトリも親に持たない、空の新しい一時ディレクトリ（OS の一時フォルダの直下。`run_cold_read.py` が作って確かめ、終わったら自分が作ったその 1 つだけを消す）。理由は `reader_launch.why_outside_repo`（守りが外れても読み手の下に repo が無い）。リポジトリの規則が一時物の置き場を repo の中に決めていても、読み手の置き場は repo の中に置かず、その規則が repo の外で許す場所を使う。無ければ冷読は未完了。
2. 中身: 資料の写し `handoff.md` と、`criteria/cold-read.json` の写し `cold-read.json` の 2 つだけ。
3. 引数: `reader_launch.argv` のとおり（`--restricted --safe-mode --strict-mcp-config --tools Read --no-session-persistence`、`--add-dir` を付けない）。
4. 起動の検査: 照合役が読み手の出力の init の行と tool_use を `launch_check` で確かめ、外れた回は無効にする。

## 手順

いつ: 引継ぎ資料を書いた後、commit・共有の前に回す。決まり（例: リポジトリの CLAUDE.md）がこの時機に AI 自身が回すことを求めるので、`disable-model-invocation` は付けずに自動起動を許している。script の副作用は、`claude -p` を 2 回起動して利用枠を使うこと、記録の置き場に 4 つのファイルを書くこと、一時フォルダに読み手の置き場を作って消すことだけで、資料は変えない。資料を変えるのは作者の手順で、冷読の行（PASS・FAIL・未完了）を置くことと、不合格の所を直すことだけ（手順 3 と「使えない時」）。対象は引継ぎ資料だけ（課題の「次の一手」節は課題の本文と組で読まれるので対象にしない）。以下の `<rec>` は記録の置き場（`record_location`）の絶対パス、`<name>` は `<資料のファイル名>-<YYYYMMDDTHHMMSS>`。

1. 冷読を回す: `python -I "${CLAUDE_SKILL_DIR}/scripts/run_cold_read.py" --handoff "<資料の絶対パス>" --records "<rec>"`。Bash のツールの前面の実行は既定では長くても 600 秒なので、`run_in_background: true` で起動し、終わりの通知を待ってから手順 2 へ進む。掛かる時間は、読み手と照合役を合わせてふだん 3 分前後で、混んだ端末では 10 分 46 秒掛かった（止めるのは、それぞれ 1800 秒を過ぎた時）。裏の命令にも時間の上限があるので、`timeout: 4500000` も付ける（下の箇条）。途中で切れて終了コードが取れない回は、合否にしない。後片付けも走らないので、その回の `claude -p` と一時フォルダの `handoff-cold-read-*` が残っていないかを見て、その回の物と確かめられた物だけを片付けてから、新しく回し直す。script が読み手の置き場を作り、写し 2 つを置き、依頼文の 2 ファイル（`<name>-reader-prompt.txt`・`<name>-judge-prompt.txt`。照合役への依頼文は `judge_launch.prompt_template` の 8 行で、作者の判断を足す道は無い）を書き、読み手（`reader_launch.argv`）と照合役（`judge_launch.argv`。許可は facts と digest の 2 本の script だけで、git を直に許さない。理由は `judge_launch.why`）を順に起動し、出力を `<rec>/<name>-reader.jsonl`・`<rec>/<name>-judge.jsonl` に保存して、読み手の置き場を消す。照合役は `judge_instruction` の 1〜7 を行い、最後の返答に `record_format` の JSON を返す。
   - **裏の命令の時間の上限**（出典: https://code.claude.com/docs/en/tools-reference の "Background commands" の節、2026-12-27 取得）: 無人の session（`-p`・Agent SDK・CI・クラウド）では、既定で 30 分（依頼を文字列で渡した `-p` は 10 分）を過ぎると、Claude Code が命令を止める。人が使う手元の session には上限が無いが、2.1.285 以上 2.1.288 未満の版では手元にも掛かる。見分けずに済むように、どの session でも `timeout: 4500000`（75 分。読み手と照合役の 1800 秒ずつに余裕を足した値。既定で指定できる最長は 2 時間）を付ける。
   - **subagent から回す時**: 前面の subagent が裏で起動した命令は、その subagent が終わると止まる。裏の subagent が起動した命令は、`-p` の run が終わると止まる。終わりの通知を待てない subagent からは回さず、主の会話で回す（出典は上と同じ）。
2. 終了コードと出力の行で分ける。

   | 終了コード | 当たる時 | 次にすること |
   |---|---|---|
   | 0 = PASS | `verdict=PASS` と `pass_line=` の行が出る | 手順 3 の PASS |
   | 1 = FAIL（`verdict=FAIL` の行がある） | 照合役の FAIL。verdict が PASS でも、`answers` か `fact_check` に fail がある。返答が読めなくても、fail の項目を拾えた（無効の回だと決められないので、厳しい側に倒す） | 手順 3 の FAIL |
   | 1 で `verdict=` の行が無い | 判定ではなく script の失敗 | 「使えない時」へ |
   | 2 = 引数の誤り | 資料・記録の置き場が絶対パスでない、資料が無い、資料が git の作業ツリーの外にある | 絶対パスで渡し直す。作業ツリーの外の資料は、リポジトリの中に置いてから回す |
   | 3 で「未完了: 」の行が出る（起動できない） | git・python・claude のどれかが無い、起動に失敗した、読み手か照合役が 0 以外で終わった、置き場の検査に外れた、記録の置き場を作れないなど、下の 2 行に当たらない物の全部 | 「使えない時」へ |
   | 3 で「未完了: claude が 1800 秒で終わらない…」の行が出る | 読み手か照合役が、それぞれ 30 分の上限までに終わらない | 時間の上限で止まった物は「使えない時」へ。照合役の途中の出力は、合否にも直しにも使わない |
   | 3 で `verdict=未完了` の行が出る | 起動の検査の外れ・照合役の未完了・PASS だが読み手の置き場を消せなかった・返答の全体が 1 つの JSON でない・同じ欄が重なる・答えの漏れ・理由の無い FAIL・決まりの形に合わない PASS | 手順 3 の未完了 |

   返答を読めた時は、起動の検査の外れと照合役の未完了を、fail より先に取る。3 の時は、出力の理由の行（claude の失敗では「claude の stderr の末尾:」の行も）を見て分ける。「注意: 読み手の置き場を消せなかった（手で消す）」の行は、`verdict=` の行の有無や中身に関わらず出ることがある。出たら、手順 3 や「使えない時」へ進む前に、その行のパスが一時フォルダの直下の `handoff-cold-read-*` の 1 つだと確かめ、その 1 つだけを消す（開いているプロセスがあれば、次の文のとおりこの回の物だけを止めてから）。消せない時は、残ったパスを報告して、表の行のとおりに進む（回し直しは毎回新しい置き場を作るので、残っていても結果に響かない）。「注意: claude の本体が残っているかもしれない」の行は、止まっていても出ることがある。その行の番号から起動されたプロセスが残っていないかを見て、この回の `claude -p` と確かめられた物だけを、番号を指定して止める。確かめられない物は止めず、残っているかもしれないことを報告する。理由を資料に書く時は自分の言葉の 1 行にし、stderr の文と利用者名の入るパスを写さない。機械が合否に使わないのは、`excess` や `reason` の文だけに書いた fail と、`fact_check` の Q2 か Q3（または両方）の欠け。PASS で `excess` に項目がある時と `fact_check` に欠けがある時は「注意:」の行が出る。`answers` の `reason` の文だけの fail には何も出ない。どれも手順 3 で確かめる。
3. 結果の読み方: 判定は `<rec>/<name>-judge.jsonl` の最後の `result` の行の JSON。作者は判定を書き換えない・書き写さない（記録は照合役の出力のファイルそのもの）。受け取った側が回した時は、どの結果でも資料を変えず、「受け取った側」の節に従う。
   - PASS: 次の順に確かめる。
     1. `answers` の `reason` を読む。不合格に当たる事が書いてあれば、FAIL と同じに直して回し直す。
     2. 「注意: excess …」の行が出た時は、項目の `where`・`reason` を読む。確かめられなかった・余分な記述は無いと書いた物だけなら続ける。余分な記述があると書いてあれば、資料のその所を直して手順 1 から回し直す（PASS の行は置かない）。
     3. 「注意: fact_check …」の行が出た時は、欠けた問いだけを資料で確かめる。続けてよいのは、欠けた問いがどれも「続ける」の行に当たる時だけで、1 つでもほかの行に当たれば、その行を行う。

        | 資料に書いてある事 | 扱い |
        |---|---|
        | Q2 の欠け: 済んだ事として書いた commit が 1 つも無い | 続ける |
        | Q3 の欠け: 「## 作業したファイル」に commit が 1 つも無く、まだ commit していない事か、変更が無い事が書いてある | 続ける |
        | Q2 か Q3 の欠け: 照らす commit が 1 つでもある（照合の漏れ） | PASS の行を置かず、未完了と同じに手順 1 から回し直す |
        | Q3 の欠け: commit も未 commit の別も書かれていない | FAIL と同じに資料を直して回し直す |

     4. 1〜3 で続けてよい時だけ、`pass_line` の 1 行をそのまま資料の「## 得られた成果と証拠」の最後の行に置き（前の `冷読: FAIL（…）`・`冷読: 未完了（…）` の行は置き換える）、行末に ` 照合=<rec>/<name>-judge.jsonl` を足す。
     5. `python -I "${CLAUDE_SKILL_DIR}/scripts/handoff_digest.py" "<資料の絶対パス>" --verify` を回す。exit 0 なら終わり。exit 1 なら PASS の行を消して手順 1 から回し直す。exit 2 は PASS の行の抜けか引数の誤りなので、直して確かめ直す。
   - FAIL: `answers`・`fact_check`・`excess` の fail の理由の所を資料で直し、手順 1 から回し直す（script は毎回新しい読み手と照合役を起動する。回数で打ち切らない）。前の回と同じ指摘かは、fail にした問い（Q1〜Q5）か過剰の種類（e1〜e3）が同じ資料で同じかで見る（fail はどれも重大な指摘に当たる）。何度直しても同じ問いが fail する時は、資料より先に問いの文か合否の規則を疑い、別のエージェントで見直す。FAIL のまま区切ってよいのは `stop_with_fail.cases` の 3 つの時だけで、その時は `冷読: FAIL（fail の問い: Q…、区切った理由: (1)〜(3) のどれか）` を書く。
   - 未完了（起動の検査の外れ・要約値の不一致・返答の欠けか形の不正・読み手の置き場を消せなかった）: 置き場を消せなかった時は、先に手順 2 のとおり片付ける。照合役の最後の返答を読み、問いか `fact_check` の fail が書いてあれば資料を直す（起動の検査に外れた回は、当たる物だけを直す）。その後、手順 1 から回し直す。未完了の意味と補い方の共通の規則は、`.claude/skills/_shared/review-conflict-policy.json` の review_outcomes（無い環境では、この skill の文だけで扱う）。続けて 2 回未完了になったら（外れ方が違っても）、続けて回さず、資料でなく起動の仕方（`cold-read.json` の argv・置き場・CLI の版）を疑って直す（`retry_and_incomplete` の ②③。argv の変更は承認制）。

## 使えない時

次のどれかの時は、冷読を未完了にし、合格にしない（`claude -p` と置き場の分は `retry_and_incomplete` の ①）。

- 手順 2 の表から送られた時: `verdict=` の行が無い終了コード 1（script の失敗）、「未完了: 」の行が出る終了コード 3 の全部（git・python・claude のどれかが無い、`claude -p` の起動か認証の失敗、読み手か照合役が途中で止まるか時間の上限までに終わらない、読み手の置き場を repo の外に作れない、記録の置き場を作れない、criteria を読めない、など）。
- script を呼べない時: Python が無い、`claude -p` を起動できない環境（Claude Code の外のデスクトップ環境など）、skill のファイルが無い環境で冷読を求める決まりの文だけが残っている。

終え方は、出力の理由の行を見て、次の 2 つのどちらかに決める。

- 原因が分かり、この場で直せる時（記録の置き場のパスの誤り、PATH の漏れなど）: 直してから、手順 1 から回し直す。
- 直せない時と、時間の上限で止まった時、原因が分からない時: 回し直さずに未完了で終える。資料は作ってよいが、「## 得られた成果と証拠」の最後に `冷読: 未完了（<理由の 1 行>）` と書く。受け取った側が回した時は資料に書かず、「受け取った側」の節に従う。

## 受け取った側

着手の前に、資料の最後の冷読の行で次のどれかを行う。

- `冷読: PASS …`: `python -I "${CLAUDE_SKILL_DIR}/scripts/handoff_digest.py" "<資料の絶対パス>" --verify` が exit 0 で、`照合=` のパスが開けるならその出力の `verdict` と `handoff_sha256` を見て、`answers`・`fact_check` に fail が無く、`answers`・`excess` の `reason` に不合格に当たる事が書かれていない事も確かめる。exit 0 でない・パスが開けない・fail か不合格に当たる事がある時は未完了と同じに扱う（PASS の行は誰でも書けるので、照合の記録で確かめられない PASS は未完了と同じ重さしか持たない）。
- `冷読: 未完了（…）`・`冷読: FAIL（…）`・冷読の行が無い: `incomplete_handling` のとおり、着手の前に冷読を回し、FAIL なら資料は直さず（受領の台帳が本体を固定している）、fail の問いの答えを課題・commit・作業ツリーから確かめて書いてから着手する。PASS でも資料には行を足さず（足すと受領の台帳の sha256 と合わなくなり、使い終わった時の片付けが止まる）、先に `answers` の `reason` を読んで、不合格に当たる事が書いてあれば FAIL と同じに扱い、無ければ同じ場所（`incomplete_handling` の書き先）に照合役の出力のパスを書いて着手する。「注意: excess …」の行が出た時も資料は直さず、当たる項目を同じ場所に書く。「注意: fact_check …」の行が出た時は、手順 3 の PASS の表で確かめ、照合の漏れなら資料を直さずに回し直す。そのまま続けてよい時はその事を、書かれていない事があった時は作業ツリーと commit から確かめた答えを、同じ場所に書いて着手する。

## 問い・合否の規則を変える時

`change_rules.approval_required` に挙げた物（問いの文・2 つの指示文・起動の argv と許可の一覧・3 本の script・合否の規則・`change_rules` 自身）は、作者と別のエージェントの承認を取ってから変え、`change_rules.how` の形で承認の記録を残す。問いを足すことと、`headings` を正本に合わせることは承認なしでよい。script を変えたら `python "${CLAUDE_SKILL_DIR}/scripts/test_handoff_scripts.py"` を通す（事前承認に入れていないので、確認が出る）。

## 例

- 「引継ぎ資料を書いたので commit の前に冷読して」: 手順 1〜3 を回す。照合役が Q3 を「commit `abc1234` の `x.py` が作業したファイルに無い」で fail にした → 資料の「## 作業したファイル」に絶対パスを足し、新しい読み手と照合役で回し直して PASS → PASS の行を置き、`--verify` が exit 0。
- `run_cold_read.py` が exit 3 で「claude が見つからない」と出した: `claude` を入れられないか、PATH を直せない環境なら、冷読は未完了と書き（「使えない時」）、資料は直さない。
- 資料の答えが「課題の次の一手の節を参照」だけ: (a) を満たさず fail。資料に次の一手を自分の言葉で 1 文以上書く。

## 終わった時の報告

1. 資料の絶対パスと、script の出力の `verdict=`（PASS / FAIL / 未完了。「未完了:」の行だけで終わった時と、`verdict=` の行が無い終了コード 1 の時は未完了）
2. 問いごとの pass / fail と理由、`fact_check`・`excess` の fail
3. 記録のパス（`<rec>/<name>-reader.jsonl`・`-judge.jsonl`）
4. PASS の時は `--verify` の結果と、「注意:」の行が出たらその確かめの結果、FAIL の時は直した所と回し直した回の verdict、未完了の時は理由の 1 行
