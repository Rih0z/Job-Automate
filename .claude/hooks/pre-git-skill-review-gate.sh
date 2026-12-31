#!/usr/bin/env bash
# pre-git-skill-review-gate.sh — git push / git commit の前に、skill のレビュー記録を確かめる（PreToolUse。Bash と PowerShell のツール）
#
# 規則の本体: AGENTS.md「YOU MUST: skill の作成・変更は review-skill を通す」。CR-91。
# commit と push の検査は、git の hook が有効でない間（基本の状態。git の hook〈.githooks〉は KH-0019 で基本的に使わない）、この hook が全件で行う。この hook は:
#   - git の hook が有効（skill_review_gate.py --githooks-status が 0）なら何もしない。
#   - 有効でない・判定できない（1・3・時間切れ・python が無い）間は、下の「見つける書き方」の commit・push を含むコマンドをすべて全件で検査する
#     （skill_review_gate.py --all --strict）。0 なら無音。
#   - 全件が 1 の時だけ、担当分の判定をする（CR-91 (c)。本体は同じディレクトリの skill_review_narrow.py、gate は呼ばない）:
#     Bash のツールの単独の `git commit -m '…'`（git add は別のコマンド）か今の branch の単独の `git push` で、その commit・push に
#     入る skill がどれも全件の検査で PASS、しかもそれらの判定の材料が作業ツリーと確定する内容（index・HEAD）で同じなら、通知して通す。
#     単独の git -C '<別の repo の絶対パス>' commit も、この repo の skill が入らないので、通知して通す（この repo の別の作業ツリーは別の repo ではない）。
#     許可の形に当たらない（git add … && git commit・-a・pathspec・heredoc・PowerShell など）・判定できない時は今と同じく deny する。
#   - 単独の commit が、この repo の別の作業ツリーへの物（cwd か -C '<絶対パス>'）なら、全件の検査も担当分の判定も、その作業ツリーで行う。
#     そこが全部 PASS でも、入る skill の stage した中身が検査した中身と違えば止める（確かめられない時は、通知して通す）。
#   - 送る道具（parallel-push-queue の push_own_commits.py。CR-173）の呼び出しも push として見る。中の push は文字列に出ないため。
#     --from の作業ツリーで全件を検査し、担当分は --sha の commit（無ければ origin に無い commit の全部）で決める。--from が別の repo なら
#     対象外。単独の呼び出しで --from が絶対パスの形でなければ、場所が決まらないので止めて、その形を案内する。
# 判定は 2 段。まずシェルで「git・push/commit の語を含むか」を大文字小文字を区別せずに見て（python を起動しない）、含む時だけ python で
#   正確に判定する（照合は skill_review_narrow.py の find_kinds。部品が使えない時は、commit・push とみなして検査する）。
# 見つける書き方（大文字と小文字は区別しない）: git と push・commit が空白でつながる物。間に、-C・-c・--git-dir・--work-tree・--namespace と
#   値（引用符なし・'…'・"…"）、= の付いたオプション、値の無いオプションが並んでよい。git は git.exe・"git"・'git'・パスや \ の後ろでもよく、
#   前に ; & | ( ` 引用符 改行 があってよい。値の中に改行があってもよい。
#   Bash のツールの git -C commit status のように、オプションの値だけが commit・push で、命令が status か無しの単独のコマンドは対象にしない。
# 止める時は {"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":...}} を出す。
# 評価できない時（python が無い・gate が exit 0/1 以外・時間切れ・入力が壊れている）は止めず、systemMessage で通知して通す
#   （git の hook の側は、評価できない時も止める）。例外: 送る道具の --from の場所を決められない時（時間切れ・git の失敗を含む）は止める。
# 既知の限界（コマンド文字列の照合なので、次は見ない／広めに止める）:
#   - 引用符・バッククォートの中の `git push` も対象にする（gate が失敗している間は `grep "git push" README.md` も止まる）。
#   - 見ない: 上に無い言い換えの全部。例: 引用符の付いた命令の語（git 'push'）、引用符などで割った語、引用符の中に空白があり外にも続きのある値
#     （-c user.name="A B"、-C "C:/a b"/c）、空白を \ で逃がした値、git と命令の語の間の行の継続（\ や PowerShell の ` と改行）とリダイレクト、
#     --config-env のような上の 5 つのほかの値つきオプション、{git … や )git …、変数や展開・文字コードで組み立てた語、-c alias.x=… で作った別名。
#   - コマンドの文字列に出ない物も見ない: スクリプトの中身・git の設定にある別名・git の設定で起動するプログラムの中の commit・push、
#     merge・revert・cherry-pick・rebase・am・pull が作る commit。
#   - 部品 skill_review_narrow.py が使えない間は、入力に git と commit か push の文字列がある、読むだけのコマンドも検査の対象になる。
#   - 担当分の判定: hook とコマンドの実行の間・全件の検査の後に、別の session が同じ skill を編集・stage すると、判定した内容と
#     commit・push される内容がずれる（同じ skill を 2 つの session が同時に編集しない前提。設計 .tmp/plans/2026-12-02-pretooluse-own-share.md）。
#   - 別の repo と別の作業ツリーへの commit: 見分けるのは Bash の単独の commit で、-C が絶対パスか、-C が無い時だけ。相対パスの -C・cwd が別の repo の
#     commit・push は止まることがある（commit は -C '<絶対パス>' で書き直す）。別の作業ツリーへの、ほかの書き方と、場所を決める git が失敗した時は、
#     このリポジトリの全件の検査だけで決まる（全部 PASS なら、その作業ツリーに未レビューの skill があっても通る）。この repo の別の clone は別の repo として扱う（clone から始めた session の、元の repo への commit も同じ）。
#     Bash のツールの環境だけにある GIT_DIR・GIT_WORK_TREE・GIT_COMMON_DIR は見えない。
#   - gate が見るのはこのリポジトリ（SKILL_REVIEW_REPO_ROOT > CLAUDE_PROJECT_DIR > script の位置）。送る道具の時は --from の、別の作業ツリーへの
#     単独の commit の時はその作業ツリー（このリポジトリが git の作業ツリーの一番上の時だけ）。
#   - このリポジトリ自身への commit は、全件が PASS なら stage した中身を見ない。stage の後に書き換えた中身で PASS を得ていると、stage したままの
#     中身が通る。
#   - 別の作業ツリーで、原則のカタログか負債の台帳だけを stage した commit は、stage した中身と file の違いを照合しない。
#   - 送る道具: 判定は --from の HEAD の中身で行う。HEAD より前の commit だけを名指しした時に、送る中身と HEAD の中身が違う skill は、ここでは
#     見分けない。設定 .claude/push-queue.json の same_content_paths がある repo では、道具が送る前に止める。道具の名前と --from の両方が文字列に出るだけのコマンドも、起動とみなして止めることがある
#     （単独の git commit -m '…' と、Bash のツールの単独の git -C '<場所>' commit -m '…' は、文に名前があっても commit として見る）。
# 試験用の継ぎ目: SKILL_REVIEW_TIMEOUT_SEC（gate を待つ総秒数。既定 20）。
# 緊急時に外すのは人（リポジトリの管理者）が行う手順: .claude/settings.json の PreToolUse にある本 hook の登録を外す。
#   エージェントが自分の判断でこの登録を外したり、hook を回避したりしてはならない（止まったらレビューを通す）。

set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && (pwd -W 2>/dev/null || pwd))"

# 全 Bash 呼び出しの前に動くため、無関係なコマンドは python を起動せずに即座に通す（python の起動が遅い環境でも作業を遅らせない）。
# ここで落とすのは「git という語か、push / commit という語を含まない」入力だけ。含むものは下の python で正確に判定する。
INPUT="$(cat)"
LOWER="$(printf '%s' "$INPUT" | tr '[:upper:]' '[:lower:]')"  # PowerShell の Git push なども拾う（bash 3.2 でも動く）
case "$LOWER" in *git*|*push_own_commits*) ;; *) exit 0 ;; esac
case "$LOWER" in *push*|*commit*) ;; *) exit 0 ;; esac

PYTHON=""
for cand in python3 python py; do
  p="$(command -v "$cand" 2>/dev/null)" || continue
  case "$p" in
    */WindowsApps/*|*\\WindowsApps\\*) continue ;;
  esac
  if "$cand" -S -c "print(1)" >/dev/null 2>&1; then
    PYTHON="$cand"; break
  fi
done
if [[ -z "$PYTHON" ]]; then
  echo '{"systemMessage": "[skill-review-gate] python が見つからないため、git push / commit の前の skill のレビュー確認を評価不能です（止めていません）。python を使える状態にしてから、gate を手動で実行してください: skill_review_gate.py --all --strict"}'
  exit 0
fi
export PYTHONUTF8=1

IFS= read -r -d '' PYSCRIPT <<'PY'
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

script_dir = Path(sys.argv[1])
try:
    raw = sys.stdin.buffer.read().decode("utf-8", "replace")
except Exception:
    raw = ""
PFX = "[skill-review-gate] "


def emit(obj):
    print(json.dumps(obj))
    sys.exit(0)


def silent():
    sys.exit(0)


try:
    ev = json.loads(raw) if raw.strip() else {}
except ValueError:
    ev = {}
if not isinstance(ev, dict) or ev.get("tool_name") not in ("Bash", "PowerShell"):
    silent()
tool_input = ev.get("tool_input")
command = tool_input.get("command") if isinstance(tool_input, dict) else None
if not isinstance(command, str) or not command.strip():
    silent()

def deny(reason):
    emit({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason}})


def load_narrow():
    sys.dont_write_bytecode = True  # hook のディレクトリに __pycache__ を作らない
    sys.path.insert(0, str(script_dir))
    import skill_review_narrow
    return skill_review_narrow


try:
    narrow = load_narrow()
    kinds = narrow.find_kinds(command)
    if ev["tool_name"] == "Bash" and narrow.hit_only_in_value(command, narrow.find_kinds):
        kinds = []
except (Exception, SystemExit):  # 部品が無い・壊れている・古い時は、commit か push とみなして検査する（見逃さない）
    kinds = ["push" if "push" in command.lower() else "commit"]

tool = False  # 送る道具の呼び出しか（CR-173）
if "push_own_commits" in command.lower():
    try:
        tool = load_narrow().tool_called(command, bash=ev["tool_name"] == "Bash")
    except (Exception, SystemExit) as e:
        deny(PFX + "送る道具の呼び出しかを評価できない（%s）" % type(e).__name__)
if not kinds and not tool:
    silent()
kind = "push" if "push" in kinds or tool else "commit"

try:
    timeout_total = float(os.environ.get("SKILL_REVIEW_TIMEOUT_SEC") or 20)
except ValueError:
    timeout_total = 20.0
deadline = time.time() + timeout_total
root = Path(os.environ.get("SKILL_REVIEW_REPO_ROOT") or os.environ.get("CLAUDE_PROJECT_DIR") or str(script_dir.parents[1]))
GATE = root / ".claude" / "skills" / "review-skill" / "scripts" / "skill_review_gate.py"


def unevaluable(why):
    emit({"systemMessage": PFX + "git %s の前の skill のレビュー確認は評価不能です（%s）。止めずに通します。手動で確認してください: skill_review_gate.py --all --strict" % (kind, why)})


# CR-91: git の hook（.githooks。確定する内容で担当分だけを検査する）が有効なら、ここでは何もしない。
# 有効でない・判定できない間は、commit・push をすべて全件で検査する（同じコマンドの中で stage する形を見落とさないため）。
if GATE.exists():
    try:
        st = subprocess.run([sys.executable, "-S", str(GATE), "--repo-root=%s" % root, "--githooks-status"],
                            capture_output=True, timeout=max(min(5.0, deadline - time.time()), 0.1))
        if st.returncode == 0:
            silent()
    except Exception:
        pass  # 時間切れ・起動できない時は判定できないとみなし、全件の検査に進む

if not GATE.exists():
    unevaluable("gate が見つからない: .claude/skills/review-skill/scripts/skill_review_gate.py")  # 絶対パス（利用者名を含む）は出さない
shas = []
if tool:
    where, got = load_narrow().tool_place(ev, str(root), deadline)
    if where == "deny":
        deny(PFX + got)
    if where == "other":
        silent()
    root, shas = Path(got[0]), got[1]
elsewhere = False  # この repo の別の作業ツリーへの単独の commit か（CR-91）
if not tool:
    try:
        tree = load_narrow().commit_root(ev, str(root), deadline)
        elsewhere, root = tree != str(root), Path(tree)
    except (Exception, SystemExit):
        pass  # 部品が無い・古い時は、今の root を全件で検査する
left = deadline - time.time()
try:
    p = subprocess.run([sys.executable, "-S", str(GATE), "--repo-root=%s" % root, "--all", "--strict"],
                       capture_output=True, timeout=max(left, 0.1))
except subprocess.TimeoutExpired:
    unevaluable("時間切れ")
except Exception as e:
    unevaluable("起動できない: %s" % type(e).__name__)

if p.returncode == 0:
    if not elsewhere:
        silent()
    try:
        why = load_narrow().staged_mismatch(str(root), deadline)
    except (Exception, SystemExit) as e:
        unevaluable("stage した中身を確かめられない: %s" % type(e).__name__)
    if why is None:
        silent()
    deny(PFX + "git commit の前の全件の検査は PASS ですが、入る skill の stage した中身が、検査した中身と違います: %s。"
         "git add し直すなどして、作業ツリーと stage した中身を揃えてからやり直してください" % why)
if p.returncode != 1:
    unevaluable("gate が終了コード %s で終わった" % p.returncode)

cr = chr(13)
# 理由に載せるのは skill 名と状態の行だけ（WARN の行は OSError の文に絶対パスを含みうるので載せない。設計 §4・情報の扱い）
lines = [l for l in p.stdout.decode("utf-8", "replace").replace(cr, "").splitlines()
         if l.startswith(("NEEDS_REVIEW: ", "PASS="))]
detail = " / ".join(lines)[:600]
D = (PFX + "git %s の前に、未レビューまたは要再レビューの skill があります: %s。"
     "review-skill で別エージェントのレビューを通し、PASS の記録を保存してからやり直してください"
     "（AGENTS.md「YOU MUST: skill の作成・変更は review-skill を通す」）。" % (kind, detail or "（gate の出力なし）"))

# CR-91 (c): 単独の commit・push は、その commit・push に入る skill だけで判定する（skill_review_narrow.py。gate は呼ばない）。
# 当たらない・判定できない時は、今と同じく deny する（今より弱くしない）。
bad = set(m.group(1) for m in (re.match(r"NEEDS_REVIEW: (\S+)", l) for l in lines) if m)
if not bad:
    decision, extra = "deny", "担当分の判定は評価不能（gate の出力に skill 名が無い）"
else:
    try:
        skill_review_narrow = load_narrow()
        if tool:
            decision, extra = skill_review_narrow.narrow_tool(str(root), shas, bad, deadline)
        else:  # 照合が見つけた種類の並びを渡し、plain_git の種類との照合は narrow が行う（案内の文の正本も narrow の GUIDE）
            decision, extra = skill_review_narrow.narrow(ev, str(root), bad, deadline, regex_kinds=kinds)
    except (Exception, SystemExit) as e:  # 読み込めない時も deny（今と同じ結果）
        decision, extra = "deny", "担当分の判定は評価不能（%s）" % type(e).__name__
if decision == "allow":
    emit({"systemMessage": PFX + extra})
deny(D + " " + extra)
PY

"$PYTHON" -S -c "$PYSCRIPT" "$SCRIPT_DIR" <<<"$INPUT"
