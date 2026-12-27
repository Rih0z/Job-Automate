#!/usr/bin/env bash
# pre-git-ledger-gate.sh — git commit の前に、起票の「関連:」欄と合格の条件、knowhow 台帳の反映、長期計画の形を確かめる（PreToolUse, Bash）
#
# 規則の本体: CLAUDE.md「応答ルール」（要望の反映・discovery-log の drain）と、issue-lifecycle-tracking の起票の手順。
# skill のレビュー記録の gate（pre-git-skill-review-gate.sh）とは別の hook にして、止めた理由を分ける。
#
# 動作:
#   - Bash ツール以外、または git commit を含まないコマンドは何もしない（シェルだけで先に落とし、python を起動しない）。
#   - .claude/issue-tracker.json があれば issue_tracker.py check-new（index で新しく足された issue に相対パスの「関連:」欄と合格の条件があるか）、
#     .claude/knowhow.json があれば knowhow_check.py（queued が残っていない・反映先にアンカーがある）を実行する。
#     どちらも無い repo では何もしない。
#   - 長期計画の形と一致（CR-187。移植元の repo だけ）: .claude/request-intake.json があり、commit する木がこの repo の主の作業ツリーで、
#     長期計画に関わるファイルが stage してある時に、file_issue.py check --staged を実行する（規則は file_issue.py --help）。
#     最後まで動いて誤りを見つけた時（SUMMARY の行があり exit 1）だけ止める。python は構文の誤りでも 1 で終わるので、SUMMARY も見る。
#   - 最初の 2 つのどちらかが exit 1（欠け）か exit 2（台帳・設定が不正。check-new は git の失敗と想定外の例外も 2）なら止める:
#     {"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":...}}
#   - 評価できない時（python が無い・検査の python が途中で落ちた・時間切れ・その他の終了コード）は止めず、
#     systemMessage で知らせて通す。入力の JSON は stdin で python に渡す（argv だと長いコマンドで溢れ、黙って通るため）。
# 見つける書き方（照合は隣の skill_review_narrow.py の find_commits。大文字と小文字を区別する）: git と commit が空白でつながる物。間に、
#   -C・-c・--git-dir・--work-tree・--namespace と値（引用符なし・'…'・"…"）、= の付いたオプション、値の無いオプションが並んでよい。
#   git の前に ; & | ( ` 引用符 改行 があってよく、値の中に改行があってもよい。部品が使えない時は、commit とみなして検査する。
#   git -C commit status のように、オプションの値だけが commit で、命令が status か無しの単独のコマンドは対象にしない。
# 既知の限界: コマンド文字列の照合なので、上に無い言い換えは全部見ない。例: git.exe・"git"・パスや \ の付いた git・大文字、引用符の付いた
#   命令の語（git 'commit'）、引用符などで割った語、引用符の中に空白があり外にも続きのある値（-c user.name="A B"、-C "C:/a b"/c）、
#   空白を \ で逃がした値、git と commit の間の行の継続とリダイレクト、--config-env のような上の 5 つのほかの値つきオプション、
#   {git … や )git …、変数や展開・文字コードで組み立てた語、-c alias.x=… で作った別名。
#   コマンドの文字列に出ない物（スクリプトの中身・git の設定にある別名・git の設定で起動するプログラムの中の commit）と、
#   merge・revert・cherry-pick・rebase・am・pull が作る commit も見ない。
#   最初の 2 つが見るのは常にこの repo の台帳なので、`git -C <別の repo> commit` でも、この repo の検査が失敗していれば止まる。
#   長期計画の検査は主の作業ツリーの index だけを見る（別の worktree では file_issue.py check を手で打つ）。--git-dir・--work-tree・
#   変数で組み立てた -C は見ない。commit の文の中に git commit とあると、cwd の木への commit とも読む（止める側に倒す）。
#   cd <別の木> とつないだ commit は cwd の木への物とみなし、stage と commit を 1 つにつなぐと、その stage の分は見ない。
#   名前が .md で終わるディレクトリの中の file（issue/d.md/x.txt）だけを stage した commit では、長期計画の検査を呼ばない。
#   前の commit で既に壊れている時は、長期計画に関わるファイルを次に stage した session が止まる（直すのはその session）。
#   .claude/request-intake.json を消すと、この検査は動かない。
#   オプションの値が commit の命令は、status と命令なしのほか（git -C commit log など）は、commit でなくても止めうる。
#   部品が使えない間は、入力に git と commit の文字列がある、読むだけのコマンドも検査し、commit する木は読まずにこの repo とみなす。
#   check-new は index（staged）を見るので、commit -a で未ステージの新規 file が入ることはない（新規 file は add が要る）。
# python は全部 -S（site を読まない）で起動する。負荷の高い時に site を読むだけで 5 秒を超え、時間切れになるため（CR-154）。呼ぶ script は標準ライブラリと同じ repo の部品だけを使う。
# 試験用の継ぎ目: LEDGER_GATE_TIMEOUT_SEC（検査 1 つを待つ秒数。既定 15。検査は最大 3 つで計 45 秒、
#   その前の git は合わせて 6 秒までなので、settings.json の hook の timeout 60 秒に収まる）。
# リポジトリのルート: CLAUDE_PROJECT_DIR > この script の位置（.claude/hooks/ の 2 つ上）。script の場所は先頭の ISSUE_TRACKER・KNOWHOW_CHECK（既定はこの hook の隣の .claude/skills/ の中）。
# 緊急時に外すのは人（リポジトリの管理者）が行う: .claude/settings.json の PreToolUse にある本 hook の登録を外す。

set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# 呼ぶ script の完全パス。移植先で script を別の場所（例: .claude/scripts/）に置いた時は、この 2 行だけを書き換える
ISSUE_TRACKER="$HERE/../skills/issue-lifecycle-tracking/scripts/issue_tracker.py"
KNOWHOW_CHECK="$HERE/../skills/agent-harness-bootstrap/scripts/knowhow_check.py"
FILE_ISSUE="$HERE/../skills/_shared/scripts/file_issue.py"  # 移植元の repo だけが使う
ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$HERE/../.." && pwd)}"
INPUT="$(cat)"
case "$INPUT" in *git*) ;; *) exit 0 ;; esac
case "$INPUT" in *commit*) ;; *) exit 0 ;; esac
[[ -f "$ROOT/.claude/issue-tracker.json" || -f "$ROOT/.claude/knowhow.json" ]] || exit 0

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
  echo '{"systemMessage": "[ledger-gate] python が見つからないため、git commit の前の「関連:」欄・合格の条件と knowhow 台帳の確認を評価できない（止めていません）。"}'
  exit 0
fi
export PYTHONUTF8=1

# heredoc を $( ) の中に書くと古い bash（3.2）が本文の括弧や引用符を誤解析するので、read で受ける
IFS= read -r -d '' PYSCRIPT <<'PY'
import json, os, re, subprocess, sys, time
root, issue_tracker, knowhow_check, file_issue, here = sys.argv[1:6]
raw = sys.stdin.read()
PFX = "[ledger-gate] "
try:
    ev = json.loads(raw) if raw.strip() else {}
except ValueError:
    sys.exit(0)
if not isinstance(ev, dict) or ev.get("tool_name") != "Bash":
    sys.exit(0)
ti = ev.get("tool_input")
cmd = ti.get("command") if isinstance(ti, dict) else None
if not isinstance(cmd, str):
    sys.exit(0)
VAL = r"""(?:"[^"]*"|'[^']*'|\S+)"""
sys.dont_write_bytecode = True  # hook のディレクトリに __pycache__ を作らない
sys.path.insert(0, here)
try:
    import skill_review_narrow as narrow
    commits = [] if narrow.hit_only_in_value(cmd, narrow.find_commits) else [cmd[a:b] for a, b in narrow.find_commits(cmd)]
except (Exception, SystemExit):  # 部品が無い・壊れている・古い時は、commit とみなして検査する（見逃さない）
    commits = None
if commits == []:
    sys.exit(0)

checks = []
if os.path.isfile(os.path.join(root, ".claude", "issue-tracker.json")):
    checks.append(("issue の「関連:」欄と合格の条件（issue_tracker.py check-new）",
                   [issue_tracker, "check-new",
                    "--config", os.path.join(root, ".claude", "issue-tracker.json")]))
if os.path.isfile(os.path.join(root, ".claude", "knowhow.json")):
    checks.append(("knowhow 台帳の反映（knowhow_check.py）",
                   [knowhow_check,
                    "--config", os.path.join(root, ".claude", "knowhow.json")]))
try:
    TIMEOUT = float(os.environ.get("LEDGER_GATE_TIMEOUT_SEC") or 15)
except ValueError:
    TIMEOUT = 15.0
denies, notes = [], []

PLAN = "長期計画の形と一致（file_issue.py check）"
QUOTED = re.compile(r""""[^"]*"|'[^']*'""")
# 外の値で別の index や木を見ないように、git に渡す環境から外す
CLEAN = {k: v for k, v in os.environ.items() if k not in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE")}
UNTIL = time.monotonic() + 6


def git(where, *a):
    p = subprocess.run(["git", "-C", where, *a], capture_output=True, env=CLEAN, timeout=max(0.01, UNTIL - time.monotonic()))
    if p.returncode != 0:
        raise OSError("git が失敗した")
    return p.stdout.decode("utf-8", "replace")


def native(path):
    """Git Bash の /c/… を C:/… に直す（Windows の git はこの形を読めない）。"""
    return re.sub(r"^/([A-Za-z])(?:/|$)", r"\1:/", path) if os.name == "nt" else path


def top(where):
    return os.path.normcase(os.path.realpath(git(where, "rev-parse", "--show-toplevel").rstrip("\r\n")))


def commits_here():
    """コマンドの中の commit のどれかが、この repo の主の作業ツリーへの物か。"""
    if commits is None:  # コマンドを読めないので、別の命令の -C を拾わず、この repo への commit とみなす
        return True
    cwd = ev.get("cwd")
    cwd = native(cwd) if isinstance(cwd, str) else root
    if not os.path.isdir(cwd):
        cwd = root
    places = []
    for found in commits:
        where = cwd
        for o in re.finditer(r"\s(-[Cc]|--(?:git-dir|work-tree|namespace))\s+(" + VAL + r")(?=\s)", found):
            if o.group(1) == "-C":
                where = os.path.join(where, native(QUOTED.sub(lambda q: q.group(0)[1:-1], o.group(2))))
        if where not in places:
            places.append(where)
    here, lost = top(root), None
    for where in places:
        try:
            if top(where) == here:
                return True
        except (OSError, ValueError, subprocess.SubprocessError) as ex:
            lost = ex
    if lost:
        raise lost
    return False


def plan_staged():
    names = git(root, "diff", "--cached", "--name-only", "--no-renames", "-z").split("\0")
    return any(n in (".claude/skills/_shared/compliance-status.json", "docs/pages/roadmap.json")
               or re.fullmatch(r"(?i:issue/[^/]*\.md)|docs/pages/[^/]*\.json", n) for n in names)


if os.path.isfile(os.path.join(root, ".claude", "request-intake.json")):
    try:
        if commits_here() and plan_staged():
            checks.append((PLAN, [file_issue, "check", "--staged", "--root", root]))
    except (OSError, ValueError, subprocess.SubprocessError) as ex:
        notes.append(f"{PLAN} を評価できない: commit する木か stage した物を確かめられない（{type(ex).__name__}）")
for label, args in checks:
    if not os.path.isfile(args[0]):
        where = ".claude/skills/_shared/scripts/file_issue.py" if label == PLAN else args[0]
        notes.append(f"{label} の script が無いので評価できない: {where}")
        continue
    try:
        p = subprocess.run([sys.executable, "-S", *args], cwd=root, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=TIMEOUT,
                           env=CLEAN if label == PLAN else None)
    except Exception as ex:
        notes.append(f"{label} を評価できない（{type(ex).__name__}）")
        continue
    if (p.returncode == 1 and re.search(r"(?m)^SUMMARY violations=", p.stdout)) if label == PLAN else p.returncode in (1, 2):
        # 理由は deny の表示に出るので、欠けの一覧の先頭が読める長さで切る（全文は手で検査を実行すれば見られる）
        detail = " / ".join(l for l in (p.stdout + "\n" + p.stderr).splitlines() if l.strip())[:700]
        denies.append(f"{label}: {detail}")
    elif p.returncode != 0:
        notes.append(f"{label} が終了コード {p.returncode} で終わった")
if denies:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": PFX + "git commit の前に直すものがあります。" + " ／ ".join(denies)
        + "（起票は related で関連 issue を確かめて、相対パスの「関連:」欄と合格の条件を書く。knowhow は反映してから reflected にする。長期計画は file_issue.py check の行のとおり、順位表・タブ・順位の写しを同じ変更で直す）"}},
        ensure_ascii=False))
elif notes:
    print(json.dumps({"systemMessage": PFX + " / ".join(notes) + "（止めていません）"}, ensure_ascii=False))
sys.exit(0)
PY
# -S: site（.pth）を読まない。標準ライブラリだけを使い、環境の .pth が stdout に出す行を混ぜないため
"$PYTHON" -S -c "$PYSCRIPT" "$ROOT" "$ISSUE_TRACKER" "$KNOWHOW_CHECK" "$FILE_ISSUE" "$HERE" <<<"$INPUT"
rc=$?
if [[ $rc -ne 0 ]]; then
  echo "{\"systemMessage\": \"[ledger-gate] 検査の python が終了コード $rc で終わったため、git commit の前の「関連:」欄・合格の条件・knowhow 台帳・長期計画の確認を評価できない（止めていません）。\"}"
fi
exit 0
