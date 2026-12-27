#!/usr/bin/env python3
"""handoff_digest.py・handoff_facts.py と criteria/cold-read.json の試験。

実行: python .claude/skills/handoff-cold-read/scripts/test_handoff_scripts.py
使い捨ての git repo を OS の一時フォルダに作って消す（git が要る）。
"""
import contextlib
import copy
import io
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

    def test_judge_must_not_chain_commands(self):
        text = self.c["judge_instruction"]
        self.assertIn("命令を 1 つだけ", text)
        for word in ("`;`", "`&&`", "`|`", "リダイレクト"):
            self.assertIn(word, text)

    def test_pass_line_rule_lists_every_item_to_confirm(self):
        text = self.c["pass_line_rule"]
        for word in ("answers", "fact_check", "result", "reason", "注意: excess", "注意: fact_check", "Q2", "Q3"):
            self.assertIn(word, text)
        self.assertNotIn("<skill_dir>", text)

    def test_only_the_reason_of_answers_is_asked_for(self):
        """fact_check の記録の形に reason は無いので、読めと求めない。置いてある PASS を確かめる所だけは excess の reason も読む。"""
        self.assertNotIn("reason", self.c["record_format"]["fact_check"][0])
        self.assertIn("reason", self.c["record_format"]["answers"][0])
        skill = (HERE.parent / "SKILL.md").read_text(encoding="utf-8")
        for name, text, wanted in (
                ("SKILL.md", skill, ("、answersのreasonの文だけのfail", "1.answersのreasonを読む", "、answers・excessのreasonに不合格",
                                     "先にanswersのreasonを読んで")),
                ("pass_line_rule", self.c["pass_line_rule"], ("、answersのどの項目のreasonにも不合格",)),
                ("incomplete_handling", self.c["incomplete_handling"], ("先にanswersのreasonを読み",))):
            text = text.replace("`", "").replace(" ", "")
            for part in wanted:
                with self.subTest(name, part=part):
                    self.assertTrue(part in text.replace("。", "、"), "求める文が無い")
            with self.subTest(name):
                self.assertNotRegex(text, r"fact_check(の|のどの項目の)reason")

    def test_time_limit_is_the_same_in_the_documents(self):
        self.assertEqual(getattr(RUN, "CLAUDE_TIMEOUT", None), 1800)
        skill = (HERE.parent / "SKILL.md").read_text(encoding="utf-8")
        for name, text, part in (("終了コードの説明", skill, "30 分の上限"),
                                 ("行き先", skill, "時間の上限で止まった物は「使えない時」へ"),
                                 ("使えない時の節", skill.split("\n## 使えない時\n")[1].split("\n## ")[0], "時間の上限"),
                                 ("手順 1 の案内", skill, "`run_in_background: true` で起動し、終わりの通知を待"),
                                 ("retry_and_incomplete", self.c["retry_and_incomplete"][0], "CLAUDE_TIMEOUT")):
            with self.subTest(name):
                self.assertTrue(part in text, part)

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


PASS_LINE = "冷読: PASS sha256=" + "a" * 64 + " 照合役=x"


def judged(verdict="PASS"):
    """照合役の返答の基準。record_format の欄が全部あり、全部の項目が pass で、cold-read.json の求める項目がそろっている。"""
    c = json.loads(CRITERIA.read_text(encoding="utf-8"))
    return {**{k: "x" for k in c["record_format"]}, "reader": {"init_tools": ["Read"]}, "outside": ["語"],
            "launch_check": [{"item": i, "result": "pass", "reason": "r"} for i in c["launch_check"]],
            "answers": [{"q": f"Q{n}", "answer": "a", "evidence": "1: a", "result": "pass", "reason": "r"}
                        for n in range(1, 6)],
            "fact_check": [{"q": q, "commits": [], "missing": [], "result": "pass"} for q in ("Q2", "Q3")],
            "excess": [], "missing_heading": [], "verdict": verdict, "pass_line": PASS_LINE}


@unittest.skipUnless(shutil.which("git"), "git が要る")
class RunColdReadTests(unittest.TestCase):
    """本物の claude は起動しない。起動の部分（runner）を差し替えるか、偽の claude を PATH の先頭に置いて試す。"""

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
            answer = judged(verdict)
            if verdict == "FAIL":
                answer["answers"][2]["result"] = "fail"
            body = json.dumps(answer)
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

    def outcome(self, runner):
        """main の終了コードと出力。例外で終わった時は、終了コードの代わりに例外の名前を返す（assert で落とすため）。"""
        out = Out()
        with contextlib.redirect_stdout(out):
            try:
                code = RUN.main(["--handoff", str(self.handoff), "--records", str(self.records)], runner=runner)
            except Exception as e:
                code = type(e).__name__
        return code, out.getvalue()

    def test_git_missing_is_exit_3(self):
        with mock.patch.object(RUN, "git_toplevel", side_effect=FileNotFoundError("git")):
            code, out = self.outcome(self.fake())
        self.assertEqual(code, 3)
        self.assertIn("未完了: git を起動できない", out)
        self.assertEqual(self.calls, [])

    def test_workdir_that_cannot_be_removed_is_exit_3(self):
        for error in (PermissionError("使用中"), ValueError("違う場所")):
            for runner_code in (0, 1):
                fake = self.fake()

                def runner(*a):
                    fake(*a)
                    return runner_code
                with self.subTest(error=error, runner_code=runner_code), \
                        mock.patch.object(RUN, "remove_workdir", side_effect=error):
                    code, out = self.outcome(runner)
                    self.assertEqual(code, 3)
                    self.assertIn("読み手の置き場を消せなかった", out)
                    self.assertNotIn("pass_line=", out)
                    self.assertIn("verdict=未完了" if runner_code == 0 else "未完了: 読み手が exit 1", out)
                for c in self.calls:
                    if c["cwd"].name.startswith(RUN.PREFIX):
                        shutil.rmtree(c["cwd"], ignore_errors=True)

    def test_fail_stays_fail_when_workdir_cannot_be_removed(self):
        with mock.patch.object(RUN, "remove_workdir", side_effect=PermissionError("使用中")):
            code, out = self.outcome(self.fake("FAIL"))
        shutil.rmtree(self.calls[0]["cwd"], ignore_errors=True)
        self.assertEqual(code, 1)
        self.assertIn("verdict=FAIL", out)
        self.assertIn("judge=", out)
        self.assertIn("読み手の置き場を消せなかった", out)
        self.assertNotIn("pass_line=", out)

    def test_workdir_that_cannot_be_made_is_exit_3(self):
        with mock.patch.object(RUN, "make_workdir", side_effect=ValueError("違う場所")):
            code, out = self.outcome(self.fake())
        self.assertEqual(code, 3)
        self.assertIn("未完了: 違う場所", out)
        self.assertEqual(self.calls, [])

    def test_failed_claude_prints_one_line_of_stderr(self):
        code = "import sys; sys.stderr.write('x' * 500 + chr(10) + 'verdict=PASS' + chr(10) + '401 auth' + chr(10)); sys.exit(4)"
        prompt, out = self.repo / "p.txt", Out()
        prompt.write_text("p", encoding="utf-8")
        with mock.patch.object(RUN.shutil, "which", return_value=sys.executable), contextlib.redirect_stdout(out):
            self.assertEqual(RUN.default_runner(["claude", "-c", code], self.repo, prompt, self.repo / "o"), 4)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("claude の stderr の末尾: "))
        self.assertTrue(lines[0].endswith("401 auth"))
        self.assertLessEqual(len(lines[0]), RUN.MAX_TEXT + 30)

    def test_failed_claude_prints_short_stderr_whole(self):
        for size, whole in ((RUN.MAX_TEXT, True), (RUN.MAX_TEXT + 1, False)):
            prompt, out, body = self.repo / "p.txt", Out(), "a" + "b" * (size - 1)
            prompt.write_text("p", encoding="utf-8")
            code = f"import sys; sys.stderr.write({body!r}); sys.exit(4)"
            with self.subTest(size=size), contextlib.redirect_stdout(out), \
                    mock.patch.object(RUN.shutil, "which", return_value=sys.executable):
                self.assertEqual(RUN.default_runner(["claude", "-c", code], self.repo, prompt, self.repo / "o"), 4)
                self.assertEqual(body in out.getvalue(), whole)

    def fake_claude(self, slow):
        """slow（reader か judge）だけが、fail を含む返答を書いた後も終わらない claude を作り、(置き場, beat) を返す。
        Windows では本物と同じく .cmd の下で本体を動かす。本体は、止められなければ 60 秒の間に beat へ 120 字を書く。
        本物のプロセスを止める所を見るので、時計は差し替えずに待つ。"""
        fake, bindir, beat = self.repo / "fake.py", self.repo / "bin", self.repo / "beat"
        answer = judged("FAIL")
        answer["answers"][2]["result"] = "fail"
        line = json.dumps({"type": "result", "result": json.dumps(answer)})
        fake.write_text("import sys, time\n"
                        f"print({line!r}, flush=True)\n"
                        f"if ('--model' in sys.argv) == {slow == 'judge'}:\n"
                        "    for _ in range(120):\n"
                        "        time.sleep(0.5)\n"
                        f"        with open({str(beat)!r}, 'a') as f:\n"
                        "            f.write('x')\n", encoding="utf-8")
        bindir.mkdir()
        if os.name == "nt":
            (bindir / "claude.cmd").write_text(f'@ECHO off\n"{sys.executable}" "{fake}" %*\n', encoding="utf-8")
        else:
            (bindir / "claude").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n', encoding="utf-8")
            (bindir / "claude").chmod(0o755)
        return bindir, beat

    def check_stopped(self, beat):
        sizes = []
        for seconds in (2, 4):  # 本体が残っていれば、beat が増え続ける
            time.sleep(seconds)
            sizes.append(beat.stat().st_size if beat.exists() else 0)
        self.assertEqual(sizes[0], sizes[1], "claude の本体が残った")
        self.assertTrue(0 < sizes[0] < 120, f"本体が動く前か、最後まで動いた後に戻った: {sizes[0]}")

    def check_over_the_limit(self, slow):
        bindir, beat = self.fake_claude(slow)
        works, make = [], RUN.make_workdir

        def runner(argv, *paths):  # 終わる側は、混んだ端末で起動が遅くても止めない
            with mock.patch.object(RUN, "CLAUDE_TIMEOUT", 8 if ("--model" in argv) == (slow == "judge") else 60, create=True):
                return RUN.default_runner(argv, *paths)
        with mock.patch.dict(os.environ, {"PATH": str(bindir) + os.pathsep + os.environ["PATH"]}), \
                mock.patch.object(RUN, "make_workdir", lambda root: works.append(make(root)) or works[0]):
            code, out = self.outcome(runner)
        self.assertEqual(code, 3, out)
        self.check_stopped(beat)
        # taskkill は、止める途中で先に終わったプロセスがあると 0 以外を返し、止まっていても注意の行が出ることがある
        lines = [x for x in out.splitlines() if not x.startswith("注意: claude の本体が残っているかもしれない")]
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], rf"^未完了: claude が 8 秒で終わらないので止めた（出力 .+-{slow}\.jsonl）$")
        self.assertEqual([w.exists() for w in works], [False])

    def test_interrupt_while_waiting_stops_claude(self):
        bindir, beat = self.fake_claude("reader")
        prompt = self.repo / "p.txt"
        prompt.write_text("p", encoding="utf-8")

        class Interrupted(subprocess.Popen):
            def wait(self, timeout=None):
                if timeout == RUN.CLAUDE_TIMEOUT:  # 本体が動き始めた所で、Ctrl+C と同じ例外を起こす
                    end = time.monotonic() + 50
                    while not (beat.exists() and beat.stat().st_size) and time.monotonic() < end:
                        time.sleep(0.1)
                    raise KeyboardInterrupt
                return super().wait(timeout)
        with mock.patch.dict(os.environ, {"PATH": str(bindir) + os.pathsep + os.environ["PATH"]}), \
                mock.patch.object(RUN.subprocess, "Popen", Interrupted), self.assertRaises(KeyboardInterrupt):
            RUN.default_runner(["claude"], self.repo, prompt, self.repo / "o")
        self.check_stopped(beat)

    @unittest.skipUnless(os.name == "nt", "taskkill は Windows だけで使う")
    def test_taskkill_failure_is_told_and_waiting_is_limited(self):
        for error in (FileNotFoundError("taskkill"), subprocess.TimeoutExpired("taskkill", 1),
                      subprocess.CalledProcessError(128, "taskkill")):
            p, out = mock.Mock(pid=4321), Out()

            def failing(argv, **kw):
                self.assertEqual(argv, ["taskkill", "/T", "/F", "/PID", "4321"])
                if not isinstance(error, subprocess.CalledProcessError) or kw.get("check"):
                    raise error
            with self.subTest(error=type(error).__name__), contextlib.redirect_stdout(out), \
                    mock.patch.object(RUN.subprocess, "run", side_effect=failing) as run_:
                try:
                    RUN.stop_tree(p)
                    raised = None
                except (OSError, subprocess.SubprocessError) as e:
                    raised = type(e).__name__
                self.assertIsNone(raised)
                self.assertEqual(run_.call_args.kwargs.get("timeout"), 30)
                self.assertRegex(out.getvalue(), r"^注意: claude の本体が残っているかもしれない（.*4321.*）\n$")
                p.kill.assert_called_once_with()
                p.wait.assert_called_once_with()

    def test_reader_over_the_time_limit_is_stopped_and_exit_3(self):
        self.check_over_the_limit("reader")

    def test_judge_over_the_time_limit_is_exit_3_even_with_a_fail(self):
        self.check_over_the_limit("judge")

    def test_time_limit_with_workdir_left_is_exit_3(self):
        def runner(argv, cwd, *paths):
            works.append(cwd)
            raise TimeoutError("終わらないので止めた")
        works = []
        with mock.patch.object(RUN, "remove_workdir", side_effect=PermissionError("使用中")):
            code, out = self.outcome(runner)
        shutil.rmtree(works[0], ignore_errors=True)
        self.assertEqual(code, 3)
        self.assertIn("未完了: 終わらないので止めた", out)
        self.assertIn("注意: 読み手の置き場を消せなかった", out)
        self.assertNotIn("verdict=", out)

    def test_workdir_in_use_is_retried_up_to_10_times(self):
        for failures, left in ((2, False), (9, False), (10, True)):
            work, real, tries = Path(tempfile.mkdtemp(prefix=RUN.PREFIX)), shutil.rmtree, []

            def busy(p):
                tries.append(p)
                if len(tries) <= failures:
                    raise PermissionError("使用中")
                real(p)
            with self.subTest(failures=failures), mock.patch.object(RUN.shutil, "rmtree", busy), \
                    mock.patch.object(time, "sleep") as sleep:
                try:
                    RUN.remove_workdir(work, work)
                    raised = False
                except PermissionError:
                    raised = True
                exists = work.exists()
                real(work, ignore_errors=True)
                self.assertEqual((raised, exists, len(tries)), (left, left, min(failures + 1, 10)))
                self.assertEqual(sleep.call_args_list, [mock.call(1)] * min(failures, 9))

    def test_preapproval_fixes_the_script_path(self):
        text = (HERE.parent / "SKILL.md").read_text(encoding="utf-8")
        allowed = re.search(r"^allowed-tools: (.*)$", text, re.M).group(1)
        names = ("run_cold_read", "handoff_digest")
        forms = [f'python -I "${{CLAUDE_SKILL_DIR}}/scripts/{n}.py"' for n in names]
        self.assertEqual(allowed, " ".join([f"Bash({f} *)" for f in forms] + ["Read"]))
        self.assertIn("`" + forms[0] + " --handoff", text)
        self.assertIn("`" + forms[1] + ' "<資料の絶対パス>" --verify`', text)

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


class Out(io.StringIO):
    def reconfigure(self, **kw):
        pass


class JudgedResultTests(unittest.TestCase):
    """照合役の返答の verdict と、項目ごとの判定が食い違う時の合否。main を通して、終了コードと出力の行で見る。
    git は 1 回ごとの起動が遅いので、repo のルートを求める所だけ差し替える（本物は RunColdReadTests が通す）。"""

    @classmethod
    def setUpClass(cls):
        cls.repo = Path(tempfile.mkdtemp()).resolve()
        (cls.repo / "h.md").write_text(BODY, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.repo, ignore_errors=True)

    def judge(self, answer=None, output=""):
        """answer（dict なら JSON にする。str なら原文のまま）を照合役の返答にして回し、(終了コード, 出力の行) を返す。
        answer が None の時は、照合役の出力の file の中身を output にする（output も None なら file を作らない）。"""
        if answer is not None:
            text = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
            output = json.dumps({"type": "result", "is_error": False, "result": text}) + "\n"

        def runner(argv, cwd, stdin_path, stdout_path):
            if output is not None:
                Path(stdout_path).write_text(output, encoding="utf-8")
            return 0
        records = tempfile.mkdtemp(dir=self.repo)  # 出力の名前は秒までの時刻なので、前の回の file を読まないよう毎回分ける
        out = Out()
        with contextlib.redirect_stdout(out), mock.patch.object(
                RUN, "git_toplevel", lambda p: self.repo if Path(p) == self.repo else None):
            rc = RUN.main(["--handoff", str(self.repo / "h.md"), "--records", records], runner=runner)
        return rc, out.getvalue().split("\n")

    def check(self, cases, want):
        """cases は {名前: 基準の返答を直す関数}。"""
        for name, (verdict, change) in cases.items():
            with self.subTest(case=name):
                a = judged(verdict)
                change(a)
                rc, lines = self.judge(a)
                self.assertEqual(rc, want, lines)
                self.assertEqual([ln for ln in lines if ln.startswith("verdict=")],
                                 ["verdict=" + {0: "PASS", 1: "FAIL", 3: "未完了"}[want]])
                self.assertEqual([ln for ln in lines if ln.startswith("pass_line=")],
                                 ["pass_line=" + a["pass_line"]] if want == 0 else [])
                self.assertTrue(any(re.fullmatch(r"judge=.+-judge\.jsonl", ln) for ln in lines), lines)

    def test_consistent_pass_is_0(self):
        self.check({
            "全部 pass": ("PASS", lambda a: None),
            "fail ではないと書いた excess": ("PASS", lambda a: a.update(excess=[{"kind": "e1", "where": "1", "reason": "fail ではない"}])),
            "fact_check が空": ("PASS", lambda a: a.update(fact_check=[])),
            "pass_line が 200 字": ("PASS", lambda a: a.update(pass_line=PASS_LINE.ljust(200, "x"))),
            "合否に使わない欄が無い": ("PASS", lambda a: (a.pop("judged_at"), a["answers"][0].pop("evidence"))),
            "合否に使わない欄が数と null": ("PASS", lambda a: a.update(judge=1, judged_at=None)),
        }, 0)
        a = judged()
        a["answers"][0]["reason"] = '{x} ``` "result": "fail" {'
        ok = json.dumps(a, ensure_ascii=False, indent=1)
        for name, text in (("囲み無し", ok), ("json の囲み", "```json\n" + ok + "\n```"), ("言語の無い囲み", "```\n" + ok + "\n```"),
                           ("囲みの前後の空白と改行", " \n```json\n\n" + ok + "\n\n```\n "), ("前後の空白と改行", "\n " + ok + "\n")):
            with self.subTest(case=name):
                self.assertEqual(self.judge(text)[0], 0)

    def test_pass_with_excess_prints_a_note(self):
        def notes(change):
            a = judged()
            change(a)
            rc, lines = self.judge(a)
            self.assertEqual(rc, 0, lines)
            return [ln for ln in lines if ln.startswith("注意: excess")]
        item = {"kind": "e1", "where": "1", "reason": "課題を開けない"}
        self.assertEqual(notes(lambda a: a.update(excess=[])), [])
        self.assertEqual(notes(lambda a: a.pop("excess", None)), [])
        got = notes(lambda a: a.update(excess=[item, item]))
        self.assertEqual(len(got), 1)
        self.assertIn("2 件", got[0])
        self.assertIn("1 件", notes(lambda a: a.update(excess=[item]))[0])
        a = judged()
        a.update(excess=[item], fact_check=[])
        lines = [ln[:12] for ln in self.judge(a)[1] if ln.startswith(("注意: ", "pass_line="))]
        self.assertEqual([ln.startswith("注意: ") for ln in lines], [True, True, False])
        a = judged("FAIL")
        a.update(excess=[item])
        rc, lines = self.judge(a)
        self.assertEqual((rc, [ln for ln in lines if ln.startswith("注意: ")]), (1, []))

    def test_unreadable_answer_is_3(self):
        broken = json.dumps(judged(), ensure_ascii=False)[:-5]
        launch = judged()
        launch["launch_check"][0]["result"] = "fail"
        for name, text in (("JSON でない", "判定できませんでした"), ("配列", "[]"), ("途中で切れた", broken),
                           ("途中で切れ、起動の検査だけ fail", json.dumps(launch, ensure_ascii=False)[:-5]),
                           ("空文字", ""), ("長く、波かっこばかり", '{"q":' * 100000)):
            with self.subTest(case=name):
                rc, lines = self.judge(text)
                self.assertEqual(rc, 3, lines)
                self.assertIn("verdict=未完了", lines)

    def test_missing_or_wrongly_typed_output_is_3(self):
        ok = json.dumps({"type": "result", "result": json.dumps(judged())}) + "\n"
        for name, output in (("result の行が 2 つ", ok + ok), ("is_error が真", ok.replace('"type"', '"is_error": true, "type"')),
                             ("JSON でない行がある", '{"type": "result", "resu\n' + ok), ("file が無い", None), ("空の file", ""), ("result の行が無い", '{"type": "system"}\n'),
                             ("result の欄が無い", '{"type": "result"}\n'), ("result が数", '{"type": "result", "result": 1}\n'),
                             ("result がオブジェクト", '{"type": "result", "result": {"verdict": "PASS"}}\n'),
                             ("行がオブジェクトでない", '["result"]\n1\n')):
            with self.subTest(case=name):
                rc, lines = self.judge(output=output)
                self.assertEqual(rc, 3, lines)
                self.assertIn("verdict=未完了", lines)

    def test_line_separator_inside_a_line_does_not_split_it(self):
        text = json.dumps({**judged(), "outside": ["a\u2028b"]}, ensure_ascii=False)
        self.assertEqual(self.judge(output=json.dumps({"type": "result", "result": text}, ensure_ascii=False) + "\n")[0], 0)

    def test_failed_answer_in_broken_json_is_1(self):
        a = judged()
        a["answers"][2]["result"] = "fail"
        both = copy.deepcopy(a)
        both["launch_check"][0]["result"] = "fail"
        f = judged()
        f["fact_check"][0]["result"] = "fail"
        for name, x in (("Q3 が fail", a), ("起動の検査も fail", both), ("fact_check が fail", f)):
            for indent in (None, 2):
                with self.subTest(case=name, indent=indent):
                    rc, lines = self.judge(json.dumps(x, ensure_ascii=False, indent=indent)[:-5])
                    self.assertEqual(rc, 1, lines)
                    self.assertIn("verdict=FAIL", lines)

    def test_only_a_single_json_object_can_pass(self):
        def dump(verdict="PASS", **kw):
            return json.dumps({**judged(verdict), **kw}, ensure_ascii=False)

        def q3(reason="r"):
            return [{"q": "Q3", "answer": "a", "evidence": "1: a", "result": "fail", "reason": reason}]

        def fenced(x):
            return "```json\n" + x + "\n```"
        ok, failed, long = dump(), dump("FAIL", answers=q3()), dump("FAIL", excess=[{"kind": "e3"}])
        braces = dump("FAIL", answers=q3("{workdir} が無い"))
        cut = braces[:braces.index('"fact_check"')]
        beside = {  # 全部 pass の PASS の前か後に置く物と、終了コード
            "Q3 が fail の FAIL": (failed, 1), "途中で切れた FAIL": (failed[:-5], 1), "構文の壊れた FAIL": (failed[:-1] + ",}", 1),
            "Q3 の fail の項目だけ": (json.dumps(q3()[0]), 1), "fail の項目の前で切れた FAIL": (failed[:failed.index('"answers"')], 3),
            "excess が理由の FAIL": (long, 3), "構文の壊れた excess の FAIL": (long[:-1] + ",}", 3),
            "理由に波かっこのある fail": (braces, 3), "その途中で切れた物": (cut, 3),
            "fail を u0061 で書いた物": (cut.replace('"fail"', '"f\\u0061il"'), 3), "波かっこの無い fail": ('"q": "Q3", "result": "fail"', 3),
            "地の文": ("Q3 は fail", 3), "波かっこのある地の文": ("補足: {未確認}", 3), "verdict の無い JSON": ('{"note": 1}', 3),
            "深い入れ子": ('{"q":' * 100000, 3), "同じ PASS": (ok, 3)}
        cases = [(name + place, text, want) for name, (x, want) in beside.items() for place, text in (
            ("が前", x + "\n" + ok), ("が後", ok + "\n" + x), ("が囲みの前", x + "\n" + fenced(ok)),
            ("が囲みの後", fenced(ok) + "\n" + x), ("と囲み 2 つ", fenced(x) + "\n" + fenced(ok)))]
        twice = '"result": "fail", "result": "pass"'
        cases += [("配列で包んだ PASS", "[" + ok + "]", 3), ("囲みが閉じない", "```json\n" + ok, 3), ("囲みの終わりだけ", ok + "\n```", 3),
                  ("ほかの言語の囲み", "```text\n" + ok + "\n```", 3),
                  ("verdict の重複", ok[:-1].replace('"verdict"', '"verdict": "FAIL", "verdict"') + "}", 3),
                  ("result の重複", dump(answers=q3()).replace('"result": "fail"', twice), 1),
                  ("理由に波かっこのある result の重複",
                   dump(answers=judged()["answers"][:2] + q3("{x}") + judged()["answers"][3:]).replace('"result": "fail"', twice), 3)]
        for name, text, want in cases:
            with self.subTest(case=name):
                rc, lines = self.judge(text)
                self.assertEqual(rc, want, lines)

    def test_pass_outside_the_record_shape_is_3(self):
        self.check({
            "excess の項目に result": ("PASS", lambda a: a.update(excess=[{"kind": "e1", "result": "fail"}])),
            "excess が文字列": ("PASS", lambda a: a.update(excess="e1")),
            "outside にオブジェクト": ("PASS", lambda a: a.update(outside=[{"q": "Q3", "result": "fail"}])),
            "answers に知らない欄": ("PASS", lambda a: a["answers"][2].update(note="fail")),
            "fact_check に知らない欄": ("PASS", lambda a: a["fact_check"][0].update(note="fail")),
            "launch_check に知らない欄": ("PASS", lambda a: a["launch_check"][0].update(note="fail")),
            "reader に知らない欄": ("PASS", lambda a: a["reader"].update(result="fail")),
            "reader が文字列": ("PASS", lambda a: a.update(reader="x")),
            "理由が配列": ("PASS", lambda a: a["answers"][2].update(reason=["fail"])),
            "launch_check の item が配列": ("PASS", lambda a: a["launch_check"][0].update(item=["x"])),
            "launch_check の item が無い": ("PASS", lambda a: a["launch_check"][0].pop("item")),
            "fact_check の q が配列": ("PASS", lambda a: a["fact_check"][0].update(q=["Q2"])),
            "launch_check の同じ item の重なり": ("PASS", lambda a: a["launch_check"][0].update(item=a["launch_check"][1]["item"])),
            "fact_check の missing に項目": ("PASS", lambda a: a["fact_check"][1].update(missing=["x.py"])),
        }, 3)

    def test_launch_check_failure_is_3_even_with_failed_answer(self):
        def both(a):
            a["launch_check"][-1]["result"] = "fail"
            a["answers"][2]["result"] = "fail"
        self.check({
            "起動の検査だけ fail": ("PASS", lambda a: a["launch_check"][0].update(result="fail")),
            "起動の検査と Q3 が fail": ("PASS", both),
            "起動の検査に外れた FAIL": ("FAIL", both),
            "起動の検査が決まりに無い語": ("PASS", lambda a: a["launch_check"][3].update(result="不合格")),
            "起動の検査が決まりに無い語で、Q3 が fail": ("PASS", lambda a: (a["launch_check"][3].update(result="n/a"),
                                                              a["answers"][2].update(result="fail"))),
            "起動の検査の result が無い": ("PASS", lambda a: a["launch_check"][0].pop("result")),
            "起動の検査の要素が文字列": ("PASS", lambda a: a["launch_check"].append("pass")),
            "照合役が未完了と書いた": ("未完了", lambda a: a["answers"][0].update(result="fail")),
        }, 3)

    def test_failed_answer_with_pass_verdict_is_1(self):
        for q in range(5):
            self.check({f"Q{q + 1}": ("PASS", lambda a: a["answers"][q].update(result="fail"))}, 1)
        self.check({"fact_check": ("PASS", lambda a: a["fact_check"][1].update(result="fail")),
                    "verdict が無い": ("PASS", lambda a: (a.pop("verdict"), a["answers"][0].update(result="fail")))}, 1)

    def test_failed_answer_wins_over_missing_answers(self):
        self.check({"Q3 が fail で、ほかの答えが無い":
                    ("PASS", lambda a: a.update(answers=[{"q": "Q3", "result": "fail"}], fact_check=None))}, 1)

    def test_unknown_verdict_is_3(self):
        self.check({"無い": ("PASS", lambda a: a.pop("verdict")), "合格": ("合格", lambda a: None),
                    "数": (1, lambda a: None), "配列": (["PASS"], lambda a: None)}, 3)

    def test_fail_without_reason_is_3(self):
        self.check({"全部 pass": ("FAIL", lambda a: None),
                    "中身が無い": ("FAIL", lambda a: [a.pop(k) for k in list(a) if k != "verdict"])}, 3)

    def test_fail_with_any_reason_is_1(self):
        self.check({
            "excess": ("FAIL", lambda a: a.update(excess=[{"kind": "e3", "where": "1", "reason": "長い"}])),
            "missing_heading": ("FAIL", lambda a: a.update(missing_heading=["目的"])),
            "決まりに無い語": ("FAIL", lambda a: a["answers"][2].update(result="不合格")),
            "fact_check の決まりに無い語": ("FAIL", lambda a: a["fact_check"][0].update(result="NG")),
        }, 1)

    def test_pass_with_missing_or_unknown_parts_is_3(self):
        self.check({
            "Q5 が無い": ("PASS", lambda a: a["answers"].pop()),
            "Q1 が 2 回": ("PASS", lambda a: a["answers"].append(dict(a["answers"][0]))),
            "Q5 の代わりに Q6": ("PASS", lambda a: a["answers"][4].update(q="Q6")),
            "result が無い": ("PASS", lambda a: a["answers"][0].pop("result")),
            "result が決まりに無い語": ("PASS", lambda a: a["answers"][0].update(result="ok")),
            "q が無い": ("PASS", lambda a: a["answers"][0].pop("q")),
            "q が数": ("PASS", lambda a: a["answers"][0].update(q=1)),
            "q が配列": ("PASS", lambda a: a["answers"][0].update(q=["Q1"])),
            "answers が無い": ("PASS", lambda a: a.pop("answers")),
            "answers が文字列": ("PASS", lambda a: a.update(answers="全部 pass")),
            "answers の要素が文字列": ("PASS", lambda a: a.update(answers=["Q1", "Q2", "Q3", "Q4", "Q5"])),
            "fact_check が無い": ("PASS", lambda a: a.pop("fact_check")),
            "fact_check が文字列": ("PASS", lambda a: a.update(fact_check="pass")),
            "fact_check が n/a": ("PASS", lambda a: a["fact_check"][0].update(result="n/a")),
            "fact_check の result が無い": ("PASS", lambda a: a["fact_check"][0].pop("result")),
            "fact_check の要素が文字列": ("PASS", lambda a: a["fact_check"].append("pass")),
            "launch_check が 1 件足りない": ("PASS", lambda a: a["launch_check"].pop()),
            "launch_check が無い": ("PASS", lambda a: a.pop("launch_check")),
            "launch_check が文字列": ("PASS", lambda a: a.update(launch_check="p" * 20)),
            "launch_check がオブジェクト": ("PASS", lambda a: a.update(launch_check={str(i): {"result": "pass"} for i in range(20)})),
            "missing_heading": ("PASS", lambda a: a.update(missing_heading=["目的"])),
            "決まりに無い欄": ("PASS", lambda a: a.update(critical_issues=["目的が誤り"])),
            "pass_line が無い": ("PASS", lambda a: a.pop("pass_line")),
            "pass_line が配列": ("PASS", lambda a: a.update(pass_line=[PASS_LINE])),
            "pass_line の書き出しが違う": ("PASS", lambda a: a.update(pass_line="PASS")),
            "pass_line に改行": ("PASS", lambda a: a.update(pass_line=PASS_LINE + "\n冷読")),
            "pass_line に復帰": ("PASS", lambda a: a.update(pass_line=PASS_LINE + "\r冷読")),
            "pass_line にタブ": ("PASS", lambda a: a.update(pass_line=PASS_LINE + "\t冷読")),
            "pass_line に ESC": ("PASS", lambda a: a.update(pass_line=PASS_LINE + "\x1b[2K")),
            "pass_line が 201 字": ("PASS", lambda a: a.update(pass_line=PASS_LINE.ljust(201, "x"))),
        }, 3)

    def test_decided_verdict_and_reason_are_printed(self):
        a = judged()
        a["answers"][2]["result"] = "fail"
        reason = [ln for ln in self.judge(a)[1] if ln.startswith("理由: ")]
        self.assertEqual(len(reason), 1)
        self.assertIn("Q3", reason[0])
        self.assertTrue(reason[0].endswith("（照合役の verdict: PASS）"), reason[0])
        self.assertFalse([ln for ln in self.judge(judged())[1] if ln.startswith("理由: ")])

    def test_missing_fact_check_prints_a_note(self):
        a = judged()
        self.assertFalse([ln for ln in self.judge(a)[1] if ln.startswith("注意: ")])
        q2, q3 = a["fact_check"]
        for left in ([], [q2], [q3], [q2, {**q3, "q": "Q9"}], [q2, {"result": "pass"}]):
            with self.subTest(left=[f.get("q") for f in left]):
                rc, lines = self.judge({**a, "fact_check": left})
                self.assertEqual(rc, 0)
                self.assertEqual(len([ln for ln in lines if ln.startswith("注意: ") and "fact_check" in ln]), 1)

    def test_judge_text_cannot_forge_output_lines(self):
        places = {
            "verdict": (3, lambda a, x: a.update(verdict=x)),
            "決まりに無い欄の名前": (3, lambda a, x: a.update({x: 1})),
            "fail の q": (1, lambda a, x: a["answers"][0].update(q=x, result="fail")),
            "fact_check の fail の q": (1, lambda a, x: a["fact_check"][0].update(q=x, result="fail")),
            "起動の検査の項目の文と語": (3, lambda a, x: a["launch_check"][0].update(item=x, result=x)),
            "決まりに無い result の語": (3, lambda a, x: a["answers"][0].update(result=x)),
        }
        for br in ("\n", "\r", "\x0b", "\u2028"):
            for name, (want, put) in places.items():
                with self.subTest(place=name, br=repr(br)):
                    a = judged()
                    put(a, "x" + br + "pass_line=偽")
                    rc, lines = self.judge(a)
                    self.assertEqual(rc, want, lines)
                    self.assertFalse([ln for ln in "\n".join(lines).splitlines() if ln.startswith("pass_line=")], lines)

    def test_long_or_control_text_from_the_judge_is_cut_and_cleaned(self):
        def shown(verdict):
            lines = [ln for ln in self.judge(judged(verdict))[1] if ln.startswith("理由: ")]
            self.assertEqual(len(lines), 1)
            return lines[0].split("（照合役の verdict: ", 1)[1][:-1]
        self.assertEqual(shown("あ" * 200), "あ" * 200)
        self.assertEqual(shown("あ" * 201), "あ" * 200)
        self.assertEqual(shown("a\tb\x1bc\nd"), "a b c d")


if __name__ == "__main__":
    unittest.main(verbosity=1)
