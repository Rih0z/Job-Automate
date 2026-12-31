#!/usr/bin/env python3
"""skill・command・agent の一覧全体を検査する（skills-audit のステップ 2 の機械検査）。

使い方:
  python skill_roster_check.py --target DIR [--home DIR] [--rules FILE] [--format json|text]
                               [--budget-chars N] [--out FILE] [--absolute-paths]

- 規則（検査の重さと params）の正本は _shared/tool-and-description-rules.json の roster_checks。
  この script は重さの既定値を持たない。
- target・home・規則は読むだけで書き換えない。書くのは --out のファイルだけで、始めた時に既にある path なら、書かずに終わる。
- ネットワーク・外部コマンドを使わない。資格情報を読まない（読むのは項目の md と検査の候補だけ）。
- 終了コード: 0 = error なし、1 = error あり、2 = 入力の誤り、3 = 想定外の例外。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import unicodedata
from pathlib import Path

SCHEMA = "skill-roster-check/v1"
SEVERITIES = ("error", "warn", "info")
DOWNGRADE = {"error": "warn", "warn": "info", "info": "info"}
REQUIRED_CONDITIONS = {
    "R01": ("missing", "over_limit", "angle_brackets", "unclosed", "yaml_suspect", "name_format"),
    "R02": ("over_limit",),
    "R03": ("differs", "same", "linked"),
    "R04": ("internal_id",),
    "R07": ("total", "over_budget", "over_budget_possible"),
    "R08": ("hidden_but_listed",),
    "R09": ("total",),
    "R10": ("copy", "skill_copy", "copy_same", "source_missing"),
    "R11": ("missing",),
    "R12": ("encoding", "unreadable", "too_large"),
}
REQUIRED_PARAMS = {"R04": ("patterns", "exclude_prefixes"), "R10": ("catalog_basenames",)}

DESC_LIMIT = 1024          # TD-01
LISTING_LIMIT = 1536       # TD-02
MAX_FILE = 1024 * 1024     # 1 MiB。SKILL.md は大きくても数十 KB なので、超える物は誤って置いた file とみなす
HEAD_BYTES = 64 * 1024     # 大き過ぎる file は、frontmatter が入る先頭だけを読む
CHUNK = 64 * 1024          # hash を取る時に 1 度に読む量。結果には影響しない
REGEX_INPUT_CAP = 4096     # 一覧の上限（LISTING_LIMIT）の 2 倍を超える長さ。対象の作者が書く長い文で、照合が遅くなるのを防ぐ
DASHES = "‐‑‒–—―−﹘﹣－"
NAME_RE = re.compile(r"[a-z0-9-]+")
BLOCK_INDICATORS = (">", ">-", ">+", "|", "|-", "|+")


class InputError(Exception):
    """入力の誤り（終了コード 2）。"""


# ---------------------------------------------------------------- 文字数・鍵
def u16(s: str) -> int:
    return sum(2 if ord(c) > 0xFFFF else 1 for c in s)


def make_key(name: str) -> str:
    s = unicodedata.normalize("NFKC", name)
    s = "".join("-" if c in DASHES else c for c in s).casefold()
    return "".join(c for c in s if unicodedata.category(c) not in ("Cf", "Zs") and not c.isspace())


# ---------------------------------------------------------------- frontmatter
def _normalize_text(text: str) -> str:
    if text.startswith("﻿"):
        text = text[1:]
    return text.replace("\r\n", "\n")


def _split_frontmatter(text: str):
    """(frontmatter の行, status, 本文の行) を返す。"""
    lines = _normalize_text(text).split("\n")
    if not lines or lines[0].rstrip() != "---":
        return [], "none", lines
    for j in range(1, len(lines)):
        if lines[j].rstrip() == "---":
            return lines[1:j], "ok", lines[j + 1:]
    return lines[1:], "unclosed", lines[1:]


def _unescape_double(s: str) -> str:
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            n = s[i + 1]
            out.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(n, "\\" + n))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _find_close(s: str, quote: str, start: int = 0) -> int:
    i = start
    while i < len(s):
        c = s[i]
        if quote == '"' and c == "\\":
            i += 2
            continue
        if c == quote:
            if quote == "'" and i + 1 < len(s) and s[i + 1] == "'":
                i += 2
                continue
            return i
        i += 1
    return -1


def _is_indented(line: str) -> bool:
    return bool(line) and line[0] in " \t"


def parse_frontmatter(text: str):
    """(fields, status, yaml_suspect) を返す。最上位の key だけを読む。"""
    fm_lines, status, _ = _split_frontmatter(text)
    fields: dict = {}
    suspect: list = []
    i, n = 0, len(fm_lines)
    while i < n:
        line = fm_lines[i]
        if not line.strip() or line.lstrip().startswith("#") or _is_indented(line):
            i += 1
            continue
        m = re.match(r"^([^:\s][^:]*?):(?:[ \t]+(.*))?$", line)
        if not m:
            i += 1
            continue
        key, rest = m.group(1).strip(), (m.group(2) or "").rstrip()
        i += 1
        follow = []
        while i < n and (not fm_lines[i].strip() or _is_indented(fm_lines[i])):
            follow.append(fm_lines[i])
            i += 1
        while follow and not follow[-1].strip():
            follow.pop()
        if rest == "":
            fields[key] = ""  # 子要素を持つ key。子は読まない
            continue
        if rest in BLOCK_INDICATORS:
            body = [ln.strip() for ln in follow]
            if rest.startswith(">"):
                val = ""
                for ln in body:
                    if ln == "":
                        val += "\n"
                    else:
                        if val and not val.endswith("\n"):
                            val += " "
                        val += ln
                fields[key] = val.rstrip("\n")
            else:
                ind = min((len(ln) - len(ln.lstrip()) for ln in follow if ln.strip()), default=0)
                fields[key] = "\n".join(ln[ind:].rstrip() for ln in follow).rstrip("\n")
            continue
        if rest[0] in "\"'":
            q = rest[0]
            buf = rest[1:]
            k = 0
            close = _find_close(buf, q)
            while close < 0 and k < len(follow):
                searched = len(buf)
                buf += " " + follow[k].strip()
                k += 1
                close = _find_close(buf, q, searched)
            raw = buf if close < 0 else buf[:close]
            fields[key] = _unescape_double(raw) if q == '"' else raw.replace("''", "'")
            continue
        if rest[0] in "[{":
            fields[key] = rest
            continue
        val = rest
        cut = val.find(" #")
        if cut >= 0:
            val = val[:cut].rstrip()
        if ": " in val:
            suspect.append(key)
        cont = [ln.strip() for ln in follow if ln.strip()]
        if cont:
            val = " ".join([val] + cont)
        fields[key] = (val.lower() == "true") if val.lower() in ("true", "false") else val
    return fields, status, suspect


def first_line(text: str) -> str:
    _, _, body = _split_frontmatter(text)
    for ln in body:
        if ln.strip():
            return ln.strip()
    return ""


# ---------------------------------------------------------------- 規則
def load_rules(path: str) -> dict:
    try:
        return _load_rules(path)
    except (TypeError, AttributeError, KeyError, ValueError, RecursionError) as e:
        raise InputError(f"rules の形が正しくない: {type(e).__name__}")


def _load_rules(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            rules = json.load(fh)
    except (OSError, ValueError, RecursionError) as e:
        raise InputError(f"rules を読めない: {type(e).__name__}")
    if not isinstance(rules, dict):
        raise InputError("rules が JSON の object でない")
    checks = rules.get("roster_checks")
    scopes = rules.get("roster_scopes")
    if not isinstance(checks, list):
        raise InputError("rules に roster_checks が無い")
    if not isinstance(scopes, dict) or not isinstance(scopes.get("external"), list):
        raise InputError("rules に roster_scopes.external が無い")
    if not all(isinstance(x, str) for x in scopes["external"]):
        raise InputError("roster_scopes.external の要素が文字列でない")
    by_id = {}
    for c in checks:
        if not isinstance(c, dict) or not isinstance(c.get("id"), str):
            raise InputError("roster_checks の要素に文字列の id が無い")
        by_id[c["id"]] = c
    for rid, conds in REQUIRED_CONDITIONS.items():
        c = by_id.get(rid)
        if c is None:
            raise InputError(f"roster_checks に {rid} が無い")
        sev = c.get("severity")
        if not isinstance(sev, dict):
            raise InputError(f"{rid} の severity が無い")
        for cond in conds:
            if cond not in sev:
                raise InputError(f"{rid} の severity に {cond} が無い")
            if sev[cond] not in SEVERITIES:
                raise InputError(f"{rid}.{cond} の重さが error・warn・info 以外")
        params = c.get("params", {})
        if not isinstance(params, dict):
            raise InputError(f"{rid} の params が object でない")
        for k, v in params.items():
            if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                raise InputError(f"{rid}.params.{k} が文字列の配列でない")
        for k in REQUIRED_PARAMS.get(rid, ()):
            if k not in params:
                raise InputError(f"{rid}.params に {k} が無い")
    compiled = []
    for p in by_id["R04"]["params"]["patterns"]:
        try:
            compiled.append(re.compile(p))
        except re.error:
            raise InputError("R04 の patterns に正規表現として読めないものがある")
    return {"checks": by_id, "external": set(scopes["external"]), "r04_patterns": compiled}


# ---------------------------------------------------------------- ファイルシステム
def _ncase(p: str) -> str:
    return os.path.normcase(os.path.normpath(p))


def _real(p: str) -> str:
    return _ncase(os.path.realpath(p))


def is_linked(root: str, path: str) -> bool:
    expected = os.path.join(os.path.realpath(root), os.path.relpath(path, root))
    return _ncase(expected) != _real(path)


def _is_link_child(parent_real: str, full: str, name: str) -> bool:
    return _ncase(os.path.join(parent_real, name)) != _real(full)


def walk_files(top: str, skip, follow_links: bool = True):
    """ファイルを (絶対パス, 相対パス) で返す。

    1 周目は link（symlink・junction）を経由しない本来のパスだけを歩く。follow_links の時だけ、
    2 周目で link の先のうち 1 周目で歩いていない実体を歩く（realpath の集合でループを止める）。
    link を先に歩いて本来のパスを飛ばすことが無い。
    """
    visited = set()

    def listing(d):
        try:
            return sorted(os.listdir(d))
        except OSError:
            return []

    def pass1(d: str, rel: str):
        dreal = os.path.realpath(d)
        visited.add(_ncase(dreal))
        for name in listing(d):
            full = os.path.join(d, name)
            r = f"{rel}/{name}" if rel else name
            if skip(r, name) or _is_link_child(dreal, full, name):
                continue
            if os.path.isdir(full):
                yield from pass1(full, r)
            elif os.path.isfile(full):
                yield full, r

    def linked(d: str, rel: str):
        rp = _real(d)
        if rp in visited:
            return
        visited.add(rp)
        for name in listing(d):
            full = os.path.join(d, name)
            r = f"{rel}/{name}" if rel else name
            if skip(r, name):
                continue
            if os.path.isdir(full):
                yield from linked(full, r)
            elif os.path.isfile(full):
                yield full, r

    def pass2(d: str, rel: str):
        dreal = os.path.realpath(d)
        for name in listing(d):
            full = os.path.join(d, name)
            r = f"{rel}/{name}" if rel else name
            if skip(r, name):
                continue
            if _is_link_child(dreal, full, name):
                if os.path.isdir(full):
                    yield from linked(full, r)
                elif os.path.isfile(full) and _real(full) not in visited:
                    visited.add(_real(full))
                    yield full, r
            elif os.path.isdir(full):
                yield from pass2(full, r)

    yield from pass1(top, "")
    if follow_links:
        yield from pass2(top, "")


def _feed_normalized(path: str, h) -> None:
    carry = b""
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(CHUNK)
            if not chunk:
                break
            data = carry + chunk
            carry = b""
            if data.endswith(b"\r"):
                carry, data = b"\r", data[:-1]
            h.update(data.replace(b"\r\n", b"\n"))
    h.update(carry)


def hash_file(path: str) -> str:
    h = hashlib.sha256()
    _feed_normalized(path, h)
    return h.hexdigest()


def _skip_hidden(rel: str, name: str) -> bool:
    return name.startswith((".", "_")) or name.endswith(".pyc")


def hash_dir(d: str) -> str:
    """相対パスの順に並べてから連ねる（link の有無で歩く順が変わっても同じ hash になる）。"""
    h = hashlib.sha256()
    for full, rel in sorted(walk_files(d, _skip_hidden), key=lambda x: x[1]):
        h.update(rel.encode("utf-8", "surrogatepass") + b"\0")
        try:
            _feed_normalized(full, h)
        except OSError:
            h.update(b"<unreadable>")
        h.update(b"\0")
    return h.hexdigest()


def _read_text(path: str):
    """(text, encoding_error, too_large)。OSError はそのまま投げる。"""
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        data = fh.read(HEAD_BYTES if size > MAX_FILE else size + 1)
    if size > MAX_FILE:
        return data.decode("utf-8-sig", errors="ignore"), False, True
    try:
        return data.decode("utf-8-sig"), False, False
    except UnicodeDecodeError:
        return data.decode("utf-8-sig", errors="replace"), True, False


def _listdir(d: str):
    try:
        return sorted(os.listdir(d))
    except OSError:
        return []


def _make_entry(kind, name_hint, scope, bundle, root_label, root, path, hash_target, read_errors):
    rel = os.path.relpath(path, root).replace(os.sep, "/")
    try:
        text, enc_err, too_large = _read_text(path)
    except OSError:
        read_errors.append({"kind": kind, "name": name_hint, "scope": scope, "root": root_label, "relpath": rel,
                            "abs": path, "type": "unreadable"})
        return None
    fields, status, suspect = parse_frontmatter(text)
    name = name_hint
    if kind == "agent" and isinstance(fields.get("name"), str) and fields["name"].strip():
        name = fields["name"].strip()
    d = fields.get("description")
    d = "" if d is None else str(d)
    src = "frontmatter" if d.strip() else "none"
    if not d.strip() and kind in ("skill", "command"):
        d = first_line(text)
        src = "first_line" if d else "none"
    w = fields.get("when_to_use")
    w = "" if w is None else str(w)
    model_inv = fields.get("disable-model-invocation") is not True
    user_inv = fields.get("user-invocable") is not False
    listed = min(u16(d) + u16(w), LISTING_LIMIT) if (kind in ("skill", "command") and model_inv) else 0
    if too_large:
        read_errors.append({"kind": kind, "name": name, "scope": scope, "root": root_label, "relpath": rel,
                            "abs": path, "type": "too_large"})
    try:
        sha = hash_dir(hash_target) if kind == "skill" else hash_file(hash_target)
    except OSError:
        sha = ""
    item_path = hash_target if kind == "skill" else path
    return {
        "kind": kind, "name": name, "key": make_key(name), "scope": scope, "bundle": bundle,
        "root": root_label, "relpath": os.path.relpath(item_path, root).replace(os.sep, "/"), "abs": item_path,
        "realpath": os.path.realpath(item_path), "linked": is_linked(root, item_path),
        "sha256": sha, "fields": fields, "frontmatter_status": status, "yaml_suspect": suspect,
        "encoding_error": enc_err, "description": d, "description_source": src, "when_to_use": w,
        "description_chars": len(d), "description_utf16": u16(d), "when_to_use_chars": len(w),
        "when_to_use_utf16": u16(w), "listed_chars": listed, "counted_in_listing": False,
        "model_invocable": model_inv, "user_invocable": user_inv,
    }


def _scan_scope(root: str, root_label: str, scope: str, entries: list, read_errors: list,
                skills_dir: str, commands_dir: str, agents_dir: str, bundle=None):
    for name in _listdir(skills_dir):
        if name.startswith((".", "_")):
            continue
        d = os.path.join(skills_dir, name)
        f = os.path.join(d, "SKILL.md")
        if os.path.isdir(d) and os.path.isfile(f):
            e = _make_entry("skill", name, scope, bundle, root_label, root, f, d, read_errors)
            if e:
                entries.append(e)
    for kind, dd in (("command", commands_dir), ("agent", agents_dir)):
        if not dd:
            continue
        for name in _listdir(dd):
            if name.startswith((".", "_")) or not name.endswith(".md"):
                continue
            f = os.path.join(dd, name)
            if os.path.isfile(f):
                e = _make_entry(kind, name[:-3], scope, bundle, root_label, root, f, f, read_errors)
                if e:
                    entries.append(e)


def default_source_root() -> str:
    """script から見た移植元のルート（parents[4]）。script だけを浅い場所に写した時は空文字。"""
    parents = Path(__file__).resolve().parents
    return str(parents[4]) if len(parents) > 4 else ""


def scan(target: str, home, source_root: str, catalog_basenames) -> dict:
    entries: list = []
    read_errors: list = []
    c = os.path.join(target, ".claude")
    _scan_scope(target, "target", "project", entries, read_errors, os.path.join(c, "skills"),
                os.path.join(c, "commands"), os.path.join(c, "agents"))
    if home:
        _scan_scope(home, "home", "personal", entries, read_errors, os.path.join(home, "skills"),
                    os.path.join(home, "commands"), os.path.join(home, "agents"))
        synced = os.path.join(home, "skills", "synced")
        for bundle in _listdir(synced):
            if bundle.startswith((".", "_")) or not os.path.isdir(os.path.join(synced, bundle)):
                continue
            _scan_scope(home, "home", "synced", entries, read_errors, os.path.join(synced, bundle),
                        "", "", bundle=bundle)

    basenames = set(catalog_basenames)
    catalog = []
    if os.path.isdir(c):
        def skip_catalog(rel, name):
            return rel == "worktrees" or name == "__pycache__"
        for full, rel in walk_files(c, skip_catalog, follow_links=False):
            relt = ".claude/" + rel
            if not (rel.startswith("skills/_shared/") or os.path.basename(rel) in basenames):
                continue
            try:
                sha = hash_file(full)
            except OSError:
                read_errors.append({"kind": "file", "name": relt, "scope": "project", "root": "target",
                                    "relpath": relt, "abs": full, "type": "unreadable"})
                continue
            catalog.append({"relpath": relt, "abs": full, "linked": is_linked(target, full), "sha256": sha})

    same_repo = bool(source_root) and _real(target) == _real(source_root)
    shared = os.path.join(source_root, ".claude", "skills", "_shared") if source_root else ""
    source_present = bool(shared) and os.path.isdir(shared)
    source_files, source_skills = {}, {}
    if source_present and not same_repo:
        for full, rel in walk_files(shared, lambda r, n: n == "__pycache__"):
            try:
                source_files[rel] = hash_file(full)
            except OSError:
                pass
        sk = os.path.join(source_root, ".claude", "skills")
        for name in _listdir(sk):
            d = os.path.join(sk, name)
            if not name.startswith((".", "_")) and os.path.isfile(os.path.join(d, "SKILL.md")):
                source_skills[name] = hash_dir(d)
    return {"entries": entries, "read_errors": read_errors, "catalog_files": catalog, "source_files": source_files,
            "source_skills": source_skills, "same_repo": same_repo,
            "source_present": source_present}


# ---------------------------------------------------------------- 検査
def _item(e):
    return {"kind": e["kind"], "name": e["name"], "scope": e["scope"], "root": e["root"], "relpath": e["relpath"],
            "abs": e["abs"], "realpath": e.get("realpath")}


def _f(rules, rid, cond, items, message):
    c = rules["checks"][rid]
    return {"id": rid, "rule": c.get("rule"), "condition": cond, "severity": c["severity"][cond],
            "items": items, "message": message}


def check_r01(entries, rules):
    out = []
    for e in entries:
        if e["kind"] != "skill":
            continue
        fd = e["fields"].get("description")
        fd = "" if fd is None else str(fd)
        conds = []
        if not fd.strip():
            conds.append(("missing", "frontmatter に description が無い"))
        if u16(fd) > DESC_LIMIT:
            conds.append(("over_limit", f"description が UTF-16 で {u16(fd)}（上限 {DESC_LIMIT}、TD-01）"))
        if "<" in fd or ">" in fd:
            conds.append(("angle_brackets", "description に山括弧がある"))
        if e["frontmatter_status"] == "unclosed":
            conds.append(("unclosed", "frontmatter の閉じの --- が無い"))
        if {"description", "when_to_use"} & set(e["yaml_suspect"]):
            conds.append(("yaml_suspect", "引用なしの値に ': ' がある（厳密な YAML では誤り。Claude Code の"
                                          " parser の扱いは確かめていない）"))
        if len(e["name"]) > 64 or not NAME_RE.fullmatch(e["name"]):
            conds.append(("name_format", "名前が 64 文字超か、小文字・数字・ハイフン以外を含む"))
        out += [_f(rules, "R01", c, [_item(e)], m) for c, m in conds]
    return out


def check_r02(entries, rules):
    out = []
    for e in entries:
        if e["kind"] in ("skill", "command"):
            n = e["description_utf16"] + e["when_to_use_utf16"]
            if n > LISTING_LIMIT:
                out.append(_f(rules, "R02", "over_limit", [_item(e)],
                              f"description+when_to_use が UTF-16 で {n}（一覧の上限 {LISTING_LIMIT}、TD-02）"))
    return out


def check_r03(entries, rules):
    groups: dict = {}
    for e in entries:
        if e["kind"] in ("skill", "command"):
            groups.setdefault(e["key"], []).append(e)
    out = []
    for key in sorted(groups):
        g = groups[key]
        if len(g) < 2:
            continue
        ents = {}
        for e in g:
            ents.setdefault(_real(e["realpath"]), e["sha256"])
        if len(ents) == 1:
            cond = "linked"
        elif len(set(ents.values())) == 1:
            cond = "same"
        else:
            cond = "differs"
        out.append(_f(rules, "R03", cond, [_item(e) for e in g],
                      f"同名 {len(g)} 件（実体 {len(ents)} 個、照合の鍵 '{key}'）"))
    return out


def check_r04(entries, rules):
    c = rules["checks"]["R04"]
    excl = set(c["params"]["exclude_prefixes"])
    out = []
    for e in entries:
        hits = []
        for text in (e["description"][:REGEX_INPUT_CAP], e["when_to_use"][:REGEX_INPUT_CAP]):
            for rx in rules["r04_patterns"]:
                for m in rx.finditer(text):
                    h = m.group(0)
                    if "-" in h and h.split("-", 1)[0] in excl:
                        continue
                    hits.append(h)
        if hits:
            out.append(_f(rules, "R04", "internal_id", [_item(e)], "当たった識別子: " + "、".join(hits)))
    return out


def effective_listing(entries):
    nons = [e for e in entries if e["kind"] in ("skill", "command") and e["scope"] != "synced"]
    best: dict = {}
    for e in nons:
        rank = (0 if e["kind"] == "skill" else 1, 0 if e["scope"] == "personal" else 1)
        cur = best.get(e["key"])
        if cur is None or rank < cur[0]:
            best[e["key"]] = (rank, e)
    seen = set()
    by_scope = {"project": 0, "personal": 0, "synced": 0}
    total = 0
    for key in sorted(best):
        e = best[key][1]
        rp = _real(e["realpath"])
        if rp in seen:
            continue
        seen.add(rp)
        e["counted_in_listing"] = True
        total += e["listed_chars"]
        by_scope[e["scope"]] += e["listed_chars"]
    syn = [e for e in entries if e["scope"] == "synced" and e["kind"] in ("skill", "command")]
    smax = sum(e["listed_chars"] for e in syn)
    per_key: dict = {}
    by_bundle: dict = {}
    for e in syn:
        e["counted_in_listing"] = True
        per_key[e["key"]] = min(per_key.get(e["key"], e["listed_chars"]), e["listed_chars"])
        by_bundle[e["bundle"]] = by_bundle.get(e["bundle"], 0) + e["listed_chars"]
    smin = sum(per_key.values())
    by_scope["synced"] = smax
    return {"listed_chars_all_min": total + smin, "listed_chars_all_max": total + smax,
            "listed_chars_by_scope": by_scope, "listed_chars_synced_min": smin, "listed_chars_synced_max": smax,
            "listed_chars_by_bundle": by_bundle}


def check_r07(listing, budget, rules):
    lo, hi = listing["listed_chars_all_min"], listing["listed_chars_all_max"]
    out = [_f(rules, "R07", "total", [], f"一覧の費用の合計 min {lo}・max {hi} 文字（走査の範囲の下限）")]
    if budget is not None:
        if lo > budget:
            out.append(_f(rules, "R07", "over_budget", [], f"min {lo} が予算 {budget} を超える"))
        elif hi > budget:
            out.append(_f(rules, "R07", "over_budget_possible", [], f"max {hi} だけが予算 {budget} を超える"))
    return out


def check_r08(entries, rules):
    return [_f(rules, "R08", "hidden_but_listed", [_item(e)],
               "user-invocable: false でも description は一覧に載る（TD-06）")
            for e in entries if e["kind"] == "skill" and e["model_invocable"] and not e["user_invocable"]]


def check_r09(entries, rules):
    n = sum(e["description_chars"] for e in entries if e["kind"] == "agent")
    return [_f(rules, "R09", "total", [], f"agent の description の合計 {n} 文字")]


def check_r10(s, rules):
    if s["same_repo"]:
        return []
    if not s["source_present"]:
        return [_f(rules, "R10", "source_missing", [], "移植元に .claude/skills/_shared/ が無いので検査しない")]
    basenames = set(rules["checks"]["R10"]["params"]["catalog_basenames"])
    out = []
    for cf in s["catalog_files"]:
        if cf["linked"]:
            continue
        rel = cf["relpath"]
        item = {"kind": "file", "name": rel, "scope": "project", "root": "target", "relpath": rel,
                "abs": cf["abs"], "realpath": None}
        prefix = ".claude/skills/_shared/"
        sub = rel[len(prefix):] if rel.startswith(prefix) else None
        if sub is not None and sub in s["source_files"]:
            if s["source_files"][sub] == cf["sha256"]:
                out.append(_f(rules, "R10", "copy_same", [item], "移植元の _shared/ と同じ相対パス。hash が同じ"))
            else:
                out.append(_f(rules, "R10", "copy", [item], "移植元の _shared/ と同じ相対パス。hash が違う"))
        elif os.path.basename(rel) in basenames:
            out.append(_f(rules, "R10", "copy", [item], "基準の資料の写し（移植元に同じ相対パスが無い）"))
    for e in s["entries"]:
        if e["kind"] == "skill" and e["scope"] == "project" and not e["linked"] and e["name"] in s["source_skills"]:
            if s["source_skills"][e["name"]] == e["sha256"]:
                out.append(_f(rules, "R10", "copy_same", [_item(e)], "移植元と同名の skill。hash が同じ"))
            else:
                out.append(_f(rules, "R10", "skill_copy", [_item(e)], "移植元と同名の skill。hash が違う"))
    return out


def check_r11(entries, rules):
    return [_f(rules, "R11", "missing", [_item(e)], "agent の frontmatter に description が無い")
            for e in entries if e["kind"] == "agent" and not str(e["fields"].get("description") or "").strip()]


def check_r12(s, rules):
    out = [_f(rules, "R12", "encoding", [_item(e)], "UTF-8 として読めない（置き換えて続けた）")
           for e in s["entries"] if e["encoding_error"]]
    for r in s["read_errors"]:
        item = {"kind": r["kind"], "name": r["name"], "scope": r["scope"], "root": r["root"],
                "relpath": r["relpath"], "abs": r["abs"], "realpath": None}
        msg = "開けない" if r["type"] == "unreadable" else f"{MAX_FILE} バイトを超える（先頭 {HEAD_BYTES} バイトだけを読んだ）"
        out.append(_f(rules, "R12", r["type"], [item], msg))
    return out


def apply_external(findings, external):
    for f in findings:
        if f["items"] and all(i["scope"] in external for i in f["items"]):
            f["severity"] = DOWNGRADE[f["severity"]]
    return findings


# ---------------------------------------------------------------- 出力
def _path_out(rec, absolute):
    if absolute:
        return rec["abs"]
    return {"root": rec["root"], "relpath": rec["relpath"]}


ENTRY_KEYS = ("kind", "name", "key", "scope", "bundle", "linked", "frontmatter_status", "yaml_suspect",
              "encoding_error", "description_source", "description", "when_to_use", "description_chars",
              "description_utf16", "when_to_use_chars", "when_to_use_utf16", "listed_chars", "counted_in_listing",
              "model_invocable", "user_invocable", "sha256")


def build_report(args, s, listing, findings, rules_path):
    absolute = args.absolute_paths
    entries = []
    for e in s["entries"]:
        o = {k: e[k] for k in ENTRY_KEYS}
        o["path"] = _path_out(e, absolute)
        if absolute:
            o["realpath"] = e["realpath"]
        entries.append(o)
    fs = []
    for f in findings:
        items = []
        for i in f["items"]:
            it = {"kind": i["kind"], "name": i["name"], "scope": i["scope"], "path": _path_out(i, absolute)}
            items.append(it)
        fs.append({"id": f["id"], "rule": f["rule"], "condition": f["condition"], "severity": f["severity"],
                   "items": items, "message": f["message"]})
    summary = {k: sum(1 for f in fs if f["severity"] == k) for k in SEVERITIES}
    counts = {k: sum(1 for e in s["entries"] if e["kind"] == k) for k in ("skill", "command", "agent")}
    counts["model_invocable"] = sum(1 for e in s["entries"] if e["kind"] in ("skill", "command")
                                    and e["model_invocable"])
    totals = dict(listing)
    totals["scope_note"] = ("走査は target の .claude/skills・commands・agents と、--home を渡した時の home だけ。"
                            "monorepo の入れ子・plugin・enterprise・組込みの skill は数えないので、合計は一覧全体の下限")
    totals["agent_description_chars"] = sum(e["description_chars"] for e in s["entries"] if e["kind"] == "agent")
    totals["counts"] = counts
    return {
        "schema": SCHEMA, "paths": "absolute" if absolute else "relative",
        "target": os.path.abspath(args.target) if absolute else "target",
        "home": (os.path.abspath(args.home) if absolute else "home") if args.home else None,
        "rules": os.path.abspath(rules_path) if absolute else ("rules-file" if args.rules else "source"),
        "counting": {"chars": "unicode code points after LF normalization",
                     "utf16": "UTF-16 code units after LF normalization", "limits_judged_by": "utf16",
                     "listed_chars": "min(utf16(description)+utf16(when_to_use), 1536) if model-invocable else 0"},
        "entries": entries, "totals": totals, "findings": fs, "summary": summary,
    }


def render_text(report) -> str:
    s = report["summary"]
    lines = [f"summary: error={s['error']} warn={s['warn']} info={s['info']}"]
    t = report["totals"]
    lines.append(f"listing: min={t['listed_chars_all_min']} max={t['listed_chars_all_max']} "
                 f"agents={t['agent_description_chars']}")
    for f in report["findings"]:
        names = ", ".join(i["name"] for i in f["items"])
        lines.append(f"{f['id']} {f['severity']} {f['condition']} [{f['rule']}] {names} - {f['message']}")
    return "\n".join(lines) + "\n"


def _write_atomic(path: str, text: str) -> None:
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".roster-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------- CLI
def _positive_int(v: str) -> int:
    try:
        n = int(v)
    except ValueError:
        raise argparse.ArgumentTypeError("正の整数で指定する")
    if n <= 0:
        raise argparse.ArgumentTypeError("正の整数で指定する")
    return n


def _parser():
    p = argparse.ArgumentParser(description="skill・command・agent の一覧全体の検査")
    p.add_argument("--target", required=True)
    p.add_argument("--home")
    p.add_argument("--rules")
    p.add_argument("--format", choices=("json", "text"), default="json")
    p.add_argument("--budget-chars", type=_positive_int)
    p.add_argument("--out")
    p.add_argument("--absolute-paths", action="store_true")
    return p


def _default_rules_path() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "..", "..", "_shared", "tool-and-description-rules.json")


def _validate(args, rules_path: str):
    if not os.path.isdir(args.target):
        raise InputError("--target が存在しないかディレクトリでない")
    if args.home and not os.path.isdir(args.home):
        raise InputError("--home が存在しないかディレクトリでない")
    if args.out:
        parent = os.path.dirname(os.path.abspath(args.out))
        if not os.path.isdir(parent):
            raise InputError("--out の親ディレクトリが存在しない")
        o = _real(parent)
        for label, root in (("target", args.target), ("home", args.home)):
            if root:
                t = _real(root)
                if o == t or o.startswith(t.rstrip(os.sep) + os.sep):
                    raise InputError(f"--out が {label} の中にある（読むだけの入力には書かない）")
        if os.path.lexists(args.out):
            raise InputError("--out が既にある（上書きしない。まだ無い名前にする）")


def _utf8_stream(stream) -> None:
    if hasattr(stream, "reconfigure"):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def main(argv=None, source_root=None) -> int:
    _utf8_stream(sys.stderr)
    _utf8_stream(sys.stdout)  # --help・usage も UTF-8 で出す（cp1252 の端末で落ちないように）
    args = _parser().parse_args(argv)
    try:
        rules_path = args.rules or _default_rules_path()
        _validate(args, rules_path)
        rules = load_rules(rules_path)
    except InputError as e:
        print(f"input error: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # 想定外の例外は 1 行だけを出す
        print(f"internal error: {type(e).__name__}: {str(e).replace(chr(10), ' ')}", file=sys.stderr)
        return 3
    try:
        src = source_root if source_root is not None else default_source_root()
        s = scan(args.target, args.home, src, rules["checks"]["R10"]["params"]["catalog_basenames"])
        entries = s["entries"]
        listing = effective_listing(entries)
        findings = (check_r01(entries, rules) + check_r02(entries, rules) + check_r03(entries, rules)
                    + check_r04(entries, rules) + check_r07(listing, args.budget_chars, rules)
                    + check_r08(entries, rules) + check_r09(entries, rules) + check_r10(s, rules)
                    + check_r11(entries, rules) + check_r12(s, rules))
        apply_external(findings, rules["external"])
        report = build_report(args, s, listing, findings, rules_path)
        text = render_text(report) if args.format == "text" else json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            _write_atomic(args.out, text)
        else:
            _utf8_stream(sys.stdout)
            sys.stdout.write(text)
        return 1 if report["summary"]["error"] else 0
    except Exception as e:  # 想定外の例外は 1 行だけを出す
        msg = str(e).replace("\n", " ")
        print(f"internal error: {type(e).__name__}: {msg}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
