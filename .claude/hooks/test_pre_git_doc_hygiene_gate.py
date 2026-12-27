"""pre-git-doc-hygiene-gate.sh（git commit の前に doc_hygiene.py と docs の棚卸しを走らせる PreToolUse の hook）の結合試験。

一時ディレクトリに git repo と .claude/doc-audience.json を作り、PreToolUse の入力 JSON を stdin で hook に渡す。
検査はこのリポジトリの doc_hygiene.py の実物を使い、棚卸し（build_portal.py inventory）は試験の中で作る偽の script を
継ぎ目の DOC_HYGIENE_INVENTORY で指す。
対応: .tmp/work/cr-111/design.md（第 7 版）の 9.4。課題は compliance-status.json の CR-111。
実行: python .claude/hooks/test_pre_git_doc_hygiene_gate.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
HOOK = HERE / "pre-git-doc-hygiene-gate.sh"
GIT = shutil.which("git")
sys.path.insert(0, str(HERE))
from test_skill_review_narrow import MANY, hook_timeout, put_part, run_within, slow, unusable_parts  # noqa: E402
from test_doc_hygiene import CONFIG, CONFIG_COV, COV_REL, COVERAGE, Repo, cov_text, git, h6, page_text  # noqa: E402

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
        for k in ("DOC_HYGIENE_TEST_RAISE", "DOC_HYGIENE_TEST_GIT_FAIL", "FAKE_INV_OUT", "FAKE_INV_CODE"):
            self.env.pop(k, None)
        self.env["DOC_HYGIENE_TIMEOUT_SEC"] = "120"  # 上限を見ない試験が、機械の負荷で落ちないようにする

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
        self.assertNotIn("Traceback", p.stderr)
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

    def test_many_options_do_not_use_up_the_time_without_key(self):  # D1（CR-191）
        self.stage_violation()
        for many in MANY:
            with self.subTest(length=len(many)):
                payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": many + GC + " -m x"}})
                out = run_within([BASH, str(HOOK)], payload, hook_timeout(HOOK.name), env=self.env, cwd=str(self.r.root))
                self.assertIsNotNone(out, slow(many))
                self.assertIn("H-3 workflows/README.md:2", self.reason(json.loads(out)))

    def test_value_named_commit_is_silent_without_key(self):  # D2（CR-191）
        self.stage_violation()
        for c in ("git -C commit status", "git -C commit -p"):
            with self.subTest(c):
                self.assertIsNone(self.run_hook(c))
        self.assertIn("H-3 workflows/README.md:2", self.reason(self.run_hook("git -C commit commit -m x")))

    def use_unusable_part(self, body):
        """hook を写し、隣の部品を body にする。検査の script は実物を指す。"""
        place = Path(tempfile.mkdtemp(dir=self.top))
        shutil.copy(HOOK, place / HOOK.name)
        put_part(place, body)
        self.env["DOC_HYGIENE_CHECKER"] = str(HERE / "doc_hygiene.py")
        return place / HOOK.name

    def test_unusable_matcher_still_checks_without_key(self):  # D5（CR-191）
        """照合の部品が使えない時も、stage した違反・作業ツリーだけの違反・HEAD の commit の違反を見落とさず、違反が無ければ知らせて通す。"""
        def staged():
            self.stage_violation()

        def only_in_index():  # 作業ツリーでは参照を消して直してある
            self.stage_violation()
            self.r.write("workflows/README.md", "# w\n")

        def in_head():
            self.stage_violation()
            self.r.commit("delete")
        cases = (("staged", staged, GC + " -m x"), ("worktree", self.unstaged_violation, GC + " -am x"),
                 ("worktree-after-word", self.unstaged_violation, "git add commit.md && " + GC + " -am x"),
                 ("index-with-stray-a", only_in_index, "git log --grep commit -a; " + GC + " -m x"),
                 ("amend", in_head, GC + " --amend --no-edit"))
        base = git(self.r.root, "rev-parse", "HEAD").strip()
        for part, body in unusable_parts().items():
            hook = self.use_unusable_part(body)
            with self.subTest(part, case="clean"), mock.patch.dict(globals(), HOOK=hook):
                git(self.r.root, "reset", "-q", "--hard", base)
                out = self.run_hook(GC + " -m x")
                self.assertIsNotNone(out, "知らせずに通った")
                self.assertFalse(self.denied(out))
                self.assertIn("読めなかった", out["systemMessage"])
                self.assertNotIn("評価できない", out["systemMessage"])
            for name, change, cmd in cases if part == "古い版" else cases[:1]:  # 違反の置き場の違いは、部品の使えない理由によらない
                with self.subTest(part, case=name), mock.patch.dict(globals(), HOOK=hook):
                    git(self.r.root, "reset", "-q", "--hard", base)
                    change()
                    self.r.write("docs/index.html", "<p>k</p>\n")  # 棚卸しに進めば呼ばれる条件をそろえる
                    out = self.run_hook(cmd)
                    self.assertTrue(self.denied(out), out)
                    reason = self.reason(out)
                    self.assertIn("H-3 workflows/README.md:2", reason)
                    self.assertFalse(self.mark.exists(), "違反が見つかった後は、棚卸しをしない")
                    for hidden in ("Traceback", hook.parent.name):
                        self.assertNotIn(hidden, reason)

    def test_unusable_matcher_still_takes_inventory(self):  # D5b（CR-191）
        self.r.write("docs/index.html", "<p>j</p>\n")
        env = {"FAKE_INV_OUT": "CANDIDATE unlisted b.html: 入口に載っていない\nCANDIDATE 1\n", "FAKE_INV_CODE": "1"}
        with mock.patch.dict(globals(), HOOK=self.use_unusable_part(unusable_parts()["古い版"])):
            self.assertIn("unlisted b.html", self.reason(self.run_hook(GC + " -am x", env=env)))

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


SKILL_DIR = HERE.parent / "skills" / "docs-portal-html"
REAL_INV = SKILL_DIR / "scripts" / "build_portal.py"
GROUPED = SKILL_DIR / "examples" / "site-grouped"
FAKE_CHECKER = """import os, subprocess, sys, time
if os.environ.get("FAKE_CHK_MARK"):
    open(os.environ["FAKE_CHK_MARK"], "w").close()
if os.environ.get("FAKE_CHK_GRANDCHILD"):  # stdout を引き継いだ孫を残す
    subprocess.Popen([sys.executable, "-S", "-c", "import time; time.sleep(120)"])
    open(os.environ["FAKE_CHK_GRANDCHILD"], "w").close()
time.sleep(float(os.environ.get("FAKE_CHK_SLEEP", "0")))
sys.stdout.write(os.environ.get("FAKE_CHK_OUT", ""))
sys.exit(int(os.environ.get("FAKE_CHK_CODE", "0")))
"""
STOP = "対応表の鍵が有効なので、評価できない commit を止めます: "
FORM = "単独で打つ形だけを検査して通します"
CHK_REL, NARROW_REL = ".claude/hooks/doc_hygiene.py", ".claude/hooks/skill_review_narrow.py"
OLD_CHECKER = "import sys\nprint('SUMMARY violations=0 reports=0')\nsys.exit(0)\n"


def msys(path):
    """C:/x を Git Bash の /c/x の形にする。"""
    t = Path(path).as_posix()
    return "/" + t[0].lower() + t[2:]


class KeyRepoBase(unittest.TestCase):
    """対応表の鍵が有効な repo（設計 .tmp/work/CR-187/ja/b1-design.md rev.11 の 8.7）。検査の script の実物を commit してある。"""

    tearDown = TestGate.tearDown
    denied = TestGate.denied
    reason = TestGate.reason
    ENTRIES = {p: {"status": "pending", "issue": "CR-1"} for p in (".claude/hooks/a.py", CHK_REL, NARROW_REL)}

    def setUp(self):
        TestGate.setUp(self)
        for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE", "DOC_HYGIENE_CHECKER", "DOC_HYGIENE_PYTHONS",
                  "DOC_HYGIENE_DEADLINE_SEC", "DOC_HYGIENE_TEST_GATE_CRASH"):
            self.env.pop(k, None)
        self.env["DOC_HYGIENE_DEADLINE_SEC"] = "300"  # 同じ理由（期限の試験は自分で小さい値を渡す）
        self.base_rev = git(self.r.root, "rev-parse", "HEAD").strip()  # 鍵の無い commit
        self.write_key_files()
        self.r.commit("coverage")
        self.fake = self.top / "fake_checker.py"
        self.fake.write_text(FAKE_CHECKER, encoding="utf-8")

    def write_key_files(self):
        self.r.write(".claude/doc-audience.json", json.dumps(CONFIG_COV, ensure_ascii=False, indent=2))
        self.r.write(".claude/hooks/a.py", "print(1)\n")
        for rel in (CHK_REL, NARROW_REL):
            self.r.write(rel, (HERE / rel.rsplit("/", 1)[1]).read_text(encoding="utf-8"))
        self.r.write(COV_REL, cov_text(dict(COVERAGE, entries=self.ENTRIES)))

    def run_raw(self, payload, env=None):
        p = subprocess.run([BASH, str(HOOK)], input=payload, capture_output=True, text=True, encoding="utf-8",
                           env=dict(self.env, **(env or {})), cwd=str(self.r.root))
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout) if p.stdout.strip() else None

    def hook(self, command, tool="Bash", cwd=None, env=None):
        ev = {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(cwd or self.r.root)}
        return self.run_raw(json.dumps(ev, ensure_ascii=False), env)

    def assert_denied(self, out, *texts):
        self.assertTrue(self.denied(out), out)
        for t in texts:
            self.assertIn(t, self.reason(out))

    def worktree(self, rev="HEAD", name="wt"):
        path = self.top / name
        git(self.r.root, "worktree", "add", "-q", "-b", "b-" + name, str(path), rev)
        w = Repo.__new__(Repo)
        w.root, w.top = path, self.top
        return w

    def stage_h5(self, repo=None):
        r = repo or self.r
        r.write(".claude/hooks/new.py", "x\n"); r.add(".claude/hooks/new.py")


@unittest.skipUnless(GIT, "git が無い")
class TestGateCoverage(KeyRepoBase):
    def test_gate_denies_when_doc_audience_deleted_but_in_head(self):  # G34
        self.r.rm(".claude/doc-audience.json")
        self.assert_denied(self.hook(GC + " -m x"), "VIOLATION H-5e .claude/doc-audience.json: 消した")

    def test_gate_denies_when_table_broken(self):  # G36
        self.r.write(COV_REL, "{not json\n"); self.r.add(COV_REL)
        self.assert_denied(self.hook(GC + " -m x"), "VIOLATION H-5c " + COV_REL + ": 対応表を読めない（JSON として読めない）")

    def test_gate_denies_when_key_removed(self):  # G37
        self.r.write(".claude/doc-audience.json", json.dumps(CONFIG, ensure_ascii=False, indent=2))
        self.r.add(".claude/doc-audience.json")
        self.assert_denied(self.hook(GC + " -m x"), "VIOLATION H-5e .claude/doc-audience.json: coverage_config を消した")

    def test_gate_staged_deeply_nested_config_denied(self):  # G38
        self.r.write(".claude/doc-audience.json", "[" * 100000 + "]" * 100000); self.r.add(".claude/doc-audience.json")
        self.assert_denied(self.hook(GC + " -m x"))

    def reflect_a(self):
        self.r.write("docs/pages/p.json", page_text("s1"))
        self.r.write(COV_REL, cov_text(dict(COVERAGE, entries=dict(
            self.ENTRIES, **{".claude/hooks/a.py": {"status": "reflected", "docs": ["docs/pages/p.json#s1"]}}))))
        self.r.commit("reflected")

    def test_gate_h6_denied(self):  # G60
        self.reflect_a()
        self.r.write(".claude/hooks/a.py", "print(2)\n"); self.r.add(".claude/hooks/a.py")
        self.assert_denied(self.hook(GC + " -m 'x'"), h6(".claude/hooks/a.py", "docs/pages/p.json"))
        self.r.write("docs/pages/p.json", page_text("s1", note="直した")); self.r.add("docs/pages/p.json")
        self.assertIsNone(self.hook(GC + " -m 'x'"))

    def test_gate_h6d_only_passes(self):  # G61
        self.reflect_a()
        self.r.write(COV_REL, cov_text(dict(COVERAGE, entries=self.ENTRIES))); self.r.add(COV_REL)
        self.assertIsNone(self.hook(GC + " -m 'x'"))


@unittest.skipUnless(GIT, "git が無い")
class TestGateForm(KeyRepoBase):
    """コマンドの形の判定（8.3）。"""

    STOPPED = [
        GC + " -m {x,a}", "/usr/bin/" + GC + " -m 'x'", "C:\\Git\\cmd\\git.exe commit -m 'x'", "GIT commit -a -m x",
        "Git.EXE commit -m x", "\\" + GC + " -m x", "gi`t commit -m x", '"git" commit -m x', 'git "commit" -m x',
        GC + " -m 'a'; " + GC + " -m 'b'", "GIT_INDEX_FILE=x " + GC + " -m 'x'", "export GIT_INDEX_FILE=x; " + GC + " -m 'x'",
        "git add x && " + GC + " -m 'x'", "sed -i s/a/b/ f && " + GC + " -m 'x' -- f", "rg x; " + GC + " -m 'x'",
        "git log -1 && " + GC + " -a -m 'x'", "cat f | " + GC + " -F -", 'bash -c "' + GC + ' -m a"', 'eval "' + GC + ' -m a"',
        GC + ' -m "$(git add n; echo m)"', GC + " -q p -m 'x'", GC + " -am 'x'", GC + " --amend --no-edit",
        GC + " -m 'x' -- p", GC + " -m 'x' && git push -q", GC + " -m 'x' 2>&1", "cd /c/x && " + GC + " -m 'x'",
        "git \\\ncommit -m 'x'", 'rg "' + GC + '" .', 'cmd //c"' + GC + ' -m x"', 'env -S"' + GC + ' -m x"',
        "git -C x -C y commit -m 'x'", "git -C . commit -m 'x' -- p",  # 最後の 1 つは CR-199 の守り
    ]

    def test_gate_forms_denied(self):  # P11
        for c in self.STOPPED:
            with self.subTest(c):
                out = self.hook(c)
                self.assert_denied(out, FORM)
                self.assertNotIn(c, self.reason(out))
                self.assertNotIn(self.r.root.as_posix(), self.reason(out))

    def test_gate_forms_checked(self):  # P12
        c = f"git -C '{self.r.root.as_posix()}' commit "
        forms = [GC + " -m 'x'", GC + " -q -m 'a' -m 'b'", GC + ' -m "don\'t"', c + '-m "don\'t"']
        msgs = ("100%", "fix,docs", "a+b", "通すのは単独の git commit -m だけ", "docs: 日本語の文（題名）\n\n本文 1 行目\n\nCo-Authored-By: A <a@example.invalid>")
        forms += [p + f"-m '{m}'" for p in (GC + " ", c) for m in msgs]
        if os.name == "nt":
            forms.append(f"git -C '{msys(self.r.root)}' commit -m 'x'")
        for f in forms:
            with self.subTest(f):
                self.assertIsNone(self.hook(f))
        self.stage_h5()
        for f in forms:
            with self.subTest("違反: " + f):
                self.assert_denied(self.hook(f), "VIOLATION H-5 .claude/hooks/new.py")

    def test_gate_not_target(self):  # P13
        self.stage_h5()
        for c in ("ls /c/u/github/r; cat commit.txt", "git show HEAD:.git/hooks/pre-commit", "git push -q", "git log -1"):
            with self.subTest(c):
                self.assertIsNone(self.hook(c))

    def test_value_named_commit_is_silent_with_key(self):  # D2（CR-191）
        self.stage_h5()
        for c in ("git -C commit status", "git -C commit -p"):
            with self.subTest(c):
                self.assertIsNone(self.hook(c))
        self.assert_denied(self.hook("git -C commit commit -m x"), "木を決められない")
        self.assert_denied(self.hook("git -C commit status", tool="PowerShell"), FORM)

    def test_quote_closing_inside_the_value_is_checked(self):  # D4（CR-191。直す前から通る守り）
        top = self.top.as_posix()
        for d in ("a b", "a 親"):
            (self.top / d).mkdir()
        forms = [f"git -C {value} commit -m 'x'" for value in (f'"{top}"/proj', f"'{top}'/proj", f'"{top}/a b"/../proj', f'"{top}/a 親"/../proj')]
        for f in forms:
            with self.subTest(f):
                self.assertIsNone(self.hook(f))
        self.stage_h5()
        for f in forms:
            with self.subTest("違反: " + f):
                self.assert_denied(self.hook(f), "VIOLATION H-5 .claude/hooks/new.py")

    def test_gate_powershell(self):  # P14
        for c in ("Git Commit -m x", "gi`t commit -m x"):
            with self.subTest(c):
                self.assert_denied(self.hook(c, tool="PowerShell"), FORM)
        self.assertIsNone(self.hook("git status", tool="PowerShell"))

    def test_gate_git_env_denied(self):  # P15
        for k, v in (("GIT_INDEX_FILE", str(self.top / "idx")), ("GIT_DIR", str(self.r.root / ".git")),
                     ("GIT_WORK_TREE", str(self.r.root))):
            with self.subTest(k):
                self.assert_denied(self.hook(GC + " -m x", env={k: v}), k)

    def test_gate_many_c_options_is_fast(self):  # P19
        src = HOOK.read_text(encoding="utf-8")
        self.assertIn("# >>> is_target", src)
        ns = {}
        exec("import re\n" + src.split("# >>> is_target", 1)[1].split("# <<< is_target", 1)[0], ns)
        c = "git " + "-c a=b " * 10000 + "commit -m 'x'"
        t = time.perf_counter()
        self.assertTrue(ns["is_target"](c))
        self.assertLess(time.perf_counter() - t, 1.0)
        self.assert_denied(self.hook(c), FORM)


@unittest.skipUnless(GIT, "git が無い")
class TestGateTree(KeyRepoBase):
    """検査する木と、script の読み元（8.2・8.3）。"""

    def test_gate_other_repo_passes(self):  # P16 (a)(b)(g)
        other = Repo(self.top / "別 の")
        other.write("README.md", "# o\n"); other.commit("o")
        self.stage_h5()
        cases = [(GC + " -m 'x'", other.root), (f"git -C '{other.root.as_posix()}' commit -m 'x'", None)]
        if os.name == "nt":
            cases.append((f"git -C '{msys(other.root)}' commit -m 'x'", None))
        for c, cwd in cases:
            with self.subTest(c, cwd=cwd):
                self.assertIsNone(self.hook(c, cwd=cwd))
        with self.subTest("-am"):
            self.assert_denied(self.hook(f"git -C '{other.root.as_posix()}' commit -am x"), FORM)

    def wt_cases(self, w):
        """worktree の木への単独の commit の打ち方。[(コマンド, cwd)]"""
        return [(GC + " -m 'x'", w.root), (f"git -C '{w.root.as_posix()}' commit -m 'x'", None),
                ("git -C . commit -m 'x'", w.root), (GC + " -m 'x'", w.root / "workflows")]

    def test_gate_other_worktree_is_checked(self):  # P16 (c)(d)
        w = self.worktree()
        self.r.write(".claude/hooks/main.py", "x\n"); self.r.add(".claude/hooks/main.py")
        for c, cwd in self.wt_cases(w):
            with self.subTest("主の違反では止めない: " + c, cwd=cwd):
                self.assertIsNone(self.hook(c, cwd=cwd))
        self.stage_h5(w)
        for c, cwd in self.wt_cases(w):
            with self.subTest("その木の違反で止める: " + c, cwd=cwd):
                out = self.hook(c, cwd=cwd)
                self.assert_denied(out, "VIOLATION H-5 .claude/hooks/new.py")
                self.assertNotIn("main.py", self.reason(out))

    def test_gate_subdirectory_of_root_is_checked(self):  # P16 (h)
        self.stage_h5()
        self.assert_denied(self.hook(GC + " -m 'x'", cwd=self.r.root / "workflows"), "VIOLATION H-5 .claude/hooks/new.py")

    def test_gate_worktree_without_key(self):  # P16 (e)
        w = self.worktree(self.base_rev)
        self.stage_h5()
        with self.subTest("主の違反では止めない"):
            self.assertIsNone(self.hook(GC + " -m 'x'", cwd=w.root))
        w.write("docs/x.md", "x\n"); w.add("docs/x.md")
        with self.subTest("その木の H-1 で止める"):
            self.assert_denied(self.hook(GC + " -m 'x'", cwd=w.root), "VIOLATION H-1 docs/x.md")

    def test_gate_unknown_tree_denied(self):  # P16 (f)
        with self.subTest("無いパス"):
            self.assert_denied(self.hook("git -C '" + (self.top / "none").as_posix() + "' commit -m 'x'"), "木を決められない")
        with self.subTest("cwd なし"):
            self.assert_denied(self.run_raw(json.dumps({"tool_name": "Bash", "tool_input": {"command": GC + " -m x"}})), "木を決められない")

    def test_gate_checker_comes_from_the_tree_index(self):  # P17 (d)(e)
        w = self.worktree()
        self.r.write(CHK_REL, "def broken(:\n"); self.r.add(CHK_REL)
        with self.subTest("主の index だけ壊れた版"):
            self.assertIsNone(self.hook(GC + " -m 'x'", cwd=w.root))
        git(self.r.root, "reset", "-q", "--hard")
        w.write(CHK_REL, "def broken(:\n"); w.add(CHK_REL)
        with self.subTest("その木の index が壊れた版"):
            self.assert_denied(self.hook(GC + " -m 'x'", cwd=w.root), STOP)

    def test_gate_ignores_worktree_only_broken_scripts(self):  # P17 (a)
        for rel in (CHK_REL, NARROW_REL):
            self.r.write(rel, "def broken(:\n")
        self.assertIsNone(self.hook(GC + " -m x"))

    def test_gate_staged_broken_scripts_denied(self):  # P17 (b)
        for rel, why in ((CHK_REL, "doc_hygiene.py が違反の行を出さずに終了コード 1 で終わった"),
                         (NARROW_REL, "検査の script を読めない（skill_review_narrow.py）")):
            with self.subTest(rel):
                self.write_key_files(); self.r.write(rel, "def broken(:\n"); self.r.add()
                self.assert_denied(self.hook(GC + " -m x"), STOP + why)

    def test_unusable_matcher_is_denied_with_key(self):  # D6（CR-191）
        for name in ("終わらせる", "古い版"):
            with self.subTest(name):
                self.r.write(NARROW_REL, unusable_parts()[name]); self.r.add(NARROW_REL)
                self.assert_denied(self.hook(GC + " -m x"), STOP + "検査の script を読めない（skill_review_narrow.py）")

    def test_gate_old_checker_denied(self):  # P17 (c)
        self.r.write(CHK_REL, OLD_CHECKER); self.r.add()
        self.assert_denied(self.hook(GC + " -m x"), STOP + "doc_hygiene.py が対応表を検査していない")

    def test_gate_ignores_other_sessions_worktree(self):  # P18
        self.r.write("README.md", "# r\nCLAUDE.md\n"); self.r.write("CLAUDE.md", "# c\n"); self.r.add("README.md", "CLAUDE.md")
        self.r.write(".claude/hooks/new.py", "x\n")
        self.r.write(COV_REL, "{broken")
        strict = dict(CONFIG_COV, rules=[x for x in CONFIG_COV["rules"] if x["glob"] != "CLAUDE.md"])
        loose = dict(CONFIG_COV, rules=CONFIG_COV["rules"] + [{"glob": "**", "audience": "exempt", "formats": None, "reason": "x"}])
        for label, text in (("壊れた設定", "{broken"), ("厳しい設定", json.dumps(strict)), ("緩い設定", json.dumps(loose))):
            with self.subTest(label):
                self.r.write(".claude/doc-audience.json", text)
                self.assertIsNone(self.hook(GC + " -m x"))
        self.r.write("notes.html", "<p>n</p>\n"); self.r.add("notes.html")
        with self.subTest("緩い設定は作業ツリーだけなので、index の規則で止める"):
            self.assert_denied(self.hook(GC + " -m x"), "VIOLATION H-1 notes.html")


@unittest.skipUnless(GIT, "git が無い")
class TestGateFailClosed(KeyRepoBase):
    """鍵が有効な時に、評価できない枝をすべて止める（8.2）。"""

    def test_gate_fail_closed_branches_with_key(self):  # G41
        base = {"DOC_HYGIENE_CHECKER": str(self.fake)}
        for env, why in (({"FAKE_CHK_CODE": "2"}, "doc_hygiene.py が終了コード 2 で終わった"),
                         ({"FAKE_CHK_CODE": "3"}, "doc_hygiene.py が終了コード 3 で終わった"),
                         ({"FAKE_CHK_CODE": "1"}, "doc_hygiene.py が違反の行を出さずに終了コード 1 で終わった"),
                         ({"FAKE_CHK_SLEEP": "3", "DOC_HYGIENE_TIMEOUT_SEC": "1"}, "doc_hygiene.py を評価できない（TimeoutExpired）")):
            with self.subTest(why):
                self.assert_denied(self.hook(GC + " -m x", env=dict(base, **env)), STOP + why, "hook の登録を外すのは人だけ")

    def test_gate_python_crash_denied(self):  # G42
        self.assert_denied(self.hook(GC + " -m x", env={"DOC_HYGIENE_TEST_GATE_CRASH": "1"}), STOP + "gate の python が終了コード 7 で終わった")

    def test_gate_python_missing_denied(self):  # G43
        env = {"DOC_HYGIENE_PYTHONS": "no-such-python"}
        for c in (GC + " -m x", "cd /c/x\n" + GC + " -m x"):
            with self.subTest(c):
                self.assert_denied(self.hook(c, env=env), STOP + "python が無い")

    def stops_while_checking(self, name, limit_env, others, text):
        """検査（name の印を残す）が動いている間に上限で止まり、上限から 22 秒の中で終わることを確かめる。

        負荷が高いと、検査が動く前の git の呼び出しだけで上限になるので、上限を延ばしながらやり直す。
        上限からの 22 秒は緩めない: 待ちすぎる実装は 120 秒かかり、何回行っても切れない（時々だけ待ちすぎる実装は見逃しうる）。
        """
        mark, seen = self.top / name, []
        for sec in (8, 8, 20, 20, 40, 40):
            mark.unlink(missing_ok=True)
            start = time.monotonic()
            out = self.hook(GC + " -m x", env={"DOC_HYGIENE_CHECKER": str(self.fake), "FAKE_CHK_SLEEP": "120",
                                               name: str(mark), limit_env: str(sec), **others})
            took = time.monotonic() - start
            self.assert_denied(out, STOP)
            if mark.exists():
                self.assert_denied(out, text.format(sec), "まず同じ commit を打ち直す")
                if took < sec + 22:
                    return
            seen.append((sec, round(took, 1), mark.exists()))
            if mark.exists() and took > 110:
                break  # 偽の検査が終わるまで待っている。くり返さずに落とす
        self.fail("検査が動いてから、上限 + 22 秒の中で終わらない（上限, 秒, 動いたか）: %s" % seen)

    def test_gate_deadline_denied(self):  # G44
        for label, name in (("子", "FAKE_CHK_MARK"), ("孫", "FAKE_CHK_GRANDCHILD")):
            with self.subTest(label):
                self.stops_while_checking(name, "DOC_HYGIENE_DEADLINE_SEC", {"DOC_HYGIENE_TIMEOUT_SEC": "300"}, "全体の期限 {} 秒を過ぎた")

    def test_gate_timeout_kills_grandchild(self):  # G51（検査 1 つの上限。孫ができたことは印のファイルで確かめる）
        self.stops_while_checking("FAKE_CHK_GRANDCHILD", "DOC_HYGIENE_TIMEOUT_SEC", {}, "doc_hygiene.py を評価できない（TimeoutExpired）")

    def test_gate_key_judged_from_head_or_index(self):  # G48
        env = {"DOC_HYGIENE_CHECKER": str(self.fake), "FAKE_CHK_CODE": "3"}
        r, self.r = self.r, Repo(self.top / "first")
        self.write_key_files(); self.r.add()
        with self.subTest("最初の commit の前で index だけ"):
            self.assert_denied(self.hook(GC + " -m x", env=dict(env, CLAUDE_PROJECT_DIR=str(self.r.root))), STOP)
        self.r = r
        git(self.r.root, "rm", "-q", "--cached", "--", ".claude/doc-audience.json")
        with self.subTest("HEAD だけ"):
            self.assert_denied(self.hook(GC + " -m x", env=env), STOP)

    def test_gate_broken_git_is_treated_as_keyed(self):  # G49
        shutil.move(str(self.r.root / ".git"), str(self.top / "gitdir"))
        self.r.write(".git", "broken\n")
        self.assert_denied(self.hook(GC + " -m x"), STOP)

    def test_gate_unreadable_event_denied(self):  # G50
        for raw in ("{ " + GC + " -m x", json.dumps({"tool_name": "Bash", "tool_input": {"command": ["git", "commit"]}})):
            with self.subTest(raw):
                self.assert_denied(self.run_raw(raw), STOP + "hook の入力を読めない")

    def test_gate_key_only_in_worktree_is_not_keyed(self):  # G48b
        self.r.write(".claude/doc-audience.json", json.dumps(CONFIG, ensure_ascii=False, indent=2))
        self.r.commit("no key")
        self.r.write(".claude/doc-audience.json", json.dumps(CONFIG_COV, ensure_ascii=False, indent=2))
        self.assertFalse(self.denied(self.hook(GC + " -m x && git push")))

    def test_gate_key_name_in_text_is_not_keyed(self):  # G53（鍵の名前が値の文に出るだけ）
        conf = dict(CONFIG, note='鍵 coverage_config と "coverage_config": の説明')
        self.r.write(".claude/doc-audience.json", json.dumps(conf, ensure_ascii=False, indent=2))
        self.r.commit("no key")
        self.assertFalse(self.denied(self.hook(GC + " -m x && git push")))

    def test_gate_root_without_git_is_not_keyed(self):  # G54（G49 の壊れた .git とは別）
        plain = self.top / "plain"; plain.mkdir()
        self.assertIsNone(self.hook(GC + " -m x && git push", env={"CLAUDE_PROJECT_DIR": str(plain)}))

    def test_gate_default_limits(self):  # G52（ほかの試験は期限を env で広げるので、既定値そのものを見る）
        src = HOOK.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"DOC_HYGIENE_DEADLINE_SEC:-(\d+)", src), ["45"])
        self.assertEqual(re.findall(r'"DOC_HYGIENE_TIMEOUT_SEC"\) or (\d+)', src), ["20"])

    def test_gate_without_key_keeps_fail_open(self):  # G45
        self.r.write(".claude/doc-audience.json", json.dumps(CONFIG, ensure_ascii=False, indent=2))
        self.r.commit("no key")
        fake = {"DOC_HYGIENE_CHECKER": str(self.fake)}
        for env in (dict(fake, FAKE_CHK_CODE="2"), dict(fake, FAKE_CHK_CODE="1"), {"DOC_HYGIENE_TEST_GATE_CRASH": "1"},
                    {"DOC_HYGIENE_PYTHONS": "no-such-python"}):
            with self.subTest(env):
                out = self.hook(GC + " -m x", env=env)
                self.assertFalse(self.denied(out))
                self.assertIn("止めていません", out["systemMessage"])


@unittest.skipUnless(GIT, "git が無い")
class TestGateInventory(KeyRepoBase):
    """棚卸し（8.4）。I1〜I3 は build_portal.py の実物と、同じ skill の見本の site を使う。"""

    def setUp(self):
        super().setUp()
        shutil.rmtree(self.r.root / "docs")
        shutil.copytree(str(GROUPED), str(self.r.root / "docs"))
        self.r.commit("site")
        self.real = {"DOC_HYGIENE_INVENTORY": str(REAL_INV)}

    def edit_site(self, fn):
        p = self.r.root / "docs" / "site.json"
        d = json.loads(p.read_text(encoding="utf-8")); fn(d)
        self.r.write("docs/site.json", json.dumps(d, ensure_ascii=False, indent=2)); self.r.add("docs/site.json")

    def test_inventory_site_only_unregister_denied(self):  # I1
        self.edit_site(lambda d: d["links"].pop())
        self.assert_denied(self.hook(GC + " -m x", env=self.real), "CANDIDATE unlisted")

    def test_inventory_new_page_not_listed_denied(self):  # I2
        self.r.write("docs/docs/new.html", "<p>n</p>\n"); self.r.add("docs/docs/new.html")
        self.assert_denied(self.hook(GC + " -m x", env=self.real), "CANDIDATE unlisted docs/new.html")

    def test_inventory_untracked_page_is_notice(self):  # I3
        self.r.write("docs/docs/other.html", "<p>o</p>\n")
        self.edit_site(lambda d: d.update(title=d["title"] + " 2"))
        out = self.hook(GC + " -m x", env=self.real)
        self.assertFalse(self.denied(out), out)
        self.assertIn("docs/other.html", out["systemMessage"])

    def test_inventory_reads_the_tree_of_the_commit(self):  # I5
        w = self.worktree()
        c = f"git -C '{w.root.as_posix()}' commit -m x"
        self.r.write("docs/docs/main.html", "<p>m</p>\n"); self.r.add("docs/docs/main.html")
        w.write("docs/docs/policy.md", "# p\nmore\n"); w.add("docs/docs/policy.md")
        for cmd, cwd in ((GC + " -m x", w.root), (c, None)):
            with self.subTest("主の木の未登録では止めない", cwd=cwd):
                self.assertIsNone(self.hook(cmd, cwd=cwd, env=self.real))
        w.write("docs/docs/new.html", "<p>n</p>\n"); w.add("docs/docs/new.html")
        for cmd, cwd in ((GC + " -m x", w.root), (c, None)):
            with self.subTest("その木の未登録で止める", cwd=cwd):
                out = self.hook(cmd, cwd=cwd, env=self.real)
                self.assert_denied(out, "CANDIDATE unlisted docs/new.html")
                self.assertNotIn("main.html", self.reason(out))

    def test_inventory_odd_name_stays_denied(self):  # I4
        self.edit_site(lambda d: d.update(title=d["title"] + " 2"))
        ok = "CANDIDATE unlisted docs/z.html: 入口に載っていない\nCANDIDATE 1\n"
        for env in ({"FAKE_INV_OUT": ok.replace("z.html", "z\\u200b.html")},
                    {"FAKE_INV_OUT": ok, "DOC_HYGIENE_TEST_GIT_FAIL": "ls-files"},
                    {"FAKE_INV_OUT": "CANDIDATE missing docs/z.html: リンク先が無い\nCANDIDATE 1\n"}):
            with self.subTest(env):
                self.assert_denied(self.hook(GC + " -m x", env=dict(env, FAKE_INV_CODE="1")), "docs の棚卸し")


@unittest.skipUnless(GIT, "git が無い")
class TestGatePythonWithoutSite(KeyRepoBase):
    """gate が起動する python のすべてに -S を付ける（CR-154。site を読む時間が、負荷の高い時に起動 1 回で 5 秒を超える）。

    PYTHONPATH に置いた sitecustomize.py は、site を読む起動（-S の無い起動）だけが import し、印のファイルに 1 行足す。
    """

    def setUp(self):
        super().setUp()
        self.site_mark, self.bin = self.top / "site_called.txt", self.top / "bin"
        custom = self.top / "custom"
        for d in (custom, self.bin):
            d.mkdir()
        (custom / "sitecustomize.py").write_text(
            "import os, sys\n"
            "with open(os.environ['SITE_MARK'], 'a', encoding='utf-8') as f:\n"
            "    f.write(' '.join(sys.argv[:2]) + '\\n')\n", encoding="utf-8")
        self.env.update(PYTHONPATH=str(custom), SITE_MARK=str(self.site_mark))

    def with_site(self):
        """-S なしで起動した python の引数の行。"""
        return self.site_mark.read_text(encoding="utf-8").splitlines() if self.site_mark.exists() else []

    def candidate(self, name, body):
        """PATH の先頭のディレクトリに、python の候補の代わりの script を置く。"""
        p = self.bin / name
        p.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8", newline="\n")
        p.chmod(0o755)

    def pythons(self, names):
        return {"DOC_HYGIENE_PYTHONS": names, "PATH": str(self.bin) + os.pathsep + self.env["PATH"]}

    def change_docs(self):
        self.r.write("docs/index.html", "<p>changed</p>\n")
        self.r.add("docs/index.html")

    def test_marker_catches_a_python_started_with_site(self):  # P1（見つけ方そのもの）
        for flags in ([], ["-S"]):
            subprocess.run([sys.executable, *flags, "-c", "pass"], env=self.env, check=True)
        self.assertEqual(self.with_site(), ["-c"])

    def test_keyed_commit_starts_no_python_with_site(self):  # P2
        self.change_docs()
        self.assertIsNone(self.hook(GC + " -m x"))
        self.assertTrue(self.mark.exists(), "棚卸しが呼ばれていない")
        self.assertEqual(self.with_site(), [])

    def test_commit_without_key_starts_no_python_with_site(self):  # P3
        self.r.write(".claude/doc-audience.json", json.dumps(CONFIG, ensure_ascii=False, indent=2))
        self.r.commit("no key")
        self.change_docs()
        for option in ("-m", "-am"):
            with self.subTest(option):
                for m in (self.mark, self.site_mark):
                    m.unlink(missing_ok=True)
                self.assertIsNone(self.hook(f"{GC} {option} x"))
                self.assertTrue(self.mark.exists(), "棚卸しが呼ばれていない")
                self.assertEqual(self.with_site(), [])

    def test_missing_and_broken_candidates_are_skipped(self):  # P4
        self.candidate("broken-python", "exit 1")
        self.stage_h5()
        self.assert_denied(self.hook(GC + " -m x", env=self.pythons("no-such-python broken-python python3 python py")),
                           "VIOLATION H-5 .claude/hooks/new.py")

    def test_only_missing_and_broken_candidates_is_python_missing(self):  # P5
        self.candidate("broken-python", "exit 1")
        self.assert_denied(self.hook(GC + " -m x", env=self.pythons("no-such-python broken-python")), STOP + "python が無い")

    def test_candidate_broken_only_in_site_is_used(self):  # P6
        self.candidate("site-broken-python", f'[ "$1" = "-S" ] || exit 1\nexec "{Path(sys.executable).as_posix()}" "$@"')
        self.stage_h5()
        self.assert_denied(self.hook(GC + " -m x", env=self.pythons("site-broken-python")), "VIOLATION H-5 .claude/hooks/new.py")


class TestRegistration(unittest.TestCase):
    def test_gate_is_registered_for_bash_and_powershell(self):  # R2
        groups = json.loads((HERE.parent / "settings.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        found = [(g["matcher"], len(g["hooks"]), h["timeout"]) for g in groups for h in g["hooks"] if HOOK.name in h["command"]]
        self.assertEqual(found, [("Bash|PowerShell", 1, 60)])


@unittest.skipUnless(GIT, "git が無い")
class TestGateNoAudience(unittest.TestCase):
    def test_gate_passes_when_doc_audience_absent_everywhere(self):  # G35
        top = Path(tempfile.mkdtemp())
        try:
            r = Repo(top, config=None)
            r.write("README.md", "# r\n"); r.commit("base")
            env = dict(os.environ, PYTHONUTF8="1", CLAUDE_PROJECT_DIR=str(r.root), GIT_CEILING_DIRECTORIES=str(top))
            payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": GC + " -m x"}})
            p = subprocess.run([BASH, str(HOOK)], input=payload, capture_output=True, text=True,
                               encoding="utf-8", env=env, cwd=str(r.root))
            self.assertEqual((p.returncode, p.stdout.strip()), (0, ""))
        finally:
            shutil.rmtree(top, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
