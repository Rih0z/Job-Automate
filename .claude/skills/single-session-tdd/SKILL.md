---
name: single-session-tdd
description: "単一セッションで回すテスト駆動開発(TDD)ワークフロー。仕様確認→(曖昧ならユーザーに質問)→設計→テスト設計→テスト実装(Red)→実装(Green→Refactor)の順を強制し、各ゲートで review-gate skill の別エージェントによる独立レビューを受け、PASSするまで次工程に進まない。ハードコード・テストごまかしの検出例つき。Use when the user asks to 'TDDで進めて', 'テスト駆動で開発して', 'テストファーストで実装して', or when starting implementation work in a project that mandates TDD. 3ターミナル分離で回す場合は three-agent-tdd-workflow、工程ごとの別エージェントのゲートが要らない通常の開発は test-first-development を使う。"
metadata:
  provenance: author-preference
  version: "1.4"
---

# single-session-tdd — 単一セッションTDDワークフロー

3ターミナル分離(`three-agent-tdd-workflow`)を使わず、1つのClaude Codeセッションで開発を回すときのTDDプロトコル。レビューの客観性は `Agent` ツールによる別エージェント委譲(`review-gate` skill)で担保する。

基本のサイクル（要件台帳への記録 → 失敗するテスト → 最小の実装 → 整理 → 証跡を付けて完了）、テストを消さない・緩めない規則、TDD の観点（`criteria/tdd-practices.json`）は `test-first-development` skill にある。この skill はその上に、工程ごとの別エージェントのゲートを足す。

## 前提条件
- プロジェクトにテスト実行コマンドがある (`package.json` の `scripts.test`、`pytest`、`go test` 等)。無ければ最初のタスクでテスト基盤の導入を設計に含め、ユーザーに確認する。
- `test-first-development` skill と `review-gate` skill が存在する (`.claude/skills/test-first-development/`・`.claude/skills/review-gate/`)。レビュアー agent は `readonly-reviewer` (`.claude/agents/readonly-reviewer.md`) が望ましいが、無くても下記のフォールバックで進める。
- `.claude/skills/review-gate/` と `.claude/agents/readonly-reviewer.md` はこの repo の構成。他の環境では同等のレビュー skill と、書き込み禁止の独立レビュアーを用意して読み替える。
- 他プロジェクトへコピーした場合、`review-gate` と観点 JSON が無ければ先に用意する (無いままゲートを通過扱いにしない)。

## 必須の順序(実装タスクごとに繰り返す)

**設計 → テスト設計 → テスト実装(Red) → 実装(Green→Refactor)** の順に進める。**PASSするまで次工程に着手しない**。工程を飛ばしたことに気づいたら、飛ばした工程まで戻してやり直す。

用語: 工程名は**テスト設計**、その成果物として設計書に書く節名は**テスト戦略**。

1. **仕様確認**: 依頼の要件を test-first-development の要件台帳に原文で記録し（同 skill の手順 1。要件が 1 件で 1 回の依頼で終わる時は省いてよい）、仕様書・設計書の該当箇所を読み、期待される振る舞いを特定する。仕様に書かれていない・曖昧な点があれば、**実装で勝手に決めずユーザーに質問して仕様を確定させる**。仕様を書いた/変えたら → review-gate: spec
2. **設計**: 設計・スキーマ・APIを書く。ここではまだゲートを回さない(テスト設計まで書いてから1回でまとめて審査する)。
3. **テスト設計**: 設計書に機能ごとの「テスト戦略」節を書く(内容は下記)。テストコードはまだ書かない。→ review-gate: design(設計ゲートはここで**1回だけ**回し、設計とテスト戦略の節をまとめて審査する。`test_strategy` は must_pass なので、テスト設計を書く前に回すと必ずFAILする)
4. **テスト実装(Red)**: テスト戦略どおりにテストコードを書き、実行して失敗することを確認する(構文・import・設定の誤りで落ちたものは Red ではない。test-first-development の手順 3)。**失敗ログ(コマンドと出力)を証跡として残す**。テストはプロジェクトのテストコマンド (例: `npm test` / `pytest -x`) で実行し、実行したコマンド・失敗したテスト名・失敗メッセージを、PR本文または変更計画の「Red確認」欄 (無ければ作業メモ) に貼る。→ review-gate: test(PASSしてから実装に入る)
5. **実装(Green→Refactor)**: テストを通す最小限の実装をし、テストが通ったままコードを整理する。→ review-gate: implementation(PASSしてからコミット)。PASS したら、確かめたコマンドと出力を証跡にして台帳の要件を passing にする(test-first-development の手順 6)。
6. **デプロイ前**: → review-gate: release

### テスト設計で決めること(成果物は設計書の「テスト戦略」節)

機能ごとに次を書く。ここで決めていないケースをテスト実装工程で足さない(足したくなったら設計に戻して design ゲートを再実行する)。設計書を持たない小さな変更では、変更計画・issue・PR本文の該当段落をこの節の代わりにしてよい(1機能なら1節でよい)。

- **何を検証するか**: 正常系・異常系・境界値のケース一覧
- **テスト名**: 仕様の文として読める形(「〜のとき〜になる」)で先に決める
- **期待値とその導出**: 期待値を仕様から独立に導く(実装を動かした出力を正解として採らない)。計算を伴う値は導出過程も残す
- **自動テストにしない範囲**: E2E・手動確認・目視に回す項目と、そうする理由

禁止事項（テストを先に書く・Red を確かめる・機能単位で小さく回す・テストを緩めない規則は test-first-development のとおり。ここではゲートに関わるものだけを足す）:
- テスト戦略の節がPASSしていない状態でテストコードを書き始めること。
- Redの失敗ログ(コマンドと出力)を残さずに test ゲートへ進むこと。失敗ログのないテストは後付けと同じ扱いにする。
- 自分の成果物を自分でレビューして通過扱いにすること。

## 使用例

ユーザー: 「手数料計算を TDD で追加して」
1. 仕様確認: 手数料率の端数処理が仕様に無い → 実装で決めず「端数は切り捨てか四捨五入か」とユーザーに質問し、回答を設計に書く。
2. 設計とテスト戦略 (ゼロ円、境界、負数の異常系を列挙) → review-gate: design が FAIL (期待値の導出が無い) → 導出を追記して再レビュー → PASS。
3. テスト実装: `npm test` で赤を確認しログを残す → review-gate: test → PASS。
4. 実装 (最小) → 緑 → 整理 → review-gate: implementation → PASS → コミット。

## テストカバレッジの最低ライン

- 正常系(ハッピーパス)
- 異常系(バリデーション失敗・認可失敗・外部依存の失敗)
- 境界値(ゼロ件・空データ・上限・期間や数量の端・ドメイン固有の境界)
- 副作用(DB・API呼び出し等)はモック/スタブで分離する

## ハードコード・テストごまかしの検出

実装とテストを書いたあと、必ず見直す。典型は (1) テストケースの値をそのまま返すハードコード、(2) アサーションを緩めて通すこと (例: 件数が 0 より大きいことだけを見る)。NG / OK のコード例は [references/cheat-detection.md](references/cheat-detection.md) を読む。

## 独立レビューの回し方

- 各工程の完了時に `review-gate` skill の手順で `Agent` ツール(`readonly-reviewer`。未定義なら `general-purpose` + 書き込み禁止の明記)を起動し、観点JSON(criteria/*.json)に基づくレビューを受ける。
- レビュアーには対象ファイルのパスだけを渡し、自分の実装意図・言い訳を渡さない。
- FAILなら修正して再レビュー。PASSするまで次工程に進まない。不合格の後の進め方は、共通の規則（`.claude/skills/_shared/review-conflict-policy.json` の loop_policy）に従う（このファイルが無い環境では、不合格なら修正して再レビューする。回数で止めない）。
- design と implementation のゲートでは、手元で起動する CLI・スクリプト・静的な生成器なら `profile: local-cli` を宣言する。implementation の local-cli は、設計書（無ければ変更計画・issue の節）に脅威の範囲（入力を書く人、出力を読む人、防ぐもの、範囲の外）があることを前提に採点する。
- レビュアー agent が起動できない・応答しない場合: `general-purpose` で再試行し、それも不可ならゲートを通過扱いにせず、その旨をユーザーに伝えて判断を仰ぐ。`review-gate` skill が無い場合も同様 (自己レビューで代替しない)。
- 各ゲートの報告は次のテンプレートで 1〜3 行にする。

```
ゲート名: PASS / FAIL
根拠: レビュアーが引用した箇所 (ファイル:行)
FAILなら修正内容: 何をどう直して再レビューするか
```

- レビュアーが観点定義の抜け漏れを指摘したら、criteria JSONを更新してコミットする(スキルは育てるもの)。
- この順序の強制はレビュアーの判定に依るので確率的で、機械的に保証されるものではない。決定的な検査にする案は、Job-Automate リポジトリでは `.claude/skills/_shared/compliance-status.json` の findings（CR-12・backlog）にある。他のプロジェクトで使う場合はこの参照を読み替える。

## 更新履歴
- 1.4: 前進の例外（重大な指摘の無い FAIL を処置して進む）と、3 回続けて FAIL した時の見直しの文を除き、不合格の後の進め方を共通の規則（loop_policy）を指す 1 行にした（CR-81 の段 1）。
- 1.3: 3 回続けて FAIL した時に利用者へ報告する規則を、審査の仕組みの見直しに替えた。重大な指摘が残っていない FAIL は処置して進む例外を明記し、design・implementation のゲートで local-cli を宣言する決まりを足した（CR-81）。
- 1.2: 基本のサイクルと TDD の観点を test-first-development に移し、この skill は工程ごとのゲートを足す層にした（CR-56）。
- 1.1: コード例を references/ に分離、ゲート報告のテンプレートと前提の注記を追加。
