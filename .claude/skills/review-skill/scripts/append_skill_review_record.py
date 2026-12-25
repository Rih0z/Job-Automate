#!/usr/bin/env python3
"""append_skill_review_record.py — 別 agent（readonly-reviewer）のレビュー結果を skill-review-record/v1 として保存する（D2）。

使い方（メイン session が、レビュー開始前に skill_review_gate.py --hash SKILL で得た値を --expected-hash に渡す）:
  python append_skill_review_record.py --skill NAME --expected-hash HASH --result-file F \\
      --principle-manifest F2 --agent-id ID --subagent-type 起動したagentの名前 --model M [--unavailable 出典ID=理由 ...] [--repo-root R]

- reviewed_at は本 script が保存時の現在の UTC で付ける（呼び出し元は渡せない）。content_hash も保存時に実ファイルから再計算し、
  --expected-hash と違えば拒否する（レビュー中に編集された内容に PASS を付けない）。渡された値は保存しない。
- result は criteria の output_schema に沿った JSON。整合しない結果（PASS なのに must_pass_failures がある等）は拒否する。
  理由の無い FAIL（合格点以上・must_pass の不合格なし・high なし）と、決まりに無い欄も拒否する（save_errors。保存の時だけで、前からある記録には当てない）。
- --unavailable は、取得できなかった公式の出典（形は anthropic_catalog.py --freshness と同じ）。対象と古さを記録に残し、next が UNVERIFIED でない時（判定を確定できない・先に取り直す）は拒否する。
- 同一性キー（skill 名・content_hash・criteria の sha256・agent_id・result の sha256。渡した時だけ取得できない出典の ID と理由も）が既存記録と同じなら「記録済み」として成功扱い。
- 保存先: .claude/review-history/skill-review/SKILL/UTC日時-キー先頭8桁.json（排他作成）。
終了コード: 0 = 保存または記録済み / 1 = 検査で拒否（記録ファイルを作らない） / 2 = 引数不備。
stdout の 1 行目: SAVED 相対パス または ALREADY_RECORDED 相対パス。agent_id が unavailable のときは stderr に WARN を出す。
"""
import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import skill_review_lib as lib  # noqa: E402


def reject(msg):
    print("拒否: %s" % msg, file=sys.stderr)
    return 1


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def identity_key(skill, content_hash, crit_sha, agent_id, result, manifest=None, unavailable=None):
    parts = [skill, content_hash, crit_sha, agent_id, lib.sha256_hex(canonical(result).encode("utf-8"))]
    if manifest is not None:
        principles = manifest["principles"]
        if isinstance(principles, list) and all(
            isinstance(entry, dict) and "judgment_sha256" in entry for entry in principles
        ):
            manifest = {
                "criteria_sha256": manifest["criteria_sha256"],
                "principles": sorted(
                    ({key: entry[key] for key in ("id", "source_url", "judgment_sha256")}
                     for entry in principles),
                    key=lambda entry: entry["id"],
                ),
            }
        parts.append(manifest)
    if unavailable:
        parts.append({"unavailable": {row["id"]: row["unavailable"] for row in unavailable}})
    return lib.sha256_hex(canonical(parts).encode("utf-8"))


FIELDS = {
    "result": {"axes", "score", "verdict", "must_pass_failures", "findings", "principle_evidence"},
    "axes": {"id", "score", "evidence"},
    "findings": {"criterion_id", "severity", "location", "comment", "recurs"},
    "principle_evidence": {"id", "source_url", "location"},
}


def save_errors(result, min_score):
    """保存の時だけ断る誤りの一覧。validate_record を通った result に当てる。gate に入れると、前からある PASS の記録が失効する。"""
    errs = []
    if (result["verdict"] == "FAIL" and result["score"] >= min_score and not result["must_pass_failures"]
            and not any(f["severity"] == "high" for f in result["findings"])):
        errs.append("理由の無い FAIL（合格点以上で、must_pass の不合格も high の指摘も無い）")
    evidence = result.get("principle_evidence", [])
    if not isinstance(evidence, list) or not all(isinstance(e, dict) for e in evidence):
        errs.append("result.principle_evidence がオブジェクトの配列でない")
        evidence = []
    for name, items in (("result", [result]), ("axes", result["axes"]), ("findings", result["findings"]), ("principle_evidence", evidence)):
        unknown = sorted(set().union(*items) - FIELDS[name])
        if unknown:
            errs.append("%s に決まりに無い欄がある: %r" % (name, unknown))
    return errs


def main(argv):
    lib.reconfigure_stdio()
    ap = argparse.ArgumentParser(description="skill のレビュー記録を保存する")
    ap.add_argument("--repo-root")
    ap.add_argument("--skill", required=True)
    ap.add_argument("--expected-hash", required=True, help="レビュー開始時に skill_review_gate.py --hash で得た content_hash（必須）")
    ap.add_argument("--result-file", required=True)
    ap.add_argument("--principle-manifest", help="レビュー開始時に保存した公式原則一覧と SHA-256")
    ap.add_argument("--agent-id", required=True, help="Agent ツールの結果から転記する。取得できなければ unavailable")
    ap.add_argument("--subagent-type", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--reviewer-kind", default="subagent")
    ap.add_argument("--unavailable", action="append", default=[], metavar="出典ID=理由", help="取得できなかった公式の出典")
    a = ap.parse_args(argv)

    root = lib.resolve_root(a.repo_root, __file__)
    if not lib._NAME_RE.match(a.skill):
        return reject("skill 名が不正: %r" % a.skill)
    if a.skill not in lib.skill_names(root):
        return reject("skill が見つからない: %s" % a.skill)
    if a.reviewer_kind != "subagent":
        return reject("reviewer.kind は subagent のみ（自己レビュー・人手の記録は保存しない）: %r" % a.reviewer_kind)
    for flag, val in (("--agent-id", a.agent_id), ("--subagent-type", a.subagent_type), ("--model", a.model)):
        if not val.strip():
            return reject("%s が空" % flag)
    try:
        result = json.loads(Path(a.result_file).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return reject("result ファイルを UTF-8 の JSON として読めない: %s" % e)

    cur_hash, files, unreadable = lib.skill_content(root, a.skill)
    if cur_hash != a.expected_hash:
        return reject("content_hash が --expected-hash と違う（レビュー中に skill が編集された、または引数の誤り）。"
                      "現在の値で再レビューしてから保存する")
    crit_sha, crit_data, err = lib.criteria_info(root)
    if err or crit_data is None:
        return reject(err or "criteria を読めない")
    axes, min_score = lib.criteria_axes(crit_data)
    if axes is None:
        return reject("criteria に axes / pass_rule が無い")
    fetched, max_age, _expired, serr = lib.sot_status(root, lib.now_utc())
    if serr:
        return reject(serr)
    unavailable = []
    if a.unavailable:
        try:
            catalog = lib.catalog_module()
            found = catalog.freshness(lib.read_json(root / lib.SOT_REL), lib.now_utc().date(), catalog.parse_unavailable(a.unavailable))
        except ValueError as e:
            return reject(str(e))
        if found["next"] != "UNVERIFIED":
            return reject(found["next_text"])
        unavailable = [row for row in found["sources"] if row["unavailable"]]
    try:
        manifest = lib.principle_manifest(root)
        if manifest is not None:
            if not a.principle_manifest:
                return reject("--principle-manifest が必要")
            expected = json.loads(Path(a.principle_manifest).read_text(encoding="utf-8-sig"))
            if (
                not isinstance(expected, dict) or expected.get("criteria_sha256") != crit_sha
                or manifest["criteria_sha256"] != crit_sha
                or not lib.same_principles(expected.get("principles"), manifest["principles"])
            ):
                return reject("レビュー中に観点または公式原則が変わった。新しい版で再レビューする")
            evidence_error = lib.principle_evidence_error(result, manifest, a.skill, dict(files), Path(root))
            if evidence_error:
                return reject(evidence_error)
        elif a.principle_manifest:
            return reject("公式原則カタログが見つからない")
    except (OSError, ValueError, KeyError, TypeError) as e:
        return reject("公式原則を確認できない: %s" % e)

    reviewed_at = lib.now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
    rec = {
        "schema": lib.RECORD_SCHEMA,
        "skill": a.skill,
        "reviewed_at": reviewed_at,
        "target": {"files": [{"path": p, "sha256": s} for p, s in files], "content_hash": cur_hash},
        "criteria": {"file": lib.CRITERIA_REL, "sha256": crit_sha},
        "best_practices_snapshot": {"fetched": fetched, "max_age_days": max_age},
        "reviewer": {"kind": a.reviewer_kind, "subagent_type": a.subagent_type, "agent_id": a.agent_id, "model": a.model},
        "result": result,
    }
    if manifest is not None:
        rec["best_practices_snapshot"]["principles"] = manifest["principles"]
    if unavailable:
        rec["best_practices_snapshot"]["unavailable"] = unavailable
    errs = lib.validate_record(rec, axes, min_score) or save_errors(result, min_score)
    if errs:
        return reject("; ".join(errs))

    key = identity_key(a.skill, cur_hash, crit_sha, a.agent_id, result, manifest, unavailable)
    d = Path(root) / lib.HISTORY_REL / a.skill
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            old = json.loads(f.read_text(encoding="utf-8"))
            if lib.validate_record(old):
                continue
            old_principles = old["best_practices_snapshot"].get("principles")
            old_manifest = (
                {"criteria_sha256": old["criteria"]["sha256"], "principles": old_principles}
                if old_principles is not None else None
            )
            if identity_key(old["skill"], old["target"]["content_hash"], old["criteria"]["sha256"],
                            old["reviewer"]["agent_id"], old["result"], old_manifest,
                            old["best_practices_snapshot"].get("unavailable")) == key:
                print("ALREADY_RECORDED %s" % f.relative_to(root).as_posix())
                return 0
        except (OSError, ValueError, KeyError, TypeError):
            continue
    d.mkdir(parents=True, exist_ok=True)
    name = "%s-%s.json" % (reviewed_at.replace("-", "").replace(":", ""), key[:8])
    path = d / name
    try:
        with open(str(path), "x", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, indent=2) + "\n")
    except FileExistsError:
        return reject("同名の記録ファイルが既にある: %s" % name)
    print("SAVED %s" % path.relative_to(root).as_posix())
    if a.agent_id == "unavailable":
        print("WARN: reviewer.agent_id が unavailable（Agent の結果から転記できなかった）。gate --all に WARN が出る", file=sys.stderr)
    if unreadable:
        print("WARN: 読めないファイル %d 件を hash から除外した" % unreadable, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
