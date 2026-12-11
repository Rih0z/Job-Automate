---
name: handoff-cold-read
description: "引継ぎ資料（handoff）を、会話の履歴を持たない別 session の読み手が写しだけで再開できるかで確かめる冷読。目的・進み具合・触ったファイル・次の一手・完了条件の 5 問の答えを、作者でない照合役が資料の行と commit で照らす。Use when 'handoff を冷読して', or after writing a handoff before commit. 使わない場面: 技術文書の読み手テスト（readable-tech-docs）、工程の審査（review-gate）。"
allowed-tools: Bash(claude -p:*) Bash(python -I *handoff_digest.py:*) Bash(python -I *handoff_facts.py:*) Bash(mkdir:*) Bash(cp:*) Bash(rm -r:*) Read
argument-hint: "<引継ぎ資料のパス>"
metadata:
  provenance: author-preference
  version: "1.0.0"
---

# handoff-cold-read — 引継ぎ資料の冷読

引継ぎ資料は、次の session・別の人・別の PC のエージェントが作業を再開する入口になる。書いた本人は会話の文脈を持っているので、資料に無いことを補って読んでしまい、不足に気づけない。この skill は、文脈を持たない読み手に資料の写しだけを読ませて 5 つの問いに答えさせ、作者でない照合役が、答えが資料の行に書かれているか・commit と合うか・資料に余計な物が無いかを判定する。

## 先に読むもの

- 問い・合否の規則・起動のコマンドの雛形・照合役への指示・記録の形・変更の規則の正本: [criteria/cold-read.json](criteria/cold-read.json)。この SKILL.md は手順だけを書き、起動の形と判定の中身は JSON を引く。
- 要約値の唯一の式: [scripts/handoff_digest.py](scripts/handoff_digest.py)（改行・BOM を揃え、節の最後の `冷読: ` の 1 行だけを外した sha256）。
- 照合役が commit を読む唯一の入口: [scripts/handoff_facts.py](scripts/handoff_facts.py)（`show`・`exists`・`status` の 3 つの形だけを受ける読み取り専用の git）。
- 資料の 8 見出し（目的 / 現在の状態 / 得られた成果と証拠 / 作業したファイル / データ・証跡の置き場 / 決めたこと・理由・試して駄目だったこと / 次の一手と完了条件 / 注意点）の正本は、各リポジトリの引継ぎ資料の決まり。`cold-read.json` の `headings` はその写しで、判定は見出しの名前でなく問いへの答えで行う。

前提: Claude Code の CLI（`claude -p`）・Python 3.9 以上（標準ライブラリだけ）・git。OS は Windows（Git Bash）・macOS・Linux で同じ手順。手順と許可の `python` は、`python` の無い環境（macOS など `python3` だけの環境）では `python3` に読み替え、`judge_launch.allowed_tools` の前方一致も同じ綴りにそろえる。`allowed-tools` は事前承認で、制限ではない。依頼文のファイルを書く・資料に PASS の行を置く Write・Edit はあえて事前承認に入れず、そのたびに確認が出る形にしている（資料の書き換えを人が見える所に置くため）。

## 読み手の分離の条件

読み手は Agent ツールの subagent にしない。subagent はリポジトリの CLAUDE.md を読み込み、リポジトリのファイル・git の履歴・課題を開けるので、資料に無い目的や次の一手を補って答えられ、「資料だけで再開できるか」を測れない。読み手は次の条件をすべて満たす別 session にする（考え方の出典: この skill の配布元のリポジトリの `_shared/review-snapshot-reader.md`。この skill はそれを読まなくても動く）。

1. 置き場: どのリポジトリも親に持たない、空の新しい一時ディレクトリ（OS の一時フォルダの下）。理由は `reader_launch.why_outside_repo`（守りが外れても読み手の下に repo が無い）。リポジトリの規則が一時物の置き場を repo の中に決めていても、読み手の置き場は repo の中に置かず、その規則が repo の外で許す場所を使う。無ければ冷読は未完了。
2. 中身: 資料の写し `handoff.md` と、`criteria/cold-read.json` の写し `cold-read.json` の 2 つだけ。
3. 引数: `reader_launch.command` のとおり（`--restricted --safe-mode --strict-mcp-config --tools Read --no-session-persistence`、`--add-dir` を付けない）。
4. 起動の検査: 照合役が読み手の出力の init の行と tool_use を `launch_check` で確かめ、外れた回は無効にする。

## 手順

いつ: 引継ぎ資料を書いた後、commit・共有の前に回す。決まり（例: リポジトリの CLAUDE.md）がこの時機に AI 自身が回すことを求めるので、`disable-model-invocation` は付けずに自動起動を許している。副作用は、`claude -p` を 2 回起動して利用枠を使うことと、記録の置き場にファイルを書くことと、PASS の時に資料へ 1 行を置くことだけで、資料の本文・他のファイルは変えない。対象は引継ぎ資料だけ（課題の「次の一手」節は課題の本文と組で読まれるので対象にしない）。以下の `<rec>` は記録の置き場（`record_location`）の**絶対パス**（手順 4 で `cd <tmp>` した後も同じ場所を指すため。相対パスにすると入出力が一時ディレクトリから解決されて失敗する）、`<tmp>` も絶対パス、`<name>` は `<資料のファイル名>-<YYYYMMDDTHHMMSS>`、`<skill_dir>` は judge の cwd（資料の repo のルート）から見たこの skill のパス。

1. 記録の置き場を作る: `mkdir -p <rec>`。
2. 読み手の置き場を作る: OS の一時フォルダの下に新しいディレクトリ `<tmp>` を `mkdir` で作り、`cp <資料> <tmp>/handoff.md` と `cp <skill_dir>/criteria/cold-read.json <tmp>/cold-read.json` だけを置く。
3. 読み手の依頼文 `<rec>/<name>-reader-prompt.txt` に `reader_launch.prompt` の 1 文だけを書く。
4. 読み手を起動する（`reader_launch.command`）: `cd <tmp> && claude -p --restricted --safe-mode --strict-mcp-config --tools Read --no-session-persistence --output-format stream-json --verbose < <rec>/<name>-reader-prompt.txt > <rec>/<name>-reader.jsonl`。終わったら出力の最後の `result` の行があるかを見る。無い・exit が 0 でない時は「使えない時」へ。
5. 照合役の依頼文 `<rec>/<name>-judge-prompt.txt` を `judge_launch.prompt_template` の 7 行どおりに書く（作者の判断・期待する結論・判定を甘くする文を足さない。照合役が形を検査する）。`reader_command=` には手順 4 で実際に打ったコマンドの全文を 1 行で書く。
6. 照合役を起動する（`judge_launch.command`。資料の repo のルートで）: `claude -p --model opus --restricted --safe-mode --strict-mcp-config --tools "Read,Grep,Glob,Bash" --allowedTools "Bash(python -I <skill_dir>/scripts/handoff_facts.py:*)" "Bash(python -I <skill_dir>/scripts/handoff_digest.py:*)" --add-dir <tmp> --add-dir <rec> --no-session-persistence --output-format stream-json --verbose < <rec>/<name>-judge-prompt.txt > <rec>/<name>-judge.jsonl`。許可は 2 本の script だけにし、git を直に許さない（理由は `judge_launch.why`）。照合役は `judge_instruction` の 1〜7 を行い、最後の返答に `record_format` の JSON を返す。
7. 片付け: `rm -r <tmp>`（合否にかかわらず。途中で失敗した時も消す）。
8. 結果の読み方: `<rec>/<name>-judge.jsonl` の最後の `result` の行の JSON の `verdict` を見る。作者は判定を書き換えない・書き写さない（記録は照合役の出力のファイルそのもの）。
   - PASS: `pass_line` の 1 行をそのまま資料の「## 得られた成果と証拠」の最後の行に置き（前の `冷読: FAIL（…）`・`冷読: 未完了（…）` の行は置き換える）、行末に ` 照合=<rec>/<name>-judge.jsonl` を足す。続けて `python -I <skill_dir>/scripts/handoff_digest.py <資料> --verify` が exit 0 になることを確かめる。exit 1 なら PASS の行を消して手順 2 から回し直す。
   - FAIL: `answers`・`fact_check`・`excess` の fail の理由の所を資料で直し、手順 2 から新しい読み手と新しい照合役で回す（回数で打ち切らない）。何度直しても同じ問いが fail する時は、資料より先に問いの文か合否の規則を疑い、別のエージェントで見直す。FAIL のまま区切ってよいのは `stop_with_fail.cases` の 3 つの時だけで、その時は `冷読: FAIL（fail の問い: Q…、区切った理由: (1)〜(3) のどれか）` を書く。
   - 未完了（起動の検査の外れ・要約値の不一致）: その回は無効。新しい一時ディレクトリで回し直す。同じ外れ方が再発したら、資料でなく起動の仕方（引数・置き場・CLI の版）を疑って直す（`retry_and_incomplete` の ②）。

## 使えない時

`claude -p` が起動しない・認証に失敗する・途中で止まる、`claude -p` を起動できない環境（Claude Code の外のデスクトップ環境など）、読み手の置き場を repo の外に作れない、のどれかの時は冷読を未完了にし、合格にしない（`retry_and_incomplete` の ①）。資料は作ってよいが、「## 得られた成果と証拠」の最後に `冷読: 未完了（<理由の 1 行>）` と書く。skill のファイルが無い環境で冷読を求める決まりの文だけが残った時も、未完了と書く。

## 受け取った側

着手の前に、資料の最後の冷読の行で次のどれかを行う。

- `冷読: PASS …`: `handoff_digest.py <資料> --verify` が exit 0 で、`照合=` のパスが開けるならその出力の `verdict` と `handoff_sha256` を見る。exit 0 でない・パスが開けない時は未完了と同じに扱う（PASS の行は誰でも書けるので、照合の記録で確かめられない PASS は未完了と同じ重さしか持たない）。
- `冷読: 未完了（…）`・`冷読: FAIL（…）`・冷読の行が無い: `incomplete_handling` のとおり、着手の前に冷読を回し、FAIL なら資料は直さず（受領の台帳が本体を固定している）、fail の問いの答えを課題・commit・作業ツリーから確かめて書いてから着手する。

## 問い・合否の規則を変える時

`change_rules.approval_required` に挙げた物（問いの文・2 つの指示文・起動の雛形・2 本の script・合否の規則・`change_rules` 自身）は、作者と別のエージェントの承認を取ってから変え、`change_rules.how` の形で承認の記録を残す。問いを足すことと、`headings` を正本に合わせることは承認なしでよい。script を変えたら `python <skill_dir>/scripts/test_handoff_scripts.py` を通す。

## 例

- 「引継ぎ資料を書いたので commit の前に冷読して」: 手順 1〜8 を回す。照合役が Q3 を「commit `abc1234` の `x.py` が作業したファイルに無い」で fail にした → 資料の「## 作業したファイル」に絶対パスを足し、新しい読み手と照合役で回し直して PASS → PASS の行を置き、`--verify` が exit 0。
- 照合役の起動の検査で「tools に Bash がある」と未完了になった: 手順 4 のコマンドに `--tools Read` が抜けていた。直して新しい一時ディレクトリで回し直す（資料は直さない）。
- 資料の答えが「課題の次の一手の節を参照」だけ: (a) を満たさず fail。資料に次の一手を自分の言葉で 1 文以上書く。

## 終わった時の報告

1. 資料の絶対パスと verdict（PASS / FAIL / 未完了）
2. 問いごとの pass / fail と理由、`fact_check`・`excess` の fail
3. 記録のパス（`<rec>/<name>-reader.jsonl`・`-judge.jsonl`）
4. PASS の時は `--verify` の結果、FAIL の時は直した所と回し直した回の verdict、未完了の時は理由の 1 行
