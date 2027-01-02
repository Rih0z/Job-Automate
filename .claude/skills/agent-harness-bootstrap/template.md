# 出力テンプレート（CLAUDE.md 本体・rules 分離・条文方式）

生成手順 Step 4 で使う。project 固有値を埋める。該当しないセクションは削除可（削除理由を明示する）。**ルール一覧の「含む条」は生成プロジェクト自身の条番号を埋める**（条文に通し番号を振り、ファイル間で重複させないという手法の適用であって、他プロジェクトの固有番号を転記するものではない）。

**`<!-- id: ... -->` マーカー**: 各ブロックに `provenance.json` の要素 id を付けている。Step 0 で `selected: false` になった要素のブロックは**削除**し、残すブロックからもマーカー自体は削除する（生成 CLAUDE.md にマーカーを残さない）。マーカーが複数 id を持つ行は、非選択 id に対応する断片だけを削る。断片と id の対応:

| 行 | 断片 | 要素 id | 非選択時の扱い |
|---|---|---|---|
| 起動時手順 3 | 「作業 → 自検証 → 他者レビュー（別エージェント）」 | separate-agent-review-cycle | 「作業 → 自検証」のみ残す |
| 起動時手順 3 | 「CLAUDE.md / skills 更新時は公式準拠を WebFetch ベースでレビュー」 | official-adversarial-review | （official・常に残る） |
| 起動時手順 3 | 「90 点合格。不合格は直して再レビュー（直しが進まない時の扱いは `.claude/rules/review.md`）」 | review-cycle-parameters | 削除し「不合格なら修正して再レビュー」のみ残す |
| 起動時手順 4 | 「handoff は user 明示指示でのみ受領…stale…受領後は役割のみ実施」 | handoff-management | 行ごと削除（session-restore-hook / 4 軸 recheck も handoff に依存） |
| 起動時手順 4 | 「hook が提示するポインタ」 | session-restore-hook | 「`.tmp/handoffs/` を自分で ls して」に置換 |
| 起動時手順 4 | 「並走 4 軸 verdict」 | concurrent-agent-4-axis-recheck | 語句を削除 |
| 起動時手順 5 | 「`issues/open\|processing/[ID].md` 冒頭に…」「`issue-[ID]-`」 | issue-lifecycle | 命名を `[YYYY-MM-DD]-[識別単語].md` に、issue 連携の句を削除 |
| ルール一覧 | `governance.md` 行 | governance-multi-aspect | 行を削除し、代わりに official 由来の「新しい○○を追加する手順」（rubric 18）を CLAUDE.md 本体に 2〜3 行の節として残す |
| サイズ運用 | 「概ね 100 行を剪定検討の目安」 | size-guideline-100-lines | 「公式目標は 1 ファイル [開始時に取得した現行の目標の行数]（memory docs の Size 記述。[取得日 YYYY-MM-DD] 時点）。新項目は rules / docs / skills に振り分ける」のみ残す |

````markdown
# CLAUDE.md - [プロジェクト名]

> [一行サマリ]

<!-- id: orchestrator-first-principle -->
## 第一原則: 利用者と話す session は全体の指揮に徹する

利用者と話す session（起点）は全体のオーケストレーターで、主な仕事は計画（長期計画。無ければ、課題の一覧か取り組む順番の記録）の更新である。実作業（調査・設計・実装・試験・文書や決まりの文の直し）は、小さくても急ぎでも自分でせず、難しさに応じて選んだモデルのエージェントに必ず任せ、モデルを Agent の `model` 引数で渡す。モデルを選ぶ決まりがこのプロジェクトにあればそれに従う。無ければ、手順と終わりの条件が決まっている作業は軽いモデル、判断が残る作業は既定のモデル、それで解けない作業は一段上のモデルにする。これは絶対の決まりとする。

- 起点が自分でするのは、利用者への返事と問い、依頼の受け付け・優先順位付け・振り分け、計画や引継ぎなどの記録の更新、任せた結果を実物で確かめることだけ。例外は、利用者が起点に自分で進めるよう言った時と、`Agent` ツールが無い環境。
- 同じファイルを変える作業を、同時に別のエージェントへ任せない。
- 任されたエージェント（審査役を含む）にはこの節を当てない。渡された 1 件を、丸ごと渡し直さず自分で進める。ほかの節の直し方・工程・審査の手順は、作業を受け持つエージェントの手順として読む。

## 起動時手順

<!-- id: docs-read-declaration -->
1. 関連 docs 読込宣言: 該当 docs を最低 1 つ Read し「完全パス + 1 文要約 + タスク関連性 1 文」を**宣言の最初と最後の両方**に出力する（最初 = 根拠表明、最後 = 実際に踏まえた証跡）
<!-- id: lazy-rule-declaration -->
2. 条文宣言（lazy load 運用）: タスク該当ルール（下表）のみ宣言してから着手する。**全条一括宣言は不要**
<!-- id: separate-agent-review-cycle / official-adversarial-review / review-cycle-parameters -->
3. 作業 → 自検証 → 他者レビュー（別エージェント）を作業節目で実施する。CLAUDE.md / skills 更新時は公式準拠を WebFetch ベースでレビュー（skills → レビュー用 skill で 90 点合格。不合格は直して再レビュー（直しが進まない時の扱いは `.claude/rules/review.md`））
<!-- id: handoff-management / session-restore-hook / concurrent-agent-4-axis-recheck -->
4. session 開始時（新規 chat / `/clear` 直後）: handoff は **user 明示指示でのみ受領**（最新を自動 Read しない）。hook が提示するポインタ + 並走 4 軸 verdict を見て、user が再開対象を選んだら**その 1 件のみ本文 Read**（user が貼った・指定したものは確認なしで受領）（stale = 7 日以上前 / 完了済 / 次 session 不要 は選ばない）。受領後は役割のみ実施・scope creep を避ける
<!-- id: handoff-management / issue-lifecycle -->
5. handoff 規約: ファイル名 `[YYYY-MM-DD]-issue-[ID]-[識別単語].md`、受領は `.claude/scripts/handoff_lifecycle.py receive` で記録し作業の完了時に `done` で削除、未受領で 30 日を超えたものは確認なしで `sweep --apply` で archive へ退避、`issues/open|processing/[ID].md` 冒頭に進行中 handoff の完全パス記載、本文は固定の 8 見出し（目的 / 現在の状態 / 得られた成果と証拠 / 作業したファイル / データ・証跡の置き場 / 決めたこと・理由・試して駄目だったこと / 次の一手と完了条件 / 注意点）と過不足の基準で書く（詳細 `issue-workflow.md`）

<!-- id: claude-md-tdd-order -->
## 実装の工程順序

コードを書く・直す作業は 設計 → テスト設計 → テスト実装(Red) → 実装(Green→Refactor) の順で行い、各工程を別エージェントのレビューで終える（設計とテスト設計は 1 回のゲートでまとめて審査する。Red を確認していないテストは後付け扱い・自己レビューで通過扱いにしない）。手順の本体は TDD ワークフロー / レビューゲートの skill を参照。

<!-- id: claude-md-requirements-midwork-capture -->
## 作業中に届いた要望

開発対象（アプリ・ライブラリ・スクリプト）の機能・改善の要望を作業中に受けたら、作業を続ける前に test-first-development の要件台帳へ原文のまま add する（台帳の既定は docs/requirements.json）。harness や運用の決まりへの要望はこの台帳に入れない。

<!-- id: rules-split-progressive-disclosure -->
## ルール一覧

frontmatter に `paths:` の無い rules（`meta.md` / `code-quality.md` / `test-verify.md`）は起動時に自動で常時 load される（`@import` は不要。書くと同じ内容を二重に指定するだけになる）。`paths:` 付きの rules は、一致するファイルに Claude が Read・Write・Edit を使った時に load される（公式仕様。シェルでの書き換えでは load されない）:

| タスク種別 | rules | 含む条 |
|-----------|-------|-------|
| コード/ファイル変更 | `code-quality.md` (常時) | [該当条] |
| テスト/Issue close | `test-verify.md` (常時) | [該当条] |
<!-- id: issue-lifecycle / handoff-management -->
| Issue/.tmp 作業 | `issue-workflow.md` (path-scope) | [該当条] |
<!-- id: separate-agent-review-cycle -->
| commit 直前/作業節目 | `review.md` (path-scope) | [該当条] |
<!-- id: governance-multi-aspect -->
| CLAUDE.md/.claude 編集 | `governance.md` (path-scope) | [該当条] |

<!-- id: execution-routing / docs-management / agent-design-crash-resilient-manifest / agent-design-metadata-preserving-handoff / agent-design-tool-scope-limit -->
（採用時の追加は load 戦略で扱いが異なる。**`execution-routing.md` を採用した場合**: frontmatter に `paths:` を書かずに生成し（= 常時 load）、ルール一覧テーブルに「(常時)」として行を追加する（`paths:` を付けると「テーブル上は常時 load と書いてあるが実際は該当ファイルを読むまで読み込まれない」状態になる）。**`docs-management.md` / `agent-design.md` を採用した場合**: `paths:` 付きで生成し、テーブルに「(path-scope)」として行を追加する。）

<!-- id: official-claude-md-core -->
## ルート構成

`[entry]` / `[dir1]/` / `[dir2]/` / 一時: `.tmp/` `.history/`（gitignore 推奨）/ 移植元 clone: `[clone を置いた名前。例 .setup-automate]/`（gitignore・再同期用。対象の外に置いた時は書かない）。git 完全追跡の例外: [明記。`handoff-management` を選び、引継ぎ資料を追跡する時は `.tmp/handoffs/`]

<!-- id: size-guideline-100-lines / governance-multi-aspect -->
## サイズ運用

公式目標は 1 ファイル [開始時に取得した現行の目標の行数]（memory docs の Size 記述。[取得日 YYYY-MM-DD] 時点）。本プロジェクトは概ね 100 行を剪定検討の目安とする。新項目は rules / docs / skills / .tmp に振り分け、CLAUDE.md 直接記入は避ける（詳細 `.claude/rules/governance.md`）。

セットアップ: [quick_start](docs/...) / 検証: [...](docs/...) / ロードマップ: [...](docs/...)

---
*[行数] 行 / [KB] KB*
````
