"""doc_hygiene.py（人向けは HTML・エージェント向けは md か JSON の分類と、古い文書の残りの検査）の試験。

純粋な関数は単体で、git の振る舞いは一時ディレクトリに git init したリポジトリで試す。
対応: .tmp/work/cr-111/design.md（第 7 版）の 9.1〜9.3。課題は compliance-status.json の CR-111。
実行: python .claude/hooks/test_doc_hygiene.py
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "doc_hygiene.py"
GIT = shutil.which("git")

CONFIG = {
    "schema": "doc-audience/v1",
    "extensions": [".md", ".html"],
    "rules": [
        {"glob": "docs/**", "audience": "human", "formats": [".html", ".json"], "reason": "人向け"},
        {"glob": "README.md", "audience": "exempt", "formats": None, "reason": "GitHub の入口"},
        {"glob": "LICENSE", "audience": "exempt", "formats": None, "reason": "ライセンス"},
        {"glob": ".claude/skills/*/templates/**", "audience": "exempt", "formats": None, "reason": "雛形"},
        {"glob": ".claude/skills/*/examples/**", "audience": "exempt", "formats": None, "reason": "例"},
        {"glob": "CLAUDE.md", "audience": "ai", "formats": [".md", ".json"], "reason": "指示"},
        {"glob": ".claude/**", "audience": "ai", "formats": [".md", ".json"], "reason": "仕組み"},
        {"glob": "workflows/**", "audience": "ai", "formats": [".md", ".json"], "reason": "プロンプト"},
        {"glob": "issue/**", "audience": "ai", "formats": [".md", ".json"], "reason": "票"},
    ],
    "retired_dir_names": ["archive", "archives", "old", "backup", "backups", "deprecated", "legacy", "trash", "退避", "旧"],
    "reference_exclude": [
        {"glob": ".claude/review-history/**", "reason": "履歴"},
        {"glob": ".claude/skills/_shared/compliance-status.json", "json_fields": ["note", "finding", "acceptance"],
         "reason": "課題の経緯"},
    ],
    "orphan_scope": ["workflows/**", "issue/**"],
    "orphan_exclude": [
        {"glob": "**/README.md", "reason": "入口"},
        {"glob": "workflows/**/examples/**", "reason": "README はディレクトリ単位で案内する"},
    ],
}


def load_module():
    spec = importlib.util.spec_from_file_location("doc_hygiene", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git(cwd, *args):
    p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                       cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        raise AssertionError(f"git {args}: {p.stderr}")
    return p.stdout


class Repo:
    def __init__(self, top, config=CONFIG, init=True):
        self.root = top / "proj"
        self.root.mkdir(parents=True)
        self.top = top
        if config is not None:
            self.write(".claude/doc-audience.json", json.dumps(config, ensure_ascii=False, indent=2))
        if init:
            git(self.root, "init", "-q")

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")

    def add(self, *rels):
        git(self.root, "add", "--", *(rels or ["."]))

    def rm(self, *rels):
        git(self.root, "rm", "-q", "-r", "--", *rels)

    def mv(self, a, b):
        git(self.root, "mv", a, b)

    def commit(self, msg="c"):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", msg, "--allow-empty")

    def check(self, *args, env=None):
        e = dict(os.environ, PYTHONUTF8="1", GIT_CEILING_DIRECTORIES=str(self.top))
        e.pop("DOC_HYGIENE_TEST_RAISE", None)
        if env:
            e.update(env)
        p = subprocess.run([sys.executable, str(SCRIPT), "check", *args, "--root", str(self.root)],
                           capture_output=True, text=True, encoding="utf-8", env=e)
        return p.returncode, p.stdout, p.stderr


# ---------------------------------------------------------------- 9.1 単体
class TestPure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_module()

    def test_glob_double_star_matches_zero_or_more_dirs(self):  # U1
        r = self.m.glob_to_regex("docs/**")
        self.assertTrue(r.fullmatch("docs/a.html"))
        self.assertTrue(r.fullmatch("docs/x/y.html"))
        self.assertFalse(r.fullmatch("docsx/a.html"))
        r2 = self.m.glob_to_regex("**/README.md")
        self.assertTrue(r2.fullmatch("README.md"))
        self.assertTrue(r2.fullmatch("a/b/README.md"))

    def test_glob_escapes_dot(self):  # U2
        self.assertFalse(self.m.glob_to_regex(".claude/**").fullmatch("xclaude/a.md"))

    def test_glob_single_star_does_not_cross_slash(self):  # U3
        r = self.m.glob_to_regex(".claude/skills/*/templates/**")
        self.assertTrue(r.fullmatch(".claude/skills/a/templates/t.html"))
        self.assertFalse(r.fullmatch(".claude/skills/a/b/templates/t.html"))

    def test_classify_first_rule_wins(self):  # U4
        cfg = self.m.load_config(json.loads(json.dumps(CONFIG)))
        self.assertEqual(self.m.classify("README.md", cfg["rules"])["audience"], "exempt")
        self.assertEqual(self.m.classify("workflows/README.md", cfg["rules"])["audience"], "ai")
        self.assertIsNone(self.m.classify("notes.html", cfg["rules"]))

    def test_retired_dir_casefold_and_japanese(self):  # U5
        got = self.m.retired_dirs(["workflows/Old/x.md", "docs/退避/x.html", "workflows/older/x.md"],
                                  CONFIG["retired_dir_names"])
        self.assertEqual(sorted(got), ["docs/退避", "workflows/Old"])

    def test_extract_refs_skips_url_and_rev_form(self):  # U6
        refs = [c for c, _ in self.m.extract_refs("see https://x/docs/a.md and git show f7fd757:docs/b.md and (docs/c.md)")]
        self.assertIn("docs/c.md", refs)
        self.assertNotIn("docs/b.md", refs)
        self.assertFalse(any("x/docs/a.md" in c or c == "docs/a.md" for c in refs))

    def test_extract_refs_strips_anchor_and_period(self):  # U7
        self.assertEqual([c for c, _ in self.m.extract_refs("docs/a.html#s1.")], ["docs/a.html"])

    def test_documented_workarounds(self):  # U12
        self.assertEqual(self.m.extract_refs("git show abc1234:docs/README.md と docs の README"), [])
        for bad in ("`<対象>docs/README.md`", "移植先の docs/README.md"):
            with self.subTest(bad):
                self.assertEqual([c for c, _ in self.m.extract_refs(bad)], ["docs/README.md"])

    def test_extract_refs_line_numbers_and_word(self):  # U11
        refs = self.m.extract_refs("archive へ退避\n参照：workflows/a.mdを見る\n**workflows/b.md**\n`docs/review-*.md`")
        self.assertEqual(refs, [("workflows/a.md", 2), ("workflows/b.md", 3)])

    def test_resolve_relative_and_root(self):  # U8
        self.assertEqual(self.m.resolve("../../archive/a.md", "workflows/x/README.md"), {"archive/a.md"})
        self.assertEqual(self.m.resolve("a.md", "issue/README.md"), {"a.md", "issue/a.md"})
        self.assertEqual(self.m.resolve("../../../x.md", "a/README.md"), set())

    def test_sanitize_control_chars(self):  # U9
        self.assertEqual(self.m.sanitize("a\nb\u202ec"), "a\\u000ab\\u202ec")

    def test_load_config_rejects_bad_config(self):  # U10
        def broken(fn):
            d = json.loads(json.dumps(CONFIG))
            fn(d)
            return d
        cases = {
            "audience": broken(lambda d: d["rules"][0].update(audience="x")),
            "reason_blank": broken(lambda d: d["rules"][0].update(reason=" ")),
            "missing_rules": broken(lambda d: d.pop("rules")),
            "glob_not_str": broken(lambda d: d["rules"][0].update(glob=3)),
            "json_fields_str": broken(lambda d: d["reference_exclude"][1].update(json_fields="note")),
        }
        for name, d in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                self.m.load_config(d)


# ---------------------------------------------------------------- 9.2 結合（--staged）
H3 = "VIOLATION H-3 {g}: 消した {p} を参照している"


@unittest.skipUnless(GIT, "git が無い")
class TestStaged(unittest.TestCase):
    def setUp(self):
        self.top = Path(tempfile.mkdtemp())
        self.r = Repo(self.top)
        self.r.write("README.md", "# r\n")
        self.r.write("workflows/README.md", "# w\n")
        self.r.write("issue/README.md", "# i\n")
        self.r.commit("base")

    def tearDown(self):
        shutil.rmtree(self.top, ignore_errors=True)

    def staged(self):
        return self.r.check("--staged")

    def test_staged_new_md_under_docs_is_h1(self):  # T1
        self.r.write("docs/x.md", "x\n"); self.r.add()
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, ["VIOLATION H-1 docs/x.md: 分類の外（doc-audience.json の rules）", "SUMMARY violations=1 reports=0"]))

    def test_staged_new_prompt_referenced_passes(self):  # T2
        self.r.write("workflows/a.md", "a\n")
        self.r.write("workflows/README.md", "# w\n- [a](a.md)\n"); self.r.add()
        code, out, _ = self.staged()
        self.assertEqual((code, out.strip()), (0, "SUMMARY violations=0 reports=0"))

    def test_staged_root_html_is_h1(self):  # T3
        self.r.write("notes.html", "<p>x</p>\n"); self.r.add()
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, ["VIOLATION H-1 notes.html: 分類の外（doc-audience.json の rules）", "SUMMARY violations=1 reports=0"]))

    def test_staged_skill_template_html_is_exempt(self):  # T4
        self.r.write(".claude/skills/s/templates/t.html", "<p>t</p>\n"); self.r.add()
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_staged_archive_dir_is_h2(self):  # T5
        self.r.write(".claude/archive/x.md", "x\n"); self.r.add()
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, ["VIOLATION H-2 .claude/archive/: 退避用のディレクトリ。消した物は git の履歴から読む", "SUMMARY violations=1 reports=0"]))

    def test_staged_japanese_retired_dir_is_h2(self):  # T6
        self.r.write(".claude/退避/x.md", "x\n"); self.r.add()
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, ["VIOLATION H-2 .claude/退避/: 退避用のディレクトリ。消した物は git の履歴から読む", "SUMMARY violations=1 reports=0"]))

    def test_existing_h1_h2_do_not_block_unrelated_commit(self):  # T7
        self.r.write("docs/old.md", "o\n"); self.r.write("archive/a.md", "a\n"); self.r.commit("bad base")
        self.r.write("workflows/README.md", "# w2\n"); self.r.add()
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_delete_referenced_file_is_h3(self):  # T8
        self.r.write("workflows/a.md", "a\n"); self.r.write("workflows/README.md", "# w\n\n- workflows/a.md\n")
        self.r.commit()
        self.r.rm("workflows/a.md")
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, [H3.format(g="workflows/README.md:3", p="workflows/a.md"), "SUMMARY violations=1 reports=0"]))

    def test_delete_with_fixed_reference_passes(self):  # T9
        self.r.write("workflows/a.md", "a\n"); self.r.write("workflows/README.md", "# w\n\n- workflows/a.md\n")
        self.r.commit()
        self.r.rm("workflows/a.md"); self.r.write("workflows/README.md", "# w\n"); self.r.add()
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_move_md_to_html_with_stale_ref_is_h3(self):  # T10
        self.r.write("docs/x.md", "same body\n"); self.r.write("README.md", "# r\ndocs/x.md\n"); self.r.commit()
        self.r.mv("docs/x.md", "docs/x.html")
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, [H3.format(g="README.md:2", p="docs/x.md"), "SUMMARY violations=1 reports=0"]))

    def test_move_md_to_html_with_fixed_ref_passes(self):  # T11
        self.r.write("docs/x.md", "same body\n"); self.r.write("README.md", "# r\ndocs/x.md\n"); self.r.commit()
        self.r.mv("docs/x.md", "docs/x.html"); self.r.write("README.md", "# r\ndocs/x.html\n"); self.r.add()
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_delete_one_of_same_stem_passes_other_ref(self):  # T12
        self.r.write(".claude/r/checks.md", "m\n"); self.r.write(".claude/r/checks.json", "{}\n")
        self.r.write("README.md", "# r\n.claude/r/checks.json\n"); self.r.commit()
        self.r.rm(".claude/r/checks.md")
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_rev_form_reference_passes(self):  # T13
        self.r.write("workflows/a.md", "a\n"); self.r.write("README.md", "# r\ngit show abc1234:workflows/a.md\n")
        self.r.write("workflows/README.md", "# w\n- [a](a.md)\n"); self.r.commit()
        self.r.rm("workflows/a.md"); self.r.write("workflows/README.md", "# w\n"); self.r.add()
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def _json_case(self, data):
        self.r.write("workflows/a.md", "a\n"); self.r.write("workflows/README.md", "# w\n- [a](a.md)\n")
        self.r.write(".claude/skills/_shared/compliance-status.json", json.dumps(data, ensure_ascii=False, indent=2))
        self.r.commit()
        self.r.rm("workflows/a.md"); self.r.write("workflows/README.md", "# w\n"); self.r.add()
        return self.staged()

    def test_json_fields_excluded(self):  # T14
        self.assertEqual(self._json_case({"findings": [{"note": "workflows/a.md を消した", "plan": "x"}]})[0], 0)

    def test_json_other_field_is_h3_with_key_path(self):  # T15
        code, out, _ = self._json_case({"findings": [{"note": "n", "plan": "workflows/a.md"}]})
        self.assertEqual((code, out.splitlines()), (1, [
            H3.format(g=".claude/skills/_shared/compliance-status.json#findings[0].plan", p="workflows/a.md"),
            "SUMMARY violations=1 reports=0"]))

    def test_json_field_deep_key_excluded(self):  # T16
        self.assertEqual(self._json_case({"a": {"b": [{"note": "workflows/a.md"}]}})[0], 0)

    def test_prefix_name_not_matched(self):  # T17
        self.r.write("workflows/x/review.md", "r\n"); self.r.write("workflows/x/review-changes.md", "c\n")
        self.r.write("workflows/README.md", "# w\n- workflows/x/review-changes.md\n- workflows/x/review.md\n"); self.r.commit()
        self.r.rm("workflows/x/review.md"); self.r.write("workflows/README.md", "# w\n- workflows/x/review-changes.md\n")
        self.r.add()
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_delete_dir_relative_link_is_h3(self):  # T18
        self.r.write("archive2/x/a.md", "a\n"); self.r.write("archive2/x/b.md", "b\n"); self.r.write("archive2/keep.txt", "k\n")
        self.r.write("workflows/x/README.md", "# x\n[old](../../archive2/x/)\n"); self.r.commit()
        self.r.rm("archive2/x")
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, [H3.format(g="workflows/x/README.md:2", p="archive2/x/"), "SUMMARY violations=1 reports=0"]))

    def test_one_level_dir_word_not_matched(self):  # T19
        self.r.write("archive2/a.md", "a\n"); self.r.write("README.md", "# r\narchive2 という名前\n"); self.r.commit()
        self.r.rm("archive2")
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_same_dir_relative_ref_is_h3(self):  # T20
        self.r.write("issue/a.md", "a\n"); self.r.write("issue/README.md", "# i\n- [a](a.md)\n"); self.r.commit()
        self.r.rm("issue/a.md")
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, [H3.format(g="issue/README.md:2", p="issue/a.md"), "SUMMARY violations=1 reports=0"]))

    def test_same_dir_name_of_existing_file_passes(self):  # T21
        self.r.write("issue/a.md", "a\n"); self.r.write("issue/README.md", "# i\nこの README.md と [a](a.md)\n"); self.r.commit()
        self.r.rm("issue/a.md"); self.r.write("issue/README.md", "# i\nこの README.md\n"); self.r.add()
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_reference_exclude_glob_passes(self):  # T22
        self.r.write("workflows/a.md", "a\n"); self.r.write("workflows/README.md", "# w\n- [a](a.md)\n")
        self.r.write(".claude/review-history/r.json", '{"t": "workflows/a.md"}\n'); self.r.commit()
        self.r.rm("workflows/a.md"); self.r.write("workflows/README.md", "# w\n"); self.r.add()
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_new_unreferenced_issue_is_h4(self):  # T23
        self.r.write("issue/new.md", "n\n"); self.r.add()
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, ["VIOLATION H-4 issue/new.md: どこからも参照されない（消すか、入口から案内する）", "SUMMARY violations=1 reports=0"]))

    def test_examples_not_orphan(self):  # T24
        self.r.write("workflows/c/examples/e.md", "e\n"); self.r.add()
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_existing_orphan_does_not_block(self):  # T25
        self.r.write("workflows/z.md", "z\n"); self.r.commit("orphan base")
        self.r.write("workflows/README.md", "# w changed\n"); self.r.add()
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_orphan_caused_by_deleting_referrer_is_h4(self):  # T26
        self.r.write("workflows/b.md", "b\n"); self.r.write("workflows/c.md", "see workflows/b.md\n")
        self.r.write("workflows/README.md", "# w\n- [c](c.md)\n"); self.r.commit()
        self.r.rm("workflows/c.md"); self.r.write("workflows/README.md", "# w\n"); self.r.add()
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, ["VIOLATION H-4 workflows/b.md: どこからも参照されない（消すか、入口から案内する）", "SUMMARY violations=1 reports=0"]))

    def test_unrelated_path_under_deleted_top_dir_passes(self):  # T28
        self.r.write("archive/x/a.md", "a\n"); self.r.write("README.md", "# r\n.tmp/archive/handoffs/released/ と archive/handoffs/released/\n")
        self.r.commit()
        self.r.rm("archive")
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_os_path_not_in_head_passes(self):  # T29
        self.r.write("dev/a.md", "a\n"); self.r.write("README.md", "# r\n> /dev/null\n"); self.r.commit()
        self.r.rm("dev")
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_top_level_dir_itself_not_counted(self):  # T29b
        self.r.write("docs2/a.md", "a\n"); self.r.write("README.md", "# r\n移植先の docs2/ に置く\n"); self.r.commit()
        self.r.rm("docs2")
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_deep_dir_itself_counted(self):  # T29c
        self.r.write("archive2/x/a.md", "a\n"); self.r.write("workflows/README.md", "# w\narchive2/x/ を見る\n"); self.r.commit()
        self.r.rm("archive2")
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, [H3.format(g="workflows/README.md:2", p="archive2/x/"), "SUMMARY violations=1 reports=0"]))

    def test_fullwidth_colon_and_japanese_suffix(self):  # T29d
        self.r.write("workflows/a.md", "a\n"); self.r.write("workflows/README.md", "# w\n参照：workflows/a.mdを見る\n"); self.r.commit()
        self.r.rm("workflows/a.md")
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, [H3.format(g="workflows/README.md:2", p="workflows/a.md"), "SUMMARY violations=1 reports=0"]))

    def test_path_inside_html_fragment_in_json_is_found(self):  # T29f
        self.r.write("docs/a.md", "a\n"); self.r.write("docs/index.html", "<p>i</p>\n")
        self.r.write("docs/pages/x.json", '{\n  "a": 1,\n  "b": "<code>docs/a.md</code>"\n}\n'); self.r.commit()
        self.r.rm("docs/a.md")
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, [H3.format(g="docs/pages/x.json:3", p="docs/a.md"), "SUMMARY violations=1 reports=0"]))

    def test_placeholder_angle_brackets_ignored(self):  # T29e
        self.r.write("docs/a.md", "a\n"); self.r.write("docs/index.html", "<p>i</p>\n")
        self.r.write("README.md", "# r\n雛形: docs/<name>.md\n"); self.r.commit()
        self.r.rm("docs/a.md")
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_glob_candidate_ignored(self):  # T30
        self.r.write("docs/review-a.md", "a\n"); self.r.write("docs/index.html", "<p>i</p>\n")
        self.r.write("README.md", "# r\n`docs/review-*.md`\n"); self.r.commit()
        self.r.rm("docs/review-a.md")
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))

    def test_bold_path_is_found(self):  # T31
        self.r.write("workflows/a.md", "a\n"); self.r.write("workflows/README.md", "# w\n\n\n**workflows/a.md**\n"); self.r.commit()
        self.r.rm("workflows/a.md")
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, [H3.format(g="workflows/README.md:4", p="workflows/a.md"), "SUMMARY violations=1 reports=0"]))

    def test_h2_one_line_per_dir(self):  # T33
        self.r.write(".claude/archive/a.md", "a\n"); self.r.write(".claude/archive/b.md", "b\n"); self.r.add()
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, [
            "VIOLATION H-2 .claude/archive/: 退避用のディレクトリ。消した物は git の履歴から読む",
            "SUMMARY violations=1 reports=0"]))

    def test_output_order(self):  # T34
        self.r.write("workflows/a.md", "a\n"); self.r.write("workflows/README.md", "# w\n- workflows/a.md\n"); self.r.commit()
        self.r.rm("workflows/a.md"); self.r.write("docs/x.md", "x\n"); self.r.add()
        code, out, _ = self.staged()
        self.assertEqual((code, out.splitlines()), (1, [
            "VIOLATION H-1 docs/x.md: 分類の外（doc-audience.json の rules）",
            H3.format(g="workflows/README.md:2", p="workflows/a.md"),
            "SUMMARY violations=2 reports=0"]))

    def test_amend_uses_head_parent_as_base(self):  # T32
        self.r.write("workflows/a.md", "a\n"); self.r.write("workflows/README.md", "# w\n- workflows/a.md\n"); self.r.commit()
        self.r.rm("workflows/a.md"); self.r.commit("delete")
        code, out, _ = self.r.check("--staged", "--base", "HEAD^")
        self.assertEqual((code, out.splitlines()), (1, [H3.format(g="workflows/README.md:2", p="workflows/a.md"), "SUMMARY violations=1 reports=0"]))
        self.assertEqual(self.staged()[:2], (0, "SUMMARY violations=0 reports=0\n"))  # 基準が HEAD なら変更なし


@unittest.skipUnless(GIT, "git が無い")
class TestFirstCommit(unittest.TestCase):
    def test_first_commit_without_head(self):  # T27
        top = Path(tempfile.mkdtemp())
        try:
            r = Repo(top)
            r.write("docs/x.md", "x\n"); r.add()
            code, out, _ = r.check("--staged")
            self.assertEqual((code, out.splitlines()), (1, [
                "VIOLATION H-1 docs/x.md: 分類の外（doc-audience.json の rules）", "SUMMARY violations=1 reports=0"]))
        finally:
            shutil.rmtree(top, ignore_errors=True)


# ---------------------------------------------------------------- 9.3 結合（--worktree・--all・誤り）
@unittest.skipUnless(GIT, "git が無い")
class TestOtherModes(unittest.TestCase):
    def setUp(self):
        self.top = Path(tempfile.mkdtemp())
        self.r = Repo(self.top)
        self.r.write("README.md", "# r\n")
        self.r.write("workflows/README.md", "# w\n")
        self.r.commit("base")

    def tearDown(self):
        shutil.rmtree(self.top, ignore_errors=True)

    def test_worktree_unstaged_delete_is_h3(self):  # W1
        self.r.write("workflows/a.md", "a\n"); self.r.write("workflows/README.md", "# w\n- workflows/a.md\n"); self.r.commit()
        os.remove(self.r.root / "workflows" / "a.md")
        self.assertEqual(self.r.check("--staged")[:2], (0, "SUMMARY violations=0 reports=0\n"))
        code, out, _ = self.r.check("--worktree")
        self.assertEqual((code, out.splitlines()), (1, [H3.format(g="workflows/README.md:2", p="workflows/a.md"), "SUMMARY violations=1 reports=0"]))

    def test_all_reports_existing_h1_and_orphan(self):  # A1
        self.r.write("docs/old.md", "o\n"); self.r.write("workflows/z.md", "z\n"); self.r.commit()
        code, out, _ = self.r.check("--all")
        self.assertEqual((code, out.splitlines()), (1, [
            "VIOLATION H-1 docs/old.md: 分類の外（doc-audience.json の rules）",
            "VIOLATION H-4 workflows/z.md: どこからも参照されない（消すか、入口から案内する）",
            "SUMMARY violations=2 reports=0"]))

    def test_all_missing_path_is_report_only(self):  # A2
        self.r.write("workflows/README.md", "# w\ndocs/gone.md\n"); self.r.commit()
        code, out, _ = self.r.check("--all")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), ["REPORT H-3 workflows/README.md:2: 実在しない docs/gone.md",
                                            "SUMMARY violations=0 reports=1"])

    def test_bad_config_json_exit2(self):  # E1
        self.r.write(".claude/doc-audience.json", "{not json")
        code, out, err = self.r.check("--staged")
        self.assertEqual(code, 2)
        self.assertIn("doc-audience.json", err)
        self.assertNotIn(str(self.r.root), err)
        self.assertNotIn(self.r.root.as_posix(), err)

    def test_missing_config_exit0(self):  # E2
        os.remove(self.r.root / ".claude" / "doc-audience.json")
        self.assertEqual(self.r.check("--staged")[:2], (0, ""))

    def assert_clean_error(self, out, err, root):
        self.assertEqual(out, "")
        self.assertTrue(err.startswith("doc_hygiene: "), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        for x in (str(root), Path(root).as_posix(), str(SCRIPT), SCRIPT.as_posix()):
            self.assertNotIn(x, err)

    def test_not_a_repo_exit2(self):  # E3
        top = Path(tempfile.mkdtemp())
        try:
            r = Repo(top, init=False)
            code, out, err = r.check("--staged")
            self.assertEqual(code, 2)
            self.assert_clean_error(out, err, r.root)
        finally:
            shutil.rmtree(top, ignore_errors=True)

    def test_unexpected_exception_exit3(self):  # E4
        code, out, err = self.r.check("--staged", env={"DOC_HYGIENE_TEST_RAISE": "1"})
        self.assertEqual((code, out), (3, ""))
        self.assertEqual(err.strip(), "doc_hygiene: 想定外の例外（RuntimeError）")

    def test_output_has_no_absolute_path(self):  # E5
        self.r.write("workflows/a.md", "a\n"); self.r.write("workflows/README.md", "# w\n- workflows/a.md\n"); self.r.commit()
        self.r.rm("workflows/a.md"); self.r.write("docs/x.md", "x\n"); self.r.add()
        h1 = "VIOLATION H-1 docs/x.md: 分類の外（doc-audience.json の rules）"
        for mode in ("--staged", "--all"):
            with self.subTest(mode):
                code, out, err = self.r.check(mode)
                self.assertEqual(code, 1)
                self.assertIn(h1, out.splitlines())
                if mode == "--staged":
                    self.assertIn(H3.format(g="workflows/README.md:2", p="workflows/a.md"), out.splitlines())
                for x in (str(self.r.root), self.r.root.as_posix()):
                    self.assertNotIn(x, out + err)

    def test_git_missing_exit2(self):  # E6
        code, out, err = self.r.check("--staged", env={"PATH": ""})
        self.assertEqual(code, 2)
        self.assert_clean_error(out, err, self.r.root)

    def test_worktree_does_not_write_index(self):  # W2
        self.r.write("workflows/a.md", "a\n"); self.r.write("workflows/README.md", "# w\n- workflows/a.md\n"); self.r.commit()
        idx = self.r.root / ".git" / "index"
        # 作業ツリーのファイルの時刻だけを変えて、index の stat の項目を古くする（中身は同じ）
        st = os.stat(self.r.root / "workflows" / "README.md")
        os.utime(self.r.root / "workflows" / "README.md", (st.st_atime + 100, st.st_mtime + 100))
        os.remove(self.r.root / "workflows" / "a.md")
        before = (idx.read_bytes(), os.stat(idx).st_mtime_ns)
        code, _, _ = self.r.check("--worktree")
        self.assertEqual(code, 1)
        self.assertEqual((idx.read_bytes(), os.stat(idx).st_mtime_ns), before)

    def test_broken_json_with_fields_is_read_as_text(self):  # T35
        self.r.write("workflows/a.md", "a\n"); self.r.write("workflows/README.md", "# w\n- [a](a.md)\n")
        self.r.write(".claude/skills/_shared/compliance-status.json", "{\nworkflows/a.md\n,\nworkflows/a.md\n")
        self.r.commit()
        self.r.rm("workflows/a.md"); self.r.write("workflows/README.md", "# w\n"); self.r.add()
        code, out, _ = self.r.check("--staged")
        g = ".claude/skills/_shared/compliance-status.json"
        self.assertEqual((code, out.splitlines()), (1, [
            H3.format(g=g + ":2", p="workflows/a.md"), H3.format(g=g + ":4", p="workflows/a.md"),
            "SUMMARY violations=2 reports=0"]))

    def test_all_existing_retired_dir_is_h2(self):  # A4
        self.r.write(".claude/archive/a.md", "a\n"); self.r.commit()
        code, out, _ = self.r.check("--all")
        self.assertEqual((code, out.splitlines()), (1, [
            "VIOLATION H-2 .claude/archive/: 退避用のディレクトリ。消した物は git の履歴から読む",
            "SUMMARY violations=1 reports=0"]))

    def test_config_file_is_not_a_referrer(self):  # A3
        code, out, _ = self.r.check("--all")
        self.assertEqual((code, out.splitlines()), (0, ["SUMMARY violations=0 reports=0"]))


if __name__ == "__main__":
    unittest.main()
