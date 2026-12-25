#!/usr/bin/env python3
"""append_review_record.py — review-record/v1 を検証し .claude/review-history/ へ追記保存する。

使い方:
  python append_review_record.py <input.json>   # ファイルから読む
  python append_review_record.py -               # stdin から読む(JSON文字列をpipe)
  python append_review_record.py --check <input.json|->   # 検証だけして保存しない

検証NG(必須キー欠落・型不一致・合否と理由の食い違い・知らない欄)の場合は書き込まず、非ゼロ終了 + 欠落/不正フィールド一覧を stderr に出す。
検証OKの場合のみ .claude/review-history/<skill>/<YYYYMMDD-HHMMSS>__<target-slug>.json に書き込み、
書き込み先の絶対パスを stdout に1行で出す(呼び出し元スキルはこの標準出力をもって永続化完了とみなす)。
同じ名前の記録があれば末尾に -2、-3 … を付け、前の記録は上書きしない。

合否の決まり: PASS は blocking_findings(合格を止めた理由の一覧)が空、FAIL は 1 件以上の時だけ保存できる。
S/A/B/C/D(合否でない段階)は欄を書かない。欄の名前と verdict の語の正本は ../review-record.schema.json。
終了コード: 0 = 保存した(--check は検証OK)、1 = 記録が不正、2 = 引数の誤り・入力か schema が読めない・保存に失敗した。

依存: Python標準ライブラリのみ(jsonschema等の外部パッケージを追加しない)。
"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

# Windows のコンソールコードページ(cp1252等)だと日本語 print() で UnicodeEncodeError になるため強制 UTF-8
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")
# stdin も UTF-8 で読む（UTF-8 モードでない日本語版 Windows では
# 既定が cp932 になり、日本語を含む record が文字化けして保存を拒否していた）
if hasattr(sys.stdin, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8")

SCHEMA_CONST = "review-record/v1"
REQUIRED_TOP = ["schema", "skill", "reviewed_at", "target", "verdict", "summary"]
REPO_ROOT = Path(__file__).resolve().parents[4]  # .claude/skills/_shared/scripts/<this file> -> repo root
HISTORY_ROOT = REPO_ROOT / ".claude" / "review-history"
SCHEMA_PATH = Path(__file__).resolve().parents[1] / "review-record.schema.json"

# 合否でなく S/A/B/C/D の段階を verdict に書く skill。ほかの skill は PASS か FAIL だけを書く
RANK_SKILLS = {"research-deliverable-review"}
# criteria[].result に書ける語(正規表現)。載っていない PASS/FAIL の skill は pass か fail。S〜D の skill は見ない
RESULT_WORDS = {"mcp-server-review": "PASS|FAIL|N/A", "slide-clarity-review": r"[0-9]+(\.[0-9]+)?/[0-9]+"}
# その skill だけが書ける欄。ほかの skill の記録では知らない欄として扱う
SKILL_ONLY_FIELDS = {"slide-clarity-review": {
    "not_applicable", "undetermined", "score_mode", "reviewer_axis_scores", "axis_basis", "derived_axis_scores", "story_findings", "sha256"}}


def load_input(arg: str) -> str:
    if arg == "-":
        return sys.stdin.read()
    return Path(arg).read_text(encoding="utf-8")


def unique_keys(pairs: list) -> dict:
    """同じ欄が 2 回ある JSON は、先に書いた指摘が黙って消えるので断る。"""
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("the same key appears twice in one object")
    return obj


def load_schema() -> dict:
    """読めない時と、必要なキーが無い時は ValueError か OSError。"""
    try:
        props = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))["properties"]
        return {"record": set(props), "target": set(props["target"]["properties"]),
                "criteria": set(props["criteria"]["items"]["properties"]), "verdicts": list(props["verdict"]["enum"])}
    except (ValueError, KeyError, TypeError) as e:
        raise ValueError(f"schema を読めない: {SCHEMA_PATH}: {e!r}") from e


def unknown_fields(record: dict, known: dict) -> list:
    """決まった欄に無い欄。指摘を決まりの無い欄に書いて合格にする道を塞ぐ。"""
    others = set().union(*(f for s, f in SKILL_ONLY_FIELDS.items() if s != record.get("skill")))
    parts = [("", record, known["record"])]
    if isinstance(record.get("target"), dict):
        parts.append(("target.", record["target"], known["target"]))
    if isinstance(record.get("criteria"), list):
        parts += [(f"criteria[{i}].", c, known["criteria"]) for i, c in enumerate(record["criteria"]) if isinstance(c, dict)]
    return [f"unknown field: {prefix}{key}" for prefix, obj, names in parts for key in obj if key not in names - others]


def verdict_errors(record: dict, verdicts: list) -> list:
    """verdict と blocking_findings の食い違い。合否は blocking_findings の件数だけで決まる。"""
    skill, verdict = record.get("skill"), record.get("verdict")
    if not isinstance(skill, str) or not isinstance(verdict, str) or not verdict:
        return []  # 欠落と型は validate が出す
    allowed = [v for v in verdicts if (v in ("PASS", "FAIL")) != (skill in RANK_SKILLS)]
    if verdict not in allowed:
        return [f"verdict of {skill} must be one of {'/'.join(allowed)}, got: {verdict!r}"]
    if skill in RANK_SKILLS:
        return ["blocking_findings must be absent: this verdict is a rank, not pass/fail"] if "blocking_findings" in record else []
    if "blocking_findings" not in record:
        return ["missing required field: blocking_findings (PASS: empty array, FAIL: every reason that blocked the pass)"]
    blocking = record["blocking_findings"]
    if not isinstance(blocking, list) or not all(isinstance(b, str) and b.strip() for b in blocking):
        return ["blocking_findings must be an array of non-empty strings"]
    errors, words = [], RESULT_WORDS.get(skill, "pass|fail")
    if (verdict == "FAIL") != bool(blocking):
        errors.append(f"verdict is {verdict} but blocking_findings has {len(blocking)} item(s)")
    criteria = record["criteria"] if isinstance(record.get("criteria"), list) else []
    if not criteria:
        errors.append(f"criteria of {skill} must have at least one item")
    ids = [c["id"] for c in criteria if isinstance(c, dict) and isinstance(c.get("id"), str)]
    errors += [f"criteria id appears more than once: {i!r}" for i in sorted(set(ids)) if ids.count(i) > 1]
    for i, c in enumerate(criteria):
        if not isinstance(c, dict) or not isinstance(c.get("result"), str):
            continue  # 欠落と型は validate が出す
        if not re.fullmatch(words, c["result"]):
            errors.append(f"criteria[{i}].result of {skill} must match {words}, got: {c['result']!r}")
        # mcp-server-review の合否の決まりだけは、直さない理由が妥当な should の FAIL を残した合格を認める
        elif verdict == "PASS" and c["result"].lower() == "fail" and not (
                skill == "mcp-server-review" and isinstance(c.get("summary"), str) and c["summary"].strip()):
            errors.append(f"verdict is PASS but criteria {c.get('id')!r} is {c['result']!r}")
    return errors


def validate(record: dict) -> list:
    if not isinstance(record, dict):
        return ["record must be an object"]
    known = load_schema()
    errors = unknown_fields(record, known) + verdict_errors(record, known["verdicts"])
    for key in REQUIRED_TOP:
        if key not in record or record[key] in (None, ""):
            errors.append(f"missing required field: {key}")

    if record.get("schema") not in (None, SCHEMA_CONST):
        errors.append(f"schema must be '{SCHEMA_CONST}', got: {record.get('schema')!r}")

    skill = record.get("skill")
    if skill is not None and not isinstance(skill, str):
        errors.append("skill must be a string")
    elif skill and not re.fullmatch(r"[a-z0-9][a-z0-9-]*", skill):
        errors.append(f"skill must be a skill name (a-z, 0-9, -), got: {skill!r}")

    target = record.get("target")
    if target is not None:
        if not isinstance(target, dict):
            errors.append("target must be an object")
        else:
            if "description" not in target or not target.get("description"):
                errors.append("target.description is required and must be non-empty")
            if not isinstance(target.get("description"), (str, type(None))):
                errors.append("target.description must be a string")
            path_or_url = target.get("path_or_url")
            if path_or_url is not None and not isinstance(path_or_url, str):
                errors.append("target.path_or_url must be a string or null")

    reviewed_at = record.get("reviewed_at")
    if reviewed_at is not None:
        try:
            datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            errors.append(f"reviewed_at must be ISO8601, got: {reviewed_at!r}")

    verdict = record.get("verdict")
    if verdict is not None and not isinstance(verdict, str):
        errors.append("verdict must be a string")

    summary = record.get("summary")
    if summary is not None and not isinstance(summary, str):
        errors.append("summary must be a string")

    score = record.get("score")
    if score is not None and (isinstance(score, bool) or not isinstance(score, (int, float))
                              or not abs(score) <= sys.float_info.max):
        errors.append("score must be a finite number or null")

    for str_array_field in ("sources_cited", "prior_records_referenced"):
        if str_array_field in record and isinstance(record[str_array_field], list):
            for i, v in enumerate(record[str_array_field]):
                if not isinstance(v, str):
                    errors.append(f"{str_array_field}[{i}] must be a string")
        elif str_array_field in record and not isinstance(record[str_array_field], list):
            errors.append(f"{str_array_field} must be an array if present")

    if "criteria" in record and not isinstance(record["criteria"], list):
        errors.append("criteria must be an array if present")
    elif "criteria" in record and isinstance(record["criteria"], list):
        for i, c in enumerate(record["criteria"]):
            if not isinstance(c, dict):
                errors.append(f"criteria[{i}] must be an object")
                continue
            if "id" not in c or not c.get("id"):
                errors.append(f"criteria[{i}].id is required")
            if not isinstance(c.get("id"), (str, type(None))):
                errors.append(f"criteria[{i}].id must be a string")
            if "result" not in c or c.get("result") in (None, ""):
                errors.append(f"criteria[{i}].result is required")
            elif not isinstance(c["result"], str):
                errors.append(f"criteria[{i}].result must be a string")
            for field in ("name", "summary"):
                if not isinstance(c.get(field), (str, type(None))):
                    errors.append(f"criteria[{i}].{field} must be a string or null")
            source_urls = c.get("source_urls")
            if source_urls is not None:
                if not isinstance(source_urls, list):
                    errors.append(f"criteria[{i}].source_urls must be an array if present")
                else:
                    for j, u in enumerate(source_urls):
                        if not isinstance(u, str):
                            errors.append(f"criteria[{i}].source_urls[{j}] must be a string")

    return errors


def slugify(text: str, max_len: int = 60) -> str:
    slug = re.sub(r"[^a-zA-Z0-9\-]+", "-", text.strip()).strip("-").lower()
    slug = re.sub(r"-{2,}", "-", slug)
    return (slug or "untitled")[:max_len]


def save_record(record: dict, history_root) -> tuple:
    """検証して <history_root>/<skill>/ へ保存する。戻り値は (パス, [])、不正なら保存せず (None, 理由の一覧)。"""
    errors = validate(record)
    if errors:
        return None, errors
    rec = {"criteria": [], "sources_cited": [], "prior_records_referenced": [], "score": None, **record}
    data = (json.dumps(rec, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    name = f"{ts}__{slugify(rec['target']['description'])}"
    out_dir = Path(history_root) / rec["skill"]
    out_dir.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        out_path = out_dir / (f"{name}.json" if n == 1 else f"{name}-{n}.json")
        try:
            f = open(out_path, "xb")  # 排他の新規作成。同じ秒の記録も、同時の保存も上書きしない
        except FileExistsError:
            n += 1
            continue
        try:
            with f:
                f.write(data)
        except BaseException:
            out_path.unlink()
            raise
        return out_path, []


def main() -> int:
    args = sys.argv[1:]
    check_only = args[:1] == ["--check"]
    if check_only:
        args = args[1:]
    if len(args) != 1:
        print("usage: append_review_record.py [--check] <input.json|->", file=sys.stderr)
        return 2
    try:
        raw = load_input(args[0])
    except (OSError, ValueError) as e:
        print(f"ERROR: cannot read input: {e}", file=sys.stderr)
        return 2
    try:
        record = json.loads(raw, object_pairs_hook=unique_keys)
    except (ValueError, RecursionError) as e:
        print(f"INVALID_JSON: {e}", file=sys.stderr)
        return 1

    try:
        path, errors = (None, validate(record)) if check_only else save_record(record, HISTORY_ROOT)
    except (OSError, ValueError) as e:
        print(f"ERROR: not saved: {e}", file=sys.stderr)
        return 2
    if errors:
        print("REJECTED: review-record/v1 validation failed:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("OK (not saved)" if check_only else str(path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
