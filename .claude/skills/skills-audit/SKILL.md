---
name: skills-audit
description: "Audits custom skills against Anthropic best practices via subagents and tiers each GOOD/MIGRATE/IMPROVE/SPLIT; a full audit also checks the whole roster (duplicate names, listing cost, internal IDs, stale copies). Use /skills-audit [target=PATH] [name] for a batch audit (一括点検、品質監査、一覧全体の点検). Use review-skill to score a single skill."
disable-model-invocation: true
allowed-tools: Glob Grep Read Agent Bash(python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --resolve --kind skills) Bash(python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-best-practices.json --freshness *) Bash(python .claude/skills/skills-audit/scripts/skill_roster_check.py *)
argument-hint: "[target=PATH] [skill-name or blank for all]"
metadata:
  provenance: official-derived
  version: 1.4.3
  history: "1.4.3 全体の監査は、ステップ 1 の全部を済ませてからステップ 0 を行う順にした。対象が 0 件の時に、一覧全体のレビュアーが先に起動しないようにするため（課題 anthropic-03）。1.4.2 公式ソースの鮮度を確かめられない時（命令の失敗と、HOLD・REFETCH が解けない時）は、監査を始めずに終えると決めた。全体の監査では、鮮度をステップ 0 より先に見る（CR-112）。1.4.1 Python が無い時は、ステップ 0 だけでなく監査全体を始めない形にした（CR-112）。1.4.0 基準 2 の allowed-tools と基準 4 の定型文・更新履歴に、未達の条件（2-a〜2-d・4-a〜4-d）を足した（CR-113）。1.3.2 公式ソースの鮮度を共通の命令（anthropic_catalog.py --freshness）で見る形にした（課題 anthropic-05）。1.3.1 使われた回数を /skill-doctor の結果で確かめる手順を追加。1.3.0 一覧全体の検査（ステップ 0・scripts/skill_roster_check.py）と target=PATH を追加、判定列の記入を一意にした。1.2.0 基準とテンプレートを references/ に分離、出力例・JSON 形式・基準古化時の手順を追加"
---

# Skill Quality Audit

> **本スキルは各 skill ファイルの監査を Agent ツールで別エージェントに独立実行させる。現在のセッションでは各ファイルを直接読み込んで採点しない（self-review 禁止）。**
> 呼び出し元セッションの会話履歴・実装意図・設計判断は監査エージェントに渡さない。監査は対象ファイルの内容のみを根拠とする proof-by-presence（実際に Read した記述への具体的言及）で行う。

対象: $ARGUMENTS (省略時は全スキルを監査)。先頭が `target=PATH` なら、その PATH のリポジトリを監査の対象にし、残りを skill 名として扱う。無ければ現在のリポジトリ

## 前提

- 見る範囲は skill ごとの公式準拠と一覧全体。古いモデル向けの書き方と file どうしの食い違いは、`.claude/skills/_shared/compliance-roadmap.md` の「指示の文面の点検（prompt-audit）」で見る（CR-196 の比較で、食い違いは prompt-audit の方がよく見つけた）
- 基準は `.claude/skills/_shared/anthropic-principles/` と `.claude/skills/_shared/scripts/anthropic_catalog.py`。旧形式だけが配布された環境では `anthropic-best-practices.json` を使う（その時も、手順 5 の鮮度の命令に `anthropic_catalog.py` が要る。無ければ写してから始める）
- `.claude/agents/readonly-reviewer.md`（書き込みツールを持たない監査用 agent）があると望ましい（無くても下記 fallback で動く）
- Agent ツールが使える環境であること
- 他リポジトリの対象を監査する場合も、基準と解決スクリプトは本スキルの移植元にあるものを使う（例: 移植元を対象の `.setup-automate/` に clone し、その中で `/skills-audit target=..`）
- Python 3.8 以上が要る（標準ライブラリだけ。確かめたのは Windows の 3.11）。ステップ 0 の script と、ステップ 1 の手順 5（鮮度）・6（原則の解決）で使う。Python が無ければ、監査エージェントを起動せず「監査未実施（Python が無い）」と報告して終える

## 参照ファイル

- [references/criteria.md](references/criteria.md): 基準チェックリスト（1〜5。5 は一覧全体）と判定区分の閾値・優先順位。本スキル内の唯一の正本
- [references/audit-prompt.md](references/audit-prompt.md): 監査エージェントへ渡すプロンプトのテンプレートと出力形式（1 件ずつの監査と、ステップ 0 の一覧全体のレビュー）
- [scripts/skill_roster_check.py](scripts/skill_roster_check.py): 一覧全体の機械検査（ステップ 0）。検査の重さと params の正本は `.claude/skills/_shared/tool-and-description-rules.json` の `roster_checks`、劣化の原因は同じファイルの `failure_modes`。`scripts/tests/` はその試験で、監査の手順では実行しない

## 使用例

- `/skills-audit` → 全 skill と command を検出し、1 件ずつ別エージェントで監査して判定表を返す
- `/skills-audit review-skill` → 名前が一致する 1 件だけを監査し、判定表を返す（記入例は「出力形式」参照）
- 対象が 0 件（該当名なし・skill 未作成）→ 監査エージェントを起動せず「対象 0 件」と報告して終了する。指定名の綴りを確認するよう促す

## 監査手順（エージェント分離実行）

**現在のセッション（この監査スキルを起動した側）が行うのは、対象ファイルの検出・Agent ツールへの dispatch・結果の統合のみ。個々の skill/command ファイルの内容を読み込んで自ら採点することはしない。**

### ステップ0: 一覧全体の検査（skill 名を指定しない全体の監査の時だけ）

1件ずつの監査では、同名の重複・一覧の費用・写しの食い違いが見えない（規則 JSON の `failure_modes` FM-1）。全体の監査では、先にステップ 1 の全部（対象の検出、0 件の時の終了、鮮度、原則の解決）を済ませる。そこで終了・中断したら、このステップも行わない。止まらなければ次を行い、ステップ 2 に進む。

1. home（`~/.claude`）を含めるかを、対話できる時は利用者に 1 問で聞く。home の `skills/synced/<束>/` は同期された写しとして読む（運用環境で観察した配置で、公式の記述ではない）。対話できない時は含めず、報告の冒頭に「home は未検査」と書く。
2. 移植元ルートで script を実行する。出力は OS の一時ディレクトリに置き、対象や公開リポジトリには保存しない（description の本文と、`--absolute-paths` を付けた時は利用者名を含むパスが入る）:
   `python .claude/skills/skills-audit/scripts/skill_roster_check.py --target <対象のルート> [--home ~/.claude] --out <一時ディレクトリ>/roster.json`
   終了コード: 0 = error なし、1 = error あり（どちらも続ける）、2 = 入力の誤り（標準エラーの 1 行を報告して、ステップ 0 だけを未実施にする）、3 = 想定外の例外（同じ）。
3. 一覧の予算の材料を集める: (a) 出力の `totals` の `listed_chars_all_min`・`listed_chars_all_max`。(b) 対象と現在の作業ディレクトリが同じリポジトリの時だけ、この session の skill 一覧に description の無い（名前だけの）項目があるか（公式が書く予算超過の症状）。対象が別のリポジトリの時は (b) を使わず、対象で起動した session の `/doctor` か `/skill-doctor` で予算の超過を見るよう利用者に案内する（`/context` は一覧の大きさを示すだけで、超過は分からない）。利用者が予算の文字数を示した時だけ `--budget-chars N` を付けて再実行する。(c) 使われた回数は、対象で `/skill-doctor` を動かした結果を利用者に貼ってもらう。無ければ「使用頻度は未確認」と報告の「予算の材料」の後に書き、使われていないことを理由に手動専用化や削除を勧めない。
4. 出力の JSON と規則 JSON の `failure_modes[].review` を、別エージェント 1 本（`readonly-reviewer`）の一覧全体のレビューに渡す（依頼文と返す形は references/audit-prompt.md の「一覧全体のレビュー」）。レビュアーは全件の description から用途の重なりと境界（使わない場面）の有無を判断し、統合・境界の追記・手動専用化・name-only のどれを勧めるかを TD の ID つきで返す。起動に失敗したら 1 回だけ再起動し、なお失敗したら「一覧全体のレビュー未実施（起動失敗）」と報告する。このセッションで代わりに判断しない。

### ステップ1: 対象ファイルの検出（このセッションで行う）

全体の監査では、この節を終えたらステップ 0 を行ってから、ステップ 2 に進む。

1. 対象リポジトリの `.claude/skills/*/SKILL.md` と `.claude/commands/*.md` を Glob で検出し、絶対パスの一覧を作る。手順 4〜6 の基準ファイルはスキルの移植元ルートで確認する。
2. `$ARGUMENTS` が指定されている場合はその skill 名に一致するファイルのみに絞る
3. 各ファイルの中身は読み込まない（読み込みは監査エージェント側の役割）
4. 一覧が 0 件なら終了する（使用例参照）。項目別カタログと旧形式の両方が無ければ監査を中断する
5. `python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-best-practices.json --freshness` を動かし、出力の `next_text` に従う。次のどちらかなら、Python が無い時と同じく、エージェントを起動せず「監査未実施（公式ソースの鮮度を確かめられない: <理由>）」と報告して終える。暫定の判定は出さない: (a) 命令が 0 以外で終わった（理由は標準エラーの 1 行）、(b) 出力の `next` が `HOLD`、または `REFETCH` で、`next_text` のとおりに直しても `USE` か `UNVERIFIED` にならない（理由は `next` と出典の ID）。取得できない出典があれば、この出力を報告に添える。WebFetch は allowed-tools に入れていないので、使う時は許可を求められる
6. 移植元ルートで `python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --resolve --kind skills` を実行して、該当する原則ファイルの絶対パスを取得する。カタログがあるのに解決に失敗した場合は中断する。旧形式だけが配布された環境では、その絶対パスを渡して互換経路を使った旨を報告する。

### ステップ2: 監査エージェントの起動

検出した対象ファイル1件（または関連の深いファイル群、例: SKILL.md と同一ディレクトリの reference.md）ごとに、**Agent ツール**で独立した subagent を起動して監査させる。複数ファイルを監査する場合は、複数の Agent 呼び出しを同一メッセージ内で並列起動してよい。

```
Agent ツールの設定:
- subagent_type: "readonly-reviewer"（書き込み系ツールを持たない。定義が無い環境・新設直後で未読込のセッションでは "general-purpose" で起動し、prompt 冒頭に「ファイルを作成・変更・削除しない」と明記する）
- description: "Audit skill file (対象ファイル名)"
- prompt: references/audit-prompt.md のテンプレートに、対象・references/criteria.md・ステップ1で解決した原則ファイルの絶対パスを埋め込んだもの
```

**エラー時の手順:**

- Agent の起動に失敗した: 同じ対象を 1 回だけ再起動する。再失敗したらその対象は「監査未実施（起動失敗）」と表に記載し、他の対象の監査は続ける。このセッションで代わりに採点しない
- 判定が返らない（出力が空・4 段階のどれでもない）: 同じ prompt で 1 回だけ再依頼し、なお不明なら「判定不能」と記載する
- readonly-reviewer が無い: 上記の general-purpose fallback を使う

### ステップ3: 結果の統合（このセッションで行う）

各監査エージェントから返却された判定を、そのまま統合して下記の表にまとめる。**このセッションが判定をやり直す・上書きすることはしない**（自己レビュー禁止）。判定に迷いや矛盾がある場合も、独自に再採点せず、判定不能である旨をそのまま記載する。

## 出力形式

列の記入規則:

- 形式: `SKILL.md` または `command`
- description: 基準 2 の description 項目の結果。`OK`、または `未達（字数・理由）`
- frontmatter: 基準 2 のその他項目の結果。`OK`、または未達の項目名
- 行数: 整数
- 判定: GOOD / MIGRATE / IMPROVE / SPLIT のいずれか 1 つ。監査できなかった行だけは、判定の列に `監査未実施（起動失敗）` か `判定不能` と書き、description・frontmatter・行数・改善点の列は `-` にする
- 改善点: 監査エージェントの suggestions を優先度順に、1 件 1 文。GOOD なら `なし`
- 公式根拠: 表の列にはせず、表の下に監査 JSON の `principle_evidence` を対象別に添える（下の例）

記入例（架空のスキル名）:

| スキル名 | 形式 | description | frontmatter | 行数 | 判定 | 改善点 |
|---------|------|------------|-------------|------|------|-------|
| example-report | SKILL.md | 未達（用途不明） | OK | 120 | IMPROVE | description の先頭に対象作業を示す |
| example-old | command | OK | OK | 60 | MIGRATE | .claude/skills/example-old/SKILL.md へ移行する |

ステップ 0 を実行した時は、表の前に「一覧全体」の節を置く: summary の件数、一覧の費用（min・max と予算の材料）、error と warn の指摘（ID・条件・項目名）、一覧全体のレビューの勧め（TD の ID つき）。

公式根拠の例（example-report の用途不明） `skills.description-key-use-case-first`、`.claude/skills/example-report/SKILL.md:3`。[説明の公式仕様](https://code.claude.com/docs/en/skills#frontmatter-reference)
