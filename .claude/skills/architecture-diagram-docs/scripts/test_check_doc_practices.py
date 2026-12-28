#!/usr/bin/env python3
"""check_doc_practices.py（文書整備の観点 JSON の検査）の試験（標準ライブラリ unittest）。

実行: python -X utf8 -B .claude/skills/architecture-diagram-docs/scripts/test_check_doc_practices.py

必須キーの一覧は、共通の形（best-practice-catalog/v1）とこのカタログの ext の欄の決まりから、この試験の中で独立に
書き起こしたもの。実装の定数を import して使わない（実装の誤りを試験が写さないため）。

エラー文の契約: 1 件の誤りを 1 行で、"doc-practices:<位置>: <キー>: <内容>" の形で返す（最上位は "doc-practices: top: ..."）。
  位置 = 出典の id（無ければ sources[i]）/ 観点の id（無ければ practices[i]）
  欄・列挙・日付・参照・本文との照合の内容の文は、共通の検査（best_practices_catalog.py）が決める。
試験は「指定の 位置: キー: で始まる行がある」で照合する（全部のキーを 1 行に並べる誤りは通らない）。
"""
import copy
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_doc_practices as C  # noqa: E402

SKILL = HERE.parent
REAL = SKILL / "criteria" / "doc-practices.json"
REPO_ROOT = SKILL.parents[2]
CACHE = REPO_ROOT / ".tmp" / "doc-sources"

BODY_A = b"<html><head><style>.x{}</style><script>var q='hidden quote text here';</script></head>" \
         b"<body><p>Every diagram should have a title\n   describing the diagram type &amp; scope.</p></body></html>"
SHA_A = hashlib.sha256(BODY_A).hexdigest()
QUOTE_A = "Every diagram should have a title describing the diagram type & scope."
BODY_B = b"<p>second body</p>"


METHOD = {"how_read": "a", "origin_rule": "b", "paraphrase_rule": "c", "cache": "d", "license_policy": "e", "reverify": "f"}
PID = "technical-documentation.doc-01"
TOP = " top"


def pid(num):
    return "technical-documentation.doc-" + num


def minimal():
    """共通の形の、観点 1 件のカタログ。"""
    return {
        "schema": "best-practice-catalog/v1",
        "domain": "technical-documentation",
        "title": "試験用",
        "sources": [{"id": "src-a", "title": "A", "publisher": "P", "authority": "community-guide", "retrieved_on": "2026-11-25",
                     "max_age_days": 365, "read_status": "verbatim", "license": "CC BY 4.0", "url": "https://example.com/a",
                     "sha256": SHA_A, "ext": {"kind": "community-standard", "method": "raw-http"}}],
        "practices": [{"id": PID, "title": "題", "statement": "題を付ける。", "check": "題があるか。", "normativity": "must",
                       "evidence": [{"source_id": "src-a", "locator": "冒頭", "quote": QUOTE_A, "quote_kind": "verbatim"}],
                       "ext": {"phase": "notation", "check_method": "machine", "must_pass": True, "origin": "community"}}],
        "ext": {"how_to_read": "h", "retrieved": "2026-11-25", "purpose": "試験用", "method": dict(METHOD),
                "must_pass_rule": "ext.must_pass が 1 件でも外れたら不合格",
                "vendor_skills": [{"vendor": "anthropic", "name": "s", "url": "https://example.com/s", "license": "Apache-2.0",
                                   "adopted": [PID], "rejected": [{"what": "w", "why": "y"}]}],
                "not_found": [],
                "disagreements": [{"topic": "t", "positions_ja": "p", "resolution_ja": "r", "viewpoints": [PID]}]},
    }


def optional(d):
    """観点を推奨（合否に使わない）にする。"""
    d["practices"][0]["ext"]["must_pass"] = False
    d["practices"][0]["normativity"] = "should"
    return d


def with_viewpoints(n):
    d = minimal()
    base = d["practices"][0]
    d["practices"] = []
    for i in range(1, n + 1):
        v = copy.deepcopy(base)
        v["id"] = pid("%02d" % i)
        d["practices"].append(v)
    return d


def hit(errs, where, key, *parts):
    """"doc-practices:<where>: <key>:" で始まり、parts を全部含む行があるか。"""
    head = "doc-practices:%s: %s:" % (where, key)
    return any(e.startswith(head) and all(p in e for p in parts) for e in errs)


def run_main(argv, opener=None):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = C.main(argv, opener=opener)
    return code, out.getvalue(), err.getvalue()


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_from(mapping, calls=None):
    def opener(req, timeout=None):
        url = getattr(req, "full_url", req)
        if calls is not None:
            calls.append(url)
        return Resp(mapping[url])
    return opener


def broken_opener(req, timeout=None):
    raise OSError("network down")


class TmpCase(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)

    def write(self, data, name="x.json"):
        p = self.tmp / name
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return p


class ValidateTest(TmpCase):
    def test_valid_minimal_passes(self):
        self.assertEqual(C.validate(minimal()), [])
        self.assertEqual(run_main(["check", str(self.write(minimal()))])[0], 0)

    def test_must_pass_with_verbatim_from_verbatim_source_passes(self):
        d = minimal()
        self.assertTrue(d["practices"][0]["ext"]["must_pass"])
        self.assertEqual(d["practices"][0]["evidence"][0]["quote_kind"], "verbatim")
        self.assertEqual(d["sources"][0]["read_status"], "verbatim")
        self.assertEqual(C.validate(d), [])

    def test_required_keys(self):
        top = ["schema", "domain", "title", "sources", "practices", "ext"]
        top_ext = ["how_to_read", "retrieved", "purpose", "method", "must_pass_rule", "vendor_skills", "not_found", "disagreements"]
        source = ["id", "title", "publisher", "authority", "retrieved_on", "max_age_days", "read_status", "license", "url", "sha256",
                  "ext"]
        practice = ["id", "title", "statement", "check", "normativity", "evidence", "ext"]
        evidence = ["source_id", "locator", "quote", "quote_kind"]
        practice_ext = ["phase", "check_method", "must_pass", "origin"]
        vendor = ["vendor", "name", "url", "license", "adopted", "rejected"]
        rejected = ["what", "why"]
        disagreement = ["topic", "positions_ja", "resolution_ja", "viewpoints"]
        cases = []
        cases += [(lambda d, k=k: d.pop(k), TOP, k) for k in top]
        cases += [(lambda d, k=k: d["ext"].pop(k), TOP, "ext." + k) for k in top_ext]
        cases += [(lambda d, k=k: d["ext"]["method"].pop(k), TOP, "ext.method." + k) for k in METHOD]
        cases += [(lambda d, k=k: d["sources"][0].pop(k), "src-a" if k != "id" else " sources[0]", k) for k in source]
        cases += [(lambda d, k=k: d["sources"][0]["ext"].pop(k), "src-a", "ext." + k) for k in ("kind", "method")]
        cases += [(lambda d, k=k: d["practices"][0].pop(k), PID if k != "id" else "practices[0]", k) for k in practice]
        cases += [(lambda d, k=k: d["practices"][0]["ext"].pop(k), PID, "ext." + k) for k in practice_ext]
        cases += [(lambda d, k=k: d["practices"][0]["evidence"][0].pop(k), PID, k) for k in evidence]
        cases += [(lambda d, k=k: d["ext"]["vendor_skills"][0].pop(k), TOP, "ext.vendor_skills[0]: " + k) for k in vendor]
        cases += [(lambda d, k=k: d["ext"]["vendor_skills"][0]["rejected"][0].pop(k), TOP,
                   "ext.vendor_skills[0]: rejected[0]." + k) for k in rejected]
        cases += [(lambda d, k=k: d["ext"]["disagreements"][0].pop(k), TOP, "ext.disagreements[0]: " + k) for k in disagreement]
        # top 6 + ext 8 + method 6 + source 11 + source ext 2 + practice 7 + practice ext 4 + evidence 4 + vendor 6 + rejected 2
        # + disagreement 4
        self.assertEqual(len(cases), 60)
        for mutate, where, key in cases:
            with self.subTest(where=where, key=key):
                d = minimal()
                mutate(d)
                errs = C.validate(d)
                self.assertTrue(hit(errs, where, key), errs)
                code, out, err = run_main(["check", str(self.write(d))])
                self.assertEqual(code, 1)
                self.assertIn("doc-practices:%s: %s:" % (where, key), err)

    def test_fetched_on_alone_fails(self):
        d = minimal()
        d["sources"][0]["fetched_on"] = d["sources"][0].pop("retrieved_on")
        errs = C.validate(d)
        self.assertTrue(hit(errs, "src-a", "retrieved_on"), errs)
        self.assertTrue(hit(errs, "src-a", "fetched_on", "未知のキー"), errs)

    def test_retrieved_on_must_be_a_real_date(self):
        d = minimal()
        d["sources"][0]["retrieved_on"] = "2028-02-29"
        self.assertEqual(C.validate(d), [])
        for value in ("2026-02-29", "2026/11/25", "20261125", "2026-11-25T00:00", "", 20261125, None):
            with self.subTest(value):
                d = minimal()
                d["sources"][0]["retrieved_on"] = value
                errs = C.validate(d)
                self.assertEqual(len(errs), 1, errs)
                self.assertTrue(hit(errs, "src-a", "retrieved_on", "YYYY-MM-DD"), errs)

    def test_max_age_days_must_be_a_positive_integer(self):
        for value in (1, 365):
            with self.subTest(value):
                d = minimal()
                d["sources"][0]["max_age_days"] = value
                self.assertEqual(C.validate(d), [])
        for value in (0, -1, 1.5, True, "365", None):
            with self.subTest(value):
                d = minimal()
                d["sources"][0]["max_age_days"] = value
                errs = C.validate(d)
                self.assertEqual(len(errs), 1, errs)
                self.assertTrue(hit(errs, "src-a", "max_age_days", "1 以上の整数"), errs)

    def test_empty_required_arrays(self):
        for key in ["sources", "practices", "vendor_skills"]:
            with self.subTest(key=key):
                d = minimal()
                (d["ext"] if key == "vendor_skills" else d)[key] = []
                self.assertTrue(hit(C.validate(d), TOP, "ext." + key if key == "vendor_skills" else key), C.validate(d))

    def test_duplicate_ids(self):
        d = minimal()
        d["practices"].append(copy.deepcopy(d["practices"][0]))
        self.assertTrue(hit(C.validate(d), PID, "id", "duplicate"))
        d = minimal()
        d["sources"].append(copy.deepcopy(d["sources"][0]))
        self.assertTrue(hit(C.validate(d), "src-a", "id", "duplicate"))

    def test_unknown_references(self):
        d = minimal()
        d["practices"][0]["evidence"][0]["source_id"] = "nope"
        self.assertTrue(hit(C.validate(d), PID, "source_id", "sources に無い", "nope"))
        d = minimal()
        d["ext"]["vendor_skills"][0]["adopted"] = [pid("99")]
        self.assertTrue(hit(C.validate(d), TOP, "ext.vendor_skills[0]: adopted", "unknown", pid("99")))
        d = minimal()
        d["ext"]["disagreements"][0]["viewpoints"] = [pid("77")]
        self.assertTrue(hit(C.validate(d), TOP, "ext.disagreements[0]: viewpoints", "unknown", pid("77")))

    def test_must_pass_requires_verbatim_from_verbatim_source(self):
        d = minimal()
        d["practices"][0]["evidence"][0]["quote_kind"] = "paraphrase"
        self.assertTrue(hit(C.validate(d), PID, "ext.must_pass", "verbatim"))
        d = minimal()
        d["sources"][0]["read_status"] = "summary-only"
        self.assertTrue(hit(C.validate(d), PID, "ext.must_pass", "verbatim"))
        d = optional(minimal())
        d["practices"][0]["evidence"][0]["quote_kind"] = "paraphrase"
        self.assertEqual(C.validate(d), [])

    def test_quote_length_boundary(self):
        d = optional(minimal())
        ev = d["practices"][0]["evidence"][0]
        ev["quote"] = "a" * 14
        self.assertTrue(hit(C.validate(d), PID, "evidence[0].quote", "15"))
        ev["quote"] = "a" * 15
        self.assertEqual(C.validate(d), [])
        ev.update(quote="a" * 14, quote_kind="paraphrase")
        self.assertEqual(C.validate(d), [])  # 15 字の下限は verbatim だけ

    def test_quote_word_limit(self):
        d = optional(minimal())
        ev = d["practices"][0]["evidence"][0]
        ev["quote"] = " ".join(["word"] * 31)
        self.assertTrue(hit(C.validate(d), PID, "evidence[0].quote", "30"))
        ev["quote"] = " ".join(["word"] * 30)
        self.assertEqual(C.validate(d), [])

    def test_repo_practice_rules(self):
        d = minimal()
        p = d["practices"][0]
        p["ext"]["origin"] = "repo-practice"
        p["rationale"] = "理由"
        self.assertTrue(hit(C.validate(d), PID, "ext.must_pass", "repo-practice"))
        optional(d)
        del p["rationale"]
        self.assertTrue(hit(C.validate(d), PID, "rationale", "missing"))
        p["rationale"] = "理由"
        self.assertEqual(C.validate(d), [])
        self.assertEqual(run_main(["check", str(self.write(d))])[0], 0)
        p["evidence"] = []  # 共通の形は、運用が主の観点にも、一部を支える出典を求める
        self.assertTrue(hit(C.validate(d), PID, "evidence", "1 件以上"))

    def test_non_repo_practice_needs_sources(self):
        d = optional(minimal())
        d["practices"][0]["evidence"] = []
        self.assertTrue(hit(C.validate(d), PID, "evidence", "1 件以上"))

    def test_origin_government_accepted(self):
        # 各国政府の公開の手引きを出典にする観点は origin を government にできる（CR-138）。
        d = minimal()
        d["practices"][0]["ext"]["origin"] = "government"
        self.assertEqual(C.validate(d), [])

    def test_invalid_enums(self):
        def ext(d):
            return d["practices"][0]["ext"]

        cases = [
            (lambda d: d["sources"][0]["ext"].__setitem__("kind", "blog"), "src-a", "ext.kind"),
            (lambda d: d["sources"][0]["ext"].__setitem__("method", "webfetch"), "src-a", "ext.method"),
            (lambda d: d["sources"][0].__setitem__("read_status", "skim"), "src-a", "read_status"),
            (lambda d: d["sources"][0].__setitem__("authority", "blog"), "src-a", "authority"),
            (lambda d: ext(d).__setitem__("phase", "misc"), PID, "ext.phase"),
            (lambda d: ext(d).__setitem__("check_method", "auto"), PID, "ext.check_method"),
            (lambda d: ext(d).__setitem__("origin", "blog"), PID, "ext.origin"),
            (lambda d: ext(d).__setitem__("must_pass", "yes"), PID, "ext.must_pass"),
            (lambda d: d["practices"][0]["evidence"][0].__setitem__("quote_kind", "summary"), PID, "quote_kind"),
            (lambda d: d["practices"][0].__setitem__("normativity", "shall"), PID, "normativity"),
            (lambda d: d["ext"]["vendor_skills"][0].__setitem__("vendor", "acme"), TOP, "ext.vendor_skills[0]: vendor"),
            (lambda d: d["practices"][0].__setitem__("id", pid("1")), pid("1"), "id"),
            (lambda d: d.__setitem__("schema", "doc-practices/v1"), TOP, "schema"),
        ]
        for bad_sha in ["abc", "a" * 63, "a" * 65, "g" * 64, SHA_A.upper()]:
            cases.append((lambda d, s=bad_sha: d["sources"][0].__setitem__("sha256", s), "src-a", "sha256"))
        for mutate, where, key in cases:
            with self.subTest(where=where, key=key):
                d = minimal()
                mutate(d)
                errs = C.validate(d)
                self.assertTrue(hit(errs, where, key), errs)

    def test_non_object_elements(self):
        """object でない要素・配列でない欄は traceback にせず、契約どおりの 1 行を返す（v3.4）。"""
        cases = [
            (lambda d: d.__setitem__("sources", "x"), TOP, "sources"),
            (lambda d: d.__setitem__("practices", {"a": 1}), TOP, "practices"),
            (lambda d: d["ext"].__setitem__("method", "x"), TOP, "ext.method"),
            (lambda d: d["ext"].__setitem__("vendor_skills", "x"), TOP, "ext.vendor_skills"),
            (lambda d: d["ext"].__setitem__("disagreements", {"a": 1}), TOP, "ext.disagreements"),
            (lambda d: d["sources"].append("x"), " sources[1]", "object にする"),
            (lambda d: d["practices"].append(3), " practices[1]", "object にする"),
            (lambda d: d["practices"][0].__setitem__("evidence", ["x"]), PID, "evidence"),
            (lambda d: d["ext"]["vendor_skills"].append(None), TOP, "ext.vendor_skills[1]: vendor"),
            (lambda d: d["ext"]["vendor_skills"][0].__setitem__("rejected", ["x"]), TOP,
             "ext.vendor_skills[0]: rejected[0].what"),
            (lambda d: d["ext"]["disagreements"].append("x"), TOP, "ext.disagreements[1]: topic"),
        ]
        for mutate, where, key in cases:
            with self.subTest(where=where, key=key):
                d = minimal()
                mutate(d)
                errs = C.validate(d)  # 例外を出さないこと
                self.assertTrue(any(e.startswith("doc-practices:%s: %s" % (where, key)) for e in errs), errs)
                self.assertEqual(run_main(["check", str(self.write(d))])[0], 1)
        self.assertTrue(hit(C.validate([]), TOP, "schema"))

    def test_wrong_type_ids(self):
        """id が文字列でない（list・dict・数）時も traceback にせず誤りの 1 行を返す（v3.5）。"""
        cases = [
            (lambda d: d["sources"][0].__setitem__("id", ["a"]), " sources[0]", "id"),
            (lambda d: d["practices"][0].__setitem__("id", [PID]), "practices[0]", "id"),
            (lambda d: d["practices"][0]["evidence"][0].__setitem__("source_id", ["src-a"]), PID, "source_id"),
            (lambda d: d["ext"]["vendor_skills"][0].__setitem__("adopted", [{"x": 1}]), TOP, "ext.vendor_skills[0]: adopted"),
            (lambda d: d["ext"]["disagreements"][0].__setitem__("viewpoints", [[PID]]), TOP, "ext.disagreements[0]: viewpoints"),
        ]
        for mutate, where, key in cases:
            with self.subTest(where=where, key=key):
                d = minimal()
                mutate(d)
                errs = C.validate(d)
                self.assertTrue(hit(errs, where, key), errs)
        # fetch も object でない JSON で例外を出さない
        self.assertTrue(any(e.startswith("top: schema: invalid") for e in C.fetch([1], self.tmp, opener=broken_opener)))

    def test_source_id_pattern(self):
        """出典の id は fetch の保存名になるので [a-z0-9-]+ に限る（v3.4）。"""
        for bad in ["../x", "A", "a b", "a/b", ""]:
            with self.subTest(bad=bad):
                d = minimal()
                d["sources"][0]["id"] = bad
                d["practices"][0]["evidence"][0]["source_id"] = bad
                errs = C.validate(d)
                self.assertTrue(hit(errs, " sources[0]", "id"), errs)

    def test_license_required_all_sources(self):
        for kind in ["official-vendor", "vendor-skill", "standard", "community-standard", "style-guide"]:
            with self.subTest(kind=kind):
                d = minimal()
                d["sources"][0]["ext"]["kind"] = kind
                del d["sources"][0]["license"]
                self.assertTrue(hit(C.validate(d), "src-a", "license"))


class BodiesTest(unittest.TestCase):
    def test_bodies_match(self):
        self.assertEqual(C.validate(minimal(), {"src-a": BODY_A}), [])

    def test_bodies_sha_mismatch(self):
        self.assertTrue(hit(C.validate(minimal(), {"src-a": BODY_A + b" "}), "src-a", "sha256", "本文と合わない"))

    def test_bodies_quote_not_in_body(self):
        d = minimal()
        d["practices"][0]["evidence"][0]["quote"] = "This sentence is not in the body at all."
        errs = C.validate(d, {"src-a": BODY_A})
        self.assertTrue(hit(errs, PID, "quote", "not found"), errs)

    def test_bodies_missing_id(self):
        self.assertTrue(hit(C.validate(minimal(), {}), "src-a", "body", "missing"))

    def test_paraphrase_is_not_checked_against_body(self):
        d = optional(minimal())
        d["practices"][0]["evidence"][0].update(quote="本文に無い言い換えの文でよい。", quote_kind="paraphrase")
        self.assertEqual(C.validate(d, {"src-a": BODY_A}), [])

    def test_normalize(self):
        t = C.common.normalize(BODY_A)
        self.assertIn(QUOTE_A, t)  # 改行と連続空白をまたぎ、&amp; を展開する
        self.assertNotIn("hidden quote text", t)  # script の中身は本文に含めない
        self.assertNotIn(".x{}", t)  # style も同じ
        self.assertIn("don’t", C.common.normalize(b"<p>don&#8217;t</p>"))

    def test_load_bodies(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "src-a.html").write_bytes(BODY_A)
            self.assertEqual(C.load_bodies(Path(tmp), ["src-a", "src-z"]), {"src-a": BODY_A})


class FetchAndCliTest(TmpCase):
    def two_sources(self):
        d = minimal()
        d["sources"].append(dict(d["sources"][0], id="src-b", url="https://example.com/b",
                                 sha256=hashlib.sha256(BODY_B).hexdigest()))
        return d

    def test_fetch_uses_opener(self):
        calls = []
        op = opener_from({"https://example.com/a": BODY_A, "https://example.com/b": BODY_B}, calls)
        errs = C.fetch(self.two_sources(), self.tmp, opener=op)
        self.assertEqual(errs, [])
        self.assertEqual(sorted(calls), ["https://example.com/a", "https://example.com/b"])
        self.assertEqual((self.tmp / "src-a.html").read_bytes(), BODY_A)
        self.assertEqual((self.tmp / "src-b.html").read_bytes(), BODY_B)
        errs = C.fetch(minimal(), self.tmp, opener=broken_opener)
        self.assertTrue(any(e.startswith("src-a: fetch: ") and "network down" in e for e in errs), errs)

    def test_fetch_keeps_existing_body(self):
        """既にある本文は上書きしない。違う時は知らせ、無い本文だけを保存する（CR-114）。"""
        p = self.write(self.two_sources())
        out_dir = self.tmp / "out"
        out_dir.mkdir()
        (out_dir / "src-a.html").write_bytes(BODY_A)
        op = opener_from({"https://example.com/a": BODY_A + b"<!-- new -->", "https://example.com/b": BODY_B})
        code, out, err = run_main(["fetch", str(p), "--out", str(out_dir)], opener=op)
        self.assertEqual((out_dir / "src-a.html").read_bytes(), BODY_A)
        self.assertEqual((out_dir / "src-b.html").read_bytes(), BODY_B)
        self.assertEqual(code, 0, err)
        lines = [l for l in out.splitlines() if l.startswith("WARN: src-a: ")]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("上書きしていない", lines[0])
        self.assertNotIn("src-b", out)

    def test_fetch_failure_keeps_existing_body(self):
        """取得に失敗した出典の本文は残り、同じ回の知らせと誤りが両方出る（CR-114）。"""
        p = self.write(self.two_sources())
        out_dir = self.tmp / "out"
        out_dir.mkdir()
        (out_dir / "src-a.html").write_bytes(b"old a")
        (out_dir / "src-b.html").write_bytes(BODY_B)

        def op(req, timeout=None):
            if req.full_url.endswith("/b"):
                raise OSError("network down")
            return io.BytesIO(BODY_A)

        code, out, err = run_main(["fetch", str(p), "--out", str(out_dir)], opener=op)
        self.assertEqual(code, 1)
        self.assertIn("WARN: src-a: ", out)
        self.assertIn("src-b: fetch: network down", err)
        self.assertEqual((out_dir / "src-a.html").read_bytes(), b"old a")
        self.assertEqual((out_dir / "src-b.html").read_bytes(), BODY_B)

    def test_fetch_interrupted_write_leaves_no_body(self):
        """書き込みの途中で落ちても、欠けた本文を置き場に残さない（残ると、次の fetch が上書きせずに守ってしまう）。"""
        def broken_write(path, body):
            with open(path, "wb") as f:
                f.write(body[:5])
            raise OSError("disk full")

        with mock.patch.object(Path, "write_bytes", broken_write):
            with self.assertRaises(OSError):
                C.fetch(minimal(), self.tmp / "out", opener=opener_from({"https://example.com/a": BODY_A}))
        self.assertFalse((self.tmp / "out" / "src-a.html").exists())

    def test_cli_fetch_write_failure_is_one_line(self):
        """保存に失敗したら、絶対 path の無い 1 行と終了コード 2 にし、一時 file を残さない（CR-195）。"""
        p, out_dir = self.write(minimal()), self.tmp / "out"
        op = opener_from({"https://example.com/a": BODY_A})
        with mock.patch.object(Path, "replace", side_effect=PermissionError(13, "denied", str(out_dir / "x"))):
            code, out, err = run_main(["fetch", str(p), "--out", str(out_dir)], opener=op)
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(err.splitlines(), ["src-a: save: denied"])
        self.assertEqual(list(out_dir.iterdir()), [])
        two = self.write(self.two_sources(), "two.json")  # 前の出典の取得の失敗も消さずに出す
        op_b = lambda req, timeout=None: broken_opener(req) if req.full_url.endswith("/a") else Resp(BODY_B)
        with mock.patch.object(Path, "replace", side_effect=PermissionError(13, "denied", "x")):
            code, out, err = run_main(["fetch", str(two), "--out", str(out_dir)], opener=op_b)
        self.assertEqual((code, err.splitlines()), (2, ["src-a: fetch: network down", "src-b: save: denied"]))
        self.assertEqual(run_main(["fetch", str(self.write([1], "list.json")), "--out", str(out_dir)], opener=op)[0], 1)
        (out_dir / "src-a.html").mkdir()  # 既にある本文を読めない時も、どの出典かを出す
        code, out, err = run_main(["fetch", str(p), "--out", str(out_dir)], opener=op)
        self.assertEqual((code, len(err.splitlines()), err.startswith("src-a: save: ")), (2, 1, True), err)
        blocked = self.tmp / "file"
        blocked.write_text("x", encoding="utf-8")
        code, out, err = run_main(["fetch", str(p), "--out", str(blocked)], opener=op)
        self.assertEqual((code, len(err.splitlines())), (2, 1), err)
        self.assertNotIn(str(self.tmp), err)

    def test_fetch_part_name_is_per_process(self):
        """同時に動く別の process と、書きかけの file がぶつからない（CR-195）。"""
        names = []
        real = Path.write_bytes

        def spy(path, body):
            names.append(path.name)
            return real(path, body)

        with mock.patch.object(Path, "write_bytes", spy):
            for pid in (101, 202):
                with mock.patch("os.getpid", return_value=pid):
                    C.fetch(minimal(), self.tmp / str(pid), opener=opener_from({"https://example.com/a": BODY_A}))
        self.assertEqual(len(set(names)), 2, names)

    def test_placeholder_sha_is_rejected(self):
        """出典を足す時の仮の sha256（0 を 64 個）は、本文が無い環境の検査でも誤りにする（CR-114）。"""
        d = minimal()
        d["sources"][0]["sha256"] = "0" * 64
        self.assertTrue(hit(C.validate(d), "src-a", "sha256", "仮の値"))
        errs = C.validate(d, {"src-a": BODY_A})
        self.assertTrue(hit(errs, "src-a", "sha256", "本文と合わない", SHA_A), errs)

    def test_fetch_same_body_is_quiet(self):
        p = self.write(minimal())
        out_dir = self.tmp / "out"
        op = opener_from({"https://example.com/a": BODY_A})
        for _ in range(2):
            self.assertEqual(run_main(["fetch", str(p), "--out", str(out_dir)], opener=op), (0, "", ""))

    def test_sha_mismatch_shows_current_sha(self):
        """sha256 の更新に使えるよう、置き場の本文の sha256 を誤りの行に出す（CR-114）。"""
        errs = C.validate(minimal(), {"src-a": BODY_B})
        line = [e for e in errs if e.startswith("doc-practices:src-a: sha256: 本文と合わない")]
        self.assertEqual(len(line), 1, errs)
        self.assertIn(hashlib.sha256(BODY_B).hexdigest(), line[0])

    def test_fetch_rejects_unsafe_targets(self):
        """https 以外の url と、保存名にできない id は取りに行かず error にする（v3.4）。"""
        calls = []
        op = opener_from({}, calls)
        for url in ["file:///etc/passwd", "http://example.com/a", "ftp://example.com/a"]:
            with self.subTest(url=url):
                d = minimal()
                d["sources"][0]["url"] = url
                errs = C.fetch(d, self.tmp, opener=op)
                self.assertTrue(any(e.startswith("src-a: url: https") for e in errs), errs)
        d = minimal()
        d["sources"][0]["id"] = "../escape"
        errs = C.fetch(d, self.tmp / "out", opener=op)
        self.assertTrue(any(e.startswith("../escape: id: invalid") for e in errs), errs)
        self.assertFalse((self.tmp / "escape.html").exists())
        self.assertEqual(calls, [])

    def test_cli_fetch_exit_codes(self):
        p = self.write(self.two_sources())
        out_dir = self.tmp / "out"
        op = opener_from({"https://example.com/a": BODY_A, "https://example.com/b": BODY_B})
        self.assertEqual(run_main(["fetch", str(p), "--out", str(out_dir)], opener=op)[0], 0)
        code, out, err = run_main(["fetch", str(p), "--out", str(out_dir)], opener=broken_opener)
        self.assertEqual(code, 1)
        self.assertIn("src-a: fetch:", err)
        self.assertEqual(run_main(["fetch", str(p)], opener=op)[0], 2)  # --out が無い
        bad = self.tmp / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        self.assertEqual(run_main(["fetch", str(bad), "--out", str(out_dir)], opener=op)[0], 2)

    def test_cli_fetch_then_check_flow(self):
        p = self.write(self.two_sources())
        out_dir = self.tmp / "out"
        op = opener_from({"https://example.com/a": BODY_A, "https://example.com/b": BODY_B})
        self.assertEqual(run_main(["fetch", str(p), "--out", str(out_dir)], opener=op)[0], 0)
        code, out, err = run_main(["check", str(p), "--sources-dir", str(out_dir)])
        self.assertEqual(code, 0, err)

    def test_cli_errors_exit2(self):
        bad = self.tmp / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        self.assertEqual(run_main(["check", str(bad)])[0], 2)
        self.assertEqual(run_main(["check", str(self.tmp / "none.json")])[0], 2)
        self.assertEqual(run_main(["frobnicate", str(bad)])[0], 2)
        self.assertEqual(run_main([str(self.write(minimal()))])[0], 2)  # subcommand を省いた
        self.assertEqual(run_main([])[0], 2)

    def test_cli_sources_dir_missing_body(self):
        src = self.tmp / "src"
        src.mkdir()
        code, out, err = run_main(["check", str(self.write(minimal())), "--sources-dir", str(src)])
        self.assertEqual(code, 1)
        self.assertIn("src-a: body:", err)

    def test_cli_warn_threshold(self):
        code, out, err = run_main(["check", str(self.write(with_viewpoints(9)))])
        self.assertEqual(code, 0, err)
        self.assertIn("WARN:", out)
        code, out, err = run_main(["check", str(self.write(with_viewpoints(10)))])
        self.assertEqual(code, 0, err)
        self.assertNotIn("WARN:", out)

    def test_cli_sha_guidance(self):
        src = self.tmp / "src"
        src.mkdir()
        (src / "src-a.html").write_bytes(BODY_A + b"<!-- changed -->")
        d = with_viewpoints(10)  # 件数の WARN が出ない形にして、sha の案内だけを見る
        code, out, err = run_main(["check", str(self.write(d)), "--sources-dir", str(src)])
        self.assertEqual(code, 1)
        self.assertIn("doc-practices:src-a: sha256: 本文と合わない", err)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("WARN:")]), 1, out)
        self.assertIn("retrieved_on", out)
        self.assertIn("「出典を足す・取り直す手順」", out)  # 直し方の正本（SKILL.md の節）を指す案内

    def test_real_criteria_file_passes(self):
        """同梱の観点 JSON。.tmp/doc-sources が無い clone では逐語の検査を省く（設計どおり）。"""
        data = json.loads(REAL.read_text(encoding="utf-8"))
        self.assertEqual(C.validate(data), [])
        self.assertGreaterEqual(len(data["practices"]), 10)
        if not CACHE.is_dir():
            self.skipTest("逐語の検査は省略（.tmp/doc-sources が無い。確かめ方は SKILL.md の「出典を足す・取り直す手順」）")
        bodies = C.load_bodies(CACHE, [s["id"] for s in data["sources"]])
        self.assertEqual(C.validate(data, bodies), [])


class RealCatalogTest(unittest.TestCase):
    """合否に使う強さは ext.must_pass だけで決まる。共通の形へ移した時（CR-82）に、前の版と同じ組であることを固定する。"""

    def test_must_pass_set_is_unchanged(self):
        data = json.loads(REAL.read_text(encoding="utf-8"))
        must = [p for p in data["practices"] if p["ext"]["must_pass"] is True]
        self.assertEqual([p["id"].rsplit("-", 1)[1] for p in must], (
            "01 02 03 07 11 15 19 22 23 24 25 27 28 29 31 32 33 36 40 41 152 153 154 155").split())
        # 利用条件を確かめられない出典だけに支えられた 5 件は、normativity が should に下がっても、必須のまま
        self.assertEqual([p["id"].rsplit("-", 1)[1] for p in must if p["normativity"] == "should"],
                         ["40", "41", "153", "154", "155"])
        self.assertIn("ext.must_pass", data["ext"]["must_pass_rule"])


def with_viewpoint_id(vid):
    """minimal() の観点の id を参照する 3 か所（観点の id・vendor_skills の adopted・disagreements の viewpoints）を
    同じ id にそろえる。1 か所だけ替えると unknown viewpoint の誤りが混ざり、id の形の判定を確かめられない。"""
    d = minimal()
    d["practices"][0]["id"] = vid
    d["ext"]["vendor_skills"][0]["adopted"] = [vid]
    d["ext"]["disagreements"][0]["viewpoints"] = [vid]
    return d


class ViewpointIdDigitsTest(unittest.TestCase):
    """観点の id の形（設計 .tmp/work/CR-78/design-id-digits.md）:
    受け付ける = technical-documentation.doc- に続く 01〜99 の 2 桁か、先頭が 0 でない 3 桁（100〜999）。ASCII の数字だけ。
    誤り = 00・1 桁・先頭が 0 の 3 桁・4 桁以上・ASCII 以外の数字・ほかの接頭辞（移行の前の DOC-01 の形も）。"""

    def test_viewpoint_id_accepts_three_digits(self):
        for vid in (pid("100"), pid("999")):
            with self.subTest(vid=vid):
                self.assertEqual(C.validate(with_viewpoint_id(vid)), [])

    def test_viewpoint_id_rejects_bad_forms(self):
        # 3 か所の参照をそろえているので、出るのは id の行だけ（共通の検査も止める形では 2 行になる）。
        nums = ("00", "1", "010", "1000", "１２", "١٢", "")
        for vid in [pid(n) for n in nums] + ["DOC-01", "DOK-44", "doc-01", "technical-documentation.dok-44"]:
            with self.subTest(vid=vid):
                errs = C.validate(with_viewpoint_id(vid))
                self.assertTrue(hit(errs, vid, "id", "01〜99"), errs)
                self.assertEqual([e for e in errs if not e.startswith("doc-practices:%s: id: " % vid)], [])

    def test_viewpoint_id_two_digits_still_ok(self):
        for vid in (pid("01"), pid("09"), pid("10"), pid("99")):
            with self.subTest(vid=vid):
                self.assertEqual(C.validate(with_viewpoint_id(vid)), [])


class CatalogRulesTest(TmpCase):
    """このカタログに固有の決まりと、壊れた入力・置き方（CR-82）。"""

    def errs(self, mutate, bodies=None):
        d = minimal()
        mutate(d)
        return C.validate(d, bodies)

    def test_misspelled_ext_is_an_error(self):
        cases = [(lambda d: d["practices"][0]["ext"].__setitem__("mustpass", True), PID, "ext.mustpass"),
                 (lambda d: d["sources"][0]["ext"].__setitem__("kinds", "x"), "src-a", "ext.kinds"),
                 (lambda d: d["ext"].__setitem__("must_pass_rules", "x"), TOP, "ext.must_pass_rules"),
                 (lambda d: d["ext"].__setitem__("must_pass_rule", " "), TOP, "ext.must_pass_rule"),
                 (lambda d: d["ext"].__setitem__("how_to_read", " "), TOP, "ext.how_to_read")]
        for mutate, where, key in cases:
            with self.subTest(key=key):
                self.assertTrue(hit(self.errs(mutate), where, key))

    def test_optional_ext_is_accepted(self):
        """共通の検査と scan が読む任意の欄（場面の表・引かれていない項目・同じ組の引用）は、書き誤りとして止めない。"""
        self.assertEqual(self.errs(lambda d: d["ext"].update(
            situations=[{"id": "s", "when": "w", "practices": [PID]}], uncited=[{"ids": [PID], "reason": "r"}],
            same_refs=[{"marker": "m", "files": ["a.md"]}])), [])
        self.assertTrue(self.errs(lambda d: d["ext"].update(uncite=[])))

    def test_normativity_follows_must_pass(self):
        """合否の欄は ext.must_pass。normativity は、根拠の出典が全部 unconfirmed の時だけ should に下がる。"""
        def weak(d):
            d["sources"][0]["license"] = "unconfirmed"

        self.assertTrue(hit(self.errs(lambda d: d["practices"][0].__setitem__("normativity", "should")),
                            PID, "normativity", "must"))
        self.assertTrue(hit(self.errs(lambda d: d["practices"][0]["ext"].__setitem__("must_pass", False)),
                            PID, "normativity", "should"))
        self.assertTrue(self.errs(weak))
        self.assertEqual(self.errs(lambda d: (weak(d), d["practices"][0].__setitem__("normativity", "should"))), [])

        def mixed(d):  # 1 つでも利用条件を確かめた出典があれば must のまま
            d["sources"].append(dict(copy.deepcopy(d["sources"][0]), id="src-b", license="unconfirmed"))
            d["practices"][0]["evidence"].append(dict(d["practices"][0]["evidence"][0], source_id="src-b"))

        self.assertEqual(self.errs(mixed), [])

    def test_evidence_of_wrong_type_with_bodies(self):
        """本文を渡して照らす時も、配列でない evidence は例外でなく誤りの行になる。"""
        for bad in (5, "x", {"a": 1}):
            with self.subTest(bad=bad):
                errs = self.errs(lambda d, b=bad: d["practices"][0].__setitem__("evidence", b), {"src-a": BODY_A})
                self.assertTrue(hit(errs, PID, "evidence"), errs)

    def test_bodies_of_pdf(self):
        self.assertTrue(hit(self.errs(lambda d: None, {}), "src-a", "body", "missing"))
        errs = self.errs(lambda d: None, {"src-a": BODY_B})
        self.assertTrue(hit(errs, "src-a", "sha256", hashlib.sha256(BODY_B).hexdigest()), errs)
        self.assertTrue(hit(errs, PID, "quote", "not found"), errs)
        pdf = b"%PDF-1.7 x"  # 共通の検査は PDF の引用の照合を飛ばすので、ここで落とす
        errs = self.errs(lambda d: d["sources"][0].__setitem__("sha256", hashlib.sha256(pdf).hexdigest()), {"src-a": pdf})
        self.assertEqual(len(errs), 1, errs)
        self.assertTrue(hit(errs, "src-a", "body", "PDF"), errs)

    def test_broken_input_is_not_ok(self):
        """形の壊れた入力は、traceback にも合格にもならない。"""
        junk = [None, "x", 3, float("nan"), True, [], {}, [None], ["x"], [[]], {"a": 1}]
        spots = [("sources",), ("practices",), ("ext",), ("sources", 0), ("practices", 0), ("sources", 0, "id"),
                 ("sources", 0, "ext"), ("sources", 0, "sha256"), ("practices", 0, "id"),
                 ("practices", 0, "ext"), ("practices", 0, "evidence"), ("practices", 0, "evidence", 0),
                 ("practices", 0, "evidence", 0, "source_id"), ("practices", 0, "evidence", 0, "quote"),
                 ("practices", 0, "normativity"), ("practices", 0, "ext", "must_pass"), ("practices", 0, "ext", "origin"),
                 ("ext", "method"), ("ext", "vendor_skills"), ("ext", "vendor_skills", 0), ("ext", "disagreements", 0),
                 ("ext", "vendor_skills", 0, "adopted"), ("ext", "vendor_skills", 0, "rejected"),
                 ("ext", "disagreements", 0, "viewpoints")]
        refs = {("ext", "vendor_skills", 0, "adopted"), ("ext", "vendor_skills", 0, "rejected"),
                ("ext", "disagreements", 0, "viewpoints")}  # 空の一覧だけは正しい
        for spot in spots:
            for value in junk:
                if (spot[-1] == "must_pass" and value is True) or (spot in refs and value == []):
                    continue
                with self.subTest(spot=spot, value=repr(value)):
                    d = minimal()
                    node = d
                    for k in spot[:-1]:
                        node = node[k]
                    node[spot[-1]] = value
                    code, out, err = run_main(["check", str(self.write(d))])
                    self.assertEqual(code, 1, err)
                    self.assertNotIn("OK ", out)

    def test_duplicate_key_and_top_level(self):
        text = json.dumps(minimal(), ensure_ascii=False)
        dup = self.tmp / "dup.json"
        dup.write_text(text[:-1] + ', "title": "x"}', encoding="utf-8")
        code, out, err = run_main(["check", str(dup)])
        self.assertEqual((code, out), (2, ""))
        self.assertIn("duplicate key", err)
        for raw in ("[]", "null", "1", "{}", '{"schema": ["best-practice-catalog/v1"]}', '{"schema": "best-practice-catalog/v2"}'):
            with self.subTest(raw=raw):
                p = self.tmp / "t.json"
                p.write_text(raw, encoding="utf-8")
                self.assertEqual(run_main(["check", str(p)])[0], 1)

    def test_unexpected_exception_is_one_line(self):
        """想定外の例外は 1 行と終了コード 3（best_practices_catalog.py と同じ）。"""
        with mock.patch.object(C, "validate", side_effect=RuntimeError("a\nb")):
            self.assertEqual(run_main(["check", str(self.write(minimal()))]), (3, "", "internal: RuntimeError: a b\n"))

    def script_copy(self, *names):
        d = self.tmp / "flat"
        d.mkdir()
        for n in names:
            src = HERE / n if (HERE / n).is_file() else SKILL.parent / "_shared" / "scripts" / n
            (d / n).write_bytes(src.read_bytes())
        return d

    def run_script(self, directory, data):
        return subprocess.run([sys.executable, "-S", str(directory / "check_doc_practices.py"), "check", str(self.write(data))],
                              capture_output=True, text=True, encoding="utf-8", cwd=str(self.tmp),
                              env=dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1"))

    def test_flat_layout_of_the_commit_gate(self):
        """commit の前の検査は、2 つの script を 1 つのディレクトリに並べ、python -S で起動する。"""
        d = self.script_copy("check_doc_practices.py", "best_practices_catalog.py")
        p = self.run_script(d, minimal())
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        broken = minimal()
        broken["practices"][0]["evidence"] = []
        self.assertEqual(self.run_script(d, broken).returncode, 1)

    def test_without_common_script(self):
        """共通の検査の script が無い所では、合格にせず、1 行と終了コード 2 で終わる。"""
        d = self.script_copy("check_doc_practices.py")
        p = self.run_script(d, minimal())
        self.assertEqual((p.returncode, len(p.stderr.splitlines())), (2, 1), p.stderr)
        self.assertIn("best_practices_catalog.py が無い", p.stderr)


if __name__ == "__main__":
    unittest.main()
