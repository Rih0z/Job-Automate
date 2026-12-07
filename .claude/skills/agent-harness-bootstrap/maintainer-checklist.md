# 本スキルのメンテ checklist（プロンプト管理者向け）

本スキル（`SKILL.md` + supporting files）を更新する人向け。**生成される CLAUDE.md の評価には関係しない**（生成物の評価は `rubric.md` を使う）。

- [ ] Step 7 で WebFetch が要件化されているか
- [ ] Step 8 で `/clear` + handoff 保存が指示されているか
- [ ] handoff 規約（ファイル名 `[YYYY-MM-DD]-issue-[ID]-[識別単語].md`、受領を台帳に記録し完了時に `done` で削除、未受領で 30 日超は確認なしで `sweep --apply` で退避、issue ファイルへの完全パス記載）が一貫しているか
- [ ] skills 更新時の公式 Skills ガイド WebFetch レビューが要件化されているか
- [ ] 「公式準拠の核」と「独自運用」のラベル分離が崩れていないか
- [ ] 新規要素（独自運用項目・rules・hooks・skills・CLAUDE.md セクション）を追加した時、`provenance.json` に id / provenance / rubric_items / depends_on を登録し、`bash .claude/skills/agent-harness-bootstrap/scripts/provenance-check.sh` が PASS するか（regression: `scripts/provenance-check.test.sh`）
- [ ] `rubric.md` の新規項目に要素 id 列が埋まっているか（非選択要素の項目が「opt-out 宣言済み → Y」になる経路が切れていないか）
- [ ] `template.md` の新規ブロックに `<!-- id: ... -->` マーカーが付いているか。`operational-knowhow.md` の新規項目に `> provenance:` 行があるか（provenance-check C10 で機械検査）
- [ ] 本スキル自身の手順（Step 7 の進まない時の起票・Step 8 の handoff 保存）が、対象で `issue-lifecycle` / `handoff-management` 非選択の時に非選択要素のディレクトリを作らない分岐になっているか
- [ ] author-preference の要素が Step 0（`selection-flow.md`）を経ずに Step 1〜8 で無条件生成される経路が無いか（「念のため」持ち込みの禁止）
- [ ] 各 `.claude/skills/*/SKILL.md` の frontmatter `metadata.provenance` が台帳と一致しているか（provenance-check C6）
- [ ] 新規要素に `target_contract`（選択時に生成物へ必ず現れる語句・ファイル / 非選択時に現れてはならないもの）を定義し、`provenance-check.test.sh` に `--target` のケースを足したか。`scripts/contract-selfcheck.sh` が PASS するか（契約同士の矛盾検出。T45 でも走る）
- [ ] 公式ドキュメントを WebFetch した時、`_shared/anthropic-best-practices.json` の該当 principle と `fetched` を更新したか（差分が無くても `fetched` は進める）
- [ ] Step 9（`harness-setup-review`）と Stop hook（`hook-stop-setup-gate.sh`）の state 遷移（selecting → generated → verified → done）が `harness-setup-state.sh` と一致しているか
- [ ] emphasis（IMPORTANT / YOU MUST）が本スキル全体で 5 件以下か（語気強め「必須・禁止・削除不可・絶対」も平叙文化されているか）
- [ ] 公式内容（文言・テーブル・数値・API 契約）を焼き込まず実行時 WebFetch 取得に統一されているか（verbatim・テーブル転記が残っていないか）
- [ ] handoff 受領が user 明示指示駆動で、SessionStart hook がポインタ + verdict のみ注入（本文を注入しない）になっているか
- [ ] reviewer 過剰報告抑制（correctness / 明示要件に関わる gap のみ採用）が含まれているか
- [ ] 行数による出力拒否ゲートが残っていないか（公式の行数の目安〈原則 `claude-md.size-target-200`〉は目標であって、出力拒否の閾値ではない）
- [ ] hooks 化判断が `hooks-reference.md` にあり、参考 6 hook 構成と監査手順（dead/無駄 hooks 検出）+ **OS 別 shell 実装（Windows PowerShell / Mac・Linux bash）**が含まれているか
- [ ] スケール調整（小規模では rules / hooks / オプションを間引く）が Step 0 の後・選択済み要素の範囲内で行われ、落とした要素を `harness-selection.json` に `decided_by: "scale"` で記録する手順になっているか
- [ ] PC 再起動・session 復元（SessionStart hook は processing scan をポインタ + verdict のみ注入＝本文非注入 → User 通知 + 選択後 1 件のみ Read + 並列委任）が含まれているか
- [ ] Step 8 で採用セット（CLAUDE.md / コア rules / 採用オプション / settings.json hooks + hook scripts）の実生成手順と雛形が含まれているか
- [ ] rules の load 戦略（`paths:` 無し = 起動時に常時 load・`@import` 不要 / `paths:` 付き = 一致ファイルの Read 時に load する公式仕様 / compaction 後にディスクから再注入されるのはルート CLAUDE.md で、path-scope rules は該当ファイルを再び読むまで戻らない）が `meta.md` 生成指示に含まれているか。path-scope の Read 時発火を「bug」と書いていないか
- [ ] `governance.md` 生成指示が複数観点の項目群（増減可）で記述されているか
- [ ] 常時 load rules ファイル個別の 5KB soft cap が明示されているか
- [ ] `execution-routing.md` / `docs-management.md` のオプション扱い（採用判定基準と生成内容）が明示されているか
- [ ] 関連 docs 読込宣言が「最初と最後の両方」になっているか
- [ ] 条文宣言の lazy load 運用（全条一括宣言は不要）が明示されているか
- [ ] 並走 agent 痕跡 4 軸 recheck が独自運用 + hook 仕様 + テンプレートに含まれているか
- [ ] 成果物の生成主体明示が独自運用 + test-verify.md 生成指示に含まれているか
- [ ] close 前検証 4 段（再現→pass / negative test / regression smoke / 証拠アーカイブ）が含まれているか
- [ ] 別エージェントレビューが 2〜4 本並列 + 進まない時の見直しで記述され、レビュアに渡すのが対象完全パス + レビュー用 skill のみになっているか。operational-knowhow.md の「進まない時」の項が `_shared/review-conflict-policy.json` の loop_policy の R1〜R3・R5 と食い違っていないか（S5 と R4 の細目は写さない決まり）
- [ ] stale handoff 誤受領防止が含まれているか
- [ ] 特定の社内プロダクト名・実在企業/製品名が本文に混入していないか（汎用・匿名の維持）
- [ ] Progressive Disclosure が維持されているか（SKILL.md 本体 500 行未満・出力テンプレート/ルーブリック/hooks/メンテ checklist は supporting files に分離）
- [ ] スキル名に `claude` / `anthropic` が含まれていないか（kebab-case）

## 更新履歴

新しい順。SKILL.md の metadata.version と合わせる。

- 2026-12-07 (1.8.19): 要素 local-propagation の summary・note と hooks-reference.md・step8-step9-output-and-verify.md を、local_propagation.py の rev.6（記録の 1 行は commit 1 つの判断で基準を動かさない・基準より前の commit も後から記録できる・`--source` を繰り返せる・移植しない台帳を除く定数 NOT_PORTABLE・壊れの理由に応じた回復の案内）に合わせた（CR-102 段 2）。files[] は変わらない。
- 2026-12-06 (1.8.18): 由来台帳に要素 doc-hygiene（author-preference。文書の読み手の分類 .claude/doc-audience.json、検査 .claude/hooks/doc_hygiene.py、commit の前の hook .claude/hooks/pre-git-doc-hygiene-gate.sh、CLAUDE.md の KH-0024 の行）を足した。既定で非採用なので template.md と既定の選択は変わらない（CR-111）。
- 2026-12-05 (1.8.17): 由来台帳の claude-md-porting-rule（portable:false）の summary と history に、CLAUDE.md の同じ節の末尾に足した小見出し『他のリポジトリに触れる前の自己確認』（KH-0023）を受け持つことを足した。要素は足さないので、移植先の選択記録（C11）・template.md・--target の試験は変わらない（CR-78 の段 F）。
- 2026-12-05 (1.8.16): skill レビューの Stop hook を、その session が編集した skill に絞った（CR-91 の (d)。review-skill の hook-skill-review-gate.sh が PostToolUse で session の編集を記録する）のに合わせ、selection-flow.md の hook 登録に PostToolUse（`Write|Edit|MultiEdit|NotebookEdit`）を足し、由来台帳の `skill-review-gate-hook` の summary に絞り込みを書き、files[] に gate と hook が読む `skill_review_source.py`・`skill_review_scope.py`・`skill_review_own.py` を足した。
- 2026-12-05 (1.8.15): 由来台帳のキット 4 要素の note に、対象が docs-portal-html で出力先がキットの置き場と同じ時は HTML を写さず page.json を入れて render する扱いを足した（写すと verify が古い生成物と判定するため。CR-106 の docs の整備の決まりの再レビュー）。
- 2026-12-04 (1.8.14): 由来台帳のキット 4 要素（slide-creation-kit・article-html-kit・docs-portal-kit・architecture-doc-kit）の files[]・summary・applies_to・note を、md から移した生成済みの HTML（docs/<キット>.html。正本は docs/pages/<キット>.json）に張り替え、shared-review-conflict-policy の applies_to の path も直した（CR-106。md で移植した対象は再同期の時に HTML に入れ替える）。
- 2026-12-04 (1.8.13): 由来台帳に要素 `skill-minimal-first-development`（official-derived。CR-107・KH-0020。作る前に最小の版と『どうなったら足すか』の合図を決め、既存の物から削る候補を出す skill と、出典つきのカタログ `_shared/best-practices/general/incremental-design.json`）を足した。既定では採用。既に選択記録（`.claude/harness-selection.json`）を持つ移植先は、全要素の網羅の検査（C11）を通すために、`skill-minimal-first-development` を足す（使わない時は `selected: false`）。
- 2026-12-03 (1.8.12): `handoff_lifecycle.py release` に config の `release_untracked`（`archive` / `delete`、既定 `delete`）を足し、追跡中として stage しない handoff を削除でなく `.tmp/archive/handoffs/released/` へ移せるようにした（移植先の戻せる運用を保って今の版を写すため。CR-102。試験 RU1〜RU10・SRC1）。operational-knowhow.md の release の節と hooks-reference.md の config のキーの一覧（`release` と `release_untracked`）を直した
- 2026-12-03 (1.8.11): Step 8 の「記録と検査の script・hook の移植」の箇条を SKILL.md から `step8-step9-output-and-verify.md` の節へ移し、SKILL.md には 1 行の案内を残した。`hooks-reference.md` に local-targets・local-propagation の hook の節（止める条件・timeout・入口の python の選び方・`BASH_ENV` の出力の混入の注意・限界）を足した（CR-102 の登録の前に直すこと F7）。
- 2026-12-02 (1.8.10): 不合格を回数で打ち切る文を、移植の側からなくした（CR-81 の段 3）。Step 7・Step 9・再同期の不合格時は loop_policy を指す共通の 1 行にし、`harness-setup-state.sh` の verify は 3 回目に「中断」と出す分岐をやめた（fail_count は記録と表示だけ）。operational-knowhow.md の「ループ上限」を「進まない時」の項（生成する review.md に写す文の正本。契約の語「進まない兆候」）に替え、図・:308・converged-autonomy の例外 6・template.md の起動時手順 3（「進まない時の扱い」）・rubric 32・step8 の review.md の行をそろえた。由来台帳の `review-cycle-parameters` の summary と target_contract（when_selected に review.md の「進まない兆候」と CLAUDE.md の「進まない時の扱い」、when_unselected に両方の不在）、`issue-lifecycle` の applies_to、`skill-harness-setup-review` の soft_depends_on と note、`shared-review-conflict-policy` の applies_to を直した。試験: `scripts/harness-setup-state.test.sh`（S1・S2・S2b）、`scripts/source-phrases.test.sh`（S9 の (a)〜(f)）、`provenance-check.test.sh` の T85〜T92。**移植済みの対象への影響**: `review-cycle-parameters` を選んだ対象は、review.md と CLAUDE.md に新しい語が無いので `provenance-check.sh --target` が C12 の違反（最大 2 件）で FAIL する。selection-flow.md の再同期で review.md と CLAUDE.md の起動時手順 3 を作り直せば消える。選ばなかった対象は変わらない
- 2026-12-02 (1.8.9): 由来台帳に `local-propagation` を足した（CR-102・KH-0021）。移植できる要素を変えた commit を local-targets の各対象へ反映したかを記録し（`.claude/hooks/local_propagation.py`）、Stop の hook が記録の無い終了を止め、SessionStart の hook が未反映を知らせる。depends_on は local-targets。
- 2026-12-01 (1.8.8): 由来台帳の `local-targets` を v4 に合わせた（CR-74）。照合の主体を git の pre-push の hook に移し、入口 `.claude/hooks/git-pre-push-local-targets.sh` を files[] と target_contract（when_selected・when_unselected）に足した。Step 8 に、git の hook の入れ方（`local_targets.py ensure`、`core.hooksPath` がある時はその pre-push から入口を呼ぶ）と `hook-status` の確かめ方を足し、PreToolUse の timeout を 60 にした。`local-targets` を選んだ移植先は、再同期で入口の file が増え、契約の検査（C11 の後の target_contract）で入口の有無を見られる。
- 2026-11-30 (1.8.7): 由来台帳の `shared-review-conflict-policy` の applies_to に段 2 で共通の 1 行を置いた skill と docs/slide-creation-kit.md を足し、`slide-creation-kit`・`domain-skills-group`・`skill-source-verification-scan`・`issue-lifecycle` に soft_depends_on（shared-review-conflict-policy）と参照の 1 文の note を足した（CR-81 の段 2）。移植済みの対象は、再同期で slide 系・thumbnail-generation・source-verification-scan・issue-lifecycle-tracking の回数の上限が無くなり、docs/slide-creation-kit.md の貼る断片も変わる。
- 2026-11-29 (1.8.6): 由来台帳の `shared-review-conflict-policy` の applies_to に single-session-tdd と review-gate の共通の 1 行を足し、`skill-single-session-tdd` に soft_depends_on（shared-review-conflict-policy）と参照の 1 文の note を足した（CR-81 の段 1。不合格の後の進め方を、回数でなく収束の兆候で決める共通の規則にした）。
- 2026-11-29 (1.8.5): 由来台帳に要素 `docs-portal-kit`（author-preference。CR-79。docs を入口の index.html とタブのページと用語解説として JSON から作る skill `docs-portal-html` と `docs/docs-portal-kit.md`）を足した。既定では非採用。既に選択記録（`.claude/harness-selection.json`）を持つ移植先は、全要素の網羅の検査（C11）を通すために、`docs-portal-kit` を `selected: false`（使う時は true）で足す。1.8.4 の `local-targets` と合わせて 2 要素を足す。
- 2026-11-28 (1.8.4): 由来台帳に要素 `local-targets`（author-preference。CR-74・KH-0013。端末ローカルの監査・テスト対象を gitignore した `.claude/local-targets.json` に置き、commit・push の前に対象名を止める hook 2 本と CLI `local_targets.py`）を足し、Step 8 にコピーと settings.json への登録の手順を足した。既に選択記録を持つ移植先は、C11 の全要素の網羅で落ちるので、選択記録に `local-targets` を足す（既定は非採用）
- 2026-11-28 (1.8.3): 由来台帳に要素 `shared-tool-and-description-rules`（official-derived。CR-68。skill・tool の数と description の規則と、一覧全体の検査の重さ）を足し、skill-skills-audit の depends_on に入れた。review-skill の low の指摘を受けて、使わない時（新しく作る時と、Step 8 で写す時の違い）、対象の記載が無い依頼の使用例、Step 8 で書き換える hook と script の確かめ方（Step 9 の `--target`）をそろえた
- 2026-11-28 (1.8.2): 由来台帳に要素 `shared-review-conflict-policy`（author-preference。CR-70。審査の矛盾の型と例外の作り方の共通の参照 `_shared/review-conflict-policy.json`）を足し、skill-review-gate・skill-skills-audit・skill-harness-compliance-audit・review-commands の soft_depends_on と note に足した。review-skill の指摘を受けて、本文に「起動と副作用」（自動起動のままにする理由と、書き込み前の一覧の提示・確認・非対話の時の退避）を足し、このリポジトリ自身の CLAUDE.md の生成で Step 0 と Step 9 を行わないことをそろえ、Step 9 に verify の呼び出しを書き、更新履歴を maintainer-checklist.md へ移した。台帳の updated を 2026-11-28 にした。既に選択記録を持つ移植先は、C11 の全要素の網羅で新しい要素が欠けると FAIL するので、selection-flow.md の再同期で採否を記録し直す。Step 0〜6 の生成物（選択記録を含む）を下書き dir（`<作業の置き場>/setup-draft/`）に作り、Step 7 は下書きを読み、Step 8 で確認の後に対象へ写す順にそろえた（step7・step8・selection-flow の記述も合わせた）
- 2026-11-25 (1.8.1): 由来台帳に要素 `architecture-doc-kit`（domain-prompt。CR-63。skill `architecture-diagram-docs` と `docs/architecture-doc-kit.md`）を足した。既に選択記録を持つ移植先は、C11 の全要素の網羅でこの要素が欠けると FAIL するので、selection-flow.md の再同期で採否を記録し直す
- 2026-11-20 (1.8.0): 由来台帳に要素 `session-ledger`（author-preference。CR-60）を足した。利用者の指示を session ごとの台帳 `.tmp/session-ledger/<session_id>.json` に hook で全件・原文のまま記録し、振り分け・完了の前の確認（Stop hook）・session の区切りの close で、使い終わった一時ファイルと台帳を消す。script `scripts/session_ledger.py`（試験 60 件）と hook 5 本（試験 16 件）、hooks-reference.md の節、Step 8 の持ち込み方、`--target` の試験 T81〜T84 を足した。`handoff_lifecycle.py release` は、close した issue の handoff を archive へ退避せず削除するようにした（試験 H1・H1b・H4・H4c の期待値を変更）。既に選択記録を持つ移植先は、C11 の全要素の網羅でこの要素が欠けると FAIL するので、selection-flow.md の再同期で採否を記録し直す
- 2026-11-12 (1.7.0): 由来台帳に要素 `skill-test-first-development`（official-derived。要件台帳とテストを先に書く基本サイクル、CR-56）と `claude-md-requirements-midwork-capture`（author-preference。作業中に届いた要望を台帳へ足す CLAUDE.md の 1 節）を足し、template.md に「## 作業中に届いた要望」節、`--target` の試験 T77〜T80 を足した。`review-cycle-parameters` から「TDD test-first」を外した（operational-knowhow・rubric 32・maintainer-checklist・step8 も）。既に選択記録を持つ移植先は、C11 の全要素の網羅でこの 2 要素が欠けると FAIL するので、selection-flow.md の再同期で 2 要素の採否を記録し直す。あわせて、script・台帳・hook の移植の段落を Step 9 から Step 8 に移した（Step 9 の `--target` がそれらの在ることを確かめるため、検証の前に置く）
- 2026-11-12 (1.6.3): 由来台帳の要素 `slide-creation-kit` に `sns-square-slides`（SNS 投稿用の正方形スライド 4 枚）を登録し、`summary` と `note` に役割と移植済みの対象への影響を書いた。台帳の `updated` を 2026-11-12 にした。新しい要素は足していない（足すと既に選択記録を持つ移植先が C11 の全要素の網羅で落ちるため）
- 2026-11-12 (1.6.2): handoff を書く前に discovery-log の queued を止める PreToolUse hook（`.claude/hooks/pre-handoff-discovery-gate.sh`）を hooks-reference.md と由来台帳の `claude-md-response-rules` に足し、Step 8 の hook の持ち込み方を hook ごとの箇条（条件・matcher・書き換える変数）に分けた。前提の表に skill の外の hook と `issue_tracker.py` への依存を足した
- 2026-11-12 (1.6.1): 由来台帳の要素 `issue-tracker` の summary に、棚卸しの `triage`（issue-lifecycle-tracking 1.5.0）を足した。台帳の `updated` を 2026-11-12 にした
- 2026-11-11 (1.6.0): `handoff_lifecycle.py` に、閉じた issue の handoff を片付ける `release --issue`（候補は issue の handoff 欄と frontmatter の `issue:` の一致だけ。別 repo のパス・参照されているもの・作業中・受領済みは残し、`git_tracked` なら削除を stage、それ以外は `.tmp/archive/handoffs/released/` へ移す。closed の名前は `.claude/issue-tracker.json` か config の `release.closed_dirs`）、Stop hook 用の `remind --received-since`、frontmatter の `issue:` 欄の警告と「issue 未記載」の表示を足した。参照の検査は、退避の候補がある時だけ候補の名前に絞って行うようにした（大きな repo で remind が時間切れになる問題への対応。試験 H1〜H7・V18）。`hook-session-start-setup.sh` が session の開始時刻を `.tmp/session-start/` に書く。ノウハウの台帳の検査 `scripts/knowhow_check.py`（形 `scripts/knowhow.schema.json`、試験 `scripts/test_knowhow_check.py`）を追加し、由来台帳に要素 `issue-tracker`・`knowhow-ledger`・`claude-md-user-request-rule`（いずれも author-preference）を足した。operational-knowhow.md に起票前の関連 issue の確認とノウハウの台帳の節、KH のアンカーを足し、hooks-reference.md に Stop と commit 前の 2 hook を足した
- 2026-11-11 (1.5.0): `handoff_lifecycle.py` に repo ごとの config（`.claude/handoff-lifecycle.json`。相対パスは `.claude/` の親が基準）、issue から参照されている handoff の除外（`--keep-referenced`。語を集合で引く方式で、remind は 10 秒で打ち切る）、`work_status: in_progress` の除外、sweep のロック、worktree の中で通知しない `--only-main-worktree`、git で追跡している handoff を rename / 削除として stage する `git_tracked` を足した（試験 V1〜V17）。レビューの指摘で、日本語が直に続く参照の照合、ロックを取ってから一覧を作る、案内文のパスの引用と CLI 指定の併記、receive の `--config`、`handoff-remind.sh` が config を渡すことを足した（試験 W1〜W7・H4）
- 2026-11-11 (1.4.1): 未受領で 30 日を超えた handoff は、SessionStart の通知を見たエージェントが確認なしで `sweep --apply` で archive へ退避する標準動作にした。`sweep --days` の既定を 90 から 30 にし、remind の案内を `sweep --apply` に変えた（試験 U16・U24・U29）
- 2026-11-11 (1.4.0): handoff の受領を台帳（`.tmp/handoff-ledger.json`）に記録し、使い終わったら消す script `scripts/handoff_lifecycle.py`（receive / done / remind / sweep。試験 `scripts/test_handoff_lifecycle.py`）と SessionStart の通知 `scripts/handoff-remind.sh`（試験 `scripts/handoff-remind.test.sh`）を追加した。受領は利用者が貼った・指定したものだけを確認なしで行い、作業の完了時に `done` で削除する。rubric 10・template・maintainer-checklist・hooks-reference の「次 handoff 作成まで保持」「作業中マーカー」の記述をこの方式にそろえ、Step 8 の handoff 保存を session-boundary の判定に従う形にした
- 2026-11-11 (1.3.0): 由来台帳に要素 `session-boundary-policy`（official-derived、`.claude/session-boundary.json`。セッションの区切りと引継ぎメモの判定表、`soft_depends_on: handoff-management`）を追加し、`--target` の試験 T65〜T68 を足した。台帳の `updated` を 2026-11-11 にした
- 2026-11-10 (1.2.0): 由来台帳に要素 `article-html-kit`（記事 HTML キット）と、モデル選択の 2 要素 `model-selection-policy`（official-derived、`.claude/model-selection.json`）・`model-selection-operator-defaults`（author-preference、`.claude/model-selection.operator.json`）を追加し、`--target` の試験 T60〜T64 を足した。未登録だった `progress-report-format` を `domain-skills-group` に登録した。要素 `skill-three-agent-tdd-workflow` の重複していた `note` キーを 1 つにまとめた
- 2026-11-05: 由来台帳 `provenance.json` に要素 `slide-creation-kit`（スライド系 3 skill と `docs/slide-creation-kit.md`）を追加し、スライド系 2 skill を `domain-skills-group` から移した。description に代表的な依頼の言い回しを足した。最終報告の見出しと順序を固定し、既存 CLAUDE.md がある対象の使用例を足した。未登録だった `select-slop-viewpoints` を `domain-skills-group` に登録した。台帳の 1 要素の説明文から、特定組織の記事名を一般的な表現に置き換えた
- 2026-09-01: when_to_use を「対象が明示された別プロジェクトのセットアップ依頼」へ拡張
- 1.1.0: 本文を supporting files へ分離（公式取得先・索引・Step 7〜9 の詳細）、前提節（repo 固有の依存と代替）を追加
