#!/usr/bin/env python3
"""check_doc_practices.py（文書整備の観点 JSON の検査）の試験（標準ライブラリ unittest）。

実行: python -X utf8 -B .claude/skills/architecture-diagram-docs/scripts/test_check_doc_practices.py

必須キーの一覧は、設計（スキーマ doc-practices/v1 の表）からこの試験の中で独立に書き起こしたもの。
実装の定数を import して使わない（実装の誤りを試験が写さないため）。

エラー文の契約（設計 v3.2）: 1 件の誤りを 1 行で、"<位置>: <キー>: <内容>" の形で返す。
  位置 = top / method / source の id（無ければ sources[i]）/ viewpoint の id（無ければ viewpoints[i]）/
         vendor_skills[i] / disagreements[i]
  キー = 誤りのあるキー。入れ子は "sources[0].quote" "rejected[0].why" のように位置からの相対で書く
  内容 = missing / duplicate / unknown <参照先> / invalid <値> / not found in body / 説明の文
試験は「指定の 位置: キー: で始まる行がある」で照合する（全部のキーを 1 行に並べる誤りは通らない）。
"""
import copy
import hashlib
import io
import json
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


def minimal():
    return {
        "schema": "doc-practices/v1",
        "retrieved": "2026-11-25",
        "purpose": "試験用",
        "method": {"how_read": "a", "origin_rule": "b", "paraphrase_rule": "c", "cache": "d",
                   "license_policy": "e", "reverify": "f"},
        "sources": [{"id": "src-a", "title": "A", "publisher": "P", "url": "https://example.com/a",
                     "kind": "community-standard", "retrieved_on": "2026-11-25", "max_age_days": 365, "method": "raw-http",
                     "sha256": SHA_A, "read_status": "verbatim", "license": "CC BY 4.0"}],
        "viewpoints": [{"id": "DOC-01", "phase": "notation", "statement_ja": "題を付ける。",
                        "check_ja": "題があるか。", "check_method": "machine", "must_pass": True,
                        "origin": "community",
                        "sources": [{"id": "src-a", "quote": QUOTE_A, "quote_kind": "verbatim"}]}],
        "vendor_skills": [{"vendor": "anthropic", "name": "s", "url": "https://example.com/s",
                           "license": "Apache-2.0", "adopted": ["DOC-01"],
                           "rejected": [{"what": "w", "why": "y"}]}],
        "not_found": [],
        "disagreements": [{"topic": "t", "positions_ja": "p", "resolution_ja": "r", "viewpoints": ["DOC-01"]}],
        "must_pass_rule": "must_pass が 1 件でも外れたら不合格",
    }


def with_viewpoints(n):
    d = minimal()
    base = d["viewpoints"][0]
    d["viewpoints"] = []
    for i in range(1, n + 1):
        v = copy.deepcopy(base)
        v["id"] = "DOC-%02d" % i
        d["viewpoints"].append(v)
    return d


def hit(errs, where, key, *parts):
    """"<where>: <key>:" で始まり、parts を全部含む行があるか。"""
    head = "%s: %s:" % (where, key)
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
        self.assertTrue(d["viewpoints"][0]["must_pass"])
        self.assertEqual(d["viewpoints"][0]["sources"][0]["quote_kind"], "verbatim")
        self.assertEqual(d["sources"][0]["read_status"], "verbatim")
        self.assertEqual(C.validate(d), [])

    def test_required_keys(self):
        top = ["schema", "retrieved", "purpose", "method", "sources", "viewpoints", "vendor_skills",
               "not_found", "disagreements", "must_pass_rule"]
        method = ["how_read", "origin_rule", "paraphrase_rule", "cache", "license_policy", "reverify"]
        source = ["id", "title", "publisher", "url", "kind", "retrieved_on", "max_age_days", "method", "sha256",
                  "read_status", "license"]
        viewpoint = ["id", "phase", "statement_ja", "check_ja", "check_method", "must_pass", "origin", "sources"]
        vp_source = ["id", "quote", "quote_kind"]
        vendor = ["vendor", "name", "url", "license", "adopted", "rejected"]
        rejected = ["what", "why"]
        disagreement = ["topic", "positions_ja", "resolution_ja", "viewpoints"]
        cases = []
        cases += [(lambda d, k=k: d.pop(k), "top", k) for k in top]
        cases += [(lambda d, k=k: d["method"].pop(k), "method", k) for k in method]
        cases += [(lambda d, k=k: d["sources"][0].pop(k), "src-a" if k != "id" else "sources[0]", k) for k in source]
        cases += [(lambda d, k=k: d["viewpoints"][0].pop(k), "DOC-01" if k != "id" else "viewpoints[0]", k)
                  for k in viewpoint]
        cases += [(lambda d, k=k: d["viewpoints"][0]["sources"][0].pop(k), "DOC-01", "sources[0]." + k)
                  for k in vp_source]
        cases += [(lambda d, k=k: d["vendor_skills"][0].pop(k), "vendor_skills[0]", k) for k in vendor]
        cases += [(lambda d, k=k: d["vendor_skills"][0]["rejected"][0].pop(k), "vendor_skills[0]",
                   "rejected[0]." + k) for k in rejected]
        cases += [(lambda d, k=k: d["disagreements"][0].pop(k), "disagreements[0]", k) for k in disagreement]
        # 表の ◎: top 10 + method 6 + source 11 + viewpoint 8 + vp_source 3 + vendor 6 + rejected 2 + disagreement 4
        self.assertEqual(len(cases), 50)
        for mutate, where, key in cases:
            with self.subTest(where=where, key=key):
                d = minimal()
                mutate(d)
                errs = C.validate(d)
                self.assertTrue(hit(errs, where, key, "missing"), errs)
                code, out, err = run_main(["check", str(self.write(d))])
                self.assertEqual(code, 1)
                self.assertIn("%s: %s:" % (where, key), err)

    def test_fetched_on_alone_fails(self):
        d = minimal()
        d["sources"][0]["fetched_on"] = d["sources"][0].pop("retrieved_on")
        self.assertEqual(C.validate(d), ["src-a: retrieved_on: missing"])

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
                self.assertTrue(hit(errs, "src-a", "retrieved_on", "invalid"), errs)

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
                self.assertTrue(hit(errs, "src-a", "max_age_days", "invalid"), errs)

    def test_empty_required_arrays(self):
        for key in ["sources", "viewpoints", "vendor_skills"]:
            with self.subTest(key=key):
                d = minimal()
                d[key] = []
                self.assertTrue(hit(C.validate(d), "top", key), C.validate(d))

    def test_duplicate_ids(self):
        d = minimal()
        d["viewpoints"].append(copy.deepcopy(d["viewpoints"][0]))
        self.assertTrue(hit(C.validate(d), "DOC-01", "id", "duplicate"))
        d = minimal()
        d["sources"].append(copy.deepcopy(d["sources"][0]))
        self.assertTrue(hit(C.validate(d), "src-a", "id", "duplicate"))

    def test_unknown_references(self):
        d = minimal()
        d["viewpoints"][0]["sources"][0]["id"] = "nope"
        self.assertTrue(hit(C.validate(d), "DOC-01", "sources[0].id", "unknown", "nope"))
        d = minimal()
        d["vendor_skills"][0]["adopted"] = ["DOC-99"]
        self.assertTrue(hit(C.validate(d), "vendor_skills[0]", "adopted", "unknown", "DOC-99"))
        d = minimal()
        d["disagreements"][0]["viewpoints"] = ["DOC-77"]
        self.assertTrue(hit(C.validate(d), "disagreements[0]", "viewpoints", "unknown", "DOC-77"))

    def test_must_pass_requires_verbatim_from_verbatim_source(self):
        d = minimal()
        d["viewpoints"][0]["sources"][0]["quote_kind"] = "paraphrase"
        self.assertTrue(hit(C.validate(d), "DOC-01", "must_pass", "verbatim"))
        d = minimal()
        d["sources"][0]["read_status"] = "partial"
        self.assertTrue(hit(C.validate(d), "DOC-01", "must_pass", "verbatim"))
        d = minimal()
        d["viewpoints"][0]["must_pass"] = False
        d["viewpoints"][0]["sources"][0]["quote_kind"] = "paraphrase"
        self.assertEqual(C.validate(d), [])

    def test_quote_length_boundary(self):
        d = minimal()
        d["viewpoints"][0]["must_pass"] = False
        d["viewpoints"][0]["sources"][0]["quote"] = "a" * 14
        self.assertTrue(hit(C.validate(d), "DOC-01", "sources[0].quote", "15"))
        d["viewpoints"][0]["sources"][0]["quote"] = "a" * 15
        self.assertEqual(C.validate(d), [])
        d["viewpoints"][0]["sources"][0].update(quote="a" * 14, quote_kind="paraphrase")
        self.assertEqual(C.validate(d), [])  # 15 字の下限は verbatim だけ

    def test_quote_word_limit(self):
        d = minimal()
        d["viewpoints"][0]["must_pass"] = False
        d["viewpoints"][0]["sources"][0]["quote"] = " ".join(["word"] * 31)
        self.assertTrue(hit(C.validate(d), "DOC-01", "sources[0].quote", "30"))
        d["viewpoints"][0]["sources"][0]["quote"] = " ".join(["word"] * 30)
        self.assertEqual(C.validate(d), [])

    def test_repo_practice_rules(self):
        d = minimal()
        v = d["viewpoints"][0]
        v["origin"] = "repo-practice"
        v["rationale_ja"] = "理由"
        self.assertTrue(hit(C.validate(d), "DOC-01", "must_pass", "repo-practice"))
        v["must_pass"] = False
        del v["rationale_ja"]
        self.assertTrue(hit(C.validate(d), "DOC-01", "rationale_ja", "missing"))
        v["rationale_ja"] = "理由"
        v["sources"] = []
        self.assertEqual(C.validate(d), [])
        self.assertEqual(run_main(["check", str(self.write(d))])[0], 0)

    def test_non_repo_practice_needs_sources(self):
        d = minimal()
        d["viewpoints"][0]["must_pass"] = False
        d["viewpoints"][0]["sources"] = []
        self.assertTrue(hit(C.validate(d), "DOC-01", "sources", "missing"))

    def test_origin_government_accepted(self):
        # 各国政府の公開の手引きを出典にする観点は origin を government にできる（CR-138）。
        d = minimal()
        d["viewpoints"][0]["origin"] = "government"
        self.assertEqual(C.validate(d), [])

    def test_invalid_enums(self):
        cases = [
            (lambda d: d["sources"][0].__setitem__("kind", "blog"), "src-a", "kind"),
            (lambda d: d["sources"][0].__setitem__("method", "webfetch"), "src-a", "method"),
            (lambda d: d["sources"][0].__setitem__("read_status", "skim"), "src-a", "read_status"),
            (lambda d: d["viewpoints"][0].__setitem__("phase", "misc"), "DOC-01", "phase"),
            (lambda d: d["viewpoints"][0].__setitem__("check_method", "auto"), "DOC-01", "check_method"),
            (lambda d: d["viewpoints"][0].__setitem__("origin", "blog"), "DOC-01", "origin"),
            (lambda d: d["viewpoints"][0]["sources"][0].__setitem__("quote_kind", "summary"), "DOC-01",
             "sources[0].quote_kind"),
            (lambda d: d["vendor_skills"][0].__setitem__("vendor", "acme"), "vendor_skills[0]", "vendor"),
            (lambda d: d["viewpoints"][0].__setitem__("id", "DOC-1"), "DOC-1", "id"),
            (lambda d: d.__setitem__("schema", "doc-practices/v2"), "top", "schema"),
            (lambda d: d["viewpoints"][0].__setitem__("must_pass", "yes"), "DOC-01", "must_pass"),
        ]
        for bad_sha in ["abc", "a" * 63, "a" * 65, "g" * 64, SHA_A.upper()]:
            cases.append((lambda d, s=bad_sha: d["sources"][0].__setitem__("sha256", s), "src-a", "sha256"))
        for mutate, where, key in cases:
            with self.subTest(where=where, key=key):
                d = minimal()
                mutate(d)
                errs = C.validate(d)
                self.assertTrue(hit(errs, where, key, "invalid"), errs)

    def test_non_object_elements(self):
        """object でない要素・配列でない欄は traceback にせず、契約どおりの 1 行を返す（v3.4）。"""
        cases = [
            (lambda d: d.__setitem__("sources", "x"), "top", "sources", "invalid"),
            (lambda d: d.__setitem__("viewpoints", {"a": 1}), "top", "viewpoints", "invalid"),
            (lambda d: d.__setitem__("method", "x"), "top", "method", "invalid"),
            (lambda d: d["sources"].append("x"), "sources[1]", "id", "invalid"),
            (lambda d: d["viewpoints"].append(3), "viewpoints[1]", "id", "invalid"),
            (lambda d: d["viewpoints"][0].__setitem__("sources", ["x"]), "DOC-01", "sources[0].id", "invalid"),
            (lambda d: d["vendor_skills"].append(None), "vendor_skills[1]", "vendor", "invalid"),
            (lambda d: d["vendor_skills"][0].__setitem__("rejected", ["x"]), "vendor_skills[0]", "rejected[0].what",
             "invalid"),
            (lambda d: d["disagreements"].append("x"), "disagreements[1]", "topic", "invalid"),
        ]
        for mutate, where, key, word in cases:
            with self.subTest(where=where, key=key):
                d = minimal()
                mutate(d)
                errs = C.validate(d)  # 例外を出さないこと
                self.assertTrue(hit(errs, where, key, word), errs)
                self.assertEqual(run_main(["check", str(self.write(d))])[0], 1)
        self.assertTrue(hit(C.validate([]), "top", "schema", "invalid"))

    def test_wrong_type_ids(self):
        """id が文字列でない（list・dict・数）時も traceback にせず invalid の 1 行を返す（v3.5）。"""
        cases = [
            (lambda d: d["sources"][0].__setitem__("id", ["a"]), "sources[0]", "id"),
            (lambda d: d["viewpoints"][0].__setitem__("id", ["DOC-01"]), "viewpoints[0]", "id"),
            (lambda d: d["viewpoints"][0]["sources"][0].__setitem__("id", ["src-a"]), "DOC-01", "sources[0].id"),
            (lambda d: d["vendor_skills"][0].__setitem__("adopted", [{"x": 1}]), "vendor_skills[0]", "adopted"),
            (lambda d: d["disagreements"][0].__setitem__("viewpoints", [["DOC-01"]]), "disagreements[0]",
             "viewpoints"),
        ]
        for mutate, where, key in cases:
            with self.subTest(where=where, key=key):
                d = minimal()
                mutate(d)
                errs = C.validate(d)
                self.assertTrue(hit(errs, where, key, "invalid"), errs)
        # fetch も object でない JSON で例外を出さない
        self.assertTrue(hit(C.fetch([1], self.tmp, opener=broken_opener), "top", "schema", "invalid"))

    def test_source_id_pattern(self):
        """出典の id は fetch の保存名になるので [a-z0-9-]+ に限る（v3.4）。"""
        for bad in ["../x", "A", "a b", "a/b", ""]:
            with self.subTest(bad=bad):
                d = minimal()
                d["sources"][0]["id"] = bad
                d["viewpoints"][0]["sources"][0]["id"] = bad
                errs = C.validate(d)
                self.assertTrue(any(": id: invalid" in e or ": id: missing" in e for e in errs), errs)

    def test_license_required_all_sources(self):
        for kind in ["official-vendor", "vendor-skill", "standard", "community-standard", "style-guide"]:
            with self.subTest(kind=kind):
                d = minimal()
                d["sources"][0]["kind"] = kind
                del d["sources"][0]["license"]
                self.assertTrue(hit(C.validate(d), "src-a", "license", "missing"))


class BodiesTest(unittest.TestCase):
    def test_bodies_match(self):
        self.assertEqual(C.validate(minimal(), {"src-a": BODY_A}), [])

    def test_bodies_sha_mismatch(self):
        self.assertTrue(hit(C.validate(minimal(), {"src-a": BODY_A + b" "}), "src-a", "sha256", "mismatch"))

    def test_bodies_quote_not_in_body(self):
        d = minimal()
        d["viewpoints"][0]["sources"][0]["quote"] = "This sentence is not in the body at all."
        errs = C.validate(d, {"src-a": BODY_A})
        self.assertTrue(hit(errs, "DOC-01", "sources[0].quote", "not found in body"), errs)

    def test_bodies_missing_id(self):
        self.assertTrue(hit(C.validate(minimal(), {}), "src-a", "body", "missing"))

    def test_paraphrase_is_not_checked_against_body(self):
        d = minimal()
        d["viewpoints"][0]["must_pass"] = False
        d["viewpoints"][0]["sources"][0].update(quote="本文に無い言い換えの文でよい。", quote_kind="paraphrase")
        self.assertEqual(C.validate(d, {"src-a": BODY_A}), [])

    def test_normalize(self):
        t = C.normalize(BODY_A)
        self.assertIn(QUOTE_A, t)  # 改行と連続空白をまたぎ、&amp; を展開する
        self.assertNotIn("hidden quote text", t)  # script の中身は本文に含めない
        self.assertNotIn(".x{}", t)  # style も同じ
        self.assertIn("don’t", C.normalize(b"<p>don&#8217;t</p>"))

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
        self.assertTrue(hit(errs, "src-a", "fetch", "network down"), errs)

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
        self.assertTrue(any("mismatch" in e and SHA_A in e for e in errs), errs)

    def test_fetch_same_body_is_quiet(self):
        p = self.write(minimal())
        out_dir = self.tmp / "out"
        op = opener_from({"https://example.com/a": BODY_A})
        for _ in range(2):
            self.assertEqual(run_main(["fetch", str(p), "--out", str(out_dir)], opener=op), (0, "", ""))

    def test_sha_mismatch_shows_current_sha(self):
        """sha256 の更新に使えるよう、置き場の本文の sha256 を誤りの行に出す（CR-114）。"""
        errs = C.validate(minimal(), {"src-a": BODY_B})
        line = [e for e in errs if e.startswith("src-a: sha256: mismatch")]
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
                self.assertTrue(hit(errs, "src-a", "url", "https"), errs)
        d = minimal()
        d["sources"][0]["id"] = "../escape"
        errs = C.fetch(d, self.tmp / "out", opener=op)
        self.assertTrue(hit(errs, "../escape", "id", "invalid"), errs)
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
        self.assertIn("src-a: sha256: mismatch", err)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("WARN:")]), 1, out)
        self.assertIn("retrieved_on", out)
        self.assertIn("「出典を足す・取り直す手順」", out)  # 直し方の正本（SKILL.md の節）を指す案内

    def test_real_criteria_file_passes(self):
        """同梱の観点 JSON。.tmp/doc-sources が無い clone では逐語の検査を省く（設計どおり）。"""
        data = json.loads(REAL.read_text(encoding="utf-8"))
        self.assertEqual(C.validate(data), [])
        self.assertGreaterEqual(len(data["viewpoints"]), 10)
        if not CACHE.is_dir():
            self.skipTest("逐語の検査は省略（.tmp/doc-sources が無い。確かめ方は SKILL.md の「出典を足す・取り直す手順」）")
        bodies = C.load_bodies(CACHE, [s["id"] for s in data["sources"]])
        self.assertEqual(C.validate(data, bodies), [])


def with_viewpoint_id(vid):
    """minimal() の観点の id を参照する 3 か所（観点の id・vendor_skills の adopted・disagreements の viewpoints）を
    同じ id にそろえる。1 か所だけ替えると unknown viewpoint の誤りが混ざり、id の形の判定を確かめられない。"""
    d = minimal()
    d["viewpoints"][0]["id"] = vid
    d["vendor_skills"][0]["adopted"] = [vid]
    d["disagreements"][0]["viewpoints"] = [vid]
    return d


class ViewpointIdDigitsTest(unittest.TestCase):
    """観点の id の形（設計 .tmp/work/CR-78/design-id-digits.md）:
    受け付ける = DOC- に続く 01〜99 の 2 桁か、先頭が 0 でない 3 桁（100〜999）。ASCII の数字だけ。
    誤り = DOC-00・1 桁・先頭が 0 の 3 桁・4 桁以上・ASCII 以外の数字・DOC- 以外の接頭辞。"""

    def test_viewpoint_id_accepts_three_digits(self):
        for vid in ("DOC-100", "DOC-999"):
            with self.subTest(vid=vid):
                self.assertEqual(C.validate(with_viewpoint_id(vid)), [])

    def test_viewpoint_id_rejects_bad_forms(self):
        # 3 か所の参照をそろえているので、出るべき誤りは id の形の 1 行だけと決まる（一覧全体を等号で比べる）。
        for vid in ("DOC-00", "DOC-1", "DOC-010", "DOC-1000", "DOK-44", "DOC-１２", "DOC-١٢", "DOC-", "doc-01"):
            with self.subTest(vid=vid):
                self.assertEqual(C.validate(with_viewpoint_id(vid)), ["%s: id: invalid %r" % (vid, vid)])

    def test_viewpoint_id_two_digits_still_ok(self):
        for vid in ("DOC-01", "DOC-09", "DOC-10", "DOC-99"):
            with self.subTest(vid=vid):
                self.assertEqual(C.validate(with_viewpoint_id(vid)), [])


if __name__ == "__main__":
    unittest.main()
