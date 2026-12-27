---
name: review-chatbot-operation-design
description: "顧客対応チャットボットの運用設計書（chatbot-operation-design の出力、または同等の文書）を、対応範囲・回答の根拠・有人への引き継ぎ（フラストレーション検知を含む）・引き継ぎ手順・ガードレール・ツール操作・透明性・成功基準と評価・運用監視・障害時の縮退の 10 観点・100 点満点で採点する。観点は構造化 JSON（criteria/chatbot-operation.json）で、Anthropic 公式資料に出典のあるものと、公式根拠の無い運用慣行を区別して持つ。設計書を確定する前にレビューしたい時に使う。別エージェントを起動してレビューする（自己レビューしない）。使わない場面: 運用設計書を新規に作る・直す（chatbot-operation-design を使う）、提案書・ブログ・スライド・実装コードのレビュー（それぞれ review-proposal / review-blog / review-slides / review-implementation）。"
when_to_use: "「チャットボットの運用設計をレビューして」「サポートボットのエスカレーション設計を確認して」「問い合わせ対応 AI の運用ルールを採点して」等、顧客対応チャットボットの運用設計書を確定する前"
argument-hint: "[運用設計書のパス]"
metadata:
  provenance: domain-prompt
  version: "1.6"
---

# /review-chatbot-operation-design — 顧客対応チャットボット運用設計レビュー（エージェント分離実行）

> **このスキルは別エージェントを起動してレビューを行う。現在のセッションでは直接レビューしない。**
> 設計書を作った時の思考過程・会話履歴はレビューエージェントに渡さない。

起動: レビューを起動するだけでファイルを変更する副作用が無いため、`/review-chatbot-operation-design` のほか、運用設計書のレビュー依頼の自然文でも自動起動してよい（手動専用にしない）。

対象: `chatbot-operation-design` skill の出力、または同等の顧客対応チャットボット運用設計書
観点の SoT: [criteria/chatbot-operation.json](criteria/chatbot-operation.json)（登録簿の共通の形。観点ごとに由来 `official` / `official-derived` / `practice` と、出典・原文の引用を持つ。欄の読み方は同じ JSON の `ext.how_to_read`。`practice` の出典は公開の指針で、公式の根拠ではない。本文へ観点を重複して書かない）

## 実行手順

### ステップ1: 情報収集（このセッションで行う）

事実だけを集める。設計の良し悪しについての自分の意見は含めない。

1. `$ARGUMENTS` の運用設計書の完全パス（省略時はユーザーに聞く）
2. 本 skill の `criteria/chatbot-operation.json` の完全パス
3. 両ファイルが存在し読めることを確認する。設計書が無い・空の場合は、レビューを起動せずユーザーに正しいパスを聞く。criteria JSON が読めない場合は、skill の配置が壊れているので起動せずその旨を報告する

前提: 本 skill は `.claude/agents/readonly-reviewer.md`（任意。無ければ general-purpose で代替）と、同じ skill 内の `criteria/chatbot-operation.json` だけに依存する。

### ステップ2: レビューエージェント起動

```
Agent ツールの設定:
- subagent_type: "readonly-reviewer"（`.claude/agents/readonly-reviewer.md`。書き込み系ツールを持たない。定義が無い環境・新設直後で未読込のセッションでは "general-purpose" で起動し、prompt 冒頭に「ファイルを作成・変更・削除しない」と明記する）
- description: "Review chatbot operation design objectively"
- prompt: 以下のテンプレートに 2 つの完全パスを埋め込む
```

**プロンプトテンプレート:**

```
あなたは作成者とは別の客観的なレビュー担当です。顧客対応チャットボットの運用設計書を、観点定義 JSON に従って採点してください。

## 対象
[運用設計書の完全パス。内容は自分で Read すること]

## 観点定義
[criteria/chatbot-operation.json の完全パス。自分で Read すること]
欄の読み方: `practices` の 1 件が check 1 つで、判定するのは `statement` の文だけ（`title` と `check` は求めを足さない。`normativity` は採点に使わない）。criterion は `ext.criteria` にあり、weight / must_pass を持つ。check は `ext.criterion` の id の criterion に属する。check の id は `ext.legacy_id`、provenance は `ext.provenance`、pass_rule は最上位の `ext.pass_rule`。

## 採点のしかた
- 各 criterion を checks ごとに「満たす / 一部 / 満たさない / 該当なし」で判定し、根拠として設計書の該当箇所を逐語で引用する（無ければ「記述なし」）
- criterion の得点 = weight ×（満たす 1・一部 0.5・満たさない 0 の平均。該当なしは母数から除く）
- 該当なしにできるのは次の 2 つだけ。どちらも理由を書く: (1) その check の前提が設計の範囲に無い（例: ツール連携をしないボットの tools.*）、(2) provenance が practice の check を、設計書が理由を書いたうえで採らないと決めている（理由の妥当性は任意の提案として扱う）。official / official-derived の check を採らないのは「満たさない」
- criterion 内の check がすべて該当なしなら、その criterion は採点から外し、合計は残りの weight の合計を 100 に換算する（must_pass の criterion が外れた場合は、その criterion を合格として扱わず、判定欄に「未判定（該当なし）」と理由を書く。他の must_pass と合計が基準を満たしても PASS と断定せず、pass_rule の must_pass_all を満たしたとは言わない。全 criterion が該当なしなら採点不能として判定を出さない）
- 判定は自分で行い、得点・合計・100 への換算は Bash で計算して、式と結果を載せる（Bash が使えなければ、check ごとの判定と式を書く）
- must_pass の criterion に「満たさない」が 1 つでもあれば、その criterion は不合格
- 判定: must_pass の criterion がすべて合格、かつ合計が pass_rule.min_score 以上なら PASS。must_pass の不合格か、合計の不足が 1 つでもあれば FAIL。どちらも無いが、must_pass に「未判定（該当なし）」の criterion があれば「未判定」
- 指摘には check の id を付ける。provenance が practice の check への指摘は「公式根拠なし（運用慣行）」と明記し、official / official-derived と区別する
- correctness と明示された要件に関わる指摘だけを必須にし、好みの提案は任意として分ける。must_pass の criterion を不合格にした check は、provenance が practice でも必須の指摘に入れる（「公式根拠なし（運用慣行）」の明記は同じ）

## 出力形式
次の形式で返すこと。

## 判定: PASS / FAIL / 未判定（合計 xx / 100、must_pass: 合格 / 不合格の criterion 名 / 未判定（該当なし）の criterion 名と理由）

| criterion | 得点 / weight | must_pass | 主な不足（check id） |
|---|---|---|---|

### 必須の指摘
- [check id] 設計書の該当箇所（逐語）→ 何が不足か → 修正案

### 任意の提案
- [check id]（practice の場合は「公式根拠なし」）…

## 制約
- 対象ファイルを編集しない。修正案は提案として書く
```

### ステップ3: 結果の報告

レビューエージェントの結果をそのまま表示する（要約・解釈を加えない）。

結果がテンプレート内の「出力形式」に沿っていない（判定・得点表が無い）、エージェントが失敗・空応答を返した、といった場合は、結果を補完・推測せず、同じ 2 つのパスでエージェントを 1 回だけ再起動する。再度失敗したら、失敗した事実とエージェントの出力をそのまま報告する。

## Examples

- 「support-bot-design.md をレビューして」→ ステップ1 で完全パスと criteria JSON のパスを集め、ステップ2 で readonly-reviewer を起動
- 設計書のパスが存在しない・空 → エージェントを起動せず、ユーザーに正しいパスを聞く
- 引き継ぎ条件に「フラストレーションの兆候」が無い設計書 → `escalation.frustration` が満たさない → escalation（must_pass）不合格で FAIL

元プロンプト（Claude.ai 等に貼る場合。この repo 固有の参照で、他の repo にコピーした場合は不要）: `workflows/customer-support/review-chatbot-operation-design.md`

## 評価シナリオ

skill 無し（「この設計書をレビューして」とだけ頼む）との比較で、次の 3 件を確かめる。

1. 引き継ぎ条件にフラストレーションの兆候が無い設計書: skill 有りは `escalation.frustration` を check id 付きで指摘し FAIL にする。skill 無しは観点が一定せず、指摘が漏れる・点数が出ない。
2. ツール連携をしないボットの設計書: skill 有りは `tools.*` を理由つきで該当なしにして残りの weight を 100 に換算する。skill 無しは満たさないと誤って減点しがち。
3. must_pass でない criterion の practice の check だけが不足する設計書: skill 有りは「公式根拠なし（運用慣行）」と明記して任意の提案に分ける（must_pass の criterion を不合格にした check なら、practice でも必須の指摘に入る）。skill 無しは公式要件と好みを区別せず必須の指摘にする。

## 更新履歴

- 1.6: 観点の JSON を登録簿の共通の形に移し、レビュアーへの依頼文に欄の読み方を足した。公開の資料 14 件を 2026-12-28 に取り直し、引用 14 件を今の本文の文字に合わせた（12 件は引用符の形だけ、2 件は 150 字以内に縮めた）。観点の文・配点・採点のしかたは変えていない（CR-82）。
- 1.5: Anthropic の公開の資料 5 件を 2026-12-25 に取り直し、言い回しが変わっていた引用 2 件を今の文にした。出典の取得日と期限の欄の名前をほかのカタログと揃えた。観点の文・配点・採点のしかたは変えていない（CR-146）。
- 1.4: `practice` の観点 14 件に、公開の指針の出典と引用を付けた。観点の文・配点・採点のしかたは変えていない（CR-145）。
- 1.3: 判定欄に未判定を足し、must_pass を不合格にした check は practice でも必須の指摘に入れると決めた。
- 1.2: 出力形式をレビュアーへのテンプレート内へ移し、再起動の判定がそれを指すようにした。must_pass が全て該当なしの時の扱い・自動起動の可否・評価シナリオ・更新履歴を追記した。
