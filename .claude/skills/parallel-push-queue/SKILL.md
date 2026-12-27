---
name: parallel-push-queue
description: "同じ repo で複数の session が commit している時に、名指しした自分の未 push commit だけを、作業ツリー・index・branch を触らずに origin の既定の branch へ送る。origin が先に進んでいれば最新の上に載せ直し、ぶつかる・他の担当の commit と重なる・レビューした中身と違う・機微情報の規則に当たる時は、送らずに理由と次の一手を出す。Use when 'push が拒否された', 'origin が先に進んで push できない', '自分の commit だけ push して', '他の session の commit を混ぜずに送って', or when a push is rejected as non-fast-forward in a shared repo. 使わない場面: pull request を作る、手元の branch を origin に揃える、merge・rebase をする、force push をする。"
metadata:
  provenance: author-preference
  version: "1.2.0"
---

# parallel-push-queue — 並行する session の push を 1 本の経路で送る

> 由来: 1 つの repo で複数の session を同時に走らせる、著者の運用嗜好（`metadata.provenance: author-preference`）。

複数の session が同じ repo で働くと、push が先を越されて拒まれる、branch ごと送って他の担当の途中の commit まで出す、という 2 つが起きる。この skill の道具 `scripts/push_own_commits.py` は、名指しした commit だけを、同じ repo の中で 1 本ずつ送る。

`disable-model-invocation` は付けない。push するかどうかは、その repo の決まりと利用者の指示で先に決まっていて、この skill は送り方だけを受け持つため。push してよいか決まっていない時は、使う前に利用者に聞く。

## 前提

- git 2.40 以上、Python 3.10 以上（標準ライブラリだけ）。`origin` の remote と、その既定の branch。手順の `python` は、`python3` だけの環境では `python3` に読み替える。
- Windows（Git Bash）・macOS・Linux と、hook の動かない Cowork で同じ呼び方。
- 1 回の送信は、git の pre-push hook の時間を含めて数分以上かかることがある。上限は、順番待ち 45 分（`--wait-minutes`）・全体 140 分（`--deadline-minutes`。順番待ちの後に、1 回分の最悪の 90 分が残る長さ）。

## 手順

1. 送る commit を決める: `git log --oneline origin/<既定の branch>..HEAD` を見て、自分が作った commit の sha を選ぶ。`git show <sha>` で差分を読み、秘密情報・顧客情報が無いことを確かめる。道具の機微情報の検査は、設定（下の `sensitive_check`）のある repo だけで掛かり、見つけられない物もある（「限界」）。差分を読む代わりにはならない。
2. 見込みを見る（任意）: 手順 3 の command に `--dry-run` を付ける。送らずに、送れるかと理由を出す。
3. 送る。Bash のツールで、単独で打つ（`cd … &&`・変数・パイプを付けない。push の前の検査が `--from` を読めず止めるため）:

   ```bash
   python '<この skill の絶対パス>/scripts/push_own_commits.py' --from '<作業ツリーの絶対パス>' --sha <sha> <sha>
   ```

   Bash のツールの `run_in_background` で動かし、終わりの通知を待ってから出力と終了コードを読む（前面で待てるのは最大 10 分で、途中で切られることがある）。動いている間に同じ command を重ねて打たない。パスは Windows でも `C:/` から書く。`--sha` は順不同でよい（道具が古い順に並べる）。
4. 終了コードで分ける（下の表）。1 の時は、出た理由の「次の一手」をそのまま行う。
5. 確かめる: 結果の行が `結果: pushed` か `結果: nothing` なら終わり。完了報告には status と送った sha を書く。

例: 利用者「自分の commit だけ push して」→ 手順 1 で 2 件を選ぶ → 手順 3 → `結果: pushed <sha> <sha>` → 「2 件を送った」と sha を添えて報告する。

例: 終了コード 1 で「載せ直すとぶつかる」と出た → 理由にある `git worktree add …` からの手順を上から順に打ち、中身を直して commit する（`Co-Authored-By` は案内のとおり最後の `-m` に書く）→ 作り直した作業ツリーを `--from` にして手順 3 → `結果: pushed <新しい sha>` → 元の sha と新しい sha を添えて報告する。

| 終了コード | 意味 | 次にすること |
|---|---|---|
| 0 | `pushed` = 送った。`nothing` = 名指しした物はもう origin にある | 報告する |
| 1 | `failed` = 送れていない（送信の後に、手元の git か fetch が失敗して届いたかを確かめられない時は、理由にそう書く）。`--dry-run` なら、今送れば失敗する | 標準エラーの理由にある次の一手に従う（下の表） |
| 2 | 引数の誤り・環境の不足 | 出た文のとおり直す |
| 3 | 他の送信の順番待ちが時間切れ | 後で同じ command を打つ |
| 4 | 道具の想定外の例外 | 出た log を読む。今回の記録（`finished_at` で見分ける）が `pushed` か `nothing` なら送れている。`failed` か記録が無い時は、同じ command を打ち直して確かめる（2 回は送られない） |

## 失敗の理由と次の一手

| 理由 | 次の一手 |
|---|---|
| 載せ直すとぶつかる | 道具が出す「作り直しの手順」で、origin の上の別の作業ツリーに commit を作り直し、そこを `--from` にして送る |
| 送らない未 push commit と重なる | 出た `--sha` の並びで、その commit も一緒に名指しする。送ってよいか分からなければ担当の session に聞く |
| 送る物と手元の HEAD で skill の中身が違う | origin が進んだ時は作り直してレビューし直す。他の担当の commit が原因の時は一緒に名指しする（どちらかは道具が出す） |
| `merge で止まった` | merge commit は送れない。出た `--sha` でふつうの commit だけを送る。merge の中で手で直した所があるか分からない時は人に聞く |
| 機微情報の検査で止まった | 下の「機微情報の検査で止まった時」 |
| 会社のアドレスの commit がある | 理由に出る `git var` の command で今の名義を見て、会社のアドレスなら直す。続きは理由に出た方を行う: 作り直しの手順が出たら、それで commit を作り直す。「打ち直す」と出たら、同じ command を打つ。通すための引数は無い。値を課題の票や commit の文に写さない |
| 会社のドメインの file を読めない | 理由に出た path に、理由に出た形の file を置く（main の作業ツリー。git に無視させる）。書くドメインが分からなければ利用者に聞く |
| 設定・規則の file・語の file の誤り | 理由に出た側（origin・作業ツリー・main の作業ツリー）の file を直す。origin の側の誤りは、直すまでこの道具では何も送れない。この時だけ、理由に出る手順で、直しの commit だけを通常の `git push` で送る |
| git fetch が失敗した | 通信・認証を直して、同じ command を打つ |
| git push が失敗した | git の hook・server の規則の拒否などの出力を読み、原因を直す。hook を飛ばさない。「届いたかを確かめられない」なら、通信が戻ってから同じ command を打つ（2 回は送られない） |
| 回数・時間の上限 | 後で同じ command を打ち直す |

### 機微情報の検査で止まった時

理由には、当たった commit の sha（手元の物）・path・規則の id だけが出る。当たった行の文字列は出ないので、`git show <sha> -- <path>` で読む。足した file の名前が当たった時は、その名前がそのまま出る（理由を課題の票などに写す時は、名前を伏せる）。

1. 秘密情報・顧客情報があった → 理由の終わりの「作り直しの手順」で、消した commit に作り直す。直しの commit を後ろに足しても、元の commit に残ったまま送られる。
2. その commit の当たりを全部読み、どれも誤検出 → `--accept-sensitive <commit の省略なしの sha> --accept-reason '<理由>'` を足して打ち直す。通るのは、その commit の当たりだけ。
3. 照合できない（バイナリ・UTF-8 でない・制御文字・別の形式・LFS の pointer）、大きさの上限を超えた、時間内に終わらない → 中身を自分で開いて確かめた file だけ、`--accept-unscanned <blob の sha> --accept-reason '<理由>'` を足す。文字の当たりをこれで通さない。
4. commit メッセージか path が照合できない、`.gitattributes` に `filter=lfs` がある → 名指しでは通らない。前の 2 つは作り直し、LFS を使う repo ではこの道具を使えないので、送り方を利用者に聞く。

誤検出か自分で決められない時は、名指しせずに利用者に聞く。名指しの理由は、commit の前に分かっていれば commit メッセージ、送る時に分かったなら対象の課題の票（無ければ完了報告）にも残す。結果の記録は次の送信で上書きされるため。理由を足すためだけに commit を作り直さない。

## 出る物

- 標準出力: 1 行に 1 件の `送り済み:`・`送らない commit:`・`中身が origin にあるので省いた:`・`注意:`・`他の送信の順番待ち:`・「N 回目は拒まれた」、最後に `結果: <status> <sha…>`。失敗の理由は標準エラー。`--dry-run` は、標準出力の最後の行が下の記録と同じ形の JSON。その `status` はいつも `dry_run` なので、見込みは終了コードと `reason` で読む。
- 結果の記録 `<git-common-dir>/push-queue-result-<session>.json`（`<session>` は `--session` の値、無ければ環境変数 `CLAUDE_CODE_SESSION_ID`、どちらも無いか使えない文字があれば `_unknown`）: `status`・`candidates`・`pushed_shas`・`dropped_shas`（中身がもう origin にあり省いた物）・`origin_sha`・`reason`・`warnings`（検査や語の照合を掛けていないこと、名指しか `path_exclude_regex` で通した当たり）・`accepted`（名指しと理由）・`finished_at`。終了コード 2・3 と `--dry-run` では書かない。終了コード 4（想定外の例外）でも、順番が来る前に止まった時などは書けない。書かない回は前の回の記録が残るので、`finished_at` が今回の時刻かを見てから読む。

## 送り方

- origin が動いておらず、間に送らない commit も無ければ、元の sha のまま送る。それ以外は origin の最新の上に載せ直す。載せ直した commit は sha が変わり、文の終わりに `(cherry picked from commit <元の sha>)` が付く（終わりが `Co-Authored-By:` などの段落なら同じ段落に続くので、そのまま読まれる）。元の commit は手元に残り、次からは「送り済み」と数える。
- 送った後の手元の branch は動かさない。載せ直して送ると手元と origin は分かれたままになるので、揃えるのは別に行う。

## 設定（任意）

`.claude/push-queue.json`。例は [references/push-queue.example.json](references/push-queue.example.json)。同じキーが origin の版と手元の作業ツリーの両方にある時は、origin の版を使う（手元で直した設定は、送ってから効く）。

| キー | 意味 |
|---|---|
| `same_content_paths` | `/` で終わる path の配列。その直下の、`SKILL.md` のある dir を触る commit は、送る中身が手元の HEAD と同じ時だけ送る（レビューした中身と違う物を出さないため） |
| `sensitive_check` | 機微情報の検査。`patterns`（必須）は規則の file、`local_terms`（任意）は端末だけに置く語の file で、どちらも repo からの相対 path。無ければ検査を掛けず、`warnings` に出す |
| `identity_check` | 作者と committer の確かめ。値は、会社のメールのドメインを書いた端末だけの file の、repo からの相対 path。送る直前の commit（載せ直した物を含む）の作者か committer が会社のアドレスなら送らない。無ければ確かめない（`warnings` にも出さない） |

- `patterns` の file: `{"patterns": [{"id": "…", "regex": "…"}], "allow_regex": ["…"], "path_exclude_regex": ["…"]}`。`allow_regex` に合う当たりは数えない。`path_exclude_regex` に合う path の当たりは止めずに `warnings` に出す（語の当たり・file の名前の当たり・照合できない物は止める）。設定と同じ側（origin か作業ツリー）の版を読む。
- `local_terms` の file: `{"terms": ["語", …]}`。大文字小文字を区別しない。規則に書くと語そのものが公開される顧客名などを置き、必ず git に無視させる。main の作業ツリーから読む。file が無ければ語の照合をせずに送り、`warnings` に出す（出たら、綴りの誤りか置き忘れかを確かめる）。
- `identity_check` の file: `{"blocked_domains": ["example.com"]}`。そのドメインと、その下のドメイン（`x.example.com`）に当たる。main の作業ツリーから読み、必ず git に無視させる。file が無い・読めない・形が違う時は送らない（語の file と違い、無いと確かめが 1 つも残らないため）。commit を打つ時の hook が同じ形の file を読む repo では、その file を指す。
- `push-queue.json` がまだ origin に入っていない間は、作り直しの作業ツリーにも同じ設定を置く（無いと検査が掛からない）。
- 機微情報の検査が見る物は、送る commit の足した行・足した file の名前・commit メッセージ。消した行と作者の名前は見ない。作者と committer のアドレスは `identity_check` だけが見る。

`push-queue.json` のほかのキー・形の違いは、綴りの誤りで検査が黙って外れないように、送らずに失敗にする。

## してはいけないこと

- force push・`--no-verify`・道具の失敗の後の手での `git push` で、止まった理由を飛ばす（例外は、origin の側の設定の誤りを直す commit だけ）。
- 当たりを読まずに `--accept-sensitive`・`--accept-unscanned` を付ける。
- 差分を読まずに、範囲の commit を全部名指しする。
- 未 commit の変更が残る作り直しの作業ツリーを `--force` で消す。

## 限界

- merge の中で手で直した所は見分けない。名指ししない merge があれば「重なりを見ていない」と出す。
- 機微情報の検査が解いて照合する表記は 3 つだけ: そのままの綴り、JSON の escape（`\uXXXX` や `\n` など）、7 bit の文字コード（UTF-7 と HZ）。後の 2 つは、重なっていても 3 回まで解く。
- 機微情報の検査が見つけられない物: base64・16 進・`%XX`・HTML の文字参照などのほかの符号化、4 重以上の入れ子、改行などで分けた語、全角と半角の違いを含む別の綴り。規則の `^`・`$` は file の行の始まりと終わりだけに当たり、JSON の文字列の中の `\n` で分かれる行には当たらない。
- `identity_check` が見ない物: commit メッセージの中のアドレス（`Co-Authored-By:` など）、file に書いていないドメイン。
- 並べるのは、同じ clone（作業ツリーを分けた物を含む）の中だけ。別の PC に先を越された時は、取り直してやり直す（既定 5 回）。
- 送れたのに `failed` になることがある。push の応答が切れ、続く確かめ（fetch か手元の git）も失敗した時で、理由に「届いたかを確かめられない」と出る。通信が戻ってから同じ command を打ち直すと `nothing` になる（2 回は送られない）。
- 道具の中の push は、コマンドの文字列だけを見る hook には見えない。`git push` を文字列で検査する hook のある repo では、この道具の名前も拾うように直してから使う。

試験: `python '<この skill の絶対パス>/scripts/test_push_own_commits.py'`（どの dir からでも打てる。一時フォルダに bare の origin を作る。外との通信なし）。この skill を置いた repo の hook と合うかを見る試験は、その hook（`.claude/hooks/` の `pre-git-*.sh` か `commit_identity.py`）が 1 つも無い repo では飛ばす（skip と出る）。
