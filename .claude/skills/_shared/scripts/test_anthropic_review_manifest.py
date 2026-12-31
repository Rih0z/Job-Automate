import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

repo = Path.cwd()
scripts = repo / ".claude/skills/review-skill/scripts"
relative_skills = Path(".claude/skills")
shared_path = relative_skills / "_shared"
criteria_path = relative_skills / "review-skill/criteria/skill-quality.json"
catalog_script = repo / shared_path / "scripts/anthropic_catalog.py"

def run(script, *args, expected=0):
    # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
    result = subprocess.run([sys.executable, "-S", str(script), *map(str, args)], capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == expected, (result.returncode, result.stdout, result.stderr)
    return result.stdout

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    shared = root / shared_path
    shared.mkdir(parents=True)
    catalog = shared / "anthropic-principles"
    shutil.copytree(repo / shared_path / "anthropic-principles", catalog)
    shutil.copy(repo / shared_path / "anthropic-best-practices.json", shared)
    criteria = root / criteria_path
    criteria.parent.mkdir(parents=True)
    shutil.copy(repo / criteria_path, criteria)
    target = root / relative_skills / "probe"
    target.mkdir()
    (target / "SKILL.md").write_text("# Probe\n", encoding="utf-8")
    gate = scripts / "skill_review_gate.py"
    digest = run(gate, "--repo-root", root, "--hash", "probe").strip()
    manifest_file = root / "manifest.json"
    manifest_file.write_text(run(catalog_script, catalog, "--review-manifest", criteria), encoding="utf-8")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    result_file = root / "result.json"
    rubric = json.loads(criteria.read_text(encoding="utf-8"))
    result = {
        "axes": [{"id": axis["id"], "score": axis["weight"]} for axis in rubric["axes"]],
        "score": 100, "verdict": "PASS", "must_pass_failures": [], "findings": []
    }
    result_file.write_text(json.dumps(result), encoding="utf-8")
    append = scripts / "append_skill_review_record.py"
    args = (
        "--repo-root", root, "--skill", "probe", "--expected-hash", digest,
        "--result-file", result_file, "--agent-id", "fixture", "--subagent-type",
        "readonly-reviewer", "--model", "fixture",
    )
    run(append, *args, expected=1)
    run(append, *args, "--principle-manifest", manifest_file, expected=1)
    result["principle_evidence"] = [
        {"id": item["id"], "source_url": item["source_url"], "location": "SKILL.md:1"}
        for item in manifest["principles"]
    ]
    result_file.write_text(json.dumps(result), encoding="utf-8")
    entry = manifest["principles"][0]
    related = catalog / (entry["id"] + ".json")
    original = related.read_bytes()
    modified = json.loads(original)
    modified["statement"] = "Changed during review."
    related.write_text(json.dumps(modified), encoding="utf-8")
    run(append, *args, "--principle-manifest", manifest_file, expected=1)
    related.write_bytes(original)
    index = catalog / "index.json"
    index_bytes = index.read_bytes()
    dated = json.loads(index_bytes)
    for source in dated["sources"]:
        source["retrieved_on"] = "2001-01-01"
    index.write_text(json.dumps(dated), encoding="utf-8")
    assert run(append, *args, "--principle-manifest", manifest_file).startswith("SAVED ")
    assert run(append, *args, "--principle-manifest", manifest_file).startswith("ALREADY_RECORDED ")
    index.write_bytes(index_bytes)
    assert run(append, *args, "--principle-manifest", manifest_file).startswith("ALREADY_RECORDED ")
    def state():
        return json.loads(run(gate, "--repo-root", root, "--json"))["skills"]["probe"]["state"]
    assert state() == "PASS"
    unrelated = catalog / "rules.paths-only-frontmatter.json"
    unrelated.write_bytes(unrelated.read_bytes() + b" ")
    assert state() == "PASS"
    related.write_bytes(original + b" ")
    assert state() == "PASS"
    index.write_text(json.dumps(dated), encoding="utf-8")
    assert state() == "PASS"
    updated = json.loads(original)
    updated["statement"] = "Changed review guidance."
    related.write_text(json.dumps(updated), encoding="utf-8")
    assert state() == "STALE"
print("PASS: evidence, changed input rejection, deduplication and record staleness")
