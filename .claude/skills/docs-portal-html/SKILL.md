---
name: docs-portal-html
description: "docs を、入口の index.html（全ページを 1 行の要約と状態つきで並べ、用語集のタブを持つ）と、タブ（まとめ・本文・用語解説・記録の情報）で切り替える各ページの HTML として、JSON を正本に作る。初学者向けの用語解説の全語に別エージェントの事実確認の記録を付け、説明を直すと失効させる。別の生成器が作った HTML がこの型に合うかの検査（conform）も持つ。著者の好みの型（講演の記録の HTML から一般化し、技術文書に使う）。Use when the user asks 'docs の入口の index.html を作って', 'docs をタブと用語集の形にして', 'この docs の型に合わせて', '用語解説つきの docs を JSON から作って', 'docs の index がこの型に合うか確かめて', '文書を入口に登録して', 'docs を棚卸しして', 'docs のページの名前を変えて'. 使わない場面: 記事 1 本の HTML（article-html-from-json）、アーキテクチャの図と概要文書（architecture-diagram-docs）、文章の文体の点検（stop-ai-slop-jp）、スライド。"
allowed-tools: Read Write Edit Glob Grep Bash(python -X utf8 -B .claude/skills/docs-portal-html/scripts/build_portal.py *) Bash(python -X utf8 -B .claude/skills/docs-portal-html/scripts/test_build_portal.py *) Bash(python -X utf8 -B .claude/skills/readable-tech-docs/scripts/check_page_density.py *)
argument-hint: "check {site.json の path} [--strict] [--no-subsites] | render・verify {site.json の path} [--no-subsites]（stamp・inventory・conform の引数は本文の手順を見る）"
metadata:
  provenance: author-preference
  version: "1.8.6"
---

# docs の入口とタブのページを JSON から作る

**最重要: HTML を手で直さない。** 直すのは site.json と各ページの page.json で、HTML は `scripts/build_portal.py` が作る。用語解説は AI が書くので、全語を作成者と別のエージェントが事実確認し、`stamp` で記録してから確定にする（判定は確認者が出す。記録と stamp は、書き込みのできない確認者に代わって作成者が判定のとおりに行い、判定を自分で作らない）。

型の要件（DP-01〜DP-39）の正本は `criteria/portal-pattern.json`。欄の形は `examples/site/`（site.json と 2 ページ・既存の文書へのリンク 1 行・site 全体の用語 1 語）と、分野（groups）・確かめた日（reviewed）・棚卸し（inventory）の欄を持つ `examples/site-grouped/`、資料全体の目次（toc）と下位サイト（subsites）を持つ `examples/site-toc/`（root と下位サイト `team/` の 2 つの site）を見本にする。この SKILL.md に要件の文を書き写さない（手順に要る欄の名前と conform の判定の要約だけを書く）。

## 前提

- Python 3.8 以上（標準ライブラリだけ）。下限が 3.8 なのは、試験が 3.8 で入った `shutil.copytree` の `dirs_exist_ok` を使うため。動かして確かめた版は 3.11 で、3.8 は構文だけを確かめた。コマンドの書き方（以下 `P` と略す）: `python -X utf8 -B {この skill のディレクトリ}/scripts/build_portal.py`。repo のルートから `.claude/skills/docs-portal-html/scripts/…` の形で打つ時だけ、事前の許可が効く（ほかの置き場の時と、`git show` や file を消すコマンドは、毎回の許可で行う）
- subagent を起動できない環境では、手順 A-5 の別エージェントによる事実確認を未完了として課題の「次の一手」に残し、起動できる環境の session が行う。済むまで `stamp` で記録せず、確定しない。
- 置き場: site.json の隣に page.json を置き（例 `pages/*.json`）、`output_dir`（site.json の下）に `index.html` と `{page id}.html` が平らに出る。site.json に書く相対 path は全て site.json のディレクトリが基準で、生成時に output_dir からの相対に書き換わる。例外として `toc.source` と `subsites` の要素は、site.json の外（`..` を含む `/` 区切りの相対 path）の `.json` を指せる。ただし site.json と同じ git の repo（`.git` がある所）の中に限り、`.git` が見つからない・repo の外・絶対 path・network-path・scheme 付き・`\`・`?`・`#` を含む値は INPUT ERROR path。
- 生成物を git で管理する時は、output_dir に `*.html text eol=lf` の `.gitattributes` を置く（Windows の改行の変換で verify が全部不一致になるのを防ぐ。script は repo の設定を変えない）。
- 同じ site に対して 2 つの render を同時に走らせない（片方が残りの一時ファイルを消し、もう片方が exit 3 で止まって新旧が混ざりうる）。root の render は `subsites` に載せた下位サイトにも書く（root と全下位サイトの検査を全部終えてから書き、どこかで ERROR・INPUT ERROR なら何も書かない）。root だけにするのは `--no-subsites`。連鎖は root から 1 段で、下位サイトの `subsites` はたどらない。書き込みの途中で止まった時（exit 3）は、先に書いた site だけが新しくなるので、原因を直して root で render し直す。

## 手順

**ページの形（A と B の共通）**: 1 画面目・節ごとの見せ方・外へ出す物は、本文を書く前に [readable-tech-docs](../readable-tech-docs/SKILL.md) の手順 1c で決める。render の後に、作った・直したページの HTML へ、同じ手順の検査（check_page_density.py）を当てる（NG の扱いもそこに従う）。まとめのタブに書けるのは文と箇条だけなので、結論の 1 文としてほしいことを `summary` に、それを示す図か表を本文の最初の節の頭に置く。図は SVG か画像の file にして `img` の block で、表は `table` の block で置く。細かい条件は、後ろの節か `extra_tabs` へ移す。その skill が無い環境では、結論の 1 文と図か表 1 つを先頭に置き、関係を伝える節を図か表にすることだけを守り、検査は未実施と報告する。

### A. 新しく作る

1. 書く前に、ページごとに、読み手と、そのページ 1 つで答える問いと、扱わない範囲を決め、`summary` か本文の最初の節に書く。`examples/site/` を写し、site.json（`title`・`date`・`output_dir`・`pages`、任意で `lead`・`links`・`glossary`・`exempt`・`md_link_allow`・`context_terms`・`toc`・`subsites`）と各 page.json（`id`・`title`・`status`・`summary`・`sections`・`glossary`、任意で `extra_tabs`・`sources`）を書く。入口の冒頭の案内 `lead` は `{"text": "…", "href": "…"}` の 1 件で、2 つ以上並べる時は `[{…}, {…}]` の配列にする（書いた順に出る）。生成しない既存の文書は `links` に 1 行ずつ足す（入口の一覧に並ぶ）。
2. 本文の略語（大文字 2 字以上）は、そのページの `glossary` に入れる（複数のページで使う語は site の `glossary`）。説明は 150 字以内・3 文以内。符号のような語は本文で `code` 要素に入れるか、`exempt` に理由つきで入れる。
   - ページと入口から「詳しく見る資料」として指すリンクは、docs の下に正本を持つ HTML を指し、md を指さない（DP-37。正本の決まりは readable-tech-docs の前提にあり、直す時は `詳しく見る資料` で grep して全部を同じ変更で直す）。エージェント向けの md など、人向けの詳しく見る資料でない置き場だけを site.json の `md_link_allow` に site.json から見た path の頭と理由で書く。
   - 他の資料を読まないと意味が決まらない語（基準の名前、計画の段や波の番号など）は、その場で 1 文で言い換えるか用語解説に入れ、番号だけの参照には直後に括弧で短い題名を添える（例: 「段 5（試験を足す）」）。repo で決めた語は site.json の `context_terms` に書くと check が見る（DP-38）。
   - 本文に引用した英語など、別の言語の文か句は `<span lang="en">…</span>` で囲む（読み上げソフトがその言語で読む）。固有名詞と専門の語には付けない。書けるのは p・note の `html`、ul・ol の `items`、表のセルだけで、要約・見出し・用語解説は文字だけの欄なので書けない。`span` に書ける属性は `lang` だけ。
3. `P check {site.json}` を ERROR 0 にする（終了コード 0）。WARN の「事実確認の記録が無い」は手順 5 で消える。
4. `P render {site.json}`。出力先に、同じ名前の手書きの HTML（生成物の注記が無いもの）があると 2 で止まる。手書きの文書を置き換える時は、利用者が先にそのファイルを移すか消す。
5. `P check {site.json} --strict` の WARN に「記録が無い」「失効」と出た語を、別エージェントに事実確認してもらう。渡すのは page.json（と site.json）の path と、`criteria/portal-pattern.json` の DP-20・DP-23 だけ。確認者は語ごとの判定と根拠、本文の中で用語解説に足りない語を返す。作成者はそれを判定のとおりに、commit する記録のページ（例 `docs/pages/glossary-review.json` の節）に書き、可の語だけを `P stamp {site.json} --page {id} --term {語} --by {役割名} --at {YYYY-MM-DD} --evidence {記録の site.json からの相対 path}`（site 全体の語は `--site`）で 1 語ずつ記録する。`--all-terms` は、その回にページ（`--site` なら site）の全語を確認してもらった時だけ使う。不可の語は説明を直して確認を頼み直す。`--by` に個人名・メールアドレスを書かない。
6. `P check {site.json} --strict` が 0、`P render {site.json}`、`P verify {site.json}` が 0 になり、ページの形の検査を通したら確定。`--strict` を 1 にする残りの WARN は次のとおり直す。
   - DP-23「記録だけ残っている語」: `glossary_checks` からその語の記録を消す（ページの語は page.json、site の語は site.json）。
   - DP-23「用語の説明がページで割れている」: 正しい説明 1 つに揃える（複数のページで使う語なら site の `glossary` に移す）。説明を変えた語は手順 5 の確認をやり直す。
   - DP-34「中身の無い分野」: その分野を `groups` から外すか、属する文書を登録する。
   - DP-37・DP-38 は手順 2、DP-39 は手順 7 のとおりに直す。
7. 全ページの冒頭に資料全体の目次を出す時は、root の site.json に `"toc": {"source": "site.json"}` と `"subsites": [{下位の site.json への相対 path}]` を、各下位の site.json に `"toc": {"source": {root の site.json への相対 path}}` を書き、下位のページを root の `links` に登録する（無いと下位の check が DP-39 の WARN）。check・render・verify は root に掛ければ下位にも続けて掛かる。目次の nav の中は DP-37・DP-38 の照合から外す（同じ行は元の site の入口で照らす）。

### 実装と説明の文書の対応の一覧を出す（任意）

対応表（`schema` が `doc-coverage/v1` の JSON。実装のパスごとに reflected・pending・agent-doc・exempt と、説明している場所か理由を持つ）がある時、page.json の block に `{"type": "doc_coverage", "source": "{site.json からの相対 path}.json"}` を書くと、状態ごとの件数と一覧を render の時に作る。`source` だけは site.json の上の階も指せるが、同じ repo（`.git` がある所。無ければ site.json の 1 つ上）の中に限る。対応表を直したら render し直す（忘れると verify がその page を ERROR にする）。受ける形と出す物は DP-36。

### B. 直す

ページが説明している実装や手順を変えた時は、同じ変更で page.json も直す。page.json を直して `P check {site.json}` → `P render {site.json}` → ページの形の検査。説明を直した語は記録が失効するので、手順 A-5 の確認をやり直す。`P verify {site.json}` が 1 の時は HTML が手で直されたか作り直していない。手で直した内容は JSON に移してから render し直す。root の一覧（links・ページの題名・groups）を直した時は、下位サイトの目次も古くなるので、`--no-subsites` を付けずに root で render し直す。

### C. 文書を足す・片付ける（入口で一元管理する）

入口に載っていない文書は正式な文書として扱わない。site.json に `groups`（分野。並びが読む順）と `inventory`（棚卸しの置き場）を書いておく。

1. 文書を作る前に、入口の一覧で同じ目的の文書を探す。あれば、その文書に節を足す。
2. 新しく作ったら、同じ変更で site.json の `links`（生成するならページ）に、`group`・1 行の要約・状態・`reviewed`（最後に内容を確かめた日）つきで登録する。新しい語は手順 A-5 の確認を受け、手順 A-6 のとおり check（`--strict`）・render・verify を通してから、JSON と生成した HTML を同じ変更に入れる。新しい下位サイトを作ったら、root の `subsites` に載せ、下位の site.json に `toc` を書く（載せた下位に `toc` が無いと root の check が DP-39 の ERROR。同じ下位を 2 回書くことと、下位の output_dir が root か他の下位と同じことも ERROR）。内容を確かめたら、中身を変えなくても `reviewed` を書き直す。
3. 課題を終えた時と引継ぎの資料を作る前に `P inventory {site.json}` を回す。候補は 4 種類（leftover 作業の残りの名前・unlisted 入口に載らない文書・missing リンク先が無い行・stale 確かめた日が `stale_days` より古いか無い）。検査は何も消さない。
4. 候補は完了報告に一覧で載せる（0 件なら「棚卸し 0 件」と 1 行書く）。
   - 入口に載せる・`ignore` に理由つきで足す（人が読む文書でない置き場。`ignore` が効くのは unlisted だけで、leftover・missing・stale は消えない）・`reviewed` を書き直す、は作業者が決めて行い、報告に書く。
   - 消す・移す・まとめるは破壊的な操作なので利用者の判断の項目にし、確認が無ければ何も消さない（既定は残す）。ページの中の古い記録を消すのも利用者の依頼か承認の後で、消す直前の commit を `git show {commit}:{path}` で読めると確かめ、そのコマンドをページに書く。
   - 例外: 自分の変更で名前を変えたか消したページの古い生成物（render の DP-31 の WARN に出る、生成物の注記を持つ HTML）は、作業者が同じ変更で消す。正本の JSON か git の版から作り直せ・戻せるので破壊的・不可逆な操作に当たらず、消さないと verify が ERROR のまま進めないため。
5. ページの名前を変えるのは作業者が行い、消す・移すのは利用者の承認の後に行う。
   - 名前を変える時は page.json の `id`（出力の HTML の名前を決める）とファイル名と site.json の `pages` を一緒に変える。
   - 古い名前（`{id}.html`・`pages/{id}.json`・節の見出し）をリポジトリ全体で grep し（入口の links と lead・各ページの href と用語の記録の evidence・プロジェクトの指示文書・skill の参照を含む）、同じ変更で全部張り替える。ページを消す時は `pages/{id}.json` も消す（pages に登録し忘れた page.json と、pages から外した page.json の残りは、inventory の既定の拡張子〈.md・.html〉では見つからない。site.json の `inventory.extensions` に `.json` も書くと unlisted に出る。その時は site.json 自身を `ignore` に理由つきで入れる）。
   - `P check {site.json} --strict` → `P render {site.json}` の順に行う。render の「古い生成物（消すのは人）」は、生成器が消さないという意味で、誰が消すかは手順 C の 4 による。
   - 最後に `P verify {site.json}` を 0 にし、`P inventory {site.json}` で自分の変更で出た候補を 0 にする（それ以外の候補は手順 C の 4 のとおり報告に載せる）。

inventory の日付は `--today YYYY-MM-DD` で固定できる（試験と、記録を再現する時に使う。省くと今日）。

`inventory` の終了コード 1 は、「check の ERROR で候補を出していない」（最後の行が `ERROR n / WARN m`）と「候補がある」（最後の行が `CANDIDATE n`）の両方に使う。区別は最後の行で行う。

### D. 別の生成器を持つ repo の docs を型に合わせる

生成器を持つ repo では、その repo の生成器を直し、出力に `P conform {index.html} --kind index`・`P conform {page.html} --kind page` を当てて 0 にする。conform は日本語のラベルでなく、固定の id と data 属性で判定する（タブ `a[data-portal-tab]` の href が `#tab-summary`・`#tab-body`・`#tab-glossary`・`#tab-info`〈入口は `#tab-list`・`#tab-glossary`〉の順、パネルは見出しを持つ `section[data-portal-panel]`、静的な HTML に role を書かず script が付ける、入口の表は `table[data-portal="page-list"]` の `th[data-col]` が page・summary・status の順、暗色と印刷の CSS、外部の資源を読まない）。conform が見ないキーボードの決まり（DP-14・DP-30）は、ブラウザで確かめる。CSS から外を読む書き方で見るのは `@import` と `url(…)` だけで、`image-set("…")`・`src("…")` のように url( を使わない書き方は見ない。HTML の要素で見るのは `script`・stylesheet の `link`・`img`・`source` だけで、`iframe`・`video`・`link rel="preload"`・SVG の `image` などは見ない。別の生成器の出力は、`image-set(`・`src(` と、これらの要素を grep して確かめる。`--require-toc` を付けると、資料全体の目次（`nav[data-portal="doc-toc"]` が body の最初の要素で、summary 要素を持つ）も求める（DP-39）。

## 制約

- DP-37・DP-38 は、今の検査が ERROR 0 の時に、render と同じ関数で HTML を記憶の中に作って照らす（check は何も書かない。render と同じくらい時間がかかる）。照らすのは読み手に見える文字と img の alt、a の href と img の src。CSS・JS・注記と、他の属性は見ない。
- 解いて照らす表記: JSON の escape、HTML の文字参照、前後と途中の空白・制御文字（リンク）、`\` と `/`、`?` と `#` の後ろ、`./` と途中の `..`、拡張子 `.md` の大文字と小文字、http(s) の URL（host を含む全体）、全角の英数字と空白（NFKC）、語の大文字と小文字、連続した空白。解かない表記: percent-encoding（`x%2Emd`）、`.markdown` などの別の拡張子、語の一覧に無い書き方（「第 5 段」）、base64 などの符号化。リンク先の中身は開かないので、転送のページを経て md に着くリンクは見ない。
- `md_link_allow` に人向けの文書の置き場を書けば WARN は消える。prefix に `?` と `#` は使えない（照合は `?`・`#` の前だけを比べるので、書くと check が ERROR にする）。prefix はエージェント向けか入口として md のまま置く決まりの所だけにし、reason に根拠を書く（機械では照らさない）。見本の 3 つの md（`examples/site` の contacts・rules と `examples/site-grouped` の policy）は、決まりの前からある人向けの文書の例で、DP-37 の WARN が出るのが見本の期待（直し方は HTML にすること。allow で外さない）。
- DP-38 の誤検出: 前の文で言い換えた番号、別の語の一部に当たる物（「電波 5」に「波」）、大文字で始まる英語の語（「Phase In」）、題名の前に空白を置いた「段 5 （…）」、そのページの中で定義した番号、生成器の固定の文。直し方は、題名を直後に添えるか用語解説に入れる。見逃し: 直後の括弧が題名でない場合（「段 5（済み）」も通る）。同じ文が複数の出力に描かれる時（ページの題名とまとめは入口にも出る）は出力ごとに 1 行。
- 用語解説との一致は、NFKC と casefold の後に空白を除いて比べる。語の照合は大文字と小文字を区別しない。英字と日本語では同じ結果で、違いが出るのは ß のような一部の字だけ。
- 横に送る枠（表・コード）は、はみ出している時だけ JS が Tab で入れるようにする（フォーカス中に収まった枠は、フォーカスが離れてから外す）。JS が動かない環境では、枠に Tab で入れるかはブラウザの既定しだい。
- インラインの欄に HTML のコメント（`<!-- … -->`）は書けない（DP-33 の ERROR）。閉じていない `<!--` は、Python の版によって ERROR になるか、文字としてそのまま画面に出る。
- `pages` などの path は、symlink とジャンクションを解いた先の場所で判定する。site.json の下に見えても、解いた先が外なら INPUT ERROR path（外を指せる `toc.source`・`subsites`・対応表の `source` は、それぞれの範囲で見る）。
- OS が path として受け付けない値（Windows の `nul` など）は `INPUT ERROR path`（終了コード 2）で止まる。
- 出力の行（ERROR・WARN・INPUT ERROR・stamp の「記録」）に入る値の改行・制御文字・行の区切り（U+2028 など）・見えない書式の文字は `\x0a`・`\x1b`・`\u2028` の形で出す（貼り付けた文などで偽の行や端末の制御が出ないように）。
- `md_link_allow` の path は大文字と小文字を区別する。output_dir を入れ子にした site で、href と output_dir の綴りの大文字と小文字が違うと（`Docs/x.md` と `docs`）、Windows と POSIX で結果が割れうる。同じ綴りで書く。
- `inventory` の `ignore` は大文字と小文字を区別する。Windows のように区別しない file system では、綴りの違う `roots` と `ignore` を実物の名前にそろえてからも照らす。そろえるのは `*`・`?`・`[` を含む階より前だけ。

## 終了コード

0 成功／1 内容の不合格（check の ERROR、`--strict` の WARN、verify の不一致、conform の不合格）／2 入力と使い方の誤り（stderr は `INPUT ERROR {種類}: …`。種類は args・missing・json・size・path・overwrite・stamp・inventory）／3 想定外の例外（`INTERNAL ERROR: …`。何も書かないか、置き換え済みのファイルだけが残る）。出力の path は site.json からの相対で、絶対 path・ホームのディレクトリは伏せる（conform は site.json を持たないので、引数の path をそのまま出し、ホームだけを `~` にする。Windows の 8.3 の短い名前で渡したホームの下の path も `~` にする）。

## 試験

`python -X utf8 -B {この skill のディレクトリ}/scripts/test_build_portal.py`（全件の通過を条件にする。生成した JS を動かす試験は node が、クリックを実際のブラウザで見る試験は Playwright の chromium がある時だけ動き、無ければ skip になる。check・render・verify・stamp・conform・inventory と、分野の描画、資料全体の目次と下位サイトの連鎖、型の要件の JSON の check の名前）。見た目（暗色・印刷・狭い画面）とキーボード操作は、見本（`examples/`）を skill の外の一時ディレクトリに写して render し、ブラウザで確かめる（その場で render すると生成物が skill の中に残り、レビューの記録が失効する。`site-toc` は `.git` のある所に写す）。

生成器の HTML・CSS・JS を変えた時は、見本を開いて `.claude/skills/_shared/best-practices/general/web-accessibility.json` の全項目の `check` を確かめ、項目 ID ごとに合格・不合格・未確認・該当なし（理由つき）を報告に書く。このファイルが無い環境では、全項目を未確認と報告する。項目は WCAG 2.2 の一部なので、全部が合格でも「WCAG 2.2 に合う」と書かず、確かめた項目の ID を書く。

## 例

ユーザー「この docs の書き方の型で、手順書を 3 本まとめた入口を作って」 → 手順 A で site.json と 3 つの page.json を書き、check → render → check --strict の WARN に出た語を別エージェントが確認 → 可の語だけを --term で stamp → render し直す → check --strict → verify → ページの形の検査。報告に出力の index.html の path と、確認済の語の数を書く。
