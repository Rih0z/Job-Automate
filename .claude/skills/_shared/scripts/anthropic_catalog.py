"""Validate an Anthropic principle catalog, render its legacy JSON, and judge its freshness."""

import argparse
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlsplit


LEGACY_FIELDS = (
    "id", "category", "source", "section", "statement", "quote",
    "check", "verified", "used_by", "note", "threshold",
)
ID_PATTERN = re.compile(r"[a-z][a-z0-9-]*(?:\.[a-z0-9-]+)+")
SOURCE_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
# A fixed vocabulary keeps text from failed responses out of command lines and public records.
UNAVAILABLE_REASON = re.compile(r"http-[1-5][0-9]{2}|timeout|network|blocked")
NEXT_TEXT = {
    "HOLD": "判定を確定しない（合格にも不合格にもしない）。この出力を保留の記録に残し、unavailable のある出典を取得できてから動かし直す。",
    "REFETCH": "refetch が true の出典の url を取得し、その出典を指す原則と照らす。食い違いは直し、照合できた出典だけ項目の取得日を進める。"
               "sources の全部を照合できたら索引の legacy.fetched も進め、--render で集約を作り直してから動かし直す。"
               "取得できない出典は取得日を進めず、--unavailable 出典ID=理由（http-NNN・timeout・network・blocked）を付けて動かし直す。"
               "カタログを直さない担当は、照合の結果を報告に書いて依頼元に更新を頼み、直るまで判定を確定しない。",
    "UNVERIFIED": "保存版で判定してよい。報告に「公式現行版との突合未実施」と、この出力を残す。",
    "USE": "保存版で判定してよい。refetch_when の日付以外の条件に当たる時は、該当する出典を取得して照らし、"
           "取得できなければ --unavailable を付けて動かし直す。",
}


def read_json(path, digests=None):
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"{path}: duplicate key {key}")
            result[key] = value
        return result

    content = path.read_bytes()
    if digests is not None:
        digests[path] = hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest()
    return json.loads(content.decode("utf-8"), object_pairs_hook=unique_object)


def write_json(path, value):
    content = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    with tempfile.NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", newline="\n", delete=False,
    ) as temporary:
        temporary_path = Path(temporary.name)
        try:
            temporary.write(content)
            temporary.close()
            os.replace(temporary_path, path)
        finally:
            temporary.close()
            temporary_path.unlink(missing_ok=True)


def load_catalog(directory, digests=None):
    index = read_json(directory / "index.json")
    ids = index["order"]
    if not ids or any(not ID_PATTERN.fullmatch(identifier) for identifier in ids):
        raise ValueError("index contains no IDs or an invalid ID")
    if len(ids) != len(set(ids)):
        raise ValueError("index contains duplicate IDs")
    files = {path.stem for path in directory.glob("*.json")} - {"index"}
    if files != set(ids):
        raise ValueError(f"index/file mismatch: {sorted(files ^ set(ids))}")

    items = {}
    by_kind = {}
    for identifier in ids:
        item = read_json(directory / f"{identifier}.json", digests)
        if item["id"] != identifier:
            raise ValueError(f"{identifier}: ID does not match filename")
        for field in LEGACY_FIELDS[:7]:
            if not isinstance(item[field], str) or not item[field].strip():
                raise ValueError(f"{identifier}: invalid {field}")
        if not isinstance(item["verified"], bool):
            raise ValueError(f"{identifier}: invalid verified flag")
        for field in ("used_by", "applies_to"):
            values = item[field]
            if not isinstance(values, list) or any(not isinstance(value, str) or not value for value in values):
                raise ValueError(f"{identifier}: invalid {field}")
        if not item["applies_to"] or item["normativity"] not in (
            "requirement", "recommendation", "unverified",
        ):
            raise ValueError(f"{identifier}: missing or invalid applicability")
        source_url = urlsplit(item["source_url"])
        if source_url.scheme != "https" or not source_url.hostname:
            raise ValueError(f"{identifier}: missing HTTPS source URL")
        if item["normativity"] != "unverified":
            section_url = urlsplit(item.get("section_url", ""))
            if section_url.scheme != "https" or not section_url.hostname:
                raise ValueError(f"{identifier}: missing HTTPS section URL")
        if date.fromisoformat(item["fetched"]).isoformat() != item["fetched"]:
            raise ValueError(f"{identifier}: noncanonical fetch date")
        items[identifier] = item
        kind = "skills" if item["category"] == "authoring" else item["category"]
        by_kind.setdefault(kind, []).append(identifier)
    for kind, category in (("agents", "subagents"), ("commands", "skills")):
        if category in by_kind:
            by_kind[kind] = by_kind[category]
    if index["by_kind"] != by_kind:
        raise ValueError("target index differs from item categories")
    return index, items


def render_legacy(index, items):
    legacy = index["legacy"]
    sources = {key: dict(value) for key, value in legacy["sources"].items()}
    seen = {}
    principles = []
    for identifier, item in items.items():
        key = item["source"]
        attribution = {"url": item["source_url"], "fetched": item["fetched"]}
        if key in seen and seen[key] != attribution:
            raise ValueError(f"{identifier}: inconsistent attribution for {key}")
        seen[key] = attribution
        sources[key].update(attribution)
        principles.append({field: item[field] for field in LEGACY_FIELDS if field in item})
    return {**legacy, "sources": sources, "principles": principles}


def criteria_ids(criteria):
    """Read the official principle references in the skill rubric."""
    return {
        identifier
        for axis in criteria["axes"]
        for check in axis["criteria"]
        for identifier in check.get("principles", [])
    }


def judgment_digest(item):
    """Hash the source and content a reviewer uses, excluding cache metadata."""
    fields = {
        "id": item["id"],
        "statement": item.get("current_statement", item["statement"]),
        "applies_to": sorted(set(item["applies_to"])),
        "normativity": item["normativity"],
        "normativity_note": item.get("normativity_note", ""),
        "section_url": item["section_url"],
        "additional_section_urls": sorted(set(item.get("additional_section_urls", []))),
    }
    value = json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def review_manifest(directory, rubric):
    digests = {}
    index, items = load_catalog(directory, digests)
    selected = criteria_ids(read_json(rubric, digests))
    if not selected or selected - items.keys():
        raise ValueError(f"empty selection or unknown IDs: {sorted(selected - items.keys())}")
    entries = []
    for identifier in index["order"]:
        if identifier not in selected:
            continue
        item = items[identifier]
        if item["normativity"] == "unverified":
            raise ValueError(f"{identifier}: official source validation pending")
        path = directory / f"{identifier}.json"
        entries.append({
            "id": identifier,
            "sha256": digests[path],
            "judgment_sha256": judgment_digest(item),
            "source_url": item["section_url"],
        })
    return {"criteria_sha256": digests[rubric], "principles": entries}


def parse_unavailable(values):
    """Turn repeated SOURCE=REASON arguments into {source: reason}; never echo a rejected value."""
    result = {}
    for value in values:
        source, _, reason = value.partition("=")
        if not source or not UNAVAILABLE_REASON.fullmatch(reason):
            raise ValueError("--unavailable: 出典ID=理由 の形にし、理由は http-NNN・timeout・network・blocked のどれかにする")
        if source in result:
            raise ValueError("--unavailable: 同じ出典 ID を 2 回指定している")
        result[source] = reason
    return result


def age_in_days(fetched, today):
    if not isinstance(fetched, str) or not DATE_PATTERN.fullmatch(fetched):
        return None
    try:
        return (today - date.fromisoformat(fetched)).days
    except ValueError:
        return None


def freshness(legacy, today, unavailable=None):
    """Judge the legacy JSON and every source its principles cite, as of today (a UTC date)."""
    unavailable = unavailable or {}
    principles = legacy.get("principles", []) if isinstance(legacy, dict) else None
    sources = legacy.get("sources", {}) if isinstance(legacy, dict) else None
    if not isinstance(principles, list) or not isinstance(sources, dict):
        raise ValueError("legacy JSON needs a principles array and a sources object")
    cited = sorted({item["source"] for item in principles if "source" in item})
    # IDs go into line-based output (harness_check.sh), so a line break or tab must not pass.
    if any(not SOURCE_ID.fullmatch(identifier) for identifier in cited):
        raise ValueError("source IDs must be lowercase letters, digits and hyphens")
    if unavailable.keys() - set(cited):
        raise ValueError("--unavailable: 原則が指す出典に無い ID がある")
    limit = legacy.get("max_age_days")

    def judge(age):
        # A date written in local time can be one day ahead of UTC.
        if type(limit) is not int or limit < 1 or age is None or age < -1:
            return "invalid"
        return "expired" if age > limit else "fresh"

    top_age = age_in_days(legacy.get("fetched"), today)
    top = judge(top_age)
    rows = []
    for identifier in cited:
        source = sources.get(identifier, {})
        url, age = source.get("url"), age_in_days(source.get("fetched"), today)
        parts = urlsplit(url) if isinstance(url, str) else None
        status = judge(age) if parts and parts.scheme == "https" and parts.hostname else "invalid"
        rows.append({
            "id": identifier, "url": url, "fetched": source.get("fetched"), "age_days": age, "status": status,
            "refetch": top != "fresh" or status != "fresh", "unavailable": unavailable.get(identifier),
        })
    statuses = {top, *(row["status"] for row in rows)}
    status = next(name for name in ("invalid", "expired", "fresh") if name in statuses)
    if any(row["refetch"] and row["unavailable"] for row in rows):
        following = "HOLD"
    elif status != "fresh":
        following = "REFETCH"
    else:
        following = "UNVERIFIED" if unavailable else "USE"
    return {
        "today": today.isoformat(), "fetched": legacy.get("fetched"), "max_age_days": limit,
        "age_days": max((age for age in (top_age, *(row["age_days"] for row in rows)) if age is not None), default=None),
        "status": status, "next": following, "next_text": NEXT_TEXT[following],
        "refetch_when": legacy.get("refetch_when", []), "sources": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--check", type=Path, metavar="LEGACY_JSON")
    modes.add_argument("--render", type=Path, metavar="LEGACY_JSON")
    modes.add_argument("--resolve", action="store_true")
    modes.add_argument("--review-manifest", type=Path, metavar="CRITERIA")
    modes.add_argument("--freshness", action="store_true",
                       help="Judge the age of the legacy JSON given as catalog; read next_text for what to do.")
    parser.add_argument("--kind")
    parser.add_argument("--id", action="append", default=[])
    parser.add_argument("--criteria", type=Path, help="Resolve the IDs from the skill scoring rubric.")
    parser.add_argument("--unavailable", action="append", default=[], metavar="SOURCE=REASON",
                        help="A source that could not be fetched now: http-NNN, timeout, network or blocked.")
    args = parser.parse_args()
    if not args.resolve and (args.kind is not None or args.id or args.criteria):
        parser.error("--kind, --id and --criteria require --resolve")
    if args.unavailable and not args.freshness:
        parser.error("--unavailable requires --freshness")
    try:
        if args.freshness:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
            today = datetime.now(timezone.utc).date()
            result = freshness(read_json(args.catalog), today, parse_unavailable(args.unavailable))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        if args.review_manifest:
            print(json.dumps(review_manifest(args.catalog, args.review_manifest), indent=2))
            return
        index, items = load_catalog(args.catalog)
        legacy = render_legacy(index, items)
        if args.check and read_json(args.check) != legacy:
            raise ValueError("generated values differ from the legacy JSON")
        if args.render:
            write_json(args.render, legacy)
        if args.resolve:
            selected = set(args.id)
            if args.kind is not None:
                selected.update(index["by_kind"][args.kind])
            if args.criteria is not None:
                selected.update(criteria_ids(read_json(args.criteria)))
            if not selected or selected - items.keys():
                raise ValueError(f"empty selection or unknown IDs: {sorted(selected - items.keys())}")
            for identifier in items:
                if identifier in selected:
                    print((args.catalog / f"{identifier}.json").resolve().as_posix())
    except (KeyError, TypeError, ValueError, AttributeError, OSError) as error:
        parser.exit(1, f"catalog: {error}\n")


if __name__ == "__main__":
    main()
