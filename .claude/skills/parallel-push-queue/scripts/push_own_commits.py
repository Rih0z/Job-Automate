"""名指しした自分の未 push commit だけを、作業ツリー・index・branch を触らずに origin の既定の branch へ送る。

使い方: python push_own_commits.py --from <repo の絶対パス> --sha <sha> [<sha> ...] [--dry-run]
同じ repo の送信は 1 本ずつ並べる。origin が動いていなければ元の sha のまま、動いていれば最新の上に載せ直して送る。
終了コード: 0 = 送った・送る物が無い、1 = 送れていない（理由は標準エラーと結果の記録）、2 = 引数の誤り・環境の不足、
3 = 順番待ちの時間切れ、4 = 想定外の例外（log に書く）。force push はしない。
"""
from __future__ import annotations

import argparse
import errno
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

CONFIG = ".claude/push-queue.json"
SCANNER = Path(__file__).resolve().with_name("sensitive_scan.py")
SKILL_HOOK = ".claude/hooks/pre-git-skill-review-gate.sh"
SESSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
SHA_RE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
TRAILER_RE = re.compile(r"^\(cherry picked from commit ([0-9a-f]{40}(?:[0-9a-f]{24})?)\)\s*$", re.MULTILINE)
# git push --porcelain の拒否の行のうち、origin が先に進んだことを示す理由。これだけをやり直す
MOVED = ("non-fast-forward", "fetch first", "stale info", "cannot lock ref", "failed to update ref", "incorrect old value")
DIFF = ("--no-ext-diff", "--no-textconv", "--no-renames", "--no-color", "--src-prefix=a/", "--dst-prefix=b/")
DROP_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE", "GIT_PREFIX",
            "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_AUTHOR_DATE", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "GIT_COMMITTER_DATE")
LOCAL_SEC, NET_SEC, PUSH_SEC = 600, 600, 3600   # git 1 回を待つ上限（手元・通信・git の hook を含む push）
ONE_TRY_SEC = PUSH_SEC + 3 * NET_SEC            # 1 回分の最悪
LOCK_OFFSET = 1 << 30                           # lock する位置（中身を読み書きする所から離す）
SCAN_SEC, SCAN_MB = 60, 50                     # 機微情報の照合の上限（時間・読む file の合計）
DOMAIN_RE = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+", re.ASCII)
NO_SENSITIVE = "機微情報の検査は掛けていない（設定に sensitive_check が無い）"
REASON_MAX, OUTPUT_MAX, LIST_MAX = 2000, 1500, 50
MORE = "（続きは標準エラー）"
ORIGIN_FIX = ("origin の版は、手元で直しても変わらない。origin の先頭の上に作った作業ツリーで直しの commit だけを作り、差分を自分で確かめて、"
              "そこから通常の git push origin HEAD:<既定の branch> で送る")


class Failed(Exception):
    """送らずに終わる理由（終了コード 1）。"""


class Usage(Exception):
    """引数の誤り・環境の不足（終了コード 2）。"""


class WaitTimeout(Exception):
    """順番待ちの時間切れ（終了コード 3）。"""


def say(line: str) -> None:
    print(mask(line), flush=True)


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def mask(line: str) -> str:
    """URL に埋めた資格情報を伏せる。"""
    return re.sub(r"(\w+://)[^/\s]+@", r"\1***@", line)


def tail(output: str) -> str:
    """理由に入れる git の出力。伏せてから切る（切った後では、途中で切れた URL の資格情報を見分けられない）。"""
    return mask(output.strip())[-OUTPUT_MAX:]


def quote(path: str) -> str:
    """案内の command に入れる path。"""
    return "'" + path.replace("'", "'\"'\"'") + "'"


def moved_line(porcelain: str, ref: str) -> str:
    """git push --porcelain の出力から、ref が先を越されて拒まれた行。無ければ空（hook の出力も混ざるので、行の形まで見る）。"""
    lines = [ln for ln in porcelain.split("\n") if ln.startswith("!\t%s\t" % ref) and any(m in ln for m in MOVED)]
    return " ".join(lines[0].split()) if lines else ""


def seam(name: str) -> str:
    """試験用の継ぎ目（本番では設定しない）。"""
    return os.environ.get("PUSH_QUEUE_TEST_" + name, "") if os.environ.get("PUSH_QUEUE_TEST") == "1" else ""


def limit_of(name: str, value: float) -> float:
    """上限。試験の継ぎ目では、縮める向きにだけ替えられる。"""
    return min(value, float(seam(name) or value))


def raise_if(where: str) -> None:
    if seam("RAISE") == where:
        raise RuntimeError("試験用の例外 https://user:secret@example.com/x")


# ---------------------------------------------------------------- process
def kill_tree(proc: subprocess.Popen) -> None:
    """process を子・孫ごと止める（Windows の kill は直下しか止めず、通信の子が残る）。"""
    try:
        if os.name == "nt":
            taskkill = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "taskkill.exe")
            subprocess.run([taskkill, "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=60)
        else:
            os.killpg(proc.pid, 9)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
        proc.wait(timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass


def run_bounded(args: list, cwd: Path, env: dict, timeout: float, stdin: bytes = b"") -> tuple[int, bytes, bytes]:
    """上限つきで動かし (終了コード, 標準出力, 標準エラー) を返す。時間切れは子・孫ごと止めて TimeoutError。
    出力は pipe でなく一時 file に受ける（孫が pipe を持ち続けると、止めた後の読み終わりを待って固まるため）。"""
    with tempfile.TemporaryFile() as fi, tempfile.TemporaryFile() as fo, tempfile.TemporaryFile() as fe:
        fi.write(stdin)
        fi.seek(0)
        kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        proc = subprocess.Popen(args, cwd=str(cwd), env=env, stdin=fi, stdout=fo, stderr=fe, **kw)
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            raise TimeoutError from None
        except BaseException:
            kill_tree(proc)
            raise
        fo.seek(0)
        fe.seek(0)
        return code, fo.read(), fe.read()


def text(data: bytes) -> str:
    return data.decode("utf-8", "surrogateescape")


class Git:
    """1 つの作業ツリーで git を動かす。"""

    def __init__(self, cwd: Path):
        self.cwd = cwd
        self.env = {k: v for k, v in os.environ.items() if k.upper() not in DROP_ENV}
        self.env.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")

    def run(self, *args: str, stdin: bytes = b"", timeout: float = LOCAL_SEC, env: dict | None = None) -> tuple[int, bytes, str]:
        cmd = ["git", "-c", "gc.auto=0", "-c", "maintenance.auto=false", "-c", "core.quotepath=false",
               "-c", "i18n.commitEncoding=utf-8", "-c", "i18n.logOutputEncoding=utf-8", *args]
        try:
            code, out, err = run_bounded(cmd, self.cwd, {**self.env, **(env or {})}, timeout, stdin)
        except TimeoutError:
            raise Failed("git %s が %d 秒で終わらなかったので、子の process ごと止めた" % (args[0], timeout)) from None
        return code, out, text(err)

    def out(self, *args: str, **kw) -> bytes:
        code, out, err = self.run(*args, **kw)
        if code:
            raise Failed("git %s が失敗した: %s" % (args[0], tail(err)))
        return out

    def line(self, *args: str, **kw) -> str:
        return text(self.out(*args, **kw)).strip()

    def is_ancestor(self, old: str, new: str) -> bool:
        """old が new の履歴に入っているか。確かめられなければ Failed（「入っていない」と取り違えない）。"""
        code, _, err = self.run("merge-base", "--is-ancestor", old, new)
        if code not in (0, 1):
            raise Failed("git merge-base が失敗した: " + tail(err))
        return code == 0


# ---------------------------------------------------------------- 順番待ち
class QueueLock:
    """OS の file lock。持ち主の process が終われば OS が外すので、古い lock を奪う判定が要らない。"""

    def __init__(self, path: Path):
        self.path = path
        self.f = None

    def _try(self) -> bool:
        f = open(self.path, "a+b")
        try:
            f.seek(LOCK_OFFSET)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.lockf(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB, 1, LOCK_OFFSET)
        except OSError as e:
            f.close()
            if e.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                return False        # 他の process が持っている
            raise
        self.f = f
        return True

    def acquire(self, session: str, wait_minutes: float) -> None:
        end = time.monotonic() + wait_minutes * 60
        told = False
        while not self._try():
            left = end - time.monotonic()
            if left <= 0:
                raise WaitTimeout("他の送信が %g 分で終わらなかった。後で同じ command を打ち直す（%s）" % (wait_minutes, self.path))
            if not told:
                say("他の送信の順番待ち: " + (text(self.path.read_bytes()[:400]).strip() or "?"))
                told = True
            time.sleep(min(1.0, left))
        self.f.truncate(0)
        self.f.write(json.dumps({"pid": os.getpid(), "session": session, "started": now()}).encode() + b"\n")
        self.f.flush()

    def release(self) -> None:
        if self.f is None:
            return
        try:
            self.f.seek(LOCK_OFFSET)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        finally:
            self.f.close()      # posix はここで外れる
            self.f = None


# ---------------------------------------------------------------- 設定
def shown(path: bytes) -> str:
    """表示する path。読めない byte と制御文字は置き換える。"""
    return "".join(c if c.isprintable() else "?" for c in path.decode("utf-8", "replace"))


def inside(path) -> bool:
    """repo からの相対 path の形か（/ 区切り。絶対 path・.. を含まない）。"""
    return isinstance(path, str) and not re.search(r"[\\:]", path) and not {"", ".", ".."} & set(path.split("/"))


def parse_object(raw: bytes, what: str) -> dict:
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except ValueError:
        raise Failed(what + " を JSON として読めない") from None
    if not isinstance(data, dict):
        raise Failed(what + " が object でない")
    return data


def parse_config(raw: bytes, where: str) -> dict:
    """設定の形を確かめて返す。知らないキー・型の違いは Failed（綴りの誤りで検査が黙って外れないように）。"""
    what = "設定 %s（%s）" % (CONFIG, where)
    data = parse_object(raw, what)
    for key in data:
        if key not in ("same_content_paths", "sensitive_check", "identity_check"):
            raise Failed("%sに知らないキーがある: %s" % (what, key))
    paths = data.get("same_content_paths", [])
    if not isinstance(paths, list) or not all(isinstance(p, str) and p.endswith("/") and inside(p[:-1]) for p in paths):
        raise Failed("%sの same_content_paths は、/ で終わる repo からの相対 path の配列にする" % what)
    if "identity_check" in data and not inside(data["identity_check"]):
        raise Failed("%sの identity_check は、repo からの相対 path にする" % what)
    if "sensitive_check" in data:
        check = data["sensitive_check"]
        if not isinstance(check, dict):
            raise Failed("%sの sensitive_check が object でない" % what)
        for key in check:
            if key not in ("patterns", "local_terms"):
                raise Failed("%sの sensitive_check に知らないキーがある: %s" % (what, key))
        for key in ("patterns", "local_terms"):
            if (key in check or key == "patterns") and not inside(check.get(key)):
                raise Failed("%sの sensitive_check の %s は、repo からの相対 path にする" % (what, key))
    return data


def parse_patterns(raw: bytes, path: str, where: str) -> dict:
    """規則の file を、照合の process に渡す形にする。push の前の別の検査と共有する file なので、知らないキーは見ない。"""
    what = "規則の file %s（%s）" % (path, where)
    data = parse_object(raw, what)
    found = data.get("patterns")
    if not isinstance(found, list) or not found or not all(
            isinstance(p, dict) and isinstance(p.get("id"), str) and isinstance(p.get("regex"), str) for p in found):
        raise Failed(what + " の patterns は、id と regex を持つ object の、空でない配列にする")
    rules = {"patterns": [{"id": p["id"], "regex": p["regex"]} for p in found]}
    for key in ("allow_regex", "path_exclude_regex"):
        rules[key] = data.get(key, [])
        if not isinstance(rules[key], list) or not all(isinstance(x, str) for x in rules[key]):
            raise Failed("%s の %s は文字列の配列にする" % (what, key))
    for regex in [p["regex"] for p in found] + rules["allow_regex"] + rules["path_exclude_regex"]:
        try:
            re.compile(regex)
        except re.error as e:
            raise Failed("%s に正規表現として読めない物がある: %s" % (what, e)) from None
    return rules


def parse_terms(raw: bytes, path: str) -> list:
    path += "（main の作業ツリー）"
    terms = parse_object(raw, "語の file " + path).get("terms")
    if not isinstance(terms, list) or not all(isinstance(t, str) and t for t in terms):
        raise Failed('語の file %s は {"terms": ["語", ...]} の形にする（空の語は置けない）' % path)
    return terms


# ---- 会社のドメインの file。読み方と当たりの決め方は、commit の前の hook（commit_identity.py）と同じにする（同じ file を読むため）
def domains_error(path: str) -> Failed:
    return Failed('会社のドメインの file %s（main の作業ツリー）を読めないので送らない。{"blocked_domains": ["example.com"]} の形で置き、'
                  '会社のメールのドメインを 1 つ以上書く（git に無視させる）' % path)


def parse_domains(raw: bytes, path: str) -> list:
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except ValueError:
        raise domains_error(path) from None
    found = data.get("blocked_domains") if isinstance(data, dict) else None
    if not isinstance(found, list) or not found or not all(isinstance(d, str) for d in found):
        raise domains_error(path)
    domains = [d.strip().removeprefix("@").lower() for d in found]
    if not all(DOMAIN_RE.fullmatch(d) for d in domains):
        raise domains_error(path)
    return domains


def is_company(address: str, domains: list) -> bool:
    domain = address.rsplit("@", 1)[-1].strip().lower()
    return any(domain == d or domain.endswith("." + d) for d in domains)


def addresses(raw: bytes, sha: str) -> dict:
    """commit の生の中身の {役: アドレス}。どちらかを読めなければ Failed。"""
    found = {}
    for ln in raw.split(b"\n\n", 1)[0].decode("latin-1").split("\n"):      # splitlines は、名前の中の byte（0x85 など）でも切る
        role = {"author": "作者", "committer": "committer"}.get(ln.split(" ", 1)[0])
        inner = re.findall(r"<([^<>]*)>", ln)
        if role and inner:
            found[role] = inner[-1]
    if len(found) < 2:
        raise Failed("commit の作者か committer のアドレスを読めないので送らない: " + sha)
    return found


# ---------------------------------------------------------------- 差分の解釈
def parse_changes(raw: bytes) -> dict:
    """git diff-tree --stdin -z --raw --numstat の出力を {commit: [変化]} にする。"""
    found: dict = {}
    files: list = []
    items = iter(raw.split(b"\0"))
    for item in items:
        meta = item.split()
        if item.startswith(b":") and len(meta) == 5:
            files.append({"path": next(items, b""), "mode": meta[1], "old": text(meta[2]), "blob": text(meta[3]), "kind": text(meta[4]),
                          "count": None, "added": []})
        elif item.count(b"\t") >= 2:
            plus, _, path = item.split(b"\t", 2)
            for f in files:
                if f["path"] == path:
                    f["count"] = -1 if plus == b"-" else int(plus)      # -1 はバイナリ
        elif SHA_RE.fullmatch(text(item)):
            files = found.setdefault(text(item), [])
        elif item:
            raise Failed("差分を読めない（git diff-tree --raw）")
    return found


def add_lines(changes: dict, patch: bytes) -> None:
    """git diff-tree --stdin -p --unified=0 の出力の、足した行を changes に入れる。数が 1 つでも合わなければ Failed。"""
    parts: dict = {sha: [] for sha in changes}
    at, minus, plus = [], 0, 0
    for ln in patch.split(b"\n"):
        hunk = re.match(rb"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@", ln)
        if minus and ln[:1] == b"-":
            minus -= 1
        elif plus and ln[:1] == b"+":
            plus -= 1
            at[-1].append(ln[1:])
        elif hunk and at and not minus and not plus:
            minus, plus = (1 if g is None else int(g) for g in hunk.groups())
        elif ln.startswith(b"diff --git "):
            at.append([])
        elif text(ln) in parts:
            at = parts[text(ln)]
        elif ln[:1] in (b"+", b"-", b"@") and ln[:4] not in (b"+++ ", b"--- "):
            raise Failed("差分を読めない（行の形）")
    for sha, files in changes.items():
        # 種類の変わった file（ふつうの file と symlink）は、消す分と足す分の 2 つに分かれて出る
        if minus or plus or len(parts[sha]) != len(files) + sum(f["kind"] == "T" for f in files):
            raise Failed("差分を読めない（file か行の数）")
        got = iter(parts[sha])
        for f in files:
            f["added"] = next(got)
            if f["kind"] == "T":
                next(got)
                f["added"] = None       # 新しい中身の全部を足した行とみなす
            elif f["kind"] != "D" and (f["count"] or 0) >= 0 and (f["count"] or 0) != len(f["added"]):
                raise Failed("差分を読めない（足した行の数が --numstat と違う）")


# ---------------------------------------------------------------- 比べ
def path_change(raw: bytes, patch: bytes) -> tuple:
    """1 つの path の変化を (mode の変化, 本文の変化) にする。前後の文脈と行番号は入れない。
    本文は、テキストなら足した行・消した行、バイナリなら前後の blob。"""
    if not raw:
        return (), ()
    old_mode, new_mode, old, new = raw.split(b"\0")[0].lstrip(b":").split()[:4]
    mode = (old_mode, new_mode) if old_mode != new_mode else ()
    body, in_hunk = [], False
    for ln in patch.split(b"\n"):
        if ln.startswith(b"diff --git "):
            in_hunk = False
        elif ln.startswith(b"@@"):
            in_hunk = True
        elif in_hunk and ln[:1] in (b"+", b"-"):
            body.append(ln)
        elif not in_hunk and ln.startswith(b"Binary files "):
            return mode, (old, new)
    return mode, tuple(sorted(body))


class Sender:
    """1 回の起動の送信。試行ごとに refresh で今の状態を取り直す。"""

    def __init__(self, git: Git, common: Path, branch: str, head: str, names: list, args: argparse.Namespace, started: float):
        self.git, self.common, self.branch, self.head, self.names, self.args = git, common, branch, head, names, args
        self.started = started
        self.origin = ""            # 最後に確かめた origin の先頭
        self.order: list = []       # origin に無い commit（古い順）
        self.parents: dict = {}
        self.subject: dict = {}
        self.sent: set = set()      # order のうち、中身が送り済みの物
        self.todo: list = []        # 送る commit（古い順）
        self.dropped: list = []
        self.warnings: list = []
        self.side = ""              # sensitive_check を読んだ側
        self.identity_shared = False    # identity_check が origin の設定にあるか

    # ---- 今の状態
    def refresh(self) -> None:
        """origin を取り直し、名指しを送り済みと送る物に分ける。"""
        spec = "+refs/heads/%s:refs/remotes/origin/%s" % (self.branch, self.branch)
        for last in (False, True):
            code, _, err = self.git.run("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules",
                                        "origin", spec, timeout=NET_SEC)
            if code == 0:
                break
            if last or "cannot lock ref" not in err:    # 別の process の fetch と重なった時だけ、もう 1 度
                raise Failed("git fetch が失敗した: " + tail(err))
        self.origin = self.git.line("rev-parse", "--verify", "refs/remotes/origin/" + self.branch)
        self.order, self.parents, self.subject = [], {}, {}
        for ln in text(self.git.out("log", "--topo-order", "--reverse", "--no-show-signature", "--format=%H%x1f%P%x1f%s",
                                    "%s..%s" % (self.origin, self.head))).split("\n"):
            if ln:
                sha, parents, subject = ln.split("\x1f", 2)
                self.order.append(sha)
                self.parents[sha], self.subject[sha] = parents.split(), subject
        self.sent = self.find_sent() if self.order else set()
        self.todo = [s for s in self.order if s in self.names and s not in self.sent]

    def find_sent(self) -> set:
        """origin に、同じ中身（空白まで同じ）か、載せ直した印のある commit。"""
        code, base, _ = self.git.run("merge-base", self.origin, self.head)
        base = text(base).strip()
        if code == 0 and base == self.origin:
            return set()            # 分岐点から先に origin の commit が無い
        since = "%s..%s" % (base, self.origin) if code == 0 else self.origin
        sent = set(TRAILER_RE.findall(text(self.git.out("log", "--no-show-signature", "--format=%B", since)))) & set(self.order)
        same = [ln[2:] for ln in self.git.line("cherry", self.origin, self.head).splitlines() if ln.startswith("- ")]
        same = [s for s in same if s not in sent]
        if same:        # git cherry は空白の違いを見ないので、空白まで見る値でも比べる
            theirs = self.patch_ids(self.git.out("log", "-p", "--no-merges", "--no-show-signature", *DIFF, "--format=commit %H", since))
            mine = self.git.out("diff-tree", "--stdin", "-p", *DIFF, stdin="".join(s + "\n" for s in same).encode())
            ids = {pid for pid, _ in theirs}
            sent |= {sha for pid, sha in self.patch_ids(mine) if pid in ids}
        return sent

    def patch_ids(self, patch: bytes) -> list:
        return [tuple(ln.split()) for ln in self.git.line("patch-id", "--verbatim", stdin=patch).splitlines()]

    def ancestors(self, sha: str) -> set:
        """sha と、その祖先のうち origin に無い物。"""
        seen, stack = set(), [sha]
        while stack:
            s = stack.pop()
            if s in self.parents and s not in seen:
                seen.add(s)
                stack += self.parents[s]
        return seen

    def others(self) -> list:
        """送らない未 push commit（送り済みの物を除く）。"""
        return [s for s in self.order if s not in self.todo and s not in self.sent]

    def paths(self, commits: list) -> dict:
        """commit ごとの、触った path の集合（merge は空）。"""
        found: dict = {s: set() for s in commits}
        if not commits:
            return found
        out = self.git.out("diff-tree", "--stdin", "--root", "-r", "-z", "--no-renames", "--name-only",
                           stdin="".join(s + "\n" for s in commits).encode())
        at = None
        for item in text(out).split("\0"):
            if item in found:
                at = item
            elif item:
                found[at].add(item)
        return found

    # ---- 案内
    def named(self, extra: list) -> str:
        """todo と extra を古い順に名指しする引数。"""
        return "--sha " + " ".join(s for s in self.order if s in self.todo or s in extra)

    def rebuild_place(self, shas: list) -> str:
        return (self.common.parent / ".tmp" / "push-queue" / shas[0][:12]).as_posix()

    def rebuild_guide(self, shas: list) -> str:
        """origin の上に作り直す手順。置き場は決まった 1 か所だけを案内する。"""
        if self.common.name != ".git":
            return "origin/%s の上に作り直す場所を人が決めて、commit し直してから送る" % self.branch
        place = self.rebuild_place(shas)
        if os.path.exists(place):
            return ("前の作り直しが残っている: %s\n中身を見て、続けるなら git -C %s add -- <path> から進む。要らなければ "
                    "git -C %s status --porcelain が空なことを確かめて git worktree remove %s をし、同じ command を打ち直す"
                    % (place, quote(place), quote(place), quote(place)))
        if self.git.run("-C", self.common.parent.as_posix(), "check-ignore", "-q", place)[0] != 0:
            return ("作り直す置き場 %s が git に無視されない。追跡されない場所を人が決めて、origin/%s の detached の作業ツリーを置いて作り直す"
                    % (place, self.branch))
        at = quote(place)
        steps = ["git worktree add --detach %s origin/%s" % (at, self.branch)]
        for sha in shas:
            steps += ["git -C %s cherry-pick --no-commit %s（ぶつかって exit 1 でも次へ進む）" % (at, sha),
                      "中身を直し、git -C %s add -- <path>" % at,
                      "git -C %s commit -m '<文>' -m '(cherry picked from commit %s)'" % (at, sha)]
        steps += ["この道具を --from %s --sha <新しい sha> で打つ" % at,
                  "送れた後、git -C %s status --porcelain が空なら git worktree remove %s" % (at, at)]
        guide = ("作り直しの手順:\n" + "\n".join("%d. %s" % (i, s) for i, s in enumerate(steps, 1))
                 + "\nCo-Authored-By などを付ける時は、<文> の中でなく、commit の最後に -m をもう 1 つ足して書く（git は終わりの段落だけを読む）")
        if (self.git.cwd / SKILL_HOOK).exists():
            guide += ("\ncommit が未レビューの skill で止まった時: (1) 自分が変えた skill なら、レビューの PASS を保存して打ち直す。"
                      "(2) 違えば、見える session に担当を尋ね、レビューが済むのを待つ。"
                      "(3) 担当が無く、変更が 1 時間以上動いていなければ、引き取ってレビューする。別の command で避けない")
        return guide

    def stop_unsendable(self) -> None:
        """merge commit・root commit が送る対象にあれば、何も送らずに止める。"""
        bad = [s for s in self.todo if len(self.parents[s]) != 1]
        if not bad:
            return
        merges = [s for s in bad if self.parents[s]]
        rest = [s for s in self.todo if s not in bad]
        head = "merge で止まった" if merges else "root commit は載せ直せない"
        listed = "、".join("%s %s" % (s, mask(self.subject[s])[:80]) for s in (merges or bad)[:5])
        only = ("ふつうの commit だけを送るなら --sha " + " ".join(rest)) if rest else "送れるふつうの commit は残っていない"
        raise Failed("%s: %s\n%s\n中で手で直した所があるか分からない時は人に聞く。その中身を送るなら、origin/%s の上の別の作業ツリーで"
                     "ふつうの commit に作り直し、文に (cherry picked from commit <元の sha>) を付けて送る" % (head, listed, only, self.branch))

    # ---- 送る物を決める
    def settings(self) -> dict:
        """設定。キーごとに origin の版を先に見て、無ければ作業ツリーの版を使う。"""
        before, self.warnings = self.warnings, []      # 試行の始め。前の試行の注意を残さない
        parts = {}
        local = self.git.cwd / CONFIG
        if local.is_file():
            parts["作業ツリー"] = parse_config(local.read_bytes(), "作業ツリー")
        if self.git.line("ls-tree", "--name-only", self.origin, "--", CONFIG):
            raw = self.git.out("cat-file", "blob", "%s:%s" % (self.origin, CONFIG))
            parts["origin"] = self.with_fix("origin", parse_config, raw, "origin")
        self.identity_shared = "identity_check" in parts.get("origin", {})
        found: dict = {}
        for side, part in parts.items():
            found.update(part)
            self.side = side if "sensitive_check" in part else self.side
        if "sensitive_check" not in found:
            self.warnings.append(NO_SENSITIVE)
            if NO_SENSITIVE not in before:
                say("注意: " + NO_SENSITIVE)
        return found

    def prepare(self) -> tuple[str, list]:
        """送る先頭と、送る sha の並びを返す。送れなければ Failed。"""
        self.stop_unsendable()
        conf = self.settings()
        last = self.todo[-1]
        self.dropped = []
        if self.ancestors(last) == set(self.todo) and self.git.is_ancestor(self.origin, last):
            tip, new = last, list(self.todo)        # 元の sha のまま送れる
        else:
            tip, new = self.replay()
        if new:
            source = dict(zip(new, [s for s in self.todo if s not in self.dropped]))
            if "identity_check" in conf:
                self.check_identity(conf["identity_check"], source)
            self.check_same_content(conf.get("same_content_paths", []), tip)
            if "sensitive_check" in conf:
                self.check_sensitive(conf["sensitive_check"], source, tip)
        return tip, new

    def replay(self) -> tuple[str, list]:
        """送る commit を origin の先頭に古い順に載せ直す（作業ツリーは使わない）。"""
        others = [s for s in self.others() if len(self.parents[s]) < 2]
        touched = self.paths(self.todo + others)
        tip, tree, new = self.origin, self.git.line("rev-parse", self.origin + "^{tree}"), []
        for sha in self.todo:
            code, out, err = self.git.run("merge-tree", "--write-tree", "-z", "--name-only", "--no-messages",
                                          "--merge-base=%s^" % sha, tip, sha)
            items = [i for i in text(out).split("\0") if i]
            if code == 1 and items:
                raise Failed("%s を origin/%s に載せ直すとぶつかる: %s\n%s" % (
                    sha, self.branch, "、".join(sorted(set(items[1:]))[:10]), self.rebuild_guide([sha])))
            if code or not items:
                raise Failed("git merge-tree が失敗した（%s）: %s" % (sha, tail(err)))
            self.check_overlap(sha, tip, items[0], others, touched)
            if items[0] == tree:
                self.dropped.append(sha)
                say("中身が origin にあるので省いた: %s %s" % (sha, self.subject[sha]))
                continue
            tree = items[0]
            tip = self.recommit(sha, tree, tip)
            new.append(tip)
        return tip, new

    def recommit(self, sha: str, tree: str, parent: str) -> str:
        """作者と文を保ち、元の sha を文の終わりに残した commit を作る。committer は --from の git の設定。"""
        name, mail, date, body = text(self.git.out("show", "-s", "--no-show-signature", "--format=%an%x00%ae%x00%aI%x00%B", sha)).split("\0", 3)
        body = body.rstrip() + "\n"
        # 終わりの段落が Co-Authored-By などの trailer なら、同じ段落に続ける（空行を挟むと読まれなくなる）
        trailers = self.git.out("interpret-trailers", "--parse", "--no-divider", stdin=body.encode("utf-8", "surrogateescape"),
                                env={"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "trailer.separators", "GIT_CONFIG_VALUE_0": ":"})
        body += "%s(cherry picked from commit %s)\n" % ("" if trailers.strip() else "\n", sha)
        code, out, err = self.git.run("commit-tree", tree, "-p", parent, "-F", "-", stdin=body.encode("utf-8", "surrogateescape"),
                                      env={"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": mail, "GIT_AUTHOR_DATE": date})
        if code:
            if self.git.run("var", "GIT_COMMITTER_IDENT")[0]:
                raise Failed("committer の名義が決まらない。--from の repo で git config user.name と user.email を設定する")
            raise Failed("git commit-tree が失敗した（%s）: %s" % (sha, tail(err)))
        return text(out).strip()

    def change(self, a: str, b: str, path: str) -> tuple:
        spec = ":(top,literal)" + path
        return path_change(self.git.out("diff-tree", "-r", "-z", "--raw", "--no-abbrev", "--no-renames", a, b, "--", spec),
                           self.git.out("diff-tree", "-r", "-p", *DIFF, a, b, "--", spec))

    def check_overlap(self, sha: str, tip: str, tree: str, others: list, touched: dict) -> None:
        """送らない commit と同じ path の変更が、載せ直しで変わるなら止める（戻す変更などが黙って消えないように）。"""
        for path in sorted(touched[sha]):
            near = [o for o in others if path in touched[o]]
            if near and self.change(sha + "^", sha, path) != self.change(tip, tree, path):
                raise Failed("%s を載せ直すと、送らない未 push commit と重なる %s の変更が変わる。重なる commit: %s\n一緒に名指しして送る: %s"
                             % (sha, path, "、".join(near[:5]), self.named(near)))

    def check_same_content(self, prefixes: list, tip: str) -> None:
        """送る中身と手元の HEAD の中身が違う skill の dir があれば止める（レビューした中身と送る中身を同じにする）。"""
        dirs = set()
        touched = self.paths(self.todo) if prefixes else {}
        for sha in self.todo:
            for path in touched.get(sha, ()):
                dirs |= {p + path[len(p):].split("/")[0] for p in prefixes if path.startswith(p) and "/" in path[len(p):]}
        for d in sorted(dirs):
            sent, here = self.objects([tip, self.head], d)
            if sent != here and any(self.objects([tip, self.head], d + "/SKILL.md")):
                raise Failed(self.same_content_reason(d, touched))

    def objects(self, revs: list, path: str) -> list:
        """各 rev での path の object（無ければ None）。"""
        out = self.git.out("cat-file", "--batch-check=%(objectname)",
                           stdin="".join("%s:%s\n" % (r, path) for r in revs).encode("utf-8", "surrogateescape"))
        return [ln if SHA_RE.fullmatch(ln) else None for ln in text(out).splitlines()]

    def same_content_reason(self, d: str, touched: dict) -> str:
        """ずれの原因を、origin が進んだ・送らない commit が変えた、に分けて次の一手を出す。"""
        code, base, _ = self.git.run("merge-base", self.origin, self.head)
        moved = code != 0 or len(set(self.objects([text(base).strip(), self.origin], d))) > 1
        others = self.others()
        paths = self.paths(others)
        plain = [s for s in others if any(p.startswith(d + "/") for p in paths[s])]
        merges = []
        for s in others:
            if len(self.parents[s]) > 1:
                got = self.objects([s, *self.parents[s]], d)
                if got[0] not in got[1:]:
                    merges.append(s)
        lines = ["%s/ の中身が、送る物と手元の HEAD で違う。" % d]
        if plain and not moved and not merges:
            lines.append("送らない未 push commit が同じ所を変えている: %s\n一緒に名指しして送る: %s" % ("、".join(plain[:5]), self.named(plain)))
            return "\n".join(lines)
        if moved:
            lines.append("origin で同じ所が進んだ。")
        if merges:
            lines.append("送らない merge commit が同じ所を変えている: " + "、".join(merges[:5]))
        if plain:
            lines.append("送らない未 push commit も同じ所を変えている: " + "、".join(plain[:5]))
        mine = [s for s in self.todo if any(p.startswith(d + "/") for p in touched[s])]
        lines.append("origin の上に作り直し、作り直した中身でレビューし直してから送る。\n" + self.rebuild_guide(mine))
        return "\n".join(lines)

    # ---- 作者と committer の確かめ
    def main_file(self, key: str, path: str) -> Path:
        """端末だけに置く file（追跡しない物）の場所。main の作業ツリーから読む。"""
        if self.common.name != ".git":
            raise Failed("%s を読む main の作業ツリーが決まらない（git の dir の名前が .git でない: %s）" % (key, self.common))
        return self.common.parent / path

    def check_identity(self, path: str, source: dict) -> None:
        """送る commit（source は {送る sha: 手元の sha}）の作者か committer が会社のアドレスなら止める。値はどこにも出さない。"""
        try:
            raw = self.main_file("identity_check", path).read_bytes()
        except OSError:
            raise domains_error(path) from None
        domains = parse_domains(raw, path)
        data = self.contents(list(source), {"GIT_NO_REPLACE_OBJECTS": "1"})     # push が送るのは、差し替える前の中身
        rows, rebuild = [], []
        for sha, mine in source.items():
            hit = [role for role, address in addresses(data[sha], mine).items() if is_company(address, domains)]
            if hit:
                rows.append("- %s %s" % (mine, "・".join(hit)))
                # 載せ直しで付いた committer だけなら、名義を直して打ち直せば済む
                rebuild += [mine] if sha == mine or "作者" in hit else []
        if not rows:
            return
        here = quote(self.git.cwd.as_posix())
        fix = ("先に git -C %s var GIT_COMMITTER_IDENT で今の名義を見る（値を課題の票や commit の文に写さない）。会社のアドレスなら、git の設定の "
               "committer.email・user.email（無ければ環境変数 EMAIL）を直す。環境変数 GIT_AUTHOR_EMAIL・GIT_COMMITTER_EMAIL があれば外す。"
               % here)
        if rebuild:
            fix += "作り直す commit の作者になる名義も git -C %s var GIT_AUTHOR_IDENT で見て、会社のアドレスなら author.email も直す。\n" % here
            if not self.identity_shared:
                fix += "identity_check の設定がまだ origin に無いので、作り直した物を送る前に %s を %s に写す（無いと、この確かめが掛からない。送れたら消す）\n" % (
                    quote((self.git.cwd / CONFIG).as_posix()), quote("%s/%s" % (self.rebuild_place(rebuild), CONFIG)))
            rest = [s for s in self.todo if s not in rebuild and s not in self.dropped]
            if rest:
                fix += "残りの名指しは、作り直した物を送れた後に送る: この道具を --from %s --sha %s で打つ\n" % (here, " ".join(rest))
            fix += self.rebuild_guide(rebuild)
        else:
            fix += "\n直したら同じ command を打ち直す"
        raise Failed("会社のアドレスの commit があるので送らない（値は出さない。ドメインの file: %s）:\n%s\n%s" % (path, "\n".join(rows), fix))

    # ---- 機微情報の検査
    def check_sensitive(self, conf: dict, source: dict, tip: str) -> None:
        """送る commit（source は {送る sha: 手元の sha}）の足した行・足す path・文を規則に照らし、当たれば止める。"""
        rules = self.rules(conf)
        code, out, err = self.git.run("grep", "-a", "-l", "-e", "filter=lfs", tip, "--", ":(top,glob)**/.gitattributes")
        if code == 0:
            raise Failed("LFS は扱わないので、この repo ではこの道具を使えない（filter=lfs がある: %s）。送り方は利用者に聞く" % shown(out.split(b"\n")[0].split(b":", 1)[1]))
        if code != 1:
            raise Failed("git grep が失敗した: " + tail(err))
        ask = "".join(s + "\n" for s in source).encode()
        # 中身の変化の無い commit は diff-tree の出力に出ないが、文は照合する
        changes = {**{sha: [] for sha in source}, **parse_changes(self.git.out("diff-tree", "--stdin", "-r", "-z", "--raw", "--numstat", "--no-abbrev", *DIFF, stdin=ask))}
        add_lines(changes, self.git.out("diff-tree", "--stdin", "-r", "-p", "-D", "--unified=0", *DIFF, stdin=ask))
        passed, read = self.warnings, []
        for sha, files in changes.items():
            for f in files:
                # 新しい中身の無い変化（消す・mode だけ・submodule の参照）は見ない
                fresh = f["kind"] != "D" and f["mode"] != b"160000" and f["blob"] != f["old"]
                if fresh and f["blob"] in self.args.accept_unscanned:
                    passed.append("機微情報の検査で中身を見ずに通した（--accept-unscanned）: %s %s blob %s" % (source[sha], shown(f["path"]), f["blob"]))
                    fresh = False
                f["binary"] = fresh and f["count"] == -1
                f["read"] = fresh and not f["binary"]
                read += [f] if f["read"] else []
        self.check_size(read)
        data = self.contents([*source, *(f["blob"] for f in read)])
        given = [{"sha": source[sha], "message": data[sha].split(b"\n\n", 1)[1].decode("latin-1"), "files": [
            {"path": f["path"].decode("latin-1"), "name": shown(f["path"]), "blob": f["blob"], "new": f["kind"] == "A", "binary": f["binary"],
             "data": data[f["blob"]].decode("latin-1") if f["read"] else None,
             "added": None if f["added"] is None else [ln.decode("latin-1") for ln in f["added"]]} for f in files]}
            for sha, files in changes.items()]
        stop = []
        for x in self.scan({"rules": rules, "commits": given}, read, data):
            if x["kind"] == "unreadable" or x["kind"] == "hit" and x["sha"] not in self.args.accept_sensitive:
                stop.append(x)
            else:
                passed.append("機微情報の検査の当たりを通した（%s）: %s %s: %s" % (
                    "--accept-sensitive" if x["kind"] == "hit" else "path_exclude_regex", x["sha"], x["at"], x["why"]))
        for line in passed:
            say("注意: " + line)
        if stop:
            raise Failed(self.sensitive_reason(stop))

    def with_fix(self, side: str, read, *args):
        """設定・規則を読む。origin の版の誤りなら、この道具では送れないので、直し方を理由に足す。"""
        try:
            return read(*args)
        except Failed as e:
            raise Failed("%s\n%s" % (e, ORIGIN_FIX)) if side == "origin" else e

    def rules(self, conf: dict) -> dict:
        """規則は設定と同じ側から、語の file（追跡しない物）は main の作業ツリーから読む。"""
        rules = {**self.with_fix(self.side, self.read_patterns, conf["patterns"]), "terms": []}
        if "local_terms" in conf:
            terms = self.main_file("local_terms", conf["local_terms"])
            if terms.exists():
                rules["terms"] = parse_terms(terms.read_bytes(), conf["local_terms"])
            else:
                self.warnings.append("語の file が無いので、語の照合はしていない: " + conf["local_terms"])
        return rules

    def read_patterns(self, path: str) -> dict:
        local = self.git.cwd / path
        if self.side == "origin":
            code, raw, _ = self.git.run("cat-file", "blob", "%s:%s" % (self.origin, path))
        else:
            code, raw = (0, local.read_bytes()) if local.is_file() else (1, b"")
        if code:
            raise Failed("規則の file %s が無い（%s）" % (path, self.side))
        return parse_patterns(raw, path, self.side)

    def contents(self, shas: list, env: dict | None = None) -> dict:
        """object の中身（byte のまま）。"""
        shas = list(dict.fromkeys(shas))
        out, found, at = self.git.out("cat-file", "--batch", stdin="".join(s + "\n" for s in shas).encode(), env=env), {}, 0
        for sha in shas:
            end = out.index(b"\n", at)
            size = int(out[at:end].split()[2])
            found[sha] = out[end + 1:end + 1 + size]
            at = end + size + 2
        return found

    def check_size(self, files: list) -> None:
        """照合する file の大きさ（commit ごとに数えた合計）が上限を超えたら、読まずに止める。"""
        lines = self.git.line("cat-file", "--batch-check=%(objectname) %(objectsize)",
                              stdin="".join(f["blob"] + "\n" for f in files).encode()).splitlines()
        size = {sha: int(n) for sha, n in (ln.split() for ln in lines)}
        limit = limit_of("SCAN_MB", SCAN_MB)
        if sum(size[f["blob"]] for f in files) > limit * 1e6:
            raise Failed("機微情報の検査で読む file の大きさの合計が %g MB を超える。分けて送る。%s" % (
                limit, self.unscanned_guide(files, lambda f: size[f["blob"]])))

    def unscanned_guide(self, files: list, key) -> str:
        rows = ["- %s blob %s" % (shown(f["path"]), f["blob"]) for f in sorted(files, key=key, reverse=True)[:5]]
        return "中身を自分で確かめた file だけは、--accept-unscanned <blob> --accept-reason '<理由>' で通せる。候補:\n" + "\n".join(rows)

    def scan(self, given: dict, files: list, data: dict) -> list:
        """子の process で照合する（正規表現は途中で止められないので、時間切れは process ごと止める）。"""
        limit = limit_of("SCAN_SEC", SCAN_SEC)
        try:
            code, out, _ = run_bounded([sys.executable, "-I", str(SCANNER)], self.git.cwd, self.git.env, limit,
                                       json.dumps(given, ensure_ascii=False).encode("utf-8"))
        except TimeoutError:
            raise Failed("機微情報の照合が %g 秒で終わらなかった（長い行が原因のことが多いが、候補が原因とは限らない）。%s" % (
                limit, self.unscanned_guide(files, lambda f: max(map(len, data[f["blob"]].split(b"\n")))))) from None
        try:
            got = json.loads(out)
            if code == 0 and got["seen"] == len(given["commits"]):
                return got["found"]
        except (ValueError, KeyError, TypeError):
            pass
        # 子の出力は照合した中身を含みうるので、理由に入れない
        raise Failed("機微情報の照合の process が失敗した（終了コード %d）" % code)

    def sensitive_reason(self, stop: list) -> str:
        """件数と短い次の一手、当たりの全件、作り直しの手順。"""
        hits = list(dict.fromkeys(x["sha"] for x in stop if x["kind"] == "hit"))
        count = sum(x["kind"] == "hit" for x in stop)
        lines = ["機微情報の検査で止まった（当たり %d 件・照合できない物 %d 件）。直す時は、当たりを消した commit に作り直す"
                 "（手順は終わり。直しの commit を足しても、元の commit に残る）。" % (count, len(stop) - count)]
        if hits:
            lines.append("全部の当たりを読んで誤検出と確かめた時だけ: --accept-sensitive %s --accept-reason '<理由>'" % " ".join(hits))
        if any(x["blob"] for x in stop):
            lines.append("照合できない file の中身を確かめた時だけ: --accept-unscanned <blob> --accept-reason '<理由>'")
        for x in stop:
            why = x["why"] if x["kind"] == "hit" else "照合できない（%s）" % x["why"] + ("。blob " + x["blob"] if x["blob"] else "")
            lines.append("- %s %s: %s" % (x["sha"], x["at"], why))
        return "\n".join(lines) + "\n" + self.rebuild_guide(list(dict.fromkeys(x["sha"] for x in stop)))

    # ---- 送る
    def report_range(self) -> None:
        """送り済みの名指しと、送らない commit を出す。"""
        for s in self.names:
            if s not in self.todo:
                say("送り済み: %s %s" % (s, self.subject.get(s, "")))
        rest = sorted(self.others(), key=lambda s: len(self.parents[s]) < 2)    # 注意の付く merge を先に出す
        for s in rest[:LIST_MAX]:
            say("送らない commit: %s %s%s" % (s, self.subject[s], "（merge。重なりを見ていない）" if len(self.parents[s]) > 1 else ""))
        if len(rest) > LIST_MAX:
            say("送らない commit: ほか %d 件" % (len(rest) - LIST_MAX))

    def send(self) -> tuple[str, list]:
        """(status, 送った sha) を返す。送れなければ Failed。"""
        tries, limit = 0, self.args.deadline_minutes
        moved = refused = tip = ""  # 直前の push が、先を越されて拒まれた行・やり直しても変わらない失敗の理由・送った先頭
        while True:
            if not refused and limit * 60 - (time.monotonic() - self.started) < ONE_TRY_SEC:
                raise Failed("残りの時間が 1 回分（%d 分）に足りない（全体の上限 %g 分）。%s" % (ONE_TRY_SEC // 60, limit, moved))
            try:
                self.refresh()
                arrived = bool(refused and self.todo) and self.git.is_ancestor(tip, self.origin)       # 省いた物は、届いた後も todo に残る
            except Failed as e:
                raise Failed("%s\n届いたかを確かめられない: %s" % (refused, e) if refused else str(e)) from None
            if tries == 0:
                self.report_range()
            if arrived or not self.todo:
                return "nothing", []        # 届いたのに応答だけが切れた時も、ここで終わる
            if refused:
                raise Failed(refused)
            if tries >= self.args.max_attempts:
                raise Failed("%d 回試したが、送るたびに origin が先に進んでいた。後で同じ command を打ち直す\n最後の拒否: %s" % (tries, moved))
            tip, new = self.prepare()
            if not new:
                return "nothing", []
            if self.args.dry_run:
                return "dry_run", []
            tries += 1
            ref = "%s:refs/heads/%s" % (tip, self.branch)
            try:
                code, out, err = self.git.run("push", "--porcelain", "--no-follow-tags", "--recurse-submodules=no", "origin", ref,
                                              timeout=PUSH_SEC)
            except Failed as e:         # 時間切れ。届いた後かもしれないので、origin を見てから決める
                refused = str(e)
                continue
            if code == 0:
                self.origin = tip
                return "pushed", new
            moved = moved_line(text(out), ref)
            if moved:
                say("%d 回目は拒まれた。origin を取り直す" % tries)
            else:
                refused = "git push が失敗した: " + tail(text(out) + err)


# ---------------------------------------------------------------- 記録
def read_dropped(path: Path) -> list:
    """前の記録の dropped_shas（読めなければ空）。"""
    try:
        got = json.loads(path.read_text(encoding="utf-8")).get("dropped_shas")
        return [s for s in got if isinstance(s, str) and SHA_RE.fullmatch(s)]
    except (OSError, ValueError, AttributeError, TypeError):
        return []


def write_result(path: Path, data: dict) -> None:
    """書きかけを残さずに置き換える。"""
    tmp = path.with_name("%s.%d.tmp" % (path.name, os.getpid()))
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8", errors="backslashreplace")
        raise_if("during_write")
        for left in (4, 3, 2, 1, 0):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:     # Windows では、読んでいる process があると一時的に置き換えられない
                if not left:
                    raise
                time.sleep(0.2)
    finally:
        tmp.unlink(missing_ok=True)


def result(sender: Sender, status: str, pushed: list, reason: str, before: list) -> dict:
    """結果の記録。before は前の記録で省いた sha（まだ origin に無い物を引き継ぐ）。"""
    args, reason = sender.args, mask(reason)
    if len(reason) > REASON_MAX:
        reason = reason[:REASON_MAX - len(MORE)] + MORE
    keep = [s for s in before if s in sender.parents] if sender.origin else before
    return {"status": status, "candidates": sender.todo, "pushed_shas": pushed,
            "dropped_shas": list(dict.fromkeys(keep + sender.dropped)), "origin_sha": sender.origin, "reason": reason,
            "warnings": sender.warnings, "finished_at": now(),
            "accepted": {"unscanned": args.accept_unscanned, "sensitive": args.accept_sensitive, "reason": args.accept_reason}}


def write_log(common: Path, session: str) -> str:
    path = common / ("push-queue-log-%s-%d.txt" % (session, os.getpid()))
    try:
        path.write_text(now() + "\n" + mask(traceback.format_exc()), encoding="utf-8", errors="backslashreplace")
    except OSError:
        return "log も書けなかった"
    return "log: %s" % path


# ---------------------------------------------------------------- 入口
def number(low: float, exclusive: bool = False):
    def parse(value: str) -> float:
        n = float(value)
        if not math.isfinite(n) or n < low or (exclusive and n == low):
            raise argparse.ArgumentTypeError("範囲の外: " + value)
        return n
    return parse


def count(value: str) -> int:
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("1 以上にする: " + value)
    return n


def full_sha(value: str) -> str:
    if not SHA_RE.fullmatch(value):
        raise argparse.ArgumentTypeError("sha は省略なしの形で書く: " + value)
    return value


def parse_args(argv: list) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="名指しした未 push commit だけを origin の既定の branch へ送る", allow_abbrev=False)
    p.add_argument("--from", dest="src", required=True, metavar="PATH", help="送る commit のある作業ツリー（絶対パス）")
    p.add_argument("--sha", nargs="+", action="extend", default=[], metavar="SHA", help="送る commit（必須）")
    p.add_argument("--session", help="結果の記録の名前に使う session の id（無ければ環境変数 CLAUDE_CODE_SESSION_ID）")
    p.add_argument("--max-attempts", type=count, default=5, help="先を越された時に試す回数（既定 5）")
    p.add_argument("--wait-minutes", type=number(0), default=45, help="順番待ちの上限（既定 45）")
    p.add_argument("--deadline-minutes", type=number(0, True), default=140, help="全体の上限（既定 140）")
    p.add_argument("--dry-run", action="store_true", help="送る直前まで行い、見込みを出す")
    p.add_argument("--accept-sensitive", nargs="+", action="extend", default=[], type=full_sha, metavar="SHA",
                   help="機微情報の検査の当たりを、誤検出と確かめて通す commit")
    p.add_argument("--accept-unscanned", nargs="+", action="extend", default=[], type=full_sha, metavar="BLOB",
                   help="照合できない・終わらない file の blob を、中身を確かめて通す")
    p.add_argument("--accept-reason", default="", metavar="TEXT", help="上の 2 つを付ける理由（付ける時は必須）")
    args = p.parse_args(argv)
    if (args.accept_sensitive or args.accept_unscanned) and not args.accept_reason.strip():
        p.error("--accept-reason に理由を書く")
    return args


def open_sender(args: argparse.Namespace, started: float) -> Sender:
    """起動の前提を確かめる。足りなければ Usage。"""
    if not args.sha:
        raise Usage("送る commit を --sha で名指しする")
    if not os.path.isdir(args.src):
        raise Usage("--from の場所が無い: " + args.src)
    git = Git(Path(args.src).resolve())
    try:
        version = seam("GIT_VERSION") or git.line("version")
    except OSError:
        raise Usage("git を起動できない") from None
    found = re.search(r"(\d+)\.(\d+)", version)
    if not found or (int(found[1]), int(found[2])) < (2, 40):
        raise Usage("git 2.40 以上が要る（今は %s）" % version)
    code, out, err = git.run("rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir")
    if code:
        raise Usage("--from が git の作業ツリーの中でない: " + tail(err))
    top, common = text(out).splitlines()
    git.cwd = Path(top)
    if git.run("remote", "get-url", "origin")[0]:
        raise Usage("origin の remote が無い")
    code, out, _ = git.run("symbolic-ref", "-q", "refs/remotes/origin/HEAD")
    branch = text(out).strip().removeprefix("refs/remotes/origin/")
    if code:
        ref = re.search(r"^ref: refs/heads/(\S+)\tHEAD$", text(git.out("ls-remote", "--symref", "origin", "HEAD", timeout=NET_SEC)), re.MULTILINE)
        if not ref:
            raise Usage("origin の既定の branch が決まらない（git remote set-head origin --auto で決める）")
        branch = ref[1]
    head = git.line("rev-parse", "--verify", "HEAD^{commit}")
    names = []
    for s in args.sha:
        code, out, _ = git.run("rev-parse", "--verify", "--quiet", "--end-of-options", s + "^{commit}")
        full = text(out).strip()
        if code:
            raise Usage("--sha の %s は commit でない" % s)
        if not git.is_ancestor(full, head):
            raise Usage("--sha の %s は、--from の HEAD から辿れる commit でない" % s)
        names.append(full)
    return Sender(git, Path(common).resolve(), branch, head, list(dict.fromkeys(names)), args, started)


def attempt(sender: Sender) -> tuple[str, list, str]:
    """(status, 送った sha, 理由)。"""
    try:
        return *sender.send(), ""
    except Failed as e:
        return "failed", [], str(e)


def tell(reason: str) -> None:
    """失敗の理由を標準エラーに出す。"""
    if reason:
        print(mask(reason), file=sys.stderr, flush=True)


def run(args: argparse.Namespace, session: str, started: float, state: dict) -> int:
    sender = open_sender(args, started)
    state["common"] = sender.common
    path = sender.common / ("push-queue-result-%s.json" % session)
    if args.dry_run:
        status, _, reason = attempt(sender)
        tell(reason)
        print(json.dumps(result(sender, "dry_run", [], reason, read_dropped(path)), ensure_ascii=False), flush=True)     # reason は伏せてある
        return 1 if status == "failed" else 0
    raise_if("before_lock")
    lock = QueueLock(sender.common / "push-queue.lock")
    lock.acquire(session, args.wait_minutes)
    try:
        before = read_dropped(path)
        status, pushed, reason = "failed", [], ""
        try:
            raise_if("after_lock")
            status, pushed, reason = attempt(sender)
            say("結果: %s %s" % (status, " ".join(pushed)))
            tell(reason)
            write_result(path, result(sender, status, pushed, reason, before))
        except Exception as e:
            said = "想定外の例外: " + type(e).__name__ + ("\n" + reason if reason else "")
            try:
                write_result(path, result(sender, status, pushed, said, before))
            except Exception:  # noqa: BLE001 — 記録も書けない時は、前の記録を残して log だけにする
                pass
            raise
        return 1 if status == "failed" else 0
    finally:
        lock.release()


def main(argv: list) -> int:
    started = time.monotonic()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    if sys.version_info < (3, 10):
        print("Python 3.10 以上が要る", file=sys.stderr)
        return 2
    args = parse_args(argv)
    given = args.session if args.session is not None else os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    session = given if SESSION_RE.fullmatch(given) else "_unknown"
    state: dict = {}
    try:
        return run(args, session, started, state)
    except (Usage, Failed) as e:        # Failed がここへ来るのは、送る前の起動の確かめで git が失敗した時だけ
        print(mask(str(e)), file=sys.stderr)
        return 2
    except WaitTimeout as e:
        print(e, file=sys.stderr)
        return 3
    except Exception as e:  # noqa: BLE001 — 例外の文は資格情報や path を含みうるので、log にだけ伏せて書く
        where = write_log(state["common"], session) if "common" in state else "log なし（repo を開く前）"
        print("想定外の例外: %s（%s）" % (type(e).__name__, where), file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
