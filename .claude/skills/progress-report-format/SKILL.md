---
name: progress-report-format
description: "進捗報告（今週の進捗・週報・状況報告）を、固定の章立て（今回できるようになったこと／まだ課題として残っていること／取り組み別の状況／対外活動／来週の予定）で出力する。形式は criteria/report-format.json に構造化して保存してあり、データ（progress-report/v1）を検証して整形する。Use when the user asks '今週の進捗を出して', '進捗報告をまとめて', '週報を作って', '進捗を報告形式で'. 使わない場面: 応答末尾の 4 行の進捗サマリ（各 CLAUDE.md の別の規則）、議事録、成果物のレビュー。"
allowed-tools: Read Write Glob Grep Bash(python:*) Bash(git log:*)
argument-hint: "[期間 YYYY-MM-DD〜YYYY-MM-DD（省略時は直近 1 週間）]"
metadata:
  provenance: domain-prompt
  version: "1.3.0"
---

# 進捗報告の形式

進捗報告は最後に、この形式で出力する。形式の正本は `criteria/report-format.json`（章・見出し・行の書式・段階と状態の語・書き方の規則）。この SKILL.md に章や規則を重ねて書かない。

**出力例は型であって内容の雛形ではない。** 章の数・順序・見出し・行の書式を固定し、中身は毎回の作業の事実から書く。例の中身（件数・取り組み名）を流用しない。

## 前提

- Python 3.7 以上と git が使えること。
- この skill をリポジトリの `.claude/skills/` に置き、リポジトリのルートから実行する前提でパスを書いている。`~/.claude/skills/` に置いた場合は、`python .claude/skills/progress-report-format/scripts/...` を skill のディレクトリからの相対（`python <skill のディレクトリ>/scripts/...`）に読み替える。

## 使用例

- 利用者「今週の進捗を出して」→ 直近 1 週間の commit と会話から事実を集め、データを書いて整形し、5 つの章の報告を最後に出力する。
- 利用者「2026-01-05〜2026-01-18 の進捗報告を作って。この期間は commit が無い」→ 期間内の commit が 0 件でも、会話と記録で確かめられる事実だけで書く。事実が無い章は「記録なし（要記入）」とし、作業の成果を推測で足さない。

## 手順（リポジトリのルートから実行）

1. 期間を決める。引数が無ければ直近 1 週間。事実は git の履歴、記録、会話で確かめられるものだけを使う。履歴は次の形で取る。
   `git log --since='<開始日> 00:00:00' --until='<終了日> 23:59:59' --format='%h %ad %s' --date=short`
   日付だけを渡すと git は時刻に現在時刻を補う（`--since=<日>` `--until=<日>` を同じ日で渡すと 0 件になる）ので、時刻まで書いて終了日を丸ごと含める。終了日の指定が無ければ `--until` は付けない。
2. `criteria/report-format.json` の `writing_rules` に従って、データを書く。形は `examples/report.example.json`（schema `progress-report/v1`）。作業用の置き場は `.tmp/reports/`（commit しない）。
   - 取り組みごとに `stage` と `progress` を、criteria の `stages` と `progress_phrases` にある語から選ぶ。補足は `note`。
   - 調べた不具合・解決した問題は、原因と直し方まで「今回できるようになったこと」に書く（規則 `w-issues`）。作業中の診断結果（ログ・応答・レビュー指摘）を会話と記録から洗い出し、書き漏らさない。原因が未確定のものは課題の章にも載せる。
   - 把握できない章（対外活動など）は推測で埋めず、「記録なし（要記入）」と書く。
3. 検証と整形: `python .claude/skills/progress-report-format/scripts/render_report.py .tmp/reports/<名前>.json`
   - 終了コード 1: データが形式に合わない。理由が stderr に出る（stdout は空）。JSON を直して再実行する。
   - 終了コード 2: JSON ファイルのパスの誤り、または JSON として読めない（読み込み・引数の誤り）。パスと JSON の構文を確かめて再実行する。
4. 点検: 整形結果と `criteria/report-format.json` の `writing_rules` を、別エージェント（`readonly-reviewer`。無ければ `general-purpose` に書き込み禁止を明記）に渡し、規則違反を挙げさせる。違反があれば JSON を直して手順 3 からやり直す。違反が無くなるまで次へ進まない。
5. 整形結果を、進捗報告の最後にそのまま出力する。

## 試験

`python .claude/skills/progress-report-format/scripts/test_render_report.py`（7 件）。

## 評価シナリオ（skill を使わない場合との比較）

1. 通常の週: 期間内に commit と会話の記録がある。skill ありは 5 章が固定の順序・見出しで出て、取り組みが「段階＋状態」の 1 行になる。skill 無しは章立てや語が回ごとにぶれる。
2. 不具合を直した週: 診断で原因が分かった不具合がある。skill ありは「何が起きたか → 原因 → どう直したか」が 1 項目で「今回できるようになったこと」に入る。skill 無しは原因が抜けるか、作業名の羅列になる。
3. 事実が少ない週: commit が 0 件で対外活動の記録も無い。skill ありは「記録なし（要記入）」を明示し、検証でも通る。skill 無しは成果や面談を推測で補いやすい。

## 制約

- 整形は章立てと行の書式を機械で揃えるだけ。内容が事実かどうか、平易かどうかは検査しない（手順 4 の別エージェントの点検が `writing_rules` を見る）。
- 応答末尾の 4 行サマリ（問題・状態・次の一手・一般向け要約）は別の規則で、置き換えない。

## 更新履歴

- 1.3.0: 書き方の決まり（criteria の writing_rules）に w-link-html（報告から詳しく見る資料を指す時は HTML を指す）を足した。
- 1.2.0: 終了日の指定（`--until`）と終了コード 2・commit 0 件の対処を追記。別エージェントの点検を手順に追加。使用例・評価シナリオ・前提を追加。allowed-tools を使うコマンドに絞る。
- 1.1.0: 以前の版。
