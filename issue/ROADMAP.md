# Anthropic公式ガイドに沿ったスキル・ルール改善の長期計画

## 対象と現在地

課題は [issue 一覧](./README.md)、正本の計画とレビュー観点は各票が指す `issue/criteria/*.json`。01はクローズ。06は比較試験を準備済みで、04と07は共通ルールと監査の入口を先行実装した。Anthropic の公式照合は Claude Code の挙動を対象とし、Codex では共通ルールの読込経路を検証する。

## 次の着手

1. [02](./anthropic-02.md) の閾値統一、[03](./anthropic-03.md) の判定用ハッシュ、[05](./anthropic-05.md) のソース更新を進める。
2. [06](./anthropic-06.md) は起動経路の比較に続き、分離した環境で非起動、失敗回復、成果物の品質を測定する。
3. 各課題で `.claude/skills/` 全体を棚卸しし、対象スキルの追加と適用外の理由を記録する。配下のスキルへの反映を、基盤コードだけの変更で完了扱いにしない。

## 長期の工程

| 工程 | 作業 | 次へ進む条件 |
|---|---|---|
| A | 01の項目別JSONと索引を設計・移行。06の基準測定を先行 | 既存IDの保存、参照の解決、代表対象の独立レビュー |
| B | 02の基準統一、03の記録照合、05のソース更新 | 境界値・互換性・取得失敗を検証し独立レビュー |
| C | 04のルール審査、06の行動評価、08の再開 | 対象と条件別の証拠が追跡でき独立レビュー |
| D | 07の読込整理、09の保守入口 | 別セッションが変更から再レビューまで再現 |

06の基準測定は工程Aに依存なしで着手する。変更版の正式評価と完了判定の依存関係は各票のJSONに従う。機械的な検証を先に作り、既存の開発工程別ゲートを使う。移行は新旧の判定比較を行い、既存の記録を読める状態で切り替える。失敗時には旧読み取り経路に戻せる単位に分ける。

## レビューと引き継ぐ証拠

- 公式原則の正本は `anthropic-principles/`。旧カタログ `anthropic-best-practices.json` は互換用に生成する。監査手順では [公式照合の観点JSON](criteria/anthropic-best-practices-audit.json) から原則IDを参照する。
- 実装担当は対象の差分、観点JSON、適用原則JSON、テスト設定および実行結果を別の読み取り専用エージェントに渡す。実装意図・会話履歴・他のレビュアーの結果は渡さない。
- 検証コマンド、終了コード、環境、対象リビジョン、原則IDと根拠位置を記録する。実行結果を独立レビューにかけ、判定と指摘は対象と基準の版に紐付ける。既存の記録スキーマと保存先を優先する。
- スキル変更は `/review-skill` の記録を残し、公式準拠は `harness-compliance-audit` で確認する。旧ゲートが拾えないルールや共有原則は、課題の対象一覧と独立レビューで補う。未実行・判定不能は保留として記録する。
- 中断時は課題ごとに `状態・対象スキル・変更ファイル・最後の検証・レビュー記録・次の一手` を残す。一括監査の途中結果は対象と基準のハッシュ付きで保存する。


## 公式ガイドとの照合

- 関連する詳細だけを読み込む構成と、代表ケースでの基準測定・反復評価を採用する。[Agent Skillsの作成ガイド](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices#evaluation-and-iteration)
- 用途別のルールは適用パスと読込条件を確認する。[Claude Codeのパス別ルール](https://code.claude.com/docs/en/memory#path-specific-rules)
- 別コンテキストで動くエージェントとツール制限を独立レビューに利用する。[Claude Codeのサブエージェント](https://code.claude.com/docs/en/sub-agents) 項目ごとのJSON、レビューの合格条件、記録の保存先はこのリポジトリで定める。

## 現行の検証入口

作業ルートで実行し、結果と終了コードを記録する。合格後の現行状態はレビュー記録も照合する。

```text
python .claude/skills/review-skill/scripts/check_skill_review_consistency.py
python .claude/skills/review-skill/scripts/skill_review_gate.py --all --strict
bash .claude/skills/harness-compliance-audit/scripts/harness_check.sh
```
