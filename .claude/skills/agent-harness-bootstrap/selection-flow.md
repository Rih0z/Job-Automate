# Step 0: 由来別の取捨選択（selection flow）

SKILL.md 本体の生成手順 Step 0 から参照する supporting file。対象がこのリポジトリ以外の別ディレクトリ / 別リポジトリの時に実行する。**Step 0 は省略しない**（対話が取れない時は `default_selection` で記録を生成する = 非対話扱い）。例外はこのリポジトリ自身の CLAUDE.md の生成・剪定で、移植ではないので Step 0 を行わない（SKILL.md の Step 0 の節と同じ）。

目的: このリポジトリには **Anthropic 公式ベストプラクティス由来の要素**と**著者の運用嗜好**（issue フォルダ管理・handoff 規約・並走 recheck 等）が同居している。両者を混ぜたまま他環境へ写さないため、要素ごとの由来を `provenance.json` で分け、**何を取り込み何を取り込まないかをユーザーが決める**。

## 0-1. 台帳の読込

`provenance.json` を Read する。`elements[]` の各要素は `provenance` と、その level の `default_selection`（要素側に `default_selection_override` があればそちら）を持つ。付随物は `skills[]` / `commands[]` / `files[]`（skill が参照する共有ファイル等）に列挙されており、要素を採用する時はこれら全てをコピーする。

## 0-2. 由来別に提示する

**最初に第一原則を示す**: 群 A〜D より前に、要素 `orchestrator-first-principle` の `summary` と、template.md の同じ id の節を見せ、1 問で聞く（選択肢は「入れる（推奨）」「入れない」）。由来は著者嗜好で既定は非採用なので、答えが無ければ入れない。群 C の問いには重ねて出さない。移植元の `.claude/local-targets.json` に載っている対象（運用者自身の対象）だけは、聞かず、対話できない時も入れ、`decided_by: "user"` と、決めた指示を `note` に書く。この file が無ければ、この例外を使わず、ふつうに聞く。選ばれたら、CLAUDE.md の一行サマリの直後に置き、スケール調整で落とさない。

要素を次の 4 群に分けて提示する。群ごとに 1 表（列: id / 要約 / 依存 / デフォルト）。要素の要約は台帳の `summary` をそのまま使い、言い換えない:

| 群 | 該当 | 提示の仕方 |
|---|---|---|
| A | `provenance: official` | 「必ず採用（外せない）」— Anthropic 公式由来は全て取り込む。`provenance-check.sh` C11 が `selected: false` を拒否する |
| B | `provenance: official-derived`、および `default_selection_override: recommend` を持つ要素（例: `numeric-target-single-sot`） | 「推奨（事前チェック済み）。外すものがあれば申告」 |
| C | 上記以外の `author-preference` / `third-party` / `domain-prompt` | 「**デフォルト非採用**。取り込むものだけ選択」 |
| D | `repo-specific` / `portable: false` | 「本リポジトリ固有のため移植不可」（提示のみ・選択肢に含めない） |

群 C は要素数が多いので `kind` ごと（principle / process / rules / hooks / skill / command / asset / claude-md-section / skill-group）に小分けして提示する。`domain-skills-group` は先に業務カテゴリ（business-planning / content-creation / ops-management / research-intelligence / design・mcp）で該当有無を聞き、該当カテゴリの skill だけを個別に提示する。

改善のループ（気づいた問題を記録し、直し、決まりに入れ、効いたかを確かめ、移植元へ返す流れ）の要素のうち、群 C の 6 つは、[improvement-loop.md](improvement-loop.md) の表を見せて、群 C の最初に 1 問で聞く。選択肢は「組で入れる」（6 つ全部）・「一部を選ぶ」・「入れない」で、既定は「入れない」。「一部を選ぶ」の時だけ、6 つを群 C の聞き方で聞く。この 1 問は群 A・B の採否を変えない（外した群 B の要素は、組で入れても外したまま）。この 6 つは、後の群 C の問いには出さない。再同期では、この 1 問を出さず、新しい要素だけを示す（0-6）。前に `claude-md-response-rules` を選んだ対象では、`claude-md-discovery-log` はそこから分けた要素なので、前の選択と `decided_by` を引き継ぎ、分けた事を伝える（前に外した対象には再提案しない）。

## 0-3. 選択を取る

- **対話が可能な時**: `AskUserQuestion` を使う。ツールの制約は **1 回の呼び出しで最大 4 問・各問の選択肢は 2〜4 個・header は 12 文字以内**なので、群 C は「4 択 × 最大 4 問 = 1 呼び出し」を単位に分割し、**先に問数と呼び出し回数の見込みを 1 行で宣言**してから始める（例: 「著者嗜好 30 要素 → 8 問・2 呼び出し」）。選択肢の label は要素 id、description は台帳の `summary` を使う。`multiSelect: true`。群 B は、表を見せた後に「外す要素はあるか」を 1 問で聞く。選択肢は「全部採用する」と「外す物がある」の 2 個にし、後の方なら、外す要素の id を自由な文で受ける（群 B は選択肢の上限より多いので、要素を選択肢に並べない。群 A は聞かない）。
- **Step 0 の質問はメインセッションで行う**: `AskUserQuestion` は Agent ツールで起動した subagent 内では使えない。本スキルが subagent や `context: fork` で走っていて利用不可を検知した場合は、default で進めずに「Step 0 の選択が必要」と親セッションへ返す（ユーザーがいるのに非対話扱いにしない）。
- **対話が不可能な時**（メインセッションで `AskUserQuestion` が利用不可 / エラーを返す・headless 実行・ユーザー応答が得られない）: `default_selection` のみ採用する（A = 採用、B = 採用、C = 非採用、D = 除外）。**この場合は最終報告の冒頭に「著者嗜好要素はデフォルト非採用で生成した。`harness-selection.json` を編集して再実行できる」と明記する**。第一原則を入れなかった時（0-2）は、続けて「第一原則（`orchestrator-first-principle`）も入れていない。推奨なので、入れるかを決めてほしい」と書く。推測でユーザーの好みを補わない。
- **依存関係の検証**: 選んだ要素の `depends_on` に非選択の要素があれば、その組合せは成立しないことを示して**選び直させる**（例: `session-restore-hook` を選ぶには `handoff-management` と `issue-lifecycle` と `hooks-reference-set` が要る）。`soft_depends_on` は**警告のみ**で成立させ、台帳の `note` に従う縮退形で採用する。
- **改善のループの切れる段**: 確定の前に、improvement-loop.md の表の段ごとに、要る要素のうち、選ばず、その働きの全部を対象が自分で持つわけでもない物を探し、欠けのある段を「段 6（決まりへの反映）が切れる: 欠け `knowhow-ledger`。次の作業が同じ誤りをする」の形で 1 行ずつ利用者に示す。示すだけで、選び直しを求めない。「入れない」を選んだ時（6 つとも選ばない時）だけは「改善のループは入れない」の 1 行でよい。対象が自分で持つので欠けに数えない要素は、「段 1（発見）は対象の `<置き場>` が受け持つ」と示し、選択の記録のその要素の `note` にも置き場を書く（書いていないと、突合レビューが混入と数える。置き場が要素の契約と同じ時の扱いは improvement-loop.md）。再同期でも、新しい要素を決めた後に同じ行を示す。対話できない時は、最終報告の「由来別の選択結果」に同じ行を書く。
- **「全部入れて」への対応**: ユーザーがそう言った場合も群 D は入れない。群 C を全採用する時は、要素数と生成される rules / hooks の量を 1 行で示した上で確定する（過剰生成に気付く機会を残す。スケール調整の原則と同じ）。
- **skill レビュー gate（`skill-review-gate-hook`）**: 群 C の hooks に入る。既定は取り込まない。取り込む場合も、`settings.json` への hook 登録（Stop・SessionStart・PostToolUse の `Write|Edit|MultiEdit|NotebookEdit`）と負債台帳の作成は対象 repo 側で利用者が行う。台帳は対象の skill 一覧から新規に作り、元の repo の台帳はコピーしない。

## 0-4. 決定を記録する

下書き dir（SKILL.md「起動と副作用」）の `.claude/harness-selection.json` に書き、Step 8 で対象プロジェクトの同じパスへ写す（再同期で対象の既存の記録を直す時は対象のファイルを直接直す。Claude Code はこのファイルを解釈しない・人間と本スキルが読む台帳。**移植チェックリストの実体はこのファイルであり、別のチェックリストは作らない**）:

```json
{
  "schema": "harness-selection/v1",
  "source": "<移植元の repo 名> .claude/skills/agent-harness-bootstrap/provenance.json (updated <台帳の updated>)",
  "decided_at": "2026-09-04",
  "decided_by": "user",
  "selections": {
    "official-claude-md-core": { "selected": true, "decided_by": "default" },
    "issue-lifecycle": { "selected": true, "decided_by": "user" },
    "handoff-management": { "selected": false, "decided_by": "user", "note": "単独開発のため不要" },
    "hooks-reference-set": { "selected": false, "decided_by": "scale", "note": "毎回実行したい規律が現時点で無い" },
    "domain-skills-group": { "selected": true, "decided_by": "user", "skills": ["review-blog", "slides-pro"] },
    "claude-md-review-skill-index": { "selected": false, "decided_by": "excluded" }
  }
}
```

- `source` の日付は台帳の `updated` を転記する（どの版の台帳で決めたかを残す）。
- トップレベル `decided_by` は `user`（対話で決めた）か `default`（非対話・default_selection のみ）。
- `selections` には**台帳の全要素**を載せる（選ばなかった要素も `selected: false` で残す。後で「あの観点は取り込めているか」と聞かれた時に、検討済みで外したのか未検討なのかを区別するため）。
- 要素側 `decided_by` は `user` / `default` / `excluded`（群 D）/ `scale`（Step 0 後のスケール調整で落とした）のいずれか。
- `skill-group` を `selected: true` にする時は `skills[]` に採用した skill 名を**必ず**列挙する（空・省略は不可。省略を全採用とみなさない — 「デフォルト非採用」の逆転を防ぐ）。
- 書いたら機械検証する: `bash <本スキル dir>/scripts/provenance-check.sh --selection <下書き dir の絶対パス>/.claude/harness-selection.json`（初回の移植では Step 8 で対象へ写すまで下書き dir にある。再同期で対象の既存の記録を直す時は対象のパス）（全要素の網羅・値域・`depends_on` 充足・repo-specific ⇔ excluded・skill-group の `skills[]` を検査。`soft_depends_on` の欠落は WARN として表示）。既定パスはスクリプトの位置から解決するので cwd はどこでもよい。移植元 clone が対象の直下にある時は、対象ルートで（`.setup-automate` は例。clone を置いた名前に替える） `bash .setup-automate/.claude/skills/agent-harness-bootstrap/scripts/provenance-check.sh --selection "$PWD/.claude/harness-selection.json"`。
- **対象側のコミット / gitignore**: `harness-selection.json`・生成 CLAUDE.md・`.claude/rules|skills|commands|settings.json`・採用した `files[]`（`workflows/software-development/` 等）は対象にコミットする。対象の直下に置いた移植元 clone（名前は自由。例 `.setup-automate/`）は `<名前>/` の行を、handoff 規約採用時は `.tmp/` の行を `.gitignore` に追加する（clone の行が無いと `--target` が違反にする。clone は名前でなく中身で見つける）。ただし標準では `.tmp/handoffs/` は追跡するので、`.tmp/` でなく `.tmp/*` と `!.tmp/handoffs/` の 2 行を書く（詳しくは operational-knowhow.md「handoff 管理」の同期と script の項。未追加なら Step 8 で追記し、最終報告に明記する）。対象が公開リポジトリか、公開か分からない時は、追跡する前に利用者に尋ねる。対話できない時は追跡せず、最終報告の要確認に書く。追跡しないと決めたら `.tmp/` の 1 行にし、理由を `handoff-management` の `note` に書く。
- **置き場を変える時は `path_map`**: 対象の配置の決まりで、契約のパス（台帳の `target_contract`・`files[]` など）と違う場所に置く時は、選択記録の一番上の階に `"path_map": {"<契約のパス>": "<対象の中の実在するパス>"}` を書く（例: `{".claude/scripts/handoff_lifecycle.py": "tools/handoff_lifecycle.py"}`）。`provenance-check.sh --target` は読み替えた先を検査する。空・文字列でない値・対象のルート・実在しない先は違反、対象の外と link の先は「未確認」になる。file は file に、ディレクトリはディレクトリに読み替える。`handoff-remind.sh` は自分と同じディレクトリの `handoff_lifecycle.py` を呼ぶので、2 本は一緒に移し、`settings.json` の SessionStart の command のパスも同じ場所に直す。検査は、登録のパスと script の中身を見ないので、突合レビューで読む。`.claude/settings.json` と `.gitignore` は、Claude Code と git が決まった場所だけを読むので読み替えない。CLAUDE.md は、読み替えても、選んだ要素の契約は決まった場所（ルート）の CLAUDE.md で判定するので、ルートに置く。

## 0-5. 以降の手順との接続

- Step 1〜8 は **selected な要素だけ**を対象にする。非選択の author-preference 要素は rules 条文・hooks・template のブロック・skills コピー・付随 `files` のいずれにも現れてはならない（「念のため」の持ち込み禁止）。
- `step8-step9-output-and-verify.md` の「採用セットの実生成」の 2（rules）の表には「要素 id」列がある。各条文は対応 id が selected の時だけ生成し、id 列の要素が全て非選択のファイルは作らない。
- 選択した要素の `target_contract`（台帳に定義された契約語句・ファイル・`@import`・`paths:`）を生成物に必ず含める。語句は言い換えずそのまま使う（`provenance-check.sh --target` が正規表現で検査するため）。語句を CLAUDE.md から取り込む file に置く時は、`@<パス>` だけの行（.md か .txt）を、最初のコードの囲みと塊の HTML より前に書く。それより後や文の途中の `@` の先にだけある語句は、読み込まれると確かめられないので「無い」とみなす。逆に、選ばない要素の語句は、文の途中やコードの中の `@` の先に残っていても違反になる。読み込ませないなら `@` を外して書く。`未確認` の行は、検査が中を見られなかった物（対象の外を指す取り込み・下の階の CLAUDE.md など）。違反の数には入らず、違反が無い時の終了コードは 3 になる。選ばない要素の決まりが残っていないかを読んで確かめるまで、合格としない（受け方は `harness-setup-review/SKILL.md` の手順 1）。
- `template.md` の各ブロックには対応する要素 id が `<!-- id: ... -->` で付いている。非選択 id のブロック（複数 id の行はその断片）は削除する。
- `rubric.md` の各項目には要素 id 列がある。**id 列の全要素が非選択の項目**は「opt-out 宣言済み」として Y 扱い（`decided_by` の値は問わない）。1 つでも選択されていれば、選択された id の観点で Y/N を判定する。Step 7 のレビュアにも `harness-selection.json` の完全パスを渡し、同じ基準で判定させる。
- skills / commands のコピー: 各要素の `skills[]` / `commands[]` を対象の `.claude/skills/` / `.claude/commands/` へコピーする（`skill-group` は選択記録の `skills[]` に列挙したものだけ）。`files[]` は**同じ相対パス**へコピーする（参照元の SKILL.md / command がそのパスで Read するため。対象に `workflows/software-development/` 等が生まれるが、台帳登録済みの付随物であり突合レビューの「混入」判定からは除外される）。台帳の summary / note で「対象固有に調整する」とある要素（例: `skill-review-gate` の criteria JSON）は対象固有に調整する。`third-party` は無改変で LICENSE と作者表記を保つ。
- 最終報告に「選択記録の完全パス」「群 C で採用した要素の一覧」「群 B で外した要素と理由（`decided_by` の値を問わず全部）」「`decided_by: scale` で落とした要素」「改善のループの切れる段（0-3）」を含める。

## 0-6. 再セットアップ・同期時

再同期には移植元 clone が要る（`provenance.json` と `provenance-check.sh` はそこにしか無い）。対象の直下の clone で `git pull` する。gitignore されているため無いメンバーは同じ場所に再 clone する。対象に `harness-selection.json` が既にある場合は先に Read し、`selected: false, decided_by: "user"` の要素を**再提案しない**（ユーザーが「再検討したい」と明示した時のみ再提示）。台帳側に新要素が増えていれば `--selection` 検証が「entry が無い」と報告するので、その新要素だけを提示して追記する（`orchestrator-first-principle` が新しければ、0-2 のとおり最初に示す。前からある要素を分けた物は 0-2 のとおり、前の選択を引き継ぐ）。`decided_by: "scale"` で落とした要素は前提（規律の有無・規模）が変わりうるので再同期時に再提示してよい。

## 突合レビュー（移植完了後）— `harness-setup-review` skill が担う

手順の本体は `.claude/skills/harness-setup-review/SKILL.md`。要点:

1. **機械検査**: `bash <本 clone>/.claude/skills/agent-harness-bootstrap/scripts/provenance-check.sh --target <対象の絶対パス>`（C11 + C12。決定的）。終了コード 3（違反 0・未確認あり）の時は、`harness-setup-review/SKILL.md` の手順 1 のとおり、未確認の行を全部確かめるまで合格としない
2. **別エージェントの突合レビュー**: 渡すのは **5 点**（このリポジトリの `provenance.json` / 対象の `harness-selection.json` / 対象ルート / `criteria/porting-reconciliation.json` / 最終報告の下書き）と、観点で使う公式原則のファイルだけ。会話履歴・実装意図・本スキルの他の部分は渡さない。レビュアは `review-gate` と同じ手順で criteria を検証し JSON で結果を返す（must_pass 全合格かつ min_score 以上で PASS）
3. **既存 skills の監査**: 対象に setup 前からある skill の監査は、利用者が `/skills-audit target=<対象の絶対パス> スキル名` を起動した時だけ行う。結果があれば tier を報告に添え、無ければ未実施と記録する。どちらも合否には入れない（setup 後にハーネスを編集した際の変更分監査は `harness-compliance-audit`）
4. 1 と 2 の両方 PASS で `harness-setup-state.sh verify --machine PASS --review PASS` → `done`。FAIL なら findings を修正して 1 から再実行する。不合格の後の進め方は、共通の規則（`.claude/skills/_shared/review-conflict-policy.json` の loop_policy）に従う（このファイルが無い環境では、不合格なら修正して再レビューする。回数で止めない）。loop_policy の R5 で利用者に聞く時は、対象で `issue-lifecycle` が選択済みなら起票、非選択なら報告のみ

強制: この clone の Stop hook（`scripts/hook-stop-setup-gate.sh`）が `done` 前の終了を止める。止めるのは 1 turn に 3 回までで、その後は検証が未完了と画面に出して通す（次の turn でまた止める）。
