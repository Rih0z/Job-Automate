"""pre-git-doc-hygiene-gate.sh（git commit の前に doc_hygiene.py と docs の棚卸しを走らせる PreToolUse の hook）の結合試験。

一時ディレクトリに git repo と .claude/doc-audience.json を作り、PreToolUse の入力 JSON を stdin で hook に渡す。
検査はこのリポジトリの doc_hygiene.py の実物を使い、棚卸し（build_portal.py inventory）は試験の中で作る偽の script を
継ぎ目の DOC_HYGIENE_INVENTORY で指す。
対応: .tmp/work/cr-111/design.md（第 7 版）の 9.4。課題は compliance-status.json の CR-111。
実行: python .claude/hooks/test_pre_git_doc_hygiene_gate.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOOK = HERE / "pre-git-doc-hygiene-gate.sh"
GIT = shutil.which("git")
sys.path.insert(0, str(HERE))
from test_doc_hygiene import CONFIG, Repo, git  # noqa: E402

GC = "git " + "commit"


def find_bash():
    for cand in ("C:/Program Files/Git/bin/bash.exe", "C:/Program Files (x86)/Git/bin/bash.exe"):
        if os.path.exists(cand):
            return os.path.normpath(cand)
    return shutil.which("bash") or "bash"


BASH = find_bash()

FAKE_INV = """import os, sys
mark = os.environ.get("FAKE_INV_MARK")
if mark:
    with open(mark, "w", encoding="utf-8") as f:
        f.write(" ".join(sys.argv[1:]))
sys.stdout.write(os.environ.get("FAKE_INV_OUT", "CANDIDATE 0\\n"))
sys.exit(int(os.environ.get("FAKE_INV_CODE", "0")))
"""


@unittest.skipUnless(GIT, "git が無い")
class TestGate(unittest.TestCase):
    def setUp(self):
        self.top = Path(tempfile.mkdtemp())
        self.r = Repo(self.top)
        self.r.write("README.md", "# r\n")
        self.r.write("workflows/README.md", "# w\n- workflows/a.md\n")
        self.r.write("workflows/a.md", "a\n")
        self.r.write("docs/site.json", "{}\n")
        self.r.write("docs/index.html", "<p>i</p>\n")
        self.r.commit("base")
        fake = self.top / "fake_inventory.py"
        fake.write_text(FAKE_INV, encoding="utf-8")
        self.env = dict(os.environ, PYTHONUTF8="1", CLAUDE_PROJECT_DIR=str(self.r.root),
                        GIT_CEILING_DIRECTORIES=str(self.top), DOC_HYGIENE_INVENTORY=str(fake),
                        DOC_HYGIENE_TODAY="2026-12-06")
        self.mark = self.top / "inv_called.txt"
        self.env["FAKE_INV_MARK"] = str(self.mark)
        for k in ("DOC_HYGIENE_TEST_RAISE", "DOC_HYGIENE_TEST_GIT_FAIL", "DOC_HYGIENE_TIMEOUT_SEC", "FAKE_INV_OUT", "FAKE_INV_CODE"):
            self.env.pop(k, None)

    def tearDown(self):
        shutil.rmtree(self.top, ignore_errors=True)

    def run_hook(self, command, tool="Bash", env=None):
        e = dict(self.env)
        if env:
            e.update(env)
        payload = json.dumps({"tool_name": tool, "tool_input": {"command": command}}, ensure_ascii=False)
        p = subprocess.run([BASH, str(HOOK)], input=payload, capture_output=True, text=True,
                           encoding="utf-8", env=e, cwd=str(self.r.root))
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout) if p.stdout.strip() else None

    def denied(self, out):
        return bool(out) and out.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"

    def reason(self, out):
        return out["hookSpecificOutput"]["permissionDecisionReason"]

    def stage_violation(self):
        self.r.rm("workflows/a.md")

    def unstaged_violation(self):
        os.remove(self.r.root / "workflows" / "a.md")

    def test_non_bash_tool_ignored(self):  # G1
        self.stage_violation()
        self.assertIsNone(self.run_hook(GC + " -m x", tool="Write"))

    def test_non_commit_ignored(self):  # G2
        self.stage_violation()
        self.assertIsNone(self.run_hook("git status"))

    def test_clean_commit_passes(self):  # G3
        self.r.write("workflows/README.md", "# w\n- workflows/a.md\n- more\n"); self.r.add()
        self.assertIsNone(self.run_hook(GC + " -m 'x'"))

    def test_h3_violation_denies(self):  # G4
        self.stage_violation()
        out = self.run_hook(GC + " -m 'x'")
        self.assertTrue(self.denied(out))
        self.assertIn("H-3 workflows/README.md:2", self.reason(out))
        self.assertTrue(self.reason(out).startswith("[doc-hygiene] "))

    def test_git_dash_c_commit_checked(self):  # G5
        self.stage_violation()
        self.assertTrue(self.denied(self.run_hook(f'git -C "{self.r.root.as_posix()}" commit -m x')))

    def test_commit_all_uses_worktree(self):  # G6
        self.unstaged_violation()
        out = self.run_hook(GC + " -am x")
        self.assertTrue(self.denied(out))
        self.assertIn("H-3 workflows/README.md:2", self.reason(out))

    def test_inventory_unlisted_denies(self):  # G7
        self.r.write("docs/b.html", "<p>b</p>\n"); self.r.add()
        out = self.run_hook(GC + " -m x", env={"FAKE_INV_OUT": "CANDIDATE unlisted b.html: 入口に載っていない\nCANDIDATE 1\n",
                                                "FAKE_INV_CODE": "1"})
        self.assertTrue(self.denied(out))
        self.assertIn("unlisted b.html", self.reason(out))
        self.assertEqual(self.mark.read_text(encoding="utf-8"), "inventory docs/site.json --today 2026-12-06")

    def test_inventory_count_line_and_stale_pass(self):  # G8
        self.r.write("docs/b.html", "<p>b</p>\n"); self.r.add()
        out = self.run_hook(GC + " -m x", env={"FAKE_INV_OUT": "CANDIDATE stale index.html: 古い\nCANDIDATE 1\n",
                                                "FAKE_INV_CODE": "1"})
        self.assertIsNone(out)

    def test_inventory_exit2_is_unevaluable(self):  # G9
        self.r.write("docs/b.html", "<p>b</p>\n"); self.r.add()
        out = self.run_hook(GC + " -m x", env={"FAKE_INV_OUT": "INPUT ERROR\n", "FAKE_INV_CODE": "2"})
        self.assertFalse(self.denied(out))
        self.assertIn("評価できない", out["systemMessage"])

    def test_inventory_git_diff_failure_is_unevaluable(self):  # G33
        self.r.write("docs/b.html", "<p>b</p>\n"); self.r.add()
        out = self.run_hook(GC + " -m x", env={"DOC_HYGIENE_TEST_GIT_FAIL": "diff"})
        self.assertIsNotNone(out)
        self.assertFalse(self.denied(out))
        self.assertIn("docs の棚卸しの前の git diff を評価できない", out["systemMessage"])
        self.assertFalse(self.mark.exists())

    def test_python_missing_passes_with_message(self):  # G10
        self.stage_violation()
        empty = self.top / "emptybin"
        empty.mkdir()
        usr_bin = str(Path(BASH).parent.parent / "usr" / "bin") if os.name == "nt" else "/usr/bin:/bin"
        out = self.run_hook(GC + " -m x", env={"PATH": str(empty) + os.pathsep + usr_bin})
        if out is not None and self.denied(out):
            self.skipTest("Git Bash の usr/bin に python があり、python の無い状態を作れない（設計 9 節の自動化しない範囲）")
        self.assertIn("python", out["systemMessage"])

    def test_timeout_passes_with_message(self):  # G11
        self.stage_violation()
        out = self.run_hook(GC + " -m x", env={"DOC_HYGIENE_TIMEOUT_SEC": "0.01"})
        self.assertFalse(self.denied(out))
        self.assertIn("評価できない", out["systemMessage"])

    def test_checker_exit3_is_unevaluable(self):  # G12
        self.stage_violation()
        out = self.run_hook(GC + " -m x", env={"DOC_HYGIENE_TEST_RAISE": "1"})
        self.assertFalse(self.denied(out))
        self.assertIn("評価できない", out["systemMessage"])

    def test_hyphen_words_in_message_use_staged(self):  # G13
        self.unstaged_violation()
        self.assertIsNone(self.run_hook(GC + " -m 'agent-harness-bootstrap を直す'"))

    def test_author_option_uses_staged(self):  # G14
        self.unstaged_violation()
        self.assertIsNone(self.run_hook(GC + " --author=x -m y"))

    def test_heredoc_message_uses_staged(self):  # G15
        self.unstaged_violation()
        out = self.run_hook(GC + " -m \"$(cat <<'EOF'\nmsg -a\nEOF\n)\"")
        self.assertFalse(self.denied(out))
        self.assertIn("読めなかった", out["systemMessage"])
        self.assertNotIn("評価できない", out["systemMessage"])

    def test_pathspec_commit_uses_staged_with_message(self):  # G16
        self.unstaged_violation()
        out = self.run_hook(GC + " workflows/c.md -m x")
        self.assertFalse(self.denied(out))
        self.assertIn("path を指定した commit", out["systemMessage"])

    def test_semicolon_ends_args(self):  # G17
        self.stage_violation()
        out = self.run_hook(GC + " -m 'x'; echo hi")
        self.assertTrue(self.denied(out))
        self.assertNotIn("path を指定した commit", json.dumps(out, ensure_ascii=False))

    def test_redirect_and_pipe_ignored(self):  # G18
        self.stage_violation()
        out = self.run_hook(GC + " -m x 2>&1 | tail -3")
        self.assertTrue(self.denied(out))
        self.assertNotIn("path を指定した commit", json.dumps(out, ensure_ascii=False))

    def test_or_true_and_newline(self):  # G19
        self.stage_violation()
        self.assertTrue(self.denied(self.run_hook(GC + " -m x || true")))
        out = self.run_hook(GC + " -m x\nls -la")
        self.assertTrue(self.denied(out))
        self.assertNotIn("path を指定した commit", json.dumps(out, ensure_ascii=False))

    def test_bundle_ending_with_value_flag(self):  # G20
        self.stage_violation()
        out = self.run_hook(GC + " -sm 'a b'")
        self.assertTrue(self.denied(out))
        self.assertNotIn("path を指定した commit", json.dumps(out, ensure_ascii=False))

    def test_unparsable_command_staged_with_message(self):  # G21
        self.r.write("workflows/README.md", "# w\n- workflows/a.md\n- more\n"); self.r.add()
        out = self.run_hook(GC + " -m 'x")
        self.assertFalse(self.denied(out))
        self.assertIn("読めなかった", out["systemMessage"])
        self.stage_violation()
        out = self.run_hook(GC + " -m 'x")
        self.assertTrue(self.denied(out))
        self.assertIn("読めなかった", self.reason(out).splitlines()[-1])

    def test_amend_passes_base(self):  # G22
        self.r.rm("workflows/a.md"); self.r.commit("delete")
        self.assertIsNone(self.run_hook(GC + " -m x"))
        self.assertTrue(self.denied(self.run_hook(GC + " --amend --no-edit")))

    def test_inventory_exit3_is_unevaluable(self):  # G23
        self.r.write("docs/b.html", "<p>b</p>\n"); self.r.add()
        out = self.run_hook(GC + " -m x", env={"FAKE_INV_OUT": "boom\n", "FAKE_INV_CODE": "3"})
        self.assertFalse(self.denied(out))
        self.assertIn("評価できない", out["systemMessage"])

    def test_inventory_exit1_without_kind_lines_is_unevaluable(self):  # G24
        self.r.write("docs/b.html", "<p>b</p>\n"); self.r.add()
        out = self.run_hook(GC + " -m x", env={"FAKE_INV_OUT": "ERROR site.json\n", "FAKE_INV_CODE": "1"})
        self.assertFalse(self.denied(out))
        self.assertIn("評価できない", out["systemMessage"])

    def test_reason_truncated_to_10_lines(self):  # G25
        for i in range(11):
            self.r.write(f"notes{i:02d}.html", "<p>n</p>\n")
        self.r.add()
        out = self.run_hook(GC + " -m x")
        self.assertTrue(self.denied(out))
        reason = self.reason(out)
        self.assertEqual(sum(1 for l in reason.splitlines() if "VIOLATION H-1" in l), 10)
        self.assertIn("ほか 1 件", reason)

    def test_inventory_not_called_without_docs_change(self):  # G26
        self.r.write("workflows/README.md", "# w\n- workflows/a.md\n- more\n"); self.r.add()
        self.assertIsNone(self.run_hook(GC + " -m x"))
        self.assertFalse(self.mark.exists())

    def test_inventory_not_called_without_site_json(self):  # G27
        self.r.rm("docs/site.json"); self.r.commit("no site")
        self.r.write("docs/b.html", "<p>b</p>\n"); self.r.add()
        self.assertIsNone(self.run_hook(GC + " -m x"))
        self.assertFalse(self.mark.exists())

    def test_quoted_redirect_chars_keep_all_and_amend(self):  # G28
        self.unstaged_violation()
        out = self.run_hook(GC + " -m 'a > b' -a")
        self.assertTrue(self.denied(out))
        self.assertIn("H-3 workflows/README.md:2", self.reason(out))
        self.r.write("workflows/a.md", "a\n"); self.r.add()  # 元に戻す
        self.r.rm("workflows/a.md"); self.r.commit("delete")
        self.assertTrue(self.denied(self.run_hook(GC + " -m 'a -> b' --amend --no-edit")))

    def test_escaped_quote_in_message_keeps_all(self):  # G32
        self.unstaged_violation()
        out = self.run_hook(GC + ' -a -m "say \\"hi"')
        self.assertTrue(self.denied(out))
        self.assertNotIn("読めなかった", self.reason(out))

    def test_checker_exit1_without_lines_is_unevaluable(self):  # G29
        self.stage_violation()
        out = self.run_hook(GC + " -m x", env={"DOC_HYGIENE_TEST_RAISE": "exit1"})
        self.assertFalse(self.denied(out))
        self.assertIn("評価できない", out["systemMessage"])

    def test_worktree_mode_does_not_write_index(self):  # G30
        idx = self.r.root / ".git" / "index"
        st = os.stat(self.r.root / "workflows" / "README.md")  # 中身は同じで時刻だけ変え、index の stat の項目を古くする
        os.utime(self.r.root / "workflows" / "README.md", (st.st_atime + 100, st.st_mtime + 100))
        self.r.write("docs/index.html", "<p>j</p>\n")
        before = (idx.read_bytes(), os.stat(idx).st_mtime_ns)
        out = self.run_hook(GC + " -am x")
        self.assertIsNone(out)  # 違反なし・評価できない知らせも無い
        self.assertTrue(self.mark.exists())  # docs の差分を git で見て、棚卸しまで走った
        self.assertEqual((idx.read_bytes(), os.stat(idx).st_mtime_ns), before)

    def test_amend_of_root_commit_uses_empty_tree(self):  # G31
        top = Path(tempfile.mkdtemp())
        try:
            r = Repo(top)
            r.write("README.md", "# r\nworkflows/a.md\n"); r.write("workflows/a.md", "a\n"); r.write("workflows/README.md", "# w\n- [a](a.md)\n"); r.write("docs/x.md", "x\n")
            r.commit("root")
            env = dict(self.env, CLAUDE_PROJECT_DIR=str(r.root), GIT_CEILING_DIRECTORIES=str(top))
            payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": GC + " --amend --no-edit"}})
            p = subprocess.run([BASH, str(HOOK)], input=payload, capture_output=True, text=True, encoding="utf-8",
                               env=env, cwd=str(r.root))
            out = json.loads(p.stdout) if p.stdout.strip() else None
            # 基準が空の木なら root の commit の全部が「足す」側になり docs/x.md が H-1 で止まる（基準を HEAD にすると差分が無く通ってしまう）
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertIn("H-1 docs/x.md", out["hookSpecificOutput"]["permissionDecisionReason"])
        finally:
            shutil.rmtree(top, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
