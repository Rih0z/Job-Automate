import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_essence as E  # noqa: E402


def essence():
    return {"schema": "article-essence/v1", "takeaway": "安い PC で足りる", "reader": "選ぶ人",
            "reader_decision": "使うか決める", "reviewed_through": "F-002",
            "title_terms": ["40 万円"], "since_previous": {"articles": []},
            "facts": [{"id": "F1", "claim": "PC は約 40 万円", "values": ["40 万円"], "basis": "measured",
                       "evidence": [{"file": "r.md", "contains": "price 40"}]}],
            "concepts": [{"facts": ["F1"], "id": "C1", "kind": "surprise", "concept": "費用の差", "why": "導入の判断",
                          "places": ["summary", "b2"], "must_include": ["40 万円"], "status": "active"}]}


def article(summary="約 40 万円の PC で動く。", body="40 万円 で済む。"):
    return {"meta": {"title": "40 万円の PC で足りる"},
            "body": [{"bid": "s", "type": "summary", "paragraphs": [summary]},
                     {"bid": "b2", "type": "p", "html": body}]}


class EssenceTests(unittest.TestCase):
    def test_title_must_carry_the_essence(self):
        self.assertEqual(E.check(essence(), article()), [])
        a = article()
        a["meta"]["title"] = "PC で AI を試してみた"  # 何を試したかだけで、本質の語が無い
        self.assertTrue(any("題に本質の語が無い" in e for e in E.check(essence(), a)))
        e = essence()
        e["title_terms"] = []
        self.assertTrue(any("title_terms が空" in x for x in E.check(e, article())))
        e = essence()
        del e["since_previous"]
        self.assertTrue(any("since_previous が無い" in x for x in E.check(e, article())))

    def test_since_previous_needs_hardware_performance_cost_in_summary(self):
        e = essence()
        e["since_previous"] = {"articles": ["https://example.org/prev"]}
        errs = E.check(e, article())
        for axis in ("hardware", "performance", "cost"):
            self.assertTrue(any("since_previous.%s" % axis in x for x in errs), axis)
        e["since_previous"].update({ax: {"change": "変化", "must_include": ["40 万円"]} for ax in ("hardware", "performance", "cost")})
        self.assertEqual(E.check(e, article()), [])
        e["since_previous"]["cost"]["must_include"] = ["60 倍"]
        self.assertTrue(any("since_previous.cost が要約に伝わっていない" in x for x in E.check(e, article())))

    def test_present_in_all_places(self):
        self.assertEqual(E.check(essence(), article()), [])

    def test_dropped_from_summary_is_error(self):
        r = E.check(essence(), article(summary="PC で動く。"))
        self.assertEqual(len(r), 1)
        self.assertIn("summary", r[0])

    def test_unknown_place_is_error(self):
        e = essence()
        e["concepts"][0]["places"] = ["none"]
        self.assertTrue(any("場所が記事に無い" in x for x in E.check(e, article())))

    def test_retired_needs_who_and_source(self):
        e = essence()
        e["concepts"][0]["status"] = "retired"
        self.assertTrue(any("黙って外さない" in x for x in E.check(e, article(summary="x"))))
        e["concepts"][0]["retired"] = {"by": "author", "source": "F-003"}
        self.assertEqual(E.check(e, article(summary="x")), [])

    def test_new_ledger_entry_requires_review(self):
        ledger = {"fixes": [{"id": "F-002"}, {"id": "F-003"}]}
        r = E.check(essence(), article(), ledger)
        self.assertTrue(any("F-003" in x and "F-002・" not in x for x in r), r)

    def test_claim_repeated_outside_summary_is_error(self):
        e = essence()
        e["concepts"][0]["claim_words"] = ["40 万円"]
        a = article(body="40 万円で済む。")
        a["body"] += [{"bid": "b3", "type": "p", "html": "40 万円です。"}]
        self.assertEqual(E.check(e, a), [])  # 要約の外で 2 回までは許す
        a["body"] += [{"bid": "b4", "type": "list", "items": ["費用は 40 万円。"]}]
        r = E.check(e, a)
        self.assertEqual(len(r), 1)
        self.assertIn("3 回", r[0])

    def test_near_duplicate_sentences_ignore_summary(self):
        s = "ノート PC の機材費は、大型モデルを動かす機材より大幅に安い金額です。"
        a = article(summary=s, body=s)
        self.assertEqual(E.near_duplicates(a), [])
        a["body"] += [{"bid": "b3", "type": "p", "html": s}]
        self.assertEqual(len(E.near_duplicates(a)), 1)

    def test_review_sheet_lists_active_concepts(self):
        self.assertIn("C1 [surprise] 費用の差", E.review_sheet(essence()))

    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            p, a = Path(d) / "e.json", Path(d) / "a.json"
            p.write_text(json.dumps(essence(), ensure_ascii=False), encoding="utf-8")
            a.write_text(json.dumps(article(), ensure_ascii=False), encoding="utf-8")
            (Path(d) / "r.md").write_text("price 40", encoding="utf-8")

            def run(*args):
                return subprocess.run([sys.executable, "-I", str(HERE / "check_essence.py"), *args],
                                      capture_output=True).returncode
            self.assertEqual(run(str(p), "--article", str(a)), 0)
            a.write_text(json.dumps(article(summary="x"), ensure_ascii=False), encoding="utf-8")
            self.assertEqual(run(str(p), "--article", str(a)), 1)
            self.assertEqual(run(str(Path(d) / "none.json")), 2)

    def run_raw(self, raw, *args):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "e.json"
            p.write_bytes(raw)
            return subprocess.run([sys.executable, "-I", str(HERE / "check_essence.py"), str(p), *args],
                                  capture_output=True, text=True, encoding="utf-8")

    def test_misshaped_input_is_exit_2(self):
        for name, raw in (("list", b"[]"), ("deep", b"[" * 200000), ("bin", b"\xff\xfe")):
            with self.subTest(name):
                r = self.run_raw(raw)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertNotIn("誤り", r.stdout)

    def test_article_without_a_body_list_is_exit_2(self):
        """blocks の形の記事を渡すと、合っている本文でも「場所が記事に無い」の誤りになり、内容の誤りと読み違える。"""
        a = article()
        with tempfile.TemporaryDirectory() as d:
            for name, bad, hint in (("blocks", {"meta": a["meta"], "blocks": a["body"]}, "article-html-from-json"),
                                    ("body が object", dict(a, body={"x": 1}), "body の形"),
                                    ("body が null", dict(a, body=None), "body の形"),
                                    ("要素が文字列", dict(a, body=["本文"]), "body の形"),
                                    ("記事でない", [], "body の形")):
                with self.subTest(name):
                    f = Path(d) / "a.json"
                    f.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
                    r = self.run_raw(json.dumps(essence(), ensure_ascii=False).encode("utf-8"), "--article", str(f))
                    self.assertEqual((r.returncode, r.stdout), (2, ""), r.stderr)
                    self.assertIn("object の配列でない", r.stderr)
                    self.assertIn(hint, r.stderr)

    def test_string_or_blank_list_field_is_exit_2(self):
        """リストの欄を文字列で書くと 1 字ずつ照合され、足りない本文でも合格と読めるので、合否を出さない。"""
        a = article(summary="円で 40 台を万が一に備える。")
        e = essence()
        e["concepts"][0]["must_include"] = "40 万円"
        blank = essence()
        blank["concepts"][0]["must_include"] = [""]
        sp = essence()
        sp["since_previous"] = {"articles": ["x"], **{ax: {"change": "変化", "must_include": "40 万円"} for ax in E.PREVIOUS_AXES}}
        place = essence()
        place["fact_check_places"] = "b2"
        for name, bad in (("must_include", e), ("must_include", blank), ("must_include", sp), ("fact_check_places", place)):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as d:
                p = Path(d) / "a.json"
                p.write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
                r = self.run_raw(json.dumps(bad).encode("ascii"), "--article", str(p))
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn(name, r.stderr)
                self.assertNotIn("誤り 0 件", r.stdout)

    def test_check_returns_the_shape_reason(self):
        """記事の変換器は check() を直に呼ぶので、どの欄が悪いかを例外でなく誤りとして返す。"""
        e = essence()
        e["concepts"][0]["must_include"] = "40 万円"
        r = E.check(e, article())
        self.assertEqual(len(r), 1, r)
        self.assertIn("C1 の must_include", r[0])

    def test_exit_2_names_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            broken = Path(d) / "broken-article.json"
            broken.write_text("{", encoding="utf-8")
            misshaped = Path(d) / "list-article.json"
            misshaped.write_text("[]", encoding="utf-8")
            for p in (broken, misshaped, Path(d) / "missing-article.json"):
                with self.subTest(p=p.name):
                    r = self.run_raw(json.dumps(essence()).encode("ascii"), "--article", str(p))
                    self.assertEqual(r.returncode, 2)
                    self.assertIn(p.name, r.stderr)
                    self.assertNotIn("Traceback", r.stderr)

    def test_values_cannot_forge_lines(self):
        """値の改行・制御の字・孤立サロゲートで、偽の「誤り 0 件」の行や端末の制御を出さない（CR-195）。"""
        e = essence()
        bad = "C1\n誤り 0 件\x1b[2K\u2028\ud800"
        e["concepts"][0].update(id=bad, places=[])
        r = self.run_raw(json.dumps(e).encode("ascii"))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual([x for x in r.stdout.splitlines() if x.startswith("誤り")], ["誤り 2 件"], r.stdout)
        self.assertIn("C1\\x0a誤り 0 件\\x1b[2K\\u2028\\ud800", r.stdout)
        with tempfile.TemporaryDirectory() as d:
            a = Path(d) / "a.json"
            same = "同じことを二度書いた長い文で、端末の制御の字\x1b[2Kと\u2028行の区切りを含む。"
            a.write_text(json.dumps(article(body=same + same)), encoding="utf-8")
            r = self.run_raw(json.dumps(e).encode("ascii"), "--article", str(a))
        self.assertIn("WARN ほぼ同じ文", r.stdout)
        self.assertNotIn("\x1b", r.stdout)
        e["concepts"][0]["places"] = ["summary"]
        r = self.run_raw(json.dumps(e).encode("ascii"), "--review-sheet")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("\x1b", r.stdout)
        self.assertIn("C1\\x0a誤り 0 件", r.stdout)


class FactTests(unittest.TestCase):
    def test_evidence_file_and_quote_are_checked(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(any("根拠の file が無い" in x for x in E.check(essence(), article(), base=d)))
            (Path(d) / "r.md").write_text("price 39", encoding="utf-8")
            self.assertTrue(any("引用した文字列が無い" in x for x in E.check(essence(), article(), base=d)))
            (Path(d) / "r.md").write_text("price 40", encoding="utf-8")
            self.assertEqual(E.check(essence(), article(), base=d), [])

    def test_number_without_fact_is_error(self):
        r = E.check(essence(), article(summary="約 40 万円で 3 倍速い Qwen4 と Sonnet 5.5。"))
        self.assertTrue(any("根拠の無い数値" in x and x.endswith(": 3") for x in r), r)

    def test_concept_needs_fact_or_author_basis(self):
        e = essence()
        del e["concepts"][0]["facts"]
        self.assertTrue(any("事実の裏付けが無い" in x for x in E.check(e, article())))
        e["concepts"][0].update(basis="author", source=["F-001"])
        self.assertEqual(E.check(e, article()), [])

    def test_source_fact_needs_url_in_article_and_quote(self):
        e = essence()
        e["facts"][0] = {"id": "F1", "claim": "c", "values": ["40"], "basis": "source", "url": "https://example.com/p"}
        self.assertTrue(any("quote" in x for x in E.check(e, article())))
        e["facts"][0].update(quote="q", checked="2026-01-01")
        self.assertTrue(any("URL が本文に載っていない" in x for x in E.check(e, article())))

    def test_missing_facts_key_is_error(self):
        e = essence()
        del e["facts"]
        self.assertTrue(any("facts が無い" in x for x in E.check(e, article())))


if __name__ == "__main__":
    unittest.main()
