---
name: harness-setup-review
description: "別プロジェクトへの harness セットアップ（agent-harness-bootstrap Step 0〜8）の完了後に、ユーザーが選択した全観点が対象の CLAUDE.md / rules / skills に反映されているか（抜けゼロ）と、非選択の著者嗜好が混入していないか（混入ゼロ）を検査する。機械検査（provenance-check.sh --target）と別エージェントの突合レビュー（criteria/porting-reconciliation.json）の両方が PASS するまで setup を完了扱いにしない（Stop hook が検証前の終了を block する）。対象に既存の skills があれば、利用者が /skills-audit で得た判定を報告に添える（合否には数えない）。Use when the user asks to 'セットアップ結果をレビューして', 'harness-setup-review', '移植の抜けと混入を確認して', or immediately after agent-harness-bootstrap finishes generating for a target other than this repository."
allowed-tools: Read Bash Agent Glob Grep
argument-hint: "[対象プロジェクトの絶対パス]（省略時は進行中 setup の state から取得）"
metadata:
  provenance: official-derived
  version: "1.2.1"
  changelog: "1.2.1 公式ソースの鮮度を共通の命令（anthropic_catalog.py --freshness）で見る形にした（issue/anthropic-05.md）。1.2.0 不合格の後の進め方を loop_policy を指す共通の 1 行にし、3 回 FAIL で中断する文をなくした（fail_count は記録と表示だけ。CR-81 の段 3）。1.1.0 使用例・エラー対処・出力形式を追加し、山括弧表記を除去"
---

# harness-setup-review — setup 後の抜け・混入レビュー

移植元の clone で実行し、`.claude/skills/agent-harness-bootstrap/scripts/` と bash・python を使う。公式原則は移植元の `.claude/skills/_shared/anthropic-principles/` から解決する。判定の前に `python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-best-practices.json --freshness` を動かし、出力の `next_text` に従う（命令が 0 以外で終わったら判定を確定しない）。確定しない時は `verify` を実行しない。

state 更新、clear、起票は、利用者が明示的に開始したセットアップから呼ばれた場合、または利用者が本スキルを明示起動した場合に限る。説明を求められただけなら検査や更新は実行しない。

## 入力

- 対象ルート `$ARGUMENTS`。省略時は `bash .claude/skills/agent-harness-bootstrap/scripts/harness-setup-state.sh show` の `target`。
- 対象の `.claude/harness-selection.json`（Step 0 の選択記録）。無ければ検査できないので中断し、Step 0 から実施するよう報告する。

## 手順（順序固定・省略不可）

1. **機械検査（決定的）**: 対象ルートで次を実行し、出力をそのまま記録する。

   ```bash
   bash [本 clone のパス]/.claude/skills/agent-harness-bootstrap/scripts/provenance-check.sh --target [対象の絶対パス]
   ```

   C11（選択記録: 全要素網羅・official は必ず selected・依存充足・skill-group の skills[]）と C12（生成物: 選択要素の契約語句・ファイル・`@import`・`paths:` の存在、非選択要素の語句・ファイル・ディレクトリ・skill の不在、id コメントマーカー残存禁止、`.setup-automate/` の gitignore）を評価する。FAIL 行があればそれが修正対象。
2. **突合レビュー（別エージェント）**: `readonly-reviewer` に次の4点と該当する原則ファイルの絶対パスを渡す。定義がなければ `general-purpose` を使い、書き込み禁止を明記する。会話履歴・実装意図は渡さない。
   - 移植元 `.claude/skills/agent-harness-bootstrap/provenance.json`
   - 対象 `.claude/harness-selection.json`
   - 対象ルート
   - 観点定義 `.claude/skills/agent-harness-bootstrap/criteria/porting-reconciliation.json`

   項目別カタログがある場合は4点に加え、観点で扱う CLAUDE.md と rules の原則ファイルを渡す。移植元ルートで `python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --resolve --kind claude-md` を実行し、rules を選択した移植では `--kind rules` も実行する。解決に失敗したら合否判定を保留する。レビュアーは公式根拠を使った判定に原則 ID・節 URL・対象行を添える。

   旧集約形式だけの移植元では集約ファイルの絶対パスを渡し、参照した原則 ID と出典 URL を明記させる。レビュアーには下の JSON 形式を指定する。手順 1 の結果は渡さない。
3. **既存 skills の監査**: 選択記録と台帳の `skills[]` から、setup でコピーしたものを除く既存スキル名を報告する。利用者が `/skills-audit target=<対象の絶対パス> スキル名` を明示起動して結果を渡した場合、tier を最終報告に添える。結果を受け取るまでは未実施とし、setup の合否は手順1と2で決める。
4. **判定と state 更新**:

   ```bash
   bash [本 clone のパス]/.claude/skills/agent-harness-bootstrap/scripts/harness-setup-state.sh verify --machine [PASS または FAIL] --review [PASS または FAIL]
   ```

   - 両方 PASS → `phase=verified`。続けて `harness-setup-state.sh done` を実行し、完了報告へ進む。
   - いずれか FAIL → findings（file:line）を修正し、手順 1 から再実行する。`verify` は FAIL のたびに `fail_count` を進めるが、これは記録と表示のためだけで、見直しを始めるかは loop_policy の兆候と、審査の結果の記録（loop_policy の record の rounds.json）で決める。不合格の後の進め方は、共通の規則（`.claude/skills/_shared/review-conflict-policy.json` の loop_policy）に従う（このファイルが無い環境では、不合格なら修正して再レビューする。回数で止めない）。loop_policy の R5 で利用者に聞く時は、対象で `issue-lifecycle` が選択済みなら `issues/open/` に起票し、非選択なら報告のみ。
5. **読み込みの確認（ユーザーに依頼）**: 対象ルートで Claude Code を新しく起動して `/context` を実行し、Memory files に生成した `CLAUDE.md` と常時 load の rules（frontmatter に `paths:` の無いもの）が載っていることを確かめてもらう（対話操作のため本 skill からは実行できない。依頼した事実と、結果を受け取った場合はその内容を完了報告に含める）。対象に `AGENTS.md` がある場合は、CLAUDE.md の `@AGENTS.md` で取り込まれていることも併せて確認してもらう。
6. **完了報告**: 機械検査の出力、突合レビューの score / verdict / findings / principle_evidence、手順 3 の結果または未実施、手順 5 の確認依頼、選択記録と修正箇所の完全パスを含める。

## 出力の型

突合レビューの返却 JSON（レビュアに指定する形式）:

```json
{"score": 0, "verdict": "PASS または FAIL", "must_pass_failures": ["観点 id と理由"], "findings": [{"file": "対象内の相対パス", "line": 1, "criterion": "観点 id", "issue": "内容", "fix": "直し方"}], "missing_perspectives": ["観点定義に無いが見るべき点"], "principle_evidence": [{"id": "原則 ID", "source_url": "公式節 URL", "location": "対象ファイル:行"}]}
```

完了報告の型（この順・この見出しで書く。余分な考察は足さない）:

1. 機械検査: PASS 行または FAIL 行の原文
2. 突合レビュー: score / verdict / findings の要約と principle_evidence
3. 既存 skills の公式準拠状況: tier 一覧、未実施または対象外
4. 読み込み確認の依頼内容と、受け取った結果
5. `harness-selection.json` と修正箇所の完全パス

## 使用例とエッジケース

- 使用例: ユーザー「セットアップ結果をレビューして」→ 対象を state から取得し、機械検査と別エージェントの突合レビューを実行 → 両方 PASS なら `verify` と `done` を実行して完了報告を返す。
- 突合レビューだけ FAIL: findings の file:line を直し、手順 1 から再実行する（`fail_count` が進む）。
- `harness-selection.json` が無い: 検査せず中断し、Step 0 からの実施を報告する。
- スクリプトが無い・python が無い: 機械検査を PASS 扱いにしない。該当スクリプトの不在またはインストール不足を報告して中断し、`verify` は実行しない。

## 禁止事項

- 手順 1 と手順 2 のどちらかを省略して `verify` を PASS にすること。
- 自分でレビューして通過扱いにすること（手順 2 は必ず別エージェント）。
- 非選択の著者嗜好要素を「あった方がよい」と判断して対象に足すこと（選択記録に無い追加は Step 0 に戻してユーザーに聞く）。
- `harness-setup-state.sh done` を `phase=verified` 以外で実行すること（スクリプトが拒否する）。

## 強制の仕組み

移植元 clone の `.claude/settings.json` に登録された Stop hook（`hook-stop-setup-gate.sh`）が、state の `phase` が `selecting` / `generated` の間は Claude の終了を block し、本 skill の実行を促す。block は 1 turn あたり 3 回までで、上限に達すると終了を許し、検証未完了である旨を `systemMessage` でユーザーに表示する（カウンタは次の turn で 0 に戻るので、ゲートは再び働く）。python が見つからない環境ではゲートを評価できない旨を表示して終了を許す。SessionStart hook（`hook-session-start-setup.sh`）は進行中 setup のポインタを通知する。中断する場合は `harness-setup-state.sh clear` で state を消し、ユーザーに未検証である旨を報告する。
