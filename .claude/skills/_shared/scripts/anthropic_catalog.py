"""Validate an Anthropic principle catalog and render its legacy JSON."""

import argparse
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit


LEGACY_FIELDS = (
    "id", "category", "source", "section", "statement", "quote",
    "check", "verified", "used_by", "note",
)
ID_PATTERN = re.compile(r"[a-z][a-z0-9-]*(?:\.[a-z0-9-]+)+")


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
            if not isinstance(item[field], str) or (field != "quote" and not item[field]):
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--check", type=Path, metavar="LEGACY_JSON")
    modes.add_argument("--render", type=Path, metavar="LEGACY_JSON")
    modes.add_argument("--resolve", action="store_true")
    modes.add_argument("--review-manifest", type=Path, metavar="CRITERIA")
    parser.add_argument("--kind")
    parser.add_argument("--id", action="append", default=[])
    parser.add_argument("--criteria", type=Path, help="Resolve the IDs from the skill scoring rubric.")
    args = parser.parse_args()
    if not args.resolve and (args.kind is not None or args.id or args.criteria):
        parser.error("--kind, --id and --criteria require --resolve")
    try:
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
