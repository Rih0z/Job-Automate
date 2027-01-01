# 本スキル独自の運用ノウハウ（詳細）

SKILL.md 本体「本スキル独自の運用ノウハウ」の索引から参照する supporting file。公式には記述がない本スキルの設計判断であり、プロジェクトに合わせて緩めてよい。各項目は「何をするか」を主体に記す。

各項目冒頭の `> provenance:` 行は、その項目が **公式原則の具体化（official-derived）** か **著者の運用嗜好（author-preference）** かと、`provenance.json` の要素 id を示す。author-preference の項目は、別プロジェクトへ適用する時 Step 0（`selection-flow.md`）でユーザーが明示的に選んだ場合のみ生成する（デフォルト非採用）。由来の SoT は `provenance.json`、本ファイルの行は参照用の写しで、整合は `scripts/provenance-check.sh`（C10）が機械検査する。

## 目次

- [規模に応じたスケール調整](#独自運用-規模に応じたスケール調整過剰生成を避ける)
- [サイズの目安](#独自運用-サイズの目安参考値硬性基準ではない)
- [標準セット（rules の load 戦略を含む）](#独自構造-標準セットフル装備規模に応じて間引く)
- [実行主体・モデル格の振り分け規約](#独自運用-実行主体モデル格の振り分け規約execution-routingmd)
- [関連 docs 読込宣言](#独自運用-関連-docs-読込宣言) / [条文宣言の lazy load 運用](#独自運用-条文宣言の-lazy-load-運用)
- [governance.md の項目群](#独自運用-governancemd-の項目群) / [ハーネス実質再監査ロードマップ](#独自運用-ハーネス実質再監査ロードマップ該当時のみ)
- [handoff 受領](#独自運用-handoff-受領user-明示指示駆動本文は自動-read-しない) / [並走 agent 痕跡 4 軸 recheck](#独自運用-並走-agent-痕跡-4-軸-recheck並走衝突防止)
- [issue ライフサイクル管理](#独自運用-issue-ライフサイクル管理open--processing--closed)
- [PC 再起動・session 復元の自動化](#独自運用-pc-再起動session-復元の自動化) / [handoff 管理](#独自運用-handoff-管理命名保持issue-連携)
- [起票前の関連 issue の確認と「関連:」欄](#独自運用-起票前の関連-issue-の確認と関連欄) / [ノウハウの台帳（knowhow.json）](#独自運用-ノウハウの台帳knowhowjson)
- [規約の hooks 化判断](#独自運用-規約の-hooks-化判断advisory--deterministic-昇格) / [自作 skill / MCP ツールの品質基準の継承](#独自運用-自作-skill--mcp-ツールの品質基準の継承該当時のみ)
- [別エージェントレビューサイクル](#独自運用-別エージェントレビューサイクル) / [収束型自律前進](#独自運用-収束型自律前進採用時のみオプション)
- [成果物の生成主体明示](#独自運用-成果物の生成主体明示誤認防止) / [マルチエージェント / subagent 設計原則](#独自運用-マルチエージェント--subagent-設計原則該当時のみ) / [変更履歴運用](#独自運用-変更履歴運用該当時のみ)

### 独自運用: 規模に応じたスケール調整（過剰生成を避ける）

> provenance: official-derived · id: scale-adjustment

本スキルの構造は「フル装備」の上限像である。Step 0 で由来別の選択を確定した後、**選択済み要素の範囲内で**以下のスケールダウン判断を明示的に行う（消したら Claude がミスする / 規律が失われる要素だけを残す。落とした要素は `harness-selection.json` に `decided_by: "scale"` で記録する。`official` の要素は落とさない。C11 が `selected: false` を違反にする）:

- **rules ファイルは、該当する条文が実際に存在するものだけ生成する**（条文ゼロのファイルを空作成しない。後で必要になったら追加する）
- **hooks は「確実に毎回実行したい規律」が実在する時だけ導入する**（単発・並走なしの個人開発では SessionStart hook や並走痕跡検出は不要）
- **オプションファイル（`docs-management.md` / `execution-routing.md`）は採用判定に通ったものだけ生成する**

標準セットは**上限（あり得る最大構成）**であって**必須の下限ではない**。

### 独自運用: サイズの目安（参考値・硬性基準ではない）

> provenance: author-preference · id: size-guideline-100-lines / always-load-5kb-cap

| レベル | 対象 | 目安 | 対応 |
|------|------|------|------|
| 公式目標 | CLAUDE.md 本体 | memory docs の Size 記述の行数（生成・レビューの開始時に取得した値を使い、ここには写さない） | 超えたら rules / skills への分割を検討（出力拒否の閾値ではない） |
| 剪定検討 | CLAUDE.md 本体 | 概ね 100 行 / 10KB を超え始めたら | 「削除したら Claude が間違えるか」の基準で再評価。挙動が変わらないルールが埋もれていないか観察 |
| 分割推奨 | CLAUDE.md 本体 | Claude が指示を無視し始める兆候が出たら | rules / skills / docs へ分割 |
| 常時 load rules 個別 cap | `paths:` の無い（常時 load される）rules 個別 | **5KB soft cap**（独自強化） | cap 超過時は条文を path-scope rules に逃がすか、長文条文を docs/ に分離してリンク化 |

判定は数値より「公式 *"rules getting lost in the noise"* 兆候の有無」を主基準にする。閾値を設定する場合は「早期気付き warning + 構造見直し fail の二段構え」が汎用的に有効（数値は硬性化しない）。

### 独自構造: 標準セット（フル装備・規模に応じて間引く）

> provenance: official-derived · id: rules-split-progressive-disclosure（execution-routing / docs-management の採用判定は各 id 参照）

CLAUDE.md は単体ではなく次のセットで構成しうる（あり得る最大構成・不要要素は落とす）:

| セット | 役割 | 採用の目安 |
|---|---|---|
| `CLAUDE.md` 本体 | インデックス + 起動時必須手順 + ルール参照テーブル + ルート構成 + 末尾入口リンク | 常に生成 |
| `.claude/rules/*.md`（コア） | 規約本文（条文方式・通し番号管理） | 該当条文が存在するものだけ生成 |
| `.claude/settings.json` の `hooks` | advisory ルールの deterministic 化 | 「毎回確実に実行したい規律」がある時のみ |
| `.claude/scripts/hook-*` | hooks 本体スクリプト（OS に応じ PowerShell / bash） | hooks を採用する時のみ |

コア rules ファイルとオプションファイルの内訳:

| ファイル | 役割 | 要素 id（選択依存 = author-preference のみで構成） | load 戦略 |
|---|---|---|---|
| `meta.md` | 条番号インデックス・load 戦略（下記） | rules-split-progressive-disclosure（5KB cap は always-load-5kb-cap） | 常時 load |
| `code-quality.md` | コード変更時の規約 | rules-split-progressive-disclosure / generic-discipline-menu | `paths:` 無しで常時 load |
| `test-verify.md` | テスト・自検証規約 | rules-split-progressive-disclosure / close-verification-4-steps / artifact-generator-attribution / numeric-target-single-sot | `paths:` 無しで常時 load |
| `issue-workflow.md`（**選択依存**） | Issue 起票・handoff・`/clear` | issue-lifecycle / handoff-management / concurrent-agent-4-axis-recheck | `paths:` で path-scope |
| `review.md` | 別エージェントレビュー規約 | separate-agent-review-cycle / official-adversarial-review / official-skills-core / review-cycle-parameters | `paths:` で path-scope |
| `governance.md`（**選択依存**） | 肥大化防止・新項目追加規約 | governance-multi-aspect | `paths:` で path-scope |
| `execution-routing.md`（**選択依存**） | タスクをどの実行主体・モデル格に振るかの規約 | execution-routing | `paths:` 無しで常時 load |
| `docs-management.md`（**選択依存**） | docs 配置 mapping / 新 docs 配置 flow / 全 section README 必須化 + 同期更新義務 / 過時マーカー強制 | docs-management | `paths:` で path-scope |

**`execution-routing.md` 採用判定**: 複数の実行主体（人手 / 複数 AI エージェント / 異なるモデル格）に振り分ける運用があるプロジェクトで採用する。単一実行主体の小規模プロジェクトは不要。

**`docs-management.md` 採用判定**: `docs/` 配下に **複数 section（概ね 5 以上）**があり、複数箇所で同じ section リストを SoT として保持するプロジェクトでのみ採用する。単一 `docs/README.md` で完結する小規模は不要。

rules の load 戦略（公式 memory docs の仕様）: frontmatter に `paths:` の無い rules は起動時に常時 load される（`@import` で二重に指定しない）。`paths:` 付き rules は、一致するファイルに Claude が **Read・Write・Edit を使った時**に load される（1 つのファイルへの `cat`・`head` など、読み取りに数える Bash も含む）。`sed -i` などシェルの命令での書き換えでは load されない。これは不具合ではなく仕様なので、シェルでの書き換えにも効かせたい条文は `paths:` 無しの常時 load 側に置く。frontmatter で読まれるのは `paths` だけ（`name` / `description` は無視される）。`/compact` 後にディスクから再注入されるのはルート CLAUDE.md で、path-scope rules は該当ファイルを次に使うまで戻らない。生成 rules の `meta.md` にこの load 戦略を明記する。

### 独自運用: 実行主体・モデル格の振り分け規約（`execution-routing.md`）

> provenance: author-preference · id: execution-routing

複数の実行主体・モデル格を使い分けるプロジェクトでは、採用時に以下の骨子を条文化する（命名・段階数は実態に合わせる）:

- **司令塔の役割定義**: (1) 方針決定・複数案比較・設定変更・成果物統合は司令塔が直轄、(2) 実行作業は分解して下位主体へ委任、(3) 委任成果物は必ず司令塔が確認してから統合、の 3 責務を明記する
- **振り分け表**: 「定型・低難度 → 低コスト実行主体」「高難度実行 → 高コスト実行主体」「方針・統合 → 司令塔自身」を、実際に使う主体名で表にする
- **高コスト主体の抑制**: 単純編集・要約・定型変換・初期ドラフト・既存ルール準拠作業に高コスト主体を使わない。高コスト委任時は dispatch に「なぜ低コストでは不十分か / 範囲 / 期待成果物 / 完了条件 / 司令塔の最終確認観点」を明示させる（証跡化）
- **escalation protocol**: 委任先が設計変更・セキュリティ・複数ファイル間矛盾・影響拡大に遭遇したら作業を止めて司令塔へ返す。契約（目的 / 範囲 / 完了条件）が欠落した dispatch を受けた主体は作業せず「契約不備」だけを返す
- **default**: 迷ったら低コスト主体を先に試し、行き詰まった時のみ上位へ escalation する

「全部直轄」「全部高コスト主体」判定は本規約の趣旨（コスト最適化）に反するため gameability 防壁として禁止する。

### 独自運用: 関連 docs 読込宣言

> provenance: author-preference · id: docs-read-declaration

Claude はタスク開始時に関連 docs を最低 1 つ読み、**宣言の最初と最後の両方**に **完全パス + 1 文要約 + タスク関連性 1 文** を出力する。最初 = 「何の根拠で動くか」、最後 = 「実際に何を踏まえたか」の証跡二重化。片方だけだと「宣言はしたが読んでいない / 途中で逸脱した」ケースを検出できない。

### 独自運用: 条文宣言の lazy load 運用

> provenance: author-preference · id: lazy-rule-declaration

「タスク該当ルールを宣言してから着手」と書く時、**全条一括宣言は不要**にする。`meta.md` の条番号インデックスを参照し、タスクに該当する条のみ宣言する。「念のため全条宣言」は宣言を長文化させ、Claude が自分の宣言を無視する原因になる。

### 独自運用: governance.md の項目群

> provenance: author-preference · id: governance-multi-aspect / harness-compliance-roadmap-seed

`governance.md` を生成する時、肥大化防止規約は「サイズ」以外の腐敗経路も塞ぐよう複数観点を項目立てる（項目数は必要に応じ増減）:

| 観点 | 内容 | 例 |
|---|---|---|
| サイズ閾値 | CLAUDE.md 本体の warning / fail 行数・KB | 早期 warning + 分割 fail の二段 |
| 新項目ルーティング | 「CLAUDE.md に書きたくなった」時の振り分け先 | 原則→rules / 手順→docs / オンデマンド→skills / 過渡→`.tmp/` / 全タスク必須のみ CLAUDE.md 直接記入可 |
| 公式準拠 | 新 `.claude/` subdir は公式定義（rules/skills/commands/agents）のいずれかに限定 | `docs/`, `tmp/` 等を `.claude/` 直下に作らない |
| 定期レビュー | 公式 docs ドリフト検出のための定期点検。`harness-compliance-roadmap-seed` 採用時は、同要素が生成する `harness-compliance-roadmap.md` の四半期フル判定（`skills-audit` / `harness-compliance-audit`）も同じ定期点検の一部として明記する（非採用時は公式 Best Practices ドリフト検出のみ） | 定期的に公式 Best Practices を WebFetch + ドリフト改修計画（+ 採用時は上記フル判定） |
| 自動検証 | サイズ閾値・命名規約の hook / CI 検証。`harness-compliance-roadmap-seed` 採用時は、`harness-compliance-roadmap.md` の軽量 `harness_check.sh` スイープも自動検証の一部として明記する（非採用時は hook のみ） | `PreToolUse(Write)` で命名検証、`PostToolUse(Edit)` でサイズ警告（+ 採用時は上記スイープ） |
| 常時 load ファイルの cap | `paths:` の無い（常時 load される）rules 個別の cap | 各 5KB soft cap、超えたら path-scope rules に逃がす |
| 新条文追加手順 | 新しい規約を rules に足す前に踏む 5 段（既存条の重複・言い換えでないか確認 → 配置先を項目性質で判定 → 公式ドキュメントと矛盾しないか確認 → 影響する自動検証（hook/CI）があれば同時更新 → 独立レビュー 2 本以上を収束させてから確定）。重複ならまず既存条の拡張を優先し新設しない | 追加提案のたびにこの 5 段をチェックリストとして踏ませる |
| advisory → hook 昇格判断 | 公式は、例外なく毎回起きる必要のある動作に hook を使うとする（原文・出典の URL・取得日は `_shared/anthropic-principles/hooks.deterministic-zero-exceptions.json`）。rules 条文に「必ず」「例外なく」等の zero-exception 語気を使う時は、(a) 毎回・例外なく実行されるべきか (b) pass/fail が機械的に判定可能か の両方を満たす規律だけ hook 化を検討する（両方満たさない文脈依存の判断は advisory のまま rules に残してよい） | 既存規約の一斉 hook 化はしない。新条文追加時と定期レビュー時に候補判定するのみ |

サイズ閾値だけでは常時 load rules 経由の context 汚染を防げない。「常時 load ファイルの cap」観点が context 汚染を構造的に塞ぐ最も効く一手になる。「新条文追加手順」観点は、規約が場当たり的に増殖し公式からドリフトする経路を構造的に塞ぐ。「advisory → hook 昇格判断」観点は、公式の zero-exception ガイダンスへの non-compliance (advisory 文言だけで済ませてしまう) を構造的に防ぐ。

### 独自運用: ハーネス実質再監査ロードマップ（該当時のみ）

> provenance: author-preference · id: harness-compliance-roadmap-seed

`skills-audit` / `harness-compliance-audit` は既定で対象へ移植される「監査能力」だが、それをセットアップ後いつ・何に対して再実行するかの足場が無いというギャップがある。`harness-setup-review`（`provenance-check.sh --target` の文言レベル契約検査 + 別エージェント突合レビュー）は移植元でのみ実行され対象へはコピーされないため、対象は自分が元々どの選択依存ファイルにどの契約語句を持たせたかの記録を setup 完了後に失う。

このギャップを埋めるのが `harness-compliance-roadmap-seed`: セットアップの Step 4 で、選択記録（下書き dir の `.claude/harness-selection.json`。Step 8 で対象へ写す）から `selected: true` の選択依存ファイル生成要素を拾い、各要素の `target_contract.when_selected` の grep パターンをそのまま「再検証すべき契約語句」として記録した `.claude/skills/_shared/harness-compliance-roadmap.md` を生成する。二段 cadence（軽量 `harness_check.sh` 全ファイルスイープを頻繁に / 四半期ごとか軽量スイープが新規異常を見つけた時にフル判定）は、Job-Automate 自身が自分用に運用している `compliance-roadmap.md` の cadence と同一構造だが、findings は対象自身のものだけで構成する（Job-Automate 自身の findings 内容は移植しない）。

**生成先ファイル名は Job-Automate 自身の `shared-compliance-roadmap`（`.claude/skills/_shared/compliance-roadmap.md`）とは意図的に別名にする**: 同名にすると、対象では常に非選択（`repo-specific`）の `shared-compliance-roadmap` 要素側で、`provenance-check.sh` の C12 が「ファイルは存在するが非選択要素の `files[]` に無い」＝非選択要素の混入と誤検知する（`files[]` の所有権は要素ごとに dedup されないため）。

**hook 化しない**: 「十分な時間が経過したので再監査すべきか」は zero-exception・機械的 pass/fail 判定が可能な規律ではなく（`advisory → hook 昇格判断` の 2 条件を満たさない）、プロジェクトがどれだけ変化したかという判断を要する。Job-Automate 自身も自分の `compliance-roadmap.md` cadence を hook 化せず、prose として運用し人手で追従している。移植版だけを hook 化する理由はなく、一貫性を優先してドキュメント + 生成済み seed ファイルの手法に留める。

### 独自運用: handoff 受領（user 明示指示駆動・本文は自動 Read しない）

> provenance: author-preference · id: handoff-management

handoff は **user の明示指示でのみ受領**する（① user が chat に paste、または ② 「handoff X を読んで」と指示）。貼られたもの・指定されたものは確認を挟まずに読んで受領する。**最新 handoff の本文を session 開始時に自動 Read しない**（無関係な最新 handoff の誤受領と、本文の毎 session 注入による context 汚染を防ぐ）。受領後は役割のみ実施・scope creep を避け、関連気付きは別 Issue 起票する。 <!-- KH-0001 -->

SessionStart hook は**本文を注入せず、ポインタと verdict のみ通知する**: 中断作業の一覧（issue タイトル + handoff ファイル名のみ）と並走 4 軸 verdict（clean / 痕跡あり）を提示し「どれを再開しますか？」と問う。**本文 Read は user が再開対象を選択した後にその 1 件だけ**行う。

**stale handoff 誤受領防止**: 提示する handoff のうち **7 日以上前 / 既に「## 完了」marker 済 / 「次 session 不要」明記**のものは "stale" と注記する。**archive ローテーション**: 未受領のまま 30 日（既定）を超えた handoff は、SessionStart の通知に出たら利用者に確かめずに `handoff_lifecycle.py sweep --apply` を実行して `.tmp/archive/handoffs/` に退避し、context 肥大化を防ぐ（`--apply` を付けない時は一覧だけ。退避は移動なので戻せる。issue から参照されている handoff を残すには、`.claude/handoff-lifecycle.json` の `keep_referenced` に active な issue のディレクトリを書き、`--config` で呼ぶ。参照の判定はファイル名か拡張子なしの名前の出現で、大文字・小文字は区別しない。先頭 60 行に `work_status: in_progress` があるものも移らない（見分ける書き方は、下の「作業中の見分け」の箇条）。handoff を git で追跡している repo は config に `git_tracked: true` を書くと、移したものを rename として stage し `staged:` 行に出すので、そのパスだけを commit する。台帳が壊れているか読めない・参照先が無い・参照先に中を調べられない file がある・設定の書き方が誤っている・別の sweep が実行中の時は exit 2 で止まるので、その時は退避せず利用者に報告する。終了コード 8 と 9 の直し方は、下の「受領の記録」の箇条。退避先に同名があると `-1` が付き、ファイル名で archive を探す仕組みとは合わなくなる。参照の見つけ方と限界は、下の「参照の検査」の箇条。拡張子なしの名前が一般的な語〈例: plan〉だと、どこかに出てくるだけで残り続ける。参照先は、退避の候補がある時だけ、候補の名前に絞って読む。通知は、5 つの拡張子の file だけを語で照らし、ディレクトリへの link の先と 2 MB を超える file を読まない。`sweep` は全部を読み、広く照らすので、通知に出続けても `sweep` が残す handoff がある。名前に空白・記号・日本語がある物は、通知に別の行で出て、`sweep` では動かない）。 <!-- KH-0002 -->

**受領したまま終わらせない**: SessionStart hook（`hook-session-start-setup.sh`）が `.tmp/session-start/<session_id>.json` に session の開始時刻を書き（既にあれば書かない）、Stop hook（`stop-handoff-knowhow-gate.sh`）が `remind --received-since <開始時刻>` で「この session で受領して done していない」handoff を見つけたら、1 回だけ終了を止める。使い終わったなら `done`、続くなら issue の次の一手に書いてから `done` する。別の session だけが受領したと台帳の ID で分かるものでは止めない。受領した session の ID が分からないもの（ID を残す前の受領など）は別の session の分でも止まるので、自分の受領でないと判断して終えてよい（限界は hooks-reference.md の「移植元から写す 3 本の細かい動き」）。

### 独自運用: 並走 agent 痕跡 4 軸 recheck（並走衝突防止）

> provenance: author-preference · id: concurrent-agent-4-axis-recheck

複数 agent / session が同一リポジトリで並走する運用では、着手前に並走痕跡を検出して衝突（同一作業の重複着手・成果物の相互破壊）を防ぐ。並走が起こり得ない単発運用では省略してよい。

**検出する 2 境界**: (A) session 開始時 / handoff 受領直後（新規 chat・`/clear` 直後、条文宣言の前）、(B) plan 起票前（`.tmp/plans/<id>.md` Write 前）。

**4 軸 literal command**（bash / PowerShell 両対応。shell redirect は環境に合わせる: bash `2>/dev/null` / PowerShell `2>$null` または `-ErrorAction SilentlyContinue`）:

| 軸 | 検出対象 | command（bash 例） |
|---|---|---|
| axis 1 | 同 Issue の並走 commit | `git log -10 --all --oneline -- <issue_path>` |
| axis 2 | 同 Issue の handoff / plan | `ls -t .tmp/handoffs/*<id>*.md`、`ls -t .tmp/plans/*<id>*.md` |
| axis 3 | 並走 worktree | `git branch --show-current && git worktree list` |
| axis 4 | 別 session の uncommitted Edit | `git status --short` |

**痕跡検出時の action**: (a) 着手 hold + User 確認 / (b) 既存 work 引継ぎへ切替（自分の plan 撤回）/ (c) scope 重複 vs complementary 弁別 / (d) handoff index に並走痕跡を明示。

**読込宣言への統合**: 証跡 3 要素（完全パス + 1 文要約 + タスク関連性）に「**並走痕跡 4 軸 clean 確認済**」を 4th 要素として加える。4 軸全 clean 確認後のみ着手を継続する。enforcement は SessionStart hook（hook + 手動宣言の二重防壁）。

### 独自運用: issue ライフサイクル管理（open → processing → closed）

> provenance: author-preference · id: issue-lifecycle / close-verification-4-steps

タスク・問題は `issues/` 配下のフォルダで状態管理する。並走エージェント数・修正の重大度に応じて 3 段階（open→processing→closed）または 4 段階（下記オプション参照）を選ぶ:

| フォルダ | 状態 | 配置タイミング |
|---|---|---|
| `issues/open/[ID].md` | 未着手 | 問題発見・新タスク要求時の起票先 |
| `issues/processing/[ID].md` | 着手中 | open から `git mv` で移動。冒頭に進行中 handoff の完全パスを記載 |
| `issues/closed/[ID].md` | 完了 | processing から `git mv` で移動。下記 close 検証 4 段を本文末に証拠付きで宣言 |

**オプション: 4 段階化（pending＝検証待ちバッファ）** — 「修正した本人がその場で closed にする」を構造的に防ぎたい場合、processing と closed の間に `issues/pending/[ID].md`（修正完了・独立検証待ち）を挟む。状態遷移ツール（`git mv` を wrap するスクリプト等）側で pending を経由しない open/processing→closed の直行遷移を拒否し、明示的な override フラグ経由でのみ許可する。修正した本人と検証する主体が分離できる運用（別エージェント・別セッションでの再検証）でのみ効果があるため、単一セッション完結の小規模プロジェクトでは 3 段階のままで良い。

**close 前検証 4 段**（「修正したつもり」「regression 未確認 close」を構造的に排除する）:
1. **再現 → 修正後 pass**: 元 bug の再現条件で修正後に再実行し、症状消失を ログ / 出力 / スクショ / テスト結果ファイル のいずれかで証拠記録
2. **negative test（regression 防壁化）**: 修正を意図的に外す or 旧 commit に戻して fail することを確認し、test が真に bug を捕捉する保証を残す。可能なら自動テストとして永続化
3. **他機能 regression smoke**: 影響範囲の関連機能を実機で run し症状ゼロを確認（unit / integration smoke のみでは close 不可）
4. **証拠アーカイブ**: `issues/closed/[ID].md` に コマンド出力 / ログ抜粋 / スクショパス / 実行時刻 / 関連 commit hash を添付。「目視確認した」「unit test PASS のみ」だけでは close 不可

**問題発見即起票ルール**: タスク中に別バグ・改善・気付きを発見しても**現タスクで触らない**。事実だけを `issues/open/[ID].md` に起票して元のタスクに戻る（現タスク差分の肥大とロールバック困難を防ぎ、レビュー単位を 1 issue = 1 目的に保つ）。

**1 issue = 1 目的**: 1 つの issue に複数目的を混ぜない。関連する別目的は新 issue として起票する。

**handoff と issue の関係**: issue = タスクの正本（要件・受入基準・履歴。状態遷移は git mv で記録）、handoff = 進行中の引継ぎメモ。`issues/processing/[ID].md` 冒頭に進行中 handoff の完全パスを記載し、handoff ファイル名も `issue-[ID]` を含めて相互参照する。

**各 issue ファイル冒頭の標準ヘッダ**（open / processing / closed 共通）:

```markdown
# Issue [ID]: [短いタイトル]

**概要**: [1〜2 行の説明 — 何の問題か、何を達成するか]
**状態**: open / processing / closed
**最新 handoff**: [完全パス・例: C:/Users/.../.tmp/handoffs/2026-05-09-issue-42-claude-md-pruning.md]
**起票日**: YYYY-MM-DD
**関連 issue**: [#N1, #N2 ...] （あれば）

## 受入基準
- [ ] ...

## 履歴・メモ
...
```

handoff 更新のたびに該当 issue の「最新 handoff」行も同期更新する（issue を開けば説明と最新 handoff の場所が即分かる = issue ファイル単独で再開可能）。

### 独自運用: PC 再起動・session 復元の自動化

> provenance: author-preference · id: session-restore-hook

PC 再起動 / session 切断後に進行中タスクを自動検出し、User に通知して並列委任できる仕組み。

**SessionStart hook の責務**（matcher: `startup|resume|clear|compact|fork`）:
1. `.tmp/handoffs/` 最新ファイルの**ファイル名のみ**を検出（本文は Read/注入しない）
2. `issues/processing/*.md` を全 scan し、各 issue の「タイトル」「最新 handoff のファイル名」を抽出（**本文は注入しない・ポインタのみ**）
3. 並走 4 軸 verdict と合わせ「中断作業 N 件あり。再開対象を user に確認し、選択された 1 件のみ本文 Read、または別 Agent に並列委任せよ（stale は注記）」と指示

**並列委任パターン**: 各 issue を個別 Agent に渡す場合、`Agent` ツールで以下のみ提供する: handoff の完全パス（再解釈・補完なしで本文をそのまま信頼させる）/ issue の完全パス / 役割範囲（scope creep を避ける指示）。

### 独自運用: handoff 管理（命名・保持・issue 連携）

> provenance: author-preference · id: handoff-management

- ファイル名: `[YYYY-MM-DD]-issue-[ID]-[識別単語].md`（issue 紐付けあり）／ `[YYYY-MM-DD]-[識別単語].md`（紐付けなし）。識別単語は 2〜4 語 kebab-case、作業内容が一目で分かるもの
- 保持と削除: handoff は引継ぎが**完了するまで**保持し、完了したら `handoff_lifecycle.py done <パス>` で削除する（受領済みのものだけを消す。git で追跡していれば履歴から戻せるが、`.tmp/` を gitignore している時は戻せない）。issue 側は削除せず `issues/closed/` へ `git mv` で移動するだけにする
- 同期: 標準では、`.tmp/handoffs/` は `.gitignore` で除外せず追跡対象にし、作成したら当日中に commit して push する（未 commit の handoff は GitHub に上がらず、別 PC・別 session から見えない）。Stop hook で未 commit の handoff を検出して終了を block すると忘れない。公開リポジトリなど、資料に書く名前を外に出せない repo は追跡しなくてよい: `.gitignore` は `.tmp/` の 1 行にし、資料はその PC の中だけで引き継ぎ、理由を選択記録の `handoff-management` の `note` に書く。`handoffs_dir` に使えるのは、`.tmp/handoffs` で終わるパスだけ（違うと `sweep`・`release`・`remind`・`receive --title` が exit 2）。別の場所のもの（例: `sub/.tmp/handoffs`）にした時は、台帳 `handoff-ledger.json` と `handoff-ledger.lock` もその親（例では `sub/.tmp/`）にできるので、その 2 つのパスを `.gitignore` に足す（移植の検査はその場所を見ないので、突合レビューで見る）
- 受領の記録: handoff の本体は書き換えず、受領側は着手時に `handoff_lifecycle.py receive <パス>`（パスが無ければ `--title "<最初の見出し>"`）で台帳 `.tmp/handoff-ledger.json` に受領日時・sha256・受領した session の ID（`session_ids`。受領し直すと、前の ID を残して足す）を記録する。`receive`・`done`・`release`・`sweep --apply` は台帳の lock を取り、5 秒待っても取れない時は、何も変えずに終了コード 8 で終わるので、打ち直す。終了コード 9 は、頼んだ事の一部か全部が済んでいない印: ほかの program が開いているなどで、file や台帳を読めない・消せない・移せない・書けない時（「途中で止まった」。上に出た行の物は済んでいる。`release` と `sweep --apply` が台帳を読めない時だけは、何も変えずに 2）と、`git_tracked: true` なのに、消した・移した後に git で stage できないか、追跡中かを git が答えない時（次に打つ命令が出る）。出た文のとおりに直す。受領済みで残る handoff の全部（受領から 4 時間を超えた物には中断の疑いを付ける）と、未受領で 30 日を超えた handoff は、SessionStart hook（`handoff-remind.sh`）が**ファイル名のみ**通知する（本文は注入しない）。未受領で 30 日超の通知を見たら、確認なしで `sweep --apply` で archive へ退避する（hook は通知だけで、ファイルは動かさない）。作業中に本体を更新したら receive をやり直す（`done` は受領後の変更を exit 7 で止める）。見出しで特定したものは `done --confirmed` の前に利用者に確かめる。作成者は最初の見出しの直後に `このファイル: <完全パス>` を書く
- script: 本スキルの `scripts/handoff_lifecycle.py`（Python 標準ライブラリのみ、試験は `scripts/test_handoff_lifecycle.py`）。移植先では Step 8 で `.claude/scripts/handoff_lifecycle.py` にコピーする（別の場所に置く時は selection-flow.md 0-4 の `path_map`）。台帳 `.tmp/handoff-ledger.json` は PC ごとの絶対パスを持つので git で追跡しない。隣の lock の file `.tmp/handoff-ledger.lock` も追跡せず、残っていても消さない（`.tmp/handoffs/` を追跡する運用でも、台帳は gitignore する。`.gitignore` が `.tmp/` を除外している時は、親のディレクトリごと除外された中は否定行で戻せないので、まず `.tmp/` を `.tmp/*` に書き換えてから `!.tmp/handoffs/` の否定行を足し、`git check-ignore -v .tmp/handoffs/<ファイル>` で除外されていないことを確かめる。台帳 `.tmp/handoff-ledger.json` と `.tmp/handoff-ledger.lock` は除外のまま）。台帳の項目が壊れていると台帳全体が `handoff-ledger.json.bak-<時刻>` に退避されて空から作り直されるので、受領済みの記録を戻したい時は `.bak` から手で戻す。追跡している handoff を `done` で消した時は、削除を commit する
- issue 連携: `issues/open|processing/[ID].md` 本文冒頭に「進行中 handoff: [完全パス]」を記載。handoff 更新時は issue 側も同期更新する。handoff の frontmatter には `issue: <issue のパス>` か `issue: none` を書く（無いと `receive` が警告し、`remind` の一覧に「issue 未記載」と付く）
- 進捗の置き場: 長時間の作業の進捗と次の一手は、対象の issue があればその issue の「次の一手」節に書く。handoff を作るのは、issue が無い作業・別の人や別の PC が引き取る時・利用者が常時の指示で頼んだ時（例: 課題を 1 件終えるたびに作る）だけ（session-boundary.json の R1〜R3）。常時の指示で作る時は、作る側が session ごとに 1 件のファイルを上書きして保ち（未受領の handoff は done で消せない）、受領済みのものは上書きせず受領側の done を待つか新しい 1 件を作る（受領後の変更は done が exit 7 で止める）。課題を閉じた時の handoff の frontmatter `issue:` には、閉じた課題でなく次の課題か none を書く（閉じた課題を書くと、受領される前に下の release で消える） <!-- KH-0007 -->
- issue を閉じた時の片付け: issue を close・取り下げ・統合したら `handoff_lifecycle.py release --issue <閉じた issue のパス> --config .claude/handoff-lifecycle.json` を実行する。次の箇条は、その動き。消した handoff は戻せないことがあるので、消える物を先に見たい時は `--dry-run` を付ける（同じ検査をして、「消す予定」か「移す予定」の行を出すだけで、何も変えない）
  - 片付けてよい物: 片付けてよいかは、handoff 自身の frontmatter の `issue:` だけで決める（CR-50）。消すのは、(A) `issue:` のパスがその issue の物と、(B) `.claude/issue-tracker.json` がある repo で、`issue:` が、その issue の状態だけを移す前のパスか file 名だけで、同じ名前の別の file が課題の置き場に無い物。消す直前に、課題の file が同じ場所に在る事と、受領・`issue:`・`work_status` を見直す（同じ名前の別の file は探し直さない）。`issue:` の相対パスはこの repo の物と読むので、別の repo の課題は絶対パスで書く。`issue-tracker.json` が無い repo では (A) だけなので、課題を移したら `issue:` を直すか、`issue-tracker.json` を置く
  - 残す物: issue の handoff 欄（「最新 handoff:」・`latest_handoff:`。正規表現は config の `release.handoff_field_regex` で変えられる）に書かれただけの handoff は消さない。残した物は、理由が 1 行ずつ出る（終了コードは 0。別の課題から参照中の物と作業中の物のほかは、次にする事も出る）。この課題の物なら、`issue:` を直して打ち直す。この repo の handoffs_dir の直下に無いもの（別 repo 等）は触らない。別の active な issue から参照されている・`work_status: in_progress`（見分ける書き方は、下の「作業中の見分け」）・受領済みで未 done のものは理由を出して残す。名前に空白・記号・日本語がある handoff は、書く道具ごとに名前の形が変わり、参照されていない事を確かめきれないので、いつも残す（使い終わったなら `receive` して `done` する）。検査の後に足された参照は見つけない
  - 課題の状態: `.claude/issue-tracker.json` の `active`・`closed`・`merged_dir` のうち、課題を含むいちばん深いディレクトリで決める（その下のサブフォルダにある課題も扱う）。無い repo は、親ディレクトリの名前が config の `release.closed_dirs` にあるかで決め、サブフォルダは扱わない（`open/closed/` のような置き方は見分けられない）
  - 何も消さずに止まる時（exit 2）: 閉じた状態に無い時。`handoffs_dir`・`git_tracked`・`keep_referenced`・`release_untracked`・`.claude/issue-tracker.json` の source の書き方が誤っている時。参照先（`keep_referenced`）に中を調べられない物がある時（下の「参照の検査」）。その時は読めるように直し、中を見ないまま参照先の外へ移したり、参照先を設定から外したりして通さない
  - 消し方: 片付ける handoff は、既定では退避せずに削除する（使い終わったことが確かなものだけを消す。取り消せない）。config の `release_untracked: "archive"` の時は、追跡中として stage しない handoff（追跡外・git を呼べない）を削除せず handoffs_dir の親の `archive/handoffs/released/`（既定では `.tmp/archive/handoffs/released/`）へ移す（戻せる。既定は `delete`。改名で移すので、`archive` を別の drive への link にした所では移せず、終了コード 9 で止まる。`sweep` も同じ）。`git_tracked: true` で追跡中なら削除を stage する（commit 前なら `git restore --staged --worktree` で戻せる）
  - `--config` を付け忘れた時は、cwd の git の作業ツリーの root（git の外なら cwd）の `.claude/handoff-lifecycle.json` を自動で読み（stderr に `config を自動で読んだ:` と出る）、見つからなければ exit 2 で何もしない（親のディレクトリへは辿らない。自動で読んだ config の link を解いた先の `.claude/` の親が作業ツリーの root と違う時と、handoffs_dir が作業ツリーの外の時も exit 2）。config の無い repo では release は動かないので、config を置いてから使う
- 作業中の見分け（`release`・`sweep`・`remind`）: 先頭 60 行に `work_status` と `in_progress` の 2 つの語がそろえば、順も離れ方も問わず、作業中と見て残す。語の中の違いで同じと見るのは、次の 3 つ: 大文字と小文字、全角と半角、`work` と `status` の間と `in` と `progress` の間に入る 8 字までの字（`in-progress`・`in progress`・`work\_status` など、何でもよい）。見分けない物は次の 4 つ: 別の名前の欄（`status: in_progress`）、別の語の値（`進行中`・`wip`）、4 つの語（`work`・`status`・`in`・`progress`）の途中で割れた語と間が 9 字以上の語と符号にした語、61 行目より後。上の 3 つに無い書き換えは、見分けない。終わった資料でも、先頭 60 行に 2 つの語があれば残る（`work_status: done` と、離れた所の「別の段は in progress」など）。`release` は理由を出すが、`sweep` と `remind` は黙って候補から外す。その語を消すか、`receive` して `done` する。開けない file と、先頭 60 行が UTF-8 の文章でない file（UTF-8 として読めないバイトか、タブと改行の類でない制御文字がある物。cp932・UTF-16 など）は、`release` も `sweep` も理由と直し方を出して残す。`remind` は数え続けるので、直せば知らせも消える
- 参照の検査（`release` と `sweep`）: 参照先（`keep_referenced`）の下の全部の file を、拡張子と文字コードを問わずバイト列で照らす。名前は英数字と `_`・`.`・`-` だけで付けると、どの道具が書いた参照でも見つかりやすい
  - 中を調べられない物があれば、何も消さず・動かさずに exit 2 で止まる: 圧縮された物・実行用の物・PDF・GIF・BMP（文章に出ない制御文字で見分ける。BOM の無い UTF-16 の日本語も入る）、文を圧縮して持つか壊れた PNG（色の情報 `iCCP` を持つ物も）、読めない file、切れた link、通常の file でない物。中を開いて資料の名前が無い事を確かめてから（あれば、参照先の文章の file に名前を写す）、参照先の外へ移す。作り直せる物は消してよいが、OS が作り直す物があると、また止まる。エージェントは、自分が作った物でない file を移す・消す前に、止まった事と原因の file を利用者に報告して確かめる
  - PNG・JPEG・WEBP は、文字で入ったメタデータだけを照らし、画素に描かれた字は照らしていないと警告する
  - 見つける書き方（重なっていてもよく、前後に何があってもよい）: そのままの字・大文字と小文字の違い・拡張子なし。名前の区切り（`-`・`_`・`.`）の所か、1 つの語（英数字の続き）の途中の 1 か所に、100 バイトまでの何か（折り返しと字下げ・行番号・差分や引用の印・色の符号・HTML のタグなど）がはさまった形。それを JSON（2 重も）・Python の repr・URL・HTML・shell の引用に入れた形と、UTF-16・cp932・ISO-2022-JP で書いた形（はさまる 100 バイトは、入れた後の長さで数える）
  - 見つけない書き方（上の一覧に無い言い換えも）: 1 つの語が 2 か所以上で切れた物（検索や差分の道具が、語の真ん中だけを強調した物など）。100 バイトを超えてはさまった物（幅の狭い表で、間に隣の列の長い文が入った物、色の指定のある HTML のタグを JSON・HTML・URL にもう 1 度入れた物など）。長さは、file に書かれたままのバイト数で、残った `-` も数え、空白の続きは 1 つに数える。base64 などで英数字まで変わった物。名前を書かない言い方（略した名前・「前の引継ぎ」）。画像の中の字
  - 時間は参照先の大きさと候補の数に比例する。目安: 141 MB で、候補 5 件なら 20 秒ほど、20 件なら 1 分半ほど。候補が多い時は、呼ぶ側の時間切れを延ばすか裏で流す（`sweep --apply` が途中で切られると、何も動かさず、10 分の間は次の `sweep` が止まる）
  - 残しすぎる側の誤り: 短い名前や、別の名前の先頭と同じ名前（`old-1.md` と、本文の `old-10`）は、参照されていなくても残る。使い終わったなら `receive` して `done` する
- 受領: handoff は user 明示指示でのみ受領し、本文は再開対象に選ばれた 1 件のみ Read する
- 構成: frontmatter（`issue:` など）→ 題の 1 行（`# 引継ぎ: …`。`handoff_lifecycle.py` が最初の見出しとして読む）→ `このファイル: <完全パス>` の行 → 次の固定の 8 見出し（この順。書くことが無い時も見出しを残して「なし」と書く）: `## 目的`（何を実現するか 1〜3 文と、大きな計画の中の位置）/ `## 現在の状態`（済んだこと・済んでいないこと）/ `## 得られた成果と証拠`（成果ごとに確かめ方と証拠のパスか commit）/ `## 作業したファイル`（最初にこの作業の commit の sha〈範囲でもよい〉とまだ commit していないファイルの別を書き、その下に新規・変更・削除を分けた絶対パスと各ファイルで何をしたか。他の repo のファイルと commit は repo の絶対パスごとに分ける。読んだだけのファイルは書かない）/ `## データ・証跡の置き場`（試験の出力・証跡・一時物のパス）/ `## 決めたこと・理由・試して駄目だったこと`（採らなかった案と理由）/ `## 次の一手と完了条件`（次に何をするかと、終わったことの確かめ方が分かる文で 1 行以上。確かめ方は資料だけで行える形で書く。script・見るファイル・repo は絶対パスか資料の中で決まる形、引数・見る所も書く。git などの一般のコマンドは名前でよい）/ `## 注意点`（危険な操作・並走・古くなる条件・落とし穴）。過不足の基準: (i) 目的・済んだこと・次の一手・完了条件は課題を指すだけにせず資料に自分の言葉で書く（読み手は資料しか読めない）。課題を指してよいのは事実の一覧・合格の条件の全文・利用者の原文のような補足の詳しさだけで、その時も要点を 1 文で書き、課題の本文の文をそのまま写さない (ii) 会話でしか分からない語（「さっきの案」、資料に定義の無い略称・記号）を使わない (iii) 作業したファイルは絶対パスで書く。旧い構成（ゴール・完了したこと・残課題・関連ファイル・落とし穴）の資料は書き換えず、受領した側は「ゴール → 目的、残課題 → 次の一手」と読む。`handoff-cold-read` を選んだ repo では、資料を書いた後・commit の前に冷読し、未完了・FAIL のまま合格と書かない（skill のファイルが無い時は「冷読: 未完了」と書く） <!-- KH-0029 -->

### 独自運用: 起票前の関連 issue の確認と「関連:」欄

> provenance: author-preference · id: issue-tracker

起票の前に `issue_tracker.py related --text "<題名や要約>" --include-closed --limit 16`（issue-lifecycle-tracking skill の `scripts/`。設定は `.claude/issue-tracker.json`）で近い issue を探す。終えていない近いものがあれば新規にせず `request` で利用者の要望を追記するか `merge` で統合する。終えた issue と同じ問題なら、そこには足さず、新規に起票して相互リンクする。新規にする時は本文に「関連: <候補の相対パス>（別にした理由）」か「関連: なし（related 確認済み）」と、合格の条件（md は `## 合格の条件` の節、確かめ方の分かる文で 1 行以上）を書く（JSON の issue なら `related: [<台帳のパス>#<id>...]` と `acceptance: [<文>...]`）。パスは `.claude/` の親からの `/` 区切りの相対パスで、index に追跡されたものを書く。git commit の前に `check-new` が新規の issue だけを見て、関連が無い・相対パスでない・index に無い・id が無い、または合格の条件が無ければ止める（PreToolUse hook `pre-git-ledger-gate.sh`）。一覧は判断材料で採点はしないので、担保は欄の形の機械検査で取る。

### 独自運用: ノウハウの台帳（knowhow.json）

> provenance: author-preference · id: knowhow-ledger

今後も守る決まり（利用者の要望・レビューの指摘・失敗の経験から決めたもの）は `.claude/knowhow.json` に 1 件 1 文で入れ、反映先の file に ID のアンカー（md は `<!-- KH-xxxx -->` の形、json は `"knowhow"` 配列の値）を置いてから `status: reflected` にする。`knowhow_check.py`（本スキルの `scripts/`。形は `knowhow.schema.json`）が、queued が残っていない・反映先が repo の中に実在してアンカーを含む・反映先にあるアンカーが台帳にある（双方向）を確かめる。git commit の前は全件（`pre-git-ledger-gate.sh`）、Stop では HEAD と比べて増えた queued だけで 1 回止める（前からある queued は知らせるだけ）。説明文は本ファイルなどに残し、決まりに当たる節にアンカーを置く。

### 独自運用: 規約の hooks 化判断（advisory → deterministic 昇格）

> provenance: official-derived · id: hooks-promotion-judgement（参考 6 hook 構成は author-preference · hooks-reference-set）

CLAUDE.md に書いた規約は advisory なので Claude が長文中で見落としうる。「確実に毎回動かしたい」規約は hook 化する。ただしスケール調整に従い、**該当する規律が実在する時だけ導入**する（単発・並走なしの小規模開発では省略してよい）。hooks 化候補の判断基準・設計指針・参考 6 hook 構成・監査手順・OS 別 shell 実装・hook script 雛形は **`hooks-reference.md` を参照**する。

### 独自運用: 自作 skill / MCP ツールの品質基準の継承（該当時のみ）

> provenance: official-derived · id: skill-mcp-quality-inheritance

対象プロジェクトが独自 skill（Step 3 表「時々しか使わない知識・ワークフロー」）や独自 MCP ツールを新規作成する場合、次を該当時のみ生成物に反映する（無関係なプロジェクトへの一律注入はしない）:

- **独自 skill を新規作成する場合**: `skill-authoring-guide` の「決定的な強制 vs 確率的な依頼」（本当に保証したい規律は指示文でなく検証スクリプト/スキーマで強制する）・「Few-shot 例の設計」（2〜4個・多様性重視・欠損値の例を1つ含める）・「個人用にカスタマイズする場合」（`~/.claude/skills/` へ別名コピー、shadowing 回避）の 3 観点を、生成した skill のレビュー基準に含める
- **独自 MCP ツールを実装する場合**: `mcp-server-review` が使うカタログ `mcp-server-authoring.json` の誤りの項目（`mcp-server-authoring.errors.actionable-in-result`: 誤りを結果の中で返し、原因と次の一手を書く。`mcp-server-authoring.errors.no-internal-details`: 内部の詳細を出さない）を、生成したツール実装のレビュー基準に含める

いずれも Step 1 事実収集で「独自 skill / MCP ツールを新規作成するか」を確認し、該当する場合のみ Step 7 のレビュー観点に追加する。

### 独自運用: 別エージェントレビューサイクル

> provenance: official-derived · id: separate-agent-review-cycle（「レビュー強度の運用基準」の並列本数・90 点合格・進まない時の見直しは author-preference · review-cycle-parameters。「対象別の評価基準」表と skills 更新時の公式 Skills ガイド WebFetch レビュー要件は公式準拠の核〈official-adversarial-review / official-skills-core〉に属し、review-cycle-parameters 非選択でも生成 review.md から落とさない）

成果物（実装・設計・docs・**CLAUDE.md・skills**）は実行後に別エージェントからレビューを最低 1 回受ける。

```
[実行] → [別エージェント レビュー] → 合格?
                                     ├─ Yes → 完了
                                     └─ No  → 修正して再レビュー（回数で止めない）
```

不合格が続く時の扱いは、review-cycle-parameters を選んだ時だけ下の「進まない時」の項に従う（review-cycle-parameters を選ばない時は、この参照行を削る）。

レビュアに渡すのは **レビュー対象の完全パスと、適用するレビュー用 skill / コマンドの 2 点のみ**。レビュアは対象を自分で Read し（proof-by-presence で客観性確保）、評価基準は skill から取得する。実装意図・会話履歴・生成過程・本スキルは渡さない（例外: 対象に CLAUDE.md レビュー用 skill が無い時は、step7-reviewer-procedure.md の「レビュアが必ず実施すること」の全項目を評価基準とし、渡す物は同じ file の「レビュアへの入力」に従う）。公式の Writer/Reviewer pattern と整合する独自強化。

**レビュー強度の運用基準**（テストを先に書く規則はここでは扱わない。test-first-development skill〈official-derived · skill-test-first-development〉にある）:
- **並列本数**: 重要成果物（CLAUDE.md / skills / 破壊的変更）は独立エージェント **2〜4 本を並列起動**し、**converged findings（複数エージェントで一致した指摘）**を抽出する。Blocker は次工程前に修正。軽微な変更は 1 本で可
- **進まない時**（生成する review.md に写す文の正本。契約の語「進まない兆候」を変えない。この repo の中では `_shared/review-conflict-policy.json` の loop_policy が優先し、その R1〜R3 を変えたらこの文を写し直す（同じ兆候がまた出たら利用者に報告する文は、移植先で固定し、R5 を変えても写し直さない）。R3 の兆候のうち S5〈範囲の広がり〉と R4 の判定の細目は、移植先の小さな運用には重いので写さない）: 「不合格は回数で止めず、指摘を直して同じレビューをやり直す。次の、直しが進まない兆候のどれかが出たら、直しを重ねる前に別エージェントで観点と対象の食い違いを見直す: 指摘が規則や利用者の指示と矛盾する／前の回と同じ趣旨の重大な指摘がまた出る／重大な指摘の件数が直した後の 2 回続けて減らない（重大な指摘が無い不合格では、直した後の 2 回とも点がそれまでの最高を超えない）／直したこと自体が新しい重大な指摘を生む。見直しの後に同じ兆候がまた出たら、利用者に報告する（issue-lifecycle を選んだ時は issues/open/ に起票する）。重大な指摘は、レビュー用 skill が合否を止めると定めた指摘（必須の観点の不合格など）を指す。」 括弧書き「（issue-lifecycle を選んだ時は issues/open/ に起票する）」は issue-lifecycle の断片で、issue-lifecycle を選ばない時は括弧書きごと削る
- **自己レビュー不可**: 必ず別 subagent に分離する
- **過剰報告の抑制**（公式 adversarial review の注意・取得時に現行文言を確認）: reviewer は「gap を探せ」と指示されると健全な成果物でも何か報告しがち。**correctness と明示要件に関わる gap のみ採用**し、それ以外は optional 扱いとして over-engineering を避ける

**対象別の評価基準**:

| 成果物 | 公式 / 評価基準 | 推奨レビュー手段 |
|------|--------------|----------|
| CLAUDE.md | Anthropic 公式「Write an effective CLAUDE.md」 | プロジェクトのレビュー用 skill / コマンド・Step 7 の WebFetch レビュー |
| `.claude/skills/*/SKILL.md` | Anthropic 公式 Skills 作成ガイド | 同上（skill レビュー用コマンド） |
| `.claude/commands/*.md`（slash command） | 同上 + 公式 commands 仕様 | 同上 |
| 実装コード | プロジェクト規約 + テスト戦略 | コード変更レビュー用コマンド |
| 提案書・docs | プロジェクト個別の評価基準（`docs/review-*.md`） | 該当 review プロンプト |

skills 更新時のレビュー要件:
- skills（`.claude/skills/`、`~/.claude/skills/`、`.claude/commands/` 含む）を新規作成または更新したら、別エージェントに skill レビュー用の skill / コマンドでレビューを依頼する
- レビュアは公式 Skills 作成ガイド（[skills](https://code.claude.com/docs/en/skills)）を WebFetch で取得して判定する（記憶ベースで判定しない）。構造・トリガー設計・命令品質・出力設計・実用性の 5 軸で 100 点満点採点
- 90 点以上で合格。不合格の後は上の「進まない時」の項に従う（review-cycle-parameters を選ばない時は、この 2 文を削り「不合格なら修正して再レビュー」に置き換える）

### 独自運用: 収束型自律前進（採用時のみ・オプション）

> provenance: author-preference · id: converged-autonomy

継続的に自律進行させたい運用（人手確認の都度待ちを減らしたいプロジェクト）でのみ採用する。単発・小規模で都度確認を好む運用では不要。

計画（`.tmp/plans/` 等）を立て、上記の別エージェントレビューを **独立 2 本以上** 実施して観点が収束した（同じ懸念を指摘していない・重大な不一致がない）後は、以降の着手・続行について逐次の user 確認を待たずに進めてよい。ただし次の場合は都度 user 確認を必須とする例外として明記する（規律を弱める方向にのみ緩めない）:

1. **破壊的・不可逆な操作**（force push・履歴改変・大量削除等）
2. **認証情報・秘密情報を扱う変更**
3. **外部コストが発生する操作**（有償API呼び出し・課金を伴うデプロイ等）
4. **純粋な好み判断**（複数の妥当な選択肢があり優劣が技術的に決まらない場合）
5. **対象範囲外への大方針転換**（当初計画のスコープを超える設計変更）
6. **レビューが収束しなかった場合**（2 本以上のレビューで見解が割れた・見直しの後も同じ兆候が出てレビューが収束しなかった）

この 6 類の例外は「全部直轄に戻す」「全部自律に倒す」のいずれの極端化も禁止する gameability 防壁として機能させる。

### 独自運用: 成果物の生成主体明示（誤認防止）

> provenance: author-preference · id: artifact-generator-attribution

テスト結果・成果物について、**LLM が生成したもの**か **script / template / library（pptxgenjs 等）が生成したもの**かを厳格に区別する:

- ファイル名・レポート・commit message・記事で生成主体を正確に記述する
- 複数ステージのテストは各ステージの成功 / 失敗を独立に記録する
- LLM が失敗し代替手段（script 直接実行等）で補完した場合は「LLM は失敗・代替手段で成功」と明記し、LLM の成功として扱わない
- 成果物のメタデータ（PPTX の `dc:creator`、生成ログ等）と主張内容を突合して検証する

曖昧な記述・ごまかしを避け、「動かさずにできたと言わない」（自検証）と対で運用する。

### 独自運用: マルチエージェント / subagent 設計原則（該当時のみ）

> provenance: author-preference · id: agent-design-crash-resilient-manifest / agent-design-metadata-preserving-handoff / agent-design-tool-scope-limit

対象プロジェクトが複数 subagent を並列・逐次で起動するオーケストレーション機能を新規実装する場合のみ採用する。レビュー時の実装コンテキスト遮断・並列起動時のアンカリング防止（`review.md` の `separate-agent-review-cycle` / `official-adversarial-review`）とは別軸であり、ここでは重複させない。

**クラッシュ耐性 state manifest**: 長時間・並列 subagent 運用でコーディネーター自身が再起動・クラッシュすると、再実行時にどこまで終わっていたか再現できず全 subagent をやり直しがちになる。各 subagent に、完了を待たず進捗を構造化データとして節目ごとに `<作業ディレクトリ>/<subagent 名>.json`（manifest）へ書き出させる。コーディネーターは再起動後まず manifest 群を読み、未完了の subagent だけを既存 manifest の内容を種に再起動する。Workflow ツールの `resumeFromRunId` は同一 (prompt, opts) 呼び出し単位でしか再利用できないため、manifest 書き出しと併用する。

**コーディネーター中継のメタデータ保持**: 複数の調査・取得系 subagent の結果を、コーディネーターが別の統合（synthesis）エージェントへ引き渡す構成では、各結果の出典（URL・ファイルパス・文書名等）を本文内容と分離した構造化データとして保持したまま渡す（`{content, source_url, source_path}` 等）。「要点だけ」を平文で抜き出して渡すと、統合エージェントに出典を引用する材料が失われ、根拠のない主張を含む成果物が生成される。取得系 subagent 自体が正しく出典を返していても、この中継部分で構造が失われれば無意味になる。

**ツールスコープの限定**: 1 エージェントのツール（subagent 定義の `tools` / `disallowedTools`。skill の `allowed-tools` は事前承認であって制限ではない）は 4〜5 個・単一ロールを目安にする。全く異なる専門領域（コード分析・セキュリティスキャン・デプロイ検証等）を 1 エージェントに詰め込むと選択精度が落ちるため、対象単位（ファイル1件・工程1件等）ごとにロール別のエージェントを分けて起動する。

### 独自運用: 変更履歴運用（該当時のみ）

> provenance: author-preference · id: changelog-practice

harness（CLAUDE.md / rules / skills）への変更を、日付付きの短い1行エントリとして `CHANGELOG.md`（対象リポジトリルート）に追記する運用。本文中に「(2026-09-XX 追加)」のような日付注記を散在させる代わりに、変更履歴を1箇所に集約する。**Anthropic 公式ベストプラクティスに直接の根拠はない**、著者の運用嗜好（他の多くの要素と異なり `depends_on` は無し・単独で採否を決められる）。既存の `CHANGELOG.md` がある対象では新規作成せず追記運用に合流する。`docs-management`（`docs/` 配下の運用）とは独立しており、`docs/` の有無に関わらずルートに置く。各エントリには変更した harness のパス（`CLAUDE.md` か `.claude/` 配下）を書く。採否の検査はファイルの有無ではなくこのパスの記述で判定するため、製品の変更履歴として置かれた `CHANGELOG.md` は非採用の対象でもそのまま残してよい。
