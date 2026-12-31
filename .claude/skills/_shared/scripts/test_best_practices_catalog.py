"""best_practices_catalog.py の試験（unittest）。

一時ディレクトリに repo の最小の木（登録簿・一般カタログ・課題台帳）を作り、--root で指して検査する。
fixture には一般名だけを使う。
"""

import contextlib
import copy
from datetime import date
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "best_practices_catalog.py"
# -S: 検査の script は標準ライブラリだけで動く。site-packages の .pth が起動のたびに重い package を読む環境があるので、読まない
PYTHON = [sys.executable, "-S"]
BP_REL = ".claude/skills/_shared/best-practices"
LEDGER_REL = ".claude/skills/_shared/compliance-status.json"
GENERAL_REL = BP_REL + "/general/vc.json"
LEGACY_REL = ".claude/skills/foo/criteria/legacy.json"
LEGACY_DIR_REL = ".claude/skills/_shared/legacy-dir"
SPLIT_REL = ".claude/skills/_shared/split"


def load_module():
    spec = importlib.util.spec_from_file_location("best_practices_catalog", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_source(**overrides):
    value = {
        "id": "s1",
        "title": "Example Spec",
        "publisher": "Example Org",
        "authority": "specification",
        "retrieved_on": "2026-11-01",
        "max_age_days": 365,
        "read_status": "verbatim",
        "license": "CC BY 3.0",
        "url": "https://example.org/spec",
    }
    value.update(overrides)
    return value


def make_practice(**overrides):
    value = {
        "id": "vc.small-changes",
        "title": "変更を小さく分ける",
        "statement": "1 つの変更は 1 つのことだけを扱う。",
        "check": "差分が 1 つの目的に収まっているかを見る。",
        "normativity": "should",
        "evidence": [
            {"source_id": "s1", "locator": "Summary", "quote": "keep it small", "quote_kind": "verbatim"},
        ],
    }
    value.update(overrides)
    return value


def make_catalog(**overrides):
    value = {
        "schema": "best-practice-catalog/v1",
        "domain": "vc",
        "title": "Version control",
        "sources": [make_source()],
        "practices": [make_practice()],
    }
    value.update(overrides)
    return value


def make_legacy(*items):
    """移行中のカタログ（共通の形と違う）。items を省けば、出典のある L-1 と L-2 を持つ。"""
    return {"schema": "legacy/v1", "sources": [make_source(id="s")],
            "vp": list(items) or [{"id": "L-1", "src": ["s"]}, {"id": "L-2", "src": ["s"]}]}


def make_index(**overrides):
    value = {
        "schema": "best-practices-index/v1",
        "policy": "出典を必ずデータとして持つ。",
        "authorities": {
            "official-vendor": "a", "standard": "b", "specification": "c", "community-guide": "d",
            "book": "e", "article": "f", "vendor-skill": "g",
        },
        "ledger": LEDGER_REL,
        "catalogs": [
            {"id": "vc", "path": GENERAL_REL, "domain": "vc", "owner_skill": None,
             "conformance": "conformant", "cr": None},
            {"id": "legacy", "path": LEGACY_REL, "domain": "legacy", "owner_skill": "foo",
             "conformance": "migrating", "cr": "CR-1", "items": {"at": ["vp"], "source": "src", "count": 2}},
        ],
        "excluded": [],
        "migrating_allowlist": ["legacy"],
    }
    value.update(overrides)
    return value


class Tree:
    """一時ディレクトリの repo の木。"""

    def __init__(self, base):
        self.root = Path(base)
        self.index = make_index()
        self.catalog = make_catalog()
        self.legacy = make_legacy()
        self.split = {}  # 1 項目 1 file のカタログ {file の名前: 中身}
        self.ledger = {"findings": [{"id": "CR-1", "status": "open"}, {"id": "CR-2", "status": "done"}]}

    def path(self, rel):
        return self.root / rel

    def write_json(self, rel, value):
        p = self.path(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

    def use_legacy_directory(self):
        """legacy をディレクトリのカタログに替え、その登録の行を返す。"""
        entry = self.index["catalogs"][1]
        entry["path"] = LEGACY_DIR_REL
        del entry["items"]
        self.legacy = {}  # 登録から外れるので、出典を持つ file として scan に見つからないようにする
        return entry

    def write(self):
        self.write_json(BP_REL + "/index.json", self.index)
        self.write_json(GENERAL_REL, self.catalog)
        self.write_json(LEDGER_REL, self.ledger)
        self.write_json(LEGACY_REL, self.legacy)
        for name, value in self.split.items():
            self.write_json("%s/%s.json" % (SPLIT_REL, name), value)
        self.path(LEGACY_DIR_REL).mkdir(parents=True, exist_ok=True)
        return self


def run_cli(*args, env=None):
    return subprocess.run(
        [*PYTHON, str(SCRIPT), *map(str, args)],
        capture_output=True, encoding="utf-8", errors="replace", env=env,
    )


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tree = Tree(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def check(self, *extra):
        self.tree.write()
        return run_cli("check", "--root", self.tree.root, *extra)

    def assert_ok(self, process):
        self.assertEqual(process.returncode, 0, process.stderr)

    def assert_fails_with(self, process, *needles):
        self.assertEqual(process.returncode, 1, process.stdout + process.stderr)
        for needle in needles:
            self.assertIn(needle, process.stderr)


class PassingTests(Base):
    def test_valid_catalog_passes(self):
        process = self.check()
        self.assert_ok(process)
        self.assertIn("OK", process.stdout)

    def test_verbatim_quote_300_passes(self):
        self.tree.catalog["practices"][0]["evidence"][0]["quote"] = "a" * 300
        self.assert_ok(self.check())

    def test_unconfirmed_license_quote_150_passes(self):
        self.tree.catalog["sources"][0]["license"] = "unconfirmed"
        self.tree.catalog["practices"][0]["evidence"][0]["quote"] = "a" * 150
        self.assert_ok(self.check())

    def test_migrating_registered_with_active_cr_passes(self):
        # legacy は形の違うカタログだが、migrating なので最小の検査だけを当てる
        self.assert_ok(self.check())

    def test_list_outputs_ids(self):
        self.tree.write()
        process = run_cli("list", "--root", self.tree.root)
        self.assert_ok(process)
        lines = process.stdout.splitlines()
        self.assertIn("vc\tvc.small-changes\ts1\tspecification", lines)
        self.assertIn("legacy\tmigrating\tCR-1", lines)

    def test_stale_lists_expired_only(self):
        sources = [
            make_source(id="expired", retrieved_on="2026-11-17", max_age_days=10),
            make_source(id="today", retrieved_on="2026-11-18", max_age_days=10),
            make_source(id="fresh", retrieved_on="2026-11-19", max_age_days=10),
        ]
        self.tree.catalog["sources"] = sources
        self.tree.catalog["practices"][0]["evidence"][0]["source_id"] = "expired"
        self.tree.write()
        process = run_cli("stale", "--root", self.tree.root, "--today", "2026-11-28")
        self.assert_ok(process)
        self.assertIn("vc:expired", process.stdout)
        self.assertNotIn("vc:today", process.stdout)
        self.assertNotIn("vc:fresh", process.stdout)

    def test_sources_dir_verbatim_match_passes(self):
        body = b"<html><style>x{}</style><p>keep&nbsp;it\n <b>small</b></p></html>"
        self.tree.catalog["sources"][0]["sha256"] = hashlib.sha256(body).hexdigest()
        sources_dir = self.tree.root / "bodies"
        (sources_dir / "vc").mkdir(parents=True)
        (sources_dir / "vc" / "s1.html").write_bytes(body)
        self.assert_ok(self.check("--sources-dir", sources_dir))

    def test_fetch_writes_only_under_out(self):
        self.tree.catalog["sources"].append(make_source(id="plain", url="http://example.org/plain"))
        self.tree.write()
        calls = []

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def opener(request, timeout):
            calls.append(request.full_url)
            return Response(b"<p>body</p>")

        module = load_module()
        out = self.tree.root / "out"
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            code = module.main(["fetch", "--catalog", "vc", "--out", str(out), "--root", str(self.tree.root)],
                               opener=opener)
        self.assertEqual(code, 1)
        self.assertEqual(calls, ["https://example.org/spec"])
        self.assertEqual(sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()),
                         ["vc/s1.html"])
        self.assertIn("plain", stderr.getvalue())

    def test_ext_key_is_allowed(self):
        self.tree.catalog["practices"][0]["ext"] = {"phase": "plan"}
        self.tree.catalog["ext"] = {"method": "x"}
        self.tree.catalog["sources"][0]["ext"] = {"note2": "y"}
        self.assert_ok(self.check())

    def test_must_with_mixed_license_passes(self):
        self.tree.catalog["sources"].append(make_source(id="s2", license="unconfirmed"))
        self.tree.catalog["practices"][0]["normativity"] = "must"
        self.tree.catalog["practices"][0]["evidence"].append(
            {"source_id": "s2", "locator": "Intro", "quote": "short", "quote_kind": "verbatim"})
        self.assert_ok(self.check())

    def test_paraphrase_has_no_length_limit(self):
        ev = self.tree.catalog["practices"][0]["evidence"][0]
        ev.update(quote="a" * 400, quote_kind="paraphrase")
        self.assert_ok(self.check())

    def test_bom_input_passes(self):
        self.tree.write()
        path = self.tree.path(GENERAL_REL)
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
        self.assert_ok(run_cli("check", "--root", self.tree.root))

    def test_fetch_paths(self):
        self.tree.write()
        module = load_module()

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def ok_opener(request, timeout):
            return Response(b"<p>body of " + request.full_url.encode() + b"</p>")

        def failing_opener(request, timeout):
            raise urllib.error.URLError("down")

        cases = [("all-ok", "vc", ok_opener, 0), ("opener-fails", "vc", failing_opener, 1),
                 ("unregistered", "nope", ok_opener, 2)]
        for name, catalog, opener, expected in cases:
            with self.subTest(name):
                out = self.tree.root / ("out-" + name)
                with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                    code = module.main(["fetch", "--catalog", catalog, "--out", str(out),
                                        "--root", str(self.tree.root)], opener=opener)
                self.assertEqual(code, expected)
                if expected == 0:
                    self.assertEqual((out / "vc" / "s1.html").read_bytes(),
                                     b"<p>body of https://example.org/spec</p>")
                else:
                    self.assertFalse((out / catalog).exists())

    def test_default_opener_has_no_env_proxy(self):
        module = load_module()

        def env_proxies(opener):
            return [h.proxies for h in opener.handlers if isinstance(h, urllib.request.ProxyHandler) and h.proxies]

        saved = os.environ.get("https_proxy")
        os.environ["https_proxy"] = "http://proxy.invalid:1"
        try:
            # 対照: 標準の opener は環境変数のプロキシを拾う（この試験が意味を持つことの確認）
            self.assertTrue(env_proxies(urllib.request.build_opener()))
            opener = module.default_opener()
            self.assertEqual(env_proxies(opener), [])
        finally:
            if saved is None:
                del os.environ["https_proxy"]
            else:
                os.environ["https_proxy"] = saved
        self.assertTrue(any(isinstance(h, module.NoDowngradeRedirectHandler) for h in opener.handlers))

    def test_redirect_to_http_is_refused(self):
        module = load_module()
        handler = module.NoDowngradeRedirectHandler()
        request = urllib.request.Request("https://example.org/a")
        with self.assertRaises(urllib.error.URLError):
            handler.redirect_request(request, None, 302, "Found", {}, "http://example.org/b")

    def test_runs_under_cp1252(self):
        self.tree.catalog["practices"][0]["evidence"] = []
        self.tree.write()
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
        env["PYTHONUTF8"] = "0"
        process = subprocess.run(
            [*PYTHON, str(SCRIPT), "check", "--root", str(self.tree.root)],
            capture_output=True, env=env,
        )
        self.assertEqual(process.returncode, 1, process.stderr)
        self.assertNotIn(b"Traceback", process.stderr)

    def test_repository_catalog_passes(self):
        process = run_cli("check")
        self.assert_ok(process)


class RepositoryDeclarationTests(unittest.TestCase):
    """実物の登録簿の例外（移行中のカタログ・項目の数・出典の無い項目）を、今より広げない。

    check は宣言と中身が合うことしか見ないので、両方を一緒に書き換えて増やす変更はここで止める。減らすのは自由で、
    カタログを共通の形へ移した時も、この表を直さずに通る。
    """

    MAX_COUNT = {}
    UNSOURCED = {}

    def test_migrating_declarations_do_not_grow(self):
        index = json.loads((HERE.parents[3] / BP_REL / "index.json").read_text(encoding="utf-8"))
        for entry in index["catalogs"]:
            if entry["conformance"] != "migrating":
                continue
            with self.subTest(entry["id"]):
                self.assertIn(entry["id"], self.MAX_COUNT)
                self.assertLessEqual(entry["items"]["count"], self.MAX_COUNT[entry["id"]])
                self.assertLessEqual(set(entry["items"].get("unsourced", [])), self.UNSOURCED.get(entry["id"], set()))

    # 期限を判定できない出典（retrieved_on と max_age_days が揃わない）の数の上限。増やさない
    MAX_UNDATED = {}

    def test_undated_sources_do_not_grow(self):
        module, root = load_module(), HERE.parents[3]
        index = module.read_json(root / module.INDEX_REL)
        found = {cid: sum(expires is None for _, expires in module.source_expiries(data))
                 for cid, data in module.migrating_files(index, root)}
        declared = {e["id"] for e in index["catalogs"] if e["conformance"] == "migrating"}
        self.assertEqual(set(found), declared)  # 読み落としたまま合格しない
        self.assertLessEqual(declared, set(self.MAX_UNDATED))
        for cid, count in found.items():
            with self.subTest(cid):
                self.assertLessEqual(count, self.MAX_UNDATED[cid])

    def test_chatbot_scoring_fields_stay_linked(self):
        """採点に使う配点と項目のつながりは ext にあり、check は中を見ないので、ここで見る（CR-82）。"""
        path = HERE.parents[1] / "review-chatbot-operation-design" / "criteria" / "chatbot-operation.json"
        catalog = json.loads(path.read_text(encoding="utf-8"))
        ext, practices = catalog["ext"], catalog["practices"]
        criteria = [c["id"] for c in ext["criteria"]]
        short_ids = [p["ext"]["legacy_id"] for p in practices]
        self.assertEqual(len(criteria), len(set(criteria)))
        self.assertEqual(set(criteria), {p["ext"]["criterion"] for p in practices})  # 項目の無い組も、組の無い項目も無い
        self.assertEqual([p["id"] for p in practices], ["chatbot-operation." + i for i in short_ids])
        self.assertEqual(sum(c["weight"] for c in ext["criteria"]), 100)
        self.assertLessEqual({p["ext"]["provenance"] for p in practices}, set(ext["provenance_levels"]))
        self.assertLessEqual({p["ext"]["derived_from"] for p in practices if "derived_from" in p["ext"]},
                             set(short_ids) | set(ext["derived_anchors"]))


class FailingTests(Base):
    def mutate_practice(self, **overrides):
        self.tree.catalog["practices"][0].update(overrides)

    def test_practice_without_evidence_fails(self):
        self.mutate_practice(evidence=[])
        self.assert_fails_with(self.check(), "vc.small-changes: evidence")

    def test_unknown_source_id_fails(self):
        self.tree.catalog["practices"][0]["evidence"][0]["source_id"] = "nope"
        self.assert_fails_with(self.check(), "vc.small-changes: source_id")

    def test_source_without_locator_fails(self):
        del self.tree.catalog["sources"][0]["url"]
        self.assert_fails_with(self.check(), "s1: locator")

    def test_non_https_url_fails(self):
        self.tree.catalog["sources"][0]["url"] = "http://example.org/spec"
        self.assert_fails_with(self.check(), "s1: url")

    def test_empty_quote_fails(self):
        self.tree.catalog["practices"][0]["evidence"][0]["quote"] = ""
        self.assert_fails_with(self.check(), "vc.small-changes: quote")

    def test_verbatim_quote_301_fails(self):
        self.tree.catalog["practices"][0]["evidence"][0]["quote"] = "a" * 301
        self.assert_fails_with(self.check(), "quote: too long")

    def test_unconfirmed_license_quote_151_fails(self):
        self.tree.catalog["sources"][0]["license"] = "unconfirmed"
        self.tree.catalog["practices"][0]["evidence"][0]["quote"] = "a" * 151
        self.assert_fails_with(self.check(), "quote: too long")

    def test_must_on_unconfirmed_only_fails(self):
        self.tree.catalog["sources"][0]["license"] = "unconfirmed"
        self.mutate_practice(normativity="must")
        self.assert_fails_with(self.check(), "vc.small-changes: normativity")

    def test_verbatim_from_not_accessible_fails(self):
        self.tree.catalog["sources"][0]["read_status"] = "not-accessible"
        self.assert_fails_with(self.check(), "vc.small-changes: quote_kind")

    def test_missing_required_fields_fail(self):
        cases = [("sources", "title"), ("sources", "publisher"), ("sources", "license"),
                 ("sources", "retrieved_on"), ("practices", "check")]
        for group, field in cases:
            with self.subTest(field=field):
                self.tree.catalog = make_catalog()
                del self.tree.catalog[group][0][field]
                self.assert_fails_with(self.check(), ": " + field)

    def test_enum_violations_fail(self):
        cases = [
            ("authority: 'blog'", lambda t: t.catalog["sources"][0].update(authority="blog")),
            ("read_status: 'skimmed'", lambda t: t.catalog["sources"][0].update(read_status="skimmed")),
            ("normativity: 'nice'", lambda t: t.catalog["practices"][0].update(normativity="nice")),
            ("quote_kind: 'summary'", lambda t: t.catalog["practices"][0]["evidence"][0].update(quote_kind="summary")),
            ("conformance: 'partial'", lambda t: t.index["catalogs"][0].update(conformance="partial")),
        ]
        for field, mutate in cases:
            with self.subTest(field=field):
                self.tree.catalog = make_catalog()
                self.tree.index = make_index()
                mutate(self.tree)
                self.assert_fails_with(self.check(), field)

    def test_bad_date_fails(self):
        self.tree.catalog["sources"][0]["retrieved_on"] = "2026/11/28"
        self.assert_fails_with(self.check(), "s1: retrieved_on")

    def test_bad_max_age_fails(self):
        for value in (0, -1, "30", 1.5, True):
            with self.subTest(value=value):
                self.tree.catalog = make_catalog()
                self.tree.catalog["sources"][0]["max_age_days"] = value
                self.assert_fails_with(self.check(), "s1: max_age_days")

    def test_bad_practice_id_fails(self):
        for value in ("foo", "other.small-changes"):
            with self.subTest(value=value):
                self.tree.catalog = make_catalog()
                self.mutate_practice(id=value)
                self.assert_fails_with(self.check(), value + ": id")

    def test_unknown_key_fails(self):
        self.mutate_practice(color="red")
        self.assert_fails_with(self.check(), "color")

    def test_duplicate_ids_fail(self):
        with self.subTest("source"):
            self.tree.catalog["sources"].append(make_source())
            self.assert_fails_with(self.check(), "vc:s1: id: duplicate")
        with self.subTest("practice across catalogs"):
            self.tree.catalog = make_catalog()
            other_rel = BP_REL + "/general/vc2.json"
            self.tree.index["catalogs"].append(
                {"id": "vc2", "path": other_rel, "domain": "vc", "owner_skill": None,
                 "conformance": "conformant", "cr": None})
            self.tree.write_json(other_rel, make_catalog())
            self.assert_fails_with(self.check(), "vc.small-changes: id: duplicate")

    def test_empty_practices_fails(self):
        self.tree.catalog["practices"] = []
        self.assert_fails_with(self.check(), "top: practices")

    def test_unregistered_general_file_fails(self):
        self.tree.write_json(BP_REL + "/general/orphan.json", make_catalog())
        self.assert_fails_with(self.check(), "orphan.json")

    def test_general_catalog_cannot_be_migrating(self):
        self.tree.index["catalogs"][0].update(conformance="migrating", cr="CR-1")
        self.tree.index["migrating_allowlist"].append("vc")
        self.assert_fails_with(self.check(), "vc: conformance")

    def test_migrating_not_in_allowlist_fails(self):
        self.tree.index["migrating_allowlist"] = []
        self.assert_fails_with(self.check(), "migrating_allowlist")

    def test_migrating_cr_missing_or_closed_fails(self):
        for value in (None, "CR-9", "CR-2"):
            with self.subTest(cr=value):
                self.tree.index = make_index()
                self.tree.index["catalogs"][1]["cr"] = value
                self.assert_fails_with(self.check(), "legacy: cr")

    def test_path_escape_fails(self):
        for value in ("../x.json", "/abs/x.json", "C:/abs/x.json"):
            with self.subTest(path=value):
                self.tree.index = make_index()
                self.tree.index["catalogs"][1]["path"] = value
                # 「無い」ではなく「相対パスにする」の理由で拒むこと（実在の判定より先に拒む）
                self.assert_fails_with(self.check(), "legacy: path: repo ルートからの")

    def test_missing_registered_path_fails(self):
        self.tree.index["catalogs"][1]["path"] = ".claude/skills/foo/criteria/missing.json"
        self.assert_fails_with(self.check(), "legacy: path")

    def test_sources_dates_must_be_iso(self):
        for value in ("20261002", "2026-10-2"):
            with self.subTest(value):
                self.tree.catalog["sources"][0]["retrieved_on"] = value
                self.assert_fails_with(self.check(), self.tree.catalog["sources"][0]["id"], "retrieved_on")

    def test_unhashable_ids_fail_not_crash(self):
        cases = [
            ("practice id", lambda t: t.catalog["practices"][0].update(id=["x"]), ": id"),
            ("source_id", lambda t: t.catalog["practices"][0]["evidence"][0].update(source_id=["s1"]), ": source_id"),
            ("catalog id", lambda t: t.index["catalogs"][1].update(id=["legacy"]), ": id"),
        ]
        for name, mutate, needle in cases:
            with self.subTest(name):
                self.tree.catalog = make_catalog()
                self.tree.index = make_index()
                mutate(self.tree)
                self.assert_fails_with(self.check(), needle)

    def test_conformant_directory_fails(self):
        self.tree.use_legacy_directory().update(conformance="conformant", cr=None)
        self.tree.index["migrating_allowlist"] = []
        self.assert_fails_with(self.check(), "legacy: path")

    def test_migrating_directory_is_rejected_with_the_fix(self):
        self.tree.use_legacy_directory()
        self.tree.write_json(LEGACY_DIR_REL + "/index.json", {"legacy": {}, "order": ["rule.one"], "by_kind": {}})
        self.tree.write_json(LEGACY_DIR_REL + "/rule.one.json", {"id": "rule.one"})
        process = self.check()
        self.assert_fails_with(process, "legacy: path: migrating", "origin/main")
        self.assertNotIn("catalog\t", process.stdout)
        self.assertNotIn("OK ", process.stdout)

    def test_authorities_mismatch_fails(self):
        del self.tree.index["authorities"]["book"]
        self.assert_fails_with(self.check(), "authorities")

    def test_bad_schema_and_domain_fail(self):
        for field, value in (("schema", "other/v9"), ("domain", "Bad Domain")):
            with self.subTest(field=field):
                self.tree.catalog = make_catalog()
                self.tree.catalog[field] = value
                self.assert_fails_with(self.check(), "top: " + field)

    def test_bad_sha256_format_fails(self):
        self.tree.catalog["sources"][0]["sha256"] = "xyz"
        self.assert_fails_with(self.check(), "s1: sha256")

    def test_sources_dir_quote_not_found_fails(self):
        sources_dir = self.tree.root / "bodies"
        (sources_dir / "vc").mkdir(parents=True)
        (sources_dir / "vc" / "s1.html").write_bytes(b"<p>something else</p>")
        self.assert_fails_with(self.check("--sources-dir", sources_dir), "not found")

    def test_sources_dir_sha_mismatch_fails(self):
        self.tree.catalog["sources"][0]["sha256"] = "0" * 64
        sources_dir = self.tree.root / "bodies"
        (sources_dir / "vc").mkdir(parents=True)
        (sources_dir / "vc" / "s1.html").write_bytes(b"<p>keep it small</p>")
        self.assert_fails_with(self.check("--sources-dir", sources_dir), "s1: sha256")


class BodyCountTests(Base):
    """出典の本文を照合した数と飛ばした数、本文の欠けで落とす --require-bodies。"""

    BODY = b"<p>keep it small</p>"

    def bodies(self, **files):
        """本文の置き場を作る。files: {出典の id: 本文}"""
        base = self.tree.root / "bodies"
        (base / "vc").mkdir(parents=True)
        for sid, body in files.items():
            (base / "vc" / (sid + ".html")).write_bytes(body)
        return base

    def add_sources(self, *sources):
        self.tree.catalog["sources"] += sources

    def assert_counts(self, process, counts):
        self.assertTrue(process.stdout.splitlines()[-1].endswith("bodies of conformant: " + counts), process.stdout)

    def test_counts_are_printed_without_sources_dir(self):
        process = self.check()
        self.assert_ok(process)
        self.assert_counts(process, "verified=0 skipped=1 (missing=1 pdf=0)")

    def test_counts_are_printed_even_when_the_check_fails(self):
        self.add_sources(make_source(id="s2"))
        process = self.check("--sources-dir", self.bodies(s1=b"<p>something else</p>"))
        self.assert_fails_with(process, "not found")
        self.assert_counts(process, "verified=1 skipped=1 (missing=1 pdf=0)")

    def test_missing_body_still_passes_without_the_option(self):
        self.add_sources(make_source(id="s2"))
        process = self.check("--sources-dir", self.bodies(s1=self.BODY))
        self.assert_ok(process)
        self.assertIn("INFO vc: 本文が無いので照合しなかった出典 1 件", process.stdout)

    def test_require_bodies_fails_for_each_missing_body(self):
        self.add_sources(make_source(id="s2"), make_source(id="s3"))
        process = self.check("--sources-dir", self.bodies(s1=self.BODY), "--require-bodies", "vc")
        self.assert_fails_with(process, "vc:s2: 本文が無い", "vc:s3: 本文が無い")
        self.assertNotIn("vc:s1", process.stderr)

    def test_require_bodies_passes_when_every_body_is_there(self):
        process = self.check("--sources-dir", self.bodies(s1=self.BODY), "--require-bodies", "vc")
        self.assert_ok(process)
        self.assert_counts(process, "verified=1 skipped=0 (missing=0 pdf=0)")

    def test_require_bodies_looks_only_at_the_named_catalogs(self):
        other = make_catalog(domain="other", practices=[make_practice(id="other.a")])
        self.tree.write_json(BP_REL + "/general/other.json", other)
        self.tree.index["catalogs"].append({**self.tree.index["catalogs"][0], "id": "other", "domain": "other",
                                            "path": BP_REL + "/general/other.json"})
        base = self.bodies(s1=self.BODY)
        self.assert_ok(self.check("--sources-dir", base, "--require-bodies", "vc"))
        process = self.check("--sources-dir", base, "--require-bodies", "vc", "--require-bodies", "other")
        self.assert_fails_with(process, "other:s1: 本文が無い")

    def test_require_bodies_skips_sources_that_cannot_be_fetched(self):
        book = make_source(id="book", isbn="978-0-00-000000-0")
        del book["url"]
        self.add_sources(book, make_source(id="paywalled", read_status="not-accessible"))
        process = self.check("--sources-dir", self.bodies(s1=self.BODY), "--require-bodies", "vc")
        self.assert_ok(process)
        self.assert_counts(process, "verified=1 skipped=2 (missing=2 pdf=0)")
        self.assertRegex(process.stdout, "INFO vc: 引用を照合できない出典.*: book, paywalled")

    def test_require_bodies_that_could_not_check_anything_exits_2(self):
        base = self.bodies(s1=self.BODY)
        for name, args in (("置き場が無い", ("--require-bodies", "vc")),
                           ("登録簿に無い", ("--sources-dir", base, "--require-bodies", "nope")),
                           ("移行中", ("--sources-dir", base, "--require-bodies", "legacy"))):
            with self.subTest(name):
                process = self.check(*args)
                self.assertEqual(process.returncode, 2, process.stdout + process.stderr)
                self.assertIn("--require-bodies", process.stderr)

    def test_require_bodies_exits_2_when_the_catalog_file_is_gone(self):
        base = self.bodies(s1=self.BODY)
        self.tree.write()
        self.tree.path(GENERAL_REL).unlink()
        process = run_cli("check", "--root", self.tree.root, "--sources-dir", base, "--require-bodies", "vc")
        self.assertEqual(process.returncode, 2, process.stdout + process.stderr)

    def test_pdf_body_is_counted_and_named_but_its_quotes_are_not_compared(self):
        pdf = b"%PDF-1.7\nbinary"
        self.tree.catalog["sources"][0]["sha256"] = hashlib.sha256(pdf).hexdigest()
        process = self.check("--sources-dir", self.bodies(s1=pdf), "--require-bodies", "vc")
        self.assert_ok(process)
        self.assert_counts(process, "verified=0 skipped=1 (missing=0 pdf=1)")
        self.assertRegex(process.stdout, "INFO vc: 引用を照合できない出典.*: s1")

    def test_require_bodies_fails_for_a_pdf_without_sha256(self):
        # 引用も sha256 も照合できず、何も確かめていないのに合格に見えるのを防ぐ
        base = self.bodies(s1=b"%PDF-1.7")
        self.assert_ok(self.check("--sources-dir", base))
        self.assert_fails_with(self.check("--sources-dir", base, "--require-bodies", "vc"), "vc:s1: PDF なのに sha256 が無い")

    def test_malformed_sources_are_reported_not_crashed_on(self):
        for sources in (5, {"s1": {}}, [make_source(), 5], [make_source(id=["s1"])]):
            with self.subTest(sources=sources):
                self.tree.catalog["sources"] = sources
                self.assert_fails_with(self.check(), "vc: ")
                self.assert_fails_with(self.check("--sources-dir", self.tree.root), "vc: ")

    def test_pdf_body_with_another_sha256_fails(self):
        self.tree.catalog["sources"][0]["sha256"] = "0" * 64
        self.assert_fails_with(self.check("--sources-dir", self.bodies(s1=b"%PDF-1.7")), "s1: sha256")


class SituationTests(Base):
    """ext.situations（作業の場面から項目を引く表）。無いカタログはそのまま通る。"""

    def situate(self, *rows):
        self.tree.catalog["ext"] = {"situations": list(rows)}

    @staticmethod
    def row(**overrides):
        value = {"id": "split-change", "when": "変更を分ける", "practices": ["vc.small-changes"]}
        value.update(overrides)
        return value

    def test_valid_situations_pass(self):
        self.situate(self.row(), self.row(id="other", not_when="1 行の直し"))
        self.assert_ok(self.check())

    def test_unknown_practice_id_fails(self):
        self.situate(self.row(practices=["vc.small-changes", "vc.gone"]))
        self.assert_fails_with(self.check(), "split-change", "vc.gone")

    def test_practice_in_no_situation_fails(self):
        self.tree.catalog["practices"].append(make_practice(id="vc.unused"))
        self.situate(self.row())
        self.assert_fails_with(self.check(), "vc.unused", "situations")

    def test_malformed_rows_fail(self):
        validate = load_module().validate_catalog  # 形ごとにプロセスを起こすと遅いので、関数を直接呼ぶ
        for bad, needle in (
            ([], "1 件以上の配列"), ({}, "1 件以上の配列"), (["x"], "situations[0]: object にする"),
            ([self.row(id="Bad Id")], "id: [a-z0-9-]+"), ([self.row(), self.row()], "場面の id が重複"),
            ([{"id": "x", "practices": ["vc.small-changes"]}], "when: 必須の欄が無い"),
            ([self.row(when=" ")], ":split-change: when"), ([self.row(not_when="")], ":split-change: not_when"),
            ([self.row(practices=[])], "practices: 項目の id の"), ([self.row(practices=[["x"]])], "practices: 項目の id の"),
            ([self.row(practices=["vc.small-changes"] * 2)], "同じ項目の id が重複"), ([self.row(note="x")], ":split-change: note"),
        ):
            with self.subTest(bad=bad):
                errors = validate(make_catalog(ext={"situations": bad}), "vc")
                self.assertTrue(errors)
                self.assertIn(needle, "\n".join(errors))

    def test_malformed_practices_do_not_report_the_valid_ids_as_unused(self):
        bad = self.row(practices=["vc.small-changes", 3])
        errors = load_module().validate_catalog(make_catalog(ext={"situations": [bad]}), "vc")
        self.assertIn("practices: 項目の id の", "\n".join(errors))
        self.assertNotIn("どの場面からも引かれていない", "\n".join(errors))


class MigratingTests(Base):
    """移行中のカタログに当てる最小の検査（読める・ID・出典・項目の数）。"""

    SPEC = {"at": ["vp"], "source": "src", "count": 2}

    def errors(self, data, **overrides):
        return load_module().validate_migrating(data, "legacy", {**self.SPEC, **overrides})[0]

    def assert_one(self, errors, *needles):
        self.assertEqual(len(errors), 1, errors)
        for needle in needles:
            self.assertIn(needle, errors[0])

    def test_check_prints_item_count_and_rule_for_every_catalog(self):
        self.tree.index["catalogs"].append({
            "id": "dir", "path": SPLIT_REL, "domain": "dir", "owner_skill": None, "conformance": "conformant", "cr": None})
        self.tree.split = {"index": make_catalog(domain="dir", practices=["dir.x", "dir.y"]),
                           "dir.x": make_practice(id="dir.x"), "dir.y": make_practice(id="dir.y")}
        for name in ("z.md", "sub/w.json"):  # 直下の JSON だけを数える
            self.tree.write_json(SPLIT_REL + "/" + name, {})
        process = self.check()
        self.assert_ok(process)
        lines = process.stdout.splitlines()
        self.assertEqual(lines[:3], [
            "catalog\tvc\tconformant\titems=1\trules=full",
            "catalog\tlegacy\tmigrating\titems=2\trules=minimal",
            "catalog\tdir\tconformant\titems=2\trules=full",
        ])
        self.assertTrue(lines[3].startswith("OK 3 catalogs (2 conformant)"), lines)
        self.assertEqual(len(lines), 4)

    def test_failed_check_prints_no_catalog_lines(self):
        self.tree.catalog["practices"][0]["evidence"] = []
        process = self.check()
        self.assertEqual(process.returncode, 1)
        self.assertNotIn("catalog\t", process.stdout)

    def test_tdd_shaped_catalog_that_loses_sources_exits_1(self):
        entry = self.tree.index["catalogs"][1]
        entry.update(id="tdd-practices", items={"at": ["viewpoints"], "source": "sources", "count": 2})
        self.tree.index["migrating_allowlist"] = ["tdd-practices"]
        full = {"viewpoints": [{"id": "TDD-%02d" % n, "sources": [{"id": "S1", "quote": "q"}]} for n in (1, 2)]}
        self.tree.legacy = full
        self.assert_ok(self.check())
        for name, change in (("空の配列", lambda item: item.update(sources=[])),
                             ("欄が無い", lambda item: item.pop("sources"))):
            with self.subTest(name):
                self.tree.legacy = copy.deepcopy(full)
                change(self.tree.legacy["viewpoints"][0])
                self.assert_fails_with(self.check(), "tdd-practices:TDD-01", "出典")

    def test_real_tdd_practices_without_evidence_exits_1(self):
        rel = ".claude/skills/test-first-development/criteria/tdd-practices.json"
        self.tree.index["catalogs"][1] = {
            "id": "tdd-practices", "path": rel, "domain": "testing", "owner_skill": None,
            "conformance": "conformant", "cr": None}
        self.tree.index["migrating_allowlist"] = []
        data = json.loads((HERE.parents[3] / rel).read_text(encoding="utf-8"))
        self.tree.write_json(rel, data)
        self.assert_ok(self.check())
        data["practices"][0]["evidence"] = []
        self.tree.write_json(rel, data)
        self.assert_fails_with(self.check(), "testing.tdd-01: evidence")

    def test_migrating_unreadable_json_exits_2(self):
        for declared in (True, False):
            if not declared:
                del self.tree.index["catalogs"][1]["items"]
            for text in ("{broken", "[]", '{"vp": [], "vp": []}'):
                with self.subTest(text, declared=declared):
                    self.tree.write()
                    self.tree.path(LEGACY_REL).write_text(text, encoding="utf-8")
                    process = run_cli("check", "--root", self.tree.root)
                    self.assertEqual(process.returncode, 2, process.stderr)
                    self.assertIn("legacy.json", process.stderr)

    def test_migrating_duplicate_item_id_fails(self):
        self.tree.legacy["vp"][1]["id"] = "L-1"
        self.assert_fails_with(self.check(), "legacy:L-1", "duplicate")

    def test_migrating_source_values(self):
        for value in ("x", ["s"], [{"id": "s"}]):
            with self.subTest(value=value):
                self.assertEqual(self.errors(make_legacy({"id": "L-1", "src": value}), count=1), [])
        bad = [{"id": "L-1", "src": v} for v in ("", " ", [], [""], [" "], [None], [{}], ["s", ""], None, {"a": 1}, 3)]
        for item in bad + [{"id": "L-1"}]:
            with self.subTest(item=item):
                self.assert_one(self.errors(make_legacy(item), count=1), "legacy:L-1", "出典")

    def test_unsourced_list_exempts_only_listed_items(self):
        sourced, bare_1, bare_2 = {"id": "L-1", "src": ["s"]}, {"id": "L-1"}, {"id": "L-2"}
        self.assertEqual(self.errors(make_legacy(sourced, bare_2), unsourced=["L-2"]), [])
        self.assert_one(self.errors(make_legacy(bare_1, bare_2), unsourced=["L-2"]), "legacy:L-1", "出典")

    def test_stale_unsourced_entries_fail(self):
        for stale in ("L-1", "L-9"):
            with self.subTest(stale):
                self.assert_one(self.errors(make_legacy(), unsourced=[stale]), "unsourced", stale)

    def test_item_count_must_match(self):
        items = [{"id": "L-%d" % n, "src": ["s"]} for n in (1, 2, 3)]
        self.assert_one(self.errors(make_legacy(*items[:1])), "count を 1 に")
        self.assertEqual(self.errors(make_legacy(*items[:2])), [])
        self.assert_one(self.errors(make_legacy(*items)), "項目を足さない")
        self.assert_one(self.errors({"vp": []}), "項目が 1 件も無い")

    def test_nested_items_are_followed(self):
        data = {"c": [{"k": [{"id": "L-1", "src": "s"}]}, {"k": [{"id": "L-2", "src": "s"}]}]}
        spec = {**self.SPEC, "at": ["c", "k"]}
        self.assertEqual(load_module().validate_migrating(data, "legacy", spec), ([], 2))

    def test_items_path_that_cannot_be_followed_fails(self):
        for data, at in (({}, ["vp"]), ({"vp": "x"}, ["vp"]), ({"c": ["x"]}, ["c", "k"])):
            with self.subTest(data=data):
                self.assert_one(self.errors(data, at=at), "items.at")

    def test_malformed_items_fail_not_crash(self):
        for item in ("x", {"src": ["s"]}, {"id": ["L-1"], "src": ["s"]}, {"id": " ", "src": ["s"]}):
            with self.subTest(item=item):
                self.assert_one(self.errors(make_legacy(item), count=1), "legacy: items[0]: id")

    def test_items_declaration_shape(self):
        bare = make_legacy({"id": "L-1"})
        good = {**self.SPEC, "count": 1}
        cases = [[]] + [{k: v for k, v in good.items() if k != key} for key in good]
        cases += [{**good, **change} for change in (
            {"at": []}, {"at": "vp"}, {"at": [1]}, {"at": [""]}, {"source": ""}, {"source": " "}, {"source": 3},
            {"source": ["src"]}, {"count": 0}, {"count": "2"}, {"count": True},
            {"unsourced": []}, {"unsourced": "L-2"}, {"unsourced": ["L-2", "L-2"]}, {"unsourced": [1]}, {"extra": 1})]
        validate = load_module().validate_migrating
        for spec in cases:
            with self.subTest(spec=spec):
                errors, _ = validate(bare, "legacy", spec)
                self.assert_one(errors, "items の宣言")

    def test_items_declaration_only_on_migrating_files(self):
        self.tree.index["catalogs"][0]["items"] = self.SPEC
        self.assert_fails_with(self.check(), "vc: items")
        self.tree.index = make_index()
        self.tree.use_legacy_directory()["items"] = self.SPEC
        self.assert_fails_with(self.check(), "legacy: items")

    def test_migrating_file_without_items_fails(self):
        del self.tree.index["catalogs"][1]["items"]
        self.assert_fails_with(self.check(), "legacy: items が要る", "origin/main")

    def test_migrating_ids_are_not_compared_across_catalogs(self):
        self.tree.legacy["vp"][0]["id"] = "vc.small-changes"
        self.assert_ok(self.check())


class StaleTests(Base):
    """期限切れと、期限を判定できない出典。retrieved_on + max_age_days の当日までは期限内。"""

    DAYS_TO_MAX = (date.max - date(2026, 11, 1)).days  # make_source の取得日から、表せる最後の日まで
    UNKNOWN = "期限を判定できない出典 %d 件（retrieved_on と max_age_days が要る）: %s"

    def stale(self, today, *extra):
        self.tree.write()
        return self.run_stale("--today", today, *extra)

    def run_stale(self, *args):
        """（終了コード, stdout の行の一覧）"""
        module, stdout, stderr = load_module(), io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = module.main(["stale", "--root", str(self.tree.root), *args])
        return code, stdout.getvalue().splitlines()

    def test_stale_fail_exits_1_only_after_expiry(self):
        for age, last_day, next_day in ((10, "2026-11-28", "2026-11-29"), (1, "2026-11-19", "2026-11-20")):
            with self.subTest(age):
                self.tree.catalog["sources"] = [make_source(retrieved_on="2026-11-18", max_age_days=age)]
                line = ["vc:s1\t" + last_day]
                self.assertEqual(self.stale(last_day, "--fail"), (0, []))
                self.assertEqual(self.stale(next_day, "--fail"), (1, line))
                self.assertEqual(self.stale(next_day), (0, line))

    def test_stale_fail_exit_code_reaches_the_shell(self):
        self.tree.write()
        args = ("stale", "--root", self.tree.root, "--today", "2027-11-02")
        self.assertEqual(run_cli(*args, "--fail").returncode, 1)
        self.assertEqual(run_cli(*args).returncode, 0)

    def test_stale_reads_migrating_list_and_object_sources(self):
        dated = {"retrieved_on": "2026-01-01", "max_age_days": 10}
        for name, sources in (("list", [{"id": "a", **dated}]), ("object", {"a": dated})):
            with self.subTest(name):
                self.tree.legacy["sources"] = sources
                self.assertEqual(self.stale("2026-01-11", "--fail"), (0, []))
                self.assertEqual(self.stale("2026-01-12", "--fail"), (1, ["legacy:a\t2026-01-11"]))

    def test_stale_treats_undated_sources_as_unknown(self):
        def without(key):
            return {k: v for k, v in make_source().items() if k != key}

        cases = [  # 名前, sources, 出力に出る id
            ("取得日が無い", [without("retrieved_on")], "s1"),
            ("期限が無い", [without("max_age_days")], "s1"),
            ("古い欄名", {"k": {"fetched": "2026-11-01", "max_age_days": 365}}, "k"),
            ("日付の形が違う", [make_source(retrieved_on="2026/11/01")], "s1"),
            ("実在しない日付", [make_source(retrieved_on="2026-02-30")], "s1"),
            ("取得日が数", [make_source(retrieved_on=20261101)], "s1"),
            ("取得日が null", [make_source(retrieved_on=None)], "s1"),
            ("期限が 0", [make_source(max_age_days=0)], "s1"),
            ("期限が真偽値", [make_source(max_age_days=True)], "s1"),
            ("期限が文字列", [make_source(max_age_days="365")], "s1"),
            ("足した日付が 9999-12-31 の翌日", [make_source(max_age_days=self.DAYS_TO_MAX + 1)], "s1"),
            ("timedelta の範囲を超える", [make_source(max_age_days=10**30)], "s1"),
            ("出典が object でない", ["s1"], "sources[0]"),
            ("object の形の値が object でない", {"k": "2026-11-01"}, "k"),
            ("id が無くて日付も無い", [make_source(), {"url": "x"}], "sources[1]"),
            ("空の配列", [], "sources"),
            ("空の object", {}, "sources"),
            ("ほかの型", "s1", "sources"),
            ("sources が無い", None, "sources"),
        ]
        for name, sources, shown in cases:
            with self.subTest(name):
                self.tree.legacy = make_legacy()
                self.tree.legacy["sources"] = sources
                if sources is None:
                    del self.tree.legacy["sources"]
                line = ["legacy\t" + self.UNKNOWN % (1, shown)]
                self.assertEqual(self.stale("2026-11-02", "--fail"), (1, line))
                self.assertEqual(self.stale("2026-11-02"), (0, line))

    def test_stale_accepts_expiry_on_the_last_representable_day(self):
        self.tree.legacy["sources"] = [make_source(max_age_days=self.DAYS_TO_MAX)]
        self.assertEqual(self.stale("9999-12-31", "--fail")[1], ["vc:s1\t2027-11-01"])

    def test_expired_source_without_usable_id_is_named_by_position(self):
        for name, change in (("id が無い", None), ("id が数", 3), ("id が空文字列", ""), ("id が空白だけ", " ")):
            with self.subTest(name):
                broken = make_source(id=change, retrieved_on="2026-01-01", max_age_days=1)
                if change is None:
                    del broken["id"]
                self.tree.legacy["sources"] = [make_source(), broken]
                self.assertEqual(self.stale("2026-11-02"), (0, ["legacy:sources[1]\t2026-01-02"]))

    def test_stale_prints_expired_and_undated_of_one_catalog(self):
        self.tree.legacy["sources"] = [{"id": "a"}, make_source(id="b", max_age_days=1)]
        code, lines = self.stale("2026-11-03", "--fail")
        self.assertEqual(code, 1)
        self.assertCountEqual(lines, ["legacy:b\t2026-11-02", "legacy\t" + self.UNKNOWN % (1, "a")])

    def test_undated_line_names_first_three_ids(self):
        for count in (3, 4):
            with self.subTest(count):
                self.tree.legacy["sources"] = [{"id": "s%d" % i} for i in range(count)]
                self.assertEqual(self.stale("2026-11-02")[1], ["legacy\t" + self.UNKNOWN % (count, "s0, s1, s2")])

    def test_stale_reports_undated_conformant_source(self):
        del self.tree.catalog["sources"][0]["retrieved_on"]
        self.assertEqual(self.stale("2026-11-02", "--fail"), (1, ["vc\t" + self.UNKNOWN % (1, "s1")]))

    def test_stale_rejects_broken_or_missing_catalog_file(self):
        """読めない・無いカタログを、期限内と読み違えない（どちらも --fail が無くても 2）。"""
        for name, rel, break_it in (
            ("移行中のファイルが壊れている", LEGACY_REL, lambda p: p.write_text("{broken", encoding="utf-8")),
            ("移行中のファイルの最上位が配列", LEGACY_REL, lambda p: p.write_text("[]", encoding="utf-8")),
            ("移行中のファイルが無い", LEGACY_REL, Path.unlink),
            ("conformant のファイルが無い", GENERAL_REL, Path.unlink),
        ):
            with self.subTest(name):
                self.tree.write()
                break_it(self.tree.path(rel))
                self.assertEqual(self.run_stale("--today", "2026-11-02")[0], 2)

    def test_stale_rejects_registered_path_it_cannot_read(self):
        for name, i, path in (("形の違う path", 1, "../legacy.json"), ("conformant がディレクトリ", 0, LEGACY_DIR_REL)):
            with self.subTest(name):
                self.tree.index = make_index()
                self.tree.index["catalogs"][i]["path"] = path
                self.assertEqual(self.stale("2026-11-02")[0], 2)

    def test_stale_rejects_unreadable_row_sharing_an_id(self):
        """読めたかは登録の行ごとに見る（同じ id の別の行が読めても、消えたファイルを見落とさない）。"""
        for conformance in ("conformant", "migrating"):
            with self.subTest(conformance):
                self.tree.index = make_index()
                self.tree.index["catalogs"].append(
                    {**self.tree.index["catalogs"][0], "conformance": conformance, "path": "nope.json"})
                self.assertEqual(self.stale("2026-11-02", "--fail")[0], 2)

    def test_stale_rejects_row_it_would_skip(self):
        for name, change in (("id が文字列でない", {"id": 3}), ("conformance が違う", {"conformance": "done"})):
            with self.subTest(name):
                self.tree.index = make_index()
                self.tree.index["catalogs"][0].update(change)
                self.assertEqual(self.stale("2026-11-02", "--fail")[0], 2)

    def test_stale_rejects_index_without_catalogs(self):
        for name, value in (("空の配列", []), ("配列でない", {}), ("欄が無い", None)):
            with self.subTest(name):
                self.tree.index = make_index(catalogs=value)
                if value is None:
                    del self.tree.index["catalogs"]
                self.assertEqual(self.stale("2026-11-02", "--fail")[0], 2)

    def test_stale_rejects_a_migrating_directory(self):
        self.tree.use_legacy_directory()
        self.tree.write()
        for extra in ((), ("--fail",)):
            with self.subTest(extra):
                process = run_cli("stale", "--root", self.tree.root, "--today", "2026-11-02", *extra)
                self.assertEqual((process.returncode, process.stdout), (2, ""), process.stderr)
                self.assertIn("catalogs[1]", process.stderr)

    def test_check_reports_undated_sources_and_passes(self):
        self.tree.legacy["sources"] = [{"id": "a"}, make_source()]
        process = self.check()
        self.assert_ok(process)
        lines = process.stdout.splitlines()
        self.assertEqual(lines[2], "INFO legacy: " + self.UNKNOWN % (1, "a"))
        self.assertTrue(lines[1].startswith("catalog\tlegacy"), lines)
        self.assertTrue(lines[3].startswith("OK "), lines)

    def test_failed_check_prints_no_undated_line(self):
        self.tree.legacy["sources"] = [{"id": "a"}]
        self.tree.catalog["practices"][0]["evidence"] = []
        process = self.check()
        self.assertEqual(process.returncode, 1)
        self.assertNotIn("期限を判定できない", process.stdout + process.stderr)


class OutputTests(Base):
    """出力に、手元の絶対パスと生の制御文字を出さない。"""

    # 制御文字の範囲ごとの両端（C0、DEL と C1、行と段落の区切り、双方向の制御 2 組）と、行と列を壊す改行・タブ
    CODES = (0x00, 0x09, 0x0A, 0x1F, 0x7F, 0x9F, 0x2028, 0x2029, 0x202A, 0x202E, 0x2066, 0x2069)
    CONTROL = "".join(map(chr, CODES))
    ESCAPED = "".join("\\u%04x" % code for code in CODES)

    def assert_hides_root(self, text):
        root = str(self.tree.root.resolve())
        for form in (root, root.replace("\\", "\\\\"), root.replace("\\", "/")):
            self.assertNotIn(form, text)
        self.assertIn("<root>", text)

    def test_input_errors_hide_the_root_path(self):
        index = BP_REL + "/index.json"
        for name, break_it in (
            ("壊れた登録簿", lambda: self.tree.path(index).write_text("{broken", encoding="utf-8")),
            ("登録簿が無い", lambda: self.tree.path(index).unlink()),
            ("最上位が配列", lambda: self.tree.path(GENERAL_REL).write_text("[]", encoding="utf-8")),
        ):
            with self.subTest(name):
                self.tree.write()
                break_it()
                process = run_cli("check", "--root", self.tree.root)
                self.assertEqual(process.returncode, 2, process.stderr)
                self.assert_hides_root(process.stderr)

    def test_unexpected_error_hides_the_root_path(self):
        self.tree.write()
        module = load_module()
        root = str(self.tree.root.resolve())
        text = " ".join((root, root.replace("\\", "\\\\"), root.replace("\\", "/")))
        stderr = io.StringIO()
        with mock.patch.object(module, "validate_index", side_effect=RuntimeError(text)), \
                contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            code = module.main(["check", "--root", str(self.tree.root)])
        self.assertEqual(code, 3)
        self.assert_hides_root(stderr.getvalue())

    def run_main(self, *args, opener=None):
        module = load_module()
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = module.main(list(map(str, args)), opener=opener)
        return code, stdout.getvalue(), stderr.getvalue()

    def assert_escaped(self, text):
        self.assertIn(self.ESCAPED, text)
        for char in set(self.CONTROL) - {"\n", "\t"}:
            self.assertNotIn(char, text)

    def test_every_command_escapes_control_characters(self):
        root = ("--root", self.tree.root)

        def refuse(*args, **kwargs):
            raise OSError("NG" + self.CONTROL)

        def source(**change):
            return lambda: self.tree.catalog["sources"][0].update(change)

        def entry(i, **change):
            return lambda: self.tree.index["catalogs"][i].update(change)

        cases = [  # 名前, 木の変え方, 引数, opener, 終了コード, 見る出力（1 が stdout、2 が stderr）
            ("check の誤り", lambda: self.tree.legacy["vp"][0].update(id="L" + self.CONTROL, src=[]),
             ("check", *root), None, 1, 2),
            ("check の INFO", entry(0, id="vc" + self.CONTROL),
             ("check", *root, "--sources-dir", self.tree.root), None, 1, 1),
            ("list の移行中の行", entry(1, cr="CR" + self.CONTROL), ("list", *root), None, 0, 1),
            ("stale", source(id="s" + self.CONTROL, retrieved_on="2020-01-01"), ("stale", *root), None, 0, 1),
            ("check の判定できない出典", lambda: self.tree.legacy.update(sources=[{"id": "s" + self.CONTROL}]),
             ("check", *root), None, 0, 1),
            ("stale の判定できない出典", source(id="s" + self.CONTROL, retrieved_on=""), ("stale", *root), None, 0, 1),
            ("fetch の失敗", lambda: None, ("fetch", *root, "--catalog", "vc", "--out", self.tree.root / "out"),
             refuse, 1, 2),
            ("入力の誤り", lambda: self.tree.index.update(ledger="none" + self.CONTROL), ("check", *root), None, 2, 2),
            ("引数の誤り", lambda: None, ("check", "--bad" + self.CONTROL), None, 2, 2),
        ]
        for name, change, args, opener, code, stream in cases:
            with self.subTest(name):
                self.tree.index, self.tree.catalog, self.tree.legacy = make_index(), make_catalog(), make_legacy()
                change()
                self.tree.write()
                result = self.run_main(*args, opener=opener)
                self.assertEqual(result[0], code, result)
                self.assert_escaped(result[stream])

    def test_unexpected_error_stays_on_one_line(self):
        self.tree.write()
        module = load_module()
        stderr = io.StringIO()
        with mock.patch.object(module, "validate_index", side_effect=RuntimeError("NG" + self.CONTROL)), \
                contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(module.main(["check", "--root", str(self.tree.root)]), 3)
        self.assert_escaped(stderr.getvalue())
        self.assertEqual(len(stderr.getvalue().splitlines()), 1)

    def test_list_escapes_control_characters_and_keeps_columns(self):
        self.tree.catalog["practices"][0]["id"] = "vc." + self.CONTROL
        self.tree.write()
        process = run_cli("list", "--root", self.tree.root)
        self.assert_ok(process)
        self.assert_escaped(process.stdout)
        self.assertEqual([line.count("\t") for line in process.stdout.splitlines()], [3, 2])


class SchemaTests(unittest.TestCase):
    """catalog.schema.json と script の定数が同じ事を言っているか。"""

    SCHEMA = HERE.parent / "best-practices" / "catalog.schema.json"

    @staticmethod
    def drift(schema, module):
        """スキーマと script で違う欄・列挙の一覧を返す。"""
        out = []
        defs = schema["$defs"]
        for name, node, keys in (("catalog", schema, module.CATALOG_KEYS),
                                 ("source", defs["source"], module.SOURCE_KEYS),
                                 ("practice", defs["practice"], module.PRACTICE_KEYS),
                                 ("evidence", defs["evidence"], module.EVIDENCE_KEYS)):
            if node.get("additionalProperties") is not False:
                out.append("%s: additionalProperties" % name)
            declared = {key: key in node["required"] for key in node["properties"]}
            out += ["%s.%s" % (name, key) for key in sorted(set(declared) | set(keys))
                    if declared.get(key) != keys.get(key)]
        for name, node, allowed in (
            ("authority", defs["source"], module.AUTHORITIES), ("read_status", defs["source"], module.READ_STATUS),
            ("normativity", defs["practice"], module.NORMATIVITY), ("quote_kind", defs["evidence"], module.QUOTE_KINDS),
        ):
            out += ["%s: %s" % (name, value) for value in sorted(set(node["properties"][name]["enum"]) ^ set(allowed))]
        locators = {key for option in defs["source"]["anyOf"] for key in option["required"]}
        out += ["locator: %s" % key for key in sorted(locators ^ set(module.LOCATOR_KEYS))]
        return out

    def setUp(self):
        self.module = load_module()
        self.schema = json.loads(self.SCHEMA.read_text(encoding="utf-8"))

    def test_schema_and_script_agree(self):
        self.assertEqual(self.drift(self.schema, self.module), [])

    def test_schema_drift_is_reported(self):
        for change, expected in (
            ({"SOURCE_KEYS": {**self.module.SOURCE_KEYS, "extra": False}}, "source.extra"),
            ({"PRACTICE_KEYS": {**self.module.PRACTICE_KEYS, "check": False}}, "practice.check"),
            ({"NORMATIVITY": self.module.NORMATIVITY + ("maybe",)}, "normativity: maybe"),
            ({"LOCATOR_KEYS": self.module.LOCATOR_KEYS + ("arxiv",)}, "locator: arxiv"),
            ({"CATALOG_KEYS": {**self.module.CATALOG_KEYS, "extra": False}}, "catalog.extra"),
            ({"EVIDENCE_KEYS": {**self.module.EVIDENCE_KEYS, "extra": False}}, "evidence.extra"),
            ({"AUTHORITIES": self.module.AUTHORITIES + ("maybe",)}, "authority: maybe"),
            ({"READ_STATUS": self.module.READ_STATUS + ("maybe",)}, "read_status: maybe"),
            ({"QUOTE_KINDS": self.module.QUOTE_KINDS + ("maybe",)}, "quote_kind: maybe"),
        ):
            with self.subTest(expected), mock.patch.multiple(self.module, **change):
                self.assertEqual(self.drift(self.schema, self.module), [expected])
        self.schema["$defs"]["source"]["additionalProperties"] = True
        self.assertEqual(self.drift(self.schema, self.module), ["source: additionalProperties"])


class InputErrorTests(Base):
    def test_broken_json_exits_2(self):
        self.tree.write()
        self.tree.path(BP_REL + "/index.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(run_cli("check", "--root", self.tree.root).returncode, 2)

    def test_duplicate_key_exits_2(self):
        self.tree.write()
        text = json.dumps(self.tree.catalog, ensure_ascii=False)
        self.tree.path(GENERAL_REL).write_text('{"domain": "vc", ' + text[1:], encoding="utf-8")
        self.assertEqual(run_cli("check", "--root", self.tree.root).returncode, 2)

    def test_missing_index_exits_2(self):
        self.tree.write()
        self.tree.path(BP_REL + "/index.json").unlink()
        self.assertEqual(run_cli("check", "--root", self.tree.root).returncode, 2)

    def test_non_utf8_input_exits_2(self):
        self.tree.write()
        self.tree.path(GENERAL_REL).write_bytes(b'{"domain": "vc"}' + b"\xff\xfe")
        self.assertEqual(run_cli("check", "--root", self.tree.root).returncode, 2)

    def test_missing_sources_dir_exits_2(self):
        self.tree.write()
        process = run_cli("check", "--root", self.tree.root, "--sources-dir", self.tree.root / "no-such-dir")
        self.assertEqual(process.returncode, 2)

    def test_list_stale_fetch_reject_malformed_catalog(self):
        self.tree.write()
        self.tree.path(GENERAL_REL).write_text("[1, 2]", encoding="utf-8")
        for args in (("list",), ("stale",), ("fetch", "--catalog", "vc", "--out", self.tree.root / "o")):
            with self.subTest(args=args[0]):
                process = run_cli(*args, "--root", self.tree.root)
                self.assertEqual(process.returncode, 2, process.stderr)
        self.assertFalse((self.tree.root / "o").exists())

    def test_fetch_rejects_bad_catalog_id(self):
        self.tree.write()
        for value in ("../x", "a/b", "C:/x", "nope"):
            with self.subTest(catalog=value):
                out = self.tree.root / "fetch-out"
                process = run_cli("fetch", "--catalog", value, "--out", out, "--root", self.tree.root)
                self.assertEqual(process.returncode, 2, process.stderr)
                self.assertFalse(out.exists())
                self.assertFalse((self.tree.root / "x").exists())

    def test_bad_arguments_exit_2(self):
        self.tree.write()
        self.assertEqual(run_cli("nonsense").returncode, 2)
        self.assertEqual(run_cli("stale", "--root", self.tree.root, "--today", "2026/11/28").returncode, 2)


class ScanBase(Base):
    """git に載せた木で scan を回す土台。"""

    SKILL = ".claude/skills/foo/SKILL.md"

    def write_text(self, rel, text):
        p = self.tree.path(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def scan(self, files, untracked=()):
        """legacy は foo の SKILL.md から引かれている木に files を足し、git に載せてから scan する。"""
        self.tree.write()
        for rel, text in {self.SKILL: "legacy.json を読む", **files}.items():
            self.write_text(rel, text)
        for args in (["init", "-q", "--template="], ["add", "-A"]):
            subprocess.run(["git", "-C", str(self.tree.root), *args], check=True, capture_output=True,
                           env=self.clean_env())
        for rel, text in dict(untracked).items():
            self.write_text(rel, text)
        return run_cli("scan", "--root", self.tree.root, env=self.clean_env())

    @staticmethod
    def clean_env(**extra):
        return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, **extra}


class PracticeReferenceTests(ScanBase):
    """scan: 引いている項目の ID が実在し、どの項目もどこかから引かれているか。"""

    CRITERIA = ".claude/skills/bar/criteria/a.json"
    BY_ID = {"CLAUDE.md": "vc.small-changes"}

    def two_items(self, **ext):
        self.tree.catalog["practices"].append(make_practice(id="vc.group.second"))
        if ext:
            self.tree.catalog["ext"] = ext

    def test_unknown_ids_fail(self):
        process = self.scan({**self.BY_ID, self.CRITERIA: '{"basis": ["vc.smal-changes", "L-1", "L-9"]}'})
        self.assertEqual(process.returncode, 1, process.stdout)
        self.assertEqual(process.stderr.splitlines(), [
            "%s: L-9: 登録簿に無い項目の ID" % self.CRITERIA,
            "%s: vc.smal-changes: 登録簿に無い項目の ID" % self.CRITERIA])

    def test_things_that_are_not_ids_pass(self):
        self.assert_ok(self.scan({**self.BY_ID, self.SKILL: (
            "legacy.json vc.json vc.schema.json vc.yml vc.md my-vc.nope vc.group.* vc.* vc.small-changes. XL-9 L-1a L-1〜9")}))

    def test_uncited_practice_fails(self):
        self.two_items()
        self.assert_fails_with(self.scan(self.BY_ID), "vc.group.second: どこからも引かれていない")

    def test_file_name_covers_every_practice(self):
        self.two_items()
        process = self.scan({**self.BY_ID, self.SKILL: "legacy.json vc.json"})
        self.assert_ok(process)
        self.assertIn("INFO vc: ファイル名で引かれている。ID でも引かれている項目は 2 件中 1 件\n", process.stdout)

    def test_reasoned_uncited_passes(self):
        self.two_items(uncited=[{"ids": ["vc.group.second"], "reason": "使う場面がまだ無い"}])
        self.assert_ok(self.scan(self.BY_ID))
        self.assert_ok(self.scan({**self.BY_ID, self.SKILL: "legacy.json vc.json"}))  # 名前が書かれても理由は残せる

    def test_id_after_json_escape_is_found(self):
        self.two_items()
        for text in ("根拠:\n%s", "根拠。%s"):
            with self.subTest(text):
                self.assert_ok(self.scan({**self.BY_ID, self.CRITERIA: json.dumps([text % "vc.group.second"])}))

    def test_only_reference_after_json_escape_makes_catalog_used(self):
        self.assert_ok(self.scan({self.CRITERIA: json.dumps(["根拠:\nvc.small-changes"])}))

    def test_group_reference_alone_does_not_hide_uncited_items(self):
        self.two_items()
        self.assert_fails_with(self.scan({"CLAUDE.md": "vc.small-changes.*"}), "vc.group.second: どこからも引かれていない")

    def test_practice_named_like_a_suffix_is_an_id(self):
        self.tree.catalog["practices"].append(make_practice(id="vc.json-output"))
        self.assert_ok(self.scan({"CLAUDE.md": "vc.small-changes vc.json-output"}))

    def test_catalog_does_not_cite_itself(self):
        rel = ".claude/skills/bar/criteria/vc.json"
        self.tree.index["catalogs"][0]["path"] = rel
        self.two_items()
        process = self.scan({**self.BY_ID, rel: json.dumps(self.tree.catalog, ensure_ascii=False)})
        self.assert_fails_with(process, "vc.group.second: どこからも引かれていない")

    def test_stale_uncited_fails(self):
        self.two_items(uncited=[{"ids": ["vc.group.second", "vc.small-changes", "vc.gone"], "reason": "まだ無い"}])
        process = self.scan(self.BY_ID)
        self.assertEqual(process.returncode, 1, process.stdout)
        self.assertEqual(process.stderr.splitlines(), [
            "vc: ext.uncited: vc.gone は項目に無い。一覧から外す",
            "vc: ext.uncited: vc.small-changes は ID で引かれている。一覧から外す"])

    def test_malformed_ext_fails(self):
        self.two_items()
        for ext in ({"uncited": {}}, {"uncited": [{"ids": ["vc.group.second"]}]},
                    {"uncited": [{"ids": ["vc.group.second"], "reason": " "}]},
                    {"uncited": [{"ids": "vc.group.second", "reason": "a"}]},
                    {"same_refs": [{"files": ["a", "b"]}]}, {"same_refs": [{"marker": "", "files": ["a", "b"]}]},
                    {"same_refs": [{"marker": "a", "files": ["a"]}]}):
            with self.subTest(ext):
                self.tree.catalog["ext"] = ext
                process = self.scan(self.BY_ID)
                expected = {"uncited": "vc: ext.uncited: [{ids: ", "same_refs": "vc: ext.same_refs: [{marker: "}
                self.assert_fails_with(process, expected[next(iter(ext))])


class SameRefsTests(ScanBase):
    """scan: ext.same_refs の file が、目印の行で同じ項目の組を引いているか。"""

    A, B = "workflows/a.md", ".claude/skills/bar/criteria/b.json"
    BOTH = "- 変更の最小性: （根拠: vc.small-changes・vc.second）"

    def setUp(self):
        super().setUp()
        self.tree.catalog["practices"].append(make_practice(id="vc.second"))
        self.tree.catalog["ext"] = {"same_refs": [{"marker": "変更の最小性", "files": [self.A, self.B]}]}

    def scan_pair(self, a, b):
        return self.scan({self.A: a, self.B: json.dumps({"checks": [b]}, ensure_ascii=False, indent=1),
                          "CLAUDE.md": "vc.json"})

    def test_same_refs_pass(self):
        self.assert_ok(self.scan_pair("変更の最小性を見る\n" + self.BOTH + "\nvc.second は別の話", self.BOTH))

    def test_missing_id_fails(self):
        process = self.scan_pair(self.BOTH, "変更の最小性（根拠: vc.small-changes）と別の行")
        self.assertEqual(process.returncode, 1, process.stdout)
        self.assertEqual(process.stderr.splitlines(), [
            "vc: ext.same_refs: %s: 「変更の最小性」の行に vc.second が無い（ほかの file にはある）" % self.B])

    def test_no_marker_line_fails(self):
        process = self.scan_pair("vc.small-changes・vc.second", self.BOTH)
        self.assert_fails_with(process, "%s: 「変更の最小性」の行に vc.second, vc.small-changes が無い" % self.A)

    def test_no_ids_anywhere_fails(self):
        self.assert_fails_with(self.scan_pair("変更の最小性", "変更の最小性"), "どの file の「変更の最小性」の行にも ID が無い")

    def test_unread_file_fails(self):
        self.tree.catalog["ext"]["same_refs"][0]["files"].append("docs/c.md")
        self.assert_fails_with(self.scan_pair(self.BOTH, self.BOTH), "docs/c.md: scan が読む file に無い")


class CriteriaBasisTests(ScanBase):
    """scan: 採点に使う観点の全部が、根拠の ID か、出典の無い運用判断の理由を持つか。"""

    BASIS = ".claude/skills/_shared/criteria-basis.json"
    A = ".claude/skills/bar/criteria/a.json"
    B = ".claude/skills/bar/criteria/b.json"

    def setUp(self):
        super().setUp()
        self.tree.use_legacy_directory()
        self.tree.write_json(LEGACY_DIR_REL + "/rule.one.json", {"id": "rule.one"})
        self.tree.write_json(LEGACY_DIR_REL + "/index.json", {})
        self.tree.index["catalogs"].append(
            {"id": "docs", "path": LEGACY_REL, "domain": "docs", "owner_skill": "foo", "conformance": "migrating",
             "cr": "CR-1", "items": {"at": ["vp"], "source": "src", "count": 3, "unsourced": ["L-3"]}})
        self.tree.legacy = make_legacy({"id": "L-1", "src": ["s"]}, {"id": "plain-name", "src": ["s"]}, {"id": "L-3"})

    def scan_basis(self, a, basis, b=None):
        files = {"CLAUDE.md": "vc.small-changes", self.A: json.dumps(a), self.BASIS: json.dumps(basis)}
        if b is not None:
            files[self.B] = json.dumps(b)
        return self.scan(files)

    def scored(self, at=("checks",), **extra):
        return self.declare(scored=[{"path": self.A, "at": list(at), **extra}])

    @staticmethod
    def declare(**rows):
        return {"schema": "criteria-basis/v1", "scored": [], "pending": [], "not_scored": [], **rows}

    def assert_errors(self, process, *expected):
        self.assertEqual(process.returncode, 1, process.stdout)
        self.assertEqual(process.stderr.splitlines(), ["観点の根拠: " + e for e in expected])

    def test_every_kind_of_basis_passes(self):
        process = self.scan_basis({"axes": [
            {"checks": [{"id": "a", "practices": ["vc.small-changes", "L-1", "plain-name"]},
                        {"id": "b", "principles": ["rule.one"]}]},
            {"checks": [{"id": "c", "operational_reason": "当たる項目が無い"},
                        {"id": "d", "practices": ["L-1"], "operational_reason": "残りは運用判断"}]}]},
            self.scored(at=("axes", "checks")))
        self.assert_ok(process)
        self.assertIn("INFO 観点の根拠: 済み 1 file・4 観点、まだ 0 file・0 観点\n", process.stdout)

    def test_missing_or_wrong_basis_fails(self):
        process = self.scan_basis({"checks": [
            {"id": "none"},
            {"id": "blank", "operational_reason": " "},
            {"id": "shape", "practices": "vc.small-changes"},
            {"id": "empty", "practices": [], "operational_reason": "理由"},
            {"id": "wrong", "practices": ["plain-nam", "s", "rule.one"]},
            {"id": "unsourced", "practices": ["L-3"]},
            {"id": "principle", "principles": ["plain-name", "index"]},
            {"id": "good", "operational_reason": "理由"},
            {"name": "id が無い"}]}, self.scored())
        no_basis = "principles・practices・operational_reason のどれも無い"
        self.assert_errors(
            process,
            "%s: none: %s" % (self.A, no_basis),
            "%s: blank: operational_reason: 空でない文字列にする" % self.A,
            "%s: shape: practices: 空でない、ID の配列にする" % self.A,
            "%s: empty: practices: 空でない、ID の配列にする" % self.A,
            "%s: wrong: practices: plain-nam は出典のある項目として登録簿に無い" % self.A,
            "%s: wrong: practices: s は出典のある項目として登録簿に無い" % self.A,
            "%s: wrong: practices: rule.one は出典のある項目として登録簿に無い" % self.A,
            "%s: unsourced: practices: L-3 は出典のある項目として登録簿に無い" % self.A,
            "%s: principle: principles: plain-name は公式の原則のカタログに無い" % self.A,
            "%s: principle: principles: index は公式の原則のカタログに無い" % self.A,
            "%s: checks[8]: %s" % (self.A, no_basis))
        self.assertIn("済み 1 file・1 観点、", process.stdout)  # 根拠の無い観点は数えない

    def test_map_in_the_same_file_counts_as_practices(self):
        data = {"block": {"items": [{"id": "a"}, {"id": "b"}, {"id": "c"}]},
                "refs": {"by": {"a": ["vc.small-changes"], "b": ["other-name"], "old": ["L-1"]}}}
        self.assert_errors(self.scan_basis(data, self.scored(at=("block", "items"), map=["refs", "by"])),
                           "%s: map: old という観点が無い" % self.A,
                           "%s: b: practices: other-name は出典のある項目として登録簿に無い" % self.A,
                           "%s: c: principles・practices・operational_reason のどれも無い" % self.A)

    def test_unreachable_or_empty_place_fails(self):
        for data, extra, expected in (
            ({"renamed": [{"id": "a", "operational_reason": "x"}]}, {}, "at: checks を配列として辿れない"),
            ({"checks": []}, {}, "at: checks に観点が 1 件も無い"),
            ({"checks": [{"id": "a", "operational_reason": "x"}]}, {"map": ["refs"]}, "map: refs を辿れない"),
        ):
            with self.subTest(expected):
                self.assert_errors(self.scan_basis(data, self.scored(**extra)), "%s: %s" % (self.A, expected))

    def test_declaration_covers_every_criteria_file_once(self):
        row = {"path": self.A, "at": ["checks"]}
        done = {"checks": [{"id": "a", "operational_reason": "x"}]}
        gone = {"path": "gone.json", "reason": "形だけ"}
        process = self.scan_basis(done, self.declare(
            scored=[row, row, {"path": "gone-too.json", "at": ["checks"]}],
            not_scored=[{"path": self.A, "reason": "形だけ"}, gone, gone]), b={})
        self.assert_errors(
            process,
            "%s: checks: 2 回書かれている" % self.A,
            "gone-too.json: 宣言した file が無い",
            "%s: not_scored とほかの区分の両方にある" % self.A,
            "gone.json: 宣言した file が無い",
            "gone.json: not_scored に 2 回書かれている",
            "%s: 宣言に無い（%s の scored・pending・not_scored のどれかに書く）" % (self.B, self.BASIS))

    def test_malformed_declaration_fails(self):
        good = {"path": self.A, "at": ["checks"]}
        for basis, expected in (
            ([], "宣言: object にする"),
            (self.declare(scored=[good], schema="criteria-basis/v2"), "宣言: schema: "),
            (self.declare(scored=[good], pending={}), "宣言: pending: 配列にする"),
            (self.declare(scored=[{**good, "at": "checks"}]), "scored[0]: at: "),
            (self.declare(scored=[{**good, "map": []}]), "scored[0]: map: "),
            (self.declare(scored=[good], pending=[{**good, "cr": "CR-1"}]), "pending[0]: reason: "),
            (self.declare(scored=[good], not_scored=[{"path": self.B, "reason": " "}]), "not_scored[0]: reason: "),
        ):
            with self.subTest(expected):
                self.assert_fails_with(
                    self.scan_basis({"checks": [{"id": "a", "operational_reason": "x"}]}, basis), "観点の根拠: ", expected)

    def test_pending_is_counted_until_done(self):
        def pending(cr):
            return self.declare(pending=[{"path": self.A, "at": ["checks"], "cr": cr, "reason": "担当が使用中"}])

        half = {"checks": [{"id": "a", "operational_reason": "x"}, {"id": "b"}]}
        process = self.scan_basis(half, pending("CR-1"))
        self.assert_ok(process)
        self.assertIn("INFO 観点の根拠: 済み 0 file・0 観点、まだ 1 file・1 観点\n"
                      "INFO 観点の根拠: まだ %s: checks: 2 観点のうち 1（CR-1）\n" % self.A, process.stdout)
        fix = "根拠を付けて scored へ移すか、引き継ぐ課題の番号へ直す"
        for cr in ("CR-2", "CR-9"):
            with self.subTest(cr):
                self.assert_errors(self.scan_basis(half, pending(cr)),
                                   "%s: checks: %s は台帳で動いていない。%s" % (self.A, cr, fix))
        self.assert_errors(self.scan_basis({"checks": [{"id": "a", "operational_reason": "x"}]}, pending("CR-1")),
                           "%s: checks: 全部に根拠が付いた。pending から scored へ移す" % self.A)
        self.tree.ledger = []
        self.assert_errors(self.scan_basis(half, pending("CR-1")),
                           "%s: checks: CR-1 は台帳で動いていない。%s" % (self.A, fix))

    def test_wrong_id_in_pending_is_reported(self):
        pending = self.declare(pending=[{"path": self.A, "at": ["checks"], "cr": "CR-1", "reason": "担当が使用中"}])
        self.assert_errors(self.scan_basis({"checks": [{"id": "a", "practices": ["typo"]}, {"id": "b"}]}, pending),
                           "%s: a: practices: typo は出典のある項目として登録簿に無い" % self.A)

    def test_broken_criteria_file_does_not_hide_other_errors(self):
        basis = self.declare(scored=[{"path": self.A, "at": ["checks"]}, {"path": self.B, "at": ["checks"]}])
        process = self.scan({"CLAUDE.md": "vc.small-changes", self.A: "{,}", self.B: '{"checks": []}',
                             self.BASIS: json.dumps(basis)})
        self.assertEqual(process.returncode, 1, process.stdout)
        self.assertIn("a.json: Expecting property name", process.stderr)
        self.assertIn("%s: at: checks に観点が 1 件も無い" % self.B, process.stderr)

    def test_repository_without_declaration_only_informs(self):
        process = self.scan({"CLAUDE.md": "vc.small-changes", self.A: "{}"})
        self.assert_ok(process)
        self.assertIn("INFO 観点の根拠: %s が無いので見ていない\n" % self.BASIS, process.stdout)


class SplitCatalogTests(ScanBase):
    """1 項目 1 file のカタログ（ディレクトリの中の index.json と <ID>.json）を、1 file のカタログと同じに検査する。"""

    CONSUMER = "CLAUDE.md"
    MARK = "zz-marker-zz"

    def setUp(self):
        super().setUp()
        self.reset()

    def reset(self):
        """領域名 split のカタログに、頭が hooks と rules の項目を 1 件ずつ置く。"""
        self.tree.index = make_index()
        self.tree.index["catalogs"].append({"id": "split", "path": SPLIT_REL, "domain": "split", "owner_skill": None,
                                            "conformance": "conformant", "cr": None})
        self.tree.split = {
            "index": {"schema": "best-practice-catalog/v1", "domain": "split", "title": "Split",
                      "sources": [make_source()], "practices": ["hooks.first", "rules.second"],
                      "ext": {"id_prefixes": ["hooks", "rules"]}},
            "hooks.first": make_practice(id="hooks.first"),
            "rules.second": make_practice(id="rules.second"),
        }

    def assert_input_error(self, process, *needles):
        self.assertEqual(process.returncode, 2, process.stdout + process.stderr)
        for needle in needles:
            self.assertIn(needle, process.stderr)

    def test_split_catalog_is_checked_like_a_file(self):
        process = self.check()
        self.assert_ok(process)
        self.assertIn("catalog\tsplit\tconformant\titems=2\trules=full\n", process.stdout)

    def test_split_catalog_with_one_practice_and_one_prefix(self):
        del self.tree.split["rules.second"]
        self.tree.split["index"].update(practices=["hooks.first"], ext={"id_prefixes": ["hooks"]})
        process = self.check()
        self.assert_ok(process)
        self.assertIn("catalog\tsplit\tconformant\titems=1\trules=full\n", process.stdout)

    def test_split_catalog_rejects_a_broken_practice(self):
        del self.tree.split["rules.second"]["check"]
        self.assert_fails_with(self.check(), "split:rules.second: check: 必須の欄が無い")

    def test_split_catalog_input_errors(self):
        def practices(value):
            return lambda split: split["index"].update(practices=value)

        def item_id(value):
            return lambda split: split["rules.second"].update(id=value)

        def listed_only(split):
            split["index"]["practices"].append("rules.third")

        def file_only(split):
            split["rules.third"] = make_practice(id="rules.third")

        def not_object(split):
            split["rules.second"] = [self.MARK]

        shape = "practices: 項目の ID の、空でない配列にする"
        cases = [
            ("無い", lambda split: split["index"].pop("practices"), shape),
            ("文字列", practices(self.MARK), shape),
            ("空", practices([]), shape),
            ("文字列でない ID", practices(["hooks.first", 5]), "practices[1]"),
            ("object の並び", practices([make_practice(id="hooks.first", statement=self.MARK)]), "practices[0]"),
            ("空の ID", practices(["hooks.first", ""]), "practices[1]"),
            ("大文字の ID", practices(["hooks.first", "Rules.second"]), "practices[1]"),
            ("ID の重なり", practices(["hooks.first", "rules.second", "hooks.first"]), "hooks.first が重複"),
            ("file が無い", listed_only, "practices と file が合わない: rules.third"),
            ("並びに無い file", file_only, "practices と file が合わない: rules.third"),
            ("id が名前と違う", item_id("rules.other"), "id が file の名前と違う"),
            ("id が文字列でない", item_id(["rules.second"]), "id が file の名前と違う"),
            ("id が無い", lambda split: split["rules.second"].pop("id"), "id が file の名前と違う"),
            ("項目が object でない", not_object, "rules.second.json: カタログの最上位が JSON の object でない"),
        ]
        for name, mutate, needle in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as directory:
                self.tree.root = Path(directory)
                self.reset()
                mutate(self.tree.split)
                process = self.check()
                self.assert_input_error(process, needle)
                self.assertNotIn(self.MARK, process.stderr)

    def test_split_catalog_duplicate_key_exits_2(self):
        self.tree.write()
        text = json.dumps(self.tree.split["rules.second"], ensure_ascii=False)
        self.write_text(SPLIT_REL + "/rules.second.json", '{"id": "rules.second", ' + text[1:])
        self.assert_input_error(run_cli("check", "--root", self.tree.root), "rules.second.json", "duplicate key id")

    def test_split_index_that_is_not_one_object_exits_2(self):
        index = json.dumps(self.tree.split["index"], ensure_ascii=False)
        for name, text, needle in (
                ("配列", '["%s"]' % self.MARK, "object"), ("null", "null", "object"), ("文字列", '"%s"' % self.MARK, "object"),
                ("重複キー", '{"title": "%s", ' % self.MARK + index[1:], "duplicate key title")):
            with self.subTest(name):
                self.tree.write()
                self.write_text(SPLIT_REL + "/index.json", text)
                process = run_cli("check", "--root", self.tree.root)
                self.assert_input_error(process, "index.json" if name == "重複キー" else "split", needle)
                self.assertEqual(process.stdout, "")
                self.assertNotIn(self.MARK, process.stderr)

    def test_deeply_nested_json_is_an_input_error(self):
        deep = "[" * 100000 + '"%s"' % self.MARK + "]" * 100000
        for rel in (BP_REL + "/index.json", GENERAL_REL, SPLIT_REL + "/index.json", SPLIT_REL + "/rules.second.json"):
            with self.subTest(rel):
                self.tree.write()
                self.write_text(rel, deep)
                process = run_cli("check", "--root", self.tree.root)
                self.assert_input_error(process, rel.rsplit("/", 1)[1], "入れ子が深過ぎる")
                self.assertEqual(len(process.stderr.splitlines()), 1)
                self.assertNotIn(self.MARK, process.stdout + process.stderr)

    def test_deep_json_of_the_shared_reader_is_an_input_error(self):
        self.write_text("doc.json", "[" * 100000 + "]" * 100000)
        script = HERE.parents[1] / "architecture-diagram-docs" / "scripts" / "check_doc_practices.py"
        process = subprocess.run([*PYTHON, str(script), "check", str(self.tree.root / "doc.json")],
                                 capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assert_input_error(process, "doc.json", "入れ子が深過ぎる")

    def test_split_catalog_does_not_open_a_file_outside(self):
        # 外に正しい形の file があっても、ID の形で断る
        self.tree.write_json(".claude/skills/_shared/x.json", make_practice(id="../x"))
        for identifier in ("../x", "..\\x", "/x", "C:x"):
            with self.subTest(identifier):
                self.tree.split["index"]["practices"] = ["hooks.first", "rules.second", identifier]
                self.assert_input_error(self.check(), "practices[2]")
                module, opened = load_module(), []
                original = module.read_json
                with mock.patch.object(module, "read_json", side_effect=lambda path: opened.append(Path(path)) or original(path)), \
                        contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(module.main(["check", "--root", str(self.tree.root)]), 2)
                allowed = [self.tree.path(rel).resolve() for rel in (BP_REL + "/index.json", LEDGER_REL, GENERAL_REL, SPLIT_REL)]
                self.assertTrue(opened)
                for path in (path.resolve() for path in opened):
                    self.assertTrue(path in allowed or allowed[-1] in path.parents, path)

    def test_string_practices_in_a_single_file_fail(self):
        self.tree.catalog["practices"] = ["vc.small-changes"]
        self.assert_fails_with(self.check(), "vc: practices[0]: object にする")

    def test_id_prefixes_allow_only_the_listed_heads(self):
        self.assert_ok(self.check())
        for identifier in ("skills.third", "split.third", "hooks.", "hooks..x"):  # 一覧に無い頭、領域名の頭、頭の後ろの形の違い
            with self.subTest(identifier):
                self.reset()
                self.tree.split["index"]["practices"].append(identifier)
                self.tree.split[identifier] = make_practice(id=identifier)
                self.assert_fails_with(self.check(), "split:%s: id" % identifier)
                self.tree.path("%s/%s.json" % (SPLIT_REL, identifier)).unlink()

    def test_id_prefixes_must_be_well_formed_and_used(self):
        for value in (None, "hooks", [], ["hooks", "rules", "hooks"], ["hooks", "rules", "Bad Head"],
                      ["hooks", "rules", 5], ["hooks", "rules", ["x"]]):
            with self.subTest(value=value):
                self.tree.split["index"]["ext"]["id_prefixes"] = value
                self.assert_fails_with(self.check(), "split: top: ext.id_prefixes: [a-z0-9-]+ の、空でなく重なりの無い配列にする")
        self.tree.split["index"]["ext"]["id_prefixes"] = ["hooks", "rules", "unused"]
        self.assert_fails_with(self.check(), "split: top: ext.id_prefixes: unused で始まる項目が無い")

    def test_catalog_without_prefixes_still_needs_the_domain(self):
        self.tree.split["index"]["ext"] = {}
        self.assert_fails_with(self.check(), "split:hooks.first: id: <domain>.<slug> の形にし、domain を 'split' にする")

    def bodies(self, text):
        base = self.tree.root / "bodies"
        (base / "split").mkdir(parents=True, exist_ok=True)
        (base / "split" / "s1.html").write_text(text, encoding="utf-8")
        return base

    def test_split_catalog_quotes_are_compared_with_bodies(self):
        args = ("--require-bodies", "split")
        self.assert_ok(self.check("--sources-dir", self.bodies("<p>keep it small</p>"), *args))
        self.assert_fails_with(self.check("--sources-dir", self.bodies("<p>keep it smalL</p>"), *args),
                               "split:hooks.first: quote: not found", "split:rules.second: quote: not found")
        self.assert_fails_with(self.check("--sources-dir", self.tree.root, *args), "split:s1: 本文が無い")

    def test_fetch_reads_a_split_catalog(self):
        self.tree.split["index"]["sources"].append(make_source(id="s2", url="https://example.org/two"))
        self.tree.write()
        calls = []

        def opener(request, timeout):
            calls.append(request.full_url)
            return contextlib.closing(io.BytesIO(request.full_url.encode()))

        out = self.tree.root / "out"
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            code = load_module().main(["fetch", "--catalog", "split", "--out", str(out), "--root", str(self.tree.root)],
                                      opener=opener)
        self.assertEqual(code, 0)
        self.assertEqual(calls, ["https://example.org/spec", "https://example.org/two"])
        self.assertEqual({p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*.html")},
                         {"split/s1.html": b"https://example.org/spec", "split/s2.html": b"https://example.org/two"})

    def test_stale_reads_a_split_catalog(self):
        self.tree.catalog["sources"][0]["max_age_days"] = 3650
        self.tree.legacy["sources"][0]["max_age_days"] = 3650
        self.tree.split["index"]["sources"][0].update(retrieved_on="2026-11-01", max_age_days=10)
        self.tree.write()
        for today, code, out in (("2026-11-11", 0, ""), ("2026-11-12", 1, "split:s1\t2026-11-11\n")):
            with self.subTest(today):
                process = run_cli("stale", "--root", self.tree.root, "--today", today, "--fail")
                self.assertEqual((process.returncode, process.stdout), (code, out), process.stderr)

    def test_scan_counts_prefixed_ids_and_ignores_unknown_words(self):
        # hooks は一般の語でもあるので、項目に無い hooks.… を書き違いと見ない。領域名の頭は今までどおり見る
        used = "vc.json hooks.first hooks.pre-commit rules.deny"
        process = self.scan({self.CONSUMER: used + " rules.second"})
        self.assert_ok(process)
        self.assertIn("split\tsplit\tCLAUDE.md\n", process.stdout)
        process = self.scan({self.CONSUMER: used + " split.nope"})
        self.assertEqual(process.returncode, 1, process.stdout)
        errors = process.stderr.splitlines()
        self.assertEqual(errors[0], "CLAUDE.md: split.nope: 登録簿に無い項目の ID")
        self.assertTrue(errors[1].startswith("rules.second: どこからも引かれていない"), errors)
        self.assertEqual(len(errors), 2, errors)

    def scan_basis(self, **check):
        a = ".claude/skills/bar/criteria/a.json"
        basis = {"schema": "criteria-basis/v1", "scored": [{"path": a, "at": ["checks"]}], "pending": [], "not_scored": []}
        return self.scan({self.CONSUMER: "vc.json split", a: json.dumps({"checks": [{"id": "c", **check}]}),
                          ".claude/skills/_shared/criteria-basis.json": json.dumps(basis)})

    def test_basis_accepts_principles_of_a_split_catalog(self):
        self.assert_ok(self.scan_basis(principles=["hooks.first"], practices=["vc.small-changes"]))

    def test_basis_rejects_a_principle_written_as_a_practice(self):
        self.assert_fails_with(self.scan_basis(practices=["vc.small-changes", "hooks.first"]),
                               "c: practices: hooks.first は出典のある項目として登録簿に無い")


class NormalizeTests(unittest.TestCase):
    """本文を照合用の文字列にする時、タグだけを消し、文中の < は残す。"""

    def assert_normalized(self, cases):
        normalize = load_module().normalize
        for raw, expected in cases.items():
            with self.subTest(raw):
                self.assertEqual(normalize(raw.encode("utf-8")).strip(), expected)

    def test_normalize_keeps_text_after_a_bare_less_than(self):
        self.assert_normalized({
            "a < b and c > d": "a < b and c > d",
            "run <&3 then stop > here": "run <&3 then stop > here",
            "cmd < file and <b>bold</b>": "cmd < file and bold",
            '<p class="x">one</p>': "one",
            "one<!-- x -->two": "one two",
            "one<br/>two": "one two",
            "use <skill-name> here": "use here",  # 限界: 印の形をした語は消える
        })

    def test_normalize_leaves_broken_tags(self):
        self.assert_normalized({
            "x <p unclosed": "x <p unclosed",
            "a < b": "a < b",
            "a <> b": "a <> b",
            "<<p>q": "< q",
            "<p\nclass=x>q": "q",
        })


class ScanTests(ScanBase):
    """scan: 登録したカタログが、どこかの手順か観点から引かれているか。"""

    def test_scan_finds_reference_by_file_name(self):
        process = self.scan({"workflows/dev/review.md": "分ける時は `general/vc.json` を読む",
                             "CLAUDE.md": "legacy.json"})
        self.assert_ok(process)
        self.assertIn("vc\tvc\tworkflows/dev/review.md\n", process.stdout)
        self.assertIn("legacy\tlegacy\t%s, CLAUDE.md\t名前だけで照らした\n" % self.SKILL, process.stdout)

    def test_scan_finds_reference_by_full_id(self):
        rel = ".claude/skills/bar/criteria/a.json"
        process = self.scan({rel: '{"checks": ["小さい（根拠はother.x/vc.small-changes。）"]}'})
        self.assert_ok(process)
        self.assertIn("vc\tvc\t%s\n" % rel, process.stdout)

    def test_scan_reports_unused_catalog(self):
        other_rel = ".claude/skills/bar/criteria/other.json"
        other = make_catalog(domain="other", practices=[make_practice(
            id="other.x", adaptation="vc.small-changes と vc.json を見る")])
        other_entry = {"id": "other", "path": other_rel, "domain": "other", "owner_skill": None,
                       "conformance": "conformant", "cr": None}
        # 1 つの木に「数えない物」を全部置く。どれか 1 つでも数えると合格になって落ちる
        self.tree.index["catalogs"].append(other_entry)
        process = self.scan({
            other_rel: json.dumps(other, ensure_ascii=False),
            "CLAUDE.md": "other.json",
            ".claude/skills/bar/scripts/test_a.py": "vc.json",
            ".claude/skills/bar/references/changelog.md": "vc.json",
            ".claude/skills/bar/references/history.md": "vc.small-changes",
            ".claude/skills/bar/provenance.json": "vc.json",
            "docs/pages/a.json": "vc.json",
            ".claude/skills/bar/SKILL.md": (
                "my-vc.json vc.json-x vc.json.bak my-vc.small-changes vc.small-changes-more vc.small-changes.more"),
        }, untracked={".claude/skills/baz/SKILL.md": "vc.json"})
        bar = ".claude/skills/bar/SKILL.md"
        self.assertEqual(process.returncode, 1, process.stdout)
        self.assertEqual(process.stderr.splitlines(), [
            "vc: 使う側が無い（手順か観点から引くか、登録を外す）",
            "%s: vc.json-x: 登録簿に無い項目の ID" % bar,
            "%s: vc.small-changes-more: 登録簿に無い項目の ID" % bar,
            "%s: vc.small-changes.more: 登録簿に無い項目の ID" % bar])

    def test_scan_requires_reference_inside_owner_skill(self):
        self.tree.index["catalogs"][0]["owner_skill"] = "bar"
        process = self.scan({"CLAUDE.md": "vc.json", ".claude/skills/bar/SKILL.md": "別の話"})
        self.assert_fails_with(process, "vc: owner_skill の bar から引かれていない")

    def test_scan_finds_directory_catalog(self):
        self.tree.use_legacy_directory()
        process = self.scan({self.SKILL: "`_shared/legacy-dir/` を読む", "CLAUDE.md": "vc.json"})
        self.assert_ok(process)
        self.assertIn("legacy\tlegacy\t%s\t" % self.SKILL, process.stdout)

    def test_scan_outside_git_exits_2(self):
        self.tree.write()
        process = run_cli("scan", "--root", self.tree.root, env=self.clean_env())
        self.assertEqual(process.returncode, 2, process.stderr)
        self.assertIn("git ls-files", process.stderr)
        self.assertNotIn(self.tree.root.name, process.stderr)

    def test_scan_repository_has_no_unused_catalog(self):
        if not (HERE.parents[3] / ".git").exists():
            self.skipTest("git の作業ツリーでない")
        process = run_cli("scan", env=self.clean_env())
        self.assert_ok(process)
        self.assertIn("INFO 観点の根拠: 済み", process.stdout)  # 宣言の file が消えて、見なくなっていない

    def test_scan_consumer_places(self):
        consumer = load_module().CONSUMER
        for rel, expected in {
            ".claude/skills/a/SKILL.md": True,
            ".claude/skills/a/criteria/b.json": True,
            ".claude/skills/a/references/b.md": True,
            ".claude/skills/a/references/sub/historical-notes.md": True,
            ".claude/skills/a/references/history/b.md": True,
            "workflows/a/b.md": True,
            "issue/criteria/a.json": True,
            "CLAUDE.md": True,
            "AGENTS.md": True,
            "REVIEW.md": True,
            ".claude/agent-separation.md": True,
            ".claude/skills/a/references/CHANGELOG.md": False,
            ".claude/skills/a/references/changelog.md": False,
            ".claude/skills/a/references/sub/history.md": False,
            ".claude/skills/_shared/criteria/b.json": False,
            ".claude/skills/a/CHANGELOG.md": False,
            "issue/a.md": False,
            "docs/CLAUDE.md": False,
        }.items():
            with self.subTest(rel):
                self.assertEqual(consumer.fullmatch(rel) is not None, expected)

    def test_scan_does_not_fail_migrating_without_name(self):
        process = self.scan({self.SKILL: "LEG-01 を当てる", "CLAUDE.md": "vc.json"})
        self.assert_ok(process)
        self.assertIn("legacy\tlegacy\t-\t名前だけで照らした\n", process.stdout)

    def test_list_does_not_read_migrating_files_but_scan_does(self):
        self.assert_ok(self.scan({"CLAUDE.md": "vc.json"}))
        self.tree.path(LEGACY_REL).write_text("{broken", encoding="utf-8")
        self.assert_ok(run_cli("list", "--root", self.tree.root, env=self.clean_env()))
        # scan は引かれた ID の実在を見るために中身を読む。読めない時は、見ないまま合格にしない
        self.assertEqual(run_cli("scan", "--root", self.tree.root, env=self.clean_env()).returncode, 2)

    def test_scan_escapes_control_characters(self):
        self.tree.index["catalogs"][0]["domain"] = "v\x1b\tc"
        process = self.scan({"CLAUDE.md": "vc.json"})
        self.assertEqual(process.stdout.splitlines()[0], "vc\tv\\u001b\\u0009c\tCLAUDE.md")
        self.tree.index["catalogs"][0]["id"] = "v\x1b\tc"
        process = self.scan({"CLAUDE.md": "引かない"})
        self.assert_fails_with(process, "v\\u001b\\u0009c: 使う側が無い")

    def test_scan_ignores_inherited_git_environment(self):
        self.assert_ok(self.scan({"CLAUDE.md": "vc.json"}))
        with tempfile.TemporaryDirectory() as other:
            process = run_cli("scan", "--root", self.tree.root, env=self.clean_env(
                GIT_DIR=other, GIT_INDEX_FILE=str(Path(other) / "index"), GIT_WORK_TREE=other))
        self.assert_ok(process)

    def test_scan_skips_tracked_file_missing_from_worktree(self):
        self.assert_ok(self.scan({"CLAUDE.md": "vc.json"}))
        self.tree.path("CLAUDE.md").unlink()
        process = run_cli("scan", "--root", self.tree.root, env=self.clean_env())
        self.assert_fails_with(process, "vc: 使う側が無い")

    def test_scan_reports_bad_path(self):
        self.tree.index["catalogs"][1]["path"] = "../legacy.json"
        process = self.scan({"CLAUDE.md": "vc.json"})
        self.assert_fails_with(process, "legacy: path:")

    def test_scan_without_git_exits_2(self):
        self.tree.write()
        module = load_module()
        stderr = io.StringIO()
        with mock.patch.object(module.subprocess, "run", side_effect=FileNotFoundError("git")), \
                contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            code = module.main(["scan", "--root", str(self.tree.root)])
        self.assertEqual(code, 2)
        self.assertIn("git ls-files を実行できない", stderr.getvalue())


class UnregisteredSourceTests(ScanBase):
    """scan: 出典の欄を持つのに、登録簿に無い JSON を見つける。"""

    USED = {"CLAUDE.md": "vc.json"}
    CITED = json.dumps({"sources": [{"id": "a", "url": "https://example.org/a"}]})

    def test_shapes_that_carry_sources(self):
        cites = load_module().cites_sources
        url = "https://example.org/a"
        for value, expected in (
            ({"sources": [{"id": "a", "url": url}]}, True),
            ({"sources": {"a": {"isbn": "978-0"}}}, True),
            ({"rows": [{"sources": [{"doi": "10.1/x"}]}]}, True),
            ({"checks": [{"source_url": url}]}, True),
            ({"basis": {"agrees": [{"url": url, "quote": ["q"]}]}}, True),
            ({"log": [{"url": url, "fetched_on": "2026-01-01"}]}, True),
            ([{"url": url, "retrieved": "2026-01-01"}], True),
            ({"sources": [{"path": "a.json"}, "a.json"]}, False),
            ({"sources": ["https://example.org/a"]}, True),
            ({"source": {"title": "t", "url": url}}, True),
            ({"x": {"source": url + "（2026-01-01 取得）"}}, True),
            ({"rows": [{"source": [{"standard_id": "ISO 1"}]}]}, True),
            ([{"url": "http://example.org/a", "fetched": "2026-01-01"}], True),
            ([{"url": url, "retrieved_on": "2026-01-01"}], True),
            ({"source": "S1", "sources": {"path": "a.json"}}, False),
            ({"basis": url}, True),
            ({"basis": [url]}, True),
            ({"loop": {"basis": [{"url": url, "section": "s"}]}}, True),
            ({"basis": {"agrees": {"url": url}}}, True),
            ({"basis": "計測した値"}, False),
            ({"source": "公式 docs（%s）" % url}, True),
            ({"links": [{"url": url, "title": "t"}]}, False),
            ({"sources": [{"url": ""}], "source_url": None}, False),
            ({"facts": [{"url": "出典の時: 本文に載せた URL", "quote": "原文"}], "source_url": "URL を書く"}, False),
            ({"rows": [{"quote": "q", "fetched": "2026-01-01"}]}, False),
            ("text", False), (None, False),
        ):
            with self.subTest(value=value):
                self.assertEqual(cites(value), expected)

    def test_unregistered_file_fails_with_its_path(self):
        process = self.scan({**self.USED, ".claude/x.json": self.CITED})
        self.assert_fails_with(process, ".claude/x.json: 出典の欄を持つのに、登録簿に無い")
        self.assertEqual(len(process.stderr.strip().splitlines()), 1, process.stderr)

    def test_excluded_file_and_directory_pass(self):
        self.tree.index["excluded"] = [{"path": ".claude/x.json", "reason": "r"}, {"path": "issue/criteria", "reason": "r"}]
        self.assert_ok(self.scan({**self.USED, ".claude/x.json": self.CITED, "issue/criteria/sub/a.json": self.CITED}))

    def test_excluded_directory_does_not_cover_a_longer_name(self):
        self.tree.index["excluded"] = [{"path": "issue/criteria", "reason": "r"}]
        process = self.scan({**self.USED, "issue/criteria-old/a.json": self.CITED})
        self.assert_fails_with(process, "issue/criteria-old/a.json")

    def test_files_of_a_registered_directory_pass(self):
        self.tree.use_legacy_directory()
        self.assert_ok(self.scan({self.SKILL: "legacy-dir", **self.USED, LEGACY_DIR_REL + "/a.json": self.CITED}))

    def test_excluded_path_is_compared_in_its_normal_form(self):
        self.tree.index["excluded"] = [{"path": "./.claude//x.json", "reason": "r"}, {"path": "issue/criteria/", "reason": "r"}]
        self.assert_ok(self.scan({**self.USED, ".claude/x.json": self.CITED, "issue/criteria/a.json": self.CITED}))

    def test_excluded_path_that_is_gone_fails(self):
        self.tree.index["excluded"] = [{"path": ".claude/gone.json", "reason": "r"}]
        self.assert_fails_with(self.scan(self.USED), "excluded: .claude/gone.json が無い")

    def test_file_with_a_byte_order_mark_is_read(self):
        process = self.scan({**self.USED, ".claude/x.json": "\ufeff" + self.CITED})
        self.assert_fails_with(process, ".claude/x.json: 出典の欄を持つのに")

    def test_untracked_file_is_not_read(self):
        self.assert_ok(self.scan(self.USED, untracked={".claude/x.json": self.CITED}))

    def test_unreadable_json_is_reported_without_failing(self):
        process = self.scan({**self.USED, "docs/broken.json": "{", "docs/commented.json": "// c\n{}",
                             "docs/deep.json": "[" * 100000})
        self.assert_ok(process)
        for rel in ("docs/broken.json", "docs/commented.json", "docs/deep.json"):
            self.assertIn("INFO %s: JSON として読めないので、出典の欄を見ていない" % rel, process.stdout)


class UnexpectedErrorTests(Base):
    def test_unexpected_exception_exits_3(self):
        self.tree.write()
        module = load_module()

        def boom(*args, **kwargs):
            raise RuntimeError("boom")

        module.validate_index = boom
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            code = module.main(["check", "--root", str(self.tree.root)])
        self.assertEqual(code, 3)
        self.assertEqual(len(stderr.getvalue().strip().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
