# 全文読みの報告 4 / 4（CR-196: 自前と Anthropic のレビュー skill を比べて寄せる）

公式の prompt-audit の手引き（Claude Code 2.1.354 に同梱。sha256 は comparison.md）を別エージェントに全文読ませて実行した返り。文は返りのままで、端末の絶対パスだけ相対に直した。当てた物と当てなかった物は decisions.md。

# prompt-audit 報告: minimal-first-development

## 結論
- 指摘は 3 件で、処置はすべて flag です。提案する diff は空です。
- 一番重いのは、節 C（直している途中）と、不合格の後の進め方の共通の決まり `review-conflict-policy.json` の loop_policy との食い違い 2 件（F1・F2）です。どちらを変えても審査の門の範囲が変わるので、rewrite にせず flag にしました。
- 強調語・思考の足場・モデル向けの古い回避策・壊れた参照先は、見つかりませんでした。
- 群ごとの件数は次のとおりです。

| 群 | 件数 |
|---|---|
| Group 1 | 0（1g・1h は not applicable） |
| Group 2 | 2（F1・F2） |
| Group 3 | 1（F3。Low） |
| Group 4 | not applicable（リクエストを組むコードも subagent の定義も無い） |

This audit did not run your code or prompts, so it has not measured what any change does on your project. Test each change before you rely on it.

.env files, credential files, private keys, and a coding agent's settings and MCP files are outside this audit, so a prompt or model ID kept in one may not have been checked.

## 前提
- **プロジェクトのルート**: `.`
- **範囲**: `.claude/skills/minimal-first-development/`
- **対象モデル**: `claude-opus-5-6`（依頼の指定）
- **symlink**: 範囲内には無し。リポジトリ内では `./.tmp/work/t1-cr158/.tools` の 1 件だけで、読んでいません。
- **git**: 2.54.0。手引きの事前確認は全部通り、履歴を使えました。

## 読んだ file
全文を読んだ物:
- `.claude/skills/minimal-first-development/SKILL.md`（83 行、9,730 バイト）。skill のフォルダにあるのはこの 1 file だけです。
- 手引き `prompt-audit.md`（330 行）
- `.claude/skills/_shared/best-practices/general/incremental-design.json`（369 行）
- `.claude/skills/_shared/best-practices/index.json`（141 行）
- `.claude/skills/_shared/review-conflict-policy.json`（110 行）

一部だけ読んだ物:
- 手引きの `shared/model-migration.md`: Opus 5.6 の節は全文、Opus 5 と 5.5 は挙動の変化の節を中心に
- `.claude/knowhow.json`: KH-0020（最初は単純に作る）と KH-0030（指摘の直しで膨らむのを止める）
- `.claude/skills/_shared/compliance-status.json`: CR-107・CR-147・CR-175 の該当行
- `.claude/skills/agent-harness-bootstrap/provenance.json`: この skill の要素
- `.claude/skills/review-gate/SKILL.md`、`.claude/skills/review-skill/SKILL.md`、`.claude/skills/_shared/tool-and-description-rules.json`、`docs/pages/skills-index.json`: 関係する行

CLAUDE.md と AGENTS.md は、読み込み済みの本文で照合しました。

## 手順から外れた点
- 最初の呼び出しで、手引きの事前確認の前に、素の `git log` と `git status` を実行しました。後で `git check-ignore` も使いました。どれも手引きの許可外です。
- git の指定の環境変数を、一部の呼び出しで行頭でなく `export` で渡しました。
- ルート全体への内容表示の検索と、除外の指定が無い再帰の grep を、それぞれ 1 回使いました。手引きは file 名だけの検索を求めています。監査の対象外の file の行は、判断に使っていません。
- 手引きの外の確認として、公開記事の Fowler「Yagni」を WebFetch で 1 回見ました。
- Signals の検索は、英語の代表的な表現をまとめた式と、日本語の相当表現で行いました。全行の正規表現をそのまま流してはいません。日本語の文は通読で判定しました。

## 指摘

### F1. 次のレビューの範囲を「事実の指摘」だけに絞る文が、同じ審査をやり直す決まりと食い違う
- **場所**: `.claude/skills/minimal-first-development/SKILL.md:67`
- **引用**: 「決め直した版で事実の指摘が解けているかだけを次のレビューで確かめる。」
- **食い違う相手**:
  - `.claude/skills/_shared/review-conflict-policy.json:68`（R2）「FAIL なら指摘を直して同じ審査をやり直し、PASS まで回す。重大な指摘が 0 件の FAIL（点だけ不足、medium・low だけ）も同じ。」
  - `.claude/skills/review-gate/SKILL.md:119`「FAIL → findings を修正して同じ工程を再レビュー。PASSするまで次工程に進まない。」
- **パターン**: Group 2「Instructions that contradict each other」
- **誤りと言える理由**: 節 C は計画や変更のレビューの周回で使うので、review-gate の周回と同じ場面に当たります。文字どおり読むと、最小の版を決め直した後の審査は一部の指摘の確認だけで済み、設計が変わったのに全観点の審査を受けません。
- **新旧（blame）**: SKILL.md:67 は 2026-12-11（b5b742b）、R2 は 2026-12-01（bc3ef1e）。新しいのは skill の側ですが、そちらに揃えると門が緩みます。
- **確度**: High
- **処置**: flag。決めることは「決め直した後の審査を全観点で行うか、絞ってよいか」です。
- **全観点に揃える時の文の候補**:
  - 旧: 「決め直した版で事実の指摘が解けているかだけを次のレビューで確かめる。」
  - 新: 「決め直した版は、同じ審査をもう一度全観点で受け、前の回の事実の指摘が解けていることも確かめる。」
- **既存の課題**: CR-175（節 C に残る軽い指摘 6 件を直す）の (2) と同じ点です。CR-175 は open、順位は 107 です。

### F2. 作成者が指摘を「推測」に分けて直さずに置く手順が、loop_policy と食い違う
- **場所**: `.claude/skills/minimal-first-development/SKILL.md:64`
- **引用**: 「推測の指摘は、A の 4 の表に『どうなったら足すか』を書いて記録し、今は足さない（`solve-current-problem`）。」
- **食い違う相手**（いずれも `.claude/skills/_shared/review-conflict-policy.json`）:
  - `:68` の R2（F1 の引用）
  - `:70`（R4）「作成者が自分で S1 を成立させて指摘を範囲の外に分け直すことはしない。」
  - `:76`（harm_rule）「害の有無を決めるのは審査役と見直し役だけで、作成者・呼び出し元は指摘を外さない。」
  - `:93` も、correctness に関わらない指摘を、兆候が出るまでは直すと明記しています。
- **パターン**: Group 2「Instructions that contradict each other」
- **誤りと言える理由**: skill は「〜の恐れ」「将来〜」の指摘を、直す側が分類して見送るよう求めます。共通の決まりは、審査の中でその分類を直す側にさせません。
- **揃っている部分**: SKILL.md:64 には、安全・セキュリティ・データの消失を防ぐ指摘を推測として扱わない、という除外があります。
- **新旧（blame）**: SKILL.md:64 は 2026-12-11、R2 と R4 は 2026-12-01、harm_rule は 2026-12-17。相手側に古い物と新しい物があり、履歴だけでは決まりません。どちらも利用者の指示に由来します（KH-0030 と KH-0014）。
- **確度**: Medium。R4 の禁止は S1 の判定、harm_rule は同じ兆候がまた出た後の審査が対象で、すべての審査で正面からぶつかるわけではありません。
- **処置**: flag。決めることは「合否のある審査で、推測の指摘を見送る判断を誰がするか」です。
- **審査側に寄せる時の文の候補**（:64 の末尾に足す）: 「合否を返す審査の中では、推測に当たると考える指摘を自分で外さず、理由を付けて審査役か見直し役に判定を求める（`_shared/review-conflict-policy.json` の loop_policy。無い環境ではこの文を読み飛ばす）。」
- **既存の課題**: CR-175 の 6 件には入っていません。新しい指摘です。

### F3. description の前半と argument-hint に節 C の働きが出ていない
- **場所**: `.claude/skills/minimal-first-development/SKILL.md:3`、`:5`
- **引用**: 「作る前に、解く問題と最小の版と『どうなったら足すか』の合図を決め、既存の物は『今使われている／推測で足した／使われていない』に分けて削る候補を出す。」／「[作る物の説明 | 点検する対象のパス]」
- **パターン**: Group 3 の説明不足に近いものです。表の行にそのまま当たるわけではありません。
- **理由**: 本文は 3 つの場面を扱いますが（:13）、description の説明の文は 2 つだけです。ただし同じ :3 に、発話例「レビューの指摘を直すたびに大きくなっていないか見て」があり、呼び出しの手がかりは残っています。
- **確度**: Low
- **処置**: flag（任意）
- **足すなら**:
  - description の「削る候補を出す。」の後に「レビューの指摘を直している途中は、増えた分を最小の版と比べ、膨らんでいたら決め直す。」
  - argument-hint は「[作る物の説明 | 点検する対象のパス | 直している計画や変更]」
- **合わせて直す所**: `docs/pages/skills-index.json:152` の説明と、`provenance.json` の summary も節 C に触れていません。
- **既存の課題**: CR-175 の (5) と同じ点です。

## 問題が無かった点
- **参照先**: カタログと `index.json` は実在し、:13 の「1 つ上のフォルダ」も正しいです。
- **観点の ID**: 本文が使う 11 個の短い ID は、カタログの 11 項目と全部一致します。接頭辞を省くことは :13 に書いてあります。レビュー側から逆引きできない点は CR-147（ベストプラクティスの参照を検査する）が扱っています。
- **節の間の参照**: 「A の 3」「A の 4 の表」「A の 1〜4」「下の 3 つ目」は、どれも正しい場所を指します。
- **コマンド**: 本文の `git log`・`git ls-files`・`wc` は allowed-tools と合っています。
- **決まりとの整合**: KH-0020、カタログを公式準拠の採点に使わない決まり（index.json の policy）、削除を利用者の判断とする決まりと一致します。
- **:60 の `<!-- KH-0030 -->`**: `knowhow.json` の `must_contain` が見ている印なので、消せません。
- **:48 の「削除・統合はこの skill では行わない」**: 理由つきの門で、対象の操作も名指しされているので、指摘にしません。
- **:38 の例と番号つきの手順**: 例は 1 つだけですが害は見当たりません。手順は順番に意味があります。
- **:80 の Fowler の確かめ方**: 記事に同じ趣旨の勧めがありました。要約モデル経由の確認で、原文との逐語の照合はしていません。

## 手引きのパターン外で気づいた点（CR-175 に記録済み）
- **:67**: 「増えた物の多くが」のしきい値が決まっていません（CR-175 の (1)）。
- **:66・:69**: C から直接始めた時に、最小の版・参照する実装・計画ファイルが無い場合の扱いがありません（(3)・(4)）。
- **:13**: 場面を挙げる順と、節 A・B・C の並びが違います（(6)）。

## 未確認
- カタログの引用文・sha256・ライセンスと、各出典の原文との一致。
- カタログの検査 script と、skill の動作（手引きに従い、何も実行していません）。
- この skill が session の一覧に説明つきで載るかどうか（設定の file は監査の対象外です）。
- F1・F2 の食い違いが、実際の審査で不具合を起こした例があるかどうか。
- 今の内容に対する review-skill の PASS の記録があるかどうか。

F1〜F3 のどれかを直す時は、AGENTS.md の決まりにより、commit の前に review-skill の再審査が要ります。F1 と F3 は CR-175 で直せます。F2 は CR-175 に足すかどうかを決めてください。
