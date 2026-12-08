# review-gate の観点の変更の記録

- 2026-09-11 weight を動かした記録: テスト設計の審査を入れるため design に `test_strategy`(10)・test に `red_evidence`(10) を新設し、その分 design の simplicity・testability と test の coverage_normal・independence を各 10→5 に下げた(合計100を維持)。
- 2026-11-29（1.4）: implementation.json に service と local-cli の profile を足した（local-cli は security の代わりに trust_boundary と severity_rule）。design.json の cli_contract_env に脅威の範囲の check を足した。再レビューの範囲を写しの diff で決める手順と、3 回続けて FAIL した時の見直しを足した（CR-81）。
- 2026-11-29（1.5）: 手順 3 の前進の例外（重大な指摘の無い FAIL を処置して進む・FAIL-ADVANCED）と、回数をきっかけにする見直し（3 回続けて FAIL・2 回目の FAIL の時点）を除き、不合格の後の進め方を共通の規則（loop_policy）を指す 1 行にした（CR-81 の段 1）。
- 2026-12-02（1.6）: implementation.json の tdd_evidence と test.json の red_evidence に、振る舞いの欠陥の直しの check を 1 つずつ足した（直しを書く前に再現の試験で Red を取る・直しを入れた後で戻して取った失敗は数えない・振る舞いを変えない直しには再現の試験を求めない・区分を diff と突き合わせる。weight と must_pass は変えていない）。check の定義の文は test-first-development の「欠陥を直す時（レビューの指摘・不具合）」の写しで、直す時は両方をそろえる（CR-81 の段 2b）。
- 2026-12-09（1.7）: implementation.json の code_quality に、変更の最小性の check を 1 つ足した（推測で足した機能・使われない口・1 か所だけの抽象を、要る理由と照らす。根拠は incremental-design の 5 つの ID。weight と must_pass は変えていない）。同じ文を review-changes と review-implementation の評価基準にも入れたので、直す時は 3 か所をそろえる（CR-157）。
