#!/usr/bin/env python3
"""check_diagram_html.py（図解 HTML の検査）の試験（標準ライブラリ unittest）。

実行: python -X utf8 -B .claude/skills/architecture-diagram-docs/scripts/test_check_diagram_html.py

各検査（E1〜E6）の negative、誤検知しないことの positive、CLI の入口（subprocess）を確かめる。
別のリポジトリで pytest の 34 関数・collect の実測 69 件として書かれていた試験を、等価に移したもの。
pytest の parametrize の各値は subTest で 1 件ずつ回し、件数は test_case_count_matches_origin で確かめる。

移植元の関数名 → このファイルのメソッド名:
  test_valid_page_has_no_errors              → test_valid_page_has_no_errors
  test_external_anchor_link_is_allowed       → test_external_anchor_link_is_allowed
  test_aria_hidden_svg_is_not_checked        → test_aria_hidden_svg_is_not_checked
  test_data_uri_and_fragment_are_allowed     → test_data_uri_and_fragment_are_allowed
  test_source_with_commit_suffix_is_accepted → test_source_with_commit_suffix_is_accepted
  test_source_path_with_at_sign_and_no_commit→ test_source_path_with_at_sign_and_no_commit
  test_template_passes_without_sources       → test_template_passes_without_sources
  test_e1_rejects_loading_outside_the_file   → test_e1_rejects_loading_outside_the_file（19 件）
  test_e1_rejects_base_and_meta_refresh      → test_e1_rejects_base_and_meta_refresh（2 件）
  test_e1_rejects_css_url_and_import         → test_e1_rejects_css_url_and_import（5 件）
  test_e1_rejects_inline_style_attribute_url → test_e1_rejects_inline_style_attribute_url
  test_e1_rejects_network_in_inline_script   → test_e1_rejects_network_in_inline_script（12 件）
  test_e2_missing_title / missing_desc / title_only_inside_a_child_is_not_enough → 同名
  test_e2_title_or_desc_without_id           → test_e2_title_or_desc_without_id（2 件）
  test_e2_missing_role_img / missing_aria_labelledby / aria_labelledby_points_elsewhere → 同名
  test_e3_missing_meta / missing_path / untracked_file / untracked_allowed_by_prefix /
    outside_root_and_directory / disabled_by_no_sources → 同名
  test_e4_tab_points_to_missing_panel / tab_points_to_non_panel / panel_not_pointed_by_any_tab /
    panel_without_id → 同名
  test_e5_missing_viewport / dark_mode_only_in_comment, test_e6_missing_page_title → 同名
  test_cli_exit_codes_and_messages / test_cli_no_sources_flag → 同名
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SCRIPT = HERE / "check_diagram_html.py"
TEMPLATE = SKILL / "templates" / "concept_diagram.html"
REPO_ROOT = SKILL.parents[2]

_spec = importlib.util.spec_from_file_location("check_diagram_html", SCRIPT)
cdh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cdh)

SVG_OK = ('<svg viewBox="0 0 100 50" role="img" aria-labelledby="t1 d1">'
          '<title id="t1">図の題</title><desc id="d1">図の説明</desc>'
          '<defs><marker id="ah"><path d="M0 0L10 5L0 10z"/></marker></defs>'
          '<path d="M0 0H10" style="marker-end:url(#ah)"/></svg>')

TABS_OK = ('<div role="tablist"><button role="tab" id="ta" aria-controls="pa">A</button></div>'
           '<section role="tabpanel" id="pa" aria-labelledby="ta">x</section>')

E1_LOADING = [
    '<script src="https://cdn.example.com/x.js"></script>',
    '<script src="local.js"></script>',
    '<link rel="stylesheet" href="x.css">',
    '<link rel="stylesheet" href="//cdn.example.com/x.css">',
    '<img src="pic.png" alt="">',
    '<img src="data:image/png;base64,AA" srcset="big.png 2x" alt="">',
    '<picture><source srcset="a.webp"></picture>',
    '<iframe src="https://example.com"></iframe>',
    '<object data="x.svg"></object>',
    '<embed src="x.svg">',
    '<video src="file:///C:/x.mp4"></video>',
    '<video poster="p.png"></video>',
    '<audio><track src="t.vtt"></audio>',
    '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t3 d3"><title id="t3">t</title><desc id="d3">d</desc><use href="other.svg#a"/></svg>',
    '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t4 d4"><title id="t4">t</title><desc id="d4">d</desc><image xlink:href="https://x/y.png"/></svg>',
    '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t5 d5"><title id="t5">t</title><desc id="d5">d</desc><filter><feImage href="x.png"/></filter></svg>',
    '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t6 d6"><title id="t6">t</title><desc id="d6">d</desc><script href="x.js"></script></svg>',
    '<form action="https://example.com/post"></form>',
    '<a href="https://example.com/" ping="https://example.com/track">x</a>',
]
E1_HEAD = ['<base href="https://example.com/">',
           '<meta http-equiv="refresh" content="0; url=https://example.com">']
E1_CSS = ["body{background:url(bg.png)}", "body{background:url('https://x/y.png')}",
          "body{background-image:image-set('http://x/a.png' 1x)}",
          "@import url(https://fonts.example.com/a.css);", '@import "x.css";']
E1_JS = ['fetch("data.json")', "new XMLHttpRequest()", 'import("./m.js")',
         'import x from "https://cdn/x.js"', 'new Worker("w.js")', 'new WebSocket("ws://x")',
         'new EventSource("/s")', 'navigator.sendBeacon("/b")',
         'import "https://evil.example/x.js";',
         'import {\n  a,\n  b\n} from "https://evil.example/m.js";',
         'new Image().src = "http://x/a.png"', 'document.createElement("script")']
E2_NO_ID = [
    '<svg viewBox="0 0 1 1" role="img" aria-labelledby="d9"><title>t</title><desc id="d9">d</desc></svg>',
    '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t9"><title id="t9">t</title><desc>d</desc></svg>',
]
PARAMETRIZED = {
    "test_e1_rejects_loading_outside_the_file": E1_LOADING,
    "test_e1_rejects_base_and_meta_refresh": E1_HEAD,
    "test_e1_rejects_css_url_and_import": E1_CSS,
    "test_e1_rejects_network_in_inline_script": E1_JS,
    "test_e2_title_or_desc_without_id": E2_NO_ID,
}
ORIGIN_CASE_COUNT = 69  # 移植元で `python -m pytest --collect-only` を実行した結果（2026-11-25）


def page(body=SVG_OK + TABS_OK, head_extra="", sources="src/a.py@abc123",
         style=":root{--a:#fff}@media (prefers-color-scheme: dark){:root{--a:#000}}",
         title="図の page", viewport=True, script=""):
    meta_src = f'<meta name="diagram-sources" content="{sources}">' if sources is not None else ""
    vp = '<meta name="viewport" content="width=device-width">' if viewport else ""
    return (f'<!doctype html><html><head><meta charset="utf-8">{vp}<title>{title}</title>{meta_src}'
            f'<style>{style}</style>{head_extra}</head><body>{body}<script>{script}</script></body></html>')


def codes(errs):
    return {e.split(" ", 1)[0] for e in errs}


def clean_env():
    """GIT_ で始まる変数を除いた環境（hook の中から走らされても外側の index に書かない）。"""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


class DiagramHtmlTest(unittest.TestCase):
    def setUp(self):
        # 移植元の autouse fixture _isolate_git_env と repo fixture に当たる
        saved_git = {k: v for k, v in os.environ.items() if k.startswith("GIT_")}
        for k in saved_git:
            del os.environ[k]
        self.addCleanup(os.environ.update, saved_git)  # setUp の途中で落ちても戻す
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.repo = self.base / "repo"
        (self.repo / "src").mkdir(parents=True)
        (self.repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
        (self.repo / "untracked.py").write_text("y = 2\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True, env=clean_env())
        subprocess.run(["git", "add", "src/a.py"], cwd=self.repo, check=True, env=clean_env())

    def errors_of(self, html, check_sources=True, allow_untracked_prefixes=()):
        f = self.repo / "fig.html"
        f.write_text(html, encoding="utf-8")
        return cdh.check_file(f, self.repo, check_sources, allow_untracked_prefixes)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), *args], capture_output=True, text=True,
                              encoding="utf-8", env=clean_env())

    # ---------- positive ----------
    def test_valid_page_has_no_errors(self):
        self.assertEqual(self.errors_of(page()), [])

    def test_external_anchor_link_is_allowed(self):
        self.assertEqual(self.errors_of(page(body=SVG_OK + TABS_OK + '<a href="https://example.com/">出典</a>')), [])

    def test_aria_hidden_svg_is_not_checked(self):
        hidden = '<svg width="0" height="0" aria-hidden="true"><defs><marker id="m"/></defs></svg>'
        self.assertEqual(self.errors_of(page(body=hidden + SVG_OK + TABS_OK)), [])

    def test_data_uri_and_fragment_are_allowed(self):
        body = SVG_OK + TABS_OK + '<img src="data:image/png;base64,AAAA" alt="">' + \
            '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t2 d2"><title id="t2">t</title><desc id="d2">d</desc><use href="#ah"/></svg>'
        self.assertEqual(self.errors_of(page(body=body)), [])

    def test_source_with_commit_suffix_is_accepted(self):
        self.assertEqual(self.errors_of(page(sources="src/a.py@0123abc;src/a.py;./src/a.py@abc1234")), [])

    def test_source_path_with_at_sign_and_no_commit(self):
        """path 自体に @ を含む時、commit でない後ろを切らない。"""
        d = self.repo / "x@2"
        d.mkdir()
        (d / "a.py").write_text("q = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "x@2/a.py"], cwd=self.repo, check=True, env=clean_env())
        self.assertEqual(self.errors_of(page(sources="x@2/a.py;x@2/a.py@abc1234")), [])

    def test_template_passes_without_sources(self):
        self.assertEqual(cdh.check_file(TEMPLATE, REPO_ROOT, False, ()), [])

    # ---------- E1 読み込み ----------
    def test_e1_rejects_loading_outside_the_file(self):
        for snippet in E1_LOADING:
            with self.subTest(snippet=snippet):
                self.assertIn("E1", codes(self.errors_of(page(body=SVG_OK + TABS_OK + snippet))))

    def test_e1_rejects_base_and_meta_refresh(self):
        for head in E1_HEAD:
            with self.subTest(head=head):
                self.assertIn("E1", codes(self.errors_of(page(head_extra=head))))

    def test_e1_rejects_css_url_and_import(self):
        for css in E1_CSS:
            with self.subTest(css=css):
                self.assertIn("E1", codes(self.errors_of(page(style=css + "@media (prefers-color-scheme: dark){}"))))

    def test_e1_rejects_inline_style_attribute_url(self):
        self.assertIn("E1", codes(self.errors_of(
            page(body=SVG_OK + TABS_OK + '<div style="background:url(x.png)"></div>'))))

    def test_e1_rejects_network_in_inline_script(self):
        for js in E1_JS:
            with self.subTest(js=js):
                self.assertIn("E1", codes(self.errors_of(page(script=js))))

    # ---------- E2 svg の title・desc ----------
    def test_e2_missing_title(self):
        svg = '<svg viewBox="0 0 1 1" role="img" aria-labelledby="d9"><desc id="d9">d</desc></svg>'
        self.assertIn("E2", codes(self.errors_of(page(body=svg + TABS_OK))))

    def test_e2_missing_desc(self):
        svg = '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t9"><title id="t9">t</title></svg>'
        self.assertIn("E2", codes(self.errors_of(page(body=svg + TABS_OK))))

    def test_e2_title_only_inside_a_child_is_not_enough(self):
        svg = ('<svg viewBox="0 0 1 1" role="img" aria-labelledby="t9 d9"><g><title id="t9">t</title>'
               '<desc id="d9">d</desc></g></svg>')
        self.assertIn("E2", codes(self.errors_of(page(body=svg + TABS_OK))))

    def test_e2_title_or_desc_without_id(self):
        for svg in E2_NO_ID:
            with self.subTest(svg=svg):
                errs = self.errors_of(page(body=svg + TABS_OK))
                self.assertTrue(any(e.startswith("E2") and "id が無い" in e for e in errs), errs)

    def test_e2_missing_role_img(self):
        svg = '<svg viewBox="0 0 1 1" aria-labelledby="t9 d9"><title id="t9">t</title><desc id="d9">d</desc></svg>'
        self.assertIn("E2", codes(self.errors_of(page(body=svg + TABS_OK))))

    def test_e2_missing_aria_labelledby(self):
        svg = '<svg viewBox="0 0 1 1" role="img"><title id="t9">t</title><desc id="d9">d</desc></svg>'
        errs = self.errors_of(page(body=svg + TABS_OK))
        self.assertTrue(any(e.startswith("E2") and "aria-labelledby が無い" in e for e in errs), errs)

    def test_e2_aria_labelledby_points_elsewhere(self):
        svg = ('<p id="other">x</p><svg viewBox="0 0 1 1" role="img" aria-labelledby="other">'
               '<title id="t9">t</title><desc id="d9">d</desc></svg>')
        self.assertIn("E2", codes(self.errors_of(page(body=svg + TABS_OK))))

    # ---------- E3 diagram-sources ----------
    def test_e3_missing_meta(self):
        self.assertIn("E3", codes(self.errors_of(page(sources=None))))

    def test_e3_missing_path(self):
        self.assertIn("E3", codes(self.errors_of(page(sources="src/nope.py"))))

    def test_e3_untracked_file(self):
        self.assertIn("E3", codes(self.errors_of(page(sources="untracked.py"))))

    def test_e3_untracked_allowed_by_prefix(self):
        self.assertEqual(self.errors_of(page(sources="untracked.py"), allow_untracked_prefixes=("untracked",)), [])

    def test_e3_outside_root_and_directory(self):
        (self.base / "outside_x.py").write_text("z = 3\n", encoding="utf-8")  # 在る file でも root の外は不合格
        errs = self.errors_of(page(sources="../outside_x.py"))
        self.assertTrue(any(e.startswith("E3") and "repo の外" in e for e in errs), errs)
        errs = self.errors_of(page(sources="src"))
        self.assertTrue(any(e.startswith("E3") and "directory" in e for e in errs), errs)

    def test_e3_disabled_by_no_sources(self):
        self.assertEqual(self.errors_of(page(sources=None), check_sources=False), [])

    # ---------- E4 タブ ----------
    def test_e4_tab_points_to_missing_panel(self):
        body = SVG_OK + '<div role="tablist"><button role="tab" aria-controls="nope">A</button></div>'
        errs = self.errors_of(page(body=body))
        self.assertTrue(any(e.startswith("E4") and "指す id が無い" in e for e in errs), errs)

    def test_e4_tab_points_to_non_panel(self):
        body = SVG_OK + '<div role="tablist"><button role="tab" aria-controls="x">A</button></div><div id="x"></div>'
        self.assertIn("E4", codes(self.errors_of(page(body=body))))

    def test_e4_panel_not_pointed_by_any_tab(self):
        body = SVG_OK + TABS_OK + '<section role="tabpanel" id="lonely">y</section>'
        self.assertIn("E4", codes(self.errors_of(page(body=body))))

    def test_e4_panel_without_id(self):
        body = SVG_OK + TABS_OK + '<section role="tabpanel">y</section>'
        errs = self.errors_of(page(body=body))
        self.assertTrue(any(e.startswith("E4") and "id の無い tabpanel" in e for e in errs), errs)

    # ---------- E5・E6 ----------
    def test_e5_missing_viewport(self):
        self.assertIn("E5", codes(self.errors_of(page(viewport=False))))

    def test_e5_dark_mode_only_in_comment(self):
        self.assertIn("E5", codes(self.errors_of(page(style="/* prefers-color-scheme */ body{color:#000}"))))

    def test_e6_missing_page_title(self):
        self.assertIn("E6", codes(self.errors_of(page(title=""))))

    # ---------- CLI ----------
    def test_cli_exit_codes_and_messages(self):
        good = self.repo / "good.html"
        good.write_text(page(), encoding="utf-8")
        bad = self.repo / "bad.html"
        bad.write_text(page(title=""), encoding="utf-8")
        ok = self.run_cli(str(good), "--root", str(self.repo))
        self.assertTrue(ok.returncode == 0 and ok.stdout.startswith("OK "), ok.stdout + ok.stderr)
        ng = self.run_cli(str(good), str(bad), "--root", str(self.repo))
        self.assertTrue(ng.returncode == 1 and "NG " in ng.stdout and "E6" in ng.stdout, ng.stdout)
        missing = self.run_cli(str(self.repo / "none.html"), "--root", str(self.repo))
        self.assertTrue(missing.returncode == 1 and "file が無い" in missing.stdout, missing.stdout)

    def test_cli_no_sources_flag(self):
        f = self.repo / "nosrc.html"
        f.write_text(page(sources=None), encoding="utf-8")
        self.assertEqual(self.run_cli(str(f), "--root", str(self.repo)).returncode, 1)
        self.assertEqual(self.run_cli(str(f), "--root", str(self.repo), "--no-sources").returncode, 0)


class CaseCountTest(unittest.TestCase):
    def test_case_count_matches_origin(self):
        """移植元と同じ 69 件（非 parametrize の関数 + parametrize の値の数）であること。"""
        methods = [m for m in dir(DiagramHtmlTest) if m.startswith("test_")]
        for name in PARAMETRIZED:
            self.assertIn(name, methods)
        plain = len(methods) - len(PARAMETRIZED)
        total = plain + sum(len(v) for v in PARAMETRIZED.values())
        self.assertEqual(len(methods), 34)
        self.assertEqual(total, ORIGIN_CASE_COUNT)


if __name__ == "__main__":
    unittest.main()
