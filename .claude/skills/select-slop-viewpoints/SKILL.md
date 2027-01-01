---
name: select-slop-viewpoints
description: |
  作る資料の種類（ブログ・体験記、イベント参加報告資料、調査・分析レポート、技術文書など）に応じて、
  stop-ai-slop-jp の観点（コアルール 14 項目・採点 5 軸・blocker）のうち、どれをどう使うかを選び、
  JSON で返す。観点の目録と、種類ごとの選択は構造化データ（criteria/*.json）にあり、
  レビューを行う別エージェントにこの JSON を渡して、種類に合った観点だけで採点させる。
  日本語の資料を書く前と確定前のレビューで、その資料にどの観点を当てるかを決める時に使う。
  使わない場面: 文章の採点そのもの、AI 臭い文章の書き直し（stop-ai-slop-jp を使う）、事実の裏取り、スライドの文面（slide-japanese-review）。この skill は観点を選んで JSON を返すだけで、採点も書き直しもしない。
  Trigger phrases: '資料の種類に合わせて stop slop の観点を選んで', '報告資料の AI 臭レビューの観点',
  'ブログと報告資料で観点を切り替えて', 'stop-ai-slop の観点を JSON で', 'select slop viewpoints'.
allowed-tools: Read Glob Grep Bash(python .claude/skills/select-slop-viewpoints/scripts/select_viewpoints.py --list) Bash(python .claude/skills/select-slop-viewpoints/scripts/select_viewpoints.py --validate)
argument-hint: "資料の種類の id（blog / event-report / analysis-report / tech-doc ほか）"
metadata:
  provenance: domain-prompt
  version: "1.2.6"
  history: |
    1.2.6 (2027-01-01) 技術文書のリズムの見方を、stop-ai-slop-jp の scoring.json に足した正本にそろえた（CR-197）。同じ問いに答える項目の形のそろいは減点せず、長い文の連続・同じ文末の連続・言い換えの反復を減点する。種類と文書が合わない時は点を確定させない。ほかの種類・配点・合格点は変えていない。
    1.2.5 (2027-01-01) 規則 1〜5・8・9 の要約を、直した stop-ai-slop-jp に合わせ、文の水準の観点（japanese-naturalness.json）の引き方を全種類の notes に足した（CR-257）。分析レポートと技術文書の R08 に、残してよい否定の条件を書いた。配点・合格点は変えていない。
    1.2.4 (2026-12-30) 事前の許可を、シェルの全部から、読むだけの `--list` と `--validate` に絞った（CR-253）。観点・配点・合格点は変えていない。
    1.2.3 (2026-12-28) `other_ids` の例の番号を、共通の形へ移した文書の観点 JSON の id に直した（CR-82）。使う観点・配点・合格点は変えていない。
    1.2.2 (2026-12-27) event-report の attribution 軸に、採点者へ渡す原文（`materials`）と、渡せない時は「未確認」と書くことを足した（CR-233）。軸の問い・配点・合格点は変えていない。
    1.2.1 (2026-12-26) G3 の exceptions への追記が「編集しない」の例外だと書き、終了コード 1 の見分け方と、対になる項目は ID だけを渡すことを直した。偏見や差別につながる表現を、点と合否を変えずに必ず直すよう求める 1 文を、採点者への指示に足した（CR-223）。
    1.2.0 (2026-12-26) 選んだ JSON に、使う軸と blocker に当たる日本語の基準の項目（ID・文・確かめ方）を入れた。やさしい日本語の項目は `--plain` の時だけ渡す。前提の節を足し、採点者が読んでよい file の書き方を JSON の指示とそろえた。
    1.1.3 (2026-12-25) conveyance の例の英語名を丸括弧から鉤括弧に替えた（scoring.json の写し）。instruction_echo の差分・規則 15〜24 の扱い・blocker の検査の範囲・採点者が読んでよい file の説明を、実際に合わせた。
    1.1.2 (2026-12-10) 同じ文末の連続（規則 23）を全種類の notes に入れた。
    1.1.1 (2026-12-09) scoring.json に増えた blocker（parenthetical_note・spoken_language・repeated_caveat）を目録と全種類に足した。
    1.1.0 (2026-11-26) 確定の判定で軸を置き換えた種類の読み替えを event-report の notes と本文に追記。instruction_echo の位置づけを scoring.json の事実に合わせて訂正。使用例・終了コード・評価シナリオを追加。
    1.0.0 (2026-10-07) 初版。
---

# 資料の種類に応じた stop-ai-slop-jp の観点の選択

`stop-ai-slop-jp` はブログ・体験記を前提にした規則と採点基準を持つ。報告資料や技術文書にそのまま当てると、構造や口調が種類の約束事と食い違う規則（例: 報告資料の「3 項目並列を疑う」、技術文書の「語尾を崩す」）が、誤った指摘を生む。この skill は、**種類ごとに使う観点を構造化データで決め、選んだ結果を JSON で返す**。規則の本文は `stop-ai-slop-jp` が正本で、この skill は選択だけを持つ。

対象: $ARGUMENTS

## 使う場面

- 日本語の資料を書く前と、確定前のレビューで、「この資料にどの観点を当てるか」を決めたい時。
- レビューを別エージェントに依頼する時（採点者に、種類に合った観点の JSON だけを渡したい時）。

## 前提

- Python 3（標準ライブラリだけ）。
- `stop-ai-slop-jp` の skill が、この skill の隣のフォルダにあること。script が `SKILL.md`・`criteria/scoring.json`・`criteria/japanese-writing.json`（日本語の基準のカタログ）を読む。別の場所にある時は `--stop-slop-dir <フォルダ>` で渡す。
- `stop-ai-slop-jp` が無ければ観点を選べない。終了コード 2 で止まるので、入れるか場所を渡すように依頼者へ伝え、観点を推測で作らない。
- 事前に許可してあるのは、リポジトリ直下から `python .claude/skills/select-slop-viewpoints/scripts/select_viewpoints.py --list` か、同じ形の `--validate` を、ほかの引数を付けずに打つ時だけ。観点を選ぶ手順 2 と試験は、実行の前に利用者の確認が出る。

## 手順

1. **資料の種類を決める。** 依頼者の宣言を優先する。決められなければ依頼者に聞く（推測で決めない）。種類の一覧は `python scripts/select_viewpoints.py --list`（この skill のフォルダ基準。リポジトリ直下からは `.claude/skills/select-slop-viewpoints/scripts/select_viewpoints.py`）。
2. **観点を選ぶ。** `python scripts/select_viewpoints.py --doc-type <id> --output <path>`。日本語が母語でない人を読み手に含む文書か、できるだけ平易に読ませたい文書の時だけ `--plain` を付ける。依頼文か文書の中身から決め、分からない時は付けず、付けなかったことを合否と一緒に報告する。出力 JSON は次を持つ。
   - `rules`: 14 規則それぞれの扱い（`apply` 適用 / `skip` 指摘しない / `modify` 条件付きで変えて適用 / `conditional` 条件の範囲だけ適用）、条件（`condition`）、`skip` の受け持ち先（`covered_by`）。
   - `axes`: 使う 5 軸の質問文・1/5/10 点の anchor・配点。種類ごとの調整（`override`）があれば、根拠・緩めない点・減点が残る反例を含む。資料のほかに要る物がある軸は `materials` を持つ（今は `event-report` の attribution の原文だけ）。
   - `blockers`: 点に関わらず最優先で是正する項目。
   - `japanese_items`: 使う軸と blocker に当たる、日本語の基準の項目（ID・題・文・確かめ方）。`stop-ai-slop-jp` の対応表から引くので、この skill には写しを持たない。種類による差は、使う軸の差から出る（`event-report` は stance を使わないので、その項目も入らない）。`other_ids` は別のカタログの項目（例: `technical-documentation.doc-66`）の番号だけを持つ。`plain` は、`--plain` を付けた時は、やさしい日本語の項目と、対になる一般の項目の ID と、指摘の置き場を持ち、付けない時は `applied: false` と当てる場面だけを持つ。対応表の無い版の `stop-ai-slop-jp` では `null`。
   - `pass_rule`: 合格点（`stop-ai-slop-jp/criteria/scoring.json` と同値）。
   - `confirm_rule`: 合格した資料を確定する時の追加の条件（`scoring.json` と同値。無ければ `null`）。
3. **採点者に渡す。** レビューを行う別エージェント（作成者とは別）に、資料と、手順 2 の JSON と、`stop-ai-slop-jp` のフォルダのパスの 3 つを渡す。`axes` に `materials` を持つ軸がある時だけ、そこに書かれた物も渡す（`event-report` では、報告の元になった発表資料や公式ページの写しなどの原文）。渡した原文と、用意できなかった原文の一覧も採点者に伝える。用意できなかった分は、採点者が原文とのずれを「未確認」と書く。これ以外は渡さない。採点者は、JSON の文がパスを挙げる file（`references/tech-writing.md`・`criteria/calque-terms.json` など）をそのフォルダから読んでよい。実装の経緯や会話履歴は渡さない。採点者は JSON の `instructions_for_scorers` に従い、`skip` の規則は指摘せず、`modify`・`conditional` は条件の範囲だけで適用する。
4. **点と合否。** 出力 JSON の `procedure`（独立 3 回の中央値で合否を決める `verdict_rule`、文体だけを採点する `scoring_scope`、反論の扱い）に従う。blocker は点に関わらず是正する。確定する時は `confirm_rule` の条件（主体性と具体性が各 10 点、他の軸が良の帯、意味の一意性と意味の伝達の指摘が 0 件）も満たし、指摘は確定条件に影響するものと軽微なものに分けて返す。採点者が「未確認」と書いた文は、3 回分をまとめて、合否と一緒に利用者へ報告する。採点者が「種類の不一致」と返したら、点と合否を出さず、依頼者に種類を選び直してもらって手順 1 からやり直す。未確認が残る間は、点が条件に届いていても確定したと報告せず、原文で確かめるか、未確認のまま使うかを利用者に決めてもらう（原文を渡さないと、限定を強めた文があっても高い点が出るため）。`confirm_rule` は `scoring.json` の文面のまま出力に入り、「他の軸」は stance・rhythm・reduction と書かれている。軸を置き換えた種類（`axes` に `replaces` を持つ軸がある。例: `event-report` は stance を attribution に置き換える）は、置き換え後の軸（attribution・rhythm・reduction）を各 7 点以上として判定し、置き換え前の軸（stance）の点は求めない。この読み替えは該当する種類の出力 JSON の `notes` にも入る。

## 使用例

- 利用者「イベント参加報告の資料を確定前にレビューしたい。観点を選んで」→ 種類を `event-report` と確認し、`select_viewpoints.py --doc-type event-report --output <path>` を実行して JSON を保存し、別エージェントの採点者に資料と JSON と `stop-ai-slop-jp` のフォルダのパスと、報告の元になった原文を渡す。→ 採点者は attribution 軸を含む 5 軸で採点し、R10 は指摘しない。
- 利用者「この記事、AI 臭くないか見て」（種類の宣言なし）→ 推測で種類を決めず、「ブログ・体験記、イベント参加報告資料、調査・分析レポート、技術文書のどれか」を聞く。→ 回答の種類で上の手順を行う。

## 終了コードと失敗時の対処

- 終了コード 0: 成功。1: `--validate` の検査の不合格。2: 使い方の誤り・未知の種類・入力が読めない・選択時に基準の検査が不合格・`plain_profile` の無い版での `--plain`・`--plain` を `--list` か `--validate` と一緒に付けた。
- 入力が読めない（2）: 標準エラーに出た file を確かめる。`stop-ai-slop-jp` の file なら「前提」の節のとおり場所を渡す。
- `--output` の書き込みの失敗（無いフォルダなど）: Python のエラーの表示と終了コード 1 で終わり、file はできない。`--validate` を付けていない時に 1 で終わったら、まず出力先のフォルダを確かめ、無ければ作ってやり直す。フォルダがあるなら、出たエラーの文（基準の JSON の欄の欠けなど）を直す。
- 未知の種類（2）: 標準エラーに使える種類が出るので `--list` で確かめ、依頼者に選び直してもらう。種類を勝手に近いものへ置き換えない。
- 基準の検査が落ちた（選択時の 2、または `--validate` の 1）: 出力された違反を読み、`criteria/*.json` を根拠付きで直して `--validate` を再実行する。検査を通すために規則の扱いや根拠を緩めない。直せなければ選択結果を出さず、違反の内容を依頼者に報告する。

## 資料の種類（汎用）

| id | 資料 | 規則の扱いの要点 |
|---|---|---|
| `blog` | ブログ・体験記 | 規則 1〜14 と 5 軸を `stop-ai-slop-jp` の定義どおりに使う |
| `event-report` | イベント参加報告資料 | 帰属と限定（`attribution`）を主軸にする。反証可能な主張は所感・示唆の節だけ。口語の評価語と雑談調の伝聞は使わず、出所と確度を書く。3 項目並列は `skip` |
| `analysis-report` | 調査・分析レポート | 確度を示すヘッジと、確度を添えた代替仮説の併記を slop として指摘しない |
| `tech-doc` | 技術文書 | 口語の評価語・毒・語尾のムラは `skip`。リズムの軸は、同じ問いに答える項目の形のそろいを減点しない見方に替える。整形は `stop-ai-slop-jp/references/tech-writing.md` に従う |

この JSON が扱いを決めるのは規則 1〜14。規則 20〜22 は `blockers`、規則 23 は `notes` に入る。規則 15〜19（読点・文の長さ・語順・結論の先出し・表記の統一）と 24（直した後の見直し）は、規則としては採点者に渡さず、書く時と直した後に `stop-ai-slop-jp` の側で使う。ただし 15〜18 に近い内容は、使う軸と blocker に当たる項目（文の長さ・語順・読点の目的など）として `japanese_items` に入る。当たる軸か blocker が無い指摘は軽微な指摘にし、点と合否を変えない。`stop-ai-slop-jp` の「直す時の守り」は直す側で使い、文の水準の癖の観点（`stop-ai-slop-jp/criteria/japanese-naturalness.json`）は、全種類の `notes` から引く。

扱いは**提案値**。使って食い違えば、根拠を付けて `criteria/doc-types.json` を直す（下記）。

## 種類を足す・扱いを直す

1. `criteria/doc-types.json` に種類を足すか、規則ごとの扱いを直す（リポジトリ固有の種類は `criteria/doc-types.local.json`。汎用の id と衝突させない）。
2. 全 14 規則に扱いを付け、`blockers` に `scoring.json` の `blocker_checks` の id を全件入れる。`skip` には `covered_by`（別の規則・軸・検査、または外す理由）、`modify` と `conditional` には `condition` を必ず書く。
3. 軸の問い・anchor・閾値を調整する時は、`axis_overrides` に `ground`（どの指示とどの基準がどう食い違うか）、`keeps`（緩めない点）、`counter_examples`（調整後も減点が残る例を 2 件以上）を書く。基本の軸を別の軸に置き換える時は、`axis_replacements` に同じ 3 項目を書く。
4. `python scripts/select_viewpoints.py --validate` と `python scripts/tests/run_tests.py` を通す。

## 緩めない保証

- 合格点は `scoring.json` の `pass_rule.min_total` と同値で、種類ごとに変えない。確定の条件（`confirm_rule`）も種類ごとに変えない。
- `agency`・`concreteness` は読み替えない規定（`stop-ai-slop-jp` の G3）がある repo では、その軸を調整する種類を `scoring.json` の G3 の `exceptions` に根拠付きで残す。残っていなければ検査が落とす。この 1 欄への追記だけは、下の「他の skill との関係」の「編集しない」の例外で、G3 の文や軸・合格点は変えない。
- 種類が `inherit_profile` を持つ時は、その profile の `guards`・`finding_labels`・`scope`・`rebuttal_rule` が出力 JSON の `inherited_profile` に入り、採点者に渡す JSON だけで足りる。
- blocker は全ての種類で残す。`scoring.json` の `blocker_checks` の全件を、種類ごとの `blockers` に入れる。検査が欠けを落とすのは `misattribution` と `audience_underassertion` だけなので、残りは種類を足す・直す時に自分で確かめる。帰属誤り・属性の過小断定は `stop-ai-slop-jp` の `blocker_checks` と同じ文。指示文のメモ書き化（`instruction_echo`。依頼文の言い回しや作業用の語の漏れ）も `blocker_checks` にある項目だが、この skill の文は定義を言い換えて広げたもの（差分: 「生成物の内部の語」と、例の「作業用のファイル名」を足し、画面の案内の例の語句を省いた）。意味の一意性（`single_meaning`。文の読み方が 2 通りに割れて、読み手が別の事実に取る誤り）と意味の伝達（`conveyance`。その文だけを読んだ非専門の読み手が、誰が何をどうしたかを言い直せない誤り）は `stop-ai-slop-jp` の `blocker_checks` と同じ定義。丸括弧の補足（`parenthetical_note`）・話し言葉（`spoken_language`）・注意書きの繰り返し（`repeated_caveat`）も同じ定義で、`stop-ai-slop-jp` のコアルールの規則 20〜22 にあたる。同じ文末の連続（規則 23・EN-01）は blocker ではないが、規則 9 を省く種類 (技術文書など) も含めて全ての種類で見る (各種類の notes に書いた)。
- `skip` にできるのは最大 5 規則。false agency・偏愛語・横文字メタファー・記号のアーティファクト（R01・R11・R12・R14）は、`skip` にも `modify`・`conditional` にもできない（`apply` のみ）。基本の 5 軸を別の軸に置き換える時は、根拠（`axis_replacements`）が要る。
- 種類の調整は根拠と反例が無ければ検査が落とす。基準を緩めるだけで合格させない（`scoring.json` に `conflict_policy` があればそれに従い、無ければ `procedure.scoring_scope` の 3 項目目に従う）。

## 他の skill との関係

- `stop-ai-slop-jp`: 規則の本文・採点軸・リファレンスの正本（第三者 OSS の vendoring。この skill からは編集しない。例外は、上の「緩めない保証」の G3 の `exceptions` への追記だけ）。
- ブログ記事の総合レビュー用の skill（例: `review-blog`。リポジトリにある場合）: 品質・有用性・コンプライアンス等を見る別の目的で、文体の観点の選択はしない。重複しない。

## 評価シナリオ（skill 無しとの比較）

1. `event-report` の選択: skill 有りは出力 JSON に R10 の `skip` と attribution 軸と、確定の読み替えの `notes` が入る。skill 無しで stop-ai-slop-jp を直接当てると、3 項目並列が指摘され、stance 軸で報告内容が減点され、確定が判定不能になる。
2. 種類の宣言が無い依頼: skill 有りは種類を聞き返す。skill 無しは暗黙にブログ前提で採点し、技術文書の語尾や報告資料の整形を誤って指摘する。
3. 根拠なしの緩和の拒否: 規則の扱いを根拠なしに `skip` へ変えた `criteria/doc-types.json` で `--validate` を実行する。skill 有りは exit 1 で止まる。skill 無しなら、合格させるために基準を緩めた採点が通る。

## 試験

`python scripts/tests/run_tests.py`（標準ライブラリのみ）。目録の見出し語が `stop-ai-slop-jp/SKILL.md` に含まれること、全ての種類の検査と出力（14 規則・5 軸・配点の合計・合格点・blocker）、根拠の無い調整や受け持ち先の無い `skip` を検査が落とすこと、公開版に固有名詞が無いこと、使う軸と blocker に当たる日本語の基準の項目が出ることを確かめる。
