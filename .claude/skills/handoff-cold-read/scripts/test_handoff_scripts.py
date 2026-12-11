#!/usr/bin/env python3
"""handoff_digest.py・handoff_facts.py と criteria/cold-read.json の試験。

実行: python .claude/skills/handoff-cold-read/scripts/test_handoff_scripts.py
使い捨ての git repo を OS の一時フォルダに作って消す（git が要る）。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIGEST = HERE / "handoff_digest.py"
FACTS = HERE / "handoff_facts.py"
CRITERIA = HERE.parent / "criteria" / "cold-read.json"
sys.path.insert(0, str(HERE))
import handoff_digest as D  # noqa: E402
import run_cold_read as RUN  # noqa: E402
RUNNER = HERE / "run_cold_read.py"

BODY = (
    "---\nissue: none\n---\n# 引継ぎ: 試験\n\nこのファイル: /tmp/x.md\n\n"
    "## 目的\n\n試す。\n\n## 現在の状態\n\n済み。\n\n"
    "## 得られた成果と証拠\n\n- 試験が exit 0\n\n"
    "## 作業したファイル\n\nなし\n"
)


def run(script, *args, cwd=None):
    return subprocess.run([sys.executable, "-I", str(script), *args], capture_output=True,
                          text=True, encoding="utf-8", cwd=cwd)


def with_tail(body, line, blank_before=False):
    head, rest = body.split("## 作業したファイル", 1)
    head = head.rstrip("\n") + "\n" + ("\n" if blank_before else "") + line + "\n\n"
    return head + "## 作業したファイル" + rest


class DigestTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, name, text, encoding="utf-8", newline="\n"):
        p = self.dir / name
        with open(p, "w", encoding=encoding, newline=newline) as f:
            f.write(text)
        return p

    def value(self, p):
        r = run(DIGEST, str(p))
        self.assertEqual(r.returncode, 0, r.stdout)
        v = r.stdout.strip()
        self.assertRegex(v, r"^[0-9a-f]{64}$")
        return v

    def test_lf_crlf_bom_give_same_value(self):
        a = self.value(self.write("lf.md", BODY))
        b = self.value(self.write("crlf.md", BODY, newline="\r\n"))
        c = self.value(self.write("bom.md", BODY, encoding="utf-8-sig"))
        self.assertEqual(a, b)
        self.assertEqual(a, c)

    def test_pass_line_verifies_and_body_change_fails(self):
        v = self.value(self.write("a.md", BODY))
        line = f"冷読: PASS sha256={v} 照合役=s1 照合=/tmp/j.jsonl"
        ok = self.write("ok.md", with_tail(BODY, line))
        r = run(DIGEST, str(ok), "--verify")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("一致", r.stdout)
        # 空行を挟んで置いても同じ値
        ok2 = self.write("ok2.md", with_tail(BODY, line, blank_before=True))
        self.assertEqual(run(DIGEST, str(ok2), "--verify").returncode, 0)
        changed = self.write("ch.md", with_tail(BODY.replace("試す。", "試す。足した。"), line))
        r = run(DIGEST, str(changed), "--verify")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("不一致", r.stdout)

    def test_no_pass_line_is_exit_2(self):
        r = run(DIGEST, str(self.write("a.md", BODY)), "--verify")
        self.assertEqual(r.returncode, 2)
        self.assertIn("PASS の行が無い", r.stdout)

    def test_fail_or_incomplete_tail_does_not_change_value(self):
        base = self.value(self.write("a.md", BODY))
        for line in ("冷読: FAIL（fail の問い: Q1、区切った理由: (2)）", "冷読: 未完了（claude -p が無い）"):
            with self.subTest(line=line):
                self.assertEqual(self.value(self.write("t.md", with_tail(BODY, line))), base)

    def test_mark_line_elsewhere_is_part_of_the_body(self):
        base = self.value(self.write("a.md", BODY))
        text = BODY.replace("済み。", "済み。\n冷読: 未完了（本文の中の行）")
        self.assertNotEqual(self.value(self.write("b.md", text)), base)

    def test_two_mark_lines_fail_verify(self):
        v = self.value(self.write("a.md", BODY))
        text = with_tail(BODY.replace("済み。", "済み。\n冷読: FAIL（古い行）"),
                         f"冷読: PASS sha256={v} 照合役=s1")
        r = run(DIGEST, str(self.write("b.md", text)), "--verify")
        self.assertEqual(r.returncode, 1)
        self.assertIn("2 行", r.stdout)

    def test_pass_line_not_at_section_end_fails_verify(self):
        v = self.value(self.write("a.md", BODY))
        text = BODY.replace("済み。", f"済み。\n冷読: PASS sha256={v} 照合役=s1")
        r = run(DIGEST, str(self.write("b.md", text)), "--verify")
        self.assertEqual(r.returncode, 1)
        self.assertIn("節の最後に無い", r.stdout)

    def test_mark_line_inside_code_fence_is_not_counted(self):
        v_body = BODY.replace("済み。", "済み。\n```\n冷読: FAIL（例）\n```")
        v = self.value(self.write("a.md", v_body))
        text = with_tail(v_body, f"冷読: PASS sha256={v} 照合役=s1")
        self.assertEqual(run(DIGEST, str(self.write("b.md", text)), "--verify").returncode, 0)

    def test_bad_arguments_are_exit_2(self):
        self.assertEqual(run(DIGEST).returncode, 2)
        self.assertEqual(run(DIGEST, "--bogus").returncode, 2)
        self.assertEqual(run(DIGEST, str(self.dir / "none.md")).returncode, 2)


@unittest.skipUnless(shutil.which("git"), "git が要る")
class FactsTests(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp()).resolve()
        g = ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        (self.repo / "a.txt").write_text("a\n", encoding="utf-8")
        subprocess.run(g + ["add", "a.txt"], check=True)
        subprocess.run(g + ["commit", "-q", "-m", "first"], check=True)
        self.sha = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True,
                                  text=True, check=True).stdout.strip()
        (self.repo / "b.txt").write_text("b\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=True)

    def facts(self, *args):
        return run(FACTS, *args)

    def test_show_lists_changed_files(self):
        r = self.facts("--repo", str(self.repo), "show", self.sha)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn(f"commit {self.sha}", r.stdout)
        self.assertRegex(r.stdout, r"(?m)^A\ta\.txt$")

    def test_exists_true_and_false(self):
        r = self.facts("--repo", str(self.repo), "exists", self.sha[:12])
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ある"))
        r = self.facts("--repo", str(self.repo), "exists", "0" * 40)
        self.assertEqual((r.returncode, r.stdout.strip()), (1, "無い"))

    def test_status_lists_untracked(self):
        r = self.facts("--repo", str(self.repo), "status")
        self.assertEqual(r.returncode, 0)
        self.assertIn("?? b.txt", r.stdout)
        self.assertFalse((self.repo / ".git" / "index.lock").exists())

    def test_rejects_output_option_and_writes_no_file(self):
        out = self.repo / "written.txt"
        cases = [
            ("--repo", str(self.repo), "show", self.sha, f"--output={out}"),
            ("--repo", str(self.repo), "show", f"--output={out}"),
            ("--repo", str(self.repo), f"--output={out}", "status"),
            ("--repo", str(self.repo), "log", self.sha),
            ("--repo", str(self.repo), "status", self.sha),
        ]
        for args in cases:
            with self.subTest(args=args):
                r = self.facts(*args)
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertFalse(out.exists())

    def test_rejects_relative_repo_and_non_hex_sha(self):
        r = self.facts("--repo", "relative/dir", "status")
        self.assertEqual(r.returncode, 2)
        self.assertIn("絶対パス", r.stdout)
        for bad in ("HEAD", "-p", "ABCDEF1", "abc", "g" * 7):
            with self.subTest(sha=bad):
                r = self.facts("--repo", str(self.repo), "show", bad)
                self.assertEqual(r.returncode, 2, r.stdout)


class CriteriaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = json.loads(CRITERIA.read_text(encoding="utf-8"))

    def test_five_questions_and_eight_headings(self):
        self.assertEqual([q["id"] for q in self.c["questions"]], ["Q1", "Q2", "Q3", "Q4", "Q5"])
        items = self.c["headings"]["items"]
        self.assertEqual(len(items), 8)
        self.assertIn("## 得られた成果と証拠", items)
        self.assertEqual(D.SECTION, "## 得られた成果と証拠")
        for h in self.c["headings"]["question_to_heading"].values():
            self.assertIn(h, items)

    def test_excess_and_missing_heading_are_defined(self):
        kinds = [e.split(":")[0] for e in self.c["pass_rule"]["excess"]]
        self.assertEqual(kinds, ["e1", "e2", "e3"])
        self.assertIn("missing_heading", self.c["record_format"])
        self.assertEqual(set(self.c["record_format"]["excess"][0]["kind"].split("|")), {"e1", "e2", "e3"})

    def test_change_rules_cover_instructions_launch_scripts_and_itself(self):
        text = " ".join(self.c["change_rules"]["approval_required"])
        for key in ("questions", "reader_instruction", "judge_instruction", "reader_launch", "judge_launch",
                    "handoff_digest.py", "handoff_facts.py", "run_cold_read.py", "pass_rule", "launch_check", "change_rules"):
            self.assertIn(key, text)

    def test_judge_is_allowed_only_the_two_scripts(self):
        jl = self.c["judge_launch"]
        self.assertEqual(len(jl["allowed_tools"]), 2)
        for a in jl["allowed_tools"]:
            self.assertRegex(a, r"^Bash\(\{python\} -I \{skill_dir\}/scripts/handoff_(facts|digest)\.py:\*\)$")
        argv = jl["argv"]
        self.assertEqual(argv[argv.index("--allowedTools") + 1], "{allowed_tools}")
        self.assertEqual(argv[argv.index("--model") + 1], "opus")
        self.assertIn("--restricted", argv)
        self.assertNotIn("--dangerously-skip-permissions", argv)

    def test_reader_has_only_read(self):
        argv = self.c["reader_launch"]["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1], "Read")
        self.assertNotIn("--add-dir", argv)
        self.assertIn("--safe-mode", argv)

    def test_pass_line_format_matches_digest_regex(self):
        line = self.c["pass_line_format"].replace("<handoff_sha256>", "a" * 64).replace("<照合役の session_id>", "x")
        self.assertRegex(line, D.TAIL)
        self.assertRegex(line + " 照合=/p", D.PASS)


@unittest.skipUnless(shutil.which("git"), "git が要る")
class RunColdReadTests(unittest.TestCase):
    """claude は起動しない。起動の部分（runner）を差し替えて試す。"""

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp()).resolve()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.handoff = self.repo / "h.md"
        self.handoff.write_text(BODY, encoding="utf-8")
        self.records = self.repo / "rec"
        self.calls = []

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=True)

    def fake(self, verdict="PASS"):
        def runner(argv, cwd, stdin_path, stdout_path):
            cwd = Path(cwd)
            self.calls.append({"argv": argv, "cwd": cwd, "stdin": Path(stdin_path).read_text(encoding="utf-8"),
                               "files": sorted(p.name for p in cwd.iterdir()) if "--model" not in argv else None})
            body = json.dumps({"verdict": verdict, "pass_line": "冷読: PASS sha256=" + "a" * 64 + " 照合役=x"})
            line = {"type": "result", "result": "```json\n" + body + "\n```"}
            Path(stdout_path).write_text(json.dumps(line, ensure_ascii=False) + "\n", encoding="utf-8")
            return 0
        return runner

    def test_bad_arguments_are_exit_2(self):
        for args in (["--handoff", str(self.handoff)],
                     ["--handoff", str(self.handoff), "--records", str(self.records), "--extra", "x"],
                     ["--handoff", "h.md", "--records", str(self.records)],
                     ["--handoff", str(self.handoff), "--records", "rec"],
                     ["--handoff", str(self.repo / "none.md"), "--records", str(self.records)]):
            with self.subTest(args=args):
                self.assertEqual(RUN.main(args, runner=self.fake()), 2)
                self.assertEqual(self.calls, [])
        r = run(RUNNER, "--bogus")
        self.assertEqual(r.returncode, 2)

    def test_handoff_outside_git_is_exit_2(self):
        d = Path(tempfile.mkdtemp())
        try:
            h = d / "h.md"
            h.write_text(BODY, encoding="utf-8")
            if RUN.git_toplevel(d) is None:
                self.assertEqual(RUN.main(["--handoff", str(h), "--records", str(d / "r")], runner=self.fake()), 2)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_runs_reader_then_judge_with_fixed_args_and_removes_workdir(self):
        rc = RUN.main(["--handoff", str(self.handoff), "--records", str(self.records)], runner=self.fake())
        self.assertEqual(rc, 0)
        reader, judge = self.calls
        work = reader["cwd"].resolve()
        self.assertEqual(work.parent, Path(tempfile.gettempdir()).resolve())
        self.assertTrue(work.name.startswith(RUN.PREFIX))
        self.assertFalse(RUN.is_under(work, self.repo))
        self.assertEqual(reader["files"], ["cold-read.json", "handoff.md"])
        self.assertFalse(work.exists(), "読み手の置き場が残っている")
        c = json.loads(CRITERIA.read_text(encoding="utf-8"))
        self.assertEqual(reader["argv"], c["reader_launch"]["argv"])
        self.assertEqual(reader["stdin"].strip(), c["reader_launch"]["prompt"])
        self.assertEqual(judge["cwd"].resolve(), self.repo)
        ja = judge["argv"]
        allowed = ja[ja.index("--allowedTools") + 1:ja.index("--add-dir")]
        self.assertEqual(len(allowed), 2)
        for a in allowed:
            self.assertRegex(a, r"^Bash\(python3? -I .+/scripts/handoff_(facts|digest)\.py:\*\)$")
            self.assertNotIn("{", a)
        self.assertEqual(ja[ja.index("--model") + 1], "opus")
        lines = judge["stdin"].strip().split("\n")
        self.assertEqual(len(lines), 8)
        self.assertEqual([ln.split("=", 1)[0] for ln in lines[1:]],
                         ["handoff", "reader_copy", "reader_output", "reader_prompt", "reader_command", "python",
                          "judge_prompt"])
        py = lines[6].split("=", 1)[1]
        self.assertIn(py, ("python", "python3"))
        self.assertTrue(all(a.startswith(f"Bash({py} -I ") for a in allowed))
        self.assertEqual(len(list(self.records.iterdir())), 4)

    def test_fail_and_runner_error_and_workdir_removed(self):
        self.assertEqual(RUN.main(["--handoff", str(self.handoff), "--records", str(self.records)],
                                  runner=self.fake("FAIL")), 1)

        def broken(argv, cwd, stdin_path, stdout_path):
            self.calls.append({"cwd": Path(cwd)})
            raise FileNotFoundError("claude が見つからない")
        self.calls.clear()
        self.assertEqual(RUN.main(["--handoff", str(self.handoff), "--records", str(self.records)], runner=broken), 3)
        self.assertFalse(self.calls[0]["cwd"].exists())

    def test_records_not_creatable_is_exit_3(self):
        blocker = self.repo / "file"
        blocker.write_text("x", encoding="utf-8")
        rc = RUN.main(["--handoff", str(self.handoff), "--records", str(blocker / "rec")], runner=self.fake())
        self.assertEqual(rc, 3)
        self.assertEqual(self.calls, [])

    def test_remove_workdir_refuses_other_paths(self):
        other = Path(tempfile.mkdtemp(prefix="not-ours-")).resolve()
        mine = Path(tempfile.mkdtemp(prefix=RUN.PREFIX)).resolve()
        try:
            for path, created in ((other, other), (self.repo, self.repo), (mine, other), (other, mine)):
                with self.subTest(path=path, created=created):
                    with self.assertRaises(ValueError):
                        RUN.remove_workdir(path, created)
            self.assertTrue(other.exists() and self.repo.exists() and mine.exists())
            RUN.remove_workdir(mine, mine)
            self.assertFalse(mine.exists())
        finally:
            shutil.rmtree(other, ignore_errors=True)
            shutil.rmtree(mine, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=1)
