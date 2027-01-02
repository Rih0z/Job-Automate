---
name: architecture-diagram-docs
description: "アーキテクチャの概要文書と、構成図・データフロー図・フローチャート・シーケンス図・選択肢の比較図・設計の決定（ADR）の図を、読み手が図だけで仕組みを理解できる形で作る・直す・検査する。図は 1 概念 1 枚の自己完結 HTML、観点は出典つきの JSON。Use when the user asks '図にして', '構成図を作って', 'アーキテクチャを図で説明して', 'データの流れを図にして', 'フローチャートを描いて', '設計の決定を記録して', 'OSS や案を図で比べて', 'ドキュメントを整備して', 'アーキテクチャの概要文書を作って'. 使わない場面: docs の入口の index.html とタブのページ（docs-portal-html）、スライド（slide-composition-planner 等）、記事の HTML（article-html-from-json）、企画書から技術仕様書を作る（specification）、日本語の文体の点検だけ（stop-ai-slop-jp）、グラフ・チャートと、記事・報告書の文書全体の読みやすさ（readable-tech-docs）。"
allowed-tools: Read Write Edit Glob Grep Bash(python .claude/skills/architecture-diagram-docs/scripts/check_diagram_html.py *) Bash(python .claude/skills/architecture-diagram-docs/scripts/check_doc_practices.py check *) Bash(python -X utf8 -B .claude/skills/architecture-diagram-docs/scripts/test_check_diagram_html.py) Bash(python -X utf8 -B .claude/skills/architecture-diagram-docs/scripts/test_check_doc_practices.py) Bash(mktemp -d)
argument-hint: "[対象 repo のルート] [説明したい概念や問い]"
metadata:
  provenance: domain-prompt
  version: "3.1.0"
---

# architecture-diagram-docs — 図で仕組みが分かる文書を作る

観点（何を満たせば良い文書・図か）の正本は [criteria/doc-practices.json](criteria/doc-practices.json)。各観点に出典の URL と逐語の引用、判定のしかた（`check`・`ext.check_method`）、必須かどうか（`ext.must_pass`）がある。形はカタログの共通の形（best-practice-catalog/v1）で、合否は `ext.must_pass` だけで決める（`normativity` は使わない。理由は JSON の `ext.how_to_read`）。この SKILL.md は手順だけを書き、観点を重ねて書かない。手順の各段に、拠る観点の id（`technical-documentation.*`）を添える。`〜` と `・` の後ろの番号は、同じ頭を省いた id。

## 前提

- 出力は 2 経路。**既定は自己完結の HTML**（1 概念 1 枚、インライン SVG と CSS、外部から何も読まない。オフラインの配布先でも読める）。対象 repo が Markdown の Mermaid を描画する場所（GitHub 等）だけで読む文書なら Mermaid も使える（technical-documentation.doc-27 の `accTitle`・`accDescr` を必ず付ける。付けられない `mindmap` と `ishikawa` は HTML で描く）。ただし「詳しく見る資料」として指される詳細資料には Mermaid を使わない（詳細資料は docs の下に正本を置いて HTML で公開する）。両方の書式の食い違いの扱いは JSON の `ext.disagreements`。
- 検査 script は Python 3.9 以上の標準ライブラリだけで動く。観点 JSON の検査 `check_doc_practices.py` は `../_shared/scripts/best_practices_catalog.py` も使う（他の repo へ写す時は、この file も同じ相対の場所に写す。無いと exit 2 で終わる）。HTML の検査は git の追跡を見るので、対象は git の repo の中に置く。
- 読み手テストの記録（E10）の置き場の決まりがある repo は、skill フォルダの直下に `diagram-check.json` を置く（形は「設定」の節）。無ければ、git で追跡された file ならどこに置いてもよい。
- 手順 8-3 の読み手テストには Claude Code の `claude -p` を使う（Agent ツールの subagent はリポジトリの CLAUDE.md などを読み込むので、文脈を持たない読み手にならない）。分離の考え方は [review-snapshot-reader.md](../_shared/review-snapshot-reader.md)（他の repo へ写す時は、この file も同じ相対の場所に写す）。同資料の manifest は、手順 8-3 では作らず、起動文で写しの file 名を名指しして代える。`--restricted` は file のツールを作業ディレクトリの中に絞る（`claude --help`）が、読んだ file は起動の出力でも確かめる。
- subagent を起動できない環境では、別のエージェントが要る段（手順 1-4 の答えの固定、8-3 の問いへの答えの照合、8-4、8-5、「文書の組（規模の段）」の手順の 4、「観点 JSON を直す時」の引用が観点を支えるかの判定）を未完了として課題の「次の一手」に残し、起動できる環境の session が回して合格するまで、図・文書の組の結果・直した観点 JSON を確定しない。`claude -p` が使えない環境の読み手テスト（8-3）も同じ。
- 手順 8-2 の見た目の確かめにはブラウザの自動操作（Playwright 等）を使う（入れる時は `python -m pip install playwright` と `python -m playwright install chromium`。利用者に確かめてから入れる）。無い環境では、ブラウザで開いて目で確かめ、その旨を結果に書く。
- 他の頁から「詳しく見る資料」として指される詳細資料は、docs の下に正本を置いて HTML で公開し、md だけの詳細資料を新しく作らない。docs の下のどこに置くか・登録の仕方（README・目次・生成 script 等）・HTML の作り方は repo の決まりに従う。正本は readable-tech-docs の前提の同じ決まりで、直す時は `詳しく見る資料` で grep して全部を同じ変更で直す（課題の台帳の要望の記録は写しではないので数えない）。
- repo 固有の値の置き場は 2 つある。図の検査の値は skill フォルダの `diagram-check.json`（「設定」の節）、文書の段の宣言は repo の `.claude/doc-tier.json`（「文書の組（規模の段）」の節）。段の宣言を skill フォルダの外に置くのは、skill フォルダの全 file の hash でレビューの記録を管理する repo（この skill の正本の repo など）では、フォルダの中に置くと宣言のたびに記録が失効するため。

## 手順

### 1. 問いと読み手を決める（technical-documentation.doc-01・02・04・05・135）

1. 読み手を役割で書き、読み手が既に知っていることと、この文書で新しく知ることを分ける。
2. この文書（または図の page）1 つで答える問いを 1 文で書く。範囲外も書く。描き始める前に、同じ問いに答える図の HTML が既に無いかを `git grep -l "diagram-sources"` で探し、あれば新しく作らずその図を直す（technical-documentation.doc-144。同じ概念の図が 2 枚あると、片方だけが古くなる）。
3. **図ごとに「この図から判断できること」の問いを 1〜3 個、描く前に書く**。問いは設計の判断に効くもの（閾値・条件・回数・既定値・順序・どれを変えると何が変わるか）にし、「何があるか」だけの問いにしない。各 tabpanel の先頭に `ul`（class="questions"）の中の `li`（data-decision-question 属性）で置く（検査 E7）。
4. **描く前に**、作る人とは別のエージェント（Agent ツール）に、その問いの答えを source から固定させ、読み手テストの問い 2〜3 問と正答もあわせて保存する。置き場は読み手テストの記録（E10。置き場は「前提」の節）にし、図を作る前に保存する。図より先に保存したことは、記録に保存の日時を書いて示す（commit は、その repo の commit の決まりに従う。決まりが無ければ利用者が決める）。作った後に問いを決めると、図に合わせた問いになって確かめにならない。
5. 文書の種類（説明・調べもの・手順・学習）を 1 つに決める。図の page は多くが説明か調べもの。
6. 次のどれかに当たる依頼の時だけ、「文書の組（規模の段）」の節の手順で、repo に要る文書を並べる: (1)「ドキュメントを整備して」 (2)「アーキテクチャの概要文書を作って」 (3) 利用者が repo に要る文書の一覧か不足を尋ねた時。それ以外（図 1 枚の作成など）では段を使わない。段の手順で止まる・作らないのは、段による文書の一覧と頼まれていない文書だけで、頼まれた文書（例: (2) の概要文書）は手順 1〜9 で続けて作る。

### 2. 図にするか文で足りるかを決める（technical-documentation.doc-03・18）

- 図にするのは、関係（流れ・分岐・つながり・階層・時間の順・状態の移り変わり・原因と結果・選択肢の差）を示す時か、多くの情報を 1 枚にまとめる時だけ。1〜2 文で言えることは文で書く。
- 図の外に文を持つページ（概要文書・詳細資料など）は、1 画面目・節ごとの見せ方・外へ出す物を、本文を書く前に [readable-tech-docs](../readable-tech-docs/SKILL.md) の手順 1c で決める（文字の量の検査は手順 8 で当てる）。節の頭の順は「要点の 1 文 → 図 → 前提」（同 skill の手順 5。前提を説明する図は、前提の所に置く）。その skill が無い環境では、関係を伝える節の中心を図（1 概念 1 枚）にし、文を図の読み方と図に描けない条件の補足にとどめる。
- 選択肢を比べる時は、各案が足す・消す部品や線を描く。案ごとの箱を並べるだけの図は比較にならない。

### 3. 文書の骨組みを作る（technical-documentation.doc-06〜10）

- アーキテクチャの概要文書は [templates/architecture_overview.md](templates/architecture_overview.md) を写して始める。要らない章は理由を書いて省く。概要文書も「詳しく見る資料」として指されるので、雛形（md）の章立てを docs の下の HTML のページに写して作り、md の写しを別に作らない。入口を docs-portal-html で作っている repo では、概要文書は `docs/pages/` のページ（page.json）に書いて `docs/site.json` の `pages` に、1 概念 1 枚の図の HTML は `docs/` の直下に置いて `docs/site.json` の `links` に、分野・1 行の要約・状態・最後に確かめた日つきで登録する（docs の置き場の名前が違う repo では読み替える）。
- 全体像を 1 枚で先に示し、部分の図へ掘り下げる。複数の概念がある時は索引の page から概念ごとの page へリンクする。
- 冒頭に範囲・読み手・要点。見出しは中身を述べ、見出しの直後に概要の段落を置く。段落の最初の文に要点を置く。
- 文章と図のラベルの決まり（technical-documentation.doc-11〜14）: 新しい語は初出で定義し、同じものは文書と図の全体で同じ語で呼ぶ（図の箱の名前と本文の名前をそろえる）。1 文に 1 つの考え、指示語を避ける。必須と推奨を文末で書き分ける。日付で古くなる情報は時点を添える。
- 文の観点（推奨。中身は doc-practices.json）: 語と言葉づかい（technical-documentation.doc-46〜56・77・79）、文（technical-documentation.doc-57〜63・66）、段落と簡潔さ（technical-documentation.doc-64・65・78）、用語集（technical-documentation.doc-104）、読み手（technical-documentation.doc-67）、時間と書式（technical-documentation.doc-68〜71・120）、図・手順・リンク・見出し・表示の書き方（technical-documentation.doc-72〜76・89・90・92〜102・117〜119・121・122）、コードと placeholder（technical-documentation.doc-106〜116）。要素の無い文書では N/A。
- 構造と要素の観点（推奨。中身は doc-practices.json）: 文書の組み立て（technical-documentation.doc-80〜82・105）、リストと表（technical-documentation.doc-83〜88・149〜151）、例（technical-documentation.doc-91）、注記（technical-documentation.doc-103）、図の導入と参照・代替テキストの書き方・グラフの値（technical-documentation.doc-141〜143）、文書の組の整理（正本を 1 つにする・持ち主・中身の無い枠を先に作らない・1〜2 文の話題を独立させない: technical-documentation.doc-144〜147）。図の種類ごとの描き方は、technical-documentation.doc-123〜126・128〜134・137 が手順 4 の表の各行、technical-documentation.doc-127（種類を混ぜない）が手順 4 の見出し。要素の無い文書では N/A。
- 図の元（HTML/SVG・Mermaid の source）は描画結果ではなく元を版管理し、レビューと検査の対象にする（technical-documentation.doc-38）。

### 4. 図の種類を選ぶ（technical-documentation.doc-15〜17・127・140）

1 枚の図には 1 つの抽象度と範囲だけを置く。静的な構造・動き・配置は別の図にする。

| 図（HTML ではタブ 1 つ） | 何を示すか |
|---|---|
| 全体の文脈 | 利用者・外部システムと、このシステムの境界 |
| 部品の関係図 | プロセス・配置物の分かれ目と中の部品。線に通信の形 |
| データの流れ | 何がどこに入り、どの順に流れるか（番号で順序）。データフロー図と名乗る時は technical-documentation.doc-128〜131 |
| 処理の流れ（フローチャート） | 判定の分かれ道（ひし形）と行き先（四角）。technical-documentation.doc-123〜126（線の重なりと交差の doc-125 は、箱と線の図の全部に当てる） |
| 時間の流れ（シーケンス） | 誰と誰がどの順にやり取りしたか。technical-documentation.doc-133・134 |
| 状態の移り変わり（状態遷移図） | どの出来事で、どの状態からどの状態へ移るか。technical-documentation.doc-132 |
| 起動と配置 | どのプロセスがどの機械・場所で動くか |
| 実装: 判定の条件 | 判定する関数・比べる式・既定値と計算例・呼ぶ場所・強制の条件。各要素に `data-impl` |
| 実装: 時間の振る舞い | 横軸 = 時間か回数、縦軸 = 量。閾値の線と式・発動点・発動の後の量。「いつ動くか」を判断する図。technical-documentation.doc-137 |
| 決定 | 選択肢・採った案・理由・結果（良い面と悪い面）・状態。案ごとの違いが値や流れの差なら、案ごとに同じ型の小さな図を並べ、差の値を書く |

- 動きの図は代表の場面を少数だけ、骨格で描く。1 枚の図の説明に 5 項目を超える箇条が要るなら分ける。
- クラス図の段は手で描かない（IDE が出せる）。実装の段（下の 4-2 の L3）はクラス図ではなく、振る舞いの条件と値を描く。
- 閾値・回数・間隔・時刻で発動する振る舞い（圧縮・再試行・timeout・反復の上限など）を持つ概念は、「実装: 時間の振る舞い」の図を必ず置く。

### 4-2. 詳しさの段を決める（概念 → 部品 → 実装。technical-documentation.doc-136・139）

| 段 | 描く物 | 必須か |
|---|---|---|
| L1 概念 | 何のための仕組みか、誰と何がつながるか | 任意（索引と最初のタブ） |
| L2 部品 | プロセス・module・データ置き場と線（通信の形・渡すデータの型） | 部品の関係が判断に要る時 |
| L3 実装 | 実際の関数・設定名、データの型と値、分岐の実条件（式）、発動の時点・回数・間隔、`file:line@commit` | page の種類が behavior の page は必須（検査 E8） |

- page の種類を `head` 要素に `meta`（name="diagram-kind" content="behavior|decision|deployment|index"）で書く（無い・他の値は E8 で不合格）。behavior = 実装の振る舞いを示す page（部品の関係・データの流れ・判定・比較を含む）、decision = 決定だけで振る舞いを描かない page、deployment = 起動と配置だけの page、index = 索引。迷ったら behavior。実装のコードが無い図（業務の手順など）に合う種類は、今の検査に無い。種類を偽らず、E8 に通らないことを結果に書いて利用者に伝える。
- tabpanel に段を `data-level="concept|component|impl"` で書く。1 枚の svg は 1 段だけ。L3 のタブの見出しに、対応する L2 の要素名を書く。
- L3 の各要素（`g` 要素）に `data-impl="repo 相対 path:行[-行]@commit"` を付け、その中の `text` 要素に `{file 名}:{行}` を表示する（E8 が path の追跡・commit での実在・行数の範囲・表示を照合する）。L3 は判断に効く所だけを描き、描かない物は caption に書く。
- 量の無い語（近い・多い・少ない・一定・適宜・など・等）で止めず、式・値・回数・時点に置き換える。計算例は「計算例（実測ではない）」と書く（検査 W1 は警告。日本語の語だけを見る）。

### 5. 事実を集めて結びつける（technical-documentation.doc-35・36・138）

- **描く前に事実の表を作る**: 図に載せる要素ごとに「要素 → 記号（関数・設定名）→ `file:line@commit` → 値（既定値・式・計算例）→ 確かめ方」の表を作業用に作り、表に無い物を図に描かない。表は source を読んで作る（要約の文書から写すと実装の値が落ちる）。

- 図の要素ごとに根拠を持つ: 実装なら repo 相対の `{file}:{line}` と読んだ commit、他は正本の文書の repo 相対の path か URL。キャプションか出典の欄に書く。利用者名を含む絶対 path は書かない。
- HTML の `head` 要素に、引いた file の一覧を `meta`（name="diagram-sources" content="path;path@commit;..."）で置く（同期の漏れを `git grep -l diagram-sources` で拾うため）。git で追跡しない参照（clone した OSS 等）は検査に `--allow-untracked-prefix {prefix}` を付ける。
- 確かめた事実は実線、未確認・推定・想定だけ点線にし、文でも「推定」「未検証」と書く。作業ツリーに他の人の未 commit の変更がある時は `git show {commit}:{path}` で読み、どの版を描いたかを書く。
- AI が起こした図は、生成した主体と正本を page の冒頭に書く。

### 6. 描く（technical-documentation.doc-19〜30）

- HTML は [templates/concept_diagram.html](templates/concept_diagram.html) を写して始める（色の token・dark mode・タブ・矢印の marker・凡例・図ごとの問いの欄・実装の段の 2 つの panel・決定の欄・出典の欄が入っている）。雛形の値は全部「(例)」などの置き場所の値なので、事実の表の値に置き換える。
- フローチャート・データフロー図・状態遷移図・シーケンス図は、[templates/diagram_types.html](templates/diagram_types.html)（種類ごとの部品集）の該当のタブの svg を写す（前の版の雛形から作った page では、svg が使う CSS の class〈term・store・life・dot・reply など〉も写す）。図の種類を機械で確かめるため、svg に `data-diagram-type`（flowchart・dataflow・state・sequence・structure）、箱に `data-node`（svg の中で一意）と `data-role`（flowchart: start・end・process・decision・io / dataflow: external・process・store / state: initial・state・final / sequence: participant / structure は任意）、線に `data-edge`・`data-from`・`data-to`・`data-label`（表示するラベルと同じ語）、シーケンス図の線に `data-order`（1 から）を付ける。結合子は process、分岐の点・fork・join などの擬似状態は state、データフロー図のデータの中身は線の `data-label` にする。属性は見た目を変えない。属性を付けない箱と線は検査から抜けるので、描いた図と属性の対応は手順 8-2・8-3 で確かめる。
- **キャプションを先に書き**、その文を表す図を描く。キャプションは図の主張を述べる完全な文にする。
- 記法: 各図に種類と範囲（題か、題のすぐ下の副題。題を結論の文にする時は副題）・記号の意味（記号の横の文字。書けない記号は凡例。technical-documentation.doc-23）・要素の種類と短い説明と技術・一方向の矢印と具体的なラベル（「使う」だけにしない）・動きは番号。図だけで（ほぼ）読めること。
- 見やすさ: 各 `svg` 要素に空でない `title` 要素と `desc` 要素、`role="img"` と `aria-labelledby`。色だけで意味を伝えない（文字・線の型・記号を併用）。線・枠は隣の色に 3:1 以上、light と dark の両方で確かめる。図の中の文字は数語にし、説明はキャプションへ。
- 比べる対象は同じ図の型で列を揃え、対象ごとの色を page 全体で固定する。

### 7. 決定を記録する（technical-documentation.doc-31〜34）

決定ごとに 1 記録: 題と状態（提案 / 採用 / 置き換え済み。置き換えても消さず置き換え先を書く。番号を使い回さない）・背景と問題（2〜3 文）・検討した案・「採った案: X。理由: …」・結果（良い面と悪い面の両方。評価していない長所短所は書かず「未評価」）・影響する部品（部品の関係図の要素名）・決めた人と日付。

### 8. 検査する（technical-documentation.doc-40〜43）

1. 機械の検査: `python .claude/skills/architecture-diagram-docs/scripts/check_diagram_html.py {html ...} --root {repo のルート}`。E1 外部の読み込み・E2 svg の title と desc・E3 diagram-sources の実在と追跡・E4 タブの対応・E5 viewport と dark mode・E6 page の title・E7 図ごとの問い・E8 page の種類と実装の段（`data-impl` の path・commit・行数・箱への表示）・E9 雛形の置き場所の文字の残り・E10 読み手テストの記録・E11 図の種類の属性（種類の値・節点の id と role・線の行き先とラベル）・E12 フローチャートの判断の線（2 本以上・ラベルが違う）・E13 データフロー図の線の端（片方は処理）・E14 状態遷移図の開始の状態・E15 シーケンス図の順の番号（E11〜E15 は `data-diagram-type` を持つ svg だけ）、警告 W1 量の無い語・W2 diagram-sources の commit の欠け・W3 データフロー図の処理と置き場の入出力の欠け・W4 フローチャートの開始・終了の欠け。終了コードは 0 = 誤りなし（W は合否に影響しない）、1 = 要修正（引数の file が無い・UTF-8 でない時も 1 で、「NG {引数}:」の後の理由で見分ける）、2 = 引数・設定の誤り・想定外の例外（stderr に 1 行）。外れたら直して再実行する。出典をまだ書いていない下書きは `--no-sources` で E3 と実在の照合を外す（確定前には外さずに通す）。雛形そのものは `--template --no-sources` で検査する。E7〜E10 は形の必要条件で、通っても実装が読める図とは限らない（合否は 3）。図の外に文を持つページは、`python -X utf8 -B .claude/skills/readable-tech-docs/scripts/check_page_density.py {html}` も 0 にする（NG の扱いは readable-tech-docs の手順 1c。その script が無い環境では未実施と報告する）。
2. ブラウザ（Playwright 等）で開き、各タブを表示して SVG の文字のはみ出し、dark、幅 390px で page が横にはみ出さないことを確かめ、目で見る（線と箱の重なり・矢印の向き・式で測れない文字のはみ出し）。測り方は [references/browser-check.md](references/browser-check.md)。
3. 読み手テスト: 手順 1 で置いた問いを、文脈を持たない別のエージェントに、**caption を除いた図だけ**を渡して答えさせ、手順 1-4 で固定した答えと照らす。渡す物は panel ごとの screenshot（caption を隠して撮る）を基本にし、`check_diagram_html.py --dump-text {html} --root {repo}`（svg の中の文字だけを出す）は線と位置の関係を落とすので補助に限る（screenshot を撮れずに文字だけで行った時は、その旨と理由を記録に書く。その合格は、文字に答えがあることまでしか示さない）。問いの 1 つ以上は、図の式から別の条件の値を導く問いにする。読み手の起動は次のとおり。コマンドは POSIX の shell（Windows では Git Bash）で打つ前提で書いている。`claude -p` の起動は frontmatter の allowed-tools で事前承認しない（手順どおり repo の外をカレントにすると `cd {dir} && claude -p …` になり、Claude Code は `&&` の各部分を別々に照合し、作業ディレクトリの外への `cd` が許可を求めるので、事前承認は効かない。効くのは誤って repo をカレントにした単独の起動だけで、誤った起動だけを無確認で通してしまうため）。読み手が写し以外を読むことは手順では防げないので、8-3 の 4. で起動の出力を確かめ、外れた回を見つけてやり直す。
   1. 一時ディレクトリを作る: リポジトリの外（OS の一時フォルダの下など。対象の repo を親に持たない場所）に `mktemp -d` で空のディレクトリを作る。続けて `git -C {dir} rev-parse --git-dir` を打ち、「not a git repository」で失敗することを確かめる（成功したら repo の下にあるので、別の場所に作り直す。4. の cwd の比較では見つからない）。
   2. 写しを置く: 渡す物（caption を隠した screenshot と、補助の `--dump-text` の出力）と問いのファイルの写しだけを置く（正答は置かない）。写すコマンドは事前承認に入れていないので、毎回の許可で行う（置き先を誤ると repo の外の任意の場所へ写せてしまうため）。
   3. 起動する: そのディレクトリをカレントにして（Claude Code の Bash のツールでは作業ディレクトリの外へ移った `cd` が次の呼び出しに残らないので、次の 1 行で起動し、毎回の許可で行う）`cd {dir} && claude -p --restricted --safe-mode --strict-mcp-config --tools Read --no-session-persistence --output-format stream-json --verbose "{起動文}"`。起動文（変えてよいのは置いた file の名前だけ）: 「このディレクトリの questions.md と、図の写し（panel-1.png など、置いた file の名前を全部書く）だけを読む。ほかの file は読まない。各問いに、図から読めることで答える。問いが聞いていることを推測で補った所、図から分からない所は、その問いの答えの中に「推測」「分からない」と書く。問いの外で気づいた分からない所は、最後の「問いの外」の節にだけ書く。」
   4. 読み込まれた物を確かめる: 起動の出力（stream-json の init の行の tools・skills と、tool_use で読んだ file）から、読み込まれた指示を記録に書く。組み込みの skill は一覧に出ても問題にしない。次のどれかに当たる回はやり直す。
      - init の行の cwd が 1. で作ったディレクトリでない回。比べる前に両方の path を同じ形にそろえ、一致したかを記録に書く（path そのものは利用者名を含むので書かない。Windows の Git Bash では `mktemp -d` が `/tmp/…` を返し、`cygpath -w` だけでは 8.3 の短い名前になることがある〈TEMP が短い名前の時〉ので `cygpath -w -l` で長い名前にする。他の OS では `realpath` で実体の path にする。`cygpath`・`realpath` と、1. の `git -C`、下の `env` は事前承認に入れていないので、毎回の許可で行う。macOS の `/var/folders/…` は `/private/var/…` へのリンク）。`--safe-mode` では CLAUDE.md が読み込まれないので、repo の下で起動した誤りはこの cwd と、写し以外の file を読んだかでしか見つからないことがある。
      - init の行の tools が Read だけでない回。
      - 実際に打った 1 行が 3. の 1 行と違う回。違いに数えないのは、置き場所の字（`{dir}` と `"{起動文}"`）を埋めることと、出力を一時ディレクトリの外の `{out}`（repo の `.tmp/work/` などを絶対 path で指す。相対 path は `cd` の後では一時ディレクトリの中を指し、起動しないか読み手が読める場所に置かれる）に残すための `>`・`2>&1`・`| tee` だけ。オプションとその値を足した・外した・変えた回、前置きの環境変数（その shell で先に export した物を含む）、標準入力へのパイプ・`<` のリダイレクトを足した回は入る（`--add-dir`・`--append-system-prompt`・`--settings`・`CLAUDE_CONFIG_DIR=…`・`cat x |` など。読める範囲や読み手の文脈が変わる）。先に export した変数は起動の 1 行に出ないので、起動の前に同じ shell で `env | cut -d= -f1 | grep -E '^(CLAUDE|ANTHROPIC)'` を打って名前だけを見る（値は秘密を含みうるので出さない）。`CLAUDE_CONFIG_DIR` か自分で足した物があれば、外してから起動する。`CLAUDECODE` など Claude Code が自分で入れる物は数えない。この 2 つの頭を持たない名前の変数の影響は、この手順では確かめられない。
      - 起動文が、3. の起動文に置いた file の名前を書き入れた形と違う回（答えの手がかりや実装の説明を足すと、読み手が文脈を持つ）。
      - repo・利用者の CLAUDE.md や skill が読み込まれた回。
      - 写し以外の file を読んだ回。
   5. 照らす: 問いが聞いていることについて「推測」「分からない」と書いた答えは、値が合っていても外れにする（「問いの外」の節は合否に入れず所見に残す。範囲は照合役が決め、作成者は決めない。readable-tech-docs の手順 6(a)-4 と同じ）。`claude -p` が起動しない・認証に失敗する・途中で止まった回は未完了として記録し（原因の出力の 1 行を残す）、合格にしない。
   6. 一時ディレクトリを消す: 合否にかかわらず、終わったら消す。消すコマンドも事前承認に入れていないので、消す前に path が 1. で作った場所かを確かめてから、毎回の許可で行う。
   7. 記録して直す: 問い・答え・照らした結果を読み手テストの記録（E10。置き場は「前提」の節）に書き、答えられなかった所を直す。作成者自身の確認は読み手テストにならない。
   8. 記録の置き場と中身: 記録は git で追跡された file に置き（置き場の決まりがある repo はその場所。`diagram-check.json` で検査に伝える）、その repo 相対 path を page の `meta`（name="diagram-reader-check" content="…"）に書く。記録には page の file 名と全ての問いの原文、固定した答え（根拠の `file:line`）、読み手の答えの原文、渡した物、起動したコマンド（一時ディレクトリの path を `{dir}` に、出力先の path を `{out}` に戻した形）と起動文の原文、init の行の cwd が 1. のディレクトリと一致したか、起動の 1 行が 3. と一致したか（path そのものは書かない）、読み込まれた指示、判定を書く（E10 は記録の追跡と、file 名と問いの原文が記録にあることを見る）。
4. 事実の照合: 図の主張を正本（実装・文書）と照らす独立レビューを、作った人とは別のエージェントに任せる。
5. 観点の判定: `criteria/doc-practices.json` を別のエージェントに渡し、`ext.must_pass: true` の観点のうち technical-documentation.doc-01〜151 を全部判定させる（technical-documentation.doc-152〜165 は readable-tech-docs の文書にだけ当てる観点の組で、図の page と概要文書には当てない。JSON の `ext.must_pass_rule`）。返させる形は観点ごとに `{"id": "technical-documentation.doc-01", "result": "pass" | "fail" | "na", "reason", "evidence": "{file}:{line} の引用"}`（na には理由が必須）。fail が 1 つでもあれば直す。
6. 大きな図を足す・作り直す時は、図の段階で依頼者に見せて確かめてから、説明文や配置に進む。
7. 図と文書の日本語は、日本語の点検の skill がある repo ではそれで点検する。
8. 結果（検査の出力・問いと答え・判定）は、読み手テストの記録（E10。置き場は「前提」の節）に書き足し、その path を対象 repo の issue か commit message から指す。利用者には、成果物の path、検査の出力、直せていない fail を返す。

### 9. 同期を保つ（technical-documentation.doc-36・37・39・148）

- 引いた file が変わる commit で図も直す: `git grep -l "diagram-sources"` で図の HTML を一覧し、`content` に変更した file が入っている図を直す。
- 観点が変わった時、前に合格した図は、次に中身を直す時に新しい観点に合わせる。
- 見出しを変えたら、その見出しへのリンクを直す。
- 文書を移す・名前を変える・消す時は、古い path を完全な URL・path だけ・相対 path の全ての書き方で grep し、見つかった参照を同じ変更で直す。公開した site なら古い URL からの転送も同じ変更で置く。
- 使われなくなった文書は、消すか、廃止の表示と新しい情報の在りかを書いて残す。消すのに利用者の承認が要る repo では、その決まりに従う。
- script が生成する page は手で直さず、生成 script 側で図か図へのリンクを出す。

## 文書の組（規模の段）

repo に要る文書を段（T1〜T3）で決める時と、足りない文書を調べる時だけ、[references/doc-tiers.md](references/doc-tiers.md) を読む。

## 設定（diagram-check.json）

repo 固有の値だけを skill フォルダの直下の `diagram-check.json`（UTF-8）に書く。file が無ければ既定で動く。形は `"schema": "diagram-check/v1"` と、任意の `reader_check`（`path_regex`: 記録の repo 相対 path に完全一致で当てる正規表現、`relocate`: `{"template": "...{state}...{rest}...", "states": [...]}` で記録が動いた先を探す、`place_hint`: E10 の文言に出す置き場の案内）と `sources_commit`（`exempt_prefixes`: W2 で commit を求めない path の頭、`rule_hint`: W2 の文言の末尾に出す規則の名前）。未知のキー・型の誤りは exit 2 で止まる。置き場の決まりは設定にだけ書き、この SKILL.md には書かない。

## 1.x からの移行

1.x の雛形で作った page を持つ repo だけが、[references/migration-from-1x.md](references/migration-from-1x.md)（2.0.0 で増えた検査ごとに足すものと、呼び出し側の変化）を読む。

## 観点 JSON を直す時

観点か出典を足す・直す時、期限の切れた出典を取り直す時、出典の改版と URL の移転を確かめる時だけ、[references/edit-practices.md](references/edit-practices.md) を読む。「出典を足す・取り直す手順」と「採否の記録」も、そこにある。

## 試験

`python -X utf8 -B .claude/skills/architecture-diagram-docs/scripts/test_check_diagram_html.py` と `python -X utf8 -B .claude/skills/architecture-diagram-docs/scripts/test_check_doc_practices.py`（repo のルートで実行）。script を直したら両方を通す。[references/browser-check.md](references/browser-check.md) の式を直したら `python -X utf8 -B .claude/skills/architecture-diagram-docs/scripts/test_browser_check.py` を通す（Playwright と Chromium が要る。事前の許可には入れていない）。

## エラーと対処

| 症状 | 対処 |
|---|---|
| E1（外部の読み込み） | CDN・画像 file・相対 path の読み込みを消し、SVG をインラインで描く。`a` 要素の href の外部リンクは許される |
| E2 | `svg` 要素の直下に id 付きの `title` 要素・`desc` 要素を置き、`aria-labelledby` で両方を指す。飾りの svg は `aria-hidden="true"` |
| E3 | diagram-sources の path を repo 相対にし、`git add` 済みの file にする |
| E7〜E10 | [references/migration-from-1x.md](references/migration-from-1x.md) の表のとおりに足す |
| E11 | `data-diagram-type` の値・`data-node` の重複・`data-role` の値を、手順 6 の属性の決まりに合わせる。線の `data-from`・`data-to` を同じ svg の節点の id にし、`data-label` に線の意味を書く |
| E12〜E15 | 判断から 2 本以上の、ラベルの違う線を出す（E12）。データフロー図の線は片方を処理にする（E13）。状態遷移図に開始の状態（`initial`）を置く（E14）。シーケンス図の線に 1 から一意の `data-order` を付ける（E15） |
| 読み手テストで init の行の cwd が一時ディレクトリでない・写し以外の file を読んだ・repo の CLAUDE.md や skill が読み込まれた | 一時ディレクトリが対象の repo の下にあるか、repo をカレントにして起動した。`--safe-mode` では CLAUDE.md が読み込まれないので、前の 2 つでしか出ないことがある。repo の外に作り直し、写しだけを置いてやり直す（手順 8-3 の 4.） |
| W3・W4 | 流れが別の図にある・流れの断片なら、図の中かキャプションでそう書く（合否に影響しない） |
| exit 2「設定の誤り: diagram-check.json: {キー}: …」 | 設定の該当のキーを「設定」の節の形に直す |
| exit 2「引数の誤り」 | `--root` に repo のルートの directory を渡す |
| E4 | タブの `aria-controls` と `role="tabpanel"` の id を対応させる |
| E5・E6 | `meta`（name="viewport"）・`prefers-color-scheme` の CSS・`title` 要素を足す（雛形に入っている） |
| 観点 JSON の検査か `fetch` が 0 でない終了コードを返す | [references/edit-practices.md](references/edit-practices.md) の「エラーと対処」 |

## 例

- 「この repo の全体像を図で説明して」→ 手順 1 で問いと読み手を決め、別エージェントに読み手テストの問いを作らせる → 概要文書の雛形で骨組み → 全体の文脈と部品の関係図の page を作る → 手順 8 の検査 → 読み手テスト。
- 「キャッシュを入れる案と入れない案を図で比べて」→ 手順 2 で差分（足される線と箱）を決め、1 枚の比較図にする。決定の欄に採った案・理由・悪い面も書く。
- 「処理の分かれ道を見たい」→ フローチャートのタブだけの page。判定はひし形、条件はラベル。

## 制約

- 観点 JSON の逐語の検査は、取得した本文（`.tmp/doc-sources`、git に入れない）がある時だけ行う。clone した直後は構造の検査だけになる。
- 読み手テストと事実の照合は agent の判定で、機械では保証しない。
- `sources[].license` は取得時にページで見た表示で、法的な確認ではない。

## 版の履歴

- 3.1.0: 図にする条件・図の題・記号の意味・図の説明・線の交差・形の選び方の観点（technical-documentation.doc-03・22・23・72・125・159）を、新しい出典に合わせて直し、ページの文字の量と見せ方の観点 5 件（doc-161〜165。readable-tech-docs の文書に当てる）を足した。凡例が無くても記号の横に意味があればよく、凡例があっても抜けた記号があれば不合格になる。雛形 2 つの凡例と色を合わせ、手順 8 に文字の量の検査を足した（CR-200）。
- 前の版: [references/history.md](references/history.md)
