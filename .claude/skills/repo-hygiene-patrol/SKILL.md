---
name: repo-hygiene-patrol
description: "プロジェクトのファイル構造衛生を検査し、バージョン番号付きファイル(_v2/_old/_backup等)、OS由来のゴミファイル、ルートに残ったビルドの出力、肥大化ファイル、.gitignore漏れ、ルート直下の散らかり、文書の数値目標の食い違いを検出する。手動専用で、/repo-hygiene-patrol で起動する（自然文では自動起動しない）。使う場面の例: 'ファイル構造をチェックして', 'リポジトリの衛生チェック', '散らかりを検出して'。汎用skillのため、対象プロジェクトのディレクトリ規約は実行時に確認する。使わない場面: 変更差分のレビュー(review-changes)、skill 定義の品質採点(review-skill)、skill 体系の監査(skills-audit)。"
disable-model-invocation: true
allowed-tools: Read Grep Glob Bash(find:*) Bash(grep:*) Bash(ls:*) Bash(pwd:*) Bash(git ls-files:*) Bash(git rev-parse:*)
metadata:
  provenance: author-preference
  version: "1.3.7"
---

# リポジトリ衛生パトロール

## 概要

手動専用の skill（`disable-model-invocation: true`）。利用者が `/repo-hygiene-patrol` と入力したときだけ実行する。自然文の依頼では自動で起動しない。

プロジェクトのファイル構造が乱れていないかを検査する。個別プロジェクトの配置規約(ディレクトリ構成)は事前に把握できないため、規約に依存しない一般的な散らかりパターンのみを機械的に検出する。特定プロジェクトの規約(root allowlist等)に照らした検査が必要な場合は、そのプロジェクト固有の validator を先に確認しそちらを優先する。

## 前提条件

- POSIX 互換シェル(bash / Git Bash 等)で `find`・`grep`・`ls`・`git` が使えること。Bash ツールで実行する。Windows の素の PowerShell/cmd では checks.json のコマンドが動かない。
- カレントディレクトリが検査対象プロジェクトのルートであること。実行前に `pwd` で確認する。
- `gitignore_gaps` は git 管理下でのみ意味がある(下記「失敗時の対処」参照)。

## 検査項目

観点定義 (SoT) = このスキルのフォルダ内の `criteria/checks.json`(`SKILL.md` と同じフォルダ基準の相対パス。この repo では `.claude/skills/repo-hygiene-patrol/criteria/checks.json`。他の場所へ置いた環境ではそのパスに読み替える)。7項目（機械判定 6 + 目視 1）それぞれの検査コマンド・severity判定ルールを保持する(本文へ prose 重複記載しない)。各 `id` を上から順に実行し、ヒットした場合は対応する `severity`(HIGH/MEDIUM/WARN)で報告する。`root_clutter`（command が null の目視項目）・`root_build_residue`（規約で決めた出力先は除く）・`numeric_target_drift`（機械コマンドだけで判定できない部分を含む）は `rationale`/`severity_rules` を Read してから判断する。`gitignore_gaps` と `numeric_target_drift` には先に実行する `precheck` がある。

## 失敗時の対処

- 失敗は終了コードで判別する（標準エラー出力は捨てず、そのまま見る）。`find` と `ls` は 0=実行できた（出力が空ならヒット無し）、0 以外=検査不能。`grep` は 0=ヒット、1=ヒット無し、2 以上=検査不能。`command not found`（終了コード 127）や `find` / `grep` の 2 以上は、その項目を `[WARN] 検査不能(終了コードと標準エラーの1行)` として出力に載せ、他の項目は続行する。時間切れで打ち切られた時は、制限時間を延ばして 1 回だけやり直し、また切れたら検査不能（時間切れ）とする。
- git 管理外のディレクトリ: `gitignore_gaps` は precheck の `git rev-parse --is-inside-work-tree` が終了コード 128 で終わり、標準エラーに `not a git repository` と出る。この時だけ「対象外(git 管理外)」として報告し、他の項目は実行する。ほかの 0 以外は、git が無い時（127）も含めて「検査不能」とする（git 管理下かどうかが分からないため）。
- `numeric_target_drift` の対象パス(`CLAUDE.md`・`.claude/`・`docs/`)が無いプロジェクト: precheck の `ls -d CLAUDE.md .claude docs` で存在を確かめ（無いパスの `ls` エラーはここでは想定内）、存在するパスだけを grep に渡す（無いパスを渡すと終了コードが 2 になる）。全て無ければ「対象外」と報告する。
- ヒットが数百件を超えるとき: 先頭 20 件程度を示し、見出しと Total には総件数を書く。
- `os_artifacts` の `find` は Git Bash(MSYS)前提の検査。終了コード 0 で出力が無ければ「ヒット無し」、0 以外なら `[WARN] 検査不能(理由)` とする。

## 出力フォーマット

```text
=== Repo Hygiene Patrol ===
Date: YYYY-MM-DD

[HIGH] (ヒットの件数)
- id: パス（根拠: 検査コマンドの出力行をそのまま引用）

[MEDIUM] (ヒットの件数)
- id: パス（根拠: 同上）

[WARN] (ヒットの件数。検査不能 N 項目)
- id: パス（根拠: 同上）
- id: 検査不能（終了コードと標準エラーの 1 行）

[対象外] (項目の数)
- id: 理由（例: git 管理外）

[OK] 問題なし (項目の数)

[項目の内訳] ヒットあり A + 検査不能 B + 対象外 C + OK D = 6

[目視] root_clutter: 要確認 N 件 / 該当なし
- パス: 理由（照らした記載: ファイル:行、または「規約なし」）

Total: X issues found
```

数え方:
- ヒットの件数は、検査コマンドの出力のうち指摘にした行の数。1 行は一番重い重さで 1 回だけ数える。出力があっても指摘が 0 行の項目は OK に入れる。Total は HIGH・MEDIUM・WARN のヒットの件数の合計で、検査不能・対象外・目視は入れない。
- 機械判定の 6 項目は、「ヒットあり」「検査不能」「対象外」「OK」のどれか 1 つに必ず入る（4 つの項目の数を足すと 6。[項目の内訳] に書く）。目視の root_clutter はどれにも入れない。
- 目視の root_clutter が要確認の時は、対象のパスごとに 1 行を書く。該当なしの時は、その行を書かない。
- 0 件の節も見出しを残し、0 と書く。

各指摘には、検査コマンドの出力から該当行をそのまま引用して根拠にする（出力に無いパスや件数を推測で書かない）。出力が空の項目は、指摘にせず OK の数に入れる。

## 使用例

```text
ユーザー: 「/repo-hygiene-patrol を実行」
→ カレントがプロジェクトルートか確認し、checks.json の 7 項目（機械判定 6 + 目視 1）を上から順に実行
→ 例: report_v2.md を検出 → [HIGH] versioned_filenames、docs/ 内に「80点以上」が 3 箇所 → [MEDIUM] numeric_target_drift
→ 上記フォーマットで報告し、削除・移動は実施前にユーザー確認を取る
```

```text
ユーザー: 「/repo-hygiene-patrol を実行」(git 管理外のディレクトリで)
→ gitignore_gaps は precheck が 128（not a git repository）なので [対象外] (1) の節に「gitignore_gaps: git 管理外」と書き、残り 5 項目の機械判定と目視 1 項目を実行
→ `.DS_Store` を検出 → [HIGH] os_artifacts（根拠: find の出力 `./assets/.DS_Store`）。削除と .gitignore 追記はユーザー確認後
```

```text
ユーザー: 「/repo-hygiene-patrol を実行」(Windows の素の PowerShell で)
→ find / grep が終了コード 127 などで失敗し、標準エラーに command not found
→ 各項目を [WARN] 検査不能(終了コードと標準エラーの1行) として載せ、Git Bash で再実行するよう案内する(結果を推測で埋めない)
```

```text
ユーザー: 「/repo-hygiene-patrol を実行」(問題が無いプロジェクト)
→ 機械判定 6 項目が全て終了コード 0（find）または 1（grep のヒット無し）で出力が空 → [OK] 問題なし (6)
→ root_clutter は目視で確認し [目視] 該当なし と書く。Total: 0 issues found を報告する
```

エッジケース: `*_copy*` に一致しても、意図的な名前(例: ライブラリ名の一部)の場合がある。ヒットは「候補」として示し、断定しない。

## 対応アクション

- **HIGH**: 即時修正を提案(バージョン番号付きファイルは Git 履歴への統合、OS由来ゴミは削除+`.gitignore`追記)
- **MEDIUM**: 報告後にユーザー確認を取って、項目ごとの直し方で直す（`root_build_residue` は削除か移動。`gitignore_gaps` は `.gitignore` への追記と、`git rm --cached` で追跡だけを外すこと。`numeric_target_drift` は、数値を消して、強制する設定の行への参照に書き換えること。後の 2 つでは、ファイルを削除・移動しない）
- **WARN**: 報告のみ(ユーザー判断)
- **OK**: 項目の数だけを書く(対応は不要)

HIGH または MEDIUM の問題が検出された場合、修正を実施してよいかユーザーに確認すること。ファイルの削除・移動は必ずユーザー確認後に行う(本 skill 自身は非破壊のレポート生成に徹する)。

---

## 評価シナリオ（skill 無しとの比較の観点つき）

1. バージョン名付きファイルの検出: `report_v2.md` と `notes_old.txt` を置いた一時ディレクトリで実行する。比較の観点: skill 無しの素の依頼では検出の基準が毎回違うが、skill ありでは checks.json の find の出力行を根拠に [HIGH] として引用し、件数が再現する。
2. 検査不能の扱い: PowerShell など find が使えない環境で実行する。比較の観点: skill 無しでは結果を推測で埋めがちだが、skill ありでは終了コードで [WARN] 検査不能 と判別し、推測で埋めない。
3. 非 git ディレクトリと目視項目: git 管理外で実行する。比較の観点: skill 無しでは git ls-files の失敗を「問題なし」と読みやすいが、skill ありでは precheck で「対象外」と報告し、root_clutter を OK の件数に混ぜず [目視] として分ける。

---

## 更新履歴

- 1.0.0 (2026-08-31): 作成。
- 1.1.0: checks.json の参照を skill フォルダ基準に変更。os_artifacts の判定方法を失敗時の対処へ追記。version を追加。
- 1.2.0: 使用例を 4 件に増やし、出力に検査コマンド出力の引用（根拠）を求める記述を追加。更新履歴の形式を版数基準に統一。
- 1.3.0 (2026-11-26): 起動方法 /repo-hygiene-patrol と手動専用を明記。失敗判別を終了コードに変更し checks.json の 2>/dev/null を除去。root_clutter を目視項目として分離。allowed-tools を絞り、しきい値の根拠と評価シナリオを追加。
- 1.3.1 (2026-12-25): 手動専用の skill の説明は Claude に届かないので、「依頼を受けたら案内する」の文を外した。
- 1.3.2 (2026-12-25): checks.json の項目ごとに、根拠の項目の番号（`practices`）か、出典の無い運用判断だという理由（`operational_reason`）を付けた（CR-149）。観点の文と判定は変えていない。
- 1.3.3 (2026-12-26): 出力の形に [対象外] の節を足し、件数と Total の数え方を決めた（CR-156）。検査の項目と重さは変えていない。
- 1.3.4 (2026-12-26): `gitignore_gaps` の precheck が 0 以外の時を、git 管理外（128）は「対象外」、git が無い時（127）などは「検査不能」に分けた。時間切れの扱い、項目の内訳の行、数値目標とみなさない行の例を足した（CR-223）。検査のコマンドと重さは変えていない。
- 1.3.5 (2026-12-27): 目視の root_clutter が要確認の時に、対象のパスと理由と照らした記載を書く欄を足した。出力が空の項目の書き場所を、OK の数にそろえた（CR-233）。検査の項目と重さは変えていない。
- 1.3.6 (2026-12-28): 根拠の項目の番号 1 つを、共通の形へ移した観点 JSON の id に直した (CR-82)。観点の文と判定は変えていない。
- 1.3.7 (2027-01-01): MEDIUM の対応を項目ごとの直し方に分けた（前は全部「削除/移動」で、数値を書いた文書や追跡中のファイルの削除を提案しうる書き方だった）。`numeric_target_drift` に、実際の強制値の探し先と、探せなかった時は HIGH にしないことを足した（CR-215）。検査のコマンドと重さの区分は変えていない。
