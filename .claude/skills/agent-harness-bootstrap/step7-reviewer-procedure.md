# Step 7: レビュアの実施事項と受け渡し

SKILL.md の Step 7 から分離。別エージェントに渡す前に参照する。

## 目次

- レビュアが必ず実施すること
- レビュアーへの入力
- 合格基準
- 不合格時

---

レビュアが必ず実施すること（= review skill が内包する評価手順）:

1. `WebFetch` で渡された公式原則の節を取得する。旧配布で項目別ファイルが無い場合は [Best practices](https://code.claude.com/docs/en/best-practices) と [Memory](https://code.claude.com/docs/en/memory) を取得する。hook または settings が対象の場合は対応する公式リファレンスも取得する。冒頭に取得日時と出典を出力する
2. 公式 Include/Exclude / 行の要否判定基準 / 配置場所 / `@import` / rules の frontmatter と load タイミング / emphasis に対し 1 項目ずつ Y/N 評価
3. 採用した rules ファイルが下書き dir に実在するか・条番号が通し管理されているかを Read で確認
4. 公式該当箇所と生成 CLAUDE.md 該当行を並べて示す
5. 不合格の理由にするのは、正しさ（correctness）と明示された要件（公式項目・ルーブリック・選択記録）に関わる欠落だけにする。それ以外の気づきは「任意」と分けて書き、合否に数えない

レビュアーにはレビュー対象、選択記録、ルーブリック、該当する原則ファイルの絶対パスを渡す。対象プロジェクトに CLAUDE.md レビュー用の skill があればそのパスも渡す。レビュアーは非選択要素を opt-out として扱い、非選択要素が生成物に混入した場合は N と判定する。会話履歴・生成過程・対象の本文は渡さない。旧配布では公式 URL と上記の実施事項を直接渡す。

合格基準は公式項目とルーブリックの全項目が Y（`rubric.md` 冒頭の規則で Y と同じに扱う項目を含む）で、公式根拠が原則 ID、節 URL、対象行に紐づいていること。旧配布で項目 ID が無い場合は URL と対象行を記録する。WebFetch を試みていない場合は再依頼する。取得失敗時は `SKILL.md` の鮮度条件に従う。

項目別カタログがある場合は移植元ルートで `python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/anthropic-principles --resolve --kind claude-md` を実行する。rules を生成した場合は `--kind rules`、hook を生成した場合は `--kind hooks`、settings を変更した場合は `--kind settings` で、kind ごとに別々に実行して結果を合わせる（`--kind` は値を 1 つしか取らず、1 回の実行に並べると後の値だけが残る）。解決できない場合は判定を保留する。

不合格時: 不合格の後の進め方は、共通の規則（`.claude/skills/_shared/review-conflict-policy.json` の loop_policy）に従う（このファイルが無い環境では、不合格なら修正して再レビューする。回数で止めない）。loop_policy の R5 で利用者に聞く時（(3) に当たる時と、見直しの decision が人の判断に当たる時）に、対象で `issue-lifecycle` が選択済みなら `issues/open/[YYYY-MM-DD]-claude-md-generation.md` に起票し、非選択なら起票せず報告のみ（非選択要素のディレクトリを本スキル自身が作らない）。
