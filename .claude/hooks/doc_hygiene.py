#!/usr/bin/env python3
"""doc_hygiene.py — 文書の読み手の分類（人向けは HTML、エージェント向けは md か JSON）と、古い文書の残りを検査する。

検査（課題 CR-111。設計は .tmp/work/cr-111/design.md 第 7 版）:
  H-1 分類の外の文書: .claude/doc-audience.json の rules に当たらない、または formats に無い拡張子の文書。
  H-2 退避用のディレクトリ: archive・old・backup・退避 などの名前のディレクトリ（消した物は git の履歴から読む）。
  H-3 消した・移した path への参照: この変更で消した path（と、空になったディレクトリ）を指す参照が残っている。
      --all では代わりに、実在しない path への参照を REPORT として出す（終了コードに数えない）。
  H-4 どこからも参照されない文書: orphan_scope の .md で、他のファイルのどこからも参照されない物。

使い方:
  python doc_hygiene.py check (--staged | --worktree | --all) [--base REV] [--root R] [--config C]
    --staged   index（commit される状態）と基準（既定 HEAD）の差分で見る。H-1・H-2 は足すファイルだけ、
               H-4 はこの変更で孤立した物だけ（既存の違反で無関係な変更を止めない）。
    --worktree 作業ツリーと基準の差分で見る（git commit -a 用）。
    --all      追跡中の全部を見る（課題を終えた時と引継ぎの前）。
    --base     差分の基準。既定 HEAD。無い時（最初の commit）は空の木。
終了コード: 0 違反なし、1 違反あり、2 入力の誤り（設定・git でない）、3 想定外の例外。
読むだけで、ファイルも index も書かない（GIT_OPTIONAL_LOCKS=0 と diff.autoRefreshIndex=false で、index の stat の更新も index.lock も行わない）。
出力に出すのはリポジトリ相対の path・行番号・規則の ID だけ（絶対パスや行の中身は出さない）。
試験用の継ぎ目（本番では設定しない）: DOC_HYGIENE_TEST_RAISE=1 で想定外の例外（exit 3）、=exit1 で何も出さずに exit 1 で終わる
（hook が「違反の行の無い exit 1」を評価できないと扱うかの試験用）。
Python 3.8 以上・標準ライブラリだけ。
"""
import argparse
import json
import os
import posixpath
import re
import subprocess
import sys

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
AUDIENCES = {"human", "ai", "exempt"}
SEP_RE = re.compile(r"[^\s`'\"()\[\]|,;:=→<>{}、。，：・（）〈〉「」『』【】]+")
REV_BEFORE_RE = re.compile(r"[0-9A-Za-z_^~.@/-]+:$")
EXT_CUT_RE = re.compile(r"^(.*?\.(?:md|html|json|py|sh))(?=[^\x00-\x7f])")
EXT_END_RE = re.compile(r"\.[A-Za-z0-9]+$")
REPORT_PREFIX = ("docs/", "workflows/", "issue/", ".claude/")
CTRL_RE = re.compile("[\u0000-\u001f\u007f-\u009f\u2028\u2029\u202a-\u202e\u2066-\u2069]")
MSG_H1 = "VIOLATION H-1 {p}: 分類の外（doc-audience.json の rules）"
MSG_H2 = "VIOLATION H-2 {d}/: 退避用のディレクトリ。消した物は git の履歴から読む"
MSG_H3 = "VIOLATION H-3 {g}: 消した {p} を参照している"
MSG_H3R = "REPORT H-3 {g}: 実在しない {c}"
MSG_H4 = "VIOLATION H-4 {p}: どこからも参照されない（消すか、入口から案内する）"


class ConfigError(ValueError):
    pass


class InputError(Exception):
    pass


# ------------------------------------------------------------------ 純粋な関数
def glob_to_regex(glob):
    """リポジトリ相対の path に対する完全一致の glob。**/ は 0 個以上のディレクトリ、末尾の ** は残り全部、* は / を越えない。"""
    out, i = [], 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:[^/]*/)*"); i += 3
        elif glob.startswith("**", i):
            out.append(".*"); i += 2
        elif glob[i] == "*":
            out.append("[^/]*"); i += 1
        else:
            out.append(re.escape(glob[i])); i += 1
    return re.compile("".join(out))


def _str_list(v, label, allow_none=False):
    if v is None and allow_none:
        return None
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
        raise ConfigError(f"{label} は空でない文字列の配列にする")
    return list(v)


def _reasoned(items, label, extra=None):
    if not isinstance(items, list):
        raise ConfigError(f"{label} は配列にする")
    out = []
    for n, it in enumerate(items):
        if not isinstance(it, dict) or not isinstance(it.get("glob"), str) or not it["glob"]:
            raise ConfigError(f"{label}[{n}] の glob が文字列でない")
        if not isinstance(it.get("reason"), str) or not it["reason"].strip():
            raise ConfigError(f"{label}[{n}] の reason が空")
        e = dict(it, re=glob_to_regex(it["glob"]))
        if extra:
            extra(e, f"{label}[{n}]")
        out.append(e)
    return out


def load_config(d):
    """doc-audience/v1 の辞書を確かめ、glob を正規表現にした辞書を返す。誤りは ConfigError（ValueError）。"""
    if not isinstance(d, dict):
        raise ConfigError("最上位が JSON のオブジェクトでない")
    for k in ("extensions", "rules", "retired_dir_names", "reference_exclude", "orphan_scope", "orphan_exclude"):
        if k not in d:
            raise ConfigError(f"必須の欄 {k} が無い")

    def rule_extra(e, lab):
        if e.get("audience") not in AUDIENCES:
            raise ConfigError(f"{lab} の audience は human・ai・exempt のどれかにする")
        e["formats"] = _str_list(e.get("formats"), f"{lab} の formats", allow_none=True)

    def excl_extra(e, lab):
        if "json_fields" in e:
            e["json_fields"] = _str_list(e["json_fields"], f"{lab} の json_fields")

    return {
        "extensions": tuple(x.lower() for x in _str_list(d["extensions"], "extensions")),
        "rules": _reasoned(d["rules"], "rules", rule_extra),
        "retired_dir_names": _str_list(d["retired_dir_names"], "retired_dir_names"),
        "reference_exclude": _reasoned(d["reference_exclude"], "reference_exclude", excl_extra),
        "orphan_scope": [glob_to_regex(g) for g in _str_list(d["orphan_scope"], "orphan_scope")],
        "orphan_exclude": _reasoned(d["orphan_exclude"], "orphan_exclude"),
    }


def classify(path, rules):
    for r in rules:
        if r["re"].fullmatch(path):
            return r
    return None


def retired_dirs(paths, names):
    want = {n.casefold() for n in names}
    out = set()
    for p in paths:
        parts = p.split("/")[:-1]
        for i, part in enumerate(parts):
            if part.casefold() in want:
                out.add("/".join(parts[:i + 1]))
    return sorted(out)


def _clean(tok):
    tok = tok.strip("*")
    if not tok or "*" in tok or "…" in tok or "\\" in tok or tok.startswith("//"):
        return None
    m = EXT_CUT_RE.match(tok)
    if m:
        tok = m.group(1)
    tok = tok.split("#", 1)[0].split("?", 1)[0]
    if not tok.endswith("/"):
        tok = tok.rstrip(".")
    if not tok or "://" in tok:
        return None
    if "/" not in tok and not EXT_END_RE.search(tok):
        return None
    return tok


def extract_refs(text):
    """文書の中の path の候補を (候補, 行番号) の並びで返す。"""
    out = []
    for n, line in enumerate(text.split("\n"), 1):
        for m in SEP_RE.finditer(line):
            if m.start() > 0 and line[m.start() - 1] == ":" and REV_BEFORE_RE.search(line[:m.start()]):
                continue  # git show <rev>:<path> の形、C:/... の絶対パス、URL の // 以降
            c = _clean(m.group(0))
            if c:
                out.append((c, n))
    return out


def _norm(p):
    p = posixpath.normpath(p)
    if p in (".", "") or p == ".." or p.startswith("../") or p.startswith("/"):
        return None
    return p


def resolve(cand, src, toplevel=None):
    """候補を (a) リポジトリ相対と (b) 参照元からの相対に正規化した path の集合にする。"""
    out = set()
    c = cand
    while c.startswith("./"):
        c = c[2:]
    if c.startswith("/"):
        rest = c.lstrip("/")
        first = rest.split("/", 1)[0]
        if toplevel is None or first in toplevel:
            a = _norm(rest)
            if a:
                out.add(a)
    else:
        a = _norm(c)
        if a:
            out.add(a)
        b = _norm(posixpath.join(posixpath.dirname(src), c))
        if b:
            out.add(b)
    return out


def sanitize(s):
    return CTRL_RE.sub(lambda m: "\\u%04x" % ord(m.group(0)), s)


def _ancestors(p):
    parts = p.split("/")[:-1]
    return ["/".join(parts[:i + 1]) for i in range(len(parts))]


def _dirs_of(files):
    out = set()
    for f in files:
        out.update(_ancestors(f))
    return out


def json_strings(obj, skip_keys, path=""):
    """JSON の文字列の値を (鍵の path, 値) で返す。名前が skip_keys に入る鍵の下は飛ばす。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in skip_keys:
                continue
            yield from json_strings(v, skip_keys, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from json_strings(v, skip_keys, f"{path}[{i}]")
    elif isinstance(obj, str):
        yield path, obj


# ------------------------------------------------------------------ git の境界
class GitView:
    def __init__(self, root):
        self.root = root
        self.env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", LC_ALL="C")

    def run(self, *args, ok=(0,), stdin=None):
        try:
            p = subprocess.run(["git", "-c", "core.quotepath=off", "-c", "diff.autoRefreshIndex=false", *args],
                               cwd=self.root, input=stdin,
                               capture_output=True, env=self.env)
        except FileNotFoundError:
            raise InputError("git が見つからない")
        if p.returncode not in ok:
            raise InputError(f"git {args[0]} が失敗した（終了コード {p.returncode}）")
        return p.returncode, p.stdout.decode("utf-8", "replace")

    def check_repo(self):
        code, out = self.run("rev-parse", "--is-inside-work-tree", ok=(0, 128))
        if code != 0 or out.strip() != "true":
            raise InputError("git のリポジトリでない")

    def has_rev(self, rev):
        code, _ = self.run("rev-parse", "--verify", "-q", rev + "^{commit}", ok=(0, 1, 128))
        return code == 0

    def ls_files(self):
        return [p for p in self.run("ls-files", "-z")[1].split("\0") if p]

    def tree_files(self, rev):
        if rev is None:
            return []
        return [p for p in self.run("ls-tree", "-r", "-z", "--name-only", rev)[1].split("\0") if p]

    def diff(self, base, cached):
        args = ["diff", "--name-status", "-M", "-C", "-z"]
        if cached:
            args.append("--cached")
        args.append(base)
        toks = self.run(*args)[1].split("\0")
        added, deleted, i = set(), set(), 0
        while i < len(toks) and toks[i]:
            st = toks[i]
            if st[0] in "RC":
                old, new = toks[i + 1], toks[i + 2]
                added.add(new)
                if st[0] == "R":
                    deleted.add(old)
                i += 3
            else:
                path = toks[i + 1]
                if st[0] == "A":
                    added.add(path)
                elif st[0] == "D":
                    deleted.add(path)
                i += 2
        return added, deleted

    def grep(self, words, where, fixed=True):
        """where: 'cached' | 'worktree' | rev。[(path, 行番号, 行)] を返す。"""
        if not words:
            return []
        args = ["grep", "-z", "-n", "-I", "-F" if fixed else "-E", "-f", "-"]
        if where == "cached":
            args.append("--cached")
        elif where != "worktree":
            args.append(where)
        _, out = self.run(*args, ok=(0, 1), stdin=("\n".join(words) + "\n").encode("utf-8"))
        hits = []
        for line in out.split("\n"):
            if not line:
                continue
            parts = line.split("\0", 2)
            if len(parts) != 3:
                continue
            path = parts[0]
            if where not in ("cached", "worktree") and path.startswith(where + ":"):
                path = path[len(where) + 1:]
            try:
                hits.append((path, int(parts[1]), parts[2]))
            except ValueError:
                continue
        return hits

    def read(self, path, where):
        if where == "worktree":
            try:
                with open(os.path.join(self.root, path), encoding="utf-8", errors="replace") as f:
                    return f.read()
            except OSError:
                return None
        spec = ":" + path if where == "cached" else f"{where}:{path}"
        code, out = self.run("show", spec, ok=(0, 128))
        return out if code == 0 else None


# ------------------------------------------------------------------ 検査
class Checker:
    def __init__(self, git, cfg, config_rel):
        self.git, self.cfg, self.config_rel = git, cfg, config_rel

    def exclusion(self, path):
        """参照元として見ない時は 'skip'、JSON の鍵を外して見る時は json_fields の集合、普通に見る時は None。"""
        if path == self.config_rel:
            return "skip"
        for e in self.cfg["reference_exclude"]:
            if e["re"].fullmatch(path):
                return set(e["json_fields"]) if "json_fields" in e else "skip"
        return None

    def ref_units(self, hits, where):
        """grep の当たりを、参照元ごとの (参照元, 位置, 候補) にする。json_fields の除外を当てる。"""
        units, json_done, broken = [], set(), set()
        for g, n, text in hits:
            ex = self.exclusion(g)
            if ex == "skip":
                continue
            if isinstance(ex, set) and g in broken:
                ex = None  # JSON として読めないファイルは、全部の行を普通の文書として見る
            if isinstance(ex, set):
                if g in json_done:
                    continue
                json_done.add(g)
                body = self.git.read(g, where)
                try:
                    data = json.loads(body) if body is not None else None
                except ValueError:
                    data = None
                if data is None:
                    broken.add(g)
                else:
                    for kp, s in json_strings(data, ex):
                        for c, _ in extract_refs(s):
                            units.append((g, f"{g}#{kp}", c))
                    continue
            for c, _ in extract_refs(text):
                units.append((g, f"{g}:{n}", c))
        return units

    def run(self, mode, base):
        git, cfg = self.git, self.cfg
        index = git.ls_files()
        lines_h1, lines_h2, lines_h3, lines_h4 = [], [], [], []
        if mode == "all":
            tree = set(index)
            head_files, base_ref, added, deleted = [], None, set(), set()
        else:
            base_rev = base or "HEAD"
            base_ref = base_rev if git.has_rev(base_rev) else None
            head_files = git.tree_files(base_ref)
            added, deleted = git.diff(base_ref or EMPTY_TREE, cached=(mode == "staged"))
            tree = (set(index) | added) - deleted
        where = "worktree" if mode == "worktree" else "cached"
        tree_dirs = _dirs_of(tree)
        toplevel = {p.split("/", 1)[0] for p in (head_files or tree)}

        # H-1・H-2
        targets = sorted(tree) if mode == "all" else sorted(added & tree)
        for p in targets:
            ext = posixpath.splitext(p)[1].lower()
            if ext in cfg["extensions"]:
                r = classify(p, cfg["rules"])
                if r is None or (r["formats"] is not None and ext not in [f.lower() for f in r["formats"]]):
                    lines_h1.append(MSG_H1.format(p=sanitize(p)))
        for d in retired_dirs(targets, cfg["retired_dir_names"]):
            lines_h2.append(MSG_H2.format(d=sanitize(d)))

        # H-3
        violations = 0
        if mode == "all":
            hits = git.grep([r"(docs|workflows|issue|\.claude)/"], "cached", fixed=False)
            seen = set()
            for g, loc, c in self.ref_units(hits, "cached"):
                c2 = c[2:] if c.startswith("./") else c
                if not c2.startswith(REPORT_PREFIX):
                    continue
                if any(x in tree or x in tree_dirs for x in resolve(c, g, toplevel)):
                    continue
                key = (loc, c)
                if key not in seen:
                    seen.add(key)
                    lines_h3.append((loc, MSG_H3R.format(g=sanitize(loc), c=sanitize(c))))
        elif deleted:
            ydirs = {d for p in deleted for d in _ancestors(p) if d not in tree_dirs}
            words = sorted({posixpath.basename(p) for p in deleted} | {posixpath.basename(d) for d in ydirs})
            hits = [h for h in git.grep(words, where) if h[0] in tree]
            seen = set()
            for g, loc, c in self.ref_units(hits, where):
                cands = resolve(c, g, toplevel)
                if not cands or any(x in tree or x in tree_dirs for x in cands):
                    continue
                for x in sorted(cands):
                    if x in deleted:
                        p = x
                    elif x in ydirs and "/" in x:
                        p = x + "/"
                    else:
                        continue
                    if (loc, p) not in seen:
                        seen.add((loc, p))
                        lines_h3.append((loc, MSG_H3.format(g=sanitize(loc), p=sanitize(p))))
                    break
            violations += len(seen)

        # H-4
        after = self.orphans(tree, where, toplevel)
        if mode == "all":
            new = after
        else:
            before = self.orphans(set(head_files), base_ref, toplevel) if base_ref else set()
            new = after - before
        for p in sorted(new):
            lines_h4.append(MSG_H4.format(p=sanitize(p)))

        lines_h3.sort(key=lambda t: _loc_key(t[0]))
        reports = sum(1 for _, s in lines_h3 if s.startswith("REPORT"))
        out = lines_h1 + lines_h2 + [s for _, s in lines_h3] + lines_h4
        nviol = len(lines_h1) + len(lines_h2) + violations + len(lines_h4)
        return out, nviol, reports

    def orphans(self, tree, where, toplevel):
        cfg = self.cfg
        targets = {p for p in tree if p.endswith(".md") and any(r.fullmatch(p) for r in cfg["orphan_scope"])
                   and not any(e["re"].fullmatch(p) for e in cfg["orphan_exclude"])}
        if not targets:
            return set()
        names = {}
        for t in targets:
            names.setdefault(posixpath.basename(t), set()).add(t)
        hits = [h for h in self.git.grep(sorted(names), where) if h[0] in tree]
        referenced = set()
        for g, _, c in self.ref_units(hits, where):
            for t in names.get(posixpath.basename(c), ()):
                if t != g:
                    referenced.add(t)
            for x in resolve(c, g, toplevel):
                if x in targets and x != g:
                    referenced.add(x)
        return targets - referenced


def _loc_key(loc):
    m = re.match(r"^(.*):(\d+)$", loc)
    return (m.group(1), int(m.group(2)), "") if m else (loc.split("#", 1)[0], 0, loc)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="doc_hygiene.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    g = c.add_mutually_exclusive_group(required=True)
    g.add_argument("--staged", action="store_const", dest="mode", const="staged")
    g.add_argument("--worktree", action="store_const", dest="mode", const="worktree")
    g.add_argument("--all", action="store_const", dest="mode", const="all")
    c.add_argument("--base")
    c.add_argument("--root")
    c.add_argument("--config")
    a = ap.parse_args(argv)
    root = a.root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    config = a.config or os.path.join(root, ".claude", "doc-audience.json")
    try:
        if os.environ.get("DOC_HYGIENE_TEST_RAISE") == "exit1":
            sys.exit(1)
        if os.environ.get("DOC_HYGIENE_TEST_RAISE") == "1":
            raise RuntimeError("test")
        if not os.path.isfile(config):
            return 0
        try:
            with open(config, encoding="utf-8") as f:
                cfg = load_config(json.load(f))
        except (ValueError, OSError) as x:
            reason = x if isinstance(x, ConfigError) else type(x).__name__
            print(f"doc_hygiene: {os.path.basename(config)} を読めない（{reason}）", file=sys.stderr)
            return 2
        gv = GitView(root)
        gv.check_repo()
        rel = os.path.relpath(os.path.abspath(config), os.path.abspath(root)).replace(os.sep, "/")
        out, nviol, reports = Checker(gv, cfg, rel).run(a.mode, a.base)
    except InputError as x:
        print(f"doc_hygiene: {x}", file=sys.stderr)
        return 2
    except Exception as x:  # noqa: BLE001 — 想定外は型の名前だけを出して 3
        print(f"doc_hygiene: 想定外の例外（{type(x).__name__}）", file=sys.stderr)
        return 3
    for line in out:
        print(line)
    print(f"SUMMARY violations={nviol} reports={reports}")
    return 1 if nviol else 0


if __name__ == "__main__":
    sys.exit(main())
