"""check_page_density.py の試験。期待値は入力の字数を手で決めた値（実装の出力を写していない）。"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "check_page_density.py"
FIG = "<figure><svg role='img'><title>題</title><text>箱</text></svg></figure>"


def p(n, tag="p"):
    return f"<{tag}>{'あ' * n}</{tag}>"


def page(body):
    return f"<!DOCTYPE html><html><head><title>題</title><style>p{{color:red}}</style></head><body><main>{body}</main></body></html>"


# 利用者が選んだ見本の形: 結論 1 文 → 図 → 短い節
GOOD = "<h1>題</h1>" + p(60) + FIG + "<h2>一</h2>" + p(90) + "<h2>二</h2><table><tr><td>" + "い" * 90 + "</td></tr></table>"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()

    def run_raw(self, *args):
        env = dict(os.environ, PYTHONUTF8="0", PYTHONIOENCODING="cp1252")
        r = subprocess.run([sys.executable, "-S", "-B", str(SCRIPT)] + [str(a) for a in args],
                           cwd=str(self.dir), env=env, capture_output=True, timeout=60)
        return r.returncode, r.stdout.decode("utf-8"), r.stderr.decode("utf-8")

    def check(self, body, *args):
        (self.dir / "a.html").write_text(page(body), encoding="utf-8")
        return self.run_raw("a.html", *args)

    def ng(self, body, *args):
        code, out, err = self.check(body, *args)
        self.assertEqual(err, "")
        lines = [x for x in out.splitlines() if x.startswith("NG ")]
        self.assertEqual(code, 1 if lines else 0, out)
        return lines


class Shape(Case):
    def test_approved_shape_passes(self):
        self.assertEqual(self.ng(GOOD), [])

    def test_inflated_copy_fails(self):
        lines = self.ng(GOOD.replace(p(90), p(201) + p(200)))
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("段落", lines[0])
        self.assertIn("201 字", lines[0])
        self.assertIn("図表の無い節", lines[1])
        self.assertIn("401 字", lines[1])


class Block(Case):
    def test_boundary(self):
        self.assertEqual(self.ng("<h2>一</h2>" + FIG + p(200)), [])
        self.assertEqual(len(self.ng("<h2>一</h2>" + FIG + p(201))), 1)

    def test_other_blocks(self):
        for body in ("<ul>" + p(201, "li") + "</ul>", "<table><tr>" + p(201, "td") + "</tr></table>",
                     "<dl>" + p(201, "dd") + "</dl>", p(201, "div"), "<figure>" + p(201, "figcaption") + "</figure>",
                     p(201, "blockquote"), "<div>" + "あ" * 201):
            with self.subTest(body=body[:12]):
                self.assertEqual(len(self.ng("<h2>一</h2>" + body)), 1)

    def test_nested_and_inline(self):
        self.assertEqual(self.ng("<h2>一</h2><ul><li>" + "あ" * 150 + "<ul>" + p(150, "li") + "</ul></li></ul>"), [])
        self.assertEqual(len(self.ng("<h2>一</h2><p>" + "あ" * 150 + "<code>" + "b" * 51 + "</code></p>")), 1)

    def test_split_around_child_is_one_block(self):
        self.assertEqual(len(self.ng("<h2>一</h2><div>" + "あ" * 150 + "<p>い</p>" + "う" * 51 + "</div>")), 1)

    def test_omitted_end_tags(self):
        self.assertEqual(self.ng("<h2>一</h2><ul><li>" + "あ" * 150 + "<li>" + "い" * 150 + "</ul>"), [])
        self.assertEqual(self.ng("<h2>一</h2><p>" + "あ" * 150 + "<p>" + "い" * 150), [])

    def test_spaces_and_references(self):
        self.assertEqual(self.ng("<h2>一</h2><p>" + "あ \n" * 199 + "&amp;</p>"), [])


class Section(Case):
    def test_boundary(self):
        self.assertEqual(self.ng("<h2>一</h2>" + p(200) * 2), [])
        self.assertEqual(len(self.ng("<h2>一</h2>" + p(200) * 2 + p(1))), 1)

    def test_figure_or_table_in_section(self):
        for form in (FIG, "<table><tr><td>い</td></tr></table>", "<img src='a.svg' alt='図'>", "<svg><text>い</text></svg>"):
            self.assertEqual(self.ng("<h2>一</h2>" + p(150) * 3 + form), [], form)

    def test_icon_and_decoration_are_not_figures(self):
        for form in ("<svg aria-hidden='true'></svg>", "<img src='a.png' alt=''>"):
            self.assertEqual(len(self.ng("<h2>一</h2>" + p(150) * 3 + form)), 1, form)

    def test_h3_starts_section_and_figure_does_not_leak(self):
        self.assertEqual(len(self.ng("<h2>一</h2>" + FIG + "<h3>二</h3>" + p(150) * 3)), 1)

    def test_details_are_counted(self):
        line = self.ng("<h2>一</h2><details><summary>細かい条件</summary>" + p(150) * 3 + "</details>")
        self.assertEqual(len(line), 1)


class Page(Case):
    SEC = "<h2>節</h2>" + FIG + p(150) * 5

    def test_boundary(self):
        self.assertEqual(self.ng(self.SEC * 4), [])
        line = self.ng(self.SEC * 4 + p(1))
        self.assertEqual(len(line), 1)
        self.assertIn("本文の合計", line[0])

    def test_hidden_tabs_count_but_glossary_and_info_do_not(self):
        tab = "<section data-portal-panel id='{}'><h2>語</h2>" + p(150) * 8 + FIG + "</section>"
        self.assertEqual(len(self.ng(self.SEC * 4 + tab.format("tab-x-faq"))), 1)
        for i in ("tab-glossary", "tab-info"):
            self.assertEqual(self.ng(self.SEC * 4 + tab.format(i)), [])
        _, out, _ = self.check(self.SEC + tab.format("tab-glossary"))
        self.assertIn("用語解説と記録 1200", out)

    def test_table_figure_and_code_are_reported_apart(self):
        _, out, _ = self.check("<h2>一</h2>" + p(10) + "<table><tr><td>いい</td></tr></table>" + FIG + "<pre>abc</pre>")
        self.assertIn("本文 10 字", out)
        self.assertIn("表 2・図 1・コード 3", out)


class First(Case):
    def test_before_first_h2(self):
        self.assertEqual(self.ng(p(200) * 2 + "<h2>一</h2>"), [])
        line = self.ng(p(200) * 2 + p(1) + FIG + "<h2>一</h2>")
        self.assertEqual(len(line), 1)
        self.assertIn("1 画面目", line[0])

    def test_summary_tab(self):
        body = "<h1>題</h1>" + p(50) + "<section data-portal-panel id='tab-summary'><h2>まとめ</h2>" + FIG + p(117) * 3 + "</section>"
        self.assertEqual(len(self.ng(body)), 1)
        self.assertEqual(self.ng(body.replace(p(50), p(49))), [])


    def test_text_after_summary_tab_is_not_first_screen(self):
        tab = "<section data-portal-panel id='tab-summary'><h2>まとめ</h2>" + p(190) * 2 + "</section>"
        self.assertEqual(self.ng(tab + p(50, "footer")), [])


class Structure(Case):
    LONG = "<h2>一</h2>" + p(150) * 3

    def test_unseen_or_heading_pictures_are_not_figures(self):
        for body in (self.LONG + "<noscript><img src='x'></noscript>", self.LONG + "<template><table></table></template>",
                     "<h2><svg></svg>一</h2>" + p(150) * 3):
            self.assertEqual(len(self.ng(body)), 1, body[-60:])

    def test_other_picture_elements(self):
        for form in ("<canvas></canvas>", "<object data='a.svg'></object>"):
            self.assertEqual(self.ng(self.LONG + form), [], form)

    def test_heading_in_table_does_not_start_section(self):
        self.assertEqual(self.ng("<h2>一</h2><table><tr><td><h3>二</h3>う</td></tr></table>" + p(150) * 3), [])

    def test_unseen_text_and_tab_labels_are_skipped(self):
        for tag in ("nav", "noscript", "template", "script", "div role='tablist'"):
            self.assertEqual(self.ng("<h2>一</h2>う" + f"<{tag}>" + "あ" * 500 + f"</{tag.split()[0]}>"), [], tag)

    def test_small_headings_are_not_body(self):
        self.assertEqual(self.ng("<h2>一</h2>" + ("<h4>" + "あ" * 25 + "</h4>" + p(1)) * 20), [])

    def test_h1_after_sections_starts_its_own(self):
        line = self.ng("<h2>甲</h2>" + p(1) + "<h1>乙</h1>" + p(150) * 3)
        self.assertEqual(len(line), 1)
        self.assertIn("450 字（上限 400）: 乙", line[0])

    def test_omitted_cells_and_terms(self):
        two = "{0}" + "あ" * 150 + "{1}" + "い" * 150
        for a, b, wrap in (("<dt>", "<dd>", "dl"), ("<dd>", "<dt>", "dl"), ("<tr><td>", "<td>", "table"),
                           ("<tr><th>", "<tr><th>", "table"), ("<p>", "<address>", "div")):
            self.assertEqual(self.ng(f"<h2>一</h2><{wrap}>" + two.format(a, b) + f"</{wrap}>"), [], a + b)

    def test_label_in_foreign_object_is_figure(self):
        _, out, _ = self.check("<h2>一</h2><p><svg><foreignObject><div>" + "あ" * 30 + "</div></foreignObject></svg></p>")
        self.assertIn("本文 0 字", out)
        self.assertIn("図 30", out)

    def test_page_without_head_and_body_tags(self):
        for html in ("<!DOCTYPE html><title>" + "題" * 300 + "</title><h2>一</h2>" + "あ" * 201,
                     "<html><head><title>題</title><body><h2>一</h2>" + p(201)):
            (self.dir / "c.html").write_text(html, encoding="utf-8")
            code, out, _ = self.run_raw("c.html")
            self.assertEqual((code, out.count("NG ")), (1, 1), out)
            self.assertIn("本文 201 字", out)

    def test_invisible_characters_are_not_counted(self):
        (self.dir / "c.html").write_text("\ufeff<h2>一</h2><p>" + "あ\u200b\u00ad" * 10 + "</p>", encoding="utf-8")
        self.assertIn("本文 10 字", self.run_raw("c.html")[1])


class Kind(Case):
    def test_record_checks_only_blocks(self):
        body = "<h2>一</h2>" + p(200) * 20
        self.assertGreater(len(self.ng(body)), 1)
        self.assertEqual(self.ng(body, "--kind", "record"), [])
        self.assertEqual(len(self.ng(body + p(201), "--kind", "record")), 1)


class Cli(Case):
    def test_two_files_one_bad(self):
        (self.dir / "b.html").write_text(page(p(201)), encoding="utf-8")
        code, out, _ = self.check(GOOD, "b.html")
        self.assertEqual(code, 1)
        self.assertIn("b.html", [x for x in out.splitlines() if x.startswith("NG ")][0])

    def test_input_errors(self):
        (self.dir / "bad.html").write_bytes(b"\xff\xfe<p>")
        (self.dir / "empty.html").write_text("<html><script>x</script></html>", encoding="utf-8")
        for name in ("none.html", "bad.html", "empty.html", "."):
            code, out, err = self.run_raw(name)
            self.assertEqual((code, out), (2, ""), name)
            self.assertEqual(len(err.splitlines()), 1, err)
        self.assertEqual(self.run_raw()[0], 2)

    def test_unreadable_file_keeps_other_results(self):
        (self.dir / "b.html").write_text(page("<h2>一</h2>" + p(201)), encoding="utf-8")
        code, out, err = self.run_raw("none.html", "b.html")
        self.assertEqual((code, out.count("NG "), len(err.splitlines())), (2, 1, 1))

    def test_broken_markup_is_input_error(self):
        code, _, err = self.check("<![foo[x]]>")
        self.assertIn((code, len(err.splitlines())), [(0, 0), (2, 1)])  # 版によって、読めるか読めないかが分かれる

    def test_heading_cannot_forge_a_line(self):
        code, out, _ = self.check("<h2>一&#10;NG 偽&#27;[0m</h2>" + p(150) * 3)
        self.assertEqual(code, 1)
        self.assertEqual(len([x for x in out.splitlines() if x.startswith("NG ")]), 1)
        self.assertNotIn("\x1b", out)


if __name__ == "__main__":
    unittest.main()
