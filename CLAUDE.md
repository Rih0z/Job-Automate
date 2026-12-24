# Job-Automate — Claude Code リファレンス

@AGENTS.md

このリポジトリは **(1) 自身のAI活用業務自動化のためのプロンプトライブラリ** であると同時に、**(2) 他のリポジトリに clone してセットアップ・レビューを行うための harness 提供リポジトリ** である。**(2) が本リポジトリの中核目的**: `agent-harness-bootstrap` / `harness-setup-review` 等の skills を通じて、対象プロジェクトを Anthropic 公式ベストプラクティス準拠の最適な状態にする（詳細は下記「他プロジェクトのセットアップ依頼への対応」節）。
Claude Code でプロンプトを開発・改善するときのガイドです。

プロンプトは成果物の種類ではなく**業務ワークフロー単位**で `workflows/<name>/` に束ねる（ハーネスの考え方は [workflows/README.md](workflows/README.md)）。Claude Code が自動検出する実行可能な Skills はリポジトリ直下 `.claude/skills/` に置く。

**別プロジェクトのセットアップに使いたい場合**: このリポジトリを対象プロジェクト直下の `.setup-automate/`（gitignore 対象）に clone し、その中で Claude Code を起動して「親ディレクトリ（`..`）をセットアップして」「ここのやり方を `<対象>` にも入れて」等、**目的が伝われば表現は問わない**旨をこの CLAUDE.md 自体が常時 context にロードされることで保証する（clone しただけで自動実行はされない — Claude Code は明示的な指示なしにファイルを実行しない設計のため、開始の一言だけは必要）。詳細手順は下記「他プロジェクトのセットアップ依頼への対応」節、配置・gitignore・再同期は [docs/setup-guide.html](docs/setup-guide.html)（正本 docs/pages/setup-guide.json）に掲載。

---

## アップロードポリシー（公開リポジトリ）

このリポジトリは公開 GitHub リポジトリである。**汎用的に再利用できるプロンプト・スキルのみ**をアップロードし、**特定の企業名・製品名・顧客名・社内プロジェクト名など、特定の企業やプロジェクトに紐づく情報を含むものはアップロードしない**。

- **commit の作者のメール** <!-- KH-0025 -->: 作者・committer に会社のアドレスを使わない（利用者の判断、CR-80）。repo の git config に個人用の `user.email`・`user.name` と `user.useConfigOnly=true` を設定し、git が自動でアドレスを作らないようにする。commit の前に `git var GIT_AUTHOR_IDENT` と `git var GIT_COMMITTER_IDENT` で確かめ（Claude の commit では hook〈`.claude/hooks/pre-git-commit-identity-gate.sh`〉が、gitignore した `.claude/commit-identity.local.json` の会社のドメインと照らして止める。この設定が無い時は知らせるだけで、別名・script の中の commit、merge や cherry-pick、ほかのリポジトリから起動した session は見ない〈限界の全部は agent-harness-bootstrap の hooks-reference.md〉ので、git config の設定は省かない。push の前には git の pre-push hook〈CR-198〉が、同じ設定で送る commit・tag の作者と文も照らして止める〈見つける書き方の限界は KH-0025〉。会社のドメインの設定を消す・減らすのは人が決める）、別の場所に clone したら git config と会社のドメインの設定を作り直す。端末ローカルの対象など、エージェントが commit する他のリポジトリでも初めて commit する前に同じ設定をし、自分が作った未公開（どのリモートにも push していない）の commit に会社のアドレスがあれば push 前に付け直す（CR-121。`--amend` は hook が止めるので、手順は `.claude/knowhow.json` の KH-0025）。公開済みの履歴は書き換えない
- 他プロジェクト由来の設計パターンを本リポジトリに取り込む場合、そのプロジェクト固有の名称・識別子・条文番号・実装詳細を引用せず、一般化した設計原則として書き直す
- 既存ファイルを更新する際も、意図せず固有名詞が混入していないか確認する（コミット前に企業名・製品名で grep する等）
- 該当する社内知見・非公開プロジェクトの情報が必要な場合は、このリポジトリでなく非公開のリポジトリ/ドキュメントで管理する
- **端末ローカルの監査・テスト対象**（例外） <!-- KH-0013 -->: 実在のリポジトリを監査・テストの対象にする時は、gitignore した `.claude/local-targets.json`（形は `.claude/local-targets.example.json`）にだけ書き、公開側には置き場と決まりだけを書く。ファイルが無い・対象が無い環境では推測せず利用者に聞く。対象の一覧は `python .claude/hooks/local_targets.py list`。例外にした理由: 観点を実際のリポジトリで確かめて直すには対象が要るが、公開リポジトリには業務のリポジトリの名前を書けず、指示だけでは混入を防げなかった（経緯は CR-74・CR-80）。そのため git の pre-push hook（`.claude/hooks/git-pre-push-local-targets.sh`、状態は `local_targets.py hook-status`）が名前の混入を止める。`--no-verify`・`core.hooksPath` の変更で hook を飛ばさない。
- **端末ローカルの対象への反映** <!-- KH-0021 -->: 課題を終えた時と、ベストプラクティス・移植できる要素（`.claude/skills/`・`.claude/hooks/`・`.claude/agents/`）を変えて commit した時は、上の local-targets の各対象（git のルートごと）へ反映し、対象で commit・push する。対象の CLAUDE.md の決まりに従い、対象の未 commit の変更には触れず自分が変えたパスだけを commit し、fast-forward でない push は止めて判断項目にする。反映したら `python .claude/hooks/local_propagation.py record` で gitignore した `.claude/local-propagation.json` に記録する（当てはまらない時も、何を見て判断したかを理由に書いて記録）。記録が無いまま session を終えようとした時に止める Stop の hook（`stop-local-propagation-gate.sh`）と、前からある未反映を知らせる SessionStart の hook を登録している（CR-102。Stop を通っても反映済みとは限らない。止める条件と限界は agent-harness-bootstrap の hooks-reference.md）。課題の実装と審査が終わったら、`python .claude/hooks/local_diff.py list` で両方の向きの差を見て、その課題で触れた行を決め、展開する。後で反映する物は「当てはまらない」と記録して終わりにせず、差の一覧に「入れる」と課題の番号を残す。一覧の出力には対象の名前が出るので、公開側に貼らない。状態は `python .claude/hooks/local_propagation.py status --root .`。理由: 対象を監査・テストの対象として登録しただけでは、こちらの改善が対象へ届かず、漏れに誰も気づかなかった（CR-102）。

---

## 応答ルール

作業完了を報告する際は、編集・作成した全ファイルの完全パスを応答に明記する。作業の完了・区切りの報告（trivial な修正の報告を除く）では、その一覧の後に、引継ぎ資料の完全パス（作らなかった時はその旨）、次の session への prompt（貼って使う文面として下の KH-0027 の形）、長期計画の HTML の完全パス（このリポジトリは docs/roadmap.html を絶対パスにしたもの）を出す（下の「判断をお願いする項目」はその後で、応答の最後のまま）。 <!-- KH-0031 -->

課題の示し方 <!-- KH-0033 -->: 利用者に向けた応答（途中の報告・進捗の表・判断をお願いする項目・要望の反映先・次の session への prompt を含む）で課題や決まりを挙げる時は、番号だけで書かず、何をする物かが分かる短い題名を付ける（例: 「CR-187（実装と docs の対応を管理する）」）。対象は CR・issue/ の票・KH と、計画の段や小段の記号（段 B・B1 など）。1 つの応答の中の 2 回目からは番号だけでよいが、進捗の表と判断をお願いする項目では毎回付ける。進捗の表の「問題」は、番号を知らない人にも何に取り組んでいるか分かる文にする。題名は、課題は順位表の「内容」か台帳・票、ほかは決まりや計画の本文を、意味を変えずに短く要約して書く。

貼って使う文面（運用者の好み） <!-- KH-0027 -->: 利用者が他の場所へ貼るために求めた文面（メール本文・返信案・チャットの投稿・共有用の文など）は、行頭に引用の記号（▎ や >）を付けず、貼る文面だけを言語指定 `text` のコードブロックに入れる。説明はブロックの外に書き、ブロックの中では Markdown の装飾を使わず、文の途中で手で改行しない（段落の区切りは空行）。件名と本文のように貼る先が分かれる時はブロックを分ける。応答の決まった報告（進捗の表・完全パスの一覧など）は対象外。

判断が必要な項目の扱い（運用者の好み）: 基本は人間に聞かず、一時しのぎ（暫定回避・互換層・先送り）を避け、他エージェントのレビュー（複数の観点で）に相談しながら、長期的に最適な案を選んで進める。人間の判断が本当に必要なもの（破壊的・不可逆な操作／認証情報／金銭が発生する外部コスト／見た目や文言などの純粋な好み／機密・顧客への影響／方針の大転換／レビューが収束しない場合）だけを、完全パスの一覧の後ろ、応答の**最後**に独立したブロック「判断をお願いする項目」として出す。各項目は、本文や他の資料を見なくても判断できるよう、①何の話か ②選択肢と、選んだ時に起きること ③推奨案と理由 ④上の7種のうち該当する名称、を自己完結で書く。完了報告で該当が無い時だけ「判断項目なし」と書く。返事を待つ項目は 1 つのページ（docs/decisions.html、正本 docs/pages/decisions.json）にも載せる: 項目を出した session が、答えの残し先の課題と一緒に同じ turn で足し（次の番号と、先頭の「全部 a」で変わる物の表も直す）、render し、応答のブロックの先頭でこのページの完全パスと「全部 a」「1a 2b」の答え方を示す。答えを受けた session が、答えをページに書いた残し先の課題の note に写し、実施を引き受ける課題を決めてから項目を消す（番号は詰めず、使い回さない。次の番号はページに書いてある）。ページを直す時と利用者に示す前に、ほかのリポジトリの票で答え済みになっていないかを確かめる。ページに 7 種の名称は書かなくてよく、会社名・ほかのリポジトリの名前・個人のアドレス・守りの弱い所の細かい説明は書かない。 <!-- KH-0035 -->

利用者の新しい要望の扱い <!-- KH-0006 -->: 作業中に利用者が新しい要望・好み・やり方の指定を述べたら、関係する issue（このリポジトリでは `compliance-status.json` の CR）に原文を残し、今後も守る決まりなら `.claude/knowhow.json` に KH として入れて反映する（手順は issue-lifecycle-tracking の「起票の前に関連 issue を確かめる」節。knowhow の反映は commit 前の hook が確かめる）。この作業だけの 1 回きりの指示で関係する issue も無いなら issue は作らない（独立した依頼は次の KH-0034 に従う）（指示そのものは session の間、下の台帳に記録される）。完了報告に「要望の反映先」（issue のパス・KH-ID・なし）を書く。

依頼の受け方 <!-- KH-0034 -->: 利用者と話す session（起点）は、新しい依頼の受け付け・課題の棚卸し・関連付け・優先順位付け・振り分け・進み具合の確認・長期計画と引継ぎ資料の更新に集中し、課題の実装は独立したエージェント（受け手）に 1 件ずつ任せる。このリポジトリでは、利用者が毎回求めなくても振り分ける（役割・渡し方・1 件終えるごとの手順は issue-lifecycle-tracking の [parallel-work.md](.claude/skills/issue-lifecycle-tracking/references/parallel-work.md)）。依頼が届くたびに、作業に入る前に [.claude/request-intake.json](.claude/request-intake.json) の `decide` を上から当てる。返事と小さな直しはその場で終え、好みややり方の指定には直ちに従う（今後も守る決まりなら KH-0006 のとおり入れる）。動いている課題への追加は、課題に書いてからその受け手に伝える。それ以外は、その turn のうちに起票（既にある課題なら原文の追加と順位の引き上げ）と長期計画の更新を同時に済ませてから受け手に任せ、すぐに渡せない課題は順位表で待たせて、引継ぎ資料から参照できるようにする。KH-0006 と issue-lifecycle-tracking の「1 回きりの指示で関係する issue も無ければ記録しない」とぶつかる時は、この決まりに従う（関連の確認〈KH-0005〉と合格の条件〈KH-0018〉はこの決まりでも省かない）。

課題の起票の形 <!-- KH-0005 --> <!-- KH-0018 -->: issue-lifecycle-tracking の「起票の前に関連 issue を確かめる」節に加えて、課題には合格の条件（何を確かめたら終わりかを、確かめ方の分かる文で）と、関連する課題のリポジトリ相対パスを書く。台帳の CR は `acceptance` と `related: [".claude/skills/_shared/compliance-status.json#CR-xx", ...]` で、新しい CR の欠けは commit の前に check-new が止める。issue/ の票は「## 完了条件」の節がこれにあたり、関連は先頭の長期計画の行の次の `関連: <パス>、<パス>` の 1 行に、`.claude/skills/_shared/compliance-status.json#CR-xx` や `issue/anthropic-0x.md` の形で書く（書き方は issue-lifecycle-tracking の「関連:」欄と同じ。issue/ は related の検索と check-new の対象の外なので、`grep` で確かめて手で書く。置き場を寄せるのは CR-77）。手順は issue-lifecycle-tracking。

session の指示の台帳（運用者の好み） <!-- KH-0010 -->: 利用者の指示は hook が全件を原文で `.tmp/session-ledger/<session_id>.json` に記録し、`[session-ledger] U-xxx を記録` の 1 行が届く。その turn のうちに `session_ledger.py set` で振り分け、完了を報告する前に `report` の表を貼って in-scope を残さず（satisfied・issued のほか、該当すれば knowhow・requirement に振り分け直す）、session を区切る時に一時ファイルを done/keep にしてから `close` する（Stop hook が未振り分けと、完了と報告したのに満たしていない指示を止める）。状態の意味・コマンド・限界は agent-harness-bootstrap の hooks-reference.md「session-ledger」節。

作り方の基本 <!-- KH-0020 -->: 実装は最初は可能な限り単純な形で作り、重い仕組み（新しい層・汎用化・推測の機能・独自の判定）は、試験や実際の運用で必要と分かってから必要に応じて足す（Google eng-practices の「今必要な問題を解く。将来要るかもしれない問題を推測して解かない」と同じ向き）。単純は場当たりではない: 根本原因を直し、影響先を確かめる。作る前の判断と既存の点検の手順は [minimal-first-development](.claude/skills/minimal-first-development/SKILL.md) skill。

バグ修正時: エラーメッセージが修正箇所を明確に示している単純な修正はそのまま直接修正する。依存関係や他ファイルとの整合確認が必要な修正は、着手前に対象が依存する workflow・skill・設定ファイルを洗い出し、その旨を明示する。複数ファイルにまたがる変更や設計判断を伴う複雑な修正は、実装に入る前に Plan Mode で依存関係の洗い出しと計画・レビューを行ってから着手する。洗い出した依存関係は、関連する `workflows/<name>/README.md` に一言残し、後から参照できるようにする。

作業中に本題と別件の問題・改善点（バグ・逸脱・想定外の挙動を含む）に気づいたら、[docs/design-philosophy.html](docs/design-philosophy.html)「ハーネス自体の組み立て方」の原則どおりその場で修正せず、何を見つけたかを応答で一言報告し、その場で `.tmp/discovery-log.md` に 1 行足す（後回しにすると長い作業の中で埋もれる）。

- **書式**: 1 行 1 つの JSON。パスは `/` 区切りで書く（`\` は JSON のエスケープになり、行を読めなくする）。
  `{"ts": "<ISO8601日時>", "summary": "<気づいた内容を1文で>", "location": "<ファイル:行 または文脈>", "status": "queued"}`
- **見返し（drain）**: イテレーション完了時・`/compact` の前・session の区切りを提案する時・引継ぎ資料を作る前に、`queued` の行を `done` / `issued`（CR を起票し `"cr"` を併記）/ `knowhow`（KH を登録し `"kh"` を併記）のどれかにする（手順は issue-lifecycle-tracking の「作業中に別件に気づいた時」節）。drain の時と、起票で active な CR が増えた時は、`issue_tracker.py triage` で CR の棚卸しもする。 <!-- KH-0008 -->
- **引継ぎ資料作成時の gate**: `queued` を残したまま完了と報告せず、引継ぎ資料も作らない（hook〈`.claude/hooks/pre-handoff-discovery-gate.sh`〉が止めるのは Write・Edit による `.tmp/handoffs/` への書き込みだけで、Bash で書く経路と完了報告は見ない）。

コード・スクリプトを書く・直す作業は **設計 → テスト設計 → テスト実装(Red) → 実装(Green→Refactor)** の順で行う（テスト設計 = 検証ケース・テスト名・期待値の導出・自動化しない範囲を決める工程。成果物は設計書の「テスト戦略」の節）。どの工程で別エージェントの審査を受けるかは [.claude/agent-separation.md](.claude/agent-separation.md) の「審査の重さ」に従い <!-- KH-0036 -->、PASS するまで先へ進まない（設計とテスト設計は 1 回のゲートでまとめて審査する。テストを書く前に実装コードを書かない・Red を確認していないテストは後付け扱い・自己レビューで通過扱いにしない）。手順とテスト設計の中身は [single-session-tdd](.claude/skills/single-session-tdd/SKILL.md) skill、工程別の観点は [review-gate](.claude/skills/review-gate/SKILL.md) skill の `criteria/*.json`、3ターミナル分離で回す場合は [three-agent-tdd-workflow](.claude/skills/three-agent-tdd-workflow/SKILL.md) skill。基本のサイクル（要件台帳・テストを先に書く・テストを消さない）と TDD の観点は [test-first-development](.claude/skills/test-first-development/SKILL.md) skill。

作業中に届いた要望 <!-- KH-0009 -->: 開発対象（アプリ・ライブラリ・スクリプト）の機能・改善の要望を作業中に受けたら、作業を続ける前に test-first-development の要件台帳へ原文のまま add する（台帳の既定は docs/requirements.json）。harness・skill・運用の決まりへの要望はこの台帳に入れず、上の「利用者の新しい要望の扱い」のとおり CR と KH に残す。

`/compact` 実行時は必ず以下を残す: 編集・作成した全ファイルの完全パス、対象の workflow/skill 名、実行したテスト・検証コマンドと結果。

---

## レビュースキル一覧

Claude Code 環境で使えるレビュー系コマンド／Skills の全一覧（用途・評価軸）は [docs/skills-index.html](docs/skills-index.html)（正本 docs/pages/skills-index.json）に、エージェント分離の起動手順は [.claude/agent-separation.md](.claude/agent-separation.md)（AGENTS.md の参照資料）に集約されている（本ファイルでは重複記載しない）。個別の一覧は `.claude/skills/` を `ls` するか `/skills` コマンドで確認。

既知の公式ベストプラクティス逸脱・改善バックログ（公式原則ごとの採用状況と CR-xx）は構造化データ [.claude/skills/_shared/compliance-status.json](.claude/skills/_shared/compliance-status.json)、再監査手順は [.claude/skills/_shared/compliance-roadmap.md](.claude/skills/_shared/compliance-roadmap.md) を参照。

課題の取り組む順番は長期計画 [docs/pages/roadmap.json](docs/pages/roadmap.json)（表示は docs/roadmap.html） の順位表が正本で、課題の順番を持つ文書を他に作らない（各課題の順位の写しは除く）。終えていない課題（CR と issue/ の票）には計画のパスと順位を写し、関連する課題の一覧も必ず書く。課題を足す・終える・順位を入れ替える時は表と写しを同じ変更で直し、終えた課題は表の行を消して残りの順位を詰め、その課題の写しを完了の形にする（台帳は plan_rank を null〈plan は残してよい〉、票は「（完了。順位なし）」）。順位表の状態の列（未着手・進行中・保留）と正本の docs の列と、進行中・保留の課題のタブは、課題を始めた・止めた・再開した時に、その課題を進める session が同じ変更で直す（終えたら行とタブを消す）。正本の docs にリンクのある課題は、同じ変更で、最初のリンクの節にある進み具合の欄の状態と日付も直す（終えた課題の欄は「終えた」にして残す）。順位表の「内容」と「正本の docs」のセルを直した時は、同じ変更でタブの 3 行目（内容）と先頭の行（正本の docs）も直す（状態の列は着手の印ではない。書き方の要約は長期計画の節「この計画の更新」）。 <!-- KH-0016 -->

ベストプラクティスは Anthropic に限らずソフトウェア工学、仕事の進め方、文書の作り方から登録簿 [.claude/skills/_shared/best-practices/](.claude/skills/_shared/best-practices/index.json) に出典つきで集める（形と規則は同 index.json の policy、検査は `python .claude/skills/_shared/scripts/best_practices_catalog.py check`）。設計・試験作り・審査・調査・観点作りの前に index.json の `domain` を見て、当たるカタログを読む（場面の表 `ext.situations` があるカタログは、当たる場面の項目だけでよい。観点に無い項目は点数に入れず助言にする）。一般の項目は公式準拠の採点には使わない。 <!-- KH-0015 -->

調査系レビュー結果の構造化永続化（観点別合否・出典・要約をJSONで保存し後から見返す仕組み）は、対象 skill 自身（`research-deliverable-review` 等）と [.claude/skills/_shared/review-record.schema.json](.claude/skills/_shared/review-record.schema.json) を参照。

---

## 新しいワークフロー・スキルを追加するルール

**追加前チェック（共通）**: 既存の `workflows/` 一覧・`.claude/skills/` 一覧を検索し、目的が重複する既存プロンプト/スキルがないか確認する（重複なら新設せず既存を拡張する）。skill・subagent・tool の数と description の書き方は [tool-and-description-rules.json](.claude/skills/_shared/tool-and-description-rules.json)に従い、数値を他のファイルに書く時は rule ID を併記する。skill を作成・変更したら、上の「YOU MUST: skill の作成・変更は review-skill を通す」に従う。

**採点基準と採点対象の矛盾**: レビュー・採点系の skill を新設・改修する時は、採点対象のディレクトリや生成物の条件（規約、生成 script の固定文、文書の構造）と採点基準が矛盾しないか確かめる。矛盾することがあり、その場合は矛盾しない設計に見直す。採点を運用している途中でも、FAIL のたびに（loop_policy の R2）矛盾の兆候を確かめ、観点の組が対象に合わない時は N/A の按分で採点を続けず（変更に無い成果物だけを見る観点の N/A は可）、対象の種類ごとの観点の組（profile）か受け持ち先を書いた除外で扱う。矛盾の型と例外の作り方は [review-conflict-policy.json](.claude/skills/_shared/review-conflict-policy.json)（文章の採点の具体例は [stop-ai-slop-jp](.claude/skills/stop-ai-slop-jp/SKILL.md) の `criteria/scoring.json` の `conflict_policy`）。 <!-- KH-0012 -->

**不合格を回数で打ち切らない**: レビュー・点検の不合格は回数で止めず、直して PASS まで回す（FAIL のまま進まない）。何度直しても合格しない時は、対象の欠陥より先に審査の仕組みの不備を疑う。矛盾・再発・減らない・直しが生む不合格・範囲の広がりの兆候が出たら、別エージェントで仕組みを見直し、例外にすべき項目を探す。利用者に聞くのは人の判断の 7 種に当たる時だけ。見直しの後も続く時も回数で止めず、続け方は R5 に従う。正本は [review-conflict-policy.json](.claude/skills/_shared/review-conflict-policy.json) の `loop_policy`（各 skill への展開は CR-81）。 <!-- KH-0014 -->

### 業務ワークフローとして追加（プロンプトの本体）

手順は [workflows/README.md](workflows/README.md) の「新しいワークフローを追加する手順」（作成とレビューのプロンプトをペアで置き、一覧表に追記する）。

### Claude Code プロジェクトスキルとして追加（推奨 — git 共有される）

1. `.claude/skills/[skill-name]/SKILL.md` を作成する（YAML frontmatter 必須。`.claude/commands/*.md` の旧形式は使わない — commands は skills に統合済み）
2. スキルを自己完結にする（他ワークフローのパスをハードコードしない）
3. `docs/pages/skills-index.json` の表に足して render する（手順は docs/guide.html「文書を足す時」）
4. 詳細な評価基準は該当ワークフローの `review-[対象].md` に分離して記述する
5. エージェント分離が必要な場合は `.claude/agent-separation.md` のエージェント一覧にも追記する
6. 他プロジェクトでもそのまま使う時は、`~/.claude/skills/` に link を置く（同じ名前の写しは置かない。TD-13）。中身を変えて使う時だけ、skill-authoring-guide の手順で別名で写す

---

## 他プロジェクトのセットアップ依頼への対応 — 完全列挙 + 由来別選択ルール

**発火条件**: 「このリポジトリを使って `<対象>` をセットアップして」のような精密な言い回しに限定しない。ただし**必須条件は「このリポジトリ以外の別ディレクトリ/別リポジトリが対象と明確に読み取れること」**（対象パスの明示、「別プロジェクト」「他のリポジトリ」等の明示、のいずれか）。この条件を満たす依頼は表現を問わず本節を適用する: 「親ディレクトリ（`..`）をセットアップして」（推奨配置: このリポジトリが対象の `.setup-automate/` に clone されている場合。対象 = `..` の絶対パス）「ここの仕組みを別プロジェクトにも入れて」「このリポジトリの CLAUDE.md/skills/rules を〈他リポジトリ〉に移植して」「clone した内容を〈対象パス〉で使えるようにして」等。**対象が明示されない「セットアップして」「使えるようにして」は本節を発火させない**（このリポジトリ自身の中で作業したいだけの依頼と区別できないため。この場合は通常の応答＝リポジトリ内での作業支援として扱う）。対象は明示されたが依頼が曖昧な場合のみ「対象ディレクトリはどこか」を確認する（適用するかどうか自体は聞き返さない）。

このリポジトリには **Anthropic 公式ベストプラクティス由来の要素**と**著者の運用嗜好**（issue フォルダ管理・handoff 規約・並走 4 軸 recheck・SessionStart hook 等）が同居している。別プロジェクトへ移す時に両者を混ぜたまま持ち込まないため、要素ごとの由来は `.claude/skills/agent-harness-bootstrap/provenance.json` を唯一の SoT として管理し（各 SKILL.md の frontmatter `metadata.provenance` は台帳の写し）、次の 3 点を守って「何を取り込み、何を取り込まないか」を**ユーザーが決める**:

- **列挙は完全に**: `provenance.json` の全要素（本 CLAUDE.md の各セクションも `claude-md-*` 要素）を載せた選択記録（対象の `.claude/harness-selection.json`、非選択も `selected: false` で記録）を移植チェックリストの実体とする。黙って省略しない。
- **採用はユーザーが決める**: `official` は必ず採用（外せない）/ `official-derived` は推奨（外せる）/ `author-preference` `third-party` `domain-prompt` はデフォルト非採用（選んだものだけ）/ `repo-specific` は移植不可。非対話なら `default_selection` のみ採用し、その旨を報告冒頭に明記する（好みを推測で補わない）。非選択の著者嗜好要素を「念のため」持ち込まない。
- **検証は省略不可**: 移植完了後に `harness-setup-review` skill（`provenance-check.sh --target` の契約検査と別エージェントの突合レビュー。対象に既存 skills があれば `skills-audit` も）を実行し、両方 PASS するまで完了報告しない。移植元 clone の Stop hook が検証前の終了を block する。

手順の本体（提示の仕方・`AskUserQuestion` の分割・`depends_on` / `soft_depends_on` の扱い・記録の書式・生成との接続）は `.claude/skills/agent-harness-bootstrap/selection-flow.md`、検証の本体は `.claude/skills/harness-setup-review/SKILL.md`。個々の要素の採否の経緯（例: `numeric-target-single-sot` を 2026-09-04 に author-preference へ再分類）は台帳の `history` / `note` にある。

背景: セットアップ時に一部の観点だけ移植され、後から「あの観点は取り込めているか」という確認・追加依頼が繰り返される失敗パターンへの対策として**列挙の完全性**は維持する。一方で、公式由来と著者嗜好が区別されないまま全部持ち込まれ、移植先に不要な運用が混入する失敗パターンへの対策として、**採用の決定**はユーザーに委ねる。完全性は依頼者の記憶でなくチェックリスト・選択記録・突合レビューで担保する。

### 他のリポジトリに触れる前の自己確認 <!-- KH-0023 -->

他のリポジトリを監査・テストすること、または他のリポジトリへ展開することが目的の課題では、計画を書き、その中で、他のリポジトリに触れる段（ファイルを変える・commit・push する、または監査・テストの判定を出す。読むだけは含めない）より前に、このリポジトリ自身を確かめる段（監査・試験・見つけた問題の直し・CLAUDE.md と AGENTS.md と関連の決まりの矛盾の確認）を置き、別エージェントの審査で PASS してから触れる。確かめの具体的な道具と合格の条件は、その課題の計画に書いて計画の審査で決める。目的かどうかは、課題の finding か利用者の依頼の原文（issue の票では本文と完了条件）が他のリポジトリを対象に挙げているかで決める。課題の終わりのふつうの反映（KH-0021）は、それだけでは目的の判定に数えない（目的の課題の中の展開の段は、ふつうの反映と同じ手順で行う時もこの順序に従う）。課題の無い依頼（この節の上のセットアップの依頼など。移植の結果は harness-setup-review が検証する）はこの決まりの対象の外とする。登録より前にすでに他のリポジトリに触れる段に入っている課題は、まだ始めていない段から当てる。理由: 他のリポジトリを監査・展開する前に、このリポジトリの不備を先に直しておくため（利用者の依頼、CR-78）。

## 根拠明記の推奨

research/proposal/report 系の成果物が外部情報・過去データに基づく事実主張をする場合、根拠となる資料の完全パス (ローカルファイル) または URL (外部情報源) を近接記載することを推奨する。適用対象は成果物テンプレート出力および `review-*` skill のレビュー結果 (既存の `citation_required` は変更しない)。事実主張でない意見・提案・戦略考察には適用しない。

根拠の記載は CI（`.github/`）でも確かめないため、本項目は **advisory な推奨** であり必須ゲートではない (将来 review-* skill への組み込みが進めば昇格を検討)。

## 資料（スライド）を作るとき

PowerPoint の資料は [docs/slide-creation-kit.html](docs/slide-creation-kit.html) の 5 段階（`slide-composition-planner` で構成決定 → 作成 skill で作成 → 別エージェントの `slide-clarity-review` → 日本語なら `slide-japanese-review` → 必要なら組織固有の検査）で作る。点数の決め方・修正のルール（不合格の後の進め方）・他プロジェクトへ貼るルール断片も同文書にある。

## アーキテクチャの文書・図を作るとき

手順は [architecture-diagram-docs](.claude/skills/architecture-diagram-docs/SKILL.md) skill（流れは [docs/architecture-doc-kit.html](docs/architecture-doc-kit.html)）。文書・資料の整備で使う観点とベストプラクティスは、出典（URL・取得日・逐語の引用）つきの JSON に保存して skill から参照し、他社の skill から取り込む時は良い所だけを抜いて採否と理由・ライセンスを残す（例: 同 skill の `criteria/doc-practices.json`）。 <!-- KH-0011 -->

## 技術文書を作るとき

記事・報告書・検証や比較の結果・説明の文書は [readable-tech-docs](.claude/skills/readable-tech-docs/SKILL.md) skill で作る: 書く前に読み手の問い・核心の 1 文・「だから何か」を決め、要約を先頭に置き、内容に合う表・グラフ・図を選び、文脈を持たない別の読み手（制限付きの `claude -p`）が自分の言葉で言い直せるかで確かめる。読みにくいと言われたら、規則を足す前に読み手テストを回して外れた所を直す。 <!-- KH-0026 -->

## 記事の HTML を JSON から作るとき

記事の HTML は `article.json` を正本にし、[article-html-from-json](.claude/skills/article-html-from-json/SKILL.md) skill の変換器で作る。HTML は直接直さず、修正の依頼は `fix-ledger.json` に原文で記録して JSON に反映し、全件反映後に作り直す。流れ・他プロジェクトへ貼るルール断片は [docs/article-html-kit.html](docs/article-html-kit.html)。

## docs を入口とタブの形で作るとき

docs を入口の index.html とタブのページとして作る時は、[docs-portal-html](.claude/skills/docs-portal-html/SKILL.md) skill で site.json・page.json を正本にして生成し、HTML は直接直さず、用語解説は全語を別エージェントが事実確認し、その判定を作成者が記録する。流れ・他プロジェクトへ貼るルール断片は [docs/docs-portal-kit.html](docs/docs-portal-kit.html)。このリポジトリの文書（docs/ と入口に並べる README・AGENTS・workflows/README・issue/README）は入口 docs/index.html（正本 docs/site.json）で一元管理し、作る・登録する・棚卸しをする・足す・消す・名前を変える手順と候補の扱いは、同 skill の手順 C と docs/guide.html に従う。上の階の md はエージェント向けなので、入口では「エージェント向けの文書」の分野に置く（README.md だけは GitHub の入口として「はじめに読む」に置く）。docs/ に md を新しく作らず、説明・一覧・記録・計画の正本・キットのどれも入口のページ（docs/pages/*.json）で書く（1 行足す時も page.json に足して render する）。 <!-- KH-0022 -->

人向けの文書は HTML（docs/ の下、正本は JSON）、エージェント向けは md か JSON にし、分類の正本は `.claude/doc-audience.json` とする。退避用のディレクトリを作らず、消した物は git の履歴から読み、消す・移す時は参照を同じ変更で直す。commit の前の hook（`.claude/hooks/pre-git-doc-hygiene-gate.sh`）が分類の外の文書・退避用のディレクトリ・消した path への参照・孤立した文書・対応表 `.claude/doc-coverage.json` に無い実装（hook・skill・skill の scripts）・表で `reflected`（説明済み）の実装だけを直して説明の docs を直さない変更を止め、hook は Claude の Bash と PowerShell のツールの commit しか見ないので、課題を終えた時と引継ぎの前に `python .claude/hooks/doc_hygiene.py check --all` で違反を 0 にする（誤検知の直し方と他の限界は KH-0024）。 <!-- KH-0024 -->

## モデルの選び方

モデル・effort・advisor は [.claude/model-selection.json](.claude/model-selection.json)（公式由来の要件と判定の枠組み）と [.claude/model-selection.operator.json](.claude/model-selection.operator.json)（運用者の割り当てと判定表。両方ある時はこちらが優先）に従って選ぶ。subagent に委任する時は、判定表で決めたモデルを Agent の `model` 引数で渡す。 <!-- KH-0004 -->

## セッションの区切り方

同じ session で続けるか、区切るか（`/clear`・新しい session・後日 `--resume`）、引継ぎメモを書くかは [.claude/session-boundary.json](.claude/session-boundary.json) の判定表（上から順に当てはめる）で決める。デプロイ・commit などの後始末や同じ作業の続きは同じ session で続け、引継ぎメモは作らない（次の行の常時の指示を除く）。 <!-- KH-0003 -->
課題は 1 件ずつ解決し（1 つのエージェントが同時に着手する課題は 1 件。担当が重ならない課題は、別のエージェントが並行して進めてよい。手順は issue-lifecycle-tracking の parallel-work.md）、課題を終えた時と途中で区切る時は、次の session 向けの引継ぎ資料を作る（判定表 R1 の常時の指示。受け手に任せた課題の分は、起点が 1 件終えるごとに自分の資料を直す。進捗は課題にも書き、CR では `note`。資料の保ち方と `issue:` の書き方は `.claude/knowhow.json` の KH-0007）。 <!-- KH-0007 -->
このリポジトリでは、引継ぎメモ（判定表 R1・R2 と、issue が無い R3）は `.tmp/handoffs/` に置いて上の「引継ぎ資料作成時の gate」を当てる。受領した handoff は使い終わったら `handoff_lifecycle.py done` で消す（Stop hook〈`.claude/hooks/stop-handoff-knowhow-gate.sh`〉が、この session で受領して done していないものがあれば 1 回止める）。`/compact` を提案する時は、上の「`/compact` 実行時は必ず以下を残す」の 3 点を焦点に入れる。引継ぎ資料の書き方は agent-harness-bootstrap の operational-knowhow.md の handoff 管理の節（本文の 8 見出しと過不足の基準）に従い、commit の前に handoff-cold-read で冷読する。 <!-- KH-0029 -->

## プロジェクト構成

トップレベルは `CLAUDE.md` / `README.md` / `AGENTS.md` / `.claude/`（skills）/ `workflows/`（業務ワークフロー単位のハーネス）/ `docs/`（入口は docs/index.html）/ `issue/`（課題の票と、公式照合の観点 JSON）/ `.githooks/`（基本的に使わない。AGENTS.md）/ `.github/`（CI の設定）。ワークフローごとの内訳・各ファイルの所在は [workflows/README.md](workflows/README.md) と [README.md](README.md) を参照（このファイルでは重複記載しない）。

**push の後の CI**: main へ push すると、GitHub の上で検査と試験がまとめて回る（10 分ほど。回す物は `.claude/skills/_shared/scripts/run_checks.py` が決める）。終わるのを待たずに進めてよいが、次の区切りか session を終える前に `gh run list --workflow checks.yml` で自分の push の回を見て、落ちていたら直す。使い方は [docs/guide.html](docs/guide.html) の節「公開した後に、検査と試験を回す仕組み」。

**「テストカバレッジは?」「プロジェクト構成は?」に相当する質問への回答**: `.claude/skills/workflow-coverage-and-structure/SKILL.md` で即答する（`bash .claude/skills/workflow-coverage-and-structure/scripts/workflow-doc-coverage-check.sh --report`）。workflows/README.md の「新しいワークフローを追加する手順」の 5（一覧表への追記）の機械検査として使う。
