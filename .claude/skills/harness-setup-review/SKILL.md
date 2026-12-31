---
name: harness-setup-review
description: "別プロジェクトへの harness セットアップ（agent-harness-bootstrap Step 0〜8）の完了後に、ユーザーが選択した全観点が対象の CLAUDE.md / rules / skills に反映されているか（抜けゼロ）と、非選択の著者嗜好が混入していないか（混入ゼロ）を検査する。機械検査（provenance-check.sh --target）と別エージェントの突合レビュー（criteria/porting-reconciliation.json）の両方が PASS するまで setup を完了扱いにしない（Stop hook が検証前の終了を block する）。対象に既存の skills があれば、利用者が /skills-audit で得た判定を報告に添える（合否には数えない）。Use when the user asks to 'セットアップ結果をレビューして', 'harness-setup-review', '移植の抜けと混入を確認して', or immediately after agent-harness-bootstrap finishes generating for a target other than this repository."
allowed-tools: Read Agent Glob Grep Bash(bash .claude/skills/agent-harness-bootstrap/scripts/provenance-check.sh *) Bash(bash .claude/skills/agent-harness-bootstrap/scripts/harness-setup-state.sh *) Bash(python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-best-practices.json --freshness) Bash(python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --resolve --kind claude-md) Bash(python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --resolve --kind rules)
argument-hint: "[対象プロジェクトの絶対パス]（省略時は進行中 setup の state から取得）"
metadata:
  provenance: official-derived
  version: "1.3.1"
  changelog: "1.3.1 `.env` を読ませない設定に、打ち消す行（`Read(!…)`）がある時の「未確認」の受け方を足した（CR-44）。1.3.0 機械検査の終了コード 3（違反 0・未確認あり）の受け方を足し、突合レビューに渡す物を、最終報告の下書きを足した 5 点にそろえ、事前の許可を手順が使う 3 つの script だけに絞った（CR-216・CR-215）。1.2.1 公式ソースの鮮度を共通の命令（anthropic_catalog.py --freshness）で見る形にした（課題 anthropic-05）。1.2.0 不合格の後の進め方を loop_policy を指す共通の 1 行にし、3 回 FAIL で中断する文をなくした（fail_count は記録と表示だけ。CR-81 の段 3）。1.1.0 使用例・エラー対処・出力形式を追加し、山括弧表記を除去"
---

# harness-setup-review — setup 後の抜け・混入レビュー

移植元の clone で実行し、`.claude/skills/agent-harness-bootstrap/scripts/` と bash・git・python を使う（bash と git は、Windows では Git for Windows〈<https://git-scm.com/downloads/win>〉で入る。python の入れ方と確かめ方は `.claude/skills/agent-harness-bootstrap/SKILL.md` の前提の表）。公式原則は移植元の `.claude/skills/_shared/anthropic-principles/` から解決する。判定の前に `python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-best-practices.json --freshness` を動かし、出力の `next_text` に従う（命令が 0 以外で終わったら判定を確定しない）。確定しない時は `verify` を実行しない。

state 更新、clear、起票は、利用者が明示的に開始したセットアップから呼ばれた場合、または利用者が本スキルを明示起動した場合に限る。説明を求められただけなら検査や更新は実行しない。

## 入力

- 対象ルート `$ARGUMENTS`。省略時は `bash .claude/skills/agent-harness-bootstrap/scripts/harness-setup-state.sh show` の `target`。
- 始めに上の `show` で進行の記録（state）を見る。`none` の時は、対象の絶対パスが分からなければ利用者に聞き、`bash .claude/skills/agent-harness-bootstrap/scripts/harness-setup-state.sh start "対象の絶対パス"`、同じ script の `phase generated` の順に実行して対象を登録する（登録が無いと手順 4 の `verify` が失敗する）。`target` が引数の対象と違う時は、`phase` が `done` なら同じ 2 つで登録し直す。`done` でなければ別の対象の setup が途中なので、上書きせず、どちらを進めるかを利用者に聞く。
- 対象の `.claude/harness-selection.json`（Step 0 の選択記録）。無ければ検査できないので中断し、Step 0 から実施するよう報告する。

## 手順（順序固定・省略不可）

1. **機械検査（決定的）**: 移植元の clone のルートで次を実行し、出力をそのまま記録する。

   ```bash
   bash .claude/skills/agent-harness-bootstrap/scripts/provenance-check.sh --target "[対象の絶対パス]"
   ```

   C11（選択記録: 全要素網羅・official は必ず selected・依存充足・skill-group の skills[]）と C12（生成物: 選択要素の契約語句・ファイル・`@import`・`paths:` の存在、非選択要素の語句・ファイル・ディレクトリ・skill の不在、id コメントマーカー残存禁止、`.setup-automate/` の gitignore）を評価する。終了コードで分ける。

   - 0: 違反なし。ただし、検査は、契約の語を文字列の一致で探す。そろえるのは、改行（LF・CRLF・CR）、先頭の BOM、settings.json の hook の登録と deny を見る時の JSON の escape、`@` のパスの逆斜線つきの空白だけで、ほかの書き方（別の符号化・語の分割・同じ意味の別の綴り）の語は見つけられず、終了コード 0 でも残りうる。意味で読むのは手順 2 の突合レビュー。
   - 1: 違反あり。FAIL 行の下の `C11`・`C12` などで始まる行が修正対象。`WARN` の行は違反でないので直さなくてよい。「未確認」の行は、違反を直してやり直した後に、3 の時と同じく確かめる。`C` で始まる違反の行が 1 つも無い 1 は、引数の誤りか検査の途中停止で、結果が無い。出た文のとおり原因を除いてやり直し、除けなければ中断して報告する。
   - 3: 違反 0 件で、検査が中を見られなかった物（「未確認」の行）がある。行を 1 件ずつ次のとおり確かめ、全部に問題が無いと分かるまで PASS と記録しない。
     - 「2 段目より先の取り込み」の行: CLAUDE.md から直に取り込む形に直し、検査をやり直す。直さない時は、対象で Claude Code を新しく起動して `/context` を実行し、Memory files にその file が出るかを見てもらうよう、ここで利用者に頼む（手順 5 を待たない）。結果を受け取るまでは PASS と記録しない。
     - 「調べる量が上限…に達した」の行: 検査は途中で止まり、見ていない物がどれかも出せない。1 件ずつの確かめでは代えられないので、CLAUDE.md の `@` の先の大きな file や、多すぎる `@`・file を減らして（git に入れていない file が多い時は、.gitignore の漏れを直す）、検査をやり直す。減らせない時は `--machine FAIL` とする。
     - 「選択記録の path_map」「選択記録の deferred の issue」「契約のパス」の行: 「契約のパス」の行には理由が書いてある。開けない・4 MiB を超える・UTF-8 の文章として読めない・調べられない file は、対象の側で読める形（UTF-8 で 4 MiB まで）に直して、検査をやり直す（`.DS_Store` など、文章でなく要らない file は、対象の持ち主に確かめて外す）。読んで問題が無いという記録だけで済ませない（中を見ていないので、違反が隠れているかもしれない）。対象の外か link の先の時は、検査は有無も中も見ていない。選択記録の該当の欄か、挙がった link を開き、対象の中のふつうの file を指すように直して、検査をやり直すのを勧める。直さない時は、先の file が対象の repo と一緒に配られることと、台帳の `target_contract` の契約が先の file で満たされることを見る。
     - 「deny の打ち消し」の行: 対象の settings.json の `permissions.deny` を開き、`Read(!…)` の行が `.env` を外していないことを見る。外していれば、その行を消して検査をやり直す。
     - ほかの行: 挙がった file 自身が開けない・UTF-8 の文章として読めない時は、上と同じく直してやり直す。「rules の本文」の行は、挙がった file を開いて、選ばない要素の決まりかを見る。取り込みの行は件数だけなので、挙がった file の `@` の行や、下の階の CLAUDE.md などを自分で探して読み、選ばない要素の決まりが無いことを見る。`claudeMdExcludes` の行では、選んだ要素の file が外されていないことを見る。この端末から読めない物は、`@` を書いた行と指す先を利用者に示し、選ばない要素の決まりが無いと利用者が確かめたら、その旨を記録して問題なしとする。

     問題があれば直して検査をやり直す。確かめられない行が 1 件でも残れば、手順 4 の `--machine` は FAIL にする。`~/.claude/` の取り込みのような正しい書き方でも行は残るので、0 件にすることは求めない。確かめるのは検証を進める側で、別のエージェントに頼む時は、手順 2 とは別の依頼にして、未確認の行だけを渡す。行ごとの「見た物・結果」を完了報告に書く。対象の外の file の中身と、利用者の名前を含むパス（対象のルートと選択記録のパスを除く）は書かない。
2. **突合レビュー（別エージェント）**: 始めに、最終報告の下書きを移植元の clone の `.tmp/harness-setup/final-report-draft.md` に Write で書く。前の対象の物が残らないよう、手順 2 を行うたびに、今の選択記録から全部を書き直す。中身は次の順で、手順 1 の結果は書かない。

   - 非対話で決めた時（選択記録の一番上の `decided_by` が `default`）は、冒頭に「著者嗜好要素はデフォルト非採用で生成した。`harness-selection.json` を編集して再実行できる」
   - 対象の絶対パス、選択記録の完全パスと `decided_at`
   - 採用した著者嗜好などの要素（`selection-flow.md` の群 C）
   - 外した公式準拠の要素（群 B）と理由
   - `decided_by` が `scale` の、規模の調整で落とした要素と理由

   理由は選択記録の `note` から取る。無ければ「記録なし」と書き、推測しない。agent-harness-bootstrap から続けて進めた時は、その最終報告の「4. 由来別の選択結果」と「5. スケール調整で落とした要素と理由」に同じ内容を使う。

   次に、`readonly-reviewer` に次の 5 点と該当する原則ファイルの絶対パスを渡す。定義がなければ `general-purpose` を使い、書き込み禁止を明記する。会話履歴・実装意図は渡さない。
   - 移植元 `.claude/skills/agent-harness-bootstrap/provenance.json`
   - 対象 `.claude/harness-selection.json`
   - 対象ルート
   - 観点定義 `.claude/skills/agent-harness-bootstrap/criteria/porting-reconciliation.json`
   - 最終報告の下書き

   項目別カタログがある場合は 5 点に加え、観点で扱う CLAUDE.md と rules の原則ファイルを渡す。移植元ルートで `python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --resolve --kind claude-md` を実行し、rules を選択した移植では `python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --resolve --kind rules` も実行する。解決に失敗したら合否判定を保留する。レビュアーは公式根拠を使った判定に原則 ID・節 URL・対象行を添える。

   旧集約形式だけの移植元では、5 点に加えて集約ファイルの絶対パスを渡し、参照した原則 ID と出典 URL を明記させる。レビュアーには下の JSON 形式を指定する。手順 1 の結果は渡さない。
3. **既存 skills の監査**: 選択記録と台帳の `skills[]` から、setup でコピーしたものを除く既存スキル名を報告する。利用者が `/skills-audit target=<対象の絶対パス> スキル名` を明示起動して結果を渡した場合、tier を最終報告に添える。結果を受け取るまでは未実施とし、setup の合否は手順1と2で決める。
4. **判定と state 更新**:

   ```bash
   bash .claude/skills/agent-harness-bootstrap/scripts/harness-setup-state.sh verify --machine [PASS または FAIL] --review [PASS または FAIL]
   ```

   `--machine PASS` と書けるのは、終了コードが 0 の時と、3 で未確認の行を全部確かめて問題が無かった時だけ。

   - 両方 PASS → `phase=verified`。続けて `bash .claude/skills/agent-harness-bootstrap/scripts/harness-setup-state.sh done` を実行し、手順 5 へ進む。
   - いずれか FAIL → findings（file:line）を修正し、手順 1 から再実行する。`verify` は FAIL のたびに `fail_count` を進めるが、これは記録と表示のためだけで、見直しを始めるかは loop_policy の兆候と、審査の結果の記録（loop_policy の record の rounds.json）で決める。不合格の後の進め方は、共通の規則（`.claude/skills/_shared/review-conflict-policy.json` の loop_policy）に従う（このファイルが無い環境では、不合格なら修正して再レビューする。回数で止めない）。loop_policy の R5 で利用者に聞く時は、対象で `issue-lifecycle` が選択済みなら `issues/open/` に起票し、非選択なら報告のみ。
5. **読み込みの確認（ユーザーに依頼）**: 対象ルートで Claude Code を新しく起動して `/context` を実行し、Memory files に生成した `CLAUDE.md` と常時 load の rules（frontmatter に `paths:` の無いもの）が載っていることを確かめてもらう（対話操作のため本 skill からは実行できない。依頼した事実と、結果を受け取った場合はその内容を完了報告に含める）。対象に `AGENTS.md` がある場合は、CLAUDE.md の `@AGENTS.md` で取り込まれていることも併せて確認してもらう。
6. **完了報告**: 手順 2 の下書きの内容、機械検査の出力と未確認の行を確かめた結果、突合レビューの score / verdict / findings / principle_evidence、手順 3 の結果または未実施、手順 5 の確認依頼、選択記録と修正箇所の完全パスを含める。

## 出力の型

突合レビューの返却 JSON（レビュアに指定する形式）:

```json
{"score": 0, "verdict": "PASS または FAIL", "must_pass_failures": ["観点 id と理由"], "findings": [{"file": "対象内の相対パス", "line": 1, "criterion": "観点 id", "issue": "内容", "fix": "直し方"}], "missing_perspectives": ["観点定義に無いが見るべき点"], "principle_evidence": [{"id": "原則 ID", "source_url": "公式節 URL", "location": "対象ファイル:行"}]}
```

完了報告の型（この順・この見出しで書く。余分な考察は足さない）:

1. 選択の結果: 手順 2 の下書きの内容
2. 機械検査: PASS 行・FAIL 行・「違反 0 件（未確認あり）」の行の原文。未確認の行は、行ごとに見た物と結果
3. 突合レビュー: score / verdict / findings の要約と principle_evidence
4. 既存 skills の公式準拠状況: tier 一覧、未実施または対象外
5. 読み込み確認の依頼内容と、受け取った結果
6. `harness-selection.json` と修正箇所の完全パス

## 使用例とエッジケース

- 使用例: ユーザー「セットアップ結果をレビューして」→ 対象を state から取得し、機械検査と別エージェントの突合レビューを実行 → 両方 PASS なら `verify` と `done` を実行して完了報告を返す。
- 機械検査が終了コード 3: 例えば CLAUDE.md が `~/.claude/` の file を取り込んでいて「未確認」が 1 件出た → その file を読み、選ばない要素の決まりが無いと確かめて手順 2 へ進む。確かめられなければ `--machine FAIL` とし、何が確かめられなかったかを報告する。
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
