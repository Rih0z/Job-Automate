# エージェントの共通の決まり

## 公式準拠レビューで使う共通ルール

- スキル・エージェント・プロジェクト指示・評価手順を変更したとき、または公式準拠の確認を依頼されたときは、作業完了前に [公式準拠監査](.claude/skills/harness-compliance-audit/SKILL.md) の該当手順を実行する。スキルの採点には [review-skill](.claude/skills/review-skill/SKILL.md) の手順を適用する。手動専用のコマンドは利用者が明示的に指定したときに起動する。
- [公式照合の観点JSON](issue/criteria/anthropic-best-practices-audit.json) の `checks[].target` と変更対象・依頼内容を照合する。該当する観点はすべて独立レビュアーに渡す。行動評価を変更・検証するときは `paired-evaluation` も適用する。採点は [採点JSON](.claude/skills/review-skill/criteria/skill-quality.json) の観点を使う。
- 観点は JSON に保存し、各 `principles[]` は [公式原則カタログ](.claude/skills/_shared/anthropic-best-practices.json) の ID を参照する。観点を追加・変更したら `python .claude/skills/review-skill/scripts/check_skill_review_consistency.py` を実行する。該当観点の ID、判定、根拠位置を記録し、実行できない観点は理由とともに保留にする。
- Codex などではこのファイルをプロジェクト指示として使う。Claude Code ではルートの `CLAUDE.md` からこのファイルを取り込む。Codex で上記手順を使う場合はリンク先の手順を読み、別セッションまたは同等の読み取り専用レビューを起動する。

## YOU MUST: skill の作成・変更は review-skill を通す

- **対象**: `.claude/skills/<name>/` 配下（SKILL.md・scripts・criteria・references・サンプル）を作成・変更・削除したとき、毎回。誤字の修正でも、内容（改行を正規化した後のバイト列）が変われば記録は失効して再レビューが要る。`_shared/` を変えて skill の動作が変わるときは、影響を受ける skill も同じ手順で再レビューする（記録の hash は `_shared/` を含まないので、gate は検出しない。自分で洗い出す）。
- **手順**: [review-skill](.claude/skills/review-skill/SKILL.md) skill で、別エージェント（`readonly-reviewer`）に採点させ、PASS の記録を `.claude/review-history/skill-review/` に保存する（`skill_review_gate.py --hash` で得た content_hash を `--expected-hash` に付ける）。作成者本人は採点しない・採点を代行しない。FAIL なら直して再レビューする（回数で止めない）。
- **作業を終える前に**: 自分が変更した skill の PASS の記録が保存されるまで、完了報告・コミット・push をしない。git の hook（`.githooks/`）は基本的に使わない（`core.hooksPath` を設定しない。例外は、端末ローカルの対象の名前の混入を止める `.git/hooks/pre-push`〈CLAUDE.md の KH-0013〉と、ベストプラクティスのカタログの検査の `.git/hooks/pre-commit`〈CR-143。SessionStart の hook が入れる〉で、どちらも外さない）。 <!-- KH-0019 -->commit と push は PreToolUse の hook が検査する（判定の範囲は review-skill の SKILL.md。CR-91）。commit は git add と別のコマンドにし、commit の文は単一引用符の `-m` を重ねる。レビューは担当の session が自分の分を行い、別の session が担当する skill を代わりにレビューしない（記録も commit する）。担当が分からない skill（ListAgents で見える session に尋ねても担当と答える session が無く、変更が 1 時間以上動いていない物）は、それに気づいた session が担当になってレビューし、commit・push する。前の担当が利用者の返事を待っていた問いと人の判断が要る事項は、引き取っても自分で決めない（全 session 共通の決まりは `~/.claude/CLAUDE.md` の「共有の作業ツリー」の節）。 <!-- KH-0032 -->区切りごとに commit と push をして、戻せる保存点にする（工程の審査が commit の前の PASS を求める作業〈review-gate の実装の工程など〉では、その PASS の後を区切りにする）。push は利用者に毎回の判断を聞かずに行う。作業はすべて commit・push する（別の session の作業が区切れるのを待って commit・push を保留しない。同じファイルに混ざる別の session の変更も一緒に入れる。例外は、今の content_hash に対する PASS の記録が無い skill だけで、その skill のディレクトリごと commit から外し、担当の session〈引き取った session を含む〉が PASS を得てから commit・push する）。 <!-- KH-0017 -->hook を外す・弱める操作と負債台帳への追加はしない。全件の確認は手動の `python .claude/skills/review-skill/scripts/skill_review_gate.py --all --strict`。`git commit` は台帳の欠け（新しい CR の `related`・knowhow の未反映）でも別の hook が止める。hook が通したことをレビュー済みと読まない（PreToolUse と Stop の hook は評価できない時に通し、別名・スクリプト経由の git を見ない。台帳と local-targets の hook は Bash のツールだけを見るので、PowerShell のツールの git commit は台帳の欠けでは止まらない）。Stop の hook の止め方（どの skill で止めるか・回数）は [review-skill の SKILL.md の gate と hook の節](.claude/skills/review-skill/SKILL.md)。hook の登録を外すのは人の判断であり、エージェントが回避しない（skill レビューの hook の限界は `.claude/hooks/pre-git-skill-review-gate.sh` と `.claude/skills/review-skill/scripts/hook-skill-review-gate.sh` の先頭のコメント、台帳と handoff の hook は agent-harness-bootstrap の hooks-reference.md）。
- **完了報告**には、レビューした skill 名・点数・記録のパスを書く。レビューを省いた場合は省いたと明記する（省いたまま完了とは報告しない）。

## 参照資料

エージェントの一覧・分離する理由・レビュアーへの入力の原則（何を渡し、何を渡さないか）・review-changes の手順・エージェントを足す手順・長時間の並列 subagent の設計・制約は [.claude/agent-separation.md](.claude/agent-separation.md)。別エージェント・別セッションにレビューや調査を頼む時、新しいエージェントを足す時、review-changes を手で回す時、長時間の並列 subagent を設計する時に読む。
