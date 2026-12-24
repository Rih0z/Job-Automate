---
name: test-first-development
description: "開発の基本サイクル。利用者の機能・改善・不具合の要望を JSON の要件台帳（requirements/v1）に原文で記録し、要件ごとに失敗するテストを先に書いてから実装し、利用者と同じ経路で確かめた証跡を付けて完了にする。台帳の操作と改ざん検査の CLI（標準ライブラリのみ）と、出典つきの TDD 観点 35 件（criteria/tdd-practices.json）を同梱する。Use when the user asks 'テストを先に書いて実装して', 'TDD で進めて', '要望を台帳に記録して', '要件を JSON で管理して', 'テストファーストで', or when starting code changes in a project that keeps docs/requirements.json. 使わない場面: harness・skill・運用の決まりへの要望の記録（issue 台帳や knowhow を使う）、工程ごとの別エージェントのゲートまで回す時（single-session-tdd がこの skill の上にゲートを足す）、成果物の採点だけ（review-gate）。"
metadata:
  provenance: official-derived
  version: "1.5"
---

# test-first-development — 要件台帳とテストを先に書く開発

コードを書く・直す作業の基本の順序と、それを支える要件台帳。根拠は Anthropic の 3 つの文書にある。

- 要件を JSON の一覧で持ち、状態欄だけを変え、テストを消さない（https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents）
- 作業前にテストを作り、構造化した形式で追う（https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices）
- 失敗するテストを書いてから直す。合否の返る確認と証跡を用意する（https://code.claude.com/docs/en/best-practices）

テストの書き方の観点は `criteria/tdd-practices.json`（35 件。出典・引用・must_pass つき）が正本。足すケースと代役の種類の選び方は、登録簿の test-design が持つ（手順 2）。この SKILL.md に観点を重ねて書かない。資料の間で意見が分かれる点は同じ JSON の `disagreements` にある。

## 守ること（手順のどこでも優先する）

- テストを通すために、テストを消す・無効にする・アサーションを消す・期待値を緩める・期待値を実装に合わせることをしない。合否を判定する仕組み（実行基盤・比較・採点 script）も書き換えない。
- テストが誤っている・仕様と矛盾する・実現できないと判断したら、書き換えたり迂回したりせず、作業を止めて理由を利用者に報告する。
- 実装をテストより先に書かない。先に書いてしまったら、「実装や直しが先に入った時（Red の取り直し）」の節に従って Red を取り直す。取り直していない振る舞いのテストは、TDD の証跡に数えない（後付けの確認として扱い、報告にそう書く）。
- 台帳の要件を消さない。原文（text）と種類（kind）を書き換えない。取り下げは withdrawn と理由で残す。

## 前提

- Python 3.8 以上（標準ライブラリだけを使う）。
- 以下の `L` は `python .claude/skills/test-first-development/scripts/requirements_ledger.py` を指す。他の repo に写した時は、写した先のパスに読み替える。
- 台帳の既定の場所は `docs/requirements.json`。無ければ最初に `L init` する。

## 手順（要件 1 件ごとに繰り返す）

1. **要件を記録する**: 依頼の要件を原文のまま `L add --text "<原文>" --kind feature|improvement|bug [--priority P1|P2|P3]` で入れる（`--priority` を省くと P2）。言い換えや要約を text にしない。曖昧な点は実装で決めず利用者に聞き、答えも add する。
2. **テストの一覧を作る**: 着手する要件を `L status R-xxx in-progress` にし、確かめるケース（正常・異常・境界・既存の振る舞いを壊さない確認）を一覧に書く。期待値は仕様から決め、実装を動かした出力を正解にしない。どのケースを足すかと代役の選び方は、`.claude/skills/_shared/best-practices/general/test-design.json` の先頭にある場面の表 `ext.situations` だけ（先頭の約 110 行）を読み、when に当たる場面の項目を ID で検索して候補にし、この変更に効かない物は外す（当たる場面が無い時と、ファイルが無い環境では省く）。
3. **失敗するテストを 1 つ書く**: 一覧の 1 件をテストにして実行し、予想どおりの理由（未実装）で落ちることを確かめる。構文・import・設定の誤りで落ちているなら Red ではない。テストのパスは `L status R-xxx in-progress --tests <パス>` で台帳に足す。
4. **通す最小の実装**: そのテストを通す分だけ書き、既存の全テストも通す。テストの入力だけに合わせた決め打ちを残さない。
5. **緑のまま整理する**: 全テストが通っている時だけ構造を直す。振る舞いの変更と混ぜない。一覧の残りがあれば 3 に戻る。
6. **確かめて完了にする**: 利用者と同じ経路（CLI・画面・API）で動かして確かめ、実行したコマンドと出力を証跡にして `L status R-xxx passing --evidence "<コマンドと出力の要約>"` にする。下の書式で報告する。

1 回の依頼で終わり要件が 1 件だけの小さな修正では、台帳を省いて 2〜6 だけを行ってよい（台帳と TDD-01・02・33・34 は、文脈をまたぐ作業のための観点）。

作業中に届いた要望をその場で台帳に足すかどうかは、この skill では決めない。決まりにする repo は CLAUDE.md に書く。

## 欠陥を直す時（レビューの指摘・不具合）

- **振る舞いの欠陥**: 仕様・テスト戦略・利用者の期待から外れた、テストで観測できる出力・状態・エラー。
- **振る舞いを変えない直し**: 名前・構造・コメント・文書・ログの文言の直し。再現のテストは求めず、既存のテストが直しの前後で通る記録で確かめる（手順 5 の整理と同じ）。迷う時は振る舞いの欠陥として扱う。
- **数えない失敗**: 直しが対象に入ったまま、その一部を変異させて取った失敗と、直しが入る前の版だと示せない版で取った失敗。テストが欠陥を捕まえることの確認であって、Red の代わりにはしない。直しが先に入った後で取った失敗は、次の節の 4 条件を全部満たす時だけ Red に数える。

1. 直しごとに、区分（振る舞いの欠陥／振る舞いを変えない直し）を作業の記録（課題・変更計画・PR の本文のどれか）に書く。区分が無いと、振る舞いが変わる直しを「変えない直し」としてテストを省いたかを確かめられない。
2. 振る舞いの欠陥なら、直しを書く前に、その欠陥を再現して落ちるテストを書いて実行する（Red。TDD-10）。Red の記録（コマンドと失敗の出力）は、直しの commit より前の commit か、作業の記録に残す。
3. 直しが先に入ってしまったら、次の節に従って取り直す。取り直していないテストは、報告の「後付けの確認」に書く（「守ること」のとおり）。

## 実装や直しが先に入った時（Red の取り直し）

テストを先に書く順序は変わらない。これは誤った時の戻り道で、最初から選ぶ手順ではない。取り直しを認める条件の正本はこの節で、review-gate の観点・TDD-08・TDD-10・three-agent-tdd-workflow はここを指す。

次の 4 条件を全部満たす時だけ、取り直した失敗を Red に数える。先に入った物が未 commit でも、commit 済みでも、push 済みでも同じ手順で、公開した履歴は書き換えない。

1. **入る前の版で動かす**: 先に入った物の最初の変更より前の commit を別の作業ツリーに取り出し、テスト（と 2 の空の受け口）だけを足す。commit の ID と、その作業ツリー全体の `git status --short` に足した物しか出ないことを記録する。入る前の版が commit に無い時（前から別の未 commit の変更があった時）は、その基の commit を取り出し、変更のあった file の、入る前に残した写しを重ねる。各 file の sha256 が写しを残した時の記録と同じことと、`git status --short` に写しの file と足した物しか出ないことを記録する。
2. **症状で落ちる**: その版で、欠陥の症状（機能の実装なら、まだ無い振る舞い）を見る assert で落ちた記録（コマンドと出力）がある。名前や継ぎ目が無いことによる失敗と、期待値の無い実行の出力は数えない。機能の実装で、テストが呼ぶ名前が前の版に無い時だけ、振る舞いを持たない空の受け口を足してよい（足した差分を記録する）。
3. **同じテストが通る**: 実装や直しが入った版で、2 と同じテスト（file の sha256 が同じ）と既存の全テストが通った記録がある。
4. **隠さず書く**: 何が先に入り、どう取り直したかを、作業の記録と報告の「Red の取り直し」に書く。

- **取り直せない時**: 入る前の版を示せない、または症状を見るテストを置けない時は、Red に数えない。その実装や直しをこの変更から外し、別の課題に送ってテストから書く。
- **通った後にテストの誤りを直した時**: 「守ること」のとおり報告して、直すと決まってから行う。この変更で Red を取ったテストの入力・動かし方・assert を、実装が通った後に、実装を変えずに直したら、直す前の Red は数えず、直したテストで 1〜4 の取り直しをする。テストだけの差分と、期待値を緩めていないことも記録する。仕様の変更で先にテストを変えて Red を見る時と、前からある機能のテストの整理は、これに当たらない。

記録から観測できないこと（作業の記録や commit の並びを意図して偽ること、未 commit の直しを捨てて書き直したかどうか、テストを書いた時に直しを知っていたかどうか、取り直しのテストを先に書いた実装に合わせて作ったかどうか）は、判定の対象にしない。

## 完了報告の書式

```
要件: R-xxx「<原文>」→ passing
テスト: <テストのパス>（Red: <失敗を確かめたコマンドと、落ちたテスト名>）
証跡: <利用者と同じ経路で確かめたコマンド> → <出力の要点>
後付けの確認: <実装が先に入り、Red を取り直していないケースを列挙。無ければ「なし」>
Red の取り直し: <取り直したテスト、先に入った物、入る前の commit。無ければ「なし」>
直しの区分: <振る舞いの欠陥／振る舞いを変えない直し。欠陥なら Red の行に再現のテスト。直しが無ければ「なし」>
```

## 台帳（requirements/v1）

```json
{"schema": "requirements/v1", "requirements": [
  {"id": "R-001", "text": "<利用者の原文>", "kind": "feature|improvement|bug",
   "priority": "P1|P2|P3", "status": "pending|in-progress|passing|withdrawn",
   "added": "YYYY-MM-DDTHH:MM:SSZ", "updated": "YYYY-MM-DDTHH:MM:SSZ",
   "tests": ["<--root からの相対パス>"], "evidence": "<文字列>|null", "reason": "<文字列>|null"}]}
```

| 現在 → 次 | 可否 |
|---|---|
| pending → in-progress / withdrawn | 可（withdrawn は --reason 必須） |
| in-progress → in-progress | 可（--tests の追記・--evidence の更新） |
| in-progress → pending / withdrawn | 可（evidence は消える） |
| in-progress → passing | 可（tests が 1 件以上・全て実在・空白だけでない evidence が必須。in-progress の時に --evidence で保存してあれば、--evidence を省ける） |
| passing → in-progress（再オープン） | 可（evidence は消える。--evidence は付けられない） |
| それ以外（pending → passing、passing → withdrawn、withdrawn から出る変化など） | 不可 |

- `--tests` は追記だけで、消す手段は無い。
- テストファイルを移動・改名して tests が実在しなくなった要件は、次の順で付け替える。
  1. passing なら `L status R-xxx in-progress` で再オープンする（passing から直接 withdrawn にはできない）。
  2. `L status R-xxx withdrawn --reason "テストファイルの移動: 旧 → 新"` にする。
  3. 同じ原文で `L add` し直し、新しいパスで手順 2 から進める。
- 終了コード: 0 成功 / 1 検証の失敗（違反・禁止の遷移・台帳が無い・読めない・壊れている）/ 2 引数の誤り。

## 改ざんの検査

- `L check`: 形・状態ごとの条件（passing の tests の実在と evidence、withdrawn の reason）を確かめる。add・status・list も先に同じ検査をし、違反が 1 件でもあると何も書かずに exit 1 で止まる。ただし、この事前の検査は tests の実在を見ない。passing の要件のテストファイルが後から消えたことは `L check` でしか分からない（status が実在を見るのは、passing にする要件の tests だけ）。
- `L check --against <前の版>`: 前の版から要件が消えた、原文・種類が変わった、tests の要素が消えた、withdrawn が戻った、のどれかで exit 1。commit の前に、次の 2 行で前の版を取り出して比べる（bash・Windows PowerShell 5・PowerShell 7 で同じ）。

  ```
  python -c "import subprocess,sys; d=subprocess.check_output(['git','show','HEAD:docs/requirements.json']); open(sys.argv[1],'wb').write(d)" <一時ファイル>
  L check --against <一時ファイル>
  ```

  - `git show … > <一時ファイル>` は使わない。Windows PowerShell 5 の `>` は UTF-16 で書くので、「前の版の JSON が読めない」で exit 1 になる。
  - 台帳がまだ一度も commit されていない時は 1 行目が失敗するので、`--against` を付けずに `L check` だけを行う。
- 違反が出た時の直し方:
  - 形の違反（欄の欠け・型・時刻の形式など）は、違反の行に出た要件を手で直す。直した後で `L check --against <前の版>` も通す。
  - `--against` の違反（消えた要件・書き換えた原文・消えたテスト・戻した withdrawn）は、意図した変更ではないので `git checkout -- docs/requirements.json` などで前の版に戻し、CLI の操作でやり直す。
  - どちらか判断できない時は、台帳を直さずに利用者に報告する。

## 使用例

利用者:「CSV の取り込みを足して。あと文字化けもしないように」

1. `L add --text "CSV の取り込みを足して" --kind feature` → R-001、`L add --text "文字化けもしないように" --kind improvement` → R-002。
2. R-001 を in-progress にし、テストの一覧（ヘッダのみ・空ファイル・列数の違う行）を書く。
3. ヘッダのみのケースのテストを書き、未実装で落ちることを確かめ、`--tests tests/test_import.py` を付ける。
4. 通す最小の実装 → 全テスト green → 整理 → 一覧の残りへ。
5. 実際の CSV で CLI を動かし、`L status R-001 passing --evidence "pytest 6 passed; import sample.csv → 120 rows"`。
6. 途中で利用者が「Excel も」と言った: この skill だけでは扱いを決めない。CLAUDE.md に決まりがあれば従う（無ければ利用者に台帳へ足すか聞く）。

## テスト

`python -m unittest discover -s .claude/skills/test-first-development/scripts -p "test_*.py"`（CLI のテストがプロセスを起動するので数分かかる）

## 更新履歴

- 1.5 (2026-12-24): 節「実装や直しが先に入った時（Red の取り直し）」を足した。実装や直しがテストより先に入った時は、入る前の版を別の作業ツリーに取り出して Red を取り直し、4 条件を全部満たす時だけ数える。1.2 の「戻して取った失敗は数えない」を、直しが入ったままの変異と、入る前の版だと示せない失敗に絞った。TDD-08・TDD-10 の check_ja と完了報告の書式も合わせた（CR-208）。
- 1.4 (2026-12-24): 前の版の取り出し方を、Windows PowerShell 5 でも UTF-8 のまま書ける形に直した。保存済みの evidence がある時の省略、add・status・list の事前の検査が tests の実在を見ないこと、`--priority` の既定（P2）を書いた（CR-59）。
- 1.3 (2026-12-24): 手順 2 で、登録簿の試験の作り方のカタログ（test-design）から、場面に当たる項目を引く文を足した（CR-211）。
- 1.2 (2026-12-02): 節「欠陥を直す時（レビューの指摘・不具合）」を足した。振る舞いの欠陥と振る舞いを変えない直しを区分し、欠陥は直しを書く前に再現のテストで Red を取る（TDD-10）。直しを入れた後で戻して取った失敗は Red に数えない。TDD-10 の check_ja にも同じ除外を入れた。完了報告の書式に「直しの区分」の行を足した。
- 1.1: テストファイルを移動した時の付け替えを、再オープンを挟む 2 段の手順に直した。禁止事項を冒頭に移し、前提（Python の版）、完了報告の書式、台帳が未 commit の時と違反が出た時の扱いを足した。
- 1.0: 初版（CR-56）。要件台帳の CLI と試験、出典つきの TDD 観点 35 件。
