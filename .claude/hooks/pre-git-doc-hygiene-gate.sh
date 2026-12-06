#!/usr/bin/env bash
# pre-git-doc-hygiene-gate.sh — git commit の前に、文書の読み手の分類と古い文書の残りを確かめる（PreToolUse, Bash）
#
# 規則の本体: .claude/doc-audience.json（人向けは docs/ の HTML・JSON、エージェント向けは md か JSON）と、
#   課題 CR-111（設計は .tmp/work/cr-111/design.md 第 7 版の 7 節）。検査は隣の doc_hygiene.py。
# 動作:
#   - Bash ツール以外、git commit を含まないコマンド、doc-audience.json の無い repo では何もしない。
#   - commit のコマンドからモードを選ぶ: -a・--all は --worktree、path の指定・-o・-i は --staged（知らせる）、
#     それ以外は --staged。--amend は差分の基準を HEAD^ にする。読めないコマンド（引用符の閉じ忘れ・heredoc）は
#     --staged にして知らせる。
#   - doc_hygiene.py check が exit 1 なら止める。commit に docs/ の変更があり docs/site.json があれば、
#     build_portal.py inventory も呼び、CANDIDATE leftover・unlisted・missing の行があれば止める。
#   - 評価できない時（python が無い・時間切れ・exit 2・3 など）は止めず、systemMessage で知らせて通す。
# 既知の限界: Claude の Bash ツールのコマンド文字列だけを見る（git の別名・変数・スクリプト経由・人の端末・Codex は見ない）。
#   同じ Bash の呼び出しの中で git rm・git mv・git add をしてから commit すると、hook の時点では変更が無く見逃す
#   （git rm と commit は別の呼び出しにし、課題を終えた時に check --all で拾う）。inventory は作業ツリーを見るので、
#   別の session が docs/ に置いた未追跡のファイルで止まることがある。path を指定した commit は stage 済みだけを見る
#   （作業ツリーの差分は見逃し、関係ない stage 済みの変更で止めることがある）。
#   `git -C <別の repo> commit` でも、この repo（ROOT）を検査する。コマンドの照合は引用符の直後の git も拾うので、
#   `rg "git commit" .` のような読むだけのコマンドでも検査が走り、stage 済みの違反があれば止める（pre-git-ledger-gate.sh と同じ形）。
# 試験用の継ぎ目（本番では設定しない）: DOC_HYGIENE_TODAY（inventory の日付）、DOC_HYGIENE_TIMEOUT_SEC（検査 1 つを
#   待つ秒数。既定 20。検査 2 つと git の 2 回〈各 5 秒まで〉で計 50 秒、settings.json の timeout 60 に収める。
#   時間切れの時に kill するのは直接の子だけで、孫のプロセスがパイプを持ったまま残ると上限より長く待つことがある）、
#   DOC_HYGIENE_INVENTORY（inventory の script の代わり）、DOC_HYGIENE_TEST_GIT_FAIL（git の副コマンド名。その git を失敗と扱う）。
#   rev-parse が失敗した時は空の木と比べるので、docs/ の棚卸しは余計に走る（止めすぎの側。知らせはしない）。検査の側の DOC_HYGIENE_TEST_RAISE は doc_hygiene.py の先頭のコメント。
# リポジトリのルート: CLAUDE_PROJECT_DIR > この script の位置（.claude/hooks/ の 2 つ上）。
# 緊急時に外すのは人（リポジトリの管理者）が行う: .claude/settings.json の PreToolUse にある本 hook の登録を外す。

set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECKER="$HERE/doc_hygiene.py"
INVENTORY="${DOC_HYGIENE_INVENTORY:-$HERE/../skills/docs-portal-html/scripts/build_portal.py}"
ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$HERE/../.." && pwd)}"
INPUT="$(cat)"
case "$INPUT" in *git*) ;; *) exit 0 ;; esac
case "$INPUT" in *commit*) ;; *) exit 0 ;; esac
[[ -f "$ROOT/.claude/doc-audience.json" ]] || exit 0

PYTHON=""
for cand in python3 python py; do
  p="$(command -v "$cand" 2>/dev/null)" || continue
  case "$p" in
    */WindowsApps/*|*\\WindowsApps\\*) continue ;;
  esac
  if "$cand" -c "print(1)" >/dev/null 2>&1; then
    PYTHON="$cand"; break
  fi
done
if [[ -z "$PYTHON" ]]; then
  echo '{"systemMessage": "[doc-hygiene] python が見つからないため、git commit の前の文書の検査を評価できない（止めていません）。"}'
  exit 0
fi
export PYTHONUTF8=1

IFS= read -r -d '' PYSCRIPT <<'PY'
import datetime, json, os, re, shlex, subprocess, sys
root, checker, inventory = sys.argv[1:4]
PFX = "[doc-hygiene] "
raw = sys.stdin.read()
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
GIT = re.compile(r"(?:^|[\s;&|(`\"'])git"
                 r"(?:\s+(?:-[Cc]\s+" + VAL + r"|-c\s+\S+|--(?:git-dir|work-tree|namespace)\s+" + VAL + r"|--?[\w-]+(?:=\S+)?))*"
                 r"\s+commit(?![\w-])")
m = GIT.search(cmd)
if not m:
    sys.exit(0)

VALUE_LONG = {"--message", "--file", "--author", "--date", "--trailer", "--reuse-message", "--reedit-message",
              "--fixup", "--squash", "--template", "--cleanup", "--pathspec-from-file"}
VALUE_SHORT = set("mFcCt")
END = {";", "&&", "||", "|", "&", ")", ";;", "|&"}
REDIRECT = {">", ">>", "<", ">&", "<&", "&>", "&>>", ">|"}
MSG_UNPARSED = "commit のコマンドを読めなかったので stage 済みの変更だけを見た"
MSG_PATHSPEC = "path を指定した commit なので、stage 済みの変更だけを見た"


def first_line(rest):
    """引用符の外の最初の改行までを返す。引用符が閉じない時は None。"""
    q, i = None, 0
    while i < len(rest):
        ch = rest[i]
        if q:
            if ch == "\\" and q == '"':
                i += 2  # 二重引用符の中のエスケープは次の 1 文字ごと飛ばす（\" で引用符を閉じない）
                continue
            if ch == q:
                q = None
        elif ch in "'\"":
            q = ch
        elif ch == "\n":
            return rest[:i]
        i += 1
    return None if q else rest


def choose(rest):
    """(mode, amend, notice) を返す。"""
    if "<<" in rest:
        return "staged", False, MSG_UNPARSED
    line = first_line(rest)
    if line is None:
        return "staged", False, MSG_UNPARSED
    try:
        lx = shlex.shlex(line, posix=True, punctuation_chars=True)
        lx.whitespace_split = True
        toks = list(lx)
    except ValueError:
        return "staged", False, MSG_UNPARSED
    args = []
    for t in toks:
        if t in END:
            break
        args.append(t)
    # リダイレクト: 引用符の外の記号のトークン（shlex が記号だけで返した物）と、直前の数字だけのトークン、
    # 直後の 1 トークンを捨てる。引用符の中の > < はメッセージの一部なので見ない
    kept, i = [], 0
    while i < len(args):
        t = args[i]
        if t in REDIRECT:
            if kept and kept[-1].isdigit():
                kept.pop()
            i += 2
            continue
        kept.append(t); i += 1
    all_, amend, paths, i = False, False, False, 0
    while i < len(kept):
        t = kept[i]
        if t == "--":
            paths = paths or i + 1 < len(kept)
            break
        if t.startswith("--"):
            name = t.split("=", 1)[0]
            if name == "--all":
                all_ = True
            elif name in ("--only", "--include"):
                paths = True
            elif name == "--amend":
                amend = True
            elif name in VALUE_LONG and "=" not in t:
                i += 1
        elif re.fullmatch(r"-[A-Za-z]+", t):
            body = t[1:]
            for j, ch in enumerate(body):
                if ch == "a":
                    all_ = True
                elif ch in "oi":
                    paths = True
                elif ch in VALUE_SHORT:
                    if j == len(body) - 1:
                        i += 1
                    break
        elif not t.startswith("-"):
            paths = True
        i += 1
    if paths:
        return "staged", amend, MSG_PATHSPEC
    return ("worktree" if all_ else "staged"), amend, None


mode, amend, notice = choose(cmd[m.end():])
try:
    TIMEOUT = float(os.environ.get("DOC_HYGIENE_TIMEOUT_SEC") or 20)
except ValueError:
    TIMEOUT = 20.0
denies, notes = [], []


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=TIMEOUT)


GIT_ENV = dict(os.environ, GIT_OPTIONAL_LOCKS="0")


def git_ok(*a):
    # 読むだけ: index の stat を更新しない（diff.autoRefreshIndex=false）・index.lock を取らない（GIT_OPTIONAL_LOCKS=0）
    if a and os.environ.get("DOC_HYGIENE_TEST_GIT_FAIL") == a[0]:
        return 1, ""  # 試験用: 時間切れ・失敗を模す
    try:
        p = subprocess.run(["git", "-C", root, "-c", "diff.autoRefreshIndex=false", *a], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=GIT_ENV, timeout=min(TIMEOUT, 5.0))
    except Exception:
        return 1, ""
    return p.returncode, p.stdout


base = "HEAD^" if amend else "HEAD"
args = [sys.executable, checker, "check", "--" + mode, "--root", root]
if amend:
    args += ["--base", base]  # HEAD^ が無い（root の commit の amend）時は、検査の側が空の木にする
if git_ok("rev-parse", "--verify", "-q", base + "^{commit}")[0] != 0:
    base = None
try:
    p = run(args, root)
    found = [l for l in p.stdout.splitlines() if l.startswith("VIOLATION ")]
    if p.returncode == 1 and found:
        denies += found
    elif p.returncode == 1:
        notes.append("doc_hygiene.py が違反の行を出さずに終了コード 1 で終わったので評価できない")
    elif p.returncode != 0:
        notes.append(f"doc_hygiene.py が終了コード {p.returncode} で終わったので評価できない")
except Exception as ex:
    notes.append(f"doc_hygiene.py を評価できない（{type(ex).__name__}）")

site = os.path.join(root, "docs", "site.json")
if os.path.isfile(site):
    dargs = ["diff", "--name-only", "-z"] + (["--cached"] if mode == "staged" else []) + \
        [base or "4b825dc642cb6eb9a060e54bf8d69288fbee4904"]
    rc, out = git_ok(*dargs)
    if rc != 0:
        notes.append("docs の棚卸しの前の git diff を評価できない（時間切れか失敗）ので、棚卸しをしていない")
    elif any(x.startswith("docs/") for x in out.split("\0")):
        today = os.environ.get("DOC_HYGIENE_TODAY") or datetime.date.today().isoformat()
        try:
            q = run([sys.executable, inventory, "inventory", "docs/site.json", "--today", today], root)
            lines = q.stdout.splitlines()
            kind = [l for l in lines if re.match(r"^CANDIDATE (leftover|unlisted|missing) ", l)]
            if kind and q.returncode in (0, 1):
                denies += [f"docs の棚卸し: {l}" for l in kind]
            elif q.returncode == 1 and not any(l.startswith("CANDIDATE ") for l in lines):
                notes.append("docs の棚卸し（build_portal.py inventory）が終了コード 1 で候補の行が無いので評価できない")
            elif q.returncode not in (0, 1):
                notes.append(f"docs の棚卸し（build_portal.py inventory）が終了コード {q.returncode} で終わったので評価できない")
        except Exception as ex:
            notes.append(f"docs の棚卸しを評価できない（{type(ex).__name__}）")

if denies:
    shown = denies[:10]
    if len(denies) > 10:
        shown.append(f"ほか {len(denies) - 10} 件")
    reason = (PFX + "git commit の前に直すものがあります。\n" + "\n".join(shown)
              + "\n直し方: 参照を直すか消す。規則が合わない時は .claude/doc-audience.json を理由つきで直す（hook の登録を外すのは人）。")
    if notice:
        reason += "\n" + notice
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}, ensure_ascii=False))
else:
    msgs = notes + ([notice] if notice else [])
    if msgs:
        print(json.dumps({"systemMessage": PFX + " / ".join(msgs) + "（止めていません）"}, ensure_ascii=False))
sys.exit(0)
PY
"$PYTHON" -S -c "$PYSCRIPT" "$ROOT" "$CHECKER" "$INVENTORY" <<<"$INPUT"
rc=$?
if [[ $rc -ne 0 ]]; then
  echo "{\"systemMessage\": \"[doc-hygiene] 検査の python が終了コード $rc で終わったため、git commit の前の文書の検査を評価できない（止めていません）。\"}"
fi
exit 0
