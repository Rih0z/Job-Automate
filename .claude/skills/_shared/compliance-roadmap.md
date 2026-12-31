# Job-Automate — Anthropic 公式ベストプラクティス準拠の再監査手順

> Job-Automate 自身（このリポジトリ）の公式ベストプラクティス逸脱・改善バックログを追跡する living document。`.claude/skills/_shared/anthropic-best-practices.json`（公式原則は同ファイルの `principles`）を判定基準にする。`anthropic-best-practices.json` は生成物で、原則を直す正本は `.claude/skills/_shared/anthropic-principles/`（1 原則 1 ファイル）。**原則ごとの採用状況・findings（CR-xx）・監査ログは構造化データ `.claude/skills/_shared/compliance-status.json` が SoT**（2026-09-25 に本ファイルの表から移設。本ファイルには手順だけを置き、表を重複して持たない）。ported プロジェクトはこのファイルの中身を持ち込まず、自分自身の監査を実行して自分の roadmap を作る（`provenance.json` の `shared-compliance-roadmap` 要素は `portable: false`）。課題の取り組む順番は `docs/pages/roadmap.json` の順位表が正本で、このファイルは順番を持たない。

## 再監査手順

2 段階に分ける（毎回フル判定にすると one-subagent-per-file の fan-out コストが常に発生するため）。

- **軽量スイープ（機械検査のみ・頻繁に実行可）**: `.claude/` / `CLAUDE.md` に触れるセッション開始時、または最低月次で実行。
  ```bash
  bash .claude/skills/harness-compliance-audit/scripts/harness_check.sh $(find .claude CLAUDE.md -type f)
  ```
  純粋にパス・内容ベースの決定的チェックなので、全件実行しても軽い。実行日と FAIL/WARN 件数を `compliance-status.json` の `audit_log` に 1 件追加する。
  続けて、公式の原則のカタログの期限を見る（期限が切れる前に気づく置き場はここだけにする）。この確認だけは最低週 1 回行う（起票の目安の 21 日から期限の 30 日までの間に、必ず 1 回は当たるようにするため）。
  ```bash
  python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-best-practices.json --freshness
  ```
  期限は取得日から 30 日で、過ぎると skill の採点の前に出典の取り直しが要る。出力の一番上の `age_days`（全体の取得日と全出典のうち一番古い物）が 21 以上か、一番上の `status` が `fresh` でなければ、出典を取り直す課題を起票する（既にあれば足さない）。確認した日と `age_days` は、上の `audit_log` の 1 件に書く（この確認だけの日は、FAIL/WARN 件数を書かない）。取り直しの記録の形は `.claude/review-history/compliance/2026-12-24-cr212.json`。
  この週 1 回の確認と一緒に、起点（利用者と話す session）が、`.claude/agent-separation.md` の「監査の記録」の命令を動かす（決まりの変更のうち、監査の記録が無い物を並べる）。並んだ file を同じ節のとおり扱い、並んだ数と扱いを `audit_log` の同じ 1 件に書く。
- **フル判定スイープ（別エージェント判定つき・低頻度）**: 四半期に一度、または軽量スイープで新規 FAIL が出た時。`skills-audit`（リポジトリ全体）または `harness-compliance-audit`（特定ファイル指定）を実行し、新規の finding を `compliance-status.json` の `findings` に追加する（下の「findings の書式と drain」のとおり `file_issue.py add` で）。公式 docs を再取得して原則を足した時は、`.claude/skills/_shared/anthropic-principles/` に原則の file を足し、同じディレクトリの `index.json` の `practices` に id を足して（新しい出典は `sources` にも足す）、`python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --render .claude/skills/_shared/anthropic-best-practices.json` で集約を作り直して（集約は直接直さない）、同じ id を `compliance-status.json` の `principles` にも追加する。続けて `python .claude/skills/harness-compliance-audit/scripts/principle_scope.py --check` を動かし、未分類が出たら同 skill の `reference/principle-scope.json` に行き先を書く（書かないと CI の試験が落ちる）。

フル判定スイープの時は、登録簿のカタログも見る: `python .claude/skills/_shared/scripts/best_practices_catalog.py stale`（anthropic-principles の出典も出す。採点や審査の前の判定は、今までどおり anthropic_catalog.py --freshness。出た出典を取り直す）と、同じ script の `scan`（使う側の無いカタログをつなぐか外す。登録簿に無い、出典つきの JSON は catalogs に載せるか、理由を書いて excluded に入れる）。`stale` は登録簿の `excluded` を読まないので、理由に「全部の判定を見直す時」と書いてある file は、出典の取得日（`fetched`・`retrieved`・`checked_sources_on`・URL の後ろの「取得」の日付）を見て、180 日（登録簿のカタログで、製品の資料に付けている期限と同じ）より古い物を取り直す。取得日の無いリンクは、開いて中身が由来と合うかを見る。

## 指示の文面の点検（prompt-audit）

公式の prompt-audit は、古いモデル向けの書き方・無い物への参照・file どうしの食い違いを探す。機械検査や review-skill の採点では見つけにくい物を受け持つ。

- **いつ**: 次のどれか。使うモデルの版を変えた時。1 つの課題で CLAUDE.md・AGENTS.md・規則・skill の指示の file を 5 本以上変えた時。フル判定スイープの時。手引き（prompt-audit.md）の sha256 が前の報告の値から変わった時（フル判定スイープのたびに見る）。
- **誰が**: 気づいた session が課題を起票し、点検は別エージェントに任せる。
- **起動文**: `/claude-api prompt-audit <対象のパス>` に続けて次を書く。「In the same report, also list what the skill itself lacks: the usual errors and how to handle them (missing, empty or broken input), examples where the output depends on them, and wrong results from its scripts.」（この 1 文が無いと、skill の作りの不足を見落とす。CR-196 の比較で確かめた）
- **読み込みの確かめ**: 点検した指示が実際に読み込まれているかを、利用者がこのリポジトリで新しく起動した Claude Code で `/context all` を打ち、出力の Memory files に `CLAUDE.md` と `AGENTS.md` が載るかで見る（`/context` は利用者が打つ命令なので、エージェントだけで行う回は、報告に「読み込みは未確認」と書く）。
- **報告の置き場**: `.claude/review-history/compliance/<日付>-<課題>-prompt-audit/`。モデル、Claude Code の版、手引き（prompt-audit.md）の sha256、読んだ file、読まなかった file と理由を書く。
- **差分案の当て方**: 確度が High か Medium で動きを変えない物は session が当てる。skill を変えたら review-skill を通す。門・上限・承認・禁止・合否の条件を変える物と、手引きが flag にした物は、一覧にして利用者に聞く。

## 公式のレビューとの比べ直し

自前のレビュー skill と公式の物の役割は、`.claude/review-history/compliance/2026-12-23-cr196-review-skill-comparison/` の比較で決めた。次のどれかが起きたら、変わった所に関わる腕だけを `fixtures/` で走らせ、`decisions.md` の決定が変わるかを見る。

- 使うモデルの版を変えた。
- 公式の説明が変わった。見る所は、[commands](https://code.claude.com/docs/en/commands) の `/code-review`・`/security-review`・`/simplify`・`/claude-api` の行と、[code-review-local](https://code.claude.com/docs/en/code-review-local) の REVIEW.md の節。前に見たのは 2026-12-23（Claude Code 2.1.355）。フル判定スイープのたびに見て、この日付を直す。
- prompt-audit の手引きの sha256 が変わった（フル判定スイープのたびに見る。2.1.354 の値は `comparison.md`）。

## 状況ファイルの整合検査

`compliance-status.json` を編集した時と、`review-conflict-policy.json` への参照を skill に足した・消した時は、次を実行する（新しい file は先に `git add` する。追跡していない file は見ない）（cache の全 principle と状況の全単射・evidence パスの実在・status / severity の enum・backlog と partial の cr 必須と、公式原則のカタログの名前の近くに件数を固定して書いた行が無いこと、`review-conflict-policy.json` の `adopted_by` が実際に参照する skill と合うことを検査〈範囲と限界は script の先頭の V9・V10〉。違反があれば exit 1）:

```bash
python .claude/skills/_shared/scripts/check_compliance_status.py
python .claude/skills/_shared/scripts/test_check_compliance_status.py   # 検査スクリプト自体の回帰テスト
```

## findings の書式と drain

- 足す時は手で書かず、`python .claude/skills/_shared/scripts/file_issue.py add <entry.json>` を使う（台帳・長期計画の順位表・順位の写しを一度に書く。KH-0016。entry.json の形は `--help`）
- 1 件 = `findings[]` の 1 オブジェクト: `id`（CR-xx）/ `date` / `finding` / `principles`（関係する principle id）/ `severity`（High・Medium・Low）/ `status`（open・backlog・done・false-positive・obsolete）/ `note`。終えていない課題に必ず要る欄: `related`（関連する課題。無ければ `[]`）/ `plan` / `plan_rank`（`plan` と `plan_rank` は `add` が書く）。新しく足す課題には `acceptance`（合格の条件）も要る（KH-0018 より前の課題には無い物がある）。`principles` は `add` が空の配列で書くので、足した後に台帳のその欄だけを直す。任意で `requests` / `priority`（P1・P2・P3）/ `reviewed`（YYYY-MM-DD）/ `premise` / `resolution`（obsolete の時は必須）/ `superseded_by`
- 棚卸しは `python .claude/skills/issue-lifecycle-tracking/scripts/issue_tracker.py triage` で候補を出し、手順は issue-lifecycle-tracking の SKILL.md「棚卸し」節に従う。前提が変わって不要になった CR は消さずに `obsolete` と `resolution` にする
- CLAUDE.md の discovery-log を drain する時、Issue 相当として切り出すものはここに新しい CR として追加する（上の `file_issue.py add` で）
- shell スクリプトの CR を done にする時は、GNU 実装依存（sed / awk）を疑い、可能なら BSD 環境（macOS）でも実行して確認する（CR-13 の教訓）
