"""render_report.py の試験。実行: python .claude/skills/progress-report-format/scripts/test_render_report.py"""
import contextlib
import copy
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
SCRIPT = os.path.join(HERE, "render_report.py")
SPEC = os.path.join(SKILL, "criteria", "report-format.json")
EXAMPLE = os.path.join(SKILL, "examples", "report.example.json")


def load_module():
    s = importlib.util.spec_from_file_location("render_report", SCRIPT)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


class T(unittest.TestCase):
    def setUp(self):
        self.m = load_module()
        self.spec = load(SPEC)
        self.report = load(EXAMPLE)

    def test_R1_spec_shape(self):
        self.assertEqual([s["id"] for s in self.spec["sections"]],
                         ["achieved", "remaining", "initiatives", "external", "next_week"])
        self.assertEqual(self.spec["stages"], ["設計", "実装", "部品テスト", "実機確認"])
        self.assertEqual(set(self.spec["progress_phrases"]), {"未着手", "途中", "ほぼ完了", "完了", "完走せず"})

    def test_R2_example_is_valid_and_renders_in_order(self):
        self.assertEqual(self.m.validate(self.report, self.spec), [])
        lines = self.m.render(self.report, self.spec).splitlines()
        self.assertEqual(lines[0], "【今週の進捗（2026-01-05〜2026-01-18）】")
        heads = [l for l in lines if l.startswith("■ ")]
        self.assertEqual(heads, ["■ 今回できるようになったこと", "■ まだ課題として残っていること",
                                 "■ 取り組み別の状況（設計→実装→部品テスト→実機確認）", "■ 対外活動", "■ 来週の予定"])
        self.assertIn("・今期・来週とも対外面談なし", lines)

    def test_R3_initiative_phrases(self):
        cases = {"途中": "設計の途中", "未着手": "設計は未着手", "完走せず": "設計で完走せず",
                 "ほぼ完了": "ほぼ完了", "完了": "完了"}
        for prog, want in cases.items():
            with self.subTest(prog=prog):
                r = copy.deepcopy(self.report)
                r["sections"]["initiatives"] = [{"name": "A", "stage": "設計", "progress": prog}]
                self.assertIn("・A: " + want, self.m.render(r, self.spec).splitlines())

    def test_R4_note_is_wrapped(self):
        r = copy.deepcopy(self.report)
        r["sections"]["initiatives"] = [{"name": "A", "stage": "設計", "progress": "途中", "note": "実装は未着手"}]
        self.assertIn("・A: 設計の途中（実装は未着手）", self.m.render(r, self.spec).splitlines())

    def test_R5_invalid_inputs_are_reported(self):
        def bad(mutate):
            r = copy.deepcopy(self.report)
            mutate(r)
            return self.m.validate(r, self.spec)
        cases = {
            "missing section": lambda r: r["sections"].pop("remaining"),
            "empty list": lambda r: r["sections"].__setitem__("achieved", []),
            "unknown section": lambda r: r["sections"].__setitem__("extra", ["x"]),
            "bad date": lambda r: r["period"].__setitem__("start", "10/1"),
            "end before start": lambda r: r["period"].update(start="2026-02-01", end="2026-01-01"),
            "leading bullet": lambda r: r["sections"]["achieved"].__setitem__(0, "・x"),
            "newline": lambda r: r["sections"]["achieved"].__setitem__(0, "a\nb"),
            "unknown stage": lambda r: r["sections"]["initiatives"][0].__setitem__("stage", "企画"),
            "unknown progress": lambda r: r["sections"]["initiatives"][0].__setitem__("progress", "順調"),
            "wrong schema": lambda r: r.__setitem__("schema", "x"),
            "empty name": lambda r: r["sections"]["initiatives"][0].__setitem__("name", " "),
        }
        for name, mut in cases.items():
            with self.subTest(case=name):
                self.assertTrue(bad(mut), name)

    def run_cli(self, *args):
        env = dict(os.environ, PYTHONUTF8="1")
        return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True,
                              encoding="utf-8", env=env)

    def test_R6_cli_exit_codes(self):
        p = self.run_cli(EXAMPLE)
        self.assertEqual(p.returncode, 0)
        self.assertTrue(p.stdout.startswith("【今週の進捗"))
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, "bad.json")
            r = copy.deepcopy(self.report)
            r["sections"].pop("next_week")
            with open(bad, "w", encoding="utf-8") as f:
                json.dump(r, f, ensure_ascii=False)
            p = self.run_cli(bad)
            self.assertEqual(p.returncode, 1)
            self.assertEqual(p.stdout, "")
            self.assertIn("next_week", p.stderr)
            p = self.run_cli(os.path.join(d, "none.json"))
            self.assertEqual(p.returncode, 2)

    def test_R7_no_company_marker_in_shared_files(self):
        # 禁止語は公開リポジトリに書かない。環境変数 REPORT_FORBIDDEN_WORDS（カンマ区切り）か、
        # gitignore 済みの <repo>/.tmp/forbidden-words.txt（1 行 1 語）から読む。どちらも無ければ skip。
        words = [w.strip() for w in os.environ.get("REPORT_FORBIDDEN_WORDS", "").split(",") if w.strip()]
        local = os.path.join(SKILL, "..", "..", "..", ".tmp", "forbidden-words.txt")
        if not words and os.path.isfile(local):
            with open(local, encoding="utf-8") as f:
                words = [l.strip() for l in f if l.strip() and not l.startswith("#")]
        if not words:
            self.skipTest("禁止語の一覧が無い（REPORT_FORBIDDEN_WORDS か .tmp/forbidden-words.txt）")
        with open(EXAMPLE, encoding="utf-8") as f1, open(SPEC, encoding="utf-8") as f2:
            raw = f1.read() + f2.read()
        for w in words:
            self.assertNotIn(w, raw)


# ---------------- 2.3.0: criteria で決める整形（写し先の repo の 2.2.0 の形を criteria に閉じ込める） ----------------
GOLDEN = '【今週の進捗（2026-01-05〜2026-01-18）】\n\n■ 今回できるようになったこと\n・検索画面の応答が遅い不具合を、毎回すべての記事を読み直していたことが原因と分かったため、結果を再利用する形に直し、開発機で速くなったことを確認\n・画面の文言を整理し、利用者向けの案内文を 1 本に統一\n\n■ まだ課題として残っていること\n・改善の効果は利用者の環境で未確認\n・案内文の英語版は未着手\n\n■ 取り組み別の状況（設計→実装→部品テスト→実機確認）\n・検索の応答改善: 実機確認の途中（部品テスト 120 件合格、開発機で改善を確認）\n・案内文の統一: ほぼ完了（英語版のみ未実施）\n・ログ出力の見直し: 設計の途中（実装は未着手）\n\n■ 対外活動\n・今期・来週とも対外面談なし\n\n■ 来週の予定\n・検索の応答改善を利用者の環境で確認\n・案内文の英語版に着手\n'

R11_EXPECTED = """【進捗 1/5〜1/18】

■ 依頼（全 2 件：完了 1／対応中 1）

◇ 対応中
1. A の改善

＜今週＞
・直した
　- 原因：x

＜来週＞
・確かめる

※注

◇ 完了
2. B
　- 済み

■ その他
・なし
"""

R28_EXPECTED = """【進捗 1/5〜1/18】

■ 依頼（全 1 件：完了 0／対応中 1）

◇ 対応中
1. X の調査

＜今週＞
・ログを読んだ

＜残り＞
・原因の特定

＜来週＞
・再現を試す

◇ 完了
・なし

■ その他
・なし

■ 対外
・なし
"""


def req_spec(**over):
    spec = {
        "schema": "progress-report-format/v1", "title_template": "【進捗 {start_md}〜{end_md}】",
        "heading_prefix": "■ ", "group_prefix": "◇ ", "bullet_prefix": "・", "detail_prefix": "　- ",
        "note_prefix": "※", "empty_text": "なし", "data_schema": "progress-report/v2",
        "sections": [
            {"id": "req", "heading": "依頼（全 {total} 件：完了 {done}／対応中 {ongoing}）", "kind": "requests", "required": True,
             "groups": {"ongoing": "対応中", "done": "完了"},
             "parts": [{"id": "this_week", "heading": "＜今週＞"}, {"id": "next_week", "heading": "＜来週＞"}]},
            {"id": "other", "heading": "その他", "kind": "bullets", "required": True},
        ],
    }
    spec.update(over)
    return spec


def req_report():
    return {"schema": "progress-report/v2", "period": {"start": "2026-01-05", "end": "2026-01-18"},
            "sections": {"req": {"ongoing": [{"title": "A の改善",
                                              "this_week": [{"text": "直した", "details": ["原因：x"]}],
                                              "next_week": ["確かめる"], "notes": ["注"]}],
                                 "done": [{"title": "B", "details": ["済み"]}]},
                         "other": ["なし"]}}


class Spec23(unittest.TestCase):
    def setUp(self):
        self.m = load_module()
        self.spec = load(SPEC)
        self.report = load(EXAMPLE)

    def errs(self, report, spec):
        return self.m.validate(report, spec)

    def has(self, errs, *frags):
        return any(all(f in e for f in frags) for e in errs)

    def test_R0_example_output_is_unchanged(self):
        self.assertEqual(self.m.render(self.report, self.spec), GOLDEN)

    def test_R8_details_render_under_item(self):
        spec = dict(self.spec, detail_prefix="　- ")
        r = copy.deepcopy(self.report)
        r["sections"]["achieved"][0] = {"text": "a", "details": ["原因：x"]}
        self.assertEqual(self.errs(r, spec), [])
        lines = self.m.render(r, spec).splitlines()
        i = lines.index("・a")
        self.assertEqual(lines[i + 1], "　- 原因：x")

    def test_R9_object_item_needs_detail_prefix(self):
        r = copy.deepcopy(self.report)
        r["sections"]["achieved"][0] = {"text": "a", "details": []}
        self.assertTrue(self.has(self.errs(r, self.spec), "detail_prefix"))

    def test_R10_max_line_chars(self):
        spec = dict(self.spec, detail_prefix="　- ", max_line_chars=10)
        r = copy.deepcopy(self.report)
        for k in ("achieved", "remaining", "external", "next_week"):
            r["sections"][k] = ["短い"]
        r["sections"]["initiatives"] = [{"name": "A", "stage": "設計", "progress": "完了"}]
        r["sections"]["achieved"] = ["一二三四五六七八九"]
        self.assertEqual(self.errs(r, spec), [])
        r["sections"]["achieved"] = ["一二三四五六七八九十"]
        self.assertTrue(self.has(self.errs(r, spec), "achieved[0]", "10 文字を超える"))
        r["sections"]["achieved"] = [{"text": "a", "details": ["一二三四五六七八"]}]
        self.assertTrue(self.has(self.errs(r, spec), "achieved[0]", "10 文字を超える"))

    def test_R11_requests_render(self):
        self.assertEqual(self.errs(req_report(), req_spec()), [])
        self.assertEqual(self.m.render(req_report(), req_spec()), R11_EXPECTED)

    def test_R12_requests_shape_errors(self):
        def e(mut):
            r = req_report()
            mut(r["sections"]["req"])
            return self.errs(r, req_spec())
        cases = [
            (lambda q: q["ongoing"][0].__setitem__("x", 1), ("req.ongoing[0]", "未定義のキー")),
            (lambda q: q["ongoing"][0].pop("next_week"), ("req.ongoing[0].next_week",)),
            (lambda q: q["ongoing"][0].__setitem__("this_week", []), ("req.ongoing[0].this_week", "1 件以上")),
            (lambda q: q["ongoing"][0].__setitem__("notes", "注"), ("req.ongoing[0].notes",)),
            (lambda q: q["done"][0].__setitem__("this_week", ["x"]), ("req.done[0]", "未定義のキー")),
            (lambda q: q.__setitem__("ongoing", {}), ("req.ongoing", "配列")),
        ]
        for mut, frags in cases:
            with self.subTest(frags=frags):
                self.assertTrue(self.has(e(mut), *frags), e(mut))

    def test_R13_data_schema_from_criteria(self):
        r = req_report()
        r["schema"] = "progress-report/v1"
        self.assertTrue(self.has(self.errs(r, req_spec()), "progress-report/v2"))
        self.assertEqual(self.errs(req_report(), req_spec()), [])

    def test_R14_title_month_day(self):
        self.assertEqual(self.m.render(req_report(), req_spec()).splitlines()[0], "【進捗 1/5〜1/18】")

    def test_R15_optional_section_absent_is_skipped(self):
        spec = copy.deepcopy(self.spec)
        for s in spec["sections"]:
            if s["id"] == "external":
                s.pop("required")
        r = copy.deepcopy(self.report)
        r["sections"].pop("external")
        self.assertEqual(self.errs(r, spec), [])
        self.assertNotIn("■ 対外活動", self.m.render(r, spec))

    def write_json(self, d, name, obj):
        p = os.path.join(d, name)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        return p

    def run_cli(self, *args):
        env = dict(os.environ, PYTHONUTF8="1")
        return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, encoding="utf-8", env=env)

    def test_R16_R18_spec_missing_keys_exit_2(self):
        def without(key):
            sp = req_spec()
            sp.pop(key)
            return sp
        bad_groups = req_spec()
        bad_groups["sections"][0]["groups"] = {"ongoing": "対応中"}
        no_parts = req_spec()
        no_parts["sections"][0]["parts"] = []
        no_stages = copy.deepcopy(self.spec)
        no_stages.pop("stages")
        cases = [(without("group_prefix"), "group_prefix", req_report()), (without("note_prefix"), "note_prefix", req_report()),
                 (without("empty_text"), "empty_text", req_report()), (without("detail_prefix"), "detail_prefix", req_report()),
                 (bad_groups, "groups", req_report()), (no_parts, "parts", req_report()), (no_stages, "stages", self.report)]
        with tempfile.TemporaryDirectory() as d:
            for sp, key, rep in cases:
                with self.subTest(key=key):
                    p = self.run_cli(self.write_json(d, "r.json", rep), "--spec", self.write_json(d, "s.json", sp))
                    self.assertEqual(p.returncode, 2, p.stderr)
                    self.assertEqual(p.stdout, "")
                    self.assertIn("criteria の誤り: " + key, p.stderr)

    def test_R17_empty_groups(self):
        r = req_report()
        r["sections"]["req"] = {"ongoing": [], "done": []}
        self.assertEqual(self.errs(r, req_spec()), [])
        out = self.m.render(r, req_spec())
        self.assertIn("■ 依頼（全 0 件：完了 0／対応中 0）\n\n◇ 対応中\n・なし\n\n◇ 完了\n・なし\n", out)

    def test_initiatives_without_facts(self):
        for text in ("なし", "記録なし（要記入）"):
            with self.subTest(text=text):
                r = load(EXAMPLE)
                r["sections"]["initiatives"] = [text]
                self.assertEqual(self.errs(r, self.spec), [])
                self.assertIn("\n%s%s\n" % (self.spec["bullet_prefix"], text), self.m.render(r, self.spec))
        one = {"name": "A", "stage": "設計", "progress": "途中"}
        for bad in (["設計は途中"], ["なし", one], [one, "記録なし（要記入）"], ["なし", "なし"]):
            with self.subTest(bad=bad):
                r = load(EXAMPLE)
                r["sections"]["initiatives"] = bad
                self.assertTrue(self.has(self.errs(r, self.spec), "initiatives[", "オブジェクトにする"))

    def test_R19_no_initiatives_needs_no_stages(self):
        self.assertEqual(self.m.check_spec(req_spec()), [])
        self.assertEqual(self.errs(req_report(), req_spec()), [])

    def test_R20_item_and_group_errors(self):
        def e(mut):
            r = req_report()
            mut(r["sections"])
            return self.errs(r, req_spec())
        cases = [
            (lambda s: s["req"]["ongoing"][0]["this_week"][0].__setitem__("x", 1), ("未定義のキー",)),
            (lambda s: s["req"]["ongoing"][0]["this_week"][0].__setitem__("details", "x"), ("details",)),
            (lambda s: s.__setitem__("req", []), ("req", "オブジェクト")),
            (lambda s: s["req"].__setitem__("later", []), ("req", "未定義の組")),
            (lambda s: s["req"].pop("ongoing"), ("req.ongoing",)),
            (lambda s: s["req"]["ongoing"][0].__setitem__("title", ""), ("req.ongoing[0].title",)),
        ]
        for mut, frags in cases:
            with self.subTest(frags=frags):
                self.assertTrue(self.has(e(mut), *frags), e(mut))
        r = req_report()
        r["sections"]["req"]["ongoing"][0].pop("notes")
        r["sections"]["req"]["done"][0]["details"] = []
        self.assertEqual(self.errs(r, req_spec()), [])
        r["sections"]["req"]["done"][0].pop("details")
        self.assertEqual(self.errs(r, req_spec()), [])

    def test_R21_initiative_line_length(self):
        spec = dict(self.spec, max_line_chars=20)
        r = copy.deepcopy(self.report)
        for k in ("achieved", "remaining", "external", "next_week"):
            r["sections"][k] = ["短い"]
        r["sections"]["initiatives"] = [{"name": "あ" * 12, "stage": "設計", "progress": "途中"}]
        self.assertEqual(self.errs(r, spec), [])
        r["sections"]["initiatives"] = [{"name": "あ" * 13, "stage": "設計", "progress": "途中"}]
        self.assertTrue(self.has(self.errs(r, spec), "initiatives[0]", "20 文字を超える"))

    def test_R22_impossible_date(self):
        r = copy.deepcopy(self.report)
        r["period"]["start"] = "2026-02-30"
        self.assertTrue(self.errs(r, self.spec))

    def test_R26_output_file_is_utf8_lf(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "o.txt")
            p = self.run_cli(self.write_json(d, "r.json", req_report()), "--spec", self.write_json(d, "s.json", req_spec()), "-o", out)
            self.assertEqual(p.returncode, 0, p.stderr)
            with open(out, "rb") as f:
                raw = f.read()
            self.assertNotIn(b"\r", raw)
            self.assertEqual(raw.decode("utf-8"), R11_EXPECTED)

    def test_R28_shared_script_with_other_repo_shape(self):
        spec = req_spec(max_line_chars=45)
        spec["sections"][0]["parts"] = [{"id": "this_week", "heading": "＜今週＞"}, {"id": "remaining", "heading": "＜残り＞"},
                                        {"id": "next_week", "heading": "＜来週＞"}]
        spec["sections"].append({"id": "ext", "heading": "対外", "kind": "bullets", "required": True})
        r = {"schema": "progress-report/v2", "period": {"start": "2026-01-05", "end": "2026-01-18"},
             "sections": {"req": {"ongoing": [{"title": "X の調査", "this_week": ["ログを読んだ"], "remaining": ["原因の特定"],
                                               "next_week": ["再現を試す"]}], "done": []},
                          "other": ["なし"], "ext": ["なし"]}}
        self.assertEqual(self.errs(r, spec), [])
        self.assertEqual(self.m.render(r, spec), R28_EXPECTED)

    def test_R30_length_limit_on_title_notes_details(self):
        spec = req_spec(max_line_chars=10)
        r = req_report()
        r["sections"]["req"]["ongoing"][0]["this_week"] = ["短い"]
        r["sections"]["req"]["ongoing"][0]["notes"] = ["注"]
        r["sections"]["req"]["ongoing"][0]["title"] = "一二三四五六"
        self.assertEqual(self.errs(r, spec), [])
        r["sections"]["req"]["ongoing"][0]["title"] = "一二三四五六七"
        self.assertTrue(self.has(self.errs(r, spec), "req.ongoing[0].title", "10 文字を超える"))
        r = req_report()
        r["sections"]["req"]["ongoing"][0]["this_week"] = ["短い"]
        r["sections"]["req"]["ongoing"][0]["notes"] = ["一二三四五六七八九十"]
        self.assertTrue(self.has(self.errs(r, spec), "req.ongoing[0].notes[0]", "10 文字を超える"))
        r = req_report()
        r["sections"]["req"]["ongoing"][0]["this_week"] = ["短い"]
        r["sections"]["req"]["done"][0]["details"] = ["一二三四五六七八"]
        self.assertTrue(self.has(self.errs(r, spec), "req.done[0].details[0]", "10 文字を超える"))

    def test_R31_required_false_absent_is_skipped(self):
        spec = copy.deepcopy(self.spec)
        for s in spec["sections"]:
            if s["id"] == "external":
                s["required"] = False
        r = copy.deepcopy(self.report)
        r["sections"].pop("external")
        self.assertEqual(self.errs(r, spec), [])
        self.assertNotIn("■ 対外活動", self.m.render(r, spec))

    def test_R32_spec_base_keys_kind_and_part_id(self):
        no_title = req_spec()
        no_title.pop("title_template")
        bad_kind = req_spec()
        bad_kind["sections"][1]["kind"] = "table"
        bad_part = req_spec()
        bad_part["sections"][0]["parts"][1]["id"] = "notes"
        with tempfile.TemporaryDirectory() as d:
            for sp, key in ((no_title, "title_template"), (bad_kind, "kind"), (bad_part, "parts")):
                with self.subTest(key=key):
                    p = self.run_cli(self.write_json(d, "r.json", req_report()), "--spec", self.write_json(d, "s.json", sp))
                    self.assertEqual(p.returncode, 2, p.stderr)
                    self.assertIn("criteria の誤り: " + key, p.stderr)

    def test_R33_more_checks(self):
        r = copy.deepcopy(self.report)
        r["sections"]["initiatives"][0]["name"] = "a\u200bb"
        self.assertTrue(self.has(self.errs(r, self.spec), "initiatives[0].name", "使えない字 U+200B"))
        sp = req_spec()
        sp["sections"][1]["heading"] = "その他（{stages}）"
        self.assertIn("■ その他（）", self.m.render(req_report(), sp))
        no_phr = copy.deepcopy(self.spec)
        no_phr.pop("progress_phrases")
        self.assertIn("progress_phrases", self.m.check_spec(no_phr))
        for pid in ("title", "details"):
            bad = req_spec()
            bad["sections"][0]["parts"][0]["id"] = pid
            self.assertIn("parts", self.m.check_spec(bad), pid)
        rr = req_report()
        rr["sections"]["req"]["ongoing"][0]["this_week"][0] = {"details": ["x"]}
        self.assertTrue(self.has(self.errs(rr, req_spec()), "this_week[0].text"))

    def test_R33c_more_missing_keys(self):
        for key in ("note_wrap", "initiative_line", "heading_prefix", "bullet_prefix", "sections"):
            with self.subTest(key=key):
                sp = copy.deepcopy(self.spec)
                sp.pop(key)
                self.assertIn(key, self.m.check_spec(sp))

    BAD_CHARS = ("a\u202eb", "a\u200bb", "a\x1bb", "a\tb", "a\u2028b", "\u3164", "a\u115fb", "a\uffa0b", "a\u2800b",
                 "a\ufe0fb", "a\U000e0100b", "a\u00adb", "a\u0301b", "p\u0430y", "\u03b1", "\u03b2版", "\u3097",
                 json.loads('"a\\ud800b"'), "\ufffc", "\u303f", "\U0001d159", "\U00016fe4", "a\u302ab", "a\u2029b", "a\u034fb")

    def test_R29_chars_outside_allow_table(self):
        import unicodedata as ud
        unassigned = next(chr(c) for c in range(0x1F8FF, 0x1F300, -1) if ud.category(chr(c)) == "Cn")
        for bad in self.BAD_CHARS + ("a" + unassigned + "b",):
            with self.subTest(bad=repr(bad)):
                c = next(ch for ch in bad if ch not in "abpy版")
                r = copy.deepcopy(self.report)
                r["sections"]["achieved"][0] = bad
                self.assertTrue(self.has(self.errs(r, self.spec), "achieved[0]", "使えない字 U+%04X" % ord(c)))

    def test_R29b_chars_inside_allow_table(self):
        ok = ["フェーズⅡ", "50µs", "ＡＢＣ", "カと力", "前\u3000後", "㈱", "﨑", "𠮷", "€", "℃", "※注", "→", "①", "〜", "…", "ー", "々",
              "￥", "\U0001F600", "a を *強調*", "@名前 に連絡"]
        r = copy.deepcopy(self.report)
        r["sections"]["achieved"] = ok
        self.assertEqual(self.errs(r, self.spec), [])
        out = self.m.render(r, self.spec)
        self.assertIn("・a を *強調*", out)
        self.assertIn("・@名前 に連絡", out)

    def test_R29c_every_entry(self):
        bad = "a\u200bb"
        for mut, where in [
            (lambda q: q["ongoing"][0].__setitem__("title", bad), "req.ongoing[0].title"),
            (lambda q: q["ongoing"][0].__setitem__("notes", [bad]), "req.ongoing[0].notes[0]"),
            (lambda q: q["done"][0].__setitem__("details", [bad]), "req.done[0].details[0]"),
            (lambda q: q["ongoing"][0]["this_week"][0].__setitem__("details", [bad]), "req.ongoing[0].this_week[0].details[0]"),
        ]:
            with self.subTest(where=where):
                rr = req_report()
                mut(rr["sections"]["req"])
                self.assertTrue(self.has(self.errs(rr, req_spec()), where, "使えない字 U+200B"), where)
        r = copy.deepcopy(self.report)
        r["sections"]["initiatives"][0]["note"] = bad
        self.assertTrue(self.has(self.errs(r, self.spec), "initiatives[0].note", "使えない字 U+200B"))
        r = copy.deepcopy(self.report)
        r["sections"]["achieved"][0] = "a\u200b\u202eb"
        self.assertTrue(self.has(self.errs(r, self.spec), "achieved[0]", "使えない字 U+200B"))

    def test_R36_criteria_chars_and_max_line_chars_type(self):
        z = "\u200b"
        cases = []
        for key in ("title_template", "heading_prefix", "bullet_prefix", "initiative_line"):
            cases.append((key, lambda sp, k=key: sp.__setitem__(k, sp[k] + z)))
        cases.append(("note_wrap[0]", lambda sp: sp["note_wrap"].__setitem__(0, sp["note_wrap"][0] + z)))
        cases.append(("stages[0]", lambda sp: sp["stages"].__setitem__(0, sp["stages"][0] + z)))
        k0 = next(iter(self.spec["progress_phrases"]))
        cases.append(("progress_phrases." + k0, lambda sp: sp["progress_phrases"].__setitem__(k0, sp["progress_phrases"][k0] + z)))
        cases.append(("sections[0].heading", lambda sp: sp["sections"][0].__setitem__("heading", "a" + z)))
        cases.append(("sections[0]（鍵）", lambda sp: sp["sections"][0].__setitem__("x" + z, 1)))
        for where, mut in cases:
            with self.subTest(where=where):
                sp = copy.deepcopy(self.spec)
                mut(sp)
                self.assertIn("文字（%s の U+200B）" % where, self.m.check_spec(sp))
        for key in ("detail_prefix", "note_prefix", "group_prefix", "empty_text"):
            with self.subTest(where=key):
                sp = req_spec()
                sp[key] = sp[key] + z
                self.assertIn("文字（%s の U+200B）" % key, self.m.check_spec(sp))
        for where, mut in (("sections[0].groups.ongoing", lambda sp: sp["sections"][0]["groups"].__setitem__("ongoing", "a" + z)),
                           ("sections[0].parts[0].heading", lambda sp: sp["sections"][0]["parts"][0].__setitem__("heading", "a" + z))):
            with self.subTest(where=where):
                sp = req_spec()
                mut(sp)
                self.assertIn("文字（%s の U+200B）" % where, self.m.check_spec(sp))
        for v in ("45", 0, True, -1):
            with self.subTest(v=v):
                self.assertIn("max_line_chars", self.m.check_spec(req_spec(max_line_chars=v)))
        self.assertEqual(self.m.check_spec(req_spec(max_line_chars=45)), [])
        a = copy.deepcopy(self.spec)
        a["sections"][0]["heading"] = "a\u202eb"
        with tempfile.TemporaryDirectory() as d:
            p = self.run_cli(self.write_json(d, "r.json", self.report), "--spec", self.write_json(d, "s.json", a))
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertIn("criteria の誤り: 文字（sections[0].heading の U+202E）", p.stderr)

    def test_R36c_part_without_heading(self):
        sp = req_spec()
        sp["sections"][0]["parts"][0] = {"id": "x"}
        self.assertIn("parts", self.m.check_spec(sp))

    def test_R36d_headings_not_counted_in_line_limit(self):
        sp = req_spec(max_line_chars=5, title_template="【とても長い題 {start_md}〜{end_md}】")
        sp["sections"][1]["heading"] = "とても長い章の見出し"
        sp["sections"][0]["groups"] = {"ongoing": "とても長い対応中の組", "done": "とても長い完了の組"}
        sp["sections"][0]["parts"] = [{"id": "this_week", "heading": "＜とても長い今週＞"}, {"id": "next_week", "heading": "＜とても長い来週＞"}]
        sp["sections"][0]["heading"] = "依頼（全 {total} 件のとても長い見出し）"
        r = req_report()
        q = r["sections"]["req"]
        q["ongoing"][0] = {"title": "A", "this_week": ["短"], "next_week": ["短"]}
        q["done"][0] = {"title": "B"}
        r["sections"]["other"] = ["短"]
        self.assertEqual(self.errs(r, sp), [])

    def test_R29d_period_reads_ascii_digits_only(self):
        for start in ("\u0662\u0660\u0662\u0666-01-05", "2026-01-05\n"):
            with self.subTest(start=repr(start)):
                self.assertIsNone(self.m.ISO.fullmatch(start))
                self.assertIsNone(self.m._parse_date(start))
                r = copy.deepcopy(self.report)
                r["period"]["start"] = start
                self.assertTrue(self.has(self.errs(r, self.spec), "period"))
        self.assertIsNotNone(self.m._parse_date("2026-01-05"))

    def test_R36b_criteria_not_object(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.run_cli(self.write_json(d, "r.json", self.report), "--spec", self.write_json(d, "s.json", []))
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertIn("criteria の誤り: object（criteria は JSON の object にする）", p.stderr)

    def test_R36_description_fields_are_checked(self):
        sp = copy.deepcopy(self.spec)
        sp["writing_rules"][0]["rule"] = "a\u200bb"
        self.assertIn("文字（writing_rules[0].rule の U+200B）", self.m.check_spec(sp))

    def test_R36e_check_spec_reports_all_in_order(self):
        sp = copy.deepcopy(self.spec)
        del sp["title_template"]
        sp["sections"].append({"id": "t", "heading": "表", "kind": "table"})
        sp["max_line_chars"] = 0
        self.assertEqual(self.m.check_spec(sp), ["title_template", "kind", "max_line_chars"])

    # ---------- 2.4.0: criteria の型と置き場所の印・終了コード 3 ----------
    def detail_spec(self):
        return dict(copy.deepcopy(self.spec), detail_prefix="　- ")

    def test_R38_spec_errors_name_the_field_and_reason(self):
        s, q = self.spec, req_spec()
        text = "（文字列にする）"
        title = "使えるのは {start}・{end}・{start_md}・{end_md}"
        cases = [
            (s, lambda x: x.__setitem__("title_template", 5), "title_template" + text),
            (s, lambda x: x.__setitem__("heading_prefix", None), "heading_prefix" + text),
            (s, lambda x: x.__setitem__("bullet_prefix", []), "bullet_prefix" + text),
            (s, lambda x: x.__setitem__("initiative_line", {}), "initiative_line" + text),
            (s, lambda x: x.__setitem__("data_schema", 1), "data_schema" + text),
            (s, lambda x: x.__setitem__("note_prefix", 1), "note_prefix" + text),  # 使わない kind の欄も、書いてあれば見る
            (q, lambda x: x.__setitem__("group_prefix", 1), "group_prefix" + text),
            (q, lambda x: x.__setitem__("empty_text", 1), "empty_text" + text),
            (q, lambda x: x.__setitem__("detail_prefix", 1), "detail_prefix" + text),
            (s, lambda x: x.__setitem__("sections", []), "sections（object の 1 件以上の配列にする）"),
            (s, lambda x: x.__setitem__("sections", {}), "sections（object の 1 件以上の配列にする）"),
            (s, lambda x: x["sections"].append("x"), "sections（object の 1 件以上の配列にする）"),
            (s, lambda x: x["sections"][1].pop("id"), "sections[1].id" + text),
            (s, lambda x: x["sections"][1].__setitem__("id", ["a"]), "sections[1].id" + text),
            (s, lambda x: x["sections"][0].pop("heading"), "sections[0].heading" + text),
            (s, lambda x: x["sections"][0].__setitem__("heading", 5), "sections[0].heading" + text),
            (s, lambda x: x["sections"][3].__setitem__("id", "achieved"), "sections[3].id（前の章と同じ）"),
            (q, lambda x: x["sections"][0]["groups"].__setitem__("done", 1), "groups"),
            (q, lambda x: x["sections"][0]["groups"].__setitem__("ongoing", None), "groups"),
            (q, lambda x: x["sections"][0]["parts"][0].__setitem__("id", ["a"]), "parts"),
            (q, lambda x: x["sections"][0]["parts"][0].__setitem__("heading", 1), "parts"),
            (s, lambda x: x.__setitem__("stages", "設計"), "stages（文字列の配列にする）"),
            (s, lambda x: x.__setitem__("stages", ["設計", 1]), "stages（文字列の配列にする）"),
            (s, lambda x: x.__setitem__("progress_phrases", ["途中"]), "progress_phrases（値が文字列の object にする）"),
            (s, lambda x: x["progress_phrases"].__setitem__("途中", 1), "progress_phrases（値が文字列の object にする）"),
            (s, lambda x: x.__setitem__("note_wrap", ["（"]), "note_wrap（文字列 2 つの配列にする）"),
            (s, lambda x: x.__setitem__("note_wrap", ["（", "）", ""]), "note_wrap（文字列 2 つの配列にする）"),
            (s, lambda x: x.__setitem__("note_wrap", ["（", 1]), "note_wrap（文字列 2 つの配列にする）"),
            (s, lambda x: x.__setitem__("note_wrap", "（）"), "note_wrap（文字列 2 つの配列にする）"),
            (q, lambda x: x["sections"][0].__setitem__("heading", "全 {totl} 件"),
             "sections[0].heading（使えない置き場所の印 {totl}。使えるのは {total}・{done}・{ongoing}）"),
            (s, lambda x: x["sections"][0].__setitem__("heading", "{total}"),
             "sections[0].heading（使えない置き場所の印 {total}。使えるのは {stages}）"),
            (s, lambda x: x.__setitem__("initiative_line", "{name}{note[0]}"),
             "initiative_line（使えない置き場所の印 {note[0]}。使えるのは {name}・{phrase}・{note}）"),
            (s, lambda x: x["progress_phrases"].__setitem__("途中", "{stge}の途中"),
             "progress_phrases.途中（使えない置き場所の印 {stge}。使えるのは {stage}）"),
        ]
        for mark in ("{0}", "{}", "{start.x}", "{start!r}", "{start:9}"):
            cases.append((s, lambda x, m=mark: x.__setitem__("title_template", "a" + m + "{x}"),
                          "title_template（使えない置き場所の印 %s。%s）" % (mark, title)))
        for mark in ("{", "}"):
            cases.append((s, lambda x, m=mark: x.__setitem__("title_template", "a" + m),
                          "title_template（置き場所の印の括弧が対になっていない）"))
        for base, mutate, want in cases:
            with self.subTest(want=want):
                sp = copy.deepcopy(base)
                mutate(sp)
                self.assertEqual(self.m.check_spec(sp), [want])
        # 今ある規則 B（URL の scheme の形）にも当たる値は 2 件になる
        sp = dict(self.spec, title_template="{start:>9}")
        self.assertEqual(self.m.check_spec(sp), ["記法（title_template）", "title_template（使えない置き場所の印 {start:>9}。%s）" % title])

    def test_R38b_cli_prints_reason_once_and_no_traceback(self):
        new, old, grp = copy.deepcopy(self.spec), copy.deepcopy(self.spec), req_spec()
        new["note_wrap"] = ["（"]
        old["max_line_chars"] = 0
        grp["sections"][0]["groups"]["done"] = 1
        with tempfile.TemporaryDirectory() as d:
            rep = self.write_json(d, "r.json", self.report)
            for sp, want in ((new, "criteria の誤り: note_wrap（文字列 2 つの配列にする）\n"),
                             (old, "criteria の誤り: max_line_chars（正の整数にする）\n"),
                             (grp, "criteria の誤り: groups（requests の章の groups は ongoing と done の 2 つの鍵に文字列の値を持つ object）\n")):
                with self.subTest(want=want):
                    p = self.run_cli(rep, "--spec", self.write_json(d, "s.json", sp))
                    self.assertEqual((p.returncode, p.stdout, p.stderr), (2, "", want))

    def test_R39_accepted_criteria_never_raise(self):
        """criteria の欄を 1 つずつ崩す総当たり: check_spec が止めるか、通ったら validate も render も例外を出さない。"""
        rep = copy.deepcopy(self.report)
        rep["sections"]["initiatives"] += [{"name": "A", "stage": "設計", "progress": "途中"}]  # 1 字の名前・note 無し
        rep["sections"]["initiatives"] += [{"name": "B", "stage": "設計", "progress": p} for p in self.spec["progress_phrases"]]
        det = copy.deepcopy(rep)
        det["sections"]["achieved"][0] = {"text": "a", "details": ["b"]}
        drop, skip = object(), {"writing_rules", "guidance", "origin", "placement", "example_note", "version", "schema"}
        values = [drop, None, 5, "", [], {}, "{", "{note[0]}", "{name[4]}", "{start:>9}", "{x}"]

        def paths(v, at=()):
            if at:
                yield at
            for k in (v if isinstance(v, dict) else range(len(v)) if isinstance(v, list) else ()):
                if k not in skip:
                    yield from paths(v[k], at + (k,))
        rendered = {}
        for name, base, data in (("既定", self.spec, rep), ("requests", req_spec(), req_report()), ("detail", self.detail_spec(), det)):
            base = {k: v for k, v in base.items() if k not in skip}  # render が使わない説明の欄は、試験を軽くするため外す
            self.assertEqual(self.m.validate(data, base), [])
            for path in paths(base):
                for v in values:
                    sp = copy.deepcopy(base)
                    at = sp
                    for k in path[:-1]:
                        at = at[k]
                    if v is drop:
                        del at[path[-1]]
                    else:
                        at[path[-1]] = copy.deepcopy(v)
                    with self.subTest(base=name, path=path, value="drop" if v is drop else v):
                        if self.m.check_spec(sp):
                            continue
                        if not self.m.validate(data, sp):
                            self.m.render(data, sp)
                            rendered[name] = rendered.get(name, 0) + 1
        self.assertEqual(set(rendered), {"既定", "requests", "detail"})  # 3 組とも render まで届いた物がある

    def test_R40_valid_criteria_have_no_errors(self):
        braces = dict(self.spec, title_template="{{今週}} {start}")  # 字としての括弧
        for name, sp in (("既定", self.spec), ("requests", req_spec()), ("detail", self.detail_spec()), ("括弧", braces)):
            with self.subTest(name=name):
                self.assertEqual(self.m.check_spec(sp), [])

    def test_R41_non_string_progress_is_a_data_error(self):
        for v in ([], {}, 5):
            with self.subTest(v=v):
                r = copy.deepcopy(self.report)
                r["sections"]["initiatives"][0]["progress"] = v
                self.assertEqual(self.errs(r, self.spec), ["initiatives[0].progress は 未着手・途中・ほぼ完了・完了・完走せず のいずれか"])

    def test_R42_unexpected_exception_exits_3(self):
        err, out = io.StringIO(), io.StringIO()
        with mock.patch.object(self.m, "render", side_effect=RuntimeError("C:/secret/path")), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            rc = self.m.main([EXAMPLE])
        self.assertEqual((rc, out.getvalue(), err.getvalue()), (3, "", "想定外の例外: RuntimeError\n"))

    def test_R43_output_path_error_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.run_cli(EXAMPLE, "-o", os.path.join(d, "none\u0430", "out.txt"))
        self.assertEqual((p.returncode, p.stdout), (2, ""), p.stderr)
        self.assertTrue(p.stderr.startswith("書き込めない: "), p.stderr)
        self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
        self.assertNotIn("\u0430", p.stderr)  # 通す字の表の外の字は _safe で U+XXXX にする
        self.assertIn("U+0430", p.stderr)

    def test_R44_oversized_or_too_deep_input_exits_2(self):
        limit = 5 * 1024 * 1024
        with tempfile.TemporaryDirectory() as d:
            def padded(name, src, size):
                with open(src, "rb") as f:
                    raw = f.read()
                p = os.path.join(d, name)
                with open(p, "wb") as f:
                    f.write(raw + b" " * (size - len(raw)))
                return p
            deep = os.path.join(d, "deep.json")
            with open(deep, "w", encoding="utf-8") as f:
                f.write("[" * 200000 + "]" * 200000)
            bad_utf8, broken = os.path.join(d, "utf8.json"), os.path.join(d, "broken.json")
            with open(bad_utf8, "wb") as f:
                f.write(b'{"a": "\xff"}')
            with open(broken, "wb") as f:
                f.write(b'{"a": ')
            ok = self.run_cli(padded("ok.json", EXAMPLE, limit), "--spec", padded("okspec.json", SPEC, limit))
            self.assertEqual((ok.returncode, ok.stdout), (0, GOLDEN), ok.stderr)
            for name, args in (("data", [padded("big.json", EXAMPLE, limit + 1)]),
                               ("criteria", [EXAMPLE, "--spec", padded("bigspec.json", SPEC, limit + 1)]),
                               ("deep", [deep]), ("deep criteria", [EXAMPLE, "--spec", deep]),
                               ("utf8", [bad_utf8]), ("broken", [broken]), ("missing", [os.path.join(d, "\u0430.json")])):
                with self.subTest(name=name):
                    p = self.run_cli(*args)
                    self.assertEqual((p.returncode, p.stdout), (2, ""), p.stderr[-300:])
                    self.assertTrue(p.stderr.startswith("読み込めない: "), p.stderr[-300:])
                    self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr[-300:])
                    if name == "missing":
                        self.assertNotIn("\u0430", p.stderr)
                        self.assertIn("U+0430", p.stderr)

    def test_R45_unknown_initiative_key_is_a_data_error(self):
        r = copy.deepcopy(self.report)
        r["sections"]["initiatives"][0]["notes"] = "note の書き間違い"
        self.assertEqual(self.errs(r, self.spec), ["initiatives[0]: 未定義のキー notes"])

    def ach(self, text):
        r = copy.deepcopy(self.report)
        r["sections"]["achieved"][0] = text
        return self.errs(r, self.spec)

    def test_R37_rule_a_forms(self):
        for text, form in [('<a href="javascript: alert(1)">x</a>', "<a"), ("<img src=x onerror=alert(1)>", "<i"),
                           ("</x>", "</"), ("<!-- x -->", "<!"), ("<?x", "<?"),
                           ("[x]: < javascript: alert(1)>", "]:"), ("[x](https://a.example)", "]("),
                           ("javascript&#58;x", "&#"), ("&#106;avascript:x", "&#"), ("&colon;", "&colon;"), ("&frac12;", "&frac12;"),
                           ("a\\b", "\\"), ("java\\script:x", "\\")]:
            with self.subTest(text=text):
                e = self.ach(text)
                self.assertEqual(len(e), 1, e)
                self.assertIn("achieved[0]", e[0])
                self.assertIn("記法でリンクを作る形 %s を含む" % form, e[0])

    def test_R37_rule_b_schemes(self):
        for text, scheme in [("javascript:x", "javascript"), ("JavaScript:x", "JavaScript"), ("vbscript:x", "vbscript"),
                             ("data:text/html,x", "data"), ("file:///c/x", "file"), ("search-ms:x", "search-ms"),
                             ("ms-msdt:x", "ms-msdt"), ("xmpp:a@b", "xmpp"), ("Note:see", "Note"),
                             ("xjavascript:a", "xjavascript"), ("テストjavascript:a", "javascript"),
                             ("x=javascript:a", "javascript"), ("テスト-javascript:a", "javascript"), ("_file:x", "file"),
                             ("/wiki/Help:Contents", "Help"), ("javascript:https://x%0aa", "javascript"),
                             ("javascript:http://x alert(1)", "javascript"), ("javascript:mailto:x", "javascript"),
                             ("data:https://x", "data"), ("https://a\u3000javascript:x", "javascript"),
                             ("xhttps://a", "xhttps"), ("web+https://a", "web+https"), ("a.https://x", "a.https"),
                             ("x-https://a", "x-https"), ('https://a"javascript:x', "javascript"),
                             ("https://a>javascript:x", "javascript"), ("https://a、javascript:x", "javascript"),
                             ("https://a|javascript:x", "javascript"), ("https://a)javascript:x", "javascript"),
                             ("https://a`javascript:x", "javascript")]:
            with self.subTest(text=text):
                e = self.ach(text)
                self.assertEqual(len(e), 1, e)
                self.assertIn("使えない URL の scheme %s: を含む" % scheme, e[0])
        for text, msg in (("https:x", "URL https: の後に `//` を付けて書く"),
                          ("テスト-https://a", "URL https: の前に空白を置く"),
                          ("1.https://example.com", "URL https: の前に空白を置く"),
                          ("資料-mailto:a@example.com", "URL mailto: の前に空白を置く")):
            with self.subTest(text=text):
                e = self.ach(text)
                self.assertEqual(len(e), 1, e)
                self.assertIn(msg, e[0])
                self.assertNotIn("使えない", e[0])

    def test_R37_passes(self):
        for text in ("Data: 移行済み", "https://example.com/x", "HTTPS://x", "mailto:a@example.com", "10:30",
                     "%6Aavascript:x", "x < 5", "a & b", "ｊａｖａｓｃｒｉｐｔ：x", "CR-187：題名", "1javascript:a",
                     "localhost:3000", "https://example.com:8080/x", "https://u:p@h/wiki/Help:Contents?t=a:b",
                     "https://en.example.org/wiki/X_(y)"):
            with self.subTest(text=text):
                self.assertEqual(self.ach(text), [])

    def test_R37_every_entry(self):
        for bad in ("javascript:x", "<a href=x>"):
            for mut, where in [
                (lambda q, b=bad: q["ongoing"][0].__setitem__("title", b), "req.ongoing[0].title"),
                (lambda q, b=bad: q["ongoing"][0].__setitem__("notes", [b]), "req.ongoing[0].notes[0]"),
                (lambda q, b=bad: q["done"][0].__setitem__("details", [b]), "req.done[0].details[0]"),
                (lambda q, b=bad: q["ongoing"][0]["this_week"][0].__setitem__("details", [b]), "req.ongoing[0].this_week[0].details[0]"),
            ]:
                with self.subTest(bad=bad, where=where):
                    rr = req_report()
                    mut(rr["sections"]["req"])
                    e = self.errs(rr, req_spec())
                    self.assertTrue(self.has(e, where), e)
            for key in ("name", "note"):
                with self.subTest(bad=bad, key=key):
                    r = copy.deepcopy(self.report)
                    r["sections"]["initiatives"][0][key] = bad
                    self.assertTrue(self.has(self.errs(r, self.spec), "initiatives[0].%s" % key))

    def test_R37_criteria(self):
        for where, mut in (("sections[0].heading", lambda sp: sp["sections"][0].__setitem__("heading", "[x](https://a.example)")),
                           ("sections[0].heading", lambda sp: sp["sections"][0].__setitem__("heading", "javascript:x")),
                           ("writing_rules[0].rule", lambda sp: sp["writing_rules"][0].__setitem__("rule", "Note:see"))):
            with self.subTest(where=where):
                sp = copy.deepcopy(self.spec)
                mut(sp)
                self.assertIn("記法（%s）" % where, self.m.check_spec(sp))
        a = copy.deepcopy(self.spec)
        a["sections"][0]["heading"] = "javascript:x"
        with tempfile.TemporaryDirectory() as d:
            p = self.run_cli(self.write_json(d, "r.json", self.report), "--spec", self.write_json(d, "s.json", a))
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertIn("criteria の誤り: 記法（sections[0].heading）", p.stderr)

    def test_R37_output_lines(self):
        r = copy.deepcopy(self.report)
        r["sections"]["initiatives"][0]["name"] = "[x]"
        self.assertEqual(self.errs(r, self.spec), [])
        text = self.m.render(r, self.spec)
        n = next(i for i, l in enumerate(text.split("\n"), 1) if "[x]:" in l)
        self.assertEqual(self.m.check_output(text), ["出力の %d 行目: 記法でリンクを作る形 ]: を含む" % n])
        self.assertEqual(self.m.check_output(self.m.render(self.report, self.spec)), [])
        with tempfile.TemporaryDirectory() as d:
            p = self.run_cli(self.write_json(d, "r.json", r))
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertEqual(p.stdout, "")
            self.assertIn("出力の %d 行目: 記法でリンクを作る形 ]: を含む" % n, p.stderr)
        with tempfile.TemporaryDirectory() as d:
            r2 = copy.deepcopy(self.report)
            r2["sections"]["achieved"][0] = "javascript:x"
            p = self.run_cli(self.write_json(d, "r.json", r2))
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertNotIn("出力の", p.stderr)


    def test_R36f_terminal_safe_messages(self):
        r = copy.deepcopy(self.report)
        r["sections"]["\u001b]8;;file:///c/x\u001b\\x\u202e"] = ["a"]
        with tempfile.TemporaryDirectory() as d:
            p = self.run_cli(self.write_json(d, "r.json", r))
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertNotIn("\u001b", p.stderr)
            self.assertNotIn("\u202e", p.stderr)
            self.assertIn("U+001B", p.stderr)
            self.assertIn("U+202E", p.stderr)
        sp = copy.deepcopy(self.spec)
        sp["x\u202ey"] = "javascript:x"
        errs = self.m.check_spec(sp)
        self.assertFalse(any("\u202e" in e for e in errs), errs)
        self.assertTrue(any(e.startswith("記法") and "（鍵）" in e for e in errs), errs)
        sp = copy.deepcopy(self.spec)
        sp["sections"][0]["kind"] = ["a"]
        self.assertIn("kind", self.m.check_spec(sp))
        with tempfile.TemporaryDirectory() as d:
            p = self.run_cli(self.write_json(d, "r.json", self.report), "--spec", self.write_json(d, "s.json", sp))
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertNotIn("Traceback", p.stderr)


    def test_R36g_newline_in_key_is_not_a_new_line(self):
        r = copy.deepcopy(self.report)
        r["sections"]["x\n形式に合わない: 偽"] = ["a"]
        with tempfile.TemporaryDirectory() as d:
            p = self.run_cli(self.write_json(d, "r.json", r))
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertNotIn("\n形式に合わない: 偽", p.stderr)
            self.assertIn("U+000A", p.stderr)
        self.assertEqual(self.m._safe("a\nb"), "aU+000Ab")


if __name__ == "__main__":
    unittest.main()
