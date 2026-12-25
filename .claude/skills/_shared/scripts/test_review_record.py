#!/usr/bin/env python3
"""append_review_record.py と list_review_records.py の試験。

実行: python .claude/skills/_shared/scripts/test_review_record.py
保存先は一時ディレクトリだけを使い、本物の .claude/review-history/ には書かない。見本の名前とパスは作り物。
合否の決まり: PASS は blocking_findings が空、FAIL は 1 件以上、S〜D は欄を書かない。
"""
import contextlib
import io
import json
import re
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
sys.path.insert(0, str(HERE))
import append_review_record as append  # noqa: E402
import list_review_records as listing  # noqa: E402

ABSENT = object()


def record(verdict="PASS", blocking=ABSENT, skill="source-verification-scan", **changes):
    rec = {"schema": "review-record/v1", "skill": skill, "reviewed_at": "2026-12-25T10:00:00+09:00",
           "target": {"description": "sample report", "path_or_url": None}, "verdict": verdict, "score": None,
           "criteria": [{"id": "A", "name": "a", "result": "pass", "summary": "", "source_urls": []}],
           "sources_cited": [], "summary": "s", "prior_records_referenced": []}
    if blocking is not ABSENT:
        rec["blocking_findings"] = blocking
    rec.update(changes)
    return rec


def rank_record(verdict, **changes):
    return record(verdict, skill="research-deliverable-review", **changes)


class FixedClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 25, 1, 2, 3, tzinfo=timezone.utc)


class VerdictMatchesBlockingFindings(unittest.TestCase):
    def rejects(self, rec, *words):
        errors = append.validate(rec)
        self.assertTrue(errors, "止まらなかった: %s" % json.dumps(rec, ensure_ascii=False))
        for w in words:
            self.assertIn(w, "\n".join(errors))

    def accepts(self, rec):
        self.assertEqual(append.validate(rec), [])

    def test_high_score_pass_with_a_blocking_finding_is_rejected(self):
        self.rejects(record("PASS", ["重大な指摘"], score=95), "blocking_findings")

    def test_fail_without_any_blocking_finding_is_rejected(self):
        self.rejects(record("FAIL", [], score=95), "blocking_findings")

    def test_old_form_without_the_field_is_rejected_on_save(self):
        for verdict in ("PASS", "FAIL"):
            with self.subTest(verdict):
                self.rejects(record(verdict), "blocking_findings")

    def test_findings_in_unknown_fields_are_rejected_by_name(self):
        for where in ("top", "target", "criteria"):
            rec = record("PASS", [])
            {"top": rec, "target": rec["target"], "criteria": rec["criteria"][0]}[where]["critical_issues"] = ["重大な指摘"]
            with self.subTest(where):
                self.rejects(rec, "critical_issues")

    def test_slide_only_fields_are_rejected_for_other_skills(self):
        with self.subTest("top"):
            self.rejects(record("PASS", [], story_findings=["重大な指摘"]), "story_findings")
        with self.subTest("target"):
            self.rejects(record("PASS", [], target={"description": "d", "sha256": "0"}), "sha256")

    def test_slide_record_with_every_slide_field_is_accepted(self):
        self.accepts(record("PASS", [], skill="slide-clarity-review",
                            target={"description": "d", "path_or_url": "C:/d/sample.pptx", "sha256": "0"},
                            not_applicable=[], undetermined=[], score_mode="min", reviewer_axis_scores={}, derived_axis_scores={},
                            axis_basis={}, story_findings=[], criteria=[{"id": "ax", "result": "18/20"}]))

    def test_only_three_of_nine_combinations_are_accepted(self):
        accepted = []
        for name, blocking in (("absent", ABSENT), ("empty", []), ("one", ["x"])):
            for verdict in ("PASS", "FAIL", "A"):
                make = rank_record if verdict == "A" else record
                rec = make(verdict)
                if blocking is not ABSENT:
                    rec["blocking_findings"] = blocking
                if not append.validate(rec):
                    accepted.append((name, verdict))
        self.assertEqual(accepted, [("absent", "A"), ("empty", "PASS"), ("one", "FAIL")])

    def test_words_outside_the_scales_are_rejected(self):
        for verdict in ("pass", "合格", "GO", "HOLD", "REJECT"):
            for skill in ("source-verification-scan", "research-deliverable-review"):
                with self.subTest(verdict=verdict, skill=skill):
                    self.rejects(record(verdict, skill=skill), "verdict")

    def test_scale_of_another_skill_is_rejected(self):
        for rank in "SABCD":
            with self.subTest(rank):
                self.rejects(record(rank), "verdict")
        for verdict, blocking in (("PASS", []), ("FAIL", ["x"])):
            with self.subTest(verdict):
                self.rejects(rank_record(verdict, blocking_findings=blocking), "verdict")

    def test_blocking_findings_must_be_a_list_of_non_empty_strings(self):
        for bad in ("x", [""], [" "], [1], {"a": 1}):
            with self.subTest(bad=bad):
                self.rejects(record("FAIL", bad), "blocking_findings")

    def test_pass_with_a_failed_criterion_is_rejected(self):
        self.rejects(record("PASS", [], criteria=[{"id": "A", "result": "pass"}, {"id": "criterion-b", "result": "fail"}]),
                     "criterion-b")

    def test_mcp_pass_may_keep_a_failed_criterion_only_with_a_reason(self):
        def mcp(summary):
            return record("PASS", [], skill="mcp-server-review",
                          criteria=[{"id": "criterion-b", "result": "FAIL", "summary": summary}, {"id": "c", "result": "N/A"}])
        self.accepts(mcp("直さない理由: 記録の見本"))
        for summary in ("", " ", None, [""], {"x": ""}, 1):
            with self.subTest(summary=summary):
                self.rejects(mcp(summary), "criterion-b")

    def test_criterion_result_outside_the_words_of_the_skill_is_rejected(self):
        for skill, bad in (("source-verification-scan", ("FAIL", "NG", "不合格", "fail: 1", "12", "ＦＡＩＬ", "N/A")),
                           ("staged-investigation-workflow", ("FAIL", "ok")),
                           ("mcp-server-review", ("fail", "NG")), ("slide-clarity-review", ("fail", "NG"))):
            for result in bad:
                with self.subTest(skill=skill, result=result):
                    self.rejects(record("PASS", [], skill=skill, criteria=[{"id": "criterion-b", "result": result, "summary": "s"}]),
                                 "criteria[0].result")

    def test_criterion_results_the_skills_write_are_accepted(self):
        self.accepts(record("FAIL", ["x"], criteria=[{"id": "A", "result": "fail"}, {"id": "B", "result": "pass"}]))
        for result in ("18/20", "17.5/20"):
            self.accepts(record("PASS", [], skill="slide-clarity-review", criteria=[{"id": "A", "result": result}]))
        self.accepts(rank_record("C", criteria=[{"id": "A", "result": "12"}]))

    def test_criteria_must_exist_and_have_unique_ids(self):
        for name, criteria in (("empty", []), ("same id", [{"id": "criterion-b", "result": "pass"}] * 2)):
            with self.subTest(name):
                self.rejects(record("PASS", [], criteria=criteria), "criteria")
        with self.subTest("absent"):
            rec = record("PASS", [])
            del rec["criteria"]
            self.rejects(rec, "criteria")
        with self.subTest("same id, pass and fail"):
            self.rejects(record("FAIL", ["x"], criteria=[{"id": "criterion-b", "result": r} for r in ("pass", "fail")]), "criterion-b")
        self.accepts(rank_record("D", criteria=[]))

    def test_criterion_name_and_summary_must_be_text_or_null(self):
        for field in ("name", "summary"):
            for bad in (["重大な指摘"], {"x": 1}, 1):
                with self.subTest(field=field, bad=bad):
                    self.rejects(record("PASS", [], criteria=[{"id": "A", "result": "pass", field: bad}]), "criteria[0]." + field)
            self.accepts(record("PASS", [], criteria=[{"id": "A", "result": "pass", field: None}]))
        self.accepts(record("PASS", [], criteria=[{"id": "A", "result": "pass"}]))

    def test_time_must_be_text_and_score_must_be_finite(self):
        with self.subTest("reviewed_at"):
            self.rejects(record("PASS", [], reviewed_at=20261225), "reviewed_at")
        for name, score in (("nan", float("nan")), ("inf", float("inf")), ("401 digits", 10 ** 400)):
            with self.subTest(name):
                self.rejects(record("PASS", [], score=score), "score")
        self.accepts(record("PASS", [], score=1e308))

    def test_criterion_result_must_be_a_string(self):
        self.rejects(record("PASS", [], criteria=[{"id": "A", "result": False}]), "result")

    def test_record_must_be_an_object(self):
        self.rejects([record("PASS", [])])

    def test_skill_name_cannot_leave_the_history_folder(self):
        for skill in ("../x", "a/b", "C:\\x", ".", ["a"], 1):
            with self.subTest(skill):
                self.rejects(record("PASS", [], skill=skill), "skill")

    def test_score_does_not_decide_the_verdict(self):
        self.accepts(record("PASS", [], score=40))
        for rank in "SABCD":
            self.accepts(rank_record(rank, score=40))


class SkillExamples(unittest.TestCase):
    """手順の文にある例の JSON が、そのまま保存できる形であること。"""

    def example(self, skill):
        text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
        found = []
        for block in re.findall(r"```(?:json)?\n(\{.*?\n\})\n```", text, re.S):
            try:
                rec = json.loads(block)
            except ValueError:
                continue
            if rec.get("schema") == "review-record/v1":
                found.append(rec)
        self.assertEqual(len(found), 1, skill)
        return found[0]

    def test_research_example_can_be_saved(self):
        self.assertEqual(append.validate(self.example("research-deliverable-review")), [])

    def test_staged_example_can_be_saved_and_shows_the_field(self):
        rec = self.example("staged-investigation-workflow")
        self.assertEqual(append.validate(rec), [])
        self.assertEqual(rec.get("blocking_findings"), [])


class HistoryCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.history = self.root / "history"
        for module in (append, listing):
            patcher = mock.patch.object(module, "HISTORY_ROOT", self.history)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_main(self, module, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", ["x", *map(str, argv)]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main()
        return code, out.getvalue(), err.getvalue()

    def input(self, rec, name="in.json"):
        path = self.root / name
        path.write_text(json.dumps(rec), encoding="utf-8")
        return path

    def saved(self):
        return sorted(p.name for p in self.history.rglob("*") if p.is_file())

    def contents(self):
        return {p.name: p.read_bytes() for p in self.history.rglob("*") if p.is_file()}


class Save(HistoryCase):
    def test_same_second_saves_keep_every_record(self):
        with mock.patch.object(append, "datetime", FixedClock):
            for summary in ("first", "second", "third"):
                code, _, err = self.run_main(append, self.input(record("PASS", [], summary=summary)))
                self.assertEqual(code, 0, err)
        stem = "20261225-010203__sample-report"
        folder = self.history / "source-verification-scan"
        self.assertEqual(self.saved(), sorted([stem + ".json", stem + "-2.json", stem + "-3.json"]))
        for name, summary in ((".json", "first"), ("-2.json", "second"), ("-3.json", "third")):
            self.assertEqual(json.loads((folder / (stem + name)).read_text(encoding="utf-8"))["summary"], summary)

    def test_simultaneous_saves_keep_every_record(self):
        source = self.input(record("PASS", []))
        codes, gate = [], threading.Barrier(8)

        def worker():
            gate.wait()
            codes.append(append.main())
        with mock.patch.object(append, "datetime", FixedClock), mock.patch.object(sys, "argv", ["x", str(source)]), \
                contextlib.redirect_stdout(io.StringIO()):
            threads = [threading.Thread(target=worker) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(codes, [0] * 8)
        self.assertEqual(len(self.saved()), 8)

    def test_rejected_record_creates_nothing(self):
        code, out, err = self.run_main(append, self.input(record("PASS", ["重大な指摘"])))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("REJECTED", err)
        self.assertFalse(self.history.exists())

    def test_failed_write_leaves_no_partial_file(self):
        self.assertEqual(self.run_main(append, self.input(record("PASS", [])))[0], 0)
        before = self.contents()

        # save_record が「open で開いて with の中で write する」ことを前提に、write だけを失敗させる
        def broken_open(*args, **kwargs):
            f = open(*args, **kwargs)
            f.write(b"{")
            real_close = f.close

            class Broken:
                def __enter__(self): return self
                def __exit__(self, *a): real_close()
                def write(self, data): raise OSError("disk full")
            return Broken()
        with mock.patch.object(append, "open", broken_open, create=True):
            code, out, err = self.run_main(append, self.input(record("PASS", [], summary="next")))
        self.assertEqual(self.contents(), before)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("disk full", err)

    def test_text_that_cannot_be_utf8_leaves_no_file(self):
        source = self.input(record("PASS", [], summary="\ud800"))
        try:
            code, out, err = self.run_main(append, source)
        except UnicodeEncodeError as e:
            code, out, err = "raised", "", str(e)
        self.assertEqual(self.saved(), [])
        self.assertEqual((code, out), (2, ""))
        self.assertIn("not saved", err)

    def test_unreadable_schema_or_input_returns_2_and_saves_nothing(self):
        good = self.input(record("PASS", []))
        broken = self.root / "schema.json"
        for text in ("{", "[]", "{}"):
            broken.write_text(text, encoding="utf-8")
            with self.subTest(schema=text), mock.patch.object(append, "SCHEMA_PATH", broken, create=True):
                code, _, err = self.run_main(append, good)
                self.assertEqual(code, 2)
                self.assertIn("schema", err)
        with self.subTest("missing input"):
            code, _, err = self.run_main(append, self.root / "missing.json")
            self.assertEqual(code, 2)
            self.assertIn("missing.json", err)
        with self.subTest("input is not utf-8"):
            not_utf8 = self.root / "bytes.json"
            not_utf8.write_bytes(b'{"x": "\xff"}')
            self.assertEqual(self.run_main(append, not_utf8)[0], 2)
        with self.subTest("no argument"):
            self.assertEqual(self.run_main(append)[0], 2)
        self.assertEqual(self.saved(), [])

    def test_input_that_is_not_json_returns_1(self):
        source = self.root / "in.json"
        good = json.dumps(record("PASS", []))
        for name, text in (("broken", "{"), ("huge number", good.replace("null", "9" * 5000, 1)),
                           ("too deep", "[" * 100000 + "]" * 100000),
                           ("same key twice", '{"blocking_findings": ["x"], ' + good[1:])):
            with self.subTest(name):
                source.write_text(text, encoding="utf-8")
                code, _, err = self.run_main(append, source)
                self.assertEqual(code, 1)
                self.assertIn("INVALID_JSON", err)
                self.assertEqual(self.saved(), [])

    def test_check_reports_without_saving(self):
        self.assertEqual(self.run_main(append, "--check", self.input(record("PASS", [])))[0], 0)
        code, _, err = self.run_main(append, "--check", self.input(record("FAIL", [])))
        self.assertEqual(code, 1)
        self.assertIn("blocking_findings", err)
        self.assertFalse(self.history.exists())


class Listing(HistoryCase):
    def put(self, name, data, skill="source-verification-scan"):
        folder = self.history / skill
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode("utf-8"))
        return folder / name

    def test_old_form_records_are_listed_as_before(self):
        path = self.put("a.json", record("PASS", score=90, summary="line1\nline2"))
        code, out, err = self.run_main(listing, "--target", "SAMPLE")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "%s\tsource-verification-scan\t2026-12-25T10:00:00+09:00\tPASS\t90\tline1 line2\n" % path)

    def test_unreadable_records_are_named_and_the_rest_is_listed(self):
        good = self.put("a.json", record("PASS"))
        bad = [self.put("b.json", b"{"), self.put("c.json", b'{"x": "\xff"}'), self.put("d.json", [1])]
        code, out, err = self.run_main(listing, "--target", "sample")
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn(str(good), out)
        for path in bad:
            self.assertIn(str(path), err)

    def test_records_with_unexpected_types_do_not_stop_the_search(self):
        self.put("a.json", record("PASS"))
        self.put("b.json", record("PASS", reviewed_at=None, summary=1))
        self.put("c.json", record("PASS", target={"description": 1, "path_or_url": "sample"}))
        code, out, _ = self.run_main(listing, "--target", "sample")
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 3)

    def test_other_kinds_of_records_do_not_stop_the_search(self):
        self.put("a.json", record("PASS"))
        self.put("x.json", {"schema": "other/v1", "target": "sample text"}, skill="other")
        code, out, _ = self.run_main(listing, "--target", "sample")
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
