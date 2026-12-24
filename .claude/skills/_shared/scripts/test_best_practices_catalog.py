"""best_practices_catalog.py の試験（unittest）。

一時ディレクトリに repo の最小の木（登録簿・一般カタログ・課題台帳）を作り、--root で指して検査する。
fixture には一般名だけを使う。
"""

import contextlib
import copy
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
BP_REL = ".claude/skills/_shared/best-practices"
LEDGER_REL = ".claude/skills/_shared/compliance-status.json"
GENERAL_REL = BP_REL + "/general/vc.json"
LEGACY_REL = ".claude/skills/foo/criteria/legacy.json"
LEGACY_DIR_REL = ".claude/skills/_shared/legacy-dir"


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
             "conformance": "migrating", "cr": "CR-1"},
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
        self.ledger = {"findings": [{"id": "CR-1", "status": "open"}, {"id": "CR-2", "status": "done"}]}

    def path(self, rel):
        return self.root / rel

    def write_json(self, rel, value):
        p = self.path(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

    def write(self):
        self.write_json(BP_REL + "/index.json", self.index)
        self.write_json(GENERAL_REL, self.catalog)
        self.write_json(LEDGER_REL, self.ledger)
        self.write_json(LEGACY_REL, {"schema": "legacy/v1", "anything": ["形の違うカタログ"]})
        self.path(LEGACY_DIR_REL).mkdir(parents=True, exist_ok=True)
        return self


def run_cli(*args, env=None):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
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
        # legacy は形の違うカタログだが、migrating なので形は検査しない
        self.assert_ok(self.check())

    def test_directory_catalog_path_passes(self):
        self.tree.index["catalogs"][1]["path"] = LEGACY_DIR_REL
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
            [sys.executable, str(SCRIPT), "check", "--root", str(self.tree.root)],
            capture_output=True, env=env,
        )
        self.assertEqual(process.returncode, 1, process.stderr)
        self.assertNotIn(b"Traceback", process.stderr)

    def test_repository_catalog_passes(self):
        process = run_cli("check")
        self.assert_ok(process)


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
        self.tree.index["catalogs"][1].update(conformance="conformant", path=LEGACY_DIR_REL, cr=None)
        self.tree.index["migrating_allowlist"] = []
        self.assert_fails_with(self.check(), "legacy: path")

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


class ScanTests(Base):
    """scan: 登録したカタログが、どこかの手順か観点から引かれているか。"""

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
        for args in (["init", "-q"], ["add", "-A"]):
            subprocess.run(["git", "-C", str(self.tree.root), *args], check=True, capture_output=True,
                           env=self.clean_env())
        for rel, text in dict(untracked).items():
            self.write_text(rel, text)
        return run_cli("scan", "--root", self.tree.root, env=self.clean_env())

    @staticmethod
    def clean_env(**extra):
        return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, **extra}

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
        self.assert_fails_with(process, "vc: 使う側が無い")
        self.assertEqual(len(process.stderr.strip().splitlines()), 1, process.stderr)

    def test_scan_requires_reference_inside_owner_skill(self):
        self.tree.index["catalogs"][0]["owner_skill"] = "bar"
        process = self.scan({"CLAUDE.md": "vc.json", ".claude/skills/bar/SKILL.md": "別の話"})
        self.assert_fails_with(process, "vc: owner_skill の bar から引かれていない")

    def test_scan_finds_directory_catalog(self):
        self.tree.index["catalogs"][1]["path"] = LEGACY_DIR_REL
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
        self.assert_ok(run_cli("scan", env=self.clean_env()))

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
