# 決定（CR-196: 自前と Anthropic のレビュー skill を比べて寄せる）

根拠の数字は comparison.md、対応表は inventory.md、全文読みは full-read-1〜4.md。

## 決めたこと

skill は消さず、まとめもしない。点数の要らないふだんの欠陥探しは公式に任せ、自前の観点は公式が読む REVIEW.md に書く。自前の skill は、公式に無い働き（点数、固定した写し、記録、commit の門、分野の軸）のために残し、使い分けの表と起動文の正本は `.claude/agent-separation.md` の「レビューの選び方」に置く。各 skill には「この skill を使う時」と正本への参照だけを書き、docs/pages/skills-index.json には 1 段落の案内を書く。

消さない理由:
- 自前は、A・B・C で公式と同じか上の検出だった。D は、古い書き方と食い違いで公式が上の組み合わせがある（古い書き方は review-skill・harness-compliance-audit より、食い違いは skills-audit より上）。
- 自前の費用は、F1 と F3 では公式の半分ほど、F2 では 1〜4 割安い。
- 消しても検出は増えず、点数・記録・門・機械検査が無くなる。

公式をふだんの入口にする理由は 2 つある。Claude が自分で起動できること（review-changes・review-implementation・review-ops は手動専用）と、モデルの版に合わせた直しを公式が続けることである。

## 場面ごとの使い分け

起動文は、試験と同じ `/code-review medium --include-nits --include-pre-existing --max-findings all <対象>` にする。以下「公式の起動」と書く。

| 場面 | 使う物 | 対象の決め方 |
|---|---|---|
| コードか script を変えた。review-gate の工程の審査はしない | 公式の起動を 1 回。commit の後、push の前 | `origin/main...HEAD`。push した後に見る時は `<課題の最初の commit>^..HEAD` |
| 工程ごとに進める作業（review-gate の実装の工程がある） | review-gate だけ。公式を重ねない | その工程の成果物 |
| 変更に点数と判定が要る、読む物を固定したい | `/review-changes`（利用者が起動） | 差分 |
| ディレクトリ全体の欠陥の一覧が要る | 公式の起動 | そのパス |
| 全体を点数・マネタイズ・ペルソナ・UX まで見る | `/review-implementation`（利用者が起動） | プロジェクト |
| 運用 script に点数・性能の軸が要る、git に無い設定や手順書を見る | `/review-ops`（利用者が起動） | そのファイル |
| skill を作った・変えた | review-skill（門。今までどおり必須） | その skill |
| CLAUDE.md・規則・hook などを変えた直後 | harness-compliance-audit（今までどおり） | 変えたファイル |
| モデルの版を変えた、指示の file を大きく変えた、四半期の点検 | prompt-audit（下の節） | 指示の file の全部か、変えた範囲 |
| 全 skill の仕分け、一覧の費用 | `/skills-audit`（利用者が起動） | 全 skill |
| 変えたコードを整理して直す | `/simplify` | 作業ツリー。当てた差分を読んでから commit する |
| 作る前に、要るかを決める。指摘で膨らむのを止める | minimal-first-development の節 A・C | 計画 |

文書だけの変更に公式の起動は使わない。公式の起動は新しい門にはせず、結果に点数も付けない。

## 組ごとの決定

| 組 | 規則の結論 | 決定 | 自前に残す物と理由 |
|---|---|---|---|
| A 変更差分 | 試験の質は自前、ほかは公式 | 公式に自前の観点を足す | review-changes: 点数と、固定した写しだけを読む分離。review-gate: 工程の合否と must_pass（門は変えない） |
| B 実装の全体 | 試験の質は自前、ほかは公式 | 公式に自前の観点を足す | review-implementation: マネタイズ・ペルソナ・UX と 100 点の採点。公式にこの軸は無い |
| C 運用 script | 運用性は自前、ほかは公式 | 公式に自前の観点を足す | review-ops: 性能の軸と 100 点の採点 |
| D 指示の文面 | skill の作りは自前、古い書き方と食い違いは公式 | 公式に自前の観点（起動文の 1 文）を足す | 検出でなく働きで残す。review-skill: commit の門が読む記録と点数。harness-compliance-audit: 変えた直後の機械検査。skills-audit: 段分けと一覧の費用の検査 |
| E 作りすぎ | 差なし | 作った後の整理は公式、作る前の判断は自前 | minimal-first-development: 節 A・C に当たる物が公式に無い。節 B はコード以外の物も数える |
| F 評価の仕組み | 走らせていない（手順の文で比べた） | 自前を残し、用途で分ける | 下の節 |
| G 文面以外の harness | 走らせていない（説明と手順の文で比べた） | 自前を残す | harness-setup-review: 選択記録との突き合わせ。harness-placement-review: 置き場の判定。`/doctor`・`/skill-doctor` は利用者の環境を調べ、どちらの入力も受け取らない |
| H 分野の採点 | 公式に同じ仕事の物が無い | 自前を残す | 記事・提案書・仕様書・スライドなど 20 本。全文読みの直しだけ |

`/security-review` は安全の検出が `/code-review` と同じで費用が高いので、ふだんの手順には入れない。`/code-review ultra` は有料で cloud に送るので、利用者が自分で起動する時だけ使う。

### 組 F の比べ方

skill-creator（SKILL.md と agents/ の grader・comparator）、claude-api の build-eval の手引き、blind-eval-harness の SKILL.md を読んで比べた。

- 重なる所: 出力の採点。skill-creator の comparator と build-eval の「Pairwise blind comparison」は、どちらの skill・版の出力かを伏せて 2 つを比べる。
- blind-eval-harness だけにある所: 伏せる相手と物が違う。サンプルを中立の名前に写し、正解表の場所を実行役に知らせず、読んでよい範囲を役ごとに分け、採点役には中立の名前の正解だけを渡す。
- 分け方: 2 つの版のどちらが良いかは skill-creator の comparator、API を使うアプリの評価は build-eval、サンプルの正体を採点役と実行役に隠した精度の検証は blind-eval-harness。

## REVIEW.md（repo の直下）

公式の決まりでは、origin の既定 branch の直下の REVIEW.md を `/code-review` が読む（2.1.333 以降。https://code.claude.com/docs/en/code-review-local 、取得 2026-12-23）。節は Tests・Operations scripts・Size of the change の 3 つで、試験で使った文のまま置く。英語なのは試験で確かめた文だからである。`.claude/doc-audience.json` にエージェント向けの文書として足す。3 節の文は A・B・C の全部の腕で確かめた（comparison.md）。

## skill に入れる文

使い分けと誤りの元の直しは、`.tmp/work/cr196/route.py` に旧と新の文で書いた。当てた後の差分は `.tmp/work/cr196/after.diff`。

- review-changes: 使い分けの節。差分の外にある既存の試験を渡す手順（誤り 2 件の元は、既存の試験が渡らず「試験が無い」と書いたこと）。【必須】の使い方。
- review-implementation: 使い分け。【必須】と優先度の使い方（誤り 2 件の元は、文書に無い機能の不足を高い優先度で書いたこと）。
- review-ops・harness-compliance-audit・skills-audit・minimal-first-development: 使い分けの文だけ。
- review-gate の誤り 2 件（README に脅威の範囲が無いことを must_pass の不合格にした）は、門の条件なので直さない。下の新しい課題に入れる。

【必須】と優先度の文は、報告の「次のアクション」の並びを決めるだけで、軸・配点・判定表は変えない。

## prompt-audit の回し方と、比べ直すきっかけ

`.claude/skills/_shared/compliance-roadmap.md` の「再監査手順」の次に 2 つの節として足す。文は route.py の最後の項。台帳の原則 `claude-md.prompt-audit` は、手順と 1 回目の報告（CR-194）があるので adopted にし、evidence に compliance-roadmap.md を足す。

## 全文読みの指摘の扱い（31 本）

### 当てる物: 採点と動きを変えない直し

- 事実の古さ・参照の誤り: full-read-1 の H1〜H4・M5・M12、full-read-2 の 1〜4、full-read-3 の F1・F2・F8・F11、selection-flow.md:82 の `target=`、review-blog の原本の早見表の 105 点
- 食い違い: full-read-2 の 8、full-read-3 の F3・F7・F12・F14
- 書き方と報告の件数: full-read-1 の M9・M10、full-read-2 の 7、full-read-3 の F13・F17・F18・F20
- F18 は、同じ定義の写しを持つ select-slop-viewpoints の viewpoints.json にも同じ直しを当てる。写しには前から抜けていた 1 文（CT-05 の例外）があるので、それもそろえる

### 当てる物: 採点の中身が変わる直し（1 件だけ）

- full-read-2 の 5。business-idea は「TAM/SAM/SOM は扱わない」と決めているのに、review-business-idea はその有無を採点していた。決まりを守った企画書ほど点を失う。計画の段 3 の「動きを変えない直しだけ」から外れるが、利用者の常時の決まり KH-0012（採点基準と採点対象が矛盾したら、矛盾しない設計に直す）に当たるので当てる。配点の 15 点と判定表は変えない。

### 当てない物

新しい課題「レビュー skill の全文読みで残った指摘を決める」に、次を一覧で移す。

- 全 skill の採点の基準（skill-quality.json）を変え、75 本の記録が失効する物: full-read-1 の H5・M1〜M3。これと一緒に決める物: M4、full-read-2 の 14・15、full-read-3 の F15・F16
- 門・承認・禁止・合否・減点の条件に関わる物: full-read-1 の H6・M6〜M8・M11、full-read-2 の 6・10・11、9、12 のうち原本の例 3・例 4、full-read-3 の F4〜F6・F9・F10・F19、review-gate の誤り 2 件
- 関連の file の flag: CLAUDE.md:109、`workflows/content-creation/review-slides.md` に残る make-slide.md の名前（版の番号と絶対ルールの番号も一緒に直す必要がある）
- full-read-4: F1・F3 は CR-175（節 C に残る軽い指摘を直す）に既にある。F2 は CR-175 の note に足す
- 確度 Low: 報告に残す

agent-separation.md の 87 行と 96〜105 行は、使い分けの表を足す時に一緒に直す。

## 他のリポジトリへの反映

対象ごとに、同じ skill を持つかを見て、当てはまる直しだけを写し、当てはまらない時は理由を記録する。
