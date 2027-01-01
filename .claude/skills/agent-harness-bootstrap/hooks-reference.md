# hooks 参考構成・hook script 雛形（cross-platform）

> provenance: official-derived · id: hooks-promotion-judgement（「hooks 化候補の判断基準」「hooks 設計指針」「hooks 監査」の各節）
> provenance: author-preference · id: hooks-reference-set（「参考 hook 構成（6 hook）」「settings.json への登録」「hook scripts」「外部規約のキャッシュ運用」の各節。Step 0 で選択された時のみ生成。個々の hook はさらに `session-restore-hook` / `handoff-management` 等の要素に依存するので、非選択要素に対応する hook は生成しない）

## 目次

- [hooks 化候補の判断基準](#hooks-化候補の判断基準) / [hooks 設計指針](#hooks-設計指針) / [hooks のセキュリティと信頼](#hooks-のセキュリティと信頼)
- [出力の使い分け（通知・継続・block）](#出力の使い分け通知継続block)
- [参考 hook 構成](#参考-hook-構成6-hook-例すべて任意採用) / [外部規約のキャッシュ運用](#外部規約のキャッシュ運用任意posttooluse-レビュー系-hook-向け) / [hooks 監査](#hooks-監査定期点検) / [止める hook の一覧と onFailure](#止める-hook-の一覧と-onfailure)
- [settings.json への登録](#settingsjson-への登録採用時のみ) / [hook scripts](#hook-scripts) / [session-ledger](#session-ledger指示と一時ファイルの台帳任意採用) / [local-targets・local-propagation](#local-targetslocal-propagation端末ローカルの対象任意採用) / [catalog-gate](#catalog-gateカタログの検査を-commit-の前に回す任意採用) / [commit-identity-gate](#commit-identity-gate作者のアドレスを-commit-の前に確かめる任意採用)

SKILL.md 本体「本スキル独自の運用ノウハウ（索引）」と、Step 4 で読む「採用セットの実生成」の 3（`step8-step9-output-and-verify.md`）から参照する。**hooks は「確実に毎回実行したい規律」が実在する時だけ導入する**（単発・並走なしの小規模開発では省略してよい）。各 hook イベントの出力契約（どの stdout が context 注入されるか / `additionalContext` JSON の要否 / `systemMessage` / `exit 2` の意味 / Stop の連続 block 上限）は **hook 生成直前に hooks reference を WebFetch で確認**する（焼き込まず現行仕様に従う）。

## hooks 化候補の判断基準

次の規律は advisory では見落とされうるため hook 化候補にする（該当する規律が実在する時だけ導入）:

- 同じ動作を毎セッション・毎タスクで漏れなく実行したい（例: session 開始時の中断作業ポインタ通知、関連 docs 読込宣言）
- ファイル命名・配置の規約違反を物理的に防ぎたい（例: handoff ファイル名の検証）
- 重要ファイル（CLAUDE.md / skills / commands）の更新後に必ずレビューを起動したい
- session 終了時に成果物の保存・整理を促したい

## hooks 設計指針

- **OS に応じて shell 実装を選ぶ**。スクリプト本体は `.claude/scripts/` に分離して呼ぶ（settings.json の JSON エスケープを避け、debug しやすくする）。Windows は PowerShell（`pwsh -NoProfile -File <path>` + hook 設定に `"shell": "powershell"` 明示）、Mac / Linux は bash / sh（`bash <path>` + JSON パースは `jq` または `python3 -S -c ...`）。クロスプラットフォーム配布時は両方の script を用意し、OS 判定で振り分けるか、対象 OS 側の実装のみを生成する
- python は `-S`（site を読まない）で起動する。混雑した端末では、site を読むだけで期限を過ぎることがあるため。呼ぶ script は標準ライブラリと同じ repo の部品だけを使う
- PreToolUse は `exit 2` + stderr で block。誤 reject を避けるため対象 path を厳密にフィルタする
- スクリプトは**絶対パス**で呼ぶ。shell form（`args` 無し）では `"$CLAUDE_PROJECT_DIR"/.claude/scripts/...` のように二重引用符で囲み、exec form（`args` あり）では `${CLAUDE_PROJECT_DIR}` を引用せずに使う。shell form の実行 shell は macOS/Linux が `sh -c`、Windows が Git Bash（無ければ PowerShell）で、どれも**非対話 shell**（ログイン shell ではない）。`"shell"` フィールドで明示できる。Windows の exec form は `.exe` を要し、`bash` が WSL の `System32\bash.exe` に解決される環境があるので、Git Bash を前提にするなら shell form が無難
- 外部プロセス（python / node / pwsh 等）を起動する hook には `"timeout"`（秒）を付ける。既定はイベントごとに違い、長い物は数分以上なので、起動がハングするとその時間止まる（値は公式の hooks reference で確かめる）
- JSON を返す shell form の hook は、shell profile（`.bashrc` 等）の無条件 `echo` が stdout の先頭に混ざると JSON として解釈されなくなる。profile 側を対話時のみに限定するか、exec form を使う
- 各 script の冒頭で標準入力から event data（JSON）を受け取り、`tool_input.file_path` でフィルタする。PowerShell は `[Console]::In.ReadToEnd() | ConvertFrom-Json`、bash は `input=$(cat); jq -r '.tool_input.file_path' <<<"$input"`（または `python3` で parse）
- エラー抑制は全域上書きせず局所化する（debug ログを潰さない）。PowerShell は各 cmdlet の `-ErrorAction SilentlyContinue`、bash は各コマンド末尾の `2>/dev/null`
- **reject 分岐は実際に reject を return/exit しているかをコードレベルで確認する**（CLI hook script は `exit 2` の有無、SDK ベースの custom hook 関数は deny の戻り値を実際に `return` しているかを確認する）。`if` ブロック内に `print`/ログ出力はあるが実際の reject を return し忘れ、ブロック外の末尾で空の許可応答（`exit 0` 相当 / 空オブジェクト等）に到達すると、ログ上は判定が動いているように見えても実際は素通りする。生成した hook をレビューする際は「ログの文言」ではなく「reject 経路が本当に return/exit されているか」を確認する

## hooks のセキュリティと信頼

公式 hooks reference の Security best practices を生成する hook すべてに適用する（現行の項目は生成直前に WebFetch で確認。観点の構造化データは `.claude/skills/_shared/anthropic-best-practices.json` の `hooks.security-best-practices` / `hooks.workspace-trust`）:

- 入力（stdin の JSON）を検証・無害化してから使う。shell 変数は必ず `"$VAR"` で引用する
- ファイルパスに `..` があれば拒否する（path traversal）
- `.env`・`.git/`・鍵ファイル等の機密ファイルを読まない・書かない
- 対話セッションでは workspace trust ダイアログの承認まで settings の hook は実行されない。`-p` / SDK 実行ではダイアログが出ず、リポジトリにコミットされた hook がそのまま走る。clone して使うハーネスは、同梱 hook が何をするかを README に明記する

## 出力の使い分け（通知・継続・block）

| 目的 | 出力 | 注意 |
|---|---|---|
| ユーザーに知らせるだけ（警告・上限到達・依存欠落） | stdout に JSON `{"systemMessage": "..."}`、exit 0 | exit 0 の stderr は debug log にしか行かず、ユーザーにも Claude にも見えない |
| Claude の context に情報を足す | SessionStart / UserPromptSubmit は plain stdout または `hookSpecificOutput.additionalContext`、PostToolUse は `hookSpecificOutput.additionalContext` | イベントごとに扱いが違うので WebFetch で確認 |
| Stop で作業を続けさせる | `{"decision": "block", "reason": "..."}`（エラー表示）または `hookSpecificOutput.additionalContext`（フィードバック表示） | どちらも会話が継続する。「通知だけ」のつもりで使わない。入力の `stop_hook_active` を読み、自前のカウンタは新しい turn（`stop_hook_active=false`）でリセットする |
| 操作を止める | PreToolUse は `exit 2` + stderr または `permissionDecision: "deny"` | Claude Code 自体の連続 block 上限（Stop は進展なしで 8 回）がある |

## 参考 hook 構成（6 hook 例・すべて任意採用）

始めの 6 行が、生成する 6 hook。その後の 3 行は、移植元の `.claude/hooks/` から写す hook。

| イベント | 用途 | reject/notify |
|---|---|---|
| `SessionStart` | **ポインタと verdict のみ注入**: `.tmp/handoffs/` 最新の**ファイル名** + `issues/processing/*.md` 全 scan（タイトル + handoff ファイル名）+ 並走 4 軸 **verdict**（clean / 痕跡あり）。別の hook `handoff-remind.sh`（`handoff_lifecycle.py remind` を呼ぶ）が、受領済みで残る handoff の全部（受領から 4 時間を超えた物には中断の疑いを付ける）と、未受領で 30 日を超えた handoff の**ファイル名**を出す（hook は通知だけでファイルを動かさない。未受領で 30 日超のものは、通知を見たエージェントが確認なしで `sweep --apply` で archive へ退避する）。**本文は注入しない**（汚染防止）。再開対象は user 選択後にその 1 件のみ Read | notify |
| `UserPromptSubmit` | `docs/*.md` 直近 3 ファイルを候補として注入し関連 docs 宣言を促す | notify |
| `PreToolUse(Write)` | `.tmp/handoffs/` への Write 時に命名規約（課題があれば `[YYYY-MM-DD]-issue-[ID]-[kebab].md`、無ければ `[YYYY-MM-DD]-[kebab].md`）を検証 | reject (`exit 2`) |
| `PostToolUse(Edit\|Write\|MultiEdit)` | CLAUDE.md / `.claude/skills/**` / `.claude/commands/**` 更新時に公式 WebFetch + 別エージェントレビューを促す | notify (additionalContext JSON) |
| `PostToolUse(Edit\|Write\|MultiEdit)`（派生成果物の自動再生成） | 監視対象ファイル（例: CLAUDE.md）の編集を検知し、そこから派生する成果物（生成 README / 目次 / 索引等）を **advisory reminder ではなく hook 自身が再生成する**。複数 generator を実行する場合は各 exit code を実行直後に退避し OR 結合する（後発の成功が先発の失敗を隠さないようにする） | notify（再生成結果 or 失敗詳細を additionalContext に含める） |
| `Stop` | 最新 handoff が 1 時間以上未更新なら更新リマインド。未 commit の handoff があれば終了を block して commit + push を促す | notify / block |
| `Stop`（handoff と knowhow の片付け・`stop-handoff-knowhow-gate.sh`） | この session で受領して done していない handoff と、この作業で増えた knowhow の `queued` があれば止める。細かい動きは表の下 | block（1 回）/ notify |
| `PreToolUse(Write\|Edit\|MultiEdit)`（handoff を書く前・`pre-handoff-discovery-gate.sh`） | 書き先が `.tmp/handoffs/` の下なら、`.tmp/discovery-log.md` に `queued` の行か読めない行がある間は deny する。細かい動きは表の下 | reject（deny）/ notify |
| `PreToolUse(Bash)`（commit の前・`pre-git-ledger-gate.sh`） | `issue_tracker.py check-new` と `knowhow_check.py` で、新しい課題の「関連:」欄・合格の条件と、knowhow の反映の欠けを止める。細かい動きは表の下 | reject（deny）/ notify |

### 移植元から写す 3 本の細かい動き

**`stop-handoff-knowhow-gate.sh`**

- SessionStart（`hook-session-start-setup.sh`）が `.tmp/session-start/<session_id>.json` に書いた開始時刻を読み、`handoff_lifecycle.py remind --received-since <開始時刻>` で「この session で受領して done していない」handoff があれば止める。別の session だけが受領したと分かるもの（台帳の `session_ids` に、この session の ID が無い）では止めない（CR-234）。
- `.claude/knowhow.json` があれば `knowhow_check.py --new-since HEAD` で、この作業で増えた `queued` があれば止める（前からある `queued` だけなら systemMessage で知らせる）。`knowhow_check.py` が途中で落ちた時も止め、理由に「knowhow の検査が途中で落ちた」と標準エラーの最後の 1 行を出す（CR-251）。
- `stop_hook_active` が true の turn（どれかの Stop の hook が止めた後）では止めない（block は 1 turn に 1 回）。その時は、残りがあれば残りを、残りが無くて評価できなければその事を、systemMessage で知らせる（CR-247。前からある `queued` だけなら出さない）。残りと評価できない事が両方ある時は、1 回目も 2 回目も残りだけを出す。
- 限界: 受領した session の ID が分からないもの（1.8.55 より前の受領、環境変数 `CLAUDE_CODE_SESSION_ID` が無い所での受領）は、別の session の受領でも止めるので、Claude が自分の受領でないと判断して終えてよい。`/clear`・`/resume`・`/branch` の前に裏で始めた作業（命令・subagent）が後から `receive` すると、前の session の ID が残り、受領した本人にも知らせないことがある（主の作業ツリーでは、次の開始の時の `handoff-remind.sh` が「受領済みで残っている」と出す）。開始より前の受領は知らせない。
- python が無い・この hook 自身の python が異常終了した（上の `knowhow_check.py` が途中で落ちた時とは別）・`remind` が失敗した（台帳や設定を読めないなど）時は、止めずに systemMessage で知らせる

**`pre-handoff-discovery-gate.sh`**

- 書き先が `.tmp/handoffs/` の下なら `.tmp/discovery-log.md` を 1 行ずつ JSON で読み、`status: queued` の行か JSON として読めない行があれば deny する（理由に件数・summary の先頭 3 件・行番号と直し方）。既存の handoff の更新も止める。
- 入力に `handoffs` を含まなければ python を起動しない。python が無い・途中で落ちた時は systemMessage で通す。
- 限界: Bash で handoff を書く経路は見ない

**`pre-git-ledger-gate.sh`**

- `.claude/issue-tracker.json` があれば `issue_tracker.py check-new`（index で新しく足された issue の「関連:」欄と合格の条件の節、新しい JSON finding の `related` と `acceptance`。関連は相対パスで index にあるものだけを通す）、`.claude/knowhow.json` があれば `knowhow_check.py`（`queued` の残り・反映先のアンカー）を実行し、exit 1（欠け）か exit 2（台帳・設定の不正。`check-new` は git の失敗と想定外の例外も）なら deny する。
- python が無い・時間切れ・その他の終了コードは止めずに systemMessage で知らせる（`knowhow_check.py` が想定外の誤りで落ちた時だけは、終了コードが欠けと同じ 1 になるので止まる）。
- 移植元の repo（`.claude/request-intake.json` がある repo）だけは、commit する木がこの repo の主の作業ツリーで、長期計画に関わるファイル（台帳・順位表・`issue/` の直下の `.md`・`docs/pages/*.json`）が stage してある時に、`file_issue.py check --staged`（順位表・タブ・順位の写しの形と一致）も実行し、誤りを見つけた時に deny する。移植先では何も出さずに飛ばす。
- commit の命令は、隣の `skill_review_narrow.py` で見つける（skill のレビュー記録の gate と、対応表の鍵が無い時の文書の検査の hook も同じ）。オプションをいくつ並べても時間切れにならず、`git -C commit status` のように、`-C`・`--git-dir`・`--work-tree`・`--namespace` の値だけが commit で命令が status か無しの単独のコマンドは対象にしない。部品が無い・壊れている・古い時は、commit とみなして検査する。見つける書き方と見つけない書き方の一覧は hook の先頭のコメント。
- skill のレビュー記録の gate とは別の hook にして止めた理由を分ける

## 外部規約のキャッシュ運用（任意・PostToolUse レビュー系 hook 向け）

`PostToolUse` の公式 WebFetch レビュー hook は毎回 WebFetch する運用が基本（本 SKILL.md「公式準拠の核」参照・焼き込み禁止）。ただし hook 発火頻度が高く WebFetch コストが無視できない場合、または offline/低帯域環境向けに配布する場合は、以下条件を **すべて満たす時のみ** キャッシュ運用へ切替えてよい:

1. 参照元 URL から一度だけ WebFetch し、判定基準を構造化データ（JSON 等）として保存する
2. 保存データに **取得日** (`fetched` 等のフィールド) を必ず記録する
3. **再取得トリガー条件**（例: レビューで基準の陳腐化が疑われた時 / 定期棚卸し時）を保存データ自体に明記する
4. hook はこの保存データを読み込み判定基準を注入するのみとし、判定基準の生成・改変は行わない（焼き込み＝無断で古い基準を恒久化することの禁止であり、日付付き・再取得条件付きキャッシュはこれに該当しない）

**一般原則（本項に限らず適用）**: script / hook が確実にパースする必要があるデータ、または他ツールが機械チェックする対象になるデータ（判定基準・設定値・チェックリスト等）は、自由記述の散文に埋め込まず、フィールドが明示された構造化データ（JSON / YAML 等）として定義する。散文は人間が読んで解釈するには向くが、script が確実に取り出せる保証がない。

この運用は「毎回 WebFetch」と「一度焼き込んで放置」の中間案であり、**取得日と再取得条件が欠けたキャッシュは焼き込み禁止違反として扱う**。

## hooks 監査（定期点検）

- `enabledPlugins` で有効化された plugin と settings.json の hooks フィールドを照合し、**dead hooks**（marketplace 配下にあるが load されていない）と **無駄 hooks**（同じ動作の重複・効果薄）を検出する
- `/hooks` コマンドで現状確認、定期的に運用棚卸し

## 止める hook の一覧と onFailure

> provenance: official-derived · id: hooks-promotion-judgement（一覧は移植元の repo の物。移植先では、入れた hook だけで作り直す）

公式は、hook が起動できない・0 と 2 以外の終了コード・時間切れの時、多くのイベントで元の操作がそのまま実行されるとし、止める役の hook に `"onFailure": "block"` を付ける方法を示す（Claude Code v2.1.295 以降。Stop などには効かない）。付けるかは「害が取り消せるか・ほかに守りがあるか・壊れた時に止まる範囲」で決め、付けない時は理由を書く。移植元では、2026-12-23 の実測で、混雑した端末の正常な hook が、関係の無い `ls` にも 20 秒から 10 分かかった（登録の timeout は、hook により 30 秒か 60 秒）。付けると混雑しただけで全 session のシェルが止まるので、どれにも付けていない。

時間切れは 2 種類ある。hook の中の期限を過ぎた時は、表の「評価できない時」の列のとおり。登録の `timeout` を過ぎた時は、どの hook も Claude Code が中断して操作を進め、hook からの知らせは出ない。その時に受けるのが「ほかの守り」の列。CI は main へ push した後（か手で起動した時）だけ動き、差分でだけ見える違反は見ない。CI が無い repo では、表で CI と書いた検査（入れた物だけ）を、課題を終えた時に手で回す: `skill_review_gate.py --all --strict`、`doc_hygiene.py check --all`、`knowhow_check.py`、`file_issue.py check`。差分だけに出る欠けは `issue_tracker.py check-new --base <前の commit>` で見る。

| hook（matcher） | 防ぐ物 | 評価できない時（hook の中の期限を含む） | ほかの守り | onFailure を付けない理由 |
|---|---|---|---|---|
| pre-git-local-targets（Bash） | 端末ローカルの対象の名前の公開。取り消せない | 止める。python が無い時と、検査の中で評価できないと分かった時は、`.claude/local-targets.json` がある時だけ（時間切れと異常終了は、無くても止める） | 主の守りは git の pre-push hook（これも評価できない時に止める）。git の hook が無効か、それを飛ばす push で、この hook も登録の `timeout` を過ぎた時は、受ける物が無い | git 以外の Bash でも毎回起動するので、時間切れで全部の Bash が止まる |
| pre-git-commit-identity（Bash と PowerShell） | 会社のアドレスの公開。取り消せない | 会社のドメインの設定があれば止める。無ければ知らせるだけ（worktree で起動し、設定の有無を確かめられない時は止める） | git config の `user.useConfigOnly` と個人用のアドレス。push の前に git の pre-push hook が、送る commit を同じ設定で照らす | 同じ。直すためのシェルも止まる |
| pre-git-doc-hygiene（同） | 分類の外の文書・古い参照。後で直せる | 対応表の鍵がある repo では止める（docs の棚卸しだけは知らせて通す）。鍵が無い repo では知らせて通す | CI の `doc_hygiene.py check --all`。`--all` は、古い参照（H-3）を知らせるだけで、実装だけを直して説明の docs を直さない変更（直し忘れ。H-6）と検査の範囲を狭める変更（H-5e の大半）は見ないので、`check --staged --base <前の commit>` で見る（`--all` で見えない物の正本は `doc_hygiene.py` の先頭の説明）。docs の棚卸しも見ない | 同じ |
| pre-git-skill-review（同） | 未レビューの skill の commit。後で直せる | 全件の検査は知らせて通す。送る道具の呼び出しか・`--from` の場所を決められない時と、全件の検査が不合格の後に担当分を判定できない時は止める | Stop の hook と、CI の `skill_review_gate.py --all --strict` | 同じ |
| pre-git-ledger（Bash） | 台帳の欠け。後で直せる | `check-new` の終了コード 2（台帳・設定の不正、git の失敗、想定外の例外）と `knowhow_check.py` の終了コード 2（台帳の不正）は止める（`knowhow_check.py` の異常終了は、欠けと同じ終了コード 1 になるので止まる）。ほか（python や検査の script が無い・時間切れ・0〜2 でない終了コード・長期計画の検査が最後まで動かない時）は知らせて通す | CI の `knowhow_check.py` と `file_issue.py check`。新しい課題の「関連:」欄と合格の条件は見ない（`check-new --base` で後から見られる） | 同じ |
| pre-handoff-discovery（Write・Edit・MultiEdit） | 気づきの取りこぼし。後で直せる | 知らせて通す | 引継ぎの手順 | 編集が止まると直せない |
| Stop の setup | 検証の前の終わり | python が無い時は知らせて通す。`state.json` を読めない時は知らせずに通す | SessionStart の知らせ | 公式が、Stop に onFailure は効かないと書く |
| Stop の skill-review・handoff-knowhow | 終わりの確かめの抜け | 知らせて通す（handoff-knowhow は、`knowhow_check.py` が途中で落ちた時だけ、1 turn に 1 回止める） | 同じ | 同じ |
| Stop の session-ledger | 指示の振り分けの抜け | 知らせて通す。ただし、台帳に取り込めていない指示か、退けた台帳が残っていれば止める（1 turn に 1 回） | 同じ | 同じ |
| Stop の local-propagation | 反映の抜け | python が無い・git が時間内に答えない・想定外の誤りは知らせて通す。反映の記録か基準が壊れていて、この session の commit がある時は止める | 同じ | 同じ |

pre-git-local-targets と pre-git-ledger は Bash のツールだけに登録し、PowerShell のツールの commit・push を見ない。名前の公開は、git の pre-push hook が有効な間は、どのツールの push でもその hook が止めるので、足りる（有効かは `local_targets.py hook-status` で見る）。台帳の欠けは後で直せる。その間は、pre-git-doc-hygiene が PowerShell のツールの commit を書き方で止めるので、対応表の鍵がある repo では、ツールで直に打った commit は欠けたまま入らない。鍵が無い repo では、Bash で commit するか、手で検査する。

記録の hook（PostToolUse・UserPromptSubmit）は止めないので、表に入れない。PostToolUse は、登録の `timeout` を過ぎると記録が落ちる。UserPromptSubmit は、原文を file に書き終える前に過ぎた時だけ落ちる（書いた後なら、次の指示か Stop が取り込む）。落ちた時、一時ファイルは台帳に載らずに `.tmp/` に残り、知らせる物は無い（`session_ledger.py register` で足すか、手で消す）。利用者の指示の記録が落ちた時も、知らせる物は無い。移植できる要素の commit の記録は Stop が transcript から拾い直すが、subagent の commit などは拾い直さず、main に入った後の SessionStart の知らせに出る。skill の編集の記録が落ちた時は、commit と push の前の gate と CI が、記録を読まずに見る。

付ける時は、本物の登録を使い捨ての repo に写し、壊した状態で止まること・正常な時に通ること・混雑時の所要時間が timeout に収まることを測ってから入れる。settings.json の hook の変更は、動作中の session にも自動で反映される。

## settings.json への登録（採用時のみ）

既存設定がある場合は `hooks` フィールドのみ追記（既存の permissions / model 等は保持）。先頭に `"$schema": "https://json.schemastore.org/claude-code-settings.json"` を置く（補完と検証が効く）。**OS に応じて shell を選ぶ**。スクリプトは `$CLAUDE_PROJECT_DIR` 起点の絶対パスで呼ぶ。

Windows（PowerShell）の例。先に 2 つを確かめる:

- `pwsh`（PowerShell 7）は Windows に初めからは入っていない。`Get-Command pwsh` で出なければ、入れる（<https://learn.microsoft.com/powershell/scripting/install/installing-powershell-on-windows>）
- `Get-Command python` の Source が `WindowsApps` の下なら、その `python` は Store の入口で、python を起動しないことがある。`python` の所を、python.exe の完全パスに書き換える（`& \"C:/…/python.exe\" -S …`）

```json
{
  "hooks": {
    "SessionStart": [{ "matcher": "startup|resume|clear|compact|fork",
      "hooks": [{ "type": "command", "shell": "powershell", "timeout": 30,
        "command": "pwsh -NoProfile -File \"$env:CLAUDE_PROJECT_DIR/.claude/scripts/hook-session-start.ps1\"" },
        { "type": "command", "shell": "powershell", "timeout": 30,
        "command": "python -S \"$env:CLAUDE_PROJECT_DIR/.claude/scripts/handoff_lifecycle.py\" remind --dir \"$env:CLAUDE_PROJECT_DIR/.tmp/handoffs\" --only-main-worktree" }] }],
    "UserPromptSubmit": [{ "hooks": [{ "type": "command", "shell": "powershell", "timeout": 20,
      "command": "pwsh -NoProfile -File \"$env:CLAUDE_PROJECT_DIR/.claude/scripts/hook-user-prompt-submit.ps1\"" }] }],
    "PreToolUse": [{ "matcher": "Write",
      "hooks": [{ "type": "command", "shell": "powershell", "timeout": 30,
        "command": "pwsh -NoProfile -File \"$env:CLAUDE_PROJECT_DIR/.claude/scripts/hook-pre-tool-use-handoff.ps1\"" }] }],
    "PostToolUse": [{ "matcher": "Edit|Write|MultiEdit",
      "hooks": [{ "type": "command", "shell": "powershell", "timeout": 30,
        "command": "pwsh -NoProfile -File \"$env:CLAUDE_PROJECT_DIR/.claude/scripts/hook-post-tool-use.ps1\"" }] }],
    "Stop": [{ "hooks": [{ "type": "command", "shell": "powershell", "timeout": 30,
      "command": "pwsh -NoProfile -File \"$env:CLAUDE_PROJECT_DIR/.claude/scripts/hook-stop.ps1\"" }] }]
  }
}
```

Mac / Linux（bash）の例 — 各 command を bash script 呼び出しに置き換える（`"shell"` 指定は不要。shell form は `sh -c` で非対話実行される。ログイン shell ではないので profile の PATH 設定に依存しない）:

```json
{
  "hooks": {
    "SessionStart": [{ "matcher": "startup|resume|clear|compact|fork",
      "hooks": [{ "type": "command", "timeout": 30,
        "command": "bash \"$CLAUDE_PROJECT_DIR\"/.claude/scripts/hook-session-start.sh" },
        { "type": "command", "timeout": 30,
        "command": "bash \"$CLAUDE_PROJECT_DIR\"/.claude/scripts/handoff-remind.sh" }] }]
  }
}
```

（他イベントも同様に `bash "$CLAUDE_PROJECT_DIR"/.claude/scripts/hook-*.sh` へ置き換える。matcher の `fork` は既存セッションから fork した時の発火で、不要なら外す）

## hook scripts

`.claude/scripts/hook-*` の 6 ファイルを対象 OS の言語で生成する（派生成果物の自動再生成 hook は該当する監視対象がある時のみ）。

役割は言語共通:

- `hook-session-start` — ポインタ（handoff ファイル名 + `issues/processing/*.md` のタイトル）と並走 4 軸 verdict のみ注入（**本文は Read/注入しない**）。検出時は (a)hold+確認 (b)引継ぎ切替 (c)scope 弁別 (d)handoff 明示を促す。本文は user 選択後にその 1 件のみ Read（PC 再起動復元 + 並走衝突防止 + context 汚染防止）
- `handoff-remind.sh`（bash）— `.claude/handoff-lifecycle.json` があれば `handoff_lifecycle.py remind --config <それ> --only-main-worktree`、無ければ `remind --dir .tmp/handoffs --only-main-worktree` を呼び、残っている handoff のファイル名だけを出す（ファイルは動かさない。未受領で 30 日超のものの退避は、通知を見たエージェントが確認なしで `sweep --apply` を実行する）。python が無い時と、設定も `.tmp/handoffs` も無い時は何も出さない（WindowsApps の python stub は避ける）。設定・台帳・置き場を確かめられない時は「確かめられなかった」の 1 行を出す（CR-251。SessionStart の標準エラーは Claude に届かないため）。設定の `handoffs_dir` に使えるのは `<任意の親>/.tmp/handoffs` の形だけ。PowerShell で組む時は wrapper を作らず、上の Windows の例のように `python .../handoff_lifecycle.py remind --dir ...` を直接登録する（`.claude/handoff-lifecycle.json` を作った対象では `--dir` を `--config <その file>` に替える。file が無いのに `--config` を付けると、「確かめられなかった」とだけ出る）。どちらも python 3 が要る。PowerShell から呼ぶ時は、日本語が化けないよう hook の先頭で `[Console]::OutputEncoding` と `$OutputEncoding` を UTF-8 にし、`$env:PYTHONUTF8 = '1'` を設定する
- `.claude/handoff-lifecycle.json`（repo ごとの設定）— `script`（script の置き場）、`source` と `source_sha256`（正本と複製時の hash）、`handoffs_dir`、`keep_referenced`（`[{"path": "<active な issue のディレクトリ>", "required": true}]`。文字列だけなら required。無くても止めない参照先は `required: false`）、`days`、`git_tracked`（handoff を git で追跡している repo は true。sweep / done / release が rename・削除を stage して `staged:` 行に出す。引用符を付けずに true か false を書く。`handoffs_dir` は `.tmp/handoffs` で終わるパス〈例: `sub/.tmp/handoffs`〉。`git_tracked` が真偽値でないか `handoffs_dir` が空か文字列でないと、receive / done / sweep / release は exit 2 で止まる。終わりが違うパスで exit 2 になるのは sweep / release / remind と `receive --title` で（remind は「確かめられなかった」の 1 行も出す）、パスを渡す receive / done はそのパスの場所だけを見る）、`release`（`closed_dirs`: issue-tracker.json が無い repo の閉じた状態のディレクトリ名、`handoff_field_regex`: issue の handoff 欄の正規表現）、`release_untracked`（`archive` で release が追跡外の handoff を handoffs_dir の親の `archive/handoffs/released/`〈既定では `.tmp/archive/handoffs/released/`〉へ移す。既定 `delete`）。相対パスは `.claude/` の親が基準。release は `--config` が無い時、cwd の git の作業ツリーの root（git の外なら cwd）にあるこのファイルを自動で読み、無ければ exit 2 で止まる（link を解いた先の `.claude/` の親が作業ツリーの root と違う時や、handoffs_dir が作業ツリーの外の時も exit 2。1.8.36）。`--only-main-worktree` は git の worktree の中では何も出さない
- `hook-user-prompt-submit` — `docs/*.md` 直近 3 ファイルを context 注入
- `hook-pre-tool-use-handoff` — handoff 命名規約（課題があれば `[YYYY-MM-DD]-issue-[ID]-[kebab].md`、無ければ `[YYYY-MM-DD]-[kebab].md`）検証、違反なら `exit 2` + stderr で reject
- `hook-post-tool-use` — CLAUDE.md / `.claude/skills/**` / `.claude/commands/**` 編集時に `hookSpecificOutput.additionalContext` JSON で公式 WebFetch レビュー reminder
- `hook-post-tool-use-regen`（**任意**・監視対象ファイルから派生成果物を生成している時のみ） — 監視対象の編集を検知し派生成果物を実際に再生成、各 generator の exit code を OR 結合して失敗を隠さず報告
- `hook-stop` — 1 時間以上未更新 handoff があれば更新リマインド。`git status --porcelain --untracked-files=all -- .tmp/handoffs` に出る未 commit の handoff があれば block
- `hook-session-start-setup.sh`（bash・本スキルの `scripts/`）— stdin の `session_id`（英数字・`_`・`-`・`.` だけ）ごとに `.tmp/session-start/<session_id>.json` へ開始時刻を書く。file が既にあれば書かない（resume・clear・compact でも同じ session_id で発火するため最初の時刻を保つ）。7 日を超えた file は消す。`.tmp/` を git で追跡する移植先では `.tmp/session-start/` を `.gitignore` に足す
- `pre-handoff-discovery-gate.sh`（bash・`.claude/hooks/`）— 上の表の行。置き場は先頭の `HANDOFF_DIR`・`DISCOVERY_LOG`（既定 `.tmp/handoffs`・`.tmp/discovery-log.md`）で、移植先で違う時はこの 2 つだけを書き換える。
- `stop-handoff-knowhow-gate.sh` / `pre-git-ledger-gate.sh`（bash・`.claude/hooks/`）— 上の表の 2 行。データの置き場は `CLAUDE_PROJECT_DIR`、script は hook の先頭に書いた完全パス（`ISSUE_TRACKER`・`KNOWHOW_CHECK`・`HANDOFF_LIFECYCLE`。既定は hook の隣の `.claude/skills/` の中）から呼ぶ（移植先で script を `.claude/scripts/` に置いた時は、その変数だけを `"$HERE/../scripts/<file 名>"` に書き換える。script が見つからない時は止めずに systemMessage を出す）。commit gate の待ち時間は検査 1 つにつき `LEDGER_GATE_TIMEOUT_SEC`（既定 15 秒）

各 script 冒頭で標準入力の JSON から `tool_name` / `tool_input.file_path` を取り、エラー抑制は個別コマンド単位で局所化する（PowerShell: `[Console]::In.ReadToEnd() | ConvertFrom-Json` + `-ErrorAction SilentlyContinue` / bash: `input=$(cat)` + `jq` または `python3` で parse + 各コマンド `2>/dev/null`）。

## session-ledger（指示と一時ファイルの台帳・任意採用）

> provenance: author-preference · id: session-ledger（運用者の好み。Anthropic の公式ベストプラクティスにこの形は無い）

利用者の指示を session ごとに全件記録し、完了の前に全件を満たしたかを確かめ、session の区切りで使い終わった一時ファイルと台帳を消す。script は `scripts/session_ledger.py`（標準ライブラリのみ。試験は `scripts/test_session_ledger.py` と `.claude/hooks/test_session_ledger_hooks.py`）。

- 台帳: `.tmp/session-ledger/<session_id>.json`（schema `session-ledger/v1`。hook の入力にあるのは session_id だけで、/rename の名前は無い）。書き込みは OS の lock（`.tmp/session-ledger/.lock` を全 session で共有。Windows は msvcrt.locking、POSIX は fcntl.flock。持ち主が落ちれば OS が外すので、古い lock の判定や奪取はしない。lock の file は消さない）で排他する。
- 指示の残し方: `user-prompt-capture.sh` は、python を起動する前に、bash だけで hook の入力を `<session_id>.spool/<pid>-<乱数>.raw` にそのまま書く（session_id を読み取れない時は `unknown.spool/`）。その後で script が台帳に入れ、台帳を保存してから file を消す。途中で時間切れになっても原文は残り、同じ session の次の指示・Stop と、台帳に書く操作（set・register・close など）が取り込む。台帳の行の `src` に file の名前を残し、同じ file を 2 度入れない。list・report は読むだけで、残っている分も `(spool)` として数える。
- 入れられない時の知らせ: 台帳に入らなかった file があれば「記録を保留（理由）: パス」を出す。原文も書けない時は「記録できなかった」を出す。どちらも利用者の入力は止めない。Stop は、取り込んでも残る物があれば `(spool)` として止める。`(spool)` は次の指示か Stop で自動で入るので、入れ直さない。「取り込めない file」（途中で切れた物・指示の文が無い物）だけは、書いている途中かもしれないので、もう一度 `list` を見て、残っていれば中を見て、指示なら `capture` に標準入力（`{"session_id": "<id>", "prompt": "<指示の原文>"}` の JSON。文だけを渡すと記録されない）で入れ直してから消す。件数の上限と、手で書き換えて番号を読めない台帳では、読める指示も自動では入らない。同じ理由の保留が続く時は、その原因を先に直す。file が残る間、close は 3 で終わる。
- 壊れた台帳: 中身を読めて JSON・形・UTF-8 が不正な時だけ、取り込む file がある時に `<session_id>.json.broken-<時刻>` に退け、新しい台帳を作る。20,000 字を超える文の全文も `<session_id>.texts.broken-<時刻>/` に移す（退けた台帳の `full_text` は元の場所のままなので、こちらを読む）。退けた台帳は「取り込めない file」として知らされ、残る間 close は 3 で終わる。中を見て、まだ要る利用者の指示だけを `capture` で入れ直してから、退けた台帳を消す（`no-action` の自動の turn などは入れ直さない。まだ使う一時ファイルは `register` し直す。全文の置き場は close が消す）。番号は U-001 から付け直されるので、退ける前に見た番号で `set` しない（退けた台帳が残る間、`capture`・取り込む物がある Stop・通った `set` が 1 行で知らせる）。退けた台帳だけが残り、今の台帳が無い時も、close は場所を出して 3 で終わり、退けて 24 時間を過ぎたら別の session の SessionStart の orphans が知らせる。ほかの process が掴んでいて開けないだけの時は「台帳を読めない」と出し、何も動かさない（待つか、続くなら原因を直す）。
- 自動の turn: Claude Code が自動で始めた turn（prompt の全体が `<task-notification>…</task-notification>` か `<agent-message …>…</agent-message>`・別の session からの連絡の `<cross-session-message …>…</cross-session-message>` のブロックだけ）は、記録は残すが `no-action` で入れ、1 行は出さない（退けた台帳が残る間の、番号の付け直しの 1 行だけは出る）。ブロックの外に文字があれば利用者の指示として untriaged にする。
- 未完の前の指示の知らせ: 利用者の指示を記録した時、同じ台帳にそれより前の untriaged・in-scope があれば、件数と U-id・状態・先頭 60 字を古い順に 10 件まで 2 行目に出す（同じ session で依頼が続いた時に、前の依頼を忘れないため。今の指示がまだ台帳に入っていない時は出さない）。その時だけ、`.claude/request-intake.json` の `hook_notice`（空でない文字列。200 字まで）を 3 行目に出す。このファイルが無い repo では出ない。出力は Claude の context に入り、利用者の画面に出るとは公式 docs に書かれていない。指示の文のうち UTF-8 で書けない文字（対になっていないサロゲート）は `?` に置き換えて記録する。
- 指示の状態: `untriaged`（記録しただけ）/ `in-scope`（今の作業の要件・未完）/ `satisfied`（evidence に実行したコマンドと結果か file:行）/ `issued`（ref CR-xx）/ `knowhow`（ref KH-xxxx）/ `requirement`（ref R-xxx）/ `no-action`（reason）。未消化は untriaged と in-scope。ref は実在を確かめる。issued は、終えていない CR に長期計画の順位（`plan_rank`。1 以上の整数）が無ければ exit 3 にする（どの finding にも `plan_rank` のキーが無い repo では確かめない。終わった状態の値は script 先頭の `CLOSED_VALUES`）。report の「証跡」の列は、evidence が無ければ reason を出す。
- 一時ファイル: `.tmp/` の下のファイルだけを `in-use` で足し（ディレクトリは扱わず、close も一時ファイルの消去に rmtree を使わない）、`done` は close で消し、`keep`（reason 必須）は残す。永続の置き場（`.tmp/session-ledger/`・`.tmp/handoffs/`・`.tmp/handoff-ledger.json`・`.tmp/handoff-ledger.lock`・`.tmp/discovery-log.md`・`.tmp/session-start/`・`.tmp/archive/`・`.tmp/harness-setup/`・`.tmp/work/`・`.tmp/skill-review-gate/`・`.tmp/local-propagation/`・`.tmp/push-queue/`）は足さず消さない。前の版で足されて台帳に残っている対象の外の行は、`in-use` のままでも close は待たない。消す直前に realpath で解決し直し、他の生きている session が in-use で持つものは消さない。
- 閉じる時の知らせ: close は、消した物と消せなかった物を「削除（種類）: 場所」「消せなかった（種類）: 場所」で出す（種類は一時ファイル・全文の置き場・台帳）。消せない物があっても残りと台帳は消し、台帳を消せれば 0、台帳を消せない時だけ 3 で終わる（0 でも残った物があるかは「消せなかった」の行で見る）。消せなかった物は、使っている process が終わってから close を打ち直す。一時ファイルだけは、台帳を消した後の close では消えないので、別の session が作り直した物でない事を見てから手で消す。閉じられない時の案内は、残っている物（未消化の指示・使用中の一時ファイル・残った file）の分だけを出し、orphans も同じ案内を出す。
- コマンド: `capture`（hook）/ `register --session S <path>...` / `set --session S U-xxx --status X [--ref|--evidence|--reason]` / `file --session S <path> --status done|keep` / `list --session S [--open]` / `report --session S` / `close --session S` / `end --session S` / `orphans --current S`。入口は `hook capture --session S --src F` を呼ぶ。終了コード 0 / 1 hook capture が読み直しに失敗（入口が「記録を保留」を出す） / 2 引数か台帳が不正、または台帳を開けない（「台帳を読めない」と出る。待つか、続くなら原因を直す） / 3 未消化・使用中の一時ファイルか残った file がある・台帳を消せない（close）・ref なし・終えていない CR に長期計画の順位が無い / 4 lock。
- hook（`.claude/hooks/`）: `user-prompt-capture.sh`（UserPromptSubmit）・`post-write-tmp-register.sh`（PostToolUse Write）・`stop-session-ledger-gate.sh`（Stop。未振り分けと、完了報告の印〈進捗サマリの「状態 | 完了」か report の表の見出し〉があるのに in-scope が残る時を 1 回の block にまとめる。`stop_hook_active` が true の turn では止めず、その残りを systemMessage で知らせる〈CR-251〉）・`session-end-ledger.sh`（SessionEnd）・`session-start-ledger-orphans.sh`（SessionStart。保存か後始末に失敗した session は「飛ばした」と 1 行で知らせ、ほかの孤児の知らせは続ける）。
- 限界: Bash で作った一時ファイルは PostToolUse で拾えないので `register` で足す。crash で SessionEnd が走らない時は次の SessionStart の orphans が拾う（ended か 24 時間更新なしの台帳と、退けて 24 時間を過ぎた台帳だけが残る session を孤児とみなす。全文の置き場だけが残った時は拾わないので、その session の id で close を打つ。spool に 24 時間以内の file がある session には触れない。全件消化済みなら消し、未消化は知らせる）。並行 session の生死は時刻で見分ける。生きている持ち主が止まったまま（ハング・PC のスリープ）だと、その間の書き込み操作は待ちの上限（`SESSION_LEDGER_LOCK_WAIT`、既定 5 秒）で exit 4 になる（capture は 1.5 秒で待つのをやめ、原文は spool に残る）。入口が原文を書き終える前に登録の timeout を超えた時は、その指示は残らない。ネットワークドライブ上では OS の lock が効かないことがある。作業中に割り込んで届いた指示で UserPromptSubmit が発火するかは公式 docs に書かれていない（導入した repo で実機で確かめる）。satisfied の中身の正しさは成果物のレビューで突き合わせる。

## local-targets・local-propagation（端末ローカルの対象・任意採用）

> provenance: author-preference · id: local-targets / local-propagation（運用者の好み。Anthropic の公式ベストプラクティスにこの形は無い）

公開リポジトリから、gitignore した `.claude/local-targets.json` に書いた端末ローカルの実在のリポジトリを扱う時の hook。移植の手順（コピーするファイル・登録・CLAUDE.md の段落）は `step8-step9-output-and-verify.md` の「Step 8 記録と検査の script・hook の移植」節。

- local-targets（`.claude/hooks/local_targets.py`）: git の pre-push の hook（入口 `git-pre-push-local-targets.sh`、`local_targets.py ensure` が置く）が、送る範囲に対象のパス・名前・`private_terms` があれば止める（評価できない時も止める）。PreToolUse の `pre-git-local-targets-gate.sh`（matcher `Bash`、timeout 60）は git の hook が効いていない時の補助。SessionStart の `session-start-local-targets.sh` が .gitignore の行・雛形・pre-push の hook を用意する。状態は `local_targets.py hook-status`。
  - 同じ pre-push の hook は、main の作業ツリーに `.claude/commit-identity.local.json`（形は下の commit-identity-gate の節）があれば、送る先にまだ無い commit と tag の作者・committer・tagger・文も会社のドメインと照らして止める。人の端末の push も見る。設定が無い時は知らせて通し、設定が読めない・`commit_identity.py` が無い・文字コードを読めない時などは止める。見つけるのは半角の `@` のすぐ後ろにドメインが続く形だけで、`%40`・全角の `＠`・base64・署名の中身・ドメインの直後に `.` と語が続く形・設定に無いドメイン・file の中身（`private_terms` に `@` とドメインを足した時だけ名前の照合が見る）は見つけない。
- local-propagation（`.claude/hooks/local_propagation.py`）: 移植できる要素（定数 `PORTABLE`）を変えた commit を各対象へ反映したか（または当てはまらないか）を gitignore した `.claude/local-propagation.json` に `record` で記録する。記録の 1 行はその commit 1 つの判断で、記録は基準（床）を動かさない。未反映は「基準より後の範囲の commit のうち記録の行の無いもの」（別の session の commit も数えるが、代わりに record しない）。範囲は `PORTABLE` から `NOT_PORTABLE`（移植しない台帳）を除いたもの。`--source` は繰り返せる（基準を作る record だけは 1 つ）。基準が壊れた時の案内は、壊れの理由に応じて元の床・今の基準・HEAD のどれかを出す。`status` は、記録の無い commit の行に、変えた要素の名前（`.claude/skills/<名前>` など）を 3 個まで添える（4 個以上は「ほか n」。merge の commit と、名前を取れない時は sha だけ）。
  - SessionStart の `session-start-local-propagation.sh`: 開始時刻（`.tmp/local-propagation/session-<id>.json`）を先に書き、前からある未反映・基準の無い対象・壊れた基準を stdout で知らせる（stdout は context に入る）。
  - PostToolUse と PostToolUseFailure の `post-tool-local-propagation.sh`（matcher `Bash|PowerShell`）: コマンドに commit・cherry-pick・revert の語があれば、出力（tool_response か error）の `[<branch> <sha>]` の行の sha を、この repo で解決できる物だけ（開始時刻を読める時は、committer の時刻が開始時刻以後の物だけ） `.tmp/local-propagation/commits-<id>.txt` に足す（この session が作った commit の記録）。PostToolUseFailure にも登録するのは、`git commit … && git push` で push が落ちても commit は残るため。python が無い・異常終了した時は systemMessage で知らせて通す。
  - Stop の `stop-local-propagation-gate.sh`: 次の順に見る。
    1. 対象ごとに、反映の記録の無い commit を git で調べる。
    2. その中に、この session が作った commit（`commits-<id>.txt` にある物）があれば、1 turn に 1 回止める（`stop_hook_active` の時は通し、残りを systemMessage で知らせる）。この回は 3 の拾い直しをしない。拾い直しの時間で hook が登録の timeout を超えると、止まるはずの物も通るため（CR-203）。
    3. 無ければ、入力の `transcript_path` の transcript から、Bash・PowerShell の tool_use（コマンドに commit の語）の結果に出た `[<branch> <sha>]` の行を拾い直し、post-tool と同じ確かめを通った sha を `commits-<id>.txt` に足して、もう一度 2 を見る。負荷の高い時に PostToolUse の hook が timeout で中断されると、出力も知らせも無く記録が落ちるため。transcript から取り出すのは sha だけ。時間の予算は 20 秒（期限の前に始めた git の 1 回を足して最大 30 秒）で、新しい sha から調べ、失敗・予算切れは黙って先へ進む。
    4. この session が作ったと確かめられない開始後の commit（コマンドに commit の語が無い・出力に commit の行が出ないもの）は、止めずに systemMessage で知らせる（止める時は、reason にその件数の行を足す）。帰属のある commit が無く開始時刻も確かめられない時も止めず、未反映の候補があれば件数を知らせる。python が無い・異常終了した時も、知らせて通す。
  - 知らせの届く先: 止める時の reason は Claude に届く。止めない時の systemMessage は利用者の画面に出るだけで、Claude の context には入らない（文の中の「この session が作った物なら record する」は、利用者が読む文）。Claude に届くのは次の SessionStart の知らせ（stdout。基準より後に記録の無い commit が残っている時だけ）になる。
  - git の 1 回の呼び出しは 10 秒まで（`GIT_TIMEOUT_SEC`）。超えた時は止めずに systemMessage（status・record は exit 3。ただし status の要素の名前を取る git だけは、超えても失敗しても exit 0 のまま、stderr に 1 行出して sha だけを出す）。1 回の hook の合計時間に上限は無い（Stop の拾い直しは予算で最大 30 秒。止めると決まっている回は 0 秒）ので、settings.json の登録では `timeout` を明示する。
  - 入口の python は WindowsApps の外で `-S -c "print(1)"` で起動を確かめてから選び、本体も `-S`（site を読まない）で起動する。
  - 対象へ反映する時の commit と push（決まりの正本は CLAUDE.md の KH-0021）:
    - 対象の index には、別の session の stage 済みの物がありうる。自分のパスだけを `git add -- <パス>` した後、commit の前に `git diff --cached --name-only` で自分のパスだけかを確かめる（確かめずに commit して、別の session の 20 file が混ざった事がある）。混ざっている時は commit せず、その session に先に commit してもらうか、対象の決まりにある外し方に従う。
    - 対象が push の経路（順番待ちの lock、sha を名指しする script など）を決めていれば、直接の `git push` でなくそれを使う（main が頻繁に進む対象で、直接の push は 10 回続けて先を越された）。一時の作業ツリーから送る経路では、gitignore された検査の道具がそこに無い事があるので、先に確かめる。経路が止めた時も、別の形で送らずに判断項目にする。
  - 試験: `python .claude/hooks/test_local_propagation.py`。
- local-diff（`.claude/hooks/local_diff.py`。hook ではなく手で使う道具で、要素 local-propagation に入る）: 上の記録は commit の単位でこちらから対象への向きだけを見るので、両側の HEAD の中身を直に比べ、両方の向きの差を行で出す。比べるのは `.claude/` の skills・hooks・agents・rules と直下の JSON、CLAUDE.md、AGENTS.md。`list` が残っている行を出し、`decide` が行ごとの決め（入れる・未定・入れない・合わせて変えた）を gitignore した `.claude/local-diff.json` に書く。「入れる」と「未定」は課題の番号が要り、中身がそろうまで出続ける。「入れない」と「合わせて変えた」は出なくなり、両側にある行はどちらかの中身が変わると戻る。後で反映する commit を record で「当てはまらない」と書く時は、差の一覧に「入れる」と課題の番号を残す（record の「当てはまらない」は status から消えるため）。名前や番号の違う組（`pairs`。選択の記録の `path_map` の組も自動では組にしない）と、repo ごとに中身を決める file（`ignore`）は、この file に手で書く。出力には対象の名前とパスがそのまま出るので、端末だけで見て公開側に貼らない。限界: 未 commit の変更は見ない。「入れない」と決めた片方だけの skill は、後で中身が変わっても出ない。終了コードは 0（残り無し）・1（残る行がある）・2（入力か設定の誤り）・3（比べられない対象がある・git の失敗）。形とほかの限界は script の先頭の説明。試験: `python .claude/hooks/test_local_diff.py`。
- 共通の注意（shell の起動時の出力）: hook は非対話の bash で動くので、通常は `~/.bashrc` などの profile を読まない。`BASH_ENV` を設定していて、その file が何かを出力すると、hook の stdout の JSON に混ざって Claude Code が読めなくなる。hook が働かない時は `BASH_ENV` と、その file の出力を確かめる。
- 限界（local-propagation）:
  - 止めるのは、その commit を作った session だけ（帰属は post-tool の入口の記録と、Stop の transcript からの拾い直し）。帰属するのは Bash・PowerShell のツールで出力に `[<branch> <sha>]` の行が出た commit だけで、`-q`・出力を捨てたもの・スクリプトや別名の中・rebase・merge の commit は帰属せず知らせになる。その中の自分の commit は、Stop の知らせが Claude に届かないので、エージェントが自分で `local_propagation.py status` を見て record する。
  - PostToolUse の入口を登録しない時は、帰属は Stop の拾い直しだけになり、拾い直しが空・失敗・予算切れの時、Stop は利用者に知らせるだけになる。
  - committer の時刻が開始時刻より前の commit は記録しない（時計のずれや GIT_COMMITTER_DATE では自分の commit も記録されず、開始時刻より前なので Stop は止めも知らせもしない）。
  - 別の session の sha が `commits-<id>.txt` に入ると（同じ session の時間内に別の session が作った commit の行を表示した時）、その session が record するか運用者が判断するまで止まる。運用者の回復: その sha が別の session の物と確かめたら `commits-<id>.txt` からその行を消すか、その commit の担当として record する。別の session の commit は代わりに record しない。
  - subagent のツールの PostToolUse は親と同じ session_id で届く（`agent_id`・`agent_type` が足される）ので、subagent が作った commit も親の session の記録に入る。
  - 拾い直しが効かない時: transcript の形が変わった時（Claude Code の内部の形で公式の契約ではなく、黙って空になる。Claude Code を上げた時は、PostToolUse を登録せずに commit させる実機の確認で、Stop が拾い直すかを見る）・transcript を開けないかパスの形が合わない時・拾い直しの失敗と予算切れ・開始時刻の file が無い session・subagent の transcript にだけある commit・1 回止めた後の 2 回目の終了・最後の turn の Stop の hook が中断された時。
  - 別の commit で止めると決まっている回も拾い直さない。記録の落ちた自分の commit は、その回は「確かめられない commit」の行に出るだけで（reason の中なので Claude に届く）、止めた原因の commit を記録した後の、次の応答の終わりの Stop が拾い直して止める。次の応答が無いまま終われば、その行に 1 回出ただけで終わる（基準があれば、次の SessionStart の一覧に出る）。基準の壊れた対象でその commit だけが残る時は、回復の案内も次の Stop で出る。
  - 拾い直しの間に別の所でできた commit と、足された反映の記録は、次の Stop で見る。判定の git だけで登録の timeout を超えた時と、止めると決まっていない回に拾い直しの途中で超えた時は、hook が中断されて通る（次の Stop がもう一度調べる）。
  - 前からある未反映は SessionStart が知らせるだけ。反映の中身の良し悪しと push したかどうかは見ない。
  - Git Bash で `record --target` に Windows のパスを渡す時は引用符で囲む（囲まないと bash が `\` を消す。誤りの文が受け取った値と、その可能性を示す）。

## catalog-gate（カタログの検査を commit の前に回す・任意採用）

> provenance: author-preference · id: catalog-gate（運用者の好み。Anthropic の公式ベストプラクティスにこの形は無い）

ベストプラクティスのカタログ（`.claude/skills/_shared/best-practices/` の下と `index.json` の `catalogs[].path` が指すファイル・`anthropic-principles/`・`anthropic-best-practices.json`）を壊す commit を止める git の pre-commit hook。移植の手順は `step8-step9-output-and-verify.md` の「Step 8 記録と検査の script・hook の移植」節。

- 振る舞い: 入口 `git-pre-commit-catalog.sh`（`catalog_gate.py ensure` が `.git/hooks/pre-commit` に置く。SessionStart の `session-start-catalog-gate.sh` も ensure を呼ぶ）が、main の作業ツリーの HEAD（無ければ `main`・`master` の branch）の版の `catalog_gate.py` と 3 つの検査 script を一時ディレクトリへ書き出して起動する。本体は commit される index の変更のパスから検査を割り当て（`best_practices_catalog.py check`・`anthropic_catalog.py --check`・`check_doc_practices.py check`）、index の写しに対して並べて回す。カタログに触れない commit では検査を起動しない。
- 止める時: 検査が通らない時は「[catalog-gate] カタログの検査（<名前>）が通らない: <誤り>。次の操作: `<検査のコマンド>` を手で実行して直し、stage し直して commit する」。評価できない時（python が無い・本体や検査の script が commit に無い・時間切れ・想定外の終了コード・symlink のカタログ・検査の前後で index が変わった）も「評価できない」の文で止める（fail-closed）。出力は 700 字で切り、写しのパスは `<写し>` に置き換える。
- 待ち時間: `CATALOG_GATE_TIMEOUT_SEC`（既定 40 秒、上限 90 秒）。Claude Code の hook ではないので、settings.json の `timeout`・onFailure の扱いには当たらない。
- python: 入口は `CATALOG_GATE_PYTHON`（ファイルのパスかコマンドの名前。どちらも名前が `python`・`python3`・`python3.N`・`py` の物だけを受け付ける）か、PATH の python3・python・py（この順。WindowsApps の物は飛ばす）を使い、本体と検査を `python -S` で起動する（site の読み込みを省き、起動を速くする）。
- 状態: `python .claude/hooks/catalog_gate.py hook-status --root .`（0 = 有効、3 = 別の pre-commit がある・`core.hooksPath` を使うなど人の判断が要る、2 = 誤り）。試験: `python .claude/hooks/test_catalog_gate.py`（一時 repo だけで回す）。
- 限界:
  1. `git commit --no-verify`（`-n`）は pre-commit hook を飛ばす（hook の回避は決まりで禁じ、ここでは止めない）。
  2. hook が入っていない clone・端末では効かない（`.git/hooks` は git の管理の外）。SessionStart の hook が入れ、入らない時は session の始めに知らせる。python の無い端末では SessionStart の hook も何もしない。
  3. 本体と検査の script は main の HEAD の版を使うので、検査の script 自体を直す commit は直す前の版で検査される（直した版が効くのは次の commit から）。worktree の branch が main と違う形のカタログを持つ時も main の版で検査する。
  4. 検査に要る入力が repo に無い時のカタログの変更と、入力を index と作業ツリーの両方から消す commit。
  5. `merge`（pre-merge-commit が動く）・`cherry-pick`・`revert`・`am`・`rebase` は pre-commit を呼ばない形がある。
  6. 課題台帳だけを変える commit では、登録簿の migrating のカタログの `cr` が閉じても検査を起動しない（次にカタログに触れる commit が止まる）。
  7. 検査の後に index を取り直してから、git が hook の後に index を読み直すまでの数ミリ秒の間に別の session が add した物は、検査されずに commit に入りうる（普通の commit では git が hook の間 index の lock を持たない）。検査の前後で index の指紋を比べるので、検査の間の add は「評価できない」で止まる。
  8. HEAD の `index.json` が壊れている時は固定の接頭辞だけで割り当てるので、その外の `catalogs[].path`（doc_practices）だけに触れる commit は通る。同じ commit で登録簿から外したファイルにも検査を割り当てない。
  9. submodule の中のカタログは見ない。
  10. 外から中断された時（Ctrl-C・ツールの待ちの上限）は一時ディレクトリ `catalog-gate-*` と子のプロセスが残りうる（repo は変わらない）。次に入口が動いた時に 1 日より古い一時ディレクトリを消す。
  11. `core.hooksPath` を設定した端末では `.git/hooks` の入口は動かない（hook-status が not-chained を返して知らせる。判定は、git が使う置き場を作業ツリーごとに全部見る）。同じ repo の `.githooks/pre-commit`（skill のレビューの gate）とは別の入口で、つながない。
  12. main の HEAD にも `main`・`master` の branch にも `catalog_gate.py` が無い repo では、登録簿のある作業ツリーの commit は止まる。python が見つからない時は、入口がカタログに触れない commit も含めて全部止める（`CATALOG_GATE_PYTHON` で指定する案内を出す）。入口が入ったまま main から `catalog_gate.py` を消した時は、それを戻す commit も同じ入口で止まるので、運用者が `.git/hooks/pre-commit` を退けてから戻し、戻した後に `catalog_gate.py ensure` で入れ直す（hook を外すのは人の判断）。
  13. ensure・hook-status の判定は `local_targets.py` とは別の実装で、コメントの中の入口の名前も、呼んでいるとみなす（`local_targets.py` はコメントを除く）。

## commit-identity-gate（作者のアドレスを commit の前に確かめる・任意採用）

> provenance: author-preference · id: commit-identity-gate（運用者の好み。Anthropic の公式ベストプラクティスにこの形は無い）

commit の作者・committer のメールに会社のアドレスを使わない決まりを、commit の前に確かめて止める hook。入口は `.claude/hooks/pre-git-commit-identity-gate.sh`（PreToolUse の matcher `Bash|PowerShell`、timeout 30）、本体は `.claude/hooks/commit_identity.py`。移植の手順は `step8-step9-output-and-verify.md` の「Step 8 記録と検査の script・hook の移植」節。

- 設定: gitignore した `.claude/commit-identity.local.json` に `{"blocked_domains": ["example.com"]}` の形で書く。値はドメインだけで、下位のドメインにも当たる。公開側のファイルと commit の文には値を書かない。起動したルートが worktree で設定が無ければ、主の作業ツリーの設定を見る。
- 照らす物: commit を打つ場所での `git var GIT_AUTHOR_IDENT` と `git var GIT_COMMITTER_IDENT`。止める時の文に、アドレスも会社のドメインも出さない。
- 設定が無い時は、確かめていないと知らせて通す（起動したルートが worktree の時は例外で、python が動かないか、主の作業ツリーを決められず設定の有無を言えなければ止める）。設定がある時に止めるのは、ドメインに当たる時、設定が開けない・形でない時、評価できない時（git が動かない、python が見つからない、など）、検査できる形でない commit の時。
- 検査して通す形は、Bash のツールの単独の `git commit` と、`git -C '<完全パス>'` を付けた同じ形。作者と committer を変えない次の物だけを付けてよい。一覧に無い物は止める。
  - オプション: `-q`・`-s`・`-n`（`--no-verify`）・`-m`・`-F` と、その長い綴り（`-n` を使ってよいかは移植先の決まりが決める。この hook は止めない）。
  - パス: `--` の後ろだけ。日本語のパスは引用符で囲む。
  - 環境変数の前置き: 名前が `<大文字の名前>_GATE…`（検査の口）か `GIT_INDEX_FILE` で、引用符を使わない物。
  - 先頭の HEAD の確かめ: `test "$(git rev-parse HEAD)" = '<40 桁>' && ` の 1 つだけ。
- 止める物の例: `--amend`・`-a`・`--author`・`-c`・`-C`（commit の後ろ）・`--fixup`・束ねた短いオプション（`-qm`）・`--` の前のパス・作者を変える環境変数の前置き・つないだ書き方・PowerShell のツールの commit。
- 文書の検査の hook（要素 doc-hygiene）は index を見て判定するので、もっと狭い形（`-q` と `-m` だけ）しか通さない。両方を選んだ移植先では、狭い方に従う。
- 限界:
  1. コマンドの文字列に語が現れない書き方（変数・別名・script の中の commit など）は見ない。
  2. commit を作るほかの命令（merge・revert・cherry-pick・rebase・am・pull・commit-tree）と、元の作者を引き継ぐ commit は見ない。
  3. 人の端末、Codex、ほかのリポジトリから起動した session では働かない。
  4. Bash のツールの環境だけに入った GIT_AUTHOR_EMAIL などは見えない。判定から commit までの間に設定が変わった時も同じ。
  5. この hook が起動しない時と、30 秒の時間切れの時は、Claude Code の動きで検査なしに通る。
  6. 照らすのは書いたドメインだけで、設定に足し忘れたドメインは通る。
  7. commit という名前の branch の push や、git の後ろに commit の語があるだけの命令も止めることがある（文字列を探すだけなら Grep・Read・Write を使う）。止めないのは、`git -C commit status` のように、`-C`・`--git-dir`・`--work-tree`・`--namespace` の値だけが commit で、命令が status か無しの、Bash の単独のコマンドだけ（`git -C commit log` は止まる）。
  8. 1〜6 があるので、git config の `user.email` と `user.useConfigOnly=true` は省かない。要素 local-targets も採る時は、1〜5 で漏れた commit を、その pre-push の hook が公開の前に同じ設定で照らして止める。
