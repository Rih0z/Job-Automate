---
name: progress-report-format
description: "進捗報告（今週の進捗・週報・状況報告）を、固定の章立て（既定は今回できるようになったこと／まだ課題として残っていること／取り組み別の状況／対外活動／来週の予定）で出力する。形式は criteria/report-format.json に構造化して保存してあり、データ（既定は progress-report/v1）を検証して整形する。別の章立ては criteria で決める。Use when the user asks '今週の進捗を出して', '進捗報告をまとめて', '週報を作って', '進捗を報告形式で'. 使わない場面: 応答末尾の 4 行の進捗サマリ（各 CLAUDE.md の別の規則）、議事録、成果物のレビュー。"
allowed-tools: Read Write Glob Grep Bash(python -X utf8 -B *render_report.py *) Bash(python -X utf8 -B *test_render_report.py) Bash(git log:*)
argument-hint: "[期間 YYYY-MM-DD〜YYYY-MM-DD（省略時は直近 1 週間）]"
metadata:
  provenance: domain-prompt
  version: "2.3.0"
---

# 進捗報告の形式

進捗報告は最後に、この形式で出力する。形式の正本は `criteria/report-format.json`（章・見出し・行の書式・段階と状態の語・書き方の規則）。この SKILL.md に章や規則を重ねて書かない。

**出力例は型であって内容の雛形ではない。** 章の数・順序・見出し・行の書式を固定し、中身は毎回の作業の事実から書く。例の中身（件数・取り組み名）を流用しない。

## 前提

- Python 3.7 以上と git が使えること。
- この skill をリポジトリの `.claude/skills/` に置き、リポジトリのルートから実行する前提でパスを書いている。`~/.claude/skills/` に置いた場合は、`python .claude/skills/progress-report-format/scripts/...` を skill のディレクトリからの相対（`python {skill のディレクトリ}/scripts/...`）に読み替える。

## 使用例

- 利用者「今週の進捗を出して」→ 直近 1 週間の commit と会話から事実を集め、データを書いて整形し、5 つの章の報告を最後に出力する。
- 利用者「2026-01-05〜2026-01-18 の進捗報告を作って。この期間は commit が無い」→ 期間内の commit が 0 件でも、会話と記録で確かめられる事実だけで書く。事実が無い章は「記録なし（要記入）」とし、作業の成果を推測で足さない。

## 手順（リポジトリのルートから実行）

1. 期間を決める。引数が無ければ直近 1 週間。事実は git の履歴、記録、会話で確かめられるものだけを使う。履歴は次の形で取る。
   `git log --since='{開始日} 00:00:00' --until='{終了日} 23:59:59' --format='%h %ad %s' --date=short`
   日付だけを渡すと git は時刻に現在時刻を補う（`--since={日}` `--until={日}` を同じ日で渡すと 0 件になる）ので、時刻まで書いて終了日を丸ごと含める。終了日の指定が無ければ `--until` は付けない。
2. `criteria/report-format.json` の `writing_rules` に従って、データを書く。形は `examples/report.example.json`（schema `progress-report/v1`）。作業用の置き場は `.tmp/reports/`（commit しない）。
   - 取り組みごとに `stage` と `progress` を、criteria の `stages` と `progress_phrases` にある語から選ぶ。補足は `note`。
   - 調べた不具合・解決した問題は、原因と直し方まで「今回できるようになったこと」に書く（規則 `w-issues`）。作業中の診断結果（ログ・応答・レビュー指摘）を会話と記録から洗い出し、書き漏らさない。原因が未確定のものは課題の章にも載せる。
   - 把握できない章（対外活動など）は推測で埋めず、「記録なし（要記入）」と書く。
3. 検証と整形: `python -X utf8 -B .claude/skills/progress-report-format/scripts/render_report.py .tmp/reports/{名前}.json`（`-X utf8` は Windows の既定の文字コードで落ちないため、`-B` は `__pycache__` を作らないため）
   - 終了コード 1: データが形式に合わない。理由が stderr に出る（stdout は空）。JSON を直して再実行する。「使えない字 U+XXXX」は、その字を消すか言い換える（ギリシャ文字 `β版` は `ベータ版`、`μs` は `µs`〈U+00B5〉、ZWJ でつないだ絵文字は 1 字の絵文字に）。「記法でリンクを作る形」「使えない URL の scheme」「URL https: の前に空白を置く」「URL https: の後に `//` を付けて書く」と「出力の {n} 行目」は、下の「止める書き方」の節で直す。誤りの文に出す鍵などの、通す字の表の外の字（制御の字・改行を含む）は `U+XXXX` の表記で出る。
   - 終了コード 2: JSON ファイルのパスの誤り、JSON として読めない（読み込み・引数の誤り）、または criteria の形の誤り（含む章の種類に要る欄が無い・知らない kind・通す字の表の外の字・止める書き方・max_line_chars が正の整数でない。stderr に「criteria の誤り: {欄}（{理由}）」、字の誤りは「criteria の誤り: 文字（{経路} の U+XXXX）」、書き方の誤りは「criteria の誤り: 記法（{経路}）」）。パスと JSON の構文、criteria を確かめて再実行する。criteria の章の id・heading の欠け、見出しや title_template の置き場所の印の誤り（`{totl}` など）、note_wrap が 2 つの要素でない時は検査せず、Python の traceback（終了コード 1）になる。自分の criteria を書いた時は、見本のデータで 1 回整形して確かめる。
4. 点検: 整形結果と `criteria/report-format.json` の `writing_rules` を、別エージェント（`readonly-reviewer`。無ければ `general-purpose` に書き込み禁止を明記）に渡し、規則違反を挙げさせる。違反があれば JSON を直して手順 3 からやり直す。違反が無くなるまで次へ進まない。
5. 整形結果を、進捗報告の最後にそのまま出力する。利用者がそのまま貼れるよう、言語指定 `text` のコードブロックに入れ、手で改行を足さない。整形結果に入る見える記号（`*`・`@` など）は止めずに通す（字は手順 3 の検証で通す字の表〈日本語・英語・韓国語の音節の字と記号〉に照らし、表の外の字は符号位置つきの誤りで止まる）ので、貼る前にコードブロックの中を目で見て、貼る先で記法として効く所を直す。URL とリンク先も見る（scheme が http・https・mailto か、宛先が意図した所か。`,`・`;`・`/`・`!` など URL に使える字の途中で URL を切って後ろをリンクにする貼る先や、独自のリンクの書き方を持つ貼る先は、手順 3 の検証では見つけられない）。

## criteria で形を変える

別の章立て（依頼ごとの節など）を使う repo は、scripts を変えずに自分の criteria と見本を持つ。使える欄（全部任意。書かなければ今の形）:
- `data_schema`: データの schema に求める値（既定 `progress-report/v1`）。
- `max_line_chars`: 整形後の 1 行の字数の上限。超えた項目は誤り。
- `detail_prefix`: 補足の行の行頭。書くと、箇条の項目に `{"text": …, "details": [...]}` を使える。
- 章の kind `requests`: 依頼の章。`groups`（`ongoing`・`done` の見出し）と `parts`（`[{id, heading}]`）を持ち、`group_prefix`・`note_prefix`・`empty_text`・`detail_prefix` が要る。データは `{"ongoing": [{title, {part の id}: [...], notes}], "done": [{title, details}]}`。見出しに `{total}`・`{done}`・`{ongoing}` を使える。
- `title_template` に `{start_md}`・`{end_md}`（月/日）を使える。
- 章の `required` を書かない章は、データに無い時に出さない。

## 止める書き方

報告に AI の出力が混ざり、貼る先が記法を描く時に、押せる危ないリンクを作らせないため、データと criteria の全ての値の文字列（文字列ごと。鍵は出力に出ないので見ない）と、整形した出力の各行（題の行を 1 行目とする）で次を止める。
- 記法でリンクや HTML を作る形: `](`・`]:`・`<` の直後が英字か `/`・`!`・`?`・`&#` と `&名前;`・全ての `\`。
- URL の scheme: http・https・mailto の URL（URL の字の範囲。和文の句読点・`|`・括弧・引用符で切れる）の外で、`英字の列:` の `:` の後が空白・数字・文字列の終わりでない物（`Note:see` も当たる）。

直し方: 空白の無いコロン（`Note:see`・`Q3:売上`・`C:/x`）はコロンの後に空白を置く。URL の直前の `-`・`.`・`+`（`資料-https://…`）は URL の前に空白を置き、`https:x` は `https://` と書く。http などの URL の外の `/wiki/Help:Contents` は `https://` から書く。URL の中の引用符の後の `:` は、引用符を `%22` にする。`\`・`&#`・`&名前;`・`<` + 英字（`<br>`）は全角の `＼`・`＆`・`＜` にするか言い換える。

## 試験

`python -X utf8 -B .claude/skills/progress-report-format/scripts/test_render_report.py`。

## 評価シナリオ（skill を使わない場合との比較）

1. 通常の週: 期間内に commit と会話の記録がある。skill ありは 5 章が固定の順序・見出しで出て、取り組みが「段階＋状態」の 1 行になる。skill 無しは章立てや語が回ごとにぶれる。
2. 不具合を直した週: 診断で原因が分かった不具合がある。skill ありは「何が起きたか → 原因 → どう直したか」が 1 項目で「今回できるようになったこと」に入る。skill 無しは原因が抜けるか、作業名の羅列になる。
3. 事実が少ない週: commit が 0 件で対外活動の記録も無い。skill ありは「記録なし（要記入）」を明示し、検証でも通る。skill 無しは成果や面談を推測で補いやすい。

## 制約

- 整形は章立てと行の書式を機械で揃えるだけ。内容が事実かどうか、平易かどうかは検査しない（手順 4 の別エージェントの点検が `writing_rules` を見る）。
- 応答末尾の 4 行サマリ（問題・状態・次の一手・一般向け要約）は別の規則で、置き換えない。

## 更新履歴

- 2.3.0: 写し先の repo の 2.2.0 にしか無かった変更のうち汎用の物を取り込んだ（criteria で決める整形の欄〈data_schema・max_line_chars・detail_prefix・kind requests・{start_md}・{end_md}〉、required を書かない章が無い時に出さない、criteria の欄の欠けを終了コード 2 に、通す字の閉じた表の外の字〈制御文字・書式の文字・結合文字・ギリシャ文字やキリル文字など〉をデータと criteria で止める〈取り込みに伴って足した正本の直し。ZWJ でつないだ絵文字と異体字セレクタも止まる〉、整形結果を text のコードブロックで出す、w-plain と w-unfinished の言い回し、置き場所の印を `{…}` に）。記法でリンクや HTML を作る形と、http・https・mailto 以外の URL の scheme を、データ・criteria・整形した行で止める（取り込みに伴って足した正本の直し）。正本の見本の出力は変えない。版の番号は写し先の 2.x と揃えるため 2 に上げた。日付の md に保存する script と写し先の章立ては写し先の運用の決まりなので取り込まない。
- 1.3.0: 書き方の決まり（criteria の writing_rules）に w-link-html（報告から詳しく見る資料を指す時は HTML を指す）を足した。
- 1.2.0: 終了日の指定（`--until`）と終了コード 2・commit 0 件の対処を追記。別エージェントの点検を手順に追加。使用例・評価シナリオ・前提を追加。allowed-tools を使うコマンドに絞る。
- 1.1.0: 以前の版。
