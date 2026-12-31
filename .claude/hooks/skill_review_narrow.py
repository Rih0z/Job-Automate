"""PreToolUse の skill のレビュー確認を、単独の commit・push で担当分に絞る（CR-91。設計 .tmp/plans/2026-12-02-pretooluse-own-share.md）。

pre-git-skill-review-gate.sh が、全件の検査（skill_review_gate.py --all --strict）が 1 の時に narrow を呼ぶ（ほかの物を呼ぶ時は、下のそれぞれの項）。
- plain_git(command): Bash のコマンドが「単独の git commit -m …」か「単独の git push」の許可の形かを、展開の起きない字句だけで判定する。
- narrow(event, root, bad, deadline): 許可の形で、その commit・push に入る skill がどれも全件の検査で PASS（bad に無い）で、
  それらの判定の材料が作業ツリーと確定する内容（commit は index、push は HEAD）で同じなら ("allow", 通知) を返す。
  それ以外・判定できない時は ("deny", 1 行の理由) を返す（今より弱くしない）。gate は呼ばない。
  単独の git -C '<別の repo の絶対パス>' commit は、この repo の skill が入らないので ("allow", 通知) を返す。
- commit_root(event, root, deadline): 全件の検査の前に、単独の commit がこの repo のどの作業ツリーへの物かを決める。
- staged_mismatch(root, deadline): 全件が PASS の作業ツリーで、commit に入る skill の中身が、検査した中身と違えばその理由を返す。
- tool_called・tool_place・narrow_tool: 送る道具（parallel-push-queue の push_own_commits.py）の呼び出しを push として見る（CR-173）。
  範囲は --from の作業ツリーで決める。--sha があればその commit が触る skill だけ、無ければ origin に無い commit の全部。
- find_commits・find_kinds・hit_only_in_value: コマンドの文字列から commit・push の命令を見つける照合（CR-191）。skill レビューの hook・
  台帳の hook・文書の検査の hook（鍵が無い時）が使う。hit_only_in_value は、文書の検査の hook（鍵がある時）と commit_identity.py も使う。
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

PLACE_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")
GLOBAL_INPUT = "全体に効く入力"
STAGED = ("diff", "--cached", "--name-only", "-z", "--no-renames")

TOOL = "push_own_commits.py"
TOOL_WORD = re.compile(r"(?<![\w-])push_own_commits\.py", re.IGNORECASE)
# 起動とみなす形: python（-m・-c 以外のオプション）の後ろか、command の先頭に、道具のパスがある
TOOL_RUN = re.compile(
    r"(?:^|[\s;&|(`\"'/\\])(?:python[\d.]*|py)(?:\.exe)?[\"']?(?:\s+(?:-X\s+\S+|-[A-Zabd-ln-z]\S*))*\s+[\"']?[^\s;&|]*(?<![\w-])push_own_commits\.py"
    r"|(?:^|[;&|(\n])\s*[\"']?[^\s;&|\"'=]*(?<![\w-])push_own_commits\.py", re.IGNORECASE)
PYTHON_WORD = re.compile(r"(?:.*[/\\])?(?:python[\d.]*|py)(?:\.exe)?", re.IGNORECASE)
TOOL_VALUES = ("--from", "--session", "--max-attempts", "--wait-minutes", "--deadline-minutes", "--accept-reason")
TOOL_LISTS = ("--sha", "--accept-sensitive", "--accept-unscanned")      # 値を 1 つ以上とる
TOOL_GUIDE = ("送る道具は、Bash のツールで単独に、--from に絶対パスを単一引用符で書いて呼ぶ: "
              "python '<道具の絶対パス>' --from '<作業ツリーの絶対パス。Windows は C:/ から>' --sha <sha>")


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


# ---------------------------------------------------------------- commit・push の命令を見つける（CR-191）
# git と命令の語の間のオプション 1 つ。1 本の式 git(オプション)*commit にすると、-c a=b を 2 通りに読めるので、オプションの個数の指数で遅くなる。
# 当たり方はその式と同じに保つ（試験 F1 が、CR-191 の前の式と比べる）
OPTIONS = [r"\s+" + form + r"(?=\s)" for form in (
    *(r"(?:-[Cc]|--(?:git-dir|work-tree|namespace))\s+" + value for value in (r'"[^"]*"', r"'[^']*'", r"\S+")), r"--?[\w-]+(?:=\S+)?")]
COMMIT_HEAD, COMMIT_SUB = re.compile(r"(?:^|[\s;&|(`\"'])git"), re.compile(r"\s+commit(?![\w-])")
KIND_HEAD = re.compile(r"(?:^|[\s;&|(`\"'\\/])git(?:\.exe)?[\"']?", re.IGNORECASE)
KIND_SUB = re.compile(r"\s+(push|commit)(?![\w-])", re.IGNORECASE)
VALUE_OPTIONS = ("-C", "--git-dir", "--work-tree", "--namespace")


def find_git(text, head, sub):
    """head（git の所の式）・オプションの並び・sub（命令の式）がつながる所の、(始まり, sub の Match) を前から順に返す。"""
    options = [re.compile(o, head.flags & re.IGNORECASE) for o in OPTIONS]
    found, seen, at = [], set(), 0  # seen: オプションの続きを調べた位置。2 度調べないので、読み方が何通りあっても遅くならない
    while True:
        start = head.search(text, at)
        if not start:
            return found
        stack, hit = [(start.end(), False)], None
        while stack and not hit:
            pos, options_done = stack.pop()
            if options_done:
                hit = sub.match(text, pos)
            elif pos not in seen:
                seen.add(pos)
                stack.append((pos, True))
                stack += [(o.end(), False) for o in (f.match(text, pos) for f in reversed(options)) if o]
        if hit:
            found.append((start.start(), hit))
        at = hit.end() if hit else start.start() + 1


def find_commits(text):
    """git … commit の (始まり, 終わり) の一覧。大文字と小文字を区別する。"""
    return [(start, hit.end()) for start, hit in find_git(text, COMMIT_HEAD, COMMIT_SUB)]


def find_kinds(text):
    """git … push・git … commit の種類（小文字）の一覧。git.exe・パスや引用符の付いた git・大文字も見る。"""
    return [hit.group(1).lower() for _start, hit in find_git(text, KIND_HEAD, KIND_SUB)]


def hit_only_in_value(command, hit):
    """照合 hit に当たる理由が、オプションの値だけか（git -C commit status）。Bash のツールのコマンドだけに使う。

    True にするのは、展開も区切りも無い 1 つの命令で、git の次が、値の決まっているオプションの並びと、status か終わりだけの物。
    status は組み込みで、別名で置き換わらない。決められない物は全部 False（今までどおり検査する・止める）。
    """
    words = _words(command)
    if isinstance(words, str) or not words or words[0][0] != "git":
        return False
    words, kept, i = [w for w, _quoted in words], ["git"], 1
    while i < len(words):
        if words[i] in VALUE_OPTIONS:
            if i + 1 == len(words):
                return False
            i += 2
        elif words[i].startswith(tuple(o + "=" for o in VALUE_OPTIONS[1:])):
            i += 1
        elif words[i] == "-p":
            kept.append(words[i])
            i += 1
        else:
            break
    if i < len(words) and words[i] != "status":
        return False
    return not hit(" ".join(kept + words[i:]))


# ---------------------------------------------------------------- 単独の形の照合
def plain_git(command):
    """("commit", []) / ("push", [位置引数...]) / (None, 理由)。理由は固定の文で、コマンドの本文を含めない。"""
    if not isinstance(command, str):
        return None, "コマンドが文字列でない"
    return _plain(_words(command))


def _plain(w):
    """plain_git の、語の並び（か、並びにできない理由の文字列）を見る部分。"""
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


def _abs_dir(path):
    """絶対パスで、その場所があれば、そのパス（Windows は Git Bash の /c/ を C:/ に直す）。ほかは None。"""
    if os.name == "nt":
        path = re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:", path)
    if re.match(r"[A-Za-z]:[/\\]" if os.name == "nt" else "/", path) and os.path.isdir(path):
        return path
    return None


def _top_and_common(at, deadline):
    """[作業ツリーの一番上, git の共通のディレクトリ]。git の作業ツリーでなければ None。"""
    code, out = _git(at, deadline, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir", ok=(0, 128))
    rows = out.decode("utf-8", "replace").splitlines()
    return rows if code == 0 and len(rows) == 2 else None


def _split_place(command):
    """単独の git -C <場所> commit … なら (場所, -C と場所を外した語の並び)。ほかは (None, 語の並びか、並びにできない理由)。"""
    words = _words(command) if isinstance(command, str) else "コマンドが文字列でない"
    if (isinstance(words, str) or len(words) < 4 or [words[i][0] for i in (0, 1, 3)] != ["git", "-C", "commit"]
            or any(name in os.environ for name in PLACE_ENV)):  # 環境変数があると、git が使う場所は書いた場所と違いうる
        return None, words
    return words[2][0], words[:1] + words[3:]


def commit_root(event, root, deadline):
    """単独の commit が入る、この repo の作業ツリーの一番上。root と同じ・決められない時は root をそのまま返す。"""
    try:
        place, words = _split_place(event["tool_input"]["command"])
        if event["tool_name"] != "Bash" or _plain(words)[0] != "commit" or any(name in os.environ for name in PLACE_ENV):
            return root
        at = event.get("cwd") if place is None else _abs_dir(place)
        there = isinstance(at, str) and os.path.isdir(at) and _top_and_common(at, deadline)
        here = there and _top_and_common(root, deadline)
        if here and _same_dir(there[1], here[1]) and _same_dir(here[0], root) and not _same_dir(there[0], root):
            return there[0]
    except Exception:  # noqa: BLE001 — 決められない時は、今の root を全件で検査する
        pass
    return root


def _commit_elsewhere(command, root, deadline):
    """単独の git -C '<絶対パス>' commit で、その場所がこの repo（別の作業ツリーを含む）でなければ True。決められなければ False。"""
    place = _split_place(command)[0]
    place = place and _abs_dir(place)
    there = place and _top_and_common(place, deadline)
    here = there and _top_and_common(root, deadline)
    return bool(here) and not _same_dir(there[1], here[1])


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
    return GLOBAL_INPUT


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


def staged_mismatch(root, deadline):
    """commit に入る skill の材料が、全件で検査した作業ツリーの中身と違えば理由の文。同じ・skill が入らないなら None。"""
    scope = _load_scope(root)
    _, out = _git(root, deadline, *STAGED)
    names = set(_owner(scope, path) for path in _zsplit(out)) - set([GLOBAL_INPUT])
    return _mismatch(root, deadline, scope, names, False) if names else None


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
    if _commit_elsewhere(command, root, deadline):
        return "allow", "別の repo への commit で、この repo の skill は入らないので通します"
    place, words = _split_place(command)
    kind, rest = _plain(words)
    if kind is None:
        return "deny", "%s（当たらなかった理由: %s）" % (GUIDE, rest)
    if list(regex_kinds or []) != [kind]:
        return "deny", "%s（当たらなかった理由: git の commit・push が 1 つでない）" % GUIDE
    cwd = event.get("cwd") if place is None else _abs_dir(place)
    if place is not None and cwd is None:
        return "deny", ("%s（当たらなかった理由: -C が絶対パスでないか、その場所が無い。相対パスの -C は、"
                        "絶対パス（Windows は C:/ から）を単一引用符で書けば、入る skill だけで判定する）" % GUIDE)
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
        _, out = _git(root, deadline, *STAGED)
    else:
        why = _push_ready(root, deadline, rest)
        if why:
            return "deny", "%s（当たらなかった理由: %s）" % (GUIDE, why)
        _, sha = _git(root, deadline, "rev-parse", "HEAD")
        sha = sha.decode("ascii", "replace").strip()
        _, out = _git(root, deadline, "log", "--name-only", "--no-renames", "-m", "--format=", "-z", sha, "--not", "--remotes")
    return _decide(root, bad, deadline, scope, _zsplit(out), kind)


def _decide(root, bad, deadline, scope, paths, kind):
    """範囲の path から、その commit・push に入る skill がどれも PASS かを決める。"""
    names = scope.scope_from_paths(paths)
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


# ---------------------------------------------------------------- 送る道具（CR-173）
def tool_called(command, bash=False):
    """command が送る道具を起動するか。道具の名前が出るだけの物（cat・git add・単独の commit の文）は False。

    bash: Bash のツールのコマンドか。git -C '<場所>' commit を commit と読むのはこの時だけ（PowerShell は曲がった引用符でも文が閉じる）。
    """
    if not isinstance(command, str) or not TOOL_WORD.search(command) or plain_git(command)[0] == "commit":
        return False
    if bash and _commit_in_place(command):
        return False
    return "--from" in command or bool(TOOL_RUN.search(command))


def _commit_in_place(command):
    """単独の git -C <場所> commit で、hook がこの後 commit として検査する物か。find_kinds が見つけない書き方まで外すと、検査されずに通る。"""
    place, words = _split_place(command)
    return place is not None and _plain(words)[0] == "commit" and "commit" in find_kinds(command)


def tool_args(command):
    """((--from のパス, [--sha の値...]), None) か (None, 理由)。単独の呼び出しで、知っている引数だけの時に読む。"""
    w = _words(command)
    if isinstance(w, str):
        return None, w
    w = [x for x, _quoted in w]
    i = 0
    if w and PYTHON_WORD.fullmatch(w[0]):
        i = 1
        while i < len(w) and w[i].startswith("-"):
            i += 2 if w[i] == "-X" else 1
    if i >= len(w) or not TOOL_WORD.search(w[i]) or not w[i].lower().endswith(TOOL):
        return None, "道具の単独の呼び出しでない"
    src, lists, i = [], {key: [] for key in TOOL_LISTS}, i + 1
    while i < len(w):
        key, eq, value = w[i].partition("=")
        i += 1
        if key in lists:
            if eq:
                lists[key].append(value)
            while i < len(w) and not w[i].startswith("-"):
                lists[key].append(w[i])
                i += 1
        elif key in TOOL_VALUES:
            if not eq:
                if i >= len(w):
                    return None, key + " の値が無い"
                value = w[i]
                i += 1
            if key == "--from":
                src.append(value)
        elif w[i - 1] != "--dry-run":
            return None, "知らない引数がある"
    if len(src) != 1:
        return None, "--from がちょうど 1 つでない"
    return (src[0], lists["--sha"]), None


def tool_place(event, root, deadline):
    """("deny", 理由) / ("other", None) = 別の repo なので対象外 / ("here", (作業ツリーの一番上, [sha...]))。"""
    try:
        if event.get("tool_name") != "Bash":
            return "deny", "%s（PowerShell のツールで打っている）" % TOOL_GUIDE
        got, why = tool_args(event["tool_input"]["command"])
        if got is None:
            return "deny", "%s（当たらなかった理由: %s）" % (TOOL_GUIDE, why)
        src, shas = got
        src = _abs_dir(src)
        if src is None:
            return "deny", "%s（当たらなかった理由: --from が絶対パスでないか、その場所が無い）" % TOOL_GUIDE
        tops = []
        for at in (src, root):
            rows = _top_and_common(at, deadline)
            if rows is None:
                return "deny", "%s（当たらなかった理由: --from が git の作業ツリーでない）" % TOOL_GUIDE
            tops.append(rows)
        if not _same_dir(tops[0][1], tops[1][1]):
            return "other", None
        return "here", (tops[0][0], shas)
    except Unevaluable as e:
        return "deny", "送る道具の範囲は評価不能（%s）。%s" % (e, TOOL_GUIDE)


def narrow_tool(top, shas, bad, deadline):
    """送る道具で送る範囲を、narrow の push と同じ決まりで判定する。top は --from の作業ツリーの一番上。"""
    try:
        scope = _load_scope(top)
        show = ("log", "--name-only", "--no-renames", "-m", "--format=", "-z")
        if shas:
            full = []
            for s in shas:
                _, out = _git(top, deadline, "rev-parse", "--verify", "--quiet", "--end-of-options", s + "^{commit}")
                full.append(out.decode("ascii", "replace").strip())
            _, out = _git(top, deadline, *show, "--no-walk", *full)
        else:
            code, out = _git(top, deadline, "symbolic-ref", "-q", "refs/remotes/origin/HEAD", ok=(0, 1))
            if code != 0:
                return "deny", "origin の既定の branch が決まらない（git remote set-head origin --auto で決めるか、--sha で名指しする）"
            _, out = _git(top, deadline, *show, "HEAD", "--not", out.decode("utf-8", "replace").strip())
        return _decide(top, set(bad), deadline, scope, _zsplit(out), "push")
    except Unevaluable as e:
        return "deny", "担当分の判定は評価不能（%s）" % e
    except Exception as e:  # noqa: BLE001 — 想定外は今と同じ deny に倒す
        return "deny", "担当分の判定は評価不能（%s）" % type(e).__name__


def narrow(event, root, bad, deadline, regex_kinds):
    """regex_kinds: hook の正規表現が見つけた commit・push の種類の並び（既定なしの必須の引数。設計 §2）。"""
    try:
        return _judge(event if isinstance(event, dict) else {}, root, set(bad), deadline, regex_kinds)
    except Unevaluable as e:
        return "deny", "担当分の判定は評価不能（%s）" % e
    except Exception as e:  # noqa: BLE001 — 想定外は今と同じ deny に倒す
        return "deny", "担当分の判定は評価不能（%s）" % type(e).__name__
