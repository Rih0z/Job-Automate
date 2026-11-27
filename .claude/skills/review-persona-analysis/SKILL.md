---
name: review-persona-analysis
description: "customer-persona-design skill で作成したペルソナ分析・デザイン方針の文書を、具体性・ニーズの深掘り・デザイン方針との整合性・セグメント分類・検証可能性の5軸・100点満点で客観的に採点し、S/A/B/C/D 判定とレビュー結果レポートを返す。別エージェントを起動してレビューする（自己レビューしない）。「ペルソナ分析をレビューして」「ペルソナ分析を採点して」「persona.md の成果物を評価して」等で使用。ペルソナの新規作成・書き直しには使わない（customer-persona-design を使う）。UI の実装は ibm-carbon-design-system / ui-design-guidelines、マーケティングや事業計画のペルソナは business-proposal、提案書のレビューは review-proposal を使う。"
allowed-tools: Read Glob Grep Agent
argument-hint: "[レビュー対象のペルソナ分析文書の絶対パス]"
metadata:
  provenance: domain-prompt
  version: "1.1.0"
---

# /review-persona-analysis — ペルソナ分析レビュー（エージェント分離実行）

> **このSkillは別エージェントを起動してレビューを行う。現在のセッションでは直接レビューしない。**
> 作成コンテキスト（分析過程・会話履歴）をレビューエージェントに渡さないことで客観性を確保する。

## 前提と環境依存

- この repo 固有: `.claude/agents/readonly-reviewer.md`、`.claude/skills/_shared/review-rubrics.yaml`、`workflows/software-development/design/review-persona.md`（元文書。採点の正本はこの skill の `references/rubric.md`）。無い環境では、エージェントは `general-purpose` で代替し、判定帯は下記「エラー時の対処」の代替に従う。SKILL.md と `references/` だけで最低限動く。
- 必要なツール: Read / Glob / Grep（収集）、Agent（レビュー起動）。対象文書の編集はしない。
- 他リポジトリへコピーする場合は `references/` も一緒に移す。

## 実行手順

### ステップ0: skill ディレクトリの絶対パスを解決する

この SKILL.md があるディレクトリの絶対パスを確かめ、以降 `<skill-dir>` とする（レビューエージェントは作業ディレクトリが異なりうるため、`references/` は絶対パスで渡す）。

### ステップ1: 情報収集（この作成セッションで行う）

以下の事実情報のみを収集する。分析の意図・作成過程の説明は**含めない**。

```
収集対象:
1. レビュー対象のペルソナ分析文書の内容（customer-persona-design Skill の Phase 5「デザイン決定サマリー」と、Phase 1〜4 の分析。あれば workflows/software-development/design/persona.md を参照）
2. このプロダクトが解決したい課題（1〜2文。不明なら作成者に確認）
3. ペルソナ分析の根拠データの有無（ユーザーインタビュー・アンケート・アクセス解析等）
4. Phase（1〜5）のどこまで実施したか
```

対象文書が無い・空・ペルソナ分析でない場合は、起動せずにその旨と対象の絶対パス（または全文）の提示をユーザーに求める。確認できない項目は「不明」と書いて続行してよい。

### ステップ2: レビューエージェント起動

**Agent ツール**を使い、以下の設定で別エージェントを起動する:

```
Agent ツールの設定:
- subagent_type: "readonly-reviewer"（`.claude/agents/readonly-reviewer.md`。書き込み系ツールを持たない。定義が無い環境・新設直後で未読込のセッションでは "general-purpose" で起動し、prompt 冒頭に「ファイルを作成・変更・削除しない」と明記する）
- description: "Review persona analysis objectively"
- prompt: 以下のテンプレートに収集した情報を埋め込む
```

**プロンプトテンプレート（レビューエージェントに渡す内容）:**

````
あなたは作成者とは別の客観的なUXリサーチ責任者です。
以下のペルソナ分析・デザイン方針を、5軸100点満点で評価してください。

## 行動原則
`.claude/skills/_shared/review-rubrics.yaml` の `common_principles`（evidence_based / citation_required / non_destructive）を Read して適用すること。加えて本 skill 固有の原則として:
- Devil's Advocate: 「もっともらしい」ではなく「本当に実在感があるか」を疑う
- 正しさと明記された要件に関わる指摘だけを「重大」とし、好みの指摘は「任意の提案」に分ける
- ファイルを作成・変更・削除しない

## 基本情報（ステップ1で判明した範囲。不明は「不明」と書く）
[解決したい課題 / 誰のためのプロダクトか / 実施 Phase / 根拠データの有無を埋め込む]

## レビュー対象
[ここにペルソナ分析文書の内容を埋め込む]

## 評価軸と採点目安
`<skill-dir>/references/rubric.md` を Read して従うこと（5軸・各20点）。

## 判定
`.claude/skills/_shared/review-rubrics.yaml` の `verdict_scales.rank5_100` を Read して S〜D を判定する（点数帯の SoT は同ファイル）。

## 出力
`<skill-dir>/references/output-format.md` を Read し、その形式のとおりに出力する。不要な情報は含めない。
````

### ステップ3: 結果の報告

レビューエージェントから返却された結果を、そのままユーザーに表示する。
要約や解釈を加えない（レビューの客観性を維持するため）。

## エラー時の対処

| 状況 | 対処 |
|------|------|
| 対象文書のパスが無い・読めない・空 | 実行せず、対象の絶対パス（または全文）の提示をユーザーに求める |
| `.claude/skills/_shared/review-rubrics.yaml` が読めない | レビューエージェントには、読めなかった旨を伝え、次の代替で採点させる。判定帯: S 90〜100 / A 80〜89 / B 70〜79 / C 60〜69 / D 59 以下。共通原則: 証拠主義（文書から確認できる事実のみで採点）・引用義務（根拠は文書の該当箇所を引用）・非破壊（ファイルを編集しない）。報告時に「rubrics 未参照」と明記する |
| `readonly-reviewer` が無い | `general-purpose` で起動し、prompt 冒頭に「ファイルを作成・変更・削除しない」と明記する |
| Agent の起動に失敗した、または返却が出力フォーマットに沿わない | 同じ入力で 1 回だけ再起動し、フォーマット遵守を明記する。それでも失敗なら、失敗した旨を報告して終える（現セッションで代替レビューはしない）。形式が崩れただけの場合は返却内容をそのまま表示し、崩れている旨を添える |
| 根拠データが無い | 「不明」として続行する。採点上の扱いは `references/rubric.md` 末尾に従う |

## 参照ファイル（1階層）

| ファイル | 内容 |
|----------|------|
| [references/rubric.md](references/rubric.md) | 5軸のチェック項目・採点目安（採点の正本） |
| [references/output-format.md](references/output-format.md) | レビュー結果の出力テンプレート |

## 使用例

- 「`docs/persona-analysis.md` のペルソナ分析をレビューして」 → ステップ0でパスを解決 → ステップ1で内容・課題・根拠データの有無を収集 → readonly-reviewer を起動 → 5軸の採点表と S〜D 判定をそのまま表示
- 根拠データが無い分析（インタビュー等なし） → 基本情報の「根拠データ」を「なし」とし、軸 1・2・5 で根拠不足を減点理由として扱わせる。「仮ペルソナ」と明示していれば、仮説の明示は減点しない
- 「ペルソナを作り直して」 → このスキルの対象外。`customer-persona-design` を案内する

## 評価シナリオ（skill 無しとの比較の観点つき）

| # | 入力 | 期待する挙動 | skill 無しとの比較の観点 |
|---|------|--------------|--------------------------|
| 1 | 3人のペルソナと Phase 5 サマリーが揃った文書 | 5軸の表・判定・引用つき根拠が出力フォーマットどおり返る | skill 無しでは軸・配点が毎回変わり、点数が比較できない |
| 2 | 根拠データが無く「仮ペルソナ」1人だけの文書 | 軸 1・2・5 の減点理由に根拠不足と検証計画の有無が出る | skill 無しでは仮説の扱いが一貫せず、一律に高評価か低評価になる |
| 3 | 空のファイル、または提案書など別種の文書 | 起動せず、対象が不適切と報告する | skill 無しでは存在しない内容に点数を付けてしまう |

## 注意事項

- **絶対に作成セッション内で直接レビューしない**。必ず Agent ツールで別エージェントを起動すること
- レビューエージェントに渡す情報は分析文書の事実内容のみ。作成過程の会話は渡さない
- S/A判定であればデザイン決定サマリーをもとに実装フェーズ（`ibm-carbon-design-system` / `ui-design-guidelines` Skill）へ進むことを推奨する
- B以下の場合は改善提案を反映してから `customer-persona-design` Skillで再作成し、再レビューする

## 出典・関連 Skill

原文: `workflows/software-development/design/review-persona.md`（採点の正本はこの skill の `references/rubric.md`）。レビュー対象の作成元: `customer-persona-design`。エージェント分離レビューの構造は `/review-changes` コマンドに準拠。

## 更新履歴

- 1.1.0: 採点基準を `references/rubric.md`、出力雛形を `references/output-format.md` に分離。ペルソナ文書の参照先を実在パスに修正。対象文書が無い時・Agent 失敗時・rubrics 不在時の処理、使用例、評価シナリオを追加。description に使わない場面を追加。
