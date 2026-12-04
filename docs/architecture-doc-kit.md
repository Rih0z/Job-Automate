# アーキテクチャ文書キット: 図で仕組みが分かる文書を、出典つきの観点で作る

[← README.md](../README.md)

アーキテクチャの概要や、部品の関係・データの流れ・処理の分かれ道・設計の決定を、読み手が図で理解できる文書にするための手引きです。使う skill は `architecture-diagram-docs` です。手順の本体は skill の `SKILL.md` にあり、この文書は「いつ使うか」「何が入っているか」「他のプロジェクトへの入れ方」だけを書きます。

## 1. 目的

文章と表だけの設計文書では、読み手が部品のつながりやデータの順序を頭の中で組み立てるしかなく、仕組みの違いや設計の判断を追えません。一方、図を足すだけでは、題も凡例も矢印のラベルも無い「箱と線」になりがちです。このキットは次の 3 点でそれを防ぎます。

- **観点は出典つきの JSON**: 良い文書・図の条件 143 項目を、Google Tech Writing・C4 model・arc42・ADR・W3C（WCAG）・OpenSSF・Anthropic・OpenAI・Google の公開資料と skill、図の種類の描き方の資料（Wikipedia・Mermaid）と公開の図の skill から、逐語の引用つきで `criteria/doc-practices.json` に持つ。必須（`must_pass`）と推奨を分け、判定のしかたも書いてある
- **描く前に問いを決める**: この文書で答える問いと、読み手テストの問い・正答を、作る人とは別のエージェントが先に決める
- **機械の検査と、別エージェントの確認**: HTML の決まり（外部から読まない・代替テキスト・参照先の実在・タブ）は検査 script、読み手が図だけで答えられるかと事実の照合は別のエージェントが確かめる

## 2. 入っているもの

| ファイル | 役割 |
|---|---|
| `.claude/skills/architecture-diagram-docs/SKILL.md` | 手順（問いと読み手 → 図か文か → 骨組み → 図の種類 → 事実 → 描く → 決定 → 検査 → 同期） |
| `criteria/doc-practices.json` | 観点の正本（出典・逐語の引用・判定のしかた・vendor の skill から採った所と採らなかった所） |
| `templates/concept_diagram.html` | 1 概念 1 枚の図の HTML の雛形（タブ・dark mode・凡例・決定の欄・出典の欄） |
| `templates/diagram_types.html` | 図の種類（フローチャート・データフロー図・状態遷移図・シーケンス図）の部品集。属性つきの svg を写して使う |
| `templates/architecture_overview.md` | アーキテクチャの概要文書の章立ての雛形 |
| `scripts/check_diagram_html.py` | 図の HTML の検査（検査の一覧は SKILL.md の手順 8-1。図の種類の属性の検査 E11〜E15 を含む） |
| `scripts/check_doc_practices.py` | 観点 JSON の検査（構造・参照・逐語の引用・sha256）と出典の取り直し |

## 3. 他のプロジェクトへ入れる

### 依頼して入れる（推奨）

1. 入れたいプロジェクトの直下に、このリポジトリを `.setup-automate/` という名前で clone し、`.gitignore` に登録します（手順の詳細は [setup-guide.html](setup-guide.html)）
2. `.setup-automate/` の中で Claude Code を起動し、「親ディレクトリに、アーキテクチャ文書キットを入れて」のように依頼します
3. 取り込む要素の選択で「アーキテクチャ文書キット」（由来台帳 `provenance.json` の `architecture-doc-kit`）を選びます

### 手でコピーする

`.claude/skills/architecture-diagram-docs/` とこの文書をコピーし、Claude Code を起動し直します。依存は Python 3.8 以上だけです（標準ライブラリのみ）。図の HTML の検査は git の追跡を見るので、git の repo の中で使います。

## 4. そのまま貼れるルール

```markdown
## アーキテクチャの文書・図を作るとき

- 概要文書・構成図・データフロー図・フローチャート・設計の決定は `architecture-diagram-docs` skill の手順で作る（観点の正本は同 skill の criteria/doc-practices.json）
- 描く前に、その文書で答える問いを 1 文で決め、読み手テストの問いと正答を作る人とは別のエージェントに作らせて残す
- 図の HTML は check_diagram_html.py を通し、読み手テスト（文脈を持たない別のエージェントが図だけで答える）と事実の照合（別のエージェント）を経てから確定する
- 図が引くコードを変えたら、同じ commit で図も直す
- repo に要る文書の組は、repo の `.claude/doc-tier.json`（T1〜T3）で宣言した段で決める。宣言が無ければ推測せず利用者に聞く
```
