"""確定する内容（git の index か commit）から gate の判定の材料を取り出す（CR-91）。

skill_review_gate.py の `--skills` `--source` と `--githooks-status` が使う。標準ライブラリだけ。
- git の失敗・時間切れ・読み残し・想定外の出力は Unevaluable（gate は exit 3）。空の結果ともみなさず、作業ツリーへも逃げない。
- 書くのは OS の一時ディレクトリ（`skill-review-githook-*`）だけ。呼び出し元が消す。
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
import skill_review_scope as scope  # noqa: E402

SKILLS_REL = ".claude/skills"
HISTORY_REL = ".claude/review-history/skill-review"
LEDGER_REL = HISTORY_REL + "/baseline-unreviewed.json"
SHARED_EXPORTS = (SKILLS_REL + "/review-skill/criteria/", SKILLS_REL + "/_shared/anthropic-principles/",
                  SKILLS_REL + "/_shared/anthropic-best-practices.json", LEDGER_REL)
HOOK_ENTRIES = (".githooks/pre-commit", ".githooks/pre-push")
HOOK_BODIES = (SKILLS_REL + "/review-skill/scripts/skill_review_githook.py",
               SKILLS_REL + "/review-skill/scripts/skill_review_scope.py",
               SKILLS_REL + "/review-skill/scripts/skill_review_source.py",
               SKILLS_REL + "/review-skill/scripts/skill_review_gate.py",
               SKILLS_REL + "/review-skill/scripts/skill_review_lib.py",
               SKILLS_REL + "/_shared/scripts/anthropic_catalog.py")  # .githooks/pre-commit が HEAD から書き出す 6 ファイル
TMP_PREFIX = "skill-review-githook-"
EMPTY_BLOB = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
MAX_REL = 180
MAX_ABS = 250
MAX_FILES = 2000
MAX_BLOB = 5 * 1024 * 1024
GIT_TIMEOUT = 60
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(1, 10)} | {"LPT%d" % i for i in range(1, 10)}


class Unevaluable(Exception):
    """判定の材料を取り出せない（exit 3）。"""


class InputError(Exception):
    """引数の誤り（exit 2）。"""


def _git(root, *args, input_bytes=None, ok=(0,)):
    git = shutil.which("git")
    if not git:
        raise Unevaluable("git が見つからない")
    try:
        r = subprocess.run([git] + list(args), cwd=str(root), input=input_bytes, capture_output=True, timeout=GIT_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise Unevaluable("git %s が時間切れ" % args[0])
    except OSError as e:
        raise Unevaluable("git を起動できない: %s" % type(e).__name__)
    if r.returncode not in ok:
        raise Unevaluable("git %s が終了コード %d で終わった" % (args[0], r.returncode))
    return r.returncode, r.stdout


def parse_skills(value):
    """`--skills` の値 → 名前の集合か "*"。誤りは InputError。"""
    if value is None:
        raise InputError("--skills が無い")
    parts = [p.strip() for p in value.split(",") if p.strip()]
    if "*" in parts:
        if len(parts) != 1:
            raise InputError("--skills に * と名前を混ぜた")
        return "*"
    for p in parts:
        if not scope.NAME_RE.match(p):
            raise InputError("skill 名が不正: %r" % p)
    return set(parts)


def check_rev_value(value):
    if value is None or value == "":
        raise InputError("rev が空")
    if value.startswith("-"):
        raise InputError("rev が - で始まる")
    return value


def resolve_commit(root, rev):
    code, out = _git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", rev, ok=(0, 1, 128))
    sha = out.decode("ascii", "replace").strip()
    if code != 0 or not sha:
        raise InputError("commit を指さない rev: %s" % rev)
    code, out = _git(root, "cat-file", "-t", sha, ok=(0, 1, 128))
    kind = out.decode("ascii", "replace").strip() if code == 0 else ""
    if kind == "tag":  # 注釈付きタグは commit に剥がす（pre-push はタグのオブジェクトの sha を渡す）
        code, out = _git(root, "rev-parse", "--verify", "--quiet", sha + "^{commit}", ok=(0, 1, 128))
        sha = out.decode("ascii", "replace").strip()
        if code != 0 or not sha:
            raise InputError("commit を指さないタグ: %s" % rev)
        return sha
    if kind != "commit":
        raise InputError("commit を指さない rev: %s" % rev)
    return sha


def _entries(root, source):
    """[(mode, sha, path)]。source は "INDEX" か commit の sha。"""
    if source == "INDEX":
        _, out = _git(root, "ls-files", "-s", "-z")
        rows = []
        for raw in out.split(b"\0"):
            if not raw:
                continue
            meta, _, path = raw.partition(b"\t")
            mode, sha, stage = meta.decode("ascii", "replace").split(" ")
            if stage != "0":
                raise Unevaluable("index に衝突の項目がある")
            rows.append((mode, sha, path.decode("utf-8", "surrogateescape")))
        return _drop_intent_to_add(root, rows)
    _, out = _git(root, "ls-tree", "-r", "-z", "--end-of-options", source)
    rows = []
    for raw in out.split(b"\0"):
        if not raw:
            continue
        meta, _, path = raw.partition(b"\t")
        mode, _kind, sha = meta.decode("ascii", "replace").split(" ")
        rows.append((mode, sha, path.decode("utf-8", "surrogateescape")))
    return rows


def _drop_intent_to_add(root, rows):
    cands = [r for r in rows if r[1] == EMPTY_BLOB]
    if not cands:
        return rows
    code, _ = _git(root, "rev-parse", "--verify", "--quiet", "HEAD", ok=(0, 1))
    staged = set()
    if code == 0:
        _, out = _git(root, "diff", "--cached", "--name-only", "-z", "--no-renames", "HEAD")
        staged = {p.decode("utf-8", "surrogateescape") for p in out.split(b"\0") if p}
        _, out = _git(root, "ls-tree", "-r", "-z", "--name-only", "HEAD")
        in_head = {p.decode("utf-8", "surrogateescape") for p in out.split(b"\0") if p}
    else:
        # HEAD の無い時は intent-to-add を見分ける比較の相手が無いので、空の blob も commit される内容として扱う（止める側。既知の限界）
        return rows
    return [r for r in rows if not (r[1] == EMPTY_BLOB and r[2] not in in_head and r[2] not in staged)]


def _wanted(path, names):
    if any(path == p.rstrip("/") or path.startswith(p) for p in SHARED_EXPORTS):
        return True
    for prefix in (SKILLS_REL + "/", HISTORY_REL + "/"):
        if path.startswith(prefix):
            rest = path[len(prefix):]
            name, sep, _ = rest.partition("/")
            if not sep or name.startswith("_"):
                return False
            return names == "*" or name in names
    return False


def _check_rel(rel):
    if len(rel) > MAX_REL:
        raise Unevaluable("パスが長すぎる（%d 文字）" % len(rel))
    if rel.startswith("/") or "\\" in rel or ":" in rel:
        raise Unevaluable("書き出せないパスの形")
    for part in rel.split("/"):
        if part in ("", ".", ".."):
            raise Unevaluable("書き出せないパスの要素")
        if part.split(".")[0].upper() in _RESERVED:
            raise Unevaluable("Windows の予約名を含むパス")


def export(root, source, names):
    """必要な blob を一時ディレクトリに書き出し、そのパスを返す。呼び出し元が shutil.rmtree する。"""
    rows = [r for r in _entries(root, source) if r[0] not in ("120000", "160000") and _wanted(r[2], names)]
    if len(rows) > MAX_FILES:
        raise Unevaluable("ファイルが多すぎる（%d）" % len(rows))
    seen = {}
    for _, _, rel in rows:
        _check_rel(rel)
        low = rel.lower()
        if low in seen and seen[low] != rel:
            raise Unevaluable("大文字小文字だけ違うパスがある")
        seen[low] = rel
    tmp = tempfile.mkdtemp(prefix=TMP_PREFIX)
    try:
        base = os.path.realpath(tmp)
        if rows:
            _, out = _git(root, "cat-file", "--batch", input_bytes=("\n".join(r[1] for r in rows) + "\n").encode("ascii"))
            pos = 0
            for _, sha, rel in rows:
                nl = out.find(b"\n", pos)
                if nl < 0:
                    raise Unevaluable("cat-file の出力が足りない")
                header = out[pos:nl].decode("ascii", "replace").split(" ")
                if len(header) != 3 or header[0] != sha or header[1] != "blob":
                    raise Unevaluable("cat-file が blob を返さない（%s）" % " ".join(header[1:2]))
                size = int(header[2])
                if size > MAX_BLOB:
                    raise Unevaluable("blob が大きすぎる")
                data = out[nl + 1:nl + 1 + size]
                if len(data) != size:
                    raise Unevaluable("cat-file の出力が足りない")
                pos = nl + 1 + size + 1
                dest = os.path.realpath(os.path.join(base, *rel.split("/")))
                if not dest.startswith(base + os.sep) or len(dest) > MAX_ABS:
                    raise Unevaluable("書き出し先が一時ディレクトリの外か、長すぎる")
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as f:
                    f.write(data)
        return tmp
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def githooks_status(root):
    """0 = 有効、1 = 無効、3 = 判定できない。"""
    root = Path(root)
    if not (root / ".git").exists() or not shutil.which("git"):
        return 3
    try:
        code, out = _git(root, "config", "--get", "core.hooksPath", ok=(0, 1))
        if code != 0 or out.decode("utf-8", "replace").strip() != ".githooks":
            return 1
        code, _ = _git(root, "rev-parse", "--verify", "--quiet", "HEAD", ok=(0, 1))
        if code != 0:
            return 3
        _, out = _git(root, "ls-tree", "HEAD", "--", *HOOK_ENTRIES, *HOOK_BODIES)
        modes = {}
        for line in out.decode("utf-8", "replace").splitlines():
            meta, _, path = line.partition("\t")
            modes[path] = meta.split(" ")[0]
        if any(modes.get(p) != "100755" for p in HOOK_ENTRIES) or any(p not in modes for p in HOOK_BODIES):
            return 1
        code, _ = _git(root, "diff", "--quiet", "HEAD", "--", *HOOK_ENTRIES, ok=(0, 1))
        if code != 0:
            return 1
        if os.name != "nt" and not all(os.access(str(root / p), os.X_OK) for p in HOOK_ENTRIES):
            return 1
        return 0
    except Unevaluable:
        return 3


_TMP_IN_TEXT = re.compile(r"[^\s'\"]*" + re.escape(TMP_PREFIX) + r"[^\s'\"]*")


def hide_tmp(text, tmp):
    """一時ディレクトリのパス（短い形・長い形・区切りが / や 2 重の \\ の形）を <tmp> に置き換える。"""
    if tmp:
        for form in {tmp, os.path.realpath(tmp)}:
            for f in (form, form.replace("\\", "/"), form.replace("\\", "\\\\")):
                text = text.replace(f, "<tmp>")
    return _TMP_IN_TEXT.sub("<tmp>", text)
