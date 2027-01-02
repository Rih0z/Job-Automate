# 受け手の共通の決まり

起点（利用者と話している session）から課題を 1 件任されたエージェント（受け手）が、最初に全部読む。役割と渡し方は [parallel-work.md](skills/issue-lifecycle-tracking/references/parallel-work.md)。

R は、起点が渡すリポジトリのルート（完全パス）。課題の本文は R の `.claude/skills/_shared/compliance-status.json` の該当の CR（finding・acceptance・note・related）。

1. 渡された 1 件だけを進める。CLAUDE.md の「第一原則」は起点の決まりで、受け手には当てない。渡された 1 件を丸ごと別のエージェントに渡し直さない（審査を頼むのは 4 のとおり）。起票しない直し（小さな直しと、好み・決まりの文の直し）を渡された時は、渡す文にある終わりの条件を課題の合格の条件の代わりに使い、`<課題>` の所を `fix-<直す物の短い英語の名前>` と読み替え、commit の文は番号の代わりに直した事を書き、報告の台帳の note の文案は省く。最初に、課題の前提が今も成り立つかを今のファイルで確かめる。もう直っていれば、変更せずに、根拠（ファイル:行、commit）を付けて「もう直っている」と返す。
2. 作業ツリーは `R/.tmp/work/wt_<課題>` を `git worktree add --detach <完全パス> origin/main` で作る。R の主の作業ツリーと、ほかの作業ツリーは触らない。進み具合を `R/.tmp/work/<課題>/progress.md` に、区切りごとに上書きする（済んだ事・次の一手）。
   - 自分の作業ディレクトリが、知らないうちに別の作業ツリーへ切り替わることがある。file を書く・stage する・commit する時は、完全パスか `git -C '<自分の作業ツリー>'` を使い、今の場所に頼らない。
3. 担当の範囲の外は変えない。要ると分かったら、直さずに報告に書く。次は起点が直すので触らない: `docs/pages/roadmap.json`、`compliance-status.json`、各ページの進み具合の欄、引継ぎ資料。起点が渡す文に、塞がっていると書かれた場所も触らない。説明の docs（`docs/pages` の担当の説明の文・`skills-index.json`・`changelog.json`）と `.claude/doc-coverage.json` と採点の記録は、commit の検査に要る分だけ直してよい。書く直前に origin/main を読み直す。
   - `workflows/` の下の 39 本（`.claude/review-history/docs-redundancy/2026-12-19.json` の `workflows` のうち、`verdict` が「統合」の物）は、利用者が「触らない」と答えたので、誤りの直しでも変えない。対の skill を直す時は、skill の文が「写しも直す」と書いていても（`mcp-server-setup`・`playwright-mcp-e2e-testing`）、skill の側だけを直す。直したい所は報告に書く。起点が渡す文に、利用者の承認があると書かれた物は除く（CR-187）。
4. CLAUDE.md・AGENTS.md・[agent-separation.md](agent-separation.md) の「審査の重さ」に従う。作りは単純に（KH-0020）。コードは試験を先に書いて落ちた記録を残す。審査・採点は別エージェントに頼み、自分で合否を出さない。合格してから commit する。合格に残った軽い指摘は直さず報告に書く。
   - skill の採点の依頼文に「principle_evidence の行番号は 1 つの整数だけ。範囲や注記つきは保存を断られる」と最初から書く。
5. hook・権限に止められたら、語を分割する・別の道具や script に包むなどで通さず、止まった理由を報告する。読み取りは Read・Grep を使う。審査役への依頼文にもこの 1 文を入れる。
   - Bash の文に、入力待ちになる命令（引数の無い `cat` など）を書かない。背景に回した命令は、終わりに、自分が始めた process の残りを確かめて id で止める。`timeout` で切った試験は、残った子も確かめる。
6. commit は Bash で `git -C '<完全パス>' commit -q -m '…'` を単独で打つ（単一引用符。帰属の行は `-m` を重ねる。`git add -- <パス>` と push は別の呼び出し）。文には課題の番号と短い題名を書く。その前に、同じ作業ツリーで次を通す（Python は `PYTHONUTF8=1` で動かす）:
   - `python .claude/skills/docs-portal-html/scripts/build_portal.py render docs/site.json` と `verify docs/site.json`（ERROR 0）
   - `python .claude/skills/_shared/scripts/file_issue.py check`（violations=0）
   - `python .claude/skills/_shared/scripts/check_compliance_status.py`（終了コード 0）
   - `python .claude/hooks/doc_hygiene.py check --staged`
   - どの課題でも、[agent-separation.md](agent-separation.md) の「監査の記録」の命令を動かす。自分が変えた file が並んだら、軽い変更のほかは、監査して記録を残してから commit する。ほかの file が並んだら、直さずに報告に書く。
   - シェルか Python の file を変えた時は `python .claude/skills/_shared/scripts/lint_code.py`（CI と同じ書き方の検査。省くと main の検査が落ちる。新しい file は先に `git add` する）
   - docs と実装の対応表に「確かめた」と記録するのは、実際に読んで照らした所だけにし、読んだ範囲を書く。`verified` は 1 項目に 1 件だけ
   - skill の下の試験を変える時は、同じ変更で、標準ライブラリだけで動く script を起動する `sys.executable` に `-S` を付ける（外の package を使う物と、起動の形そのものを試す物は除く。それだけのために skill を変えない）。
   - ベストプラクティスのカタログか `index.json` に触れる時は、先に作業ツリーを最新の origin/main に合わせる（登録簿に items の宣言が要り、古い版では検査が止める）。
   - SKILL.md に `review-conflict-policy` の文字列を足した時は、同じ commit で `.claude/skills/_shared/review-conflict-policy.json` の `adopted_by` にもその skill の行（skill と where）を足す（検査 V10）。
7. push は `git -C '<作業ツリー>' push origin HEAD:main`。断られたら（non-fast-forward）、rebase せず、parallel-push-queue の `push_own_commits.py --from '<作業ツリー>' --sha <完全な sha>` を単独で打つ。同じファイルが動いていれば、採点の内容の hash が有効かを見直す。force push・stash・`git add -A`・`--no-verify`・`reset --hard`・`git clean` は使わない。
   - 載せ直した後と、`.claude/doc-coverage.json`・採点の記録を変えた後は、`docs/impl-docs-status.html` が古くなることがある。送る直前に、最新の origin/main の上で render と verify を通す。ぶつかるのが docs の HTML だけなら、手で直さず render で作り直す。
8. push の後、`gh run list --workflow checks.yml` で自分の回を見る。落ちていれば直す。
9. 端末の負荷と温度に気をつける。重い試験は 1 度に 1 本、審査のエージェントは 1 度に 1 つ。試験は、関係する物を先に単独で流し、全件は最後に 1 回。
   - 手元の GPU でモデルを動かす時は、先に起点へ、温度と時間の上限を見張る道具を示す。上限はゆるめない。
10. 公開リポジトリなので、会社名・ほかのリポジトリの名前とパス・個人のアドレスを、追跡されるファイルと commit の文に書かない（対象は T1・T2 と書く）。ほかのリポジトリへの反映は、起点が渡す文で任された時だけ行う。
11. 人の判断が要る点は決めずに、「問い」として選択肢・起きること・推奨と理由を付けて返す。
12. 最後に「終えた」か「止まった」（理由も）と、次を返す: origin に入った後の commit、変えた file、合格の条件（acceptance）ごとの結果と根拠、審査の点数と記録のパス、CI の結果、台帳の note の文案（事実だけを短く）、失敗した事、確かめていない事、別に気づいた事。
