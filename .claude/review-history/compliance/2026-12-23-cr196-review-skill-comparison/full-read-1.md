# 全文読みの報告 1 / 4（CR-196: 自前と Anthropic のレビュー skill を比べて寄せる）

公式の prompt-audit の手引き（Claude Code 2.1.354 に同梱。sha256 は comparison.md）を別エージェントに全文読ませて実行した返り。文は返りのままで、端末の絶対パスだけ相対に直した。当てた物と当てなかった物は decisions.md。

# prompt-audit の結果（レビュー系 8 skill）

## 前提
- 対象のモデル: claude-opus-5-6（依頼の指定）。範囲: `.claude\skills\` の 8 skill。ファイルの変更はしていない。
- Group 3（tool の定義）と Group 4（API の要求コード）は対象外（該当するコードが無い）。1g・1h・1i も当てていない（設定ファイル・対象モデルの条件に合わない）。
- **手順から外れた点**（監査側の不備）:
  - JSON を読むために `python` を数回起動した（手順は言語の実行を禁じている）。
  - 手順が「読まない」とする `.claude/settings.json` を grep で数行見た。指摘の根拠には使っていない。hook の登録の状態は「未確認」とする。
  - git は、手順の固定の書式でなく通常の `git log`・`git blame` を使い、ほかに `git show --stat`・`git status`・`git config --get core.hooksPath` も実行した。事前の symlink の確認はしていない。
- .env files, credential files, private keys, and a coding agent's settings and MCP files are outside this audit, so a prompt or model ID kept in one may not have been checked.
- This audit did not run your code or prompts, so it has not measured what any change does on your project. Test each change before you rely on it.

**影響の大きいもの**
1. harness-setup-review は、既存 skill の監査の手順に `target=` が無い（H2）。そのまま打つと、移植先でなく移植元の skill を監査する。
2. review-implementation は、ペルソナ定義として、記入済みの定義でなく分析用プロンプトの雛形を集める（H4）。
3. review-skill の採点基準の一部が、古い書き方（Important / Critical の節、更新履歴、一般的な例とエラー対処）に点を与える（M1〜M3）。全 skill がこの基準で採点されるので、ほかの skill にも広がりうる。

件数: High 6、Medium 12、Low・flag 7。パターン別では Group 2（事実の古さ・食い違い・履歴）と Group 1（書き方）が混在する。

---

## 1. 読んだファイル

全文を読んだ物（行数）
- review-changes: SKILL.md 175
- review-implementation: SKILL.md 156、references/output-format.md 45、references/rubric.md 66
- review-gate: SKILL.md 152、references/history.md 12、criteria/ の design.json 246・harness-plan.json 102・implementation.json 151・release.json 69・spec.json 94・test.json 93
- review-skill: SKILL.md 71、criteria/skill-quality.json 287、scripts/tests/T28_regression_procedure.md 22、scripts/render_review_skill_md.py 79
- skills-audit: SKILL.md 106、references/audit-prompt.md 62、references/criteria.md 49
- harness-compliance-audit: SKILL.md 107、reference/checks.json 259、reference/checks.md 21
- harness-setup-review: SKILL.md 85
- harness-placement-review: SKILL.md 98、criteria/placement-matrix.json 213

一部だけ読んだ script
- `review-skill/scripts/hook-skill-review-gate.sh`: 285〜315 行（モデルに渡す文）と grep の一致行
- `harness-compliance-audit/scripts/harness_check.sh`: 1〜40 行、85 行、100〜191 行
- `review-skill/scripts/` の `skill_review_lib.py`・`append_skill_review_record.py`・`skill_review_gate.py`・`skill_review_githook.py`・`skill_review_own.py`: grep の一致行だけ
- `skills-audit/scripts/skill_roster_check.py`: 日本語の案内文を grep し、一致なし
- 読んでいない: review-skill の残りの script 2 本（`check_skill_review_consistency.py`・`skill_review_scope.py`）と `skill_review_source.py`、`scripts/tests/` の .py と mutants（`Important`・`5,000` の grep だけ）、skills-audit と harness-compliance-audit の試験。理由は、プロンプト文が無いか、検査の実装だから。

照合のために読んだ対象外の物（全文または一部）: `readonly-reviewer.md`、`_shared/review-snapshot-reader.md`、`review_target_snapshot.py`、`anthropic_catalog.py`、`review-conflict-policy.json`、`tool-and-description-rules.json`、公式原則 7 件、`loop-engineering.json`、`agent-separation.md`、`agent-harness-bootstrap/` の一部、`workflows/software-development/` の `persona.md`・`design-guidelines.md`・`coding-principles.md`・`review-skill.md` の一部、台帳の一部。

---

## 2. 指摘

共通の注意
- Group 2 の「事実の古さ」と「食い違い」の直しは、利用者が確かめてから入れる提案（手順の規定）。
- **`skill-quality.json` を変えると全 skill のレビュー記録が失効する**（同ファイル 3 行目、review-skill/SKILL.md:42）。利用者の判断が要るので、H5・M1〜M3 はまとめて 1 回で入れる方がよい。`workflows/software-development/review-skill.md` の生成区間の作り直しも要る。
- `review-gate/criteria/` の変更は、同 skill の承認の規則に従う。

### High

**H1. harness-setup-review/SKILL.md:3 — description と本文が食い違う**
- 原文: 「対象に既存の skills があれば skills-audit で Anthropic 公式ベストプラクティス準拠も監査する。」
- 該当: Group 2「矛盾する指示」
- 理由: 本文 41 行は「利用者が各対象の `/skills-audit スキル名` を明示起動して結果を渡した場合…受け取るまでは未実施とし、setup の合否は手順1と2で決める」。`agent-harness-bootstrap/step8-step9-output-and-verify.md` の Step 9 と `selection-flow.md:82` も本文と同じ。description は 2026-09-04、本文は 2026-11-27 で、本文が新しい。
- 処置: rewrite → 「対象に既存の skills があれば、利用者が /skills-audit で得た判定を報告に添える（合否には数えない）。」
- 関連の flag: `CLAUDE.md:109` も「`skills-audit` も…実行し、両方 PASS するまで」と読める。対象外なので直す案は出さない。

**H2. harness-setup-review/SKILL.md:41 — コマンドに `target=` が無い**
- 原文: 「利用者が各対象の `/skills-audit スキル名` を明示起動して」
- 該当: Group 2「変わりやすい事実（コマンド）」
- 理由: この skill は移植元の clone で動く（14 行）。`skills-audit/SKILL.md:18` は「先頭が `target=PATH` なら、その PATH のリポジトリを監査の対象にし…無ければ現在のリポジトリ」。`target=` は 2026-11-28 に入り、この行は 2026-11-27 のまま。
- 処置: rewrite → 「利用者が `/skills-audit target=[対象の絶対パス] スキル名` を明示起動して」
- 関連の flag: `agent-harness-bootstrap/selection-flow.md:82` も同じ形。

**H3. harness-compliance-audit/SKILL.md:18 — 検査の結果の説明が実装と違う**
- 原文: 「C / POSIX ロケールではバイト数になり日本語の description を誤って FAIL にする」
- 該当: Group 2「変わりやすい事実」
- 理由: `harness_check.sh:120-121` の S05 は PASS か WARN だけを出し、`reference/checks.json:113` も「WARN」。文字数を `wc -m` で数える部分（85 行）は正しい。FAIL を出す形は 2026-11-27 の変更で消えた。
- 処置: rewrite → 「…バイト数になり、日本語の description に誤って WARN を出す」

**H4. review-implementation/SKILL.md:41（と 53）— ペルソナ定義の収集先が雛形**
- 原文: 「1. ペルソナ定義: workflows/software-development/design/persona.md」
- 該当: Group 2「変わりやすい事実（パス）」
- 理由: 実物は「# 顧客ペルソナ分析 → デザイン設計プロンプト」で、役割の指示と空欄の表から成る。ファイルがあるので「未検出」にならず、別の指示文がペルソナの事実としてレビュアーの依頼文に埋め込まれる。53 行の Glob `**/persona*` も同じファイルに当たる。
- 処置: rewrite → 41 行「1. ペルソナ定義: 値が記入済みの定義（Glob `**/persona*` で探す）。`workflows/software-development/design/persona.md` は分析用プロンプトの雛形なので、定義として扱わない」。53 行の `**/persona*` の後に「（雛形は除く）」を足す。

**H5. review-skill/criteria/skill-quality.json:45 — 長さの基準が、紐づく公式原則と違う**
- 原文: 「全体が 5,000 語以内に収まっているか（超える場合は references/ に分離すべき）」
- 該当: Group 2「矛盾する指示」
- 理由: この観点が引く `skills.body-length-guideline` は「SKILL.md は500行未満を目安」。`skills-audit/references/criteria.md:8` と `harness_check.sh` の S07 も 500 行。日本語では「語」の数え方も決まらない。
- 処置: rewrite → 「SKILL.md が 500 行未満か（超える場合は詳細を references/ に分ける）」

**H6. review-gate/SKILL.md:121 — その場でコミットする指示が AGENTS.md と食い違う**
- 原文: 「その場で criteria JSON に criterion を追加してコミットする」
- 該当: Group 2「矛盾する指示」
- 理由: `AGENTS.md` の「skill の作成・変更は review-skill を通す」は、skill 配下（criteria を含む）を変えたら PASS の記録が保存されるまで commit しないと定める。
- 処置: **flag**（片方が関門の規則なので編集は提案しない）。利用者が決めること: AGENTS.md を優先するなら「追加し、review-skill の PASS を記録してからコミットする」が候補。

### Medium

**M1. review-skill/criteria/skill-quality.json:134 — 強調の節に点を与える**
- 原文: 「重要な命令が冒頭に配置されているか（Important / Critical 等の節）」
- 該当: 1a（強い語調）
- 理由: 現行モデルは強調を過剰に当てる。`claude-md.emphasis-single-line` は「指示を平易に記す」とし、`checks.json` の C03 は強調語の多さを WARN にする。
- 処置: rewrite → 「守らないと結果が壊れる制約が、それを使う手順より前に、理由つきの平易な文で書かれているか」

**M2. 同 144〜146・156 — 一般的な例とエラー対処を一律に求める**
- 原文: 「典型的なユースケースの例が含まれているか」「ユーザーの発言 → アクション → 結果の流れが示されているか」「一般的なエラーとその対処法が記載されているか」
- 該当: 1c（例の偏重・水増し）、Group 2「モデルが知っていることを説明する SKILL.md」
- 理由: 例が要らない skill にも足させる。review-changes の更新履歴 1.2.0「使用例に失敗系を追加」や、review-implementation の 117 行と 139〜140 行の同じ内容の再掲に、その影響が見える（因果は推測）。
- 処置: rewrite → I3「例が無いと伝わらない出力の形や判断に、例があるか（要らない skill では満たしたとみなす）」、I4「この skill に固有の失敗（黙って通る失敗、環境の前提など）の対処が書かれているか」

**M3. 同 245 — 更新履歴を本文に置く動機になる**
- 原文: 「バージョン情報・更新履歴が管理されているか（metadata 等）」
- 該当: Group 2「履歴の語り」
- 処置: rewrite → 「版が metadata にあるか。変更の経緯は本文でなく git の履歴か references/ にあるか」。M4 より先か同時に入れる（順序が逆だと M4 の直しが減点されうる）。

**M4. 本文の更新履歴と日付の印**
- review-changes/SKILL.md:169-175「## 更新履歴 - 1.4.1: …（CR-130）」ほか
- review-implementation/SKILL.md:152-156「## 更新履歴 - 1.3: …（CR-157）」ほか
- review-gate/SKILL.md:125「(2026-08-31 追加)」、127「(2026-09-01 追加)」、143「(2026-09-03 追加)」、147「(2026-11-28 追加)」「…7 回 FAIL した経緯から足した」、148「(2026-11-29 改訂)」、149「(2026-09-11 追加)」
- 該当: Group 2「履歴の語り」
- 理由: 起動のたびに読まれるが、今の動作を決めない。
- 処置: move → 前の 2 つは各 skill の `references/history.md` へ（review-gate に前例あり）。review-gate は日付の印と経緯の文を外し、経緯は既存の `references/history.md` へ。見出し「観点の自己検証」は `harness-plan.json:16` が名前で引くので残す。
- 補足: 台帳の CR-29（日付の注記の扱い）は「公式の time-sensitive には当たらない」と判断済みだが、別の原則での判断。CLAUDE.md では同じ日付の印を外す直し（commit 81ee4f3）が承認されている。

**M5. review-gate/SKILL.md:26・109 — 旧版との差分で書いた文**
- 原文: 「本規則の導入前にPASSさせた設計にテスト設計を足す」「写しが無い回（この仕組みの前の回など）の次の回は」
- 該当: 1d「移行前との比較で書いた文」
- 処置: rewrite → 26 行「テスト戦略の節が無いまま PASS した設計にテスト設計を足す」。109 行「前回の写しが無い時は、写しの行を入れず全体を見させる」

**M6. review-gate/SKILL.md:71 — 迷ったら減点**
- 原文: 「甘い採点を禁止する。判断に迷ったら減点し findings に書く。」
- 該当: 1a（「If in doubt」型の指示）
- 理由: 現行モデルは文字どおり従うので、欠陥の証拠が無い迷いも減点になる。PASS まで回す決まりの下では、直しようのない FAIL の一因になりうる。
- 処置: rewrite → 「check を満たす根拠を対象から示せない時は減点し、何を確かめられなかったかを findings に書く。」（関門の厳しさに触れるので、採否は利用者が決める）

**M7. モデルに計算させる採点（1 つのパターン、3 skill）**
- review-gate/SKILL.md:72-73「score = 各 criterion の得点の合計 ÷ N/A を除いた criterion の weight の合計 × 100」。77〜91 行の出力の形に criterion ごとの得点が無いので、呼び出し元は点を検算できない。
- harness-compliance-audit/SKILL.md:72 と reference/checks.md:21「100 − blocker×20 − major×10 − minor×3（下限 0）」
- review-implementation/SKILL.md:89、references/rubric.md:66、references/output-format.md:18「合計点 ÷ 80 × 100」
- 該当: 1b「モデルに計算させる点数・算術」
- 処置: rewrite。採点の判断は残し、計算だけを移す。
  - review-gate: 出力に `"criterion_scores": [{"criterion_id": "...", "score": 0, "weight": 0}]` を足し、「合計・N/A の按分・100 点換算は呼び出し元がコードで計算する」とする。
  - harness-compliance-audit: 「reviewer は findings だけを返し、score は呼び出し元が件数から計算する」
  - review-implementation: 「reviewer は軸ごとの得点と N/A を返し、換算は呼び出し元が計算する」（この skill の allowed-tools に Bash が無いので、計算用のコマンドを足す必要がある）
- 参考: review-skill は `skill_review_lib.py:374` が合計を検算しているので対象外。

**M8. 引用できない指摘を捨てさせる文**
- review-changes/SKILL.md:78、review-implementation/SKILL.md:81「引用できない指摘は出さない」
- 該当: 1c（禁止の書き方）。対象モデルの根拠は `model-migration.md` のコードレビューの節（報告の絞り込みに忠実に従い、見つけた欠陥が報告に出ないことがある）
- 理由: テストの欠落のように「無いこと」が問題の指摘は、引用する行が無い。両 skill ともテストの網羅性が採点軸。
- 処置: rewrite → 「欠落の指摘は、探した範囲（ファイルと検索語）を根拠として書く。確かめられなかった懸念は減点に使わず、末尾の『未確認の懸念』に確度を付けて書く。」両方の出力の形にもこの節を足す（output-format.md:3 は節の追加を禁じている）。

**M9. 件数の固定の上限**
- skills-audit/references/audit-prompt.md:38「具体的な修正提案（最大 3 件、優先度順）」、skills-audit/SKILL.md:94「優先度順に最大 3 件、1 件 1 文」
- harness-compliance-audit/SKILL.md:97「主な finding（blocker → major の順に最大 2 件…）」
- 該当: 1b・1f（出力の数の上限）
- 理由: 4 つ目以降の未達の直し方が失われる。同じ型は commit a8d21e0 で直す承認が出ている。
- 処置: rewrite → audit-prompt「具体的な修正提案（未達の項目ごとに 1 件、優先度順）」、skills-audit「優先度順に、1 件 1 文」、harness-compliance-audit「finding（blocker と major は全件、minor は件数だけ。principle id + file:line）」

**M10. review-implementation/SKILL.md:6-7 — 手動専用なのに起動の語を並べる**
- 原文: 「Trigger phrases: '実装をレビューして', '実装品質を評価', …」
- 該当: Group 2「起動例の列挙」
- 理由: 9 行に `disable-model-invocation: true` があり、`placement-matrix.json:39` のとおり起動するまで読まれないので、起動の判断に使われない。`skill-quality.json:94`（明示起動と自動起動の区別）にも合わない。
- 処置: rewrite → 「プロジェクト全体の実装を評価したい時に /review-implementation で手動起動する。」

**M11. harness-placement-review/SKILL.md:52 — 書き込みの一律の承認待ち**
- 原文: 「ファイルへの書き込みは、利用者が了承した時だけ行う。」
- 該当: Group 2「承認の規則が、動作でなく種類に掛かっている」（理由も依頼者も書かれていない）
- 理由: 利用者が最初から「追加して」と頼んだ時も止まる。同じ型は commit d41e762 で直す承認が出ている。
- 処置: rewrite → 「依頼が置き場の相談なら案で終える。書き込みまで頼まれていれば、その対象だけ書いて報告する。permissions・hook の変更と、既存の決まりの削除・移動は、動作が広く変わるので書く前に確かめる。」

**M12. review-changes/SKILL.md:167 — 参照先が古い**
- 原文: 「エージェント構成の詳細は、リポジトリのルートに `AGENTS.md` があれば任意で参照できる」
- 該当: Group 2「変わりやすい事実（パス）」
- 理由: 一覧と分離の説明の置き場は `.claude/agent-separation.md` で、AGENTS.md はそこへのリンクだけを持つ。
- 処置: rewrite → 「…詳細は `.claude/agent-separation.md` があれば任意で参照できる」
- 関連の flag: `agent-separation.md:87` と 96〜105 行は、レビュアーに `git diff` を渡す・自分で取得させると書き、この skill の固定（snapshot）方式と合わない。

### Low・flag（編集は提案しない）

- **L1. review-gate の積み重なった条件**（1d「継ぎ足し」）: `criteria/implementation.json:112` と `criteria/design.json:220` の 1 つの check に、R-1・R-2 の例外と条件 (1)〜(6) が 1 段落で入る。SKILL.md:33-107 の依頼文も条件つきの行が多く、早見表で補っている。例外の変更は利用者の承認だけで行う決まり（CR-118: 対象名の混入を止める検査の残り）なので触れない。見直すなら、条件を別ファイルの表にする案と、依頼文を script で組む案がある。
- **L2. review-gate/criteria/harness-plan.json:75**（Group 2「1 回のつまずきの恒久化」）: 「これまでの指摘で漏れが見つかった語（『周』『回まで』『ループ上限』…）」は、特定の変更計画で使った検索語。文字どおり読むと、無関係な計画でも検索を求める。承認制（change_rules）。
- **L3. review-gate/criteria/implementation.json:62**（履歴の語り）: `approval` が `.tmp/` の計画と記録を指す。採点に使わないのにレビュアーが読む。`references/history.md` へ移す候補。
- **L4. review-skill/criteria/skill-quality.json:278-285**（食い違い）: 固定依頼文は「渡された 2 つの絶対パスだけ」、出力の形に `principle_evidence` が無い。一方 `skill_review_lib.py:82-113` はこの欄を必須とし、SKILL.md:32 が「読み替える」で補っている。M1〜M3 と一緒に JSON を実装へ合わせると、読み替えが要らなくなる。
- **L5. 「絶対に」の強調**（1a）: review-changes/SKILL.md:164、review-implementation/SKILL.md:148「**絶対に実装セッション内で直接レビューしない**」。別エージェントに分ける決まり自体は人が決めた関門なので残す。強調だけなら「実装セッション内では採点しない」で足りる。同じ文は対象外の 7 skill にもある。
- **L6. review-skill/scripts/tests/T28_regression_procedure.md**（履歴の語り）: 1 回の導入の前後比較の手順で、基準と結果のログは `.tmp/` にあり、別の clone では使えない。参照するのは `compare_t28.py` だけ。2 つまとめて消すかは利用者の判断。
- **L7. harness-placement-review/SKILL.md:85**（履歴の語り・単一の例）: 過去 1 回の棚卸しの実数（「G2 が 73 skill」など）を例にしている。今は 75。「件数は一例」と添えるだけで足りる。

### 指摘しなかった物
別エージェントの必須・自己レビュー禁止（人が決めた関門）、一致している重複（loop_policy の 1 行、変更の最小性の 3 か所、R-1/R-2 の 2 か所）、旧形式の環境向けの分岐、1 行の役割の文、JSON の出力の形、理由のある固定コマンド、自動起動の skill の起動の語。

### 変更前の依存の検索
書き換える主な文を `.claude/skills`・`agent-separation.md`・`workflows`・`docs/pages`・`issue`・`CLAUDE.md`・`AGENTS.md` で固定文字列検索した。対象の外で一致した主な物:
- skill-quality.json の文（H5・M1〜M3）: `workflows/software-development/review-skill.md`（生成物）
- 「引用できない指摘は出さない」: `review-blog/references/output-format.md`
- 「最大 2 件」: `agent-harness-bootstrap/maintainer-checklist.md`（中身は未確認）
- 「Trigger phrases」: ほかの 12 skill
- `provenance.json` には、検索した文の一致なし

---

## 3. skill ごと
- review-changes: 5 件（M4・M8・M12・L5、および M12 に添えた agent-separation.md の flag）
- review-implementation: 6 件（H4・M4・M7・M8・M10・L5）
- review-gate: 8 件（H6・M4・M5・M6・M7・L1・L2・L3）
- review-skill: 6 件（H5・M1・M2・M3・L4・L6）
- skills-audit: 1 件（M9）
- harness-compliance-audit: 3 件（H3・M7・M9）
- harness-setup-review: 2 件（H1・H2）
- harness-placement-review: 2 件（M11・L7）

複数の skill にまたがる指摘は、それぞれに数えた。差分の形（diff）では出しておらず、置き換えの文を各指摘に書いた。
