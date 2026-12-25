"""count_body_chars.py の試験。期待値は入力の文字を手で数えた値（実装の出力を写していない）。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "count_body_chars.py"
RULES = HERE.parent / "criteria" / "blog-article-rules.json"
LENGTH = json.loads(RULES.read_text(encoding="utf-8"))["length"]
TARGET, SPLIT, SECTION = (LENGTH[k] for k in ("body_target_chars", "split_default_over_chars", "section_prose_max_chars"))


def p(html, **kw):
    return dict({"type": "p", "html": html}, **kw)


def h(html, level=2, **kw):
    return dict({"type": "heading", "level": level, "html": html}, **kw)


def table(**kw):
    return dict({"type": "table"}, **kw)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()

    def start(self, *args, script=SCRIPT):
        # 端末の文字コードが UTF-8 でなくても日本語を出せることを、全部の試験で見る
        env = dict(os.environ, PYTHONUTF8="0", PYTHONIOENCODING="cp1252")
        r = subprocess.run([sys.executable, "-B", str(script)] + [str(a) for a in args],
                           cwd=str(self.dir), env=env, capture_output=True, timeout=120)
        return r.returncode, r.stdout.decode("utf-8").splitlines(), r.stderr.decode("utf-8").splitlines()

    def write(self, data, name="article.json"):
        f = self.dir / name
        f.write_bytes(data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode("utf-8"))
        return f

    def ok(self, blocks, *args, meta=None, **kw):
        code, out, err = self.start(self.write({"meta": meta or {}, "blocks": blocks}), *args, **kw)
        self.assertEqual((code, err), (0, []))
        return out

    def body(self, out, n):
        self.assertTrue(out[0].startswith("本文 %d 字" % n), out[0])

    def separate(self, out, **want):
        names = {"table": "表", "code": "コード", "figure": "図", "raw": "直書きの HTML", "glossary": "用語解説", "refs": "参考文献"}
        self.assertEqual(out[1], "別に数えた字数: " + "・".join("%s %d" % (v, want.get(k, 0)) for k, v in names.items()))

    def stops(self, *args, says="", **kw):
        code, out, err = self.start(*args, **kw)
        self.assertEqual((code, out, len(err)), (2, [], 1), err)
        self.assertNotIn(self.dir.name, err[0])  # 例外の文は区切りを 2 つずつ書くので、path の全体でなく名前で見る
        self.assertIn(says, err[0])  # 別の誤りで止まっただけの時に気づくため、理由も見る


class CountTests(Case):
    def test_t01_tags_entities_and_spaces_are_removed_but_bare_signs_stay(self):
        texts = ["<strong>3 つ</strong>の決め　ごと\nA&amp;B",  # 3つの決めごと 7 + A&B 3
                 "a < b > c", "x<yの時", "R&D", "<STRONG>太",  # 5・5・3・1
                 "x<yの時>z", "a<b と<strong>太</strong>", "甲<!--乙",  # 7・5・6
                 "甲<br/>乙", "&lt;b&gt;", "{{article:1}}", '<a title="a>b">甲</a>', "甲&nbsp;乙"]  # 2・3・13・4（b">甲）・2
        for text, n in zip(texts, (10, 5, 5, 3, 1, 7, 5, 6, 2, 3, 13, 4, 2)):
            with self.subTest(text):
                self.body(self.ok([p(text)]), n)
        self.body(self.ok([p(t) for t in texts]), 66)

    def test_t02_every_body_type_counts_as_body(self):
        out = self.ok([h("見出し"), p("文"), {"type": "note", "html": "注記"},
                       {"type": "list", "items": ["一", {"html": "二", "list": {"items": ["三"]}}]},
                       {"type": "quote", "paragraphs": ["引用"], "cite": "元"},
                       {"type": "qa", "items": [{"q": "問", "a": "答"}]}, {"type": "insight", "html": "考察"}])
        self.body(out, 16)
        self.assertEqual(len(out), 2)

    def test_t03_tables_code_figures_glossary_and_references_are_separate(self):
        out = self.ok([p("文", bid="aaa"), table(caption="表", columns=["列A"], rows=[["値", 12]], row_header=True),
                       {"type": "code", "language": "py", "code": "a <b> &amp; <!-- <svg>"},
                       {"type": "image", "src": "x.png", "alt": "図<T>", "caption": "説明"},
                       {"type": "glossary", "terms": [{"term": "語", "desc": "意味"}]},
                       {"type": "references", "items": [{"id": "r1", "html": '<a href="u">出典</a>'}]}])
        self.body(out, 1)
        self.separate(out, table=6, code=18, figure=6, glossary=3, refs=2)

    def test_t03b_tags_in_captions_are_removed(self):
        out = self.ok([p("文"), table(caption="<b>太</b>い表"), {"type": "image", "src": "x.png", "caption": '<a href="u">説</a>&amp;明'}])
        self.body(out, 1)
        self.separate(out, table=3, figure=3)  # 太い表・説&明

    def test_t04_raw_html_is_separate(self):
        out = self.ok([p("文"), {"type": "raw_html", "html": "<table><tr><td>表</td></tr></table><svg><text>絵</text></svg>"}])
        self.body(out, 1)
        self.separate(out, raw=2)

    def test_t05_summary_toc_related_and_include_are_not_counted_but_named(self):
        out = self.ok([p("文"), {"type": "summary", "bid": "s", "html": "要約文"}, {"type": "toc", "bid": "t"},
                       {"type": "related_articles", "bid": "r", "related_heading": "関連"}, {"type": "include", "name": "x"}])
        self.body(out, 1)
        self.separate(out)
        self.assertEqual(out[2:], ["数えていない物: s・t・r・include"])

    def test_t06_summary_bids_are_not_counted(self):
        out = self.ok([p("要約文", bid="intro"), p("文")], meta={"summary_bids": ["intro"]})
        self.body(out, 1)
        self.assertEqual(out[2:], ["数えていない物: intro"])

    def test_t06b_a_heading_in_summary_bids_takes_only_itself(self):
        out = self.ok([h("甲甲", bid="a"), p("乙")], meta={"summary_bids": ["a"]})
        self.body(out, 1)
        self.assertEqual(out[2:], ["数えていない物: a"])

    def test_t06c_a_summary_heading_in_summary_bids_still_takes_its_section(self):
        out = self.ok([h("要約", bid="a"), p("乙"), h("本")], meta={"summary_bids": ["a"]})
        self.body(out, 1)
        self.assertEqual(out[2:], ["数えていない物: 「要約」の節"])

    def test_t07_a_skipped_section_ends_at_the_same_or_shallower_heading(self):
        out = self.ok([h("3 分でわかる要約"), p("甲"), h("小", 3), p("乙"), h("本題"), p("文"), h("この章の目次", 3), p("丙"),
                       h("次"), h("主な関連記事"), p("甲"), h("そのほかの記事"), p("乙")])
        self.body(out, 4)
        self.separate(out)
        self.assertEqual(out[2:], ["数えていない物: 「3分でわかる要約」の節・「この章の目次」の節・「主な関連記事」の節・「そのほかの記事」の節"])

    def test_t07b_a_skipped_section_hides_everything_inside(self):
        out = self.ok([h("要約"), table(columns=["表"]), {"type": "code", "code": "x"}, {"type": "raw_html", "html": "図"},
                       {"type": "widget", "label": "部"},
                       {"type": "toc", "bid": "t"}, p("甲", bid="i"), p("乙", bid="x"), h("用語解説", 3), p("丙"), h("本")],
                      "--exclude", "x", meta={"summary_bids": ["i"]})
        self.body(out, 1)
        self.separate(out)
        self.assertEqual(out[2:], ["数えていない物: 「要約」の節"])

    def test_t08_glossary_and_reference_sections_take_everything_inside(self):
        out = self.ok([h("主な用語解説"), table(columns=["語"], rows=[["意味"]]), h("語", 3), p("丙"), p("乙", bid="j"),
                       h("主な 参考<strong>文献</strong>"), p("出典"), table(columns=["表"]), h("関連記事", 3), p("丁"),
                       {"type": "toc", "bid": "t"}, p("戊", bid="i"), h("己", 3), p("庚"), h("辛", 3), p("壬"), h("本")],
                      "--exclude", "己", "--exclude", "j", meta={"summary_bids": ["i"]})
        self.body(out, 1)
        self.separate(out, glossary=11, refs=16)
        self.assertEqual(out[2:], ["数えていない物: j・t・i・「己」の節"])

    def test_t09_a_heading_that_only_contains_the_word_is_body(self):
        self.body(self.ok([h("要約の書き方")]), 6)

    def test_t16_unknown_types_and_fields_are_body_and_the_type_is_named(self):
        out = self.ok([p("文"), {"type": "widget", "label": "部品"}, {"type": "gadget", "label": "丁"},
                       {"type": "badge", "label": "戊"}, {"type": "widget", "label": "丙"},
                       p("甲", extra="乙", note=None, flag=True, off=False, n=12)])
        self.body(out, 10)
        self.assertEqual(out[2:], ["本文に入れた知らない型: widget・gadget・badge"])

    def test_t20_the_body_key_is_read_too(self):
        code, out, err = self.start(self.write({"body": [p("文字")]}))
        self.assertEqual((code, err), (0, []))
        self.body(out, 2)

    def test_t23_bom_and_crlf_do_not_change_the_count(self):
        text = json.dumps({"blocks": [p("文")]}, ensure_ascii=False, indent=1).replace("\n", "\r\n")
        code, out, err = self.start(self.write(b"\xef\xbb\xbf" + text.encode("utf-8")))
        self.assertEqual((code, err), (0, []))
        self.body(out, 1)

    def test_t30_blocks_without_their_fields_count_zero(self):
        types = "p note list table quote code qa image glossary references raw_html".split()
        out = self.ok([p("文")] + [{"type": t} for t in types] + [{"type": "heading", "level": 2}, h(None)])
        self.body(out, 1)
        self.separate(out)
        self.assertEqual(len(out), 2)

    def test_t28_long_fields_and_deep_lists_finish(self):
        with self.subTest("long"):
            self.body(self.ok([p("<a " * 200000)]), 400000)
        with self.subTest("deep"):
            text = '{"blocks": [{"type": "list", "items": %s"底"%s}]}' % ('[{"list": ' * 300, "}]" * 300)
            code, out, err = self.start(self.write(text.encode("utf-8")))
            self.assertEqual((code, err), (0, []))
            self.body(out, 1)


class ReportTests(Case):
    def test_t10_exactly_the_target_is_within(self):
        self.assertEqual(self.ok([p("あ" * TARGET)])[0],
                         "本文 %d 字（目安 %d 字、%d 字を超えたら分けるのが既定。計画に字数があれば計画に従う）: 目安以内" % (TARGET, TARGET, SPLIT))

    def test_t11_one_over_the_target_is_ba02(self):
        self.assertTrue(self.ok([p("あ" * (TARGET + 1))])[0].endswith(": 目安を超えた（BA-02）"))

    def test_t12_the_split_default_starts_one_over(self):
        for n, end in ((SPLIT, ": 目安を超えた（BA-02）"), (SPLIT + 1, ": 分けるのが既定（BA-03）")):
            with self.subTest(n):
                self.assertTrue(self.ok([p("あ" * n)])[0].endswith(end))

    def test_t13_only_sections_over_the_limit_are_listed_without_tables(self):
        fill = p("あ" * (SECTION - 1))
        out = self.ok([h("甲"), fill, table(rows=[["い" * 10]]), {"type": "code", "code": "う" * 10}, h("乙"), fill, h("丙", 3),
                       h("用語解説"), fill, p("丁" * 9), h("戊"), fill, p("己" * 2), h("要約"), fill, p("庚" * 9), h("甲"), fill])
        self.assertEqual(out[2:], ["%d 字を超えた節（BA-31）: 「乙」%d 字・「戊」%d 字" % (SECTION, SECTION + 1, SECTION + 2),
                                   "数えていない物: 「要約」の節"])

    def test_t14_text_before_the_first_heading_is_the_opening(self):
        out = self.ok([p("あ" * SECTION), h("丙", 3), h("甲")])
        self.assertEqual(out[2:], ["%d 字を超えた節（BA-31）: 冒頭 %d 字" % (SECTION, SECTION + 1)])

    def test_t15_lines_without_anything_to_say_are_omitted(self):
        self.assertEqual(len(self.ok([p("文")])), 2)

    def test_t25_values_cannot_forge_lines(self):
        out = self.ok([h("甲\n\x1b本文 1 字"), p("あ" * (SECTION + 1)), p("乙", bid="x\ny"), {"type": "w\nz", "html": "部"},
                       h("丙\x1b"), p("丁")], "--exclude", "x\ny", "--exclude", "丙\x1b")
        self.assertEqual(len(out), 5)
        self.assertIn("甲\\x1b本文1字", out[2])
        self.assertIn("x\\x0ay・「丙\\x1b」の節", out[3])
        self.assertIn("w\\x0az", out[4])


class ExcludeTests(Case):
    def test_t17_exclude_takes_a_heading_or_a_bid(self):
        for name in ("この連載", "この 連載"):
            with self.subTest(name):
                out = self.ok([h("この 連載"), p("甲"), h("小", 3), table(columns=["表"]), h("本"), p("乙", bid="x")],
                              "--exclude", name, "--exclude", "x")
                self.body(out, 1)
                self.separate(out)
                self.assertEqual(out[2:], ["数えていない物: 「この連載」の節・x"])

    def test_t18_the_bid_of_a_heading_takes_its_section(self):
        out = self.ok([h("甲", bid="h"), p("乙"), h("本")], "--exclude", "h")
        self.body(out, 1)
        self.assertEqual(out[2:], ["数えていない物: 「甲」の節"])

    def test_t18c_excluding_the_reference_section_takes_it_out_of_the_separate_count(self):
        out = self.ok([h("本"), p("文"), h("参考文献"), p("出典"), h("用語解説"), p("語")], "--exclude", "参考文献")
        self.body(out, 2)
        self.separate(out, glossary=5)  # 見出し 4 + 語 1
        self.assertEqual(out[2:], ["数えていない物: 「参考文献」の節"])

    def test_t18b_exclude_takes_every_match(self):
        out = self.ok([h("甲"), p("乙"), h("本"), p("丁", bid="甲"), h("甲"), p("丙"), h("文")], "--exclude", "甲")
        self.body(out, 2)
        self.assertEqual(out[2:], ["数えていない物: 「甲」の節・甲・「甲」の節"])

    def test_t19_exclude_that_matches_nothing_stops(self):
        f = self.write({"blocks": [h("この連載"), p("文"), p("乙", bid="x")]})
        for args, says in ((["--exclude", "連載"], "連載"), (["--exclude", "連\n載"], "連\\x0a載"), (["--exclude", ""], ""),
                           (["--exclude", "x", "--exclude", "y"], "y")):
            with self.subTest(args):
                self.stops(f, *args, says="--exclude に当たる物が無い: " + says)


class StopTests(Case):
    def test_t21_wrong_shapes_stop_with_the_position(self):
        good, shape = p("文"), "blocks か body の一方だけを配列で書く"
        for name, data, says in (
            ("both", {"blocks": [good], "body": [good]}, shape), ("neither", {"meta": {}}, shape),
            ("blocks is not a list", {"blocks": {"a": good}}, shape), ("body is not a list", {"body": "文"}, shape),
            ("top is a list", [good], shape), ("meta", {"meta": [], "blocks": [good]}, "meta"),
            ("summary_bids is text", {"meta": {"summary_bids": "a"}, "blocks": [good, p("文", bid="a")]}, "summary_bids は文字列の配列"),
            ("summary_bids has a number", {"meta": {"summary_bids": [5]}, "blocks": [good]}, "summary_bids は文字列の配列"),
            ("unknown summary bid", {"meta": {"summary_bids": ["x\ny"]}, "blocks": [good]}, "summary_bids"),
            ("deep", b"[" * 100000, "読めない"), ("broken", b'{"blocks": [', "読めない"),
        ):
            with self.subTest(name):
                self.stops(self.write(data), says=says)
        for name, bad in {"string": "x", "type": {"type": 5, "html": "文"}, "no type": {"html": "文"}, "bid": p("文", bid=5),
                          "no level": {"type": "heading", "html": "文"}, "level": h("文", "2"), "level is true": h("文", True)}.items():
            with self.subTest(name):
                self.stops(self.write({"blocks": [good, bad]}), says="blocks[1]")
        with self.subTest("in body"):
            self.stops(self.write({"body": [good, "x"]}), says="body[1]")

    def test_t21b_an_explicit_null_is_no_text_in_the_content_but_a_wrong_shape_elsewhere(self):
        self.body(self.ok([p("文"), p(None), {"type": "list", "items": None}, {"type": "quote", "paragraphs": [None], "cite": None}]), 1)
        good = p("文")
        for name, data, says in (("bid", {"blocks": [good, p("文", bid=None)]}, "blocks[1]"),
                                 ("level", {"blocks": [good, h("文", None)]}, "blocks[1]"),
                                 ("meta", {"meta": None, "blocks": [good]}, "meta"),
                                 ("summary_bids", {"meta": {"summary_bids": None}, "blocks": [good]}, "summary_bids"),
                                 ("blocks", {"blocks": None}, "blocks か body")):
            with self.subTest(name):
                self.stops(self.write(data), says=says)

    def test_t22_an_empty_body_stops(self):
        for blocks in ([], [h("要約"), p("文")], [{"type": "raw_html", "html": "<p>文</p>"}]):
            with self.subTest(blocks):
                self.stops(self.write({"blocks": blocks}), says="0 字")

    def test_t24_unreadable_input_stops_without_the_directory(self):
        files = {"none.json": None, "sjis.json": '{"blocks": [{"type": "p", "html": "文"}]}'.encode("cp932"), "a.md": "# 題\n".encode("utf-8")}
        for name, data in files.items():
            with self.subTest(name):
                self.stops(self.dir / name if data is None else self.write(data, name), says=name)

    def test_t29_no_argument_ends_with_2(self):
        code, out, err = self.start()
        self.assertEqual((code, out), (2, []))
        self.assertIn("usage: count_body_chars.py", err[0])


class CopiedSkillTests(Case):
    def copy(self, rules):
        """skill の scripts と criteria を写し、目安の JSON を rules（dict・バイト列・None = 置かない）にする。"""
        root = self.dir / "copied"
        shutil.rmtree(root, ignore_errors=True)
        shutil.copytree(HERE, root / "scripts")
        (root / "criteria").mkdir()
        if rules is not None:
            data = rules if isinstance(rules, bytes) else json.dumps(rules).encode("utf-8")
            (root / "criteria" / RULES.name).write_bytes(data)
        return root / "scripts" / SCRIPT.name

    def test_t26_a_missing_or_wrong_length_stops(self):
        f = self.write({"blocks": [p("文")]})
        cases = [("no file", None, RULES.name), ("broken", b"{", RULES.name), ("cp932", '"あ"'.encode("cp932"), RULES.name),
                 ("top is a list", b"[]", RULES.name), ("no length", {}, RULES.name), ("length is a list", {"length": []}, RULES.name)]
        for key in ("body_target_chars", "split_default_over_chars", "section_prose_max_chars"):
            cases.append((key + " missing", {"length": {k: v for k, v in LENGTH.items() if k != key}}, key))
            cases += [("%s %r" % (key, v), {"length": dict(LENGTH, **{key: v})}, key) for v in ("1500", 0, True)]
        for name, rules, says in cases:
            with self.subTest(name):
                self.stops(f, script=self.copy(rules), says=says)

    def test_t27_the_copied_skill_uses_its_own_target(self):
        first = self.ok([p("あい")], script=self.copy({"length": dict(LENGTH, body_target_chars=1)}))[0]
        self.assertIn("目安 1 字", first)
        self.assertIn("目安を超えた（BA-02）", first)
        out = self.ok([p("あい")], script=self.copy({"length": dict.fromkeys(LENGTH, 1)}))
        self.assertTrue(out[0].endswith(": 分けるのが既定（BA-03）"))
        self.assertEqual(out[2:], ["1 字を超えた節（BA-31）: 冒頭 2 字"])


if __name__ == "__main__":
    unittest.main()
