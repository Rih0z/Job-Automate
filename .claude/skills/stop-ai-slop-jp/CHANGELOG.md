# Changelog

この記録の `CR-xx` は、移植元の Job-Automate の課題の番号で、写した先の台帳の番号ではない。

## [0.2.23-local] - 2026-12-28

- 根拠の観点の番号を、共通の形へ移した観点 JSON（architecture-diagram-docs 3.0.0）の id に直した（`DOC-65` → `technical-documentation.doc-65`。CR-82）。検査の型・5 軸の問い・配点・合格点・blocker は変えていない。検査の出力の「根拠」の番号も新しい id になる。

## [0.2.22-local] - 2026-12-27

- 資料が無い時に `conveyance` のどこまでを対象外にするかが、`criteria/scoring.json` の説明では全体、check では一部と食い違っていた。説明と `references/fact-integrity.md` を check にそろえた（CR-233）。対象外は、元の英語の資料が無い時の字面訳の判定と、比較先の資料が無い時の新規かどうかの判定だけ。check・5 軸の問い・配点・合格点・blocker は変えていない。

## [0.2.21-local] - 2026-12-26

審査で残った指摘を直した（CR-223）。5 軸の問い・配点・合格点・blocker は変えていない。

- 偏見や差別につながる表現は、点数と合否を変えずに、見つけたら必ず直すと書いた。
- `check_concision.py --mode tech` は、段落の中の「OK。」のように日本語の無い文も 1 つの文と数える（EN-01 の連続を切り、CM-02 の平均の分母に入る）。数えるのは、全角の「。」「！」「？」で終わり、URL や名前の中の半角の「!」「?」の後ろでない時だけで、脚注の印・太字の閉じ・丸括弧の終わりの切れ端・HTML のコメントは今までどおり数えない。0.2.17-local で日本語の無い断片を全部落としていた。
- 検査が終了コード 2 で終わった時は、理由を読んで直し、呼び直してから、動かない時だけ未実施とする。
- 技術文書の段落の数え方、採点者に渡す物、コマンドを打つ場所、評価シナリオを SKILL.md に書き、blocker の項目の列挙の重なりを減らした。
- 速さの試験は、実時間でなく CPU の時間で測る（上限の 5 秒は同じ）。

## [0.2.20-local] - 2026-12-26

- 丸括弧の補足と話し言葉の根拠を、機械の検査（`criteria/concision.json` の PN-01・SP-01）と採点（`criteria/scoring.json` の parenthetical_note・spoken_language）でそろえた（CR-156）。PN-01 は DOC-66、SP-01 は DOC-48 を引く。spoken_language は、項目が支える所と運用判断の所を理由に分けて書いた。検査の型・問い・合格点・blocker の条件は変えていない。

## [0.2.19-local] - 2026-12-25

- `criteria/scoring.json` の blocker のうち、対応表（`by_blocker`）に項目の無い 6 件に、根拠の項目の番号（`practices`）か、出典の無い運用判断だという理由（`operational_reason`）を付けた（CR-149）。問い・合格点・blocker の条件は変えていない。

## [0.2.18-local] - 2026-12-25

- `criteria/scoring.json` の対応表（`evidence_catalog`）に無かった日本語の基準 22 項目のうち、20 項目を、軸と blocker の外で使う一覧（`other_uses` の notation・sentence・wording・structure）に入れた（CR-147）。残りの 2 項目（vary-repeated-endings・do-not-chain-sentences）は、リズムの扱いを決めるまで入れず、理由を `unmapped` に書いた。カタログの全項目がどちらかにあることを試験で確かめる。
- `other_uses` の項目の指摘は、軸の問いにも blocker の check にも当たらなければ軽微な指摘にし、点数と合否を変えないと書いた。問い・合格点・blocker の条件は変えていない。
- 字下げの項目（indent-and-repeat-mark）に、空行で段落を分ける文書には字下げを当てないという当てはめ方を足した。短い形で書いていた項目の番号を、完全な形に直した。

## [0.2.17-local] - 2026-12-25

- `check_concision.py --mode tech` の、段落で見る 2 つの型（CM-02 の平均と EN-01）が、1 行ではなく、文の終わりで改行して続く行を 1 つの段落と数える形にした（CR-197）。文の途中で改行した行はつながない。技術文書の整形の決まりのとおり一文ごとに改行した原稿では、どちらの候補も出ていなかった。空行・見出し・表・コード・引用・日本語の無い行・項目（箇条書き・番号・脚注の定義）の始まりで段落を切る。
- 段落の数え方が変わるので、技術文書では候補が減る所もある（読点の少ない文が続く段落の平均、同じ段落の中の 2 つ目の EN-01）。散文と、`find` を直接呼ぶ側（article-html-from-json）の数え方は変えていない。
- クイックチェックに、前から必須の書き方の 3 項目（規則 20〜22）を 1 行で足した。失敗時の対処に、機械の検査が動かない時の進め方を書いた。問い・合格点・blocker の条件は変えていない。

## [0.2.16-local] - 2026-12-25

- blocker の伝達の確認（conveyance）と訳語の表（calque-terms の CT-04）の良い例を、丸括弧を使わない形に替えた（CR-197）。例のとおりに直すと、丸括弧の補足を禁じる別の blocker（parenthetical_note）に当たっていた。問い・合格点・blocker の条件は変えていない。

## [0.2.15-local] - 2026-12-25

- やさしい日本語の項目（plain の 12 項目）を当てる文書を、`criteria/scoring.json` の `evidence_catalog.plain_profile` で決めた（CR-155）。どの文書にも使う対応表に入っていた 2 項目（plain-limit-passive-causative・no-vague-expressions）を外し、12 項目を対の一般の項目と並べた。当てる文書では同じ箇所を 1 件だけ指摘し、当てない文書では一般の項目だけを使う。項目は消していない。5 軸の問い・合格点・blocker は変えていない。
- 確定の条件の節と出力形式に、3 条件に入らない残りの blocker も是正してから確定することを書いた（`relation_to_pass_rule` に合わせた）。
- 話し言葉を含む手本と規則 21 がぶつかる時は、規則 21 を優先すると決めた。
- CM-02 の直し方から、規則 14 が禁じる中黒の並列を外した。

## [0.2.14-local] - 2026-12-24

- 写した先の repo に無い物を無条件に名指していた文を直した（CR-172）。行き先の skill・登録簿・カタログの検査・`select-slop-viewpoints` のそれぞれに、ある時の使い方と、無い時の代わりを書いた。スライドは、行き先の skill が無い repo でもこの skill で採点しない。
- `criteria/japanese-writing.json` の項目数と分類ごとの数を、SKILL.md と `criteria/scoring.json` の文から外し、カタログを指す形にした。採点の基準・点数・合否・blocker は変えていない。

## [0.2.13-local] - 2026-12-17

- 文書全体の表記ゆれ NV-01 を `check_concision.py` に足した (技術文書と散文の両方)。同じ英字の語句 (1〜3 語) の大文字・小文字の違い (Token Factory と token factory) と、カタカナの語尾の長音の有無 (サーバとサーバー) を、1 つの組ごとに 1 件の候補として出す。仮名・漢字を含む行だけを見て、URL・パス・識別子・インラインコード・括弧と引用符の中・4 語以上の英語の語句は数えない。blocker ではない。
- 規則 19 に、NV-01 の候補と、図・表・用語集の中もそろえることを書いた。根拠は `criteria/japanese-writing.json` の katakana-long-vowel・katakana-compound・unit-notation-consistent。英字の大文字・小文字への広げ方は出典に無い運用の検査。
- きっかけ: 利用者の指摘「表記ブレは検出する仕組みに無いの？」(2026-12-17)。記事の本文と図で Token Factory と token factory が混在し、規則 19 はあったが機械の検査が無く、採点でも見落とした。

## [0.2.12-local] - 2026-12-10

- 文書全体の読点の密度 CM-02 を足した (技術文書だけ)。読点 3 個の文と、3 文以上の段落で 1 文あたり平均 1.0 個を超えるものを候補に出す。4 個以上の文は CM-01 が出すので重ねない。数は出典の無い運用の値で、この repo の docs の 2,909 文の 90 パーセンタイル (2 個) から決めた。
- 規則 24 (直したら全部の規則で見直す) と、規則が矛盾する時の優先順位を足した。
- きっかけ: 利用者の指摘「読点は要約だけでなく文書全体で見てほしい」(2026-12-10)。記事の要約だけを読点の密度で見ていて、本文の読点の多い文を見逃した。

## [0.2.11-local] - 2026-12-10

- 同じ形の結びを続けない規則 23 を足した。機械の候補は `check_concision.py` の EN-01 (同じ段落で「〜ました」「〜でした」を 3 文続けたら指摘。blocker ではない)。
- 出典つきの基準を `criteria/japanese-writing.json` に 2 件足した: vary-repeated-endings (中村明、現代ビジネス 2023) と do-not-chain-sentences (文化審議会「公用文作成の考え方」の中止法と文の長さ)。3 文は出典に無い運用の基準と明記した。
- 直し方は「文をつながず、文の役割で文末の形を変える」。文をつなぐと公用文の「一文を短く」に反するため。
- きっかけ: 記事の要約で「〜ました」が 5 文続き、既存の規則 9 (ムラを入れる) は技術文書では省かれ、機械の検査も無かった。

## [0.2.10-local] - 2026-12-09

- 同じ内容の注意書きを 1 か所だけにする規則 22（機械の候補 RC-01、文書全体で数える。2026-12-08 の commit で足した分）を、`criteria/scoring.json` の `blocker_checks` に `repeated_caveat` として足した。これで `blocker_checks` は 8 項目になる（事実整合性の 5 項目と、規則 20〜22 の 3 項目）。
- 数の記述をそろえた。SKILL.md の D 節・採点の節・リファレンスと `references/fact-integrity.md` で、blocker 全体の 8 項目と事実整合性の 5 項目を書き分けた。`confirm_rule.relation_to_pass_rule` の他の blocker の列挙は、全項目を指す書き方にした。
- 採点の節の機械の検査の型に PN-01・SP-01・RC-01 を足し、`check_concision.py` の説明に RC-01 を足した（判定のコードは変えていない）。
- `references/phrases.md` と `references/structures.md` の既存の目次に `## 目次` の見出しを付けた。
- きっかけ: skill のレビューで、SKILL.md と SoT の blocker の数が食い違うと指摘された。

## [0.2.9-local] - 2026-12-08

- 丸括弧で説明や但し書きを足す書き方を禁止した（blocker `parenthetical_note`、機械の候補 PN-01、SKILL.md 規則 20）。必要な説明は文にする。
- 書き言葉と話し言葉を分け、説明の文は書き言葉で書くことを必須にした（blocker `spoken_language`、機械の候補 SP-01、規則 21）。話し言葉の語の一覧は運用の値。
- きっかけ: 記事に「(費用は概算)」のような括弧の但し書きが多かった（利用者の指摘）。

## [0.2.8-local] - 2026-12-08

- 読みやすい日本語の基準を、出典つきの JSON で管理するようにした。`criteria/japanese-writing.json`（best-practice-catalog/v1、71 項目）を新設し、共通の登録簿（`_shared/best-practices/index.json`）に conformant で登録した。出典は 4 つ（文化庁「公用文作成の考え方」令和 4 年建議、JTF 日本語標準スタイルガイド 第 4.0 版、文化審議会「敬語の指針」、出入国在留管理庁・文化庁「在留支援のためのやさしい日本語ガイドライン」）。各項目に出典の ID・節・原文の逐語の引用を付け、原文との一致を機械で確かめた。分類は 7 つ（文の組み立て・句読点・用語・文体と敬語・構成・表記・やさしい日本語）。
- 採点とレビューで同じ JSON を使えるようにした。`criteria/scoring.json` に `evidence_catalog` を足し、5 軸と blocker 検査ごとに対応する項目 id を書いた。点数と合否の規則は変えていない。
- 読点の数の検査 CM-01（1 文に読点 4 個以上を候補にする）を `check_concision.py` と `criteria/concision.json` に足した（tech・prose の両方）。出典は読点の数の上限を決めていないので、3 個までは運用の値で、72 本 2,909 文の測定（4 個以上は約 2.4%）を concision.json に書いた。
- `SKILL.md` に E 節（出典の表・分類・使い方・規則 15〜19）を足した。試験を足した（CM-01、basis の確かめ、`scoring.json` の項目 id の実在）。
- 取れなかった資料: 出入国在留管理庁のサイトは自動取得を 403 で拒否したので、同じ文書を文化庁の公表ページの PDF から取得した。常用漢字表などの内閣告示の本文と、書籍（『理科系の作文技術』など）は、本文を確かめられないので入れていない（カタログの `ext.not_covered`）。
- きっかけ: 記事の要約の 1 文に読点が 7 個入り、読みにくかった（利用者の指摘）。

## [0.2.7-local] - 2026-12-07

- description の使わない場面に、技術文書の組み立て・図表・読み手テストの行き先 (readable-tech-docs) を足した。本文の規則は変えていない。

## [0.2.6-local] - 2026-12-06

- skills-audit（CR-78 の段 F-2）の指摘で直した。description の使わない場面を「使わない場面:」の形にそろえ、文書の内容や品質の総合採点（review-blog・research-deliverable-review・review-proposal）を足した（「校正して」「日本語をレビューして」で総合採点の skill と取り違えないように。trigger の語は変えていない）。`SKILL.md` の見出し「分析レポート・調査報告モード」の追加日（2026-09-01）と、`references/fact-integrity.md` の冒頭の追加日（2026-08-31）を本文から外し、この記録に移した。
- 直さなかった指摘: `references/upstream-readme.ja.md`・`upstream-readme.en.md`（各 156 行）に目次を置く提案。上流の README の写しで、上流との差分を増やさないため変えない。

## [0.2.5-local] 追記 - 2026-12-04

- review-skill の指摘で 3 か所を直した。architecture-diagram-docs の無いリポジトリへ移すと `test_basis_ids_exist` が落ちたので、basis の実在を確かめられない時は skip にした。試験の docstring から skill の外の設計ファイルへの参照を外した。`SKILL.md` の終了コード 2 に想定外の例外を足した。

## [0.2.5-local] - 2026-12-04

- 冗長の機械の検査 `scripts/check_concision.py` と型 `criteria/concision.json`（言い回し CN-01〜05、技術文書だけの 1 文 100 字超え LN-01）、試験 `scripts/test_check_concision.py` を足した（CR-78 の段 D）。出力は採点の reduction 軸の証拠になる候補で、合否を決めない。短い文の連続と箇条は候補に出さない（Google の短文・箇条の勧めと、この skill の短文・箇条の減点がぶつからないように）。根拠は architecture-diagram-docs の doc-practices.json の DOC-57・60・63・65。`SKILL.md` の「採点」に手順を 1 段落、`references/tech-writing.md` の「冗長の排除」と上書き表の 9 の行に 1 文ずつ足した。上流の本文は変えていない。

## [0.2.4-local] 追記 - 2026-12-01

- `criteria/calque-terms.json` に CT-05 を足した。PC・サーバー・仮想マシンなどのコンピューターを指す時は「機械」と書かず「マシン」(または PC・サーバー・端末) と書く。英語の machine を字面で訳すと工場の機械のような物理的な装置に読めるため。工作機械・機械学習・機械翻訳・「機械的に」は対象外。AI が日本語で直接書いた文でも起きる誤読なので、CT-05 には `source_required: false` を付け、元の英語の資料が採点入力に無くても判定する（`calque-terms.json` の note、`scoring.json` の blocker_checks の note と calque_wording の条件、`references/fact-integrity.md` に、この例外を書き足した）。利用者の指示 (2026-12-01「機械ではなくマシンと書いて」)。
- review-skill の指摘で 2 か所を直した。`references/tech-writing.md` 冒頭の上書き表の案内先を、実体のあるこのファイル内の表に直した。`scoring.json` の `relation_to_pass_rule` にあった、定義の無い「独立 3 回の中央値」を、pass_rule の実際の条件（5 軸の合計が min_total 以上）に直した。

## [0.2.4-local] 追記 - 2026-11-05

- 対象を散文に限り、スライド(pptx)の文面には使わない旨を `SKILL.md` の冒頭と description に追記した。スライドの日本語は、同じリポジトリの `.claude/skills/slide-japanese-review/` で点検する(体言止め・箇条書きを減点しない基準)。上流の本文は変更していない。

## [0.2.4-local] 追記 - 2026-10-30

- スキルフォルダ直下の `README.md` / `README.en.md` を `references/upstream-readme.ja.md` / `references/upstream-readme.en.md` へ移した(内容は変更なし)。
- `SKILL.md` のコアルール D と「採点範囲」節の長い段落を `references/fact-integrity.md` へ、技術文書モードの上書き表を `references/tech-writing.md` へ移した(内容は変更なし)。
- `blocker_checks` の項目数の記述を 5 項目（帰属誤り・属性の過小断定・指示文のメモ書き化・意味の一意性・意味の伝達）に統一した。
- 以下の履歴で言及する `select-slop-viewpoints` は、同じリポジトリの `.claude/skills/select-slop-viewpoints/` にある兄弟スキルである。

## [0.2.4-local] - 2026-10-15 (ローカル翻案・upstream 未反映)

### 追加

- `criteria/scoring.json` に `confirm_rule`(確定の条件)を追加した。合格した資料を確定する時の追加の条件で、3 つからなる。`agency` と `concreteness` が各 10 点、`stance`・`rhythm`・`reduction` が各 7 点以上、`single_meaning` と `conveyance` の指摘が 0 件。
- 意味の一意性と意味の伝達(全文が 1 通りにだけ読め、非専門の読み手が言い直せる状態)を、文書の種類を問わず確定の条件にした。
- 採点者は、確定条件に影響する指摘と、軽微な指摘(1 点未満の好みの差)を分けて返す。軽微な指摘は確定を妨げず、確定条件に影響しない指摘のために再採点を重ねない。指摘が往復する時の扱いも `SKILL.md` に書いた。
- `select-slop-viewpoints` の出力 JSON に `confirm_rule` を引き継ぎ、検査を追加した。
- `pass_rule`(合格点 35・3 回の中央値)・5 軸・blocker の定義は変えていない。
- 理由: 日本語の計画書を満点(50 点)になるまで採点し続けたところ、25 回を超えても 47〜49 点を往復して確定しなかった。採点者は毎回、前回直した箇所とは別の軽微な指摘を 1〜3 件出し、「主体を明示する」と「同じ主語の文頭を続けない」が段落ごとに逆向きの指摘として往復した。満点を条件にすると、好みの差で確定が止まり続ける。確定を止めるのは、主体と具体性の欠落と、読み方が割れる文・言い直せない文に絞った。

## [0.2.3-local] - 2026-10-08 (ローカル翻案・upstream 未反映)

### 追加

- `blocker_checks` に `conveyance`(意味の伝達)を追加した。その文だけを読んだ非専門の読み手が、誰が何をどうしたかを言い直せない文を、スコアに関わらず最優先で是正する。型は `predicate_missing`(名詞止めや実演・説明の名詞止めで何がどうなったかを言わない)・`term_unexplained`(説明の手段が無い語)・`calque_wording`(英語の字面訳。語の対応は新規の `criteria/calque-terms.json`)・`subject_predicate_fit`(主語と述語が組み合わない)。
- `single_meaning` との線引き: 読み方 A・B を具体的に 2 つ挙げられる文は `single_meaning`、1 通りも読めない文と語が元の意味でない文は `conveyance`。同じ文に両方を付けない。
- `SKILL.md` の説明の段落、クイックチェック、修正の優先順位の 0 番、`select-slop-viewpoints` の blocker 一覧と全ての種類の blocker にも追加した。
- スコア・`pass_rule`・5 軸は変えていない。
- 理由: 「〜の予約状況。」で終わる要約、「手元の名簿」のような字面訳、「部品が加わった」型の文が、`single_meaning`(読み方を 2 つ挙げられる文だけが対象)にも文体の採点にも掛からず、読んでも何も伝わらないまま残った。

## [0.2.2-local] - 2026-10-08 (ローカル翻案・upstream 未反映)

### 追加

- `blocker_checks` に `single_meaning`(意味の一意性)を追加した。主語・述語・目的語が読み取れない文、「対応する」のように状態と方針の両方に読める語、「のみ」「〜向け」の限定の脱落、変化に見える書き方のために、文書の対象読者が書き手の意図と違う事実に取る文を、最優先で是正する対象にした。レビュアは割れる文ごとに読み方 A・B と書き手の意図を示す。読み方を 2 つ挙げられない文、日本語で自然な主語の省略で別の事実に取られないものは対象にしない。
- `SKILL.md` のクイックチェックと修正の優先順位の 0 番、`select-slop-viewpoints` の blocker 一覧と全ての種類の blocker にも追加した。
- スコア・`pass_rule`・5 軸は変えていない。
- 理由: 製品の対応状況を書いた要約で、1 つの文が「今使える」とも「対応する方針」とも読め、別の事実に取られる誤りが繰り返し見つかった。既存の `agency` 軸と R01 は「誰が何をしたか」を見るが、読み方が 2 通りに割れる文を止める基準が無かった。

## [0.2.1-local] - 2026-10-07 (ローカル翻案・upstream 未反映)

### 追加

- `blocker_checks` に `instruction_echo`(指示文のメモ書き化)を追加した。依頼者の指示にある言い回し(括弧書きのラベル、「〜のタブにある」のような画面の案内)が、読み手向けの語に直されないまま見出し・固定文・本文に出る誤りを、スコアに関わらず最優先で是正する。生成 script の固定の見出し・固定文も対象に含める。

## [0.2.0.1-local] - 2026-09-25 (ローカル翻案・upstream 未反映)

公式 skill authoring の「100 行を超える参照ファイルには先頭に目次」に合わせた。本文の変更は無い。

### 追加

- `references/examples.md` / `references/tech-writing.md`: 先頭に目次（`## 目次`）を追加。`phrases.md` / `structures.md` は既に番号付きのリンク目次があるため変更なし。

## [0.2.0-local] - 2026-07-16 (ローカル翻案・upstream 未反映)

技術文書モードを追加。

### 追加

- `references/tech-writing.md`: 日本語技術文書(書籍の章、記事、解説文)の文章規範。整形、段落と論証の構成、論証の厳密さ、読み手の負荷管理、視点と語り、演出の抑制、LLMっぽい表現の禁止、冗長の排除、見出し、読者への誠実さ。
- SKILL.md に「技術文書モード」節: ブログ前提コアルール(伝聞・毒・中間温度・一人称・語尾崩し・「」制限・アカデミック自称禁止)の上書き表と reference への導線。

## [0.1.1] - 2026-06-10

READMEの書きぶりを整理。

### 変更

- 日本語READMEを、説明先行から使い方先行に変更
- 英語READMEも同じ構成に更新
- READMEの使い方を、実際にClaudeへ投げるプロンプト例中心に変更
- SKILL.mdのdescriptionと冒頭を少し短くした
- note本文と照合し、一人称の消失・一般論化・黙読時のリズム確認を補強

### 修正

- structures.md に残っていた「family 5/6」表記を「系統5/6」に統一
- SKILL.mdのチェックリストにだけあった「熱量」を phrases.md の偏愛語リストにも追加
- このファイルの日付区切りを em-dash からハイフンに変更

## [0.1.0] - 2026-06-01

初版。

### 含まれるもの

- 日本語のAI臭パターンを構造6系統と語彙8系統に整理
- AI版/人間版の対比例17本
- false agency、必殺技造語、無害さチューニング、英語ネイティブ思考の漏れなど、日本語特有の症状を反映

### 元ネタ

- [hardikpandya/stop-slop](https://github.com/hardikpandya/stop-slop): 構造とフロントマター形式
- [noteの記事「その文章、AIに書かせただろ」](https://note.com/ikora/n/n0bbb2828b91e) (だいち | GENSHI AI): 日本語パターンの分類と実例
