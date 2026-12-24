# Anthropic公式ガイドとの照合で見つかった改善課題

公式原則の共通JSON、原則ID付きの採点基準、独立レビュアー、レビュー履歴がある。スキルやルールを継続的に最適化するには、項目単位での基準の更新、レビューへの適用、変更前後の効果測定をつなぐ必要がある。

対象はプロジェクト直下の67スキルを含むレビュー基盤と、CLAUDE.md・ルールの運用。スキル数はGit追跡対象の集計。各業務スキルの個別採点やClaude Code上での実行評価は今回の調査範囲外。

既存の `.claude/skills/_shared/compliance-status.json` には関連CRがある。今回指定された `issue/` に監査結果を置き、既存課題と重なる点は各票からCR番号で参照する。

| 優先度 | 課題 |
|---|---|
| P1 | [公式原則を項目別JSONに分け、レビューで参照する](anthropic-01.md) |
| P1 | [レビュー経路で食い違う基準を統一する](anthropic-02.md) |
| P1 | [公式原則の変更を既存のレビュー記録に反映する](anthropic-03.md) |
| P1 | [ルール変更にも再利用できる独立レビューを用意する](anthropic-04.md) |
| P2 | [公式ソース更新をどのレビュー経路でも同じように扱う](anthropic-05.md) |
| P1 | [改善前後を比較できる行動評価を用意する](anthropic-06.md) |
| P2 | [常時読み込む指示と用途別の手順を見直す](anthropic-07.md) |
| P2 | [一括監査を中断後に再開し、改善結果を比較できるようにする](anthropic-08.md) |
| P2 | [原則編集から影響確認までの保守手順を一つにする](anthropic-09.md) |

課題の順番は [docs/pages/roadmap.json](../docs/pages/roadmap.json)（長期計画の順位表）が正本で、この一覧の並びは順番を表さない。

票の状態（未着手・進行中・保留）は長期計画の順位表の「状態」の列を、進み具合は各票の「## 進捗」の節を見る。

課題別の構造化観点と配下スキルへの反映範囲は各票に掲載する。票の進め方は下の節。

## 票の進め方（CR-186 で消した旧計画の文書から移した）

この節は課題の順番を持たない。ここには票を進める時の決まりだけを置く。

Anthropic の公式照合は Claude Code の挙動を対象とし、Codex では共通ルールの読込経路を検証する。

各課題で `.claude/skills/` 全体を棚卸しし、対象スキルの追加と適用外の理由を記録する。配下のスキルへの反映を、基盤コードだけの変更で完了扱いにしない。

票どうしの依存は各票の「先行課題は」の文と JSON に従う。機械的な検証を先に作り、既存の開発工程別ゲートを使う。移行は新旧の判定比較を行い、既存の記録を読める状態で切り替える。失敗時には旧読み取り経路に戻せる単位に分ける。

### レビューと引き継ぐ証拠

- 公式原則の正本は `anthropic-principles/`。旧カタログ `anthropic-best-practices.json` は互換用に生成する。監査手順では [公式照合の観点JSON](criteria/anthropic-best-practices-audit.json) から原則IDを参照する。
- 実装担当は対象の差分、観点JSON、適用原則JSON、テスト設定および実行結果を別の読み取り専用エージェントに渡す。実装意図・会話履歴・他のレビュアーの結果は渡さない。
- 検証コマンド、終了コード、環境、対象リビジョン、原則IDと根拠位置を記録する。実行結果を独立レビューにかけ、判定と指摘は対象と基準の版に紐付ける。既存の記録スキーマと保存先を優先する。
- スキル変更は `/review-skill` の記録を残し、公式準拠は `harness-compliance-audit` で確認する。旧ゲートが拾えないルールや共有原則は、課題の対象一覧と独立レビューで補う。未実行・判定不能は保留として記録する。
- 中断時は課題ごとに `状態・対象スキル・変更ファイル・最後の検証・レビュー記録・次の一手` を残す。一括監査の途中結果は対象と基準のハッシュ付きで保存する。

### 公式ガイドとの照合

- 関連する詳細だけを読み込む構成と、代表ケースでの基準測定・反復評価を採用する。[Agent Skillsの作成ガイド](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices#evaluation-and-iteration)
- 用途別のルールは適用パスと読込条件を確認する。[Claude Codeのパス別ルール](https://code.claude.com/docs/en/memory#path-specific-rules)
- 別コンテキストで動くエージェントとツール制限を独立レビューに利用する。[Claude Codeのサブエージェント](https://code.claude.com/docs/en/sub-agents) 項目ごとのJSON、レビューの合格条件、記録の保存先はこのリポジトリで定める。

### 現行の検証入口

決まった引数で回せる検査と試験は `python .claude/skills/_shared/scripts/run_checks.py` がまとめて回し、main への push の後に GitHub の上でも回る（`gh run list --workflow checks.yml`）。手元では `--only <名前の一部>` で絞れる。変えた所に合わせて手元で確かめる時の代表は次の 3 つ。作業ルートで実行し、結果と終了コードを記録する。合格後の現行状態はレビュー記録も照合する。

```text
python .claude/skills/review-skill/scripts/check_skill_review_consistency.py
python .claude/skills/review-skill/scripts/skill_review_gate.py --all --strict
bash .claude/skills/harness-compliance-audit/scripts/harness_check.sh
```

消した文書の最後の版（票の段取りの表と「次の着手」を含む）は `git show 69212e4:issue/ROADMAP.md` で読める（CR-186）。
