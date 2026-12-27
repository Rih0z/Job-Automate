---
name: review-oss-contribution
description: "OSS 貢献候補（候補ごとに 1 つの .md ファイル）を、独自性・先行技術・実現可能性・戦略の 4 基準で審査し、候補ごとに GO / HOLD / REJECT を返す。手動専用で、/review-oss-contribution で起動する。別エージェントを起動して審査する（自己審査しない）。使わない場面: 提案書（review-proposal）、ブログ記事（review-blog）、スライド（review-slides）、コード差分（review-changes）、実装の総合評価（review-implementation）。"
disable-model-invocation: true
allowed-tools: Read Grep Glob Agent
argument-hint: "[candidates-dir] (省略時は ./oss-contributions/open/)"
metadata:
  provenance: author-preference
  version: "1.6.0"
---

# OSS貢献候補の審査（エージェント分離実行）

> **このスキルは別エージェントを起動して審査を行う。現在のセッションでは直接判定しない。**
> 作成時の思考過程・設計判断・会話履歴を審査エージェントに渡さないことで客観性を確保する
> （`review-proposal` / `review-blog` と同型のパターン）。

指定ディレクトリ（省略時は `./oss-contributions/open/`）に配置されたOSS貢献候補を審査し、以下の基準で判定する。

## 前提と環境依存

- 候補ディレクトリ（既定 `./oss-contributions/open/`）は Job-Automate repo には最初から無く、利用者が用意する。引数で別のディレクトリも指定できる。
- `criteria/oss-contribution.json`（この skill に同梱）は必須。
- `.claude/skills/_shared/review-rubrics.yaml` と `.claude/agents/readonly-reviewer.md` は Job-Automate repo 固有で、あればそれを使う。無い環境では `references/rubric.md`（4基準・判定規則・共通原則・重大度・審査エージェントの条件）で判定語彙と判定規則を代替でき、SKILL.md と references/ と `criteria/` だけで動く。
- 以下の「skill ディレクトリ」は、この SKILL.md があるディレクトリ（`${CLAUDE_SKILL_DIR}`）の絶対パス。呼び出し時に解決し、`criteria/...` や `references/...` はそこからの相対で完全パスにする。
- 出力形式と、出力に含めない情報は `references/output-format.md` にある。
- 必要なツール: Read / Grep / Glob（収集）、Agent（審査起動）。候補ファイルの編集はしない。

## 実行手順

### ステップ1: 情報収集（この実装セッションで行う）

以下の事実情報のみを収集する。候補の採否に関する自分の意見・推測は**含めない**。

```
収集対象:
1. `$ARGUMENTS`（省略時は `./oss-contributions/open/`）配下の全 `.md` ファイル（`_` で始まるものを除く）の完全パス一覧
2. 各候補ファイルの存在確認（全文は審査エージェントが自分で Read するので集めない）
3. repo ルートの `.claude/skills/_shared/review-rubrics.yaml` の完全パス（あれば。審査エージェントが自ら Read する）
4. skill ディレクトリの `references/rubric.md` の完全パス（yaml が無い環境の判定規則・共通原則・重大度。常に渡す）
5. skill ディレクトリの `criteria/oss-contribution.json` の完全パス（4基準の checks・判定ルールの SoT）
6. skill ディレクトリの `references/output-format.md` の完全パス（出力形式と出力に含めない情報）
7. 参照禁止ディレクトリの完全パス（再配布が認められないソースや流出ソースを置いた場所。汚染検知で照合する相手）
```

参照禁止ディレクトリは、まず repo の CLAUDE.md・README などの記載を探し、見つからなければユーザーに有無と場所を聞く。無いと分かった時だけ「なし」とし、返事を得られない時は「未確認」とする。ディレクトリの中身は、この実装セッションでは読まない。

収集で次のいずれかになったら、エージェントを起動せず状況を報告して止まる:
- 指定ディレクトリが存在しない → パスの誤りを伝え、正しいパスをユーザーに聞く
- 対象の `.md` が 0 件 → 「候補が無い」と報告する（空の審査結果を作らない）
- `oss-contribution.json` が読めない → skill の配置が壊れているので、不足ファイルを報告する（`review-rubrics.yaml` が無い場合は止まらず前提の代替で進める）

### ステップ2: 審査エージェント起動

**Agent ツール**を使い、候補ファイルごとに以下の設定で別エージェントを起動する:

```
Agent ツールの設定:
- subagent_type: "readonly-reviewer"（`.claude/agents/readonly-reviewer.md`。書き込み系ツールを持たない。定義が無い環境・新設直後で未読込のセッションでは "general-purpose" で起動し、prompt 冒頭に「ファイルを作成・変更・削除しない」と明記する）
- description: "Audit OSS contribution candidate objectively"
- prompt: 以下のテンプレートの山括弧の欄（候補・yaml・rubric・criteria・参照禁止ディレクトリ・output-format の完全パス）をステップ1で集めた値で埋めてから渡す
```

**プロンプトテンプレート（審査エージェントに渡す内容）:**

```
あなたは作成者とは別の客観的な OSS コントリビューション審査担当です。
以下の候補ファイルを読み、独自性・先行技術・実現可能性・戦略の4基準で審査してください。

## 行動原則
次のファイルを Read して適用すること。
- yaml: <review-rubrics.yaml の完全パス。無い環境では「なし」>（あれば `common_principles` と `severity` と `verdict_scales.go3`）
- rubric: <references/rubric.md の完全パス>（yaml が「なし」の時は、こちらの共通原則・重大度・判定規則を適用する）

## 審査対象ファイル
<候補ファイルの完全パス>（内容は自分で Read すること）

## 審査基準・判定基準
<criteria/oss-contribution.json の完全パス>（4基準の checks・reject_rule・contamination_rule・missing_info_rule・severity_note を自分で Read する）。判定語彙（GO/HOLD/REJECT）の詳細は、yaml があれば `verdict_scales.go3`、無ければ rubric の判定規則に従う。

## 参照禁止ディレクトリ（汚染検知で照合する相手）
<完全パス。複数なら全部。無いと分かっていれば「なし」、分からなければ「未確認」>
パスがある時は、criteria の `contamination_grep` のとおり Grep で照合し、`contamination_rule` に従う。候補ファイルに「写し」と確かめた記載があれば、照合の結果や、この欄が「なし」「未確認」であることによらず独自性を ❌ にする。「なし」なら結果の汚染検知の欄に N/A、「未確認」なら「未実施（場所が未確認）」と書く。未実施の時は、判定の理由の行にも、汚染検知をしていないことを書く（判定の規則は変えない）。

## 重要な制約
- 対象ファイルを絶対に編集しない（審査のみ、修正案は「提案」として記載）
- 結果は <references/output-format.md の完全パス> の「出力形式」に従い、同ファイルの「出力に含めない情報」は書かない。逐語引用で理由を示す（候補ファイルの該当箇所をファイル名と行番号つきで引く。行番号が分からない場合は節見出し名で代える）
```

### ステップ3: 結果の報告

審査エージェントから返却された結果を、そのままユーザーに表示する。要約や解釈を加えない
（審査の客観性を維持するため）。

汚染検知が「一致あり」で人の確認が要る候補は、表示の後に、示された箇所を見比べて候補の作成者でない人が写しか偶然の一致かを確かめるよう、利用者に頼む。結果は候補ファイルに「汚染検知の確認: <名前> は写し（または偶然の一致）。見比べた場所: <候補の側> と <参照禁止ディレクトリの側>。確かめた人（作成者とは別）・日付・理由」と書いてもらい、この審査をもう一度起動する。この実装セッションでは判断しない。

エージェントが失敗・空応答を返した、または出力形式に沿っていない（判定が無い）場合は、結果を補完・推測せず、その候補だけ同じプロンプトで 1 回再起動する。再度失敗したら、候補名と失敗した事実を報告する。

## 審査基準

観点定義 (SoT) = skill ディレクトリの `criteria/oss-contribution.json`（4基準: 独自性/先行技術/実現可能性/戦略の checks・汚染検知grep手順・severity付与ルールを保持、本文へ prose 重複記載しない）。判定語彙(GO/HOLD/REJECT)の詳細ルールは、`.claude/skills/_shared/review-rubrics.yaml` の `verdict_scales.go3`（repo にあれば）、無い環境では `references/rubric.md` が SoT。

要点（詳細は上記2ファイルが SoT）:
- 独自性が ❌ → 無条件で REJECT
- 独自性が ✅ かつ残り3基準が全て ✅ → GO
- 独自性が ✅ か △ で、残り3基準のいずれかに❌ → REJECT（判定規則と ❌ / △ / ✅ の定義は `references/rubric.md` の「総合判定の規則」と「4基準」の節を参照）
- ❌ が無く、4基準（独自性を含む）のどれかに △ → HOLD
- 汚染検知の一致だけ → 独自性は △。人が写しと確かめた記載があれば ❌
- 記載の不足だけ → その基準は △ とし、足す物を書く

## 出力形式

詳細は `references/output-format.md`。各候補について、4基準（独自性・先行技術・実現可能性・戦略）の ✅/△/❌ と理由（△ と ❌ には重大度）、汚染検知の結果、判定（GO / HOLD / REJECT）、1〜2行の理由を出す。

出力に含めない情報（同ファイルに全項目）: 候補ファイル全文の転載、候補に書かれていない事実の推測、4基準と無関係な所感、書き換えた版の候補、判定語彙以外の総合判定、候補同士の順位づけ。

## 使用例

- `/review-oss-contribution`（引数なし）→ `./oss-contributions/open/` の `.md` を列挙 → 候補ごとに readonly-reviewer を起動 → 各候補の 4 基準と判定をそのまま表示。
- `/review-oss-contribution drafts/oss` → そのディレクトリを対象にする。`_template.md` のように `_` で始まるファイルは対象外。
- 独自性が❌（再配布が認められないソースを読んで得た設計だった）候補 → 他の 3 基準が ✅ でも REJECT。
- 指定ディレクトリに `.md` が 1 件も無い → エージェントを起動せず「候補が無い」と報告して止まる（失敗系。空の審査結果は作らない）。
- 先行技術に △（似た提案はあるが方向性が違う）があり、他は ✅ の候補 → HOLD。懸念点を解消してから再提出する。

## 評価シナリオ（skill 有り・無しの比較）

1. 独自性が❌の候補を含む 3 件を渡す。skill 無しだと 4 基準の判定が揃わず総合判定もぶれる。skill 有りなら、候補ごとに別エージェントが 4 基準と GO / HOLD / REJECT を逐語引用つきで返し、独自性❌の候補は REJECT になる。
2. 空ディレクトリを渡す。skill 無しだと空の審査結果や推測の所見が出うる。skill 有りなら「候補が無い」と報告して止まる。
3. `review-rubrics.yaml` が無い別 repo に skill だけ置いて実行する。skill 無しでは判定語彙が定まらない。skill 有りなら `references/rubric.md` の規則で止まらずに判定する。

## 更新履歴

- 1.6.0: 判定が割れていた 2 つを決めた（CR-233）。汚染検知の一致は、箇所を示して人の確認に回し、確かめるまで独自性を △ とする。記載の不足だけの基準は △ とし、足す物を書く。総合判定の規則は変えていない。
- 1.5.0: 汚染検知で照合する参照禁止ディレクトリを、収集の対象と依頼文の欄に足し、場所が分からない時は「未実施」と結果に書かせるようにした。出力の形に重大度と汚染検知の欄を足した。❌ / △ / ✅ の定義の案内先を正した（CR-223）。4 基準と総合判定の規則は変えていない。
- 1.4.2: 使用例の独自性❌の理由が、先行技術の基準の話（既存の同等機能）になっていたのを、独自性の基準の例に直した（CR-156）。基準と判定は変えていない。
- 1.4.1: `criteria/oss-contribution.json` の観点ごとに、根拠の項目の番号（`practices`）か、出典の無い運用判断だという理由（`operational_reason`）を付けた（CR-149）。観点の文と判定は変えていない。
- 1.4: 独自性が △ の時の総合判定が決まっていなかった所を決めた。❌ が無ければ HOLD、残りに ❌ があれば REJECT（CR-197）。ほかの組み合わせの判定は変えていない。
- 1.3: 手動専用に合わせて description と使用例を `/review-oss-contribution` 起動前提に改め、テンプレートに完全パスの埋め込み欄を作り、パスを skill ディレクトリ基準にし、yaml が無い環境の判定語彙を `references/rubric.md` に揃え、評価シナリオを追加。
- 1.2: 4基準・判定規則・共通原則・重大度を `references/rubric.md`、出力形式と出力に含めない情報を `references/output-format.md` に分離。repo 固有ファイルが無い環境の代替を明記。`criteria/oss-contribution.json` の日付注記を削除。
- 1.1: 自己審査をやめ、別エージェントを起動して審査する方式に変更。前提・環境依存の節と、`review-rubrics.yaml` が無い場合の代替を追加。
