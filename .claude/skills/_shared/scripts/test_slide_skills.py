"""slide-composition-planner / slide-clarity-review 周りの単体テスト（stdlib の unittest）。

対象: slide_checks.py / validate_slide_data.py / append_review_record.py の検査（_shared/scripts）、
      extract_deck.py / check_deck.py / gate.py / finalize_review.py / render_deck.py（slide-clarity-review/scripts）、
      check_ja_slide.py（slide-japanese-review/scripts）。
fixture は全てテスト内で生成する（実データの practice id・閾値には依存しない: id は fx- 接頭辞）。
実行: python -m unittest .claude/skills/_shared/scripts/test_slide_skills.py -v
依存: python-pptx（fixture の生成に必要。extract_deck 自体は標準ライブラリのみ）。
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.abspath(os.path.join(HERE, "..", ".."))  # .claude/skills
REVIEW_SCRIPTS = os.path.join(SKILLS, "slide-clarity-review", "scripts")
for _p in (HERE, REVIEW_SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

VALIDATE = os.path.join(HERE, "validate_slide_data.py")
EXTRACT = os.path.join(REVIEW_SCRIPTS, "extract_deck.py")
CHECK = os.path.join(REVIEW_SCRIPTS, "check_deck.py")


def run(script, *args):
    # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
    p = subprocess.run([sys.executable, "-S", script, *args], capture_output=True, text=True, encoding="utf-8")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def write_json(directory, name, obj):
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    return path


# ---------------------------------------------------------------- fixtures: practices
def source(sid="s1", verification="fetched", **kw):
    d = {"id": sid, "title": "Source " + sid, "url": "https://example.com/" + sid, "kind": "article",
         "authors": ["A. Author"], "organization": "Example Org", "year": 2020,
         "verification": verification, "retrieved_on": "2026-10-01", "max_age_days": 365}
    d.update(kw)
    return d


def practice(pid="fx-p1", severity="should", method="llm", sid="s1", quote="a sufficiently long quote text", **kw):
    check = {"method": method, "how": "how to check"}
    d = {"id": pid, "category": "text", "title": "Title " + pid, "rule": "A rule without numbers",
         "rationale": "because", "severity": severity, "check": check,
         "evidence": [{"source_id": sid, "locator": "section 1", "quote": quote}], "adaptation": "none"}
    d.update(kw)
    return d


def auto(pid, scope, metric, op, threshold=None, severity="should", **kw):
    chk = {"method": "auto", "how": "h", "scope": scope, "metric": metric, "op": op}
    if threshold is not None:
        chk["threshold"] = threshold
        chk["threshold_origin"] = "adaptation"
    return practice(pid, severity=severity, check=chk, **kw)


def to_catalog(row, moved, names, **top):
    """fixture の短い書き方（検査・採点が使う形）を、カタログの file の形に直す。無い欄は無いまま写す。"""
    row = dict(row)
    ext = {key: row.pop(key) for key in moved if key in row}
    return {**{names.get(key, key): value for key, value in row.items()}, **top, "ext": ext}


def practices_doc(practices=None, sources=None):
    out = []
    for p in practices or [practice()]:
        q = to_catalog(p, ("category", "severity", "check", "applies_when", "numeric_in_rule_ok"), {"rule": "statement"},
                       normativity=p["severity"])
        if "how" in p["check"]:
            q["check"] = p["check"]["how"]
            q["ext"]["check"] = {key: value for key, value in p["check"].items() if key != "how"}
        out.append(q)
    return {"schema": "best-practice-catalog/v1", "domain": "presentation", "title": "fx", "practices": out,
            "sources": [to_catalog(s, ("kind", "year", "verification"), {"organization": "publisher"},
                                   authority="article", read_status="verbatim", license="CC0")
                        for s in sources or [source()]]}


def fx_deck_practices():
    """deck-spec 検査用の fx practices 一式。"""
    return [
        auto("fx-points-limit", "deck-spec", "points_count", "max", 5),
        auto("fx-closing", "deck-spec", "closing_present", "required"),
        auto("fx-content-source", "deck-spec", "content_source_present", "required",
             applies_when={"evidence_type_not_in": ["opinion", "proposal"]}),
        auto("fx-title-nonempty", "deck-spec", "action_title_chars", "min", 1),
        auto("fx-assertion-title-length", "deck-spec", "action_title_chars", "max", 40),
        auto("fx-focal", "deck-spec", "focal_element_present", "required",
             applies_when={"role_in": ["content"]}),
        auto("fx-raw-color", "deck-spec", "raw_color_absent", "required"),
    ]


def good_slide(no, role="content", **kw):
    d = {"no": no, "role": role, "action_title": "Sales grew twenty percent", "key_message": "m",
         "evidence_type": "chart", "points": ["a", "b"], "layout_hint": "content-1col",
         "content_source": "https://example.com/data", "focal_element": "figure",
         "emphasis_role": "neutral", "text_size_class": "body"}
    d.update(kw)
    return d


def good_spec():
    return {"audience": "managers", "goal": "decide", "key_message": "Adopt it", "storyline": "problem-solution",
            "slides": [good_slide(1, "title", focal_element="title", evidence_type="opinion", content_source=None),
                       good_slide(2), good_slide(3),
                       good_slide(4, "closing", evidence_type="proposal", content_source=None, focal_element="title")]}


# ---------------------------------------------------------------- fixtures: pptx
def build_pptx(path, kind):
    from pptx import Presentation
    from pptx.util import Inches, Pt
    prs = Presentation()
    blank = prs.slide_layouts[6]
    title_only = prs.slide_layouts[5]

    def tb(slide, text, size=None, left=1, top=1):
        box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(6), Inches(2))
        tf = box.text_frame
        tf.text = text
        if size:
            for r in tf.paragraphs[0].runs:
                r.font.size = Pt(size)
        return box

    if kind == "dense":          # slide1: ok / slide2: タイトル無し・300 文字・12pt
        s1 = prs.slides.add_slide(title_only)
        s1.shapes.title.text = "Good title"
        tb(s1, "short body", 20)
        s2 = prs.slides.add_slide(blank)
        tb(s2, "あ" * 300, 12)
    elif kind == "good":
        s1 = prs.slides.add_slide(title_only)
        s1.shapes.title.text = "Good title"
        tb(s1, "short body", 20)
    elif kind == "inherited":
        s1 = prs.slides.add_slide(blank)
        tb(s1, "no explicit size")
    elif kind == "counts":       # 段落 4（空 1）・画像 2（うち 1 はグループ内）・ノート
        from PIL import Image
        png = path + ".png"
        Image.new("RGB", (4, 4), (10, 20, 30)).save(png)
        s1 = prs.slides.add_slide(blank)
        box = tb(s1, "a", 18)
        for t in ("b", "", "c"):
            box.text_frame.add_paragraph().text = t
        s1.shapes.add_picture(png, Inches(1), Inches(4))
        grp = s1.shapes.add_group_shape()
        grp.shapes.add_picture(png, Inches(3), Inches(4))
        s1.notes_slide.notes_text_frame.text = "note"
        s2 = prs.slides.add_slide(blank)
        tb(s2, "x", 18)
    elif kind == "table_group":  # 表セル + グループ内テキスト
        s1 = prs.slides.add_slide(blank)
        tbl = s1.shapes.add_table(2, 2, Inches(1), Inches(1), Inches(4), Inches(2)).table
        for i, t in enumerate(("aa", "bb", "cc", "dd")):
            tbl.cell(i // 2, i % 2).text = t
        grp = s1.shapes.add_group_shape()
        gb = grp.shapes.add_textbox(Inches(1), Inches(4), Inches(3), Inches(1))
        gb.text_frame.text = "group text"
    elif kind in ("contrast_bad", "contrast_good", "colors_many", "edges", "theme_color", "bg_fill"):
        from pptx.dml.color import RGBColor
        from pptx.enum.dml import MSO_THEME_COLOR
        s1 = prs.slides.add_slide(blank)

        def colored(text, left, top, fill=None, color=None, theme=False):
            box = tb(s1, text, 18, left=left, top=top)
            if fill:
                box.fill.solid()
                box.fill.fore_color.rgb = RGBColor(*fill)
            run = box.text_frame.paragraphs[0].runs[0]
            if theme:
                run.font.color.theme_color = MSO_THEME_COLOR.ACCENT_1
            elif color:
                run.font.color.rgb = RGBColor(*color)
            return box

        if kind == "contrast_bad":      # 暗い地に暗い文字（比 ≈1.0）
            colored("dark on dark", 1, 1, fill=(31, 41, 55), color=(30, 40, 50))
        elif kind == "contrast_good":   # 暗い地に白（比 ≈14.7）
            colored("white on dark", 1, 1, fill=(31, 41, 55), color=(255, 255, 255))
        elif kind == "colors_many":     # 明示色 6 種（文字色 3 + 塗り 3）
            for i, c in enumerate([(10, 20, 30), (200, 30, 30), (30, 200, 30)]):
                colored("c%d" % i, 1, 1 + i, fill=(240 - i * 5, 240, 240), color=c)
        elif kind == "edges":           # 左端 5 種（1.0 / 1.3 / 2.0 / 2.7 / 3.4 インチ）
            for i, left in enumerate((1.0, 1.3, 2.0, 2.7, 3.4)):
                tb(s1, "e%d" % i, 18, left=left, top=1 + i)
        elif kind == "theme_color":
            colored("theme colored", 1, 1, theme=True)
        elif kind == "bg_fill":         # スライド背景を明示（濃色）+ 薄い文字（比が低い）
            s1.background.fill.solid()
            s1.background.fill.fore_color.rgb = RGBColor(20, 20, 20)
            colored("light on bg", 1, 1, color=(30, 30, 30))
    prs.save(path)


# ================================================================ validate practices (T01-T17)
class ValidatePractices(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def v(self, doc, *extra):
        path = write_json(self.d, "p.json", doc)
        return run(VALIDATE, "practices", path, *extra)

    def test_T01_valid(self):
        code, out = self.v(practices_doc())
        self.assertEqual(code, 0, out)

    def test_T02_evidence_missing(self):
        p = practice()
        p["evidence"] = []
        code, out = self.v(practices_doc([p]))
        self.assertEqual(code, 1)
        self.assertIn("fx-p1: evidence missing", out)

    def test_T03_url_missing(self):
        s = source()
        del s["url"]
        code, out = self.v(practices_doc(sources=[s]))
        self.assertEqual(code, 1)
        self.assertIn("s1: url missing", out)

    def test_T04_unknown_source(self):
        code, out = self.v(practices_doc([practice(sid="nope")]))
        self.assertEqual(code, 1)
        self.assertIn("unknown source_id", out)

    def test_T05_must_requires_fetched(self):
        doc = practices_doc([practice(severity="must", sid="s2")], [source("s1"), source("s2", "secondary")])
        code, out = self.v(doc)
        self.assertEqual(code, 1)
        self.assertIn("must requires fetched evidence", out)

    def test_T06_threshold_origin_missing(self):
        p = auto("fx-a", "deck", "body_chars", "max", 10)
        del p["check"]["threshold_origin"]
        code, out = self.v(practices_doc([p]))
        self.assertEqual(code, 1)
        self.assertIn("threshold_origin missing", out)

    def test_T07_stale_warning(self):
        code, out = self.v(practices_doc(), "--today", "2030-01-01")
        self.assertEqual(code, 0, out)
        self.assertIn("stale source", out)

    def test_stale_source_warning_starts_the_day_after_expiry(self):
        for today, warned in (("2027-10-01", False), ("2027-10-02", True)):  # 2026-10-01 + 365 日の当日と翌日
            with self.subTest(today):
                code, out = self.v(practices_doc(), "--today", today)
                self.assertEqual(code, 0, out)
                self.assertEqual("stale source" in out, warned, out)

    def test_source_without_retrieved_on_is_missing(self):
        s = source(checked_on="2026-10-01")
        del s["retrieved_on"]
        code, out = self.v(practices_doc(sources=[s]))
        self.assertEqual(code, 1)
        self.assertIn("s1: retrieved_on missing", out)

    def test_T08_locator_quote_empty(self):
        p = practice()
        p["evidence"][0]["locator"] = ""
        code, out = self.v(practices_doc([p]))
        self.assertEqual(code, 1)
        self.assertIn("locator empty", out)
        p = practice()
        p["evidence"][0]["quote"] = ""
        code, out = self.v(practices_doc([p]))
        self.assertEqual(code, 1)
        self.assertIn("quote empty", out)

    def test_T09_numeric_in_rule(self):
        p = practice(rule="Keep text under 200 文字 per slide")
        code, out = self.v(practices_doc([p]))
        self.assertEqual(code, 1)
        self.assertIn("numeric in rule requires threshold_origin=source", out)
        p = practice(rule="Keep text under 200 文字 per slide", numeric_in_rule_ok=True)
        code, out = self.v(practices_doc([p]))
        self.assertEqual(code, 0, out)

    def test_T10_source_required_keys(self):
        s = source()
        del s["title"]
        code, out = self.v(practices_doc(sources=[s]))
        self.assertEqual(code, 1)
        self.assertIn("s1: title missing", out)

    def test_T11_check_spec(self):
        cases = {
            "scope missing": lambda c: c.pop("scope"),
            "unknown metric": lambda c: c.update(metric="nope"),
            "metric not allowed for scope": lambda c: c.update(metric="points_count"),
            "unknown op": lambda c: c.update(op="between"),
            "threshold required": lambda c: c.pop("threshold"),
        }
        for msg, mutate in cases.items():
            p = auto("fx-a", "deck", "body_chars", "max", 10)
            mutate(p["check"])
            code, out = self.v(practices_doc([p]))
            self.assertEqual(code, 1, msg)
            self.assertIn(msg, out)

    def test_T12_enums_and_duplicates(self):
        code, out = self.v(practices_doc([practice("fx-a"), practice("fx-a")]))
        self.assertEqual((code, "duplicate practice id" in out), (1, True), out)
        code, out = self.v(practices_doc([practice(severity="critical")]))
        self.assertEqual((code, "invalid severity" in out), (1, True), out)
        code, out = self.v(practices_doc([practice(method="magic")]))
        self.assertEqual((code, "invalid method" in out), (1, True), out)

    def test_required_fields_are_checked_one_by_one(self):
        for group, path in (("sources", ("publisher",)), ("sources", ("ext", "kind")), ("sources", ("ext", "year")),
                            ("sources", ("ext", "verification")), ("practices", ("statement",)),
                            ("practices", ("ext", "category")), ("practices", ("ext", "check"))):
            with self.subTest(group=group, path=path):
                doc = practices_doc()
                row = doc[group][0]
                del (row["ext"] if len(path) == 2 else row)[path[-1]]
                code, out = self.v(doc)
                self.assertEqual(code, 1, out)
                self.assertIn(": %s missing" % ".".join(path), out)

    def test_T13_count_warning(self):
        ps = [practice("fx-%02d" % i) for i in range(50)]
        code, out = self.v(practices_doc(ps))
        self.assertEqual(code, 0, out)
        self.assertIn("practice count 50 outside 10-40", out)

    def _fetch_fixture(self, body_html=None, quote="a sufficiently long quote text"):
        body = body_html or ("<html><body><script>x()</script><p>%s</p>" % ("filler text " * 30) +
                             "<p>a sufficiently&nbsp;long\n quote   text</p></body></html>")
        os.makedirs(os.path.join(self.d, "src"), exist_ok=True)
        with open(os.path.join(self.d, "src", "s1.html"), "wb") as f:
            f.write(body.encode("utf-8"))
        sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
        log = {"entries": [{"source_id": "s1", "url": "https://example.com/s1", "fetched_on": "2026-10-30",
                            "method": "raw-http", "sha256": sha, "excerpts": [quote]}]}
        return log

    def test_T14_fetch_log_entry(self):
        base = self._fetch_fixture()
        cases = {
            "fetch-log entry missing": {"entries": []},
            "method must be raw-http": {"entries": [dict(base["entries"][0], method="webfetch-summary")]},
            "sha256 missing": {"entries": [{k: v for k, v in base["entries"][0].items() if k != "sha256"}]},
            "fetch-log url mismatch": {"entries": [dict(base["entries"][0], url="https://other.example/")]},
        }
        for msg, log in cases.items():
            lp = write_json(self.d, "log.json", log)
            code, out = self.v(practices_doc(), "--fetch-log", lp)
            self.assertEqual(code, 1, msg)
            self.assertIn(msg, out)

    def test_T15_quote_in_log(self):
        log = self._fetch_fixture(quote="something else entirely different")
        lp = write_json(self.d, "log.json", log)
        code, out = self.v(practices_doc(), "--fetch-log", lp)
        self.assertEqual(code, 1)
        self.assertIn("quote not found in fetch-log", out)
        short = "x" * 14
        log = self._fetch_fixture(quote=short)
        lp = write_json(self.d, "log.json", log)
        code, out = self.v(practices_doc([practice(quote=short)]), "--fetch-log", lp)
        self.assertEqual(code, 1)
        self.assertIn("quote shorter than 15", out)

    def test_T16_sources_dir(self):
        log = self._fetch_fixture()
        lp = write_json(self.d, "log.json", log)
        sd = os.path.join(self.d, "src")
        code, out = self.v(practices_doc(), "--fetch-log", lp, "--sources-dir", sd)
        self.assertEqual(code, 0, out)  # タグ・実体参照・改行を含む本文でも正規化後に一致
        bad = json.loads(json.dumps(log))
        bad["entries"][0]["sha256"] = "0" * 64
        code, out = self.v(practices_doc(), "--fetch-log", write_json(self.d, "log.json", bad), "--sources-dir", sd)
        self.assertEqual(code, 1)
        self.assertIn("sha256 mismatch", out)
        fake = self._fetch_fixture(quote="a fabricated sentence not in the page")
        code, out = self.v(practices_doc([practice(quote="a fabricated sentence not in the page")]),
                           "--fetch-log", write_json(self.d, "log.json", fake), "--sources-dir", sd)
        self.assertEqual(code, 1)
        self.assertIn("excerpt not in source body", out)

    def test_T17_body_too_short(self):
        log = self._fetch_fixture(body_html="<p>a sufficiently long quote text</p>")
        code, out = self.v(practices_doc(), "--fetch-log", write_json(self.d, "log.json", log),
                           "--sources-dir", os.path.join(self.d, "src"))
        self.assertEqual(code, 1)
        self.assertIn("body too short for fetched", out)

    def test_T43_threshold_in_quote(self):
        p = auto("fx-a", "deck", "body_chars", "max", 5)
        p["check"]["threshold_origin"] = "source"
        p["evidence"][0]["quote"] = "limit is about 15 items in total"
        code, out = self.v(practices_doc([p]))
        self.assertEqual(code, 1)
        self.assertIn("threshold not in quote", out)
        p["evidence"][0]["quote"] = "limit is about 5 items in total"
        code, out = self.v(practices_doc([p]))
        self.assertEqual(code, 0, out)


# ================================================================ clarity / deck-spec / palette
class ValidateOthers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def clarity(self, axes):
        ps = [practice("fx-a"), practice("fx-b")]
        pp = write_json(self.d, "p.json", practices_doc(ps))
        cp = write_json(self.d, "c.json", {"schema": "slide-clarity-criteria/v1", "axes": axes})
        return run(VALIDATE, "clarity", cp, "--practices", pp)

    @staticmethod
    def axes5(refs=None, weights=None):
        weights = weights or [20] * 5
        return [{"id": "ax%d" % i, "title": "t", "weight": w, "practices": refs or ["fx-a"]}
                for i, w in enumerate(weights)]

    def test_T18_clarity(self):
        code, out = self.clarity(self.axes5())
        self.assertEqual(code, 0, out)
        code, out = self.clarity(self.axes5(refs=["fx-zzz"]))
        self.assertEqual(code, 1)
        self.assertIn("unknown practice_id", out)
        code, out = self.clarity(self.axes5()[:4])
        self.assertIn("axes must be 5", out)
        code, out = self.clarity(self.axes5(weights=[20, 20, 20, 20, 10]))
        self.assertIn("weights must sum to 100", out)

    def test_clarity_axis_needs_a_basis(self):
        """軸は practices か operational_reason を持つ。前の欄の名前（practice_ids）だけの軸も欠けとする（CR-149 の決まり）。"""
        axes = self.axes5()
        del axes[0]["practices"]
        for extra, expected in (({}, 1), ({"practices": []}, 1), ({"practice_ids": ["fx-a"]}, 1),
                                ({"operational_reason": " "}, 1), ({"operational_reason": "運用の理由"}, 0)):
            with self.subTest(extra=extra):
                code, out = self.clarity([dict(axes[0], **extra)] + axes[1:])
                self.assertEqual(code, expected, out)
                if expected:
                    self.assertIn("ax0: practices か operational_reason が要る", out)

    def spec(self, spec, practices=None):
        pp = write_json(self.d, "p.json", practices_doc(practices or fx_deck_practices()))
        sp = write_json(self.d, "s.json", spec)
        return run(VALIDATE, "deck-spec", sp, "--practices", pp)

    def test_T19_valid_spec(self):
        code, out = self.spec(good_spec())
        self.assertEqual(code, 0, out)

    def test_T20_required_keys(self):
        s = good_spec()
        del s["slides"]
        code, out = self.spec(s)
        self.assertEqual(code, 2)  # 検査の対象が無いので、違反（1）ではなく「検査できない」（CR-217）
        self.assertIn("slides の配列が無い", out)
        s = good_spec()
        del s["slides"][1]["role"]
        code, out = self.spec(s)
        self.assertEqual(code, 1)
        self.assertIn("slide 2: missing key: role", out)

    def test_T21_points_limit(self):
        s = good_spec()
        s["slides"][1]["points"] = list("abcdef")
        code, out = self.spec(s)
        self.assertEqual(code, 1)
        self.assertIn("slide 2: fx-points-limit violated (6 > 5)", out)

    def test_T22_closing(self):
        s = good_spec()
        s["slides"][3]["role"] = "content"
        code, out = self.spec(s)
        self.assertEqual(code, 1)
        self.assertIn("fx-closing violated (closing_present required)", out)

    def test_T23_content_source(self):
        s = good_spec()
        s["slides"][2]["content_source"] = None
        code, out = self.spec(s)
        self.assertEqual(code, 1)
        self.assertIn("slide 3: fx-content-source violated (content_source_present required)", out)
        s = good_spec()
        s["slides"][2]["content_source"] = None
        s["slides"][2]["evidence_type"] = "opinion"
        code, out = self.spec(s)
        self.assertEqual(code, 0, out)

    def test_T24_title_rules(self):
        s = good_spec()
        s["slides"][1]["action_title"] = ""
        code, out = self.spec(s)
        self.assertEqual(code, 1)
        self.assertIn("slide 2: fx-title-nonempty violated (0 < 1)", out)
        s = good_spec()
        s["slides"][1]["action_title"] = "x" * 41
        code, out = self.spec(s)
        self.assertIn("slide 2: fx-assertion-title-length violated (41 > 40)", out)

    def test_T47_raw_color(self):
        s = good_spec()
        s["slides"][1]["key_message"] = "use #123456 as background"
        code, out = self.spec(s)
        self.assertEqual(code, 1)
        self.assertIn("raw color not allowed", out)

    def test_T48_focal_element(self):
        s = good_spec()
        s["slides"][1]["focal_element"] = "none"
        code, out = self.spec(s)
        self.assertEqual(code, 1)
        self.assertIn("slide 2: fx-focal violated (focal_element_present required)", out)
        s = good_spec()
        s["slides"][0]["focal_element"] = "none"  # title スライドは対象外
        code, out = self.spec(s)
        self.assertEqual(code, 0, out)

    def palette(self, roles):
        return run(VALIDATE, "palette", write_json(self.d, "pal.json", {"roles": roles}))

    GOOD_ROLES = {"focus": "#1F3FBF", "surface-1": "#F2F4F8", "surface-2": "#E1E5EC", "border": "#C3CAD6",
                  "text-primary": "#1E2330", "text-secondary": "#4A5060", "emphasis-mid": "#4F5563",
                  "functional": "#0A7F6F"}

    def test_T44_palette_valid(self):
        code, out = self.palette(dict(self.GOOD_ROLES))
        self.assertEqual(code, 0, out)

    def test_T45_palette_shape(self):
        roles = dict(self.GOOD_ROLES)
        del roles["border"]
        code, out = self.palette(roles)
        self.assertEqual(code, 1)
        self.assertIn("role missing: border", out)
        roles = dict(self.GOOD_ROLES, focus="blue")
        code, out = self.palette(roles)
        self.assertEqual(code, 1)
        self.assertIn("invalid color: focus", out)

    def test_T46_palette_contrast(self):
        for role, color, msg in (("text-primary", "#E0E4EC", "contrast too low: text-primary/surface-1"),
                                 ("text-secondary", "#D0D4DC", "contrast too low: text-secondary/surface-1"),
                                 ("focus", "#F0F2F6", "contrast too low: focus/surface-1")):
            code, out = self.palette(dict(self.GOOD_ROLES, **{role: color}))
            self.assertEqual(code, 1, role)
            self.assertIn(msg, out)

    def test_contrast_function(self):
        import slide_checks
        self.assertAlmostEqual(slide_checks.contrast_ratio("#000000", "#FFFFFF"), 21.0, places=1)


# ================================================================ slide_checks / extract / check
class SlideChecks(unittest.TestCase):
    def test_T25_required_semantics(self):
        import slide_checks
        p = auto("fx-r", "deck-spec", "closing_present", "required")
        self.assertIsNone(slide_checks.evaluate_check(p, 0))
        self.assertIsNone(slide_checks.evaluate_check(p, "x"))
        for bad in ("", None, False):
            self.assertIsNotNone(slide_checks.evaluate_check(p, bad), repr(bad))


class Extract(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def facts(self, kind):
        pptx = os.path.join(self.d, kind + ".pptx")
        build_pptx(pptx, kind)
        out = os.path.join(self.d, kind + ".json")
        code, text = run(EXTRACT, pptx, "-o", out)
        self.assertEqual(code, 0, text)
        with open(out, encoding="utf-8") as f:
            return json.load(f)

    def test_T26_dense(self):
        f = self.facts("dense")
        s2 = f["slides"][1]
        self.assertEqual((s2["no"], s2["body_chars"], s2["min_font_pt"], s2["title"]), (2, 300, 12, None))
        self.assertEqual(f["slides"][0]["title"], "Good title")

    def test_T27_counts(self):
        f = self.facts("counts")
        s1, s2 = f["slides"]
        self.assertEqual((s1["bullet_count"], s1["image_count"], s1["has_notes"]), (3, 2, True))
        self.assertFalse(s2["has_notes"])
        self.assertEqual(f["slide_count"], 2)

    def test_T28_table_and_group(self):
        s = self.facts("table_group")["slides"][0]
        self.assertEqual(s["body_chars"], len("aabbccdd") + len("group text"))
        self.assertEqual(s["bullet_count"], 1)

    def test_T29_inherited_font(self):
        f = self.facts("inherited")
        self.assertIsNone(f["slides"][0]["min_font_pt"])
        self.assertIn("font inherited: 1 slides", f["limitations"])
        self.assertIn("font checked: 0/1 slides", f["limitations"])


class ExtractAbsoluteTargets(unittest.TestCase):
    """関連 file を絶対パス（/ppt/…）で書く道具の .pptx も、相対パスの物と同じに読む（CR-217）。"""

    def test_layout_and_master(self):
        self.assertTrue(self.compare("good")["layout_name"])  # 見出しの位置はマスターから継承する

    def test_notes(self):
        self.assertEqual(self.compare("counts")["notes_text"], "note")

    def compare(self, kind):
        with tempfile.TemporaryDirectory() as d:
            facts = []
            for name in ("relative.pptx", "absolute.pptx"):
                path = os.path.join(d, name)
                if not facts:
                    build_pptx(path, kind)
                else:
                    with zipfile.ZipFile(os.path.join(d, "relative.pptx")) as src, zipfile.ZipFile(path, "w") as dst:
                        for item in src.namelist():
                            data = src.read(item)
                            if item.startswith("ppt/") and item.endswith(".rels"):
                                self.assertNotIn(b'Target="/', data)
                                data = data.replace(b'Target="../', b'Target="/ppt/').replace(b'Target="slides/', b'Target="/ppt/slides/')
                            dst.writestr(item, data)
                out = os.path.join(d, name + ".json")
                code, text = run(EXTRACT, path, "-o", out)
                self.assertEqual(code, 0, text)
                with open(out, encoding="utf-8") as f:
                    facts.append(dict(json.load(f), file=None))
            self.assertEqual(facts[0], facts[1])
            return facts[1]["slides"][0]


class ExtractDesign(unittest.TestCase):
    """色・位置の抽出（デザインレビューの入力）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def facts(self, kind):
        pptx = os.path.join(self.d, kind + ".pptx")
        build_pptx(pptx, kind)
        out = os.path.join(self.d, kind + ".json")
        code, text = run(EXTRACT, pptx, "-o", out)
        self.assertEqual(code, 0, text)
        with open(out, encoding="utf-8") as f:
            return json.load(f)

    def test_T55_contrast_low_and_high(self):
        low = self.facts("contrast_bad")["slides"][0]["min_contrast"]
        high = self.facts("contrast_good")["slides"][0]["min_contrast"]
        self.assertLess(low, 1.5)
        self.assertGreater(high, 10)

    def test_T56_background_fill_used_when_explicit(self):
        s = self.facts("bg_fill")["slides"][0]
        self.assertIsNotNone(s["min_contrast"])
        self.assertLess(s["min_contrast"], 2)

    def test_T57_unknown_background_is_not_judged(self):
        f = self.facts("inherited")  # 色も背景も明示なし
        self.assertIsNone(f["slides"][0]["min_contrast"])
        self.assertIn("color checked: 0/1 slides", f["limitations"])

    def test_T58_distinct_colors_and_edges(self):
        self.assertEqual(self.facts("colors_many")["slides"][0]["distinct_colors"], 6)
        self.assertEqual(self.facts("edges")["slides"][0]["left_edge_count"], 5)
        self.assertEqual(self.facts("good")["slides"][0]["distinct_colors"], 0)

    def test_T59_theme_colors_reported_not_resolved(self):
        f = self.facts("theme_color")
        self.assertIsNone(f["slides"][0]["min_contrast"])
        self.assertIn("color theme-based: 1 slides", f["limitations"])

    def test_T60_shapes_geometry_for_reviewer(self):
        shapes = self.facts("edges")["slides"][0]["shapes"]
        self.assertEqual(len(shapes), 5)
        self.assertEqual(shapes[0]["left"], 1.0)
        self.assertEqual({"kind", "left", "top", "width", "height"}, set(shapes[0]) & {"kind", "left", "top", "width", "height"})

    def test_T61_new_metrics_accepted_and_checked(self):
        ps = [auto("fx-edges", "deck", "left_edge_count", "max", 4),
              auto("fx-colors", "deck", "distinct_colors", "max", 5),
              auto("fx-contrast", "deck", "min_contrast", "min", 4.5, severity="must")]
        pp = write_json(self.d, "p.json", practices_doc(ps))
        code, out = run(VALIDATE, "practices", pp)
        self.assertEqual(code, 0, out)
        pptx = os.path.join(self.d, "bad.pptx")
        build_pptx(pptx, "contrast_bad")
        facts = os.path.join(self.d, "bad.facts.json")
        self.assertEqual(run(EXTRACT, pptx, "-o", facts)[0], 0)
        res = os.path.join(self.d, "bad.auto.json")
        code, out = run(CHECK, facts, "--practices", pp, "-o", res)
        self.assertEqual(code, 1)
        with open(res, encoding="utf-8") as f:
            msgs = [v["message"] for v in json.load(f)["violations"]]
        self.assertTrue(any(m.startswith("slide 1: fx-contrast violated (1") and "< 4.5" in m for m in msgs), msgs)
        self.assertEqual(len(msgs), 1)


class ContrastOnStackedShapes(unittest.TestCase):
    """塗りの無い枠の文字は、重なりの下の図形の塗りと比べる。背景を決められなければ、違反にも合格にもせず候補に出す（CR-220）。
    どのスライドも背景は白（RGB で明示）。"""
    NAVY, WHITE, BLACK = (0, 32, 96), (255, 255, 255), (0, 0, 0)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def result(self, draw, layout=6):
        """draw(slide, box, text) で描いた 1 枚の (min_contrast, 背景を決められない文字の一覧, contrast の違反の数, 候補の数)。"""
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.util import Inches
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[layout])
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = RGBColor(*self.WHITE)

        def box(rgb=None, at=(1, 1, 6, 3), parent=slide):
            shape = parent.shapes.add_shape(MSO_SHAPE.RECTANGLE, *map(Inches, at))
            if rgb:
                shape.fill.solid()
                shape.fill.fore_color.rgb = RGBColor(*rgb)
            return shape

        def text(rgb, at=(1.5, 1.5, 4, 1), parent=slide):
            frame = parent.shapes.add_textbox(*map(Inches, at))
            frame.text_frame.text = "sample"
            frame.text_frame.paragraphs[0].runs[0].font.color.rgb = RGBColor(*rgb)
            return frame

        draw(slide, box, text)
        deck, facts, out = (os.path.join(self.tmp.name, n) for n in ("a.pptx", "f.json", "r.json"))
        prs.save(deck)
        code, log = run(EXTRACT, deck, "-o", facts)
        self.assertEqual(code, 0, log)
        practices = write_json(self.tmp.name, "p.json", practices_doc(
            [auto("fx-contrast", "deck", "min_contrast", "min", 4.5, severity="must")]))
        self.assertIn(run(CHECK, facts, "--practices", practices, "-o", out)[0], (0, 1))
        with open(facts, encoding="utf-8") as f:
            doc = json.load(f)
        with open(out, encoding="utf-8") as f:
            res = json.load(f)
        unknown = doc["slides"][0]["contrast_unknown"]
        self.assertIn("color background unknown: %d slides" % bool(unknown), doc["limitations"])
        found = [c for c in res["candidates"] if c["kind"] == "contrast_unknown"]
        self.assertEqual(len(found), int(bool(unknown)))
        return doc["slides"][0]["min_contrast"], unknown, len(res["violations"])

    def assert_measured(self, draw, readable):
        contrast, unknown, violations = self.result(draw)
        self.assertEqual((unknown, violations), ([], 0 if readable else 1), contrast)
        self.assertGreater(contrast, 10) if readable else self.assertLess(contrast, 2)

    def assert_unknown(self, draw):
        self.assertEqual(self.result(draw), (None, ["sample"], 0))

    def test_text_on_a_filled_shape(self):
        self.assert_measured(lambda s, box, text: (box(self.NAVY), text(self.WHITE)), True)
        self.assert_measured(lambda s, box, text: (box(self.NAVY), text(self.BLACK)), False)

    def test_topmost_shape_below_the_text_wins(self):
        self.assert_measured(lambda s, box, text: (box(self.WHITE), box(self.NAVY), text(self.WHITE)), True)
        self.assert_measured(lambda s, box, text: (box(self.NAVY), box(self.WHITE), text(self.WHITE)), False)

    def test_shapes_that_are_not_behind_the_text(self):
        """離れた図形、文字より上の図形、塗りの無い図形は、背景にしない。"""
        self.assert_measured(lambda s, box, text: (box(self.NAVY, (1, 5, 6, 1)), text(self.BLACK)), True)
        self.assert_measured(lambda s, box, text: (text(self.BLACK), box(self.NAVY)), True)
        self.assert_measured(lambda s, box, text: (box(self.NAVY), box().fill.background(), text(self.WHITE)), True)

        def tilted_far_away(slide, box, text):
            box(self.NAVY, (8, 6, 1, 1)).rotation = 30
            text(self.WHITE)

        self.assert_measured(tilted_far_away, False)

    def test_blank_runs_are_not_text(self):
        """空白だけの run は見えないので、色も大きさも数えない。同じ段落・同じ枠の、文字のある run は今までどおり数える（CR-221）。"""
        from pptx.dml.color import RGBColor
        from pptx.enum.dml import MSO_THEME_COLOR
        from pptx.util import Inches, Pt

        def add(frame, content, rgb, new_paragraph=False):
            tf = frame.text_frame
            run = (tf.add_paragraph() if new_paragraph else tf.paragraphs[0]).add_run()
            run.text = content
            run.font.color.rgb = RGBColor(*rgb)
            run.font.size = Pt(6)
            return frame

        for name, blank in (("space", " "), ("full-width space", "\u3000"), ("no-break space", "\u00a0"), ("tab", "\t"), ("empty", "")):
            with self.subTest(name):
                self.assert_measured(lambda s, box, text: add(text(self.BLACK), blank, self.WHITE), True)
        # 空白の隣に、文字のある白い run があれば違反のまま（同じ段落と、別の段落）
        for new_paragraph in (False, True):
            with self.subTest("text next to a blank run", new_paragraph=new_paragraph):
                self.assert_measured(lambda s, box, text: add(text(self.WHITE), " ", self.WHITE, new_paragraph), False)
                self.assert_measured(lambda s, box, text: add(add(text(self.BLACK), " ", self.WHITE), " x ", self.WHITE, new_paragraph), False)

        def only_blank(slide, box, text):
            text(self.WHITE).text_frame.paragraphs[0].runs[0].text = " "

        self.assertEqual(self.result(only_blank), (None, [], 0))
        # 背景を決められない時も、見えない run だけなら候補に出さない

        def blank_on_gradient(slide, box, text):
            slide.background.fill.gradient()
            frame = text(self.WHITE)
            frame.text_frame.paragraphs[0].runs[0].text = " "
            frame.text_frame.paragraphs[0].add_run().text = "inherited color"

        self.assertEqual(self.result(blank_on_gradient), (None, [], 0))

        def cell(content):
            """塗りの無い書式の表のセルに、黒い文字と、白い run を置く。"""
            def draw(slide, box, text):
                frame = slide.shapes.add_table(1, 1, *map(Inches, (1, 1, 4, 1)))
                frame._element.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}tableStyleId").text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
                add(add(frame.table.cell(0, 0), "sample", self.BLACK), content, self.WHITE)
            return draw

        self.assert_measured(cell(" "), True)
        self.assert_measured(cell("x"), False)

        def blank_in_theme_color(slide, box, text):
            add(text(self.BLACK), " ", self.WHITE).text_frame.paragraphs[0].runs[1].font.color.theme_color = MSO_THEME_COLOR.ACCENT_1

        self.result(blank_in_theme_color)
        with open(os.path.join(self.tmp.name, "f.json"), encoding="utf-8") as f:
            doc = json.load(f)
        self.assertIn("color theme-based: 0 slides", doc["limitations"])
        self.assertEqual((doc["slides"][0]["min_font_pt"], doc["slides"][0]["distinct_colors"]), (None, 2))  # 白い背景と黒い文字

    def test_shape_and_text_in_a_scaled_group(self):
        from pptx.util import Inches

        def draw(slide, box, text):
            box(self.WHITE, (0.5, 0.5, 9, 6))
            group = slide.shapes.add_group_shape()
            box(self.NAVY, parent=group)
            text(self.WHITE, parent=group)
            group.left, group.top, group.width, group.height = map(Inches, (5, 4, 3, 1.5))

        self.assert_measured(draw, True)

        def on_outer_shape(slide, box, text):
            """グループの中の座標のままなら、図形から外れて見える。"""
            box(self.NAVY, (5, 4, 4, 2))
            group = slide.shapes.add_group_shape()
            text(self.WHITE, parent=group)
            group.left, group.top = map(Inches, (5.5, 4.5))
            group.width, group.height = map(Inches, (2, 0.5))

        self.assert_measured(on_outer_shape, True)

    def test_background_that_cannot_be_decided(self):
        from PIL import Image
        from pptx.enum.dml import MSO_THEME_COLOR
        from pptx.util import Inches
        png = os.path.join(self.tmp.name, "a.png")
        Image.new("RGB", (4, 4), self.NAVY).save(png)

        def gradient(shape):
            shape.fill.gradient()

        def theme(shape):
            shape.fill.solid()
            shape.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_1

        def translucent(shape):
            from pptx.oxml import parse_xml
            color = shape.fill._xPr.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}srgbClr")
            color.append(parse_xml('<a:alpha xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" val="40000"/>'))

        def rotate(shape):
            shape.rotation = 30

        def group(attribute, value):
            def draw(slide, box, text):
                box(self.NAVY)
                grp = slide.shapes.add_group_shape()
                text(self.WHITE, parent=grp)
                xfrm = grp._element.grpSpPr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}xfrm")
                if attribute == "cx":
                    xfrm.find("{http://schemas.openxmlformats.org/drawingml/2006/main}ext").set("cx", value)
                else:
                    xfrm.set(attribute, value)
            return draw

        for name, draw in (
                ("gradient slide background", lambda s, box, text: (s.background.fill.gradient(), text(self.WHITE))),
                ("flipped group", group("flipH", "1")),
                ("turned group", group("rot", "10800000")),
                ("group of no width", group("cx", "0")),
                ("picture", lambda s, box, text: (s.shapes.add_picture(png, Inches(1), Inches(1), Inches(6), Inches(3)), text(self.WHITE))),
                ("partly on the shape", lambda s, box, text: (box(self.NAVY, (1, 1, 2, 3)), text(self.WHITE))),
                ("gradient", lambda s, box, text: (gradient(box(self.NAVY)), text(self.WHITE))),
                ("theme color", lambda s, box, text: (theme(box()), text(self.WHITE))),
                ("default style of a shape", lambda s, box, text: (box(), text(self.WHITE))),
                ("translucent", lambda s, box, text: (translucent(box(self.NAVY)), text(self.WHITE))),
                ("rotated", lambda s, box, text: (rotate(box(self.NAVY)), text(self.WHITE)))):
            with self.subTest(name):
                self.assert_unknown(draw)

    def test_fill_inherited_by_a_placeholder(self):
        from pptx.dml.color import RGBColor

        def draw(slide, box, text):
            base = slide.slide_layout.placeholders[1]
            base.fill.solid()
            base.fill.fore_color.rgb = RGBColor(*self.NAVY)
            slide.placeholders[1].text = "sample"
            slide.placeholders[1].text_frame.paragraphs[0].runs[0].font.color.rgb = RGBColor(*self.WHITE)

        contrast, unknown, violations = self.result(draw, layout=1)
        self.assertGreater(contrast, 10)
        self.assertEqual((unknown, violations), ([], 0))

    def test_table_cells_painted_by_the_table_style(self):
        from pptx.dml.color import RGBColor
        from pptx.util import Inches

        def table(slide, style=None):
            frame = slide.shapes.add_table(1, 1, Inches(1), Inches(1), Inches(4), Inches(1))
            cell = frame.table.cell(0, 0)
            cell.text = "sample"
            cell.text_frame.paragraphs[0].runs[0].font.color.rgb = RGBColor(*self.WHITE)
            if style:
                frame._element.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}tableStyleId").text = style
            return cell

        no_style = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
        self.assert_unknown(lambda s, box, text: table(s))
        self.assert_measured(lambda s, box, text: table(s, no_style), False)
        self.assert_measured(lambda s, box, text: (box(self.NAVY), table(s, no_style)), True)


class CheckDeck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        ps = [auto("fx-text-density", "deck", "body_chars", "max", 200),
              auto("fx-min-font", "deck", "min_font_pt", "min", 18),
              auto("fx-title", "deck", "title", "required")]
        self.pp = write_json(self.d, "p.json", practices_doc(ps))

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, kind):
        pptx = os.path.join(self.d, kind + ".pptx")
        build_pptx(pptx, kind)
        facts = os.path.join(self.d, kind + ".facts.json")
        self.assertEqual(run(EXTRACT, pptx, "-o", facts)[0], 0)
        out = os.path.join(self.d, kind + ".auto.json")
        code, text = run(CHECK, facts, "--practices", self.pp, "-o", out)
        with open(out, encoding="utf-8") as f:
            return code, json.load(f), text

    def test_T30_violations(self):
        code, res, text = self.check("dense")
        msgs = [v["message"] for v in res["violations"]]
        self.assertIn("slide 2: fx-text-density violated (300 > 200)", msgs)
        self.assertIn("slide 2: fx-min-font violated (12 < 18)", msgs)
        self.assertIn("slide 2: fx-title violated (title required)", msgs)
        self.assertEqual(len(msgs), 3)
        self.assertEqual(code, 1)
        code, res, text = self.check("good")
        self.assertEqual((code, res["violations"]), (0, []))

    def test_T31_inherited_font_not_violation(self):
        code, res, text = self.check("inherited")
        self.assertFalse([v for v in res["violations"] if v["practice_id"] == "fx-min-font"])

    def test_T40_externally_made_deck(self):
        code, res, text = self.check("good")
        self.assertEqual(code, 0, text)
        self.assertIn("font checked: 1/1 slides", res["limitations"])


# ================================================================ gate
AXIS_IDS = ["ax0", "ax1", "ax2", "ax3", "ax4"]
CLARITY = {"axes": [{"id": i, "weight": 20, "practices": ["fx-a"]} for i in AXIS_IDS]}
LLM_PRACTICES = [practice("fx-llm-must", severity="must"), practice("fx-llm-should", severity="should")]
SPLITS = {95: [19] * 5, 90: [18] * 5, 80: [16] * 5, 79: [16, 16, 16, 16, 15], 89.5: [18, 18, 18, 18, 17.5],
          69: [14, 14, 14, 14, 13], 59: [12, 12, 12, 12, 11], 85: [17] * 5}


def axes_of(total):
    return [{"id": i, "score": sc, "citations": ["slide 1"]} for i, sc in zip(AXIS_IDS, SPLITS[total])]


def llm_ok():
    return [{"practice_id": "fx-llm-must", "passed": True}, {"practice_id": "fx-llm-should", "passed": True}]


class Gate(unittest.TestCase):
    def gate(self, total, violations=None, llm=None):
        import gate
        return gate.compute_gate(violations or [], llm if llm is not None else llm_ok(), LLM_PRACTICES, axes_of(total))

    def test_T32_must_violation_fails_even_at_95(self):
        r = self.gate(95, [{"practice_id": "fx-x", "slide": 2, "severity": "must", "message": "m"}])
        self.assertEqual((r["verdict"], r["rank"]), ("FAIL", "S"))
        self.assertTrue(any("must" in x for x in r["reasons"]))

    def test_T33_pass_at_90_and_80(self):
        self.assertEqual((self.gate(90)["verdict"], self.gate(90)["rank"]), ("PASS", "S"))
        self.assertEqual((self.gate(80)["verdict"], self.gate(80)["rank"]), ("PASS", "A"))

    def test_T34_boundary_79_and_89_5(self):
        r = self.gate(79)
        self.assertEqual((r["verdict"], r["rank"]), ("FAIL", "B"))
        r = self.gate(89.5)
        self.assertEqual((r["verdict"], r["rank"]), ("PASS", "A"))

    def test_T35_low_ranks(self):
        self.assertEqual((self.gate(69)["verdict"], self.gate(69)["rank"]), ("FAIL", "C"))
        self.assertEqual((self.gate(59)["verdict"], self.gate(59)["rank"]), ("FAIL", "D"))

    def test_T36_llm_must_failure(self):
        llm = [{"practice_id": "fx-llm-must", "passed": False}, {"practice_id": "fx-llm-should", "passed": True}]
        r = self.gate(90, llm=llm)
        self.assertEqual((r["verdict"], r["rank"]), ("FAIL", "S"))
        self.assertTrue(any("llm" in x for x in r["reasons"]))

    def test_T37_validate_axes(self):
        import gate
        self.assertEqual(gate.validate_axes(axes_of(90), CLARITY), [])
        a = axes_of(90)
        errs = gate.validate_axes(a[:4] + [{"id": "zzz", "score": 18, "citations": ["x"]}], CLARITY)
        self.assertTrue(any("axes mismatch" in e for e in errs) and any("unknown axis id" in e for e in errs), errs)
        a = axes_of(90)
        a[0]["score"] = 21
        self.assertTrue(any("score out of range" in e for e in gate.validate_axes(a, CLARITY)))
        a = axes_of(90)
        a[0]["score"] = True
        self.assertTrue(any("score out of range" in e for e in gate.validate_axes(a, CLARITY)))
        a = axes_of(90)
        a[0]["citations"] = []
        self.assertTrue(any("citations empty" in e for e in gate.validate_axes(a, CLARITY)))

    def test_T38_build_record(self):
        import gate
        import append_review_record
        g = gate.compute_gate([], llm_ok(), LLM_PRACTICES, axes_of(90))
        rec = gate.build_record("C:/decks/sales2025.pptx", axes_of(90), g, ["https://example.com/s1"],
                                ["font inherited: 1 slides"], "2026-10-30T10:00:00+09:00")
        self.assertEqual(append_review_record.validate(rec), [])
        self.assertEqual(rec["schema"], "review-record/v1")
        self.assertEqual(rec["skill"], "slide-clarity-review")
        self.assertTrue(rec["summary"].startswith("ランク "))
        self.assertEqual(rec["score"], 90)
        self.assertEqual(rec["criteria"][0], {"id": "ax0", "result": "18/20"})
        self.assertEqual(rec["sources_cited"], ["https://example.com/s1"])
        self.assertEqual(rec["verdict"], "PASS")

    def test_T39_description_ascii_stem(self):
        import gate
        g = gate.compute_gate([], llm_ok(), LLM_PRACTICES, axes_of(90))
        r1 = gate.build_record("C:/d/提案資料.pptx", axes_of(90), g, [], [], "2026-10-30T10:00:00+09:00")
        self.assertTrue(r1["target"]["description"].startswith("slide-clarity-deck"))
        r2 = gate.build_record("C:/d/営業2025.pptx", axes_of(90), g, [], [], "2026-10-30T10:00:00+09:00")
        self.assertEqual(r2["target"]["description"], "slide-clarity-2025: 営業2025")

    def test_T41_validate_llm_results(self):
        import gate
        self.assertEqual(gate.validate_llm_results(llm_ok(), LLM_PRACTICES), [])
        errs = gate.validate_llm_results(llm_ok()[:1], LLM_PRACTICES)
        self.assertIn("llm_results missing: fx-llm-should", errs)
        errs = gate.validate_llm_results(llm_ok() + [{"practice_id": "fx-zzz", "passed": True}], LLM_PRACTICES)
        self.assertIn("unknown practice_id: fx-zzz", errs)
        errs = gate.validate_llm_results(llm_ok() + [llm_ok()[0]], LLM_PRACTICES)
        self.assertIn("duplicate practice_id: fx-llm-must", errs)
        bad = llm_ok()
        bad[0]["passed"] = "yes"
        self.assertIn("passed must be bool: fx-llm-must", gate.validate_llm_results(bad, LLM_PRACTICES))

    def test_T42_gate_rejects_incomplete_and_ignores_reviewer_severity(self):
        with self.assertRaises(ValueError):
            self.gate(85, llm=[])
        tampered = [{"practice_id": "fx-llm-must", "passed": False, "severity": "should"},
                    {"practice_id": "fx-llm-should", "passed": True}]
        r = self.gate(90, llm=tampered)
        self.assertEqual(r["verdict"], "FAIL")


class Finalize(unittest.TestCase):
    """finalize_review.py: reviewer の返却 JSON を検査し、ゲート判定と record を出す。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.practices = write_json(self.d, "p.json", practices_doc(
            [practice("fx-llm-must", severity="must"), practice("fx-llm-should")]))
        self.clarity = write_json(self.d, "c.json", {"axes": [
            {"id": i, "weight": 20, "practices": ["fx-llm-must", "fx-llm-should"]} for i in AXIS_IDS]})
        self.auto = write_json(self.d, "a.json", {"violations": [], "limitations": ["font checked: 1/1 slides"]})

    def tearDown(self):
        self.tmp.cleanup()

    def finalize(self, review):
        rv = write_json(self.d, "r.json", review)
        return run(os.path.join(REVIEW_SCRIPTS, "finalize_review.py"), "--deck", "C:/d/sales2025.pptx",
                   "--auto", self.auto, "--review", rv, "--practices", self.practices, "--clarity", self.clarity,
                   "--reviewed-at", "2026-10-30T10:00:00+09:00")

    def test_T51_pass(self):
        code, out = self.finalize({"axes": axes_of(90), "llm_results": llm_ok(), "fixes": [], "story_findings": []})
        self.assertEqual(code, 0, out)
        rec = json.loads(out[out.index("{"):])
        self.assertEqual((rec["verdict"], rec["score"], rec["skill"]), ("PASS", 90, "slide-clarity-review"))
        self.assertIn("font checked: 1/1 slides", rec["summary"])

    def test_T52_fail_exit_1(self):
        llm = [{"practice_id": "fx-llm-must", "passed": False}, {"practice_id": "fx-llm-should", "passed": True}]
        code, out = self.finalize({"axes": axes_of(90), "llm_results": llm, "fixes": [], "story_findings": []})
        self.assertEqual(code, 1, out)
        self.assertIn('"verdict": "FAIL"', out)

    def test_violation_of_an_unknown_practice_cannot_run(self):
        """ID の違う版の検査の結果を渡すと、違反が点から抜けて合格になりうる（CR-82）。"""
        self.auto = write_json(self.d, "a.json", {"violations": [
            {"practice_id": "old-name", "severity": "should", "slide": 1, "message": "x"}], "limitations": []})
        code, out = self.finalize({"axes": axes_of(90), "llm_results": llm_ok(), "fixes": [], "story_findings": []})
        self.assertEqual(code, 2, out)
        self.assertIn("old-name", out)

    def test_T53_invalid_reviewer_output_exit_3(self):
        code, out = self.finalize({"axes": axes_of(90)[:4], "llm_results": llm_ok()[:1], "fixes": [], "story_findings": []})
        self.assertEqual(code, 3, out)
        self.assertIn("axes mismatch: missing ax4", out)
        self.assertIn("llm_results missing: fx-llm-should", out)

    def test_auto_results_of_wrong_shape_is_not_a_pass(self):
        """--auto に別の JSON を渡した時、機械検査の違反が 0 件だったと読んで PASS にしない（CR-112）。"""
        self.auto = write_json(self.d, "a.json", {"slides": []})
        code, out = self.finalize({"axes": axes_of(90), "llm_results": llm_ok(), "fixes": [], "story_findings": []})
        self.assertEqual(code, 2, out)
        self.assertIn("ERROR", out)

    def test_clarity_axis_without_basis_is_not_a_pass(self):
        """前の欄の名前（practice_ids）の clarity.json を渡した時、参照する項目が 0 件だったと読んで PASS にしない（CR-217）。"""
        for basis in ({"practice_ids": ["fx-llm-must"]}, {"practices": "fx-llm-must"}, {"practices": ["fx-zzz"]}):
            with self.subTest(basis=basis):
                self.clarity = write_json(self.d, "c.json", {"axes": [dict(basis, id=i, weight=20) for i in AXIS_IDS]})
                code, out = self.finalize({"axes": axes_of(90), "llm_results": [], "fixes": [], "story_findings": []})
                self.assertEqual(code, 2, out)
                self.assertIn("ax0", out)

    def test_reviewer_limitations_are_recorded(self):
        """画像なしの採点だったこと（描画未確認）を、record から後で確かめられる（CR-217）。"""
        review = {"axes": axes_of(90), "llm_results": llm_ok(), "fixes": [], "story_findings": [], "limitations": ["描画未確認"]}
        code, out = self.finalize(review)
        self.assertEqual(code, 0, out)
        summary = json.loads(out[out.index("{"):])["summary"]
        self.assertIn("描画未確認", summary)
        self.assertIn("font checked: 1/1 slides", summary)
        for bad in ("描画未確認", [1], [" "]):
            with self.subTest(limitations=bad):
                code, out = self.finalize(dict(review, limitations=bad))
                self.assertEqual(code, 3, out)

    # ---- 画像が無くて判断できない観点（undetermined）。合格にも不合格にもしない（CR-217）
    def unrendered(self, *llm, score=69, notes=("描画未確認",)):
        """fx-llm-must・fx-llm-should の順の判定を持つ、画像なしの点検の返却。"""
        return {"axes": axes_of(score), "fixes": [], "story_findings": [], "limitations": list(notes),
                "llm_results": [dict(r, practice_id=i) for r, i in zip(llm, ("fx-llm-must", "fx-llm-should"))]}

    def test_undetermined_is_incomplete(self):
        yes, no = {"passed": True}, {"passed": False}
        cannot = {"undetermined": True, "reason": "文字色がテーマ色で、画像が無い"}
        for name, llm, expected in (("must", (cannot, yes), "fx-llm-must"), ("should", (yes, cannot), "fx-llm-should"),
                                    ("known should failure", (cannot, no), "fx-llm-must")):
            with self.subTest(name):
                code, out = self.finalize(self.unrendered(*llm))
                self.assertEqual(code, 4, out)
                rec = json.loads(out[out.index("{"):out.rindex("}") + 1])
                self.assertEqual(rec["verdict"], "未完了")
                self.assertIn("描画未確認のため未完了: %s" % expected, rec["summary"])
                self.assertEqual(rec["undetermined"], [{"practice_id": expected, "reason": cannot["reason"]}])

    def test_unrendered_axis_cap(self):
        """画像なしの点検で、上限のある軸に上限を超える点を付けた返却は、出し直し（CR-220）。"""
        self.clarity = write_json(self.d, "c.json", {"axes": [
            dict({"id": i, "weight": 20, "practices": ["fx-llm-must", "fx-llm-should"]}, **({"unrendered_max": 14} if i == "ax2" else {}))
            for i in AXIS_IDS]})
        yes = {"passed": True}
        review = self.unrendered(yes, yes, score=90)
        self.assertGreater(review["axes"][2]["score"], 14)
        code, out = self.finalize(review)
        self.assertEqual(code, 3, out)
        self.assertIn("ax2", out)
        self.assertEqual(self.finalize(dict(review, limitations=[]))[0], 0)  # 画像を見た点検には掛けない
        review["axes"][2]["score"] = 14
        self.assertEqual(self.finalize(review)[0], 0)
        rv = write_json(self.d, "r.json", review)
        code, out = run(os.path.join(REVIEW_SCRIPTS, "finalize_review.py"), "--deck", "C:/d/a.pptx", "--auto", self.auto, "--review", rv,
                        "--practices", self.practices, "--clarity", self.clarity, "--score-mode", "derived")
        self.assertEqual(json.loads(out[out.index("{"):])["score"], 94, out)  # 20 点の軸 4 つと 14 点
        with open(os.path.join(SKILLS, "slide-clarity-review", "criteria", "clarity.json"), encoding="utf-8") as f:
            caps = {a["id"]: a["unrendered_max"] for a in json.load(f)["axes"] if "unrendered_max" in a}
        self.assertEqual(caps, {"ax-design": 14, "ax-legibility": 14})

    def test_saying_nothing_is_unrendered_is_not_unrendered(self):
        """1 項目の全体が「描画未確認の箇所は無い」なら、画像を全部見た点検。上限を掛けず、undetermined も使わせない（CR-221）。
        ほかの書き方で「描画未確認」を含む物は、どれも未確認として扱う。言い方を見分けると、一部だけ見ていない点検で
        上限が外れ、黙って高い点が通る（CR-236）。"""
        self.clarity = write_json(self.d, "c.json", {"axes": [
            {"id": i, "weight": 20, "unrendered_max": 14, "practices": ["fx-llm-must", "fx-llm-should"]} for i in AXIS_IDS]})
        yes, cannot = {"passed": True}, {"undetermined": True, "reason": "画像が無い"}
        for notes in (("描画未確認の箇所は無い",), (" 描画未確認の箇所は無い。 ", "折り返しは描画ソフトの差かもしれない")):
            with self.subTest(notes):
                code, out = self.finalize(self.unrendered(yes, yes, score=90, notes=notes))
                self.assertEqual(code, 0, out)
                self.assertEqual(self.finalize(self.unrendered(cannot, yes, notes=notes))[0], 3)
        for notes in (("描画未確認",), ("描画ソフトが無いため描画未確認",), ("スライド 3 以外に描画未確認の箇所は無い",),
                      ("スライド 3 を除き、描画未確認の箇所は無い",), ("本編には描画未確認の箇所は無い",),
                      ("描画未確認の箇所は無い。ただしスライド 3 は見ていない",), ("描画未確認の箇所は無いとは言えない",),
                      ("描画未確認のため画像はない",), ("描画未確認なし",), ("描画未確認の箇所は無い", "描画未確認: スライド 3")):
            with self.subTest(notes):
                code, out = self.finalize(self.unrendered(yes, yes, score=90, notes=notes))
                self.assertEqual(code, 3, out)
                self.assertIn("14", out)
                self.assertIn(notes[-1], out)  # 点を下げるのでなく、書き方を直せばよい時に気づける
        # 一部だけ見ていない点検は、上限の中の点なら通り、見ていない分は undetermined にできる
        partly = ("描画未確認: スライド 3",)
        self.assertEqual(self.finalize(self.unrendered(yes, yes, score=69, notes=partly))[0], 1)  # 80 点に届かない FAIL。形は正しい
        self.assertEqual(self.finalize(self.unrendered(cannot, yes, score=69, notes=partly))[0], 4)

    def test_messages_cover_partly_unseen_deck(self):
        """出し直しの理由の文が、画像を渡せない点検だけでなく、見ていないスライドがある点検も挙げる（CR-241）。"""
        self.clarity = write_json(self.d, "c.json", {"axes": [
            {"id": i, "weight": 20, "unrendered_max": 14, "practices": ["fx-llm-must", "fx-llm-should"]} for i in AXIS_IDS]})
        yes, cannot = {"passed": True}, {"undetermined": True, "reason": "スライド 3 を見ていない"}
        for name, review in (("cap", self.unrendered(yes, yes, score=90, notes=("描画未確認: スライド 3",))),
                             ("undetermined", self.unrendered(cannot, yes, notes=()))):
            with self.subTest(name):
                code, out = self.finalize(review)
                self.assertEqual(code, 3, out)
                self.assertIn("見ていないスライドがある点検", out)

    def test_known_must_failure_wins_over_undetermined(self):
        """画像が無くても分かる重大な違反は、欠けた答えがあっても不合格。"""
        cannot = {"undetermined": True, "reason": "画像が無い"}
        code, out = self.finalize(self.unrendered({"passed": False}, cannot, score=90))
        self.assertEqual(code, 1, out)
        self.auto = write_json(self.d, "a.json", {"violations": [
            {"practice_id": "fx-llm-must", "severity": "must", "slide": 1, "message": "x"}], "limitations": []})
        code, out = self.finalize(self.unrendered(cannot, {"passed": True}, score=90))
        self.assertEqual(code, 1, out)

    def test_undetermined_needs_unrendered_and_reason(self):
        """画像を見た点検で判断を避けた時と、理由が無い時は、出し直し。"""
        good = {"undetermined": True, "reason": "画像が無い"}
        for name, first, notes in (("rendered", good, ()), ("other limitation", good, ("色が取れない",)),
                                   ("no reason", {"undetermined": True}, ("描画未確認",)),
                                   ("false", dict(good, undetermined=False), ("描画未確認",)),
                                   ("with passed", dict(good, passed=True), ("描画未確認",)),
                                   ("with applicable", dict(good, applicable=False), ("描画未確認",))):
            with self.subTest(name):
                code, out = self.finalize(self.unrendered(first, {"passed": True}, notes=notes))
                self.assertEqual(code, 3, out)
                self.assertIn("undetermined", out)

    def test_incomplete_is_not_recorded(self):
        """記録すると、同じ版を画像つきで点検し直した PASS が、確定前の確認を通らなくなる。"""
        history = os.path.join(self.d, "history")
        rv = write_json(self.d, "r.json", self.unrendered({"undetermined": True, "reason": "画像が無い"}, {"passed": True}))
        code, out = run(os.path.join(REVIEW_SCRIPTS, "finalize_review.py"), "--deck", "C:/d/sales2025.pptx", "--auto", self.auto,
                        "--review", rv, "--practices", self.practices, "--clarity", self.clarity,
                        "--write", "--history-root", history)
        self.assertEqual(code, 4, out)
        self.assertIn("記録しない", out)
        self.assertFalse(os.path.exists(history))

    def test_T54_extract_includes_paragraphs(self):
        pptx = os.path.join(self.d, "good.pptx")
        build_pptx(pptx, "good")
        facts = os.path.join(self.d, "f.json")
        self.assertEqual(run(EXTRACT, pptx, "-o", facts)[0], 0)
        with open(facts, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["slides"][0]["paragraphs"], ["short body"])


# ================================================================ 点数の導出・text_blocks・日本語の機械検査（2026-11 追加）
JA_CHECK = os.path.join(SKILLS, "slide-japanese-review", "scripts", "check_ja_slide.py")
RENDER = os.path.join(REVIEW_SCRIPTS, "render_deck.py")


class CannotRunIsNotAVerdict(unittest.TestCase):
    """実行できなかった時は終了コード 2。1 は「違反あり」「FAIL」の意味なので、例外で落ちて 1 になると判定と取り違える（CR-112）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.missing = os.path.join(self.dir, "no-such-dir", "out.json")

    def assert_cannot_run(self, script, *args):
        code, text = run(script, *args)
        self.assertEqual(code, 2, text)
        self.assertIn("ERROR", text)

    def test_check_deck_missing_output_folder(self):
        facts = write_json(self.dir, "facts.json", {"slides": []})
        self.assert_cannot_run(CHECK, facts, "--practices", write_json(self.dir, "p.json", practices_doc()), "-o", self.missing)

    def test_check_deck_inputs_of_wrong_shape(self):
        """欄の無い JSON（別の file を渡した時など）を「違反なし」と読ませない。"""
        good = {"facts": {"slides": []}, "practices": practices_doc()}
        for key, value in (("facts", []), ("facts", {}), ("practices", {})):
            with self.subTest(key=key, value=value):
                doc = dict(good, **{key: value})
                self.assert_cannot_run(CHECK, write_json(self.dir, "facts.json", doc["facts"]),
                                       "--practices", write_json(self.dir, "p.json", doc["practices"]),
                                       "-o", os.path.join(self.dir, "out.json"))

    def test_catalog_without_scoring_fields_is_not_read(self):
        """採点の欄（ext）が無いカタログを「検査する項目が無い」と読むと、違反 0 件になる（CR-82）。"""
        bare = practices_doc()
        del bare["practices"][0]["ext"]
        pp = write_json(self.dir, "p.json", bare)
        self.assert_cannot_run(CHECK, write_json(self.dir, "facts.json", {"slides": []}), "--practices", pp,
                               "-o", os.path.join(self.dir, "out.json"))
        self.assert_cannot_run(VALIDATE, "deck-spec", write_json(self.dir, "spec.json", good_spec()), "--practices", pp)
        code, text = run(VALIDATE, "practices", pp)
        self.assertEqual(code, 1, text)
        self.assertIn("ext.severity missing", text)

    def test_broken_scoring_fields_are_not_read_as_no_violation(self):
        """機械の条件や重さの書き誤りを読み飛ばすと、違反なし・合格になる（CR-82）。"""
        clarity = {"axes": [{"id": "ax", "weight": 20, "practices": ["fx-a"]}]}
        cases = {"check": [{}, {"method": "Auto"}, {"method": "auto", "metric": "body_chars", "op": "max", "threshold": 1},
                           {"method": "auto", "scope": "deck", "metric": "body_char", "op": "max", "threshold": 1},
                           {"method": "auto", "scope": "deck", "metric": "body_chars", "op": "max"},
                           {"method": "auto", "scope": "deck", "metric": "body_chars", "op": "max", "threshold": True},
                           {"method": "auto", "scope": "deck", "metric": "body_chars", "op": "max", "threshold": float("nan")}],
                 "severity": ["MUST"],
                 "applies_when": [{"deck": {}}, {"deck": COND["deck"]}, {"rolein": ["content"]}, {"role_in": ["content"]}, ["content"]]}
        broken = [(key, value) for key, values in cases.items() for value in values]
        twice = practices_doc([auto("fx-a", "deck", "body_chars", "max", 1), practice("fx-a")])["practices"]  # 後の方が勝つと、前の重さが消える
        broken += [("practices", []), ("practices", twice)]
        facts = write_json(self.dir, "facts.json", {"slides": []})
        auto_results = write_json(self.dir, "auto.json", {"violations": [], "limitations": []})
        for key, value in broken:
            with self.subTest(key=key, value=value):
                doc = practices_doc([auto("fx-a", "deck", "body_chars", "max", 1)])
                if key == "practices":
                    doc["practices"] = value
                else:
                    doc["practices"][0]["ext"][key] = value
                pp = write_json(self.dir, "p.json", doc)
                self.assert_cannot_run(CHECK, facts, "--practices", pp, "-o", os.path.join(self.dir, "out.json"))
                self.assert_cannot_run(os.path.join(REVIEW_SCRIPTS, "finalize_review.py"), "--deck", facts, "--auto", auto_results,
                                       "--review", facts, "--practices", pp, "--clarity", write_json(self.dir, "c.json", clarity))

    def test_scripts_without_shared_modules(self):
        """_shared を写し忘れた環境。import の失敗も 1 にしない。"""
        folder = os.path.join(self.dir, "skills", "slide-clarity-review", "scripts")
        os.makedirs(folder)
        for name in ("check_deck.py", "extract_deck.py", "finalize_review.py", "gate.py"):
            shutil.copyfile(os.path.join(REVIEW_SCRIPTS, name), os.path.join(folder, name))
        shutil.copyfile(VALIDATE, os.path.join(folder, "validate_slide_data.py"))  # slide_checks.py だけが無い形
        for name in ("check_deck.py", "extract_deck.py", "finalize_review.py", "validate_slide_data.py"):
            with self.subTest(script=name), mock.patch.dict(os.environ, {"PYTHONIOENCODING": "cp932"}):
                self.assert_cannot_run(os.path.join(folder, name))

    def test_validate_slide_data_inputs_of_wrong_shape(self):
        """違反（1）とも合格（0）とも読ませない。欄の欠けは今までどおり違反（CR-217）。"""
        pp = write_json(self.dir, "p.json", practices_doc())
        for name, command, value, practices in (
                ("top is a list", "deck-spec", [], pp),
                ("slides is an object", "deck-spec", dict(good_spec(), slides={}), pp),
                ("slide is a string", "deck-spec", dict(good_spec(), slides=["x"]), pp),
                ("practices without the array", "deck-spec", good_spec(), write_json(self.dir, "empty.json", {})),
                ("top is a list", "clarity", [], pp),
                ("top is a list", "palette", [], None),
                ("slides is missing", "deck-spec", {k: v for k, v in good_spec().items() if k != "slides"}, pp),
                ("axes is missing", "clarity", {}, pp),
                ("roles is missing", "palette", {}, None),
                ("points is a string", "deck-spec", dict(good_spec(), slides=[good_slide(1, points="abc")]), pp),
                ("no practices to check with", "deck-spec", good_spec(), write_json(self.dir, "none.json", {"practices": []})),
                ("no arrays", "practices", {}, None),
                ("no practices", "practices", {"sources": [source()]}, None)):
            with self.subTest(command=command, name=name):
                self.assert_cannot_run(VALIDATE, command, write_json(self.dir, "in.json", value),
                                       *(["--practices", practices] if practices else []))
        spec = good_spec()
        del spec["goal"]
        code, text = run(VALIDATE, "deck-spec", write_json(self.dir, "in.json", spec), "--practices", pp)
        self.assertEqual(code, 1, text)
        self.assertIn("missing key: goal", text)

    def test_extract_deck_makes_output_folder(self):
        """手順の最初の script なので、作業フォルダが無ければ作る。作れない時は 2。"""
        pptx = os.path.join(self.dir, "a.pptx")
        build_pptx(pptx, "good")
        code, text = run(EXTRACT, pptx, "-o", self.missing)
        self.assertEqual(code, 0, text)
        self.assertTrue(os.path.isfile(self.missing))
        self.assert_cannot_run(EXTRACT, pptx, "-o", os.path.join(pptx, "sub", "out.json"))  # 親が file

    def test_render_deck_missing_deck(self):
        with mock.patch.dict(os.environ, {"SOFFICE": sys.executable, "PDFTOPPM": sys.executable}):
            self.assert_cannot_run(RENDER, os.path.join(self.dir, "none.pptx"), "-o", os.path.join(self.dir, "img"))

    def test_finalize_inputs_of_wrong_shape(self):
        empty = write_json(self.dir, "empty.json", {})
        self.assert_cannot_run(os.path.join(REVIEW_SCRIPTS, "finalize_review.py"), "--deck", empty, "--auto", empty,
                               "--review", empty, "--practices", empty, "--clarity", empty)


class DerivedScoring(unittest.TestCase):
    PRACTICES = [{"id": "fx-must", "severity": "must"}, {"id": "fx-should", "severity": "should"},
                 {"id": "fx-auto", "severity": "should"}]
    CLARITY = {"axes": [{"id": "ax0", "weight": 20, "practices": ["fx-must", "fx-should"]},
                        {"id": "ax1", "weight": 20, "practices": ["fx-auto"]},
                        {"id": "ax2", "weight": 20, "practices": []}]}

    def derive(self, violations, llm):
        import gate
        return {a["id"]: a for a in gate.derive_axes(violations, llm, self.PRACTICES, self.CLARITY)}

    def test_T62_penalties_by_severity_and_kind(self):
        llm = [{"practice_id": "fx-must", "passed": False}, {"practice_id": "fx-should", "passed": False}]
        few = [{"practice_id": "fx-auto", "slide": s} for s in (1, 2)]
        r = self.derive(few, llm)
        self.assertEqual((r["ax0"]["score"], r["ax1"]["score"], r["ax2"]["score"]), (11, 18, 20))
        self.assertEqual(r["ax0"]["basis"], ["fx-must(-6)", "fx-should(-3)"])
        self.assertEqual(r["ax1"]["basis"], ["fx-auto(-2)"])
        many = [{"practice_id": "fx-auto", "slide": s} for s in (1, 2, 3)]
        self.assertEqual(self.derive(many, [])["ax1"]["score"], 16)
        # 同じスライドの重複違反は 1 枚として数える
        dup = [{"practice_id": "fx-auto", "slide": 1}] * 3
        self.assertEqual(self.derive(dup, [])["ax1"]["score"], 18)

    def test_T63_score_never_below_zero(self):
        import gate
        clarity = {"axes": [{"id": "ax0", "weight": 5, "practices": ["fx-must", "fx-should"]}]}
        llm = [{"practice_id": "fx-must", "passed": False}, {"practice_id": "fx-should", "passed": False}]
        self.assertEqual(gate.derive_axes([], llm, self.PRACTICES, clarity)[0]["score"], 0)


class FinalizeScoreMode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.practices = write_json(self.d, "p.json", practices_doc(
            [practice("fx-llm-must", severity="must"), practice("fx-llm-should")]))
        self.clarity = write_json(self.d, "c.json", {"axes": [
            {"id": i, "weight": 20, "practices": ["fx-llm-must", "fx-llm-should"]} for i in AXIS_IDS]})
        self.auto = write_json(self.d, "a.json", {"violations": [], "limitations": []})

    def tearDown(self):
        self.tmp.cleanup()

    def finalize(self, review, *extra):
        rv = write_json(self.d, "r.json", review)
        code, out = run(os.path.join(REVIEW_SCRIPTS, "finalize_review.py"), "--deck", "C:/d/sales2025.pptx",
                        "--auto", self.auto, "--review", rv, "--practices", self.practices, "--clarity", self.clarity,
                        "--reviewed-at", "2026-10-30T10:00:00+09:00", *extra)
        return code, out, json.loads(out[out.index("{"):])

    def llm_should_fail(self):
        return [{"practice_id": "fx-llm-must", "passed": True}, {"practice_id": "fx-llm-should", "passed": False}]

    def test_T64_min_mode_caps_reviewer_score_at_derived(self):
        code, out, rec = self.finalize({"axes": axes_of(95), "llm_results": self.llm_should_fail(), "fixes": [], "story_findings": []})
        self.assertEqual(rec["score_mode"], "min")
        self.assertEqual(rec["derived_axis_scores"]["ax0"], 17)
        self.assertEqual(rec["reviewer_axis_scores"]["ax0"], 19)
        self.assertEqual(rec["score"], 85)
        self.assertEqual(rec["axis_basis"]["ax0"], ["fx-llm-should(-3)"])
        self.assertIn("導出点を採用した", rec["summary"])
        self.assertEqual(code, 0, out)

    def test_T65_min_mode_keeps_lower_reviewer_score(self):
        code, out, rec = self.finalize({"axes": axes_of(69), "llm_results": self.llm_should_fail(), "fixes": [], "story_findings": []})
        self.assertEqual(rec["score"], 69)
        self.assertNotIn("導出点を採用した", rec["summary"])
        self.assertEqual(code, 1, out)

    def test_T66_reviewer_mode_is_previous_behaviour(self):
        code, out, rec = self.finalize({"axes": axes_of(95), "llm_results": self.llm_should_fail(), "fixes": [], "story_findings": []},
                                       "--score-mode", "reviewer")
        self.assertEqual(rec["score"], 95)
        self.assertNotIn("axis_basis", rec)


class TextBlocksAndJapanese(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_T67_text_blocks_include_table_cells_in_position_order(self):
        pptx = os.path.join(self.d, "tg.pptx")
        build_pptx(pptx, "table_group")
        facts = os.path.join(self.d, "f.json")
        self.assertEqual(run(EXTRACT, pptx, "-o", facts)[0], 0)
        with open(facts, encoding="utf-8") as f:
            blocks = json.load(f)["slides"][0]["text_blocks"]
        self.assertEqual([b["kind"] for b in blocks], ["table", "text"])
        self.assertEqual(blocks[0]["rows"], [["aa", "bb"], ["cc", "dd"]])
        self.assertEqual(blocks[1]["paragraphs"], ["group text"])

    def ja(self, slides):
        facts = write_json(self.d, "facts.json", {"file": "x.pptx", "slide_count": len(slides), "slides": slides})
        out = os.path.join(self.d, "ja.json")
        code, text = run(JA_CHECK, facts, "-o", out)
        with open(out, encoding="utf-8") as f:
            return code, {x["check"] for x in json.load(f)["findings"]}, text

    def test_T68_ja_checks_detect_and_stay_quiet(self):
        bad = [{"no": 1, "title": "見出し", "text_blocks": [
                   {"kind": "text", "paragraphs": ["導入を進めます。", "効果が大きいことは確かである。", "TODO 数値を入れる"]},
                   {"kind": "table", "rows": [["(注) 半角", "（注）全角"]]}]},
               {"no": 2, "title": "次の見出し",
                "paragraphs": ["導入の効果を毎月確認しています。", "導入の効果を毎月確認しています。"]}]
        code, checks, text = self.ja(bad)
        self.assertEqual(code, 0, text)
        self.assertTrue({"mixed-register", "b2-candidate", "mixed-paren", "duplicate"} <= checks, checks)
        good = [{"no": 1, "title": "見出し", "text_blocks": [
                    {"kind": "text", "paragraphs": ["月次集計の自動化", "確認作業の削減"]}]}]
        code, checks, text = self.ja(good)
        self.assertEqual((code, checks), (0, set()), text)

    def test_T69_render_reports_missing_renderer_with_exit_2(self):
        env = dict(os.environ, SOFFICE=os.path.join(self.d, "none.exe"), PDFTOPPM=os.path.join(self.d, "none.exe"),
                   PATH=self.d)
        pptx = os.path.join(self.d, "g.pptx")
        build_pptx(pptx, "good")
        p = subprocess.run([sys.executable, "-S", RENDER, pptx, "-o", os.path.join(self.d, "img")], capture_output=True,
                           text=True, encoding="utf-8", env=env, cwd=self.d)
        if p.returncode == 0:
            self.skipTest("標準の導入先の描画ソフトで描画できた（欠落の再現はできない）")
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("描画未確認", p.stderr)

    def render(self, deck, pages, pdftoppm_error=None):
        """描画ソフトの代わりに、PDF と画像の file を置くだけの代役で main() を動かす。"""
        spec = importlib.util.spec_from_file_location("render_deck_under_test", RENDER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        def fake_run(cmd, **kw):
            if cmd[0] == "fake-soffice":
                with open(os.path.join(cmd[cmd.index("--outdir") + 1], "deck.pdf"), "wb") as f:
                    f.write(b"%PDF")
            else:
                for name in pages:
                    with open(os.path.join(os.path.dirname(cmd[-1]), name), "wb") as f:
                        f.write(b"new")
                # 本物と同じく、終了コードの失敗は check を付けた時だけ例外になる
                if pdftoppm_error is not None and (kw.get("check") or isinstance(pdftoppm_error, OSError)):
                    raise pdftoppm_error
        out, err = io.StringIO(), io.StringIO()
        img = os.path.join(self.d, "img")
        with mock.patch.object(mod, "find_soffice", lambda: "fake-soffice"), \
                mock.patch.object(mod, "find_pdftoppm", lambda: "fake-pdftoppm"), \
                mock.patch.object(mod.subprocess, "run", fake_run), \
                mock.patch.object(sys, "argv", ["render_deck.py", deck, "-o", img]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mod.main()
        return code, out.getvalue().splitlines(), err.getvalue(), img

    def test_render_lists_only_images_of_this_run(self):
        deck = os.path.join(self.d, "g.pptx")
        build_pptx(deck, "good")
        img = os.path.join(self.d, "img")
        os.makedirs(img)
        for name in ("slide-1.png", "slide-3.png"):  # 前の版は 3 枚、今の版は 2 枚
            with open(os.path.join(img, name), "wb") as f:
                f.write(b"old")
        code, lines, err, img = self.render(deck, pages=("slide-1.png", "slide-2.png"))
        self.assertEqual(code, 0, err)
        self.assertEqual([os.path.basename(x) for x in lines], ["slide-1.png", "slide-2.png"])
        for x in lines:
            with open(x, "rb") as f:
                self.assertEqual(f.read(), b"new")
        with open(os.path.join(img, "slide-3.png"), "rb") as f:
            self.assertEqual(f.read(), b"old")  # 出力先に前からある画像は消さない

    def test_render_returns_2_when_no_image_is_made(self):
        """SKILL.md のエラーの表は終了コード 2 を「画像化できない」として扱う。画像 0 枚を成功と読ませない。"""
        deck = os.path.join(self.d, "g.pptx")
        build_pptx(deck, "good")
        img = os.path.join(self.d, "img")
        os.makedirs(img)
        with open(os.path.join(img, "slide-1.png"), "wb") as f:
            f.write(b"old")  # 前の版の画像があっても、今回の画像とは数えない
        code, lines, err, _ = self.render(deck, pages=())
        self.assertEqual((code, lines), (2, []))
        self.assertIn("画像が 1 枚もできなかった", err)

    def test_render_returns_2_when_pdftoppm_fails(self):
        deck = os.path.join(self.d, "g.pptx")
        build_pptx(deck, "good")
        for e in (subprocess.CalledProcessError(1, "pdftoppm"), OSError("cannot run")):
            with self.subTest(e=e):
                code, lines, err, _ = self.render(deck, pages=("slide-1.png",), pdftoppm_error=e)
                self.assertEqual((code, lines), (2, []))
                self.assertIn("画像化に失敗", err)


# ================================================================ 適用条件のある観点・設計図 v2・機械検査の追加（2026-11 追加。T70〜）
FINALIZE = os.path.join(REVIEW_SCRIPTS, "finalize_review.py")
COND = {"deck": {"condition": "the deck shows examples"}}
TRIG = {"deck": {"condition": "the deck uses external sources",
                 "auto_trigger": {"any_of": [{"fact": "citation_marker_total", "op": ">=", "value": 1}]}}}


def build_pptx2(path, kind):
    """2026-11 追加の事実（空の枠・重なり・出典番号・章・表の高さ）を確かめる fixture。"""
    from pptx import Presentation
    from pptx.util import Inches, Pt
    prs = Presentation()
    blank, title_only, title_body = prs.slide_layouts[6], prs.slide_layouts[5], prs.slide_layouts[1]

    def tb(slide, text, left, top, width=4, height=1, size=18):
        box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
        box.text_frame.text = text
        for r in box.text_frame.paragraphs[0].runs:
            r.font.size = Pt(size)
        return box

    def titled(title):
        s = prs.slides.add_slide(title_only)
        s.shapes.title.text = title
        return s

    if kind == "placeholders":       # slide1: 本文の枠が空 / slide2: 本文の枠に文字あり
        s1 = prs.slides.add_slide(title_body)
        s1.shapes.title.text = "Empty body"
        s2 = prs.slides.add_slide(title_body)
        s2.shapes.title.text = "Filled body"
        s2.placeholders[1].text = "body text"
    elif kind == "overlap":          # slide1: 文字と表が部分的に重なる / slide2: 包含 / slide3: 文字の無い地の上の文字
        from pptx.enum.shapes import MSO_SHAPE
        s1 = prs.slides.add_slide(blank)
        tb(s1, "partly covered text", 1, 1, 4, 2)
        tbl = s1.shapes.add_table(2, 2, Inches(3), Inches(2), Inches(4), Inches(2)).table
        tbl.cell(0, 0).text = "x"
        s2 = prs.slides.add_slide(blank)
        tb(s2, "outer card text", 1, 1, 6, 4)
        tb(s2, "inner", 2, 2, 2, 1)
        s3 = prs.slides.add_slide(blank)
        s3.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(1), Inches(1), Inches(4), Inches(3))
        tb(s3, "text on a plain box", 1.5, 1.5, 4, 2)
    elif kind == "citations":
        s1 = titled("Sales grew")
        tb(s1, "Sales grew last year [1]", 1, 2)
        s2 = titled("Code sample")
        tb(s2, "value = items[1];", 1, 2)
        s3 = titled("Located claim")
        tb(s3, "Costs fell [2]", 1, 2)
        tb(s3, "出典: https://example.com/a", 1, 4)
        s4 = titled("References")
        tb(s4, "[3] Example report, 2025", 1, 2)
        s5 = titled("Listed claim")
        tb(s5, "Usage doubled [3]", 1, 2)
        s6 = titled("Linked claim")
        box = tb(s6, "See the report", 1, 2)
        box.text_frame.paragraphs[0].runs[0].hyperlink.address = "https://example.com/report"
    elif kind == "sections":         # 章 2 つ。「承認」「フロー」が両方の章の見出しに出る
        for t in ("承認フローの基本", "見積もりの作り方", "納品の段取り", "承認フローの例外"):
            titled(t)
        from pptx.oxml import parse_xml
        ids = [s.slide_id for s in prs.slides]
        p14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
        secs = "".join('<p14:section name="%s" id="{%08d-0000-0000-0000-000000000000}"><p14:sldIdLst>%s</p14:sldIdLst></p14:section>'
                       % (n, i, "".join('<p14:sldId id="%d"/>' % x for x in grp))
                       for i, (n, grp) in enumerate((("A", ids[:2]), ("B", ids[2:]))))
        ext = parse_xml('<p:extLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:p14="%s">'
                        '<p:ext uri="{521415D9-36F7-43E2-AB2F-B90AF26B5E84}"><p14:sectionLst>%s</p14:sectionLst></p:ext>'
                        '</p:extLst>' % (p14, secs))
        prs.part._element.append(ext)
    elif kind == "two_slides":
        titled("承認フローの基本")
        titled("承認フローの例外")
    elif kind == "table_overflow":   # 狭い列に長い文 → 推定の高さが下の図形を超える
        s1 = prs.slides.add_slide(blank)
        frame = s1.shapes.add_table(1, 1, Inches(1), Inches(4), Inches(2), Inches(1))
        cell = frame.table.cell(0, 0)
        cell.text = "あ" * 60
        cell.text_frame.paragraphs[0].runs[0].font.size = Pt(18)
        tb(s1, "note below the table", 1, 5.2, 4, 0.5)
    prs.save(path)


class DeckConditionFormat(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def v(self, *ps):
        return run(VALIDATE, "practices", write_json(self.d, "p.json", practices_doc(list(ps))))

    def test_T70_applies_when_deck_format(self):
        self.assertEqual(self.v(practice("fx-a", applies_when=COND), practice("fx-b", applies_when=TRIG))[0], 0)
        for bad, msg in (({"deck": {"condition": " "}}, "applies_when.deck.condition missing"),
                         ({"deck": {"condition": "c", "auto_trigger": {"any_of": [{"fact": "zzz", "op": ">=", "value": 1}]}}},
                          "auto_trigger unknown fact: zzz"),
                         ({"deck": {"condition": "c", "auto_trigger": {"any_of": [{"fact": "slide_count", "op": "<", "value": 1}]}}},
                          "auto_trigger unknown op: <"),
                         ({"deck": {"condition": "c", "auto_trigger": {"any_of": [{"fact": "slide_count", "op": ">=", "value": "8"}]}}},
                          "auto_trigger value must be a number"),
                         ({"deck": {"condition": "c", "auto_trigger": {"any_of": [{"fact": "slide_count", "op": ">=", "value": float("nan")}]}}},
                          "auto_trigger value must be a number"),
                         ({"deck": {"condition": "c", "extra": 1}}, "applies_when.deck unknown key: extra")):
            code, out = self.v(practice("fx-a", applies_when=bad))
            self.assertEqual(code, 1, out)
            self.assertIn(msg, out)
        code, out = self.v(auto("fx-auto", "deck", "body_chars", "max", 200, applies_when=COND))
        self.assertEqual(code, 1)
        self.assertIn("applies_when.deck is only for llm practices", out)
        # 既存の applies_when（スライド単位）は deck の検査に影響しない
        self.assertEqual(self.v(auto("fx-cs", "deck-spec", "content_source_present", "required",
                                     applies_when={"evidence_type_not_in": ["opinion"]}))[0], 0)

    def test_slide_condition_vocabulary(self):
        """値の書き誤りで、どのスライドにも当たらない項目になる（CR-82）。"""
        for cond in ({"role_in": ["Content"]}, {"role_in": []}, {"role_in": "content"}, {"evidence_type_not_in": ["opinions"]}):
            with self.subTest(cond):
                code, out = self.v(auto("fx-a", "deck-spec", "focal_element_present", "required", applies_when=cond))
                self.assertEqual(code, 1, out)
                self.assertIn("fx-a: applies_when.%s must be a list of known values" % next(iter(cond)), out)

    def test_T71_new_deck_metrics_accepted(self):
        ps = [auto("fx-empty", "deck", "empty_placeholder_count", "max", 0),
              auto("fx-overlap", "deck", "partial_overlap_count", "max", 0)]
        self.assertEqual(self.v(*ps)[0], 0)


class ExtractNewFacts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def facts(self, kind):
        pptx = os.path.join(self.d, kind + ".pptx")
        build_pptx2(pptx, kind)
        out = os.path.join(self.d, kind + ".json")
        code, text = run(EXTRACT, pptx, "-o", out)
        self.assertEqual(code, 0, text)
        with open(out, encoding="utf-8") as f:
            return json.load(f)

    def check(self, kind, practices=None):
        f = os.path.join(self.d, kind + ".json")
        self.facts(kind)
        pp = write_json(self.d, "p.json", practices_doc(practices or [
            auto("fx-empty", "deck", "empty_placeholder_count", "max", 0),
            auto("fx-overlap", "deck", "partial_overlap_count", "max", 0)]))
        out = os.path.join(self.d, kind + ".auto.json")
        code, text = run(CHECK, f, "--practices", pp, "-o", out)
        with open(out, encoding="utf-8") as fh:
            return code, json.load(fh), text

    def test_T72_empty_placeholder(self):
        f = self.facts("placeholders")
        self.assertEqual([s["empty_placeholder_count"] for s in f["slides"]], [1, 0])
        self.assertEqual((f["slide_width"], f["slide_height"]), (10.0, 7.5))
        code, res, text = self.check("placeholders")
        self.assertEqual(code, 1, text)
        self.assertEqual([v["message"] for v in res["violations"]], ["slide 1: fx-empty violated (1 > 0)"])
        self.assertEqual([(c["kind"], c["slide"]) for c in res["candidates"]], [("empty_placeholder", 1)])

    def test_T73_partial_overlap_excludes_containment_and_textless_shapes(self):
        f = self.facts("overlap")
        self.assertEqual([s["partial_overlap_count"] for s in f["slides"]], [1, 0, 0])
        pair = f["slides"][0]["overlap_pairs"][0]
        self.assertEqual((pair["a"].split(":")[0], pair["b"].split(":")[0]), ("text", "table"))
        self.assertEqual(pair["ratio"], 0.25)
        self.assertTrue(any(x.startswith("group shapes not checked for overlap") for x in f["limitations"]))
        code, res, text = self.check("overlap")
        self.assertEqual([(c["kind"], c["slide"]) for c in res["candidates"]], [("partial_overlap", 1)])

    def test_T74_citations_locators_and_orphan_candidates(self):
        f = self.facts("citations")
        cm = [s["citation_markers"] for s in f["slides"]]
        self.assertEqual(cm[0]["markers"], ["[1]"])
        self.assertFalse(cm[0]["has_locator"])
        self.assertEqual(cm[1]["markers"], [])          # コードの中の番号は数えない
        self.assertEqual((cm[2]["url_text_count"], cm[2]["source_label_count"], cm[2]["has_locator"]), (1, 1, True))
        self.assertEqual(f["slides"][5]["hyperlinks"], ["https://example.com/report"])
        self.assertTrue(cm[5]["has_locator"])
        import slide_checks
        totals = slide_checks.deck_fact_totals(f)
        self.assertEqual((totals["citation_marker_total"], totals["hyperlink_total"], totals["url_text_total"],
                          totals["slide_count"], totals["section_count"]), (4, 1, 1, 6, 0))
        code, res, text = self.check("citations")
        orphans = [(c["slide"], c["detail"].split()[0]) for c in res["candidates"] if c["kind"] == "orphan_citations"]
        self.assertEqual(orphans, [(1, "[1]")])         # [3] は参考文献のページにある、[2] は同じページに所在がある

    def test_T75_sections_and_repeated_topic_terms(self):
        f = self.facts("sections")
        self.assertEqual([(s["name"], s["slides"]) for s in f["sections"]], [("A", [1, 2]), ("B", [3, 4])])
        code, res, text = self.check("sections")
        terms = sorted(c["detail"].split("'")[1] for c in res["candidates"] if c["kind"] == "repeated_topic_terms")
        self.assertEqual(terms, ["フロー", "承認"])
        code, res, text = self.check("two_slides")       # 章が無く、2 枚しか離れていない
        self.assertEqual([c for c in res["candidates"] if c["kind"] == "repeated_topic_terms"], [])

    def test_T76_candidates_do_not_change_exit_code(self):
        code, res, text = self.check("placeholders", [auto("fx-body", "deck", "body_chars", "max", 2000)])
        self.assertEqual((code, res["violations"]), (0, []), text)
        self.assertTrue(res["candidates"])
        code, res, text = self.check("sections")
        self.assertTrue(res["candidates"])
        self.assertEqual((code, res["violations"]), (0, []), text)

    def test_T77_table_overflow_candidate(self):
        f = self.facts("table_overflow")
        est = f["slides"][0]["table_estimates"][0]
        self.assertGreater(est["estimated_height"], est["frame_height"])
        self.assertFalse(est["font_assumed"])
        code, res, text = self.check("table_overflow")
        self.assertEqual([c["kind"] for c in res["candidates"]], ["table_overflow"])
        self.assertEqual(res["violations"], [])           # 候補は点数に入れない（表は枠の高さで重なりを判定）


class NotApplicable(unittest.TestCase):
    PRACTICES = [practice("fx-plain"), practice("fx-cond", applies_when=COND),
                 practice("fx-trig", applies_when=TRIG), practice("fx-must-cond", severity="must", applies_when=COND)]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.practices = write_json(self.d, "p.json", practices_doc(self.PRACTICES))
        self.clarity = write_json(self.d, "c.json", {"axes": [
            {"id": i, "weight": 20, "practices": [p["id"] for p in self.PRACTICES]} for i in AXIS_IDS]})
        self.auto = write_json(self.d, "a.json", {"violations": [], "limitations": []})

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def ok(**over):
        res = {p["id"]: {"practice_id": p["id"], "passed": True} for p in NotApplicable.PRACTICES}
        res.update(over)
        return list(res.values())

    @staticmethod
    def na(pid, reason="the deck has no examples"):
        return {"practice_id": pid, "applicable": False, "reason": reason}

    def finalize(self, llm, *extra, axes=None):
        rv = write_json(self.d, "r.json", {"axes": axes or axes_of(95), "llm_results": llm, "fixes": [], "story_findings": []})
        code, out = run(FINALIZE, "--deck", os.path.join(self.d, "none.pptx"), "--auto", self.auto, "--review", rv,
                        "--practices", self.practices, "--clarity", self.clarity,
                        "--reviewed-at", "2026-11-06T10:00:00+09:00", *extra)
        return code, out

    def facts(self, markers):
        return write_json(self.d, "f.json", {"slide_count": 2, "slides": [
            {"no": 1, "citation_markers": {"markers": markers, "url_text_count": 0, "source_label_count": 0,
                                           "has_locator": False}}]})

    def test_T78_only_conditional_practices_and_reason_required(self):
        import gate
        errs = gate.validate_llm_results(self.ok(**{"fx-plain": self.na("fx-plain")}), self.PRACTICES)
        self.assertIn("not applicable not allowed: fx-plain", errs)
        errs = gate.validate_llm_results(self.ok(**{"fx-cond": self.na("fx-cond", " ")}), self.PRACTICES)
        self.assertIn("reason required for not applicable: fx-cond", errs)
        bad = dict(self.na("fx-cond"), passed=True)
        self.assertIn("passed must be omitted when not applicable: fx-cond",
                      gate.validate_llm_results(self.ok(**{"fx-cond": bad}), self.PRACTICES))
        self.assertIn("applicable must be bool: fx-cond", gate.validate_llm_results(
            self.ok(**{"fx-cond": {"practice_id": "fx-cond", "applicable": "no", "reason": "r"}}), self.PRACTICES))
        self.assertEqual(gate.validate_llm_results(self.ok(**{"fx-cond": self.na("fx-cond")}), self.PRACTICES), [])
        code, out = self.finalize(self.ok(**{"fx-plain": self.na("fx-plain")}))
        self.assertEqual(code, 3, out)

    def test_T79_auto_trigger_is_checked_against_facts(self):
        llm = self.ok(**{"fx-trig": self.na("fx-trig", "no external sources")})
        code, out = self.finalize(llm)
        self.assertEqual(code, 3, out)
        self.assertIn("--facts required to mark fx-trig not applicable", out)
        code, out = self.finalize(llm, "--facts", self.facts(["[1]"]))
        self.assertEqual(code, 3, out)
        self.assertIn("fx-trig cannot be not applicable (auto_trigger holds: citation_marker_total >= 1)", out)
        code, out = self.finalize(llm, "--facts", self.facts([]))
        self.assertEqual(code, 0, out)
        code, out = self.finalize(llm, "--facts", self.auto)  # 別の JSON。条件が成り立たないと読んで通さない
        self.assertEqual(code, 2, out)

    def test_T80_not_applicable_is_not_penalized_and_recorded(self):
        import gate
        llm = self.ok(**{"fx-cond": self.na("fx-cond"), "fx-must-cond": self.na("fx-must-cond")})
        derived = gate.derive_axes([], llm, self.PRACTICES, {"axes": [{"id": "ax0", "weight": 20,
                                                                        "practices": ["fx-cond", "fx-must-cond"]}]})
        self.assertEqual((derived[0]["score"], derived[0]["basis"]), (20, []))
        g = gate.compute_gate([], llm, self.PRACTICES, axes_of(95))
        self.assertEqual(g["verdict"], "PASS")           # must の対象外は must の不合格に数えない
        code, out = self.finalize(llm)
        self.assertEqual(code, 0, out)
        rec = json.loads(out[out.index("{"):])
        self.assertEqual(rec["not_applicable"], [{"practice_id": "fx-cond", "reason": "the deck has no examples"},
                                                 {"practice_id": "fx-must-cond", "reason": "the deck has no examples"}])
        self.assertEqual(rec["derived_axis_scores"]["ax0"], 20)
        self.assertIn("対象外: fx-cond, fx-must-cond", rec["summary"])
        # 同じ観点を不合格にすると減点される（対象外と合格は同じ点、不合格だけが下がる）
        code, out = self.finalize(self.ok(**{"fx-cond": {"practice_id": "fx-cond", "passed": False}}))
        self.assertEqual(json.loads(out[out.index("{"):])["derived_axis_scores"]["ax0"], 17)

    def test_T81_citation_prefix(self):
        llm = self.ok(**{"fx-cond": self.na("fx-cond")})
        axes = axes_of(95)
        axes[0]["citations"] = ["[fx-cond] slide 4: the improved screen comes first"]
        self.assertEqual(self.finalize(llm, axes=axes)[0], 3)
        axes[0]["citations"] = ["[fx-zzz] slide 4: unknown"]
        code, out = self.finalize(self.ok(), axes=axes)
        self.assertEqual(code, 3, out)
        self.assertIn("unknown practice in citation prefix: fx-zzz", out)
        # カタログの ID は「presentation.assertion-title」の形。「.」で接頭辞と読めなくなると、照合されずに通る（CR-82）
        axes[0]["citations"] = ["[presentation.zzz] slide 4: unknown"]
        code, out = self.finalize(self.ok(), axes=axes)
        self.assertEqual(code, 3, out)
        self.assertIn("unknown practice in citation prefix: presentation.zzz", out)
        for ok_cite in ("[1] has no locator on slide 3", "slide 4: plain citation", "[fx-plain] slide 2: fine",
                        "[fig.2] slide 3: label", "[example.com] slide 5: source shown"):
            axes[0]["citations"] = [ok_cite]
            code, out = self.finalize(llm, axes=axes)
            self.assertEqual(code, 0, ok_cite + out)


class RecordHashAndHistory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.practices = write_json(self.d, "p.json", practices_doc(
            [practice("fx-llm-must", severity="must"), practice("fx-llm-should")]))
        self.clarity = write_json(self.d, "c.json", {"axes": [
            {"id": i, "weight": 20, "practices": ["fx-llm-must", "fx-llm-should"]} for i in AXIS_IDS]})
        self.auto = write_json(self.d, "a.json", {"violations": [], "limitations": []})
        self.deck = os.path.join(self.d, "deck.pptx")
        build_pptx(self.deck, "good")
        self.history = os.path.join(self.d, "history")

    def tearDown(self):
        self.tmp.cleanup()

    def finalize(self, deck, llm, *extra):
        rv = write_json(self.d, "r.json", {"axes": axes_of(90), "llm_results": llm, "fixes": [], "story_findings": []})
        return run(FINALIZE, "--deck", deck, "--auto", self.auto, "--review", rv, "--practices", self.practices,
                   "--clarity", self.clarity, "--reviewed-at", "2026-11-06T10:00:00+09:00", *extra)

    def saved(self):
        folder = os.path.join(self.history, "slide-clarity-review")
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def test_T82_sha256_in_record_or_hash_not_computed(self):
        code, out = self.finalize(self.deck, llm_ok())
        rec = json.loads(out[out.index("{"):])
        with open(self.deck, "rb") as f:
            self.assertEqual(rec["target"]["sha256"], hashlib.sha256(f.read()).hexdigest())
        self.assertEqual(rec["not_applicable"], [])
        self.assertNotIn("hash not computed", rec["summary"])
        code, out = self.finalize(os.path.join(self.d, "missing.pptx"), llm_ok())
        self.assertEqual(code, 0, out)                     # 読めなくても終了コードは変えない
        rec = json.loads(out[out.index("{"):])
        self.assertIsNone(rec["target"]["sha256"])
        self.assertIn("hash not computed", rec["summary"])

    def test_T83_history_root_and_verify_latest(self):
        code, out = self.finalize(self.deck, llm_ok(), "--write", "--history-root", self.history)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.saved()), 1)
        self.assertRegex(self.saved()[0], r"^\d{8}-\d{6}__slide-clarity-deck-deck\.json$")
        code, out = run(FINALIZE, "--verify-latest", self.deck, "--history-root", self.history)
        self.assertEqual(code, 0, out)
        self.assertIn("PASS record found", out)
        other = os.path.join(self.d, "other.pptx")
        build_pptx(other, "dense")
        code, out = run(FINALIZE, "--verify-latest", other, "--history-root", self.history)
        self.assertEqual(code, 1, out)
        self.assertIn("no record for this version", out)
        fail = [{"practice_id": "fx-llm-must", "passed": False}, {"practice_id": "fx-llm-should", "passed": True}]
        self.assertEqual(self.finalize(other, fail, "--write", "--history-root", self.history)[0], 1)
        code, out = run(FINALIZE, "--verify-latest", other, "--history-root", self.history)
        self.assertEqual(code, 1, out)
        self.assertIn("only FAIL", out)
        # 採点の引数と一緒には使えない（終了コード 2）。採点の必須引数が欠けても 2
        self.assertEqual(run(FINALIZE, "--verify-latest", self.deck, "--deck", self.deck)[0], 2)
        self.assertEqual(run(FINALIZE, "--verify-latest", self.deck, "--write")[0], 2)
        self.assertEqual(run(FINALIZE, "--deck", self.deck)[0], 2)

    def test_fail_record_keeps_undetermined(self):
        """画像なしの点検が重大な違反で不合格の時、判断できなかった観点も記録に残る（CR-217）。"""
        rv = write_json(self.d, "r.json", {"axes": axes_of(90), "fixes": [], "story_findings": [], "limitations": ["描画未確認"], "llm_results": [
            {"practice_id": "fx-llm-must", "passed": False}, {"practice_id": "fx-llm-should", "undetermined": True, "reason": "画像が無い"}]})
        code, out = run(FINALIZE, "--deck", self.deck, "--auto", self.auto, "--review", rv, "--practices", self.practices,
                        "--clarity", self.clarity, "--write", "--history-root", self.history)
        self.assertEqual(code, 1, out)
        with open(os.path.join(self.history, "slide-clarity-review", self.saved()[0]), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["undetermined"], [{"practice_id": "fx-llm-should", "reason": "画像が無い"}])

    def test_T145_default_write_without_utf8_mode(self):
        """--history-root 無しの --write（append_review_record.py へ stdin で渡す経路）が、UTF-8 モードでない Python
        （日本語版 Windows の既定）でも日本語を含む record を保存でき、--verify-latest がそれを見つける。"""
        import shutil
        repo = os.path.join(self.d, "repo")
        for sub in ("slide-clarity-review", "_shared"):
            shutil.copytree(os.path.join(SKILLS, sub), os.path.join(repo, ".claude", "skills", sub),
                            ignore=shutil.ignore_patterns("__pycache__"))
        fin = os.path.join(repo, ".claude", "skills", "slide-clarity-review", "scripts", "finalize_review.py")
        rv = write_json(self.d, "r.json", {"axes": axes_of(90), "llm_results": llm_ok(), "fixes": [], "story_findings": []})
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        env["PYTHONUTF8"] = "0"
        p = subprocess.run([sys.executable, "-S", fin, "--deck", self.deck, "--auto", self.auto, "--review", rv,
                            "--practices", self.practices, "--clarity", self.clarity,
                            "--reviewed-at", "2026-11-06T10:00:00+09:00", "--write"],
                           capture_output=True, text=True, encoding="utf-8", env=env)
        out = (p.stdout or "") + (p.stderr or "")
        self.assertEqual(p.returncode, 0, out)
        self.assertIn("saved: ", out)
        self.assertNotIn("REJECTED", out)
        code, out = run(fin, "--verify-latest", self.deck)
        self.assertEqual(code, 0, out)
        self.assertIn("PASS record found", out)

    def test_T84_both_save_paths_reject_the_same_invalid_record(self):
        import append_review_record
        import finalize_review
        bad = {"schema": "review-record/v1", "skill": "slide-clarity-review", "reviewed_at": "2026-11-06T10:00:00+09:00",
               "target": {"description": ""}, "verdict": "PASS", "summary": "s", "criteria": [{"id": "ax0"}]}
        self.assertTrue(append_review_record.validate(bad))
        path, errors = finalize_review.save_record(bad, self.history)
        self.assertIsNone(path)
        self.assertEqual(sorted(errors), sorted(append_review_record.validate(bad)))
        self.assertEqual(self.saved(), [])
        p = subprocess.run([sys.executable, "-S", os.path.join(HERE, "append_review_record.py"), "-"],
                           input=json.dumps(bad), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("REJECTED", p.stderr)

    # ---- 合否と理由の食い違い（CR-213）
    LLM_MUST_FAIL = [{"practice_id": "fx-llm-must", "passed": False}, {"practice_id": "fx-llm-should", "passed": True}]

    def put(self, name, **changes):
        """同じ版の記録を、道具を通さずに置き場へ置く。"""
        with open(self.deck, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        rec = {"schema": "review-record/v1", "skill": "slide-clarity-review", "reviewed_at": "2026-11-06T10:00:00+09:00",
               "target": {"description": "d", "sha256": digest}, "verdict": "PASS", "summary": "s"}
        rec.update(changes)
        os.makedirs(os.path.join(self.history, "slide-clarity-review"), exist_ok=True)
        return write_json(os.path.join(self.history, "slide-clarity-review"), name, rec)

    def verify(self):
        return run(FINALIZE, "--verify-latest", self.deck, "--history-root", self.history)

    def test_verify_rejects_a_version_with_both_pass_and_fail(self):
        for first, second in ((llm_ok(), self.LLM_MUST_FAIL), (self.LLM_MUST_FAIL, llm_ok())):
            with self.subTest(first_passes=first[0]["passed"]):
                self.history = tempfile.mkdtemp(dir=self.d)
                self.finalize(self.deck, first, "--write", "--history-root", self.history)
                self.finalize(self.deck, second, "--write", "--history-root", self.history)
                self.assertEqual(len(self.saved()), 2)
                code, out = self.verify()
                self.assertEqual(code, 1, out)
                self.assertIn("FAIL", out)

    def test_verify_rejects_and_names_records_it_cannot_read(self):
        for name, text in (("broken.json", "{"), ("array.json", "[]"), ("text-target.json", '{"target": "x"}')):
            with self.subTest(name):
                self.history = tempfile.mkdtemp(dir=self.d)
                self.put("a.json")
                with open(os.path.join(self.history, "slide-clarity-review", name), "w", encoding="utf-8") as f:
                    f.write(text)
                code, out = self.verify()
                self.assertEqual(code, 1, out)
                self.assertIn(name, out)
                self.assertNotIn("Traceback", out)

    def test_verify_still_accepts_an_old_form_pass(self):
        self.put("a.json")
        code, out = self.verify()
        self.assertEqual(code, 0, out)

    def test_verify_does_not_count_a_pass_with_blocking_findings(self):
        self.put("a.json", blocking_findings=["must violation: x"])
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("no PASS record", out)

    def test_record_carries_the_gate_reasons_as_blocking_findings(self):
        low = [dict(a, score=10) for a in axes_of(90)]
        for llm, axes, expected in ((llm_ok(), None, []), (self.LLM_MUST_FAIL, None, ["llm must not passed: fx-llm-must"]),
                                    (llm_ok(), low, ["score 50 < 80 (rank D)"])):
            with self.subTest(expected=expected):
                self.history = tempfile.mkdtemp(dir=self.d)
                rv = write_json(self.d, "r2.json", {"axes": axes or axes_of(90), "llm_results": llm, "fixes": [], "story_findings": []})
                code, out = run(FINALIZE, "--deck", self.deck, "--auto", self.auto, "--review", rv, "--practices", self.practices,
                                "--clarity", self.clarity, "--score-mode", "reviewer", "--write", "--history-root", self.history)
                self.assertEqual(code, 1 if expected else 0, out)
                self.assertIn("saved: ", out)
                (name,) = self.saved()
                path = os.path.join(self.history, "slide-clarity-review", name)
                with open(path, encoding="utf-8") as f:
                    self.assertEqual(json.load(f).get("blocking_findings"), expected)

    def test_malformed_reviewer_output_is_3_and_saves_nothing(self):
        good = {"axes": axes_of(90), "llm_results": llm_ok(), "fixes": [], "story_findings": []}
        story = [{"slide": 1, "kind": "tangent", "problem": "\ud800", "fix": "f"}]
        bad_id = [dict(axes_of(90)[0], id=["x"])] + axes_of(90)[1:]
        bad_pid = [dict(llm_ok()[0], practice_id=["x"])] + llm_ok()[1:]
        cases = {
            "same key twice": json.dumps(good).replace('"passed": true', '"passed": false, "passed": true', 1),
            "not json": "{", "too deep": "[" * 100000 + "]" * 100000, "array": "[]",
            "axes is text": json.dumps(dict(good, axes="x")), "llm_results item is text": json.dumps(dict(good, llm_results=["x"])),
            "axis id is a list": json.dumps(dict(good, axes=bad_id)), "practice_id is a list": json.dumps(dict(good, llm_results=bad_pid)),
            "not encodable": json.dumps(dict(good, story_findings=story)),
        }
        self.assertIn('"passed": false, "passed": true', cases["same key twice"])
        for name, text in cases.items():
            with self.subTest(name):
                code, out = self.finalize_text(text.encode("utf-8"))
                self.assertEqual(code, 3, out[-300:])
                self.assertNotIn("Traceback", out)
                self.assertEqual(self.saved(), [])

    def test_unreadable_reviewer_file_is_still_2(self):
        for name, data in (("not utf-8", b'{"x": "\xff"}'), ("missing", None)):
            with self.subTest(name):
                code, out = self.finalize_text(data)
                self.assertEqual(code, 2, out)
                self.assertEqual(self.saved(), [])

    def finalize_text(self, data):
        path = os.path.join(self.d, "raw.json")
        if data is None:
            path = os.path.join(self.d, "missing.json")
        else:
            with open(path, "wb") as f:
                f.write(data)
        return run(FINALIZE, "--deck", self.deck, "--auto", self.auto, "--review", path, "--practices", self.practices,
                   "--clarity", self.clarity, "--write", "--history-root", self.history)

    def test_save_failure_is_2_even_for_a_passing_deck(self):
        blocked = write_json(self.d, "file.json", {})
        code, out = self.finalize(self.deck, llm_ok(), "--write", "--history-root", blocked)
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)

    def test_git_ignores_review_records_but_not_skill_review_records(self):
        repo = os.path.dirname(os.path.dirname(SKILLS))
        try:
            inside = subprocess.run(["git", "-C", repo, "rev-parse", "--is-inside-work-tree"], capture_output=True).returncode == 0
        except OSError:
            inside = False
        if not inside:
            self.skipTest("git の作業ツリーでない")

        def ignored(path):
            return subprocess.run(["git", "-C", repo, "check-ignore", "-q", "--no-index", path]).returncode == 0
        for skill in ("slide-clarity-review", "research-deliverable-review", "source-verification-scan",
                      "staged-investigation-workflow", "mcp-server-review"):
            self.assertTrue(ignored(".claude/review-history/%s/x.json" % skill), skill)
        self.assertFalse(ignored(".claude/review-history/skill-review/slide-clarity-review/x.json"))


class DeckSpecV2(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def spec(self, spec):
        pp = write_json(self.d, "p.json", practices_doc(fx_deck_practices()))  # 新しい観点の practice は無い
        return run(VALIDATE, "deck-spec", write_json(self.d, "s.json", spec), "--practices", pp)

    @staticmethod
    def v2(**top):
        s = good_spec()
        s["spec_version"] = 2
        for sl in s["slides"]:
            if sl["role"] == "content":
                sl["intent"] = "show how the numbers changed in the trial"
        s.update(top)
        return s

    def test_T85_v1_is_unchanged_and_empty_source_list_is_missing(self):
        s = good_spec()
        self.assertNotIn("intent", s["slides"][1])
        self.assertEqual(self.spec(s)[0], 0)                       # v1: 構造の検査は動かない
        s["slides"][1]["example"] = {"id": "e1", "steps": ["after"]}
        self.assertEqual(self.spec(s)[0], 0)
        for empty in ([], ["", " "]):
            s = good_spec()
            s["slides"][2]["content_source"] = empty
            code, out = self.spec(s)
            self.assertEqual(code, 1, empty)
            self.assertIn("slide 3: fx-content-source violated (content_source_present required)", out)
        s = good_spec()
        s["slides"][2]["content_source"] = ["https://example.com/a", "https://example.com/b"]
        self.assertEqual(self.spec(s)[0], 0)
        s["spec_version"] = 4
        self.assertIn("invalid spec_version (1, 2 or 3)", self.spec(s)[1])

    def test_T86_v2_intent_required_on_content_only(self):
        self.assertEqual(self.spec(self.v2())[0], 0)
        s = self.v2()
        s["slides"][1]["intent"] = " "
        code, out = self.spec(s)
        self.assertEqual(code, 1)
        self.assertIn("slide 2: intent missing (purpose-and-premise)", out)
        self.assertNotIn("slide 1: intent", out)
        s = self.v2()
        s["slides"][1]["content_source"] = ["https://example.com/a", ""]
        self.assertIn("slide 2: content_source has an empty entry (source-locator-visible)", self.spec(s)[1])

    def test_T87_v2_sections(self):
        s = self.v2(sections=[{"id": "s1", "theme": "Approval steps"}, {"id": "s2", "theme": "approval  steps"}])
        s["slides"][1]["section"] = "s9"
        code, out = self.spec(s)
        self.assertEqual(code, 1)
        self.assertIn("sections: duplicate theme 'approval  steps' in s1 and s2 (one-topic-one-place)", out)
        self.assertIn("slide 2: unknown section s9 (one-topic-one-place)", out)
        s = self.v2(sections=[{"id": "s1", "theme": "Approval steps"}, {"id": "s2", "theme": "Cost"}])
        s["slides"][1]["section"] = "s1"
        self.assertEqual(self.spec(s)[0], 0)

    def test_T88_v2_examples(self):
        def with_examples(e2, e3):
            s = self.v2()
            s["slides"][1]["example"], s["slides"][2]["example"] = e2, e3
            return s
        good = with_examples({"id": "e1", "pattern": "before-after", "steps": ["before", "result"],
                              "conditions": "ten offices, one month", "cause": "new form"},
                             {"id": "e1", "steps": ["after", "effect"], "effect": "inquiries halved",
                              "cause": "new form"})
        self.assertEqual(self.spec(good)[0], 0, self.spec(good)[1])
        cases = [
            (with_examples({"id": "e1", "pattern": "before-after", "steps": ["after"]},
                           {"id": "e1", "steps": ["before", "result"], "conditions": "c", "effect": "x"}),
             "example e1: before must come before after (before-after-order)"),
            (with_examples({"id": "e1", "pattern": "good-bad", "steps": ["before", "after"]}, None),
             "example e1: effect missing (before-after-order)"),
            (with_examples({"id": "e1", "pattern": "before-after", "steps": ["before", "after"], "effect": "x"}, None),
             "example e1: result required for before-after (before-after-order)"),
            (with_examples({"id": "e1", "pattern": "good-bad", "steps": ["before"], "cause": "form"},
                           {"id": "e1", "steps": ["after"], "effect": "x", "cause": "reviewer"}),
             "example e1: multiple causes (one-example-one-cause)"),
            (with_examples({"id": "e1", "pattern": "before-after", "steps": ["before", "result"]},
                           {"id": "e1", "steps": ["after"], "effect": "x"}),
             "slide 2: example e1 conditions missing (example-matches-conditions)"),
        ]
        for spec, msg in cases:
            code, out = self.spec(spec)
            self.assertEqual(code, 1, msg)
            self.assertIn(msg, out)
        # good-bad では result を求めない
        ok = with_examples({"id": "e1", "pattern": "good-bad", "steps": ["before", "after"], "effect": "x"}, None)
        self.assertEqual(self.spec(ok)[0], 0)

    def test_T89_v2_exhibits(self):
        s = self.v2(exhibits=[{"id": "x1", "kind": "config", "full_text_at": 9}, {"id": "x2", "kind": "prompt"}])
        s["slides"][1]["exhibit_ref"] = "x3"
        code, out = self.spec(s)
        self.assertEqual(code, 1)
        self.assertIn("exhibit x1: full_text_at slide 9 not found (reproducible-material-complete)", out)
        self.assertIn("exhibit x2: full_text_at missing (reproducible-material-complete)", out)
        self.assertIn("slide 2: unknown exhibit x3 (reproducible-material-complete)", out)
        s = self.v2(exhibits=[{"id": "x1", "kind": "config", "full_text_at": "handout: settings file"}])
        s["slides"][1]["exhibit_ref"] = ["x1"]
        self.assertEqual(self.spec(s)[0], 0)

    def test_T90_v2_appendix_order_and_reference_section(self):
        def deck(roles):
            s = self.v2()
            slides = []
            for i, r in enumerate(roles, 1):
                role, _, kind = r.partition(":")
                sl = good_slide(i, role, intent="i")
                if kind:
                    sl["kind"] = kind
                if role in ("closing", "section", "appendix"):
                    sl.update(evidence_type="proposal", content_source=None, focal_element="title")
                slides.append(sl)
            s["slides"] = slides
            return self.spec(s)
        self.assertEqual(deck(["content", "closing", "section:reference", "appendix", "appendix"])[0], 0)
        for roles, msg in (
                (["content", "closing", "appendix", "content"], "slide 4: content after appendix (main-before-reference)"),
                (["content", "appendix", "closing"], "closing must come before the first appendix (main-before-reference)"),
                (["content", "closing", "section:reference"], "slide 3: reference section without appendix"),
                (["content", "section:reference", "closing", "appendix"],
                 "slide 2: reference section must be after the last closing and before the first appendix"),
                (["content:main", "closing"], "slide 1: kind is only for role section")):
            code, out = deck(roles)
            self.assertEqual(code, 1, roles)
            self.assertIn(msg, out)

    def test_T91_v2_glossary_first_use(self):
        s = self.v2(glossary=[{"term": "Sales", "definition": "revenue", "first_slide": 3}])
        code, out = self.spec(s)
        self.assertEqual(code, 1)
        self.assertIn("glossary 'Sales': used on slide 1 before first_slide 3 (terms-and-references)", out)
        s = self.v2(glossary=[{"term": "Sales", "definition": "revenue", "first_slide": 1}])
        self.assertEqual(self.spec(s)[0], 0)
        s = self.v2(glossary=[{"term": "Sales", "first_slide": 1}])
        self.assertIn("glossary: term, definition and first_slide required", self.spec(s)[1])


class PlannerExample(unittest.TestCase):
    def test_minimal_example_passes_the_newest_checks(self):
        """SKILL.md の最小の例は写して使われる。古い版の形だと、新しい検査を受けずに合格する（CR-217）。"""
        with open(os.path.join(SKILLS, "slide-composition-planner", "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        section = text[text.index("### 最小の例"):]
        spec = json.loads(section[section.index("```json") + 7:].split("```")[0])
        self.assertEqual(spec.get("spec_version"), 3)
        with tempfile.TemporaryDirectory() as d:
            code, out = run(VALIDATE, "deck-spec", write_json(d, "spec.json", spec),
                            "--practices", os.path.join(SKILLS, "_shared", "slide-best-practices.json"))
        self.assertEqual(code, 0, out)


# ================================================================ 公開リポジトリのポリシー
class PublicRepoPolicy(unittest.TestCase):
    TARGETS = ["slide-composition-planner", "slide-clarity-review", "slide-japanese-review", "_shared/slide-sources"]
    FILES = ["_shared/slide-best-practices.json", "_shared/scripts/slide_checks.py",
             "_shared/scripts/validate_slide_data.py"]

    def files(self):
        out = []
        for t in self.TARGETS:
            for root, _, names in os.walk(os.path.join(SKILLS, t)):
                out += [os.path.join(root, n) for n in names if n.endswith((".md", ".json", ".py"))]
        out += [os.path.join(SKILLS, f) for f in self.FILES if os.path.exists(os.path.join(SKILLS, f))]
        return out

    def test_T49_no_brand_hex_colors(self):
        pat = re.compile(r"#(?!(?:FFFFFF|000000)\b)[0-9A-Fa-f]{6}\b", re.I)  # 白・黒は中立色なので対象外
        for p in self.files():
            if p.endswith("palette.example.json") or os.path.basename(p) == "fetch-log.json":
                continue
            with open(p, encoding="utf-8") as f:
                self.assertIsNone(pat.search(f.read()), p)

    def test_T50_no_internal_skill_or_company_names(self):
        # 公開リポジトリに社名の綴りを残さないため、禁止語は分割して組み立てる（社内向け生成 skill 名・社名・略称が対象）
        pat = re.compile("|".join(["n" + "ec-", r"\b" + "N" + "EC" + r"\b", "日本" + "電気"]), re.I)
        for p in self.files():
            with open(p, encoding="utf-8") as f:
                self.assertIsNone(pat.search(f.read()), p)



# ================================================================ 設計図 v3・話の流れ（2026-11 追加）
def c3(no, section, supports, role="content", **kw):
    """v3 の本文スライド（intent 付き）。"""
    d = good_slide(no, role, section=section, intent="show what this slide is for")
    if supports is not None:
        d["supports"] = supports
    d.update(kw)
    return d


def v3_spec(slides=None, sections=None, takeaways=None, uses="spreadsheet and team chat"):
    s = good_spec()
    s["spec_version"] = 3
    s["sections"] = sections if sections is not None else [{"id": "s1", "theme": "Trial results"},
                                                          {"id": "s2", "theme": "Rollout plan"}]
    s["narrative"] = {"audience_profile": {"uses": uses},
                      "takeaways": takeaways if takeaways is not None else
                      [{"id": "t1", "text": "The trial cut manual work"}, {"id": "t2", "text": "Roll out next month"}]}
    s["slides"] = slides if slides is not None else [
        good_slide(1, "title", focal_element="title", evidence_type="opinion", content_source=None),
        c3(2, "s1", ["t1"]),
        c3(3, "s2", ["t2"], bridge="the trial numbers from chapter 1 set the rollout size"),
        good_slide(4, "closing", evidence_type="proposal", content_source=None, focal_element="title", section="s2")]
    return s


def agenda_slide(no, ids):
    d = good_slide(no, "agenda", evidence_type="list")
    if ids is not None:
        d["agenda_sections"] = ids
    return d


def renumber(slides):
    for i, sl in enumerate(slides, 1):
        sl["no"] = i
    return slides


class DeckSpecV3(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def spec(self, spec):
        pp = write_json(self.d, "p.json", practices_doc(fx_deck_practices()))
        code, out = run(VALIDATE, "deck-spec", write_json(self.d, "s.json", spec), "--practices", pp)
        self.assertNotIn("invalid spec_version", out)
        return code, out

    def bad(self, spec, *messages):
        code, out = self.spec(spec)
        self.assertEqual(code, 1, out)
        for m in messages:
            self.assertIn(m, out)
        return out

    def ok(self, spec):
        code, out = self.spec(spec)
        self.assertEqual(code, 0, out)

    def test_T120_valid_and_takeaway_count_bounds(self):
        self.ok(v3_spec())
        one = v3_spec(takeaways=[{"id": "t1", "text": "x"}])
        one["slides"][2]["supports"] = ["t1"]
        self.ok(one)
        three = v3_spec(takeaways=[{"id": "t1", "text": "x"}, {"id": "t2", "text": "y"}, {"id": "t3", "text": "z"}])
        three["slides"][2]["supports"] = ["t2", "t3"]
        self.ok(three)

    def test_T121_v2_checks_still_run(self):
        s = v3_spec()
        s["slides"][1]["intent"] = " "
        self.bad(s, "slide 2: intent missing (purpose-and-premise)")

    def test_T122_sections_required(self):
        s = v3_spec()
        del s["sections"]
        for sl in s["slides"]:
            sl.pop("section", None)
        self.bad(s, "sections missing (sections-v3)")
        self.bad(v3_spec(sections=[]), "sections missing (sections-v3)")
        for idx in (1, 3):                                   # content と closing
            s = v3_spec()
            del s["slides"][idx]["section"]
            self.bad(s, "slide %d: section missing (sections-v3)" % (idx + 1))

    def test_T123_audience_profile(self):
        self.bad(v3_spec(uses=" "), "narrative.audience_profile.uses missing (audience-profile)")
        s = v3_spec()
        s["narrative"]["audience_profile"].update({"knowledge": "", "question": ""})
        self.ok(s)

    def test_T124_takeaways(self):
        self.bad(v3_spec(takeaways=[]), "takeaways: count 0 not in 1..3 (takeaways)")
        four = [{"id": "t%d" % i, "text": "x"} for i in range(1, 5)]
        self.bad(v3_spec(takeaways=four), "takeaways: count 4 not in 1..3 (takeaways)")
        dup = [{"id": "t1", "text": "x"}, {"id": "t1", "text": "y"}]
        self.bad(v3_spec(takeaways=dup), "takeaways: duplicate id t1 (takeaways)")

    def test_T125_supports(self):
        s = v3_spec()
        del s["slides"][1]["supports"]
        self.bad(s, "slide 2: supports missing (supports-takeaway)")
        s = v3_spec()
        s["slides"][2]["supports"] = ["t9"]
        self.bad(s, "slide 3: supports unknown takeaway t9 (supports-takeaway)",
                 "takeaways: t2 not supported by any content slide (supports-takeaway)")
        # 脇道のスライド（どの takeaway も支えない）は本文に置けない。付録に移せば通る
        base = v3_spec()["slides"]
        s = v3_spec(slides=renumber(base[:3] + [c3(0, "s2", [], bridge="x"), base[3]]))
        self.bad(s, "slide 4: supports missing (supports-takeaway)")
        base = v3_spec()["slides"]
        s = v3_spec(slides=renumber(base[:4] + [c3(0, "s2", None, role="appendix")]))
        self.ok(s)
        # premise は takeaway を支える最初のスライドより前だけ
        base = v3_spec()["slides"]
        s = v3_spec(slides=renumber(base[:3] + [c3(0, "s2", ["premise"]), base[3]]))
        self.bad(s, "slide 4: premise after takeaway slides (supports-takeaway)")
        base = v3_spec()["slides"]
        s = v3_spec(slides=renumber(base[:1] + [c3(0, "s1", ["premise"])] + base[1:]))
        self.ok(s)

    def test_T126_supports_mixed_and_closing(self):
        for mixed in (["t1", "cta"], ["premise", "cta"]):
            s = v3_spec()
            s["slides"][1]["supports"] = mixed
            s["slides"][2]["supports"] = ["t1", "t2"]
            self.bad(s, "slide 2: supports mixes premise/cta with other values (supports-takeaway)")
        s = v3_spec()
        s["slides"][3]["supports"] = ["premise"]
        self.bad(s, "slide 4: closing supports must be takeaway ids (supports-takeaway)")
        s = v3_spec()
        s["slides"][3]["supports"] = ["t1"]
        self.ok(s)
        s = v3_spec()
        s["slides"][3].pop("supports", None)
        self.ok(s)

    def test_T127_cta_before_closing(self):
        base = v3_spec()["slides"]
        s = v3_spec(slides=renumber(base[:4] + [c3(0, "s2", ["cta"], bridge="x")]))
        self.bad(s, "slide 5: cta after closing (cta-before-closing)")
        base = v3_spec()["slides"]
        self.ok(v3_spec(slides=renumber(base[:3] + [c3(0, "s2", ["cta"]), base[3]])))

    def test_T128_builds_on(self):
        for target in (4, 3, 9, 0, "2"):              # 4 = 実在する後ろのスライド
            s = v3_spec()
            s["slides"][2]["builds_on"] = target
            self.bad(s, "slide 3: builds_on must point to an earlier slide (bridge)")
        s = v3_spec(sections=[{"id": "s1", "theme": "Trial results"}])
        for sl in s["slides"]:
            if "section" in sl:
                sl["section"] = "s1"
        s["slides"][2].pop("bridge")
        self.ok(s)                                        # 同じ章の 2 枚目は bridge 不要
        s["slides"][2]["builds_on"] = 2
        self.bad(s, "slide 3: bridge missing (bridge)")
        s["slides"][2]["bridge"] = "use the prompt made on slide 2"
        self.ok(s)

    def test_T129_section_start_bridge(self):
        s = v3_spec()
        s["slides"][2]["bridge"] = " "
        self.bad(s, "slide 3: bridge missing (bridge)")
        s = v3_spec()
        s["slides"][1]["bridge"] = ""                      # 資料で最初の content は不要
        self.ok(s)

    def test_T130_pattern_repeat(self):
        def deck(n, new_points=()):
            base = v3_spec()["slides"]
            why = [c3(0, "s2", ["t2"], repeat_pattern="why-it-works", bridge="x") for _ in range(n)]
            for i, p in new_points:
                why[i]["new_point"] = p
            return v3_spec(slides=renumber(base[:2] + why + [base[3]]))
        self.ok(deck(2))
        self.bad(deck(3), "slide 5: new_point missing for 3rd+ use of pattern why-it-works (pattern-repeat)")
        out = self.bad(deck(4, [(2, "narrowing the criteria")]),
                       "slide 6: new_point missing for 3rd+ use of pattern why-it-works (pattern-repeat)")
        self.assertNotIn("slide 5: new_point", out)

    def test_T131_agenda(self):
        def with_agenda(*agendas, sections=None):
            base = v3_spec(sections=sections)["slides"]
            return v3_spec(slides=renumber([base[0]] + list(agendas) + base[1:]), sections=sections)
        self.ok(v3_spec())                                               # 目次なし
        self.ok(with_agenda(agenda_slide(0, ["s1", "s2"])))
        self.bad(with_agenda(agenda_slide(0, ["s1"])), "agenda: main section s2 not listed (agenda-sections)")
        self.bad(with_agenda(agenda_slide(0, ["s1", "s2", "s8"])),
                 "slide 2: agenda lists unknown or reference section s8 (agenda-sections)")
        secs = [{"id": "s1", "theme": "a"}, {"id": "s2", "theme": "b"}, {"id": "r1", "theme": "c", "kind": "reference"}]
        self.bad(with_agenda(agenda_slide(0, ["s1", "s2", "r1"]), sections=secs),
                 "slide 2: agenda lists unknown or reference section r1 (agenda-sections)")
        self.ok(with_agenda(agenda_slide(0, ["s1"]), agenda_slide(0, ["s2"])))   # 2 枚の和集合

    def test_T132_agenda_sections_missing(self):
        for ids in (None, []):
            base = v3_spec()["slides"]
            s = v3_spec(slides=renumber([base[0], agenda_slide(0, ids)] + base[1:]))
            self.bad(s, "slide 2: agenda_sections missing (agenda-sections)")

    def test_T142_unhashable_values_are_reported_not_crash(self):
        s = v3_spec()
        s["sections"][0]["id"] = ["s1"]
        out = self.bad(s, "sections: id and theme required (one-topic-one-place)")
        self.assertNotIn("Traceback", out)
        s = v3_spec()
        s["slides"].insert(3, good_slide(0, "section", evidence_type="opinion", content_source=None, section=["s2"]))
        out = self.bad(v3_spec(slides=renumber(s["slides"])), "slide 4: unknown section ['s2'] (one-topic-one-place)")
        self.assertNotIn("Traceback", out)
        base = v3_spec()["slides"]
        out = self.bad(v3_spec(slides=renumber([base[0], agenda_slide(0, ["s1", {"id": "s2"}])] + base[1:])),
                       "slide 2: agenda lists unknown or reference section {'id': 's2'} (agenda-sections)")
        self.assertNotIn("Traceback", out)

    def test_T144_float_version_and_numeric_ids(self):
        s = good_spec()
        s["spec_version"] = 2.0
        s["slides"][1]["intent"] = " "                     # v2 の検査は 2.0 でも動く（変更前と同じ）
        self.bad(s, "slide 2: intent missing (purpose-and-premise)")
        s = v3_spec(sections=[{"id": 1, "theme": "a"}, {"id": 2, "theme": "b"}])
        for sl in s["slides"]:
            if "section" in sl:
                sl["section"] = 1 if sl["no"] == 2 else 2
        base = s["slides"]
        self.ok(v3_spec(slides=renumber([base[0], agenda_slide(0, [1, 2])] + base[1:]),
                        sections=[{"id": 1, "theme": "a"}, {"id": 2, "theme": "b"}]))   # 数値の id は v2 と同じく受ける
        s = v3_spec(sections=[{"id": ["s1"], "theme": "a"}])                   # 有効な要素が 0 個
        self.bad(s, "sections missing (sections-v3)")
        s = v3_spec(sections=[{"id": ["s1"], "theme": "a"}, {"id": "s2", "theme": "b"}])
        self.assertNotIn("sections missing (sections-v3)", self.spec(s)[1])  # 有効な要素が 1 つでもあれば出ない

    def test_T133_section_kind_match(self):
        secs = [{"id": "s1", "theme": "a"}, {"id": "s2", "theme": "b"}, {"id": "r1", "theme": "c", "kind": "reference"}]

        def deck(sec_slide_kind, sec_id):
            base = v3_spec(sections=secs)["slides"]
            sec = good_slide(0, "section", evidence_type="opinion", content_source=None, section=sec_id)
            if sec_slide_kind:
                sec["kind"] = sec_slide_kind
            app = c3(0, sec_id, None, role="appendix")
            return v3_spec(slides=renumber(base + [sec, app]), sections=secs)
        self.ok(deck("reference", "r1"))
        self.bad(deck("reference", "s2"), "slide 5: section kind does not match sections[] (sections-v3)")
        self.bad(deck(None, "r1"), "slide 5: section kind does not match sections[] (sections-v3)")


# ---------------------------------------------------------------- pptx: ノート・レイアウト・目次の章番号
def build_story_pptx(path, slides):
    """slides: [{"layout": "title_only"|"blank", "title": str, "body": str, "notes": str}]"""
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    layouts = {"title_only": prs.slide_layouts[5], "blank": prs.slide_layouts[6]}
    for spec in slides:
        s = prs.slides.add_slide(layouts[spec.get("layout", "title_only")])
        if spec.get("title") is not None:
            s.shapes.title.text = spec["title"]
        if spec.get("body"):
            s.shapes.add_textbox(Inches(1), Inches(2), Inches(6), Inches(2)).text_frame.text = spec["body"]
        if spec.get("notes"):
            s.notes_slide.notes_text_frame.text = spec["notes"]
    prs.save(path)


class StoryFacts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.pp = write_json(self.d, "p.json", practices_doc([auto("fx-title", "deck", "title", "required")]))

    def tearDown(self):
        self.tmp.cleanup()

    def facts(self, slides):
        pptx = os.path.join(self.d, "deck.pptx")
        build_story_pptx(pptx, slides)
        out = os.path.join(self.d, "facts.json")
        code, text = run(EXTRACT, pptx, "-o", out)
        self.assertEqual(code, 0, text)
        with open(out, encoding="utf-8") as f:
            return out, json.load(f)

    def cands(self, slides, kind):
        path, _ = self.facts(slides)
        out = os.path.join(self.d, "auto.json")
        self.last_code, _ = run(CHECK, path, "--practices", self.pp, "-o", out)
        with open(out, encoding="utf-8") as f:
            return [c for c in json.load(f)["candidates"] if c["kind"] == kind]

    def test_T134_notes_and_layout_facts(self):
        _, f = self.facts([{"title": "Ab c", "body": "de f", "notes": "first line\nsecond"},
                           {"layout": "blank", "title": None}])
        s1, s2 = f["slides"]
        self.assertEqual(s1["notes_text"], "first line\nsecond")
        self.assertEqual(s1["notes_chars"], 15)
        self.assertEqual(s1["screen_chars"], 6)
        self.assertEqual(s1["layout_name"], "Title Only")
        self.assertEqual((s2["notes_text"], s2["notes_chars"], s2["screen_chars"], s2["layout_name"]),
                         ("", 0, 0, "Blank"))

    def test_T135_notes_only_context_bounds(self):
        def deck(notes, screen):
            if screen:
                return [{"title": "あ" * screen, "notes": "い" * notes}]
            return [{"layout": "blank", "title": None, "notes": "い" * notes}]
        self.assertEqual(self.cands(deck(199, 50), "notes_only_context"), [])
        self.assertEqual([c["slide"] for c in self.cands(deck(200, 100), "notes_only_context")], [1])
        self.assertEqual(self.last_code, 0)                  # 候補は終了コードに影響しない（見出しありで違反なし）
        self.assertEqual(self.cands(deck(200, 101), "notes_only_context"), [])
        self.assertEqual([c["slide"] for c in self.cands(deck(200, 0), "notes_only_context")], [1])

    def test_T136_agenda_chapter_mismatch_both_ways(self):
        deck = [{"title": "目次", "body": "第1章 準備\n第2・3章 実演\n第4章 まとめ"},
                {"title": "第1章 準備は短い"}, {"title": "第2章 実演の結果"}, {"title": "第3章 比べた結果"},
                {"title": "第5章 補足の結果"}]
        hit = self.cands(deck, "agenda_chapter_mismatch")
        self.assertEqual(self.last_code, 0)                  # 候補が出ても終了コードは変わらない
        self.assertEqual(len(hit), 1)
        self.assertEqual((hit[0]["slide"], hit[0]["only_in_agenda"], hit[0]["only_in_body"]), (1, [4], [5]))
        fixed = [{"title": "目次", "body": "第1章\n第2・3章\n第4章"}, {"title": "第1章 a"}, {"title": "第2章 b"},
                 {"title": "第3章 c"}, {"title": "第4章 d"}]
        self.assertEqual(self.cands(fixed, "agenda_chapter_mismatch"), [])
        self.assertEqual(self.last_code, 0)

    def test_T137_agenda_chapter_match_none_and_ranges(self):
        match = [{"title": "Agenda", "body": "第3〜5章\nChapter 2"}, {"title": "Chapter 2 starts"},
                 {"title": "第3章 a"}, {"title": "第4章 b"}, {"title": "第5章 c"}]
        self.assertEqual(self.cands(match, "agenda_chapter_mismatch"), [])
        no_agenda = [{"title": "第1章 a"}, {"title": "第9章 b"}]
        self.assertEqual(self.cands(no_agenda, "agenda_chapter_mismatch"), [])
        no_numbers = [{"title": "目次", "body": "準備\n実演\nまとめ"}, {"title": "第2章 a"}]
        self.assertEqual(self.cands(no_numbers, "agenda_chapter_mismatch"), [])   # 目次に章番号が無い
        for agenda_title in ("目次", "アジェンダ", "Contents", "AGENDA"):
            short = [{"title": agenda_title, "body": "第3〜5章"}, {"title": "第3章 a"}]
            hit = self.cands(short, "agenda_chapter_mismatch")
            self.assertEqual(len(hit), 1, agenda_title)
            self.assertEqual((hit[0]["slide"], hit[0]["only_in_agenda"], hit[0]["only_in_body"]), (1, [4, 5], []))
        for dash in ("~", "-"):
            hit = self.cands([{"title": "目次", "body": "第1%s2章" % dash}, {"title": "第1章 a"}],
                             "agenda_chapter_mismatch")
            self.assertEqual(len(hit), 1, dash)
            self.assertEqual(hit[0]["only_in_agenda"], [2])

    def test_T138_agenda_chapter_number_forms(self):
        deck = [{"title": "目次", "body": "第８章\n第一章\n第十二章\n第十章\n第十九章"},
                {"title": "第8章 a"}, {"title": "第1章 b"}, {"title": "第10章 c"}]
        hit = self.cands(deck, "agenda_chapter_mismatch")
        self.assertEqual(len(hit), 1)
        self.assertEqual((hit[0]["only_in_agenda"], hit[0]["only_in_body"]), ([12, 19], []))

    def test_T143_chapter_numbers_limited_to_spec(self):
        import check_deck
        self.assertEqual(check_deck.chapter_numbers("第二十三章 第十十章 第1、2章"), set())   # 十九より大きい漢数字・崩れた表記・「、」は数えない
        self.assertEqual(check_deck.chapter_numbers("第1-30000000章"), set())                 # 50 を超える範囲は数えない
        self.assertEqual(check_deck.chapter_numbers("第2-4章 第十九章"), {2, 3, 4, 19})
        self.assertEqual(check_deck.chapter_numbers("第1-51章"), set(range(1, 52)))           # 幅 50 は数える
        self.assertEqual(check_deck.chapter_numbers("第1-52章"), set())                       # 幅 51 は数えない
        self.assertEqual(check_deck.chapter_numbers("第3-1章"), set())                        # 逆向きの範囲は表記ごと数えない


# ---------------------------------------------------------------- 話の流れの指摘（story_findings）
class StoryFindings(unittest.TestCase):
    def test_T139_validate_story_findings(self):
        import gate
        ok = {"slide": 3, "kind": "tangent", "problem": "does not support the conclusion", "fix": "move to appendix"}
        self.assertEqual(gate.validate_story_findings([]), [])
        self.assertEqual(gate.validate_story_findings([ok]), [])
        self.assertEqual(gate.validate_story_findings([dict(ok, slide=None, kind="agenda")]), [])
        slide_err = "story_findings[0]: slide must be null or an integer >= 1"
        kinds = ("tangent", "redundant", "counter-example", "missing-bridge", "notes-dependent", "order", "agenda")
        cases = [(dict(ok, slide=0), slide_err), (dict(ok, slide="3"), slide_err), (dict(ok, slide=True), slide_err),
                 ({k: v for k, v in ok.items() if k != "slide"}, slide_err),
                 (dict(ok, kind="style"), "story_findings[0]: kind must be one of " + "/".join(kinds)),
                 (dict(ok, problem="  "), "story_findings[0]: problem required"),
                 ({k: v for k, v in ok.items() if k != "fix"}, "story_findings[0]: fix required"),
                 ("text", "story_findings[0]: must be an object")]
        for bad, msg in cases:
            self.assertEqual(gate.validate_story_findings([bad]), [msg], bad)
        self.assertEqual(gate.validate_story_findings([ok, dict(ok, fix="")]), ["story_findings[1]: fix required"])
        for not_list in ({"slide": 1}, None):
            self.assertEqual(gate.validate_story_findings(not_list), ["story_findings must be a list"])
        for kind in ("tangent", "redundant", "counter-example", "missing-bridge", "notes-dependent", "order", "agenda"):
            self.assertEqual(gate.validate_story_findings([dict(ok, kind=kind)]), [], kind)


class FinalizeStory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.practices = write_json(self.d, "p.json", practices_doc(
            [practice("fx-llm-must", severity="must"), practice("fx-llm-should")]))
        self.clarity = write_json(self.d, "c.json", {"axes": [
            {"id": i, "weight": 20, "practices": ["fx-llm-must", "fx-llm-should"]} for i in AXIS_IDS]})
        self.auto = write_json(self.d, "a.json", {"violations": [], "limitations": []})

    def tearDown(self):
        self.tmp.cleanup()

    def finalize(self, review, *extra):
        rv = write_json(self.d, "r.json", review)
        p = subprocess.run([sys.executable, "-S", FINALIZE, "--deck", os.path.join(self.d, "none.pptx"), "--auto", self.auto,
                            "--review", rv, "--practices", self.practices, "--clarity", self.clarity,
                            "--reviewed-at", "2026-11-12T10:00:00+09:00", *extra],
                           capture_output=True, text=True, encoding="utf-8")
        self.stdout = p.stdout or ""                       # 標準出力だけ（JSON であること）を別に持つ
        return p.returncode, self.stdout + (p.stderr or "")

    def test_T140_story_findings_required_in_every_score_mode(self):
        for mode in ("min", "derived", "reviewer"):
            code, out = self.finalize({"axes": axes_of(90), "llm_results": llm_ok(), "fixes": []}, "--score-mode", mode)
            self.assertEqual(code, 3, (mode, out))
            self.assertIn("story_findings must be a list", out)
        bad = [{"slide": 2, "kind": "style", "problem": "p", "fix": "f"}]
        code, out = self.finalize({"axes": axes_of(90), "llm_results": llm_ok(), "fixes": [], "story_findings": bad})
        self.assertEqual(code, 3, out)
        self.assertIn("story_findings[0]: kind must be one of", out)

    def test_T141_story_findings_recorded_not_scored(self):
        two = [{"slide": 4, "kind": "tangent", "problem": "p", "fix": "f"},
               {"slide": None, "kind": "agenda", "problem": "p2", "fix": "f2"}]
        code, out = self.finalize({"axes": axes_of(90), "llm_results": llm_ok(), "fixes": [], "story_findings": two})
        self.assertEqual(code, 0, out)
        rec = json.loads(self.stdout)                        # 標準出力全体が JSON（行を足さない）
        self.assertEqual(rec["story_findings"], two)
        self.assertTrue(rec["summary"].endswith("話の流れの指摘 2 件"), rec["summary"])
        code0, out0 = self.finalize({"axes": axes_of(90), "llm_results": llm_ok(), "fixes": [], "story_findings": []})
        self.assertEqual(code0, 0, out0)
        rec0 = json.loads(self.stdout)
        self.assertTrue(rec0["summary"].endswith("話の流れの指摘 0 件"), rec0["summary"])
        self.assertEqual((rec["score"], rec["verdict"]), (rec0["score"], rec0["verdict"]))


if __name__ == "__main__":
    unittest.main()
