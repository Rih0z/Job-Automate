# 常時読み込む指示と用途別の手順を見直す

優先度 P2
長期計画: `docs/pages/roadmap.json`（通し順位 15）
関連: issue/anthropic-04.md、issue/anthropic-06.md（先行課題）、issue/anthropic-09.md（この票を先行課題に挙げる票）、.claude/skills/_shared/compliance-status.json#CR-77（課題の置き場を決める）、.claude/skills/_shared/compliance-status.json#CR-100（公式の新しい原則の評価。この票へ渡した物がある）、.claude/skills/_shared/compliance-status.json#CR-192（CR-100 の partial の行を閉じる）

## 現状と問題

`CLAUDE.md` は143行で、スライドや記事の作成、他プロジェクトへの移植、レビュー運用の案内が同居する。`review-skill` は skill 専用なので、このファイル自体の記述を用途ごとに移し、既存ルールの適用が維持されたことを確かめる経路が弱い。

## 完了条件

各段落の適用機会を確認し、全作業に必要な指示を CLAUDE.md に残し、用途別手順は対応スキル、ディレクトリに固有の指示はパス付きルールから読めるようにする。典型的な作業で必要な手順に辿れ、無関係な作業で読込が増えないことを確認する。

台帳（.claude/skills/_shared/compliance-status.json の principles）の次の 6 行を、adopted か、理由を note に書いた別の status にし、`cr` がこの票を指す行を 0 にする（CR-192〈一部だけ守れている公式原則の残りを直す〉から 2026-12-23 に引き継いだ）: claude-md.include-exclude・claude-md.line-necessity・claude-md.move-procedures-out・claude-md.on-demand-goes-to-skills・claude-md.overspecified-prune-or-hook・claude-md.contradictions-picked-arbitrarily。

[Anthropic公式ガイド](https://code.claude.com/docs/en/memory)

## 進捗（2026-11-25）

状態は入口を先行実施。共通のレビュー規則を [AGENTS.md](../AGENTS.md) に置き、[CLAUDE.md](../CLAUDE.md) の `@AGENTS.md` から取り込む。CLAUDE.md を置かない一時リポジトリでも `codex debug prompt-input` で共通ルールの読み込みを確認した。残る段落の読込条件・用途別の再配置と、典型タスクでの適用確認は未実施。

## CR-100 から渡された物（2026-12-19）

CR-100 は、2026-12-16 の公式の記事「Rethinking Claude Code best practices」と公式 docs で、このリポジトリの決まりを見直した。利用者の依頼の原文は「re thinking claude code bespractice https://claude.dev/blog/rethinking-claude-code-best-practices/ を読んで、本リポジトリのベストプラクティスを見直して」。そのうち、CLAUDE.md の整理にあたる次の物をこの票で直す。判定の記録は .claude/review-history/compliance/2026-12-19-cr100.json（CR-100 の手順 4 で作る）。

- 大きさ: CLAUDE.md と AGENTS.md は、改行を除いて 2 ファイルで 24,291 字（2026-12-19 の CR-100 の手順 3 の後。CLAUDE.md 19,335・AGENTS.md 4,956）で、400 字を超える行が 16 ある。行数は目安の 200 行を下回るが、公式は 200K window で 1 ファイル 40,000 文字から /status に警告を出すとする。台帳の claude-md.line-necessity・move-procedures-out・on-demand-goes-to-skills・overspecified-prune-or-hook・include-exclude の 5 件を、この理由で partial に下げた。段落ごとに、毎回要るか・skill や hook へ移せるかを分類する。
- CLAUDE.md:93（skill は自己完結にする）と :95（評価基準を workflows/ の review-*.md に置く）、.claude/agent-separation.md:114 の食い違い。:95 に頼る物は、agent-harness-bootstrap の provenance.json の review-commands（workflows/ の review-*.md を写す）と、review-implementation の SKILL.md:49・:103 のように中身を埋め込む少数の skill である。SKILL.md が workflows/*/review-*.md を参照する skill は 17 あるが、多くは採点の正本を自分の references/ か SKILL.md に持ち、workflows の md は元のプロンプトとして参照するだけである。workflows/README.md の「作成とレビューのプロンプトをペアで置く」手順との分担も一緒に決める。
- CLAUDE.md:47（エラーが直し先を明確に示す単純な修正は、そのまま直す）と :56（コードを書く作業は工程を順に通る）の食い違い（台帳の claude-md.contradictions-picked-arbitrarily）。解き方の候補は (1) :47 の単純な修正も :56 の工程に乗せる、(2) review-gate の SKILL.md:144 と同じく、docs 以外に影響しない誤字だけを例外にする、の 2 つ。どちらもゲートを弱めない。工程を省ける範囲を広げる直しはしない。
- AGENTS.md:14 の長い段落（commit と push の決まり）の分け方。

## 正本の docs（2026-12-19）

この課題の正本の docs は docs/pages/design-philosophy.json の節 harness-building に置く。

## 長期計画と配下スキルへの反映

先行課題は [anthropic-04](anthropic-04.md)、[anthropic-06](anthropic-06.md)。

1. CLAUDE.mdの段落を利用タスクと読込条件に対応付ける。
2. 必要に応じてスキルやパス付きルールに移し、入口から辿れる状態を保つ。
3. `.claude/skills/` 配下の既存スキルにも反映する。初期対象は `agent-harness-bootstrap`、`harness-setup-review`、`harness-compliance-audit`、`skill-authoring-guide`。配下全体を棚卸しし、適用する変更と検証結果、または適用外理由をスキル単位で記録する。
4. [構造化レビュー観点](criteria/anthropic-07.json) と適用する公式原則JSONを参照し、テストや実行評価の結果を実装担当とは別のエージェントが照合する。独立レビューの判定と証拠を保存し、指摘を修正した版を再レビューして完了とする。
