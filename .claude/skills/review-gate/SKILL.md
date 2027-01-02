---
name: review-gate
description: "工程別レビューゲート。仕様・設計・テスト・実装・リリースの各工程（とハーネス・規則の変更計画）が1つ進むごとに、成果物を別エージェントにJSON定義の観点でレビューさせ、PASSするまで次工程に進ませない品質ゲート。レビュアーが観点定義自体の抜け漏れも指摘し、criteria JSONを育てていく。Use when the user asks to '工程レビューして', 'レビューゲートを通して', '仕様/設計/テスト/実装をレビューして', '規則・ハーネスの変更計画をレビューして', or when a development stage (spec/design/test/implementation/release) has just been completed and needs independent review before proceeding. Do not use for: a design-only stage without a test strategy section (the design gate would always fail), a one-off diff review (use review-changes), or running the development flow itself (use single-session-tdd or three-agent-tdd-workflow)."
metadata:
  provenance: official-derived
  version: "1.21.0"
---

# review-gate — 工程別レビューゲート

各工程の成果物は、**次のゲートに進む前に必ず別エージェントのレビューを受ける**（ゲートの単位は下表の工程の 5 つと、工程の外のハーネス・規則の変更計画の 1 つ。設計とテスト設計は design ゲート1回でまとめて審査する）。自分の成果物を自分でレビューして通過扱いにすることを禁止する（self-review 禁止）。どの変更を通すかは、運用ノートの「どの変更をこのゲートに通すか」に従う。

## 工程と観点ファイルの対応

| 工程 | タイミング | 観点ファイル |
|---|---|---|
| 仕様 | 仕様書を書いた/変えた直後、テスト作成前 | [criteria/spec.json](criteria/spec.json) |
| 設計 | 設計・スキーマ・API と機能ごとの「テスト戦略」の節が揃った直後、テストコード作成前（設計だけの段階では回さない） | [criteria/design.json](criteria/design.json) |
| テスト | テストコードを書きRed(失敗)を実行確認した直後、実装(Green)前 | [criteria/test.json](criteria/test.json) |
| 実装 | Green+リファクタ完了直後、コミット前 | [criteria/implementation.json](criteria/implementation.json) |
| リリース | デプロイ・本番反映の直前 | [criteria/release.json](criteria/release.json) |
| ハーネス・規則の変更計画（工程の外） | CLAUDE.md・AGENTS.md・skills・共通の規則・由来の台帳を変える計画を書いた・直した直後、実装の前（製品の仕様書には spec.json を使う） | [criteria/harness-plan.json](criteria/harness-plan.json) |

工程の順序は **仕様 → 設計 → テスト設計 → テスト実装(Red) → 実装(Green→Refactor) → リリース** に固定する。用語は「工程名 = テスト設計、その成果物として設計書に書く節名 = テスト戦略」。

テスト設計(どのケースを検証するか・テスト名・期待値とその独立導出・E2E/手動確認に回す範囲)は設計工程の成果物なので、**design ゲートは設計とテスト戦略の節が揃ってから1回だけ回す**(`test_strategy` は must_pass のため、テスト設計前に回すと必ずFAILする)。PASSしないうちはテストコードを書かない。次のいずれかに当たる場合は design ゲートを再実行する: テスト戦略の節が無いままPASSした設計にテスト設計を足す/`test_strategy` を N/A としてPASSさせた設計にテスト設計を足す/**PASS後にテスト戦略のケースを追加・変更した**(設計にある規則のケースに、同じ規則に当たる入力を、実装の前に足すだけなら当たらない。数え方は design.json の `test_strategy` の 5 番目の check。それ以外は、運用ノート「PASS後のfindings対応」の再レビュー不要の例外には当たらない: 新しい判断を足す修正のため)。テストゲートは Red の失敗ログ(`red_evidence` 観点)がなければPASSさせない。

## 手順

1. 該当工程の criteria JSON を読む。criteria JSON が `profiles`（対象の種類ごとの観点の組。design.json と implementation.json）を持つ時は、対象に合う profile を選んで依頼文に書く。宣言しなければ `default_profile`（service）で照合されるので、手元で起動するスクリプト・CLI・検査ツール（静的な生成器を含む）の設計と実装は `local-cli` を宣言する（宣言せずに出すと profile_mismatch で FAIL する。single-session-tdd などから回す時も同じ）。選んだ理由は自分の記録に残し、レビュアーには渡さない。どの profile にも当てはまらない対象（ライブラリ・文書だけの設計など）は審査を止め、手順 4 のとおり profile の追加を記録して判断を仰ぐ。
2. `Agent` ツール(`readonly-reviewer`、`run_in_background: false`)で独立レビュアーを起動する（`.claude/agents/readonly-reviewer.md`。定義が無い環境・未読込のセッションでは `general-purpose` で起動し、prompt 冒頭に「ファイルを作成・変更・削除しない」と明記する）。観点定義（criteria JSON）の更新は呼び出し元が行い、レビュアーは追加すべき観点を応答で提案するだけにする。レビュアーには下の雛形に挙げた物だけを渡し、呼び出し元セッションの実装意図・設計判断は渡さない。プロンプト:

   ```
   あなたは独立レビュアー。次の観点定義に従い、対象を批判的にレビューせよ。
   観点定義: <criteria JSONのパス。読み込ませる>
   観点の practices と principles は check の根拠。`testing.tdd-01` の形の ID の項目は、`.claude/skills/test-first-development/criteria/tdd-practices.json` を ID で検索し、statement と check を読んでから採点する（file が無い環境では省く）。合否と点は観点定義の check の文だけで決め、項目がそれより多くを求めていても減点しない（missing_perspectives には書いてよい）。ただし、check の文が項目の check で確かめるよう求めている時（登録簿のカタログを引く check など）は、その項目の check も採点に使う。
   （観点定義が change_rules を持つ時だけ、次の 1 行を入れる）
   この観点の定義は change_rules に従い、手順 4 の自己更新の対象外
   レビュー対象: <対象ファイルのパス一覧。文脈に必要な仕様書・設計書と、合格の条件を書いた課題の票・計画も、抜き書きにせず含める。票が台帳の 1 件の時は「<台帳のパス>#<課題の ID>」と書く
     （設計書を持たない変更では、テスト戦略を書いた変更計画・issue ファイルのパス、または本文そのもの）>
   （implementation の工程だけ、次の 3 行を入れる。1 回目にも、写しが無い回にも入れる）
   この回で終えない条件: <この回の後に残す条件の文だけを 1 件ずつ。理由や予定は書かない。無ければ「なし」>
   前の審査の conditions: <同じ課題の直前の implementation の審査の答えの conditions の全部。同じ課題でまだ審査していないか、conditions の欄が無い前の版で審査した時は「初回」。審査したのに答えを失った時は「失った」>
   票・計画に書かれた経緯や判断の理由は、重さを下げる根拠にしない。「パス#ID」で挙げた票は、その ID の 1 件の全部の欄だけを読む（HEAD の版と見比べるのもその 1 件だけ）。
   この変更に存在しない成果物: <無ければ「なし」。例: 設計書を持たないスクリプト1本の修正>
   profile: <観点定義が profiles を持つ時だけ書く。宣言しない時は default_profile の名前>
   （ここから「観点定義に無い指摘は…」の文までは、profiles を持つ観点定義の時だけ入れる）
   まず、観点定義の全 profile の applies_when（各 applies_when_mode に従う。any は 1 つでも、all は全部）と対象を照らす。
   宣言された profile に当てはまらなければ profile_mismatch に理由を書き、宣言されていない profile にも当てはまれば
   other_matching_profiles に名前を書く。profile_mismatch がある時は、点に関わらず verdict を FAIL にする
   （other_matching_profiles がある時の合否は呼び出し元が他の profile の審査と合わせて決める）。
   採点するのは宣言された profile の criteria の観点だけ。excluded の観点は
   採点にも na_criteria にも入れない。excluded のうち pending のあるものは pending_exclusions に列挙する。
   N/A は profile の na_rule に従う。legacy なら下の N/A の文のとおり。absent_artifact_only なら、この変更に
   存在しない成果物を対象とする観点だけを N/A とし、対象が存在するのに当てはまらないと考える時も N/A にせず、
   check をそのまま採点し（満たしたとはみなさない。check の文に、当たらない時の扱いが書いてあれば、その文に従う）、種類の食い違いなら profile_mismatch に書く。
   観点定義に無い指摘は missing_perspectives だけに書き、どの観点の点にも含めない。
   （選んだ profile が severity_rule を持つ時だけ、次の行にその文をそのまま入れる。持たない profile と、profiles を持たない観点定義では入れない）
   重さと範囲の規則: <profile の severity_rule の文>
   （ここから「findings の各指摘に "area"」で始まる行までは、implementation の工程の 2 回目以降で、前回の写しがある時だけ入れる）
   前回の写し: <写しのパス>。各ファイルの sha256: <審査の記録に書いた値>
   前回の findings と out_of_scope_findings: <前回の JSON の該当の欄>
   持ち越しの指摘: <前の回までの new_in_unchanged のうち、まだ直していないもの。無ければ「なし」>
   まず写しの各ファイルの sha256 が上の値と合うかを確かめる。合わなければ写しを使わず、全体を見て new_in_unchanged を空にする。
   合えば `diff -ru <写し> <対象>` を自分で取り、変えた箇所を決める。合否に使うのは、(a) 前回の指摘が直ったか、
   (b) 変えた箇所の新しい欠陥、(c) 変えていない箇所の新しい指摘のうち high のものと must_pass の観点のもの（重さを問わない）、
   (d) 持ち越しの指摘。前回の out_of_scope_findings の分け方に異議があれば findings に戻す。
   (c) に当たらない、変えていない箇所の新しい指摘は new_in_unchanged だけに書き、点にも合否にも含めない（findings に重ねて書かない）。
   findings の各指摘に "area": "changed" か "unchanged" を付ける（変えた行か、変えていない行か）。
   まず対象全体を一度通読し、criterion単位の採点に入る前に全体として破綻がないか
   (目的と実装の乖離・致命的な欠落等)を把握せよ(個別criterionから先に読むと、
   最初に見た項目に評価が引きずられるため、全体像の把握を先に行う)。
   その上で各criterionを checks に沿って検証し、weightに基づき100点満点で採点。
   甘い採点を禁止する。判断に迷ったら減点し findings に書く。
   findings は、正しさか、check・仕様・計画に書かれた要件に関わる物に絞る。好みだけの物は severity を low にし、comment の先頭に「任意」と書き、点を引かない。check の文に当たる物は好みに入れない。
   プロジェクトまたはこの変更に該当しない criterion は N/A とし、残りの weight で按分して100点換算する
   (換算式: score = 各 criterion の得点の合計 ÷ N/A を除いた criterion の weight の合計 × 100。例: weight 合計 100 のうち weight 10 が N/A で、残り 90 のうち 72 点なら 72÷90×100 = 80 点)。
   N/A にした criterion は理由つきで na_criteria に列挙せよ(must_pass も同じ扱い)。
   さらに「この観点定義自体に抜けている観点はないか」を考え、あれば missing_perspectives に提案せよ。
   findings の severity は害で決める。直さずに残すと、対象のふつうの使い方か宣言した脅威の範囲の中で、データの破壊・情報の漏れ・
   権限の外の操作・誤った結果や合格・正しい作業が止まることのどれかが起きる時を high とし、それ以外は medium か low にして点に反映する（「任意」と書いた物を除く）
   （重さと範囲の規則を入れた時は、high の条件はその文に従う。観点の check が「high で返す」と決めている時は、その check に従う）。
   high は、共通の規則（`.claude/skills/_shared/review-conflict-policy.json` の loop_policy の R2）の「重大な指摘」で、1 件でもあれば verdict は FAIL。
   check を満たすか（must_pass の合否と点）は、severity と別に決める。
   missing_perspectives の severity は、抜けを残すと同じ害が起き、どの観点の check でも止まらない時に high とする。
   出力は次のJSONのみ(説明文なし):
   {
     "stage": "...",
     "score": 0-100,
     "verdict": "PASS" | "FAIL",
     "must_pass_failures": ["criterion_id", ...],
     "na_criteria": [{"criterion_id": "...", "reason": "..."}],
     "findings": [{"criterion_id": "...", "severity": "high|medium|low", "comment": "...", "location": "file:line", "area": "changed|unchanged（写しを渡した回だけ）"}],
     "missing_perspectives": [{"proposed_criterion": "...", "severity": "high|medium|low", "reason": "..."}],
     "matched_situations": ["<カタログの domain>.<場面の id>", ...],
     "profile": null | "...",
     "profile_mismatch": null | "...",
     "other_matching_profiles": ["..."],
     "pending_exclusions": ["criterion_id", ...],
     "out_of_scope_findings": [{"criterion_id": "...", "comment": "...", "location": "file:line"}],
     "new_in_unchanged": [{"criterion_id": "...", "severity": "medium|low", "comment": "...", "location": "file:line"}],
     "conditions": [{"text": "条件の文", "source": "file:line", "status": "達成|未達|未検証", "evidence": "見た場所。未検証は、いつ何を見れば分かるか", "declared": true|false（依頼文の「この回で終えない条件」に挙がっているか）}],
     "notes": ["check が「報告に書く」と求める事（カタログが無い環境で採点した等）"]
   }
   ```
   （matched_situations は、check が場面の表〈`ext.situations`〉を引く時に、当たった場面を書く。無ければ空の配列。profile 以下の 4 つは、観点定義が profiles を持つ時だけ値を入れる。持たない時は null と空の配列。out_of_scope_findings は severity_rule を入れた時だけ、new_in_unchanged は写しを渡した回だけ値を入れ、それ以外は空の配列。conditions は implementation の工程だけ値を入れ、ほかの工程では空の配列。notes は書く事が無ければ空の配列。値があれば、呼び出し元は審査の記録に残す）

   依頼文に入れる条件つきの行の早見表（上の雛形の括弧書きと同じ内容。組み間違いを防ぐため、依頼文を組んだら表と突き合わせる）:

   | 観点定義と回 | change_rules の行 | profile の段 | 重さと範囲の規則 | 写しの段 |
   |---|---|---|---|---|
   | spec・test・release | なし | なし | なし | なし |
   | design（service・local-cli） | なし | 入れる | なし | なし |
   | implementation（service）1 回目 | なし | 入れる | なし | なし |
   | implementation（service）2 回目以降で写しあり | なし | 入れる | なし | 入れる |
   | implementation（local-cli）1 回目 | なし | 入れる | 入れる | なし |
   | implementation（local-cli）2 回目以降で写しあり | なし | 入れる | 入れる | 入れる |
   | harness-plan | 入れる | なし | なし | なし |

   「この回で終えない条件」と「前の審査の conditions」の行と、その次の決まった 1 行: implementation の全部の行（service・local-cli、1 回目・2 回目以降、写しの有無を問わない）に入れる。申告は審査の範囲を示す事実なので渡してよい。ただし条件の文だけを書き、理由・予定・経緯は書かない。

   loop_policy の R5 の (1) に当たる回: harm_rule の text（`_shared/review-conflict-policy.json` が無い環境では入れない）。どの観点定義でも、依頼文の最後に足す。

   **写しの保存（implementation の工程）**: 呼び出し元は、implementation の審査を回すたびに、審査した対象のファイルを `.tmp/work/<課題>/gate-snapshots/implementation-<回>/`（課題の置き場が無ければ `.tmp/work/gate-snapshots/<対象の名前>/implementation-<回>/`）に写し、各ファイルの sha256 を同じ課題の審査の記録に書く。前の回の写しが無い時は、写しの行を入れず全体を見させる。

   写しを渡した回は、呼び出し元が結果を機械的に確かめる。

   - **手順どおりでない指摘**: findings のうち、area が無い物と、area が unchanged で severity が high でも must_pass の観点でもない物。ただし、依頼文が合否に使うと決めている次の 3 つは、unchanged でも除く: 前回の findings が直っていないという指摘、持ち越しの指摘が直っていないという指摘、前回の out_of_scope_findings から戻した指摘。前の指摘と同じ物かは、観点の ID と指す箇所で見て、行番号のずれは問わない。決められない時は除かない。
   - **1 件でもある時**: 届いた答えに重大な指摘（high・must_pass の不合格・profile_mismatch）があれば、再起動せず FAIL とする。無ければ、その指摘を示して同じプロンプトで 1 回だけ再起動する（この再起動は、欠けた答えを補う 1 回に数える）。
   - **再度同じ時**: area が unchanged の指摘（上で除いた 3 つは残す）だけを new_in_unchanged に移し、点はレビュアーの値のまま記録し、ずれを審査の記録に残す。area が無いままの指摘は移さず、下の段落「レビュアーが失敗…」の答えの欠けとして扱う。

   **conditions の確かめ（implementation の工程）**: 呼び出し元は、票・計画・設計書の合格の条件と前の審査の conditions を 1 件ずつ conditions と突き合わせる。

   - conditions の欄そのものが無いか、落ちている条件か、status の無い条件があれば、答えの欠けとして、下の段落「レビュアーが失敗…」のとおり扱う（落ちた条件を自分で足して済ませない）。テスト戦略のケースを 1 行にまとめた答えは、まとめた件数と 1 件ずつ書いた件数の合計がケースの数と合えば欠けとしない。
   - declared が false の未達が 1 件でもあるか、conditions が空の配列なら、レビュアーの verdict と findings に関わらず不合格とする。
   - conditions の全部を、審査の記録に残す。

   レビュアーが失敗・空応答・JSON 以外を返した時、採点した観点の答えが漏れた時、理由の無い FAIL の時は、結果を補完しない。合格・不合格・未完了の分け方と補い方は、共通の規則（`.claude/skills/_shared/review-conflict-policy.json` の review_outcomes）に従う（このファイルが無い環境では、返った答えに high・must_pass の不合格・profile_mismatch のどれかがあれば FAIL、無ければ同じプロンプトで 1 回だけ頼み直し、また欠けたら PASS 扱いにせず、止めて利用者に報告する）。criteria JSON が読めない場合も、止めて報告する。

3. **判定**: must_pass の criterion がすべて合格、severity high の findings が 0 件、かつ score ≥ pass_rule.min_score で PASS（high は共通の規則の「重大な指摘」なので、レビュアーの verdict が PASS でも、1 件でもあれば不合格）。profiles を持つ観点定義では、加えて profile_mismatch が null で、other_matching_profiles が空か、そこに挙がった全 profile でも同じ対象が PASS 済みであること（must_pass は宣言した profile の criteria のもの）。implementation の工程では、さらに conditions の確かめ（手順 2）で、申告の無い未達が 0 件で、conditions が 1 件以上あること。profile で外した（excluded の）観点は N/A ではなく、採点の分母に入らない。
   - **確定の保留**: 「この変更に存在しない成果物」として宣言していない N/A の weight の合計が 30 以上（運用者の目安。由来は [references/history.md](references/history.md) の 1.15.0）の時、または PASS でも high の missing_perspectives が残った時は、確定させずに記録し、別エージェントか利用者に profile が対象に合っているかを確かめてもらう（呼び出し元が自分で確定しない）。high の missing_perspectives で保留した時は、対象を直すか、別エージェントがその害は起きない（または別の check で止まる）と確かめるまで確定しない。profile の確認だけでは解かない。
   - **must_pass を N/A にできる条件**: その criterion が対象とする成果物の種類が、その変更に存在しない場合に限る(例: 設計書を持たないスクリプト1本の修正)。依頼時に「この変更に存在しない成果物」として宣言し、レビュアーが N/A と判定し、**`na_criteria` に理由つきで現れている**ものだけを合格扱いとする。存在するのに書いていない場合は N/A にせず FAIL とする。
   - **範囲の外の指摘と持ち越し（implementation）**: must_pass の観点の合否は severity と独立に決める。new_in_unchanged は課題の note（課題が無ければ写しの置き場の `carried.json`）に持ち越し、FAIL の間は次の回に「持ち越しの指摘」として渡す。PASS した時は、完了を報告する前に、持ち越しと、直っていないまま findings に残った前回の指摘を（どちらも「任意」と書いた物を除く）1 件ずつ「直した」か「起票した（課題の ID）」にする。PASS した回に out_of_scope_findings が残ったら、別のレビュアー（readonly-reviewer）に、指摘・脅威の範囲を宣言した文書・実装のパス・試験の記録・利用者向けの文書・道具を呼ぶ所（hook・gate・CI の設定など。R-3 の確かめに使う）を渡し、1 件ずつ trust_boundary の check 5 で止まるか、書き手以外が混ぜえない入力の既知の限界に当たるか、check 5 のただし書きの一覧の項目に当たりその項目の条件をすべて満たすか〈R-1 は範囲の宣言・警告の試験・利用者向けの文書の記載、R-2 は範囲の宣言・解いて照合する表記ごとの試験・利用者向けの文書の記載を、R-3 は範囲の宣言・道具を呼ぶ所・利用者が読む説明の記載を読む〉を確かめさせて、記録を課題の置き場に残す。どれにも当たらない指摘があれば findings に戻し、FAIL として扱う。
   - FAIL → findings を修正して同じ工程を再レビュー。PASSするまで次工程に進まない。不合格の後の進め方は、共通の規則（`.claude/skills/_shared/review-conflict-policy.json` の loop_policy）に従う（このファイルが無い環境では、不合格なら修正して再レビューする。回数で止めない）。
   - PASS → 次工程へ。コミットメッセージ末尾に `review-gate:<stage> PASS <score>` を1行入れる（profiles を持つ観点定義では `review-gate:<stage>(<profile>) PASS <score>`。宣言なしで既定を使った時も profile 名を付ける）。
   - **途中の PASS（implementation）**: PASS でも conditions に未達か未検証が残る時は途中の PASS とし、コミットメッセージの行の末尾に「途中（未達 n・未検証 m）」を付ける。commit して次の回へ進んでよいが、課題を完了と報告せず、台帳を done にせず、残った条件に当たる要件も passing にしない。課題を完了にできるのは、未達が 0 件の PASS があり、残った未検証の条件の 1 件ずつに、満たした結果の記録（パスか URL）を課題に書いた後だけ。未達を無くす道は 2 つだけ: 実装して implementation の審査をもう 1 回通す。または、条件を変える・別の課題へ移す事を利用者か実装した者とは別の者の審査に認めてもらい、その記録のパスを票か計画に書いて審査をもう 1 回通す。「起票した」だけでは未達は無くならない。
4. **観点の自己更新**: レビュアーの `missing_perspectives` に妥当な提案があれば、または開発中に観点の抜け漏れに気づいたら、その場で criteria JSON に criterion を追加する(weight の合計 100 を保つ。profiles も change_rules も無い観点定義〈spec・test・release〉では、weight もその場で調整してよい。test.json の red_evidence は除く。それ以外の weight・must_pass の変更と観点の追加は、下の承認制に従う)。commit は、その repo が決めた skill の変更の審査（Job-Automate では review-skill）に PASS した後に行う（決まりが無い環境では、作成者と別のエージェントが、足した観点を確かめた後）。足す観点には、根拠の欄（practices・principles・operational_reason のどれか）を付ける。必須の TDD の項目（tdd-practices.json の `ext.must_pass` が true）の ID を practices に足す・消す事、項目の `ext.must_pass` を変える事、その `ext.gate_exclusion`・`ext.gate_pending` を足す・変える事は、下の承認制に従う。スキルは育てるもの。
   - **change_rules を持つ観点定義**（harness-plan.json）: その場で自己更新しない。変更は観点定義の `change_rules` に従い、作成者と別のエージェントの承認を経てから行う（check を足すことだけは承認なしでよい）。
   - **自己更新の対象外（承認制）**: profiles を持つ観点定義では、`profiles`・`default_profile`・`pass_rule` の変更、どれかの profile が採点に使う観点の must_pass・weight の変更、check の追加以外の書き換え（削除を含む）、観点の追加（どれかの profile の criteria か excluded に入るため）は、その場で行わない。test.json の red_evidence の 1 番目の check の削除・文言の変更、この観点の must_pass・weight の変更、その求めを狭める文や check の追加も、同じ扱いにする（design.json の test_strategy が渡した網羅を受け持つため）。食い違いを記録し、利用者の判断か別エージェントのレビューを経てから入れる。check を足すことは自由（上に挙げた、test.json の red_evidence の 1 番目の check の求めを狭める check と、次の文の check を除く）。ただし、review-gate の criteria の check のうち、implementation.json の trust_boundary の check 2・5 と design.json の cli_contract_env の 5 番目の check について、範囲の外にしてよい例外（ただし書き・その一覧の項目）を足す・広げる・変えること、これらの観点を excluded にする profile を足す・変えること、どこに書くかを問わずこれらの check の範囲の外を広げる文（severity_rule・SKILL.md の確かめの区分を含む）や範囲の外へ置くことを認める check を足すことは、利用者の承認だけで行い、別エージェントのレビューだけでは行わない（例外を消して厳しくする変更は、上の一般の承認でよい。Job-Automate リポジトリで利用者が決めた〈CR-118〉。他のプロジェクトにコピーした時は、移植先で承認役を決め直し、決めるまではこの文のとおり利用者の承認にする）。構造の規則は criteria JSON の `profile_rules` にある。

   **観点の自己検証**: criteria JSON の checks を「厳格」と称する前に、意図的に劣化させたサンプル(基準を満たさないよう壊した対象)を実際にレビュアーへ通し、当該 criterion が FAIL することを確認する。FAIL しない check は基準が緩すぎるため、checks の記述を締め直す。commit は、手順 4 の始めの段の決まりに従う。skill 無しとの比較の評価は作らない。無い時は、判定の形も観点も無く、比べる物が出ないため。

   **孤立チェックの点検**: 上記に加え、criteria JSON 内の各 criterion が実際に score/verdict へ反映されているか（採点ロジックから参照されない孤立した check がないか）も定期的に確認する。checks を追加・変更した際、それが `weight` 計算や `must_pass` 判定のどちらにも紐付いていなければ、レビュアーがそのcriterionを検証しても結果が採点に反映されない不整合となる。profiles を持つ観点定義では、`profile_rules` の構造の規則（各 profile の criteria と excluded が全観点を重なりなく覆う、owner の所属と must_pass の受け持ち、移行中の除外の pending、profile ごとの合計 100、変更の前後で must_pass の weight の合計が減っていない）も確かめる。

## 使用例

- 「仕様をレビューして」→ `criteria/spec.json` を読み、仕様書のパスだけを渡してレビュアーを起動 → JSON が返る → `verdict: PASS`・score 92・high が 0 件ならコミットメッセージ末尾に `review-gate:spec PASS 92` を入れて設計へ進む。
- 設計書が無いスクリプト1本の修正 → 依頼時に「この変更に存在しない成果物: 設計書」と宣言 → レビュアーが `na_criteria` に理由つきで挙げた criterion だけ N/A として按分される。design ゲートでは、手元で起動するスクリプトなので `profile: local-cli` も宣言する。
- ローカルの検査 script の設計 → `profile: local-cli` で design ゲートを回す → 公開 API の観点（auth_secrets など）は採点されず、出力と資格情報・CLI の契約・書き込みの安全性・既定値の根拠の観点で採点される → PASS ならコミットの行は `review-gate:design(local-cli) PASS 85`。
- JSON から静的な HTML を作る手元の生成器の実装 → `profile: local-cli` で implementation ゲートを回す。重さと範囲の規則の行が入り、security の代わりに trust_boundary で採点される。設計書に脅威の範囲（入力を書く人、出力を読む人、防ぐもの、範囲の外）が無ければ trust_boundary が不合格。2 回目からは前回の写しを渡し、変えていない箇所の軽い指摘は new_in_unchanged に入る。
- 合格の条件が 5 件で、README の 1 件は次の回に回す実装 → 依頼文に「この回で終えない条件: 使い方が README に書いてある」と書く → 答えの conditions は 4 件が達成、README が未達で declared が true → ほかも満たせば途中の PASS で、コミットの行は `review-gate:implementation(local-cli) PASS 88 途中（未達 1・未検証 0）`。課題は開けたままにし、次の回は「この回で終えない条件: なし」と、この回の conditions を渡す。
- design ゲートが `test_strategy` で FAIL → テスト戦略の節を足して同じ工程を再レビューする。テストコードは書き始めない。
- 規則を変える計画（CLAUDE.md と skill を直す計画）→ `criteria/harness-plan.json` で審査する。依頼文に change_rules の行を入れる → 点が 85 でも high が 1 件あれば FAIL。観点を足したくなったら、change_rules に従って別エージェントの承認を経る。

## 運用ノート

- **観点の変更の記録**: weight や profile を動かした経緯は [references/history.md](references/history.md) に残す。
- **harness-plan.json の移植**: この観点定義は、このリポジトリの置き場（`.tmp/work/<課題>/`）と台帳（provenance.json・knowhow.json・skill_review_gate・knowhow_check）を前提にしている。移植先にこれらが無い時は、check の中の台帳の名前を移植先の台帳に読み替え、承認の記録の置き場を移植先の課題の置き場に変える（変えるのも change_rules の承認制）。ループの check は loop-engineering.json と公式の原則 2 件（`workflow.unattended-run-checklist`・`verification.gate-strength`）を読むので、一緒に移す。ハーネスの計画を審査しない移植先では、このファイルを入れない。
- **プロジェクトへの導入**: この skill をプロジェクトの `.claude/skills/` にコピーし、check が指すカタログ（`.claude/skills/_shared/best-practices/general/`）が無い環境では、check の文に書かれた要約だけで採点する（check の文に、ファイルが無い時の扱いが書いてあれば、その文に従う。例: harness-plan.json のループの check は high で返す）。その環境では、この扱いの 1 行を手順 2 の依頼文に足して審査役へ渡す。criteria JSON にそのプロジェクト固有の観点(ドメイン固有のセキュリティ要件・設計テーマ等)を追記して使う。汎用観点のまま使うより精度が大きく上がる。profiles を持つ観点定義に観点を足す時は、各 profile の criteria か excluded にも入れ、profile ごとの合計 100 を保つ（手順 4 の承認を経る）。移行中の除外の `pending` は、移植先の課題の ID に置き換えるか、移植先で受け持ち先を決める（課題の台帳が無い移植先では「移植元で移行中」と読み替え、出力に列挙するだけにする）。
- **具体化の粒度**: 「ドメイン固有のセキュリティ要件」のような抽象語のままcriteriaに残さず、実在する固有名詞に置き換える。例: `security` criterionの checks を「秘密情報がログに出ない」で止めず「〈そのプロジェクトが実際に扱う認証方式の名称〉のトークンが〜」のように、そのプロジェクトのREADME/設定ファイルから拾える具体名詞(認証方式・主要な外部サービス名・その業界特有の規制用語等)まで踏み込んで書く。抽象語のままのcriterionはレビュアーが一般論で採点してしまい、そのプロジェクト固有の失敗パターンを拾えない。
- どの変更をこのゲートに通すかは、その repo の審査の重さの決まり（Job-Automate では `.claude/agent-separation.md` の「審査の重さ」）に従う。決まりが無い環境では、小さい変更(typo・文言修正)でも工程をまたぐなら省略せず、飛ばしてよい例外は docs 以外に影響しない誤字修正のみ。
- **PASS後のfindings対応**: PASSした上で残ったfindingsを修正する編集が「レビュアーの指摘をそのまま反映するだけで新しい意思決定を含まない」場合、即時の再レビューは不要。次にその工程を通るときのレビューで検証する(無限ループ防止)。新しい判断を足す修正はこの例外に当たらない。
- レビュアーには結論だけでなく location を出させ、修正を機械的に適用できるようにする。
- **観点と対象の矛盾**: FAIL のたびに、N/A の weight の合計・繰り返す missing_perspectives・直しても上がらない点を確かめる。profiles を持つ観点定義では、種類が合わなければ profile を選び直し、合う profile が無ければ手順 4 のとおり追加を記録して判断を仰ぐ。profiles を持たない観点定義では、矛盾を共通の規則の S1 として見直しに回す。背景と型は `.claude/skills/_shared/review-conflict-policy.json`（このファイルが無い環境では、この段落だけで扱う）。
- **手続きとcriteriaの突き合わせ**: 規則文書が別ゲートの通過を手続きとして指示する場合、そのゲートの criteria の must_pass と両立するか(指示どおり進めると必ずFAILする順序になっていないか)を突き合わせる。
- **ループの観点の範囲**: 自律して繰り返し動くループの観点（loop-engineering のカタログ）を見るのは harness-plan の審査だけ。ループを製品のコードや定期実行の設定として作り、design・implementation の審査に回す時は見られないので、設計の前に harness-placement-review の手順 A で項目ごとの案を作る（この skill が無い環境では、カタログの項目と、公式の原則 `workflow.unattended-run-checklist`・`verification.gate-strength` を、設計書に 1 つずつ書く）。
- **強制の限界**: このゲートはレビュアーの判定に依るので確率的で、機械的に保証されるものではない。決定的な検査にする案は、Job-Automate リポジトリでは `.claude/skills/_shared/compliance-status.json` の findings（CR-12・backlog）にある。他のプロジェクトにコピーした場合、このファイルは無いので読み飛ばしてよい。
- 単一セッションでの開発フロー全体は `single-session-tdd` skill、3ターミナル分離で回す場合は `three-agent-tdd-workflow` skill を参照。
