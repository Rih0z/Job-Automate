"""要件台帳（requirements/v1）の CLI。Python 標準ライブラリのみ。

利用者の要望を原文のまま JSON に記録し、状態（pending → in-progress → passing / withdrawn）を
遷移表どおりに変える。要件・原文・テストを消せない形にし、手で編集された台帳は
`check --against <前の版>` で検出する。仕様は SKILL.md「台帳（requirements/v1）」。

終了コード: 0 成功 / 1 検証の失敗 / 2 引数の誤り。
"""
import argparse
import copy
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "requirements/v1"
KINDS = ("feature", "improvement", "bug")
PRIORITIES = ("P1", "P2", "P3")
STATES = ("pending", "in-progress", "passing", "withdrawn")
FIELDS = ("id", "text", "kind", "priority", "status", "added", "updated", "tests", "evidence", "reason")
# 文字列全体で照合する（fullmatch）。数字は ASCII の 0-9 だけ
ID_RE = re.compile(r"R-([0-9]{3,})")
TIME_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
OPEN_STATES = ("pending", "in-progress")

# CLI の 1 ステップで許す遷移
ALLOWED = {
    ("pending", "in-progress"), ("pending", "withdrawn"),
    ("in-progress", "pending"), ("in-progress", "in-progress"),
    ("in-progress", "passing"), ("in-progress", "withdrawn"),
    ("passing", "in-progress"),
}


class LedgerError(Exception):
    """台帳の検証の失敗（CLI では exit 1）。"""


class TransitionError(LedgerError):
    """遷移表や状態の条件による拒否。"""


# ---------------------------------------------------------------- 判定（ファイルに触れない）

def valid_time(s):
    """形（YYYY-MM-DDTHH:MM:SSZ）に加えて、暦として解釈できるか。"""
    if not isinstance(s, str) or not TIME_RE.fullmatch(s):
        return False
    try:
        datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def next_id(ledger):
    nums = [int(m.group(1)) for r in ledger.get("requirements", [])
            if isinstance(r, dict) and isinstance(r.get("id"), str) and (m := ID_RE.fullmatch(r["id"]))]
    return f"R-{(max(nums) + 1) if nums else 1:03d}"


def allowed(old_status, new_status):
    return (old_status, new_status) in ALLOWED


def reachable(old_status, new_status):
    """0 ステップ以上の遷移で到達できるか（check --against 用）。"""
    seen, frontier = {old_status}, [old_status]
    while frontier:
        cur = frontier.pop()
        for a, b in ALLOWED:
            if a == cur and b not in seen:
                seen.add(b)
                frontier.append(b)
    return new_status in seen


def normalize_test_path(p):
    s = p.replace("\\", "/")
    if s.startswith("/") or re.match(r"^[A-Za-z]:", s):
        raise ValueError(f"tests のパスは --root からの相対パスにする: {p}")
    parts = [part for part in s.split("/") if part not in ("", ".")]
    if ".." in parts:
        raise ValueError(f"tests のパスに .. を使わない: {p}")
    if not parts:
        raise ValueError(f"tests のパスが空: {p}")
    return "/".join(parts)


def _squash(text):
    return " ".join(text.split())


def add_requirement(ledger, text, kind, priority, now):
    if not isinstance(text, str) or not text.strip():
        raise LedgerError("text が空白だけ。要望の原文を渡す")
    new = copy.deepcopy(ledger)
    entry = {
        "id": next_id(ledger), "text": text, "kind": kind, "priority": priority or "P2",
        "status": "pending", "added": now, "updated": now,
        "tests": [], "evidence": None, "reason": None,
    }
    warnings = [
        f"同じ原文の open な要件がある: {r['id']}（重複かどうかを確かめる）"
        for r in ledger.get("requirements", [])
        if isinstance(r, dict) and r.get("status") in OPEN_STATES
        and isinstance(r.get("text"), str) and _squash(r["text"]) == _squash(text)
    ]
    new["requirements"].append(entry)
    return new, entry, warnings


def transition(entry, state, tests=None, evidence=None, reason=None, now=None, exists=None):
    cur = entry["status"]
    if not allowed(cur, state):
        raise TransitionError(f"{entry['id']}: {cur} → {state} は許されない遷移")
    if evidence is not None and not evidence.strip():
        raise TransitionError(f"{entry['id']}: --evidence が空白だけ（コマンドと出力を書く）")
    if cur == "passing" and state == "in-progress" and evidence is not None:
        raise TransitionError(f"{entry['id']}: 再オープンに --evidence は付けない（確かめ直してから付ける）")
    out = copy.deepcopy(entry)
    out["status"] = state
    changed = cur != state
    if tests:
        merged = list(out["tests"])
        for t in tests:
            try:
                n = normalize_test_path(t)
            except ValueError as e:
                raise TransitionError(f"{entry['id']}: {e}") from None
            if n not in merged:
                merged.append(n)
        if merged != out["tests"]:
            out["tests"] = merged
            changed = True
    if state in ("pending", "withdrawn") or (cur == "passing" and state == "in-progress"):
        out["evidence"] = None
    if evidence is not None and evidence != out["evidence"]:
        out["evidence"] = evidence
        changed = True
    if state == "withdrawn":
        if not reason or not reason.strip():
            raise TransitionError(f"{entry['id']}: withdrawn には --reason が要る")
        out["reason"] = reason
    if state == "passing":
        if not out["tests"]:
            raise TransitionError(f"{entry['id']}: passing には tests が 1 件以上要る")
        if exists is None:
            raise TypeError("passing の判定には exists（パスが実在するかを返す関数）を渡す")
        missing = [t for t in out["tests"] if not exists(t)]
        if missing:
            raise TransitionError(f"{entry['id']}: tests が実在しない: {', '.join(missing)}")
        if not out["evidence"] or not out["evidence"].strip():
            raise TransitionError(f"{entry['id']}: passing には --evidence（コマンドと出力）が要る")
    if not changed:
        return out
    out["updated"] = now
    return out


def _check_entry(r, exists):
    v = []
    rid = r.get("id") if isinstance(r, dict) else None
    tag = rid if isinstance(rid, str) else "(id 不明)"
    if not isinstance(r, dict):
        return [f"{tag}: 要件がオブジェクトでない"]
    missing = [f for f in FIELDS if f not in r]
    if missing:
        return [f"{tag}: 必須欄が無い: {', '.join(missing)}"]
    if not isinstance(rid, str) or not ID_RE.fullmatch(rid):
        v.append(f"{tag}: id の形が R-001 の形でない")
    if not isinstance(r["text"], str) or not r["text"].strip():
        v.append(f"{tag}: text が空")
    if r["kind"] not in KINDS:
        v.append(f"{tag}: kind が {KINDS} のどれでもない")
    if r["priority"] not in PRIORITIES:
        v.append(f"{tag}: priority が {PRIORITIES} のどれでもない")
    if r["status"] not in STATES:
        v.append(f"{tag}: status が {STATES} のどれでもない")
    for f in ("added", "updated"):
        if not valid_time(r[f]):
            v.append(f"{tag}: {f} が YYYY-MM-DDTHH:MM:SSZ の形でない")
    tests_ok = isinstance(r["tests"], list) and all(isinstance(t, str) for t in r["tests"])
    if not tests_ok:
        v.append(f"{tag}: tests が文字列の配列でない")
    else:
        for t in r["tests"]:
            try:
                normalize_test_path(t)
            except ValueError as e:
                v.append(f"{tag}: {e}")
    for f in ("evidence", "reason"):
        if r[f] is not None and not isinstance(r[f], str):
            v.append(f"{tag}: {f} が文字列か null でない")
    st = r["status"]
    if r["evidence"] is not None and st not in ("in-progress", "passing"):
        v.append(f"{tag}: {st} の要件に evidence がある")
    if r["reason"] is not None and st != "withdrawn":
        v.append(f"{tag}: {st} の要件に reason がある")
    if st == "passing":
        if not tests_ok or not r["tests"]:
            v.append(f"{tag}: passing なのに tests が無い")
        elif any(not exists(normalize_test_path(t)) for t in r["tests"] if _safe(t)):
            v.append(f"{tag}: passing の tests が実在しない")
        if not isinstance(r["evidence"], str) or not r["evidence"].strip():
            v.append(f"{tag}: passing なのに evidence が無い")
    if st == "withdrawn" and (not isinstance(r["reason"], str) or not r["reason"].strip()):
        v.append(f"{tag}: withdrawn なのに reason が無い")
    return v


def _safe(t):
    try:
        normalize_test_path(t)
        return True
    except ValueError:
        return False


def _norm_tests(r):
    tests = r.get("tests") if isinstance(r, dict) else None
    if not isinstance(tests, list):
        return set()
    return {normalize_test_path(t) for t in tests if isinstance(t, str) and _safe(t)}


def validate(ledger, exists, old=None):
    v = []
    if not isinstance(ledger, dict) or ledger.get("schema") != SCHEMA:
        v.append(f"schema が {SCHEMA} でない")
    reqs = ledger.get("requirements") if isinstance(ledger, dict) else None
    if not isinstance(reqs, list):
        return v + ["requirements が配列でない"]
    seen = set()
    for r in reqs:
        v.extend(_check_entry(r, exists))
        rid = r.get("id") if isinstance(r, dict) else None
        if isinstance(rid, str):
            if rid in seen:
                v.append(f"{rid}: id が重複している")
            seen.add(rid)
    if old is not None:
        cur = {r["id"]: r for r in reqs if isinstance(r, dict) and isinstance(r.get("id"), str)}
        for o in old.get("requirements", []):
            if not isinstance(o, dict) or o.get("status") not in STATES or not isinstance(o.get("id"), str):
                v.append(f"前の版の要件の形が壊れている: {str(o)[:60]}")
                continue
            oid = o.get("id")
            n = cur.get(oid)
            if n is None:
                v.append(f"{oid}: 前の版にあった要件が消えている")
                continue
            if n.get("text") != o.get("text"):
                v.append(f"{oid}: 原文（text）が書き換えられている")
            if n.get("kind") != o.get("kind"):
                v.append(f"{oid}: kind が書き換えられている")
            lost = _norm_tests(o) - _norm_tests(n)
            if lost:
                v.append(f"{oid}: tests の要素が消えている: {', '.join(sorted(lost))}")
            if o.get("status") in STATES and n.get("status") in STATES and not reachable(o["status"], n["status"]):
                v.append(f"{oid}: {o['status']} → {n['status']} には到達できない（withdrawn は戻せない）")
    return v


# ---------------------------------------------------------------- CLI（ファイルの読み書き）

def _now_arg(s):
    if not valid_time(s):
        raise argparse.ArgumentTypeError("--now は YYYY-MM-DDTHH:MM:SSZ の形で渡す")
    return s


def _load(path, what="台帳"):
    if not path.exists():
        raise LedgerError(f"{what}が無い: {path}（台帳なら init を先に実行する）")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise LedgerError(f"{what}を読めない: {path}: {e}")
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise LedgerError(f"{what}の JSON が読めない: {path}: {e}")
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("requirements"), list):
        raise LedgerError(f"{what}の schema が {SCHEMA} でない: {path}")
    return data


def _require_shape(data):
    """add・status・list の前に、check と同じ検査（tests の実在を除く）をかける。

    transition が前提にする欄と型を先に保証し、壊れた台帳に書き足さない。
    """
    violations = validate(data, lambda _p: True)
    if violations:
        raise LedgerError(f"台帳に違反が {len(violations)} 件ある（check で確かめて直す）: {violations[0]}")
    return data


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".requirements-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--ledger", default="docs/requirements.json")
    common.add_argument("--root", default=".")
    common.add_argument("--now", type=_now_arg, default=None, help="時刻の注入（テスト用）")
    p = argparse.ArgumentParser(prog="requirements_ledger.py", description="要件台帳（requirements/v1）")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", parents=[common])
    a = sub.add_parser("add", parents=[common])
    a.add_argument("--text", required=True)
    a.add_argument("--kind", required=True, choices=KINDS)
    a.add_argument("--priority", choices=PRIORITIES)
    s = sub.add_parser("status", parents=[common])
    s.add_argument("id")
    s.add_argument("state", choices=STATES)
    s.add_argument("--tests", nargs="+")
    s.add_argument("--evidence")
    s.add_argument("--reason")
    l = sub.add_parser("list", parents=[common])
    l.add_argument("--open", action="store_true")
    c = sub.add_parser("check", parents=[common])
    c.add_argument("--against")
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = _parser()
    args = parser.parse_args(argv)
    if args.cmd == "status":
        if args.reason is not None and args.state != "withdrawn":
            parser.error("--reason は withdrawn の時だけ付ける")
        if (args.tests or args.evidence is not None) and args.state not in ("in-progress", "passing"):
            parser.error("--tests と --evidence は in-progress か passing の時だけ付ける")
    now = args.now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    path = Path(args.ledger)
    root = Path(args.root)

    def exists(t):
        return (root / t).exists()

    try:
        if args.cmd == "init":
            if path.exists():
                raise LedgerError(f"台帳は既にある（上書きしない）: {path}")
            _save(path, {"schema": SCHEMA, "requirements": []})
            print(f"作成: {path}")
        elif args.cmd == "add":
            if not args.text.strip():
                raise LedgerError("text が空白だけ。要望の原文を渡す")
            data = _require_shape(_load(path))
            data, entry, warnings = add_requirement(data, args.text, args.kind, args.priority, now)
            for w in warnings:
                print(f"警告: {w}", file=sys.stderr)
            _save(path, data)
            print(entry["id"])
        elif args.cmd == "status":
            data = _require_shape(_load(path))
            idx = next((i for i, r in enumerate(data["requirements"]) if r.get("id") == args.id), None)
            if idx is None:
                raise LedgerError(f"要件が無い: {args.id}")
            new = transition(data["requirements"][idx], args.state, tests=args.tests,
                             evidence=args.evidence, reason=args.reason, now=now, exists=exists)
            data["requirements"][idx] = new
            _save(path, data)
            print(f"{new['id']}\t{new['status']}")
        elif args.cmd == "list":
            data = _require_shape(_load(path))
            for r in data["requirements"]:
                if args.open and r.get("status") not in OPEN_STATES:
                    continue
                text = " ".join(str(r.get("text", "")).splitlines())
                print(f"{r.get('id')}\t{r.get('status')}\t{r.get('priority')}\t{text}")
        elif args.cmd == "check":
            data = _load(path)
            old = _load(Path(args.against), "前の版") if args.against else None
            violations = validate(data, exists, old=old)
            for v in violations:
                print(v)
            if violations:
                return 1
            print("OK")
    except LedgerError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
