"""doc_hygiene.py（人向けは HTML・エージェント向けは md か JSON の分類と、古い文書の残りの検査）の試験。

純粋な関数は単体で、git の振る舞いは一時ディレクトリに git init したリポジトリで試す。
対応: .tmp/work/cr-111/design.md（第 7 版）の 9.1〜9.3。課題は compliance-status.json の CR-111。
実行: python .claude/hooks/test_doc_hygiene.py
"""
import collections
import contextlib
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
from pathlib import Path
from unittest import mock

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
        # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
        p = subprocess.run([sys.executable, "-S", str(SCRIPT), "check", *args, "--root", str(self.root)],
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
        code, out, err = self.r.check("--worktree")
        self.assertEqual(code, 2)
        self.assertIn("doc-audience.json", err)
        self.assertNotIn(str(self.r.root), err)
        self.assertNotIn(self.r.root.as_posix(), err)

    def test_missing_config_exit0(self):  # E2
        os.remove(self.r.root / ".claude" / "doc-audience.json")
        self.assertEqual(self.r.check("--worktree")[:2], (0, ""))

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

    def test_output_survives_a_narrow_console_encoding(self):  # E6（CR-206）
        """PYTHONUTF8 の無い Windows の Bash（出力が cp1252）でも、日本語の行を UTF-8 で出して終わる"""
        self.r.write("docs/x.md", "x\n"); self.r.add()
        narrow = {"PYTHONUTF8": "0", "PYTHONIOENCODING": "cp1252"}
        for mode in ("--staged", "--all"):
            with self.subTest(mode):
                code, out, err = self.r.check(mode, env=narrow)
                self.assertEqual((code, err), (1, ""))
                self.assertIn("VIOLATION H-1 docs/x.md: 分類の外", out)
        self.assertEqual(self.r.check("--staged", env=dict(narrow, DOC_HYGIENE_TEST_RAISE="1"))[2].strip(),
                         "doc_hygiene: 想定外の例外（RuntimeError）")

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



# ---------------------------------------------------------------- 対応表（CR-187 段 B の B1。設計 .tmp/work/CR-187/ja/b1-design.md rev.5 の 4 節）
COV_REL = ".claude/doc-coverage.json"
CONFIG_COV = dict(json.loads(json.dumps(CONFIG)), coverage_config=COV_REL)
COV_REF_EXCLUDE = {"glob": COV_REL, "json_fields": ["kinds"], "reason": "kinds は glob で参照ではない"}
CONFIG_COV["reference_exclude"] = CONFIG_COV["reference_exclude"] + [COV_REF_EXCLUDE]
KIND_HOOK = {"id": "hook", "include": [".claude/hooks/*"], "exclude": [".claude/hooks/test_*"]}
KIND_SKILL = {"id": "skill", "include": [".claude/skills/*/SKILL.md"], "exclude": []}
COVERAGE = {
    "schema": "doc-coverage/v1",
    "kinds": [KIND_HOOK, KIND_SKILL],
    "excluded_kinds_note": "試験は種類に入れない",
    "entries": {".claude/hooks/a.py": {"status": "pending", "issue": "CR-1"}},
}
H5 = "VIOLATION H-5 {p}: 実装と docs の対応表（doc-coverage.json）に無い。pending と issue を足せば通る"
H5B = "VIOLATION H-5b {p}: {r}"
MANY_VERIFIED = "verified が {n} 件ある（最新の 1 件だけを残す。前の記録は git の履歴で読む）"
H5C = "VIOLATION H-5c {k}: 対応表を読めない（{r}）"
H5C_EXC = "VIOLATION H-5c {k}: 対応表の検査で想定外の例外（{e}）"
H5E_AUD = "VIOLATION H-5e .claude/doc-audience.json: {r}"
H5E_NARROW = "VIOLATION H-5e .claude/doc-coverage.json: 対象の範囲を狭めた（{k}）"
H4 = "VIOLATION H-4 {p}: どこからも参照されない（消すか、入口から案内する）"
H1X = "VIOLATION H-1 docs/x.md: 分類の外（doc-audience.json の rules）"
PORTAL_REL = ".claude/skills/docs-portal-html/scripts/build_portal.py"
LIST_HTML = "docs/impl-docs-status.html"
RENDER, ADD = f"python {PORTAL_REL} render docs/site.json", f"git add -- {LIST_HTML}"
H7 = (f"VIOLATION H-7 {LIST_HTML}: 対応表を変えたのに作り直していない。先に git status で docs と対応表を見て、"
      "add していない変更があれば、自分の物は add し、ほかの session の物なら、origin/main から作った別の作業ツリーで直すか、"
      "その担当に先に入れてもらう（残したまま作ると HTML に混ざる）。その後、この作業ツリーで次の 2 つを順に打つ: "
      f"{RENDER} ／ {ADD}")
H7_UNKNOWN = (f"VIOLATION H-7 {LIST_HTML}: 対応表に合っているかを確かめられない（{{r}}）。この作業ツリーで verify を打って"
              f"原因を直す: python {PORTAL_REL} verify docs/site.json")
H8 = "VIOLATION H-8 {p}: JSON として読めない（{n} 行目）。直して add し直す"
H8_NONE = "VIOLATION H-8 {p}: 中身を取れないので、JSON として読めるかを確かめられない"


def cov_text(cov):
    """1 項目 1 行の書き方（実物の表と同じ）。"""
    if not isinstance(cov, dict) or not isinstance(cov.get("entries"), dict):
        return json.dumps(cov, ensure_ascii=False, indent=2) + "\n"
    head = {k: v for k, v in cov.items() if k != "entries"}
    lines = ["{"] + [f"  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}," for k, v in head.items()]
    lines.append('  "entries": {')
    items = sorted(cov["entries"].items())
    lines += [f"    {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}" + ("," if i < len(items) - 1 else "")
              for i, (k, v) in enumerate(items)]
    lines += ["  }", "}"]
    return "\n".join(lines) + "\n"


def cov(**changes):
    d = json.loads(json.dumps(COVERAGE))
    d.update(changes)
    return d


def summary(v, r=0, u=0, key=True):
    return f"SUMMARY violations={v} reports={r}" + (f" unregistered={u}" if key else "")


class TestCoveragePure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_module()

    def ctx(self, extra_tree=(), texts=None):
        texts = dict({".claude/notes.md": "a.py を使う"}, **(texts or {}))
        tree = {".claude/hooks/a.py", "docs/pages/p.json", ".claude/notes.md", "README.md", *extra_tree, *texts}
        kinds = self.m.load_coverage(cov())["kinds"]
        return {"tree": tree, "kinds": kinds,
                "sections": lambda pg: {"s1"} if pg == "docs/pages/p.json" else None,
                "text": lambda path: texts.get(path)}

    def reasons_of_load(self, d):
        with self.assertRaises(self.m.CoverageError) as cm:
            self.m.load_coverage(d)
        return str(cm.exception)

    def test_load_coverage_rejects_wrong_schema(self):  # P1
        self.assertEqual(self.reasons_of_load(cov(schema="x")), "schema が doc-coverage/v1 でない")

    def test_load_coverage_rejects_bad_kinds_and_entries(self):  # P2
        self.assertEqual(self.reasons_of_load(cov(kinds={})), "kinds が配列でない")
        self.assertEqual(self.reasons_of_load(cov(kinds=[dict(KIND_HOOK, id="h"), dict(KIND_SKILL, id="h")])), "kinds の id h が重なる")
        self.assertEqual(self.reasons_of_load(cov(entries=[])), "entries が object でない")

    def test_load_coverage_reasons_table(self):  # P10
        cases = [
            ([], "最上位が object でない"),
            (cov(kinds=[{"id": "h", "include": "x", "exclude": []}]), "kinds の 0 番目の形が違う"),
            (cov(kinds=[{"id": "h", "include": ["x"]}]), "kinds の 0 番目の形が違う"),
            (cov(kinds=[{"id": "h", "include": ["x"], "exclude": [1]}]), "kinds の 0 番目の形が違う"),
            (cov(excluded_kinds_note=""), "excluded_kinds_note が空"),
            (cov(entries={"a": 1}), "entries の a が object でない"),
        ]
        for d, want in cases:
            with self.subTest(want=want, d=d):
                self.assertEqual(self.reasons_of_load(d), want)

    def test_kind_of_respects_exclude(self):  # P3
        kinds = self.m.load_coverage(cov())["kinds"]
        self.assertIsNone(self.m.kind_of(".claude/hooks/test_x.py", kinds))
        self.assertEqual(self.m.kind_of(".claude/hooks/x.py", kinds), "hook")

    def test_entry_problems_reflected_needs_section(self):  # P4
        c = self.ctx()
        k = ".claude/hooks/a.py"
        self.assertEqual(self.m.entry_problems(k, {"status": "reflected", "docs": ["docs/pages/p.json"]}, c),
                         ["docs の docs/pages/p.json の形が docs/pages/<id>.json#<節の id> でない"])
        self.assertEqual(self.m.entry_problems(k, {"status": "reflected", "docs": ["docs/pages/p.json#s9"]}, c),
                         ["docs の docs/pages/p.json#s9 の節が無い"])
        self.assertEqual(self.m.entry_problems(k, {"status": "reflected", "docs": ["docs/pages/p.json#s1"]}, c), [])

    def test_entry_problems_agent_doc_rejects_self_and_uses_skill_dir_name(self):  # P5
        k = ".claude/hooks/a.py"
        self.assertEqual(self.m.entry_problems(k, {"status": "agent-doc", "docs": [k], "reason": "r"}, self.ctx()),
                         ["docs/ の外の文書が無い", "docs にキー自身がある"])
        sk = ".claude/skills/foo/SKILL.md"
        c = self.ctx(extra_tree=[sk], texts={".claude/notes2.md": "SKILL.md を読む"})
        self.assertEqual(self.m.entry_problems(sk, {"status": "agent-doc", "docs": [".claude/notes2.md"], "reason": "r"}, c),
                         ["docs の .claude/notes2.md に foo が出ない"])

    def test_entry_problems_unknown_status_stops_further_checks(self):  # P6
        self.assertEqual(self.m.entry_problems(".claude/hooks/a.py", {"status": "done"}, self.ctx()),
                         ["status が reflected・pending・agent-doc・exempt のどれでもない"])

    def test_narrowed_detects_rewritten_include(self):  # P7
        base = self.m.load_coverage(cov())
        files = {".claude/hooks/a.py"}
        narrow = self.m.load_coverage(cov(kinds=[dict(KIND_HOOK, include=[".claude/hooks/x*"]), KIND_SKILL]))
        self.assertEqual(self.m.narrowed(base, narrow, files), ["hook"])
        wide = self.m.load_coverage(cov(kinds=[KIND_HOOK, KIND_SKILL, {"id": "wf", "include": ["workflows/*.py"], "exclude": []}]))
        self.assertEqual(self.m.narrowed(base, wide, files), [])

    def test_entry_problems_verified_shape(self):  # P8
        e = {"status": "pending", "issue": "CR-1",
             "verified": [{"date": "2026/12/18", "commit_scope": ".claude/hooks/a.py", "why": "w"}]}
        self.assertEqual(self.m.entry_problems(".claude/hooks/a.py", e, self.ctx()), ["verified の 0 番目の形が違う"])

    def test_entry_problems_more_than_one_verified(self):  # CR-187 段 C8
        a = ".claude/hooks/a.py"
        v = lambda day: {"date": day, "commit_scope": a, "why": day}
        one, two, three = v("2026-12-18"), v("2026-12-19"), v("2026-12-20")
        cases = [("2 件", [one, two], [MANY_VERIFIED.format(n=2)]),
                 ("3 件", [one, two, three], [MANY_VERIFIED.format(n=3)]),
                 ("1 件の形が違う", [one, dict(two, date="2026/12/19")],
                  [MANY_VERIFIED.format(n=2), "verified の 1 番目の形が違う"])]
        for name, records, want in cases:
            with self.subTest(name):
                e = {"status": "pending", "issue": "CR-1", "verified": records}
                self.assertEqual(self.m.entry_problems(a, e, self.ctx()), want)

    def test_entry_problems_reasons_table(self):  # P9
        a = ".claude/hooks/a.py"
        v = lambda **kw: [dict({"date": "2026-12-18", "commit_scope": a, "why": "w"}, **kw)]
        cases = [
            (a, {"status": "pending", "issue": "CR-1", "x": 1}, ["知らない欄 x"]),
            (a, {"status": "reflected"}, ["docs が無い"]),
            (a, {"status": "reflected", "docs": ["docs/pages/q.json#s1"]}, ["docs の docs/pages/q.json#s1 が実在しない"]),
            (a, {"status": "reflected", "docs": "docs/pages/p.json#s1"}, ["docs が文字列の配列でない", "docs が無い"]),
            (a, {"status": "reflected", "docs": [1]}, ["docs が文字列の配列でない", "docs が無い"]),
            (a, {"status": "pending"}, ["docs も issue も無い"]),
            (a, {"status": "pending", "docs": ["docs/p.html"]}, ["docs の docs/p.html の形が docs/pages/<id>.json でない"]),
            (a, {"status": "pending", "issue": "#5"}, ["issue の形が CR-<番号> か issue/<名前>.md でない"]),
            (a, {"status": "pending", "issue": 5}, ["issue が文字列でない", "docs も issue も無い"]),
            (a, {"status": "agent-doc", "docs": ["docs/pages/p.json"], "reason": "r"}, ["docs/ の外の文書が無い"]),
            (a, {"status": "agent-doc", "docs": [".claude/hooks/nope.md"], "reason": "r"}, ["docs の .claude/hooks/nope.md が実在しない"]),
            (a, {"status": "agent-doc", "docs": [".claude/notes.md"]}, ["reason が空"]),
            (a, {"status": "exempt", "reason": 5}, ["reason が文字列でない", "reason が空"]),
            (a, {"status": "exempt", "reason": " "}, ["reason が空"]),
            (a, {"status": 5}, ["status が reflected・pending・agent-doc・exempt のどれでもない"]),
            (a, {"status": "pending", "issue": "CR-1", "verified": {}}, ["verified が配列でない"]),
            (a, {"status": "pending", "issue": "CR-1", "verified": v(commit_scope=".claude/hooks/b.py")}, ["verified の 0 番目の形が違う"]),
            (a, {"status": "pending", "issue": "CR-1", "verified": v(why="")}, ["verified の 0 番目の形が違う"]),
            (a, {"status": "pending", "issue": "CR-1", "verified": v(x=1)}, ["verified の 0 番目の形が違う"]),
            (a, {"status": "pending", "issue": "CR-1", "verified": v(commit_scope=5)}, ["verified の 0 番目の形が違う"]),
            ("README.md", {"status": 5, "issue": "CR-1"},
             ["status が reflected・pending・agent-doc・exempt のどれでもない", "対象の種類（kinds）の外のパス"]),
            (a, {"status": "agent-doc", "docs": ["C:/x/README.md"], "reason": "r"}, ["docs の C:/x/README.md が実在しない"]),
            (a, {"status": "pending", "issue": "CR-1", "verified": v()}, []),
        ]
        for key, e, want in cases:
            with self.subTest(key=key, e=e):
                self.assertEqual(self.m.entry_problems(key, e, self.ctx()), want)


class CovRepoMixin:
    def make_repo(self, config=CONFIG_COV, table=COVERAGE, commit=True):
        self.top = Path(tempfile.mkdtemp())
        self.r = Repo(self.top, config=config)
        self.r.write("README.md", "# r\n")
        self.r.write("docs/pages/p.json", json.dumps({"sections": [{"id": "s1"}]}) + "\n")
        self.r.write(".claude/hooks/a.py", "print(1)\n")
        self.r.write(".claude/notes.md", "a.py を使う\n")
        if table is not None:
            self.r.write(COV_REL, cov_text(table))
        if commit:
            self.r.commit("base")

    def tearDown(self):
        shutil.rmtree(self.top, ignore_errors=True)

    def set_table(self, table, stage=True):
        self.r.write(COV_REL, cov_text(table) if not isinstance(table, str) else table)
        if stage:
            self.r.add(COV_REL)

    def set_config(self, config):
        self.r.write(".claude/doc-audience.json", json.dumps(config, ensure_ascii=False, indent=2))
        self.r.add(".claude/doc-audience.json")

    def lines(self, *args, env=None):
        code, out, _ = self.r.check(*args, env=env)
        return code, out.splitlines()

    def entries(self, **upd):
        e = json.loads(json.dumps(COVERAGE["entries"]))
        for k, v in upd.items():
            e[k.replace("__", "/").replace("_DOT_", ".")] = v
        return e


@unittest.skipUnless(GIT, "git が無い")
class TestCoverageStaged(CovRepoMixin, unittest.TestCase):
    def setUp(self):
        self.make_repo()

    def with_entries(self, entries):
        return cov(entries=entries)

    def test_new_hook_not_in_table_is_h5(self):  # C1
        self.r.write(".claude/hooks/b.py", "b\n"); self.r.add()
        self.assertEqual(self.lines("--staged"), (1, [H5.format(p=".claude/hooks/b.py"), summary(1, u=1)]))

    def test_new_hook_registered_pending_passes(self):  # C2
        self.r.write(".claude/hooks/b.py", "b\n")
        e = self.entries(); e[".claude/hooks/b.py"] = {"status": "pending", "issue": "CR-2"}
        self.set_table(self.with_entries(e)); self.r.add()
        self.assertEqual(self.lines("--staged"), (0, [summary(0)]))

    def test_new_test_file_is_not_a_kind(self):  # C3
        self.r.write(".claude/hooks/test_b.py", "b\n"); self.r.add()
        self.assertEqual(self.lines("--staged"), (0, [summary(0)]))

    def test_staged_h5b_reports_only_changed_entries(self):  # C4b
        self.r.write(".claude/hooks/x.py", "x\n")
        e = self.entries(); e[".claude/hooks/x.py"] = {"status": "exempt"}
        self.set_table(self.with_entries(e)); self.r.commit("broken x")
        e[".claude/hooks/a.py"] = {"status": "exempt"}
        self.set_table(self.with_entries(e))
        self.assertEqual(self.lines("--staged"), (1, [H5B.format(p=".claude/hooks/a.py", r="reason が空"), summary(1)]))

    def test_reflected_with_missing_section_is_h5b(self):  # C4
        e = self.entries(); e[".claude/hooks/a.py"] = {"status": "reflected", "docs": ["docs/pages/p.json#s9"]}
        self.set_table(self.with_entries(e))
        self.assertEqual(self.lines("--staged"),
                         (1, [H5B.format(p=".claude/hooks/a.py", r="docs の docs/pages/p.json#s9 の節が無い"), summary(1)]))

    def test_removing_entry_of_existing_file_is_h5(self):  # C5
        self.set_table(self.with_entries({}))
        self.assertEqual(self.lines("--staged"), (1, [H5.format(p=".claude/hooks/a.py"), summary(1, u=1)]))

    def test_entry_outside_kinds_is_h5b(self):  # C6
        e = self.entries(); e["README.md"] = {"status": "pending", "issue": "CR-1"}
        self.set_table(self.with_entries(e))
        self.assertEqual(self.lines("--staged"),
                         (1, [H5B.format(p="README.md", r="対象の種類（kinds）の外のパス"), summary(1)]))

    def test_deleting_impl_but_keeping_entry_is_h5b(self):  # C7
        self.r.rm(".claude/hooks/a.py")
        self.assertEqual(self.lines("--staged"), (1, [H5B.format(p=".claude/hooks/a.py", r="実在しないパス"), summary(1)]))

    def test_deleting_page_referenced_by_entry_is_h3(self):  # C7b
        e = self.entries(); e[".claude/hooks/a.py"] = {"status": "reflected", "docs": ["docs/pages/p.json#s1"]}
        self.set_table(self.with_entries(e)); self.r.commit("reflected")
        self.r.rm("docs/pages/p.json")
        self.assertEqual(self.lines("--staged"), (1, [
            H3.format(g=f"{COV_REL}#entries..claude/hooks/a.py.docs[0]", p="docs/pages/p.json"), summary(1)]))

    def test_existing_bad_entry_does_not_block_unrelated_commit(self):  # C8
        self.r.write(".claude/hooks/x.py", "x\n")
        e = self.entries(); e[".claude/hooks/x.py"] = {"status": "exempt"}
        self.set_table(self.with_entries(e)); self.r.commit("broken x")
        self.r.write("README.md", "# r2\n"); self.r.add()
        self.assertEqual(self.lines("--staged"), (0, [summary(0)]))

    def test_missing_table_is_h5c_and_h1_still_runs(self):  # C9
        self.r.rm(COV_REL); self.r.write("docs/x.md", "x\n"); self.r.add()
        self.assertEqual(self.lines("--staged"), (1, [H1X, H5C.format(k=COV_REL, r="無い"), summary(2)]))

    def test_conflict_markers_in_table_is_h5c_and_h1_still_runs(self):  # C10
        self.set_table("<<<<<<< ours\n{}\n=======\n{}\n>>>>>>> theirs\n"); self.r.write("docs/x.md", "x\n"); self.r.add()
        self.assertEqual(self.lines("--staged"), (1, [H1X, H5C.format(k=COV_REL, r="JSON として読めない"), summary(2)]))

    def test_wrong_schema_is_h5c_and_h1_still_runs(self):  # C11
        self.set_table(cov(schema="x")); self.r.write("docs/x.md", "x\n"); self.r.add()
        self.assertEqual(self.lines("--staged"),
                         (1, [H1X, H5C.format(k=COV_REL, r="schema が doc-coverage/v1 でない"), summary(2)]))

    def test_entry_type_error_is_violation_not_exit3(self):  # C11b
        e = self.entries(); e[".claude/hooks/a.py"] = {"status": "exempt", "reason": 5}
        self.set_table(self.with_entries(e))
        self.assertEqual(self.lines("--staged"), (1, [
            H5B.format(p=".claude/hooks/a.py", r="reason が文字列でない"),
            H5B.format(p=".claude/hooks/a.py", r="reason が空"), summary(2)]))

    def test_unexpected_exception_in_coverage_is_h5c(self):  # C11c
        self.r.write("docs/x.md", "x\n"); self.r.add()
        self.assertEqual(self.lines("--staged", env={"DOC_HYGIENE_TEST_RAISE": "coverage"}), (1, [
            H1X, H5C_EXC.format(k=COV_REL, e="RuntimeError"), summary(2)]))

    def test_git_failure_in_coverage_is_h5c(self):  # C11e
        self.assertEqual(self.lines("--staged", env={"DOC_HYGIENE_TEST_RAISE": "coverage-git"}), (1, [
            H5C_EXC.format(k=COV_REL, e="InputError"), summary(1)]))

    def test_key_outside_repo_is_h5c(self):  # C11d
        self.set_config(dict(CONFIG_COV, coverage_config="../x.json"))
        self.assertEqual(self.lines("--staged"), (1, [
            H5E_AUD.format(r="coverage_config の値を変えた"),
            H5C.format(k="coverage_config", r="coverage_config がリポジトリ相対でない"), summary(2)]))

    def test_non_string_key_value_is_h5c(self):  # C12
        self.set_config(dict(CONFIG_COV, coverage_config=1))
        self.assertEqual(self.lines("--staged"), (1, [
            H5E_AUD.format(r="coverage_config の値を変えた"),
            H5C.format(k="coverage_config", r="coverage_config が文字列でない"), summary(2)]))

    def test_removing_key_is_h5e(self):  # C13
        self.set_config(CONFIG)
        self.assertEqual(self.lines("--staged"),
                         (1, [H5E_AUD.format(r="coverage_config を消した"), summary(1, key=False)]))

    def test_deleting_doc_audience_is_h5e(self):  # C14
        self.r.rm(".claude/doc-audience.json")
        self.assertEqual(self.lines("--staged"), (1, [H5E_AUD.format(r="消した"), summary(1)]))

    def test_unstaging_doc_audience_is_h5e(self):  # C14b
        git(self.r.root, "rm", "-q", "--cached", "--", ".claude/doc-audience.json")
        self.assertEqual(self.lines("--staged"), (1, [H5E_AUD.format(r="消した"), summary(1)]))

    def test_changing_key_value_is_h5e(self):  # C15
        self.r.write(".claude/other.json", cov_text(COVERAGE)); self.r.add()
        self.set_config(dict(CONFIG_COV, coverage_config=".claude/other.json"))
        self.assertEqual(self.lines("--staged"), (1, [H5E_AUD.format(r="coverage_config の値を変えた"), summary(1)]))

    def test_narrowing_exclude_is_h5e(self):  # C16
        self.set_table(cov(kinds=[dict(KIND_HOOK, exclude=KIND_HOOK["exclude"] + [".claude/hooks/a*"]), KIND_SKILL]))
        self.assertEqual(self.lines("--staged"), (1, [H5E_NARROW.format(k="hook"), summary(1)]))

    def test_new_file_excluded_in_same_change_is_h5e(self):  # C16b
        self.r.write(".claude/hooks/b.py", "b\n")
        self.set_table(cov(kinds=[dict(KIND_HOOK, exclude=KIND_HOOK["exclude"] + [".claude/hooks/b*"]), KIND_SKILL])); self.r.add()
        self.assertEqual(self.lines("--staged"), (1, [H5E_NARROW.format(k="hook"), summary(1)]))

    def test_removing_kind_is_h5e(self):  # C16c
        self.set_table(cov(kinds=[KIND_HOOK]))
        self.assertEqual(self.lines("--staged"), (1, [H5E_NARROW.format(k="skill"), summary(1)]))

    def test_widening_kinds_passes(self):  # C17
        self.set_table(cov(kinds=[KIND_HOOK, KIND_SKILL, {"id": "wf", "include": ["workflows/*.py"], "exclude": []}]))
        self.assertEqual(self.lines("--staged"), (0, [summary(0)]))

    def test_json_strings_in_output_are_sanitized(self):  # S1
        self.set_table(cov(kinds=[KIND_HOOK, KIND_SKILL, {"id": "w\u0007", "include": ["workflows/*.py"], "exclude": []}]))
        self.r.commit("odd id")
        self.set_table(cov())
        self.assertEqual(self.lines("--staged"), (1, [H5E_NARROW.format(k="w\\u0007"), summary(1)]))


@unittest.skipUnless(GIT, "git が無い")
class TestCoverageFirstAndOther(CovRepoMixin, unittest.TestCase):
    def test_first_commit_with_key_checks_all_entries(self):  # C18
        self.make_repo(config=CONFIG, table=None)
        e = {".claude/hooks/a.py": {"status": "exempt"}}
        self.set_table(cov(entries=e)); self.set_config(CONFIG_COV)
        self.assertEqual(self.lines("--staged"), (1, [H5B.format(p=".claude/hooks/a.py", r="reason が空"), summary(1)]))

    def test_all_counts_unregistered(self):  # A5
        self.make_repo()
        self.r.write(".claude/hooks/b.py", "b\n"); self.r.write(".claude/hooks/c.py", "c\n"); self.r.commit()
        self.assertEqual(self.lines("--all"), (1, [H5.format(p=".claude/hooks/b.py"), H5.format(p=".claude/hooks/c.py"), summary(2, u=2)]))

    def test_all_checks_every_entry_shape(self):  # A6
        self.make_repo()
        self.r.write(".claude/hooks/x.py", "x\n")
        e = json.loads(json.dumps(COVERAGE["entries"])); e[".claude/hooks/x.py"] = {"status": "exempt"}
        self.set_table(cov(entries=e)); self.r.commit()
        self.assertEqual(self.lines("--all"), (1, [H5B.format(p=".claude/hooks/x.py", r="reason が空"), summary(1)]))

    def test_all_missing_table_is_h5c_and_h1_still_runs(self):  # A7
        self.make_repo()
        self.r.rm(COV_REL); self.r.write("docs/x.md", "x\n"); self.r.commit()
        self.assertEqual(self.lines("--all"), (1, [H1X, H5C.format(k=COV_REL, r="無い"), summary(2)]))

    def test_worktree_reads_table_from_worktree(self):  # W3
        self.make_repo()
        self.set_table(cov(entries={}), stage=False)
        self.assertEqual(self.lines("--staged"), (0, [summary(0)]))
        self.assertEqual(self.lines("--worktree"), (1, [H5.format(p=".claude/hooks/a.py"), summary(1, u=1)]))

    def test_missing_doc_audience_in_worktree_with_key_in_head_is_h5e(self):  # M1
        self.make_repo()
        os.remove(self.r.root / ".claude" / "doc-audience.json")
        self.assertEqual(self.lines("--worktree"), (1, [H5E_AUD.format(r="消した"), summary(1)]))

    def test_broken_doc_audience_in_worktree_with_key_in_head_is_h5e(self):  # M2
        self.make_repo()
        (self.r.root / ".claude" / "doc-audience.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(self.lines("--worktree"), (1, [H5E_AUD.format(r="読めない"), summary(1)]))

    def test_broken_doc_audience_without_key_in_head_stays_exit2(self):  # M3
        self.make_repo(config=CONFIG, table=None)
        (self.r.root / ".claude" / "doc-audience.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(self.r.check("--worktree")[0], 2)
        self.r.add(".claude/doc-audience.json")
        self.assertEqual(self.r.check("--staged")[0], 2)

    def stage_readme(self):
        self.r.write("README.md", "# r\nmore\n"); self.r.add("README.md")

    def test_staged_ignores_worktree_only_config_damage(self):  # M8
        self.make_repo()
        self.stage_readme()
        aud = self.r.root / ".claude" / "doc-audience.json"
        for label, damage in (("消す", lambda: os.remove(aud)), ("壊す", lambda: aud.write_text("{", encoding="utf-8"))):
            with self.subTest(label):
                damage()
                self.assertEqual(self.lines("--staged"), (0, [summary(0)]))

    def test_staged_and_all_ignore_worktree_only_valid_rules(self):  # M8b（作業ツリーだけにある、正しいが中身の違う設定）
        self.make_repo()
        self.r.write("workflows/README.md", "# w\n"); self.r.commit("wf")
        self.r.write("workflows/README.md", "# w\nmore\n"); self.r.add("workflows/README.md")
        self.r.write("workflows/new/README.md", "# n\n"); self.r.add("workflows/new/README.md")
        strict = dict(CONFIG_COV, rules=[x for x in CONFIG_COV["rules"] if x["glob"] != "workflows/**"])
        loose = dict(CONFIG_COV, rules=CONFIG_COV["rules"] + [{"glob": "**", "audience": "exempt", "formats": None, "reason": "x"}])
        aud = self.r.root / ".claude" / "doc-audience.json"
        aud.write_text(json.dumps(strict), encoding="utf-8")
        for mode in ("--staged", "--all"):
            with self.subTest("厳しくする " + mode):
                code, lines = self.lines(mode)
                self.assertEqual((code, [x for x in lines if x.startswith("VIOLATION ")]), (0, []))
        self.r.write("notes.html", "<p>n</p>\n"); self.r.add("notes.html")
        aud.write_text(json.dumps(loose), encoding="utf-8")
        for mode in ("--staged", "--all"):
            with self.subTest("緩める " + mode):
                code, lines = self.lines(mode)
                self.assertEqual((code, [x for x in lines if x.startswith("VIOLATION ")]),
                                 (1, ["VIOLATION H-1 notes.html: 分類の外（doc-audience.json の rules）"]))

    def test_staged_config_damage_is_denied(self):  # M9
        self.make_repo()
        git(self.r.root, "rm", "-q", "--cached", "--", ".claude/doc-audience.json")
        with self.subTest("消す"):
            self.assertEqual(self.lines("--staged"), (1, [H5E_AUD.format(r="消した"), summary(1)]))
        self.r.write(".claude/doc-audience.json", "{"); self.r.add(".claude/doc-audience.json")
        with self.subTest("壊す"):
            self.assertEqual(self.lines("--staged"), (1, [H5E_AUD.format(r="読めない"), summary(1)]))

    def test_all_table_without_key_is_h5e(self):  # M10
        why = H5E_AUD.format(r="対応表があるのに coverage_config が無い")
        self.make_repo(config=CONFIG)
        with self.subTest("鍵だけ無い"):
            code, lines = self.lines("--all")
            self.assertEqual((code, [x for x in lines if x.startswith("VIOLATION ")]), (1, [why]))
        with self.subTest("--staged は今までどおり"):
            self.assertEqual(self.lines("--staged"), (0, [summary(0, key=False)]))
        self.tearDown(); self.make_repo(config=None)
        with self.subTest("設定が無い"):
            self.assertEqual(self.lines("--all"), (1, [why, summary(1)]))
        self.tearDown(); self.make_repo(config=None, table=None)
        with self.subTest("設定も表も無い"):
            self.assertEqual(self.lines("--all"), (0, []))

    def test_config_option_never_judges_h5e(self):  # M11
        self.make_repo()
        aud = self.r.root / ".claude" / "doc-audience.json"  # 基準の木では鍵を持つパス
        os.remove(aud)
        for mode in ("--staged", "--worktree", "--all"):
            with self.subTest("無い " + mode):
                self.assertEqual(self.r.check(mode, "--config", str(aud))[:2], (0, ""))
        aud.write_text("{", encoding="utf-8")
        for mode in ("--staged", "--worktree", "--all"):
            with self.subTest("読めない " + mode):
                self.assertEqual(self.r.check(mode, "--config", str(aud))[:2], (2, ""))

    def test_uncommitted_config_is_read_from_worktree(self):  # M12
        self.make_repo(config=None, table=None)
        self.r.write(".claude/doc-audience.json", json.dumps(CONFIG))
        self.r.write("docs/x.md", "x\n"); self.r.add("docs/x.md")
        with self.subTest("H-1"):
            self.assertEqual(self.lines("--staged"), (1, [H1X, summary(1, key=False)]))
        git(self.r.root, "rm", "-q", "-f", "--", "docs/x.md")
        self.r.write(".claude/doc-audience.json", json.dumps(CONFIG_COV)); self.stage_readme()
        self.assertEqual(self.lines("--staged"), (0, [summary(0, key=False)]))

    def test_escaped_key_name_is_h5c(self):  # M13
        self.make_repo()
        text = json.dumps(CONFIG_COV, ensure_ascii=False, indent=2)
        self.r.write(".claude/doc-audience.json", text.replace('"coverage_config"', '"coverage\\u005fconfig"'))
        self.r.add(".claude/doc-audience.json")
        self.assertEqual(self.lines("--staged"), (1, [
            H5C.format(k="coverage_config", r="鍵の名前を素の文字で書いていない"), summary(1)]))

    def test_missing_config_outside_git_is_exit0(self):  # M5
        self.top = Path(tempfile.mkdtemp())
        self.r = Repo(self.top, config=None, init=False)
        for mode in ("--staged", "--worktree", "--all"):
            with self.subTest(mode):
                self.assertEqual(self.r.check(mode), (0, "", ""))

    def test_base_unverifiable_is_exit2(self):  # M7
        self.make_repo(config=None, table=None)
        m, out, err = load_module(), io.StringIO(), io.StringIO()
        with mock.patch.object(m.GitView, "has_rev", side_effect=RuntimeError("x")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = m.main(["check", "--staged", "--root", str(self.r.root)])
        self.assertEqual((code, out.getvalue()), (2, ""))
        self.assertIn("基準の木の doc-audience.json を確かめられない（RuntimeError）", err.getvalue())

    def test_read_many_handles_space_in_missing_path(self):  # GV2
        self.make_repo()
        got = load_module().GitView(str(self.r.root)).read_many(["docs/pages/a b.json", "README.md"], "cached")
        self.assertEqual(got, {"docs/pages/a b.json": None, "README.md": "# r\n"})

    def test_coverage_reads_docs_in_one_batch(self):  # GV3
        self.make_repo()
        e = json.loads(json.dumps(COVERAGE["entries"]))
        self.r.write("docs/pages/q.json", json.dumps({"sections": [{"id": "s1"}]}) + "\n")
        for i in range(5):
            self.r.write(f".claude/hooks/h{i}.py", "x\n")
            e[f".claude/hooks/h{i}.py"] = {"status": "reflected", "docs": [f"docs/pages/{'pq'[i % 2]}.json#s1"]}
        self.set_table(cov(entries=e)); self.r.add()
        m = load_module()
        many, one = [], []
        rm, rd = m.GitView.read_many, m.GitView.read
        with mock.patch.object(m.GitView, "read_many", lambda s, ps, w: many.append(list(ps)) or rm(s, ps, w)), \
                mock.patch.object(m.GitView, "read", lambda s, p, w: one.append(p) or rd(s, p, w)), \
                contextlib.redirect_stdout(io.StringIO()):
            code = m.main(["check", "--staged", "--root", str(self.r.root)])
        self.assertEqual((code, len(many), [p for p in one if p.startswith("docs/pages/")]), (0, 1, []))

    def test_read_many_reads_index_and_rev_in_one_call(self):  # GV1
        self.make_repo()
        m = load_module()
        gv = m.GitView(str(self.r.root))
        self.r.write("README.md", "# new\n"); self.r.add("README.md")
        got = gv.read_many(["README.md", ".claude/notes.md", "nope.md"], "cached")
        self.assertEqual(got, {"README.md": "# new\n", ".claude/notes.md": "a.py を使う\n", "nope.md": None})
        self.assertEqual(gv.read_many(["README.md"], "HEAD"), {"README.md": "# r\n"})

    def test_real_doc_audience_has_coverage_key_and_loadable_table(self):  # R1
        m = load_module()
        root = HERE.parent.parent
        aud = json.loads((root / ".claude" / "doc-audience.json").read_text(encoding="utf-8"))
        self.assertEqual(aud.get("coverage_config"), COV_REL)
        table = json.loads((root / aud["coverage_config"]).read_text(encoding="utf-8"))
        self.assertIsInstance(m.load_coverage(table), dict)
        self.assertIn(["kinds"], [e.get("json_fields") for e in aud["reference_exclude"] if e.get("glob") == COV_REL])

    def tearDown(self):
        if hasattr(self, "top"):
            shutil.rmtree(self.top, ignore_errors=True)


# ---------------------------------------------------------------- 反映先の直し忘れ（CR-187 段 B の B2。設計 .tmp/work/CR-187/ja/b2-design.md の 4 節）
A, SKILL = ".claude/hooks/a.py", ".claude/skills/k/SKILL.md"
P, Q, S_PAGE = "docs/pages/p.json", "docs/pages/q.json", "docs/pages/s.json"
H6D = "REPORT H-6d {p}: reflected から {s} へ"
VERIFIED = {"date": "2026-12-18", "commit_scope": A, "why": "出力は変わらないので docs は直さない"}


def h6(key, pages, write=None):
    return (f"VIOLATION H-6 {key}: 反映先 {pages} を直していない"
            f"（直すか、doc-coverage.json の {write or key} の verified を、前の記録と違う新しい確かめの記録 1 件に置き換える）")


def body(tag, n=20):
    return "".join(f"{tag} の {i} 行目\n" for i in range(n))


def page_text(*sections, note=""):
    return json.dumps({"sections": [{"id": s} for s in sections], "lead": "説明の本文。" * 40 + note}, ensure_ascii=False) + "\n"


def progress(text, type="note", before=""):
    """進み具合の欄（CR-187 の B5a の設計 2 節の形）。"""
    return {"type": type, "html": f"{before}<strong><code>CR-1</code>（題名と <code>B5</code>）の進み具合</strong>　状態: 進行中　日付: 2026-12-19。済んだこと: {text}。"}


class TestStalePure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_module()

    def test_rows_changed_table(self):  # P20
        x = ".claude/skills/k/scripts/x.py"
        cases = [
            ("SKILL.md が表に無い", {".claude/skills/_shared/x.json"}, set(), {A}, set()),
            ("script のキーが無い", {x}, set(), {SKILL}, set()),
            ("script のキーがある", {x}, set(), {SKILL, x}, {x}),
            ("references は代表の行", {".claude/skills/k/references/r.md"}, set(), {SKILL, A}, {SKILL}),
            ("SKILL.md が消えた", {SKILL, ".claude/skills/k/references/r.md"}, {SKILL}, {SKILL}, set()),
            ("消えた実装", {A}, {A}, {A}, set()),
            ("変わった実装", {A, "README.md"}, set(), {A, SKILL}, {A}),
        ]
        for name, changed, gone, keys, want in cases:
            with self.subTest(name):
                self.assertEqual(self.m.rows_changed(changed, gone, keys), want)

    def test_new_verified_table(self):  # P21
        v, v2 = VERIFIED, dict(VERIFIED, why="別の理由")
        cases = [
            ("項目が無い", None, {}, False),
            ("verified が無い", {}, {}, False),
            ("配列でない", {"verified": {}}, {}, False),
            ("新しい", {"verified": [v]}, {}, True),
            ("元の項目が無い", {"verified": [v]}, None, True),
            ("前と同じ", {"verified": [v]}, {"verified": [v]}, False),
            ("日付だけ違う", {"verified": [dict(v, date="2026-12-19")]}, {"verified": [v]}, True),
            ("commit_scope だけ違う", {"verified": [v]}, {"verified": [dict(v, commit_scope="x")]}, False),
            ("commit_scope がキーと違う", {"verified": [dict(v, commit_scope="x")]}, {}, False),
            ("前の項目が文字列", {"verified": [v]}, {"verified": ["x"]}, True),
            ("前の verified が object", {"verified": [v]}, {"verified": {"x": 1}}, True),
            ("前の date と why が配列", {"verified": [v]}, {"verified": [{"date": [], "why": []}]}, True),
            ("古い物と新しい物", {"verified": [v, v2]}, {"verified": [v]}, True),
            ("新しい物と古い物", {"verified": [v2, v]}, {"verified": [v]}, True),
            ("前の 2 件めと同じ", {"verified": [v2]}, {"verified": [v, v2]}, False),
        ]
        for name, entry, old, want in cases:
            with self.subTest(name):
                self.assertIs(self.m.new_verified(A, entry, old), want)

    def test_pages_of_dedup_keeps_order(self):  # P22
        self.assertEqual(self.m.pages_of({"docs": [Q + "#s1", S_PAGE + "#s1", Q + "#s2"]}), [Q, S_PAGE])


@unittest.skipUnless(GIT, "git が無い")
class TestCoverageStale(CovRepoMixin, unittest.TestCase):
    ENTRIES = {
        A: {"status": "reflected", "docs": [P + "#s1"]},
        SKILL: {"status": "reflected", "docs": [Q + "#s1", S_PAGE + "#s1", Q + "#s2"]},
        ".claude/hooks/c.py": {"status": "pending", "issue": "CR-1"},
        ".claude/hooks/d.py": {"status": "agent-doc", "docs": [".claude/notes.md"], "reason": "内部の部品"},
        ".claude/hooks/e.py": {"status": "exempt", "reason": "説明は要らない"},
    }
    SKILL_PAGES = Q + "、" + S_PAGE

    def setUp(self):
        self.make_repo(table=None)
        self.r.write(P, page_text("s1")); self.r.write(Q, page_text("s1", "s2")); self.r.write(S_PAGE, page_text("s1"))
        for n in "acde":
            self.r.write(f".claude/hooks/{n}.py", body(n))
        self.r.write(SKILL, body("skill")); self.r.write(".claude/skills/k/references/r.md", body("ref"))
        self.r.write(".claude/skills/k/scripts/x.py", body("script"))
        self.r.write(".claude/notes.md", "d.py を使う\n")
        self.set_table(self.table()); self.r.commit("fixture")

    def table(self, drop=(), **upd):
        e = json.loads(json.dumps(self.ENTRIES))
        for k in drop:
            del e[k]
        e.update(upd.get("entries", {}))
        return cov(entries=e)

    def entry_a(self, **upd):
        return {A: dict(self.ENTRIES[A], **upd)}

    def edit(self, *rels):
        for rel in rels:
            p = self.r.root / rel
            p.write_text(p.read_text(encoding="utf-8") + ("x\n" if not rel.endswith(".json") else "\n"), encoding="utf-8", newline="\n")
            self.r.add(rel)

    def base_verified(self):
        self.set_table(self.table(entries=self.entry_a(verified=[VERIFIED]))); self.r.commit("verified")

    def expect(self, *rows, mode=("--staged",), r=0):
        v = sum(1 for x in rows if x.startswith("VIOLATION"))
        self.assertEqual(self.lines(*mode), (1 if v else 0, [*rows, summary(v, r=r)]))

    def status_line(self):
        return git(self.r.root, "diff", "--cached", "--name-status", "-M", "-C", "HEAD")

    def test_h6_impl_only_is_stopped(self):  # S01
        self.edit(A); self.expect(h6(A, P))

    def test_h6_page_changed_passes(self):  # S02
        self.edit(A, P); self.expect()

    def test_h6_one_of_two_pages_is_enough(self):  # S03
        self.edit(SKILL, S_PAGE); self.expect()

    def test_h6_message_lists_pages_once_in_order(self):  # S04
        self.edit(SKILL); self.expect(h6(SKILL, self.SKILL_PAGES))

    def test_h6_new_verified_passes(self):  # S05
        self.edit(A); self.set_table(self.table(entries=self.entry_a(verified=[VERIFIED]))); self.expect()

    def test_h6_old_verified_does_not_count(self):  # S06
        self.base_verified(); self.edit(A); self.expect(h6(A, P))

    def test_h6_replaced_verified_passes(self):  # S07
        self.base_verified(); self.edit(A)
        self.set_table(self.table(entries=self.entry_a(verified=[dict(VERIFIED, why="別の理由")]))); self.expect()

    def test_h5b_second_verified_is_stopped(self):  # CR-187 段 C8
        self.base_verified(); self.edit(A)
        self.set_table(self.table(entries=self.entry_a(verified=[VERIFIED, dict(VERIFIED, date="2026-12-20", why="別の理由")])))
        for mode in ("--staged", "--worktree"):
            with self.subTest(mode):
                self.expect(H5B.format(p=A, r=MANY_VERIFIED.format(n=2)), mode=(mode,))

    def test_h5b_untouched_entry_with_two_verified(self):  # CR-187 段 C8
        two = self.entry_a(verified=[VERIFIED, dict(VERIFIED, date="2026-12-20", why="別の理由")])
        self.set_table(self.table(entries=two)); self.r.commit("two")
        self.set_table(self.table(entries=dict(two, **{".claude/hooks/c.py": {"status": "pending", "issue": "CR-2"}})))
        self.expect()
        self.expect(H5B.format(p=A, r=MANY_VERIFIED.format(n=2)), mode=("--all",))

    def test_h6_malformed_verified_does_not_count(self):  # S08
        self.edit(A); self.set_table(self.table(entries=self.entry_a(verified=[dict(VERIFIED, date="2026/12/18")])))
        self.expect(H5B.format(p=A, r="verified の 0 番目の形が違う"), h6(A, P))

    def test_h6_demotion_in_same_change_is_stopped(self):  # S09
        self.edit(A); self.set_table(self.table(entries={A: {"status": "pending", "issue": "CR-1"}}))
        with self.subTest("docs なし"):
            self.expect(h6(A, P))
        self.edit(Q); self.set_table(self.table(entries={A: {"status": "pending", "docs": [Q]}}))
        with self.subTest("変わった page を予定に書く"):
            self.expect(h6(A, P))

    def test_h6d_unknown_status_is_only_h5b(self):  # S10b
        self.set_table(self.table(entries={A: {"status": "done"}}))
        self.expect(H5B.format(p=A, r="status が reflected・pending・agent-doc・exempt のどれでもない"))

    def test_h6d_demotion_without_impl_change_is_report(self):  # S10
        self.set_table(self.table(entries={A: {"status": "pending", "issue": "CR-1"}}))
        self.expect(H6D.format(p=A, s="pending"), r=1)

    def test_h6d_with_page_change_is_report(self):  # S11
        with self.subTest("同じキー"):
            self.edit(A, P); self.set_table(self.table(entries={A: {"status": "pending", "issue": "CR-1"}}))
            self.expect(H6D.format(p=A, s="pending"), r=1)
        git(self.r.root, "reset", "-q", "--hard")
        with self.subTest("改名"):
            self.r.mv(A, ".claude/hooks/a2.py"); self.edit(P)
            self.set_table(self.table(drop=[A], entries={".claude/hooks/a2.py": {"status": "pending", "issue": "CR-1"}}))
            self.expect(H6D.format(p=".claude/hooks/a2.py", s="pending"), r=1)

    def test_h6_skill_reference_counts_as_skill(self):  # S12
        self.edit(".claude/skills/k/references/r.md"); self.expect(h6(SKILL, self.SKILL_PAGES))

    def test_h6_skill_reference_added_or_deleted_counts(self):  # S13
        with self.subTest("足す"):
            self.r.write(".claude/skills/k/references/n.md", body("new")); self.r.add()
            self.expect(h6(SKILL, self.SKILL_PAGES))
        git(self.r.root, "reset", "-q", "--hard")
        with self.subTest("消す"):
            self.r.rm(".claude/skills/k/references/r.md"); self.expect(h6(SKILL, self.SKILL_PAGES))

    def test_h6_skill_script_does_not_count_as_skill(self):  # S14
        self.edit(".claude/skills/k/scripts/x.py"); self.expect()

    def test_h6_other_status_is_not_checked(self):  # S15
        for n in "cde":
            git(self.r.root, "reset", "-q", "--hard")
            with self.subTest(n):
                self.edit(f".claude/hooks/{n}.py"); self.expect()

    def test_h6_rename_writes_verified_on_new_key(self):  # S16
        new = ".claude/hooks/a2.py"
        self.r.mv(A, new); self.set_table(self.table(drop=[A], entries={new: self.ENTRIES[A]}))
        with self.subTest("記録なし"):
            self.expect(h6(A, P, new))
        self.set_table(self.table(drop=[A], entries={new: dict(self.ENTRIES[A], verified=[dict(VERIFIED, commit_scope=new)])}))
        with self.subTest("新しいキーに記録"):
            self.expect()

    def test_h6_rename_with_rescoped_old_verified_is_stopped(self):  # S16b
        new = ".claude/hooks/a2.py"
        self.base_verified(); self.r.mv(A, new)
        self.set_table(self.table(drop=[A], entries={new: dict(self.ENTRIES[A], verified=[dict(VERIFIED, commit_scope=new)])}))
        self.expect(h6(A, P, new))

    def test_h6_deleted_impl_is_not_h6(self):  # S17
        self.r.rm(A); self.set_table(self.table(drop=[A])); self.expect()

    def test_h6_move_out_of_kinds_is_not_h6(self):  # S17b
        for name, new in (("対象の外へ", ".claude/tools/a.py"), ("似た試験を足す", ".claude/hooks/test_a.py")):
            git(self.r.root, "reset", "-q", "--hard")
            with self.subTest(name):
                (self.r.root / new).parent.mkdir(exist_ok=True)
                self.r.mv(A, new); self.set_table(self.table(drop=[A]))
                self.assertIn(f"R100\t{A}\t{new}", self.status_line())
                self.expect()

    def test_h6_move_into_widened_kind_is_checked(self):  # S17c
        new, kinds = ".claude/tools/a.py", [KIND_HOOK, KIND_SKILL, {"id": "tool", "include": [".claude/tools/*"], "exclude": []}]
        (self.r.root / new).parent.mkdir()
        self.r.mv(A, new); self.set_table(dict(self.table(drop=[A], entries={new: self.ENTRIES[A]}), kinds=kinds))
        self.expect(h6(A, P, new))

    def test_h6_deleted_skill_is_not_h6(self):  # S18
        self.r.rm(".claude/skills/k"); self.set_table(self.table(drop=[SKILL])); self.expect()

    def test_h6_deleted_page_does_not_count_as_fix(self):  # S19
        rows = [H3.format(g=f"{COV_REL}#entries..claude/hooks/a.py.docs[0]", p=P), h6(A, P)]
        with self.subTest("消す"):
            self.r.rm(P); self.edit(A); self.expect(*rows)
        git(self.r.root, "reset", "-q", "--hard")
        with self.subTest("表を直さずに改名"):
            self.r.mv(P, "docs/pages/p2.json"); self.edit(A); self.expect(*rows)

    def relink(self, page):
        self.set_table(self.table(entries={A: {"status": "reflected", "docs": [page + "#s1"]}}))

    def test_h6_page_rename_with_relinked_table_passes(self):  # S20
        self.r.mv(P, "docs/pages/p2.json"); self.relink("docs/pages/p2.json"); self.edit(A); self.expect()

    def test_h6_explanation_moved_to_new_page_passes(self):  # S20c
        self.r.write("docs/pages/n.json", page_text("s1", note="新しい")); self.r.add()
        with self.subTest("新しい page"):
            self.relink("docs/pages/n.json"); self.edit(A); self.expect()
        git(self.r.root, "reset", "-q", "--hard")
        with self.subTest("付け替えて元の page を直す"):
            self.relink(Q); self.edit(A, P); self.expect()

    def test_h6_worktree_mode(self):  # S21
        self.r.write(A, body("a") + "x\n")
        with self.subTest("実装だけ"):
            self.expect(h6(A, P), mode=("--worktree",)); self.expect()
        self.set_table(self.table(entries=self.entry_a(verified=[VERIFIED])), stage=False)
        with self.subTest("作業ツリーの記録"):
            self.expect(mode=("--worktree",))
        self.set_table(self.table(), stage=False)
        self.r.write(P, page_text("s1", note="直した"))
        with self.subTest("page も直す"):
            self.expect(mode=("--worktree",))

    def test_h6_all_mode_does_not_judge(self):  # S22
        self.edit(A)
        code, out = self.lines("--all")
        self.assertEqual((code, [x for x in out if "H-6" in x]), (0, []))

    def fresh_repo(self, **kw):
        shutil.rmtree(self.top, ignore_errors=True)
        self.make_repo(**kw)

    def test_h6_first_commit_with_table_is_not_judged(self):  # S23
        self.fresh_repo(config=CONFIG, table=None)
        self.set_config(CONFIG_COV); self.set_table(cov(entries={A: self.ENTRIES[A]})); self.edit(A); self.expect()

    def test_h6_unreadable_base_table_is_not_judged(self):  # S23b
        self.fresh_repo(table=None)
        self.set_table("{not json\n"); self.r.commit("broken")
        self.set_table(cov(entries={A: self.ENTRIES[A]})); self.edit(A); self.expect()

    def test_h6_base_range(self):  # S24
        self.edit(A); self.r.commit("impl")
        with self.subTest("実装の直後"):
            self.expect(h6(A, P), mode=("--staged", "--base", "HEAD~1"))
        self.edit(P); self.r.commit("page")
        for base in ("HEAD~2", "HEAD~1"):
            with self.subTest(base):
                self.expect(mode=("--staged", "--base", base))

    def test_h6_other_session_worktree_change_is_ignored(self):  # S25
        self.r.write(A, body("a") + "x\n"); self.edit("README.md"); self.expect()

    def test_h6_copy_is_like_add(self):  # S26
        b = ".claude/hooks/b.py"
        self.r.write(b, body("a")); self.r.add(b)
        self.set_table(self.table(entries={b: {"status": "pending", "issue": "CR-1"}}))
        with self.subTest("元は変えない"):
            self.expect()
        self.edit(A)
        with self.subTest("元も変える"):
            self.assertIn(f"C100\t{A}\t{b}", self.status_line())
            self.expect(h6(A, P))

    def test_h6_mode_only_change_counts(self):  # S27
        git(self.r.root, "update-index", "--chmod=+x", A); self.expect(h6(A, P))

    def test_h6_type_change_counts(self):  # S28
        blob = git(self.r.root, "rev-parse", "HEAD:" + A).strip()
        git(self.r.root, "update-index", "--cacheinfo", f"120000,{blob},{A}")
        self.assertIn("T\t" + A, self.status_line())
        self.expect(h6(A, P))

    def test_h6_lines_are_sorted_and_before_h6d(self):  # S29
        f, g = ".claude/hooks/f.py", ".claude/hooks/g.py"
        self.r.write(f, body("f")); self.r.write(g, body("g"))
        self.set_table(self.table(entries={f: self.ENTRIES[A], g: self.ENTRIES[A]})); self.r.commit("f g")
        self.edit(".claude/skills/k/references/r.md", A)
        self.set_table(self.table(entries={k: {"status": "pending", "issue": "CR-1"} for k in (f, g)}))
        self.expect(h6(A, P), h6(SKILL, self.SKILL_PAGES), H6D.format(p=f, s="pending"), H6D.format(p=g, s="pending"), r=2)

    def test_h6_exception_is_h5c(self):  # S30
        self.edit(A)
        m, out = load_module(), io.StringIO()
        with mock.patch.object(m, "rows_changed", side_effect=RuntimeError("x"), create=True), contextlib.redirect_stdout(out):
            code = m.main(["check", "--staged", "--root", str(self.r.root)])
        self.assertEqual((code, out.getvalue().splitlines()), (1, [H5C_EXC.format(k=COV_REL, e="RuntimeError"), summary(1)]))

    # ---- 進み具合の欄（CR-187 の B5a）----
    def page(self, *blocks, lead="説明の本文。" * 40, sections=None, **rest):
        return json.dumps({"sections": sections if sections is not None else [{"id": "s1", "blocks": list(blocks)}], "lead": lead, **rest},
                          ensure_ascii=False) + "\n"

    def change_page(self, old, new, *want, rel=P, mode=("--staged",)):
        """基準の page を old、この変更の後を new にし、実装も変えて、出る行を見る。"""
        git(self.r.root, "reset", "-q", "--hard")
        self.r.write(P, old); self.r.add(P); self.r.commit("base page")
        self.r.write(P, new); self.r.add(P); self.edit(A)
        self.expect(*want, mode=mode)

    def test_h6_progress_only_is_stopped(self):  # S31
        text, stop = {"type": "p", "html": "本文"}, h6(A, P)
        for name, old, new in (("変える", [text, progress("a")], [text, progress("b")]), ("足す", [text], [text, progress("a")]),
                               ("消す", [text, progress("a")], [text])):
            with self.subTest(name):
                self.change_page(self.page(*old), self.page(*new), stop)

    def test_h6_body_with_progress_passes(self):  # S32
        self.change_page(self.page({"type": "p", "html": "本文"}, progress("a")), self.page({"type": "p", "html": "直した本文"}, progress("b")))

    def test_h6_lookalike_is_body(self):  # S33
        def tab(x):
            return [{"id": "t", "label": "t", "sections": [{"id": "s9", "blocks": [progress(x)]}]}]
        for name, old, new in (
                ("type が p", self.page(progress("a", type="p")), self.page(progress("b", type="p"))),
                ("途中から始まる", self.page(progress("a", before="注意: ")), self.page(progress("b", before="注意: "))),
                ("任意のタブ", self.page(extra_tabs=tab("a")), self.page(extra_tabs=tab("b")))):
            with self.subTest(name):
                self.change_page(old, new)

    def test_h6_unusual_shapes_are_skipped(self):  # S34
        def odd(x, body="本文"):
            return self.page(sections=[5, {"id": "s1"}, {"id": "s2", "blocks": 5},
                                       {"id": "s3", "blocks": [5, {"type": "note"}, {"type": "note", "html": 5}, {"type": "p", "html": body}, progress(x)]}])
        with self.subTest("欄だけ"):
            self.change_page(odd("a"), odd("b"), h6(A, P))
        with self.subTest("本文"):
            self.change_page(odd("a"), odd("a", body="直した"))
        with self.subTest("sections が数"):
            self.change_page(self.page(sections=5), self.page(sections=6))

    def test_h6_rename_with_progress_only_is_stopped(self):  # S35
        new = "docs/pages/p2.json"
        self.r.write(P, self.page(progress("a"))); self.r.add(P); self.r.commit("base page")
        self.r.mv(P, new); self.r.write(new, self.page(progress("b"))); self.r.add(new)
        self.assertRegex(self.status_line(), rf"R\d+\t{P}\t{new}")
        self.relink(new); self.edit(A)
        self.expect(h6(A, P))

    def test_h6_broken_page_is_counted_as_before(self):  # S36
        good = self.page(progress("a"))
        for name, old, new, want in (("直した", "{\n", good, ()), ("壊れた", good, "{\n", (H8.format(p=P, n=2),)),
                                     ("最上位が配列", "[1]\n", "[2]\n", ())):
            with self.subTest(name):
                self.change_page(old, new, *want)

    def test_duplicate_key_is_h5c(self):  # S37
        good = cov_text(self.table())
        item = json.dumps(A) + ": "
        self.assertEqual((good.count(item), good.count('"schema"'), good.count('"pending"')), (1, 1, 1))
        for name, text in (("entries", good.replace(item, item + '{"status": "pending", "issue": "CR-9"}, ' + item)),
                           ("最上位", good.replace('"schema"', '"schema": "x", "schema"')),
                           ("項目の中", good.replace('"pending"', '"exempt", "status": "pending"'))):
            with self.subTest(name):
                json.loads(text)  # JSON としては読める
                self.set_table(text)
                self.expect(H5C.format(k=COV_REL, r="同じキーが 2 回ある"))
        with self.subTest("基準の表だけが重なる"):
            self.set_table(good.replace(item, item + '{"status": "pending", "issue": "CR-9"}, ' + item)); self.r.commit("twice")
            self.set_table(self.table()); self.edit(A)
            self.expect(h6(A, P))

    def test_h6_progress_only_in_worktree_mode(self):  # S38
        self.r.write(P, self.page(progress("a"))); self.r.add(P); self.r.commit("base page")
        self.r.write(P, self.page(progress("b"))); self.r.write(A, body("a") + "x\n")
        self.expect(h6(A, P), mode=("--worktree",))

    def test_h6_progress_only_is_compared_with_the_given_base(self):  # S39
        self.r.write(P, self.page(progress("a"))); self.r.add(P); self.r.commit("base page")
        self.r.write(P, self.page(progress("b"))); self.r.add(P); self.edit(A); self.r.commit("impl and progress")
        self.expect(h6(A, P), mode=("--staged", "--base", "HEAD~1"))


# ---------------------------------------------------------------- git の起動の回数（CR-154）
LEDGER_REL = ".claude/skills/_shared/compliance-status.json"


class LaunchMixin(CovRepoMixin):
    """main を呼び、git の起動を記録する。"""

    def setUp(self):
        self.make_repo(commit=False)
        self.r.write("workflows/README.md", "- [b](b.md)\n- [c](c.md)\n")
        self.r.write("workflows/b.md", "b\n")
        self.r.write("workflows/c.md", "c\n")
        self.r.write(LEDGER_REL, json.dumps({"note": "workflows/b.md と workflows/c.md を直した"}, ensure_ascii=False) + "\n")
        self.r.commit("base")
        self.m = load_module()

    def main(self, mode="--staged", root=None):
        """(終了コード, 出力の行, git の起動の [(引数, 標準入力)])。git は本物を動かし、引数と標準入力を記録するだけ。"""
        launches, out = [], io.StringIO()

        class Recorder(subprocess.Popen):
            def __init__(self, args, *a, **kw):
                launches.append([tuple(args), None])
                super().__init__(args, *a, **kw)

            def communicate(self, input=None, timeout=None):  # noqa: A002 — 親の引数の名前
                launches[-1][1] = input
                return super().communicate(input, timeout)

        with mock.patch.object(subprocess, "Popen", Recorder), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = self.m.main(["check", mode, "--root", str(root or self.r.root)])
        return code, out.getvalue().splitlines(), [tuple(x) for x in launches]

    def counts(self, launches):
        """git の副コマンド（git と -c <設定> の組の次の語）ごとの起動の回数。"""
        def sub(args):
            i = 1
            while args[i] == "-c":
                i += 2
            return args[i]
        return dict(collections.Counter(sub(args) for args, _ in launches))

    def failing(self, hit, fail):
        """GitView.run の代役。条件に当たる最初の 1 回だけ fail() を返し、ほかは本物を呼ぶ。"""
        real, done = self.m.GitView.run, []

        def run(view, *args, **kw):
            if not done and hit(args):
                done.append(args)
                return fail()
            return real(view, *args, **kw)
        return mock.patch.object(self.m.GitView, "run", run)

    def broken(self):
        raise self.m.InputError("test")

    def edit_readme(self):
        self.r.write("README.md", "# changed\n")
        self.r.add("README.md")

    def delete_c(self):
        self.r.rm("workflows/c.md")
        self.r.write("workflows/README.md", "- [b](b.md)\n")
        self.r.add("workflows/README.md")

    def add_old_orphan(self):
        self.r.write("workflows/z.md", "z\n")
        self.r.commit("old orphan")

    def add_new_orphan(self):
        self.r.write("workflows/n.md", "n\n")
        self.r.add("workflows/n.md")

    def add_referenced_doc(self):
        """対象の md を足すので、H-4 は必ず全文を検索する。"""
        self.r.write("workflows/n.md", "n\n")
        self.r.write("workflows/README.md", "- [b](b.md)\n- [c](c.md)\n- [n](n.md)\n")
        self.r.add("workflows")


@unittest.skipUnless(GIT, "git が無い")
class TestGitLaunches(LaunchMixin, unittest.TestCase):
    """負荷の高い時に hook の持ち時間を超えないよう、答えの得られた問い合わせを繰り返さず、結果に使わない問い合わせをしない。"""

    def test_clean_change_starts_git_ten_times(self):  # L1
        self.edit_readme()
        code, lines, launches = self.main()
        self.assertEqual((code, lines), (0, [summary(0)]))
        self.assertEqual(self.counts(launches), {"rev-parse": 2, "show": 4, "ls-files": 1, "ls-tree": 1, "diff": 1, "cat-file": 1})

    def test_deletion_with_fixed_reference_starts_git_twelve_times(self):  # L2
        self.delete_c()
        code, lines, launches = self.main()
        self.assertEqual((code, lines), (0, [summary(0)]))
        self.assertEqual(self.counts(launches), {"rev-parse": 2, "show": 5, "ls-files": 1, "ls-tree": 1, "diff": 1, "grep": 2})

    def test_answered_query_is_never_sent_twice(self):  # L3
        self.delete_c()
        launches = self.main()[2]
        self.assertEqual([q for q, n in collections.Counter(launches).items() if n > 1], [])

    def test_new_orphan_does_not_ask_the_base_tree(self):  # L4
        self.add_new_orphan()
        code, lines, launches = self.main()
        self.assertEqual((code, lines), (1, [H4.format(p="workflows/n.md"), summary(1)]))
        self.assertEqual(self.counts(launches)["grep"], 1)

    def test_orphan_in_the_base_tree_is_still_compared_with_the_base(self):  # L5
        self.add_old_orphan()
        self.add_referenced_doc()
        code, lines, launches = self.main()
        self.assertEqual((code, lines), (0, [summary(0)]))
        self.assertEqual(self.counts(launches)["grep"], 2)

    def test_new_orphan_next_to_an_old_one_reports_only_the_new_one(self):  # L10
        self.add_old_orphan()
        self.add_new_orphan()
        code, lines, launches = self.main()
        self.assertEqual((code, lines), (1, [H4.format(p="workflows/n.md"), summary(1)]))
        self.assertEqual(self.counts(launches)["grep"], 2)

    def test_remembered_answers_are_kept_apart_by_place(self):  # L6
        self.r.write("README.md", "# index\n")
        self.r.add("README.md")
        self.r.write("README.md", "# worktree\n")
        gv = self.m.GitView(str(self.r.root))
        for _ in range(2):
            self.assertEqual([gv.read("README.md", w) for w in ("cached", "HEAD", "worktree")],
                             ["# index\n", "# r\n", "# worktree\n"])
            self.assertEqual([gv.has_rev("HEAD"), gv.has_rev("no-such-rev")], [True, False])
        self.r.write("README.md", "# worktree 2\n")
        self.assertEqual(gv.read("README.md", "worktree"), "# worktree 2\n")

    def test_failed_or_missing_answer_is_not_remembered(self):  # L7
        for name, args, missing, answer in (("has_rev", ("HEAD",), False, True), ("read", ("README.md", "HEAD"), None, "# r\n")):
            with self.subTest(name=name, failure="exception"):
                ask = getattr(self.m.GitView(str(self.r.root)), name)
                with self.failing(lambda a: True, self.broken):
                    with self.assertRaises(self.m.InputError):
                        ask(*args)
                    self.assertEqual(ask(*args), answer)
            with self.subTest(name=name, failure="exit 128"):
                ask = getattr(self.m.GitView(str(self.r.root)), name)
                with self.failing(lambda a: True, lambda: (128, "")):
                    self.assertEqual([ask(*args), ask(*args)], [missing, answer])

    def test_failing_grep_is_still_exit2(self):  # L8
        self.add_old_orphan()
        self.add_referenced_doc()
        for place in ("--cached", "HEAD"):
            with self.subTest(place=place), self.failing(lambda a: a[0] == "grep" and place in a, self.broken):
                self.assertEqual(self.main()[:2], (2, []))

    def test_failing_base_grep_does_not_matter_when_it_is_not_needed(self):  # L8c
        self.add_referenced_doc()
        with self.failing(lambda a: a[0] == "grep" and "HEAD" in a, self.broken):
            self.assertEqual(self.main()[:2], (0, [summary(0)]))

    def test_transient_failure_of_the_base_config_still_judges_h5e(self):  # L9
        self.set_config(CONFIG)
        with self.failing(lambda a: a == ("show", "HEAD:.claude/doc-audience.json"), lambda: (128, "")):
            self.assertEqual(self.main()[:2], (1, [H5E_AUD.format(r="coverage_config を消した"), summary(1, key=False)]))


@unittest.skipUnless(GIT, "git が無い")
class TestOrphanSearchSkipped(LaunchMixin, unittest.TestCase):
    """H-4 の全文の検索は、新しい孤立が生まれないと言える時だけ省く。省いても、省かない計算と答えが同じ（CR-206）。"""

    ORPHAN_B, ORPHAN_C = H4.format(p="workflows/b.md"), H4.format(p="workflows/c.md")

    def setUp(self):
        super().setUp()
        self.r.write("notes.txt", "memo\n")
        self.r.commit("notes")

    def expect(self, violations, greps, key=True, **where):
        """答え（手で書いた値）と grep の回数を確かめ、いつも全部を調べる計算とも同じことを確かめる。起動の回数を返す。"""
        want = (1 if violations else 0, violations + [summary(len(violations), key=key)])
        code, lines, launches = self.main(**where)
        self.assertEqual((code, lines), want)
        with mock.patch.object(self.m.Checker, "may_add_orphans", lambda *a: True):
            self.assertEqual(self.main(**where)[:2], want)
        counts = self.counts(launches)
        self.assertEqual(counts.get("grep", 0), greps)
        return counts

    def stage(self, rel, text):
        self.r.write(rel, text)
        self.r.add(rel)

    def stage_bytes(self, rel, data):
        (self.r.root / rel).write_bytes(data)
        self.r.add(rel)

    def index(self, mode, rel, text, stages=(0,)):
        """index にだけ入れる（Windows で作れない種類・名前のため）。"""
        blob = self.top / "blob"
        blob.write_text(text, encoding="utf-8", newline="\n")
        write = [] if mode == "160000" else ["-w"]  # サブモジュールの版は、この repo には無い物を指す
        sha = git(self.r.root, "hash-object", *write, "--no-filters", str(blob)).strip()
        rows = [f"0 {'0' * 40}\t{rel}"] + [f"{mode} {sha} {n}\t{rel}" for n in stages]
        subprocess.run(["git", "update-index", "-z", "--index-info"], cwd=self.r.root, check=True,
                       input="".join(x + "\0" for x in rows).encode("utf-8", "surrogateescape"), capture_output=True)

    def drop_b(self):
        self.stage("workflows/README.md", "- [c](c.md)\n")

    # 省く側
    def test_edit_without_references_does_not_search(self):  # N1
        self.stage("notes.txt", "memo 2\n")
        self.assertEqual(self.expect([], 0)["cat-file"], 1)

    def test_added_file_without_documents_does_not_search(self):  # N2
        self.stage("new.txt", "workflows/b.md\n")
        self.assertNotIn("cat-file", self.expect([], 0))

    def test_old_orphan_is_neither_searched_nor_reported(self):  # N3
        self.add_old_orphan()
        self.stage("notes.txt", "memo 2\n")
        self.expect([], 0)

    def test_change_in_skipped_reference_source_is_not_read(self):  # N4
        self.r.write(".claude/review-history/r.md", "workflows/b.md\n")
        self.r.commit("history")
        self.stage(".claude/review-history/r.md", "x\n")
        self.assertNotIn("cat-file", self.expect([], 0))

    def test_line_edit_that_keeps_the_reference_does_not_search(self):  # N5
        self.stage("workflows/README.md", "- b の説明は [ここ](./b.md)\n- [c](c.md)\n")
        self.expect([], 0)

    def ledger(self, **item):
        self.r.write(LEDGER_REL, json.dumps({"items": [item]}, ensure_ascii=False) + "\n")

    def ledger_document(self):
        self.r.write("workflows/d.md", "d\n")
        self.ledger(related="workflows/d.md", note="n")
        self.r.commit("ledger")

    def test_ledger_edit_keeping_references_does_not_search(self):  # N6
        self.ledger_document()
        self.ledger(related="workflows/d.md", note="n 2")
        self.r.add(LEDGER_REL)
        self.assertEqual(self.expect([], 0)["show"], 4)  # L1 と同じ。台帳を git show で読み直さない

    def test_linked_worktree_does_not_search(self):  # N7
        tree = self.top / "wt"
        git(self.r.root, "worktree", "add", "-q", "--detach", str(tree))
        (tree / "notes.txt").write_text("memo 2\n", encoding="utf-8", newline="\n")
        git(tree, "add", "notes.txt")
        self.expect([], 0, root=tree)

    # 全部を調べる側
    def test_removed_reference_reports_the_orphan(self):  # F1
        self.drop_b()
        self.expect([self.ORPHAN_B], 2)

    def test_removed_reference_with_another_referrer_passes(self):  # F2
        self.r.write("notes.txt", "workflows/b.md\n")
        self.r.commit("another")
        self.drop_b()
        self.expect([], 1)

    def test_reference_moved_to_another_file_passes_after_the_search(self):  # F2b
        for rel in ("notes.txt", "new.txt"):
            with self.subTest(to=rel):
                self.drop_b()
                self.stage(rel, "workflows/b.md\n")
                self.expect([], 1)
                git(self.r.root, "read-tree", "HEAD")

    def test_reference_moved_into_an_excluded_json_field_reports_the_orphan(self):  # F3
        self.ledger_document()
        self.ledger(related="n", note="workflows/d.md")
        self.r.add(LEDGER_REL)
        self.expect([H4.format(p="workflows/d.md")], 2)

    def test_reference_changed_only_in_case_reports_the_orphan(self):  # F4
        self.stage("workflows/README.md", "- [b](B.md)\n- [c](c.md)\n")
        self.expect([self.ORPHAN_B], 2)

    def test_escaped_ledger_reference_is_lost_when_the_file_no_longer_names_the_document(self):  # F4b
        self.r.write("workflows/d.md", "d\n")
        self.r.write(LEDGER_REL, '{"related": "workflows/\\u0064.md", "note": "d.md"}\n')
        self.r.commit("ledger")
        self.stage(LEDGER_REL, '{"related": "workflows/\\u0064.md", "note": "D.MD"}\n')
        self.expect([H4.format(p="workflows/d.md")], 2)

    def test_file_whose_name_reads_the_same_as_another_reports_the_orphan(self):  # F19（UTF-8 でない名前と U+FFFD の名前）
        self.r.write("workflows/d.md", "d\n")
        self.r.commit("document")
        self.index("100644", "n\udcff.txt", "workflows/d.md")
        self.index("100644", "n\ufffd.txt", "x")
        git(self.r.root, "commit", "-qm", "names")
        self.index("100644", "n\udcff.txt", "y")
        self.expect([H4.format(p="workflows/d.md")], 2)

    def test_nul_in_the_referrer_reports_the_orphan(self):  # F5
        self.stage_bytes("workflows/README.md", b"- [b](b.md)\n- [c](c.md)\n\0\n")
        self.expect([self.ORPHAN_B, self.ORPHAN_C], 2)

    def test_undecodable_bytes_in_the_referrer_search_everything(self):  # F5b
        self.stage_bytes("workflows/README.md", b"- [b](b.md)\n- [c](c.md)\n\xff\n")
        self.expect([], 1)

    def test_referrer_turned_into_a_symlink_reports_the_orphan(self):  # F6
        self.index("120000", "workflows/README.md", "b.md c.md")
        self.expect([self.ORPHAN_B, self.ORPHAN_C], 2)

    def test_reference_moved_into_a_new_symlink_reports_the_orphan(self):  # F16
        self.drop_b()
        self.index("120000", "link.txt", "workflows/b.md")
        self.expect([self.ORPHAN_B], 2)

    def test_reference_moved_into_a_retargeted_symlink_reports_the_orphan(self):  # F16b
        self.index("120000", "link.txt", "notes.txt")
        git(self.r.root, "commit", "-qm", "link")
        self.drop_b()
        self.index("120000", "link.txt", "workflows/b.md")
        self.expect([self.ORPHAN_B], 2)

    def test_reference_moved_into_a_file_with_binary_attribute_reports_the_orphan(self):  # F17
        self.r.write(".gitattributes", "notes.txt -diff\n")
        self.r.commit("attributes")
        self.drop_b()
        self.stage("notes.txt", "workflows/b.md\n")
        self.expect([self.ORPHAN_B], 2)

    def test_reference_moved_into_a_file_that_gets_the_attribute_reports_the_orphan(self):  # F17b
        self.drop_b()
        self.stage("notes.txt", "workflows/b.md\n")
        self.stage(".gitattributes", "notes.txt -diff\n")
        self.expect([self.ORPHAN_B], 2)

    def test_attribute_added_to_a_referrer_agrees_with_the_search(self):  # F18
        self.stage(".gitattributes", "workflows/README.md -diff\n")
        self.stage("workflows/README.md", "- [b](b.md)\n- [c](c.md)\n- x\n")
        self.expect([], 0)
        self.drop_b()
        self.expect([], 2)

    def test_deleted_file_searches_everything(self):  # F7（H-3 の検索と合わせて 2 回。参照元として見ないファイルでも）
        self.r.write(".claude/review-history/r.md", "x\n")
        self.r.commit("history")
        self.r.rm(".claude/review-history/r.md")
        self.assertNotIn("cat-file", self.expect([], 2))

    def test_document_renamed_with_its_reference_searches_everything(self):  # F7c（H-3 の検索と合わせて 2 回）
        self.r.mv("workflows/c.md", "workflows/e.md")
        self.stage("workflows/README.md", "- [b](b.md)\n- [e](e.md)\n")
        self.expect([], 2)

    def test_referrer_renamed_into_an_excluded_place_reports_the_orphan(self):  # F7b（H-3 の検索と合わせて 3 回）
        (self.r.root / ".claude/review-history").mkdir()
        self.r.mv("workflows/README.md", ".claude/review-history/README.md")
        self.expect([self.ORPHAN_B, self.ORPHAN_C], 3)

    def test_config_change_searches_everything(self):  # F8
        config = json.loads(json.dumps(CONFIG_COV))
        config["rules"][0]["reason"] = "直した理由"
        self.set_config(config)
        self.expect([], 1)

    def test_intent_to_add_document_is_still_reported(self):  # F9
        self.r.write("workflows/n.md", "n\n")
        git(self.r.root, "add", "-N", "workflows/n.md")
        self.expect([H4.format(p="workflows/n.md")], 1)

    def test_unmerged_index_searches_everything(self):  # F10
        self.index("100644", "notes.txt", "memo\n", stages=(1, 2, 3))
        self.expect([], 1)

    def test_submodule_moved_to_another_version_searches_everything(self):  # F10b（cat-file の答えを解けず、例外の側で全部を調べる）
        self.index("160000", "sub", "1")
        git(self.r.root, "commit", "-qm", "sub")
        self.index("160000", "sub", "2")
        self.expect([], 1)

    def test_referrer_turned_into_a_submodule_reports_the_orphan(self):  # F6b
        self.index("160000", "workflows/README.md", "1")
        self.expect([self.ORPHAN_B, self.ORPHAN_C], 2)

    def test_referrer_that_was_already_unreadable_loses_nothing(self):  # F5c
        self.stage_bytes("workflows/README.md", b"- [b](b.md)\n- [c](c.md)\n\0\n")
        git(self.r.root, "commit", "-qm", "nul")
        self.drop_b()
        self.expect([], 2)

    def test_root_below_the_repository_top_searches_everything(self):  # F11
        outer = self.top / "outer"
        self.r = Repo(outer, init=False)
        git(outer, "init", "-q")
        self.r.write("README.md", "# r\n")
        self.r.write("workflows/README.md", "- [b](b.md)\n- [c](c.md)\n")
        self.r.write("workflows/b.md", "b\n")
        self.r.write("workflows/c.md", "c\n")
        self.r.commit("base")
        self.drop_b()
        self.expect([self.ORPHAN_B], 2, key=False)

    def test_first_version_searches_everything(self):  # F12
        self.r = Repo(self.top / "first")
        self.r.write("README.md", "[b](workflows/b.md)\n")
        self.r.write("workflows/b.md", "b\n")
        self.r.write("workflows/c.md", "c\n")
        self.r.add()
        self.expect([self.ORPHAN_C], 1, key=False)

    def test_worktree_mode_still_searches(self):  # F13
        self.r.write("notes.txt", "memo 2\n")
        self.expect([], 1, mode="--worktree")

    def broken_read(self):
        """この検査の読み出し（最初の、空でない batch）だけを失敗させる。後の対応表の読み出しは本物。"""
        real, done = self.m.GitView.batch, []

        def batch(view, specs):
            if specs and not done:
                done.append(specs)
                raise self.m.InputError("test")
            return real(view, specs)
        return mock.patch.object(self.m.GitView, "batch", batch)

    def test_failed_read_falls_back_to_the_search(self):  # F14
        self.stage("notes.txt", "memo 2\n")
        with self.broken_read():
            self.expect([], 1)
        with self.broken_read(), self.failing(lambda a: a[0] == "grep", self.broken):
            self.assertEqual(self.main()[:2], (2, []))
        self.drop_b()
        with self.broken_read():
            self.expect([self.ORPHAN_B], 2)

    def test_names_git_may_misread_search_everything(self):  # F15（改行の入った名前は Windows の index に入れられないので、直に聞く）
        files = set(git(self.r.root, "ls-files").split())
        config = json.loads(json.dumps(CONFIG_COV))
        config["orphan_scope"] = ["workflows/*.md"]  # 末尾の ** は改行の入った名前に当たらない
        checker = self.m.Checker(self.m.GitView(str(self.r.root)), self.m.load_config(config), ".claude/doc-audience.json", "")

        def ask(changed, before=(), after=()):
            diff = self.m.DiffResult(added=set(), deleted=set(), changed={changed}, renamed={}, retyped=set())
            with mock.patch.object(self.m.GitView, "batch", lambda view, specs: dict.fromkeys(specs, "")):
                return checker.may_add_orphans(files | set(before), files | set(before) | set(after), "HEAD", diff, {"workflows"})
        for name in ("other.txt", ".claude/review-history/r.md"):
            self.assertFalse(ask(name, before=[name]))
            self.assertFalse(ask(name, after=[name]))
        # 0:notes.txt を :<path> の形で読むと、別のファイル notes.txt の段 0 になる
        skipped = ".claude/review-history/0:r.md"
        self.assertEqual(checker.exclusion(skipped), "skip")
        for name in ("a\nb.txt", "0:notes.txt", skipped):
            with self.subTest(changed=name):
                self.assertTrue(ask(name, before=[name]))
                self.assertTrue(ask(name, after=[name]))
        # 変わっていないファイルの名前でも、復号・行の分け方・段の番号で、別のファイルの名前に読める
        for name in ("workflows/x\ny.md", "workflows/\ufffd.md", "x\nledger.json", "n\ufffd.txt", "0:a.json"):
            with self.subTest(unchanged=name):
                self.assertTrue(ask("notes.txt", before=[name]))


def page_json(pid, *blocks):
    return json.dumps({"id": pid, "title": f"頁 {pid}", "status": "final", "summary": {"text": "頁のまとめ。"}, "glossary": [],
                       "sections": [{"id": "s1", "heading": "本文", "blocks": list(blocks) or [{"type": "p", "html": "文。"}]}]},
                      ensure_ascii=False) + "\n"


@unittest.skipUnless(GIT, "git が無い")
class TestListPage(LaunchMixin, unittest.TestCase):
    """H-7: 対応表を変えたのに、対応表から作る一覧の HTML を作り直していない commit を止める（CR-206）。

    docs は、本物の build_portal.py と、一覧・対応表が指すページ p・指さないページ other の小さな site。
    正しい HTML は、同じ道具の render で作る。"""
    SITE = {"title": "見本の入口", "date": "2026-12-21", "output_dir": ".",
            "pages": ["pages/impl-docs-status.json", "pages/p.json", "pages/other.json"]}
    B = ".claude/hooks/b.py"
    C, D, E = ".claude/hooks/c.py", ".claude/hooks/d.py", ".claude/hooks/e.py"
    ENTRIES = {A: {"status": "reflected", "docs": [P + "#s1"], "verified": [dict(VERIFIED)]},
               C: {"status": "pending", "issue": "CR-1"},
               D: {"status": "agent-doc", "docs": [".claude/notes.md"], "reason": "エージェントだけが使う"},
               E: {"status": "exempt", "reason": "一時の道具"}}

    @classmethod
    def setUpClass(cls):
        """1 回だけ作り、試験ごとに写す（render が 1 秒ほどかかるため）。"""
        cls.base = Path(tempfile.mkdtemp())
        r = Repo(cls.base, config=CONFIG_COV)
        r.write("README.md", "# r\n")
        r.write(".claude/notes.md", "a.py と d.py を使う\n")
        for f in (A, cls.B, cls.C, cls.D, cls.E):
            r.write(f, "print(1)\n")
        r.write(PORTAL_REL, (HERE.parent.parent / PORTAL_REL).read_text(encoding="utf-8"))
        r.write("docs/.gitattributes", "*.html text eol=lf\n")
        r.write("docs/site.json", json.dumps(cls.SITE, ensure_ascii=False) + "\n")
        r.write("docs/pages/impl-docs-status.json", page_json("impl-docs-status", {"type": "doc_coverage", "source": "../" + COV_REL}))
        r.write(P, page_json("p"))
        r.write("docs/pages/other.json", page_json("other"))
        r.write(COV_REL, cov_text(cov(entries=cls.ENTRIES)))
        cls.render_in(r.root)
        r.commit("base")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    @staticmethod
    def render_in(root):
        p = subprocess.run([sys.executable, "-S", PORTAL_REL, "render", "docs/site.json"], cwd=root, capture_output=True, text=True,
                           encoding="utf-8", env=dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1"))
        if p.returncode != 0:
            raise AssertionError(p.stdout + p.stderr)

    def setUp(self):
        self.fresh()
        self.m = load_module()

    def fresh(self):
        """作ったばかりの repo に置き換える（subTest の間でも使う）。"""
        if getattr(self, "top", None):
            shutil.rmtree(self.top, ignore_errors=True)
        self.top = Path(tempfile.mkdtemp())
        shutil.copytree(self.base / "proj", self.top / "proj")
        self.r = Repo.__new__(Repo)
        self.r.root, self.r.top = self.top / "proj", self.top

    def table(self, stage=True, more=None, verified=()):
        """対応表に項目 more と確かめの記録を足す。何も渡さなければ、一覧に出る「一番古い日付」が変わる。"""
        e = json.loads(json.dumps(self.ENTRIES))
        e[A]["verified"] = list(verified) or [dict(VERIFIED, date="2026-12-20", why="別の記録")]
        e.update(more or {})
        self.set_table(cov(entries=e), stage=stage)

    def hidden(self):
        """確かめの記録の理由だけを変える（一覧には出ない）。"""
        self.table(verified=[dict(VERIFIED, why="別の理由")])

    def started(self, launches):
        """一覧を確かめるための起動（index の写しと、生成器の verify）。"""
        return [a for a, _ in launches if "checkout-index" in a or ("verify" in a and "docs/site.json" in a)]

    def expect(self, *want, mode="--staged", started=None):
        code, lines, launches = self.main(mode)
        self.assertEqual((code, lines[:-1]), (1 if want else 0, list(want)))
        if started is not None:
            self.assertEqual(len(self.started(launches)), started, launches)

    def test_c1_table_changed_without_page_is_stopped(self):  # C1
        self.table()
        self.expect(H7)

    def test_c2_rebuilt_page_passes(self):  # C2
        self.table()
        self.render_in(self.r.root)
        self.r.add(LIST_HTML)
        self.expect()

    def test_c3_table_change_that_does_not_show_passes(self):  # C3
        self.hidden()
        self.expect()

    def test_c4_page_already_up_to_date_passes(self):  # C4
        self.table(stage=False)
        self.render_in(self.r.root)
        self.r.add(LIST_HTML)
        git(self.r.root, "commit", "-qm", "page first")
        self.r.add(COV_REL)
        self.expect()

    def test_c5_rebuilt_but_not_added_page_is_stopped(self):  # C5
        self.table()
        self.render_in(self.r.root)
        self.expect(H7)

    def test_c6_unfinished_worktree_is_not_looked_at(self):  # C6
        self.hidden()
        for rel in (COV_REL, P, "docs/site.json", PORTAL_REL):
            self.r.write(rel, "{ 書きかけ")
        self.expect()

    def test_c7_nothing_is_started_without_the_shape(self):  # C7
        def without(rel):
            def make():
                self.r.rm(rel)
                self.r.commit("without " + rel)
                self.table()
            return make

        def removed_here():
            self.r.rm("docs/index.html")  # 一覧へのリンクがあると H-3 が先に止める
            self.r.commit("no index")
            self.table()
            self.r.rm(LIST_HTML)

        def no_key():
            self.set_config(CONFIG)
            self.r.commit("no key")
            self.table()
        for name, make in (("対応表を変えない", self.edit_readme), ("一覧の HTML が無い", without(LIST_HTML)),
                           ("一覧の HTML を同じ変更で消した", removed_here),
                           ("生成器が無い", without(PORTAL_REL)), ("site.json が無い", without("docs/site.json")), ("鍵が無い", no_key)):
            with self.subTest(name):
                self.fresh()
                make()
                self.expect(started=0)

    def test_c8_verify_input_error_is_reported_as_unknown(self):  # C8
        self.table()
        self.r.write("docs/site.json", json.dumps(dict(self.SITE, output_dir="../..")) + "\n")
        self.r.add("docs/site.json")
        self.expect(H7_UNKNOWN.format(r="終了コード 2"))

    def test_c9_other_stale_page_passes(self):  # C9
        self.r.write("docs/p.html", (self.r.root / "docs/p.html").read_text(encoding="utf-8") + "<!-- 古い -->\n")
        self.r.commit("stale p")
        self.hidden()
        self.expect()

    def test_c10_index_and_worktree_are_untouched(self):  # C10
        self.table()
        self.r.write("README.md", "# 書きかけ\n")
        self.r.write("untracked.txt", "x\n")
        temp = self.top / "temp"
        temp.mkdir()

        def files():
            return {p.relative_to(self.r.root).as_posix(): p.read_bytes() for p in self.r.root.rglob("*") if p.is_file()}
        before = files()
        with mock.patch.object(tempfile, "tempdir", str(temp)):
            self.expect(H7)
        self.assertEqual(files(), before)
        self.assertEqual(list(temp.iterdir()), [])

    def test_c11_skipped_when_already_stopped(self):  # C11
        for name, rel, text, more, want in (
                ("H-1", "docs/x.md", "x\n", None, H1X), ("H-8", "docs/x.json", "{", None, H8.format(p="docs/x.json", n=1)),
                ("対応表", "README.md", "# x\n", {self.E: {"status": "exempt"}}, H5B.format(p=self.E, r="reason が空"))):
            with self.subTest(name):
                self.fresh()
                self.table(more=more)
                self.r.write(rel, text)
                self.r.add(rel)
                self.expect(want, started=0)

    def test_c12_message_shows_both_commands(self):  # C12
        self.table()
        line = self.main()[1][0]
        found = re.search(r"順に打つ: (python \S+ render \S+) ／ (git add -- \S+)$", line)
        self.assertIsNotNone(found, line)
        self.assertEqual(found.groups(), (RENDER, ADD))
        for args in ([sys.executable, *RENDER.split()[1:]], ADD.split()):  # 文のとおりに打つと通る
            subprocess.run(args, cwd=self.r.root, check=True, capture_output=True, env=dict(os.environ, PYTHONUTF8="1"))
        self.expect()

    def test_c13_verify_ends_before_comparing(self):  # C13
        self.table()
        self.r.write("docs/pages/impl-docs-status.json", '{"id": "impl-docs-status"}\n')
        self.r.add("docs/pages/impl-docs-status.json")
        self.expect(H7_UNKNOWN.format(r="終了コード 1"))

    def test_c14_tool_cannot_start(self):  # C14
        self.table()
        temp = self.top / "temp"
        temp.mkdir()
        real = subprocess.run

        def run(args, *a, **kw):
            if "verify" in args and "docs/site.json" in args:
                raise PermissionError("test")
            return real(args, *a, **kw)
        with mock.patch.object(subprocess, "run", run), mock.patch.object(tempfile, "tempdir", str(temp)):
            self.expect(H7_UNKNOWN.format(r="PermissionError"))
        self.assertEqual(list(temp.iterdir()), [])

    def test_c15_page_in_the_change_is_not_looked_at(self):  # C15
        """見ない物: HTML も入れたが中身が違う（ほかの session の add していない行が混ざった時など）。CI の verify が見つける。"""
        self.table()
        self.table(stage=False, more={self.B: {"status": "pending", "issue": "CR-9"}})
        self.render_in(self.r.root)
        self.r.add(LIST_HTML)
        self.expect(started=0)

    def test_c16_copy_failure_is_reported_as_unknown(self):  # C16
        self.table()
        temp = self.top / "temp"
        temp.mkdir()
        with self.failing(lambda a: "checkout-index" in a, self.broken), mock.patch.object(tempfile, "tempdir", str(temp)):
            self.expect(H7_UNKNOWN.format(r="InputError"))
        self.assertEqual(list(temp.iterdir()), [])

    def test_c17_other_modes_do_not_run_it(self):  # C17
        self.table(more={self.B: {"status": "pending", "issue": "CR-9"}})  # --all は全部の実装の登録を見る
        git(self.r.root, "update-index", "-q", "--refresh")  # 写した repo は更新時刻が違い、--worktree が全部を「変わった」と数える
        self.assertEqual(git(self.r.root, "diff", "--name-only", "HEAD").split(), [COV_REL])
        for mode in ("--worktree", "--all"):
            with self.subTest(mode):
                self.expect(mode=mode, started=0)

    def test_c18_page_not_in_site_is_ignored(self):  # C18
        self.r.write("docs/site.json", json.dumps(dict(self.SITE, pages=self.SITE["pages"][1:])) + "\n")
        self.r.commit("no list page")
        self.table()
        self.expect(started=0)

    def test_c19_page_state_table(self):  # C19
        mine, other = "ERROR ./impl-docs-status.html: DP-31 違う", "ERROR ./p.html: DP-31 違う"
        for code in (0, 1, 2):
            for name, out, want in (("一覧", [other, mine], [H7]), ("ほかだけ", [other], []),
                                    ("無し", ["ERROR 0 / WARN 0"], [H7_UNKNOWN.format(r=f"終了コード {code}")] if code else [])):
                with self.subTest(code=code, name=name):
                    self.fresh()
                    self.table()
                    self.r.write(PORTAL_REL, "import sys\nprint(%r)\nsys.exit(%d)\n" % ("\n".join(out), code))  # 生成器の代役
                    self.r.add(PORTAL_REL)
                    self.expect(*want)

    def test_c20_report_alone_does_not_skip(self):  # C20
        self.table(more={A: {"status": "pending", "issue": "CR-9"}})
        self.expect(H6D.format(p=A, s="pending"), H7)

    def test_c21_unreadable_site_or_docs_is_unknown(self):  # C21
        def site(value):
            return lambda: self.r.write("docs/site.json", value if isinstance(value, str) else json.dumps(value) + "\n")
        wrong = {self.E: {"status": "exempt", "reason": "一時の道具", "docs": 5}}
        for name, make, why in (("JSON でない", site("{"), "JSONDecodeError"), ("最上位が配列", site([]), "ValueError"),
                                ("pages が無い", site({}), "ValueError"), ("pages が配列でない", site({"pages": "x"}), "ValueError"),
                                ("要素が文字列でない", site(dict(self.SITE, pages=[5] + self.SITE["pages"])), "ValueError"),
                                ("docs の型が違う", lambda: self.table(more=wrong, verified=[dict(VERIFIED)]), "終了コード 1")):
            with self.subTest(name):
                self.fresh()
                make()
                self.r.commit("already broken")
                self.table(more=wrong if name == "docs の型が違う" else None)
                self.expect(H7_UNKNOWN.format(r=why))

    def test_c22_harmless_state_does_not_hide_it(self):  # C22
        for name, rel, text in (("指さないページの形の誤り", "docs/pages/other.json", '{"id": "other"}\n'),
                                ("site.json の先頭の BOM", "docs/site.json", "\ufeff" + json.dumps(self.SITE) + "\n")):
            with self.subTest(name):
                self.fresh()
                self.r.write(rel, text)
                self.r.commit("already there")
                self.table()
                self.expect(H7)

    def test_c23_subsite_does_not_hide_it(self):  # C23（CR-187 段 C8）
        """下位サイトのページは写しに HTML が無く、その DP-31 の行を「比べ終えた」と読み違えない。"""
        page = json.loads(page_json("impl-docs-status", {"type": "doc_coverage", "source": "../" + COV_REL}))
        broken = json.dumps({k: v for k, v in page.items() if k != "summary"}) + "\n"  # id と題は読めるので、下位の検査は続く
        for name, text, want in (("一覧が古い", None, H7), ("比べる前に終わる", broken, H7_UNKNOWN.format(r="終了コード 1"))):
            with self.subTest(name):
                self.fresh()
                self.r.write("docs/sub/site.json", json.dumps({"title": "下位", "date": "2026-12-21", "output_dir": ".",
                                                               "pages": ["pages/q.json"], "toc": {"source": "../site.json"}}) + "\n")
                self.r.write("docs/sub/pages/q.json", page_json("q"))
                self.r.write("docs/site.json", json.dumps(dict(self.SITE, subsites=["sub/site.json"])) + "\n")
                if text:
                    self.r.write("docs/pages/impl-docs-status.json", text)
                self.r.commit("subsite")
                self.table()
                self.expect(want)


@unittest.skipUnless(GIT, "git が無い")
class TestDocsJson(LaunchMixin, unittest.TestCase):
    """H-8: この変更で足した・変えた docs の JSON が、JSON として読める（CR-206）。"""

    def stage(self, rel, text):
        self.r.write(rel, text)
        self.r.add(rel)

    def expect(self, *want, mode="--staged"):
        code, lines, launches = self.main(mode)
        self.assertEqual((code, lines[:-1]), (1 if want else 0, list(want)))
        return self.counts(launches)

    def test_k1_broken_page_json_is_stopped(self):  # K1
        self.stage(P, '{"id": "p",\n "x": }\n')
        with self.subTest("ページだけ"):
            self.expect(H8.format(p=P, n=2))
        with self.subTest("対応表も読めない"):
            self.set_table("{")
            self.expect(H5C.format(k=COV_REL, r="JSON として読めない"), H8.format(p=P, n=2))

    def test_k2_untouched_removed_and_repaired_json_pass(self):  # K2
        for name, change in (("変えていない", self.edit_readme), ("消す", lambda: self.r.rm(Q)), ("直す", lambda: self.stage(Q, "{}\n"))):
            with self.subTest(name):
                self.r.write(Q, "{\n")
                self.r.commit("broken q")
                change()
                self.expect()

    def test_k3_site_json_is_stopped_and_bom_passes(self):  # K3
        self.stage("docs/site.json", "{")
        self.stage(P, "\ufeff{}\n")  # 生成器は先頭の BOM を読み飛ばす
        self.expect(H8.format(p="docs/site.json", n=1))

    def test_k4_json_outside_docs_passes(self):  # K4
        for rel in (".claude/x.json", "docsx/x.json", "docs/x.txt"):
            self.stage(rel, "{")
        self.expect()

    def test_k5_no_extra_git_when_text_is_known(self):  # K5
        self.edit_readme()
        before = self.expect()
        self.stage(P, '{"sections": []}\n')
        self.assertEqual(before["cat-file"], 1)  # 孤立の検査が、変わったファイルの本文を読む 1 回
        self.assertEqual(self.expect(), before)

    def test_k6_worktree_mode(self):  # K6
        self.r.write(P, "{\n")
        self.expect(H8.format(p=P, n=2), mode="--worktree")
        self.expect()  # stage していないので、--staged では見ない

    def test_k7_renamed_and_added_json(self):  # K7
        self.r.write(P, page_text("s1"))
        self.r.commit("long page")
        new = "docs/pages/p2.json"
        self.r.mv(P, new)
        self.stage(new, page_text("s1")[:-3] + "\n")
        self.stage(Q, "{\n")
        self.assertRegex(git(self.r.root, "diff", "--cached", "--name-status", "-M"), rf"R\d+\t{P}\t{new}")
        self.expect(H8.format(p=new, n=1), H8.format(p=Q, n=2))

    def test_k8_missing_text_is_stopped(self):  # K8
        sha = git(self.r.root, "rev-parse", "HEAD").strip()  # サブモジュールの登録（blob でないので本文が無い）
        git(self.r.root, "update-index", "--add", "--cacheinfo", f"160000,{sha},docs/x.json")
        (self.r.root / "docs/x.json").mkdir()
        for mode in ("--staged", "--worktree"):
            with self.subTest(mode):
                self.expect(H8_NONE.format(p="docs/x.json"), mode=mode)

    def test_k9_no_key_and_all_mode(self):  # K9
        self.stage(P, "{\n")
        with self.subTest("--all"):
            self.expect(mode="--all")
        with self.subTest("鍵が無い"):
            git(self.r.root, "reset", "-q", "--hard")
            self.set_config(CONFIG)
            self.r.commit("no key")
            self.stage(P, "{\n")
            self.expect()


if __name__ == "__main__":
    unittest.main()
