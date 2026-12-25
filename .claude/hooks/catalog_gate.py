"""catalog_gate.py — ベストプラクティスのカタログの検査を git の pre-commit hook で回す（CR-143）。

設計: .tmp/work/cr143/design.md（rev.20）の 3.1〜3.7。
サブコマンド:
  githook pre-commit --root TOP --main-sha SHA --body-dir B
      検査の本体。入口（git-pre-commit-catalog.sh）が、選んだ commit の版のこの file を一時ディレクトリ B へ書き出して呼ぶ。
      commit される index の変更のパスからカタログの検査を割り当て、index の写しに対して同時に起動する。
      0 で通し、1 で止める（評価できない時も止める）。止めた理由は stderr に [catalog-gate] で始めて出す。
  ensure --root ROOT       入口を common dir の hooks/pre-commit へ写す（0 入れた・入っている／3 利用者に聞く／2 判定できない）
  hook-status --root ROOT  入口が有効かを見る（0 有効／3 無効／2 判定できない）。写す版の commit の短い sha も出す
  hook session-start --root ROOT
      SessionStart の hook から呼ぶ。登録簿のある repo で ensure を行い、無効なら stdout に 1 行知らせる。いつも 0 で終わる。

試験（test_catalog_gate.py）が前提にする呼び出しの形（設計が決めていない部分を試験の側で決めたもの）:
  - timeout_from_env(value): value は環境変数 CATALOG_GATE_TIMEOUT_SEC の値（文字列か None）。秒を float で返す。
  - catalog_paths(index_data): 固定の接頭辞と、検証に通った catalogs[].path の文字列の集まりを返す。
  - assign_checks(paths, index_data, present): {"best_practices", "anthropic", "doc_practices"} の部分集合を返す。
  - symlink_paths(out): mode 120000 の path（str）の集まりを返す。
  - run_git(args, *, stdin=None, timeout, cwd=None): subprocess.CompletedProcess（stdout・stderr は bytes）を返す。
  - run_stage(root, deadline, runner=run_git, *, main_sha=None, body_dir=None): deadline は time.monotonic() の値。
    main_sha は検査の script を書き出す commit、body_dir はその書き出し先。結果は (終了コード, 文) の tuple。
    終了コード 0 が通す結果、それ以外が止める結果で、文に止めた理由の語（「評価できない」「写し」など）を含める。
    runner は runner(args, stdin=..., timeout=..., cwd=root) で呼ぶ。
"""

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

CATALOG_PREFIXES = (
    ".claude/skills/_shared/best-practices/",
    ".claude/skills/_shared/anthropic-principles/",
    ".claude/skills/_shared/anthropic-best-practices.json",
)
TIMEOUT_CAP_SEC = 90
TIMEOUT_DEFAULT_SEC = 40
OUTPUT_LIMIT = 700
PFX = "[catalog-gate] "

INDEX_REL = ".claude/skills/_shared/best-practices/index.json"
AP_DIR_REL = ".claude/skills/_shared/anthropic-principles"
AP_INDEX_REL = AP_DIR_REL + "/index.json"
AGG_REL = ".claude/skills/_shared/anthropic-best-practices.json"
INPUTS = (INDEX_REL, AP_INDEX_REL, AGG_REL)   # 3.4 の「検査に要る入力」（doc_practices は当たったパスそのもの）
GATE_REL = ".claude/hooks/catalog_gate.py"
ENTRY_REL = ".claude/hooks/git-pre-commit-catalog.sh"
ENTRY_NAME = "git-pre-commit-catalog.sh"
MARK = "# catalog-gate pre-commit v1"

SCRIPTS = {
    "best_practices": ".claude/skills/_shared/scripts/best_practices_catalog.py",
    "anthropic": ".claude/skills/_shared/scripts/anthropic_catalog.py",
    "doc_practices": ".claude/skills/architecture-diagram-docs/scripts/check_doc_practices.py",
}
CHECK_ORDER = ("best_practices", "anthropic", "doc_practices")

OK, BAD, ASK = 0, 2, 3


# ---------- 純粋な関数 ----------
def _rel_path_ok(value):
    """best_practices_catalog.py の _rel_path_ok と同じ規則（import しないので U14 で一致を確かめる）。"""
    if not (isinstance(value, str) and value.strip()) or "\\" in value:
        return False
    if value.startswith("/") or re.match(r"[A-Za-z]:", value):
        return False
    return ".." not in PurePosixPath(value).parts


def _hits(path, cat):
    """path が catalog の path（ファイルかディレクトリ）に当たるか。"""
    c = cat.rstrip("/")
    return path == c or path.startswith(c + "/")


def _catalog_entries(index_data):
    """検証に通った (id, path) の list。"""
    if not isinstance(index_data, dict):
        return []
    cats = index_data.get("catalogs")
    if not isinstance(cats, list):
        return []
    out = []
    for c in cats:
        if isinstance(c, dict) and _rel_path_ok(c.get("path")):
            out.append((c.get("id"), c["path"]))
    return out


def _ledger_path(index_data):
    if isinstance(index_data, dict) and _rel_path_ok(index_data.get("ledger")):
        return index_data["ledger"]
    return None


def catalog_paths(index_data):
    """固定の接頭辞と、検証に通った catalogs[].path の集まり。"""
    return set(CATALOG_PREFIXES) | {p for _cid, p in _catalog_entries(index_data)}


def _doc_targets(paths, index_data, present):
    """doc_practices を回す catalogs[].path（当たったパスが present にあるものだけ）。"""
    out = []
    for cid, cat in _catalog_entries(index_data):
        if cid != "doc-practices":
            continue
        if any(_hits(p, cat) and p in present for p in paths) and cat not in out:
            out.append(cat)
    return out


def assign_checks(paths, index_data, present):
    """回す検査の名前の集まり（3.4 の割り当てと「検査に要る入力」）。"""
    cats = catalog_paths(index_data)
    paths = set(paths)
    present = set(present)
    got = set()
    hit_any = any(_hits(p, c) for p in paths for c in cats)
    if hit_any and INDEX_REL in present:
        got.add("best_practices")
    hit_ap = any(_hits(p, AP_DIR_REL) or p == AGG_REL for p in paths)
    if hit_ap and AP_INDEX_REL in present and AGG_REL in present:
        got.add("anthropic")
    if _doc_targets(paths, index_data, present):
        got.add("doc_practices")
    return got


def parse_index_json(raw):
    """index.json の bytes を dict にする（BOM を外す）。読めない・object でない時は None。"""
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError, AttributeError):
        return None
    return data if isinstance(data, dict) else None


def timeout_from_env(value):
    """CATALOG_GATE_TIMEOUT_SEC の値から秒を決める（不正は既定 40、上限 90）。"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return float(TIMEOUT_DEFAULT_SEC)
    if math.isnan(v) or math.isinf(v) or v <= 0:
        return float(TIMEOUT_DEFAULT_SEC)
    return float(min(v, TIMEOUT_CAP_SEC))


def _lf(text):
    return text.replace("\r\n", "\n") if isinstance(text, str) else text


def hook_install_decision(hooks_path_set, existing_text, entry_text):
    """install / keep / conflict / chained / not-chained（3.6）。"""
    existing_text = _lf(existing_text)
    if hooks_path_set:
        # catalog_gate.py を直接呼ぶだけの hook は、入口が渡す引数が無く動かないので chained にしない
        return "chained" if existing_text and ENTRY_NAME in existing_text else "not-chained"
    if existing_text is None:
        return "install"
    if MARK in existing_text:
        return "keep" if existing_text == _lf(entry_text) else "install"
    return "conflict"


def main_head_sha(porcelain):
    """git worktree list --porcelain の最初の項目（main の作業ツリー）の HEAD の sha。無い・40 桁の 0 は None。"""
    text = porcelain.decode("utf-8", "replace") if isinstance(porcelain, bytes) else porcelain
    for line in text.replace("\r\n", "\n").split("\n"):
        if not line.strip():
            break   # 最初の項目の終わり
        if line.startswith("HEAD "):
            sha = line[5:].strip()
            return sha if re.fullmatch(r"[0-9a-f]{40,64}", sha) and set(sha) != {"0"} else None
    return None


def pick_body_sha(candidates):
    """[(名前, sha, catalog_gate.py を持つか), ...] の順に、持つ最初の sha。sha が None・0 の候補は飛ばす。"""
    for _name, sha, has in candidates:
        if not sha or set(sha) == {"0"}:
            continue
        if has:
            return sha
    return None


def git_env(base):
    """base の写しに GIT_OPTIONAL_LOCKS=0 と GIT_LITERAL_PATHSPECS=1 を足す（GIT_INDEX_FILE などは残す）。"""
    env = dict(base)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_LITERAL_PATHSPECS"] = "1"
    return env


def symlink_paths(out):
    """git ls-files -s -z の出力から mode 120000 の path を返す。"""
    got = set()
    for rec in out.split(b"\0"):
        if not rec:
            continue
        meta, sep, path = rec.partition(b"\t")
        if sep and meta.split(b" ", 1)[0] == b"120000":
            got.add(path.decode("utf-8", "replace"))
    return got


def _mask_forms(tmp):
    forms = set()
    for p in (tmp, os.path.realpath(tmp)):
        forms.add(p.replace("\\", "/"))
        forms.add(p.replace("/", "\\"))
    return sorted((f for f in forms if f), key=len, reverse=True)


def format_output(stdout, stderr, tmp):
    """検査の出力を空行を除いて ' / ' でつなぎ、写しのパスを <写し> に置き換えて 700 字で切る。"""
    text = (stdout or b"").decode("utf-8", "replace") + "\n" + (stderr or b"").decode("utf-8", "replace")
    if tmp:
        for f in _mask_forms(str(tmp)):
            text = text.replace(f, "<写し>")
    lines = [ln.strip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return " / ".join(ln for ln in lines if ln)[:OUTPUT_LIMIT]


# ---------- git ----------
def run_git(args, *, stdin=None, timeout, cwd=None):
    """git を起動する（環境は git_env）。bytes の CompletedProcess を返す。"""
    return subprocess.run(["git", *args], cwd=cwd, env=git_env(os.environ), input=stdin,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)


class _NotEvaluable(Exception):
    pass


def _check_command(name, cat=None):
    if name == "best_practices":
        return f"python {SCRIPTS[name]} check --root ."
    if name == "anthropic":
        return f"python {SCRIPTS[name]} {AP_DIR_REL} --check {AGG_REL}"
    return f"python {SCRIPTS[name]} check {cat}"


def _not_evaluable_msg(reason, commands=()):
    nxt = "負荷が下がってから commit をやり直す"
    if commands:
        nxt += "か、" + "・".join(f"`{c}`" for c in commands) + " を手で実行して結果を確かめる"
    return f"{PFX}カタログの検査を評価できないので止めた（{reason}）。次の操作: {nxt}"


def _index_changed_msg():
    return (f"{PFX}検査の間に commit される index が変わった（別の操作が add した）ので、カタログの検査を評価できない。止めた。"
            "次の操作: 別の session の add が混ざった可能性がある。`git diff --cached --name-only` で自分が stage した物だけかを"
            "確かめ、他の物が混ざっていれば、その持ち主の session に確かめてから commit をやり直す"
            "（他の session の変更を自分の commit に混ぜない）")


def run_stage(root, deadline, runner=run_git, *, main_sha=None, body_dir=None):
    """検査の本体（3.3）。(終了コード, 文) を返す。"""
    root = str(root)

    def git(args, stdin=None):
        left = deadline - time.monotonic()
        if left <= 0:
            raise _NotEvaluable(f"git {args[0]} の前に時間切れ")
        try:
            p = runner(list(args), stdin=stdin, timeout=left, cwd=root)
        except subprocess.TimeoutExpired:
            raise _NotEvaluable(f"git {args[0]} が時間切れ")
        except OSError as e:
            raise _NotEvaluable(f"git {args[0]} を起動できない（{type(e).__name__}）")
        if p.returncode != 0:
            raise _NotEvaluable(f"git {args[0]} が失敗（終了コード {p.returncode}）")
        return p.stdout or b""

    def zsplit(out):
        return [x.decode("utf-8", "replace") for x in out.split(b"\0") if x]

    def fingerprint_raw():
        return git(["ls-files", "-s", "-z"])

    def stage_entries(raw):
        """ls-files -s -z の出力を {path: mode} にする。"""
        got = {}
        for rec in raw.split(b"\0"):
            meta, sep, path = rec.partition(b"\t")
            if sep:
                got[path.decode("utf-8", "replace")] = meta.split(b" ", 1)[0].decode("ascii", "replace")
        return got

    def cat_batch(names):
        """git cat-file --batch で複数の object を 1 回の起動で読む。{名前: bytes か None（無い）}。"""
        out = git(["cat-file", "--batch"], stdin="".join(n + "\n" for n in names).encode("utf-8"))
        got, pos = {}, 0
        for n in names:
            nl = out.find(b"\n", pos)
            if nl < 0:
                raise _NotEvaluable("git cat-file の出力が読めない")
            header = out[pos:nl].split(b" ")
            pos = nl + 1
            if len(header) == 3 and header[2].isdigit():
                size = int(header[2])
                got[n] = out[pos:pos + size]
                pos += size + 1
            else:
                got[n] = None
        return got

    commands = []  # 例外の時にも次の操作の文を作れるよう、try の前で決める
    try:
        # 1b. 指紋 F1（変更のパスを読む前）。git の起動を減らすため、index の中身（パスと mode）もこの出力から読む
        #     （1 回の git の起動が遅い端末で、時間の予算の多くを git の起動で使わないため）
        f1_raw = fingerprint_raw()
        f1 = hashlib.sha256(f1_raw).hexdigest()
        staged = stage_entries(f1_raw)
        # 1. 検査に要る入力が index にも作業ツリーにも無い repo では何もしない
        present = {p for p in INPUTS if p in staged or os.path.isfile(os.path.join(root, p))}
        if not present:
            return 0, ""
        # 2. commit される index の変更のパス
        paths = set(zsplit(git(["diff", "--cached", "--name-only", "-z", "--no-renames"])))
        # 3. index.json を index から読む。検査の script も同じ起動で main_sha から読んでおく
        wanted = ([":" + INDEX_REL] if INDEX_REL in staged else []) + \
                 ([f"{main_sha}:{rel}" for rel in SCRIPTS.values()] if main_sha else [])
        blobs = cat_batch(wanted) if wanted else {}
        raw_index = blobs.get(":" + INDEX_REL)
        index_data = parse_index_json(raw_index) if raw_index is not None else None
        # doc_practices の「当たったパスそのもの」の有無
        doc_cands = sorted({p for p in paths for cid, c in _catalog_entries(index_data)
                            if cid == "doc-practices" and _hits(p, c)})
        present |= {p for p in doc_cands if p in staged or os.path.isfile(os.path.join(root, p))}
        # 4. 割り当て
        checks = assign_checks(paths, index_data, present)
        if not checks:
            if hashlib.sha256(fingerprint_raw()).hexdigest() != f1:
                return 1, _index_changed_msg()
            return 0, ""
        for name in CHECK_ORDER:
            if name == "doc_practices" and name in checks:
                commands += [_check_command(name, c) for c in _doc_targets(paths, index_data, present)]
            elif name in checks:
                commands.append(_check_command(name))
        if not main_sha or not body_dir:
            raise _NotEvaluable("検査の script を読む commit が渡されていない")
        # 5. 写す path（固定の接頭辞・ledger・catalogs[].path）と symlink の確かめ
        copy = [p.rstrip("/") for p in CATALOG_PREFIXES]
        ledger = _ledger_path(index_data)
        if ledger:
            copy.append(ledger)
        copy += [c.rstrip("/") for _cid, c in _catalog_entries(index_data)]
        copy = list(dict.fromkeys(copy))
        # 写す path の index の項目（F1 の出力から選ぶ。git ls-files -s -z -- <写す path> と同じ集まり）
        to_copy = sorted(p for p in staged if any(_hits(p, c) for c in copy))
        links = sorted(symlink_paths(f1_raw) & set(to_copy))
        if links:
            raise _NotEvaluable("symlink のカタログは評価できない: " + ", ".join(links))
        tmp = tempfile.mkdtemp(prefix="catalog-gate-")
        procs = []
        try:
            names = b"".join(p.encode("utf-8") + b"\0" for p in to_copy)
            if names:
                try:
                    git(["checkout-index", "-z", "--stdin", "--prefix=" + tmp.replace("\\", "/") + "/"], stdin=names)
                except _NotEvaluable as e:
                    raise _NotEvaluable(f"写しの作成に失敗: {e}")
            # 6. 検査の script を main_sha から書き出して同時に起動する
            jobs = []
            for name in CHECK_ORDER:
                if name not in checks:
                    continue
                rel = SCRIPTS[name]
                data = blobs.get(f"{main_sha}:{rel}")
                if data is None:
                    raise _NotEvaluable(f"検査の script {rel} が commit {main_sha[:12]} に無い")
                script = os.path.join(str(body_dir), os.path.basename(rel))
                with open(script, "wb") as f:
                    f.write(data)
                if name == "best_practices":
                    jobs.append((name, None, [sys.executable, "-S", script, "check", "--root", tmp]))
                elif name == "anthropic":
                    jobs.append((name, None, [sys.executable, "-S", script, os.path.join(tmp, AP_DIR_REL),
                                              "--check", os.path.join(tmp, AGG_REL)]))
                else:
                    for cat in _doc_targets(paths, index_data, present):
                        jobs.append((name, cat, [sys.executable, "-S", script, "check", os.path.join(tmp, cat)]))
            env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
            for name, cat, argv in jobs:
                out, err = tempfile.TemporaryFile(), tempfile.TemporaryFile()
                try:
                    p = subprocess.Popen(argv, stdout=out, stderr=err, stdin=subprocess.DEVNULL, cwd=tmp, env=env)
                except OSError as e:
                    out.close()
                    err.close()
                    raise _NotEvaluable(f"{name} を起動できない（{type(e).__name__}）")
                procs.append([name, cat, p, out, err, None])
            for rec in procs:
                p = rec[2]
                try:
                    rec[5] = p.wait(timeout=max(0.0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
                    rec[5] = "timeout"
            failed, broken = [], []
            for name, cat, _p, out, err, code in procs:
                out.seek(0)
                err.seek(0)
                text = format_output(out.read(), err.read(), tmp)
                cmd = _check_command(name, cat)
                if code == 0:
                    continue
                if code in (1, 2):
                    failed.append(f"{PFX}カタログの検査（{name}）が通らない: {text}。"
                                  f"次の操作: `{cmd}` を手で実行して直し、stage し直して commit する")
                elif code == "timeout":
                    broken.append(f"{name} が時間切れ")
                else:
                    broken.append(f"{name} が終了コード {code} で終わった: {text}")
        finally:
            for rec in procs:
                p = rec[2]
                if p.poll() is None:
                    p.kill()
                    p.wait()
                rec[3].close()
                rec[4].close()
            shutil.rmtree(tmp, ignore_errors=True)
        # 検査が評価できない時は、指紋を取り直すまでもなく止める（時間切れの後は git を呼ぶ時間も残っていない）
        if broken:
            return 1, "\n".join([_not_evaluable_msg("・".join(broken), commands)] + failed)
        # 8. 結果を決める前に指紋を取り直す
        if hashlib.sha256(fingerprint_raw()).hexdigest() != f1:
            return 1, _index_changed_msg()
        if failed:
            return 1, "\n".join(failed)
        return 0, ""
    except _NotEvaluable as e:
        return 1, _not_evaluable_msg(str(e), commands)


# ---------- githook pre-commit ----------
def cmd_githook(args):
    try:
        if not args.root:
            sys.stderr.write(_not_evaluable_msg("--root が無い") + "\n")
            return 1
        deadline = time.monotonic() + timeout_from_env(os.environ.get("CATALOG_GATE_TIMEOUT_SEC"))
        code, msg = run_stage(args.root, deadline, main_sha=args.main_sha, body_dir=args.body_dir)
        if code != 0:
            sys.stderr.write((msg or _not_evaluable_msg("理由の分からない停止")) + "\n")
            return 1
        return 0
    except Exception as e:   # 本体の予期しない例外も止める（A4）
        sys.stderr.write(_not_evaluable_msg(f"本体の予期しない例外 {type(e).__name__}: {e}") + "\n")
        return 1


# ---------- ensure・hook-status・session-start ----------
class _GitError(Exception):
    pass


def _git_plain(root, args, check=True):
    """ensure・hook-status 用の git（stdout は bytes）。"""
    try:
        p = subprocess.run(["git", *args], cwd=str(root), env=git_env(os.environ),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        raise _GitError(f"git を起動できない（{type(e).__name__}）")
    if check and p.returncode != 0:
        raise _GitError(f"git {args[0]} が失敗（終了コード {p.returncode}）")
    return p.stdout, p.returncode


def _common_dir(root):
    if not os.path.isdir(str(root)):
        return None
    try:
        out, rc = _git_plain(root, ["rev-parse", "--path-format=absolute", "--git-common-dir"], check=False)
    except _GitError:
        return None
    s = out.decode("utf-8", "replace").strip()
    return Path(s) if rc == 0 and s else None


def _has_gate(root, sha):
    _out, rc = _git_plain(root, ["cat-file", "-e", f"{sha}:{GATE_REL}"], check=False)
    return rc == 0


def _select_body(root):
    """3.2 の 2 と同じ順（main の作業ツリーの HEAD → refs/heads/main → refs/heads/master）で選んだ sha。"""
    porcelain, _rc = _git_plain(root, ["worktree", "list", "--porcelain"])
    cands = [("HEAD", main_head_sha(porcelain))]
    for ref in ("refs/heads/main", "refs/heads/master"):
        out, rc = _git_plain(root, ["rev-parse", "--verify", "-q", ref + "^{commit}"], check=False)
        s = out.decode("utf-8", "replace").strip()
        cands.append((ref, s if rc == 0 and s else None))
    full = [(n, s, bool(s) and set(s) != {"0"} and _has_gate(root, s)) for n, s in cands]
    return pick_body_sha(full)


def _hooks_state(root):
    """(状態, 理由, 書く先, 入口の本文 bytes, 選んだ sha)。状態は install / keep / conflict / chained / not-chained / no-entry。"""
    cd = _common_dir(root)
    if cd is None:
        raise _GitError("git の repo でない、または git が失敗した")
    mroot = cd.parent
    sha = _select_body(root)
    entry = None
    if sha:
        out, rc = _git_plain(root, ["show", f"{sha}:{ENTRY_REL}"], check=False)
        if rc == 0:
            entry = out.replace(b"\r\n", b"\n")
    entry_text = entry.decode("utf-8", "replace") if entry is not None else None
    hp_out, rc = _git_plain(root, ["config", "--get", "core.hooksPath"], check=False)
    hp = hp_out.decode("utf-8", "replace").strip()
    if rc == 0 and hp:
        hdir = Path(hp) if os.path.isabs(hp) else mroot / hp
        target = hdir / "pre-commit"
        existing = target.read_bytes().decode("utf-8", "replace") if target.is_file() else None
        st = hook_install_decision(True, existing, entry_text or "")
        why = "" if st == "chained" else f"core.hooksPath の pre-commit が {ENTRY_NAME} を呼んでいない"
        return st, why, target, entry, sha
    target = cd / "hooks" / "pre-commit"
    existing = target.read_bytes().decode("utf-8", "replace") if target.is_file() else None
    if entry is None:
        where = "main の作業ツリーの HEAD・main・master の branch" if not sha else f"commit {sha[:12]}"
        return "no-entry", f"{where} に入口 {ENTRY_REL} が無い", target, None, sha
    st = hook_install_decision(False, existing, entry_text)
    why = {"conflict": "別の pre-commit がある（上書きしない）", "install": "pre-commit が入っていないか古い"}.get(st, "")
    return st, why, target, entry, sha


def _atomic_write_bytes(path, data, mode=0o755):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _every_place_calls_entry(root):
    """git の設定（core.hooksPath・作業ツリーごとの設定）で決まる pre-commit の置き場の全部が、入口を呼ぶか。
    空の値・相対の値・作業ツリーごとの設定では、_hooks_state が見た所と git が使う所が違うので、「有効」と答える前に確かめる。
    root も聞くのは、手で動かした作業ツリーが git の一覧に古いパスで残るため。
    限界: 入口の名前がコメントにあるだけの hook・実行の権限の無い hook は呼ぶとみなす。includeIf で別の作業ツリーにだけ入る設定と、
    submodule に足した作業ツリーから見た submodule の本体は見ない。設定があり作業ツリーが多く端末が重い時は、SessionStart の
    上限（30 秒）を超えて知らせが出ないことがある。"""
    _out, rc = _git_plain(root, ["config", "--get-regexp", r"^(core\.hookspath|extensions\.worktreeconfig)$"], check=False)
    if rc == 1:
        return True
    if rc != 0:
        raise _GitError(f"git config が失敗（終了コード {rc}）")
    listed = _git_plain(root, ["worktree", "list", "--porcelain"])[0].decode("utf-8", "replace").splitlines()
    dirs = [ln[len("worktree "):] for ln in listed if ln.startswith("worktree ")]

    def place(cwd):
        out, _rc = _git_plain(cwd, ["rev-parse", "--path-format=absolute", "--git-path", "hooks/pre-commit"])
        return out.decode("utf-8", "replace").strip()

    with ThreadPoolExecutor(8) as pool:   # 重い端末では git の起動に 1 秒ほどかかるので、同時に聞く
        places = {Path(p) for p in pool.map(place, [root] + [d for d in dirs if os.path.isdir(d)])}
    texts = [p.read_bytes().decode("utf-8", "replace") if p.is_file() else None for p in places]
    return all(hook_install_decision(True, t, "") == "chained" for t in texts)


_PLACE_WHY = f"git の設定で決まる hook の置き場の一部で、pre-commit が {ENTRY_NAME} を呼んでいない"


def ensure_core(root):
    """(code, 文)。"""
    try:
        st, why, target, entry, sha = _hooks_state(root)
    except (_GitError, OSError) as e:
        return BAD, f"git の pre-commit hook の状態を判定できない（{e}）"
    ver = f"（入口の版: {sha[:12]}）" if sha else ""
    if st == "install":
        _atomic_write_bytes(target, entry)
    if st in ("install", "keep", "chained"):
        try:
            if _every_place_calls_entry(root):
                return OK, f"git の pre-commit hook {'を入れた' if st == 'install' else 'は有効'}{ver}"
        except (_GitError, OSError) as e:
            return BAD, f"git の pre-commit hook の状態を判定できない（{e}）"
        why = _PLACE_WHY
    return ASK, f"git の pre-commit hook が無効: {why}{ver}"


def hook_status_core(root):
    try:
        st, why, _target, _entry, sha = _hooks_state(root)
        if st in ("keep", "chained") and not _every_place_calls_entry(root):
            st, why = "not-chained", _PLACE_WHY
    except (_GitError, OSError) as e:
        return BAD, f"git の pre-commit hook の状態を判定できない（{e}）"
    ver = f"入口の版: {sha[:12]}" if sha else "入口の版: なし"
    if st in ("keep", "chained"):
        return OK, f"git の pre-commit hook は有効（{ver}）"
    if st == "install":
        return ASK, f"git の pre-commit hook が無効: {why}（ensure で {ver} を写す）"
    return ASK, f"git の pre-commit hook が無効: {why}（{ver}）"


def _has_registry(root):
    return os.path.isfile(os.path.join(str(root), INDEX_REL)) or os.path.isdir(os.path.join(str(root), AP_DIR_REL))


def cmd_ensure(args):
    try:
        code, msg = ensure_core(args.root or ".")
    except Exception as e:
        sys.stderr.write(f"{PFX}ensure が想定外の例外で終わった（{type(e).__name__}）\n")
        return BAD
    (sys.stdout if code == OK else sys.stderr).write(PFX + msg + "\n")
    return code


def cmd_hook_status(args):
    try:
        code, msg = hook_status_core(args.root or ".")
    except Exception as e:
        sys.stderr.write(f"{PFX}hook-status が想定外の例外で終わった（{type(e).__name__}）\n")
        return BAD
    sys.stdout.write(PFX + msg + "\n")
    return code


def cmd_session_start(args):
    try:
        root = args.root or "."
        if not _has_registry(root):
            return 0
        code, msg = ensure_core(root)
        if code != OK:
            reason = msg.split("無効: ", 1)[1] if "無効: " in msg else msg
            sys.stdout.write(f"{PFX}git の pre-commit hook が無効: {reason}。カタログの検査が commit の前に回らない\n")
    except Exception as e:
        sys.stdout.write(f"{PFX}git の pre-commit hook を確かめられない（{type(e).__name__}）。"
                         "カタログの検査が commit の前に回らないことがある\n")
    return 0


def build_parser():
    ap = argparse.ArgumentParser(prog="catalog_gate.py")
    sub = ap.add_subparsers(dest="cmd")
    pg = sub.add_parser("githook")
    pg.add_argument("event", choices=["pre-commit"])
    pg.add_argument("--root")
    pg.add_argument("--main-sha")
    pg.add_argument("--body-dir")
    for name in ("ensure", "hook-status"):
        sub.add_parser(name).add_argument("--root")
    ph = sub.add_parser("hook")
    ph.add_argument("event", choices=["session-start"])
    ph.add_argument("--root")
    return ap


def main(argv=None):
    try:
        args = build_parser().parse_args(argv)
    except SystemExit:
        if argv is None and sys.argv[1:2] == ["githook"]:
            sys.stderr.write(_not_evaluable_msg("引数が読めない") + "\n")
            return 1
        raise
    if args.cmd == "githook":
        return cmd_githook(args)
    if args.cmd == "ensure":
        return cmd_ensure(args)
    if args.cmd == "hook-status":
        return cmd_hook_status(args)
    if args.cmd == "hook":
        return cmd_session_start(args)
    build_parser().print_help(sys.stderr)
    return BAD


if __name__ == "__main__":
    sys.exit(main())
