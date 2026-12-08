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
            "concepts": [{"id": "C1", "kind": "surprise", "concept": "費用の差", "why": "導入の判断",
                          "places": ["summary", "b2"], "must_include": ["40 万円"], "status": "active"}]}


def article(summary="約 40 万円の PC で動く。", body="40 万円 で済む。"):
    return {"body": [{"bid": "s", "type": "summary", "paragraphs": [summary]},
                     {"bid": "b2", "type": "p", "html": body}]}


class EssenceTests(unittest.TestCase):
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

            def run(*args):
                return subprocess.run([sys.executable, "-I", str(HERE / "check_essence.py"), *args],
                                      capture_output=True).returncode
            self.assertEqual(run(str(p), "--article", str(a)), 0)
            a.write_text(json.dumps(article(summary="x"), ensure_ascii=False), encoding="utf-8")
            self.assertEqual(run(str(p), "--article", str(a)), 1)
            self.assertEqual(run(str(Path(d) / "none.json")), 2)


if __name__ == "__main__":
    unittest.main()
