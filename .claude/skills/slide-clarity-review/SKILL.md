---
name: slide-clarity-review
description: "完成した .pptx の分かりやすさ（主張と構成・テキスト量・視覚設計・根拠と図表・可読性）を、出典付きのベストプラクティス JSON で採点し、修正案（fixes）を出して直させる。判定は別エージェントが行う（自己レビューしない）。手動専用で、`/slide-clarity-review <.pptx の絶対パス>` で起動する。本 skill や slide-composition-planner を通していない既存の pptx にも使える。使う場面: 'pptx の分かりやすさをレビューして', 'スライドを点検して修正して', '完成したスライドのデザインを評価して', 'スライドの読みやすさを直して'. 使わない場面: スライドの新規作成（生成 skill）、構成を作る前の検討（slide-composition-planner）、HTML スライドのレビュー（review-slides）、スライドの文面の日本語の点検（slide-japanese-review）。"
disable-model-invocation: true
allowed-tools: Read Write Glob Grep Agent Bash(python .claude/skills/slide-clarity-review/scripts/extract_deck.py *) Bash(python .claude/skills/slide-clarity-review/scripts/render_deck.py *) Bash(python .claude/skills/slide-clarity-review/scripts/check_deck.py *) Bash(python .claude/skills/slide-clarity-review/scripts/finalize_review.py *)
argument-hint: "<レビュー対象 .pptx の絶対パス>"
metadata:
  provenance: domain-prompt
  version: "1.7.4"
---

# 完成スライドの分かりやすさレビュー（点検 → 修正 → 再点検）

対象: $ARGUMENTS（.pptx の絶対パス）

> **判定は別エージェント（`readonly-reviewer`）に任せる。** 現在のセッションで採点しない。作成の意図・会話履歴は渡さない。点検員（`readonly-reviewer`）はファイルを書き換えない。修正は作成側セッションが、そのスライドを作った生成 skill（標準の `pptx` skill、または組織の標準テンプレート用の作成 skill など）で行う。

根拠データ: `.claude/skills/_shared/slide-best-practices.json`（出典 URL・著者・機関・原文の抜粋つき）。項目の ID は `presentation.assertion-title` の形で、点検員に渡す物・返却・記録ではこの形を使う（この文書の説明文では、先頭の `presentation.` を省く）。観点と配点: `criteria/clarity.json`（5 軸・各 20 点）。ランクの意味: `.claude/skills/_shared/review-rubrics.yaml` の `rank5_100`。行動原則（証拠主義・引用義務・非破壊）は同ファイルの `common_principles` を適用する。

移植するときの前提: この skill は同じリポジトリの `.claude/skills/_shared/`（`slide-best-practices.json`・`slide-sources/`・`review-rubrics.yaml`・`review-record.schema.json`・`scripts/` の `slide_checks.py`・`append_review_record.py`）を使い、コマンドはリポジトリのルートから実行する前提で書いている。別のプロジェクトへ入れる時は、これらを同じ相対パスに置く（一覧は `docs/slide-creation-kit.html` の「手でコピーする」。その文書が無い環境では、この段落の一覧に従う）。点検員の定義 `readonly-reviewer` が無ければ `general-purpose` に「ファイルを作成・変更・削除しない」と明記して使う。移植先の `.gitignore` にも `/.claude/review-history/slide-clarity-review/` を足す（record には資料の名前・絶対パス・中身の引用が入る）。作業フォルダの既定の置き場 `/.tmp/` も足す（抽出した文面と画像が入る）。試験は `python .claude/skills/_shared/scripts/test_slide_skills.py`。

依存: `scripts/gate.py` は `finalize_review.py` が読み込む内部の部品で、直接実行しない。抽出（`extract_deck.py`）は標準ライブラリのみ。試験の fixture 作成には python-pptx（`pip install python-pptx`）。画像化（LibreOffice で PDF にし、poppler の pdftoppm で画像にする。PowerPoint がある環境では、PowerPoint で書き出した PDF・画像を代わりに渡してもよい）は、視覚設計と可読性の採点に必要。入れ方: Windows は `winget install --id TheDocumentFoundation.LibreOffice --exact` と `winget install --id oschwartz10612.Poppler --exact`、macOS は `brew install --cask libreoffice` と `brew install poppler`、Debian・Ubuntu は `apt install libreoffice poppler-utils`。画像が無い場合は構造とテキストだけで点検し、結果の limitations に記録する。その場合、視覚設計と可読性の軸には満点を付けず、上限を 14 点とする（暫定値。2026-11 の実測で、画像なしの採点が、折り返しの不自然さ・空白・同じ見た目の連続・強調と主張の食い違いを見落としたため）。

## 手順（リポジトリのルートから実行）

`<作業dir>` は、利用者の指定が無ければ `.tmp/slide-clarity-review/<資料の名前>`（資料の中身が入るので、git に入れない）。無ければ手順 1 の script が作る。どの script でも、終了コード 2 は「実行できなかった」で、点検の結果ではない（下の「エラー時」）。

1. **事実の抽出**: `python .claude/skills/slide-clarity-review/scripts/extract_deck.py <deck.pptx> -o <作業dir>/deck-facts.json`。スライド毎に次を得る。
   - 内容: 見出し・本文量・箇条書き数・段落テキスト・画像数。
   - 文字サイズ: 明示指定された最小値。
   - 配置: トップレベル図形の位置と大きさ（インチ）、左端の種類数。
   - 色: 明示された色の種類数、文字色と背景色が両方明示された組の最小コントラスト比。塗りの無い枠の文字は、重なりの下で枠を覆う一番上の図形の塗りと比べる。背景の色を決められない文字（画像・テーマ色・グラデーションの上、図形が枠の一部だけに掛かる、表の書式が塗るセルなど）は、比を測らずに `contrast_unknown` に出す。空白だけの文字は見えないので、色も大きさも数えない。
   - ノート: 本文（`notes_text`）と文字数（`notes_chars`）、画面の文字数（`screen_chars`。見出しと表のセルを含む）、レイアウト名（`layout_name`）。
   - 見出しを入れないもの: 文字サイズの最小値・色の種類数・コントラスト比。大きさは本文の決まりで、コントラスト比の下限 4.5:1 も本文の値（見出しに多い大きな文字の基準は、WCAG では 3:1 と緩い）。色の種類数は、スライドの背景と、見出し以外の図形・文字の色を数える運用上の扱い。見出しの読みにくさと色は、点検員が画像で見る。
   - 取れないもの: 継承されたフォントと色、テーマ色（解決しない）、グループ内の図形の一覧と重なり、レイアウトとマスターの図形と背景（文字の下にあっても見ない。スライドに背景の指定が無い文字は `contrast_unknown` にも出ない）、描画結果。limitations に検査できた割合（`font checked` / `color checked` / `color theme-based`）が出る。このスクリプト自体は画像を作らない。画像は手順 1b で作る。
1b. **画像化（できる限り行う）**: `python .claude/skills/slide-clarity-review/scripts/render_deck.py <deck.pptx> -o <作業dir>/images`（LibreOffice で PDF にし、poppler でスライドごとの PNG にする。描画ソフトは環境変数 `SOFFICE` / `PDFTOPPM`、PATH、または作業フォルダの上にある持ち運び版（`00_vendor`）から探す。初回は設定の作成に数分かかることがある）。標準出力に、この実行で作った画像のパスが出る（同じフォルダに残った前の版の画像は出ない）。描画ソフトが無ければ終了コード 2 で理由を出す。そのときは PowerPoint で書き出した画像を使うか、「描画未確認」と報告する。
   - 画像の枚数が、`deck-facts.json` の `slides` の数と同じかを見る。少なければ（非表示のスライドが PDF に入らなかった時など）、ファイル名の番号とスライドの番号がずれる。画像を開いてどのスライドかを確かめ、足りないスライドは、PowerPoint で書き出した画像を足すか、見ていないスライドとして番号を点検員に伝える。
2. **機械検査**: `python .claude/skills/slide-clarity-review/scripts/check_deck.py <作業dir>/deck-facts.json --practices .claude/skills/_shared/slide-best-practices.json -o <作業dir>/auto-results.json`（0=違反なし / 1=違反あり / 2=実行できない。2 の時は、違反の有無が分からないので先へ進まない）。
   - `candidates`（候補）も出る。**候補は点数に入れず、終了コードにも影響しない**。点検員が画像で確かめるための手がかりで、0 件でも問題が無いとは限らない（2026-11 の実測では、重なりの候補は枠が重なるだけのものが大半、出典番号の候補は参考文献のページの見出しが取れない資料で取りこぼした）。
     - `empty_placeholder`: 空のプレースホルダー
     - `partial_overlap`: 図形の部分的な重なり
     - `repeated_topic_terms`: 複数の章の見出しに出る語
     - `orphan_citations`: 所在に対応しない出典番号
     - `contrast_unknown`: 背景の色を決められず、コントラスト比を測っていない文字。違反でも合格でもない。点検員が画像で見て `contrast-minimum` で判定し、そのスライドの画像を見ていなければ `undetermined` で返す
     - `table_overflow`: 表の推定の高さのはみ出し
     - `agenda_chapter_mismatch`: 目次と本文の見出しの章番号の食い違い（`only_in_agenda`／`only_in_body`）。「第N章」「第N・M章」「第N〜M章」「Chapter N」、全角数字と漢数字の一〜十九を数える。50 を超える範囲は数えない。番号の無い章は拾えない
     - `notes_only_context`: ノートが長く画面が短いスライド（ノート 200 字以上かつ画面の 2 倍以上。暫定値）
3. **別エージェントで観点判定**: `readonly-reviewer` を起動し、下記の入力だけを渡す。
   - `deck-facts.json`（`shapes` の位置・大きさ・塗りを、整列・余白・視線の起点の判定に使わせる。`text_blocks` は、表のセルを含む文面を位置順に並べたもの）、`auto-results.json`、**手順 1b の画像（全スライド。標準出力に出たパスだけを渡し、フォルダごと渡さない。1 枚ずつ開かせる）**
   - `clarity.json` の軸（id・title・practices）と、軸が参照する practice のうち `ext.check.method` が `llm` の物の `id` / `title` / `statement` / `check` と、適用条件 `ext.applies_when.deck.condition`（ある場合）（`ext.severity` と `normativity` は渡さない）
   - 返却形式: `{"axes":[{"id","score","citations":["[practice-id] slide 3: …"]}],"llm_results":[{"practice_id","passed"} | {"practice_id","applicable":false,"reason"} | {"practice_id","undetermined":true,"reason"}],"fixes":[{"slide","practice_id","problem","fix"}],"story_findings":[{"slide","kind","problem","fix"}],"limitations":["…"],"viewed_images":["slide-1.png"]}`。`viewed_images` は、点検員が実際に開いた画像のファイル名の一覧（画像を渡した点検では必ず返させる。手順 4 で、渡した画像と見比べる）。`story_findings` は必須（無ければ空配列）。`limitations` は、点検員が確かめられなかった事（任意。空でない文字列の配列で、record の summary に残る）。下の「話の流れの点検」。各軸 0〜20 点、citations は成果物内の記述の引用を最低 1 つ。引用の先頭に、理由にした観点の id を `[practice-id] ` の形で付けてよい（任意）。
   - **対象外と、判定できないの区別**: 適用条件（`applies_when.deck`）を持つ観点で、資料がその条件に当たらないときだけ `applicable: false` と理由を返す（減点も加点もしない）。適用条件の無い観点は対象外にできない。資料が条件に当たるのに判断材料が足りない観点は、対象外にせず passed を false にし、理由を fixes に書く（画像を渡せない時と、見ていないスライドがある時は、下の `undetermined`）。
   - 点検員への指示に「対象外にした観点を理由に、軸の点を下げない」と「構造の id（`bridge`・`supports-takeaway` など、practice でない id）を軸の引用の接頭辞に使わない」を含める。
   - **設計図（deck-spec）を通していない資料**: 点検員への指示に「締めのスライドがあるか、数値や引用の根拠の所在が書かれているかを、画像と `text_blocks` で見て、欠けていれば軸の点と `fixes` に出す」を含める。
   - **画像を渡した点検の `limitations`**: 点検員への指示に「全部の画像を見たら、`limitations` に『描画未確認』の語を書かない。書くなら、1 項目の全体を『描画未確認の箇所は無い』にする。見ていないスライドが 1 枚でもあれば、『描画未確認: スライド 3』の形で書き、視覚設計（`ax-design`）と可読性（`ax-legibility`）は 14 点以下で返す。見ていないスライドのために判断できない観点は、`undetermined: true` と理由を返す」を含める。「描画未確認」を含むほかの書き方は、どれも画像を渡せない時と同じ扱い（14 点の上限）になる。
   - **画像が無くて判断できない観点**: 画像を渡せない時と、見ていないスライドがある時だけ使える。画像を渡せない時は、点検員への指示に「`deck-facts.json` の文字と値で違反だと分かる観点は passed を false、満たすと分かる観点は true、どちらとも決められない観点は `undetermined: true` と理由を返す。推測で合否を付けない」を含める（例: 文字色がテーマ色で、コントラスト比を計算できない。候補 `contrast_unknown` がある資料の `contrast-minimum`）。全部の画像を見た点検では使えない（終了コード 3）。
   - **画像を渡せない時**: 点検員への指示に「視覚設計（`ax-design`）と可読性（`ax-legibility`）は 14 点以下で返す」を含め、返却の `limitations` に「描画未確認」とだけ書いた要素を入れさせる（上の「依存」の上限。この語があれば、14 点を超えた軸は終了コード 3 になる）。この要素が無ければ、上限も掛からないので、出し直しを依頼する。
4. **検査とゲート判定**: 点検員の JSON を保存し、`python .claude/skills/slide-clarity-review/scripts/finalize_review.py --deck <deck.pptx> --auto <作業dir>/auto-results.json --review <作業dir>/reviewer.json --practices .claude/skills/_shared/slide-best-practices.json --clarity .claude/skills/slide-clarity-review/criteria/clarity.json --facts <作業dir>/deck-facts.json`。
   - **記録は、採用する結果に 1 回だけ**: まず `--write` を付けずに実行する。どの返却も、終了コード 3 の解消と、下の「見ていない画像の確認」と「対象外の事後確認」を済ませてから点を確定する。確定した 1 回目の点で、2 回目の採点が要るか（下の「点数のぶれ」）を決める。採用する結果が決まってから、その命令に `--write` を付けて記録する。PASS でも FAIL でも必ず記録する。同じ版に FAIL の record が 1 件でもあると手順 7 の確認は通らないので、採用しない結果は記録しない。出し直しと 2 回目の返却は、前の返却を上書きせず、別の名前（`reviewer-2.json` など）で保存する。
   - 終了コード 3: 点検員の出力が不正。標準エラーの理由を添えて再出力を依頼する。`auto_trigger` を持つ観点を対象外にするには `--facts` が要る。不正になるもの:
     - 形: JSON でない・同じ欄が 2 回・`id` が文字列でない・UTF-8 にできない字・`story_findings` の欠落と形の不正・`limitations` の形の不正
     - 軸と判定: 軸の欠落・点数範囲外・citations 空・llm 観点の判定漏れ・真偽値でない `passed` か `applicable`・軸か観点の id の重複・未知の id
     - 対象外: 対象外にできない観点の対象外・理由の無い対象外・対象外と `passed` の同時指定・機械の条件 `auto_trigger` と矛盾する対象外・対象外にした観点や存在しない id を接頭辞にした引用
     - `undetermined` の使い方: limitations に「描画未確認」が無い・理由が無い・値が true でない・`passed` か `applicable` と一緒
     - 上限: 画像を渡せない点検と、見ていないスライドがある点検で、14 点を超えた、視覚設計か可読性の軸
   - 終了コード 4: **未完了**（合格でも不合格でもない）。must の違反は無いが、`undetermined` の観点が残っている（点数は問わない）。`--write` を付けても記録しない（記録すると、同じ版を画像つきで点検し直した PASS が手順 7 を通らない）。資料を直しても解消しないので、手順 1b の画像か PowerPoint で書き出した画像を用意し、同じ版を手順 3 から点検し直す。用意できない間は「描画未確認のため未完了」と理由を報告し、確定しない。
   - 0=PASS / 1=FAIL。`--write` で `.claude/review-history/slide-clarity-review/` に record が保存される（このリポジトリでは git が無視する。手元だけの記録）。終了コード 2 は、読み込みか引数の誤りか、record を保存できなかった時か、想定外の例外で、判定ではない。点検したのが別のリポジトリの資料なら、`--history-root <作業dir>/history` を付けて、この skill を置いたリポジトリに record を書かない。record には点検した .pptx の `target.sha256` と、対象外の一覧 `not_applicable` と、判断できなかった観点の一覧 `undetermined` と、合格を止めた理由の一覧 `blocking_findings`（PASS なら空。script が書く）が入る。
   - **見ていない画像の確認**（記録の前に行う）: 点検員の文の言い方では判断せず、次のとおり見比べる。`finalize_review.py` は `viewed_images` を見ないので、ここで確かめないと、上限の掛からない点が通る。
     - 画像を渡した点検: 渡した画像と `reviewer.json` の `viewed_images` を、ファイル名で 1 枚ずつ見比べる。入っていない画像のスライド（欄が無い時は全部）と、手順 1b で足りなかったスライドが、見ていないスライドになる。1 枚も無ければ続ける。ある時は、そのどれもが `limitations` に「描画未確認: スライド 3」の形で挙がっている時だけ続ける。挙がっていないスライドがあれば、番号を挙げて出し直しを依頼する（画像を開いて点検し直すか、開けないなら、手順 3 の「画像を渡した点検の `limitations`」の形で返させる）。
     - 画像を渡せない点検: `limitations` に、「描画未確認」とだけ書いた要素があるかを見る。無ければ、手順 3 のとおり出し直しを依頼する。
   - **対象外の事後確認**（記録の前に行う）: 出力の JSON の `not_applicable`・`reviewer_axis_scores` と、`reviewer.json` の軸ごとの citations を並べて読み、対象外にした観点の内容を理由に軸を下げていないかを確かめて報告に書く（接頭辞の無い引用は機械で照合できないため）。下げていたら、その軸の出し直しを依頼し、捨てた回の点と判定、下げていた軸と引用を報告に書く。
   - **点数のぶれ**: 同じ版を別の点検員が採点すると、llm 判定の合否が割れて、点数が 10 点以上動くことがある（2026-11 の実測: 同じ版で 45 点と 60 点）。合計が合格線（80 点）の ±10 点以内のときは、別の点検員にもう 1 回独立に判定させ、判定が分かれたら不合格の方、同じ判定なら点の低い方を採り、それだけを記録する。どちらかが未完了（終了コード 4）で、もう一方が不合格でなければ、未完了のまま扱う（合格の方を採らない）。1 回目が未完了なら、点を確かめるための 2 回目は頼まず、画像を用意する。報告には両方の点と判定を書く。採らなかった回にだけある must の不合格も報告に書き、手順 5 で直す対象に入れる。
5. **修正**: FAIL なら、`fixes` と `auto-results.json` の違反を、生成 skill で該当スライドに適用する。適用後は手順 1 からやり直す。不合格の後の進め方は、共通の規則（`.claude/skills/_shared/review-conflict-policy.json` の loop_policy）に従う（このファイルが無い環境では、不合格なら修正して再レビューする。回数で止めない）。この skill の重大な指摘は severity が must の practice の失敗（機械検査・llm 判定とも。should の失敗は重大でない）で、同じ趣旨かは practice_id で判定する（スライドの番号は問わない。直すとスライドが動くため）。資料作成の流れの中では、どの点検の指摘で直した場合も、分かりやすさ・組織固有の検査・日本語の 3 種類の点検をすべて通し直す（流れの文書 `docs/slide-creation-kit.html` が正）。ユーザーの指摘で直した場合も、点検をやり直す。
   - **修正の担当も、画像を自分で見ながら直す**（描画は手順 1b）。機械検査の数値（箇条書きの数、文字サイズ、左端）を満たすことを目的にしない。直し方は、項目を減らす・文言を短くする・図を大きくする・スライドを分ける・所在を書く・枠を消す。次の抜け道は使わない:
     - シェブロンや時系列などの図を表に置き換える
     - 文字を表のセルに移して箇条書きの数の判定を避ける（箇条書きの数の検査は表のセルを数えない。文字量の検査は数える）
     - フォントを下げて収める（表を分けずに下げる場合も同じ）
     - 重なりを消すために文字を画像にする
     - 出典番号を消して候補の検出を避ける（所在を書くのが直し方）
     - 空の枠を消すために意味の無い文字を入れる
     - 条件に当たる資料で対象外を使う
   - 前回より点が上がった版では、点検員に、上の抜け道が使われていないかを画像で確かめさせ、表に移した文字の量は `text_blocks` で見させる。
   - 直した後は、手順 1 からやり直し、新しい版名で保存する（閲覧中のファイルのロックを避けるため）。
6. **続く点検**: 日本語の文面を含む場合は、PASS の後に `slide-japanese-review` で文面を点検する。組織固有の配色・フォント等の規定がある場合は、その検査も別のエージェントで行う（この skill では扱わない）。
7. **確定前の確認**: 確定する版に対して `python .claude/skills/slide-clarity-review/scripts/finalize_review.py --verify-latest <deck.pptx> [--history-root <dir>]` を実行する。同じハッシュの PASS の record があれば終了コード 0。無ければ 1 で、その版は未点検として扱う（直した後に点検し直していない、など）。同じハッシュに FAIL の record が 1 件でもあれば（先でも後でも）1 なので、直して新しい版にする。record の保存先に読めない record がある時も、そのパスを出して 1 になる。中身を直して読めるようにし、直せない時は利用者に確かめる（FAIL の record かもしれないので、黙って消さない）。この確認は手元の record を信じる物で、道具を通さずに置かれた record は見分けない。この使い方は採点の引数と一緒に使えない（終了コード 2）。

### 画像を渡すときに、点検員に見させる点（手順 3 の追加）

画像（スライドごとの PNG）が作れる場合は、点検員に全スライドの画像を 1 枚ずつ開かせ、次を判定させる。見た内容を citations に書かせる。
- **1 スライド 1 メッセージ**: 主張が 2 つ以上混ざっていないか。見出しの主張を、本文と図が支えているか
- **デザインと主張の一致**: 色の強調・大きさ・配置が、そのスライドで一番伝えたい点に向いているか。強調が別の点に付いていないか。図の型（シェブロン・時系列・カード・表・大数字）が内容に合っているか
- **似た見た目のスライドの連続**: 同じレイアウトが続き、メッセージの違いが見た目で区別できないか
- **文字の折り返しと空白**: 1〜2 文字だけ次の行に落ちる、語の途中で改行される、空白が大きく文字が小さい
- **候補の確認**: `candidates` の空の枠・重なり・表のはみ出しが、画像で本当に見えるか。`contrast_unknown` の文字は、画像で読めるかを見て `contrast-minimum` の合否に入れる
- **運用上の注意（出典なし。点数に入れず、気づいた点を fixes に書く）**: 前のスライドからつながらないスライド（章の始め・例・数値）の冒頭に、目的と前提があるか。1 つの例に 2 つの対策が混ざっていないか。聴衆が使う素材（依頼文・設定・計算式など）の全文がどこか 1 か所にあり、説明のスライドで効く部分が対応付けられているか。例や結果が、書いた条件（対象の数・手順）と一致しているか（2026-11 の検証で、完成した資料でのこの 4 点の判定は点検員の間で割れたため、点数に入れない）

LibreOffice など、実機の PowerPoint と違う描画ソフトを使った場合は、折り返しの指摘に「描画ソフトの差の可能性」を添える。

### 話の流れの点検（手順 3 の追加。点数・ゲートに入れない）

スライドだけで話が完結しているか、発表全体の筋が通っているかを、点検員に全スライドを順に見させて判定させる（2026-11 に、AI が作った資料を人が手直しした差分から導いた。出典の無い運用上の観点で、点検員によって判定が割れうるため点数に入れない）。**先にノートを読まずに**画面だけで各スライドの主張が成り立つかを判定させ、その後で `notes_text` を読ませる。見る点と `kind`:

| kind | 見る点 |
|---|---|
| tangent | 資料の結論（持ち帰り）を支えない脇道のスライド・章 |
| redundant | 同じ内容、または同じ型の説明が繰り返され、新しい情報が少ない |
| counter-example | 例の結果が、その章の主張と逆向き（但し書き・例外が本編にある） |
| missing-bridge | 章の始め・前の成果物を使うスライドに、前とのつながりが画面に無い |
| notes-dependent | 画面に無くノートにだけある前提・条件のため、ノートを読まないと主張が成り立たない（候補 `notes_only_context` は手がかり） |
| order | 「やること」より「なぜ効くか」が先、まとめが最後でない、など順序の問題 |
| agenda | 目次・冒頭の概要と本文の章が食い違う（候補 `agenda_chapter_mismatch` は手がかり。番号の無い章は点検員が見る） |

各要素は `{"slide": 1 以上の整数か null（資料全体）, "kind", "problem", "fix"}`。形が不正なら手順 4 で終了コード 3。record の `story_findings` と summary の末尾「話の流れの指摘 N 件」に出る。報告では点数と別に全件を出し、作る側は直すか、直さない理由を書く。組織固有の検査（他資料への依存を見るもの）がある場合、そちらとは別に、本 skill は口頭・ノート・前後のスライドへの依存を見る。

### 点検員の返却例（3 軸抜粋）

```json
{
  "axes": [
    {"id": "ax-message", "score": 15, "citations": ["slide 3: 見出し「売上の推移」は話題名で主張になっていない"]},
    {"id": "ax-design", "score": 17, "citations": ["slide 5: 左端が揃っていない図が 2 つある"]},
    {"id": "ax-legibility", "score": 20, "citations": ["slide 2: 本文は明示指定で十分な大きさ"]}
  ],
  "llm_results": [{"practice_id": "presentation.assertion-title", "passed": false}],
  "fixes": [{"slide": 3, "practice_id": "presentation.assertion-title", "problem": "見出しが話題名",
             "fix": "「売上は 2 年で 2 割伸びた」のように結論の一文にする"}],
  "story_findings": [{"slide": 9, "kind": "tangent", "problem": "製品比較の章が、結論のどの持ち帰りも支えない",
                      "fix": "付録に移すか削り、目次も直す"}],
  "limitations": ["描画ソフトが LibreOffice なので、折り返しは PowerPoint と違う可能性がある"],
  "viewed_images": ["slide-1.png", "slide-2.png", "slide-3.png", "slide-4.png", "slide-5.png", "slide-6.png", "slide-7.png", "slide-8.png", "slide-9.png"]
}
```

対象外の例: `{"practice_id": "presentation.before-after-order", "applicable": false, "reason": "改善の前後や良い例と悪い例の対を含まない"}`。

実際は 5 軸すべてと、軸が参照する llm 観点すべての判定（合否か、対象外。画像を渡せない時と、見ていないスライドがある時は `undetermined` も）と、`story_findings`（空配列可）が要る（足りないと手順 4 で終了コード 3）。

## 判定の定義

- ゲート: must の機械検査違反が 1 件でもある、または llm 観点の must が不合格、または総合点が 79 点以下なら FAIL。must の失敗が無く、画像が無くて判断できない観点（`undetermined`）が残れば、点数に関わらず未完了（`.claude/skills/_shared/review-conflict-policy.json` の review_outcomes の O1 の順）。
- ランクはゲートと別: 95 点でも must 違反があれば「ランク S・FAIL」と両方を報告する。
- `verdict` の PASS / FAIL は修正ループのゲート結果であり、`review-rubrics.yaml` の点数ランクの scale とは別物（ランクは summary に書く）。
- severity は `slide-best-practices.json` の `ext.severity` が正（`normativity` は採点に使わない）。点検員の申告は使わない。
- **点数の決め方（既定は `--score-mode min`）**: 軸の点数 = min(軸が参照する 28 項目の合否から導いた点数（28 項目のうち `closing-slide` と `content-source`、それに軸が参照しない 5 項目は設計図〈deck-spec〉の段階の検査で、完成後の点検では判定も減点もしない。設計図を通していない資料では、締めのスライドと根拠の所在を点検員が画像と `text_blocks` で見て、欠けていれば点検員の点数と `fixes` に出す）, 点検員が付けた点数)。対象外の観点は減点しない（対象外と合格は同じ点）。導出は、must の失敗で −6、llm 判定の should の失敗で −3、機械検査の should の失敗で −2（違反が 3 枚以上なら −4）を、20 点から引く（暫定値）。点検員は、引用を付けて点数を下げられるが、導出点より上げられない。出力の `axis_basis` に、軸ごとの減点の内訳が出る。`--score-mode derived` は導出のみ、`reviewer` は点検員の点数のみ（旧方式）。
- 二次資料のみを根拠とする practice は should 止まり。出力では「secondary（未照合）」と区別して示す。

## 軸

`criteria/clarity.json` が正。①主張と構成 ②テキスト量と読みやすさ ③視覚設計（焦点・色・余白・整列と反復） ④根拠と図表 ⑤可読性（コントラスト・文字サイズ）。デザインは ③ と ⑤ で採点する。配色や書式のブランド準拠は生成側のゲートで検査する（この skill では扱わない）。

## 出力

ユーザーへの報告は次の型で返す。点検員の結果を要約し直して緩めない。

```
## 分かりやすさの点検: <PASS / FAIL / 未完了>（<合計> 点・ランク <S〜D>・<n> 回目の点検）
対象: <.pptx の絶対パス>（sha256 の先頭 12 桁）／ record: <保存した record のパス。未完了なら「記録なし」>
| 軸 | 得点 | 導出点 | 主な根拠（[practice-id] slide N: 引用） |
|---|---|---|---|
| ax-message 〜 ax-legibility の 5 行 |
違反: <スライド番号・practice id・出典 URL を 1 行ずつ。無ければ「なし」>
対象外にした観点: <practice id と理由。手順 4 の事後確認の結果>
判断できなかった観点: <practice id と理由（undetermined）。無ければ「なし」>
候補: <種類と件数。画像で確かめた結果>
話の流れの指摘（story_findings。点数とは別）: <slide・kind・problem・fix を 1 行ずつ全件。作る側が直すか、直さない理由を添える。無ければ「なし」>
適用した修正: <スライド番号と内容。無ければ「なし」>
採用しなかった回: <2 回採点した時の採らなかった方と、事後確認か 14 点の上限で出し直した時の捨てた回の、点・判定・理由。無ければ「なし」>
limitations: <描画未確認・描画ソフトの差・検査できた割合>
```

## エラー時

| 状況 | 対処 |
|---|---|
| .pptx が開けない・存在しない | 実行せず、正しい絶対パスを求める |
| `readonly-reviewer` を起動できない | `general-purpose` で再試行し、prompt に「ファイルを作成・変更・削除しない」と明記する。それでも失敗したら未実施と報告し、現セッションで代替採点しない |
| 画像化できない（`render_deck.py` が終了コード 2。資料のパスか出力先の誤りなら、直して再実行する） | PowerPoint で書き出した画像があれば使う。無ければ構造とテキストだけで点検し、limitations に「描画未確認」と書き、視覚設計と可読性は 14 点を上限にする。判断できない観点が残れば未完了（手順 4 の終了コード 4） |
| スクリプトが実行できない（python が無い、`slide-best-practices.json` が無い、`render_deck.py` 以外の終了コード 2） | 点検を飛ばさない。実行できなかった内容を報告して停止する |

## 使用例

`/slide-clarity-review C:/decks/sales2025.pptx` → 事実の抽出 → 画像化 → 機械検査（違反 3 件）→ `readonly-reviewer` が 5 軸を採点（ランク C・FAIL）→ record を保存 → `fixes` を生成 skill で 3 枚に適用 → 再抽出から再点検 → PASS → record を保存して報告。

## 更新履歴

- 1.7.4（2026-12-28）: 根拠データをカタログの共通の形へ移したのに合わせ、読む欄の名前と、項目の ID を直した（`presentation.` が付いた。観点・重さ・点の付き方は同じ。CR-82）
- 1.7.3（2026-12-27）: `undetermined` を使ってよい時の説明を、SKILL.md と script の出力で、画像を渡せない時と、見ていないスライドがある時の両方にそろえた。点検員が開いた画像の一覧（`viewed_images`）を返し、呼び出し側が点を確定する前に、渡した画像と見比べる手順と、画像の枚数をスライドの数と比べる確認を足した（前は、「スライド 3 は見ていない」とだけ書いた返却に 14 点の上限が掛からなかった）。終了コード 3 の一覧に、真偽値でない判定を足した。必須の条件・軸・配点・合格点は変えていない（CR-241）。
- 1.7.2（2026-12-27）: 14 点の上限を外すのは、`limitations` の 1 項目の全体が「描画未確認の箇所は無い」の時だけにした（1.7.1 は、「スライド 3 以外に描画未確認の箇所は無い」のように一部を見ていない点検でも外していた）。色が明示されない文字の扱いは、観点のデータ（`contrast-minimum` の `check.how`）に書き、手順での打ち消しを消した。終了コード 3 の一覧と返却例の漏れを足した（CR-236）。
- 1.7.1（2026-12-27）: 空白だけの文字の色と大きさを数えないようにした（前は、白い背景に空白だけの白い文字があると、読める資料でも必須の違反になった）。「描画未確認の箇所は無い」と書いた点検に 14 点の上限を掛けないようにした。画像を渡した点検での `contrast-minimum` の判定の仕方を、点検員への指示に足した。候補・終了コード 3 の条件・抜け道を箇条書きに分けた（CR-221）。
- 1.7.0（2026-12-26）: コントラスト比を、重なりの下の図形の塗りと比べる形にした（前はスライドの背景と比べ、濃い図形の上の読める白い文字を違反にし、読めない黒い文字を見逃した）。背景を決められない文字は、候補 `contrast_unknown` に出す。画像を渡せない点検の 14 点の上限を `finalize_review.py` が確かめる。点数の決め方を「判定の定義」に移し、点検する側の呼び名を「点検員」にそろえた（CR-220）。
- 1.6.0（2026-12-25）: 画像を渡せない点検で判断できない観点を `undetermined` で返す形にし、must の違反が無ければ「未完了」（終了コード 4。記録しない）にした。前は不合格になり、資料を直しても解消しなかった。色の種類数の説明を実装（背景も数える）に合わせ、移植先で `.tmp/` を無視させる案内を足した（CR-217）。
- 1.5.5（2026-12-25）: 点検員の返却に `limitations` の欄を足し、「描画未確認」が record に残る形にした。関連 file を絶対パスで書いた .pptx も抽出できる。見出しの文字を大きさと色の検査に入れない理由を書いた。`clarity.json` の軸の欄の名前を `practice_ids` から `practices` にし、根拠の無い軸は終了コード 2 で止める（CR-217）。
- 1.5.4（2026-12-25）: 作業フォルダが無い時に例外で落ちて「違反あり」「FAIL」と同じ終了コード 1 になる、別の JSON を渡すと「違反なし」「PASS」になる、の 2 つを、終了コード 2 にした。作業フォルダの置き場を決め、`extract_deck.py` が作る形にした（CR-112）。
- 1.5.3（2026-12-25）: allowed-tools の `Bash` を、手順で使う 4 つの script（抽出・画像化・機械検査・判定）だけに絞った（CR-112）。
- 1.5.2（2026-12-25）: `render_deck.py` は、pdftoppm が失敗した時と画像が 1 枚もできない時に、終了コード 2 で理由を出す（前は 1 と 0 で、画像化できなかったと読めなかった）。
- 1.5.1（2026-12-25）: 枚数を減らした版を同じフォルダで画像にし直した時、前の版の画像まで点検員に渡っていたので、この実行で作った画像だけを一覧に出し、その画像だけを渡す形にした（CR-215）
- 1.5.0（2026-12-25）: 確定前の確認が、同じ版に PASS と FAIL の両方の record がある時と、読めない record がある時に通らないようにした。record に、合格を止めた理由の一覧（`blocking_findings`）を入れ、判定と食い違う record は保存しない。同じ秒に保存しても前の record を消さない。record の置き場を git に無視させた（CR-213）
- 1.4.2（2026-12-24）: 2 回採点した時に、採用した方（判定が分かれたら不合格の方、同じ判定なら点の低い方）だけを記録する順番にした（先に PASS を記録すると、2 回目が FAIL でも確定前の確認が通っていた）。対象外の事後確認を記録の前に移した。設計図を通していない資料での点検員への指示を足し、表へ移す抜け道の説明を検査の範囲に合わせた。LibreOffice と poppler の入れ方を書いた（CR-69）
- 1.4.1（2026-12-23）: 手動専用の起動方法と、`gate.py` が内部の部品であることを書いた。設計図の段階だけで判定する 2 項目と、表のセルを数えない検査の範囲の説明を、実装に合わせた（CR-192）
- 1.4.0（2026-11-30）: 修正と再点検の上限（最大 2 回）をやめ、不合格の後の進め方を共通の規則（loop_policy）を指す 1 行と、重大な指摘の対応の 1 文にした（CR-81 の段 2）
- 1.3.0（2026-11-12）: 話の流れの点検（`story_findings`。必須・点数外）と、候補 `agenda_chapter_mismatch`・`notes_only_context`、抽出の `notes_text`・`notes_chars`・`screen_chars`・`layout_name` を追加
- 1.2.1（2026-11-12）: 画像を渡せない時の 2 軸の上限（14 点）を、手順 3 の点検員への指示で掛けることを明記した。ユーザーへの報告の型、移植するときの前提（`_shared/` の一覧・実行場所・試験の場所）を足した。`render_deck.py` の先頭に、`find_soffice` / `find_pdftoppm` を `sns-square-slides` が import する旨を 1 行足した
- 1.2.0（2026-11-06）: 適用条件のある観点（当たらない資料では対象外）と、対象外の返却・検査（`--facts`・引用の接頭辞）を追加。軸の参照を 24 項目から 28 項目に（同じ話題は 1 か所・前後の順序・所在の明示・本編と参考の順序）。機械検査の候補、record のハッシュ、`--history-root`、確定前の `--verify-latest` を追加
- 1.1.0: このリポジトリに追加
