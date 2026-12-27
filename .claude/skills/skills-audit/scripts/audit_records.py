#!/usr/bin/env python3
"""一括監査の結果を対象ごとに残し、途中から再開できるようにする（skills-audit のステップ 1・3・4）。

使い方（移植元のルートで動かす）:
  python audit_records.py status --target DIR
  python audit_records.py save --target DIR --target-sha256 H --basis-sha256 B --result-file FILE
  （どの対象の結果かは、FILE の format と name で決まる。対象の作者が付けた名前を、命令の文に入れないため）

- 済み（done）は、記録を正常に読めて、対象と基準の hash が今と両方一致した時だけ。それ以外は、理由を問わず
  未実施とする。やり直しは時間が掛かるだけだが、古い判定を今の判定と取り違えると、監査が誤るため。
- status は読むだけ。save が書くのは <移植元>/.tmp/skills-audit/ の下だけ。対象の中身は hash を取るだけで、
  実行しない。ネットワーク・外部コマンドを使わず、資格情報を読まない。
- 終了コード: 0 = できた、0 以外 = できなかった（標準エラーに理由。標準出力には何も出さない）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_shared" / "scripts"))

from anthropic_catalog import judgment_digest, load_catalog  # noqa: E402
from skill_roster_check import (  # noqa: E402
    InputError, _real, _scan_scope, _utf8_stream, _write_atomic, default_source_root, hash_file, walk_files,
)

KINDS = {"skill": "SKILL.md", "command": "command"}
VERDICTS = ("GOOD", "MIGRATE", "IMPROVE", "SPLIT")  # references/criteria.md の判定区分
BASIS_FILES = (
    ".claude/skills/skills-audit/references/criteria.md",
    ".claude/skills/skills-audit/references/audit-prompt.md",
    ".claude/agents/readonly-reviewer.md",
)
RECORDS = ".tmp/skills-audit"


def _digest(values: dict) -> str:
    """「名前 → 値」の JSON の sha256。"""
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode("utf-8")).hexdigest()


def _is_generated(_rel: str, name: str) -> bool:
    return name in ("__pycache__", ".DS_Store") or name.endswith(".pyc")


def target_sha256(entry: dict):
    """対象の hash。読めない file があれば None（＝未実施）。

    _scan_scope の hash は `_` か `.` で始まる file を飛ばし、_helper.py を直しても変わらないので使わない。
    """
    try:
        if entry["kind"] == "command":
            return hash_file(entry["abs"])
        return _digest({rel: hash_file(full) for full, rel in walk_files(entry["abs"], _is_generated)})
    except OSError:
        return None


def basis_sha256(source: Path) -> str:
    """監査エージェントに渡す基準の hash。原則は判定に使う欄だけを見るので、取得日の更新では変わらない。"""
    values = {rel: hash_file(str(source / rel)) for rel in BASIS_FILES}
    index, items = load_catalog(source / ".claude/skills/_shared/anthropic-principles")
    values.update({identifier: judgment_digest(items[identifier]) for identifier in index["by_kind"]["skills"]})
    return _digest(values)


def record_path(target: str, row: dict) -> str:
    """記録の場所（移植元からの相対パス）。同じ名前の対象が混ざらないように、ルートごとに分ける。"""
    root = hashlib.sha256(os.fsencode(_real(target))).hexdigest()[:12]
    return f"{RECORDS}/{root}/{row['kind']}-{row['name']}.json"


def load_record(path: Path):
    """正常に読めた記録だけを返す。それ以外は None。"""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        ok = record["result"]["verdict"] in VERDICTS and isinstance(record["saved_at"], str)
        return record if ok else None
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def _matches(record, row: dict) -> bool:
    return (record is not None and record.get("target_sha256") == row["target_sha256"]
            and record.get("basis_sha256") == row["basis_sha256"])


def _folders(target: str) -> tuple:
    if not os.path.isdir(target):
        raise InputError("--target が存在しないかディレクトリでない")
    return os.path.join(target, ".claude", "skills"), os.path.join(target, ".claude", "commands")


def status(source: Path, target: str) -> list:
    skills, commands = _folders(target)
    basis = basis_sha256(source)
    entries: list = []
    unread: list = []
    _scan_scope(target, "target", "project", entries, unread, skills, commands, "")
    for error in unread:  # 知らせるだけで 0 で終わる。呼ぶ側は、一覧に無い対象を未実施として監査する
        if error["type"] == "unreadable":
            print(f"warning: 読めないので一覧に入れていない: {error['relpath']}", file=sys.stderr)
    rows = []
    for entry in entries:
        row = {"kind": KINDS[entry["kind"]], "name": entry["name"], "path": entry["relpath"], "done": False,
               "target_sha256": target_sha256(entry), "basis_sha256": basis}
        record = record_path(target, row)
        if row["target_sha256"] and _matches(load_record(source / record), row):
            row.update(done=True, record=record)
        rows.append(row)
    return rows


def find_target(target: str, kind: str, name: str) -> dict:
    """1 件だけを探す。名前は、実際にディレクトリにある物と一致する時だけ受ける（親をたどる名前を断る）。"""
    skills, commands = _folders(target)
    is_skill = kind == KINDS["skill"]
    folder, child = (skills, name) if is_skill else (commands, name + ".md")
    path = os.path.join(folder, child)
    found = os.path.isdir(folder) and child in os.listdir(folder)
    if not found or not os.path.isfile(os.path.join(path, "SKILL.md") if is_skill else path):
        raise InputError("対象が見つからない")
    return {"kind": "skill" if is_skill else "command", "abs": path}


def read_result(path: str) -> dict:
    with open(path, encoding="utf-8-sig") as fh:
        result = json.load(fh)
    if not isinstance(result, dict):
        raise InputError("結果が JSON の object でない")
    if result.get("format") not in KINDS.values() or not isinstance(result.get("name"), str):
        raise InputError("結果の format か name の形が正しくない")
    if result.get("verdict") not in VERDICTS:
        raise InputError("結果の verdict が " + "・".join(VERDICTS) + " のどれでもない")
    evidence = result.get("evidence")
    if not isinstance(evidence, str) or not evidence.strip():
        raise InputError("結果の evidence が空か、文字列でない")
    return result


def save(source: Path, args) -> dict:
    result = read_result(args.result_file)
    row = {"kind": result["format"], "name": result["name"], "basis_sha256": basis_sha256(source),
           "target_sha256": target_sha256(find_target(args.target, result["format"], result["name"]))}
    if not row["target_sha256"] or (args.target_sha256, args.basis_sha256) != (row["target_sha256"],
                                                                              row["basis_sha256"]):
        raise InputError("hash が合わない（監査の間に対象か基準が変わったか、別の対象の答え）")
    record = record_path(args.target, row)
    old = load_record(source / record)
    if old is None:
        previous = None
    elif _matches(old, row):  # 同じ内容の保存の打ち直し。直す前の判定を消さない
        previous = old.get("previous")
    else:
        previous = {"verdict": old["result"]["verdict"], "saved_at": old["saved_at"],
                    "same_basis": old.get("basis_sha256") == row["basis_sha256"]}
    (source / record).parent.mkdir(parents=True, exist_ok=True)
    ignore = source / RECORDS / ".gitignore"  # 記録は対象の引用を含むので、commit されないようにする
    if not ignore.exists():
        _write_atomic(str(ignore), "*\n")
    _write_atomic(str(source / record), json.dumps({
        "target_sha256": row["target_sha256"], "basis_sha256": row["basis_sha256"],
        "saved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "result": result, "previous": previous}, ensure_ascii=False, indent=2) + "\n")
    return {"record": record, "previous": previous}


def _parser():
    p = argparse.ArgumentParser(description="一括監査の記録と再開")
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="対象ごとに、済みか未実施かを出す").add_argument("--target", required=True)
    c = commands.add_parser("save", help="監査の結果を 1 件残す")
    for flag in ("--target", "--target-sha256", "--basis-sha256", "--result-file"):
        c.add_argument(flag, required=True)
    return p


def _reason(e: Exception) -> str:
    """失敗の理由。例外の文には利用者名を含む絶対パスが入りうるので、自分で書いた文と file 名だけを出す。"""
    if isinstance(e, InputError):
        return str(e)
    if isinstance(e, OSError):
        return f"{type(e).__name__}: {e.strerror}: {os.path.basename(str(e.filename or ''))}"
    return f"{type(e).__name__}（基準か結果の file の形が正しくない）"


def main(argv=None, source_root=None) -> int:
    _utf8_stream(sys.stderr)
    _utf8_stream(sys.stdout)
    args = _parser().parse_args(argv)
    source = Path(source_root or default_source_root())
    try:
        out = status(source, args.target) if args.command == "status" else save(source, args)
        text = json.dumps(out, ensure_ascii=False, indent=2)
    except Exception as e:  # どの失敗も「できなかった」。呼ぶ側は未実施として監査を続ける
        print(f"error: {_reason(e)}", file=sys.stderr)
        return 1
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
