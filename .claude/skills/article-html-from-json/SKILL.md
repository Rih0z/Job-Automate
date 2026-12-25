---
name: article-html-from-json
description: "記事の HTML を、構造化した article.json を正本にして決定的に生成する。HTML は直接直さず、修正の依頼は指摘台帳（fix-ledger.json）に原文で記録して JSON に反映し、全件を反映してから再生成する。新しい台帳では文章の検査・本質（essence.json）の検査・関連記事への本文リンクを生成の関門にし、本文の {{article:N}} と関連記事の一覧は記事の登録簿の JSON から作る。変換器・JSON の形・台帳の書式・試験を同梱（Python 標準ライブラリのみ）。Use when the user asks 'HTML を JSON から作って', '記事の HTML を JSON で管理したい', '修正指示を台帳に記録して反映して', 'HTML を直接直さずに直して', '指摘を全部反映してから HTML を作り直して', '記事 HTML の正本を JSON にして'. 使わない場面: スライドの作成（slide-composition-planner など）、ブログ記事の採点（review-blog）、HTML 以外の文書形式への変換、複数ページの docs（入口の index・タブ・用語の確認の記録。docs-portal-html を使う）。"
allowed-tools: Read Write Edit Glob Grep Bash(python -X utf8 -B .claude/skills/article-html-from-json/scripts/render_article.py *) Bash(python -X utf8 -B .claude/skills/article-html-from-json/scripts/test_render_article.py *)
argument-hint: "<article.json の絶対パス（無ければ作る記事フォルダ）> [render | check | verify | init-ledger | compare]"
metadata:
  provenance: domain-prompt
  version: "1.1.1"
---

# 記事 HTML を JSON から作る（指摘台帳つき）

**最重要: HTML を直接編集しない。** 直すのは常に `article.json` で、HTML は `scripts/render_article.py` が作る。依頼された修正は、受けた時点で `fix-ledger.json` に依頼者の原文のまま記録し、依頼者が「指示は以上」と示すまで HTML を作り直さない。

ブロックの種類・インライン HTML の許可タグ・台帳の項目と関門の旗・記事の登録簿の形と選び方・再生成を止める条件の正本は `criteria/article-schema.json`。この SKILL.md に同じ内容を重ねて書かない。形の見本は `examples/`（旗の無い既存の台帳の見本 `article.example.json`・`fix-ledger.json`・`partials/` と、関門の旗・登録簿・本質を持つ見本 `series/` と登録簿 `articles-index.json`）。

## 前提

- Python 3.8 以上（標準ライブラリだけで動く）。Windows では `python -X utf8` で実行する（日本語の出力で落ちないため）。`-B` を付けると `__pycache__` を作らない。
- 記事フォルダの構成: `article.json`（正本）・`fix-ledger.json`（台帳）・`essence.json`（伝えたいことと事実の根拠。新しい台帳では必須）・`partials/<名前>.html`（組織の定型文など、逐語で差し込む部品。任意）・出力 HTML（`meta.output`）。
- 新しい台帳の関門は同じ repo の隣の skill の script を使う: 文章の検査は `../stop-ai-slop-jp/scripts/check_concision.py`、本質の検査は `../readable-tech-docs/scripts/check_essence.py`（essence.json の雛形は `../readable-tech-docs/templates/essence.json`）。skill を別の場所へ移す時はこの 2 つも同じ並びに置く。無いと関門は止まる側に倒れる（「検査を実行できない」）。
- コマンドの書き方（以下 `R` と略す）: `python -X utf8 -B .claude/skills/article-html-from-json/scripts/render_article.py`（リポジトリの root で実行する。skill を別の場所に置いた時は、その skill のディレクトリの `scripts/render_article.py` に読み替える）

## 手順

### A. 新しい記事を作る

1. 原稿（Markdown など）から `article.json` を書く。形は `criteria/article-schema.json` と `examples/article.example.json` に合わせる。全ブロックに固定の `bid` を付ける。組織や案件で決まった定型文は本文に書き写さず、`partials/` に置いて `include` ブロックで差し込む。
2. `R init-ledger <article.json>` で台帳を作る（最初の記録は `draft`。最初の render までは執筆中として、変更と台帳の照合をしない）。台帳は 4 つの関門の旗（`skill_reflection_required`・`writing_gate`・`essence_required`・`related_links_required`）を持ち、作った時点の旗を記録（`renders[].gates`）に残す。記録にある旗は false にしたり消したりできない。
3. 本文より先に `essence.json` を書く（読み手・持ち帰る 1 文・概念と置き場所・事実の根拠。書き方は readable-tech-docs）。要約にあたるブロックがあれば、その bid を `meta.summary_bids` に書く（essence.json の場所 `summary` はそのブロックを読む）。
4. `R check <article.json>` が終了コード 0 になるまで JSON と essence.json を直す。check は形・台帳に加えて、関門（本質の誤り・文章の指摘・記事リンクと関連記事）を全部出す。文章の指摘は直すのが原則で、引用の原文など直さない指摘だけ台帳の `writing_waivers` に `{rule, contains, reason}` で書く（contains は指摘の断片の一部 8 字以上で、ちょうど 1 件に当たるように）。
5. `R render <article.json>` で `meta.output` に HTML を書く。終了コード 0 と「生成 …」の行を確認する。
6. 必要なら HTML をブラウザで開いて見た目を確認する。気になる点も HTML ではなく JSON を直す。

### B. 修正の依頼を受けた（本体）

1. 依頼を受けたら、`fix-ledger.json` の `fixes` に追記する: `id`（`F-001` から連番）・`received`（日付）・`request`（**原文のまま**。要約・言い換えをしない。1 つの発言に複数の依頼があれば、発言の順に分けて、それぞれに連番を振る）・`status: "open"`。
2. `article.json` を直す。同じ種類の箇所が他にもあれば全部直す。新しい台帳では、直した後に essence.json の概念を見直し、`reviewed_through` を最後の指摘の id にする（見直していない指摘があると本質の関門が止める）。
3. 台帳を更新する: 直したら `status: "applied"`・`targets`（直したブロックの bid を全部）・`change`（何をどう変えたか）・`applied`（日付）・`source_sync`（JSON 以外に同じ本文を持つ原稿があり、そちらにも反映したら `done`、無ければ `not-needed`）・`skill_reflection`（新しい台帳では必須。同じ誤りを防ぐ決まりを先に skill や検査に入れ、その場所を書く。決まりにしない時は理由を 1 文。その場で直すだけの修正を残さない）。直さないと決めたら `status: "rejected"` と `reason`。
4. 依頼者が「指示は以上」と示すまで 1〜3 を繰り返す。その間は render しない。
5. `R check <article.json>` → `R render <article.json>`。
6. 依頼者に、反映した指摘の id と、出力 HTML のパスを伝える。

render は次の時に止まる（理由は stderr）。止まったら JSON か台帳の記録を正しく直す。台帳の記録を事実と違う内容に書き換えて通すことはしない。

- 台帳が無い / `open` が残る / `applied` に必要な項目が無い / `rejected` に理由が無い
- `targets` の bid が存在しない / applied にしたのに targets のブロックが変わっていない
- 台帳に書かれていない変更がある（前回の記録から変わったブロックが、どの指摘の targets にも入っていない）
- 関門の旗が立った台帳で: 文章の指摘が waiver の外に残る / essence.json が無いか本文と合わない / 関連記事への本文リンクが無い（下の E）。記録にある旗が true でない
- 旗に関わらず: `{{article:N}}` が解決できない / 本文に登録簿の記事の URL を直書き / 関連記事を選べない

### C. 手で直された疑いがある・作り直しを忘れていないか確かめる

- `R verify <article.json>`: JSON から作り直した結果と、今の HTML がバイト単位で同じか。違えば終了コード 1。同じ時も、関門の誤りが残れば終了コード 1。手で直した HTML の変更は、内容を article.json と台帳に移してから render し直す。登録簿（題・url・pv）を更新した後も、関連記事と記事リンクが変わるので render し直す。年は台帳の最後の記録の年を使う（`--year` で上書き可）。
- `R compare <a.html> <b.html>`: 空白の差を無視して比べる（既存の HTML を JSON に移した時の確認など）。

### D. 既に HTML だけがある記事を移す

変換器は HTML の取り込みを持たない（HTML の書き方が記事ごとに違うため）。次の順で移す（render は `--out` の時も台帳を検査し、`init-ledger` は出力 HTML が既にあると拒否するため、この順でないと止まる）。

1. HTML を読み、同じ内容の `article.json` を手で書く（`meta.output` は元の HTML の名前）。
2. 元の HTML を別名に退避する（例 `<元>.orig.html`）。
3. `R init-ledger <article.json>` で台帳を作る（最初の記録は `draft`。最初の render までは変更を照合しない）。
4. `R render <article.json> --out <別名>.html` で試し出力し（台帳に記録しない）、`R compare <元>.orig.html <別名>.html` で差を確かめる。差が意図どおりになるまで JSON を直す。
5. `R render <article.json>` で `meta.output` に書く。この記録が以後の基準になり、以後の JSON の変更はすべて台帳の指摘が要る。退避した元の HTML は差を確かめた後に人が消す。

init-ledger の台帳は関門を持つので、移した記事でも 4 の試し出力の前に essence.json を置き、文章の指摘を直す（直さない指摘は waiver）。

### E. 別の記事へ案内する（記事の登録簿）

複数の記事を出す時は、記事の一覧を登録簿の JSON（形は `criteria/article-schema.json` の `article_index`、見本は `examples/articles-index.json`）に置き、記事から `meta.articles_index` に相対パスで指す（置き場所はプロジェクトで決める。この skill は場所を決めない）。

1. 本文で、前の記事が詳しく扱う話題に触れたら、その段落の中に `{{article:N}}`（N = 登録簿の id）と書く。render が `<a href="url">題</a>` に置き換える。URL と題を本文に書き写さない（直書きは止まる）。置けるのは段落・箇条・表のセル・注記などの見える文字の中だけで、見出し・属性・既存のリンクの中・raw_html・画像・コードには置かない（止まる）。
2. 記事の末尾の一覧は `{"type": "related_articles", "select": "auto"}` と書き、一覧を手で書かない。render が登録簿の genre・pv・date・pinned_related_ids から「関連記事」（自記事と同じ genre を PV 順。pin を先に）と「人気記事」（残りを PV 順）を選ぶ。見出し・上限・保証する genre・全記事のリンクは登録簿の `selection` に書き、記事ごとに変える時だけブロックに書く（`null` でその項目を使わない）。
3. 登録簿に載せた記事は `meta.self_id` を書く（自記事を一覧から外し、自記事へのリンクを止める）。登録前の下書きはブロックに `genre` を書く。url が空の記事（公開前）は選ばれず、リンクもできない。
4. 新しい台帳（`related_links_required` が true）で `meta.articles_index` のある記事は、関連記事の群に選ばれた記事のどれかへ本文から `{{article:N}}` で案内しないと止まる（人気記事・参考文献・用語解説の中のリンクは数えない）。題材の合う記事が本当に無い時だけ、台帳の `related_links_waiver` に `{"reason": "…"}`（15 字以上）を書く。リンクを足したら waiver は消す（残すと止まる）。

## 出力（render の HTML）

- `meta.template` が `fragment`（既定）なら本文だけ、`page` なら `<!doctype html>` から始まる 1 ページ。
- 表は `<table><thead>`、コードは `<pre><code class="language-…">`、Q&A は `<dl class="qa">`、用語解説は `<dl class="glossary">`、注記は `<p class="note">`。外部リンクには `target="_blank" rel="noopener"` を付ける。
- 用語解説があると、それより前の本文で用語の全出現を `#term-N` へのリンクにする（見出し・コード・既存リンク・表の見出しセル・`include` の中は除く）。`meta.glossary_links: false` で止められる。
- `include` の HTML は逐語で差し込む。例外は `{{YEAR}}` を生成時の西暦にすることだけ。
- `related_articles` は `<section class="related-articles">` に見出し（`labels.related`、既定「ほかの記事」・目次に載る）と群ごとの `<h3>` と `<ul>` を出す。紹介文（blurb）があれば題の下に出す。
- 同じ JSON・同じ partials・同じ登録簿（`meta.articles_index` がある時）・同じ年なら、出力は同じバイト列。

## 試験

`python -X utf8 -B .claude/skills/article-html-from-json/scripts/test_render_article.py`（各ブロックの出力・目次・用語リンク・検査・台帳ゲート・関門の旗・文章と本質の関門・登録簿と関連記事の選定・記事リンク・verify・compare・同梱の 2 つの見本）。

## エラーと対処

| 症状 | 原因 | 対処 |
|---|---|---|
| `fix-ledger.json が無い` | 台帳を作っていない | 新規なら `init-ledger`。出力 HTML が既にある記事では init-ledger は拒否される（台帳を作り直してゲートを避けられないように）。台帳を失った時は依頼者に確認し、D の手順で作り直す |
| `許可外のタグ` / `許可外の属性` | インライン HTML に許可外の要素 | 対応するブロック type を使う（表なら `table` など）。どうしても表せない要素だけ `raw_html` |
| `台帳の指摘に紐づかない変更がある` | 台帳に書かずに JSON を直した | その変更を指摘として台帳に記録し、targets に入れる |
| `applied だが targets のブロックが…変わっていない` | targets の bid の書き間違い、または直し忘れ | 実際に直したブロックの bid を書く |
| `include …: partials に … が無い` | 部品ファイルが無い | `partials/<名前>.html` を置く（`meta.partials_dir` で場所を変えられる） |
| `文章の検査（stop-ai-slop-jp）: <id> …` | 新しい台帳で、本文か題に文章の指摘がある | 指摘の直し方に従って JSON を直す。引用の原文など直さない指摘だけ `writing_waivers` に書く |
| `writing_waivers の項目が当たる指摘が N 件` | waiver の contains が当たらない・2 件以上に当たる | 1 件だけに当たる断片を書く。直して当たらなくなった古い項目は消す |
| `本質の検査（essence.json）: essence.json が無い` | 新しい台帳で essence.json を置いていない | 雛形（`../readable-tech-docs/templates/essence.json`）から書く |
| `本質の検査（essence.json）: 本質の見直しが済んでいない指摘` | 指摘を反映した後に essence.json を見直していない | 概念を見直して `reviewed_through` を最後の指摘の id にする |
| `… を検査できない（../… が要る）` | 隣の skill（stop-ai-slop-jp・readable-tech-docs）が無い・essence.json が壊れている | 前提の 2 つの skill を同じ並びに置く。JSON の形を直す |
| `関門の旗 … が true でない` | 記録にある関門の旗を消した・false にした | 旗を true に戻す（関門は台帳の書き換えで外せない） |
| `{{article:N}}: 登録簿に無いか url が空` / `自記事へのリンク` | 登録簿に無い・公開前の記事・自記事を指した | 正しい id を書く。公開前の記事は公開して url を登録簿に入れてからリンクする |
| `… は登録簿の id N の記事。… {{article:N}} で書く` | 本文に登録簿の記事の URL を直書きした | `{{article:N}}` に書き換える（参考文献の中の URL は対象外） |
| `{{article:N}} は見える本文の文字の中にだけ書く` | 属性・既存のリンクの中・raw_html・画像・コードに `{{article:N}}` を書いた | 段落・箇条・表のセルなどの文字の中へ移す |
| `href の scheme … は使えない` / `url は http・https だけ` | `javascript:` などの scheme（タブ・改行を混ぜた形も含む） | http・https（インラインは mailto・相対も可）の URL にする |
| `raw_html の <…> は使えない` / `… の属性 … は使えない` / `… の scheme … は使えない` | raw_html に iframe・style などのタグ・イベントの属性・`javascript:` などの URL がある | タグ・属性を消す（見た目は記事の CSS で付ける）。URL は http・https・mailto・相対（img は `data:image/` も可）にする |
| `… は Python とブラウザで読み方が違いうる書き方` | タグの中に NBSP・全角空白を入れた・属性の値に `<` `>`・閉じタグに属性・CDATA・宣言・閉じていないタグ・文字の `<`・コメントに `<` `>` | 示された文字の位置を直す。空白は半角に、属性の値は引用符で囲む、文字の `<` は `&lt;` と書く |
| `meta.lang は言語の札` / `items[N].id が不正` | lang・references の id に記号を入れた | `ja`・`en-US` の形、英字で始まる英数字・`_`・`-` にする |
| `関連記事に選ばれた記事が本文に 1 本もリンクされていない` | 新しい台帳で、関連記事の群の記事への本文リンクが無い | 内容の合う段落に `{{article:N}}` を置く。題材の合う記事が無い時だけ `related_links_waiver` |
| `related_heading と related_max が無い` / `自記事の genre が分からない` | 登録簿の selection にもブロックにも選び方が無い / 登録前の下書きで genre が無い | 登録簿の `selection` に書く / `meta.self_id` か、ブロックの `genre` を書く |
| `UnicodeEncodeError` | Windows で `-X utf8` を付けていない | `python -X utf8` で実行する |

## 例

- 「この記事の HTML を JSON で管理したい」→ D の手順で `article.json` と台帳を作り、試し出力と compare で差を報告する。
- 「表の 2 行目の数字を直して。あと見出しを短く」→ 台帳に 2 件（原文のまま）追記 → JSON を直す → applied → 依頼者の「以上です」を待って render。
- 「HTML の誤字だけ直接直しておいて」→ HTML は直さず、同じ手順で JSON と台帳に反映して render する旨を伝えて進める。

## 制約

- 変換器が検査するのは形（タグ・台帳・アンカー・絵文字・記事リンク）と、新しい台帳での機械で見つかる文章の指摘・essence.json との突き合わせまで。主張が正しいか・意味が伝わるかは検査しない。内容の点検は別のレビュー（例: review-blog、readable-tech-docs の読み手テスト）で行う。
- 関門は台帳の記録（`renders[].gates`）に残った旗で掛かる。記録の無い台帳（1.0.x の init-ledger で作った台帳）には、作った日に関わらず新しい関門を課さない。新しい関門を掛けたい既存の記事は、旗を true にして次の render で記録に残す。記録をすべて書き換えれば外せてしまうので、台帳は事実のとおりに書く。
- 信頼の境界: 入力（article.json・登録簿・partials・essence.json）は書き手が管理する file として扱う。出力は公開する記事なので、読む人に害の出る値は止める: インラインの href は http・https・mailto・相対だけ（ブラウザと同じくタブ・改行・前後の制御文字を除いて読む）、登録簿の url と all_link は http・https だけ、`<script` は不可。インライン・raw_html・meta.labels は、検査の前に Python とブラウザが字句を同じに読む厳密な書き方で全部を読めるかを確かめ、読めない所があれば止める（字句の読み方を揃える検査で、要素の入れ子の組み立て方の差は raw_html の個別の規則で受ける）（タグの中の空白は半角空白・タブ・改行だけ、引用符の無い属性の値に空白類を入れない、属性の値に `<` `>` を書かない（`&lt;` `&gt;`）、閉じタグに属性を書かない、宣言・CDATA・閉じていないタグ・`<` `>` を含むコメントは不可、文字の `<` は `&lt;`）。meta.lang は言語の札、references の id は英数字の形に限る。raw_html は、そのうえで別の文書を読み込む・ページを移すタグ（iframe・object・embed・meta・base・form・SVG の animate など）、中身を文字として読む要素（noscript・textarea・title など）、style（Python は中身を常に文字として読むが、ブラウザは svg・math・select などの文脈でタグとして読むため。見た目は記事の CSS で付ける）、on で始まる属性、危険な scheme の URL を止める。raw_html のタグと属性は止める一覧による（インラインのような許可の一覧ではない）ので、CSS や画像の外部の読み込みは通る。一覧に無い害の出る書き方が見つかったら一覧に足す。partials の中身は検査せず逐語で出すので、その安全は書き手が確かめる。既存の記事も、これらの書き方があれば止まる。
- `meta.articles_index` の無い記事には関連記事の関門を課さない（登録簿を使う記事だけが対象）。最初の render の後は meta の変更も台帳の指摘が要る。
- 本文の文言を JSON 以外の原稿（Markdown など）にも持つ場合、両方を同じに保つのは書く側の責任（台帳の `source_sync` で記録する）。
- 他プロジェクトでの使い方・CLAUDE.md へ貼るルールは `docs/article-html-kit.html`。
