# Job-Automate の harness・skill 改善ロードマップ（全課題の優先順位）

[← README.md](../../README.md)

このリポジトリ（Job-Automate）の harness・skill・カタログの改善課題のうち、進行中のもの全部を、工程に分けて通しの順位で並べた長期計画。課題の置き場は 2 つある（[課題台帳 compliance-status.json の CR](../../.claude/skills/_shared/compliance-status.json) と [issue/ の票](../../issue/README.md)）。両方の課題を 1 つの順位表に載せ、各課題にはこの計画のパス（`docs/plans/harness-improvement-roadmap.md`）と順位を書く。台帳では各 CR の `plan` と `plan_rank` の欄に、issue/ の票では先頭の「優先度」の次の行に書く。

[issue/ROADMAP.md](../../issue/ROADMAP.md) の工程 A〜D は、issue/ の票の中の作業の段取りとして残す。課題どうしの順番は、この計画を正本とする（2 つの置き場を 1 つに寄せるかは CR-77 で決める）。

## 次の一手

- 今すぐ着手できるのは 1 位〜7 位（工程 1）。CR-81（不合格を回数で打ち切る規則をなくす）は 2026-12-02 に段 3（移植の側）まで終えた。CR-34 は 2026-12-02 に終え、残りを CR-100（新設原則の採用状況の評価、工程 2）と CR-101（基準の変更と同じ回に直す原則の文、工程 7）に分けた。1 位（CR-74）と 2 位（CR-91）はどちらも git の hook と settings.json の登録を差し替えるので、続けて行う。CR-96（課題の合格の条件と関連の相対パス）と CR-97（課題を 1 件ずつ解決し、終えるたびに引継ぎ資料を作る決まり）は 2026-12-01 に終えた。CR-80（公開済みの履歴の扱いと commit の作者のメール）は 2026-12-02 に終えた（履歴は書き換えず、メールは利用者の判断で今のまま）。
- 利用者の確認を待っているもの: CR-79 の案の採否、CR-27 の実施の範囲、CR-11 の claude.ai へ配布するか。
- 工程 2 の先頭の CR-92 は、設計とレビューだけで、実装はしない。

## 順位の決め方

上から順に当てはめて並べる。

1. 外部への漏れ（公開リポジトリへの固有名など）と、並走する作業を止める問題を先に塞ぐ。不可逆な被害か、毎日の作業を止めるものだからである。
2. 他の作業の前提になる設計と、P1・High の課題を先にする。
3. 依存の向きに従う。台帳の note・related と、票の「先行課題」に書かれた依存だけを「先にやる課題」に書き、それ以外のつながりは「関係」に書く。
4. 同じ条件なら、優先度（P1 → P3）、重大度（High → Low）の順にする。
5. 同じ skill を直す課題は、続けて並べる。skill の再レビューを 1 回で済ませるためである。このため、同じ skill の P2・P3 の課題が P1 の課題の間に入ることがある。工程は、この 1〜5 で並べた結果を目的ごとに区切ったもので、優先度より上には来ない。
6. P3 の一般の出典の取り込みは、利用者の意向（余裕がある時に取り込む）に従って最後の工程にまとめる。中の並びは「このリポジトリにその場面があるか」を第一、「ライセンスの制約の軽さ」を第二の基準にする。

ベストプラクティスの登録簿にかかわる課題（CR-34・CR-74・CR-78・CR-82・CR-85〜CR-90・CR-92）の並びは、2026-11-29 の独立レビューの結論をもとにした。

## 工程

| 工程 | 目的 | 次の工程へ進む条件（観測の方法） |
|---|---|---|
| 1 | 漏れと鮮度と並走の問題を塞ぎ、公式カタログの検査を直す | 対象名の gate が push の時に働く（hook の試験が通る）。skill のレビューの gate が担当分の skill を見る（CR-91 の試験が通る）。`harness_check.sh` の BP02 が WARN でなく、BSD の date でも日付を読める（CR-45 の試験）。公式原則の件数を散文に固定する行を検査が止める（CR-46 の試験）。CR-81 の規則が各 skill から消える（grep で 0 件）。issue/anthropic-05 の完了条件（3 つの OS で結果が一致）を満たす |
| 2 | 他の作業の前提の設計と、P1 の課題を片づける（規則の再利用の設計、他のリポジトリの監査とセットアップの入口、基準の統一・ルール変更のレビュー・行動評価） | CR-92 の設計が別エージェントのゲートを通る。clone した直後に全体の監査を実行でき、対象側に原則ごとの課題と改善計画のファイルができる。P1 の課題がすべて done になる |
| 3 | review-gate の観点の基準をそろえる | review-gate の観点で N/A の按分をしなくなる（profile ごとの観点の組が criteria にある）。基準の数値が 1 か所にある（`check_skill_review_consistency.py` が exit 0） |
| 4 | カタログを共通の形にし、文書の観点を整える | 登録簿の `migrating_allowlist` が空になり、`best_practices_catalog.py check` が exit 0 |
| 5 | レビューと評価の仕組みの残りを固める | skill 以外の harness の変更にもレビュー記録が残る。skill ごとの評価のシナリオとモデルごとの記録がある |
| 6 | skill の品質の残りを直す | 対象の CR がすべて done になる |
| 7 | 一般のソフトウェア工学の出典を取り込む | 取り込んだ領域ごとに `check --sources-dir` が exit 0。余裕がある時に 1 回に 1 領域ずつ行い、終わりは定めない |

## 順位表

順位は、この表が正本。台帳の `plan_rank` と issue/ の票の順位の行は、この表の写しである。

| 順位 | 課題 | 内容 | 優先度 | 工程 | 先にやる課題 | 関係 |
|---|---|---|---|---|---|---|
| 1 | CR-74 | 対象名の gate を push の時だけ照合する形（v3）に差し替える（CR-80 の note による）。finding の本体である移植先からの feedback のループは、受け取る仕組み（CR-72・CR-73）ができてから行う（2026-11-29 の独立レビューの判断）。gate が終わったら、その旨を台帳の note に書き、この行は feedback のループの課題として残す | P1 | 1 |  | CR-80・CR-72・CR-73 |
| 2 | CR-102 | 改善を端末ローカルの対象へ反映する決まり（KH-0021）と、記録の無い終了を止める検査。段 1 は検査、段 2 は対象ごとの反映の計画と実施 | P1 | 1 |  | CR-74・CR-67・CR-72・CR-73 |
| 3 | CR-91 | skill のレビューの gate を担当分の skill に絞る（CR-84 を統合） | P1 | 1 |  |  |
| 4 | CR-46 | 公式原則の件数を散文に固定する行を、機械で止める | P2 | 1 | CR-34 |  |
| 5 | CR-45 | BP02 の日付の読み取りを、BSD の date でも動くようにする | P2 | 1 |  | CR-48・CR-71（同じ harness-compliance-audit。台帳の note どおり同時に直す）・issue/anthropic-05 |
| 6 | CR-48 | harness-compliance-audit の起票の指示と、道具の制限の食い違い | P2 | 1 |  | CR-45・CR-71 |
| 7 | CR-71 | harness_check.sh の文字数の数え方と、回帰試験を直す（harness-compliance-audit） | P3 | 1 |  | CR-45・CR-48 |
| 8 | issue/anthropic-05 | 公式ソースの更新を、どのレビュー経路でも同じに扱う | P2 | 1 |  | CR-34・CR-45（票の完了条件『Windows・Linux・macOS で一致』は CR-45 で満たす） |
| 9 | CR-92 | 規則を場面で選んで再利用する仕組みの設計（実装は設計ゲートの後） | P1 | 2 |  | CR-78・CR-82・CR-74 がこの設計に合わせる |
| 10 | CR-77 | 課題の置き場（issue/ と台帳）を 1 つに寄せる | P2 | 2 |  | CR-72〜CR-74 の詳しい計画の置き場をこの決定で決める（台帳の note） |
| 11 | issue/anthropic-03 | 公式原則の変更を、既存のレビュー記録に反映する | P1 | 2 |  | issue/anthropic-08 の先行課題 |
| 12 | issue/anthropic-08 | 一括監査を中断から再開し、改善の前後を比べる | P2 | 2 | issue/anthropic-03 | CR-72 が再開の形（manifest）を使う |
| 13 | CR-100 | 2026-12-01 に新設した公式の 24 原則の、このリポジトリでの採用状況を評価し、観点への組み込みを決める | P2 | 2 |  | CR-34 から分けた・CR-72 の監査の手順で行う |
| 14 | CR-72 | clone した直後に、対象全体を公式原則ごとに監査する入口 | P1 | 2 | CR-34・CR-77 | issue/anthropic-08 |
| 15 | CR-73 | 監査の結果を、対象側に原則ごとの課題と改善計画として残す | P1 | 2 | CR-72 |  |
| 16 | CR-44 | 移植の契約を、移植先の配置の規則に合わせて判定できるようにする | P1 | 2 |  | CR-41・CR-05 |
| 17 | CR-41 | モデル選択の方針の移植の判定を直す | P1 | 2 |  | CR-44 |
| 18 | CR-54 | rubric の判定で、opt-out の記録の扱いを直す（CR-47・CR-52 と同時に直して、再レビューを 1 回で済ませる） | P1 | 2 |  | CR-47・CR-52 |
| 19 | CR-47 | agent-harness-bootstrap の Step 0 の適用範囲を 1 つに決める | P1 | 2 |  | CR-54・CR-52 |
| 20 | CR-52 | agent-harness-bootstrap の更新履歴の並び順（使用例の前半は直った可能性が高い。確かめる） | P1 | 2 |  | CR-54・CR-47 |
| 21 | issue/anthropic-02 | レビューの経路ごとに食い違う基準を統一する | P1 | 2 |  | CR-68 |
| 22 | issue/anthropic-04 | ルールの変更にも使える独立レビュー | P1 | 2 |  | CR-37 |
| 23 | issue/anthropic-06 | 改善の前後を行動で比べる評価 | P1 | 2 |  | CR-27・CR-28 |
| 24 | CR-75 | clone の置き場の名前を自由にする（C12 の契約に触れる） | P2 | 2 |  | CR-44・CR-72 |
| 25 | CR-66 | 採用セットを書き出す時点を、文書の間でそろえる（agent-harness-bootstrap） | P2 | 2 |  | agent-harness-bootstrap の P1 群（CR-44・CR-54・CR-47・CR-52）と再レビューをまとめる |
| 26 | CR-50 | handoff の closed の判定を、状態ディレクトリの深さに合わせる | P2 | 2 |  | CR-44・CR-54（台帳の note: P1 群の再レビューに間に合えば一緒に直す） |
| 27 | CR-61 | session の台帳の残りの課題 | P2 | 2 |  | agent-harness-bootstrap の P1 群と再レビューをまとめる |
| 28 | CR-76 | README・docs に、監査から始まる移植の流れを書く | P2 | 2 | CR-72・CR-73・CR-75 | CR-74（feedback の段も流れに入る） |
| 29 | CR-83 | review-gate の設計の観点で、何を 1 つの振る舞いと数えるかを決める | P2 | 3 |  | CR-70 |
| 30 | CR-70 | review-gate の設計の観点を、対象の種類（profile）に合わせる | P2 | 3 |  | CR-83 |
| 31 | CR-68 | tool・skill の数と description の基準の統一を、各 skill に反映する | P2 | 3 |  | issue/anthropic-02・CR-02 |
| 32 | CR-78 | 文書一般の書き方の観点を定める（作業中） | P2 | 4 |  | CR-92 の設計に合わせる |
| 33 | CR-67 | 図と文書の skill の互換化。CR-78 の段 A1 に統合済みで、完了の処理が残る | P2 | 4 |  | CR-78 |
| 34 | CR-82 | 既存カタログを共通の形に移す。順番は tdd-practices → chatbot-operation → slide → doc-practices（CR-78 の後）→ anthropic-principles（CR-34 の後に 1 回だけ） | P2 | 4 | CR-34 | CR-78・CR-92 |
| 35 | CR-79 | 文書の見せ方の型（入口の index とタブ） | P2 | 4 |  | CR-78 |
| 36 | CR-37 | skill 以外の harness ファイルにレビュー記録と検査を持たせる | P3 | 5 |  | issue/anthropic-04・CR-12・CR-39 |
| 37 | CR-12 | 工程の順序（設計 → テスト → 実装）を機械で確かめる | P2 | 5 |  | CR-37・CR-39 |
| 38 | CR-39 | レビュー結果を自動で保存する | P3 | 5 |  | CR-37・CR-12 |
| 39 | CR-27 | skill ごとの評価のシナリオと、skill 無しとの比較 | P3 | 5 |  | issue/anthropic-06・CR-28 |
| 40 | CR-28 | モデルごとの試験の記録 | P3 | 5 |  | CR-27 |
| 41 | issue/anthropic-07 | 常に読み込む指示と、用途別の手順を見直す | P2 | 5 |  |  |
| 42 | issue/anthropic-09 | 原則の編集から影響の確認までの保守の手順を 1 つにする | P2 | 5 | issue/anthropic-02・03・04・05・06・07・08 | CR-77 |
| 43 | CR-05 | provenance.json の大きさを減らす | P3 | 6 |  | CR-41・CR-44 |
| 44 | CR-62 | issue_tracker.py の出力の形をそろえる | P3 | 6 |  | CR-77 |
| 45 | CR-57 | 消した CR の番号を使い回さない | P3 | 6 |  |  |
| 46 | CR-69 | 全 skill の再レビューで残った medium の指摘を直す | P2 | 6 |  | CR-68 |
| 47 | CR-49 | review-skill の試験が macOS で落ちる | P2 | 6 |  |  |
| 48 | CR-02 | description の長さを、統一した基準に合わせる | P2 | 6 |  | CR-68・CR-11・CR-29 |
| 49 | CR-11 | frontmatter の山括弧のプレースホルダを直す | P3 | 6 |  | CR-02 |
| 50 | CR-29 | SKILL.md の本文の日付の注記を CHANGELOG に寄せる | P3 | 6 |  | CR-02 |
| 51 | CR-58 | three-agent-tdd-workflow を test-first-development に合わせる | P2 | 6 |  | CR-59 |
| 52 | CR-59 | test-first-development の low の指摘を直す | P2 | 6 |  | CR-58 |
| 53 | CR-64 | 仕様書の構成図の観点を、図の skill の正本に合わせる | P3 | 6 |  | CR-78 |
| 54 | CR-65 | 図の HTML の検査を commit 前の hook に入れる | P3 | 6 |  |  |
| 55 | CR-43 | home の claude-md skill の旧い handoff の規約を直す | P2 | 6 |  |  |
| 56 | CR-93 | 課題台帳と discovery-log の書き込みに排他が無い（並行の session が追記を消しうる） | P2 | 6 | | CR-91・CR-77 |
| 57 | CR-94 | review-gate の設計の観点に、gate の閉じ方（fail-closed / fail-open）を問う観点が無い | P3 | 6 | | CR-70 |
| 58 | CR-95 | 子プロセスを起動する試験が遅い（hook が動いている疑い） | P3 | 6 | | CR-91 |
| 59 | CR-85 | コードレビュー（Google）と、Python・Shell のスタイル | P3 | 7 |  | CR-82 |
| 60 | CR-89 | セキュリティとサプライチェーン（OWASP・NIST・SLSA） | P3 | 7 |  | CR-82 |
| 61 | CR-87 | 大規模な開発の実践（Software Engineering at Google） | P3 | 7 |  | CR-82 の tdd-practices の移し替え |
| 62 | CR-90 | アプリの構成と配置（Twelve-Factor） | P3 | 7 |  | CR-82 |
| 63 | CR-86 | 信頼性と運用（SRE・DORA） | P3 | 7 |  | CR-82 |
| 64 | CR-88 | API の設計（Google AIP・Microsoft） | P3 | 7 |  | CR-82・CR-72 |
| 65 | CR-98 | three-agent のレビュアーの『100 点になるまで指摘し続ける』を、公式の過剰報告の注意に合わせる | P3 | 7 |  | CR-81 |
| 66 | CR-99 | 実装や直しを Red より先に書いた時の進め方（入り直し・commit 済みの出口・記録での検証の限界）を決める | P2 | 7 |  | CR-81 の段 2b から分けた・CR-58 |
| 67 | CR-103 | 別エージェントのレビュアーが hook に止められた操作を書き方を変えて通さないよう、readonly-reviewer の定義に決まりを書く | P2 | 7 |  | CR-102 で起きた・CR-91 |
| 68 | CR-101 | skill-quality.json が参照する原則 4 件の判定の項目を現行の公式にそろえる（全 skill の記録が失効するので基準の変更と同じ回） | P3 | 7 | CR-92 | CR-34 から分けた |
| 69 | CR-104 | provenance-check.sh の @import と link の先を対象のルートの中に限る | P3 | 7 |  | CR-102・CR-74 |
| 70 | CR-105 | provenance-check.sh が壊れた選択記録で落ちる件と、template.md の公式の行数を直す | P3 | 6 |  | CR-81 の段 3 から分けた・CR-104・CR-46 |

issue/anthropic-01 は完了済みなので、順位を付けない。

## 守る決まりと、ぶつかる所

- アップロードポリシー（CLAUDE.md）: この計画と課題には、企業名・製品名・顧客名・端末の絶対パスを書かない。パスはリポジトリのルートからの相対パスで書く。
- skill を変える課題は、変えた skill ごとに別エージェントの review-skill を通してから完了にする（AGENTS.md）。CLAUDE.md を変える課題は、harness-compliance-audit を通す。
- `compliance-status.json` は複数の session が同時に書き換える。課題を足す時は、書き込む直前に読み直して小さく追記し、ファイル全体を古い内容で書き戻さない。
- `.claude/skills/_shared/best-practices/catalog.schema.json` と `best_practices_catalog.py` は、CR-92 の実装の 1 回にまとめて変える。CR-85〜CR-90 はスキーマを変えないので、その後に行う。
- `architecture-diagram-docs/` の一式は、CR-78 が落ち着くまで、ほかの課題では触らない。

## この計画の更新

- 課題を足した時は、この表に行を足して順位を決め、その課題に `plan` と `plan_rank` を書く。順位を入れ替えた時は、ずれた課題の `plan_rank` もすべて直す。
- 課題が終わったら、表から行を消し、残りの順位を詰める。
- 工程を 1 つ終えるたびに、順位の決め方に照らして表を見直す。
- この表と台帳の `plan_rank` が食い違っていないかは、まだ機械では確かめていない（照合の script を作るかは CR-77 で決める）。
