---
name: harness-placement-review
description: "決まり・手順・連携を CLAUDE.md・rules・skill・subagent・hook・permissions・MCP・plugin・output style のどれに置くかを、Anthropic 公式の判定表で決める。新しい要望の置き場を決めて形を整えた案を出す手順 A（定期実行など、自律して繰り返し動くエージェントの設計の確かめを含む）と、今の harness 全体を棚卸しして置き違い・肥大を別エージェントが判定する手順 B を持つ。Use when the user asks 'このルールはどこに置くべき', 'skill にするか hook にするか', 'plugin にするタイミング', 'rule にするべきか', 'CLAUDE.md が肥大化した', 'ハーネスの振り分けをレビューして', '定期実行のエージェントの設計を見て'. 使わない場面: 変更したファイルが種類ごとの書き方に従うかの監査（harness-compliance-audit）、skill 1 件の採点（review-skill）、skill の品質の一括監査（skills-audit）、CLAUDE.md の生成（agent-harness-bootstrap）。"
argument-hint: "[A 要望・決まりの文 | B 対象リポジトリのパス（省略可）]"
allowed-tools: Read Glob Grep Agent Bash(python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-best-practices.json --freshness *) Bash(python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --resolve *) Bash(wc:*) Bash(git ls-files:*)
metadata:
  provenance: official-derived
  version: "1.3.4"
---

# harness-placement-review — 仕組みの置き場の判定と棚卸し

判定表は [criteria/placement-matrix.json](criteria/placement-matrix.json)。中身は 3 つ。

- `mechanisms[]`: 各仕組みの定義・読み込み時期・context の費用・強制力・使う場面・使わない場面・その仕組みにする契機（`trigger`）・肥大の兆候
- `signals[]`: 要望の性質から置き場への対応。`signal_order` の順に当てる
- `audit_checks[]`: 置き違いの観点。どの群に当てるかは `audit_groups[]` に書いてある

各行の `principles` は `.claude/skills/_shared/anthropic-principles/` の ID で、逐語の quote と出典 URL はそちらにある。`basis: operator` の行は公式に無い運用者の判断なので、公式準拠の合否には数えない。

**前提**: Python 3 と、このリポジトリの `.claude/skills/_shared/anthropic-principles/`（原則カタログ）、その集約の `.claude/skills/_shared/anthropic-best-practices.json`、`.claude/skills/_shared/scripts/anthropic_catalog.py`。他のプロジェクトで使う時は、この skill のディレクトリと共に 3 つを同じ相対パスに置くか（ループの要望も扱うなら `.claude/skills/_shared/best-practices/general/loop-engineering.json` も、手順 A の 3 で agent-tool-security を読む要望も扱うなら `.claude/skills/_shared/best-practices/general/agent-tool-security.json` も置く）、移植元を clone してその中から対象を指して手順 B を行う。手順 B は `.tmp/` に結果を書くだけで、対象のファイルは変えない。

始める前に、`python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-best-practices.json --freshness` を動かし、出力の `next_text` に従う（命令が 0 以外で終わったら判定を確定しない）。ループの要望では loop-engineering、手順 A の 3 で agent-tool-security を読む要望ではそのカタログの `sources[]` の `retrieved_on` と `max_age_days` も同じように確かめる。

## 手順 A: 新しい要望・決まりの置き場を決める

1. **聞き取る。** 利用者の要望を原文のまま控える。リポジトリに要望の台帳（CR・KH 等）がある時、起票はその決まりの手順で別に行う。この手順は置き場を決めるだけ。次の 4 点が原文から読み取れない時だけ、`AskUserQuestion` で 1 問にまとめて聞く。
   - 毎回要るか、ときどき要るか
   - 破られたら困るか（強制が要るか）
   - 外部のシステムが関わるか
   - 他のリポジトリでも使うか

   新しいループの設計（当たるかは手順 3 の細目で決める）で、数で止まる条件か、人が手で止める手段が原文に無い時は、無い方も同じ 1 回で聞く。
2. **置き場を決める。** `signals[]` を上から当て、最初に当たった置き場を主にする。複数に当たる時は組み合わせる（例: hook で止め、CLAUDE.md には 1 行の説明だけ残す）。出力の `place` と `signals` は、当たったものを全部、主を先頭にして並べる。
   - 禁止（S01）は二段で考える。ファイルの tool（Read・Edit・Write）の禁止は permissions の deny で表し、Bash 経由の操作は引数の pattern では塞ぎきれないので PreToolUse hook（または sandbox）で止める。
   - 新しい置き場を決める前に、同じ内容が既に別の場所にないかを Grep で確かめる。あれば移すか 1 か所にまとめる案にする（`audit_checks` の P11・P15）。
3. **形を整える。** 置き場の書き方は、その種類の原則で確かめる。読む原則は、当たった `signals[]` と `mechanisms[]` の行の `principles` を先にし、ID から原則ファイルを `--resolve --id` で引く。`--resolve --kind` は、その種類の原則を全部出すので、要望に関係する `check` を探す時に使う（`placement` は仕組みの選び方そのものの原則）。

   ```bash
   python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --resolve --id placement.hook-vs-skill --id hooks.deterministic-zero-exceptions
   python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --resolve --kind <placement|claude-md|rules|skills|subagents|hooks|permissions|mcp|plugins>
   ```

   出たファイルの `check` を満たす形で案を書く。例: rule なら `paths` の frontmatter、skill なら description と副作用の有無、hook ならイベント・matcher・exit code。

   要望が、第三者の skill・plugin・hook・subagent の定義を入れるか新しい版に替える、MCP サーバーをつなぐか版・接続先を変える、外の人が書ける文を読むエージェントを作る・変える、動く時に外から物を取る skill を作る・変える、エージェントに許す操作・道具・自動の承認・hook の登録・frontmatter の許可を足す・変える（deny・ask・止める hook を外す・弱めるを含む）、自分たちが書いていないリポジトリで Claude Code を動かす、のどれかなら、`.claude/skills/_shared/best-practices/general/agent-tool-security.json` の `ext.situations` を読み、when に当たる場面の項目を、案がどう満たすか（まだなら何を確かめるか）を `draft` に書く。一般の観点なので、公式準拠の合否には数えない。このファイルが無い環境では、入れる前に中身を読むこと・版か hash の固定・許可を広げる時の人の承認の 3 点を書く。

   要望が自律して繰り返し動くループ（人が改めて頼まずに次の回が始まるエージェントの仕組み）なら、`.claude/skills/_shared/best-practices/general/loop-engineering.json` を読む。当たるかの細目は `ext.scope` の対象と対象の外で決める。当たる時は、`practices` の全項目と `ext.scope.official_companion` の公式の原則（`--resolve --id` で引く）について、案がどう満たすか、当てはまらないならその理由を、出力の `loop` に ID ごとに書く。新しい設計で、数で止まる条件か、人が手で止める手段が手順 1 の後も決まっていない時は、案を出さず、決まっていない方を利用者に聞く。既にある設計を見る依頼では JSON を出し、欠けている項目を `loop` に「未決: 決めること」と書く。

   - 置き場: 1 回分の手順は skill（主）、止まる条件と触れてよい範囲の強制は hook と permissions に置く。次の回を始める物（定期実行やイベントの設定）は `place` の ID に無いので、`also` に書く。`signals` には当たったものだけを書く（無ければ空の配列）。
   - skill の `disable-model-invocation: true` は起動の方法で決める。session 内の定期実行（`/loop` など）は、この設定の skill を実行せず文字列として渡すので（公式の scheduled-tasks の文書）、その時は付けず、副作用は permissions と hook で絞る。ほかの起動方法では、その方法で skill が実行されることを公式の文書で確かめてから付ける。
   - 既にある設計を見る依頼では、`draft` に今の設計から変える所だけを書き、`loop` に今の設計の状態を書く。
   - まだ決まっていない項目は「未決: 決めること」と書き、満たしたように書かない。

   `practices` は記事に基づく一般の観点なので、公式準拠の合否には数えない（公式の原則は数える）。
4. **案を出す。** 次の JSON を応答に出す。ファイルへの書き込みは、利用者が了承した時だけ行う。

   ```json
   {"request": "<原文>", "place": ["hook"], "signals": ["S01"], "principles": ["placement.hook-vs-skill"], "draft": "<形を整えた案。パスと中身>", "also": "<組み合わせる置き場と理由。無ければ空>", "loop": {"<ID>": "<どう満たすか、当てはまらない理由、または「未決: 決めること」>"}}
   ```

   ループに当たらない要望では `loop` を省く。

   例: 「`.env` は絶対に編集させないで」は S01 に当たる。置き場は二段で、Read・Edit・Write は permissions の deny（Read も止めるのは、読んだ値を別のファイルへ写させないため）、Bash 経由は PreToolUse hook で止める。CLAUDE.md の文だけでは守らせない。

   例（ループ）: 「毎晩、古い課題の候補を出して。未確認が 10 件たまったら休んで、停止ファイルを置いたら止めて」は、`place` が `["skill", "hook", "permissions"]`、`also` に毎晩の起動の置き場（定期実行の設定）、`loop` は全 ID を書き、その一部は次のとおり。

   ```json
   {"loop": {"loop-engineering.backpressure": "未確認が 10 件で休み、10 件を下回ったら再開する", "loop-engineering.stop-triggers-and-kill-switch": "未確認 10 件で休む。停止ファイルがあれば起動の最初に終わる", "loop-engineering.close-the-loop": "未決: 候補の採用・却下をどこに記録し、次の回が読むか"}}
   ```

## 手順 B: 今の harness を棚卸しして判定する

1. **棚卸しする。** 対象リポジトリ（既定は今のリポジトリ）で、`audit_groups[]` の 4 群の項目を列挙し、群ごとに件数を数える。使うのは `git ls-files`・`wc -l`・Glob。
   - G1: CLAUDE.md・AGENTS.md・rules・CLAUDE.local.md（git の管理外なので Glob で探す。無ければ数えない）の各ファイルの `##` 見出しの節を 1 項目として数える（見出しの前の冒頭も 1 項目）。ファイルごとの行数も控える。
   - G2: `.claude/skills/*/SKILL.md`。行数と、`disable-model-invocation` の有無を控える。
   - G3: `.claude/settings.json` と `settings.local.json`（後の file は git の管理外なので Glob で探す）の、hooks の登録数、permissions の規則数、自動モードの設定（`autoMode`）の要素の数（`environment`・`allow`・`soft_deny` など全部の一覧の合計。名前は `<ファイル>#autoMode.<一覧>[<番号>]`）。hook の script は、登録の 1 項目に絶対パスを添える（別の項目に数えない）。
   - G4: agents の数、`.mcp.json` の server の数、`enabledPlugins` の数。
2. **群ごとに判定させる。** 群 1 つに `readonly-reviewer` を 1 体起動する（4 体まで。並列で可。互いの結果は渡さない）。`readonly-reviewer` の定義が無い環境では `general-purpose` で起動し、依頼文の冒頭に「ファイルを作成・変更・削除しない」と書く。渡すのは次のものだけで、会話の経緯や期待する結論は渡さない。
   - 対象の項目の一覧と件数（G1 は節ごとに「ファイルの絶対パス#見出し」と開始行、G2〜G4 は絶対パスか登録の名前）
   - 判定表の絶対パス、その群の観点 ID
   - 群の観点に P04 がある時（G1〜G3）は、`.claude/settings.json` と、あれば `settings.local.json` の絶対パス（対応する hook・deny が有るかを照らすため。G1・G2 では判定する項目に数えない）
   - 観点の `principles` を `--resolve --id` で解決した原則ファイルの絶対パス
   - 下の出力形式

   依頼文には次を書く。「全項目を判定し、指摘の無い項目も `ok` として数える。`item` には渡した一覧の名前をそのまま書く。指摘には観点 ID・principle ID・対象の file:line・今の置き場・勧める置き場・根拠の文・重さを付ける。重さは上から当てて最初に当たる物にする: blocker（破ると害が出る決まりが、止める力の無い置き場にしか無い。または、害の出る操作を許可の規則が通す）・major（置き場が違い、常に読み込む量か守られ方に響く）・minor（それ以外）。指摘は、正しさと、観点の文が求める事に関わる物に絞る。好みの改善は minor にし、`evidence` の先頭に「任意」と書く。`basis: operator` の観点は `operator` と印を付ける。編集しない」。
3. **照合して保存する。** 群ごとに、棚卸しの件数と、`judged` の中の異なる `item` の数が一致することを確かめる（1 つの項目に指摘が複数あると `judged` の要素は項目より多くなるので、要素の数では比べない）。一致しない群は、漏れた項目だけを渡して判定させ直し、返った `judged` の要素をその群の `judged` に足す。4 群の出力を、下の「保存の形」で 1 つにまとめ、作業中のリポジトリの `.tmp/placement-review/<YYYYMMDD-HHMM>.json` に保存する（`.tmp/` が無い環境では応答に出す）。
4. **報告する。** 指摘を重い順に並べる（blocker・major・minor）。移すかどうかは別の作業として扱い、この手順では直さない。大きな方針の転換になる移動（配布の仕方を plugin に変える等）は、利用者の判断の項目として分けて出す。

例: 「ハーネスの振り分けをレビューして」と頼まれた。棚卸しは G1 が 25 節（CLAUDE.md 16・AGENTS.md 9）、G2 が 73 skill、G3 が 29（hook 22・permissions の規則 7）、G4 が 3 だった。4 体の判定で異なる item の数がどれも棚卸しと一致した。指摘は 29 件で、major は 9 件。そのうち 8 件は P02（常時読み込まれる場所に手順の本文がある）で、1 件は P08（skill の一覧の文字数）だった。報告では major を先に並べ、plugin への切り替え（P11）は利用者の判断の項目に分けた。

reviewer の出力:

```json
{"schema": "placement-review/v1", "group": "G1", "inventory_count": 25, "judged": [{"item": "<path>#<見出し>", "result": "ok"}, {"item": "<path>#<見出し>", "result": "finding", "check": "P02", "principles": ["claude-md.move-procedures-out"], "location": "<path>:<line>", "current": "claude-md", "recommend": ["skill"], "severity": "major", "basis": "official", "evidence": "<該当箇所の要約>"}]}
```

保存の形（`groups` には、再判定の分を足した後の群ごとの出力を、G1 から順に入れる）:

```json
{"schema": "placement-review-run/v1", "target": "<対象リポジトリの絶対パス>", "date": "<YYYY-MM-DD>", "groups": [{"schema": "placement-review/v1", "group": "G1", "inventory_count": 25, "judged": []}]}
```

評価のシナリオ（skill 無しとの比較）は作らない。置き場の答えは判定表の行から引くので、正しさは表の行と原則の対応で確かめ、比較の実行にかける費用に見合わないと判断した（運用の判断）。使っていて置き場を誤ったら、その依頼を例としてこの文書に足し、表の行を直す。

## エラー時

- 判定表やカタログが無い時は判定しない。どのファイルが無いかを報告して終える。
- ループの要望で loop-engineering のカタログが無い時は、案を出さず、無いことを報告する。
- `--resolve` が失敗した時（ID が無い）は、その観点を「判定不能」として報告に残す。PASS には数えない。
- Agent ツールが使えない環境では手順 B を行わない。自分で判定すると自己レビューになるため、手順 B は未実施と報告する。
