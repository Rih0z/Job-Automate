"""PreToolUse の skill のレビュー確認を、単独の commit・push で担当分に絞る（CR-91。設計 .tmp/plans/2026-12-02-pretooluse-own-share.md）。

pre-git-skill-review-gate.sh が、全件の検査（skill_review_gate.py --all --strict）が 1 の時だけ呼ぶ。
- plain_git(command): Bash のコマンドが「単独の git commit -m …」か「単独の git push」の許可の形かを、展開の起きない字句だけで判定する。
- narrow(event, root, bad, deadline): 許可の形で、その commit・push に入る skill がどれも全件の検査で PASS（bad に無い）で、
  それらの判定の材料が作業ツリーと確定する内容（commit は index、push は HEAD）で同じなら ("allow", 通知) を返す。
  それ以外・判定できない時は ("deny", 1 行の理由) を返す（今より弱くしない）。gate は呼ばない。
出力の文には、コマンドの本文と絶対パスを入れない。
"""
import importlib.util
import os
import re
import subprocess
import time

WORD = re.compile(r"[A-Za-z0-9._/=:@-]")
REMOTE = re.compile(r"^[A-Za-z0-9._-]+$")
BRANCH = re.compile(r"^[A-Za-z0-9._/-]+$")
DQ_FORBIDDEN = set("$`\\!")
SCRIPTS_REL = os.path.join(".claude", "skills", "review-skill", "scripts")
GUIDE = ("担当分だけで判定するには、Bash のツールで、git add を別のコマンドにして git commit -m '…'"
         "（単一引用符。引用符の外に $・;・改行を置かない）か、今の branch の git push を単独で実行する")


class Unevaluable(Exception):
    pass


# ---------------------------------------------------------------- 許可の形
def _words(command):
    """bash の字句のうち展開の起きない部分だけを読む。[(語, 引用符を使ったか)] か、許さない文字の時は理由の文字列。"""
    s = command.strip(" \t")
    words, cur, quoted, inword, i = [], [], False, False, 0
    while i < len(s):
        c = s[i]
        if c in " \t":
            if inword:
                words.append(("".join(cur), quoted))
                cur, quoted, inword = [], False, False
            i += 1
        elif c == "'":
            j = s.find("'", i + 1)
            if j < 0:
                return "単一引用符が閉じていない"
            cur.append(s[i + 1:j])
            quoted = inword = True
            i = j + 1
        elif c == '"':
            j = s.find('"', i + 1)
            if j < 0:
                return "二重引用符が閉じていない"
            body = s[i + 1:j]
            if any(ch in DQ_FORBIDDEN for ch in body):
                return "二重引用符の中に $・バッククォート・\\・! がある"
            cur.append(body)
            quoted = inword = True
            i = j + 1
        elif WORD.match(c):
            cur.append(c)
            inword = True
            i += 1
        else:
            return "引用符の外に許さない文字（区切り・展開・リダイレクト・改行・非 ASCII など）がある"
    if inword:
        words.append(("".join(cur), quoted))
    return words


def plain_git(command):
    """("commit", []) / ("push", [位置引数...]) / (None, 理由)。理由は固定の文で、コマンドの本文を含めない。"""
    if not isinstance(command, str):
        return None, "コマンドが文字列でない"
    w = _words(command)
    if isinstance(w, str):
        return None, w
    if len(w) < 2 or w[0] != ("git", False):
        return None, "1 語目が引用符なしの git でない（前置き・パス付き・全体のオプションを含む）"
    sub, rest = w[1], w[2:]
    if sub == ("commit", False):
        i = 0
        while i < len(rest):
            word, _q = rest[i]
            if word in ("-q", "--quiet"):
                i += 1
            elif word in ("-m", "--message"):
                if i + 1 >= len(rest):
                    return None, "-m の値が無い"
                i += 2
            elif word.startswith("--message="):
                i += 1
            else:
                return None, "commit に許さないオプションか位置引数（-a・--amend・pathspec など）がある"
        return "commit", []
    if sub == ("push", False):
        pos = []
        for word, _q in rest:
            if word in ("-q", "--quiet", "-u", "--set-upstream"):
                continue
            if word.startswith("-"):
                return None, "push に許さないオプションがある"
            pos.append(word)
        if len(pos) > 2:
            return None, "push の位置引数が多い"
        if pos and not REMOTE.match(pos[0]):
            return None, "push の remote の名前の形が合わない"
        if len(pos) == 2 and not BRANCH.match(pos[1]):
            return None, "push の branch の形が合わない（refspec は許さない）"
        return "push", pos
    return None, "サブコマンドが commit・push でない"


# ---------------------------------------------------------------- git
def _git(cwd, deadline, *args, ok=(0,)):
    left = min(10.0, deadline - time.time())
    if left <= 0:
        raise Unevaluable("時間切れ")
    try:
        r = subprocess.run(["git", "--no-optional-locks"] + list(args), cwd=cwd, capture_output=True, timeout=left)
    except subprocess.TimeoutExpired:
        raise Unevaluable("git %s が時間切れ" % args[0])
    except OSError as e:
        raise Unevaluable("git %s を起動できない（%s）" % (args[0], type(e).__name__))
    if r.returncode not in ok:
        raise Unevaluable("git %s" % args[0])
    return r.returncode, r.stdout


def _zsplit(out):
    return [p.decode("utf-8", "surrogateescape") for p in out.split(b"\0") if p]


def _same_dir(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _load_scope(root):
    path = os.path.join(root, SCRIPTS_REL, "skill_review_scope.py")
    if not os.path.isfile(path):
        raise Unevaluable("skill_review_scope.py が無い")
    spec = importlib.util.spec_from_file_location("skill_review_scope_for_narrow", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _owner(scope, path):
    """パス → skill 名か「全体に効く入力」。"""
    for prefix in (scope.SKILLS, scope.HISTORY):
        if path.startswith(prefix):
            name, sep, _ = path[len(prefix):].partition("/")
            if sep and not name.startswith("_"):
                return name
    return "全体に効く入力"


def _status_entries(root, deadline, paths, ignored):
    if not paths:
        return []
    args = ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames"]
    if ignored:
        args.append("--ignored=matching")
    _, out = _git(root, deadline, *(args + ["--"] + paths))
    return [(e[:2], e[3:]) for e in _zsplit(out)]


def _mismatch(root, deadline, scope, names, push):
    """材料のパスが作業ツリーと確定する内容で同じでなければ、理由の文を返す。同じなら None。"""
    skill_dirs = [scope.SKILLS + n + "/" for n in sorted(names)]
    other = [scope.HISTORY + n + "/" for n in sorted(names)] + list(scope.GLOBAL_PREFIXES) + list(scope.GLOBAL_FILES)
    entries = _status_entries(root, deadline, skill_dirs, False) + _status_entries(root, deadline, other, True)
    for xy, path in entries:
        who = _owner(scope, path)
        if xy == "!!":  # 項目の中の判定の順は設計 §3: !! → ?? → 2 文字目 → 1 文字目（push だけ）
            return "担当分の記録か全体に効く入力に、git が無視するファイルがある（gate は読むが commit されない）: %s" % who
        if xy == "??":
            return "担当分の skill に未追跡のファイルがある: %s" % who
        if xy[1] != " ":
            return "担当分の skill に stage していない変更がある: %s" % who
        if push:
            return "担当分の skill に、push に入らない stage 済みの変更がある: %s" % who
    _, out = _git(root, deadline, "ls-files", "-v", "-z", "--", *(skill_dirs + other))
    for e in _zsplit(out):
        if e[:1] != "H":
            return "担当分のファイルに assume-unchanged か skip-worktree の印がある: %s" % _owner(scope, e[2:])
    return None


def _push_ready(root, deadline, pos):
    code, out = _git(root, deadline, "symbolic-ref", "--short", "-q", "HEAD", ok=(0, 1))
    if code != 0:
        return "HEAD が branch でない（detached）"
    branch = out.decode("utf-8", "replace").strip()
    if len(pos) == 2 and pos[1] != branch:
        return "送る branch が今の branch でない"
    _, out = _git(root, deadline, "remote")
    remotes = out.decode("utf-8", "replace").split()
    if len(remotes) != 1:
        return "remote がちょうど 1 つでない"
    if pos and pos[0] != remotes[0]:
        return "送る先が登録された remote でない"
    code, _ = _git(root, deadline, "config", "--get-regexp",
                   r"^(remote\..*\.(push|mirror|pushurl)|branch\..*\.pushremote|remote\.pushdefault|url\..*\.pushinsteadof)$",
                   ok=(0, 1))
    if code == 0:
        return "送り先や送る ref を変える設定（remote の push・mirror・pushurl、pushRemote、pushDefault、pushInsteadOf）がある"
    code, out = _git(root, deadline, "config", "--get", "push.default", ok=(0, 1))
    if code == 0 and out.decode("utf-8", "replace").strip() == "matching":
        return "push.default が matching"
    code, out = _git(root, deadline, "config", "--type=bool", "--get", "push.followTags", ok=(0, 1))
    if code == 0 and out.decode("utf-8", "replace").strip() == "true":
        return "push.followTags が true"
    return None


def _names(s):
    return "、".join(sorted(s)) if s else "なし"


def bad_hits(names, bad):
    """範囲の名前のうち、全件の検査で PASS でない（bad にある）もの。大文字小文字をそろえて比べる（設計 §3）。"""
    folded = set(b.casefold() for b in bad)
    return set(n for n in names if n.casefold() in folded)


def _judge(event, root, bad, deadline, regex_kinds):
    if event.get("tool_name") != "Bash":
        return "deny", "担当分の判定は Bash のツールだけ（PowerShell は全件で判定）"
    if deadline - time.time() <= 0:
        return "deny", "担当分の判定は評価不能（時間切れ）"
    ti = event.get("tool_input")
    command = ti.get("command") if isinstance(ti, dict) else None
    kind, rest = plain_git(command)
    if kind is None:
        return "deny", "%s（当たらなかった理由: %s）" % (GUIDE, rest)
    if list(regex_kinds or []) != [kind]:
        return "deny", "%s（当たらなかった理由: git の commit・push が 1 つでない）" % GUIDE
    cwd = event.get("cwd")
    if not isinstance(cwd, str) or not os.path.isdir(cwd):
        return "deny", "%s（当たらなかった理由: 入力に作業ディレクトリが無い）" % GUIDE
    code, out = _git(cwd, deadline, "rev-parse", "--show-toplevel", ok=(0, 128))
    if code != 0 or not _same_dir(out.decode("utf-8", "replace").strip(), root):
        return "deny", "%s（当たらなかった理由: 作業ディレクトリがこのリポジトリでない）" % GUIDE
    code, _ = _git(root, deadline, "rev-parse", "--verify", "--quiet", "HEAD", ok=(0, 1))
    if code != 0:
        return "deny", "担当分の判定ができない（HEAD が無い）"
    scope = _load_scope(root)
    if kind == "commit":
        _, out = _git(root, deadline, "diff", "--cached", "--name-only", "-z", "--no-renames")
    else:
        why = _push_ready(root, deadline, rest)
        if why:
            return "deny", "%s（当たらなかった理由: %s）" % (GUIDE, why)
        _, sha = _git(root, deadline, "rev-parse", "HEAD")
        sha = sha.decode("ascii", "replace").strip()
        _, out = _git(root, deadline, "log", "--name-only", "--no-renames", "-m", "--format=", "-z", sha, "--not", "--remotes")
    names = scope.scope_from_paths(_zsplit(out))
    if names == "*":
        return "deny", "この %s は全体に効くファイル（criteria・原則カタログ・負債台帳）を含むので全件で判定" % kind
    if not names:
        return "allow", ("この %s には skill の変更が無いので通します（全件の検査では未レビュー: %s。担当の session がレビューする）"
                         % (kind, _names(bad)))
    why = _mismatch(root, deadline, scope, names, kind == "push")
    if why:
        return "deny", why
    hit = bad_hits(names, bad)
    if hit:
        return "deny", "担当分の skill が PASS でない: %s" % _names(hit)
    return "allow", ("この %s に入る skill（%s）はレビューの記録が PASS なので通します（全件の検査では未レビュー: %s。担当の session がレビューする）"
                     % (kind, _names(names), _names(bad)))


def narrow(event, root, bad, deadline, regex_kinds):
    """regex_kinds: hook の正規表現が見つけた commit・push の種類の並び（既定なしの必須の引数。設計 §2）。"""
    try:
        return _judge(event if isinstance(event, dict) else {}, root, set(bad), deadline, regex_kinds)
    except Unevaluable as e:
        return "deny", "担当分の判定は評価不能（%s）" % e
    except Exception as e:  # noqa: BLE001 — 想定外は今と同じ deny に倒す
        return "deny", "担当分の判定は評価不能（%s）" % type(e).__name__
