import contextlib
import copy
from datetime import date
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

shared = Path('.claude/skills/_shared')
source = shared / 'anthropic-best-practices.json'
old = json.loads(source.read_text(encoding='utf-8'))
script = shared / 'scripts/anthropic_catalog.py'
def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
with tempfile.TemporaryDirectory() as temporary:
    base = Path(temporary)
    catalog = base / 'catalog'
    catalog.mkdir()
    kinds = {}
    order = []
    for item in old['principles']:
        identifier = item['id']
        order.append(identifier)
        kind = 'skills' if item['category'] == 'authoring' else item['category']
        kinds.setdefault(kind, []).append(identifier)
        attribution = old['sources'][item['source']]
        write(catalog / (identifier + '.json'), {**item, 'source_url': attribution['url'], 'fetched': attribution['fetched'], 'applies_to': ['fixture'], 'normativity': 'unverified'})
    kinds.update(agents=kinds['subagents'], commands=kinds['skills'])
    index = {'legacy': {k: v for k, v in old.items() if k != 'principles'}, 'order': order, 'by_kind': kinds}
    write(catalog / 'index.json', index)
    def run(*args, expected=0):
        # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
        process = subprocess.run([sys.executable, "-S", str(script), str(catalog), *map(str, args)], capture_output=True, text=True)
        assert process.returncode == expected, process.stderr
        return process
    run('--check', source)
    run('--render', base / 'a.json')
    run('--render', base / 'b.json')
    assert (base / 'a.json').read_bytes() == (base / 'b.json').read_bytes()
    paths = run('--resolve', '--kind', 'skills', '--id', kinds['rules'][0]).stdout.splitlines()
    assert len(paths) == len(kinds['skills']) + 1
    assert all(Path(path).is_absolute() for path in paths)
    assert run('--resolve', '--kind', 'commands').stdout == run('--resolve', '--kind', 'skills').stdout
    assert run('--resolve', '--kind', 'agents').stdout == run('--resolve', '--kind', 'subagents').stdout
    run('--resolve', '--kind', 'unknown', expected=1)
    run('--resolve', '--id', 'unknown.id', expected=1)
    run('--resolve', expected=1)
    write(catalog / 'index.json', {**index, 'order': [*order, order[0]]})
    assert 'duplicate IDs' in run('--check', source, expected=1).stderr
    write(catalog / 'index.json', index)
    first = catalog / (order[0] + '.json')
    item = json.loads(first.read_text(encoding='utf-8'))
    write(first, {**item, 'source_url': 'https:///missing-host'})
    assert 'missing HTTPS source URL' in run('--resolve', '--id', order[0], expected=1).stderr
    first.write_text('{"id": "duplicate", ' + json.dumps(item)[1:], encoding='utf-8')
    assert 'duplicate key id' in run('--resolve', '--id', order[0], expected=1).stderr
    write(first, {**item, 'quote': ''})
    assert 'invalid quote' in run('--resolve', '--id', order[0], expected=1).stderr
    for field in ('id', 'category', 'source', 'section', 'statement', 'quote', 'check'):
        write(first, {**item, field: ' '})
        assert f'invalid {field}' in run('--resolve', '--id', order[0], expected=1).stderr or (
            field == 'id' and 'ID does not match filename' in run('--resolve', '--id', order[0], expected=1).stderr), field
    write(first, item)
print('PASS: legacy parity, deterministic rendering, absolute path selection, empty/unknown/duplicate/missing-source rejection')

# ---- 共通の形（best-practice-catalog/v1。index.json と 1 原則 1 file）。値は架空で、期待値は手で書いた ----
sys.path.insert(0, str(script.parent.resolve()))
import anthropic_catalog  # noqa: E402

DEEP = "[" * 100_000 + "]" * 100_000
MARK = "zz-marker-zz"
PAGE = "https://example.com/docs/"
FULL, BARE = "hooks.alpha", "authoring.beta"
LEGACY = {"schema": "sot/v1", "fetched": "2026-10-01", "max_age_days": 30, "policy": "p", "refetch_when": ["r"],
          "used_by_index": {"u": ["x"]}}
NEW = {
    "index": {
        "schema": "best-practice-catalog/v1", "domain": "example-harness", "title": "Example",
        "sources": [
            {"id": "one", "title": "One", "publisher": "Example", "authority": "official-vendor",
             "retrieved_on": "2026-10-02", "max_age_days": 30, "read_status": "verbatim", "license": "unconfirmed",
             "url": PAGE + "one.md", "note": "n", "ext": {"page_url": PAGE + "one"}},
            {"id": "two", "title": "Two", "publisher": "Example", "authority": "official-vendor",
             "retrieved_on": "2026-10-03", "max_age_days": 30, "read_status": "verbatim", "license": "unconfirmed",
             "url": PAGE + "two.md", "ext": {"page_url": PAGE + "two"}}],
        "practices": [FULL, BARE],
        "ext": {"id_prefixes": ["authoring", "hooks"], "how_to_read": "h", "legacy": LEGACY}},
    FULL: {
        "id": FULL, "title": "Section A", "statement": "now", "check": "look", "normativity": "should",
        "evidence": [{"source_id": "one", "locator": PAGE + "one#a", "quote": "q one", "quote_kind": "verbatim"}],
        "ext": {"category": "hooks", "applies_to": ["b", "a"], "used_by": ["u"], "verified": True,
                "official_normativity": "requirement", "additional_section_urls": [PAGE + "one#b"],
                "normativity_note": "why", "note": "memo", "threshold": {"below": 5}, "legacy_statement": "before"}},
    BARE: {
        "id": BARE, "title": "Section B", "statement": "same", "check": "see", "normativity": "should",
        "evidence": [{"source_id": "two", "locator": PAGE + "two#b", "quote": "q two", "quote_kind": "verbatim"}],
        "ext": {"category": "authoring", "applies_to": ["a"], "used_by": [], "verified": False,
                "official_normativity": "recommendation"}},
}
OLD_ITEMS = {
    FULL: {
        "id": FULL, "category": "hooks", "source": "one", "section": "Section A", "statement": "before",
        "current_statement": "now", "quote": "q one", "check": "look", "verified": True, "used_by": ["u"],
        "source_url": PAGE + "one", "fetched": "2026-10-02", "applies_to": ["b", "a"], "normativity": "requirement",
        "section_url": PAGE + "one#a", "additional_section_urls": [PAGE + "one#b"], "normativity_note": "why",
        "note": "memo", "threshold": {"below": 5}},
    BARE: {
        "id": BARE, "category": "authoring", "source": "two", "section": "Section B", "statement": "same",
        "current_statement": "same", "quote": "q two", "check": "see", "verified": False, "used_by": [],
        "source_url": PAGE + "two", "fetched": "2026-10-03", "applies_to": ["a"], "normativity": "recommendation",
        "section_url": PAGE + "two#b"},
}
OLD = {"index": {"legacy": {**LEGACY, "sources": {"one": {}, "two": {}}}, "order": [FULL, BARE],
                 "by_kind": {"hooks": [FULL], "skills": [BARE], "commands": [BARE]}}, **OLD_ITEMS}
AGGREGATE = {
    **LEGACY,
    "sources": {"one": {"url": PAGE + "one", "fetched": "2026-10-02"},
                "two": {"url": PAGE + "two", "fetched": "2026-10-03"}},
    "principles": [
        {"id": FULL, "category": "hooks", "source": "one", "section": "Section A", "statement": "before",
         "quote": "q one", "check": "look", "verified": True, "used_by": ["u"], "note": "memo", "threshold": {"below": 5}},
        {"id": BARE, "category": "authoring", "source": "two", "section": "Section B", "statement": "same",
         "quote": "q two", "check": "see", "verified": False, "used_by": []}],
}


def put(holder, *keys_and_value):
    """入れ子の欄を 1 つ替える。put(x, "ext", "verified", 1) は x["ext"]["verified"] = 1。"""
    *keys, last, value = keys_and_value
    for key in keys:
        holder = holder[key]
    holder[last] = value


class SharedShape(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)

    def write(self, value, name="catalog"):
        """value の {file の名前: 中身} を、空のディレクトリへ書く。中身が文字列なら、そのまま書く。"""
        directory = self.base / name
        shutil.rmtree(directory, ignore_errors=True)
        directory.mkdir()
        for stem, content in value.items():
            text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            (directory / (stem + ".json")).write_text(text, encoding="utf-8")
        return directory

    def cli(self, directory, *args):
        """main を同じプロセスで動かす（試験の数が多く、起動を繰り返すと遅い。起動は上と下の別の試験が見る）。"""
        stdout, stderr, code = io.StringIO(), io.StringIO(), 0
        with mock.patch.object(sys, "argv", ["anthropic_catalog.py", str(directory), *map(str, args)]), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                anthropic_catalog.main()
            except SystemExit as stopped:
                code = stopped.code
        return subprocess.CompletedProcess(args, code, stdout.getvalue(), stderr.getvalue())

    def assert_exit(self, process, code):
        self.assertEqual(process.returncode, code, process.stdout + process.stderr)
        self.assertNotIn("Traceback", process.stderr)

    def changed(self, stem, *keys_and_value):
        value = copy.deepcopy(NEW)
        put(value[stem], *keys_and_value)
        return value

    def test_new_shape_loads_as_the_old_items(self):
        index, items = anthropic_catalog.load_catalog(self.write(NEW))
        self.assertEqual(items, OLD_ITEMS)
        self.assertEqual(list(items), [FULL, BARE])
        self.assertEqual(index["order"], [FULL, BARE])

    def test_new_shape_renders_the_same_aggregate(self):
        self.assertEqual(anthropic_catalog.render_legacy(*anthropic_catalog.load_catalog(self.write(NEW))), AGGREGATE)
        # 前の形からも同じ物ができる（比べる相手の手書きの誤りを見つける）
        self.assertEqual(anthropic_catalog.render_legacy(*anthropic_catalog.load_catalog(self.write(OLD))), AGGREGATE)

    def test_new_shape_keeps_the_judgment_digest(self):
        def digest(value):
            return anthropic_catalog.judgment_digest(anthropic_catalog.load_catalog(self.write(value))[1][FULL])

        same = digest(OLD)
        self.assertEqual(digest(NEW), same)
        for keys in (("statement", "x"), ("ext", "applies_to", ["a"]), ("ext", "official_normativity", "recommendation"),
                     ("ext", "normativity_note", "x"), ("ext", "additional_section_urls", []),
                     ("evidence", 0, "locator", PAGE + "one#z")):
            with self.subTest(changes=keys):
                self.assertNotEqual(digest(self.changed(FULL, *keys)), same)
        for stem, *keys in ((FULL, "ext", "note", "x"), (FULL, "evidence", 0, "quote", "x"),
                            (FULL, "ext", "legacy_statement", "x"), ("index", "sources", 0, "retrieved_on", "2026-10-04")):
            with self.subTest(keeps=keys):
                self.assertEqual(digest(self.changed(stem, *keys)), same)
        renamed = self.changed("index", "practices", ["hooks.other", BARE])
        renamed["hooks.other"] = {**renamed.pop(FULL), "id": "hooks.other"}
        item = anthropic_catalog.load_catalog(self.write(renamed))[1]["hooks.other"]
        self.assertNotEqual(anthropic_catalog.judgment_digest(item), same)

    def test_unverified_principle_may_lack_an_https_locator(self):
        value = self.changed(FULL, "ext", "official_normativity", "unverified")
        value[FULL]["evidence"][0]["locator"] = "Section A"
        item = anthropic_catalog.load_catalog(self.write(value))[1][FULL]
        self.assertEqual((item["normativity"], item["section_url"]), ("unverified", "Section A"))

    def test_new_shape_by_kind_is_computed(self):
        value = copy.deepcopy(NEW)
        for identifier, category in (("subagents.c", "subagents"), ("skills.a", "skills")):
            value[identifier] = {**copy.deepcopy(NEW[BARE]), "id": identifier}
            value[identifier]["ext"]["category"] = category
            value["index"]["practices"].append(identifier)
        index, _ = anthropic_catalog.load_catalog(self.write(value))
        self.assertEqual(index["by_kind"], {
            "hooks": [FULL], "skills": [BARE, "skills.a"], "commands": [BARE, "skills.a"],
            "subagents": ["subagents.c"], "agents": ["subagents.c"]})

    def test_new_shape_rejections(self):
        evidence = NEW[FULL]["evidence"][0]
        extra = {**copy.deepcopy(NEW), "hooks.extra": {**NEW[FULL], "id": "hooks.extra"}}
        missing = copy.deepcopy(NEW)
        del missing[BARE]
        upper = self.changed("index", "practices", ["Hooks.alpha", BARE])
        upper["Hooks.alpha"] = {**upper.pop(FULL), "id": "Hooks.alpha"}
        source = NEW["index"]["sources"][0]
        cases = [
            ("normativity: must", self.changed(FULL, "normativity", "must"), FULL, "normativity"),
            ("evidence 0 件", self.changed(FULL, "evidence", []), FULL, "evidence"),
            ("evidence 2 件", self.changed(FULL, "evidence", [evidence, evidence]), FULL, "evidence"),
            ("無い source_id", self.changed(FULL, "evidence", 0, "source_id", "three"), FULL, "source_id"),
            ("期限の日数の違い", self.changed("index", "sources", 1, "max_age_days", 31), "two", "max_age_days"),
            ("出典の重なり", self.changed("index", "sources", [source, source]), "one"),
            ("出典の ID の形", self.changed("index", "sources", 0, "id", "One"), "sources"),
            ("並びの重なり", self.changed("index", "practices", [FULL, BARE, FULL]), "duplicate IDs"),
            ("並びが空", self.changed("index", "practices", []), "practices"),
            ("余った file", extra, "hooks.extra"),
            ("足りない file", missing, BARE),
            ("大文字の ID", upper, "ID"),
            ("名前と違う id", self.changed(FULL, "id", "hooks.other"), FULL),
            ("https でない page_url", self.changed("index", "sources", 0, "ext", "page_url", "http://example.com/one"),
             "one", "page_url"),
            ("host の無い page_url", self.changed("index", "sources", 0, "ext", "page_url", "https:///one"), "one", "page_url"),
            ("https でない locator", self.changed(FULL, "evidence", 0, "locator", "Section A"), FULL, "locator"),
            ("日付の形", self.changed("index", "sources", 0, "retrieved_on", "2026-02-30"), "one", "retrieved_on"),
            ("日付の区切りが無い", self.changed("index", "sources", 0, "retrieved_on", "20261002"), "one", "retrieved_on"),
            ("日付が 1 桁", self.changed("index", "sources", 0, "retrieved_on", "2026-10-2"), "one", "retrieved_on"),
            ("index が配列", {**NEW, "index": [MARK]}, "not a JSON object"),
            ("index が null", {**NEW, "index": None}, "not a JSON object"),
            ("practices の重複キー", {**NEW, "index": '{"practices": [], ' + json.dumps(NEW["index"])[1:]}, "duplicate key practices"),
            ("schema の重複キー", {**NEW, "index": '{"schema": "x", ' + json.dumps(NEW["index"])[1:]}, "duplicate key schema"),
            ("規範性の列挙", self.changed(FULL, "ext", "official_normativity", "must"), FULL, "official_normativity"),
            ("適用先が空", self.changed(FULL, "ext", "applies_to", []), FULL, "applies_to"),
            ("verified の型", self.changed(FULL, "ext", "verified", "yes"), FULL, "verified"),
            ("重複キー", {**NEW, FULL: '{"id": "x", ' + json.dumps(NEW[FULL])[1:]}, "duplicate key id"),
            ("形の分からない index", {**NEW, "index": {"schema": "other/v1", "practices": [FULL, BARE]}}, "index"),
        ]
        cases += [("空白の " + str(keys[-1]), self.changed(FULL, *keys, " "), FULL, str(keys[-1]))
                  for keys in (("title",), ("statement",), ("check",), ("ext", "category"),
                               ("evidence", 0, "source_id"), ("evidence", 0, "quote"), ("evidence", 0, "locator"),
                               ("ext", "legacy_statement"),
                               ("ext", "normativity_note"), ("ext", "note"))]
        cases.append(("空白の id", self.changed(FULL, "id", " "), FULL))
        for name, value, *needles in cases:
            with self.subTest(name):
                process = self.cli(self.write(value), "--resolve", "--id", BARE)
                self.assert_exit(process, 1)
                self.assertEqual(process.stdout, "")
                for needle in needles:
                    self.assertIn(needle, process.stderr)

    def test_unexpected_error_is_one_line(self):
        stderr = io.StringIO()
        with mock.patch.object(anthropic_catalog, "load_catalog", side_effect=RuntimeError(MARK)), \
                mock.patch.object(sys, "argv", ["x", str(self.base), "--resolve", "--id", FULL]), \
                contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as stopped:
            anthropic_catalog.main()
        self.assertEqual(stopped.exception.code, 1)
        self.assertEqual(stderr.getvalue(), "catalog: internal error: RuntimeError\n")

    SOURCE = ("index", "sources", 0)
    TEXTS = ((FULL, "ext", "applies_to"), (FULL, "ext", "used_by"), (FULL, "ext", "additional_section_urls"))
    REQUIRED = (
        ("index", "practices"), ("index", "sources"), ("index", "ext"), ("index", "ext", "legacy"),
        ("index", "ext", "legacy", "max_age_days"), (*SOURCE, "id"), (*SOURCE, "retrieved_on"), (*SOURCE, "max_age_days"),
        (*SOURCE, "ext"), (*SOURCE, "ext", "page_url"),
        (FULL, "id"), (FULL, "title"), (FULL, "statement"), (FULL, "check"), (FULL, "evidence"), (FULL, "ext"),
        (FULL, "evidence", 0, "source_id"), (FULL, "evidence", 0, "locator"), (FULL, "evidence", 0, "quote"),
        (FULL, "ext", "category"), (FULL, "ext", "official_normativity"), (FULL, "ext", "applies_to"),
        (FULL, "ext", "used_by"), (FULL, "ext", "verified"))

    def assert_value_error(self, value, *needles):
        """import して呼ぶ gate が受ける ValueError で断り、文に欄の名前がある。"""
        with self.assertRaises(ValueError) as caught:
            anthropic_catalog.load_catalog(self.write(value))
        for needle in needles:
            self.assertIn(needle, str(caught.exception))

    def test_new_shape_missing_fields_are_value_errors(self):
        for *path, last in self.REQUIRED:
            with self.subTest(missing=(*path, last)):
                value = copy.deepcopy(NEW)
                holder = value
                for key in path:
                    holder = holder[key]
                del holder[last]
                self.assert_value_error(value, "invalid", last)

    def test_new_shape_errors_are_value_errors(self):
        optional = ((FULL, "ext", "additional_section_urls"), (FULL, "ext", "legacy_statement"),
                    (FULL, "ext", "normativity_note"), (FULL, "ext", "note"))
        other_rule = {  # 型は合い、別の決まりで断る物
            ("index", "practices"): (["x"], "index contains no IDs or an invalid ID"),
            (FULL, "id"): ("text", "ID does not match filename")}
        for place in (*self.REQUIRED, *optional, self.SOURCE, (FULL, "evidence", 0)):
            for wrong in (None, "text", 5, ["x"], {"x": 1}):
                if (place in self.TEXTS and wrong == ["x"]) or (wrong == "text" and place[-1] in (
                        "title", "statement", "check", "quote", "category", "legacy_statement", "normativity_note", "note")):
                    continue  # その欄の正しい形
                with self.subTest(place=place, wrong=wrong):
                    changed = copy.deepcopy(NEW)
                    put(changed, *place, wrong)
                    if other_rule.get(place, ("", ""))[0] == wrong:
                        self.assert_value_error(changed, other_rule[place][1])
                        continue
                    name = place[-1] if isinstance(place[-1], str) else {"index": "source", FULL: "evidence"}[place[0]]
                    self.assert_value_error(changed, "invalid", name)
        for stem in ("index", FULL):
            for wrong in (None, "text", 5, ["x"], {"x": 1}):
                with self.subTest(top=stem, wrong=wrong):
                    self.assert_value_error({**NEW, stem: json.dumps(wrong)}, stem)
        for *place, empty in (("index", "practices", []), (*self.SOURCE, "id", ""), (*self.SOURCE, "retrieved_on", ""),
                              (*self.SOURCE, "ext", "page_url", ""), (FULL, "ext", "official_normativity", ""),
                              ("index", "sources", [])):
            with self.subTest(empty=place):
                # 出典が 0 件なら、項目が指す出典が無い事で断る
                self.assert_value_error(self.changed(*place, empty), "invalid",
                                        "source_id" if place[-1] == "sources" else place[-1])
        both = self.changed("index", "ext", "legacy", "max_age_days", "30")
        for source in both["index"]["sources"]:
            source["max_age_days"] = "30"  # 2 か所が同じでも、整数でなければ誤り
        self.assert_value_error(both, "max_age_days")
        for field in ("used_by", "applies_to", "additional_section_urls"):
            with self.subTest(blank=field):
                self.assert_value_error(self.changed(FULL, "ext", field, [""]), "invalid ext." + field)

    def test_errors_that_the_gate_would_pass_are_value_errors(self):
        """gate が受けない RecursionError・AttributeError を、前の形を読む時も集約を読む時も外へ出さない。"""
        for name, shape in (("new", NEW), ("old", OLD)):
            for stem in ("index", FULL):
                with self.subTest(deep=stem, shape=name):
                    self.assert_value_error({**shape, stem: DEEP}, stem, "nested too deeply")
        with self.subTest("aggregate"), self.assertRaises(ValueError):
            anthropic_catalog.read_json(self.write({"aggregate": DEEP}) / "aggregate.json")
        for field in ("source_url", "section_url"):
            for wrong in (5, ["x"], None):
                with self.subTest(old=field, wrong=wrong):
                    self.assert_value_error({**OLD, FULL: {**OLD[FULL], field: wrong}}, FULL)

    def test_gate_blocks_on_a_deeply_nested_principle(self):
        """skill の採点の gate が、読めない原則を「評価できない」（3。hook は通す）でなく、不合格（1）にする。"""
        skills = self.base / "repo/.claude/skills"
        scripts = Path(".claude/skills/review-skill/scripts").resolve()
        rubric = {"schema": "skill-quality/v1", "pass_rule": {"min_score": 90, "must_pass_all": True}, "axes": [
            {"id": axis, "name": axis, "weight": 20, "criteria": [
                {"id": "C-" + axis, "name": axis, "weight": 20, "must_pass": False, "checks": ["c"], "principles": [FULL]}]}
            for axis in ("structure", "description", "instructions", "output", "practicality")]}
        (skills / "_shared").mkdir(parents=True)
        (skills / "probe").mkdir()
        (skills / "probe/SKILL.md").write_text("# Probe\n", encoding="utf-8")
        criteria = skills / "review-skill/criteria/skill-quality.json"
        criteria.parent.mkdir(parents=True)
        write(criteria, rubric)
        write(skills / "_shared/anthropic-best-practices.json", AGGREGATE)
        catalog = Path(shutil.copytree(self.write(OLD), skills / "_shared/anthropic-principles"))
        env = {k: v for k, v in os.environ.items() if not k.startswith("SKILL_REVIEW_") and k != "CLAUDE_PROJECT_DIR"}
        env["SKILL_REVIEW_NOW"] = "2026-10-10T00:00:00Z"

        def run(name, *args):
            return subprocess.run([sys.executable, "-S", str(scripts / name), "--repo-root", str(self.base / "repo"),
                                   *map(str, args)], capture_output=True, encoding="utf-8", env=env)

        manifest = self.base / "manifest.json"
        manifest.write_text(self.cli(catalog, "--review-manifest", criteria).stdout, encoding="utf-8")
        write(self.base / "result.json", {
            "axes": [{"id": axis["id"], "score": 20} for axis in rubric["axes"]], "score": 100, "verdict": "PASS",
            "must_pass_failures": [], "findings": [],
            "principle_evidence": [{"id": FULL, "source_url": PAGE + "one#a", "location": "SKILL.md:1"}]})
        digest = run("skill_review_gate.py", "--hash", "probe").stdout.strip()
        saved = run("append_skill_review_record.py", "--skill", "probe", "--expected-hash", digest, "--result-file",
                    self.base / "result.json", "--agent-id", "fixture", "--subagent-type", "readonly-reviewer",
                    "--model", "fixture", "--principle-manifest", manifest)
        self.assertEqual(saved.returncode, 0, saved.stdout + saved.stderr)
        before = run("skill_review_gate.py", "--all", "--strict")
        self.assertEqual(before.returncode, 0, before.stdout + before.stderr)  # 対照: 直す前は合格している
        (catalog / (FULL + ".json")).write_text(DEEP, encoding="utf-8")
        after = run("skill_review_gate.py", "--all", "--strict")
        self.assertEqual(after.returncode, 1, after.stdout[-500:] + after.stderr[-500:])
        self.assertIn("NEEDS_REVIEW: probe STALE", after.stdout)

    def test_new_shape_review_manifest(self):
        rubric = self.base / "rubric.json"

        def select(*identifiers):
            write(rubric, {"axes": [{"criteria": [{"principles": list(identifiers)}]}]})

        def manifest(value):
            process = self.cli(self.write(value), "--review-manifest", rubric)
            self.assert_exit(process, 0)
            return json.loads(process.stdout)

        select(BARE)
        self.assertEqual([entry["id"] for entry in manifest(NEW)["principles"]], [BARE])
        select(BARE, FULL)
        new, old = manifest(NEW), manifest(OLD)
        self.assertEqual([(entry["id"], entry["source_url"]) for entry in new["principles"]],
                         [(FULL, PAGE + "one#a"), (BARE, PAGE + "two#b")])
        self.assertEqual([entry["judgment_sha256"] for entry in new["principles"]],
                         [entry["judgment_sha256"] for entry in old["principles"]])
        process = self.cli(self.write(self.changed(FULL, "ext", "official_normativity", "unverified")),
                           "--review-manifest", rubric)
        self.assert_exit(process, 1)
        self.assertIn(FULL, process.stderr)

    def test_refetch_text_names_the_new_places(self):
        result = anthropic_catalog.freshness(AGGREGATE, date(2026, 12, 1))
        self.assertEqual(result["next"], "REFETCH")
        for phrase in ("出典の取得日", "引用", "legacy.fetched", "ext.legacy.fetched", "--render"):
            self.assertIn(phrase, result["next_text"])
        self.assertNotIn("項目の取得日", result["next_text"])

    def test_errors_do_not_echo_values(self):
        cases = [(FULL, "statement", [MARK]), (FULL, "evidence", 0, "quote", {"x": MARK}),
                 (FULL, "evidence", 0, "locator", "https://[%s]/" % MARK), (FULL, "evidence", 0, "source_id", MARK),
                 (FULL, "ext", "official_normativity", MARK), (FULL, "ext", "category", [MARK]),
                 ("index", "sources", 0, "ext", "page_url", "https://[%s]/" % MARK),
                 ("index", "sources", 0, "retrieved_on", MARK), ("index", "sources", 0, "max_age_days", MARK),
                 ("index", "sources", 0, "id", MARK.upper()), ("index", "schema", MARK)]
        for stem, *keys in cases:
            with self.subTest(keys=keys[:-1]):
                process = self.cli(self.write(self.changed(stem, *keys)), "--resolve", "--id", BARE)
                self.assert_exit(process, 1)
                self.assertNotIn(MARK, process.stderr.lower())
                self.assertIn({FULL: FULL, "index": "index"}[stem], process.stderr)

    def test_new_shape_runs_alone_under_python_S(self):
        alone = self.base / "alone"
        alone.mkdir()
        tool = Path(shutil.copy(script, alone))
        write(self.base / "aggregate.json", AGGREGATE)
        process = subprocess.run([sys.executable, "-S", str(tool), str(self.write(NEW)), "--check",
                                  str(self.base / "aggregate.json")], capture_output=True, encoding="utf-8")
        self.assert_exit(process, 0)

    def test_new_shape_resolve(self):
        value = copy.deepcopy(NEW)
        value["subagents.c"] = {**copy.deepcopy(NEW[BARE]), "id": "subagents.c"}
        value["subagents.c"]["ext"]["category"] = "subagents"
        value["index"]["practices"].append("subagents.c")
        directory = self.write(value)

        def paths(*args):
            process = self.cli(directory, "--resolve", *args)
            self.assert_exit(process, 0)
            return process.stdout.splitlines()

        def expected(*identifiers):
            return [(directory / (i + ".json")).resolve().as_posix() for i in identifiers]

        self.assertEqual(paths("--id", BARE, "--id", FULL), expected(FULL, BARE))
        self.assertEqual(paths("--kind", "commands"), expected(BARE))
        self.assertEqual(paths("--kind", "skills"), expected(BARE))
        self.assertEqual(paths("--kind", "agents"), expected("subagents.c"))
        self.assertEqual(paths("--kind", "subagents"), expected("subagents.c"))
        for args in (("--kind", "unknown"), ("--id", "unknown.id"), ()):
            with self.subTest(args):
                self.assert_exit(self.cli(directory, "--resolve", *args), 1)

    def test_new_shape_render_is_deterministic(self):
        directory, a, b = self.write(NEW), self.base / "a.json", self.base / "b.json"
        for target in (a, b):
            self.assert_exit(self.cli(directory, "--render", target), 0)
        self.assertEqual(a.read_bytes(), b.read_bytes())
        self.assertEqual(json.loads(a.read_text(encoding="utf-8")), AGGREGATE)
        self.assert_exit(self.cli(directory, "--check", a), 0)
        b.write_text(a.read_text(encoding="utf-8").replace("q one", "q uno"), encoding="utf-8")
        self.assert_exit(self.cli(directory, "--check", b), 1)


if __name__ == "__main__":
    unittest.main()
