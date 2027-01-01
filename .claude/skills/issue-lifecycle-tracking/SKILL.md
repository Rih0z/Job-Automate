---
name: issue-lifecycle-tracking
description: "バグ・改善点を、リポジトリ内の issue ファイル（issues/状態名/*.md）とディレクトリ移動(open→processing→closed)で起票・追跡・close し、起票前の関連確認と棚卸しを issue_tracker.py で行う（JSON の finding 台帳も対象）。Use when the user asks to '問題を起票して', 'バグを記録したい', 'issueをcloseして', 'Issueをディレクトリ移動で管理して', '課題管理の仕組みを作りたい', 'issueを棚卸しして優先度を付け直して', '課題台帳(JSON)を棚卸しして', '重複したissueを統合して', '長期計画に担当を付けて', '重ならない課題を並列で進めて', 'issue-lifecycle-tracking'. 使わない場面: GitHub Issues など外部トラッカーでの管理、定期バッチ等の高頻度な失敗記録(ログ集約を使う)、文書の文体レビュー(stop-ai-slop-jp)、skill の採点(review-skill)."
metadata:
  provenance: author-preference
  version: 1.18.0
---

# issue ライフサイクル追跡（ファイルベース状態遷移）

> 由来: 著者の運用嗜好（`metadata.provenance: author-preference`）。別プロジェクトには、ユーザーが選んだ時だけ持ち込む。

## 前提と代替

- 必要なもの: git 管理下のリポジトリと `git mv`。`issues/` が無ければ最初の起票時に `mkdir -p issues/open` で作る。
- script: `scripts/issue_tracker.py`（Python 3 の標準ライブラリだけ。試験は `scripts/test_issue_tracker.py`）。以下の `IT` は `python "${CLAUDE_SKILL_DIR}/scripts/issue_tracker.py"` の略（skill として読み込まずに Read で開き、変数が展開されない時は `python .claude/skills/issue-lifecycle-tracking/scripts/issue_tracker.py`。`python` が無く `python3` だけの環境では `python3` に読み替える）。repo のルート（`.claude/` の親）で実行する。`request`・`merge` に渡す md のパスは実行した場所が基準、`request` の `<source の path>#<id>`（`related` の出力の形）は `.claude/` の親が基準。既定値の根拠は `IT <サブコマンド> --help`。
- 設定 `.claude/issue-tracker.json` の書き方・終了コード・出力例: [references/issue-tracker-config.md](references/issue-tracker-config.md)。本文のひな形と報告の表: [references/issue-template.md](references/issue-template.md)

| repo 固有の依存 | 無い環境での扱い |
|---|---|
| `.claude/issue-tracker.json` | 無いと script は exit 2。references の md 用の例を写して作る。python が無ければ script を使わず、`issues/` の題名を grep して同じ判断をする |
| commit 前の hook（`.claude/hooks/pre-git-ledger-gate.sh`） | 無ければ commit は止まらない。commit の前に `IT check-new` を手で実行し、exit 1 なら出た行のとおり「関連:」欄（相対パス）と合格の条件を書く |
| 検証記録の置き場（著者の運用例は `state/close-verify/`） | `issues/records/close-verify/<id>.md` など repo 内の任意の場所。最初に使う時に `mkdir -p` |
| handoff の片付け（agent-harness-bootstrap の `handoff_lifecycle.py` と、設定 `.claude/handoff-lifecycle.json`） | handoff を使わない repo では読み飛ばす。設定が無いと `release` は何も消さずに exit 2 で止まるので、その issue の handoff を grep で探し、受領して使い終わった物を `handoff_lifecycle.py done <パス>` で消す（受領していない物は `done` も消さないので、残して利用者に示す） |
| 長期計画の担当の表（[references/parallel-work.md](references/parallel-work.md)） | 無ければ並行の手順を使わず、課題は 1 件ずつ進める |

## 状態遷移

`issues/open/` → `issues/processing/` →（`issues/pending/`・任意）→ `issues/closed/`。直さずに終えるものだけは終端 `issues/withdrawn/` へ移す。状態は `git mv` で表し、移動そのものが履歴になる。

- `open/`: 発見済み・未着手
- `processing/`: 着手中
- `pending/`（任意）: 修正済みで効果の検証待ち
- `closed/`: 効果を実測して PASS したものだけ（「直したつもり」と「直った」を分ける最終ゲート）
- `withdrawn/`: 誤起票・重複・前提が変わって不要になったもの。検証記録は作らず、理由を本文に 1 文書く（誤起票 / 重複なら統合先の id / 「前提が変わった: <何が>」）。消さないのは、なぜ不要になったかが残らないと同じ問題を再起票しやすいため

## してはいけないこと

- 効果を実測していない issue を `closed/` へ移す（open から closed への直行を含む）
- closed の issue を書き換える・戻す（再発は新規起票して相互リンクする）。JSON の台帳の課題に、`効き目の結果:` か、今の決まりと逆の指示への `訂正:` の 1 行を足すのは除く
- 移動先の同名ファイルを上書きする
- `related` を確かめずに新規起票する（「関連:」欄を空のまま・ひな形のままにする）
- 合格の条件（何を確かめたら終わりか）を書かずに起票する <!-- KH-0018 -->
- issue を物理削除する（終えるのは closed か withdrawn）

## 各遷移の条件

- open → processing: 着手者が決まり、再現手順か調査方針が本文にある。`git mv` し、`status` を揃える。変更を始める前に、下の「着手の前の確かめ」を行う。
- processing → pending: 修正のコミットがあり、検証がまだ。修正内容とコミットハッシュを本文に足す。pending を使わない運用では processing に置いたまま。
- pending（または processing）→ closed: 下の「報告と close 時の検証記録」の検証結果を満たす時だけ。open から closed へは移さない。
- 検証が FAIL: closed へ移さず processing に置き（pending なら `git mv` で戻す）、失敗した条件を本文に足す。closed 後の再発は、closed のファイルを触らずに新規起票して相互リンクする。
- 取り下げ: 重複なら `IT merge <src> --into <dst>`（統合元を `withdrawn/` へ移し、統合先に経緯を写す）。統合先の無い誤起票・前提の消えたものは `git mv` で `withdrawn/` へ移し、`status: withdrawn` と理由を書く。
- 移動先のディレクトリが無ければ `mkdir -p issues/<状態>`。移動先に同名ファイルがあれば上書きせず、内容を比べ、別 issue なら新しい id を採番する。
- 未追跡のファイルは `git add` してから `git mv` する。

### 着手の前の確かめ

起票から着手までの間に、ほかの変更で直っていたり、起票の時の前提が誤っていたりすることがある。最初の変更の前に 1 回、課題が挙げる問題と合格の条件を 1 つずつ、今のファイルか実行の結果で確かめ、根拠（ファイルと行、commit、コマンドの出力）を課題に書く（JSON は `note`。課題を任された受け手は、書かずに起点へ返す）。

- 満たしていない条件: そのまま進める。
- もう満たしている条件: その旨を書き、残りだけを進める。全部満たしていれば変更せず、「棚卸し」の手順 2 の (ii)・(iii) で終える。
- 事実と違う前提: 正しい事実を書き、それに頼る合格の条件を直してから進める。直すと課題の目的が変わるなら、進めずに利用者（受け手なら起点）に聞く。目的が変わらなければ、受け手は返事を待たずに進め、直した条件を最後の報告に書く。

説明文の誤字や記録の直しだけの軽い課題には当てない。変更の重さを分ける決まりがある repo では、その「軽い」に従う。

## 起票の前に関連 issue を確かめる <!-- KH-0005 -->

1. `IT related --text "<題名や要約>" --include-closed --limit 16` を実行する。出力は `score  state  path  title` で、近いものほど上（判断材料で、合否は出さない）。
2. 終えていない近いものがあれば新規にしない。終えた課題（state が closed・done など）と同じ問題なら、そこには足さず（`IT request` も断る）、下の「また起きた時と、効き目の確かめ」に従う。利用者の要望なら `IT request <issue のパス> --text "<原文>"` で「## 利用者の要望」節に原文を足す。重複なら上の「取り下げ」の `IT merge`（拒否される条件と exit 2 は references/issue-tracker-config.md）。
3. 新規にする時は、本文に「関連: <候補のパス>（別にした理由を 1 文）」か「関連: なし（related 確認済み）」を書く。パスは `.claude/` の親からの `/` 区切りの相対パス（JSON の課題は `related` の出力のとおり `<台帳のパス>#<id>`）で、index に追跡されたものを書く。理由は括弧に入れる（括弧の外の `/` を含む語はパスとして確かめられる。パスそのものに括弧を含むファイルは書けない）。JSON の issue（finding）なら `related: [<パス>#<id>, <md のパス>...]`（無ければ `[]`。id だけの要素は既存の課題でだけ読む）。あわせて合格の条件を、確かめ方の分かる文で書く: md は `## 合格の条件` の節（設定 `acceptance_heading` で見出しを変えられる）、JSON は `acceptance: [<文>, ...]`（設定の source の `acceptance` でキー名を変えられる）。 <!-- KH-0018 -->前提が特定のファイルの記述に依存するなら、JSON は `premise: [{"path": <リポジトリ相対か ~/ 始まり>, "contains": <その記述>}]`、md は本文に backtick でそのパスを書く（棚卸しで、前提が崩れた時に候補に出る）。
4. `IT check-new` は index で新しく足された issue だけを見て、関連が無い・相対パスでない・index に無い・id が無い、または合格の条件が無ければ、1 件 1 行と案内の 1 行を出して exit 1、stage した台帳・index を読めなければ exit 2 になる。hook を登録した repo では commit が止まる。`IT triage` の「欄の欠け」は関連の欄があるかだけを見て、形は見ない（既存の課題の id だけの関連を一斉に欠けとして出さないため）。合格の条件の欠けは triage にも出る。
5. 新規の issue は、合格の条件を作業名でなく結果で書く（`task-management.acceptance-as-outcomes`）。近い issue と範囲が重なるなら、統合するか、どちらがどこまで持つかを両方に書く（`task-management.items-independent-of-each-other`）。前提の issue があれば書く（`task-management.link-predecessors`）。段に分ける時は、その段だけで止めても誰が何をできるようになるかを段ごとに 1 文で書く（`task-management.split-by-usable-slice`）。ID の出典は `.claude/skills/_shared/best-practices/general/task-management.json`。

作業中に利用者が新しい要望・好み・やり方の指定を述べたら、終えていない関係する issue を `related` で探して `request` で原文を残す。1 回きりの指示で、終えていない関係する issue も無ければ記録しない（issue を乱立させない）。 <!-- KH-0006 -->

## 棚卸し（優先度の付け直しと、前提が変わった issue の終わらせ方） <!-- KH-0008 -->

イテレーション完了時・引継ぎ資料を作る時・起票で active が増えた時に行う。`IT triage` は読み取り専用で候補を出すだけで、終えるかどうかは判定しない（前提が変わったかは解釈が要るため）。節は 優先度順 / 前提が崩れた候補 / 確認が古い / 欄の欠け / 重複の候補。

1. `IT triage` を実行する。
2. 前提が崩れた候補は実物を確かめ、(i) 今も成り立つ → `reviewed` を今日に（premise が古い書き方なら直す）、(ii) 前提が消えて不要 → JSON は `status: obsolete` と `resolution`、md は `withdrawn/` へ移して理由を書く、(iii) 別 issue に吸収 → JSON は `obsolete` + `resolution` + `superseded_by`、md は `IT merge`。
3. 重複の候補は、同じ問題なら (iii)。別の問題なら両方の関連（md は「関連:」欄、JSON は `related`）に互いを書く。
4. `priority` を付け直し、確かめたものの `reviewed` を今日にする。件数や数値を本文に書いた issue は数え直して note に足す。
   - 順位は、不具合・負債・支援の依頼も新しい機能と同じ方法で付け（`task-management.balance-kinds-of-work`）、見直した日付と、動かした issue と理由を残す（`task-management.prioritize-regularly-with-clear-method`）。進行中の数が、実装・審査・統合のどの段でも、そこで働ける数を超えていないかも見る（`task-management.limit-wip-by-capacity`）。
   - `効き目の確かめ:` の日付が来た課題を見る（下の「また起きた時と、効き目の確かめ」）。
5. 他のデータから参照されている JSON の issue（finding）を obsolete にする時は、参照している側も見直す（例: このリポジトリの `compliance-status.json` の `principles[].cr`）。
6. もう一度 `IT triage` を実行し、前提が崩れた候補と欄の欠けが、直したか利用者に聞くと決めたものだけになるまで 2〜5 を繰り返す。解釈が割れるもの（読み方次第のもの、方針の転換になるもの）は終端にせず利用者に聞く。

使い分け: 直して終えたら closed（JSON は `done`）、直さずに前提が消えた・吸収されたら withdrawn（JSON は `obsolete`）、最初から誤りなら withdrawn（JSON は `false-positive`）。

### 作業の完了時に、長期計画と新しい issue の位置を見直す <!-- KH-0028 -->

課題の順番の正本（長期計画・順位表など。置き場はリポジトリの CLAUDE.md が決める）がある repo で、イテレーション完了時の棚卸しと同じ時に行う。正本が無い repo では行わない。

1. その作業で起票した issue ごとに、正本の既定の位置（足した時に置く位置。決め方は正本に従う）のままでよいか、先に解くべきかを下の基準で決める。動かすなら正本の行と issue に写した順位を同じ変更で直し、当たった基準と理由を正本の行か issue に書く。
2. 作業の結果で正本が実態とずれたら（終えた課題の行が残っている、依存や工程の記述が変わったなど）、正本を直す。
3. 完了報告に、起票した issue ごとに検討の結果を 1 行で書く（例: 「CR-12: 既定の位置のまま。基準に当たらない」）。起票が無ければ「起票なし」と書く。

基準は上から当てはめ、複数に当たる時は行き先のうち最も前の位置に置く。

| issue の性質 | 置く位置 |
|---|---|
| 他の issue の着手・選定・close を止めている | 止めている相手より前 |
| 毎回の作業が頼る運用の前提（commit・push・hook・正本の検査）を壊している | 最上位の群（最初に解く群） |
| 正本や issue の状態が実物とずれている、または共通の試験が落ちたままで、他の作業の試験結果を読めなくしている | 状態を正す群（正本に群が無ければ、上の 2 つの次） |
| どれにも当たらない | 既定の位置のまま |

正本が独自の順位の決め方を持つ時は、表の行き先を正本のどの群・順位に当てるかを、正本の中の更新の決まりを書いた所に書いておく（無ければ足す）。利用者の判断や作業を待つ issue（案から利用者が選ぶものなど）は自分で上げず、上げるかを完了報告で利用者に聞く。

## 作業中に別件に気づいた時

本題と別の問題に気づいたら、その場で直さず、何を見つけたかを応答で一言報告して記録する。記録だけで終わらせず、下の見返しで issue か決まりにする。

- repo が discovery-log（`.tmp/discovery-log.md`、1 行 1 つの JSON。書式はリポジトリの CLAUDE.md）を使うなら 1 行足す。使わない repo では、この skill で直接起票する。
- 見返し（drain。時機はリポジトリの CLAUDE.md）では、`status: queued` の行を次のどれかにする。行は消さずに残し、status で終わりを示す（handoff の前の gate が見るのは queued が残っていないことだけ）:
  - 対応済み → `"done"`（`resolution` に何をしたか）
  - 直す必要がある → 上の「起票の前に関連 issue を確かめる」で起票し、`"issued"` と発行した id（欄の名前は repo の CLAUDE.md が決める。例: `"cr"`）
  - 今後も守る決まり → `.claude/knowhow.json` に KH として入れ、反映先に書いてアンカー（`<!-- KH-<番号> -->` の形）を置いてから `reflected` にし（台帳の書き方は agent-harness-bootstrap の operational-knowhow.md）、`"knowhow"` と `"kh"`
- 起票で active な issue が増えたら、上の棚卸しも行う。
- 見返しで障害に当たる行は、行き先の issue か KH に、本人の不注意で終わらない原因（`incident-learning.system-causes-not-individual`）と、防ぐ・見つける・抑えるの 3 つの観点の対策（`incident-learning.prevent-detect-mitigate`）を書き、git に入る場所に残す（`incident-learning.keep-outage-history`）。作業には優先度・担当 1 つ・確かめられる終わりを付ける（`incident-learning.actionable-follow-ups`）。
- 障害の対応そのものが本題で、影響が続いている時は、原因の全容を待たずに直前の版へ戻す commit などで先に止め（`incident-learning.mitigate-first-preserve-evidence`）、変更する者を 1 つに決めて、ほかの者は知らせるだけにする（`incident-learning.single-group-changes-system`）。hook を外して止めない。ID の出典は `.claude/skills/_shared/best-practices/general/incident-learning.json`。

## また起きた時と、効き目の確かめ

課題を任された受け手は、この節の起票・移動・追記と、別のリポジトリへの書き込みをせず、起点に返す（起点がその仕事として渡した時を除く）。

起票の前の検索か見返しで、前にも記録した問題だと分かったら、先に、問題が起きた版に前の直しが入っていたかを確かめる（古い作業ツリーや、直す前に始めた session には入っていない）。入っていなければ直しの失敗ではないので、直しの入った版で確かめ直す。起きなければ、見返しの行にその理由を書いて `done` にする。直しの入った版でも起きた時と、前の直しがまだ無い時:

- 前の課題が終えてある: 新規に起票し、相互リンクする（JSON の台帳では、終えた課題は書き換えず、新しい課題の `related` に前の課題を書く）。前の直しがなぜ効かなかったかを 1 文で書く。
- 前の課題がまだ終えていない: その課題に、日付と起きた事を足し、優先度（順番の正本があれば順位も）を付け直す。上げない時は理由を書く。見返しの行は、`issued` とその課題の id にする。
- どちらの時も、文を足すだけの直しで終えず、仕組みか決まり（knowhow の `source` は `review` か `incident`）に上げる。上げない時は理由を書く（`incident-learning.prefer-system-change-over-reminder`）。

別のリポジトリの問題に気づいた時（移植した仕組みの不具合や改善を、移植元へ返す時も同じ）:

- 書いてよい相手: `git remote -v` の push 先の全部が、この repo と同じ持ち主の repo だけ。組織の repo・公開ソフトの fork（持ち主が同じでも）・どれに当たるか決められない repo は、書く前に利用者に確かめる。
- 書き方: 相手の課題を同じ検索で探し、終えていない物があればそこに足し、無ければ起票するか相手の担当に伝える。見返しの行は、`resolution` にその課題のパスを書いて `done` にする。
- 書けない時（許可が無い、利用者の返事を待つ、伝えただけで課題のパスが分からない）: 自分の台帳に「相手の課題に書く」課題を起票して `issued` にする（`queued` のまま残すと、引継ぎ資料を書く前の hook が止める）。
- 書かない物: 相手の課題・commit の文・担当への伝言に、会社名・顧客名・個人のアドレスと、直っていない弱点の細部を書かない。文が残る repo（自分の台帳の repo も）が公開か、公開か分からない時は、もう一方の repo の名前・パス・課題の名前も書かず、一般の言葉にする。

JSON の台帳の課題で、エージェントの行動を文で変えた直しのように、閉じる時に実際の場面で確かめられない物は、閉じる前の note に `効き目の確かめ: <何を> / <直した日> の後 / <YYYY-MM-DD> 以後の棚卸し / <検索の語>` の 1 行を書く。棚卸しの日は直した日の 30 日後を基本にする。検索の語は、discovery-log と台帳（終えた課題の note を含む）で、最も新しい物を含む実例に当たることを確かめてから書く（当たらない語では、再発が無いことの証拠にならない）。md の issue には使わず、今までどおり pending に置く。

棚卸しでは、台帳を `効き目の確かめ:` で検索し、日の来た確かめの数より `効き目の結果:` が少ない課題を見る。語で当たった記録のうち、直した日より後に、直しの入った版で起きた物を読み、`効き目の結果: <日付> <また起きた（記録の場所）・記録なし>` を 1 行足す。また起きていたら、上の「前の課題が終えてある」に従う。確かめは 1 回で終え、記録が無くても次の確かめの日は置かない。

終えた課題の note に、今の決まりと逆の指示（例: 再発したら開き直す）が残っていると気づいた時は、元の文を消さず、`訂正: <今の決まり>` を 1 行足す。

## JSON の台帳への書き込み

JSON の課題（finding）を足す・要望か記録を足す時は、台帳を手で書き換えずに命令を使う。手で全体を書き戻すと、読んでから書くまでの間にほかの session が足した分を消すため。

| 足すもの | 命令 |
|---|---|
| 課題 | repo の起票の道具（このリポジトリは `python .claude/skills/_shared/scripts/file_issue.py add <entry.json>`。順位表も同時に直す）。無い repo では、書く直前に台帳を読み直し、末尾に 1 件だけ足す |
| 利用者の要望の原文 | `IT request <id> --text "<原文>"`（終えた課題なら、何も書かずに exit 2） |
| 進み具合・記録（`note`） | `IT note <id> --text "<記録>"`（日付は自動で付く） |

- `request`・`note`・`merge` は、ほかの session の書き込みが終わるのを待ってから読むので、同じ作業ツリーで同時に打っても両方の追記が残る。別の worktree の台帳は別のファイルなので、git の merge で合わせる。
- 命令の無い欄（`status`・`priority`・`reviewed` など）は、直前に読み直して、その欄だけを直す。手での編集は、上の命令と排他にならない。起票の道具を自作する時は、`issue_tracker.py` の `write_lock` を、読む前から書き終わるまで使う（このリポジトリの `file_issue.py` の `add` と `move` は使っている）。

## 起票の例

ユーザー「ログイン画面で 500 エラーが出る。記録しておいて」→ `IT related` で近い issue が無いことを確かめ、ひな形（references/issue-template.md）で `issues/open/` に作り、「関連: なし（related 確認済み）」を書く。

- close: 「#0012 を close して」→ 本文に検証結果（条件の 1 文と記録ファイルのパス）があれば `git mv issues/processing/0012-*.md issues/closed/` し、`status: closed` にして報告の表を返す。無ければ移さず「効果の実測が未記載のため processing のまま」と伝える。
- 検証 FAIL: 「修正したが再現した」→ 上の「各遷移の条件」の検証 FAIL のとおり。
- 重複: 「#0015 は #0009 と同じだった」→ `IT merge issues/open/0015-*.md --into issues/open/0009-*.md`。
- close・取り下げ・統合の最後: handoff を使う repo（agent-harness-bootstrap の script がある repo）では repo のルートで `python .claude/skills/agent-harness-bootstrap/scripts/handoff_lifecycle.py release --issue <移動後のパス> --config .claude/handoff-lifecycle.json`（設定が無い repo では冒頭の依存の表のとおり `done`）を実行し、その issue の handoff を片付ける（残したものは理由が出る）。

## issue ファイルの必須項目

- frontmatter: `id`（連番。既存の最大値 + 1）/ `title` / `severity`（high / medium / low）/ `category`（bug / improvement / docs など運用側で決めた語）/ `created` / `status`（ディレクトリ名と一致）。任意で `priority`（P1 次に着手 / P2 関係する所を触る時 / P3 判断待ち。`severity` とは別。課題の順番の正本〈長期計画・順位表など〉がある repo では、着手の順はその正本に従う）と `reviewed`（棚卸しで前提を確かめた日 YYYY-MM-DD。無ければ `created` で古さを測る）
- 本文: 「関連:」欄（相対パス）・`## 合格の条件` の節（issue どうしの相互リンクはすべてここに書く。再発の過去 issue もここ）・症状・再現手順・該当箇所（パス:行）・仮説・修正候補・関連ファイル
- close 時に足す: 修正内容・関連コミット・検証結果（「直したはず」の申告だけでは close しない）
- JSON の issue（finding）の新規に要る欄: `related`（`<パス>#<id>` の配列。無ければ `[]`）と `acceptance`（確かめ方の分かる文の配列）
- JSON の issue（finding）の任意の欄: `priority` / `reviewed` / `premise`、status `obsolete` の時の `resolution`（理由）と `superseded_by`（統合先 id）

## 報告と close 時の検証記録

起票・遷移・close のたびに、操作 / issue / 配置 / 根拠 / 次の一手の 5 項目の表で報告する（references/issue-template.md）。本文の全文転記や件数・列挙は報告に入れない。

close 時の検証結果は、確かめた条件を 1 文で書く（例: 「修正後、別エージェントの再実行で症状が再現しなかった」）。件数・ファイルの列挙・コマンドの出力は本文に書かず、記録ファイル（例: `issues/records/close-verify/<id>.md`）に置いてパスで参照する。本文に列挙を書くと、列挙そのものが漏れや数え違いを生み、レビューのたびに新しい食い違いが見つかるため。

## エラー時・戻し方

| 状況 | 対処 |
|---|---|
| issue ファイルを誤って移動した | `git mv` で元のディレクトリへ戻し、`status` も戻す（履歴は git に残る） |
| `git mv` が「not under version control」で失敗した | `git add` してから `git mv` する |
| `status` とディレクトリ名が食い違っている | ディレクトリ（実際の置き場）を正とし `status` を直す。どちらが正か判断できなければ変えずに利用者に聞く |
| `issue_tracker.py` が exit 2 で止まった | 設定・引数・台帳の JSON が不正。何も変えていないので、メッセージの指す箇所を直して再実行する。「終えた課題には足さない」の時は、状態を変えて通さず、メッセージのとおり新規に起票するか統合先に足す。merge の「統合済みだが統合元が残った」だけは扱いが違う（references/issue-tracker-config.md の終了コード） |
| commit が「関連:」欄・合格の条件の欠けで止まった | 出た行の理由を読む。「起票の前に関連 issue を確かめる」の手順 1 で関連 issue を確かめ、新規の issue に相対パスの「関連:」欄（JSON なら `related` に `<パス>#<id>`）と合格の条件を書き、参照先のファイルも stage し直す |
| 「ほかの session が書いている」で exit 2（`file_issue.py` は 4） | 何も書いていない。少し待って打ち直す（途中で落ちた process のロックは OS が外すので、消すファイルは無い） |
| triage の「前提が崩れた候補」に出た | すぐ終端にしない。実物を確かめて「棚卸し」の手順 2 の (i)〜(iii) のどれかにする。読み方次第なら利用者に聞く |
| triage の「確認が古い」に「日付が読めない」が出た | `reviewed` か起票日を `YYYY-MM-DD` に直す |

## 適用しない方がよいケース

- 高頻度・低リスクな自動実行（定期バッチ等）の失敗記録: ログ集約とアラートの方が適する
- 単一開発者・短命のプロジェクト: `open/` と `closed/` の 2 状態で足りることが多い

利用者と話す session（起点）が課題の実装を受け持たず、長期計画の担当が重ならない課題を独立したエージェントに 1 件ずつ任せ、1 件終えるごとに計画と引継ぎ資料を直して次を渡す手順と、実装の説明を docs に書き足す役の手順は [references/parallel-work.md](references/parallel-work.md)。関連する運用（数値目標の置き場、レビューが続けて FAIL した時の起票）は [references/related-practices.md](references/related-practices.md)、更新履歴は [references/changelog.md](references/changelog.md)。
