---
name: parallel-push-queue
description: "同じ repo で複数の session が commit している時に、名指しした自分の未 push commit だけを、作業ツリー・index・branch を触らずに origin の既定の branch へ送る。origin が先に進んでいれば最新の上に載せ直し、ぶつかる・他の担当の commit と重なる・レビューした中身と違う時は、送らずに理由と次の一手を出す。Use when 'push が拒否された', 'origin が先に進んで push できない', '自分の commit だけ push して', '他の session の commit を混ぜずに送って', or when a push is rejected as non-fast-forward in a shared repo. 使わない場面: pull request を作る、手元の branch を origin に揃える、merge・rebase をする、force push をする。"
metadata:
  provenance: author-preference
  version: "1.0.1"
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

1. 送る commit を決める: `git log --oneline origin/<既定の branch>..HEAD` を見て、自分が作った commit の sha を選ぶ。`git show <sha>` で差分を読み、秘密情報・顧客情報が無いことを確かめる。**この版の道具は機微情報の検査を持たない**（送る物がある時の結果の `warnings` に出る）。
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
| 1 | `failed` = 送れていない（届いたかを確かめられない時は、理由にそう書く）。`--dry-run` なら、今送れば失敗する | 標準エラーの理由にある次の一手に従う（下の表） |
| 2 | 引数の誤り・環境の不足 | 出た文のとおり直す |
| 3 | 他の送信の順番待ちが時間切れ | 後で同じ command を打つ |
| 4 | 道具の想定外の例外 | 出た log を読む。今回の記録があれば、送れたかは `status` と `pushed_shas` で分かる。同じ command を打ち直しても 2 回は送られない |

## 失敗の理由と次の一手

| 理由 | 次の一手 |
|---|---|
| 載せ直すとぶつかる | 道具が出す「作り直しの手順」で、origin の上の別の作業ツリーに commit を作り直し、そこを `--from` にして送る |
| 送らない未 push commit と重なる | 出た `--sha` の並びで、その commit も一緒に名指しする。送ってよいか分からなければ担当の session に聞く |
| 送る物と手元の HEAD で skill の中身が違う | origin が進んだ時は作り直してレビューし直す。他の担当の commit が原因の時は一緒に名指しする（どちらかは道具が出す） |
| `merge で止まった` | merge commit は送れない。出た `--sha` でふつうの commit だけを送る。merge の中で手で直した所があるか分からない時は人に聞く |
| git push が失敗した | git の hook・server の規則の拒否などの出力を読み、原因を直す。hook を飛ばさない。「届いたかを確かめられない」なら、通信が戻ってから同じ command を打つ（2 回は送られない） |
| 回数・時間の上限 | 後で同じ command を打ち直す |

## 出る物

- 標準出力: 1 行に 1 件の `送り済み:`・`送らない commit:`・`中身が origin にあるので省いた:`・`注意:`・`他の送信の順番待ち:`・「N 回目は拒まれた」、最後に `結果: <status> <sha…>`。失敗の理由は標準エラー。`--dry-run` は、標準出力の最後の行が下の記録と同じ形の JSON。その `status` はいつも `dry_run` なので、見込みは終了コードと `reason` で読む。
- 結果の記録 `<git-common-dir>/push-queue-result-<session>.json`: `status`・`candidates`・`pushed_shas`・`dropped_shas`（中身がもう origin にあり省いた物）・`origin_sha`・`reason`・`warnings`・`accepted`・`finished_at`。終了コード 2・3 と `--dry-run` では書かない。終了コード 4（想定外の例外）でも、順番が来る前に止まった時などは書けない。書かない回は前の回の記録が残るので、`finished_at` が今回の時刻かを見てから読む。

## 送り方

- origin が動いておらず、間に送らない commit も無ければ、元の sha のまま送る。それ以外は origin の最新の上に載せ直す。載せ直した commit は sha が変わり、文の終わりに `(cherry picked from commit <元の sha>)` が付く（終わりが `Co-Authored-By:` などの段落なら同じ段落に続くので、そのまま読まれる）。元の commit は手元に残り、次からは「送り済み」と数える。
- 送った後の手元の branch は動かさない。載せ直して送ると手元と origin は分かれたままになるので、揃えるのは別に行う。

## 設定（任意）

`.claude/push-queue.json`。例は [references/push-queue.example.json](references/push-queue.example.json)。同じキーが origin の版と手元の作業ツリーの両方にある時は、origin の版を使う（手元で直した設定は、送ってから効く）。

| キー | 意味 |
|---|---|
| `same_content_paths` | `/` で終わる path の配列。その直下の、`SKILL.md` のある dir を触る commit は、送る中身が手元の HEAD と同じ時だけ送る（レビューした中身と違う物を出さないため） |

ほかのキー・形の違いは、綴りの誤りで検査が黙って外れないように、送らずに失敗にする。`sensitive_check`（機微情報の検査）は、この版では使えず、書くと失敗になる。

## してはいけないこと

- force push・`--no-verify`・道具の失敗の後の手での `git push` で、止まった理由を飛ばす。
- 差分を読まずに、範囲の commit を全部名指しする。
- 未 commit の変更が残る作り直しの作業ツリーを `--force` で消す。

## 限界

- merge の中で手で直した所は見分けない。名指ししない merge があれば「重なりを見ていない」と出す。
- 並べるのは、同じ clone（作業ツリーを分けた物を含む）の中だけ。別の PC に先を越された時は、取り直してやり直す（既定 5 回）。
- 送れたのに `failed` になることがある。push の応答が切れ、続く確かめの fetch も失敗した時で、理由に「届いたかを確かめられない」と出る。通信が戻ってから同じ command を打ち直すと `nothing` になる（2 回は送られない）。
- 道具の中の push は、コマンドの文字列だけを見る hook には見えない。`git push` を文字列で検査する hook のある repo では、この道具の名前も拾うように直してから使う。

試験: `python '<この skill の絶対パス>/scripts/test_push_own_commits.py'`（どの dir からでも打てる。一時フォルダに bare の origin を作る。外との通信なし）。`Recovery` の試験は、この skill を置いた repo の `.claude/hooks/pre-git-*.sh` で案内の command が止まらないかを見るので、その hook の無い repo では落ちる。その時は `Recovery` のほかの class の名前を引数に並べて動かす。
