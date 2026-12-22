# 全文読みの報告 3 / 4（CR-196: 自前と Anthropic のレビュー skill を比べて寄せる）

公式の prompt-audit の手引き（Claude Code 2.1.354 に同梱。sha256 は comparison.md）を別エージェントに全文読ませて実行した返り。文は返りのままで、端末の絶対パスだけ相対に直した。当てた物と当てなかった物は decisions.md。

# prompt-audit の結果（11 skill。編集なし）

## 0. 前提と限界
- 対象モデルは claude-opus-5-6。プロジェクトのルートは `.`。以下のパスは、断りの無い限り `.claude/skills/` からの相対。
- 手順の `prompt-audit.md` は Step 7 まで全文を読んだ。同梱の `model-migration.md` は読んでいない。Opus 5.6 についての記述は `prompt-audit.md` の範囲に限る。
- git の履歴は blame と log で使えた。手順からの逸脱が 2 つある。
  - 許可一覧に無い `git ls-files` を、追跡ファイルの確認に使った。
  - `.git` の事前検査は一部だけにした（リンクでないこと・ディレクトリであること）。シンボリックリンクの確認は stop-ai-slop-jp・slide-*・review-slides・debate-proposal だけで行った。
- advisor は時間切れで、助言を得ていない。
- .env files, credential files, private keys, and a coding agent's settings and MCP files are outside this audit, so a prompt or model ID kept in one may not have been checked.
- This audit did not run your code or prompts, so it has not measured what any change does on your project. Test each change before you rely on it.

**影響の大きい 3 点**
1. stop-ai-slop-jp は、2026-12-08〜10 に足した規則 15〜24 と、2026-07 の上流の本文・例が、括弧・話し言葉・中黒・改行・文末で逆のことを言う（F3〜F7）。このうち括弧（F3）と話し言葉（F4）は blocker なので、参考資料の「人間版」どおりに直すと不合格になりうる。
2. source-verification-scan は「削除か置換のみ許容」と言いながら、中立化も認めている（F9）。
3. 今の repo と合わない記述が残る。基準の件数（F1）、「実行コードがほぼ存在しない」（F8）、実在しない `make-slide.md`（F11）。

**件数**: 26 件（High 11・Medium 9・Low 6）。Group 1 は 6 件、Group 2 は 20 件。Group 3 と 4 は対象なし（ツール定義と API の呼び出しコードが無い）。

## 1. 読んだファイル
**全文**
| skill | ファイル（行数） |
|---|---|
| review-slides | SKILL.md 180、references/review-criteria.md 105、references/reviewer-fallback.md 29 |
| slide-clarity-review | SKILL.md 153、criteria/clarity.json 71 |
| slide-japanese-review | SKILL.md 123、criteria/axes.json 87、criteria/memo-words.json 5 |
| review-thumbnail | SKILL.md 100 |
| stop-ai-slop-jp | SKILL.md 238、CHANGELOG.md 162、criteria の calque-terms.json 107・concision.json 296・japanese-writing.json 1569・scoring.json 234、references の examples.md 396・fact-integrity.md 26・phrases.md 348・structures.md 314・tech-writing.md 167・upstream-readme.en.md 156・upstream-readme.ja.md 156 |
| handoff-cold-read | SKILL.md 71、criteria/cold-read.json 249 |
| blind-eval-harness | SKILL.md 110 |
| debate-proposal | SKILL.md 178、references/debater-prompts.md 47、references/error-handling.md 13 |
| source-verification-scan | SKILL.md 94、criteria/categories.json 50 |
| repo-hygiene-patrol | SKILL.md 114、criteria/checks.json 61 |
| workflow-coverage-and-structure | SKILL.md 94 |

**scripts**
- 全文: `check_concision.py`、`workflow-doc-coverage-check.sh`
- 該当行だけ: `finalize_review.py`、`run_cold_read.py`、`workflow-doc-coverage-check.test.sh`、スライド系 scripts の引数の定義
- 見ていない: ほかの scripts と試験（プロンプト文の有無も確かめていない）

**読んでいない物**: stop-ai-slop-jp の LICENSE と .gitignore（プロンプトでない）、handoff-cold-read/scripts/.pytest_cache（生成物。git の追跡外）。

**照合のために一部を読んだ物**: `workflows/content-creation/` の review-thumbnail.md と slides-pro.md、`.claude/model-selection.operator.json`、`_shared/` の review-rubrics.yaml・review-conflict-policy.json・slide-best-practices.json、provenance.json。

## 2. 指摘
rewrite の文は置き換え案で、試していない。

### High

**F1** stop-ai-slop-jp/SKILL.md:62・64-73、criteria/scoring.json:108
- 引用: 「71 項目」「style 8（常体と敬体・敬語）」。出典の表は 4 行
- 該当: Group 2 Volatile specifics
- 理由: `japanese-writing.json` の実数は 73 項目、出典 5 件、style 10 件。2026-12-10 の 2 件追加（CHANGELOG 0.2.11）が反映されていない。
- 処置: rewrite。数を「73 項目」「style 10（常体と敬体・敬語・文末）」にし、表に次の行を足す。64 行の取得日も、この出典だけ 2026-12-10 にする。
  「| `nakamura-gendai-2023` | 日本語の足もとをおしゃれに!（文章作法講座 第四講） | 中村明・講談社 現代ビジネス | 文末の単調さ |」
- 注意: 項目の重なりの整理は CR-155（日本語の基準 71 項目の重なりを点検する）が予定している。`docs/pages/roadmap.json`:1013 にも「71 項目」がある。

**F2** stop-ai-slop-jp/SKILL.md:95
- 引用: 「「1 文 4 個以上」「要約の 1 文あたり 1.0 個」の数は出典の無い運用の基準で」
- 該当: Group 2 矛盾
- 理由: 同じファイルの 78・81 行、concision.json:249-271、`check_concision.py` は「要約だけでなく文書全体」で、3 文以上の段落の平均を見る。
- 処置: rewrite。「「1 文 4 個以上」と、技術文書の「3 文以上の段落で 1 文あたり平均 1.0 個」の数は出典の無い運用の基準で」

**F3** 丸括弧の補足: blocker の禁止と、括弧を勧める文の衝突
- 新しい側（2026-12-08）: SKILL.md:86「丸括弧で説明や但し書きを足さない (必須。blocker …)」、scoring.json:220
- 古い側（2026-07-17）:
  - tech-writing.md:27「同格・補足の挿入(…)は括弧()に」
  - tech-writing.md:75「可能なときは丸括弧による同格挿入でその場で特定し」
  - tech-writing.md:102「軽い補足や評価は括弧書きで添えてよい」
- 古い側（2026-12-01 以前）: scoring.json:208「説明の手段（括弧の短い説明、…）」
- 該当: Group 2 矛盾。tech-writing.md の上書き表（156-167）にも規則 20 の例外は無い。
- 処置: rewrite（古い側を新しい側に合わせる）
  - 27:「同格・補足の挿入は、別の文に分けるか「B である A」の形にし、」
  - 75:「その場で、言い換えの文か「B である A」の形で特定し、」
  - 102: 該当の 1 文を消す
  - scoring.json:208:「説明の手段（用語の説明、本文中の言い換え）」
- 利用者が決めること: scoring.json:208 の「（sleep）」「（春モデル）」と、calque-terms.json:78・81 の「（sleep）」を、規則 20 が許す「短いラベル」に含めるか。

**F4** 話し言葉: blocker の禁止と、手本の衝突
- 新しい側（2026-12-08）: SKILL.md:87「説明の文は必ず書き言葉で書く (必須。blocker `spoken_language`)」。機械の候補 SP-01 は prose にも当たる（concision.json:130-133）
- 古い側（2026-07-17）:
  - examples.md の「人間版」: 65「なんかちゃんとしてるな」、89「あんまり」、195「直そうとはしてるんだけど」、239「なってる」、260「ちょっと」
  - structures.md:28・50・171
  - structures.md:239「「だよね」「らしい」「みたい」「なんすよ」のような口調の小さな揺れが混ざる」
  - structures.md:247「文末を「なんすよ」「だよね」みたいに崩す、をAIに後から消させない」
- 該当: Group 2 矛盾
- 理由: ブログでは、手本に寄せるほど blocker に当たる。技術文書は上書き表で口語を使わないので、衝突しない。
- 処置: flag（直す候補が禁止の規則のため）
- 選択肢:
  - (a) 規則 21 と SP-01 を、技術文書と報告書だけに限る。
  - (b) 規則 21 を全体に残し、examples.md と structures.md の手本を書き言葉に直す。
- 推奨は (a)。上流の趣旨と手本を残せる。

**F5** 中黒の並列
- 禁止する側（2026-07-17）: SKILL.md:54「中黒並列 A・B・C は「と」「や」で繋ぐ」、158、tech-writing.md:28「中黒(・)を日本語の並列で使わない」
- 勧める側（2026-12-10）: concision.json:254「並べる語は「・」か「と」でつなぐか箇条にする」
- 該当: Group 2 矛盾
- 理由: 技術文書で CM-02 の直し方に従うと、同じ技術文書モードの規範に反する。
- 処置: flag（新しい側に合わせると禁止を緩める）。推奨は concision.json の文を「並べる語は「と」「や」でつなぐか箇条にする」にすること。

**F6** 一文ごとの改行で、段落の検査が働かない
- 引用: tech-writing.md:22「一文ごとに改行する。段落の区切りは空行で示す」、concision.json:219「同じ段落 (1 行) の中で」
- 該当: Group 2（文書の決まりと実装の食い違い）
- 理由: `check_concision.py` は、CM-02 の平均を `by_line`、EN-01 の連続を `prev == no` で数える。規範どおり 1 文 1 行で書いた技術文書では、CM-02 の段落の平均も EN-01 も候補が出ない。
- 処置: flag（直す先は script）。推奨は、空行までの連続する行を 1 段落として数えること。それまでは SKILL.md:195 に「1 文 1 行の原稿では CM-02 の段落の平均と EN-01 は出ない」と書く。

**F7** 文末: 文体の統一と、語尾を混ぜる指示
- 新しい側: SKILL.md:85「文体と表記は文書内で統一する」、93「文体の統一 … は、文末に変化をつける助言 … より優先する。敬体のまま、結びの形を変える」
- 古い側: SKILL.md:143「文末が「です」「ます」「だ」のどれかで一貫しすぎていないか?」、structures.md:241「1段落に1〜2回は別の語尾を混ぜる」
- 該当: Group 2 矛盾
- 処置: rewrite
  - 143:「敬体か常体はそろえたまま、同じ形の結びが続いていないか?」
  - 241:「敬体か常体はそろえたまま、1 段落に 1〜2 回は別の結びの形を混ぜる。」

**F8** workflow-coverage-and-structure/SKILL.md:3・13・68
- 引用: 13「このリポジトリはプロンプトライブラリであり実行コードがほぼ存在しないため」、3「real code coverage of an application (this repo has none)」
- 該当: Group 2 Volatile specifics
- 理由: 2026-09-01 の文で、今と合わない。git が追跡する .py と .sh は 144 本、うちパスに test を含む物が 70 本（`.claude/hooks`、各 skill の scripts など）。この文どおり答えると、利用者に誤った事実を伝える。
- 処置: rewrite。測る対象は変えない。
  - 13:「このリポジトリの中心はプロンプトで、hook と skill の script のコードと試験もあるが、この skill はコードの line/branch coverage を測らない。代わりに、」
  - 3 の日本語と英語、68 の回答例も「コードのカバレッジはこの skill では測っていない」の形にそろえる。

**F9** source-verification-scan/SKILL.md:20 と 78・48・90、criteria/categories.json:45
- 引用: 20「削除、または裏付けの取れる公開出典への置換のみ許容する」、78「**表現の中立化**: 自組織の内部情報は削除し、業界一般化した表現に置き換える」
- 該当: Group 2 矛盾
- 理由: 中立化した一般論にも公開出典が無ければ、20 行の原則に反する。手順 4（48 行）は中立化を 3 つ目の処置として認めている。
- 処置: flag（禁止の規則に関わる）。推奨は 78 行を「自組織の内部情報は削除する。業界の一般論に書き換えるのは、その一般論を公開出典で確かめられる時だけにし、出典を付ける」にすること。

**F10** review-slides/SKILL.md:46 と 53・78・86
- 引用: 46「作成意図・目的・設計判断の説明は**含めない**」、53「想定聴衆・プレゼンの目的・ゴール」を集める
- 該当: Group 2 矛盾
- 理由: 「目的」を渡すなと言い、すぐ下とテンプレートで目的を渡させている。慎重に読むと目的を渡さず、軸 5 の材料が欠ける。
- 処置: flag（禁止の文のため）。推奨は 46 行を「スライドを作った経緯・意図・設計判断の説明は含めない。プレゼンの想定聴衆・目的・ゴールは、採点に使う事実として集める」にすること。

**F11** review-slides の `make-slide.md`
- 場所: SKILL.md:18・26・53・77・87・107・118・150、references/review-criteria.md:9・11・49・61
- 該当: Group 2 Volatile specifics
- 理由: `make-slide.md` は repo に無い。実体は `workflows/content-creation/slides-pro.md`（v4.1）で、基準の数値はそちらと一致した。名前だけが古く、レビュアーが規約を探せない。
- 処置: rewrite。表記を「slides-pro（`workflows/content-creation/slides-pro.md`）」に替え、26 行は「対応する作成プロンプトは `slides-pro` skill で、規約の本体は `workflows/content-creation/slides-pro.md`。他環境では、この規約が渡されていなければ…」とする。
- 注意: 原本 `workflows/content-creation/review-slides.md` にも同じ名前が残る（今回の対象外）。

### Medium

**F12** debate-proposal/SKILL.md:94
- 引用: 「設計判断を伴う分析のため、利用可能なら最上位モデルを指定する」
- 該当: Group 2 矛盾
- 理由: `.claude/model-selection.operator.json`（2026-11-10。この行は 2026-10-08）は「計画、設計、レビューの採点」を既定（opus）とし、readonly-reviewer は model を指定せず本体を継承すると決めている。CLAUDE.md の KH-0004（モデルの選び方）も判定表に従わせる。3 本を最上位で起動すると費用も増える。
- 確度の理由: 文に理由が添えてあり、意図した上書きとも読めるので Medium。
- 処置: rewrite。「モデルは、リポジトリにモデル選択の判定表があればそれに従い、無ければ本体のモデルを継承する。」 `agent-harness-bootstrap/provenance.json`:1545 の note も合わせる。

**F13** repo-hygiene-patrol/criteria/checks.json:15 と SKILL.md:31・35
- 引用: `find . -iname "nul" …; find . -maxdepth 1 -name "C:*"; find . -name ".DS_Store" …` と「0 以外=検査不能」
- 該当: Group 2（実際の動きと合わない主張）
- 理由: `;` でつないだ終了コードは最後の find の物だけ。前の 2 本が失敗しても 0 になり、「ヒット無し」と報告する。
- 処置: rewrite（1 本の find にする。未実行）
  `find . -not -path "*/node_modules/*" -not -path "*/.git/*" \( -iname "nul" -o -name ".DS_Store" -o \( -path "./C:*" ! -path "./*/*" \) \)`

**F14** slide-japanese-review/criteria/axes.json:58
- 引用: 「言い直せなければ該当とする。言い直した内容を reason に書く」
- 該当: Group 2 矛盾
- 理由: 該当する時は言い直せていないので、書く物が無い。
- 処置: rewrite。「言い直せなければ該当とする。reason には、言い直そうとして取れなかった内容を書く」（stop-ai-slop-jp の conveyance と同じ書き方）

**F15** 本文の更新履歴（8 skill）
- 場所: review-slides:176-180、slide-clarity-review:147-153、slide-japanese-review:118-123、review-thumbnail:97-100、blind-eval-harness:103-110、source-verification-scan:92-94、repo-hygiene-patrol:107-114、workflow-coverage-and-structure:92-94
- 引用の例: slide-clarity-review:149「修正と再点検の上限（最大 2 回）をやめ、…（CR-81 の段 2）」
- 該当: Group 2 History narratives
- 理由: 起動のたびに読み込まれるが、行動を変えない。やめた旧ルールの記述（上限 2 回など）も一緒に読ませている。
- 処置: move。各 skill の `CHANGELOG.md` へ移す（stop-ai-slop-jp と同じ形）。frontmatter の `version` は残す。
- 注意: review-skill の観点 P2 は「更新履歴が管理されているか」を見るので、消さずに移す。新しい md に文書の分類（`.claude/doc-audience.json`）が要るかは確かめていない。

**F16** 本文の評価シナリオ（3 skill）
- 場所: review-slides:30-34、blind-eval-harness:93-101、repo-hygiene-patrol:101-105
- 引用の例: 「skill 無しだと軸の数・配点・書式が毎回ずれる」
- 該当: Group 2 Verbose SKILL.md
- 理由: skill の保守で使う試験の説明で、実行する時の判断に要らない。
- 処置: move。`references/eval-scenarios.md` へ移し、本文には参照の 1 行も置かない。

**F17** debate-proposal/SKILL.md:172-178
- 引用: 「2026-09-17 に「長時間推論の速度低下対策として、…」案を 3 論者で議論した実例から抽出」
- 該当: Group 2 History narratives
- 理由: 教訓は原則 6（60 行）と Step 3 に入っていて、由来は provenance.json の summary にもある。過去の裁定の結論が、別の議題の議論に混ざる余地がある。
- 処置: remove（「## 由来」の節ごと）

**F18** stop-ai-slop-jp の追加日と「従来どおり」
- 場所: criteria/scoring.json:183「(2026-08-31追加。instruction_echo は 2026-10-06 追加。…)」、「従来どおり」は scoring.json:25・208 と references/fact-integrity.md:22
- 該当: Group 1d Migration-relative phrasing、Group 2 History narratives
- 理由: 採点者は前の版を知らない。183 の「事実の誤り」は、後から足した書き方の 3 項目（丸括弧・話し言葉・注意書き）にも合わない。
- 処置: rewrite
  - 183 の前半:「スコア対象外で、スコアに関わらず最優先で是正する。misattribution と audience_underassertion は事実の誤り、instruction_echo は依頼者の指示文が表示に漏れる誤り、single_meaning は読み方が 2 通りに割れる誤り、conveyance は非専門の読み手が言い直せない誤り、parenthetical_note・spoken_language・repeated_caveat は書き方の必須。」 資料がある時だけ判定する条件は今の文のまま残す。
  - 「従来どおり」は 3 か所とも消す（意味は変わらない）。
- 注意: `select-slop-viewpoints` の script と試験が `blocker_checks` を参照する。文字列の一致を見ているかを、直す前に確かめる。

**F19** stop-ai-slop-jp/criteria/scoring.json:208（`conveyance` の `check`）
- 引用: 「…見出し「掃除機 X の電池」の下の「前回の見込みより 2 週間早く店頭に並んだ。」は OK。見出し「これからの入荷」の下の同じ文は、…NG…」
- 該当: Group 1d Patch accretion
- 理由: 1 つの文字列に、読む範囲・4 つの型・例外・線引き・直し方が続き、例外の例外まで入る。採点者が条件どうしの関係を取り違えやすい。
- 処置: flag（合否を止める検査で、書き換えると検出の範囲が動く）。推奨は、規則を変えずに `scope`・`types[]`（定義・NG・OK・直し方）・`not_target`・`tie_break` に分けること。前後で同じ試料を採点して比べる。

**F20** review-slides/SKILL.md:72・172・174
- 引用: 72「レビュアーは元ファイルを絶対に編集してはならない」、172「**絶対に実装セッション内で直接レビューしない**。必ず Agent ツールで…」
- 該当: Group 1a（Boosters）
- 理由: 同じ禁止を強調つきで繰り返す。今のモデルは普通の書き方で従い、強調は過剰な適用を招く。末尾のまとめは残してよいので、強調だけを外す。
- 処置: rewrite
  - 72:「元ファイルは編集せず、指摘だけを返す。」
  - 172:「実装セッションでは採点しない。作成の文脈に引きずられるため、Agent ツールで別エージェントを起動する。」
  - 174:「レビュアーは元ファイルを編集しない（フィードバックの提供のみ）。」

### Low（すべて flag）

- **F21** stop-ai-slop-jp/SKILL.md:84「結論を先に書き」と references/tech-writing.md:40「反論と疑念の処理を終えてから、結論を一度だけ置く」。Group 2 矛盾の疑い。文書全体と、1 つの論証という範囲の違いとも読めるが、上書き表に書かれていない。範囲を 1 文で書くかを決める。
- **F22** debate-proposal/SKILL.md:160「論者に再検証させる。結果と提案が矛盾しなければ、議論せず結果を引いて裁定してよい」。Group 2。論者を起動するのか省くのかが読み取れない。候補:「その結果だけで全部の問いに答えられる時は、論者を起動せずに裁定する。残る問いがある時だけ、結果の path を一次資料に入れて議論する。」
- **F23** stop-ai-slop-jp のモデルの癖の断定。SKILL.md:40「AIは毒を書けない」、phrases.md:22「thinkingなしの古いモデル」、348「賢くないモデルほど」、structures.md:292・294・312 の RLHF の説明。Group 1a・1d。古い世代の観察で、Opus 5.6 で再現するかは分からない。上流の本文なので、直すなら上流との差分も考える。
- **F24** モデルに合計と判定帯の換算をさせる採点。review-slides:95、slide-japanese-review:54、stop-ai-slop-jp:193。Group 1b。slide-clarity-review は `finalize_review.py` が計算する。5 項目の足し算なので害は小さい。軸の点だけを返させ、合計と合否を script で出す形にそろえる余地がある。
- **F25** 手動専用（`disable-model-invocation: true`）なのに、起動の例文を並べた frontmatter。debate-proposal:4、slide-clarity-review:3、source-verification-scan:3。Group 2 Trigger-case enumeration。自動起動に使われないはずだが、公式文書での確認はしていない。実害は小さい。
- **F26** slide-clarity-review/SKILL.md:50「次の抜け道は使わない: …次の抜け道も使わない: …」。Group 1c。禁止を 2 回に分けて足し、「フォントを下げる」が重なる。実際の失敗から足した可能性があるので、まとめるなら 1 つの一覧にし、項目は減らさない。

## 3. skill ごとの件数
複数の skill に出る F15・F16・F24・F25 は、それぞれに数えた。

| skill | 件数 |
|---|---|
| review-slides | 6（F10・F11・F15・F16・F20・F24） |
| slide-clarity-review | 3（F15・F25・F26） |
| slide-japanese-review | 3（F14・F15・F24） |
| review-thumbnail | 1（F15） |
| stop-ai-slop-jp | 12（F1〜F7・F18・F19・F21・F23・F24） |
| handoff-cold-read | 無し |
| blind-eval-harness | 2（F15・F16） |
| debate-proposal | 4（F12・F17・F22・F25） |
| source-verification-scan | 3（F9・F15・F25） |
| repo-hygiene-patrol | 3（F13・F15・F16） |
| workflow-coverage-and-structure | 2（F8・F15） |

## 4. 見たうえで指摘しなかった物
- **handoff-cold-read の細かい手順・argv・許可の一覧**: 壊れやすい操作で、理由も書かれている。
- **別エージェントでの採点と、合格線の近くでの再採点**: 人が置いた審査の仕組み。
- **debate-proposal の 3 論者の起動**: skill の目的そのもの。
- **review-slides の数値基準（文字サイズ・情報量・印刷）**: `slides-pro.md` と一致した。
- **slide-clarity-review の「28 項目」「残りの 5 項目」**: 実数（軸 28・全体 33）と一致した。
- **stop-ai-slop-jp の規則とクイックチェックの重なり**: 内容が一致している所は、働いている重複として残した。
- **review-thumbnail と原本の差**: 食い違う時は本文を優先すると本文に書いてある。

skill を直すと content_hash が変わるので、直した skill ごとに review-skill の再レビューが要る。
