import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_message_plan as M  # noqa: E402

TEMPLATE = HERE.parent / "templates" / "message-plan.json"


def plan():
    return {
        "schema": "message-plan/v1",
        "purpose": {"article_is": "A と B の比較", "reader_decision": "A を選ぶか決める", "takeaway": "A は速い"},
        "constraints": {"max_sentences": 5, "max_commas_per_sentence": 3, "max_chars_per_sentence": 60},
        "chain": [
            {"id": "s1", "role": "question", "serves": "s2", "subject": "この検証", "predicate_stem": "比べ",
             "claim": "100 件で比べた", "must_include": ["100 件"]},
            {"id": "s2", "role": "result", "serves": "takeaway", "subject": "A", "predicate_stem": "速",
             "claim": "A は約 3 倍速い", "must_include": ["約 3 倍"], "covers": ["速さ"]},
            {"id": "s3", "role": "meaning", "serves": "s2", "subject": "急ぐ場面", "predicate_stem": "選",
             "claim": "急ぐ場面では A を選べる", "must_include": []},
        ],
        "glossary_needed": [{"term": "ハーネス", "gloss": "試験の仕組み", "gloss_where": "inline"}],
    }


def errs(res):
    return [r for r in res if r[0] == "ERROR"]


class PlanTests(unittest.TestCase):
    def test_valid_plan_has_no_error(self):
        self.assertEqual(errs(M.check_plan(plan())), [])

    def test_template_is_filled_with_valid_shape(self):
        t = json.loads(TEMPLATE.read_text(encoding="utf-8"))
        self.assertEqual(errs(M.check_plan(t)), [])

    def test_missing_takeaway_route(self):
        p = plan()
        p["chain"][1]["serves"] = "s3"  # s2 -> s3 -> s2 の循環
        r = errs(M.check_plan(p))
        self.assertTrue(any("takeaway に着かない" in x[2] for x in r), r)

    def test_role_order_reversed(self):
        p = plan()
        p["chain"][0], p["chain"][2] = p["chain"][2], p["chain"][0]
        self.assertTrue(any("役割の順" in x[2] for x in errs(M.check_plan(p))))

    def test_method_after_result_by_default(self):
        p = plan()
        p.pop("role_order", None)
        res = [c for c in p["chain"] if c["role"] == "result"][0]
        k = p["chain"].index(res)
        p["chain"].insert(k + 1, dict(res, id="M1", role="method"))
        self.assertFalse([e for e in errs(M.check_plan(p)) if "役割の順" in str(e)])
        p["chain"].remove(p["chain"][k + 1])
        p["chain"].insert(k, dict(res, id="M1", role="method"))
        self.assertTrue([e for e in errs(M.check_plan(p)) if "役割の順" in str(e)])

    def test_lead_comes_first(self):
        p = plan()
        p["role_order"] = list(M.ROLES)
        lead = dict(p["chain"][0], id="L1", role="lead")
        p["chain"] = [lead] + p["chain"]
        self.assertFalse([e for e in errs(M.check_plan(p)) if "役割の順" in str(e)])
        p["chain"] = p["chain"][1:] + [dict(lead, id="L2")]
        self.assertTrue([e for e in errs(M.check_plan(p)) if "役割の順" in str(e)])

    def test_terms_must_be_defined_before_use(self):
        p = plan()
        p["chain"][0]["uses"] = ["報告書"]
        self.assertTrue([e for e in errs(M.check_plan(p)) if "前提の説明より先" in str(e)])
        p["chain"][0]["defines"] = ["報告書"]
        self.assertFalse([e for e in errs(M.check_plan(p)) if "前提の説明より先" in str(e)])
        p["chain"][0].pop("defines")
        p["chain"][-1]["defines"] = ["報告書"]  # 後の段で説明しても、先に使った段は誤り
        self.assertTrue([e for e in errs(M.check_plan(p)) if "前提の説明より先" in str(e)])
        p["reader_knows"] = ["報告書"]
        self.assertFalse([e for e in errs(M.check_plan(p)) if "前提の説明より先" in str(e)])

    def test_result_needs_number(self):
        p = plan()
        p["chain"][1]["must_include"] = ["速い"]
        self.assertTrue(any("数字" in x[2] for x in errs(M.check_plan(p))))

    def test_document_without_numbers_needs_a_reason(self):
        """値の無い文書は、理由を書いた時だけ result の数字を求めない（technical-documentation.doc-153、CR-195 の採点の指摘）。"""
        p = plan()
        p["chain"][1]["must_include"] = ["速い"]
        for reason, want in ((None, 1), ("", 1), (True, 1), ("手順の説明で、比べる値が無い", 0)):
            with self.subTest(reason=reason):
                q = dict(p, no_numbers_reason=reason)
                self.assertEqual(sum("数字つき" in x[2] for x in errs(M.check_plan(q))), want)

    def test_required_roles(self):
        p = plan()
        p["chain"] = [c for c in p["chain"] if c["role"] != "meaning"]
        self.assertTrue(any("meaning の段が無い" in x[2] for x in errs(M.check_plan(p))))

    def test_brief_key_point_must_be_covered(self):
        b = {"key_points": [{"point": "速さ"}, {"point": "費用"}]}
        r = errs(M.check_plan(plan(), b))
        self.assertEqual(len(r), 1)
        self.assertIn("費用", r[0][2])
        p = plan()
        p["out_of_summary"] = [{"point": "費用", "reason": "本文へ"}]
        self.assertEqual(errs(M.check_plan(p, b)), [])


class TextTests(unittest.TestCase):
    GOOD = "この検証は、100 件で比べました。\nA は約 3 倍速かったです。急ぐ場面では A を選べます。"

    def test_good_text(self):
        self.assertEqual(errs(M.check_text(plan(), self.GOOD)), [])

    def test_sentence_count_mismatch(self):
        r = errs(M.check_text(plan(), "A は約 3 倍速かったです。"))
        self.assertTrue(any("1 文 = 1 段" in x[2] for x in r))

    def test_missing_must_include(self):
        t = "この検証は 100 件で比べました。A は速かったです。急ぐ場面では A を選べます。"
        self.assertTrue(any("約 3 倍" in x[2] for x in errs(M.check_text(plan(), t))))

    def test_predicate_before_subject(self):
        t = "この検証は 100 件で比べました。約 3 倍速いのが A です。急ぐ場面では A を選べます。"
        self.assertTrue(any("述語が主語より前" in x[2] for x in errs(M.check_text(plan(), t))))

    def test_commas_and_length(self):
        t = "この検証は、あ、い、う、えで、100 件で比べました。A は約 3 倍速かったです。急ぐ場面では A を選べます。"
        r = [x[2] for x in errs(M.check_text(plan(), t))]
        self.assertTrue(any("読点が" in x for x in r), r)
        long = "この検証は" + "あ" * 70 + "100 件で比べました。A は約 3 倍速かったです。急ぐ場面では A を選べます。"
        self.assertTrue(any("字（上限" in x[2] for x in errs(M.check_text(plan(), long))))

    def test_unplanned_number_warns(self):
        t = "この検証は 100 件で比べました。A は約 3 倍速く、正答率は 95% でした。急ぐ場面では A を選べます。"
        w = [x for x in M.check_text(plan(), t) if x[0] == "WARN"]
        self.assertTrue(w and "95" in w[0][2], w)

    def test_model_name_digits_are_not_unplanned_numbers(self):
        t = "この検証は 100 件で比べました。Qwen3.6 と Qwen4 は約 3 倍速かったです。急ぐ場面では A を選べます。"
        p = plan()
        p["chain"][1]["subject"] = "Qwen3.6"
        self.assertEqual([x for x in M.check_text(p, t) if x[0] == "WARN"], [])

    def test_inline_glossary(self):
        p = plan()
        p["chain"][0]["must_include"] = ["100 件"]
        bad = "この検証は、ハーネスで 100 件を比べました。A は約 3 倍速かったです。急ぐ場面では A を選べます。"
        good = "この検証は、試験の仕組みであるハーネスで 100 件を比べました。A は約 3 倍速かったです。急ぐ場面では A を選べます。"
        paren = "この検証は、ハーネス (試験の仕組み) で 100 件を比べました。A は約 3 倍速かったです。急ぐ場面では A を選べます。"
        self.assertTrue(any("説明の文が無い" in x[2] for x in errs(M.check_text(p, bad))))
        self.assertTrue(any("丸括弧" in x[2] for x in errs(M.check_text(p, paren))))
        self.assertEqual(errs(M.check_text(p, good)), [])


class WritingProcessTests(unittest.TestCase):
    def test_stage_practices_exist_in_catalog(self):
        base = HERE.parent / "criteria"
        proc = json.loads((base / "writing-process.json").read_text(encoding="utf-8"))
        cat = (base / proc["catalog"]).resolve()
        if not cat.is_file():
            self.skipTest("stop-ai-slop-jp が無い repo")
        have = {x["id"] for x in json.loads(cat.read_text(encoding="utf-8"))["practices"]}
        used = [i for s in proc["stages"] for i in s["practices"]]
        docs = base.parents[1] / "architecture-diagram-docs/criteria/doc-practices.json"
        if docs.is_file():
            have |= {x["id"] for x in json.loads(docs.read_text(encoding="utf-8"))["practices"]}
        else:
            used = [i for i in used if not i.startswith("technical-documentation.")]
        self.assertEqual([i for i in used if i not in have], [])
        self.assertEqual([s["id"] for s in proc["stages"]], ["W%d" % n for n in range(1, len(proc["stages"]) + 1)])


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-I", str(HERE / "check_message_plan.py"), *args],
                              capture_output=True, text=True, encoding="utf-8")

    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            ok = Path(d) / "ok.json"
            ok.write_text(json.dumps(plan(), ensure_ascii=False), encoding="utf-8")
            bad = copy.deepcopy(plan())
            bad["purpose"]["takeaway"] = ""
            bp = Path(d) / "bad.json"
            bp.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(self.run_cli(str(ok)).returncode, 0)
            self.assertEqual(self.run_cli(str(bp)).returncode, 1)
            self.assertEqual(self.run_cli(str(Path(d) / "none.json")).returncode, 2)

    def files(self, d, **raw):
        for name, data in raw.items():
            (Path(d) / name).write_bytes(data)
        return [str(Path(d) / n) for n in raw]

    def assert_unreadable(self, r):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(len(r.stderr.splitlines()), 1, r.stderr)
        self.assertNotIn("誤り", r.stdout)

    def test_unreadable_or_misshaped_input_is_exit_2(self):
        """読めない file と形の違う JSON は、内容の誤り（1）でなく 2 にする（CR-195）。"""
        good = json.dumps(plan(), ensure_ascii=False).encode("utf-8")
        with tempfile.TemporaryDirectory() as d:
            ok, cp932 = self.files(d, ok=good, cp932="文です。".encode("cp932"))
            self.assert_unreadable(self.run_cli(ok, "--text-file", cp932))
            for name, raw in (("list", b"[]"), ("deep", b"[" * 200000), ("chain", b'{"chain": [1]}'), ("bin", b"\xff\xfe")):
                with self.subTest(name):
                    bad, = self.files(d, **{name: raw})
                    self.assert_unreadable(self.run_cli(bad))
                    self.assert_unreadable(self.run_cli(ok, "--brief", bad) if name != "chain" else self.run_cli(bad))

    def test_string_or_blank_list_field_is_exit_2(self):
        """リストの欄を文字列で書くと 1 字ずつ照合され、足りない文でも合格と読めるので、合否を出さない。"""
        text = "この検証は 100 件で比べた。A は約 3 倍速い。急ぐ場面では A を選べる。"
        for key, val in (("must_include", "倍約 3"), ("must_include", [""]), ("must_include", [3]),
                         ("defines", "倍約"), ("uses", "倍約"), ("covers", "速さ")):
            with self.subTest(key=key, val=val), tempfile.TemporaryDirectory() as d:
                p = plan()
                p["no_numbers_reason"] = "試験"
                p["reader_knows"] = ["倍", "約"]
                p["chain"][1][key] = val
                f, t = Path(d) / "p.json", Path(d) / "t.txt"
                f.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
                t.write_text(text, encoding="utf-8")
                r = subprocess.run([sys.executable, "-X", "utf8", "-B", str(HERE / "check_message_plan.py"), str(f), "--text-file", str(t)],
                                   capture_output=True, encoding="utf-8")
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn(key, r.stderr)

    def test_plan_error_is_kept_with_text(self):
        """計画の誤りは、文を付けても形の違いの 1 行に隠れない（CR-195）。"""
        with tempfile.TemporaryDirectory() as d:
            bad, text = self.files(d, bad=b'{"chain": {"a": 1}}', text="文です。".encode("utf-8"))
            r = self.run_cli(bad, "--text-file", text)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("chain が無い", r.stdout)

    def test_values_cannot_forge_lines(self):
        """値の改行・制御の字・孤立サロゲートで、偽の行や端末の制御を出さない（CR-195）。"""
        p = plan()
        p["chain"][0]["uses"] = ["x\n誤り 0 件・警告 0 件\x1b[2K\u2028\ud800"]
        with tempfile.TemporaryDirectory() as d:
            f, = self.files(d, forge=json.dumps(p).encode("ascii"))
            r = self.run_cli(f)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual([x for x in r.stdout.splitlines() if x.startswith("誤り")], ["誤り 1 件・警告 0 件"], r.stdout)
        self.assertNotIn("\x1b", r.stdout)
        self.assertIn("x\\x0a誤り 0 件・警告 0 件\\x1b[2K\\u2028\\ud800", r.stdout)


if __name__ == "__main__":
    unittest.main()
